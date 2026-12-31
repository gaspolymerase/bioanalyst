// The app's own dialogs, as BioManager's BioDialog: never the browser's prompt() or confirm(), which a desktop
// window (WKWebView) may not show at all and which cannot carry the app's look. Each returns a promise.
//
//   ask(question, {value, placeholder, okLabel, multiline}) -> the text, or null when cancelled
//   confirmAction(question, {okLabel, danger, detail})     -> true or false
//
// One primary button per dialog; a destructive one is red. Escape and Cancel answer null/false.
import { esc } from './dom.js';

function open(inner, { onOk, focus }) {
  return new Promise((resolve) => {
    const d = document.createElement('dialog');
    d.className = 'bdlg';
    d.innerHTML = inner;
    document.body.append(d);
    let answered = false;
    const finish = (v) => { if (answered) return; answered = true; resolve(v); d.close(); d.remove(); };
    d.addEventListener('cancel', (e) => { e.preventDefault(); finish(null); });
    d.querySelector('[data-bdlg="cancel"]').addEventListener('click', () => finish(null));
    d.querySelector('form').addEventListener('submit', (e) => { e.preventDefault(); finish(onOk(d)); });
    d.showModal();
    (d.querySelector(focus) || d.querySelector('[data-bdlg="ok"]')).focus();
  });
}

const foot = (okLabel, danger) => `<div class="bdlg-foot"><button type="button" class="btn" data-bdlg="cancel">Cancel</button>
  <button class="btn ${danger ? 'danger' : 'primary'}" data-bdlg="ok">${esc(okLabel)}</button></div>`;

export function ask(question, { value = '', placeholder = '', okLabel = 'OK', multiline = true } = {}) {
  const field = multiline
    ? `<textarea class="bdlg-field" rows="4" placeholder="${esc(placeholder)}">${esc(value)}</textarea>`
    : `<input type="text" class="bdlg-field" value="${esc(value)}" placeholder="${esc(placeholder)}">`;
  return open(`<form method="dialog"><p class="bdlg-q">${esc(question)}</p>${field}${foot(okLabel)}</form>`, {
    focus: '.bdlg-field',
    onOk: (d) => d.querySelector('.bdlg-field').value.trim() || null,
  });
}

export function confirmAction(question, { okLabel = 'OK', danger = false, detail = '' } = {}) {
  return open(`<form method="dialog"><p class="bdlg-q">${esc(question)}</p>${detail ? `<p class="bdlg-detail">${esc(detail)}</p>` : ''}${foot(okLabel, danger)}</form>`, {
    onOk: () => true,
  }).then((v) => v === true);
}
