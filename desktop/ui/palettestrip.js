// The palette strip (the 2026-12-05 review, after Coolors): every palette is one compact bar of contiguous colour
// blocks with its name under it. Hovering a block widens it and shows its hex; keyboard focus on the strip shows
// every hex under it. The selected strip carries one ring. Used by the Figures inspector (Colours, lab styles), the
// "match an example figure" card (built-in styles) and Settings (Figures > Palette), so a palette looks the same
// wherever it is chosen. The colours come from the server (figstyle.PALETTES) and are set through data-bg (the
// CSP allows no inline style; app.js applies data-bg).

// relative luminance of a hex colour (sRGB), for the ink of a block's hex label
export function luminance(hex) {
  const h = String(hex || '').replace('#', '');
  if (!/^[0-9a-f]{6}$/i.test(h)) return 1;
  const lin = (c) => { const v = parseInt(c, 16) / 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
  return 0.2126 * lin(h.slice(0, 2)) + 0.7152 * lin(h.slice(2, 4)) + 0.0722 * lin(h.slice(4, 6));
}
const ink = (hex) => (luminance(hex) > 0.36 ? 'on-light' : 'on-dark');

// the label that matters most on a palette: a colour-vision warning is a badge; the other checks stay in the tooltip
function badge(esc, p) {
  const labels = p.labels || [];
  if (p.cvd_safe === false || labels.includes('not colour-blind safe')) return '<span class="ps-badge warn">Not colour-blind safe</span>';
  if (labels.includes('neighbours look alike')) return '<span class="ps-badge">Neighbours alike</span>';
  return '';
}

// a continuous map: one gradient bar (its stops as data-bg), the blocks only for hex on hover
function gradient(colors) {
  return `linear-gradient(90deg, ${colors.map((c, i) => `${c} ${Math.round((i / Math.max(1, colors.length - 1)) * 100)}%`).join(', ')})`;
}

/** One palette as a strip button. opts: { selected, disabled, why, data: 'data-fi="palette" data-v="…"', note } */
export function stripHtml(esc, p, opts = {}) {
  const cols = p.colors || [];
  const cont = p.kind && p.kind !== 'categorical';
  const tip = [p.name, p.harmony ? `${p.harmony}` : '', opts.why || '', p.check_text || p.note || '', cols.join(' ')].filter(Boolean).join('\n');
  const blocks = cont
    ? `<span class="ps-bar ps-grad" data-bg="${esc(gradient(cols))}">${cols.map((c) => `<span class="ps-b ghost" title="${esc(c)}"><span class="ps-hex ${ink(c)}">${esc(c)}</span></span>`).join('')}</span>`
    : `<span class="ps-bar">${cols.map((c) => `<span class="ps-b" data-bg="${esc(c)}" title="${esc(c)}"><span class="ps-hex ${ink(c)}">${esc(c)}</span></span>`).join('')}</span>`;
  return `<button type="button" class="ps ${opts.selected ? 'on' : ''} ${opts.disabled ? 'off' : ''} ${opts.cls || ''}" ${opts.data || ''}
      role="radio" aria-checked="${!!opts.selected}" ${opts.disabled ? 'aria-disabled="true"' : ''}
      aria-label="${esc(`${p.name}: ${cols.length} ${cont ? 'stops' : 'colours'}, ${cols.join(', ')}${opts.why ? `. ${opts.why}` : ''}`)}" title="${esc(tip)}">
    ${blocks}
    <span class="ps-cap"><span class="ps-name">${opts.selected ? '<span class="ps-tick" aria-hidden="true"></span>' : ''}${esc(p.name)}</span>${badge(esc, p)}${opts.note ? `<span class="ps-note">${esc(opts.note)}</span>` : ''}</span>
    <span class="ps-hexes" aria-hidden="true">${cols.map((c) => esc(c)).join(' ')}</span>
  </button>`;
}

/** A radio group of strips. items: [{ p, selected, disabled, why, data, note }] */
export function stripGridHtml(esc, items, { label, cls = '' } = {}) {
  return `<div class="ps-grid ${cls}" role="radiogroup" aria-label="${esc(label || 'Palettes')}">${items.map((it) => stripHtml(esc, it.p, it)).join('')}</div>`;
}

/** Tabs over palette groups (segmented control). groups: [{ key, name, n }], current key, data attribute name. */
export function groupTabsHtml(esc, groups, current, attr) {
  return `<div class="seg small ps-tabs" role="tablist" aria-label="Palette groups">${groups.map((g) => `<button type="button" role="tab" ${attr}="${esc(g.key)}"
      class="${g.key === current ? 'on' : ''}" aria-selected="${g.key === current}">${esc(g.name)}${g.mark ? ' <span class="ps-dot" aria-label="the chosen palette is here"></span>' : ''}</button>`).join('')}</div>`;
}

// arrow keys move between strips of a radio group (focus only; Enter or Space chooses, as for any button)
document.addEventListener('keydown', (e) => {
  const cur = e.target.closest && e.target.closest('.ps-grid .ps');
  if (!cur || !['ArrowRight', 'ArrowLeft', 'ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) return;
  const all = [...cur.closest('.ps-grid').querySelectorAll('.ps')];
  const i = all.indexOf(cur);
  const cols = Math.max(1, Math.round(cur.parentElement.clientWidth / Math.max(1, cur.offsetWidth)));
  const j = { ArrowRight: i + 1, ArrowLeft: i - 1, ArrowDown: i + cols, ArrowUp: i - cols, Home: 0, End: all.length - 1 }[e.key];
  if (j >= 0 && j < all.length) { e.preventDefault(); all[j].focus(); }
});
