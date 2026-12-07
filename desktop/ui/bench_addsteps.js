// Steps to add, in the bench's Adjust pane (bench.js draws this card inside "From your words"): when no parameter
// answers the scientist's words ("the DEG in each population, disease vs control"), the server proposes steps from
// the registry, planned from the data (POST .../bench/suggest: steps, show, skipped). Each step shows its parameters in
// words and why; "Run as new version" makes the version without the model (POST .../bench/add-steps, revise add_calls)
// and opens it. A figure a step already draws ("the labelled populations") is a link that selects that step and tab.
import { icon } from './icons.js';
import { withEnvConfirm } from './environment.js';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const enc = encodeURIComponent;
let HOST = null;          // the bench state and its redraw (set by bench.js)

export function bindAddSteps(host) { HOST = host; }

function argWords(st) {
  const a = st.args || {};
  if (st.tool === 'scrna_pseudobulk_de') {
    return [`${a.group_b} vs ${a.group_a} (reference)`, 'samples as replicates (pseudobulk)',
      `at least ${a.min_cells || 10} cells per sample`, a.method ? `test: ${a.method}` : 'test: moderated t, BH FDR'];
  }
  if (st.tool === 'scrna_composition') return [`${a.group_b} vs ${a.group_a} (reference)`, 'samples as replicates'];
  return Object.entries(a).slice(0, 4).map(([k, v]) => `${k.replace(/_/g, ' ')}: ${typeof v === 'object' ? JSON.stringify(v) : v}`);
}

export function addStepsHtml(r) {
  const steps = r.steps || [], show = r.show || [], skipped = (r.skipped || []).filter((x) => x.cell_type || x.reason);
  if (!steps.length && !show.length) return '';
  const showHtml = show.map((s, i) => `<li class="as-show"><button type="button" class="linkish" data-addsteps="show" data-i="${i}">${icon('image', 13)}${esc(s.name)}: ${esc(s.tab || 'figure')}</button>${s.why ? `<span class="hint"> ${esc(s.why)}</span>` : ''}</li>`).join('');
  const stepsHtml = steps.map((s) => `<li class="as-step"><b>${esc(s.title)}</b>
      <span class="as-args">${argWords(s).map((w) => `<span class="chip quiet">${esc(w)}</span>`).join('')}</span>
      ${s.why ? `<span class="as-why hint">${esc(s.why)}</span>` : ''}</li>`).join('');
  return `<div class="ba-sug addsteps" role="status" aria-label="Steps to add">
    ${show.length ? `<p class="as-h">Already drawn</p><ul class="as-list">${showHtml}</ul>` : ''}
    ${steps.length ? `<p class="as-h">${steps.length} step${steps.length === 1 ? '' : 's'} to add</p><ul class="as-list">${stepsHtml}</ul>` : ''}
    ${skipped.length ? `<details class="as-skip"><summary>${skipped.length} not testable</summary><ul>${skipped.map((x) => `<li>${esc(x.cell_type ? `${x.cell_type}: ` : '')}${esc(x.reason)}</li>`).join('')}</ul></details>` : ''}
    ${steps.length ? `<div class="ba-actions"><button type="button" class="btn primary small" data-addsteps="apply">Run as new version</button><button type="button" class="btn small" data-addsteps="dismiss">Dismiss</button></div>
    <p class="hint">The recorded steps run again without the model, then these; the report gets a section with their results. The new version can be undone.</p>` : ''}</div>`;
}

document.addEventListener('click', async (e) => {
  const t = e.target.closest && e.target.closest('[data-addsteps]');
  if (!t || !HOST) return;
  const B = HOST.state(), r = B.answer;
  if (!r) return;
  const act = t.dataset.addsteps;
  if (act === 'dismiss') { B.answer = null; HOST.redraw(); return; }
  if (act === 'show') {
    const s = (r.show || [])[+t.dataset.i];
    if (s) HOST.showFigure(s.step, s.tab);
    return;
  }
  if (act === 'apply') {
    t.disabled = true;
    try {
      const res = await withEnvConfirm((allow) => B.ctx.api(`/api/runs/${enc(B.run)}/bench/add-steps`, { method: 'POST', json: { steps: r.steps, allow_env_change: allow } }));
      B.ctx.toast(`Making the new version with ${res.added.length} added step${res.added.length === 1 ? '' : 's'}, from the recorded steps (no model)…`);
      B.answer = null;
      await B.ctx.loadRuns();
      B.ctx.go(`#/run/${enc(res.id)}/analysis`);
    } catch (err) { t.disabled = false; B.ctx.toast(String(err.message || err), true); }
  }
});
