// The Figures editor's inspector (REDESIGN §3.5, option A "Inspector"): one docked, resizable panel to the right
// of the page, with collapsible sections in a fixed order: Journal, Show data as, Colours, Error bars, Axes, Text,
// Points, Layout (then the figure check). It shows only what applies to the selection (the whole figure, a panel,
// a text, a panel's data marks). Numbers in mm and pt scrub when their label is dragged and take typing; a value
// that is not the default shows a reset dot, and double-clicking the label resets it. Every change is a new
// version of the edit set (figedits.py), so undo and redo cover the inspector too.
//
// The 2026-12-05 review: Format holds the journal format (size rules, one segmented row) and the chart type of the
// selected panel (the plots its stored data suit, the others greyed with the reason); Colours shows each palette as
// one compact strip (palettestrip.js) in groups, the colour maps only where a panel draws one, and one colour per
// group through the app's own picker (colorpicker.js), never the native colour input.
import { icon } from './icons.js';
import { layoutGallery } from './figlayouts.js';
import { schemaRows } from './figschema.js';
import { groupTabsHtml, stripGridHtml, stripHtml } from './palettestrip.js';
import { swatchButton } from './colorpicker.js';

const SECTIONS = [
  ['journal', 'Format'], ['colours', 'Colours'], ['errors', 'Error bars'], ['axes', 'Axes'],
  ['text', 'Text'], ['points', 'Points'], ['layout', 'Layout'], ['check', 'Figure check'],
];
const COL_NAMES = { single: '1 col', onehalf: '1.5 col', double: '2 col' };
const ROLE_NAMES = { title: 'Title', 'axis label': 'Axis label', ticks: 'Tick labels', legend: 'Legend entry', label: 'Label from the data',
  annotation: 'Annotation', data: 'Data mark' };
const store = {
  get(k, d) { try { const v = localStorage.getItem(`ba.fi.${k}`); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem(`ba.fi.${k}`, JSON.stringify(v)); } catch { /* private window: not kept */ } },
};
const r1 = (x) => Math.round(x * 10) / 10;

// ------------------------------------------------------------------ what applies to the selection
function scopeOf(E) {
  const { kind, pid } = E.S.sel;
  if (kind === 'panel' || kind === 'data') return pid;
  return '*';
}
function panelMeta(E, pid) { return (E.panelOf(pid) || {}).meta || {}; }
function resultsPanels(E) {
  return E.page().cells.map((c) => E.panelOf(c.id)).filter((p) => p && (p.meta || {}).kind === 'results');
}
function applies(E, key) {
  const { kind, pid } = E.S.sel;
  const isText = ['text', 'annotation', 'letter'].includes(kind);
  const res = pid ? panelMeta(E, pid).kind === 'results' : resultsPanels(E).length > 0;
  switch (key) {
    case 'journal': return !isText;
    case 'colours': return !isText && (E.S.data.series || []).length > 0;
    case 'errors': return !isText && res;
    case 'axes': return !isText && (kind === 'page' ? true : res);
    case 'text': return isText || kind === 'panel' || kind === 'page';
    case 'points': return !isText && res;
    case 'layout': return kind === 'page' || kind === 'panel';
    case 'check': return true;
    default: return true;
  }
}

// ------------------------------------------------------------------ the details in force (figstyle.details_for)
function details(E, scope) {
  const sys = E.S.data.system;
  const d = {};
  for (const [k, s] of Object.entries(sys.details)) d[k] = s.default;
  const st = E.S.data.style;
  for (const k of ['error', 'brackets', 'p_format', 'show_ns']) if (st[k] !== undefined && st[k] !== null) d[k] = st[k];
  const det = E.S.edits.details || {};
  Object.assign(d, det['*'] || {});
  if (scope !== '*') Object.assign(d, det[scope] || {});
  return d;
}
function own(E, scope, k) { return ((E.S.edits.details || {})[scope] || {})[k]; }

// ------------------------------------------------------------------ controls
function num(E, { k, label, value, def, min, max, step, unit, scope, kind = 'detail', disabled = false, nondef: force }) {
  const { esc } = E.ctx;
  const v = value === null || value === undefined ? '' : r1(value * (step < 0.1 ? 100 : 1)) / (step < 0.1 ? 100 : 1);
  const nondef = force !== undefined ? force : (value !== null && value !== undefined && def !== undefined && def !== null
    ? Math.abs(Number(value) - Number(def)) > 1e-9 : value !== null && value !== undefined && value !== '' && def === null);
  return `<div class="fi-row fi-num ${nondef ? 'nondef' : ''}" data-fi-num="${esc(k)}" data-kind="${kind}" data-scope="${esc(scope || '*')}"
      data-min="${min}" data-max="${max}" data-step="${step}" ${def !== undefined && def !== null ? `data-default="${def}"` : ''}>
    <span class="fi-scrub" title="Drag to change; double-click to reset" aria-hidden="true">${esc(label)}</span>
    <span class="fi-val"><input type="number" aria-label="${esc(label)}${unit ? ` (${unit})` : ''}" min="${min}" max="${max}" step="${step}" value="${v}" ${disabled ? 'disabled' : ''}>${unit ? `<span class="fi-unit">${unit}</span>` : ''}</span>
    <button type="button" class="fi-reset" data-fi="reset-num" aria-label="Reset ${esc(label)}" title="Reset to the default" ${nondef ? '' : 'hidden'}></button>
  </div>`;
}
function seg(E, { k, label, value, options, scope, kind = 'detail', def }) {
  const { esc } = E.ctx;
  const nondef = def !== undefined && value !== def;
  return `<div class="fi-row ${nondef ? 'nondef' : ''}"><span class="fi-lab">${esc(label)}</span>
    <div class="seg small fi-seg" role="group" aria-label="${esc(label)}">${options.map(([v, l, dis, why]) => `<button type="button" data-fi="set" data-kind="${kind}" data-k="${esc(k)}" data-v="${esc(v)}" data-scope="${esc(scope || '*')}"
      class="${String(value) === String(v) ? 'on' : ''}" aria-pressed="${String(value) === String(v)}" ${dis ? `disabled title="${esc(why || '')}"` : ''}>${esc(l)}</button>`).join('')}</div>
    ${nondef ? `<button type="button" class="fi-reset" data-fi="reset-k" data-kind="${kind}" data-k="${esc(k)}" data-scope="${esc(scope || '*')}" aria-label="Reset ${esc(label)}" title="Reset to the default"></button>` : ''}</div>`;
}

function section(E, key, title, inner, hint = '') {
  const closed = (store.get('collapsed', {}))[key];
  return `<section class="fi-sec ${closed ? 'closed' : ''}" data-sec="${key}">
    <h3><button type="button" class="fi-head" data-fi="toggle" data-sec="${key}" aria-expanded="${!closed}">
      <span class="fi-chev" aria-hidden="true">${icon('chevron-down', 14)}</span>${title}${hint ? `<span class="hint"> (${hint})</span>` : ''}</button></h3>
    <div class="fi-body" ${closed ? 'hidden' : ''}>${inner}</div></section>`;
}

// ------------------------------------------------------------------ sections
// Format: the journal format (size rules) for the whole figure, then the chart type of the selection
function formatSec(E) {
  const { kind } = E.S.sel;
  return `${kind === 'page' ? journalHtml(E) : journalLine(E)}
    <div class="fi-sub" id="fi-chart-head">Chart type</div>
    ${chartHtml(E)}`;
}

// one line when a panel is selected: the format is the figure's, changed with the whole figure selected
function journalLine(E) {
  const { esc } = E.ctx;
  const P = E.page();
  return `<p class="fi-jline"><span>${esc(E.S.data.preset.name)}, ${esc(COL_NAMES[P.journal] || 'custom')} (${r1(P.width_mm)} mm)</span>
    <button type="button" class="btn small ghost" data-fe="select-page">Change format</button></p>`;
}

function journalHtml(E) {
  const { esc } = E.ctx;
  const D = E.S.data, P = E.page(), pre = D.preset;
  const presets = D.system.presets;
  const cur = D.edits.preset || pre.key;
  const cols = Object.entries(P.columns || {});
  const lo = pre.text_min, hi = pre.text_max;
  const now = presets.find((p) => p.key === cur) || pre;
  return `<div class="fi-stack"><span class="fi-lab" id="fi-journal-lab">Journal format</span>
      <div class="seg small fi-seg fi-presets" role="radiogroup" aria-labelledby="fi-journal-lab">${presets.map((p) => `<button type="button" role="radio" data-fi="preset" data-v="${p.key}"
        class="fi-preset ${p.key === cur ? 'on' : ''}" aria-checked="${p.key === cur}" title="${esc(`${p.name}: ${(p.keywords || []).join(', ')}. ${p.rules_from ? `Sizes from ${p.rules_from}` : 'App sizes'}.`)}">${esc(p.name)}</button>`).join('')}</div></div>
    <p class="fi-jsub">${(now.keywords || []).map(esc).join(', ')}${now.verified === false ? ' <span class="fi-badge warn">unverified</span>' : ''}${now.app_preset ? ' <span class="fi-badge">app sizes</span>' : ''}</p>
    <div class="fi-row"><span class="fi-lab">Width</span><div class="seg small fi-seg" role="radiogroup" aria-label="Page width">${cols.map(([k, w]) => `<button type="button" role="radio" data-fi="column" data-v="${k}" class="${P.journal === k ? 'on' : ''}" aria-checked="${P.journal === k}" title="${w} mm">${COL_NAMES[k]}</button>`).join('')}</div></div>
    ${num(E, { k: 'page_w', kind: 'page', label: 'Page width', value: P.width_mm, def: (P.columns || {})[P.journal] || P.width_mm, min: 40, max: 300, step: 1, unit: 'mm' })}
    ${num(E, { k: 'text_size', kind: 'top', label: 'Text size', value: D.text_size, def: pre.text_default, min: lo, max: hi, step: 0.5, unit: 'pt' })}
    ${num(E, { k: 'letter_size', kind: 'letters', label: 'Panel letters', value: P.letter_size, def: pre.letter.size_used, min: D.min_pt, max: D.max_pt, step: 0.5, unit: 'pt' })}
    <details class="fi-rules"><summary>Size rules of ${esc(pre.name)}</summary>
      ${pre.note ? `<p class="fi-note ${pre.verified === false ? 'warn' : ''}">${esc(pre.note)}</p>` : ''}
      <dl class="fi-kv"><dt>Letters</dt><dd>${esc(pre.letter.case || '')}case, ${esc(pre.letter.weight || 'bold')}${pre.letter.size ? '' : ' (size: the guide does not say)'}</dd>
        <dt>Lines</dt><dd>at least ${pre.line_min_used} pt</dd><dt>Font</dt><dd>${esc(pre.font.join(', '))}</dd>
        <dt>Height</dt><dd>${pre.max_height_mm ? `at most ${pre.max_height_mm} mm` : esc(pre.max_height_note || '—')}</dd></dl>
      <p class="hint">A format is a set of size rules from a journal's author guide, not a journal's look. ${esc(pre.rules_note || '')} Source: ${esc(pre.source)}</p>
    </details>`;
}

// small drawings of each chart type (40 × 28, the axes drawn by the caller); colours are data colours (figures.css)
const THUMB = {
  dots: '<circle cx="10" cy="20" r="1.6"/><circle cx="12" cy="17" r="1.6"/><circle cx="9" cy="15" r="1.6"/><path d="M6 17.5h9M10.5 13v8" class="k"/><circle cx="28" cy="10" r="1.6" class="b"/><circle cx="30" cy="7" r="1.6" class="b"/><circle cx="27" cy="6" r="1.6" class="b"/><path d="M24 8h9M28.5 4v8" class="k"/>',
  box: '<rect x="6" y="13" width="9" height="8" class="f"/><path d="M6 17h9M10.5 10v3M10.5 21v3" class="k"/><rect x="24" y="5" width="9" height="7" class="f b"/><path d="M24 8h9M28.5 2v3M28.5 12v3" class="k"/>',
  violin: '<path d="M10.5 9c4 4 4 9 0 14c-4-5-4-10 0-14z" class="f"/><path d="M28.5 2c4 4 4 8 0 12c-4-4-4-8 0-12z" class="f b"/><circle cx="10.5" cy="17" r="1.2" class="k"/><circle cx="28.5" cy="8" r="1.2" class="k"/>',
  bar: '<rect x="6" y="15" width="9" height="11" class="f"/><rect x="24" y="7" width="9" height="19" class="f b"/><circle cx="9" cy="17" r="1.2"/><circle cx="12" cy="16" r="1.2"/><circle cx="27" cy="9" r="1.2" class="b"/><circle cx="30" cy="8" r="1.2" class="b"/>',
  superplot: '<circle cx="9" cy="19" r="2.6" class="k1"/><circle cx="12" cy="16" r="2.6" class="k2"/><circle cx="8" cy="15" r="1" class="k1"/><circle cx="13" cy="20" r="1" class="k2"/><circle cx="27" cy="8" r="2.6" class="k1"/><circle cx="30" cy="6" r="2.6" class="k2"/><circle cx="26" cy="11" r="1" class="k2"/>',
  strip: '<circle cx="10" cy="21" r="1.6"/><circle cx="12" cy="17" r="1.6"/><circle cx="9" cy="14" r="1.6"/><circle cx="11.5" cy="23.5" r="1.6"/><circle cx="28" cy="10" r="1.6" class="b"/><circle cx="30" cy="6.5" r="1.6" class="b"/><circle cx="27" cy="4" r="1.6" class="b"/><circle cx="29.5" cy="13" r="1.6" class="b"/>',
  estimation: '<circle cx="8" cy="20" r="1.4"/><circle cx="10" cy="22" r="1.4"/><circle cx="9" cy="17.5" r="1.4"/><circle cx="18" cy="9" r="1.4" class="b"/><circle cx="20" cy="11" r="1.4" class="b"/><circle cx="19" cy="6.5" r="1.4" class="b"/><path d="M36 3v22" class="k"/><path d="M31 5v10" class="k"/><circle cx="31" cy="9" r="1.9" class="k"/><path d="M11 20h25" class="dash"/>',
  histogram: '<path d="M5 26V19h4v-8h4v5h4v10" class="ln"/><path d="M15 26V21h4V8h4v4h4v6h4v8" class="ln b"/>',
  ecdf: '<path d="M4 25h5v-5h4v-6h4v-5h5v-5h15" class="ln"/><path d="M10 25h6v-3h4v-5h5v-6h4v-6h8" class="ln b"/>',
  km: '<path d="M4 4h7v4h6v5h8v3h12" class="ln"/><path d="M4 4h5v6h5v6h6v5h17" class="ln b"/><path d="M28 14v4M33 19v4" class="k"/>',
  cuminc: '<path d="M4 25h7v-4h6v-5h8v-3h12" class="ln"/><path d="M4 25h5v-6h5v-6h6v-5h17" class="ln b"/>',
  forest: '<path d="M20 3v23" class="dash"/><path d="M10 8h16M14 15h18M7 22h11" class="k"/><rect x="16" y="6.5" width="3" height="3" class="sq"/><rect x="21.5" y="13.5" width="3" height="3" class="sq"/><rect x="11" y="20.5" width="3" height="3" class="sq"/>',
  survival_hist: '<rect x="6" y="14" width="6" height="12" class="f"/><rect x="13" y="8" width="6" height="18" class="f"/><rect x="20" y="16" width="6" height="10" class="f"/><rect x="27" y="20" width="6" height="6" class="f"/>',
  survival_bar: '<rect x="8" y="12" width="9" height="14" class="f"/><rect x="24" y="6" width="9" height="20" class="f b"/>',
  growth_mean: '<path d="M5 24L13 21L21 16L29 10L36 5" class="ln b"/><path d="M5 24L13 23L21 21L29 19L36 17" class="ln"/><path d="M21 13v6M29 7v6M29 17v4" class="k"/>',
  spaghetti: '<path d="M5 25L12 22L20 17L28 11L36 5" class="thin b"/><path d="M5 25L12 23L20 20L28 15L33 9" class="thin b"/><path d="M5 25L12 24L20 22L28 20L36 18" class="thin"/><path d="M5 25L12 24.5L20 23L28 22L36 21" class="thin"/><path d="M5 25L12 23L20 19L26 14" class="thin b"/>',
  waterfall: '<path d="M3 11h35" class="k"/><rect x="5" y="3" width="3" height="8" class="f b"/><rect x="9" y="5" width="3" height="6" class="f"/><rect x="13" y="8" width="3" height="3" class="f b"/><rect x="17" y="11" width="3" height="3" class="f"/><rect x="21" y="11" width="3" height="6" class="f b"/><rect x="25" y="11" width="3" height="9" class="f b"/><rect x="29" y="11" width="3" height="12" class="f"/><rect x="33" y="11" width="3" height="14" class="f b"/>',
  growth_final_bar: '<rect x="8" y="10" width="9" height="16" class="f"/><rect x="24" y="16" width="9" height="10" class="f b"/>',
  curve: '<path d="M4 6C15 6 17 22 37 22" class="ln"/><circle cx="6" cy="6" r="1.4"/><circle cx="13" cy="7.5" r="1.4"/><circle cx="19" cy="14" r="1.4"/><circle cx="26" cy="20" r="1.4"/><circle cx="34" cy="22" r="1.4"/>',
  ic50: '<path d="M8 8h14M14 15h18M10 22h12" class="k"/><circle cx="15" cy="8" r="1.9"/><circle cx="23" cy="15" r="1.9" class="b"/><circle cx="16" cy="22" r="1.9" class="g"/>',
  dose_bars: '<rect x="6" y="6" width="5" height="20" class="f"/><rect x="13" y="8" width="5" height="18" class="f"/><rect x="20" y="15" width="5" height="11" class="f"/><rect x="27" y="22" width="5" height="4" class="f"/>',
  flow_density: '<circle cx="18" cy="16" r="8" class="d1"/><circle cx="17" cy="16" r="5" class="d2"/><circle cx="17" cy="16" r="2.4" class="d3"/><circle cx="31" cy="7" r="3.5" class="d1"/><circle cx="31" cy="7" r="1.6" class="d2"/>',
  flow_dot: '<g class="dt"><circle cx="12" cy="14" r=".9"/><circle cx="15" cy="18" r=".9"/><circle cx="18" cy="13" r=".9"/><circle cx="20" cy="17" r=".9"/><circle cx="16" cy="15" r=".9"/><circle cx="22" cy="20" r=".9"/><circle cx="13" cy="20" r=".9"/><circle cx="19" cy="21" r=".9"/><circle cx="24" cy="15" r=".9"/><circle cx="30" cy="7" r=".9"/><circle cx="32" cy="9" r=".9"/><circle cx="29" cy="9.5" r=".9"/><circle cx="33" cy="6" r=".9"/></g>',
  flow_contour: '<ellipse cx="18" cy="16" rx="9" ry="6.5" class="ln"/><ellipse cx="17.5" cy="16" rx="5.5" ry="3.8" class="ln"/><ellipse cx="17" cy="16" rx="2.3" ry="1.6" class="ln"/><ellipse cx="31" cy="7" rx="3.6" ry="2.6" class="ln"/>',
  flow_hist: '<path d="M4 26C9 26 9 9 13 9S17 26 21 26S25 13 29 13S33 26 37 26" class="ln"/><path d="M21 3v23" class="dash"/>',
  fc_dots: '<path d="M3 16h35" class="dash"/><circle cx="9" cy="16" r="1.4"/><circle cx="12" cy="15" r="1.4"/><circle cx="10.5" cy="17.5" r="1.4"/><path d="M7 16h7" class="k"/><circle cx="27" cy="7" r="1.4" class="b"/><circle cx="30" cy="9" r="1.4" class="b"/><circle cx="28.5" cy="5" r="1.4" class="b"/><path d="M25 7h7" class="k"/>',
  fc_bars: '<path d="M3 16h35" class="dash"/><rect x="7" y="15" width="7" height="1" class="f"/><rect x="25" y="6" width="7" height="10" class="f b"/><circle cx="28" cy="7" r="1.2" class="b"/><circle cx="30" cy="9" r="1.2" class="b"/>',
  embedding: '<g><circle cx="11" cy="9" r="1.3"/><circle cx="13" cy="11" r="1.3"/><circle cx="10" cy="12" r="1.3"/><circle cx="12.5" cy="7.5" r="1.3"/></g><g class="b"><circle cx="27" cy="18" r="1.3"/><circle cx="29" cy="20" r="1.3"/><circle cx="26" cy="21" r="1.3"/><circle cx="30" cy="17" r="1.3"/></g><g class="g"><circle cx="15" cy="21" r="1.3"/><circle cx="17" cy="23" r="1.3"/><circle cx="14" cy="23.5" r="1.3"/></g>',
  dotplot: '<circle cx="10" cy="7" r="2.6" class="dk"/><circle cx="18" cy="7" r="1.1" class="lt"/><circle cx="26" cy="7" r="0.8" class="lt"/><circle cx="10" cy="15" r="1" class="lt"/><circle cx="18" cy="15" r="2.8" class="dk"/><circle cx="26" cy="15" r="1.4" class="lt"/><circle cx="10" cy="23" r="0.9" class="lt"/><circle cx="18" cy="23" r="1.3" class="lt"/><circle cx="26" cy="23" r="2.7" class="dk"/>',
  composition: '<rect x="7" y="4" width="7" height="8" class="f"/><rect x="7" y="12" width="7" height="6" class="f b"/><rect x="7" y="18" width="7" height="8" class="f g"/><rect x="18" y="4" width="7" height="5" class="f"/><rect x="18" y="9" width="7" height="10" class="f b"/><rect x="18" y="19" width="7" height="7" class="f g"/><rect x="29" y="4" width="7" height="10" class="f"/><rect x="29" y="14" width="7" height="5" class="f b"/><rect x="29" y="19" width="7" height="7" class="f g"/>',
};

// the chart types offered for the selection: a panel's own (its data's kind), or for the whole figure the group
// comparisons' (a type is offered when at least one group panel supports it)
function chartOptions(E) {
  const scope = scopeOf(E);
  const sys = E.S.data.system.charts || { charts: {}, kinds: {} };
  const sa = E.S.edits.show_as || {};
  if (scope === '*') {
    const metas = resultsPanels(E).map((p) => p.meta);
    if (!metas.length) return { scope, opts: [], current: 'auto', kindName: '' };
    const keys = (sys.kinds.group || {}).charts || (metas[0].charts || metas[0].forms || []).map((o) => o.key);
    const opts = keys.map((k) => {
      const per = metas.map((m) => (m.charts || m.forms || []).find((o) => o.key === k)).filter(Boolean);
      const ok = per.some((o) => o.ok);
      const base = per[0] || { key: k, label: (sys.charts[k] || {}).label || k, hint: '' };
      return { ...base, ok, why: ok ? '' : (base.why || 'no panel supports it') };
    });
    return { scope, opts, current: sa['*'] || 'auto', kindName: 'every group panel', n: metas.length };
  }
  const m = panelMeta(E, scope);
  const opts = m.charts || m.forms || [];
  const kindKeys = new Set(opts.map((o) => o.key));
  const own = kindKeys.has(sa[scope]) ? sa[scope] : (kindKeys.has(sa['*']) ? sa['*'] : 'auto');
  return { scope, opts, current: own, drawn: m.chart || m.form, kindName: ((sys.kinds[m.chart_kind || 'group'] || {}).name || ''),
    kind: m.chart_kind || (m.forms ? 'group' : null) };
}

function chartHtml(E) {
  const { esc } = E.ctx;
  const { scope, opts, current, drawn, kind, n } = chartOptions(E);
  const c = scope !== '*' ? E.cellOf(scope) : null;
  if (!opts.length) {
    return `<p class="hint fi-chart-none">${scope === '*' ? 'Select a panel to change its chart type.' : 'Only one chart suits this panel’s data, so it has no other types.'}</p>`;
  }
  const on = (o) => current === o.key || (current === 'auto' && drawn === o.key);
  const ok = opts.filter((o) => o.ok), off = opts.filter((o) => !o.ok);
  const auto = kind === 'group' || scope === '*' ? 'Automatic: dots below n = 20, a box above' : 'Automatic: the panel’s own chart';
  // the types the data suit are chips; the others are listed under them, greyed, each with its reason in a line
  return `<div class="fi-charts" role="radiogroup" aria-labelledby="fi-chart-head">${ok.map((o) => `<button type="button" role="radio" class="fi-form ${on(o) ? 'on' : ''}"
      data-fi="form" data-v="${esc(o.key)}" data-scope="${esc(scope)}" aria-checked="${on(o)}" title="${esc(o.hint)}">
      <svg viewBox="0 0 40 28" class="fi-thumb" aria-hidden="true"><path d="M3 2v24h35" class="ax"/>${THUMB[o.key] || ''}</svg>
      <span class="fi-form-name">${esc(o.label)}</span></button>`).join('')}</div>
    ${ok.some((o) => o.warn && on(o)) ? `<p class="fi-note warn">${esc(ok.find((o) => o.warn && on(o)).warn)}</p>` : ''}
    ${off.length ? `<details class="fi-off" ${scope !== '*' ? 'open' : ''}><summary><span class="fi-off-head">Not suited to these data (${off.length})</span>
      <span class="fi-off-names">${esc(off.map((o) => o.label).join(', '))}</span></summary>
      <ul class="fi-whys">${off.map((o) => `<li class="fi-why-row" data-v="${esc(o.key)}" title="${esc(`${o.label}: ${o.why}`)}">
        <svg viewBox="0 0 40 28" class="fi-thumb off" aria-hidden="true"><path d="M3 2v24h35" class="ax"/>${THUMB[o.key] || ''}</svg>
        <span><b>${esc(o.label)}</b> <span class="fi-why-text">${esc(o.short || o.why)}</span></span></li>`).join('')}</ul></details>` : ''}
    <div class="fi-chart-acts"><span class="hint">${current === 'auto' ? esc(auto) : esc(`Chosen for ${scope === '*' ? `every group panel (${n})` : `panel ${c ? c.letter : ''}`}`)}</span>
      ${current !== 'auto' ? `<button type="button" class="btn small ghost" data-fi="form" data-v="auto" data-scope="${esc(scope)}">Automatic</button>` : ''}
      ${scope !== '*' && current !== 'auto' && kind === 'group' ? `<button type="button" class="btn small ghost" data-fi="form-all" data-v="${esc(current)}">Apply to all group panels</button>` : ''}</div>`;
}

function chartLabel(E, key) {
  const c = ((E.S.data.system.charts || {}).charts || {})[key];
  return c ? c.label : ((E.S.data.system.forms || []).find((f) => f.key === key) || {}).label || key;
}

// Colours: palette strips by group (tabs), the colour maps where a panel draws one, one colour per group
const PAL_KIND = { few: 'categorical', categorical: 'categorical', journal: 'categorical', themes: 'categorical', examples: 'categorical', sequential: 'continuous', diverging: 'diverging' };
function paletteTab(E) {
  const D = E.S.data;
  if (E.S.palTab) return E.S.palTab;
  const curP = (D.system.palettes || []).find((p) => p.key === D.palette_key);
  return (curP && curP.group) || 'few';
}
function coloursSec(E) {
  const { esc } = E.ctx;
  const D = E.S.data;
  const pals = D.system.palettes || [];
  const nGroups = D.n_groups || (D.series_by === 'group' ? (D.series || []).length : 0);
  const groups = (D.system.palette_groups || []).filter((g) => PAL_KIND[g.key] === 'categorical');
  const tab = paletteTab(E);
  const curGroup = (pals.find((p) => p.key === D.palette_key) || {}).group;
  const items = pals.filter((p) => p.kind === 'categorical' && p.group === tab).map((p) => {
    const short = nGroups && p.colors.length < nGroups;
    return { p, selected: p.key === D.palette_key, disabled: short, data: `data-fi="palette" data-v="${esc(p.key)}"`,
      why: short ? `${p.colors.length} colours for ${nGroups} groups: two groups would share a colour` : '',
      note: short ? `${p.colors.length} colours` : '' };
  });
  const selP = pals.find((p) => p.key === D.palette_key);
  const chk = (D.check || []).find((x) => x.key === 'colors');
  const ser = D.series || [];
  return `${groupTabsHtml(esc, groups.map((g) => ({ ...g, mark: g.key === curGroup && g.key !== tab })), tab, 'data-fi="ptab" data-v')}
    ${stripGridHtml(esc, items, { label: `${(groups.find((g) => g.key === tab) || {}).name || 'Palettes'}` })}
    ${selP ? `<p class="fi-pal-check" title="${esc(selP.check_text || selP.note || '')}">${selP.labels && selP.labels.length ? `<span class="fi-badge ${selP.cvd_safe === false ? 'warn' : ''}">${esc(selP.labels.join(', '))}</span> ` : ''}<span class="hint">${esc(String(selP.check_text || selP.note || '').split('; ')[0].replace(/\.$/, ''))}.</span></p>` : ''}
    ${mapsHtml(E)}
    ${ser.length ? `<div class="fi-sub">One colour per ${D.series_by === 'group' ? 'group' : 'sample'}, in every panel</div>
    <ul class="fe-series">${ser.map((s, i) => `<li>${swatchButton(esc, { hex: s.color, label: `Colour of ${s.name}`, expanded: E.S.popover === i,
      attrs: `data-fe="color-menu" data-i="${i}"`, text: `<span class="cp-name">${esc(s.name)}</span><span class="cp-hexlab">${esc(s.color)}</span>${s.edited ? '<span class="hint">changed</span>' : ''}` })}
        ${E.S.popover === i ? E.colorPopover(s, i) : ''}</li>`).join('')}</ul>` : ''}
    ${chk && !chk.ok ? `<p class="fe-warn"><span class="bang">!</span>${esc(chk.text)}</p>` : ''}
    ${stylesHtml(E, 'colours')}`;
}

// sequential and diverging maps as gradient strips, offered only where a shown panel draws that kind of map
function mapsHtml(E) {
  const { esc } = E.ctx;
  const D = E.S.data;
  const used = new Set(D.maps_used || []);
  const pals = D.system.palettes || [];
  const block = (kind, title, cur, act, why) => {
    const ps = pals.filter((p) => p.group === kind);
    if (!ps.length) return '';
    const off = !used.has(kind);
    return `<div class="fi-map"><span class="fi-map-name">${esc(title)}</span>
      ${stripGridHtml(esc, ps.map((p) => ({ p, selected: p.key === cur && !off, disabled: off, why: off ? why : '',
        data: `data-fi="${act}" data-v="${esc(p.key)}"` })), { label: title, cls: 'maps' })}
      ${off ? `<p class="hint fi-map-off">${esc(why)}</p>` : ''}</div>`;
  };
  const seq = block('sequential', 'Sequential', D.continuous_key || 'viridis', 'continuous',
    'No panel here draws a density or a heat map of a magnitude.');
  const div = block('diverging', 'Diverging', D.diverging_key || 'rdbu', 'diverging',
    'No panel here shows data with a midpoint (z-scores, log2 fold change): a diverging map would invent one.');
  const usedHtml = [used.has('sequential') ? seq : '', used.has('diverging') ? div : ''].join('');
  const unused = [used.has('sequential') ? '' : seq, used.has('diverging') ? '' : div].join('');
  // maps no shown panel draws stay folded: their names and why, one line until opened
  const names = [used.has('sequential') ? '' : 'sequential', used.has('diverging') ? '' : 'diverging'].filter(Boolean);
  return `<div class="fi-maps">${usedHtml}${unused ? `<details class="fi-maps-off"><summary>${names.length === 2 ? 'Sequential and diverging maps' : `${names[0][0].toUpperCase()}${names[0].slice(1)} maps`}: no panel here draws one</summary>${unused}</details>` : ''}</div>`;
}


// ------------------------------------------------------------------ lab styles: a figure's look kept by name
// Saved here ("Save this look as a lab style…": palette, colours by group, "Show data as", details, optionally the
// format) or from the match card; applied to every panel or the selected one as a normal edit (undo takes it back).
function styleWords(E, s) {
  const f = (E.S.data.system.forms || []).find((x) => x.key === s.show_as);
  return [f ? f.label.toLowerCase() : '', s.details && s.details.error ? ({ sd: 'SD', sem: 'SEM', ci95: '95% CI' }[s.details.error] || '') : '',
    s.preset ? ((E.S.data.system.presets || []).find((p) => p.key === s.preset) || {}).name || '' : ''].filter(Boolean).join(', ');
}
function stylesHtml(E, where) {
  const { esc } = E.ctx;
  const D = E.S.data, styles = D.styles || [];
  const scope = scopeOf(E), c = scope !== '*' ? E.cellOf(scope) : null;
  const pals = Object.fromEntries((D.system.palettes || []).map((p) => [p.key, p]));
  const cur = (D.lab_style || {}).slug;
  const list = styles.map((s) => {
    const sw = (s.builtin && s.swatches ? s.swatches : ((pals[s.palette] || {}).colors || [])).slice(0, 5);
    const words = styleWords(E, s);
    const name = E.S.styleRename === s.slug
      ? `<form class="fi-style-name" data-fi-rename="${esc(s.slug)}"><input type="text" value="${esc(s.name)}" aria-label="New name of the lab style ${esc(s.name)}"></form>`
      : `<span class="fi-style-name"><b>${esc(s.name)}</b><span class="hint">${esc([s.provenance, s.shared ? 'shared' : '', s.builtin ? 'built-in' : '', words].filter(Boolean).join(', '))}</span></span>`;
    // one compact row per style: its colours as a strip, its name, Apply; a saved style's own actions under it
    return `<li class="fi-style ${cur === s.slug ? 'on' : ''}" data-style="${esc(s.slug)}" title="${esc([s.name, s.provenance, s.shared ? 'shared' : '', words].filter(Boolean).join(', '))}">
      <span class="ps-bar mini" aria-hidden="true">${sw.map((x) => `<span class="ps-b" data-bg="${x}"></span>`).join('')}</span>${name}
      <button type="button" class="btn small ghost fi-style-go" data-fi="style-apply" data-v="${esc(s.slug)}" data-scope="*" aria-label="Apply ${esc(s.name)} to every panel">Apply</button>
      ${s.builtin ? '' : `<div class="fi-style-acts">
        ${c ? `<button type="button" class="btn small ghost" data-fi="style-apply" data-v="${esc(s.slug)}" data-scope="${esc(c.id)}">Panel ${esc(c.letter)} only</button>` : ''}
        <button type="button" class="btn small ghost" data-fi="style-rename" data-v="${esc(s.slug)}">${E.S.styleRename === s.slug ? 'Save name' : 'Rename'}</button>
        <button type="button" class="btn small ghost" data-fi="style-delete" data-v="${esc(s.slug)}">${E.S.styleDelete === s.slug ? 'Delete it?' : 'Delete'}</button></div>`}</li>`;
  }).join('');
  return `<div class="fi-sub">Lab styles</div>${styles.length ? `<ul class="fi-styles">${list}</ul>` : '<p class="hint">None yet: save this figure’s look to use it on any analysis.</p>'}
    ${saveFormHtml(E, where)}`;
}
function saveFormHtml(E, where) {
  const { esc } = E.ctx;
  if (E.S.styleForm !== where) return `<div class="row"><button type="button" class="btn small" data-fi="style-save-open" data-where="${where}">${icon('save', 14)} Save this look as a lab style…</button></div>`;
  const scope = scopeOf(E), c = scope !== '*' ? E.cellOf(scope) : null;
  const roots = E.S.styleRoots || [];
  return `<form class="fi-style-form" data-fi-save="${where}">
    <label class="fe-field">Name<input type="text" name="name" required maxlength="60" placeholder="e.g. Lab muted boxes"></label>
    <label class="fi-row fi-check"><input type="checkbox" name="include_format"> Include the format (${esc(E.S.data.preset.name)})</label>
    ${roots.length ? `<select name="share_root" aria-label="Where to keep the lab style"><option value="">Keep it on this computer</option>${roots.map((r) => `<option value="${esc(r.id)}">Share in ${esc(r.label)}</option>`).join('')}</select>` : ''}
    <p class="hint">Keeps the palette, the colours by group, “Show data as” and the details${c ? ` of panel ${esc(c.letter)} (over the figure’s)` : ''}. Texts and data are never part of a look.</p>
    <div class="kc-row"><button class="btn small primary">Save lab style</button><button type="button" class="btn small" data-fi="style-save-cancel">Cancel</button></div></form>`;
}
let lastE = null;                 // the editor the inspector was last drawn for (its forms submit through it)
document.addEventListener('submit', async (e) => {
  const f = e.target.closest && e.target.closest('[data-fi-save],[data-fi-rename]');
  if (!f || !lastE) return;
  e.preventDefault(); e.stopPropagation();
  const E = lastE, { api, toast } = E.ctx;
  try {
    if (f.dataset.fiSave) {
      const name = f.name.value.trim();
      if (!name) return;
      const r = await api(`/api/runs/${encodeURIComponent(E.S.run.id)}/figure-styles`, { method: 'POST',
        json: { name, scope: scopeOf(E), include_format: f.include_format.checked, share_root: (f.share_root && f.share_root.value) || null } });
      E.S.data.styles = r.styles; E.S.styleForm = null;
      toast(`Saved the lab style “${name}”: apply it to any analysis from the Lab styles list.`);
    } else {
      const v = f.querySelector('input').value.trim();
      if (!v) return;
      const r = await api(`/api/figure-styles/${encodeURIComponent(f.dataset.fiRename)}`, { method: 'PUT', json: { name: v } });
      E.S.data.styles = r.styles; E.S.styleRename = null;
    }
    E.render();
  } catch (err) { toast(String(err.message || err), true); }
}, true);
async function styleAction(E, act, t) {
  const { api, toast } = E.ctx;
  const slug = t.dataset.v, s = (E.S.data.styles || []).find((x) => x.slug === slug);
  if (act === 'style-save-open') {
    E.S.styleForm = t.dataset.where;
    if (!E.S.styleRoots) { try { E.S.styleRoots = ((await api('/api/library')).roots || []).filter((r) => r.online); } catch { E.S.styleRoots = []; } }
    E.render();
    document.querySelector('.fi-style-form input[name="name"]')?.focus();
    return;
  }
  if (act === 'style-save-cancel') { E.S.styleForm = null; E.render(); return; }
  if (!s) return;
  if (act === 'style-apply') {
    const sc = t.dataset.scope || '*';
    E.serverEdit(`/api/runs/${encodeURIComponent(E.S.run.id)}/figure-styles/${encodeURIComponent(slug)}/apply`, { scope: sc },
      `Lab style “${s.name}”${sc === '*' ? '' : ` (panel ${(E.cellOf(sc) || {}).letter || ''})`}`);
    return;
  }
  if (act === 'style-rename') {
    if (E.S.styleRename === slug) { document.querySelector(`[data-fi-rename="${CSS.escape(slug)}"]`)?.requestSubmit(); return; }
    E.S.styleRename = slug; E.render();
    const inp = document.querySelector(`[data-fi-rename="${CSS.escape(slug)}"] input`); if (inp) { inp.focus(); inp.select(); }
    return;
  }
  if (act === 'style-delete') {
    if (E.S.styleDelete !== slug) { E.S.styleDelete = slug; E.render(); return; }
    try {
      const r = await api(`/api/figure-styles/${encodeURIComponent(slug)}`, { method: 'DELETE' });
      E.S.data.styles = r.styles; E.S.styleDelete = null; E.render();
      toast(`Deleted the lab style “${s.name}” (figures that used it keep their look).`);
    } catch (err) { toast(String(err.message || err), true); }
  }
}

function errorsSec(E) {
  const scope = scopeOf(E);
  const d = details(E, scope);
  const supported = scope === '*' ? ['sd', 'sem', 'ci95'] : (panelMeta(E, scope).errors || ['sd', 'sem', 'ci95']);
  const names = { sd: 'SD', sem: 'SEM', ci95: '95% CI' };
  const why = supported.length === 1 ? 'only the stored 95% CI exists for this panel (qPCR: from the test on ΔCt)' : '';
  return `${seg(E, { k: 'error', label: 'Error bars', value: supported.length === 1 ? supported[0] : d.error, def: 'sd', scope, options: ['sd', 'sem', 'ci95'].map((k) => [k, names[k], !supported.includes(k), why]) })}
    ${why ? `<p class="hint">${why}.</p>` : ''}
    ${num(E, { k: 'mean_lw', label: 'Mean line', value: d.mean_lw, def: 0.9, min: 0.5, max: 2, step: 0.1, unit: 'pt', scope })}
    ${seg(E, { k: 'brackets', label: 'Brackets', value: d.brackets, def: 'all', scope, options: [['all', 'All, exact P'], ['significant', 'P < 0.05'], ['none', 'None']] })}
    ${seg(E, { k: 'p_format', label: 'P values', value: d.p_format, def: 'p', scope, options: [['p', 'P = 0.003'], ['stars', '* ** ***']] })}
    <label class="fi-row fi-check"><input type="checkbox" data-fi-check="show_ns" data-scope="${scope}" ${d.show_ns ? 'checked' : ''} ${d.p_format === 'stars' ? '' : 'disabled'}> Show “ns” for pairs over 0.05 (stars only)</label>
    ${schemaRows(E, 'errors', scope)}`;
}

function axesSec(E) {
  const scope = scopeOf(E);
  const d = details(E, scope);
  const m = scope === '*' ? {} : panelMeta(E, scope);
  const res = scope === '*' || m.kind === 'results';
  return `${res ? seg(E, { k: 'y_zero', label: 'Axis start', value: d.y_zero, def: 'auto', scope, options: [['auto', 'Auto'], ['zero', 'From 0'], ['data', 'Data']] }) : ''}
    ${res ? `${num(E, { k: 'y_min', label: 'Minimum', value: own(E, scope, 'y_min'), def: null, min: -1e12, max: 1e12, step: 1, scope })}
    ${num(E, { k: 'y_max', label: 'Maximum', value: own(E, scope, 'y_max'), def: null, min: -1e12, max: 1e12, step: 1, scope })}
    ${num(E, { k: 'ticks', label: 'Ticks', value: own(E, scope, 'ticks'), def: null, min: 2, max: 10, step: 1, scope })}
    ${seg(E, { k: 'log2', label: 'log₂ axis', value: d.log2, def: 'auto', scope, options: [['auto', m.is_fc ? 'Auto (on)' : 'Auto'], ['on', 'On'], ['off', 'Off']] })}` : ''}
    ${seg(E, { k: 'spines', label: 'Axis lines', value: d.spines, def: 'open', scope, options: [['open', 'Left + bottom'], ['box', 'Box']] })}
    ${seg(E, { k: 'grid', label: 'Gridlines', value: d.grid, def: 'none', scope, options: [['none', 'None'], ['y', 'Light y']] })}
    ${res ? num(E, { k: 'aspect', label: 'Height ÷ width', value: own(E, scope, 'aspect'), def: null, min: 0.4, max: 1.2, step: 0.05, scope }) : ''}
    <p class="hint">Stored numbers never change: only how the axis shows them.</p>`;
}

function pointsSec(E) {
  const scope = scopeOf(E);
  const d = details(E, scope);
  return `${num(E, { k: 'point_size', label: 'Point size', value: d.point_size, def: 3.5, min: 1.5, max: 8, step: 0.25, unit: 'pt', scope })}
    ${seg(E, { k: 'point_edge', label: 'Edge', value: d.point_edge, def: 'white', scope, options: [['white', 'White'], ['dark', 'Darker'], ['none', 'None']] })}
    ${num(E, { k: 'point_alpha', label: 'Opacity', value: d.point_alpha, def: 1, min: 0.15, max: 1, step: 0.05, scope })}
    ${num(E, { k: 'jitter', label: 'Spread', value: d.jitter, def: 0.3, min: 0, max: 0.45, step: 0.01, scope })}
    ${num(E, { k: 'bar_alpha', label: 'Bar fill', value: d.bar_alpha, def: 0.35, min: 0, max: 1, step: 0.05, scope })}
    ${schemaRows(E, 'points', scope)}
    <p class="hint">Points never overlap (a beeswarm); spread is the widest a swarm may go.</p>`;
}

function textSec(E) {
  const { esc } = E.ctx;
  const { kind, pid, eid } = E.S.sel;
  const c = pid && E.cellOf(pid);
  if (kind === 'page' || !c) {
    const d = details(E, '*');
    return `${seg(E, { k: 'label_colors', label: 'Group labels', value: d.label_colors, def: 'black', scope: '*', options: [['black', 'Black'], ['match', 'Match group']] })}
      <p class="hint">Text size and panel letters follow the figure format (Format, above). Click any text on the page to edit it in place.</p>`;
  }
  if (kind === 'panel') {
    const p = E.panelOf(c.id) || {};
    const texts = (p.elements || []).filter((x) => x.role !== 'data');
    const d = details(E, c.id);
    return `${(p.meta || {}).kind === 'results' ? seg(E, { k: 'label_colors', label: 'Group labels', value: d.label_colors, def: 'black', scope: c.id, options: [['black', 'Black'], ['match', 'Match group']] }) : ''}
      ${texts.some((x) => x.role === 'title') ? '' : `<label class="fe-field">Title<input type="text" data-fe-in="add-title" placeholder="No title is drawn (the legend carries it)"></label>`}
      ${texts.length ? `<ul class="fe-texts">${texts.map((x) => `<li><button type="button" data-fe="select-el" data-pid="${esc(c.id)}" data-eid="${esc(x.id)}">
        <span class="hint">${esc(ROLE_NAMES[x.role] || x.role)}${x.edit_text ? '' : ', size only'}</span><span>${esc(x.text)}</span><span>${x.size} pt</span></button></li>`).join('')}</ul>` : '<p class="hint">No texts.</p>'}`;
  }
  if (kind === 'letter') {
    const ownL = ((E.S.edits.letters || {}).text || {})[c.id];
    return `<label class="fe-field">Letter<input type="text" data-fe-in="letter" maxlength="4" value="${esc(c.letter || '')}"></label>
      ${num(E, { k: 'letter_size', kind: 'letters', label: 'Every letter', value: E.page().letter_size, def: E.S.data.preset.letter.size_used, min: E.S.data.min_pt, max: E.S.data.max_pt, step: 0.5, unit: 'pt' })}
      <p class="hint">Letters follow the panel order in the format's case unless you change one.</p>
      <div class="row"><button type="button" class="btn small" data-fe="reset-letter" ${ownL ? '' : 'disabled'}>${icon('rotate-ccw', 14)} Automatic letter</button></div>`;
  }
  const e = E.elementOf(pid, eid);
  if (!e) return '<p class="hint">This text is not in the drawing now.</p>';
  const ed = ((E.S.edits.text || {})[pid] || {})[eid] || {};
  const isAnn = e.role === 'annotation';
  const ann = isAnn ? E.annOf(pid, eid) : null;
  const unit = e.role === 'axis label' ? (String(e.orig || '').match(/\(([^()]+)\)\s*$/) || [])[1] : null;
  const colours = [['#000000', 'Black'], ['#4D4D4D', 'Dark grey'], ...(E.S.data.series || []).slice(0, 6).map((s) => [s.color, s.name])];
  const curColor = (ed.color || '#000000').toUpperCase();
  return `<p class="fi-what"><b>${esc(ROLE_NAMES[e.role] || 'Text')}</b>, panel ${esc(c.letter)}</p>
    ${e.edit_text ? `<label class="fe-field">Words<textarea data-fe-in="text" rows="${Math.min(4, (e.text.match(/\n/g) || []).length + 1)}">${esc(e.text)}</textarea></label>
      ${unit ? `<p class="hint">Keep the unit “${esc(unit)}”: it comes from the stored results.</p>` : ''}`
      : `<p class="fe-lock">${icon('lock', 14)}<span>${esc(E.S.data.why_locked[e.role] || 'Only its size can change.')}</span></p>`}
    ${num(E, { k: 'size', kind: 'text', label: 'Size', value: e.size, def: e.size, nondef: ed.size !== undefined, min: E.S.data.min_pt, max: E.S.data.max_pt, step: 0.5, unit: 'pt' })}
    ${e.role !== 'ticks' && !isAnn ? `<div class="fi-row"><span class="fi-lab">Colour</span><span class="cp-strip fi-colors" role="group" aria-label="Text colour">${colours.map(([hx, nm]) => `<button type="button" class="cp-b ${curColor === hx.toUpperCase() ? 'on' : ''}" data-bg="${hx}" data-fi="text-color" data-v="${hx}" aria-pressed="${curColor === hx.toUpperCase()}" aria-label="${esc(nm)} (${esc(hx)})" title="${esc(nm)} ${esc(hx)}"></button>`).join('')}</span></div>
      ${num(E, { k: 'dx', kind: 'text', label: 'Position x', value: ed.dx || 0, def: 0, min: -400, max: 400, step: 0.5, unit: 'pt' })}
      ${num(E, { k: 'dy', kind: 'text', label: 'Position y', value: ed.dy || 0, def: 0, min: -400, max: 400, step: 0.5, unit: 'pt' })}
      <p class="hint">Or drag the text on the page.</p>` : ''}
    ${isAnn && ann ? `${num(E, { k: 'ax', kind: 'ann', label: 'Across', value: Math.round(ann.x * 100), def: null, min: 0, max: 100, step: 1, unit: '%' })}
      ${num(E, { k: 'ay', kind: 'ann', label: 'Down', value: Math.round(ann.y * 100), def: null, min: 0, max: 100, step: 1, unit: '%' })}` : ''}
    <div class="row">${e.edit_text ? `<button type="button" class="btn small" data-fe="edit-inplace">${icon('pencil', 14)} Edit in place</button>` : ''}
      ${isAnn ? `<button type="button" class="btn small" data-fe="delete-ann">${icon('trash-2', 14)} Delete</button>`
        : `<button type="button" class="btn small" data-fe="reset-el" ${Object.keys(ed).length ? '' : 'disabled'}>${icon('rotate-ccw', 14)} Reset</button>`}</div>
    ${!isAnn && ed.text && e.orig !== e.text ? `<p class="hint">Drawn as “${esc(e.orig)}”.</p>` : ''}`;
}

function layoutSec(E) {
  const { esc } = E.ctx;
  const { kind, pid } = E.S.sel;
  const c = pid && E.cellOf(pid);
  if (kind === 'panel' && c) {
    const P = E.page(), p = E.panelOf(c.id) || {};
    return `${num(E, { k: 'x', kind: 'cell', label: 'X', value: c.x_mm, def: null, min: 0, max: P.width_mm, step: 1, unit: 'mm' })}
      ${num(E, { k: 'y', kind: 'cell', label: 'Y', value: c.y_mm, def: null, min: 0, max: 1000, step: 1, unit: 'mm' })}
      ${num(E, { k: 'w', kind: 'cell', label: 'Width', value: c.w_mm, def: null, min: P.min_panel_mm, max: P.width_mm, step: 1, unit: 'mm' })}
      <p class="hint">Drawn ${r1(c.drawn_mm)} mm wide, so its text prints at its own size (height ${r1(c.h_mm)} mm follows).</p>
      <div class="row"><button type="button" class="btn small" data-fe="hide" data-pid="${esc(c.id)}">${icon('eye-off', 14)} Hide</button>
        ${['svg', 'pdf', 'png'].map((x) => p.files && p.files[x] ? `<a class="btn small" href="${esc(E.ctx.fileUrl(E.S.run.id, p.files[x]))}" download>${x.toUpperCase()}</a>` : '').join('')}</div>
      ${p.legend ? `<div class="slabel">Legend</div><p class="fe-legend">${esc(p.legend)}</p>` : ''}`;
  }
  return `${layoutGallery(E)}
    <div class="slabel">Panels</div>${E.layersHtml()}
    ${E.S.styleForm === 'layout' ? saveFormHtml(E, 'layout') : `<div class="row fi-save-look">${saveFormHtml(E, 'layout')}</div>`}`;
}

function checkSec(E) {
  const { esc } = E.ctx;
  const rows = E.S.data.check || [];
  return `<ul class="fe-check-list">${rows.map((c) => `<li class="${c.ok ? 'ok' : (c.warn ? 'warnrow' : 'bad')}">${c.ok ? '<span class="mark" aria-label="ok">✓</span>' : '<span class="bang" aria-label="needs attention">!</span>'}<span>${esc(c.text)}</span></li>`).join('')}</ul>`;
}

export function inspectorHtml(E) {
  lastE = E;
  const { esc } = E.ctx;
  const { kind, pid } = E.S.sel;
  const c = pid && E.cellOf(pid);
  const what = kind === 'page' || !c ? 'Whole figure' : kind === 'panel' ? `Panel ${c.letter}` : kind === 'data' ? `Panel ${c.letter}, its data marks`
    : kind === 'letter' ? `Panel letter ${c.letter}` : `Panel ${c.letter}, text`;
  const body = {
    journal: formatSec, colours: coloursSec, errors: errorsSec, axes: axesSec, text: textSec,
    points: pointsSec, layout: layoutSec, check: checkSec,
  };
  const scopeHint = (key) => ((['errors', 'axes', 'points'].includes(key) || (key === 'journal' && scopeOf(E) !== '*')) ? (scopeOf(E) === '*' ? 'every panel' : `panel ${c ? c.letter : ''}`) : '');
  return `<div class="fi-sel"><span class="fi-sel-what">${esc(what)}</span>${kind !== 'page' ? `<button type="button" class="btn small ghost" data-fe="select-page">Whole figure</button>` : ''}</div>
    ${kind === 'data' ? `<p class="fe-lock">${icon('lock', 14)}<span>${esc(E.S.data.why_locked.data)}</span></p>` : ''}
    ${SECTIONS.filter(([k]) => applies(E, k)).map(([k, t]) => section(E, k, t, body[k](E), scopeHint(k))).join('')}`;
}

// ------------------------------------------------------------------ edits from the inspector
function setDetail(E, scope, k, v, label) {
  const edits = E.clone(E.S.edits);
  edits.details = edits.details || {};
  const d = { ...(edits.details[scope] || {}) };
  if (v === null || v === undefined || v === '') delete d[k]; else d[k] = v;
  if (Object.keys(d).length) edits.details[scope] = d; else delete edits.details[scope];
  return E.commit(edits, `${label} (${scope === '*' ? 'every panel' : `panel ${(E.cellOf(scope) || {}).letter || scope}`})`);
}

export function rescaleLayout(E, edits, newW, journal) {
  const P = E.page();
  const L = edits.layout ? E.clone(edits.layout) : null;
  const oldW = P.width_mm;
  const k = newW / oldW;
  const out = { journal, panels: [], ...(journal === 'custom' ? { width_mm: Math.round(newW * 100) / 100 } : {}) };
  const src = L && (L.panels || []).length ? L.panels : null;
  if (src) {
    for (const p of src) {
      const w = Math.max(P.min_panel_mm, Math.min(newW, Math.round(p.w_mm * k * 100) / 100));
      const x = Math.max(0, Math.min(newW - w, Math.round(p.x_mm * k * 100) / 100));
      out.panels.push({ ...p, x_mm: x, w_mm: w });
    }
    if (L.missing) out.missing = L.missing.map((m) => ({ ...m, x_mm: Math.min(newW - 35, m.x_mm * k), w_mm: Math.max(35, Math.min(newW, m.w_mm * k)) }));
    if (L.template) out.template = L.template;
  }
  edits.layout = out;
  return edits;
}

function setPage(E, journal, width, summary) {
  const edits = rescaleLayout(E, E.clone(E.S.edits), width, journal);
  return E.commit(edits, summary);
}

function numCommit(E, row, value) {
  const k = row.dataset.fiNum, kind = row.dataset.kind, scope = row.dataset.scope;
  const label = (row.querySelector('.fi-scrub') || {}).textContent || k;
  const min = Number(row.dataset.min), max = Number(row.dataset.max);
  let v = value === null ? null : Number(value);
  if (v !== null && !Number.isFinite(v)) return null;
  if (v !== null && (v < min - 1e-9 || v > max + 1e-9)) {
    E.ctx.toast(`${label}: ${v} is outside ${min}–${max}${k === 'text_size' ? ` (the ${E.S.data.preset.name} format's limits)` : ''}; not changed.`, true);
    return E.render();
  }
  const { pid, eid } = E.S.sel;
  if (kind === 'detail') return setDetail(E, scope, k, v, label);
  if (kind === 'top') { const edits = E.clone(E.S.edits); edits[k] = v; return E.commit(edits, `${label}${v !== null ? ` ${v} pt` : ' back to the format default'}`); }
  if (kind === 'letters') { const edits = E.clone(E.S.edits); edits.letters = { ...(edits.letters || {}) }; if (v === null) delete edits.letters.size; else edits.letters.size = v; return E.commit(edits, 'Size of the panel letters'); }
  if (kind === 'page') {
    if (v === null) { const P = E.page(); return setPage(E, P.journal === 'custom' ? 'double' : P.journal, (P.columns || {})[P.journal === 'custom' ? 'double' : P.journal] || P.width_mm, 'Page width back to the column'); }
    return E.setPageWidth(v);
  }
  if (kind === 'text') {
    const e = E.elementOf(pid, eid);
    if (e && e.role === 'annotation' && k === 'size') return E.setText(pid, eid, { size: v === null ? e.size : v }, 'Size of the annotation');
    return E.setText(pid, eid, { [k]: v }, `${k === 'size' ? 'Size' : 'Position'} of the ${E.roleWords(pid, eid)}`);
  }
  if (kind === 'ann') {
    const edits = E.clone(E.S.edits);
    const a = (edits.annotations[pid] || []).find((x) => `ba-ann-${x.id}` === eid);
    if (a && v !== null) { a[k === 'ax' ? 'x' : 'y'] = Math.min(1, Math.max(0, v / 100)); return E.commit(edits, 'Text moved'); }
    return null;
  }
  if (kind === 'cell') return E.setCell(pid, k, v);
  return null;
}

export function handleInspectorClick(E, t) {
  const act = t.dataset.fi;
  if (!act) return false;
  const v = t.dataset.v, scope = t.dataset.scope || '*';
  if (act.startsWith('style-')) { styleAction(E, act, t); return true; }
  switch (act) {
    case 'toggle': {
      const c = store.get('collapsed', {}); c[t.dataset.sec] = !c[t.dataset.sec]; store.set('collapsed', c);
      const sec = t.closest('.fi-sec'); sec.classList.toggle('closed', !!c[t.dataset.sec]);
      sec.querySelector('.fi-body').hidden = !!c[t.dataset.sec]; t.setAttribute('aria-expanded', String(!c[t.dataset.sec]));
      return true;
    }
    case 'preset': {
      if (v === (E.S.edits.preset || E.S.data.preset.key)) return true;
      const p = E.S.data.system.presets.find((x) => x.key === v);
      const P = E.page();
      const col = P.journal === 'custom' ? 'double' : P.journal;
      const W = p.widths[col] || p.widths.double || p.widths.single;
      const edits = rescaleLayout(E, E.clone(E.S.edits), W, p.widths[col] ? col : (p.widths.double ? 'double' : 'single'));
      edits.preset = v;
      if (edits.text_size && (edits.text_size < p.text.min || edits.text_size > p.text.max)) delete edits.text_size;
      E.commit(edits, `Format: ${p.name}`);
      return true;
    }
    case 'column': { const P = E.page(); setPage(E, v, P.columns[v], `Page ${COL_NAMES[v]} (${P.columns[v]} mm)`); return true; }
    case 'form': {
      if (t.getAttribute('aria-disabled') === 'true') { E.ctx.toast(`${t.textContent.trim()}: ${t.title}`, true); return true; }
      const edits = E.clone(E.S.edits); edits.show_as = { ...(edits.show_as || {}) };
      if (v === 'auto') delete edits.show_as[scope]; else edits.show_as[scope] = v;
      if (scope === '*' && v !== 'auto') {            // every group panel: the group panels' own choices give way
        for (const k of Object.keys(edits.show_as)) if (k !== '*' && (((E.panelOf(k) || {}).meta || {}).chart_kind || 'group') === 'group') delete edits.show_as[k];
      }
      const label = v === 'auto' ? 'automatic' : chartLabel(E, v);
      E.commit(edits, `Chart type: ${label} (${scope === '*' ? 'every group panel' : `panel ${(E.cellOf(scope) || {}).letter}`})`);
      return true;
    }
    case 'form-all': {
      const edits = E.clone(E.S.edits);
      const keep = Object.fromEntries(Object.entries(edits.show_as || {}).filter(([k]) => k !== '*' && ((E.panelOf(k) || {}).meta || {}).chart_kind && ((E.panelOf(k) || {}).meta || {}).chart_kind !== 'group'));
      edits.show_as = { ...keep, '*': v };
      E.commit(edits, `Chart type: ${chartLabel(E, v)} (every group panel)`);
      return true;
    }
    case 'palette': {
      if (t.getAttribute('aria-disabled') === 'true') { E.ctx.toast(t.getAttribute('aria-label') || 'Not enough colours for this figure.', true); return true; }
      const edits = E.clone(E.S.edits); edits.palette = v; edits.colors = {}; E.commit(edits, `Palette: ${E.S.data.system.palettes.find((p) => p.key === v).name}`); return true;
    }
    case 'ptab': { E.S.palTab = v; E.render(); document.querySelector(`.fe-insp [data-fi="ptab"][data-v="${CSS.escape(v)}"]`)?.focus(); return true; }
    case 'continuous':
    case 'diverging': {
      if (t.getAttribute('aria-disabled') === 'true') { E.ctx.toast(t.title.split('\n').slice(1, 3).join(' '), true); return true; }
      const edits = E.clone(E.S.edits); edits[act] = v;
      E.commit(edits, `${act === 'continuous' ? 'Sequential' : 'Diverging'} colour map: ${(E.S.data.system.palettes.find((p) => p.key === v) || {}).name || v}`);
      return true;
    }
    case 'set': {
      const kind = t.dataset.kind, k = t.dataset.k;
      if (kind === 'detail') setDetail(E, scope, k, v, t.closest('.fi-row').querySelector('.fi-lab').textContent);
      return true;
    }
    case 'reset-k': { setDetail(E, scope, t.dataset.k, null, `${t.dataset.k} reset`); return true; }
    case 'reset-num': { numCommit(E, t.closest('.fi-num'), null); return true; }
    case 'text-color': { const { pid, eid } = E.S.sel; E.setText(pid, eid, { color: v.toUpperCase() === '#000000' ? null : v }, `Colour of the ${E.roleWords(pid, eid)}`); return true; }
    default: return false;
  }
}

export function handleInspectorChange(E, t) {
  const row = t.closest('.fi-num');
  if (row && t.matches('input[type=number]')) { numCommit(E, row, t.value === '' ? null : t.value); return true; }
  if (t.dataset.fiCheck) { setDetail(E, t.dataset.scope || '*', t.dataset.fiCheck, t.checked || null, 'Show “ns”'); return true; }
  return false;
}

// ------------------------------------------------------------------ scrubbable labels and the panel's own width
let scrub = null;
export function inspectorPointerDown(E, e) {
  const lab = e.target.closest('.fi-scrub');
  if (lab && e.button === 0) {
    const row = lab.closest('.fi-num');
    const input = row.querySelector('input');
    if (input.disabled) return false;
    scrub = { E, row, input, x0: e.clientX, v0: Number(input.value || row.dataset.default || 0), moved: false };
    e.preventDefault();
    return true;
  }
  const sp = e.target.closest('.fe-splitter');
  if (sp && e.button === 0) {
    const insp = document.querySelector('.fe-insp');
    scrub = { split: true, x0: e.clientX, w0: insp ? insp.getBoundingClientRect().width : 320, E };
    e.preventDefault();
    return true;
  }
  return false;
}
export function inspectorPointerMove(e) {
  if (!scrub) return false;
  if (scrub.split) {
    const w = Math.max(260, Math.min(560, scrub.w0 - (e.clientX - scrub.x0)));
    document.documentElement.style.setProperty('--fi-width', `${w}px`);
    scrub.w = w;
    return true;
  }
  const { row, input, x0, v0 } = scrub;
  const step = Number(row.dataset.step), min = Number(row.dataset.min), max = Number(row.dataset.max);
  const dx = e.clientX - x0;
  if (Math.abs(dx) > 2) scrub.moved = true;
  const v = Math.min(max, Math.max(min, Math.round((v0 + Math.round(dx / 4) * step) / step) * step));
  input.value = String(Math.round(v * 1000) / 1000);
  row.classList.add('scrubbing');
  return true;
}
export function inspectorPointerUp() {
  if (!scrub) return false;
  const s = scrub;
  scrub = null;
  if (s.split) { if (s.w) store.set('width', s.w); s.E.relayout(); return true; }
  s.row.classList.remove('scrubbing');
  if (s.moved) numCommit(s.E, s.row, s.input.value);
  return true;
}
export function inspectorDblClick(E, e) {
  const lab = e.target.closest('.fi-scrub');
  if (!lab) return false;
  const row = lab.closest('.fi-num');
  if (row.classList.contains('nondef')) numCommit(E, row, null);
  return true;
}
export function inspectorWidth() { return store.get('width', 330); }
