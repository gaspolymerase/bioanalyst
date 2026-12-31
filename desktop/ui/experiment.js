// The experiment page (approved canvas "Main"): a header with the assay's icon, the title from the sheet, the assay
// chip that opens the assay picker (assaypicker.js) and the detection confidence with its reasons on hover; then at a
// glance (the assay's key facts and, for plate assays, the plate map by role), the question from the sheet, the sheet
// rendered for reading (Edit sheet switches to the raw editor), and beside them: Start an analysis (Auto / With the
// AI / By hand), the files by role with previews, the analysis environment (envcard.js) and the analyses.
// Everything shown is read by the server (web_experiment.py, exp_overview.py); nothing here guesses.
//
//   mountExperiment(main, id, tab, deps)   tab: overview | runs | log | settings. deps (from app.js): { state, api,
//                                          esc, toast, go, loadRuns, DESKTOP, invoke, statusMark, statusOf, fullWhen,
//                                          expLog, settingsForm, withEnvConfirm, approveCustomCode, isApprovalError,
//                                          customWorkflowHint }
import { icon } from './icons.js';
import { assayMeta, closeAssayPicker, openAssayPicker } from './assaypicker.js';
import { mountEnvCard } from './envcard.js';
import { mountButton } from './connections.js';

const TABS = [['overview', 'Overview'], ['runs', 'Analyses'], ['log', 'Log'], ['settings', 'Settings']];
const MODES = {
  auto: { label: 'Auto', icon: 'zap', line: 'The AI decides every step from your sheet without stopping, then explores the data further. You review the finished analysis.' },
  assisted: { label: 'With the AI', icon: 'list-checks', line: 'The AI plans the steps from your sheet and stops for you at each decision, and whenever the sheet leaves something out.' },
  manual: { label: 'By hand', icon: 'hand', line: 'You choose each step in the bench and see its result right away. The AI suggests a step only when you ask.' },
};
const CONF = { high: 'high confidence', medium: 'medium confidence', low: 'low confidence' };
const X = { id: null, x: null, ov: null, deps: null, editing: false, draft: null, mode: null, wf: null, busy: false };

const pref = {
  get(k, d) { try { const v = localStorage.getItem(`ba.xp.${k}`); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem(`ba.xp.${k}`, JSON.stringify(v)); } catch { /* private mode */ } },
};
const fmtSize = (n) => {
  if (n == null) return '';
  if (n < 1024) return `${n} B`;
  const u = ['KB', 'MB', 'GB', 'TB'];
  let i = -1;
  do { n /= 1024; i++; } while (n >= 1024 && i < u.length - 1);
  return `${n.toFixed(n < 10 ? 1 : 0)} ${u[i]}`;
};
const day = (ts) => (ts ? new Date(ts * 1000).toLocaleDateString([], { month: 'short', day: 'numeric' }) : '');

// ------------------------------------------------------------------ loading and the frame
export async function mountExperiment(main, id, tab, deps) {
  X.deps = deps;
  const { api, esc, state } = deps;
  tab = TABS.some(([k]) => k === tab) ? tab : 'overview';
  if (X.id !== id) { X.editing = false; X.draft = null; X.wf = null; }
  if (!document.getElementById('exp-root') || state.expId !== id) {
    main.innerHTML = '<div class="page xp" id="exp-root"><p class="empty">Loading…</p></div>';
  }
  let x, ov = null, ovErr = null;
  try {
    const [a, b] = await Promise.all([
      api(`/api/library/experiments/${encodeURIComponent(id)}`),
      api(`/api/library/experiments/${encodeURIComponent(id)}/overview`).catch((e) => { ovErr = e; return null; }),
      state.workflows ? null : api('/api/workflows').then((w) => { state.workflows = w.workflows; }).catch(() => { state.workflows = []; }),
    ]);
    x = a; ov = b;
  } catch (e) {
    main.innerHTML = `<div class="page"><div class="error-box">${esc(e.message)}</div></div>`;
    return;
  }
  if (state.route.view !== 'exp' || state.route.id !== id) return;
  state.exp = x; state.expId = id;
  X.id = id; X.x = x; X.ov = ov;
  if (!X.mode) X.mode = pref.get('mode', 'assisted');
  if (!MODES[X.mode]) X.mode = 'assisted';
  closeAssayPicker();
  main.innerHTML = `<div class="xpage" id="exp-shell"><div class="xscroll"><div class="page xp" id="exp-root">${headHtml(x, ov)}${tabsHtml(x, tab)}<div id="exp-body">${bodyHtml(x, ov, ovErr, tab)}</div></div></div><div class="composer-wrap" id="composer-wrap"></div></div>`;
  if (tab === 'overview' && x.online && ov) {
    document.querySelectorAll('#exp-root .xp-pgrid[data-cols]').forEach((g) => g.style.setProperty('--cols', g.dataset.cols));
    mountEnvCard(document.getElementById('xp-env'), { api, esc, assay: ov.assay });
    linkFileChips();
    if (X.wf) drawWorkflow();
    if (window.BAResults) window.BAResults.experimentHeadline(x);          // the latest analysis's headline first
  }
  if (X.deps.afterRender) X.deps.afterRender(tab);     // app.js mounts the floating composer here
}
const rerender = (tab) => mountExperiment(document.getElementById('main') || X.deps.main(), X.id, tab || currentTab(), X.deps);
const currentTab = () => (X.deps.state.route.tab || 'overview');

function headHtml(x, ov) {
  const { esc } = X.deps;
  const e = x.experiment;
  const a = assayMeta(ov ? ov.assay : (e.assay_override || (e.detected || {}).assay));
  const title = ov ? ov.title : e.name;
  const proj = (X.deps.state.tree && (X.deps.state.tree.projects || []).find((p) => p.id === e.root)) || null;
  const crumbs = `<nav class="crumbs xp-crumbs" aria-label="Breadcrumb"><a href="#/project/${encodeURIComponent(e.root)}">${esc(proj ? proj.name : 'Project')}</a><span aria-hidden="true">/</span><span>${esc(e.relpath)}</span></nav>`;
  let conf = '';
  if (ov) {
    if (ov.override) {
      const det = ov.detected ? assayMeta(ov.detected).name : null;
      conf = confChip('chosen', 'user-check', 'Chosen by you', `You chose ${a.name}.${det ? ` BioAnalyst detected ${det}. ${ov.why}` : ''}`);
    } else if (ov.assay) {
      conf = confChip(ov.confidence || 'low', ov.confidence === 'low' ? 'circle-alert' : 'check', `Detected, ${CONF[ov.confidence] || 'low confidence'}`, ov.why);
    } else {
      conf = confChip('none', 'circle-alert', 'Not identified', ov.why);
    }
  }
  const meta = [ov && ov.date ? `<span>${esc(ov.date)}</span>` : '', `<span class="mono xp-folder">${esc(ov ? ov.folder : e.name)}</span>`].filter(Boolean)
    .map((s) => `<span class="xp-sep" aria-hidden="true">·</span>${s}`).join('');
  return `${crumbs}<header class="xp-head">
      <div class="xp-tile" aria-hidden="true">${icon(a.icon, 30)}</div>
      <div class="xp-headtext"><h1>${esc(title)}</h1>
        <div class="xp-meta"><span class="xp-assay-wrap"><button type="button" class="xp-assay" id="xp-assay" aria-haspopup="dialog" aria-expanded="false"
            aria-label="Assay: ${esc(a.name)}. Change the assay" ${ov ? '' : 'disabled'}>${icon(a.icon, 16)}<span>${esc(a.name)}</span>${icon('chevron-down', 14, 'xp-chev')}</button></span>
          ${conf}${meta}</div></div></header>`;
}
function confChip(kind, ic, text, why) {
  const { esc } = X.deps;
  return `<span class="xp-conf conf-${esc(kind)}" tabindex="0" aria-describedby="xp-why">${icon(ic, 14)}<span>${esc(text)}</span>
    <span class="xp-tip" role="tooltip" id="xp-why">${esc(why || '')}</span></span>`;
}
function tabsHtml(x, tab) {
  const { esc } = X.deps;
  const n = { runs: x.runs.length, log: x.log.length };
  return `<nav class="xp-tabs" aria-label="Experiment">${TABS.map(([k, l]) => `<a href="#/exp/${encodeURIComponent(X.id)}/${k}" class="${k === tab ? 'on' : ''}" ${k === tab ? 'aria-current="page"' : ''}>${l}${k in n ? `<span class="n">${n[k]}</span>` : ''}</a>`).join('')}</nav>`;
}
function bodyHtml(x, ov, ovErr, tab) {
  const { esc, statusMark, statusOf, fullWhen, expLog, settingsForm } = X.deps;
  if (!x.online) return `<div class="error-box">The experiment folder is not reachable: <span class="mono">${esc(x.experiment.path)}</span>. Mount the share or connect the disk, then open it again. ${mountButton(x.experiment.path)}</div>`;
  if (tab === 'runs') {
    return x.runs.length ? `<table class="files xp-runs"><thead><tr><th>Analysis</th><th>Status</th><th>Model</th><th>Started</th></tr></thead><tbody>
      ${x.runs.map((r) => `<tr><td><a href="#/run/${encodeURIComponent(r.id)}">${esc(r.title)}</a></td><td>${statusMark(statusOf(r))}</td><td>${esc(r.model || (r.status === 'open' ? 'by hand' : ''))}</td><td>${esc(fullWhen(r.started))}</td></tr>`).join('')}</tbody></table>`
      : emptyRuns();
  }
  if (tab === 'log') return expLog(x);
  if (tab === 'settings') return `<p class="hint">Settings for this experiment only; they override the lab's defaults (Settings). Each analysis records the values it used.</p>${settingsForm(x.settings, 'exp-settings-form')}`;
  if (!ov) return `<div class="error-box">Could not read the experiment folder: ${esc(ovErr ? ovErr.message : 'unknown error')}</div>`;
  return `<div class="xp-cols">
    <div class="xp-main">${glanceHtml(ov)}${ov.question ? `<section class="xp-question" aria-labelledby="xp-q-h"><h2 id="xp-q-h" class="xp-eyebrow">The question, from your sheet</h2><p>${esc(ov.question)}</p></section>` : ''}${sheetHtml(x, ov)}</div>
    <aside class="xp-side" aria-label="Start and files">${startHtml(x, ov)}${filesHtml(ov)}<section class="xp-card xp-env" id="xp-env" aria-label="Analysis environment"></section>${runsCard(x)}</aside></div>`;
}
function emptyRuns() {
  return `<section class="xp-norun" aria-labelledby="xp-norun-h"><h2 id="xp-norun-h">No analysis yet</h2><p>Each analysis is kept as a version you can open, compare and redo.</p></section>`;
}
function runsCard(x) {
  const { esc, statusMark, statusOf } = X.deps;
  if (!x.runs.length) return emptyRuns();
  const shown = x.runs.slice(0, 5);
  return `<section class="xp-card xp-runlist" aria-labelledby="xp-runs-h"><div class="xp-card-head"><h2 id="xp-runs-h">Analyses</h2>
      ${x.runs.length > shown.length ? `<a href="#/exp/${encodeURIComponent(X.id)}/runs">All ${x.runs.length}</a>` : ''}</div>
    <ul>${shown.map((r) => `<li><a href="#/run/${encodeURIComponent(r.id)}">${esc(r.title)}</a><span class="xp-runmeta">${statusMark(statusOf(r))}<span class="hint">${esc(day(r.started))}</span></span></li>`).join('')}</ul></section>`;
}

// ------------------------------------------------------------------ at a glance
function glanceHtml(ov) {
  const { esc } = X.deps;
  const facts = ov.facts || [];
  const pl = ov.plate;
  return `<section class="xp-card xp-glance" aria-labelledby="xp-glance-h">
    <div class="xp-glance-facts"><h2 id="xp-glance-h" class="xp-eyebrow">At a glance</h2>
      <dl class="xp-facts">${facts.map((f) => `<div class="xp-fact ${f.missing ? 'missing' : ''}"><dt>${esc(f.label)}</dt>
        <dd class="xp-v">${esc(f.value)}</dd>${f.detail ? `<dd class="xp-d">${esc(f.detail)}</dd>` : ''}</div>`).join('')}</dl></div>
    ${pl ? plateHtml(pl) : ''}</section>`;
}
// a standard's level as one of eight shades, darkest for the highest concentration (classes: the app's CSP allows no
// inline styles)
const shadeClass = (w) => (w.role === 'standard' ? ` sh-${Math.round((w.shade == null ? 0 : w.shade) * 7)}` : '');
function plateHtml(pl) {
  const { esc } = X.deps;
  const cell = pl.cols.length > 24 ? 'xl' : pl.cols.length > 12 ? 'l' : 'm';
  const words = { standard: 'standard', sample: 'sample', control: 'control', blank: 'blank' };
  const summary = pl.legend.map((l) => `${l.label.toLowerCase()} in ${l.wells} well${l.wells === 1 ? '' : 's'}`).join(', ');
  let g = cell === 'xl' ? '' : `<span></span>${pl.cols.map((c) => `<span class="xp-pc">${c}</span>`).join('')}`;
  for (const r of pl.rows) {
    if (cell !== 'xl') g += `<span class="xp-pr">${esc(r)}</span>`;
    for (const c of pl.cols) {
      const w = pl.wells[`${r}${c}`];
      g += w ? `<span class="xp-w r-${esc(w.role)}${shadeClass(w)}" title="${esc(`${r}${c}: ${words[w.role] || w.role} ${w.name}`)}"></span>`
        : `<span class="xp-w r-empty" title="${esc(`${r}${c}: empty`)}"></span>`;
    }
  }
  return `<figure class="xp-plate" aria-label="${esc(`Plate map, ${pl.size} wells: ${summary}`)}">
    <figcaption>Plate map${pl.n_plates > 1 ? `, plate 1 of ${pl.n_plates}` : ''}</figcaption>
    <div class="xp-pgrid c-${cell}" data-cols="${pl.cols.length}" aria-hidden="true">${g}</div>
    <ul class="xp-legend">${pl.legend.map((l) => `<li><span class="xp-w r-${esc(l.role)}"></span>${esc(l.label)}</li>`).join('')}</ul></figure>`;
}

// ------------------------------------------------------------------ the sheet
function sheetHtml(x, ov) {
  const { esc } = X.deps;
  const name = ov.sheet || 'experiment.md';
  const saved = ov.sheet_modified ? `${esc(name)}, saved ${esc(day(ov.sheet_modified))}` : 'not written yet';
  if (X.editing) {
    const text = X.draft != null ? X.draft : (x.sheet || '');
    return `<section class="xp-card xp-sheet" aria-labelledby="xp-sheet-h"><div class="xp-card-head"><h2 id="xp-sheet-h">Experiment sheet</h2><span class="hint">${saved}</span></div>
      <form id="xp-sheet-form"><textarea name="text" class="sheet xp-sheet-text" aria-label="Experiment sheet, in Markdown" spellcheck="true"
        placeholder="What was done, the samples and what they are, the conditions, the panel or plate map, and what to report (file and column names).">${esc(text)}</textarea>
      <div class="row"><button class="btn primary" type="submit">Save</button><button class="btn" type="button" data-xp="cancel-sheet">Cancel</button>
        <span class="hint">Saved as ${esc(name)} in the experiment folder. The title is the first heading; a line starting “Question:” is the question.</span></div></form></section>`;
  }
  const body = ov.sheet_html ? `<div class="xp-prose">${ov.sheet_html}</div>`
    : `<div class="xp-nosheet"><p>No sheet yet. A sheet says what was done, the samples and what to report; the AI plans from it, and By hand works without one.</p>
       <div class="row">${ov.draft_sheet ? '<button type="button" class="btn primary" data-xp="use-draft">Start from the draft</button>' : ''}<button type="button" class="btn" data-xp="edit-sheet">Write the sheet</button></div></div>`;
  return `<section class="xp-card xp-sheet" aria-labelledby="xp-sheet-h"><div class="xp-card-head"><h2 id="xp-sheet-h">Experiment sheet</h2><span class="hint">${saved}</span>
      ${ov.sheet ? `<button type="button" class="btn" data-xp="edit-sheet">${icon('pencil', 14)}Edit sheet</button>` : ''}</div>${body}</section>`;
}
function linkFileChips() {
  const names = new Set(((X.ov || {}).files || []).flatMap((g) => g.files.filter((f) => !f.dir).map((f) => f.name)));
  document.querySelectorAll('#exp-root .xp-prose code').forEach((c) => {
    const n = c.textContent.trim();
    if (!names.has(n)) return;
    c.classList.add('xp-file');
    c.setAttribute('role', 'button'); c.tabIndex = 0;
    c.dataset.xpPreview = n;
    c.title = `Preview ${n}`;
  });
}

// ------------------------------------------------------------------ start an analysis
function startHtml(x, ov) {
  const { esc, state } = X.deps;
  const m = MODES[X.mode];
  const wfs = (state.workflows || []).map((w) => `<option value="${esc(w.slug)}" ${X.wf === w.slug ? 'selected' : ''}>${esc(w.name)}${(w.assays || []).length ? ` (${esc(w.assays.join(', '))})` : ''}</option>`).join('');
  // the AI plans from the sheet; By hand, a workflow replay and a workflow with a sheet template need none
  const needSheet = X.mode !== 'manual' && !ov.sheet && !X.wf;
  const inside = ov.results_inside;
  return `<section class="xp-card xp-start" aria-labelledby="xp-start-h"><h2 id="xp-start-h">Start an analysis</h2>
    <form id="xp-start-form">
      <div class="xp-seg" role="radiogroup" aria-label="Who runs the analysis">${Object.entries(MODES).map(([k, v]) => `<button type="button" role="radio" data-xp-mode="${k}"
        aria-checked="${k === X.mode}" tabindex="${k === X.mode ? 0 : -1}">${icon(v.icon, 15)}<span>${v.label}</span></button>`).join('')}</div>
      <p class="xp-mode-line" id="xp-mode-line">${esc(m.line)}</p>
      <button type="submit" class="btn primary xp-go" ${needSheet ? 'disabled' : ''} aria-describedby="xp-need">Start analysis</button>
      <p class="xp-need" id="xp-need" ${needSheet ? '' : 'hidden'}>The AI plans from the experiment sheet: write it first, or choose By hand.</p>
      <details class="xp-more" ${X.wf ? 'open' : ''}><summary>More options: name, saved workflow</summary>
        <div class="xp-more-body"><label>Name<input type="text" name="title" value="${esc(ov.title)}"></label>
          <label>Workflow<select name="workflow" id="xp-wf" ${X.mode === 'manual' ? 'disabled' : ''}><option value="">None: plan from the sheet</option>${wfs}</select></label>
          ${X.mode === 'manual' ? '<p class="hint">By hand starts with no steps; a workflow runs with the AI.</p>' : ''}
          <div id="xp-wf-params"></div></div></details>
      <p class="xp-results" title="${esc(ov.results_dir)}">${icon('folder', 14)}<span>${inside ? 'Results are saved in <code>BenchAnalyst/</code> inside this folder.'
        : 'This folder is read-only, so results are saved in BioAnalyst’s own data folder.'}</span></p>
    </form></section>`;
}
async function drawWorkflow() {
  const { api, esc, customWorkflowHint } = X.deps;
  const host = document.getElementById('xp-wf-params');
  if (!host) return;
  const slug = X.wf;
  if (!slug) { host.innerHTML = ''; return; }
  try {
    const w = await api(`/api/workflows/${encodeURIComponent(slug)}`);
    if (X.wf !== slug || !document.getElementById('xp-wf-params')) return;
    host.innerHTML = (w.question ? `<p class="hint">The analysis answers the workflow's question first: “${esc(w.question)}”.</p>` : '')
      + (w.replay ? '<label class="xp-check"><input type="checkbox" name="replay"> Replay its steps on these files without the model</label>' : '')
      + (w.steps_pending ? '<p class="hint">This workflow has no steps yet: the AI plans from the sheet, and you can keep its steps afterwards.</p>' : '')
      + (w.parameters.length ? `<div class="xp-params">${w.parameters.map((p) => `<label>${esc(p.label)}<input type="text" data-param="${esc(p.key)}" data-orig="${esc(p.value)}" value="${esc(p.value)}"></label>`).join('')}</div>` : '')
      + (w.figure_page ? `<p class="hint">Figures start from the workflow's figure page: ${esc(w.figure_page.summary || '')}.</p>` : '')
      + customWorkflowHint(w);
  } catch (e) { host.innerHTML = `<div class="error-box">${esc(e.message)}</div>`; }
}
async function start(form) {
  const { api, toast, go, loadRuns, withEnvConfirm, approveCustomCode, isApprovalError } = X.deps;
  if (X.busy) return;
  const btn = form.querySelector('.xp-go');
  const overrides = {};
  form.querySelectorAll('[data-param]').forEach((i) => { if (i.value !== i.dataset.orig) overrides[i.dataset.param] = i.value; });
  const replay = !!(form.replay && form.replay.checked);
  const workflow = X.mode === 'manual' ? null : (form.workflow.value || null);
  const body = { title: form.title.value.trim(), workflow, mode: replay && workflow ? 'replay' : X.mode, overrides,
    checkpoints: X.mode === 'assisted' };
  X.busy = true; btn.disabled = true; btn.textContent = 'Starting…';
  const url = `/api/library/experiments/${encodeURIComponent(X.id)}/runs`;
  try {
    const run = () => withEnvConfirm((allow) => api(url, { method: 'POST', json: { ...body, allow_env_change: allow } }));
    if (body.mode === 'replay' && !(await approveCustomCode(workflow, X.id))) return;
    let d;
    try { d = await run(); } catch (err) {
      if (!isApprovalError(err) || !(await approveCustomCode(workflow, X.id))) throw err;
      d = await run();
    }
    if (!d) return;
    await loadRuns();
    go(`#/run/${encodeURIComponent(d.id)}/${d.manual ? 'analysis' : 'steps'}`);
  } catch (err) { toast(String(err.message || err), true); } finally {
    X.busy = false;
    if (btn.isConnected) { btn.disabled = false; btn.textContent = 'Start analysis'; }
  }
}
function setMode(k, focus) {
  if (!MODES[k]) return;
  X.mode = k; pref.set('mode', k);
  const form = document.getElementById('xp-start-form');
  if (!form) return;
  const keep = { title: form.title.value, open: form.querySelector('.xp-more').open };
  const sec = form.closest('.xp-start');
  const tmp = document.createElement('div');
  tmp.innerHTML = startHtml(X.x, X.ov);
  sec.replaceWith(tmp.firstElementChild);
  const f2 = document.getElementById('xp-start-form');
  f2.title.value = keep.title;
  f2.querySelector('.xp-more').open = keep.open;
  if (X.wf && k !== 'manual') drawWorkflow();
  if (focus) f2.querySelector(`[data-xp-mode="${k}"]`).focus();
}

// ------------------------------------------------------------------ files
function filesHtml(ov) {
  const { esc, DESKTOP } = X.deps;
  const row = (f, withRole) => `<li class="xp-frow">${withRole ? `<span class="xp-ftile">${icon(f.icon, 17)}</span>` : ''}
      <span class="xp-fname">${withRole ? `<b>${esc(f.role)}</b>` : ''}<span class="mono" title="${esc(f.name)}">${esc(f.name)}</span></span>
      <span class="xp-fsize tnum">${esc(fmtSize(f.bytes))}</span>
      ${f.dir || f.preview === 'none' ? '<span class="xp-fpv"></span>' : `<button type="button" class="icon-btn xp-fpv" data-xp-preview="${esc(f.name)}" aria-label="Preview ${esc(f.name)}" title="Preview">${icon('eye', 16)}</button>`}</li>`;
  const groups = (ov.files || []).map((g) => {
    if (g.files.length === 1) return row(g.files[0], true);
    const kinds = [...new Set(g.files.map((f) => f.role))];
    const many = (w) => { const p = w === 'Plate reads' ? 'plate files' : /x$/.test(w) ? w.replace(/x$/, 'ces') : `${w}s`; return /^[A-Z][a-z]/.test(p) ? p[0].toLowerCase() + p.slice(1) : p; };
    const total = g.files.reduce((s, f) => s + (f.bytes || 0), 0);
    return `<li class="xp-fgroup"><div class="xp-frow xp-fhead"><span class="xp-ftile">${icon(g.files[0].icon, 17)}</span>
        <span class="xp-fname"><b>${esc(g.label)}</b><span class="hint">${g.files.length} ${esc(kinds.length === 1 ? many(kinds[0]) : 'files')}</span></span>
        <span class="xp-fsize tnum">${esc(fmtSize(total))}</span><span class="xp-fpv"></span></div>
      <ul>${g.files.map((f) => row(f, false)).join('')}</ul></li>`;
  }).join('');
  const where = DESKTOP ? '<button type="button" class="xp-link" data-xp="finder">Show in Finder</button>'
    : `<span class="mono xp-path" title="${esc(ov.path)}">…/${esc(ov.path.split('/').filter(Boolean).slice(-2).join('/'))}</span>`;
  return `<section class="xp-card xp-files" aria-labelledby="xp-files-h"><div class="xp-card-head"><h2 id="xp-files-h">Files</h2>${where}</div>
    <ul class="xp-flist">${groups || '<li class="hint">The folder is empty.</li>'}</ul></section>`;
}
async function preview(name) {
  const { api, esc, state } = X.deps;
  const f = (X.ov.files || []).flatMap((g) => g.files).find((x) => x.name === name) || { name, role: 'File', preview: 'none' };
  document.getElementById('xp-pv')?.remove();
  const dlg = document.createElement('dialog');
  dlg.className = 'xp-pv'; dlg.id = 'xp-pv';
  dlg.setAttribute('aria-labelledby', 'xp-pv-h');
  dlg.innerHTML = `<div class="xp-pv-head"><div><h2 id="xp-pv-h" class="mono">${esc(name)}</h2><p class="hint">${esc(f.role)}${f.bytes != null ? `, ${esc(fmtSize(f.bytes))}` : ''}</p></div>
    <button type="button" class="icon-btn" data-xp-pv-close aria-label="Close the preview">${icon('x', 18)}</button></div><div class="xp-pv-body"><p class="empty">Reading the file…</p></div>`;
  document.body.appendChild(dlg);
  dlg.addEventListener('close', () => dlg.remove());
  dlg.addEventListener('click', (e) => { if (e.target === dlg || e.target.closest('[data-xp-pv-close]')) dlg.close(); });
  dlg.showModal();
  const base = `/api/library/experiments/${encodeURIComponent(X.id)}/preview`;
  const img = (q = {}) => `${state.api}${base}/image?${new URLSearchParams({ path: name, size: 'large', ...q })}`;
  let info;
  try { info = await api(`${base}/info?path=${encodeURIComponent(name)}`); } catch (e) { info = { type: 'none', error: e.message }; }
  const body = dlg.querySelector('.xp-pv-body');
  if (!body) return;
  if (info.error) { body.innerHTML = `<p class="hint">${esc(info.error)}</p>`; return; }
  if (info.type === 'text') body.innerHTML = info.html ? `<div class="xp-prose small">${info.html}</div>` : `<pre class="xp-pv-text">${esc(info.text || '')}</pre>`;
  else if (info.type === 'table' && info.plate && info.plate.rows) {
    const pl = info.plate, cells = pl.values || pl.labels || [];
    body.innerHTML = `<p class="hint">${pl.rows.length * pl.cols.length}-well plate${pl.values ? `, values ${esc(pl.min)} to ${esc(pl.max)}` : ''}</p>
      <div class="xp-pv-scroll"><table class="xp-pv-plate"><tr><th></th>${pl.cols.map((c) => `<th>${esc(c)}</th>`).join('')}</tr>
      ${pl.rows.map((r, i) => `<tr><th>${esc(r)}</th>${pl.cols.map((c, j) => { const v = (cells[i] || [])[j]; return v == null || v === '' ? '<td class="empty">·</td>' : `<td>${esc(v)}</td>`; }).join('')}</tr>`).join('')}</table></div>`;
  } else if (info.type === 'table') {
    const rows = [info.header, ...(info.rows || [])].filter(Boolean);
    body.innerHTML = `<p class="hint">${info.n_rows != null ? `${Number(info.n_rows).toLocaleString()} rows, ${info.n_cols} columns; the first ${Math.max(0, rows.length - 1)} shown` : ''}</p>
      <div class="xp-pv-scroll"><table class="files">${rows.map((r, i) => `<tr>${(r || []).map((c) => `<${i ? 'td' : 'th'}>${esc(c)}</${i ? 'td' : 'th'}>`).join('')}</tr>`).join('')}</table></div>`;
  } else if (info.type === 'fcs') {
    body.innerHTML = `<img class="xp-pv-img" src="${esc(img())}" alt="Density plot of the first two stained channels">
      <p class="hint">${Number(info.events || 0).toLocaleString()} events; channels ${esc((info.channels || []).map((c) => (c.stain ? `${c.name} (${c.stain})` : c.name || c)).join(', '))}</p>`;
  } else if (info.type === 'image') {
    body.innerHTML = `<img class="xp-pv-img" src="${esc(img())}" alt="${esc(name)}"><p class="hint">${esc(`${info.width} × ${info.height} px`)}${info.planes > 1 ? `, ${Number(info.planes).toLocaleString()} ${esc((info.plane_word || 'plane').toLowerCase())}s (the mean shown)` : ''}</p>`;
  } else if (info.type === 'cells') {
    body.innerHTML = `<dl class="xp-facts small">${[['Cells', info.cells], ['Genes', info.genes], ['Sample column', info.sample_key]].filter(([, v]) => v != null)
      .map(([k, v]) => `<div class="xp-fact"><dt>${k}</dt><dd class="xp-v">${esc(typeof v === 'number' ? v.toLocaleString() : v)}</dd></div>`).join('')}</dl>
      ${(info.obs || []).length ? `<p class="hint">Cell columns: ${esc(info.obs.join(', '))}</p>` : ''}`;
  } else body.innerHTML = `<p class="hint">${esc(info.why || 'No preview for this kind of file.')}</p>`;
}

// ------------------------------------------------------------------ events
async function act(t) {
  const { api, toast, invoke } = X.deps;
  const a = t.dataset.xp;
  if (a === 'edit-sheet') { X.editing = true; X.draft = null; return redrawSheet(true); }
  if (a === 'cancel-sheet') { X.editing = false; X.draft = null; return redrawSheet(false); }
  if (a === 'use-draft') {
    await api(`/api/library/experiments/${encodeURIComponent(X.id)}/draft-sheet`, { method: 'POST' });
    toast('Draft sheet written to the experiment folder; fill in the TODOs.');
    X.editing = true;
    return rerender('overview');
  }
  if (a === 'finder') { await invoke('open_path', { path: X.ov.path }); }
}
function redrawSheet(focus) {
  const sec = document.querySelector('#exp-root .xp-sheet');
  if (!sec) return;
  const tmp = document.createElement('div');
  tmp.innerHTML = sheetHtml(X.x, X.ov);
  sec.replaceWith(tmp.firstElementChild);
  if (focus) document.querySelector('#xp-sheet-form textarea')?.focus();
  else { document.querySelector('#exp-root .xp-sheet [data-xp="edit-sheet"]')?.focus(); linkFileChips(); }
}

document.addEventListener('click', async (e) => {
  if (!e.target.closest || !e.target.closest('#exp-root')) return;
  const { api, esc, toast } = X.deps;
  try {
    const chip = e.target.closest('#xp-assay');
    if (chip) {
      const ov = X.ov;
      openAssayPicker(chip, { esc, current: ov.assay, detected: ov.detected, why: ov.why, supported: ov.supported,
        onUse: async (id) => {
          try {
            await api(`/api/library/experiments/${encodeURIComponent(X.id)}/assay`, { method: 'PUT', json: { assay: id === ov.detected ? null : id } });
          } catch (err) { toast(String(err.message || err), true); throw err; }
          toast(id === ov.detected ? `Back to the detected assay: ${assayMeta(id).name}.` : `Saved: analyses of this experiment read the files as ${assayMeta(id).name}.`);
          await rerender('overview');
          document.getElementById('xp-assay')?.focus();
        } });
      return;
    }
    const m = e.target.closest('[data-xp-mode]');
    if (m) { setMode(m.dataset.xpMode); return; }
    const pv = e.target.closest('[data-xp-preview]');
    if (pv) { preview(pv.dataset.xpPreview); return; }
    const t = e.target.closest('[data-xp]');
    if (t) { e.preventDefault(); await act(t); }
  } catch (err) { toast(String(err.message || err), true); }
});
document.addEventListener('keydown', (e) => {
  if (!e.target.closest) return;
  const m = e.target.closest('#exp-root [data-xp-mode]');
  if (m && ['ArrowRight', 'ArrowLeft', 'ArrowDown', 'ArrowUp'].includes(e.key)) {
    e.preventDefault();
    const keys = Object.keys(MODES), i = keys.indexOf(m.dataset.xpMode);
    setMode(keys[(i + (e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : keys.length - 1)) % keys.length], true);
    return;
  }
  const pv = e.target.closest('#exp-root code[data-xp-preview]');
  if (pv && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); preview(pv.dataset.xpPreview); }
});
document.addEventListener('submit', async (e) => {
  const f = e.target;
  if (f.id !== 'xp-start-form' && f.id !== 'xp-sheet-form') return;
  e.preventDefault(); e.stopPropagation();
  const { api, toast } = X.deps;
  if (f.id === 'xp-start-form') return start(f);
  const btn = f.querySelector('button[type=submit]');
  btn.disabled = true; btn.textContent = 'Saving…';
  try {
    await api(`/api/library/experiments/${encodeURIComponent(X.id)}/sheet`, { method: 'PUT', json: { text: f.text.value } });
    toast('Sheet saved in the experiment folder.');
    X.editing = false; X.draft = null;
    await rerender('overview');
    document.querySelector('#exp-root .xp-sheet [data-xp="edit-sheet"]')?.focus();
  } catch (err) { toast(String(err.message || err), true); btn.disabled = false; btn.textContent = 'Save'; }
}, true);
document.addEventListener('input', (e) => { if (e.target.closest && e.target.closest('#xp-sheet-form')) X.draft = e.target.value; });
document.addEventListener('change', (e) => {
  if (e.target.id !== 'xp-wf') return;
  X.wf = e.target.value || null;
  drawWorkflow();
  const go = document.querySelector('#xp-start-form .xp-go'), need = document.getElementById('xp-need');
  const block = X.mode !== 'manual' && !(X.ov || {}).sheet && !X.wf;
  if (go) go.disabled = block;
  if (need) need.hidden = !block;
});
