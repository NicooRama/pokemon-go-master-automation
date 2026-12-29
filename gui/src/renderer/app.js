/* global api */
'use strict';

// Programas de host/main.py. `options` se traducen a flags de la línea de comandos.
const PROGRAMS = [
  { command: 'open-gifts', label: 'Abrir regalos', desc: 'Pin/despin en cada uno, frena en el límite diario' },
  { command: 'send-gifts', label: 'Enviar regalos', desc: 'Pin/despin en los primeros 3' },
  { command: 'gifts', label: 'Abrir y enviar regalos', desc: 'Las dos cosas en la misma pasada' },
  {
    command: 'hearts',
    label: 'Corazones de compañero',
    desc: 'Recorre los BFU',
    options: [
      { key: 'below-cp', label: 'PC menor a', type: 'number', placeholder: 'todos' },
      { key: 'battles', label: 'Batallas', type: 'number', placeholder: '3' },
      { key: 'max', label: 'Máx. compañeros', type: 'number', placeholder: '40' },
      { key: 'tag', label: 'Etiqueta', type: 'text', placeholder: 'BFU' },
    ],
  },
  {
    command: 'pvp',
    label: 'Evaluar para PvP',
    desc: 'Lee IV y renombra los aptos (S2-99.5%)',
    options: [
      { key: 'search', label: 'Búsqueda', type: 'text', placeholder: 'age0' },
      { key: 'min-percent', label: '% mínimo', type: 'number', placeholder: '99' },
      { key: 'capture', label: 'Capturar en vez de renombrar', type: 'checkbox' },
    ],
  },
];
const byCommand = Object.fromEntries(PROGRAMS.map((p) => [p.command, p]));

const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...children) => {
  const defined = Object.fromEntries(Object.entries(props).filter(([, v]) => v !== undefined));
  const e = Object.assign(document.createElement(tag), defined);
  e.append(...children.filter((c) => c != null));
  return e;
};

// ------------------------------------------------------------------ estado

const STORE_KEY = 'pogo-gui-v2';
const saved = JSON.parse(localStorage.getItem(STORE_KEY) || '{}');
const state = {
  devices: [],
  serial: saved.serial || null,
  profile: saved.profile || null,
  profiles: [],
  totalScreens: 0,
  selected: saved.selected || {},   // { command: true }
  values: saved.values || {},       // { command: { opción: valor } }
  running: [],                      // comandos de la corrida actual, en orden
  run: { state: 'idle', index: -1, total: 0 },
};

$('touch').value = saved.touch || '';
$('continue-on-error').checked = saved.continueOnError ?? true;
$('verbose').checked = saved.verbose ?? true;

function persist() {
  localStorage.setItem(STORE_KEY, JSON.stringify({
    serial: state.serial,
    profile: state.profile,
    selected: state.selected,
    values: state.values,
    touch: $('touch').value,
    continueOnError: $('continue-on-error').checked,
    verbose: $('verbose').checked,
  }));
}
['touch', 'continue-on-error', 'verbose'].forEach((id) => $(id).addEventListener('change', persist));

const busy = () => state.run.state !== 'idle';

// ------------------------------------------------------------- dispositivos

async function refreshDevices() {
  const r = await api.adb.devices();
  $('device-error').hidden = r.ok;
  if (!r.ok) $('device-error').textContent = r.error;
  state.devices = r.devices;
  const ready = state.devices.filter((d) => d.state === 'device');
  if (!ready.some((d) => d.serial === state.serial)) {
    // Si el elegido desapareció, se toma el único conectado (si hay uno solo).
    if (!busy()) state.serial = ready.length === 1 ? ready[0].serial : null;
  }
  renderDevices();
  renderControls();
}

function renderDevices() {
  const list = $('device-list');
  list.replaceChildren();
  if (!state.devices.length) {
    list.append(el('li', { className: 'muted empty' }, 'No hay dispositivos. Conectá uno por USB o emparejá uno inalámbrico.'));
    return;
  }
  for (const d of state.devices) {
    const usable = d.state === 'device';
    const li = el('li', {
      className: `device ${d.serial === state.serial ? 'selected' : ''} ${usable ? '' : 'unusable'}`,
      title: d.serial,
    },
      el('span', { className: 'radio' }),
      el('div', { className: 'device-info' },
        el('div', { className: 'device-name' }, d.model || d.serial),
        el('div', { className: 'device-sub' },
          `${d.wireless ? 'WiFi' : 'USB'} · ${usable ? d.serial : estadoLegible(d.state)}`)),
      d.wireless ? el('button', {
        className: 'icon small', title: 'Desconectar',
        onclick: async (ev) => {
          ev.stopPropagation();
          await api.adb.disconnect(d.serial);
          refreshDevices();
        },
      }, '✕') : null,
    );
    if (usable) {
      li.addEventListener('click', () => {
        if (busy()) return;
        state.serial = d.serial;
        persist();
        renderDevices();
        renderControls();
      });
    }
    list.append(li);
  }
}

function estadoLegible(s) {
  return { unauthorized: 'sin autorizar: aceptá el cartel en el celular', offline: 'offline' }[s] || s;
}

$('refresh-devices').addEventListener('click', refreshDevices);
setInterval(() => { if (!document.hidden) refreshDevices(); }, 4000);

// ------------------------------------------------------- perfil de pantalla

async function refreshProfiles() {
  const r = await api.profiles.list();
  if (!r.ok) {
    $('profile-info').textContent = r.error;
    return;
  }
  state.profiles = r.profiles;
  state.totalScreens = r.total_screens;
  if (!state.profiles.some((p) => p.id === state.profile)) state.profile = r.default;
  const sel = $('profile');
  sel.replaceChildren(...state.profiles.map((p) => el('option', { value: p.id }, p.name)));
  sel.value = state.profile;
  renderProfileInfo();
}

function renderProfileInfo() {
  const p = state.profiles.find((x) => x.id === state.profile);
  if (!p) return;
  const d = p.device || {};
  const size = d.width ? `${d.width}×${d.height}` : '';
  const base = p.based_on ? ` · lo que falta sale de ${p.based_on}` : '';
  $('profile-info').textContent =
    `${[d.model, size].filter(Boolean).join(' · ')} — ${p.trained}/${state.totalScreens} pantallas entrenadas${base}`;
}

$('profile').addEventListener('change', (ev) => {
  state.profile = ev.target.value;
  persist();
  renderProfileInfo();
});

// ---------------------------------------------------------------- emparejar

const pairOut = (text, ok) => {
  const o = $('pair-output');
  o.hidden = false;
  o.textContent = text || (ok ? 'OK' : 'Error');
  o.className = `pair-output ${ok ? 'ok' : 'err'}`;
};

$('open-pair').addEventListener('click', () => {
  $('pair-output').hidden = true;
  $('pair-dialog').showModal();
});

$('do-pair').addEventListener('click', async () => {
  const address = $('pair-address').value.trim();
  const code = $('pair-code').value.trim();
  if (!address || !code) return pairOut('Completá la IP:puerto y el código', false);
  pairOut('Emparejando…', true);
  const r = await api.adb.pair(address, code);
  const ok = r.ok && /success/i.test(r.out);
  pairOut(r.out, ok);
  if (ok) {
    // La IP de conexión es la misma; el puerto es otro (el de "Depuración inalámbrica").
    const ip = address.split(':')[0];
    if (!$('connect-address').value) $('connect-address').value = `${ip}:`;
    $('connect-address').focus();
  }
});

$('do-connect').addEventListener('click', async () => {
  const address = $('connect-address').value.trim();
  if (!/:\d+$/.test(address)) return pairOut('Poné IP:puerto (el de la pantalla Depuración inalámbrica)', false);
  pairOut('Conectando…', true);
  const r = await api.adb.connect(address);
  const ok = r.ok && /connected to/i.test(r.out) && !/cannot|failed/i.test(r.out);
  pairOut(r.out, ok);
  if (ok) {
    state.serial = address;
    persist();
  }
  refreshDevices();
});

$('do-mdns').addEventListener('click', async () => {
  const list = $('mdns-list');
  list.replaceChildren(el('li', { className: 'muted' }, 'Buscando…'));
  const r = await api.adb.mdns();
  list.replaceChildren();
  if (!r.ok) return list.append(el('li', { className: 'error' }, r.error));
  if (!r.services.length) {
    return list.append(el('li', { className: 'muted' },
      'No encontré nada. Dejá abierta la pantalla de Depuración inalámbrica (o el cartel de vinculación) y volvé a buscar.'));
  }
  for (const s of r.services) {
    list.append(el('li', {
      className: 'mdns-item',
      onclick: () => {
        if (s.kind === 'pairing') {
          $('pair-address').value = s.address;
          $('pair-code').focus();
        } else {
          $('connect-address').value = s.address;
        }
      },
    }, el('span', { className: `tag ${s.kind}` }, s.kind === 'pairing' ? 'vincular' : 'conectar'), ` ${s.address} `,
    el('span', { className: 'muted' }, s.name)));
  }
});

// -------------------------------------------------------------------- cola

const selectedPrograms = () => PROGRAMS.filter((p) => state.selected[p.command]);

function renderQueue() {
  const q = $('queue');
  q.replaceChildren();
  const running = busy();
  for (const p of PROGRAMS) {
    const checked = !!state.selected[p.command];
    const values = (state.values[p.command] ||= {});
    const pos = running ? state.running.indexOf(p.command) : -1;
    let cls = `queue-item ${checked ? 'checked' : ''}`;
    if (pos >= 0 && pos === state.run.index) cls += ' current';
    else if (pos >= 0 && pos < state.run.index) cls += ' done';

    const opts = checked ? (p.options || []).map((o) => (o.type === 'checkbox'
      ? el('label', { className: 'opt opt-check' },
        el('input', {
          type: 'checkbox', checked: !!values[o.key], disabled: running,
          onchange: (ev) => { values[o.key] = ev.target.checked; persist(); },
        }),
        el('span', {}, o.label))
      : el('label', { className: 'opt' },
        el('span', {}, o.label),
        el('input', {
          type: o.type, placeholder: o.placeholder, value: values[o.key] ?? '', disabled: running,
          min: o.type === 'number' ? 0 : undefined,
          oninput: (ev) => { values[o.key] = ev.target.value; persist(); },
        })))) : [];

    q.append(el('li', { className: cls },
      el('label', { className: 'qi-main' },
        el('input', {
          type: 'checkbox', className: 'qi-check', checked, disabled: running,
          onchange: (ev) => {
            state.selected[p.command] = ev.target.checked;
            persist();
            renderQueue();
            renderControls();
          },
        }),
        el('div', { className: 'qi-text' },
          el('div', { className: 'qi-label' }, p.label, el('code', {}, p.command)),
          el('div', { className: 'muted small' }, p.desc)),
        pos >= 0 ? el('span', { className: 'qi-step' }, `${pos + 1}/${state.running.length}`) : null),
      opts.length ? el('div', { className: 'qi-opts' }, ...opts) : null));
  }
}

function buildQueue() {
  return selectedPrograms().map((p) => {
    const values = state.values[p.command] || {};
    const args = [];
    for (const o of p.options || []) {
      if (o.type === 'checkbox') {
        if (values[o.key]) args.push(`--${o.key}`);
        continue;
      }
      const v = String(values[o.key] ?? '').trim();
      if (v) args.push(`--${o.key}`, v);
    }
    const extra = args.length ? ` (${args.join(' ')})` : '';
    return { command: p.command, args, label: p.label + extra };
  });
}

// ---------------------------------------------------------------- controles

const STATUS_TEXT = {
  idle: 'Listo', running: 'Corriendo', pausing: 'Pausando…', paused: 'En pausa', stopping: 'Deteniendo…',
};

function renderControls() {
  const s = state.run.state;
  const device = state.devices.find((d) => d.serial === state.serial && d.state === 'device');
  const any = selectedPrograms().length > 0;
  $('btn-run').disabled = s !== 'idle' || !any || !device;
  $('btn-run').title = !device ? 'Elegí un dispositivo' : !any ? 'Marcá al menos un programa' : '';
  $('btn-pause').disabled = !['running', 'pausing', 'paused'].includes(s);
  $('btn-pause').textContent = s === 'paused' || s === 'pausing' ? '▶ RESUME' : '❚❚ PAUSE';
  $('btn-stop').disabled = s === 'idle' || s === 'stopping';
  ['touch', 'profile', 'open-trainer'].forEach((id) => { $(id).disabled = s !== 'idle'; });

  let text = STATUS_TEXT[s] || s;
  if (s !== 'idle' && state.run.index >= 0) text += ` · ${state.run.index + 1}/${state.run.total}`;
  if (s === 'idle' && !device) text = 'Elegí un dispositivo';
  $('status').textContent = text;
  $('status').className = `status ${s}`;
}

$('btn-run').addEventListener('click', () => {
  const queue = buildQueue();
  state.running = queue.map((q) => q.command);
  api.run.start({
    serial: state.serial,
    touch: $('touch').value || null,
    profile: state.profile,
    verbose: $('verbose').checked,
    continueOnError: $('continue-on-error').checked,
    queue,
  });
});
$('btn-pause').addEventListener('click', () => {
  if (state.run.state === 'running') api.run.pause();
  else api.run.resume();
});
$('btn-stop').addEventListener('click', () => api.run.stop());

api.run.onStatus((s) => {
  if (s.state === 'idle' && state.run.state !== 'idle') refreshCaptures();
  state.run = s;
  renderControls();
  renderQueue();
  renderDevices();
});

// -------------------------------------------------------------------- logs

const logEl = $('log');
const MAX_LINES = 5000;

api.run.onLog((e) => {
  const line = el('div', { className: `line lv-${e.level.toLowerCase()}` },
    el('span', { className: 'time' }, e.time),
    el('span', { className: 'lvl' }, e.level),
    e.source && !['pogo', 'gui'].includes(e.source) ? el('span', { className: 'src' }, e.source) : null,
    el('span', { className: 'msg' }, e.text));
  logEl.append(line);
  while (logEl.childElementCount > MAX_LINES) logEl.firstChild.remove();
  if ($('autoscroll').checked) logEl.scrollTop = logEl.scrollHeight;
});
$('clear-log').addEventListener('click', () => logEl.replaceChildren());

// ---------------------------------------------------------------- pestañas

let activeTab = 'logs';
function showTab(tab) {
  activeTab = tab;
  document.querySelectorAll('.tab').forEach((b) => b.classList.toggle('active', b.dataset.tab === tab));
  document.querySelectorAll('[data-for]').forEach((n) => { n.hidden = n.dataset.for !== tab; });
  if (tab === 'captures') refreshCaptures();
}
document.querySelectorAll('.tab').forEach((b) => b.addEventListener('click', () => showTab(b.dataset.tab)));

// ---------------------------------------------------------------- capturas

const capturesEl = $('captures');
let captureItems = [];
let shownCapture = null;

const fmtDate = (iso) => {
  const d = new Date(iso);
  const p = (n) => String(n).padStart(2, '0');
  return `${p(d.getDate())}/${p(d.getMonth() + 1)}/${d.getFullYear()} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
};
const imgUrl = (file) => `pogo-capture://img/${encodeURIComponent(file)}`;
const ivText = (m) => (m.iv ? m.iv.join('/') : '');

async function refreshCaptures() {
  const r = await api.captures.list();
  captureItems = r.ok ? r.items : [];
  const badge = $('captures-count');
  badge.hidden = !captureItems.length;
  badge.textContent = captureItems.length;
  if (activeTab === 'captures') renderCaptures(r.dir);
}

function renderCaptures(dir) {
  capturesEl.replaceChildren();
  if (!captureItems.length) {
    capturesEl.append(el('p', { className: 'muted empty' },
      'Todavía no hay capturas. Corré "Evaluar para PvP" con "Capturar en vez de renombrar" marcado.',
      el('br'), el('span', { className: 'small' }, dir || '')));
    return;
  }
  let day = null;
  let grid = null;
  for (const it of captureItems) {
    const d = fmtDate(it.time).slice(0, 10);
    if (d !== day) {
      day = d;
      grid = el('div', { className: 'capture-grid' });
      capturesEl.append(el('h3', { className: 'capture-day' }, d), grid);
    }
    const m = it.meta || {};
    grid.append(el('button', { className: 'capture-card', type: 'button', onclick: () => openCapture(it) },
      el('img', { src: imgUrl(it.file), loading: 'lazy', alt: m.species || it.file }),
      el('div', { className: 'cc-result' }, m.result || '—'),
      el('div', { className: 'cc-sub' }, [m.species, ivText(m)].filter(Boolean).join(' · ')),
      el('div', { className: 'cc-time muted' }, fmtDate(it.time).slice(11))));
  }
}

function openCapture(it) {
  shownCapture = it;
  const m = it.meta || {};
  $('capture-img').src = imgUrl(it.file);
  $('capture-result').textContent = m.result || it.file;
  $('capture-when').textContent = fmtDate(it.time);
  const rows = [
    ['Especie', m.species], ['Apodo', m.nickname], ['Nivel', m.level], ['PC / PS', m.cp && `${m.cp} / ${m.hp}`],
    ['IV', ivText(m)],
    ['Mejor', m.best && `${m.best.form}: liga ${m.best.league}, puesto ${m.best.rank}, ${m.best.percent}% (nv ${m.best.level}, PC ${m.best.cp})`],
    ...Object.entries(m.leagues || {}).map(([lg, r]) => [`Liga ${lg}`, `${r.form} #${r.rank} · ${r.percent}%`]),
  ].filter(([, v]) => v !== undefined && v !== null && v !== '');
  $('capture-details').replaceChildren(...rows.flatMap(([k, v]) => [el('dt', {}, k), el('dd', {}, String(v))]));
  $('capture-dialog').showModal();
}

$('capture-delete').addEventListener('click', async () => {
  if (!shownCapture || !confirm('¿Borrar esta captura?')) return;
  await api.captures.remove(shownCapture.file);
  $('capture-dialog').close();
  refreshCaptures();
});
$('refresh-captures').addEventListener('click', refreshCaptures);
$('open-captures').addEventListener('click', () => api.captures.openFolder());
// Mientras corre, las capturas nuevas aparecen solas.
setInterval(() => { if (!document.hidden && busy()) refreshCaptures(); }, 5000);

// ------------------------------------------------------------------- inicio

renderQueue();
renderControls();
refreshProfiles();
refreshDevices();
refreshCaptures();
api.run.status().then((s) => { state.run = s; renderControls(); });
