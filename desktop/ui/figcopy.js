// Copying figures straight to the clipboard (the user's "support direct copy in the figures"), to paste into
// PowerPoint, Keynote, Word, Google Docs, Slack or Illustrator.
//
// "Copy" puts the figure system's own rendering on the clipboard (figcopy.py: the page at its journal width, or a
// panel as it stands on the page): a PNG at 300 dpi, and, where the browser takes it, the SVG too (image/svg+xml, else
// text/html holding the inline SVG), so vector-aware apps get vectors. "Copy data" puts the stored values the panel
// draws on the clipboard as tab-separated text (Excel, Prism). The clipboard write is started inside the click, with
// the files still loading (ClipboardItem with promises), which WebKit (the desktop app's webview) and Chromium both
// accept; when the clipboard is refused the file is downloaded instead, and the toast says so.
//
// Markup anywhere in the app can ask for it:
//   <button data-copy="figure" data-copy-run="<run id>" [data-copy-panel="<panel id>"]>   the page, or one panel
//   <button data-copy="data" data-copy-run="<run id>" data-copy-panel="<panel id>">         the panel's table
//   <button data-copy="src" data-copy-src="<file url>" data-copy-name="...">                a stored image as it is
// The Analysis bench's result figures get a Copy button of their own (.br-fig, decorated below).
import { icon } from './icons.js';

const BA = () => window.BA;

export function canWriteImages() {
  return !!(navigator.clipboard && navigator.clipboard.write && window.ClipboardItem);
}

function svgTypeSupported() {
  try { return !!(window.ClipboardItem && ClipboardItem.supports && ClipboardItem.supports('image/svg+xml')); } catch { return false; }
}

function download(blob, name) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
}

async function blobOf(url, type) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  const b = await r.blob();
  return type && b.type !== type ? new Blob([b], { type }) : b;
}

function htmlOf(svgText, alt) {
  const svg = svgText.replace(/^<\?xml[^>]*>\s*/, '').replace(/<!DOCTYPE[^>]*>\s*/i, '');
  return `<meta charset="utf-8"><figure title="${alt.replace(/"/g, '&quot;')}">${svg}</figure>`;
}

/** Copy a figure page or panel of a run. Returns what was done: 'clipboard' or 'download'. */
export function copyFigure(run, panel = null, label = '') {
  const { api, fileUrl, toast } = BA();
  const info = api(`/api/runs/${encodeURIComponent(run)}/figure-copy`, { method: 'POST', json: { panel } });
  const png = info.then((r) => blobOf(fileUrl(run, r.png), 'image/png'));
  const svgText = info.then((r) => (r.svg ? fetch(fileUrl(run, r.svg)).then((x) => (x.ok ? x.text() : '')) : ''));
  const what = label || (panel ? 'panel' : 'figure');
  const name = (r) => `${(r.name || what).replace(/[^\w.-]+/g, '_')}.png`;
  const fallback = async (why) => {
    try {
      const r = await info;
      download(await png, name(r));
      toast(`The clipboard was not available (${why}): downloaded the ${what} as a PNG (300 dpi) instead.`, true);
    } catch (e) { toast(`Could not copy the ${what}: ${e.message}`, true); }
    return 'download';
  };
  if (!canWriteImages()) return fallback('this browser cannot put images on the clipboard');
  const items = { 'image/png': png };
  const vec = svgTypeSupported();
  items['text/html'] = svgText.then((t) => new Blob([t ? htmlOf(t, what) : ''], { type: 'text/html' }));
  if (vec) items['image/svg+xml'] = svgText.then((t) => new Blob([t], { type: 'image/svg+xml' }));
  let item;
  try { item = new ClipboardItem(items); } catch (e) { return fallback(e.message); }
  return navigator.clipboard.write([item]).then(async () => {
    const r = await info;
    toast(`Copied ${what} (PNG, ${r.dpi || 300} dpi${vec ? ', with vectors' : ', vectors as HTML'}).`);
    return 'clipboard';
  }, (e) => fallback(e && e.name === 'NotAllowedError' ? 'permission refused' : (e && e.message) || 'refused'));
}

/** Copy the stored values a panel draws as tab-separated text. */
export function copyData(run, panel, label = '') {
  const { state, toast } = BA();
  const url = `${state.api}/api/runs/${encodeURIComponent(run)}/figure-copy/${encodeURIComponent(panel)}/data.tsv`;
  const text = fetch(url).then(async (r) => {
    if (!r.ok) { let d = ''; try { d = (await r.json()).detail; } catch { /* plain */ } throw new Error(d || `HTTP ${r.status}`); }
    return { body: await r.text(), rows: Number(r.headers.get('X-Rows') || 0) };
  });
  const what = label || `panel ${panel}`;
  const done = (t) => toast(`Copied the data of ${what} (${t.rows} row${t.rows === 1 ? '' : 's'}, tab-separated).`);
  const fallback = async (why) => {
    try {
      const t = await text;
      download(new Blob([t.body], { type: 'text/tab-separated-values' }), `${panel}.tsv`);
      toast(`The clipboard was not available (${why}): downloaded the data as ${panel}.tsv instead.`, true);
    } catch (e) { toast(`No data to copy: ${e.message}`, true); }
  };
  if (navigator.clipboard && navigator.clipboard.write && window.ClipboardItem) {
    let item;
    try { item = new ClipboardItem({ 'text/plain': text.then((t) => new Blob([t.body], { type: 'text/plain' })) }); } catch { item = null; }
    if (item) return navigator.clipboard.write([item]).then(() => text.then(done), (e) => fallback((e && e.message) || 'refused'));
  }
  if (navigator.clipboard && navigator.clipboard.writeText) {
    return text.then((t) => navigator.clipboard.writeText(t.body).then(() => done(t), (e) => fallback(e.message)), (e) => toast(`No data to copy: ${e.message}`, true));
  }
  return fallback('this browser has no clipboard access');
}

/** Copy a stored image as it is (the Analysis bench's step figures). */
export function copySrc(url, name = 'figure') {
  const { toast } = BA();
  const png = blobOf(url, 'image/png');
  const fallback = async (why) => {
    try { download(await png, `${name.replace(/[^\w.-]+/g, '_')}.png`); toast(`The clipboard was not available (${why}): downloaded the figure instead.`, true); } catch (e) { toast(`Could not copy: ${e.message}`, true); }
  };
  if (!canWriteImages()) return fallback('this browser cannot put images on the clipboard');
  let item;
  try { item = new ClipboardItem({ 'image/png': png }); } catch (e) { return fallback(e.message); }
  return navigator.clipboard.write([item]).then(() => toast('Copied figure (PNG, as stored).'), (e) => fallback((e && e.message) || 'refused'));
}

/** Copy and Copy data buttons for a panel of a run (or Copy alone for the whole page). */
export function copyButtons(esc, run, panel = null, label = '', { small = true, data = true, iconOnly = false } = {}) {
  const lab = label || (panel ? 'this panel' : 'the figure');
  const cls = iconOnly ? 'icon-btn small' : `btn ${small ? 'small' : ''} ghost`;
  return `<span class="fig-copy ${iconOnly ? 'icons' : ''}" role="group" aria-label="Copy ${esc(lab)}">
    <button type="button" class="${cls}" data-copy="figure" data-copy-run="${esc(run)}" ${panel ? `data-copy-panel="${esc(panel)}"` : ''}
      data-copy-label="${esc(lab)}" aria-label="Copy ${esc(lab)}" title="Copy ${esc(lab)} to paste into slides or a document (PNG, 300 dpi, and vectors where the app takes them)">${icon('copy', 14)}${iconOnly ? '' : ' Copy'}</button>
    ${panel && data ? `<button type="button" class="${cls}" data-copy="data" data-copy-run="${esc(run)}" data-copy-panel="${esc(panel)}"
      data-copy-label="${esc(lab)}" aria-label="Copy the data of ${esc(lab)}" title="Copy the values ${esc(lab)} draws as tab-separated text (Excel, Prism)">${icon('table', 14)}${iconOnly ? '' : ' Copy data'}</button>` : ''}</span>`;
}

// one delegated handler for every copy button in the app
document.addEventListener('click', (e) => {
  const b = e.target.closest && e.target.closest('[data-copy]');
  if (!b || b.disabled || !window.BA) return;
  e.preventDefault();
  e.stopPropagation();
  const kind = b.dataset.copy;
  if (kind === 'figure') copyFigure(b.dataset.copyRun, b.dataset.copyPanel || null, b.dataset.copyLabel || '');
  else if (kind === 'data') copyData(b.dataset.copyRun, b.dataset.copyPanel, b.dataset.copyLabel || '');
  else if (kind === 'src') copySrc(b.dataset.copySrc, b.dataset.copyName || 'figure');
}, true);

// the Analysis bench's result figures (bench.js draws them; a Copy button is added to each without changing it)
function decorateBench(root) {
  if (!root.querySelectorAll) return;
  for (const fig of root.querySelectorAll('.br-fig:not([data-copy-ready])')) {
    const img = fig.querySelector('img');
    if (!img) continue;
    fig.dataset.copyReady = '1';
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'btn small ghost fig-copy-float';
    b.dataset.copy = 'src';
    b.dataset.copySrc = img.currentSrc || img.src;
    b.dataset.copyName = (fig.querySelector('figcaption') || {}).textContent?.trim().slice(0, 60) || 'figure';
    b.setAttribute('aria-label', `Copy this figure: ${b.dataset.copyName}`);
    b.title = 'Copy this figure (PNG, as stored)';
    b.innerHTML = `${icon('copy', 14)} Copy`;
    fig.append(b);
  }
}
new MutationObserver((ms) => { for (const m of ms) for (const n of m.addedNodes) if (n.nodeType === 1) decorateBench(n.matches && n.matches('.br-fig') ? n.parentNode || n : n); })
  .observe(document.documentElement, { childList: true, subtree: true });
