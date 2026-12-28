// The survival review card (tools_survival.review_survival): how events and censoring were read, before anything
// is analysed. Shows the event column and each of its values as event or censored, the reasons for removal with how
// they were coded, events per group (and at the last follow-up time, where a backwards coding shows), a small
// Kaplan-Meier preview, the volume formula and the weight-loss limit. collectSurvival returns only what the scientist
// changed: {invert_event, event_values, censor_values, reasons: {reason: 'event'|'censored'}, volume_formula,
// weight_loss_limit_pct}. Plain SVG and attributes, no inline styles (the app runs under a strict CSP).

const PAL = ['#0072B2', '#E69F00', '#009E73', '#CC79A7', '#56B4E9', '#D55E00', '#7A5BA6', '#6C757D'];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmt = (v) => (v === null || v === undefined || Number.isNaN(Number(v)) ? '—' : String(Number(Number(v).toPrecision(4))));

function kmPreview(groups) {
  const curves = groups.filter((g) => (g.curve || []).length);
  if (!curves.length) return '';
  const w = 320, h = 190, L = 40, R = 8, T = 8, B = 30;
  const tmax = Math.max(1, ...curves.flatMap((g) => g.curve.map((p) => p[0] || 0)));
  const X = (t) => L + (t / tmax) * (w - L - R);
  const Y = (s) => h - B - s * (h - T - B);
  let g = `<rect x="${L}" y="${T}" width="${w - L - R}" height="${h - T - B}" class="pf"/>`;
  curves.forEach((c, k) => {
    let d = '';
    c.curve.forEach(([t, s], i) => {
      d += i ? ` H${X(t).toFixed(1)} V${Y(s).toFixed(1)}` : `M${X(t).toFixed(1)} ${Y(s).toFixed(1)}`;
    });
    g += `<path d="${d}" fill="none" stroke="${PAL[k % PAL.length]}" stroke-width="1.5"><title>${esc(c.group)}</title></path>`;
    g += `<text x="${w - R - 4}" y="${T + 12 + 11 * k}" text-anchor="end" fill="${PAL[k % PAL.length]}">${esc(c.group)}</text>`;
  });
  for (const f of [0, 0.5, 1]) {
    g += `<text x="${L + f * (w - L - R)}" y="${h - B + 12}" text-anchor="middle">${fmt(f * tmax)}</text>`;
    g += `<text x="${L - 4}" y="${Y(f) + 3}" text-anchor="end">${f}</text>`;
  }
  g += `<text x="${(L + w - R) / 2}" y="${h - 3}" text-anchor="middle" class="axl">time</text>`;
  g += `<text x="10" y="${(T + h - B) / 2}" text-anchor="middle" class="axl" transform="rotate(-90 10 ${(T + h - B) / 2})">survival</text>`;
  return `<svg class="rc-plot sv-km" viewBox="0 0 ${w} ${h}" role="img" aria-label="Kaplan-Meier preview with the current coding">${g}</svg>`;
}

const choice = (cls, data, value) => `<select class="${cls}" ${data} aria-label="event or censored">
  <option value="event" ${value === 'event' ? 'selected' : ''}>event</option>
  <option value="censored" ${value !== 'event' ? 'selected' : ''}>censored</option></select>`;

export function renderSurvival(r, card) {
  const c = r.coding || {};
  const evs = new Set((c.event_values || []).map(String));
  const counts = c.counts || {};
  const values = Object.keys(counts).length ? Object.keys(counts) : [...(c.event_values || []), ...(c.censor_values || [])].map(String);
  const coding = c.column && ['event', 'censor'].includes(c.role) ? `
    <h3>Event column: ${esc(c.column)}</h3>
    <p class="hint">Read as ${esc(c.rule || '')}. Each value of the column:</p>
    <table class="review-table sv-values"><thead><tr><th>Value</th><th>Rows</th><th>Counts as</th></tr></thead><tbody>
      ${values.map((v) => `<tr><td>${esc(v === '' ? '(empty)' : v)}</td><td>${esc(counts[v] ?? '')}</td>
        <td>${choice('sv-val', `data-card="${card}" data-value="${esc(v)}" data-orig="${evs.has(String(v)) ? 'event' : 'censored'}"`, evs.has(String(v)) ? 'event' : 'censored')}</td></tr>`).join('')}
    </tbody></table>` : `<h3>Events</h3><p class="hint">${esc(c.rule || 'No event column: events come from the reasons for removal.')}</p>`;
  const invert = `<label class="row sv-invert"><input type="checkbox" class="sv-inv" data-card="${card}" data-orig="${c.inverted ? '1' : ''}" ${c.inverted ? 'checked' : ''}>
    The file codes the other way round (1 = censored): invert the event indicator</label>`;
  const reasons = (r.reasons || []).length ? `
    <h3>Reasons for removal</h3>
    <p class="hint">How each reason was coded in the data, and what it should count as (the endpoint definition: e.g. a humane endpoint is an event, end of study or an accidental death is censored).</p>
    <table class="review-table sv-reasons"><thead><tr><th>Reason</th><th>Animals</th><th>Coded event</th><th>Coded censored</th><th>Counts as</th></tr></thead><tbody>
      ${r.reasons.map((x) => {
        const cur = x.coded_event >= x.coded_censored ? 'event' : 'censored';
        const clash = x.suggested !== 'unclear' && x.suggested !== cur;
        return `<tr class="${clash ? 'sv-clash' : ''}"><td>${esc(x.reason)}${clash ? ` <span class="tag warn" title="the words suggest ${esc(x.suggested)}">check</span>` : ''}</td>
          <td>${esc(x.animals)}</td><td>${esc(x.coded_event)}</td><td>${esc(x.coded_censored)}</td>
          <td>${choice('sv-reason', `data-card="${card}" data-reason="${esc(x.reason)}" data-orig="${cur}"`, cur)}</td></tr>`;
      }).join('')}</tbody></table>` : '';
  const groups = `
    <h3>Per group</h3>
    <div class="rc-grid"><table class="review-table sv-groups"><thead><tr><th>Group</th><th>Animals</th><th>Events</th><th>Censored</th><th>Events at the last time</th><th>Median</th></tr></thead><tbody>
      ${(r.groups || []).map((g) => `<tr><td>${esc(g.group)}</td><td>${esc(g.animals)}</td><td>${esc(g.events)}</td><td>${esc(g.censored)}</td>
        <td>${esc(g.events_at_last_time)}${g.events && g.events_at_last_time / g.events >= 0.5 ? ' <span class="tag warn" title="events are expected before the end of follow-up; animals alive at the end are censored">many</span>' : ''}</td>
        <td>${g.median === null || g.median === undefined ? 'not reached' : fmt(g.median)}</td></tr>`).join('')}
    </tbody></table>${kmPreview(r.groups || [])}</div>`;
  const formulas = r.formulas || {};
  const volume = r.has_volume ? `
    <h3>Tumour volume</h3>
    <div class="row"><label>Formula <select class="sv-formula" data-card="${card}" data-orig="${esc(r.volume_formula)}">
      ${Object.entries(formulas).map(([k, v]) => `<option value="${esc(k)}" ${k === r.volume_formula ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></label>
      <label>Weight-loss limit (%) <input type="number" min="5" max="50" step="1" class="sv-wlim" data-card="${card}" data-orig="${esc(r.weight_limit)}" value="${esc(r.weight_limit)}"></label></div>` : '';
  const flags = (r.flags || []).length ? `<h3>Flags</h3><ul class="sv-flags">${r.flags.map((f) => `<li><span class="tag ${f.severity === 'info' ? '' : 'warn'}">${esc(f.code.split('.').pop().replace(/_/g, ' '))}</span> ${esc(f.message)}</li>`).join('')}</ul>` : '';
  return `<div class="sv-card">${flags}${coding}${invert}${reasons}${groups}${volume}</div>`;
}

export function collectSurvival(r, card, root) {
  const q = (sel) => [...(root || document).querySelectorAll(`${sel}[data-card="${card}"]`)];
  const out = {};
  const inv = q('.sv-inv')[0];
  if (inv && inv.checked !== Boolean(inv.dataset.orig)) out.invert_event = inv.checked;
  const vals = q('.sv-val');
  if (vals.some((s) => s.value !== s.dataset.orig)) {
    out.event_values = vals.filter((s) => s.value === 'event').map((s) => s.dataset.value);
    out.censor_values = vals.filter((s) => s.value !== 'event').map((s) => s.dataset.value);
  }
  const rs = q('.sv-reason');
  if (rs.some((s) => s.value !== s.dataset.orig)) out.reasons = Object.fromEntries(rs.map((s) => [s.dataset.reason, s.value]));
  const f = q('.sv-formula')[0];
  if (f && f.value !== f.dataset.orig) out.volume_formula = f.value;
  const w = q('.sv-wlim')[0];
  if (w && w.value !== '' && Number(w.value) !== Number(w.dataset.orig)) out.weight_loss_limit_pct = Number(w.value);
  // several datasets: the change is for this card's dataset only (tools_survival.review_changes)
  if (r && r.dataset && Object.keys(out).length) { out.dataset = r.dataset; out.files = r.files || []; }
  return out;
}
