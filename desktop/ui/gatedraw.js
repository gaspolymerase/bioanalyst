// Draw a new gate (the gate workbench's second half): pick the parent population and the channels, draw a
// rectangle, polygon, ellipse, quadrant or 1-D range on the large plot of one sample, and see it on every sample at
// once with its % (estimated here from the board's events, then exact from a dry run on the server). "Add the gate"
// makes it a step of an analysis built by hand (POST /api/manual/{jid}/gate-changes) or a new version of a finished
// analysis (POST /api/runs/{jid}/regate): {"kind": "add_gate", ...}, placed before the first metric, test or table,
// with its % of the parent (revise.gate_anchor, revise.added_gate_calls). Plain ES module, no inline styles.
import { icon } from './icons.js';
import { withEnvConfirm } from './environment.js';
import { board as FB, popDesc, chan, sampleColor, loadEvents, mask, scaleOf, fwd, tokens, setupCanvas, drawPlot, usable } from './flowboard.js';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const f1 = (v) => (v == null || Number.isNaN(v) ? 'n/a' : Number(v).toFixed(1));
const sig = (v) => Number(Number(v).toPrecision(5));
const TOOLS = [['rectangle', 'Rectangle', 'square'], ['polygon', 'Polygon', 'spline'], ['ellipse', 'Ellipse', 'circle-dot'],
  ['quadrant', 'Quadrant', 'crosshair'], ['range', 'Range (1-D)', 'arrow-up-down']];
const SHAPE_COLOR = '#D55E00';

let G = null;     // the open drawing

export async function openGateDraw({ ctx, parent, x, y, onClose }) {
  closeGateDraw(true);
  const ch = FB.data.channels || [];
  G = { ctx, onClose, parent: parent || 'root', x: x || (ch[0] || {}).pnn, y: y || (ch[1] || ch[0] || {}).pnn,
    tool: 'rectangle', shape: null, drag: null, pts: [], focus: usable()[0] || FB.data.samples[0].name,
    names: {}, metric: true, preview: null, seq: 0, busy: false };
  document.body.insertAdjacentHTML('beforeend', `<div class="adj-sheet gw" id="gd-sheet" role="dialog" aria-modal="true" aria-label="Draw a new gate"><p class="empty">Reading the events of every sample…</p></div>`);
  try { await Promise.all(FB.data.samples.map((s) => loadEvents(s.name))); } catch (e) { ctx.toast(String(e.message || e), true); }
  if (!G) return;
  render();
}
export function closeGateDraw(silent) {
  document.querySelector('#gd-sheet')?.remove();
  const oc = G && G.onClose;
  G = null;
  if (oc && !silent) oc();
}
const samples = () => FB.data.samples.map((s) => s.name);
const short = (pnn) => (chan(pnn) || {}).short || pnn;
const popName = (p) => (p === 'root' ? 'all events' : p);
const byHand = () => !!(window.BAManual && window.BAManual.isManual(FB.run));

// ------------------------------------------------------------------ the shape, its gates and membership
function gatesOf() {        // [{name, tool, args}] of the drawn shape (a quadrant is four gates)
  const s = G.shape;
  if (!s) return [];
  const nm = (k, d) => (G.names[k] || d).trim();
  if (s.kind === 'quadrant') {
    const X = short(G.x), Y = short(G.y);
    return [['>', '>', `${X}+${Y}+`], ['>', '<', `${X}+${Y}-`], ['<', '>', `${X}-${Y}+`], ['<', '<', `${X}-${Y}-`]].map(([ox, oy, d], i) => ({
      name: nm(`q${i}`, d), tool: 'flow_gate', test: { ox, oy },
      args: { parent: G.parent, rules: [{ channel: G.x, op: ox, threshold: sig(s.at[0]) }, { channel: G.y, op: oy, threshold: sig(s.at[1]) }] } }));
  }
  if (s.kind === 'range') {
    return [{ name: nm('g', `${short(G.x)} mid`), tool: 'flow_gate',
      args: { parent: G.parent, rules: [{ channel: G.x, op: '>', threshold: sig(s.lo) }, { channel: G.x, op: '<', threshold: sig(s.hi) }] } }];
  }
  const geo = s.kind === 'rectangle' ? { rectangle: [[sig(s.x0), sig(s.y0)], [sig(s.x1), sig(s.y1)]] }
    : s.kind === 'ellipse' ? { ellipse: { center: [sig(s.cx), sig(s.cy)], axes: [sig(s.a), sig(s.b)], angle: 0 } }
      : { polygon: s.pts.map(([a, b]) => [sig(a), sig(b)]) };
  return [{ name: nm('g', `${short(G.x)}/${short(G.y)} gate`), tool: 'flow_gate_2d', args: { parent: G.parent, x: G.x, y: G.y, ...geo } }];
}
function inPoly(x, y, P) {
  let c = false;
  for (let i = 0, j = P.length - 1; i < P.length; j = i++) { const [xi, yi] = P[i], [xj, yj] = P[j]; if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / ((yj - yi) || 1e-12) + xi) c = !c; }
  return c;
}
function tester(gate) {     // (x, y) on the gating scale -> in this gate
  const s = G.shape;
  if (s.kind === 'quadrant') { const { ox, oy } = gate.test; return (x, y) => (ox === '>' ? x > s.at[0] : x <= s.at[0]) && (oy === '>' ? y > s.at[1] : y <= s.at[1]); }
  if (s.kind === 'range') return (x) => x > s.lo && x <= s.hi;
  if (s.kind === 'rectangle') return (x, y) => x >= Math.min(s.x0, s.x1) && x <= Math.max(s.x0, s.x1) && y >= Math.min(s.y0, s.y1) && y <= Math.max(s.y0, s.y1);
  if (s.kind === 'ellipse') return (x, y) => ((x - s.cx) / s.a) ** 2 + ((y - s.cy) / s.b) ** 2 <= 1;
  return (x, y) => inPoly(x, y, s.pts);
}
function estimate(smp, gate) {   // % of the parent in this sample, from the board's events
  const ev = FB.events[smp];
  if (!ev || !G.shape) return null;
  const pm = mask(smp, G.parent), sx = scaleOf(G.x, 'gating'), sy = scaleOf(G.y, 'gating');
  const X = ev.cols[G.x], Y = ev.cols[G.y], t = tester(gate);
  let n = 0, k = 0;
  for (let i = 0; i < ev.n; i++) { if (!pm[i]) continue; n++; if (t(fwd(sx, X[i]), Y ? fwd(sy, Y[i]) : 0)) k++; }
  return n ? 100 * k / n : null;
}
function exact(smp, name) {
  const p = G.preview && G.preview.seq === G.seq && G.preview.populations && G.preview.populations[name];
  return p && p[smp] ? p[smp].after : null;
}
const shown = (smp, g) => { const ex = exact(smp, g.name); return ex != null ? `${f1(ex)}%` : `${f1(estimate(smp, g))}%${G.shape ? ' ≈' : ''}`; };

// ------------------------------------------------------------------ layout
function chanOptions(cur) { return (FB.data.channels || []).map((c) => `<option value="${esc(c.pnn)}" ${c.pnn === cur ? 'selected' : ''}>${esc(c.short || c.pnn)}</option>`).join(''); }
function render() {
  const el = document.querySelector('#gd-sheet');
  if (!el || !G) return;
  const pops = (FB.data.populations || []).map((p) => p.name);
  const gates = gatesOf();
  const oneD = G.tool === 'range';
  el.innerHTML = `<div class="gw-head"><div class="adj-title"><span class="fb-kicker">Gate workbench</span><b>Draw a new gate</b>
      <span class="hint">inside ${esc(popName(G.parent))}</span></div>
      <div class="gw-head-acts"><button type="button" class="icon-btn" data-gd="close" aria-label="Close without adding">${icon('x', 18)}</button></div></div>
    <div class="gw-body">
      <section class="gw-main" aria-label="Plots">
        <div class="gd-bar">
          <label class="gd-field">Inside <select data-gd-set="parent">${pops.map((p) => `<option value="${esc(p)}" ${p === G.parent ? 'selected' : ''}>${esc(popName(p))}</option>`).join('')}</select></label>
          <label class="gd-field">X <select data-gd-set="x">${chanOptions(G.x)}</select></label>
          ${oneD ? '' : `<label class="gd-field">Y <select data-gd-set="y">${chanOptions(G.y)}</select></label>`}
          <label class="gd-field">Sample <select data-gd-set="focus">${samples().map((s) => `<option value="${esc(s)}" ${s === G.focus ? 'selected' : ''}>${esc(s)}</option>`).join('')}</select></label>
        </div>
        <div class="seg small gd-tools" role="radiogroup" aria-label="Shape">${TOOLS.map(([k, l, ic]) => `<button type="button" role="radio" data-gd-tool="${k}" class="${G.tool === k ? 'on' : ''}" aria-checked="${G.tool === k}">${icon(ic, 14)}${l}</button>`).join('')}</div>
        <p class="hint gd-how">${{ rectangle: 'Drag a rectangle on the plot.', polygon: 'Click the corners; click the first corner (or double-click) to close it.', ellipse: 'Drag from the centre outwards.', quadrant: 'Click where the two cuts cross: four gates, one per quadrant.', range: 'Drag across the histogram: the events between the two cuts.' }[G.tool]}${G.shape ? ' Draw again to replace it.' : ''}</p>
        <canvas class="adj-cv gd-cv" id="gd-cv" role="img" aria-label="${esc(popName(G.parent))} in ${esc(G.focus)}: draw the gate here"></canvas>
        <h3 class="gw-h">Every sample <span class="hint">the drawn gate on each; click one to draw on it large</span></h3>
        <div class="gw-grid" role="group" aria-label="Every sample">${samples().map((smp) => `<button type="button" class="gw-tile ${smp === G.focus ? 'on' : ''}" data-gd-sample="${esc(smp)}" aria-pressed="${smp === G.focus}">
          <canvas data-gd-tile="${esc(smp)}" role="img" aria-label="${esc(smp)}"></canvas>
          <span class="gw-tile-lab"><span class="sdot" data-bg="${esc(sampleColor(smp))}"></span><span class="gw-tname">${esc(smp)}</span><b data-gd-pct="${esc(smp)}">${gates.length ? esc(gates.map((g) => shown(smp, g)).join(' · ')) : ''}</b></span></button>`).join('')}</div>
      </section>
      <aside class="adj-panel gw-panel" aria-label="The new gate">
        ${gates.length ? `<div class="fb-label">Name${gates.length > 1 ? 's' : ''}</div>
          ${gates.map((g, i) => `<label class="gd-name"><input type="text" data-gd-name="${G.shape.kind === 'quadrant' ? `q${i}` : 'g'}" value="${esc(g.name)}" aria-label="Name of gate ${i + 1}"></label>`).join('')}
          <label class="gd-check"><input type="checkbox" data-gd-set="metric" ${G.metric ? 'checked' : ''}> Add ${gates.length > 1 ? 'their' : 'its'} % of ${esc(popName(G.parent))} as a result</label>
          <div class="fb-label">Effect <span class="adj-status">${G.busy ? 'checking…' : G.preview && G.preview.seq === G.seq ? 'exact' : 'estimated'}</span></div>
          <table class="gd-eff"><thead><tr><th>Sample</th>${gates.map((g) => `<th>${esc(g.name)}</th>`).join('')}</tr></thead>
            <tbody>${samples().map((smp) => `<tr><td>${esc(smp)}</td>${gates.map((g) => `<td>${esc(shown(smp, g))}</td>`).join('')}</tr>`).join('')}</tbody></table>
          ${G.err ? `<p class="ba-err" role="alert">${esc(G.err)}</p>` : ''}
          <div class="adj-actions"><button type="button" class="btn primary" data-gd="add" ${G.busy ? 'disabled' : ''}>${byHand() ? 'Add the gate' : 'Add as a new version'}</button><button type="button" class="btn" data-gd="clear">Clear</button></div>
          <p class="hint adj-foot">${byHand() ? 'The gate becomes a step before the first metric, test or table; Undo takes it back.' : 'A new version from the recorded steps with this gate, without the model; this version is kept.'}</p>`
    : `<p class="hint">Draw a ${esc(TOOLS.find((t) => t[0] === G.tool)[1].toLowerCase())} on the plot. It is shown on every sample with its % of ${esc(popName(G.parent))} before anything is added.</p>`}
      </aside></div>`;
  draw();
}

// ------------------------------------------------------------------ plots
function plotOpts(smp, small) {
  return { sample: smp, pop: G.parent, of: G.parent, x: G.x, y: G.tool === 'range' ? G.x : G.y,
    type: G.tool === 'range' ? 'histogram' : (small ? 'pseudocolor' : 'pseudocolor'), scale: 'gating', small, hideLabels: small };
}
function overlay(g, map, live) {
  const s = live || G.shape;
  if (!s) return;
  const { px, py, M, pw, ph } = map;
  g.save(); g.beginPath(); g.rect(M.l, M.t, pw, ph); g.clip();
  g.strokeStyle = SHAPE_COLOR; g.fillStyle = SHAPE_COLOR; g.lineWidth = 2;
  const fill = () => { g.globalAlpha = 0.1; g.fill(); g.globalAlpha = 1; g.stroke(); };
  if (s.kind === 'rectangle') { g.beginPath(); g.rect(px(Math.min(s.x0, s.x1)), py(Math.max(s.y0, s.y1)), Math.abs(px(s.x1) - px(s.x0)), Math.abs(py(s.y1) - py(s.y0))); fill(); }
  else if (s.kind === 'ellipse') { g.beginPath(); g.ellipse(px(s.cx), py(s.cy), Math.abs(px(s.cx + s.a) - px(s.cx)), Math.abs(py(s.cy + s.b) - py(s.cy)), 0, 0, Math.PI * 2); fill(); }
  else if (s.kind === 'polygon') {
    g.beginPath(); s.pts.forEach(([a, b], i) => (i ? g.lineTo(px(a), py(b)) : g.moveTo(px(a), py(b))));
    if (s.closed !== false) { g.closePath(); fill(); } else { if (s.hover) g.lineTo(px(s.hover[0]), py(s.hover[1])); g.stroke(); }
    for (const [a, b] of s.pts) { g.beginPath(); g.arc(px(a), py(b), 4, 0, Math.PI * 2); g.fill(); }
  } else if (s.kind === 'quadrant') {
    g.beginPath(); g.moveTo(px(s.at[0]), M.t); g.lineTo(px(s.at[0]), M.t + ph); g.moveTo(M.l, py(s.at[1])); g.lineTo(M.l + pw, py(s.at[1])); g.stroke();
  } else if (s.kind === 'range') {
    g.globalAlpha = 0.1; g.fillRect(px(Math.min(s.lo, s.hi)), M.t, Math.abs(px(s.hi) - px(s.lo)), ph); g.globalAlpha = 1;
    g.beginPath(); for (const v of [s.lo, s.hi]) { g.moveTo(px(v), M.t); g.lineTo(px(v), M.t + ph); } g.stroke();
  }
  g.restore();
}
function draw() {
  const cv = document.querySelector('#gd-cv');
  if (!cv || !G) return;
  const w = Math.round(Math.max(360, Math.min(820, cv.parentElement.clientWidth - 8))), h = Math.round(Math.max(300, Math.min(500, w * 0.6)));
  const got = drawPlot(cv, w, h, plotOpts(G.focus, false));
  G.map = got ? got.map : null;
  if (got) overlay(cv.getContext('2d'), got.map, G.live);
  for (const t of document.querySelectorAll('#gd-sheet [data-gd-tile]')) {
    const smp = t.dataset.gdTile;
    const r = drawPlot(t, 176, 140, plotOpts(smp, true));
    if (r) overlay(t.getContext('2d'), r.map);
  }
}
function paintNumbers() {
  const gates = gatesOf();
  for (const b of document.querySelectorAll('#gd-sheet [data-gd-pct]')) b.textContent = gates.map((g) => shown(b.dataset.gdPct, g)).join(' · ');
}

// ------------------------------------------------------------------ drawing on the large plot
function at(e) {
  const cv = document.querySelector('#gd-cv');
  if (!cv || !G.map) return null;
  const r = cv.getBoundingClientRect();
  const x = e.clientX - r.left, y = e.clientY - r.top;
  return [G.map.ix(x), G.map.iy(y)];
}
function done(shape) {
  G.shape = shape; G.live = null; G.drag = null; G.seq++; G.preview = null; G.err = null;
  render(); schedule();
}
document.addEventListener('pointerdown', (e) => {
  if (!G || !e.target.closest || !e.target.closest('#gd-cv')) return;
  const p = at(e);
  if (!p) return;
  e.preventDefault();
  if (G.tool === 'quadrant') return done({ kind: 'quadrant', at: p });
  if (G.tool === 'polygon') {
    const live = G.live && G.live.kind === 'polygon' ? G.live : { kind: 'polygon', pts: [], closed: false };
    const first = live.pts[0];
    if (first && live.pts.length >= 3 && Math.hypot(G.map.px(first[0]) - G.map.px(p[0]), G.map.py(first[1]) - G.map.py(p[1])) < 9) {
      return done({ kind: 'polygon', pts: live.pts });
    }
    live.pts.push(p); G.live = live; draw(); return;
  }
  G.drag = { start: p };
});
document.addEventListener('pointermove', (e) => {
  if (!G) return;
  if (G.live && G.live.kind === 'polygon' && e.target.closest && e.target.closest('#gd-cv')) { const p = at(e); if (p) { G.live.hover = p; draw(); } return; }
  if (!G.drag) return;
  const p = at(e);
  if (!p) return;
  const [x0, y0] = G.drag.start;
  G.live = G.tool === 'rectangle' ? { kind: 'rectangle', x0, y0, x1: p[0], y1: p[1] }
    : G.tool === 'ellipse' ? { kind: 'ellipse', cx: x0, cy: y0, a: Math.abs(p[0] - x0) || 1e-9, b: Math.abs(p[1] - y0) || 1e-9 }
      : { kind: 'range', lo: Math.min(x0, p[0]), hi: Math.max(x0, p[0]) };
  draw();
});
document.addEventListener('pointerup', () => {
  if (!G || !G.drag) return;
  const s = G.live;
  G.drag = null;
  const big = s && G.map && (s.kind === 'rectangle' ? Math.abs(G.map.px(s.x1) - G.map.px(s.x0)) > 4 && Math.abs(G.map.py(s.y1) - G.map.py(s.y0)) > 4
    : s.kind === 'ellipse' ? Math.abs(G.map.px(s.cx + s.a) - G.map.px(s.cx)) > 3 && Math.abs(G.map.py(s.cy + s.b) - G.map.py(s.cy)) > 3
      : Math.abs(G.map.px(s.hi) - G.map.px(s.lo)) > 3);
  if (big) done(s); else { G.live = null; draw(); }
});
document.addEventListener('dblclick', (e) => {
  if (!G || !e.target.closest || !e.target.closest('#gd-cv') || !G.live || G.live.kind !== 'polygon') return;
  const pts = G.live.pts.slice(0, -1);        // the double-click's own second point
  if (pts.length >= 3) done({ kind: 'polygon', pts });
});

// ------------------------------------------------------------------ exact numbers: a dry run with the new gate
function changesOf() {
  return gatesOf().map((g) => ({ kind: 'add_gate', target: g.name, tool: g.tool, metric: G.metric, args: { name: g.name, ...g.args } }));
}
function schedule() {
  clearTimeout(G.timer);
  if (!G.shape) return;
  const seq = G.seq;
  G.timer = setTimeout(async () => {
    if (!G || G.seq !== seq) return;
    G.busy = true; paintStatus();
    try {
      const r = await G.ctx.api(`/api/runs/${encodeURIComponent(FB.run)}/board/preview`, { method: 'POST', json: { changes: changesOf() } });
      if (G && G.seq === seq) { G.preview = { ...r, seq }; G.err = (r.errors || []).join('; ') || null; }
    } catch (err) { if (G && G.seq === seq) G.err = String(err.message || err); }
    if (!G || G.seq !== seq) return;
    G.busy = false;
    render();
  }, 300);
}
function paintStatus() { const s = document.querySelector('#gd-sheet .adj-status'); if (s) s.textContent = G.busy ? 'checking…' : 'estimated'; }

async function add(btn) {
  const gates = gatesOf();
  const known = new Set((FB.data.populations || []).map((p) => p.name));
  const bad = gates.find((g) => !g.name || known.has(g.name));
  if (bad) { G.err = bad.name ? `There is already a population called ${bad.name}: give the gate another name.` : 'Give the gate a name.'; return render(); }
  if (new Set(gates.map((g) => g.name)).size !== gates.length) { G.err = 'Give each gate its own name.'; return render(); }
  const ch = changesOf();
  btn.disabled = true;
  try {
    if (byHand()) {
      await G.ctx.api(`/api/manual/${encodeURIComponent(FB.run)}/gate-changes`, { method: 'POST', json: { changes: ch } });
      G.ctx.toast(`${gates.map((g) => g.name).join(', ')} added; the analysis ran again from the files.`);
      closeGateDraw();
      import('./bench.js').then((m) => m.reloadBench && m.reloadBench()).catch(() => {});
      return;
    }
    const r = await withEnvConfirm((allow) => G.ctx.api(`/api/runs/${encodeURIComponent(FB.run)}/regate`,
      { method: 'POST', json: { changes: ch, allow_env_change: allow, title: `${gates.map((g) => g.name).join(', ')} gate added` } }));
    G.ctx.toast('Making the new version with the new gate (no model)…');
    const ctx = G.ctx;
    closeGateDraw(true);
    await ctx.loadRuns?.();
    ctx.go?.(`#/run/${encodeURIComponent(r.id)}/analysis`);
  } catch (err) { btn.disabled = false; G.err = String(err.message || err); render(); }
}

// ------------------------------------------------------------------ controls
document.addEventListener('click', (e) => {
  if (!G || !e.target.closest || !e.target.closest('#gd-sheet')) return;
  const t = e.target.closest('[data-gd],[data-gd-tool],[data-gd-sample]');
  if (!t) return;
  e.stopPropagation();
  if (t.dataset.gdTool) { G.tool = t.dataset.gdTool; G.shape = null; G.live = null; G.preview = null; G.seq++; return render(); }
  if (t.dataset.gdSample) { G.focus = t.dataset.gdSample; return render(); }
  const a = t.dataset.gd;
  if (a === 'close') return closeGateDraw();
  if (a === 'clear') { G.shape = null; G.live = null; G.preview = null; G.seq++; return render(); }
  if (a === 'add') return add(t);
});
document.addEventListener('change', (e) => {
  if (!G || !e.target.closest || !e.target.closest('#gd-sheet')) return;
  const t = e.target;
  const k = t.dataset.gdSet;
  if (k === 'metric') { G.metric = t.checked; return; }
  if (k) { G[k] = t.value; if (k !== 'focus') { G.shape = null; G.live = null; G.preview = null; G.seq++; } return render(); }
});
document.addEventListener('input', (e) => {
  if (!G || !e.target.closest || !e.target.closest('#gd-sheet [data-gd-name]')) return;
  G.names[e.target.dataset.gdName] = e.target.value;
  const head = document.querySelectorAll('#gd-sheet .gd-eff th');
  gatesOf().forEach((g, i) => { if (head[i + 1]) head[i + 1].textContent = g.name; });
  clearTimeout(G.ntimer); G.ntimer = setTimeout(() => { if (G) { G.seq++; G.preview = null; paintNumbers(); schedule(); } }, 500);
});
document.addEventListener('keydown', (e) => {
  if (!G || !document.querySelector('#gd-sheet')) return;
  if (e.key === 'Escape') {
    if (e.target.closest && e.target.closest('input, select')) return;
    if (G.live) { G.live = null; G.drag = null; draw(); return; }
    closeGateDraw();
  }
});
window.addEventListener('resize', () => { if (G && document.querySelector('#gd-cv')) { clearTimeout(G.rt); G.rt = setTimeout(() => G && draw(), 120); } });
