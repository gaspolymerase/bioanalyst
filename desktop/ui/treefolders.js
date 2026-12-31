// Folders in the sidebar tree: the Inbox and each project hold folders the scientist makes, with one level of
// subfolders. A folder is a name in the project index (benchanalyst/projects.py), never a directory: run folders are
// provenance and stay where they are.
//
//   new folder     the folder button on a group header, "New subfolder…" in a folder's ⋯ menu, "New folder…" in an
//                  analysis's ⋯ menu (the analysis goes into it)
//   rename/delete  a folder's ⋯ menu; deleting moves its analyses to its parent (never deletes them) and its
//                  subfolders up a level; it goes at once, with Undo in the toast (sent when the toast leaves)
//   move           drag an analysis onto a folder, or "Move to folder…" in its ⋯ menu (the keyboard way)
//   counts         each folder shows how many analyses it holds and, amber, how many of them need an answer
//                  (subfolders included); a closed folder shows the breathing light of work inside it
//
// app.js draws the tree (groupInner for a group's folders and rows, rowMenuButton on each row, folderAddButton on
// each group header) and calls bindTreeFolders({api, loadRuns, toast, renderTree, tree}) once.

import { groupBadge } from './status.js';
import { icon } from './icons.js';

const T = { ctx: null, dragKey: null, pop: null, anchor: null, gone: new Set() };
import { esc } from './lib/dom.js';
import { removeLater } from './lib/toast.js';
const OPEN_KEY = 'ba.tree.folders.open';
function openState() { try { return JSON.parse(localStorage.getItem(OPEN_KEY) || '{}') || {}; } catch { return {}; } }
function setOpen(id, v) { const s = openState(); s[id] = v; try { localStorage.setItem(OPEN_KEY, JSON.stringify(s)); } catch { /* private mode */ } }
const pid = (gid) => (gid === '_inbox' ? null : gid);
// the page's listeners (none under node, where tests/js runs the nesting)
const on = (type, fn, capture = false) => { if (typeof document !== 'undefined') document.addEventListener(type, fn, capture); };

// ------------------------------------------------------------------ the nesting (no DOM)
// a group's analyses and folders -> {folders: top-level folders with their children and analyses, root: analyses in
// no folder}; each folder gets `all` (its analyses and its subfolders'), `count` and `needs` (how many wait for an answer)
export function folderTree(list, folders, gone = T.gone) {
  // a folder being deleted (its Undo still showing) is drawn as it will be: gone, its analyses with its parent and
  // its subfolders a level up, as the server does when the delete is sent
  const parentOf = Object.fromEntries((folders || []).map((f) => [f.id, f.parent || null]));
  const up = (id) => { let p = id; while (p && gone.has(p)) p = parentOf[p]; return p || null; };
  folders = (folders || []).filter((f) => !gone.has(f.id)).map((f) => (f.parent && gone.has(f.parent) ? { ...f, parent: up(f.parent) } : f));
  list = gone.size ? (list || []).map((a) => (a.folder && gone.has(a.folder) ? { ...a, folder: up(a.folder) } : a)) : list;
  const byId = {};
  for (const f of folders) byId[f.id] = { ...f, children: [], analyses: [] };
  const top = [];
  for (const f of Object.values(byId)) (f.parent && byId[f.parent] ? byId[f.parent].children : top).push(f);
  const root = [];
  for (const a of list || []) (a.folder && byId[a.folder] ? byId[a.folder].analyses : root).push(a);
  const all = (f) => [...f.analyses, ...f.children.flatMap(all)];
  for (const f of Object.values(byId)) {
    f.all = all(f);
    f.count = f.all.length;
    f.needs = f.all.filter((a) => a.status === 'waiting').length;
  }
  return { folders: top, root };
}

// ------------------------------------------------------------------ markup
// a group's list: its folders (each with its subfolders and analyses), then the analyses in no folder. `rows(list)`
// is app.js's row drawing (it applies the search filter, so a folder with no match is left out while searching).
export function groupInner(gid, list, folders, rows, { filtering = false } = {}) {
  const { folders: top, root } = folderTree(list, folders);
  const st = openState();
  const draw = (f, depth) => {
    const inner = [...f.children.map((c) => draw(c, depth + 1)), rows(f.analyses)].join('');
    if (filtering && !inner.includes('an-row')) return '';
    const open = filtering || st[f.id] !== false;
    return `<li class="tf-folder${depth ? ' tf-sub' : ''}" data-folder="${esc(f.id)}" data-drop-folder="${esc(f.id)}" data-group="${esc(gid)}">
      <div class="tf-row"><button type="button" class="chev" data-ftoggle="${esc(f.id)}" aria-expanded="${open}" aria-label="${open ? 'Collapse' : 'Expand'} the folder ${esc(f.name)}">${icon(open ? 'chevron-down' : 'chevron-right', 15)}</button>
        ${icon(open ? 'folder-open' : 'folder', 15)}<span class="tf-name" title="${esc(f.name)}">${esc(f.name)}</span>${groupBadge(f.all, open)}<span class="pcount" aria-label="${f.count} ${f.count === 1 ? 'analysis' : 'analyses'}">${f.count}</span>
        <button type="button" class="icon-btn small tf-menu-btn" data-fmenu="${esc(f.id)}" aria-haspopup="menu" aria-expanded="false" aria-label="Folder actions: ${esc(f.name)}" title="Folder actions">${icon('ellipsis', 15)}</button></div>
      ${open ? `<ul class="an-list tf-list">${inner || '<li class="side-empty tf-empty">Empty. Drag an analysis here.</li>'}</ul>` : ''}</li>`;
  };
  return top.map((f) => draw(f, 0)).join('') + rows(root);
}

// the folder button on a group header (the Inbox, a project)
export function folderAddButton(gid, name) {
  return `<button type="button" class="icon-btn small tf-add" data-new-folder="${esc(gid)}" aria-label="New folder in ${esc(name)}" title="New folder">${icon('folder-plus', 15)}</button>`;
}

// the ⋯ button of an analysis row: Move to folder…, New folder…
export function rowMenuButton(a) {
  return `<button type="button" class="icon-btn small an-menu" data-amenu="${esc(a.key)}" aria-haspopup="menu" aria-expanded="false" aria-label="Actions: ${esc(a.name)}" title="Move to folder, new folder">${icon('ellipsis', 15)}</button>`;
}

// ------------------------------------------------------------------ the tree as data
function groups() {
  const t = T.ctx.tree() || { inbox: [], projects: [] };
  return [{ id: '_inbox', name: 'Inbox', analyses: t.inbox || [], folders: t.inbox_folders || [] },
    ...(t.projects || []).map((p) => ({ id: p.id, name: p.name, analyses: p.analyses || [], folders: p.folders || [] }))];
}
function findAnalysis(key) {
  for (const g of groups()) { const a = g.analyses.find((x) => x.key === key); if (a) return { a, g }; }
  return null;
}
function findFolder(id) {
  for (const g of groups()) { const f = g.folders.find((x) => x.id === id); if (f) return { f, g }; }
  return null;
}

// ------------------------------------------------------------------ the popover menu
function pop() {
  if (!T.pop) {
    T.pop = document.createElement('div');
    T.pop.id = 'tf-pop'; T.pop.className = 'tf-pop'; T.pop.hidden = true;
    document.body.appendChild(T.pop);
  }
  return T.pop;
}
function place(anchor) {
  const p = pop(), r = anchor.getBoundingClientRect();
  p.style.left = '0px'; p.style.top = '0px';
  const w = p.offsetWidth, h = p.offsetHeight;
  const left = Math.max(8, Math.min(r.right - w, innerWidth - w - 8));
  const top = r.bottom + 4 + h > innerHeight - 8 ? Math.max(8, r.top - h - 4) : r.bottom + 4;
  p.style.left = `${left}px`; p.style.top = `${top}px`;      // the CSSOM: the CSP allows no style attributes
}
function openPop(anchor, html, label, role = 'menu') {
  closePop(false);
  const p = pop();
  p.innerHTML = html;
  p.setAttribute('role', role);
  p.setAttribute('aria-label', label);
  p.hidden = false;
  T.anchor = anchor;
  anchor.setAttribute('aria-expanded', 'true');
  place(anchor);
  (p.querySelector('input, [role="menuitem"]:not([disabled]), button') || p).focus();
}
function closePop(refocus = true) {
  if (!T.pop || T.pop.hidden) return;
  T.pop.hidden = true;
  T.pop.innerHTML = '';
  const a = T.anchor;
  T.anchor = null;
  if (a) { a.setAttribute('aria-expanded', 'false'); if (refocus && a.isConnected) a.focus(); }
}
const item = (label, attrs, extra = '') => `<button type="button" role="menuitem" class="tf-item ${extra}" ${attrs}>${label}</button>`;

function analysisMenu(btn) {
  const key = btn.dataset.amenu, hit = findAnalysis(key);
  if (!hit) return;
  openPop(btn, item(`${icon('folder-input', 15)}Move to folder…`, `data-tf-act="move-list" data-key="${esc(key)}"`)
    + item(`${icon('folder-plus', 15)}New folder…`, `data-tf-act="new-with" data-key="${esc(key)}"`), `Actions: ${hit.a.name}`);
}
function folderMenu(btn) {
  const hit = findFolder(btn.dataset.fmenu);
  if (!hit) return;
  const f = hit.f;
  openPop(btn, item(`${icon('pencil', 15)}Rename…`, `data-tf-act="rename" data-folder="${esc(f.id)}"`)
    + (f.parent ? '' : item(`${icon('folder-plus', 15)}New subfolder…`, `data-tf-act="new-sub" data-folder="${esc(f.id)}"`))
    + item(`${icon('trash-2', 15)}Delete folder…`, `data-tf-act="delete" data-folder="${esc(f.id)}"`, 'danger'), `Folder actions: ${f.name}`);
}

// where an analysis can go: each group's top level and each folder, the current place marked
function moveList(key) {
  const hit = findAnalysis(key);
  if (!hit) return;
  const here = { g: hit.g.id, f: hit.a.folder || null };
  const html = groups().map((g) => {
    const { folders: top } = folderTree(g.analyses, g.folders);
    const opt = (label, f, depth = 0) => {
      const cur = here.g === g.id && here.f === (f ? f.id : null);
      return item(`${icon(f ? 'folder' : g.id === '_inbox' ? 'inbox' : 'folder-open', 15)}${esc(label)}${cur ? '<span class="tf-here">here now</span>' : ''}`,
        `data-tf-act="move-to" data-key="${esc(key)}" data-group="${esc(g.id)}" data-folder="${f ? esc(f.id) : ''}" ${cur ? 'aria-current="true" disabled' : ''}`,
        ['', 'sub', 'sub2'][depth]);
    };
    const nest = top.map((f) => opt(f.name, f, 1) + f.children.map((c) => opt(c.name, c, 2)).join('')).join('');
    return `<div class="tf-head" role="presentation">${esc(g.name)}</div>${opt(g.id === '_inbox' ? 'Inbox, in no folder' : `${g.name}, in no folder`, null)}${nest}`;
  }).join('');
  openPop(T.anchor || document.querySelector(`[data-amenu="${CSS.escape(key)}"]`), `<div class="tf-title">Move “${esc(hit.a.name)}” to</div>${html}`, `Move ${hit.a.name} to`);
}

// a name to type: a new folder (in a group, as a subfolder, or with an analysis in it) or a new name
function nameForm(anchor, { title, value = '', submit, data }) {
  openPop(anchor, `<form class="tf-form" data-tf-form="${esc(data.kind)}" ${Object.entries(data).map(([k, v]) => `data-${k}="${esc(v ?? '')}"`).join(' ')}>
      <label class="tf-label">${esc(title)}<input type="text" name="name" maxlength="80" value="${esc(value)}" autocomplete="off" spellcheck="false" required></label>
      <div class="tf-btns"><button class="btn small primary">${esc(submit)}</button><button type="button" class="btn small" data-tf-cancel>Cancel</button></div></form>`, title, 'dialog');
  const inp = pop().querySelector('input');
  if (inp) inp.select();
}

// Delete at once, with Undo (BioManager's way): the tree draws it gone and its analyses with its parent; the delete
// is sent when the toast leaves. No analysis is deleted and no file moves either way.
function deleteLater(fid) {
  const hit = findFolder(fid);
  if (!hit) return;
  const { f, g } = hit;
  const t = folderTree(g.analyses, g.folders);
  const node = [...t.folders, ...t.folders.flatMap((x) => x.children)].find((x) => x.id === fid);
  const n = node ? node.analyses.length : 0;
  const parent = f.parent ? `“${(g.folders.find((x) => x.id === f.parent) || {}).name || ''}”` : g.name;
  closePop(false);
  removeLater(`Folder “${f.name}” deleted${n ? `; ${n} ${n === 1 ? 'analysis' : 'analyses'} now in ${parent}` : ''}.`, {
    hide: () => { T.gone.add(fid); T.ctx.renderTree(); },
    show: () => { T.gone.delete(fid); T.ctx.renderTree(); },
    send: async () => {
      try { await api(`/api/tree/folders/${encodeURIComponent(fid)}`, 'DELETE'); await T.ctx.loadRuns(); } finally { T.gone.delete(fid); }
      T.ctx.renderTree();
    },
  });
}

// ------------------------------------------------------------------ actions (the index only)
async function act(fn, done) {
  try {
    const r = await fn();
    closePop(false);
    await T.ctx.loadRuns();
    if (done) T.ctx.toast(typeof done === 'function' ? done(r) : done);
    return r;
  } catch (e) { T.ctx.toast(String(e.message || e), true); return null; }
}
const api = (path, method, json) => T.ctx.api(path, { method, json });
const moveTo = (key, gid, fid) => api('/api/tree/move', 'PUT', { key, project_id: pid(gid), folder_id: fid || null });

export function bindTreeFolders(ctx) {
  T.ctx = ctx;
  if (!document.querySelector('link[href="folders.css"]')) {
    const l = document.createElement('link');
    l.rel = 'stylesheet'; l.href = 'folders.css';
    document.head.appendChild(l);
  }
}

on('click', (e) => {
  const t = e.target;
  if (!t.closest || !T.ctx) return;
  const tog = t.closest('[data-ftoggle]');
  if (tog) { e.preventDefault(); setOpen(tog.dataset.ftoggle, tog.getAttribute('aria-expanded') !== 'true'); T.ctx.renderTree(); return; }
  const add = t.closest('[data-new-folder]');
  if (add) { e.preventDefault(); e.stopPropagation(); nameForm(add, { title: 'New folder', submit: 'Make folder', data: { kind: 'new', group: add.dataset.newFolder } }); return; }
  const am = t.closest('[data-amenu]');
  if (am) { e.preventDefault(); e.stopPropagation(); if (T.anchor === am) closePop(); else analysisMenu(am); return; }
  const fm = t.closest('[data-fmenu]');
  if (fm) { e.preventDefault(); e.stopPropagation(); if (T.anchor === fm) closePop(); else folderMenu(fm); return; }
  if (T.pop && !T.pop.hidden && !T.pop.contains(t)) { closePop(false); return; }
  const a = t.closest('#tf-pop [data-tf-act]');
  if (t.closest('#tf-pop [data-tf-cancel]')) { closePop(); return; }
  if (!a) return;
  const anchor = T.anchor, k = a.dataset.tfAct;
  if (k === 'move-list') moveList(a.dataset.key);
  else if (k === 'new-with') {
    const hit = findAnalysis(a.dataset.key);
    if (hit) nameForm(anchor, { title: `New folder in ${hit.g.name}, with “${hit.a.name}” in it`, submit: 'Make folder', data: { kind: 'with', group: hit.g.id, key: a.dataset.key } });
  } else if (k === 'move-to') {
    const name = a.textContent.replace('here now', '').trim();
    act(() => moveTo(a.dataset.key, a.dataset.group, a.dataset.folder), `Moved to ${name}. The files stay where they are.`);
  } else if (k === 'rename') {
    const hit = findFolder(a.dataset.folder);
    if (hit) nameForm(anchor, { title: 'Rename the folder', value: hit.f.name, submit: 'Rename', data: { kind: 'rename', folder: hit.f.id } });
  } else if (k === 'new-sub') {
    const hit = findFolder(a.dataset.folder);
    if (hit) nameForm(anchor, { title: `New subfolder in “${hit.f.name}”`, submit: 'Make folder', data: { kind: 'sub', folder: hit.f.id } });
  } else if (k === 'delete') deleteLater(a.dataset.folder);
});

on('submit', (e) => {
  const f = e.target.closest && e.target.closest('#tf-pop form[data-tf-form]');
  if (!f) return;
  e.preventDefault(); e.stopPropagation();
  const name = f.name.value.trim();
  if (!name) return;
  const kind = f.dataset.tfForm;
  if (kind === 'new') act(() => api('/api/tree/folders', 'POST', { name, project_id: pid(f.dataset.group) }), `Folder “${name}” made. Drag analyses onto it.`);
  else if (kind === 'sub') act(() => api('/api/tree/folders', 'POST', { name, parent: f.dataset.folder }), `Subfolder “${name}” made.`);
  else if (kind === 'rename') act(() => api(`/api/tree/folders/${encodeURIComponent(f.dataset.folder)}`, 'PUT', { name }), `Renamed to “${name}”.`);
  else if (kind === 'with') {
    act(async () => {
      const r = await api('/api/tree/folders', 'POST', { name, project_id: pid(f.dataset.group) });
      return moveTo(f.dataset.key, f.dataset.group, r.folder.id);
    }, `Folder “${name}” made, with the analysis in it.`);
  }
}, true);

on('keydown', (e) => {
  if (!T.pop || T.pop.hidden) return;
  if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closePop(); return; }
  if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
  const items = [...T.pop.querySelectorAll('[role="menuitem"]:not([disabled])')];
  if (!items.length) return;
  e.preventDefault();
  const i = items.indexOf(document.activeElement);
  items[(i + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length].focus();
}, true);
if (typeof window !== 'undefined') window.addEventListener('resize', () => closePop(false));
on('scroll', (e) => { if (T.pop && !T.pop.hidden && !T.pop.contains(e.target)) closePop(false); }, true);

// ------------------------------------------------------------------ drag an analysis onto a folder
// in the capture phase, so app.js's drop onto the project (which puts the analysis at the project's top level) does
// not also run when the drop lands on a folder
const clearDrop = () => document.querySelectorAll('.tf-folder.drop').forEach((x) => x.classList.remove('drop'));
on('dragstart', (e) => {
  const a = e.target.closest && e.target.closest('.an-row[data-key]');
  T.dragKey = a ? a.dataset.key : null;
  closePop(false);
}, true);
on('dragend', () => { T.dragKey = null; clearDrop(); }, true);
on('dragover', (e) => {
  const f = T.dragKey && e.target.closest && e.target.closest('[data-drop-folder]');
  if (!f) { clearDrop(); return; }
  e.preventDefault(); e.stopPropagation();
  e.dataTransfer.dropEffect = 'move';
  document.querySelectorAll('.tree-proj.drop').forEach((x) => x.classList.remove('drop'));
  if (!f.classList.contains('drop')) { clearDrop(); f.classList.add('drop'); }
}, true);
on('drop', (e) => {
  const f = T.dragKey && e.target.closest && e.target.closest('[data-drop-folder]');
  if (!f || !T.ctx) return;
  e.preventDefault(); e.stopPropagation();
  const key = T.dragKey, name = (findFolder(f.dataset.dropFolder) || { f: { name: 'the folder' } }).f.name;
  T.dragKey = null; clearDrop();
  document.querySelectorAll('.dragging,.drop').forEach((x) => x.classList.remove('dragging', 'drop'));
  act(() => moveTo(key, f.dataset.group, f.dataset.dropFolder), `Moved to “${name}”. The files stay where they are.`);
}, true);
