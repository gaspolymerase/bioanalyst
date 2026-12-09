// The status lights' decisions (desktop/ui/status.js), under node: the mapping from the /api/tree payload, the
// transitions that become alerts (never twice), "seen" per run, and the title count. Run by tests/test_status_lights.py
// (or: node --test tests/js/status_lights.test.mjs).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  alertText, diffSnapshots, freshEvents, groupBadge, lightHtml, needsCount, plainError, rowLight, seenStore, snapshot,
  statusChip, statusKey, titleFor, treeRows,
} from '../../desktop/ui/status.js';

const row = (key, status, extra = {}) => ({ key, name: key, latest: `${key}-r1`, runs: [`${key}-r1`], status, ...extra });
const tree = (inbox, projects = []) => ({ inbox, projects });

function memStorage() {
  const m = new Map();
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), _m: m };
}

test('a run payload maps to its status word: review cards and questions need the scientist', () => {
  assert.equal(statusKey({ status: 'running', review: { kind: 'labels', title: 'Check the cell-type labels' } }), 'waiting');
  assert.equal(statusKey({ status: 'running', question: { question: 'Which is the control?' } }), 'waiting');
  assert.equal(statusKey({ status: 'running', waiting_for_answer: true }), 'waiting');
  assert.equal(statusKey({ status: 'running', needs: { kind: 'decide', title: 'Dead cells' } }), 'waiting');
  assert.equal(statusKey({ status: 'running' }), 'running');
  assert.equal(statusKey({ status: 'finished', review: null }), 'finished');
  assert.equal(statusKey({}), 'stopped');
  assert.equal(statusKey(null), 'stopped');
});

test('the tree payload maps to five lights, distinct in kind', () => {
  const seen = seenStore(memStorage(), () => 1000);
  assert.equal(rowLight(row('a', 'running'), { seen }), 'running');
  assert.equal(rowLight(row('a', 'queued'), { seen }), 'queued');
  assert.equal(rowLight(row('a', 'waiting'), { seen }), 'input');
  assert.equal(rowLight(row('a', 'error', { changed: 1200 }), { seen }), 'error');
  assert.equal(rowLight(row('a', 'stopped', { changed: 1200 }), { seen }), 'stopped');
  assert.equal(rowLight(row('a', 'stopped', { changed: 1200, error: 'ConnectionError: Connection refused' }), { seen }), 'error');
  // a stop or an error, like a finished run, shows until opened, and older ones (before the lights) never do
  assert.equal(rowLight(row('b', 'stopped', { changed: 900 }), { seen }), '');
  assert.equal(rowLight(row('b', 'error', { changed: 1200 }), { seen, viewing: true }), '');
  assert.equal(rowLight(row('a', 'open'), { seen }), '');          // built by hand, in progress: nothing to show
  assert.equal(rowLight(row('a', null), { seen }), '');            // never analysed
  // finished: a check only when it finished after the lights started and was not opened
  assert.equal(rowLight(row('a', 'finished', { changed: 1200 }), { seen }), 'done');
  assert.equal(rowLight(row('a', 'finished', { changed: 900 }), { seen }), '');     // older than the lights: not news
  assert.equal(rowLight(row('a', 'finished', { changed: 1200 }), { seen, viewing: true }), '');
  seen.mark('a-r1');
  assert.equal(rowLight(row('a', 'finished', { changed: 1200 }), { seen }), '');
});

test('seen is kept per run (each version is a run), survives a reload, and works without storage', () => {
  const st = memStorage();
  const s1 = seenStore(st, () => 500);
  assert.equal(s1.since, 500);
  assert.equal(s1.isSeen('v1', 600), false);
  assert.equal(s1.mark('v1'), true);
  assert.equal(s1.mark('v1'), false);                                // already seen
  const s2 = seenStore(st, () => 9999);                              // a reload keeps the list and the start
  assert.equal(s2.since, 500);
  assert.equal(s2.isSeen('v1', 600), true);
  assert.equal(s2.isSeen('v2', 600), false);                         // the next version of the same analysis is new
  const broken = { getItem() { throw new Error('blocked'); }, setItem() { throw new Error('blocked'); } };
  const s3 = seenStore(broken, () => 100);
  assert.equal(s3.isSeen('x', 200), false);
  s3.mark('x');
  assert.equal(s3.isSeen('x', 200), true);
  const s4 = seenStore(null, () => 1);
  for (let i = 0; i < 3005; i++) s4.mark(`r${i}`);
  assert.equal(s4.isSeen('r3004', 5), true);                         // the list is pruned, the newest kept
});

test('transitions become alerts once: input, finished, error; the first look alerts nothing', () => {
  const t0 = snapshot(tree([row('scrna', 'running'), row('elisa', 'running'), row('flow', 'waiting', { needs: { kind: 'labels', id: 'r1', title: 'Check the cell-type labels' } })]), 100);
  assert.deepEqual(diffSnapshots(null, t0), []);                     // already waiting at load: the lights say it
  const needs = { kind: 'labels', id: 'r1', title: 'Check the cell-type labels' };
  const t1 = snapshot(tree([row('scrna', 'waiting', { needs }), row('elisa', 'finished', { changed: 101 }),
    row('flow', 'waiting', { needs: { kind: 'labels', id: 'r1', title: 'Check the cell-type labels' } })]), 102);
  const ev = diffSnapshots(t0, t1);
  assert.deepEqual(ev.map((e) => [e.key, e.kind]), [['scrna', 'input'], ['elisa', 'finished']]);
  const given = new Set();
  assert.equal(freshEvents(ev, given).length, 2);
  // the next read with nothing new: no event; the same events again (e.g. a re-read): none given twice
  const t2 = snapshot(tree([row('scrna', 'waiting', { needs }), row('elisa', 'finished', { changed: 101 }),
    row('flow', 'waiting', { needs: { kind: 'labels', id: 'r1', title: 'Check the cell-type labels' } })]), 104);
  assert.deepEqual(diffSnapshots(t1, t2), []);
  assert.equal(freshEvents(ev, given).length, 0);
  // a second card on the same run (labels, then the plan) is a new event
  const t3 = snapshot(tree([row('scrna', 'waiting', { needs: { kind: 'plan', id: 'r2', title: 'Confirm the analysis plan' } })]), 106);
  const ev3 = diffSnapshots(t2, t3);
  assert.deepEqual(ev3.map((e) => e.kind), ['input']);
  assert.notEqual(ev3[0].id, ev[0].id);
  // running -> error
  const t4 = snapshot(tree([row('qpcr', 'running')]), 110);
  const t5 = snapshot(tree([row('qpcr', 'error', { error: 'openai.APIConnectionError: Connection error.' })]), 112);
  assert.deepEqual(diffSnapshots(t4, t5).map((e) => e.kind), ['error']);
  // the agent stops when the model server fails (status "stopped", the reason as its error): an error alert
  const t6 = snapshot(tree([row('qpcr', 'stopped', { error: 'ConnectionError: Connection refused' })]), 112);
  assert.deepEqual(diffSnapshots(t4, t6).map((e) => e.kind), ['error']);
});

test('a live run that stops is an alert; a stopped run that stays stopped is not', () => {
  const a = snapshot(tree([row('x', 'running'), row('y', 'waiting'), row('z', 'stopped')]), 1);
  const b = snapshot(tree([row('x', 'stopped'), row('y', 'stopped'), row('z', 'stopped')]), 2);
  assert.deepEqual(diffSnapshots(a, b).map((e) => [e.key, e.kind]), [['x', 'stopped'], ['y', 'stopped']]);
});

test('new analyses: one that appears waiting alerts; one that finished long ago does not; a new version starts fresh', () => {
  const t0 = snapshot(tree([row('old', 'finished', { changed: 50 })]), 1000);
  const t1 = snapshot(tree([row('old', 'finished', { changed: 50 }), row('fresh', 'waiting', { needs: { kind: 'question', title: 'Which is the control?' } }),
    row('scanned', 'finished', { changed: 40 }), row('quick', 'finished', { changed: 1001 })]), 1002);
  assert.deepEqual(diffSnapshots(t0, t1).map((e) => [e.key, e.kind]), [['fresh', 'input'], ['quick', 'finished']]);
  // a new version of an analysis that was waiting: its latest run changes, so its own waiting is news
  const v1 = snapshot(tree([row('a', 'waiting', { needs: { kind: 'labels', id: 'r1', title: 'x' } })]), 1);
  const v2 = snapshot(tree([{ ...row('a', 'waiting', { needs: { kind: 'labels', id: 'r1', title: 'x' } }), latest: 'a-r2' }]), 2);
  assert.deepEqual(diffSnapshots(v1, v2).map((e) => e.kind), ['input']);
});

test('the title shows how many analyses need an answer', () => {
  const t = tree([row('a', 'waiting'), row('b', 'running')], [{ id: 'p', name: 'Lab share', analyses: [row('c', 'waiting'), row('d', 'finished')] }]);
  assert.equal(treeRows(t).length, 4);
  assert.equal(needsCount(t), 2);
  assert.equal(titleFor(needsCount(t)), '(2) BioManager Analyst');
  assert.equal(titleFor(0), 'BioManager Analyst');
  assert.equal(needsCount(null), 0);
});

test('alert words: what the run waits for, and an error in plain words', () => {
  const w = alertText({ kind: 'input', name: '08-scrna-bal-lung', needs: { kind: 'labels', title: 'Confirm the cell types' } });
  assert.equal(w.lead + w.rest, '08-scrna-bal-lung needs your answer: confirm the cell types');
  assert.equal(alertText({ kind: 'finished', name: 'Real data demo' }).lead + alertText({ kind: 'finished', name: 'Real data demo' }).rest, 'Real data demo finished');
  const q = alertText({ kind: 'input', name: 'Anti-CD3', needs: { kind: 'question', title: 'Which mice received anti-CD3?' } });
  assert.equal(q.rest, ' needs your answer: Which mice received anti-CD3?');
  const d = alertText({ kind: 'input', name: 'Blood', needs: { kind: 'decide', title: 'Dead cells' } });
  assert.equal(d.rest, ' needs your answer: decide dead cells');
  assert.equal(alertText({ kind: 'input', name: 'x', needs: { kind: 'gates', title: 'CD3 cut' } }).rest, ' needs your answer: CD3 cut');
  assert.equal(plainError('Traceback (most recent call last):\n  File "x"\nValueError: the plate has no standards'), 'the plate has no standards');
  assert.equal(plainError('openai.APIConnectionError: Connection error.'), 'could not reach the model server');
  assert.equal(plainError(''), 'it stopped unexpectedly');
  assert.match(alertText({ kind: 'error', name: 'qPCR', error: 'RuntimeError: no Cq column' }).rest, /stopped with an error: no Cq column$/);
});

test('the marks: a role, a word for screen readers, a hover text; a change fades in once', () => {
  const h = lightHtml('input', { title: 'Needs your answer: check the gating' });
  assert.match(h, /class="sl sl-input"/);
  assert.match(h, /role="img" aria-label="Needs your answer"/);
  assert.match(h, /title="Needs your answer: check the gating"/);
  assert.match(lightHtml('running'), /aria-label="Working"/);
  assert.match(lightHtml('done'), /aria-label="Finished"/);
  assert.match(lightHtml('done'), /<svg/);
  assert.match(lightHtml('error'), /aria-label="Stopped with an error"/);
  assert.equal(lightHtml(''), '');
  // keyed: the first draw and an unchanged redraw do not animate; a change does, once
  assert.doesNotMatch(lightHtml('running', { key: 'k' }), /sl-enter/);
  assert.doesNotMatch(lightHtml('running', { key: 'k' }), /sl-enter/);
  assert.match(lightHtml('input', { key: 'k' }), /sl-enter/);
  assert.doesNotMatch(lightHtml('input', { key: 'k' }), /sl-enter/);
  // next to a word, the light is decoration
  assert.match(statusChip('waiting', 'Needs your answer'), /aria-hidden="true"/);
  assert.match(statusChip('waiting', 'Needs your answer'), /sl-input/);
  assert.match(statusChip('running', 'Running'), /sl-running/);
  assert.doesNotMatch(statusChip('open', 'In progress'), /class="sl/);
});

test('a group header counts the analyses that need an answer', () => {
  assert.match(groupBadge([row('a', 'waiting'), row('b', 'waiting'), row('c', 'running')]), /aria-label="2 analyses need your answer"[^>]*>2</);
  assert.match(groupBadge([row('a', 'waiting')]), /1 analysis needs your answer/);
  assert.equal(groupBadge([row('c', 'running')], true), '');           // open: the rows show their own lights
  assert.match(groupBadge([row('c', 'running')], false), /sl-running/);  // closed: the work inside still shows
});
