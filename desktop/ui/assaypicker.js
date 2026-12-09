// The assay picker (approved canvas "AssayPicker"): a popover under the experiment page's assay chip with every assay
// BenchAnalyst supports, each with its own icon and a one-line hint. The detected one is tagged "Detected" and the
// footer says why; "Use <assay>" applies the choice through the assay-override API (PUT .../assay, done by the
// caller). Keyboard: arrows move between tiles, Enter or Space picks, Escape closes, Tab stays inside.
//
//   ASSAYS                                   [{id, name, hint, icon}] in the canvas's order
//   assayMeta(id) -> {id, name, hint, icon}
//   openAssayPicker(anchor, opts)            opts: {current, detected, why, supported, onUse(id), esc}
import { icon } from './icons.js';

export const ASSAYS = [
  { id: 'flow', name: 'Flow cytometry', hint: 'FCS files, gating', icon: 'chart-scatter' },
  { id: 'elisa', name: 'ELISA', hint: 'plate, standard curve', icon: 'test-tube' },
  { id: 'platereader', name: 'Plate reader', hint: 'dose-response, BCA, luciferase', icon: 'grid-3x3' },
  { id: 'qpcr', name: 'qPCR', hint: 'Ct values, fold change', icon: 'assay-qpcr' },
  { id: 'westernblot', name: 'Western blot', hint: 'band densitometry', icon: 'assay-blot' },
  { id: 'gel', name: 'DNA gel', hint: 'band sizes, genotypes', icon: 'assay-gel' },
  { id: 'if', name: 'Immunofluorescence', hint: 'cells, markers, translocation', icon: 'microscope' },
  { id: 'ihc', name: 'Brightfield IHC', hint: 'DAB, positive cells', icon: 'assay-ihc' },
  { id: 'ihc3d', name: '3-D z-stacks', hint: 'nuclei and volumes in 3-D', icon: 'box' },
  { id: 'scrna', name: 'Single-cell RNA-seq', hint: 'clusters, cell types', icon: 'assay-scrna' },
  { id: 'bulkrna', name: 'Bulk RNA-seq', hint: 'count tables, DE genes', icon: 'assay-bulk' },
  { id: 'proteomics', name: 'Proteomics', hint: 'MaxQuant, DIA-NN tables', icon: 'assay-proteomics' },
  { id: 'multiplex', name: 'Multiplex immunoassay', hint: 'Luminex, MSD, LEGENDplex', icon: 'assay-multiplex' },
  { id: 'survival', name: 'Survival, tumour growth', hint: 'Kaplan-Meier, TGI', icon: 'assay-survival' },
  { id: 'calcium', name: 'Calcium imaging', hint: 'movies, ROIs, events', icon: 'activity' },
  { id: 'other', name: 'Something else', hint: 'describe it; a custom step', icon: 'square-plus' },
];
const BY_ID = Object.fromEntries(ASSAYS.map((a) => [a.id, a]));
export function assayMeta(id) {
  return BY_ID[id] || { id, name: id ? String(id) : 'Not identified', hint: '', icon: 'flask-conical' };
}

let P = null;          // the open picker: {el, anchor, picked, opts, restore}

function close(focusAnchor = true) {
  if (!P) return;
  const { el, anchor } = P;
  P = null;
  el.remove();
  document.removeEventListener('mousedown', outside, true);
  anchor.setAttribute('aria-expanded', 'false');
  anchor.classList.remove('open');
  if (focusAnchor) anchor.focus();
}
function outside(e) {
  if (P && !P.el.contains(e.target) && !P.anchor.contains(e.target)) close(false);
}

function list() {
  const sup = new Set(P.opts.supported || ASSAYS.map((a) => a.id));
  // every assay the server supports: the canvas's tiles first, then any the server knows that this file does not
  const known = ASSAYS.filter((a) => sup.has(a.id));
  const extra = [...sup].filter((id) => !BY_ID[id]).map((id) => ({ id, name: id, hint: '', icon: 'flask-conical' }));
  const q = (P.q || '').trim().toLowerCase();
  const all = [...known.filter((a) => a.id !== 'other'), ...extra, ...known.filter((a) => a.id === 'other')];
  return q ? all.filter((a) => `${a.name} ${a.hint} ${a.id}`.toLowerCase().includes(q)) : all;
}

function why() {
  const { esc } = P.opts;
  const o = P.opts, cur = assayMeta(P.picked);
  const det = o.detected ? assayMeta(o.detected).name : null;
  if (P.picked === o.detected) return esc(o.why || `Detected as ${cur.name}.`);
  if (P.picked === 'other') return esc(`You chose something else: the AI plans from your sheet and writes a custom step where no tool fits${det ? `. BioManager Analyst detected ${det}` : ''}.`);
  return esc(`You chose ${cur.name}.${det ? ` BioManager Analyst detected ${det}; changing it re-reads the files as ${cur.name} data.` : ' Analyses read the files as this assay.'}`);
}

function draw(keepFocus) {
  const { esc } = P.opts;
  const tiles = list();
  const cur = assayMeta(P.picked);
  const same = P.picked === P.opts.current;
  P.el.querySelector('.ap-grid').innerHTML = tiles.length ? tiles.map((a) => {
    const on = a.id === P.picked;
    return `<button type="button" class="ap-tile ${on ? 'on' : ''}" data-ap="${esc(a.id)}" aria-pressed="${on}" tabindex="${on ? 0 : -1}">
      <span class="ap-top">${icon(a.icon, 24)}${a.id === P.opts.detected ? '<span class="ap-det">Detected</span>' : ''}</span>
      <span class="ap-name">${esc(a.name)}</span><span class="ap-hint">${esc(a.hint)}</span></button>`;
  }).join('') : '<p class="ap-none">No assay matches. Choose “Something else” to describe it.</p>';
  if (!tiles.some((a) => a.id === P.picked) && tiles.length) P.el.querySelector('.ap-tile').tabIndex = 0;
  P.el.querySelector('.ap-why').innerHTML = why();
  const use = P.el.querySelector('[data-ap-use]');
  use.textContent = `Use ${cur.name}`;
  use.disabled = same;
  use.title = same ? 'This is the assay already in use' : '';
  if (keepFocus) P.el.querySelector(`[data-ap="${CSS.escape(keepFocus)}"]`)?.focus();
}

export function openAssayPicker(anchor, opts) {
  if (P) { close(); return; }
  const { esc } = opts;
  const el = document.createElement('div');
  el.className = 'ap-pop';
  el.setAttribute('role', 'dialog');
  el.setAttribute('aria-label', 'Change the assay');
  el.innerHTML = `<div class="ap-head"><h2 class="ap-title" id="ap-title">What kind of experiment is this?</h2>
      <label class="ap-search">${icon('search', 14)}<input type="search" placeholder="Search assays" aria-label="Search assays" id="ap-q"></label></div>
    <div class="ap-grid" role="group" aria-labelledby="ap-title"></div>
    <div class="ap-foot"><p class="ap-why" aria-live="polite"></p>
      <button type="button" class="btn" data-ap-cancel>Cancel</button><button type="button" class="btn primary" data-ap-use>Use</button></div>`;
  (anchor.closest('.xp-head') || anchor.parentElement).appendChild(el);
  P = { el, anchor, picked: opts.current || opts.detected || 'other', opts, q: '' };
  anchor.setAttribute('aria-expanded', 'true');
  anchor.classList.add('open');
  draw();
  (el.querySelector('.ap-tile.on') || el.querySelector('.ap-tile'))?.focus();
  document.addEventListener('mousedown', outside, true);
  el.addEventListener('click', async (e) => {
    const t = e.target.closest('[data-ap]');
    if (t) { P.picked = t.dataset.ap; draw(t.dataset.ap); return; }
    if (e.target.closest('[data-ap-cancel]')) { close(); return; }
    const u = e.target.closest('[data-ap-use]');
    if (u && !u.disabled) {
      const id = P.picked, done = P.opts.onUse;
      u.disabled = true; u.textContent = 'Saving…';
      try { await done(id); close(false); } catch { if (P) { u.disabled = false; draw(); } }
    }
  });
  el.addEventListener('input', (e) => { if (e.target.id === 'ap-q') { P.q = e.target.value; draw(); } });
  el.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); return; }
    if (e.key === 'Tab') {                       // keep focus inside the dialog
      const f = [...el.querySelectorAll('input, button:not([disabled]), [tabindex="0"]')].filter((x) => x.offsetParent !== null && x.tabIndex >= 0);
      const i = f.indexOf(document.activeElement);
      if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); } else if (!e.shiftKey && i === f.length - 1) { e.preventDefault(); f[0].focus(); }
      return;
    }
    const tile = e.target.closest('.ap-tile');
    if (!tile || !['ArrowRight', 'ArrowLeft', 'ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) return;
    const all = [...el.querySelectorAll('.ap-tile')], i = all.indexOf(tile);
    const cols = Math.max(1, Math.round(el.querySelector('.ap-grid').clientWidth / tile.offsetWidth));
    const j = { ArrowRight: i + 1, ArrowLeft: i - 1, ArrowDown: i + cols, ArrowUp: i - cols, Home: 0, End: all.length - 1 }[e.key];
    if (all[j]) { e.preventDefault(); all.forEach((x) => { x.tabIndex = -1; }); all[j].tabIndex = 0; all[j].focus(); }
  });
}
export function closeAssayPicker() { close(false); }
