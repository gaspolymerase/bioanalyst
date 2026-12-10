// The analysis bench: the Analysis stage of a finished analysis (design system 2, "Analysis (stage 3): the bench").
//
//   Steps (left)  |  Result of the selected step (centre)  |  Adjust (right)
//
// Steps are the analysis's recorded steps in bench words (GET /api/runs/{id}/bench, from the step registry). Selecting
// one shows its own figure or table large in the centre and its parameters in Adjust: plain names, units, valid ranges,
// the default and one sentence each (the code name only in a tooltip). Changing a parameter runs a dry run of the
// analysis from that step (POST .../bench/preview: nothing is saved) and redraws the centre with Before / After; the
// effect on the key numbers, the report's numbers and the tests is shown before -> after; "Apply as new version" makes
// the version through the existing versioning (regate). The docked composer, while on Analysis, takes the scientist's
// words ("the events look too many") and returns a suggestion: which step and parameters to change and why, checked
// against the ranges and already dry-run here, with Apply and Dismiss ("change it for me" applies it, still as a new
// version that can be undone). A flow analysis keeps its working board inside the bench (bench_flow.js): the gating
// hierarchy as steps, the plot types and gate dragging in the centre, the gate's settings and effect in Adjust.
import { icon } from './icons.js';
import { withEnvConfirm } from './environment.js';
import { registerStageHandler, setContext } from './composer.js';
import { flowSetup, flowResult, flowAdjust, flowHints, flowStepDecor, flowTeardown, flowRun } from './bench_flow.js';
import { addStepsHtml, bindAddSteps } from './bench_addsteps.js';   // steps the words ask for, added as a new version

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const enc = encodeURIComponent;
const MEM = 'ba.bench.step.';

const CHOICE_WORDS = {
  two_group: 'Two groups', multi_group: 'Several groups', paired: 'Paired', repeated: 'Repeated measures',
  rolling_ball: 'Rolling ball', border_median: 'Border median', linear: 'Linear', none: 'None', auto: 'Automatic',
  auto_batch: 'One for the batch', auto_image: 'Per image', valley: 'Density valley', tmm: 'TMM',
  median_ratio: 'Median ratio', moderated_t: 'Moderated t', nb_glm: 'Negative binomial', welch: 'Welch t', voom: 'voom',
  trend: 'limma-trend', '4pl': '4PL', '5pl': '5PL', quadratic: 'Quadratic', lw2_half: 'L × W² / 2', pi6_lw2: 'π/6 × L × W²',
  pi6_lw_15: 'π/6 × (L × W)^1.5', given: 'As given', correlation: 'Correlation image', mean: 'Mean image', labels: 'Label image',
  grid: 'Grid', whole_field: 'Whole field', rolling: 'Rolling', period: 'Fixed period', zscore: 'z-score', wilcoxon: 'Wilcoxon',
  relative: 'Relative', absolute: 'Absolute', inhibition: 'Inhibition', activation: 'Activation', recovery: 'Recovery',
  standards: 'Standards', percentile: 'Percentile', any_group: 'Any group', all_groups: 'Every group', total: 'In total',
  flag: 'Keep and flag', filter: 'Remove', downshift: 'Downshift', knn: 'Nearest neighbours', gsea: 'GSEA', ora: 'Over-representation',
  km: 'Kaplan-Meier', identity: 'Identity', log: 'Log', rank: 'Rank', slope: 'Slope', intercept: 'Intercept', delta: 'Change from day 0',
  ratio: 'T/C ratio', pchip: 'Monotone spline', southern: 'Southern', piecewise_loglinear: 'Piecewise log-linear', livak: 'Livak',
  pfaffl: 'Pfaffl', qbase: 'qbase', sample: 'Sample', image: 'Image', cell: 'Cell', nucleus: 'Nucleus', ring: 'Ring',
  max: 'Maximum', median: 'Median', integrated: 'Integrated', on: 'On', off: 'Off', rout: 'ROUT', grubbs: 'Grubbs',
  increase: 'Increase', decrease: 'Decrease', log10: 'Log10', asinh: 'Asinh', polynomial: 'Polynomial', gaussian: 'Gaussian',
  sum: 'Sum', edf: 'Extended depth of field', objects: 'Objects', nuclei: 'Nuclei', marker: 'Marker', cells: 'Cells',
};
export const choiceWord = (v) => (v == null ? 'Default' : CHOICE_WORDS[v] || String(v).replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase()));
export function fmt(v, unit = '') {
  if (v == null || v === '') return '–';
  if (typeof v === 'boolean') return v ? 'Yes' : 'No';
  if (typeof v === 'string') return v;
  if (Array.isArray(v)) return v.map((x) => fmt(x)).join(', ');
  if (typeof v === 'object') return Object.entries(v).slice(0, 6).map(([k, x]) => `${k} ${fmt(x)}`).join(', ');
  if (!Number.isFinite(v)) return '–';
  if (unit === '%') return v.toFixed(1);
  if (Number.isInteger(v)) return Math.abs(v) >= 10000 ? v.toLocaleString() : String(v);
  const a = Math.abs(v);
  if (a >= 1000) return Math.round(v).toLocaleString();
  if (a >= 10) return v.toFixed(1);
  if (a >= 0.01) return String(Number(v.toPrecision(3)));
  if (v === 0) return '0';
  return v.toExponential(1);
}
const withUnit = (v, unit) => `${fmt(v, unit)}${unit && unit !== '%' && fmt(v, unit) !== '–' ? ` ${unit}` : unit === '%' && fmt(v, unit) !== '–' ? '%' : ''}`;
const ptxt = (p) => (p == null ? '–' : p < 0.001 ? '< 0.001' : String(Number(Number(p).toPrecision(2))));

// ------------------------------------------------------------------ state (one bench on screen at a time)
const B = {
  ctx: null, run: null, doc: null, sel: null, err: null,
  edits: {},          // step id -> {param: value} (the dry run's values, nothing saved)
  previews: {},       // step id -> the last dry run's result
  pending: {},        // step id -> {progress} while a dry run runs
  view: {},           // step id -> 'before' | 'after'
  fig: {},            // step id -> {entity, kind}
  suggestion: null,   // {step, changes, words, reason, via, note, all, dropped, autoApply}
  answer: null,       // the composer's words got no suggestion: {text, answer, note}
  seq: 0, timer: null, drawer: false, unregister: null,
};
export const bench = B;
// Hooks for analyses built by hand and for who decides (manual.js, whodecides.js): each is optional and returns html,
// or true when it drew the pane itself. after(s): a small control beside a step row; foot(B): the step list's footer;
// result(el, s) / adjust(el, s): take over a pane; adjustTop(s): above the Adjust content; apply(s, params): apply a
// change in place (a manual analysis) instead of a new version; words(text): the composer's words.
export const hooks = {};
// per-step actions other modules add (qpcrtable.js, notebook.js): {test(step, bench) -> bool, html(step) -> button
// HTML}; drawn in the result's tool bar of every step they accept. Each module handles its own buttons' clicks.
export const stepActions = [];
function stepActionsHtml(s) {
  return stepActions.filter((a) => { try { return a.test(s, B); } catch { return false; } }).map((a) => a.html(s, B)).join('');
}

export function wantsBench(d) {
  const f = (d && d.files) || [];
  if (d && f.includes('manual.json') && f.includes('meta.json')) return true;      // built by hand: open or finished
  return !!(d && d.status === 'finished' && f.includes('trajectory.jsonl') && f.includes('meta.json'));
}

export async function mountBench(body, ctx) {
  const d = ctx.run;
  const acol = body.closest('.acol');
  if (acol) acol.classList.add('wide', 'bench-wide');
  B.ctx = ctx;
  const same = B.run === d.id && body.querySelector('#bench');
  if (same) { sizeBench(); return; }
  flowTeardown();
  Object.assign(B, { run: d.id, doc: null, sel: null, err: null, edits: {}, previews: {}, pending: {}, view: {}, fig: {},
    suggestion: null, answer: null, drawer: false });
  if (hooks.mounting) hooks.mounting();
  body.dataset.run = d.id; body.dataset.rid = '';
  body.innerHTML = `<section class="bench" id="bench" aria-label="Analysis bench"><p class="bench-empty">Reading the analysis's steps…</p></section>`;
  if (!B.unregister) {
    // the docked composer (composer.js) on Analysis: words become a suggestion while the bench is on screen; with
    // attachments, or with no bench (a running analysis), the message goes to the default chat and revise flow
    const onBench = () => !!document.querySelector('#bench .bench-grid') && !!B.doc && (B.doc.steps.length > 0 || !!B.doc.manual);
    B.unregister = registerStageHandler('analysis', {
      placeholder: () => (hooks.placeholder && hooks.placeholder()) || (onBench() ? 'Say what looks wrong or what you want, e.g. “the events look too many”' : 'Ask or change this analysis'),
      contextLabel: (c) => (onBench() && c.label ? `Analysis, ${c.label}` : 'Analysis'),
      onSubmit: async (text, attachments) => {
        if (!onBench() || (attachments || []).length) return false;
        if (hooks.words && await hooks.words(text)) return true;
        await askBench(text);
        return true;
      },
    });
  }
  sizeBench();
  try { B.doc = await ctx.api(`/api/runs/${enc(d.id)}/bench`); } catch (e) {
    B.err = e.message;
    const el = document.querySelector('#bench');
    if (el) el.innerHTML = `<div class="bench-error"><p>The steps could not be read: ${esc(e.message)}</p></div>`;
    return;
  }
  if (B.run !== d.id) return;
  if (B.doc.flow) {
    try { await flowSetup(B); } catch (e) { ctx.toast(`The flow plots could not be built: ${e.message}`, true); }
  }
  B.sel = (B.doc.manual ? null : recallStep()) || defaultStep();
  drawBench();
  if (hooks.mounted) hooks.mounted();
}

function defaultStep() {
  const st = B.doc.steps;
  if (B.doc.manual && st.length) return st[st.length - 1].id;        // built by hand: the step just made
  if (B.doc.flow) {                                 // a flow analysis opens on the gate of the population it reports
    const gates = st.filter((s) => s.op === 'flow_gate' || s.op === 'flow_gate_2d');
    const metric = st.find((s) => s.op === 'flow_metric');
    const g = (metric && gates.find((s) => s.population === metric.population)) || gates[gates.length - 1];
    if (g) return g.id;
  }
  return (st.find((s) => s.status === 'attn' && s.adjustable) || st.find((s) => s.kind === 'analysis' && s.adjustable && (s.figures || []).length)
    || st.find((s) => s.adjustable) || st[0] || {}).id;
}
function memKey() { return MEM + (B.ctx.akey || B.run); }
function rememberStep() {
  const s = step();
  try { if (s) localStorage.setItem(memKey(), JSON.stringify({ op: s.op, name: s.name })); } catch { /* private window */ }
}
function recallStep() {
  try {
    const v = JSON.parse(localStorage.getItem(memKey()) || 'null');
    if (!v) return null;
    const s = B.doc.steps.find((x) => x.op === v.op && x.name === v.name) || B.doc.steps.find((x) => x.op === v.op);
    return s ? s.id : null;
  } catch { return null; }
}
const step = (id = B.sel) => (B.doc ? B.doc.steps.find((s) => s.id === id) : null);

// the bench fills what is visible of the stage, down to the docked composer; its panes scroll on their own
function sizeBench() {
  const el = document.querySelector('#bench');
  if (!el) return;
  const sc = el.closest('.ascroll');
  const top = el.getBoundingClientRect().top;
  const bottom = sc ? sc.getBoundingClientRect().bottom : window.innerHeight;
  el.style.height = `${Math.max(460, Math.round(bottom - top - 4))}px`;
}

// ------------------------------------------------------------------ layout
function drawBench() {
  const el = document.querySelector('#bench');
  if (!el || !B.doc) return;
  if (!el.querySelector('.bench-grid')) {
    el.innerHTML = `<div class="bench-grid ${B.drawer ? 'drawer-open' : ''}">
      <nav class="bench-steps" aria-label="Steps"><div class="bp-head"><h2 class="bp-title">Steps</h2><span class="bp-meta" id="bench-meta"></span></div>
        <ol class="bs-list" id="bench-steps" role="listbox" aria-label="Steps of this analysis"></ol>
        <div class="bs-foot" id="bench-foot"></div></nav>
      <section class="bench-result" aria-label="Result of the selected step" id="bench-result"></section>
      <aside class="bench-adjust" aria-label="Adjust" id="bench-adjust"></aside>
      <div class="bench-scrim" data-bench="drawer-close" aria-hidden="true"></div>
    </div>`;
  }
  sizeBench();
  drawSteps();
  drawResult();
  drawAdjust();
  drawBanner();
  const s = step();
  setContext({ stage: 'analysis', step: s && s.id, op: s && s.op, label: s && s.name });
}

function statusMark(s) {
  if (B.edits[s.id] && Object.keys(B.edits[s.id]).length) return `<span class="bs-mark edited" title="Changed in a dry run, not applied">${icon('circle-dot', 14)}<span class="sr">changed, not applied</span></span>`;
  if (s.status === 'attn') return `<span class="bs-mark attn" title="${esc((s.findings[0] || {}).message || 'Needs a look')}">${icon('circle-alert', 14)}<span class="sr">needs a look</span></span>`;
  if (s.status === 'noted') return `<span class="bs-mark noted" title="${esc((s.findings[0] || {}).message || '')}">${icon('info', 14)}<span class="sr">noted</span></span>`;
  return `<span class="bs-mark ok">${icon('check', 14)}<span class="sr">done</span></span>`;
}
function drawSteps() {
  const el = document.querySelector('#bench-steps');
  if (!el) return;
  const steps = B.doc.steps;
  document.querySelector('#bench-meta').textContent = `${steps.length} steps`;
  el.innerHTML = steps.map((s) => {
    const fx = B.doc.flow ? flowStepDecor(s) : null;
    const on = s.id === B.sel;
    const after = hooks.after ? hooks.after(s) : '';
    return `<li role="option" aria-selected="${on}" class="${after ? 'has-after' : ''}"><button type="button" class="bs-step ${on ? 'on' : ''} kind-${esc(s.kind)} ${fx && fx.depth ? `depth-${Math.min(fx.depth, 6)}` : ''}" data-step="${esc(s.id)}"
        title="${esc(s.op === 'output' ? '' : `Step ${s.n}: ${s.op}`)}">
      <span class="bs-n">${s.n}</span>
      <span class="bs-body"><span class="bs-name">${esc(s.name)}</span>
        ${s.summary ? `<span class="bs-sum">${esc(s.summary)}</span>` : ''}
        ${s.ran_words ? `<span class="bs-ran">${esc(s.ran_words[0].toUpperCase() + s.ran_words.slice(1))}</span>` : ''}</span>
      ${fx && fx.pct != null ? `<span class="bs-pct num" title="% of parent in ${esc(fx.sample)}">${esc(fmt(fx.pct, '%'))}%</span>` : ''}
      ${statusMark(s)}</button>${after}</li>`;
  }).join('') + (hooks.listEnd ? hooks.listEnd(B) : '');
  const foot = document.querySelector('#bench-foot');
  foot.innerHTML = hooks.foot ? hooks.foot(B) : `${B.doc.assay === 'scrna' ? '<button type="button" class="btn quiet small" data-act="scrna-board">Cluster board</button>' : ''}
    <button type="button" class="btn quiet small" data-act="revise">Revise with the agent…</button>
    <button type="button" class="btn quiet small" data-act="save-workflow">Save as workflow…</button>`;
}

// ------------------------------------------------------------------ the result pane
function figGroups(s, pv) {
  const figs = (s.figures || []).map((f) => ({ id: f.id, label: f.label, before: f.path, after: null }));
  for (const f of (pv && pv.figures) || []) {
    const got = figs.find((x) => x.id === f.id);
    if (got) got.after = f.after; else figs.push({ id: f.id, label: f.label, before: f.before, after: f.after });
  }
  for (const f of figs) {
    const parts = f.id.split('/').filter((p) => p !== 'fig');
    const own = (s.figures || []).find((x) => x.id === f.id);
    f.tab = f.tab || (own && own.tab) || null;      // the server names a figure by what it shows ("Cell types")
    f.kind = f.tab || (parts.length > 1 ? parts[parts.length - 1] : f.id);
    f.entity = f.tab ? '' : parts.slice(1, -1).join(' ') || '';
  }
  return figs;
}
function drawResult() {
  const el = document.querySelector('#bench-result');
  const s = step();
  if (!el) return;
  if (hooks.result && hooks.result(el, s)) return;
  if (!s) { el.innerHTML = '<p class="bench-empty">No recorded steps.</p>'; return; }
  const pv = B.previews[s.id];
  const busy = B.pending[s.id];
  const hasAfter = !!(pv && ((pv.figures || []).some((f) => f.after) || (pv.key_numbers || []).length));
  const view = hasAfter ? (B.view[s.id] || 'after') : 'before';
  const head = `<div class="bp-head br-head"><div class="br-titles"><h2 class="bp-title">${esc(s.name)}</h2>
      <p class="br-sum">${esc(s.summary || (s.kind === 'setup' ? 'Set in Labels' : ''))}</p></div>
    <div class="br-tools">
      ${hasAfter ? `<div class="seg small br-view" role="group" aria-label="Before or after the change"><button type="button" data-bench-view="before" class="${view === 'before' ? 'on' : ''}" aria-pressed="${view === 'before'}">Before</button><button type="button" data-bench-view="after" class="${view === 'after' ? 'on' : ''}" aria-pressed="${view === 'after'}">After</button></div>` : ''}
      ${stepActionsHtml(s)}
      <button type="button" class="btn small bench-drawer-btn" data-bench="drawer" aria-controls="bench-adjust">${icon('sliders-horizontal', 14)}Adjust</button>
    </div></div>`;
  if (B.doc.flow && flowRun(s)) {
    if (!el.querySelector('.br-flow') || el.dataset.step !== s.id) {
      el.dataset.step = s.id;
      el.innerHTML = `${head}<div class="br-body br-flow" id="br-flow"></div>`;
    } else el.querySelector('.br-head').outerHTML = head;
    flowResult(document.querySelector('#br-flow'), s, B, { view, preview: pv });
    return;
  }
  el.dataset.step = s.id;
  const figs = figGroups(s, pv);
  let figHtml = '';
  if (figs.length) {
    const pick = B.fig[s.id] || {};
    const entities = [...new Set(figs.map((f) => f.entity))];
    const entity = entities.includes(pick.entity) ? pick.entity : entities[0];
    const kinds = [...new Set(figs.filter((f) => f.entity === entity).map((f) => f.kind))];
    const kind = kinds.includes(pick.kind) ? pick.kind : kinds[0];
    const f = figs.find((x) => x.entity === entity && x.kind === kind) || figs[0];
    const src = view === 'after' && f.after ? `/api/runs/${enc(B.run)}/bench/files/${f.after.split('/').map(enc).join('/')}` : f.before ? B.ctx.fileUrl(B.run, f.before) : null;
    const chooser = (entities.length > 1 ? (entities.length > 8
      ? `<label class="br-pick">Show <select data-bench-entity>${entities.map((e) => `<option value="${esc(e)}" ${e === entity ? 'selected' : ''}>${esc(e || 'All')}</option>`).join('')}</select></label>`
      : `<div class="br-chips" role="group" aria-label="Which one">${entities.map((e) => `<button type="button" class="chip ${e === entity ? 'on' : ''}" data-bench-entity="${esc(e)}" aria-pressed="${e === entity}">${esc(e || 'All')}</button>`).join('')}</div>`) : '')
      + (kinds.length > 1 ? `<div class="seg small br-kinds" role="group" aria-label="Figure">${kinds.map((k) => `<button type="button" class="${k === kind ? 'on' : ''}" data-bench-kind="${esc(k)}" aria-pressed="${k === kind}">${esc(choiceWord(k))}</button>`).join('')}</div>` : '');
    const note = view === 'after' && f.after ? '<span class="br-dry">After the change, a dry run: nothing is saved</span>' : view === 'after' && !f.after ? '<span class="br-dry">This figure is not redrawn by the change</span>' : '';
    figHtml = `<div class="br-fig-tools">${chooser}</div>
      <figure class="br-fig ${view === 'after' && f.after ? 'after' : ''}">${src ? `<img src="${esc(src)}" alt="${esc(f.label)}">` : '<p class="bench-empty">No figure.</p>'}
        <figcaption>${esc(f.label)} ${note}</figcaption></figure>`;
  }
  const table = keyTable(s, pv, view, !figs.length);
  const findings = (s.findings || []).length ? `<div class="br-sec"><h3 class="ba-h">Findings</h3><ul class="br-findings">${s.findings.map((f) => `<li class="sev-${esc(f.severity)}">${icon('circle-alert', 14)}<span>${esc(f.message)}${f.acknowledged ? `<span class="br-ack">Handled: ${esc(f.acknowledged)}</span>` : ''}</span></li>`).join('')}</ul></div>` : '';
  const files = s.op === 'output' ? `<div class="br-sec"><h3 class="ba-h">Files</h3><ul class="br-files">${(s.files || []).map((f) => `<li><a href="${esc(B.ctx.fileUrl(B.run, f))}" target="_blank" rel="noopener">${icon('file', 14)}<span class="path">${esc(f)}</span></a></li>`).join('')}</ul></div>` : '';
  const custom = s.op === 'custom_step' ? `<div class="br-sec"><button type="button" class="btn small" data-custom="${esc((s.args || {}).name || '')}">${icon('code', 14)}Show the step's code</button></div>` : '';
  const empty = !figs.length && !table && !findings && !files && !custom
    ? `<p class="bench-empty">${s.kind === 'setup' ? 'This step records what the sheet says; change it in Labels.' : 'This step draws no figure and stores no key number of its own.'}</p>` : '';
  el.innerHTML = `${head}<div class="br-body">${busy ? progressBar(busy) : ''}${figHtml}${table}${findings}${files}${custom}${empty}</div>`;
  widths(el);
  // 3-D steps: the stack and its objects in the 3-D viewer (viewer3d.js), with the marks and the movies; a movie step
  // shows its movie
  if (/^ihc3d_|^render_movie$/.test(s.op)) {
    const base = B.ctx.base || B.ctx.fileUrl(B.run, '_').replace(/\/runs\/.*$/, '');
    import('./viewer3d.js').then((m) => m.attachBench(el.querySelector('.br-body'), s, { run: B.run, api: B.ctx.api, base, icon,
      toast: B.ctx.toast, go: B.ctx.go, loadRuns: B.ctx.loadRuns })).catch((e) => console.warn('3-D view:', e));
  }
}
// the CSP allows no inline style attributes: widths travel as data-w and are set through the CSSOM
function widths(root) { root.querySelectorAll('[data-w]').forEach((x) => { x.style.width = `${x.dataset.w}%`; }); }
function progressBar(p) {
  const g = p.progress || {};
  const frac = g.total ? Math.min(1, g.done / g.total) : 0;
  return `<div class="br-progress" role="status"><div class="br-progress-bar"><span data-w="${(frac * 100).toFixed(0)}"></span></div>
    <span>Dry run${g.total ? `: ${esc(g.step || 'step')} (${Math.min(g.done + 1, g.total)} of ${g.total})` : '…'}</span></div>`;
}
function keyTable(s, pv, view, large) {
  const rows = (pv && pv.key_numbers) || s.key_numbers || [];
  if (!rows.length) return '';
  const after = !!pv;
  const blocks = rows.map((k) => {
    const unit = k.unit || '';
    if (k.agg !== 'each') {
      return `<tr class="kt-agg"><th scope="row">${esc(k.label[0].toUpperCase() + k.label.slice(1))}${k.agg === 'mean' ? ' <span class="hint">mean</span>' : ''}</th>
        <td class="num">${esc(withUnit(k.before, unit))}</td>${after ? `<td class="num ${k.after !== k.before ? 'chg' : ''}">${esc(withUnit(k.after, unit))}</td>` : ''}</tr>`;
    }
    const shown = (k.rows || []).slice(0, large ? 40 : 12);
    return `<tr class="kt-group"><th colspan="${after ? 3 : 2}" scope="colgroup">${esc(k.label[0].toUpperCase() + k.label.slice(1))}${unit ? ` <span class="hint">${esc(unit)}</span>` : ''}</th></tr>`
      + shown.map((r) => `<tr><th scope="row" class="kt-name">${esc(r.name)}</th><td class="num">${esc(fmt(r.before, unit))}</td>${after ? `<td class="num ${r.after !== r.before ? 'chg' : ''}">${esc(fmt(r.after, unit))}</td>` : ''}</tr>`).join('')
      + ((k.rows || []).length > shown.length || k.more ? `<tr><td colspan="${after ? 3 : 2}" class="hint">and ${(k.rows.length - shown.length) + (k.more || 0)} more</td></tr>` : '');
  }).join('');
  return `<div class="br-sec"><h3 class="ba-h">${after ? 'Key numbers, before and after' : 'Key numbers'}</h3>
    <table class="kt ${large ? 'large' : ''}"><thead><tr><th></th><th class="num">${after ? 'Before' : 'Value'}</th>${after ? '<th class="num">After</th>' : ''}</tr></thead><tbody>${blocks}</tbody></table></div>`;
}

// ------------------------------------------------------------------ the Adjust pane
function paramControl(s, p) {
  const id = `bp-${s.id}-${p.key.replace(/[^a-z0-9]/gi, '_')}`;
  const edits = B.edits[s.id] || {};
  const v = p.key in edits ? edits[p.key] : p.value;
  const tip = `${p.key}${p.default != null ? `; default ${fmt(p.default)}` : ''}`;
  const unit = p.unit ? `<span class="bp-unit">${esc(p.unit)}</span>` : '';
  const changed = p.key in edits;
  let ctl = '';
  if (p.values) {
    ctl = `<p class="bp-perrun">${esc(Array.isArray(p.values) ? p.values.map((x) => fmt(x)).join(', then ') : fmt(p.values))}</p>`;
  } else if (p.type === 'choice' || (p.type === 'text' && (p.choices || []).length)) {
    const ch = p.choices || [];
    ctl = ch.length <= 3
      ? `<div class="seg small bp-seg" role="group" aria-labelledby="${id}-l">${ch.map((c) => `<button type="button" data-bp="${esc(p.key)}" data-val="${esc(JSON.stringify(c))}" class="${String(c) === String(v ?? p.default) ? 'on' : ''}" aria-pressed="${String(c) === String(v ?? p.default)}">${esc(choiceWord(c))}</button>`).join('')}</div>`
      : `<select id="${id}" data-bp="${esc(p.key)}" data-kind="choice">${v == null && p.default == null ? '<option value="">Default</option>' : ''}${ch.map((c) => `<option value="${esc(JSON.stringify(c))}" ${String(c) === String(v ?? p.default) ? 'selected' : ''}>${esc(choiceWord(c))}</option>`).join('')}</select>`;
  } else if (p.type === 'boolean') {
    ctl = `<label class="switch bp-switch"><input type="checkbox" id="${id}" data-bp="${esc(p.key)}" data-kind="boolean" ${(v ?? p.default) ? 'checked' : ''}> ${(v ?? p.default) ? 'Yes' : 'No'}</label>`;
  } else if (p.type === 'number' || p.type === 'integer') {
    const words = (p.choices || []).filter((c) => typeof c === 'string');
    const isWord = typeof v === 'string';
    const num = typeof v === 'number' ? v : (typeof p.default === 'number' ? p.default : null);
    const lo = p.min, hi = p.max;
    const slider = lo != null && hi != null && hi / Math.max(lo, 1e-9) < 2000;
    const step = p.step || (p.type === 'integer' ? 1 : 'any');
    ctl = `<div class="bp-ctl">${slider ? `<input type="range" min="${lo}" max="${hi}" step="${step}" value="${num ?? lo}" data-bp="${esc(p.key)}" data-kind="range" aria-label="${esc(p.name)}" ${isWord ? 'disabled' : ''}>` : ''}
      <input type="number" id="${id}" class="num" ${lo != null ? `min="${lo}"` : ''} ${hi != null ? `max="${hi}"` : ''} step="${step}" value="${num ?? ''}" placeholder="${isWord ? esc(choiceWord(v)) : 'Default'}" data-bp="${esc(p.key)}" data-kind="number" aria-describedby="${id}-d" ${isWord ? 'disabled' : ''}>${unit}</div>
      ${words.length ? `<label class="bp-auto"><input type="checkbox" data-bp="${esc(p.key)}" data-kind="word" data-word="${esc(words[0])}" ${isWord ? 'checked' : ''}> ${esc(choiceWord(words[0]))}</label>` : ''}`;
  } else {
    ctl = `<p class="bp-perrun">${esc(fmt(v))}</p>`;
  }
  const range = p.min != null && p.max != null ? `Valid ${fmt(p.min)} to ${fmt(p.max)}${p.unit ? ` ${p.unit}` : ''}.` : '';
  const def = p.default != null && !p.values && !changed ? ` Default ${typeof p.default === 'string' ? choiceWord(p.default).toLowerCase() : fmt(p.default)}.` : '';
  const was = changed ? ` <span class="bp-was">Was ${esc(p.value == null ? 'default' : typeof p.value === 'string' ? choiceWord(p.value).toLowerCase() : fmt(p.value))}.</span>` : '';
  return `<div class="bp ${changed ? 'changed' : ''}" title="${esc(tip)}">
    <label class="bp-name" id="${id}-l" for="${id}">${esc(p.name)}</label>
    ${ctl}
    <p class="bp-does" id="${id}-d">${esc(p.does || '')} ${esc(range)}${esc(def)}${was}</p></div>`;
}
function drawAdjust() {
  const el = document.querySelector('#bench-adjust');
  const s = step();
  if (!el) return;
  if (hooks.adjust && hooks.adjust(el, s)) return;
  if (!s) { el.innerHTML = ''; return; }
  const sug = suggestionCard(s);
  const top = hooks.adjustTop ? hooks.adjustTop(s) : '';
  const tail = hooks.adjustTail ? hooks.adjustTail(s) : '';
  if (B.doc.flow && (s.op === 'flow_gate' || s.op === 'flow_gate_2d')) {
    if (!el.querySelector('.ba-flow') || el.dataset.step !== s.id) {
      el.dataset.step = s.id;
      el.innerHTML = `<div class="bp-head"><h2 class="bp-title">Adjust</h2><button type="button" class="icon-btn small bench-drawer-x" data-bench="drawer-close" aria-label="Close Adjust">${icon('x', 16)}</button></div>
        <div class="ba-body"><div id="ba-top">${top}</div><div id="ba-sug">${sug}</div><div class="ba-flow" id="ba-flow"></div><div id="ba-hints"></div><div id="ba-tail">${tail}</div></div>`;
      flowAdjust(document.querySelector('#ba-flow'), s, B);
    } else {
      document.querySelector('#ba-sug').innerHTML = sug;
      const t = document.querySelector('#ba-top'); if (t) t.innerHTML = top;
      const tl = document.querySelector('#ba-tail'); if (tl) tl.innerHTML = tail;
    }
    drawHints(s);
    return;
  }
  el.dataset.step = s.id;
  const adj = (s.params || []).filter((p) => p.adjustable || (p.values && sm(p)));
  const fixed = (s.params || []).filter((p) => !adj.includes(p) && p.type !== 'polygon');
  const edits = B.edits[s.id] || {};
  const dirty = Object.keys(edits).length > 0;
  const pv = B.previews[s.id];
  el.innerHTML = `<div class="bp-head"><h2 class="bp-title">Adjust</h2><button type="button" class="icon-btn small bench-drawer-x" data-bench="drawer-close" aria-label="Close Adjust">${icon('x', 16)}</button></div>
    <div class="ba-body">${top}${sug}
    ${adj.length ? `<div class="ba-sec ba-params">${adj.map((p) => paramControl(s, p)).join('')}</div>`
      : `<p class="ba-none">${s.kind === 'setup' ? 'Groups and exclusions are changed in Labels.' : s.op === 'output' ? 'The tables follow the steps above.' : 'Nothing in this step can be changed with a dry run. Say what you want in the composer and the agent can redo it.'}</p>`}
    ${fixed.length ? `<details class="ba-fixed"><summary>${icon('chevron-right', 14)}Set by the analysis (${fixed.length})</summary><dl>${fixed.map((p) => `<div title="${esc(p.key)}"><dt>${esc(p.name)}</dt><dd>${esc(p.values ? (Array.isArray(p.values) ? p.values.map((x) => fmt(x)).join(', then ') : fmt(p.values)) : p.value == null ? 'Default' : typeof p.value === 'string' && (p.choices || []).length ? choiceWord(p.value) : fmt(p.value))}</dd></div>`).join('')}</dl></details>` : ''}
    ${adj.some((p) => p.adjustable) ? `<div class="ba-sec ba-effect-sec"><h3 class="ba-h">Effect <span class="ba-status" id="ba-status">${esc(statusWords(s))}</span></h3>
      <div class="ba-effect" id="ba-effect">${effectHtml(s, pv)}</div></div>
    <div class="ba-actions"><button type="button" class="btn primary" data-bench="apply" ${dirty && pv && !B.pending[s.id] && !(pv.errors || []).length ? '' : 'disabled'}>${hooks.apply && B.doc.manual ? 'Apply' : 'Apply as new version'}</button>
      <button type="button" class="btn" data-bench="reset" ${dirty ? '' : 'disabled'}>Reset</button></div>
    <p class="ba-foot">${hooks.apply && B.doc.manual ? 'Changes run as a dry run first. Apply changes this step and runs the analysis again from the files; Undo takes it back.' : 'Changes run as a dry run first; nothing is saved until you apply. Apply makes a new version from the recorded steps, without the model, and the new version can be undone.'}</p>` : ''}
    <div id="ba-hints"></div>${tail}</div>`;
  drawHints(s);
}
// a parameter that differs between the runs of a merged step is shown with the others when it is a tunable kind
function sm(p) { return ['number', 'integer', 'choice', 'boolean'].includes(p.type); }
function statusWords(s) {
  const dirty = Object.keys(B.edits[s.id] || {}).length > 0;
  const pv = B.previews[s.id], p = B.pending[s.id];
  if (p) return 'Dry run…';
  if (!dirty) return '';
  if (!pv) return '';
  if (pv.error) return 'Not run';
  return `Dry run, ${pv.elapsed_s} s${pv.cached ? ' (kept)' : pv.resumed_step ? `, from ${pv.resumed_step.toLowerCase()}` : ''}, nothing saved`;
}
function effectHtml(s, pv) {
  const dirty = Object.keys(B.edits[s.id] || {}).length > 0;
  if (!dirty) return '<p class="ba-idle">Change a value to see its effect here, before anything is saved.</p>';
  if (B.pending[s.id] && !pv) return `<p class="ba-idle">Running the analysis again from this step…</p>`;
  if (!pv) return '';
  if (pv.error) return `<p class="ba-err">${esc(pv.error)}</p>`;
  const rows = [];
  for (const k of pv.key_numbers || []) {
    const lab = k.label[0].toUpperCase() + k.label.slice(1);
    if (k.agg !== 'each') rows.push(effRow(lab, k.before, k.after, k.unit));
    else {
      const ch = (k.rows || []).filter((r) => r.before !== r.after);
      if (!ch.length) rows.push(`<div class="eff-row same"><span>${esc(lab)}</span><span class="num">unchanged</span></div>`);
      for (const r of ch.slice(0, 4)) rows.push(effRow(`${lab}, ${r.name}`, r.before, r.after, k.unit));
      if (ch.length > 4) rows.push(`<p class="hint">and ${ch.length - 4} more ${esc(k.label)} change</p>`);
    }
  }
  const cap = (t) => String(t || '').replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase());
  const cited = (pv.cited || []).filter((c) => c.changed).slice(0, 5).map((c) => effRow(cap(c.label || c.id), c.before, c.after, c.unit, 'cited'));
  const tests = (pv.tests || []).map((t) => `<div class="eff-row test ${t.changed ? '' : 'same'}"><span>${esc(t.test || 'Test')}, ${esc(t.name)}</span><span class="num">p ${esc(ptxt(t.before))} → <b>${esc(ptxt(t.after))}</b></span></div>`);
  const fnew = ((pv.findings || {}).new || []).map((f) => `<div class="eff-find sev-${esc(f.severity)}">${icon('circle-alert', 13)}New: ${esc(f.message)}</div>`);
  const fgone = ((pv.findings || {}).gone || []).map((f) => `<div class="eff-find gone">${icon('check', 13)}Gone: ${esc(f.message)}</div>`);
  const errs = (pv.errors || []).length ? `<p class="ba-err">${esc(pv.errors.join('; '))}</p>` : '';
  return `${rows.join('')}${cited.length ? `<h4 class="eff-h">Numbers in the report</h4>${cited.join('')}` : ''}${tests.length ? `<h4 class="eff-h">Tests</h4>${tests.join('')}` : ''}${fnew.join('')}${fgone.join('')}${errs}
    ${!rows.length && !cited.length && !tests.length ? '<p class="ba-idle">No stored number changes.</p>' : ''}`;
}
function effRow(label, a, b, unit, cls = '') {
  const same = a === b;
  return `<div class="eff-row ${cls} ${same ? 'same' : ''}"><span>${esc(label)}</span><span class="num">${esc(withUnit(a, unit))} → <b>${esc(withUnit(b, unit))}</b></span></div>`;
}
function suggestionCard(s) {
  const g = B.suggestion;
  if (B.answer && (!g || g.step !== s.id)) {
    return `<div class="ba-sug answer" role="status"><div class="sug-h">${icon('message-square', 14)}<b>From your words</b><button type="button" class="icon-btn small" data-bench="answer-x" aria-label="Dismiss">${icon('x', 14)}</button></div>
      <p class="sug-q">“${esc(B.answer.text)}”</p><p>${esc(B.answer.answer || 'No step parameter answers that.')}</p>${B.answer.note ? `<p class="hint">${esc(B.answer.note)}</p>` : ''}
      ${addStepsHtml(B.answer)}
      <div class="ba-actions"><button type="button" class="btn small" data-bench="to-agent">${(B.answer.steps || []).length ? 'Ask the agent instead' : 'Ask the agent to redo it'}</button></div></div>`;
  }
  if (!g) return '';
  if (g.step !== s.id) {
    const t = step(g.step);
    return `<div class="ba-sug elsewhere"><span class="sug-tag">Suggested</span> A change to <button type="button" class="linkish" data-step="${esc(g.step)}">${esc(t ? t.name : 'another step')}</button>.</div>`;
  }
  const pv = B.previews[s.id];
  const ready = pv && !B.pending[s.id] && !pv.error && !(pv.errors || []).length;
  return `<div class="ba-sug" role="status"><div class="sug-h"><span class="sug-tag">Suggested</span><span class="hint">${g.via === 'model' ? 'by the model' : 'from the steps’ rules'}</span>
      <button type="button" class="icon-btn small" data-bench="dismiss" aria-label="Dismiss the suggestion">${icon('x', 14)}</button></div>
    ${g.text ? `<p class="sug-q">“${esc(g.text)}”</p>` : ''}
    <ul class="sug-ch">${Object.values(g.words || {}).map((w) => `<li>${esc(w)}</li>`).join('')}</ul>
    ${g.reason ? `<p class="sug-why">${esc(g.reason)}</p>` : ''}
    ${g.note ? `<p class="hint">${esc(g.note)}</p>` : ''}${(g.dropped || []).length ? `<p class="hint">${g.dropped.length} other suggestion${g.dropped.length === 1 ? '' : 's'} did not fit the ranges and ${g.dropped.length === 1 ? 'was' : 'were'} dropped.</p>` : ''}
    <div class="ba-actions"><button type="button" class="btn primary small" data-bench="apply" ${ready ? '' : 'disabled'}>${g.autoApply ? 'Applying…' : 'Apply as new version'}</button><button type="button" class="btn small" data-bench="dismiss">Dismiss</button></div></div>`;
}
function drawHints(s) {
  const el = document.querySelector('#ba-hints');
  if (!el) return;
  const hints = B.doc.flow && flowRun(s) ? flowHints(s) : [];
  el.innerHTML = hints.length ? `<div class="ba-sec ba-hintsec"><h3 class="ba-h">Suggestions</h3>${hints.map((h, i) => `<div class="ba-hint"><p>${esc(h.text || '')}</p>${h.label ? `<button type="button" class="btn small" data-bench-hint="${i}">${esc(h.label)}</button>` : ''}</div>`).join('')}</div>` : '';
  el._hints = hints;
}
function drawBanner() {
  const d = B.ctx.run, m = d.meta || {};
  const ch = (m.changes || []).find((c) => c.kind === 'bench_args');
  const el = document.querySelector('#bench-result .br-body');
  if (!ch || !el || el.querySelector('.br-banner')) return;
  el.insertAdjacentHTML('afterbegin', `<div class="br-banner" role="status">${icon('history', 14)}<span>This version: ${esc(ch.text || 'a parameter changed')}.</span>
    <button type="button" class="btn small" data-bench="undo">Undo</button></div>`);
}

// ------------------------------------------------------------------ dry runs
function schedule(s) {
  clearTimeout(B.timer);
  const seq = ++B.seq;
  const edits = B.edits[s.id] || {};
  if (!Object.keys(edits).length) { delete B.previews[s.id]; delete B.pending[s.id]; drawResult(); drawAdjust(); return; }
  B.timer = setTimeout(() => runPreview(s, edits, seq), 380);
  const st = document.querySelector('#ba-status'); if (st) st.textContent = 'Dry run…';
}
async function runPreview(s, params, seq, changes) {
  B.pending[s.id] = { progress: { done: 0, total: 0, step: '' } };
  drawSteps(); refreshBusy(s);
  let r;
  try {
    r = await B.ctx.api(`/api/runs/${enc(B.run)}/bench/preview`, { method: 'POST', json: { step: s.id, params: changes ? null : params, changes: changes || null, wait_s: 1.2 } });
    while (r && r.pending) {
      if (seq !== B.seq || B.run !== B.ctx.run.id) return null;
      B.pending[s.id] = { progress: r.progress };
      refreshBusy(s);
      await new Promise((ok) => setTimeout(ok, 350));
      r = await B.ctx.api(`/api/runs/${enc(B.run)}/bench/preview/${enc(r.pending)}`);
    }
  } catch (e) { r = { error: e.message }; }
  if (seq !== B.seq) return null;
  delete B.pending[s.id];
  B.previews[s.id] = r;
  B.view[s.id] = 'after';
  if (B.sel === s.id) { drawResult(); drawAdjust(); drawBanner(); }
  drawSteps();
  return r;
}
function refreshBusy(s) {
  if (B.sel !== s.id) return;
  const body = document.querySelector('#bench-result .br-body');
  if (body) { body.querySelector('.br-progress')?.remove(); body.insertAdjacentHTML('afterbegin', progressBar(B.pending[s.id])); widths(body); }
  const st = document.querySelector('#ba-status'); if (st) st.textContent = 'Dry run…';
  const eff = document.querySelector('#ba-effect');
  if (eff && !B.previews[s.id]) eff.innerHTML = effectHtml(s, null);
  document.querySelectorAll('#bench-adjust [data-bench="apply"]').forEach((b) => { b.disabled = true; });
}
function setEdit(s, key, value) {
  const p = (s.params || []).find((x) => x.key === key);
  const e = (B.edits[s.id] ||= {});
  const same = p && (JSON.stringify(p.value) === JSON.stringify(value) || (p.value == null && JSON.stringify(p.default) === JSON.stringify(value)));
  if (same) delete e[key]; else e[key] = value;
  if (!Object.keys(e).length) delete B.edits[s.id];
  if (B.suggestion && B.suggestion.step === s.id && JSON.stringify(B.suggestion.changes) !== JSON.stringify(B.edits[s.id] || {})) B.suggestion = null;
  schedule(s);
}

async function applyStep(s) {
  const params = B.edits[s.id];
  if (!params || !Object.keys(params).length) return B.ctx.toast('Change a value first.', true);
  document.querySelectorAll('#bench-adjust [data-bench="apply"]').forEach((b) => { b.disabled = true; });
  const ctx = B.ctx;
  if (hooks.apply && B.doc.manual) {            // built by hand: the step itself changes (manual.js), no new version
    const ok = await hooks.apply(s, params);
    if (ok) { B.suggestion = null; return; }
    document.querySelectorAll('#bench-adjust [data-bench="apply"]').forEach((b) => { b.disabled = false; });
    return;
  }
  try {
    const r = await withEnvConfirm((allow) => ctx.api(`/api/runs/${enc(B.run)}/bench/apply`, { method: 'POST', json: { step: s.id, params, allow_env_change: allow } }));
    rememberStep();
    ctx.toast(`Making the new version: ${s.name}, from the recorded steps (no model)…`);
    B.suggestion = null;
    await ctx.loadRuns();
    ctx.go(`#/run/${enc(r.id)}/analysis`);
  } catch (err) {
    document.querySelectorAll('#bench-adjust [data-bench="apply"]').forEach((b) => { b.disabled = false; });
    ctx.toast(String(err.message || err), true);
  }
}

// ------------------------------------------------------------------ the composer's words -> a suggestion
async function askBench(text) {
  if (!B.doc) return;
  const s0 = step();
  B.answer = null;
  B.ctx.toast('Looking for the step to change…');
  let r;
  try {
    r = await B.ctx.api(`/api/runs/${enc(B.run)}/bench/suggest`, { method: 'POST', json: { text, step: s0 && s0.id } });
  } catch (e) { B.ctx.toast(e.message, true); throw e; }
  if (!r.suggestions.length) {
    B.answer = { text, answer: r.answer, note: r.note, steps: r.steps || [], show: r.show || [], skipped: r.skipped || [] };
    if (B.answer.show.length && step(B.answer.show[0].step)) showFigure(B.answer.show[0].step, B.answer.show[0].tab);
    else drawAdjust();
    openDrawer();
    return;
  }
  const g = r.suggestions[0];
  B.suggestion = { ...g, text, via: r.via, note: r.note, all: r.suggestions, dropped: r.dropped, autoApply: !!r.apply };
  B.sel = g.step;
  B.edits[g.step] = { ...g.changes };
  rememberStep();
  drawBench();
  openDrawer();
  const s = step(g.step);
  const seq = ++B.seq;
  let pv = r.preview;
  if (pv && !pv.pending) {
    B.previews[s.id] = pv; B.view[s.id] = 'after'; delete B.pending[s.id];
    drawResult(); drawAdjust(); drawSteps();
  } else if (pv && pv.pending) {
    B.pending[s.id] = { progress: pv.progress };
    refreshBusy(s);
    pv = await pollPreview(s, pv.pending, seq);
  } else pv = await runPreview(s, g.changes, seq);
  if (B.suggestion && B.suggestion.autoApply && pv && !pv.error && !(pv.errors || []).length) {
    B.ctx.toast('Changing it for you, as a new version you can undo.');
    await applyStep(s);
  } else if (B.suggestion) { B.suggestion.autoApply = false; drawAdjust(); }
}
async function pollPreview(s, pid, seq) {
  let r = { pending: pid };
  try {
    while (r && r.pending) {
      await new Promise((ok) => setTimeout(ok, 350));
      if (seq !== B.seq) return null;
      r = await B.ctx.api(`/api/runs/${enc(B.run)}/bench/preview/${enc(r.pending)}`);
      if (r.pending) { B.pending[s.id] = { progress: r.progress }; refreshBusy(s); }
    }
  } catch (e) { r = { error: e.message }; }
  delete B.pending[s.id];
  B.previews[s.id] = r; B.view[s.id] = 'after';
  if (B.sel === s.id) { drawResult(); drawAdjust(); }
  drawSteps();
  return r;
}

// ------------------------------------------------------------------ the drawer (at 1024 px and below)
function openDrawer() { if (matchMedia('(max-width: 1024px)').matches) { B.drawer = true; document.querySelector('#bench .bench-grid')?.classList.add('drawer-open'); } }
function closeDrawer() { B.drawer = false; document.querySelector('#bench .bench-grid')?.classList.remove('drawer-open'); }

// ------------------------------------------------------------------ events
function select(id) {
  if (!step(id) || id === B.sel) return;
  B.sel = id;
  rememberStep();
  const res = document.querySelector('#bench-result'); if (res) res.dataset.step = '';
  const adj = document.querySelector('#bench-adjust'); if (adj) adj.dataset.step = '';
  drawBench();
  document.querySelector(`#bench-steps [data-step="${CSS.escape(id)}"]`)?.focus({ preventScroll: true });
}
document.addEventListener('click', async (e) => {
  if (!e.target.closest || !e.target.closest('#bench')) return;
  const t = e.target.closest('[data-step],[data-bench],[data-bench-view],[data-bench-entity],[data-bench-kind],[data-bp],[data-bench-hint]');
  if (!t || t.closest('[data-adj-root]') && !t.dataset.bench && !t.dataset.benchView && !t.dataset.step) return;
  const s = step();
  if (t.dataset.step && !t.matches('[data-bp]')) return select(t.dataset.step);
  if (t.dataset.benchView) { B.view[s.id] = t.dataset.benchView; return drawResult(); }
  if (t.dataset.benchEntity !== undefined && t.tagName === 'BUTTON') { B.fig[s.id] = { ...(B.fig[s.id] || {}), entity: t.dataset.benchEntity }; return drawResult(); }
  if (t.dataset.benchKind) { B.fig[s.id] = { ...(B.fig[s.id] || {}), kind: t.dataset.benchKind }; return drawResult(); }
  if (t.dataset.benchHint !== undefined) {
    const h = (document.querySelector('#ba-hints')._hints || [])[+t.dataset.benchHint];
    if (h && h.act) { const { flowAct } = await import('./flowboard.js'); await flowAct(h.act); drawResult(); drawHints(s); }
    return;
  }
  if (t.dataset.bp && t.tagName === 'BUTTON') { setEdit(s, t.dataset.bp, JSON.parse(t.dataset.val)); return drawAdjust(); }
  const a = t.dataset.bench;
  if (a === 'drawer') { B.drawer ? closeDrawer() : (B.drawer = true, document.querySelector('#bench .bench-grid').classList.add('drawer-open')); return; }
  if (a === 'drawer-close') return closeDrawer();
  if (a === 'reset') { delete B.edits[s.id]; delete B.previews[s.id]; if (B.suggestion && B.suggestion.step === s.id) B.suggestion = null; B.seq++; delete B.pending[s.id]; drawResult(); drawAdjust(); drawSteps(); return; }
  if (a === 'apply') return applyStep(s);
  if (a === 'dismiss') {
    const g = B.suggestion; B.suggestion = null;
    if (g && g.step === s.id) { delete B.edits[s.id]; delete B.previews[s.id]; B.seq++; delete B.pending[s.id]; }
    drawResult(); drawAdjust(); drawSteps(); return;
  }
  if (a === 'answer-x') { B.answer = null; return drawAdjust(); }
  if (a === 'to-agent') { const text = B.answer && B.answer.text; B.answer = null; drawAdjust(); if (text) await B.ctx.sendTurn(text, 'analysis'); return; }
  if (a === 'undo') {
    try {
      const r = await B.ctx.api(`/api/analyses/${enc(B.ctx.akey)}/undo`, { method: 'POST' });
      B.ctx.toast(`Undone: back to version ${r.current}. Nothing was deleted.`);
      await B.ctx.loadRuns();
      if (r.run) B.ctx.go(`#/run/${enc(r.run)}/analysis`);
    } catch (err) { B.ctx.toast(String(err.message || err), true); }
  }
});
document.addEventListener('input', (e) => {
  const t = e.target;
  if (!t.closest || !t.closest('#bench-adjust') || !t.dataset.bp || t.closest('[data-adj-root]')) return;
  const s = step();
  const p = (s.params || []).find((x) => x.key === t.dataset.bp);
  if (!p) return;
  if (t.dataset.kind === 'range' || t.dataset.kind === 'number') {
    if (t.value === '') return;
    const v = p.type === 'integer' ? Math.round(Number(t.value)) : Number(t.value);
    const twin = t.closest('.bp').querySelector(t.dataset.kind === 'range' ? 'input[data-kind="number"]' : 'input[data-kind="range"]');
    if (twin) twin.value = v;
    const bad = (p.min != null && v < p.min) || (p.max != null && v > p.max);
    t.closest('.bp').classList.toggle('bad', bad);
    if (bad) return;
    t.closest('.bp').classList.add('changed');
    setEdit(s, p.key, v);
  }
});
document.addEventListener('change', (e) => {
  const t = e.target;
  if (t.closest && t.closest('#bench-result') && t.matches('select[data-bench-entity]')) {
    const s = step(); B.fig[s.id] = { ...(B.fig[s.id] || {}), entity: t.value }; return drawResult();
  }
  if (!t.closest || !t.closest('#bench-adjust') || !t.dataset.bp || t.closest('[data-adj-root]')) return;
  const s = step();
  const p = (s.params || []).find((x) => x.key === t.dataset.bp);
  if (!p) return;
  if (t.dataset.kind === 'choice') setEdit(s, p.key, t.value === '' ? null : JSON.parse(t.value));
  else if (t.dataset.kind === 'boolean') setEdit(s, p.key, t.checked);
  else if (t.dataset.kind === 'word') {
    if (t.checked) setEdit(s, p.key, t.dataset.word);
    else setEdit(s, p.key, typeof p.default === 'number' ? p.default : (p.min ?? 1));
  } else return;
  drawAdjust();
});
document.addEventListener('keydown', (e) => {
  const b = e.target.closest && e.target.closest('#bench-steps .bs-step');
  if (b && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
    e.preventDefault();
    const ids = B.doc.steps.map((s) => s.id), i = ids.indexOf(b.dataset.step);
    const next = ids[Math.max(0, Math.min(ids.length - 1, i + (e.key === 'ArrowDown' ? 1 : -1)))];
    select(next);
  }
  if (e.key === 'Escape' && B.drawer) closeDrawer();
});
window.addEventListener('resize', () => { if (document.querySelector('#bench')) { clearTimeout(B.rt); B.rt = setTimeout(() => { sizeBench(); if (B.doc && B.doc.flow) drawResult(); }, 120); } });
matchMedia('(prefers-color-scheme: dark)').addEventListener?.('change', () => { if (B.doc && B.doc.flow && document.querySelector('#bench')) drawResult(); });

export function redrawBench() { if (document.querySelector('#bench .bench-grid')) drawBench(); }
// a step's figure by its tab ("Cell types"): the step selected, the tab chosen (a suggestion's "already drawn")
function showFigure(id, tab) {
  if (!step(id)) return;
  if (tab) B.fig[id] = { entity: '', kind: tab };
  if (B.sel !== id) { B.sel = id; rememberStep(); const res = document.querySelector('#bench-result'); if (res) res.dataset.step = ''; }
  drawBench();
}
bindAddSteps({ state: () => B, redraw: () => drawAdjust(), showFigure });
// read the steps again (an analysis built by hand changed, or the AI added steps) and select pick: a step id, or a
// test on the steps; the dry runs and edits of the old steps are dropped
export async function reloadBench(pick) {
  if (!B.ctx || !B.run) return;
  let doc;
  try { doc = await B.ctx.api(`/api/runs/${enc(B.run)}/bench`); } catch (e) { B.ctx.toast(e.message, true); return; }
  B.doc = doc;
  Object.assign(B, { edits: {}, previews: {}, pending: {}, view: {}, suggestion: null, answer: null });
  B.seq++;
  flowTeardown();
  if (B.doc.flow) { try { await flowSetup(B); } catch { /* the steps show without the plots */ } }
  const hit = typeof pick === 'function' ? B.doc.steps.find(pick) : B.doc.steps.find((x) => x.id === pick);
  if (hit) B.sel = hit.id;
  if (!step()) B.sel = defaultStep();
  const res = document.querySelector('#bench-result'); if (res) res.dataset.step = '';
  const adj = document.querySelector('#bench-adjust'); if (adj) adj.dataset.step = '';
  drawBench();
}
export function benchStep(id) { return step(id); }
export { drawResult as redrawResult, drawSteps as redrawSteps };
