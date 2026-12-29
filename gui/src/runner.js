// Corre una cola de programas de host/main.py, uno detrás del otro.
const { spawn, execFile } = require('child_process');
const fs = require('fs');
const path = require('path');
const { EventEmitter } = require('events');

const HOST_DIR = path.resolve(__dirname, '..', '..', 'host');

function pythonPath() {
  if (process.env.POGO_PYTHON) return process.env.POGO_PYTHON;
  const venv = path.join(HOST_DIR, '.venv', 'Scripts', 'python.exe');
  return fs.existsSync(venv) ? venv : 'python';
}

// Línea de logging de Python: "12:34:56 INFO    pogo: mensaje"
const LOG_RE = /^(\d\d:\d\d:\d\d) (DEBUG|INFO|WARNING|ERROR|CRITICAL)\s+([\w.]+): (.*)$/;

class Runner extends EventEmitter {
  constructor() {
    super();
    this.proc = null;
    this.state = 'idle'; // idle | running | pausing | paused | stopping
    this.queue = [];
    this.index = -1;
    this.stopRequested = false;
  }

  status() {
    return { state: this.state, index: this.index, total: this.queue.length };
  }

  setState(state) {
    this.state = state;
    this.emit('status', this.status());
  }

  log(level, text, source = 'gui') {
    this.emit('log', { time: new Date().toTimeString().slice(0, 8), level, source, text });
  }

  async start({ serial, touch, profile, verbose, continueOnError, queue }) {
    if (this.proc || this.state !== 'idle') throw new Error('Ya hay algo corriendo');
    if (!queue || !queue.length) throw new Error('No hay programas en la cola');
    this.queue = queue;
    this.stopRequested = false;
    this.setState('running');
    let failed = 0;
    for (this.index = 0; this.index < queue.length; this.index++) {
      if (this.stopRequested) break;
      const item = queue[this.index];
      this.emit('status', this.status());
      this.log('INFO', `▶ [${this.index + 1}/${queue.length}] ${item.label}`);
      const code = await this.runOne(item, { serial, touch, profile, verbose });
      if (this.stopRequested) break;
      if (code === 0) {
        this.log('INFO', `✔ ${item.label} terminó`);
      } else {
        failed++;
        this.log('ERROR', `✖ ${item.label} salió con código ${code}`);
        if (!continueOnError) {
          this.log('WARNING', 'Cola cancelada (activá "Seguir si falla" para continuar con el siguiente)');
          break;
        }
      }
    }
    this.log(this.stopRequested || failed ? 'WARNING' : 'INFO',
      this.stopRequested ? '■ Detenido' : `Cola terminada${failed ? ` (${failed} con error)` : ''}`);
    this.index = -1;
    this.setState('idle');
  }

  runOne(item, { serial, touch, profile, verbose }) {
    const args = ['-u', 'main.py', '--control-stdin'];
    if (serial) args.push('--serial', serial);
    if (profile) args.push('--profile', profile);
    if (touch) args.push('--touch', touch);
    if (verbose) args.push('-v');
    args.push(item.command, ...(item.args || []));
    this.log('DEBUG', `python ${args.join(' ')}`);

    return new Promise((resolve) => {
      let proc;
      try {
        proc = spawn(pythonPath(), args, {
          cwd: HOST_DIR,
          windowsHide: true,
          env: { ...process.env, PYTHONUNBUFFERED: '1', PYTHONIOENCODING: 'utf-8' },
        });
      } catch (e) {
        this.log('ERROR', `No pude arrancar Python: ${e.message}`);
        resolve(-1);
        return;
      }
      this.proc = proc;
      proc.on('error', (e) => this.log('ERROR', `No pude arrancar Python: ${e.message}`));
      this.pipe(proc.stdout, 'stdout');
      this.pipe(proc.stderr, 'stderr');
      proc.on('close', (code) => {
        this.proc = null;
        clearTimeout(this.killTimer);
        resolve(code ?? -1);
      });
    });
  }

  pipe(stream, name) {
    let buf = '';
    stream.setEncoding('utf8');
    stream.on('data', (chunk) => {
      buf += chunk;
      const lines = buf.split(/\r?\n/);
      buf = lines.pop();
      lines.forEach((l) => this.handleLine(l, name));
    });
    stream.on('end', () => buf && this.handleLine(buf, name));
  }

  handleLine(line, stream) {
    if (!line.trim()) return;
    if (line === '@@PAUSED') {
      if (this.state === 'pausing') this.setState('paused');
      return;
    }
    if (line === '@@RESUMED') {
      if (this.state === 'paused' || this.state === 'pausing') this.setState('running');
      return;
    }
    const m = LOG_RE.exec(line);
    if (m) this.emit('log', { time: m[1], level: m[2], source: m[3], text: m[4] });
    else this.emit('log', { time: '', level: stream === 'stderr' ? 'STDERR' : 'OUT', source: '', text: line });
  }

  send(cmd) {
    if (this.proc && this.proc.stdin.writable) this.proc.stdin.write(`${cmd}\n`);
  }

  pause() {
    if (this.state !== 'running') return;
    this.setState('pausing');
    this.log('INFO', 'Pausando (se frena antes del próximo toque o captura)…');
    this.send('pause');
  }

  resume() {
    if (this.state !== 'paused' && this.state !== 'pausing') return;
    this.log('INFO', 'Reanudando');
    this.send('resume');
    this.setState('running');
  }

  stop() {
    if (this.state === 'idle') return;
    this.stopRequested = true;
    this.setState('stopping');
    this.log('WARNING', '■ Deteniendo…');
    const proc = this.proc;
    if (!proc) return;
    this.send('stop');
    // Si en 8 s no cortó solo (p. ej. trabado en un adb), se mata todo el árbol (incluye scrcpy).
    this.killTimer = setTimeout(() => {
      if (this.proc === proc) {
        this.log('WARNING', 'No respondió: lo mato');
        this.kill(proc);
      }
    }, 8000);
  }

  kill(proc = this.proc) {
    if (!proc || proc.exitCode !== null) return;
    if (process.platform === 'win32') {
      execFile('taskkill', ['/pid', String(proc.pid), '/T', '/F'], { windowsHide: true }, () => {});
    } else {
      proc.kill('SIGKILL');
    }
  }
}

module.exports = { Runner, HOST_DIR, pythonPath };
