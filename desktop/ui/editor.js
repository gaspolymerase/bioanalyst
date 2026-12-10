// The code editor (CodeMirror 6, vendor/codemirror.js) of custom steps and the notebook. A page puts
//   <div class="code-host" data-code-src="ID"></div><textarea id="ID" hidden>code</textarea>
// in its HTML and the editor appears there, editing the textarea (the value forms read, with an "input" event on each
// change). Hosts are mounted when they reach the page (a MutationObserver), so forms drawn as HTML strings need no
// extra call. Shift-Enter (or Cmd/Ctrl-Enter) sends a "code-run" event from the host. Plain ES module, no inline styles.
import { codeEditor } from './vendor/codemirror.js';

const EDITORS = new WeakMap();

export function mount(host) {
  if (!host || host.dataset.ready) return EDITORS.get(host);
  // the textarea is looked up again on each change: a form drawn again replaces it (same id), the editor stays
  const first = host.dataset.codeSrc ? document.getElementById(host.dataset.codeSrc) : host.nextElementSibling;
  const srcOf = () => (host.dataset.codeSrc ? document.getElementById(host.dataset.codeSrc) : host.nextElementSibling) || first;
  host.dataset.ready = '1';
  const ed = codeEditor(host, {
    doc: first ? first.value : (host.dataset.code || ''),
    readOnly: host.dataset.readonly === '1',
    label: host.getAttribute('aria-label') || 'Code',
    placeholder: host.dataset.placeholder || '',
    lineNumbers: host.dataset.lines !== '0',
    onChange: (v) => { const src = srcOf(); if (src) { src.value = v; src.dispatchEvent(new Event('input', { bubbles: true })); } },
    onRun: () => host.dispatchEvent(new CustomEvent('code-run', { bubbles: true })),
  });
  EDITORS.set(host, ed);
  return ed;
}
export function editorOf(host) { return EDITORS.get(host) || null; }

function scan(root) {
  if (!root || !root.querySelectorAll) return;
  if (root.matches?.('.code-host:not([data-ready])')) mount(root);
  root.querySelectorAll('.code-host:not([data-ready])').forEach(mount);
}
new MutationObserver((muts) => {
  for (const m of muts) for (const n of m.addedNodes) if (n.nodeType === 1) scan(n);
}).observe(document.documentElement, { childList: true, subtree: true });
scan(document);
