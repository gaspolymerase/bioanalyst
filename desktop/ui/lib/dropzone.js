// Files dropped anywhere on the window (BioManager's drop areas, made one layer for the whole app). While files are
// dragged over the window a layer says what dropping them where the pointer is will do, and the place under the
// pointer is outlined:
//
//   a project in the sidebar    "Add to <project>"         -> organise them into that project's folder (organize.js)
//   an experiment page          "Add to this experiment"   -> organise them into its folder
//   the AI window               "Attach to the message"    -> attachments of the message (composer.js)
//   anywhere else               "Start an analysis"        -> organise if they are loose, then the start sheet
//
// In the desktop app the files come with their paths, from the shell's own drag-and-drop events (Tauri's
// tauri://drag-* events; the webview's HTML drop gives no path), so nothing is uploaded or copied just to look at it.
// In a browser only the files' contents are available: they go to the start sheet, which uploads them.
//
//   initDropzone({ desktop, listen, resolve(element) -> {kind, label, ...} | null, onDrop({target, paths, files}) })
import { esc } from './dom.js';
import { icon } from '../icons.js';

let D = null;
let layer = null, outlined = null, depth = 0;

const ICON = { new: 'plus', project: 'folder-input', experiment: 'folder-plus', attach: 'paperclip', none: 'x' };

function show(target) {
  if (!layer) {
    layer = document.createElement('div');
    layer.className = 'dropzone';
    layer.setAttribute('aria-hidden', 'true');
    document.body.append(layer);
  }
  layer.innerHTML = `<div class="dz-card ${target.kind === 'none' ? 'no' : ''}">${icon(ICON[target.kind] || 'upload', 20)}<div>
    <b>${esc(target.label)}</b>${target.detail ? `<span>${esc(target.detail)}</span>` : ''}</div></div>`;
  layer.classList.add('on');
  const el = target.element || null;
  if (outlined !== el) {
    outlined?.classList.remove('dz-target');
    outlined = el;
    outlined?.classList.add('dz-target');
  }
}

function hide() {
  depth = 0;
  layer?.classList.remove('on');
  outlined?.classList.remove('dz-target');
  outlined = null;
}

function targetAt(x, y) {
  const el = document.elementFromPoint(x, y);
  return (el && D.resolve(el)) || { kind: 'new', label: 'Start an analysis with these files' };
}

const hasFiles = (e) => [...((e.dataTransfer && e.dataTransfer.types) || [])].includes('Files');

export function initDropzone(deps) {
  D = deps;
  if (D.desktop && D.listen) {
    // the shell's events: positions are in the window's physical pixels
    const at = (p) => { const r = window.devicePixelRatio || 1; return p ? [p.x / r, p.y / r] : [innerWidth / 2, innerHeight / 2]; };
    D.listen('tauri://drag-enter', (e) => show(targetAt(...at(e.payload && e.payload.position))));
    D.listen('tauri://drag-over', (e) => show(targetAt(...at(e.payload && e.payload.position))));
    D.listen('tauri://drag-leave', () => hide());
    D.listen('tauri://drag-drop', (e) => {
      const p = e.payload || {};
      const t = targetAt(...at(p.position));
      hide();
      if ((p.paths || []).length && t.kind !== 'none') D.onDrop({ target: t, paths: p.paths, files: null });
    });
    return;
  }
  // a browser: the page's own drag events (the sidebar's drag of an analysis carries no files and is left alone)
  document.addEventListener('dragenter', (e) => { if (!hasFiles(e)) return; depth += 1; show(targetAt(e.clientX, e.clientY)); });
  document.addEventListener('dragover', (e) => {
    if (!hasFiles(e)) return;
    const t = targetAt(e.clientX, e.clientY);
    show(t);
    if (t.kind === 'attach') return;              // the composer takes it (composer.js)
    e.preventDefault();
    e.dataTransfer.dropEffect = t.kind === 'none' ? 'none' : 'copy';
  });
  document.addEventListener('dragleave', (e) => { if (!hasFiles(e)) return; depth = Math.max(0, depth - 1); if (!depth) hide(); });
  document.addEventListener('drop', (e) => {
    if (!hasFiles(e)) return;
    const t = targetAt(e.clientX, e.clientY);
    hide();
    if (t.kind === 'attach') return;
    e.preventDefault();
    if (t.kind !== 'none') D.onDrop({ target: t, paths: null, files: [...e.dataTransfer.files] });
  });
  window.addEventListener('blur', hide);
}
