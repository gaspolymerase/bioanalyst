// The qPCR well table: every well of the plate as read, editable (sample, target, task, quantity, Ct, left out), as a
// table or the plate, with paste from Excel and "set for the selected wells"; the reference genes, calibrator, method
// and efficiencies; and the results computed again (a dry run on the server, nothing saved) after each edit, beside
// the analysis's own. Apply: a new version of a finished analysis (POST /regate), or, built by hand, the qpcr_load and
// qpcr_relative_expression steps change (POST /api/manual/{jid}/qpcr-changes). Routes: web_qpcr.py. Opened from any
// qPCR step of the bench ("Edit wells"). Plain ES module, no inline styles.
import { icon } from './icons.js';
import { withEnvConfirm } from './environment.js';
import { bench as B, stepActions } from './bench.js';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const num = (v, d = 3) => (v == null || v === '' || Number.isNaN(Number(v)) ? '' : Number(Number(v).toFixed(d)).toString());
const sig = (v) => (v == null || Number.isNaN(Number(v)) ? '–' : Number(Number(v).toPrecision(3)).toString());
const TASKS = ['unknown', 'ntc', 'standard', 'nrt'];
const FIELDS = [['sample', 'Sample'], ['target', 'Target'], ['task', 'Task'], ['quantity', 'Quantity'], ['ct', 'Ct']];
const PALETTE = ['#0072B2', '#E69F00', '#009E73', '#CC79A7', '#56B4E9', '#D55E00', '#F0E442', '#7F7F7F', '#8C564B', '#17BECF'];

let Q = null;

stepActions.push({
  test: (s) => /^qpcr_/.test(s.op || ''),
  html: () => `<button type="button" class="btn small" data-qt="open">${icon('table', 14)}Edit wells</button>`,
});

export async function openQpcrTable(ctx, run) {
  closeQpcrTable();
  Q = { ctx, run, base: null, cur: null, edits: {}, expr: null, filter: '', search: '', view: 'table', sel: new Set(),
    seq: 0, busy: false, err: null, timer: null };
  document.body.insertAdjacentHTML('beforeend', `<div class="adj-sheet gw" id="qt-sheet" role="dialog" aria-modal="true" aria-label="qPCR well table"><p class="empty">Reading the plate…</p></div>`);
  try {
    const t = await ctx.api(`/api/runs/${encodeURIComponent(run)}/qpcr/table`);
    if (!Q) return;
    Q.base = t; Q.cur = t;
    Q.edits = JSON.parse(JSON.stringify(t.overrides || {}));
    Q.expr = exprOf(t);
    render();
  } catch (e) { const el = document.querySelector('#qt-sheet'); if (el) el.innerHTML = `<div class="error-box">${esc(e.message || e)}</div>`; }
}
export function closeQpcrTable() { document.querySelector('#qt-sheet')?.remove(); document.querySelector('#qt-paste')?.remove(); Q = null; }

// ------------------------------------------------------------------ state: edits and settings -> changes
function exprOf(t) {
  const e = t.expression || {};
  return { genes: [...(e.reference_genes || [])], method: e.method || 'auto', control: e.control_group || '',
    eff: { ...(e.efficiencies || {}) } };
}
const baseWell = (w) => (Q.base.wells || []).find((x) => x.well === w) || {};
function value(w, f) {             // the value in force: the scientist's edit, else as read
  const e = Q.edits[w] || {};
  if (f in e) return e[f];
  return baseWell(w)[f];
}
function omitted(w) { const e = Q.edits[w] || {}; return 'omit' in e ? e.omit : null; }
function groupsOf() {              // the groups the calibrator can be, and the condition field they come from
  const g = (Q.base.expression || {}).groups || {};
  const values = [...new Set(Object.values(g).map(String))].sort();
  const conds = Q.base.conditions || {};
  const fields = new Set(); Object.values(conds).forEach((c) => Object.keys(c || {}).forEach((k) => fields.add(k)));
  const field = [...fields].find((f) => Object.entries(g).every(([s, v]) => conds[s] && String(conds[s][f]) === String(v))) || null;
  return { values, field };
}
function changes() {
  const out = [];
  const clean = {};
  for (const [w, e] of Object.entries(Q.edits)) { const k = Object.fromEntries(Object.entries(e).filter(([, v]) => v !== undefined)); if (Object.keys(k).length) clean[w] = k; }
  if (JSON.stringify(clean) !== JSON.stringify(Q.base.overrides || {})) out.push({ kind: 'qpcr_wells', wells: clean });
  const e0 = exprOf(Q.base), e = Q.expr;
  if (Q.base.expression) {
    if (JSON.stringify([...e.genes].sort()) !== JSON.stringify([...e0.genes].sort()) && e.genes.length) out.push({ kind: 'qpcr_reference_genes', genes: e.genes });
    if (e.method !== e0.method) out.push({ kind: 'qpcr_method', method: e.method });
    if (e.control !== e0.control && e.control) { const { field } = groupsOf(); out.push({ kind: 'qpcr_calibrator', field, value: e.control }); }
    const eff = Object.fromEntries(Object.entries(e.eff).filter(([t, v]) => v !== '' && v != null && Number(v) !== Number(e0.eff[t])).map(([t, v]) => [t, Number(v)]));
    if (Object.keys(eff).length) out.push({ kind: 'qpcr_efficiencies', efficiencies: eff });
  }
  return out;
}
function setEdit(w, f, v) {
  const b = baseWell(w);
  const e = { ...(Q.edits[w] || {}) };
  const same = f === 'ct' ? (v === null ? b.ct == null : b.ct != null && Math.abs(Number(v) - Number(b.ct)) < 1e-9)
    : f === 'omit' ? !v : f === 'quantity' ? Number(v) === Number(b.quantity) || (v === '' && b.quantity == null) : String(v ?? '') === String(b[f] ?? '');
  if (same) delete e[f]; else e[f] = v;
  if (Object.keys(e).length) Q.edits[w] = e; else delete Q.edits[w];
}

// ------------------------------------------------------------------ layout
function wells() {
  const q = Q.search.trim().toLowerCase();
  return (Q.base.wells || []).filter((w) => (!Q.filter || String(value(w.well, 'target')) === Q.filter)
    && (!q || [w.well, value(w.well, 'sample'), value(w.well, 'target')].some((x) => String(x ?? '').toLowerCase().includes(q))));
}
function render() {
  const el = document.querySelector('#qt-sheet');
  if (!el || !Q) return;
  Q.flags = wobbly();
  const nEdit = Object.keys(Q.edits).length;
  el.innerHTML = `<div class="gw-head"><div class="adj-title"><span class="fb-kicker">qPCR</span><b>Well table</b>
      <span class="hint">${(Q.base.wells || []).length} wells, ${Q.base.targets.length} targets, ${Q.base.samples.length} samples</span></div>
      <div class="gw-head-acts"><button type="button" class="icon-btn" data-qt="close" aria-label="Close without applying">${icon('x', 18)}</button></div></div>
    <div class="gw-body">
      <section class="gw-main" aria-label="Wells">
        <div class="qt-bar">
          <div class="seg small" role="group" aria-label="View"><button type="button" data-qt-view="table" class="${Q.view === 'table' ? 'on' : ''}" aria-pressed="${Q.view === 'table'}">${icon('table', 13)}Table</button><button type="button" data-qt-view="plate" class="${Q.view === 'plate' ? 'on' : ''}" aria-pressed="${Q.view === 'plate'}">${icon('grid-3x3', 13)}Plate</button></div>
          <label class="gd-field">Target <select data-qt-set="filter"><option value="">All</option>${Q.base.targets.map((t) => `<option ${t === Q.filter ? 'selected' : ''}>${esc(t)}</option>`).join('')}</select></label>
          <input type="search" class="qt-search" data-qt-set="search" placeholder="Find a well or sample" value="${esc(Q.search)}" aria-label="Find a well or sample">
          <button type="button" class="btn small" data-qt="paste">${icon('copy', 13)}Paste from Excel…</button>
        </div>
        <div class="qt-selbar" ${Q.sel.size ? '' : 'hidden'}><b>${Q.sel.size} selected</b>
          <select data-qt-bulk="field" aria-label="Field to set">${FIELDS.map(([k, l]) => `<option value="${k}">${l}</option>`).join('')}</select>
          <input type="text" data-qt-bulk="value" placeholder="value" aria-label="Value to set">
          <button type="button" class="btn small" data-qt="bulk-set">Set</button>
          <button type="button" class="btn small" data-qt="bulk-omit">Leave out</button>
          <button type="button" class="btn small" data-qt="bulk-keep">Keep</button>
          <button type="button" class="btn quiet small" data-qt="sel-none">Clear selection</button></div>
        <div class="qt-wells">${Q.view === 'plate' ? plateHtml() : tableHtml()}</div>
      </section>
      <aside class="adj-panel gw-panel" aria-label="Settings and results">${panelHtml(nEdit)}</aside></div>`;
}
function tableHtml() {
  const rows = wells();
  return `<table class="qt-table"><thead><tr><th><input type="checkbox" data-qt="sel-all" aria-label="Select all shown" ${rows.length && rows.every((w) => Q.sel.has(w.well)) ? 'checked' : ''}></th>
      <th>Well</th><th>Sample</th><th>Target</th><th>Task</th><th>Quantity</th><th>Ct</th><th>Leave out</th></tr></thead>
    <tbody>${rows.map(rowHtml).join('')}</tbody></table>${rows.length ? '' : '<p class="hint">No wells match.</p>'}`;
}
function rowHtml(w) {
  const id = w.well, b = baseWell(id), e = Q.edits[id] || {}, om = omitted(id) ?? (b.excluded ? b.excluded : null);
  const was = (f) => (f in e ? ` title="was ${esc(f === 'ct' ? (b.ct == null ? 'not detected' : num(b.ct)) : (b[f] ?? ''))}"` : '');
  const cls = (f) => (f in e ? 'qt-edited' : '');
  const ct = value(id, 'ct');
  const flag = (Q.flags || []).find((f) => f.well === id);
  return `<tr data-well="${esc(id)}" class="${om ? 'qt-out' : ''} ${Q.sel.has(id) ? 'qt-sel' : ''} ${flag ? 'qt-flag' : ''}">
    <td><input type="checkbox" data-qt-sel="${esc(id)}" ${Q.sel.has(id) ? 'checked' : ''} aria-label="Select ${esc(id)}"></td>
    <td class="mono">${esc(id)}${flag ? ` <span class="qt-flagmark" title="${esc(`${flag.sample} / ${flag.target}: replicate SD ${flag.sd.toFixed(2)} Ct; this well (${num(flag.ct, 2)}) is furthest from the median (${num(flag.med, 2)})`)}">${icon('circle-alert', 12)}</span>` : ''}</td>
    <td><input type="text" class="${cls('sample')}" data-qt-cell="sample" value="${esc(value(id, 'sample') ?? '')}"${was('sample')} aria-label="${esc(id)} sample"></td>
    <td><input type="text" class="${cls('target')}" data-qt-cell="target" value="${esc(value(id, 'target') ?? '')}"${was('target')} aria-label="${esc(id)} target"></td>
    <td><select class="${cls('task')}" data-qt-cell="task" aria-label="${esc(id)} task"${was('task')}>${TASKS.map((t) => `<option ${t === value(id, 'task') ? 'selected' : ''}>${t}</option>`).join('')}</select></td>
    <td><input type="number" step="any" class="num ${cls('quantity')}" data-qt-cell="quantity" value="${esc(num(value(id, 'quantity'), 6))}"${was('quantity')} aria-label="${esc(id)} quantity" ${value(id, 'task') === 'standard' ? '' : 'disabled'}></td>
    <td><input type="number" step="any" class="num ${cls('ct')}" data-qt-cell="ct" value="${esc(ct == null ? '' : num(ct))}" placeholder="not detected"${was('ct')} aria-label="${esc(id)} Ct"></td>
    <td class="qt-omit"><label><input type="checkbox" data-qt-cell="omit" ${om ? 'checked' : ''} aria-label="Leave ${esc(id)} out"> ${om ? `<span class="hint">${esc(typeof om === 'string' ? om : 'left out')}</span>` : ''}</label></td></tr>`;
}
function wellRC(id) {
  const m = /([A-P])0*(\d{1,2})$/i.exec(String(id));
  return m ? [m[1].toUpperCase().charCodeAt(0) - 65, Number(m[2]) - 1] : null;
}
function plateHtml() {
  const all = Q.base.wells || [];
  const plates = [...new Set(all.map((w) => (String(w.well).includes(':') ? String(w.well).split(':')[0] : '')))];
  const samples = [...new Set(all.map((w) => String(value(w.well, 'sample') ?? '')))];
  const color = (s) => PALETTE[samples.indexOf(s) % PALETTE.length];
  const shownIds = new Set(wells().map((w) => w.well));
  return plates.map((p) => {
    const mine = all.filter((w) => (p ? String(w.well).startsWith(`${p}:`) : true));
    const big = mine.some((w) => { const rc = wellRC(w.well); return rc && (rc[0] > 7 || rc[1] > 11); });
    const R = big ? 16 : 8, C = big ? 24 : 12;
    const at = {}; mine.forEach((w) => { const rc = wellRC(w.well); if (rc) at[`${rc[0]},${rc[1]}`] = w; });
    let html = `${p ? `<h3 class="gw-h">Plate ${esc(p)}</h3>` : ''}<div class="qt-plate" data-cols="${C}"><span></span>${Array.from({ length: C }, (_, c) => `<span class="qt-ph">${c + 1}</span>`).join('')}`;
    for (let r = 0; r < R; r++) {
      html += `<span class="qt-ph">${String.fromCharCode(65 + r)}</span>`;
      for (let c = 0; c < C; c++) {
        const w = at[`${r},${c}`];
        if (!w) { html += '<span class="qt-pw qt-empty"></span>'; continue; }
        const id = w.well, ct = value(id, 'ct'), om = omitted(id) ?? (baseWell(id).excluded || null), s = String(value(id, 'sample') ?? '');
        html += `<button type="button" class="qt-pw ${om ? 'qt-out' : ''} ${Q.sel.has(id) ? 'qt-sel' : ''} ${Q.edits[id] ? 'qt-edited' : ''} ${shownIds.has(id) ? '' : 'qt-dim'}" data-qt-pw="${esc(id)}" data-gc="${esc(color(s))}"
          title="${esc(`${id}: ${s} / ${value(id, 'target')} / Ct ${ct == null ? 'not detected' : num(ct, 2)}${om ? ' (left out)' : ''}`)}"><span class="qt-pws">${esc(s.slice(0, 6))}</span><span class="qt-pwc">${ct == null ? '–' : num(ct, 1)}</span></button>`;
      }
    }
    return `${html}</div>`;
  }).join('') + '<p class="hint">Click wells to select them; set or leave them out with the bar above.</p>';
}
function panelHtml(nEdit) {
  const t = Q.cur || Q.base, e = Q.expr, has = !!Q.base.expression, { values } = groupsOf();
  const before = keyed(Q.base), after = keyed(t);
  const grp = (t.groups || []).length;
  const results = grp ? (t.groups || []) : (t.results || []);
  const rkey = (r) => (grp ? `${r.target}|${r.group}` : `${r.target}|${r.sample}`);
  Q.flags = wobbly();
  const flags = Q.flags.length ? `<div class="fb-label">Replicates to check</div><ul class="qt-flags">${Q.flags.map((f) => `<li><b>${esc(f.sample)} / ${esc(f.target)}</b>: SD ${f.sd.toFixed(2)} Ct. <button type="button" class="linkish" data-qt-goto="${esc(f.well)}">${esc(f.well)}</button> (${num(f.ct, 2)}) is furthest from the median ${num(f.med, 2)}.</li>`).join('')}</ul>` : '';
  return `<div class="fb-label">Edits <span class="adj-status">${nEdit ? `${nEdit} well${nEdit === 1 ? '' : 's'}` : 'none'}</span></div>${flags}
    ${has ? `<div class="fb-label">Reference genes</div><div class="qt-genes">${Q.base.targets.map((g) => `<label><input type="checkbox" data-qt-gene="${esc(g)}" ${e.genes.includes(g) ? 'checked' : ''}> ${esc(g)}</label>`).join('')}</div>
      ${values.length ? `<label class="gd-field qt-row">Calibrator <select data-qt-set="control">${values.map((v) => `<option ${v === e.control ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></label>` : ''}
      <label class="gd-field qt-row">Method <select data-qt-set="method">${['auto', 'livak', 'pfaffl', 'qbase'].map((m) => `<option value="${m}" ${m === e.method ? 'selected' : ''}>${{ auto: 'Auto (ΔΔCt unless an efficiency is off)', livak: 'ΔΔCt (Livak)', pfaffl: 'Pfaffl (efficiencies)', qbase: 'qbase+' }[m]}</option>`).join('')}</select></label>
      <div class="fb-label">Efficiencies, %</div><div class="qt-eff">${Q.base.targets.map((g) => `<label>${esc(g)} <input type="number" step="any" class="num" data-qt-eff="${esc(g)}" value="${esc(e.eff[g] ?? '')}" placeholder="file"></label>`).join('')}</div>`
    : '<p class="hint">No relative expression yet: the edits change the wells and the replicate summaries.</p>'}
    <div class="fb-label">${grp ? 'Fold change by group' : 'Fold change by sample'} <span class="adj-status" id="qt-status">${Q.busy ? 'computing…' : Q.cur === Q.base ? '' : 'dry run, nothing saved'}</span></div>
    ${Q.err ? `<p class="ba-err" role="alert">${esc(Q.err)}</p>` : ''}
    <table class="gd-eff qt-res"><thead><tr><th>Target</th><th>${grp ? 'Group' : 'Sample'}</th><th>Now</th><th>With the edits</th>${grp ? '<th>p</th>' : ''}</tr></thead>
      <tbody>${results.filter((r) => !e.genes.includes(String(r.target))).slice(0, 80).map((r) => `<tr><td>${esc(r.target)}</td><td>${esc(grp ? r.group : r.sample)}</td><td>${sig(before[rkey(r)])}</td><td class="${Math.abs((after[rkey(r)] ?? 0) - (before[rkey(r)] ?? 0)) > 1e-9 ? 'qt-changed' : ''}">${sig(after[rkey(r)])}</td>${grp ? `<td>${r.p == null ? '–' : Number(r.p) < 0.001 ? '< 0.001' : Number(r.p).toPrecision(2)}</td>` : ''}</tr>`).join('')}</tbody></table>
    ${(t.findings || []).filter((f) => f.severity !== 'info' || f.code === 'qpcr.wells_edited').slice(0, 5).map((f) => `<p class="hint qt-finding">${f.severity === 'info' ? '' : icon('circle-alert', 12)} ${esc(f.message)}</p>`).join('')}
    <div class="adj-actions"><button type="button" class="btn primary" data-qt="apply" ${changes().length ? '' : 'disabled'}>${byHand() ? 'Apply' : 'Apply as new version'}</button><button type="button" class="btn" data-qt="reset" ${changes().length ? '' : 'disabled'}>Reset</button></div>
    <p class="hint adj-foot">${byHand() ? 'Apply changes the qPCR steps and runs the analysis again from the files; Undo takes it back.' : 'Apply makes a new version from the recorded steps with these wells and settings, without the model. This version is kept. Every edit is listed in the report.'}</p>`;
}
function keyed(t) {
  const out = {};
  if ((t.groups || []).length) for (const r of t.groups) out[`${r.target}|${r.group}`] = r.fold_change;
  else for (const r of t.results || []) out[`${r.target}|${r.sample}`] = r.fold_change;
  return out;
}
const byHand = () => !!(window.BAManual && window.BAManual.isManual(Q.run));
// replicate sets whose Ct SD is over the limit (0.3, qpcr.py REP_SD_WARN), and in each the well furthest from the
// set's median: where a mislabelled or failed well usually is
const REP_SD = 0.3;
function wobbly() {
  const t = Q.cur || Q.base, out = [];
  for (const r of t.replicates || []) {
    if (!(r.ct_sd > REP_SD)) continue;
    const ws = (t.wells || []).filter((w) => String(w.sample) === String(r.sample) && String(w.target) === String(r.target) && w.ct != null && !w.excluded);
    if (ws.length < 2) continue;
    const cts = ws.map((w) => w.ct).sort((a, b) => a - b), med = cts[Math.floor(cts.length / 2)];
    const far = ws.reduce((a, b) => (Math.abs(b.ct - med) > Math.abs(a.ct - med) ? b : a));
    out.push({ sample: r.sample, target: r.target, sd: r.ct_sd, well: far.well, ct: far.ct, med });
  }
  return out;
}

// ------------------------------------------------------------------ the dry run
function schedule() {
  clearTimeout(Q.timer);
  const seq = ++Q.seq;
  const ch = changes();
  if (!ch.length) { Q.cur = Q.base; Q.err = null; paintPanel(); return; }
  Q.timer = setTimeout(async () => {
    if (!Q || Q.seq !== seq) return;
    Q.busy = true; paintPanel();
    try {
      const r = await Q.ctx.api(`/api/runs/${encodeURIComponent(Q.run)}/qpcr/table/preview`, { method: 'POST', json: { changes: ch } });
      if (!Q || Q.seq !== seq) return;
      Q.cur = r; Q.err = (r.errors || []).join('; ') || null;
    } catch (err) { if (Q && Q.seq === seq) { Q.err = String(err.message || err); Q.cur = Q.base; } }
    if (!Q || Q.seq !== seq) return;
    Q.busy = false; paintPanel();
    const box = document.querySelector('#qt-sheet .qt-wells');
    if (box && Q.view === 'table' && !(document.activeElement && box.contains(document.activeElement))) box.innerHTML = tableHtml();
  }, 450);
}
function paintPanel() {
  const p = document.querySelector('#qt-sheet .gw-panel');
  if (p) p.innerHTML = panelHtml(Object.keys(Q.edits).length);
}
function paintRow(id) {
  const tr = document.querySelector(`#qt-sheet tr[data-well="${CSS.escape(id)}"]`);
  if (!tr) return;
  const w = (Q.base.wells || []).find((x) => x.well === id);
  const focusCell = document.activeElement && tr.contains(document.activeElement) ? document.activeElement.dataset.qtCell : null;
  tr.outerHTML = rowHtml(w);
  if (focusCell) document.querySelector(`#qt-sheet tr[data-well="${CSS.escape(id)}"] [data-qt-cell="${focusCell}"]`)?.focus();
}

// ------------------------------------------------------------------ paste from Excel
function openPaste() {
  document.body.insertAdjacentHTML('beforeend', `<dialog class="wfe-dialog" id="qt-paste"><form method="dialog" class="wfe-dlg-card">
    <h2>Paste from Excel</h2><div class="wfe-dlg-body"><p>Copy a block with a header row from Excel or the instrument's software and paste it here. A <b>Well</b> column is needed; <b>Sample</b>, <b>Target</b>, <b>Task</b>, <b>Quantity</b> and <b>Ct</b> (or Cq) columns replace those values for the wells they name.</p>
    <textarea id="qt-paste-text" rows="10" class="mono" placeholder="Well&#9;Sample&#9;Target&#9;Ct"></textarea><p class="hint" id="qt-paste-note"></p></div>
    <div class="wfe-dlg-foot"><button type="button" class="btn" data-qt="paste-cancel">Cancel</button><button type="button" class="btn primary" data-qt="paste-apply">Use these values</button></div></form></dialog>`);
  document.querySelector('#qt-paste').showModal();
}
function applyPaste() {
  const text = document.querySelector('#qt-paste-text').value.replace(/\r/g, '').trim();
  const note = document.querySelector('#qt-paste-note');
  const lines = text.split('\n').filter((l) => l.trim());
  if (lines.length < 2) { note.textContent = 'Paste a header row and at least one well.'; return; }
  const sep = lines[0].includes('\t') ? '\t' : ',';
  const head = lines[0].split(sep).map((h) => h.trim().toLowerCase());
  const col = (re) => head.findIndex((h) => re.test(h));
  const cw = col(/^(well|well position|pos(ition)?)$/), map = { sample: col(/^sample( name)?$/), target: col(/^(target|target name|gene|detector)$/), task: col(/^task$/), quantity: col(/^quantity$/), ct: col(/^(ct|cq|c[tq] mean|crt)$/) };
  if (cw < 0) { note.textContent = 'No Well column in the header.'; return; }
  const known = new Set((Q.base.wells || []).map((w) => w.well));
  const norm = (w) => { const m = /^([A-Pa-p])0*(\d{1,2})$/.exec(w.trim()); if (!m) return w.trim(); const cands = [`${m[1].toUpperCase()}${m[2]}`, `${m[1].toUpperCase()}${m[2].padStart(2, '0')}`]; return [...known].find((k) => cands.includes(k.split(':').pop())) || w.trim(); };
  let n = 0; const missing = [];
  for (const l of lines.slice(1)) {
    const v = l.split(sep);
    const id = norm(v[cw] || '');
    if (!known.has(id)) { missing.push(v[cw]); continue; }
    for (const [f, i] of Object.entries(map)) {
      if (i < 0 || v[i] === undefined) continue;
      const raw = v[i].trim();
      if (f === 'ct') setEdit(id, 'ct', /^(undetermined|n\/?a|)$/i.test(raw) ? null : Number(raw.replace(',', '.')));
      else if (f === 'quantity') setEdit(id, 'quantity', raw === '' ? '' : Number(raw.replace(',', '.')));
      else if (f === 'task') setEdit(id, 'task', raw.toLowerCase());
      else setEdit(id, f, raw);
    }
    n++;
  }
  if (!n) { note.textContent = `None of these wells are on the plate (${missing.slice(0, 4).join(', ')}).`; return; }
  document.querySelector('#qt-paste')?.remove();
  Q.ctx.toast(`${n} well${n === 1 ? '' : 's'} read from the paste${missing.length ? `; ${missing.length} not on the plate` : ''}.`);
  render(); schedule();
}

// ------------------------------------------------------------------ apply
async function apply(btn) {
  const ch = changes();
  if (!ch.length) return;
  btn.disabled = true;
  try {
    if (byHand()) {
      await Q.ctx.api(`/api/manual/${encodeURIComponent(Q.run)}/qpcr-changes`, { method: 'POST', json: { changes: ch } });
      Q.ctx.toast('The qPCR steps changed; the analysis ran again from the files.');
      closeQpcrTable();
      import('./bench.js').then((m) => m.reloadBench && m.reloadBench()).catch(() => {});
      return;
    }
    const ctx = Q.ctx;
    const r = await withEnvConfirm((allow) => ctx.api(`/api/runs/${encodeURIComponent(Q.run)}/regate`,
      { method: 'POST', json: { changes: ch, allow_env_change: allow, title: 'qPCR wells edited' } }));
    ctx.toast('Making the new version with your wells and settings (no model)…');
    closeQpcrTable();
    await ctx.loadRuns?.();
    ctx.go?.(`#/run/${encodeURIComponent(r.id)}/analysis`);
  } catch (err) { btn.disabled = false; Q.err = String(err.message || err); paintPanel(); }
}

// ------------------------------------------------------------------ events
document.addEventListener('click', (e) => {
  const open = e.target.closest && e.target.closest('#bench [data-qt="open"]');
  if (open) { e.stopPropagation(); openQpcrTable(B.ctx, B.run); return; }
  if (!Q || !e.target.closest || !e.target.closest('#qt-sheet, #qt-paste')) return;
  const t = e.target.closest('[data-qt],[data-qt-view],[data-qt-pw],[data-qt-goto]');
  if (!t) return;
  if (t.dataset.qtGoto) {
    Q.view = 'table'; Q.filter = ''; Q.search = ''; render();
    const tr = document.querySelector(`#qt-sheet tr[data-well="${CSS.escape(t.dataset.qtGoto)}"]`);
    if (tr) { tr.scrollIntoView({ block: 'center' }); tr.querySelector('[data-qt-cell="sample"]')?.focus(); }
    return;
  }
  if (t.dataset.qtView) { Q.view = t.dataset.qtView; return render(); }
  if (t.dataset.qtPw) { const id = t.dataset.qtPw; if (Q.sel.has(id)) Q.sel.delete(id); else Q.sel.add(id); return render(); }
  const a = t.dataset.qt;
  if (a === 'close') return closeQpcrTable();
  if (a === 'paste') return openPaste();
  if (a === 'paste-cancel') return document.querySelector('#qt-paste')?.remove();
  if (a === 'paste-apply') return applyPaste();
  if (a === 'sel-all') { const rows = wells(); if (t.checked) rows.forEach((w) => Q.sel.add(w.well)); else rows.forEach((w) => Q.sel.delete(w.well)); return render(); }
  if (a === 'sel-none') { Q.sel.clear(); return render(); }
  if (a === 'bulk-set' || a === 'bulk-omit' || a === 'bulk-keep') {
    for (const id of Q.sel) {
      if (a === 'bulk-omit') setEdit(id, 'omit', 'left out in the well table');
      else if (a === 'bulk-keep') setEdit(id, 'omit', false);
      else {
        const f = document.querySelector('#qt-sheet [data-qt-bulk="field"]').value, raw = document.querySelector('#qt-sheet [data-qt-bulk="value"]').value.trim();
        setEdit(id, f, f === 'ct' ? (raw === '' ? null : Number(raw)) : f === 'quantity' ? (raw === '' ? '' : Number(raw)) : raw);
      }
    }
    render(); schedule(); return;
  }
  if (a === 'reset') { Q.edits = JSON.parse(JSON.stringify(Q.base.overrides || {})); Q.expr = exprOf(Q.base); Q.cur = Q.base; Q.err = null; return render(); }
  if (a === 'apply') return apply(t);
});
document.addEventListener('change', (e) => {
  if (!Q || !e.target.closest || !e.target.closest('#qt-sheet')) return;
  const t = e.target;
  if (t.dataset.qtSel) { if (t.checked) Q.sel.add(t.dataset.qtSel); else Q.sel.delete(t.dataset.qtSel); const bar = document.querySelector('#qt-sheet .qt-selbar'); if (bar) { bar.hidden = !Q.sel.size; bar.querySelector('b').textContent = `${Q.sel.size} selected`; } return; }
  if (t.dataset.qtCell) {
    const id = t.closest('tr').dataset.well, f = t.dataset.qtCell;
    const v = f === 'omit' ? (t.checked ? 'left out in the well table' : false) : f === 'ct' ? (t.value === '' ? null : Number(t.value))
      : f === 'quantity' ? (t.value === '' ? '' : Number(t.value)) : t.value.trim();
    setEdit(id, f, v); paintRow(id); schedule(); return;
  }
  if (t.dataset.qtGene) { const g = t.dataset.qtGene; Q.expr.genes = t.checked ? [...new Set([...Q.expr.genes, g])] : Q.expr.genes.filter((x) => x !== g); schedule(); return; }
  if (t.dataset.qtEff) { Q.expr.eff[t.dataset.qtEff] = t.value === '' ? undefined : Number(t.value); schedule(); return; }
  const k = t.dataset.qtSet;
  if (k === 'filter') { Q.filter = t.value; return render(); }
  if (k === 'control' || k === 'method') { Q.expr[k] = t.value; schedule(); }
});
document.addEventListener('input', (e) => {
  if (!Q || !e.target.matches || !e.target.matches('#qt-sheet [data-qt-set="search"]')) return;
  Q.search = e.target.value;
  const box = document.querySelector('#qt-sheet .qt-wells');
  if (box) box.innerHTML = Q.view === 'plate' ? plateHtml() : tableHtml();
});
document.addEventListener('keydown', (e) => {
  if (!Q || e.key !== 'Escape') return;
  if (document.querySelector('#qt-paste')) { document.querySelector('#qt-paste').remove(); return; }
  if (e.target.closest && e.target.closest('#qt-sheet input, #qt-sheet select')) return;
  closeQpcrTable();
});
