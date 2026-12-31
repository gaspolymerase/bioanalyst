// Labels (stage 2), design system 2 (docs/redesign/DESIGN-SYSTEM-2.md, "Labels"): the analysis's samples by their
// condition fields, shown three ways that all edit the same sheet.
//
//   Board (default, labelboard.js)   one column per group of the compared field, plus "Not assigned"; sample chips are
//                                    dragged (or moved with the keyboard) between columns; "Then by" adds swimlanes
//   Table                            the sheet itself, edited cell by cell or in bulk
//   Plate map (platemap.js)          plate assays only: pick a group, drag across wells to paint it
//
// The server owns every rule (web_setup.py, labeling.py): each edit, whichever view it comes from, is an op sent to
// /sheet/preview, which returns the sheet after all the pending ops and the exact cell changes, so the views always
// agree. Apply sends them to /sheet/apply, which saves a new version of the analysis (later stages then need a re-run)
// and logs who, when and how. During the Labeling checkpoint the edits stay local and Confirm sends them.
//
// Corrections in words go through the docked composer (composer.js, the "labeling" stage handler): /sheet/propose
// turns them into cell changes, previewed on the board (chips highlighted, ghosts in their target columns) and in the
// table (cells highlighted), with Accept and Discard in the board's header; nothing changes until accepted. Cells the
// model wrote are "suggestions" (dashed) until the scientist accepts or edits them.
import { ask as askText } from './lib/dialog.js';   // the app's own dialog, never the browser's prompt()
import { icon } from './icons.js';
import { registerStageHandler, setContext } from './composer.js';
import { renderBoard, bindBoard } from './labelboard.js';
import { renderPlate, bindPlate } from './platemap.js';

// data colours for the groups (Okabe-Ito, the same order as the figures; black left out, it disappears in dark mode)
const PALETTE = ['#0072B2', '#E69F00', '#009E73', '#CC79A7', '#56B4E9', '#D55E00', '#F0E442'];
let L = null;        // the mounted stage: {run, rid, data, pending, preview, view, sel, proposal, ...}
let C = null;        // helpers from app.js: api, esc, toast, prefs, aurl, akey, loadVersions, renderRun, ...

const $ = (s, el = document) => el.querySelector(s);

// ------------------------------------------------------------------ the composer: corrections in words
const WORDS = {
  placeholder: 'Ask about the samples, or correct them',
  contextLabel: (ctx) => {
    const s = (ctx && ctx.selection) || [];
    if (!s.length) return 'Labels';          // the chip adds "On: "
    return `Labels, ${s.length <= 3 ? s.join(', ') : `${s.length} samples`}`;
  },
  // a change in words (the composer routes questions to the model first, ask.js); routed, a correction it cannot read
  // is handed back as {refused} so the composer answers it as a question instead of saying "Not changed"
  onSubmit: async (text, atts, ctx) => {
    const routed = !!(ctx && ctx.routed);
    if (!L || !L.data) { if (routed) return { refused: true, message: 'the labels are not open' }; C && C.toast('Open the Labels stage of an analysis first.', true); return; }
    if (!editable()) {
      const why = L.data.mode === 'live' ? 'the agent is working: the labels can be changed when it finishes' : 'these labels cannot be changed here';
      if (routed) return { refused: true, message: why };
      C.toast(`${why[0].toUpperCase()}${why.slice(1)}.`, true); return;
    }
    return ask(text, { quiet: routed });
  },
};
// the stage is "labeling" in the composer's contract and "label" in the route; both are registered so either lookup
// finds it
registerStageHandler('labeling', WORDS);
registerStageHandler('label', WORDS);

// ------------------------------------------------------------------ mounting
export function mountLabeling(body, d, ctx) {
  C = ctx;
  const rid = String((d.review || {}).id || '');
  const live = d.status === 'running' || d.status === 'queued';
  if (L && L.run === d.id && L.rid === rid && L.live === live && $('#label-root.lb', body)) { draw(); return; }
  L = { run: d.id, rid, live, d, data: null, pending: [], hist: [], preview: null, optimistic: null,
    view: 'board', thenBy: null, details: false, sel: new Set(), anchor: null, focus: null, order: [],
    proposal: null, notice: null, asking: false, review: false, editing: null, busy: false,
    bulkField: null, bulkValue: '', paintField: null, paintValue: null, inputs: null };
  body.dataset.run = d.id; body.dataset.rid = rid;
  body.innerHTML = '<section id="label-root" class="lb" aria-label="Labels"><p class="lb-loading">Reading the labels…</p></section>';
  const root = $('#label-root', body);
  bind(root); bindBoard(root, API); bindPlate(root, API);
  setContext({ selection: [] });
  return load();
}

async function load() {
  const run = L.run;
  let got;
  try { got = await C.api(`/api/runs/${encodeURIComponent(run)}/sheet`); } catch (e) {
    const el = $('#label-root'); if (el && L.run === run) el.innerHTML = `<div class="lb-error">${C.esc(e.message)}</div>`;
    return;
  }
  if (!L || L.run !== run || !$('#label-root')) return;          // the scientist moved on while it loaded
  L.data = got;
  const k = got.key || run;
  L.view = C.prefs.get(`lb.view.${k}`, 'board');
  if (L.view === 'plate' && !got.plate) L.view = 'board';
  L.thenBy = C.prefs.get(`lb.thenBy.${k}`, null);
  L.details = C.prefs.get('lb.details', false) || hasDetails(got.sheet);
  L.bulkField = got.sheet.group_field || got.sheet.fields[0] || 'control';
  skeleton();
  draw();
  loadInputs(run);
}

// the files of the analysis, for the chips' previews (a file-kind icon and one line: events, channels)
async function loadInputs(run) {
  try {
    const inp = await C.api(`/api/runs/${encodeURIComponent(run)}/inputs`);
    if (!L || L.run !== run) return;
    L.inputs = inp.files || [];
    if (L.view === 'board') drawView();
  } catch { /* the chips keep their generic icon */ }
}

// ------------------------------------------------------------------ the sheet now (saved, previewed, optimistic)
const dataNow = () => L.preview || L.data;
function sheetNow() {
  const sh = dataNow().sheet;
  if (!L.optimistic) return sh;
  const out = { ...sh, rows: Object.fromEntries(Object.entries(sh.rows).map(([s, r]) => [s, { ...r }])) };
  for (const op of L.optimistic) {
    if (op.op === 'set' || op.op === 'clear') for (const s of op.samples) if (out.rows[s]) out.rows[s][op.field] = op.op === 'set' ? op.value : (op.field === 'control' ? 'none' : '');
  }
  return out;
}
const editable = () => !!(L && L.data && ['edit', 'checkpoint'].includes(L.data.mode));
function hasDetails(sh) {
  // a pair that is only the sample's own name (each mouse its own subject) pairs nothing
  return sh.samples.some((s) => { const r = sh.rows[s]; return (r.control && r.control !== 'none') || r.replicate === 'technical' || (r.pair && r.pair !== s); });
}
const compareField = () => sheetNow().group_field || null;
function boardOrder(field) {
  if (!field) return [];
  const D = dataNow(), sh = sheetNow();
  const base = ((D.board || {})[field] || []).slice();
  for (const s of sh.samples) { const v = sh.rows[s][field]; if (v && !base.includes(v)) base.push(v); }
  return base;
}
function colorOf(value, field = compareField()) {
  const i = boardOrder(field).indexOf(value);
  return i < 0 || !value ? '' : PALETTE[i % PALETTE.length];
}
const roleLabel = (f) => (L.data.role_labels || {})[f] || f;
function pendingCount() {
  if (!L.preview) return 0;
  return L.preview.changes.length + L.preview.field_ops.filter((x) => x.op !== 'accept').length;
}
const savedRow = (s) => (L.data.sheet.rows[s] || {});
const proposalFor = (s, f) => L.proposal && L.proposal.changes.find((x) => x.sample === s && x.field === f);

// the board and plate modules see the stage through this
const API = {
  get L() { return L; }, get C() { return C; },
  sheetNow, dataNow, editable, compareField, boardOrder, colorOf, roleLabel, savedRow, proposalFor,
  stage, select, setFocus, refreshSel, draw, drawView, openPop, closePop, acceptSamples,
  esc: (s) => C.esc(s), icon,
  popClick: [], popSubmit: [],          // the board's and the plate's handlers for their popovers
};

// ------------------------------------------------------------------ drawing
function skeleton() {
  const el = $('#label-root');
  el.innerHTML = `<div id="lb-head"></div>
    <header class="lb-top"><h2 class="lb-title" id="lb-title"></h2><div class="lb-views" id="lb-views" role="tablist" aria-label="Show the labels as"></div></header>
    <div class="lb-toolbar" id="lb-toolbar" role="toolbar" aria-label="Fields"></div>
    <div id="lb-banner" aria-live="polite"></div>
    <div class="lb-view" id="lb-view"></div>
    <div class="lb-dock" id="lb-dock">
      <div id="lb-selslot"></div>
      <div class="lb-bulk" id="lb-bulk" role="toolbar" aria-label="Edit the selected samples" hidden></div>
      <div class="lb-foot" id="lb-foot" hidden></div>
    </div>
    <section class="lb-stats" id="lb-stats" aria-label="Statistics"></section>
    <div id="lb-log"></div>
    ${L.d.sheet ? `<details class="lb-details"><summary>${icon('chevron-right', 15)}Experiment sheet as read</summary><div class="lb-sheettext">${C.esc(L.d.sheet)}</div></details>` : ''}`;
}

function draw() {
  if (!L || !L.data || !$('#lb-view')) return;
  drawHead(); drawTop(); drawToolbar(); drawBanner(); drawView(); drawBulk(); drawFoot(); drawStats(); drawLog();
}

function drawHead() {
  const D = L.data, esc = C.esc, el = $('#lb-head');
  let h = '';
  if (D.mode === 'checkpoint') {
    h = `<div class="lb-callout active" role="status"><div><b>Checkpoint: confirm the sample labels</b>
      <p>The agent filled them in from the sheet${D.note ? `: “${esc(D.note)}”` : ''}. Nothing is computed until you confirm.</p></div></div>`;
  } else if (D.mode === 'live') {
    h = '<div class="lb-callout"><p>The agent is working; the labels can be changed when it finishes.</p></div>';
  } else if (D.mode === 'old') {
    h = `<div class="lb-callout"><p>This is not the current version, so its labels are read-only.</p><a class="lb-btn" href="#/run/${encodeURIComponent(D.current_run)}/label">Open version ${D.version}</a></div>`;
  } else if ((D.stale || []).length) {
    h = '<div class="lb-callout warn"><p>The labels changed, so Analysis, Results and Figures need a re-run.</p><button type="button" class="lb-btn" data-lb="rerun">Re-run now</button></div>';
  }
  el.innerHTML = h;
}

function drawTop() {
  const sh = sheetNow(), n = sh.samples.length;
  $('#lb-title').textContent = n ? `${n} sample${n === 1 ? '' : 's'}` : 'No samples yet';
  const views = [['board', 'Board', 'layout-grid'], ['table', 'Table', 'table'], ...(L.data.plate ? [['plate', 'Plate map', 'grid-3x3']] : [])];
  $('#lb-views').innerHTML = views.map(([k, label, ic]) => `<button type="button" role="tab" class="lb-seg ${L.view === k ? 'on' : ''}" aria-selected="${L.view === k}" data-lb-view="${k}">${icon(ic, 15)}${label}</button>`).join('');
}

function drawToolbar() {
  const sh = sheetNow(), esc = C.esc, ed = editable(), gf = sh.group_field || '';
  if (L.thenBy && (!sh.fields.includes(L.thenBy) || L.thenBy === gf)) L.thenBy = null;
  const nSug = Object.values(sh.suggested || {}).reduce((a, x) => a + x.length, 0);
  const opt = (v, cur, label) => `<option value="${esc(v)}" ${v === cur ? 'selected' : ''}>${esc(label ?? v)}</option>`;
  const others = sh.fields.filter((f) => f !== gf);
  $('#lb-toolbar').innerHTML = `<label class="lb-field">Compare <select class="lb-select" id="lb-gf" ${ed && sh.fields.length ? '' : 'disabled'} aria-label="Compare the groups of">${gf ? '' : opt('', '', sh.fields.length ? 'Choose a field' : 'No fields yet')}${sh.fields.map((f) => opt(f, gf)).join('')}</select></label>
    <label class="lb-field">Then by <select class="lb-select" id="lb-thenby" ${others.length ? '' : 'disabled'} aria-label="Then by a second field">${opt('', L.thenBy || '', 'None')}${others.map((f) => opt(f, L.thenBy || '')).join('')}</select></label>
    ${ed ? `<button type="button" class="lb-btn quiet" data-lb="add-field" aria-haspopup="dialog">${icon('plus', 15)}Add field</button>` : ''}
    <button type="button" class="lb-switch" role="switch" aria-checked="${L.details}" data-lb="details"><span class="lb-track" aria-hidden="true"><span class="lb-knob"></span></span>Roles and pairs</button>
    ${nSug ? `<span class="lb-right"><span class="lb-sugg"><span class="lb-sugg-key" aria-hidden="true"></span>${nSug} suggestion${nSug === 1 ? '' : 's'} from the model</span>
      ${L.data.mode === 'edit' ? `<button type="button" class="lb-btn" data-lb="accept-all">Accept all</button>` : ''}
      <button type="button" class="lb-btn quiet ${L.review ? 'on' : ''}" data-lb="review" aria-pressed="${L.review}">Review</button></span>` : ''}`;
}

function changeWords(changes) {
  const by = new Map();
  for (const c of changes) { const k = `${c.field}\u0000${c.new}`; if (!by.has(k)) by.set(k, []); by.get(k).push(c.sample); }
  return [...by.entries()].map(([k, ss]) => { const [f, v] = k.split('\u0000'); return `${ss.join(', ')} to ${v || 'not assigned'} (${roleLabel(f)})`; }).join('; ');
}

function drawBanner() {
  const el = $('#lb-banner'), esc = C.esc;
  const P = L.proposal, N = L.notice;
  if (L.asking) { el.innerHTML = `<div class="lb-banner"><span class="lb-spin" aria-hidden="true"></span><p>Reading “${esc(L.asking)}”…</p></div>`; return; }
  if (P) {
    const via = P.via === 'model' ? `Proposed by the model (${esc(L.data.assistant.model)}).` : 'Read with simple rules, no model.';
    el.innerHTML = `<div class="lb-banner active" role="region" aria-label="Proposed change"><div class="lb-banner-text">
        <b>From your words, “${esc(P.text)}”</b>
        <p>Move ${esc(changeWords(P.changes))}.${groupsAfter(P.changes)} <span class="lb-muted">${P.note ? esc(P.note) : via}</span></p></div>
      <div class="lb-banner-acts"><button type="button" class="lb-btn" data-lb="discard-proposal">Discard</button><button type="button" class="lb-btn primary" data-lb="accept-proposal">Accept</button></div></div>`;
    return;
  }
  if (N) {
    el.innerHTML = `<div class="lb-banner ${N.refused ? 'refused' : ''}" role="status"><div class="lb-banner-text"><b>${N.refused ? 'Not changed' : 'Done'}</b><p>${esc(N.message)}${N.note ? ` <span class="lb-muted">${esc(N.note)}</span>` : ''}</p></div>
      <div class="lb-banner-acts"><button type="button" class="lb-icon" data-lb="dismiss" aria-label="Dismiss">${icon('x', 15)}</button></div></div>`;
    return;
  }
  if (L.review) {
    el.innerHTML = `<div class="lb-banner active" role="region" aria-label="Reviewing the model's suggestions"><div class="lb-banner-text"><b>Reviewing the model’s suggestions</b>
      <p>Accept a sample’s labels with its check mark, or move the sample to change them. The dashed samples are still suggestions.</p></div>
      <div class="lb-banner-acts"><button type="button" class="lb-btn" data-lb="review">Done</button></div></div>`;
    return;
  }
  el.innerHTML = '';
}

// "The groups become KO 2, WT 6." for a proposal that changes the compared field or the roles
function groupsAfter(changes) {
  const sh = sheetNow(), gf = sh.group_field;
  if (!gf || !changes.some((c) => [gf, 'control', 'replicate'].includes(c.field))) return '';
  const rows = Object.fromEntries(sh.samples.map((s) => [s, { ...sh.rows[s] }]));
  for (const c of changes) rows[c.sample][c.field] = c.new;
  const n = {};
  for (const s of sh.samples) { const r = rows[s]; if ((r.control || 'none') !== 'none' || r.replicate === 'technical' || !r[gf]) continue; n[r[gf]] = (n[r[gf]] || 0) + 1; }
  const parts = Object.keys(n).sort().map((k) => `${k} ${n[k]}`);
  return parts.length ? ` The groups become ${C.esc(parts.join(', '))}.` : '';
}

function drawView() {
  const el = $('#lb-view');
  if (!el) return;
  const had = el.contains(document.activeElement) && document.activeElement.matches('.lbb-chip,.lbp-well');   // keep the keyboard's place
  const sx = (el.querySelector('.lbb-scroll') || {}).scrollLeft || 0;
  el.dataset.view = L.view;
  if (L.view === 'board') { el.innerHTML = renderBoard(API); }
  else if (L.view === 'plate') { el.innerHTML = renderPlate(API); }
  else { el.innerHTML = '<div class="lb-sheet-wrap" id="lb-wrap"><table class="lb-table" id="lb-table" aria-label="Samples and their labels"></table></div>'; drawTable(); }
  const bx = el.querySelector('.lbb-scroll'); if (bx) bx.scrollLeft = sx;
  drawSel();
  if (L.view === 'board' && L.focus && (had || L.refocus)) el.querySelector(`.lbb-chip[data-s="${CSS.escape(L.focus)}"]`)?.focus({ preventScroll: true });
  if (L.view === 'plate' && L.wellFocus && (had || L.refocusWell)) el.querySelector(`.lbp-well[data-w="${L.wellFocus}"]`)?.focus({ preventScroll: true });
  if (!had || L.optimistic === null) { L.refocus = false; L.refocusWell = false; }
}

// ------------------------------------------------------------------ table
function columns(sh) {
  return [...sh.fields.map((f) => ({ f, label: f, role: false })),
    ...(L.details ? L.data.role_fields.map((f) => ({ f, label: L.data.role_labels[f], role: true })) : [])];
}

function cellHtml(sh, s, c) {
  const esc = C.esc, v = sh.rows[s][c.f] ?? '';
  const base = savedRow(s)[c.f] ?? '';
  const pend = L.preview && L.preview.changes.find((x) => x.sample === s && x.field === c.f);
  const prop = proposalFor(s, c.f);
  const sugg = (sh.suggested[s] || []).includes(c.f);
  const shown = (x) => x === '' ? '<span class="lb-empty">Not set</span>' : esc(x);
  const was = (x) => x === '' ? 'not set' : esc(x);
  let inner, cls = '';
  if (L.editing && L.editing.s === s && L.editing.f === c.f) {
    const vals = dataNow().values[c.f] || [];
    inner = c.f === 'control' || c.f === 'replicate'
      ? `<select class="lb-input" data-lb-edit aria-label="${esc(c.label)} of ${esc(s)}">${vals.map((x) => `<option ${x === v ? 'selected' : ''}>${esc(x)}</option>`).join('')}</select>`
      : `<input class="lb-input" data-lb-edit type="text" value="${esc(v)}" list="lb-dl-${esc(c.f)}" aria-label="${esc(c.label)} of ${esc(s)}">`;
    cls = 'editing';
  } else if (prop) {
    inner = `<s class="lb-old">${was(prop.old)}</s> <span class="lb-new">${shown(prop.new)}</span>`; cls = 'proposed';
  } else if (pend) {
    inner = `<s class="lb-old">${was(base)}</s> <span class="lb-new">${shown(v)}</span>`; cls = 'pending';
  } else {
    const dot = c.f === sh.group_field && v ? `<span class="lb-dot" data-bg="${colorOf(v)}" aria-hidden="true"></span>` : '';
    inner = `${dot}<span class="lb-val">${shown(v)}</span>`;
    if (sugg && v !== '') cls = 'sugg';
  }
  const label = `${c.label} of ${s}: ${v || 'not set'}${sugg ? ' (suggested by the model)' : ''}${pend ? ' (not applied yet)' : ''}${prop ? ` (your words would change it to ${prop.new || 'not set'})` : ''}`;
  return `<td class="lb-cell ${cls}" data-s="${esc(s)}" data-f="${esc(c.f)}" tabindex="-1" title="${esc(label)}" aria-label="${esc(label)}">${inner}</td>`;
}

function drawTable() {
  const sh = sheetNow(), esc = C.esc, cols = columns(sh), ed = editable(), gf = sh.group_field;
  // rows in the board's order: grouped by the compared field (then by the second field), not assigned last
  const groups = [];
  if (gf) {
    const vals = [...boardOrder(gf), ''];
    const tb = L.thenBy;
    const rank = (s) => (tb ? [...boardOrder(tb), ''].indexOf(sh.rows[s][tb] || '') : 0);
    for (const v of vals) {
      const ss = sh.samples.filter((s) => (sh.rows[s][gf] || '') === v).sort((a, b) => rank(a) - rank(b));
      if (ss.length) groups.push([v, ss]);
    }
  } else groups.push([null, [...sh.samples]]);
  L.order = groups.flatMap(([, ss]) => ss);
  const all = sh.samples.length && sh.samples.every((s) => L.sel.has(s));
  const head = `<thead><tr><th class="lb-ck"><input type="checkbox" data-lb="sel-all" ${all ? 'checked' : ''} aria-label="Select all samples"></th><th class="lb-sh">Sample</th>
    ${cols.map((c) => `<th><button type="button" class="lb-hbtn" data-lb-head="${esc(c.f)}" aria-haspopup="menu" aria-label="${esc(c.label)}: column menu">${esc(c.label)}${c.f === gf ? '<span class="lb-cmp" title="The groups are compared by this field">compared</span>' : ''}${icon('chevron-down', 13)}</button></th>`).join('')}
    ${!cols.length ? `<th class="lb-nocols">${ed ? 'No fields yet: add one for each condition (genotype, treatment…) with Add field' : 'No fields'}</th>` : ''}
    <th class="lb-add"></th></tr></thead>`;
  const span = cols.length + 3 + (cols.length ? 0 : 1);
  const rows = groups.map(([g, ss]) => `${g !== null ? `<tr class="lb-grp"><th colspan="${span}"><button type="button" class="lb-grp-btn" data-lb-selgroup="${esc(g)}" title="Select the samples of this group">${g ? `<span class="lb-dot" data-bg="${colorOf(g)}" aria-hidden="true"></span>${esc(g)}` : 'Not assigned'}<span class="lb-n">${ss.length}</span></button></th></tr>` : ''}
    ${ss.map((s) => { const on = L.sel.has(s);
      return `<tr class="lb-row ${on ? 'on' : ''}" data-s="${esc(s)}" aria-selected="${on}"><td class="lb-ck"><input type="checkbox" data-lb-sel="${esc(s)}" ${on ? 'checked' : ''} aria-label="Select ${esc(s)}"></td>
        <td class="lb-sname">${esc(s)}</td>
        ${cols.map((c) => cellHtml(sh, s, c)).join('')}${cols.length ? '' : '<td></td>'}<td></td></tr>`; }).join('')}`).join('');
  const lists = cols.filter((c) => !['control', 'replicate'].includes(c.f)).map((c) => `<datalist id="lb-dl-${esc(c.f)}">${(dataNow().values[c.f] || []).map((v) => `<option value="${esc(v)}">`).join('')}</datalist>`).join('');
  $('#lb-table').innerHTML = head + `<tbody>${rows || `<tr><td colspan="${span}" class="lb-none">No samples yet: they appear when the files are loaded.</td></tr>`}</tbody>`;
  $('#lb-wrap').querySelectorAll('datalist').forEach((x) => x.remove());
  $('#lb-wrap').insertAdjacentHTML('beforeend', lists);
  const inp = $('[data-lb-edit]');
  if (inp) { inp.focus(); if (inp.select) inp.select(); }
}

function drawBulk() {
  const el = $('#lb-bulk'), sh = sheetNow(), esc = C.esc, n = L.sel.size;
  if (!editable() || L.view !== 'table' || !n) { el.hidden = true; el.innerHTML = ''; return; }
  el.hidden = false;
  const cols = [...sh.fields, ...L.data.role_fields];
  if (!cols.includes(L.bulkField)) L.bulkField = sh.group_field || sh.fields[0] || 'control';
  const f = L.bulkField, vals = dataNow().values[f] || [];
  const valueCtl = f === 'control' || f === 'replicate'
    ? `<select class="lb-select" id="lb-bv" aria-label="New value">${vals.map((v) => `<option ${v === L.bulkValue ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select>`
    : `<input class="lb-text" type="text" id="lb-bv" list="lb-bulk-dl" value="${esc(L.bulkValue)}" placeholder="Value" aria-label="New value"><datalist id="lb-bulk-dl">${vals.map((v) => `<option value="${esc(v)}">`).join('')}</datalist>`;
  el.innerHTML = `<b class="lb-nsel">${n} selected</b>
    <span class="lb-set">Set <select class="lb-select" id="lb-bf" aria-label="Field to set">${cols.map((x) => `<option value="${esc(x)}" ${x === f ? 'selected' : ''}>${esc(roleLabel(x))}</option>`).join('')}</select> to ${valueCtl}
    <button type="button" class="lb-btn" data-lb="set">Set</button></span>
    <button type="button" class="lb-btn quiet" data-lb="fill" title="Copy the first selected sample’s ${esc(roleLabel(f))} to the others">Fill down</button>
    <button type="button" class="lb-btn quiet" data-lb="clear">Clear</button>
    <span class="lb-grow"></span>
    <button type="button" class="lb-icon" data-lb="sel-none" aria-label="Clear the selection" title="Clear the selection">${icon('x', 15)}</button>`;
}

function drawFoot() {
  const el = $('#lb-foot'), D = L.data, np = pendingCount(), esc = C.esc;
  if (D.mode === 'checkpoint') {
    el.hidden = false;
    el.innerHTML = `<p>${np ? `${np} change${np === 1 ? '' : 's'} to the agent’s labels. Confirm sends them.` : 'Check the groups, then confirm. The agent plans the analysis next.'}</p>
      <span class="lb-grow"></span>${np ? `<button type="button" class="lb-btn quiet" data-lb="undo" title="Undo the last change (${navigator.platform.includes('Mac') ? '⌘' : 'Ctrl+'}Z)">${icon('undo-2', 15)}Undo</button>` : ''}
      <button type="button" class="lb-btn" data-lb="reject">Send back…</button><button type="button" class="lb-btn primary" data-lb="confirm">Confirm labels</button>`;
    return;
  }
  if (D.mode !== 'edit' || !np) { el.hidden = true; el.innerHTML = ''; return; }
  el.hidden = false;
  const ch = L.preview.changes;
  const fw = (L.preview.field_ops || []).map((f) => ({ add_field: `added the field ${f.field}`, rename_field: `renamed ${f.field} to ${f.to}`,
    group_field: `comparing ${f.field || 'nothing'}`, add_value: `added the group ${f.value}`, rename_value: `renamed ${f.value} to ${f.to}`,
    remove_value: `removed the group ${f.value}` })[f.op]).filter(Boolean);
  const summary = [ch.length ? changeWords(ch.slice(0, 6)) + (ch.length > 6 ? ` and ${ch.length - 6} more` : '') : '', ...fw].filter(Boolean).join('; ');
  el.innerHTML = `<p title="${esc(summary)}"><b>${np} change${np === 1 ? '' : 's'} not applied yet</b> <span class="lb-muted">${esc(summary)}</span></p>
    <span class="lb-grow"></span>
    <button type="button" class="lb-btn quiet" data-lb="undo">${icon('undo-2', 15)}Undo</button>
    <button type="button" class="lb-btn" data-lb="discard">Discard</button>
    <button type="button" class="lb-btn primary" data-lb="apply">Apply as new version</button>`;
}

function drawStats() {
  const D = dataNow(), esc = C.esc, g = D.groups || {};
  $('#lb-stats').innerHTML = `<h3>Statistics</h3><p>${esc(D.statistics.sentence)}</p>
    ${Object.keys(g).length ? `<p class="lb-muted">Samples compared: ${Object.entries(g).map(([k, v]) => `${esc(k)} ${v}`).join(', ')}. Controls and technical replicates are left out.</p>` : ''}`;
}

function drawLog() {
  const E = L.data.edits || [], esc = C.esc;
  if (!E.length) { $('#lb-log').innerHTML = ''; return; }
  const was = $('#lb-log details') && $('#lb-log details').open;
  const how = (e) => (e.via || []).includes('assistant:model') ? 'from your words, read by the model' : (e.via || []).includes('assistant:rules') ? 'from your words' : (e.via || []).includes('plate') ? 'on the plate map' : '';
  $('#lb-log').innerHTML = `<details class="lb-details" ${was ? 'open' : ''}><summary>${icon('chevron-right', 15)}Label edits (${E.length})</summary>
    <ul class="lb-log">${E.map((e) => `<li><span class="lb-log-when">${esc(new Date(e.t * 1000).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }))}, ${esc(e.who)}, version ${e.version}${how(e) ? `, ${how(e)}` : ''}</span>
      <span>${esc(e.summary)}</span>${e.words ? `<span class="lb-muted">“${esc(e.words)}”</span>` : ''}</li>`).join('')}</ul></details>`;
}

// ------------------------------------------------------------------ selection (shared by the board and the table)
function select(s, e, order = L.order) {
  if (e && e.shiftKey && L.anchor && order.includes(L.anchor)) {
    const a = order.indexOf(L.anchor), b = order.indexOf(s);
    if (!e.metaKey && !e.ctrlKey) L.sel.clear();
    order.slice(Math.min(a, b), Math.max(a, b) + 1).forEach((x) => L.sel.add(x));
  } else if (e && (e.metaKey || e.ctrlKey || e.toggle)) {
    if (L.sel.has(s)) L.sel.delete(s); else L.sel.add(s);
    L.anchor = s;
  } else {
    const only = L.sel.size === 1 && L.sel.has(s);
    L.sel.clear(); if (!only) L.sel.add(s);
    L.anchor = s;
  }
}
function setFocus(s) { L.focus = s; }
// the board's selection bar sits in the dock under the board, so showing it never moves the chips being dragged
function drawSel() { const el = $('#lb-selslot'); if (el) el.innerHTML = API.selbar ? API.selbar() : ''; }

// a selection change touches only the state of the rows and chips (a redraw between two clicks would lose a dblclick)
function refreshSel() {
  document.querySelectorAll('#lb-table tr.lb-row').forEach((tr) => {
    const on = L.sel.has(tr.dataset.s);
    tr.classList.toggle('on', on); tr.setAttribute('aria-selected', String(on));
    const cb = tr.querySelector('input[type=checkbox]'); if (cb) cb.checked = on;
  });
  const sh = sheetNow(), all = $('#lb-table [data-lb="sel-all"]');
  if (all) all.checked = !!sh.samples.length && sh.samples.every((s) => L.sel.has(s));
  document.querySelectorAll('#lb-view .lbb-chip[data-s]').forEach((c) => { const on = L.sel.has(c.dataset.s); c.classList.toggle('sel', on); c.setAttribute('aria-selected', String(on)); });
  document.querySelectorAll('#lb-view .lbp-well[data-s]').forEach((w) => w.classList.toggle('sel', L.sel.has(w.dataset.s)));
  drawSel();
  drawBulk();
  setContext({ selection: sh.samples.filter((s) => L.sel.has(s)) });
}

// ------------------------------------------------------------------ edits
async function stage(ops, optimistic = true) {
  if (!editable() || !ops.length) return;
  const next = [...L.pending, ...ops];
  if (optimistic) { L.optimistic = ops.filter((o) => o.op === 'set' || o.op === 'clear'); if (L.optimistic.length) drawView(); }
  try {
    const pv = await C.api(`/api/runs/${encodeURIComponent(L.run)}/sheet/preview`, { method: 'POST', json: { ops: next } });
    if (!L) return;
    L.hist.push(L.pending.length); L.pending = next; L.preview = pv;
  } catch (e) { C.toast(e.message, true); }
  finally { if (L) L.optimistic = null; }
  draw();
}
async function undo() {
  if (!L.hist.length) return;
  const keep = L.hist.pop();
  const ops = L.pending.slice(0, keep);
  if (!ops.length) { L.pending = []; L.preview = null; draw(); return; }
  try {
    L.preview = await C.api(`/api/runs/${encodeURIComponent(L.run)}/sheet/preview`, { method: 'POST', json: { ops } });
    L.pending = ops;
  } catch (e) { C.toast(e.message, true); }
  draw();
}
function discard() { L.pending = []; L.hist = []; L.preview = null; L.proposal = null; draw(); }
function selected() { const sh = sheetNow(); return (L.order.length ? L.order : sh.samples).filter((s) => L.sel.has(s)); }
function acceptSamples(samples) { stage([{ op: 'accept', samples }], false); }

async function apply(words = null, extra = []) {
  const ops = [...L.pending, ...extra];
  if (!ops.length) return null;
  L.busy = true;
  try {
    const r = await C.api(`/api/runs/${encodeURIComponent(L.run)}/sheet/apply`, { method: 'POST', json: { ops, words } });
    L.data = r; L.pending = []; L.hist = []; L.preview = null; L.proposal = null;
    if (r.applied) { L.sel.clear(); setContext({ selection: [] }); }
    if (r.applied) C.toast(`Saved as version ${r.applied}.${(r.stale || []).length ? ' Analysis, Results and Figures need a re-run.' : ''}`);
    if (r.applied) window.BAKeep?.offerLabeling({ run: L.run, key: r.key || L.data.key, version: r.applied, field_ops: r.field_ops });  // a column added or renamed
    await C.loadVersions(); await C.loadHistory();
    C.renderRun(false);                   // stage marks and the version chip; the stage redraws from L
    return r;
  } catch (e) { C.toast(e.message, true); return null; } finally { L.busy = false; }
}

async function ask(text, { quiet = false } = {}) {
  L.asking = text; L.notice = null; L.proposal = null;
  drawBanner();
  let p;
  try { p = await C.api(`/api/runs/${encodeURIComponent(L.run)}/sheet/propose`, { method: 'POST', json: { text, ops: L.pending } }); }
  catch (e) { p = { refused: true, message: `Could not read it: ${e.message}`, changes: [], via: 'rules' }; }
  if (!L) return;
  L.asking = false;
  if (!p.refused && p.changes.length) {
    L.proposal = { changes: p.changes, via: p.via, text, message: p.message, note: p.note };
    if (L.view === 'plate') L.view = 'board';
  } else if (quiet) {
    draw();             // the composer answers it in the thinking strip instead (ask.js)
    return { refused: true, message: p.reason || p.message || 'no change found in it' };
  } else {
    L.notice = { refused: true, message: p.refused ? (p.reason ? `${p.reason[0].toUpperCase()}${p.reason.slice(1)}.` : p.message) : p.message, note: p.note };
  }
  draw();
  const first = $('#lb-view .lbb-chip.proposed, #lb-view .lb-cell.proposed');
  if (first) first.scrollIntoView({ block: 'nearest' });
}

async function acceptProposal() {
  const P = L.proposal; if (!P) return;
  const via = `assistant:${P.via}`;
  const ops = P.changes.map((c) => ({ op: 'cell', sample: c.sample, field: c.field, value: c.new, via }));
  L.proposal = null;
  if (L.data.mode === 'checkpoint') {
    await stage(ops, false);
    L.notice = { refused: false, message: 'Added to the labels. Confirm them to send them to the agent.' }; drawBanner(); return;
  }
  const r = await apply(P.text, ops);
  if (r && r.applied) { L.notice = { refused: false, message: `Accepted and saved as version ${r.applied}.` }; draw(); }
}

// ------------------------------------------------------------------ popovers (the column menu, Add field, the chip menu)
function openPop(anchor, html, { label = '', cls = '' } = {}) {
  closePop();
  const m = document.createElement('div');
  m.className = `lb-pop ${cls}`; m.id = 'lb-pop'; m.setAttribute('role', 'dialog'); if (label) m.setAttribute('aria-label', label);
  m.innerHTML = html;
  ($('#label-root') || document.body).appendChild(m);
  const r = anchor.getBoundingClientRect();
  const left = Math.max(8, Math.min(r.left, window.innerWidth - m.offsetWidth - 8));
  const below = r.bottom + 4 + m.offsetHeight < window.innerHeight - 8;
  m.style.left = `${left}px`; m.style.top = `${below ? r.bottom + 4 : Math.max(8, r.top - m.offsetHeight - 4)}px`;
  L.popFrom = anchor;
  const first = m.querySelector('input,button:not([disabled]),select'); if (first) first.focus();
  return m;
}
function closePop(refocus = false) {
  const m = $('#lb-pop'); if (m) m.remove();
  if (refocus && L && L.popFrom && document.contains(L.popFrom)) L.popFrom.focus();
}

function openColumnMenu(btn, f) {
  const sh = sheetNow(), esc = C.esc, isRole = L.data.role_fields.includes(f), ed = editable();
  const label = roleLabel(f);
  const vals = [...new Set(sh.samples.map((s) => sh.rows[s][f]))];
  openPop(btn, `<div class="lb-pop-h">Select where ${esc(label)} is</div>
    <div class="lb-pop-vals">${vals.map((v) => `<button type="button" class="lb-pill" data-lb-selwhere="${esc(v)}" data-f="${esc(f)}">${v === '' ? 'not set' : esc(v)} <span class="lb-muted">${sh.samples.filter((s) => sh.rows[s][f] === v).length}</span></button>`).join('')}</div>
    ${!isRole && ed && sh.group_field !== f ? `<button type="button" class="lb-mi" data-lb-compare="${esc(f)}">${icon('git-compare-arrows', 15)}Compare the groups of ${esc(label)}</button>` : ''}
    ${!isRole && ed ? `<form class="lb-pop-form" data-lb-rename="${esc(f)}"><label>Rename the field<input class="lb-text" type="text" value="${esc(f)}" aria-label="New name of the field ${esc(f)}"></label><button type="submit" class="lb-btn">Rename</button></form>` : ''}`, { label: `${label}: field menu` });
}
function openAddField(btn) {
  const noCompare = !sheetNow().group_field;
  openPop(btn, `<form class="lb-pop-form" data-lb-addfield><label>New field<input class="lb-text" type="text" placeholder="e.g. treatment" aria-label="Name of the new field"></label>
    <label class="lb-check"><input type="checkbox" name="compare" ${noCompare ? 'checked' : ''}> Compare the groups of this field</label>
    <button type="submit" class="lb-btn primary">Add field</button></form>`, { label: 'Add a field' });
}

// ------------------------------------------------------------------ events
function bind(root) {
  root.addEventListener('click', onClick);
  root.addEventListener('dblclick', (e) => {
    const td = e.target.closest('.lb-cell'); if (!td || !editable()) return;
    L.editing = { s: td.dataset.s, f: td.dataset.f }; drawTable();
  });
  root.addEventListener('change', (e) => {
    const t = e.target;
    if (t.id === 'lb-thenby') { L.thenBy = t.value || null; C.prefs.set(`lb.thenBy.${L.data.key || L.run}`, L.thenBy); draw(); }
    else if (t.id === 'lb-gf') { if (t.value) stage([{ op: 'group_field', field: t.value }], false); }
    else if (t.id === 'lb-bf') { L.bulkField = t.value; L.bulkValue = ''; drawBulk(); }
    else if (t.id === 'lb-bv' && t.tagName === 'SELECT') L.bulkValue = t.value;
    else if (t.matches('select[data-lb-edit]')) commitEdit(t);
  });
  root.addEventListener('input', (e) => { if (e.target.id === 'lb-bv') L.bulkValue = e.target.value; });
  root.addEventListener('keydown', (e) => {
    const t = e.target;
    if (t.matches('[data-lb-edit]')) {
      if (e.key === 'Enter') { e.preventDefault(); commitEdit(t); } else if (e.key === 'Escape') { L.editing = null; drawTable(); }
    } else if (t.id === 'lb-bv' && e.key === 'Enter') { e.preventDefault(); bulk('set'); }
    else if (t.matches('.lb-cell') && e.key === 'Enter' && editable()) { L.editing = { s: t.dataset.s, f: t.dataset.f }; drawTable(); }
    else if (t.closest('#lb-pop') && e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closePop(true); }
  });
  root.addEventListener('focusout', (e) => { if (e.target.matches('input[data-lb-edit]')) setTimeout(() => { if (L && L.editing) commitEdit(e.target); }, 0); });
  root.addEventListener('submit', (e) => {
    const f = e.target; if (!f.closest('#lb-pop')) return;
    e.preventDefault();
    const v = (f.querySelector('input[type=text]') || {}).value?.trim();
    if (f.dataset.lbAddfield !== undefined) {
      if (!v) return;
      const cmp = f.querySelector('input[name=compare]').checked;
      closePop(); stage([{ op: 'add_field', field: v }, ...(cmp ? [{ op: 'group_field', field: v }] : [])], false);
    } else if (f.dataset.lbRename) { const old = f.dataset.lbRename; closePop(); if (v && v !== old) stage([{ op: 'rename_field', field: old, to: v }], false); }
    else API.popSubmit.some((h) => h(f, e));
  });
}
document.addEventListener('pointerdown', (e) => {
  const m = $('#lb-pop'); if (!m || m.contains(e.target)) return;
  if (L && L.popFrom && L.popFrom.contains(e.target)) return;   // its own button toggles it
  closePop();
});
document.addEventListener('keydown', (e) => {
  if (!L || !$('#label-root')) return;
  if (e.key === 'Escape' && $('#lb-pop')) { closePop(true); return; }
  // undo the last pending change (not while typing)
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'z' && !e.shiftKey && !e.target.closest('input,textarea,select,[contenteditable]') && L.hist.length) { e.preventDefault(); undo(); }
});

function commitEdit(inp) {
  const E = L.editing; if (!E) return;
  L.editing = null;
  const cur = sheetNow().rows[E.s][E.f] ?? '';
  if (inp.value.trim() === cur) { drawTable(); return; }
  stage([{ op: 'cell', sample: E.s, field: E.f, value: inp.value }], false);
}

function bulk(kind) {
  const ss = selected(); if (!ss.length) return;
  const f = L.bulkField;
  if (kind === 'set') stage([{ op: 'set', field: f, samples: ss, value: ($('#lb-bv') || {}).value ?? L.bulkValue }], false);
  else if (kind === 'fill') stage([{ op: 'fill_down', field: f, samples: ss }], false);
  else if (kind === 'clear') stage([{ op: 'clear', field: f, samples: ss }], false);
}

async function onClick(e) {
  const t = e.target;
  const pop = t.closest('#lb-pop');
  if (pop) {
    const b = t.closest('button'); if (!b) return;
    if (b.dataset.lbSelwhere !== undefined) {
      const f = b.dataset.f, v = b.dataset.lbSelwhere, sh = sheetNow();
      if (!e.shiftKey && !e.metaKey && !e.ctrlKey) L.sel.clear();
      sh.samples.filter((s) => (sh.rows[s][f] ?? '') === v).forEach((s) => L.sel.add(s));
      closePop(); refreshSel(); return;
    }
    if (b.dataset.lbCompare) { const f = b.dataset.lbCompare; closePop(); stage([{ op: 'group_field', field: f }], false); return; }
    API.popClick.some((h) => h(b, e));
    return;
  }
  const view = t.closest('[data-lb-view]');
  if (view) { L.view = view.dataset.lbView; C.prefs.set(`lb.view.${L.data.key || L.run}`, L.view); draw(); return; }
  const head = t.closest('[data-lb-head]');
  if (head) { if ($('#lb-pop') && L.popFrom === head) closePop(); else openColumnMenu(head, head.dataset.lbHead); return; }
  const grp = t.closest('[data-lb-selgroup]');
  if (grp) { const sh = sheetNow(), gf = sh.group_field; if (!e.shiftKey) L.sel.clear(); sh.samples.filter((s) => (sh.rows[s][gf] || '') === grp.dataset.lbSelgroup).forEach((s) => L.sel.add(s)); refreshSel(); return; }
  const act = t.closest('[data-lb]');
  if (act) {
    const a = act.dataset.lb;
    if (a === 'sel-all') { const sh = sheetNow(); if (act.checked) sh.samples.forEach((s) => L.sel.add(s)); else L.sel.clear(); refreshSel(); return; }
    if (a === 'add-field') { if ($('#lb-pop') && L.popFrom === act) closePop(); else openAddField(act); return; }
    if (a === 'details') { L.details = !L.details; C.prefs.set('lb.details', L.details); draw(); return; }
    if (a === 'set' || a === 'fill' || a === 'clear') { bulk(a); return; }
    if (a === 'sel-none') { L.sel.clear(); refreshSel(); return; }
    if (a === 'discard') { discard(); return; }
    if (a === 'undo') { undo(); return; }
    if (a === 'apply') { apply(); return; }
    if (a === 'accept-all') { apply(null, [{ op: 'accept' }]); return; }
    if (a === 'review') { L.review = !L.review; L.notice = null; draw(); return; }
    if (a === 'accept-proposal') { acceptProposal(); return; }
    if (a === 'discard-proposal') { L.proposal = null; L.notice = { refused: false, message: 'Discarded: nothing changed.' }; draw(); return; }
    if (a === 'dismiss') { L.notice = null; drawBanner(); return; }
    if (a === 'rerun') {
      try { await C.api(C.aurl(L.data.key, '/labels'), { method: 'PUT', json: { labels: L.data.labels, rerun: true } }); C.toast('Re-running with the new labels…'); C.startEditPolling(); }
      catch (err) { C.toast(err.message, true); }
      return;
    }
    if (a === 'confirm') {
      const labels = (L.preview || L.data).labels;
      try { await C.api(`/api/runs/${encodeURIComponent(L.run)}/review`, { method: 'POST', json: { decision: 'adjust', labels, comment: '' } }); }
      catch (err) { C.toast(err.message, true); return; }
      C.toast('Labels confirmed. The agent plans the analysis next.'); setTimeout(() => C.loadRun(L.run), 300); return;
    }
    if (a === 'reject') {
      const c = await askText('What is wrong with the labels? The agent reads this and proposes them again.', { okLabel: 'Send back' });
      if (!c) return;
      await C.api(`/api/runs/${encodeURIComponent(L.run)}/review`, { method: 'POST', json: { decision: 'reject', comment: c } });
      C.toast('Sent back to the agent.'); setTimeout(() => C.loadRun(L.run), 300); return;
    }
    return;
  }
  if (L.view !== 'table') return;
  const row = t.closest('tr.lb-row');
  if (row && !t.closest('[data-lb-edit]') && !t.closest('.lb-cell.editing')) {
    select(row.dataset.s, t.matches('input[type=checkbox]') ? { toggle: true } : e); refreshSel();
  }
}
