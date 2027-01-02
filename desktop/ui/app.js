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
import { addPaths, attachmentContext, bindComposer, canAttachHere, focusComposer, hasStageHandler, renderComposer as mountComposer, setContext } from './composer.js';
import { renderStrand } from './stagestrand.js';
import { mountRawData } from './rawdata.js';
import { bindAsk, followRun, routeMessage, syncStrip } from './ask.js';   // questions on every stage, the thinking strip
import { groupBadge, paintRunLight, statusChip, statusKey, statusLight } from './status.js';   // the status lights
import { initAttention, observeTree } from './attention.js';   // alerts when an analysis you are not viewing needs you
import { outputListHtml } from './outputs.js';                 // an analysis's files in four groups
import { bindTreeFolders, folderAddButton, groupInner, rowMenuButton } from './treefolders.js';   // folders in the sidebar tree
import { mountExperiment } from './experiment.js';   // the experiment page (header, at a glance, start, files)
import { mountEnvCard } from './envcard.js';          // the analysis environment card (experiment page, Raw data)
import { renderHome, needsCount } from './home.js';    // Home: what needs you, what runs, what finished
import { initDropzone } from './lib/dropzone.js';     // files dropped anywhere on the window
import { openOrganize } from './organize.js';           // and put where they belong, with Undo
import { mountButton, toServer } from './connections.js';   // Mount on an offline project folder (desktop: storage.rs)
import './omnibox.js';                // ⌘K: search and go anywhere (web_search.py)

// The app's name, in one place (REDESIGN.md §1): the UI shows it from here.
export const APP_NAME = 'BioAnalyst';
// In the desktop app (Tauri) the Rust shell owns the Python backend and tells us its URL and
// token, and pushes "runs-changed" events from a file watcher on the runs folder. In a browser
// (served by `benchanalyst web` at /app/) the same page talks to its own origin and polls.

const TAURI = window.__TAURI__;
const DESKTOP = !!(TAURI && TAURI.core);
const invoke = (cmd, args) => TAURI.core.invoke(cmd, args);
// the analysis server reads this computer's folders: the desktop app with the server here, not on a lab server
const LOCAL = () => DESKTOP && !(state.backend && state.backend.remote);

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
import { esc } from './lib/dom.js';
import { ask as askText } from './lib/dialog.js';
import { toast as showToast, removeLater } from './lib/toast.js';
// the shell's parts in their own modules (P2.6): they import what they share from here
import { closeRunDetails, installRunpage2, loadRun, mountFileGroups, renderRun, stageOf } from './runpage.js';
import { closeInspector, openCite, paintHomeCount, renderConflicts } from './inspector.js';
import { applyBackend, installBackend, refreshConflicts, renderBackendWait, scheduleRefresh, startPolling, takeLinks } from './backend.js';
import { installProjectpages, renderProject, renderProjects } from './projectpages.js';
import { figId, installRunhistory, renderHistoryPage, sendAnswer, tabFiles, tabFindings, tabReport } from './runhistory.js';
import { PROVIDER_ICON, effortButton, installRuncomposer, loadProviders, modelButton, renderComposer, sendTurn, webButton } from './runcomposer.js';
import { sendReview, tabMethods } from './checkpoints.js';
import { installRunstages, stepThumb } from './runstages.js';
import { installGates } from './gates.js';
import { pageHead } from './lib/toolbar.js';   // the page toolbar: title, line, actions, one primary (P2.5)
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
// one line at the bottom (lib/toast.js); opts.action adds one button, e.g. {label: 'Undo', run}
function toast(msg, bad = false, opts = {}) { return showToast(msg, { bad, ...opts }); }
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
  if (['home', 'new', 'chat', 'conflicts', 'library', 'workflows'].includes(p[0])) return { view: p[0] };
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
  if (r.view === 'home') return showHome();
  if (r.view === 'new') return renderNew();
  if (r.view === 'chat') {                  // Lab chat is the window on Home now: open Home with the window focused
    state.askLab = true; setTimeout(() => { state.askLab = false; }, 2000);
    return go('#/home');
  }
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
  // default: Home (what needs the scientist), as BioManager opens on its Home
  return showHome();
}
function showHome() {
  return renderHome({ state, main, api, analysisHref, statusLight: (a) => stateMark(a), relTime,
    assayIcon: (k) => ASSAY_ICON[k] || 'flask-conical', appName: APP_NAME, desktop: DESKTOP,
    // the page scrolls under the floating window, which asks across the lab (ask.js: the lab knowledge base)
    afterRender: () => {
      const wrap = $('#composer-wrap');
      if (wrap) mountComposer(wrap, { stage: 'lab', stageName: 'The lab', run: null, scope: { lab: true }, mode: 'turn',
        placeholder: 'Ask across the lab’s analyses', tools: '',
        model: modelButton() + effortButton() + webButton() });
      if (state.askLab) focusComposer();   // Home redraws as the lab loads: each draw takes the focus back
    } });
}
function markNav() {
  const r = state.route;
  $('#nav-new').classList.toggle('on', r.view === 'new');
  $('#nav-home')?.classList.toggle('on', r.view === 'home' || r.view === '');
  for (const v of ['conflicts', 'settings']) $(`#nav-${v}`)?.classList.toggle('on', r.view === v);
  $('#nav-library').classList.toggle('on', ['library', 'exp', 'projects', 'project'].includes(r.view));
  $('#nav-workflows').classList.toggle('on', r.view === 'workflows' || r.view === 'workflow' || r.view === 'import');
  $('#nav-public')?.classList.toggle('on', r.view === 'public' || r.view === 'reproduce');
  $('#nav-biomanager')?.classList.toggle('on', r.view === 'biomanager');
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
    paintHomeCount();
    if (['home', ''].includes(state.route.view) && !document.querySelector('.home dialog[open]')) showHome();   // Home follows the tree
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

installRunstages();
installRunpage2();
installRuncomposer();
installRunhistory();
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
  const dr = state.draft || (state.draft = { title: '', sheet: '' });
  main().innerHTML = `<div class="page">${pageHead({ title: 'New analysis',
      sub: `Choose the files or the folder, or drop them anywhere in the window: ${esc(APP_NAME)} recognises the assay and asks only what the files leave out.
      The model that runs it is chosen in <a href="#/settings/model">Settings › Model</a>.` })}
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
      <div class="row"><button class="btn primary" id="start-btn">Start analysis</button><span class="hint" id="new-msg"></span></div>
    </form></div>`;
  drawPicked();
  bindStartSheet(startCtx());
  // files dropped on the window (lib/dropzone.js) go straight to the start sheet
  if (state.dropFiles) {
    const inp = $('#new-form input[type=file][name=files]'), dt = new DataTransfer();
    state.dropFiles.forEach((f) => dt.items.add(f));
    state.dropFiles = null;
    if (inp) { inp.files = dt.files; startAnalysis($('#new-form')); }
  } else if (state.autoStart) { state.autoStart = false; startAnalysis($('#new-form')); }
}
// the start sheet (start.js, redesign 4A): what was detected, a question or a saved workflow, then the run
const startCtx = () => ({ api, esc, toast, go, loadRuns, desktop: DESKTOP, picked: () => state.picked, serverPaths: toServer,
  done: () => { state.picked = []; state.draft = null; } });
function drawPicked() {
  const ul = $('#picked');
  if (!ul) return;
  ul.innerHTML = state.picked.map((p, i) => `<li><span class="kind">${p.dir ? 'folder' : 'file'}</span><span title="${esc(p.path)}">${esc(p.path)}</span>
    <button type="button" class="icon-btn" data-unpick="${i}" aria-label="Remove ${esc(p.path)}">&times;</button></li>`).join('');
}
function saveDraft() {
  const f = $('#new-form');
  if (f) { const v = (n) => f.elements.namedItem(n).value; state.draft = { title: v('title'), sheet: v('sheet') }; }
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
// The Settings page is settings.js (grouped lists, like BioManager's); this only applies the theme it saves.
function applyTheme() { document.documentElement.dataset.theme = prefs.get('theme', 'system'); }
function renderSettings() { return window.BASettings.render(); }
document.addEventListener('click', (e) => {
  const b = e.target.closest('[data-pref]');
  if (!b) return;
  prefs.set(b.dataset.pref, b.dataset.val);
  if (b.dataset.pref === 'theme') applyTheme();
  b.parentElement.querySelectorAll('button').forEach((x) => x.classList.toggle('on', x === b));
});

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
  main().innerHTML = `<div class="page">${pageHead({ title: 'Data library', actions: [{ label: 'Scan again', icon: 'refresh-cw', act: 'scan-all' }],
      sub: 'Experiments where your lab already keeps them: folders on this computer, a mounted server or NAS share, or a Dropbox, OneDrive, Google Drive or Box folder. Nothing is copied or moved; each experiment’s analyses, log and methods are saved in a <code>BioAnalyst</code> folder next to its data.' })}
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
    <td class="row">${r.online ? '' : mountButton(r.path)}<button class="btn" data-scan="${esc(r.id)}" ${r.online ? '' : 'disabled'}>Scan</button><button class="btn" data-unroot="${esc(r.id)}">Remove</button></td></tr>`).join('');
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
    if (t.dataset.unroot) {       // at once, with Undo; sent when the toast leaves (lib/toast.js)
      const tr = t.closest('tr');
      const name = tr?.querySelector('td b')?.textContent.trim() || 'The folder';
      removeLater(`${name} removed from the library. Nothing on disk was touched.`, {
        hide: () => { if (tr) tr.hidden = true; },
        show: () => { if (tr) tr.hidden = false; },
        send: async () => { await api(`/api/library/roots/${encodeURIComponent(t.dataset.unroot)}`, { method: 'DELETE' }); if ($('#lib-body')) renderLibrary(); loadRuns(); },
      });
      return;
    }
    if (t.dataset.addroot) { await api('/api/library/roots', { method: 'POST', json: { path: t.dataset.addroot } }); toast('Added and scanned.'); return renderLibrary(); }
    const act = t.dataset.act;
    if (act === 'save-workflow') return showSaveWorkflow();            // workflows.js
    if (act === 'copy-methods') { await navigator.clipboard.writeText(state.methods || ''); return toast('Methods copied as Markdown.'); }
    if (act === 'refresh-methods') return tabMethods(($('#methods-root') || {}).parentElement || $('#run-body'), state.run, true);
    if (act === 'scan-all') { await api('/api/library/scan', { method: 'POST', json: {} }); toast('Scanned.'); return renderLibrary(); }
    if (act === 'pick-root') { const p = await serverFolder(await invoke('pick_folder')); if (p) $('#root-form').path.value = p; return; }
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
installGates();
installProjectpages();
installBackend();
// ------------------------------------------------------------------ events
document.addEventListener('click', async (e) => {
  const t = e.target.closest('[data-act],[data-cite],[data-fig],[data-answer],[data-unpick],[data-open-file],.steps .res');
  if (!t) return;
  if (t.matches('.steps .res')) { t.classList.toggle('open'); return; }
  if (t.dataset.cite) { e.preventDefault(); openCite(t, state.route.view === 'run' ? state.route.id : null); return; }
  if (t.dataset.fig) { const img = $('#lightbox-img'); img.src = fileUrl(state.run.id, t.dataset.fig); $('#lightbox-cap').textContent = figId(t.dataset.fig); $('#lightbox').showModal(); return; }
  if (t.dataset.answer !== undefined) { sendAnswer(t.dataset.answer); return; }
  if (t.dataset.unpick !== undefined) { state.picked.splice(+t.dataset.unpick, 1); drawPicked(); return; }
  if (t.dataset.openFile) {
    e.preventDefault();
    try {
      if (LOCAL()) await invoke('open_run_path', { id: state.run.id, rel: t.dataset.openFile });
      else { const p = await invoke('save_run_file', { id: state.run.id, rel: t.dataset.openFile }); if (p) toast(`Saved to ${p}`); }
    } catch (err) { toast(String(err), true); }
    return;
  }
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
    else if (act === 'check-settings') { const f = $('#endpoint-form'); await checkEndpoint(f.base_url.value.trim(), f.model.value.trim(), $('#settings-endpoint')); }
    else if (act === 'restart') { await invoke('restart_backend'); toast('Restarting the analysis backend…'); }
    else if (act === 'open-log') await invoke('open_backend_log');
  } catch (err) { toast(String(err.message || err), true); }
});

document.addEventListener('submit', async (e) => {
  const f = e.target;
  e.preventDefault();
  if (f.id === 'answer-form') sendAnswer(f.answer.value);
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
// ------------------------------------------------------------------ files dropped on the window (lib/dropzone.js)
// What dropping files where the pointer is will do: attach them to the message, put them into a project or an
// experiment (organize.js shows where first), or start an analysis with them.
function dropTarget(el) {
  const box = el.closest('#composer-wrap .composer-box');
  if (box) return canAttachHere() ? { kind: 'attach', label: 'Attach to the message', element: box } : { kind: 'none', label: 'Open an analysis to attach files to a message', element: box };
  if (!DESKTOP) return null;          // a browser has the files' contents only: they start an analysis
  const projOf = (id) => ((state.tree && state.tree.projects) || []).find((p) => p.id === id);
  const row = el.closest('.tree-proj[data-drop], .hm-proj[href^="#/project/"]');
  if (row) {
    const id = row.dataset.drop || decodeURIComponent(row.getAttribute('href').split('/').pop());
    const p = projOf(id);
    if (p && p.root_id) return { kind: 'project', label: `Add to “${p.name}”`, detail: 'Put into its folder: you see where first', element: row, project: p.root_id };
    return null;
  }
  const inMain = el.closest('#main');
  if (inMain && state.route.view === 'exp') return { kind: 'experiment', label: 'Add to this experiment', detail: 'Put into its folder: you see where first', element: inMain, experiment: state.route.id };
  if (inMain && state.route.view === 'project') {
    const p = projOf(state.route.id);
    if (p && p.root_id) return { kind: 'project', label: `Add to “${p.name}”`, detail: 'Put into its folder: you see where first', element: inMain, project: p.root_id };
  }
  return null;
}
// A project folder the analysis server reads where it is: on a lab server, only one on a share both computers mount
async function serverFolder(p) {
  if (!p || LOCAL()) return p;
  const [m] = await invoke('server_paths', { paths: [p] });
  if (!m) toast(`${p} is not on a folder ${state.backend.remote} can read. Add the share both computers mount in Settings › Storage and servers (Set up…), or type the folder's path on the server.`, true);
  return m;
}
async function onFilesDropped({ target, paths, files }) {
  if (paths) paths = await toServer(paths);        // on a lab server: its paths, or the files sent there first
  if (target.kind === 'attach') { if (paths) addPaths(paths); return; }
  if (!paths) { state.dropFiles = files; state.draft = null; go('#/new'); return; }   // go() redraws #/new when it is open
  const roots = ((state.tree && state.tree.projects) || []).filter((p) => p.root_id);
  const project = target.project || (roots.length === 1 ? roots[0].root_id : null);
  const r = (target.kind === 'new' && !project) ? { done: 'as-is' }
    : await openOrganize({ api, toast, reload: () => { loadRuns(); route(); } }, { paths, project, experiment: target.experiment || null });
  if (!r) return;
  if (r.done === 'in-place') return go(`#/exp/${encodeURIComponent(r.experiment)}`);
  if (r.done === 'organized') { await loadRuns(); return go(r.experiments.length === 1 ? `#/exp/${encodeURIComponent(r.experiments[0])}` : '#/home'); }
  // analysed where they are: the start sheet with the dropped paths
  state.picked = paths.map((path) => ({ path, dir: !/\.[A-Za-z0-9]{1,6}$/.test(path) }));
  state.autoStart = true; state.draft = null;
  go('#/new');
}
initDropzone({ desktop: DESKTOP, listen: DESKTOP && TAURI.event ? (ev, cb) => TAURI.event.listen(ev, cb) : null,
  resolve: dropTarget, onDrop: (d) => onFilesDropped(d).catch((e) => toast(e.message, true)) });

window.BA = { state, api, esc, icon, main, fileUrl, toast, prefs, go, openCite, tabReport, tabFindings, tabMethods, stepThumb,
  applyTheme, applyRail, loadProviders, statusMark, invoke, DESKTOP, assayIcon: (a) => ASSAY_ICON[a] || 'flask-conical', APP_NAME, PROVIDER_ICON, sendTurn, loadRuns, tabFiles,
  reload: () => { if (state.route.view === 'run' && state.run) loadRun(state.run.id, true); },
  refreshRun: () => { if (state.route.view === 'run' && state.run) renderRun(true); },
  refreshLibrary: async () => { await loadRuns(); route(); } };     // a share was mounted (connections.js)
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

// what the shell's parts (the modules above) share from here
export { $, $h, ASSAY_ICON, DESKTOP, KIND, LOCAL, api, drawComposite, duration, fileUrl, fmtValue, fullWhen, go, invoke, loadRuns, main, prefs, renderSettings, route, serverFolder, showHome, state, statusMark, statusOf, tabFinal, toast, when };
