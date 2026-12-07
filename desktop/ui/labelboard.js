// The Labels board (design system 2): one column per group of the compared field, plus "Not assigned"; "Then by" adds
// swimlanes for a second field. Every move is an op on the sheet (labeling.js stages it through /sheet/preview), so the
// board, the table and the plate map always show the same labels:
//
//   drag chips to a column (or press 1-9, 0)      set {field: compared, samples, value}   ("Not assigned": clear)
//   drop in a swimlane                            the same for the "Then by" field
//   add a column                                  add_value {field, value}          (kept while it is empty)
//   rename a column                               rename_value {field, value, to}   (every sample in it)
//   remove a column                               remove_value {field, value}       (its samples: not assigned)
//   a chip's menu: role, replicate, pair          set {field: control | replicate | pair, samples, value}
//
// Shift or Cmd/Ctrl-click selects several chips, which drag together. Keyboard: arrows move between chips, Space
// selects, Shift+arrows extend, 1-9 moves the selection to a group, 0 to "Not assigned", Alt+left/right to the next
// group, Enter opens a chip's menu, Escape clears the selection.

const PLATE_SVG_MAX = 24;

export function renderBoard(A) {
  const L = A.L, sh = A.sheetNow(), esc = A.esc, gf = A.compareField(), ed = A.editable(), icon = A.icon;
  if (!sh.samples.length) return '<p class="lb-none">No samples yet: they appear when the files are loaded.</p>';
  const tb = L.thenBy;
  const cols = gf ? [...A.boardOrder(gf), ''] : [''];
  const lanes = tb ? [...A.boardOrder(tb), ''] : [null];
  const val = (s, f) => (f ? sh.rows[s][f] || '' : '');
  // proposals in words: where each sample would go
  const prop = new Map();
  for (const c of (L.proposal ? L.proposal.changes : [])) {
    if (!prop.has(c.sample)) prop.set(c.sample, {});
    prop.get(c.sample)[c.field] = c.new;
  }
  const ghosts = new Map();
  for (const [s, p] of prop) {
    if (!(gf in p) && !(tb && tb in p)) continue;
    const v = gf in p ? p[gf] : val(s, gf), t = tb ? (tb in p ? p[tb] : val(s, tb)) : null;
    const k = `${v}\u0000${t}`; if (!ghosts.has(k)) ghosts.set(k, []); ghosts.get(k).push(s);
  }
  for (const [s, p] of prop) for (const v of [p[gf]]) if (v && !cols.includes(v)) cols.splice(cols.length - 1, 0, v);
  L.order = [];
  const counts = Object.fromEntries(cols.map((v) => [v, sh.samples.filter((s) => val(s, gf) === v).length]));
  const head = cols.map((v, ci) => {
    const none = v === '';
    const renaming = L.renaming === v && !none;
    return `<div class="lbb-head ${none ? 'none' : ''}" data-v="${esc(v)}" data-ci="${ci}">
      ${none ? '' : `<span class="lbb-dot" data-bg="${A.colorOf(v)}" aria-hidden="true"></span>`}
      ${renaming ? `<form class="lbb-rename" data-lbb-rename="${esc(v)}"><input class="lb-text" type="text" value="${esc(v)}" aria-label="New name of the group ${esc(v)}"></form>`
        : `<span class="lbb-hname" ${!none && ed ? 'title="Double-click to rename"' : ''}>${none ? (gf ? 'Not assigned' : 'Samples') : esc(v)}</span>`}
      <span class="lbb-n">${counts[v]}</span>
      ${!none && ed && gf ? `<button type="button" class="lb-icon small" data-lbb-col="${esc(v)}" aria-haspopup="menu" aria-label="Group ${esc(v)}: rename or remove">${icon('ellipsis', 15)}</button>` : ''}
    </div>`;
  }).join('');
  const add = ed && gf ? `<div class="lbb-addcol">${L.adding ? `<form class="lbb-rename" data-lbb-add><input class="lb-text" type="text" placeholder="New group" aria-label="Name of the new group of ${esc(gf)}"></form>`
    : `<button type="button" class="lb-btn quiet" data-lbb="add-group">${icon('plus', 15)}Add group</button>`}</div>` : '';
  const body = lanes.map((t, li) => {
    const lastLane = li === lanes.length - 1;
    const nLane = sh.samples.filter((s) => val(s, tb) === t).length;
    const laneHead = tb ? `<div class="lbb-lane ${lastLane ? 'last' : ''}"><span>${t === '' ? 'Not set' : esc(t)}</span><span class="lbb-n">${nLane} sample${nLane === 1 ? '' : 's'}</span></div>` : '';
    const cells = cols.map((v, ci) => {
      const ss = sh.samples.filter((s) => val(s, gf) === v && (tb ? val(s, tb) === t : true));
      L.order.push(...ss);
      const gh = ghosts.get(`${v}\u0000${tb ? t : null}`) || [];
      const label = `${v === '' ? (gf ? 'Not assigned' : 'Samples') : v}${tb ? `, ${t === '' ? `${tb} not set` : t}` : ''}: ${ss.length} sample${ss.length === 1 ? '' : 's'}`;
      return `<div class="lbb-cell ${v === '' ? 'none' : ''} ${lastLane ? 'last' : ''}" data-v="${esc(v)}" ${tb ? `data-t="${esc(t)}"` : ''} data-ci="${ci}" role="listbox" aria-multiselectable="true" aria-label="${esc(label)}">
        ${ss.map((s) => chip(A, s, prop.get(s))).join('')}
        ${gh.map((s) => ghost(A, s)).join('')}
        ${!ss.length && !gh.length ? `<span class="lbb-drop">${v === '' && gf ? 'Drag samples here to unassign them' : 'Drop samples here'}</span>` : ''}
      </div>`;
    }).join('');
    return laneHead + cells + (add ? '<div class="lbb-addcell"></div>' : '');
  }).join('') + (tb && ed ? `<div class="lbb-lane add">${L.addingLane ? `<form class="lbb-rename" data-lbb-addlane><input class="lb-text" type="text" placeholder="New ${esc(tb)}" aria-label="A new value of ${esc(tb)}"></form>`
    : `<button type="button" class="lb-btn quiet" data-lbb="add-lane">${icon('plus', 15)}Add</button>`}</div>` : '');
  if (!L.focus || !L.order.includes(L.focus)) L.focus = L.order[0];
  const prompt = !gf ? `<div class="lbb-prompt"><p><b>${sh.fields.length ? 'Choose the field to compare' : 'Group the samples'}</b>
    ${sh.fields.length ? 'Pick it under Compare above; its groups become the board’s columns.' : 'Add a field such as genotype or treatment, then drag the samples into its groups.'}</p>
    ${ed && !sh.fields.length ? `<button type="button" class="lb-btn primary" data-lb="add-field">${icon('plus', 15)}Add field</button>` : ''}</div>` : '';
  const mac = /Mac|iPhone|iPad/.test(navigator.platform);
  return `${prompt}<div class="lbb ${ed ? 'editable' : ''} ${gf ? '' : 'flat'}" id="lbb">
    <div class="lbb-scroll"><div class="lbb-grid ${tb ? 'lanes' : ''} ${add ? 'with-add' : ''}" data-cols="${cols.length}">
      ${tb ? `<div class="lbb-corner"><span>${esc(gf || '')}</span><span class="lb-muted">then ${esc(tb)}</span></div>` : ''}${head}${add}${body}
    </div></div>
    ${ed && gf ? `<p class="lbb-keys">Drag samples between groups; ${mac ? 'Shift or ⌘' : 'Shift or Ctrl'} selects several. With the keyboard: arrows move between samples, Space selects, 1–9 moves to a group, 0 to Not assigned, Enter opens a sample’s menu.</p>` : ''}
  </div>`;
}

// the selection bar: what a menu (and the keyboard) can do to the selected chips; labeling.js docks it under the board
export function selbar(A) {
  const L = A.L, n = L.sel.size, esc = A.esc, gf = A.compareField();
  if (!n || !A.editable() || L.view !== 'board') return '';
  const cols = gf ? A.boardOrder(gf) : [];
  const roles = A.dataNow().controls || [];
  return `<div class="lbb-selbar" id="lbb-selbar" role="toolbar" aria-label="The selected samples"><b>${n} selected</b>
    ${gf ? `<label class="lb-field">Move to <select class="lb-select" data-lbb-sel="move" aria-label="Move the selected samples to"><option value="" disabled selected>Choose a group</option>${cols.map((v, i) => `<option value="${esc(v)}">${esc(v)}${i < 9 ? ` (${i + 1})` : ''}</option>`).join('')}<option value="\u0000">Not assigned (0)</option></select></label>` : ''}
    <label class="lb-field">Role <select class="lb-select" data-lbb-sel="role" aria-label="Role of the selected samples"><option value="" disabled selected>Choose a role</option>${roles.map((r) => `<option value="${esc(r)}">${esc(roleName(r))}</option>`).join('')}</select></label>
    <span class="lb-grow"></span><button type="button" class="lb-btn quiet" data-lb="sel-none">Clear selection</button></div>`;
}

const roleName = (r) => (r === 'none' ? 'Sample (not a control)' : r === 'FMO' ? 'FMO control' : `${r[0].toUpperCase()}${r.slice(1)}${r === 'standard' || r === 'blank' ? '' : ' control'}`);
const roleTag = (r) => (r === 'FMO' ? 'FMO' : `${r[0].toUpperCase()}${r.slice(1)}`);

function chip(A, s, p) {
  const L = A.L, sh = A.sheetNow(), esc = A.esc, r = sh.rows[s], gf = A.compareField(), tb = L.thenBy;
  const saved = A.savedRow(s);
  const sugg = (sh.suggested[s] || []).length > 0;
  const moved = gf && (saved[gf] || '') !== (r[gf] || '');
  const movedLane = tb && (saved[tb] || '') !== (r[tb] || '');
  const tags = [];
  if (r.control && r.control !== 'none') tags.push(`<span class="lbb-tag">${esc(roleTag(r.control))}</span>`);
  if (L.details) {
    if (r.replicate === 'technical') tags.push('<span class="lbb-tag">Technical replicate</span>');
    if (r.pair && r.pair !== s) tags.push(`<span class="lbb-tag">Pair ${esc(r.pair)}</span>`);   // its own name pairs nothing
  }
  if (moved || movedLane) tags.push(`<span class="lbb-was">from ${esc(moved ? (saved[gf] || 'not assigned') : (saved[tb] || `${tb} not set`))}</span>`);
  if (p) {
    const words = Object.entries(p).map(([f, v]) => (f === gf || f === tb ? `moves to ${v || 'not assigned'}` : `${A.roleLabel(f).toLowerCase()}: ${v || 'not set'}`)).join(', ');
    tags.push(`<span class="lbb-to">${esc(words[0].toUpperCase() + words.slice(1))}</span>`);
  }
  const on = L.sel.has(s);
  const prev = preview(A, s);
  const label = `${s}${gf ? `, ${r[gf] || 'not assigned'}` : ''}${r.control && r.control !== 'none' ? `, ${roleName(r.control)}` : ''}${sugg ? ', suggested by the model' : ''}${moved ? ', not applied yet' : ''}${p ? ', your words would change it' : ''}`;
  const reviewing = L.review && sugg && A.editable();
  return `<div class="lbb-chip ${on ? 'sel' : ''} ${sugg ? 'sugg' : ''} ${moved || movedLane ? 'pending' : ''} ${p ? 'proposed' : ''} ${L.review && !sugg ? 'dim' : ''}" role="option" aria-selected="${on}" tabindex="${L.focus === s ? 0 : -1}" data-s="${esc(s)}" aria-label="${esc(label)}" title="${esc(label)}">
    <span class="lbb-thumb" aria-hidden="true">${prev.thumb}</span>
    <span class="lbb-text"><span class="lbb-name">${esc(s)}</span>${prev.meta ? `<span class="lbb-meta">${esc(prev.meta)}</span>` : ''}${tags.length ? `<span class="lbb-tags">${tags.join('')}</span>` : ''}</span>
    ${reviewing ? `<button type="button" class="lb-icon small ok" data-lbb-accept="${esc(s)}" tabindex="-1" aria-label="Accept ${esc(s)}’s suggested labels" title="Accept the suggestion">${A.icon('check', 15)}</button>` : ''}
    ${A.editable() ? `<button type="button" class="lb-icon small lbb-more" data-lbb-menu="${esc(s)}" tabindex="-1" aria-haspopup="menu" aria-label="${esc(s)}: move, role and pair">${A.icon('ellipsis', 15)}</button>` : ''}
  </div>`;
}

function ghost(A, s) {
  const sh = A.sheetNow(), esc = A.esc, gf = A.compareField(), prev = preview(A, s);
  return `<div class="lbb-chip ghost" aria-hidden="true"><span class="lbb-thumb">${prev.thumb}</span>
    <span class="lbb-text"><span class="lbb-name">${esc(s)}</span><span class="lbb-meta">from ${esc((gf && sh.rows[s][gf]) || 'not assigned')}</span></span></div>`;
}

// a small preview of the sample: its wells on a plate, or its file's kind and one line about it
function preview(A, s) {
  const L = A.L, pm = L.data.plate;
  if (pm) {
    const wells = Object.entries(pm.wells).filter(([, w]) => w.name === s).map(([k]) => k);
    if (wells.length) {
      const nr = pm.rows.length, nc = pm.cols.length, step = nc > PLATE_SVG_MAX / 2 ? 1.3 : 2.6, rad = step * 0.36;
      const on = new Set(wells);
      let dots = '';
      pm.rows.forEach((r, i) => pm.cols.forEach((c, j) => { dots += `<circle cx="${(j + 0.5) * step}" cy="${(i + 0.5) * step}" r="${rad}" ${on.has(`${r}${c}`) ? 'class="on"' : ''}/>`; }));
      const shown = wells.slice(0, 3).join(', ') + (wells.length > 3 ? ` and ${wells.length - 3} more` : '');
      return { thumb: `<svg viewBox="0 0 ${nc * step} ${nr * step}" width="30" height="${Math.round(30 * nr / nc)}">${dots}</svg>`, meta: `Well${wells.length === 1 ? '' : 's'} ${shown}` };
    }
  }
  const f = (L.inputs || []).find((x) => { const stem = x.name.replace(/^.*\//, '').replace(/\.[^.]+$/, ''); return stem.toLowerCase() === s.toLowerCase(); })
    || (L.inputs || []).find((x) => new RegExp(`(^|/)${s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}[._-]`, 'i').test(x.name));
  if (!f) return { thumb: A.icon('test-tube', 16), meta: '' };
  const ext = (f.name.split('.').pop() || '').toLowerCase();
  const ic = f.events ? 'chart-scatter' : /^(tiff?|png|jpe?g|czi|nd2|lif|ome)$/.test(ext) ? 'image' : /^(csv|tsv|txt|xlsx?)$/.test(ext) ? 'file-spreadsheet' : 'file';
  const meta = f.events ? `${Number(f.events).toLocaleString()} events` : f.name;
  return { thumb: A.icon(ic, 16), meta };
}

// ------------------------------------------------------------------ moves
function moveOps(A, samples, v, t) {
  const sh = A.sheetNow(), gf = A.compareField(), tb = A.L.thenBy, ops = [];
  if (gf && v !== undefined && v !== null) {
    const a = samples.filter((s) => (sh.rows[s][gf] || '') !== v);
    if (a.length) ops.push(v ? { op: 'set', field: gf, samples: a, value: v } : { op: 'clear', field: gf, samples: a });
  }
  if (tb && t !== undefined && t !== null) {
    const b = samples.filter((s) => (sh.rows[s][tb] || '') !== t);
    if (b.length) ops.push(t ? { op: 'set', field: tb, samples: b, value: t } : { op: 'clear', field: tb, samples: b });
  }
  return ops;
}
function targets(A, s) {
  const L = A.L;
  if (s && !L.sel.has(s)) return [s];
  return L.order.filter((x) => L.sel.has(x));
}
function move(A, samples, v, t) {
  const ops = moveOps(A, samples, v, t);
  if (!ops.length) return;
  A.L.refocus = true;
  A.stage(ops);
}

// ------------------------------------------------------------------ menus
function openChipMenu(A, anchor, s) {
  const L = A.L, sh = A.sheetNow(), esc = A.esc, gf = A.compareField(), tb = L.thenBy, icon = A.icon;
  const ss = targets(A, s);
  L.menuSamples = ss;
  const one = ss.length === 1 ? sh.rows[ss[0]] : null;
  const cols = gf ? A.boardOrder(gf) : [];
  const roles = A.dataNow().controls || [];
  const pairs = A.dataNow().values.pair || [];
  const cur = (f, v) => (one && (one[f] || '') === v ? 'aria-pressed="true"' : 'aria-pressed="false"');
  const sugg = ss.some((x) => (sh.suggested[x] || []).length);
  A.openPop(anchor, `<div class="lb-pop-h">${ss.length === 1 ? esc(ss[0]) : `${ss.length} samples`}</div>
    ${gf ? `<div class="lb-pop-sec"><div class="lb-pop-label">Move to</div><div class="lb-pop-opts">
      ${cols.map((v, i) => `<button type="button" class="lb-opt" data-lbb-move="${esc(v)}" ${cur(gf, v)}><span class="lbb-dot" data-bg="${A.colorOf(v)}" aria-hidden="true"></span>${esc(v)}${i < 9 ? `<kbd>${i + 1}</kbd>` : ''}</button>`).join('')}
      <button type="button" class="lb-opt" data-lbb-move="" ${cur(gf, '')}>Not assigned<kbd>0</kbd></button></div></div>` : ''}
    ${tb ? `<div class="lb-pop-sec"><div class="lb-pop-label">${esc(tb)}</div><div class="lb-pop-opts">
      ${A.boardOrder(tb).map((v) => `<button type="button" class="lb-opt" data-lbb-lane="${esc(v)}" ${cur(tb, v)}>${esc(v)}</button>`).join('')}
      <button type="button" class="lb-opt" data-lbb-lane="" ${cur(tb, '')}>Not set</button></div></div>` : ''}
    <div class="lb-pop-sec"><div class="lb-pop-label">Role</div><div class="lb-pop-opts">
      ${roles.map((r) => `<button type="button" class="lb-opt" data-lbb-role="${esc(r)}" ${cur('control', r)}>${r === 'none' ? 'Sample' : esc(roleTag(r))}</button>`).join('')}</div></div>
    <div class="lb-pop-sec"><div class="lb-pop-label">Replicate</div><div class="lb-pop-opts">
      <button type="button" class="lb-opt" data-lbb-rep="biological" ${cur('replicate', 'biological')}>Biological</button><button type="button" class="lb-opt" data-lbb-rep="technical" ${cur('replicate', 'technical')}>Technical</button></div></div>
    <form class="lb-pop-form row" data-lbb-pair><label>Pair<input class="lb-text" type="text" list="lbb-pairs" value="${esc(one ? one.pair || '' : '')}" placeholder="subject, e.g. ${esc(ss[0])}" aria-label="Pair (the subject the samples share)"></label>
      <datalist id="lbb-pairs">${pairs.map((p) => `<option value="${esc(p)}">`).join('')}</datalist><button type="submit" class="lb-btn">Set</button></form>
    ${sugg ? `<button type="button" class="lb-mi" data-lbb-accept-menu>${icon('check', 15)}Accept the model’s suggestion${ss.length === 1 ? '' : 's'}</button>` : ''}`, { label: `${ss.length === 1 ? ss[0] : `${ss.length} samples`}: move, role and pair`, cls: 'chip-menu' });
}

function openColumnMenu(A, anchor, v) {
  const L = A.L, sh = A.sheetNow(), esc = A.esc, gf = A.compareField(), icon = A.icon;
  const n = sh.samples.filter((s) => (sh.rows[s][gf] || '') === v).length;
  L.menuGroup = v;
  A.openPop(anchor, `<div class="lb-pop-h">${esc(v)}</div>
    ${n ? `<button type="button" class="lb-mi" data-lbb-selcol>${icon('list-checks', 15)}Select its ${n} sample${n === 1 ? '' : 's'}</button>` : ''}
    <button type="button" class="lb-mi" data-lbb-renamecol>${icon('pencil', 15)}Rename the group</button>
    <button type="button" class="lb-mi" data-lbb-removecol>${icon('trash-2', 15)}Remove the group${n ? `<span class="lb-muted">its ${n} sample${n === 1 ? '' : 's'} go to Not assigned</span>` : ''}</button>`, { label: `Group ${v}`, cls: 'col-menu' });
}

// ------------------------------------------------------------------ events
export function bindBoard(root, A) {
  let drag = null;
  const onBoard = () => A.L && A.L.view === 'board';

  A.selbar = () => selbar(A);
  (A.popClick ||= []).push((b, e) => {
    const L = A.L;
    if (b.dataset.lbbMove !== undefined) { const ss = L.menuSamples; A.closePop(); move(A, ss, b.dataset.lbbMove, undefined); return true; }
    if (b.dataset.lbbLane !== undefined) { const ss = L.menuSamples; A.closePop(); move(A, ss, undefined, b.dataset.lbbLane); return true; }
    if (b.dataset.lbbRole !== undefined) { const ss = L.menuSamples; A.closePop(true); A.stage([{ op: 'set', field: 'control', samples: ss, value: b.dataset.lbbRole }]); return true; }
    if (b.dataset.lbbRep !== undefined) { const ss = L.menuSamples; A.closePop(true); A.stage([{ op: 'set', field: 'replicate', samples: ss, value: b.dataset.lbbRep }]); return true; }
    if (b.dataset.lbbAcceptMenu !== undefined) { const ss = L.menuSamples; A.closePop(true); A.acceptSamples(ss); return true; }
    if (b.dataset.lbbSelcol !== undefined) {
      const sh = A.sheetNow(), gf = A.compareField(), v = L.menuGroup;
      if (!e.shiftKey && !e.metaKey && !e.ctrlKey) L.sel.clear();
      sh.samples.filter((s) => (sh.rows[s][gf] || '') === v).forEach((s) => L.sel.add(s));
      A.closePop(); A.refreshSel(); return true;
    }
    if (b.dataset.lbbRenamecol !== undefined) { L.renaming = L.menuGroup; A.closePop(); A.drawView(); focusIn(root, '.lbb-rename input', true); return true; }
    if (b.dataset.lbbRemovecol !== undefined) { const v = L.menuGroup; A.closePop(); A.stage([{ op: 'remove_value', field: A.compareField(), value: v }], false); return true; }
    return false;
  });
  (A.popSubmit ||= []).push((f) => {
    if (f.dataset.lbbPair === undefined) return false;
    const v = f.querySelector('input').value.trim(), ss = A.L.menuSamples;
    A.closePop(true); A.stage([{ op: 'set', field: 'pair', samples: ss, value: v }]);
    return true;
  });

  root.addEventListener('submit', (e) => {
    const f = e.target;
    if (f.dataset.lbbRename !== undefined) {
      e.preventDefault();
      const old = f.dataset.lbbRename, v = f.querySelector('input').value.trim();
      A.L.renaming = null;
      if (v && v !== old) A.stage([{ op: 'rename_value', field: A.compareField(), value: old, to: v }], false); else A.drawView();
    } else if (f.dataset.lbbAdd !== undefined || f.dataset.lbbAddlane !== undefined) {
      e.preventDefault();
      const lane = f.dataset.lbbAddlane !== undefined, v = f.querySelector('input').value.trim();
      A.L.adding = false; A.L.addingLane = false;
      if (v) A.stage([{ op: 'add_value', field: lane ? A.L.thenBy : A.compareField(), value: v }], false); else A.drawView();
    }
  });
  root.addEventListener('focusout', (e) => {
    const f = e.target.closest && e.target.closest('.lbb-rename');
    if (!f) return;
    setTimeout(() => {           // leaving the field without Enter cancels
      if (!A.L || f.contains(document.activeElement)) return;
      if (A.L.renaming !== null && A.L.renaming !== undefined && document.contains(f)) { A.L.renaming = null; A.drawView(); }
      else if ((A.L.adding || A.L.addingLane) && document.contains(f)) { A.L.adding = false; A.L.addingLane = false; A.drawView(); }
    }, 0);
  });
  root.addEventListener('dblclick', (e) => {
    if (!onBoard() || !A.editable()) return;
    const h = e.target.closest('.lbb-head:not(.none) .lbb-hname');
    if (!h) return;
    A.L.renaming = h.closest('.lbb-head').dataset.v; A.drawView(); focusIn(root, '.lbb-rename input', true);
  });
  root.addEventListener('change', (e) => {
    const t = e.target;
    if (!t.dataset.lbbSel) return;
    const ss = targets(A, null);
    if (t.dataset.lbbSel === 'move') move(A, ss, t.value === '\u0000' ? '' : t.value, undefined);
    else if (t.dataset.lbbSel === 'role') A.stage([{ op: 'set', field: 'control', samples: ss, value: t.value }]);
  });
  root.addEventListener('click', (e) => {
    if (!onBoard()) return;
    const t = e.target;
    const mb = t.closest('[data-lbb-menu]');
    if (mb) { e.stopPropagation(); if (document.getElementById('lb-pop') && A.L.popFrom === mb) A.closePop(); else openChipMenu(A, mb, mb.dataset.lbbMenu); return; }
    const cb = t.closest('[data-lbb-col]');
    if (cb) { e.stopPropagation(); if (document.getElementById('lb-pop') && A.L.popFrom === cb) A.closePop(); else openColumnMenu(A, cb, cb.dataset.lbbCol); return; }
    const ok = t.closest('[data-lbb-accept]');
    if (ok) { e.stopPropagation(); A.acceptSamples([ok.dataset.lbbAccept]); return; }
    if (t.closest('[data-lbb="add-group"]')) { A.L.adding = true; A.drawView(); focusIn(root, '[data-lbb-add] input', false); }
    if (t.closest('[data-lbb="add-lane"]')) { A.L.addingLane = true; A.drawView(); focusIn(root, '[data-lbb-addlane] input', false); }
  });
  root.addEventListener('contextmenu', (e) => {
    if (!onBoard() || !A.editable()) return;
    const c = e.target.closest('.lbb-chip[data-s]');
    if (!c) return;
    e.preventDefault(); openChipMenu(A, c, c.dataset.s);
  });

  // ---- dragging (pointer events: one code path for mouse, pen and touch)
  root.addEventListener('pointerdown', (e) => {
    if (!onBoard() || e.button !== 0) return;
    const c = e.target.closest('.lbb-chip[data-s]');
    if (!c || e.target.closest('button,input,select')) return;
    e.preventDefault();             // no text selection while dragging; the chip is focused on release
    drag = { s: c.dataset.s, x: e.clientX, y: e.clientY, started: false, id: e.pointerId, mods: { shiftKey: e.shiftKey, metaKey: e.metaKey, ctrlKey: e.ctrlKey } };
  });
  // a drag never selects text (pointerdown's preventDefault alone does not stop it in every engine)
  document.addEventListener('selectstart', (e) => { if (drag) e.preventDefault(); });
  document.addEventListener('pointermove', (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    if (!drag.started) {
      if (Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 5 || !A.editable()) return;
      window.getSelection()?.removeAllRanges();
      const L = A.L;
      if (!L.sel.has(drag.s)) { L.sel.clear(); L.sel.add(drag.s); L.anchor = drag.s; A.refreshSel(); }
      drag.samples = targets(A, drag.s);
      drag.started = true;
      const g = document.createElement('div');
      g.className = 'lbb-dragging'; g.setAttribute('aria-hidden', 'true');
      g.textContent = drag.samples.length === 1 ? drag.samples[0] : `${drag.samples[0]} and ${drag.samples.length - 1} more`;
      root.appendChild(g); drag.ghost = g;
      root.classList.add('lbb-is-dragging');
      drag.samples.forEach((s) => root.querySelector(`.lbb-chip[data-s="${CSS.escape(s)}"]`)?.classList.add('lifted'));
    }
    e.preventDefault();
    drag.ghost.style.transform = `translate(${e.clientX + 14}px, ${e.clientY + 10}px)`;
    const under = document.elementFromPoint(e.clientX, e.clientY);
    const cell = under && under.closest('.lbb-cell');
    if (cell !== drag.over) { drag.over?.classList.remove('over'); cell?.classList.add('over'); drag.over = cell; }
    autoscroll(root, e);
  });
  const end = (e) => {
    if (!drag || (e.pointerId !== undefined && e.pointerId !== drag.id)) return;
    const d = drag; drag = null;
    if (!d.started) {             // a click: select
      if (e.type === 'pointercancel') return;
      A.select(d.s, d.mods); A.setFocus(d.s); A.refreshSel();
      root.querySelector(`.lbb-chip[data-s="${CSS.escape(d.s)}"]`)?.focus();
      return;
    }
    d.ghost.remove(); root.classList.remove('lbb-is-dragging');
    root.querySelectorAll('.lbb-chip.lifted').forEach((c) => c.classList.remove('lifted'));
    d.over?.classList.remove('over');
    if (e.type === 'pointercancel' || !d.over) return;
    A.setFocus(d.s);
    move(A, d.samples, d.over.dataset.v, d.over.dataset.t);
  };
  document.addEventListener('pointerup', end);
  document.addEventListener('pointercancel', end);
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && drag && drag.started) { drag.over?.classList.remove('over'); drag.over = null; end({ type: 'pointercancel' }); } });

  // ---- the keyboard
  root.addEventListener('keydown', (e) => {
    if (!onBoard()) return;
    const c = e.target.closest && e.target.closest('.lbb-chip[data-s]');
    if (!c || e.target !== c) return;
    const L = A.L, s = c.dataset.s, ed = A.editable();
    const cols = [...root.querySelectorAll('.lbb-head')].map((h) => h.dataset.v);
    const go = (x, extend) => {
      if (!x) return;
      if (extend) { A.select(x, { shiftKey: true }); A.refreshSel(); }
      A.setFocus(x);
      root.querySelectorAll('.lbb-chip[tabindex="0"]').forEach((el) => el.setAttribute('tabindex', '-1'));
      const el = root.querySelector(`.lbb-chip[data-s="${CSS.escape(x)}"]`);
      if (el) { el.setAttribute('tabindex', '0'); el.focus(); }
    };
    const byCol = cols.map((_, ci) => [...root.querySelectorAll(`.lbb-cell[data-ci="${ci}"] .lbb-chip[data-s]`)].map((el) => el.dataset.s));
    const ci = Number(c.closest('.lbb-cell').dataset.ci), list = byCol[ci], i = list.indexOf(s);
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      if (!L.anchor) L.anchor = s;
      go(list[i + (e.key === 'ArrowDown' ? 1 : -1)], e.shiftKey);
    } else if ((e.key === 'ArrowLeft' || e.key === 'ArrowRight') && e.altKey && ed) {
      e.preventDefault();
      const nci = ci + (e.key === 'ArrowRight' ? 1 : -1);
      if (nci < 0 || nci >= cols.length) return;
      L.focus = s; move(A, targets(A, s), cols[nci], undefined);
    } else if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      e.preventDefault();
      const dir = e.key === 'ArrowRight' ? 1 : -1;
      for (let k = ci + dir; k >= 0 && k < byCol.length; k += dir) if (byCol[k].length) { go(byCol[k][Math.min(i, byCol[k].length - 1)], e.shiftKey); break; }
    } else if (e.key === ' ') {
      e.preventDefault(); A.select(s, { toggle: true }); A.refreshSel();
    } else if ((e.key === 'Enter' || e.key === 'F2' || e.key === 'ContextMenu' || (e.key === 'F10' && e.shiftKey)) && ed) {
      e.preventDefault(); openChipMenu(A, c, s);
    } else if (/^[0-9]$/.test(e.key) && ed && !e.metaKey && !e.ctrlKey && !e.altKey) {
      const n = Number(e.key), groups = cols.filter((v) => v !== '');
      const v = n === 0 ? '' : groups[n - 1];
      if (v === undefined) return;
      e.preventDefault(); L.focus = s; move(A, targets(A, s), v, undefined);
    } else if (e.key === 'Escape' && L.sel.size) {
      e.preventDefault(); L.sel.clear(); A.refreshSel();
    } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'a') {
      e.preventDefault(); L.order.forEach((x) => L.sel.add(x)); A.refreshSel();
    }
  });
}

function focusIn(root, sel, select) {
  const el = root.querySelector(sel);
  if (el) { el.focus(); if (select && el.select) el.select(); }
}

// near the edges while dragging: the stage scrolls down/up, the board sideways
function autoscroll(root, e) {
  const sc = root.closest('.ascroll') || document.scrollingElement;
  const r = sc.getBoundingClientRect(), edge = 48;
  const dock = root.querySelector('#lb-dock');               // the sticky dock covers the bottom of the stage
  const bottom = Math.min(r.bottom, dock && dock.offsetHeight > 1 ? dock.getBoundingClientRect().top : r.bottom);
  if (e.clientY > bottom - edge) sc.scrollTop += 12; else if (e.clientY < r.top + edge) sc.scrollTop -= 12;
  const bx = root.querySelector('.lbb-scroll');
  if (bx) { const b = bx.getBoundingClientRect(); if (e.clientX > b.right - edge) bx.scrollLeft += 12; else if (e.clientX < b.left + edge) bx.scrollLeft -= 12; }
}
