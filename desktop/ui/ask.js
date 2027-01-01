// The thread that floats with the composer, directly above it: one conversation, one place to answer
// (DESIGN-SYSTEM-2 "Composer and attachments", "The thread").
//
// What it holds, in time order:
//   - the scientist's messages and the model's answers (routeMessage): a question streams the model's reasoning, then
//     the answer, every number in it a cited stored value or one the model was given; the reasoning collapses to
//     "Thought for 6 s" when done;
//   - what the agent is doing (followRun, GET /api/runs/{id}/live): its work as one line per phase ("Worked through 12
//     steps · 2 min"), with a one-line ticker of the live reasoning; the steps and reasoning open on click, or when the
//     thread is stretched past STRETCH by its drag handle (the height is remembered);
//   - every moment the agent needs the scientist (syncRun): its question with the options as quick replies (the
//     composer is then the answer box, and the question stays pinned at the top until answered), a review checkpoint
//     with a link to its card in the stage, a decision to make, findings not yet handled, the run finishing, stopping
//     or failing, a hand-over; what was decided there is echoed back;
//   - the scientist's messages to the agent while it works.
//
// routeMessage(text, attachments, ctx, opts, change) is the composer's router (composer.js): POST /api/ask/stream
// (web_ask.py) says what the message is (question, change, command, mix, or the answer to the agent's question); a
// change goes to change(words), the stage's own proposal flow, as before; a command is done by the app. It resolves once
// the message is routed, so the composer is free again while the answer streams.
import { icon } from './icons.js';

const STRETCH = 300;            // px: a thread stretched taller than this shows each step
const A = {
  deps: null,         // { base(), token(), toast(msg, bad), command(cmd, ctx, opts), steer(text), answer(text), sendTurn(), startQuestion(), go(stage), openReview(ev), review(decision), prefs }
  key: '',            // the conversation shown: run:<id> | exp:<id> | setup:<token>
  thread: [],         // the scientist's messages: {id, q, state, status, route, reasoning, answer_html, suggestion, error, t0, ...}
  events: [],         // the agent's messages: {id, key, kind, t, title, text, options, actions, pending, resolved}
  seen: null,         // what syncRun saw of the run last time: {status, review, question}
  live: null,         // the followed run: {run, es, turns, current, messages, pending, ended, skew, notes}
  open: true,         // the thread's body is shown
  height: null,       // px, when the scientist stretched it
  phaseOpen: {},      // phase key -> true / false, when the scientist opened or closed it
  follow: true,       // the body follows new text (until the scientist scrolls up)
  timer: null, pending: false,
};
let seq = 0;
import { esc } from './lib/dom.js';
const now = () => Date.now() / 1000;
const secs = (s) => (s < 60 ? `${Math.max(1, Math.round(s))} s` : s < 3600 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`);
const short = (s, n = 60) => { s = String(s || '').trim(); return s.length > n ? `${s.slice(0, n - 1).trimEnd()}…` : s; };
const store = {
  get(k, d) { try { const v = localStorage.getItem(`ba.${k}`); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem(`ba.${k}`, JSON.stringify(v)); } catch { /* private window */ } },
};

export function bindAsk(deps) {
  A.deps = deps;
  A.open = store.get('thread.open', true) !== false;
  const h = store.get('thread.height', null);
  A.height = typeof h === 'number' && h > 60 ? h : null;
  document.addEventListener('click', onClick);
  document.addEventListener('keydown', onKey);
  document.addEventListener('pointerdown', onGrip);
  document.addEventListener('dblclick', (e) => { if (e.target.closest && e.target.closest('#ask-strip .as-grip')) setHeight(null); });
  document.addEventListener('toggle', (e) => {
    const d = e.target;
    if (!d.closest || !d.closest('#ask-strip') || d.tagName !== 'DETAILS') return;
    if (d.dataset.item) { const it = A.thread.find((x) => x.id === d.dataset.item); if (it) it.thinkOpen = d.open; }
    if (d.dataset.turn && A.live) { const t = A.live.turns.find((x) => String(x.turn) === d.dataset.turn); if (t) t.open = d.open; }
    if (d.dataset.phase && (d.open !== isOpenPhase(d.dataset.phase))) { A.phaseOpen[d.dataset.phase] = d.open; }
  }, true);
}

// ------------------------------------------------------------------ the composer's router
export function scopeOf(opts) {
  if (opts && opts.scope) return opts.scope;
  if (opts && opts.run) return { run: opts.run };
  return null;
}
function keyOf(scope) { return scope ? (scope.run ? `run:${scope.run}` : scope.experiment ? `exp:${scope.experiment}` : scope.lab ? 'lab' : `setup:${scope.setup}`) : ''; }
const sameText = (a, b) => String(a || '').trim().toLowerCase().replace(/[.!]+$/, '') === String(b || '').trim().toLowerCase().replace(/[.!]+$/, '');

export function routeMessage(text, atts, ctx, opts, change) {
  const scope = scopeOf(opts);
  if (!scope || !text) return change(text);
  useKey(keyOf(scope));
  const q = pendingQuestion();
  if (q && opts.answering && (q.options || []).some((o) => sameText(o, text))) return answerQuestion(q, text);   // a quick reply typed out
  const item = { id: `a${++seq}`, q: text, state: 'routing', status: 'Reading your message', reasoning: '', t0: now(),
    tThink: 0, thought: 0, change, ctx, opts, atts, thinkOpen: true };
  A.thread.push(item);
  if (A.thread.length > 10) A.thread.splice(0, A.thread.length - 10);
  A.follow = true;
  setOpen(true, false);
  paint();
  if (scope.lab) { askLab(item); return Promise.resolve(); }   // the lab: answered from the knowledge base, nothing to route
  return run(item);
}

// a question across the lab (Home): answered from the lab knowledge base by the lab chat (POST /api/chat), every
// number cited; it was a page of its own before the window took it in
async function askLab(item) {
  Object.assign(item, { state: 'routing', status: 'Looking up stored results', reasoning: '', error: null, tThink: now() });
  paint(); tick();
  try {
    const x = await post('/api/chat', { question: item.q, run: null });
    if (x.error) throw new Error(x.error);
    const n = (x.citations || []).length;
    item.answer_html = x.answer_cited_html || x.answer_html || richText(x.answer || '');
    item.labNote = `${n} cited result${n === 1 ? '' : 's'}${x.unverified && x.unverified.length ? `, ${x.unverified.length} number${x.unverified.length === 1 ? '' : 's'} not verified` : ''}.`;
    item.thought = (now() - item.tThink); item.state = 'done'; item.thinkOpen = false;
    announce('The answer is ready.');
  } catch (err) {
    item.state = 'error';
    item.error = /Failed to fetch|NetworkError|Load failed/i.test(String(err.message || err))
      ? 'BioAnalyst’s own server could not be reached. Is the app still running?' : `No answer: ${err.message || err}`;
  }
  tick(); paint();
}
// a JSON POST to BioAnalyst's own server; an error names what it said
async function post(path, body) {
  const headers = { 'content-type': 'application/json' };
  const tok = A.deps.token && A.deps.token();
  if (tok) headers['X-BenchAnalyst-Token'] = tok;
  const r = await fetch(A.deps.base() + path, { method: 'POST', headers, body: JSON.stringify(body) });
  const x = await r.json().catch(() => ({}));
  if (!r.ok && !x.error) throw new Error((typeof x.detail === 'string' && x.detail) || `HTTP ${r.status}`);
  return x;
}
// a model's plain words (an agent's reply, an answer without citations) as paragraphs, lists and tables: the
// drawing shared with BioManager's AI panel (biofamily-ai ai-text.js), or plain escaped text without it
function richText(text) {
  const R = window.BioAiText;
  return R ? R.rich(String(text || ''), esc) : `<p>${esc(text)}</p>`;
}

function run(item, extra = {}) {
  const { ctx, atts, opts } = item;
  const scope = scopeOf(opts);
  const body = { text: item.q, stage: ctx.stage === 'labeling' ? 'label' : ctx.stage, ...scope, ...extra,
    context: { step: ctx.step, op: ctx.op, label: ctx.label, selection: ctx.selection, file: ctx.file },
    attachments: (atts || []).map((a) => ({ name: a.name, kind: a.kind, size: a.size, excerpt: a.excerpt })) };
  let routed;
  const whenRouted = new Promise((ok) => { routed = ok; });
  stream('/api/ask/stream', body, (ev) => onEvent(item, ev, routed)).then(() => {
    if (['routing', 'thinking', 'writing'].includes(item.state)) { item.state = 'error'; item.error = 'The answer stopped before it was complete. Try again.'; }
    routed(); tick(); paint();
  }).catch((err) => {
    item.state = 'error';
    item.error = /Failed to fetch|NetworkError|Load failed/i.test(String(err.message || err))
      ? 'BioAnalyst’s own server could not be reached. Is the app still running?' : String(err.message || err);
    routed(err); tick(); paint();
  });
  tick();
  return whenRouted.then((err) => { if (err instanceof Error && !item.route) { A.thread = A.thread.filter((x) => x !== item); paint(); throw err; } });
}

async function onEvent(item, ev, routed) {
  if (ev.type === 'status') { item.status = ev.text; schedulePaint(); return; }
  if (ev.type === 'route') {
    item.route = ev;
    routed();
    if (ev.kind === 'answer') {
      const q = pendingQuestion();
      A.thread = A.thread.filter((x) => x !== item);          // an answer shows under the agent's question
      if (q) await answerQuestion(q, item.q); else item.state = 'change';
      paint();
      return;
    }
    if (ev.kind === 'change' || ev.kind === 'mix') doChange(item, ev.change || item.q, ev.kind === 'change');
    if (ev.kind === 'command' || (ev.kind === 'mix' && ev.command)) doCommand(item, ev.command);
    if (ev.kind === 'question' || ev.kind === 'mix') { item.state = 'thinking'; item.status = 'Thinking'; }
    else if (ev.kind === 'command') item.state = 'command';
    paint();
    return;
  }
  if (ev.type === 'reasoning') {
    if (!item.tThink) item.tThink = now();
    let d = ev.delta;
    if (ev.attempt && !item.retrySep) { item.retrySep = true; d = `\n\n(Checking the numbers again.)\n\n${d}`; }
    item.reasoning += d;
    if (item.state !== 'writing') item.state = 'thinking';
    appendText(`[data-reason="${item.id}"]`, d) || schedulePaint();
    return;
  }
  if (ev.type === 'writing') {
    item.thought = item.tThink ? now() - item.tThink : 0;
    item.state = 'writing'; item.status = 'Writing the answer and checking its numbers';
    paint();
    return;
  }
  if (ev.type === 'done') {
    if (ev.answer_html) {
      item.answer_html = ev.answer_html; item.suggestion = ev.suggestion; item.removed = ev.removed;
      item.thought = ev.thought_s || item.thought; item.state = 'done'; item.thinkOpen = false;
      announce('The answer is ready.');
    } else if (!['command', 'change', 'error'].includes(item.state)) item.state = 'change';
    paint();
    return;
  }
  if (ev.type === 'error') {
    item.state = 'error'; item.error = ev.message || 'The model could not answer.';
    if (ev.route && !item.route) item.route = ev.route;
    announce(item.error);
    paint();
  }
}

// a change goes to the stage's own flow; one it cannot read is answered as a question instead (never "Not changed")
async function doChange(item, words, only) {
  if (only) { item.state = 'change'; item.status = 'Read as a change'; }
  item.changeNote = changeWords(item);
  paint();
  let res;
  try { res = await item.change(words); } catch (err) { item.changeNote = String(err.message || err); item.changeFailed = true; paint(); return; }
  if (res && res.refused) {
    if (only) {
      item.changeNote = null; item.state = 'routing'; item.status = 'Not a change this stage can make: answering it';
      paint();
      run(item, { force: 'question', note: `The app could not read this as a change on this stage: ${res.message || 'unclear'}. Answer it as a question; if it was meant as a change, say how and where to make it.` });
    } else { item.changeNote = `Not changed: ${res.message || 'the stage could not read it'}`; item.changeFailed = true; paint(); }
  }
}
function changeWords(item) {
  const st = item.ctx.stage, steer = item.opts && item.opts.mode === 'steer';
  if (steer) return 'Sent to the agent: it reads it before its next step.';
  if (st === 'label' || st === 'labeling') return 'Read as a change to the labels: the proposal is on the board above.';
  if (st === 'analysis') return 'Read as a change: the suggestion opens in Adjust.';
  return 'Read as a change: it runs as a new version, step by step.';
}
async function doCommand(item, cmd) {
  if (!cmd) return;
  try { item.commandNote = await A.deps.command(cmd, item.ctx, item.opts); } catch (err) { item.commandNote = String(err.message || err); }
  paint();
}

// a POST whose reply is server-sent events: each event's JSON goes to onEvent
async function stream(path, json, onEvent) {
  const headers = { 'content-type': 'application/json' };
  const tok = A.deps.token && A.deps.token();
  if (tok) headers['X-BenchAnalyst-Token'] = tok;
  const r = await fetch(A.deps.base() + path, { method: 'POST', headers, body: JSON.stringify(json) });
  if (!r.ok) {
    let msg = `HTTP ${r.status}`;
    try { const d = await r.json(); msg = (typeof d.detail === 'string' ? d.detail : d.error) || msg; } catch { /* not JSON */ }
    throw new Error(msg[0].toUpperCase() + msg.slice(1));
  }
  const reader = r.body.getReader(), dec = new TextDecoder();
  let buf = '';
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf('\n\n')) >= 0) {
      const block = buf.slice(0, i); buf = buf.slice(i + 2);
      const data = block.split('\n').filter((l) => l.startsWith('data: ')).map((l) => l.slice(6)).join('');
      if (data) { try { await onEvent(JSON.parse(data)); } catch (err) { console.warn(err); } }
    }
  }
}

// ------------------------------------------------------------------ the agent needs you (from the run's state)
const REVIEW_WORDS = {
  gates: 'gate review', labels: 'cell-type labels', labels_sheet: 'sample labels', plan: 'analysis plan', custom_step: 'custom step',
  decide: 'decision', qpcr: 'qPCR review', qpcr_method: 'qPCR method', qpcr_reference_genes: 'reference genes', qpcr_efficiencies: 'primer efficiencies',
  qpcr_calibrator: 'calibrator', qpcr_exclude_wells: 'wells to leave out', blot: 'blot review', blot_lanes: 'blot lanes', gel: 'gel review',
  gel_calls: 'band calls', cells: 'cell review', cells_threshold: 'cell threshold', cells_exclude: 'images to leave out',
  cells_flatfield: 'flat-field correction', calcium: 'ROI review', calcium_rois: 'cells found', calcium_params: 'event detection',
  omics: 'design review', plate_model: 'standard curve', plate_wells: 'wells to leave out', plate_constraints: 'curve limits',
  multiplex_analytes: 'analytes', survival_review: 'survival review', linear: 'curve review', add_calls: 'calls',
};
function reviewWords(r) { return REVIEW_WORDS[r.kind] || (r.title ? String(r.title).replace(/^./, (c) => c.toLowerCase()) : 'review'); }
const DECIDED = { approve: 'approved', adjust: 'adjusted', reject: 'sent back', accept: 'accepted', revise: 'asked to revise' };

function pushEvent(ev) {
  const e = { id: `e${++seq}`, t: now(), actions: [], ...ev };
  A.events.push(e);
  if (A.events.length > 30) A.events.shift();
  return e;
}
function pendingQuestion() { return A.events.find((e) => e.kind === 'question' && e.pending); }

function syncRun(d) {
  const S = A.seen || (A.seen = { status: d.status, review: null, question: null, findings: false });
  const live = d.status === 'running' || d.status === 'queued';
  // the agent's question: a message with its options as quick replies, pinned until answered
  const qk = d.question && !d.review ? `q:${d.question.question}` : null;
  if (qk && !A.events.some((e) => e.key === qk && e.pending)) {
    pushEvent({ key: qk, kind: 'question', title: 'The agent asks', text: d.question.question, options: d.question.options || [], pending: true });
    setOpen(true, false); announce(`The agent asks: ${d.question.question}`);
  }
  for (const e of A.events) {
    if (e.kind === 'question' && e.pending && e.key !== qk) { e.pending = false; e.resolved = e.answer ? `You answered: ${e.answer}` : 'Answered.'; }
  }
  // a review checkpoint (gates, labels, curves, lanes, a decision ...): a pointer to its card, echoed when decided
  const r = d.review;
  const rk = r ? `r:${r.id}` : null;
  if (rk && !A.events.some((e) => e.key === rk)) {
    const what = reviewWords(r);
    const where = r.kind === 'labels_sheet' ? 'label' : r.kind === 'plan' ? 'analysis' : null;
    // the card itself is on the page (#run-review): the thread says so in one line and does not open over it
    pushEvent({ key: rk, kind: 'review', reviewId: r.id, title: r.kind === 'decide' ? 'A decision for you' : `Waiting for you: the ${what}`,
      text: '', pending: true, review: { kind: r.kind, note: r.note || '', help: r.help || '', what },
      actions: [{ label: r.kind === 'decide' ? 'Open the decision' : `Open the ${what}`, review: true, stage: where }] });
  }
  for (const e of A.events) {
    if (e.kind !== 'review' || !e.pending || e.key === rk) continue;
    e.pending = false;
    const rec = (d.reviews || []).find((x) => x.request && x.request.id === e.reviewId);
    const dec = rec && rec.response && rec.response.decision;
    e.resolved = dec ? `You ${DECIDED[dec] || dec} it${rec.response.comment ? `: “${short(rec.response.comment, 90)}”` : '.'}` : 'Answered.';
    e.decision = dec || 'approve';
  }
  // the run finished, stopped or failed; handed over to the AI and back
  if (S.status !== d.status) {
    const was = S.status === 'running' || S.status === 'queued';
    const manual = (d.files || []).includes('manual.json');
    if (was && !live) {
      const reason = (d.meta || {}).reason;
      if (d.status === 'finished') pushEvent({ kind: 'status', tone: 'ok', title: manual ? 'The AI handed back: its steps are in the bench' : 'The analysis finished', text: d.report_html ? 'The report is ready; every number in it links to where it came from.' : '', actions: [{ label: 'Open the results', stage: 'results' }] });
      else if (d.status === 'error') pushEvent({ kind: 'status', tone: 'err', title: 'The analysis failed', text: d.error || '', actions: [{ label: 'Open the steps', stage: 'analysis' }, ...(manual ? [] : [{ label: 'Continue by hand', byHand: d.id }])] });
      else pushEvent({ kind: 'status', title: reason === 'taken_over' ? 'You took over: the analysis continues by hand' : reason === 'stopped' ? 'You stopped the analysis' : 'The analysis stopped', text: reason && !['stopped', 'taken_over'].includes(reason) ? `Reason: ${String(reason).replace(/_/g, ' ').replace(/\.?$/, '.')}` : 'What it did so far is kept.', actions: [{ label: 'Open the steps', stage: 'analysis' }, ...(manual || reason === 'taken_over' ? [] : [{ label: 'Continue by hand', byHand: d.id }])] });
    } else if (!was && live && manual) pushEvent({ kind: 'status', title: 'Handed over: the AI continues from here', text: 'Its steps appear in the bench, marked as the AI’s.' });
    S.status = d.status;
  }
  // findings the report does not handle yet
  if (!live && !S.findings && (d.findings || []).length) {
    S.findings = true;
    const open = d.findings.filter((f) => ['block', 'warn'].includes(f.severity) && !f.acknowledged);
    if (open.length) pushEvent({ kind: 'findings', tone: open.some((f) => f.severity === 'block') ? 'err' : 'warn', title: `${open.length} finding${open.length === 1 ? '' : 's'} not handled in the report`, text: short(open[0].message, 140), actions: [{ label: 'Open the findings', stage: 'results' }] });
  }
}

async function answerQuestion(q, text) {
  q.answer = text; q.sending = true;
  paint();
  try { await A.deps.answer(text); q.pending = false; q.resolved = `You answered: ${text}`; }
  catch (err) { q.answer = null; q.sending = false; A.deps.toast(String(err.message || err), true); }
  paint();
}

// ------------------------------------------------------------------ following a running analysis
export function followRun(d) {
  if (d) useKey(`run:${d.id}`);
  if (A.live && (!d || A.live.run !== d.id)) { closeLive(); A.live = null; }
  if (!d) return;
  const live = d.status === 'running' || d.status === 'queued';
  syncRun(d);
  if (live && !A.live) {
    A.live = { run: d.id, es: null, turns: [], current: null, messages: [], pending: [], ended: null, skew: 0, notes: [] };
    openLive();
  }
  if (A.live) {
    A.live.pending = d.pending_messages || [];
    A.live.waiting = d.review || d.question ? 'Waiting for you' : null;
    if (!live && !A.live.ended) A.live.ended = d.status;
  }
  paint();
}
function openLive() {
  const L = A.live;
  const es = new EventSource(`${A.deps.base()}/api/runs/${encodeURIComponent(L.run)}/live`);
  L.es = es;
  es.addEventListener('snapshot', (e) => { if (A.live !== L) return; applySnapshot(L, JSON.parse(e.data)); schedulePaint(); });
  es.addEventListener('event', (e) => { if (A.live !== L) return; applyEvent(L, JSON.parse(e.data)); });
  es.addEventListener('end', (e) => { if (A.live !== L) return; const r = JSON.parse(e.data || '{}'); L.ended = r.reason || 'ended'; L.current = null; es.close(); tick(); schedulePaint(); });
  tick();
}
function closeLive() { if (A.live && A.live.es) A.live.es.close(); }
function applySnapshot(L, s) {
  L.skew = now() - (s.now || now());
  const open = new Map(L.turns.map((t) => [t.turn, t.open]));
  L.turns = (s.turns || []).map((t) => ({ ...t, t0: t.t0 || s.now, open: open.get(t.turn) || false }));
  L.current = s.current; L.messages = s.messages || [];
  L.ended = s.ended || (s.status && !['running', 'queued'].includes(s.status) ? s.status : null);
}
function turnOf(L, n, t) {
  let x = L.turns.find((y) => y.turn === n);
  if (!x) { x = { turn: n, secs: null, reasoning: '', reply: '', steps: [], t0: t, open: false }; L.turns.push(x); if (L.turns.length > 40) L.turns.shift(); }
  return x;
}
function applyEvent(L, e) {
  if (e.kind === 'reasoning') {
    const t = turnOf(L, e.turn, e.t); t.reasoning += e.delta;
    if (L.current && L.current.turn === e.turn) {
      const tick = document.querySelector('#ask-strip [data-live-tick]');
      if (tick) tick.textContent = lastLine(t.reasoning);
      if (!appendText(`[data-live-reason="${e.turn}"]`, e.delta) && !tick) schedulePaint();
    }
    return;
  }
  if (e.kind === 'turn') { turnOf(L, e.turn, e.t); L.current = { turn: e.turn, phase: 'thinking', step: null, since: e.t }; }
  else if (e.kind === 'content') { const t = turnOf(L, e.turn, e.t); t.reply += e.delta; if (L.current && L.current.turn === e.turn) L.current.phase = 'writing'; }
  else if (e.kind === 'turn_end') { const t = turnOf(L, e.turn, e.t); t.secs = e.secs; if (e.reasoning) t.reasoning = e.reasoning; if (e.reply) t.reply = e.reply; }
  else if (e.kind === 'tool') { const t = turnOf(L, e.turn, e.t); t.steps.push({ name: e.name, label: e.label, error: null }); L.current = { turn: e.turn, phase: 'step', step: e.label, since: e.t }; }
  else if (e.kind === 'tool_done') { const t = turnOf(L, e.turn, e.t); const s = [...t.steps].reverse().find((x) => x.name === e.name && x.error === null); if (s) s.error = !!e.is_error; }
  else if (e.kind === 'steer') { L.messages.push({ turn: e.turn, text: e.text, t: e.t }); L.pending = L.pending.filter((p) => p !== e.text); }
  else if (e.kind === 'note') L.notes.push(e.text);
  else if (e.kind === 'end') { L.ended = e.reason; L.current = null; }
  schedulePaint();
}
function lastLine(text) {
  const t = String(text || '').replace(/\s+/g, ' ').trim();
  return t.length > 160 ? `…${t.slice(-159)}` : t;
}

// ------------------------------------------------------------------ the thread in time order
function useKey(key) {
  if (key === A.key) return;
  A.key = key; A.thread = []; A.events = []; A.seen = null; A.follow = true; A.phaseOpen = {};
}
function activeAsk() { return [...A.thread].reverse().find((x) => ['routing', 'thinking', 'writing'].includes(x.state)); }
function liveNow() { return A.live && !A.live.ended ? A.live : null; }
function visible() { return A.thread.length > 0 || A.events.length > 0 || !!A.live; }
function stretched() { return !!A.height && A.height >= STRETCH; }
function isOpenPhase(k) { return A.phaseOpen[k] !== undefined ? A.phaseOpen[k] : stretched(); }

// the agent's turns in phases: a phase ends where the scientist or the agent said something in the thread
function phases(L) {
  if (!L) return [];
  const marks = [...A.thread.map((x) => x.t0), ...A.events.map((e) => e.t), ...L.messages.map((m) => (m.t || 0) + L.skew)].sort((a, b) => a - b);
  const out = [];
  let cur = null;
  for (const t of [...L.turns].sort((a, b) => a.turn - b.turn)) {
    const at = (t.t0 || 0) + L.skew;
    if (!cur || marks.some((m) => m > cur.last && m <= at)) { cur = { key: `p${t.turn}`, turns: [], t: at, last: at, end: at }; out.push(cur); }
    cur.turns.push(t); cur.last = at; cur.end = at + (t.secs || 0);
  }
  return out;
}

function setOpen(on, repaint = true) {
  A.open = on;
  store.set('thread.open', on);
  if (repaint) paint();
}
function setHeight(h) {
  A.height = h ? Math.round(h) : null;
  store.set('thread.height', A.height);
  paint();
}

function headWords() {
  const a = activeAsk(), L = A.live, q = pendingQuestion();
  if (a) {
    if (a.state === 'routing') return { busy: true, title: a.status || 'Reading your message' };
    if (a.state === 'thinking') return { busy: true, title: `Thinking, ${secs(now() - (a.tThink || a.t0))}` };
    return { busy: true, title: 'Writing the answer' };
  }
  if (q) return { busy: false, ask: true, title: 'The agent needs your answer' };
  const rv = [...A.events].reverse().find((e) => e.kind === 'review' && e.pending);
  const lastAsk = A.thread[A.thread.length - 1];
  if (rv && !(lastAsk && lastAsk.t0 > rv.t)) return { busy: false, ask: true, title: rv.title };
  if (L && !L.ended) {
    const c = L.current;
    if (!c) return { busy: true, title: 'The agent is starting' };
    const el = secs(now() - L.skew - c.since);
    if (c.phase === 'step') return { busy: true, title: `Working: ${c.step}`, sub: el };
    if (c.phase === 'writing') return { busy: true, title: 'The agent is writing', sub: el };
    return { busy: true, title: 'The agent is thinking', sub: el };
  }
  const last = A.thread[A.thread.length - 1];
  const lastEv = A.events[A.events.length - 1];
  if (lastEv && (!last || lastEv.t > last.t0)) return { busy: false, err: lastEv.tone === 'err', title: lastEv.title };
  if (last && last.state === 'error') return { busy: false, err: true, title: 'Could not answer' };
  if (last && last.state === 'done') return { busy: false, title: last.reasoning ? `Thought for ${secs(last.thought || 1)}` : 'Answered' };
  if (last) return { busy: false, title: last.state === 'command' ? 'Done' : 'Read as a change' };
  if (L && L.ended) return { busy: false, title: L.ended === 'finished' ? 'The agent finished' : L.ended === 'stopped' ? 'The agent stopped' : 'The agent ended' };
  return { busy: false, title: '' };
}

function stripHtml() {
  const h = headWords();
  const can = !activeAsk() && !liveNow() && !pendingQuestion();
  const H = A.height ? Math.min(A.height, Math.round(window.innerHeight * 0.7)) : null;
  return `<div class="as-grip" role="separator" aria-orientation="horizontal" tabindex="0" aria-label="Resize the thread (taller shows each step)"
      aria-valuemin="80" aria-valuemax="${Math.round(window.innerHeight * 0.7)}" aria-valuenow="${H || 0}" title="Drag to resize; taller shows each step. Double-click to reset."><span aria-hidden="true"></span></div>
    <header class="as-head">
      <button type="button" class="as-toggle" aria-expanded="${A.open}" aria-controls="as-body">
        <span class="as-mark ${h.err ? 'err' : h.ask ? 'ask' : ''}" aria-hidden="true">${h.busy ? '<span class="spinner"></span>' : h.err ? icon('circle-alert', 15) : h.ask ? icon('message-square', 15) : icon(A.thread.length ? 'message-square' : 'route', 15)}</span>
        <span class="as-title">${esc(h.title)}</span>${h.sub ? `<span class="as-sub">${esc(h.sub)}</span>` : ''}
        <span class="as-chev" aria-hidden="true">${icon('chevron-down', 15)}</span>
        <span class="sr-only">${A.open ? 'Hide' : 'Show'} the thread</span></button>
      ${can ? `<button type="button" class="icon-btn small as-x" data-ask="close" aria-label="Clear the thread" title="Clear">${icon('x', 14)}</button>` : ''}
    </header>
    <div class="as-body ${H ? 'sized' : ''}" id="as-body" ${A.open ? '' : 'hidden'}>${threadHtml()}</div>
    <p class="sr-only" id="as-say" aria-live="polite"></p>`;
}

function threadHtml() {
  const L = A.live;
  const q = pendingQuestion();
  const items = [];
  for (const p of phases(L)) items.push({ t: p.t, html: phaseHtml(L, p) });
  if (L) for (const m of L.messages) items.push({ t: (m.t || 0) + L.skew, html: `<p class="as-say you"><b>You</b> ${esc(m.text)}</p>` });
  for (const e of A.events) if (e !== q) items.push({ t: e.t, html: eventHtml(e) });
  for (const it of A.thread) items.push({ t: it.t0, html: itemHtml(it) });
  items.sort((a, b) => a.t - b.t);
  const pending = L ? (L.pending || []).map((p) => `<p class="as-say you pending"><b>You</b> ${esc(p)}<span class="as-sub">read before its next step</span></p>`).join('') : '';
  const end = L && L.ended && !A.events.some((e) => e.kind === 'status') ? `<p class="as-end">${L.ended === 'finished' ? `${icon('check', 14)} The agent finished.` : L.ended === 'stopped' ? 'The agent stopped. What it did so far is kept.' : `The agent ended: ${esc(L.ended)}.`}</p>` : '';
  return `${q ? `<div class="as-pin">${eventHtml(q)}</div>` : ''}${items.map((x) => x.html).join('')}${pending}${end}`;
}

function reasonHtml(text, attrs, live) {
  return `<div class="as-reason ${live ? 'live' : ''}" ${attrs}>${esc(text || '')}</div>`;
}
function turnHtml(L, t, cur) {
  const steps = t.steps.map((s) => esc(s.label) + (s.error ? ' (error)' : '')).join(', ');
  const reply = t.reply ? `<div class="as-say agent">${richText(t.reply)}</div>` : '';
  if (t.turn === cur) {
    const c = L.current;
    const phase = c.phase === 'step' ? `Running: ${esc(c.step)}` : c.phase === 'writing' ? 'Writing' : 'Thinking';
    return `<div class="as-now"><p class="as-now-h"><span class="spinner" aria-hidden="true"></span>${phase}</p>
      ${reasonHtml(t.reasoning, `data-live-reason="${t.turn}"`, true)}${reply}</div>`;
  }
  const thought = t.secs != null ? `Thought for ${secs(t.secs)}` : 'Thought';
  return `<details class="as-turn" data-turn="${t.turn}" ${t.open ? 'open' : ''}><summary>${thought}${steps ? `, then ${steps}` : t.reply ? ', then wrote' : ''}</summary>
    ${t.reasoning ? reasonHtml(t.reasoning, '') : '<p class="as-none">No reasoning was shown for this turn.</p>'}</details>${reply}`;
}
function phaseHtml(L, p) {
  const cur = L.current && !L.ended ? L.current.turn : null;
  const isCur = p.turns.some((t) => t.turn === cur);
  const n = p.turns.reduce((k, t) => k + t.steps.length, 0);
  const dur = Math.max(0, (isCur ? now() : p.end) - p.t);
  const errs = p.turns.some((t) => t.steps.some((s) => s.error));
  const waiting = isCur && L.waiting;                 // held at a question or a review: nothing runs until you answer
  const title = waiting ? `Worked through ${n} step${n === 1 ? '' : 's'}, now waiting for you`
    : isCur ? `Working${L.current.phase === 'step' ? `: ${L.current.step}` : ''}${n ? ` · ${n} step${n === 1 ? '' : 's'} so far` : ''} · ${secs(dur)}`
      : n ? `Worked through ${n} step${n === 1 ? '' : 's'} · ${secs(dur)}` : `Thought for ${secs(dur)}`;
  const open = isOpenPhase(p.key);
  const curTurn = isCur && !waiting ? p.turns.find((t) => t.turn === cur) : null;
  return `<div class="as-phasewrap"><details class="as-phase ${isCur && !waiting ? 'now' : ''}" data-phase="${p.key}" ${open ? 'open' : ''}>
      <summary><span class="as-pmark ${errs ? 'err' : ''}" aria-hidden="true">${isCur && !waiting ? '<span class="spinner"></span>' : icon(errs ? 'circle-alert' : waiting ? 'circle-pause' : 'check', 13)}</span><span class="as-ptitle">${esc(title)}</span></summary>
      <div class="as-turns">${p.turns.map((t) => turnHtml(L, t, waiting ? null : cur)).join('')}</div></details>
    ${curTurn && !open ? `<p class="as-ticker" data-live-tick>${esc(lastLine(curTurn.reasoning))}</p>` : ''}</div>`;
}

// a review checkpoint is a proposal card (biofamily-ai ai-proposal.js, as in BioManager's AI panel): what the agent
// did and asks you to check, Approve as it is, or open the review on the page to change it. Drawn after the
// thread's HTML (paint), since the card binds its own buttons
const PAGE_DECIDES = ['plan', 'labels_sheet', 'decide', 'custom_step', 'package'];   // decided in their own card or stage
function proposalOf(e) {
  const r = e.review || {};
  const status = e.pending ? 'pending' : ['reject', 'revise'].includes(e.decision) ? 'sent_back' : 'approved';
  return { id: e.reviewId, status, summary: r.note ? `The agent: “${r.note}”` : r.help || '' };
}
function drawProposals(el) {
  const P = window.BioAiProposal;
  if (!P) return;
  el.querySelectorAll('[data-prop]').forEach((slot) => {
    const e = A.events.find((x) => x.id === slot.dataset.prop);
    if (!e) return;
    const kind = (e.review || {}).kind;
    const open = e.actions[0] || {};
    P.render(slot, proposalOf(e), {
      t: (words, v) => (v ? words.replace(/%\((\w+)\)s/g, (m, k) => (k in v ? v[k] : m)) : words), esc,
      title: () => e.title, approveLabel: 'Approve as it is', reviseLabel: open.label || 'Open it', reloadLabel: '',
      can: (what) => what === 'revise' ? !(open.stage && open.stage === A.stage) : what === 'approve' && !PAGE_DECIDES.includes(kind),
      act: (card, ev, what) => reviewAct(e, card, what),
    });
  });
}
async function reviewAct(e, card, what) {
  if (what === 'revise') {
    const a = e.actions[0] || {};
    if (a.stage) A.deps.go(a.stage); else A.deps.openReview(e);
    return;
  }
  if (what !== 'approve' || !A.deps.review) return;
  const msg = card.querySelector('.ai-card-msg');
  card.querySelectorAll('[data-do]').forEach((b) => { b.disabled = true; });
  if (msg) msg.textContent = 'Approving…';
  try {
    await A.deps.review('approve');
    e.decision = 'approve'; e.pending = false; e.resolved = 'You approved it.';
    paint();
  } catch (err) {
    if (msg) msg.textContent = String(err.message || err);
    card.querySelectorAll('[data-do]').forEach((b) => { b.disabled = false; });
  }
}

function eventHtml(e) {
  if (e.kind === 'review' && e.reviewId && window.BioAiProposal) {
    const done = e.resolved ? `<p class="as-route">${icon('check', 14)}<span>${esc(e.resolved)}</span></p>` : '';
    return `<div class="as-msg kind-review ${e.pending ? 'pending' : ''}" data-ev="${e.id}"><div data-prop="${e.id}"></div>${done}</div>`;
  }
  const tone = e.tone ? `tone-${e.tone}` : '';
  const opts = e.kind === 'question' && e.pending && !e.sending && (e.options || []).length
    ? `<div class="as-chips" role="group" aria-label="Quick replies">${e.options.map((o, i) => `<button type="button" class="as-chip" data-ev-opt="${e.id}" data-i="${i}">${esc(o)}</button>`).join('')}</div>` : '';
  const hint = e.kind === 'question' && e.pending && !e.sending ? '<p class="as-note">Answer in the box below, or pick one.</p>' : '';
  const shown = e.actions.map((a, i) => [a, i]).filter(([a]) => !(a.stage && a.stage === A.stage));   // not the stage on screen
  const acts = e.pending !== false && shown.length ? `<div class="as-acts">${shown.map(([a, i]) => `<button type="button" class="btn small ${e.kind === 'review' ? 'primary' : ''}" data-ev-act="${e.id}" data-i="${i}">${esc(a.label)}</button>`).join('')}</div>` : '';
  const done = e.resolved ? `<p class="as-route">${icon('check', 14)}<span>${esc(e.resolved)}</span></p>` : e.sending ? `<p class="as-route"><span class="spinner" aria-hidden="true"></span><span>Sending your answer: ${esc(e.answer)}</span></p>` : '';
  return `<div class="as-msg ${tone} kind-${e.kind} ${e.pending ? 'pending' : ''}" data-ev="${e.id}">
    <p class="as-msg-h">${/^(The agent|The AI|You )/.test(e.title) ? '' : '<span class="as-who">The agent</span>'}${esc(e.title)}</p>
    ${e.text ? `<p class="as-msg-t">${e.kind === 'question' || e.kind === 'review' ? `“${esc(e.text)}”` : esc(e.text)}</p>` : ''}
    ${e.preview ? `<p class="as-msg-p">${esc(e.preview)}</p>` : ''}${opts}${hint}${acts}${done}</div>`;
}

function itemHtml(it) {
  const q = `<p class="as-q"><b>You</b> ${esc(it.q)}</p>`;
  const think = it.reasoning || it.state === 'thinking'
    ? (it.state === 'thinking' || it.state === 'routing'
      ? `<div class="as-thinking">${reasonHtml(it.reasoning, `data-reason="${it.id}"`, true)}</div>`
      : `<details class="as-think" data-item="${it.id}" ${it.thinkOpen ? 'open' : ''}><summary>Thought for ${secs(it.thought || 1)}</summary>${reasonHtml(it.reasoning, `data-reason="${it.id}"`)}</details>`)
    : '';
  let tail = '';
  if ((it.state === 'routing' && !it.reasoning) || it.state === 'writing') tail = `<p class="as-status"><span class="spinner" aria-hidden="true"></span>${esc(it.status)}</p>`;
  const notes = (it.changeNote ? `<p class="as-route ${it.changeFailed ? 'err' : ''}">${icon(it.changeFailed ? 'circle-alert' : 'pencil', 14)}<span>${esc(it.changeNote)}</span></p>` : '')
    + (it.commandNote ? `<p class="as-route">${icon('check', 14)}<span>${esc(it.commandNote)}</span></p>` : '');
  if (it.state !== 'done') tail += notes;           // a change or a command: what happened to it
  if (it.state === 'done') {
    tail += `<div class="as-answer">${it.answer_html}</div>`;
    if (it.labNote) tail += `<p class="as-note">${esc(it.labNote)}</p>`;
    if (it.removed) tail += `<p class="as-note">${it.removed === 1 ? 'One number' : `${it.removed} numbers`} the model wrote ${it.removed === 1 ? 'was' : 'were'} not a stored value or in what it was given, so ${it.removed === 1 ? 'it was' : 'they were'} left out.</p>`;
    if (it.suggestion) tail += `<div class="as-acts"><button type="button" class="btn small primary" data-ask-sug="${it.id}">${esc(it.suggestion.label)}</button><span class="as-sug">“${esc(it.suggestion.text)}”</span></div>`;
    tail += notes;                                  // a mixed message's change, a suggestion sent: after the answer
  }
  if (it.state === 'error') {
    const settings = /Settings › Model/.test(it.error || '');
    tail += `<p class="as-err" role="alert">${icon('circle-alert', 15)}<span>${esc(it.error)}</span></p>
      <div class="as-acts"><button type="button" class="btn small" data-ask-retry="${it.id}">Try again</button>${settings ? '<a class="btn small" href="#/settings/model">Open Settings › Model</a>' : ''}</div>`;
  }
  return `<div class="as-item" data-ask-item="${it.id}">${q}${think}${tail}</div>`;
}

// ------------------------------------------------------------------ drawing (the composer keeps the element across redraws)
function stripEl(create) {
  let el = document.getElementById('ask-strip');
  if (!el && create) {
    const slot = document.getElementById('cmp-strip-slot');
    if (!slot) return null;
    el = document.createElement('section');
    el.id = 'ask-strip'; el.className = 'ask-strip'; el.setAttribute('aria-label', 'The thread: answers, the agent’s work, what it needs from you');
    slot.appendChild(el);
  }
  return el;
}
function paint() {
  A.pending = false;
  if (!visible()) { const el = stripEl(false); if (el) el.remove(); return; }
  const el = stripEl(true);
  if (!el) return;
  const body = el.querySelector('.as-body');
  const keep = body ? body.scrollTop : 0;
  const focused = el.contains(document.activeElement) ? focusKey(document.activeElement) : null;
  el.innerHTML = stripHtml();
  drawProposals(el);
  el.classList.toggle('closed', !A.open);
  const nb = el.querySelector('.as-body');
  if (nb) {
    // the stretched height is set through the CSSOM (the app's CSP refuses style attributes in markup)
    if (A.height) nb.style.height = `${Math.min(A.height, Math.round(window.innerHeight * 0.7))}px`;
    nb.addEventListener('scroll', () => { A.follow = nb.scrollTop + nb.clientHeight >= nb.scrollHeight - 24; }, { passive: true });
    nb.scrollTop = A.follow ? nb.scrollHeight : keep;
    el.querySelectorAll('.as-reason.live').forEach((r) => { r.scrollTop = r.scrollHeight; });
  }
  if (focused) { const f = el.querySelector(focused); if (f) f.focus({ preventScroll: true }); }
}
function focusKey(node) {
  for (const a of ['data-ask-sug', 'data-ask-retry', 'data-ask', 'data-ev-act', 'data-ev-opt']) { const v = node.getAttribute && node.getAttribute(a); if (v) return `[${a}="${CSS.escape(v)}"]${node.dataset.i ? `[data-i="${node.dataset.i}"]` : ''}`; }
  if (node.closest && node.closest('summary')) {
    const d = node.closest('details');
    for (const a of ['item', 'turn', 'phase']) if (d && d.dataset[a]) return `[data-${a}="${d.dataset[a]}"] > summary`;
  }
  if (node.classList && node.classList.contains('as-toggle')) return '.as-toggle';
  if (node.classList && node.classList.contains('as-grip')) return '.as-grip';
  return null;
}
function schedulePaint() { if (A.pending) return; A.pending = true; requestAnimationFrame(paint); }
function paintHead() {
  const el = stripEl(false);
  if (!el) return;
  const h = headWords(), t = el.querySelector('.as-title'), s = el.querySelector('.as-head .as-sub');
  if (t) t.textContent = h.title;
  if (s && h.sub) s.textContent = h.sub;
  const cur = el.querySelector('.as-phase.now .as-ptitle');
  if (cur && A.live) { const p = phases(A.live).find((x) => x.turns.some((y) => A.live.current && y.turn === A.live.current.turn)); if (p) { const tmp = document.createElement('div'); tmp.innerHTML = phaseHtml(A.live, p); const nt = tmp.querySelector('.as-ptitle'); if (nt) cur.textContent = nt.textContent; } }
}
// streamed text goes straight into its box (no redraw per token); false when the box is not on screen
function appendText(sel, text) {
  const el = stripEl(false);
  const box = el && A.open && el.querySelector(sel);
  if (!box) return false;
  const follow = box.scrollTop + box.clientHeight >= box.scrollHeight - 16;
  box.append(text);
  if (follow) box.scrollTop = box.scrollHeight;
  const body = el.querySelector('.as-body');
  if (body && A.follow) body.scrollTop = body.scrollHeight;
  return true;
}
function announce(words) { const s = document.getElementById('as-say'); if (s) { s.textContent = ''; setTimeout(() => { s.textContent = words; }, 30); } }
// the head's clock ticks while something is thinking or running
function tick() {
  clearInterval(A.timer);
  if (!activeAsk() && !liveNow()) { A.timer = null; return; }
  A.timer = setInterval(() => {
    if (!activeAsk() && !liveNow()) { clearInterval(A.timer); A.timer = null; schedulePaint(); return; }
    paintHead();
  }, 1000);
}

// the composer redrew: put the thread back in its slot and draw it for this conversation
export function syncStrip(wrap, opts) {
  A.stage = opts && opts.stage;
  const key = keyOf(scopeOf(opts));
  if (key !== A.key) { useKey(key); if (A.live && `run:${A.live.run}` !== key) { closeLive(); A.live = null; } }
  paint();
}

// ------------------------------------------------------------------ the drag handle: stretch the thread
function onGrip(e) {
  const grip = e.target.closest && e.target.closest('#ask-strip .as-grip');
  if (!grip || e.button !== 0) return;
  e.preventDefault();
  const body = document.querySelector('#ask-strip .as-body');
  if (!A.open) setOpen(true);
  const b = document.querySelector('#ask-strip .as-body');
  const y0 = e.clientY, h0 = (b || body) ? (b || body).getBoundingClientRect().height : 120;
  const max = Math.round(window.innerHeight * 0.7);
  let h = h0, moved = false;
  grip.setPointerCapture?.(e.pointerId);
  const move = (ev) => {
    if (Math.abs(y0 - ev.clientY) < 3 && !moved) return;          // a click (or a double click) is not a drag
    moved = true;
    h = Math.max(80, Math.min(max, h0 + (y0 - ev.clientY)));
    const bb = document.querySelector('#ask-strip .as-body');
    if (bb) { bb.style.height = `${h}px`; bb.classList.add('sized'); }
  };
  const up = () => { document.removeEventListener('pointermove', move); document.removeEventListener('pointerup', up); if (moved) setHeight(h); };
  document.addEventListener('pointermove', move);
  document.addEventListener('pointerup', up);
}

// ------------------------------------------------------------------ keys and clicks
function onKey(e) {
  const t = e.target;
  if (!t.closest || !t.closest('#ask-strip')) return;
  if (t.classList.contains('as-grip')) {
    const cur = (document.querySelector('#ask-strip .as-body') || {}).clientHeight || 160;
    if (e.key === 'ArrowUp') { e.preventDefault(); if (!A.open) setOpen(true, false); setHeight(Math.min(window.innerHeight * 0.7, cur + 40)); }
    else if (e.key === 'ArrowDown') { e.preventDefault(); setHeight(Math.max(80, cur - 40)); }
    else if (e.key === 'Home' || e.key === 'Escape') { e.preventDefault(); setHeight(null); }
    return;
  }
  if (e.key === 'Escape' && A.open) { e.preventDefault(); setOpen(false); document.querySelector('#ask-strip .as-toggle')?.focus(); }
}

async function onClick(e) {
  const t = e.target.closest && e.target.closest('#ask-strip [data-ask], #ask-strip .as-toggle, #ask-strip [data-ask-sug], #ask-strip [data-ask-retry], #ask-strip [data-ev-opt], #ask-strip [data-ev-act]');
  if (!t) return;
  if (t.classList.contains('as-toggle')) { setOpen(!A.open); document.querySelector('#ask-strip .as-toggle')?.focus(); return; }
  if (t.dataset.ask === 'close') { A.thread = []; A.events = A.events.filter((x) => x.pending); if (A.live && A.live.ended) { closeLive(); A.live = null; } paint(); document.getElementById('composer-text')?.focus(); return; }
  if (t.dataset.evOpt) {
    const ev = A.events.find((x) => x.id === t.dataset.evOpt);
    if (ev && ev.pending) await answerQuestion(ev, ev.options[+t.dataset.i]);
    return;
  }
  if (t.dataset.evAct) {
    const ev = A.events.find((x) => x.id === t.dataset.evAct);
    const a = ev && ev.actions[+t.dataset.i];
    if (!a) return;
    if (a.byHand) {
      t.disabled = true;
      try {
        const headers = { 'content-type': 'application/json' };
        const tok = A.deps.token && A.deps.token();
        if (tok) headers['X-BenchAnalyst-Token'] = tok;
        const r = await fetch(A.deps.base() + '/api/manual/from-run', { method: 'POST', headers, body: JSON.stringify({ run: a.byHand }) });
        const x = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error((typeof x.detail === 'string' && x.detail) || `HTTP ${r.status}`);
        A.deps.toast(`A new version with ${x.steps} step${x.steps === 1 ? '' : 's'}: carry on by hand.`);
        location.hash = `#/run/${encodeURIComponent(x.id)}/analysis`;
      } catch (err) { A.deps.toast(String(err.message || err), true); t.disabled = false; }
      return;
    }
    if (a.review && !a.stage) A.deps.openReview(ev);
    else if (a.stage) A.deps.go(a.stage);
    return;
  }
  if (t.dataset.askRetry) {
    const it = A.thread.find((x) => x.id === t.dataset.askRetry);
    if (!it) return;
    if ((scopeOf(it.opts) || {}).lab) { A.follow = true; askLab(it); return; }
    Object.assign(it, { state: 'routing', status: 'Reading your message', reasoning: '', error: null, tThink: 0, thought: 0, retrySep: false, thinkOpen: true });
    A.follow = true; paint(); run(it, it.route && it.route.kind === 'question' ? { force: 'question' } : {});
    return;
  }
  if (t.dataset.askSug) {
    const it = A.thread.find((x) => x.id === t.dataset.askSug);
    const s = it && it.suggestion;
    if (!s) return;
    t.disabled = true;
    try {
      if (s.kind === 'steer') await A.deps.steer(s.text);
      else if (s.kind === 'change') await A.deps.sendTurn(s.text, it.ctx.stage, 'change');
      else if (s.kind === 'start') await A.deps.startQuestion(s.text);
      else { const res = await it.change(s.text); if (res && res.refused) A.deps.toast(`Not changed: ${res.message}`, true); }
      it.changeNote = s.kind === 'steer' ? 'Sent to the agent: it reads it before its next step.' : s.kind === 'labels' ? 'The proposal is on the board above.' : s.kind === 'bench' ? 'The suggestion is in Adjust.' : s.kind === 'start' ? 'Set as the question of the analysis.' : 'Working on it: the status card shows each step.';
      it.suggestion = null;
    } catch (err) { A.deps.toast(String(err.message || err), true); t.disabled = false; return; }
    paint();
  }
}
