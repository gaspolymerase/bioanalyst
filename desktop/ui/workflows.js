// Workflows (workflows.py, web_workflows.py): the list of the lab's saved workflows, and the workflow page, which is an
// editor in the grouped rows of the Settings page. Name and description edited in place; the default question the
// guided run answers first; the steps (the guided run's procedure) moved by dragging or with up/down buttons, reworded,
// left out (a step a replay without the model needs is kept, and the server says why); parameter defaults and pinned
// settings, checked on the server against their kinds and the settings schema; the sheet template's sample columns and
// text; the figure page (replaced from an analysis of the same assay, or removed); the history, where any save, update
// or restore can be put back; Duplicate, Share to a library folder, Delete (confirmed in the app, never a browser
// dialog). Nothing is saved until Save: the edits wait in a draft (kept when you leave the page and come back).
// Also here: "Save as workflow…" from any finished analysis (the header's ⋯ menu), and the keep card that offers a
// workflow saved on the start sheet (no steps yet) the steps of the first analysis run with it.
// Sharing beyond the lab (gallery.js): "Download for sharing…" and "Publish…" here, the Community section under the
// list, an imported workflow's provenance and its "review before first run" flag.
// Plain ES module; app.js routes #/workflows and #/workflows/<slug> here and lends its helpers through window.BA.
import { icon } from './icons.js';
import { importedInfo, openExportDialog, renderCommunity } from './gallery.js';

const BA = () => window.BA;
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const enc = encodeURIComponent;
const ASSAY = { flow: ['Flow cytometry', 'chart-scatter'], elisa: ['ELISA', 'test-tube'], platereader: ['Plate reader', 'grid-3x3'],
  qpcr: ['qPCR', 'dna'], scrna: ['Single-cell RNA-seq', 'blend'], westernblot: ['Western blot', 'scan-line'], ihc: ['Images', 'microscope'],
  if: ['Immunofluorescence', 'microscope'], ihc3d: ['3-D images', 'microscope'] };
const assayName = (a) => (ASSAY[a] || [a])[0];
const assayIcon = (a) => (ASSAY[a] || [0, 'workflow'])[1];
const PENDING = 'Steps come from the first analysis run with it';

const E = { slug: null, wf: null, d: null, errors: [], left: [], notes: {}, busy: false, drag: null, fresh: null };
const drafts = {};          // slug -> {d, left, base}: unsaved edits kept while you look elsewhere

// ------------------------------------------------------------------ small helpers
function fullWhen(t) { return t ? new Date(t * 1000).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : ''; }
function relWhen(t) {
  if (!t) return '';
  const s = Date.now() / 1000 - t;
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 86400 * 7) return `${Math.floor(s / 86400)} d ago`;
  return new Date(t * 1000).toLocaleDateString([], { month: 'short', day: 'numeric', year: 'numeric' });
}
// the experiment page keeps the list of workflows: it is read again after a change here
function stale() { if (BA().state) BA().state.workflows = null; }
const valStr = (v) => (v === null || v === undefined ? '' : typeof v === 'boolean' ? String(v) : String(v));
const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;

// the figure page a workflow keeps (workflows.figure_page): a thumbnail of the panels' places
export function thumbSvg(page, cls = 'wfe-thumb') {
  const A = page && page.arrangement;
  if (!A || !(A.panels || []).length) {
    return page ? `<svg class="${cls}" viewBox="0 0 120 70" role="img" aria-label="The figure page"><rect class="p" x="4" y="4" width="54" height="30" rx="3"/>
      <rect class="p" x="62" y="4" width="54" height="30" rx="3"/><rect class="p" x="4" y="38" width="112" height="28" rx="3"/></svg>` : '';
  }
  const cells = A.panels.map((c) => ({ ...c, h: Math.max(18, Math.min(52, c.w_mm * 0.68)) }));
  if (cells.some((c) => c.row != null)) {
    let y = 0;
    for (const r of [...new Set(cells.map((c) => c.row ?? 0))].sort((a, b) => a - b)) {
      const row = cells.filter((c) => (c.row ?? 0) === r);
      const h = Math.max(...row.map((c) => c.h));
      row.forEach((c) => { c.y = y; });
      y += h + 6;
    }
  } else cells.forEach((c) => { c.y = c.y_mm || 0; });
  const W = Math.max(A.width_mm || 0, ...cells.map((c) => c.x_mm + c.w_mm)), H = Math.max(...cells.map((c) => c.y + c.h));
  return `<svg class="${cls}" viewBox="-3 -3 ${W + 6} ${H + 6}" role="img" aria-label="The figure page: ${cells.length} panels">${cells.map((c, i) => `<rect class="p" x="${c.x_mm}" y="${c.y}" width="${c.w_mm}" height="${c.h}" rx="2"/>
    <text x="${c.x_mm + 3}" y="${c.y + 9}">${String.fromCharCode(97 + i)}</text>`).join('')}</svg>`;
}

// an in-app confirmation or choice (never a browser dialog): resolves {ok, form}
function dialog({ title, body = '', ok = 'OK', danger = false, okDisabled = false }) {
  return new Promise((resolve) => {
    const dlg = document.createElement('dialog');
    dlg.className = 'wfe-dialog';
    dlg.setAttribute('aria-labelledby', 'wfe-dlg-title');
    dlg.innerHTML = `<form method="dialog" class="wfe-dlg-card"><h2 id="wfe-dlg-title">${esc(title)}</h2><div class="wfe-dlg-body">${body}</div>
      <div class="wfe-dlg-foot"><button type="button" class="btn" value="cancel" data-dlg="cancel">Cancel</button>
        <button type="submit" class="btn primary ${danger ? 'danger-fill' : ''}" value="ok" data-dlg="ok" ${okDisabled ? 'disabled' : ''}>${esc(ok)}</button></div></form>`;
    document.body.appendChild(dlg);
    let done = false;
    const finish = (yes) => { if (done) return; done = true; const form = dlg.querySelector('form'); dlg.close(); dlg.remove(); resolve({ ok: yes, form }); };
    dlg.addEventListener('cancel', (e) => { e.preventDefault(); finish(false); });
    dlg.addEventListener('click', (e) => { if (e.target === dlg || e.target.closest('[data-dlg="cancel"]')) finish(false); });
    dlg.addEventListener('submit', (e) => { e.preventDefault(); finish(true); });
    dlg.addEventListener('change', () => { const b = dlg.querySelector('[data-dlg="ok"]'); if (b && dlg.querySelector('input[type=radio]')) b.disabled = !dlg.querySelector('input[type=radio]:checked'); });
    dlg.showModal();
    const first = dlg.querySelector('input:not([disabled]), select, [data-dlg="ok"]:not([disabled])') || dlg.querySelector('[data-dlg="cancel"]');
    if (first) first.focus();
  });
}

// ------------------------------------------------------------------ the list
export async function renderWorkflowList() {
  const { main, api } = BA();
  saveDraftOnLeave();
  main().innerHTML = `<div class="page wfe-page" id="wfl-root"><div class="page-head"><h1>Workflows</h1></div>
    <div class="page-meta">Analyses the lab runs again on new data. Save one from any finished analysis (⋯ › Save as workflow…) or from the start sheet of a new analysis; open one to edit its steps, defaults and question.</div>
    <div id="wfl-body"><p class="empty">Loading…</p></div><div id="gal-slot"></div></div>`;
  renderCommunity(document.querySelector('#gal-slot'));          // gallery.js: packages of the lab's gallery sources
  let list;
  try { list = (await api('/api/workflows')).workflows; } catch (e) { const b = document.querySelector('#wfl-body'); if (b) b.innerHTML = `<div class="error-box">${esc(e.message)}</div>`; return; }
  const body = document.querySelector('#wfl-body');
  if (!body) return;
  if (!list.length) {
    body.innerHTML = `<div class="empty"><b>No workflows yet</b>Open a finished analysis and choose ⋯ › Save as workflow…, or save a setup from the start sheet of a new analysis.</div>`;
    return;
  }
  const own = list.filter((w) => !w.shared), shared = list.filter((w) => w.shared);
  const group = (title, rows) => rows.length ? `<section class="wfe-group"><h3>${esc(title)}</h3><div class="wfe-list">${rows.map(itemHtml).join('')}</div></section>` : '';
  body.innerHTML = group(shared.length ? 'On this computer' : 'Saved workflows', own) + group('Shared in library folders', shared);
}
function itemHtml(w) {
  const a = (w.assays || [])[0];
  const imp = importedInfo(w);
  const facts = [
    imp ? imp.text.replace(/^./, (c) => c.toUpperCase()) : '',
    (w.assays || []).map(assayName).join(', ') || 'Any assay',
    w.steps_pending ? PENDING : plural(w.n_steps || 0, 'step'),
    w.figure_page ? '' : 'Default figure page',
    w.updated ? `Updated ${relWhen(w.updated)}` : '',
  ].filter(Boolean);
  return `<a class="wfe-item" href="#/workflows/${enc(w.slug)}" data-wf="${esc(w.slug)}">
    <span class="wfe-item-ic" aria-hidden="true">${icon(assayIcon(a), 18)}</span>
    <span class="wfe-item-main"><span class="wfe-item-name">${esc(w.name)}${w.shared ? ' <span class="tag">shared</span>' : ''}${w.steps_pending ? ' <span class="tag">no steps yet</span>' : ''}${imp ? ` <span class="tag">${imp.pending ? 'imported — review before first run' : 'imported'}</span>` : ''}</span>
      ${w.description ? `<span class="wfe-item-desc">${esc(w.description)}</span>` : ''}
      ${w.question ? `<span class="wfe-item-q">${icon('search', 13)}<span>${esc(w.question)}</span></span>` : ''}
      ${w.figure_page ? `<span class="wfe-item-q wfe-item-page">${icon('image', 13)}<span>Figure page: ${esc(w.figure_page)}</span></span>` : ''}
      <span class="wfe-item-facts">${facts.map((f) => `<span>${esc(f)}</span>`).join('')}</span></span>
    <span class="wfe-item-go" aria-hidden="true">${icon('chevron-right', 16)}</span></a>`;
}

// ------------------------------------------------------------------ the editor: draft
function draftOf(wf) {
  return { name: wf.name || '', description: wf.description || '', question: wf.question || '',
    steps: (wf.steps || []).map((t, i) => ({ from: i, text: t })),
    params: Object.fromEntries((wf.parameters || []).map((p) => [p.key, valStr(p.value)])),
    settings: Object.fromEntries(Object.entries(wf.settings || {}).map(([k, v]) => [k, valStr(v)])),
    columns: (wf.sheet_columns || []).map((c) => ({ name: c, from: c })),
    template: wf.sheet_template || '' };
}
function changes() {
  const w = E.wf, d = E.d, ch = {};
  if (!w || !d) return ch;
  const norm = (s) => String(s || '').replace(/\s+/g, ' ').trim();
  if (norm(d.name) !== norm(w.name)) ch.name = d.name;
  if (norm(d.description) !== norm(w.description)) ch.description = d.description;
  if (norm(d.question) !== norm(w.question)) ch.question = d.question;
  const ws = w.steps || [];
  if (d.steps.length !== ws.length || d.steps.some((s, i) => s.from !== i || norm(s.text) !== norm(ws[i]))) ch.steps = d.steps.map((s) => ({ from: s.from, text: s.text }));
  const pc = {};
  for (const p of w.parameters || []) if (norm(d.params[p.key]) !== norm(valStr(p.value))) pc[p.key] = d.params[p.key];
  if (Object.keys(pc).length) ch.parameters = pc;
  const sc = {};
  for (const [k, v] of Object.entries(w.settings || {})) {
    if (d.settings[k] === null) sc[k] = null;
    else if (norm(d.settings[k]) !== norm(valStr(v))) sc[k] = d.settings[k];
  }
  if (Object.keys(sc).length) ch.settings = sc;
  const wc = w.sheet_columns || [];
  if (d.columns.length !== wc.length || d.columns.some((c, i) => norm(c.name) !== wc[i] || c.from !== wc[i])) ch.sheet_columns = d.columns.map((c) => ({ name: c.name, from: c.from }));
  if (d.template.trim() !== (w.sheet_template || '').trim()) ch.sheet_template = d.template;
  return ch;
}
function nChanges(ch) {
  return Object.entries(ch).reduce((n, [k, v]) => n + (['parameters', 'settings'].includes(k) ? Object.keys(v).length : 1), 0);
}
function saveDraftOnLeave() {
  if (E.slug && E.wf && nChanges(changes())) drafts[E.slug] = { d: E.d, left: E.left, base: E.wf.updated };
  else if (E.slug) delete drafts[E.slug];
}

// ------------------------------------------------------------------ the editor: page
export async function renderWorkflowEditor(slug) {
  const { main, api } = BA();
  if (E.slug && E.slug !== slug) saveDraftOnLeave();
  if (E.slug !== slug || !document.querySelector('#wfe-root')) main().innerHTML = '<div class="page wfe-page"><p class="empty">Loading…</p></div>';
  let wf;
  try { wf = await api(`/api/workflows/${enc(slug)}`); } catch (e) { main().innerHTML = `<div class="page wfe-page"><div class="error-box">${esc(e.message)}</div><p><a href="#/workflows">All workflows</a></p></div>`; E.slug = null; return; }
  if (BA().state.route.view !== 'workflow' || BA().state.route.id !== slug) return;
  const kept = drafts[slug];
  Object.assign(E, { slug, wf, errors: [], notes: {}, busy: false, drag: null, fresh: null,
    d: kept && kept.base === wf.updated ? kept.d : draftOf(wf), left: kept && kept.base === wf.updated ? kept.left : [] });
  draw();
}
// the server's messages about a field, under it (id: what an edit of that field clears)
function errs(pred, id = '') {
  const list = E.errors.filter(pred);
  return list.length ? `<p class="wfe-err" role="alert" data-err="${esc(id)}">${icon('circle-alert', 14)}<span>${list.map((e) => esc(e.message)).join('<br>')}</span></p>` : '';
}
function group(title, inner, { note = '', id = '', extra = '' } = {}) {
  return `<section class="wfe-group" ${id ? `id="${id}"` : ''}><h3>${title}</h3><div class="wfe-list">${inner}</div>${note ? `<p class="wfe-note">${note}</p>` : ''}${extra}</section>`;
}
function draw(focusSel) {
  const { main } = BA();
  const root = document.querySelector('#wfe-root');
  const keep = main().scrollTop;
  const active = focusSel || (document.activeElement && document.activeElement.closest && document.activeElement.closest('#wfe-root') ? focusKey(document.activeElement) : null);
  const w = E.wf, d = E.d;
  const a = (w.assays || [])[0];
  const src = w.source || {};
  const imp = importedInfo(w);
  const meta = [
    `<span class="chip">${icon(assayIcon(a), 14)}${esc((w.assays || []).map(assayName).join(', ') || 'Any assay')}</span>`,
    w.shared ? '<span class="chip">Shared in a library folder</span>' : '',
    imp && imp.pending ? `<span class="chip wfe-imported" title="Its first run shows these steps in a banner">${icon('circle-alert', 14)}Imported — review before first run</span>` : '',
    imp ? `<span>${esc(imp.text.replace(/^./, (c) => c.toUpperCase()))}${imp.license ? `, ${esc(imp.license)}` : ''}</span>` : '',
    src.run ? `<span>From the analysis <a href="#/run/${enc(src.run)}">${esc(src.run)}</a></span>` : src.setup ? `<span>Saved from the start sheet${src.data ? ` (${esc(src.data)})` : ''}</span>` : '',
    src.duplicated_from ? `<span>Copy of <a href="#/workflows/${enc(src.duplicated_from)}">${esc(src.duplicated_from)}</a></span>` : '',
    w.updated ? `<span title="${esc(fullWhen(w.updated))}">Updated ${esc(relWhen(w.updated))}</span>` : '',
  ].filter(Boolean).join('');
  const html = `<div class="page wfe-page" id="wfe-root" data-slug="${esc(w.slug)}">
    <div class="crumbs"><a href="#/workflows">Workflows</a> / ${esc(w.name)}</div>
    <div class="wfe-head">
      <div class="wfe-titles">
        <label class="sr-only" for="wfe-name">Workflow name</label>
        <input type="text" id="wfe-name" class="wfe-name" data-f="name" value="${esc(d.name)}" maxlength="${w.limits.name}" autocomplete="off" spellcheck="false">
        ${errs((e) => e.field === 'name', 'name')}
        <label class="sr-only" for="wfe-desc">Description</label>
        <textarea id="wfe-desc" class="wfe-desc" data-f="description" rows="1" maxlength="${w.limits.description}" placeholder="Add a description: what it is for, when to use it">${esc(d.description)}</textarea>
        ${errs((e) => e.field === 'description', 'description')}
        <div class="wfe-meta">${meta}</div>
      </div>
      <div class="wfe-actions">
        <button type="button" class="btn" data-wfe="duplicate">${icon('copy', 15)}Duplicate</button>
        ${w.shared ? '' : `<button type="button" class="btn" data-wfe="share">${icon('folder-input', 15)}Share…</button>`}
        <button type="button" class="btn" data-wfe="export" title="A sanitized .bawf file another lab can import">${icon('download', 15)}Download for sharing…</button>
        <button type="button" class="btn" data-wfe="publish" title="The .bawf file and how to submit it to the community repository">${icon('share', 15)}Publish…</button>
        <button type="button" class="btn danger" data-wfe="delete">${icon('trash-2', 15)}Delete</button>
      </div>
    </div>
    ${questionHtml()}
    ${stepsHtml()}
    ${paramsHtml()}
    ${settingsHtml()}
    ${sheetHtml()}
    ${figureHtml()}
    ${historyHtml()}
    <div class="wfe-bar" id="wfe-bar" role="region" aria-label="Unsaved changes"></div>
  </div>`;
  if (root) root.outerHTML = html; else main().innerHTML = html;
  autosize(document.querySelector('#wfe-desc'));
  document.querySelectorAll('#wfe-root .wfe-step-text').forEach((t) => autosize(t));
  drawBar();
  main().scrollTop = keep;
  if (active) { const el = document.querySelector(active); if (el) { el.focus({ preventScroll: true }); if (el.setSelectionRange && el.value !== undefined && el.type !== 'number') { const n = el.value.length; try { el.setSelectionRange(n, n); } catch { /* selects */ } } } }
}
function focusKey(el) {
  if (el.id) return `#${CSS.escape(el.id)}`;
  for (const k of ['wfe', 'f', 'step', 'param', 'skey', 'col']) if (el.dataset && el.dataset[k] !== undefined) {
    const extra = ['wfe', 'f'].includes(k) && el.dataset.i !== undefined ? `[data-i="${CSS.escape(el.dataset.i)}"]` : '';
    return `[data-${k}="${CSS.escape(el.dataset[k])}"]${extra}`;
  }
  return null;
}
function autosize(t) { if (!t) return; t.style.height = 'auto'; t.style.height = `${Math.min(220, t.scrollHeight + 2)}px`; }

function questionHtml() {
  const w = E.wf, d = E.d;
  return group('Default question', `<div class="wfe-row wfe-row-col ${d.question.trim() !== (w.question || '') ? 'changed' : ''}">
      <label class="wfe-label" for="wfe-q"><span class="wfe-name-s">The question the analysis answers first</span>
        <span class="wfe-help">It goes into the guided run's instructions, as a question chosen on the start sheet does: the agent plans so the answer comes early, and the report's headline answers it. A question chosen when starting the run takes its place.</span></label>
      <textarea id="wfe-q" data-f="question" rows="2" maxlength="${w.limits.question}" placeholder="e.g. Do T-cell percentages differ between wild type and knockout?">${esc(d.question)}</textarea>
      ${errs((e) => e.field === 'question', 'question')}</div>`, { id: 'wfe-sec-question' });
}

function stepsHtml() {
  const w = E.wf, d = E.d;
  if (w.steps_pending && !d.steps.length) {
    return group('Steps', `<div class="wfe-row wfe-pending">${icon('clock', 16)}<div><span class="wfe-name-s">${PENDING}</span>
      <span class="wfe-help">This workflow was saved from the start sheet before anything ran. When an analysis run from it finishes, you are offered to save that analysis's steps into it.</span></div></div>`, { id: 'wfe-sec-steps' });
  }
  const info = w.step_info || [];
  const rows = d.steps.map((s, k) => {
    const inf = info[s.from] || {};
    const note = E.notes[s.from];
    const changed = s.from !== k || s.text.trim() !== (w.steps[s.from] || '');
    return `<li class="wfe-step ${changed ? 'changed' : ''}" data-k="${k}" data-from="${s.from}">
      <span class="wfe-grip" draggable="true" title="Drag to move" aria-hidden="true">${icon('grip-vertical', 16)}</span>
      <span class="wfe-n" aria-hidden="true">${k + 1}</span>
      <div class="wfe-step-body">
        <textarea class="wfe-step-text" data-step="${s.from}" rows="1" maxlength="${w.limits.step}" aria-label="Step ${k + 1}" spellcheck="false">${esc(s.text)}</textarea>
        ${inf.replay ? `<span class="wfe-tag" title="A replay without the model applies this step's ${esc(inf.op || 'operation')} from the recipe">${icon('route', 12)}replay</span>` : ''}
        ${note ? `<p class="wfe-err" role="alert">${icon('lock', 14)}<span>${esc(note.replace(/^“.*” is kept: /, 'Kept: '))}</span></p>` : ''}
        ${errs((e) => e.field === 'steps' && e.index === s.from, `steps:${s.from}`)}
      </div>
      <div class="wfe-step-acts">
        <button type="button" class="icon-btn small" data-wfe="up" data-i="${k}" aria-label="Move step ${k + 1} up" ${k === 0 ? 'disabled' : ''}>${icon('chevron-up', 15)}</button>
        <button type="button" class="icon-btn small" data-wfe="down" data-i="${k}" aria-label="Move step ${k + 1} down" ${k === d.steps.length - 1 ? 'disabled' : ''}>${icon('chevron-down', 15)}</button>
        <button type="button" class="icon-btn small" data-wfe="remove-step" data-i="${k}" aria-label="Leave out step ${k + 1}" title="${esc(inf.removable === false ? inf.why : 'Leave this step out')}">${icon('x', 15)}</button>
      </div></li>`;
  }).join('');
  const left = E.left.length ? `<div class="wfe-left"><span class="wfe-help">Left out (saved when you save):</span>${E.left.map((s) => `<span class="wfe-left-item"><s>${esc(s.text)}</s>
      <button type="button" class="btn small" data-wfe="put-back" data-from="${s.from}">${icon('undo-2', 13)}Put back</button></span>`).join('')}</div>` : '';
  return group('Steps', `<ol class="wfe-steps" id="wfe-steps" aria-label="Steps, in order">${rows}</ol>`,
    { id: 'wfe-sec-steps', extra: `${errs((e) => e.field === 'steps' && (e.index === undefined || !d.steps.some((s) => s.from === e.index)))}${left}`,
      note: `The guided run follows these steps in this order, in these words. ${w.replay ? 'A replay without the model applies the gates as the recipe recorded them (in their own order); a step marked <b>replay</b> can be left out only when the remaining gates do not need it.' : ''} Drag a step, or use the arrows (also Alt+↑/↓ in a step's text).` });
}

function controlFor(info, value, attrs) {
  if (info.type === 'choice') {
    return `<select ${attrs}>${info.choices.map((c) => `<option value="${esc(c)}" ${String(value) === String(c) ? 'selected' : ''}>${esc((info.choice_labels || {})[c] || c)}</option>`).join('')}</select>`;
  }
  if (info.type === 'boolean') return `<select ${attrs}><option value="true" ${value === 'true' ? 'selected' : ''}>On</option><option value="false" ${value === 'false' ? 'selected' : ''}>Off</option></select>`;
  const num = (info.type === 'number' || info.type === 'integer') && !info.auto;
  return `<span class="wfe-input"><input type="${num ? 'number' : 'text'}" ${num ? `step="${info.type === 'integer' ? 1 : 'any'}"` : ''} ${info.min != null && num ? `min="${info.min}"` : ''} ${info.max != null && num ? `max="${info.max}"` : ''} value="${esc(value)}" ${attrs} ${info.type === 'threshold' ? 'placeholder="a number, or auto" inputmode="decimal"' : ''}>${info.unit ? `<span class="wfe-unit">${esc(info.unit)}</span>` : ''}</span>`;
}
function rangeWords(info) {
  if (info.type === 'threshold') return 'A number on the channel’s scale, or auto (the deepest density valley in each new sample).';
  const bits = [];
  if (info.type === 'integer') bits.push('a whole number');
  if (info.type === 'number') bits.push('a number');
  if (info.min != null && info.max != null) bits.push(`${info.min} to ${info.max}`);
  else if (info.min != null) bits.push(`at least ${info.min}`);
  else if (info.max != null) bits.push(`at most ${info.max}`);
  if (info.auto) bits.push('or auto');
  return bits.length ? bits.join(', ').replace(/^./, (c) => c.toUpperCase()) + '.' : '';
}
// "Gate T, CD3 > threshold", as the server names it in the history (workflows.param_words)
function thresholdName(p) {
  const [, gate, ch] = String(p.key).split(':');
  const op = /[<>]$/.test(p.label || '') ? p.label.slice(-1) : '>';
  return gate && ch ? `Gate ${gate}, ${ch} ${op} threshold` : p.label;
}
function paramsHtml() {
  const w = E.wf, d = E.d;
  const ps = w.parameters || [];
  if (!ps.length) return '';
  const rows = ps.map((p) => {
    const info = (w.param_info || {})[p.key] || { type: p.kind === 'threshold' ? 'threshold' : 'text' };
    const v = d.params[p.key] ?? '';
    const changed = v.trim() !== valStr(p.value);
    return `<div class="wfe-row ${changed ? 'changed' : ''}" data-row="param:${esc(p.key)}">
      <div class="wfe-label"><span class="wfe-name-s">${esc(p.kind === 'threshold' ? thresholdName(p) : info.label || p.label)}</span><span class="wfe-help">${esc(rangeWords(info))}${p.kind === 'setting' ? `, pins ${esc(p.key)}` : ''}</span></div>
      <div class="wfe-value"><button type="button" class="wfe-reset" data-wfe="reset-param" data-key="${esc(p.key)}" title="Back to ${esc(valStr(p.value))}" ${changed ? '' : 'hidden'}>Reset</button>
        ${controlFor(info, v, `data-param="${esc(p.key)}" aria-label="${esc(p.label)}"`)}</div>
      ${errs((e) => e.field === 'parameters' && e.key === p.key, `parameters:${p.key}`)}</div>`;
  }).join('');
  const th = ps.some((p) => p.kind === 'threshold');
  return group(th ? 'Gates and parameters' : 'Parameters', rows, { id: 'wfe-sec-params',
    note: `${th ? 'The defaults a run starts from: the guided run checks each threshold in the new data’s densities; a replay uses them as they are.' : 'The defaults the guided run pins.'} Each can still be changed when the workflow is applied to an experiment.` });
}
function settingsHtml() {
  const w = E.wf, d = E.d;
  const keys = Object.keys(w.settings || {});
  if (!keys.length) return '';
  const rows = keys.map((k) => {
    const info = (w.settings_info || {})[k] || { type: 'text', label: k };
    const v = d.settings[k];
    if (v === null) {
      return `<div class="wfe-row unpinned" data-row="setting:${esc(k)}"><div class="wfe-label"><span class="wfe-name-s"><s>${esc(info.label || k)}</s></span><span class="wfe-help">No longer pinned when you save: the lab’s setting applies.</span></div>
        <div class="wfe-value"><button type="button" class="btn small" data-wfe="pin" data-key="${esc(k)}">${icon('undo-2', 13)}Pin again</button></div></div>`;
    }
    const changed = String(v).trim() !== valStr(w.settings[k]);
    return `<div class="wfe-row ${changed ? 'changed' : ''}" data-row="setting:${esc(k)}">
      <div class="wfe-label"><span class="wfe-name-s">${esc(info.label || k)}</span><span class="wfe-help">${esc(info.help || rangeWords(info))}</span></div>
      <div class="wfe-value">${controlFor(info, v, `data-skey="${esc(k)}" aria-label="${esc(info.label || k)}"`)}
        <button type="button" class="wfe-reset" data-wfe="unpin" data-key="${esc(k)}" title="Stop pinning it in this workflow">Unpin</button></div>
      ${errs((e) => e.field === 'settings' && e.key === k, `settings:${k}`)}</div>`;
  }).join('');
  return group('Settings it pins', rows, { id: 'wfe-sec-settings', note: 'Pinned for every run of this workflow, over the lab’s defaults (Settings). Values are checked against the settings’ types and ranges when you save.' });
}
function sheetHtml() {
  const w = E.wf, d = E.d;
  const cols = d.columns.map((c, k) => `<div class="wfe-row wfe-col ${c.from === null || c.name.trim() !== c.from ? 'changed' : ''}" data-row="col:${k}">
      <span class="wfe-col-ic" aria-hidden="true">${icon('table', 15)}</span>
      <input type="text" data-col="${k}" value="${esc(c.name)}" maxlength="${w.limits.column}" aria-label="Sample column ${k + 1}" spellcheck="false">
      ${c.from && c.name.trim() !== c.from ? `<span class="wfe-help">was “${esc(c.from)}”</span>` : c.from === null ? '<span class="wfe-help">new</span>' : ''}
      <button type="button" class="icon-btn small" data-wfe="remove-col" data-i="${k}" aria-label="Remove the column ${esc(c.name)}">${icon('x', 15)}</button>
      ${errs((e) => e.field === 'sheet_columns' && e.index === k, `sheet_columns:${k}`)}</div>`).join('');
  const add = `<form class="wfe-row wfe-add" id="wfe-add-col"><span class="wfe-col-ic" aria-hidden="true">${icon('plus', 15)}</span>
      <input type="text" name="col" placeholder="Add a sample column, e.g. genotype" maxlength="${w.limits.column}" aria-label="New sample column" spellcheck="false">
      <button class="btn small">Add</button></form>`;
  const tpl = `<div class="wfe-row wfe-row-col ${d.template.trim() !== (w.sheet_template || '').trim() ? 'changed' : ''}"><label class="wfe-label" for="wfe-tpl"><span class="wfe-name-s">Template text</span>
      <span class="wfe-help">Written as the experiment sheet when a run has none; its “Sample columns” line follows the columns above when you save.</span></label>
      <textarea id="wfe-tpl" data-f="template" class="wfe-tpl" rows="8" spellcheck="false">${esc(d.template)}</textarea>${errs((e) => e.field === 'sheet_template', 'sheet_template')}</div>`;
  return group('Sheet template', `<div class="wfe-sub">Sample columns <span class="wfe-help">(one value per sample, asked for in Labeling)</span></div>${cols || '<p class="wfe-row wfe-help">No sample columns.</p>'}${add}${tpl}`,
    { id: 'wfe-sec-sheet', extra: errs((e) => e.field === 'sheet_columns' && e.index === undefined) });
}
function figureHtml() {
  const w = E.wf, p = w.figure_page;
  const body = p ? `<div class="wfe-row wfe-fig">${thumbSvg(p)}<div class="wfe-fig-text"><span class="wfe-name-s">${esc(p.summary || 'The default page')}</span>
      <span class="wfe-help">Analyses run from this workflow start their figures from this page (format, layout, palette, how data are shown, colours by group); a panel a new analysis lacks is skipped and said. Data marks are never touched.</span>
      ${(p.left_out || []).length ? `<ul class="wfe-help">${p.left_out.map((x) => `<li>Not kept: ${esc(x)}</li>`).join('')}</ul>` : ''}</div></div>`
    : `<div class="wfe-row"><div class="wfe-label"><span class="wfe-name-s">The default page</span><span class="wfe-help">${w.version >= 2 ? 'New analyses start from the lab’s default figure page.' : 'Saved before workflows kept the figure page.'} Replace it with the page of an analysis whose figures you edited.</span></div></div>`;
  return group('Figure page', `${body}<div class="wfe-row wfe-row-acts"><button type="button" class="btn small" data-wfe="replace-page">${icon('image', 14)}Replace from an analysis…</button>
      ${p ? `<button type="button" class="btn small" data-wfe="remove-page">${icon('trash-2', 14)}Remove figure page</button>` : ''}</div>`, { id: 'wfe-sec-figure' });
}
function historyHtml() {
  const h = E.wf.history || [];
  if (!h.length) return group('History', '<p class="wfe-row wfe-help">No changes yet. Every save here, update from an analysis and restore is listed, with Restore.</p>', { id: 'wfe-sec-history' });
  const what = (u) => {
    const w = Array.isArray(u.what) && u.what.length ? u.what : [u.words || 'Changed'];
    const shown = w.length > 5 ? w.slice(0, 4) : w;
    return `<ul class="wfe-hist-what">${shown.map((x) => `<li>${esc(x)}</li>`).join('')}${w.length > shown.length ? `<li class="wfe-help">and ${w.length - shown.length} more</li>` : ''}</ul>`;
  };
  const rows = h.slice(0, 30).map((u) => `<div class="wfe-row wfe-hist ${E.fresh === u.id ? 'fresh' : ''}" data-hist="${esc(u.id || '')}">
      <div class="wfe-label">${what(u)}
        <span class="wfe-help"><span title="${esc(fullWhen(u.t))}">${esc(fullWhen(u.t))}</span>${u.who ? `, ${esc(u.who)}` : ''}${u.run ? `, <a href="#/run/${enc(u.run)}">${esc(u.run)}</a>` : ''}</span></div>
      <div class="wfe-value">${u.restorable ? `<button type="button" class="btn small" data-wfe="restore" data-id="${esc(u.id)}" title="Put the workflow back as it was before this change">${icon('rotate-ccw', 13)}Restore</button>` : ''}</div></div>`).join('');
  return group('History', rows, { id: 'wfe-sec-history', note: 'Restore puts the workflow back as it was before that change (and the changes after it); the restore is kept here too, so it can be undone the same way.' });
}

function drawBar() {
  const bar = document.querySelector('#wfe-bar');
  if (!bar || !E.wf) return;
  const n = nChanges(changes());
  bar.hidden = !n && !E.busy;
  bar.innerHTML = n || E.busy ? `<span class="wfe-bar-text">${icon('pencil', 14)}${E.busy ? 'Saving…' : `${plural(n, 'unsaved change')}`}</span>
    <button type="button" class="btn small" data-wfe="discard" ${E.busy ? 'disabled' : ''}>Discard</button>
    <button type="button" class="btn small primary" data-wfe="save" ${E.busy ? 'disabled' : ''}>Save</button>` : '';
}

// ------------------------------------------------------------------ the editor: actions
async function save() {
  const { api, toast } = BA();
  const ch = changes();
  if (!nChanges(ch) || E.busy) return;
  E.busy = true; drawBar();
  try {
    const pv = await api(`/api/workflows/${enc(E.slug)}/preview`, { method: 'POST', json: { changes: ch } });
    if (!pv.ok) {
      E.errors = pv.errors; E.busy = false; draw();
      toast(`Not saved: ${pv.errors[0].message}`, true);
      const el = document.querySelector('.wfe-err'); if (el) el.scrollIntoView({ block: 'center', behavior: 'smooth' });
      return;
    }
    const r = await api(`/api/workflows/${enc(E.slug)}`, { method: 'PUT', json: { changes: ch } });
    E.wf = r.workflow; E.d = draftOf(E.wf); E.errors = []; E.left = []; E.notes = {}; E.busy = false;
    E.fresh = r.entry ? r.entry.id : null;
    delete drafts[E.slug];
    stale();
    draw();
    const what = r.what || [];
    toast(what.length ? `Saved: ${what.slice(0, 2).join('; ')}${what.length > 2 ? ` and ${what.length - 2} more` : ''}.` : 'Nothing to save.');
  } catch (e) { E.busy = false; drawBar(); toast(String(e.message || e), true); }
}
function discard() {
  E.d = draftOf(E.wf); E.errors = []; E.left = []; E.notes = {}; delete drafts[E.slug];
  draw();
  BA().toast('Changes discarded.');
}
function move(from, to) {
  const st = E.d.steps;
  if (to < 0 || to >= st.length || from === to) return;
  const [s] = st.splice(from, 1);
  st.splice(to, 0, s);
  E.errors = E.errors.filter((e) => e.field !== 'steps');
}
async function removeStep(k) {
  const { api } = BA();
  const s = E.d.steps[k];
  if (!s) return;
  const trial = E.d.steps.filter((_, i) => i !== k);
  if (!trial.length) { E.notes[s.from] = 'A workflow keeps at least one step.'; draw(`[data-wfe="remove-step"][data-i="${k}"]`); return; }
  const inf = (E.wf.step_info || [])[s.from] || {};
  if (inf.replay) {
    try {
      const pv = await api(`/api/workflows/${enc(E.slug)}/preview`, { method: 'POST', json: { changes: { steps: trial.map((x) => ({ from: x.from, text: x.text })) } } });
      if (!pv.ok) {
        const e = pv.errors.find((x) => x.index === s.from) || pv.errors[0];
        E.notes[s.from] = e.message;
        draw(`[data-wfe="remove-step"][data-i="${k}"]`);
        return;
      }
    } catch (e) { BA().toast(String(e.message || e), true); return; }
  }
  E.d.steps = trial; E.left.push(s); delete E.notes[s.from];
  E.errors = E.errors.filter((x) => !(x.field === 'steps' && x.index === s.from));
  draw(E.d.steps[k] ? `[data-wfe="remove-step"][data-i="${k}"]` : '[data-wfe="put-back"]');
}
function putBack(from) {
  const i = E.left.findIndex((s) => s.from === from);
  if (i < 0) return;
  const [s] = E.left.splice(i, 1);
  const at = E.d.steps.findIndex((x) => x.from > s.from);
  if (at < 0) E.d.steps.push(s); else E.d.steps.splice(at, 0, s);
  draw(`[data-step="${s.from}"]`);
}
async function replacePage() {
  const { api, toast } = BA();
  let src;
  try { src = await api(`/api/workflows/${enc(E.slug)}/figure-sources`); } catch (e) { toast(String(e.message || e), true); return; }
  const rows = src.runs || [];
  const withPage = rows.filter((r) => r.has_page);
  const body = rows.length ? `<p class="hint">Finished analyses of ${esc((src.assays || []).map(assayName).join(', ') || 'this assay')}, newest first. Only an analysis whose figures were edited has a page of its own.</p>
    <div class="wfe-pick" role="radiogroup" aria-label="Analyses">${rows.map((r, i) => `<label class="wfe-pick-row ${r.has_page ? '' : 'off'}"><input type="radio" name="run" value="${esc(r.run)}" ${r.has_page ? '' : 'disabled'} ${withPage[0] === r ? 'checked' : ''}>
      <span><span class="wfe-pick-title"><b>${esc(r.title)}</b>${r.current ? '<span class="tag">saved from this one</span>' : ''}</span><span class="hint">${esc(r.started ? fullWhen(r.started) : r.run)}, ${esc(r.has_page ? r.summary : 'figures not edited: the default page')}</span></span></label>`).join('')}</div>`
    : `<p>No finished analysis of ${esc((src.assays || []).map(assayName).join(', ') || 'this assay')} yet.</p>`;
  const res = await dialog({ title: 'Replace the figure page', body, ok: 'Use its figure page', okDisabled: !withPage.length });
  if (!res.ok) return;
  const run = (res.form.querySelector('input[name=run]:checked') || {}).value;
  if (!run) return;
  try {
    const r = await api(`/api/workflows/${enc(E.slug)}/figure-page`, { method: 'PUT', json: { run } });
    E.wf = { ...r.workflow }; E.fresh = (r.workflow.history[0] || {}).id;
    draw(); toast(`Figure page replaced: ${r.workflow.figure_page.summary}.`);
  } catch (e) { toast(String(e.message || e), true); }
}
async function removePage() {
  const { api, toast } = BA();
  const res = await dialog({ title: 'Remove the figure page?', body: '<p>New analyses run from this workflow start from the lab’s default figure page. The page stays in the history, where Restore brings it back.</p>', ok: 'Remove figure page', danger: true });
  if (!res.ok) return;
  try {
    const r = await api(`/api/workflows/${enc(E.slug)}/figure-page`, { method: 'DELETE' });
    E.wf = r.workflow; E.fresh = (r.workflow.history[0] || {}).id;
    draw(); toast('Figure page removed.');
  } catch (e) { toast(String(e.message || e), true); }
}
async function restore(id) {
  const { api, toast } = BA();
  const u = (E.wf.history || []).find((x) => x.id === id) || {};
  const dirty = nChanges(changes());
  const res = await dialog({ title: 'Restore an earlier version?', ok: 'Restore',
    body: `<p>The workflow goes back to how it was before: <b>${esc(u.words || 'this change')}</b>. That change and the ones after it are undone; the restore is kept in the history, so it can be undone too.</p>${dirty ? `<p><b>Your ${plural(dirty, 'unsaved change')} will be discarded.</b></p>` : ''}` });
  if (!res.ok) return;
  try {
    const r = await api(`/api/workflows/${enc(E.slug)}/restore`, { method: 'POST', json: { id } });
    E.wf = r.workflow; E.d = draftOf(E.wf); E.errors = []; E.left = []; E.notes = {}; E.fresh = r.entry.id;
    delete drafts[E.slug];
    stale();
    draw(); toast('Restored. The restore is in the history.');
  } catch (e) { toast(String(e.message || e), true); }
}
async function duplicate() {
  const { api, toast, go } = BA();
  if (nChanges(changes())) { toast('Save or discard your changes first: the copy is made from the saved workflow.', true); return; }
  try {
    const r = await api(`/api/workflows/${enc(E.slug)}/duplicate`, { method: 'POST', json: {} });
    stale();
    toast(`Duplicated as “${r.workflow.name}”.`);
    go(`#/workflows/${enc(r.workflow.slug)}`);
  } catch (e) { toast(String(e.message || e), true); }
}
async function share() {
  const { api, toast } = BA();
  if (nChanges(changes())) { toast('Save or discard your changes first.', true); return; }
  let roots = [];
  try { roots = ((await api('/api/library')).roots || []).filter((r) => r.online); } catch { roots = []; }
  const body = roots.length ? `<p>The workflow moves into the folder's <span class="mono">BenchAnalyst/workflows</span>, where everyone with the folder sees it (marked “shared”). Its history comes with it.</p>
      <label class="wfe-field">Library folder<select name="root">${roots.map((r) => `<option value="${esc(r.id)}">${esc(r.label || r.path)}${r.kind ? ` (${esc(r.kind)})` : ''}</option>`).join('')}</select></label>`
    : '<p>No library folder is connected. Add a project folder (Projects › +) to share workflows with the lab.</p>';
  const res = await dialog({ title: `Share “${E.wf.name}”`, body, ok: 'Share', okDisabled: !roots.length });
  if (!res.ok || !roots.length) return;
  try {
    const r = await api(`/api/workflows/${enc(E.slug)}/share`, { method: 'POST', json: { root: res.form.root.value } });
    E.wf = r.workflow; E.fresh = (r.workflow.history[0] || {}).id;
    stale();
    draw(); toast('Shared in the library folder.');
  } catch (e) { toast(String(e.message || e), true); }
}
async function del() {
  const { api, toast, go } = BA();
  const res = await dialog({ title: `Delete “${E.wf.name}”?`, ok: 'Delete workflow', danger: true,
    body: `<p>It is removed from ${E.wf.shared ? 'the library folder (for everyone who uses it)' : 'this computer'}. Analyses already run from it keep their results. A copy of the file is kept in the data folder’s <span class="mono">workflows/.versions</span>.</p>` });
  if (!res.ok) return;
  try {
    await api(`/api/workflows/${enc(E.slug)}`, { method: 'DELETE' });
    delete drafts[E.slug]; E.slug = null; E.wf = null;
    stale();
    toast('Workflow deleted.');
    go('#/workflows');
  } catch (e) { toast(String(e.message || e), true); }
}

// ------------------------------------------------------------------ the editor: events
function inEditor(e) { return e.target.closest && e.target.closest('#wfe-root'); }
// typing changes the draft and marks its row; the page is not redrawn (a redraw while a button is being pressed would
// swallow the click)
function edited(t) {
  if (t.dataset.f) {
    E.d[t.dataset.f] = t.value;
    if (t.id === 'wfe-desc') autosize(t);
    const saved = { question: E.wf.question, template: E.wf.sheet_template }[t.dataset.f];
    if (saved !== undefined) t.closest('.wfe-row')?.classList.toggle('changed', t.value.trim() !== String(saved || '').trim());
  }
  else if (t.dataset.step !== undefined) {
    const k = E.d.steps.findIndex((x) => x.from === +t.dataset.step), s = E.d.steps[k];
    if (!s) return false;
    s.text = t.value;
    autosize(t);
    t.closest('.wfe-step')?.classList.toggle('changed', s.from !== k || s.text.trim() !== (E.wf.steps[s.from] || ''));
  } else if (t.dataset.param !== undefined) {
    const p = (E.wf.parameters || []).find((x) => x.key === t.dataset.param);
    E.d.params[t.dataset.param] = t.value;
    const on = !!p && t.value.trim() !== valStr(p.value), row = t.closest('.wfe-row');
    if (row) { row.classList.toggle('changed', on); const r = row.querySelector('[data-wfe="reset-param"]'); if (r) r.hidden = !on; }
  } else if (t.dataset.skey !== undefined) {
    E.d.settings[t.dataset.skey] = t.value;
    t.closest('.wfe-row')?.classList.toggle('changed', t.value.trim() !== valStr((E.wf.settings || {})[t.dataset.skey]));
  } else if (t.dataset.col !== undefined) {
    const c = E.d.columns[+t.dataset.col];
    if (!c) return false;
    c.name = t.value;
    t.closest('.wfe-row')?.classList.toggle('changed', c.from === null || c.name.trim() !== c.from);
  } else return false;
  // the message about this field goes once it is edited (the server checks it again on Save)
  const before = E.errors.length;
  E.errors = E.errors.filter((x) => !(
    (t.dataset.f && x.field === { name: 'name', description: 'description', question: 'question', template: 'sheet_template' }[t.dataset.f])
    || (t.dataset.param !== undefined && x.field === 'parameters' && x.key === t.dataset.param)
    || (t.dataset.skey !== undefined && x.field === 'settings' && x.key === t.dataset.skey)
    || (t.dataset.step !== undefined && x.field === 'steps' && x.index === +t.dataset.step)
    || (t.dataset.col !== undefined && x.field === 'sheet_columns' && x.index === +t.dataset.col)));
  if (E.errors.length !== before) {
    const id = t.dataset.f ? { name: 'name', description: 'description', question: 'question', template: 'sheet_template' }[t.dataset.f]
      : t.dataset.param !== undefined ? `parameters:${t.dataset.param}` : t.dataset.skey !== undefined ? `settings:${t.dataset.skey}`
        : t.dataset.step !== undefined ? `steps:${t.dataset.step}` : `sheet_columns:${t.dataset.col}`;
    document.querySelectorAll(`#wfe-root .wfe-err[data-err="${CSS.escape(id)}"]`).forEach((x) => x.remove());
  }
  return true;
}
document.addEventListener('input', (e) => { if (inEditor(e) && E.d && edited(e.target)) drawBar(); });
document.addEventListener('change', (e) => { if (inEditor(e) && E.d && e.target.tagName === 'SELECT' && edited(e.target)) drawBar(); });
document.addEventListener('click', (e) => {
  const t = e.target.closest('[data-wfe]');
  if (!t || !inEditor(e)) return;
  const a = t.dataset.wfe, i = +t.dataset.i;
  e.preventDefault();
  if (a === 'save') return save();
  if (a === 'discard') return discard();
  if (a === 'up' || a === 'down') { const to = a === 'up' ? i - 1 : i + 1; move(i, to); return draw(`[data-wfe="${a}"][data-i="${to >= 0 && to < E.d.steps.length && !document.querySelector(`[data-wfe="${a}"][data-i="${to}"]`)?.disabled ? to : i}"]`); }
  if (a === 'remove-step') return removeStep(i);
  if (a === 'put-back') return putBack(+t.dataset.from);
  if (a === 'reset-param') { const p = E.wf.parameters.find((x) => x.key === t.dataset.key); if (p) E.d.params[p.key] = valStr(p.value); return draw(`[data-param="${CSS.escape(t.dataset.key)}"]`); }
  if (a === 'unpin') { E.d.settings[t.dataset.key] = null; return draw(`[data-wfe="pin"][data-key="${CSS.escape(t.dataset.key)}"]`); }
  if (a === 'pin') { E.d.settings[t.dataset.key] = valStr(E.wf.settings[t.dataset.key]); return draw(`[data-skey="${CSS.escape(t.dataset.key)}"]`); }
  if (a === 'remove-col') { E.d.columns.splice(i, 1); E.errors = E.errors.filter((x) => x.field !== 'sheet_columns'); return draw('#wfe-add-col input'); }
  if (a === 'replace-page') return replacePage();
  if (a === 'remove-page') return removePage();
  if (a === 'restore') return restore(t.dataset.id);
  if (a === 'duplicate') return duplicate();
  if (a === 'share') return share();
  if (a === 'export' || a === 'publish') {
    if (nChanges(changes())) { BA().toast('Save or discard your changes first: the package is made from the saved workflow.', true); return; }
    return openExportDialog(E.wf, { publish: a === 'publish' });                // gallery.js
  }
  if (a === 'delete') return del();
});
document.addEventListener('submit', (e) => {
  if (e.target.id !== 'wfe-add-col') return;
  e.preventDefault(); e.stopPropagation();
  const v = e.target.col.value.replace(/\s+/g, ' ').trim();
  if (!v) return;
  if (E.d.columns.some((c) => c.name.trim().toLowerCase() === v.toLowerCase())) { BA().toast(`The column “${v}” is there already.`, true); return; }
  E.d.columns.push({ name: v, from: null });
  draw('#wfe-add-col input');
}, true);
document.addEventListener('keydown', (e) => {
  if (!inEditor(e) || !E.d) return;
  const t = e.target;
  if ((e.metaKey || e.ctrlKey) && e.key === 's') { e.preventDefault(); save(); return; }
  if (t.dataset.step !== undefined && e.altKey && ['ArrowUp', 'ArrowDown'].includes(e.key)) {
    e.preventDefault();
    const k = E.d.steps.findIndex((x) => x.from === +t.dataset.step);
    move(k, e.key === 'ArrowUp' ? k - 1 : k + 1);
    draw(`[data-step="${t.dataset.step}"]`);
  }
  if ((t.dataset.f === 'name' || t.dataset.step !== undefined) && e.key === 'Enter') { e.preventDefault(); t.blur(); }   // one line each
});
// dragging a step
document.addEventListener('dragstart', (e) => {
  const grip = e.target.closest && e.target.closest('.wfe-grip');
  const li = grip && grip.closest('.wfe-step');
  if (!li || !inEditor(e)) return;
  E.drag = +li.dataset.k;
  li.classList.add('dragging');
  e.dataTransfer.effectAllowed = 'move';
  try { e.dataTransfer.setData('text/plain', String(E.drag)); } catch { /* some browsers */ }
});
document.addEventListener('dragover', (e) => {
  const li = e.target.closest && e.target.closest('.wfe-step');
  if (!li || E.drag === null) return;
  e.preventDefault();
  const r = li.getBoundingClientRect(), after = e.clientY > r.top + r.height / 2;
  document.querySelectorAll('.wfe-step.drop-before, .wfe-step.drop-after').forEach((x) => x.classList.remove('drop-before', 'drop-after'));
  li.classList.add(after ? 'drop-after' : 'drop-before');
});
document.addEventListener('drop', (e) => {
  const li = e.target.closest && e.target.closest('.wfe-step');
  if (!li || E.drag === null) return;
  e.preventDefault();
  const k = +li.dataset.k, after = li.classList.contains('drop-after');
  let to = k + (after ? 1 : 0);
  if (E.drag < to) to -= 1;
  const from = E.drag;
  E.drag = null;
  const s = E.d.steps[from];
  move(from, to);
  draw(s ? `[data-step="${s.from}"]` : null);
});
document.addEventListener('dragend', () => {
  E.drag = null;
  document.querySelectorAll('.wfe-step.dragging, .wfe-step.drop-before, .wfe-step.drop-after').forEach((x) => x.classList.remove('dragging', 'drop-before', 'drop-after'));
});
window.addEventListener('hashchange', () => { if (!location.hash.startsWith(`#/workflows/${enc(E.slug || '')}`)) saveDraftOnLeave(); });

// ------------------------------------------------------------------ "Save as workflow…" from an analysis
// the analysis header's ⋯ menu (every finished analysis): Save as workflow…, and the workflow it was run from
export function runMenuButton(d) {
  if (!d || d.status !== 'finished') return '';
  return `<span class="wfe-menu-anchor"><button type="button" class="icon-btn" data-wfe-menu="run" aria-haspopup="menu" aria-expanded="false" aria-label="More actions" title="More">${icon('ellipsis', 18)}</button></span>`;
}
function closeMenu() { const m = document.querySelector('#wfe-run-menu'); if (m) { m.remove(); document.querySelector('[data-wfe-menu="run"]')?.setAttribute('aria-expanded', 'false'); } }
function openMenu(btn) {
  const d = BA().state.run;
  if (!d) return;
  closeMenu();
  const f = d.focus || {};
  const m = document.createElement('div');
  m.className = 'wfe-menu'; m.id = 'wfe-run-menu'; m.setAttribute('role', 'menu'); m.setAttribute('aria-label', 'More actions');
  m.innerHTML = `<button type="button" role="menuitem" data-wfe-item="save-workflow">${icon('workflow', 15)}<span>Save as workflow…<span class="hint">Its steps, settings, thresholds and figure page, to run again on new data</span></span></button>
    ${f.workflow_slug ? `<a role="menuitem" href="#/workflows/${enc(f.workflow_slug)}" data-wfe-item="open">${icon('external-link', 15)}<span>Open the workflow “${esc(f.workflow)}”</span></a>` : ''}
    <a role="menuitem" href="#/workflows" data-wfe-item="open">${icon('list', 15)}<span>All workflows</span></a>`;
  btn.parentElement.appendChild(m);
  btn.setAttribute('aria-expanded', 'true');
  m.querySelector('[role=menuitem]').focus();
}
document.addEventListener('click', (e) => {
  const b = e.target.closest && e.target.closest('[data-wfe-menu="run"]');
  if (b) { e.preventDefault(); if (document.querySelector('#wfe-run-menu')) closeMenu(); else openMenu(b); return; }
  const it = e.target.closest && e.target.closest('[data-wfe-item]');
  if (it) {
    if (it.dataset.wfeItem === 'save-workflow') { e.preventDefault(); closeMenu(); showSaveWorkflow(); return; }
    closeMenu(); return;
  }
  if (!e.target.closest || !e.target.closest('#wfe-run-menu')) closeMenu();
  const c = e.target.closest && e.target.closest('[data-wfe="cancel-save"]');
  if (c) { e.preventDefault(); const el = document.querySelector('#run-review'); if (el) { el.innerHTML = ''; el.dataset.rid = ''; } }
});
document.addEventListener('keydown', (e) => {
  const m = document.querySelector('#wfe-run-menu');
  if (!m) return;
  if (e.key === 'Escape') { e.preventDefault(); closeMenu(); document.querySelector('[data-wfe-menu="run"]')?.focus(); return; }
  if (['ArrowDown', 'ArrowUp'].includes(e.key) && m.contains(document.activeElement)) {
    e.preventDefault();
    const items = [...m.querySelectorAll('[role=menuitem]')];
    const i = items.indexOf(document.activeElement) + (e.key === 'ArrowDown' ? 1 : -1);
    items[(i + items.length) % items.length].focus();
  }
});
window.addEventListener('hashchange', closeMenu);

// the form, in the analysis's review slot (on every stage)
export function showSaveWorkflow() {
  const { state, api } = BA();
  const d = state.run;
  const el = document.querySelector('#run-review');
  if (!d || !el) return;
  el.dataset.rid = 'save-workflow';
  el.innerHTML = `<form class="question wfe-save" id="wfe-save-form"><div class="who">Save this analysis as a workflow</div>
    <p class="hint">Its steps, settings, thresholds and figure page are kept so the lab can run the same analysis on new data: guided by the agent, or (flow) replayed without it. You can edit it afterwards on its page.</p>
    <div class="row"><input type="text" name="name" placeholder="Name, e.g. HSCT chimerism" required class="grow" value="${esc((((state.analysis || {}).key || '').startsWith('run:') && state.analysis.name) || d.title)}" aria-label="Workflow name">
    <input type="text" name="description" placeholder="What it is for (optional)" class="grow" aria-label="Description"></div>
    <div class="row"><select name="share_root" id="wfe-save-share" aria-label="Where to keep it"><option value="">Keep it on this computer</option></select>
    <button class="btn primary">Save workflow</button><button type="button" class="btn" data-wfe="cancel-save">Cancel</button></div></form>`;
  el.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  const nm = el.querySelector('input[name=name]'); if (nm) { nm.focus(); nm.select(); }
  api('/api/library').then((lib) => {
    const sel = document.querySelector('#wfe-save-share');
    if (sel) sel.insertAdjacentHTML('beforeend', lib.roots.filter((r) => r.online).map((r) => `<option value="${esc(r.id)}">Share in ${esc(r.label)} (${esc(r.kind)})</option>`).join(''));
  }).catch(() => {});
}
document.addEventListener('submit', async (e) => {
  if (e.target.id !== 'wfe-save-form') return;
  e.preventDefault(); e.stopPropagation();
  const { api, toast, state } = BA();
  const f = e.target, d = state.run;
  const btn = f.querySelector('.btn.primary'); if (btn) btn.disabled = true;
  try {
    const w = await api('/api/workflows', { method: 'POST', json: { run: d.id, name: f.name.value.trim(), description: f.description.value.trim(), share_root: f.share_root.value || null } });
    state.workflows = null;
    const el = document.querySelector('#run-review');
    if (el) {
      el.innerHTML = `<div class="callout wfe-saved" role="status"><span class="mark" aria-hidden="true">✓</span><span class="grow">Saved as the workflow <b>${esc(w.name)}</b>: ${plural((w.steps || []).length, 'step')}, ${plural((w.parameters || []).length, 'adjustable parameter')}${w.figure_page ? `, figure page (${esc(w.figure_page.summary)})` : ''}.</span>
        <a class="btn small" href="#/workflows/${enc(w.slug)}">Open the workflow</a><button type="button" class="icon-btn small" data-wfe="cancel-save" aria-label="Close">${icon('x', 15)}</button></div>`;
    }
    toast(`Saved workflow “${w.name}”.`);
  } catch (err) { if (btn) btn.disabled = false; toast(String(err.message || err), true); }
}, true);

// ------------------------------------------------------------------ the first run of a step-less workflow
// a finished analysis started from a workflow saved on the start sheet (no steps yet): the keep card offers to save
// this analysis's steps into it (keep.py: workflow_steps), once per analysis
const offered = new Set();
export function offerWorkflowSteps(d) {
  const f = (d && d.focus) || {};
  if (!d || d.status !== 'finished' || !f.steps_pending || !f.workflow_slug || !window.BAKeep) return;
  const key = `ba.wfsteps.${d.id}`;
  let seen = offered.has(d.id);
  try { seen = seen || localStorage.getItem(key) === '1'; } catch { /* private window */ }
  if (seen) return;
  offered.add(d.id);
  try { localStorage.setItem(key, '1'); } catch { /* private window */ }
  setTimeout(() => {
    if (BA().state.route.view !== 'run' || BA().state.route.id !== d.id) return;
    window.BAKeep.offer({ kind: 'workflow_steps', slug: f.workflow_slug }, { run: d.id, scope: `run:${d.id}`, source: 'workflow', anchor: null });
  }, 600);
}
