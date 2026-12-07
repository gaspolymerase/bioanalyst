// The plate map of the Labels stage, for plate assays (ELISA, plate readers, qPCR, multiplex): the plate as the
// layout or the instrument's export has it (labelplate.py), coloured by the same sheet as the board and the table.
// The scientist picks a group, then drags across wells to paint it; the painted wells are one op,
//     paint {field, wells, value}
// which the server turns into a set (or, for "Not assigned", a clear) of the samples in those wells. A sample's wells
// change together (its duplicates elsewhere on the plate follow); standards, blanks and empty wells are not labeled.
// Clicking a row letter or a column number paints the whole row or column. Keyboard: arrows move between wells,
// Shift+arrows extend the rectangle, Space or Enter paints it.

export function renderPlate(A) {
  const L = A.L, pm = L.data.plate, sh = A.sheetNow(), esc = A.esc, icon = A.icon, ed = A.editable();
  if (!pm) return '<p class="lb-none">This analysis has no plate map.</p>';
  const field = paintField(A);
  const groups = field ? A.boardOrder(field) : [];
  if (L.paintValue === null || L.paintValue === undefined || (L.paintValue !== '' && !groups.includes(L.paintValue))) L.paintValue = groups[0] ?? '';
  const count = (v) => sh.samples.filter((s) => (sh.rows[s][field] || '') === v).length;
  const nc = pm.cols.length, dense = nc > 12;
  if (!L.wellFocus || !pm.wells[L.wellFocus]) L.wellFocus = `${pm.rows[0]}${pm.cols[0]}`;
  const side = `<aside class="lbp-side" aria-label="Paint">
    ${field ? `<label class="lb-field">Paint <select class="lb-select" id="lbp-field" aria-label="Field to paint">${sh.fields.map((f) => `<option value="${esc(f)}" ${f === field ? 'selected' : ''}>${esc(f)}</option>`).join('')}</select></label>
      <div class="lbp-swatches" role="radiogroup" aria-label="Group to paint">
        ${groups.map((v) => `<button type="button" role="radio" class="lbp-sw" aria-checked="${L.paintValue === v}" data-lbp-value="${esc(v)}" ${ed ? '' : 'disabled'}><span class="lbb-dot" data-bg="${A.colorOf(v, field)}" aria-hidden="true"></span><span class="lbp-sw-name">${esc(v)}</span><span class="lbb-n">${count(v)}</span></button>`).join('')}
        <button type="button" role="radio" class="lbp-sw" aria-checked="${L.paintValue === ''}" data-lbp-value="" ${ed ? '' : 'disabled'}><span class="lbb-dot none" aria-hidden="true"></span><span class="lbp-sw-name">Not assigned</span><span class="lbb-n">${count('')}</span></button>
      </div>
      ${ed ? `<form class="lbp-add" data-lbp-add><input class="lb-text" type="text" placeholder="New group" aria-label="Name of a new group of ${esc(field)}"><button type="submit" class="lb-btn quiet">${icon('plus', 15)}Add</button></form>` : ''}
      <p class="lb-muted">${ed ? 'Pick a group, then drag across wells to paint it, or click a row letter or column number. ' : ''}A sample’s wells change together.</p>`
      : `<p><b>Add a field to paint</b></p><p class="lb-muted">For example treatment or genotype; its groups become the colours you paint with.</p>${ed ? `<button type="button" class="lb-btn primary" data-lb="add-field">${icon('plus', 15)}Add field</button>` : ''}`}
    %LEGEND%
  </aside>`;
  const well = (r, c) => {
    const k = `${r}${c}`, w = pm.wells[k];
    const s = w && sh.rows[w.name] ? w.name : null;
    const v = s && field ? sh.rows[s][field] || '' : '';
    const role = !w ? 'empty' : s ? '' : ['standard'].includes(w.role) ? 'std' : ['blank', 'ntc'].includes(w.role) ? 'blank' : 'other';
    const saved = s ? (A.savedRow(s)[field] || '') : '';
    const prop = s && A.proposalFor(s, field);
    const cls = [role, v ? 'grouped' : '', s && saved !== v ? 'pending' : '', prop ? 'proposed' : '', s && L.sel.has(s) ? 'sel' : ''].join(' ');
    const label = `${k}${w ? `, ${w.name || w.role}` : ', empty'}${s && field ? `, ${v || 'not assigned'}` : w && !s ? ', not labeled' : ''}${prop ? `, your words would change it to ${prop.new || 'not assigned'}` : ''}`;
    return `<button type="button" class="lbp-well ${cls}" role="gridcell" data-w="${k}" ${s ? `data-s="${esc(s)}"` : ''} ${v ? `data-gc="${A.colorOf(v, field)}"` : ''}
      tabindex="${L.wellFocus === k ? 0 : -1}" aria-label="${esc(label)}" title="${esc(label)}">${w && !dense ? esc(short(w.name)) : ''}</button>`;
  };
  const others = Object.values(pm.wells).some((w) => w.role === 'sample' && w.name && !sh.rows[w.name]);
  const legend = `<ul class="lbp-legend" aria-label="Wells that are not labeled"><li><span class="lbp-well std" aria-hidden="true"></span>Standard</li><li><span class="lbp-well blank" aria-hidden="true"></span>Blank or no template</li>${others ? '<li><span class="lbp-well other" aria-hidden="true"></span>Not a sample of this analysis</li>' : ''}<li><span class="lbp-well empty" aria-hidden="true"></span>Empty</li></ul>`;
  const plate = `<div class="lbp-main"><div class="lbp-plate ${dense ? 'dense' : ''} ${ed && field ? 'paint' : ''}" data-cols="${nc}" role="grid" aria-label="Plate map: ${esc(pm.source)}">
      <span class="lbp-corner"></span>${pm.cols.map((c) => `<button type="button" class="lbp-colh" data-lbp-col="${c}" tabindex="-1" ${ed && field ? `aria-label="Paint column ${c}"` : 'disabled'}>${c}</button>`).join('')}
      ${pm.rows.map((r) => `<button type="button" class="lbp-rowh" data-lbp-row="${r}" tabindex="-1" ${ed && field ? `aria-label="Paint row ${r}"` : 'disabled'}>${r}</button>${pm.cols.map((c) => well(r, c)).join('')}`).join('')}
    </div><p class="lb-muted lbp-source">From ${esc(pm.source)}, ${pm.rows.length * pm.cols.length} wells.</p></div>`;
  return `<div class="lbp">${side.replace('%LEGEND%', legend)}${plate}</div>`;
}

// a well's label in five characters: Standard3 -> Std3, Background0 -> Bkg0, Control1 -> Ctrl1
function short(name) {
  const n = String(name || '').replace(/^standard\s*/i, 'Std').replace(/^background\s*/i, 'Bkg').replace(/^control\s*/i, 'Ctrl').replace(/^blank\s*/i, 'Blank');
  return n.slice(0, 5);
}

function paintField(A) {
  const L = A.L, sh = A.sheetNow();
  if (L.paintField && sh.fields.includes(L.paintField)) return L.paintField;
  return A.compareField() || sh.fields[0] || null;
}

const pos = (pm, k) => [pm.rows.indexOf(k[0]), pm.cols.indexOf(Number(k.slice(1)))];
function rect(pm, a, b) {
  const [r0, c0] = pos(pm, a), [r1, c1] = pos(pm, b), out = [];
  for (let i = Math.min(r0, r1); i <= Math.max(r0, r1); i++) for (let j = Math.min(c0, c1); j <= Math.max(c0, c1); j++) out.push(`${pm.rows[i]}${pm.cols[j]}`);
  return out;
}

function paint(A, wells) {
  const L = A.L, pm = L.data.plate, sh = A.sheetNow(), field = paintField(A);
  if (!field || !A.editable()) return;
  const mine = wells.filter((k) => pm.wells[k] && sh.rows[pm.wells[k].name]);
  if (!mine.length) { A.C.toast('No samples in these wells: standards, blanks and empty wells are not labeled.', true); return; }
  const v = L.paintValue || '';
  if (mine.every((k) => (sh.rows[pm.wells[k].name][field] || '') === v)) return;
  A.stage([{ op: 'paint', field, wells: mine, value: v }], false);
}

function brush(root, A, wells) {
  const pl = root.querySelector('.lbp-plate');
  if (!pl) return;
  const set = new Set(wells);
  pl.querySelectorAll('.lbp-well[data-w]').forEach((w) => w.classList.toggle('brush', set.has(w.dataset.w)));
  const c = A.L.paintValue ? A.colorOf(A.L.paintValue, paintField(A)) : '';
  pl.dataset.brush = A.L.paintValue ? 'group' : 'clear';
  if (c) pl.style.setProperty('--brush', c); else pl.style.removeProperty('--brush');
}

export function bindPlate(root, A) {
  let drag = null;
  const onPlate = () => A.L && A.L.view === 'plate';
  root.addEventListener('click', (e) => {
    if (!onPlate()) return;
    const sw = e.target.closest('[data-lbp-value]');
    if (sw) { A.L.paintValue = sw.dataset.lbpValue; A.drawView(); root.querySelector(`[data-lbp-value="${CSS.escape(A.L.paintValue)}"]`)?.focus(); return; }
    const pm = A.L.data.plate;
    const ch = e.target.closest('[data-lbp-col]'), rh = e.target.closest('[data-lbp-row]');
    if (ch) paint(A, pm.rows.map((r) => `${r}${ch.dataset.lbpCol}`));
    else if (rh) paint(A, pm.cols.map((c) => `${rh.dataset.lbpRow}${c}`));
  });
  root.addEventListener('change', (e) => {
    if (e.target.id === 'lbp-field') { A.L.paintField = e.target.value; A.L.paintValue = null; A.drawView(); }
  });
  root.addEventListener('submit', (e) => {
    const f = e.target;
    if (f.dataset.lbpAdd === undefined) return;
    e.preventDefault();
    const v = f.querySelector('input').value.trim();
    if (!v) return;
    A.L.paintValue = v;
    A.stage([{ op: 'add_value', field: paintField(A), value: v }], false);
  });
  root.addEventListener('pointerdown', (e) => {
    if (!onPlate() || e.button !== 0 || !A.editable() || !paintField(A)) return;
    const w = e.target.closest('.lbp-well[data-w]');
    if (!w) return;
    e.preventDefault();
    drag = { a: w.dataset.w, b: w.dataset.w, id: e.pointerId };
    brush(root, A, [drag.a]);
  });
  document.addEventListener('pointermove', (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    const el = document.elementFromPoint(e.clientX, e.clientY);
    const w = el && el.closest('.lbp-well[data-w]');
    if (w && w.dataset.w !== drag.b) { drag.b = w.dataset.w; brush(root, A, rect(A.L.data.plate, drag.a, drag.b)); }
  });
  const end = (e) => {
    if (!drag || (e.pointerId !== undefined && e.pointerId !== drag.id)) return;
    const d = drag; drag = null;
    const wells = rect(A.L.data.plate, d.a, d.b);
    brush(root, A, []);
    if (e.type === 'pointercancel') return;
    A.L.wellFocus = d.b;
    paint(A, wells);
  };
  document.addEventListener('pointerup', end);
  document.addEventListener('pointercancel', end);

  root.addEventListener('keydown', (e) => {
    if (!onPlate()) return;
    const w = e.target.closest && e.target.closest('.lbp-well[data-w]');
    if (!w || e.target !== w) return;
    const L = A.L, pm = L.data.plate, [r, c] = pos(pm, w.dataset.w);
    const step = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] }[e.key];
    if (step) {
      e.preventDefault();
      const nr = Math.max(0, Math.min(pm.rows.length - 1, r + step[0])), nc = Math.max(0, Math.min(pm.cols.length - 1, c + step[1]));
      const k = `${pm.rows[nr]}${pm.cols[nc]}`;
      if (e.shiftKey) { L.wellAnchor ||= w.dataset.w; brush(root, A, rect(pm, L.wellAnchor, k)); } else { L.wellAnchor = null; brush(root, A, []); }
      L.wellFocus = k;
      root.querySelectorAll('.lbp-well[tabindex="0"]').forEach((x) => x.setAttribute('tabindex', '-1'));
      const nx = root.querySelector(`.lbp-well[data-w="${k}"]`); if (nx) { nx.setAttribute('tabindex', '0'); nx.focus(); }
    } else if (e.key === ' ' || e.key === 'Enter') {
      e.preventDefault();
      const wells = L.wellAnchor ? rect(pm, L.wellAnchor, w.dataset.w) : [w.dataset.w];
      L.wellAnchor = null; L.wellFocus = w.dataset.w; L.refocusWell = true;
      paint(A, wells);
    } else if (e.key === 'Escape') { L.wellAnchor = null; brush(root, A, []); }
  });
}
