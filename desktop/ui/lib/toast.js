// Toasts, as BioManager's: one line, gone after a few seconds, with at most one action. An action makes "Undo"
// possible instead of asking first (BioManager 3.7: Undo instead of questions).
//
//   toast(message, {bad, action: {label, run}, ms})
//   removeLater(message, {hide, show, send, ms})   for what the server cannot undo: the item is hidden at once
//       (hide), deleted only when the toast goes (send), and shown again (show) if the person presses Undo.
import { esc } from './dom.js';

function host() {
  let h = document.querySelector('.toasts');
  if (!h) { h = document.createElement('div'); h.className = 'toasts'; h.setAttribute('role', 'status'); h.setAttribute('aria-live', 'polite'); document.body.append(h); }
  return h;
}

export function toast(message, { bad = false, action = null, ms } = {}) {
  const t = document.createElement('div');
  t.className = 'toast' + (bad ? ' bad' : '');
  t.innerHTML = `<span>${esc(message)}</span>${action ? `<button type="button">${esc(action.label)}</button>` : ''}`;
  host().append(t);
  let gone = false;
  const close = () => { if (!gone) { gone = true; t.remove(); } };
  const life = ms ?? (action ? 8000 : bad ? 6000 : 3000);
  const timer = setTimeout(close, life);
  if (action) t.querySelector('button').addEventListener('click', () => { clearTimeout(timer); close(); action.run(); });
  return { close, element: t };
}

export function removeLater(message, { hide, show, send, ms = 8000 }) {
  hide();
  let undone = false;
  return new Promise((resolve) => {
    const t = toast(message, { ms, action: { label: 'Undo', run: () => { undone = true; show(); resolve(false); } } });
    setTimeout(async () => {
      if (undone) return;
      t.close();
      try { await send(); resolve(true); } catch (e) { show(); toast(e.message, { bad: true }); resolve(false); }
    }, ms);
  });
}
