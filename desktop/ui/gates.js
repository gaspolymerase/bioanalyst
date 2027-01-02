// Interactive gates: drag the cut on a 1-D plot, or a polygon's vertices on a 2-D scatter.
// Split out of app.js (the shell): it shares the shell's state and helpers through app.js's exports.
import { $, api, go, loadRuns, state, toast } from './app.js';
import { esc } from './lib/dom.js';

// ------------------------------------------------------------------ interactive gates (drag the cut on the plot)
const PLOT_W = 560, PLOT_H = 150, PAD_L = 10, PAD_R = 10, PAD_T = 14, PAD_B = 22;
const SAMPLE_COLORS = ['#0072B2', '#E69F00', '#009E73', '#CC79A7', '#56B4E9', '#D55E00', '#7A5BA6', '#6C757D'];
function gatePlots(g) {
  return (g.rules || []).map((ru, ri) => {
    const h = ru.hist;
    if (!h) return '';
    const xs = (v) => PAD_L + (v - h.lo) / (h.hi - h.lo) * (PLOT_W - PAD_L - PAD_R);
    const samples = Object.keys(h.samples);
    const curves = samples.map((s, i) => {
      const c = h.samples[s].counts;
      const mx = Math.max(1, ...c.slice(3));
      const pts = c.map((v, k) => `${(xs(h.lo + (k + 0.5) * (h.hi - h.lo) / h.bins)).toFixed(1)},${(PLOT_H - PAD_B - Math.min(1.1, v / mx) * (PLOT_H - PAD_B - PAD_T) / 1.1).toFixed(1)}`).join(' ');
      return `<polyline points="${pts}" fill="none" stroke="${SAMPLE_COLORS[i % SAMPLE_COLORS.length]}" stroke-width="1.2"/>`;
    }).join('');
    // lines first, then every handle on top (staggered by sample), so close cuts can each still be grabbed
    const attrs = (s) => `data-gate="${esc(g.name)}" data-channel="${esc(ru.channel)}" data-sample="${esc(s)}" data-rule="${ri}"`;
    const cutsOf = samples.map((s, i) => ({ s, i, th: ((g.samples[s] || {}).thresholds || {})[ru.channel] })).filter((c) => c.th != null);
    const lines = cutsOf.map(({ s, i, th }) => {
      const x = xs(th).toFixed(1), col = SAMPLE_COLORS[i % SAMPLE_COLORS.length];
      return `<g class="cut" ${attrs(s)}><line x1="${x}" x2="${x}" y1="${PAD_T - 6}" y2="${PLOT_H - PAD_B}" stroke="${col}" stroke-width="2" stroke-dasharray="4 3"/>
        <line class="hit" x1="${x}" x2="${x}" y1="${PAD_T + 40}" y2="${PLOT_H - PAD_B}" stroke="transparent" stroke-width="6"/></g>`;
    }).join('') + cutsOf.map(({ s, i, th }) => {
      const x = xs(th), col = SAMPLE_COLORS[i % SAMPLE_COLORS.length];
      return `<g class="cut handle" ${attrs(s)}><rect x="${(x - 6).toFixed(1)}" y="${PAD_T - 12 + (i % 4) * 13}" width="12" height="12" rx="3" fill="${col}" stroke="white" stroke-width="1"/></g>`;
    }).join('');
    const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => { const v = h.lo + f * (h.hi - h.lo); return `<text x="${xs(v)}" y="${PLOT_H - 6}" text-anchor="middle">${Number(v.toPrecision(3))}</text>`; }).join('');
    const legend = samples.map((s, i) => `<span><svg width="12" height="4" aria-hidden="true"><rect width="12" height="4" fill="${SAMPLE_COLORS[i % SAMPLE_COLORS.length]}"/></svg>${esc(s)}</span>`).join('');
    return `<div class="gate-plot-wrap"><div class="row"><b>${esc(ru.channel)} ${esc(ru.op)}</b>
        <label class="hint"><input type="checkbox" class="lock" data-gate="${esc(g.name)}" data-channel="${esc(ru.channel)}"> move all samples together</label>
        <span class="plot-legend">${legend}</span></div>
      <svg class="gate-plot" viewBox="0 0 ${PLOT_W} ${PLOT_H}" data-gate="${esc(g.name)}" data-rule="${ri}" role="img" aria-label="${esc(g.name)} ${esc(ru.channel)}: drag a cut line">
        <line x1="${PAD_L}" x2="${PLOT_W - PAD_R}" y1="${PLOT_H - PAD_B}" y2="${PLOT_H - PAD_B}" stroke="currentColor" stroke-opacity=".4"/>${curves}${ticks}${lines}</svg>
      <p class="hint">Drag a cut line (or type a value below); % of parent updates as you move it${g.rules.length > 1 ? ' (estimated from this rule alone: the gate has several rules)' : ''}.</p></div>`;
  }).join('');
}
function gateById(name) { return (state.gateData || []).find((g) => g.name === name); }
function pctFor(g, ri, sample, th) {
  const ru = g.rules[ri], h = ru.hist && ru.hist.samples[sample];
  if (!h) return null;
  const w = (ru.hist.hi - ru.hist.lo) / ru.hist.bins;
  let above = h.above;
  h.counts.forEach((c, k) => { const a = ru.hist.lo + k * w, b = a + w; above += th <= a ? c : th >= b ? 0 : c * (b - th) / w; });
  const frac = above / Math.max(1, h.n);
  return 100 * (ru.op.startsWith('>') ? frac : 1 - frac);
}
function setCut(root, gname, channel, sample, value) {
  const g = gateById(gname); if (!g) return;
  const ri = g.rules.findIndex((r) => r.channel === channel);
  const h = g.rules[ri].hist;
  const v = Math.min(h.hi, Math.max(h.lo, value));
  const inp = root.querySelector(`.thr[data-gate="${CSS.escape(gname)}"][data-channel="${CSS.escape(channel)}"][data-sample="${CSS.escape(sample)}"]`);
  if (inp) inp.value = Number(v.toPrecision(5));
  const x = PAD_L + (v - h.lo) / (h.hi - h.lo) * (PLOT_W - PAD_L - PAD_R);
  root.querySelectorAll(`.cut[data-gate="${CSS.escape(gname)}"][data-channel="${CSS.escape(channel)}"][data-sample="${CSS.escape(sample)}"]`).forEach((cut) => {
    cut.querySelectorAll('line').forEach((l) => { l.setAttribute('x1', x); l.setAttribute('x2', x); });
    const r = cut.querySelector('rect'); if (r) r.setAttribute('x', x - 6);
  });
  if (g.rules.length >= 1) {
    const p = pctFor(g, ri, sample, v);
    const cell = root.querySelector(`.pct[data-gate="${CSS.escape(gname)}"][data-sample="${CSS.escape(sample)}"]`);
    if (cell && p != null) cell.textContent = `${p.toFixed(1)}%${g.rules.length > 1 ? ' ≈' : ''}`;
  }
}
let dragging = null;

// ------------------------------------------------------------------ 2-D gates: drag the polygon's vertices on a scatter plot
// The payload (tools_review.gate_summary): scatter.samples[s] = {x, y, inside, n_shown, polygon} on the gating scale.
const SC_W = 440, SC_H = 340, SC_L = 62, SC_R = 26, SC_T = 10, SC_B = 30;
function initPolys(gates) {
  state.poly = {}; state.polyEdited = {}; state.polySample = {};
  for (const g of gates || []) {
    if (g.kind !== '2d' || !g.scatter) continue;
    state.poly[g.name] = {};
    for (const [s, v] of Object.entries(g.scatter.samples)) if (v.polygon) state.poly[g.name][s] = v.polygon.map((p) => [...p]);
    state.polyEdited[g.name] = new Set();
    state.polySample[g.name] = Object.keys(g.scatter.samples)[0];
  }
}
function scMap(sc) {
  const [x0, x1] = sc.x_range, [y0, y1] = sc.y_range;
  const fx = (v) => SC_L + (v - x0) / ((x1 - x0) || 1) * (SC_W - SC_L - SC_R);
  const fy = (v) => SC_H - SC_B - (v - y0) / ((y1 - y0) || 1) * (SC_H - SC_T - SC_B);
  const ix = (px) => x0 + (px - SC_L) / (SC_W - SC_L - SC_R) * (x1 - x0);
  const iy = (py) => y0 + (SC_H - SC_B - py) / (SC_H - SC_T - SC_B) * (y1 - y0);
  return { fx, fy, ix, iy };
}
function inPoly(x, y, poly) {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / ((yj - yi) || 1e-12) + xi) inside = !inside;
  }
  return inside;
}
function polyPct(g, s) {
  const d = g.scatter.samples[s], poly = (state.poly[g.name] || {})[s];
  if (!d || !poly || !d.x.length) return null;
  let n = 0; for (let k = 0; k < d.x.length; k++) if (inPoly(d.x[k], d.y[k], poly)) n++;
  return 100 * n / d.x.length;
}
function polyLayer(g) {
  const sc = g.scatter, s = state.polySample[g.name], poly = (state.poly[g.name] || {})[s] || [];
  const { fx, fy } = scMap(sc);
  const pts = poly.map(([x, y]) => `${fx(x).toFixed(1)},${fy(y).toFixed(1)}`).join(' ');
  return `<polygon points="${pts}" fill="#0072B2" fill-opacity=".08" stroke="#0072B2" stroke-width="1.6"/>`
    + poly.map(([x, y], i) => `<circle class="vtx" data-gate="${esc(g.name)}" data-i="${i}" cx="${fx(x).toFixed(1)}" cy="${fy(y).toFixed(1)}" r="6"
        fill="#0072B2" stroke="white" stroke-width="1.5"><title>vertex ${i + 1}: drag; double-click to remove</title></circle>`).join('');
}
function scatterSvg(g) {
  const sc = g.scatter, s = state.polySample[g.name], d = sc.samples[s];
  const { fx, fy } = scMap(sc);
  const dots = d ? d.x.map((x, k) => `<circle cx="${fx(x).toFixed(1)}" cy="${fy(d.y[k]).toFixed(1)}" r="1.1"/>`).join('') : '';
  const tick = (v) => Number(v.toPrecision(3));
  const xt = [0, 0.5, 1].map((f) => { const v = sc.x_range[0] + f * (sc.x_range[1] - sc.x_range[0]); return `<text x="${fx(v)}" y="${SC_H - 12}" text-anchor="middle">${tick(v)}</text>`; }).join('');
  const yt = [0, 0.5, 1].map((f) => { const v = sc.y_range[0] + f * (sc.y_range[1] - sc.y_range[0]); return `<text x="${SC_L - 4}" y="${fy(v) + 3}" text-anchor="end">${tick(v)}</text>`; }).join('');
  return `<svg class="scatter-plot" viewBox="0 0 ${SC_W} ${SC_H}" data-gate="${esc(g.name)}" role="img" aria-label="${esc(g.name)}: ${esc(sc.x_label)} vs ${esc(sc.y_label)}; drag the polygon's corners">
    <rect x="${SC_L}" y="${SC_T}" width="${SC_W - SC_L - SC_R}" height="${SC_H - SC_T - SC_B}" fill="none" stroke="currentColor" stroke-opacity=".25"/>
    <g class="dots">${dots}</g>${xt}${yt}
    <text x="${(SC_L + SC_W - SC_R) / 2}" y="${SC_H - 1}" text-anchor="middle" class="axis-label">${esc(sc.x_label)}</text>
    <text x="9" y="${(SC_T + SC_H - SC_B) / 2}" text-anchor="middle" class="axis-label" transform="rotate(-90 9 ${(SC_T + SC_H - SC_B) / 2})">${esc(sc.y_label)}</text>
    <g class="poly-layer">${polyLayer(g)}</g></svg>`;
}
function gate2dBlock(g, review) {
  if (!g.scatter) return `<div class="review-gate"><b>${esc(g.name)}</b> <span class="hint">2-D gate (no scatter data)</span></div>`;
  const samples = Object.keys(g.scatter.samples);
  const rows = samples.map((s) => `<tr><td>${esc(s)}</td><td class="pct" data-gate="${esc(g.name)}" data-sample="${esc(s)}">${(g.samples[s] || {}).pct_of_parent ?? 'n/a'}%</td>
    <td>${(g.samples[s] || {}).events ?? ''}</td><td class="hint edited" data-gate="${esc(g.name)}" data-sample="${esc(s)}"></td></tr>`).join('');
  return `<div class="review-gate gate2d" data-gate="${esc(g.name)}"><div class="row">
      ${review ? `<label>Population <input type="text" class="rename" data-gate="${esc(g.name)}" value="${esc(g.name)}"></label>` : `<b>${esc(g.name)}</b>`}
      <span class="hint">inside ${esc(g.parent === 'root' ? 'all events' : g.parent)}: ${esc(g.shape || 'polygon')} on ${esc(g.scatter.x_label)} vs ${esc(g.scatter.y_label)}</span></div>
    <div class="gate2d-body"><div>
      <div class="row"><label>Sample <select class="poly-sample" data-gate="${esc(g.name)}">${samples.map((s) => `<option>${esc(s)}</option>`).join('')}</select></label>
        <label class="hint"><input type="checkbox" class="poly-all" data-gate="${esc(g.name)}" checked> change all samples together</label></div>
      <div class="scatter-wrap" data-gate="${esc(g.name)}">${scatterSvg(g)}</div>
      <p class="hint">Drag a corner; double-click a corner to remove it, or the plot to add one. Showing up to ${g.scatter.max_points} events of the parent; % of parent while you drag is estimated from them.</p></div>
      <table class="review-table"><thead><tr><th>Sample</th><th>% of parent</th><th>Events</th><th></th></tr></thead><tbody>${rows}</tbody></table></div></div>`;
}
function redrawPoly(gname, full = false) {
  const g = gateById(gname); if (!g) return;
  document.querySelectorAll(`.scatter-wrap[data-gate="${CSS.escape(gname)}"]`).forEach((w) => {
    if (full) w.innerHTML = scatterSvg(g); else w.querySelector('.poly-layer').innerHTML = polyLayer(g);
  });
  for (const s of state.polyEdited[gname] || []) {
    const p = polyPct(g, s);
    document.querySelectorAll(`.pct[data-gate="${CSS.escape(gname)}"][data-sample="${CSS.escape(s)}"]`).forEach((c) => { if (p != null) c.textContent = `${p.toFixed(1)}% ≈`; });
    document.querySelectorAll(`.edited[data-gate="${CSS.escape(gname)}"][data-sample="${CSS.escape(s)}"]`).forEach((c) => { c.textContent = 'changed'; });
  }
}
function polyTargets(gname) {
  const all = document.querySelector(`.poly-all[data-gate="${CSS.escape(gname)}"]`);
  return all && all.checked ? Object.keys(state.poly[gname]) : [state.polySample[gname]];
}
function editPoly(gname, fn) {
  const cur = state.polySample[gname];
  const base = state.poly[gname][cur];
  for (const s of polyTargets(gname)) {
    // "all together": every sample gets the shown sample's edited shape
    state.poly[gname][s] = fn(base.map((p) => [...p]));
    state.polyEdited[gname].add(s);
  }
  redrawPoly(gname);
}
function polygonChanges() {
  const out = [];
  for (const [gname, edited] of Object.entries(state.polyEdited || {})) {
    if (!edited.size) continue;
    const r3 = (v) => Number(v.toPrecision(4));
    const shapes = Object.fromEntries([...edited].map((s) => [s, state.poly[gname][s].map(([x, y]) => [r3(x), r3(y)])]));
    const all = Object.keys(state.poly[gname]);
    const uniq = new Set(Object.values(shapes).map((p) => JSON.stringify(p)));
    out.push({ gate: gname, polygon: edited.size === all.length && uniq.size === 1 ? Object.values(shapes)[0] : shapes });
  }
  return out;
}
let vdrag = null;

function showRevise() {
  const el = $('#run-review');
  el.dataset.rid = 'revise';
  el.innerHTML = `<form class="question" id="revise-form"><div class="who">Revise this analysis</div>
    <p class="hint">Say what to change, for example “split cluster 3”, “redo the statistics without m2”, “gate T cells inside lymphocytes instead”. The agent redoes the analysis with the change and keeps everything else; this version is kept.</p>
    <textarea name="request" rows="3" class="grow" required placeholder="What should change?"></textarea>
    <div class="row"><button class="btn primary">Start the new version</button><button type="button" class="btn" data-act="close-editor">Cancel</button></div></form>`;
  $('#revise-form textarea').focus();
}

// the page's handlers and hooks of this part, installed by app.js where they always were (same order)
function installGates() {
  document.addEventListener('pointerdown', (e) => {
    const cut = e.target.closest('.gate-plot .cut');
    if (!cut) return;
    e.preventDefault();
    const svg = cut.closest('svg'), root = cut.closest('#run-review, #gate-editor');
    dragging = { svg, root, gate: cut.dataset.gate, channel: cut.dataset.channel, sample: cut.dataset.sample };
    svg.setPointerCapture?.(e.pointerId);
  });
  document.addEventListener('pointermove', (e) => {
    if (!dragging) return;
    const { svg, root, gate, channel, sample } = dragging;
    const g = gateById(gate); const h = g.rules.find((r) => r.channel === channel).hist;
    const box = svg.getBoundingClientRect();
    const x = (e.clientX - box.left) / box.width * PLOT_W;
    const v = h.lo + (x - PAD_L) / (PLOT_W - PAD_L - PAD_R) * (h.hi - h.lo);
    const lock = root.querySelector(`.lock[data-gate="${CSS.escape(gate)}"][data-channel="${CSS.escape(channel)}"]`);
    const targets = lock && lock.checked ? Object.keys(h.samples) : [sample];
    for (const s of targets) setCut(root, gate, channel, s, v);
  });
  document.addEventListener('pointerup', () => { dragging = null; });
  document.addEventListener('input', (e) => {
    const i = e.target;
    if (!i.matches || !i.matches('.thr') || i.value === '') return;
    const root = i.closest('#run-review, #gate-editor');
    setCut(root, i.dataset.gate, i.dataset.channel, i.dataset.sample, Number(i.value));
  });
  document.addEventListener('pointerdown', (e) => {
    const v = e.target.closest('.scatter-plot .vtx');
    if (!v) return;
    e.preventDefault();
    vdrag = { gate: v.dataset.gate, i: Number(v.dataset.i), svg: v.closest('svg') };
    vdrag.svg.setPointerCapture?.(e.pointerId);
  });
  document.addEventListener('pointermove', (e) => {
    if (!vdrag) return;
    const g = gateById(vdrag.gate), box = vdrag.svg.getBoundingClientRect();
    const { ix, iy } = scMap(g.scatter);
    const px = (e.clientX - box.left) / box.width * SC_W, py = (e.clientY - box.top) / box.height * SC_H;
    const x = ix(Math.min(SC_W - SC_R, Math.max(SC_L, px))), y = iy(Math.min(SC_H - SC_B, Math.max(SC_T, py)));
    const i = vdrag.i;
    editPoly(vdrag.gate, (p) => { p[i] = [x, y]; return p; });
  });
  document.addEventListener('pointerup', () => { vdrag = null; });
  document.addEventListener('dblclick', (e) => {
    const svg = e.target.closest('.scatter-plot');
    if (!svg) return;
    const gname = svg.dataset.gate, g = gateById(gname);
    const v = e.target.closest('.vtx');
    if (v) {
      const i = Number(v.dataset.i);
      if (state.poly[gname][state.polySample[gname]].length <= 3) return toast('A polygon needs at least 3 corners.', true);
      return editPoly(gname, (p) => { p.splice(i, 1); return p; });
    }
    const box = svg.getBoundingClientRect(), { ix, iy, fx, fy } = scMap(g.scatter);
    const px = (e.clientX - box.left) / box.width * SC_W, py = (e.clientY - box.top) / box.height * SC_H;
    const poly = state.poly[gname][state.polySample[gname]];
    let best = 0, bd = Infinity;            // insert after the corner whose edge passes closest to the click
    poly.forEach(([x, y], k) => {
      const [x2, y2] = poly[(k + 1) % poly.length];
      const ax = fx(x), ay = fy(y), bx = fx(x2), by = fy(y2);
      const t = Math.max(0, Math.min(1, ((px - ax) * (bx - ax) + (py - ay) * (by - ay)) / (((bx - ax) ** 2 + (by - ay) ** 2) || 1)));
      const dd = (ax + t * (bx - ax) - px) ** 2 + (ay + t * (by - ay) - py) ** 2;
      if (dd < bd) { bd = dd; best = k; }
    });
    editPoly(gname, (p) => { p.splice(best + 1, 0, [ix(px), iy(py)]); return p; });
  });
  document.addEventListener('change', (e) => {
    if (!e.target.matches || !e.target.matches('.poly-sample')) return;
    state.polySample[e.target.dataset.gate] = e.target.value;
    redrawPoly(e.target.dataset.gate, true);
  });
  document.addEventListener('click', async (e) => {
    const t = e.target.closest('[data-act="revise"],[data-act="close-editor"]');
    if (!t) return;
    e.stopPropagation();
    try {
      if (t.dataset.act === 'revise') return showRevise();
      if (t.dataset.act === 'close-editor') { $('#run-review').innerHTML = ''; $('#run-review').dataset.rid = ''; return; }
    } catch (err) { toast(String(err.message || err), true); }
  }, true);
  document.addEventListener('submit', async (e) => {
    if (e.target.id !== 'revise-form') return;
    e.preventDefault(); e.stopPropagation();
    try {
      const r = await api(`/api/runs/${encodeURIComponent(state.run.id)}/revise`, { method: 'POST', json: { request: e.target.request.value } });
      await loadRuns(); go(`#/run/${encodeURIComponent(r.id)}/steps`);
    } catch (err) { toast(String(err.message || err), true); }
  }, true);
}

export { gate2dBlock, gatePlots, initPolys, installGates, polygonChanges };
