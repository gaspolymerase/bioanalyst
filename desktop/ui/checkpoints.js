// Review checkpoints on the analysis page (approve, change or reject what the agent did) and the Methods tab.
// Split out of app.js (the shell): it shares the shell's state and helpers through app.js's exports.
import { $, $h, api, fileUrl, state, toast } from './app.js';
import { CARD_KINDS, bindCards, collectCard, renderCard } from './review_cards.js';
import { customReviewCard } from './customstep.js';
import { decideCard } from './whodecides.js';
import { esc } from './lib/dom.js';
import { gate2dBlock, gatePlots, initPolys, polygonChanges } from './gates.js';
import { loadRun, scroller, stageOf } from './runpage.js';
import { packageCard } from './package_card.js';

// ------------------------------------------------------------------ review checkpoints
// The agent stops and shows what it did; the scientist approves, changes or rejects it. The backend
// applies the changes (thresholds, names, labels), so what is entered here is what the analysis uses.
function renderReview(d) {
  const el = $('#run-review');
  const r = d.review;
  if (!r) { if (!['save-workflow', 'gate-editor', 'adjust', 'revise'].includes(el.dataset.rid)) { el.innerHTML = ''; el.dataset.rid = ''; } return; }
  if (['labels_sheet', 'plan'].includes(r.kind)) {   // the two checkpoints live in their own stage (Labeling, Analysis)
    const where = r.kind === 'labels_sheet' ? ['label', 'Labeling', 'confirm the sample labels'] : ['analysis', 'Analysis', 'confirm the analysis plan'];
    el.dataset.rid = '';
    el.innerHTML = stageOf(state.route, d) === where[0] ? '' : `<div class="callout"><span class="bang">!</span><span class="grow">The agent is waiting for you to ${where[2]}.</span>
      <a href="#/run/${encodeURIComponent(d.id)}/${where[0]}">Open ${where[1]}</a></div>`;
    return;
  }
  if (el.dataset.rid === r.id) return;          // keep what the scientist is editing
  el.dataset.rid = r.id;
  if (r.kind === 'custom_step') { el.innerHTML = customReviewCard(r, d.id); return; }   // customstep.js: Accept / Revise / Reject
  if (r.kind === 'package') { el.innerHTML = packageCard(r); return; }                   // package_card.js: Approve / Decline
  if (r.kind === 'decide') { el.innerHTML = decideCard(r, d.id); return; }               // whodecides.js: you decide / confirm
  const note = r.note ? `<p class="review-note">The agent: “${esc(r.note)}”</p>` : '';
  let body = '';
  if (r.kind === 'gates') {
    state.gateData = r.gates; initPolys(r.gates);
    body = r.gates.map((g) => {
      if (g.kind === '2d') return gate2dBlock(g, true);
      const samples = Object.keys(g.samples);
      const rules = g.rules || [];
      const figs = gatePlots(g);
      const head = rules.map((ru) => `<th>${esc(ru.channel)} ${esc(ru.op)}</th>`).join('');
      const rows = samples.map((s) => {
        const st = g.samples[s];
        const cells = rules.map((ru) => {
          const v = (st.thresholds || {})[ru.channel];
          const dens = (st.density_at_cut || {})[ru.channel];
          return `<td><input type="number" step="any" class="thr" data-gate="${esc(g.name)}" data-channel="${esc(ru.channel)}" data-sample="${esc(s)}"
            data-orig="${v ?? ''}" value="${v ?? ''}" aria-label="${esc(g.name)} ${esc(ru.channel)} threshold for ${esc(s)}">
            ${dens != null && dens > 0.25 ? `<span class="tag warn" title="density at the cut, as a fraction of the peak">dense ${Math.round(dens * 100)}%</span>` : ''}</td>`;
        }).join('');
        return `<tr><td>${esc(s)}</td>${cells}<td class="pct" data-gate="${esc(g.name)}" data-sample="${esc(s)}">${st.pct_of_parent ?? 'n/a'}%</td><td>${st.events}</td></tr>`;
      }).join('');
      return `<div class="review-gate"><div class="row"><label>Population <input type="text" class="rename" data-gate="${esc(g.name)}" value="${esc(g.name)}"></label>
          <span class="hint">inside ${esc(g.parent === 'root' ? 'all events' : g.parent)}</span></div>
        ${figs ? `<div class="review-figs">${figs}</div>` : ''}
        ${rules.length ? `<table class="review-table"><thead><tr><th>Sample</th>${head}<th>% of parent</th><th>Events</th></tr></thead><tbody>${rows}</tbody></table>`
          : '<p class="hint">Defined from other populations (no threshold of its own).</p>'}</div>`;
    }).join('');
  } else if (CARD_KINDS.includes(r.kind)) {
    const fu = (p) => fileUrl(d.id, p);
    bindCards([r], fu);
    body = renderCard(r, fu);
  } else if (r.kind === 'labels') {
    body = `<table class="review-table"><thead><tr><th>Cluster</th><th>Label</th><th>Cells</th><th>Top markers</th><th>Confidence</th></tr></thead><tbody>
      ${r.clusters.map((c) => `<tr><td>${esc(c.cluster)}</td>
        <td><input type="text" class="lab" data-cluster="${esc(c.cluster)}" data-orig="${esc(c.label)}" value="${esc(c.label)}"></td>
        <td class="num">${esc(c.n_cells ?? '')}</td><td>${esc((c.top_markers || c.markers || []).slice ? (c.top_markers || c.markers || []).slice(0, 8).join(', ') : c.top_markers || '')}</td>
        <td>${esc(c.confidence ?? c.margin ?? '')}</td></tr>`).join('')}</tbody></table>
      <p class="hint">Give two clusters the same label to merge them.</p>`;
  }
  if (r.kind === 'gates') state.gateData = r.gates;
  setTimeout(() => { scroller().scrollTop = 0; }, 0);     // the card is above the steps, which follow the bottom while running
  el.innerHTML = `<div class="question review" role="alert"><div class="who">${esc(r.title)}: the agent is waiting for you</div>${note}
    <p class="hint">${esc(r.help || '')}</p>${body}
    <form id="review-form" class="review-actions"><input type="text" name="comment" placeholder="Comment (optional; needed to reject)" aria-label="Comment">
      <button type="button" class="btn primary" data-review="approve">Approve</button>
      <button type="button" class="btn" data-review="adjust">Apply my changes</button>
      <button type="button" class="btn danger" data-review="reject">Reject</button></form></div>`;
}

function collectReview(kind, root = '#run-review') {
  const r = state.run.review || { kind: 'gates' };
  if (CARD_KINDS.includes(r.kind)) return collectCard(r, document.querySelector(root));
  if (r.kind === 'gates') {
    const changes = [], renames = {};
    const groups = {};
    document.querySelectorAll(`${root} .thr`).forEach((i) => {
      const k = `${i.dataset.gate}\u0000${i.dataset.channel}`;
      (groups[k] ||= []).push(i);
    });
    for (const [k, inputs] of Object.entries(groups)) {
      const [gate, channel] = k.split('\u0000');
      if (!inputs.some((i) => i.value !== '' && Number(i.value) !== Number(i.dataset.orig))) continue;
      const vals = Object.fromEntries(inputs.map((i) => [i.dataset.sample, Number(i.value === '' ? i.dataset.orig : i.value)]));
      const uniq = new Set(Object.values(vals));
      changes.push({ gate, channel, threshold: uniq.size === 1 ? [...uniq][0] : vals });
    }
    changes.push(...polygonChanges());
    document.querySelectorAll(`${root} .rename`).forEach((i) => { if (i.value.trim() && i.value.trim() !== i.dataset.gate) renames[i.dataset.gate] = i.value.trim(); });
    return { changes, renames };
  }
  const labels = {};
  document.querySelectorAll('#run-review .lab').forEach((i) => { if (i.value.trim() && i.value.trim() !== i.dataset.orig) labels[i.dataset.cluster] = i.value.trim(); });
  return { labels };
}

async function sendReview(decision) {
  const d = state.run;
  const comment = $('#review-form').comment.value.trim();
  const body = { decision, comment };
  if (decision === 'adjust') {
    Object.assign(body, collectReview());
    const other = Object.keys(body).filter((k) => !['decision', 'comment', 'changes', 'renames', 'labels'].includes(k));
    if (!(body.changes || []).length && !Object.keys(body.renames || {}).length && !Object.keys(body.labels || {}).length && !other.length) {
      return toast('Nothing changed: edit a threshold, name or label, or press Approve.', true);
    }
  }
  if (decision === 'reject' && !comment) return toast('Say what is wrong in the comment, so the agent can redo it.', true);
  try {
    await api(`/api/runs/${encodeURIComponent(d.id)}/review`, { method: 'POST', json: body });
    toast(decision === 'approve' ? 'Approved. The agent continues.' : decision === 'adjust' ? 'Changes sent; they are applied before the agent continues.' : 'Sent back to the agent.');
    $('#run-review').innerHTML = ''; $('#run-review').dataset.rid = '';
    setTimeout(() => loadRun(d.id), 300);
  } catch (e) { toast(e.message, true); }
}

// ------------------------------------------------------------------ methods
async function tabMethods(container, d, refresh = false) {
  container.innerHTML = `<section id="methods-root"><p class="empty">Writing the methods from the recorded steps…</p></section>`;
  try {
    const m = await api(`/api/runs/${encodeURIComponent(d.id)}/methods${refresh ? '?refresh=true' : ''}`);
    state.methods = m.markdown;
    $h('#methods-root').innerHTML = `<p class="report-note">Written from what this analysis actually did: every parameter is the value used, nothing is
      generated by the model. Edit it into your own words before publishing.</p>
      <div class="row file-actions"><button class="btn" data-act="copy-methods">Copy as Markdown</button>
      <button class="btn" data-act="refresh-methods">Rewrite</button></div><article class="report">${m.html}</article>`;
  } catch (e) {
    $h('#methods-root').innerHTML = `<div class="empty"><b>No methods yet</b>${esc(e.message)}</div>`;
  }
}

export { collectReview, renderReview, sendReview, tabMethods };
