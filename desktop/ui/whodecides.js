// Who decides (whodecides.py): for each kind of decision, "I decide", "AI suggests, I confirm" or "AI decides".
//
//   Settings › Analysis › Who decides: the lab's choice per kind (gates and thresholds, QC and exclusions,
//     segmentation, curve models and fits, reference choices, naming, statistics), and per assay under Advanced. The
//     "Confirm ... with me" switches stay: they are the assisted mode of the decisions their review checkpoints cover,
//     and the rows say so where they set the mode.
//   The start sheet (start.js): this analysis's choice, or "I'll do it myself" (a manual analysis, no model).
//   The bench (bench.js, manual.js): who decides one step, in Adjust.
//   The decide card: an AI run holds a decision the scientist makes ("I decide": the step's form, filled from the
//     data, no AI values) or confirms ("AI suggests, I confirm": the AI's values), through the review machinery.
import { icon } from './icons.js';
import { formHtml, readForm } from './manual.js';
import { bench as B, reloadBench } from './bench.js';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const enc = encodeURIComponent;
export const MODES = [['manual', 'I decide'], ['assisted', 'AI suggests, I confirm'], ['auto', 'AI decides']];
const MODE = Object.fromEntries(MODES);
const W = { table: null };

// ------------------------------------------------------------------ the bench: who decides one step
const KIND_WORDS = { gates: 'Gates and thresholds', qc: 'QC and exclusions', segmentation: 'Segmentation', curves: 'Curve models and fits',
  reference: 'Reference choices', naming: 'Naming', statistics: 'Statistics' };
function stepControl(s) {
  if (!s || !s.decision) return '';
  if (!W.table && !W.loading) { W.loading = true; loadTable(); }
  const kind = { label: KIND_WORDS[s.decision] || s.decision };
  const cur = s.mode || '';
  return `<div class="ba-sec wd-step"><h3 class="ba-h">Who decides this step <span class="ba-status">${esc(kind.label)}</span></h3>
    <div class="seg small wd-seg" role="radiogroup" aria-label="Who decides ${esc(s.name)}">${MODES.map(([k, l]) => `<button type="button" role="radio" data-wd-step="${esc(s.id)}" data-wd-mode="${k}" class="${cur === k ? 'on' : ''}" aria-checked="${cur === k}">${esc(l)}</button>`).join('')}</div>
    <p class="hint">${cur ? { manual: 'Kept as you set it: an AI that continues or revises this analysis asks before changing it.', assisted: 'The AI may propose a change; you confirm it.', auto: 'The AI may redo it.' }[cur] : 'Not set for this step: the analysis’s choice applies.'}${cur ? ' <button type="button" class="linkish" data-wd-step="' + esc(s.id) + '" data-wd-mode="">Use the analysis’s choice</button>' : ''}</p></div>`;
}
function analysisMode(kind, assay) {
  const t = W.table;
  if (!t) return null;
  const e = ((t.effective || {})[assay] || {})[kind];
  return e ? e.mode : null;
}
window.BAWho = { stepControl, analysisMode };
async function loadTable() { try { W.table = await window.BA.api('/api/whodecides'); } catch { /* the steps start as I decide */ } }

document.addEventListener('click', async (e) => {
  const b = e.target.closest && e.target.closest('#bench [data-wd-step]');
  if (!b) return;
  e.preventDefault();
  try {
    const r = await B.ctx.api(`/api/runs/${enc(B.run)}/step-mode`, { method: 'POST', json: { step: b.dataset.wdStep, mode: b.dataset.wdMode || null } });
    B.ctx.toast(`Who decides this step: ${r.label}.`);
    await reloadBench(b.dataset.wdStep);
  } catch (err) { B.ctx.toast(String(err.message || err), true); }
});

// ------------------------------------------------------------------ Settings › Analysis › Who decides
const DEFAULT_WORD = { manual: 'I decide', assisted: 'AI suggests, I confirm', auto: 'AI decides' };
const SHORT_WORD = { manual: 'I decide', assisted: 'AI suggests', auto: 'AI decides' };
function sourceWords(src, t) {
  if (!src) return '';
  if (src === 'lab') return 'the lab’s choice for this kind';
  if (src === 'assay') return 'set for this assay';
  if (src === 'default') return 'the default';
  if (src.startsWith('setting:')) {
    const key = src.split(':')[1];
    const lab = ((window.BASettings && window.BASettings.layoutState.settings) || []).find((s) => s.key === key);
    return `from “${lab ? lab.label : key}”`;
  }
  return src;
}
export function decideGroups(row, t) {
  if (!t) return [];
  W.table = t;
  const sel = (attrs, cur, dflt, label) => `<select ${attrs} aria-label="${esc(label)}"><option value="">${esc(dflt)}</option>${MODES.map(([k, l]) => `<option value="${k}" ${cur === k ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
  const kinds = t.kinds.map((k) => {
    const cur = (t.lab || {})[k.key] || '';
    const used = t.assays.filter((a) => a.kinds.includes(k.key));
    const modes = [...new Set(used.map((a) => ((t.effective[a.key] || {})[k.key] || {}).mode))];
    const dflt = cur ? 'Not set' : modes.length === 1 ? `Not set: ${SHORT_WORD[modes[0]]}` : 'Not set: per assay';
    return row({ key: `wd.${k.key}`, label: k.label, help: k.help,
      search: `who decides ${k.label} manual assisted automatic i decide ai suggests confirm`, cls: cur ? 'pinned' : '',
      value: sel(`data-wd-kind="${esc(k.key)}"`, cur, dflt, `${k.label}: who decides`) });
  });
  const per = [];
  for (const a of t.assays) {
    for (const kk of a.kinds) {
      const k = t.kinds.find((x) => x.key === kk);
      const cur = ((t.assay_values || {})[a.key] || {})[kk] || '';
      const eff = (t.effective[a.key] || {})[kk] || {};
      const dflt = cur ? 'The lab’s choice' : `Not set: ${SHORT_WORD[eff.mode] || 'AI decides'}`;
      per.push(row({ key: `wd.${a.key}.${kk}`, label: `${a.label}: ${k.label.toLowerCase()}`,
        help: cur ? `Set for ${a.label.toLowerCase()}.` : `${DEFAULT_WORD[eff.mode] || 'AI decides'}, ${sourceWords(eff.source, t)}.`,
        search: `who decides ${a.label} ${k.label}`, cls: cur ? 'pinned' : '',
        value: sel(`data-wd-assay="${esc(a.key)}" data-wd-akind="${esc(kk)}"`, cur, dflt, `${a.label}, ${k.label}: who decides`) }));
    }
  }
  return [{ group: 'Who decides', rows: [row({ key: 'wd.intro', label: 'For each kind of decision', search: 'who decides',
      help: 'I decide: the analysis stops and you set it. AI suggests, I confirm: the AI proposes and waits for you. AI decides: it goes ahead. Not set: the “Confirm … with me” switches below decide (on is AI suggests, I confirm), per assay. An analysis can choose otherwise when it starts, and each step in the bench too.',
      value: '<span class="st-text">Lab defaults</span>' }), ...kinds] },
    { group: 'Who decides, per assay', advanced: true, rows: per }];
}
document.addEventListener('change', async (e) => {
  const t = e.target;
  if (!t.closest || !t.closest('#st-page') || !(t.dataset.wdKind || t.dataset.wdAssay)) return;
  const cur = W.table || {};
  const lab = { ...(cur.lab || {}) };
  const assays = JSON.parse(JSON.stringify(cur.assay_values || {}));
  if (t.dataset.wdKind) { if (t.value) lab[t.dataset.wdKind] = t.value; else delete lab[t.dataset.wdKind]; } else {
    const a = (assays[t.dataset.wdAssay] ||= {});
    if (t.value) a[t.dataset.wdAkind] = t.value; else delete a[t.dataset.wdAkind];
  }
  try {
    W.table = await window.BA.api('/api/whodecides', { method: 'PUT', json: { lab, assays } });
    window.BA.toast(t.value ? `Who decides: ${MODE[t.value]}, saved as the lab default.` : 'Back to the default.');
    if (window.BASettings) window.BASettings.render();
  } catch (err) { window.BA.toast(String(err.message || err), true); }
});

// ------------------------------------------------------------------ the start sheet: this analysis
export function startDecideHtml(S, esc2 = esc) {
  const ch = S.decide || 'lab';
  const opts = [['lab', 'Lab settings'], ['manual', 'I’ll do it myself'], ['assisted', 'AI suggests, I confirm'], ['auto', 'AI decides']];
  return `<div class="ss-who"><span class="ss-sub" id="ss-who-l">Who decides</span>
    <div class="seg small ss-who-seg" role="radiogroup" aria-labelledby="ss-who-l">${opts.map(([k, l]) => `<button type="button" role="radio" data-ss-who="${k}" class="${ch === k ? 'on' : ''}" aria-checked="${ch === k}">${esc2(l)}</button>`).join('')}</div>
    <p class="hint ss-who-hint">${{ lab: 'Each kind of decision as Settings › Who decides says.', manual: 'You build the analysis in the bench, step by step, with no model; ask the AI to suggest a step or continue whenever you want.',
      assisted: 'The AI proposes each decision (gates, curves, references, tests…) and waits for you to confirm it.', auto: 'The AI makes every decision and shows you the result; you can still change any step afterwards.' }[ch]}</p></div>`;
}

// ------------------------------------------------------------------ a live AI run: take over by hand
export function takeOverBar(d) {
  if (!d || !['running', 'queued'].includes(d.status) || (d.files || []).includes('manual.json')) return '';
  return `<div class="wd-take" role="status"><span>The AI is working on this analysis.</span><button type="button" class="btn small" data-wd-take="${esc(d.id)}">${icon('circle-pause', 14)}Take over by hand</button></div>`;
}
document.addEventListener('click', async (e) => {
  const b = e.target.closest && e.target.closest('[data-wd-take]');
  if (!b) return;
  b.disabled = true;
  window.BA.toast('Stopping the AI at its next step…');
  try {
    const r = await window.BA.api(`/api/runs/${enc(b.dataset.wdTake)}/take-over`, { method: 'POST' });
    window.BA.toast('You have taken over: its steps so far are in the bench, marked AI. Carry on by hand.');
    await window.BA.loadRuns();
    location.hash = `#/run/${enc(r.id)}/analysis`;
  } catch (err) { b.disabled = false; window.BA.toast(String(err.message || err), true); }
});

// ------------------------------------------------------------------ the decide card: a decision the AI holds for you
const DC = { form: null, id: null };
export function decideCard(r, runId) {
  DC.form = r.form; DC.id = r.id; DC.run = runId; DC.mode = r.mode;
  const lk = r.look || {};
  const hints = (lk.hints || []).filter((h) => !h.error);
  const figs = lk.figures || [];
  const manual = r.mode === 'manual';
  return `<div class="question review wd-card" role="alert"><div class="who">${esc(r.kind_label)}: ${manual ? 'you decide' : 'the AI suggests, you confirm'}</div>
    <h3 class="wd-title">${esc(r.title)}</h3>
    <p class="wd-struct">${esc(manual ? `The AI wants to run this step (${r.structure}). It does not choose the values: you do.` : `The AI chose these values (${r.structure}). Confirm them, change them, or send the step back.`)}</p>
    ${r.note ? `<p class="review-note">The AI: “${esc(r.note)}”</p>` : ''}
    <div class="wd-cols"><form id="wd-form" class="wd-form" novalidate>${formHtml(r.form, 'wd')}</form>
      ${figs.length || hints.length ? `<div class="wd-look">${figs.map((f) => `<figure class="br-fig"><img src="${esc(`/api/runs/${enc(runId)}/bench/files/${f.path.split('/').map(enc).join('/')}`)}" alt="${esc(`${f.channel} histogram`)}"><figcaption>${esc(f.channel)}, every sample</figcaption></figure>`).join('')}
        ${hints.map((h) => `<p class="hint"><b>${esc(h.label || h.channel)}</b>: ${esc(h.text)}${h.valley != null ? ` <button type="button" class="btn small" data-wd-valley="${esc(h.channel)}" data-v="${h.valley}">Use ${esc(String(h.valley))}</button>` : ''}</p>`).join('')}</div>` : ''}</div>
    <div class="review-actions wd-actions"><input type="text" id="wd-comment" placeholder="Comment (optional; needed to send it back)" aria-label="Comment">
      ${manual ? '<button type="button" class="btn primary" data-wd-act="adjust">Run with my values</button>'
        : '<button type="button" class="btn primary" data-wd-act="approve">Confirm</button><button type="button" class="btn" data-wd-act="adjust">Run with my changes</button>'}
      <button type="button" class="btn danger" data-wd-act="reject">Send back</button></div></div>`;
}
document.addEventListener('click', async (e) => {
  const v = e.target.closest && e.target.closest('#wd-form ~ .wd-look [data-wd-valley], .wd-card [data-wd-valley]');
  if (v) {
    const row = [...document.querySelectorAll('#wd-form .man-rule')].find((r) => r.querySelector('[data-rule="channel"]').value === v.dataset.wdValley) || document.querySelector('#wd-form .man-rule');
    if (row) { row.querySelector('[data-rule="auto"]').checked = false; const i = row.querySelector('[data-rule="threshold"]'); i.disabled = false; i.value = v.dataset.v; i.focus(); }
    return;
  }
  const b = e.target.closest && e.target.closest('.wd-card [data-wd-act]');
  if (!b) return;
  const decision = b.dataset.wdAct;
  const comment = (document.querySelector('#wd-comment') || {}).value || '';
  const body = { decision, comment };
  if (decision === 'adjust') body.args = readForm(document.querySelector('#wd-form'), DC.form);
  if (decision === 'reject' && !comment.trim()) { window.BA.toast('Say in the comment why the step goes back.', true); return; }
  b.disabled = true;
  try {
    await window.BA.api(`/api/runs/${enc(DC.run)}/review`, { method: 'POST', json: body });
    window.BA.toast(decision === 'approve' ? 'Confirmed. The AI continues.' : decision === 'adjust' ? 'Your values are used; the step runs as yours.' : 'Sent back to the AI.');
    const el = document.querySelector('#run-review'); if (el) { el.innerHTML = ''; el.dataset.rid = ''; }
    setTimeout(() => window.BA.reload && window.BA.reload(), 300);
  } catch (err) { b.disabled = false; window.BA.toast(String(err.message || err), true); }
});
document.addEventListener('change', (e) => {
  const t = e.target;
  if (!t.closest || !t.closest('#wd-form')) return;
  if (t.dataset.rule === 'auto') t.closest('.man-rule').querySelector('[data-rule="threshold"]').disabled = t.checked;
});
document.addEventListener('click', (e) => {
  const b = e.target.closest && e.target.closest('#wd-form [data-f-choice], #wd-form [data-rule-op]');
  if (!b) return;
  b.parentElement.querySelectorAll('button').forEach((x) => { x.classList.toggle('on', x === b); x.setAttribute('aria-checked', String(x === b)); });
});

export { loadTable };
