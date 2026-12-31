// Folders in the sidebar (desktop/ui/treefolders.js: the nesting, the counts and the needs-input roll-up, the markup)
// and an analysis's files in groups (desktop/ui/outputs.js), under node. Run by tests/test_folders.py.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { folderAddButton, folderTree, groupInner, rowMenuButton } from '../../desktop/ui/treefolders.js';
import { groupFiles, groupOf, outputListHtml } from '../../desktop/ui/outputs.js';

const a = (key, status, folder = null) => ({ key, name: key, latest: `${key}-r`, runs: [`${key}-r`], status, folder });
const folders = [
  { id: 'f1', name: 'Lung', project_id: null, parent: null },
  { id: 'f2', name: 'Round 2', project_id: null, parent: 'f1' },
  { id: 'f3', name: 'Empty', project_id: null, parent: null },
];
const list = [a('x', 'waiting', 'f1'), a('y', 'running', 'f2'), a('z', 'waiting', 'f2'), a('w', 'finished'), a('v', 'finished', 'gone')];

test('folders nest one level; analyses in no (or an unknown) folder stay at the top', () => {
  const t = folderTree(list, folders);
  assert.deepEqual(t.folders.map((f) => f.id), ['f1', 'f3']);
  assert.deepEqual(t.folders[0].children.map((f) => f.id), ['f2']);
  assert.deepEqual(t.root.map((x) => x.key), ['w', 'v']);
});

test('a folder counts what it holds, subfolders included, and rolls up the analyses that need an answer', () => {
  const t = folderTree(list, folders);
  const lung = t.folders[0], round2 = lung.children[0], empty = t.folders[1];
  assert.equal(lung.count, 3);
  assert.equal(lung.needs, 2);
  assert.equal(round2.count, 2);
  assert.equal(round2.needs, 1);
  assert.equal(empty.count, 0);
  assert.equal(empty.needs, 0);
});

test('the markup: folders first with their count and amber roll-up, then the rest; searching hides folders with no match', () => {
  const rows = (l) => l.map((x) => `<li><a class="an-row" data-key="${x.key}">${x.name}</a></li>`).join('');
  const html = groupInner('_inbox', list, folders, rows);
  assert.ok(html.indexOf('data-folder="f1"') < html.indexOf('data-key="w"'));
  assert.match(html, /data-folder="f1"[\s\S]*?aria-label="2 analyses need your answer"[^>]*>2<[\s\S]*?class="pcount"[^>]*>3</);
  assert.match(html, /data-drop-folder="f2"/);
  assert.match(html, /tf-sub/);
  assert.match(html, /Empty\. Drag an analysis here\./);
  assert.match(html, /data-fmenu="f1"[^>]*aria-label="Folder actions: Lung"/);
  const only = (l) => rows(l.filter((x) => x.key === 'y'));
  const searched = groupInner('_inbox', list, folders, only, { filtering: true });
  assert.match(searched, /data-folder="f2"/);
  assert.doesNotMatch(searched, /data-folder="f3"/);                  // the empty folder: no match inside
  assert.match(folderAddButton('_inbox', 'Inbox'), /data-new-folder="_inbox"[^>]*aria-label="New folder in Inbox"/);
  assert.match(rowMenuButton(a('x', 'running')), /data-amenu="x"[^>]*aria-haspopup="menu"/);
});

test('files fall into four groups, in order, each file once', () => {
  assert.equal(groupOf('summary.csv'), 'tables');
  assert.equal(groupOf('final_figures/Fig1.PNG'), 'figures');
  assert.equal(groupOf('movie.mp4'), 'figures');
  assert.equal(groupOf('report.md'), 'report');
  assert.equal(groupOf('reproduce.py'), 'data');
  assert.equal(groupOf('recipe.json'), 'data');
  assert.equal(groupOf('.csv'), 'data');
  const g = groupFiles(['report.md', 'summary.csv', 'recipe.json', 'fig.png', 'summary.csv', 'reproduce.py']);
  assert.deepEqual(g.map((x) => [x.label, x.files]), [['Tables', ['summary.csv']], ['Figures', ['fig.png']],
    ['Report and methods', ['report.md']], ['Data and environment', ['recipe.json', 'reproduce.py']]]);
  const html = outputListHtml(['summary.csv', 'report.md'], { link: (f) => `<a>${f}</a>`, defaultOpen: ['tables'] });
  assert.match(html, /<details class="og-group" data-og="tables" open>/);
  assert.match(html, /<details class="og-group" data-og="report" >/);
  assert.match(html, /og-count">1</);
});

test('a folder being deleted (Undo still showing) is drawn as the server will leave it', () => {
  const t = folderTree(list, folders, new Set(['f1']));
  assert.deepEqual(t.folders.map((f) => f.id), ['f2', 'f3']);           // its subfolder a level up
  assert.deepEqual(t.root.map((x) => x.key), ['x', 'w', 'v']);           // its analysis with its parent (the group)
  assert.equal(t.folders[0].count, 2);
  const u = folderTree(list, folders, new Set(['f2']));
  assert.deepEqual(u.folders[0].analyses.map((x) => x.key), ['x', 'y', 'z']);   // into Lung
});
