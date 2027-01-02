// The page toolbar (desktop/ui/lib/toolbar.js, P2.5), under node: the title escaped, the actions as plain buttons,
// at most one primary and it comes last. Run by tests/test_status_lights.py (or: node --test tests/js/toolbar.test.mjs).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { pageHead } from '../../desktop/ui/lib/toolbar.js';

const count = (html, re) => (html.match(re) || []).length;

test('a title alone is the heading, escaped, with no action row', () => {
  const h = pageHead({ title: 'Lab <b>A</b>' });
  assert.match(h, /<h1>Lab &lt;b&gt;A&lt;\/b&gt;<\/h1>/);
  assert.doesNotMatch(h, /ptb-acts/);
  assert.match(h, /class="page-head ptb"/);
});

test('actions are plain buttons; the one primary is last', () => {
  const h = pageHead({ title: 'P', actions: [{ label: 'Scan again', act: 'proj-scan' }, { label: 'Open', href: '#/x' }],
    primary: { label: 'Analyze all new (3)', act: 'proj-analyze' } });
  assert.equal(count(h, /class="btn primary"/g), 1);
  assert.equal(count(h, /class="btn"/g), 2);
  assert.ok(h.indexOf('proj-analyze') > h.indexOf('proj-scan') && h.indexOf('proj-analyze') > h.indexOf('#/x'));
  assert.match(h, /<a class="btn" href="#\/x">Open<\/a>/);
});

test('a disabled action is a disabled button even with a link', () => {
  const h = pageHead({ title: 'P', primary: { label: 'Go', href: '#/go', disabled: true } });
  assert.match(h, /<button type="button" class="btn primary" disabled>Go<\/button>/);
});

test('the line under the title, the way back and the kicker', () => {
  const h = pageHead({ title: 'T', kicker: 'Reproduce a paper', back: { href: '#/public', label: 'Public data' }, sub: '<span class="mono">/x</span>' });
  assert.match(h, /<a class="ptb-back" href="#\/public">/);
  assert.match(h, /<div class="ptb-kicker">Reproduce a paper<\/div>/);
  assert.match(h, /<div class="page-meta ptb-sub"><span class="mono">\/x<\/span><\/div>/);
});
