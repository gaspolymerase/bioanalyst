// Alerts that reach the scientist when an analysis they are not looking at needs them (status.js decides what changed).
//
//   in the app      a quiet toast stack at the top right: "<analysis> needs your answer: <what>", with Open; one toast
//                   per event, never repeated; it counts down only while the window is in front
//   the tab         "(2) BenchAnalyst" while analyses wait for an answer, and an amber dot on the favicon
//   the browser     a system notification while the tab is hidden or in the background; permission is asked once, from
//                   an in-app prompt the first time an alert would use it (never on load)
//   the desktop app requestUserAttention (the Dock icon bounces, the Windows taskbar flashes), the Dock badge, a native
//                   notification when the shell has the notification plugin, and, if chosen in Settings › Notifications,
//                   bringing the window to the front
//
// app.js calls initAttention(ctx) once and observeTree(tree) after each /api/tree read (polled in the browser, pushed by
// the desktop shell's file watcher). Settings › Notifications is notifyGroups(row).

import { alertText, diffSnapshots, freshEvents, lightHtml, needsCount, snapshot, titleFor } from './status.js';
import { ICONS, icon } from './icons.js';

// Lucide "bell" (ISC, lucide-static 0.460.0, as icons.js): the Notifications category of Settings
ICONS.bell ||= '<path d="M10.268 21a2 2 0 0 0 3.464 0" /> <path d="M3.262 15.326A1 1 0 0 0 4 17h16a1 1 0 0 0 .74-1.673C19.41 13.956 18 12.499 18 8A6 6 0 0 0 6 8c0 4.499-1.411 5.956-2.738 7.326" />';

const TAURI = typeof window !== 'undefined' ? window.__TAURI__ : null;
const DESKTOP = !!(TAURI && TAURI.core);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const store = {
  get(k, d) { try { const v = localStorage.getItem(`ba.${k}`); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem(`ba.${k}`, JSON.stringify(v)); } catch { /* private mode */ } },
};

export const MODES = [['off', 'Off'], ['notify', 'Notify'], ['front', 'Notify and bring to front']];
export function notifyMode() {
  const m = store.get('notify.mode', 'notify');
  if (m === 'front' && !DESKTOP) return 'notify';            // a browser tab cannot raise its window
  return MODES.some(([k]) => k === m) ? m : 'notify';
}

const A = {
  ctx: null,             // {route(), go(hash), hrefOf(row), appName}
  prev: null,            // the last snapshot of the tree
  given: new Set(),      // alert ids already given (also kept for this tab's session)
  rows: {},              // analysis key -> its tree row, for Open and for "is it on screen"
  toasts: [],            // [{id, key, kind, el, left}]
  count: -1,             // analyses waiting for an answer (the title, the favicon, the Dock badge)
  pendingOpen: null,     // {href, t}: a native notification was shown; the window coming forward opens it
};
const LIFE = { input: 30000, finished: 10000, error: 20000, stopped: 12000, ask: Infinity };
const MAX_TOASTS = 4;

// ------------------------------------------------------------------ start
export function initAttention(ctx) {
  A.ctx = ctx;
  try { for (const id of JSON.parse(sessionStorage.getItem('ba.alerts.given') || '[]')) A.given.add(id); } catch { /* none */ }
  if (!document.querySelector('#al-stack')) {
    const s = document.createElement('div');
    s.id = 'al-stack'; s.className = 'al-stack';
    s.setAttribute('role', 'region'); s.setAttribute('aria-label', 'Alerts'); s.setAttribute('aria-live', 'polite');
    document.body.appendChild(s);
  }
  setInterval(tick, 500);
  window.addEventListener('hashchange', () => { A.pendingOpen = null; dropViewed(); });
  window.addEventListener('focus', () => {
    // a native notification cannot tell the page it was clicked (the desktop plugin reports no clicks); clicking it
    // brings BenchAnalyst forward, so the window gaining focus soon after opens the analysis it named
    const p = A.pendingOpen;
    A.pendingOpen = null;
    if (p && Date.now() - p.t < 120000 && location.hash !== p.href) A.ctx.go(p.href);
  });
}

// ------------------------------------------------------------------ each read of /api/tree
export function observeTree(tree) {
  if (!tree || !A.ctx) return;
  const next = snapshot(tree);
  A.rows = {};
  for (const p of [{ analyses: tree.inbox || [] }, ...(tree.projects || [])]) for (const a of p.analyses || []) A.rows[a.key] = a;
  const events = freshEvents(diffSnapshots(A.prev, next), A.given);
  A.prev = next;
  if (events.length) { try { sessionStorage.setItem('ba.alerts.given', JSON.stringify([...A.given].slice(-400))); } catch { /* none */ } }
  setCount(needsCount(tree));
  // a toast about a question that was answered (here, in another tab, by the timeout) has nothing left to say
  for (const t of [...A.toasts]) {
    const r = next.rows[t.key];
    if (t.kind === 'input' && r && (r.status !== 'waiting' || `${r.latest}` !== t.latest)) dropToast(t);
  }
  dropViewed();
  for (const ev of events) deliver(ev);
}

function viewing(row) {
  const r = A.ctx.route();
  if (!row) return false;
  if (r.view === 'run') return (row.runs || []).includes(r.id) || row.latest === r.id;
  if (r.view === 'exp') return row.key === `exp:${r.id}`;
  return false;
}
const away = () => document.hidden || !document.hasFocus();
const hrefOf = (ev) => A.ctx.hrefOf(A.rows[ev.key] || { latest: ev.latest });

function deliver(ev) {
  const mode = notifyMode();
  if (mode === 'off') return;
  if (!viewing(A.rows[ev.key] || ev)) showToast(ev);
  // in front: the page (this analysis) or the toast (another one) is enough; in the background, the system's turn
  if (!away()) return;
  if (DESKTOP) {
    const shown = nativeNotify(ev);
    if (shown) A.pendingOpen = { href: hrefOf(ev), t: Date.now() };
    invoke('request_attention', { critical: false });
    if (mode === 'front' && ev.kind === 'input') invoke('bring_to_front');
  } else browserNotify(ev);
}

// ------------------------------------------------------------------ the toast stack
function stack() { return document.querySelector('#al-stack'); }

function showToast(ev) {
  const s = stack();
  if (!s) return;
  const words = alertText(ev);
  const light = { input: 'input', finished: 'done', error: 'error', stopped: 'stopped' }[ev.kind];
  const el = document.createElement('div');
  el.className = `al-item al-${ev.kind}`;
  el.dataset.alert = ev.id;
  el.setAttribute('role', 'status');
  el.innerHTML = `${lightHtml(light, { decorative: true })}
    <div class="al-text"><b>${esc(words.lead)}</b>${esc(words.rest)}</div>
    <div class="al-acts"><button type="button" class="btn small ${ev.kind === 'input' ? 'primary' : ''}" data-al-open>Open</button>
      <button type="button" class="icon-btn small" data-al-close aria-label="Dismiss">${icon('x', 15)}</button></div>`;
  const t = { id: ev.id, key: ev.key, latest: `${ev.latest}`, kind: ev.kind, el, left: LIFE[ev.kind] || 12000, href: hrefOf(ev) };
  A.toasts.unshift(t);
  s.prepend(el);
  while (A.toasts.length > MAX_TOASTS) {
    const old = [...A.toasts].reverse().find((x) => x.kind !== 'input' && x.kind !== 'ask') || A.toasts[A.toasts.length - 1];
    dropToast(old, true);
  }
  maybeAskPermission();
}

function dropToast(t, now = false) {
  A.toasts = A.toasts.filter((x) => x !== t);
  if (!t.el.isConnected) return;
  if (now || matchMedia('(prefers-reduced-motion: reduce)').matches) { t.el.remove(); return; }
  t.el.classList.add('leaving');
  setTimeout(() => t.el.remove(), 180);
}
function dropViewed() {
  for (const t of [...A.toasts]) if (t.key && viewing(A.rows[t.key])) dropToast(t);
}

// toasts count down only while someone can read them: the window in front, the pointer not on them
function tick() {
  if (document.hidden || !document.hasFocus()) return;
  const s = stack();
  if (s && s.matches(':hover, :focus-within')) return;
  for (const t of [...A.toasts]) {
    if (t.left === Infinity) continue;
    t.left -= 500;
    if (t.left <= 0) dropToast(t);
  }
}

document.addEventListener('click', (e) => {
  const item = e.target.closest && e.target.closest('.al-item');
  if (!item) return;
  const t = A.toasts.find((x) => x.el === item);
  if (e.target.closest('[data-al-open]') && t) { dropToast(t, true); A.ctx.go(t.href); return; }
  if (e.target.closest('[data-al-close]') && t) { dropToast(t); if (t.kind === 'ask') store.set('notify.asked', true); return; }
  const allow = e.target.closest('[data-al-allow]');
  if (allow && t) {
    store.set('notify.asked', true);
    dropToast(t);
    try { Notification.requestPermission(); } catch { /* old browsers */ }
  }
});

// ------------------------------------------------------------------ the title, the favicon, the Dock badge
function setCount(n) {
  if (n === A.count) return;
  A.count = n;
  document.title = titleFor(n, (A.ctx && A.ctx.appName) || 'BioManager Analyst');
  setFavicon(n > 0);
  if (DESKTOP) invoke('set_attention_badge', { count: n });
}

let baseIcon = null, alertIcon = null;
async function setFavicon(on) {
  const link = document.querySelector('link[rel="icon"]');
  if (!link) return;
  if (baseIcon === null) baseIcon = link.getAttribute('href');
  if (!on) { if (link.getAttribute('href') !== baseIcon) link.setAttribute('href', baseIcon); return; }
  if (!alertIcon) {
    try {
      // the mark with an amber dot at its corner, in this theme's --sig-warn, ringed so it reads on any tab bar
      const warn = getComputedStyle(document.documentElement).getPropertyValue('--sig-warn').trim() || '#A15C07';
      const svg = await (await fetch(baseIcon)).text();
      alertIcon = `data:image/svg+xml,${encodeURIComponent(svg.replace(/<\/svg>\s*$/, `<circle cx="25" cy="7" r="6.2" fill="${warn}" stroke="#FFFFFF" stroke-width="2"/></svg>`))}`;
    } catch { return; }
  }
  if (A.count > 0) link.setAttribute('href', alertIcon);
}

// ------------------------------------------------------------------ system notifications
async function invoke(cmd, args) {
  // the shell's commands (src-tauri/src/attention.rs); an older shell without them changes nothing
  try { return await TAURI.core.invoke(cmd, args); } catch { return null; }
}

// desktop: the official notification plugin, when the shell registers it (window.__TAURI__.notification)
function nativeNotify(ev) {
  const N = TAURI && TAURI.notification;
  if (!N || typeof N.sendNotification !== 'function') return false;
  const w = alertText(ev);
  (async () => {
    try {
      let ok = await N.isPermissionGranted();
      if (!ok) ok = (await N.requestPermission()) === 'granted';
      if (ok) N.sendNotification({ title: w.title, body: w.body });
    } catch { /* the shell refused: the toast and the Dock bounce remain */ }
  })();
  return true;
}

// browser: a Notification while the tab is hidden or behind another window; clicking it brings the tab forward on that
// analysis
function browserNotify(ev) {
  if (typeof Notification === 'undefined' || Notification.permission !== 'granted') return;
  const w = alertText(ev);
  try {
    const n = new Notification(w.title, { body: w.body, tag: ev.id, icon: baseIcon || 'brand/benchanalyst-mark.svg' });
    const href = hrefOf(ev);
    n.onclick = () => { try { window.focus(); } catch { /* */ } A.ctx.go(href); n.close(); };
  } catch { /* some browsers allow notifications only from a service worker */ }
}

// the in-app prompt, once, the first time an alert would fire: never a permission dialog on load
function maybeAskPermission() {
  if (DESKTOP || typeof Notification === 'undefined' || Notification.permission !== 'default' || store.get('notify.asked', false)) return;
  if (A.toasts.some((t) => t.kind === 'ask')) return;
  const s = stack();
  const el = document.createElement('div');
  el.className = 'al-item al-ask';
  el.setAttribute('role', 'status');
  el.innerHTML = `<span class="al-bell" aria-hidden="true">${icon('bell', 15)}</span>
    <div class="al-text">Also show a system notification when an analysis needs you while this tab is in the background?</div>
    <div class="al-acts al-acts-wide"><button type="button" class="btn small primary" data-al-allow>Allow notifications</button>
      <button type="button" class="btn small" data-al-close>Not now</button></div>`;
  const t = { id: 'ask', key: null, kind: 'ask', el, left: Infinity, href: '' };
  A.toasts.push(t);
  s.append(el);
}

// ------------------------------------------------------------------ Settings › Notifications
function systemState() {
  if (DESKTOP) {
    const N = TAURI && TAURI.notification;
    return N ? { text: 'Native notifications, as macOS or Windows allows them', btn: '' }
      : { text: 'The Dock icon bounces (the taskbar flashes on Windows); native notifications need the notification plugin in this build', btn: '' };
  }
  if (typeof Notification === 'undefined') return { text: 'This browser shows no system notifications', btn: '' };
  if (Notification.permission === 'granted') return { text: 'Allowed', btn: '' };
  if (Notification.permission === 'denied') return { text: 'Blocked in this browser’s site settings', btn: '' };
  return { text: 'Not asked yet', btn: '<button type="button" class="btn small" data-notify-allow>Allow</button>' };
}

export function notifyGroups(row) {
  const mode = notifyMode();
  const seg = `<div class="seg small" role="radiogroup" aria-label="When an analysis needs you">${MODES.map(([k, l]) => {
    const off = k === 'front' && !DESKTOP;
    return `<button type="button" role="radio" aria-checked="${k === mode}" data-notify-mode="${k}" class="${k === mode ? 'on' : ''}"${off ? ' disabled title="In the desktop app only: a browser tab cannot raise its window"' : ''}>${l}</button>`;
  }).join('')}</div>`;
  const sys = systemState();
  const rows = [
    row({ key: 'notify.mode', label: 'When an analysis needs you', search: 'notifications alerts bring to front raise window focus dock bounce badge toast',
      help: 'Also when one finishes or stops with an error. The lights in the sidebar and the count in the title stay on in every mode.', value: seg }),
    row({ key: 'notify.system', label: 'System notifications', search: 'notifications permission system browser native',
      help: DESKTOP ? 'When BioManager Analyst is not the window in front.' : 'When this tab is hidden or behind another window.', value: `<span class="st-text" id="notify-sys">${esc(sys.text)}</span>${sys.btn}` }),
    row({ key: 'notify.try', label: 'Try it', search: 'notifications test try',
      help: 'Sends a sample alert in 5 seconds: switch to another window to see what reaches you there.', value: '<button type="button" class="btn small" data-notify-try>Send a sample alert</button>' }),
  ];
  const extra = `<dl class="al-modes">
    <dt>Off</dt><dd>Nothing pops up. The lights and the count in the title still show what needs you.</dd>
    <dt>Notify</dt><dd>A quiet alert at the top right of the app. When BioManager Analyst is in the background, a system notification${DESKTOP ? ' and a bounce of its Dock icon (a flash of its taskbar button on Windows)' : ''}. The default.</dd>
    <dt>Notify and bring to front</dt><dd>${DESKTOP ? 'As Notify, and when an analysis needs your answer the BioManager Analyst window comes to the front. It takes the focus from whatever you are typing in another app; it does not switch analyses for you.' : 'In the desktop app only.'}</dd></dl>`;
  return [{ group: 'Alerts', rows, extra }];
}

function paintModes(mode) {
  document.querySelectorAll('[data-notify-mode]').forEach((b) => {
    const on = b.dataset.notifyMode === mode;
    b.classList.toggle('on', on);
    b.setAttribute('aria-checked', String(on));
  });
}

document.addEventListener('click', async (e) => {
  const m = e.target.closest && e.target.closest('[data-notify-mode]');
  if (m && !m.disabled) { store.set('notify.mode', m.dataset.notifyMode); paintModes(notifyMode()); return; }
  if (e.target.closest && e.target.closest('[data-notify-allow]')) {
    store.set('notify.asked', true);
    try { await Notification.requestPermission(); } catch { /* */ }
    const el = document.querySelector('#notify-sys');
    if (el) { const s = systemState(); el.textContent = s.text; el.nextElementSibling?.remove(); }
    return;
  }
  const tr = e.target.closest && e.target.closest('[data-notify-try]');
  if (tr) {
    tr.disabled = true; tr.textContent = 'Sending in 5 s…';
    setTimeout(() => {
      tr.disabled = false; tr.textContent = 'Send a sample alert';
      deliver({ kind: 'input', id: `try-${Date.now()}`, key: '__try__', latest: '', runs: [], name: 'Sample analysis',
        needs: { kind: 'labels', title: 'Check the cell-type labels' } });
    }, 5000);
  }
});
