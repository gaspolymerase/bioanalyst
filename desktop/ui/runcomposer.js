// The analysis page's AI window: the composer, the model picker, the live status card, the history drawer.
// Split out of app.js (the shell): it shares the shell's state and helpers through app.js's exports.
import { $, APP_NAME, api, go, prefs, renderSettings, state, toast } from './app.js';
import { akey, aurl, closeRunDetails, curVersion, figPanelOpen, loadRun, loadVersions, openRunDetails, renderFigPanel, renderRun, stageOf } from './runpage.js';
import { attachmentContext, bindComposer, renderComposer as mountComposer } from './composer.js';
import { bindAsk, followRun, routeMessage, syncStrip } from './ask.js';
import { esc } from './lib/dom.js';
import { icon } from './icons.js';
import { renderHistoryPage } from './runhistory.js';

// ---- composer (§4.1), model picker (§4.2), live status card (§4.3), history drawer (§4.4)
const PROVIDER_ICON = { local: 'monitor', claude: 'code', codex: 'terminal' };
async function loadProviders(fresh = false) {
  try { state.providers = await api(`/api/providers${fresh ? '?fresh=true' : ''}`); } catch { state.providers = null; }
  return state.providers;
}
function providerName() {
  const P = state.providers;
  if (!P) return (state.config && state.config.model) || 'Local model';
  const p = P.providers.find((x) => x.id === P.current) || P.providers[0];
  if (p.id === 'claude' && p.models) return (p.models.find((m) => m.id === p.model) || p.models[0]).name;   // e.g. Sonnet 5.5
  return p.name;
}
// Claude Code's own model and effort (the CLI's --model and --effort): the chat box's pickers
function claudeProvider() {
  const P = state.providers;
  return P && P.current === 'claude' ? P.providers.find((x) => x.id === 'claude') : null;
}
function effortName(c) {
  const e = c && c.efforts && c.efforts.find((x) => x.id === c.effort);
  return e ? e.name : 'Auto';
}
function effortButton() {
  const c = claudeProvider();
  if (!c || !c.efforts) return '';
  return `<span class="mm-anchor"><button type="button" class="model-btn effort-btn" data-act="effort-menu" aria-haspopup="menu" title="Effort: how long the model thinks">${icon('zap', 15)}<span>${esc(effortName(c))}</span>${icon('chevron-down', 13)}</button></span>`;
}
// the globe: Claude Code may look things up online (markers, methods, names) and says what it looked up
function webButton() {
  const c = claudeProvider();
  if (!c || c.web_search === undefined) return '';
  const on = !!c.web_search;
  return `<span class="mm-anchor"><button type="button" class="model-btn web-btn ${on ? 'on' : ''}" data-act="web-toggle" aria-pressed="${on}" title="${on ? 'Web search on: Claude can look up published knowledge online. Click to turn off.' : 'Web search off. Click to let Claude look up published knowledge online.'}">${icon('globe', 15)}<span>Web</span></button></span>`;
}
function effortMenu() {
  const c = claudeProvider();
  if (!c) return '';
  const rows = [{ id: '', name: 'Auto', note: "The model's own default" }, ...c.efforts];
  return `<div class="model-menu effort-menu" id="effort-menu" role="menu" aria-label="Effort"><div class="mm-head">Effort</div>
    ${rows.map((e) => { const on = (c.effort || '') === e.id; return `<div class="mm-row ${on ? 'on' : ''}" role="menuitemradio" aria-checked="${on}">
      <button type="button" class="mm-pick mm-small" data-effort="${e.id || 'auto'}"><span class="mm-text"><b>${esc(e.name)}</b><span>${esc(e.note)}</span></span></button>
      ${on ? `<span class="mm-check" aria-label="chosen">${icon('check', 16)}</span>` : ''}</div>`; }).join('')}
    <p class="mm-keys">Higher effort thinks longer and uses more of your Claude plan.</p></div>`;
}
// after a pick: redraw the composer's model and effort buttons in place (the run page, the experiment page), or the
// Settings page that lists the providers
function rerenderComposer() {
  if (state.route.view === 'settings') { renderSettings(); return; }
  const btn = document.querySelector('#composer-wrap [data-act="model-menu"]');
  if (!btn) return;
  document.querySelector('#composer-wrap [data-act="effort-menu"]')?.closest('.mm-anchor')?.remove();
  document.querySelector('#composer-wrap [data-act="web-toggle"]')?.closest('.mm-anchor')?.remove();
  const anchor = btn.closest('.mm-anchor');
  anchor.insertAdjacentHTML('afterend', modelButton() + effortButton() + webButton());
  anchor.remove();
}
function modelMenu() {
  const P = state.providers;
  if (!P) return '<div class="model-menu" id="model-menu" role="menu"><p class="hint">Looking for models…</p></div>';
  return `<div class="model-menu" id="model-menu" role="menu" aria-label="Model"><div class="mm-head">Model</div>
    ${P.providers.map((p) => `<div class="mm-row ${p.id === P.current ? 'on' : ''}" role="menuitemradio" aria-checked="${p.id === P.current}">
      <button type="button" class="mm-pick" data-provider="${p.id}" ${p.status === 'ready' || p.id === P.current ? '' : 'aria-disabled="true"'}>
        <span class="mm-icon">${icon(PROVIDER_ICON[p.id], 18)}</span><span class="mm-text"><b>${esc(p.name)}</b>
        <span>${esc(p.id === 'local' && p.status === 'ready' ? `${p.model}, port ${p.port}` : p.status_word)}</span>
        ${p.leaves_computer ? `<span class="mm-note">${icon('circle-alert', 12)} ${esc(p.note)}</span>` : ''}</span></button>
      ${p.can_sign_in ? `<button type="button" class="btn small" data-signin="${p.id}">Sign in</button>` : p.id === P.current && !(p.models && p.status === 'ready') ? `<span class="mm-check" aria-label="chosen">${icon('check', 16)}</span>` : p.id === 'local' ? `<span class="mm-state">${p.status === 'ready' ? '● Ready' : '! ' + esc(p.status_word)}</span>` : ''}</div>
      ${p.models && p.status === 'ready' ? `<div class="mm-sub" role="group" aria-label="${esc(p.name)} models">${p.models.map((m) => { const on = P.current === p.id && p.model === m.id; return `<div class="mm-row ${on ? 'on' : ''}" role="menuitemradio" aria-checked="${on}">
        <button type="button" class="mm-pick mm-small" data-claude-model="${m.id}"><span class="mm-text"><b>${esc(m.name)}</b><span>${esc(m.note)}</span></span></button>
        ${on ? `<span class="mm-check" aria-label="chosen">${icon('check', 16)}</span>` : ''}</div>`; }).join('')}</div>` : ''}`).join('')}
    <a class="mm-foot" href="#/settings/model">Add a local endpoint (Ollama, vLLM, SGLang)…</a>
    <p class="mm-keys">${esc(APP_NAME)} never stores a model's API keys.</p></div>`;
}

const STAGE_NAMES = { raw: 'Raw data', label: 'Labels', analysis: 'Analysis', results: 'Results', figures: 'Figures' };
function statusCard(ed, queue) {
  if (!ed) return '';
  const el = Math.round(ed.elapsed || 0);
  const t = `${Math.floor(el / 60)}:${String(el % 60).padStart(2, '0')}`;
  const steps = ed.steps.map((s) => `<li class="${s.state}">${s.state === 'done' ? icon('check', 14) : s.state === 'running' ? '<span class="dotm" aria-hidden="true">●</span>' : '<span class="dotm" aria-hidden="true">○</span>'}<span>${esc(s.label)}</span></li>`).join('');
  const prop = ed.status === 'waiting' && ed.proposal ? `<div class="proposal"><b>${esc(ed.proposal.title)}</b><p>${esc(ed.proposal.detail)}</p>
      <div class="row"><button type="button" class="btn primary" data-act="proposal-yes">Add the step and run it</button><button type="button" class="btn" data-act="proposal-no">Not now</button></div></div>` : '';
  return `<div class="status-card" role="status" aria-live="polite"><div class="sc-top">${ed.status === 'waiting' ? '<span class="bang">!</span>' : '<span class="spinner" aria-hidden="true"></span>'}
      <b class="grow">${esc(ed.words)}</b><span class="hint tnum">${t}</span><button type="button" class="btn small" data-act="edit-stop">Stop</button></div>
    <ul class="sc-steps">${steps}</ul>${prop}${queue && queue.length ? `<p class="hint">${queue.length} waiting: ${queue.length > 1 ? 'they run' : 'it runs'} after this edit.</p>` : ''}</div>`;
}
function historySheet() {
  const H = state.history || { turns: [] };
  const turns = H.turns.filter((t) => t.kind !== 'working');
  const today = turns.filter((t) => new Date(t.t * 1000).toDateString() === new Date().toDateString());
  const changed = today.filter((t) => t.kind === 'change').length;
  const cur = curVersion();
  const newest = turns.length ? turns[turns.length - 1].id : null;
  return `<div class="history-sheet" id="history-sheet"><div class="hs-head">${icon('clock', 16)}<b>History</b><span class="hint">· ${today.length} turn${today.length === 1 ? '' : 's'} today, ${changed} changed thing${changed === 1 ? '' : 's'}</span>
      <span class="grow"></span><a class="btn small" href="#/history/${encodeURIComponent(akey())}">Open full history</a>
      <button type="button" class="icon-btn small" data-act="history-toggle" aria-label="Close the history">${icon('chevron-down', 16)}</button></div>
    <ol class="hs-list">${turns.slice(-12).map((t) => turnRow(t, t.id === newest, cur)).join('') || (keepRows() ? '' : '<li class="hint">Nothing asked or changed yet.</li>')}${keepRows()}</ol></div>`;
}
// changes offered "Use this next time?" whose card closed on its own (keep.js): a "Keep…" link in the history
function keepScopes() {
  const runs = new Set([...((state.versions && state.versions.versions) || []).map((v) => v.run), state.run && state.run.id].filter(Boolean));
  return [akey(), ...[...runs].flatMap((r) => [`run:${r}`, `fig:${r}`])];
}
function keepRows() {
  const shown = ((state.history && state.history.turns) || []).filter((t) => t.version).map((t) => t.version);
  return window.BAKeep ? window.BAKeep.historyRows(keepScopes(), akey(), shown) : '';
}
function turnRow(t, newest, cur, full = false) {
  const time = relClock(t.t);
  const words = t.words ? `<p class="hs-words">“${esc(t.words)}”</p>` : '';
  const chips = (t.changes || []).map((c) => `<span class="cchip ${c.new || (c.label || '').startsWith('+') ? 'add' : ''}">${esc(c.label)}</span>`).join('');
  const isCurrentChange = t.kind === 'change' && cur && t.version === cur.n;
  const acts = [];
  if (t.kind === 'change' && t.version) acts.push(`<button type="button" class="btn small" data-show="${esc(JSON.stringify(t.target || { stage: (t.changes[0] || {}).stage }))}" data-version="${t.version}">Show</button>`);
  if (isCurrentChange && cur.parent) acts.push('<button type="button" class="btn small" data-act="undo">Undo</button>');
  if (t.suggest && newest) acts.push(`<button type="button" class="btn small" data-suggest-msg="${esc(t.suggest.message)}">${esc(t.suggest.label)}</button>`);
  if (full && t.version && !(cur && cur.n === t.version) && t.kind === 'change') acts.push(`<button type="button" class="btn small" data-restore="${t.version}">Restore this version</button>`);
  if (t.version && window.BAKeep) { const k = window.BAKeep.linkFor(akey(), t.version); if (k) acts.push(k); }   // "Keep…" (keep.js)
  const summary = t.kind === 'question' ? `<div class="hs-sum">${t.answer_html || esc(t.summary || '')}</div><p class="hint">An answer only: nothing changed</p>`
    : t.kind === 'proposal' ? `<p class="hs-sum">${esc(t.summary)}</p><p class="hint">Waiting for you to confirm the step</p>`
      : `<p class="hs-sum">${esc(t.summary || '')}${t.suggest && t.kind === 'change' ? ` ${esc(t.suggest.text)}` : ''}</p>`;
  return `<li class="hs-turn ${newest ? 'newest' : ''} k-${esc(t.kind)}"><span class="hs-time">${time}</span><div class="grow">${words}${summary}
    ${chips || acts.length ? `<div class="hs-acts">${chips}${acts.join('')}</div>` : ''}</div></li>`;
}
function relClock(ts) {
  if (!ts) return '';
  if (Date.now() / 1000 - ts < 90) return 'now';
  return new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
}
// the docked composer (composer.js): the shell supplies what sits above it (history, the live status card), the
// history and model buttons, and the default flow for stages without a handler of their own
function modelButton() {
  return `<span class="mm-anchor"><button type="button" class="model-btn" data-act="model-menu" aria-haspopup="menu" title="Model">${icon(PROVIDER_ICON[(state.providers || {}).current || 'local'], 15)}<span>${esc(providerName())}</span>${icon('chevron-down', 13)}</button></span>`;
}
function renderComposer(d, stage) {
  const wrap = $('#composer-wrap');
  if (!wrap) return;
  const steer = !!d.steerable && !d.review && !d.question;
  const waitingCheckpoint = d.review && ['labels_sheet', 'plan'].includes(d.review.kind);
  const E = state.edit || {}, ed = E.current;
  const nHist = ((state.history && state.history.turns) || []).filter((t) => t.kind !== 'working').length;
  const asking = d.question && !d.review ? d.question : null;   // the composer is the answer box (ask.js threads it)
  const placeholder = asking ? 'Answer the question…' : steer ? 'Ask what it is doing, or tell it, e.g. “t1 is the control”'
    : waitingCheckpoint ? (d.review.kind === 'plan' ? 'Ask about the plan; confirm or send it back above' : 'Ask about the samples, or correct them in words')
      : ed ? 'Ask, or add a follow-up: it runs after this edit'
        : 'Ask about this analysis, or change it';
  const pending = (d.pending_messages || []).length;
  const tools = steer ? (pending ? `<span class="hint cmp-note">${pending} waiting, read before the next step</span>` : '')
    : `<button type="button" class="cmp-tool hist-chip ${state.historyOpen ? 'on' : ''}" data-act="history-toggle" aria-expanded="${!!state.historyOpen}" title="Questions and changes so far">${icon('clock', 15)}<span>History</span>${nHist ? `<span class="n">${nHist}</span>` : ''}</button>`;
  const model = modelButton() + effortButton() + webButton();
  // questions work everywhere, checkpoints included (ask.js answers them); changes wait for a checkpoint's own buttons
  const short = (t) => (t.length > 48 ? `${t.slice(0, 47).trimEnd()}…` : t);
  mountComposer(wrap, { stage, stageName: STAGE_NAMES[stage], run: d.id, scope: { run: d.id }, mode: steer ? 'steer' : 'turn', disabled: false,
    answering: asking, chip: asking ? `Answering: ${short(asking.question)}` : null, placeholder, above: `${state.historyOpen ? historySheet() : ''}${statusCard(ed, E.queue)}`, tools, model });
  const hs = $('#history-sheet'); if (hs) hs.scrollTop = hs.scrollHeight;
  followRun(d);                       // a running analysis: its live reasoning and steps in the thinking strip
}
// the default flow: a steering message while the agent works, else a turn (a question or a change); attachments go
// with it as context (their names and kinds, and the start of a paper's text)
async function composerDefault(text, atts, ctx, opts) {
  if (opts.scope && opts.scope.experiment) return { refused: true, message: 'the experiment page makes no changes from words; changes are made in an analysis' };
  if (opts.scope && opts.scope.setup) return { refused: true, message: 'nothing has started yet: choose or write the question on the sheet above, then Start' };
  const d = state.run, body = attachmentContext(text, atts);
  if (!body) return;
  if (d && d.review && d.review.kind === 'plan' && opts.mode !== 'steer') return { refused: true, message: 'the plan waits for you: change it with its own controls, then confirm it or send it back' };
  if (opts.mode === 'steer') {
    await api(`/api/runs/${encodeURIComponent(d.id)}/message`, { method: 'POST', json: { text: body } });
    toast('Sent: the agent reads it before its next step.'); loadRun(d.id);
    return;
  }
  await sendTurn(body, ctx.stage || stageOf(state.route, d));
}
// a command in words (ask.js routes it): open a stage, stop the agent, run what waits on this stage
async function composerCommand(cmd, ctx, opts) {
  const d = state.run;
  if (cmd.action === 'go') {
    if (!d || !(opts.scope && opts.scope.run)) return 'Open an analysis first: its stages are there.';
    go(`#/run/${encodeURIComponent(d.id)}/${cmd.stage}`);
    return `Opened ${STAGE_NAMES[cmd.stage] || cmd.stage}.`;
  }
  if (cmd.action === 'stop') {
    if (!d || !d.steerable) return 'Nothing is running here to stop.';
    await api(`/api/runs/${encodeURIComponent(d.id)}/stop`, { method: 'POST' });
    setTimeout(() => loadRun(d.id), 400);
    return 'Stopping before the next step. What the agent did so far is kept.';
  }
  if (cmd.action === 'run') {
    const btn = $('[data-lb="confirm"]') || $('[data-act="plan-confirm"]') || $('[data-lb="rerun"]') || $('#exp-run-form button.primary');
    if (!btn) return 'There is nothing waiting to run on this stage.';
    const what = btn.textContent.trim();
    btn.click();
    return `Done: ${what}.`;
  }
  return 'That command is not one the app knows.';
}
async function sendTurn(text, stage, mode = 'auto') {
  const key = akey();
  const mark = state.newMarks[key]; if (mark) mark.seen = true;    // sending the next message clears the "New" marks
  const r = await api(aurl(key, '/turns'), { method: 'POST', json: { text, stage, mode } });
  if (r.keep) { window.BAKeep?.showProposal(r.keep, { run: state.run && state.run.id, key, stage }); return r; }   // "always …": a proposal (keep.js)
  toast(r.queued ? `Queued: it runs after the current edit (${r.queued} waiting).` : 'Working on it…');
  startEditPolling();
  return r;
}
async function loadHistory() {
  try { state.history = await api(aurl(akey(), '/history')); } catch { state.history = { turns: [] }; }
}
async function afterVersionChange(run) {
  await loadVersions(); await loadHistory();
  if (run && state.run && run !== state.run.id) return go(`#/run/${encodeURIComponent(run)}/${stageOf(state.route, state.run)}`);
  renderRun(true);
}
// poll the live edit while one runs (the status card, the pulsing tab, the in-place mark)
let editTimer = null;
function startEditPolling() { clearTimeout(editTimer); editTimer = setTimeout(pollEdit, 250); }
async function pollEdit() {
  clearTimeout(editTimer);
  const key = akey();
  if (!key || state.route.view !== 'run') return;
  let s;
  try { s = await api(aurl(key, '/edit')); } catch { return; }
  const before = state.edit && state.edit.current;
  state.edit = s;
  const now = s.current;
  if (before && (!now || now.id !== before.id)) {
    const last = s.last;
    if (last && last.id === before.id) {
      if (last.status === 'done' && last.result && last.result.version) {
        const chips = last.result.chips || [];
        state.newMarks[key] = { version: last.result.version, stages: [...new Set(chips.map((c) => c.stage))],
          panels: (last.result.target || {}).panel ? [last.result.target.panel] : [], parent: (curVersion() || {}).n, seen: false };
        toast(last.result.summary || 'Done.');
      } else if (last.status === 'done' && last.kind === 'question') { state.historyOpen = true; }
      else if (last.status === 'error') toast(`Could not do this: ${last.error}`, true);
      else if (last.status === 'stopped') toast('Stopped. Nothing was changed.');
      await loadVersions(); await loadHistory();
      const run = (curVersion() || {}).run;
      if (run && state.run && run !== state.run.id) { renderRun(false); return go(`#/run/${encodeURIComponent(run)}/${stageOf(state.route, state.run)}`); }
      renderRun(true);
    }
  } else if (state.run) {
    renderComposer(state.run, stageOf(state.route, state.run));
    paintLiveMarks();
    if (now && now.target && now.target.stage === 'figures' && $('#figpanel') && !$('#figpanel').hidden && (!$('.live-mark') || before === undefined || !before || before.status !== now.status)) renderFigPanel(state.run);
    else if (now && $('.live-mark .edit-label')) $('.live-mark .edit-label').textContent = (now.steps.find((x) => x.state === 'running') || {}).label || '';
  }
  if (s.current || (s.queue || []).length) editTimer = setTimeout(pollEdit, 600);
}
function paintLiveMarks() {
  const ed = state.edit && state.edit.current;
  document.querySelectorAll('#run-tabs li[data-stage]').forEach((li) => {
    const on = ed && ed.target && ed.target.stage === li.dataset.stage && ['running', 'waiting'].includes(ed.status);
    li.classList.toggle('is-live', !!on);
  });
}

// the page's handlers and hooks of this part, installed by app.js where they always were (same order)
function installRuncomposer() {
  document.addEventListener('click', async (e) => {
    const t = e.target.closest('[data-act="model-menu"],[data-provider],[data-signin],[data-act="effort-menu"],[data-claude-model],[data-effort],[data-act="web-toggle"]');
    if (!t) {
      if (!e.target.closest('#model-menu')) $('#model-menu')?.remove();
      if (!e.target.closest('#effort-menu')) $('#effort-menu')?.remove();
      return;
    }
    e.stopPropagation();
    try {
      if (t.dataset.act === 'effort-menu') {
        $('#model-menu')?.remove();
        if ($('#effort-menu')) { $('#effort-menu').remove(); return; }
        t.parentElement.insertAdjacentHTML('beforeend', effortMenu());
        return;
      }
      if (t.dataset.act === 'web-toggle') {
        const c = claudeProvider();
        const cfgNow = await api('/api/config', { method: 'PUT', json: { web_search: !(c && c.web_search) } });
        state.config = { ...(state.config || {}), ...cfgNow };
        if (c) c.web_search = cfgNow.web_search;
        $('#model-menu')?.remove(); $('#effort-menu')?.remove();
        toast(cfgNow.web_search ? 'Web search on: Claude can look up markers, methods and names online, and says what it looked up.' : 'Web search off: Claude answers from its own knowledge and your data.');
        rerenderComposer();
        return;
      }
      if (t.dataset.claudeModel || t.dataset.effort) {
        const json = t.dataset.claudeModel ? { provider: 'claude', claude_model: t.dataset.claudeModel } : { effort: t.dataset.effort };
        const cfgNow = await api('/api/config', { method: 'PUT', json });
        state.config = { ...(state.config || {}), ...cfgNow };
        const c = state.providers && state.providers.providers.find((x) => x.id === 'claude');
        if (c) { c.model = cfgNow.claude_model; c.effort = cfgNow.effort; }
        if (state.providers) state.providers.current = cfgNow.provider;
        $('#model-menu')?.remove(); $('#effort-menu')?.remove();
        toast(t.dataset.claudeModel ? `${providerName()} chosen for new questions, changes and analyses.` : `Effort: ${effortName(c)}.`);
        rerenderComposer();
        return;
      }
      if (t.dataset.act === 'model-menu') $('#effort-menu')?.remove();
      if (t.dataset.act === 'model-menu') {
        if ($('#model-menu')) { $('#model-menu').remove(); return; }
        t.parentElement.insertAdjacentHTML('beforeend', modelMenu());
        if (!state.providers) { await loadProviders(); $('#model-menu')?.replaceWith(Object.assign(document.createElement('div'), { innerHTML: modelMenu() }).firstElementChild); }
        return;
      }
      if (t.dataset.signin) { const r = await api(`/api/providers/${t.dataset.signin}/sign-in`, { method: 'POST' }); toast(r.note); setTimeout(async () => { await loadProviders(true); }, 4000); return; }
      if (t.dataset.provider) {
        const p = state.providers.providers.find((x) => x.id === t.dataset.provider);
        if (p.status !== 'ready') return toast(`${p.name}: ${p.status_word}. ${p.detail || ''}`, true);
        await api('/api/config', { method: 'PUT', json: { provider: p.id } });
        state.providers.current = p.id;
        $('#model-menu')?.remove();
        toast(p.leaves_computer ? `${p.name} chosen. ${p.note}` : `${p.name} chosen. ${p.note}`);
        rerenderComposer();
      }
    } catch (err) { toast(String(err.message || err), true); }
  });
  bindComposer({ api, toast: (m, bad) => toast(m, bad), defaultSubmit: composerDefault, route: routeMessage, afterRender: syncStrip });
  bindAsk({ base: () => state.api, token: () => state.token, toast: (m, bad) => toast(m, bad), prefs, command: composerCommand,
    answer: async (text) => { const d = state.run; await api(`/api/runs/${encodeURIComponent(d.id)}/answer`, { method: 'POST', json: { answer: text } }); setTimeout(() => loadRun(d.id), 300); },
    go: (stage) => { if (state.run) go(`#/run/${encodeURIComponent(state.run.id)}/${stage}`); },
    openReview: () => {                     // the review card lives in the stage; the thread points at it
      const el = $('#run-review');
      if (!el || !el.innerHTML.trim()) { if (state.run) go(`#/run/${encodeURIComponent(state.run.id)}/analysis`); return; }
      el.scrollIntoView({ block: 'start', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
      const f = el.querySelector('button, input, select, [tabindex]'); if (f) f.focus({ preventScroll: true });
    },
    review: async (decision) => {          // the window's proposal card: Approve as it is
      const d = state.run;
      await api(`/api/runs/${encodeURIComponent(d.id)}/review`, { method: 'POST', json: { decision, comment: '' } });
      const el = $('#run-review'); if (el) { el.innerHTML = ''; el.dataset.rid = ''; }
      setTimeout(() => loadRun(d.id), 300);
    },
    steer: async (text) => { const d = state.run; await api(`/api/runs/${encodeURIComponent(d.id)}/message`, { method: 'POST', json: { text } }); loadRun(d.id); },
    sendTurn: (text, stage, mode) => sendTurn(text, stage === 'labeling' ? 'label' : stage, mode),
    startQuestion: async (text) => { const own = document.getElementById('ss-own'); if (own) { own.value = text; own.dispatchEvent(new Event('input', { bubbles: true })); } } });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && $('#run-details')) closeRunDetails();
    if (e.key === 'Escape' && $('#model-menu')) $('#model-menu').remove();
    if (e.key === 'Escape' && $('#effort-menu')) $('#effort-menu').remove();
  });
  document.addEventListener('click', async (e) => {
    const t = e.target.closest('[data-act="run-details"],[data-act="close-details"],[data-act="toggle-figpanel"],[data-act="history-toggle"],[data-act="undo"],[data-act="edit-stop"],[data-act^="proposal-"],[data-show],[data-suggest-msg],[data-restore],[data-act="open-history"]');
    if (!t) return;
    try {
      const act = t.dataset.act;
      if (act === 'run-details') return openRunDetails();
      if (act === 'close-details') return closeRunDetails();
      if (act === 'history-toggle') { state.historyOpen = !state.historyOpen; if (state.historyOpen) await loadHistory(); return renderComposer(state.run, stageOf(state.route, state.run)); }
      if (act === 'open-history') return go(`#/history/${encodeURIComponent(akey())}`);
      if (act === 'undo') {
        const r = await api(aurl(akey(), '/undo'), { method: 'POST' });
        delete state.newMarks[akey()];
        toast(`Undone: back to version ${r.current}. Nothing was deleted; Restore brings it back.`);
        await afterVersionChange(r.run); return;
      }
      if (t.dataset.restore) {
        const r = await api(aurl(state.historyKey || akey(), '/restore'), { method: 'POST', json: { n: +t.dataset.restore } });
        toast(`Version ${r.current} is current again.`);
        if (state.route.view === 'history') return renderHistoryPage(state.route.id);
        return afterVersionChange(r.run);
      }
      if (act === 'edit-stop') { await api(aurl(akey(), '/edit/stop'), { method: 'POST' }); toast('Stopping after the current step. Nothing is changed.'); return pollEdit(); }
      if (act === 'proposal-yes' || act === 'proposal-no') { await api(aurl(akey(), '/edit/confirm'), { method: 'POST', json: { accept: act === 'proposal-yes' } }); return pollEdit(); }
      if (t.dataset.suggestMsg) return sendTurn(t.dataset.suggestMsg, stageOf(state.route, state.run), 'change');
      if (t.dataset.show) {
        const tg = JSON.parse(t.dataset.show || '{}');
        const mark = state.newMarks[akey()]; if (mark && +t.dataset.version === mark.version) mark.seen = false;
        state.historyOpen = false;
        return go(`#/run/${encodeURIComponent(state.run.id)}/${tg.stage || 'results'}`);
      }
      const d = state.run, key = akey() || d.id;
      const open = !figPanelOpen(d, stageOf(state.route, d));
      prefs.set(`figpanel.${key}`, open);
      renderRun(false);
    } catch (err) { toast(String(err.message || err), true); }
  });
}

export { PROVIDER_ICON, STAGE_NAMES, effortButton, installRuncomposer, loadHistory, loadProviders, modelButton, renderComposer, sendTurn, startEditPolling, turnRow, webButton };
