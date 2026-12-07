// One colour picker for the whole app (the 2026-12-05 review): it replaces the native <input type=color>, whose look
// changed from place to place and which opened the system's colour panel. A swatch button, the same shape as a
// palette strip's blocks, opens a small popover with a hex field, harmonious suggestions built in OKLCH (tints and
// shades of the colour, its analogous and complementary hues at the same lightness and chroma, the palette's other
// colours lightened and darkened) and the colours used recently. Everything is in-app (the CSP is 'self'), keyboard
// operable (arrow keys move along a row of swatches, Enter or Space picks, Escape closes) and labelled.
//
// The host draws pickerHtml() where the popover belongs and handles two actions it carries: data-cp-pick="#RRGGBB"
// on a swatch, and the hex field data-cp-hex (Enter or change). remember(hex) keeps a colour in the recent row.

const RECENT_KEY = 'ba.cp.recent';
const HEX = /^#?([0-9a-f]{6}|[0-9a-f]{3})$/i;

export function normHex(v) {
  const m = String(v || '').trim().match(HEX);
  if (!m) return null;
  let h = m[1];
  if (h.length === 3) h = h.split('').map((c) => c + c).join('');
  return `#${h.toUpperCase()}`;
}

// ------------------------------------------------------------------ OKLab / OKLCH (Björn Ottosson's matrices)
const toLin = (c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
const fromLin = (c) => { const x = Math.min(1, Math.max(0, c)); return x <= 0.0031308 ? 12.92 * x : 1.055 * x ** (1 / 2.4) - 0.055; };
export function oklch(hex) {
  const h = normHex(hex).slice(1);
  const [r, g, b] = [0, 2, 4].map((i) => toLin(parseInt(h.slice(i, i + 2), 16) / 255));
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  const L = 0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s;
  const A = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s;
  const B = 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s;
  return [L, Math.hypot(A, B), ((Math.atan2(B, A) * 180) / Math.PI + 360) % 360];
}
export function fromOklch(L, C, h) {
  let c = Math.max(0, C);
  let rgb = [0, 0, 0];
  for (let k = 0; k < 60; k += 1) {             // outside sRGB: lower the chroma, keep lightness and hue
    const a = c * Math.cos((h * Math.PI) / 180), b = c * Math.sin((h * Math.PI) / 180);
    const l_ = L + 0.3963377774 * a + 0.2158037573 * b, m_ = L - 0.1055613458 * a - 0.0638541728 * b, s_ = L - 0.0894841775 * a - 1.2914855480 * b;
    const [l, m, s] = [l_ ** 3, m_ ** 3, s_ ** 3];
    rgb = [4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
      -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s];
    if (rgb.every((x) => x >= -1e-4 && x <= 1 + 1e-4)) break;
    c *= 0.95;
  }
  return `#${rgb.map((x) => Math.round(fromLin(x) * 255).toString(16).padStart(2, '0')).join('').toUpperCase()}`;
}

/** Suggestions that sit well with hex: [{ name, colors }] (the same rules as palettes.harmony_suggestions). */
export function suggestions(hex, palette = []) {
  const [L, C, h] = oklch(hex);
  const uniq = (xs) => [...new Set(xs.map((x) => x.toUpperCase()))];
  const shades = [0.32, 0.42, 0.52, 0.62, 0.72, 0.82, 0.9].map((x) => fromOklch(x, C * (1 - Math.abs(x - L) * 0.6), h));
  const related = [-30, 30, 150, 180, 210].map((d) => fromOklch(L, C, (h + d + 360) % 360));
  const pal = [];
  for (const p of palette) {
    if (!normHex(p) || normHex(p) === normHex(hex)) continue;
    const [pl, pc, ph] = oklch(p);
    pal.push(fromOklch(Math.min(0.9, pl + 0.15), pc * 0.75, ph), normHex(p), fromOklch(Math.max(0.3, pl - 0.15), pc, ph));
  }
  return [{ name: 'Tints and shades', colors: uniq(shades) },
    { name: 'Analogous and complementary', colors: uniq(related) },
    { name: 'From the palette', colors: uniq(pal).slice(0, 12) }];
}

// ------------------------------------------------------------------ recent colours (this viewer only)
export function recent() {
  try { return (JSON.parse(localStorage.getItem(RECENT_KEY) || '[]') || []).filter((x) => normHex(x)).slice(0, 8); } catch { return []; }
}
export function remember(hex) {
  const h = normHex(hex);
  if (!h) return;
  try { localStorage.setItem(RECENT_KEY, JSON.stringify([h, ...recent().filter((x) => x !== h)].slice(0, 8))); } catch { /* private window */ }
}

// ------------------------------------------------------------------ markup
const lum = (hex) => {
  const h = normHex(hex).slice(1);
  const [r, g, b] = [0, 2, 4].map((i) => toLin(parseInt(h.slice(i, i + 2), 16) / 255));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};

/** The swatch button that opens the picker: the same 6 px block shape as a strip's colours. */
export function swatchButton(esc, { hex, label, attrs = '', expanded = false, text = '' }) {
  return `<button type="button" class="cp-swatch-btn" ${attrs} aria-haspopup="dialog" aria-expanded="${expanded}"
      aria-label="${esc(label)}: ${esc(hex)}"><span class="cp-chip" data-bg="${esc(hex)}"></span>${text}</button>`;
}

function row(esc, name, colors, current, extra = '') {
  if (!colors.length) return '';
  return `<div class="cp-row"><span class="cp-row-name">${esc(name)}</span>
    <div class="cp-strip" role="group" aria-label="${esc(name)}">${colors.map((c, i) => `<button type="button" class="cp-b ${normHex(c) === normHex(current) ? 'on' : ''}"
      data-cp-pick="${esc(c)}" data-bg="${esc(c)}" tabindex="${i ? -1 : 0}" aria-label="${esc(c)}${normHex(c) === normHex(current) ? ' (current)' : ''}" title="${esc(c)}">
      <span class="cp-hex ${lum(c) > 0.36 ? 'on-light' : 'on-dark'}">${esc(c.replace('#', ''))}</span></button>`).join('')}</div>${extra}</div>`;
}

/** The popover. o: { hex, title, palette: [hex], def: hex | null, edited, note } */
export function pickerHtml(esc, o) {
  const cur = normHex(o.hex) || '#000000';
  const groups = suggestions(cur, o.palette || []);
  const rec = recent();
  return `<div class="cp-pop" role="dialog" aria-label="${esc(o.title)}">
    <div class="cp-head"><span class="cp-now" data-bg="${esc(cur)}" aria-hidden="true"></span>
      <label class="cp-field"><span>Hex</span><input type="text" data-cp-hex value="${esc(cur)}" maxlength="7" spellcheck="false"
        autocomplete="off" aria-label="Hex colour, like #0072B2" pattern="#?[0-9A-Fa-f]{6}"></label>
      ${o.def ? `<button type="button" class="btn small ghost" data-cp-reset ${o.edited ? '' : 'disabled'} title="Back to the palette's colour">Default</button>` : ''}</div>
    ${row(esc, 'Palette', [...new Set((o.palette || []).map(normHex).filter(Boolean))], cur)}
    ${row(esc, 'Palette, lighter and darker', groups[2].colors.filter((c) => !(o.palette || []).map(normHex).includes(c)).slice(0, 10), cur)}
    ${row(esc, 'Tints and shades', groups[0].colors, cur)}
    ${row(esc, 'Analogous and complementary', groups[1].colors, cur)}
    ${row(esc, 'Recent', rec, cur)}
    <p class="cp-note">${esc(o.note || 'Any colour is checked: the figure check says when two groups become hard to tell apart.')}</p>
  </div>`;
}

// arrow keys move along a row of swatches (roving focus); Home and End jump to its ends
document.addEventListener('keydown', (e) => {
  const b = e.target.closest && e.target.closest('.cp-strip .cp-b');
  if (!b || !['ArrowRight', 'ArrowLeft', 'ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) return;
  const pop = b.closest('.cp-pop');
  const strips = [...pop.querySelectorAll('.cp-strip')];
  const strip = b.closest('.cp-strip');
  const all = [...strip.querySelectorAll('.cp-b')];
  const i = all.indexOf(b);
  let target = null;
  if (e.key === 'ArrowRight') target = all[Math.min(all.length - 1, i + 1)];
  else if (e.key === 'ArrowLeft') target = all[Math.max(0, i - 1)];
  else if (e.key === 'Home') target = all[0];
  else if (e.key === 'End') target = all[all.length - 1];
  else {
    const s = strips[strips.indexOf(strip) + (e.key === 'ArrowDown' ? 1 : -1)];
    if (s) { const xs = [...s.querySelectorAll('.cp-b')]; target = xs[Math.min(xs.length - 1, i)]; }
  }
  if (target) {
    e.preventDefault();
    all.forEach((x) => x.setAttribute('tabindex', '-1'));
    target.setAttribute('tabindex', '0');
    target.focus();
  }
});
