const { app, BrowserWindow, ipcMain, protocol, net, shell } = require('electron');
const fs = require('fs');
const path = require('path');
const { pathToFileURL } = require('url');
const adb = require('./adb');
const captures = require('./captures');
const { Runner, HOST_DIR } = require('./runner');
const { runJson } = require('./pyjson');

const PROFILES_DIR = path.join(HOST_DIR, 'profiles');

const runner = new Runner();

// Las imágenes de las capturas se sirven como pogo-capture://img/<archivo> (sin abrir file:// al renderer).
// Las de los perfiles de pantalla (referencias y capturas del entrenamiento), como pogo-profile://f/<ruta>.
protocol.registerSchemesAsPrivileged([
  { scheme: 'pogo-capture', privileges: { standard: true, secure: true } },
  { scheme: 'pogo-profile', privileges: { standard: true, secure: true } },
]);
let win = null;

function createWindow() {
  win = new BrowserWindow({
    width: 1100,
    height: 760,
    minWidth: 820,
    minHeight: 560,
    title: 'PoGo Automation',
    icon: path.join(__dirname, '..', 'assets', process.platform === 'win32' ? 'icon.ico' : 'icon.png'),
    backgroundColor: '#14161c',
    autoHideMenuBar: true,
    show: false, // se muestra ya maximizada, sin el salto desde el tamaño inicial
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });
  win.once('ready-to-show', () => {
    win.maximize();
    win.show();
  });
  win.loadFile(path.join(__dirname, 'renderer', 'index.html'));
}

const send = (channel, payload) => win && !win.isDestroyed() && win.webContents.send(channel, payload);
runner.on('log', (entry) => send('run:log', entry));
runner.on('status', (status) => send('run:status', status));

ipcMain.handle('adb:devices', () => adb.listDevices());
ipcMain.handle('adb:pair', (_e, address, code) => adb.pair(address, code));
ipcMain.handle('adb:connect', (_e, address) => adb.connect(address));
ipcMain.handle('adb:disconnect', (_e, serial) => adb.disconnect(serial));
ipcMain.handle('adb:mdns', () => adb.mdnsServices());

ipcMain.handle('run:start', (_e, opts) => {
  // No se espera a que termine la cola: el progreso llega por run:status / run:log.
  runner.start(opts).catch((e) => {
    runner.log('ERROR', e.message);
  });
  return true;
});
ipcMain.handle('run:pause', () => runner.pause());
ipcMain.handle('run:resume', () => runner.resume());
ipcMain.handle('run:stop', () => runner.stop());
ipcMain.handle('run:status', () => runner.status());

ipcMain.handle('captures:list', () => captures.list());
ipcMain.handle('captures:delete', (_e, file) => captures.remove(file));
ipcMain.handle('captures:open-folder', () => {
  fs.mkdirSync(captures.DIR, { recursive: true });
  return shell.openPath(captures.DIR);
});

// Perfiles de pantalla y entrenamiento (host/main.py profiles | train ...).
ipcMain.handle('profiles:list', () => runJson(['profiles']));
ipcMain.handle('train:run', (_e, { action, profile, serial, screen, name, base, payload }) => {
  const args = [];
  if (serial) args.push('--serial', serial);
  if (profile) args.push('--profile', profile);
  args.push('train', action);
  if (screen) args.push('--screen', screen);
  if (name) args.push('--name', name);
  if (base) args.push('--base', base);
  return runJson(args, { stdin: payload ? JSON.stringify(payload) : null, timeout: 90000 });
});

// Sin esto, Windows agrupa la ventana con el ícono genérico de Electron en la barra de tareas.
if (process.platform === 'win32') app.setAppUserModelId('pogo-master-automation.gui');

app.whenReady().then(() => {
  protocol.handle('pogo-capture', (req) => {
    const file = captures.resolve(decodeURIComponent(new URL(req.url).pathname.slice(1)));
    if (!file) return new Response('not found', { status: 404 });
    return net.fetch(pathToFileURL(file).toString());
  });
  protocol.handle('pogo-profile', (req) => {
    const rel = decodeURIComponent(new URL(req.url).pathname.slice(1));
    const file = path.resolve(PROFILES_DIR, rel);
    const ok = file.startsWith(PROFILES_DIR + path.sep) && /\.(png|jpe?g)$/i.test(file) && fs.existsSync(file);
    if (!ok) return new Response('not found', { status: 404 });
    return net.fetch(pathToFileURL(file).toString());
  });
  createWindow();
});

app.on('window-all-closed', () => {
  runner.stopRequested = true;
  runner.kill();
  app.quit();
});
