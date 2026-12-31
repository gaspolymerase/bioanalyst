// The composer: the one place to talk (DESIGN-SYSTEM-2 "Composer and attachments"). A raised card floating over the
// bottom of the workspace, centred, with the content visible around it (the stage keeps room for it at its end: see
// watchSize): a context chip naming the stage and the selection, the attachments as chips above the input, the model
// menu, an attach button and send; the thinking strip (ask.js) floats with it, directly above.
//
// For the stage builds (Labels, the Analysis bench, ...):
//
//   import { registerStageHandler, setContext, onAttachmentsChange } from './composer.js';
//
//   registerStageHandler(stage, { placeholder, contextLabel(ctx), onSubmit(text, attachments, ctx) }) -> unregister()
//     stage: 'raw' | 'label' | 'analysis' | 'results' | 'figures' (the shell's stage keys).
//     placeholder: string, or (ctx) => string: the input's hint on that stage.
//     contextLabel(ctx): the words after "On: " in the chip, e.g. 'Analysis, Find the cells'. Without it the chip
//       reads "On: <Stage>" or "On: <Stage>, <ctx.label>".
//     onSubmit(text, attachments, ctx): handles a message sent on that stage; may return a Promise. Return false
//       (or resolve to false) to hand the message to the default chat and revise flow instead. Throwing keeps the
//       text in the input and shows the error. When it resolves, the input and the attachments are cleared.
//     While the agent is running (steer mode) or a checkpoint waits, the shell's own flow takes every message.
//     Every message is routed first (ask.js, POST /api/ask/stream): a question is answered by the model in the thinking
//     strip above the composer and never reaches onSubmit; a change (or the change part of a mixed message) does,
//     with ctx.routed set. Return { refused: true, message } when the stage cannot read it as a change: it is then
//     answered as a question instead.
//   setContext(partial): merge into the context, e.g. { step: 3, op: 'calcium_detect_rois', label: 'Find the cells' };
//     a key set to null or undefined is removed. The context resets to { stage, run } when the stage or run changes.
//   getContext() -> { stage, run, stageName, mode, ...what the stage set }
//   onAttachmentsChange(cb) -> unsubscribe(): cb(attachments) after every add, upload, removal or clear.
//   getAttachments() -> [{ id, name, size, kind, path, status: 'uploading' | 'ready' | 'error', error?, excerpt? }]
//     kind: 'data' | 'paper' | 'figure' | 'table' | 'other' (decided by the server from the file type).
//   clearAttachments(), focusComposer(), attachmentContext(text, attachments) (the default flow's message text).
//
// Attachments are uploaded as soon as they are picked or dropped (POST /api/runs/{id}/attachments, stored under the
// run's attachments/); the handler gets the uploaded records. The shell (app.js) calls bindComposer and renderComposer.
import { icon } from './icons.js';
import { mountFloat } from './floatwin.js';   // move, resize, fold while working on the page, ⌘J

const S = {
  handlers: new Map(),          // stage -> handler
  ctx: { stage: '', run: '', stageName: '' },
  atts: [],
  listeners: new Set(),
  deps: null,                   // { api, toast, defaultSubmit(text, attachments, ctx, opts) }
  opts: null,                   // the last renderComposer options
  wrap: null,
  busy: false,
  drag: 0,
};
import { esc } from './lib/dom.js';
const KIND_WORD = { data: 'Data', paper: 'Paper', figure: 'Figure', table: 'Table', other: 'File' };
const KIND_ICON = { data: 'microscope', paper: 'file-text', figure: 'image', table: 'file-spreadsheet', other: 'file' };
const MAX_BYTES = 200 * 1024 * 1024;       // the server's limit (web_attachments.MAX_BYTES)

export function fmtSize(n) {
  if (n == null) return '';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`;
  if (n < 1024 ** 3) return `${(n / 1024 / 1024).toFixed(n < 10 * 1024 * 1024 ? 1 : 0)} MB`;
  return `${(n / 1024 ** 3).toFixed(1)} GB`;
}

// ------------------------------------------------------------------ the public API
export function registerStageHandler(stage, handler) {
  S.handlers.set(stage, handler || {});
  if (S.ctx.stage === stage) refresh();
  return () => { if (S.handlers.get(stage) === handler) { S.handlers.delete(stage); if (S.ctx.stage === stage) refresh(); } };
}
// a stage with its own handler (Labels' words corrections) keeps the composer usable at its checkpoint
export function hasStageHandler(stage) { return S.handlers.has(stage); }
export function setContext(partial = {}) {
  const next = { ...S.ctx };
  for (const [k, v] of Object.entries(partial)) { if (v === null || v === undefined) delete next[k]; else next[k] = v; }
  S.ctx = next;
  paintContext();
}
export function getContext() { return { ...S.ctx, mode: (S.opts && S.opts.mode) || 'turn' }; }
export function onAttachmentsChange(cb) { S.listeners.add(cb); return () => S.listeners.delete(cb); }
export function getAttachments() { return S.atts.map((a) => ({ ...a })); }
export function clearAttachments() { S.atts = []; paintAttachments(); emit(); }
export function focusComposer() { const ta = document.getElementById('composer-text'); if (ta && !ta.disabled) ta.focus(); }

// the default flow's message: the scientist's words, then what is attached (names and kinds) and, for papers and
// notes, the start of their text, all within the server's 4,000 characters
export function attachmentContext(text, atts) {
  const ready = (atts || []).filter((a) => a.status !== 'error' && a.status !== 'uploading');
  const words = (text || '').trim() || (ready.length ? 'Use the attached files as context.' : '');
  if (!ready.length) return words;
  const list = ready.map((a) => `${a.name} (${(KIND_WORD[a.kind] || 'File').toLowerCase()}, ${fmtSize(a.size)}${a.text_chars ? `, ${a.text_chars.toLocaleString()} characters of text` : ''})`).join('; ');
  let out = `${words}\n\nAttached (stored with this analysis under attachments/): ${list}.`;
  for (const a of ready) {
    const room = 3900 - out.length - 40 - a.name.length;
    if (!a.excerpt || room < 200) continue;
    out += `\n\nText of ${a.name}, start: ${a.excerpt.slice(0, room)}`;
  }
  return out.slice(0, 4000);
}

// ------------------------------------------------------------------ the shell's side
export function bindComposer(deps) {
  S.deps = deps;
  document.addEventListener('submit', (e) => { if (e.target.id === 'composer') { e.preventDefault(); e.stopPropagation(); submit(); } }, true);
  document.addEventListener('keydown', (e) => {
    if (e.target.id !== 'composer-text') return;
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); }
  });
  document.addEventListener('input', (e) => { if (e.target.id === 'composer-text') grow(e.target); });
  document.addEventListener('click', (e) => {
    const t = e.target.closest('[data-cmp]');
    if (!t) return;
    e.preventDefault();
    if (t.dataset.cmp === 'attach') document.getElementById('composer-file')?.click();
    if (t.dataset.cmp === 'remove') removeAttachment(t.dataset.id);
  });
  document.addEventListener('change', (e) => {
    if (e.target.id !== 'composer-file') return;
    addFiles([...e.target.files]);
    e.target.value = '';
  });
  // drop files onto the composer (the sidebar's own drag of an analysis carries no files and is left alone)
  const hasFiles = (e) => [...((e.dataTransfer && e.dataTransfer.types) || [])].includes('Files');
  const zone = (e) => e.target.closest && e.target.closest('#composer-wrap');
  document.addEventListener('dragenter', (e) => { if (!hasFiles(e) || !zone(e) || !canAttach()) return; S.drag += 1; dropMark(true); });
  document.addEventListener('dragleave', (e) => { if (!hasFiles(e) || !zone(e)) return; S.drag = Math.max(0, S.drag - 1); if (!S.drag) dropMark(false); });
  document.addEventListener('dragover', (e) => { if (hasFiles(e) && zone(e) && canAttach()) { e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; } });
  document.addEventListener('drop', (e) => {
    if (!hasFiles(e) || !zone(e)) return;
    e.preventDefault(); S.drag = 0; dropMark(false);
    if (canAttach()) addFiles([...e.dataTransfer.files]);
  });
}

// draw the composer into wrap. opts: { stage, stageName, run, mode: 'turn' | 'steer', disabled, placeholder,
// above: html shown above the input (history, live status), tools: html (history chip), model: html (model menu) }
export function renderComposer(wrap, opts) {
  if (!wrap) return;
  const runChanged = S.ctx.run !== opts.run;
  if (runChanged || S.ctx.stage !== opts.stage) {
    S.ctx = { stage: opts.stage, run: opts.run, stageName: opts.stageName || opts.stage };
    if (runChanged && S.atts.length) { S.atts = []; emit(); }     // attachments belong to one analysis
  }
  S.opts = opts; S.wrap = wrap;
  const old = document.getElementById('composer-text');
  const draft = old ? old.value : '';
  const focused = document.activeElement === old;
  const strip = document.getElementById('ask-strip');        // the thinking strip (ask.js) keeps its place and scroll
  if (strip) strip.remove();
  wrap.innerHTML = `<div class="composer-box">${opts.above || ''}<div class="cmp-strip-slot" id="cmp-strip-slot"></div>
    <form class="composer" id="composer" data-mode="${opts.mode === 'steer' ? 'steer' : 'turn'}">
      <div class="cmp-atts" id="composer-atts" aria-live="polite"></div>
      <div class="cmp-row">
        <span class="cmp-ctx" id="composer-ctx" title="What the message is about"></span>
        <label class="sr-only" for="composer-text">Message</label>
        <textarea id="composer-text" rows="1" ${opts.disabled ? 'disabled' : ''}></textarea>
        <input type="file" id="composer-file" multiple hidden tabindex="-1">
        <button type="button" class="icon-btn" data-cmp="attach" aria-label="Attach files" title="Attach files (or drop them here)" ${canAttach() ? '' : 'disabled'}>${icon('paperclip', 17)}</button>
        ${opts.tools || ''}${opts.model || ''}
        <button class="send-btn" aria-label="Send" title="Send (Enter)" ${opts.disabled ? 'disabled' : ''}>${icon('arrow-up', 16)}</button>
      </div>
    </form></div>`;
  const ta = document.getElementById('composer-text');
  ta.value = draft;
  if (strip && !runChanged) document.getElementById('cmp-strip-slot').appendChild(strip);
  paintContext(); paintAttachments();
  grow(ta);
  if (focused) ta.focus();
  if (S.deps && S.deps.afterRender) { try { S.deps.afterRender(wrap, opts); } catch (err) { console.warn(err); } }
  watchSize(wrap);
  if (wrap.id === 'composer-wrap') mountFloat(wrap);   // the page's window; the start sheet's composer stays in its sheet
}

// the composer floats over the bottom of the content: its live height (the thinking strip, attachments, a taller
// input) is the stage's bottom padding, so the last line of every stage scrolls clear of it (--cmp-space on the
// page that holds it; the stage styles use it)
let sizer = null, sized = null;
function watchSize(wrap) {
  const box = wrap.querySelector('.composer-box');
  const host = wrap.parentElement;
  if (!box || !host || typeof ResizeObserver === 'undefined') return;
  if (sized === box) return;
  if (sizer) sizer.disconnect();
  sized = box;
  const set = () => {
    const gap = parseFloat(getComputedStyle(wrap).paddingBottom) || 0;
    host.style.setProperty('--cmp-space', `${Math.ceil(box.getBoundingClientRect().height + gap + 16)}px`);
  };
  sizer = new ResizeObserver(set);
  sizer.observe(box);
  set();
}

// the chip says "On: " once, whatever a stage's contextLabel returns ("Labels" or "On: Labels" both read "On: Labels")
export function chipWords(words) { return `On: ${String(words || '').replace(/^\s*(On:\s*)+/i, '')}`; }

function refresh() { if (S.wrap && S.opts && S.wrap.isConnected) { paintContext(); } }
function handler() { return S.handlers.get(S.ctx.stage) || null; }
function canAttach() { return !!(S.opts && S.opts.run && !S.opts.disabled); }
function emit() { for (const cb of S.listeners) { try { cb(getAttachments()); } catch (err) { console.warn(err); } } }
function grow(ta) { ta.style.height = 'auto'; ta.style.height = `${Math.min(ta.scrollHeight, 168)}px`; }
function dropMark(on) { document.getElementById('composer-wrap')?.classList.toggle('drop', on); }

function paintContext() {
  const chip = document.getElementById('composer-ctx'), ta = document.getElementById('composer-text');
  if (!chip || !S.opts) return;
  const h = handler(), c = getContext();
  let words = c.label ? `${c.stageName}, ${c.label}` : c.stageName;
  if (h && h.contextLabel && S.opts.mode !== 'steer') { try { words = h.contextLabel(c) || words; } catch (err) { console.warn(err); } }
  chip.textContent = S.opts.chip || chipWords(words);        // "Answering: ..." while the agent waits for an answer
  chip.classList.toggle('answering', !!S.opts.chip);
  let ph = S.opts.placeholder || '';
  if (h && h.placeholder && S.opts.mode !== 'steer' && !S.opts.disabled && !S.opts.chip) ph = typeof h.placeholder === 'function' ? h.placeholder(c) : h.placeholder;
  if (ta) { ta.placeholder = ph; ta.setAttribute('aria-label', ph ? `Message: ${ph}` : 'Message'); }
}

function paintAttachments() {
  const el = document.getElementById('composer-atts');
  if (!el) return;
  el.hidden = !S.atts.length;
  el.innerHTML = S.atts.map((a) => {
    const meta = a.status === 'uploading' ? 'Uploading' : a.status === 'error' ? esc(a.error || 'Could not attach') : `${KIND_WORD[a.kind] || 'File'}, ${fmtSize(a.size)}`;
    return `<span class="att-chip ${a.status}" data-kind="${esc(a.kind || 'other')}" title="${esc(a.name)}">
      ${a.status === 'uploading' ? '<span class="spinner" aria-hidden="true"></span>' : icon(a.status === 'error' ? 'circle-alert' : KIND_ICON[a.kind] || 'file', 15)}
      <span class="att-name">${esc(a.name)}</span><span class="att-meta">${meta}</span>
      <button type="button" class="att-x" data-cmp="remove" data-id="${esc(a.id)}" aria-label="Remove ${esc(a.name)}">${icon('x', 13)}</button></span>`;
  }).join('');
}

async function addFiles(files) {
  const run = S.opts && S.opts.run;
  if (!run || !files.length) return;
  for (const f of files) {
    const local = { id: `up-${Math.random().toString(36).slice(2, 9)}`, name: f.name, size: f.size, kind: '', status: 'uploading' };
    if (f.size > MAX_BYTES) { Object.assign(local, { status: 'error', error: `Larger than ${fmtSize(MAX_BYTES)}` }); S.atts.push(local); continue; }
    S.atts.push(local);
    paintAttachments(); emit();
    const fd = new FormData();
    fd.append('file', f, f.name);
    try {
      const rec = await S.deps.api(`/api/runs/${encodeURIComponent(run)}/attachments`, { method: 'POST', body: fd });
      Object.assign(local, rec, { status: 'ready' });
    } catch (err) { Object.assign(local, { status: 'error', error: String(err.message || err) }); }
    if (!S.atts.includes(local)) continue;       // removed while it uploaded
    paintAttachments(); emit();
  }
  paintAttachments(); emit();
}

// files dropped on the desktop window come as paths (lib/dropzone.js): the backend copies them, nothing is uploaded
export async function addPaths(paths) {
  const run = S.opts && S.opts.run;
  if (!run || !paths.length || !canAttach()) return false;
  for (const path of paths) {
    const name = path.split(/[\\/]/).pop();
    const local = { id: `up-${Math.random().toString(36).slice(2, 9)}`, name, size: 0, kind: '', status: 'uploading' };
    S.atts.push(local);
    paintAttachments(); emit();
    try {
      const rec = await S.deps.api(`/api/runs/${encodeURIComponent(run)}/attachments/from-path`, { method: 'POST', json: { path } });
      Object.assign(local, rec, { status: 'ready' });
    } catch (err) { Object.assign(local, { status: 'error', error: String(err.message || err) }); }
    paintAttachments(); emit();
  }
  return true;
}
export function canAttachHere() { return canAttach(); }

function removeAttachment(id) {
  S.atts = S.atts.filter((a) => a.id !== id);
  paintAttachments(); emit();
  focusComposer();
}

async function submit() {
  const ta = document.getElementById('composer-text');
  if (!ta || ta.disabled || S.busy || !S.opts) return;
  const text = ta.value.trim();
  if (S.atts.some((a) => a.status === 'uploading')) { S.deps.toast('The files are still uploading: send when they are attached.'); return; }
  const atts = S.atts.filter((a) => a.status === 'ready').map((a) => ({ ...a }));
  if (!text && !atts.length) return;
  const ctx = getContext(), h = handler(), opts = S.opts;
  S.busy = true;
  ta.value = ''; grow(ta);
  // a change goes to the stage's handler (or the default flow); it may return {refused, message} when the stage cannot
  // read it, and the router then answers it as a question instead
  const change = async (words) => {
    const c = { ...ctx, routed: !!S.deps.route };
    if (h && h.onSubmit && ctx.mode !== 'steer') {
      const res = await h.onSubmit(words, atts, c);
      if (res !== false) return res;
    }
    return S.deps.defaultSubmit(words, atts, c, opts);
  };
  try {
    // every message is routed first (ask.js): a question is answered in the thinking strip, a change goes to change()
    if (S.deps.route) await S.deps.route(text, atts, ctx, opts, change);
    else await change(text);
    S.atts = S.atts.filter((a) => a.status !== 'ready' && a.status !== 'error');
    paintAttachments(); emit();
  } catch (err) {
    const now = document.getElementById('composer-text');
    if (now && !now.value) { now.value = text; grow(now); }
    S.deps.toast(String(err.message || err), true);
  } finally { S.busy = false; }
}
