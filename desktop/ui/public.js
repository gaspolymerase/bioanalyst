// Public data (web_public.py, connectors/, reproduce.py): search papers and public datasets, bring a dataset into the
// library with its provenance, and reproduce a paper's analysis on its data.
//
//   #/public                the search page (and "Reproduce a paper" by DOI, PMID, PMCID or link)
//   #/public/<db>/<acc>     one record: its files, "Add to library"
//   #/reproduce/<id>        a paper read for reproduction: parameters with the sentences they come from (editable),
//                           methods it names, counts it reports, the data it points to; "Fetch and run"
// Plain ES module; app.js routes here and lends its helpers through window.BA. Only search words and accession
// numbers leave this computer (the server's connectors send nothing else).
import { icon } from './icons.js';

const BA = () => window.BA;
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const enc = encodeURIComponent;
const mb = (n) => (n == null ? '?' : n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : n >= 1e6 ? `${Math.round(n / 1e6)} MB` : n >= 1e3 ? `${Math.round(n / 1e3)} kB` : `${n} B`);
const GROUPS = [['all', 'All'], ['papers', 'Papers'], ['scrna', 'Single-cell'], ['files', 'Files (flow, plates, blots, images)'], ['images', 'Image archives']];
const GROUP_DBS = { papers: ['europepmc', 'pubmed'], scrna: ['cellxgene', 'geo', 'arrayexpress', 'scea', 'hca'],
  files: ['zenodo', 'figshare', 'flowrepository', 'pride'], images: ['idr', 'bioimage'] };
const P = { dbs: null, q: '', group: 'all', results: null, busy: false, enabled: true, dossier: {}, task: {}, choice: {} };

async function poll(tid, onProgress, every = 700) {
  for (;;) {
    const t = await BA().api(`/api/tasks/${enc(tid)}`);
    if (onProgress) onProgress(t);
    if (t.status !== 'running') return t;
    await new Promise((r) => setTimeout(r, every));
  }
}
async function databases() {
  if (!P.dbs) { const r = await BA().api('/api/public/databases'); P.dbs = r.databases; P.enabled = r.enabled; P.sends = r.sends; }
  return P.dbs;
}
const label = (db) => ((P.dbs || []).find((d) => d.name === db) || { label: db }).label;

// ------------------------------------------------------------------ the search page
export async function renderPublic(route) {
  const { main } = BA();
  const el = main();
  el.innerHTML = '<div class="page pub"><p class="empty">Loading the databases…</p></div>';
  try { await databases(); } catch (e) { el.innerHTML = `<div class="page pub"><div class="error-box">${esc(e.message)}</div></div>`; return; }
  if (route && route.db && route.acc) return renderRecord(route.db, route.acc);
  el.innerHTML = `<div class="page pub">
    <header class="pub-head"><div><h1>Public data</h1>
      <p class="hint">Find papers and public datasets, bring a dataset into your library with where it came from, or reproduce a paper's analysis on its own data. ${esc(P.sends || '')}.</p></div>
      <label class="switch pub-switch"><input type="checkbox" id="pub-enabled" ${P.enabled ? 'checked' : ''}> Public databases</label></header>
    ${P.enabled ? '' : '<div class="callout"><span class="bang">!</span><span class="grow">Public databases are switched off on this computer: nothing is searched or fetched.</span></div>'}
    <section class="pub-card pub-repro"><div class="pub-card-h">${icon('file-text', 18)}<b>Reproduce a paper</b></div>
      <p class="hint">Give a DOI, PubMed ID, PMC ID or a link. BioManager Analyst reads the open-access methods for the analysis parameters (each with the sentence it comes from, for you to check), finds the data the paper points to, runs the analysis with those parameters and compares the result with the paper's.</p>
      <form id="pub-repro-form" class="pub-row"><input name="paper" type="text" placeholder="e.g. 10.1038/s41586-022-05060-x" aria-label="Paper DOI, PMID, PMCID or link" required>
        <button class="btn primary">Read the paper</button></form></section>
    <section class="pub-card"><div class="pub-card-h">${icon('search', 18)}<b>Search</b></div>
      <form id="pub-search" class="pub-row"><input name="q" type="search" value="${esc(P.q)}" placeholder="e.g. heart myocardial infarction snRNA, or GSE96583" aria-label="Search public databases" required>
        <button class="btn">Search</button></form>
      <div class="seg small pub-groups" role="group" aria-label="What to search">${GROUPS.map(([k, l]) => `<button type="button" data-pubgroup="${k}" class="${P.group === k ? 'on' : ''}">${esc(l)}</button>`).join('')}</div>
      <div id="pub-results" class="pub-results">${P.results ? resultsHtml(P.results) : ''}</div></section>
    <details class="pub-dbs"><summary>${(P.dbs || []).length} databases</summary><ul>${(P.dbs || []).map((d) => `<li><b>${esc(d.label)}</b> <span class="hint">${esc(d.kinds.join(', '))}${d.assays.length ? `, ${esc(d.assays.join(', '))}` : ''}${d.can_search ? '' : ', look up by accession'}</span></li>`).join('')}</ul></details>
  </div>`;
}
function resultsHtml(res) {
  const groups = Object.entries(res.results || {});
  if (!groups.length) return '<p class="hint">Nothing searched.</p>';
  return groups.map(([db, r]) => `<div class="pub-group"><div class="pub-group-h"><b>${esc(label(db))}</b>
      <span class="hint">${r.error ? esc(r.error) : `${r.total != null ? `${Number(r.total).toLocaleString()} found` : `${r.hits.length} shown`}`}</span></div>
    ${(r.hits || []).map((h) => `<a class="pub-hit" href="#/${h.kind === 'paper' ? `reproduce/${enc(h.doi || h.pmcid || h.pmid || h.accession)}` : `public/${enc(h.db)}/${enc(h.accession)}`}">
      <span class="pub-hit-t">${esc(h.title || h.accession)}</span>
      <span class="pub-hit-m">${esc(h.accession)}${h.journal ? `, ${esc(h.journal)}` : ''}${h.date ? `, ${esc(String(h.date).slice(0, 10))}` : ''}${h.extra && h.extra.cells ? `, ${Number(h.extra.cells).toLocaleString()} cells` : ''}${h.size ? `, ${mb(h.size)}` : ''}${h.kind === 'paper' ? (h.extra && h.extra.open_access ? ', open access' : '') : ''}</span>
      ${h.kind === 'paper' ? '<span class="pub-hit-go">Reproduce</span>' : ''}</a>`).join('')}</div>`).join('');
}

// ------------------------------------------------------------------ one record
async function renderRecord(db, acc) {
  const { main, api } = BA();
  const el = main();
  el.innerHTML = `<div class="page pub"><p class="empty">Reading ${esc(label(db))} ${esc(acc)}…</p></div>`;
  let r;
  try { r = await api(`/api/public/record?db=${enc(db)}&acc=${enc(acc)}`); } catch (e) { el.innerHTML = `<div class="page pub"><a href="#/public" class="back">Back to Public data</a><div class="error-box">${esc(e.message)}</div></div>`; return; }
  P.record = r;
  const total = (r.files || []).reduce((a, f) => a + (f.size || 0), 0);
  el.innerHTML = `<div class="page pub"><a href="#/public" class="back">Back to Public data</a>
    <header class="pub-head"><div><div class="pub-kicker">${esc(label(db))}, ${esc(r.accession)}</div><h1>${esc(r.title || r.accession)}</h1>
      <p class="hint">${[r.journal, r.date, r.authors, r.license ? `licence ${r.license}` : null, r.organism].filter(Boolean).map(esc).join(', ')}
        ${r.url ? `<a href="${esc(r.url)}" target="_blank" rel="noopener">${icon('external-link', 13)} open in ${esc(label(db))}</a>` : ''}</p></div></header>
    ${r.description ? `<p class="pub-desc">${esc(r.description)}</p>` : ''}
    ${r.doi ? `<p><a class="btn small" href="#/reproduce/${enc(r.doi)}">${icon('file-text', 14)}Reproduce the paper (doi:${esc(r.doi)})</a></p>` : ''}
    ${r.access !== 'open' ? `<div class="callout"><span class="bang">!</span><span class="grow">${esc(r.access)} access: BioManager Analyst cannot fetch these files; request them from the database.</span></div>` : ''}
    <section class="pub-card"><div class="pub-card-h">${icon('folder', 18)}<b>Files</b> <span class="hint">${(r.files || []).length}, ${mb(total)}</span></div>
      ${(r.files || []).length ? `<table class="review-table pub-files"><thead><tr><th><input type="checkbox" id="pub-all" checked aria-label="all files"></th><th>File</th><th>Size</th><th>Fits</th><th></th></tr></thead><tbody>
        ${r.files.map((f, i) => `<tr><td><input type="checkbox" class="pub-f" value="${esc(f.dataset_id || f.name)}" data-size="${f.size || 0}" checked></td><td class="mono">${esc(f.name)}</td><td>${mb(f.size)}</td><td>${esc(f.assay || '')}</td><td class="hint">${esc(f.note || '')}</td></tr>`).join('')}</tbody></table>
        <div class="pub-row"><button class="btn primary" data-pub="fetch">Add to library</button><span class="hint" id="pub-fetch-status"></span></div>` : '<p class="hint">No downloadable files are listed.</p>'}</section></div>`;
}

// ------------------------------------------------------------------ reproduce a paper
export async function renderReproduce(id) {
  const { main, api } = BA();
  const el = main();
  try { await databases(); } catch { /* the page says it below */ }
  const D = P.dossier[id];
  if (!D) {
    el.innerHTML = `<div class="page pub"><a href="#/public" class="back">Back to Public data</a><div class="pub-reading"><p class="empty">Reading the paper (${esc(id)}): its open-access methods, the data it points to, CELLxGENE collections with its DOI…</p></div></div>`;
    try {
      const t0 = await api('/api/reproduce/dossier', { method: 'POST', json: { id } });
      const t = await poll(t0.id);
      if (t.status !== 'done') throw new Error(t.error || 'could not read the paper');
      P.dossier[id] = t.result; P.task[id] = t0.id;
    } catch (e) { el.innerHTML = `<div class="page pub"><a href="#/public" class="back">Back to Public data</a><div class="error-box">${esc(e.message)}</div></div>`; return; }
    if (BA().state.route.view !== 'reproduce') return;
  }
  drawReproduce(id);
}
function drawReproduce(id) {
  const D = P.dossier[id], p = D.paper, el = BA().main();
  const ch = P.choice[id] || (P.choice[id] = { params: {}, ds: null, files: null, mode: 'pipeline' });
  const usable = (D.datasets || []).filter((x) => !x.error && x.access !== 'controlled' && (x.fits || []).includes('scrna'));
  if (!ch.ds && usable.length) ch.ds = `${usable[0].db}:${usable[0].accession}`;
  const ds = (D.datasets || []).find((x) => `${x.db}:${x.accession}` === ch.ds);
  const h5 = ds ? (ds.files || []).filter((f) => f.assay === 'scrna') : [];
  if (ds && !ch.files && h5.length) { const small = [...h5].sort((a, b) => (a.size || 9e12) - (b.size || 9e12)); ch.files = [small[0].dataset_id || small[0].name]; }
  const chosen = h5.filter((f) => (ch.files || []).includes(f.dataset_id || f.name));
  const bytes = chosen.reduce((a, f) => a + (f.size || 0), 0);
  el.innerHTML = `<div class="page pub repro"><a href="#/public" class="back">Back to Public data</a>
    <header class="pub-head"><div><div class="pub-kicker">Reproduce a paper</div><h1>${esc(p.title)}</h1>
      <p class="hint">${[p.authors, p.journal, String(p.date || '').slice(0, 10)].filter(Boolean).map(esc).join(', ')}${p.doi ? `, doi:${esc(p.doi)}` : ''},
        ${D.full_text ? `${icon('check', 13)} open-access full text read` : 'abstract only (not open access)'}${p.url ? `, <a href="${esc(p.url)}" target="_blank" rel="noopener">${icon('external-link', 13)} Europe PMC</a>` : ''}</p></div></header>
    ${(D.notes || []).map((n) => `<div class="callout"><span class="bang">!</span><span class="grow">${esc(n)}</span></div>`).join('')}
    ${D.assay && D.assay !== 'scrna' ? `<div class="callout"><span class="bang">!</span><span class="grow">This looks like a ${esc(D.assay)} study: reading its methods is implemented for single-cell RNA-seq. Its data are listed below to fetch and analyze by hand.</span></div>` : ''}
    <section class="pub-card"><div class="pub-card-h">${icon('sliders-horizontal', 18)}<b>Parameters from the methods</b> <span class="hint">check each against its sentence; edit or remove a value before running</span></div>
      ${(D.parameters || []).length ? `<table class="review-table pub-params"><thead><tr><th>Parameter</th><th>Value</th><th>The paper says</th></tr></thead><tbody>
        ${D.parameters.map((q) => { const v = q.key in ch.params ? ch.params[q.key] : q.value; return `<tr class="${q.key in ch.params ? 'edited' : ''}"><td>${esc(q.label)}</td>
          <td>${typeof q.value === 'boolean' ? `<select data-param="${esc(q.key)}"><option value="true" ${v === true ? 'selected' : ''}>yes</option><option value="false" ${v === false ? 'selected' : ''}>no</option><option value="" ${v === null ? 'selected' : ''}>leave out</option></select>`
            : `<input type="number" step="any" data-param="${esc(q.key)}" value="${v === null ? '' : esc(v)}" placeholder="leave out">`}
            ${(q.others || []).length ? `<div class="hint">also: ${esc(q.others.join(', '))}</div>` : ''}</td>
          <td><q>${esc(q.quote)}</q><div class="hint">${esc(q.section || '')}</div></td></tr>`; }).join('')}</tbody></table>`
        : '<p class="hint">No parameters were read (no open methods, or none stated). The analysis uses BioManager Analyst\'s defaults unless you set them in Settings.</p>'}
      ${(D.methods || []).length ? `<div class="pub-methods">${D.methods.filter((m) => m.what !== 'software').map((m) => `<span class="pub-chip ${m.supported === false ? 'differs' : 'same'}" title="${esc(m.quote)}">${m.supported === false ? '≠' : icon('check', 12)} ${esc(m.what)}: ${esc(m.value)}${m.supported === false ? ` — ${esc(m.note)}` : ''}</span>`).join('')}</div>` : ''}</section>
    <section class="pub-card"><div class="pub-card-h">${icon('folder', 18)}<b>Data the paper points to</b></div>
      ${(D.datasets || []).length ? `<div class="pub-dslist">${D.datasets.map((x) => `<label class="pub-ds ${x.error || x.access === 'controlled' ? 'off' : ''}"><input type="radio" name="pub-ds" value="${esc(`${x.db}:${x.accession}`)}" ${`${x.db}:${x.accession}` === ch.ds ? 'checked' : ''} ${x.error || x.access === 'controlled' ? 'disabled' : ''}>
          <span><b>${esc(label(x.db))}</b> ${esc(x.accession)} — ${esc(x.title || x.error || '')}<span class="hint"> ${esc([x.n_files != null ? `${x.n_files} files` : '', (x.fits || []).join(', '), x.access === 'controlled' ? 'controlled access' : ''].filter(Boolean).join(', '))}</span></span></label>`).join('')}</div>`
        : '<p class="hint">The paper names no dataset BioManager Analyst can reach. Search for its data by accession on the Public data page.</p>'}
      ${h5.length ? `<div class="fb-label">Files to analyze</div><table class="review-table pub-files"><tbody>${h5.map((f) => `<tr><td><input type="checkbox" class="pub-h5" value="${esc(f.dataset_id || f.name)}" ${(ch.files || []).includes(f.dataset_id || f.name) ? 'checked' : ''}></td><td>${esc(f.name.replace(/__[0-9a-f]{8}\.h5ad$/, ''))}</td><td>${mb(f.size)}</td><td class="hint">${esc(f.note || '')}</td></tr>`).join('')}</tbody></table>` : ''}</section>
    ${(D.claims || []).length ? `<details class="pub-card"><summary><b>Counts the paper states</b> <span class="hint">(${D.claims.length}; compared with the run where this dataset can show them)</span></summary>
      <ul class="pub-claims">${D.claims.slice(0, 30).map((c) => `<li><b>${Number(c.value).toLocaleString()} ${esc(c.what)}</b>${c.after_qc ? ' (after QC)' : ''} — <q>${esc(c.quote.slice(0, 220))}</q></li>`).join('')}</ul></details>` : ''}
    <section class="pub-card pub-run"><div class="pub-card-h">${icon('route', 18)}<b>Run</b></div>
      <div class="seg small" role="group" aria-label="How to run"><button type="button" data-mode="pipeline" class="${ch.mode === 'pipeline' ? 'on' : ''}">Paper pipeline (no model)</button><button type="button" data-mode="agent" class="${ch.mode === 'agent' ? 'on' : ''}">Agent (local model)</button></div>
      <p class="hint">${ch.mode === 'pipeline' ? 'The analysis steps with the paper\'s parameters, in order, without a model; the cell types come from BioManager Analyst\'s marker reference.' : 'The local model runs the analysis with the parameters pinned and the paper\'s methods in its instructions; it can stop to ask you.'}
        Then the result is compared with the paper (parameters, the authors' cell types, counts) in the run's Results.</p>
      <div class="pub-row"><button class="btn primary" data-pub="run" ${chosen.length ? '' : 'disabled'}>Fetch ${chosen.length ? mb(bytes) : 'the data'} and run</button><span class="hint" id="pub-run-status"></span></div></section></div>`;
}

// ------------------------------------------------------------------ the reproduction card in a run's Results
const REPRO = new Map();      // run id -> its comparison, or null when the run is not a reproduction
export async function reproductionCard(host, runId) {
  const { api } = BA();
  if (host.querySelector('.repro-card')) return;
  if (!REPRO.has(runId)) {
    try { REPRO.set(runId, await api(`/api/runs/${enc(runId)}/reproduction`)); } catch { REPRO.set(runId, null); }
  }
  const r = REPRO.get(runId);
  if (!host.isConnected || !r || r.error || host.querySelector('.repro-card')) return;
  const lab = (r.targets || []).find((t) => t.what === 'author_labels');
  const diff = (r.parameters || []).filter((q) => !q.same);
  const el = document.createElement('section');
  el.className = 'pub-card repro-card';
  el.innerHTML = `<div class="pub-card-h">${icon('file-text', 18)}<b>Reproduction of ${esc((r.paper || {}).title || 'the paper')}</b></div>
    <p class="hint">${esc((r.paper || {}).journal || '')} ${esc(String((r.paper || {}).date || '').slice(0, 4))}, ${esc(r.dataset.label)} ${esc(r.dataset.accession)}, ${(r.parameters || []).length} parameters from the paper, ${diff.length ? `${diff.length} differ` : 'all used as stated'}${(r.methods_differ || []).length ? `, ${r.methods_differ.length} methods done differently` : ''}</p>
    ${lab ? `<div class="repro-head"><div class="repro-num"><span>${lab.ari}</span><small>ARI with the authors' labels (${esc(lab.verdict)})</small></div>
      <div class="repro-num"><span>${lab.purity_pct}%</span><small>of cells in a label that is mostly their own published type</small></div>
      <div class="repro-num"><span>${lab.n_reproduced_types} / ${lab.n_published_types}</span><small>types found / published</small></div></div>
      <table class="review-table"><thead><tr><th>Published type</th><th>% published</th><th>% reproduced</th><th>Its cells were called</th></tr></thead><tbody>
        ${lab.types.map((x) => `<tr><td>${esc(x.type)}</td><td>${x.published_pct}</td><td class="${Math.abs(x.reproduced_pct - x.published_pct) > Math.max(2, x.published_pct * 0.25) ? 'chg' : ''}">${x.reproduced_pct}</td><td class="hint">${esc(x.called.map((c) => `${c.label} ${c.pct_of_type}%`).join(', '))}</td></tr>`).join('')}</tbody></table>` : ''}
    <details><summary>Parameters, methods and counts</summary>
      <table class="review-table"><tbody>${(r.parameters || []).map((q) => `<tr><td>${esc(q.label)}</td><td>${esc(q.paper)}</td><td>${esc(q.used ?? 'n/a')}</td><td>${q.same ? 'same' : '<b>differs</b>'}</td><td class="hint"><q>${esc(q.quote.slice(0, 180))}</q></td></tr>`).join('')}</tbody></table>
      ${(r.methods_differ || []).map((m) => `<p class="hint">≠ ${esc(m.value)}: ${esc(m.note)}</p>`).join('')}
      <p class="hint">REPRODUCTION.md in the run folder has the whole comparison.</p></details>`;
  host.prepend(el);
}

// ------------------------------------------------------------------ events
document.addEventListener('submit', async (e) => {
  const fid = e.target.getAttribute && e.target.getAttribute('id');
  if (fid === 'pub-repro-form') {
    e.preventDefault();
    const v = e.target.elements.paper.value.trim();
    if (v) BA().go(`#/reproduce/${enc(v)}`);
  }
  if (fid === 'pub-search') {
    e.preventDefault();
    P.q = e.target.q.value.trim();
    if (!P.q) return;
    const box = document.querySelector('#pub-results');
    box.innerHTML = '<p class="empty">Searching…</p>';
    const dbs = P.group === 'all' ? '' : (GROUP_DBS[P.group] || []).filter((d) => (P.dbs || []).some((x) => x.name === d && x.can_search)).join(',');
    try { P.results = await BA().api(`/api/public/search?q=${enc(P.q)}${dbs ? `&db=${enc(dbs)}` : ''}&n=6`); box.innerHTML = resultsHtml(P.results); }
    catch (err) { box.innerHTML = `<div class="error-box">${esc(err.message)}</div>`; }
  }
}, true);
document.addEventListener('click', async (e) => {
  const t = e.target.closest && e.target.closest('[data-pubgroup],[data-pub],[data-mode]');
  if (!t || !t.closest('.pub')) return;
  const route = BA().state.route;
  if (t.dataset.pubgroup) { P.group = t.dataset.pubgroup; document.querySelectorAll('[data-pubgroup]').forEach((b) => b.classList.toggle('on', b === t)); return; }
  if (t.dataset.mode) { P.choice[route.id].mode = t.dataset.mode; return drawReproduce(route.id); }
  if (t.dataset.pub === 'fetch') {
    const files = [...document.querySelectorAll('.pub-f:checked')].map((x) => x.value);
    const st = document.querySelector('#pub-fetch-status');
    t.disabled = true;
    try {
      const r = P.record;
      const t0 = await BA().api('/api/public/fetch', { method: 'POST', json: { db: r.db, accession: r.accession, files } });
      const done = await poll(t0.id, (x) => { if (x.progress && st) st.textContent = `${x.progress.file || ''} ${mb(x.progress.bytes)}${x.progress.total ? ` of ${mb(x.progress.total)}` : ''}`; });
      if (done.status !== 'done') throw new Error(done.error || 'the download failed');
      st.innerHTML = `In the library: <span class="mono">${esc(done.result.folder)}</span>${done.result.experiment ? `, <a href="#/exp/${enc(done.result.experiment)}">open the experiment</a>` : ''}`;
      BA().toast('Added to the library (Public data), with SOURCE.json.');
    } catch (err) { st.textContent = err.message; t.disabled = false; }
  }
  if (t.dataset.pub === 'run') {
    const id = route.id, ch = P.choice[id], [db, ...rest] = ch.ds.split(':');
    const st = document.querySelector('#pub-run-status');
    t.disabled = true;
    try {
      const t0 = await BA().api('/api/reproduce/start', { method: 'POST', json: { task: P.task[id], db, accession: rest.join(':'), files: ch.files, params: ch.params, mode: ch.mode } });
      const done = await poll(t0.id, (x) => { if (st) st.textContent = x.progress ? `Fetching ${x.progress.file || ''}: ${mb(x.progress.bytes)}${x.progress.total ? ` of ${mb(x.progress.total)}` : ''}` : 'Fetching the data…'; });
      if (done.status !== 'done') throw new Error(done.error || 'could not start');
      BA().toast('The reproduction is running.');
      await BA().loadRuns?.();
      BA().go(`#/run/${enc(done.result.run)}`);
    } catch (err) { if (st) st.textContent = err.message; t.disabled = false; }
  }
});
document.addEventListener('change', async (e) => {
  const t = e.target;
  if (t.id === 'pub-enabled') {
    try { const r = await BA().api('/api/public/settings', { method: 'PUT', json: { enabled: t.checked } }); P.enabled = r.enabled; P.dbs = null; renderPublic(); }
    catch (err) { BA().toast(err.message, true); }
    return;
  }
  if (t.id === 'pub-all') { document.querySelectorAll('.pub-f').forEach((x) => { x.checked = t.checked; }); return; }
  const route = BA().state.route;
  if (route.view !== 'reproduce') return;
  const ch = P.choice[route.id];
  if (t.name === 'pub-ds') { ch.ds = t.value; ch.files = null; return drawReproduce(route.id); }
  if (t.classList.contains('pub-h5')) { ch.files = [...document.querySelectorAll('.pub-h5:checked')].map((x) => x.value); return drawReproduce(route.id); }
  if (t.dataset.param) {
    const q = (P.dossier[route.id].parameters || []).find((x) => x.key === t.dataset.param);
    const v = t.tagName === 'SELECT' ? (t.value === '' ? null : t.value === 'true') : (t.value === '' ? null : Number(t.value));
    if (v === q.value) delete ch.params[q.key]; else ch.params[q.key] = v;
    t.closest('tr').classList.toggle('edited', q.key in ch.params);
  }
});
