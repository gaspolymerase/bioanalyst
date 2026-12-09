// Workflow packages and the community gallery (workflow_pkg.py, web_gallery.py).
// - "Download for sharing…" and "Publish…" on a workflow's page: a dialog with the author (optional) and license, the
//   choice to leave out the sheet text or the figure page, and the preview "Shared: … / Removed: …" before anything is
//   saved; Publish adds how to submit the package to the community repository (instructions only, nothing is uploaded).
// - Import: a .bawf chosen from disk, or a gallery card's Preview, opens the import preview (#/import/<token>): the steps
//   exactly as the agent will read them, the parameters and settings it would pin, the figure page, custom code steps
//   with their code (never approved by importing), compatibility notes and warnings about text aimed at the agent. Import
//   saves it as a new workflow, flagged "imported — review before first run"; nothing runs.
// - The Community section of the Workflows page: the packages of the lab's gallery sources (folders, and index URLs
//   fetched only when you press Fetch), with assays, author, license, validation and compatibility.
// - The banner on the first run of an imported workflow, with its steps; the gallery sources under Settings › Lab.
// Plain ES module; app.js, workflows.js and settings.js call it and lend their helpers through window.BA.
import { icon } from './icons.js';
import { importEnvironmentHtml } from './environment.js';   // the package's environment and what is missing here

const BA = () => window.BA;
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const enc = encodeURIComponent;
const ASSAY = { flow: ['Flow cytometry', 'chart-scatter'], elisa: ['ELISA', 'test-tube'], platereader: ['Plate reader', 'grid-3x3'],
  qpcr: ['qPCR', 'dna'], scrna: ['Single-cell RNA-seq', 'blend'], westernblot: ['Western blot', 'scan-line'], ihc: ['Images', 'microscope'],
  ihc3d: ['3-D images', 'microscope'] };
const assayName = (a) => (ASSAY[a] || [a])[0];
const assayIcon = (a) => (ASSAY[a] || [0, 'workflow'])[1];
const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
const previews = {};        // token -> the preview the server returned (the page reads it without a second request)
const prefs = { get(k, d) { try { const v = localStorage.getItem(`ba.share.${k}`); return v === null ? d : v; } catch { return d; } },
  set(k, v) { try { localStorage.setItem(`ba.share.${k}`, v); } catch { /* private window */ } } };

function shortDate(iso) {
  if (!iso) return '';
  const d = new Date(typeof iso === 'number' ? iso * 1000 : iso);
  return Number.isNaN(+d) ? String(iso) : d.toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' });
}

// a POST whose answer is a file (the export): the app token goes with it, as api() sends it
async function postForBlob(path, json) {
  const { state } = BA();
  const headers = { 'content-type': 'application/json' };
  if (state.token) headers['X-BenchAnalyst-Token'] = state.token;
  const r = await fetch(state.api + path, { method: 'POST', headers, body: JSON.stringify(json) });
  if (!r.ok) { let m = `HTTP ${r.status}`; try { m = (await r.json()).detail || m; } catch { /* not JSON */ } throw new Error(m); }
  return r.blob();
}
function saveBlob(blob, name) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = name; a.rel = 'noopener'; a.hidden = true;
  document.body.appendChild(a); a.click();
  setTimeout(() => { URL.revokeObjectURL(url); a.remove(); }, 1500);
}
function b64Blob(b64, type = 'application/zip') {
  const bin = atob(b64); const u = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
  return new Blob([u], { type });
}

// an in-app dialog (never a browser dialog); body is HTML; onChange(form) runs on every input; resolves {ok, form}
function dialog({ title, body, ok = 'OK', wide = false, onOpen, cancel = 'Cancel' }) {
  return new Promise((resolve) => {
    const dlg = document.createElement('dialog');
    dlg.className = `wfe-dialog gal-dialog ${wide ? 'wide' : ''}`;
    dlg.setAttribute('aria-labelledby', 'gal-dlg-title');
    dlg.innerHTML = `<form method="dialog" class="wfe-dlg-card"><h2 id="gal-dlg-title">${esc(title)}</h2><div class="wfe-dlg-body">${body}</div>
      <div class="wfe-dlg-foot">${cancel ? `<button type="button" class="btn" data-dlg="cancel">${esc(cancel)}</button>` : ''}
        ${ok ? `<button type="submit" class="btn primary" data-dlg="ok">${esc(ok)}</button>` : ''}</div></form>`;
    document.body.appendChild(dlg);
    let done = false;
    const finish = (yes) => { if (done) return; done = true; const form = dlg.querySelector('form'); dlg.close(); dlg.remove(); resolve({ ok: yes, form }); };
    dlg.addEventListener('cancel', (e) => { e.preventDefault(); finish(false); });
    dlg.addEventListener('click', (e) => { if (e.target === dlg || e.target.closest('[data-dlg="cancel"]')) finish(false); });
    dlg.addEventListener('submit', (e) => { e.preventDefault(); if (!dlg.querySelector('[data-dlg="ok"]')?.disabled) finish(true); });
    dlg.showModal();
    if (onOpen) onOpen(dlg);
    const first = dlg.querySelector('input:not([disabled]):not([type=checkbox]), [data-dlg="ok"]:not([disabled])') || dlg.querySelector('[data-dlg="cancel"]');
    if (first) first.focus();
  });
}

// ------------------------------------------------------------------ export: "Download for sharing…" and "Publish…"
function exportForm(wf) {
  const lic = prefs.get('license', 'CC-BY-4.0');
  const L = { 'CC-BY-4.0': 'CC BY 4.0 (reuse with credit)', 'CC-BY-SA-4.0': 'CC BY-SA 4.0 (credit, share alike)', 'CC0-1.0': 'CC0 (public domain)', MIT: 'MIT License' };
  return `<p>A <span class="mono">.bawf</span> file another lab can import. It is sanitized: what leaves this computer is listed below before anything is saved.</p>
    <div class="gal-form">
      <label class="wfe-field">Author (optional, shown as you type it)<input type="text" name="author" maxlength="80" value="${esc(prefs.get('author', ''))}" placeholder="e.g. Jay Lab, MGH" autocomplete="off"></label>
      <label class="wfe-field">License<select name="license">${Object.entries(L).map(([k, v]) => `<option value="${k}" ${k === lic ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></label>
    </div>
    <label class="gal-check"><input type="checkbox" name="sheet" ${wf.sheet_template ? 'checked' : 'disabled'}><span>Include the sheet template text${wf.sheet_template ? ' (sample names replaced)' : ' (this workflow has none)'}</span></label>
    <label class="gal-check"><input type="checkbox" name="figure_page" ${wf.figure_page ? 'checked' : 'disabled'}><span>Include the figure page${wf.figure_page ? ` (${esc(wf.figure_page.summary || 'the default page')})` : ' (this workflow has none)'}</span></label>
    <div class="gal-sr" id="gal-export-preview" aria-live="polite"><p class="hint">Checking what would be shared…</p></div>`;
}
function exportBody(form) {
  return { author: form.author.value.trim() || null, license: form.license.value, sheet: !!form.sheet.checked && !form.sheet.disabled,
    figure_page: !!form.figure_page.checked && !form.figure_page.disabled };
}
function sharedRemovedHtml(p) {
  const li = (x) => `<li><b>${esc(x.what)}</b>${x.detail ? `: ${esc(x.detail)}` : ''}</li>`;
  const removed = p.removed.filter((x) => !x.kept), kept = p.removed.filter((x) => x.kept);
  return `<div class="gal-sr-col"><h3>${icon('share', 14)}Shared</h3><ul>${p.shared.map(li).join('')}</ul></div>
    <div class="gal-sr-col"><h3>${icon('eye-off', 14)}Removed</h3><ul>${removed.length ? removed.map(li).join('') : '<li>Nothing needed removing.</li>'}</ul>
      ${kept.length ? `<p class="hint">${kept.map((x) => `${esc(x.what)}: ${esc(x.detail)}`).join(' ')}</p>` : ''}</div>
    <details class="gal-nc"><summary>Not checked: read these yourself before sharing</summary><ul>${(p.not_checked || []).map((x) => `<li>${esc(x)}</li>`).join('')}</ul></details>`;
}

export async function openExportDialog(wf, { publish = false } = {}) {
  const { api, toast } = BA();
  let last = null, seq = 0;
  const refresh = async (dlg) => {
    const form = dlg.querySelector('form'), box = dlg.querySelector('#gal-export-preview');
    const ok = dlg.querySelector('[data-dlg="ok"]');
    const n = ++seq;
    if (ok) ok.disabled = true;
    try {
      const p = await api(`/api/workflows/${enc(wf.slug)}/export/preview`, { method: 'POST', json: exportBody(form) });
      if (n !== seq || !box.isConnected) return;
      last = p;
      box.innerHTML = sharedRemovedHtml(p) + `<p class="hint">${esc(p.filename)}, ${Math.max(1, Math.round(p.bytes / 1024))} KB, ${p.placeholders ? `the mapping of ${plural(p.placeholders, 'placeholder')} to sample names stays in this computer’s workflows/.exports` : 'no sample names to replace'}</p>`;
      if (ok) ok.disabled = false;
    } catch (e) { if (box.isConnected) box.innerHTML = `<div class="error-box">${esc(e.message)}</div>`; }
  };
  const res = await dialog({ title: publish ? `Publish “${wf.name}” to the community` : `Download “${wf.name}” for sharing`, wide: true,
    ok: publish ? 'Download and show how to submit' : 'Download .bawf', body: exportForm(wf),
    onOpen: (dlg) => { refresh(dlg); dlg.addEventListener('change', () => refresh(dlg)); } });
  if (!res.ok || !last) return;
  const body = exportBody(res.form);
  prefs.set('author', body.author || ''); prefs.set('license', body.license);
  try {
    if (!publish) {
      const blob = await postForBlob(`/api/workflows/${enc(wf.slug)}/export`, body);
      saveBlob(blob, last.filename);
      toast(`Saved ${last.filename}: ${plural(last.steps.length, 'step')}, sanitized.`);
      return;
    }
    const r = await api(`/api/workflows/${enc(wf.slug)}/publish`, { method: 'POST', json: body });
    saveBlob(b64Blob(r.data), r.filename);
    await publishSteps(r);
  } catch (e) { toast(String(e.message || e), true); }
}

async function publishSteps(r) {
  const entry = JSON.stringify(r.index_entry, null, 2);
  const body = `<p>${esc(r.filename)} is saved (sha256 <span class="mono">${esc(r.sha256.slice(0, 16))}…</span>). Nothing has been uploaded: submitting it is up to you.</p>
    <ol class="gal-howto">${r.steps.map((s) => `<li>${esc(s)}</li>`).join('')}</ol>
    ${r.community_repo ? `<p>Community repository: <a href="${esc(r.community_repo)}" target="_blank" rel="noopener noreferrer">${esc(r.community_repo)}</a></p>` : ''}
    <div class="gal-entry"><div class="gal-entry-head"><span>The entry for <span class="mono">index.json</span></span><button type="button" class="btn small" data-gal-copy>${icon('copy', 13)}Copy</button></div><pre id="gal-entry-json">${esc(entry)}</pre></div>`;
  await dialog({ title: 'How to submit it', body, ok: 'Done', cancel: '', wide: true,
    onOpen: (dlg) => dlg.querySelector('[data-gal-copy]').addEventListener('click', async (e) => {
      e.preventDefault();
      try { await navigator.clipboard.writeText(entry); BA().toast('Copied the index entry.'); } catch {
        const sel = window.getSelection(); const range = document.createRange(); range.selectNodeContents(dlg.querySelector('#gal-entry-json'));
        sel.removeAllRanges(); sel.addRange(range); BA().toast('Selected: copy it with ⌘C / Ctrl+C.');
      }
    }) });
}

// ------------------------------------------------------------------ import: a file from disk
async function previewFile(file) {
  const { api, toast, go } = BA();
  if (!file) return;
  if (!/\.bawf$/i.test(file.name)) { toast('Choose a BioManager Analyst workflow package (.bawf).', true); return; }
  try {
    const p = await api(`/api/packages/preview?name=${enc(file.name)}`, { method: 'POST', body: file, headers: { 'content-type': 'application/octet-stream' } });
    previews[p.token] = p;
    go(`#/import/${enc(p.token)}`);
  } catch (e) { toast(String(e.message || e), true); }
}
document.addEventListener('change', (e) => {
  if (e.target && e.target.id === 'gal-file') { const f = e.target.files[0]; e.target.value = ''; previewFile(f); }
});

// ------------------------------------------------------------------ the import preview page
function marked(text, marks) {
  if (!marks || !marks.length) return esc(text);
  let out = '', at = 0;
  for (const [a, b] of marks) {
    if (a < at) continue;
    out += esc(text.slice(at, a)) + `<mark>${esc(text.slice(a, b))}</mark>`;
    at = b;
  }
  return out + esc(text.slice(at));
}
function chipsOf(p) {
  return [
    ...(p.assays || []).map((a) => `<span class="chip">${icon(assayIcon(a), 14)}${esc(assayName(a))}</span>`),
    `<span>By ${esc(p.author || 'an unnamed author')}</span>`,
    p.license ? `<span title="${esc(p.license_name || '')}">${esc(p.license)}</span>` : '<span>No license given</span>',
    p.created ? `<span>Packaged ${esc(shortDate(p.created))}</span>` : '',
    `<span class="mono" title="sha256 ${esc(p.sha256)}">${esc(p.file)}, ${esc((p.sha256 || '').slice(0, 10))}</span>`,
    p.source && p.source.label ? `<span>From ${esc(p.source.label)}</span>` : '',
  ].filter(Boolean).join('');
}
function validationHtml(recs, { compact = false } = {}) {
  if (!recs || !recs.length) return `<span class="gal-badge none">${icon('info', 13)}Not validated</span>`;
  if (compact) return `<span class="gal-badge ok" title="${esc(recs.map((r) => `${r.dataset}: ${r.result} (${r.date})${r.scope ? ` — ${r.scope}` : ''}`).join('\n'))}">${icon('circle-check', 13)}Public-data checks (${recs.length})</span>`;
  return `<ul class="gal-val">${recs.map((r) => `<li><span class="gal-badge ok">${icon('circle-check', 13)}${esc(r.date)}</span>
    <div><b>${esc(r.dataset)}</b><span>${esc(r.check)}</span><span>${esc(r.result)}</span>${r.scope ? `<span class="hint">Scope: ${esc(r.scope)}</span>` : ''}${r.source ? `<span class="hint">Written up in ${esc(r.source)}</span>` : ''}</div></li>`).join('')}</ul>`;
}
function warnHtml(p) {
  const ws = (p.warnings || []).filter((w) => w.field !== 'steps' || w.index === null);
  const stepW = (p.warnings || []).filter((w) => w.field === 'steps' && w.index !== null);
  if (!ws.length && !stepW.length) return '';
  return `<div class="gal-warn" role="note">${icon('circle-alert', 18)}<div><b>Read before importing: this package is untrusted data.</b>
    <ul>${stepW.length ? `<li>${plural(stepW.length, 'step')} ${stepW.length === 1 ? 'reads' : 'read'} like instructions to the agent or ${stepW.length === 1 ? 'is' : 'are'} unusually long (marked below).</li>` : ''}
    ${ws.map((w) => `<li><b>${esc(w.label)}</b>: ${esc(w.reasons.join('; '))}${w.text ? ` — “${marked(w.text.slice(0, 200), (w.marks || []).filter((m) => m[1] <= 200))}${w.text.length > 200 ? '…' : ''}”` : ''}</li>`).join('')}</ul></div></div>`;
}
function stepsHtml(p) {
  if (p.steps_pending || !p.steps.length) return `<p class="wfe-row wfe-help">No steps yet: the first analysis run with it plans from the experiment sheet.</p>`;
  return `<ol class="gal-steps">${p.steps.map((s, i) => `<li class="${s.warning ? 'warned' : ''} ${s.custom ? 'custom' : ''}"><span class="wfe-n">${i + 1}</span>
    <div><span class="gal-step-text">${s.warning ? marked(s.text, s.warning.marks) : esc(s.text)}</span>
    ${s.custom ? `<span class="wfe-tag">${icon('code', 12)}custom code</span>` : ''}
    ${s.warning ? `<span class="gal-step-warn">${icon('circle-alert', 13)}${esc(s.warning.reasons.join('; '))}</span>` : ''}</div></li>`).join('')}</ol>`;
}
function customHtml(p) {
  if (!p.custom || !p.custom.length) return '';
  return `<section class="wfe-group gal-custom" id="gal-sec-custom"><h3>Custom code steps</h3><div class="wfe-list">${p.custom.map((c) => `<div class="wfe-row wfe-row-col">
      <div class="wfe-label"><span class="wfe-name-s">${icon('code', 14)} ${esc(c.title || (c.step !== null && c.step !== undefined ? `Step ${c.step + 1}` : c.where))}</span>
      <span class="wfe-help">At ${esc(c.where)}, sha256 <span class="mono">${esc((c.sha256 || '').slice(0, 16))}…</span>, <b>not approved</b></span></div>
      <pre class="gal-code"><code>${esc(c.code)}</code></pre></div>`).join('')}</div>
    <p class="wfe-note">This is code that would run on your computer. Importing does not approve it, whatever the package says: a run uses it only after you approve it explicitly, after reading it.</p></section>`;
}
function rowsHtml(rows, empty) {
  return rows.length ? rows.map((r) => `<div class="wfe-row"><div class="wfe-label"><span class="wfe-name-s">${esc(r.label)}</span>${r.help ? `<span class="wfe-help">${esc(r.help)}</span>` : ''}</div><div class="wfe-value"><span>${esc(r.value)}</span></div></div>`).join('')
    : `<p class="wfe-row wfe-help">${esc(empty)}</p>`;
}

export async function renderImportPreview(token) {
  const { main, api, state } = BA();
  if (!previews[token]) {
    main().innerHTML = '<div class="page wfe-page gal-page"><p class="empty">Reading the package…</p></div>';
    try { previews[token] = await api(`/api/packages/${enc(token)}`); } catch (e) {
      main().innerHTML = `<div class="page wfe-page gal-page"><div class="error-box">${esc(e.message)}</div><p><a href="#/workflows">All workflows</a></p></div>`;
      return;
    }
  }
  if (state.route.view !== 'import' || state.route.id !== token) return;
  const p = previews[token];
  const fp = p.figure_page;
  const params = p.parameters.map((x) => ({ label: x.label, value: x.words, help: x.kind === 'setting' ? `pins ${x.key}` : 'a gate threshold the run starts from' }));
  const pins = p.settings.map((x) => ({ label: x.label, value: x.words, help: x.key }));
  main().innerHTML = `<div class="page wfe-page gal-page" id="gal-import" data-token="${esc(token)}">
    <div class="crumbs"><a href="#/workflows">Workflows</a> / Import a workflow</div>
    <div class="gal-imp-head">${p.thumbnail ? `<img class="gal-imp-thumb" src="${p.thumbnail}" alt="The package's thumbnail: its figure page layout">` : ''}
      <div class="gal-imp-titles"><h1>${esc(p.name)}</h1>${p.description ? `<p class="gal-imp-desc">${esc(p.description)}</p>` : ''}
        <div class="wfe-meta">${chipsOf(p)}</div><div class="gal-imp-val">${validationHtml(p.validation, { compact: true })}</div></div></div>
    ${p.importable ? '' : `<div class="error-box gal-refused" role="alert"><b>This package cannot be imported.</b><ul>${p.refusals.map((r) => `<li>${esc(r)}</li>`).join('')}</ul></div>`}
    ${warnHtml(p)}
    <section class="wfe-group" id="gal-sec-steps"><h3>Steps, as the agent will read them</h3><div class="wfe-list">${stepsHtml(p)}</div>
      <p class="wfe-note">In a guided run these steps go into the agent’s instructions word for word${p.question ? `, with the default question “${esc(p.question)}”` : ''}. ${(p.assays || []).includes('flow') ? 'A replay without the model (flow) applies the recipe’s gates instead.' : ''}</p>
      <details class="gal-raw"><summary>The exact text added to the agent’s instructions</summary><pre>${esc(p.instructions)}</pre></details></section>
    ${customHtml(p)}
    <section class="wfe-group" id="gal-sec-val"><h3>Validation</h3><div class="wfe-list"><div class="wfe-row wfe-row-col">${validationHtml(p.validation)}</div></div>
      <p class="wfe-note">${p.validation.length ? 'Records the author gives: the check, the public dataset and the result. They describe what was checked, not your data.' : 'The package gives no validation record: nobody has checked this workflow on data with known answers. Check its results yourself.'}</p></section>
    <section class="wfe-group"><h3>Parameters it would start from</h3><div class="wfe-list">${rowsHtml(params, 'No adjustable parameters.')}</div></section>
    <section class="wfe-group"><h3>Settings it would pin</h3><div class="wfe-list">${rowsHtml(pins, 'It pins no settings: the lab’s own settings apply.')}</div>
      <p class="wfe-note">Pinned settings win over the lab’s defaults in every run of this workflow (you can unpin them on its page after importing).</p></section>
    <section class="wfe-group"><h3>Figure page</h3><div class="wfe-list"><div class="wfe-row"><div class="wfe-label"><span class="wfe-name-s">${fp ? esc(fp.summary || 'The default page') : 'No figure page'}</span>
      <span class="wfe-help">${fp ? 'Analyses run from it start their figures from this page (format, layout, palette, how data are shown). Data marks are never touched.' : 'Analyses start from the lab’s default figure page.'}</span>
      ${fp && (fp.left_out || []).length ? `<ul class="wfe-help">${fp.left_out.map((x) => `<li>Not kept: ${esc(x)}</li>`).join('')}</ul>` : ''}</div></div></div></section>
    ${importEnvironmentHtml(p.environment)}
    <section class="wfe-group"><h3>Compatibility</h3><div class="wfe-list">${[...(p.notes || []).map((n) => `<p class="wfe-row wfe-help">${esc(n)}</p>`),
      `<p class="wfe-row wfe-help">Package format ${esc(p.format_version ?? '?')}${p.made_with_model ? `, steps first written by ${esc(p.made_with_model)}` : ''}</p>`].join('')}</div></section>
    <section class="wfe-group"><h3>Sheet template</h3><div class="wfe-list"><div class="wfe-row wfe-row-col">
      <span class="wfe-help">${p.sheet_columns.length ? `Sample columns: ${esc(p.sheet_columns.join(', '))}` : 'No sample columns.'}</span>
      ${p.sheet_template.trim() ? `<details class="gal-raw"><summary>The template text</summary><pre>${esc(p.sheet_template)}</pre></details>` : '<span class="wfe-help">No template text.</span>'}</div></div></section>
    <form class="gal-imp-bar" id="gal-imp-form" aria-label="Import">
      <label class="wfe-field">Save as<input type="text" name="name" maxlength="80" value="${esc(p.suggested_name)}" ${p.importable ? '' : 'disabled'} aria-label="Name of the new workflow"></label>
      <div class="gal-imp-acts"><a class="btn" href="#/workflows">Cancel</a><button class="btn primary" ${p.importable ? '' : 'disabled'}>${icon('folder-input', 15)}Import as a new workflow</button></div>
      <p class="hint">${p.importable ? 'Nothing runs. The workflow is saved on this computer, flagged “imported — review before first run”; its first run shows these steps.' : 'Nothing was saved.'}</p>
    </form></div>`;
}
document.addEventListener('submit', async (e) => {
  if (e.target.id !== 'gal-imp-form') return;
  e.preventDefault();
  const { api, toast, go, state } = BA();
  const token = document.querySelector('#gal-import')?.dataset.token;
  const btn = e.target.querySelector('.btn.primary');
  if (!token || !btn || btn.disabled) return;
  btn.disabled = true;
  try {
    const r = await api(`/api/packages/${enc(token)}/import`, { method: 'POST', json: { name: e.target.name.value.trim() } });
    delete previews[token];
    if (state) state.workflows = null;
    toast(`Imported “${r.workflow.name}” (${r.provenance}). Review it before its first run.`);
    go(`#/workflows/${enc(r.workflow.slug)}`);
  } catch (err) { btn.disabled = false; toast(String(err.message || err), true); }
});

// ------------------------------------------------------------------ the Community section of the Workflows page
function cardHtml(c) {
  const compat = c.compatible === true ? 'ok' : c.compatible === false ? 'bad' : 'unknown';
  const a = (c.assays || [])[0];
  return `<article class="gal-card" data-gal-card="${esc(c.source)}:${esc(c.id)}">
    ${c.thumbnail ? `<img class="gal-thumb" src="${c.thumbnail}" alt="">` : `<div class="gal-thumb gal-thumb-empty" aria-hidden="true">${icon(assayIcon(a), 28)}</div>`}
    <div class="gal-card-body"><h4>${esc(c.name)}</h4>${c.description ? `<p class="gal-desc">${esc(c.description)}</p>` : ''}
      <div class="gal-facts">${(c.assays || []).map((x) => `<span class="chip">${icon(assayIcon(x), 13)}${esc(assayName(x))}</span>`).join('')}
        <span>${esc(c.author || 'No author given')}</span><span>${esc(c.license || 'no license')}</span>${c.steps ? `<span>${plural(c.steps, 'step')}</span>` : ''}</div>
      <div class="gal-badges">${validationHtml(c.validation, { compact: true })}${c.custom_steps ? `<span class="gal-badge">${icon('code', 13)}${plural(c.custom_steps, 'custom code step')}</span>` : ''}</div>
      <p class="gal-compat ${compat}">${icon(compat === 'ok' ? 'check' : compat === 'bad' ? 'circle-alert' : 'info', 13)}<span>${esc(c.compat || '')}</span></p>
      <div class="gal-card-acts"><button type="button" class="btn small" data-gal-preview="${esc(c.source)}" data-entry="${esc(c.id)}" ${c.compatible === false && !c.remote && /sha256|outside|missing|large/.test(c.compat || '') ? 'disabled' : ''}>${icon('eye', 13)}Preview</button></div></div></article>`;
}
function sourceHtml(s) {
  const head = `<div class="gal-src-head">${icon(s.kind === 'folder' ? 'folder' : 'server', 15)}<b>${esc(s.label)}</b><span class="mono gal-src-loc" title="${esc(s.location)}">${esc(s.location)}</span>
    ${s.kind === 'index' ? `<button type="button" class="btn small" data-gal-fetch="${esc(s.id)}">${icon('download', 13)}${s.fetched ? 'Fetch again' : 'Fetch'}</button>` : ''}</div>`;
  let body;
  if (s.error) body = `<p class="gal-src-msg">${icon('circle-alert', 14)}${esc(s.error)}</p>`;
  else if (s.kind === 'index' && !s.fetched) body = '<p class="gal-src-msg">Not fetched: BioManager Analyst reads a web index only when you press Fetch.</p>';
  else if (!s.packages.length) body = '<p class="gal-src-msg">No packages here.</p>';
  else body = `<div class="gal-cards">${s.packages.map(cardHtml).join('')}</div>`;
  return `<div class="gal-src" data-gal-src="${esc(s.id)}">${head}${body}</div>`;
}
export async function renderCommunity(slot) {
  if (!slot) return;
  const { api } = BA();
  slot.innerHTML = `<section class="gal" id="gal-root" aria-labelledby="gal-title"><div class="gal-head"><h2 id="gal-title">Community</h2>
      <div class="gal-acts"><label class="btn" for="gal-file" tabindex="0" role="button" data-gal-file>${icon('folder-input', 15)}Import a workflow…</label>
        <input type="file" id="gal-file" accept=".bawf" class="sr-only" tabindex="-1">
        <a class="btn" href="#/settings/lab" data-gal-sources>${icon('settings', 15)}Sources…</a></div></div>
    <p class="gal-meta">Workflows other labs share as <span class="mono">.bawf</span> packages. Preview shows what a package would do before anything is saved; importing never runs it.</p>
    <div id="gal-body"><p class="empty">Reading the gallery…</p></div></section>`;
  let g;
  try { g = await api('/api/gallery'); } catch (e) { const b = document.querySelector('#gal-body'); if (b) b.innerHTML = `<div class="error-box">${esc(e.message)}</div>`; return; }
  const b = document.querySelector('#gal-body');
  if (!b) return;
  b.innerHTML = g.sources.length ? g.sources.map(sourceHtml).join('')
    : `<div class="empty"><b>No gallery sources yet</b>Add a folder of packages or the URL of a community index under Settings › Lab › Community gallery. You can still import a .bawf file you were sent.</div>`;
}
document.addEventListener('keydown', (e) => {
  const l = e.target.closest && e.target.closest('[data-gal-file]');
  if (l && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); document.querySelector('#gal-file')?.click(); }
});
document.addEventListener('click', async (e) => {
  const { api, toast, go } = BA();
  const f = e.target.closest && e.target.closest('[data-gal-fetch]');
  if (f) {
    e.preventDefault(); f.disabled = true;
    try { await api('/api/gallery/fetch', { method: 'POST', json: { source: f.dataset.galFetch } }); toast('Index fetched.'); } catch (err) { toast(String(err.message || err), true); }
    return renderCommunity(document.querySelector('#gal-slot'));
  }
  const p = e.target.closest && e.target.closest('[data-gal-preview]');
  if (p) {
    e.preventDefault(); p.disabled = true;
    try {
      const r = await api('/api/gallery/preview', { method: 'POST', json: { source: p.dataset.galPreview, entry: p.dataset.entry } });
      previews[r.token] = r;
      go(`#/import/${enc(r.token)}`);
    } catch (err) { p.disabled = false; toast(String(err.message || err), true); }
  }
});

// ------------------------------------------------------------------ the first run of an imported workflow
// a banner above the analysis with the steps the agent was given; "Reviewed" folds it to one line (per analysis)
export function mountImportedBanner(el, d) {
  if (!el) return;
  const f = d && d.focus && d.focus.imported;
  if (!f) { if (el.innerHTML) el.innerHTML = ''; el.dataset.sig = ''; return; }
  let seen = false;
  try { seen = localStorage.getItem(`ba.imported.${d.id}`) === '1'; } catch { /* private window */ }
  const sig = `${d.id}|${seen}`;
  if (el.dataset.sig === sig) return;
  el.dataset.sig = sig;
  const name = f.slug ? `<a href="#/workflows/${enc(f.slug)}">${esc(f.name)}</a>` : esc(f.name);
  if (seen) {
    el.innerHTML = `<div class="gal-banner folded" role="note">${icon('folder-input', 15)}<span>Imported workflow ${name} (${esc(f.provenance)}).</span><button type="button" class="btn small" data-gal-banner="show">Show its steps</button></div>`;
    return;
  }
  el.innerHTML = `<div class="gal-banner" role="note" aria-labelledby="gal-banner-title"><div class="gal-banner-head">${icon('circle-alert', 18)}<div>
      <b id="gal-banner-title">First run of an imported workflow: review its steps</b>
      <span>${name}, ${esc(f.provenance)}. ${f.steps_pending ? 'It has no steps yet: the agent plans from the sheet.' : 'The agent was given these steps as the lab’s procedure:'}</span></div></div>
    ${f.steps.length ? `<ol class="gal-banner-steps">${f.steps.map((s) => `<li>${esc(s)}</li>`).join('')}</ol>` : ''}
    ${f.custom_steps ? `<p class="gal-banner-note">${icon('code', 13)}${plural(f.custom_steps, 'custom code step')} came with it, not approved: they run only after you approve them on the workflow’s page.</p>` : ''}
    <div class="gal-banner-acts">${f.slug ? `<a class="btn small" href="#/workflows/${enc(f.slug)}">Open the workflow</a>` : ''}<button type="button" class="btn small primary" data-gal-banner="ok">${icon('check', 13)}I’ve reviewed the steps</button></div></div>`;
}
document.addEventListener('click', (e) => {
  const b = e.target.closest && e.target.closest('[data-gal-banner]');
  if (!b) return;
  e.preventDefault();
  const d = BA().state.run;
  if (!d) return;
  try { if (b.dataset.galBanner === 'ok') localStorage.setItem(`ba.imported.${d.id}`, '1'); else localStorage.removeItem(`ba.imported.${d.id}`); } catch { /* private window */ }
  mountImportedBanner(document.querySelector('#run-imported'), d);
});

// ------------------------------------------------------------------ a workflow's provenance (the workflow page and list)
export function importedInfo(wf) {
  const imp = ((wf && wf.source) || {}).imported;
  if (!imp) return null;
  const when = imp.t ? new Date(imp.t * 1000).toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' }) : '';
  return { pending: !!imp.review_pending, text: `imported from ${imp.author || 'an unnamed author'}, ${imp.file || 'a package'}${when ? `, ${when}` : ''}`,
    custom: imp.custom_steps || 0, validation: imp.validation || [], license: imp.license };
}

// ------------------------------------------------------------------ Settings › Lab › Community gallery
export function galleryGroup(row, g) {
  if (!g) return null;
  const rows = (g.sources || []).map((s) => row({ key: `gallery.${s.id}`, label: s.label, search: 'community gallery source folder index url packages',
    help: `${s.kind === 'folder' ? `Folder: ${s.location}${s.online === false ? ', not reachable' : ''}` : `Index URL: ${s.location}, fetched only when you press Fetch`}`,
    value: `<button type="button" class="btn small" data-gsrc-remove="${esc(s.id)}">Remove</button>` }));
  rows.push(row({ key: 'gallery.add', label: 'Add a source', search: 'community gallery add source folder index url',
    help: 'A folder of .bawf packages (with or without an index.json), or the https:// address of an index.json (e.g. the raw file in a public GitHub repository).',
    value: `<form class="st-inline-form gsrc-add" id="gsrc-add"><input type="text" name="loc" class="st-wide" placeholder="/path/to/folder or https://…/index.json" aria-label="Folder or index URL" autocomplete="off" spellcheck="false">
      <input type="text" name="label" placeholder="Label (optional)" aria-label="Label" autocomplete="off"><button class="btn small primary">Add</button></form>` }));
  rows.push(row({ key: 'gallery.repo', label: 'Community repository', search: 'community repository publish submit github',
    help: 'Where Publish… tells you to submit packages (instructions only: nothing is uploaded).',
    value: `<form class="st-inline-form" id="gsrc-repo"><input type="text" name="repo" class="st-wide" value="${esc(g.community_repo || '')}" placeholder="https://github.com/…" aria-label="Community repository"><button class="btn small">Save</button></form>` }));
  return { group: 'Community gallery', rows };
}
async function putSources(sources, repo) {
  const { api } = BA();
  return api('/api/gallery/sources', { method: 'PUT', json: { sources: sources.map((s) => ({ location: s.location, label: s.label || '' })), community_repo: repo } });
}
document.addEventListener('submit', async (e) => {
  if (!['gsrc-add', 'gsrc-repo'].includes(e.target.id)) return;
  e.preventDefault(); e.stopPropagation();
  const { api, toast } = BA();
  try {
    const cur = await api('/api/gallery/sources');
    if (e.target.id === 'gsrc-add') {
      const loc = e.target.loc.value.trim();
      if (!loc) return;
      await putSources([...cur.sources, { location: loc, label: e.target.label.value.trim() }], null);
      toast('Gallery source added.');
    } else {
      await putSources(cur.sources, e.target.repo.value.trim());
      toast('Community repository saved.');
    }
    if (window.BASettings) window.BASettings.render();
  } catch (err) { toast(String(err.message || err), true); }
}, true);
document.addEventListener('click', async (e) => {
  const r = e.target.closest && e.target.closest('[data-gsrc-remove]');
  if (!r) return;
  e.preventDefault();
  const { api, toast } = BA();
  try {
    const cur = await api('/api/gallery/sources');
    await putSources(cur.sources.filter((s) => s.id !== r.dataset.gsrcRemove), null);
    toast('Gallery source removed.');
    if (window.BASettings) window.BASettings.render();
  } catch (err) { toast(String(err.message || err), true); }
});
