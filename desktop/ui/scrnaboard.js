// The scRNA-seq cluster board: a second view of the analysis bench for a finished scRNA analysis (P3.2), at
// #/run/<id>/analysis/clusters; the bench's "Cluster board" opens it and its "Steps" goes back. Plain ES module.
//
// Left: what the cells are coloured by (cell type, cluster, sample, a sample field such as condition, a QC metric or
// a gene), its legend, and the genes the scientist chose. Centre: the UMAP, large, and a dot plot of the chosen
// genes by cell type, cluster or sample. Right: Clusters (resolution, neighbours, PCs and genes with a live preview of
// the clusters they give, each with a proposed label to edit) and QC (thresholds on the histograms with the cells
// kept per sample). Apply makes a new version from the agent's recorded steps, without the model.
//
// Rendering: the cells (a fixed subsample, at most 20,000) are fetched once with their UMAP position, cluster, cell
// type, sample and QC metrics and drawn here on a canvas, so recolouring is instant. Gene values, dot-plot statistics
// (over all cells), cluster previews and QC counts come from the server (scrnaboard.py), which computes them with the
// analysis's own code.
import { icon } from './icons.js';
import { withEnvConfirm } from './environment.js';   // a replay in a changed environment asks first

const PAL = ['#0072B2', '#E69F00', '#009E73', '#CC79A7', '#56B4E9', '#D55E00', '#F0E442', '#7A5BA6', '#6C757D',
  '#88CCEE', '#882255', '#44AA99', '#999933', '#AA4499', '#332288', '#DDCC77', '#117733', '#CC6677', '#4477AA', '#EE7733',
  '#BBBBBB', '#66CCEE', '#AA3377', '#228833'];
const VIRIDIS = [[68, 1, 84], [59, 82, 139], [33, 145, 140], [94, 201, 98], [253, 231, 37]];
import { esc } from './lib/dom.js';
const sig = (v, d = 3) => (v == null || Number.isNaN(v) ? '' : String(Number(Number(v).toPrecision(d))));
const n0 = (v) => (v == null ? '–' : Number(v).toLocaleString());

// a finished scRNA analysis has the board (the bench decides the rest)
export function hasScrnaBoard(d) {
  return !!(d && d.status === 'finished' && (d.files || []).includes('recipe.json') && (d.steps || []).some((x) => x.tool === 'scrna_process'));
}
// the bench and the board are two views of the one Analysis stage: the address says which (nothing kept elsewhere)
function setView(v) {
  const m = location.hash.match(/^#\/run\/([^/]+)/);
  if (m) location.hash = `#/run/${m[1]}/analysis${v === 'board' ? '/clusters' : ''}`;
}
document.addEventListener('click', (e) => {
  if (e.target.closest && e.target.closest('[data-act="scrna-board"]')) { e.stopPropagation(); setView('board'); }
}, true);

// ------------------------------------------------------------------ state (one board on screen at a time)
const B = {
  ctx: null, run: null, data: null, cells: null, error: null,
  color: 'cell_type', focus: null, genes: [], gene: null, gdata: null, dotBy: 'cell_type', tab: 'clusters',
  clu: null, qc: null, effect: null, effectSeq: 0, busy: false, sugg: [], hover: null,
};
const viridis = (t) => {
  const u = Math.max(0, Math.min(1, t)) * (VIRIDIS.length - 1), i = Math.min(Math.floor(u), VIRIDIS.length - 2), f = u - i;
  const a = VIRIDIS[i], b = VIRIDIS[i + 1];
  return `rgb(${Math.round(a[0] + f * (b[0] - a[0]))},${Math.round(a[1] + f * (b[1] - a[1]))},${Math.round(a[2] + f * (b[2] - a[2]))})`;
};
function tokens() {
  const cs = getComputedStyle(document.documentElement);
  const g = (n, d) => (cs.getPropertyValue(n) || '').trim() || d;
  return { ink: g('--color-ink', '#1D1D1F'), muted: g('--color-muted', '#66666B'), line: g('--color-sand-200', '#E5E5EA'),
    faint: g('--color-fill', '#F2F2F4'), surface: g('--color-surface', '#FFFFFF'), font: g('--font-ui', 'system-ui') };
}
function setupCanvas(cv, w, h) {
  const r = window.devicePixelRatio || 1;
  cv.width = Math.round(w * r); cv.height = Math.round(h * r);
  cv.style.width = `${w}px`; cv.style.height = `${h}px`;
  const g = cv.getContext('2d');
  g.setTransform(r, 0, 0, r, 0, 0);
  g.clearRect(0, 0, w, h);
  return g;
}
const api = (url, opts) => B.ctx.api(url, opts);
const base = () => `/api/runs/${encodeURIComponent(B.run)}/scrna-board`;

// ------------------------------------------------------------------ mount
export async function mountScrnaBoard(body, ctx) {
  const d = ctx.run;
  const acol = body.closest('.acol');
  if (acol) acol.classList.add('wide', 'fb-wide');
  B.ctx = ctx;
  if (B.run === d.id && body.querySelector('#scrnaboard')) return;
  Object.assign(B, { run: d.id, data: null, cells: null, error: null, color: 'cell_type', focus: null, genes: [], gene: null,
    gdata: null, dotBy: 'cell_type', tab: 'clusters', clu: null, qc: null, effect: null, busy: false, sugg: [] });
  body.dataset.run = d.id; body.dataset.rid = '';
  body.innerHTML = `<section class="sb" id="scrnaboard" aria-label="scRNA-seq working board"><p class="empty">Rebuilding the analysis on the files (load, QC, clustering, labels)…</p></section>`;
  try {
    const [data, cells] = await Promise.all([api(base()), api(`${base()}/cells`)]);
    if (B.run !== d.id) return;
    B.data = data; B.cells = cells;
  } catch (e) {
    const el = body.querySelector('#scrnaboard');
    if (el) el.innerHTML = `<div class="error-box">The working board could not be built: ${esc(e.message)}</div>
      <div class="stage-actions"><button type="button" class="btn" data-sb="steps">Back to the steps</button></div>`;
    return;
  }
  const p = B.data.params;
  B.clu = { resolution: p.resolution, n_neighbors: p.n_neighbors, n_pcs: p.n_pcs, n_hvg: p.n_hvg, preview: null, waiting: false,
    seq: 0, labels: {}, show: 'preview', err: null };
  B.qc = { th: { ...B.data.qc.thresholds }, preview: null, seq: 0, dirty: false };
  if (!B.data.annotated) B.color = 'cluster';
  if (B.data.suggested_genes.length) { B.genes = B.data.suggested_genes.slice(0, 6); await loadGenes(); }
  drawBoard();
  redraw();
}

function drawBoard() {
  const el = document.querySelector('#scrnaboard');
  if (!el) return;
  const D = B.data;
  el.innerHTML = `<div class="fb-head">
      <div class="fb-head-l"><span class="fb-kicker">Working board</span><span class="fb-sub">${n0(D.n_cells)} cells, ${D.clusters.length} clusters${D.annotated ? `, ${D.cell_types.length} cell types` : ''}, ${D.samples.length} samples</span></div>
      <div class="fb-head-r"><div class="seg small" role="group" aria-label="Board or step list"><button type="button" class="on" aria-pressed="true">Board</button><button type="button" data-sb="steps" aria-pressed="false">Steps</button></div></div></div>
    <div class="sb-grid">
      <aside class="sb-left" aria-label="Colour and genes">
        <label class="fb-label" for="sb-color">Colour cells by</label>
        <select id="sb-color" class="sb-select"></select>
        <div class="sb-legend" id="sb-legend"></div>
        <div class="fb-label">Genes</div>
        <form class="sb-geneform" id="sb-geneform" autocomplete="off"><input id="sb-gene-in" type="text" placeholder="Add a gene, e.g. CD3D" aria-label="Add a gene" spellcheck="false">
          <button class="icon-btn small" aria-label="Add">${icon('plus', 15)}</button><div class="sb-sugg" id="sb-sugg" role="listbox" hidden></div></form>
        <div class="sb-chips" id="sb-chips"></div>
        <p class="hint sb-tip">Click a gene to colour the cells by it; click a legend entry or a cell to pick out its group.</p>
      </aside>
      <div class="sb-center">
        <div class="sb-umap-head" id="sb-umap-head"></div>
        <div class="sb-umap-wrap"><canvas id="sb-umap" class="sb-umap" role="img" aria-label="UMAP of the cells"></canvas><div class="sb-tip-box" id="sb-tipbox" hidden></div></div>
        <div class="sb-dot-head"><span class="fb-label">Dot plot</span>
          <div class="seg small" role="group" aria-label="Dot plot rows">${[['cell_type', 'Cell type'], ['cluster', 'Cluster'], ['sample', 'Sample']].filter(([k]) => k !== 'cell_type' || D.annotated).map(([k, l]) => `<button type="button" data-dotby="${k}">${l}</button>`).join('')}</div></div>
        <div class="sb-dot" id="sb-dot"></div>
      </div>
      <aside class="sb-right" aria-label="Clustering, labels and QC">
        <div class="seg small sb-tabs" role="tablist"><button type="button" role="tab" data-sbtab="clusters">Clusters &amp; labels</button><button type="button" role="tab" data-sbtab="qc">QC</button></div>
        <div id="sb-panel" class="sb-panel"></div>
        <div id="sb-apply" class="sb-apply"></div>
      </aside>
    </div>`;
}
function redraw() {
  if (!document.querySelector('#scrnaboard .sb-grid')) return;
  drawColorSelect(); drawLegend(); drawChips(); drawUmap(); drawDot(); drawPanel(); drawApply();
}

// ------------------------------------------------------------------ colouring
function colorOptions() {
  const D = B.data, o = [];
  if (D.annotated) o.push(['cell_type', 'Cell type']);
  o.push(['cluster', 'Cluster'], ['sample', 'Sample']);
  for (const f of D.fields) o.push([`field:${f}`, f]);
  if (B.clu && B.clu.preview) o.push(['preview', `Preview clusters (resolution ${sig(B.clu.preview.params.resolution)})`]);
  for (const m of D.qc.metrics) if (B.cells.qc[m.key]) o.push([`qc:${m.key}`, m.label]);
  for (const g of B.genes) o.push([`gene:${g}`, `${g} expression`]);
  return o;
}
function drawColorSelect() {
  const el = document.querySelector('#sb-color');
  const opts = colorOptions();
  if (!opts.some(([k]) => k === B.color)) B.color = opts[0][0];
  el.innerHTML = opts.map(([k, l]) => `<option value="${esc(k)}" ${k === B.color ? 'selected' : ''}>${esc(l)}</option>`).join('');
}
// the categories of the colouring: {names, of(i) -> category index} or a continuous {values, lo, hi}
function coloring() {
  const C = B.cells, D = B.data, c = B.color;
  if (c === 'cell_type') return { names: C.types, idx: C.type, counts: D.cell_types.map((t) => t.n_cells) };
  if (c === 'cluster') return { names: C.clusters.map((x) => `${x}${labelOf(x) ? `, ${labelOf(x)}` : ''}`), keys: C.clusters, idx: C.cluster,
    counts: C.clusters.map((x) => (D.clusters.find((y) => y.id === x) || {}).n_cells) };
  if (c === 'sample') return { names: C.samples, idx: C.sample, counts: C.samples.map((s) => (D.samples.find((y) => y.name === s) || {}).n_cells) };
  if (c === 'preview' && B.clu.preview) {
    const P = B.clu.preview;
    return { names: P.clusters.map((r) => `${r.id}, ${B.clu.labels[r.id] ?? r.proposed}`), keys: P.clusters.map((r) => r.id), idx: P.cluster,
      counts: P.clusters.map((r) => r.n_cells) };
  }
  if (c.startsWith('field:')) {
    const f = c.slice(6), vals = [...new Set(D.samples.map((s) => s.fields[f]).filter((v) => v != null))].sort();
    const bySample = C.samples.map((s) => vals.indexOf((D.samples.find((y) => y.name === s) || { fields: {} }).fields[f]));
    return { names: vals, idx: C.sample.map((i) => bySample[i]), counts: null };
  }
  if (c.startsWith('qc:')) {
    const v = C.qc[c.slice(3)], s = [...v].sort((a, b) => a - b);
    return { values: v, lo: s[Math.floor(s.length * 0.01)], hi: s[Math.floor(s.length * 0.99)] || 1, unit: c.endsWith('pct_mito') ? '%' : '' };
  }
  if (c.startsWith('gene:') && B.gdata) {
    const g = c.slice(5), v = B.gdata.values[g];
    if (v) return { values: v, lo: 0, hi: B.gdata.max[g] || 1, gene: g, zeroGrey: true };
  }
  return { names: C.types.length ? C.types : C.clusters, idx: C.types.length ? C.type : C.cluster, counts: null };
}
function labelOf(cluster) {
  const c = B.data.clusters.find((x) => x.id === cluster);
  return c ? (B.clu && !B.clu.preview && B.clu.labels[cluster] != null ? B.clu.labels[cluster] : c.label) : null;
}
function drawLegend() {
  const el = document.querySelector('#sb-legend');
  const col = coloring();
  if (col.values) {
    const T = tokens();
    el.innerHTML = `<div class="sb-ramp"><canvas id="sb-ramp" aria-hidden="true"></canvas><div class="sb-ramp-l"><span>${col.zeroGrey ? '0' : sig(col.lo)}</span><span>${sig(col.hi)}${col.unit || ''}</span></div>
      <p class="hint">${col.gene ? `log-normalized expression of ${esc(col.gene)} (colour capped at its 99th percentile among expressing cells); grey: not detected` : 'per cell, capped at the 1st and 99th percentiles'}</p></div>`;
    const cv = el.querySelector('#sb-ramp'), g = setupCanvas(cv, 180, 10);
    for (let x = 0; x < 180; x++) { g.fillStyle = viridis(x / 179); g.fillRect(x, 0, 1, 10); }
    if (col.zeroGrey) { g.fillStyle = T.line; g.fillRect(0, 0, 8, 10); }
    return;
  }
  el.innerHTML = `<ul class="sb-legend-list">${col.names.map((nm, i) => `<li><button type="button" class="sb-leg ${B.focus === i ? 'on' : ''} ${B.focus != null && B.focus !== i ? 'dim' : ''}" data-leg="${i}">
      <span class="sdot" data-bg="${PAL[i % PAL.length]}"></span><span class="sb-leg-n">${esc(nm)}</span>${col.counts && col.counts[i] != null ? `<span class="sb-leg-c">${n0(col.counts[i])}</span>` : ''}</button></li>`).join('')}</ul>
    ${B.focus != null ? '<button type="button" class="linkish" data-sb="unfocus">Show every group</button>' : ''}`;
}
function drawChips() {
  const el = document.querySelector('#sb-chips');
  const missing = (B.gdata && B.gdata.missing) || [];
  el.innerHTML = B.genes.map((g) => `<span class="sb-chip ${B.color === `gene:${g}` ? 'on' : ''}"><button type="button" data-gene="${esc(g)}" title="Colour the cells by ${esc(g)}">${esc(g)}</button>
      <button type="button" class="sb-chip-x" data-ungene="${esc(g)}" aria-label="Remove ${esc(g)}">${icon('x', 12)}</button></span>`).join('')
    + (missing.length ? `<p class="hint">Not in the data: ${esc(missing.join(', '))}</p>` : '')
    + (!B.genes.length ? '<p class="hint">No genes chosen yet.</p>' : '');
}

// ------------------------------------------------------------------ the UMAP
function drawUmap() {
  const cv = document.querySelector('#sb-umap');
  if (!cv) return;
  const C = B.cells, T = tokens(), col = coloring();
  const head = document.querySelector('#sb-umap-head');
  const what = (colorOptions().find(([k]) => k === B.color) || [null, ''])[1];
  head.innerHTML = `<span class="fb-label">UMAP (${esc(what)})</span><span class="hint">${n0(C.n_shown)}${C.n_shown < C.n_total ? ` of ${n0(C.n_total)}` : ''} cells shown</span>
    ${B.clu.preview ? `<div class="seg small" role="group" aria-label="Clusters shown"><button type="button" data-umapshow="now" class="${B.color !== 'preview' ? 'on' : ''}">Now</button><button type="button" data-umapshow="preview" class="${B.color === 'preview' ? 'on' : ''}">Preview</button></div>` : ''}`;
  const wrap = cv.parentElement;
  const w = Math.max(320, Math.min(640, wrap.clientWidth || 560)), h = Math.round(Math.max(280, Math.min(w * 0.66, 380)));
  const g = setupCanvas(cv, w, h);
  const xs = C.x, ys = C.y;
  let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
  for (let i = 0; i < xs.length; i++) { if (xs[i] < x0) x0 = xs[i]; if (xs[i] > x1) x1 = xs[i]; if (ys[i] < y0) y0 = ys[i]; if (ys[i] > y1) y1 = ys[i]; }
  const pad = 14, sx = (w - 2 * pad) / ((x1 - x0) || 1), sy = (h - 2 * pad) / ((y1 - y0) || 1), s = Math.min(sx, sy);
  const ox = (w - s * (x1 - x0)) / 2, oy = (h - s * (y1 - y0)) / 2;
  const px = (v) => ox + (v - x0) * s, py = (v) => h - (oy + (v - y0) * s);
  const r = C.n_shown > 12000 ? 1.1 : C.n_shown > 4000 ? 1.5 : 2.1;
  let order = [...xs.keys()];
  if (col.values) order.sort((a, b) => (col.values[a] ?? 0) - (col.values[b] ?? 0));
  else if (B.focus != null) order = [...order.filter((i) => col.idx[i] !== B.focus), ...order.filter((i) => col.idx[i] === B.focus)];
  for (const i of order) {
    let fill;
    if (col.values) {
      const v = col.values[i];
      fill = col.zeroGrey && !(v > 0) ? T.line : viridis((v - col.lo) / ((col.hi - col.lo) || 1));
    } else {
      const k = col.idx[i];
      fill = k < 0 ? T.line : B.focus != null && k !== B.focus ? T.line : PAL[k % PAL.length];
    }
    g.fillStyle = fill;
    g.beginPath(); g.arc(px(xs[i]), py(ys[i]), r, 0, 6.2832); g.fill();
  }
  // cluster numbers at their centres (clusters and preview clusters)
  if (!col.values && (B.color === 'cluster' || B.color === 'preview')) {
    const keys = col.keys || [];
    g.font = `600 11px ${T.font}`; g.textAlign = 'center'; g.textBaseline = 'middle';
    keys.forEach((k, ki) => {
      let mx = 0, my = 0, n = 0;
      for (let i = 0; i < xs.length; i++) if (col.idx[i] === ki) { mx += xs[i]; my += ys[i]; n++; }
      if (!n) return;
      const X = px(mx / n), Y = py(my / n);
      g.fillStyle = T.surface; g.globalAlpha = 0.85; g.fillRect(X - 9 - (k.length > 2 ? 4 : 0), Y - 8, 18 + (k.length > 2 ? 8 : 0), 16); g.globalAlpha = 1;
      g.fillStyle = T.ink; g.fillText(k, X, Y);
    });
  }
  // a grid of the drawn positions for hover and click
  const cell = 10, grid = new Map();
  for (let i = 0; i < xs.length; i++) {
    const X = px(xs[i]), Y = py(ys[i]), key = `${Math.floor(X / cell)},${Math.floor(Y / cell)}`;
    if (!grid.has(key)) grid.set(key, []);
    grid.get(key).push(i);
  }
  cv._map = { px, py, grid, cell };
}
function nearest(cv, e) {
  const m = cv._map; if (!m) return null;
  const b = cv.getBoundingClientRect(), x = e.clientX - b.left, y = e.clientY - b.top;
  let best = null, bd = 49;
  const gx = Math.floor(x / m.cell), gy = Math.floor(y / m.cell);
  for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) {
    for (const i of m.grid.get(`${gx + dx},${gy + dy}`) || []) {
      const d2 = (m.px(B.cells.x[i]) - x) ** 2 + (m.py(B.cells.y[i]) - y) ** 2;
      if (d2 < bd) { bd = d2; best = i; }
    }
  }
  return best == null ? null : { i: best, x, y };
}
function tipFor(i) {
  const C = B.cells, rows = [];
  if (C.types.length) rows.push(['Cell type', C.types[C.type[i]]]);
  rows.push(['Cluster', `${C.clusters[C.cluster[i]]}`]);
  if (B.clu.preview) rows.push(['Preview cluster', B.clu.preview.clusters[B.clu.preview.cluster[i]].id]);
  rows.push(['Sample', C.samples[C.sample[i]]]);
  if (B.color.startsWith('gene:') && B.gdata) { const g = B.color.slice(5); rows.push([g, sig(B.gdata.values[g][i])]); }
  if (B.color.startsWith('qc:')) { const k = B.color.slice(3); rows.push([(B.data.qc.metrics.find((m) => m.key === k) || {}).label || k, sig(C.qc[k][i])]); }
  return rows.map(([a, b]) => `<div><span>${esc(a)}</span><b>${esc(b)}</b></div>`).join('');
}

// ------------------------------------------------------------------ the dot plot
function drawDot() {
  const el = document.querySelector('#sb-dot');
  document.querySelectorAll('#scrnaboard [data-dotby]').forEach((b) => b.classList.toggle('on', b.dataset.dotby === B.dotBy));
  const G = B.gdata;
  if (!G || !G.genes.length) { el.innerHTML = '<p class="hint">Add genes on the left to see them by cell type, cluster or sample.</p>'; return; }
  const dot = G.dot[B.dotBy] || G.dot.cluster;
  const rows = dot.groups, genes = G.genes;
  const rowName = (r) => (B.dotBy === 'cluster' && labelOf(r) ? `${r}, ${labelOf(r)}` : r);
  const LW = Math.min(190, 12 + 6.6 * Math.max(...rows.map((r) => rowName(r).length))), CW = 34, RH = 22, TOP = 64;
  const W = LW + CW * genes.length + 12, H = TOP + RH * rows.length + 46;
  const T = tokens();
  // column backgrounds first, so a highlighted column never covers its neighbour's slanted name
  let s = genes.map((gname, j) => `<rect x="${LW + CW * j}" y="0" width="${CW}" height="${H - 40}" class="sb-dot-hit ${B.color === `gene:${gname}` ? 'on' : ''}" data-gene="${esc(gname)}"/>`).join('');
  genes.forEach((gname, j) => {
    const x = LW + CW * j + CW / 2;
    s += `<text x="${x}" y="${TOP - 8}" transform="rotate(-50 ${x} ${TOP - 8})" class="sb-dot-gene ${B.color === `gene:${gname}` ? 'on' : ''}" data-gene="${esc(gname)}">${esc(gname)}</text>`;
    const means = dot.mean[gname], mx = Math.max(...means.map((v) => v || 0)) || 1;
    rows.forEach((_, i) => {
      const pct = dot.pct[gname][i] || 0, rad = Math.sqrt(pct / 100) * 9.5;
      if (rad < 0.4) return;
      s += `<circle cx="${x}" cy="${TOP + RH * i + RH / 2}" r="${rad.toFixed(2)}" fill="${viridis((means[i] || 0) / mx)}"><title>${esc(gname)} in ${esc(rows[i])}: mean ${sig(means[i])}, ${sig(pct)}% of cells</title></circle>`;
    });
  });
  rows.forEach((r, i) => {
    s += `<text x="${LW - 8}" y="${TOP + RH * i + RH / 2 + 4}" text-anchor="end" class="sb-dot-row">${esc(rowName(r))}</text>`;
    if (i) s += `<line x1="${LW - 4}" x2="${W - 8}" y1="${TOP + RH * i}" y2="${TOP + RH * i}" stroke="${T.faint}"/>`;
  });
  const ky = TOP + RH * rows.length + 22;
  [25, 50, 100].forEach((p, k) => { const cx = LW + 10 + k * 52; s += `<circle cx="${cx}" cy="${ky}" r="${(Math.sqrt(p / 100) * 9.5).toFixed(2)}" fill="${T.muted}"/><text x="${cx + 13}" y="${ky + 4}" class="sb-dot-key">${p}%</text>`; });
  s += `<text x="${LW + 166}" y="${ky + 4}" class="sb-dot-key">size: % expressing, colour: mean (per gene)</text>`;
  const SW = Math.max(W, LW + 420);
  el.innerHTML = `<svg class="sb-dot-svg" viewBox="0 0 ${SW} ${H}" width="${SW}" height="${H}" role="img" aria-label="Dot plot of the chosen genes">${s}</svg>
    ${B.dotBy === 'cluster' && B.clu.preview ? '<p class="hint">Rows are the clusters now, not the preview\'s.</p>' : ''}`;
}

// ------------------------------------------------------------------ genes
async function loadGenes() {
  if (!B.genes.length) { B.gdata = null; return; }
  try {
    B.gdata = await api(`${base()}/genes`, { method: 'POST', json: { genes: B.genes } });
    B.genes = [...B.gdata.genes];
  } catch (e) { B.ctx.toast(e.message, true); }
}
async function addGene(name) {
  const g = String(name || '').trim();
  if (!g) return;
  if (B.genes.some((x) => x.toUpperCase() === g.toUpperCase())) { B.color = `gene:${B.genes.find((x) => x.toUpperCase() === g.toUpperCase())}`; return redraw(); }
  if (B.genes.length >= 12) return B.ctx.toast('At most 12 genes at once: remove one first.', true);
  B.genes = [...B.genes, g];
  await loadGenes();
  const got = B.genes.find((x) => x.toUpperCase() === g.toUpperCase());
  if (got) B.color = `gene:${got}`; else B.ctx.toast(`${g} is not in this data.`, true);
  redraw();
}
let suggT = null;
async function suggest(q) {
  clearTimeout(suggT);
  const box = document.querySelector('#sb-sugg');
  if (!q.trim()) { box.hidden = true; return; }
  suggT = setTimeout(async () => {
    try {
      const r = await api(`${base()}/search?q=${encodeURIComponent(q.trim())}`);
      B.sugg = r.genes;
      box.innerHTML = r.genes.length ? r.genes.map((g) => `<button type="button" role="option" data-addgene="${esc(g)}">${esc(g)}</button>`).join('') : '<span class="hint">No gene starts with or contains that.</span>';
      box.hidden = false;
    } catch { box.hidden = true; }
  }, 140);
}

// ------------------------------------------------------------------ right panel: clusters and labels
function procChanged() {
  const p = B.data.params, c = B.clu;
  return ['resolution', 'n_neighbors', 'n_pcs', 'n_hvg'].some((k) => Number(c[k]) !== Number(p[k]));
}
function drawPanel() {
  document.querySelectorAll('#scrnaboard [data-sbtab]').forEach((b) => { b.classList.toggle('on', b.dataset.sbtab === B.tab); b.setAttribute('aria-selected', String(b.dataset.sbtab === B.tab)); });
  const el = document.querySelector('#sb-panel');
  if (B.tab === 'qc') return drawQc(el);
  const c = B.clu, p = B.data.params, P = c.preview;
  const num = (k, label, step, min, max, hint) => `<label class="sb-param"><span>${label}</span><input type="number" step="${step}" min="${min}" max="${max}" data-param="${k}" value="${esc(c[k])}">
      <span class="hint">${hint}</span></label>`;
  const status = c.err ? `<p class="hint err">${esc(c.err)}</p>` : c.waiting ? '<p class="hint">Clustering…</p>'
    : P ? `<p class="sb-pstat"><b>${P.n_clusters} clusters</b> (now ${P.n_clusters_now})${P.pct_cells_keep_type != null ? `, ${sig(P.pct_cells_keep_type)}% of cells keep their cell type with the proposed labels` : ''}<br>
        <span class="hint">${esc(P.how)}, ${sig(P.elapsed_s, 2)} s; agreement with the current clusters (ARI) ${sig(P.ari_vs_clusters)}. The UMAP is the analysis's own layout.</span></p>` : '';
  const rows = P ? P.clusters.map((r) => ({ id: r.id, n: r.n_cells, label: c.labels[r.id] ?? r.proposed, made: r.made_of, sug: r.suggested, tops: r.top_markers, mixed: r.mixed }))
    : B.data.clusters.map((r) => ({ id: r.id, n: r.n_cells, label: c.labels[r.id] ?? r.label ?? '', made: null, sug: r.suggested, tops: r.top_markers, mixed: (r.flags || []).includes('mixed'), flags: r.flags }));
  const focusKey = B.focus != null ? (coloring().keys || [])[B.focus] : null;
  // a row's swatch is its colour on the UMAP: its cell type's when coloured by cell type, else its cluster's
  const swatch = (r, i) => (B.color === 'cell_type' && !P ? (B.cells.types.indexOf(r.label) >= 0 ? PAL[B.cells.types.indexOf(r.label) % PAL.length] : '#BBBBBB') : PAL[i % PAL.length]);
  el.innerHTML = `<div class="fb-label">Clustering</div>
    <div class="sb-res"><label for="sb-res-r">Resolution</label><input id="sb-res-r" type="range" min="0.05" max="3" step="0.05" value="${esc(c.resolution)}" data-param="resolution" aria-label="Resolution">
      <input type="number" step="0.05" min="0.01" max="10" data-param="resolution" value="${esc(c.resolution)}" aria-label="Resolution value"></div>
    <p class="hint">Now ${sig(p.resolution)}, ${esc(p.clustering || 'Leiden')}${B.data.subclustered ? '; the agent also split some clusters (left out in a new clustering)' : ''}</p>
    <details class="sb-adv" ${['n_neighbors', 'n_pcs', 'n_hvg'].some((k) => Number(c[k]) !== Number(p[k])) ? 'open' : ''}><summary>Neighbours, PCs, genes</summary>
      ${num('n_neighbors', 'Neighbours', 1, 2, 200, `now ${p.n_neighbors}`)}${num('n_pcs', 'Principal components', 1, 2, 200, `now ${p.n_pcs}; slower to preview`)}
      ${num('n_hvg', 'Highly variable genes', 100, 50, 20000, `now ${p.n_hvg}; slower to preview`)}</details>
    ${status}
    <div class="fb-label sb-lab-h">${P ? 'Clusters of the preview' : 'Clusters now'} <span class="hint">${P ? 'labels proposed from the cell types their cells have now' : 'rename to relabel; the same name merges'}</span></div>
    <table class="fb-table sb-ctable"><thead><tr><th>#</th><th class="num">Cells</th><th>Label <span class="hint">${P ? '(made of now, top genes)' : '(top genes)'}</span></th></tr></thead><tbody>
      ${rows.map((r, i) => `<tr class="${focusKey === r.id ? 'on' : ''} ${r.mixed ? 'mixed' : ''}" data-crow="${esc(r.id)}"><td><span class="sdot" data-bg="${swatch(r, i)}"></span>${esc(r.id)}</td>
        <td class="num">${n0(r.n)}</td>
        <td><input type="text" class="sb-lab" data-lab="${esc(r.id)}" value="${esc(r.label)}" aria-label="Label of cluster ${esc(r.id)}" ${B.qc.dirty ? 'disabled title="After a QC change the labels follow the cells; rename after applying"' : ''}>
          ${r.sug && r.sug !== r.label ? `<button type="button" class="linkish sb-usesug" data-usesug="${esc(r.id)}" data-v="${esc(r.sug)}" title="The built-in marker reference suggests this">ref: ${esc(r.sug)}</button>` : ''}${r.mixed ? '<span class="fb-tag" title="Its cells have different types now">mixed</span>' : ''}
          <div class="sb-made">${r.made ? r.made.map((m) => `${esc(m.label)} ${sig(m.pct)}%`).join(', ') : ''}${r.tops ? `<div class="sb-tops">${esc(r.tops.slice(0, 5).join(' '))}</div>` : ''}</div></td></tr>`).join('')}</tbody></table>`;
  applyDots(el);
}
function applyDots(root) { root.querySelectorAll('[data-bg]').forEach((x) => { x.style.background = x.dataset.bg; }); }

let cluT = null;
function scheduleCluster() {
  clearTimeout(cluT);
  const c = B.clu, seq = ++c.seq;
  if (!procChanged()) { c.preview = null; c.waiting = false; c.err = null; if (B.color === 'preview') B.color = B.data.annotated ? 'cell_type' : 'cluster'; c.labels = {}; redraw(); return; }
  c.waiting = true; c.err = null; drawPanel(); drawApply();
  cluT = setTimeout(async () => {
    try {
      const r = await api(`${base()}/recluster`, { method: 'POST', json: { resolution: Number(c.resolution), n_neighbors: Number(c.n_neighbors), n_pcs: Number(c.n_pcs), n_hvg: Number(c.n_hvg) } });
      if (seq !== c.seq) return;
      c.preview = r; c.labels = {}; c.waiting = false; B.focus = null;
      B.color = 'preview';
    } catch (e) { if (seq !== c.seq) return; c.err = e.message; c.waiting = false; }
    B.effect = null;
    redraw();
  }, 260);
}

// ------------------------------------------------------------------ right panel: QC
function drawQc(el) {
  const Q = B.data.qc, th = B.qc.th, P = B.qc.preview;
  el.innerHTML = `<p class="hint">Drag a red line or type a value. The counts are exact (the same rule as the analysis's QC step); Apply re-runs QC, clustering and labels.</p>
    ${Q.metrics.map((m) => `<div class="sb-qc"><div class="sb-qc-h"><b>${esc(m.label)}</b>${m.scale === 'log' ? '<span class="hint">log scale</span>' : ''}</div>
      <canvas class="sb-hist" data-metric="${esc(m.key)}" aria-label="${esc(m.label)} histogram"></canvas>
      <div class="sb-qc-in">${m.min_key ? `<label>min <input type="number" step="any" data-th="${m.min_key}" value="${esc(th[m.min_key] ?? '')}" placeholder="none"></label>` : ''}
        <label>max <input type="number" step="any" data-th="${m.max_key}" value="${esc(th[m.max_key] ?? '')}" placeholder="none"></label></div></div>`).join('')}
    ${Q.doublets ? `<label class="sb-check"><input type="checkbox" data-th="remove_doublets" ${th.remove_doublets ? 'checked' : ''}> Remove predicted doublets</label>` : ''}
    <div class="fb-label">Cells kept</div><div id="sb-qc-kept">${qcKept()}</div>`;
  for (const cv of el.querySelectorAll('canvas.sb-hist')) drawHist(cv);
}
function qcKept() {
  const P = B.qc.preview;
  return `${P ? `<table class="fb-table"><thead><tr><th>Sample</th><th class="num">Loaded</th><th class="num">Now</th><th class="num">With the change</th></tr></thead><tbody>
      ${P.samples.map((s) => `<tr class="${s.dropped ? 'excl' : ''}"><td>${esc(s.sample)}${s.dropped ? ' <span class="hint">excluded</span>' : ''}</td><td class="num">${n0(s.loaded)}</td><td class="num">${n0(s.now)}</td><td class="num ${s.after !== s.now ? 'chg' : ''}">${n0(s.after)}</td></tr>`).join('')}</tbody></table>
      <p class="hint">${n0(P.removed)} cells removed and ${n0(P.added)} added in all.</p>
      ${P.types.some((t) => t.removed) ? `<div class="fb-label">Of the current cell types</div><table class="fb-table"><tbody>${P.types.filter((t) => t.removed).map((t) => `<tr><td>${esc(t.type)}</td><td class="num">${sig(t.pct_removed)}% removed</td></tr>`).join('')}</tbody></table>` : ''}`
    : '<p class="hint">Move a threshold to see the cells it keeps.</p>'}`;
}
function drawHist(cv) {
  const m = B.data.qc.metrics.find((x) => x.key === cv.dataset.metric), T = tokens();
  const w = Math.max(220, (cv.parentElement.clientWidth || 260) - 2), h = 74, L = 4, R = 4, top = 6, bot = 16;
  const g = setupCanvas(cv, w, h);
  const mx = Math.max(1, ...m.pooled), nb = m.pooled.length, bw = (w - L - R) / nb;
  const X = (v) => { const u = m.scale === 'log' ? Math.log10(Math.max(v, 1)) : v; return L + (u - m.lo) / ((m.hi - m.lo) || 1) * (w - L - R); };
  const inv = (x) => { const u = m.lo + (x - L) / (w - L - R) * (m.hi - m.lo); return m.scale === 'log' ? 10 ** u : u; };
  g.fillStyle = T.line;
  m.pooled.forEach((c, i) => { const bh = c / mx * (h - top - bot); g.fillRect(L + i * bw, h - bot - bh, Math.max(1, bw - 0.5), bh); });
  const ss = Object.keys(m.samples || {});
  ss.forEach((s, k) => {
    const cs = m.samples[s], smx = Math.max(1, ...cs);
    g.strokeStyle = PAL[k % PAL.length]; g.globalAlpha = 0.75; g.lineWidth = 1; g.beginPath();
    cs.forEach((c, i) => { const x = L + (i + 0.5) * bw, y = h - bot - c / smx * (h - top - bot) * 0.92; i ? g.lineTo(x, y) : g.moveTo(x, y); });
    g.stroke(); g.globalAlpha = 1;
  });
  g.fillStyle = T.muted; g.font = `10px ${T.font}`; g.textBaseline = 'alphabetic';
  const lab = (u) => (m.scale === 'log' ? sig(10 ** u, 2) : sig(u, 2));
  g.textAlign = 'left'; g.fillText(lab(m.lo), L, h - 3); g.textAlign = 'right'; g.fillText(lab(m.hi), w - R, h - 3);
  const lines = [];
  for (const k of [m.min_key, m.max_key]) {
    const v = B.qc.th[k];
    if (k && v != null && v !== '') {
      const x = Math.max(L, Math.min(w - R, X(Number(v))));
      g.strokeStyle = '#C00'; g.lineWidth = 2; g.setLineDash([4, 3]); g.beginPath(); g.moveTo(x, top - 4); g.lineTo(x, h - bot); g.stroke(); g.setLineDash([]);
      g.fillStyle = '#C00'; g.fillRect(x - 4, top - 6, 8, 8);
      lines.push({ k, x });
    }
  }
  cv._h = { X, inv, lines, L, R, w };
}
let qcT = null;
function scheduleQc() {
  clearTimeout(qcT);
  const q = B.qc, seq = ++q.seq;
  const orig = B.data.qc.thresholds;
  q.dirty = Object.keys({ ...orig, ...q.th }).some((k) => String(orig[k] ?? '') !== String(q.th[k] ?? '') && !(k === 'remove_doublets' && !!orig[k] === !!q.th[k]));
  drawApply();
  qcT = setTimeout(async () => {
    try {
      const r = await api(`${base()}/qc`, { method: 'POST', json: { thresholds: q.th } });
      if (seq !== q.seq) return;
      q.preview = r;
    } catch (e) { B.ctx.toast(e.message, true); }
    B.effect = null;
    const kept = document.querySelector('#sb-qc-kept');      // only the counts: the inputs keep their focus
    if (kept) kept.innerHTML = qcKept();
    drawApply();
  }, 160);
}

// ------------------------------------------------------------------ Apply: what it will do, the dry run, the new version
function response() {
  const r = {}, p = B.data.params, c = B.clu;
  if (B.qc.dirty) {
    const f = {}, o = B.data.qc.thresholds;
    for (const k of Object.keys({ ...o, ...B.qc.th })) if (String(o[k] ?? '') !== String(B.qc.th[k] ?? '')) f[k] = B.qc.th[k] === '' ? null : B.qc.th[k];
    if (Object.keys(f).length) r.filter = f;
  }
  if (procChanged() && c.preview) {
    r.process = {};
    for (const k of ['resolution', 'n_neighbors', 'n_pcs', 'n_hvg']) if (Number(c[k]) !== Number(p[k])) r.process[k] = Number(c[k]);
  }
  if (!r.filter) {
    if (c.preview && r.process) r.labels = Object.fromEntries(c.preview.clusters.map((x) => [x.id, (c.labels[x.id] ?? x.proposed).trim() || x.proposed]));
    else if (!c.preview && Object.entries(c.labels).some(([id, v]) => v.trim() && v.trim() !== ((B.data.clusters.find((x) => x.id === id) || {}).label || ''))) {
      r.labels = Object.fromEntries(B.data.clusters.map((x) => [x.id, (c.labels[x.id] ?? x.label ?? '').trim() || x.label]));
    }
  }
  return r;
}
function describe(r) {
  const out = [], p = B.data.params;
  if (r.filter) out.push(`QC: ${Object.entries(r.filter).map(([k, v]) => `${k.replace(/_/g, ' ')} ${v == null ? 'off' : v}`).join(', ')}`);
  if (r.process) out.push(`clustering: ${Object.entries(r.process).map(([k, v]) => `${k.replace('n_', '').replace('_', ' ')} ${p[k]} → ${v}`).join(', ')}`);
  if (r.labels) {
    const cur = Object.fromEntries(B.data.clusters.map((x) => [x.id, x.label]));
    const types = new Set(Object.values(r.labels));
    out.push(r.process ? `${Object.keys(r.labels).length} clusters labeled (${types.size} cell types)` : `labels: ${Object.entries(r.labels).filter(([k, v]) => cur[k] !== v).map(([k, v]) => `${k} → ${v}`).join(', ')}`);
  } else if (r.filter) out.push('cell types carried over to the new clusters (each takes the type most of its cells had)');
  return out;
}
function drawApply() {
  const el = document.querySelector('#sb-apply');
  if (!el) return;
  const r = response(), what = describe(r), E = B.effect;
  const pending = procChanged() && !B.clu.preview;
  el.innerHTML = `<div class="fb-label adj-eff-h">Apply ${E && E.busy ? '<span class="adj-status">dry run…</span>' : E && E.r ? `<span class="adj-status">dry run, ${sig(E.r.elapsed_s, 2)} s, nothing saved</span>` : ''}</div>
    ${what.length ? `<ul class="sb-what">${what.map((w) => `<li>${esc(w)}</li>`).join('')}</ul>` : `<p class="hint">${pending ? 'Waiting for the preview…' : 'Change the clustering, a label or a QC threshold.'}</p>`}
    ${E && E.r ? `<div class="sb-effect">${E.r.rows.length ? E.r.rows.map((x) => `<div class="adj-row ${x.changed ? '' : 'same'}"><span>${esc(x.label || x.id)}</span><span>${esc(fmtAny(x.before, x.unit))} → <b>${esc(fmtAny(x.after, x.unit))}</b></span></div>`).join('') : '<p class="hint">No number the report cites changes.</p>'}
      <p class="hint">${E.r.changed} stored number${E.r.changed === 1 ? '' : 's'} change in all${E.r.more ? `; ${E.r.more} more cited` : ''}.</p>${(E.r.errors || []).length ? `<p class="hint err">${esc(E.r.errors.join('; '))}</p>` : ''}</div>`
    : E && E.err ? `<p class="hint err">${esc(E.err)}</p>` : ''}
    <div class="adj-actions"><button type="button" class="btn" data-sb="effect" ${what.length && !(E && E.busy) ? '' : 'disabled'}>Show the effect</button>
      <button type="button" class="btn primary" data-sb="apply" ${what.length && !B.busy ? '' : 'disabled'}>Apply</button>
      <button type="button" class="btn" data-sb="reset" ${what.length || procChanged() ? '' : 'disabled'}>Reset</button></div>
    <p class="hint">Apply makes a new version from the agent's recorded steps with these choices, without the model; this version is kept.</p>`;
}
function fmtAny(v, unit) {
  if (v == null) return 'n/a';
  if (typeof v !== 'number') return String(v);
  // counts exactly (3 significant digits showed 2977 cells as 2980); other values to 4 significant digits
  const s = unit === '%' ? v.toFixed(1) : Number.isInteger(v) ? v.toLocaleString() : Math.abs(v) < 0.001 && v !== 0 ? v.toExponential(2) : String(Number(v.toPrecision(4)));
  return s + (unit === '%' ? '%' : '');
}
async function showEffect() {
  const r = response();
  if (!describe(r).length) return;
  const seq = ++B.effectSeq;
  B.effect = { busy: true }; drawApply();
  try {
    const out = await api(`/api/runs/${encodeURIComponent(B.run)}/adjust/preview`, { method: 'POST', json: { responses: [{ kind: 'scrna', ...r }] } });
    if (seq === B.effectSeq) B.effect = { r: out };
  } catch (e) { if (seq === B.effectSeq) B.effect = { err: e.message }; }
  drawApply();
}
async function apply(btn) {
  const r = response();
  if (!describe(r).length) return;
  btn.disabled = true; B.busy = true;
  const ctx = B.ctx;
  try {
    const out = await withEnvConfirm((allow) => api(`/api/runs/${encodeURIComponent(B.run)}/adjust`, { method: 'POST', json: { responses: [{ kind: 'scrna', ...r }], allow_env_change: allow, title: `${B.data.title || 'scRNA-seq'} (${r.process ? `resolution ${r.process.resolution ?? B.data.params.resolution}` : r.filter ? 'QC changed' : 'labels changed'})` } }));
    ctx.toast('Making the new version from the recorded steps (no model)…');
    window.BAKeep?.offerAdjust({ kind: 'adjust', run: out.id, base: B.run, changes: out.changes, label: 'scRNA clustering' });
    await ctx.loadRuns();
    ctx.go(`#/run/${encodeURIComponent(out.id)}/analysis`);
  } catch (e) { ctx.toast(String(e.message || e), true); btn.disabled = false; }
  B.busy = false;
}
function reset() {
  const p = B.data.params;
  Object.assign(B.clu, { resolution: p.resolution, n_neighbors: p.n_neighbors, n_pcs: p.n_pcs, n_hvg: p.n_hvg, preview: null, labels: {}, err: null, waiting: false });
  B.clu.seq++;
  B.qc = { th: { ...B.data.qc.thresholds }, preview: null, seq: B.qc.seq + 1, dirty: false };
  if (B.color === 'preview') B.color = B.data.annotated ? 'cell_type' : 'cluster';
  B.effect = null; B.focus = null;
  redraw();
}

// ------------------------------------------------------------------ events
const inBoard = (e) => e.target.closest && e.target.closest('#scrnaboard');
document.addEventListener('click', async (e) => {
  if (!inBoard(e)) { const box = document.querySelector('#sb-sugg'); if (box) box.hidden = true; return; }
  const t = e.target.closest('[data-sb],[data-sbtab],[data-leg],[data-gene],[data-ungene],[data-addgene],[data-dotby],[data-umapshow],[data-crow],[data-usesug]');
  if (!t) return;
  if (t.dataset.sb === 'steps') return setView('steps');
  if (t.dataset.sb === 'unfocus') { B.focus = null; return redraw(); }
  if (t.dataset.sb === 'effect') return showEffect();
  if (t.dataset.sb === 'apply') return apply(t);
  if (t.dataset.sb === 'reset') return reset();
  if (t.dataset.sbtab) { B.tab = t.dataset.sbtab; drawPanel(); return; }
  if (t.dataset.leg !== undefined) { const i = Number(t.dataset.leg); B.focus = B.focus === i ? null : i; drawLegend(); drawUmap(); if (B.tab === 'clusters') drawPanel(); return; }
  if (t.dataset.addgene) { document.querySelector('#sb-sugg').hidden = true; document.querySelector('#sb-gene-in').value = ''; return addGene(t.dataset.addgene); }
  if (t.dataset.ungene) { B.genes = B.genes.filter((g) => g !== t.dataset.ungene); if (B.color === `gene:${t.dataset.ungene}`) B.color = B.data.annotated ? 'cell_type' : 'cluster'; await loadGenes(); return redraw(); }
  if (t.dataset.gene) { B.color = `gene:${t.dataset.gene}`; B.focus = null; return redraw(); }
  if (t.dataset.dotby) { B.dotBy = t.dataset.dotby; return drawDot(); }
  if (t.dataset.umapshow) { B.color = t.dataset.umapshow === 'preview' ? 'preview' : (B.data.annotated ? 'cell_type' : 'cluster'); B.focus = null; return redraw(); }
  if (t.dataset.usesug) { B.clu.labels[t.dataset.usesug] = t.dataset.v; B.effect = null; drawPanel(); drawLegend(); drawApply(); if (B.color === 'preview' || B.color === 'cluster') drawUmap(); return; }
  if (t.dataset.crow && !e.target.closest('input,button')) {
    if (B.color !== 'preview' && B.color !== 'cluster') B.color = B.clu.preview ? 'preview' : 'cluster';
    const keys = coloring().keys || [], i = keys.indexOf(t.dataset.crow);
    B.focus = B.focus === i ? null : i;
    return redraw();
  }
});
document.addEventListener('submit', (e) => {
  if (e.target.id !== 'sb-geneform') return;
  e.preventDefault();
  const inp = document.querySelector('#sb-gene-in'), q = inp.value.trim();
  const exact = (B.sugg || []).find((g) => g.toUpperCase() === q.toUpperCase());
  document.querySelector('#sb-sugg').hidden = true;
  inp.value = '';
  addGene(exact || (B.sugg || [])[0] || q);
}, true);
document.addEventListener('input', (e) => {
  if (!inBoard(e)) return;
  const t = e.target;
  if (t.id === 'sb-gene-in') return suggest(t.value);
  if (t.dataset.param) {
    if (t.value === '' || !Number.isFinite(Number(t.value))) return;
    B.clu[t.dataset.param] = Number(t.value);
    if (t.dataset.param === 'resolution') document.querySelectorAll('#scrnaboard [data-param="resolution"]').forEach((x) => { if (x !== t) x.value = t.value; });
    return scheduleCluster();
  }
  if (t.dataset.lab !== undefined) { B.clu.labels[t.dataset.lab] = t.value; B.effect = null; drawApply(); drawLegend(); return; }
  if (t.dataset.th) {
    B.qc.th[t.dataset.th] = t.type === 'checkbox' ? t.checked : (t.value === '' ? null : Number(t.value));
    document.querySelectorAll('#scrnaboard canvas.sb-hist').forEach(drawHist);
    return scheduleQc();
  }
});
document.addEventListener('change', (e) => {
  if (!inBoard(e)) return;
  if (e.target.id === 'sb-color') { B.color = e.target.value; B.focus = null; return redraw(); }
  if (e.target.dataset.lab !== undefined && B.color !== 'sample') { drawUmap(); drawDot(); }
});
// the UMAP: hover shows the cell, a click picks out its group
document.addEventListener('mousemove', (e) => {
  const cv = e.target.closest && e.target.closest('#sb-umap');
  const box = document.querySelector('#sb-tipbox');
  if (!cv || !box) { if (box && !box.hidden) box.hidden = true; return; }
  const hit = nearest(cv, e);
  if (!hit) { box.hidden = true; return; }
  box.innerHTML = tipFor(hit.i);
  box.hidden = false;
  box.style.left = `${Math.min(hit.x + 14, cv.clientWidth - 180)}px`;
  box.style.top = `${hit.y + 12}px`;
});
document.addEventListener('click', (e) => {
  const cv = e.target.closest && e.target.closest('#sb-umap');
  if (!cv) return;
  const col = coloring();
  if (col.values) return;
  const hit = nearest(cv, e);
  if (!hit) { B.focus = null; return redraw(); }
  const k = col.idx[hit.i];
  B.focus = B.focus === k ? null : k;
  drawLegend(); drawUmap(); if (B.tab === 'clusters') drawPanel();
});
// QC lines: drag on the histogram
let drag = null;
document.addEventListener('pointerdown', (e) => {
  const cv = e.target.closest && e.target.closest('#scrnaboard canvas.sb-hist');
  if (!cv || !cv._h) return;
  const b = cv.getBoundingClientRect(), x = e.clientX - b.left;
  const m = B.data.qc.metrics.find((q) => q.key === cv.dataset.metric);
  let best = cv._h.lines.sort((a, c) => Math.abs(a.x - x) - Math.abs(c.x - x))[0];
  if (!best || Math.abs(best.x - x) > 14) {
    // a click away from the lines sets the nearer side (min for the left half when the metric has one)
    const k = m.min_key && x < cv._h.w / 2 ? m.min_key : m.max_key;
    best = { k };
  }
  drag = { cv, k: best.k, m };
  cv.setPointerCapture?.(e.pointerId);
  moveLine(e);
  e.preventDefault();
});
function moveLine(e) {
  const { cv, k, m } = drag, b = cv.getBoundingClientRect();
  const x = Math.max(cv._h.L, Math.min(cv._h.w - cv._h.R, e.clientX - b.left));
  let v = cv._h.inv(x);
  v = m.key === 'pct_mito' ? Math.round(v * 10) / 10 : Math.round(v);
  B.qc.th[k] = v;
  const inp = document.querySelector(`#scrnaboard input[data-th="${k}"]`);
  if (inp) inp.value = v;
  drawHist(cv);
}
document.addEventListener('pointermove', (e) => { if (drag) moveLine(e); });
document.addEventListener('pointerup', () => { if (drag) { drag = null; scheduleQc(); } });
window.addEventListener('resize', () => { if (B.data && document.querySelector('#scrnaboard .sb-grid')) { clearTimeout(B.rt); B.rt = setTimeout(() => { drawUmap(); if (B.tab === 'qc') drawPanel(); }, 120); } });
matchMedia('(prefers-color-scheme: dark)').addEventListener?.('change', () => { if (B.data && document.querySelector('#scrnaboard .sb-grid')) redraw(); });
