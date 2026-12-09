// The "Analysis environment" card, on the experiment page and in a run's Raw data stage. Collapsed it is one line
// (Python, the assay's main package, how many packages, the lock); expanded it lists every package with its version:
// the key analysis packages first, the rest in a searchable list, the approved extension packages apart. For a run
// that recorded its environment (environment.json) it shows that record and says whether it differs from now.
//
// Source: GET /api/environment when it lists the packages, else GET /api/environment/packages (web_envcard.py); a
// run's record: GET /api/runs/{id}/environment/packages.
//
//   mountEnvCard(el, { api, esc, run?, assay?, heading? })
import { icon } from './icons.js';

const MAIN = { scrna: 'scanpy', flow: 'flowio', elisa: 'scipy', platereader: 'scipy', qpcr: 'scipy', multiplex: 'scipy',
  survival: 'statsmodels', bulkrna: 'statsmodels', proteomics: 'statsmodels', ihc: 'scikit-image', if: 'scikit-image',
  ihc3d: 'scikit-image', westernblot: 'scikit-image', gel: 'scikit-image', calcium: 'scikit-image' };
const TTL = 60_000;
const cache = { now: null, at: 0 };
const open = new Set();        // cards the scientist expanded (by key), kept across re-renders
const norm = (s) => String(s || '').toLowerCase().replace(/[-_.]+/g, '-');

function shape(e) {
  const pk = (e.packages || []).map((p) => ({ name: p.name, version: p.version, key: !!p.key }));
  return {
    python: typeof e.python === 'string' ? e.python : (e.python || {}).version,
    benchanalyst: typeof e.benchanalyst === 'string' ? e.benchanalyst : (e.benchanalyst || {}).version,
    commit: e.commit || (e.benchanalyst || {}).commit || null,
    lock: e.lock_hash || (e.lock || {}).sha256 || null,
    packages: pk, n: e.n_packages || pk.length || e.n_installed || 0,
    extensions: (e.extensions || []).map((x) => (typeof x === 'string' ? { name: x } : x)),
  };
}
async function current(api) {
  if (cache.now && Date.now() - cache.at < TTL) return cache.now;
  let e = null;
  try { e = await api('/api/environment'); } catch { e = null; }
  if (!e || !Array.isArray(e.packages)) e = await api('/api/environment/packages');
  cache.now = shape(e); cache.at = Date.now();
  return cache.now;
}

function mainPackage(env, assay) {
  const want = norm(MAIN[assay] || 'scanpy');
  return env.packages.find((p) => norm(p.name) === want) || env.packages.find((p) => p.key) || null;
}

function summary(env, assay, esc) {
  const m = mainPackage(env, assay);
  const py = env.python ? String(env.python).split('.').slice(0, 2).join('.') : null;
  const bits = [py ? `Python ${esc(py)}` : null, m ? `${esc(m.name)} ${esc(m.version)}` : null,
    `${env.n.toLocaleString()} packages`, env.lock ? `<span class="mono">lock ${esc(env.lock.slice(0, 6))}</span>` : 'no lock'];
  return bits.filter(Boolean).map((b) => `<span>${b}</span>`).join('<span class="envc-dot" aria-hidden="true">·</span>');
}

function diffHtml(r, esc) {
  if (!r || !r.recorded) return '';
  if (r.same) return `<p class="envc-state ok">${icon('circle-check', 15)}<span>This analysis ran in this environment, the same as now.</span></p>`;
  const d = r.differs || {};
  const items = [];
  if (d.python) items.push(`Python ${esc(d.python[0])} → ${esc(d.python[1])}`);
  if (d.benchanalyst) items.push(`BioManager Analyst ${esc(d.benchanalyst[0])} → ${esc(d.benchanalyst[1])}`);
  for (const c of d.changed || []) items.push(`${esc(c.name)} ${esc(c.then)} → ${esc(c.now)}`);
  if ((d.added || []).length) items.push(`${d.added.length} added now`);
  if ((d.removed || []).length) items.push(`${d.removed.length} no longer installed`);
  if (d.lock && !items.length) items.push('another lock file');
  const warn = r.check && r.check.level && !['same', 'info'].includes(r.check.level);
  const shown = items.slice(0, 4).join(', ') + (items.length > 4 ? `, and ${items.length - 4} more` : '');
  return `<p class="envc-state ${warn ? 'warn' : 'info'}">${icon(warn ? 'circle-alert' : 'info', 15)}<span>This analysis ran in an
    environment that differs from now: ${shown}.${warn && r.check.message ? ` ${esc(r.check.message)}` : ''}</span></p>`;
}

function listHtml(rows, esc) {
  return rows.map((p) => `<li data-pkg="${esc(norm(p.name))}"><span>${esc(p.name)}</span><span class="tnum">${esc(p.version)}</span></li>`).join('');
}

function bodyHtml(env, r, esc, key) {
  const keyRows = env.packages.filter((p) => p.key);
  const rest = env.packages.filter((p) => !p.key);
  const ext = env.extensions;
  return `${diffHtml(r, esc)}
    <h3 class="envc-h">Key analysis packages</h3>
    <ul class="envc-key">${listHtml(keyRows, esc) || '<li class="hint">None of the key packages is installed.</li>'}</ul>
    <h3 class="envc-h">All packages <span class="hint tnum">${rest.length.toLocaleString()}</span></h3>
    <label class="envc-search">${icon('search', 14)}<input type="search" placeholder="Search packages" aria-label="Search packages" data-envc-q="${esc(key)}"></label>
    <ul class="envc-all" data-envc-list="${esc(key)}">${listHtml(rest, esc)}</ul>
    <p class="hint envc-none" data-envc-none="${esc(key)}" hidden>No package matches.</p>
    <h3 class="envc-h">Approved extension packages</h3>
    ${ext.length ? `<ul class="envc-key">${ext.map((x) => `<li><span>${esc(x.name)}</span><span class="tnum">${esc(x.version || '')}</span></li>`).join('')}</ul>`
    : '<p class="hint">None approved. Packages a step asks for are listed here once you approve them.</p>'}
    <p class="hint envc-foot">${env.python ? `Python ${esc(env.python)}. ` : ''}${env.benchanalyst ? `BioManager Analyst ${esc(env.benchanalyst)}${env.commit ? `, commit <span class="mono">${esc(env.commit.slice(0, 12))}</span>` : ''}. ` : ''}${env.lock ? `Lock <span class="mono" title="${esc(env.lock)}">${esc(env.lock.slice(0, 16))}…</span>` : 'No lock file was found.'}</p>`;
}

export async function mountEnvCard(el, { api, esc, run = null, assay = null, heading = 'Analysis environment' }) {
  if (!el) return;
  const key = run ? `run:${run}` : 'now';
  el.classList.add('envc');
  el.innerHTML = `<div class="envc-line"><span class="envc-title">${icon('package', 16)}${esc(heading)}</span><span class="envc-sum hint">Reading the installed packages…</span></div>`;
  let env, rec = null;
  try {
    if (run) {
      rec = await api(`/api/runs/${encodeURIComponent(run)}/environment/packages`);
      env = rec.recorded ? shape(rec) : shape(rec.now);
    } else {
      env = await current(api);
    }
  } catch (e) {
    if (el.isConnected) el.innerHTML = `<div class="envc-line"><span class="envc-title">${icon('package', 16)}${esc(heading)}</span><span class="envc-sum hint">Could not read it: ${esc(e.message)}</span></div>`;
    return;
  }
  if (!el.isConnected) return;
  const isOpen = open.has(key);
  const id = `envc-${key.replace(/[^a-z0-9]/gi, '')}`;
  const note = run ? (rec && rec.recorded ? '' : '<p class="hint">This analysis has not recorded its environment yet (it records it when it ends); this is the environment it runs in now.</p>') : '';
  el.innerHTML = `<button type="button" class="envc-line" aria-expanded="${isOpen}" aria-controls="${id}" data-envc-toggle="${esc(key)}">
      <span class="envc-title">${icon('package', 16)}${esc(heading)}</span>
      <span class="envc-sum" title="${esc(`Python ${env.python || '?'}, ${env.n} packages${env.lock ? `, lock ${env.lock.slice(0, 12)}` : ''}`)}">${summary(env, assay, esc)}</span>
      <span class="envc-chev">${icon(isOpen ? 'chevron-up' : 'chevron-down', 15)}</span></button>
    <div class="envc-body" id="${id}" ${isOpen ? '' : 'hidden'}>${note}${bodyHtml(env, rec, esc, key)}</div>`;
}

document.addEventListener('click', (e) => {
  const b = e.target.closest('[data-envc-toggle]');
  if (!b) return;
  const key = b.dataset.envcToggle, body = document.getElementById(b.getAttribute('aria-controls'));
  const on = b.getAttribute('aria-expanded') !== 'true';
  b.setAttribute('aria-expanded', String(on));
  if (body) body.hidden = !on;
  b.querySelector('.envc-chev').innerHTML = icon(on ? 'chevron-up' : 'chevron-down', 15);
  if (on) open.add(key); else open.delete(key);
});
document.addEventListener('input', (e) => {
  const k = e.target.dataset && e.target.dataset.envcQ;
  if (k === undefined) return;
  const q = e.target.value.trim().toLowerCase();
  const ul = document.querySelector(`[data-envc-list="${CSS.escape(k)}"]`);
  if (!ul) return;
  let n = 0;
  ul.querySelectorAll('li').forEach((li) => { const hit = !q || li.textContent.toLowerCase().includes(q); li.hidden = !hit; n += hit; });
  const none = document.querySelector(`[data-envc-none="${CSS.escape(k)}"]`);
  if (none) none.hidden = n > 0;
});
