// The flow working board inside the analysis bench (bench.js): flow's Result and Adjust content.
//
// Steps: the gating hierarchy is the step list (gates indented under their parent, % of parent for the shown sample).
// Result: for a gate, its plot large with the gate draggable (adjust.js, embedded: Gate), or the board's free view
// (Explore: any channels, scale, another sample overlaid or side by side, backgating); the plot type (dot,
// pseudocolor, contour, density, zebra, histogram), the gating strategy strip and the population across samples; "Add
// to figures". Adjust: the gate's cut or corners, all samples or this sample, its effect from a dry run, Apply as new
// version (adjust.js). Every plot is drawn from the board's downsampled events (flowboard.js), as on the board.
import { icon } from './icons.js';
import { board as FB, popDesc, chan, stat, sampleColor, loadEvents, drawPlot, PLOT_TYPES, SCALES, pathOf, usable,
  ensureEvents, flowHints as boardHints, addFigure, scaleOf } from './flowboard.js';
import { openAdjust, closeAdjust, adjustOpen, adjustAttach, adjustSetType } from './adjust.js';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const pct = (v) => (v == null || Number.isNaN(v) ? '–' : Number(v).toFixed(1));
const FLOW_OPS = new Set(['flow_load', 'flow_declare_panel', 'flow_compensate', 'flow_set_transform', 'flow_gate', 'flow_gate_2d',
  'flow_combine', 'flow_metric', 'flow_cluster', 'flow_remove']);
const F = { mode: 'gate', B: null };

export async function flowSetup(B) {
  F.B = B;
  Object.assign(FB, { ctx: B.ctx, run: B.run, key: B.ctx.akey, data: null, error: null, events: {}, loading: {},
    sample: null, pop: null, type: 'pseudocolor', x: null, y: null, scale: 'gating', overlay: '', backgate: '', compare: '' });
  FB.data = await B.ctx.api(`/api/runs/${encodeURIComponent(B.run)}/board`);
  const samples = usable();
  FB.sample = samples[0] || FB.data.samples[0].name;
  const reported = ((FB.data.metrics || [])[0] || {}).numerator;
  const gated = FB.data.populations.filter((p) => p.name !== 'root');
  FB.pop = popDesc(reported) ? reported : ((gated[gated.length - 1] || {}).name || 'root');
  await ensureEvents();
}
export function flowTeardown() { closeAdjust(); F.B = null; }
export const flowRun = (s) => !!(FB.data && FLOW_OPS.has(s.op));
const isGate = (s) => s.op === 'flow_gate' || s.op === 'flow_gate_2d';
function popOf(s) {
  if (s.population && popDesc(s.population)) return s.population;
  if (s.op === 'flow_set_transform' || s.op === 'flow_compensate' || s.op === 'flow_load' || s.op === 'flow_declare_panel') {
    const first = (popDesc('root') || {}).children || [];
    return first[0] || FB.pop;
  }
  return FB.pop;
}
export function flowStepDecor(s) {
  if (!FB.data || !s.population || !popDesc(s.population) || !['flow_gate', 'flow_gate_2d', 'flow_combine'].includes(s.op)) return null;
  const st = stat(s.population, FB.sample);
  return { depth: Math.max(0, pathOf(s.population).length - 1), pct: st ? st.pct_parent : null, sample: FB.sample };
}
export function flowHints(s) { return FB.data ? boardHints(popOf(s)) : []; }

function axesFor(pop) {
  const d = popDesc(pop) || {};
  return { x: FB.x || d.x || FB.data.channels[0].pnn, y: FB.y || d.y || (FB.data.channels[1] || FB.data.channels[0]).pnn };
}

// ------------------------------------------------------------------ Result
export function flowResult(host, s, B, { preview } = {}) {
  if (!host || !FB.data) return;
  const pop = popOf(s);
  if (FB.pop !== pop) { FB.pop = pop; FB.x = null; FB.y = null; FB.backgate = ''; }
  const gate = isGate(s);
  const mode = gate ? F.mode : 'explore';
  const hist = s.op === 'flow_gate' && (popDesc(pop) || {}).kind === 'threshold' && ((popDesc(pop) || {}).rules || []).length < 2;
  const d = popDesc(pop) || {};
  const typeBtns = PLOT_TYPES.map(([k, l]) => `<button type="button" data-bf-type="${k}" class="${FB.type === k ? 'on' : ''}" aria-pressed="${FB.type === k}">${l}</button>`).join('');
  const samples = FB.data.samples.map((x) => `<button type="button" class="chip bf-sample ${x.name === FB.sample ? 'on' : ''} ${x.excluded ? 'excl' : ''}" data-bf-sample="${esc(x.name)}" aria-pressed="${x.name === FB.sample}" ${x.excluded ? `title="Excluded: ${esc(x.excluded)}"` : ''}>
      <span class="sdot" data-bg="${esc(x.color || '#8E8E93')}" aria-hidden="true"></span>${esc(x.name)}${x.group ? `<span class="bf-grp">${esc(x.group)}</span>` : ''}</button>`).join('');
  const path = pathOf(pop).filter((p) => (popDesc(p) || {}).x);
  host.innerHTML = `<div class="bf-bar">
      ${gate ? `<div class="seg small" role="group" aria-label="Gate or explore"><button type="button" data-bf-mode="gate" class="${mode === 'gate' ? 'on' : ''}" aria-pressed="${mode === 'gate'}">Gate</button><button type="button" data-bf-mode="explore" class="${mode === 'explore' ? 'on' : ''}" aria-pressed="${mode === 'explore'}">Explore</button></div>` : ''}
      ${mode === 'gate' && hist ? '' : `<div class="seg small bf-types" role="group" aria-label="Plot type">${typeBtns}</div>`}
      <span class="grow"></span>
      <span class="bf-menu-anchor"><button type="button" class="btn small" data-bf="fig-menu" aria-haspopup="menu">${icon('image', 14)}Add to figures ${icon('chevron-down', 13)}</button></span>
    </div>
    ${mode === 'explore' ? `<div class="bf-samples" role="group" aria-label="Sample shown">${samples}</div>` : ''}
    <div class="bf-plot" id="bf-plot"></div>
    ${mode === 'explore' ? '<div class="bf-controls" id="bf-controls"></div>' : ''}
    ${path.length ? `<div class="bf-strip" aria-label="Gating strategy for ${esc(FB.sample)}">${path.map((p, i) => `${i ? `<span class="bf-arrow" aria-hidden="true">${icon('chevron-right', 14)}</span>` : ''}
      <button type="button" class="bf-tile ${p === pop ? 'on' : ''}" data-bf-pop="${esc(p)}" title="${esc(p)}"><canvas data-tile="${esc(p)}" aria-label="${esc(p)} gate"></canvas><span>${esc(p)}</span></button>`).join('')}</div>` : ''}
    <div class="br-sec"><h3 class="ba-h">${esc(pop === 'root' ? 'All events' : pop)} across samples${d.parent ? ` <span class="hint">% of ${esc(d.parent === 'root' ? 'all events' : d.parent)}</span>` : ''}</h3><div id="bf-stats"></div></div>`;
  for (const cv of host.querySelectorAll('canvas[data-tile]')) {
    const p = cv.dataset.tile, dd = popDesc(p);
    drawPlot(cv, 92, 68, { sample: FB.sample, pop: p, x: dd.x, y: dd.y, type: FB.type === 'dot' ? 'dot' : 'pseudocolor', scale: 'gating', small: true });
  }
  const plot = host.querySelector('#bf-plot');
  if (mode === 'gate') {
    const open = adjustOpen();
    if (open && open.pop === pop) adjustAttach(plot);
    else plot.innerHTML = '<p class="hint">Reading the events…</p>';
  } else {
    if (adjustOpen() && gate) closeAdjust();
    drawExplore(plot, pop);
    drawControls(host.querySelector('#bf-controls'), pop);
  }
  drawStats(host.querySelector('#bf-stats'), pop, preview);
}
function drawExplore(plot, pop) {
  const { x, y } = axesFor(FB.backgate || pop);
  const pairs = [FB.sample];
  if (FB.compare && FB.compare !== FB.sample) pairs.push(FB.compare);
  const avail = plot.clientWidth || 640;
  const width = Math.max(300, Math.min(pairs.length > 1 ? avail / 2 - 8 : avail - 4, 860));
  const hgt = Math.round(Math.max(300, Math.min(540, width * (pairs.length > 1 ? 0.86 : 0.62))));
  plot.classList.toggle('two', pairs.length > 1);
  plot.innerHTML = pairs.map((s) => `<figure class="bf-fig">${pairs.length > 1 ? `<figcaption><span class="sdot" data-bg="${esc(sampleColor(s))}"></span>${esc(s)}</figcaption>` : ''}
    <canvas class="bf-cv" data-sample="${esc(s)}" role="img" aria-label="${esc(FB.backgate ? `${pop} backgated onto ${FB.backgate}` : `${pop} gate`)} in ${esc(s)}"></canvas></figure>`).join('');
  let shared = null;
  for (const cv of plot.querySelectorAll('canvas.bf-cv')) {
    const o = { sample: cv.dataset.sample, pop: FB.backgate || pop, x, y, type: FB.type, scale: FB.scale,
      overlay: pairs.length > 1 ? '' : FB.overlay, highlight: FB.backgate ? pop : null };
    if (shared) { o.xr = shared.xr; o.yr = FB.type === 'histogram' ? null : shared.yr; }
    const got = drawPlot(cv, Math.round(width), hgt, o);
    if (got && !shared) shared = got;
    cv._plot = got;
  }
}
function drawControls(el, pop) {
  if (!el) return;
  const { x, y } = axesFor(FB.backgate || pop);
  const chans = FB.data.channels.filter((c) => !c.time);
  const opt = (v, l, cur) => `<option value="${esc(v)}" ${v === cur ? 'selected' : ''}>${esc(l)}</option>`;
  const others = FB.data.samples.filter((s) => s.name !== FB.sample);
  const ancestors = pathOf(pop).slice(0, -1).filter((p) => (popDesc(p) || {}).x);
  const g = scaleOf(x, 'gating');
  el.innerHTML = `<label>X <select data-bf-ctl="x">${chans.map((c) => opt(c.pnn, c.label === c.pnn ? c.pnn : `${c.short}, ${c.pnn}`, x)).join('')}</select></label>
    <label class="${FB.type === 'histogram' ? 'off' : ''}">Y <select data-bf-ctl="y" ${FB.type === 'histogram' ? 'disabled' : ''}>${chans.map((c) => opt(c.pnn, c.label === c.pnn ? c.pnn : `${c.short}, ${c.pnn}`, y)).join('')}</select></label>
    <label>Scale <select data-bf-ctl="scale">${SCALES.map(([k, l]) => opt(k, k === 'gating' ? `${l} (${g.kind === 'asinh' ? `asinh ${g.cofactor}` : g.kind})` : l, FB.scale)).join('')}</select></label>
    <label>Overlay <select data-bf-ctl="overlay">${opt('', 'None', FB.overlay)}${others.map((s) => opt(s.name, `${s.name}${s.group ? ` (${s.group})` : ''}`, FB.overlay)).join('')}
      ${FB.type === 'histogram' ? `${opt('all', 'All samples', FB.overlay)}${(FB.data.groups || []).length ? opt('groups', 'Groups pooled', FB.overlay) : ''}` : ''}</select></label>
    <label>Side by side <select data-bf-ctl="compare">${opt('', 'None', FB.compare)}${others.map((s) => opt(s.name, s.name, FB.compare)).join('')}</select></label>
    ${ancestors.length ? `<label>Backgate onto <select data-bf-ctl="backgate">${opt('', 'Off', FB.backgate)}${ancestors.map((p) => opt(p, `${p} plot`, FB.backgate)).join('')}</select></label>` : ''}
    ${FB.x || FB.y ? '<button type="button" class="linkish" data-bf="reset-axes">Gate axes</button>' : ''}`;
}
function drawStats(el, pop, preview) {
  if (!el) return;
  const d = popDesc(pop) || {};
  const { x } = axesFor(pop);
  const xc = chan(x) || {};
  const after = preview && preview.populations && preview.populations[pop];
  const rows = FB.data.samples.map((s) => {
    const st = stat(pop, s.name), m = ((FB.data.mfi || {})[pop] || {})[s.name] || {};
    if (!st) return '';
    const a = after && after[s.name] ? after[s.name].after : null;
    return `<tr class="${s.name === FB.sample ? 'on' : ''} ${s.excluded ? 'excl' : ''}" data-bf-sample="${esc(s.name)}"><th scope="row"><span class="sdot" data-bg="${esc(s.color || '#8E8E93')}"></span>${esc(s.name)}${s.group ? ` <span class="hint">${esc(s.group)}</span>` : ''}${s.excluded ? ' <span class="hint">excluded</span>' : ''}</th>
      <td class="num">${pct(st.pct_parent)}</td>${after ? `<td class="num ${a != null && Math.abs(a - st.pct_parent) >= 0.05 ? 'chg' : ''}">${pct(a)}</td>` : ''}<td class="num">${pct(st.pct_total)}</td><td class="num">${Number(st.count).toLocaleString()}</td>
      <td class="num">${m[x] != null ? fmtMfi(m[x]) : '–'}</td></tr>`;
  }).join('');
  el.innerHTML = `<table class="kt bf-table"><thead><tr><th>Sample</th><th class="num" title="% of ${esc(d.parent === 'root' ? 'all events' : d.parent || '')}">% of parent</th>${after ? '<th class="num">After</th>' : ''}<th class="num">% of all</th><th class="num">Events</th>
    <th class="num" title="Median of ${esc(xc.label || x)} in ${esc(pop)} (stored scale)">Median ${esc(xc.short || x)}</th></tr></thead><tbody>${rows}</tbody></table>`;
}
function fmtMfi(v) { return Math.abs(v) >= 1000 ? Math.round(v).toLocaleString() : Number(v.toPrecision(3)).toString(); }

// ------------------------------------------------------------------ Adjust (a gate's settings and effect)
export async function flowAdjust(panelHost, s, B) {
  const pop = popOf(s);
  const plot = document.querySelector('#bf-plot');
  if (F.mode !== 'gate' || !plot) {
    panelHost.innerHTML = `<p class="ba-none">Switch the plot to <button type="button" class="linkish" data-bf-mode="gate">Gate</button> to move the ${esc(pop)} gate.</p>`;
    return;
  }
  const open = adjustOpen();
  if (open && open.pop === pop && document.querySelector('#adj-effect')) return;
  await openAdjust({ ctx: B.ctx, pop, sample: FB.sample, plotHost: plot, panelHost, type: FB.type,
    onSample: (smp) => { FB.sample = smp; F.B && redrawSteps(); } });
}
function redrawSteps() { import('./bench.js').then((m) => m.redrawSteps()); }
function redrawAll() { import('./bench.js').then((m) => m.redrawBench()); }
function redrawResult() { import('./bench.js').then((m) => m.redrawResult()); }

// ------------------------------------------------------------------ events
function closeMenu() { document.querySelector('#bf-fig-menu')?.remove(); }
document.addEventListener('click', async (e) => {
  if (!e.target.closest || !e.target.closest('#bench')) { if (!e.target.closest?.('#bf-fig-menu')) closeMenu(); return; }
  const t = e.target.closest('[data-bf],[data-bf-type],[data-bf-mode],[data-bf-sample],[data-bf-pop],[data-bf-figure]');
  if (!t || t.closest('.adj-samples-bar')) return;
  e.stopPropagation();
  if (t.dataset.bfFigure) { closeMenu(); return addFigure(t.dataset.bfFigure); }
  if (t.dataset.bf === 'fig-menu') {
    if (document.querySelector('#bf-fig-menu')) return closeMenu();
    const type = (PLOT_TYPES.find(([k]) => k === FB.type) || [, 'plot'])[1].toLowerCase();
    t.parentElement.insertAdjacentHTML('beforeend', `<div class="bf-menu" id="bf-fig-menu" role="menu">
      <button type="button" role="menuitem" data-bf-figure="flow_plot">${icon('chart-scatter', 15)}This plot (${esc(type)}, with gates and %)</button>
      <button type="button" role="menuitem" data-bf-figure="flow_strategy">${icon('route', 15)}Gating strategy row for ${esc(FB.pop)}</button></div>`);
    return;
  }
  if (t.dataset.bf === 'reset-axes') { FB.x = null; FB.y = null; return redrawResult(); }
  if (t.dataset.bfMode) { F.mode = t.dataset.bfMode; if (F.mode === 'explore') closeAdjust(); return redrawAll(); }
  if (t.dataset.bfType) {
    FB.type = t.dataset.bfType;
    if (FB.type !== 'histogram' && ['all', 'groups'].includes(FB.overlay)) FB.overlay = '';
    if (adjustOpen() && F.mode === 'gate') { adjustSetType(FB.type); document.querySelectorAll('#bench [data-bf-type]').forEach((b) => { b.classList.toggle('on', b.dataset.bfType === FB.type); b.setAttribute('aria-pressed', String(b.dataset.bfType === FB.type)); }); return; }
    await ensureEvents(); return redrawResult();
  }
  if (t.dataset.bfSample) {
    FB.sample = t.dataset.bfSample; if (FB.compare === FB.sample) FB.compare = '';
    try { await loadEvents(FB.sample); } catch { /* the plot says so */ }
    return redrawAll();
  }
  if (t.dataset.bfPop) {
    // the strip's tiles select that population's own step
    const B = F.B;
    const st = B && B.doc.steps.find((x) => x.population === t.dataset.bfPop && (x.op === 'flow_gate' || x.op === 'flow_gate_2d' || x.op === 'flow_combine'));
    if (st) { const m = await import('./bench.js'); m.bench.sel = st.id; closeAdjust(); m.redrawBench(); }
  }
}, true);
document.addEventListener('change', async (e) => {
  const c = e.target.closest && e.target.closest('#bench [data-bf-ctl]');
  if (!c) return;
  const k = c.dataset.bfCtl, v = c.value;
  if (k === 'x' || k === 'y') FB[k] = v;
  if (k === 'scale') FB.scale = v;
  if (k === 'overlay') { FB.overlay = v; FB.compare = ''; }
  if (k === 'compare') { FB.compare = v; FB.overlay = ''; }
  if (k === 'backgate') FB.backgate = v;
  await ensureEvents();
  redrawResult();
});
// a click on a gate in the explore plot opens that population's step (as on the board)
document.addEventListener('dblclick', async (e) => {
  const cv = e.target.closest && e.target.closest('#bench canvas.bf-cv');
  if (!cv || !cv._plot) return;
  const b = cv.getBoundingClientRect(), x = e.clientX - b.left, y = e.clientY - b.top;
  const inPoly = (pts) => { let c = false; for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) { const [xi, yi] = pts[i], [xj, yj] = pts[j]; if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / ((yj - yi) || 1e-9) + xi) c = !c; } return c; };
  const hit = (cv._plot.gates || []).find((g) => (g.kind === 'poly' ? inPoly(g.pts) : x >= g.x0 && x <= g.x1 && y >= g.y0 && y <= g.y1));
  if (!hit) return;
  const m = await import('./bench.js');
  const st = m.bench.doc.steps.find((s) => s.population === hit.pop && (s.op === 'flow_gate' || s.op === 'flow_gate_2d'));
  if (st) { F.mode = 'gate'; m.bench.sel = st.id; m.redrawBench(); }
});
