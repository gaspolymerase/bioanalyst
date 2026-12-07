// "Match an example figure", engine A (research §6; the Match-Figure board): paste or drop a figure from a paper.
// The server measures its style on this computer (figmatch.py: palette by k-means in CIELAB snapped to the known
// palettes, grey-filled groups, background, proportions, axis lines and gridlines, a chart type, open or solid
// points, a colour scale) and shows what it found; every row can be changed before it is applied. A multi-panel
// figure also gives its rows of panels (figgrid.py): "Apply this layout" previews this analysis's panels in those
// rows before anything changes. The built-in styles (read off the user's own example figures) apply in one click.
// Nothing from the example (data, text, images) enters the figure, and the figure format's limits win.
import { icon } from './icons.js';

const CHART_NAMES = { dots: 'Dots + mean ± SD', box: 'Box + dots', violin: 'Violin + dots', bar: 'Bar + dots', line: 'Line',
  histogram: 'Histograms (flow)' };

export function openMatch(E) {
  E.S.match = E.S.match || { image: null, card: null, busy: false, error: '' };
  E.S.match.open = true;
  E.render();
  setTimeout(() => document.querySelector('.fm-drop')?.focus(), 0);
}

function swatches(esc, cols) {
  return `<span class="ps-bar mini" aria-hidden="true">${cols.map((x) => `<span class="ps-b" data-bg="${esc(x)}" title="${esc(x)}"></span>`).join('')}</span>`;
}

// a style as one compact row: its colours as a strip, its name, what it looks like, from where
function styleRow(esc, s, builtin) {
  const kws = (s.keywords || []).slice(0, 3).join(', ');
  return `<button type="button" class="fm-builtin" data-fm-style="${esc(s.slug)}" title="${esc(s.what || s.provenance || '')}"
      aria-label="Apply the style ${esc(s.name)}${kws ? `: ${esc(kws)}` : ''}">
    ${swatches(esc, (s.swatches && s.swatches.length ? s.swatches : s.colors || []).slice(0, 6))}
    <span class="fm-b-name">${esc(s.name)}</span><span class="fm-b-kw">${esc(builtin ? kws : (s.provenance || ''))}</span></button>`;
}

function builtinsHtml(E) {
  const { esc } = E.ctx;
  const items = (E.S.data.styles || []).filter((s) => s.builtin);
  const lab = (E.S.data.styles || []).filter((s) => !s.builtin);
  const pals = Object.fromEntries((E.S.data.system.palettes || []).map((p) => [p.key, p]));
  if (!items.length && !lab.length) return '';
  return `<div class="fm-styles-wrap">
    ${items.length ? `<div class="fi-sub">Built-in styles <span class="hint">from your example figures</span></div>
    <div class="fm-builtins">${items.map((s) => styleRow(esc, s, true)).join('')}</div>` : ''}
    ${lab.length ? `<div class="fi-sub">Lab styles</div><div class="fm-builtins">${lab.map((s) => styleRow(esc, { ...s, colors: (pals[s.palette] || {}).colors || [] }, false)).join('')}</div>` : ''}
  </div>`;
}


function layoutPreviewHtml(E, P) {
  const { esc } = E.ctx;
  const W = Math.max(1, ...P.rows.map((r) => Math.max(...r.map((s) => s.x_mm + s.w_mm))));
  const rowH = 34, gap = 4, vw = 300;
  const k = vw / W;
  let y = 0, body = '';
  for (const r of P.rows) {
    for (const s of r) {
      const x = s.x_mm * k, w = Math.max(6, s.w_mm * k);
      const label = s.missing ? '—' : String(s.title || s.id);
      const chars = Math.max(3, Math.floor(w / 5.6) - 2);
      body += `<g><rect x="${x.toFixed(1)}" y="${y}" width="${w.toFixed(1)}" height="${rowH}" rx="3" class="${s.missing ? 'miss' : 'slot'}"/>
        <text x="${(x + 4).toFixed(1)}" y="${y + 12}" class="lt">${esc(s.letter || '')}</text>
        <text x="${(x + 4).toFixed(1)}" y="${y + 26}" class="tt">${esc(label.length > chars ? `${label.slice(0, chars - 1)}…` : label)}</text></g>`;
    }
    y += rowH + gap;
  }
  return `<div class="fm-lprev" role="group" aria-label="Layout preview">
    <svg viewBox="0 0 ${vw} ${Math.max(1, y - gap)}" class="fm-lsvg" aria-hidden="true">${body}</svg>
    <p class="hint">${esc(P.template ? `Closest layout here: ${P.template}.` : `${P.text}, this analysis's panels in order.`)} Nothing of the example is copied.</p>
    ${(P.notes || []).length ? `<ul class="fm-notes">${P.notes.map((n) => `<li>${esc(n)}</li>`).join('')}</ul>` : ''}
    <div class="fm-acts"><button type="button" class="btn small primary" data-fm-apply="layout-confirm">Apply this layout</button>
      <button type="button" class="btn small ghost" data-fm-apply="layout-cancel">Cancel</button></div></div>`;
}

export function matchPanelHtml(E) {
  const M = E.S.match;
  if (!M || !M.open) return '';
  const { esc } = E.ctx;
  const c = M.card;
  const pals = E.S.data.system.palettes.filter((p) => p.kind === 'categorical');
  const sel = E.S.sel;
  const panelHere = (sel.kind === 'panel' || sel.kind === 'data') && E.cellOf(sel.pid);
  const sug = c && c.suggested_style;
  const groupCols = c ? (c.group_colours || []).map((x) => x.hex) : [];
  const f = (label, control, note = '') => `<div class="fm-f"><span class="fm-f-lab">${label}</span><span class="fm-f-val">${control}${note ? ` <span class="hint">${note}</span>` : ''}</span></div>`;
  // the example and what was read off it appear only once a figure is pasted
  const found = c ? `<div class="fm-found-wrap">
      <div class="fi-sub">What the app found <span class="hint">(change anything before applying)</span></div>
      ${c.layout ? `<div class="fm-layout"><span>${icon('layout-grid', 15)} Layout: <b>${esc(c.layout.text)}</b>${c.layout.letters === 'none' ? ' <span class="hint">(no panel letters read)</span>' : ''}</span>
        <button type="button" class="btn small" data-fm-apply="layout">Apply this layout</button></div>
        ${M.layoutPreview ? layoutPreviewHtml(E, M.layoutPreview) : ''}` : ''}
      ${sug ? `<div class="fm-suggest"><span>Closest built-in style: <b>${esc(sug.name)}</b> <span class="hint">(${esc(sug.why)})</span></span>
        <button type="button" class="btn small" data-fm-style="${esc(sug.slug)}">Apply it</button></div>` : ''}
      <div class="fm-found">
        ${f('Chart type', `<select data-fm="chart" aria-label="Chart type">${Object.entries(CHART_NAMES).map(([k, l]) => `<option value="${k}" ${c.chart_type.value === k ? 'selected' : ''}>${l}</option>`).join('')}</select>`,
          c.spines ? `a guess (${Math.round((c.chart_type.confidence || 0) * 100)}%)` : 'no axes found: a guess')}
        ${f('Colours', groupCols.length ? swatches(esc, groupCols) : '<span class="hint">greys only</span>', groupCols.length ? 'left to right' : '')}
        ${f('Palette', `<select data-fm="palette" aria-label="Palette">${pals.map((p) => `<option value="${p.key}" ${c.palette && c.palette.key === p.key && !c.use_colours ? 'selected' : ''}>${esc(p.name)}${p.from_examples ? ' (your examples)' : ''}${p.cvd_safe === false ? ' (not colour-blind safe)' : ''}</option>`).join('')}
            <option value="__own" ${c.use_colours ? 'selected' : ''}>These colours, one per group</option></select>`,
          c.palette ? `${c.palette.matched ? '≈' : 'nearest:'} ${esc(c.palette.name)} (ΔE ${c.palette.delta_e})` : '')}
        ${f('Points', `<select data-fm="points" aria-label="Points"><option value="" ${c.open_points === null || c.open_points === undefined ? 'selected' : ''}>As they are</option>
          <option value="open" ${c.open_points === true ? 'selected' : ''}>Open circles</option><option value="solid" ${c.open_points === false ? 'selected' : ''}>Solid</option></select>`)}
        ${f('Axes', `<select data-fm="spines" aria-label="Axis lines"><option value="open" ${c.spines !== 'box' ? 'selected' : ''}>Left and bottom</option><option value="box" ${c.spines === 'box' ? 'selected' : ''}>Box (all four)</option></select>`)}
        ${f('Gridlines', `<label class="fe-check"><input type="checkbox" data-fm="grid" ${c.grid ? 'checked' : ''}> ${c.grid ? 'found' : 'none found'}</label>`)}
        ${c.fill_alpha !== null && c.fill_alpha !== undefined ? f('Fill', `<input type="number" data-fm="fill" min="0" max="1" step="0.05" value="${c.fill_alpha}" aria-label="Fill opacity">`, 'opacity') : ''}
        ${c.aspect ? f('Proportions', `1 : <input type="number" data-fm="aspect" min="0.4" max="1.2" step="0.05" value="${Math.min(1.2, Math.max(0.4, c.aspect))}" aria-label="Height to width">`) : ''}
        ${c.continuous ? f('Colour scale', `${swatches(esc, [c.continuous.light, c.continuous.dark])} ${esc(c.continuous.name)}`, `ΔE ${c.continuous.delta_e}`) : ''}
      </div>
      <p class="hint fm-unmatched">Kept white: the background${c.background_white ? '' : ` (${esc(c.background)})`}. Not matched: ${c.not_matched.map(esc).join('; ')}.</p>
      <div class="fm-acts">
        ${panelHere ? `<button type="button" class="btn small" data-fm-apply="panel">Apply to panel ${esc(panelHere.letter)}</button>` : ''}
        <button type="button" class="btn small primary" data-fm-apply="all">Apply to all figures</button>
        <span class="fm-save"><input type="text" data-fm="name" placeholder="Lab style name" value="${esc(M.name || '')}" aria-label="Lab style name">
          <button type="button" class="btn small" data-fm-apply="lab">Save as a lab style</button></span>
      </div></div>` : '';
  return `<section class="fm-panel ${c ? 'has-card' : ''}" aria-label="Match an example figure">
    <div class="fm-top">
      <div class="fm-drop ${M.image ? 'has' : ''}" tabindex="0" role="button" aria-label="${M.image ? 'The pasted example figure: paste or drop another to replace it' : 'Paste or drop an example figure here, or choose a file'}">
        ${M.image ? `<img src="${esc(M.image)}" alt="The pasted example figure">` : `${icon('image', 18)}<span>Paste (⌘V) or drop</span>`}
      </div>
      <div class="fm-intro">
        <span class="fm-title">Match a figure from a paper</span>
        <span class="hint">Read on this computer; only its style is used, never its data, text or image. The figure format's size limits win, and Undo takes it back.</span>
        <span class="fm-intro-acts"><label class="btn small fm-file">${icon('folder-open', 14)} Choose a file<input type="file" accept="image/png,image/jpeg,image/webp" data-fm-file hidden></label>
          ${M.busy ? '<span class="hint"><span class="spinner"></span> Reading the figure…</span>' : ''}</span>
      </div>
      <button type="button" class="icon-btn small fm-close" data-fm-close aria-label="Close the match panel" title="Close">${icon('x', 15)}</button>
    </div>
    ${M.error ? `<div class="error-box">${esc(M.error)}</div>` : ''}
    ${found}
    ${M.notes && M.notes.length ? `<ul class="fm-notes">${M.notes.map((n) => `<li>${esc(n)}</li>`).join('')}</ul>` : ''}
    ${builtinsHtml(E)}
  </section>`;
}


async function analyze(E, file) {
  const M = E.S.match;
  if (!file || !/^image\//.test(file.type)) { E.ctx.toast('That is not an image.', true); return; }
  if (file.size > 8 * 1024 * 1024) { E.ctx.toast('The image is larger than 8 MB.', true); return; }
  const url = await new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = rej; r.readAsDataURL(file); });
  Object.assign(M, { image: url, card: null, busy: true, error: '', notes: [], open: true, layoutPreview: null });
  E.render();
  try {
    const r = await E.ctx.api('/api/figure-match', { method: 'POST', json: { image: url } });
    M.card = r.card;
  } catch (e) { M.error = e.message; }
  M.busy = false;
  E.render();
}

export function onMatchPaste(E, e) {
  const items = [...((e.clipboardData && e.clipboardData.items) || [])];
  const it = items.find((x) => x.kind === 'file' && /^image\//.test(x.type));
  if (!it) return false;
  e.preventDefault();
  if (!E.S.match || !E.S.match.open) E.S.match = { open: true };
  analyze(E, it.getAsFile());
  return true;
}

export function onMatchDrop(E, e) {
  if (!e.target.closest('.fm-drop')) return false;
  e.preventDefault();
  const f = [...((e.dataTransfer && e.dataTransfer.files) || [])][0];
  if (f) analyze(E, f);
  return true;
}

export function handleMatchChange(E, t) {
  const M = E.S.match;
  if (t.matches('[data-fm-file]')) { analyze(E, t.files[0]); return true; }
  if (!M || !M.card || !t.dataset.fm) return false;
  const c = M.card, k = t.dataset.fm;
  if (k === 'chart') c.chart_type = { ...c.chart_type, value: t.value, confirmed: true };
  else if (k === 'points') c.open_points = t.value === '' ? null : t.value === 'open';
  else if (k === 'palette') {
    if (t.value === '__own') c.use_colours = true;
    else { c.use_colours = false; const p = E.S.data.system.palettes.find((x) => x.key === t.value); c.palette = { ...(c.palette || {}), key: t.value, name: p.name, matched: true, confirmed: true, delta_e: c.palette && c.palette.key === t.value ? c.palette.delta_e : '—' }; }
  } else if (k === 'fill') c.fill_alpha = Number(t.value);
  else if (k === 'aspect') c.aspect = Number(t.value);
  else if (k === 'spines') c.spines = t.value;
  else if (k === 'grid') c.grid = t.checked;
  else if (k === 'name') M.name = t.value;
  return true;
}

async function layoutAction(E, how) {
  const M = E.S.match;
  const url = `/api/runs/${encodeURIComponent(E.S.run.id)}/figure-layout/from-example`;
  if (how === 'layout-cancel') { M.layoutPreview = null; E.render(); return; }
  if (how === 'layout') {
    try {
      const r = await E.ctx.api(url, { method: 'POST', json: { grid: M.card.layout, apply: false } });
      M.layoutPreview = r.preview;
    } catch (e) { E.ctx.toast(e.message, true); }
    E.render();
    return;
  }
  const st = await E.serverEdit(url, { grid: M.card.layout, apply: true }, `Layout from the example (${M.card.layout.text})`);
  if (st) { M.layoutPreview = null; M.notes = (st.layout_preview || {}).notes || []; }
  E.render();
}

export async function handleMatchClick(E, t) {
  const M = E.S.match;
  if (t.closest('[data-fm-close]')) { M.open = false; E.render(); return true; }
  const st = t.closest('[data-fm-style]');
  if (st) {
    const s = (E.S.data.styles || []).find((x) => x.slug === st.dataset.fmStyle);
    const r = await E.serverEdit(`/api/runs/${encodeURIComponent(E.S.run.id)}/figure-styles/${encodeURIComponent(st.dataset.fmStyle)}/apply`, {},
      s && s.builtin ? `Style “${s.name}” applied` : 'Lab style applied');
    if (r && M) { M.notes = r.match_notes || []; E.render(); }
    return true;
  }
  const ap = t.closest('[data-fm-apply]');
  if (!ap || !M || !M.card) return !!ap;
  const how = ap.dataset.fmApply;
  if (how.startsWith('layout')) { await layoutAction(E, how); return true; }
  const nameEl = document.querySelector('[data-fm="name"]');
  const name = nameEl ? nameEl.value.trim() : '';
  if (how === 'lab' && !name) { E.ctx.toast('Give the lab style a name first.', true); nameEl?.focus(); return true; }
  const scope = how === 'panel' ? E.S.sel.pid : '*';
  const st2 = await E.serverEdit(`/api/runs/${encodeURIComponent(E.S.run.id)}/figure-match/apply`,
    { card: M.card, scope, save_as: how === 'lab' ? name : null }, how === 'panel' ? 'Matched style applied to the panel' : 'Matched style applied');
  if (st2) M.notes = st2.match_notes || [];
  E.render();
  return true;
}
