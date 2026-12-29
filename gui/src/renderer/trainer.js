/* global api, state, $, el, refreshProfiles */
'use strict';

// Entrenar un perfil de pantalla: por cada pantalla del juego se captura el celular,
// se aceptan/corrigen las sugerencias (templates y posiciones) y se guarda.

const TR = {
  profile: null,
  status: null,
  screen: null,     // pantalla elegida (de status.screens)
  work: null,       // { templates: {id: box}, coords: {key: valor}, scores: {}, shot, hasShot }
  sel: null,        // id del elemento elegido
  shotImg: null,
  refImg: null,
  drag: null,
  busy: false,
};

const COLORS = ['#4f8cff', '#2fbf71', '#f0b43c', '#ef5a5a', '#b57cff', '#34c6d3', '#ff8a3d', '#e05bb0'];
const KIND_TEXT = { template: 'recuadro', rect: 'zona', point: 'punto', swipe: 'deslizar', dy: 'punto' };
const GROUP_TEXT = { General: 'General (todos los programas)' };

const profUrl = (rel, bust) => (rel
  ? `pogo-profile://f/${rel.split('/').map(encodeURIComponent).join('/')}${bust ? `?t=${bust}` : ''}`
  : null);
const kindOf = (it) => (it.type === 'template' ? 'template' : it.kind);
const items = () => (TR.screen ? TR.screen.items : []);
const colorOf = (it) => COLORS[items().indexOf(it) % COLORS.length];

function msg(text, cls = '') {
  $('tr-msg').textContent = text;
  $('tr-msg').className = `small ${cls || 'muted'}`;
}

function loadImage(url) {
  return new Promise((resolve) => {
    if (!url) return resolve(null);
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => resolve(null);
    img.src = url;
    return undefined;
  });
}

async function call(opts, text) {
  TR.busy = true;
  renderButtons();
  if (text) msg(text);
  try {
    return await api.train({ profile: TR.profile, ...opts });
  } finally {
    TR.busy = false;
    renderButtons();
  }
}

// ------------------------------------------------------------------ perfiles

async function openTrainer() {
  await refreshProfiles();
  const others = state.profiles.filter((p) => p.based_on);
  TR.profile = (others.find((p) => p.id === state.profile) || others[others.length - 1] || {}).id || null;
  renderProfileSelects();
  $('trainer').showModal();
  if (TR.profile) await loadStatus();
  else showNoProfile();
}

function renderProfileSelects() {
  const sel = $('tr-profile');
  sel.replaceChildren(
    el('option', { value: '' }, '— Perfil nuevo —'),
    ...state.profiles.map((p) => el('option', { value: p.id },
      `${p.name} (${p.trained}/${state.totalScreens})${p.based_on ? '' : ' · original'}`)),
  );
  sel.value = TR.profile || '';
  $('tr-new').hidden = !!TR.profile;
  $('tr-delete').hidden = !TR.profile || !(state.profiles.find((p) => p.id === TR.profile) || {}).based_on;
  const base = $('tr-new-base');
  const keep = base.value;
  base.replaceChildren(...state.profiles.map((p) => el('option', { value: p.id }, `Basado en ${p.name}`)));
  if (keep) base.value = keep;
}

function showNoProfile() {
  TR.status = null;
  TR.screen = null;
  TR.work = null;
  $('tr-screens').replaceChildren(el('p', { className: 'muted small' },
    'Creá un perfil para el celular nuevo (arriba a la derecha). Conectalo y elegilo en Dispositivos antes de crear: '
    + 'se guarda su modelo y su resolución.'));
  $('tr-progress').textContent = '';
  $('tr-title').textContent = '';
  $('tr-how').textContent = '';
  $('tr-items').replaceChildren();
  $('tr-ref-name').textContent = '';
  drawAll();
  renderButtons();
  $('tr-new-name').focus();
}

$('tr-profile').addEventListener('change', async (ev) => {
  TR.profile = ev.target.value || null;
  renderProfileSelects();
  if (TR.profile) await loadStatus();
  else showNoProfile();
});

$('tr-new-create').addEventListener('click', async () => {
  const name = $('tr-new-name').value.trim();
  if (!name) return msg('Poné un nombre para el perfil', 'error');
  const r = await call({ action: 'new', profile: null, name, base: $('tr-new-base').value, serial: state.serial },
    'Creando perfil…');
  if (!r.ok) return msg(r.error, 'error');
  $('tr-new-name').value = '';
  TR.profile = r.profile;
  await refreshProfiles();
  renderProfileSelects();
  await loadStatus();
  msg('Perfil creado. Empezá por la primera pantalla.', 'ok');
  return undefined;
});

$('tr-delete').addEventListener('click', async () => {
  if (!TR.profile || !confirm(`¿Borrar el perfil "${TR.profile}" y todo lo entrenado?`)) return;
  const r = await call({ action: 'delete' }, 'Borrando…');
  if (!r.ok) return msg(r.error, 'error');
  TR.profile = null;
  await refreshProfiles();
  renderProfileSelects();
  showNoProfile();
  return undefined;
});

$('tr-close').addEventListener('click', () => $('trainer').close());
$('trainer').addEventListener('close', () => refreshProfiles());
$('open-trainer').addEventListener('click', openTrainer);

// ----------------------------------------------------------------- pantallas

async function loadStatus(keepScreen = true) {
  const r = await call({ action: 'status' }, 'Cargando…');
  if (!r.ok) return msg(r.error, 'error');
  msg('');
  TR.status = r;
  const done = r.screens.filter((s) => s.trained).length;
  $('tr-progress').textContent = `${done}/${r.screens.length} pantallas entrenadas`;
  renderScreens();
  const cur = keepScreen && TR.screen && r.screens.find((s) => s.id === TR.screen.id);
  await selectScreen((cur || r.screens.find((s) => !s.trained) || r.screens[0]).id);
  return undefined;
}

function renderScreens() {
  const nav = $('tr-screens');
  nav.replaceChildren();
  let group = null;
  for (const s of TR.status.screens) {
    if (s.group !== group) {
      group = s.group;
      nav.append(el('h4', {}, GROUP_TEXT[group] || group));
    }
    nav.append(el('button', {
      type: 'button',
      className: `tr-screen ${s.trained ? 'done' : ''} ${TR.screen && TR.screen.id === s.id ? 'current' : ''}`,
      onclick: () => selectScreen(s.id),
    }, el('span', { className: 'tr-mark' }, s.trained ? '✓' : '○'), s.title));
  }
}

async function selectScreen(id) {
  const s = TR.status.screens.find((x) => x.id === id);
  TR.screen = s;
  const work = { templates: {}, coords: {}, scores: {}, shot: s.shot_img, hasShot: /\/shots\//.test(s.shot_img || '') };
  for (const it of s.items) {
    if (it.type === 'template' && it.box) work.templates[it.id] = it.box;
    if (it.type === 'coord' && it.value != null) work.coords[it.id] = it.value;
  }
  TR.work = work;
  TR.sel = (s.items.find((it) => !hasValue(it)) || s.items[0] || {}).id || null;
  $('tr-title').textContent = s.title;
  $('tr-how').textContent = s.how;
  $('tr-ref-name').textContent = s.ref_profile;
  renderScreens();
  const t = Date.now();
  [TR.refImg, TR.shotImg] = await Promise.all([loadImage(profUrl(s.ref_img)), loadImage(profUrl(work.shot, t))]);
  renderItems();
  drawAll();
  renderButtons();
  msg(s.trained ? 'Ya entrenada: podés volver a capturarla para corregirla.' : '');
}

// ----------------------------------------------------------------- elementos

function hasValue(it) {
  if (!TR.work) return false;
  return it.type === 'template' ? !!TR.work.templates[it.id] : TR.work.coords[it.id] != null;
}

function renderItems() {
  const ul = $('tr-items');
  ul.replaceChildren();
  for (const it of items()) {
    const ok = hasValue(it);
    const score = TR.work.scores[it.id];
    let st = ok ? '✓' : it.optional ? 'opcional' : 'falta';
    if (ok && typeof score === 'number') st = `✓ ${score.toFixed(2)}`;
    if (!ok && typeof score === 'number') st = `no lo encontré (${score.toFixed(2)})`;
    ul.append(el('li', {
      className: `tr-item ${TR.sel === it.id ? 'sel' : ''} ${ok ? 'ok' : ''}`,
      onclick: () => { TR.sel = it.id; renderItems(); drawAll(); },
    },
    swatch(colorOf(it)),
    it.type === 'template' && it.base_img ? el('img', { className: 'tr-thumb', src: profUrl(it.base_img), alt: '' }) : null,
    el('div', { className: 'tr-item-text' },
      el('div', {}, it.label, it.optional ? el('span', { className: 'muted' }, ' (variante)') : null),
      el('div', { className: 'muted small' }, `${KIND_TEXT[kindOf(it)]}${it.type === 'template' ? ' · template' : ''}`)),
    el('span', { className: `tr-state ${ok ? 'ok' : ''}` }, st),
    ok ? el('button', {
      type: 'button', className: 'icon small', title: 'Quitar',
      onclick: (ev) => {
        ev.stopPropagation();
        if (it.type === 'template') delete TR.work.templates[it.id];
        else delete TR.work.coords[it.id];
        renderItems();
        drawAll();
      },
    }, '✕') : null));
  }
}

function swatch(color) {
  const e = el('span', { className: 'tr-swatch' });
  e.style.background = color;
  return e;
}

function selectNextMissing() {
  const list = items();
  const i = list.findIndex((it) => it.id === TR.sel);
  const next = [...list.slice(i + 1), ...list.slice(0, i)].find((it) => !hasValue(it) && !it.optional);
  if (next) TR.sel = next.id;
}

// ------------------------------------------------------------------- dibujo

function fit(canvas, img, wrap) {
  const W = img ? img.naturalWidth : 1080;
  const H = img ? img.naturalHeight : 2400;
  const s = Math.min(wrap.clientWidth / W, wrap.clientHeight / H);
  canvas.width = Math.max(1, Math.round(W * s));
  canvas.height = Math.max(1, Math.round(H * s));
}

function arrow(ctx, x1, y1, x2, y2) {
  ctx.beginPath();
  ctx.moveTo(x1, y1);
  ctx.lineTo(x2, y2);
  ctx.stroke();
  const a = Math.atan2(y2 - y1, x2 - x1);
  ctx.beginPath();
  ctx.moveTo(x2, y2);
  ctx.lineTo(x2 - 12 * Math.cos(a - 0.45), y2 - 12 * Math.sin(a - 0.45));
  ctx.lineTo(x2 - 12 * Math.cos(a + 0.45), y2 - 12 * Math.sin(a + 0.45));
  ctx.closePath();
  ctx.fill();
}

// getVal(it) -> recuadro del template o valor de la coordenada (normalizados)
function drawOverlays(canvas, img, getVal) {
  const ctx = canvas.getContext('2d');
  const w = canvas.width;
  const h = canvas.height;
  ctx.clearRect(0, 0, w, h);
  if (img) ctx.drawImage(img, 0, 0, w, h);
  else {
    ctx.fillStyle = '#0d0f14';
    ctx.fillRect(0, 0, w, h);
  }
  const boxOf = (stem) => {
    const it = items().find((x) => x.id === stem);
    return it ? getVal(it) : null;
  };
  for (const it of items()) {
    const v = getVal(it);
    if (v == null) continue;
    const sel = it.id === TR.sel;
    const c = colorOf(it);
    ctx.strokeStyle = c;
    ctx.fillStyle = c;
    ctx.lineWidth = sel ? 3 : 1.5;
    ctx.globalAlpha = sel ? 1 : 0.75;
    ctx.setLineDash([]);
    const k = kindOf(it);
    if (k === 'template') {
      ctx.strokeRect(v[0] * w, v[1] * h, v[2] * w, v[3] * h);
    } else if (k === 'rect') {
      ctx.setLineDash([6, 4]);
      ctx.strokeRect(v[0] * w, v[1] * h, (v[2] - v[0]) * w, (v[3] - v[1]) * h);
    } else if (k === 'point' || k === 'dy') {
      let x;
      let y;
      if (k === 'dy') {
        const a = boxOf(it.anchor);
        if (!a) continue;
        x = (a[0] + a[2] / 2) * w;
        y = (a[1] + a[3] / 2 + v) * h;
      } else {
        x = v[0] * w;
        y = v[1] * h;
      }
      ctx.beginPath();
      ctx.arc(x, y, sel ? 9 : 7, 0, Math.PI * 2);
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(x, y, 2.5, 0, Math.PI * 2);
      ctx.fill();
    } else if (k === 'swipe') {
      arrow(ctx, v[0] * w, v[1] * h, v[2] * w, v[3] * h);
    }
  }
  ctx.globalAlpha = 1;
  ctx.setLineDash([]);
}

function drawAll() {
  const ref = $('tr-ref');
  const shot = $('tr-canvas');
  fit(ref, TR.refImg, ref.parentElement);
  fit(shot, TR.shotImg, shot.parentElement);
  drawOverlays(ref, TR.refImg, (it) => (it.type === 'template' ? it.base_box : it.base_value));
  if (TR.work) {
    drawOverlays(shot, TR.shotImg, (it) => (it.type === 'template' ? TR.work.templates[it.id] : TR.work.coords[it.id]));
  } else {
    drawOverlays(shot, null, () => null);
  }
  $('tr-empty').hidden = !!TR.shotImg || !TR.screen;
  shot.hidden = !TR.shotImg;
  if (TR.drag && TR.drag.moved) {
    const ctx = shot.getContext('2d');
    const it = items().find((x) => x.id === TR.sel);
    const { x0, y0, x1, y1 } = TR.drag;
    ctx.strokeStyle = it ? colorOf(it) : '#fff';
    ctx.fillStyle = ctx.strokeStyle;
    ctx.lineWidth = 2;
    if (it && kindOf(it) === 'swipe') arrow(ctx, x0 * shot.width, y0 * shot.height, x1 * shot.width, y1 * shot.height);
    else ctx.strokeRect(x0 * shot.width, y0 * shot.height, (x1 - x0) * shot.width, (y1 - y0) * shot.height);
  }
}
window.addEventListener('resize', () => { if ($('trainer').open) drawAll(); });

// ------------------------------------------------------------------- mouse

const canvasEl = $('tr-canvas');
const norm = (ev) => {
  const r = canvasEl.getBoundingClientRect();
  return [Math.min(1, Math.max(0, (ev.clientX - r.left) / r.width)),
    Math.min(1, Math.max(0, (ev.clientY - r.top) / r.height))];
};
const r4 = (v) => Math.round(v * 10000) / 10000;

canvasEl.addEventListener('mousedown', (ev) => {
  if (!TR.work || !TR.sel || !TR.work.hasShot) return;
  const [x, y] = norm(ev);
  TR.drag = { x0: x, y0: y, x1: x, y1: y, moved: false };
});
window.addEventListener('mousemove', (ev) => {
  if (!TR.drag) return;
  const [x, y] = norm(ev);
  TR.drag.x1 = x;
  TR.drag.y1 = y;
  TR.drag.moved = TR.drag.moved || Math.hypot(x - TR.drag.x0, y - TR.drag.y0) > 0.004;
  drawAll();
});
window.addEventListener('mouseup', () => {
  const d = TR.drag;
  TR.drag = null;
  if (!d) return;
  const it = items().find((x) => x.id === TR.sel);
  if (!it) return;
  const k = kindOf(it);
  const [xa, xb] = [Math.min(d.x0, d.x1), Math.max(d.x0, d.x1)];
  const [ya, yb] = [Math.min(d.y0, d.y1), Math.max(d.y0, d.y1)];
  let ok = true;
  if (k === 'template') {
    if (xb - xa < 0.008 || yb - ya < 0.004) ok = false;
    else TR.work.templates[it.id] = [r4(xa), r4(ya), r4(xb - xa), r4(yb - ya)];
  } else if (k === 'rect') {
    if (xb - xa < 0.008 || yb - ya < 0.004) ok = false;
    else TR.work.coords[it.id] = [r4(xa), r4(ya), r4(xb), r4(yb)];
  } else if (k === 'point') {
    TR.work.coords[it.id] = [r4(d.x1), r4(d.y1)];
  } else if (k === 'dy') {
    const a = TR.work.templates[it.anchor];
    if (!a) {
      msg(`Primero marcá "${it.anchor}" (este punto se mide desde ahí)`, 'error');
      ok = false;
    } else {
      TR.work.coords[it.id] = r4(d.y1 - (a[1] + a[3] / 2));
    }
  } else if (k === 'swipe') {
    if (!d.moved) {
      msg('Para un deslizamiento arrastrá desde donde empieza hasta donde termina', 'error');
      ok = false;
    } else {
      const ms = (TR.work.coords[it.id] || it.base_value || [])[4] || 300;
      TR.work.coords[it.id] = [r4(d.x0), r4(d.y0), r4(d.x1), r4(d.y1), ms];
    }
  }
  if (ok) {
    delete TR.work.scores[it.id];
    selectNextMissing();
  }
  renderItems();
  drawAll();
});

// ----------------------------------------------------------------- acciones

function renderButtons() {
  const has = !!(TR.profile && TR.screen);
  $('tr-shot').disabled = TR.busy || !has;
  $('tr-shot').title = state.serial ? '' : 'Elegí un dispositivo en la barra lateral';
  $('tr-save').disabled = TR.busy || !has || !(TR.work && TR.work.hasShot);
  $('tr-check').disabled = TR.busy || !has || !(TR.screen && TR.screen.trained && TR.work && TR.work.hasShot);
  $('tr-new-create').disabled = TR.busy;
}

$('tr-shot').addEventListener('click', async () => {
  if (!state.serial) return msg('Elegí un dispositivo en la barra lateral (Dispositivos)', 'error');
  const screenId = TR.screen.id;
  const r = await call({ action: 'shot', screen: screenId, serial: state.serial }, 'Capturando y buscando…');
  if (!r.ok) return msg(r.error, 'error');
  if (!TR.screen || TR.screen.id !== screenId) return undefined;
  const w = TR.work;
  w.shot = r.shot_img;
  w.hasShot = true;
  w.templates = {};
  w.scores = {};
  for (const [id, f] of Object.entries(r.templates)) {
    w.scores[id] = f.score;
    if (f.box) w.templates[id] = f.box;
  }
  w.coords = { ...r.coords };
  TR.shotImg = await loadImage(profUrl(r.shot_img, Date.now()));
  const tpls = items().filter((it) => it.type === 'template');
  const found = tpls.filter((it) => w.templates[it.id]).length;
  TR.sel = (items().find((it) => !hasValue(it) && !it.optional) || items()[0] || {}).id || null;
  renderItems();
  drawAll();
  renderButtons();
  msg(`Encontré ${found}/${tpls.length} templates (escala ${r.scale}). Revisá todo contra la referencia, `
    + 'corregí lo que haga falta y guardá.', found === tpls.length ? 'ok' : 'warn');
  return undefined;
});

$('tr-save').addEventListener('click', async () => {
  const w = TR.work;
  const payload = { templates: w.templates, coords: w.coords };
  const r = await call({ action: 'save', screen: TR.screen.id, payload }, 'Guardando…');
  if (!r.ok) return msg(r.error, 'error');
  const prev = TR.screen.id;
  await loadStatus(true);
  if (r.trained) {
    const list = TR.status.screens;
    const i = list.findIndex((s) => s.id === prev);
    const next = [...list.slice(i + 1), ...list.slice(0, i)].find((s) => !s.trained);
    if (next) await selectScreen(next.id);
    msg(next ? `"${list[i].title}" guardada. Siguiente: ${next.title}.` : '¡Listo! Todas las pantallas entrenadas.', 'ok');
  } else {
    msg(`Guardado, pero faltan: ${r.missing.join(', ')}`, 'warn');
  }
  refreshProfiles();
  return undefined;
});

$('tr-check').addEventListener('click', async () => {
  const r = await call({ action: 'check', screen: TR.screen.id }, 'Probando…');
  if (!r.ok) return msg(r.error, 'error');
  Object.assign(TR.work.scores, Object.fromEntries(Object.entries(r.scores).filter(([, v]) => v != null)));
  renderItems();
  const bad = Object.entries(r.scores).filter(([, v]) => v != null && v < 0.85).map(([k]) => k);
  msg(bad.length ? `Con score bajo (< 0.85): ${bad.join(', ')}` : 'Todos los templates se reconocen bien.',
    bad.length ? 'warn' : 'ok');
  return undefined;
});
