// Review cards for the plate reader, qPCR, cell thresholds (IF / IHC) and western blots.
// The agent sends a request (kind "plate" | "qpcr" | "cells" | "blot") when it pauses for the scientist; the same
// cards are rebuilt for a finished analysis ("Adjust"). renderCard draws one; collectCard reads what the scientist
// changed as the review answer the backend expects (tools_platereader / tools_qpcr / tools_ihc_review /
// tools_westernblot). Plain SVG, no inline styles (the app runs under a strict CSP).

import { collectMultiplex, renderMultiplex } from './review_multiplex.js';   // multiplex immunoassays

const S = new Map();                        // card state by card id
const PAL = ['#0072B2', '#E69F00', '#009E73', '#CC79A7', '#56B4E9', '#D55E00', '#7A5BA6', '#6C757D'];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const num = (v, d = 3) => (v === null || v === undefined || v === '' || Number.isNaN(Number(v)) ? '' : Number(Number(v).toPrecision(d)));
const fmt = (v, d = 3) => (typeof v === 'number' ? String(num(v, d)) : esc(v ?? 'n/a'));

import { collectOmics, renderOmics } from './omics_cards.js';   // bulk RNA-seq / proteomics design review
import { bindGel, collectGel, renderGel } from './gel_card.js';   // DNA gels
import { collectSurvival, renderSurvival } from './review_survival.js';   // survival / tumour growth

export const CARD_KINDS = ['plate', 'qpcr', 'cells', 'blot', 'gel', 'survival', 'multiplex', 'omics'];
const cid = (r) => `${r.kind}-${r.id || 'adjust'}`;
// --- calcium imaging: its card lives in calcium_review.js ---
import { collectCalcium, renderCalcium } from './calcium_review.js';
CARD_KINDS.push('calcium');
// --- end calcium imaging ---

// ------------------------------------------------------------------ a small x/y plot
function plot({ w = 300, h = 190, logx = false, series = [], curves = [], hlines = [], vlines = [], band = null,
  xlabel = '', ylabel = '', ylim = null }) {
  const L = 44, R = 8, T = 8, B = 30;
  const xs = [], ys = [];
  for (const s of series) for (const p of s.points) { xs.push(p.x); ys.push(p.y, p.y + (p.e || 0), p.y - (p.e || 0)); }
  for (const c of curves) for (const [x, y] of c.points) { xs.push(x); ys.push(y); }
  const fx0 = (v) => (logx ? Math.log10(Math.max(v, 1e-12)) : v);
  const xv = xs.filter((v) => !logx || v > 0).map(fx0);
  let x0 = Math.min(...xv), x1 = Math.max(...xv);
  if (!Number.isFinite(x0)) { x0 = 0; x1 = 1; }
  if (x1 === x0) { x0 -= 1; x1 += 1; }
  let [y0, y1] = ylim || [Math.min(...ys, ...hlines), Math.max(...ys, ...hlines)];
  if (!Number.isFinite(y0)) { y0 = 0; y1 = 1; }
  if (y1 === y0) { y0 -= 1; y1 += 1; }
  const pad = (y1 - y0) * 0.06; y0 -= pad; y1 += pad;
  const X = (v) => L + (fx0(v) - x0) / (x1 - x0) * (w - L - R);
  const Y = (v) => h - B - (v - y0) / (y1 - y0) * (h - T - B);
  let g = `<rect x="${L}" y="${T}" width="${w - L - R}" height="${h - T - B}" class="pf"/>`;
  if (band) g += `<rect x="${X(band[0])}" y="${T}" width="${Math.max(0, X(band[1]) - X(band[0]))}" height="${h - T - B}" class="pband"/>`;
  for (const v of hlines) g += `<line x1="${L}" x2="${w - R}" y1="${Y(v)}" y2="${Y(v)}" class="pref"/>`;
  for (const v of vlines) if (v.x > 0 || !logx) g += `<line x1="${X(v.x)}" x2="${X(v.x)}" y1="${T}" y2="${h - B}" class="pref" stroke="${v.color || '#555'}"><title>${esc(v.title || '')}</title></line>`;
  for (const c of curves) g += `<polyline fill="none" stroke="${c.color || '#333'}" stroke-width="1.3" points="${c.points.filter(([x]) => !logx || x > 0).map(([x, y]) => `${X(x).toFixed(1)},${Y(y).toFixed(1)}`).join(' ')}"/>`;
  for (const s of series) {
    for (const p of s.points) {
      if (logx && p.x <= 0) continue;
      if (p.e) g += `<line x1="${X(p.x)}" x2="${X(p.x)}" y1="${Y(p.y - p.e)}" y2="${Y(p.y + p.e)}" stroke="${s.color || '#333'}"/>`;
      g += `<circle cx="${X(p.x).toFixed(1)}" cy="${Y(p.y).toFixed(1)}" r="${p.r || 2.6}" fill="${p.hollow ? 'white' : (s.color || '#333')}" stroke="${s.color || '#333'}"><title>${esc(p.title || '')}</title></circle>`;
    }
  }
  const tick = (v) => (logx ? `${Number((10 ** v).toPrecision(2))}` : `${Number(v.toPrecision(3))}`);
  for (const f of [0, 0.5, 1]) {
    const v = x0 + f * (x1 - x0);
    g += `<text x="${L + f * (w - L - R)}" y="${h - B + 12}" text-anchor="middle">${tick(v)}</text>`;
    const yv = y0 + pad + f * (y1 - y0 - 2 * pad);
    g += `<text x="${L - 4}" y="${Y(yv) + 3}" text-anchor="end">${Number(yv.toPrecision(3))}</text>`;
  }
  g += `<text x="${(L + w - R) / 2}" y="${h - 3}" text-anchor="middle" class="axl">${esc(xlabel)}</text>`;
  g += `<text x="10" y="${(T + h - B) / 2}" text-anchor="middle" class="axl" transform="rotate(-90 10 ${(T + h - B) / 2})">${esc(ylabel)}</text>`;
  return `<svg class="rc-plot" viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(ylabel)} vs ${esc(xlabel)}">${g}</svg>`;
}

// ------------------------------------------------------------------ plate reader
function plateHeat(card, p) {
  const st = S.get(card);
  const maxW = 560, cell = Math.max(4, Math.min(30, Math.floor(maxW / p.cols)));
  const W = 22 + p.cols * cell, H = 14 + p.rows * cell;
  const vals = p.wells.map((w) => w.value).filter((v) => typeof v === 'number' && v > 0);
  const lo = Math.log10(Math.min(...vals, 1)), hi = Math.log10(Math.max(...vals, 10));
  const col = (v) => {
    if (typeof v !== 'number' || v <= 0) return '#eeeeee';
    const f = Math.max(0, Math.min(1, (Math.log10(v) - lo) / ((hi - lo) || 1)));
    const c = (a, b) => Math.round(a + (b - a) * f);
    return `rgb(${c(247, 8)},${c(251, 48)},${c(255, 107)})`;
  };
  const prop = new Set(p.proposed_outliers || []);
  let g = '';
  if (cell >= 10) {
    for (let c = 1; c <= p.cols; c++) g += `<text x="${22 + (c - 0.5) * cell}" y="10" text-anchor="middle">${c}</text>`;
    p.row_labels.forEach((r, i) => { g += `<text x="10" y="${14 + (i + 0.6) * cell}" text-anchor="middle">${esc(r)}</text>`; });
  }
  for (const w of p.wells) {
    const x = 22 + (w.col - 1) * cell, y = 14 + w.row * cell;
    const ex = st.excl[p.plate].has(w.well);
    g += `<g class="rc-well" data-card="${card}" data-plate="${esc(p.plate)}" data-well="${esc(w.well)}">
      <rect x="${x + 0.5}" y="${y + 0.5}" width="${cell - 1}" height="${cell - 1}" fill="${col(w.value)}" class="role-${esc(w.role || 'none')}"/>
      ${prop.has(w.well) ? `<circle cx="${x + cell - 4}" cy="${y + 4}" r="${Math.max(1.5, cell / 8)}" fill="#D55E00"/>` : ''}
      ${ex ? `<path d="M${x + 2} ${y + 2}L${x + cell - 2} ${y + cell - 2}M${x + cell - 2} ${y + 2}L${x + 2} ${y + cell - 2}" stroke="#c00" stroke-width="1.6"/>` : ''}
      <title>${esc(w.well)} ${esc(w.name || '')} ${w.dose != null ? `${num(w.dose)}` : ''} ${esc(w.role || '')}: ${fmt(w.value)}${(w.flags || []).length ? `\n${esc(w.flags.join('; '))}` : ''}${ex ? '\nexcluded' : ''}</title></g>`;
  }
  return `<svg class="rc-heat" viewBox="0 0 ${W} ${H}" role="img" aria-label="Plate ${esc(p.plate)}: click a well to exclude or include it">${g}</svg>`;
}
function plateCurve(card, c, k, ic50type) {
  const color = PAL[k % PAL.length];
  if (c.kind === 'standard_curve') {
    const logx = Math.min(...c.points.map((p) => p.dose).filter((d) => d > 0)) > 0 && ['4pl', '5pl'].includes(c.model);
    const pts = c.points.map((p) => ({ x: p.dose, y: p.mean, e: p.sd, hollow: p.within_criteria === false, title: `${num(p.dose)} ${c.units}: ${fmt(p.mean)}${p.recovery_pct != null ? `, recovery ${num(p.recovery_pct)}%` : ''}` }));
    return `<div class="rc-curve"><b>${esc(c.plate)}: standard curve</b> <span class="hint">${esc(c.model)}, R² ${fmt(c.r2, 4)}, LLOQ ${fmt(c.lloq)} – ULOQ ${fmt(c.uloq)} ${esc(c.units)}</span>
      ${plot({ logx, series: [{ points: pts, color }], curves: [{ points: c.curve, color }], band: [c.lloq, c.uloq], xlabel: `concentration (${c.units})`, ylabel: c.response })}
      <label>Model <select data-card="${card}" data-model="${esc(c.plate)}">${['auto', 'linear', 'quadratic', '4pl', '5pl'].map((m) => `<option ${m === c.model ? 'selected' : ''}>${m}</option>`).join('')}</select></label>
      <span class="hint">Hollow points back-calculate outside 80–120%.</span></div>`;
  }
  const ic = c.ic50 || {};
  const pts = c.points.map((p) => ({ x: p.dose, y: p.mean, e: p.sd, title: `${num(p.dose)} ${c.units}: ${fmt(p.mean)}% (n ${p.n})` }));
  const vl = [];
  if (typeof ic.relative === 'number') vl.push({ x: ic.relative, color: '#0072B2', title: `relative IC50 ${num(ic.relative)}` });
  if (typeof ic.absolute === 'number') vl.push({ x: ic.absolute, color: '#D55E00', title: `absolute IC50 ${num(ic.absolute)}` });
  const cons = c.constraints || {};
  const box = (k2, fitted) => `<label>${k2} <input type="number" step="any" class="rc-cons" data-card="${card}" data-plate="${esc(c.plate)}" data-compound="${esc(c.name)}" data-param="${k2}"
      data-orig="${cons[k2] ?? ''}" value="${cons[k2] ?? ''}" placeholder="free (${num(fitted)})"></label>`;
  const shown = ic50type === 'absolute' ? ic.absolute : ic.relative;
  return `<div class="rc-curve"><b>${esc(c.name)}</b> <span class="hint">${esc(c.plate)}, IC50 ${typeof shown === 'number' ? `${num(shown)} ${esc(c.units)}` : esc(shown ?? 'n/a')} (${esc(ic50type)}), R² ${fmt(c.r2, 3)}, AUC ${fmt(c.auc, 3)}</span>
    ${plot({ logx: true, series: [{ points: pts, color }], curves: [{ points: c.curve, color }], hlines: [50], vlines: vl, xlabel: `dose (${c.units})`, ylabel: c.response || '% response' })}
    <div class="row rc-cons-row">${box('top', c.top)}${box('bottom', c.bottom)}${box('hill', c.hill)}</div>
    <p class="hint">Blue line: relative IC50 (midpoint); orange: absolute (50% response). Empty box = fitted.</p></div>`;
}
function renderPlate(r, card) {
  const st = { excl: {}, ic50: (r.curves.find((c) => c.ic50) || {}).ic50?.type || 'relative' };
  for (const p of r.plates) st.excl[p.plate] = new Set(p.excluded_wells || []);
  st.orig = Object.fromEntries(Object.entries(st.excl).map(([k, v]) => [k, new Set(v)]));
  S.set(card, st);
  const heats = r.plates.map((p) => `<div class="rc-plate"><b>${esc(p.plate)}</b> <span class="hint">${esc(p.readout || '')} ${esc(p.analysis || '')}, ${p.format}-well
      ${(p.proposed_outliers || []).length ? `, proposed outliers (red dot): ${esc(p.proposed_outliers.join(', '))}` : ''}</span>
      <div class="rc-heat-wrap" data-card="${card}" data-plate="${esc(p.plate)}">${plateHeat(card, p)}</div>
      <p class="hint">Click a well to exclude it (×) or put it back. <span class="rc-excl" data-card="${card}" data-plate="${esc(p.plate)}">${st.excl[p.plate].size ? `Excluded: ${esc([...st.excl[p.plate]].join(', '))}` : ''}</span></p></div>`).join('');
  const hasDR = r.curves.some((c) => c.kind === 'dose_response');
  return `${hasDR ? `<div class="row"><span>IC50 reported:</span>
      ${['relative', 'absolute'].map((v) => `<label><input type="radio" name="ic50-${card}" value="${v}" data-card="${card}" class="rc-ic50" ${v === st.ic50 ? 'checked' : ''}> ${v === 'relative' ? 'relative (curve midpoint)' : 'absolute (50% response)'}</label>`).join('')}</div>` : ''}
    <div class="rc-grid">${heats}</div><div class="rc-grid">${r.curves.map((c, k) => plateCurve(card, c, k, st.ic50)).join('')}</div>`;
}
function collectPlate(r, card, root) {
  const st = S.get(card), out = {};
  const ex = {};
  for (const [p, set] of Object.entries(st.excl)) {
    const a = [...set].sort(), b = [...st.orig[p]].sort();
    if (a.join() !== b.join()) ex[p] = a;
  }
  if (Object.keys(ex).length) out.exclude_wells = ex;
  const cons = {};
  root.querySelectorAll(`.rc-cons[data-card="${card}"]`).forEach((i) => {
    if (String(i.value) === String(i.dataset.orig)) return;
    (cons[i.dataset.compound] ||= {})[i.dataset.param] = i.value === '' ? null : Number(i.value);
  });
  if (Object.keys(cons).length) out.constraints = cons;
  const sel = root.querySelector(`.rc-ic50[data-card="${card}"]:checked`);
  if (sel && sel.value !== st.ic50) out.ic50 = sel.value;
  const model = {};
  root.querySelectorAll(`select[data-card="${card}"][data-model]`).forEach((s) => {
    const c = r.curves.find((x) => x.kind === 'standard_curve' && x.plate === s.dataset.model);
    if (c && s.value !== c.model) model[s.dataset.model] = s.value;
  });
  if (Object.keys(model).length) out.model = model;
  return out;
}

// ------------------------------------------------------------------ qPCR
function renderQpcr(r, card) {
  const excl = new Set(r.wells.filter((w) => w.excluded).map((w) => w.well));
  S.set(card, { excl, orig: new Set(excl), reasons: Object.fromEntries(r.wells.filter((w) => w.excluded).map((w) => [w.well, w.excluded])) });
  const maxSd = r.rep_sd_max ?? 0.3;
  const reps = [...r.replicates].sort((a, b) => (b.proposed_outlier ? 1 : 0) - (a.proposed_outlier ? 1 : 0) || (b.sd || 0) - (a.sd || 0));
  const flagged = new Set(r.wells.filter((w) => (w.flags || []).length).map((w) => w.well));
  const repRow = (x) => `<tr class="${(x.sd || 0) > maxSd ? 'warnrow' : ''}"><td>${esc(x.sample)}</td><td>${esc(x.target)}</td>
      <td>${x.wells.map((w) => `<button type="button" class="rc-chip ${excl.has(w.well) ? 'off' : ''} ${x.proposed_outlier && x.proposed_outlier.well === w.well ? 'prop' : ''} ${flagged.has(w.well) ? 'flag' : ''}"
        data-card="${card}" data-qwell="${esc(w.well)}" title="${esc(w.well)}: Ct ${fmt(w.ct)}${(r.wells.find((q) => q.well === w.well)?.flags || []).length ? `, ${esc(r.wells.find((q) => q.well === w.well).flags.join('; '))}` : ''}">${esc(w.well)} ${fmt(w.ct, 4)}</button>`).join(' ')}</td>
      <td>${fmt(x.mean, 4)}</td><td>${fmt(x.sd, 2)}</td></tr>`;
  const top = reps.filter((x) => x.proposed_outlier || (x.sd || 0) > maxSd || x.wells.some((w) => flagged.has(w.well)));
  const rest = reps.filter((x) => !top.includes(x));
  // melt curves: one overlay per target, flagged wells in orange
  let melt = '';
  if (r.melt && r.melt.curves && r.melt.curves.some((c) => c.temperature)) {
    const byT = {};
    for (const c of r.melt.curves) if (c.temperature) (byT[c.target] ||= []).push(c);
    melt = `<h3>Melt curves</h3><div class="rc-grid">${Object.entries(byT).map(([t, cs]) => `<div class="rc-curve"><b>${esc(t)}</b> <span class="hint">median Tm ${fmt(r.melt.tm_median?.[t], 4)} °C${cs.some((c) => c.flag) ? `, flagged: ${esc(cs.filter((c) => c.flag).map((c) => `${c.well} (${c.flag})`).join('; '))}` : ''}</span>
      ${plot({ curves: cs.map((c) => ({ points: c.temperature.map((x, i) => [x, c.dfdt[i]]), color: c.flag ? '#D55E00' : '#9aa5b1' })), xlabel: 'temperature (°C)', ylabel: '-dF/dT' })}</div>`).join('')}</div>`;
  }
  const rs = r.reference_stability;
  const refs = new Set(r.reference_genes || []);
  const genes = rs ? rs.genes : (r.reference_genes || []);
  const stab = genes.length ? `<h3>Reference genes</h3><table class="review-table"><thead><tr><th>Use</th><th>Gene</th><th>geNorm M</th><th>NormFinder</th></tr></thead><tbody>
      ${(rs?.genorm?.ranking || genes).map((g) => `<tr><td><input type="checkbox" class="rc-ref" data-card="${card}" value="${esc(g)}" ${refs.has(g) ? 'checked' : ''}></td><td>${esc(g)}</td>
        <td>${fmt(rs?.genorm?.M?.[g], 3)}</td><td>${fmt(rs?.normfinder?.stability?.[g], 3)}</td></tr>`).join('')}</tbody></table>
      <p class="hint">${rs ? `Lower is more stable. geNorm recommends ${rs.genorm?.recommended_n ?? 'more genes than measured (no V below ' + (rs.genorm?.cutoff ?? 0.15) + ')'}${rs.normfinder?.best_pair ? `; NormFinder best pair ${esc(rs.normfinder.best_pair.join(' + '))}` : ''}.` : 'Stability is computed with two or more candidate genes.'}</p>` : '';
  const fields = r.options?.calibrator_fields || {};
  const cal = r.calibrator || {};
  const calOpts = Object.entries(fields).flatMap(([f, vs]) => vs.map((v) => [f, v]));
  S.get(card).calOpts = calOpts;
  const calSel = calOpts.length ? `<label>Control group <select class="rc-cal" data-card="${card}">${calOpts.map(([f, v], i) => `<option value="${i}" ${cal.field === f && String(cal.value) === String(v) ? 'selected' : ''}>${esc(f)} = ${esc(v)}</option>`).join('')}</select></label>` : '';
  const eff = r.efficiencies || {};
  const effRow = Object.keys(eff).length ? `<div class="row">${Object.entries(eff).map(([t, e]) => `<label>${esc(t)} efficiency (%) <input type="number" step="any" class="rc-eff" data-card="${card}" data-target="${esc(t)}" data-orig="${e.pct ?? ''}" value="${e.pct ?? ''}" title="${esc(e.source || '')}"></label>`).join('')}</div>` : '';
  const groups = (r.fold_changes?.groups || []).filter((g) => g.fc_ci_low != null || g.p != null);
  const fc = groups.length ? `<h3>Fold changes now</h3><table class="review-table"><thead><tr><th>Target</th><th>Group</th><th>Fold change</th><th>95% CI</th><th>p</th></tr></thead><tbody>
      ${groups.map((g) => `<tr><td>${esc(g.target)}</td><td>${esc(g.group)}</td><td>${fmt(g.fold_change)}</td><td>${fmt(g.fc_ci_low)}–${fmt(g.fc_ci_high)}</td><td>${fmt(g.p, 2)}</td></tr>`).join('')}</tbody></table>` : '';
  return `<h3>Technical replicates</h3><p class="hint">Click a well to exclude it or put it back. Outlined: proposed outlier; orange: a melt flag. Rows above ${maxSd} Ct SD are highlighted.</p>
    <table class="review-table"><thead><tr><th>Sample</th><th>Target</th><th>Wells (Ct)</th><th>Mean</th><th>SD</th></tr></thead><tbody>${top.map(repRow).join('') || '<tr><td colspan="5" class="hint">No replicate set needs attention.</td></tr>'}</tbody></table>
    ${rest.length ? `<details><summary>All other replicate sets (${rest.length})</summary><table class="review-table"><tbody>${rest.map(repRow).join('')}</tbody></table></details>` : ''}
    ${melt}${stab}
    <h3>Normalization</h3><div class="row">${calSel}
      <label>Method <select class="rc-method" data-card="${card}">${(r.options?.methods || ['auto', 'livak', 'pfaffl', 'qbase']).map((m) => `<option ${m === r.method ? 'selected' : ''}>${m}</option>`).join('')}</select></label></div>
    ${effRow}${fc}`;
}
function collectQpcr(r, card, root) {
  const st = S.get(card), out = {};
  const a = [...st.excl].sort(), b = [...st.orig].sort();
  if (a.join() !== b.join()) out.exclude_wells = Object.fromEntries(a.map((w) => [w, st.reasons[w] || 'excluded at review']));
  const refs = [...root.querySelectorAll(`.rc-ref[data-card="${card}"]:checked`)].map((i) => i.value);
  if (refs.length && refs.slice().sort().join() !== (r.reference_genes || []).slice().sort().join()) out.reference_genes = refs;
  const cal = root.querySelector(`.rc-cal[data-card="${card}"]`);
  if (cal) {
    const [field, value] = st.calOpts[Number(cal.value)] || [];
    if (field !== undefined && (!r.calibrator || field !== r.calibrator.field || String(value) !== String(r.calibrator.value))) out.calibrator = { field, value };
  }
  const m = root.querySelector(`.rc-method[data-card="${card}"]`);
  if (m && m.value !== r.method) out.method = m.value;
  const eff = {};
  root.querySelectorAll(`.rc-eff[data-card="${card}"]`).forEach((i) => { if (i.value !== '' && Number(i.value) !== Number(i.dataset.orig)) eff[i.dataset.target] = Number(i.value); });
  if (Object.keys(eff).length) out.efficiencies = eff;
  return out;
}

// ------------------------------------------------------------------ cells (IF / IHC thresholds)
const HW = 520, HH = 150, HL = 24, HR = 24, HT = 12, HB = 22;
function cellsHist(card, m, k) {
  const h = m.hist, st = S.get(card).m[m.marker];
  const xs = (lv) => HL + (lv - h.lo) / (h.hi - h.lo) * (HW - HL - HR);
  const samples = Object.keys(h.samples);
  // coarser bins when there are few cells per bin; all samples pooled (filled), each sample a line when <= 6
  const total = samples.reduce((a, s) => a + h.samples[s].counts.reduce((x, y) => x + y, 0), 0);
  const kb = Math.max(1, Math.min(6, Math.round(h.bins / Math.max(20, Math.min(h.bins, total / 40)))));
  const rebin = (c) => { const o = []; for (let j = 0; j < c.length; j += kb) o.push(c.slice(j, j + kb).reduce((a, b) => a + b, 0)); return o; };
  const nb = Math.ceil(h.bins / kb), xc = (j) => xs(h.lo + (j + 0.5) * kb * (h.hi - h.lo) / h.bins);
  const pooled = rebin(samples.reduce((acc, s) => acc.map((v, j) => v + (h.samples[s].counts[j] || 0)), new Array(h.bins).fill(0)));
  const pmx = Math.max(1, ...pooled);
  const yv = (v, mx) => (HH - HB - v / mx * (HH - HT - HB)).toFixed(1);
  let lines = `<polygon class="rc-pool" points="${xc(0).toFixed(1)},${HH - HB} ${pooled.map((v, j) => `${xc(j).toFixed(1)},${yv(v, pmx)}`).join(' ')} ${xc(nb - 1).toFixed(1)},${HH - HB}"/>`;
  if (samples.length <= 6) {
    lines += samples.map((s, i) => {
      const c = rebin(h.samples[s].counts), mx = Math.max(1, ...c);
      return `<polyline fill="none" stroke="${PAL[i % PAL.length]}" stroke-width="1.2" points="${c.map((v, j) => `${xc(j).toFixed(1)},${yv(v, mx)}`).join(' ')}"/>`;
    }).join('');
  }
  const thr = st.value > 0 ? Math.log10(st.value) : h.lo;
  const x = xs(Math.min(h.hi, Math.max(h.lo, thr)));
  const ticks = [0, 0.5, 1].map((f) => { const lv = h.lo + f * (h.hi - h.lo); return `<text x="${xs(lv)}" y="${HH - 6}" text-anchor="middle">${Number((10 ** lv).toPrecision(2))}</text>`; }).join('');
  return `<svg class="rc-hist" viewBox="0 0 ${HW} ${HH}" data-card="${card}" data-marker="${esc(m.marker)}" role="img" aria-label="${esc(m.marker)}: drag the threshold">
    <line x1="${HL}" x2="${HW - HR}" y1="${HH - HB}" y2="${HH - HB}" stroke="currentColor" stroke-opacity=".4"/>${lines}${ticks}
    <g class="rc-cut" data-card="${card}" data-marker="${esc(m.marker)}"><line x1="${x}" x2="${x}" y1="${HT - 6}" y2="${HH - HB}" stroke="#c00" stroke-width="2" stroke-dasharray="4 3"/>
      <line x1="${x}" x2="${x}" y1="${HT}" y2="${HH - HB}" stroke="transparent" stroke-width="12"/><rect x="${x - 6}" y="${HT - 12}" width="12" height="12" rx="3" fill="#c00"/></g></svg>`;
}
function pctAbove(h, s, value) {
  const d = h.samples[s]; if (!d) return null;
  const lv = value > 0 ? Math.log10(value) : -Infinity, w = (h.hi - h.lo) / h.bins;
  let above = d.above;
  d.counts.forEach((c, j) => { const a = h.lo + j * w, b = a + w; above += lv <= a ? c : lv >= b ? 0 : c * (b - lv) / w; });
  return 100 * above / Math.max(1, d.n);
}
function renderCells(r, card, fileUrl) {
  const st = { m: {}, excl: new Set(r.images.filter((i) => i.excluded).map((i) => i.image)) };
  st.origExcl = new Set(st.excl);
  for (const m of r.markers) {
    const vals = Object.values(m.thresholds?.per_sample || {}).flat().filter((v) => typeof v === 'number');
    st.m[m.marker] = { value: vals.length ? vals[Math.floor(vals.length / 2)] : 10 ** ((m.hist.lo + m.hist.hi) / 2), moved: false, orig: vals[0] };
  }
  S.set(card, st);
  const markers = r.markers.map((m, k) => {
    const samples = Object.keys(m.hist.samples);
    const rows = samples.map((s, i) => `<tr><td>${samples.length <= 6 ? `<span class="sw sw${i % 8}"></span>` : ''}${esc(s)}</td><td>${fmt(m.thresholds?.per_sample?.[s])}</td>
        <td><input type="number" step="any" class="rc-sthr" data-card="${card}" data-marker="${esc(m.marker)}" data-sample="${esc(s)}" placeholder="same as all"></td>
        <td class="rc-pct" data-card="${card}" data-marker="${esc(m.marker)}" data-sample="${esc(s)}">${fmt(m.pct_positive?.[s], 3)}%</td><td>${m.cells?.[s] ?? ''}</td></tr>`).join('');
    const ex = (m.examples || []).map((e) => `<figure class="rc-ex"><img src="${esc(fileUrl(e.png))}" alt="${esc(e.image)}"><figcaption>${esc(e.image)}, ${fmt(e.pct_positive, 3)}% positive at ${fmt(e.threshold)}</figcaption></figure>`).join('');
    return `<div class="review-gate"><b>${esc(m.marker)}</b> <span class="hint">${esc(m.kind)}, ${esc(m.compartment || '')} ${esc(m.measure || '')}, rule ${esc(JSON.stringify(m.threshold_rule))}, unit: ${esc(m.unit || '')}</span>
      ${cellsHist(card, m, k)}
      <div class="row"><label>Threshold for all samples <input type="number" step="any" class="rc-thr" data-card="${card}" data-marker="${esc(m.marker)}" value="${num(st.m[m.marker].value, 4)}"></label>
        <span class="hint">Drag the red line (log scale) or type a value; per-sample values below override it.</span></div>
      <table class="review-table"><thead><tr><th>Sample</th><th>Now</th><th>Per-sample threshold</th><th>% positive</th><th>Cells</th></tr></thead><tbody>${rows}</tbody></table>
      ${ex ? `<div class="rc-examples">${ex}</div><p class="hint">Example images at the current threshold: nuclei outlined cyan, positive cells red.</p>` : ''}</div>`;
  }).join('');
  const ff = r.flatfield || {};
  const imgs = r.images.length <= 60 ? `<details><summary>Images (${r.images.length}); tick to exclude</summary><div class="rc-imgs">${r.images.map((i) => `<label><input type="checkbox" class="rc-img" data-card="${card}" value="${esc(i.image)}" ${st.excl.has(i.image) ? 'checked' : ''}> ${esc(i.image)} <span class="hint">${esc(i.sample)}</span></label>`).join('')}</div></details>` : '';
  return `${markers}
    <div class="row"><label><input type="checkbox" class="rc-ff" data-card="${card}" ${ff.applied ? 'checked' : ''}> Illumination (flat-field) correction</label>
      <span class="hint">${esc((ff.batches || []).map((b) => b.applied ? `${b.batch}: applied (field range ${num(b.illumination_range_pct_before_median)}% → ${num(b.illumination_range_pct_after_median)}%)` : `${b.batch}: not applied (${b.why || ''})`).join('; '))}</span></div>${imgs}`;
}
function setCellsThr(root, card, marker, value, r) {
  const st = S.get(card); const m = r.markers.find((x) => x.marker === marker); if (!m) return;
  st.m[marker].value = value; st.m[marker].moved = true;
  const inp = root.querySelector(`.rc-thr[data-card="${card}"][data-marker="${CSS.escape(marker)}"]`);
  if (inp && document.activeElement !== inp) inp.value = num(value, 4);
  const h = m.hist, xs = (lv) => HL + (lv - h.lo) / (h.hi - h.lo) * (HW - HL - HR);
  const x = xs(Math.min(h.hi, Math.max(h.lo, value > 0 ? Math.log10(value) : h.lo)));
  root.querySelectorAll(`.rc-cut[data-card="${card}"][data-marker="${CSS.escape(marker)}"]`).forEach((g) => {
    g.querySelectorAll('line').forEach((l) => { l.setAttribute('x1', x); l.setAttribute('x2', x); });
    g.querySelector('rect').setAttribute('x', x - 6);
  });
  for (const s of Object.keys(h.samples)) {
    const own = root.querySelector(`.rc-sthr[data-card="${card}"][data-marker="${CSS.escape(marker)}"][data-sample="${CSS.escape(s)}"]`);
    const v = own && own.value !== '' ? Number(own.value) : value;
    const cell = root.querySelector(`.rc-pct[data-card="${card}"][data-marker="${CSS.escape(marker)}"][data-sample="${CSS.escape(s)}"]`);
    const p = pctAbove(h, s, v);
    if (cell && p != null) cell.textContent = `${p.toFixed(1)}% ≈`;
  }
}
function collectCells(r, card, root) {
  const st = S.get(card), out = {}, thr = {};
  for (const m of r.markers) {
    const per = {};
    root.querySelectorAll(`.rc-sthr[data-card="${card}"][data-marker="${CSS.escape(m.marker)}"]`).forEach((i) => { if (i.value !== '') per[i.dataset.sample] = Number(i.value); });
    if (st.m[m.marker].moved) thr[m.marker] = Object.keys(per).length ? Object.fromEntries(Object.keys(m.hist.samples).map((s) => [s, per[s] ?? st.m[m.marker].value])) : st.m[m.marker].value;
    else if (Object.keys(per).length) thr[m.marker] = per;
  }
  if (Object.keys(thr).length) out.thresholds = thr;
  const ex = [...root.querySelectorAll(`.rc-img[data-card="${card}"]:checked`)].map((i) => i.value).filter((n) => !st.origExcl.has(n));
  if (ex.length) out.exclude_images = ex;
  const ff = root.querySelector(`.rc-ff[data-card="${card}"]`);
  if (ff && ff.checked !== !!(r.flatfield || {}).applied) out.flatfield = ff.checked;
  return out;
}

// ------------------------------------------------------------------ western blot
function blotSvg(card, b, fileUrl) {
  const st = S.get(card).b[b.blot];
  const W = b.width_px, H = b.height_px;
  let g = `<image href="${esc(fileUrl(b.image.path))}" x="0" y="0" width="${W}" height="${H}" preserveAspectRatio="none"/>`;
  st.lanes.forEach(([x0, x1], i) => {
    const ex = st.excl.has(i + 1);
    g += `<g class="rc-lane ${ex ? 'off' : ''}"><rect x="${x0}" y="0" width="${x1 - x0}" height="${H}" class="rc-lane-r"/>
      <text x="${(x0 + x1) / 2}" y="${Math.max(10, H * 0.04)}" text-anchor="middle" class="rc-lane-t">${i + 1}</text>
      <line class="rc-edge" data-card="${card}" data-blot="${esc(b.blot)}" data-lane="${i}" data-side="0" x1="${x0}" x2="${x0}" y1="0" y2="${H}"/>
      <line class="rc-edge" data-card="${card}" data-blot="${esc(b.blot)}" data-lane="${i}" data-side="1" x1="${x1}" x2="${x1}" y1="0" y2="${H}"/></g>`;
  });
  for (const [t, bands] of Object.entries(st.bands)) {
    for (const [lane, bx] of Object.entries(bands)) {
      const [x0, y0, x1, y1] = bx, flags = ((b.targets[t] || {}).bands?.[lane] || {}).flags || [];
      g += `<g class="rc-band ${flags.includes('saturated') ? 'sat' : ''}" data-card="${card}" data-blot="${esc(b.blot)}" data-target="${esc(t)}" data-lane="${esc(lane)}">
        <rect class="rc-band-r" x="${x0}" y="${y0}" width="${x1 - x0}" height="${y1 - y0}"><title>${esc(t)} lane ${esc(lane)}${flags.length ? `: ${esc(flags.join(', '))}` : ''}</title></rect>
        <rect class="rc-band-h" x="${x1 - 4}" y="${y1 - 4}" width="7" height="7"/></g>`;
    }
  }
  const scale = Math.min(1, 640 / W);
  return `<svg class="rc-blot" viewBox="0 0 ${W} ${H}" width="${Math.round(W * scale * 1.4)}" data-card="${card}" data-blot="${esc(b.blot)}" role="img" aria-label="Blot ${esc(b.blot)}: drag lane edges and band boxes">${g}</svg>`;
}
function renderBlot(r, card, fileUrl) {
  const st = { b: {} };
  for (const b of r.blots) {
    const bands = {};
    for (const [t, tv] of Object.entries(b.targets || {})) for (const [lane, v] of Object.entries(tv.bands || {})) if (v.box) (bands[t] ||= {})[lane] = [...v.box];
    st.b[b.blot] = { lanes: b.lanes.map((l) => [l.x0, l.x1]), origLanes: JSON.stringify(b.lanes.map((l) => [l.x0, l.x1])), bands,
      origBands: JSON.parse(JSON.stringify(bands)), excl: new Set(b.lanes.filter((l) => l.excluded).map((l) => l.lane)), origExcl: new Set(b.lanes.filter((l) => l.excluded).map((l) => l.lane)) };
  }
  S.set(card, st);
  const blots = r.blots.map((b) => {
    const t0 = Object.values(b.targets || {})[0] || {};
    const bg = t0.background || (b.total_protein || {}).background || {};
    const rows = Object.entries(b.targets || {}).map(([t, tv]) => `<tr><td>${esc(t)}</td>${b.lanes.map((l) => { const v = tv.bands?.[l.lane]; return `<td class="${v && v.status !== 'ok' ? 'unhandled' : ''}">${v ? fmt(v.net, 3) : ''}</td>`; }).join('')}</tr>`).join('');
    return `<div class="review-gate"><b>${esc(b.blot)}</b> <span class="hint">${esc(b.file || '')}${b.film_like ? ', film (semi-quantitative)' : ''}${(b.flags || []).length ? `, ${esc(b.flags.join(', '))}` : ''}</span>
      <div class="rc-blot-wrap" data-card="${card}" data-blot="${esc(b.blot)}">${blotSvg(card, b, fileUrl)}</div>
      <p class="hint">Drag a lane edge; drag a band box to move it, its corner to resize. Red boxes are saturated.</p>
      <div class="row"><span>Exclude lanes:</span>${b.lanes.map((l) => `<label><input type="checkbox" class="rc-wbex" data-card="${card}" data-blot="${esc(b.blot)}" value="${l.lane}" ${l.excluded ? 'checked' : ''}> ${l.lane}${l.label ? ` ${esc(l.label)}` : ''}</label>`).join('')}</div>
      ${Object.keys(b.targets || {}).length ? `<div class="row"><label>Background <select class="rc-bg" data-card="${card}" data-blot="${esc(b.blot)}" data-orig="${esc(bg.method || '')}">${['rolling_ball', 'linear', 'border_median', 'none'].map((m) => `<option ${m === bg.method ? 'selected' : ''}>${m}</option>`).join('')}</select></label>
        <label>Border sides <select class="rc-bgs" data-card="${card}" data-blot="${esc(b.blot)}">${['top_bottom', 'left_right', 'all'].map((m) => `<option ${m === bg.border_segments ? 'selected' : ''}>${m}</option>`).join('')}</select></label></div>
      <table class="review-table"><thead><tr><th>Net signal</th>${b.lanes.map((l) => `<th>${l.lane}</th>`).join('')}</tr></thead><tbody>${rows}</tbody></table>` : ''}
      ${b.total_protein ? `<p class="hint">Total protein for ${esc(b.total_protein.target_blot)}; lanes registered with offset ${fmt(b.total_protein.registration?.dx)} px.</p>` : ''}</div>`;
  }).join('');
  const norm = (r.normalized || []).map((n) => `<tr><td>${esc(n.target)}</td><td>${esc(n.loading)}</td>${Object.entries(n.lanes).map(([l, v]) => `<td title="lane ${esc(l)}">${v.normalized != null ? fmt(v.normalized) : `<span class="unhandled">${esc(v.status)}</span>`}</td>`).join('')}</tr>`).join('');
  return blots + (norm ? `<h3>Normalized now</h3><table class="review-table"><tbody>${norm}</tbody></table>` : '');
}
function collectBlot(r, card, root) {
  const st = S.get(card), out = {}, lanes = {}, bands = {}, ex = {}, bg = {};
  for (const b of r.blots) {
    const s = st.b[b.blot];
    if (JSON.stringify(s.lanes.map(([a, c]) => [Math.round(a), Math.round(c)])) !== s.origLanes) lanes[b.blot] = s.lanes.map(([a, c]) => [Math.round(a), Math.round(c)]);
    for (const [t, bs] of Object.entries(s.bands)) for (const [lane, bx] of Object.entries(bs)) {
      if (JSON.stringify(bx.map(Math.round)) !== JSON.stringify((s.origBands[t] || {})[lane])) ((bands[b.blot] ||= {})[t] ||= {})[lane] = bx.map(Math.round);
    }
    const now = [...root.querySelectorAll(`.rc-wbex[data-card="${card}"][data-blot="${CSS.escape(b.blot)}"]:checked`)].map((i) => Number(i.value));
    const add = now.filter((l) => !s.origExcl.has(l));
    if (add.length) ex[b.blot] = add;
    const sel = root.querySelector(`.rc-bg[data-card="${card}"][data-blot="${CSS.escape(b.blot)}"]`);
    const segs = root.querySelector(`.rc-bgs[data-card="${card}"][data-blot="${CSS.escape(b.blot)}"]`);
    if (sel && (sel.value !== sel.dataset.orig || (sel.value === 'border_median' && segs))) {
      const t0 = Object.values(b.targets || {})[0] || {};
      const cur = t0.background || {};
      if (sel.value !== cur.method || (sel.value === 'border_median' && segs.value !== cur.border_segments)) {
        bg[b.blot] = { method: sel.value, ...(sel.value === 'border_median' ? { border_px: cur.border_px || 3, border_segments: segs.value } : {}) };
      }
    }
  }
  if (Object.keys(lanes).length) out.lanes = lanes;
  if (Object.keys(bands).length) out.bands = bands;
  if (Object.keys(ex).length) out.exclude_lanes = ex;
  if (Object.keys(bg).length) out.background = bg;
  return out;
}

// ------------------------------------------------------------------ public
export function renderCard(r, fileUrl) {
  const card = cid(r);
  if (r.kind === 'calcium') return `<div class="rc-card" data-card="${card}" data-kind="calcium">${renderCalcium(r, card, fileUrl)}</div>`;
  const body = r.kind === 'plate' ? renderPlate(r, card) : r.kind === 'qpcr' ? renderQpcr(r, card)
    : r.kind === 'cells' ? renderCells(r, card, fileUrl) : r.kind === 'blot' ? renderBlot(r, card, fileUrl)
      : r.kind === 'multiplex' ? renderMultiplex(r, card)
      : r.kind === 'gel' ? renderGel(r, card, fileUrl)
        : r.kind === 'survival' ? renderSurvival(r, card)
          : r.kind === 'omics' ? renderOmics(r, card) : '';      // bulk RNA-seq / proteomics
  if (r.kind === 'multiplex') S.set(card, {});
  return `<div class="rc-card" data-card="${card}" data-kind="${esc(r.kind)}">${body}</div>`;
}
export function collectCard(r, root) {
  const card = cid(r);
  if (r.kind === 'omics') return collectOmics(r, card, root);
  if (r.kind === 'gel') return collectGel(r, card);
  if (r.kind === 'survival') return collectSurvival(r, card, root);   // reads its inputs, no card state
  if (r.kind === 'calcium') return collectCalcium(r, card, root);
  if (!S.has(card)) return {};
  return r.kind === 'plate' ? collectPlate(r, card, root) : r.kind === 'qpcr' ? collectQpcr(r, card, root)
    : r.kind === 'cells' ? collectCells(r, card, root) : r.kind === 'blot' ? collectBlot(r, card, root)
      : r.kind === 'multiplex' ? collectMultiplex(r, card, root) : {};
}

// requests by card id, for the event handlers (set by bindCards)
const REQ = new Map();
let fileUrlOf = (p) => p;
export function bindCards(requests, fileUrl) {
  for (const r of requests) REQ.set(cid(r), r);
  fileUrlOf = fileUrl;
}
const reqOf = (card) => REQ.get(card);
bindGel(reqOf);
let drag = null;
document.addEventListener('click', (e) => {
  const w = e.target.closest('.rc-well');
  if (w) {
    const st = S.get(w.dataset.card), r = reqOf(w.dataset.card); if (!st || !r) return;
    const set = st.excl[w.dataset.plate];
    set.has(w.dataset.well) ? set.delete(w.dataset.well) : set.add(w.dataset.well);
    const p = r.plates.find((x) => x.plate === w.dataset.plate);
    const wrap = document.querySelector(`.rc-heat-wrap[data-card="${w.dataset.card}"][data-plate="${CSS.escape(w.dataset.plate)}"]`);
    if (wrap) wrap.innerHTML = plateHeat(w.dataset.card, p);
    const lab = document.querySelector(`.rc-excl[data-card="${w.dataset.card}"][data-plate="${CSS.escape(w.dataset.plate)}"]`);
    if (lab) lab.textContent = set.size ? `Excluded: ${[...set].join(', ')}` : '';
    return;
  }
  const chip = e.target.closest('.rc-chip');
  if (chip) {
    const st = S.get(chip.dataset.card); if (!st) return;
    const well = chip.dataset.qwell;
    st.excl.has(well) ? st.excl.delete(well) : st.excl.add(well);
    document.querySelectorAll(`.rc-chip[data-card="${chip.dataset.card}"][data-qwell="${CSS.escape(well)}"]`).forEach((c) => c.classList.toggle('off', st.excl.has(well)));
  }
});
const svgPt = (svg, e) => { const p = svg.createSVGPoint(); p.x = e.clientX; p.y = e.clientY; return p.matrixTransform(svg.getScreenCTM().inverse()); };
document.addEventListener('pointerdown', (e) => {
  const cut = e.target.closest('.rc-cut');
  const edge = e.target.closest('.rc-edge');
  const band = e.target.closest('.rc-band');
  if (!cut && !edge && !band) return;
  e.preventDefault();
  const svg = e.target.closest('svg');
  if (cut) drag = { kind: 'cut', svg, card: cut.dataset.card, marker: cut.dataset.marker };
  else if (edge) drag = { kind: 'edge', svg, card: edge.dataset.card, blot: edge.dataset.blot, lane: Number(edge.dataset.lane), side: Number(edge.dataset.side) };
  else {
    const p = svgPt(svg, e), st = S.get(band.dataset.card).b[band.dataset.blot];
    const bx = st.bands[band.dataset.target][band.dataset.lane];
    drag = { kind: e.target.classList.contains('rc-band-h') ? 'resize' : 'move', svg, card: band.dataset.card, blot: band.dataset.blot, target: band.dataset.target, lane: band.dataset.lane, start: p, box0: [...bx] };
  }
  svg.setPointerCapture?.(e.pointerId);
});
document.addEventListener('pointermove', (e) => {
  if (!drag) return;
  const r = reqOf(drag.card); if (!r) return;
  if (drag.kind === 'cut') {
    const m = r.markers.find((x) => x.marker === drag.marker), h = m.hist;
    const box = drag.svg.getBoundingClientRect();
    const x = (e.clientX - box.left) / box.width * HW;
    const lv = h.lo + (x - HL) / (HW - HL - HR) * (h.hi - h.lo);
    setCellsThr(document, drag.card, drag.marker, 10 ** Math.min(h.hi, Math.max(h.lo, lv)), r);
    return;
  }
  const b = r.blots.find((x) => x.blot === drag.blot), st = S.get(drag.card).b[drag.blot];
  const p = svgPt(drag.svg, e);
  if (drag.kind === 'edge') {
    const ln = st.lanes[drag.lane];
    ln[drag.side] = Math.max(0, Math.min(b.width_px, p.x));
    if (ln[1] - ln[0] < 3) ln[drag.side] = ln[1 - drag.side] + (drag.side ? 3 : -3);
  } else {
    const bx = st.bands[drag.target][drag.lane], dx = p.x - drag.start.x, dy = p.y - drag.start.y, b0 = drag.box0;
    if (drag.kind === 'move') { bx[0] = b0[0] + dx; bx[2] = b0[2] + dx; bx[1] = b0[1] + dy; bx[3] = b0[3] + dy; } else { bx[2] = Math.max(b0[0] + 3, b0[2] + dx); bx[3] = Math.max(b0[1] + 3, b0[3] + dy); }
  }
  const wrap = document.querySelector(`.rc-blot-wrap[data-card="${drag.card}"][data-blot="${CSS.escape(drag.blot)}"]`);
  if (wrap) { const svg = blotSvg(drag.card, b, fileUrlOf); wrap.innerHTML = svg; drag.svg = wrap.querySelector('svg'); }
});
document.addEventListener('pointerup', () => { drag = null; });
document.addEventListener('input', (e) => {
  const i = e.target;
  if (!i.matches) return;
  if (i.matches('.rc-thr') && i.value !== '') setCellsThr(document, i.dataset.card, i.dataset.marker, Number(i.value), reqOf(i.dataset.card));
  if (i.matches('.rc-sthr')) {
    const st = S.get(i.dataset.card);
    if (st) { const keep = st.m[i.dataset.marker].moved; setCellsThr(document, i.dataset.card, i.dataset.marker, st.m[i.dataset.marker].value, reqOf(i.dataset.card)); st.m[i.dataset.marker].moved = keep; }
  }
  if (i.matches('.rc-wbex')) {
    const st = S.get(i.dataset.card); if (!st) return;
    const s = st.b[i.dataset.blot], l = Number(i.value);
    i.checked ? s.excl.add(l) : s.excl.delete(l);
    const r = reqOf(i.dataset.card), b = r.blots.find((x) => x.blot === i.dataset.blot);
    const wrap = document.querySelector(`.rc-blot-wrap[data-card="${i.dataset.card}"][data-blot="${CSS.escape(i.dataset.blot)}"]`);
    if (wrap) wrap.innerHTML = blotSvg(i.dataset.card, b, fileUrlOf);
  }
});
