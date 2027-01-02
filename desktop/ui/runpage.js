// The analysis page: the five stages in three panes, per-analysis data, the figure panel, the run details drawer.
// Split out of app.js (the shell): it shares the shell's state and helpers through app.js's exports.
import { $, DESKTOP, api, duration, fullWhen, main, prefs, route, state, statusMark, statusOf, tabFinal } from './app.js';
import { STAGE_NAMES, loadHistory, loadProviders, renderComposer, startEditPolling } from './runcomposer.js';
import { esc } from './lib/dom.js';
import { focusHtml } from './start.js';
import { icon } from './icons.js';
import { loadRunEnvironment } from './environment.js';
import { mountImportedBanner } from './gallery.js';
import { offerWorkflowSteps, runMenuButton } from './workflows.js';
import { paintRunLight } from './status.js';
import { renderQuestion, tabFiles, tabSteps } from './runhistory.js';
import { renderReview } from './checkpoints.js';
import { renderStrand } from './stagestrand.js';
import { stageAnalysis, stageLabel, stageRaw, stageResults } from './runstages.js';
import { wantsBench } from './bench.js';
import { wantsBoard } from './flowboard.js';
import { wantsScrnaBoard } from './scrnaboard.js';

// ------------------------------------------------------------------ analysis page: five stages, three panes (§2.2-2.4)
const STAGES = [['raw', 'Raw data', 'file'], ['label', 'Labels', 'tag'], ['analysis', 'Analysis', 'route'],
  ['results', 'Results', 'chart-column'], ['figures', 'Figures', 'image']];
// older links (and the walk-through) use the old tab names; "labeling" and "labels" name the Labels stage (without
// them, #/run/<id>/labeling fell through to the default stage and a finished run showed Results)
const STAGE_ALIAS = { report: 'results', findings: 'results', methods: 'results', chat: 'results', final: 'figures',
  steps: 'analysis', figures: 'figures', files: 'raw', labeling: 'label', labels: 'label', raw_data: 'raw' };
const scroller = () => $('.ascroll') || main();

async function loadRun(id, fresh = false) {
  let d;
  try { d = await api(`/api/runs/${encodeURIComponent(id)}`); } catch (e) {
    if (state.route.id === id) main().innerHTML = `<div class="page"><div class="error-box">Could not open this analysis: ${esc(e.message)}</div></div>`;
    return;
  }
  if (state.route.view !== 'run' || state.route.id !== id) return;
  const sig = JSON.stringify([d.status, d.steerable, (d.pending_messages || []).length, d.question, d.review && d.review.id, (d.reviews || []).length, d.steps.length, d.messages.length, d.findings, d.figures.length, d.files.length, !!d.report_html, d.error, d.title]);
  if (!fresh && sig === state.runSig) return;
  const wasLive = !!(state.run && state.run.id === id && (state.run.status === 'running' || state.run.status === 'queued') && d.status !== state.run.status);
  state.run = d; state.runSig = sig;
  if (fresh || !state.analysis || !state.analysis.runs.includes(id)) {
    try { state.analysis = await api(`/api/runs/${encodeURIComponent(id)}/analysis`); } catch { state.analysis = null; }
  }
  if (fresh || wasLive || !state.versions || state.versions.key !== akey()) {
    if (!state.versions || state.versions.key !== akey()) state.historyOpen = false;   // the drawer belongs to one analysis
    await loadVersions();
    await loadHistory();
    try { state.edit = await api(aurl(akey(), '/edit')); } catch { state.edit = null; }
    if (state.edit && (state.edit.current || (state.edit.queue || []).length)) startEditPolling();
  }
  if (state.route.view !== 'run' || state.route.id !== id) return;
  if (!state.providers) loadProviders().then(() => { if (state.run && state.route.view === 'run' && $('#composer-wrap')) renderComposer(state.run, stageOf(state.route, state.run)); });
  renderRun(fresh || wasLive);
}

function stageOf(route, d) {
  const t = STAGE_ALIAS[route.tab] || route.tab;
  if (STAGES.some(([k]) => k === t)) return t;
  if (d.review && d.review.kind === 'labels_sheet') return 'label';
  if (d.status === 'running' || d.status === 'queued') return 'analysis';
  return d.report_html ? 'results' : 'analysis';
}
const DATA_CHECK = /file|duplicate|saturat|signal|missing|panel|intake|empty|unusual|channel|well|focus|coverage|illumination/;
function dataChecks(d) { return d.findings.filter((f) => DATA_CHECK.test(f.code || '') && f.severity !== 'info'); }
function stageMarks(d) {
  const live = d.status === 'running' || d.status === 'queued';
  const openBlock = d.findings.some((f) => f.severity === 'block' && !f.acknowledged);
  const groups = Object.values(d.conditions || {}).some((c) => Object.keys(c || {}).some((k) => !['subject', 'sample'].includes(k)));
  const finalDone = (d.files || []).some((f) => f.startsWith('final_figures/') || f === 'final_figures');
  const rk = d.review && d.review.kind;
  const v = curVersion();
  const stale = v && v.run === d.id ? (v.stale || []) : [];
  const m = {
    raw: dataChecks(d).some((f) => !f.acknowledged) ? 'attn' : 'done',
    label: rk === 'labels_sheet' ? 'attn' : groups || d.files.includes('labels.json') ? 'done' : (d.report_html || live ? 'attn' : ''),
    analysis: rk === 'plan' ? 'attn' : live ? 'live' : d.review || d.question ? 'attn' : d.status === 'finished' ? 'done' : (d.status === 'error' || d.status === 'stopped') ? 'attn' : '',
    results: d.report_html ? (openBlock ? 'attn' : 'done') : '',
    figures: finalDone ? 'done' : '',
  };
  for (const k of stale) m[k] = 'stale';
  return m;
}
// which stages are done, for the strand's parted chains (attention is separate: a done stage can still need a look)
function stageComplete(d, marks) {
  const live = d.status === 'running' || d.status === 'queued';
  const rk = d.review && d.review.kind;
  const finished = d.status === 'finished' || !!d.report_html;
  return {
    raw: true,
    label: rk !== 'labels_sheet' && (marks.label === 'done' || (finished && marks.label !== 'stale') || (live && rk !== 'labels_sheet' && d.steps.length > 3)),
    analysis: finished && rk !== 'plan' && marks.analysis !== 'stale',
    results: !!d.report_html && marks.results !== 'stale',
    figures: marks.figures === 'done',
  };
}
function figPanelOpen(d, stage) {
  const key = (state.analysis && state.analysis.key) || d.id;
  const manual = prefs.get(`figpanel.${key}`, null);
  if (manual !== null) return manual;
  if (stage === 'analysis' && (wantsBench(d) || wantsBoard(d) || wantsScrnaBoard(d))) return false;   // the bench takes the width
  if (stage === 'results') {      // the headline card carries the figure; the panel opens when an edit changes the figure
    const ed = state.edit && state.edit.current, nm = state.newMarks[akey()];
    return !!((ed && ed.target && ed.target.stage === 'figures' && ['running', 'waiting'].includes(ed.status)) || (nm && !nm.seen && nm.stages.includes('figures')));
  }
  // an empty pane is not kept open: it appears once there is a figure to show (the run has stored results)
  return stage === 'analysis' && (d.files || []).includes('artifacts.json') && !['running', 'queued', 'waiting'].includes(d.status);
}

function renderRun(fresh) {
  const d = state.run;
  const stage = stageOf(state.route, d);
  const a = state.analysis || {};
  let root = $('#run-root');
  if (!root || fresh || root.dataset.stage !== stage) {
    // the workspace (DESIGN-SYSTEM-2 "Layout"): the title and the stage strand, the stage content with its own scroll
    // (and the figure pane), and the docked composer as the last row, never over the content
    main().innerHTML = `<div class="apage" id="run-root" data-stage="${stage}">
      <header class="ahead">
        <div class="ahead-top"><div class="ahead-title"><div class="crumb" id="run-crumb"></div><h1 id="run-title"></h1><div id="run-focus"></div></div>
          <div class="ahead-actions" id="run-actions"></div></div>
        <nav class="strand" id="run-tabs" aria-label="Stages of this analysis"></nav>
      </header>
      <div class="abody">
        <section class="amain" aria-label="${esc(STAGE_NAMES[stage] || 'Stage')}">
          <div class="ascroll"><div class="acol ${stage === 'figures' ? 'wide' : ''}">
            <div class="status-line" id="run-meta"></div><div id="run-imported"></div><div id="run-error"></div><div id="run-question"></div><div id="run-review"></div>
            <div id="run-body"></div></div></div>
        </section>
        <aside class="figpanel" id="figpanel" hidden aria-label="Figure"></aside>
      </div>
      <div class="composer-wrap" id="composer-wrap"></div>
    </div>`;
    root = $('#run-root');
  }
  $('#run-crumb').innerHTML = a.project ? `<a href="#/project/${encodeURIComponent(a.project.id)}">${esc(a.project.name)}</a>` : 'Inbox';
  $('#run-title').textContent = (a.key || '').startsWith('run:') && a.name ? a.name : d.title;   // a chain of versions keeps its first name
  paintRunLight($('#run-title'), d);                         // its status light after the title (status.js)
  $('#run-focus').innerHTML = focusHtml(d, esc);              // the start sheet's question (start.js)
  mountImportedBanner($('#run-imported'), d);                 // the first run of an imported workflow (gallery.js)
  const open = figPanelOpen(d, stage);
  const V = state.versions, cv = curVersion();
  $('#run-actions').innerHTML = `
    ${V && V.versions.length > 1 ? `<a class="chip" href="#/history/${encodeURIComponent(akey())}" title="Versions and history of this analysis">${icon('history', 15)}Version ${cv ? cv.n : '–'} of ${V.versions.length}</a>` : ''}
    ${DESKTOP ? `<button type="button" class="icon-btn" data-act="export" aria-label="Export this analysis">${icon('share', 18)}</button>`
      : `<a class="icon-btn" href="${state.api}/api/runs/${encodeURIComponent(d.id)}/archive" aria-label="Download this analysis (.zip)" title="Download (.zip)">${icon('share', 18)}</a>`}
    <button type="button" class="icon-btn" data-act="run-details" aria-label="Run details" title="Run details">${icon('info', 18)}</button>
    <button type="button" class="icon-btn ${open ? 'on' : ''}" data-act="toggle-figpanel" aria-label="${open ? 'Hide' : 'Show'} the figure panel" aria-pressed="${open}" title="Figure panel">${icon('panel-right', 18)}</button>
    ${runMenuButton(d)}`;                                     // ⋯: Save as workflow… (workflows.js)
  const marks = stageMarks(d);
  const nm = state.newMarks[akey()];
  if (nm && !nm.seen && nm.stages.includes(stage)) (nm.viewed ||= new Set()).add(stage);
  const ed = state.edit && state.edit.current;
  const complete = stageComplete(d, marks);
  renderStrand($('#run-tabs'), STAGES.map(([k, label]) => {          // the stage strand (stagestrand.js)
    const isNew = !!(nm && !nm.seen && nm.stages.includes(k) && !(nm.viewed && nm.viewed.has(k)));
    const editing = ed && ed.target && ed.target.stage === k && ['running', 'waiting'].includes(ed.status);
    // a run waiting at a checkpoint is not running ahead of it: only the stage that waits says so
    const waiting = d.review && marks[k] === 'live';
    return { key: k, label, href: `#/run/${encodeURIComponent(d.id)}/${k}`, current: k === stage, complete: complete[k],
      state: editing ? 'live' : marks[k] === 'done' || waiting ? '' : marks[k] || '', isNew };
  }));
  const s = statusOf(d), m = d.meta || {};
  const meta = [statusMark(s)];
  if (d.started) meta.push(`<span title="${esc(fullWhen(d.started))}">${esc(fullWhen(d.started))}</span>`);
  if ((d.files || []).includes('manual.json')) meta.push(`<span>${m.ai_reason || (m.actors && (m.actors.ai || m.actors.ai_confirmed)) || d.status === 'running' ? 'Built by hand, with the AI' : 'Built by hand, no model'}</span>`);
  if (d.parent) meta.push(`<span>New version of <a href="#/run/${encodeURIComponent(d.parent)}">an earlier one</a>${m.mode === 'regate' ? ' (changed by you, no model)' : m.mode === 'manual' ? ' (continued by hand)' : ''}</span>`);
  if (cv && cv.run !== d.id) meta.push(`<span><b>Not the current version.</b> <a href="#/run/${encodeURIComponent(cv.run)}/${stage}">Open version ${cv.n}</a></span>`);
  else if ((d.versions || []).length && !cv) meta.push(`<span>Newer: ${d.versions.map((v) => `<a href="#/run/${encodeURIComponent(v.id)}">${esc(v.title || v.id)}</a>`).join(', ')}</span>`);
  $('#run-meta').innerHTML = meta.join('');
  $('#run-error').innerHTML = d.error ? `<div class="error-box">${esc(d.error)}</div>` : '';
  renderQuestion(d);
  renderReview(d);
  const fp = $('#figpanel');
  fp.hidden = !open;
  if (open && (fresh || !fp.dataset.run || fp.dataset.run !== d.id)) renderFigPanel(d);
  renderComposer(d, stage);
  offerWorkflowSteps(d);              // a run of a workflow with no steps yet: offer to keep its steps (workflows.js)
  const body = $('#run-body');
  const keep = scroller().scrollTop;
  const atBottom = scroller().scrollTop + scroller().clientHeight >= scroller().scrollHeight - 40;
  if (stage === 'figures') { if (fresh || !$('#final-root', body)) tabFinal(body, d); return; }
  if (stage === 'raw') { if (fresh || !$('#raw-root', body)) stageRaw(body, d); return; }
  if (stage === 'analysis') stageAnalysis(body, d);
  else if (stage === 'label') stageLabel(body, d);
  else stageResults(body, d, fresh);
  const live = d.status === 'running' || d.status === 'queued';
  if (stage === 'analysis' && live && (fresh || atBottom) && !d.review && !d.question) scroller().scrollTop = scroller().scrollHeight;
  else if (!fresh) scroller().scrollTop = keep;
}

// ---- per-analysis data for Phase 2: versions, the live edit, the figure (§4.3, §4.4)
const akey = () => (state.analysis && state.analysis.key) || (state.run ? `run:${state.run.id}` : '');
const aurl = (key, rest = '') => `/api/analyses/${encodeURIComponent(key)}${rest}`;
async function loadVersions() {
  const key = akey();
  if (!key) return null;
  try { state.versions = await api(aurl(key, '/versions')); } catch { state.versions = null; }
  return state.versions;
}
const curVersion = () => (state.versions && state.versions.versions.find((v) => v.is_current)) || null;
const SAMPLE_PALETTE = ['#0072B2', '#E69F00', '#009E73', '#CC79A7', '#56B4E9', '#D55E00', '#F0E442', '#000000'];
const CONTROL_ROLES = ['none', 'unstained', 'FMO', 'isotype', 'blank', 'standard'];
const DESIGNS = { two_group: "Welch's t-test", multi_group: "one-way ANOVA with Tukey's test", paired: 'paired t-test' };
// the test chosen from the labels, as stats.choose_design does it on the server (shown live while labels are edited)
function chooseDesign(labels, override) {
  const use = Object.entries(labels || {}).filter(([, l]) => l.group && (l.control || 'none') === 'none' && (l.replicate || 'biological') !== 'technical');
  const groups = [...new Set(use.map(([, l]) => String(l.group)))].sort();
  const n = Object.fromEntries(groups.map((g) => [g, use.filter(([, l]) => String(l.group) === g).length]));
  const pairs = {};
  for (const [, l] of use) if (l.pair) (pairs[l.pair] ||= []).push(String(l.group));
  const paired = groups.length === 2 && Object.keys(pairs).length >= 2 && Object.values(pairs).every((v) => v.slice().sort().join() === groups.join());
  if (groups.length < 2) return { design: null, sentence: groups.length ? `Only one group (${groups[0]}) is labeled, so there is nothing to compare it with.` : 'No groups are labeled, so there is nothing to compare: label each sample’s group or condition and a test is chosen for you.' };
  const design = DESIGNS[override] ? override : paired ? 'paired' : groups.length === 2 ? 'two_group' : 'multi_group';
  let s = DESIGNS[override] ? `You chose the ${DESIGNS[design]}.` : {
    two_group: `Two groups (${groups[0]} and ${groups[1]}) of independent samples, so Welch’s t-test, which does not assume the two groups vary equally.`,
    multi_group: `${groups.length} groups (${groups.join(', ')}), so a one-way ANOVA, then Tukey’s test to compare each pair without inflating false positives.`,
    paired: `Each sample in ${groups[0]} is paired with one in ${groups[1]} (same subject), so a paired t-test, which compares the differences within each pair.` }[design];
  const small = groups.filter((g) => n[g] < 3);
  if (small.length) s += ` ${small.join(', ')} ${small.length === 1 ? 'has' : 'have'} fewer than 3 samples, so no p-value will be computed; the values are shown per sample.`;
  return { design, test: DESIGNS[design], groups, n, sentence: s };
}

// ---- figure panel (§2.4, §4.3, §4.4): the main panel, panels from chat, the live mark and Before / After
async function renderFigPanel(d) {
  const fp = $('#figpanel');
  if (!fp) return;
  fp.dataset.run = d.id;
  const key = akey();
  const ed = state.edit && state.edit.current;
  const editing = ed && ed.target && ed.target.stage === 'figures' && ['running', 'waiting'].includes(ed.status);
  const mark = state.newMarks[key];
  const canBA = mark && mark.parent && mark.stages.includes('figures');
  const ba = canBA ? (state.beforeAfter || 'after') : 'after';
  fp.innerHTML = `<div class="figpanel-head"><b>Figure</b>${editing ? '<span class="pill">● Editing</span>' : canBA ? `<div class="seg small" role="group" aria-label="Before or after the last change">
      <button type="button" data-ba="before" class="${ba === 'before' ? 'on' : ''}">Before</button><button type="button" data-ba="after" class="${ba === 'after' ? 'on' : ''}">After</button></div>`
    : `<a href="#/run/${encodeURIComponent(d.id)}/figures">Open in Figures ${icon('chevron-right', 14)}</a>`}</div>
    <div class="figpanel-body" id="figpanel-body"><p class="empty">Drawing from the stored results…</p></div>`;
  if (!d.files.includes('artifacts.json') || d.status === 'running' || d.status === 'queued') {
    $('#figpanel-body').innerHTML = `<p class="empty">${d.status === 'running' || d.status === 'queued' ? 'The figure is drawn when the analysis finishes.' : 'The figure appears when there are stored results.'}</p>`;
    fp.dataset.run = ''; return;
  }
  try {
    const n = ba === 'before' ? mark.parent : null;
    const m = await api(aurl(key, `/figure${n ? `?n=${n}` : ''}`));
    const b = $('#figpanel-body'); if (!b) return;
    const bust = `?v=${m.version}-${Date.now() % 100000}`;
    const isNew = (letter) => !editing && ba === 'after' && mark && !mark.seen && mark.version === m.version && (mark.panels || []).includes(letter);
    const card = (p, chat) => `<div class="figcard ${isNew(p.letter) ? 'is-new' : ''}" data-panel="${esc(p.letter || '')}">${isNew(p.letter) ? '<span class="badge">New, just now</span>' : ''}
        <img src="${esc(state.api + p.url)}${bust}" alt="${esc(p.title || '')}"></div>${chat ? `<p class="legend"><b>${esc(p.letter)}</b> ${esc(p.legend || '')}</p>` : ''}`;
    const live = editing ? `<div class="figcard live-mark" aria-live="polite"><span class="edit-label">${esc((ed.steps.find((s) => s.state === 'running') || {}).label || 'Changing the figure…')}</span>
        <div class="live-preview"><span class="spinner" aria-hidden="true"></span><span>Preview: appears for real when the edit finishes</span></div></div>` : '';
    b.innerHTML = `<div class="${editing ? 'dim-rest' : ''}">${m.primary ? card(m.primary, false) + `<p class="legend">${esc(m.primary.legend)}</p>` : '<p class="empty">No per-sample results to draw.</p>'}
      ${m.panels.map((p) => card(p, true)).join('')}</div>${live}
      ${(m.check || []).length ? `<div class="fig-check"><b>Figure check</b>${m.check.map((c) => `<div class="fc-row">${c.ok ? '<span class="mark">✓</span>' : '<span class="bang">!</span>'}${esc(c.text)}</div>`).join('')}</div>` : ''}
      ${mark && !mark.seen && !editing ? '<p class="hint">What the last edit changed stays outlined until you look at it or send the next message.</p>' : ''}`;
    if (mark && !mark.seen && mark.version === m.version && ba === 'after') setTimeout(() => { if (state.newMarks[key] === mark) { mark.seenFig = true; } }, 4000);
  } catch (e) { const b = $('#figpanel-body'); if (b) b.innerHTML = `<p class="empty">${esc(e.message)}</p>`; }
}

// ---- run details drawer (§2.3): the agent's internals, closed by default
function openRunDetails() {
  const d = state.run, m = d.meta || {};
  closeRunDetails();
  const sc = document.createElement('div'); sc.className = 'scrim'; sc.id = 'details-scrim'; sc.dataset.act = 'close-details';
  const dr = document.createElement('aside'); dr.className = 'drawer'; dr.id = 'run-details'; dr.setAttribute('aria-label', 'Run details');
  dr.innerHTML = `<div class="drawer-head"><b>Run details</b><button type="button" class="icon-btn" data-act="close-details" aria-label="Close">${icon('x', 18)}</button></div>
    <div class="drawer-body">
      <dl class="kv"><dt>Status</dt><dd>${statusMark(statusOf(d))}${m.reason && m.reason !== 'finished' ? `, ${esc(m.reason)}` : ''}</dd>
        <dt>Model</dt><dd class="mono">${esc(d.model || '–')}</dd>
        <dt>Turns</dt><dd>${m.turns ?? '–'}</dd>
        <dt>Tool calls</dt><dd>${m.tool_calls ?? '–'}</dd>${m.wall_s ? `<dt>Time</dt><dd>${duration(m.wall_s)}</dd>` : ''}
        <dt>Citations</dt><dd>${m.report ? `${m.report.citations}${m.report.unverified_numbers ? `, ${m.report.unverified_numbers} unverified numbers` : ''}` : '–'}</dd>
        <dt>Reviews by you</dt><dd>${(d.reviews || []).length}</dd>
        <dt>Version</dt><dd>${curVersion() ? `${curVersion().n} of ${state.versions.versions.length}` : '–'}</dd>
        <dt>Run</dt><dd class="mono">${esc(d.id)}</dd>
        <dt>Folder</dt><dd class="mono">${esc(d.path || '')}</dd></dl>
      <div class="slabel">Steps</div>${tabSteps(d)}
      <div class="slabel">Files</div>${tabFiles(d)}
      <div id="run-env-slot"><p class="hint">Reading the environment it ran in…</p></div>
    </div>`;
  document.body.append(sc, dr);
  dr.querySelector('.icon-btn').focus();
  loadRunEnvironment($('#run-env-slot'), d.id, api);      // the environment it ran in, the rebuild command (environment.js)
}
function closeRunDetails() { $('#run-details')?.remove(); $('#details-scrim')?.remove(); }
// the Figures stage's file list: the same groups as Run details, below the figure editor
function mountFileGroups(container, d) {
  container.querySelector(':scope > .og-section')?.remove();
  const s = document.createElement('section');
  s.className = 'og-section';
  s.innerHTML = `<h2 class="section-title">Files of this analysis</h2>${tabFiles(d, { where: 'figures', defaultOpen: ['figures'] })}`;
  container.append(s);
}

// the page's handlers and hooks of this part, installed by app.js where they always were (same order)
function installRunpage2() {
  document.addEventListener('click', (e) => {
    const t = e.target.closest('[data-ba]');
    if (!t) return;
    state.beforeAfter = t.dataset.ba; renderFigPanel(state.run);
  });
}

export { CONTROL_ROLES, DESIGNS, SAMPLE_PALETTE, akey, aurl, chooseDesign, closeRunDetails, curVersion, dataChecks, figPanelOpen, installRunpage2, loadRun, loadVersions, mountFileGroups, openRunDetails, renderFigPanel, renderRun, scroller, stageOf };
