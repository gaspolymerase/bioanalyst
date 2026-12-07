// The Figures editor (REDESIGN §3.5, Phase 3), on plain SVG.
//
// The figure is a page at its journal width. The server draws every panel from the stored results (figures.py) and
// gives each text and data mark a stable id; this editor shows those drawings inline, lets the scientist select a
// text and change its words or size in place, change a series colour, move and resize panels on the page (snapped
// to the grid and the journal columns), reorder and hide panels and add text annotations. Every change is sent as
// the whole edit set (figedits.py); the server checks the figure rules (data marks, units, 6 pt, the page width),
// saves it as a version and redraws, so what is shown is always what SVG, PDF and PNG export.
//
// The figure system (figinspector.js, figlayouts.js, figmatch.js): one docked, resizable inspector to the right of
// the page (Journal, Show data as, Colours, Error bars, Axes, Text, Points, Layout), the artboard's right edge
// dragged to resize the page (snapping to the journal preset's columns), texts dragged into place, layouts picked
// from thumbnails, and a pasted example figure's style matched.
import { icon } from './icons.js';
import {
  handleInspectorChange, handleInspectorClick, inspectorDblClick, inspectorHtml, inspectorPointerDown, inspectorPointerMove,
  inspectorPointerUp, inspectorWidth, rescaleLayout,
} from './figinspector.js';
import { applyLayout } from './figlayouts.js';
import { handleMatchChange, handleMatchClick, matchPanelHtml, onMatchDrop, onMatchPaste, openMatch } from './figmatch.js';
import { normHex, pickerHtml, remember } from './colorpicker.js';
import { copyData, copyFigure } from './figcopy.js';

const MM_PX = 96 / 25.4;                       // CSS px per mm at 100 %
const PT_MM = 25.4 / 72;
const XLINK = 'http://www.w3.org/1999/xlink';
const SVGNS = 'http://www.w3.org/2000/svg';
// SVG presentation attributes: matplotlib writes them as style="", which the app's CSP does not allow inline
const PRES = new Set(['fill', 'fill-opacity', 'fill-rule', 'stroke', 'stroke-width', 'stroke-opacity', 'stroke-linejoin',
  'stroke-linecap', 'stroke-dasharray', 'stroke-dashoffset', 'stroke-miterlimit', 'opacity', 'clip-path', 'clip-rule',
  'font-size', 'font-family', 'font-weight', 'font-style', 'text-anchor', 'dominant-baseline', 'alignment-baseline',
  'letter-spacing', 'word-spacing', 'visibility', 'display', 'mask', 'color', 'paint-order']);
const ROLE_NAMES = { title: 'Title', 'axis label': 'Axis label', ticks: 'Tick labels', legend: 'Legend entry', label: 'Label from the data',
  annotation: 'Annotation', data: 'Data mark' };
let S = null;
let E = null;                                  // what the inspector, layouts and match modules may use
const svgCache = new Map();

const clone = (o) => JSON.parse(JSON.stringify(o));
const $ = (sel, el = document) => el.querySelector(sel);
const r1 = (x) => Math.round(x * 10) / 10;

export function mountFigureEditor(root, ctx) {
  S = { ctx, root, run: ctx.run, data: null, edits: null, sel: { kind: 'page' }, zoom: null, busy: 0, queue: Promise.resolve(),
    drag: null, editing: null, popover: null, match: null };
  E = {
    S, ctx, clone, commit, render, relayout: () => render(), page: () => S.data.page, cellOf, panelOf, elementOf, annOf,
    elementOrig, roleWords, setText, setCell, setPageWidth, layersHtml, colorPopover, serverEdit,
  };
  document.documentElement.style.setProperty('--fi-width', `${inspectorWidth()}px`);
  root.innerHTML = `<section id="final-root" class="fe"><p class="empty">Drawing the figures from the stored results…</p></section>`;
  return load();
}

// a figure-system action the server turns into a new edit version (a layout, a matched style): same queue as edits
function serverEdit(url, json, summary) {
  S.busy += 1;
  renderBusy();
  let out = null;
  const me = S;
  S.queue = S.queue.then(async () => {
    try {
      const st = await me.ctx.api(url, { method: 'POST', json });
      me.busy -= 1;
      if (S !== me) return;                        // the editor was left (another analysis) while this saved
      await take(st);
      announce(`${summary}: saved as version ${st.history.current}.`);
      out = st;
    } catch (e) { me.busy -= 1; if (S === me) { S.ctx.toast(e.message, true); renderBusy(); } }
  });
  return S.queue.then(() => out);
}

export function editorActive() { return !!(S && S.root && S.root.isConnected && $('#final-root.fe', S.root)); }

async function load(stateFrom) {
  const me = S;
  try {
    const st = stateFrom || await S.ctx.api(`/api/runs/${encodeURIComponent(S.run.id)}/figure-editor`);
    if (S !== me) return;
    await take(st);
  } catch (e) {
    if (S !== me) return;
    const el = $('#final-root', S.root);
    if (el) el.innerHTML = `<div class="empty"><b>No figures yet</b>${S.ctx.esc(e.message)}</div>`;
  }
}

async function take(st) {
  if (!S || (st.run && S.run && st.run !== S.run.id)) return;   // a state for another analysis's editor
  S.data = st;
  S.edits = clone(st.edits);
  for (const w of st.warnings || []) S.ctx.toast(w, true);
  // a selection that no longer exists falls back to its panel, or the page
  const sel = S.sel;
  if (sel.pid && !st.page.cells.some((c) => c.id === sel.pid)) S.sel = { kind: 'page' };
  await prefetch();
  await render();
}

async function prefetch() {
  await Promise.all(S.data.page.cells.map((c) => panelSvg(c)));
}

async function panelSvg(c) {
  const url = `${S.ctx.base}${c.svg}?v=${S.data.stamp}-${c.w_mm}`;
  if (!svgCache.has(url)) {
    svgCache.set(url, fetch(url).then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.text(); }));
    if (svgCache.size > 80) svgCache.delete(svgCache.keys().next().value);
  }
  return svgCache.get(url);
}

// ------------------------------------------------------------------ commits: the whole edit set, one at a time
function commit(edits, summary, optimistic) {
  S.busy += 1;
  renderBusy();
  if (optimistic) optimistic();
  const me = S;
  S.queue = S.queue.then(async () => {
    const before = me.data ? clone(me.data.edits) : null;
    try {
      const st = await me.ctx.api(`/api/runs/${encodeURIComponent(me.run.id)}/figure-edits`, { method: 'PUT', json: { edits, summary } });
      me.busy -= 1;
      if (S !== me) return;
      await take(st);
      announce(`${summary}: saved as version ${st.history.current}.`);
      // "Use this next time?" for a format, palette, form, error bars or "ns" (keep.js)
      window.BAKeep?.afterFigureEdit({ run: me.run.id, before, after: st.edits, version: st.history.current });
    } catch (e) {
      me.busy -= 1;
      if (S !== me) return;
      S.ctx.toast(e.message, true);
      announce(`Not changed: ${e.message}`);
      S.edits = clone(S.data.edits);          // back to what the server has
      render();
    }
  });
  return S.queue;
}

function history(dir) {
  if (S.busy) return;
  const h = S.data.history;
  if (dir === 'undo' ? !h.can_undo : !h.can_redo) return;
  S.busy += 1; renderBusy();
  const me = S;
  S.queue = S.queue.then(async () => {
    try {
      const st = await me.ctx.api(`/api/runs/${encodeURIComponent(me.run.id)}/figure-edits/${dir}`, { method: 'POST' });
      me.busy -= 1;
      if (S !== me) return;
      await take(st);
      announce(dir === 'undo' ? `Undone: back to version ${st.history.current}.` : `Redone: version ${st.history.current}.`);
    } catch (e) { me.busy -= 1; if (S === me) { S.ctx.toast(e.message, true); renderBusy(); } }
  });
}

function announce(text) { const el = $('#fe-live', S.root); if (el) el.textContent = text; }

// ------------------------------------------------------------------ geometry helpers
const page = () => S.data.page;
const cellOf = (pid) => page().cells.find((c) => c.id === pid);
const panelOf = (pid) => S.data.panels.find((p) => p.id === pid);
const elementOf = (pid, eid) => ((panelOf(pid) || {}).elements || []).find((e) => e.id === eid);
function layoutNow() {
  const P = page();
  const L = S.edits.layout || {};
  return { journal: P.journal, ...(P.journal === 'custom' ? { width_mm: P.width_mm } : {}),
    panels: P.cells.map((c) => ({ id: c.id, x_mm: c.x_mm, y_mm: c.y_mm, w_mm: c.w_mm })),
    ...(L.missing ? { missing: L.missing } : {}), ...(L.template ? { template: L.template } : {}) };
}
function fitZoom() {
  const cv = $('.fe-canvas', S.root);
  const avail = (cv ? cv.clientWidth : 700) - 32;
  return Math.max(0.3, Math.min(2, avail / (page().width_mm * MM_PX)));
}
const scale = () => (S.zoom || fitZoom()) * MM_PX;      // px per mm on screen

// ------------------------------------------------------------------ render
function render() {
  const el = $('#final-root', S.root);
  if (!el || !S.data) return;
  const { esc } = S.ctx;
  const P = page(), h = S.data.history;
  const refocus = focusKey(document.activeElement);
  el.innerHTML = `<div class="fe-bar" role="toolbar" aria-label="Figure tools">
      <span class="chip fe-size" title="The exported figure is exactly this wide">${r1(P.width_mm)} mm, ${esc(P.journal_name)}</span>
      <span class="fe-zoom"><button type="button" class="icon-btn small" data-fe="zoom-out" aria-label="Zoom out">${icon('zoom-out', 16)}</button>
        <button type="button" class="fe-zoom-v" data-fe="zoom-fit" title="Fit to the window">${Math.round((S.zoom || fitZoom()) * 100)}%</button>
        <button type="button" class="icon-btn small" data-fe="zoom-in" aria-label="Zoom in">${icon('zoom-in', 16)}</button></span>
      <span class="grow"></span>
      <span class="fe-busy" id="fe-busy"></span>
      <button type="button" class="icon-btn" data-fe="undo" aria-label="Undo the last figure edit" title="Undo (⌘Z)" ${h.can_undo ? '' : 'disabled'}>${icon('undo-2', 17)}</button>
      <button type="button" class="icon-btn" data-fe="redo" aria-label="Redo" title="Redo (⇧⌘Z)" ${h.can_redo ? '' : 'disabled'}>${icon('redo-2', 17)}</button>
      <button type="button" class="btn small" data-fe="add-text" title="Add a text annotation to the selected panel">${icon('type', 15)} Text</button>
      <button type="button" class="btn small" data-fe="match" title="Paste a figure from a paper and use its style">${icon('paintbrush', 15)} Match a figure</button>
      <span class="fe-copy" role="group" aria-label="Copy to the clipboard">
        <button type="button" class="btn small" data-fe="copy" title="Copy the selected panel, or the whole figure, to paste into slides or a document (PNG at 300 dpi, vectors where the app takes them; ⌘C)">${icon('copy', 15)} Copy</button>
        <button type="button" class="btn small" data-fe="copy-data" title="Copy the selected panel's values as tab-separated text (Excel, Prism)" ${S.sel.pid ? '' : 'disabled'}>${icon('table', 15)} Copy data</button></span>
      <span class="fe-export" role="group" aria-label="Export the figure">${icon('download', 15)}${['svg', 'pdf', 'png'].map((x) => `<button type="button" class="btn small" data-fe="export" data-v="${x}">${x.toUpperCase()}</button>`).join('')}</span>
    </div>
    ${matchPanelHtml(E)}
    <div class="fe-grid fi-grid">
      <div class="fe-canvas" id="fe-canvas" tabindex="0" aria-label="Figure page: select a panel or a text; arrow keys move the selected panel; drag the page's right edge to resize it">
        <div class="fe-stage" id="fe-stage"></div>
        <p class="fe-status" id="fe-status"></p>
        <p class="sr-only" id="fe-live" aria-live="polite"></p>
      </div>
      <div class="fe-splitter" role="separator" aria-orientation="vertical" aria-label="Resize the inspector" title="Drag to resize the inspector"></div>
      <aside class="fe-insp fi" id="fe-insp" aria-label="Inspector"></aside>
    </div>`;
  const drawn = drawPage();
  renderInspector();
  renderBusy();
  if (refocus) {                                   // keyboard users keep their place across a redraw
    const t = $(refocus, S.root);
    (t && !t.disabled ? t : $('#fe-canvas', S.root))?.focus({ preventScroll: true });
  }
  return drawn;
}

// a selector for the focused control that finds its counterpart after the editor is drawn again
function focusKey(f) {
  if (!f || !S.root.contains(f) || f === document.body) return null;
  if (f.id === 'fe-canvas') return '#fe-canvas';
  if (f.dataset && f.dataset.fe) {
    return `[data-fe="${f.dataset.fe}"]${['v', 'pid', 'i', 'aid'].map((k) => (f.dataset[k] !== undefined ? `[data-${k}="${CSS.escape(f.dataset[k])}"]` : '')).join('')}`;
  }
  if (f.dataset && f.dataset.feIn) return `[data-fe-in="${f.dataset.feIn}"]`;
  return null;
}

function renderBusy() {
  const b = $('#fe-busy', S.root);
  if (b) b.innerHTML = S.busy ? `<span class="spinner"></span>Saving…` : (S.data && S.data.history.current ? `Version ${S.data.history.current}`
    + (window.BAKeep ? window.BAKeep.linkFor(`fig:${S.run.id}`, S.data.history.current) : '') : '');   // "Keep…" (keep.js)
  S.root.querySelectorAll('[data-fe="undo"],[data-fe="redo"]').forEach((x) => {
    const h = S.data.history;
    x.disabled = !!S.busy || (x.dataset.fe === 'undo' ? !h.can_undo : !h.can_redo);
  });
}

function layersHtml() {
  if (!S.data) return '';
  const { esc } = S.ctx;
  const cells = page().cells;
  const hidden = S.data.panels.filter((p) => !S.data.shown.includes(p.id));
  const anns = S.edits.annotations || {};
  const rows = cells.map((c, i) => {
    const on = S.sel.pid === c.id && S.sel.kind === 'panel';
    return `<li class="fe-layer ${on ? 'on' : ''}">
      <button type="button" class="fe-layer-main" data-fe="select-panel" data-pid="${esc(c.id)}" aria-pressed="${on}">
        <span class="fe-thumb"><img src="${esc(S.ctx.base + c.svg)}?v=${S.data.stamp}" alt="" loading="lazy"></span>
        <span class="fe-layer-text"><b>${esc(c.letter || '')}</b><span>${esc(c.title || c.id)}</span></span></button>
      <span class="fe-layer-acts">
        <button type="button" class="icon-btn small" data-fe="move-up" data-pid="${esc(c.id)}" aria-label="Move panel ${esc(c.letter)} earlier" ${i ? '' : 'disabled'}>${icon('chevron-up', 14)}</button>
        <button type="button" class="icon-btn small" data-fe="move-down" data-pid="${esc(c.id)}" aria-label="Move panel ${esc(c.letter)} later" ${i < cells.length - 1 ? '' : 'disabled'}>${icon('chevron-down', 14)}</button>
        <button type="button" class="icon-btn small" data-copy="figure" data-copy-run="${esc(S.run.id)}" data-copy-panel="${esc(c.id)}" data-copy-label="panel ${esc(c.letter)}" aria-label="Copy panel ${esc(c.letter)}" title="Copy (PNG, 300 dpi)">${icon('copy', 14)}</button>
        <button type="button" class="icon-btn small" data-fe="hide" data-pid="${esc(c.id)}" aria-label="Hide panel ${esc(c.letter)}" title="Hide">${icon('eye-off', 14)}</button></span>
      ${(anns[c.id] || []).length ? `<ul class="fe-sub">${anns[c.id].map((a) => `<li><button type="button" data-fe="select-ann" data-pid="${esc(c.id)}" data-aid="${esc(a.id)}" class="${S.sel.eid === `ba-ann-${a.id}` ? 'on' : ''}">${icon('type', 13)}<span>${esc(a.text)}</span></button></li>`).join('')}</ul>` : ''}
    </li>`;
  }).join('');
  return `<ol class="fe-layer-list">${rows || '<li class="hint">No panels on the page.</li>'}</ol>
    ${hidden.length ? `<div class="slabel">Hidden</div><ul class="fe-layer-list hidden-list">${hidden.map((p) => `<li class="fe-layer"><span class="fe-layer-text"><span>${esc(p.title || p.id)}</span></span>
      <button type="button" class="icon-btn small" data-fe="show" data-pid="${esc(p.id)}" aria-label="Show ${esc(p.title || p.id)}" title="Show">${icon('eye', 14)}</button></li>`).join('')}</ul>` : ''}
    <button type="button" class="btn small fe-auto" data-fe="auto" ${page().auto ? 'disabled' : ''} title="Put the panels back in reading order">${icon('layout-grid', 14)} Auto-arrange</button>
    <p class="hint fe-hint">Panels are drawn only from stored results. Ask below to add one, e.g. “add a stacked bar of CD4⁺ vs CD4⁻”.</p>`;
}

function elementOrig(pid, eid) { return elementOf(pid, eid);
}

// ------------------------------------------------------------------ the page: inline SVG built from each panel's drawing
function adoptSvg(text, prefix) {
  const doc = new DOMParser().parseFromString(text, 'image/svg+xml');
  const src = doc.documentElement;
  if (!src || src.nodeName !== 'svg') throw new Error('not an SVG drawing');
  src.querySelectorAll('script, foreignObject').forEach((n) => n.remove());
  src.querySelectorAll('style').forEach((n) => n.remove());   // matplotlib's only sets the line-join defaults (below)
  for (const el of [src, ...src.querySelectorAll('[style]')]) {
    const raw = el.getAttribute('style');
    if (!raw) continue;
    el.removeAttribute('style');
    for (const part of raw.split(';')) {
      const i = part.indexOf(':');
      if (i < 0) continue;
      const k = part.slice(0, i).trim().toLowerCase(), v = part.slice(i + 1).trim();
      if (PRES.has(k)) el.setAttribute(k, v);
      else if (k === 'font') {                  // "font: 7px 'Arial', sans-serif" (older matplotlib)
        const m = v.match(/([\d.]+)px\s+(.+)$/);
        if (m) { el.setAttribute('font-size', `${m[1]}px`); el.setAttribute('font-family', m[2]); }
        if (/\bbold\b/.test(v)) el.setAttribute('font-weight', 'bold');
      }
    }
  }
  for (const el of src.querySelectorAll('[id]')) {
    const id = el.getAttribute('id');
    if (id.startsWith('ba-')) {
      const m = id.match(/^(ba-ax\d+-[xy]ticks)-\d+$/);
      el.setAttribute('data-el', m ? m[1] : id);
      if (/-data\d+$/.test(id)) {
        const t = doc.createElementNS(SVGNS, 'title');
        t.textContent = S.data.why_locked.data;
        el.insertBefore(t, el.firstChild);
        el.setAttribute('class', 'fe-data');
      } else el.setAttribute('class', 'fe-text');
    }
    el.setAttribute('id', prefix + id);
  }
  for (const el of src.querySelectorAll('*')) {
    const h = el.getAttributeNS(XLINK, 'href') || el.getAttribute('href');
    if (h && h.startsWith('#')) { el.setAttributeNS(XLINK, 'xlink:href', `#${prefix}${h.slice(1)}`); el.removeAttribute('href'); }
    for (const a of ['clip-path', 'mask', 'fill', 'stroke']) {
      const v = el.getAttribute(a);
      if (v && v.includes('url(#')) el.setAttribute(a, v.replace(/url\(#([^)]+)\)/g, `url(#${prefix}$1)`));
    }
  }
  return src;
}

async function drawPage() {
  const me = S;
  const stage = $('#fe-stage', S.root);
  if (!stage) return;
  const P = page(), k = scale();
  const W = P.width_mm, H = P.height_mm, lead = P.lead_mm;
  const svg = document.createElementNS(SVGNS, 'svg');
  svg.setAttribute('class', 'fe-page');
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  svg.setAttribute('width', String(W * k));
  svg.setAttribute('height', String(H * k));
  svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', `Figure page, ${r1(W)} by ${r1(H)} mm, ${P.cells.length} panels`);
  const paper = document.createElementNS(SVGNS, 'rect');
  paper.setAttribute('width', String(W)); paper.setAttribute('height', String(H)); paper.setAttribute('fill', '#ffffff');
  paper.setAttribute('class', 'fe-paper');
  svg.append(paper);
  for (const [i, c] of P.cells.entries()) {
    const g = document.createElementNS(SVGNS, 'g');
    g.setAttribute('class', `fe-cell ${S.sel.pid === c.id ? 'selected' : ''}`);
    g.setAttribute('data-pid', c.id);
    g.setAttribute('transform', `translate(${c.x_mm} ${c.y_mm})`);
    const hit = document.createElementNS(SVGNS, 'rect');
    hit.setAttribute('class', 'fe-hit');
    hit.setAttribute('width', String(c.w_mm)); hit.setAttribute('height', String(lead + c.h_mm)); hit.setAttribute('fill', 'transparent');
    g.append(hit);
    const lt = document.createElementNS(SVGNS, 'text');
    lt.setAttribute('class', 'fe-letter fe-text');
    lt.setAttribute('data-el', 'letter');
    lt.setAttribute('x', String(0.35)); lt.setAttribute('y', String(lead - 1.06));
    lt.setAttribute('font-size', String(P.letter_size * PT_MM)); lt.setAttribute('font-weight', P.letter_weight || 'bold');
    lt.setAttribute('font-family', 'Arial, Helvetica, Liberation Sans, sans-serif');
    lt.textContent = c.letter || '';
    g.append(lt);
    try {
      const text = await panelSvg(c);
      if (S !== me || !stage.isConnected) return;   // redrawn or left meanwhile: that drawing wins
      const src = adoptSvg(text, `fe${i}_`);
      const inner = document.createElementNS(SVGNS, 'svg');
      inner.setAttribute('class', 'fe-panel');
      inner.setAttribute('x', '0'); inner.setAttribute('y', String(lead));
      inner.setAttribute('width', String(c.w_mm)); inner.setAttribute('height', String(c.h_mm));
      inner.setAttribute('viewBox', src.getAttribute('viewBox') || `0 0 ${c.w_mm / PT_MM} ${c.h_mm / PT_MM}`);
      inner.setAttribute('stroke-linejoin', 'round'); inner.setAttribute('stroke-linecap', 'butt');
      inner.setAttribute('overflow', 'visible');
      for (const n of [...src.childNodes]) inner.append(document.importNode(n, true));
      g.append(inner);
    } catch (e) {
      const t = document.createElementNS(SVGNS, 'text');
      t.setAttribute('x', '4'); t.setAttribute('y', String(lead + 8)); t.setAttribute('font-size', '3');
      t.textContent = `Panel ${c.letter} could not be shown: ${e.message}`;
      g.append(t);
    }
    svg.append(g);
  }
  stage.replaceChildren(svg);
  stage.style.width = `${W * k}px`;
  stage.style.height = `${H * k}px`;
  for (const m of P.missing || []) {             // a layout slot the analysis cannot fill: what is missing (not exported)
    const d = document.createElement('div');
    d.className = 'fe-missing';
    Object.assign(d.style, { left: `${m.x_mm * k}px`, top: `${((m.y_mm || 0) + lead) * k}px`, width: `${m.w_mm * k}px`, height: `${Math.max(14, (m.h_mm || 30)) * k}px` });
    d.innerHTML = `<b>${S.ctx.esc(m.label || m.role || 'Slot')}</b><span>${S.ctx.esc(m.text)}</span>`;
    d.title = 'This slot of the layout is empty: the analysis did not store what it needs. It is not exported.';
    stage.append(d);
  }
  const ab = document.createElement('button');   // the artboard's right edge: drag to resize the page
  ab.type = 'button';
  ab.className = 'fe-artboard';
  ab.dataset.fe = 'artboard';
  ab.setAttribute('aria-label', `Page width ${r1(W)} mm: drag to resize (snaps to the format's columns), or set it in the inspector`);
  ab.title = 'Drag to resize the page';
  stage.append(ab);
  const lab = document.createElement('div');
  lab.className = 'fe-artboard-label';
  lab.id = 'fe-artboard-label';
  const colName = { single: '1 col', onehalf: '1.5 col', double: '2 col' }[P.journal] || 'custom';
  lab.textContent = `${r1(W)} mm, ${colName}, drag the edge to resize`;
  stage.append(lab);
  markSelection();
  renderStatus();
}

// the selection outline, resize handle and the selected text's box: HTML over the page, visible on the white paper
function markSelection() {
  const stage = $('#fe-stage', S.root);
  if (!stage) return;
  stage.querySelectorAll('.fe-sel, .fe-handle, .fe-guide').forEach((n) => n.remove());
  stage.querySelectorAll('.fe-cell').forEach((g) => g.classList.toggle('selected', g.dataset.pid === S.sel.pid));
  stage.querySelectorAll('.fe-text.on').forEach((n) => n.classList.remove('on'));
  const c = S.sel.pid && cellOf(S.sel.pid);
  if (!c) return;
  const k = scale(), lead = page().lead_mm;
  const box = document.createElement('div');
  box.className = `fe-sel ${S.sel.kind === 'panel' ? 'panel' : 'parent'}`;
  Object.assign(box.style, { left: `${c.x_mm * k}px`, top: `${c.y_mm * k}px`, width: `${c.w_mm * k}px`, height: `${(lead + c.h_mm) * k}px` });
  if (S.sel.kind === 'panel') {
    const lab = document.createElement('span');
    lab.className = 'fe-sel-label';
    lab.textContent = `${c.letter}, ${r1(c.w_mm)} × ${r1(lead + c.h_mm)} mm`;
    box.append(lab);
  }
  stage.append(box);
  if (S.sel.kind === 'panel') {
    const hd = document.createElement('button');
    hd.type = 'button';
    hd.className = 'fe-handle';
    hd.setAttribute('aria-label', `Resize panel ${c.letter}: drag, or use the width in the inspector`);
    hd.dataset.fe = 'resize';
    Object.assign(hd.style, { left: `${(c.x_mm + c.w_mm) * k - 7}px`, top: `${(c.y_mm + lead + c.h_mm) * k - 7}px` });
    stage.append(hd);
  }
  const t = selectedTextNode();
  if (t) {
    t.classList.add('on');
    const sr = stage.getBoundingClientRect(), b = t.getBoundingClientRect();
    const tb = document.createElement('div');
    tb.className = 'fe-sel text';
    Object.assign(tb.style, { left: `${b.left - sr.left - 2}px`, top: `${b.top - sr.top - 2}px`, width: `${b.width + 4}px`, height: `${b.height + 4}px` });
    stage.append(tb);
  }
}

function selectedTextNode() {
  const { kind, pid, eid } = S.sel;
  if (!pid || !['text', 'annotation', 'letter'].includes(kind)) return null;
  const g = $(`.fe-cell[data-pid="${CSS.escape(pid)}"]`, S.root);
  if (!g) return null;
  return kind === 'letter' ? $('.fe-letter', g) : g.querySelector(`[data-el="${CSS.escape(eid)}"]`);
}

function renderStatus() {
  const el = $('#fe-status', S.root);
  if (!el) return;
  const { esc } = S.ctx;
  const { kind, pid, eid } = S.sel;
  const c = pid && cellOf(pid);
  let txt;
  if (kind === 'page' || !c) txt = 'Click a panel to select it; click a text to edit it. Data marks come from the stored results and are not editable.';
  else if (kind === 'panel') txt = `<b>Panel ${esc(c.letter)}</b>: drag to move (snaps to the grid and the format's columns), drag the corner to resize; arrow keys move it 1 mm.`;
  else if (kind === 'data') txt = `<b>Panel ${esc(c.letter)}, data mark.</b> ${esc(S.data.why_locked.data)}`;
  else if (kind === 'letter') txt = `<b>Panel letter ${esc(c.letter)}</b>: double-click to change it; its size applies to every letter.`;
  else {
    const e = elementOf(pid, eid) || {};
    txt = `<b>Panel ${esc(c.letter)}, ${esc(ROLE_NAMES[e.role] || 'Text')}</b>: ${e.edit_text ? 'double-click or press Enter to edit the words in place' : esc(S.data.why_locked[e.role] || 'only its size can change')}.`;
  }
  el.innerHTML = txt;
}

// ------------------------------------------------------------------ inspector
function renderInspector() {
  const el = $('#fe-insp', S.root);
  if (!el || !S.data) return;
  const keep = el.scrollTop;
  el.innerHTML = inspectorHtml(E);
  el.scrollTop = keep;
}

// one group's colour: the app's own picker (colorpicker.js), never the native colour input
function colorPopover(s, i) {
  const { esc } = S.ctx;
  const palette = S.data.palette || S.data.okabe_ito || [];
  return `<div class="fe-pop cp-host" data-i="${i}">${pickerHtml(esc, { hex: s.color, title: `Colour of ${s.name}`, palette,
    def: s.default, edited: s.edited,
    note: `Default ${s.default}. Any colour is checked: the figure check says when two groups become hard to tell apart.` })}</div>`;
}

const unitOf = (t) => { const m = String(t || '').match(/\(([^()]+)\)\s*$/); return m ? m[1].trim() : null; };
function annOf(pid, eid) { return ((S.edits.annotations || {})[pid] || []).find((a) => `ba-ann-${a.id}` === eid); }

// ------------------------------------------------------------------ selection
function select(sel) {
  S.sel = sel;
  S.popover = null;
  markSelection();
  renderStatus();
  renderInspector();
  const cd = $('[data-fe="copy-data"]', S.root);
  if (cd) cd.disabled = !sel.pid;
}

// Copy (⌘C): the selected panel as it stands on the page, else the whole figure (figcopy.js)
function copySelection() {
  const c = S.sel.pid && cellOf(S.sel.pid);
  return copyFigure(S.run.id, c ? c.id : null, c ? `panel ${c.letter}` : 'figure');
}

function selectFromTarget(target) {
  const cell = target.closest('.fe-cell');
  if (!cell) return { kind: 'page' };
  const pid = cell.dataset.pid;
  const el = target.closest('[data-el]');
  if (el) {
    const eid = el.dataset.el;
    if (eid === 'letter') return { kind: 'letter', pid };
    if (/-data\d+$/.test(eid)) return { kind: 'data', pid, eid };
    if (eid.startsWith('ba-ann-')) return { kind: 'annotation', pid, eid };
    if (elementOf(pid, eid)) return { kind: 'text', pid, eid };
  }
  return { kind: 'panel', pid };
}

// ------------------------------------------------------------------ edits
function setText(pid, eid, change, summary) {
  const e = elementOf(pid, eid);
  const edits = clone(S.edits);
  if (e && e.role === 'annotation') {
    const a = (edits.annotations[pid] || []).find((x) => `ba-ann-${x.id}` === eid);
    if (!a) return;
    if (change.text !== undefined) a.text = change.text;
    if (change.size !== undefined) a.size = change.size;
    return commit(edits, summary);
  }
  edits.text[pid] = edits.text[pid] || {};
  const cur = { ...(edits.text[pid][eid] || {}) };
  if (change.text !== undefined) { if (e && change.text === e.orig) delete cur.text; else cur.text = change.text; }
  for (const k of ['size', 'dx', 'dy', 'color']) {
    if (change[k] === undefined) continue;
    if (change[k] === null || ((k === 'dx' || k === 'dy') && !change[k])) delete cur[k]; else cur[k] = change[k];
  }
  if (Object.keys(cur).length) edits.text[pid][eid] = cur; else delete edits.text[pid][eid];
  if (!Object.keys(edits.text[pid]).length) delete edits.text[pid];
  const optimistic = change.text !== undefined ? () => {
    const node = selectedTextNode();
    const t = node && (node.matches('text') ? node : node.querySelector('text'));
    if (t) t.textContent = change.text;
  } : null;
  return commit(edits, summary, optimistic);
}

function setCell(pid, k, v) {
  const c = cellOf(pid), P = page();
  if (!c || v === null || !Number.isFinite(Number(v))) return renderInspector();
  v = Number(v);
  if (k === 'w' && (v < P.min_panel_mm || c.x_mm + v > P.width_mm + 0.01)) { S.ctx.toast(v < P.min_panel_mm ? `A panel is at least ${P.min_panel_mm} mm wide (its text would print under ${S.data.min_pt} pt).` : `Panel ${c.letter} would run past the ${P.width_mm} mm page edge.`, true); return renderInspector(); }
  if (k === 'x' && (v < 0 || v + c.w_mm > P.width_mm + 0.01)) { S.ctx.toast(`Panel ${c.letter} would run past the ${P.width_mm} mm page edge.`, true); return renderInspector(); }
  return setLayout((L) => { const p = L.panels.find((x) => x.id === pid); delete p.row; p[{ x: 'x_mm', y: 'y_mm', w: 'w_mm' }[k]] = Math.max(0, v); }, `Panel ${c.letter} ${k === 'w' ? `${v} mm wide` : 'moved'}`);
}

// the page width from the artboard or the inspector: a preset column when it is one (within 0.5 mm), else custom
function setPageWidth(w) {
  const P = page();
  const col = Object.entries(P.columns || {}).find(([, cw]) => Math.abs(cw - w) < 0.5);
  const W = col ? col[1] : Math.round(w * 2) / 2;
  if (W < 40 || W > 300) { S.ctx.toast('A page is 40 to 300 mm wide.', true); return render(); }
  if (Math.abs(W - P.width_mm) < 0.05) return render();
  const edits = rescaleLayout(E, clone(S.edits), W, col ? col[0] : 'custom');
  return commit(edits, `Page ${r1(W)} mm wide${col ? ` (${{ single: '1', onehalf: '1.5', double: '2' }[col[0]]} col)` : ''}`);
}

function checkSize(v) {
  const x = Number(v);
  if (!Number.isFinite(x)) return null;
  if (x < S.data.min_pt) { S.ctx.toast(`${x} pt is below the ${S.data.min_pt} pt minimum at the printed size; not changed.`, true); return null; }
  if (x > S.data.max_pt) { S.ctx.toast(`At most ${S.data.max_pt} pt.`, true); return null; }
  return x;
}

function roleWords(pid, eid) {
  const e = elementOf(pid, eid) || {}, c = cellOf(pid) || {};
  return `${(ROLE_NAMES[e.role] || 'Text').toLowerCase()} of panel ${c.letter || ''}`.trim();
}

function setLayout(mut, summary) {
  const edits = clone(S.edits);
  edits.layout = layoutNow();
  mut(edits.layout, edits);
  return commit(edits, summary);
}

function movePanelOrder(pid, d) {
  const cells = page().cells;
  const i = cells.findIndex((c) => c.id === pid), j = i + d;
  if (i < 0 || j < 0 || j >= cells.length) return;
  const a = cells[i], b = cells[j];
  setLayout((L) => {
    const pa = L.panels[i], pb = L.panels[j];
    // swap places on the page as well as the order, so reading order and letters stay together
    const [ax, ay, bx, by] = [pa.x_mm, pa.y_mm, pb.x_mm, pb.y_mm];
    pa.x_mm = bx; pa.y_mm = by; pb.x_mm = ax; pb.y_mm = ay;
    for (const p of [pa, pb]) p.x_mm = Math.max(0, Math.min(p.x_mm, page().width_mm - p.w_mm));
    L.panels[i] = pb; L.panels[j] = pa;
  }, `Panel ${a.letter} ${d < 0 ? 'before' : 'after'} panel ${b.letter}`);
}

function addAnnotation() {
  const pid = S.sel.pid || (page().cells[0] || {}).id;
  if (!pid) return S.ctx.toast('No panel to put the text on.', true);
  const id = `n${Date.now().toString(36).slice(-6)}`;
  const edits = clone(S.edits);
  (edits.annotations[pid] = edits.annotations[pid] || []).push({ id, text: 'Text', x: 0.55, y: 0.06, size: Math.max(S.data.min_pt, Number(S.data.style.font_size) || 7) });
  S.sel = { kind: 'annotation', pid, eid: `ba-ann-${id}` };
  return commit(edits, `Text added to panel ${(cellOf(pid) || {}).letter}`).then(() => { if (selectedTextNode()) startInplace(); });
}

// ------------------------------------------------------------------ in-place text editing
function startInplace() {
  const node = selectedTextNode();
  if (!node) return;
  const { kind, pid, eid } = S.sel;
  const c = cellOf(pid);
  let value, sizePt;
  if (kind === 'letter') { value = c.letter || ''; sizePt = page().letter_size; }
  else {
    const e = elementOf(pid, eid);
    if (!e || !e.edit_text) return S.ctx.toast(S.data.why_locked[e && e.role] || 'Only its size can change.', true);
    value = e.text; sizePt = e.size;
  }
  const stage = $('#fe-stage', S.root);
  const sr = stage.getBoundingClientRect(), b = node.getBoundingClientRect();
  const ta = document.createElement('textarea');
  ta.className = 'fe-inplace';
  ta.value = value;
  ta.rows = Math.min(4, (value.match(/\n/g) || []).length + 1);
  ta.setAttribute('aria-label', kind === 'letter' ? 'Panel letter' : `Words of the ${roleWords(pid, eid)}`);
  const fs = Math.max(12, sizePt * PT_MM * scale());
  const w = Math.max(140, b.width + 40);
  Object.assign(ta.style, { left: `${Math.max(0, b.left - sr.left + b.width / 2 - w / 2)}px`, top: `${Math.max(0, b.top - sr.top + b.height / 2 - fs * 0.9)}px`, width: `${w}px`, fontSize: `${fs}px` });
  stage.append(ta);
  S.editing = { ta, pid, eid, kind };
  ta.focus(); ta.select();
  let done = false;
  const finish = (save) => {
    if (done) return; done = true;
    const v = ta.value.trim();
    ta.remove(); S.editing = null;
    $('#fe-canvas', S.root)?.focus({ preventScroll: true });
    if (!save || v === value.trim()) return;
    if (!v) return S.ctx.toast('A text cannot be empty: use Reset to go back to the drawn words.', true);
    if (kind === 'letter') return setLetter(pid, v);
    return setText(pid, eid, { text: v }, `Words of the ${roleWords(pid, eid)}`);
  };
  ta.addEventListener('keydown', (k) => {
    k.stopPropagation();
    if (k.key === 'Escape') { k.preventDefault(); finish(false); }
    else if (k.key === 'Enter' && !k.shiftKey) { k.preventDefault(); finish(true); }
  });
  ta.addEventListener('blur', () => finish(true));
}

function setLetter(pid, v) {
  const edits = clone(S.edits);
  edits.letters = edits.letters || {};
  edits.letters.text = { ...(edits.letters.text || {}) };
  if (v) edits.letters.text[pid] = v; else delete edits.letters.text[pid];
  if (!Object.keys(edits.letters.text).length) delete edits.letters.text;
  if (!edits.layout) edits.layout = layoutNow();          // the page keeps its order with a letter of its own
  return commit(edits, `Letter of panel ${(cellOf(pid) || {}).letter}`);
}

// ------------------------------------------------------------------ dragging: move and resize panels, move annotations
function snapX(x, w, pid) {
  const P = page(), W = P.width_mm, tol = Math.max(1.2, 6 / scale());
  const cand = [0, W - w];
  for (const n of [2, 3, 4]) {
    const col = (W - P.gap_mm * (n - 1)) / n;
    for (let k = 1; k < n; k += 1) { cand.push(k * (col + P.gap_mm)); cand.push(k * (col + P.gap_mm) - P.gap_mm - w); }
  }
  for (const o of P.cells) if (o.id !== pid) cand.push(o.x_mm, o.x_mm + o.w_mm + P.gap_mm, o.x_mm + o.w_mm - w, o.x_mm - P.gap_mm - w);
  let best = null;
  for (const c of cand) if (c >= -0.01 && c + w <= W + 0.01 && Math.abs(c - x) <= tol && (!best || Math.abs(c - x) < Math.abs(best - x))) best = c;
  return best !== null ? { v: best, guide: true } : { v: Math.round(x), guide: false };
}
function snapY(y, pid) {
  const P = page(), tol = Math.max(1.2, 6 / scale());
  const cand = [0];
  for (const o of P.cells) if (o.id !== pid) cand.push(o.y_mm, o.y_mm + P.lead_mm + o.h_mm + P.gap_mm);
  let best = null;
  for (const c of cand) if (Math.abs(c - y) <= tol && (!best || Math.abs(c - y) < Math.abs(best - y))) best = c;
  return best !== null ? { v: best, guide: true } : { v: Math.max(0, Math.round(y)), guide: false };
}
function snapW(w, x) {
  const P = page(), W = P.width_mm;
  let best = null;
  for (const s of P.snap_widths) if (Math.abs(s - w) <= 3 && x + s <= W + 0.01 && (!best || Math.abs(s - w) < Math.abs(best - w))) best = s;
  const v = best !== null ? best : Math.round(w);
  return Math.max(P.min_panel_mm, Math.min(v, W - x));
}

function guides(xs, ys) {
  const stage = $('#fe-stage', S.root);
  stage.querySelectorAll('.fe-guide').forEach((n) => n.remove());
  const k = scale(), P = page();
  for (const x of xs) { const g = document.createElement('div'); g.className = 'fe-guide v'; Object.assign(g.style, { left: `${x * k}px`, height: `${P.height_mm * k}px` }); stage.append(g); }
  for (const y of ys) { const g = document.createElement('div'); g.className = 'fe-guide h'; Object.assign(g.style, { top: `${y * k}px`, width: `${P.width_mm * k}px` }); stage.append(g); }
}

function onPointerDown(e) {
  if (e.button !== 0 || S.editing) return;
  if (inspectorPointerDown(E, e)) return;
  const stage = $('#fe-stage', S.root);
  if (!stage) return;
  if (e.target.closest('.fe-artboard')) {
    S.drag = { mode: 'artboard', x0: e.clientX, w0: page().width_mm, moved: false };
    e.preventDefault(); stage.setPointerCapture?.(e.pointerId);
    return;
  }
  if (!stage.contains(e.target)) {                 // the grey backdrop around the page: back to the whole figure
    if (e.target.closest('#fe-canvas') && !e.target.closest('.fe-status') && S.sel.kind !== 'page') select({ kind: 'page' });
    return;
  }
  if (e.target.closest('[data-fe="resize"]')) {
    const c = cellOf(S.sel.pid);
    S.drag = { mode: 'resize', pid: c.id, x0: e.clientX, w0: c.w_mm, moved: false };
    e.preventDefault(); stage.setPointerCapture?.(e.pointerId);
    return;
  }
  const sel = selectFromTarget(e.target);
  if (sel.kind !== S.sel.kind || sel.pid !== S.sel.pid || sel.eid !== S.sel.eid) select(sel);
  if (sel.kind === 'panel' || sel.kind === 'data') {
    const c = cellOf(sel.pid);
    S.drag = { mode: 'move', pid: c.id, x0: e.clientX, y0: e.clientY, cx: c.x_mm, cy: c.y_mm, moved: false };
  } else if (sel.kind === 'annotation') {
    const a = annOf(sel.pid, sel.eid), c = cellOf(sel.pid);
    if (a) S.drag = { mode: 'ann', pid: c.id, eid: sel.eid, x0: e.clientX, y0: e.clientY, ax: a.x, ay: a.y, moved: false };
  } else if (sel.kind === 'text') {               // a text moves by dragging it (an offset in points from where it was drawn)
    const el = elementOf(sel.pid, sel.eid);
    const ed = ((S.edits.text || {})[sel.pid] || {})[sel.eid] || {};
    if (el && el.role !== 'ticks') S.drag = { mode: 'text', pid: sel.pid, eid: sel.eid, x0: e.clientX, y0: e.clientY, dx0: ed.dx || 0, dy0: ed.dy || 0, moved: false };
  }
}

function onPointerMove(e) {
  const d = S.drag;
  if (!d) return;
  const k = scale();
  const dx = (e.clientX - d.x0) / k, dy = (e.clientY - (d.y0 || 0)) / k;
  if (!d.moved && Math.hypot(e.clientX - d.x0, e.clientY - (d.y0 || e.clientY)) < 3) return;
  d.moved = true;
  const stage = $('#fe-stage', S.root);
  const c = d.pid ? cellOf(d.pid) : null;
  const g = d.pid ? stage.querySelector(`.fe-cell[data-pid="${CSS.escape(d.pid)}"]`) : null;
  if (d.mode === 'move') {
    const sx = snapX(Math.max(0, Math.min(d.cx + dx, page().width_mm - c.w_mm)), c.w_mm, d.pid);
    const sy = snapY(Math.max(0, d.cy + dy), d.pid);
    d.nx = sx.v; d.ny = sy.v;
    g.setAttribute('transform', `translate(${d.nx} ${d.ny})`);
    const box = stage.querySelector('.fe-sel.panel');
    if (box) Object.assign(box.style, { left: `${d.nx * k}px`, top: `${d.ny * k}px` });
    const hd = stage.querySelector('.fe-handle');
    if (hd) Object.assign(hd.style, { left: `${(d.nx + c.w_mm) * k - 7}px`, top: `${(d.ny + page().lead_mm + c.h_mm) * k - 7}px` });
    guides(sx.guide ? [d.nx, d.nx + c.w_mm] : [], sy.guide ? [d.ny] : []);
    announceDrag(`Panel ${c.letter}: ${r1(d.nx)}, ${r1(d.ny)} mm`);
  } else if (d.mode === 'resize') {
    const w = snapW(d.w0 + dx, c.x_mm);
    d.nw = w;
    const h = c.h_mm * w / c.w_mm, lead = page().lead_mm;
    const inner = g.querySelector('.fe-panel');
    inner.setAttribute('width', String(w)); inner.setAttribute('height', String(h));
    const box = stage.querySelector('.fe-sel.panel');
    if (box) { Object.assign(box.style, { width: `${w * k}px`, height: `${(lead + h) * k}px` }); const l = box.querySelector('.fe-sel-label'); if (l) l.textContent = `${c.letter}, ${r1(w)} mm wide`; }
    const hd = stage.querySelector('.fe-handle');
    if (hd) Object.assign(hd.style, { left: `${(c.x_mm + w) * k - 7}px`, top: `${(c.y_mm + lead + h) * k - 7}px` });
    guides(page().snap_widths.includes(w) ? [c.x_mm + w] : [], []);
  } else if (d.mode === 'artboard') {
    const P = page();
    let w = Math.max(40, Math.min(300, d.w0 + dx));
    const snap = Object.entries(P.columns || {}).find(([, cw]) => Math.abs(cw - w) <= Math.max(2.5, 8 / k));
    if (snap) w = snap[1];
    d.nw = Math.round(w * 2) / 2;
    stage.style.width = `${d.nw * k}px`;
    const lab = $('#fe-artboard-label', S.root);
    const colName = snap ? { single: '1 col', onehalf: '1.5 col', double: '2 col' }[snap[0]] : 'custom';
    if (lab) lab.textContent = `${r1(d.nw)} mm, ${colName}${snap ? ' (snapped)' : ''}, text keeps its printed size`;
    stage.classList.toggle('fe-snapped', !!snap);
    announceDrag(`Page ${r1(d.nw)} mm wide${snap ? `, ${colName}` : ''}`);
  } else if (d.mode === 'text') {
    const node = selectedTextNode();
    d.ndx = Math.round((d.dx0 + dx / PT_MM) * 2) / 2;
    d.ndy = Math.round((d.dy0 + dy / PT_MM) * 2) / 2;
    if (node) node.setAttribute('transform', `translate(${d.ndx - d.dx0} ${d.ndy - d.dy0})`);
    announceDrag(`Text moved ${r1(d.ndx)}, ${r1(d.ndy)} pt from where it was drawn`);
  } else if (d.mode === 'ann') {
    const node = selectedTextNode();
    d.nax = Math.min(1, Math.max(0, d.ax + dx / c.w_mm));
    d.nay = Math.min(1, Math.max(0, d.ay + dy / c.h_mm));
    if (node) node.setAttribute('transform', `translate(${(d.nax - d.ax) * c.w_mm / PT_MM} ${(d.nay - d.ay) * c.h_mm / PT_MM})`);
  }
}

function announceDrag(t) { const el = $('#fe-status', S.root); if (el) el.textContent = t; }

function onPointerUp() {
  const d = S.drag;
  S.drag = null;
  if (!d || !d.moved) return;
  const c = d.pid ? cellOf(d.pid) : null;
  $('#fe-stage', S.root)?.querySelectorAll('.fe-guide').forEach((n) => n.remove());
  if (d.mode === 'artboard') { if (d.nw && Math.abs(d.nw - d.w0) > 0.2) setPageWidth(d.nw); else drawPage(); return; }
  if (d.mode === 'text') { if (d.ndx !== undefined) setText(d.pid, d.eid, { dx: d.ndx, dy: d.ndy }, `Position of the ${roleWords(d.pid, d.eid)}`); return; }
  if (d.mode === 'move' && (d.nx !== c.x_mm || d.ny !== c.y_mm)) {
    setLayout((L) => { const p = L.panels.find((x) => x.id === d.pid); p.x_mm = d.nx; p.y_mm = d.ny; }, `Panel ${c.letter} moved`);
  } else if (d.mode === 'resize' && d.nw && d.nw !== c.w_mm) {
    setLayout((L) => { const p = L.panels.find((x) => x.id === d.pid); p.w_mm = d.nw; }, `Panel ${c.letter} ${r1(d.nw)} mm wide`);
  } else if (d.mode === 'ann' && d.nax !== undefined) {
    const edits = clone(S.edits);
    const a = (edits.annotations[d.pid] || []).find((x) => `ba-ann-${x.id}` === d.eid);
    if (a) { a.x = Math.round(d.nax * 1000) / 1000; a.y = Math.round(d.nay * 1000) / 1000; commit(edits, `Text moved on panel ${c.letter}`); }
  } else markSelection();
}

// ------------------------------------------------------------------ events
let nudge = null;
function onKey(e) {
  if (!editorActive() || S.editing) return;
  if (e.key === 'Enter' && e.target.matches && e.target.matches('.cp-host [data-cp-hex]')) { e.preventDefault(); pickHex(e.target); return; }
  const inField = e.target.closest('input, textarea, select');
  const mod = e.metaKey || e.ctrlKey;
  const here = S.root.contains(document.activeElement) || !document.activeElement || document.activeElement === document.body;
  if (mod && e.key.toLowerCase() === 'z' && !inField && here) {
    e.preventDefault(); return history(e.shiftKey ? 'redo' : 'undo');
  }
  if (mod && e.key.toLowerCase() === 'y' && !inField && here) { e.preventDefault(); return history('redo'); }
  if (mod && e.key.toLowerCase() === 'c' && !inField && here && !String(window.getSelection() || '').trim()) {
    e.preventDefault(); return copySelection();          // ⌘C: the selected panel, or the whole figure
  }
  if (e.key === 'Escape' && S.popover !== null && e.target.closest('.fe-insp')) {
    e.preventDefault();
    const i = S.popover;
    S.popover = null; renderInspector();
    return $(`[data-fe="color-menu"][data-i="${i}"]`, S.root)?.focus();
  }
  if (!e.target.closest('#fe-canvas')) return;
  if (e.key === 'Escape') { e.preventDefault(); return select(S.sel.kind === 'panel' || S.sel.kind === 'page' ? { kind: 'page' } : { kind: 'panel', pid: S.sel.pid }); }
  if (e.key === 'Enter' && ['text', 'annotation', 'letter'].includes(S.sel.kind)) { e.preventDefault(); return startInplace(); }
  if ((e.key === 'Delete' || e.key === 'Backspace') && S.sel.kind === 'annotation') { e.preventDefault(); return deleteAnnotation(); }
  const arrows = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
  if (arrows[e.key] && S.sel.pid && S.sel.kind === 'panel') {
    e.preventDefault();
    const [ax, ay] = arrows[e.key], step = e.shiftKey ? 5 : 1;
    const c = cellOf(S.sel.pid), P = page();
    c.x_mm = Math.max(0, Math.min(c.x_mm + ax * step, P.width_mm - c.w_mm));
    c.y_mm = Math.max(0, c.y_mm + ay * step);
    const g = $(`.fe-cell[data-pid="${CSS.escape(c.id)}"]`, S.root);
    if (g) g.setAttribute('transform', `translate(${c.x_mm} ${c.y_mm})`);
    markSelection();
    announceDrag(`Panel ${c.letter}: ${r1(c.x_mm)}, ${r1(c.y_mm)} mm`);
    clearTimeout(nudge);
    nudge = setTimeout(() => setLayout(() => {}, `Panel ${c.letter} moved`), 450);
  }
}

function deleteAnnotation() {
  const { pid, eid } = S.sel;
  const edits = clone(S.edits);
  edits.annotations[pid] = (edits.annotations[pid] || []).filter((a) => `ba-ann-${a.id}` !== eid);
  if (!edits.annotations[pid].length) delete edits.annotations[pid];
  S.sel = { kind: 'panel', pid };
  return commit(edits, `Text removed from panel ${(cellOf(pid) || {}).letter}`);
}

async function exportFile(fmt) {
  try {
    announce('Exporting…');
    const r = await S.ctx.api(`/api/runs/${encodeURIComponent(S.run.id)}/figure-editor/export`, { method: 'POST' });
    const a = document.createElement('a');
    a.href = `${S.ctx.base}${r.urls[fmt]}?v=${Date.now()}`;
    a.download = `${(S.ctx.title || 'figure').replace(/[^\w.-]+/g, '_')}_figure.${fmt}`;
    document.body.append(a); a.click(); a.remove();
    S.ctx.toast(`Figure exported (${fmt.toUpperCase()}, ${r.width_mm} × ${r.height_mm} mm; smallest text ${r.smallest_font_pt} pt).`);
  } catch (e) { S.ctx.toast(e.message, true); }
}

function onClick(e) {
  if (!editorActive()) return;
  const cp = e.target.closest('.cp-host [data-cp-pick], .cp-host [data-cp-reset]');
  if (cp && S.root.contains(cp) && !cp.disabled) {           // the colour picker of a group
    const s = (S.data.series || [])[+cp.closest('.cp-host').dataset.i];
    if (!s) return;
    if (cp.dataset.cpReset !== undefined) { const edits = clone(S.edits); delete edits.colors[s.name]; S.popover = null; commit(edits, `Colour of ${s.name} back to the default`); return; }
    setColor(s, cp.dataset.cpPick);
    return;
  }
  const fi = e.target.closest('[data-fi]');
  if (fi && S.root.contains(fi) && !fi.disabled) { handleInspectorClick(E, fi); return; }
  const fl = e.target.closest('[data-fl]');
  if (fl && S.root.contains(fl)) { applyLayout(E, fl.dataset.fl); return; }
  if (e.target.closest('[data-fm-apply],[data-fm-close],[data-fm-style]')) { handleMatchClick(E, e.target); return; }
  if (e.target.closest('.fm-drop') && !e.target.closest('input')) { const inp = $('[data-fm-file]', S.root); if (inp && !(S.match && S.match.image)) inp.click(); return; }
  const t = e.target.closest('[data-fe]');
  if (!t || !S.root.contains(t)) {
    if (S.popover !== null && !e.target.closest('.fe-pop')) { S.popover = null; renderInspector(); }
    return;
  }
  const act = t.dataset.fe, pid = t.dataset.pid;
  const ser = S.data.series || [];
  switch (act) {
    case 'zoom-in': S.zoom = Math.min(3, (S.zoom || fitZoom()) * 1.25); render(); break;
    case 'zoom-out': S.zoom = Math.max(0.25, (S.zoom || fitZoom()) / 1.25); render(); break;
    case 'zoom-fit': S.zoom = S.zoom ? null : 1; render(); break;
    case 'undo': history('undo'); break;
    case 'redo': history('redo'); break;
    case 'add-text': addAnnotation(); break;
    case 'export': exportFile(t.dataset.v); break;
    case 'select-panel': select({ kind: 'panel', pid }); $('#fe-canvas', S.root)?.focus({ preventScroll: true }); break;
    case 'select-ann': select({ kind: 'annotation', pid, eid: `ba-ann-${t.dataset.aid}` }); break;
    case 'select-el': select({ kind: /^ba-ann-/.test(t.dataset.eid) ? 'annotation' : 'text', pid, eid: t.dataset.eid }); break;
    case 'move-up': movePanelOrder(pid, -1); break;
    case 'move-down': movePanelOrder(pid, 1); break;
    case 'hide': { const edits = clone(S.edits); edits.hidden = [...new Set([...(edits.hidden || []), pid])]; if (S.sel.pid === pid) S.sel = { kind: 'page' }; commit(edits, `Panel ${(cellOf(pid) || {}).letter} hidden`); break; }
    case 'show': { const edits = clone(S.edits); edits.hidden = (edits.hidden || []).filter((x) => x !== pid); commit(edits, 'Panel shown'); break; }
    case 'auto': { const edits = clone(S.edits); edits.layout = null; commit(edits, 'Panels back in reading order'); break; }
    case 'edit-inplace': startInplace(); break;
    case 'reset-el': { const edits = clone(S.edits); if (edits.text[S.sel.pid]) { delete edits.text[S.sel.pid][S.sel.eid]; if (!Object.keys(edits.text[S.sel.pid]).length) delete edits.text[S.sel.pid]; } commit(edits, `Reset the ${roleWords(S.sel.pid, S.sel.eid)}`); break; }
    case 'delete-ann': deleteAnnotation(); break;
    case 'reset-letter': setLetter(S.sel.pid, ''); break;
    case 'color-menu': S.popover = S.popover === +t.dataset.i ? null : +t.dataset.i; renderInspector(); $('.cp-pop [data-cp-hex]', S.root)?.focus(); break;
    case 'pick-color': setColor(ser[+t.dataset.i], t.dataset.v); break;
    case 'reset-color': { const s = ser[+t.dataset.i]; const edits = clone(S.edits); delete edits.colors[s.name]; S.popover = null; commit(edits, `Colour of ${s.name} back to the default`); break; }
    case 'copy-legends': {
      const txt = page().cells.map((c) => `${c.letter}. ${c.title}. ${(panelOf(c.id) || {}).legend || ''}`).join('\n\n');
      navigator.clipboard.writeText(txt).then(() => S.ctx.toast('Legends copied.'), () => S.ctx.toast('Could not copy.', true));
      break;
    }
    case 'match': openMatch(E); break;
    case 'copy': copySelection(); break;
    case 'copy-data': { const c = S.sel.pid && cellOf(S.sel.pid); if (c) copyData(S.run.id, c.id, `panel ${c.letter}`); break; }
    case 'select-page': select({ kind: 'page' }); break;
    default: break;
  }
}

function setColor(s, hex) {
  hex = normHex(hex);
  if (!s || !hex) { S.ctx.toast('A colour is a hex value like #0072B2.', true); return; }
  remember(hex);
  const edits = clone(S.edits);
  if (hex.toUpperCase() === s.default.toUpperCase()) delete edits.colors[s.name]; else edits.colors[s.name] = hex.toUpperCase();
  S.popover = null;
  commit(edits, `Colour of ${s.name}`);
}

function pickHex(input) {
  const s = (S.data.series || [])[+input.closest('.cp-host').dataset.i];
  if (!normHex(input.value)) { S.ctx.toast('A colour is a hex value like #0072B2.', true); return; }
  if (s && normHex(input.value) !== normHex(s.color)) setColor(s, input.value);
}

function onChange(e) {
  if (!editorActive()) return;
  if (e.target.matches('.cp-host [data-cp-hex]')) { pickHex(e.target); return; }
  if (e.target.closest('.fm-panel') && handleMatchChange(E, e.target)) return;
  if (e.target.closest('.fe-insp') && handleInspectorChange(E, e.target)) return;
  const t = e.target.closest('[data-fe-in]');
  if (t && S.root.contains(t)) {
    const kind = t.dataset.feIn, { pid, eid } = S.sel;
    if (kind === 'text') { const v = t.value.trim(); if (v) setText(pid, eid, { text: v }, `Words of the ${roleWords(pid, eid)}`); }
    else if (kind === 'size') { const v = checkSize(t.value); if (v !== null) setText(pid, eid, { size: v }, `Size of the ${roleWords(pid, eid)}`); else renderInspector(); }
    else if (kind === 'letter') setLetter(pid, t.value.trim());
    else if (kind === 'add-title') {               // a panel drawn without a title: the style draws one, then it edits like any text
      const v = t.value.trim();
      if (!v) return;
      const st = { ...S.data.style }, labels = clone(st.labels || {});
      labels[pid] = { ...(labels[pid] || {}), title: v };
      // the drawn style resolves the journal preset; keep the saved style free of it (the editor's edits hold it)
      for (const k of ['preset', 'font_size_asked', 'text_min', 'letter_case']) delete st[k];
      restyle({ ...st, font_size: null, labels });
    }
    else if (kind === 'letter-size') { const v = checkSize(t.value); if (v !== null) { const edits = clone(S.edits); edits.letters = { ...(edits.letters || {}), size: v }; commit(edits, 'Size of the panel letters'); } else renderInspector(); }
    else if (['x', 'y', 'w'].includes(kind)) {
      const v = Number(t.value), c = cellOf(pid), P = page();
      if (!Number.isFinite(v)) return;
      if (kind === 'w' && (v < P.min_panel_mm || c.x_mm + v > P.width_mm + 0.01)) { S.ctx.toast(v < P.min_panel_mm ? `A panel is at least ${P.min_panel_mm} mm wide (its text would print under ${S.data.min_pt} pt).` : `Panel ${c.letter} would run past the ${P.width_mm} mm page edge.`, true); return renderInspector(); }
      if (kind === 'x' && (v < 0 || v + c.w_mm > P.width_mm + 0.01)) { S.ctx.toast(`Panel ${c.letter} would run past the ${P.width_mm} mm page edge.`, true); return renderInspector(); }
      setLayout((L) => { const p = L.panels.find((x) => x.id === pid); p[{ x: 'x_mm', y: 'y_mm', w: 'w_mm' }[kind]] = Math.max(0, v); }, `Panel ${c.letter} ${kind === 'w' ? `${v} mm wide` : 'moved'}`);
    } else if (kind === 'ax' || kind === 'ay') {
      const edits = clone(S.edits);
      const a = (edits.annotations[pid] || []).find((x) => `ba-ann-${x.id}` === eid);
      if (a) { a[kind === 'ax' ? 'x' : 'y'] = Math.min(1, Math.max(0, Number(t.value) / 100)); commit(edits, `Text moved on panel ${(cellOf(pid) || {}).letter}`); }
    }
    return;
  }
  if (e.target.name === 'journal' && e.target.form && e.target.form.id === 'fe-style') {
    const w = e.target.form.width_mm; w.disabled = e.target.value !== 'custom';
    const mm = { single: 85, onehalf: 114, double: 174 }[e.target.value]; if (mm) w.value = mm;
  }
}

function restyle(style) {
  if (Number(style.font_size) < S.data.min_pt) { S.ctx.toast(`The font size is at least ${S.data.min_pt} pt.`, true); return; }
  S.busy += 1; renderBusy();
  S.queue = S.queue.then(async () => {
    try {
      await S.ctx.api(`/api/runs/${encodeURIComponent(S.run.id)}/final-figures/style`, { method: 'PUT', json: { style } });
      S.busy -= 1;
      await load();
      announce('Style applied: the panels were redrawn.');
    } catch (err) { S.busy -= 1; S.ctx.toast(err.message, true); renderBusy(); }
  });
}

function onDblClick(e) {
  if (!editorActive()) return;
  if (inspectorDblClick(E, e)) return;
  if (!e.target.closest('#fe-stage')) return;
  const sel = selectFromTarget(e.target);
  if (['text', 'annotation', 'letter'].includes(sel.kind)) { select(sel); startInplace(); }
}

let resizeTimer = null;
document.addEventListener('pointerdown', (e) => { if (editorActive()) onPointerDown(e); });
document.addEventListener('pointermove', (e) => { if (!S) return; if (inspectorPointerMove(e)) return; if (S.drag) onPointerMove(e); });
document.addEventListener('pointerup', () => { if (!S) return; if (inspectorPointerUp()) return; if (S.drag) onPointerUp(); });
document.addEventListener('paste', (e) => { if (editorActive() && !e.target.closest('input, textarea')) onMatchPaste(E, e); });
document.addEventListener('dragover', (e) => { if (editorActive() && e.target.closest('.fm-drop')) e.preventDefault(); });
document.addEventListener('drop', (e) => { if (editorActive()) onMatchDrop(E, e); });
document.addEventListener('pointercancel', () => { if (S && S.drag) { S.drag = null; drawPage(); } });
document.addEventListener('keydown', onKey);
document.addEventListener('keep-changed', () => { if (editorActive() && S.data) renderBusy(); });
document.addEventListener('click', onClick);
document.addEventListener('dblclick', onDblClick);
document.addEventListener('change', onChange);
window.addEventListener('resize', () => {
  if (!editorActive() || S.zoom) return;
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => { if (editorActive() && !S.drag && !S.editing) render(); }, 150);
});
