// The notebook: an analysis as Python cells, like Jupyter. A single-cell analysis opens with its recorded steps, one
// cell each with the values it used (they redo it exactly), then its cells as `adata` and plots to start from; the
// scientist edits and runs cells (Shift-Enter) in a kernel that keeps its variables (kernel.py), adds their own, and
// sends labels back (Use labels: each cluster takes its cells' majority label, as a new version, or the annotate step
// changes in an analysis built by hand). Saved as <run>/notebooks/analysis.ipynb, which opens in Jupyter. Routes:
// web_notebook.py. Opened from any single-cell step of the bench ("Open as code"). Plain ES module, no inline styles.
import { icon } from './icons.js';
import { withEnvConfirm } from './environment.js';
import { bench as B, stepActions } from './bench.js';
import { editorOf } from './editor.js';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
let N = null;

stepActions.push({
  test: (s) => /^scrna_/.test(s.op || ''),
  html: () => `<button type="button" class="btn small" data-nb="open">${icon('code', 14)}Open as code</button>`,
});

export async function openNotebook(ctx, run) {
  closeNotebook();
  N = { ctx, run, cells: [], kernel: { alive: false, count: 0 }, title: '', saveTimer: null, running: null, queue: [] };
  document.body.insertAdjacentHTML('beforeend', '<div class="adj-sheet gw nb-sheet" id="nb-sheet" role="dialog" aria-modal="true" aria-label="Notebook"><p class="empty">Opening the notebook…</p></div>');
  try {
    const got = await ctx.api(`/api/runs/${encodeURIComponent(run)}/notebook`);
    if (!N) return;
    Object.assign(N, { cells: got.cells.map((c) => ({ outputs: [], ...c })), kernel: got.kernel, title: got.title, scrna: got.scrna, saved: got.saved });
    render();
  } catch (e) { const el = document.querySelector('#nb-sheet'); if (el) el.innerHTML = `<div class="error-box">${esc(e.message || e)}</div>`; }
}
export function closeNotebook() {
  if (N && N.saveTimer) { clearTimeout(N.saveTimer); save(); }
  document.querySelector('#nb-sheet')?.remove(); document.querySelector('#nb-labels')?.remove(); N = null;
}

// ------------------------------------------------------------------ markdown (escaped first, then a few marks)
function md(src) {
  const parts = String(src || '').split(/```[a-z]*\n?/);
  return parts.map((p, i) => {
    if (i % 2) return `<pre class="nb-pre">${esc(p.replace(/\n$/, ''))}</pre>`;
    return esc(p).split(/\n{2,}/).map((blk) => {
      const b = blk.trim();
      if (!b) return '';
      const inline = (t) => t.replace(/`([^`]+)`/g, '<code>$1</code>').replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>').replace(/\*([^*]+)\*/g, '<i>$1</i>');
      const h = /^(#{1,3}) (.*)$/.exec(b);
      if (h) return `<h${h[1].length + 1}>${inline(h[2])}</h${h[1].length + 1}>`;
      if (/^- /m.test(b) && b.split('\n').every((l) => /^- /.test(l))) return `<ul>${b.split('\n').map((l) => `<li>${inline(l.slice(2))}</li>`).join('')}</ul>`;
      return `<p>${inline(b).replace(/\n/g, '<br>')}</p>`;
    }).join('');
  }).join('');
}

// ------------------------------------------------------------------ layout
function kernelWords() {
  if (N.running) return 'running…';
  return N.kernel.alive ? `ready · ${N.kernel.count} run${N.kernel.count === 1 ? '' : 's'}` : 'not started (runs with the first cell)';
}
function render() {
  const el = document.querySelector('#nb-sheet');
  if (!el || !N) return;
  el.innerHTML = `<div class="gw-head"><div class="adj-title"><span class="fb-kicker">Notebook</span><b>${esc(N.title || 'Analysis')}</b>
      <span class="hint nb-kernel" id="nb-kernel">Python · ${esc(kernelWords())}</span></div>
      <div class="gw-head-acts">
        <button type="button" class="btn small" data-nb="run-all">${icon('play', 13)}Run all</button>
        <button type="button" class="btn small" data-nb="stop" ${N.running ? '' : 'disabled'}>${icon('circle-stop', 13)}Stop</button>
        <button type="button" class="btn small" data-nb="restart">${icon('rotate-ccw', 13)}Restart</button>
        ${N.scrna ? `<button type="button" class="btn small primary" data-nb="labels">${icon('tag', 13)}Use labels…</button>` : ''}
        <a class="btn small" href="/api/runs/${encodeURIComponent(N.run)}/notebook.ipynb" data-nb="download" download>${icon('download', 13)}.ipynb</a>
        <button type="button" class="icon-btn" data-nb="close" aria-label="Close the notebook">${icon('x', 18)}</button></div></div>
    <div class="nb-body"><div class="nb-cells">${N.cells.map(cellHtml).join('')}
      <div class="nb-add"><button type="button" class="btn quiet small" data-nb="add" data-type="code">${icon('plus', 13)}Code</button><button type="button" class="btn quiet small" data-nb="add" data-type="markdown">${icon('plus', 13)}Text</button></div></div></div>`;
}
function cellHtml(c, i) {
  const tools = `<div class="nb-tools">
      ${c.type === 'code' ? `<button type="button" class="icon-btn small" data-nb="run" aria-label="Run this cell">${icon('play', 13)}</button>` : `<button type="button" class="icon-btn small" data-nb="edit-md" aria-label="Edit this text">${icon('pencil', 13)}</button>`}
      <button type="button" class="icon-btn small" data-nb="up" aria-label="Move up" ${i ? '' : 'disabled'}>${icon('chevron-up', 13)}</button>
      <button type="button" class="icon-btn small" data-nb="down" aria-label="Move down" ${i < N.cells.length - 1 ? '' : 'disabled'}>${icon('chevron-down', 13)}</button>
      <button type="button" class="icon-btn small" data-nb="insert" aria-label="Add a code cell below">${icon('plus', 13)}</button>
      <button type="button" class="icon-btn small" data-nb="delete" aria-label="Delete this cell">${icon('trash-2', 13)}</button></div>`;
  if (c.type === 'markdown') {
    return `<section class="nb-cell nb-md" data-cid="${esc(c.id)}">${tools}${c.editing
      ? `<textarea class="nb-md-src" data-nb-md="${esc(c.id)}" rows="${Math.max(3, String(c.source || '').split('\n').length + 1)}" aria-label="Text cell">${esc(c.source)}</textarea><button type="button" class="btn small" data-nb="md-done">Done</button>`
      : `<div class="nb-md-view" data-nb="edit-md">${md(c.source) || '<p class="hint">Empty text cell</p>'}</div>`}</section>`;
  }
  const last = (c.outputs || [])[c.outputs.length - 1];
  return `<section class="nb-cell nb-code ${N.running === c.id ? 'nb-running' : ''}" data-cid="${esc(c.id)}">${tools}
    <div class="nb-row"><span class="nb-count" aria-hidden="true">[${N.running === c.id ? '*' : last && last.count ? last.count : ' '}]</span>
      <div class="nb-editor"><div class="code-host" data-code-src="nb-src-${esc(c.id)}" aria-label="Code cell ${i + 1}"></div><textarea id="nb-src-${esc(c.id)}" data-nb-src="${esc(c.id)}" hidden>${esc(c.source)}</textarea></div></div>
    <div class="nb-out" data-nb-out="${esc(c.id)}">${outputsHtml(c)}</div></section>`;
}
function outputsHtml(c) {
  return (c.outputs || []).map((o) => `${o.stdout ? `<pre class="nb-stream">${esc(o.stdout)}</pre>` : ''}${o.stderr ? `<pre class="nb-stream nb-err-stream">${esc(o.stderr)}</pre>` : ''}
    ${o.result ? (o.result.kind === 'table' ? tableHtml(o.result) : `<pre class="nb-result">${esc(o.result.text)}</pre>`) : ''}
    ${(o.figures || []).map((f) => `<img class="nb-fig" src="data:image/png;base64,${f}" alt="Figure from this cell">`).join('')}
    ${o.error ? `<pre class="nb-error">${esc(o.error)}</pre>` : ''}
    ${o.wall_s != null && o.wall_s > 1 ? `<p class="hint nb-time">${o.wall_s.toFixed(1)} s</p>` : ''}`).join('');
}
function tableHtml(r) {
  return `<div class="nb-table"><table><thead><tr><th></th>${r.columns.map((c) => `<th>${esc(c)}</th>`).join('')}</tr></thead>
    <tbody>${r.rows.map((row, i) => `<tr><th>${esc(r.index[i])}</th>${row.map((v) => `<td>${esc(v)}</td>`).join('')}</tr>`).join('')}</tbody></table>
    <p class="hint">${r.shape[0]} rows × ${r.shape[1]} columns${r.shape[0] > r.rows.length ? `, first ${r.rows.length} shown` : ''}</p></div>`;
}
function paintCell(id) {
  const c = N.cells.find((x) => x.id === id);
  const sec = document.querySelector(`#nb-sheet .nb-cell[data-cid="${CSS.escape(id)}"]`);
  if (!c || !sec) return;
  sec.classList.toggle('nb-running', N.running === id);
  const last = (c.outputs || [])[c.outputs.length - 1];
  const cnt = sec.querySelector('.nb-count'); if (cnt) cnt.textContent = `[${N.running === id ? '*' : last && last.count ? last.count : ' '}]`;
  const out = sec.querySelector('.nb-out'); if (out) out.innerHTML = outputsHtml(c);
  const k = document.querySelector('#nb-kernel'); if (k) k.textContent = `Python · ${kernelWords()}`;
  const stop = document.querySelector('#nb-sheet [data-nb="stop"]'); if (stop) stop.disabled = !N.running;
}

// ------------------------------------------------------------------ running, saving
async function runCell(id) {
  const c = N.cells.find((x) => x.id === id);
  if (!c || c.type !== 'code') return true;
  if (N.running) { if (!N.queue.includes(id)) N.queue.push(id); return true; }
  N.running = id; paintCell(id);
  let ok = true;
  try {
    const r = await N.ctx.api(`/api/runs/${encodeURIComponent(N.run)}/notebook/run`, { method: 'POST', json: { id, code: c.source } });
    if (!N) return false;
    c.outputs = [r]; ok = r.ok;
    N.kernel = { alive: true, count: r.count };
  } catch (e) { if (!N) return false; c.outputs = [{ error: String(e.message || e) }]; ok = false; }
  N.running = null; paintCell(id); scheduleSave();
  const next = N.queue.shift();
  if (next) runCell(next);
  return ok;
}
async function runAll() {
  for (const c of N.cells) {
    if (!N) return;
    if (c.type !== 'code') continue;
    const ok = await runCell(c.id);
    if (!ok) { N.ctx.toast('Stopped at a cell with an error.', true); return; }
  }
}
function scheduleSave() { clearTimeout(N.saveTimer); N.saveTimer = setTimeout(save, 800); }
async function save() {
  const n = N;                       // the notebook may close while it saves (closeNotebook saves on the way out)
  if (!n) return;
  n.saveTimer = null;
  try { await n.ctx.api(`/api/runs/${encodeURIComponent(n.run)}/notebook`, { method: 'PUT', json: { cells: n.cells } }); n.saved = true; }
  catch (e) { n.ctx.toast(`The notebook was not saved: ${e.message || e}`, true); }
}
function focusEditor(id) {
  const host = document.querySelector(`#nb-sheet .nb-cell[data-cid="${CSS.escape(id)}"] .code-host`);
  const ed = host && editorOf(host);
  if (ed) { ed.focus(); host.scrollIntoView({ block: 'nearest' }); }
}
const newId = () => Math.random().toString(16).slice(2, 12);

// ------------------------------------------------------------------ Use labels
async function openLabels() {
  document.querySelector('#nb-labels')?.remove();
  document.body.insertAdjacentHTML('beforeend', `<dialog class="wfe-dialog" id="nb-labels"><form method="dialog" class="wfe-dlg-card">
    <h2>Use the notebook's labels</h2><div class="wfe-dlg-body">
      <p>Each cluster of the analysis (<code>leiden</code>) takes the label most of its cells have in this column of <code>adata.obs</code>. ${byHand() ? 'The step that names the clusters changes and the analysis runs again.' : 'A new version of the analysis is made with them, without the model; this one stays.'}</p>
      <label class="gd-field">Column <input type="text" id="nb-lab-col" value="my_labels"></label>
      <label class="gd-field">Variable <input type="text" id="nb-lab-var" value="adata"></label>
      <button type="button" class="btn small" data-nb="labels-read">Read the labels</button>
      <div id="nb-lab-out" aria-live="polite"></div></div>
    <div class="wfe-dlg-foot"><button type="button" class="btn" data-nb="labels-cancel">Cancel</button><button type="button" class="btn primary" data-nb="labels-apply" disabled>${byHand() ? 'Use them' : 'Make a new version'}</button></div></form></dialog>`);
  document.querySelector('#nb-labels').showModal();
}
async function readLabels() {
  const out = document.querySelector('#nb-lab-out');
  out.innerHTML = '<p class="hint">Reading…</p>';
  try {
    const n = N;
    const r = await n.ctx.api(`/api/runs/${encodeURIComponent(n.run)}/notebook/labels`, { method: 'POST', json: { column: document.querySelector('#nb-lab-col').value.trim(), variable: document.querySelector('#nb-lab-var').value.trim() || 'adata' } });
    if (!N) return;
    N.labels = r.mapping;
    const rows = Object.entries(r.mapping).sort((a, b) => Number(a[0]) - Number(b[0]) || String(a[0]).localeCompare(String(b[0])));
    out.innerHTML = `<p>${rows.length} clusters; ${(100 * r.agreement).toFixed(1)}% of the cells carry their cluster's label${r.agreement < 0.9 ? ' (the column splits clusters: the analysis keeps one label per cluster)' : ''}.</p>
      <table class="gd-eff"><thead><tr><th>Cluster</th><th>Label</th></tr></thead><tbody>${rows.map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join('')}</tbody></table>`;
    document.querySelector('#nb-labels [data-nb="labels-apply"]').disabled = false;
  } catch (e) { out.innerHTML = `<p class="ba-err" role="alert">${esc(e.message || e)}</p>`; }
}
async function applyLabels(btn) {
  if (!N.labels) return;
  btn.disabled = true;
  const ctx = N.ctx;
  try {
    if (byHand()) {
      await ctx.api(`/api/manual/${encodeURIComponent(N.run)}/scrna-labels`, { method: 'POST', json: { mapping: N.labels } });
      ctx.toast('The clusters have your labels; the analysis ran again.');
      closeNotebook();
      import('./bench.js').then((m) => m.reloadBench && m.reloadBench()).catch(() => {});
      return;
    }
    const r = await withEnvConfirm((allow) => ctx.api(`/api/runs/${encodeURIComponent(N.run)}/regate`,
      { method: 'POST', json: { changes: [{ kind: 'scrna_labels', target: 'labels', mapping: N.labels }], allow_env_change: allow, title: 'labels from the notebook' } }));
    ctx.toast('Making the new version with your labels (no model)…');
    closeNotebook();
    await ctx.loadRuns?.();
    ctx.go?.(`#/run/${encodeURIComponent(r.id)}/analysis`);
  } catch (e) { btn.disabled = false; const out = document.querySelector('#nb-lab-out'); if (out) out.insertAdjacentHTML('beforeend', `<p class="ba-err" role="alert">${esc(e.message || e)}</p>`); }
}
const byHand = () => !!(window.BAManual && window.BAManual.isManual(N.run));

// ------------------------------------------------------------------ events
document.addEventListener('click', async (e) => {
  const open = e.target.closest && e.target.closest('#bench [data-nb="open"]');
  if (open) { e.stopPropagation(); openNotebook(B.ctx, B.run); return; }
  if (!N || !e.target.closest || !e.target.closest('#nb-sheet, #nb-labels')) return;
  const t = e.target.closest('[data-nb]');
  if (!t) return;
  const a = t.dataset.nb;
  if (a === 'download') { if (N.saveTimer) { e.preventDefault(); await save(); location.href = t.href; } else if (!N.saved) { e.preventDefault(); await save(); location.href = t.href; } return; }
  const sec = t.closest('.nb-cell'), id = sec && sec.dataset.cid, i = N.cells.findIndex((c) => c.id === id);
  if (a === 'close') return closeNotebook();
  if (a === 'run') return void runCell(id);
  if (a === 'run-all') return void runAll();
  if (a === 'stop') { N.queue = []; await N.ctx.api(`/api/runs/${encodeURIComponent(N.run)}/notebook/interrupt`, { method: 'POST' }); return; }
  if (a === 'restart') { N.queue = []; await N.ctx.api(`/api/runs/${encodeURIComponent(N.run)}/notebook/restart`, { method: 'POST' }); N.kernel = { alive: false, count: 0 }; N.ctx.toast('A fresh kernel: every variable is gone; run the cells again.'); return render(); }
  if (a === 'labels') return openLabels();
  if (a === 'labels-cancel') return document.querySelector('#nb-labels')?.remove();
  if (a === 'labels-read') return readLabels();
  if (a === 'labels-apply') return applyLabels(t);
  if (a === 'add') { const c = { id: newId(), type: t.dataset.type, source: '', outputs: [], editing: t.dataset.type === 'markdown' }; N.cells.push(c); render(); if (c.type === 'code') focusEditor(c.id); scheduleSave(); return; }
  if (a === 'insert') { const c = { id: newId(), type: 'code', source: '', outputs: [] }; N.cells.splice(i + 1, 0, c); render(); focusEditor(c.id); scheduleSave(); return; }
  if (a === 'delete') { N.cells.splice(i, 1); render(); scheduleSave(); return; }
  if (a === 'up' && i > 0) { [N.cells[i - 1], N.cells[i]] = [N.cells[i], N.cells[i - 1]]; render(); scheduleSave(); return; }
  if (a === 'down' && i < N.cells.length - 1) { [N.cells[i + 1], N.cells[i]] = [N.cells[i], N.cells[i + 1]]; render(); scheduleSave(); return; }
  if (a === 'edit-md') { N.cells[i].editing = true; render(); document.querySelector(`#nb-sheet [data-nb-md="${CSS.escape(id)}"]`)?.focus(); return; }
  if (a === 'md-done') { N.cells[i].editing = false; render(); scheduleSave(); }
});
document.addEventListener('input', (e) => {
  if (!N || !e.target.dataset) return;
  const src = e.target.dataset.nbSrc || e.target.dataset.nbMd;
  if (!src) return;
  const c = N.cells.find((x) => x.id === src);
  if (c) { c.source = e.target.value; scheduleSave(); }
});
document.addEventListener('code-run', (e) => {        // Shift-Enter in a cell: run it, then go to the next cell
  if (!N || !e.target.closest || !e.target.closest('#nb-sheet')) return;
  const id = e.target.closest('.nb-cell').dataset.cid;
  runCell(id);
  const i = N.cells.findIndex((c) => c.id === id);
  let next = N.cells.slice(i + 1).find((c) => c.type === 'code');
  if (!next) { next = { id: newId(), type: 'code', source: '', outputs: [] }; N.cells.push(next); render(); }
  focusEditor(next.id);
});
document.addEventListener('keydown', (e) => {
  if (!N || e.key !== 'Escape' || !document.querySelector('#nb-sheet')) return;
  if (document.querySelector('#nb-labels')) { document.querySelector('#nb-labels').remove(); return; }
  if (e.target.closest && e.target.closest('.cm-editor, textarea, input')) return;
  closeNotebook();
});
