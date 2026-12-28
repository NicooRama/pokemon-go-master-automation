// Comandos de adb que usa la GUI: listar, emparejar, conectar, desconectar.
const { execFile } = require('child_process');

const ADB = process.env.ADB || 'adb';

function adb(args, timeout = 20000) {
  return new Promise((resolve) => {
    execFile(ADB, args, { timeout, windowsHide: true }, (err, stdout, stderr) => {
      const out = `${stdout || ''}${stderr || ''}`.trim();
      if (err && err.code === 'ENOENT') {
        resolve({ ok: false, out: 'No encontré adb en el PATH (o definí la variable de entorno ADB).' });
      } else {
        resolve({ ok: !err, out });
      }
    });
  });
}

// "SERIAL  device product:x model:Pixel_7 device:y transport_id:3"
async function listDevices() {
  const r = await adb(['devices', '-l']);
  if (!r.ok) return { ok: false, error: r.out, devices: [] };
  const devices = r.out
    .split(/\r?\n/)
    .slice(1)
    .map((l) => l.trim())
    .filter((l) => l && !l.startsWith('*'))
    .map((l) => {
      const [serial, state, ...rest] = l.split(/\s+/);
      const props = Object.fromEntries(rest.map((kv) => kv.split(':')).filter((p) => p.length === 2));
      return {
        serial,
        state,
        model: (props.model || '').replace(/_/g, ' '),
        product: props.product || '',
        wireless: /:\d+$/.test(serial) || serial.includes('._adb-tls-connect.'),
      };
    });
  return { ok: true, devices };
}

const pair = (address, code) => adb(['pair', address, code], 30000);
const connect = (address) => adb(['connect', address], 30000);
const disconnect = (serial) => adb(['disconnect', serial]);

// "adb-XXXX-abc  _adb-tls-pairing._tcp  192.168.0.10:37123"
async function mdnsServices() {
  const r = await adb(['mdns', 'services']);
  if (!r.ok) return { ok: false, error: r.out, services: [] };
  const services = r.out
    .split(/\r?\n/)
    .map((l) => l.trim().split(/\s+/))
    .filter((p) => p.length >= 3 && /^_adb/.test(p[1]))
    .map(([name, type, address]) => ({
      name,
      address,
      kind: type.includes('pairing') ? 'pairing' : 'connect',
    }));
  return { ok: true, services };
}

module.exports = { listDevices, pair, connect, disconnect, mdnsServices };
