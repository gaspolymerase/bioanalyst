// Schematics (benchanalyst/schematics/, web_schematics.py): experiment designs, gene and protein maps, working models
// concept figures and graphical abstracts, drawn from a spec (the figure's logic) by the server's layouts, in a style the scientist picks.
//
// #/schematics            start from a template, describe it to the lab's model, rebuild from an example figure, or
//                         open a saved one (or an SVG exported from here: its spec travels inside)
// #/schematics/<slug>     the editor: the element library on the left (drag an element onto the figure), the figure in
//                         the middle (click to select, drag to move, Delete to remove, double-click to rename), the
//                         inspector on the right (Element, Style, Describe, Spec, Checks, Example). Every change is a
//                         change to the spec, saved a moment later; Undo goes back one save. Export gives the
//                         editable SVG (layers, ids, real text) or a 300/600 dpi PNG.
// Plain ES module; app.js routes here and lends its helpers through window.BA.
import { icon } from './icons.js';

const BA = () => window.BA;
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const enc = encodeURIComponent;
const $ = (s, r = document) => r.querySelector(s);
const KIND_NAME = { experiment: 'Experiment design', sequence: 'Gene, protein and construct maps', model: 'Working models', concept: 'Concepts and claims', abstract: 'Graphical abstracts (Cell first-page models)', argument: 'Claim and evidence (a claim panel over evidence charts)' };
const KIND_SHORT = { experiment: 'Experiment', sequence: 'Sequence map', model: 'Working model', concept: 'Concept', abstract: 'Graphical abstract', argument: 'Claim and evidence' };
const STATES = [['phospho', 'P'], ['ubiquitin', 'Ub'], ['acetyl', 'Ac'], ['methyl', 'Me']];
const PT_PER_MM = 72 / 25.4;

const E = {
  sys: null, slug: null, spec: null, res: null, sel: null, tab: 'element', canUndo: false,
  saveTimer: null, renderTimer: null, renderSeq: 0, drag: null, libQuery: '', libCat: '', thumbs: {},
};

async function system() {
  if (!E.sys) E.sys = await BA().api('/api/schematics/system');
  return E.sys;
}
const glyphUrl = (name, style, w = 36) => `${BA().state.api}/api/schematics/glyph/${enc(name)}.svg?style=${enc(style || 'conjecture')}&w=${w}`;
const styleKey = (s) => (typeof s === 'string' ? s : (s && (s.key || s.base)) || 'conjecture');
function clone(o) { return JSON.parse(JSON.stringify(o)); }

// ================================================================== the list page
export async function renderSchematicsList() {
  const { main, api } = BA();
  main().innerHTML = `<div class="page sch-page"><div class="page-head"><h1>Schematics</h1></div>
    <div class="page-meta">Experiment designs, gene and protein maps, working models, concept figures (claims, study overviews), square graphical abstracts in Cell's arrangements, and claim-and-evidence figures (a claim panel over small evidence charts, with what is proposed dashed). Each is drawn from its logic (what is in it and how the parts relate), so it restyles in one click and every element stays editable, here and in Illustrator, Inkscape or Figma.</div>
    <div class="sch-start">
      <section class="sch-card sch-describe"><h3>${icon('message-square', 16)} Describe it</h3>
        <textarea id="sch-desc" rows="4" placeholder="e.g. C57BL/6 mice, vehicle or drug X daily from day 7 to 21 after MC38 tumour injection; harvest on day 21 for flow cytometry and scRNA-seq"></textarea>
        <div class="sch-row"><select id="sch-desc-kind"><option value="">Any kind</option>${Object.entries(KIND_SHORT).map(([k, v]) => `<option value="${k}">${v}</option>`).join('')}</select>
        <span class="grow"></span><button class="btn primary" data-act="draft">${icon('zap', 14)} Draft with the model</button></div>
        <div class="hint">Your chosen model (Settings › Model) writes the spec; the app lays it out. Small local models work too.</div></section>
      <section class="sch-card sch-example" id="sch-drop"><h3>${icon('image', 16)} From an example</h3>
        <div class="sch-dropzone" tabindex="0">Drop a figure you like here, paste it, or <label class="link">choose a file<input type="file" accept="image/*" id="sch-file" hidden></label></div>
        <div id="sch-card-out"></div></section>
      <section class="sch-card"><h3>${icon('folder-open', 16)} Open an exported SVG</h3>
        <p class="hint">An SVG exported from Schematics carries its spec, so it opens again fully editable.</p>
        <label class="btn">${icon('folder-input', 14)} Choose SVG…<input type="file" accept=".svg,image/svg+xml" id="sch-open" hidden></label></section>
    </div>
    <div id="sch-saved"></div>
    <div id="sch-templates"><p class="empty">Loading…</p></div></div>`;
  bindListPage();
  let sys, saved;
  try { [sys, saved] = await Promise.all([system(), api('/api/schematics')]); } catch (e) {
    $('#sch-templates').innerHTML = `<div class="error-box">${esc(e.message)}</div>`; return;
  }
  const sv = saved.schematics || [];
  $('#sch-saved').innerHTML = sv.length ? `<h2 class="sch-h">Your schematics</h2><div class="sch-grid">${sv.map((s) => `
    <a class="sch-tile" href="#/schematics/${enc(s.slug)}"><span class="sch-thumb" data-thumb-slug="${esc(s.slug)}"></span>
      <b>${esc(s.title)}</b><span class="hint">${esc(KIND_SHORT[s.kind] || s.kind)}</span></a>`).join('')}</div>` : '';
  const by = {};
  for (const t of sys.templates) (by[t.kind] = by[t.kind] || []).push(t);
  $('#sch-templates').innerHTML = Object.keys(KIND_NAME).filter((k) => by[k]).map((k) => `<h2 class="sch-h">${esc(KIND_NAME[k])}</h2>
    <div class="sch-grid">${by[k].map((t) => `<button class="sch-tile" data-template="${esc(t.id)}">
      <span class="sch-thumb" data-thumb-template="${esc(t.id)}"></span><b>${esc(t.name)}</b><span class="hint">${esc(t.use)}</span></button>`).join('')}</div>`).join('');
  loadThumbs();
}

async function loadThumbs() {
  const { api } = BA();
  for (const el of document.querySelectorAll('[data-thumb-template],[data-thumb-slug]')) {
    const key = el.dataset.thumbTemplate ? `t:${el.dataset.thumbTemplate}` : `s:${el.dataset.thumbSlug}`;
    if (E.thumbs[key]) { el.innerHTML = E.thumbs[key]; continue; }
    try {
      let spec;
      if (el.dataset.thumbTemplate) spec = (await api('/api/schematics/template-spec/' + enc(el.dataset.thumbTemplate)).catch(() => null))?.spec;
      if (el.dataset.thumbSlug) spec = (await api('/api/schematics/' + enc(el.dataset.thumbSlug))).spec;
      if (!spec) continue;
      const r = await api('/api/schematics/render', { method: 'POST', json: { spec } });
      E.thumbs[key] = r.svg;
      if (el.isConnected) el.innerHTML = r.svg;
    } catch { /* a thumbnail is not worth an error */ }
  }
}

function bindListPage() {
  const root = $('.sch-page');
  root.addEventListener('click', async (e) => {
    const t = e.target.closest('[data-template],[data-act]');
    if (!t) return;
    const { api, go, toast } = BA();
    if (t.dataset.template) {
      try { const r = await api('/api/schematics', { method: 'POST', json: { template: t.dataset.template } }); go(`#/schematics/${enc(r.slug)}`); } catch (err) { toast(err.message, true); }
    } else if (t.dataset.act === 'draft') {
      const desc = $('#sch-desc').value.trim();
      if (!desc) { toast('Describe the figure first', true); return; }
      t.disabled = true; t.innerHTML = `${icon('loader-circle', 14)} Drafting…`;
      try {
        const d = await api('/api/schematics/draft', { method: 'POST', json: { description: desc, kind: $('#sch-desc-kind').value || null } });
        const r = await api('/api/schematics', { method: 'POST', json: { spec: d.spec } });
        if (d.problems.length || d.notes.length) toast(`Drafted, with ${d.problems.length + d.notes.length} note${d.problems.length + d.notes.length > 1 ? 's' : ''}: see Checks`);
        go(`#/schematics/${enc(r.slug)}`);
      } catch (err) { toast(err.message, true); t.disabled = false; t.innerHTML = `${icon('zap', 14)} Draft with the model`; }
    } else if (t.dataset.act === 'start-from-card') {
      const card = E.lastCard;
      try {
        const st = await api('/api/schematics/styles', { method: 'POST', json: { card, name: $('#sch-style-name')?.value || 'From example' } });
        E.sys = null;
        const tpl = (await system()).templates.find((x) => x.kind === card.kind_guess) || (await system()).templates[0];
        const base = await api('/api/schematics/template-spec/' + enc(tpl.id));
        const r = await api('/api/schematics', { method: 'POST', json: { spec: { ...base.spec, style: st.key, title: 'From example' } } });
        go(`#/schematics/${enc(r.slug)}`);
      } catch (err) { toast(err.message, true); }
    } else if (t.dataset.act === 'save-card-style') {
      try { const st = await api('/api/schematics/styles', { method: 'POST', json: { card: E.lastCard, name: $('#sch-style-name')?.value || 'From example' } }); E.sys = null; toast(`Saved as the lab style “${st.name}”`); } catch (err) { toast(err.message, true); }
    }
  });
  const drop = $('#sch-drop');
  bindImageDrop(drop, async (blob) => {
    const out = $('#sch-card-out');
    out.innerHTML = '<p class="hint">Reading the figure…</p>';
    try { E.lastCard = await postImage(blob); out.innerHTML = cardHtml(E.lastCard, true); paintSwatches(out); } catch (err) { out.innerHTML = `<div class="error-box">${esc(err.message)}</div>`; }
  });
  $('#sch-open').addEventListener('change', async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    const { api, go, toast } = BA();
    try {
      const d = await api('/api/schematics/open-svg', { method: 'POST', json: { svg: await f.text() } });
      const r = await api('/api/schematics', { method: 'POST', json: { spec: d.spec } });
      go(`#/schematics/${enc(r.slug)}`);
    } catch (err) { toast(err.message, true); }
  });
}

function bindImageDrop(zone, onImage) {
  const file = zone.querySelector('input[type=file]');
  if (file) file.addEventListener('change', () => file.files[0] && onImage(file.files[0]));
  zone.addEventListener('dragover', (e) => { if ([...e.dataTransfer.types].includes('Files')) { e.preventDefault(); zone.classList.add('over'); } });
  zone.addEventListener('dragleave', () => zone.classList.remove('over'));
  zone.addEventListener('drop', (e) => {
    zone.classList.remove('over');
    const f = [...(e.dataTransfer.files || [])].find((x) => x.type.startsWith('image/'));
    if (f) { e.preventDefault(); onImage(f); }
  });
  zone.addEventListener('paste', (e) => {
    const it = [...(e.clipboardData?.items || [])].find((x) => x.type.startsWith('image/'));
    if (it) { e.preventDefault(); onImage(it.getAsFile()); }
  });
}

async function postImage(blob) {
  const { state } = BA();
  const headers = { 'content-type': blob.type || 'image/png' };
  if (state.token) headers['X-BenchAnalyst-Token'] = state.token;
  const r = await fetch(`${state.api}/api/schematics/example`, { method: 'POST', headers, body: blob });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.detail || `HTTP ${r.status}`);
  return d;
}

// the app's CSP refuses inline style attributes, so swatch colours are set through the CSSOM
function paintSwatches(root = document) {
  root.querySelectorAll('[data-swatch]').forEach((n) => { n.style.background = n.dataset.swatch; });
}
function cardHtml(c, onList) {
  const sw = (c.palette || []).map((p) => `<span class="sch-swatch" data-swatch="${esc(p.hex)}" title="${esc(p.hex)} · ${Math.round(p.share * 100)}%"></span>`).join('');
  const base = (E.sys?.styles || []).find((s) => s.key === c.style.base);
  return `<div class="sch-found"><div class="sch-found-row"><span class="sch-swatch big" data-swatch="${esc(c.background)}" title="Background ${esc(c.background)}"></span>${sw || '<span class="hint">No colours: line art</span>'}</div>
    <dl class="sch-facts"><dt>Looks like</dt><dd>${esc(KIND_SHORT[c.kind_guess] || c.kind_guess)} · closest style <b>${esc(base ? base.name : c.style.base)}</b></dd>
    <dt>Shapes</dt><dd>${c.gradient ? 'shaded' : 'flat'}, ${c.outline === 'none' ? 'no outlines' : 'outlined'} · ${Math.round(c.density * 100)}% of the page used</dd>
    ${c.grid ? `<dt>Panels</dt><dd>${esc(c.grid.text || '')}</dd>` : ''}
    ${(c.notes || []).map((n) => `<dt></dt><dd>${esc(n)}</dd>`).join('')}</dl>
    <div class="callout subtle">${icon('info', 14)} <span>${esc(c.vision?.text || '')}</span></div>
    <div class="sch-row"><input id="sch-style-name" value="From example" aria-label="Style name">
    ${onList ? `<button class="btn" data-act="save-card-style">Save as lab style</button><button class="btn primary" data-act="start-from-card">Start a ${esc((KIND_SHORT[c.kind_guess] || '').toLowerCase())} in this style</button>`
    : `<button class="btn primary" data-act="apply-card">Use this style here</button>`}</div></div>`;
}

// ================================================================== the editor
export async function renderSchematicEditor(slug) {
  const { main, api } = BA();
  main().innerHTML = '<div class="page"><p class="empty">Loading…</p></div>';
  let rec;
  try { [rec] = await Promise.all([api('/api/schematics/' + enc(slug)), system()]); } catch (e) {
    main().innerHTML = `<div class="page"><div class="error-box">${esc(e.message)}</div><p><a href="#/schematics">All schematics</a></p></div>`; return;
  }
  Object.assign(E, { slug, spec: rec.spec, canUndo: rec.can_undo, sel: null, res: null });
  main().innerHTML = `<div class="sch-editor">
    <header class="sch-bar">
      <a class="icon-btn sch-back" href="#/schematics" title="All schematics" aria-label="All schematics">${icon('chevron-right', 16)}</a>
      <input class="sch-title" id="sch-title" value="${esc(E.spec.title || '')}" placeholder="Untitled ${esc((KIND_SHORT[E.spec.kind] || '').toLowerCase())}" aria-label="Title">
      <span class="chip">${esc(KIND_SHORT[E.spec.kind] || E.spec.kind)}</span>
      <select id="sch-size" title="Page size">${Object.entries(E.sys.sizes).map(([k, v]) => `<option value="${k}" ${E.spec.size?.preset === k ? 'selected' : ''}>${esc(v.name)}${v.verified ? '' : ' (confirm)'}</option>`).join('')}</select>
      <span class="grow"></span><span class="hint" id="sch-saved-state"></span>
      <button class="icon-btn" data-act="undo" title="Undo" aria-label="Undo" ${E.canUndo ? '' : 'disabled'}>${icon('undo-2', 16)}</button>
      <div class="sch-export"><button class="btn" data-act="export-menu">${icon('download', 14)} Export</button>
        <div class="sch-menu" hidden><button data-act="export-svg">SVG (editable: layers, ids, text)</button><button data-act="export-png" data-dpi="300">PNG, 300 dpi</button><button data-act="export-png" data-dpi="600">PNG, 600 dpi</button><button data-act="copy-svg">Copy SVG</button></div></div>
    </header>
    <aside class="sch-lib"><input type="search" id="sch-lib-q" placeholder="Search elements" aria-label="Search elements">
      <select id="sch-lib-cat" aria-label="Category"><option value="">All categories</option>${Object.entries(E.sys.categories).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select>
      <div class="sch-lib-list" id="sch-lib-list"></div>
      <div class="hint">Drag an element onto the figure.</div></aside>
    <section class="sch-canvas-wrap"><div class="sch-canvas" id="sch-canvas" tabindex="0"></div></section>
    <aside class="sch-insp"><nav class="sch-tabs">${[['element', 'Element'], ['style', 'Style'], ['describe', 'Describe'], ['spec', 'Spec'], ['checks', 'Checks'], ['example', 'Example']].map(([k, l]) => `<button data-tab="${k}" class="${E.tab === k ? 'on' : ''}">${l}</button>`).join('')}</nav>
      <div class="sch-tab-body" id="sch-tab-body"></div></aside></div>`;
  renderLibrary();
  bindEditor();
  await doRender();
  renderTab();
}

function renderLibrary() {
  const q = E.libQuery.toLowerCase(), cat = E.libCat;
  const st = styleKey(E.spec.style);
  // clip-art (tier "extra") is shown only when searched for by name; variants come after their parent
  const list = E.sys.glyphs.filter((g) => (!cat || g.category === cat) && (q || g.tier !== 'extra') && (!q || g.name.includes(q) || g.label.toLowerCase().includes(q) || (g.aliases || []).some((a) => a.includes(q))))
    .sort((a, b) => ((a.parent || a.name).localeCompare(b.parent || b.name)) || ((a.parent ? 1 : 0) - (b.parent ? 1 : 0)));
  const by = {};
  for (const g of list) (by[g.category] = by[g.category] || []).push(g);
  $('#sch-lib-list').innerHTML = Object.entries(by).map(([c, gs]) => `<div class="sch-lib-cat">${esc(E.sys.categories[c] || c)}</div>
    <div class="sch-lib-grid">${gs.map((g) => `<div class="sch-lib-item" draggable="true" data-glyph="${esc(g.name)}" title="${esc(g.label)}${g.license && g.source !== 'built-in' ? ` · ${esc(g.license)}` : ''}">
      <img src="${glyphUrl(g.name, st)}" alt="" loading="lazy"><span>${esc(g.label)}</span></div>`).join('')}</div>`).join('') || '<p class="hint">No element matches.</p>';
}

// ------------------------------------------------------------------ rendering and saving
function changed(opts = {}) {
  clearTimeout(E.renderTimer);
  E.renderTimer = setTimeout(doRender, opts.now ? 0 : 120);
  clearTimeout(E.saveTimer);
  $('#sch-saved-state') && ($('#sch-saved-state').textContent = 'Editing…');
  E.saveTimer = setTimeout(save, 700);
}

async function save() {
  const { api, toast } = BA();
  try {
    const r = await api('/api/schematics/' + enc(E.slug), { method: 'PUT', json: { spec: E.spec } });
    E.canUndo = r.can_undo;
    const u = $('[data-act=undo]'); if (u) u.disabled = !E.canUndo;
    const s = $('#sch-saved-state'); if (s) s.textContent = 'Saved';
  } catch (e) { toast(`Not saved: ${e.message}`, true); }
}

async function doRender() {
  const seq = ++E.renderSeq;
  const { api } = BA();
  let r;
  try { r = await api('/api/schematics/render', { method: 'POST', json: { spec: E.spec } }); } catch (e) {
    $('#sch-canvas').innerHTML = `<div class="error-box">${esc(e.message)}</div>`; return;
  }
  if (seq !== E.renderSeq) return;
  E.res = r;
  E.spec = r.spec;                  // the normalized spec (ids filled): edits address elements by these ids
  const c = $('#sch-canvas');
  if (!c) return;
  c.innerHTML = r.svg;
  const svg = c.querySelector('svg');
  svg.removeAttribute('width'); svg.removeAttribute('height');
  svg.style.aspectRatio = `${r.w_pt} / ${r.h_pt}`;
  markSelection();
  if (E.tab === 'checks') renderTab();
}

function markSelection() {
  const svg = $('#sch-canvas svg');
  if (!svg) return;
  svg.querySelectorAll('.sch-selbox').forEach((n) => n.remove());
  if (!E.sel) return;
  const el = svg.querySelector(`[id="${CSS.escape(E.sel)}"]`);
  if (!el) return;
  try {
    const b = el.getBBox();
    const m = el.getCTM && svg.getCTM ? svg.getCTM().inverse().multiply(el.getCTM()) : null;
    const r = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
    const p = svg.createSVGPoint();
    const pts = [[b.x, b.y], [b.x + b.width, b.y], [b.x, b.y + b.height], [b.x + b.width, b.y + b.height]].map(([x, y]) => { p.x = x; p.y = y; return m ? p.matrixTransform(m) : { x, y }; });
    const xs = pts.map((q) => q.x), ys = pts.map((q) => q.y);
    r.setAttribute('x', Math.min(...xs) - 2); r.setAttribute('y', Math.min(...ys) - 2);
    r.setAttribute('width', Math.max(...xs) - Math.min(...xs) + 4); r.setAttribute('height', Math.max(...ys) - Math.min(...ys) + 4);
    r.setAttribute('class', 'sch-selbox');
    svg.appendChild(r);
  } catch { /* not rendered yet */ }
}

// ------------------------------------------------------------------ the spec as data
function findObj(id, node = E.spec, parent = null, key = null) {
  if (Array.isArray(node)) {
    for (let i = 0; i < node.length; i++) { const r = findObj(id, node[i], node, i); if (r) return r; }
  } else if (node && typeof node === 'object') {
    if (node.id === id && parent) return { obj: node, arr: parent, idx: key };
    for (const [k, v] of Object.entries(node)) { if (k === 'overrides') continue; if (v && typeof v === 'object') { const r = findObj(id, v, node, k); if (r) return r; } }
  }
  if (node === E.spec && id === 'subjects' && E.spec.subjects) return { obj: E.spec.subjects, arr: null, idx: 'subjects' };
  if (node === E.spec && id === 'hero' && E.spec.hero) return { obj: E.spec.hero, arr: null, idx: 'hero' };
  return null;
}
// a label drawn apart from its element (lbl-<id>) moves on its own, but edits its element's fields
function owner(id) { return findObj(id) || (id && id.startsWith('lbl-') ? findObj(id.slice(4)) : null); }
function ov(id) { E.spec.overrides = E.spec.overrides || {}; return (E.spec.overrides[id] = E.spec.overrides[id] || {}); }
function elementId(target) {
  let el = target.closest('[id]');
  while (el && el.tagName !== 'svg') {
    const id = el.id;
    if (id && !id.startsWith('layer-') && id !== 'background' && !/^(g|m|f|hatch)-/.test(id)) return id;
    el = el.parentElement.closest('[id]');
  }
  return null;
}
function removeElement(id) {
  const f = findObj(id);
  if (f && Array.isArray(f.arr)) {
    f.arr.splice(f.idx, 1);
    if (E.spec.relations) E.spec.relations = E.spec.relations.filter((r) => r.from !== id && r.to !== id);
  } else ov(id).hidden = true;
  E.sel = null;
  changed({ now: true }); renderTab();
}

// ------------------------------------------------------------------ interactions
function svgPoint(evt) {
  const svg = $('#sch-canvas svg');
  const p = svg.createSVGPoint(); p.x = evt.clientX; p.y = evt.clientY;
  return p.matrixTransform(svg.getScreenCTM().inverse());
}

function bindEditor() {
  const root = $('.sch-editor');
  const canvas = $('#sch-canvas');
  $('#sch-title').addEventListener('input', (e) => { E.spec.title = e.target.value; changed(); });
  $('#sch-size').addEventListener('change', (e) => { E.spec.size = { preset: e.target.value }; changed({ now: true }); });
  $('#sch-lib-q').addEventListener('input', (e) => { E.libQuery = e.target.value; renderLibrary(); });
  $('#sch-lib-cat').addEventListener('change', (e) => { E.libCat = e.target.value; renderLibrary(); });
  $('#sch-lib-list').addEventListener('dragstart', (e) => {
    const it = e.target.closest('[data-glyph]');
    if (it) { e.dataTransfer.setData('application/x-sch-glyph', it.dataset.glyph); e.dataTransfer.effectAllowed = 'copy'; }
  });
  canvas.addEventListener('dragover', (e) => { if ([...e.dataTransfer.types].includes('application/x-sch-glyph')) { e.preventDefault(); canvas.classList.add('over'); } });
  canvas.addEventListener('dragleave', () => canvas.classList.remove('over'));
  canvas.addEventListener('drop', (e) => {
    const g = e.dataTransfer.getData('application/x-sch-glyph');
    canvas.classList.remove('over');
    if (!g || !$('#sch-canvas svg')) return;
    e.preventDefault();
    addGlyph(g, svgPoint(e));
  });
  canvas.addEventListener('pointerdown', (e) => {
    if (e.button !== 0 || !$('#sch-canvas svg')) return;
    const id = elementId(e.target);
    if (!id) { E.sel = null; markSelection(); renderTab(); return; }
    E.sel = id; markSelection();
    if (E.tab !== 'element') { E.tab = 'element'; syncTabs(); }
    renderTab();
    const el = $('#sch-canvas svg').querySelector(`[id="${CSS.escape(id)}"]`);
    const p0 = svgPoint(e);
    E.drag = { id, el, p0, dx: 0, dy: 0, base: el.getAttribute('transform') || '' };
    canvas.setPointerCapture(e.pointerId);
  });
  canvas.addEventListener('pointermove', (e) => {
    const d = E.drag;
    if (!d) return;
    const p = svgPoint(e);
    d.dx = p.x - d.p0.x; d.dy = p.y - d.p0.y;
    if (Math.abs(d.dx) + Math.abs(d.dy) > 1) d.el.setAttribute('transform', `translate(${d.dx} ${d.dy}) ${d.base}`);
  });
  canvas.addEventListener('pointerup', () => {
    const d = E.drag; E.drag = null;
    if (!d || Math.abs(d.dx) + Math.abs(d.dy) <= 1) return;
    moveElement(d.id, d.dx, d.dy);
  });
  canvas.addEventListener('dblclick', (e) => {
    const id = elementId(e.target);
    if (!id) return;
    E.sel = id; E.tab = 'element'; syncTabs(); renderTab();
    setTimeout(() => $('#sch-tab-body [data-field=label]')?.focus(), 30);
  });
  canvas.addEventListener('keydown', (e) => {
    if (!E.sel) return;
    if (e.key === 'Delete' || e.key === 'Backspace') { e.preventDefault(); removeElement(E.sel); }
    const step = e.shiftKey ? 10 : 1;
    const mv = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[e.key];
    if (mv) { e.preventDefault(); moveElement(E.sel, ...mv); }
  });
  root.addEventListener('click', onEditorClick);
  root.addEventListener('input', onInspectorInput);
  root.addEventListener('change', onInspectorInput);
  document.addEventListener('keydown', (e) => {
    if (!$('.sch-editor')) return;
    if ((e.metaKey || e.ctrlKey) && e.key === 'z' && !e.shiftKey && !/INPUT|TEXTAREA/.test(document.activeElement?.tagName)) { e.preventDefault(); undo(); }
  });
}

function moveElement(id, dx, dy) {
  const f = findObj(id);
  const isFree = f && Array.isArray(f.arr) && (E.spec.extras?.includes(f.obj) || E.spec.notes?.includes(f.obj));
  if (isFree) { f.obj.x = +(f.obj.x + dx / PT_PER_MM).toFixed(2); f.obj.y = +(f.obj.y + dy / PT_PER_MM).toFixed(2); }
  else { const o = ov(id); o.dx = +((o.dx || 0) + dx).toFixed(1); o.dy = +((o.dy || 0) + dy).toFixed(1); }
  changed({ now: true });
}

function addGlyph(name, pt) {
  const g = E.sys.glyphs.find((x) => x.name === name);
  const label = g ? g.label : name;
  const ids = new Set(JSON.stringify(E.spec).match(/"id":"[^"]+"/g)?.map((s) => s.slice(6, -1)) || []);
  let id = name.replace(/[^a-z0-9]+/gi, '-').toLowerCase(), n = 1;
  while (ids.has(id)) id = `${name}-${++n}`;
  if (E.spec.kind === 'model') {
    const comp = Object.entries(E.res.boxes).filter(([, b]) => b.kind === 'compartment' && pt.y >= b.y && pt.y <= b.y + b.h)
      .sort((a, b) => a[1].h - b[1].h)[0];
    E.spec.entities.push({ id, label, glyph: name, in: comp ? comp[0] : null });
  } else if (E.spec.kind === 'concept') {
    const stages = (E.spec.stages = E.spec.stages || []);
    const last = stages[stages.length - 1];
    stages.push({ id, title: label, glyphs: [name], caption: '', items: [] });
    if (last) (E.spec.links = E.spec.links || []).push({ from: last.id, to: id, label: '', type: 'activates' });
  } else if (E.spec.kind === 'abstract') {
    // into the panel it was dropped on (else the last panel): a new item at the end of its chain
    const panels = (E.spec.panels = E.spec.panels || []);
    const hit = Object.entries(E.res.boxes).filter(([, b]) => b.kind === 'panel' && pt.x >= b.x && pt.x <= b.x + b.w && pt.y >= b.y && pt.y <= b.y + b.h)[0];
    let panel = panels.find((p) => hit && p.id === hit[0]) || panels[panels.length - 1];
    if (!panel) { panel = { id: 'panel1', title: 'Panel', items: [] }; panels.push(panel); }
    (panel.items = panel.items || []).push({ id, glyph: name, label });
  } else if (E.spec.kind === 'argument' && E.spec.claim && (E.spec.claim.cases || []).length) {
    // into the case it was dropped on (else the last case): a new item at the end of its steps
    const cases = E.spec.claim.cases;
    const near = Object.entries(E.res.boxes).filter(([k, b]) => b.kind === 'case' && cases.some((c) => c.id === k))
      .sort((a, b) => Math.hypot(a[1].x + a[1].w / 2 - pt.x, a[1].y - pt.y) - Math.hypot(b[1].x + b[1].w / 2 - pt.x, b[1].y - pt.y))[0];
    const c = cases.find((x) => near && x.id === near[0]) || cases[cases.length - 1];
    (c.items = c.items || []).push({ id, glyph: name, label });
  } else {
    (E.spec.extras = E.spec.extras || []).push({ id, glyph: name, label: '', x: +(pt.x / PT_PER_MM).toFixed(1), y: +(pt.y / PT_PER_MM).toFixed(1) });
  }
  E.sel = id; changed({ now: true }); renderTab();
}

async function undo() {
  const { api, toast } = BA();
  clearTimeout(E.saveTimer);
  try { const r = await api(`/api/schematics/${enc(E.slug)}/undo`, { method: 'POST' }); E.spec = r.spec; E.canUndo = r.can_undo; $('[data-act=undo]').disabled = !E.canUndo; await doRender(); renderTab(); }
  catch (e) { toast(e.message, true); }
}

function download(name, blob) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob); a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}
function fileBase() { return (E.spec.title || 'schematic').replace(/[^\w\- ]+/g, '').trim().replace(/\s+/g, '-').toLowerCase() || 'schematic'; }

async function exportPng(dpi) {
  const r = E.res;
  const w = Math.round(r.w_mm / 25.4 * dpi), h = Math.round(r.h_mm / 25.4 * dpi);
  const img = new Image();
  const url = URL.createObjectURL(new Blob([r.svg], { type: 'image/svg+xml' }));
  await new Promise((ok, bad) => { img.onload = ok; img.onerror = bad; img.src = url; });
  const cv = document.createElement('canvas'); cv.width = w; cv.height = h;
  cv.getContext('2d').drawImage(img, 0, 0, w, h);
  URL.revokeObjectURL(url);
  cv.toBlob((b) => download(`${fileBase()}-${dpi}dpi.png`, b), 'image/png');
}

async function onEditorClick(e) {
  const t = e.target.closest('[data-act],[data-tab]');
  if (!t) return;
  const { api, toast } = BA();
  if (t.dataset.tab) { E.tab = t.dataset.tab; syncTabs(); renderTab(); return; }
  const act = t.dataset.act;
  if (act === 'undo') return undo();
  if (act === 'export-menu') { const m = t.nextElementSibling; m.hidden = !m.hidden; return; }
  if (act.startsWith('export') || act === 'copy-svg') $('.sch-menu').hidden = true;
  if (act === 'export-svg') return download(`${fileBase()}.svg`, new Blob([E.res.svg], { type: 'image/svg+xml' }));
  if (act === 'export-png') return exportPng(+t.dataset.dpi);
  if (act === 'copy-svg') { try { await navigator.clipboard.writeText(E.res.svg); toast('SVG copied: paste it into Illustrator, Figma or PowerPoint'); } catch { toast('The clipboard is not available here', true); } return; }
  if (act === 'remove') return removeElement(E.sel);
  if (act === 'clear-part') {
    const f = E.sel && owner(E.sel);
    const cols = f && f.obj.pose && f.obj.pose.colors;
    if (cols) { delete cols[t.dataset.part]; if (!Object.keys(cols).length) delete f.obj.pose.colors; changed({ now: true }); renderTab(); }
    return;
  }
  if (act === 'pick-theme') { if (t.dataset.theme) E.spec.theme = t.dataset.theme; else delete E.spec.theme; changed({ now: true }); renderTab(); return; }
  if (act === 'pick-style') { E.spec.style = t.dataset.style; changed({ now: true }); renderLibrary(); renderTab(); return; }
  if (act === 'add-rel') {
    const to = $('#sch-rel-to').value, type = $('#sch-rel-type').value;
    if (!to) return;
    (E.spec.relations = E.spec.relations || []).push({ id: `rel-${E.sel}-${to}-${Date.now() % 10000}`, from: E.sel, to, type, label: '', hypothesis: false });
    changed({ now: true }); renderTab(); return;
  }
  if (act === 'del-rel') { E.spec.relations = E.spec.relations.filter((r) => r.id !== t.dataset.rel); changed({ now: true }); renderTab(); return; }
  if (act === 'reset-move') { const o = ov(E.sel); delete o.dx; delete o.dy; changed({ now: true }); return; }
  if (act === 'show-all') { for (const o of Object.values(E.spec.overrides || {})) delete o.hidden; changed({ now: true }); renderTab(); return; }
  if (act === 'apply-spec') {
    try { E.spec = JSON.parse($('#sch-spec-text').value); changed({ now: true }); setTimeout(renderTab, 400); } catch (err) { toast(`Not JSON: ${err.message}`, true); }
    return;
  }
  if (act === 'describe') {
    const desc = $('#sch-change').value.trim();
    if (!desc) return;
    t.disabled = true; t.textContent = 'Asking the model…';
    try {
      const d = await api('/api/schematics/draft', { method: 'POST', json: { description: desc, kind: E.spec.kind, current: E.spec } });
      d.spec.overrides = { ...(E.spec.overrides || {}), ...(d.spec.overrides || {}) };
      d.spec.style = d.spec.style && d.spec.style !== 'conjecture' ? d.spec.style : E.spec.style;
      E.spec = d.spec; E.lastDraft = d;
      changed({ now: true }); renderTab();
    } catch (err) { toast(err.message, true); t.disabled = false; t.textContent = 'Change it'; }
    return;
  }
  if (act === 'apply-card') {
    try {
      const st = await api('/api/schematics/styles', { method: 'POST', json: { card: E.lastCard, name: $('#sch-style-name')?.value || 'From example' } });
      E.sys = null; await system();
      E.spec.style = st.key; changed({ now: true }); renderLibrary(); E.tab = 'style'; syncTabs(); renderTab();
    } catch (err) { toast(err.message, true); }
    return;
  }
  if (act === 'del-style') {
    try { await api('/api/schematics/styles/' + enc(t.dataset.style), { method: 'DELETE' }); E.sys = null; await system(); if (styleKey(E.spec.style) === t.dataset.style) E.spec.style = 'conjecture'; changed({ now: true }); renderTab(); } catch (err) { toast(err.message, true); }
  }
}

function setPath(obj, field, value) {
  if (value === '' && ['color', 't_end', 'end', 'in'].includes(field)) delete obj[field];
  else obj[field] = value;
}

function onInspectorInput(e) {
  const t = e.target;
  if (!t.closest('#sch-tab-body')) return;
  if (t.dataset.field) {
    const f = E.sel && owner(E.sel);
    let v = t.type === 'checkbox' ? t.checked : t.type === 'number' ? (t.value === '' ? '' : +t.value) : t.value;
    if (t.dataset.field === 'state') {
      const obj = f.obj; obj.state = obj.state || [];
      const s = t.dataset.state;
      obj.state = t.checked ? [...new Set([...obj.state, s])] : obj.state.filter((x) => x !== s);
    } else if (f) setPath(f.obj, t.dataset.field, v);
    else {        // an element that is not an object in the spec: an override
      const o = ov(E.sel);
      if (v === '' || v === false) delete o[t.dataset.field]; else o[t.dataset.field] = v;
    }
    if (e.type === 'change' || t.type !== 'text') changed({ now: t.type !== 'text' }); else changed();
    if (t.dataset.field === 'glyph' && f) renderTab();
    return;
  }
  if (t.dataset.part && t.type === 'color') {
    const f = E.sel && owner(E.sel);
    if (f) { f.obj.pose = f.obj.pose || {}; f.obj.pose.colors = { ...(f.obj.pose.colors || {}), [t.dataset.part]: t.value }; changed({ now: e.type === 'change' }); }
    return;
  }
  if (t.dataset.rel) {
    const r = E.spec.relations.find((x) => x.id === t.dataset.rel);
    if (r) { r[t.dataset.relField] = t.type === 'checkbox' ? t.checked : t.value; changed({ now: true }); }
    return;
  }
  if (t.dataset.token) {      // style tokens: the spec's style becomes {base, ...tokens}
    let st = E.spec.style;
    if (typeof st === 'string') st = { base: st.startsWith('lab-') ? 'conjecture' : st, ...(st.startsWith('lab-') ? (E.sys.lab_styles.find((s) => s.key === st) || {}) : {}) };
    const k = t.dataset.token;
    if (k.startsWith('palette.')) { st.palette = { ...(st.palette || {}), [k.slice(8)]: t.value }; }
    else st[k] = t.type === 'number' ? +t.value : t.type === 'checkbox' ? t.checked : t.value;
    delete st.key;
    E.spec.style = st; changed({ now: e.type === 'change' });
    return;
  }
  if (t.id === 'sch-show-title') { E.spec.show_title = t.checked; changed({ now: true }); }
}

// ------------------------------------------------------------------ the inspector
function syncTabs() { document.querySelectorAll('.sch-tabs [data-tab]').forEach((b) => b.classList.toggle('on', b.dataset.tab === E.tab)); }

function renderTab() {
  const body = $('#sch-tab-body');
  if (!body) return;
  const fn = { element: tabElement, style: tabStyle, describe: tabDescribe, spec: tabSpec, checks: tabChecks, example: tabExample }[E.tab];
  body.innerHTML = fn();
  paintSwatches(body);
  if (E.tab === 'style') loadStyleThumbs();
  if (E.tab === 'example') bindImageDrop($('#sch-ex-drop'), async (blob) => {
    const out = $('#sch-ex-out'); out.innerHTML = '<p class="hint">Reading the figure…</p>';
    try { E.lastCard = await postImage(blob); out.innerHTML = cardHtml(E.lastCard, false); paintSwatches(out); } catch (err) { out.innerHTML = `<div class="error-box">${esc(err.message)}</div>`; }
  });
}

const FIELD_ORDER = ['label', 'title', 'caption', 'glyph', 'type', 'in', 'color', 'detail', 'n', 't', 't_end', 'start', 'end', 'at', 'length', 'kind', 'strand', 'count', 'scale', 'state', 'knockout', 'highlight', 'hypothesis', 'arrow', 'sub', 'mark', 'step', 'note', 'blocked'];
const FIELD_NAME = { label: 'Label', title: 'Title', caption: 'Caption', glyph: 'Element', type: 'Type', in: 'Compartment', color: 'Colour', detail: 'Detail', n: 'n', t: 'Time', t_end: 'Until', start: 'Start', end: 'End', at: 'Position', length: 'Length', kind: 'Kind', strand: 'Strand', count: 'Copies', scale: 'Size', knockout: 'Knocked out', highlight: 'Highlight', hypothesis: 'Hypothesised (dashed)', arrow: 'Arrow label', sub: 'Sub-label', mark: 'Mark (up, down, x, check)', step: 'Step number', note: 'Note', blocked: 'Blocked (no-entry sign)' };

function fieldHtml(k, v, obj) {
  const name = FIELD_NAME[k] || k;
  if (k === 'state') return `<div class="sch-field"><span>Modifications</span><div class="sch-checks">${STATES.map(([s, l]) => `<label><input type="checkbox" data-field="state" data-state="${s}" ${(v || []).includes(s) ? 'checked' : ''}> ${l}</label>`).join('')}</div></div>`;
  if (typeof v === 'boolean') return `<label class="sch-field sch-bool"><input type="checkbox" data-field="${k}" ${v ? 'checked' : ''}> ${esc(name)}</label>`;
  if (k === 'glyph' || (k === 'type' && E.sys.glyphs.some((g) => g.name === v && g.category === 'genetic'))) {
    const pool = k === 'type' ? E.sys.glyphs.filter((g) => g.category === 'genetic') : E.sys.glyphs;
    const extra = k === 'glyph' && E.spec.kind === 'model' ? '<option value="box">Statement box</option><option value="text">Plain text</option>' : '';
    return `<label class="sch-field"><span>${esc(name)}</span><select data-field="${k}">${extra}${pool.map((g) => `<option value="${g.name}" ${g.name === v ? 'selected' : ''}>${esc(g.label)}</option>`).join('')}</select></label>`;
  }
  if (k === 'type' && E.spec.relations?.includes(obj)) return '';
  if (k === 'in' && E.spec.kind === 'model') {
    return `<label class="sch-field"><span>${esc(name)}</span><select data-field="in"><option value="">(placed by role)</option>${(E.spec.compartments || []).map((c) => `<option value="${esc(c.id)}" ${c.id === v ? 'selected' : ''}>${esc(c.label || c.type)}</option>`).join('')}</select></label>`;
  }
  if (k === 'color') {
    const hex = /^#[0-9a-f]{6}$/i.test(v || '') ? v : '#888888';
    return `<div class="sch-field"><span>${esc(name)}</span><div class="sch-row"><input type="color" data-field="color" value="${hex}"><input data-field="color" value="${esc(v || '')}" placeholder="style default (or a role: accent, receptor…)"></div></div>`;
  }
  if (typeof v === 'number' || ['t', 't_end', 'start', 'end', 'at', 'length', 'count', 'scale'].includes(k)) return `<label class="sch-field"><span>${esc(name)}</span><input type="number" step="any" data-field="${k}" value="${v ?? ''}"></label>`;
  if (typeof v === 'string' || v == null) return `<label class="sch-field"><span>${esc(name)}</span><input data-field="${k}" value="${esc(v ?? '')}"></label>`;
  return '';
}

function tabElement() {
  if (!E.sel) {
    const hidden = Object.entries(E.spec.overrides || {}).filter(([, o]) => o.hidden).length;
    return `<p class="hint">Click an element on the figure to edit it; drag to move it (arrow keys nudge, Shift for 10 pt); Delete removes it. Drag new elements in from the library.</p>
      ${hidden ? `<button class="btn small" data-act="show-all">Show ${hidden} hidden element${hidden > 1 ? 's' : ''}</button>` : ''}
      <label class="sch-field sch-bool"><input type="checkbox" id="sch-show-title" ${E.spec.show_title ? 'checked' : ''}> Show the title on the figure</label>`;
  }
  const own = findObj(E.sel);       // the element itself, which Remove takes out of the spec
  const f = own || owner(E.sel);
  const box = E.res?.boxes?.[E.sel];
  const o = (E.spec.overrides || {})[E.sel] || {};
  let html = `<div class="sch-sel-head"><b>${esc(box?.label || f?.obj?.label || E.sel)}</b><span class="hint mono">${esc(E.sel)}</span></div>`;
  if (f) {
    const keys = FIELD_ORDER.filter((k) => k in f.obj || (E.spec.kind === 'model' && E.spec.entities?.includes(f.obj) && ['color', 'state', 'in'].includes(k)));
    html += keys.map((k) => fieldHtml(k, f.obj[k], f.obj)).join('');
    if (E.spec.relations?.includes(f.obj)) {
      html += `<label class="sch-field"><span>Relation</span><select data-field="type">${Object.entries(E.sys.relations).map(([k, v]) => `<option value="${k}" ${k === f.obj.type ? 'selected' : ''} title="${esc(v)}">${k}</option>`).join('')}</select></label>`;
    }
    html += partsHtml(f.obj);
    if (E.spec.kind === 'model' && E.spec.entities?.includes(f.obj)) html += relationsHtml(f.obj.id);
  } else {
    html += fieldHtml('label', o.label ?? box?.label ?? '', {}) + fieldHtml('color', o.color || '', {});
  }
  html += `<div class="sch-row sch-actions">${o.dx || o.dy ? '<button class="btn small" data-act="reset-move">Put back</button>' : ''}<span class="grow"></span><button class="btn small danger" data-act="remove">${icon('trash-2', 13)} ${own && Array.isArray(own.arr) ? 'Remove' : 'Hide'}</button></div>`;
  return html;
}

function partsHtml(obj) {      // a colour for each part the element declares (pose.colors)
  const g = obj && obj.glyph && E.sys.glyphs.find((x) => x.name === obj.glyph || (x.aliases || []).includes(obj.glyph));
  if (!g || !(g.parts || []).length) return '';
  const cur = (obj.pose && obj.pose.colors) || {};
  const hex = (v) => (/^#[0-9a-f]{6}$/i.test(v || '') ? v : '#888888');
  return `<div class="sch-parts"><div class="sch-sub">Part colours</div>${g.parts.map((p) => `<label class="sch-field sch-part"><span>${esc(p.replace(/_/g, ' '))}</span>
    <input type="color" data-part="${esc(p)}" value="${hex(cur[p])}">${cur[p] ? `<button class="icon-btn small" data-act="clear-part" data-part="${esc(p)}" aria-label="Back to the style's colour">${icon('x', 12)}</button>` : ''}</label>`).join('')}</div>`;
}

function relationsHtml(id) {
  const rels = (E.spec.relations || []).filter((r) => r.from === id || r.to === id);
  const name = (x) => (E.spec.entities.find((e) => e.id === x) || {}).label || x;
  const types = Object.keys(E.sys.relations);
  return `<div class="sch-rels"><div class="sch-sub">Relations</div>${rels.map((r) => `<div class="sch-rel">
      <span>${esc(name(r.from))}</span><select data-rel="${esc(r.id)}" data-rel-field="type">${types.map((k) => `<option ${k === r.type ? 'selected' : ''}>${k}</option>`).join('')}</select><span>${esc(name(r.to))}</span>
      <label title="Hypothesised: dashed, with a question mark"><input type="checkbox" data-rel="${esc(r.id)}" data-rel-field="hypothesis" ${r.hypothesis ? 'checked' : ''}>?</label>
      <button class="icon-btn small" data-act="del-rel" data-rel="${esc(r.id)}" aria-label="Remove relation">${icon('x', 12)}</button></div>`).join('') || '<p class="hint">None yet.</p>'}
    <div class="sch-row"><select id="sch-rel-type">${types.map((k) => `<option>${k}</option>`).join('')}</select>
      <select id="sch-rel-to"><option value="">to…</option>${E.spec.entities.filter((e) => e.id !== id).map((e) => `<option value="${esc(e.id)}">${esc(e.label || e.id)}</option>`).join('')}</select>
      <button class="btn small" data-act="add-rel">Add</button></div></div>`;
}

function tabStyle() {
  const cur = styleKey(E.spec.style);
  const tok = typeof E.spec.style === 'object' ? E.spec.style : {};
  const base = E.sys.styles.find((s) => s.key === (tok.base || cur)) || E.sys.styles[0];
  const th = (E.sys.themes || []).find((x) => x.key === E.spec.theme);
  const t = { ...base.tokens, ...tok, palette: { ...base.tokens.palette, ...(th ? th.palette : {}), ...(tok.palette || {}) } };
  const card = (s, lab) => `<button class="sch-style ${cur === s.key ? 'on' : ''}" data-act="pick-style" data-style="${esc(s.key)}" title="${esc(s.use || '')}">
    <span class="sch-style-thumb" data-style-thumb="${esc(s.key)}"></span><b>${esc(s.name)}</b>${lab ? `<span class="sch-x" data-act="del-style" data-style="${esc(s.key)}" title="Delete this lab style">${icon('x', 11)}</span>` : ''}</button>`;
  const roles = ['accent', 'accent_2', 'protein', 'receptor', 'ligand', 'kinase', 'tf', 'cell', 'nucleus'];
  return `<div class="sch-styles">${E.sys.styles.map((s) => card(s)).join('')}${(E.sys.lab_styles || []).map((s) => card(s, true)).join('')}</div>
    <div class="sch-sub">Colour theme</div>
    <div class="sch-themes"><button class="sch-theme ${th || E.spec.theme === 'classic' ? '' : 'on'}" data-act="pick-theme" data-theme="" title="The style's own colours, drawn soft"><b>Style's own</b></button><button class="sch-theme ${E.spec.theme === 'classic' ? 'on' : ''}" data-act="pick-theme" data-theme="classic" title="The style's own colours as measured, saturated"><b>Style's own, vivid</b></button>${(E.sys.themes || []).map((x) => `<button class="sch-theme ${th && th.key === x.key ? 'on' : ''}" data-act="pick-theme" data-theme="${esc(x.key)}" title="${esc(x.use)}">${x.swatch.map((c) => `<span class="sch-dot" style="background:${esc(c)}"></span>`).join('')}<b>${esc(x.name)}</b></button>`).join('')}</div>
    <div class="sch-sub">Adjust</div>
    <label class="sch-field"><span>Text size (pt)</span><input type="number" step="0.5" min="5" max="12" data-token="font_size" value="${t.font_size}"></label>
    <label class="sch-field"><span>Outline (pt)</span><input type="number" step="0.1" min="0" max="3" data-token="stroke" value="${t.stroke}"></label>
    <label class="sch-field"><span>Arrows (pt)</span><input type="number" step="0.1" min="0.25" max="3" data-token="line" value="${t.line}"></label>
    <label class="sch-field"><span>Fill</span><select data-token="fill">${['flat', 'tint', 'gradient', 'none'].map((v) => `<option ${v === t.fill ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
    <label class="sch-field"><span>Arrowheads</span><select data-token="arrow_head">${['filled', 'open', 'chevron'].map((v) => `<option ${v === t.arrow_head ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
    <label class="sch-field"><span>Curvature</span><input type="range" min="0" max="1" step="0.05" data-token="curve" value="${t.curve}"></label>
    <label class="sch-field"><span>Background</span><input type="color" data-token="bg" value="${t.bg}"></label>
    <div class="sch-sub">Colours by role</div><div class="sch-roles">${roles.map((r) => `<label title="${r}"><input type="color" data-token="palette.${r}" value="${(t.palette || {})[r] || '#888888'}"><span>${r.replace('_', ' ')}</span></label>`).join('')}</div>`;
}

async function loadStyleThumbs() {
  const { api } = BA();
  const sig = JSON.stringify({ ...E.spec, style: null, overrides: E.spec.overrides });
  for (const el of document.querySelectorAll('[data-style-thumb]')) {
    const key = `${el.dataset.styleThumb}|${sig}`;
    if (E.thumbs[key]) { el.innerHTML = E.thumbs[key]; continue; }
    try {
      const r = await api('/api/schematics/render', { method: 'POST', json: { spec: { ...E.spec, style: el.dataset.styleThumb } } });
      E.thumbs[key] = r.svg;
      if (el.isConnected) el.innerHTML = r.svg;
    } catch { /* skip */ }
  }
}

function tabDescribe() {
  const d = E.lastDraft;
  return `<p class="hint">Say what to change, in words: the lab's model edits the spec, the layout redraws it, your moves and styles stay.</p>
    <textarea id="sch-change" rows="5" placeholder="${E.spec.kind === 'model' ? 'e.g. add SOCS3 protein in the cytoplasm inhibiting JAK1; mark STAT3 dimerisation as hypothesised' : E.spec.kind === 'experiment' ? 'e.g. add a third group with drug X plus anti-PD-1, and a blood draw on day 14' : E.spec.kind === 'sequence' ? 'e.g. add an NLS at residues 305-322 and the R248Q mutation' : 'e.g. add a validation stage after integration, and frame the first three stages as Discovery'}"></textarea>
    <div class="sch-row"><span class="grow"></span><button class="btn primary" data-act="describe">Change it</button></div>
    ${d ? `<div class="sch-sub">Last change</div><p class="hint">${d.attempts} attempt${d.attempts > 1 ? 's' : ''}${d.notes.length ? ' · ' + d.notes.map(esc).join(' · ') : ''}</p>${d.problems.map((p) => `<div class="callout">${esc(p.message)}</div>`).join('')}` : ''}`;
}

function tabSpec() {
  const { overrides, ...rest } = E.spec;
  return `<p class="hint">The figure's logic. Edit it directly, or give it to any model: it is all the figure is made from.</p>
    <textarea id="sch-spec-text" class="mono" rows="24" spellcheck="false">${esc(JSON.stringify({ ...rest, overrides }, null, 1))}</textarea>
    <div class="sch-row"><span class="grow"></span><button class="btn primary" data-act="apply-spec">Apply</button></div>`;
}

function tabChecks() {
  const r = E.res || {};
  const lv = { ok: ['circle-check', 'ok'], warn: ['circle-alert', 'warn'], fail: ['circle-alert', 'fail'] };
  return `<div class="sch-checklist">${(r.checks || []).map((c) => `<div class="sch-check ${lv[c.level][1]}">${icon(lv[c.level][0], 14)}<span>${esc(c.text)}</span></div>`).join('')}</div>
    ${(r.problems || []).length ? `<div class="sch-sub">Problems in the spec</div>${r.problems.map((p) => `<div class="sch-check fail">${icon('circle-alert', 14)}<span><b>${esc(p.path)}</b> ${esc(p.message)}<br><span class="hint">${esc(p.fix)}</span></span></div>`).join('')}` : ''}
    ${(r.notes || []).length ? `<div class="sch-sub">What was adjusted</div>${r.notes.map((n) => `<p class="hint">${esc(n)}</p>`).join('')}` : ''}
    ${(r.attributions || []).length ? `<div class="sch-sub">Credit these icons in the legend</div>${r.attributions.map((a) => `<p class="hint">${esc(a)}</p>`).join('')}` : ''}
    <p class="hint">${r.w_mm} × ${r.h_mm} mm at print size.</p>`;
}

function tabExample() {
  return `<p class="hint">Drop a figure whose look you like: its background, colours, outlines and shading become a lab style you can use here and in every schematic.</p>
    <div class="sch-dropzone" id="sch-ex-drop" tabindex="0">Drop or paste an image, or <label class="link">choose a file<input type="file" accept="image/*" hidden></label></div>
    <div id="sch-ex-out">${E.lastCard ? cardHtml(E.lastCard, false) : ''}</div>`;
}
