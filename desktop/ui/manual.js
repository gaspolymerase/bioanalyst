// Building an analysis by hand in the bench (design system 2, the Analysis bench), with the AI at any point.
//
//   Steps (left): the steps so far, each with who decided it (a small control: you, AI, AI suggested and you
//     confirmed; it also sets who decides the step from now on), "Add a step" at the end of the list, and the footer:
//     Suggest the next step, Let the AI continue (Take over while it works), Undo, Finish.
//   Result (centre): the step palette (every step from the registry, by assay and stage, searchable, plain names and
//     one line each) while choosing; a look at the data while filling a form (a cut's histogram and valleys); else the
//     selected step's own result, its findings with Acknowledge.
//   Adjust (right): the step's form (from the registry: units, ranges, defaults, help; choices filled from the data)
//     and Run; a suggestion (Accept, Edit, Dismiss); the step's own actions (edit all values, move, remove).
//
// Every step runs the tool the agent uses, on this analysis (POST /api/manual/{id}/steps, manual.py), and is recorded
// as an agent's call would be, with its actor; editing, moving or removing one runs the analysis again from the files.
// The bench (bench.js) draws the steps; this module fills its hooks. formHtml / readForm are shared with the decide
// card (whodecides.js), where the scientist sets a decision the AI holds for them.
import { icon } from './icons.js';
import { dryRunHtml } from './customstep.js';
import { bench as B, hooks, reloadBench, redrawBench, choiceWord, fmt } from './bench.js';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const enc = encodeURIComponent;
const WHO = { scientist: 'You', ai: 'AI', ai_confirmed: 'AI', mixed: 'Mixed' };
const DECIDED = { scientist: 'You decided it', ai: 'The AI decided it', ai_confirmed: 'The AI suggested it and you confirmed it', mixed: 'You and the AI decided it' };
const MODES = [['manual', 'I decide'], ['assisted', 'AI suggests, I confirm'], ['auto', 'AI decides']];

const M = {
  run: null, st: null, palette: null, q: '',
  panel: null,        // null | 'palette' | 'form' | 'suggest' | 'finish' | 'continue'
  form: null,         // {op, form, values, sid, at, actor, from_suggestion, mode, look, err}
  sug: null, busy: false, poll: null, menu: null, removeErr: null,
};
export const manualState = M;
const isManual = () => !!(B.doc && B.doc.manual);
const running = () => !!(M.st && M.st.status === 'ai');
const api = (path, opts) => B.ctx.api(path, opts);

// ------------------------------------------------------------------ the session
async function loadState(check = false) {
  if (!B.run) return null;
  try { M.st = await api(`/api/manual/${enc(B.run)}${check ? '?check=true' : ''}`); M.run = B.run; } catch { M.st = null; }
  return M.st;
}
function setState(st) { if (st && st.run) { M.st = st; M.run = st.run; } }
// after a change: read the session and the steps again, and select the step that holds manual step `mid`
async function refresh(mid, st) {
  if (st) setState(st); else await loadState();
  await reloadBench(mid ? (s) => (s.manual_ids || []).includes(mid) : undefined);
}
async function act(fn, okMsg) {
  if (M.busy) return null;
  M.busy = true; paintBusy();
  try {
    const r = await fn();
    if (okMsg) B.ctx.toast(typeof okMsg === 'function' ? okMsg(r) : okMsg);
    return r;
  } catch (e) { B.ctx.toast(String(e.message || e), true); return null; } finally { M.busy = false; paintBusy(); }
}
function paintBusy() { document.querySelectorAll('#bench [data-man]').forEach((b) => { if (b.tagName === 'BUTTON' && !b.dataset.keep) b.disabled = M.busy; }); }

// ------------------------------------------------------------------ the AI's turn: poll while it works
function startPoll() {
  stopPoll();
  M.poll = setInterval(async () => {
    if (!document.querySelector('#bench') || M.run !== B.run) return stopPoll();
    const before = M.st && M.st.status;
    await loadState();
    const n = (B.doc && B.doc.steps.length) || 0;
    let fresh;
    try { fresh = await api(`/api/runs/${enc(B.run)}/bench`); } catch { fresh = null; }
    if (fresh && (fresh.steps.length !== n || !running())) await reloadBench((s) => s.id === (fresh.steps[fresh.steps.length - 1] || {}).id);
    else drawFoot();
    if (before === 'ai' && !running()) {
      stopPoll();
      B.ctx.toast(M.st && M.st.finished ? 'The AI finished the analysis. Its steps are marked AI; take over at any step.' : 'The AI stopped. Its steps are marked AI; carry on by hand.');
      B.ctx.loadRuns && B.ctx.loadRuns();
      await refresh();
      if (window.BA && window.BA.reload) window.BA.reload();       // the header: open (or finished) again
    }
  }, 1200);
}
function stopPoll() { if (M.poll) clearInterval(M.poll); M.poll = null; }

// ------------------------------------------------------------------ the step list: who decided each step
function whoMark(s) {
  const a = s.actor || 'ai';
  const word = WHO[a] || 'AI';
  const conf = a === 'ai_confirmed';
  const tip = `${DECIDED[a] || DECIDED.ai}${s.from_suggestion ? ', changing the AI’s suggestion' : ''}${s.mode ? `. From now on: ${(MODES.find(([k]) => k === s.mode) || [, ''])[1]}` : ''}. Change who decides this step`;
  return `<button type="button" class="who-btn who-${esc(a)} ${s.mode ? 'has-mode' : ''}" data-who="${esc(s.id)}" aria-haspopup="menu" aria-expanded="${M.menu === s.id}" title="${esc(tip)}" aria-label="${esc(`${s.name}: ${tip}`)}">${esc(word)}${conf ? icon('check', 11) : ''}${s.mode === 'manual' ? icon('lock', 11) : ''}</button>`;
}
function whoMenu(s) {
  const kind = s.decision;
  return `<div class="who-menu" role="menu" aria-label="Who decides ${esc(s.name)}"><p class="who-menu-h">Who decides this step</p>
    <p class="who-menu-now">${esc(DECIDED[s.actor] || DECIDED.ai)}${s.from_suggestion ? ', changing the AI’s suggestion' : ''}.</p>
    ${MODES.map(([k, l]) => `<button type="button" role="menuitemradio" aria-checked="${s.mode === k}" data-who-mode="${k}" data-who-step="${esc(s.id)}">${s.mode === k ? icon('check', 13) : '<span class="who-sp"></span>'}${esc(l)}</button>`).join('')}
    <button type="button" role="menuitemradio" aria-checked="${!s.mode}" data-who-mode="" data-who-step="${esc(s.id)}">${!s.mode ? icon('check', 13) : '<span class="who-sp"></span>'}${kind ? 'The analysis’s choice' : 'Not set'}</button>
    <p class="who-menu-hint">${kind ? 'An AI that continues or revises this analysis keeps a step you decide, asks before changing one it suggests, and may redo one it decides.' : 'Not a decision: it runs as set.'}</p></div>`;
}
hooks.after = (s) => {
  const m = whoMark(s);
  return M.menu === s.id ? `${m}${whoMenu(s)}` : m;
};
hooks.listEnd = () => {
  if (!isManual() || running() || (M.st && M.st.status === 'finished' && false)) return '';
  const on = M.panel === 'palette' || (M.panel === 'form' && !M.form?.sid);
  return `<li class="bs-add-li"><button type="button" class="bs-add ${on ? 'on' : ''}" data-man="add">${icon('plus', 15)}Add a step</button></li>`;
};
function drawFoot() { const f = document.querySelector('#bench-foot'); if (f && hooks.foot) f.innerHTML = hooks.foot(B); }
hooks.foot = () => {
  if (!isManual()) {
    const fin = B.ctx && B.ctx.run && ['finished', 'stopped', 'error'].includes(B.ctx.run.status);   // stopped too: carry on by hand
    return `${B.doc.assay === 'scrna' ? '<button type="button" class="btn quiet small" data-act="scrna-board">Cluster board</button>' : ''}
      <button type="button" class="btn quiet small" data-act="revise">Revise with the agent…</button>
      ${fin ? `<button type="button" class="btn quiet small" data-man="from-run" data-keep="1" title="A new version with these steps, which you continue by hand">Continue by hand…</button>` : ''}
      <button type="button" class="btn quiet small" data-act="save-workflow">Save as workflow…</button>`;
  }
  if (running()) {
    return `<div class="man-ai" role="status"><span class="spinner" aria-hidden="true"></span><span>The AI is working from your steps. Its steps appear here, marked AI.</span></div>
      <button type="button" class="btn small" data-man="take-over" data-keep="1">${icon('circle-pause', 14)}Take over</button>`;
  }
  const st = M.st || {};
  const open = (st.open_findings || []).length;
  return `<div class="man-foot">
      <button type="button" class="btn small" data-man="suggest">${icon('message-square', 14)}Suggest the next step</button>
      <button type="button" class="btn small" data-man="continue">${icon('route', 14)}Let the AI continue</button>
      <span class="man-foot-row">
        <button type="button" class="btn quiet small" data-man="undo" ${st.undo ? '' : 'disabled'} title="${esc(st.undo ? `Undo: ${st.undo}` : 'Nothing to undo')}">${icon('undo-2', 14)}Undo</button>
        ${st.redo ? `<button type="button" class="btn quiet small" data-man="redo" title="${esc(`Redo: ${st.redo}`)}">${icon('redo-2', 14)}Redo</button>` : ''}
        <span class="grow"></span>
        <button type="button" class="btn small ${st.finished || !(st.steps || []).length ? '' : 'primary'}" data-man="finish" ${(st.steps || []).length ? '' : 'disabled title="Add a step first"'}>${st.finished ? 'Report written' : 'Finish'}${open ? `<span class="man-count" title="${open} finding${open === 1 ? '' : 's'} to handle">${open}</span>` : ''}</button>
      </span></div>`;
};

// ------------------------------------------------------------------ the centre: palette, a look at the data, findings
hooks.result = (el, s) => {
  if (!isManual()) return false;
  if (M.panel === 'palette' || (!s && !running() && !(M.panel === 'form' && M.form))) { drawPalette(el); return true; }
  if (M.panel === 'form' && M.form) { drawLook(el); return true; }
  if (M.panel === 'finish') { drawFinishResult(el); return true; }
  if (!s) { el.innerHTML = '<p class="bench-empty">The AI is starting from your steps…</p>'; return true; }
  return false;                                   // the bench draws the step; findings get Acknowledge below
};
function paletteGroups() {
  const q = M.q.trim().toLowerCase();
  const words = q.split(/\s+/).filter(Boolean);
  return (M.palette || []).map((g) => ({ ...g, stages: g.stages.map((st) => ({ ...st, steps: st.steps.filter((x) => !words.length
    || words.every((w) => `${x.name} ${x.help} ${x.op} ${g.label} ${x.kind_label || ''}`.toLowerCase().includes(w))) })).filter((st) => st.steps.length) }))
    .filter((g) => g.stages.length);
}
async function drawPalette(el) {
  if (!M.palette) {
    el.innerHTML = '<p class="bench-empty">Reading the steps…</p>';
    try { M.palette = (await api(`/api/manual/palette?run=${enc(B.run)}`)).groups; } catch (e) { el.innerHTML = `<p class="bench-error">${esc(e.message)}</p>`; return; }
    if (!document.querySelector('#bench-result')) return;
  }
  const empty = !(B.doc && B.doc.steps.length);
  const groups = paletteGroups();
  const open = (i) => M.q.trim() || i < 2;
  el.innerHTML = `<div class="bp-head br-head"><div class="br-titles"><h2 class="bp-title">${empty ? 'Build the analysis' : 'Add a step'}</h2>
      <p class="br-sum">${empty ? 'Choose the first step. Each step runs the same tool the AI would, on your files, and you see its result at once.' : 'Choose what to do next. It runs on the analysis as it is now.'}</p></div>
      ${empty ? '' : `<div class="br-tools"><button type="button" class="btn small" data-man="close-panel">Cancel</button></div>`}</div>
    <div class="br-body man-pal">
      <div class="man-search">${icon('search', 15)}<input type="search" id="man-q" placeholder="Search the steps, e.g. gate, standard curve, compare" aria-label="Search the steps" value="${esc(M.q)}" autocomplete="off"></div>
      ${empty ? `<div class="man-start"><button type="button" class="btn" data-man="suggest">${icon('message-square', 14)}Suggest the first step</button><span class="hint">or pick one below.</span></div>` : ''}
      ${groups.length ? groups.map((g, i) => `<details class="man-group" ${open(i) ? 'open' : ''}><summary>${icon('chevron-right', 14)}<span>${esc(g.label)}</span><span class="hint">${g.stages.reduce((n, st) => n + st.steps.length, 0)}</span></summary>
        ${g.stages.map((st) => `<div class="man-stage"><h3 class="man-stage-h">${esc(st.label)}</h3><ul class="man-steps">${st.steps.map((x) => `<li><button type="button" class="man-pick" data-man="pick" data-op="${esc(x.op)}">
          <span class="man-pick-name">${esc(x.name)}</span><span class="man-pick-help">${esc(x.help)}</span>${x.kind_label ? `<span class="man-pick-kind">${esc(x.kind_label)}</span>` : ''}</button></li>`).join('')}</ul></div>`).join('')}</details>`).join('')
      : `<p class="bench-empty">No step matches “${esc(M.q)}”.</p>`}
    </div>`;
}
const benchFile = (rel) => `/api/runs/${enc(B.run)}/bench/files/${rel.split('/').map(enc).join('/')}`;
function drawLook(el) {
  const F = M.form;
  const lk = F.look;
  const hints = (lk && lk.hints) || [];
  const figs = (lk && lk.figures) || [];
  el.innerHTML = `<div class="bp-head br-head"><div class="br-titles"><h2 class="bp-title">${esc(F.sid ? `Change: ${F.form.title || F.form.name}` : F.form.name)}</h2>
      <p class="br-sum">${esc(F.form.help || '')}</p></div></div>
    <div class="br-body">
      ${F.form.kind_label ? `<p class="man-kind">${esc(F.form.kind_label)}: a decision${F.mode === 'manual' || !F.mode ? ' you make here' : ''}.</p>` : ''}
      ${F.op === 'custom_step' ? `<div class="man-code"><div class="code-host code-tall" data-code-src="mf-code" aria-label="Code of the step"></div></div><div class="man-try-out" aria-live="polite">${customTryHtml(F)}</div>` : ''}
      ${figs.map((f) => `<figure class="br-fig"><img src="${esc(benchFile(f.path))}" alt="${esc(`${f.channel} in the parent population, every sample`)}"><figcaption>${esc(f.channel)} inside ${esc(lookParent())}, every sample: the data you cut on. Nothing is saved until you run the step.</figcaption></figure>`).join('')}
      ${hints.length ? `<div class="br-sec"><h3 class="ba-h">What the data show</h3><ul class="man-hints">${hints.map((h) => `<li>${h.error ? esc(h.error) : `<span><b>${esc(h.label || h.channel)}</b>: ${esc(h.text)}</span>${h.valley != null ? `<button type="button" class="btn small" data-man="use-valley" data-ch="${esc(h.channel)}" data-v="${h.valley}">Cut at ${esc(fmt(h.valley))}</button>` : ''}
        ${h.per_sample ? `<span class="hint">Per sample: ${esc(Object.entries(h.per_sample).map(([k, v]) => `${k} ${v.length ? v.map((x) => fmt(x)).join(', ') : 'no valley'}`).join('; '))}</span>` : ''}`}</li>`).join('')}</ul></div>`
      : F.op === 'flow_gate' ? '<p class="hint">Choose the parent and a channel in the form: its histogram and valleys show here.</p>' : F.op === 'custom_step' ? '' : `<p class="man-what">${esc(lookWords(F))}</p>`}
    </div>`;
}
function customTryHtml(F) {
  if (F.trying) return '<p class="hint">Running the code in the sandbox…</p>';
  const c = F.look && F.look.custom;
  if (!c) return `<div class="br-sec"><p class="man-what">Write the body of a Python function: read an input with <code>read_table("file.csv")</code> (or <code>inputs["file.csv"]</code>, its path) and put what you compute in <code>results</code>: a number, one number per sample (<code>{sample: value}</code>), a DataFrame or a matplotlib figure. <code>units["key"]</code> sets a unit.</p>
    <p class="hint">Try it runs the code once in the sandbox (no network, no other programs, inputs read-only) and shows its outputs here; nothing is stored until you run the step. numpy (np), pandas (pd), scipy, stats and matplotlib (plt) are there.</p></div>`;
  if (c.error) return `<div class="ba-err" role="alert">${esc(c.error)}</div>`;
  return `<div class="br-sec"><h3 class="ba-h">Dry run <span class="hint">nothing stored yet</span></h3>${dryRunHtml(c.dry_run, B.run)}</div>`;
}
function lookParent() { const v = M.form && M.form.values; return (v && v.parent) === 'root' ? 'all events' : (v && v.parent) || 'all events'; }
function lookWords(F) {
  const k = F.form.step_kind;
  if (k === 'load') return 'This step reads the files. Their checks (duplicates, empty channels, settings that differ) appear as findings once it runs.';
  if (k === 'output') return 'This step writes a table from the stored results. The file appears in the step’s result.';
  if (k === 'stats') return 'The test follows the design of your labels: samples are the replicates. The result shows the test, the group means and the p-value.';
  if (k === 'setup') return 'This records what the samples are; the statistics use it.';
  return 'Set the values on the right and run the step: its figure, key numbers and findings show here.';
}
function drawFinishResult(el) {
  const st = M.st || {};
  const out = st.outputs || {};
  el.innerHTML = `<div class="bp-head br-head"><div class="br-titles"><h2 class="bp-title">Finish: the report and the methods</h2>
      <p class="br-sum">Written from the stored results, with no model: every number is a stored value, and the methods say who decided each step.</p></div></div>
    <div class="br-body">
      <div class="br-sec"><h3 class="ba-h">Steps</h3><ol class="man-sumsteps">${(st.steps || []).filter((x) => x.kind !== 'hidden').map((x) => `<li>${esc(x.name)} <span class="who-tag who-${esc(x.actor)}">${esc(WHO[x.actor] || 'AI')}${x.actor === 'ai_confirmed' ? ', confirmed by you' : ''}</span></li>`).join('')}</ol></div>
      ${Object.keys(out.wanted || {}).length ? `<div class="br-sec"><h3 class="ba-h">Tables the sheet asks for</h3><ul class="man-hints">${Object.entries(out.wanted).map(([f, cols]) => {
        const p = (out.problems || []).find((x) => x.file === f);
        return `<li>${p ? icon('circle-alert', 14) : icon('check', 14)}<span class="path">${esc(f)}</span>${cols.length ? ` <span class="hint">${esc(cols.join(', '))}</span>` : ''}${p ? ` <span class="hint">${esc(p.problem)}</span>` : ''}</li>`; }).join('')}</ul></div>` : ''}
    </div>`;
}
// findings of the selected step: in an analysis built by hand the scientist says how each is handled
function decorateFindings(s) {
  if (!isManual() || running()) return;
  const host = document.querySelector('#bench-result .br-findings');
  if (!host || !s) return;
  const items = host.querySelectorAll('li');
  (s.findings || []).forEach((f, i) => {
    const li = items[i];
    if (!li || f.acknowledged || !['warn', 'block'].includes(f.severity) || li.querySelector('.man-ack')) return;
    const full = ((M.st && M.st.findings) || []).find((x) => x.code === f.code && x.message === f.message);
    if (!full) return;
    li.insertAdjacentHTML('beforeend', `<form class="man-ack" data-key="${esc(full.key)}"><input type="text" name="handling" placeholder="How is it handled? e.g. excluded, or reported with a caveat" aria-label="How this finding is handled" required>
      <button type="submit" class="btn small">Acknowledge</button></form>`);
  });
}

// ------------------------------------------------------------------ the right: forms, suggestions, Finish, the AI
hooks.adjust = (el, s) => {
  if (!isManual()) return false;
  if (running()) { el.innerHTML = `<div class="bp-head"><h2 class="bp-title">The AI is working</h2></div><div class="ba-body"><p class="ba-none">It continues from your steps and keeps them as you set them; it asks before changing one. Press Take over to stop it at its next step and carry on by hand.</p>
    <div class="ba-actions"><button type="button" class="btn primary" data-man="take-over" data-keep="1">${icon('circle-pause', 14)}Take over</button></div></div>`; return true; }
  if (M.panel === 'form' && M.form) { drawForm(el); return true; }
  if (M.panel === 'suggest' && M.sug) { drawSuggestion(el); return true; }
  if (M.panel === 'finish') { drawFinish(el); return true; }
  if (M.panel === 'continue') { drawContinue(el); return true; }
  if (M.panel === 'palette' || !s) {
    el.innerHTML = `<div class="bp-head"><h2 class="bp-title">Adjust</h2></div><div class="ba-body"><p class="ba-none">Choose a step from the list in the middle. Its settings appear here, with what each one changes, and you run it when they are right.</p>
      <p class="ba-none">Not sure what comes next? <button type="button" class="linkish" data-man="suggest">Ask the AI to suggest the next step</button>.</p></div>`;
    return true;
  }
  return false;
};
hooks.adjustTop = (s) => (window.BAWho ? window.BAWho.stepControl(s) : '');
hooks.adjustTail = (s) => {
  if (!s || s.op === 'output' && !isManual()) return '';
  if (!isManual()) {
    const fin = B.ctx && B.ctx.run && ['finished', 'stopped', 'error'].includes(B.ctx.run.status);   // stopped too: carry on by hand
    return fin ? `<div class="ba-sec man-stepacts"><button type="button" class="btn small" data-man="from-run" data-upto="${esc(s.id)}" data-keep="1" title="A new version with the steps up to here, which you continue by hand">Continue by hand from here</button></div>` : '';
  }
  if (running()) return '';
  const mid = (s.manual_ids || [])[0];
  if (!mid) return '';
  const n = (M.st && M.st.steps) || [];
  const i = n.findIndex((x) => x.id === mid);
  return `<div class="ba-sec man-stepacts"><h3 class="ba-h">This step</h3>
    ${(s.manual_ids || []).length > 1 ? `<p class="hint">It ran ${s.manual_ids.length} times; the buttons act on each run in turn from the first.</p>` : ''}
    <div class="ba-actions"><button type="button" class="btn small" data-man="edit" data-mid="${esc(mid)}">${icon('pencil', 14)}Edit all values</button>
      <button type="button" class="btn small" data-man="insert" data-mid="${esc(mid)}">${icon('plus', 14)}Add a step before</button></div>
    <div class="ba-actions"><button type="button" class="btn quiet small" data-man="move" data-mid="${esc(mid)}" data-by="-1" ${i <= 0 ? 'disabled' : ''}>${icon('chevron-up', 14)}Move up</button>
      <button type="button" class="btn quiet small" data-man="move" data-mid="${esc(mid)}" data-by="1" ${i < 0 || i >= n.length - 1 ? 'disabled' : ''}>${icon('chevron-down', 14)}Move down</button>
      <button type="button" class="btn quiet small man-danger" data-man="remove" data-mid="${esc(mid)}">${icon('trash-2', 14)}Remove</button></div>
    ${M.removeErr && M.removeErr.mid === mid ? `<div class="man-err" role="alert"><p>${esc(M.removeErr.text)}</p><button type="button" class="btn small" data-man="remove" data-mid="${esc(mid)}" data-cascade="1">Remove it and the steps that need it</button></div>` : ''}
    <p class="ba-foot">Moving or removing a step runs the analysis again from the files. Undo takes any change back.</p></div>`;
};
hooks.apply = async (s, params) => {
  const ids = s.manual_ids || [];
  if (!ids.length) return false;
  const r = await act(async () => {
    let st = null;
    for (const mid of ids) st = await api(`/api/manual/${enc(B.run)}/steps/${enc(mid)}`, { method: 'PUT', json: { params } });
    return st;
  }, `Changed ${s.name}; the analysis ran again from the files.`);
  if (!r) return false;
  await refresh(ids[0], r);
  return true;
};
hooks.placeholder = () => (isManual() && !running() ? (B.doc.steps.length ? 'Ask for the next step, or say what looks wrong' : 'Ask for the first step, e.g. “what should I do first?”') : null);
hooks.words = async (text) => {
  if (!isManual() || running()) return false;
  if (!/\b(next|suggest|what (now|should)|first step|then what)\b/i.test(text)) return false;
  await suggest(text);
  return true;
};

// the form of one step (shared with the decide card)
function numText(v) { return v == null || v === '' ? '' : String(v); }
function rowHelp(p) {
  const range = p.min != null && p.max != null ? ` Valid ${fmt(p.min)} to ${fmt(p.max)}${p.unit ? ` ${p.unit}` : ''}.` : '';
  const def = p.default != null && p.default !== '' && typeof p.default !== 'object' ? ` Default ${typeof p.default === 'string' ? choiceWord(p.default).toLowerCase() : fmt(p.default)}.` : '';
  return `${p.does || ''}${range}${def}`.trim();
}
function optionList(list, cur, allowEmpty, emptyWord = 'Choose…') {
  const opts = list.map((c) => (typeof c === 'object' ? c : { value: c, label: choiceWord(c) === c ? c : choiceWord(c) }));
  return `${allowEmpty ? `<option value="">${esc(emptyWord)}</option>` : ''}${opts.map((o) => `<option value="${esc(o.value)}" ${String(o.value) === String(cur ?? '') ? 'selected' : ''}>${esc(o.label)}</option>`).join('')}`;
}
function control(p, id) {
  const v = p.value;
  const k = esc(p.key);
  const w = p.widget;
  if (w === 'number' || w === 'integer') {
    const words = (p.choices || []).filter((c) => typeof c === 'string');
    const isWord = typeof v === 'string';
    return `<div class="bp-ctl"><input type="number" id="${id}" class="num" data-f="${k}" data-w="${w}" step="${p.step || (w === 'integer' ? 1 : 'any')}" ${p.min != null ? `min="${p.min}"` : ''} ${p.max != null ? `max="${p.max}"` : ''} value="${esc(isWord ? '' : numText(v))}" placeholder="${esc(p.default != null && typeof p.default !== 'object' ? fmt(p.default) : '')}" ${isWord ? 'disabled' : ''}>${p.unit ? `<span class="bp-unit">${esc(p.unit)}</span>` : ''}
      ${words.length ? `<label class="bp-auto"><input type="checkbox" data-f-word="${k}" value="${esc(words[0])}" ${isWord ? 'checked' : ''}> ${esc(choiceWord(words[0]))}</label>` : ''}</div>`;
  }
  if (w === 'choice') {
    const ch = p.choices || [];
    const cur = v ?? p.default;
    if (ch.length <= 3) return `<div class="seg small bp-seg" role="radiogroup" aria-labelledby="${id}-l">${ch.map((c) => `<button type="button" role="radio" data-f-choice="${k}" data-val="${esc(JSON.stringify(c))}" class="${String(c) === String(cur) ? 'on' : ''}" aria-checked="${String(c) === String(cur)}">${esc(choiceWord(c))}</button>`).join('')}</div>`;
    return `<select id="${id}" data-f="${k}" data-w="choice">${optionList(ch, cur, cur == null, 'Default')}</select>`;
  }
  if (w === 'boolean') return `<label class="switch bp-switch"><input type="checkbox" id="${id}" data-f="${k}" data-w="boolean" ${(v ?? p.default) ? 'checked' : ''}> Yes</label>`;
  if (w === 'text' && (p.data_choices || []).length) {
    const list = p.data_choices.map((c) => (typeof c === 'object' ? c : { value: c, label: c === 'root' ? 'All events (root)' : c }));
    return `<select id="${id}" data-f="${k}" data-w="text">${optionList(list, v, !p.required || v == null)}</select>`;
  }
  if (w === 'longtext') return `<textarea id="${id}" data-f="${k}" data-w="text" rows="3">${esc(v || '')}</textarea>`;
  if (w === 'multi') {
    const list = [...new Set([...(p.data_choices || []).map((c) => (typeof c === 'object' ? c.value : c)), ...(p.choices || [])])];
    const on = new Set((v || []).map(String));
    return `<div class="man-multi" role="group" aria-labelledby="${id}-l">${list.map((c) => `<label><input type="checkbox" data-f-multi="${k}" value="${esc(c)}" ${on.has(String(c)) ? 'checked' : ''}> ${esc(c === 'root' ? 'All events' : c)}</label>`).join('') || '<span class="hint">Nothing to choose yet.</span>'}</div>`;
  }
  if (w === 'lines') return `<textarea id="${id}" data-f="${k}" data-w="lines" rows="2" placeholder="One per line (empty: all)">${esc((v || []).join('\n'))}</textarea>`;
  if (w === 'map') {
    const keys = [...new Set([...(p.map_keys || []), ...Object.keys(v || {})])];
    const rows = (keys.length ? keys : ['']).map((key, i) => `<div class="man-map-row"><input type="text" data-map-key="${k}" value="${esc(key)}" aria-label="${esc(p.name)} ${i + 1}: name" ${p.map_keys && p.map_keys.includes(key) ? 'readonly' : ''}>
      ${(p.value_choices || []).length ? `<select data-map-val="${k}" aria-label="${esc(key)}">${optionList(p.value_choices, (v || {})[key], true, '–')}</select>` : `<input type="text" data-map-val="${k}" value="${esc(typeof (v || {})[key] === 'object' ? JSON.stringify((v || {})[key]) : ((v || {})[key] ?? ''))}" aria-label="${esc(key || 'value')}">`}</div>`).join('');
    return `<div class="man-map" data-map="${k}">${rows}${p.map_keys && p.map_keys.length ? '' : `<button type="button" class="btn quiet small" data-man="map-add" data-key="${k}">${icon('plus', 13)}Add a row</button>`}</div>`;
  }
  if (w === 'rules') {
    const rules = (v && v.length ? v : [{ channel: '', op: '>', threshold: null }]);
    const chans = p.channels || [];
    return `<div class="man-rules" data-rules="${k}">${rules.map((r, i) => `<div class="man-rule" data-i="${i}">
        <select data-rule="channel" aria-label="Channel of cut ${i + 1}">${optionList(chans, r.channel, !r.channel, 'Channel…')}</select>
        <div class="seg small" role="radiogroup" aria-label="Keep events"><button type="button" role="radio" data-rule-op=">" class="${(r.op || '>') === '>' ? 'on' : ''}" aria-checked="${(r.op || '>') === '>'}" title="Events above the cut">Above</button><button type="button" role="radio" data-rule-op="<" class="${r.op === '<' ? 'on' : ''}" aria-checked="${r.op === '<'}" title="Events below the cut">Below</button></div>
        <input type="number" class="num" step="any" data-rule="threshold" value="${esc(typeof r.threshold === 'number' ? r.threshold : '')}" placeholder="${r.threshold === 'auto' ? 'valley' : 'cut'}" aria-label="Cut on ${esc(r.channel || 'the channel')}" ${r.threshold === 'auto' ? 'disabled' : ''}>
        <label class="bp-auto" title="The deepest density valley in each sample"><input type="checkbox" data-rule="auto" ${r.threshold === 'auto' ? 'checked' : ''}> Valley</label>
        ${rules.length > 1 ? `<button type="button" class="icon-btn small" data-man="rule-x" data-i="${i}" aria-label="Remove cut ${i + 1}">${icon('x', 13)}</button>` : ''}</div>`).join('')}
      <button type="button" class="btn quiet small" data-man="rule-add">${icon('plus', 13)}Add a cut (AND)</button></div>`;
  }
  if (w === 'json') return `<textarea id="${id}" class="mono" data-f="${k}" data-w="json" rows="3" placeholder="As JSON">${esc(v == null ? '' : JSON.stringify(v))}</textarea>`;
  if (w === 'code') return `<p class="hint man-code-note">${icon('code', 13)} In the editor in the middle. Shift-Enter tries it.</p><textarea id="${id}" data-f="${k}" data-w="code" hidden>${esc(v || '')}</textarea>`;   // the editor (editor.js) is in the result pane, on this textarea
  return `<input type="text" id="${id}" data-f="${k}" data-w="text" value="${esc(v ?? '')}" ${p.required ? 'required' : ''}>`;
}
export function formHtml(form, prefix = 'mf') {
  const rows = form.params || [];
  const row = (p) => {
    const id = `${prefix}-${p.key.replace(/[^a-z0-9]/gi, '_')}`;
    return `<div class="bp man-row" data-row="${esc(p.key)}" title="${esc(p.key)}"><label class="bp-name" id="${id}-l" for="${id}">${esc(p.name)}${p.required ? '' : ' <span class="hint">optional</span>'}</label>
      ${control(p, id)}<p class="bp-does">${esc(rowHelp(p))}</p></div>`;
  };
  const main = rows.filter((p) => !p.advanced), more = rows.filter((p) => p.advanced);
  return `<div class="man-form" data-op="${esc(form.op)}">${main.map(row).join('')}
    ${more.length ? `<details class="ba-fixed man-more"><summary>${icon('chevron-right', 14)}More settings (${more.length})</summary>${more.map(row).join('')}</details>` : ''}</div>`;
}
export function readForm(root, form) {
  const out = {};
  for (const p of form.params || []) {
    const k = p.key;
    const sel = (q) => root.querySelector(`${q}`);
    if (p.widget === 'rules') {
      const box = root.querySelector(`[data-rules="${CSS.escape(k)}"]`);
      if (!box) continue;
      const rules = [...box.querySelectorAll('.man-rule')].map((r) => {
        const auto = r.querySelector('[data-rule="auto"]').checked;
        const t = r.querySelector('[data-rule="threshold"]').value;
        return { channel: r.querySelector('[data-rule="channel"]').value, op: (r.querySelector('[data-rule-op].on') || { dataset: { ruleOp: '>' } }).dataset.ruleOp,
          threshold: auto ? 'auto' : (t === '' ? null : Number(t)) };
      }).filter((r) => r.channel);
      if (rules.length) out[k] = rules;
      continue;
    }
    if (p.widget === 'map') {
      const box = root.querySelector(`[data-map="${CSS.escape(k)}"]`);
      if (!box) continue;
      const m = {};
      box.querySelectorAll('.man-map-row').forEach((r) => {
        const key = r.querySelector('[data-map-key]').value.trim(), val = r.querySelector('[data-map-val]').value.trim();
        if (!key || val === '') return;
        let x = val;
        if (/^[[{]/.test(val)) { try { x = JSON.parse(val); } catch { x = val; } }
        else if (k === 'standards' || k === 'dilutions') x = Number(val);
        m[key] = x;
      });
      if (Object.keys(m).length) out[k] = m;
      continue;
    }
    if (p.widget === 'multi') {
      const got = [...root.querySelectorAll(`[data-f-multi="${CSS.escape(k)}"]:checked`)].map((x) => x.value);
      if (got.length) out[k] = got;
      continue;
    }
    if (p.widget === 'choice' && (p.choices || []).length <= 3) {
      const b = root.querySelector(`[data-f-choice="${CSS.escape(k)}"].on`);
      if (b) out[k] = JSON.parse(b.dataset.val);
      continue;
    }
    const el = sel(`[data-f="${CSS.escape(k)}"]`);
    if (!el) continue;
    const word = root.querySelector(`[data-f-word="${CSS.escape(k)}"]`);
    if (word && word.checked) { out[k] = word.value; continue; }
    if (el.type === 'checkbox') { if (el.checked !== !!p.default || p.value != null) out[k] = el.checked; continue; }
    const v = el.value;
    if (v === '') continue;
    if (p.widget === 'number' || p.widget === 'integer') out[k] = Number(v);
    else if (p.widget === 'lines') out[k] = v.split('\n').map((x) => x.trim()).filter(Boolean);
    else if (p.widget === 'json') { try { out[k] = JSON.parse(v); } catch { out[k] = v; } }
    else if (p.widget === 'choice') out[k] = (p.choices || []).find((c) => String(c) === v) ?? v;
    else out[k] = v;
  }
  return out;
}

function drawForm(el) {
  const F = M.form;
  const who = F.form.kind ? `<div class="man-who" role="radiogroup" aria-label="Who decides this step">${MODES.map(([k, l]) => `<button type="button" role="radio" data-man="form-mode" data-mode="${k}" class="${(F.mode || 'manual') === k ? 'on' : ''}" aria-checked="${(F.mode || 'manual') === k}">${esc(l)}</button>`).join('')}</div>
    <p class="hint">${{ manual: 'You set the values.', assisted: 'The AI fills in the values; you check them and run.', auto: 'The AI sets the values and runs the step.' }[F.mode || 'manual']}</p>` : '';
  const from = F.from_suggestion ? `<div class="man-from"><p>From the AI’s suggestion: what you change makes it your decision.</p>${F.why ? `<p class="hint">${esc(F.why)}</p>` : ''}</div>` : '';
  el.innerHTML = `<div class="bp-head"><h2 class="bp-title">${esc(F.sid ? 'Change the step' : F.at ? 'New step, before the selected one' : 'New step')}</h2><button type="button" class="icon-btn small" data-man="close-panel" aria-label="Cancel">${icon('x', 16)}</button></div>
    <div class="ba-body"><div class="man-form-head"><b>${esc(F.form.name)}</b>${F.form.kind_label ? `<span class="man-pick-kind">${esc(F.form.kind_label)}</span>` : ''}</div>
      ${who}${from}
      <form id="man-form" class="man-form-wrap" novalidate>${formHtml(F.form)}
        ${F.err ? `<p class="ba-err" role="alert">${esc(F.err)}</p>` : ''}
        <div class="ba-actions">${(F.mode || 'manual') === 'assisted' && !F.filled ? `<button type="button" class="btn" data-man="fill">${icon('message-square', 14)}Fill in the AI’s values</button>` : ''}
          ${F.op === 'custom_step' ? `<button type="button" class="btn" data-man="try-code" title="Runs the code once in the sandbox; nothing is stored (Shift-Enter in the editor)">${icon('play', 14)}Try it</button>` : ''}
          <button type="submit" class="btn primary" ${M.busy ? 'disabled' : ''}>${F.sid ? 'Apply' : (F.mode === 'auto' ? 'Let the AI set it and run' : 'Run the step')}</button>
          <button type="button" class="btn" data-man="close-panel">Cancel</button></div>
        <p class="ba-foot">${F.sid ? 'Applying runs the analysis again from the files with these values. Undo takes it back.' : 'Running adds the step to the analysis and shows its result. Undo takes it back.'}</p></form></div>`;
}
function drawSuggestion(el) {
  const g = M.sug;
  if (!g.op) {
    el.innerHTML = `<div class="bp-head"><h2 class="bp-title">Suggestion</h2><button type="button" class="icon-btn small" data-man="close-panel" aria-label="Dismiss">${icon('x', 16)}</button></div>
      <div class="ba-body"><div class="ba-sug"><div class="sug-h"><span class="sug-tag">Suggested</span><span class="hint">${g.via === 'model' ? 'by the AI' : 'from the steps’ rules'}</span></div><p class="sug-why">${esc(g.reason || 'The analysis has its steps.')}</p>${g.note ? `<p class="hint">${esc(g.note)}</p>` : ''}
        <div class="ba-actions"><button type="button" class="btn primary small" data-man="finish">Finish</button><button type="button" class="btn small" data-man="close-panel">Dismiss</button></div></div></div>`;
    return;
  }
  const rows = ((g.form || {}).params || []).filter((p) => p.value != null && p.value !== '' && !(Array.isArray(p.value) && !p.value.length) && !(typeof p.value === 'object' && !Array.isArray(p.value) && !Object.keys(p.value).length));
  const val = (p) => (p.widget === 'rules' ? p.value.map((r) => `${r.channel} ${r.op === '<' ? 'below' : 'above'} ${typeof r.threshold === 'number' ? fmt(r.threshold) : 'the valley'}`).join(' and ')
    : p.widget === 'map' ? Object.entries(p.value).slice(0, 6).map(([a, b]) => `${a}: ${typeof b === 'object' ? JSON.stringify(b) : b}`).join(', ') : fmt(p.value));
  el.innerHTML = `<div class="bp-head"><h2 class="bp-title">Suggestion</h2><button type="button" class="icon-btn small" data-man="close-panel" aria-label="Dismiss">${icon('x', 16)}</button></div>
    <div class="ba-body"><div class="ba-sug" role="status"><div class="sug-h"><span class="sug-tag">Next: ${esc(g.name)}</span><span class="hint">${g.via === 'model' ? 'by the AI' : 'from the steps’ rules'}</span></div>
      ${rows.length ? `<ul class="sug-ch">${rows.map((p) => `<li>${esc(p.name)}: ${esc(val(p))}${p.unit ? ` ${esc(p.unit)}` : ''}</li>`).join('')}</ul>` : ''}
      ${g.reason ? `<p class="sug-why">${esc(g.reason)}</p>` : ''}${g.note ? `<p class="hint">${esc(g.note)}</p>` : ''}
      <div class="ba-actions"><button type="button" class="btn primary small" data-man="accept">Accept and run</button><button type="button" class="btn small" data-man="sug-edit">Edit</button><button type="button" class="btn small" data-man="close-panel">Dismiss</button></div>
      <p class="hint">Accepted as it is, the step is recorded as the AI’s suggestion that you confirmed; edited, it is your decision.</p></div></div>`;
}
function drawFinish(el) {
  const st = M.st || {};
  const open = st.open_findings || [];
  const probs = (st.outputs || {}).problems || [];
  el.innerHTML = `<div class="bp-head"><h2 class="bp-title">Finish</h2><button type="button" class="icon-btn small" data-man="close-panel" aria-label="Close">${icon('x', 16)}</button></div>
    <div class="ba-body">
      ${open.length ? `<div class="ba-sec"><h3 class="ba-h">Say how each finding is handled</h3>${open.map((f) => `<form class="man-ack man-ack-block" data-key="${esc(f.key)}"><p class="sev-${esc(f.severity)}">${icon('circle-alert', 14)}<span>${esc(f.message)}</span></p>
        <input type="text" name="handling" placeholder="e.g. excluded, or reported with a caveat" aria-label="How this finding is handled" required><button type="submit" class="btn small">Acknowledge</button></form>`).join('')}</div>`
      : '<p class="ba-none">Every finding is handled.</p>'}
      ${probs.length ? `<div class="ba-sec"><h3 class="ba-h">Tables not written yet</h3><p class="ba-none">${esc(probs.map((p) => `${p.file} (${p.problem})`).join(', '))}. Add a “Write” step, or finish without them.</p></div>` : ''}
      <div class="ba-actions"><button type="button" class="btn primary" data-man="do-finish" ${open.length ? 'disabled' : ''}>Write the report and methods</button>
        ${probs.length ? `<button type="button" class="btn" data-man="do-finish" data-force="1" ${open.length ? 'disabled' : ''}>Finish without them</button>` : ''}</div>
      <p class="ba-foot">No model writes this: the report’s sentences come from the stored results, and the methods name who decided each step. Changing a step afterwards opens the analysis again.</p></div>`;
}
function drawContinue(el) {
  el.innerHTML = `<div class="bp-head"><h2 class="bp-title">Let the AI continue</h2><button type="button" class="icon-btn small" data-man="close-panel" aria-label="Cancel">${icon('x', 16)}</button></div>
    <div class="ba-body"><p class="ba-none">The AI continues from your ${(B.doc.steps || []).length} step${(B.doc.steps || []).length === 1 ? '' : 's'}. It keeps them as you set them and asks before changing one; its own steps are marked AI. You can take over at any step.</p>
      <form id="man-continue"><label class="bp-name" for="man-note">What should it do from here? <span class="hint">optional</span></label>
        <textarea id="man-note" rows="3" placeholder="e.g. gate the T cells and compare the groups"></textarea>
        <div class="ba-actions"><button type="submit" class="btn primary">${icon('route', 14)}Continue with the AI</button><button type="button" class="btn" data-man="close-panel">Cancel</button></div></form>
      <p class="ba-foot">Decisions you set to “I decide” in Settings stop and ask you; the review switches still apply.</p></div>`;
}

// ------------------------------------------------------------------ actions
function close() { M.panel = null; M.form = null; M.sug = null; M.insertAt = null; redrawBench(); }
async function openForm(op, { values = null, sid = null, at = null, actor = 'scientist', from_suggestion = false, mode = null } = {}) {
  let form;
  try {
    form = await api(`/api/manual/${enc(B.run)}/form?op=${enc(op)}${sid ? `&step=${enc(sid)}` : ''}`);
  } catch (e) { B.ctx.toast(e.message, true); return; }
  if (values) form.params.forEach((p) => { if (p.key in values) p.value = values[p.key]; });
  M.form = { op, form, sid, at, actor, from_suggestion, mode: mode || (form.kind ? stepDefaultMode(form.kind) : null), look: null, err: null, filled: !!values,
    values: Object.fromEntries(form.params.map((p) => [p.key, p.value])) };
  M.panel = 'form';
  redrawBench();
  openDrawer();
  scheduleLook();
}
function stepDefaultMode(kind) {
  const w = window.BAWho && window.BAWho.analysisMode && window.BAWho.analysisMode(kind, M.st && M.st.assay);
  return w || 'manual';
}
let lookTimer = null;
function scheduleLook() {
  clearTimeout(lookTimer);
  if (!M.form || M.form.op !== 'flow_gate') return;
  lookTimer = setTimeout(async () => {
    const F = M.form;
    if (!F) return;
    const root = document.querySelector('#man-form');
    const args = root ? readForm(root, F.form) : F.values;
    F.values = { ...F.values, ...args };
    if (!(args.rules || []).length || !args.rules.some((r) => r.channel)) return;
    try { F.look = await api(`/api/manual/${enc(B.run)}/look`, { method: 'POST', json: { op: F.op, args } }); } catch { F.look = null; }
    if (M.form === F) { const el = document.querySelector('#bench-result'); if (el) drawLook(el); }
  }, 350);
}
// a custom step the scientist writes: "Try it" runs the code once in the sandbox (POST /look), nothing is stored
async function tryCode() {
  const F = M.form;
  const root = document.querySelector('#man-form');
  if (!F || F.op !== 'custom_step' || !root) return;
  const args = readForm(root, F.form);
  F.values = { ...F.values, ...args };
  F.trying = true; F.look = null;
  const paint = () => {             // only the outputs: the editor keeps its cursor and scroll
    const out = document.querySelector('#bench-result .man-try-out');
    if (out) out.innerHTML = customTryHtml(F);
    else { const el = document.querySelector('#bench-result'); if (el) drawLook(el); }
  };
  paint();
  try { F.look = await api(`/api/manual/${enc(B.run)}/look`, { method: 'POST', json: { op: F.op, args } }); }
  catch (e) { F.look = { custom: { error: String(e.message || e) } }; }
  F.trying = false;
  if (M.form === F) paint();
}
document.addEventListener('code-run', (e) => { if (e.target.closest('#bench-result .man-code') && M.form && M.form.op === 'custom_step') tryCode(); });
async function runForm() {
  const F = M.form;
  const root = document.querySelector('#man-form');
  if (!F || !root) return;
  const args = readForm(root, F.form);
  if (F.mode === 'auto' && !F.sid) {
    const got = await act(() => api(`/api/manual/${enc(B.run)}/suggest`, { method: 'POST', json: { op: F.op, args } }));
    if (!got) return;
    Object.assign(args, got.args);
  }
  const actor = F.mode === 'auto' && !F.sid ? 'ai' : F.from_suggestion && JSON.stringify(args) === JSON.stringify(F.suggested || null) ? 'ai_confirmed' : 'scientist';
  if (M.busy) return;
  M.busy = true; paintBusy();
  let r = null;
  try {
    r = await (F.sid
      ? api(`/api/manual/${enc(B.run)}/steps/${enc(F.sid)}`, { method: 'PUT', json: { args } })
      : api(`/api/manual/${enc(B.run)}/steps`, { method: 'POST', json: { op: F.op, args, actor, at: F.at, from_suggestion: !!F.from_suggestion, mode: null } }));
  } catch (e) {
    // the tool's own reason, next to the form: nothing was recorded
    F.err = String(e.message || e);
    F.form.params.forEach((p) => { if (p.key in args) p.value = args[p.key]; });
  } finally { M.busy = false; }
  if (!r) { if (M.form === F) { drawForm(document.querySelector('#bench-adjust')); const el = document.querySelector('#bench-result'); if (el) drawLook(el); } return; }
  const mid = (r.step || {}).id;
  M.panel = null; M.form = null; M.insertAt = null;
  B.ctx.toast(F.sid ? 'Changed; the analysis ran again from the files.' : `${(r.step && r.step.tool) ? F.form.name : 'The step'} ran.`);
  await refresh(mid, r);
}
async function suggest(text = '') {
  const r = await act(() => api(`/api/manual/${enc(B.run)}/suggest`, { method: 'POST', json: { text } }));
  if (!r) return;
  M.sug = r; M.panel = 'suggest';
  redrawBench(); openDrawer();
}
async function accept() {
  const g = M.sug;
  if (!g || !g.op) return;
  const r = await act(() => api(`/api/manual/${enc(B.run)}/steps`, { method: 'POST', json: { op: g.op, args: g.args, actor: 'ai_confirmed', reason: g.reason || '' } }),
    `${g.name}: accepted and run.`);
  if (!r) return;
  M.panel = null; M.sug = null;
  await refresh((r.step || {}).id, r);
}
function openDrawer() { if (matchMedia('(max-width: 1024px)').matches) { B.drawer = true; document.querySelector('#bench .bench-grid')?.classList.add('drawer-open'); } }

document.addEventListener('click', async (e) => {
  if (!e.target.closest) return;
  if (M.menu && !e.target.closest('.who-menu') && !e.target.closest('[data-who]')) { M.menu = null; if (document.querySelector('.who-menu')) redrawBench(); }
  const w = e.target.closest('#bench [data-who]');
  if (w) { e.preventDefault(); e.stopPropagation(); M.menu = M.menu === w.dataset.who ? null : w.dataset.who; redrawBench(); document.querySelector('.who-menu [aria-checked="true"]')?.focus(); return; }
  const wm = e.target.closest('#bench [data-who-mode]');
  if (wm) {
    e.preventDefault();
    const sid = wm.dataset.whoStep, mode = wm.dataset.whoMode || null;
    M.menu = null;
    const r = await act(() => api(`/api/runs/${enc(B.run)}/step-mode`, { method: 'POST', json: { step: sid, mode } }), (x) => `Who decides this step: ${x.label}.`);
    if (r) await refresh(null); else redrawBench();
    return;
  }
  const t = e.target.closest('#bench [data-man]');
  if (!t) return;
  const a = t.dataset.man;
  if (a === 'add') { M.panel = M.panel === 'palette' ? null : 'palette'; M.form = null; M.sug = null; redrawBench(); if (M.panel) setTimeout(() => document.querySelector('#man-q')?.focus(), 0); return; }
  if (a === 'close-panel') { e.preventDefault(); return close(); }
  if (a === 'pick') return openForm(t.dataset.op, { at: M.insertAt || null });
  if (a === 'insert') { M.insertAt = t.dataset.mid; M.panel = 'palette'; M.form = null; redrawBench(); return; }
  if (a === 'edit') {
    const s = ((M.st && M.st.steps) || []).find((x) => x.id === t.dataset.mid);
    if (s) return openForm(s.tool, { sid: s.id });
    return;
  }
  if (a === 'move') {
    const r = await act(() => api(`/api/manual/${enc(B.run)}/move`, { method: 'POST', json: { step: t.dataset.mid, by: Number(t.dataset.by) } }), 'Moved; the analysis ran again from the files.');
    if (r) await refresh(t.dataset.mid, r);
    return;
  }
  if (a === 'remove') {
    M.removeErr = null;
    const cascade = !!t.dataset.cascade;
    let r = null;
    M.busy = true; paintBusy();
    try { r = await api(`/api/manual/${enc(B.run)}/steps/${enc(t.dataset.mid)}${cascade ? '?cascade=true' : ''}`, { method: 'DELETE' }); } catch (err) {
      M.removeErr = { mid: t.dataset.mid, text: String(err.message || err) };
    }
    M.busy = false;
    if (r) { B.ctx.toast(`Removed ${r.removed.length} step${r.removed.length === 1 ? '' : 's'}; Undo takes it back.`); await refresh(null, r); } else redrawBench();
    return;
  }
  if (a === 'undo' || a === 'redo') {
    const r = await act(() => api(`/api/manual/${enc(B.run)}/${a}`, { method: 'POST' }), (x) => `${a === 'undo' ? 'Undone' : 'Redone'}: ${x.undone || x.redone}.`);
    if (r) { M.panel = null; await refresh(null, r); }
    return;
  }
  if (a === 'suggest') return suggest();
  if (a === 'accept') return accept();
  if (a === 'sug-edit') {
    const g = M.sug;
    M.sug = null;
    await openForm(g.op, { values: g.args, from_suggestion: true });
    if (M.form) M.form.suggested = g.args;
    return;
  }
  if (a === 'fill') {
    const F = M.form;
    const root = document.querySelector('#man-form');
    const partial = root ? readForm(root, F.form) : {};
    const g = await act(() => api(`/api/manual/${enc(B.run)}/suggest`, { method: 'POST', json: { op: F.op, args: partial } }));
    if (!g) return;
    F.form.params.forEach((p) => { if (p.key in g.args) p.value = g.args[p.key]; });
    F.why = g.reason || '';
    F.filled = true; F.from_suggestion = true; F.suggested = g.args;
    drawForm(document.querySelector('#bench-adjust')); scheduleLook();
    return;
  }
  if (a === 'try-code') { tryCode(); return; }
  if (a === 'form-mode') { M.form.mode = t.dataset.mode; drawForm(document.querySelector('#bench-adjust')); return; }
  if (a === 'use-valley') {
    const box = document.querySelector('#man-form .man-rules');
    const row = box && [...box.querySelectorAll('.man-rule')].find((r) => r.querySelector('[data-rule="channel"]').value === t.dataset.ch);
    if (row) { const inp = row.querySelector('[data-rule="threshold"]'); row.querySelector('[data-rule="auto"]').checked = false; inp.disabled = false; inp.value = t.dataset.v; inp.focus(); }
    return;
  }
  if (a === 'rule-add' || a === 'rule-x' || a === 'map-add') {
    const F = M.form, root = document.querySelector('#man-form');
    if (!F || !root) return;
    const vals = readForm(root, F.form);
    F.form.params.forEach((p) => { if (p.key in vals) p.value = vals[p.key]; });
    const rp = F.form.params.find((p) => p.widget === 'rules');
    if (a === 'rule-add' && rp) rp.value = [...(rp.value || []), { channel: '', op: '>', threshold: null }];
    if (a === 'rule-x' && rp) rp.value = (rp.value || []).filter((_, i) => i !== Number(t.dataset.i));
    if (a === 'map-add') { const mp = F.form.params.find((p) => p.key === t.dataset.key); mp.value = { ...(mp.value || {}), '': '' }; }
    drawForm(document.querySelector('#bench-adjust'));
    return;
  }
  if (a === 'finish') { M.panel = 'finish'; M.form = null; M.sug = null; await loadState(true); redrawBench(); openDrawer(); return; }
  if (a === 'do-finish') {
    const r = await act(() => api(`/api/manual/${enc(B.run)}/finish`, { method: 'POST', json: { force: !!t.dataset.force } }), 'The report and the methods are written: no model was used.');
    if (r) { M.panel = null; setState(r); await B.ctx.loadRuns(); B.ctx.go(`#/run/${enc(B.run)}/results`); }
    return;
  }
  if (a === 'continue') { M.panel = 'continue'; M.form = null; M.sug = null; redrawBench(); openDrawer(); setTimeout(() => document.querySelector('#man-note')?.focus(), 0); return; }
  if (a === 'take-over') {
    const r = await act(() => api(`/api/manual/${enc(B.run)}/take-over`, { method: 'POST' }), 'You have taken over: the AI stopped at its step. Carry on by hand.');
    if (r) { stopPoll(); M.panel = null; await refresh(null, r); B.ctx.loadRuns && B.ctx.loadRuns(); if (window.BA && window.BA.reload) window.BA.reload(); }
    return;
  }
  if (a === 'from-run') {
    const r = await act(() => api('/api/manual/from-run', { method: 'POST', json: { run: B.run, upto_step: t.dataset.upto || null } }),
      (x) => `A new version with ${x.steps} step${x.steps === 1 ? '' : 's'}: carry on by hand.`);
    if (r) { await B.ctx.loadRuns(); B.ctx.go(`#/run/${enc(r.id)}/analysis`); }
  }
}, true);
document.addEventListener('submit', async (e) => {
  const f = e.target;
  if (!f.closest || !f.closest('#bench')) return;
  if (f.id === 'man-form') { e.preventDefault(); return runForm(); }
  if (f.id === 'man-continue') {
    e.preventDefault();
    const note = (f.querySelector('#man-note') || {}).value || '';
    const r = await act(() => api(`/api/manual/${enc(B.run)}/continue`, { method: 'POST', json: { note } }), 'The AI continues from your steps. Take over at any time.');
    if (r) { setState(r); M.panel = null; redrawBench(); startPoll(); B.ctx.loadRuns && B.ctx.loadRuns(); }
    return;
  }
  if (f.classList.contains('man-ack')) {
    e.preventDefault();
    const handling = f.querySelector('[name="handling"]').value.trim();
    if (!handling) { f.querySelector('[name="handling"]').focus(); return B.ctx.toast('Say how the finding is handled.', true); }
    const r = await act(() => api(`/api/manual/${enc(B.run)}/acknowledge`, { method: 'POST', json: { key: f.dataset.key, handling } }), 'Acknowledged; it is listed with its handling in the report.');
    if (r) { const keep = M.panel; await refresh(null, r); if (keep === 'finish') { M.panel = 'finish'; redrawBench(); } }
  }
});
document.addEventListener('input', (e) => {
  if (e.target.id === 'man-q') {
    M.q = e.target.value;
    const el = document.querySelector('#bench-result');
    if (el) { const pos = e.target.selectionStart; drawPalette(el); const q = document.querySelector('#man-q'); if (q) { q.focus(); q.setSelectionRange(pos, pos); } }
    return;
  }
  if (e.target.closest && e.target.closest('#man-form')) scheduleLook();
});
document.addEventListener('change', (e) => {
  const t = e.target;
  if (!t.closest || !t.closest('#man-form')) return;
  if (t.dataset.rule === 'auto') { const inp = t.closest('.man-rule').querySelector('[data-rule="threshold"]'); inp.disabled = t.checked; }
  if (t.dataset.fWord) { const inp = t.closest('.bp-ctl').querySelector('input[type="number"]'); inp.disabled = t.checked; }
  scheduleLook();
});
document.addEventListener('click', (e) => {
  const b = e.target.closest && e.target.closest('#man-form [data-f-choice], #man-form [data-rule-op]');
  if (!b) return;
  b.parentElement.querySelectorAll('button').forEach((x) => { x.classList.toggle('on', x === b); x.setAttribute('aria-checked', String(x === b)); });
  scheduleLook();
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && M.menu) { M.menu = null; redrawBench(); }
});

// ------------------------------------------------------------------ the bench calls in when it draws
const baseResult = hooks.result;
hooks.result = (el, s) => {
  const done = baseResult(el, s);
  if (!done) setTimeout(() => decorateFindings(s), 0);
  return done;
};
// a bench for another analysis: forget this one's panels (synchronously, before it draws)
hooks.mounting = () => {
  if (M.run !== B.run) { Object.assign(M, { st: null, panel: null, form: null, sug: null, q: '', removeErr: null, menu: null, insertAt: null }); stopPoll(); }
};
// then read the session and draw again
hooks.mounted = async () => {
  if (!isManual()) { stopPoll(); return; }
  const fresh = M.run !== B.run;
  await loadState();
  if (fresh && M.st && !M.st.steps.length) M.panel = 'palette';
  if (running()) startPoll();
  redrawBench();
};

// the gate editor (adjust.js) in a manual analysis changes the gate step itself (POST .../gate-changes)
window.BAManual = {
  isManual: (run) => !!(B.doc && B.doc.manual && B.run === run),
  async applyGateChanges(run, changes) {
    const r = await act(() => api(`/api/manual/${enc(run)}/gate-changes`, { method: 'POST', json: { changes } }), 'The gate changed; the analysis ran again from the files.');
    if (r) await refresh(null, r);
    return !!r;
  },
};
