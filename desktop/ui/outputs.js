// An analysis's own files in four collapsible groups (benchanalyst/outputs.py has the same rule, and so does the
// desktop shell's export): Tables (csv), Figures (png, svg, pdf, mp4), Report and methods (md, html), Data and
// environment (json, reproduce.py and the rest). A grouped view only: the files stay where they are in the run folder;
// the export zip uses the same folders. Which groups are open is remembered per viewer (localStorage, try/catch).

export const OUTPUT_GROUPS = [
  ['tables', 'Tables', 'table'],
  ['figures', 'Figures', 'image'],
  ['report', 'Report and methods', 'file-text'],
  ['data', 'Data and environment', 'file'],
];
const BY_EXT = {
  ...Object.fromEntries(['csv', 'tsv', 'xlsx', 'xls'].map((x) => [x, 'tables'])),
  ...Object.fromEntries(['png', 'svg', 'pdf', 'mp4', 'jpg', 'jpeg', 'gif', 'tif', 'tiff', 'webm'].map((x) => [x, 'figures'])),
  ...Object.fromEntries(['md', 'html', 'htm'].map((x) => [x, 'report'])),
};
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

// a run file's path -> its group's key
export function groupOf(rel) {
  const name = String(rel || '').split(/[\\/]/).pop();
  const dot = name.lastIndexOf('.');
  const ext = dot > 0 ? name.slice(dot + 1).toLowerCase() : '';
  return BY_EXT[ext] || 'data';
}

// files -> the non-empty groups, in order, each file once
export function groupFiles(files) {
  const seen = new Set(), by = {};
  for (const f of files || []) {
    if (!f || seen.has(f)) continue;
    seen.add(f);
    (by[groupOf(f)] ||= []).push(f);
  }
  return OUTPUT_GROUPS.filter(([k]) => by[k]).map(([key, label, ic]) => ({ key, label, icon: ic, files: by[key] }));
}

const OPEN_KEY = 'ba.outputs.open';
function openState() { try { return JSON.parse(localStorage.getItem(OPEN_KEY) || '{}') || {}; } catch { return {}; } }

// the grouped list. `link(f)` draws a file's link, `describe(f)` a short note; `defaultOpen` names the groups open the
// first time (afterwards the viewer's own choice); `icon` is icons.js's icon()
export function outputListHtml(files, { link, describe = () => '', defaultOpen = ['tables', 'figures'], icon = () => '', where = '' } = {}) {
  const groups = groupFiles(files);
  if (!groups.length) return '<p class="hint">No files yet.</p>';
  const st = openState();
  return `<div class="og-list" data-og-where="${esc(where)}">${groups.map((g) => {
    const open = st[g.key] !== undefined ? st[g.key] : defaultOpen.includes(g.key);
    return `<details class="og-group" data-og="${g.key}" ${open ? 'open' : ''}>
      <summary>${icon(g.icon, 15)}<span class="og-title">${esc(g.label)}</span><span class="og-count">${g.files.length}</span>${icon('chevron-right', 14)}</summary>
      <table class="files og-files"><tbody>${g.files.map((f) => `<tr><td>${link(f)}</td><td>${esc(describe(f) || '')}</td></tr>`).join('')}</tbody></table>
    </details>`;
  }).join('')}</div>`;
}

if (typeof document !== 'undefined') {
  document.addEventListener('toggle', (e) => {
    const d = e.target;
    if (!d.classList || !d.classList.contains('og-group')) return;
    const st = openState();
    st[d.dataset.og] = d.open;
    try { localStorage.setItem(OPEN_KEY, JSON.stringify(st)); } catch { /* private mode */ }
  }, true);
}
