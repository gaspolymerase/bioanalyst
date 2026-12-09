// Status lights: what is running, what needs the scientist, what just finished (DESIGN-SYSTEM-2 colours).
//
//   running   a filled --strand dot that breathes (opacity, scale, a soft halo; 2.4 s)
//   queued    a hollow --strand ring, breathing slower (3.6 s)
//   input     an amber --sig-warn dot inside a ring (a bullseye); the ring ripples out every 2 s
//   done      a small --sig-ok check: finished, not yet opened (remembered per run, i.e. per version)
//   error     a filled --sig-block square; stopped: a hollow one
//   nothing   finished and seen
//
// Shapes differ as well as colours, so the marks hold without colour and without motion (prefers-reduced-motion stops
// the animation, never the shape). Every animated light shares one clock (the document timeline), so a sidebar that is
// redrawn every two seconds keeps breathing smoothly instead of restarting.
//
// The functions that decide (lightOf, rowLight, snapshot, diffSnapshots, seenStore, titleFor, alertText) touch no DOM,
// so tests/js/status_lights.test.mjs runs them under node. attention.js turns the transitions into alerts.

export const LIGHTS = {
  running: { word: 'Working', periodMs: 2400 },
  queued: { word: 'Queued', periodMs: 3600 },
  input: { word: 'Needs your answer', periodMs: 2000 },
  done: { word: 'Finished', periodMs: 0 },
  error: { word: 'Stopped with an error', periodMs: 0 },
  stopped: { word: 'Stopped before it finished', periodMs: 0 },
};
const LIVE = new Set(['running', 'queued', 'waiting']);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

// ------------------------------------------------------------------ the mapping (no DOM)
// a run payload (GET /api/runs/{id}, a row of /api/runs, a project's latest run) -> its status word key; a run at a
// review card, a decide card or an ask_user question needs the scientist even though its thread is still "running"
export function statusKey(r) {
  if (!r) return 'stopped';
  if (r.status === 'waiting') return 'waiting';
  const live = r.status === 'running' || r.status === 'queued';
  if (r.waiting_for_answer || r.needs || (live && (r.question || r.review))) return 'waiting';
  return r.status || 'stopped';
}

// a status key -> the light it shows when the scientist looks at it (lists, the run header): no "unseen" here
export function lightOf(status) {
  return { running: 'running', queued: 'queued', waiting: 'input', finished: 'done', error: 'error', stopped: 'stopped' }[status] || '';
}

// a row of /api/tree -> the sidebar's light: a finished run shows its check only until it is opened
export function rowLight(a, { seen = null, viewing = false } = {}) {
  if (!a || !a.status) return '';
  if (a.status === 'finished') return !viewing && seen && !seen.isSeen(a.latest, a.changed) ? 'done' : '';
  if (a.status === 'open') return '';                       // built by hand, in progress: nothing is working or waiting
  if (a.status === 'stopped' || a.status === 'error') {
    // like a finished run's check, a stop or an error shows until the run is opened (older ones never light up):
    // otherwise every run the scientist stopped on purpose would carry a red mark for good
    const k = a.status === 'error' || a.error ? 'error' : 'stopped';
    return !viewing && seen && !seen.isSeen(a.latest, a.changed) ? k : '';
  }
  return lightOf(a.status);
}

export function treeRows(tree) {
  if (!tree) return [];
  return [...(tree.inbox || []), ...(tree.projects || []).flatMap((p) => p.analyses || [])];
}
export const needsCount = (tree) => treeRows(tree).filter((a) => a.status === 'waiting').length;
export const titleFor = (n, base = 'BioManager Analyst') => (n > 0 ? `(${n}) ${base}` : base);

// "Check the cell-type labels" -> "check the cell-type labels"; "CD3 cut" stays as it is
const lcFirst = (s) => (/^[A-Z][a-z]/.test(s) ? s[0].toLowerCase() + s.slice(1) : s);
const clip = (s, n) => { s = String(s || '').replace(/\s+/g, ' ').trim(); return s.length > n ? `${s.slice(0, n - 1).trimEnd()}…` : s; };

// what a waiting run asks for, in a few words
export function needsWhat(needs) {
  if (!needs) return 'it is waiting for you';
  const t = clip(needs.title, 110);
  if (needs.kind === 'question') return t || 'it has a question';
  if (needs.kind === 'decide') return t ? `decide ${lcFirst(t)}` : 'decide a step';
  return t ? lcFirst(t) : 'check the analysis';
}

// a run's error in plain words: the last line of a traceback, without the exception's class name
export function plainError(e) {
  const raw = String(e || '').trim();
  if (!raw) return 'it stopped unexpectedly';
  if (/connection refused|connecterror|apiconnectionerror|connection error|failed to establish|nodename nor servname|name or service not known/i.test(raw)) return 'could not reach the model server';
  if (/timed out|timeout/i.test(raw)) return 'the model server took too long to answer';
  if (/context length|maximum context|too many tokens|context window/i.test(raw)) return 'the conversation grew longer than the model can read';
  const lines = raw.split('\n').map((x) => x.trim()).filter(Boolean);
  const last = lines[lines.length - 1].replace(/^[\w.]*(?:Error|Exception|Exit|Interrupt)\w*:\s*/, '');
  return clip(last || lines[lines.length - 1], 150);
}

// one alert's words: the toast's sentence, and a system notification's title and body
export function alertText(ev) {
  const name = ev.name || 'An analysis';
  if (ev.kind === 'input') {
    const what = needsWhat(ev.needs);
    return { lead: name, rest: ` needs your answer: ${what}`, title: name, body: `Needs your answer: ${what}` };
  }
  if (ev.kind === 'finished') return { lead: name, rest: ' finished', title: name, body: 'Finished. Open it to see the results.' };
  if (ev.kind === 'error') {
    const why = plainError(ev.error);
    return { lead: name, rest: ` stopped with an error: ${why}`, title: name, body: `Stopped with an error: ${why}` };
  }
  return { lead: name, rest: ' stopped before it finished', title: name, body: 'Stopped before it finished.' };
}

// ------------------------------------------------------------------ transitions (no DOM)
const needsSig = (n) => (n ? `${n.kind}:${n.id || n.title || ''}` : '');

// the tree as {analysis key: what the alerts compare}, stamped with when it was read
export function snapshot(tree, now = Date.now() / 1000) {
  const rows = {};
  for (const a of treeRows(tree)) {
    rows[a.key] = { key: a.key, name: a.name, latest: a.latest, runs: a.runs || [], status: a.status || '',
      needs: a.needs || null, error: a.error || null, changed: a.changed || null };
  }
  return { t: now, rows };
}

// what changed since the last look, as alert events with stable ids (the same event never alerts twice). The first
// look (no previous snapshot) alerts nothing: what is waiting already shows in the lights and the title.
export function diffSnapshots(prev, next) {
  if (!prev || !next) return [];
  const out = [];
  for (const b of Object.values(next.rows)) {
    const a = prev.rows[b.key];
    const sameRun = !!a && a.latest === b.latest;
    const was = sameRun ? a.status : '';                    // a new version, or a new analysis, starts from nothing
    // a run that appeared already finished counts only if it finished since the last look (a scanned folder's old
    // analyses are not news)
    const recent = sameRun || (b.changed && b.changed >= prev.t - 5);
    const ev = (kind, sig = '') => ({ kind, id: `${b.latest}|${kind}${sig ? `|${sig}` : ''}`, key: b.key, latest: b.latest,
      runs: b.runs, name: b.name, needs: b.needs, error: b.error });
    if (b.status === 'waiting') {
      if (was !== 'waiting' || needsSig(a && a.needs) !== needsSig(b.needs)) out.push(ev('input', needsSig(b.needs)));
    } else if (b.status === 'finished') {
      if (LIVE.has(was) || (!sameRun && recent)) out.push(ev('finished'));
    } else if (b.status === 'error' || (b.status === 'stopped' && b.error)) {
      if (LIVE.has(was) || (!sameRun && recent)) out.push(ev('error'));
    } else if (b.status === 'stopped') {
      if (LIVE.has(was)) out.push(ev('stopped'));
    }
  }
  return out;
}

// alerts not given yet; `given` is a Set of ids, updated in place
export function freshEvents(events, given) {
  const out = [];
  for (const e of events) if (!given.has(e.id)) { given.add(e.id); out.push(e); }
  return out;
}

// ------------------------------------------------------------------ "seen", per run (each version is its own run)
// A finished run is "just finished, not yet opened" when it finished after BenchAnalyst first showed these lights
// (`since`, kept with the seen list) and has not been opened since. Without storage (a private window) the list lives
// in memory, and `since` is the moment the page loaded.
const SEEN_KEY = 'ba.status.seen.v1';
const SEEN_MAX = 3000;
export function seenStore(storage = null, now = () => Date.now() / 1000) {
  let st = null;
  try { st = storage ? JSON.parse(storage.getItem(SEEN_KEY) || 'null') : null; } catch { st = null; }
  if (!st || typeof st.since !== 'number' || typeof st.runs !== 'object' || !st.runs) st = { since: now(), runs: {} };
  const write = () => { try { if (storage) storage.setItem(SEEN_KEY, JSON.stringify(st)); } catch { /* full or blocked */ } };
  write();
  return {
    get since() { return st.since; },
    isSeen(id, changed) {
      if (!id || st.runs[id]) return true;
      return !(typeof changed === 'number' && changed > st.since);
    },
    mark(id) {
      if (!id || st.runs[id]) return false;
      st.runs[id] = Math.round(now());
      const ids = Object.keys(st.runs);
      if (ids.length > SEEN_MAX) for (const k of ids.sort((x, y) => st.runs[x] - st.runs[y]).slice(0, ids.length - SEEN_MAX)) delete st.runs[k];
      write();
      return true;
    },
  };
}
let SEEN = null;
function localStore() { try { return typeof localStorage !== 'undefined' ? localStorage : null; } catch { return null; } }
export function seen() { return (SEEN ||= seenStore(localStore())); }
export function markSeen(id) { return seen().mark(id); }

// ------------------------------------------------------------------ markup
const CHECK = '<svg viewBox="0 0 12 12" width="12" height="12" aria-hidden="true" focusable="false"><path d="M2.6 6.3 5 8.6 9.4 3.6"/></svg>';
const last = new Map();      // analysis key -> the light it showed last: a change fades the new light in, once

// one light. `title` is the hover text (the aria-label is the light's word); `decorative` hides it from screen
// readers when a word next to it already says the status; `key` lets a change of state animate in.
export function lightHtml(kind, { title = '', decorative = false, key = null } = {}) {
  const L = LIGHTS[kind];
  let enter = false;
  if (key != null) {
    const before = last.get(key);
    last.set(key, L ? kind : '');
    enter = !!L && before !== undefined && before !== kind;
  }
  if (!L) return '';
  const a11y = decorative ? 'aria-hidden="true"' : `role="img" aria-label="${esc(L.word)}"`;
  return `<span class="sl sl-${kind}${enter ? ' sl-enter' : ''}" ${a11y} title="${esc(title || L.word)}">${kind === 'done' ? CHECK : ''}</span>`;
}

function rowTitle(a, k) {
  if (k === 'input') return `Needs your answer: ${needsWhat(a.needs)}`;
  if (k === 'error') return `Stopped with an error: ${plainError(a.error)}`;
  if (k === 'done') return 'Finished, not opened yet';
  return LIGHTS[k] ? LIGHTS[k].word : '';
}

// the sidebar row's light; `on` = the scientist has this analysis open, which marks its newest run as seen
export function statusLight(a, on = false) {
  const store = seen();
  if (on && a && a.status === 'finished') store.mark(a.latest);
  const k = rowLight(a, { seen: store, viewing: on });
  return lightHtml(k, { key: a && a.key, title: rowTitle(a || {}, k) });
}

// a group header (the Inbox, a project): how many of its analyses need an answer; a closed group with nothing waiting
// shows the breathing light of the work inside it
export function groupBadge(list, open = true) {
  const n = (list || []).filter((a) => a.status === 'waiting').length;
  if (n) {
    const words = `${n} ${n === 1 ? 'analysis needs' : 'analyses need'} your answer`;
    return `<span class="sl-count" role="img" aria-label="${esc(words)}" title="${esc(words)}">${n}</span>`;
  }
  if (open) return '';
  const k = list.some((a) => a.status === 'running') ? 'running' : list.some((a) => a.status === 'queued') ? 'queued' : '';
  return k ? lightHtml(k, { title: `${LIGHTS[k].word} inside` }) : '';
}

// the status word with its light (the run header's status line, the project and experiment lists)
export function statusChip(s, word) {
  return `<span class="st st-${esc(s)}">${lightHtml(lightOf(s), { decorative: true })}${esc(word || '')}</span>`;
}

// the run header: a light after the title while the run works, waits or stopped (nothing once finished); opening a
// finished run marks it seen
export function paintRunLight(h1, d) {
  if (!h1 || !d) return;
  const s = statusKey(d);
  if (s === 'finished') markSeen(d.id);
  h1.querySelectorAll(':scope > .sl').forEach((x) => x.remove());
  const err = d.error || (/^error/.test((d.meta && d.meta.reason) || '') ? d.meta.reason.replace(/^error:?\s*/, '') : '');
  const k = s === 'finished' || s === 'open' ? '' : s === 'stopped' && err ? 'error' : lightOf(s);
  if (!k) return;
  const title = k === 'input' ? `Needs your answer: ${needsWhat(d.review ? { kind: d.review.kind, title: d.review.title }
    : d.question ? { kind: 'question', title: d.question.question } : null)}` : k === 'error' ? `Stopped with an error: ${plainError(err)}` : '';
  h1.insertAdjacentHTML('beforeend', lightHtml(k, { key: `run:${d.id}`, title }));
}

// ------------------------------------------------------------------ one clock for every light
// A CSS animation starts when its element appears, so a redrawn row would restart its breath. Each animated light is put
// on the document timeline's phase instead: all lights breathe together, and a redraw changes nothing on screen. The
// animation's start time is set exactly (Web Animations); a negative delay does nearly the same where that is missing.
// (The delay goes through the CSSOM: the CSP allows no style attributes.)
const PULSES = new Set(['sl-breathe', 'sl-breathe-ring', 'sl-attn']);
export function syncPhase(root) {
  if (!root || !root.querySelectorAll || typeof performance === 'undefined') return;
  const now = performance.now();
  const els = root.matches && root.matches('.sl') ? [root] : [];
  for (const el of [...els, ...root.querySelectorAll('.sl')]) {
    const k = Object.keys(LIGHTS).find((x) => el.classList.contains(`sl-${x}`));
    const p = k && LIGHTS[k].periodMs;
    if (!p) continue;
    el.style.setProperty('--sl-phase', `${-(now % p).toFixed(0)}ms`);
    if (typeof el.getAnimations !== 'function') continue;
    try {
      // active time = timeline time - start - delay: a start of -delay makes the active time the timeline's own
      for (const a of el.getAnimations({ subtree: true })) {
        if (PULSES.has(a.animationName)) a.startTime = -(a.effect.getTiming().delay || 0);
      }
    } catch { /* the delay alone */ }
  }
}

if (typeof document !== 'undefined' && typeof MutationObserver !== 'undefined') {
  if (!document.querySelector('link[href="status.css"]')) {        // the lights' and alerts' styles, beside app.css
    const l = document.createElement('link');
    l.rel = 'stylesheet'; l.href = 'status.css';
    document.head.appendChild(l);
  }
  new MutationObserver((ms) => { for (const m of ms) for (const n of m.addedNodes) if (n.nodeType === 1) syncPhase(n); })
    .observe(document.documentElement, { childList: true, subtree: true });
}
