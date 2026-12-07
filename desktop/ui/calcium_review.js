// The calcium-imaging review card (tools_calcium.review_calcium): per movie the mean / correlation image with the ROI
// outlines; clicking an ROI removes it (click again to keep it); flagged ROIs (not cell-like) are orange; and the
// trace parameters. renderCalcium draws the card; collectCalcium reads the answer the backend expects:
//   {remove_rois: {movie: [ids]}, restore_rois: {movie: [ids]}, params: {neuropil_r, baseline_window_s, ...}}.
// Plain SVG with presentation attributes, no inline styles (the app runs under a strict CSP).

const S = new Map();                              // card id -> {movies: {movie: {removed: Set, orig: Set}}, bg: {}}
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const num = (v, d = 3) => (v === null || v === undefined || v === '' || Number.isNaN(Number(v)) ? '' : String(Number(Number(v).toPrecision(d))));
const KEEP = '#00c8f0', FLAG = '#ff9f1a', GONE = '#ff3030';
const PARAMS = [
  ['neuropil_r', 'Neuropil coefficient r', '0.05', 'F = F_ROI − r × F_neuropil'],
  ['baseline_window_s', 'Baseline window (s)', '1', 'rolling-percentile F0'],
  ['baseline_percentile', 'Baseline percentile', '1', ''],
  ['threshold_mad', 'Event threshold (× noise)', '0.5', 'robust SDs above baseline'],
  ['min_duration_s', 'Minimum event width (s)', '0.05', ''],
];
let fileUrlOf = (p) => p;
const REQ = new Map();

function roiAttrs(st, r) {
  const gone = st.removed.has(r.roi);
  const col = gone ? GONE : (r.flags.length ? FLAG : KEEP);
  return { stroke: col, dash: gone ? '2 1.5' : 'none', fillop: gone ? '0.02' : '0.10' };
}

function movieSvg(card, m) {
  const st = S.get(card).movies[m.movie];
  const bg = S.get(card).bg[m.movie] || 'mean';
  const img = m.images[bg] || m.images.mean || m.images.corr;
  const W = m.width, H = m.height;
  const sw = Math.max(0.6, Math.min(W, H) / 220);
  let g = img ? `<image href="${esc(fileUrlOf(img))}" x="0" y="0" width="${W}" height="${H}" preserveAspectRatio="none"/>` : '';
  for (const r of m.rois) {
    const a = roiAttrs(st, r);
    const pts = r.contour.map(([x, y]) => `${x},${y}`).join(' ');
    const tip = `${r.roi}${r.flags.length ? ` (${r.flags.join(', ')})` : ''}${r.snr != null ? `, SNR ${num(r.snr)}` : ''}${r.event_rate_per_min != null ? `, ${num(r.event_rate_per_min)} events/min` : ''}${st.removed.has(r.roi) ? ', removed' : ''}`;
    g += `<polygon class="ca-roi" data-card="${card}" data-movie="${esc(m.movie)}" data-roi="${esc(r.roi)}" points="${pts}" fill="${a.stroke}" fill-opacity="${a.fillop}" stroke="${a.stroke}" stroke-width="${sw}" stroke-dasharray="${a.dash}"><title>${esc(tip)}</title></polygon>`;
  }
  const w = Math.min(560, Math.max(320, W * 2));
  return `<svg class="rc-blot ca-svg" width="${w}" viewBox="0 0 ${W} ${H}" role="img" aria-label="ROIs of ${esc(m.movie)}">${g}</svg>`;
}

function countLine(card, m) {
  const st = S.get(card).movies[m.movie];
  const flagged = m.rois.filter((r) => r.flags.length).length;
  return `${m.rois.length - st.removed.size} of ${m.rois.length} ROIs kept, ${st.removed.size} removed, ${flagged} flagged as not cell-like`;
}

export function renderCalcium(r, card, fileUrl) {
  fileUrlOf = fileUrl || fileUrlOf;
  REQ.set(card, r);
  const st = { movies: {}, bg: {} };
  for (const m of r.movies) {
    const removed = new Set(m.rois.filter((x) => x.removed).map((x) => x.roi));
    st.movies[m.movie] = { removed, orig: new Set(removed) };
  }
  S.set(card, st);
  const movies = r.movies.map((m) => {
    const flagged = m.rois.filter((x) => x.flags.length);
    const rows = flagged.map((x) => `<tr><td>${esc(x.roi)}</td><td>${esc(x.flags.join(', '))}</td><td>${num(x.area_px)}</td><td>${num(x.snr)}</td><td>${num(x.event_rate_per_min)}</td></tr>`).join('');
    return `<div class="review-gate ca-movie"><b>${esc(m.movie)}</b> <span class="hint">${esc(m.sample)}, ${m.rois.length} ROIs (${esc(m.method || '')}), cell ≈ ${num(m.cell_diameter_px)} px${m.frame_rate_hz ? `, ${num(m.frame_rate_hz)} Hz` : ', no frame rate'}</span>
      <div class="row"><label><input type="radio" class="ca-bg" name="ca-bg-${card}-${esc(m.movie)}" data-card="${card}" data-movie="${esc(m.movie)}" value="mean" checked> Mean image</label>
        <label><input type="radio" class="ca-bg" name="ca-bg-${card}-${esc(m.movie)}" data-card="${card}" data-movie="${esc(m.movie)}" value="corr"> Correlation image</label>
        <button type="button" class="btn ca-rmflag" data-card="${card}" data-movie="${esc(m.movie)}">Remove the flagged ROIs</button></div>
      <div class="ca-wrap" data-card="${card}" data-movie="${esc(m.movie)}">${movieSvg(card, m)}</div>
      <p class="hint ca-count" data-card="${card}" data-movie="${esc(m.movie)}">${countLine(card, m)}. Click an ROI to remove it, again to keep it. Cyan: kept; orange: flagged (small, large, elongated, irregular, or no soma in the mean image); red dashed: removed.</p>
      ${flagged.length ? `<details><summary>Flagged ROIs (${flagged.length})</summary><table class="review-table"><thead><tr><th>ROI</th><th>Why</th><th>Area (px)</th><th>SNR</th><th>Events/min</th></tr></thead><tbody>${rows}</tbody></table></details>` : ''}</div>`;
  }).join('');
  const p = r.params || {};
  const params = PARAMS.map(([k, label, step, hint]) => `<label class="ca-param">${esc(label)} <input type="number" step="${step}" class="ca-par" data-card="${card}" data-key="${k}" value="${num(p[k], 4)}" data-orig="${num(p[k], 4)}"> <span class="hint">${esc(hint)}</span></label>`).join('<br>');
  return `${movies}<div class="review-gate"><b>Trace parameters</b> <span class="hint">applied to every movie; change only what the acquisition calls for</span><div>${params}</div></div>`;
}

export function collectCalcium(r, card, root) {
  const st = S.get(card);
  if (!st) return {};
  const out = {}, rem = {}, res = {};
  for (const [mv, s] of Object.entries(st.movies)) {
    const add = [...s.removed].filter((x) => !s.orig.has(x));
    const back = [...s.orig].filter((x) => !s.removed.has(x));
    if (add.length) rem[mv] = add;
    if (back.length) res[mv] = back;
  }
  if (Object.keys(rem).length) out.remove_rois = rem;
  if (Object.keys(res).length) out.restore_rois = res;
  const params = {};
  (root || document).querySelectorAll(`.ca-par[data-card="${card}"]`).forEach((i) => {
    if (i.value !== '' && i.value !== i.dataset.orig) params[i.dataset.key] = Number(i.value);
  });
  if (Object.keys(params).length) out.params = params;
  return out;
}

function redraw(card, movie) {
  const r = REQ.get(card);
  const m = r && r.movies.find((x) => x.movie === movie);
  if (!m) return;
  document.querySelectorAll(`.ca-wrap[data-card="${card}"][data-movie="${CSS.escape(movie)}"]`).forEach((w) => { w.innerHTML = movieSvg(card, m); });
  document.querySelectorAll(`.ca-count[data-card="${card}"][data-movie="${CSS.escape(movie)}"]`).forEach((p) => {
    p.textContent = `${countLine(card, m)}. Click an ROI to remove it, again to keep it. Cyan: kept; orange: flagged (small, large, elongated, irregular, or no soma in the mean image); red dashed: removed.`;
  });
}

document.addEventListener('click', (e) => {
  const poly = e.target.closest('.ca-roi');
  if (poly) {
    const st = S.get(poly.dataset.card); if (!st) return;
    const s = st.movies[poly.dataset.movie]; const id = poly.dataset.roi;
    s.removed.has(id) ? s.removed.delete(id) : s.removed.add(id);
    redraw(poly.dataset.card, poly.dataset.movie);
    return;
  }
  const b = e.target.closest('.ca-rmflag');
  if (b) {
    const st = S.get(b.dataset.card), r = REQ.get(b.dataset.card); if (!st || !r) return;
    const m = r.movies.find((x) => x.movie === b.dataset.movie);
    for (const x of m.rois) if (x.flags.length) st.movies[m.movie].removed.add(x.roi);
    redraw(b.dataset.card, b.dataset.movie);
  }
});
document.addEventListener('change', (e) => {
  const i = e.target;
  if (!i.matches || !i.matches('.ca-bg')) return;
  const st = S.get(i.dataset.card); if (!st) return;
  st.bg[i.dataset.movie] = i.value;
  redraw(i.dataset.card, i.dataset.movie);
});
