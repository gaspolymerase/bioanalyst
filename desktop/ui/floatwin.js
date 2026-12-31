// The AI window floats (the scientist's choice, 2026-12-31: a side panel is too narrow for an analysis), but it must
// never sit in the way. What this adds to the composer card (composer.js) and the thread on it (ask.js):
//
//   - a grip on top: drag the window anywhere over the page; it snaps to the bottom centre, the bottom corners or
//     the top corners when let go near them; a double click puts it back at the bottom centre;
//   - a handle on its right edge: drag to make it narrower or wider (380 to 1100 px);
//   - quiet while you work: a press, a drag or typing in the page itself folds the thread to its one-line head, so a
//     gate line or a table is never covered; the thread opens again with a press or the cursor in the window;
//   - ⌘J (Ctrl J) puts the cursor in the window, or hides the thread when the cursor is already there.
//
// Where it was and how wide it is are kept in this browser (localStorage), the same for every page.

const KEY = 'ba.float';
const MIN_W = 380, MAX_W = 1100, SNAP = 48;

function load() { try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch { return {}; } }
function save(v) { try { localStorage.setItem(KEY, JSON.stringify(v)); } catch { /* private mode: not kept */ } }

let pos = load();          // { dx, dy, w } in px, relative to the default place (bottom centre)
let bound = false;

function apply(wrap) {
  const box = wrap && wrap.querySelector('.composer-box');
  if (!box) return;
  box.style.setProperty('--cmp-dx', `${pos.dx || 0}px`);
  box.style.setProperty('--cmp-dy', `${pos.dy || 0}px`);
  if (pos.w) box.style.setProperty('--cmp-w', `${pos.w}px`); else box.style.removeProperty('--cmp-w');
  wrap.classList.toggle('moved', !!(pos.dx || pos.dy));
}

// keep the window inside the page it floats over
function clamp(wrap, box, dx, dy) {
  const host = wrap.parentElement.getBoundingClientRect();
  const r = box.getBoundingClientRect();
  const baseLeft = r.left - (pos.dx || 0), baseTop = r.top - (pos.dy || 0);
  const minDx = host.left + 8 - baseLeft, maxDx = host.right - 8 - (baseLeft + r.width);
  const minDy = host.top + 8 - baseTop, maxDy = 0;              // never below its own bottom place
  return [Math.max(minDx, Math.min(maxDx, dx)), Math.max(minDy, Math.min(maxDy, dy)), { minDx, maxDx, minDy }];
}

function drag(wrap, ev, kind) {
  const box = wrap.querySelector('.composer-box');
  if (!box) return;
  ev.preventDefault();
  const x0 = ev.clientX, y0 = ev.clientY, start = { ...pos }, w0 = box.getBoundingClientRect().width;
  wrap.classList.add('dragging');
  const move = (e) => {
    if (kind === 'move') {
      const [dx, dy] = clamp(wrap, box, (start.dx || 0) + e.clientX - x0, (start.dy || 0) + e.clientY - y0);
      pos = { ...pos, dx, dy };
    } else {
      // the box stays centred on its place, so a drag of the right edge by d widens it by 2d
      pos = { ...pos, w: Math.round(Math.max(MIN_W, Math.min(MAX_W, w0 + 2 * (e.clientX - x0)))) };
    }
    apply(wrap);
  };
  const up = () => {
    window.removeEventListener('pointermove', move);
    window.removeEventListener('pointerup', up);
    wrap.classList.remove('dragging');
    if (kind === 'move') {
      // snap: near an edge it goes to that edge; near the bottom centre it goes home
      const [, , b] = clamp(wrap, box, 0, 0);
      let { dx = 0, dy = 0 } = pos;
      if (Math.abs(dx) < SNAP && Math.abs(dy) < SNAP) { dx = 0; dy = 0; }
      if (dx - b.minDx < SNAP) dx = b.minDx;
      if (b.maxDx - dx < SNAP) dx = b.maxDx;
      if (dy - b.minDy < SNAP) dy = b.minDy;
      if (-dy < SNAP) dy = 0;
      pos = { ...pos, dx, dy };
      apply(wrap);
    }
    save(pos);
  };
  window.addEventListener('pointermove', move);
  window.addEventListener('pointerup', up);
}

// called by composer.js each time it draws the card
export function mountFloat(wrap) {
  const box = wrap && wrap.querySelector('.composer-box');
  if (!box || box.querySelector('.cmp-grip')) { apply(wrap); return; }
  box.insertAdjacentHTML('afterbegin', '<div class="cmp-grip" role="button" tabindex="0" aria-label="Move the AI window (double click: back to its place)" title="Drag to move; double click to put it back"></div>');
  box.insertAdjacentHTML('beforeend', '<div class="cmp-edge" role="separator" aria-orientation="vertical" aria-label="Make the AI window wider or narrower" title="Drag to resize"></div>');
  box.querySelector('.cmp-grip').addEventListener('pointerdown', (e) => drag(wrap, e, 'move'));
  box.querySelector('.cmp-grip').addEventListener('dblclick', () => { pos = { w: pos.w }; apply(wrap); save(pos); });
  box.querySelector('.cmp-grip').addEventListener('keydown', (e) => {
    const step = e.shiftKey ? 64 : 16, k = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[e.key];
    if (!k) return;
    e.preventDefault();
    const [dx, dy] = clamp(wrap, box, (pos.dx || 0) + k[0], (pos.dy || 0) + k[1]);
    pos = { ...pos, dx, dy }; apply(wrap); save(pos);
  });
  box.querySelector('.cmp-edge').addEventListener('pointerdown', (e) => drag(wrap, e, 'width'));
  // it opens again on a press or the cursor inside it, not on hover, so it never jumps away from the pointer
  box.addEventListener('pointerdown', (e) => { if (!e.target.closest('.cmp-grip, .cmp-edge')) wrap.classList.remove('quiet'); });
  box.addEventListener('focusin', () => wrap.classList.remove('quiet'));
  apply(wrap);
  if (!bound) bindPage();
}

// working in the page folds the thread; the window itself never does
function bindPage() {
  bound = true;
  const quiet = (e) => {
    const wrap = document.getElementById('composer-wrap');
    if (!wrap || !e.target || !e.target.closest) return;
    if (e.target.closest('.composer-box, dialog, .toasts')) return;
    if (e.target.closest('.ascroll, .xscroll, .figpanel')) wrap.classList.add('quiet');
  };
  document.addEventListener('pointerdown', quiet, true);
  document.addEventListener('keydown', (e) => {
    if ((e.metaKey || e.ctrlKey) && !e.altKey && e.key.toLowerCase() === 'j') {
      const ta = document.getElementById('composer-text'), wrap = document.getElementById('composer-wrap');
      if (!ta || !wrap) return;
      e.preventDefault();
      if (document.activeElement === ta) { wrap.classList.add('quiet'); ta.blur(); } else { wrap.classList.remove('quiet'); ta.focus(); }
      return;
    }
    if (e.target && e.target.closest && e.target.closest('.ascroll, .xscroll') && e.target.matches('input, textarea, select, [contenteditable]')) quiet(e);
  }, true);
}
