// "Use this next time?" (keep.py, web_keep.py): after the scientist accepts a change, a small card near the change
// offers to keep it beyond this analysis, never silently. It is not a modal: the page stays usable, and the card
// closes on its own after about 20 s, leaving a "Keep…" link in the history entry (the Figures editor's version
// label, the analysis History). The options come from the server (POST /api/keep/offer):
//   Only this analysis      closes the card; nothing is written
//   Lab default             a lab setting, written through the settings API (Settings shows it; Undo in Settings › Lab)
//   Add to a workflow…      update a saved workflow, or save a new one from this analysis
// The composer's "always use Pfaffl" arrives here as a proposal (showProposal): nothing changes until a click.
// Plain ES module; app.js, figeditor.js, adjust.js and labeling.js call window.BAKeep.
import { icon } from './icons.js';

const BA = () => window.BA;
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const CLOSE_MS = 20000;
const STORE = 'ba.keep.pending';
const K = { item: null, timer: null, t0: 0, left: CLOSE_MS, hold: false, more: null, busy: false, done: null };

// ------------------------------------------------------------------ offers not answered yet (for the "Keep…" links)
function load() { try { const v = JSON.parse(localStorage.getItem(STORE) || '[]'); return Array.isArray(v) ? v : []; } catch { return []; } }
function save(list) { try { localStorage.setItem(STORE, JSON.stringify(list.slice(-30))); } catch { /* private window: links last this page only */ } }
let mem = load();
function remember(item) {
  // a newer offer for the same thing replaces an older one not answered yet
  mem = mem.filter((x) => !(x.scope === item.scope && x.sig === item.sig && !x.answered));
  mem.push(item); save(mem);
}
function answer(id, how) { const x = mem.find((m) => m.id === id); if (x) { x.answered = how; save(mem); } }

// the element the scientist last used: the card opens beside it
let lastTarget = null;
document.addEventListener('pointerdown', (e) => { if (!e.target.closest || !e.target.closest('.keep-card')) lastTarget = e.target; }, true);
document.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { if (!e.target.closest || !e.target.closest('.keep-card')) lastTarget = e.target; } }, true);

// ------------------------------------------------------------------ offering
async function offer(change, { run, base, scope, version, source, anchor } = {}) {
  const { api } = BA();
  let card;
  try { card = await api('/api/keep/offer', { method: 'POST', json: { change, run: base || run } }); } catch { return null; }
  const item = { id: `k${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`, t: Date.now(), run, base: base || run,
    scope: scope || run, version: version ?? null, source: source || change.kind, sig: `${change.kind}:${change.field || ''}`, card, answered: null };
  remember(item);
  show(item, typeof anchor === 'function' ? anchor() : anchor === undefined ? refind(lastTarget) : anchor, true);
  return item;
}
// an element a redraw replaced: its counterpart now, found by the same data attributes
function refind(el) {
  if (!el || el.isConnected) return el;
  const keys = ['fi', 'v', 'k', 'scope', 'fe', 'adj', 'lb', 'act'];
  const sel = keys.filter((k) => el.dataset && el.dataset[k] !== undefined)
    .map((k) => `[data-${k}="${CSS.escape(el.dataset[k])}"]`).join('');
  return sel ? document.querySelector(sel) : null;
}

// the Figures editor: one offer per accepted edit, for the fields that map to a lab setting
function figureChange(before, after) {
  const b = before || {}, a = after || {};
  if (a.preset && a.preset !== b.preset) return { field: 'preset', value: a.preset };
  if (a.palette && a.palette !== b.palette) return { field: 'palette', value: a.palette };
  const sa = a.show_as || {}, sb = b.show_as || {};
  for (const k of ['*', ...Object.keys(sa).filter((x) => x !== '*')]) if (sa[k] && sa[k] !== sb[k]) return { field: 'show_as', value: sa[k], scope: k };
  const da = a.details || {}, db = b.details || {};
  for (const k of ['*', ...Object.keys(da).filter((x) => x !== '*')]) {
    const x = da[k] || {}, y = db[k] || {};
    if (x.error && x.error !== y.error) return { field: 'error', value: x.error, scope: k };
    if ((x.show_ns ?? null) !== (y.show_ns ?? null) && (x.show_ns !== undefined || y.show_ns !== undefined)) return { field: 'show_ns', value: !!x.show_ns, scope: k };
  }
  return null;
}
// the control that made the change, found again after the inspector redrew (the card opens beside it)
const FIG_ANCHOR = { preset: ['.fi-preset.on', 'journal'], palette: ['.ps.on', 'colours'], show_as: ['.fi-form.on', 'journal'],
  error: ['[data-k="error"].on', 'errors'], show_ns: ['[data-fi-check="show_ns"]', 'errors'] };
function figureAnchor(field) {
  const [sel, sec] = FIG_ANCHOR[field] || [];
  return document.querySelector(`.fe-insp ${sel}`) || document.querySelector(`.fe-insp .fi-sec[data-sec="${sec}"] .fi-head`) || null;
}
async function afterFigureEdit({ run, before, after, version }) {
  const ch = figureChange(before, after);
  if (!ch) return null;
  return offer({ kind: 'figure', ...ch }, { run, scope: `fig:${run}`, version, source: 'figures', anchor: () => figureAnchor(ch.field) });
}
function offerAdjust({ kind, run, base, changes, label }) {
  if (!changes || !changes.length) return null;
  return offer({ kind, changes, label }, { run, base, scope: `run:${base}`, source: kind === 'gates' ? 'flow adjust' : 'adjust', anchor: null });
}
function offerLabeling({ run, key, version, field_ops: ops }) {
  const add = (ops || []).filter((o) => o.op === 'add_field').map((o) => o.field);
  const renamed = {};
  for (const o of ops || []) if (o.op === 'rename_field') renamed[o.field] = o.to;
  if (!add.length && !Object.keys(renamed).length) return null;
  return offer({ kind: 'labeling', add, renamed }, { run, scope: key || `run:${run}`, version, source: 'labeling' });
}

// ------------------------------------------------------------------ the card
function optButton(o, i) {
  const primary = o.kind === 'lab_default' && !o.same;
  return `<button type="button" class="btn small ${primary ? 'primary' : ''}" data-keep-opt="${i}" ${o.same ? 'disabled' : ''}
    title="${esc(o.detail || o.title || '')}">${esc(o.label)}</button>`;
}
function moreHtml(item, o) {
  const run = item.run;
  const title = ((BA().state.run || {}).title || '').split(' (')[0];
  if (o.mode === 'new') {
    return `<form class="kc-form" data-keep-form="new"><label class="kc-field">Workflow name<input type="text" name="name" required value="${esc(`${title}${item.card.kind === 'gates' ? ' (gates)' : ''}`)}"></label>
      <div class="kc-row"><button class="btn small primary">Save workflow</button><button type="button" class="btn small" data-keep="back">Back</button></div></form>`;
  }
  if (o.mode === 'choose') {
    const w = o.workflows || [];
    return `<form class="kc-form" data-keep-form="choose"><label class="kc-field">Workflow<select name="slug">${w.map((x) => `<option value="${esc(x.slug)}">Update “${esc(x.name)}”${x.shared ? ' (shared)' : ''}</option>`).join('')}
        <option value="">New workflow from this analysis</option></select></label>
      <label class="kc-field kc-name" ${w.length ? 'hidden' : ''}>Name<input type="text" name="name" value="${esc(title)}"></label>
      <p class="hint">${esc(o.detail || '')}</p>
      <div class="kc-row"><button class="btn small primary">Save</button><button type="button" class="btn small" data-keep="back">Back</button></div></form>`;
  }
  return '';
}
function cardHtml(item) {
  const c = item.card;
  if (K.done) {
    return `<div class="kc-head"><span class="kc-ic">${icon('check', 15)}</span><b class="grow">${esc(K.done.title)}</b>
        <button type="button" class="icon-btn small" data-keep="close" aria-label="Close">${icon('x', 15)}</button></div>
      <p class="kc-what">${esc(K.done.text)}</p>
      <div class="kc-row">${K.done.undo ? `<button type="button" class="btn small" data-keep="undo" data-eid="${esc(K.done.undo)}">${icon('rotate-ccw', 13)} Undo</button>` : ''}
        ${K.done.link ? `<a class="btn small" href="${esc(K.done.link[0])}">${esc(K.done.link[1])}</a>` : ''}</div>`;
  }
  if (c.proposal || c.refused) return proposalHtml(item);
  const o = K.more !== null ? c.options[K.more] : null;
  return `<div class="kc-head"><span class="kc-ic">${icon('save', 15)}</span><b class="grow">${esc(c.title)}</b>
      <button type="button" class="icon-btn small" data-keep="close" aria-label="Close: keep only for this analysis">${icon('x', 15)}</button></div>
    <p class="kc-what">${esc(c.what)}</p>
    ${o ? moreHtml(item, o) : `<div class="kc-opts">${c.options.map(optButton).join('')}</div>
      ${c.options.filter((x) => x.kind !== 'only' && x.detail).slice(0, 1).map((x) => `<p class="hint kc-detail">${esc(x.detail)}</p>`).join('')}`}
    ${item.timed ? '<div class="kc-timer" aria-hidden="true"><span></span></div>' : ''}`;
}
function proposalHtml(item) {
  const c = item.card;
  if (c.refused) {
    return `<div class="kc-head"><span class="kc-ic">${icon('info', 15)}</span><b class="grow">Use this next time?</b>
        <button type="button" class="icon-btn small" data-keep="close" aria-label="Close">${icon('x', 15)}</button></div>
      <p class="kc-what">“${esc(c.text)}”</p><p class="hint">${esc(c.refused)}</p>
      <div class="kc-opts">${c.here_text ? '<button type="button" class="btn small" data-keep="here">Only this analysis</button>' : ''}
        <a class="btn small" href="#/settings" data-keep="settings">Open Settings</a></div>`;
  }
  const p = c.proposal;
  return `<div class="kc-head"><span class="kc-ic">${icon('save', 15)}</span><b class="grow">${esc(p.question)}</b>
      <button type="button" class="icon-btn small" data-keep="close" aria-label="Close: nothing changes">${icon('x', 15)}</button></div>
    <p class="hint">${esc(p.detail)}${p.source === 'model' ? ' (read by the model, checked against the settings)' : ''}</p>
    <div class="kc-opts">${p.same ? '<span class="hint">Already the lab default.</span>' : '<button type="button" class="btn small primary" data-keep="make-default">Make default</button>'}
      <button type="button" class="btn small" data-keep="here">Only this analysis</button></div>`;
}

// beside the change: left of the control that made it (or of the panel it sits in when the control scrolled out of
// sight), never over the composer; docked above the composer when there is no room (and across the bottom on a phone)
function place(el, anchor) {
  el.classList.remove('kc-docked');
  el.style.left = ''; el.style.top = ''; el.style.right = ''; el.style.bottom = '';
  let a = anchor && anchor.isConnected && !anchor.closest('.keep-card') ? anchor : null;
  const comp = document.querySelector('#composer-wrap .composer-box');
  const floor = comp && comp.getBoundingClientRect().height ? comp.getBoundingClientRect().top - 10 : window.innerHeight - 8;
  const dock = () => {
    el.classList.add('kc-docked');
    if (window.innerWidth >= 720 && comp) el.style.bottom = `${Math.max(12, Math.round(window.innerHeight - floor))}px`;
  };
  if (a && !a.classList.contains('composer-box')) {
    const r0 = a.getBoundingClientRect();
    if (r0.bottom < 40 || r0.top > floor - 40) a = a.closest('.fe-insp, .adj-sheet, #label-root, .page') || null;   // out of sight
  }
  if (!a || window.innerWidth < 720) { dock(); return; }
  const r = a.getBoundingClientRect(), w = el.offsetWidth || 320, h = el.offsetHeight || 160;
  if (a.classList.contains('composer-box')) {          // the composer's proposal: just above what was typed
    el.style.left = `${Math.round(Math.max(8, Math.min(r.left + 12, window.innerWidth - w - 8)))}px`;
    el.style.top = `${Math.round(Math.max(8, r.top - h - 10))}px`;
    return;
  }
  let left = r.left - w - 14;
  if (left < 8) left = Math.min(window.innerWidth - w - 8, r.right + 14);
  if (left < 8 || r.width > window.innerWidth * 0.6) { dock(); return; }
  const y = a.classList.contains('fe-insp') ? r.top + 40 : r.top + r.height / 2 - 40;
  const top = Math.max(8, Math.min(floor - h, y));
  el.style.left = `${Math.round(left)}px`; el.style.top = `${Math.round(top)}px`;
}

function show(item, anchor, timed) {
  close(false, false);
  K.item = item; K.more = null; K.done = null; K.busy = false; K.hold = false;
  item.timed = !!timed;
  const el = document.createElement('div');
  el.className = 'keep-card';
  el.id = 'keep-card';
  el.setAttribute('role', 'dialog');
  el.setAttribute('aria-modal', 'false');
  el.setAttribute('aria-label', item.card.title || 'Use this next time?');
  document.body.append(el);
  draw();
  place(el, anchor);
  K.anchor = anchor;
  if (timed) startTimer(CLOSE_MS);
  refreshLinks();
}
function draw() {
  const el = document.querySelector('#keep-card');
  if (!el || !K.item) return;
  el.innerHTML = cardHtml(K.item);
  el.classList.toggle('kc-done', !!K.done);
  el.classList.toggle('kc-busy', !!K.busy);
  const bar = el.querySelector('.kc-timer span');
  if (bar) { bar.style.transitionDuration = '0ms'; bar.style.width = `${(K.left / CLOSE_MS) * 100}%`; }
  const nm = el.querySelector('[data-keep-form] input[name="name"]:not([hidden])');
  if (nm && K.more !== null && !nm.closest('[hidden]')) nm.focus();
}
function startTimer(ms) {
  clearTimeout(K.timer);
  K.left = ms; K.t0 = Date.now();
  K.timer = setTimeout(() => { if (!K.hold && !K.busy) timeout(); }, ms);
  const bar = document.querySelector('#keep-card .kc-timer span');
  if (bar) { bar.style.transitionDuration = '0ms'; bar.style.width = `${(ms / CLOSE_MS) * 100}%`; void bar.offsetWidth; bar.style.transitionDuration = `${ms}ms`; bar.style.width = '0%'; }
}
function pauseTimer() {
  if (!K.item || !K.item.timed || K.hold) return;
  K.hold = true; clearTimeout(K.timer);
  K.left = Math.max(3000, K.left - (Date.now() - K.t0));
  const bar = document.querySelector('#keep-card .kc-timer span');
  if (bar) { bar.style.transitionDuration = '0ms'; bar.style.width = `${(K.left / CLOSE_MS) * 100}%`; }
}
function resumeTimer() { if (!K.item || !K.item.timed || !K.hold || K.more !== null || K.done) return; K.hold = false; startTimer(K.left); }
function timeout() {
  const it = K.item;
  close(false);
  if (it) refreshLinks();
}
function close(answered = true, refresh = true) {
  clearTimeout(K.timer);
  if (answered && K.item && !K.item.answered && !K.done) { answer(K.item.id, 'only'); }
  document.querySelector('#keep-card')?.remove();
  K.item = null; K.more = null; K.done = null;
  if (refresh) refreshLinks();
}
function finish(title, text, extra = {}) {
  clearTimeout(K.timer);
  if (K.item) answer(K.item.id, extra.how || 'kept');
  K.busy = false;
  K.done = { title, text, ...extra };
  K.item.timed = false;
  draw();
  K.timer = setTimeout(() => { if (!K.hold) close(false); }, 9000);
  refreshLinks();
}

// ------------------------------------------------------------------ choices
async function choose(o) {
  const { api, toast } = BA();
  const it = K.item;
  if (o.kind === 'only') { answer(it.id, 'only'); close(false); toast('Kept for this analysis only.'); return; }
  if (o.kind === 'lab_default') {
    K.busy = true;
    try {
      const r = await api('/api/keep/default', { method: 'POST', json: { key: o.key, value: o.value, run: it.base || it.run, source: it.source } });
      afterSettingsChange();
      finish('Kept as the lab default', `${r.entry.label}: ${r.entry.new_words} (was ${r.entry.old_words}). ${o.key.startsWith('figures.') ? 'New figures' : 'New analyses'} use it; Settings shows it.`,
        { undo: r.entry.id, link: [`#/settings/${o.key.startsWith('figures.') ? 'figures' : 'analysis'}`, 'Open Settings'] });
    } catch (e) { K.busy = false; toast(String(e.message || e), true); }
    return;
  }
  if (o.kind === 'workflow' && (o.mode === 'new' || o.mode === 'choose')) { K.more = it.card.options.indexOf(o); pauseTimer(); K.hold = true; draw(); return; }
  if (o.kind === 'workflow') return saveWorkflow({ mode: o.mode, slug: o.slug, parts: o.parts, add: o.add, renamed: o.renamed });
}
async function saveWorkflow(body) {
  const { api, toast } = BA();
  const it = K.item;
  if (!it) return;
  K.busy = true; pauseTimer();
  const el = document.querySelector('#keep-card');
  if (el) el.classList.add('kc-busy');
  try {
    const r = await api('/api/keep/workflow', { method: 'POST', json: { run: it.run, source: it.source, parts: ['steps', 'figure_page'], ...body } });
    finish(body.mode === 'new' ? 'Saved as a workflow' : 'Workflow updated', r.entry.what,
      { undo: r.entry.id, link: [`#/workflows/${encodeURIComponent(r.workflow.slug)}`, 'Open the workflow'] });
  } catch (e) { K.busy = false; if (el) el.classList.remove('kc-busy'); toast(String(e.message || e), true); }
}
function afterSettingsChange() {
  if (window.BASettings && BA().state.route.view === 'settings') window.BASettings.render();
}

// the composer: "always use SEM error bars" -> a proposal (or a refusal); nothing changes until a click
function showProposal(kp, { run, key, stage } = {}) {
  const item = { id: `p${Date.now().toString(36)}`, t: Date.now(), run, scope: key, sig: 'proposal', source: 'composer', stage,
    card: { title: 'Use this next time?', proposal: kp.proposal || null, refused: kp.refused || null, text: kp.text || (kp.proposal || {}).text, here_text: kp.here_text || (kp.proposal || {}).here_text }, answered: null };
  show(item, document.querySelector('#composer-wrap .composer-box') || null, false);
}
async function proposalAction(act) {
  const { api, toast } = BA();
  const it = K.item, c = it.card, p = c.proposal;
  if (act === 'make-default') {
    K.busy = true;
    try {
      const r = await api('/api/keep/default', { method: 'POST', json: { key: p.key, value: p.value, run: it.run, source: 'composer', apply_here: !!p.figure } });
      afterSettingsChange();
      if (r.applied_here && BA().refreshRun) BA().refreshRun();
      finish('Kept as the lab default', `${r.entry.label}: ${r.entry.new_words}.${r.applied_here ? ' Applied to this analysis too (undo it in Figures).' : ' New analyses use it.'}`,
        { undo: r.entry.id, link: [`#/settings/${p.figure ? 'figures' : 'analysis'}`, 'Open Settings'] });
    } catch (e) { K.busy = false; toast(String(e.message || e), true); }
    return;
  }
  if (act === 'here') {
    try {
      if (p && p.figure && it.run) {
        await api('/api/keep/here', { method: 'POST', json: { run: it.run, key: p.key, value: p.value } });
        if (BA().refreshRun) BA().refreshRun();
        close(false); toast(`${p.label}: ${p.value_words}, for this analysis only.`);
      } else if (c.here_text && BA().sendTurn) {
        close(false); await BA().sendTurn(c.here_text, it.stage || 'results', 'change');
      } else close(false);
    } catch (e) { toast(String(e.message || e), true); }
  }
}

// ------------------------------------------------------------------ "Keep…" links
const open = (x) => !x.answered && !(K.item && K.item.id === x.id) && Date.now() - x.t < 3 * 864e5;
function pendingFor(scope, version) {
  return mem.filter((x) => open(x) && x.scope === scope && (version === undefined || version === null || x.version === version));
}
function linkFor(scope, version) {
  const it = pendingFor(scope, version).slice(-1)[0];
  return it ? `<button type="button" class="keep-link" data-keep-reopen="${esc(it.id)}" title="${esc(it.card.what || '')}">Keep…</button>` : '';
}
// rows for the analysis History: offers not answered yet, except those shown on their own turn (linkFor)
function historyRows(scopes, turnScope, turnVersions = []) {
  const items = mem.filter((x) => open(x) && scopes.includes(x.scope)
    && !(x.scope === turnScope && x.version != null && turnVersions.includes(x.version))).slice(-4).reverse();
  return items.map((x) => `<li class="hs-turn k-keep"><span class="hs-time">${esc(new Date(x.t).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false }))}</span>
    <div class="grow"><p class="hs-sum">${esc(x.card.what || 'A change')}</p><div class="hs-acts"><span class="hint">Not kept beyond this analysis yet</span>
    <button type="button" class="btn small keep-link" data-keep-reopen="${esc(x.id)}">Keep…</button></div></div></li>`).join('');
}
function refreshLinks() {
  document.dispatchEvent(new CustomEvent('keep-changed'));
}

// ------------------------------------------------------------------ events
document.addEventListener('click', (e) => {
  const re = e.target.closest('[data-keep-reopen]');
  if (re) {
    e.preventDefault(); e.stopPropagation();
    const it = mem.find((x) => x.id === re.dataset.keepReopen);
    if (it) show(it, re, false);
    return;
  }
  const card = e.target.closest('#keep-card');
  if (!card || !K.item) return;
  if (e.target.closest('a[href^="#/"]')) { setTimeout(() => close(false), 0); return; }   // "Open Settings", "Open the workflow"
  const opt = e.target.closest('[data-keep-opt]');
  if (opt && !opt.disabled) { e.preventDefault(); choose(K.item.card.options[+opt.dataset.keepOpt]); return; }
  const k = e.target.closest('[data-keep]');
  if (!k) return;
  const act = k.dataset.keep;
  if (act === 'close') { e.preventDefault(); close(false); return; }
  if (act === 'back') { e.preventDefault(); K.more = null; K.hold = false; draw(); resumeTimer(); return; }
  if (act === 'undo') {
    e.preventDefault();
    BA().api(`/api/keep/log/${encodeURIComponent(k.dataset.eid)}/undo`, { method: 'POST' })
      .then((r) => { BA().toast(`Undone: ${r.entry.undone.note}.`); afterSettingsChange(); close(false); })
      .catch((err) => BA().toast(String(err.message || err), true));
    return;
  }
  if (act === 'settings') { close(false); return; }
  if (act === 'make-default' || act === 'here') { e.preventDefault(); proposalAction(act); }
});
document.addEventListener('submit', (e) => {
  const f = e.target.closest && e.target.closest('[data-keep-form]');
  if (!f || !K.item) return;
  e.preventDefault(); e.stopPropagation();
  const o = K.item.card.options[K.more];
  const name = (f.name && f.name.value || '').trim();
  if (f.dataset.keepForm === 'new') {
    if (!name) return;
    saveWorkflow({ mode: 'new', name, parts: o.parts, add: o.add, renamed: o.renamed });
  } else {
    const slug = f.slug.value;
    if (!slug && !name) { f.name.focus(); return; }
    saveWorkflow(slug ? { mode: 'update', slug, parts: o.parts } : { mode: 'new', name, parts: o.parts });
  }
}, true);
document.addEventListener('change', (e) => {
  const f = e.target.closest && e.target.closest('[data-keep-form="choose"]');
  if (f && e.target.name === 'slug') { const n = f.querySelector('.kc-name'); if (n) n.hidden = !!e.target.value; if (!e.target.value) f.name.focus(); }
});
document.addEventListener('pointerover', (e) => { if (e.target.closest && e.target.closest('#keep-card')) pauseTimer(); });
document.addEventListener('pointerout', (e) => {
  const c = e.target.closest && e.target.closest('#keep-card');
  if (c && !(e.relatedTarget && c.contains(e.relatedTarget)) && !c.contains(document.activeElement)) resumeTimer();
});
document.addEventListener('focusin', (e) => { if (e.target.closest && e.target.closest('#keep-card')) pauseTimer(); });
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && K.item && document.querySelector('#keep-card')) {
    const inCard = e.target.closest && e.target.closest('#keep-card');
    if (inCard || !document.querySelector('.adj-sheet, #lb-menu')) close(false);
  }
});
window.addEventListener('hashchange', () => { if (K.done) close(false); });   // a finished card goes when the page changes
window.addEventListener('resize', () => { const el = document.querySelector('#keep-card'); if (el && K.anchor) place(el, K.anchor); });

window.BAKeep = { offer, afterFigureEdit, offerAdjust, offerLabeling, showProposal, linkFor, historyRows, pendingFor, close };
