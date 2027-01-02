// BioManager (web_biomanager.py, biomanager.py): the lab's BioManager, where its animals, experiments and notebook
// are kept. Connect with the address the lab opens BioManager at and a token made there; pick an experiment and
// analyse it here; send the report back as a proposal that the person approves in BioManager.
//
//   #/biomanager             the connection, and the lab's experiments
//   #/biomanager/<id>        one experiment: its groups, readout and reading days; "Analyse here"
//   Settings › BioManager    the connection (settings.js draws connectionHtml)
//   Results of an analysis made from a BioManager experiment: a card with "Send to BioManager" (biomanagerCard)
// Plain ES module; app.js routes here and lends its helpers through window.BA. The token stays on this computer: the
// server keeps it (0600) and the page only ever sees its first characters.
import { icon } from './icons.js';

const BA = () => window.BA;
import { esc } from './lib/dom.js';
import { pageHead } from './lib/toolbar.js';   // the page toolbar: title, line, actions, one primary (P2.5)
const enc = encodeURIComponent;
const STATUSES = [['active', 'Active'], ['planned', 'Planned'], ['done', 'Done'], ['all', 'All']];
const SCOPE = { read: 'Read only', propose: 'Read and propose', write: 'Read and change' };
const S = { conn: null, list: null, server: '', status: 'active', q: '', project: '', exp: {}, run: new Map(),
  pending: null };   // an experiment link waiting for a connection to its BioManager: { id, server }
const where = (e) => ((e && e.folder && e.folder.path) || []);          // project › folder › …, as BioManager keeps it

export async function connection(force) {
  if (!S.conn || force) S.conn = await BA().api('/api/biomanager');
  return S.conn;
}
const day = (iso) => (iso ? new Date(`${iso}T00:00:00`).toLocaleDateString([], { day: 'numeric', month: 'short', year: 'numeric' }) : '');

// ------------------------------------------------------------------ the connection (here and in Settings)
export function connectionHtml(conn) {
  if (conn && conn.connected) {
    const who = conn.user ? (conn.user.name || conn.user.username) : '';
    return `<div class="bm-conn on">
      <span class="bm-conn-dot" aria-hidden="true"></span>
      <div class="bm-conn-text"><b>Connected to <a href="${esc(conn.url)}" target="_blank" rel="noopener">${esc(conn.url.replace(/^https?:\/\//, ''))}</a></b>
        <span class="hint">${who ? `as ${esc(who)}, ` : ''}${conn.signed_in ? `signed in there (${esc(SCOPE[conn.scope] || conn.scope || '')}; it renews itself)` : `with the token “${esc(conn.token_name || conn.token_hint)}” (${esc(SCOPE[conn.scope] || conn.scope || '')})`}${conn.scope === 'read' ? '. It can bring experiments in, but not send results back: make one that can propose.' : ''}</span></div>
      <button type="button" class="btn small" data-bm="forget">Disconnect</button></div>`;
  }
  const url = esc((conn && conn.url) || (S.pending && S.pending.server) || '');
  return `<form class="bm-form" id="bm-connect">
    <label class="bm-field"><span>BioManager address</span>
      <input name="url" type="url" inputmode="url" placeholder="http://127.0.0.1:5000, or your lab's address" required value="${url}"></label>
    <div class="bm-form-foot"><button class="btn primary" data-bm-way="signin">Sign in with BioManager</button><span class="hint" id="bm-connect-status"></span></div>
    <p class="hint">BioManager opens in your browser and asks whether BioAnalyst may read what you may see and propose results
      for you to approve. Its permission is kept on this computer, readable by you only, and renews itself; end it any time
      in BioManager (Settings › AI assistant &amp; tokens) or with Disconnect here. Your data files stay here.</p>
    <details class="bm-token-way"><summary>Paste a token instead</summary>
      <ol class="bm-steps">
        <li>In BioManager, open <b>Settings › AI assistant &amp; tokens</b> and make a token. Choose <b>Read and propose</b>. Copy it; BioManager shows it once.</li>
        <li>Paste it here.</li></ol>
      <label class="bm-field"><span>Token</span>
        <input name="token" type="password" placeholder="bmt_…" autocomplete="off" spellcheck="false"></label>
      <div class="bm-form-foot"><button class="btn" data-bm-way="token">Connect with the token</button></div>
    </details>
  </form>`;
}

// ------------------------------------------------------------------ the page: the lab's experiments
export async function renderBioManager(route) {
  const { main } = BA();
  const el = main();
  if (!el.querySelector('.bm')) el.innerHTML = '<div class="page bm"><p class="empty">Asking BioManager…</p></div>';
  let conn;
  try { conn = await connection(true); } catch (e) { el.innerHTML = `<div class="page bm"><div class="error-box">${esc(e.message)}</div></div>`; return; }
  markDot(conn);
  if (route && route.id) return renderExperiment(route.id);
  el.innerHTML = `<div class="page bm">
    ${pageHead({ title: 'BioManager', icon: 'biomanager',
      sub: 'Your lab’s experiments, as BioManager keeps them. Analyse one here: its readings, animals and groups come with it. When the report is ready, send it back for its owner to approve.' })}
    <section class="bm-card">${connectionHtml(conn)}</section>
    ${conn.connected ? `<section class="bm-card bm-list-card">
      <div class="bm-tools"><div class="seg small" role="group" aria-label="Which experiments">${STATUSES.map(([k, l]) => `<button type="button" data-bm-status="${k}" class="${S.status === k ? 'on' : ''}">${esc(l)}</button>`).join('')}</div>
        <select id="bm-project" aria-label="Which project" hidden></select>
        <input type="search" id="bm-filter" placeholder="Filter by name, readout or person" aria-label="Filter experiments" value="${esc(S.q)}">
        <button type="button" class="icon-btn" data-bm="reload" aria-label="Ask BioManager again" title="Ask BioManager again">${icon('refresh-cw', 16)}</button></div>
      <div id="bm-list" class="bm-list"><p class="hint">Reading the experiments…</p></div></section>` : ''}
  </div>`;
  if (conn.connected) loadList();
}

async function loadList() {
  const host = document.querySelector('#bm-list');
  if (!host) return;
  try {
    const r = await BA().api(`/api/biomanager/experiments?status=${enc(S.status)}`);
    S.list = r.experiments; S.server = r.server;
  } catch (e) { host.innerHTML = `<div class="error-box">${esc(e.message)}</div>`; return; }
  drawList();
}

// the project picker: the projects these experiments are kept in (BioManager 2.16 files experiments in projects)
function drawProjects() {
  const sel = document.querySelector('#bm-project');
  if (!sel || !S.list) return;
  const names = [...new Set(S.list.map((e) => where(e)[0]).filter(Boolean))].sort((a, b) => a.localeCompare(b));
  if (S.project && S.project !== '-' && !names.includes(S.project)) S.project = '';
  sel.hidden = !names.length;
  sel.innerHTML = `<option value="">All projects</option>${names.map((n) => `<option value="${esc(n)}" ${S.project === n ? 'selected' : ''}>${esc(n)}</option>`).join('')}
    <option value="-" ${S.project === '-' ? 'selected' : ''}>In no project</option>`;
}

function rowHtml(e) {
  return `<a class="bm-row" href="#/biomanager/${enc(e.id)}">
      <span class="bm-row-ic">${icon(e.readout && /tumour/i.test(e.readout) ? 'assay-survival' : 'flask-conical', 16)}</span>
      <span class="bm-row-main"><span class="bm-row-t">${esc(e.name)}</span>
        <span class="bm-row-m">${[e.readout, e.owner, e.start_date ? `from ${day(e.start_date)}` : ''].filter(Boolean).map(esc).join(' · ')}</span></span>
      <span class="bm-status s-${esc(e.status)}">${esc(e.status)}</span>
      ${e.here ? `<span class="bm-here" title="Analysed here">${icon('check', 13)} Here</span>` : '<span class="bm-here none"></span>'}
      ${icon('chevron-right', 16, 'bm-chev')}</a>`;
}

function drawList() {
  const host = document.querySelector('#bm-list');
  if (!host || !S.list) return;
  drawProjects();
  const q = S.q.trim().toLowerCase();
  const rows = S.list.filter((e) => (!q || [e.name, e.readout, e.owner, e.database, e.description, ...where(e)].join(' ').toLowerCase().includes(q))
    && (!S.project || (S.project === '-' ? !where(e).length : where(e)[0] === S.project)));
  if (!rows.length) {
    host.innerHTML = `<p class="empty">${S.list.length ? 'No experiment matches.' : `No ${S.status === 'all' ? '' : `${esc(S.status)} `}experiments you may see in BioManager.`}</p>`;
    return;
  }
  // grouped by where BioManager keeps them: each project › folder, then those in no project
  const groups = new Map();
  rows.forEach((e) => {
    const k = where(e).join(' › ');
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(e);
  });
  const keys = [...groups.keys()].sort((a, b) => (!a) - (!b) || a.localeCompare(b));
  const anyFiled = keys.some(Boolean);
  host.innerHTML = keys.map((k) => `${anyFiled ? `<div class="bm-group">${icon(k ? 'folder' : 'inbox', 14)}<span>${k ? esc(k) : 'In no project'}</span><span class="bm-group-n">${groups.get(k).length}</span></div>` : ''}
    ${groups.get(k).map(rowHtml).join('')}`).join('');
}

// ------------------------------------------------------------------ one experiment
async function renderExperiment(id) {
  const { main } = BA();
  const el = main();
  el.innerHTML = '<div class="page bm"><p class="empty">Reading the experiment from BioManager…</p></div>';
  let e;
  try { e = await BA().api(`/api/biomanager/experiments/${enc(id)}`); S.exp[id] = e; }
  catch (err) { el.innerHTML = `<div class="page bm"><p class="bm-crumb"><a href="#/biomanager">BioManager</a></p><div class="error-box">${esc(err.message)}</div></div>`; return; }
  const ro = e.readout || {};
  const facts = [
    ['Readout', ro.label ? `${esc(ro.label)}${ro.unit ? ` <span class="hint">${esc(ro.unit)}</span>` : ''}${ro.inputs && ro.inputs.length ? `<div class="hint">BioManager keeps what was measured: ${ro.inputs.map(esc).join(', ')}</div>` : ''}` : '<span class="hint">None set</span>'],
    ['Groups', e.groups.length ? `<div class="bm-chips">${e.groups.map((g) => `<span class="bm-chip">${esc(g.name)} <b>${g.n}</b></span>`).join('')}</div>` : '<span class="hint">None</span>'],
    ['Readings', e.reading_days ? `${e.reading_days} day${e.reading_days === 1 ? '' : 's'}, ${esc(day(e.dates[0]))}${e.reading_days > 1 ? ` to ${esc(day(e.dates[e.dates.length - 1]))}` : ''}` : '<span class="hint">None recorded yet</span>'],
    ...(e.measures.length ? [['Other measures', e.measures.map((m) => `${esc(m.label)}${m.unit ? ` (${esc(m.unit)})` : ''}, ${m.days} day${m.days === 1 ? '' : 's'}`).join('<br>')]] : []),
    ['Kept in', where(e).length ? `${icon('folder', 14)} ${where(e).map(esc).join(' › ')}` : '<span class="hint">No project in BioManager</span>'],
    ['In', `${esc(e.database || '')}, ${e.n_subjects} ${esc(e.noun)}`],
    ['Run by', esc(e.owner || '')],
    ['Started', esc(day(e.start_date))],
    ...(e.planned_test ? [['Planned test', esc(e.planned_test)]] : []),
  ];
  el.innerHTML = `<div class="page bm">
    ${pageHead({ title: e.name, back: { href: '#/biomanager', label: 'BioManager' },
      tools: `<span class="bm-status s-${esc(e.status)}">${esc(e.status)}</span>` })}
    ${e.description ? `<p class="bm-desc">${esc(e.description)}</p>` : ''}
    <div class="bm-grid">
      <section class="bm-card"><dl class="bm-facts">${facts.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${v}</dd>`).join('')}</dl>
        ${e.plan ? `<details class="bm-plan"><summary>Plan</summary><p>${esc(e.plan)}</p></details>` : ''}</section>
      <section class="bm-card bm-act">
        <h2>${e.here ? 'Analysed here' : 'Analyse it here'}</h2>
        <p class="hint">${e.here ? `Fetched ${esc(String(e.here.fetched_at || '').replace('T', ' ').slice(0, 16))}. Fetch again to bring in readings added since; your analyses and notes stay.`
          : `BioAnalyst makes a folder for it with the readings (as measured), the animals and their groups, and a sheet describing the experiment${where(e).length ? `, and lists it in the sidebar under ${esc(where(e).join(' › '))}, as in BioManager` : ''}. Then pick how to analyse it.`}</p>
        <div class="actions">
          ${e.here && e.here.experiment ? `<a class="btn primary" href="#/exp/${enc(e.here.experiment)}">${icon('arrow-right', 15)} Open it here</a>
            <button type="button" class="btn" data-bm-import="${enc(e.id)}">${icon('refresh-cw', 15)} Fetch again</button>`
          : `<button type="button" class="btn primary" data-bm-import="${enc(e.id)}" ${e.reading_days || e.measures.length ? '' : 'title="No readings yet: the folder will hold the animals and the sheet"'}>${icon('arrow-right', 15)} Analyse here</button>`}
          <a class="btn" href="${esc(e.url)}" target="_blank" rel="noopener">${icon('external-link', 15)} Open in BioManager</a></div>
        <p class="hint" id="bm-import-status"></p></section>
    </div></div>`;
}

async function importExperiment(id, btn) {
  const st = document.querySelector('#bm-import-status');
  btn.disabled = true;
  if (st) st.textContent = 'Fetching from BioManager…';
  try {
    const r = await BA().api(`/api/biomanager/experiments/${enc(id)}/import`, { method: 'POST' });
    const rows = Object.values(r.rows || {}).reduce((a, b) => a + b, 0);
    BA().toast(`Fetched from BioManager: ${r.files.length} files${rows ? `, ${rows} readings` : ''}.`);
    await BA().loadRuns?.();
    if (r.library_experiment) BA().go(`#/exp/${enc(r.library_experiment)}`);
    else if (st) st.innerHTML = `In <span class="mono">${esc(r.folder)}</span>.`;
  } catch (e) { if (st) st.textContent = e.message; btn.disabled = false; }
}

// ------------------------------------------------------------------ an analysis made from BioManager: send it back
export async function biomanagerCard(host, runId) {
  if (host.querySelector('.bm-run-card')) return;
  if (!S.run.has(runId)) {
    try { S.run.set(runId, await BA().api(`/api/biomanager/runs/${enc(runId)}`)); } catch { S.run.set(runId, null); }
  }
  const r = S.run.get(runId);
  if (!host.isConnected || !r || !r.linked || host.querySelector('.bm-run-card')) return;
  const el = document.createElement('section');
  el.className = 'bm-card bm-run-card';
  el.innerHTML = `<div class="bm-run-h">${icon('biomanager', 18)}<div class="grow"><b>From BioManager: <a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.name)}</a></b>
      <span class="hint">Send the report back as a new notebook page. It waits in BioManager for its owner to look at and approve; nothing there changes before.</span></div>
      ${r.sent ? '' : `<button type="button" class="btn primary" data-bm-send="${esc(runId)}" ${r.report ? '' : 'disabled title="Once the analysis has a report"'}>${icon('send', 15)} Send to BioManager</button>`}</div>
    <p class="hint bm-run-status" id="bm-send-status">${r.sent ? sentHtml(r.sent) : ''}</p>${recordsHtml(r.links)}`;
  host.prepend(el);
  linkReport(host, r.links);
}

// What became of the report sent back (biomanager.refresh_sent asks BioManager while it waits)
const sentHtml = (p) => {
  const review = p.review_url ? ` <a href="${esc(p.review_url)}" target="_blank" rel="noopener">${icon('external-link', 13)} Review it in BioManager</a>` : '';
  if (p.status === 'approved' && p.page_url) return `Approved: the report is a notebook page in BioManager. <a href="${esc(p.page_url)}" target="_blank" rel="noopener">${icon('external-link', 13)} Open the page</a>`;
  if (p.status === 'approved') return `Approved in BioManager.${review}`;
  if (p.status === 'sent_back') return `Sent back${p.reason ? `: “${esc(p.reason)}”` : ''}. Change the analysis and send it again.${review}`;
  if (['discarded', 'expired', 'superseded'].includes(p.status)) return `Proposal ${esc(p.id)} was ${esc(p.status)} in BioManager.`;
  return `Sent: proposal ${esc(p.id)}, waiting for its owner to approve it.${review}`;
};

// The experiment's records in BioManager, each linked to its page there (BioManager 3.4.1 and later)
function recordsHtml(links) {
  const animals = Object.entries((links && links.animals) || {});
  const steps = (links && links.steps) || [];
  if (!animals.length && !steps.length) return '';
  const groups = new Map();
  animals.forEach(([, a]) => { const g = a.group || 'No group'; if (!groups.has(g)) groups.set(g, []); groups.get(g).push(a); });
  const a = (url, text, title) => `<a href="${esc(url)}" target="_blank" rel="noopener"${title ? ` title="${esc(title)}"` : ''}>${esc(text)}</a>`;
  const rows = [...groups.entries()].map(([g, list]) => `<div class="bm-rec-row"><span class="bm-rec-k">${esc(g)}</span><span>${list.map((x) =>
    a(x.url, x.label, x.housing ? `In ${x.housing}` : '') + (x.housing_url ? ` <span class="hint">(${a(x.housing_url, x.housing)})</span>` : '')).join(', ')}</span></div>`);
  if (steps.length) rows.push(`<div class="bm-rec-row"><span class="bm-rec-k">Steps</span><span>${steps.map((st) => a(st.url, st.label + (st.group ? ` (${st.group})` : ''))).join('; ')}</span></div>`);
  const n = (k, one, many) => `${k} ${k === 1 ? one : many}`;
  const what = [animals.length ? n(animals.length, 'animal', 'animals') : '', steps.length ? n(steps.length, 'step', 'steps') : ''].filter(Boolean).join(', ');
  return `<details class="bm-records"><summary>In BioManager: ${what}</summary>${rows.join('')}</details>`;
}

// In the report: #40, "mouse 40" and a table's animal column link to the animal in BioManager (as the page sent
// back does, biomanager.link_animals)
const HEAD = /^(animal|animals|mouse|mice|fish|subject|subjects|animal id|mouse id|id)$/i;
const NAMED = /(^|[^\w#\/])(#|(?:[Mm]ouse|[Aa]nimal|[Ff]ish) )(\d+)\b/g;
function linkReport(host, links) {
  const animals = (links && links.animals) || {};
  if (!Object.keys(animals).length) return;
  const link = (key, text) => { const x = document.createElement('a'); x.href = animals[key].url; x.target = '_blank'; x.rel = 'noopener'; x.className = 'bm-animal'; x.textContent = text; x.title = `${animals[key].label} in BioManager`; return x; };
  host.querySelectorAll('article.report').forEach((rep) => {
    if (rep.dataset.bmLinked) return;
    rep.dataset.bmLinked = '1';
    rep.querySelectorAll('table').forEach((t) => {
      const heads = [...t.querySelectorAll('thead th, tr:first-child th')].map((th) => th.textContent.trim());
      const col = heads.findIndex((h) => HEAD.test(h));
      if (col < 0) return;
      t.querySelectorAll('tbody tr').forEach((tr) => {
        const td = tr.children[col];
        const key = td && td.textContent.trim().replace(/^#/, '');
        if (td && key in animals && !td.querySelector('a, button')) { const text = td.textContent.trim(); td.textContent = ''; td.append(link(key, text)); }
      });
    });
    const walker = document.createTreeWalker(rep, NodeFilter.SHOW_TEXT, { acceptNode: (n) => (n.parentElement.closest('a, button, code, pre, th, td') ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT) });
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    nodes.forEach((n) => {
      const text = n.nodeValue;
      NAMED.lastIndex = 0;
      if (!NAMED.test(text)) return;
      NAMED.lastIndex = 0;
      const frag = document.createDocumentFragment();
      let at = 0, m, hit = false;
      while ((m = NAMED.exec(text))) {
        if (!(m[3] in animals)) continue;
        const start = m.index + m[1].length;
        frag.append(text.slice(at, start), link(m[3], m[2] + m[3]));
        at = start + m[2].length + m[3].length; hit = true;
      }
      if (!hit) return;
      frag.append(text.slice(at));
      n.replaceWith(frag);
    });
  });
}

async function sendRun(runId, btn) {
  const st = document.querySelector('#bm-send-status');
  btn.disabled = true;
  if (st) st.textContent = 'Sending…';
  try {
    const p = await BA().api(`/api/biomanager/runs/${enc(runId)}/send`, { method: 'POST', json: {} });
    if (p.status === 'invalid') throw new Error((p.errors || []).join('; ') || 'BioManager could not use it');
    const r = S.run.get(runId); if (r) r.sent = p;
    if (st) st.innerHTML = sentHtml(p);
    btn.remove();
    BA().toast('Sent to BioManager: approve it there.');
  } catch (e) { if (st) st.textContent = e.message; btn.disabled = false; }
}

// the sidebar's dot: green while connected
export function markDot(conn) {
  const d = document.querySelector('#biomanager-dot');
  if (!d) return;
  d.hidden = !(conn && conn.connected);
  d.classList.toggle('ready', !!(conn && conn.connected));
}

// ------------------------------------------------------------------ events
async function connected(conn) {
  S.conn = conn;
  BA().toast(`Connected to BioManager as ${(conn.user && (conn.user.name || conn.user.username)) || 'you'}.`);
  markDot(conn);
  const waiting = S.pending;
  S.pending = null;
  if (waiting && (!waiting.server || sameServer(conn.url, waiting.server))) return BA().go(`#/biomanager/${enc(waiting.id)}`);
  if (BA().state.route.view === 'settings') BA().go('#/settings/biomanager'); else renderBioManager({});
}
// Sign in: BioManager's page opens in the browser; when the person allows it there, the browser comes back to this
// server (biomanager_oauth.py), and this page sees the connection (asked every 2 s, for up to ten minutes).
async function signIn(f, st, btn) {
  const { api, invoke, DESKTOP } = BA();
  const r = await api('/api/biomanager/oauth/start', { method: 'POST', json: { url: f.url.value } });
  let opened = true;
  if (DESKTOP) await invoke('open_external', { url: r.authorize_url });
  else {
    const w = window.open(r.authorize_url, '_blank');       // this page stays, and sees the connection arrive
    if (w) w.opener = null; else opened = false;
  }
  st.innerHTML = opened ? 'Allow BioAnalyst in the BioManager page that opened…'
    : `<a href="${esc(r.authorize_url)}" target="_blank" rel="noopener">Open BioManager to allow BioAnalyst</a>`;
  const until = Date.now() + 600000, mine = (S.signin = (S.signin || 0) + 1);
  while (Date.now() < until && S.signin === mine && f.isConnected) {
    await new Promise((res) => setTimeout(res, 2000));
    const c = await api('/api/biomanager').catch(() => null);
    if (c && c.connected && c.signed_in && c.checked !== (S.conn && S.conn.checked)) return connected(c);
  }
  if (f.isConnected) { st.textContent = 'No answer from BioManager yet. Sign in again when you are ready.'; btn.disabled = false; }
}
document.addEventListener('submit', async (e) => {
  if (e.target.id !== 'bm-connect') return;
  e.preventDefault();
  const f = e.target, st = f.querySelector('#bm-connect-status');
  const btn = e.submitter && e.submitter.dataset.bmWay ? e.submitter : f.querySelector('[data-bm-way="signin"]');
  const withToken = btn.dataset.bmWay === 'token';
  if (withToken && !f.token.value.trim()) { f.token.focus(); st.textContent = 'Paste the token first.'; return; }
  btn.disabled = true; st.textContent = 'Asking BioManager…';
  try {
    if (!withToken) return await signIn(f, st, btn);
    await connected(await BA().api('/api/biomanager', { method: 'PUT', json: { url: f.url.value, token: f.token.value } }));
  } catch (err) { st.textContent = err.message; btn.disabled = false; }
});
document.addEventListener('click', async (e) => {
  const t = e.target.closest && e.target.closest('[data-bm],[data-bm-status],[data-bm-import],[data-bm-send]');
  if (!t) return;
  if (t.dataset.bmStatus) {
    S.status = t.dataset.bmStatus;
    document.querySelectorAll('[data-bm-status]').forEach((b) => b.classList.toggle('on', b === t));
    return loadList();
  }
  if (t.dataset.bmImport) return importExperiment(t.dataset.bmImport, t);
  if (t.dataset.bmSend) return sendRun(t.dataset.bmSend, t);
  if (t.dataset.bm === 'reload') return loadList();
  if (t.dataset.bm === 'forget') {
    // two presses, no dialog (the desktop window has none): the first says what happens
    if (t.dataset.armed !== '1') {
      t.dataset.armed = '1'; t.textContent = 'Press again to disconnect';
      t.title = (S.conn && S.conn.signed_in) ? 'It is forgotten here. In BioManager it ends after 90 days unused, or revoke “BioAnalyst” there now. Folders already fetched stay.' : 'It stays valid in BioManager until you revoke it there; folders already fetched stay.';
      setTimeout(() => { if (t.isConnected) { t.dataset.armed = ''; t.textContent = 'Disconnect'; } }, 4000);
      return;
    }
    S.conn = await BA().api('/api/biomanager', { method: 'DELETE' });
    markDot(S.conn);
    if (BA().state.route.view === 'settings') BA().go('#/settings/biomanager'); else renderBioManager({});
  }
});
document.addEventListener('input', (e) => {
  if (e.target.id !== 'bm-filter') return;
  S.q = e.target.value;
  drawList();
});
document.addEventListener('change', (e) => {
  if (e.target.id !== 'bm-project') return;
  S.project = e.target.value;
  drawList();
});

// ------------------------------------------------------------------ bioanalyst:// links (src-tauri/src/links.rs)
// A notebook page BioAnalyst sent to BioManager links back with bioanalyst://run/<id>?experiment=<id>&server=<url>.
// Run ids are only unique on one computer, so the run opens only if it was made from that same experiment of that
// same BioManager; otherwise the link opens the experiment's folder here, or the experiment in BioManager's list.
const sameServer = (a, b) => String(a || '').replace(/\/+$/, '').toLowerCase() === String(b || '').replace(/\/+$/, '').toLowerCase();

const hostOf = (url) => String(url || '').replace(/^https?:\/\//, '').replace(/\/+$/, '');

// bioanalyst://experiment/<id>?server=<BioManager's address>: BioManager's Analyse in BioAnalyst. It opens the
// experiment's page here (Analyse here); before BioAnalyst is connected to that BioManager, the connect form, with the
// address filled in, and the experiment once connected.
async function openExperiment(id, server) {
  const conn = await connection(true).catch(() => null);
  if (!conn || !conn.connected) {
    S.pending = { id, server };
    BA().go('#/biomanager');
    return BA().toast(`Connect BioAnalyst to ${server ? `the BioManager at ${hostOf(server)}` : 'your BioManager'} once, and the experiment opens.`);
  }
  if (server && !sameServer(conn.url, server)) {
    BA().go('#/biomanager');
    return BA().toast(`That experiment is in the BioManager at ${hostOf(server)}, and BioAnalyst is connected to ${hostOf(conn.url)}. Disconnect, then connect to the other to open it.`, true);
  }
  return BA().go(`#/biomanager/${enc(id)}`);
}

export async function openLink(link) {
  let u;
  try { u = new URL(link); } catch { return BA().toast('That BioAnalyst link could not be read.', true); }
  const id = decodeURIComponent(u.pathname.replace(/^\/+/, ''));
  const exp = u.searchParams.get('experiment');
  const server = u.searchParams.get('server') || '';
  if (u.hostname === 'experiment' && id) return openExperiment(id, server);
  if (u.hostname !== 'run' || !id) return BA().toast('That BioAnalyst link names nothing this version can open.', true);
  try {
    const r = await BA().api(`/api/biomanager/runs/${enc(id)}`);
    if (!exp || (r.linked && String(r.experiment) === String(exp) && sameServer(r.server, server))) return BA().go(`#/run/${enc(id)}`);
  } catch { /* no such analysis on this computer */ }
  const elsewhere = 'That analysis was made on another computer';
  const conn = await connection(true).catch(() => null);
  if (!exp || !conn || !conn.connected || (server && !sameServer(conn.url, server))) {
    return BA().toast(`${elsewhere}${server ? `, from the BioManager at ${server.replace(/^https?:\/\//, '')}` : ''}.`, true);
  }
  const e = await BA().api(`/api/biomanager/experiments/${enc(exp)}`).catch(() => null);
  if (e && e.here && e.here.experiment) {
    BA().go(`#/exp/${enc(e.here.experiment)}`);
    return BA().toast(`${elsewhere}. This is the experiment's folder here.`);
  }
  BA().go(`#/biomanager/${enc(exp)}`);
  return BA().toast(`${elsewhere}. Analyse the experiment here to make your own.`);
}
