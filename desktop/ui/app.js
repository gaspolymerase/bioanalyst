// BenchAnalyst desktop interface. Plain ES module, no build step, no remote resources.
import { CARD_KINDS, bindCards, collectCard, renderCard } from './review_cards.js';
import { icon } from './icons.js';
import { mountFigureEditor } from './figeditor.js';
import { mountLabeling } from './labeling.js';
import { bindStartSheet, focusHtml, openStartSheet } from './start.js';
import { mountFlowBoard, wantsBoard } from './flowboard.js';
import { mountScrnaBoard, wantsScrnaBoard } from './scrnaboard.js';
import { mountBench, wantsBench } from './bench.js';   // the Analysis stage of a finished analysis (the bench)
import './manual.js';                                  // building an analysis by hand in the bench (its hooks)
import { decideCard, takeOverBar } from './whodecides.js';   // who decides: the decide card, taking over an AI run
import { renderPublic, renderReproduce, reproductionCard } from './public.js';
import { renderBioManager, biomanagerCard, connection as biomanagerConnection, markDot as biomanagerDot, openLink } from './biomanager.js';
import { mountAdjustEffect } from './adjust.js';
import { offerWorkflowSteps, renderWorkflowEditor, renderWorkflowList, runMenuButton, showSaveWorkflow } from './workflows.js';
import { approveCustomCode, bindCustomStep, customBadge, customProvenanceHtml, customReviewCard, customWorkflowHint, isApprovalError } from './customstep.js';
import { bindPackageCard, packageCard } from './package_card.js';   // an extra Python package to approve (tools_packages.py)
import { mountImportedBanner, renderImportPreview } from './gallery.js';
import { loadRunEnvironment, withEnvConfirm } from './environment.js';
import { attachmentContext, bindComposer, hasStageHandler, renderComposer as mountComposer, setContext } from './composer.js';
import { renderStrand } from './stagestrand.js';
import { mountRawData } from './rawdata.js';
import { bindAsk, followRun, routeMessage, syncStrip } from './ask.js';   // questions on every stage, the thinking strip
import { groupBadge, paintRunLight, statusChip, statusKey, statusLight } from './status.js';   // the status lights
import { initAttention, observeTree } from './attention.js';   // alerts when an analysis you are not viewing needs you
import { outputListHtml } from './outputs.js';                 // an analysis's files in four groups
import { bindTreeFolders, folderAddButton, groupInner, rowMenuButton } from './treefolders.js';   // folders in the sidebar tree
import { mountExperiment } from './experiment.js';   // the experiment page (header, at a glance, start, files)
import { mountEnvCard } from './envcard.js';          // the analysis environment card (experiment page, Raw data)
import { renderSchematicEditor, renderSchematicsList } from './schematics.js';   // schematics: designs, maps, models, covers

// The app's name, in one place (REDESIGN.md §1): the UI shows it from here.
export const APP_NAME = 'BioAnalyst';
// In the desktop app (Tauri) the Rust shell owns the Python backend and tells us its URL and
// token, and pushes "runs-changed" events from a file watcher on the runs folder. In a browser
// (served by `benchanalyst web` at /app/) the same page talks to its own origin and polls.

const TAURI = window.__TAURI__;
const DESKTOP = !!(TAURI && TAURI.core);
const invoke = (cmd, args) => TAURI.core.invoke(cmd, args);

const state = {
  api: DESKTOP ? '' : location.origin,
  token: null,
  backend: DESKTOP ? { status: 'starting' } : { status: 'ready' },
  runs: [],
  experiments: [],
  config: null,
  route: { view: '' },
  run: null,           // the run on screen (GET /api/runs/{id})
  runSig: '',
  chats: {},           // key -> [{q} | {a, meta} | {err}]
  chatBusy: {},
  conflicts: null,
  picked: [],          // new analysis: paths chosen with the native dialog
  draft: null,         // new analysis form values, kept across views
  endpointCheck: null,
  versions: null,      // the analysis's versions (GET /api/analyses/{key}/versions)
  history: null,       // its turns
  edit: null,          // the live edit: {current, queue, last}
  newMarks: {},        // key -> what the last edit changed: {version, stages, panels, parent, seen}
  providers: null,
  historyOpen: false,
  advanced: false,
};

// ------------------------------------------------------------------ utilities
const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const main = () => $('#main');
// a write into an element that a re-render or navigation removed goes into a throwaway element instead of throwing
const $h = (s) => $(s) || document.createElement('div');

async function api(path, opts = {}) {
  if (!state.api) throw new Error('The analysis backend is not running yet.');
  const headers = { ...(opts.headers || {}) };
  const method = (opts.method || 'GET').toUpperCase();
  if (state.token && method !== 'GET') headers['X-BenchAnalyst-Token'] = state.token;
  if (opts.json !== undefined) { headers['content-type'] = 'application/json'; opts.body = JSON.stringify(opts.json); }
  const r = await fetch(state.api + path, { method, headers, body: opts.body });
  const text = await r.text();
  let d = null;
  try { d = text ? JSON.parse(text) : null; } catch { d = { detail: text }; }
  if (!r.ok) {
    const det = d && (d.detail || d.error);
    const err = new Error((typeof det === 'string' ? det : det && det.message) || `HTTP ${r.status}`);
    err.status = r.status; err.data = d;          // e.g. a replay's environment check (environment.js)
    throw err;
  }
  return d;
}
const fileUrl = (id, rel) => `${state.api}/runs/${encodeURIComponent(id)}/files/${rel.split('/').map(encodeURIComponent).join('/')}`;
// custom analysis steps (customstep.js): its review card, code view and approvals call back into the app
bindCustomStep({ api, fileUrl, toast: (m, bad) => toast(m, bad), reload: (id) => loadRun(id), runId: () => state.run && state.run.id, go, loadRuns, withEnvConfirm });
bindPackageCard({ api, toast: (m, bad) => toast(m, bad), reload: (id) => loadRun(id), runId: () => state.run && state.run.id });

function when(ts) {
  if (!ts) return '';
  const d = new Date(ts * 1000), now = new Date();
  if (d.toDateString() === now.toDateString()) return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  return d.toLocaleDateString([], { month: 'short', day: 'numeric' });
}
function fullWhen(ts) {
  return ts ? new Date(ts * 1000).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : '';
}
function duration(s) {
  if (s == null) return '';
  if (s < 90) return `${Math.round(s)} s`;
  return `${Math.round(s / 60)} min`;
}
const STATUS = { queued: 'Queued', running: 'Running', waiting: 'Needs your answer', finished: 'Finished', stopped: 'Stopped', error: 'Error',
  open: 'In progress' };
// a run at a review card, a decide card or a question needs the scientist (status.js); the word comes with its light
function statusOf(r) { return statusKey(r); }
function statusMark(s) { return statusChip(s, STATUS[s] || s); }
function toast(msg, bad = false) {
  const b = $('#backend-banner');
  b.textContent = msg; b.className = 'banner' + (bad ? ' bad' : ''); b.hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => { b.hidden = true; }, bad ? 6000 : 3000);
}
function fmtValue(v, unit) {
  if (v == null || Number.isNaN(v)) return 'n/a';
  if (typeof v !== 'number') return String(v);
  let s;
  if (unit === '%' || unit === 'pct') s = v.toFixed(1);
  else if (Number.isInteger(v) && Math.abs(v) < 1e9) s = String(v);
  else if (Math.abs(v) >= 100) s = v.toFixed(0);
  else s = Number(v.toPrecision(3)).toString();
  return s + (unit === '%' || unit === 'pct' ? '%' : unit ? ` ${unit}` : '');
}

// ------------------------------------------------------------------ routing
function parseRoute() {
  const p = location.hash.replace(/^#\/?/, '').split('/').map(decodeURIComponent);
  if (p[0] === 'run' && p[1]) return { view: 'run', id: p[1], tab: p[2] || '' };
  if (p[0] === 'exp' && p[1]) return { view: 'exp', id: p[1], tab: p[2] || '' };
  if (p[0] === 'workflows' && p[1]) return { view: 'workflow', id: p[1] };
  if (p[0] === 'import' && p[1]) return { view: 'import', id: p[1] };          // a workflow package's preview (gallery.js)
  if (p[0] === 'project' && p[1]) return { view: 'project', id: p[1] };
  if (p[0] === 'projects') return { view: 'projects' };
  if (p[0] === 'public') return { view: 'public', db: p[1], acc: p[2] };              // public.js
  if (p[0] === 'biomanager') return { view: 'biomanager', id: p[1] };                // biomanager.js
  if (p[0] === 'reproduce' && p[1]) return { view: 'reproduce', id: p[1] };
  if (p[0] === 'history' && p[1]) return { view: 'history', id: p[1] };
  if (p[0] === 'settings') return { view: 'settings', tab: p[1] || '' };
  if (p[0] === 'schematics') return p[1] ? { view: 'schematic', id: p[1] } : { view: 'schematics' };   // schematics.js
  if (['new', 'chat', 'conflicts', 'library', 'workflows'].includes(p[0])) return { view: p[0] };
  return { view: '' };
}
function go(hash) { if (location.hash !== hash) location.hash = hash; else route(); }

async function route() {
  const r = parseRoute();
  const prev = state.route;
  state.route = r;
  closeInspector();
  closeRunDetails();
  markNav();
  if (state.backend.status !== 'ready') return renderBackendWait();
  if (r.view !== 'run') followRun(null);
  if (r.view === 'run') {
    if (prev.view !== 'run' || prev.id !== r.id) { state.run = null; state.runSig = ''; main().innerHTML = '<div class="page"><p class="empty">Loading…</p></div>'; }
    return loadRun(r.id, true);
  }
  if (r.view === 'new') return renderNew();
  if (r.view === 'chat') return renderLabChat();
  if (r.view === 'conflicts') return renderConflicts();
  if (r.view === 'settings') return renderSettings();
  if (r.view === 'library') return renderLibrary();
  if (r.view === 'projects') return renderProjects();
  if (r.view === 'project') return renderProject(r.id);
  if (r.view === 'exp') return renderExperiment(r.id, r.tab);
  if (r.view === 'workflows') return renderWorkflowList();                 // workflows.js
  if (r.view === 'public') return renderPublic(r);                         // public.js
  if (r.view === 'biomanager') return renderBioManager(r);                 // biomanager.js
  if (r.view === 'reproduce') return renderReproduce(r.id);
  if (r.view === 'workflow') return renderWorkflowEditor(r.id);
  if (r.view === 'import') return renderImportPreview(r.id);
  if (r.view === 'history') return renderHistoryPage(r.id);
  if (r.view === 'schematics') return renderSchematicsList();               // schematics.js
  if (r.view === 'schematic') return renderSchematicEditor(r.id);
  // default: the newest analysis, or the new-analysis form
  if (state.runs.length) return go(`#/run/${encodeURIComponent(state.runs[0].id)}`);
  return go('#/new');
}
function markNav() {
  const r = state.route;
  $('#nav-new').classList.toggle('on', r.view === 'new');
  for (const v of ['chat', 'conflicts', 'settings']) $(`#nav-${v}`).classList.toggle('on', r.view === v);
  $('#nav-library').classList.toggle('on', ['library', 'exp', 'projects', 'project'].includes(r.view));
  $('#nav-workflows').classList.toggle('on', r.view === 'workflows' || r.view === 'workflow' || r.view === 'import');
  $('#nav-public')?.classList.toggle('on', r.view === 'public' || r.view === 'reproduce');
  $('#nav-biomanager')?.classList.toggle('on', r.view === 'biomanager');
  $('#nav-schematics')?.classList.toggle('on', r.view === 'schematics' || r.view === 'schematic');
  renderRunList();
}

// ------------------------------------------------------------------ sidebar: projects tree (§2.1)
const ASSAY_ICON = { flow: 'chart-scatter', elisa: 'test-tube', platereader: 'grid-3x3', plate: 'grid-3x3', qpcr: 'assay-qpcr', scrna: 'assay-scrna',
  westernblot: 'assay-blot', gel: 'assay-gel', ihc: 'assay-ihc', if: 'microscope', image: 'microscope', ihc3d: 'box', bulkrna: 'assay-bulk',
  proteomics: 'assay-proteomics', multiplex: 'assay-multiplex', survival: 'assay-survival', calcium: 'activity', other: 'square-plus' };
function relTime(ts) {
  if (!ts) return '';
  const s = Date.now() / 1000 - ts;
  if (s < 60) return 'now';
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h`;
  if (s < 86400 * 30) return `${Math.floor(s / 86400)}d`;
  return new Date(ts * 1000).toLocaleDateString([], { month: 'short', day: 'numeric' });
}
const prefs = {
  get(k, d) { try { const v = localStorage.getItem(`ba.${k}`); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem(`ba.${k}`, JSON.stringify(v)); } catch { /* private mode */ } },
};
async function loadRuns() {
  if (state.backend.status !== 'ready') return;
  try {
    const [d, t] = await Promise.all([api('/api/runs'), api('/api/tree')]);
    state.runs = d.runs || [];
    state.experiments = d.experiments || [];
    state.tree = t;
    renderTree();
    observeTree(t);                       // what changed since the last read: alerts, the title count (attention.js)
  } catch (e) { /* the backend banner reports outages */ }
}
function analysisHref(a) {
  return a.latest ? `#/run/${encodeURIComponent(a.latest)}` : a.experiment ? `#/exp/${encodeURIComponent(a.experiment)}` : '#/';
}
// the row's status light (status.js): breathing while it works, amber when it needs you, a check until a finished run
// is opened, red when it stopped; `on` (the analysis is open) marks its newest run as seen
function stateMark(a, on = false) { return statusLight(a, on); }
function renderTree() {
  const el = $('#tree');
  if (!el) return;
  const t = state.tree;
  if (!t) { el.innerHTML = `<div class="side-empty">${state.backend.status === 'ready' ? 'Loading…' : ''}</div>`; return; }
  const f = ($('#run-filter').value || '').toLowerCase();
  const cur = state.route.view === 'run' ? state.route.id : state.route.view === 'exp' ? `exp:${state.route.id}` : null;
  const open = prefs.get('tree.open', {});
  const rows = (list) => list.filter((a) => !f || a.name.toLowerCase().includes(f)).map((a) => {
    const on = cur && (a.runs.includes(cur) || cur === a.key);
    return `<li><a class="an-row ${on ? 'on' : ''}" href="${analysisHref(a)}" draggable="true" data-key="${esc(a.key)}" title="${esc(a.name)}${a.n_versions > 1 ? `, ${a.n_versions} versions` : ''}">
      ${icon(ASSAY_ICON[a.assay] || 'flask-conical', 16)}<span class="aname">${esc(a.name)}</span>${stateMark(a, on)}<span class="atime">${relTime(a.updated)}</span></a>${rowMenuButton(a)}</li>`;
  }).join('');
  const block = (id, name, list, isInbox, href, extra = '') => {
    const isOpen = f ? true : open[id] !== undefined ? open[id] : (isInbox || list.some((a) => cur && (a.runs.includes(cur) || cur === a.key)) || list.length <= 6);
    const inner = groupInner(id, list, foldersOf(id), rows, { filtering: !!f });   // its folders, then the rest (treefolders.js)
    if (f && !inner) return '';
    return `<div class="tree-proj" data-drop="${esc(id)}">
      <div class="proj-row"><button type="button" class="chev" data-toggle="${esc(id)}" aria-label="${isOpen ? 'Collapse' : 'Expand'} ${esc(name)}" aria-expanded="${isOpen}">${icon(isOpen ? 'chevron-down' : 'chevron-right', 15)}</button>
        ${icon(isInbox ? 'inbox' : 'folder', 16)}<a class="pname" href="${href}" title="${esc(name)}">${esc(name)}</a>${extra}${groupBadge(list, isOpen)}<span class="pcount">${list.length}</span>${folderAddButton(id, name)}</div>
      ${isOpen ? `<ul class="an-list">${inner || '<li class="side-empty">Nothing here yet.</li>'}</ul>` : ''}</div>`;
  };
  const foldersOf = (id) => (id === '_inbox' ? t.inbox_folders : (t.projects.find((p) => p.id === id) || {}).folders) || [];
  const html = (t.inbox.length || (t.inbox_folders || []).length || !t.projects.length ? block('_inbox', 'Inbox', t.inbox, true, '#/') : '')
    + t.projects.map((p) => block(p.id, p.name, p.analyses, false, `#/project/${encodeURIComponent(p.id)}`,
      p.folder_missing ? '<span class="warn-mark" title="The folder is not available">!</span>' : '')).join('');
  el.innerHTML = html || '<div class="side-empty">No analysis matches.</div>';
}
const renderRunList = renderTree;   // older code calls this name
document.addEventListener('click', (e) => {
  const tg = e.target.closest('[data-toggle]');
  if (tg) { const open = prefs.get('tree.open', {}); const btn = tg; open[btn.dataset.toggle] = btn.getAttribute('aria-expanded') !== 'true'; prefs.set('tree.open', open); renderTree(); return; }
  if (e.target.closest('#side-collapse')) { const r = !$('#shell').classList.contains('rail'); prefs.set('rail', r); applyRail(); return; }
  if (e.target.closest('#side-search-btn')) { const s = $('#side-search'); s.hidden = !s.hidden; if (!s.hidden) $('#run-filter').focus(); else { $('#run-filter').value = ''; renderTree(); } }
});
function applyRail() {
  const r = prefs.get('rail', window.matchMedia('(max-width: 620px)').matches);   // a phone starts with the compact bar
  $('#shell').classList.toggle('rail', r);
  const b = $('#side-collapse');
  b.innerHTML = icon(r ? 'panel-left-open' : 'panel-left-close', 18);
  b.setAttribute('aria-label', r ? 'Expand the sidebar' : 'Collapse the sidebar');
}
// drag an analysis onto a project (or the Inbox): only the index changes, never the files
let dragKey = null;
document.addEventListener('dragstart', (e) => {
  const a = e.target.closest && e.target.closest('.an-row[data-key]');
  if (!a) return;
  dragKey = a.dataset.key; a.classList.add('dragging');
  e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', dragKey);
});
document.addEventListener('dragend', () => { dragKey = null; document.querySelectorAll('.dragging,.drop').forEach((x) => x.classList.remove('dragging', 'drop')); });
document.addEventListener('dragover', (e) => {
  const p = dragKey && e.target.closest && e.target.closest('.tree-proj[data-drop]');
  if (!p) return;
  e.preventDefault();
  document.querySelectorAll('.tree-proj.drop').forEach((x) => { if (x !== p) x.classList.remove('drop'); });
  p.classList.add('drop');
});
document.addEventListener('drop', async (e) => {
  const p = dragKey && e.target.closest && e.target.closest('.tree-proj[data-drop]');
  if (!p) return;
  e.preventDefault();
  const key = dragKey, pid = p.dataset.drop === '_inbox' ? null : p.dataset.drop;
  try { await api('/api/tree/move', { method: 'PUT', json: { key, project_id: pid } }); await loadRuns(); toast(pid ? 'Moved to the project (the files stay where they are).' : 'Moved to the Inbox.'); }
  catch (err) { toast(String(err.message || err), true); }
});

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
  return stage === 'analysis';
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

// ---- Raw data (§3.1)
// a grid of file previews and a large preview of the selected file (rawdata.js, previews from web_preview.py)
async function stageRaw(body, d) {
  await mountRawData(body, d, { api, base: state.api, esc, icon, checks: dataChecks(d), assay: (state.analysis || {}).assay,
    assayLabel: (a) => ASSAY_LABELS[a] || a, assayIcon: (a) => ASSAY_ICON[a] || 'flask-conical', setContext });
  // the environment this analysis ran in (its environment.json once it ends), below the files (envcard.js)
  const root = body.querySelector('#raw-root');
  if (root) {
    root.insertAdjacentHTML('beforeend', '<section class="rd-env" id="rd-env" aria-label="Analysis environment"></section>');
    mountEnvCard(root.querySelector('#rd-env'), { api, esc, run: d.id, assay: (state.analysis || {}).assay });
  }
}
function plateGrid(pm, cls, paint, groupOf = () => null, colorOf = () => null) {
  const wells = pm.wells || {};
  return `<div class="plate ${paint ? 'paint' : ''}" data-cols="${pm.cols.length}" role="grid" aria-label="Plate map">
    <span></span>${pm.cols.map((c) => `<span class="pcol">${c}</span>`).join('')}
    ${pm.rows.map((r) => `<span class="prow">${r}</span>${pm.cols.map((c) => {
      const w = wells[`${r}${c}`]; const g = w ? groupOf(w.name) : null; const col = w ? colorOf(g) : null;
      return `<button type="button" class="well ${w ? cls(w) : 'empty'} ${g ? 'grouped' : ''}" data-well="${r}${c}" ${w ? `data-sample="${esc(w.name)}"` : 'disabled'}
        title="${r}${c}${w ? `: ${esc(w.name)}${g ? `, ${esc(g)}` : ''}` : ': empty'}" ${col ? `data-gc="${col}"` : ''}>${w ? esc(w.name.length > 5 ? w.name.slice(0, 5) : w.name) : ''}</button>`;
    }).join('')}`).join('')}</div>`;
}

// ---- Labeling (§3.2, checkpoint 1)
async function stageLabel(body, d) {
  // the sheet with its bulk bar and assistant (labeling.js, redesign 3C)
  return mountLabeling(body, d, { api, esc, toast, prefs, aurl, akey, loadVersions, loadHistory, renderRun, loadRun, startEditPolling });
}
function groupsOf(rows) { return [...new Set(Object.values(rows).map((l) => l.group).filter(Boolean))].sort(); }
function drawLabels(d) {
  const L = state.labels, el = $('#label-root');
  if (!el || !L) return;
  const rows = L.rows, names = Object.keys(rows);
  const groups = groupsOf(rows);
  const gcol = Object.fromEntries(groups.map((g, i) => [g, SAMPLE_PALETTE[i % SAMPLE_PALETTE.length]]));
  const choice = chooseDesign(rows);
  const live = d.status === 'running' || d.status === 'queued';
  const v = curVersion();
  const stale = v && (v.stale || []).length && v.run === d.id;
  const head = L.waiting ? `<div class="checkpoint" role="status"><span class="bang">!</span><div class="grow"><b>Checkpoint: confirm the sample labels</b>
      <div class="hint">The agent pre-filled them from the sheet${d.review && d.review.note ? `: “${esc(d.review.note)}”` : ''}. Nothing is computed until you confirm.</div></div></div>`
    : stale ? `<div class="callout"><span class="bang">!</span><span class="grow">The labels changed, so Analysis, Results and Figures need a re-run.</span><button type="button" data-act="labels-rerun">Re-run now</button></div>` : '';
  const groupList = `<datalist id="group-list">${groups.map((g) => `<option value="${esc(g)}">`).join('')}</datalist>`;
  const table = names.length ? `<table class="labels-table edit" id="labels-table"><thead><tr><th>Sample</th><th>Group / condition</th><th>Replicate</th><th>Control role</th><th>Units</th><th>Pair</th></tr></thead><tbody>
    ${names.map((s) => { const l = rows[s]; return `<tr data-sample="${esc(s)}">
      <td><span class="sdot" data-bg="${gcol[l.group] || ''}" aria-hidden="true"></span>${esc(s)}</td>
      <td><input type="text" list="group-list" data-f="group" value="${esc(l.group || '')}" aria-label="Group of ${esc(s)}" placeholder="—"></td>
      <td><select data-f="replicate" aria-label="Replicate type of ${esc(s)}">${['biological', 'technical'].map((x) => `<option ${x === (l.replicate || 'biological') ? 'selected' : ''}>${x}</option>`).join('')}</select></td>
      <td><select data-f="control" aria-label="Control role of ${esc(s)}">${CONTROL_ROLES.map((x) => `<option ${x === (l.control || 'none') ? 'selected' : ''}>${x}</option>`).join('')}</select></td>
      <td><input type="text" data-f="units" value="${esc(l.units || '')}" aria-label="Units of ${esc(s)}" class="short"></td>
      <td><input type="text" data-f="pair" value="${esc(l.pair || '')}" aria-label="Pair or subject of ${esc(s)}" class="short" placeholder="—"></td></tr>`; }).join('')}</tbody></table>${groupList}`
    : '<p class="empty">No samples yet: they appear when the files are loaded.</p>';
  let plate = '';
  if (L.plate) {
    const groupOfSample = (n) => (rows[n] || {}).group || null;
    plate = `<div class="slabel">Plate map <span class="hint">· drag across wells to paint a group onto them</span></div>
      <div class="paint-bar" role="group" aria-label="Group to paint">${groups.map((g) => `<button type="button" class="paint-g ${L.paint === g ? 'on' : ''}" data-paint="${esc(g)}"><span class="sdot" data-bg="${gcol[g]}"></span>${esc(g)}</button>`).join('')}
        <input type="text" id="paint-new" placeholder="New group" aria-label="New group name" class="short"><button type="button" class="btn small" data-act="paint-add">Add</button>
        <button type="button" class="paint-g ${L.paint === '' ? 'on' : ''}" data-paint="">Clear</button></div>
      ${plateGrid(L.plate, (w) => w.role === 'standard' ? 'std' : (w.role === 'blank' || w.role === 'ntc') ? 'blank' : '', true, groupOfSample, (g) => gcol[g])}`;
  }
  el.innerHTML = `${head}${plate}<div class="slabel">Samples</div>${table}
    <div class="stats-choice" id="label-choice"><div class="slabel">Statistics</div><p>${esc(choice.sentence)}</p></div>
    <div class="stage-actions">${L.waiting ? '<button type="button" class="btn primary big" data-act="labels-confirm">Confirm labels</button><button type="button" class="btn" data-act="labels-reject">Send back…</button>'
      : live ? '<span class="hint">The agent is working; labels can be changed when it finishes.</span>'
        : `<button type="button" class="btn primary" data-act="labels-save-rerun">Save and re-run</button><button type="button" class="btn" data-act="labels-save">Save labels</button>
           <span class="hint">A new version; the analysis is re-run without the model.</span>`}</div>
    ${d.sheet ? `<details class="methods-block"><summary>${icon('chevron-right', 15)}Experiment sheet as read</summary><pre class="log">${esc(d.sheet)}</pre></details>` : ''}`;
}
function readLabelRow(tr) {
  const s = tr.dataset.sample, l = state.labels.rows[s];
  tr.querySelectorAll('[data-f]').forEach((i) => { l[i.dataset.f] = i.value.trim(); });
}
document.addEventListener('change', (e) => {
  const tr = e.target.closest('#labels-table tr[data-sample]');
  if (tr) { readLabelRow(tr); drawLabelsKeepFocus(); }
});
document.addEventListener('input', (e) => {
  const tr = e.target.closest('#labels-table tr[data-sample]');
  if (tr) { readLabelRow(tr); const c = chooseDesign(state.labels.rows); const p = $('#label-choice p'); if (p) p.textContent = c.sentence; }
});
function drawLabelsKeepFocus() {
  const a = document.activeElement, sel = a && a.closest('tr[data-sample]') ? [a.closest('tr').dataset.sample, a.dataset.f] : null;
  drawLabels(state.run);
  if (sel) { const x = document.querySelector(`#labels-table tr[data-sample="${CSS.escape(sel[0])}"] [data-f="${sel[1]}"]`); if (x) x.focus(); }
}
let painting = false;
function paintWell(btn) {
  const L = state.labels; if (!L || L.paint === null || !btn.dataset.sample) return;
  const s = btn.dataset.sample;
  if (!L.rows[s]) L.rows[s] = { group: '', replicate: 'biological', control: 'none', units: '', pair: '' };
  L.rows[s].group = L.paint;
  const g = groupsOf(L.rows), col = L.paint ? SAMPLE_PALETTE[g.indexOf(L.paint) % SAMPLE_PALETTE.length] : null;
  document.querySelectorAll(`.plate .well[data-sample="${CSS.escape(s)}"]`).forEach((w) => { w.classList.toggle('grouped', !!L.paint); if (col) w.style.setProperty('--gc', col); else w.style.removeProperty('--gc'); });
}
document.addEventListener('mousedown', (e) => { const w = e.target.closest('.plate.paint .well[data-sample]'); if (!w) return; e.preventDefault(); painting = true; paintWell(w); });
document.addEventListener('mouseover', (e) => { if (!painting) return; const w = e.target.closest('.plate.paint .well[data-sample]'); if (w) paintWell(w); });
document.addEventListener('mouseup', () => { if (painting) { painting = false; drawLabels(state.run); } });
document.addEventListener('keydown', (e) => { const w = e.target.closest && e.target.closest('.plate.paint .well[data-sample]'); if (w && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); paintWell(w); drawLabels(state.run); } });
async function labelsAct(act) {
  const L = state.labels, d = state.run;
  if (act === 'paint-add') { const v = $('#paint-new').value.trim(); if (v) { L.paint = v; const first = Object.keys(L.rows).find((s) => !L.rows[s].group); toast(`Painting “${v}”: drag across wells.`); drawLabels(d); } return; }
  if (act === 'labels-confirm') {
    await api(`/api/runs/${encodeURIComponent(d.id)}/review`, { method: 'POST', json: { decision: 'adjust', labels: L.rows, comment: '' } });
    toast('Labels confirmed. The agent plans the analysis next.'); L.waiting = false;
    setTimeout(() => loadRun(d.id), 300); return;
  }
  if (act === 'labels-reject') {
    const c = prompt('What is wrong with the labels? The agent reads this and proposes them again.');
    if (!c) return;
    await api(`/api/runs/${encodeURIComponent(d.id)}/review`, { method: 'POST', json: { decision: 'reject', comment: c } });
    toast('Sent back to the agent.'); setTimeout(() => loadRun(d.id), 300); return;
  }
  if (act === 'labels-save' || act === 'labels-save-rerun' || act === 'labels-rerun') {
    const rows = act === 'labels-rerun' ? (curVersion() ? (await api(aurl(akey(), `/versions/${curVersion().n}`))).labels : L.rows) : L.rows;
    const r = await api(aurl(akey(), '/labels'), { method: 'PUT', json: { labels: rows, rerun: act !== 'labels-save' } });
    if (act === 'labels-save') { toast('Saved as a new version. Analysis, Results and Figures need a re-run.'); await loadVersions(); renderRun(false); }
    else { toast('Re-running with the new labels…'); startEditPolling(); }
    void r;
  }
}

// ---- Analysis (§3.3, checkpoint 2)
async function stageAnalysis(body, d) {
  const live = d.status === 'running' || d.status === 'queued';
  const planWait = d.review && d.review.kind === 'plan';
  if (planWait) {
    if (!body.querySelector('#plan-root') || body.dataset.rid !== d.review.id) {
      body.dataset.rid = d.review.id; body.dataset.run = d.id;
      state.plan = { steps: JSON.parse(JSON.stringify(d.review.steps)), design: '', statistics: d.review.statistics, advanced: false };
      body.innerHTML = '<section id="plan-root"></section>';
    }
    return drawPlan(d);
  }
  // an analysis built by hand: the bench, also while the AI continues it (its steps appear there; manual.js)
  if ((d.files || []).includes('manual.json') && wantsBench(d)) return mountBench(body, { api, toast, fileUrl, run: d, akey: akey(), sendTurn, go, loadRuns });
  // a running analysis: its step-by-step detail stays folded (the thread above the composer follows it live, one line
  // per phase); it opens on click, and stays as the scientist left it
  if (live) {
    body.dataset.run = '';
    const n = d.steps.length;
    body.innerHTML = `${takeOverBar(d)}<details class="methods-block live-steps" id="live-steps" ${prefs.get('live.steps.open', false) ? 'open' : ''}>
      <summary>${icon('chevron-right', 15)}${n ? `${n} step${n === 1 ? '' : 's'} so far, with their results` : 'No steps yet'}</summary>${tabSteps(d)}</details>`;
    return;
  }
  // a finished analysis: the bench (bench.js): Steps | Result | Adjust, flow's working board inside it; the scRNA
  // cluster board when the scientist opened it from the bench
  if (wantsBench(d)) {
    if (wantsScrnaBoard(d) && prefs.get('scrna.view', null) === 'board') return mountScrnaBoard(body, { api, toast, fileUrl, run: d, akey: akey(), sendTurn, go, loadRuns });
    return mountBench(body, { api, toast, fileUrl, run: d, akey: akey(), sendTurn, go, loadRuns });
  }
  if (wantsBoard(d)) return mountFlowBoard(body, { api, toast, fileUrl, run: d, akey: akey(), sendTurn, go, loadRuns });
  body.closest('.acol')?.classList.remove('wide', 'fb-wide');
  const done = d.files.includes('recipe.json') && d.status === 'finished';
  const flow = d.steps.some((x) => x.tool === 'flow_gate' || x.tool === 'flow_gate_2d');
  const other = d.steps.some((x) => /^(plate_|qpcr_|ihc_|wb_|gel_|survival_|tumour_|calcium_|multiplex_|bulk_|prot_)/.test(x.tool)) || (d.meta && d.meta.mode === 'regate' && !flow);
  const scrna = d.steps.some((x) => x.tool === 'scrna_process');
  const acts = done ? `<div class="stage-actions">${flow ? '<button class="btn" data-act="flow-board">Working board</button><button class="btn" data-act="adjust-gates">Adjust gates…</button>' : ''}${scrna ? '<button class="btn" data-act="scrna-board">Working board</button>' : ''}${other ? '<button class="btn" data-act="adjust-any">Adjust…</button>' : ''}
      <button class="btn" data-act="revise">Revise…</button><button class="btn" data-act="save-workflow">Save as workflow…</button>
      <span class="grow"></span><label class="switch"><input type="checkbox" id="adv-toggle" ${state.advanced ? 'checked' : ''}> Advanced</label></div>` : '';
  const plots = d.figures.length ? `<details class="methods-block"><summary>${icon('chevron-right', 15)}Diagnostic plots (${d.figures.length})</summary>${tabFigures(d)}</details>` : '';
  if (!body.querySelector('#step-cards') || body.dataset.run !== d.id) {
    body.dataset.run = d.id; body.dataset.rid = '';
    body.innerHTML = `${acts}<div class="slabel">Steps</div><div class="step-cards" id="step-cards"><p class="empty">Loading…</p></div>
      <div id="stats-block"></div>${plots}`;
    try { state.stepData = await api(`/api/runs/${encodeURIComponent(d.id)}/step-cards`); } catch (e) { state.stepData = { steps: [] }; }
  }
  drawStepCards(d);
}
// a step's thumbnail: its diagnostic figure, else a small summary of what it found (the stored per-sample values in
// the samples' colours, or the p-value); a step with neither shows no thumbnail at all
function stepThumb(d, s) {
  if (s.thumb) return `<div class="thumb"><img src="${esc(fileUrl(d.id, s.thumb))}" alt="" loading="lazy"></div>`;
  const m = s.summary;
  if (m && m.kind === 'p') return `<div class="thumb summary p" title="${esc(m.label || '')}"><div class="sum-range">${esc(m.text)}</div><div class="sum-label">${esc(m.label || 'the test')}</div></div>`;
  if (m && m.kind === 'values' && (m.values || []).length) {
    const top = m.unit === '%' ? 100 : Math.max(...m.values.map((v) => v.value)) * 1.1 || 1;
    const X = (v) => 4 + 92 * Math.min(1, Math.max(0, v / top));
    const dots = m.values.map((v, i) => `<circle cx="${X(v.value).toFixed(2)}" cy="${(13 + (i % 3 - 1) * 3).toFixed(1)}" r="3.2" fill="${esc(v.color || '#0072B2')}" stroke="#1D1D1F" stroke-width=".5"><title>${esc(v.sample)}: ${esc(fmtValue(v.value, m.unit))}</title></circle>`).join('');
    return `<div class="thumb summary" title="${esc(m.label)}: ${esc(m.values.map((v) => `${v.sample} ${fmtValue(v.value, m.unit)}`).join(', '))}">
      <svg viewBox="0 0 100 26" aria-hidden="true"><line x1="4" x2="96" y1="22" y2="22" stroke="currentColor" stroke-width=".6" opacity=".45"/>
        <line x1="4" x2="4" y1="19" y2="25" stroke="currentColor" stroke-width=".6" opacity=".45"/><line x1="96" x2="96" y1="19" y2="25" stroke="currentColor" stroke-width=".6" opacity=".45"/>${dots}</svg>
      <div class="sum-range">${esc(m.text)}</div><div class="sum-label">${esc(m.label)}</div></div>`;
  }
  return '';
}
function drawStepCards(d) {
  const sd = state.stepData || { steps: [] }, el = $('#step-cards');
  if (!el) return;
  const ed = state.edit && state.edit.current;
  const target = ed && ed.target && ed.target.stage === 'analysis' ? ed.target.step : null;
  const adv = state.advanced;
  el.innerHTML = sd.steps.length ? sd.steps.map((s, i) => {
    const e = s.edit || {};
    const editable = e.kind === 'threshold' && e.value != null;
    const changing = target && s.title === target;
    return `<div class="step-card ${changing ? 'being-changed' : ''} ${s.thumb || s.summary ? '' : 'no-thumb'}" data-step="${i}"${s.custom ? ` data-custom="${esc(s.custom.name)}" tabindex="0" role="button" aria-label="Custom step ${esc(s.custom.name)}: show its code"` : ''}>${changing ? '<span class="edit-label">Re-running…</span>' : ''}${s.custom ? customBadge() : ''}
      ${stepThumb(d, s)}
      <div class="sc-n">Step ${s.n}${s.subtitle ? `, ${esc(s.subtitle)}` : ''}</div><div class="sc-title">${esc(s.title)}</div>
      ${editable ? `<button type="button" class="sc-param editable" data-edit-step="${i}" title="Edit in place: a new version, without the model">${esc(s.param)} ${icon('pencil', 13)}</button>`
        : e.kind === 'polygon' ? `<button type="button" class="sc-param editable" data-act="adjust-gates">${esc(s.param)} ${icon('pencil', 13)}</button>`
          : e.kind === 'adjust' ? `<button type="button" class="sc-param editable" data-act="adjust-any">${esc(s.param || 'Adjust')} ${icon('pencil', 13)}</button>`
            : e.kind === 'threshold' ? `<button type="button" class="sc-param editable" data-act="adjust-gates">${esc(s.param)} ${icon('pencil', 13)}</button>`
              : `<div class="sc-param">${esc(s.param)}</div>`}
      ${adv ? `<div class="sc-adv"><button type="button" class="icon-btn small" data-adv="up" data-i="${i}" aria-label="Move step ${s.n} up">${icon('chevron-up', 14)}</button>
        <button type="button" class="icon-btn small" data-adv="down" data-i="${i}" aria-label="Move step ${s.n} down">${icon('chevron-down', 14)}</button>
        <button type="button" class="icon-btn small" data-adv="remove" data-i="${i}" aria-label="Remove step ${s.n}">${icon('trash-2', 14)}</button></div>` : ''}</div>`;
  }).join('') + (adv ? `<form class="step-card add" id="add-step-form"><div class="sc-n">New step</div><input name="title" placeholder="What to do, e.g. Gate B cells on CD19" required aria-label="New step">
      <input name="param" placeholder="Key parameter, e.g. CD19 > 500" aria-label="Key parameter"><button class="btn small">Add</button></form>` : '')
    : '<p class="empty">No recorded steps.</p>';
  if (adv && sd.steps.length) el.insertAdjacentHTML('afterend', '');
  const sb = $('#stats-block');
  if (sb) {
    const st = sd.statistics || {};
    sb.innerHTML = `<div class="stats-choice"><div class="slabel">Statistics</div>
      <p>${esc(st.sentence || '')}</p>
      ${st.design !== undefined ? `<div class="row"><label for="design-sel">Test</label><select id="design-sel"><option value="">Chosen from the labels${st.test ? ` (${esc(st.test)})` : ''}</option>
        ${Object.entries(DESIGNS).map(([k, l]) => `<option value="${k}">${esc(l)}</option>`).join('')}</select>
        <button type="button" class="btn" data-act="run-test" ${st.design || true ? '' : 'disabled'}>Run this test</button></div>` : ''}</div>
      ${adv ? `<div class="stage-actions"><button type="button" class="btn primary" data-act="redo-steps">Redo with these steps</button><span class="hint">Added, removed or reordered steps are redone by the agent, as a new version.</span></div>` : ''}`;
  }
}
document.addEventListener('change', (e) => {
  if (e.target.id === 'adv-toggle') { state.advanced = e.target.checked; if (state.run) { if (state.plan) state.plan.advanced = state.advanced; const b = $('#run-body'); if ($('#plan-root')) drawPlan(state.run); else drawStepCards(state.run); void b; } }
});
document.addEventListener('click', async (e) => {
  const t = e.target.closest('[data-edit-step],[data-adv],[data-act="run-test"],[data-act="redo-steps"],[data-act^="labels-"],[data-act="paint-add"],[data-paint],[data-plan],[data-act^="plan-"]');
  if (!t) return;
  e.stopPropagation();
  try {
    if (t.dataset.paint !== undefined) { state.labels.paint = t.dataset.paint; return drawLabels(state.run); }
    if (t.dataset.act && (t.dataset.act.startsWith('labels-') || t.dataset.act === 'paint-add')) return await labelsAct(t.dataset.act);
    if (t.dataset.plan !== undefined || (t.dataset.act || '').startsWith('plan-')) return await planAct(t);
    if (t.dataset.editStep !== undefined) {
      const s = state.stepData.steps[+t.dataset.editStep];
      const inp = document.createElement('span'); inp.className = 'sc-param editing';
      inp.innerHTML = `${esc(s.edit.channel)} ${esc(s.edit.op)} <input type="number" step="any" value="${s.edit.value}" aria-label="New cut for ${esc(s.title)}">`;
      t.replaceWith(inp);
      const i = inp.querySelector('input'); i.focus(); i.select();
      i.addEventListener('keydown', async (k) => {
        if (k.key === 'Escape') return drawStepCards(state.run);
        if (k.key !== 'Enter') return;
        const v = Number(i.value);
        if (!Number.isFinite(v) || v === s.edit.value) return drawStepCards(state.run);
        await sendTurn(`Set the ${s.edit.gate} cut to ${v}`, 'analysis', 'change');
      });
      i.addEventListener('blur', () => setTimeout(() => { if (document.activeElement !== i && $('.sc-param.editing')) drawStepCards(state.run); }, 150));
      return;
    }
    if (t.dataset.adv) {
      const st = state.stepData.steps, i = +t.dataset.i;
      if (t.dataset.adv === 'remove') st.splice(i, 1);
      if (t.dataset.adv === 'up' && i > 0) [st[i - 1], st[i]] = [st[i], st[i - 1]];
      if (t.dataset.adv === 'down' && i < st.length - 1) [st[i + 1], st[i]] = [st[i], st[i + 1]];
      st.forEach((s, k) => { s.n = k + 1; }); state.stepsEdited = true;
      return drawStepCards(state.run);
    }
    if (t.dataset.act === 'run-test') {
      const design = $('#design-sel').value || null;
      await api(aurl(akey(), '/statistics'), { method: 'POST', json: { design } });
      toast('Running the test as a new version (no model)…'); return startEditPolling();
    }
    if (t.dataset.act === 'redo-steps') {
      await api(aurl(akey(), '/plan'), { method: 'POST', json: { steps: state.stepData.steps.map((s) => ({ title: s.title, param: s.param, tool: s.tool })) } });
      toast('The agent redoes the analysis with these steps, as a new version.'); return startEditPolling();
    }
  } catch (err) { toast(String(err.message || err), true); }
}, true);
document.addEventListener('submit', (e) => {
  if (e.target.id === 'add-step-form') {
    e.preventDefault(); e.stopPropagation();
    const f = e.target;
    if (state.plan && $('#plan-root')) { state.plan.steps.push({ id: `n${Date.now()}`, tool: 'agent_step', args: {}, title: f.title.value.trim(), param: f.param.value.trim() }); return drawPlan(state.run); }
    const st = state.stepData.steps; st.push({ n: st.length + 1, title: f.title.value.trim(), param: f.param.value.trim(), icon: 'plus', edit: null, tool: 'new' });
    state.stepsEdited = true; drawStepCards(state.run);
  }
}, true);

// the plan checkpoint: step cards from the agent, parameters editable in place, Advanced to add/remove/reorder
function planThreshold(s) { const r = ((s.args || {}).rules || [])[0]; return r && typeof r.threshold === 'number' ? r : null; }
function drawPlan(d) {
  const P = state.plan, el = $('#plan-root');
  if (!el || !P) return;
  const st = chooseDesign((state.labels && state.labels.run === d.id && state.labels.rows) || {}, P.design);
  const stats = P.design ? st : (P.statistics || st);
  el.innerHTML = `<div class="checkpoint" role="status"><span class="bang">!</span><div class="grow"><b>Checkpoint: confirm the analysis plan</b>
      <div class="hint">${esc(d.review.note || d.review.help || 'Edit a key parameter in place; compute runs when you confirm.')}</div></div>
      <label class="switch"><input type="checkbox" id="adv-toggle" ${state.advanced ? 'checked' : ''}> Advanced</label></div>
    <div class="slabel">Proposed steps</div>
    <div class="step-cards">${P.steps.map((s, i) => { const r = planThreshold(s); return `<div class="step-card" data-pstep="${i}">
      <div class="thumb">${icon({ flow_gate: 'chart-scatter', flow_gate_2d: 'scan', flow_combine: 'layers', flow_metric: 'percent', flow_compensate: 'blend', compare_groups: 'sigma' }[s.tool] || 'circle-dot', 26)}</div>
      <div class="sc-n">Step ${i + 1}</div><div class="sc-title">${esc(s.title)}</div>
      ${r ? `<label class="sc-param editing">${esc(r.channel)} ${esc(r.op || '>')} <input type="number" step="any" data-plan-thr="${i}" value="${r.threshold}" aria-label="Cut for ${esc(s.title)}"></label>`
        : `<input type="text" class="sc-param-in" data-plan-param="${i}" value="${esc(s.param || '')}" aria-label="Key parameter of ${esc(s.title)}">`}
      ${state.advanced ? `<div class="sc-adv"><button type="button" class="icon-btn small" data-plan="up" data-i="${i}" aria-label="Move step ${i + 1} up">${icon('chevron-up', 14)}</button>
        <button type="button" class="icon-btn small" data-plan="down" data-i="${i}" aria-label="Move step ${i + 1} down">${icon('chevron-down', 14)}</button>
        <button type="button" class="icon-btn small" data-plan="remove" data-i="${i}" aria-label="Remove step ${i + 1}">${icon('trash-2', 14)}</button></div>` : ''}</div>`; }).join('')}
      ${state.advanced ? `<form class="step-card add" id="add-step-form"><div class="sc-n">New step</div><input name="title" placeholder="What to do" required aria-label="New step"><input name="param" placeholder="Key parameter" aria-label="Key parameter"><button class="btn small">Add</button></form>` : ''}</div>
    <div class="stats-choice"><div class="slabel">Statistics</div><p id="plan-stats">${esc(stats.sentence || '')}</p>
      <div class="row"><label for="plan-design">Test</label><select id="plan-design"><option value="">Chosen from the labels${(P.statistics || {}).test ? ` (${esc(P.statistics.test)})` : ''}</option>
      ${Object.entries(DESIGNS).map(([k, l]) => `<option value="${k}" ${P.design === k ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></div></div>
    <div class="stage-actions"><button type="button" class="btn primary big" data-act="plan-confirm">Confirm plan</button>
      <button type="button" class="btn" data-act="plan-reject">Send back…</button><span class="hint">Compute runs when you confirm.</span></div>`;
}
document.addEventListener('input', (e) => {
  if (!state.plan) return;
  if (e.target.dataset.planThr !== undefined) { const s = state.plan.steps[+e.target.dataset.planThr]; const r = planThreshold(s); if (r && e.target.value !== '') { r.threshold = Number(e.target.value); s.param = `${r.channel} ${r.op || '>'} ${e.target.value}`; } }
  if (e.target.dataset.planParam !== undefined) state.plan.steps[+e.target.dataset.planParam].param = e.target.value;
});
document.addEventListener('change', (e) => { if (e.target.id === 'plan-design' && state.plan) { state.plan.design = e.target.value; drawPlan(state.run); } });
async function planAct(t) {
  const P = state.plan, d = state.run;
  if (t.dataset.plan) {
    const i = +t.dataset.i, st = P.steps;
    if (t.dataset.plan === 'remove') st.splice(i, 1);
    if (t.dataset.plan === 'up' && i > 0) [st[i - 1], st[i]] = [st[i], st[i - 1]];
    if (t.dataset.plan === 'down' && i < st.length - 1) [st[i + 1], st[i]] = [st[i], st[i + 1]];
    return drawPlan(d);
  }
  if (t.dataset.act === 'plan-confirm') {
    await api(`/api/runs/${encodeURIComponent(d.id)}/review`, { method: 'POST', json: { decision: 'adjust', steps: P.steps, statistics: { design: P.design || null }, comment: '' } });
    toast('Plan confirmed. The analysis runs now.'); state.plan = null;
    setTimeout(() => loadRun(d.id), 300); return;
  }
  if (t.dataset.act === 'plan-reject') {
    const c = prompt('What should change in the plan? The agent reads this and proposes it again.');
    if (!c) return;
    await api(`/api/runs/${encodeURIComponent(d.id)}/review`, { method: 'POST', json: { decision: 'reject', comment: c } });
    toast('Sent back to the agent.'); setTimeout(() => loadRun(d.id), 300);
  }
}

// ---- Results (§3.4)
async function stageResults(body, d, fresh) {
  if (window.BAResults) {                                                // finding cards (results.js)
    await window.BAResults.stage(body, d, fresh);
    if (d.status === 'finished') reproductionCard(body, d.id);   // a paper reproduction (public.js): its comparison on top
    if (d.status === 'finished') biomanagerCard(body, d.id);     // made from a BioManager experiment: send the report back
    return;
  }
  if (!d.report_html && !(d.status === 'finished')) { body.innerHTML = tabReport(d); return; }
  const keepMethods = body.querySelector('#methods-root');
  if (fresh || !body.querySelector('#results-root') || body.dataset.run !== d.id) {
    body.dataset.run = d.id;
    body.innerHTML = '<section id="results-root"><p class="empty">Reading the stored results…</p></section>';
    try { [state.results, state.stepData] = await Promise.all([api(`/api/runs/${encodeURIComponent(d.id)}/results`), api(`/api/runs/${encodeURIComponent(d.id)}/step-cards`)]); }
    catch (e) { $h('#results-root').innerHTML = `<div class="error-box">${esc(e.message)}</div>`; return; }
  }
  const R = state.results || {}, el = $('#results-root');
  if (!el) return;
  const kf = R.key_finding;
  const ed = state.edit && state.edit.current;
  const rerunning = ed && ['threshold', 'labels', 'revise', 'propose_step'].includes(ed.kind) && ed.status === 'running';
  const cards = (R.cards || []).map((c) => `<div class="stat-card" data-key="${esc(c.key)}"><div class="sc-head"><span class="sdot" data-bg="${esc(c.color)}" aria-hidden="true"></span>${esc(c.sample)}${c.group ? `<span class="hint">, ${esc(c.group)}</span>` : ''}</div>
      <div class="sc-num"><button type="button" class="cite-num" data-cite="${esc(c.key)}" title="Where this number comes from">${esc(c.number)}</button><span class="unit">${esc(c.unit === '%' ? '%' : c.unit ? ` ${c.unit}` : '')}</span></div></div>`).join('');
  const S = R.statistics;
  const ptxt = (p) => (p < 0.001 ? 'p < 0.001' : `p = ${Number(p).toPrecision(2)}`);
  const pcite = (p, key) => (key ? `<button type="button" class="cite-num tnum" data-cite="${esc(key)}" title="Where this p-value comes from">${ptxt(p)}</button>` : `<span class="tnum">${ptxt(p)}</span>`);
  const stats = S ? `<div class="slabel">Statistics</div><div class="stats-box"><div class="row"><b>${esc(S.test)}</b>${S.p == null ? '' : pcite(S.p, S.p_key)}</div>
      <p class="hint">${esc(S.reason || '')}</p>${(S.pairs || []).length > 1 ? `<table class="labels-table"><tbody>${S.pairs.map((p) => `<tr><td>${esc(p.b)} vs ${esc(p.a)}</td><td class="num">${pcite(p.p, p.key)}</td></tr>`).join('')}</tbody></table>` : ''}</div>` : '';
  const cited = citedNumbers(d);
  const callouts = (R.callouts || []).map((c) => `<div class="callout"><span class="bang">!</span><span class="grow">${esc(c.text)}</span>
      ${c.action ? `<a href="#/run/${encodeURIComponent(d.id)}/${c.action.stage}">${esc(c.action.label)}</a>` : ''}</div>`).join('');
  const stale = (R.stale || []).includes('results') ? `<div class="callout"><span class="bang">!</span><span class="grow">The labels changed after these results: they need a re-run.</span><button type="button" data-act="labels-rerun">Re-run now</button></div>` : '';
  const strip = (state.stepData && state.stepData.steps || []).map((s) => `<a class="strip-card ${s.thumb || s.summary ? '' : 'no-thumb'}" href="#/run/${encodeURIComponent(d.id)}/analysis">${stepThumb(d, s)}
      <div class="sc-n">Step ${s.n}</div><div class="sc-title">${esc(s.edit && s.edit.kind === 'threshold' && s.edit.value != null ? s.param : s.title)}</div></a>`).join('');
  const findings = d.findings.length || Object.keys(d.excluded || {}).length ? `<details class="methods-block"><summary>${icon('chevron-right', 15)}Data problems and how they were handled</summary>${tabFindings(d)}</details>` : '';
  const reportOpen = state.route.tab === 'report' || state.route.tab === 'findings';
  el.innerHTML = `${stale}<div class="${rerunning ? 'dimmed' : ''}">
    ${kf ? `<h2 class="key-finding">${esc(kf.before)}<b>${esc(kf.strong)}</b>${esc(kf.after)}</h2>` : ''}
    ${cards ? `<div class="stat-cards">${cards}</div>` : ''}
    ${callouts}${stats}${cited}</div>
    ${strip ? `<div class="strip-head"><h3>How it was analyzed</h3><a href="#/run/${encodeURIComponent(d.id)}/analysis">Edit steps</a></div><div class="step-strip">${strip}</div>` : ''}
    <details class="methods-block" id="methods-details"><summary>${icon('chevron-right', 15)}Methods text</summary><div id="methods-slot"></div></details>
    <details class="methods-block" id="report-details" ${reportOpen ? 'open' : ''}><summary>${icon('chevron-right', 15)}Full report</summary>${tabReport(d)}</details>
    ${findings}`;
  if (keepMethods && !fresh) { $('#methods-details').open = true; $('#methods-slot').replaceWith(keepMethods); }
  else if (state.route.tab === 'methods' && $('#methods-details')) { $('#methods-details').open = true; tabMethods($('#methods-slot'), d); }
}
// the numbers the report cites, outside the collapsed "Full report": each opens where it came from
function citedNumbers(d) {
  if (!d.report_cited_html) return '';
  const doc = new DOMParser().parseFromString(`<div>${d.report_cited_html}</div>`, 'text/html');
  const seen = new Set(), out = [];
  for (const b of doc.querySelectorAll('button.cite[data-cite]')) {
    const key = b.dataset.cite;
    if (seen.has(key)) continue;
    seen.add(key);
    const tr = b.closest('tr'), first = tr && tr.querySelector('td, th');
    const label = first && !first.contains(b) ? first.textContent.trim() : key.split('/').filter((x) => !/^(p|value|test)$/.test(x)).slice(-1)[0];
    out.push({ key, value: b.textContent.trim(), label });
  }
  if (!out.length) return '';
  const shown = out.slice(0, 10);
  return `<div class="cited"><div class="slabel">Numbers in the report</div><ul class="cited-list">${shown.map((c) => `<li><button type="button" class="cite-chip" data-cite="${esc(c.key)}" title="${esc(c.key)}"><b>${esc(c.value)}</b><span>${esc(c.label)}</span></button></li>`).join('')}
    <li><button type="button" class="more" data-act="open-report">${out.length > shown.length ? `${out.length - shown.length} more in the full report` : 'Read them in the full report'}</button></li></ul></div>`;
}
document.addEventListener('click', (e) => {
  const t = e.target.closest('[data-act="open-report"]');
  if (!t) return;
  e.stopPropagation();
  const det = $('#report-details');
  if (det) { det.open = true; det.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
}, true);
document.addEventListener('toggle', (e) => {
  if (e.target.id === 'methods-details' && e.target.open && !$('#methods-root')) tabMethods($('#methods-slot'), state.run);
}, true);
document.addEventListener('click', (e) => {
  const b = e.target.closest('.cite-num[data-cite]');
  if (b) { e.preventDefault(); e.stopPropagation(); openCite(b, state.run.id); }
}, true);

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
document.addEventListener('click', (e) => {
  const t = e.target.closest('[data-ba]');
  if (!t) return;
  state.beforeAfter = t.dataset.ba; renderFigPanel(state.run);
});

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

// ---- composer (§4.1), model picker (§4.2), live status card (§4.3), history drawer (§4.4)
const PROVIDER_ICON = { local: 'monitor', claude: 'code', codex: 'terminal' };
async function loadProviders(fresh = false) {
  try { state.providers = await api(`/api/providers${fresh ? '?fresh=true' : ''}`); } catch { state.providers = null; }
  return state.providers;
}
function providerName() {
  const P = state.providers;
  if (!P) return (state.config && state.config.model) || 'Local model';
  const p = P.providers.find((x) => x.id === P.current) || P.providers[0];
  if (p.id === 'claude' && p.models) return (p.models.find((m) => m.id === p.model) || p.models[0]).name;   // e.g. Sonnet 5.5
  return p.name;
}
// Claude Code's own model and effort (the CLI's --model and --effort): the chat box's pickers
function claudeProvider() {
  const P = state.providers;
  return P && P.current === 'claude' ? P.providers.find((x) => x.id === 'claude') : null;
}
function effortName(c) {
  const e = c && c.efforts && c.efforts.find((x) => x.id === c.effort);
  return e ? e.name : 'Auto';
}
function effortButton() {
  const c = claudeProvider();
  if (!c || !c.efforts) return '';
  return `<span class="mm-anchor"><button type="button" class="model-btn effort-btn" data-act="effort-menu" aria-haspopup="menu" title="Effort: how long the model thinks">${icon('zap', 15)}<span>${esc(effortName(c))}</span>${icon('chevron-down', 13)}</button></span>`;
}
// the globe: Claude Code may look things up online (markers, methods, names) and says what it looked up
function webButton() {
  const c = claudeProvider();
  if (!c || c.web_search === undefined) return '';
  const on = !!c.web_search;
  return `<span class="mm-anchor"><button type="button" class="model-btn web-btn ${on ? 'on' : ''}" data-act="web-toggle" aria-pressed="${on}" title="${on ? 'Web search on: Claude can look up published knowledge online. Click to turn off.' : 'Web search off. Click to let Claude look up published knowledge online.'}">${icon('globe', 15)}<span>Web</span></button></span>`;
}
function effortMenu() {
  const c = claudeProvider();
  if (!c) return '';
  const rows = [{ id: '', name: 'Auto', note: "The model's own default" }, ...c.efforts];
  return `<div class="model-menu effort-menu" id="effort-menu" role="menu" aria-label="Effort"><div class="mm-head">Effort</div>
    ${rows.map((e) => { const on = (c.effort || '') === e.id; return `<div class="mm-row ${on ? 'on' : ''}" role="menuitemradio" aria-checked="${on}">
      <button type="button" class="mm-pick mm-small" data-effort="${e.id || 'auto'}"><span class="mm-text"><b>${esc(e.name)}</b><span>${esc(e.note)}</span></span></button>
      ${on ? `<span class="mm-check" aria-label="chosen">${icon('check', 16)}</span>` : ''}</div>`; }).join('')}
    <p class="mm-keys">Higher effort thinks longer and uses more of your Claude plan.</p></div>`;
}
// after a pick: redraw the composer's model and effort buttons in place (the run page, the experiment page), or the
// Settings page that lists the providers
function rerenderComposer() {
  if (state.route.view === 'settings') { renderSettings(); return; }
  const btn = document.querySelector('#composer-wrap [data-act="model-menu"]');
  if (!btn) return;
  document.querySelector('#composer-wrap [data-act="effort-menu"]')?.closest('.mm-anchor')?.remove();
  document.querySelector('#composer-wrap [data-act="web-toggle"]')?.closest('.mm-anchor')?.remove();
  const anchor = btn.closest('.mm-anchor');
  anchor.insertAdjacentHTML('afterend', modelButton() + effortButton() + webButton());
  anchor.remove();
}
function modelMenu() {
  const P = state.providers;
  if (!P) return '<div class="model-menu" id="model-menu" role="menu"><p class="hint">Looking for models…</p></div>';
  return `<div class="model-menu" id="model-menu" role="menu" aria-label="Model"><div class="mm-head">Model</div>
    ${P.providers.map((p) => `<div class="mm-row ${p.id === P.current ? 'on' : ''}" role="menuitemradio" aria-checked="${p.id === P.current}">
      <button type="button" class="mm-pick" data-provider="${p.id}" ${p.status === 'ready' || p.id === P.current ? '' : 'aria-disabled="true"'}>
        <span class="mm-icon">${icon(PROVIDER_ICON[p.id], 18)}</span><span class="mm-text"><b>${esc(p.name)}</b>
        <span>${esc(p.id === 'local' && p.status === 'ready' ? `${p.model}, port ${p.port}` : p.status_word)}</span>
        ${p.leaves_computer ? `<span class="mm-note">${icon('circle-alert', 12)} ${esc(p.note)}</span>` : ''}</span></button>
      ${p.can_sign_in ? `<button type="button" class="btn small" data-signin="${p.id}">Sign in</button>` : p.id === P.current && !(p.models && p.status === 'ready') ? `<span class="mm-check" aria-label="chosen">${icon('check', 16)}</span>` : p.id === 'local' ? `<span class="mm-state">${p.status === 'ready' ? '● Ready' : '! ' + esc(p.status_word)}</span>` : ''}</div>
      ${p.models && p.status === 'ready' ? `<div class="mm-sub" role="group" aria-label="${esc(p.name)} models">${p.models.map((m) => { const on = P.current === p.id && p.model === m.id; return `<div class="mm-row ${on ? 'on' : ''}" role="menuitemradio" aria-checked="${on}">
        <button type="button" class="mm-pick mm-small" data-claude-model="${m.id}"><span class="mm-text"><b>${esc(m.name)}</b><span>${esc(m.note)}</span></span></button>
        ${on ? `<span class="mm-check" aria-label="chosen">${icon('check', 16)}</span>` : ''}</div>`; }).join('')}</div>` : ''}`).join('')}
    <a class="mm-foot" href="#/settings/model">Add a local endpoint (Ollama, vLLM, SGLang)…</a>
    <p class="mm-keys">${esc(APP_NAME)} never stores a model's API keys.</p></div>`;
}
document.addEventListener('click', async (e) => {
  const t = e.target.closest('[data-act="model-menu"],[data-provider],[data-signin],[data-act="effort-menu"],[data-claude-model],[data-effort],[data-act="web-toggle"]');
  if (!t) {
    if (!e.target.closest('#model-menu')) $('#model-menu')?.remove();
    if (!e.target.closest('#effort-menu')) $('#effort-menu')?.remove();
    return;
  }
  e.stopPropagation();
  try {
    if (t.dataset.act === 'effort-menu') {
      $('#model-menu')?.remove();
      if ($('#effort-menu')) { $('#effort-menu').remove(); return; }
      t.parentElement.insertAdjacentHTML('beforeend', effortMenu());
      return;
    }
    if (t.dataset.act === 'web-toggle') {
      const c = claudeProvider();
      const cfgNow = await api('/api/config', { method: 'PUT', json: { web_search: !(c && c.web_search) } });
      state.config = { ...(state.config || {}), ...cfgNow };
      if (c) c.web_search = cfgNow.web_search;
      $('#model-menu')?.remove(); $('#effort-menu')?.remove();
      toast(cfgNow.web_search ? 'Web search on: Claude can look up markers, methods and names online, and says what it looked up.' : 'Web search off: Claude answers from its own knowledge and your data.');
      rerenderComposer();
      return;
    }
    if (t.dataset.claudeModel || t.dataset.effort) {
      const json = t.dataset.claudeModel ? { provider: 'claude', claude_model: t.dataset.claudeModel } : { effort: t.dataset.effort };
      const cfgNow = await api('/api/config', { method: 'PUT', json });
      state.config = { ...(state.config || {}), ...cfgNow };
      const c = state.providers && state.providers.providers.find((x) => x.id === 'claude');
      if (c) { c.model = cfgNow.claude_model; c.effort = cfgNow.effort; }
      if (state.providers) state.providers.current = cfgNow.provider;
      $('#model-menu')?.remove(); $('#effort-menu')?.remove();
      toast(t.dataset.claudeModel ? `${providerName()} chosen for new questions, changes and analyses.` : `Effort: ${effortName(c)}.`);
      rerenderComposer();
      return;
    }
    if (t.dataset.act === 'model-menu') $('#effort-menu')?.remove();
    if (t.dataset.act === 'model-menu') {
      if ($('#model-menu')) { $('#model-menu').remove(); return; }
      t.parentElement.insertAdjacentHTML('beforeend', modelMenu());
      if (!state.providers) { await loadProviders(); $('#model-menu')?.replaceWith(Object.assign(document.createElement('div'), { innerHTML: modelMenu() }).firstElementChild); }
      return;
    }
    if (t.dataset.signin) { const r = await api(`/api/providers/${t.dataset.signin}/sign-in`, { method: 'POST' }); toast(r.note); setTimeout(async () => { await loadProviders(true); }, 4000); return; }
    if (t.dataset.provider) {
      const p = state.providers.providers.find((x) => x.id === t.dataset.provider);
      if (p.status !== 'ready') return toast(`${p.name}: ${p.status_word}. ${p.detail || ''}`, true);
      await api('/api/config', { method: 'PUT', json: { provider: p.id } });
      state.providers.current = p.id;
      $('#model-menu')?.remove();
      toast(p.leaves_computer ? `${p.name} chosen. ${p.note}` : `${p.name} chosen. ${p.note}`);
      rerenderComposer();
    }
  } catch (err) { toast(String(err.message || err), true); }
});

const STAGE_NAMES = { raw: 'Raw data', label: 'Labels', analysis: 'Analysis', results: 'Results', figures: 'Figures' };
function statusCard(ed, queue) {
  if (!ed) return '';
  const el = Math.round(ed.elapsed || 0);
  const t = `${Math.floor(el / 60)}:${String(el % 60).padStart(2, '0')}`;
  const steps = ed.steps.map((s) => `<li class="${s.state}">${s.state === 'done' ? icon('check', 14) : s.state === 'running' ? '<span class="dotm" aria-hidden="true">●</span>' : '<span class="dotm" aria-hidden="true">○</span>'}<span>${esc(s.label)}</span></li>`).join('');
  const prop = ed.status === 'waiting' && ed.proposal ? `<div class="proposal"><b>${esc(ed.proposal.title)}</b><p>${esc(ed.proposal.detail)}</p>
      <div class="row"><button type="button" class="btn primary" data-act="proposal-yes">Add the step and run it</button><button type="button" class="btn" data-act="proposal-no">Not now</button></div></div>` : '';
  return `<div class="status-card" role="status" aria-live="polite"><div class="sc-top">${ed.status === 'waiting' ? '<span class="bang">!</span>' : '<span class="spinner" aria-hidden="true"></span>'}
      <b class="grow">${esc(ed.words)}</b><span class="hint tnum">${t}</span><button type="button" class="btn small" data-act="edit-stop">Stop</button></div>
    <ul class="sc-steps">${steps}</ul>${prop}${queue && queue.length ? `<p class="hint">${queue.length} waiting: ${queue.length > 1 ? 'they run' : 'it runs'} after this edit.</p>` : ''}</div>`;
}
function historySheet() {
  const H = state.history || { turns: [] };
  const turns = H.turns.filter((t) => t.kind !== 'working');
  const today = turns.filter((t) => new Date(t.t * 1000).toDateString() === new Date().toDateString());
  const changed = today.filter((t) => t.kind === 'change').length;
  const cur = curVersion();
  const newest = turns.length ? turns[turns.length - 1].id : null;
  return `<div class="history-sheet" id="history-sheet"><div class="hs-head">${icon('clock', 16)}<b>History</b><span class="hint">· ${today.length} turn${today.length === 1 ? '' : 's'} today, ${changed} changed thing${changed === 1 ? '' : 's'}</span>
      <span class="grow"></span><a class="btn small" href="#/history/${encodeURIComponent(akey())}">Open full history</a>
      <button type="button" class="icon-btn small" data-act="history-toggle" aria-label="Close the history">${icon('chevron-down', 16)}</button></div>
    <ol class="hs-list">${turns.slice(-12).map((t) => turnRow(t, t.id === newest, cur)).join('') || (keepRows() ? '' : '<li class="hint">Nothing asked or changed yet.</li>')}${keepRows()}</ol></div>`;
}
// changes offered "Use this next time?" whose card closed on its own (keep.js): a "Keep…" link in the history
function keepScopes() {
  const runs = new Set([...((state.versions && state.versions.versions) || []).map((v) => v.run), state.run && state.run.id].filter(Boolean));
  return [akey(), ...[...runs].flatMap((r) => [`run:${r}`, `fig:${r}`])];
}
function keepRows() {
  const shown = ((state.history && state.history.turns) || []).filter((t) => t.version).map((t) => t.version);
  return window.BAKeep ? window.BAKeep.historyRows(keepScopes(), akey(), shown) : '';
}
function turnRow(t, newest, cur, full = false) {
  const time = relClock(t.t);
  const words = t.words ? `<p class="hs-words">“${esc(t.words)}”</p>` : '';
  const chips = (t.changes || []).map((c) => `<span class="cchip ${c.new || (c.label || '').startsWith('+') ? 'add' : ''}">${esc(c.label)}</span>`).join('');
  const isCurrentChange = t.kind === 'change' && cur && t.version === cur.n;
  const acts = [];
  if (t.kind === 'change' && t.version) acts.push(`<button type="button" class="btn small" data-show="${esc(JSON.stringify(t.target || { stage: (t.changes[0] || {}).stage }))}" data-version="${t.version}">Show</button>`);
  if (isCurrentChange && cur.parent) acts.push('<button type="button" class="btn small" data-act="undo">Undo</button>');
  if (t.suggest && newest) acts.push(`<button type="button" class="btn small" data-suggest-msg="${esc(t.suggest.message)}">${esc(t.suggest.label)}</button>`);
  if (full && t.version && !(cur && cur.n === t.version) && t.kind === 'change') acts.push(`<button type="button" class="btn small" data-restore="${t.version}">Restore this version</button>`);
  if (t.version && window.BAKeep) { const k = window.BAKeep.linkFor(akey(), t.version); if (k) acts.push(k); }   // "Keep…" (keep.js)
  const summary = t.kind === 'question' ? `<div class="hs-sum">${t.answer_html || esc(t.summary || '')}</div><p class="hint">An answer only: nothing changed</p>`
    : t.kind === 'proposal' ? `<p class="hs-sum">${esc(t.summary)}</p><p class="hint">Waiting for you to confirm the step</p>`
      : `<p class="hs-sum">${esc(t.summary || '')}${t.suggest && t.kind === 'change' ? ` ${esc(t.suggest.text)}` : ''}</p>`;
  return `<li class="hs-turn ${newest ? 'newest' : ''} k-${esc(t.kind)}"><span class="hs-time">${time}</span><div class="grow">${words}${summary}
    ${chips || acts.length ? `<div class="hs-acts">${chips}${acts.join('')}</div>` : ''}</div></li>`;
}
function relClock(ts) {
  if (!ts) return '';
  if (Date.now() / 1000 - ts < 90) return 'now';
  return new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
}
// the docked composer (composer.js): the shell supplies what sits above it (history, the live status card), the
// history and model buttons, and the default flow for stages without a handler of their own
function modelButton() {
  return `<span class="mm-anchor"><button type="button" class="model-btn" data-act="model-menu" aria-haspopup="menu" title="Model">${icon(PROVIDER_ICON[(state.providers || {}).current || 'local'], 15)}<span>${esc(providerName())}</span>${icon('chevron-down', 13)}</button></span>`;
}
function renderComposer(d, stage) {
  const wrap = $('#composer-wrap');
  if (!wrap) return;
  const steer = !!d.steerable && !d.review && !d.question;
  const waitingCheckpoint = d.review && ['labels_sheet', 'plan'].includes(d.review.kind);
  const E = state.edit || {}, ed = E.current;
  const nHist = ((state.history && state.history.turns) || []).filter((t) => t.kind !== 'working').length;
  const asking = d.question && !d.review ? d.question : null;   // the composer is the answer box (ask.js threads it)
  const placeholder = asking ? 'Answer the question…' : steer ? 'Ask what it is doing, or tell it, e.g. “t1 is the control”'
    : waitingCheckpoint ? (d.review.kind === 'plan' ? 'Ask about the plan; confirm or send it back above' : 'Ask about the samples, or correct them in words')
      : ed ? 'Ask, or add a follow-up: it runs after this edit'
        : 'Ask about this analysis, or change it';
  const pending = (d.pending_messages || []).length;
  const tools = steer ? (pending ? `<span class="hint cmp-note">${pending} waiting, read before the next step</span>` : '')
    : `<button type="button" class="cmp-tool hist-chip ${state.historyOpen ? 'on' : ''}" data-act="history-toggle" aria-expanded="${!!state.historyOpen}" title="Questions and changes so far">${icon('clock', 15)}<span>History</span>${nHist ? `<span class="n">${nHist}</span>` : ''}</button>`;
  const model = modelButton() + effortButton() + webButton();
  // questions work everywhere, checkpoints included (ask.js answers them); changes wait for a checkpoint's own buttons
  const short = (t) => (t.length > 48 ? `${t.slice(0, 47).trimEnd()}…` : t);
  mountComposer(wrap, { stage, stageName: STAGE_NAMES[stage], run: d.id, scope: { run: d.id }, mode: steer ? 'steer' : 'turn', disabled: false,
    answering: asking, chip: asking ? `Answering: ${short(asking.question)}` : null, placeholder, above: `${state.historyOpen ? historySheet() : ''}${statusCard(ed, E.queue)}`, tools, model });
  const hs = $('#history-sheet'); if (hs) hs.scrollTop = hs.scrollHeight;
  followRun(d);                       // a running analysis: its live reasoning and steps in the thinking strip
}
// the default flow: a steering message while the agent works, else a turn (a question or a change); attachments go
// with it as context (their names and kinds, and the start of a paper's text)
async function composerDefault(text, atts, ctx, opts) {
  if (opts.scope && opts.scope.experiment) return { refused: true, message: 'the experiment page makes no changes from words; changes are made in an analysis' };
  if (opts.scope && opts.scope.setup) return { refused: true, message: 'nothing has started yet: choose or write the question on the sheet above, then Start' };
  const d = state.run, body = attachmentContext(text, atts);
  if (!body) return;
  if (d && d.review && d.review.kind === 'plan' && opts.mode !== 'steer') return { refused: true, message: 'the plan waits for you: change it with its own controls, then confirm it or send it back' };
  if (opts.mode === 'steer') {
    await api(`/api/runs/${encodeURIComponent(d.id)}/message`, { method: 'POST', json: { text: body } });
    toast('Sent: the agent reads it before its next step.'); loadRun(d.id);
    return;
  }
  await sendTurn(body, ctx.stage || stageOf(state.route, d));
}
bindComposer({ api, toast: (m, bad) => toast(m, bad), defaultSubmit: composerDefault, route: routeMessage, afterRender: syncStrip });
// a command in words (ask.js routes it): open a stage, stop the agent, run what waits on this stage
async function composerCommand(cmd, ctx, opts) {
  const d = state.run;
  if (cmd.action === 'go') {
    if (!d || !(opts.scope && opts.scope.run)) return 'Open an analysis first: its stages are there.';
    go(`#/run/${encodeURIComponent(d.id)}/${cmd.stage}`);
    return `Opened ${STAGE_NAMES[cmd.stage] || cmd.stage}.`;
  }
  if (cmd.action === 'stop') {
    if (!d || !d.steerable) return 'Nothing is running here to stop.';
    await api(`/api/runs/${encodeURIComponent(d.id)}/stop`, { method: 'POST' });
    setTimeout(() => loadRun(d.id), 400);
    return 'Stopping before the next step. What the agent did so far is kept.';
  }
  if (cmd.action === 'run') {
    const btn = $('[data-lb="confirm"]') || $('[data-act="plan-confirm"]') || $('[data-lb="rerun"]') || $('#exp-run-form button.primary');
    if (!btn) return 'There is nothing waiting to run on this stage.';
    const what = btn.textContent.trim();
    btn.click();
    return `Done: ${what}.`;
  }
  return 'That command is not one the app knows.';
}
bindAsk({ base: () => state.api, token: () => state.token, toast: (m, bad) => toast(m, bad), prefs, command: composerCommand,
  answer: async (text) => { const d = state.run; await api(`/api/runs/${encodeURIComponent(d.id)}/answer`, { method: 'POST', json: { answer: text } }); setTimeout(() => loadRun(d.id), 300); },
  go: (stage) => { if (state.run) go(`#/run/${encodeURIComponent(state.run.id)}/${stage}`); },
  openReview: () => {                     // the review card lives in the stage; the thread points at it
    const el = $('#run-review');
    if (!el || !el.innerHTML.trim()) { if (state.run) go(`#/run/${encodeURIComponent(state.run.id)}/analysis`); return; }
    el.scrollIntoView({ block: 'start', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
    const f = el.querySelector('button, input, select, [tabindex]'); if (f) f.focus({ preventScroll: true });
  },
  steer: async (text) => { const d = state.run; await api(`/api/runs/${encodeURIComponent(d.id)}/message`, { method: 'POST', json: { text } }); loadRun(d.id); },
  sendTurn: (text, stage, mode) => sendTurn(text, stage === 'labeling' ? 'label' : stage, mode),
  startQuestion: async (text) => { const own = document.getElementById('ss-own'); if (own) { own.value = text; own.dispatchEvent(new Event('input', { bubbles: true })); } } });
async function sendTurn(text, stage, mode = 'auto') {
  const key = akey();
  const mark = state.newMarks[key]; if (mark) mark.seen = true;    // sending the next message clears the "New" marks
  const r = await api(aurl(key, '/turns'), { method: 'POST', json: { text, stage, mode } });
  if (r.keep) { window.BAKeep?.showProposal(r.keep, { run: state.run && state.run.id, key, stage }); return r; }   // "always …": a proposal (keep.js)
  toast(r.queued ? `Queued: it runs after the current edit (${r.queued} waiting).` : 'Working on it…');
  startEditPolling();
  return r;
}
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && $('#run-details')) closeRunDetails();
  if (e.key === 'Escape' && $('#model-menu')) $('#model-menu').remove();
  if (e.key === 'Escape' && $('#effort-menu')) $('#effort-menu').remove();
});
document.addEventListener('click', async (e) => {
  const t = e.target.closest('[data-act="run-details"],[data-act="close-details"],[data-act="toggle-figpanel"],[data-act="history-toggle"],[data-act="undo"],[data-act="edit-stop"],[data-act^="proposal-"],[data-show],[data-suggest-msg],[data-restore],[data-act="open-history"]');
  if (!t) return;
  try {
    const act = t.dataset.act;
    if (act === 'run-details') return openRunDetails();
    if (act === 'close-details') return closeRunDetails();
    if (act === 'history-toggle') { state.historyOpen = !state.historyOpen; if (state.historyOpen) await loadHistory(); return renderComposer(state.run, stageOf(state.route, state.run)); }
    if (act === 'open-history') return go(`#/history/${encodeURIComponent(akey())}`);
    if (act === 'undo') {
      const r = await api(aurl(akey(), '/undo'), { method: 'POST' });
      delete state.newMarks[akey()];
      toast(`Undone: back to version ${r.current}. Nothing was deleted; Restore brings it back.`);
      await afterVersionChange(r.run); return;
    }
    if (t.dataset.restore) {
      const r = await api(aurl(state.historyKey || akey(), '/restore'), { method: 'POST', json: { n: +t.dataset.restore } });
      toast(`Version ${r.current} is current again.`);
      if (state.route.view === 'history') return renderHistoryPage(state.route.id);
      return afterVersionChange(r.run);
    }
    if (act === 'edit-stop') { await api(aurl(akey(), '/edit/stop'), { method: 'POST' }); toast('Stopping after the current step. Nothing is changed.'); return pollEdit(); }
    if (act === 'proposal-yes' || act === 'proposal-no') { await api(aurl(akey(), '/edit/confirm'), { method: 'POST', json: { accept: act === 'proposal-yes' } }); return pollEdit(); }
    if (t.dataset.suggestMsg) return sendTurn(t.dataset.suggestMsg, stageOf(state.route, state.run), 'change');
    if (t.dataset.show) {
      const tg = JSON.parse(t.dataset.show || '{}');
      const mark = state.newMarks[akey()]; if (mark && +t.dataset.version === mark.version) mark.seen = false;
      state.historyOpen = false;
      return go(`#/run/${encodeURIComponent(state.run.id)}/${tg.stage || 'results'}`);
    }
    const d = state.run, key = akey() || d.id;
    const open = !figPanelOpen(d, stageOf(state.route, d));
    prefs.set(`figpanel.${key}`, open);
    renderRun(false);
  } catch (err) { toast(String(err.message || err), true); }
});
async function loadHistory() {
  try { state.history = await api(aurl(akey(), '/history')); } catch { state.history = { turns: [] }; }
}
async function afterVersionChange(run) {
  await loadVersions(); await loadHistory();
  if (run && state.run && run !== state.run.id) return go(`#/run/${encodeURIComponent(run)}/${stageOf(state.route, state.run)}`);
  renderRun(true);
}
// poll the live edit while one runs (the status card, the pulsing tab, the in-place mark)
let editTimer = null;
function startEditPolling() { clearTimeout(editTimer); editTimer = setTimeout(pollEdit, 250); }
async function pollEdit() {
  clearTimeout(editTimer);
  const key = akey();
  if (!key || state.route.view !== 'run') return;
  let s;
  try { s = await api(aurl(key, '/edit')); } catch { return; }
  const before = state.edit && state.edit.current;
  state.edit = s;
  const now = s.current;
  if (before && (!now || now.id !== before.id)) {
    const last = s.last;
    if (last && last.id === before.id) {
      if (last.status === 'done' && last.result && last.result.version) {
        const chips = last.result.chips || [];
        state.newMarks[key] = { version: last.result.version, stages: [...new Set(chips.map((c) => c.stage))],
          panels: (last.result.target || {}).panel ? [last.result.target.panel] : [], parent: (curVersion() || {}).n, seen: false };
        toast(last.result.summary || 'Done.');
      } else if (last.status === 'done' && last.kind === 'question') { state.historyOpen = true; }
      else if (last.status === 'error') toast(`Could not do this: ${last.error}`, true);
      else if (last.status === 'stopped') toast('Stopped. Nothing was changed.');
      await loadVersions(); await loadHistory();
      const run = (curVersion() || {}).run;
      if (run && state.run && run !== state.run.id) { renderRun(false); return go(`#/run/${encodeURIComponent(run)}/${stageOf(state.route, state.run)}`); }
      renderRun(true);
    }
  } else if (state.run) {
    renderComposer(state.run, stageOf(state.route, state.run));
    paintLiveMarks();
    if (now && now.target && now.target.stage === 'figures' && $('#figpanel') && !$('#figpanel').hidden && (!$('.live-mark') || before === undefined || !before || before.status !== now.status)) renderFigPanel(state.run);
    else if (now && $('.live-mark .edit-label')) $('.live-mark .edit-label').textContent = (now.steps.find((x) => x.state === 'running') || {}).label || '';
  }
  if (s.current || (s.queue || []).length) editTimer = setTimeout(pollEdit, 600);
}
function paintLiveMarks() {
  const ed = state.edit && state.edit.current;
  document.querySelectorAll('#run-tabs li[data-stage]').forEach((li) => {
    const on = ed && ed.target && ed.target.stage === li.dataset.stage && ['running', 'waiting'].includes(ed.status);
    li.classList.toggle('is-live', !!on);
  });
}

// ---- full-page History (§4.4)
async function renderHistoryPage(key) {
  state.historyKey = key;
  main().innerHTML = '<div class="page"><p class="empty">Loading the history…</p></div>';
  let H, V;
  try { [H, V] = await Promise.all([api(aurl(key, '/history')), api(aurl(key, '/versions'))]); } catch (e) { main().innerHTML = `<div class="page"><div class="error-box">${esc(e.message)}</div></div>`; return; }
  const f = state.histFilter || { stage: '', changes: false };
  const cur = V.versions.find((v) => v.is_current);
  const turns = H.turns.filter((t) => t.kind !== 'working').filter((t) => !f.changes || t.kind === 'change' || t.kind === 'undo' || t.kind === 'restore')
    .filter((t) => !f.stage || (t.changes || []).some((c) => c.stage === f.stage) || t.stage === f.stage);
  const back = V.run ? `#/run/${encodeURIComponent(V.run)}/results` : '#/';
  main().innerHTML = `<div class="page history-page"><div class="page-head"><a class="btn small" href="${back}">Back to the analysis</a></div>
    <h1>History of ${esc(V.name || 'the analysis')}</h1>
    <p class="page-meta">Every question and change, and every version. Undo moves the current version back; nothing is ever deleted, and any version can be restored.</p>
    <div class="row hist-filters"><label for="hf-stage">Stage</label><select id="hf-stage"><option value="">All stages</option>${Object.entries(STAGE_NAMES).map(([k, l]) => `<option value="${k}" ${f.stage === k ? 'selected' : ''}>${l}</option>`).join('')}</select>
      <label class="switch"><input type="checkbox" id="hf-changes" ${f.changes ? 'checked' : ''}> Changes only</label></div>
    <div class="hist-grid"><section><div class="slabel">Turns</div><ol class="hs-list full">${turns.slice().reverse().map((t, i) => turnRow(t, i === 0, cur, true)).join('') || '<li class="hint">Nothing here.</li>'}</ol></section>
      <section><div class="slabel">Versions</div><ol class="ver-list">${V.versions.slice().reverse().map((v) => `<li class="${v.is_current ? 'current' : ''}">
        <div class="row"><b>Version ${v.n}</b>${v.is_current ? '<span class="pill">Current</span>' : ''}<span class="grow"></span><span class="hint">${esc(fullWhen(v.created))}</span></div>
        <p>${esc(v.summary || '')}</p>${(v.changes || []).length ? `<div class="hs-acts">${v.changes.map((c) => `<span class="cchip">${esc(c.label)}</span>`).join('')}</div>` : ''}
        <div class="row">${v.parent ? `<span class="hint">from version ${v.parent}</span>` : '<span class="hint">first version</span>'}<span class="grow"></span>
          ${v.parent ? `<button type="button" class="btn small" data-compare="${v.n}">Before / after</button>` : ''}
          ${v.is_current ? '' : `<button type="button" class="btn small" data-restore="${v.n}">Restore</button>`}
          <a class="btn small" href="#/run/${encodeURIComponent(v.run)}/results">Open</a></div>
        <div class="compare" id="cmp-${v.n}" hidden></div></li>`).join('')}</ol></section></div></div>`;
}
document.addEventListener('change', (e) => {
  if (e.target.id === 'hf-stage' || e.target.id === 'hf-changes') {
    state.histFilter = { stage: $('#hf-stage').value, changes: $('#hf-changes').checked };
    renderHistoryPage(state.route.id);
  }
});
document.addEventListener('click', async (e) => {
  const t = e.target.closest('[data-compare]');
  if (!t) return;
  const n = +t.dataset.compare, box = $(`#cmp-${n}`), key = state.historyKey;
  if (!box.hidden) { box.hidden = true; return; }
  box.hidden = false; box.innerHTML = '<p class="hint">Drawing both versions…</p>';
  try {
    const after = await api(aurl(key, `/figure?n=${n}`));
    const before = await api(aurl(key, `/figure?n=${after.parent}`));
    const fig = (m) => [m.primary, ...m.panels].filter(Boolean).map((p) => `<img src="${esc(state.api + p.url)}" alt="${esc(p.title || '')}">`).join('');
    box.innerHTML = `<div class="ba-grid"><div><div class="slabel">Before (version ${before.version})</div>${fig(before)}</div><div><div class="slabel">After (version ${after.version})</div>${fig(after)}</div></div>`;
  } catch (err) { box.innerHTML = `<p class="hint">${esc(err.message)}</p>`; }
});

// the agent's question is a message in the thread above the composer (ask.js: its options are quick replies), and the
// composer is the answer box ("Answering: ..."); the stage keeps no box of its own, but the composer takes the focus
function renderQuestion(d) {
  const el = $('#run-question');
  el.innerHTML = '';
  const q = d.question && !d.review ? d.question.question : '';
  if (q && el.dataset.q !== q) { const ta = $('#composer-text'); if (ta && !ta.value) ta.focus({ preventScroll: true }); }
  el.dataset.q = q;
}

async function sendAnswer(text) {
  const d = state.run;
  if (!text.trim()) return;
  try {
    await api(`/api/runs/${encodeURIComponent(d.id)}/answer`, { method: 'POST', json: { answer: text } });
    toast('Answer sent. The agent continues.');
    $('#run-question').innerHTML = ''; $('#run-question').dataset.q = '';
    setTimeout(() => loadRun(d.id), 300);
  } catch (e) { toast(e.message, true); }
}

function tabReport(d) {
  if (!d.report_html) {
    const live = d.status === 'running' || d.status === 'queued';
    return `<div class="empty"><b>${live ? 'No report yet' : 'This analysis ended without a report'}</b>
      ${live ? 'The report appears here when the agent finishes. Its steps are under Steps.' : 'See Steps and Findings for how far it got.'}</div>`;
  }
  if (d.report_cited_html) {
    return `<p class="report-note">Every highlighted number is a stored result. Click one to see where it came from.</p>
      <article class="report">${d.report_cited_html}</article>`;
  }
  return `<p class="report-note">Citations in this report could not be linked to stored results (no matching agent trace).</p>
    <article class="report">${d.report_html}</article>`;
}

const SEV = { block: 'Blocks', warn: 'Warning', info: 'Note' };
function tabFindings(d) {
  const out = [];
  const ex = Object.entries(d.excluded || {});
  if (ex.length) {
    out.push(`<h2 class="section-title">Refused samples</h2>
      <table class="refused"><thead><tr><th>Sample</th><th>Reason</th></tr></thead><tbody>
      ${ex.map(([s, r]) => `<tr><td>${esc(s)}</td><td>${esc(r)}</td></tr>`).join('')}</tbody></table>`);
  }
  const order = { block: 0, warn: 1, info: 2 };
  const fs = [...d.findings].sort((a, b) => (order[a.severity] ?? 3) - (order[b.severity] ?? 3));
  out.push(`<h2 class="section-title">Data-quality findings</h2>`);
  if (!fs.length) out.push(`<p class="empty">${d.status === 'running' ? 'No findings so far.' : 'The checks that ran found no problems.'}</p>`);
  else out.push(`<div class="findings">${fs.map((f) => {
    const ev = f.evidence && Object.keys(f.evidence).length ? `<details><summary>Evidence</summary><pre>${esc(JSON.stringify(f.evidence, null, 1))}</pre></details>` : '';
    const handling = f.acknowledged ? `<span class="handled">Handled: ${esc(f.acknowledged)}</span>`
      : f.severity === 'info' ? '' : `<span class="unhandled">Not acknowledged in the report</span>`;
    return `<div class="finding sev-${esc(f.severity)}"><span class="sev">${SEV[f.severity] || esc(f.severity)}</span>
      <div><div class="msg">${esc(f.message)}</div><div class="code">${esc(f.code)}${f.samples && f.samples.length ? `, ${esc(f.samples.join(', '))}` : ''}</div></div>
      ${handling ? `<div class="handling">${handling}</div>` : ''}${ev}</div>`;
  }).join('')}</div>`);
  if (Array.isArray(d.critic) && d.critic.length) {
    out.push(`<h2 class="section-title">Reviewer notes on the report</h2><div class="findings">${d.critic.map((i) => `
      <div class="finding sev-${i.severity === 'block' ? 'block' : 'warn'}"><span class="sev">${i.severity === 'block' ? 'Blocks' : 'Review'}</span>
      <div><div class="msg">${esc(i.problem)}</div>${i.claim ? `<div class="code">On: “${esc(i.claim)}”</div>` : ''}</div></div>`).join('')}</div>`);
  }
  return out.join('');
}

function tabSteps(d) {
  if (!d.steps.length && !d.messages.length) {
    return `<div class="empty"><b>No steps yet</b>${d.status === 'queued' || d.status === 'running' ? 'The agent is reading the experiment sheet.' : 'This run recorded no steps.'}</div>`;
  }
  const items = [];
  for (const m of d.messages) {
    items.push(m.from === 'scientist'
      ? { turn: m.turn, k: -1, html: `<li class="say you"><span class="turn">${m.turn}</span><div class="text"><b>You:</b> ${esc(m.text)}</div></li>` }
      : { turn: m.turn, k: 0, html: `<li class="say"><span class="turn">${m.turn}</span><div class="text">${esc(m.text)}</div></li>` });
  }
  for (const s of d.steps) {
    let args = '';
    try { const a = JSON.parse(s.args || '{}'); args = Object.entries(a).map(([k, v]) => `${k}=${typeof v === 'string' ? v : JSON.stringify(v)}`).join('  '); } catch { args = s.args; }
    if (s.tool === 'finish') args = '(the report)';
    items.push({ turn: s.turn, k: 1, html: `<li class="${s.error ? 'err' : ''}"><span class="turn">${s.turn}</span><div>
      <span class="tool">${esc(s.tool)}</span>${s.error ? ' <span class="tag block">error</span>' : ''}
      ${args ? `<div class="args">${esc(args.slice(0, 400))}</div>` : ''}<div class="res" title="Click to expand">${esc(s.result)}</div></div></li>` });
  }
  items.sort((a, b) => a.turn - b.turn || a.k - b.k);
  const live = d.status === 'running' || d.status === 'queued';
  return `<ol class="steps">${items.map((i) => i.html).join('')}</ol>
    ${live ? `<div class="steps-live">${statusMark(statusOf(d))}${d.question ? '' : '<span>Waiting for the model…</span>'}</div>` : ''}`;
}

// (talking to the agent while it works goes through the composer: its steer mode posts to /api/runs/{id}/message)

function figId(rel) { return rel.replace(/^artifacts\//, '').replace(/\.png$/, '').replaceAll('__', '/'); }
function tabFigures(d) {
  if (!d.figures.length) return `<div class="empty"><b>No figures</b>Density plots and gates appear here as the agent makes them.</div>`;
  return `<div class="figs">${d.figures.map((f) => `<figure class="fig"><button type="button" data-fig="${esc(f)}" aria-label="Enlarge ${esc(figId(f))}">
    <img loading="lazy" src="${esc(fileUrl(d.id, f))}" alt="${esc(figId(f))}"></button>
    <figcaption>${esc(figId(f))}</figcaption></figure>`).join('')}</div>`;
}

function tabFiles(d, { where = 'details', defaultOpen = ['tables', 'figures'] } = {}) {
  const hasRepro = d.files.includes('reproduce.py');
  const acts = DESKTOP
    ? `<button class="btn" data-act="open-folder">Open run folder</button><button class="btn" data-act="export">Export run as .zip…</button>${hasRepro ? '<button class="btn" data-act="save-repro">Save reproduce.py…</button>' : ''}`
    : `<a class="btn" href="${state.api}/api/runs/${encodeURIComponent(d.id)}/archive">Download run (.zip)</a>${hasRepro ? `<a class="btn" href="${esc(fileUrl(d.id, 'reproduce.py'))}" download>Download reproduce.py</a>` : ''}`;
  const desc = { 'report.md': 'the report, citations rendered', 'reproduce.py': 'replays the analysis without the model', 'recipe.json': 'the recorded steps reproduce.py replays',
    'artifacts.json': 'every stored value with its provenance', 'findings.json': 'data-quality findings', 'trajectory.jsonl': 'every model turn and tool call',
    'meta.json': 'run summary', 'sheet.md': 'the experiment sheet as read', 'critic.json': 'reviewer notes', 'job.json': 'status kept by the app',
    'environment.json': 'the environment it ran in: uv.lock, package versions, backends, how to rebuild it',
    'environment_confirmed.json': 'replays you confirmed in a changed environment' };
  // the files in four groups (outputs.js); the export zip uses the same folders, the run folder stays as it is
  const link = (f) => (DESKTOP ? `<a href="#" data-open-file="${esc(f)}">${esc(f)}</a>` : `<a href="${esc(fileUrl(d.id, f))}" target="_blank" rel="noopener">${esc(f)}</a>`);
  return `<div class="file-actions">${acts}</div><p class="path">${esc(d.path)}</p>
    ${hasRepro ? '<p class="hint">Run <code>python reproduce.py DATA_DIR OUT_DIR</code> to recompute every number without the model.</p>' : ''}
    ${outputListHtml([...d.files, ...(d.figures || [])], { link, icon, where, defaultOpen,
      describe: (f) => desc[f] || (f.endsWith('.csv') ? 'requested output' : '') })}`;
}

// ------------------------------------------------------------------ inspector (citations)
function closeInspector() {
  $('#inspector').hidden = true;
  document.querySelectorAll('.cite.on, .cite-chip.on, .cite-num.on').forEach((c) => c.classList.remove('on'));
}
async function openCite(btn, runId) {
  const cite = btn.dataset.cite;
  document.querySelectorAll('.cite.on, .cite-chip.on, .cite-num.on').forEach((c) => c.classList.remove('on'));
  btn.classList.add('on');
  const insp = $('#inspector'), body = $('#insp-body');
  insp.hidden = false;
  body.innerHTML = '<p class="empty">Loading…</p>';
  try {
    if (cite.startsWith('kb:')) {
      const r = await api(`/api/kb/result?cite=${encodeURIComponent(cite)}`);
      $('#insp-kind').textContent = 'Knowledge-base result';
      body.innerHTML = kbInspector(r);
    } else {
      const a = await api(`/api/runs/${encodeURIComponent(runId)}/artifacts/${cite.split('/').map(encodeURIComponent).join('/')}`);
      $('#insp-kind').textContent = 'Stored value';
      body.innerHTML = artifactInspector(a, runId);
      if (a.kind === 'table' && a.path) loadTablePreview(runId, a.path);
    }
  } catch (e) {
    $('#insp-kind').textContent = 'Not found';
    body.innerHTML = `<p class="insp-label">This citation does not resolve to a stored value.</p><p class="insp-id">${esc(cite)}</p><p class="hint">${esc(e.message)}</p>`;
  }
}
function provenanceHtml(p) {
  if (!p || !Object.keys(p).length) return '<p class="hint">No provenance recorded.</p>';
  const simple = [], complex = [];
  for (const [k, v] of Object.entries(p)) (v !== null && typeof v === 'object' ? complex : simple).push([k, v]);
  return `${simple.length ? `<dl class="kv">${simple.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('')}</dl>` : ''}
    ${complex.map(([k, v]) => `<h3>${esc(k)}</h3><pre>${esc(JSON.stringify(v, null, 1))}</pre>`).join('')}`;
}
function artifactInspector(a, runId) {
  const value = a.kind === 'number' || a.kind === 'text' ? a.display : a.kind === 'figure' ? 'Figure' : 'Table';
  return `<p class="insp-value">${esc(value)}</p>${a.label ? `<p class="insp-label">${esc(a.label)}</p>` : ''}
    <p class="insp-id">${esc(a.id)}</p>
    ${a.kind === 'number' && a.value !== null ? `<dl class="kv"><dt>Stored value</dt><dd>${esc(a.value)}${a.unit ? ` ${esc(a.unit)}` : ''}</dd><dt>Kind</dt><dd>${esc(a.kind)}</dd></dl>` : ''}
    ${a.kind === 'figure' && a.path ? `<img src="${esc(fileUrl(runId, a.path))}" alt="${esc(a.id)}">` : ''}
    ${a.kind === 'table' ? '<div id="table-preview"></div>' : ''}
    ${customProvenanceHtml(a)}<h3>Provenance</h3>${provenanceHtml(a.provenance)}`;
}
async function loadTablePreview(runId, rel) {
  try {
    const r = await fetch(fileUrl(runId, rel));
    const rows = (await r.text()).trim().split('\n').slice(0, 16).map((l) => l.split(','));
    const el = $('#table-preview');
    if (el) el.innerHTML = `<div class="report"><table><thead><tr>${rows[0].map((c) => `<th>${esc(c)}</th>`).join('')}</tr></thead>
      <tbody>${rows.slice(1).map((r2) => `<tr>${r2.map((c) => `<td>${esc(c)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
  } catch { /* preview is optional */ }
}
function kbInspector(r) {
  const cond = r.conditions && Object.keys(r.conditions).length ? Object.entries(r.conditions).map(([k, v]) => `${k}: ${v}`).join(', ') : '';
  return `<p class="insp-value">${esc(fmtValue(r.value, r.unit))}</p>${r.label ? `<p class="insp-label">${esc(r.label)}</p>` : ''}
    <p class="insp-id">${esc(r.cite)}</p>
    <dl class="kv">
      ${r.target_label ? `<dt>Entity</dt><dd>${esc(r.target_label)}${r.target_id ? ` <span class="hint">${esc(r.target_id)}</span>` : ''}</dd>` : ''}
      ${r.phenotype ? `<dt>Phenotype</dt><dd>${esc(r.phenotype)}</dd>` : ''}
      <dt>Measure</dt><dd>${esc(r.measure)}</dd>
      ${r.sample ? `<dt>Sample</dt><dd>${esc(r.sample)}${r.excluded ? ' <span class="tag block">excluded</span>' : ''}</dd>` : ''}
      ${cond ? `<dt>Conditions</dt><dd>${esc(cond)}</dd>` : ''}
      <dt>Experiment</dt><dd>${esc(r.experiment ? r.experiment.title : r.exp_id)}</dd>
      <dt>Artifact</dt><dd class="mono">${esc(r.artifact_id)}</dd>
    </dl>
    ${r.run_id ? `<p><a class="btn" href="#/run/${encodeURIComponent(r.run_id)}/report">Open the analysis</a></p>` : ''}
    <h3>Provenance</h3>${provenanceHtml(r.provenance)}`;
}

// ------------------------------------------------------------------ chat (per run and lab)
const LAB_SUGGEST = ['Which experiments measured T cells, and do they agree?', 'What data-quality problems came up across experiments?', 'Have we measured this marker in knockouts before?'];

function renderChat(container, runId, run) {
  const key = runId || '_lab';
  if (runId && !(run && run.kb_experiment)) {
    container.innerHTML = `<div class="empty"><b>Chat opens when this analysis is in the lab knowledge base</b>
      Finished analyses are filed there automatically. Until then, ask across the lab in Lab chat.</div>`;
    return;
  }
  container.innerHTML = `<section class="chat" id="chat-root" data-key="${esc(key)}">
    <div class="chat-log" id="chat-log" aria-live="polite"></div>
    <form class="chat-form" id="chat-form"><textarea name="q" rows="2" aria-label="Question"
      placeholder="${runId ? 'Ask about this analysis, e.g. which samples were excluded and why' : 'Ask about the lab’s stored results'}"></textarea>
      <button class="btn primary">Ask</button></form></section>`;
  drawChat();
}
function drawChat() {
  const root = $('#chat-root');
  if (!root) return;
  const key = root.dataset.key;
  const log = state.chats[key] || [];
  const el = $('#chat-log');
  const intro = key === '_lab'
    ? `<div class="empty"><b>Ask across every analysis in the lab knowledge base</b>Answers cite stored results; click a highlighted number to see the experiment and sample it came from.
      <div class="suggest">${LAB_SUGGEST.map((s) => `<button type="button" data-suggest="${esc(s)}">${esc(s)}</button>`).join('')}</div></div>`
    : `<div class="empty"><b>Ask about this analysis</b>Answers come only from its stored results, each number cited.</div>`;
  el.innerHTML = (log.length ? '' : intro) + log.map((m) => {
    if (m.q) return `<div class="msg-q">${esc(m.q)}</div>`;
    if (m.err) return `<div class="msg-err">${esc(m.err)}</div>`;
    return `<div class="msg-a">${m.html}<div class="meta">${m.meta}</div></div>`;
  }).join('') + (state.chatBusy[key] ? '<div class="thinking"><span class="st st-running"><span class="dot"></span></span>Looking up stored results…</div>' : '');
  const btn = $('#chat-form button');
  if (btn) btn.disabled = !!state.chatBusy[key];
}
async function ask(key, q) {
  if (!q.trim() || state.chatBusy[key]) return;
  (state.chats[key] ||= []).push({ q });
  state.chatBusy[key] = true;
  drawChat();
  try {
    const d = await api('/api/chat', { method: 'POST', json: { question: q, run: key === '_lab' ? null : key } });
    if (d.error) throw new Error(d.error);
    const meta = [`${(d.citations || []).length} cited result${(d.citations || []).length === 1 ? '' : 's'}`];
    if (d.wall_s != null) meta.push(duration(d.wall_s));
    if (d.unverified && d.unverified.length) meta.push(`${d.unverified.length} unverified number${d.unverified.length > 1 ? 's' : ''}`);
    state.chats[key].push({ html: d.answer_cited_html || d.answer_html, meta: meta.join(', ') });
  } catch (e) {
    state.chats[key].push({ err: `No answer: ${e.message}` });
  }
  state.chatBusy[key] = false;
  drawChat();
  main().scrollTop = main().scrollHeight;
}

function renderLabChat() {
  main().innerHTML = `<div class="page"><div class="page-head"><h1>Lab chat</h1></div>
    <div class="page-meta">Questions across experiments, answered from the lab knowledge base (${state.experiments.length} experiment${state.experiments.length === 1 ? '' : 's'}).</div>
    <div id="lab-chat"></div></div>`;
  renderChat($('#lab-chat'), null);
}

// ------------------------------------------------------------------ conflicts
async function renderConflicts() {
  main().innerHTML = `<div class="page"><div class="page-head"><h1>Conflicts across experiments</h1></div>
    <div class="page-meta">The same contrast going opposite ways, or the same subject measured very differently, in two experiments.</div>
    <div id="conf-body"><p class="empty">Loading…</p></div></div>`;
  try {
    const [c] = await Promise.all([api('/api/conflicts'), loadRuns()]);
    state.conflicts = c;
    updateConflictCount();
    const exps = state.experiments;
    const titles = Object.fromEntries(exps.map((e) => [e.id, e.title]));
    const short = (cite) => { const p = cite.replace(/^kb:/, '').split('/'); return `${titles[p[0]] || p[0]}: ${p.slice(1).join('/')}`; };
    const named = (msg) => Object.entries(titles).reduce((m, [id, t]) => m.replaceAll(id, `“${t}”`), msg);
    $('#conf-body').innerHTML = (c.length ? `<div class="conflicts">${c.map((x) => `<div class="conflict">
        <div class="msg">${esc(named(x.message))}</div>
        <div class="k">${x.kind === 'opposite_effects' ? 'Opposite effects' : 'Same subject disagrees'}${x.entity ? `, ${esc(x.entity)}` : ''}. Results:</div>
        <div class="cites">${x.cites.map((ct) => `<button type="button" class="cite" data-cite="${esc(ct)}" title="${esc(ct)}">${esc(short(ct))}</button>`).join('')}</div></div>`).join('')}</div>`
      : `<div class="empty"><b>No conflicts found</b>${exps.length < 2 ? 'Conflicts need at least two experiments in the knowledge base.' : 'The experiments in the knowledge base agree where they overlap.'}</div>`)
      + `<h2 class="section-title">Experiments in the knowledge base</h2>`
      + (exps.length ? `<table class="experiments"><thead><tr><th>Title</th><th>Assays</th><th>Results</th><th>Findings</th><th>Filed</th></tr></thead><tbody>
        ${exps.map((e) => { const rid = e.run_dir.split('/').pop(); return `<tr><td><a href="#/run/${encodeURIComponent(rid)}">${esc(e.title)}</a></td><td>${esc(e.assays)}</td><td>${e.n_results}</td><td>${e.n_findings}</td><td>${esc(when(e.created))}</td></tr>`; }).join('')}
        </tbody></table>` : '<p class="empty">None yet. Finished analyses are filed automatically.</p>');
  } catch (e) { $('#conf-body').innerHTML = `<div class="error-box">${esc(e.message)}</div>`; }
}
function updateConflictCount() {
  const n = state.conflicts ? state.conflicts.length : 0;
  const el = $('#conflict-count');
  el.hidden = !n; el.textContent = n;
}

// ------------------------------------------------------------------ new analysis
const SHEET_TEMPLATE = `# Experiment title

Samples: s1, s2, s3 (what each file is)
Conditions: s1 control; s2, s3 knockout (genotype, treatment, timepoint)
Panel / plate map: FL1-H CD3 FITC, FL2-H CD19 PE, FL3-H PI (dead cells)

Report: the percentage of live cells that are T cells per sample in \`summary.csv\`
with columns \`subject,pct_t_of_live\`.
`;

async function renderNew() {
  if (!state.config) { try { state.config = await api('/api/config'); } catch { /* shown below */ } }
  const dr = state.draft || (state.draft = { title: '', sheet: '', base_url: state.config?.base_url || '', model: state.config?.model || '' });
  main().innerHTML = `<div class="page"><div class="page-head"><h1>New analysis</h1></div>
    <div class="page-meta">The data stays on this machine. The model runs at the endpoint below, which must be on this machine or the lab network.</div>
    <form class="form" id="new-form">
      <div class="field"><span class="label">Data</span>
        ${DESKTOP ? `<div class="row"><button type="button" class="btn" data-act="pick-files">Choose files…</button>
          <button type="button" class="btn" data-act="pick-folder">Choose folder…</button>
          <span class="hint">FCS, ELISA plates (CSV), h5ad / 10x, images. A folder is analyzed in place.</span></div>
          <ul class="picked" id="picked"></ul>`
        : `<input type="file" name="files" multiple aria-label="Data files"><span class="hint">FCS, ELISA plates (CSV), h5ad / 10x, images.</span>`}
      </div>
      <div class="field"><label for="f-title">Title</label><input type="text" id="f-title" name="title" value="${esc(dr.title)}" placeholder="e.g. HSCT chimerism, mice 05 to 12"></div>
      <div class="field"><div class="row"><label for="f-sheet" class="grow">Experiment sheet</label><button type="button" class="btn" data-act="sheet-template">Insert outline</button></div>
        <textarea id="f-sheet" name="sheet" class="sheet" placeholder="Samples and what they are, conditions per sample, the panel or plate map, and what to report (file and column names). Leave empty if the folder has experiment.md.">${esc(dr.sheet)}</textarea>
        <span class="hint">The agent asks you when the sheet leaves something out, and waits for your answer.</span></div>
      <div class="field"><span class="label">Model endpoint</span>
        <div class="row"><input type="text" class="grow" name="base_url" value="${esc(dr.base_url)}" aria-label="Endpoint URL" placeholder="http://127.0.0.1:31800/v1">
          <input type="text" name="model" value="${esc(dr.model)}" aria-label="Model name" placeholder="model">
          <button type="button" class="btn" data-act="check-new">Check</button></div>
        <span class="endpoint-state" id="new-endpoint"></span></div>
      <div class="row"><button class="btn primary" id="start-btn">Start analysis</button><span class="hint" id="new-msg"></span></div>
    </form></div>`;
  drawPicked();
  bindStartSheet(startCtx());
}
// the start sheet (start.js, redesign 4A): what was detected, a question or a saved workflow, then the run
const startCtx = () => ({ api, esc, toast, go, loadRuns, desktop: DESKTOP, picked: () => state.picked,
  done: () => { state.picked = []; state.draft = null; } });
function drawPicked() {
  const ul = $('#picked');
  if (!ul) return;
  ul.innerHTML = state.picked.map((p, i) => `<li><span class="kind">${p.dir ? 'folder' : 'file'}</span><span title="${esc(p.path)}">${esc(p.path)}</span>
    <button type="button" class="icon-btn" data-unpick="${i}" aria-label="Remove ${esc(p.path)}">&times;</button></li>`).join('');
}
function saveDraft() {
  const f = $('#new-form');
  if (f) { const v = (n) => f.elements.namedItem(n).value; state.draft = { title: v('title'), sheet: v('sheet'), base_url: v('base_url'), model: v('model') }; }
}
async function startAnalysis(form) {
  saveDraft();
  return openStartSheet(form, startCtx());      // the sheet stages the files and starts the run (start.js)
}
async function checkEndpoint(base_url, model, el) {
  el.className = 'endpoint-state wait'; el.textContent = 'Asking the model to say OK…';
  try {
    const q = new URLSearchParams({ ...(base_url ? { base_url } : {}), ...(model ? { model } : {}) });
    const r = await api(`/api/check-endpoint?${q}`);
    state.endpointCheck = r;
    if (r.ok) { el.className = 'endpoint-state ok'; el.textContent = `Answers in ${r.latency_s} s: “${(r.reply || '').trim().slice(0, 60)}”${r.models ? `; serves ${r.models.join(', ')}` : ''}`; }
    else if (r.refused) { el.className = 'endpoint-state bad'; el.textContent = `Refused: ${r.error}`; }
    else { el.className = 'endpoint-state bad'; el.textContent = `No answer after ${r.latency_s} s: ${r.error}`; }
    return r;
  } catch (e) { el.className = 'endpoint-state bad'; el.textContent = e.message; return null; }
}

// ------------------------------------------------------------------ settings (§6)
const SETTINGS_TABS = [['model', 'Model'], ['figures', 'Figure defaults'], ['appearance', 'Appearance'], ['lab', 'Analysis defaults'], ['advanced', 'Advanced']];
function applyTheme() { document.documentElement.dataset.theme = prefs.get('theme', 'system'); }
async function renderSettings() {
  if (window.BASettings) return window.BASettings.render();              // grouped lists (settings.js)
  const tab = SETTINGS_TABS.some(([k]) => k === state.route.tab) ? state.route.tab : 'model';
  try { state.config = await api('/api/config'); } catch (e) { /* shown below */ }
  const c = state.config || {};
  const b = state.backend;
  let settings = {};
  if (DESKTOP) { try { settings = await invoke('get_settings'); } catch { settings = {}; } }
  const nav = `<nav class="settings-nav" aria-label="Settings sections">${SETTINGS_TABS.map(([k, l]) => `<a href="#/settings/${k}" class="${k === tab ? 'on' : ''}" ${k === tab ? 'aria-current="page"' : ''}>${l}</a>`).join('')}</nav>`;
  let body = '';
  if (tab === 'model') {
    body = `<section class="form"><div class="slabel">Who runs the analyses</div>
      ${((await loadProviders(true)) || { providers: [] }).providers.map((p) => `<div class="provider ${p.id === state.providers.current ? 'on' : ''}">${icon(PROVIDER_ICON[p.id], 20)}<b>${esc(p.name)}</b>
        <span class="pstate">${p.status === 'ready' ? '● ' : p.status === 'signed_out' ? '○ ' : '! '}${esc(p.status_word)}${p.id === state.providers.current ? ', chosen' : ''}</span>
        <span class="pdesc">${p.id === 'local' ? `<span class="mono">${esc(p.base_url || '')}</span>, ${esc(p.detail || '')}. ` : `${esc(p.detail || '')}. Runs the <code>${p.id}</code> command on this computer, headless. `}${esc(p.note)}</span>
        <span class="prow">${p.id !== state.providers.current && p.status === 'ready' ? `<button type="button" class="btn small" data-provider="${p.id}">Use ${esc(p.name)}</button>` : ''}
          ${p.can_sign_in ? `<button type="button" class="btn small" data-signin="${p.id}">Sign in</button>` : ''}</span></div>`).join('')}
      <p class="hint">${esc(APP_NAME)} never stores a model's API keys.</p>
      <form class="fieldset" id="endpoint-form"><div class="slabel">Local endpoint</div>
        <p class="hint">An OpenAI-compatible server (SGLang, vLLM, Ollama) on this machine or the lab network. Public addresses and port 30000 are refused.</p>
        <div class="field"><label for="s-url">Endpoint URL</label><input type="text" id="s-url" name="base_url" value="${esc(c.base_url || '')}"></div>
        <div class="field"><label for="s-model">Model</label><input type="text" id="s-model" name="model" value="${esc(c.model || '')}"></div>
        <div class="row"><button class="btn primary">Save</button><button type="button" class="btn" data-act="check-settings">Check endpoint</button>
          <span class="endpoint-state" id="settings-endpoint"></span></div>
      </form></section>`;
  } else if (tab === 'figures') {
    const j = prefs.get('fig.journal', 'nature'), pal = prefs.get('fig.palette', 'okabe-ito');
    body = `<section class="form"><div class="slabel">Journal style</div>
      <div class="seg" role="group" aria-label="Default journal style">${[['nature', 'Nature'], ['cell', 'Cell'], ['science', 'Science'], ['lab', 'Lab']].map(([k, l]) => `<button type="button" data-pref="fig.journal" data-val="${k}" class="${k === j ? 'on' : ''}">${l}</button>`).join('')}</div>
      <p class="hint">Nature: 89 mm single column, 183 mm double; Arial/Helvetica 5–7 pt; panel labels 8 pt bold lowercase. Cell and Science are checked against their author guides before they are used.</p>
      <div class="slabel">Colours</div>
      <div class="seg" role="group" aria-label="Default palette">${[['okabe-ito', 'Okabe–Ito'], ['tol-bright', 'Tol bright'], ['viridis', 'Viridis'], ['grayscale', 'Grayscale']].map(([k, l]) => `<button type="button" data-pref="fig.palette" data-val="${k}" class="${k === pal ? 'on' : ''}">${l}</button>`).join('')}</div>
      <p class="hint">Each sample or group keeps one colour in every panel and in the Results cards. Viridis is for continuous data and heat maps only.</p></section>`;
  } else if (tab === 'appearance') {
    const th = prefs.get('theme', 'system');
    body = `<section class="form"><div class="slabel">Theme</div>
      <div class="seg" role="group" aria-label="Theme">${[['system', 'System', 'monitor'], ['light', 'Light', 'sun'], ['dark', 'Dark', 'moon']].map(([k, l, ic]) => `<button type="button" data-pref="theme" data-val="${k}" class="${k === th ? 'on' : ''}">${icon(ic, 15)} ${l}</button>`).join('')}</div>
      <p class="hint">Figures keep their journal colours in both themes.</p></section>`;
  } else if (tab === 'lab') {
    body = '<section id="lab-settings"><p class="hint">Used by every analysis unless an experiment sets its own. Leave a setting empty to let the agent choose from the data.</p><p class="empty">Loading…</p></section>';
  } else {
    body = `<section class="fieldset"><div class="slabel">Analysis engine</div>
      <dl class="kv">
        <dt>Status</dt><dd>${DESKTOP ? `<span class="st"><span class="dot ${esc(b.status)}"></span>${esc(b.status)}</span>${b.error ? ` <span class="unhandled">${esc(b.error)}</span>` : ''}` : 'served by benchanalyst web'}</dd>
        <dt>Address</dt><dd class="mono">${esc(state.api)}</dd>
        ${DESKTOP ? `<dt>Process</dt><dd>${b.pid ? `pid ${b.pid}` : '–'}${b.restarts ? `, restarted ${b.restarts}×` : ''}</dd>` : ''}
        <dt>Data folder</dt><dd class="mono">${esc(c.home || b.home || '')}</dd>
        ${DESKTOP ? `<dt>Python</dt><dd class="mono">${esc(b.venv || 'not found')}</dd><dt>Log</dt><dd class="mono">${esc(b.log_path || '')}</dd>` : ''}
      </dl>
      ${DESKTOP ? `<div class="field"><label for="s-venv">Python environment (venv)</label><input type="text" id="s-venv" value="${esc(settings.venv || '')}" placeholder="${esc(b.venv || 'project/.venv')}">
        <span class="hint">Leave empty to use the project's .venv. BENCHANALYST_VENV overrides this.</span></div>
        <div class="field"><label for="s-home">Data folder</label><input type="text" id="s-home" value="${esc(settings.home || '')}" placeholder="~/.benchanalyst">
        <span class="hint">Analyses, uploads and the lab knowledge base. Shared with <code>benchanalyst web</code>.</span></div>
        <div class="row"><button type="button" class="btn" data-act="save-backend">Save and restart</button>
          <button type="button" class="btn" data-act="restart">Restart</button><button type="button" class="btn" data-act="open-log">Open log</button></div>
        <pre class="log" id="log-tail">Loading log…</pre>` : ''}
    </section>`;
  }
  main().innerHTML = `<div class="page"><div class="page-head"><h1>Settings</h1></div>${nav}${body}</div>`;
  if (tab === 'lab') {
    try { const ls = await api('/api/settings'); $('#lab-settings').innerHTML = `<p class="hint">Used by every analysis unless an experiment sets its own. Leave a setting empty to let the agent choose from the data.</p>${settingsForm(ls.settings, 'lab-settings-form')}`; }
    catch (e) { $('#lab-settings').innerHTML = `<div class="error-box">${esc(e.message)}</div>`; }
  }
  if (tab === 'advanced' && DESKTOP) { try { $('#log-tail').textContent = (await invoke('read_backend_log', { maxBytes: 6000 })) || '(empty)'; } catch (e) { $('#log-tail').textContent = String(e); } }
}
document.addEventListener('click', (e) => {
  const b = e.target.closest('[data-pref]');
  if (!b) return;
  prefs.set(b.dataset.pref, b.dataset.val);
  if (b.dataset.pref === 'theme') applyTheme();
  b.parentElement.querySelectorAll('button').forEach((x) => x.classList.toggle('on', x === b));
});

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

// ------------------------------------------------------------------ settings form (lab or experiment)
const ASSAY_NAMES = { flow: 'Flow cytometry', scrna: 'Single-cell RNA-seq', ihc: 'Images (IHC, histology, fluorescence)', elisa: 'ELISA', qpcr: 'qPCR', platereader: 'Plate reader', westernblot: 'Western blot', gel: 'DNA gels', agent: 'The agent' };
function settingsForm(list, id) {
  const by = {};
  for (const s of list) (by[s.assay] ||= []).push(s);
  const input = (s) => {
    const v = s.pinned ? s.value : '';
    const ph = s.default == null ? 'the agent decides' : `default ${s.default}`;
    if (s.type === 'boolean') {
      return `<select name="${esc(s.key)}"><option value="">${s.default == null ? 'the agent decides' : `default (${s.default ? 'yes' : 'no'})`}</option>
        <option value="true" ${s.pinned && v === true ? 'selected' : ''}>yes</option><option value="false" ${s.pinned && v === false ? 'selected' : ''}>no</option></select>`;
    }
    if (s.type === 'choice') {
      return `<select name="${esc(s.key)}"><option value="">${esc(ph)}</option>${s.choices.map((c) => `<option ${v === c ? 'selected' : ''}>${esc(c)}</option>`).join('')}</select>`;
    }
    const num = s.type === 'number' || s.type === 'integer';
    return `<input type="${num && s.key !== 'ihc.positive_threshold' ? 'number' : 'text'}" ${num ? `step="${s.type === 'integer' ? 1 : 'any'}"` : ''}
      ${s.min != null ? `min="${s.min}"` : ''} ${s.max != null ? `max="${s.max}"` : ''} name="${esc(s.key)}" value="${esc(v)}" placeholder="${esc(ph)}">${s.unit ? `<span class="hint">${esc(s.unit)}</span>` : ''}`;
  };
  return `<form class="settings-form" id="${id}">${Object.entries(by).map(([a, ss]) => `<fieldset class="fieldset"><h2>${esc(ASSAY_NAMES[a] || a)}</h2>
    ${ss.map((s) => `<div class="setting ${s.pinned ? 'pinned' : ''}"><label><span class="label" ${s.tool ? `title="${esc(`${s.tool} ${s.arg}`)}"` : ''}>${esc(s.label)}</span>${input(s)}</label>
      <span class="hint">${esc(s.help)}</span></div>`).join('')}</fieldset>`).join('')}
    <div class="row"><button class="btn primary">Save settings</button><span class="hint">A value you set is used whatever the agent chooses, and the report says so. Empty: back to the default.</span></div></form>`;
}
function readSettingsForm(f) {
  const out = {};
  for (const el of f.elements) if (el.name && el.value !== '') out[el.name] = el.value;
  return out;
}

// ------------------------------------------------------------------ data library
const KIND = { local: 'This computer', server: 'Server / NAS share', cloud: 'Cloud-sync folder', removable: 'External disk' };
async function renderLibrary() {
  main().innerHTML = `<div class="page"><div class="page-head"><h1>Data library</h1>
    <div class="actions"><button class="btn" data-act="scan-all">Scan again</button></div></div>
    <div class="page-meta">Experiments where your lab already keeps them: folders on this computer, a mounted server or NAS share, or a Dropbox, OneDrive, Google Drive or Box folder. Nothing is copied or moved; each experiment's analyses, log and methods are saved in a <code>BioAnalyst</code> folder next to its data.</div>
    <div id="lib-body"><p class="empty">Loading…</p></div></div>`;
  try {
    const lib = await api('/api/library');
    const exps = (await api('/api/library/experiments')).experiments;
    state.library = { ...lib, experiments: exps };
    drawLibrary();
  } catch (e) { $('#lib-body').innerHTML = `<div class="error-box">${esc(e.message)}</div>`; }
}
function drawLibrary() {
  const L = state.library;
  const f = state.libFilter || { q: '', assay: '', root: '' };
  const roots = L.roots.map((r) => `<tr><td><b>${esc(r.label)}</b><div class="mono hint">${esc(r.path)}</div></td>
    <td><span class="tag">${esc(KIND[r.kind] || r.kind)}</span>${r.online ? '' : ' <span class="tag block" title="not mounted or not reachable">offline</span>'}</td>
    <td>${r.n_experiments}</td><td>${r.scanned ? esc(when(r.scanned)) : 'never'}</td>
    <td class="row"><button class="btn" data-scan="${esc(r.id)}" ${r.online ? '' : 'disabled'}>Scan</button><button class="btn" data-unroot="${esc(r.id)}">Remove</button></td></tr>`).join('');
  const sugg = (L.suggestions || []).map((s) => `<li><span class="tag">${esc(KIND[s.kind] || s.kind)}</span> <span class="mono">${esc(s.path)}</span>
    <button class="btn" data-addroot="${esc(s.path)}">Add</button></li>`).join('');
  const assays = [...new Set(L.experiments.flatMap((e) => e.assays || []))];
  const shown = L.experiments.filter((e) => (!f.q || (e.relpath + ' ' + e.name).toLowerCase().includes(f.q.toLowerCase()))
    && (!f.assay || (e.assays || []).includes(f.assay)) && (!f.root || e.root === f.root));
  const rootLabel = Object.fromEntries(L.roots.map((r) => [r.id, r.label]));
  $('#lib-body').innerHTML = `
    <section class="fieldset"><h2>Folders in the library</h2>
      ${L.roots.length ? `<table class="files lib-roots"><thead><tr><th>Folder</th><th>Where</th><th>Experiments</th><th>Scanned</th><th></th></tr></thead><tbody>${roots}</tbody></table>` : '<p class="hint">None yet. Add the folder where your lab keeps its data.</p>'}
      <form class="row" id="root-form"><input type="text" name="path" class="grow" placeholder="Full path, e.g. /Volumes/LabShare/Flow or ~/Library/CloudStorage/OneDrive-Lab/Data" aria-label="Folder path">
        ${DESKTOP ? '<button type="button" class="btn" data-act="pick-root">Choose folder…</button>' : ''}<button class="btn primary">Add folder</button></form>
      <p class="hint">A server share must be mounted first (Finder: Go &rsaquo; Connect to Server, e.g. <code>smb://server/share</code>); it then appears under /Volumes.</p>
      ${sugg ? `<h3>Found on this computer</h3><ul class="suggest-roots">${sugg}</ul>` : ''}</section>
    <section><div class="row lib-filter"><h2 class="section-title grow">Experiments (${shown.length})</h2>
      <input type="search" id="lib-q" placeholder="Filter by name or path" value="${esc(f.q)}">
      <select id="lib-assay"><option value="">All assays</option>${assays.map((a) => `<option value="${a}" ${f.assay === a ? 'selected' : ''}>${esc(ASSAY_NAMES[a] || a)}</option>`).join('')}</select>
      <select id="lib-root"><option value="">All folders</option>${L.roots.map((r) => `<option value="${esc(r.id)}" ${f.root === r.id ? 'selected' : ''}>${esc(r.label)}</option>`).join('')}</select></div>
    ${shown.length ? `<table class="files experiments"><thead><tr><th>Experiment</th><th>Assays</th><th>Data files</th><th>Sheet</th><th>Analyses</th><th>Changed</th></tr></thead><tbody>
      ${shown.map((e) => `<tr class="${e.missing ? 'missing' : ''}"><td><a href="#/exp/${encodeURIComponent(e.id)}">${esc(e.name)}</a><div class="hint mono">${esc(rootLabel[e.root] || '')} / ${esc(e.relpath)}</div></td>
        <td>${(e.assays || []).map((a) => `<span class="tag">${esc(a)}</span>`).join(' ')}</td><td>${e.n_data_files}</td>
        <td>${e.sheet ? esc(e.sheet) : '<span class="unhandled">none</span>'}</td><td>${e.n_runs || ''}</td>
        <td>${e.missing ? '<span class="tag block">missing</span>' : esc(when(e.modified))}</td></tr>`).join('')}</tbody></table>`
      : `<p class="empty">${L.roots.length ? 'No experiments match.' : 'Add a folder to see its experiments.'}</p>`}</section>`;
}

// ------------------------------------------------------------------ one experiment
// the page is experiment.js (header, at a glance, sheet, start, files, environment); the Log and Settings tabs use the
// helpers below, and the note and settings forms submit through this file's handlers
function renderExperiment(id, tab) {
  return mountExperiment(main(), id, tab || 'overview', { state, api, esc, toast, go, loadRuns, DESKTOP, invoke, main,
    statusMark, statusOf, fullWhen, expLog, settingsForm, withEnvConfirm, approveCustomCode, isApprovalError,
    customWorkflowHint,
    // the page scrolls under the floating composer, which asks about this folder (ask.js; no analysis needed)
    afterRender: (t) => {
      const name = { overview: 'Overview', runs: 'Analyses', log: 'Log', settings: 'Settings' }[t] || 'Overview';
      const wrap = $('#composer-wrap');
      if (wrap) mountComposer(wrap, { stage: 'overview', stageName: name, run: null, scope: { experiment: id }, mode: 'turn',
        placeholder: 'Ask about this experiment, or change it', tools: '', model: modelButton() + effortButton() + webButton() });
    } });
}
function expLog(x) {
  const TITLES = { registered: 'Registered', note: 'Note', run_started: 'Analysis started', run_finished: 'Analysis finished', run_stopped: 'Analysis stopped',
    question: 'Question', answer: 'Answer', review: 'Review', settings: 'Settings', workflow_saved: 'Saved as workflow', workflow_applied: 'Workflow applied', methods: 'Methods written', sheet: 'Sheet changed' };
  const line = (e) => {
    const run = e.run ? ` <a href="#/run/${encodeURIComponent(e.run)}" class="hint">${esc(e.run)}</a>` : '';
    switch (e.kind) {
      case 'note': return esc(e.text);
      case 'run_started': return `${esc(e.title || '')}, model ${esc(e.model || 'none')}${e.workflow ? `, workflow ${esc(e.workflow)} (${esc(e.mode)})` : ''}${run}`;
      case 'run_finished': case 'run_stopped': return `${esc(e.reason || '')}${e.outputs ? `; ${esc(e.outputs.join(', '))}` : ''}${e.excluded ? `; excluded ${esc(e.excluded.join(', '))}` : ''}${run}`;
      case 'question': return `${esc(e.question)}${run}`;
      case 'answer': return `${esc(e.answer || 'no answer')}${run}`;
      case 'review': return `${esc(e.title || '')}: <b>${esc(e.decision)}</b>${e.comment ? ` “${esc(e.comment)}”` : ''}${e.changes ? `; ${e.changes.length} threshold${e.changes.length > 1 ? 's' : ''} moved` : ''}${e.renames ? `; renamed ${esc(Object.entries(e.renames).map(([a, b]) => `${a} → ${b}`).join(', '))}` : ''}${e.labels ? `; labels ${esc(Object.entries(e.labels).map(([a, b]) => `${a} → ${b}`).join(', '))}` : ''}${run}`;
      case 'settings': return esc(Object.entries(e.values || {}).map(([a, b]) => `${a} = ${b}`).join(', ') || 'cleared');
      default: return esc([e.name, e.mode, e.file].filter(Boolean).join(' '));
    }
  };
  const items = [...x.log].reverse().map((e) => `<li class="log-${esc(e.kind)}"><span class="when" title="${esc(e.time)}">${esc(e.time.slice(0, 16))}</span>
    <span class="what">${esc(TITLES[e.kind] || e.kind)}</span><span class="text">${line(e)}</span></li>`).join('');
  return `<form id="note-form" class="row"><input type="text" name="text" class="grow" placeholder="Add a note to the log, e.g. new antibody lot, instrument recalibrated" aria-label="Note">
      <button class="btn primary">Add note</button></form>
    <p class="hint">The log is written as the work happens and only ever added to. It is also kept as LOG.md in the experiment's BenchAnalyst folder.</p>
    ${items ? `<ol class="exp-log">${items}</ol>` : '<p class="empty">Nothing logged yet.</p>'}`;
}

// ------------------------------------------------------------------ workflows: the list and the editor are workflows.js

// ------------------------------------------------------------------ events for the lab views
document.addEventListener('click', async (e) => {
  const t = e.target.closest('[data-review],[data-scan],[data-unroot],[data-addroot],[data-act="save-workflow"],[data-act="copy-methods"],[data-act="refresh-methods"],[data-act="scan-all"],[data-act="pick-root"]');
  if (!t) return;
  e.stopPropagation();
  try {
    if (t.dataset.review) return sendReview(t.dataset.review);
    if (t.dataset.scan) { await api('/api/library/scan', { method: 'POST', json: { root: t.dataset.scan } }); toast('Scanned.'); return renderLibrary(); }
    if (t.dataset.unroot) { await api(`/api/library/roots/${encodeURIComponent(t.dataset.unroot)}`, { method: 'DELETE' }); toast('Removed from the library (nothing on disk was touched).'); return renderLibrary(); }
    if (t.dataset.addroot) { await api('/api/library/roots', { method: 'POST', json: { path: t.dataset.addroot } }); toast('Added and scanned.'); return renderLibrary(); }
    const act = t.dataset.act;
    if (act === 'save-workflow') return showSaveWorkflow();            // workflows.js
    if (act === 'copy-methods') { await navigator.clipboard.writeText(state.methods || ''); return toast('Methods copied as Markdown.'); }
    if (act === 'refresh-methods') return tabMethods(($('#methods-root') || {}).parentElement || $('#run-body'), state.run, true);
    if (act === 'scan-all') { await api('/api/library/scan', { method: 'POST', json: {} }); toast('Scanned.'); return renderLibrary(); }
    if (act === 'pick-root') { const p = await invoke('pick_folder'); if (p) $('#root-form').path.value = p; return; }
  } catch (err) { toast(String(err.message || err), true); }
}, true);

document.addEventListener('submit', async (e) => {
  const f = e.target;
  const ids = ['review-form', 'root-form', 'note-form', 'exp-settings-form', 'lab-settings-form'];
  if (!ids.includes(f.id)) return;
  e.preventDefault(); e.stopPropagation();
  try {
    if (f.id === 'review-form') return sendReview('approve');
    if (f.id === 'root-form') {
      await api('/api/library/roots', { method: 'POST', json: { path: f.path.value.trim() } });
      toast('Added and scanned.'); return renderLibrary();
    }
    if (f.id === 'note-form') { if (!f.text.value.trim()) return; await api(`/api/library/experiments/${encodeURIComponent(state.expId)}/notes`, { method: 'POST', json: { text: f.text.value } }); return renderExperiment(state.expId, 'log'); }
    if (f.id === 'exp-settings-form') { await api(`/api/library/experiments/${encodeURIComponent(state.expId)}/settings`, { method: 'PUT', json: { values: readSettingsForm(f) } }); toast('Saved for this experiment.'); return renderExperiment(state.expId, 'settings'); }
    if (f.id === 'lab-settings-form') { await api('/api/settings', { method: 'PUT', json: { values: readSettingsForm(f) } }); toast('Saved as the lab default.'); return renderSettings(); }
  } catch (err) { toast(String(err.message || err), true); }
}, true);

document.addEventListener('input', (e) => {
  if (!['lib-q', 'lib-assay', 'lib-root'].includes(e.target.id)) return;
  state.libFilter = { q: $('#lib-q').value, assay: $('#lib-assay').value, root: $('#lib-root').value };
  const pos = e.target.selectionStart;
  const id = e.target.id;
  drawLibrary();
  const el = $(`#${id}`); el.focus(); if (pos != null && el.setSelectionRange) el.setSelectionRange(pos, pos);
});


// ------------------------------------------------------------------ final figures: the Figures editor (§3.5, Phase 3)
// The figure as a page at its journal width, drawn by the server from the stored results; texts, sizes, colours, the
// page layout and annotations are edited in place (figeditor.js) and saved as versions of the edit set.
function tabFinal(container, d) {
  const out = mountFigureEditor(container, { api, esc, toast, fileUrl, base: state.api, run: d, title: d.title });
  // the movies this version recorded (render_movie steps), listed with their provenance (movie.js)
  import('./movie.js').then((m) => m.mountMovieList(container, { api, base: state.api, icon, run: d })).catch(() => {});
  mountFileGroups(container, d);      // the analysis's files, grouped, Figures open (outputs.js)
  return out;
}
function drawComposite(r) {
  const bust = Date.now();
  return `<p class="report-note">${esc(r.width_mm)} × ${esc(r.height_mm)} mm, ${r.panels.length} panels. ${esc(r.note)}</p>
    <div class="row file-actions">${['svg', 'pdf', 'png'].filter((x) => r.urls[x]).map((x) => `<a class="btn small" href="${esc(state.api + r.urls[x])}" download>${x.toUpperCase()}</a>`).join('')}
      <a class="btn small" href="${esc(state.api + r.urls.legend)}" download>Legend</a></div>
    <img class="composite-img" src="${esc(state.api + r.urls.svg)}?v=${bust}" alt="Composite figure">
    <p class="hint">${esc(r.legend.replace(/\*\*/g, ''))}</p>`;
}
// ------------------------------------------------------------------ interactive gates (drag the cut on the plot)
const PLOT_W = 560, PLOT_H = 150, PAD_L = 10, PAD_R = 10, PAD_T = 14, PAD_B = 22;
const SAMPLE_COLORS = ['#0072B2', '#E69F00', '#009E73', '#CC79A7', '#56B4E9', '#D55E00', '#7A5BA6', '#6C757D'];
function gatePlots(g) {
  return (g.rules || []).map((ru, ri) => {
    const h = ru.hist;
    if (!h) return '';
    const xs = (v) => PAD_L + (v - h.lo) / (h.hi - h.lo) * (PLOT_W - PAD_L - PAD_R);
    const samples = Object.keys(h.samples);
    const curves = samples.map((s, i) => {
      const c = h.samples[s].counts;
      const mx = Math.max(1, ...c.slice(3));
      const pts = c.map((v, k) => `${(xs(h.lo + (k + 0.5) * (h.hi - h.lo) / h.bins)).toFixed(1)},${(PLOT_H - PAD_B - Math.min(1.1, v / mx) * (PLOT_H - PAD_B - PAD_T) / 1.1).toFixed(1)}`).join(' ');
      return `<polyline points="${pts}" fill="none" stroke="${SAMPLE_COLORS[i % SAMPLE_COLORS.length]}" stroke-width="1.2"/>`;
    }).join('');
    // lines first, then every handle on top (staggered by sample), so close cuts can each still be grabbed
    const attrs = (s) => `data-gate="${esc(g.name)}" data-channel="${esc(ru.channel)}" data-sample="${esc(s)}" data-rule="${ri}"`;
    const cutsOf = samples.map((s, i) => ({ s, i, th: ((g.samples[s] || {}).thresholds || {})[ru.channel] })).filter((c) => c.th != null);
    const lines = cutsOf.map(({ s, i, th }) => {
      const x = xs(th).toFixed(1), col = SAMPLE_COLORS[i % SAMPLE_COLORS.length];
      return `<g class="cut" ${attrs(s)}><line x1="${x}" x2="${x}" y1="${PAD_T - 6}" y2="${PLOT_H - PAD_B}" stroke="${col}" stroke-width="2" stroke-dasharray="4 3"/>
        <line class="hit" x1="${x}" x2="${x}" y1="${PAD_T + 40}" y2="${PLOT_H - PAD_B}" stroke="transparent" stroke-width="6"/></g>`;
    }).join('') + cutsOf.map(({ s, i, th }) => {
      const x = xs(th), col = SAMPLE_COLORS[i % SAMPLE_COLORS.length];
      return `<g class="cut handle" ${attrs(s)}><rect x="${(x - 6).toFixed(1)}" y="${PAD_T - 12 + (i % 4) * 13}" width="12" height="12" rx="3" fill="${col}" stroke="white" stroke-width="1"/></g>`;
    }).join('');
    const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => { const v = h.lo + f * (h.hi - h.lo); return `<text x="${xs(v)}" y="${PLOT_H - 6}" text-anchor="middle">${Number(v.toPrecision(3))}</text>`; }).join('');
    const legend = samples.map((s, i) => `<span><svg width="12" height="4" aria-hidden="true"><rect width="12" height="4" fill="${SAMPLE_COLORS[i % SAMPLE_COLORS.length]}"/></svg>${esc(s)}</span>`).join('');
    return `<div class="gate-plot-wrap"><div class="row"><b>${esc(ru.channel)} ${esc(ru.op)}</b>
        <label class="hint"><input type="checkbox" class="lock" data-gate="${esc(g.name)}" data-channel="${esc(ru.channel)}"> move all samples together</label>
        <span class="plot-legend">${legend}</span></div>
      <svg class="gate-plot" viewBox="0 0 ${PLOT_W} ${PLOT_H}" data-gate="${esc(g.name)}" data-rule="${ri}" role="img" aria-label="${esc(g.name)} ${esc(ru.channel)}: drag a cut line">
        <line x1="${PAD_L}" x2="${PLOT_W - PAD_R}" y1="${PLOT_H - PAD_B}" y2="${PLOT_H - PAD_B}" stroke="currentColor" stroke-opacity=".4"/>${curves}${ticks}${lines}</svg>
      <p class="hint">Drag a cut line (or type a value below); % of parent updates as you move it${g.rules.length > 1 ? ' (estimated from this rule alone: the gate has several rules)' : ''}.</p></div>`;
  }).join('');
}
function gateById(name) { return (state.gateData || []).find((g) => g.name === name); }
function pctFor(g, ri, sample, th) {
  const ru = g.rules[ri], h = ru.hist && ru.hist.samples[sample];
  if (!h) return null;
  const w = (ru.hist.hi - ru.hist.lo) / ru.hist.bins;
  let above = h.above;
  h.counts.forEach((c, k) => { const a = ru.hist.lo + k * w, b = a + w; above += th <= a ? c : th >= b ? 0 : c * (b - th) / w; });
  const frac = above / Math.max(1, h.n);
  return 100 * (ru.op.startsWith('>') ? frac : 1 - frac);
}
function setCut(root, gname, channel, sample, value) {
  const g = gateById(gname); if (!g) return;
  const ri = g.rules.findIndex((r) => r.channel === channel);
  const h = g.rules[ri].hist;
  const v = Math.min(h.hi, Math.max(h.lo, value));
  const inp = root.querySelector(`.thr[data-gate="${CSS.escape(gname)}"][data-channel="${CSS.escape(channel)}"][data-sample="${CSS.escape(sample)}"]`);
  if (inp) inp.value = Number(v.toPrecision(5));
  const x = PAD_L + (v - h.lo) / (h.hi - h.lo) * (PLOT_W - PAD_L - PAD_R);
  root.querySelectorAll(`.cut[data-gate="${CSS.escape(gname)}"][data-channel="${CSS.escape(channel)}"][data-sample="${CSS.escape(sample)}"]`).forEach((cut) => {
    cut.querySelectorAll('line').forEach((l) => { l.setAttribute('x1', x); l.setAttribute('x2', x); });
    const r = cut.querySelector('rect'); if (r) r.setAttribute('x', x - 6);
  });
  if (g.rules.length >= 1) {
    const p = pctFor(g, ri, sample, v);
    const cell = root.querySelector(`.pct[data-gate="${CSS.escape(gname)}"][data-sample="${CSS.escape(sample)}"]`);
    if (cell && p != null) cell.textContent = `${p.toFixed(1)}%${g.rules.length > 1 ? ' ≈' : ''}`;
  }
}
let dragging = null;
document.addEventListener('pointerdown', (e) => {
  const cut = e.target.closest('.gate-plot .cut');
  if (!cut) return;
  e.preventDefault();
  const svg = cut.closest('svg'), root = cut.closest('#run-review, #gate-editor');
  dragging = { svg, root, gate: cut.dataset.gate, channel: cut.dataset.channel, sample: cut.dataset.sample };
  svg.setPointerCapture?.(e.pointerId);
});
document.addEventListener('pointermove', (e) => {
  if (!dragging) return;
  const { svg, root, gate, channel, sample } = dragging;
  const g = gateById(gate); const h = g.rules.find((r) => r.channel === channel).hist;
  const box = svg.getBoundingClientRect();
  const x = (e.clientX - box.left) / box.width * PLOT_W;
  const v = h.lo + (x - PAD_L) / (PLOT_W - PAD_L - PAD_R) * (h.hi - h.lo);
  const lock = root.querySelector(`.lock[data-gate="${CSS.escape(gate)}"][data-channel="${CSS.escape(channel)}"]`);
  const targets = lock && lock.checked ? Object.keys(h.samples) : [sample];
  for (const s of targets) setCut(root, gate, channel, s, v);
});
document.addEventListener('pointerup', () => { dragging = null; });
document.addEventListener('input', (e) => {
  const i = e.target;
  if (!i.matches || !i.matches('.thr') || i.value === '') return;
  const root = i.closest('#run-review, #gate-editor');
  setCut(root, i.dataset.gate, i.dataset.channel, i.dataset.sample, Number(i.value));
});

// ------------------------------------------------------------------ 2-D gates: drag the polygon's vertices on a scatter plot
// The payload (tools_review.gate_summary): scatter.samples[s] = {x, y, inside, n_shown, polygon} on the gating scale.
const SC_W = 440, SC_H = 340, SC_L = 62, SC_R = 26, SC_T = 10, SC_B = 30;
function initPolys(gates) {
  state.poly = {}; state.polyEdited = {}; state.polySample = {};
  for (const g of gates || []) {
    if (g.kind !== '2d' || !g.scatter) continue;
    state.poly[g.name] = {};
    for (const [s, v] of Object.entries(g.scatter.samples)) if (v.polygon) state.poly[g.name][s] = v.polygon.map((p) => [...p]);
    state.polyEdited[g.name] = new Set();
    state.polySample[g.name] = Object.keys(g.scatter.samples)[0];
  }
}
function scMap(sc) {
  const [x0, x1] = sc.x_range, [y0, y1] = sc.y_range;
  const fx = (v) => SC_L + (v - x0) / ((x1 - x0) || 1) * (SC_W - SC_L - SC_R);
  const fy = (v) => SC_H - SC_B - (v - y0) / ((y1 - y0) || 1) * (SC_H - SC_T - SC_B);
  const ix = (px) => x0 + (px - SC_L) / (SC_W - SC_L - SC_R) * (x1 - x0);
  const iy = (py) => y0 + (SC_H - SC_B - py) / (SC_H - SC_T - SC_B) * (y1 - y0);
  return { fx, fy, ix, iy };
}
function inPoly(x, y, poly) {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / ((yj - yi) || 1e-12) + xi) inside = !inside;
  }
  return inside;
}
function polyPct(g, s) {
  const d = g.scatter.samples[s], poly = (state.poly[g.name] || {})[s];
  if (!d || !poly || !d.x.length) return null;
  let n = 0; for (let k = 0; k < d.x.length; k++) if (inPoly(d.x[k], d.y[k], poly)) n++;
  return 100 * n / d.x.length;
}
function polyLayer(g) {
  const sc = g.scatter, s = state.polySample[g.name], poly = (state.poly[g.name] || {})[s] || [];
  const { fx, fy } = scMap(sc);
  const pts = poly.map(([x, y]) => `${fx(x).toFixed(1)},${fy(y).toFixed(1)}`).join(' ');
  return `<polygon points="${pts}" fill="#0072B2" fill-opacity=".08" stroke="#0072B2" stroke-width="1.6"/>`
    + poly.map(([x, y], i) => `<circle class="vtx" data-gate="${esc(g.name)}" data-i="${i}" cx="${fx(x).toFixed(1)}" cy="${fy(y).toFixed(1)}" r="6"
        fill="#0072B2" stroke="white" stroke-width="1.5"><title>vertex ${i + 1}: drag; double-click to remove</title></circle>`).join('');
}
function scatterSvg(g) {
  const sc = g.scatter, s = state.polySample[g.name], d = sc.samples[s];
  const { fx, fy } = scMap(sc);
  const dots = d ? d.x.map((x, k) => `<circle cx="${fx(x).toFixed(1)}" cy="${fy(d.y[k]).toFixed(1)}" r="1.1"/>`).join('') : '';
  const tick = (v) => Number(v.toPrecision(3));
  const xt = [0, 0.5, 1].map((f) => { const v = sc.x_range[0] + f * (sc.x_range[1] - sc.x_range[0]); return `<text x="${fx(v)}" y="${SC_H - 12}" text-anchor="middle">${tick(v)}</text>`; }).join('');
  const yt = [0, 0.5, 1].map((f) => { const v = sc.y_range[0] + f * (sc.y_range[1] - sc.y_range[0]); return `<text x="${SC_L - 4}" y="${fy(v) + 3}" text-anchor="end">${tick(v)}</text>`; }).join('');
  return `<svg class="scatter-plot" viewBox="0 0 ${SC_W} ${SC_H}" data-gate="${esc(g.name)}" role="img" aria-label="${esc(g.name)}: ${esc(sc.x_label)} vs ${esc(sc.y_label)}; drag the polygon's corners">
    <rect x="${SC_L}" y="${SC_T}" width="${SC_W - SC_L - SC_R}" height="${SC_H - SC_T - SC_B}" fill="none" stroke="currentColor" stroke-opacity=".25"/>
    <g class="dots">${dots}</g>${xt}${yt}
    <text x="${(SC_L + SC_W - SC_R) / 2}" y="${SC_H - 1}" text-anchor="middle" class="axis-label">${esc(sc.x_label)}</text>
    <text x="9" y="${(SC_T + SC_H - SC_B) / 2}" text-anchor="middle" class="axis-label" transform="rotate(-90 9 ${(SC_T + SC_H - SC_B) / 2})">${esc(sc.y_label)}</text>
    <g class="poly-layer">${polyLayer(g)}</g></svg>`;
}
function gate2dBlock(g, review) {
  if (!g.scatter) return `<div class="review-gate"><b>${esc(g.name)}</b> <span class="hint">2-D gate (no scatter data)</span></div>`;
  const samples = Object.keys(g.scatter.samples);
  const rows = samples.map((s) => `<tr><td>${esc(s)}</td><td class="pct" data-gate="${esc(g.name)}" data-sample="${esc(s)}">${(g.samples[s] || {}).pct_of_parent ?? 'n/a'}%</td>
    <td>${(g.samples[s] || {}).events ?? ''}</td><td class="hint edited" data-gate="${esc(g.name)}" data-sample="${esc(s)}"></td></tr>`).join('');
  return `<div class="review-gate gate2d" data-gate="${esc(g.name)}"><div class="row">
      ${review ? `<label>Population <input type="text" class="rename" data-gate="${esc(g.name)}" value="${esc(g.name)}"></label>` : `<b>${esc(g.name)}</b>`}
      <span class="hint">inside ${esc(g.parent === 'root' ? 'all events' : g.parent)}: ${esc(g.shape || 'polygon')} on ${esc(g.scatter.x_label)} vs ${esc(g.scatter.y_label)}</span></div>
    <div class="gate2d-body"><div>
      <div class="row"><label>Sample <select class="poly-sample" data-gate="${esc(g.name)}">${samples.map((s) => `<option>${esc(s)}</option>`).join('')}</select></label>
        <label class="hint"><input type="checkbox" class="poly-all" data-gate="${esc(g.name)}" checked> change all samples together</label></div>
      <div class="scatter-wrap" data-gate="${esc(g.name)}">${scatterSvg(g)}</div>
      <p class="hint">Drag a corner; double-click a corner to remove it, or the plot to add one. Showing up to ${g.scatter.max_points} events of the parent; % of parent while you drag is estimated from them.</p></div>
      <table class="review-table"><thead><tr><th>Sample</th><th>% of parent</th><th>Events</th><th></th></tr></thead><tbody>${rows}</tbody></table></div></div>`;
}
function redrawPoly(gname, full = false) {
  const g = gateById(gname); if (!g) return;
  document.querySelectorAll(`.scatter-wrap[data-gate="${CSS.escape(gname)}"]`).forEach((w) => {
    if (full) w.innerHTML = scatterSvg(g); else w.querySelector('.poly-layer').innerHTML = polyLayer(g);
  });
  for (const s of state.polyEdited[gname] || []) {
    const p = polyPct(g, s);
    document.querySelectorAll(`.pct[data-gate="${CSS.escape(gname)}"][data-sample="${CSS.escape(s)}"]`).forEach((c) => { if (p != null) c.textContent = `${p.toFixed(1)}% ≈`; });
    document.querySelectorAll(`.edited[data-gate="${CSS.escape(gname)}"][data-sample="${CSS.escape(s)}"]`).forEach((c) => { c.textContent = 'changed'; });
  }
}
function polyTargets(gname) {
  const all = document.querySelector(`.poly-all[data-gate="${CSS.escape(gname)}"]`);
  return all && all.checked ? Object.keys(state.poly[gname]) : [state.polySample[gname]];
}
function editPoly(gname, fn) {
  const cur = state.polySample[gname];
  const base = state.poly[gname][cur];
  for (const s of polyTargets(gname)) {
    // "all together": every sample gets the shown sample's edited shape
    state.poly[gname][s] = fn(base.map((p) => [...p]));
    state.polyEdited[gname].add(s);
  }
  redrawPoly(gname);
}
function polygonChanges() {
  const out = [];
  for (const [gname, edited] of Object.entries(state.polyEdited || {})) {
    if (!edited.size) continue;
    const r3 = (v) => Number(v.toPrecision(4));
    const shapes = Object.fromEntries([...edited].map((s) => [s, state.poly[gname][s].map(([x, y]) => [r3(x), r3(y)])]));
    const all = Object.keys(state.poly[gname]);
    const uniq = new Set(Object.values(shapes).map((p) => JSON.stringify(p)));
    out.push({ gate: gname, polygon: edited.size === all.length && uniq.size === 1 ? Object.values(shapes)[0] : shapes });
  }
  return out;
}
let vdrag = null;
document.addEventListener('pointerdown', (e) => {
  const v = e.target.closest('.scatter-plot .vtx');
  if (!v) return;
  e.preventDefault();
  vdrag = { gate: v.dataset.gate, i: Number(v.dataset.i), svg: v.closest('svg') };
  vdrag.svg.setPointerCapture?.(e.pointerId);
});
document.addEventListener('pointermove', (e) => {
  if (!vdrag) return;
  const g = gateById(vdrag.gate), box = vdrag.svg.getBoundingClientRect();
  const { ix, iy } = scMap(g.scatter);
  const px = (e.clientX - box.left) / box.width * SC_W, py = (e.clientY - box.top) / box.height * SC_H;
  const x = ix(Math.min(SC_W - SC_R, Math.max(SC_L, px))), y = iy(Math.min(SC_H - SC_B, Math.max(SC_T, py)));
  const i = vdrag.i;
  editPoly(vdrag.gate, (p) => { p[i] = [x, y]; return p; });
});
document.addEventListener('pointerup', () => { vdrag = null; });
document.addEventListener('dblclick', (e) => {
  const svg = e.target.closest('.scatter-plot');
  if (!svg) return;
  const gname = svg.dataset.gate, g = gateById(gname);
  const v = e.target.closest('.vtx');
  if (v) {
    const i = Number(v.dataset.i);
    if (state.poly[gname][state.polySample[gname]].length <= 3) return toast('A polygon needs at least 3 corners.', true);
    return editPoly(gname, (p) => { p.splice(i, 1); return p; });
  }
  const box = svg.getBoundingClientRect(), { ix, iy, fx, fy } = scMap(g.scatter);
  const px = (e.clientX - box.left) / box.width * SC_W, py = (e.clientY - box.top) / box.height * SC_H;
  const poly = state.poly[gname][state.polySample[gname]];
  let best = 0, bd = Infinity;            // insert after the corner whose edge passes closest to the click
  poly.forEach(([x, y], k) => {
    const [x2, y2] = poly[(k + 1) % poly.length];
    const ax = fx(x), ay = fy(y), bx = fx(x2), by = fy(y2);
    const t = Math.max(0, Math.min(1, ((px - ax) * (bx - ax) + (py - ay) * (by - ay)) / (((bx - ax) ** 2 + (by - ay) ** 2) || 1)));
    const dd = (ax + t * (bx - ax) - px) ** 2 + (ay + t * (by - ay) - py) ** 2;
    if (dd < bd) { bd = dd; best = k; }
  });
  editPoly(gname, (p) => { p.splice(best + 1, 0, [ix(px), iy(py)]); return p; });
});
document.addEventListener('change', (e) => {
  if (!e.target.matches || !e.target.matches('.poly-sample')) return;
  state.polySample[e.target.dataset.gate] = e.target.value;
  redrawPoly(e.target.dataset.gate, true);
});

// adjust gates on a finished analysis -> a new version (no model)
async function showGateEditor() {
  const d = state.run, el = $('#run-review');
  el.dataset.rid = 'gate-editor';
  el.innerHTML = '<div class="question" id="gate-editor"><p class="empty">Rebuilding the gates on the files…</p></div>';
  try {
    const { gates } = await api(`/api/runs/${encodeURIComponent(d.id)}/gates`);
    state.gateData = gates; initPolys(gates);
    const blocks = gates.filter((g) => (g.rules || []).length || g.kind === '2d').map((g) => {
      if (g.kind === '2d') return gate2dBlock(g, false);
      const samples = Object.keys(g.samples);
      const head = g.rules.map((ru) => `<th>${esc(ru.channel)} ${esc(ru.op)}</th>`).join('');
      const rows = samples.map((s) => `<tr><td>${esc(s)}</td>${g.rules.map((ru) => { const v = (g.samples[s].thresholds || {})[ru.channel];
        return `<td><input type="number" step="any" class="thr" data-gate="${esc(g.name)}" data-channel="${esc(ru.channel)}" data-sample="${esc(s)}" data-orig="${v ?? ''}" value="${v ?? ''}"></td>`; }).join('')}
        <td class="pct" data-gate="${esc(g.name)}" data-sample="${esc(s)}">${g.samples[s].pct_of_parent ?? 'n/a'}%</td></tr>`).join('');
      return `<div class="review-gate"><b>${esc(g.name)}</b> <span class="hint">inside ${esc(g.parent === 'root' ? 'all events' : g.parent)}</span>
        ${gatePlots(g)}<table class="review-table"><thead><tr><th>Sample</th>${head}<th>% of parent</th></tr></thead><tbody>${rows}</tbody></table></div>`;
    }).join('');
    $h('#gate-editor').innerHTML = `<div class="who">Adjust the gates of this analysis</div>
      <p class="hint">Move any cut or polygon corner. A new version is made from the agent's own recorded steps with your gates, without the model: every output, metric and cited number is recomputed; this version is kept.</p>
      ${blocks}<div class="row review-actions"><button class="btn primary" data-act="make-regate">Make a new version with these gates</button>
      <button class="btn" data-act="close-editor">Cancel</button></div>`;
  } catch (e) { $h('#gate-editor').innerHTML = `<div class="error-box">${esc(e.message)}</div>`; }
}
// adjust any assay on a finished analysis: its review cards rebuilt without the model -> a new version
async function showAdjust() {
  const d = state.run, el = $('#run-review');
  el.dataset.rid = 'adjust';
  el.innerHTML = '<div class="question" id="adjust-editor"><p class="empty">Rebuilding the analysis on its files (no model)…</p></div>';
  try {
    const got = await api(`/api/runs/${encodeURIComponent(d.id)}/adjust`);
    const cards = got.reviews.filter((r) => CARD_KINDS.includes(r.kind));
    if (!cards.length) throw new Error('nothing here can be adjusted without the model; use Revise');
    const fu = (p) => fileUrl(d.id, got.files_prefix + p);
    bindCards(cards, fu);
    state.adjustCards = cards;
    $h('#adjust-editor').innerHTML = `<div class="who">Adjust this analysis</div>
      <p class="hint">The same checks the agent offers during a run. Change anything below; a new version is made from the agent's own recorded steps with your changes, without the model: every output, metric and cited number is recomputed. This version is kept.</p>
      ${cards.map((r) => `<section class="adjust-card"><h2>${esc(r.title || r.kind)}</h2>${renderCard(r, fu)}</section>`).join('')}
      <div class="row review-actions"><button class="btn primary" data-act="make-adjust">Make a new version with these changes</button>
      <button class="btn" data-act="close-editor">Cancel</button></div>`;
    mountAdjustEffect($('#adjust-editor'), { cards, run: d.id, api });   // the live effect beside the cards (adjust.js)
  } catch (e) { $h('#adjust-editor').innerHTML = `<div class="error-box">${esc(e.message)}</div><button class="btn" data-act="close-editor">Close</button>`; }
}
function showRevise() {
  const el = $('#run-review');
  el.dataset.rid = 'revise';
  el.innerHTML = `<form class="question" id="revise-form"><div class="who">Revise this analysis</div>
    <p class="hint">Say what to change, for example “split cluster 3”, “redo the statistics without m2”, “gate T cells inside lymphocytes instead”. The agent redoes the analysis with the change and keeps everything else; this version is kept.</p>
    <textarea name="request" rows="3" class="grow" required placeholder="What should change?"></textarea>
    <div class="row"><button class="btn primary">Start the new version</button><button type="button" class="btn" data-act="close-editor">Cancel</button></div></form>`;
  $('#revise-form textarea').focus();
}
document.addEventListener('click', async (e) => {
  const t = e.target.closest('[data-act="adjust-gates"],[data-act="adjust-any"],[data-act="make-adjust"],[data-act="revise"],[data-act="make-regate"],[data-act="close-editor"]');
  if (!t) return;
  e.stopPropagation();
  const d = state.run;
  try {
    if (t.dataset.act === 'adjust-gates') return showGateEditor();
    if (t.dataset.act === 'adjust-any') return showAdjust();
    if (t.dataset.act === 'make-adjust') {
      const root = $('#adjust-editor');
      const responses = (state.adjustCards || []).map((r) => ({ kind: r.kind, decision: 'adjust', ...collectCard(r, root) }))
        .filter((x) => Object.keys(x).length > 2);
      if (!responses.length) return toast('Change something first.', true);
      // the environment changed since the analysis ran: the differences are shown and confirmed first (environment.js)
      const r = await withEnvConfirm((allow) => api(`/api/runs/${encodeURIComponent(d.id)}/adjust`, { method: 'POST', json: { responses, allow_env_change: allow } }));
      window.BAKeep?.offerAdjust({ kind: 'adjust', run: r.id, base: d.id, changes: r.changes });   // "Use this next time?"
      await loadRuns(); return go(`#/run/${encodeURIComponent(r.id)}/report`);
    }
    if (t.dataset.act === 'revise') return showRevise();
    if (t.dataset.act === 'close-editor') { $('#run-review').innerHTML = ''; $('#run-review').dataset.rid = ''; return; }
    if (t.dataset.act === 'make-regate') {
      const { changes } = collectReview('gates', '#gate-editor');
      if (!changes.length) return toast('Move at least one cut first.', true);
      const r = await withEnvConfirm((allow) => api(`/api/runs/${encodeURIComponent(d.id)}/regate`, { method: 'POST', json: { changes, allow_env_change: allow } }));
      window.BAKeep?.offerAdjust({ kind: 'gates', run: r.id, base: d.id, changes });              // "Use this next time?"
      await loadRuns(); return go(`#/run/${encodeURIComponent(r.id)}/report`);
    }
  } catch (err) { toast(String(err.message || err), true); }
}, true);
document.addEventListener('submit', async (e) => {
  if (e.target.id !== 'revise-form') return;
  e.preventDefault(); e.stopPropagation();
  try {
    const r = await api(`/api/runs/${encodeURIComponent(state.run.id)}/revise`, { method: 'POST', json: { request: e.target.request.value } });
    await loadRuns(); go(`#/run/${encodeURIComponent(r.id)}/steps`);
  } catch (err) { toast(String(err.message || err), true); }
}, true);

// ------------------------------------------------------------------ projects
// A project is a folder the scientist gives BenchAnalyst: it is scanned, each experiment folder is identified from its
// files (with a confidence and the evidence), and every analysis in it is started and followed from one page.
const ASSAY_LABELS = { flow: 'Flow cytometry', scrna: 'Single-cell RNA-seq', ihc: 'IHC (brightfield)', if: 'Immunofluorescence',
  westernblot: 'Western blot', gel: 'DNA gel', elisa: 'ELISA', qpcr: 'qPCR', platereader: 'Plate reader' };
Object.assign(ASSAY_LABELS, { bulkrna: 'Bulk RNA-seq', proteomics: 'Proteomics' });   // omics assays
Object.assign(ASSAY_LABELS, { calcium: 'Calcium imaging', multiplex: 'Multiplex immunoassay', survival: 'Survival and tumour growth',
  ihc3d: 'IHC or IF z-stacks', seahorse: 'Seahorse XF', plate: 'Plate reader' });
async function renderProjects() {
  main().innerHTML = `<div class="page"><div class="page-head"><h1>Projects</h1></div>
    <div class="page-meta">Give BioAnalyst the folder a project lives in: on this computer, a mounted server or NAS share, or a cloud-sync folder.
      It scans every subfolder, recognizes each experiment from its files (FCS, count matrices, qPCR exports, plate grids and maps, blot scans, IHC and fluorescence images),
      and keeps the analyses next to the data. Nothing is copied or moved.</div>
    <div id="proj-body"><p class="empty">Loading…</p></div></div>`;
  try {
    const d = await api('/api/projects');
    const cards = d.projects.map((p) => `<a class="proj-card" href="#/project/${encodeURIComponent(p.id)}">
        <div class="row"><b class="grow">${esc(p.label)}</b><span class="tag">${esc(KIND[p.kind] || p.kind)}</span>${p.online ? '' : '<span class="tag block">offline</span>'}</div>
        <div class="hint mono">${esc(p.path)}</div>${p.description ? `<p>${esc(p.description)}</p>` : ''}
        <div class="proj-counts">${Object.entries(p.by_assay).map(([a, n]) => `<span class="tag">${n} ${esc(ASSAY_LABELS[a] || a)}</span>`).join(' ')}</div>
        <div class="hint">${p.n_experiments} experiments, ${p.analyzed} analyzed${p.running ? `, ${p.running} running` : ''}${p.attention ? `, <span class="unhandled">${p.attention} need you</span>` : ''}</div></a>`).join('');
    const sugg = (d.suggestions || []).map((s) => `<li><span class="tag">${esc(KIND[s.kind] || s.kind)}</span> <span class="mono">${esc(s.path)}</span>
      <button class="btn" data-newproj="${esc(s.path)}">Make a project</button></li>`).join('');
    $('#proj-body').innerHTML = `${cards ? `<div class="proj-grid">${cards}</div>` : ''}
      <form class="fieldset" id="project-form"><h2>New project</h2>
        <div class="row"><input type="text" name="name" placeholder="Name, e.g. Ifng knockout study" class="grow" required>
        <input type="text" name="path" class="grow" placeholder="Folder, e.g. /Volumes/LabShare/Ifng or ~/Library/CloudStorage/OneDrive-Lab/Ifng" required>
        ${DESKTOP ? '<button type="button" class="btn" data-act="pick-proj">Choose folder…</button>' : ''}</div>
        <input type="text" name="description" placeholder="What the project is about (optional)">
        <div class="row"><button class="btn primary">Scan and create</button><span class="hint">A server share must be mounted first; it then appears under /Volumes.</span></div></form>
      ${sugg ? `<section class="fieldset"><h2>Found on this computer</h2><ul class="suggest-roots">${sugg}</ul></section>` : ''}`;
  } catch (e) { $('#proj-body').innerHTML = `<div class="error-box">${esc(e.message)}</div>`; }
}
async function renderProject(id) {
  if (!$('#project-root') || state.projId !== id) main().innerHTML = `<div class="page" id="project-root"><p class="empty">Loading…</p></div>`;
  let d;
  try { d = await api(`/api/projects/${encodeURIComponent(id)}`); } catch (e) { main().innerHTML = `<div class="page"><div class="error-box">${esc(e.message)}</div></div>`; return; }
  state.projId = id; state.project = d;
  const p = d.project;
  const rows = d.experiments.map((e) => {
    const det = e.detected || {}, lr = e.latest;
    const conf = e.override ? 'confirmed' : det.confidence || 'low';
    const status = e.queued ? '<span class="st st-queued"><span class="dot"></span>Queued</span>'
      : lr ? `<a href="#/run/${encodeURIComponent(lr.id)}">${statusMark(statusOf(lr))}</a>` : '<span class="hint">not analyzed</span>';
    return `<tr class="${e.missing ? 'missing' : ''}"><td><a href="#/exp/${encodeURIComponent(e.id)}">${esc(e.name)}</a>${e.relpath !== e.name ? `<div class="hint mono">${esc(e.relpath)}</div>` : ''}</td>
      <td>${e.assay ? `<span class="tag">${esc(ASSAY_LABELS[e.assay] || e.assay)}</span>` : '<span class="unhandled">unknown</span>'}
        <span class="tag conf-${esc(conf)}" title="${esc((det.evidence || []).join('; '))}">${esc(conf)}</span>
        ${(det.issues || []).length ? `<div class="hint">${esc(det.issues[0])}</div>` : ''}</td>
      <td>${e.n_data_files || 0}${det.n_samples ? `, ${det.n_samples} samples` : ''}</td>
      <td>${e.sheet ? esc(e.sheet) : '<span class="unhandled">needs a sheet</span>'}</td><td>${status}</td>
      <td class="row">${e.sheet && !(lr && ['running', 'queued'].includes(lr.status)) ? `<button class="btn small" data-analyze="${esc(e.id)}">Analyze</button>` : ''}</td></tr>`;
  }).join('');
  const todo = d.experiments.filter((e) => e.sheet && !e.missing && !(e.latest && e.latest.status === 'finished')).length;
  const needSheet = d.experiments.filter((e) => !e.sheet).length;
  const act = d.activity.slice(0, 25).map((ev) => `<li><span class="when">${esc(ev.time.slice(5, 16))}</span> <a href="#/exp/${encodeURIComponent(ev.experiment_id)}">${esc(ev.experiment)}</a>
    <span class="what">${esc(ev.kind.replace('_', ' '))}</span> ${esc(ev.text || ev.title || ev.decision || ev.reason || ev.question || '')}</li>`).join('');
  main().innerHTML = `<div class="page" id="project-root"><div class="page-head"><h1>${esc(p.label)}</h1>
      <div class="actions"><button class="btn" data-act="proj-scan">Scan again</button>
      <button class="btn primary" data-act="proj-analyze" ${todo ? '' : 'disabled'}>Analyze all new (${todo})</button></div></div>
    <div class="page-meta"><span class="mono">${esc(p.path)}</span><span class="tag">${esc(KIND[p.kind] || p.kind)}</span>${p.description ? `<span>${esc(p.description)}</span>` : ''}
      ${p.scanned ? `<span>Scanned ${esc(fullWhen(p.scanned))}</span>` : ''}</div>
    <div class="proj-summary">${Object.entries(p.by_assay).map(([a, n]) => `<span class="chip"><b>${n}</b> ${esc(ASSAY_LABELS[a] || a)}</span>`).join('')}
      <span class="chip"><b>${p.analyzed}</b> analyzed</span>${p.running ? `<span class="chip"><b>${p.running}</b> running</span>` : ''}
      ${p.attention ? `<span class="chip warn"><b>${p.attention}</b> need you</span>` : ''}${needSheet ? `<span class="chip warn"><b>${needSheet}</b> need a sheet</span>` : ''}</div>
    <table class="files experiments project-table"><thead><tr><th>Experiment</th><th>Identified as</th><th>Data</th><th>Sheet</th><th>Latest analysis</th><th></th></tr></thead>
      <tbody>${rows || '<tr><td colspan="6" class="empty">No experiments found in this folder.</td></tr>'}</tbody></table>
    <p class="hint">Confidence: <b>high</b> the files (and the sheet) are unambiguous; <b>medium</b> from the files alone; <b>low</b> a guess, check it.
      Open an experiment to correct its type or start its sheet from the draft.</p>
    <h2 class="section-title">Figure across analyses</h2>
    <section class="fieldset" id="proj-figure"><p class="hint">Put panels of several analyses of this project into one lettered figure (saved in
      <span class="mono">BenchAnalyst/figures</span> next to the data). Each panel keeps the style chosen in its analysis's Final figures tab.</p>
      <button class="btn" data-act="proj-fig-load" ${d.experiments.some((e) => e.latest && e.latest.status === 'finished') ? '' : 'disabled'}>Choose panels…</button>
      <div id="proj-fig-body"></div></section>
    <h2 class="section-title">Recent activity</h2>${act ? `<ol class="act-log">${act}</ol>` : '<p class="empty">Nothing yet.</p>'}</div>`;
  const busy = d.experiments.some((e) => e.queued || (e.latest && ['running', 'queued'].includes(e.latest.status)));
  clearTimeout(state.projTimer);
  if (busy) state.projTimer = setTimeout(() => { if (state.route.view === 'project' && state.route.id === id) renderProject(id); }, 4000);
}
document.addEventListener('click', async (e) => {
  const t = e.target.closest('[data-newproj],[data-analyze],[data-act="proj-scan"],[data-act="proj-analyze"],[data-act="pick-proj"],[data-act="proj-fig-load"],[data-act="proj-fig-make"]');
  if (!t) return;
  e.preventDefault(); e.stopPropagation();
  try {
    if (t.dataset.newproj) { const f = $('#project-form'); f.path.value = t.dataset.newproj; f.name.value ||= t.dataset.newproj.split('/').pop(); f.name.focus(); return; }
    if (t.dataset.analyze) {
      const r = await api(`/api/library/experiments/${encodeURIComponent(t.dataset.analyze)}/runs`, { method: 'POST', json: {} });
      await loadRuns(); return go(`#/run/${encodeURIComponent(r.id)}/steps`);
    }
    const act = t.dataset.act;
    if (act === 'proj-scan') { t.disabled = true; await api(`/api/projects/${encodeURIComponent(state.projId)}/scan`, { method: 'POST' }); toast('Scanned.'); return renderProject(state.projId); }
    if (act === 'proj-analyze') {
      const r = await api(`/api/projects/${encodeURIComponent(state.projId)}/analyze`, { method: 'POST', json: {} });
      toast(`${r.queued.length} analyses queued; they run one after another and stop for your reviews.`); return renderProject(state.projId);
    }
    if (act === 'proj-fig-load') {
      const body = $('#proj-fig-body'); body.innerHTML = '<p class="empty">Drawing each analysis\'s panels…</p>';
      const runs = state.project.experiments.filter((x) => x.latest && x.latest.status === 'finished');
      const lists = await Promise.all(runs.map(async (x) => {
        try { return { e: x, m: await api(`/api/runs/${encodeURIComponent(x.latest.id)}/final-figures`) }; } catch { return { e: x, m: null }; }
      }));
      const items = lists.filter((l) => l.m && l.m.panels.length).map((l) => `<fieldset class="proj-fig-exp"><legend>${esc(l.e.name)}</legend>
        ${l.m.panels.map((pn) => `<label class="proj-fig-pick"><input type="checkbox" data-run="${esc(l.e.latest.id)}" data-panel="${esc(pn.id)}">
          <img src="${esc(fileUrl(l.e.latest.id, pn.files.svg))}" alt=""><span>${esc(pn.title)}</span></label>`).join('')}</fieldset>`).join('');
      body.innerHTML = items ? `<p class="hint">Tick panels in the order they should appear (A, B, C…).</p>${items}
        <div class="row"><label>File name <input type="text" id="pf-name" value="Figure_1"></label>
          <label class="grow">Title <input type="text" id="pf-title" placeholder="e.g. Drug X reduces IL-6 in three assays"></label>
          <label>Page width <select id="pf-journal"><option value="double">double column (174 mm)</option><option value="onehalf">1.5 columns (114 mm)</option><option value="single">single column (85 mm)</option></select></label>
          <label>Columns <select id="pf-cols"><option>1</option><option selected>2</option><option>3</option><option>4</option></select></label>
          <button class="btn primary" data-act="proj-fig-make">Make the figure</button></div><div id="pf-out"></div>`
        : '<p class="empty">The finished analyses stored no per-sample results to draw.</p>';
      state.pfOrder = [];
      return;
    }
    if (act === 'proj-fig-make') {
      const order = (state.pfOrder || []).filter((k) => { const [r, pn] = k.split('|'); const c = document.querySelector(`[data-run="${CSS.escape(r)}"][data-panel="${CSS.escape(pn)}"]`); return c && c.checked; });
      if (!order.length) { toast('Tick at least one panel.', true); return; }
      const out = $('#pf-out'); out.innerHTML = '<p class="empty">Putting the panels together…</p>';
      const r = await api(`/api/projects/${encodeURIComponent(state.projId)}/figure`, { method: 'POST', json: {
        name: $('#pf-name').value, title: $('#pf-title').value, journal: $('#pf-journal').value, cols: Number($('#pf-cols').value),
        items: order.map((k) => { const [run, panel] = k.split('|'); return { run, panel }; }) } });
      out.innerHTML = drawComposite(r);
      return;
    }
    if (act === 'pick-proj') { const p = await invoke('pick_folder'); if (p) { const f = $('#project-form'); f.path.value = p; f.name.value ||= p.split('/').pop(); } return; }
  } catch (err) { toast(String(err.message || err), true); }
}, true);
document.addEventListener('change', (e) => {
  const c = e.target;
  if (!c.dataset || !c.dataset.panel || !c.closest('#proj-figure')) return;
  const k = `${c.dataset.run}|${c.dataset.panel}`;
  state.pfOrder = (state.pfOrder || []).filter((x) => x !== k);
  if (c.checked) state.pfOrder.push(k);
  document.querySelectorAll('#proj-figure [data-panel]').forEach((i) => {
    const n = state.pfOrder.indexOf(`${i.dataset.run}|${i.dataset.panel}`);
    i.closest('label').dataset.letter = n >= 0 ? String.fromCharCode(65 + n) : '';
  });
});
document.addEventListener('submit', async (e) => {
  if (e.target.id !== 'project-form') return;
  e.preventDefault(); e.stopPropagation();
  const f = e.target, btn = f.querySelector('button.primary');
  btn.disabled = true; btn.textContent = 'Scanning…';
  try {
    const p = await api('/api/projects', { method: 'POST', json: { name: f.name.value.trim(), path: f.path.value.trim(), description: f.description.value.trim() } });
    go(`#/project/${encodeURIComponent(p.id)}`);
  } catch (err) { toast(String(err.message || err), true); btn.disabled = false; btn.textContent = 'Scan and create'; }
}, true);
// ------------------------------------------------------------------ backend state (desktop)
function applyBackend(info) {
  const was = state.backend.status;
  state.backend = info;
  state.api = info.url || '';
  state.token = info.token || null;
  const dot = $('#backend-dot');
  dot.className = 'dot ' + (info.status === 'ready' ? 'ready' : info.status === 'failed' ? 'failed' : 'starting');
  if (info.status === 'ready' && was !== 'ready') {
    loadRuns().then(() => route()); refreshConflicts();
    biomanagerConnection(true).then(biomanagerDot).catch(() => {});      // the sidebar's BioManager dot
    takeLinks();
  }
  else if (info.status !== 'ready') {
    if (was === 'ready') toast(info.status === 'failed' ? 'The analysis backend stopped.' : 'The analysis backend is restarting…', info.status === 'failed');
    if (state.route.view !== 'settings') renderBackendWait();
  }
}
// In the app, a link to a web page (BioManager's) opens in the default browser: the window opens no window of its own
if (DESKTOP) {
  document.addEventListener('click', (e) => {
    const a = e.target.closest && e.target.closest('a[href]');
    if (!a || e.defaultPrevented || e.button !== 0) return;
    const href = a.getAttribute('href') || '';
    if (!/^https?:\/\//i.test(href) || (a.target !== '_blank' && new URL(href).origin === location.origin)) return;
    e.preventDefault();
    invoke('open_external', { url: href }).catch((err) => toast(String(err), true));
  }, true);
}
// bioanalyst:// links macOS opened the app with (src-tauri/src/links.rs): shown once the analysis server answers
async function takeLinks() {
  if (!DESKTOP || state.backend.status !== 'ready') return;
  const links = await invoke('take_links').catch(() => []);
  for (const l of links) await openLink(l);
}
function renderBackendWait() {
  const b = state.backend;
  if (b.status === 'installing') { renderSetup(b); return; }
  if (b.status === 'failed' && b.managed) {
    main().innerHTML = `<div class="page setup-page"><div class="page-head"><h1>BioAnalyst could not finish setting up</h1></div>
      <div class="error-box">${esc(b.error || 'The setup stopped.')}</div>
      <p>The first start downloads Python and the analysis tools. What was already downloaded is kept, so trying again continues from there.</p>
      <p class="row"><button class="btn primary" data-act="restart">Try again</button><button class="btn" data-act="open-log">Open log</button></p></div>`;
    return;
  }
  if (b.status === 'failed') {
    main().innerHTML = `<div class="page"><div class="page-head"><h1>The analysis backend is not running</h1></div>
      <div class="error-box">${esc(b.error || 'It exited.')}</div>
      <p>BioAnalyst runs its Python analysis server from <code>${esc(b.venv || 'project/.venv')}</code>. If that environment is missing, create it:</p>
      <pre class="log">cd project\nuv venv .venv\nuv pip install --python .venv/bin/python -e '.[dev]'</pre>
      <p class="row"><button class="btn primary" data-act="restart">Start it again</button><a class="btn" href="#/settings">Settings</a><button class="btn" data-act="open-log">Open log</button></p></div>`;
  } else {
    main().innerHTML = `<div class="page"><div class="empty"><b>Starting the analysis backend…</b>${statusMark('running')} This takes a few seconds the first time.</div></div>`;
  }
}

// first start of the installed app: Python and the analysis tools are downloaded once (src-tauri/src/setup.rs)
function renderSetup(b) {
  const p = b.setup || { step: 1, steps: 3, title: 'Preparing', downloaded: 0 };
  let el = document.getElementById('setup-progress');
  if (!el) {
    main().innerHTML = `<div class="page setup-page"><div class="page-head"><h1>Setting up BioAnalyst</h1></div>
      <p class="setup-lede">The first start downloads Python and the analysis tools, about 1 GB, and takes a few minutes. It happens once; later starts take seconds. Your data is not uploaded.</p>
      <ol id="setup-progress" class="setup-steps" aria-live="polite"></ol>
      <p class="setup-line muted" id="setup-line"></p></div>`;
    el = document.getElementById('setup-progress');
  }
  const names = ['Preparing', 'Python', 'Analysis tools'];
  el.innerHTML = names.map((n, i) => {
    const k = i + 1, st = k < p.step ? 'done' : k === p.step ? 'now' : 'todo';
    const extra = k === 3 && k === p.step && p.downloaded ? ` <span class="muted">${p.downloaded} packages downloaded</span>` : '';
    return `<li class="${st}">${st === 'now' ? '<span class="sl sl-running" aria-hidden="true"></span>' : ''}<b>${esc(k === p.step ? p.title : n)}</b>${extra}</li>`;
  }).join('');
  document.getElementById('setup-line').textContent = p.line || '';
}

// ------------------------------------------------------------------ live updates
let refreshTimer = null;
function scheduleRefresh(ids) {
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(() => {
    loadRuns();
    const r = state.route;
    if (r.view === 'run' && (!ids || ids.includes(r.id))) loadRun(r.id);
  }, 120);
}
async function refreshConflicts() {
  try { state.conflicts = await api('/api/conflicts'); updateConflictCount(); } catch { /* optional */ }
}
function startPolling() {
  // browser only: the desktop app gets events from its file watcher instead
  const tick = async () => {
    const active = state.runs.some((r) => r.status === 'running' || r.status === 'queued') ||
      (state.run && (state.run.status === 'running' || state.run.status === 'queued'));
    scheduleRefresh(null);
    setTimeout(tick, active ? 2000 : 8000);
  };
  setTimeout(tick, 2000);
}

// ------------------------------------------------------------------ events
document.addEventListener('click', async (e) => {
  const t = e.target.closest('[data-act],[data-cite],[data-fig],[data-answer],[data-unpick],[data-suggest],[data-open-file],.steps .res');
  if (!t) return;
  if (t.matches('.steps .res')) { t.classList.toggle('open'); return; }
  if (t.dataset.cite) { e.preventDefault(); openCite(t, state.route.view === 'run' ? state.route.id : null); return; }
  if (t.dataset.fig) { const img = $('#lightbox-img'); img.src = fileUrl(state.run.id, t.dataset.fig); $('#lightbox-cap').textContent = figId(t.dataset.fig); $('#lightbox').showModal(); return; }
  if (t.dataset.answer !== undefined) { sendAnswer(t.dataset.answer); return; }
  if (t.dataset.unpick !== undefined) { state.picked.splice(+t.dataset.unpick, 1); drawPicked(); return; }
  if (t.dataset.suggest) { const key = $('#chat-root').dataset.key; ask(key, t.dataset.suggest); return; }
  if (t.dataset.openFile) { e.preventDefault(); try { await invoke('open_run_path', { id: state.run.id, rel: t.dataset.openFile }); } catch (err) { toast(String(err), true); } return; }
  const act = t.dataset.act;
  try {
    if (act === 'open-folder') await invoke('open_run_path', { id: state.run.id, rel: '' });
    else if (act === 'export') { const p = await invoke('export_run', { id: state.run.id }); if (p) toast(`Saved ${p}`); }
    else if (act === 'save-repro') { const p = await invoke('save_run_file', { id: state.run.id, rel: 'reproduce.py' }); if (p) toast(`Saved ${p}`); }
    else if (act === 'pick-files') { saveDraft(); const ps = await invoke('pick_files'); for (const p of ps || []) if (!state.picked.some((x) => x.path === p)) state.picked.push({ path: p, dir: false }); drawPicked(); }
    else if (act === 'pick-folder') {
      saveDraft(); const p = await invoke('pick_folder');
      if (p && !state.picked.some((x) => x.path === p)) state.picked.push({ path: p, dir: true });
      drawPicked();
      const t = $('#f-title'); if (p && t && !t.value) { t.value = p.split('/').pop(); saveDraft(); }
    }
    else if (act === 'sheet-template') { const ta = $('#f-sheet'); if (!ta.value.trim()) ta.value = SHEET_TEMPLATE; ta.focus(); }
    else if (act === 'check-new') { const f = $('#new-form'); await checkEndpoint(f.base_url.value.trim(), f.model.value.trim(), $('#new-endpoint')); }
    else if (act === 'check-settings') { const f = $('#endpoint-form'); await checkEndpoint(f.base_url.value.trim(), f.model.value.trim(), $('#settings-endpoint')); }
    else if (act === 'restart') { await invoke('restart_backend'); toast('Restarting the analysis backend…'); }
    else if (act === 'open-log') await invoke('open_backend_log');
    else if (act === 'save-backend') {
      const s = await invoke('get_settings');
      await invoke('save_settings', { settings: { ...s, venv: $('#s-venv').value.trim() || null, home: $('#s-home').value.trim() || null } });
      await invoke('restart_backend'); toast('Saved. Restarting the analysis backend…');
    }
  } catch (err) { toast(String(err.message || err), true); }
});

document.addEventListener('submit', async (e) => {
  const f = e.target;
  e.preventDefault();
  if (f.id === 'answer-form') sendAnswer(f.answer.value);
  else if (f.id === 'chat-form') { const q = f.q.value; f.q.value = ''; ask($('#chat-root').dataset.key, q); }
  else if (f.id === 'new-form') startAnalysis(f);
  else if (f.id === 'endpoint-form') {
    const el = $('#settings-endpoint');
    try {
      state.config = await api('/api/config', { method: 'PUT', json: { base_url: f.base_url.value.trim(), model: f.model.value.trim() } });
      if (DESKTOP) { const s = await invoke('get_settings'); await invoke('save_settings', { settings: { ...s, base_url: state.config.base_url, model: state.config.model } }); }
      state.draft = null;
      el.className = 'endpoint-state ok'; el.textContent = 'Saved. New analyses and chats use this endpoint.';
      checkEndpoint(state.config.base_url, state.config.model, el);
    } catch (err) { el.className = 'endpoint-state bad'; el.textContent = err.message; }
  }
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && !$('#inspector').hidden) closeInspector();
  if (e.key === 'Enter' && !e.shiftKey && e.target.matches('#chat-form textarea')) { e.preventDefault(); e.target.form.requestSubmit(); }
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'n' && !e.shiftKey) { e.preventDefault(); go('#/new'); }
});
document.addEventListener('input', (e) => { if (e.target.id === 'run-filter') renderRunList(); });
$('#insp-close').addEventListener('click', closeInspector);
window.addEventListener('hashchange', () => { saveDraft(); route(); });

// ------------------------------------------------------------------ start
function fillIcons(root = document) {
  root.querySelectorAll('.ic-slot[data-icon]').forEach((s) => { if (!s.firstChild) s.innerHTML = icon(s.dataset.icon, 18); });
}
// data colours (sample dots, painted wells) and grid sizes: the CSP allows no inline style attributes, so markup carries
// them as data-bg / data-gc / data-cols and they are set through the CSSOM when the nodes arrive
function applyDataStyles(root) {
  if (!root.querySelectorAll) return;
  const all = [root, ...root.querySelectorAll('[data-bg],[data-gc],[data-cols]')];
  for (const el of all) {
    if (!el.dataset) continue;
    if (el.dataset.bg !== undefined) el.style.background = el.dataset.bg || 'transparent';
    if (el.dataset.gc) el.style.setProperty('--gc', el.dataset.gc);
    if (el.dataset.cols) el.style.setProperty('--cols', el.dataset.cols);
  }
}
new MutationObserver((ms) => { for (const m of ms) for (const n of m.addedNodes) if (n.nodeType === 1) applyDataStyles(n); })
  .observe(document.documentElement, { childList: true, subtree: true });

// helpers the page modules (results.js, settings.js) borrow; they call them only after the app has started
window.BA = { state, api, esc, icon, main, fileUrl, toast, prefs, go, openCite, tabReport, tabFindings, tabMethods, stepThumb,
  applyTheme, applyRail, loadProviders, statusMark, invoke, DESKTOP, APP_NAME, PROVIDER_ICON, sendTurn, loadRuns, tabFiles,
  reload: () => { if (state.route.view === 'run' && state.run) loadRun(state.run.id, true); },
  refreshRun: () => { if (state.route.view === 'run' && state.run) renderRun(true); } };
// a "Use this next time?" offer answered or left (keep.js): the History's "Keep…" links follow
document.addEventListener('toggle', (e) => { if (e.target.id === 'live-steps') prefs.set('live.steps.open', e.target.open); }, true);
document.addEventListener('keep-changed', () => { if (state.historyOpen && state.run && state.route.view === 'run') renderComposer(state.run, stageOf(state.route, state.run)); });

async function init() {
  document.title = APP_NAME;
  initAttention({ route: () => state.route, go, hrefOf: analysisHref, appName: APP_NAME });
  bindTreeFolders({ api, loadRuns, toast, renderTree, tree: () => state.tree });
  $('#brand-name').textContent = APP_NAME;           // in BioAnalyst's blue, as BioManager's rail shows its own name
  fillIcons();
  applyTheme();
  applyRail();
  if (DESKTOP) {
    await TAURI.event.listen('backend-state', (e) => applyBackend(e.payload));
    await TAURI.event.listen('runs-changed', (e) => scheduleRefresh(e.payload && e.payload.ids));
    await TAURI.event.listen('open-link', () => takeLinks());
    applyBackend(await invoke('backend_info'));
    if (state.backend.status !== 'ready') renderBackendWait();
  } else {
    $('#backend-dot').className = 'dot ready';
    await loadRuns();
    route();
    refreshConflicts();
    startPolling();
  }
}
init();
