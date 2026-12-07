// The multiplex immunoassay review card (tools_multiplex.review_multiplex; kind "multiplex"): one small log-log plot per
// analyte with its standards (filled: inside the recovery/CV rule and the quantifiable range; open: outside; crosses:
// left out as a hook), the fitted curve and the quantifiable range shaded, the model and the rule that chose it, the
// samples per status and the flags. The scientist ticks the analytes to keep and may change a curve model; collect()
// returns the answer the backend expects: {exclude_analytes, include_analytes, models}. Plain SVG, no inline styles
// (the app runs under a strict CSP).

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const num = (v, d = 3) => (v === null || v === undefined || v === '' || Number.isNaN(Number(v)) ? '' : String(Number(Number(v).toPrecision(d))));
const lg = (v) => Math.log10(Math.max(v, 1e-9));

function curvePlot(a) {
  const W = 230, H = 150, L = 38, R = 6, T = 6, B = 26;
  const pts = (a.points || []).filter((p) => p.conc > 0 && p.mfi > 0);
  const cur = (a.curve || []).filter(([x, y]) => x > 0 && y > 0);
  const xs = [...pts.map((p) => p.conc), ...cur.map((c) => c[0])];
  const ys = [...pts.map((p) => p.mfi), ...cur.map((c) => c[1])];
  if (!xs.length) return '<p class="hint">No standards with a signal above the blank.</p>';
  let x0 = lg(Math.min(...xs)), x1 = lg(Math.max(...xs)), y0 = lg(Math.min(...ys)), y1 = lg(Math.max(...ys));
  if (x1 - x0 < 0.5) { x0 -= 0.25; x1 += 0.25; }
  if (y1 - y0 < 0.5) { y0 -= 0.25; y1 += 0.25; }
  const pad = (y1 - y0) * 0.06; y0 -= pad; y1 += pad;
  const X = (v) => L + (lg(v) - x0) / (x1 - x0) * (W - L - R);
  const Y = (v) => H - B - (lg(v) - y0) / (y1 - y0) * (H - T - B);
  let g = `<rect x="${L}" y="${T}" width="${W - L - R}" height="${H - T - B}" class="pf"/>`;
  if (a.lloq && a.uloq) g += `<rect x="${X(a.lloq).toFixed(1)}" y="${T}" width="${Math.max(0, X(a.uloq) - X(a.lloq)).toFixed(1)}" height="${H - T - B}" class="pband"><title>quantifiable range ${num(a.lloq)}–${num(a.uloq)} ${esc(a.units)}</title></rect>`;
  if (cur.length) g += `<polyline fill="none" stroke="currentColor" stroke-width="1.2" points="${cur.map(([x, y]) => `${X(x).toFixed(1)},${Y(y).toFixed(1)}`).join(' ')}"/>`;
  for (const p of pts) {
    const t = `${esc(p.label)}: ${num(p.conc)} ${esc(a.units)}, MFI ${num(p.mfi, 4)}${p.recovery_pct != null ? `, recovery ${num(p.recovery_pct)}%` : ''}${p.conc_cv_pct != null ? `, CV ${num(p.conc_cv_pct, 2)}%` : ''}${p.hook ? ' (left out: hook)' : ''}`;
    const cx = X(p.conc).toFixed(1), cy = Y(p.mfi).toFixed(1);
    g += p.hook ? `<path class="mx-hook" d="M${cx - 3} ${cy - 3}L${+cx + 3} ${+cy + 3}M${+cx + 3} ${cy - 3}L${cx - 3} ${+cy + 3}"><title>${t}</title></path>`
      : `<circle cx="${cx}" cy="${cy}" r="2.8" class="${p.in_range ? 'mx-pt' : 'mx-pt off'}"><title>${t}</title></circle>`;
  }
  for (let e = Math.ceil(x0); e <= Math.floor(x1); e++) g += `<text x="${X(10 ** e).toFixed(1)}" y="${H - B + 11}" text-anchor="middle">${num(10 ** e, 2)}</text>`;
  for (let e = Math.ceil(y0); e <= Math.floor(y1); e++) g += `<text x="${L - 3}" y="${(Y(10 ** e) + 3).toFixed(1)}" text-anchor="end">${num(10 ** e, 2)}</text>`;
  g += `<text x="${(L + W - R) / 2}" y="${H - 3}" text-anchor="middle" class="axl">${esc(a.units || 'concentration')}</text>`;
  g += `<text x="9" y="${(T + H - B) / 2}" text-anchor="middle" class="axl" transform="rotate(-90 9 ${(T + H - B) / 2})">MFI − blank</text>`;
  return `<svg class="rc-plot mx-plot" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(a.analyte)} standard curve">${g}</svg>`;
}

const card = (a, cid, i) => {
  const st = a.status;
  const on = st !== 'excluded';
  const c = a.counts || {};
  const line = st === 'quantified'
    ? `${esc((a.model || '').toUpperCase())}, R² ${num(a.r2, 4)}, range ${num(a.lloq)}–${num(a.uloq)} ${esc(a.units)}, ${c.ok ?? 0} in range, ${c['<LLOQ'] ?? 0} &lt;LLOQ, ${c['>ULOQ'] ?? 0} &gt;ULOQ`
    : (st === 'excluded' ? 'excluded from the results' : `not quantified: ${esc(a.reason)}`);
  const flags = (a.flags || []).map((f) => `<span class="tag warn">${esc(f)}</span>`).join(' ');
  return `<div class="mx-card ${on ? '' : 'mx-off'} ${st === 'refused' ? 'mx-refused' : ''}" data-mx="${i}">
    <div class="mx-head"><label><input type="checkbox" class="mx-use" data-card="${cid}" data-i="${i}" ${on ? 'checked' : ''} aria-label="Use ${esc(a.analyte)}">
      <b>${esc(a.analyte)}</b></label> <span class="hint">${esc(a.plate)}</span></div>
    ${curvePlot(a)}
    <p class="hint mx-line">${line}</p>
    ${a.rule ? `<p class="hint mx-rule">${esc(a.rule)}</p>` : ''}
    ${flags ? `<div class="mx-flags">${flags}</div>` : ''}
    <label class="mx-model">Model <select class="mx-mod" data-card="${cid}" data-i="${i}" ${st === 'refused' && !a.model ? 'disabled' : ''}>
      ${['auto', '4pl', '5pl'].map((m) => `<option value="${m}" ${m === (a.chosen_model || 'auto') ? 'selected' : ''}>${m === 'auto' ? 'auto (rule)' : m.toUpperCase()}</option>`).join('')}</select></label></div>`;
};

export function renderMultiplex(r, cid) {
  const as = r.analytes || [];
  const nq = as.filter((a) => a.status === 'quantified').length;
  return `<p class="hint">${nq} of ${as.length} analytes quantified. Range rule: recovery ${num(r.recovery?.[0])}–${num(r.recovery?.[1])}% and replicate CV ≤ ${num(r.cv_max)}%; wells under ${num(r.min_beads)} beads are flagged. Untick an analyte to leave it out of the results.</p>
    <div class="mx-grid">${as.map((a, i) => card(a, cid, i)).join('')}</div>`;
}

export function collectMultiplex(r, cid, root) {
  const out = {}, exc = [], inc = [], models = {};
  root.querySelectorAll(`.mx-use[data-card="${cid}"]`).forEach((b) => {
    const a = r.analytes[Number(b.dataset.i)];
    if (!a) return;
    if (!b.checked && a.status !== 'excluded') exc.push(a.analyte);
    if (b.checked && a.status === 'excluded') inc.push(a.analyte);
  });
  root.querySelectorAll(`.mx-mod[data-card="${cid}"]`).forEach((s) => {
    const a = r.analytes[Number(s.dataset.i)];
    if (a && s.value !== (a.chosen_model || 'auto')) models[a.analyte] = s.value;
  });
  if (exc.length) out.exclude_analytes = [...new Set(exc)];
  if (inc.length) out.include_analytes = [...new Set(inc)];
  if (Object.keys(models).length) out.models = models;
  return out;
}

document.addEventListener('change', (e) => {
  const b = e.target.closest && e.target.closest('.mx-use');
  if (b) b.closest('.mx-card')?.classList.toggle('mx-off', !b.checked);
});
