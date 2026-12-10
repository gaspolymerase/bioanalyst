// Custom analysis steps (benchanalyst/custom_step.py): the review card of the checkpoint, the "custom" badge and the
// read-only code view of the Analysis stage, the custom block of a value's provenance, and the approval of a
// workflow's custom code before a replay without the model. app.js calls these through a few small hooks.
// Plain ES module, no inline styles (the app runs under a strict CSP).
import { icon } from './icons.js';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const num = (v) => (v === null || v === undefined || Number.isNaN(Number(v)) ? 'n/a' : Number(Number(v).toPrecision(4)).toString());
const ctx = { api: null, toast: () => {}, fileUrl: (id, p) => p, reload: () => {}, go: () => {}, loadRuns: async () => {}, withEnvConfirm: (f) => f(false) };
const CODES = new Map();        // code by element id, for the copy buttons
let seq = 0;

export function bindCustomStep(o) { Object.assign(ctx, o); }

// ------------------------------------------------------------------ pieces
function codeBlock(code, label = 'Code') {
  const id = `cs-code-${++seq}`;
  CODES.set(id, code || '');
  const lines = String(code || '').replace(/\n$/, '').split('\n');
  const body = lines.map((l, i) => `<span class="cs-ln" aria-hidden="true">${i + 1}</span>${esc(l)}`).join('\n');
  return `<div class="cs-codewrap"><div class="cs-codehead"><span>${esc(label)} <span class="cs-muted">(read-only, ${lines.length} lines)</span></span>
      <button type="button" class="btn small" data-cs-act="copy" data-code="${id}">${icon('copy', 13)} Copy</button></div>
    <pre class="cs-code" id="${id}" tabindex="0" aria-label="${esc(label)}">${body}</pre></div>`;
}
function inputsList(inputs) {
  if (!(inputs || []).length) return '<p class="cs-muted">No input files.</p>';
  return `<ul class="cs-inputs">${inputs.map((i) => `<li><span class="mono">${esc(i.name)}</span>
    <span class="cs-muted">${esc(i.source === 'table' ? `stored table ${i.artifact || ''}` : i.source === 'output' ? 'written by this analysis' : 'data file')}${i.bytes != null ? `, ${(i.bytes / 1024).toFixed(1)} KB` : ''}${i.sha256 ? `, sha256 ${esc(String(i.sha256).slice(0, 12))}…` : ''}</span></li>`).join('')}</ul>`;
}
function layersLine(L) {
  if (!L) return '';
  const parts = ['its own process', 'no API keys or tokens', 'inputs read-only', 'no network', 'no other programs',
    'writes only to its folder', `stopped after ${L.timeout_s ?? 60} s`];
  return `<p class="cs-sandbox">${icon('lock', 13)} Sandbox: ${parts.join(', ')}${L.sandbox_exec ? ', macOS kernel sandbox' : ''}.
    <span class="cs-muted">${esc(L.sandbox_exec ? '' : (L.sandbox_exec_note || ''))}</span></p>`;
}
// stored numbers grouped by key: a few values inline, many as a count and range
function numbersTable(nums, prefix = '') {
  const groups = new Map();
  for (const n of nums || []) {
    const key = n.key ?? String(n.id || '').slice(prefix.length);
    const cut = key.lastIndexOf('/');
    const head = cut > 0 ? key.slice(0, cut) : key;
    if (!groups.has(head)) groups.set(head, { unit: n.unit, items: [] });
    groups.get(head).items.push([cut > 0 ? key.slice(cut + 1) : '', n.value]);
  }
  if (!groups.size) return '';
  const rows = [...groups.entries()].map(([k, g]) => {
    const vals = g.items.map(([, v]) => v).filter((v) => typeof v === 'number');
    const unit = g.unit ? ` ${esc(g.unit)}` : '';
    const body = g.items.length === 1 && !g.items[0][0] ? `${num(g.items[0][1])}${unit}`
      : g.items.length <= 6 ? g.items.map(([s, v]) => `<span class="cs-kv"><span class="cs-muted">${esc(s)}</span> ${num(v)}</span>`).join(' ') + unit
        : `${g.items.length} values, ${num(Math.min(...vals))} to ${num(Math.max(...vals))}${unit}`;
    return `<tr><th scope="row" class="mono">${esc(k)}</th><td>${body}</td></tr>`;
  }).join('');
  return `<table class="cs-nums"><tbody>${rows}</tbody></table>`;
}
const FLAG_COLS = /^(qc|flag|flags|note|notes|status|warning)$/i;
function tablePreview(t) {
  const rows = t.preview || [];
  if (!rows.length) return `<p class="cs-muted">${esc(t.key || t.id)}: ${t.rows} rows (no preview)</p>`;
  const cols = Object.keys(rows[0]);
  const flagCol = cols.find((c) => FLAG_COLS.test(c));
  const cell = (v) => (typeof v === 'number' ? num(v) : esc(v ?? ''));
  return `<div class="cs-table"><div class="cs-cap"><span class="mono">${esc(t.key || t.id)}</span> <span class="cs-muted">${t.rows} rows × ${t.cols} columns${t.rows > rows.length ? `, first ${rows.length} shown` : ''}</span></div>
    <div class="cs-scroll"><table><thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>
    ${rows.map((r) => `<tr class="${flagCol && r[flagCol] ? 'cs-flagged' : ''}">${cols.map((c) => `<td>${c === flagCol && r[c] ? `<span class="cs-flag">${icon('circle-alert', 12)} ${esc(r[c])}</span>` : cell(r[c])}</td>`).join('')}</tr>`).join('')}
    </tbody></table></div></div>`;
}
export function customBadge(title = 'Code written during this analysis, not a validated tool') {
  return `<span class="cs-badge" title="${esc(title)}">${icon('code', 11)}custom</span>`;
}

// a sandbox dry run's outputs: flagged texts first, figures, tables, values, printed output and sandbox notes
export function dryRunHtml(dr, runId, fu = (p) => ctx.fileUrl(runId, p)) {
  dr = dr || {};
  if (!dr.ok) {
    return `<div class="cs-callout cs-failed">${icon('circle-alert', 15)}<span><b>The code stopped.</b> Nothing is stored.</span></div>
      <pre class="cs-out">${esc(dr.error || 'No error message.')}</pre>
      ${dr.stdout_tail ? `<details class="cs-details" open><summary>Printed output</summary><pre class="cs-out">${esc(dr.stdout_tail)}</pre></details>` : ''}`;
  }
  const flagged = (dr.texts || []).filter((t) => /flag/i.test(t.key) && t.value && t.value !== 'none');
  const libNotes = (dr.refusals || []).filter((x) => x.origin !== 'step');
  const nothing = !(dr.figures || []).length && !(dr.tables || []).length && !(dr.numbers || []).length && !(dr.texts || []).length;
  return `${flagged.length ? `<div class="cs-callout">${icon('circle-alert', 15)}<span>${flagged.map((t) => `<b>${esc(t.key)}:</b> ${esc(t.value)}`).join('<br>')}</span></div>` : ''}
    ${nothing ? '<p class="cs-muted">The code ran but put nothing in <code>results</code>.</p>' : ''}
    ${(dr.figures || []).map((f) => `<figure class="cs-fig"><img src="${esc(fu(f.file))}" alt="${esc(f.key)} from the dry run"><figcaption class="mono">${esc(f.key)}</figcaption></figure>`).join('')}
    ${(dr.tables || []).map(tablePreview).join('')}
    ${numbersTable(dr.numbers)}${dr.more_numbers ? `<p class="cs-muted">and ${dr.more_numbers} more values</p>` : ''}
    ${(dr.texts || []).filter((t) => !flagged.includes(t)).map((t) => `<p><span class="mono">${esc(t.key)}</span>: ${esc(t.value)}</p>`).join('')}
    ${dr.stdout_tail ? `<details class="cs-details"><summary>Printed output</summary><pre class="cs-out">${esc(dr.stdout_tail)}</pre></details>` : ''}
    ${libNotes.length ? `<details class="cs-details"><summary>Sandbox notes (${libNotes.length})</summary><ul>${libNotes.map((x) => `<li>${esc(x.message)}</li>`).join('')}</ul></details>` : ''}
    <p class="cs-muted">${esc(num(dr.wall_s))} s in the sandbox.</p>`;
}

// ------------------------------------------------------------------ the review card (checkpoint)
export function customReviewCard(r, runId) {
  const dr = r.dry_run || {};
  const fu = (p) => ctx.fileUrl(runId, p);
  return `<div class="question review cs-review" role="alert" data-rid="${esc(r.id)}">
    <div class="who">${esc(r.title)}: the agent is waiting for you ${customBadge()}</div>
    <p class="cs-purpose">${esc(r.purpose)}</p>
    <p class="hint">${esc(r.help || '')}</p>
    <div class="cs-grid">
      <section class="cs-col">${codeBlock(r.code, 'The agent’s code')}
        <h3>Inputs</h3>${inputsList(r.inputs)}
        ${(r.imports || []).length ? `<p class="cs-muted">Imports: <span class="mono">${esc(r.imports.join(', '))}</span></p>` : ''}
        ${layersLine(dr.layers)}</section>
      <section class="cs-col"><h3>Dry run <span class="cs-muted">(${esc(num(dr.wall_s))} s; nothing stored yet)</span></h3>
        ${dryRunHtml(dr, runId, fu)}
      </section></div>
    <div class="cs-actions">
      <button type="button" class="btn primary" data-cs-act="accept">${icon('check', 14)} Accept</button>
      <button type="button" class="btn" data-cs-act="revise">${icon('pencil', 14)} Revise…</button>
      <button type="button" class="btn danger" data-cs-act="reject">${icon('x', 14)} Reject</button>
      <span class="hint">Accept stores these outputs, marked not validated.</span></div>
    <form class="cs-revise" hidden><label for="cs-revise-text">What should the agent change?</label>
      <textarea id="cs-revise-text" name="text" rows="3" placeholder="e.g. Leave wells that do not respond to FCCP out of the group means, and flag them in the table."></textarea>
      <div class="row"><button type="submit" class="btn primary">Send to the agent</button><button type="button" class="btn" data-cs-act="revise-cancel">Cancel</button></div></form>
    <form class="cs-reject" hidden><label for="cs-reject-text">Why not? (optional; the agent reads it)</label>
      <input type="text" id="cs-reject-text" name="text" placeholder="e.g. Use the plate-reader tools instead">
      <div class="row"><button type="submit" class="btn danger">Reject the step</button><button type="button" class="btn" data-cs-act="reject-cancel">Cancel</button></div></form>
  </div>`;
}

async function sendDecision(card, decision, comment = '') {
  const runId = ctx.runId();
  try {
    await ctx.api(`/api/runs/${encodeURIComponent(runId)}/review`, { method: 'POST', json: { decision, comment, revise: decision === 'adjust' ? comment : undefined } });
    ctx.toast(decision === 'approve' ? 'Accepted: the outputs are stored and the agent continues.' : decision === 'adjust' ? 'Sent to the agent: it changes the code and shows it to you again.' : 'Rejected: the agent continues without this step.');
    const host = card.parentElement;
    if (host) { host.innerHTML = ''; host.dataset.rid = ''; }
    setTimeout(() => ctx.reload(runId), 300);
  } catch (e) { ctx.toast(String(e.message || e), true); }
}

async function copyCode(btn) {
  const code = CODES.get(btn.dataset.code) ?? '';
  try {                                            // a clipboard that never answers (no permission) counts as a refusal
    await Promise.race([navigator.clipboard.writeText(code), new Promise((_, no) => setTimeout(() => no(new Error('timeout')), 1000))]);
    ctx.toast('Code copied.'); return;
  } catch { /* no clipboard permission: select it for the person to copy */ }
  const pre = document.getElementById(btn.dataset.code);
  if (pre) { const range = document.createRange(); range.selectNodeContents(pre); const s = getSelection(); s.removeAllRanges(); s.addRange(range); }
  ctx.toast('Selected: press ⌘C (Ctrl+C) to copy.');
}

document.addEventListener('click', (e) => {
  const t = e.target.closest('[data-cs-act]');
  if (t) {
    const card = t.closest('.cs-review');
    const act = t.dataset.csAct;
    if (act === 'copy') return void copyCode(t);
    if (act === 'close') return closeDrawer();
    if (!card) return;
    if (act === 'accept') return void sendDecision(card, 'approve');
    if (act === 'revise' || act === 'reject') {
      card.querySelector(`.cs-${act}`).hidden = false;
      card.querySelector(`.cs-${act === 'revise' ? 'reject' : 'revise'}`).hidden = true;
      card.querySelector(`.cs-${act} textarea, .cs-${act} input`)?.focus();
      return;
    }
    if (act === 'revise-cancel' || act === 'reject-cancel') { card.querySelector(`.cs-${act.split('-')[0]}`).hidden = true; return; }
  }
  const bb = e.target.closest('#bench [data-custom]');          // the bench's "Show the step's code"
  if (bb) { openCustomStep(ctx.runId(), bb.dataset.custom); return; }
  const sc = e.target.closest('.step-card[data-custom]');
  if (sc && !e.target.closest('button, a, input')) openCustomStep(ctx.runId(), sc.dataset.custom);
});
// a step's name as custom_step.clean_name keeps it ("Mito Stress" -> "mito_stress")
export function stepName(name) { return String(name || '').trim().toLowerCase().replace(/ /g, '_').replace(/[^a-z0-9_.+-]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 40); }
document.addEventListener('submit', (e) => {
  const f = e.target;
  if (!f.matches('.cs-revise, .cs-reject')) return;
  e.preventDefault(); e.stopPropagation();
  const card = f.closest('.cs-review');
  const text = f.text.value.trim();
  if (f.matches('.cs-revise')) {
    if (!text) return ctx.toast('Say what the agent should change.', true);
    return void sendDecision(card, 'adjust', text);
  }
  sendDecision(card, 'reject', text);
}, true);
document.addEventListener('keydown', (e) => {
  // Escape in the code editor closes its completion list, never the drawer (and the edit with it)
  if (e.key === 'Escape' && document.getElementById('cs-drawer') && !e.defaultPrevented && !e.target.closest?.('.cm-editor')) closeDrawer();
  if ((e.key === 'Enter' || e.key === ' ') && e.target.matches?.('.step-card[data-custom]')) { e.preventDefault(); openCustomStep(ctx.runId(), e.target.dataset.custom); }
});

// ------------------------------------------------------------------ the Analysis stage: a custom step's code view
function closeDrawer() {
  document.getElementById('cs-drawer')?.remove();
  document.getElementById('cs-scrim')?.remove();
}
export async function openCustomStep(runId, name) {
  closeDrawer();
  const scrim = document.createElement('div'); scrim.className = 'scrim'; scrim.id = 'cs-scrim';
  scrim.addEventListener('click', closeDrawer);
  const dr = document.createElement('aside'); dr.className = 'drawer cs-drawer'; dr.id = 'cs-drawer';
  dr.setAttribute('aria-label', `Custom step ${name}`);
  dr.innerHTML = `<div class="drawer-head"><b>${esc(name)} ${customBadge()}</b><button type="button" class="icon-btn" data-cs-act="close" aria-label="Close">${icon('x', 18)}</button></div>
    <div class="drawer-body"><p class="empty">Loading…</p></div>`;
  document.body.append(scrim, dr);
  const body = dr.querySelector('.drawer-body');
  try {
    const got = await ctx.api(`/api/runs/${encodeURIComponent(runId)}/custom-steps`);
    const s = (got.steps || []).find((x) => x.name === name || x.name === stepName(name));
    if (!s) { body.innerHTML = '<p class="empty">This custom step is not in the analysis.</p>'; return; }
    const fu = (p) => ctx.fileUrl(runId, p);
    const manualRun = !!(window.BAManual && window.BAManual.isManual && window.BAManual.isManual(runId));
    body.innerHTML = `<div class="cs-edit-bar">${manualRun
      ? `<p class="hint">${icon('pencil', 13)} Built by hand: change this step in the bench (select it, then Change) to edit its code.</p>`
      : `<button type="button" class="btn primary small" data-cs-act="edit" data-name="${esc(s.name)}">${icon('pencil', 14)}Edit the code</button>
         <span class="hint">Your code runs as a new version of the analysis; this one stays as it is.</span>`}</div>
      <p class="cs-purpose">${esc(s.purpose || '')}</p>
      <dl class="kv"><dt>Review</dt><dd>${esc(s.reviewed || (s.stored ? 'not recorded' : 'not stored'))}</dd>
        <dt>Code sha256</dt><dd class="mono">${esc(s.sha256 || '')}</dd>
        ${s.wall_s != null ? `<dt>Wall time</dt><dd>${esc(num(s.wall_s))} s</dd>` : ''}
        ${s.packages ? `<dt>Packages</dt><dd>${esc(Object.entries(s.packages).filter(([, v]) => v).map(([k, v]) => `${k} ${v}`).join(', '))}</dd>` : ''}
        <dt>Validated</dt><dd>No: code written during this analysis. Replayed by reproduce.py in the sandbox.</dd></dl>
      ${codeBlock(s.code, 'Code')}
      <h3>Inputs</h3>${inputsList(s.inputs)}
      ${layersLine(s.sandbox)}
      <h3>Outputs</h3>
      ${(s.figures || []).map((f) => `<figure class="cs-fig"><img src="${esc(fu(f.path))}" alt="${esc(f.id)}"><figcaption class="mono">${esc(f.id)}</figcaption></figure>`).join('')}
      <div class="cs-tables">${(s.tables || []).map((t) => `<div class="cs-table" data-cs-table="${esc(t.path)}"><div class="cs-cap mono">${esc(t.id)}</div><p class="cs-muted">Loading…</p></div>`).join('')}</div>
      ${numbersTable((s.values || []).map((v) => ({ ...v, key: v.id.split('/').slice(2).join('/') })))}
      ${(s.texts || []).map((t) => `<p><span class="mono">${esc(t.id)}</span>: ${esc(t.value)}</p>`).join('')}
      ${(s.attempts || []).length > 1 ? `<h3>Runs of this step</h3><ul class="cs-attempts">${s.attempts.map((a) => `<li><span class="mono">${esc(a.attempt)}</span> ${a.ok ? 'ran' : `failed: ${esc(a.error || '')}`} <span class="cs-muted">sha256 ${esc(String(a.sha256 || '').slice(0, 10))}…</span></li>`).join('')}</ul>` : ''}`;
    for (const el of body.querySelectorAll('[data-cs-table]')) loadTable(el, fu(el.dataset.csTable));
    EDIT.step = s; EDIT.runId = runId;
  } catch (e) { body.innerHTML = `<div class="error-box">${esc(e.message)}</div>`; }
}

// ------------------------------------------------------------------ editing a step's code: a new version
// The drawer turns into an editor (CodeMirror, editor.js) with the step's inputs to tick, "Try it" (a sandbox dry run,
// nothing stored) and "Make a new version": POST /regate with {"kind": "custom_code", ...}; the replay runs this code,
// recorded as edited by the scientist (tools_custom.custom_code_hook).
const EDIT = { step: null, runId: null, choices: null };
async function startEdit() {
  const s = EDIT.step, runId = EDIT.runId;
  const body = document.querySelector('#cs-drawer .drawer-body');
  if (!s || !body) return;
  let choices = [];
  try { choices = (await ctx.api(`/api/runs/${encodeURIComponent(runId)}/custom-steps/inputs`)).inputs || []; } catch { choices = []; }
  const mine = new Set((s.inputs || []).map((i) => (i.source === 'table' ? `table:${i.artifact}` : i.name)));
  for (const v of mine) if (!choices.some((c) => c.value === v)) choices.unshift({ value: v, label: v });
  body.innerHTML = `<form class="cs-editor" novalidate>
      <label class="cs-lab" for="cs-ed-purpose">What it computes</label>
      <input type="text" id="cs-ed-purpose" value="${esc(s.purpose || '')}">
      <label class="cs-lab" for="cs-ed-code">Code <span class="cs-muted">(the body of a function that fills <code>results</code>; Shift-Enter tries it)</span></label>
      <div class="code-host code-tall" data-code-src="cs-ed-code" aria-label="Code of ${esc(s.name)}"></div>
      <textarea id="cs-ed-code" hidden>${esc(s.code || '')}</textarea>
      <fieldset class="cs-ed-inputs"><legend class="cs-lab">Inputs</legend>
        ${choices.length ? choices.map((c) => `<label><input type="checkbox" name="in" value="${esc(c.value)}" ${mine.has(c.value) ? 'checked' : ''}> ${esc(c.label)}</label>`).join('') : '<p class="cs-muted">No inputs to choose.</p>'}</fieldset>
      <div class="cs-actions"><button type="button" class="btn" data-cs-act="try">${icon('play', 14)}Try it</button>
        <button type="button" class="btn primary" data-cs-act="new-version">Make a new version</button>
        <button type="button" class="btn quiet" data-cs-act="edit-cancel">Cancel</button></div>
      <div class="cs-try" aria-live="polite"></div></form>`;
}
function editValues() {
  const f = document.querySelector('#cs-drawer .cs-editor');
  return { code: f.querySelector('#cs-ed-code').value, purpose: f.querySelector('#cs-ed-purpose').value.trim(),
    inputs: [...f.querySelectorAll('input[name="in"]:checked')].map((x) => x.value) };
}
async function tryEdit() {
  const out = document.querySelector('#cs-drawer .cs-try');
  if (!out || !EDIT.step) return;
  const v = editValues();
  out.innerHTML = '<p class="cs-muted">Running in the sandbox…</p>';
  try {
    const got = await ctx.api(`/api/runs/${encodeURIComponent(EDIT.runId)}/custom-steps/try`, { method: 'POST', json: { name: EDIT.step.name, code: v.code, inputs: v.inputs } });
    out.innerHTML = `<h3>Dry run <span class="cs-muted">(nothing stored)</span></h3>${dryRunHtml(got.dry_run, EDIT.runId)}`;
  } catch (e) { out.innerHTML = `<div class="error-box">${esc(e.message || e)}</div>`; }
}
async function newVersion(btn) {
  const s = EDIT.step;
  if (!s) return;
  const v = editValues();
  if (!v.code.trim()) return ctx.toast('The code is empty.', true);
  if (v.code === s.code && v.purpose === (s.purpose || '')) return ctx.toast('Change the code first.', true);
  const change = { kind: 'custom_code', target: s.name, code: v.code, inputs: v.inputs, ...(v.purpose ? { purpose: v.purpose } : {}) };
  btn.disabled = true;
  try {
    const r = await ctx.withEnvConfirm((allow) => ctx.api(`/api/runs/${encodeURIComponent(EDIT.runId)}/regate`,
      { method: 'POST', json: { changes: [change], allow_env_change: allow, title: `${s.name}: code edited` } }));
    ctx.toast('Making the new version with your code (no model)…');
    closeDrawer();
    await ctx.loadRuns();
    ctx.go(`#/run/${encodeURIComponent(r.id)}/analysis`);
  } catch (e) { btn.disabled = false; ctx.toast(String(e.message || e), true); }
}
document.addEventListener('click', (e) => {
  const b = e.target.closest('#cs-drawer [data-cs-act]');
  if (!b) return;
  const act = b.dataset.csAct;
  if (act === 'edit') startEdit();
  else if (act === 'try') tryEdit();
  else if (act === 'new-version') newVersion(b);
  else if (act === 'edit-cancel' && EDIT.step) openCustomStep(EDIT.runId, EDIT.step.name);
});
document.addEventListener('code-run', (e) => { if (e.target.closest('#cs-drawer')) tryEdit(); });
async function loadTable(el, url) {
  try {
    const text = await (await fetch(url)).text();
    const lines = text.trim().split('\n');
    const cols = lines[0].split(',');
    const rows = lines.slice(1, 13).map((l) => Object.fromEntries(l.split(',').map((v, i) => [cols[i], v === '' ? '' : Number.isNaN(Number(v)) ? v : Number(v)])));
    el.outerHTML = tablePreview({ id: el.querySelector('.cs-cap').textContent, rows: lines.length - 1, cols: cols.length, preview: rows });
  } catch { el.querySelector('p').textContent = 'Could not read the table.'; }
}

// ------------------------------------------------------------------ a stored value's provenance (the inspector)
export function customProvenanceHtml(a) {
  const p = a && a.provenance;
  if (!p || !p.custom) return '';
  return `<div class="cs-prov"><p>${customBadge()} <b>From a custom step, not validated.</b> ${esc(p.purpose || '')}</p>
    <dl class="kv"><dt>Step</dt><dd class="mono">${esc(p.step)}</dd><dt>Review</dt><dd>${esc(p.reviewed || '')}</dd>
      <dt>Code sha256</dt><dd class="mono">${esc(String(p.code_sha256 || '').slice(0, 16))}…</dd></dl>
    ${codeBlock(p.code, 'Code that computed it')}</div>`;
}

// ------------------------------------------------------------------ replaying a workflow's custom code: approval
export function isApprovalError(err) { return /Custom code needs approval/.test(String(err && err.message || err)); }
export function customWorkflowHint(w) {
  const cs = (w && w.custom_steps) || [];
  if (!cs.length) return '';
  const todo = cs.filter((s) => !s.approved);
  return `<p class="hint cs-wf-hint">${customBadge()} This workflow has ${cs.length} custom step${cs.length > 1 ? 's' : ''} (${esc(cs.map((s) => s.name).join(', '))}).
    ${todo.length ? 'A replay without the model asks you to approve the code first, once on this computer.' : 'Its code is approved on this computer.'}</p>`;
}
export function approveCustomCode(slug, experiment = null) {
  return new Promise(async (resolve) => {
    let got;
    try { got = await ctx.api(`/api/workflows/${encodeURIComponent(slug)}/custom-steps`); } catch (e) { ctx.toast(String(e.message || e), true); return resolve(false); }
    const todo = (got.steps || []).filter((s) => !s.approved);
    if (!todo.length) return resolve(true);
    const dlg = document.createElement('dialog');
    dlg.className = 'wfe-dialog cs-approve';
    dlg.innerHTML = `<form method="dialog" class="wfe-dlg-card"><h2>Approve custom code on this computer?</h2>
      <div class="wfe-dlg-body"><p>The workflow “${esc(got.workflow || slug)}” runs ${todo.length === 1 ? 'a custom step' : `${todo.length} custom steps`} without the model: code written during the analysis it was saved from. It runs in the sandbox (no network, no other programs, no writes outside its folder), but nobody has approved it on this computer yet. Read it first.</p>
      ${todo.map((s) => `<h3 class="mono">${esc(s.name)}</h3><p>${esc(s.purpose || '')}</p>${codeBlock(s.code, `Code (sha256 ${String(s.sha256).slice(0, 12)}…)`)}`).join('')}</div>
      <div class="wfe-dlg-foot"><button type="button" class="btn" value="cancel" data-cs-dlg="cancel">Cancel</button><button type="button" class="btn primary" data-cs-dlg="approve">Approve and run</button></div></form>`;
    document.body.append(dlg);
    const done = (ok) => { dlg.close(); dlg.remove(); resolve(ok); };
    dlg.addEventListener('cancel', () => done(false));
    dlg.querySelector('[data-cs-dlg="cancel"]').addEventListener('click', () => done(false));
    dlg.querySelector('[data-cs-dlg="approve"]').addEventListener('click', async () => {
      try {
        for (const s of todo) await ctx.api('/api/custom-steps/approvals', { method: 'POST', json: { sha256: s.sha256, code: s.code, name: s.name, workflow: slug, experiment } });
        ctx.toast(`Approved on this computer: ${todo.map((s) => s.name).join(', ')}.`);
        done(true);
      } catch (e) { ctx.toast(String(e.message || e), true); }
    });
    dlg.showModal();
  });
}
