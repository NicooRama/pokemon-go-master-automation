// Corre un comando de host/main.py que responde con una línea "@@JSON {...}" (perfiles, entrenamiento).
const { spawn } = require('child_process');
const { HOST_DIR, pythonPath } = require('./runner');

function runJson(args, { stdin = null, timeout = 60000 } = {}) {
  return new Promise((resolve) => {
    let out = '';
    let err = '';
    let proc;
    try {
      proc = spawn(pythonPath(), ['-u', 'main.py', ...args], {
        cwd: HOST_DIR,
        windowsHide: true,
        env: { ...process.env, PYTHONUNBUFFERED: '1', PYTHONIOENCODING: 'utf-8' },
      });
    } catch (e) {
      resolve({ ok: false, error: `No pude arrancar Python: ${e.message}` });
      return;
    }
    const timer = setTimeout(() => proc.kill(), timeout);
    proc.stdout.setEncoding('utf8');
    proc.stderr.setEncoding('utf8');
    proc.stdout.on('data', (c) => { out += c; });
    proc.stderr.on('data', (c) => { err += c; });
    proc.on('error', (e) => resolve({ ok: false, error: `No pude arrancar Python: ${e.message}` }));
    proc.on('close', () => {
      clearTimeout(timer);
      const line = out.split(/\r?\n/).reverse().find((l) => l.startsWith('@@JSON '));
      if (line) {
        try {
          resolve(JSON.parse(line.slice(7)));
          return;
        } catch (e) { /* sigue abajo */ }
      }
      const tail = (err || out).trim().split(/\r?\n/).slice(-3).join('\n');
      resolve({ ok: false, error: tail || 'Sin respuesta de Python' });
    });
    if (stdin != null) proc.stdin.end(`${stdin}\n`);
    else proc.stdin.end();
  });
}

module.exports = { runJson };
