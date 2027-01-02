// The analysis page's stages: Raw data, Labeling (checkpoint 1), Analysis (checkpoint 2), Results.
// Split out of app.js (the shell): it shares the shell's state and helpers through app.js's exports.
import { $, ASSAY_ICON, api, fileUrl, fmtValue, go, loadRuns, prefs, state, toast } from './app.js';
import { ASSAY_LABELS } from './projectpages.js';
import { CONTROL_ROLES, DESIGNS, SAMPLE_PALETTE, akey, aurl, chooseDesign, curVersion, dataChecks, loadRun, loadVersions, renderRun } from './runpage.js';
import { ask as askText } from './lib/dialog.js';
import { biomanagerCard } from './biomanager.js';
import { customBadge } from './customstep.js';
import { esc } from './lib/dom.js';
import { icon } from './icons.js';
import { loadHistory, sendTurn, startEditPolling } from './runcomposer.js';
import { mountBench, wantsBench } from './bench.js';
import { mountEnvCard } from './envcard.js';
import { mountFlowBoard, wantsBoard } from './flowboard.js';
import { mountLabeling } from './labeling.js';
import { mountRawData } from './rawdata.js';
import { mountScrnaBoard, wantsScrnaBoard } from './scrnaboard.js';
import { openCite } from './inspector.js';
import { reproductionCard } from './public.js';
import { setContext } from './composer.js';
import { tabFigures, tabSteps } from './runhistory.js';
import { tabMethods } from './checkpoints.js';
import { takeOverBar } from './whodecides.js';

// ---- Raw data (§3.1)
// a grid of file previews and a large preview of the selected file (rawdata.js, previews from web_preview.py)
async function stageRaw(body, d) {
  await mountRawData(body, d, { api, base: state.api, esc, icon, checks: dataChecks(d), assay: (state.analysis || {}).assay,
    assayLabel: (a) => ASSAY_LABELS[a] || a, assayIcon: (a) => ASSAY_ICON[a] || 'flask-conical', setContext });
  // the environment this analysis ran in (its environment.json once it ends), below the files (envcard.js)
  const root = body.querySelector('#raw-root');
  if (root) {
    root.insertAdjacentHTML('beforeend', '<section class="rd-env" id="rd-env" aria-label="Analysis environment"></section>');
    mountEnvCard(root.querySelector('#rd-env'), { api, esc, run: d.id, assay: (state.analysis || {}).assay });
  }
}
function plateGrid(pm, cls, paint, groupOf = () => null, colorOf = () => null) {
  const wells = pm.wells || {};
  return `<div class="plate ${paint ? 'paint' : ''}" data-cols="${pm.cols.length}" role="grid" aria-label="Plate map">
    <span></span>${pm.cols.map((c) => `<span class="pcol">${c}</span>`).join('')}
    ${pm.rows.map((r) => `<span class="prow">${r}</span>${pm.cols.map((c) => {
      const w = wells[`${r}${c}`]; const g = w ? groupOf(w.name) : null; const col = w ? colorOf(g) : null;
      return `<button type="button" class="well ${w ? cls(w) : 'empty'} ${g ? 'grouped' : ''}" data-well="${r}${c}" ${w ? `data-sample="${esc(w.name)}"` : 'disabled'}
        title="${r}${c}${w ? `: ${esc(w.name)}${g ? `, ${esc(g)}` : ''}` : ': empty'}" ${col ? `data-gc="${col}"` : ''}>${w ? esc(w.name.length > 5 ? w.name.slice(0, 5) : w.name) : ''}</button>`;
    }).join('')}`).join('')}</div>`;
}

// ---- Labeling (§3.2, checkpoint 1)
async function stageLabel(body, d) {
  // the sheet with its bulk bar and assistant (labeling.js, redesign 3C)
  return mountLabeling(body, d, { api, esc, toast, prefs, aurl, akey, loadVersions, loadHistory, renderRun, loadRun, startEditPolling });
}
function groupsOf(rows) { return [...new Set(Object.values(rows).map((l) => l.group).filter(Boolean))].sort(); }
function drawLabels(d) {
  const L = state.labels, el = $('#label-root');
  if (!el || !L) return;
  const rows = L.rows, names = Object.keys(rows);
  const groups = groupsOf(rows);
  const gcol = Object.fromEntries(groups.map((g, i) => [g, SAMPLE_PALETTE[i % SAMPLE_PALETTE.length]]));
  const choice = chooseDesign(rows);
  const live = d.status === 'running' || d.status === 'queued';
  const v = curVersion();
  const stale = v && (v.stale || []).length && v.run === d.id;
  const head = L.waiting ? `<div class="checkpoint" role="status"><span class="bang">!</span><div class="grow"><b>Checkpoint: confirm the sample labels</b>
      <div class="hint">The agent pre-filled them from the sheet${d.review && d.review.note ? `: “${esc(d.review.note)}”` : ''}. Nothing is computed until you confirm.</div></div></div>`
    : stale ? `<div class="callout"><span class="bang">!</span><span class="grow">The labels changed, so Analysis, Results and Figures need a re-run.</span><button type="button" data-act="labels-rerun">Re-run now</button></div>` : '';
  const groupList = `<datalist id="group-list">${groups.map((g) => `<option value="${esc(g)}">`).join('')}</datalist>`;
  const table = names.length ? `<table class="labels-table edit" id="labels-table"><thead><tr><th>Sample</th><th>Group / condition</th><th>Replicate</th><th>Control role</th><th>Units</th><th>Pair</th></tr></thead><tbody>
    ${names.map((s) => { const l = rows[s]; return `<tr data-sample="${esc(s)}">
      <td><span class="sdot" data-bg="${gcol[l.group] || ''}" aria-hidden="true"></span>${esc(s)}</td>
      <td><input type="text" list="group-list" data-f="group" value="${esc(l.group || '')}" aria-label="Group of ${esc(s)}" placeholder="—"></td>
      <td><select data-f="replicate" aria-label="Replicate type of ${esc(s)}">${['biological', 'technical'].map((x) => `<option ${x === (l.replicate || 'biological') ? 'selected' : ''}>${x}</option>`).join('')}</select></td>
      <td><select data-f="control" aria-label="Control role of ${esc(s)}">${CONTROL_ROLES.map((x) => `<option ${x === (l.control || 'none') ? 'selected' : ''}>${x}</option>`).join('')}</select></td>
      <td><input type="text" data-f="units" value="${esc(l.units || '')}" aria-label="Units of ${esc(s)}" class="short"></td>
      <td><input type="text" data-f="pair" value="${esc(l.pair || '')}" aria-label="Pair or subject of ${esc(s)}" class="short" placeholder="—"></td></tr>`; }).join('')}</tbody></table>${groupList}`
    : '<p class="empty">No samples yet: they appear when the files are loaded.</p>';
  let plate = '';
  if (L.plate) {
    const groupOfSample = (n) => (rows[n] || {}).group || null;
    plate = `<div class="slabel">Plate map <span class="hint">· drag across wells to paint a group onto them</span></div>
      <div class="paint-bar" role="group" aria-label="Group to paint">${groups.map((g) => `<button type="button" class="paint-g ${L.paint === g ? 'on' : ''}" data-paint="${esc(g)}"><span class="sdot" data-bg="${gcol[g]}"></span>${esc(g)}</button>`).join('')}
        <input type="text" id="paint-new" placeholder="New group" aria-label="New group name" class="short"><button type="button" class="btn small" data-act="paint-add">Add</button>
        <button type="button" class="paint-g ${L.paint === '' ? 'on' : ''}" data-paint="">Clear</button></div>
      ${plateGrid(L.plate, (w) => w.role === 'standard' ? 'std' : (w.role === 'blank' || w.role === 'ntc') ? 'blank' : '', true, groupOfSample, (g) => gcol[g])}`;
  }
  el.innerHTML = `${head}${plate}<div class="slabel">Samples</div>${table}
    <div class="stats-choice" id="label-choice"><div class="slabel">Statistics</div><p>${esc(choice.sentence)}</p></div>
    <div class="stage-actions">${L.waiting ? '<button type="button" class="btn primary big" data-act="labels-confirm">Confirm labels</button><button type="button" class="btn" data-act="labels-reject">Send back…</button>'
      : live ? '<span class="hint">The agent is working; labels can be changed when it finishes.</span>'
        : `<button type="button" class="btn primary" data-act="labels-save-rerun">Save and re-run</button><button type="button" class="btn" data-act="labels-save">Save labels</button>
           <span class="hint">A new version; the analysis is re-run without the model.</span>`}</div>
    ${d.sheet ? `<details class="methods-block"><summary>${icon('chevron-right', 15)}Experiment sheet as read</summary><pre class="log">${esc(d.sheet)}</pre></details>` : ''}`;
}
function readLabelRow(tr) {
  const s = tr.dataset.sample, l = state.labels.rows[s];
  tr.querySelectorAll('[data-f]').forEach((i) => { l[i.dataset.f] = i.value.trim(); });
}
function drawLabelsKeepFocus() {
  const a = document.activeElement, sel = a && a.closest('tr[data-sample]') ? [a.closest('tr').dataset.sample, a.dataset.f] : null;
  drawLabels(state.run);
  if (sel) { const x = document.querySelector(`#labels-table tr[data-sample="${CSS.escape(sel[0])}"] [data-f="${sel[1]}"]`); if (x) x.focus(); }
}
let painting = false;
function paintWell(btn) {
  const L = state.labels; if (!L || L.paint === null || !btn.dataset.sample) return;
  const s = btn.dataset.sample;
  if (!L.rows[s]) L.rows[s] = { group: '', replicate: 'biological', control: 'none', units: '', pair: '' };
  L.rows[s].group = L.paint;
  const g = groupsOf(L.rows), col = L.paint ? SAMPLE_PALETTE[g.indexOf(L.paint) % SAMPLE_PALETTE.length] : null;
  document.querySelectorAll(`.plate .well[data-sample="${CSS.escape(s)}"]`).forEach((w) => { w.classList.toggle('grouped', !!L.paint); if (col) w.style.setProperty('--gc', col); else w.style.removeProperty('--gc'); });
}
async function labelsAct(act) {
  const L = state.labels, d = state.run;
  if (act === 'paint-add') { const v = $('#paint-new').value.trim(); if (v) { L.paint = v; const first = Object.keys(L.rows).find((s) => !L.rows[s].group); toast(`Painting “${v}”: drag across wells.`); drawLabels(d); } return; }
  if (act === 'labels-confirm') {
    await api(`/api/runs/${encodeURIComponent(d.id)}/review`, { method: 'POST', json: { decision: 'adjust', labels: L.rows, comment: '' } });
    toast('Labels confirmed. The agent plans the analysis next.'); L.waiting = false;
    setTimeout(() => loadRun(d.id), 300); return;
  }
  if (act === 'labels-reject') {
    const c = await askText('What is wrong with the labels? The agent reads this and proposes them again.', { okLabel: 'Send back' });
    if (!c) return;
    await api(`/api/runs/${encodeURIComponent(d.id)}/review`, { method: 'POST', json: { decision: 'reject', comment: c } });
    toast('Sent back to the agent.'); setTimeout(() => loadRun(d.id), 300); return;
  }
  if (act === 'labels-save' || act === 'labels-save-rerun' || act === 'labels-rerun') {
    const rows = act === 'labels-rerun' ? (curVersion() ? (await api(aurl(akey(), `/versions/${curVersion().n}`))).labels : L.rows) : L.rows;
    const r = await api(aurl(akey(), '/labels'), { method: 'PUT', json: { labels: rows, rerun: act !== 'labels-save' } });
    if (act === 'labels-save') { toast('Saved as a new version. Analysis, Results and Figures need a re-run.'); await loadVersions(); renderRun(false); }
    else { toast('Re-running with the new labels…'); startEditPolling(); }
    void r;
  }
}

// ---- Analysis (§3.3, checkpoint 2)
async function stageAnalysis(body, d) {
  const live = d.status === 'running' || d.status === 'queued';
  const planWait = d.review && d.review.kind === 'plan';
  if (planWait) {
    if (!body.querySelector('#plan-root') || body.dataset.rid !== d.review.id) {
      body.dataset.rid = d.review.id; body.dataset.run = d.id;
      state.plan = { steps: JSON.parse(JSON.stringify(d.review.steps)), design: '', statistics: d.review.statistics, advanced: false };
      body.innerHTML = '<section id="plan-root"></section>';
    }
    return drawPlan(d);
  }
  // an analysis built by hand: the bench, also while the AI continues it (its steps appear there; manual.js)
  if ((d.files || []).includes('manual.json') && wantsBench(d)) return mountBench(body, { api, toast, fileUrl, run: d, akey: akey(), sendTurn, go, loadRuns });
  // a running analysis: its step-by-step detail stays folded (the thread above the composer follows it live, one line
  // per phase); it opens on click, and stays as the scientist left it
  if (live) {
    body.dataset.run = '';
    const n = d.steps.length;
    body.innerHTML = `${takeOverBar(d)}<details class="methods-block live-steps" id="live-steps" ${prefs.get('live.steps.open', false) ? 'open' : ''}>
      <summary>${icon('chevron-right', 15)}${n ? `${n} step${n === 1 ? '' : 's'} so far, with their results` : 'No steps yet'}</summary>${tabSteps(d)}</details>`;
    return;
  }
  // a finished analysis: the bench (bench.js): Steps | Result | Adjust, flow's working board inside it; the scRNA
  // cluster board when the scientist opened it from the bench
  if (wantsBench(d)) {
    if (wantsScrnaBoard(d) && prefs.get('scrna.view', null) === 'board') return mountScrnaBoard(body, { api, toast, fileUrl, run: d, akey: akey(), sendTurn, go, loadRuns });
    return mountBench(body, { api, toast, fileUrl, run: d, akey: akey(), sendTurn, go, loadRuns });
  }
  if (wantsBoard(d)) return mountFlowBoard(body, { api, toast, fileUrl, run: d, akey: akey(), sendTurn, go, loadRuns });
  body.closest('.acol')?.classList.remove('wide', 'fb-wide');
  const done = d.files.includes('recipe.json') && d.status === 'finished';
  const flow = d.steps.some((x) => x.tool === 'flow_gate' || x.tool === 'flow_gate_2d');
  const other = d.steps.some((x) => /^(plate_|qpcr_|ihc_|wb_|gel_|survival_|tumour_|calcium_|multiplex_|bulk_|prot_)/.test(x.tool)) || (d.meta && d.meta.mode === 'regate' && !flow);
  const scrna = d.steps.some((x) => x.tool === 'scrna_process');
  const acts = done ? `<div class="stage-actions">${flow ? '<button class="btn" data-act="flow-board">Working board</button><button class="btn" data-act="adjust-gates">Adjust gates…</button>' : ''}${scrna ? '<button class="btn" data-act="scrna-board">Working board</button>' : ''}${other ? '<button class="btn" data-act="adjust-any">Adjust…</button>' : ''}
      <button class="btn" data-act="revise">Revise…</button><button class="btn" data-act="save-workflow">Save as workflow…</button>
      <span class="grow"></span><label class="switch"><input type="checkbox" id="adv-toggle" ${state.advanced ? 'checked' : ''}> Advanced</label></div>` : '';
  const plots = d.figures.length ? `<details class="methods-block"><summary>${icon('chevron-right', 15)}Diagnostic plots (${d.figures.length})</summary>${tabFigures(d)}</details>` : '';
  if (!body.querySelector('#step-cards') || body.dataset.run !== d.id) {
    body.dataset.run = d.id; body.dataset.rid = '';
    body.innerHTML = `${acts}<div class="slabel">Steps</div><div class="step-cards" id="step-cards"><p class="empty">Loading…</p></div>
      <div id="stats-block"></div>${plots}`;
    try { state.stepData = await api(`/api/runs/${encodeURIComponent(d.id)}/step-cards`); } catch (e) { state.stepData = { steps: [] }; }
  }
  drawStepCards(d);
}
// a step's thumbnail: its diagnostic figure, else a small summary of what it found (the stored per-sample values in
// the samples' colours, or the p-value); a step with neither shows no thumbnail at all
function stepThumb(d, s) {
  if (s.thumb) return `<div class="thumb"><img src="${esc(fileUrl(d.id, s.thumb))}" alt="" loading="lazy"></div>`;
  const m = s.summary;
  if (m && m.kind === 'p') return `<div class="thumb summary p" title="${esc(m.label || '')}"><div class="sum-range">${esc(m.text)}</div><div class="sum-label">${esc(m.label || 'the test')}</div></div>`;
  if (m && m.kind === 'values' && (m.values || []).length) {
    const top = m.unit === '%' ? 100 : Math.max(...m.values.map((v) => v.value)) * 1.1 || 1;
    const X = (v) => 4 + 92 * Math.min(1, Math.max(0, v / top));
    const dots = m.values.map((v, i) => `<circle cx="${X(v.value).toFixed(2)}" cy="${(13 + (i % 3 - 1) * 3).toFixed(1)}" r="3.2" fill="${esc(v.color || '#0072B2')}" stroke="#1D1D1F" stroke-width=".5"><title>${esc(v.sample)}: ${esc(fmtValue(v.value, m.unit))}</title></circle>`).join('');
    return `<div class="thumb summary" title="${esc(m.label)}: ${esc(m.values.map((v) => `${v.sample} ${fmtValue(v.value, m.unit)}`).join(', '))}">
      <svg viewBox="0 0 100 26" aria-hidden="true"><line x1="4" x2="96" y1="22" y2="22" stroke="currentColor" stroke-width=".6" opacity=".45"/>
        <line x1="4" x2="4" y1="19" y2="25" stroke="currentColor" stroke-width=".6" opacity=".45"/><line x1="96" x2="96" y1="19" y2="25" stroke="currentColor" stroke-width=".6" opacity=".45"/>${dots}</svg>
      <div class="sum-range">${esc(m.text)}</div><div class="sum-label">${esc(m.label)}</div></div>`;
  }
  return '';
}
function drawStepCards(d) {
  const sd = state.stepData || { steps: [] }, el = $('#step-cards');
  if (!el) return;
  const ed = state.edit && state.edit.current;
  const target = ed && ed.target && ed.target.stage === 'analysis' ? ed.target.step : null;
  const adv = state.advanced;
  el.innerHTML = sd.steps.length ? sd.steps.map((s, i) => {
    const e = s.edit || {};
    const editable = e.kind === 'threshold' && e.value != null;
    const changing = target && s.title === target;
    return `<div class="step-card ${changing ? 'being-changed' : ''} ${s.thumb || s.summary ? '' : 'no-thumb'}" data-step="${i}"${s.custom ? ` data-custom="${esc(s.custom.name)}" tabindex="0" role="button" aria-label="Custom step ${esc(s.custom.name)}: show its code"` : ''}>${changing ? '<span class="edit-label">Re-running…</span>' : ''}${s.custom ? customBadge() : ''}
      ${stepThumb(d, s)}
      <div class="sc-n">Step ${s.n}${s.subtitle ? `, ${esc(s.subtitle)}` : ''}</div><div class="sc-title">${esc(s.title)}</div>
      ${editable ? `<button type="button" class="sc-param editable" data-edit-step="${i}" title="Edit in place: a new version, without the model">${esc(s.param)} ${icon('pencil', 13)}</button>`
        : e.kind === 'polygon' ? `<button type="button" class="sc-param editable" data-act="adjust-gates">${esc(s.param)} ${icon('pencil', 13)}</button>`
          : e.kind === 'adjust' ? `<button type="button" class="sc-param editable" data-act="adjust-any">${esc(s.param || 'Adjust')} ${icon('pencil', 13)}</button>`
            : e.kind === 'threshold' ? `<button type="button" class="sc-param editable" data-act="adjust-gates">${esc(s.param)} ${icon('pencil', 13)}</button>`
              : `<div class="sc-param">${esc(s.param)}</div>`}
      ${adv ? `<div class="sc-adv"><button type="button" class="icon-btn small" data-adv="up" data-i="${i}" aria-label="Move step ${s.n} up">${icon('chevron-up', 14)}</button>
        <button type="button" class="icon-btn small" data-adv="down" data-i="${i}" aria-label="Move step ${s.n} down">${icon('chevron-down', 14)}</button>
        <button type="button" class="icon-btn small" data-adv="remove" data-i="${i}" aria-label="Remove step ${s.n}">${icon('trash-2', 14)}</button></div>` : ''}</div>`;
  }).join('') + (adv ? `<form class="step-card add" id="add-step-form"><div class="sc-n">New step</div><input name="title" placeholder="What to do, e.g. Gate B cells on CD19" required aria-label="New step">
      <input name="param" placeholder="Key parameter, e.g. CD19 > 500" aria-label="Key parameter"><button class="btn small">Add</button></form>` : '')
    : '<p class="empty">No recorded steps.</p>';
  if (adv && sd.steps.length) el.insertAdjacentHTML('afterend', '');
  const sb = $('#stats-block');
  if (sb) {
    const st = sd.statistics || {};
    sb.innerHTML = `<div class="stats-choice"><div class="slabel">Statistics</div>
      <p>${esc(st.sentence || '')}</p>
      ${st.design !== undefined ? `<div class="row"><label for="design-sel">Test</label><select id="design-sel"><option value="">Chosen from the labels${st.test ? ` (${esc(st.test)})` : ''}</option>
        ${Object.entries(DESIGNS).map(([k, l]) => `<option value="${k}">${esc(l)}</option>`).join('')}</select>
        <button type="button" class="btn" data-act="run-test" ${st.design || true ? '' : 'disabled'}>Run this test</button></div>` : ''}</div>
      ${adv ? `<div class="stage-actions"><button type="button" class="btn primary" data-act="redo-steps">Redo with these steps</button><span class="hint">Added, removed or reordered steps are redone by the agent, as a new version.</span></div>` : ''}`;
  }
}

// the plan checkpoint: step cards from the agent, parameters editable in place, Advanced to add/remove/reorder
function planThreshold(s) { const r = ((s.args || {}).rules || [])[0]; return r && typeof r.threshold === 'number' ? r : null; }
function drawPlan(d) {
  const P = state.plan, el = $('#plan-root');
  if (!el || !P) return;
  const st = chooseDesign((state.labels && state.labels.run === d.id && state.labels.rows) || {}, P.design);
  const stats = P.design ? st : (P.statistics || st);
  el.innerHTML = `<div class="checkpoint" role="status"><span class="bang">!</span><div class="grow"><b>Checkpoint: confirm the analysis plan</b>
      <div class="hint">${esc(d.review.note || d.review.help || 'Edit a key parameter in place; compute runs when you confirm.')}</div></div>
      <label class="switch"><input type="checkbox" id="adv-toggle" ${state.advanced ? 'checked' : ''}> Advanced</label></div>
    <div class="slabel">Proposed steps</div>
    <div class="step-cards">${P.steps.map((s, i) => { const r = planThreshold(s); return `<div class="step-card" data-pstep="${i}">
      <div class="thumb">${icon({ flow_gate: 'chart-scatter', flow_gate_2d: 'scan', flow_combine: 'layers', flow_metric: 'percent', flow_compensate: 'blend', compare_groups: 'sigma' }[s.tool] || 'circle-dot', 26)}</div>
      <div class="sc-n">Step ${i + 1}</div><div class="sc-title">${esc(s.title)}</div>
      ${r ? `<label class="sc-param editing">${esc(r.channel)} ${esc(r.op || '>')} <input type="number" step="any" data-plan-thr="${i}" value="${r.threshold}" aria-label="Cut for ${esc(s.title)}"></label>`
        : `<input type="text" class="sc-param-in" data-plan-param="${i}" value="${esc(s.param || '')}" aria-label="Key parameter of ${esc(s.title)}">`}
      ${state.advanced ? `<div class="sc-adv"><button type="button" class="icon-btn small" data-plan="up" data-i="${i}" aria-label="Move step ${i + 1} up">${icon('chevron-up', 14)}</button>
        <button type="button" class="icon-btn small" data-plan="down" data-i="${i}" aria-label="Move step ${i + 1} down">${icon('chevron-down', 14)}</button>
        <button type="button" class="icon-btn small" data-plan="remove" data-i="${i}" aria-label="Remove step ${i + 1}">${icon('trash-2', 14)}</button></div>` : ''}</div>`; }).join('')}
      ${state.advanced ? `<form class="step-card add" id="add-step-form"><div class="sc-n">New step</div><input name="title" placeholder="What to do" required aria-label="New step"><input name="param" placeholder="Key parameter" aria-label="Key parameter"><button class="btn small">Add</button></form>` : ''}</div>
    <div class="stats-choice"><div class="slabel">Statistics</div><p id="plan-stats">${esc(stats.sentence || '')}</p>
      <div class="row"><label for="plan-design">Test</label><select id="plan-design"><option value="">Chosen from the labels${(P.statistics || {}).test ? ` (${esc(P.statistics.test)})` : ''}</option>
      ${Object.entries(DESIGNS).map(([k, l]) => `<option value="${k}" ${P.design === k ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></div></div>
    <div class="stage-actions"><button type="button" class="btn primary big" data-act="plan-confirm">Confirm plan</button>
      <button type="button" class="btn" data-act="plan-reject">Send back…</button><span class="hint">Compute runs when you confirm.</span></div>`;
}
async function planAct(t) {
  const P = state.plan, d = state.run;
  if (t.dataset.plan) {
    const i = +t.dataset.i, st = P.steps;
    if (t.dataset.plan === 'remove') st.splice(i, 1);
    if (t.dataset.plan === 'up' && i > 0) [st[i - 1], st[i]] = [st[i], st[i - 1]];
    if (t.dataset.plan === 'down' && i < st.length - 1) [st[i + 1], st[i]] = [st[i], st[i + 1]];
    return drawPlan(d);
  }
  if (t.dataset.act === 'plan-confirm') {
    await api(`/api/runs/${encodeURIComponent(d.id)}/review`, { method: 'POST', json: { decision: 'adjust', steps: P.steps, statistics: { design: P.design || null }, comment: '' } });
    toast('Plan confirmed. The analysis runs now.'); state.plan = null;
    setTimeout(() => loadRun(d.id), 300); return;
  }
  if (t.dataset.act === 'plan-reject') {
    const c = await askText('What should change in the plan? The agent reads this and proposes it again.', { okLabel: 'Send back' });
    if (!c) return;
    await api(`/api/runs/${encodeURIComponent(d.id)}/review`, { method: 'POST', json: { decision: 'reject', comment: c } });
    toast('Sent back to the agent.'); setTimeout(() => loadRun(d.id), 300);
  }
}

// ---- Results (§3.4)
async function stageResults(body, d, fresh) {
  await window.BAResults.stage(body, d, fresh);                        // finding cards (results.js)
  if (d.status === 'finished') reproductionCard(body, d.id);   // a paper reproduction (public.js): its comparison on top
  if (d.status === 'finished') biomanagerCard(body, d.id);     // made from a BioManager experiment: send the report back
}

// the page's handlers and hooks of this part, installed by app.js where they always were (same order)
function installRunstages() {
  document.addEventListener('change', (e) => {
    const tr = e.target.closest('#labels-table tr[data-sample]');
    if (tr) { readLabelRow(tr); drawLabelsKeepFocus(); }
  });
  document.addEventListener('input', (e) => {
    const tr = e.target.closest('#labels-table tr[data-sample]');
    if (tr) { readLabelRow(tr); const c = chooseDesign(state.labels.rows); const p = $('#label-choice p'); if (p) p.textContent = c.sentence; }
  });
  document.addEventListener('mousedown', (e) => { const w = e.target.closest('.plate.paint .well[data-sample]'); if (!w) return; e.preventDefault(); painting = true; paintWell(w); });
  document.addEventListener('mouseover', (e) => { if (!painting) return; const w = e.target.closest('.plate.paint .well[data-sample]'); if (w) paintWell(w); });
  document.addEventListener('mouseup', () => { if (painting) { painting = false; drawLabels(state.run); } });
  document.addEventListener('keydown', (e) => { const w = e.target.closest && e.target.closest('.plate.paint .well[data-sample]'); if (w && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); paintWell(w); drawLabels(state.run); } });
  document.addEventListener('change', (e) => {
    if (e.target.id === 'adv-toggle') { state.advanced = e.target.checked; if (state.run) { if (state.plan) state.plan.advanced = state.advanced; const b = $('#run-body'); if ($('#plan-root')) drawPlan(state.run); else drawStepCards(state.run); void b; } }
  });
  document.addEventListener('click', async (e) => {
    const t = e.target.closest('[data-edit-step],[data-adv],[data-act="run-test"],[data-act="redo-steps"],[data-act^="labels-"],[data-act="paint-add"],[data-paint],[data-plan],[data-act^="plan-"]');
    if (!t) return;
    e.stopPropagation();
    try {
      if (t.dataset.paint !== undefined) { state.labels.paint = t.dataset.paint; return drawLabels(state.run); }
      if (t.dataset.act && (t.dataset.act.startsWith('labels-') || t.dataset.act === 'paint-add')) return await labelsAct(t.dataset.act);
      if (t.dataset.plan !== undefined || (t.dataset.act || '').startsWith('plan-')) return await planAct(t);
      if (t.dataset.editStep !== undefined) {
        const s = state.stepData.steps[+t.dataset.editStep];
        const inp = document.createElement('span'); inp.className = 'sc-param editing';
        inp.innerHTML = `${esc(s.edit.channel)} ${esc(s.edit.op)} <input type="number" step="any" value="${s.edit.value}" aria-label="New cut for ${esc(s.title)}">`;
        t.replaceWith(inp);
        const i = inp.querySelector('input'); i.focus(); i.select();
        i.addEventListener('keydown', async (k) => {
          if (k.key === 'Escape') return drawStepCards(state.run);
          if (k.key !== 'Enter') return;
          const v = Number(i.value);
          if (!Number.isFinite(v) || v === s.edit.value) return drawStepCards(state.run);
          await sendTurn(`Set the ${s.edit.gate} cut to ${v}`, 'analysis', 'change');
        });
        i.addEventListener('blur', () => setTimeout(() => { if (document.activeElement !== i && $('.sc-param.editing')) drawStepCards(state.run); }, 150));
        return;
      }
      if (t.dataset.adv) {
        const st = state.stepData.steps, i = +t.dataset.i;
        if (t.dataset.adv === 'remove') st.splice(i, 1);
        if (t.dataset.adv === 'up' && i > 0) [st[i - 1], st[i]] = [st[i], st[i - 1]];
        if (t.dataset.adv === 'down' && i < st.length - 1) [st[i + 1], st[i]] = [st[i], st[i + 1]];
        st.forEach((s, k) => { s.n = k + 1; }); state.stepsEdited = true;
        return drawStepCards(state.run);
      }
      if (t.dataset.act === 'run-test') {
        const design = $('#design-sel').value || null;
        await api(aurl(akey(), '/statistics'), { method: 'POST', json: { design } });
        toast('Running the test as a new version (no model)…'); return startEditPolling();
      }
      if (t.dataset.act === 'redo-steps') {
        await api(aurl(akey(), '/plan'), { method: 'POST', json: { steps: state.stepData.steps.map((s) => ({ title: s.title, param: s.param, tool: s.tool })) } });
        toast('The agent redoes the analysis with these steps, as a new version.'); return startEditPolling();
      }
    } catch (err) { toast(String(err.message || err), true); }
  }, true);
  document.addEventListener('submit', (e) => {
    if (e.target.id === 'add-step-form') {
      e.preventDefault(); e.stopPropagation();
      const f = e.target;
      if (state.plan && $('#plan-root')) { state.plan.steps.push({ id: `n${Date.now()}`, tool: 'agent_step', args: {}, title: f.title.value.trim(), param: f.param.value.trim() }); return drawPlan(state.run); }
      const st = state.stepData.steps; st.push({ n: st.length + 1, title: f.title.value.trim(), param: f.param.value.trim(), icon: 'plus', edit: null, tool: 'new' });
      state.stepsEdited = true; drawStepCards(state.run);
    }
  }, true);
  document.addEventListener('input', (e) => {
    if (!state.plan) return;
    if (e.target.dataset.planThr !== undefined) { const s = state.plan.steps[+e.target.dataset.planThr]; const r = planThreshold(s); if (r && e.target.value !== '') { r.threshold = Number(e.target.value); s.param = `${r.channel} ${r.op || '>'} ${e.target.value}`; } }
    if (e.target.dataset.planParam !== undefined) state.plan.steps[+e.target.dataset.planParam].param = e.target.value;
  });
  document.addEventListener('change', (e) => { if (e.target.id === 'plan-design' && state.plan) { state.plan.design = e.target.value; drawPlan(state.run); } });
  document.addEventListener('click', (e) => {
    const t = e.target.closest('[data-act="open-report"]');
    if (!t) return;
    e.stopPropagation();
    const det = $('#report-details');
    if (det) { det.open = true; det.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
  }, true);
  document.addEventListener('toggle', (e) => {
    if (e.target.id === 'methods-details' && e.target.open && !$('#methods-root')) tabMethods($('#methods-slot'), state.run);
  }, true);
  document.addEventListener('click', (e) => {
    const b = e.target.closest('.cite-num[data-cite]');
    if (b) { e.preventDefault(); e.stopPropagation(); openCite(b, state.run.id); }
  }, true);
}

export { installRunstages, stageAnalysis, stageLabel, stageRaw, stageResults, stepThumb };
