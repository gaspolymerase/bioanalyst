// ⌘K (Ctrl+K): one box to go anywhere, after BioManager's global-search.js. Before anything is typed it lists the
// places (the sidebar's, each Settings page, New analysis); typing filters them at once and asks the server
// (web_search.py) for projects, analyses, experiments, samples and sheets with every word. Arrows move, Enter opens,
// Esc closes; a click outside closes too.
import { SETTINGS_PAGES } from './settings.js';

const BA = () => window.BA;
const TYPE = { project: 'Projects', analysis: 'Analyses', experiment: 'Experiments', sample: 'Samples', sheet: 'In a sheet' };
const TYPE_ICON = { project: 'folder', experiment: 'folder-open', sample: 'tag', sheet: 'file-text' };
const ORDER = ['project', 'analysis', 'experiment', 'sample', 'sheet'];

let el = null, input = null, list = null;
let results = [], flat = [], active = 0, timer = null, seq = 0, back = null;

function places() {
  const out = [{ label: 'New analysis', words: 'start run analyse', icon: 'plus', href: '#/new' }];
  document.querySelectorAll('.sidebar a[href^="#/"][id^="nav-"]').forEach((a) => {
    const label = (a.querySelector('.lbl')?.textContent || a.getAttribute('aria-label') || '').trim();
    if (label && !out.some((p) => p.href === a.getAttribute('href'))) out.push({ label, icon: a.querySelector('[data-icon]')?.dataset.icon || 'arrow-right', href: a.getAttribute('href') });
  });
  SETTINGS_PAGES.forEach(([id, name, ic]) => out.push({ label: `Settings › ${name}`, words: 'settings preferences', icon: ic, href: `#/settings/${id}` }));
  out.push({ label: 'Hide or show the sidebar', words: 'rail sidebar collapse', icon: 'panel-left-close', run: () => document.querySelector('#side-collapse')?.click() });
  return out;
}

function build() {
  const { esc, icon } = BA();
  el = document.createElement('div');
  el.className = 'ob-overlay';
  el.hidden = true;
  el.innerHTML = `<div class="ob-card" role="dialog" aria-modal="true" aria-label="Search and go">
      <div class="ob-input">${icon('search', 18)}<input type="text" class="ob-field" placeholder="${esc('Search analyses, experiments, samples, or go somewhere…')}"
        autocomplete="off" spellcheck="false" role="combobox" aria-expanded="true" aria-controls="ob-list"><kbd>esc</kbd></div>
      <div class="ob-list" id="ob-list" role="listbox"></div>
      <div class="ob-foot"><span><kbd>↑</kbd><kbd>↓</kbd> to move</span><span><kbd>↵</kbd> to open</span><span><kbd>esc</kbd> to close</span></div>
    </div>`;
  document.body.append(el);
  input = el.querySelector('.ob-field');
  list = el.querySelector('.ob-list');
  el.addEventListener('mousedown', (e) => { if (e.target === el) close(); });
  input.addEventListener('input', onInput);
  input.addEventListener('keydown', onKey);
  list.addEventListener('mousemove', (e) => { const r = e.target.closest('[data-i]'); if (r && +r.dataset.i !== active) { active = +r.dataset.i; mark(); } });
  list.addEventListener('click', (e) => { const r = e.target.closest('[data-i]'); if (r) { e.preventDefault(); pick(flat[+r.dataset.i]); } });
}

export function openOmnibox(seed = '') {
  if (!el) build();
  back = document.activeElement;
  el.hidden = false;
  input.value = seed;
  results = []; active = 0;
  render();
  input.focus();
  if (seed) fetchNow(seed);
}

function close() {
  if (!el || el.hidden) return;
  el.hidden = true;
  clearTimeout(timer); seq += 1;
  if (back && document.contains(back)) back.focus();
}

function onInput() {
  clearTimeout(timer);
  active = 0;
  const q = input.value.trim();
  if (!q) { results = []; seq += 1; render(); return; }
  render();                                         // the places that match, at once; the rest as it comes
  timer = setTimeout(() => fetchNow(q), 140);
}

async function fetchNow(q) {
  const mine = ++seq;
  try {
    const d = await BA().api(`/api/search?q=${encodeURIComponent(q)}`);
    if (mine !== seq || el.hidden) return;
    results = d.results || [];
    render();
  } catch { /* the backend is starting: the places still work */ }
}

function onKey(e) {
  if (e.key === 'Escape') { e.preventDefault(); close(); }
  else if (e.key === 'ArrowDown') { e.preventDefault(); if (flat.length) { active = (active + 1) % flat.length; mark(true); } }
  else if (e.key === 'ArrowUp') { e.preventDefault(); if (flat.length) { active = (active - 1 + flat.length) % flat.length; mark(true); } }
  else if (e.key === 'Enter') { e.preventDefault(); if (flat[active]) pick(flat[active]); }
}

function pick(row) {
  close();
  if (row.run) row.run();
  else if (row.href) BA().go(row.href);
}

function render() {
  const { esc, icon } = BA();
  const q = input.value.trim().toLowerCase();
  const words = q.split(/\s+/).filter(Boolean);
  const ps = places().filter((p) => words.every((w) => `${p.label} ${p.words || ''}`.toLowerCase().includes(w)));
  flat = [];
  let html = '';
  const row = (r, lead, sub) => {
    const i = flat.length; flat.push(r);
    return `<a href="${esc(r.href || '#')}" class="ob-row" role="option" data-i="${i}" id="ob-${i}">${lead}
      <span class="ob-text"><span class="ob-label">${esc(r.label)}</span>${sub ? `<span class="ob-sub">${esc(sub)}</span>` : ''}</span></a>`;
  };
  const group = (name) => `<div class="ob-group">${esc(name)}</div>`;
  const shown = q ? ps.slice(0, 5) : ps;
  if (shown.length) html += group(q ? 'Go to' : 'Places') + shown.map((p) => row(p, icon(p.icon, 16))).join('');
  const assayIcon = (a) => (BA().assayIcon ? BA().assayIcon(a) : 'flask-conical');
  for (const t of ORDER) {
    const rs = results.filter((r) => r.type === t);
    if (rs.length) html += group(TYPE[t]) + rs.map((r) => row(r, icon(t === 'analysis' ? assayIcon(r.assay) : TYPE_ICON[t], 16), r.sublabel)).join('');
  }
  if (!flat.length) html = `<div class="ob-empty">${q ? 'Nothing matches.' : ''}</div>`;
  if (active >= flat.length) active = Math.max(0, flat.length - 1);
  list.innerHTML = html;
  mark();
}

function mark(scroll = false) {
  list.querySelectorAll('.ob-row.on').forEach((r) => r.classList.remove('on'));
  const r = list.querySelector(`[data-i="${active}"]`);
  if (!r) { input.removeAttribute('aria-activedescendant'); return; }
  r.classList.add('on');
  input.setAttribute('aria-activedescendant', r.id);
  if (scroll) r.scrollIntoView({ block: 'nearest' });
}

document.addEventListener('keydown', (e) => {
  if ((e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'k') {
    e.preventDefault();
    if (el && !el.hidden) close(); else openOmnibox();
  }
});
