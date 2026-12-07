// The review card of bulk RNA-seq and proteomics (kind "omics", tools_omics_review.py): the design (each sample's
// group, covariates and QC), a PCA, the contrasts with their numbers of hits, and the outlier decision. The scientist
// ticks samples to exclude, changes contrasts, covariates or the method; collectOmics returns only what changed, as
// the answer review_omics expects. Plain SVG with attributes, no inline styles (the app runs under a strict CSP).

const PAL = ['#0072B2', '#E69F00', '#009E73', '#CC79A7', '#56B4E9', '#D55E00', '#7A5BA6', '#6C757D'];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmtInt = (v) => (typeof v === 'number' && Number.isFinite(v) ? Math.round(v).toLocaleString('en-US') : '');
const fmt3 = (v) => (typeof v === 'number' && Number.isFinite(v) ? String(Number(v.toPrecision(3))) : '');
const METHODS = { voom: 'limma-voom', trend: 'limma-trend', nb_glm: 'negative-binomial GLM' };

function groupIndex(r) {
  const idx = {};
  (r.levels || []).forEach((g, i) => { idx[g] = i % PAL.length; });
  return idx;
}

function pca(r) {
  const pts = (r.samples || []).filter((s) => Number.isFinite(s.pc1) && Number.isFinite(s.pc2));
  if (pts.length < 2) return '';
  const w = 340, h = 230, L = 40, R = 10, T = 10, B = 32;
  const xs = pts.map((p) => p.pc1), ys = pts.map((p) => p.pc2);
  let x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const px = (x1 - x0) * 0.12 || 1, py = (y1 - y0) * 0.12 || 1;
  x0 -= px; x1 += px; y0 -= py; y1 += py;
  const X = (v) => L + (v - x0) / (x1 - x0) * (w - L - R);
  const Y = (v) => h - B - (v - y0) / (y1 - y0) * (h - T - B);
  const gi = groupIndex(r);
  const pct = r.pc_pct || [];
  let g = `<rect x="${L}" y="${T}" width="${w - L - R}" height="${h - T - B}" class="pf"/>`;
  for (const p of pts) {
    const col = p.group in gi ? PAL[gi[p.group]] : '#999';
    const cx = X(p.pc1).toFixed(1), cy = Y(p.pc2).toFixed(1);
    if (p.outlier) g += `<circle cx="${cx}" cy="${cy}" r="8" fill="none" stroke="#D55E00" stroke-width="1.5"/>`;
    g += `<circle class="om-pt${p.excluded ? ' off' : ''}" data-sample="${esc(p.sample)}" cx="${cx}" cy="${cy}" r="4.5" fill="${col}" stroke="#fff" stroke-width="1"><title>${esc(p.sample)} (${esc(p.group || 'no group')})</title></circle>`;
    g += `<text x="${(X(p.pc1) + 6).toFixed(1)}" y="${(Y(p.pc2) - 5).toFixed(1)}" class="om-lab">${esc(p.sample)}</text>`;
  }
  g += `<text x="${(L + w - R) / 2}" y="${h - 6}" text-anchor="middle" class="axl">PC1${pct[0] != null ? ` (${Math.round(pct[0])}%)` : ''}</text>`;
  g += `<text x="12" y="${(T + h - B) / 2}" text-anchor="middle" transform="rotate(-90 12 ${(T + h - B) / 2})" class="axl">PC2${pct[1] != null ? ` (${Math.round(pct[1])}%)` : ''}</text>`;
  return `<svg class="rc-plot om-pca" viewBox="0 0 ${w} ${h}" role="img" aria-label="PCA of the samples">${g}</svg>`;
}

function legend(r) {
  const gi = groupIndex(r);
  return `<div class="rc-imgs">${(r.levels || []).map((g) => `<span><span class="sw sw${gi[g]}"></span>${esc(g)}</span>`).join('')}
    ${(r.outliers || []).length ? '<span><span class="om-ring"></span>QC outlier</span>' : ''}</div>`;
}

function sampleTable(r, card) {
  const covs = r.covariates || [];
  const bulk = r.assay === 'bulkrna';
  const head = `<th>Exclude</th><th>Sample</th><th>${esc(r.group_field || 'group')}</th>${covs.map((c) => `<th>${esc(c)}</th>`).join('')}
    <th>${bulk ? 'Reads' : 'Proteins'}</th>${bulk ? '' : '<th>Missing</th>'}<th>Median r</th><th>QC</th>${bulk ? '<th>Sex (sheet / expression)</th>' : ''}`;
  const rows = (r.samples || []).map((s) => {
    const qc = [s.outlier ? '<span class="tag warn">outlier</span>' : ''].join('');
    const sexBad = s.sex_sheet && s.sex_inferred && s.sex_inferred !== 'unclear' && s.sex_sheet !== s.sex_inferred;
    return `<tr class="${s.outlier || sexBad ? 'warnrow' : ''}">
      <td><input type="checkbox" class="om-ex" data-card="${card}" data-sample="${esc(s.sample)}" data-orig="${s.excluded ? 1 : 0}" ${s.excluded ? 'checked' : ''} aria-label="Exclude ${esc(s.sample)}"></td>
      <td>${esc(s.sample)}</td><td>${esc(s.group ?? '—')}</td>${covs.map((c) => `<td>${esc((s.fields || {})[c] ?? '')}</td>`).join('')}
      <td>${bulk ? fmtInt(s.library_size) : fmtInt(s.n_ids)}</td>${bulk ? '' : `<td>${fmt3(s.missing_pct)}${s.missing_pct != null ? '%' : ''}</td>`}
      <td>${fmt3(s.median_correlation)}</td><td>${qc}</td>
      ${bulk ? `<td>${s.sex_sheet ? `${esc(s.sex_sheet)} / ${esc(s.sex_inferred || '')}${sexBad ? ' <span class="tag warn">mismatch</span>' : ''}` : '<span class="hint">not given</span>'}</td>` : ''}</tr>`;
  }).join('');
  return `<table class="review-table om-samples"><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table>`;
}

function contrastBlock(r, card) {
  const levels = r.levels || [];
  const rows = (r.contrasts || []).map((c, i) => `<label class="om-con"><input type="checkbox" class="om-c" data-card="${card}" data-b="${esc(c.b)}" data-a="${esc(c.a)}" checked>
      <b>${esc(c.b)}</b> vs ${esc(c.a)} <span class="hint">${c.tested ? `${fmtInt(c.n_sig)} at FDR < ${esc(r.fdr ?? 0.05)}` : esc(c.reason || 'not tested')}</span></label>`).join('');
  const opts = levels.map((g) => `<option value="${esc(g)}">${esc(g)}</option>`).join('');
  return `<div class="om-cons">${rows}
    <div class="om-add">Add a contrast <select class="om-nb" data-card="${card}" aria-label="New contrast: group"><option value="">—</option>${opts}</select> vs
      <select class="om-na" data-card="${card}" aria-label="New contrast: reference"><option value="">—</option>${opts}</select></div></div>`;
}

function optionsBlock(r, card) {
  const covs = new Set(r.covariates || []);
  const fields = (r.fields || []).filter((f) => f !== r.group_field && !/^(sample|sex)$/i.test(f));
  const cov = fields.length ? `<div class="om-covs">Covariates in the model: ${fields.map((f) => `<label><input type="checkbox" class="om-cov" data-card="${card}" data-field="${esc(f)}" data-orig="${covs.has(f) ? 1 : 0}" ${covs.has(f) ? 'checked' : ''}> ${esc(f)}</label>`).join(' ')}</div>` : '';
  const meth = r.assay === 'bulkrna' ? `<div>Method <select class="om-method" data-card="${card}" data-orig="${esc(r.method || 'voom')}" aria-label="DE method">
      ${Object.entries(METHODS).map(([k, v]) => `<option value="${k}" ${k === (r.method || 'voom') ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></div>`
    : `<div class="hint">limma-trend; imputation: ${esc(r.imputation || 'none')}; normalization: ${esc(r.normalization || 'auto')}</div>`;
  const loo = (r.leave_out || []).map((x) => `<li>Without ${esc(x.sample)}: ${fmtInt(x.n_sig_without)} hits (with it: ${fmtInt(x.n_sig_with)}; overlap ${Math.round((x.jaccard || 0) * 100)}%)</li>`).join('');
  return `${cov}${meth}${loo ? `<ul class="om-loo">${loo}</ul>` : ''}`;
}

export function renderOmics(r, card) {
  const what = r.assay === 'bulkrna' ? 'Bulk RNA-seq' : 'Proteomics';
  return `<p class="hint">${esc(what)}, design ~ ${esc(r.group_field || 'group')}${(r.covariates || []).length ? ` + ${esc(r.covariates.join(' + '))}` : ''}</p>
    <div class="rc-grid"><div>${pca(r)}${legend(r)}</div><div><h3>Contrasts</h3>${contrastBlock(r, card)}<h3>Model</h3>${optionsBlock(r, card)}</div></div>
    <h3>Samples</h3>${sampleTable(r, card)}`;
}

export function collectOmics(r, card, root) {
  const q = (sel) => [...(root || document).querySelectorAll(`${sel}[data-card="${card}"]`)];
  const out = {};
  const ex = q('.om-ex');
  const exclude = ex.filter((i) => i.checked && i.dataset.orig !== '1').map((i) => i.dataset.sample);
  const include = ex.filter((i) => !i.checked && i.dataset.orig === '1').map((i) => i.dataset.sample);
  if (exclude.length) out.exclude = exclude;
  if (include.length) out.include = include;
  const kept = q('.om-c').filter((i) => i.checked).map((i) => [i.dataset.b, i.dataset.a]);
  const nb = q('.om-nb')[0], na = q('.om-na')[0];
  const added = nb && na && nb.value && na.value && nb.value !== na.value ? [[nb.value, na.value]] : [];
  if (added.length || kept.length !== (r.contrasts || []).length) {
    const all = [...kept, ...added.filter(([b, a]) => !kept.some(([kb, ka]) => kb === b && ka === a))];
    if (all.length) out.contrasts = all;
  }
  const cv = q('.om-cov');
  if (cv.some((i) => (i.checked ? '1' : '0') !== i.dataset.orig)) out.covariates = cv.filter((i) => i.checked).map((i) => i.dataset.field);
  const m = q('.om-method')[0];
  if (m && m.value !== m.dataset.orig) out.method = m.value;
  if (Object.keys(out).length) out.assay = r.assay;
  return out;
}
