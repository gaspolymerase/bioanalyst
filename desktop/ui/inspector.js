// The inspector (where a cited number came from) and the Conflicts page.
// Split out of app.js (the shell): it shares the shell's state and helpers through app.js's exports.
import { $, api, fileUrl, fmtValue, loadRuns, main, showHome, state, when } from './app.js';
import { customProvenanceHtml } from './customstep.js';
import { esc } from './lib/dom.js';
import { needsCount } from './home.js';
import { pageHead } from './lib/toolbar.js';   // the page toolbar: title, line, actions, one primary (P2.5)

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

// ------------------------------------------------------------------ conflicts
async function renderConflicts() {
  main().innerHTML = `<div class="page">${pageHead({ title: 'Conflicts across experiments',
      sub: 'The same contrast going opposite ways, or the same subject measured very differently, in two experiments.' })}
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
  if (el) { el.hidden = !n; el.textContent = n; }
  paintHomeCount();
  if (['home', ''].includes(state.route.view) && state.tree) showHome();
}
// the number beside Home: analyses that wait for the scientist, and conflicts to look at
function paintHomeCount() {
  const el = $('#home-count');
  if (!el) return;
  const n = needsCount(state.tree);
  el.hidden = !n; el.textContent = n;
}

export { closeInspector, openCite, paintHomeCount, renderConflicts, updateConflictCount };
