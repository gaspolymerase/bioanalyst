// The full-page History of an analysis.
// Split out of app.js (the shell): it shares the shell's state and helpers through app.js's exports.
import { $, DESKTOP, LOCAL, api, fileUrl, fullWhen, main, state, statusMark, statusOf, toast } from './app.js';
import { STAGE_NAMES, turnRow } from './runcomposer.js';
import { aurl, loadRun } from './runpage.js';
import { esc } from './lib/dom.js';
import { icon } from './icons.js';
import { outputListHtml } from './outputs.js';
import { pageHead } from './lib/toolbar.js';   // the page toolbar: title, line, actions, one primary (P2.5)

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
  main().innerHTML = `<div class="page history-page">${pageHead({ title: `History of ${V.name || 'the analysis'}`, back: { href: back, label: 'Back to the analysis' },
      sub: 'Every question and change, and every version. Undo moves the current version back; nothing is ever deleted, and any version can be restored.' })}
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
    ? `${LOCAL() ? '<button class="btn" data-act="open-folder">Open run folder</button>' : ''}<button class="btn" data-act="export">Export run as .zip…</button>${hasRepro ? '<button class="btn" data-act="save-repro">Save reproduce.py…</button>' : ''}`
    : `<a class="btn" href="${state.api}/api/runs/${encodeURIComponent(d.id)}/archive">Download run (.zip)</a>${hasRepro ? `<a class="btn" href="${esc(fileUrl(d.id, 'reproduce.py'))}" download>Download reproduce.py</a>` : ''}`;
  const desc = { 'report.md': 'the report, citations rendered', 'reproduce.py': 'replays the analysis without the model', 'recipe.json': 'the recorded steps reproduce.py replays',
    'artifacts.json': 'every stored value with its provenance', 'findings.json': 'data-quality findings', 'trajectory.jsonl': 'every model turn and tool call',
    'meta.json': 'run summary', 'sheet.md': 'the experiment sheet as read', 'critic.json': 'reviewer notes', 'job.json': 'status kept by the app',
    'environment.json': 'the environment it ran in: uv.lock, package versions, backends, how to rebuild it',
    'environment_confirmed.json': 'replays you confirmed in a changed environment' };
  // the files in four groups (outputs.js); the export zip uses the same folders, the run folder stays as it is
  // the desktop app opens a file with its program; with the server on a lab server, it saves a copy here (remote.rs)
  const link = (f) => (DESKTOP ? `<a href="#" data-open-file="${esc(f)}"${LOCAL() ? '' : ' title="Save a copy on this computer"'}>${esc(f)}</a>` : `<a href="${esc(fileUrl(d.id, f))}" target="_blank" rel="noopener">${esc(f)}</a>`);
  return `<div class="file-actions">${acts}</div><p class="path">${esc(d.path)}</p>
    ${hasRepro ? '<p class="hint">Run <code>python reproduce.py DATA_DIR OUT_DIR</code> to recompute every number without the model.</p>' : ''}
    ${outputListHtml([...d.files, ...(d.figures || [])], { link, icon, where, defaultOpen,
      describe: (f) => desc[f] || (f.endsWith('.csv') ? 'requested output' : '') })}`;
}

// the page's handlers and hooks of this part, installed by app.js where they always were (same order)
function installRunhistory() {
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
}

export { figId, installRunhistory, renderHistoryPage, renderQuestion, sendAnswer, tabFigures, tabFiles, tabFindings, tabReport, tabSteps };
