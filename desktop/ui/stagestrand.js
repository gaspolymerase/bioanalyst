// The stage strand (DESIGN-SYSTEM-2 "Layout"): the header's stage navigation and the one memorable element.
// The five stages are a real sequence, so they are numbered and connected by two thin chains (--strand and
// --strand-soft) that stay zipped for stages not yet done and part as stages complete, like DNA opened by the enzyme
// in the app icon. A small navy enzyme mark sits on the stage on screen. Otherwise it is thin and quiet: each stage
// says its state (done, needs attention, running, needs a re-run) in words on hover and to screen readers.
//
//   renderStrand(nav, stages)   stages: [{ key, label, href, complete, current, state, isNew }]
//     state: 'attn' | 'stale' | 'live' | '' (complete or not is separate: a done stage can still need attention)
//
// Real links in an ordered list; the current one carries aria-current="step"; the focus ring is the global one.

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

// the enzyme: a soft blob of seven lobes, like the protein in the icon (centred on 12,12 in a 24 x 24 box)
export const ENZYME_PATH = (() => {
  const pts = [], n = 84;
  for (let i = 0; i < n; i++) {
    const t = (i / n) * Math.PI * 2;
    const r = 9.6 * (1 + 0.075 * Math.cos(7 * t + 0.4) + 0.03 * Math.cos(3 * t + 1.1));
    pts.push(`${(12 + r * Math.cos(t)).toFixed(2)} ${(12 + r * Math.sin(t)).toFixed(2)}`);
  }
  return `M${pts.join(' L')}Z`;
})();

const STATE_WORDS = { attn: 'needs your attention', stale: 'needs a re-run', live: 'running now' };
function words(s) {
  const parts = [];
  if (s.state === 'live') parts.push(STATE_WORDS.live);
  else parts.push(s.complete ? 'done' : 'not done yet');
  if (s.state === 'attn' || s.state === 'stale') parts.push(STATE_WORDS[s.state]);
  if (s.isNew) parts.push('changed by the last edit');
  return parts.join(', ');
}

// the chain between two stages: parted (both done), the fork where parted meets zipped, or zipped (not done yet)
function chain(kind) {
  if (kind === 'parted') {
    return `<svg class="sg-chain parted" aria-hidden="true" focusable="false" preserveAspectRatio="none" viewBox="0 0 100 16">
      <line class="c1" x1="0" x2="100" y1="2.5" y2="2.5" vector-effect="non-scaling-stroke"/>
      <line class="c2" x1="0" x2="100" y1="13.5" y2="13.5" vector-effect="non-scaling-stroke"/></svg>`;
  }
  if (kind === 'fork') {
    return `<svg class="sg-chain fork" aria-hidden="true" focusable="false" preserveAspectRatio="none" viewBox="0 0 100 16">
      <path class="c1" d="M0 2.5 C 45 2.5, 55 8, 100 8" vector-effect="non-scaling-stroke"/>
      <path class="c2" d="M0 13.5 C 45 13.5, 55 8, 100 8" vector-effect="non-scaling-stroke"/></svg>`;
  }
  return '<svg class="sg-chain zipped" aria-hidden="true" focusable="false"><rect class="zip" width="100%" height="16"/></svg>';
}

export function renderStrand(nav, stages) {
  if (!nav) return;
  const lastDone = stages.reduce((k, s, i) => (s.complete && (k === i - 1) ? i : k), -1);   // the contiguous done run
  const items = stages.map((s, i) => {
    const kind = i === 0 ? null : i <= lastDone ? 'parted' : i === lastDone + 1 ? 'fork' : 'zipped';
    const w = words(s);
    const node = s.current
      ? `<svg class="sg-mark" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="${ENZYME_PATH}"/><text x="12" y="12.2" dominant-baseline="central" text-anchor="middle">${i + 1}</text></svg>`
      : `<span class="sg-num" aria-hidden="true">${i + 1}</span>`;
    const flag = s.state === 'attn' || s.state === 'stale' ? '<span class="sg-flag" aria-hidden="true"></span>' : '';
    return `<li class="sg-item ${s.complete ? 'complete' : ''} ${s.current ? 'current' : ''} ${s.state ? `is-${s.state}` : ''}" data-stage="${esc(s.key)}">
      ${kind ? chain(kind) : ''}
      <a href="${esc(s.href)}" data-stage="${esc(s.key)}" ${s.current ? 'aria-current="step"' : ''} title="${esc(s.label)}: ${esc(w)}">
        <span class="sg-node">${node}${flag}</span><span class="sg-label">${esc(s.label)}</span>${s.isNew ? '<span class="sg-new" aria-hidden="true">New</span>' : ''}
        <span class="sr-only">, stage ${i + 1} of ${stages.length}, ${esc(w)}</span></a></li>`;
  }).join('');
  nav.innerHTML = `<svg class="sg-defs" width="0" height="0" aria-hidden="true" focusable="false"><defs>
      <pattern id="sg-zip" width="20" height="16" patternUnits="userSpaceOnUse">
        <path class="c2" d="M0 5 C 5 5, 5 11, 10 11 S 15 5, 20 5"/><path class="c1" d="M0 11 C 5 11, 5 5, 10 5 S 15 11, 20 11"/></pattern></defs></svg>
    <ol class="sg-list">${items}</ol>`;
}
