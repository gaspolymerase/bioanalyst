// The flow working board: the Analysis stage of a finished flow analysis (FlowJo-like). Plain ES module.
//
// Left: samples and the gating hierarchy (% of parent for the selected sample). Top: the gating strategy, one small
// plot per gate from all events to the selected population. Centre: the selected population's parent plot, large,
// as dot, pseudocolor, contour, density, zebra or histogram, any channels and scale, another sample overlaid, or a
// population backgated onto it. Right: the population across samples. (Its hints, once an "Assistant" box, are the
// analysis bench's suggestions: flowHints below, shown in the bench's Adjust pane.)
//
// Rendering: every plot is drawn here on a canvas from a downsampled event array per sample (GET .../board/events,
// fetched once per sample and kept), so switching type, channels, scale, overlay or backgating and dragging a gate
// redraw at once. The numbers shown as results (% of parent, % of total, counts) are the stored ones from the
// server (GET .../board); paper panels are drawn server-side (flowboard.py) from the same events and gates.
import { icon } from './icons.js';
import { openAdjust } from './adjust.js';

export const PLOT_TYPES = [['dot', 'Dot'], ['pseudocolor', 'Pseudocolor'], ['contour', 'Contour'], ['density', 'Density'],
  ['zebra', 'Zebra'], ['histogram', 'Histogram']];
export const SCALES = [['gating', 'As gated'], ['linear', 'Linear'], ['asinh', 'Asinh'], ['logicle', 'Biexponential (logicle)']];
export const RAMP = ['#0072B2', '#56B4E9', '#009E73', '#F0E442', '#E69F00', '#D55E00'];
const OVERLAY = '#E69F00', HILITE = '#D55E00';
const VIEW_KEY = 'ba.flow.view';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const pct = (v) => (v == null || Number.isNaN(v) ? 'n/a' : `${Number(v).toFixed(1)}`);

// the board shows instead of the step list for a finished flow analysis, unless the scientist chose the steps
export function wantsBoard(d) {
  if (!d || d.status !== 'finished' || !(d.files || []).includes('recipe.json')) return false;
  if (!(d.steps || []).some((x) => x.tool === 'flow_gate' || x.tool === 'flow_gate_2d')) return false;
  try { return JSON.parse(localStorage.getItem(VIEW_KEY) || '"board"') !== 'steps'; } catch { return true; }
}
function setView(v) {
  try { localStorage.setItem(VIEW_KEY, JSON.stringify(v)); } catch { /* private mode */ }
  window.dispatchEvent(new HashChangeEvent('hashchange'));
}
document.addEventListener('click', (e) => {
  if (e.target.closest('[data-act="flow-board"]')) { e.stopPropagation(); setView('board'); }
}, true);

// ------------------------------------------------------------------ board state (one board on screen at a time)
const FB = {
  ctx: null, run: null, key: null, data: null, error: null,
  events: {},               // sample -> {n, cols: {pnn: Float32Array}, bits, masks: {pop: Uint8Array}}
  loading: {},
  sample: null, pop: null, type: 'pseudocolor', x: null, y: null, scale: 'gating', overlay: '', backgate: '',
  compare: '', note: '', busy: false, answer: null,
};
export const board = FB;

// ------------------------------------------------------------------ data helpers
export const popDesc = (name) => (FB.data.populations || []).find((p) => p.name === name);
export const chan = (pnn) => (FB.data.channels || []).find((c) => c.pnn === pnn);
export const stat = (pop, s) => ((FB.data.stats || {})[pop] || {})[s];
const sampleRec = (s) => (FB.data.samples || []).find((x) => x.name === s) || {};
export function sampleColor(s) { return sampleRec(s).color || '#8E8E93'; }
export function pathOf(pop) {
  const out = [];
  let p = pop;
  while (p && p !== 'root') { out.unshift(p); p = (popDesc(p) || {}).parent; }
  return out;
}
export function usable() { return FB.data.samples.filter((s) => !s.excluded).map((s) => s.name); }

export async function loadEvents(s) {
  if (FB.events[s]) return FB.events[s];
  if (FB.loading[s]) return FB.loading[s];
  const run = FB.run;
  FB.loading[s] = (async () => {
    const e = await FB.ctx.api(`/api/runs/${encodeURIComponent(run)}/board/events?sample=${encodeURIComponent(s)}`);
    const cols = {};
    for (const [k, v] of Object.entries(e.cols)) cols[k] = Float32Array.from(v, (x) => (x == null ? NaN : x));
    const rec = { n: e.n_shown, total: e.n_total, cols, bits: e.bits, pops: e.populations, masks: {}, disp: {} };
    if (FB.run === run) FB.events[s] = rec;
    delete FB.loading[s];
    return rec;
  })();
  return FB.loading[s];
}
export function mask(s, pop) {
  const ev = FB.events[s];
  if (!ev) return null;
  if (ev.masks[pop]) return ev.masks[pop];
  const i = ev.pops.indexOf(pop);
  const m = new Uint8Array(ev.n);
  if (i >= 0) { const d = 2 ** i; for (let k = 0; k < ev.n; k++) m[k] = Math.floor(ev.bits[k] / d) % 2; }
  ev.masks[pop] = m;
  return m;
}

// ------------------------------------------------------------------ scales (mirror flowboard.py)
export function scaleOf(pnn, name) {
  const c = chan(pnn) || {};
  const g = c.gating || { kind: 'linear' };
  if (!name || name === 'gating') return g;
  if (name === 'linear' || c.scatter) return { kind: 'linear' };
  if (name === 'asinh') return { kind: 'asinh', cofactor: g.kind === 'asinh' ? g.cofactor || 150 : 150 };
  if (name === 'logicle') return c.logicle ? { kind: 'logicle', ...c.logicle } : { kind: 'asinh', cofactor: g.cofactor || 150 };
  return g;
}
function interp(xs, ys, v) {
  const n = xs.length;
  if (v <= xs[0]) return ys[0] + (v - xs[0]) * (ys[1] - ys[0]) / ((xs[1] - xs[0]) || 1);
  if (v >= xs[n - 1]) return ys[n - 1] + (v - xs[n - 1]) * (ys[n - 1] - ys[n - 2]) / ((xs[n - 1] - xs[n - 2]) || 1);
  let lo = 0, hi = n - 1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (xs[m] <= v) lo = m; else hi = m; }
  return ys[lo] + (v - xs[lo]) * (ys[hi] - ys[lo]) / ((xs[hi] - xs[lo]) || 1);
}
export function fwd(sc, x) {
  switch (sc.kind) {
    case 'asinh': return Math.asinh(x / (sc.cofactor || 150));
    case 'log10': return Math.log10(Math.max(x, 1));
    case 'logicle': return interp(sc.x, sc.y, x);
    default: return x;
  }
}
export function inv(sc, y) {
  switch (sc.kind) {
    case 'asinh': return (sc.cofactor || 150) * Math.sinh(y);
    case 'log10': return 10 ** y;
    case 'logicle': return interp(sc.y, sc.x, y);
    default: return y;
  }
}
const sameScale = (a, b) => JSON.stringify(a) === JSON.stringify(b);
export function gateToDisp(pnn, v, sc) { const g = scaleOf(pnn, 'gating'); return sameScale(g, sc) ? v : fwd(sc, inv(g, v)); }
export function dispVals(s, pnn, sc) {
  const ev = FB.events[s];
  const key = `${pnn}|${JSON.stringify(sc).slice(0, 80)}`;
  if (ev.disp[key]) return ev.disp[key];
  const src = ev.cols[pnn], out = new Float32Array(src.length);
  for (let k = 0; k < src.length; k++) out[k] = fwd(sc, src[k]);
  ev.disp[key] = out;
  return out;
}
const SUP = { 0: '⁰', 1: '¹', 2: '²', 3: '³', 4: '⁴', 5: '⁵', 6: '⁶', 7: '⁷', 8: '⁸', 9: '⁹', '-': '⁻' };
export function ticks(sc, lo, hi) {
  if (['asinh', 'logicle', 'log10'].includes(sc.kind)) {
    const raws = [0, 1, 2, 3, 4, 5, 6, 7].map((e) => (e ? 10 ** e : 0)).concat([1, 2, 3, 4, 5, 6].map((e) => -(10 ** e)));
    const out = [];
    for (const r of raws) {
      if (sc.kind === 'log10' && r <= 0) continue;
      const v = fwd(sc, r);
      if (v < lo || v > hi || out.some(([u]) => Math.abs(u - v) <= 0.09 * (hi - lo))) continue;
      const e = r ? Math.round(Math.log10(Math.abs(r))) : 0;
      out.push([v, r === 0 ? '0' : `${r < 0 ? '−' : ''}10${String(e).split('').map((c) => SUP[c]).join('')}`]);
    }
    return out.sort((a, b) => a[0] - b[0]);
  }
  let step = 10 ** Math.floor(Math.log10(Math.max(hi - lo, 1e-12) / 4));
  for (const m of [1, 2, 2.5, 5, 10]) { if ((hi - lo) / (step * m) <= 5) { step *= m; break; } }
  const big = Math.max(Math.abs(lo), Math.abs(hi)) >= 10000, out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) {
    const r = Math.abs(v) < step * 1e-9 ? 0 : v;
    out.push([r, big && r ? `${Number((r / 1000).toPrecision(4))}k` : `${Number(r.toPrecision(6))}`]);
  }
  return out;
}
export function axisName(pnn, sc) {
  const c = chan(pnn) || {};
  return `${c.label || pnn} (${{ asinh: 'asinh', log10: 'log', logicle: 'logicle', linear: 'linear' }[sc.kind] || sc.kind})`;
}
export function range(vals, extra = []) {
  const v = Array.from(vals).filter(Number.isFinite).sort((a, b) => a - b);
  if (!v.length) return [0, 1];
  let lo = v[Math.floor(0.002 * (v.length - 1))], hi = v[Math.ceil(0.998 * (v.length - 1))];
  for (const e of extra) if (Number.isFinite(e)) { lo = Math.min(lo, e); hi = Math.max(hi, e); }
  if (hi <= lo) hi = lo + 1;
  const pad = 0.04 * (hi - lo);
  return [lo - pad, hi + pad];
}

// a population's gate on these axes (display scale), as flowboard.region draws it; override: {thresholds, polygons}
export function regionOf(pop, s, x, y, sx, sy, override) {
  let d = popDesc(pop), invr = false;
  if (!d) return null;
  if (d.kind === 'combine' && d.like) { d = popDesc(d.like); invr = true; }
  const o = (override && override[d.name]) || {};
  if (d.kind === '2d') {
    const poly = (o.polygons || d.polygons || {})[s];
    if (!poly) return null;
    let pts;
    if (d.x === x && d.y === y) pts = poly.map(([a, b]) => [a, b]);
    else if (d.x === y && d.y === x) pts = poly.map(([a, b]) => [b, a]);
    else return null;
    const plain = sameScale(scaleOf(x, 'gating'), sx) && sameScale(scaleOf(y, 'gating'), sy);
    if (!plain) {                              // straight on the gating scale: curved on another one
      const dense = [];
      pts.forEach((p, i) => { const q = pts[(i + 1) % pts.length]; for (let t = 0; t < 1; t += 1 / 16) dense.push([p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])]); });
      pts = dense;
    }
    return { kind: 'poly', pts: pts.map(([a, b]) => [gateToDisp(x, a, sx), gateToDisp(y, b, sy)]), inverse: invr, pop };
  }
  if (d.kind === 'threshold') {
    const th = (o.thresholds || d.thresholds || {})[s] || {};
    const r = { kind: 'rect', x0: null, x1: null, y0: null, y1: null, lines: [], inverse: invr, pop };
    let hit = false;
    for (const ru of d.rules) {
      const v = th[ru.channel];
      if (v == null) continue;
      for (const [axis, ch, sc] of [['x', x, sx], ['y', y, sy]]) {
        if (ru.channel !== ch) continue;
        const dv = gateToDisp(ch, v, sc);
        if (ru.op === '>') r[`${axis}0`] = dv; else r[`${axis}1`] = dv;
        r.lines.push({ axis, at: dv, channel: ch });
        hit = true;
        break;
      }
    }
    return hit ? r : null;
  }
  return null;
}

// ------------------------------------------------------------------ canvas drawing
export function tokens(el) {
  const cs = getComputedStyle(el || document.querySelector('.bench') || document.documentElement);
  const g = (n, d) => (cs.getPropertyValue(n) || '').trim() || d;
  const ds2 = !!g('--strand', '');              // design system 2 tokens (bench.css shim, or app.css after the shell build)
  return ds2 ? { ink: g('--ink', '#1D1D1F'), soft: g('--ink-2', '#66666B'), muted: g('--ink-2', '#66666B'),
    hair: g('--rule', '#E5E5EA'), line: g('--rule', '#E5E5EA'), surface: g('--surface', '#FFFFFF'),
    onInk: g('--surface', '#FFFFFF'), font: g('--font-ui', 'system-ui'), strand: g('--strand', '#1FA890') }
    : { ink: g('--color-ink', '#1D1D1F'), soft: g('--color-ink-soft', '#48484A'), muted: g('--color-muted', '#66666B'),
      hair: g('--color-hairline', '#D2D2D7'), line: g('--color-sand-200', '#E5E5EA'), surface: g('--color-surface', '#FFFFFF'),
      onInk: g('--color-on-ink', '#FFFFFF'), font: g('--font-ui', 'system-ui'), strand: '#0072B2' };
}
export function setupCanvas(cv, w, h) {
  const r = window.devicePixelRatio || 1;
  cv.width = Math.round(w * r); cv.height = Math.round(h * r);
  cv.style.width = `${w}px`; cv.style.height = `${h}px`;
  const g = cv.getContext('2d');
  g.setTransform(r, 0, 0, r, 0, 0);
  g.clearRect(0, 0, w, h);
  return g;
}
function hexRgb(h) { const n = parseInt(h.slice(1), 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; }
const RAMP_RGB = RAMP.map(hexRgb);
export function rampColor(t) {
  const u = Math.max(0, Math.min(1, t)) * (RAMP_RGB.length - 1), i = Math.min(Math.floor(u), RAMP_RGB.length - 2), f = u - i;
  const a = RAMP_RGB[i], b = RAMP_RGB[i + 1];
  return `rgb(${Math.round(a[0] + f * (b[0] - a[0]))},${Math.round(a[1] + f * (b[1] - a[1]))},${Math.round(a[2] + f * (b[2] - a[2]))})`;
}
// smoothed 2-D histogram (bins × bins) of display values in the plot range
export function densityGrid(X, Y, idx, xr, yr, bins = 64, sigma = 1.8) {
  const D = new Float32Array(bins * bins);
  const fx = bins / (xr[1] - xr[0]), fy = bins / (yr[1] - yr[0]);
  for (const k of idx) {
    const i = Math.floor((X[k] - xr[0]) * fx), j = Math.floor((Y[k] - yr[0]) * fy);
    if (i >= 0 && i < bins && j >= 0 && j < bins) D[i * bins + j] += 1;
  }
  const rad = Math.ceil(sigma * 3), ker = [];
  let ks = 0;
  for (let t = -rad; t <= rad; t++) { const w = Math.exp(-t * t / (2 * sigma * sigma)); ker.push(w); ks += w; }
  for (let t = 0; t < ker.length; t++) ker[t] /= ks;
  const T = new Float32Array(bins * bins), O = new Float32Array(bins * bins);
  for (let i = 0; i < bins; i++) for (let j = 0; j < bins; j++) {
    let s = 0; for (let t = -rad; t <= rad; t++) { const ii = i + t; if (ii >= 0 && ii < bins) s += D[ii * bins + j] * ker[t + rad]; } T[i * bins + j] = s;
  }
  for (let i = 0; i < bins; i++) for (let j = 0; j < bins; j++) {
    let s = 0; for (let t = -rad; t <= rad; t++) { const jj = j + t; if (jj >= 0 && jj < bins) s += T[i * bins + jj] * ker[t + rad]; } O[i * bins + j] = s;
  }
  return { D: O, bins };
}
// equal-probability levels: the density above which 95%, 90%, ... 10% of the events lie (outermost first)
export function probLevels(D, fracs = [0.95, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2, 0.1]) {
  const flat = Array.from(D).sort((a, b) => b - a);
  const tot = flat.reduce((a, b) => a + b, 0) || 1;
  const out = new Set();
  let cum = 0, i = 0;
  for (const f of fracs.slice().sort((a, b) => a - b)) {
    while (i < flat.length && cum / tot < f) { cum += flat[i]; i++; }
    const v = flat[Math.max(0, Math.min(i - 1, flat.length - 1))];
    if (v > 0) out.add(v);
  }
  return [...out].sort((a, b) => a - b);
}
// marching squares: line segments of one level of the grid, in grid coordinates (cell centres at i + 0.5)
function contourSegs(D, n, lev) {
  const segs = [], v = (i, j) => D[i * n + j];
  const lerp = (a, b) => (lev - a) / ((b - a) || 1e-12);
  for (let i = 0; i < n - 1; i++) for (let j = 0; j < n - 1; j++) {
    const a = v(i, j), b = v(i + 1, j), c = v(i + 1, j + 1), d = v(i, j + 1);
    const code = (a > lev ? 1 : 0) | (b > lev ? 2 : 0) | (c > lev ? 4 : 0) | (d > lev ? 8 : 0);
    if (code === 0 || code === 15) continue;
    const e = { // edge crossing points: bottom (a-b), right (b-c), top (d-c), left (a-d)
      b: [i + lerp(a, b), j], r: [i + 1, j + lerp(b, c)], t: [i + lerp(d, c), j + 1], l: [i, j + lerp(a, d)] };
    const pairs = { 1: ['l', 'b'], 2: ['b', 'r'], 3: ['l', 'r'], 4: ['r', 't'], 5: ['l', 't', 'b', 'r'], 6: ['b', 't'], 7: ['l', 't'],
      8: ['t', 'l'], 9: ['t', 'b'], 10: ['t', 'r', 'l', 'b'], 11: ['t', 'r'], 12: ['r', 'l'], 13: ['r', 'b'], 14: ['b', 'l'] }[code];
    for (let k = 0; k < pairs.length; k += 2) segs.push([e[pairs[k]], e[pairs[k + 1]]]);
  }
  return segs;
}

// One plot. o: {sample, pop (its parent is plotted, its siblings' gates drawn, it emphasised), x, y, type, scale,
// overlay, highlight, small, override, hideLabels}. Returns {map, gates (pixel shapes for clicks), xr, yr}.
export function drawPlot(cv, w, h, o) {
  const T = tokens();
  const g = setupCanvas(cv, w, h);
  const small = !!o.small;
  const M = small ? { l: 6, r: 6, t: 6, b: 6 } : { l: 58, r: 14, t: 12, b: 42 };
  const pw = w - M.l - M.r, ph = h - M.t - M.b;
  const d = popDesc(o.pop);
  // o.of: the population whose events are drawn (default: the parent of o.pop, the events its gate cuts)
  const parent = o.of || (d ? d.parent : 'root');
  const s = o.sample, ev = FB.events[s];
  const sx = scaleOf(o.x, o.scale), sy = scaleOf(o.y, o.scale);
  g.font = `${small ? 10 : 11.5}px ${T.font}`;
  if (!ev) { g.fillStyle = T.muted; g.fillText('Loading events…', M.l + 8, M.t + 20); return null; }
  const X = dispVals(s, o.x, sx), Y = o.type === 'histogram' ? null : dispVals(s, o.y, sy);
  const pm = mask(s, parent);
  const idx = []; for (let k = 0; k < ev.n; k++) if (pm[k]) idx.push(k);
  const sibs = (popDesc(parent) || {}).children || [];
  const regs = sibs.map((c) => regionOf(c, s, o.x, o.y, sx, sy, o.override)).filter(Boolean);
  const ex = [], ey = [];
  for (const r of regs) {
    if (r.kind === 'rect') { ex.push(r.x0, r.x1); ey.push(r.y0, r.y1); } else for (const [a, b] of r.pts) { ex.push(a); ey.push(b); }
  }
  const xs = idx.map((k) => X[k]);
  const ovS = o.overlay && FB.events[o.overlay] && o.overlay !== s ? o.overlay : null;
  if (ovS) { const om = mask(ovS, parent), OX = dispVals(ovS, o.x, sx); for (let k = 0; k < om.length; k++) if (om[k]) xs.push(OX[k]); }
  const xr = o.xr || range(xs, ex);
  const yr = o.type === 'histogram' ? [0, 112] : (o.yr || range(idx.map((k) => Y[k]), ey));
  const px = (v) => M.l + (v - xr[0]) / (xr[1] - xr[0]) * pw;
  const py = (v) => M.t + ph - (v - yr[0]) / (yr[1] - yr[0]) * ph;
  const map = { px, py, ix: (p) => xr[0] + (p - M.l) / pw * (xr[1] - xr[0]), iy: (p) => yr[0] + (M.t + ph - p) / ph * (yr[1] - yr[0]), M, pw, ph };
  // frame
  g.fillStyle = T.surface; g.fillRect(M.l, M.t, pw, ph);
  g.save(); g.beginPath(); g.rect(M.l, M.t, pw, ph); g.clip();
  const r1 = small ? 1.3 : 1.7;
  if (o.type === 'histogram') drawHist(g, o, parent, sx, xr, px, py, T);
  else {
    const kind = o.highlight ? 'light' : o.type;
    if (kind === 'dot' || kind === 'light') {
      g.fillStyle = kind === 'dot' ? T.soft : T.hair; g.globalAlpha = kind === 'dot' ? 0.7 : 0.9;
      for (const k of idx) g.fillRect(px(X[k]) - r1 / 2, py(Y[k]) - r1 / 2, r1, r1);
      g.globalAlpha = 1;
    } else {
      const { D, bins } = densityGrid(X, Y, idx, xr, yr, 64, idx.length > 20000 ? 1.4 : 1.8);
      let mx = 0; for (const v of D) mx = Math.max(mx, v);
      const cell = (k) => { const i = Math.floor((X[k] - xr[0]) / (xr[1] - xr[0]) * bins), j = Math.floor((Y[k] - yr[0]) / (yr[1] - yr[0]) * bins); return i >= 0 && i < bins && j >= 0 && j < bins ? D[i * bins + j] : 0; };
      const cw = pw / bins, chh = ph / bins;
      if (kind === 'pseudocolor') {
        const buckets = Array.from({ length: 24 }, () => []);
        for (const k of idx) buckets[Math.min(23, Math.floor(cell(k) / (mx || 1) * 24))].push(k);
        buckets.forEach((b, i) => { g.fillStyle = rampColor((i + 0.5) / 24); for (const k of b) g.fillRect(px(X[k]) - r1 / 2, py(Y[k]) - r1 / 2, r1, r1); });
      } else if (kind === 'density') {
        for (let i = 0; i < bins; i++) for (let j = 0; j < bins; j++) {
          const v = D[i * bins + j]; if (v <= mx * 0.002) continue;
          g.fillStyle = rampColor(Math.log1p(v / mx * 1000) / Math.log1p(1000));
          g.fillRect(M.l + i * cw - 0.3, M.t + ph - (j + 1) * chh - 0.3, cw + 0.6, chh + 0.6);
        }
      } else {
        const lev = probLevels(D);
        if (kind === 'zebra') {
          for (let i = 0; i < bins; i++) for (let j = 0; j < bins; j++) {
            const v = D[i * bins + j]; let band = -1; for (let q = 0; q < lev.length; q++) if (v > lev[q]) band = q;
            if (band < 0) continue;
            g.fillStyle = band % 2 ? T.line : T.hair; g.globalAlpha = band % 2 ? 0.9 : 1;
            g.fillRect(M.l + i * cw - 0.3, M.t + ph - (j + 1) * chh - 0.3, cw + 0.6, chh + 0.6);
          }
          g.globalAlpha = 1;
        }
        g.strokeStyle = T.ink; g.lineWidth = small ? 0.6 : 0.8; g.beginPath();
        const gx = (u) => M.l + (u + 0.5) * cw, gy = (v) => M.t + ph - (v + 0.5) * chh;
        for (const L of lev) for (const [a, b] of contourSegs(D, bins, L)) { g.moveTo(gx(a[0]), gy(a[1])); g.lineTo(gx(b[0]), gy(b[1])); }
        g.stroke();
        g.fillStyle = T.soft;                   // outliers: outside the outermost (95%) contour
        for (const k of idx) if (cell(k) < (lev[0] || 0)) g.fillRect(px(X[k]) - r1 / 2, py(Y[k]) - r1 / 2, r1, r1);
      }
    }
    if (ovS) {
      const om = mask(ovS, parent), OX = dispVals(ovS, o.x, sx), OY = dispVals(ovS, o.y, sy);
      g.fillStyle = OVERLAY; g.globalAlpha = 0.45;
      for (let k = 0; k < om.length; k++) if (om[k]) g.fillRect(px(OX[k]) - r1 / 2, py(OY[k]) - r1 / 2, r1, r1);
      g.globalAlpha = 1;
    }
    if (o.highlight) {         // a population's stored events, or a function of the event index (an edited gate)
      const hm = typeof o.highlight === 'function' ? null : mask(s, o.highlight);
      const on = hm ? (k) => hm[k] : (typeof o.highlight === 'function' ? o.highlight : null);
      g.fillStyle = o.hiColor || HILITE; g.globalAlpha = 0.8;
      if (on) for (const k of idx) if (on(k)) g.fillRect(px(X[k]) - r1 / 2, py(Y[k]) - r1 / 2, r1 + 0.2, r1 + 0.2);
      g.globalAlpha = 1;
    }
  }
  // gates: the parent's children on these axes, the selected one emphasised, each with its stored % of parent
  const gates = [];
  for (const r of regs) {
    const on = r.pop === o.pop, st = stat(r.pop, s) || {};
    const lw = small ? (on ? 1.4 : 0.8) : (on ? 1.8 : 1);
    g.strokeStyle = T.ink; g.lineWidth = lw; g.setLineDash(on ? [] : [4, 3]);
    let lab, labAlign = 'center', shape;
    if (r.kind === 'poly') {
      g.beginPath(); r.pts.forEach(([a, b], i) => (i ? g.lineTo(px(a), py(b)) : g.moveTo(px(a), py(b)))); g.closePath(); g.stroke();
      const P = r.pts.map(([a, b]) => [px(a), py(b)]);
      shape = { kind: 'poly', pts: P };
      lab = [P.reduce((t, p) => t + p[0], 0) / P.length, Math.min(...P.map((p) => p[1])) + 4];
    } else {
      const histo = o.type === 'histogram';
      const x0 = r.x0 != null ? px(r.x0) : M.l, x1 = r.x1 != null ? px(r.x1) : M.l + pw;
      const y0 = histo || r.y1 == null ? M.t : py(r.y1), y1 = histo || r.y0 == null ? M.t + ph : py(r.y0);
      let L0 = x0, L1 = x1, openL = r.x0 == null, openR = r.x1 == null;
      if (r.inverse) {
        for (const ln of r.lines) { g.beginPath(); if (ln.axis === 'x') { g.moveTo(px(ln.at), M.t); g.lineTo(px(ln.at), M.t + ph); } else if (!histo) { g.moveTo(M.l, py(ln.at)); g.lineTo(M.l + pw, py(ln.at)); } g.stroke(); }
        if (r.x0 != null) { L0 = M.l; L1 = px(r.x0); openL = true; openR = false; } else if (r.x1 != null) { L0 = px(r.x1); L1 = M.l + pw; openL = false; openR = true; }
      } else if (histo) {
        for (const ln of r.lines) if (ln.axis === 'x') { g.beginPath(); g.moveTo(px(ln.at), M.t); g.lineTo(px(ln.at), M.t + ph); g.stroke(); }
        if (on) { g.fillStyle = RAMP[0]; g.globalAlpha = 0.07; g.fillRect(L0, M.t, L1 - L0, ph); g.globalAlpha = 1; }
      } else {
        g.strokeRect(x0, y0, x1 - x0, y1 - y0);
      }
      shape = { kind: 'rect', x0: Math.min(L0, L1), x1: Math.max(L0, L1), y0: Math.min(y0, y1), y1: Math.max(y0, y1) };
      if (openR && !openL) { lab = [M.l + pw - 4, y0 + 4]; labAlign = 'right'; } else if (openL && !openR) { lab = [M.l + 4, y0 + 4]; labAlign = 'left'; } else lab = [(L0 + L1) / 2, y0 + 4];
    }
    g.setLineDash([]);
    gates.push({ pop: r.pop, ...shape });
    if (!o.hideLabels && (!small || on)) pill(g, lab[0], lab[1], small ? `${r.pop} ${pct(st.pct_parent)}` : `${r.pop} ${pct(st.pct_parent)}%`, on, labAlign, T, small);
  }
  g.restore();
  if (!small) {
    g.strokeStyle = T.hair; g.lineWidth = 1; g.strokeRect(M.l + 0.5, M.t + 0.5, pw - 1, ph - 1);
    g.fillStyle = T.muted; g.font = `11px ${T.font}`; g.textAlign = 'center'; g.textBaseline = 'top';
    for (const [v, t] of ticks(sx, xr[0], xr[1])) { const x = px(v); if (x < M.l - 1 || x > M.l + pw + 1) continue; g.fillRect(x, M.t + ph, 1, 4); g.fillText(t, x, M.t + ph + 6); }
    g.textAlign = 'right'; g.textBaseline = 'middle';
    if (o.type === 'histogram') { for (const v of [0, 50, 100]) { g.fillRect(M.l - 4, py(v), 4, 1); g.fillText(String(v), M.l - 7, py(v)); } }
    else for (const [v, t] of ticks(sy, yr[0], yr[1])) { const y = py(v); if (y < M.t - 1 || y > M.t + ph + 1) continue; g.fillRect(M.l - 4, y, 4, 1); g.fillText(t, M.l - 7, y); }
    g.fillStyle = T.ink; g.font = `12px ${T.font}`; g.textAlign = 'center'; g.textBaseline = 'alphabetic';
    g.fillText(axisName(o.x, sx), M.l + pw / 2, h - 6);
    g.save(); g.translate(13, M.t + ph / 2); g.rotate(-Math.PI / 2);
    g.fillText(o.type === 'histogram' ? '% of max' : axisName(o.y, sy), 0, 0); g.restore();
  } else { g.strokeStyle = T.hair; g.lineWidth = 1; g.strokeRect(M.l + 0.5, M.t + 0.5, pw - 1, ph - 1); }
  return { map, gates, xr, yr, sx, sy, idx };
}
function pill(g, x, y, text, on, align, T, small) {
  g.font = `${on ? 600 : 500} ${small ? 9.5 : 12}px ${T.font}`;
  const w = g.measureText(text).width + (small ? 8 : 12), hh = small ? 15 : 20;
  const x0 = align === 'right' ? x - w : align === 'left' ? x : x - w / 2;
  g.fillStyle = on ? T.ink : T.surface; g.strokeStyle = T.ink; g.lineWidth = 1;
  g.beginPath(); g.roundRect ? g.roundRect(x0, y, w, hh, 5) : g.rect(x0, y, w, hh); g.fill(); g.stroke();
  g.fillStyle = on ? T.onInk : T.ink; g.textAlign = 'center'; g.textBaseline = 'middle';
  g.fillText(text, x0 + w / 2, y + hh / 2 + 0.5);
}
function drawHist(g, o, parent, sx, xr, px, py, T) {
  const bins = 128, sets = [];
  if (o.overlay === 'all') for (const s of usable()) sets.push([s, [s], sampleColor(s)]);
  else if (o.overlay === 'groups' && (FB.data.groups || []).length) {
    for (const gr of FB.data.groups) sets.push([gr.name, usable().filter((s) => sampleRec(s).group === gr.name), gr.color]);
  } else {
    sets.push([o.sample, [o.sample], T.ink]);
    if (o.overlay && o.overlay !== o.sample) sets.push([o.overlay, [o.overlay], OVERLAY]);
  }
  const legend = [];
  for (const [name, members, col] of sets) {
    const h = new Float64Array(bins);
    for (const m of members) {
      if (!FB.events[m]) continue;
      const mm = mask(m, parent), V = dispVals(m, o.x, sx);
      for (let k = 0; k < mm.length; k++) if (mm[k]) { const i = Math.floor((V[k] - xr[0]) / (xr[1] - xr[0]) * bins); if (i >= 0 && i < bins) h[i] += 1; }
    }
    const sm = new Float64Array(bins);
    for (let i = 0; i < bins; i++) { let s = 0, ws = 0; for (let t = -3; t <= 3; t++) { const j = i + t; if (j < 0 || j >= bins) continue; const w = Math.exp(-t * t / 2.9); s += h[j] * w; ws += w; } sm[i] = s / ws; }
    const mx = Math.max(...sm) || 1;
    g.strokeStyle = col || T.ink; g.lineWidth = 1.6; g.beginPath();
    for (let i = 0; i < bins; i++) { const x = px(xr[0] + (i + 0.5) / bins * (xr[1] - xr[0])), y = py(100 * sm[i] / mx); if (i) g.lineTo(x, y); else g.moveTo(x, y); }
    g.stroke();
    legend.push([name, col || T.ink]);
  }
  if (legend.length > 1) {
    g.font = `11px ${T.font}`; g.textAlign = 'left'; g.textBaseline = 'middle';
    legend.forEach(([n, c], i) => { g.fillStyle = c; g.fillRect(px(xr[0]) + 8, py(100) + 28 + i * 15, 12, 3); g.fillStyle = T.ink; g.fillText(n, px(xr[0]) + 24, py(100) + 29.5 + i * 15); });
  }
}

// ------------------------------------------------------------------ mounting and layout
export async function mountFlowBoard(body, ctx) {
  const d = ctx.run;
  const acol = body.closest('.acol');
  if (acol) acol.classList.add('wide', 'fb-wide');
  const same = FB.run === d.id && body.querySelector('#flowboard');
  FB.ctx = ctx;
  if (same) return;
  const carry = FB.key && FB.key === ctx.akey && FB.data ? viewOf() : recall(ctx.akey);
  Object.assign(FB, { run: d.id, key: ctx.akey, data: null, error: null, events: {}, loading: {}, answer: null, note: '',
    sample: null, pop: null, type: 'pseudocolor', x: null, y: null, scale: 'gating', overlay: '', backgate: '', compare: '',
    restored: null });
  body.dataset.run = d.id; body.dataset.rid = '';
  body.innerHTML = `<section class="fb" id="flowboard" aria-label="Flow working board"><p class="empty">Rebuilding the gates on the files…</p></section>`;
  try { FB.data = await ctx.api(`/api/runs/${encodeURIComponent(d.id)}/board`); } catch (e) {
    FB.error = e.message;
    const el = body.querySelector('#flowboard');
    if (el) el.innerHTML = `<div class="error-box">The working board could not be built: ${esc(e.message)}</div>
      <div class="stage-actions"><button type="button" class="btn" data-fb="steps">Show the steps instead</button></div>`;
    return;
  }
  if (FB.run !== d.id) return;
  const samples = usable();
  const gated = FB.data.populations.filter((p) => p.name !== 'root');
  const lastGate = [...gated].reverse().find((p) => p.kind === 'threshold' || p.kind === '2d') || gated[gated.length - 1];
  FB.sample = samples[0] || FB.data.samples[0].name;
  // the population the analysis reports (the first metric's numerator), else the last gate drawn
  const reported = ((FB.data.metrics || [])[0] || {}).numerator;
  FB.pop = popDesc(reported) ? reported : (lastGate || {}).name;
  if (carry) restoreView(carry);
  drawBoard();
  await ensureEvents();
  redraw();
}
// ------------------------------------------------------------------ the view remembered per analysis
// The plot type, X/Y channels, scale, overlay, population and sample are kept in this browser per analysis key, so
// the board opens as it was left, also in a new version of the analysis; what that version no longer has (a channel,
// a population, a sample) falls back to the default and the board says so. Private windows keep nothing.
const MEM_PREFIX = 'ba.flow.board.';
function viewOf() {
  return { type: FB.type, x: FB.x, y: FB.y, scale: FB.scale, overlay: FB.overlay, pop: FB.pop, sample: FB.sample };
}
function recall(key) {
  if (!key) return null;
  try { const v = JSON.parse(localStorage.getItem(MEM_PREFIX + key) || 'null'); return v && typeof v === 'object' ? v : null; } catch { return null; }
}
function remember() {
  if (!FB.key || !FB.data) return;
  try { localStorage.setItem(MEM_PREFIX + FB.key, JSON.stringify(viewOf())); } catch { /* private window: not kept */ }
}
function forget() {
  try { localStorage.removeItem(MEM_PREFIX + FB.key); } catch { /* nothing kept */ }
}
function restoreView(v) {
  const gone = [];
  const has = (s) => FB.data.samples.some((x) => x.name === s);
  if (v.sample && has(v.sample)) FB.sample = v.sample; else if (v.sample) gone.push(`sample ${v.sample}`);
  if (v.pop && popDesc(v.pop)) FB.pop = v.pop; else if (v.pop) gone.push(`population ${v.pop}`);
  if (PLOT_TYPES.some(([k]) => k === v.type)) FB.type = v.type;
  if (SCALES.some(([k]) => k === v.scale)) FB.scale = v.scale;
  for (const k of ['x', 'y']) {
    if (v[k] && chan(v[k])) FB[k] = v[k]; else if (v[k]) gone.push(`channel ${v[k]}`);
  }
  const ov = v.overlay || '';
  if (ov === 'all' || (ov === 'groups' && (FB.data.groups || []).length)) FB.overlay = FB.type === 'histogram' ? ov : '';
  else if (ov && has(ov) && ov !== FB.sample) FB.overlay = ov;
  else if (ov) gone.push(`overlay ${ov}`);
  FB.restored = { gone };
}
function resetView() {
  forget();
  const samples = usable();
  const reported = ((FB.data.metrics || [])[0] || {}).numerator;
  const gated = FB.data.populations.filter((p) => p.name !== 'root');
  const lastGate = [...gated].reverse().find((p) => p.kind === 'threshold' || p.kind === '2d') || gated[gated.length - 1];
  Object.assign(FB, { sample: samples[0] || FB.data.samples[0].name, pop: popDesc(reported) ? reported : (lastGate || {}).name,
    type: 'pseudocolor', x: null, y: null, scale: 'gating', overlay: '', backgate: '', compare: '', restored: null });
}
function axesFor(pop) {
  const d = popDesc(pop) || {};
  return { x: FB.x || d.x || FB.data.channels[0].pnn, y: FB.y || d.y || (FB.data.channels[1] || FB.data.channels[0]).pnn };
}
export async function ensureEvents() {
  const need = new Set([FB.sample]);
  if (FB.overlay && !['all', 'groups'].includes(FB.overlay)) need.add(FB.overlay);
  if (FB.overlay === 'all' || FB.overlay === 'groups') usable().forEach((s) => need.add(s));
  if (FB.compare) need.add(FB.compare);
  try { await Promise.all([...need].map(loadEvents)); } catch (e) { FB.ctx.toast(`Could not read the events: ${e.message}`, true); }
}
function drawBoard() {
  const el = document.querySelector('#flowboard');
  if (!el) return;
  const D = FB.data;
  const nGates = D.populations.filter((p) => p.kind === 'threshold' || p.kind === '2d').length;
  el.innerHTML = `<div class="fb-head">
      <div class="fb-head-l"><span class="fb-kicker">Working board</span><span class="fb-sub">${D.samples.length} samples · ${nGates} gates${D.samples.some((s) => s.compensated) ? ' · compensated' : ''}</span></div>
      <div class="fb-head-r">
        <button type="button" class="btn small" data-fb="adjust">${icon('sliders-horizontal', 14)}Adjust gate</button>
        <span class="fb-menu-anchor"><button type="button" class="btn small" data-fb="fig-menu" aria-haspopup="menu">${icon('image', 14)}Add to figures ${icon('chevron-down', 13)}</button></span>
        <div class="seg small" role="group" aria-label="Board or step list"><button type="button" class="on" aria-pressed="true">Board</button><button type="button" data-fb="steps" aria-pressed="false">Steps</button></div>
      </div></div>
    <div class="fb-grid">
      <aside class="fb-left" aria-label="Samples and gating hierarchy">
        <div class="fb-label">Samples</div><ul class="fb-samples" id="fb-samples"></ul>
        <div class="fb-label">Gating hierarchy</div><ul class="fb-tree" id="fb-tree" role="tree"></ul>
        <p class="fb-tip">Click a population to see where it came from; double-click to adjust its gate.</p>
      </aside>
      <div class="fb-center">
        <div class="fb-strip-wrap"><div class="fb-label" id="fb-strip-label">Gating strategy</div><div class="fb-strip" id="fb-strip"></div></div>
        <div class="fb-main">
          <div class="fb-plotcol">
            <div class="seg small fb-types" role="group" aria-label="Plot type">${PLOT_TYPES.map(([k, l]) => `<button type="button" data-type="${k}">${l}</button>`).join('')}</div>
            <div class="fb-plots" id="fb-plots"></div>
            <div class="fb-controls" id="fb-controls"></div>
          </div>
          <aside class="fb-right" aria-label="Population across samples">
            <div class="fb-label" id="fb-stats-label"></div><div id="fb-stats"></div>
          </aside>
        </div>
      </div>
    </div>`;
}
function redraw() {
  if (!document.querySelector('#flowboard .fb-grid')) return;
  drawSamples(); drawTree(); drawStrip(); drawCentre(); drawStats();
  remember();
}
function drawSamples() {
  const el = document.querySelector('#fb-samples');
  el.innerHTML = FB.data.samples.map((s) => `<li><button type="button" class="fb-sample ${s.name === FB.sample ? 'on' : ''} ${s.excluded ? 'excl' : ''}" data-sample="${esc(s.name)}" ${s.excluded ? `title="Excluded: ${esc(s.excluded)}"` : ''}>
      <span class="fb-sname">${esc(s.name)}${s.group ? ` · ${esc(s.group)}` : ''}</span>${s.excluded ? '<span class="fb-tag">excluded</span>' : ''}<span class="sdot" data-bg="${esc(s.color || '#8E8E93')}" aria-hidden="true"></span></button></li>`).join('');
}
function drawTree() {
  const el = document.querySelector('#fb-tree');
  const rows = [];
  const walk = (p, depth) => {
    const d = popDesc(p); if (!d) return;
    const st = stat(p, FB.sample);
    const on = p === FB.pop;
    rows.push(`<li role="treeitem" aria-selected="${on}"><button type="button" class="fb-node ${on ? 'on' : ''}" data-pop="${esc(p)}" data-depth="${depth}" title="${esc(d.words || '')}">
      <span class="fb-indent fb-d${Math.min(depth, 8)}"></span>${depth ? '<span class="fb-branch">└</span>' : ''}<span class="fb-pname">${esc(p === 'root' ? 'All events' : p)}</span>
      ${d.words && p !== 'root' ? `<span class="fb-words">${esc(d.words)}</span>` : ''}<span class="fb-pct">${st ? `${pct(st.pct_parent)}%` : '–'}</span></button></li>`);
    for (const c of d.children || []) walk(c, depth + 1);
  };
  walk('root', 0);
  el.innerHTML = rows.join('');
}
function drawStrip() {
  const el = document.querySelector('#fb-strip');
  document.querySelector('#fb-strip-label').textContent = `Gating strategy · ${FB.sample}`;
  const path = pathOf(FB.pop).filter((p) => (popDesc(p) || {}).x);
  if (!path.length) { el.innerHTML = '<p class="hint">This population has no gate of its own to draw.</p>'; return; }
  el.innerHTML = path.map((p, i) => `${i ? `<span class="fb-arrow" aria-hidden="true">${icon('arrow-right', 14)}</span>` : ''}
    <button type="button" class="fb-tile ${p === FB.pop ? 'on' : ''}" data-pop="${esc(p)}" title="${esc(p)}: double-click to adjust">
      <canvas class="fb-tile-cv" data-tile="${esc(p)}" aria-label="${esc(p)} gate"></canvas><span class="fb-tile-name">${esc(p)}</span></button>`).join('');
  for (const cv of el.querySelectorAll('canvas[data-tile]')) {
    const p = cv.dataset.tile, d = popDesc(p);
    drawPlot(cv, 108, 82, { sample: FB.sample, pop: p, x: d.x, y: d.y, type: FB.type === 'histogram' ? 'pseudocolor' : FB.type === 'dot' ? 'dot' : 'pseudocolor', scale: 'gating', small: true });
  }
}
function drawCentre() {
  const types = document.querySelectorAll('#flowboard .fb-types button');
  types.forEach((b) => { b.classList.toggle('on', b.dataset.type === FB.type); b.setAttribute('aria-pressed', String(b.dataset.type === FB.type)); });
  const host = document.querySelector('#fb-plots');
  const { x, y } = axesFor(FB.backgate || FB.pop);
  const pairs = [[FB.sample, FB.sample]];
  if (FB.compare && FB.compare !== FB.sample) pairs.push([FB.compare, FB.compare]);
  // the plot fits the space under the strip and above the composer (it never shrinks below 300 px)
  const sc = host.closest('.ascroll'), top = host.getBoundingClientRect().top;
  const bottom = sc ? sc.getBoundingClientRect().bottom : window.innerHeight;
  const room = Math.max(300, Math.min(460, bottom - top - 64));
  const width = Math.max(300, Math.min(room * 1.3, 560, (host.clientWidth || 520) / pairs.length - (pairs.length > 1 ? 10 : 0)));
  const hgt = Math.round(Math.min(width * 0.84, room));
  host.classList.toggle('two', pairs.length > 1);
  host.innerHTML = pairs.map(([s]) => `<figure class="fb-fig">${pairs.length > 1 ? `<figcaption><span class="sdot" data-bg="${esc(sampleColor(s))}"></span>${esc(s)}</figcaption>` : ''}
    <canvas class="fb-cv" data-sample="${esc(s)}" role="img" aria-label="${esc(FB.backgate ? `${FB.pop} backgated onto ${FB.backgate}` : `${FB.pop} gate`)} in ${esc(s)}"></canvas></figure>`).join('');
  let shared = null;
  for (const cv of host.querySelectorAll('canvas.fb-cv')) {
    const o = { sample: cv.dataset.sample, pop: FB.backgate || FB.pop, x, y, type: FB.type, scale: FB.scale,
      overlay: pairs.length > 1 ? '' : FB.overlay, highlight: FB.backgate ? FB.pop : null };
    if (shared) { o.xr = shared.xr; o.yr = FB.type === 'histogram' ? null : shared.yr; }
    const got = drawPlot(cv, width, hgt, o);
    if (got && !shared) shared = got;
    cv._plot = got; cv._opts = o;
  }
  drawControls(x, y);
}
function drawControls(x, y) {
  const el = document.querySelector('#fb-controls');
  const chans = FB.data.channels.filter((c) => !c.time);
  const opt = (v, l, cur) => `<option value="${esc(v)}" ${v === cur ? 'selected' : ''}>${esc(l)}</option>`;
  const others = FB.data.samples.filter((s) => s.name !== FB.sample);
  const ancestors = pathOf(FB.pop).slice(0, -1).filter((p) => (popDesc(p) || {}).x);
  el.innerHTML = `<label>X <select data-ctl="x">${chans.map((c) => opt(c.pnn, c.label === c.pnn ? c.pnn : `${c.short} · ${c.pnn}`, x)).join('')}</select></label>
    <label ${FB.type === 'histogram' ? 'class="off"' : ''}>Y <select data-ctl="y" ${FB.type === 'histogram' ? 'disabled' : ''}>${chans.map((c) => opt(c.pnn, c.label === c.pnn ? c.pnn : `${c.short} · ${c.pnn}`, y)).join('')}</select></label>
    <label>Scale <select data-ctl="scale">${SCALES.map(([k, l]) => opt(k, k === 'gating' ? `${l} (${scaleWords(x)})` : l, FB.scale)).join('')}</select></label>
    <label>Overlay <select data-ctl="overlay">${opt('', 'none', FB.overlay)}${others.map((s) => opt(s.name, `${s.name}${s.group ? ` (${s.group})` : ''}`, FB.overlay)).join('')}
      ${FB.type === 'histogram' ? `${opt('all', 'all samples', FB.overlay)}${(FB.data.groups || []).length ? opt('groups', 'groups pooled', FB.overlay) : ''}` : ''}</select></label>
    ${ancestors.length ? `<label>Backgate onto <select data-ctl="backgate">${opt('', 'off', FB.backgate)}${ancestors.map((p) => opt(p, `${p} plot`, FB.backgate)).join('')}</select></label>` : ''}
    ${FB.x || FB.y ? '<button type="button" class="linkish" data-fb="reset-axes">Gate axes</button>' : ''}
    ${FB.compare ? `<button type="button" class="linkish" data-fb="uncompare">Close ${esc(FB.compare)}</button>` : ''}
    ${FB.restored ? `<span class="fb-restored hint">Your last view${FB.restored.gone.length ? `; not in this version: ${esc(FB.restored.gone.join(', '))}` : ''}</span>` : ''}
    <button type="button" class="linkish" data-fb="reset-view" title="Back to the default view of this analysis">Reset view</button>`;
}
function scaleWords(pnn) { const g = scaleOf(pnn, 'gating'); return g.kind === 'asinh' ? `asinh ${g.cofactor}` : g.kind; }
function drawStats() {
  const p = FB.pop, d = popDesc(p) || {};
  document.querySelector('#fb-stats-label').textContent = `${p} · all samples`;
  const { x } = axesFor(p);
  const xc = chan(x) || {};
  const rows = FB.data.samples.map((s) => {
    const st = stat(p, s.name), m = ((FB.data.mfi || {})[p] || {})[s.name] || {};
    if (!st) return '';
    return `<tr class="${s.name === FB.sample ? 'on' : ''} ${s.excluded ? 'excl' : ''}" data-sample="${esc(s.name)}"><td><span class="sdot" data-bg="${esc(s.color || '#8E8E93')}"></span>${esc(s.name)}${s.group ? ` <span class="hint">${esc(s.group)}</span>` : ''}</td>
      <td class="num">${pct(st.pct_parent)}</td><td class="num">${pct(st.pct_total)}</td><td class="num">${Number(st.count).toLocaleString()}</td>
      <td class="num">${m[x] != null ? fmtMfi(m[x]) : '–'}</td></tr>`;
  }).join('');
  document.querySelector('#fb-stats').innerHTML = `<table class="fb-table"><thead><tr><th>Sample</th><th class="num" title="% of ${esc(d.parent === 'root' ? 'all events' : d.parent || '')}">% parent</th><th class="num">% total</th><th class="num">Count</th>
    <th class="num" title="Median of ${esc(xc.label || x)} in ${esc(p)} (stored scale)">MFI ${esc(xc.short || x)}</th></tr></thead><tbody>${rows}</tbody></table>
    <p class="hint">% parent, % total and counts are the analysis's stored numbers${d.parent ? ` (parent: ${esc(d.parent === 'root' ? 'all events' : d.parent)})` : ''}.</p>`;
}
function fmtMfi(v) { return Math.abs(v) >= 1000 ? Math.round(v).toLocaleString() : Number(v.toPrecision(3)).toString(); }

// ------------------------------------------------------------------ hints (the analysis bench's suggestions)
// What the data says about a population, and what to look at next: shown by the bench (bench_flow.js) as suggestions
// in its Adjust pane. Each hint: {text, act?: {compare | backgate | type, overlay | adjust | figure}, label}.
function insight(p) {
  const d = popDesc(p) || {};
  const all = usable().map((s) => [s, stat(p, s)]).filter(([, st]) => st);
  if (!all.length) return '';
  if (d.kind === 'threshold' && d.cut_density) {
    const dens = all.map(([s]) => [s, Math.max(...Object.values(d.cut_density[s] || { a: 0 }))]);
    const dense = dens.filter(([, v]) => v > 0.15);      // density at the cut above 15% of the peak: not a clean valley
    const ch = chan(d.rules[0].channel) || {};
    if (!dense.length) return `The ${ch.short || ''} cut of ${p} sits in a low-density valley in ${dens.length > 2 ? `all ${dens.length} samples` : dens.length === 2 ? 'both samples' : 'the sample'}.`;
    const worst = dense.sort((a, b) => b[1] - a[1])[0];
    return `The ${ch.short || ''} cut of ${p} sits in a valley in ${dens.length - dense.length} of ${dens.length} samples; in ${worst[0]} it crosses a dense region (${Math.round(worst[1] * 100)}% of the peak).`;
  }
  const v = all.map(([s, st]) => [s, st.pct_parent]).sort((a, b) => a[1] - b[1]);
  if (v.length === 1) return `${p} is ${pct(v[0][1])}% of ${d.parent === 'root' ? 'all events' : d.parent} in ${v[0][0]}.`;
  return `${p} ranges from ${pct(v[0][1])}% (${v[0][0]}) to ${pct(v[v.length - 1][1])}% (${v[v.length - 1][0]}) of ${d.parent === 'root' ? 'all events' : d.parent}.`;
}
export function flowHints(p = FB.pop) {
  if (!FB.data || !popDesc(p)) return [];
  const out = [];
  const say = insight(p);
  const all = usable().map((s) => [s, (stat(p, s) || {}).pct_parent]).filter(([, v]) => v != null);
  const d = popDesc(p) || {};
  if (all.length > 1) {
    const med = all.map(([, v]) => v).sort((a, b) => a - b)[Math.floor(all.length / 2)];
    const far = all.filter(([s]) => s !== FB.sample).sort((a, b) => Math.abs(b[1] - med) - Math.abs(a[1] - med))[0];
    if (far) out.push({ text: say, label: `Show ${far[0]} next to ${FB.sample}`, act: { compare: far[0] } });
  } else if (say) out.push({ text: say });
  const anc = pathOf(p).slice(0, -1).filter((q) => (popDesc(q) || {}).x);
  if (anc.length && FB.backgate !== anc[0]) {
    const d0 = popDesc(anc[0]);
    out.push({ text: `See where ${p} sits in its ancestors' plot.`, label: `Backgate onto ${(chan(d0.x) || {}).short || d0.x} and ${(chan(d0.y) || {}).short || d0.y}`, act: { backgate: anc[0] } });
  }
  if (d.kind === 'threshold') out.push({ text: 'Compare the cut across samples on one histogram.', label: 'Overlay every sample', act: { type: 'histogram', overlay: 'all' } });
  out.push({ text: 'Put the gating strategy into the paper figures.', label: 'Add the gating strategy to figures', act: { figure: 'flow_strategy' } });
  return out.slice(0, 4);
}
export async function flowAct(a) {
  if (a.compare) { FB.compare = a.compare; FB.overlay = ''; }
  if (a.backgate !== undefined) FB.backgate = a.backgate;
  if (a.type) FB.type = a.type;
  if (a.overlay !== undefined) FB.overlay = a.overlay;
  if (a.figure) return addFigure(a.figure);
  await ensureEvents();
}

// ------------------------------------------------------------------ actions
export function figureSpec(kind) {
  const { x, y } = axesFor(FB.backgate || FB.pop);
  if (kind === 'flow_strategy') return { kind, population: FB.pop, sample: FB.sample, type: FB.type === 'dot' ? 'dot' : 'pseudocolor', scale: 'gating' };
  return { kind: 'flow_plot', type: FB.type, population: FB.backgate || FB.pop, sample: FB.sample, x, y, scale: FB.scale,
    ...(FB.overlay ? { overlay: FB.overlay } : {}), ...(FB.backgate ? { highlight: FB.pop } : {}) };
}
export async function addFigure(kind) {
  closeMenu();
  try {
    const r = await FB.ctx.api(`/api/runs/${encodeURIComponent(FB.run)}/board/figure`, { method: 'POST', json: { spec: figureSpec(kind) } });
    FB.ctx.toast(`Added as panel ${r.letter || ''} in Figures (${r.panels} panels).`);
    FB.lastFigure = r;
  } catch (e) { FB.ctx.toast(`Could not add the panel: ${e.message}`, true); }
}
function closeMenu() { document.querySelector('#fb-fig-menu')?.remove(); }
function figMenu(btn) {
  if (document.querySelector('#fb-fig-menu')) return closeMenu();
  btn.parentElement.insertAdjacentHTML('beforeend', `<div class="fb-menu" id="fb-fig-menu" role="menu">
    <button type="button" role="menuitem" data-figure="flow_plot">${icon('chart-scatter', 15)}This plot (${esc(PLOT_TYPES.find(([k]) => k === FB.type)[1].toLowerCase())}, with gates and %)</button>
    <button type="button" role="menuitem" data-figure="flow_strategy">${icon('route', 15)}Gating strategy row for ${esc(FB.pop)}</button></div>`);
}
function startAdjust(pop) {
  const d = popDesc(pop);
  if (!d || !(d.kind === 'threshold' || d.kind === '2d')) {
    const like = d && d.like;
    if (like) return startAdjust(like);
    return FB.ctx.toast(`${pop} has no gate of its own to adjust (it is ${d ? d.words : 'derived'}).`, true);
  }
  openAdjust({ ctx: FB.ctx, pop, sample: FB.sample, host: document.querySelector('#flowboard') });
}
// a gate on the centre plot under the pointer
function gateAt(cv, e) {
  const p = cv._plot; if (!p) return null;
  const b = cv.getBoundingClientRect(), x = e.clientX - b.left, y = e.clientY - b.top;
  const inPoly = (pts) => { let c = false; for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) { const [xi, yi] = pts[i], [xj, yj] = pts[j]; if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / ((yj - yi) || 1e-9) + xi) c = !c; } return c; };
  const hits = p.gates.filter((gt) => (gt.kind === 'poly' ? inPoly(gt.pts) : x >= gt.x0 && x <= gt.x1 && y >= gt.y0 && y <= gt.y1));
  return hits.length ? hits.sort((a, b) => (a.pop === FB.pop ? -1 : b.pop === FB.pop ? 1 : 0))[0].pop : null;
}

document.addEventListener('click', async (e) => {
  if (!e.target.closest || !e.target.closest('#flowboard')) { if (!e.target.closest?.('#fb-fig-menu')) closeMenu(); return; }
  const t = e.target.closest('[data-fb],[data-type],[data-sample],[data-pop],[data-fbsug],[data-figure]');
  if (!t || t.closest('.adj-sheet')) return;
  const fb = t.dataset.fb;
  if (fb === 'steps') return setView('steps');
  if (fb === 'adjust') return startAdjust(FB.pop);
  if (fb === 'fig-menu') return figMenu(t);
  if (fb === 'reset-axes') { FB.x = null; FB.y = null; return redraw(); }
  if (fb === 'reset-view') { resetView(); await ensureEvents(); return redraw(); }
  if (fb === 'uncompare') { FB.compare = ''; return redraw(); }
  if (t.dataset.figure) return addFigure(t.dataset.figure);
  if (t.dataset.type) { FB.type = t.dataset.type; if (FB.type !== 'histogram' && ['all', 'groups'].includes(FB.overlay)) FB.overlay = ''; await ensureEvents(); return redraw(); }
  if (t.dataset.pop !== undefined && !t.closest('canvas')) {
    // the second click of a double-click adjusts the gate (the first may have redrawn the strip under the pointer)
    if (e.detail >= 2) return startAdjust(t.dataset.pop === 'root' ? FB.pop : t.dataset.pop);
    let p = t.dataset.pop;
    if (p === 'root') p = (popDesc('root').children || [])[0] || FB.pop;
    if (p === FB.pop) return;
    FB.pop = p; FB.x = null; FB.y = null; FB.backgate = '';
    return redraw();
  }
  if (t.dataset.sample !== undefined && !t.matches('canvas')) {
    FB.sample = t.dataset.sample; if (FB.compare === FB.sample) FB.compare = '';
    await ensureEvents(); return redraw();
  }
});
document.addEventListener('dblclick', (e) => {
  if (!e.target.closest || !e.target.closest('#flowboard') || e.target.closest('.adj-sheet')) return;
  const cv = e.target.closest('canvas.fb-cv');
  if (cv) { const p = gateAt(cv, e); if (p) { e.preventDefault(); startAdjust(p); } }
});
// a single click on a gate of the centre plot selects that population (as in FlowJo)
document.addEventListener('click', (e) => {
  const cv = e.target.closest && e.target.closest('#flowboard canvas.fb-cv');
  if (!cv || e.detail > 1) return;
  const p = gateAt(cv, e);
  if (p && p !== FB.pop && !FB.backgate) { FB.pop = p; FB.x = null; FB.y = null; redraw(); }
});
document.addEventListener('change', async (e) => {
  const c = e.target.closest && e.target.closest('#flowboard [data-ctl]');
  if (!c) return;
  const k = c.dataset.ctl, v = c.value;
  if (k === 'x' || k === 'y') FB[k] = v;
  if (k === 'scale') FB.scale = v;
  if (k === 'overlay') { FB.overlay = v; FB.compare = ''; }
  if (k === 'backgate') FB.backgate = v;
  await ensureEvents();
  redraw();
});
window.addEventListener('resize', () => { if (FB.data && document.querySelector('#flowboard .fb-grid') && !document.querySelector('.adj-sheet')) { clearTimeout(FB.rt); FB.rt = setTimeout(redraw, 120); } });
matchMedia('(prefers-color-scheme: dark)').addEventListener?.('change', () => { if (FB.data && document.querySelector('#flowboard .fb-grid')) redraw(); });
