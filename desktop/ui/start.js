// Starting an analysis, option A (redesign 4A): one short sheet after the files are chosen. It says what was detected
// (assay, files, groups from the file names or sheets), offers a few questions for this assay and these groups, a box
// for the scientist's own, and the lab's saved workflows; "Start" runs the analysis with the chosen question as the
// agent's focus (it answers it first and the report's headline addresses it), "Skip" analyses everything.
// The server stages the files and detects them (web_setup.py: /api/setup/*); nothing is analyzed before Start.
// A workflow chip shows the workflow's question and figure page on hover or focus. "Save as workflow…" keeps this
// setup (assay, question, sheet template and its sample columns, optionally the lab's settings) as a workflow without
// running anything: its steps come from the first analysis run with it.
import { icon } from './icons.js';
import { startDecideHtml } from './whodecides.js';   // who decides this analysis, or "I'll do it myself"
import { renderComposer as mountComposer } from './composer.js';
import { autoHtml } from './start_auto.js';            // Auto mode: no stops, then it explores (explore.py)

let S = null;            // the open sheet: {token, det, choice, busy, ctx, decide}
const $ = (s, el = document) => el.querySelector(s);

// the question a run was started with (or its workflow's default question), and the workflow, for the run's header
export function focusHtml(d, esc) {
  const f = d && d.focus;
  if (!f || !(f.question || f.workflow)) return '';
  const wf = f.workflow ? `<span class="run-focus-wf">${icon('workflow', 13)}${f.workflow_slug ? `<a href="#/workflows/${encodeURIComponent(f.workflow_slug)}">${esc(f.workflow)}</a>` : esc(f.workflow)}</span>` : '';
  return f.question
    ? `<div class="run-focus" title="The question this analysis answers first">${icon('search', 14)}<span>${esc(f.question)}${wf}</span></div>`
    : `<div class="run-focus" title="Started from a saved workflow">${icon('workflow', 14)}<span>Workflow: ${f.workflow_slug ? `<a href="#/workflows/${encodeURIComponent(f.workflow_slug)}">${esc(f.workflow)}</a>` : esc(f.workflow)}</span></div>`;
}

// choosing files in the browser opens the sheet right away
export function bindStartSheet(ctx) {
  const inp = $('#new-form input[type=file][name=files]');
  if (inp && !inp.dataset.ss) {
    inp.dataset.ss = '1';
    inp.addEventListener('change', () => { if (inp.files.length) openStartSheet($('#new-form'), ctx); });
  }
}

export async function openStartSheet(form, ctx) {
  closeSheet();
  const sheet = (form.elements.namedItem('sheet') || {}).value || '';
  let req;
  if (ctx.desktop) {
    if (!ctx.picked().length) { ctx.toast('Choose files or a folder first.', true); return; }
    // on a lab server, the paths it reads (a shared folder's, or the files sent there first: connections.js)
    const paths = ctx.picked().map((p) => p.path);
    req = (ctx.serverPaths ? ctx.serverPaths(paths) : Promise.resolve(paths))
      .then((ps) => ctx.api('/api/setup/stage', { method: 'POST', json: { paths: ps, sheet } }));
  } else {
    const files = form.elements.namedItem('files').files;
    if (!files.length) { ctx.toast('Choose data files first.', true); return; }
    const fd = new FormData();
    for (const f of files) fd.append('files', f);
    fd.append('sheet', sheet);
    req = ctx.api('/api/setup/upload', { method: 'POST', body: fd });
  }
  S = { ctx, form, token: null, det: null, choice: null, own: '', busy: false, saving: false, saveName: '', savePin: false, saved: null,
    decide: ctx.manual ? 'manual' : 'lab' };
  const dlg = document.createElement('dialog');
  dlg.className = 'ss-dialog'; dlg.id = 'ss-dialog';
  dlg.setAttribute('aria-labelledby', 'ss-title');
  dlg.innerHTML = '<div class="ss-card"><p class="ss-line"><span class="spinner" aria-hidden="true"></span> Reading the files…</p></div>';
  document.body.appendChild(dlg);
  dlg.addEventListener('close', () => { dlg.remove(); if (S && S.dlg === dlg) S = null; });
  dlg.addEventListener('click', onClick);
  dlg.addEventListener('input', (e) => {
    if (e.target.id === 'ss-own') { S.own = e.target.value; if (S.own.trim()) choose({ kind: 'own' }, false); }
    if (e.target.id === 'ss-save-name') S.saveName = e.target.value;
  });
  dlg.addEventListener('change', (e) => { if (e.target.id === 'ss-save-pin') S.savePin = e.target.checked; if (e.target.matches('[data-ss-auto]')) { S.auto = e.target.checked; e.target.closest('.ss-auto').classList.toggle('on', S.auto); } });
  // a workflow chip shows its question and figure page on hover or focus (the chosen one otherwise)
  const peek = (e) => { const c = e.target.closest && e.target.closest('.ss-wf'); if (c) wfInfo(c.dataset.ssWf); };
  const unpeek = (e) => { const c = e.target.closest && e.target.closest('.ss-wf'); if (c && !(e.relatedTarget && e.relatedTarget.closest && e.relatedTarget.closest('.ss-wf'))) wfInfo(null); };
  dlg.addEventListener('mouseover', peek); dlg.addEventListener('focusin', peek);
  dlg.addEventListener('mouseout', unpeek); dlg.addEventListener('focusout', unpeek);
  dlg.addEventListener('keydown', onKey);
  dlg.addEventListener('submit', (e) => { e.preventDefault(); e.stopPropagation(); start(); });
  S.dlg = dlg;
  dlg.showModal();
  try { S.det = await req; } catch (e) { if (S && S.dlg === dlg) { dlg.close(); } ctx.toast(e.message, true); return; }
  if (!S || S.dlg !== dlg) return;
  S.token = S.det.token;
  S.choice = S.det.suggestions.length ? { kind: 'q', i: 0 } : { kind: 'own' };
  draw();
  const on = $('.ss-opt.on', dlg) || $('#ss-own', dlg); if (on) on.focus();
}

function closeSheet() { const d = $('#ss-dialog'); if (d) d.close(); }

function draw() {
  const D = S.det, esc = S.ctx.esc, ch = S.choice || {};
  const groups = (D.groups && D.groups.groups) || [];
  const wfs = D.workflows || [];
  const assay = D.label && D.assay ? D.label : 'Unknown assay';
  const ask = S.dlg.querySelector('#composer-wrap');          // the composer under the sheet keeps its thread
  if (ask) ask.remove();
  S.dlg.innerHTML = `<form class="ss-card" method="dialog">
    <div class="ss-top"><span class="ss-line">${esc(D.line || `${D.n_files} files`)}</span>
      <button type="button" class="icon-btn small ss-close" data-ss="close" aria-label="Close">${icon('x', 16)}</button></div>
    ${groups.length ? `<div class="ss-groups" aria-label="Groups found">${groups.map((g, i) => `<span class="ss-group"><span class="sdot" data-bg="${['#0072B2', '#E69F00', '#009E73', '#CC79A7', '#56B4E9', '#D55E00'][i % 6]}" aria-hidden="true"></span><b>${esc(g.name)}</b><span class="hint">${esc(g.samples.slice(0, 4).join(', '))}${g.samples.length > 4 ? ` +${g.samples.length - 4}` : ''}</span></span>`).join('')}</div>` : ''}
    <h2 id="ss-title">What do you want to learn?</h2>
    <div class="ss-opts" role="radiogroup" aria-labelledby="ss-title">
      ${D.suggestions.map((q, i) => `<button type="button" role="radio" class="ss-opt ${ch.kind === 'q' && ch.i === i ? 'on' : ''}" aria-checked="${ch.kind === 'q' && ch.i === i}" data-ss-q="${i}" tabindex="${ch.kind === 'q' && ch.i === i ? 0 : -1}">${esc(q)}</button>`).join('')}
      <label class="ss-own ${ch.kind === 'own' ? 'on' : ''}"><span class="sr-only">Your own question</span>
        <textarea id="ss-own" rows="1" placeholder="Write your own question…">${esc(S.own)}</textarea></label>
    </div>
    ${wfs.length ? `<div class="ss-sub">Or use a saved workflow</div>
      <div class="ss-wfs">${wfs.map((w) => `<button type="button" class="ss-wf ${ch.kind === 'wf' && ch.slug === w.slug ? 'on' : ''} ${w.matches ? '' : 'other'}" aria-pressed="${ch.kind === 'wf' && ch.slug === w.slug}" data-ss-wf="${esc(w.slug)}" aria-describedby="ss-wf-info" title="${esc(wfTitle(w))}">${icon('workflow', 14)}${esc(w.name)}${w.steps_pending ? '<span class="ss-wf-new" aria-label="no steps yet">·</span>' : ''}</button>`).join('')}</div>
      <div class="ss-wf-info" id="ss-wf-info" aria-live="polite">${wfInfoHtml(ch.kind === 'wf' ? wfs.find((w) => w.slug === ch.slug) : null)}</div>` : ''}
    ${startDecideHtml(S, esc)}
    ${autoHtml(S, esc)}
    ${!D.has_sheet ? `<p class="ss-note">${icon('info', 14)}<span>No experiment sheet: a draft from the files is used, with your question; the agent asks when it needs more.</span></p>` : ''}
    ${(D.issues || []).filter((x) => !/no experiment sheet/.test(x)).slice(0, 2).map((x) => `<p class="ss-note">${icon('circle-alert', 14)}<span>${esc(x)}</span></p>`).join('')}
    <p class="ss-detail hint">${esc(assay)}${D.confidence ? `, ${esc(D.confidence)} confidence` : ''}${(D.evidence || []).length ? `, ${esc(D.evidence[0])}` : ''}</p>
    ${S.saved ? `<p class="ss-saved" role="status">${icon('check', 15)}<span>Saved as the workflow <b>${esc(S.saved.name)}</b>: its steps come from the first analysis run with it. <a href="#/workflows/${encodeURIComponent(S.saved.slug)}" data-ss="open-saved">Open it</a></span></p>` : ''}
    ${S.saving ? saveHtml() : ''}
    <div class="ss-foot">${S.decide === 'manual' ? '' : '<button type="button" class="ss-skip" data-ss="skip">Skip, analyse everything</button>'}<span class="ss-grow"></span>
      ${S.saving ? '' : `<button type="button" class="btn ss-save-btn" data-ss="save-setup" title="Keep this setup (assay, question, sheet template) as a workflow without running anything">${icon('save', 14)}Save as workflow…</button>`}
      <button type="submit" class="btn primary" data-ss="start" ${S.busy ? 'disabled' : ''}>${S.busy ? 'Starting…' : S.decide === 'manual' ? 'Open the bench' : 'Start'}</button></div>
  </form>`;
  // before anything runs, the composer answers questions about these files (ask.js, the staged files as context);
  // a question it suggests becomes this sheet's own question
  const wrap = ask || Object.assign(document.createElement('div'), { className: 'composer-wrap ss-ask', id: 'composer-wrap' });
  S.dlg.appendChild(wrap);
  if (!ask && S.token) mountComposer(wrap, { stage: 'start', stageName: 'These files', scope: { setup: S.token }, mode: 'turn',
    placeholder: 'Ask about these files before you start…', tools: '', model: '' });
}

// the workflow chips: their question and figure page on hover or focus
function wfTitle(w) {
  return [w.description, w.question ? `Question: ${w.question}` : '', w.figure_page ? `Figure page: ${w.figure_page}` : '',
    w.matches ? '' : `Made for ${(w.assays || []).join(', ') || 'another assay'}`].filter(Boolean).join('\n');
}
function wfInfoHtml(w) {
  // the box keeps its height, so the sheet does not move under the pointer
  if (!w) return '<span class="hint">Point at a workflow, or focus it, to see its question and figure page.</span>';
  const esc = S.ctx.esc;
  return `<span class="ss-wf-head"><b>${esc(w.name)}</b><span class="hint">, ${w.steps_pending ? 'steps come from its first run' : `${w.n_steps || 0} step${w.n_steps === 1 ? '' : 's'}`}${w.matches ? '' : `, made for ${esc((w.assays || []).join(', ') || 'another assay')}`}</span></span>
    <span class="ss-wf-line">${icon('search', 13)}<span>${w.question ? `“${esc(w.question)}”` : '<span class="hint">No default question</span>'}</span></span>
    <span class="ss-wf-line">${icon('image', 13)}<span>${w.figure_page ? esc(w.figure_page) : '<span class="hint">The default figure page</span>'}</span></span>`;
}
function wfInfo(slug) {
  const el = S && S.dlg && $('#ss-wf-info', S.dlg);
  if (!el) return;
  const ch = S.choice || {};
  const pick = slug || (ch.kind === 'wf' ? ch.slug : null);
  el.innerHTML = wfInfoHtml((S.det.workflows || []).find((w) => w.slug === pick));
}

// "Save this setup as a workflow": what it keeps, before anything runs
function setupChoice() {
  const D = S.det, ch = S.choice || {};
  if (ch.kind === 'q') return { question: D.suggestions[ch.i], workflow: null };
  if (ch.kind === 'own') return { question: S.own.trim() || null, workflow: null };
  if (ch.kind === 'wf') return { question: null, workflow: ch.slug };
  return { question: null, workflow: null };
}
function saveHtml() {
  const D = S.det, esc = S.ctx.esc, c = setupChoice();
  const wf = c.workflow ? (D.workflows || []).find((w) => w.slug === c.workflow) : null;
  const q = c.question || (wf && wf.question);
  const cols = D.sheet_columns || [];
  return `<div class="ss-save" role="group" aria-labelledby="ss-save-title">
    <div class="ss-save-head"><b id="ss-save-title">Save this setup as a workflow</b><span class="hint">Nothing runs now.</span></div>
    <label class="ss-save-field">Workflow name<input type="text" id="ss-save-name" value="${esc(S.saveName)}" maxlength="80" autocomplete="off" required></label>
    <ul class="ss-save-what">
      <li>${icon('flask-conical', 13)}<span>${esc(D.label && D.assay ? D.label : 'Unknown assay')}</span></li>
      <li>${icon('search', 13)}<span>${q ? `“${esc(q)}”${wf && !c.question ? ' (from the workflow)' : ''}` : 'No question: choose one above, or add it later on the workflow page'}</span></li>
      <li>${icon('file-text', 13)}<span>Sheet template from ${esc(D.sheet || (D.has_sheet ? 'the sheet typed' : 'a draft from the files'))}${cols.length ? `; sample columns ${cols.map((x) => `<b>${esc(x)}</b>`).join(', ')}` : ''}</span></li>
      <li>${icon('list-checks', 13)}<span>Steps come from the first analysis run with it${wf ? `; the figure page of “${esc(wf.name)}”` : ''}</span></li>
    </ul>
    <label class="ss-check"><input type="checkbox" id="ss-save-pin" ${S.savePin ? 'checked' : ''}> Pin the lab’s current settings for this assay</label>
    <div class="ss-save-foot"><button type="button" class="btn small" data-ss="save-cancel">Cancel</button>
      <button type="button" class="btn small primary" data-ss="save-confirm" ${S.busy ? 'disabled' : ''}>Save workflow</button></div></div>`;
}
async function saveSetup() {
  if (!S || S.busy || !S.token) return;
  const ctx = S.ctx, name = (S.saveName || '').trim();
  if (!name) { const n = $('#ss-save-name', S.dlg); if (n) n.focus(); ctx.toast('Give the workflow a name.', true); return; }
  const c = setupChoice();
  S.busy = true; draw();
  try {
    const r = await ctx.api(`/api/setup/${encodeURIComponent(S.token)}/save-workflow`, { method: 'POST', json: {
      name, question: c.question, workflow: c.workflow, pin_settings: !!S.savePin, sheet: (S.form.elements.namedItem('sheet') || {}).value || '' } });
    S.saved = { name: r.workflow.name, slug: r.workflow.slug };
    S.saving = false;
    try { S.det = { ...S.det, ...(await ctx.api(`/api/setup/${encodeURIComponent(S.token)}`)) }; } catch { /* the chips stay as they were */ }
    ctx.toast(`Saved the workflow “${r.workflow.name}”.`);
  } catch (e) { ctx.toast(String(e.message || e), true); }
  S.busy = false;
  draw();
  const f = $('.ss-saved a', S.dlg) || $('[data-ss="start"]', S.dlg); if (f) f.focus();
}

function choose(c, redraw = true) {
  S.choice = c;
  if (!redraw) {
    S.dlg.querySelectorAll('.ss-opt').forEach((b) => { b.classList.remove('on'); b.setAttribute('aria-checked', 'false'); b.tabIndex = -1; });
    S.dlg.querySelectorAll('.ss-wf').forEach((b) => { b.classList.remove('on'); b.setAttribute('aria-pressed', 'false'); });
    const own = $('.ss-own', S.dlg); if (own) own.classList.toggle('on', c.kind === 'own');
    return;
  }
  draw();
}

function onClick(e) {
  if (e.target === S.dlg) { S.dlg.close(); return; }       // the backdrop
  const t = e.target.closest('[data-ss],[data-ss-q],[data-ss-wf],[data-ss-who]');
  if (!t) return;
  if (t.dataset.ssWho) { S.decide = t.dataset.ssWho; draw(); const b = $(`[data-ss-who="${t.dataset.ssWho}"]`, S.dlg); if (b) b.focus(); return; }
  if (t.dataset.ssQ !== undefined) {
    choose({ kind: 'q', i: +t.dataset.ssQ });
    if (e.detail === 0) $(`[data-ss-q="${t.dataset.ssQ}"]`, S.dlg).focus();     // keyboard: keep the focus on it
    return;
  }
  if (t.dataset.ssWf) { const same = S.choice && S.choice.kind === 'wf' && S.choice.slug === t.dataset.ssWf; choose(same ? { kind: 'q', i: 0 } : { kind: 'wf', slug: t.dataset.ssWf }); return; }
  const a = t.dataset.ss;
  if (a === 'close') S.dlg.close();
  else if (a === 'skip') start(true);
  else if (a === 'save-setup') {
    const D = S.det, title = ((S.form.elements.namedItem('title') || {}).value || '').trim();
    if (!S.saveName) S.saveName = title || `${D.label && D.assay ? D.label : 'Analysis'} setup`;
    S.saving = true; draw();
    const n = $('#ss-save-name', S.dlg); if (n) { n.focus(); n.select(); }
  } else if (a === 'save-cancel') { S.saving = false; draw(); const b = $('[data-ss="save-setup"]', S.dlg); if (b) b.focus(); }
  else if (a === 'save-confirm') saveSetup();
  else if (a === 'open-saved') { e.preventDefault(); const href = t.getAttribute('href'); S.dlg.close(); location.hash = href; }
}

function onKey(e) {
  const t = e.target;
  if (t.matches('.ss-opt') && ['ArrowDown', 'ArrowUp'].includes(e.key)) {
    e.preventDefault();
    const opts = [...S.dlg.querySelectorAll('.ss-opt')];
    const i = opts.indexOf(t) + (e.key === 'ArrowDown' ? 1 : -1);
    if (i >= opts.length) { $('#ss-own', S.dlg).focus(); return; }
    if (i >= 0) { choose({ kind: 'q', i }); $(`[data-ss-q="${i}"]`, S.dlg).focus(); }
  }
  if (t.id === 'ss-own' && e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); start(); }
  if (t.id === 'ss-save-name' && e.key === 'Enter') { e.preventDefault(); saveSetup(); }
  if (t.id === 'ss-save-name' && e.key === 'Escape') { e.preventDefault(); S.saving = false; draw(); }
}

async function start(skip = false) {
  if (!S || S.busy || !S.token) return;
  const ctx = S.ctx, f = S.form, D = S.det, ch = S.choice || {};
  let question = null, workflow = null;
  if (!skip) {
    if (ch.kind === 'q') question = D.suggestions[ch.i];
    else if (ch.kind === 'own') question = S.own.trim() || null;
    else if (ch.kind === 'wf') workflow = ch.slug;
  }
  const v = (n) => ((f.elements.namedItem(n) || {}).value || '').trim();
  S.busy = true; draw();
  let r;
  const manual = S.decide === 'manual' && !skip;
  try {
    r = manual
      // "I'll do it myself": the files open in the bench with no step yet, and no model (web_manual.py)
      ? await ctx.api(`/api/setup/${encodeURIComponent(S.token)}/manual`, { method: 'POST', json: { title: v('title'), sheet: (f.elements.namedItem('sheet') || {}).value || '' } })
      : await ctx.api(`/api/setup/${encodeURIComponent(S.token)}/start`, { method: 'POST', json: {
        title: v('title'), sheet: (f.elements.namedItem('sheet') || {}).value || '', question, workflow,
        base_url: v('base_url') || null, model: v('model') || null, checkpoints: true,
        decide: ['assisted', 'auto'].includes(S.decide) ? S.decide : null, ...(S.auto ? { mode: 'auto' } : {}) } });
  } catch (e) { S.busy = false; draw(); ctx.toast(e.message, true); return; }
  S.dlg.close();
  ctx.done();
  await ctx.loadRuns();
  ctx.go(`#/run/${encodeURIComponent(r.id)}/${manual ? 'analysis' : 'steps'}`);
}
