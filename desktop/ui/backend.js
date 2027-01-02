// The analysis server's state (desktop) and live updates.
// Split out of app.js (the shell): it shares the shell's state and helpers through app.js's exports.
import { $, DESKTOP, api, invoke, loadRuns, main, route, state, statusMark, toast } from './app.js';
import { connection as biomanagerConnection, markDot as biomanagerDot, openLink } from './biomanager.js';
import { esc } from './lib/dom.js';
import { loadRun } from './runpage.js';
import { updateConflictCount } from './inspector.js';
import { pageHead } from './lib/toolbar.js';   // the page toolbar: title, line, actions, one primary (P2.5)

// ------------------------------------------------------------------ backend state (desktop)
function applyBackend(info) {
  const was = state.backend.status;
  state.backend = info;
  state.api = info.url || '';
  state.token = info.token || null;
  const dot = $('#backend-dot');
  dot.className = 'dot ' + (info.status === 'ready' ? 'ready' : info.status === 'failed' ? 'failed' : 'starting');
  // on a lab server (remote.rs): say where, and poll, as a browser does (the file watcher sees this computer only)
  const where = $('#engine-where');
  if (where) { where.hidden = !info.remote; where.textContent = info.remote ? `on ${info.remote}` : ''; }
  if (info.remote && info.status === 'ready' && !state.polling) { state.polling = true; startPolling(); }
  if (info.status === 'ready' && was !== 'ready') {
    loadRuns().then(() => route()); refreshConflicts();
    biomanagerConnection(true).then(biomanagerDot).catch(() => {});      // the sidebar's BioManager dot
    takeLinks();
  }
  else if (info.status !== 'ready') {
    if (was === 'ready') toast(info.status === 'failed' ? 'The analysis backend stopped.' : 'The analysis backend is restarting…', info.status === 'failed');
    if (state.route.view !== 'settings') renderBackendWait();
  }
}
// In the app, a link to a web page (BioManager's) opens in the default browser: the window opens no window of its own
// bioanalyst:// links macOS opened the app with (src-tauri/src/links.rs): shown once the analysis server answers
async function takeLinks() {
  if (!DESKTOP || state.backend.status !== 'ready') return;
  const links = await invoke('take_links').catch(() => []);
  for (const l of links) await openLink(l);
}
function renderBackendWait() {
  const b = state.backend;
  if (b.status === 'installing') { renderSetup(b); return; }
  if (b.status === 'failed' && b.managed) {
    main().innerHTML = `<div class="page setup-page">${pageHead({ title: 'BioAnalyst could not finish setting up' })}
      <div class="error-box">${esc(b.error || 'The setup stopped.')}</div>
      <p>The first start downloads Python and the analysis tools. What was already downloaded is kept, so trying again continues from there.</p>
      <p class="row"><button class="btn primary" data-act="restart">Try again</button><button class="btn" data-act="open-log">Open log</button></p></div>`;
    return;
  }
  if (b.status === 'failed') {
    main().innerHTML = `<div class="page">${pageHead({ title: 'The analysis backend is not running' })}
      <div class="error-box">${esc(b.error || 'It exited.')}</div>
      <p>BioAnalyst runs its Python analysis server from <code>${esc(b.venv || 'project/.venv')}</code>. If that environment is missing, create it:</p>
      <pre class="log">cd project\nuv venv .venv\nuv pip install --python .venv/bin/python -e '.[dev]'</pre>
      <p class="row"><button class="btn primary" data-act="restart">Start it again</button><a class="btn" href="#/settings">Settings</a><button class="btn" data-act="open-log">Open log</button></p></div>`;
  } else {
    main().innerHTML = `<div class="page"><div class="empty"><b>Starting the analysis backend…</b>${statusMark('running')} This takes a few seconds the first time.</div></div>`;
  }
}

// first start of the installed app: Python and the analysis tools are downloaded once (src-tauri/src/setup.rs)
function renderSetup(b) {
  const p = b.setup || { step: 1, steps: 3, title: 'Preparing', downloaded: 0 };
  let el = document.getElementById('setup-progress');
  if (!el) {
    main().innerHTML = `<div class="page setup-page">${pageHead({ title: 'Setting up BioAnalyst' })}
      <p class="setup-lede">The first start downloads Python and the analysis tools, about 1 GB, and takes a few minutes. It happens once; later starts take seconds. Your data is not uploaded.</p>
      <ol id="setup-progress" class="setup-steps" aria-live="polite"></ol>
      <p class="setup-line muted" id="setup-line"></p></div>`;
    el = document.getElementById('setup-progress');
  }
  const names = ['Preparing', 'Python', 'Analysis tools'];
  el.innerHTML = names.map((n, i) => {
    const k = i + 1, st = k < p.step ? 'done' : k === p.step ? 'now' : 'todo';
    const extra = k === 3 && k === p.step && p.downloaded ? ` <span class="muted">${p.downloaded} packages downloaded</span>` : '';
    return `<li class="${st}">${st === 'now' ? '<span class="sl sl-running" aria-hidden="true"></span>' : ''}<b>${esc(k === p.step ? p.title : n)}</b>${extra}</li>`;
  }).join('');
  document.getElementById('setup-line').textContent = p.line || '';
}

// ------------------------------------------------------------------ live updates
let refreshTimer = null;
function scheduleRefresh(ids) {
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(() => {
    loadRuns();
    const r = state.route;
    if (r.view === 'run' && (!ids || ids.includes(r.id))) loadRun(r.id);
  }, 120);
}
async function refreshConflicts() {
  try { state.conflicts = await api('/api/conflicts'); updateConflictCount(); } catch { /* optional */ }
}
function startPolling() {
  // browser only: the desktop app gets events from its file watcher instead
  const tick = async () => {
    const active = state.runs.some((r) => r.status === 'running' || r.status === 'queued') ||
      (state.run && (state.run.status === 'running' || state.run.status === 'queued'));
    scheduleRefresh(null);
    setTimeout(tick, active ? 2000 : 8000);
  };
  setTimeout(tick, 2000);
}

// the page's handlers and hooks of this part, installed by app.js where they always were (same order)
function installBackend() {
  if (DESKTOP) {
    document.addEventListener('click', (e) => {
      const a = e.target.closest && e.target.closest('a[href]');
      if (!a || e.defaultPrevented || e.button !== 0) return;
      const href = a.getAttribute('href') || '';
      if (!/^https?:\/\//i.test(href) || (a.target !== '_blank' && new URL(href).origin === location.origin)) return;
      e.preventDefault();
      invoke('open_external', { url: href }).catch((err) => toast(String(err), true));
    }, true);
  }
}

export { applyBackend, installBackend, refreshConflicts, renderBackendWait, scheduleRefresh, startPolling, takeLinks };
