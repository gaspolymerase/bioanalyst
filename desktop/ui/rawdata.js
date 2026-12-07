// The Raw data stage (DESIGN-SYSTEM-2 "Raw data"): a grid of file previews, not a list of names, and a large preview of
// the selected file on the right with its metadata and the data checks that concern it. The previews come from
// web_preview.py (/api/runs/{id}/rawdata, .../rawdata/info, .../rawdata/image), small and cached on the server.
//
//   mountRawData(body, run, deps)   deps: { api, base (the backend origin), esc, icon, checks (the run's data checks),
//                                   assayLabel, assayIcon, setContext }
import { fmtSize } from './composer.js';

const KIND_WORD = { image: 'Image', movie: 'Movie', stack: 'Z-stack', channels: 'Multichannel image', gel: 'Gel or blot',
  fcs: 'Flow cytometry (FCS)', cells: 'Cells by genes', plate: 'Plate', matrix: 'Table of counts', table: 'Table',
  text: 'Sheet', pdf: 'PDF', none: 'File' };
const KIND_ICON = { image: 'image', movie: 'image', stack: 'layers', channels: 'layers', gel: 'scan-line', fcs: 'chart-scatter',
  cells: 'blend', plate: 'grid-3x3', matrix: 'table', table: 'table', text: 'file-text', pdf: 'file-text', none: 'file' };
const IMAGEY = new Set(['image', 'movie', 'stack', 'channels', 'gel']);
const R = { run: null, files: [], sel: null, info: new Map(), deps: null, plane: null, timer: null, fcsAxes: {} };
const VIRIDIS = [[68, 1, 84], [72, 40, 120], [62, 74, 137], [49, 104, 142], [38, 130, 142], [31, 158, 137], [53, 183, 121],
  [109, 205, 89], [180, 222, 44], [253, 231, 37]];

function viridis(t) {
  const x = Math.min(1, Math.max(0, t)) * (VIRIDIS.length - 1), i = Math.min(VIRIDIS.length - 2, Math.floor(x)), f = x - i;
  const c = VIRIDIS[i].map((v, k) => Math.round(v * (1 - f) + VIRIDIS[i + 1][k] * f));
  return `rgb(${c[0]} ${c[1]} ${c[2]})`;
}
const stem = (name) => name.split('/').pop().replace(/(\.ome)?\.[A-Za-z0-9]+(\.gz)?$/, '');
const rx = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
// a data check concerns a file when it names the file (or its sample) as a word: "wt2_fov1: 1 ROI reaches ...",
// "m1 and m2 are the same file"
function checksFor(name, checks) {
  const s = stem(name), base = name.split('/').pop();
  if (s.length < 2) return [];
  const re = new RegExp(`(^|[^A-Za-z0-9_])(${rx(base)}|${rx(s)})(?![A-Za-z0-9])`, 'i');
  return checks.filter((f) => re.test(`${f.message || ''} ${f.key || ''}`));
}
const url = (rel, q = {}) => {
  const p = new URLSearchParams({ path: rel, ...q });
  return `${R.deps.base}/api/runs/${encodeURIComponent(R.run.id)}/rawdata/image?${p}`;
};
const nf = (n) => (n == null ? '' : Number(n).toLocaleString());

function metaLine(f, info) {
  if (f.events) return `${nf(f.events)} events, ${(f.channels || []).length || f.channels} channels`;
  if (f.cells) return `${nf(f.cells)} cells`;
  if (info) {
    if (info.type === 'image') return info.planes > 1 ? `${nf(info.planes)} ${info.plane_word.toLowerCase()}s, ${info.width} × ${info.height}` : `${info.width} × ${info.height}`;
    if (info.type === 'cells' && info.cells != null) return `${nf(info.cells)} cells, ${nf(info.genes)} genes`;
    if (info.type === 'table') return info.plate ? `${info.plate.rows.length * info.plate.cols.length}-well plate` : `${nf(info.n_rows)} rows, ${nf(info.n_cols)} columns`;
  }
  return KIND_WORD[f.preview] || 'File';
}

async function loadInfo(f) {
  if (R.info.has(f.name)) return R.info.get(f.name);
  const p = R.deps.api(`/api/runs/${encodeURIComponent(R.run.id)}/rawdata/info?path=${encodeURIComponent(f.name)}`)
    .catch((e) => ({ type: 'none', error: e.message }));
  R.info.set(f.name, p);
  const v = await p;
  R.info.set(f.name, v);
  return v;
}

// ------------------------------------------------------------------ the grid
function thumbHtml(f) {
  const { esc, icon } = R.deps;
  if (IMAGEY.has(f.preview) || f.preview === 'fcs') {
    return `<img src="${esc(url(f.name, { size: 'thumb' }))}" alt="" loading="lazy" decoding="async" class="${f.preview === 'fcs' ? 'density' : ''}">${IMAGEY.has(f.preview) ? `<span hidden data-later-info="${esc(f.name)}"></span>` : ''}`;
  }
  if (['plate', 'table', 'matrix', 'cells', 'text', 'pdf'].includes(f.preview)) return `<div class="rd-later" data-later="${esc(f.name)}"><span class="spinner" aria-hidden="true"></span></div>`;
  return `<div class="rd-icon">${icon(KIND_ICON[f.preview] || 'file', 28)}</div>`;
}
function miniHtml(f, info) {
  const { esc, icon } = R.deps;
  if (!info || info.error) return `<div class="rd-icon">${icon(KIND_ICON[f.preview] || 'file', 28)}</div>`;
  if (info.type === 'table' && info.plate) return plateSvg(info.plate, true);
  if (info.type === 'table') {
    const rows = [info.header, ...(info.rows || [])].slice(0, 6).map((r) => (r || []).slice(0, 4));
    return `<table class="rd-mini" aria-hidden="true">${rows.map((r, i) => `<tr>${r.map((c) => `<${i ? 'td' : 'th'}>${esc(c)}</${i ? 'td' : 'th'}>`).join('')}</tr>`).join('')}</table>`;
  }
  if (info.type === 'cells' && info.cells != null) return `<div class="rd-big"><b class="tnum">${nf(info.cells)}</b><span>cells</span><b class="tnum">${nf(info.genes)}</b><span>genes</span></div>`;
  if (info.type === 'text') {
    const t = info.html ? new DOMParser().parseFromString(info.html, 'text/html').body.textContent : info.text;
    return `<div class="rd-text" aria-hidden="true">${esc((t || '').trim().slice(0, 360))}</div>`;
  }
  return `<div class="rd-icon">${icon(KIND_ICON[f.preview] || 'file', 28)}</div>`;
}
function cardHtml(f) {
  const { esc } = R.deps;
  const n = checksFor(f.name, R.deps.checks).filter((c) => !c.acknowledged).length;
  const info = R.info.get(f.name);
  const planes = info && !(info instanceof Promise) && info.planes > 1 ? `<span class="rd-badge">${nf(info.planes)} ${esc(info.plane_word.toLowerCase())}s</span>` : '';
  return `<li><button type="button" class="rd-card ${R.sel === f.name ? 'on' : ''}" data-rd-file="${esc(f.name)}" aria-pressed="${R.sel === f.name}">
    <span class="rd-thumb kind-${esc(f.preview)}">${thumbHtml(f)}${planes}${n ? `<span class="rd-flag" title="${n} data check${n > 1 ? 's' : ''} about this file"><span class="sr-only">${n} data check${n > 1 ? 's' : ''}</span></span>` : ''}</span>
    <span class="rd-name" title="${esc(f.name)}">${esc(f.name)}</span>
    <span class="rd-meta" data-meta="${esc(f.name)}">${esc(metaLine(f, info instanceof Promise ? null : info))}<span class="rd-size">${esc(fmtSize(f.bytes))}</span></span></button></li>`;
}

// ------------------------------------------------------------------ plate heat map
function plateSvg(pl, mini = false) {
  const { esc } = R.deps;
  const nr = pl.rows.length, nc = pl.cols.length, cell = mini ? 10 : 30, pad = mini ? 0 : 22;
  const W = pad + nc * cell, H = pad + nr * cell;
  const lo = pl.min, hi = pl.max, span = hi - lo || 1;
  let s = `<svg class="rd-plate ${mini ? 'mini' : ''}" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(`Plate, ${nr} rows by ${nc} columns${pl.values ? `, values ${lo} to ${hi}` : ''}`)}">`;
  if (!mini) {
    pl.cols.forEach((c, j) => { s += `<text class="ax" x="${pad + j * cell + cell / 2}" y="14" text-anchor="middle">${c}</text>`; });
    pl.rows.forEach((r, i) => { s += `<text class="ax" x="10" y="${pad + i * cell + cell / 2 + 4}" text-anchor="middle">${esc(r)}</text>`; });
  }
  pl.rows.forEach((r, i) => pl.cols.forEach((c, j) => {
    const cx = pad + j * cell + cell / 2, cy = pad + i * cell + cell / 2, rad = cell * 0.42;
    if (pl.values) {
      const v = (pl.values[i] || [])[j];
      s += v == null ? `<circle class="empty" cx="${cx}" cy="${cy}" r="${rad}"/>`
        : `<circle cx="${cx}" cy="${cy}" r="${rad}" fill="${viridis((v - lo) / span)}"><title>${esc(`${r}${c}: ${v}`)}</title></circle>`;
    } else {
      const lab = ((pl.labels || [])[i] || [])[j] || '';
      s += `<circle class="${lab ? 'lab' : 'empty'}" cx="${cx}" cy="${cy}" r="${rad}"><title>${esc(`${r}${c}${lab ? `: ${lab}` : ': empty'}`)}</title></circle>`;
      if (!mini && lab) s += `<text class="wl" x="${cx}" y="${cy + 3}" text-anchor="middle">${esc(lab.length > 5 ? lab.slice(0, 5) : lab)}</text>`;
    }
  }));
  return `${s}</svg>`;
}
function legendHtml(pl) {
  if (!pl.values) return '<p class="hint">Each well shows its label; empty wells are dashed.</p>';
  return `<div class="rd-legend"><span class="tnum">${R.deps.esc(String(pl.min))}</span><span class="rd-ramp" aria-hidden="true"></span><span class="tnum">${R.deps.esc(String(pl.max))}</span></div>`;
}

// ------------------------------------------------------------------ the large preview
async function drawDetail() {
  const el = document.getElementById('rd-detail');
  const { esc, icon } = R.deps;
  if (!el) return;
  const f = R.files.find((x) => x.name === R.sel);
  if (!f) { el.innerHTML = '<p class="empty">Choose a file to see it here.</p>'; return; }
  R.deps.setContext({ label: f.name.split('/').pop(), file: f.name });
  const checks = checksFor(f.name, R.deps.checks);
  el.innerHTML = `<header class="rd-dhead"><div class="grow"><h2>${esc(f.name.split('/').pop())}</h2>
      <p class="hint">${esc(KIND_WORD[f.preview] || 'File')}, ${esc(fmtSize(f.bytes))}${f.name.includes('/') ? `, in ${esc(f.name.split('/').slice(0, -1).join('/'))}` : ''}</p></div></header>
    <div class="rd-view" id="rd-view"><div class="rd-loading"><span class="spinner" aria-hidden="true"></span> Reading the file</div></div>
    <dl class="rd-kv" id="rd-kv"></dl>
    ${checks.length ? `<h3 class="rd-h3">Data checks on this file</h3>${checks.map((c) => `<div class="rd-check sev-${esc(c.severity)}">${icon(c.acknowledged ? 'circle-check' : 'circle-alert', 16)}
      <div class="grow"><p>${esc(c.message)}</p>${c.acknowledged ? `<p class="hint">Handled${c.handling ? `: ${esc(c.handling)}` : ''}</p>` : ''}</div></div>`).join('')}` : ''}
    ${f.why && ['table', 'matrix', 'none'].includes(f.preview) ? `<p class="hint rd-why">${esc(f.why[0].toUpperCase() + f.why.slice(1))}</p>` : ''}
    ${f.issue ? `<div class="rd-check sev-warn">${icon('circle-alert', 16)}<div class="grow"><p>${esc(f.why || f.issue)}</p></div></div>` : ''}`;
  const info = await loadInfo(f);
  if (R.sel !== f.name || !document.getElementById('rd-view')) return;
  const view = document.getElementById('rd-view'), kv = document.getElementById('rd-kv');
  const rows = [];
  if (info.error) { view.innerHTML = `<p class="empty">No preview: ${esc(info.error)}.</p>`; return; }
  if (info.type === 'image' && f.preview === 'stack') {
    // a z-stack: the 3-D viewer (viewer3d.js: slices, projection, volume; marks and movies)
    rows.push(['Size', `${info.width} × ${info.height} pixels, ${nf(info.planes)} planes`]);
    if (info.pixel_size_um) rows.push(['Pixel size', `${info.pixel_size_um} µm`]);
    if (info.dtype) rows.push(['Bit depth', info.dtype.replace('uint', '') + '-bit']);
    kv.innerHTML = rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('');
    try {
      const { attachRaw } = await import('./viewer3d.js');
      await attachRaw(view, f.name, R.run, R.deps);
    } catch (e) { view.innerHTML = `<p class="empty">No 3-D view: ${esc(e.message)}.</p>`; }
    return;
  }
  if (info.type === 'image') {
    const many = info.planes > 1;
    R.plane = info.mean ? 'mean' : '0';
    view.innerHTML = `<figure class="rd-figure"><img id="rd-img" class="${info.width < 400 ? 'px' : ''}" src="${esc(url(f.name, { size: 'large', plane: R.plane }))}" alt="${esc(f.name)}"></figure>
      ${many ? `<div class="rd-scrub"><button type="button" class="btn small ${info.mean ? 'on' : ''}" data-rd-mean ${info.mean ? '' : 'hidden'}>Mean image</button>
        <label class="grow"><span class="sr-only">${esc(info.plane_word)}</span><input type="range" id="rd-plane" min="1" max="${info.planes}" value="1" aria-valuetext="${esc(info.plane_word)} 1 of ${info.planes}"></label>
        <span class="tnum hint" id="rd-plane-word">${info.mean ? `Mean of ${nf(info.planes)} ${esc(info.plane_word.toLowerCase())}s` : `${esc(info.plane_word)} 1 of ${nf(info.planes)}`}</span></div>` : ''}`;
    rows.push(['Size', `${info.width} × ${info.height} pixels`]);
    if (many) rows.push([`${info.plane_word}s`, nf(info.planes)]);
    if (info.pixel_size_um) rows.push(['Pixel size', `${info.pixel_size_um} µm`]);
    if (info.frame_rate_hz) rows.push(['Frame rate', `${info.frame_rate_hz} Hz (every ${info.frame_interval_s} s)`]);
    if (info.dtype) rows.push(['Bit depth', info.dtype.replace('uint', '') + '-bit' + (info.rgb ? ' colour' : '')]);
    if (info.axes && many) rows.push(['Axes', info.axes.split('').join(', ')]);
  } else if (info.type === 'fcs') {
    const ax = R.fcsAxes[f.name] || { x: info.x, y: info.y };
    R.fcsAxes[f.name] = ax;
    const opt = (sel) => info.channels.map((c) => `<option value="${esc(c.name)}" ${c.name === sel ? 'selected' : ''}>${esc(c.stain ? `${c.stain} (${c.name})` : c.name)}</option>`).join('');
    view.innerHTML = `<div class="rd-fcs"><label class="rd-axy">Vertical<select id="rd-fy">${opt(ax.y)}</select></label>
      <figure class="rd-figure density"><img id="rd-img" src="${esc(url(f.name, { size: 'large', x: ax.x, y: ax.y }))}" alt="${esc(`Density of ${ax.y} against ${ax.x}`)}"></figure>
      <label class="rd-axx">Horizontal<select id="rd-fx">${opt(ax.x)}</select></label></div>
      <table class="rd-table"><thead><tr><th>Channel</th><th>Stain</th></tr></thead><tbody>${info.channels.map((c) => `<tr><td>${esc(c.name)}</td><td>${esc(c.stain || '–')}</td></tr>`).join('')}</tbody></table>`;
    rows.push(['Events', nf(info.events)], ['Channels', String(info.channels.length)]);
    if (info.cytometer) rows.push(['Cytometer', info.cytometer]);
  } else if (info.type === 'table') {
    const pl = info.plate;
    const table = `<div class="rd-tablewrap"><table class="rd-table"><thead><tr>${(info.header || []).map((h) => `<th>${esc(h)}</th>`).join('')}</tr></thead>
      <tbody>${(info.rows || []).map((r) => `<tr>${r.map((c) => `<td class="${/^-?[\d.]+(e[-+]?\d+)?$/i.test(c) ? 'num' : ''}">${esc(c)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
    view.innerHTML = pl ? `<figure class="rd-figure plate">${plateSvg(pl)}${legendHtml(pl)}</figure>
        <details class="rd-more"><summary>${icon('chevron-right', 14)}The file as a table</summary>${table}</details>`
      : `${table}<p class="hint">The first ${Math.min((info.rows || []).length, info.n_rows)} of ${nf(info.n_rows)} rows${info.more_cols ? `, and ${info.more_cols} more columns` : ''}${info.skipped ? `; ${info.skipped} lines of instrument header above them` : ''}.</p>`;
    rows.push(['Rows', nf(info.n_rows)], ['Columns', nf(info.n_cols)]);
    if (pl) rows.push(['Plate', `${pl.rows.length} × ${pl.cols.length} wells`]);
  } else if (info.type === 'cells') {
    view.innerHTML = info.cells == null ? `<p class="empty">${esc(info.note || 'No cell counts in this file.')}</p>`
      : `<div class="rd-cells"><div><b class="tnum">${nf(info.cells)}</b><span>cells</span></div><div><b class="tnum">${nf(info.genes)}</b><span>genes</span></div></div>
      ${(info.obs || []).length ? `<h3 class="rd-h3">Columns describing the cells</h3><ul class="rd-tags">${info.obs.map((c) => `<li class="${c === info.sample_key ? 'on' : ''}">${esc(c)}</li>`).join('')}</ul>` : '<p class="hint">No columns describing the cells.</p>'}
      ${info.samples ? `<h3 class="rd-h3">Samples in “${esc(info.sample_key)}”</h3><p>${esc(info.samples.join(', '))}</p>` : ''}`;
    if (info.format) rows.push(['Format', info.format]);
    if (info.sample_key) rows.push(['Sample column', info.sample_key]);
    if ((info.labels || []).length) rows.push(['Cell labels', info.labels.join(', ')]);
    if ((info.obsm || []).length) rows.push(['Embeddings', info.obsm.join(', ')]);
  } else if (info.type === 'text') {
    view.innerHTML = info.html ? `<article class="rd-doc report">${info.html}</article>` : `<pre class="rd-pre">${esc(info.text || '')}</pre>`;
    if (info.pages) rows.push(['Pages', nf(info.pages)]);
  } else {
    view.innerHTML = `<div class="rd-none">${icon('file', 28)}<p class="hint">No preview for this kind of file.</p></div>`;
  }
  kv.innerHTML = rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('');
}

function paintLater(root) {
  // images: their size and frame count come later, for the meta line and the frames badge
  root.querySelectorAll('[data-later-info]').forEach((el) => {
    const io = new IntersectionObserver(async (ents) => {
      if (!ents.some((e) => e.isIntersecting)) return;
      io.disconnect();
      const f = R.files.find((x) => x.name === el.dataset.laterInfo);
      if (!f) return;
      const info = await loadInfo(f);
      if (!el.isConnected || info.error) return;
      const meta = document.querySelector(`[data-meta="${CSS.escape(f.name)}"]`);
      if (meta) meta.firstChild.textContent = metaLine(f, info);
      if (info.planes > 1) el.outerHTML = `<span class="rd-badge">${nf(info.planes)} ${R.deps.esc(info.plane_word.toLowerCase())}s</span>`;
    }, { rootMargin: '200px' });
    io.observe(el.parentElement);
  });
  root.querySelectorAll('[data-later]').forEach((el) => {
    const io = new IntersectionObserver(async (ents) => {
      if (!ents.some((e) => e.isIntersecting)) return;
      io.disconnect();
      const f = R.files.find((x) => x.name === el.dataset.later);
      if (!f) return;
      const info = await loadInfo(f);
      if (!el.isConnected) return;
      el.outerHTML = miniHtml(f, info);
      const meta = document.querySelector(`[data-meta="${CSS.escape(f.name)}"]`);
      if (meta) meta.firstChild.textContent = metaLine(f, info);
    }, { rootMargin: '200px' });
    io.observe(el);
  });
}

export async function mountRawData(body, run, deps) {
  R.deps = deps;
  if (!R.run || R.run.id !== run.id) { R.info = new Map(); R.sel = null; R.fcsAxes = {}; }
  R.run = run;
  body.closest('.acol')?.classList.add('wide');
  body.innerHTML = '<section id="raw-root" class="rd"><p class="empty">Reading the data folder…</p></section>';
  let data = { files: [] };
  try { data = await deps.api(`/api/runs/${encodeURIComponent(run.id)}/rawdata`); } catch (e) { data = { files: [], error: e.message }; }
  const root = document.getElementById('raw-root');
  if (!root) return;
  const { esc, icon } = deps;
  R.files = data.files || [];
  const sheetFirst = (f) => (f.preview === 'text' ? 1 : 0);
  if (!R.sel || !R.files.some((f) => f.name === R.sel)) {
    const flagged = R.files.find((f) => checksFor(f.name, deps.checks).some((c) => !c.acknowledged));
    R.sel = (flagged || [...R.files].sort((a, b) => sheetFirst(a) - sheetFirst(b))[0] || {}).name || null;
  }
  const general = deps.checks.filter((c) => !R.files.some((f) => checksFor(f.name, [c]).length));
  const open = deps.checks.filter((c) => !c.acknowledged).length;
  const assay = data.files.length ? (deps.assay || null) : null;
  root.innerHTML = `<div class="rd-head">
      ${assay ? `<span class="chip">${icon(deps.assayIcon(assay), 15)}${esc(deps.assayLabel(assay))}<span class="hint">detected from the files</span></span>` : ''}
      <span class="hint">${R.files.length} file${R.files.length === 1 ? '' : 's'}${data.folder ? `, in <span class="mono rd-folder" title="${esc(data.folder)}">${esc(data.folder.split('/').slice(-2).join('/'))}</span>` : ''}</span>
      <span class="grow"></span>
      <span class="rd-sum ${open ? 'attn' : 'ok'}">${icon(open ? 'circle-alert' : 'circle-check', 15)}${open ? `${open} data check${open > 1 ? 's' : ''} to look at` : deps.checks.length ? 'Data checks handled' : 'No problems found in the files'}</span></div>
    ${general.map((c) => `<div class="rd-check sev-${esc(c.severity)} wide">${icon(c.acknowledged ? 'circle-check' : 'circle-alert', 16)}<div class="grow"><p>${esc(c.message)}</p>${c.acknowledged ? '<p class="hint">Handled</p>' : ''}</div></div>`).join('')}
    ${R.files.length ? `<div class="rd-split"><ul class="rd-grid" aria-label="Files in the data folder">${R.files.map(cardHtml).join('')}</ul>
      <aside class="rd-detail" id="rd-detail" aria-live="polite" aria-label="Preview of the selected file"></aside></div>`
    : `<p class="empty">${data.online === false ? 'The data folder is not available on this computer.' : esc(data.error || 'No files in the data folder.')}</p>`}`;
  paintLater(root);
  drawDetail();
}

function setPlane(v) {
  const f = R.files.find((x) => x.name === R.sel), info = R.info.get(R.sel);
  if (!f || !info || info instanceof Promise) return;
  R.plane = v;
  const word = document.getElementById('rd-plane-word');
  if (word) word.textContent = v === 'mean' ? `Mean of ${nf(info.planes)} ${info.plane_word.toLowerCase()}s`
    : `${info.plane_word} ${+v + 1} of ${nf(info.planes)}${info.frame_interval_s && info.plane_axis === 'T' ? `, ${(v * info.frame_interval_s).toFixed(1)} s` : ''}`;
  document.querySelector('[data-rd-mean]')?.classList.toggle('on', v === 'mean');
  clearTimeout(R.timer);
  R.timer = setTimeout(() => { const img = document.getElementById('rd-img'); if (img) img.src = url(f.name, { size: 'large', plane: v }); }, 90);
}

document.addEventListener('click', (e) => {
  const c = e.target.closest('[data-rd-file]');
  if (c) {
    R.sel = c.dataset.rdFile;
    document.querySelectorAll('.rd-card').forEach((b) => { const on = b.dataset.rdFile === R.sel; b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on)); });
    drawDetail();
    return;
  }
  if (e.target.closest('[data-rd-mean]')) { const r = document.getElementById('rd-plane'); if (r) r.value = 1; setPlane('mean'); }
});
document.addEventListener('input', (e) => {
  if (e.target.id === 'rd-plane') {
    const info = R.info.get(R.sel);
    e.target.setAttribute('aria-valuetext', `${info && info.plane_word ? info.plane_word : 'Plane'} ${e.target.value} of ${e.target.max}`);
    setPlane(String(+e.target.value - 1));
  }
});
document.addEventListener('change', (e) => {
  if (e.target.id !== 'rd-fx' && e.target.id !== 'rd-fy') return;
  const ax = R.fcsAxes[R.sel] || {};
  ax[e.target.id === 'rd-fx' ? 'x' : 'y'] = e.target.value;
  R.fcsAxes[R.sel] = ax;
  const img = document.getElementById('rd-img');
  if (img) { img.src = url(R.sel, { size: 'large', x: ax.x, y: ax.y }); img.alt = `Density of ${ax.y} against ${ax.x}`; }
});
document.addEventListener('keydown', (e) => {
  const c = e.target.closest && e.target.closest('.rd-card');
  if (!c || !['ArrowRight', 'ArrowLeft', 'ArrowDown', 'ArrowUp'].includes(e.key)) return;
  const all = [...document.querySelectorAll('.rd-card')], i = all.indexOf(c);
  const cols = Math.max(1, Math.round(c.closest('.rd-grid').clientWidth / c.offsetWidth));
  const j = { ArrowRight: i + 1, ArrowLeft: i - 1, ArrowDown: i + cols, ArrowUp: i - cols }[e.key];
  if (all[j]) { e.preventDefault(); all[j].focus(); all[j].click(); }
});
