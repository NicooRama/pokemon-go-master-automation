// Capturas que guarda `main.py pvp --capture` en host/captures/pvp (imagen .jpg + datos .json).
const fs = require('fs');
const path = require('path');

const DIR = path.resolve(__dirname, '..', '..', 'host', 'captures', 'pvp');
const NAME_RE = /^[\w.-]+\.(jpg|json)$/i;

// "20261228-171432_Raichu.jpg" -> Date
function timeFromName(name) {
  const m = name.match(/^(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)(\d\d)/);
  return m ? new Date(+m[1], m[2] - 1, +m[3], +m[4], +m[5], +m[6]) : null;
}

function list() {
  if (!fs.existsSync(DIR)) return { ok: true, dir: DIR, items: [] };
  const items = [];
  for (const file of fs.readdirSync(DIR)) {
    if (!file.toLowerCase().endsWith('.jpg')) continue;
    const full = path.join(DIR, file);
    let meta = {};
    try {
      meta = JSON.parse(fs.readFileSync(full.replace(/\.jpg$/i, '.json'), 'utf8'));
    } catch { /* captura sin datos: se muestra igual */ }
    const when = meta.time ? new Date(meta.time) : timeFromName(file) || fs.statSync(full).mtime;
    items.push({ file, time: when.toISOString(), meta });
  }
  items.sort((a, b) => b.time.localeCompare(a.time));
  return { ok: true, dir: DIR, items };
}

// Solo nombres de archivo sueltos de la carpeta (nada de rutas).
function resolve(file) {
  if (!NAME_RE.test(file) || file !== path.basename(file)) return null;
  return path.join(DIR, file);
}

function remove(file) {
  const img = resolve(file);
  if (!img || !img.toLowerCase().endsWith('.jpg')) return { ok: false, error: 'nombre inválido' };
  for (const f of [img, img.replace(/\.jpg$/i, '.json')]) {
    if (fs.existsSync(f)) fs.unlinkSync(f);
  }
  return { ok: true };
}

module.exports = { DIR, list, resolve, remove };
