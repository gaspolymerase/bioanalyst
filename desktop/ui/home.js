// Home: what needs doing, as BioManager's Home ("Needs a look", the daily brief). The app opens here instead of on the
// newest analysis, so the analyses that wait for the scientist (a gate to check, a question, a label sheet) are seen
// in one place, the oldest first, each one click from the card that waits.
//
//   renderHome(ctx)   ctx: { state, main, api, analysisHref, statusLight, relTime, assayIcon, appName, desktop }
//
// Everything comes from GET /api/tree (already read for the sidebar) and the conflicts the shell has loaded; nothing
// here asks the backend for more, so Home draws at once.
import { esc } from './lib/dom.js';
import { icon } from './icons.js';

function greeting(d = new Date()) {
  const h = d.getHours();
  return h < 5 ? 'Good evening' : h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening';
}

// every analysis of every project and of the Inbox, each with its project's name
export function allAnalyses(tree) {
  if (!tree) return [];
  const out = [];
  for (const p of tree.projects || []) for (const a of p.analyses || []) out.push({ ...a, project: p.name, projectId: p.id });
  for (const a of tree.inbox || []) out.push({ ...a, project: 'Inbox', projectId: null });
  return out;
}

// what the analyses are doing, for Home's cards and the sidebar's Home count
export function sortAnalyses(list) {
  const waiting = list.filter((a) => a.status === 'waiting' || a.needs).sort((a, b) => (a.changed || a.updated || 0) - (b.changed || b.updated || 0));
  const running = list.filter((a) => ['running', 'queued'].includes(a.status) && !a.needs);
  const failed = list.filter((a) => a.status === 'error' || a.error);
  const finished = list.filter((a) => a.status === 'finished').sort((a, b) => (b.updated || 0) - (a.updated || 0));
  const fresh = list.filter((a) => !a.status && !a.latest).sort((a, b) => (b.updated || 0) - (a.updated || 0));
  return { waiting, running, failed, finished, fresh };
}

function row(ctx, a, detail, action) {
  return `<li><a class="hm-row" href="${ctx.analysisHref(a)}">
    <span class="hm-ic">${icon(ctx.assayIcon(a.assay), 16)}</span>
    <span class="hm-txt"><span class="hm-name">${esc(a.name)}</span><span class="hm-sub">${esc(detail)}</span></span>
    ${ctx.statusLight(a)}<span class="hm-time">${esc(ctx.relTime(a.changed || a.updated))}</span>
    ${action ? `<span class="hm-go">${esc(action)}</span>` : ''}</a></li>`;
}

function card({ title, count, body, link, cls = '' }) {
  return `<section class="hm-card ${cls}"><header class="hm-head"><h2>${esc(title)}${count != null ? ` <span class="hm-count">${count}</span>` : ''}</h2>
    ${link ? `<a href="${link.href}">${esc(link.label)}</a>` : ''}</header>${body}</section>`;
}

const empty = (words) => `<p class="hm-empty">${esc(words)}</p>`;

export function renderHome(ctx) {
  const { state } = ctx;
  const list = allAnalyses(state.tree);
  const S = sortAnalyses(list);
  const projects = (state.tree && state.tree.projects) || [];
  const conflicts = state.conflicts ? state.conflicts.length : 0;
  const now = new Date();
  const date = now.toLocaleDateString([], { weekday: 'long', day: 'numeric', month: 'long' });

  const needs = S.waiting.length + S.failed.length;
  const waitingBody = needs
    ? `<ul class="hm-list">${S.waiting.slice(0, 8).map((a) => row(ctx, a, `${(a.needs && a.needs.title) || 'Waiting for your answer'} · ${a.project}`, 'Open')).join('')}
        ${S.failed.slice(0, 4).map((a) => row(ctx, a, `Stopped with an error · ${a.project}`, 'See why')).join('')}</ul>
        ${needs > 12 ? `<p class="hm-more">and ${needs - 12} more</p>` : ''}`
    : empty('Nothing waits for you. Analyses that need an answer, a check or a label sheet appear here.');

  const runningBody = S.running.length
    ? `<ul class="hm-list">${S.running.slice(0, 6).map((a) => row(ctx, a, `${a.status === 'queued' ? 'Queued' : 'Working'} · ${a.project}`)).join('')}</ul>`
    : empty('Nothing is running.');

  const doneBody = S.finished.length
    ? `<ul class="hm-list">${S.finished.slice(0, 6).map((a) => row(ctx, a, `${a.n_versions > 1 ? `Version ${a.n_versions} · ` : ''}${a.project}`)).join('')}</ul>`
    : empty('Finished analyses appear here, the newest first.');

  const freshBody = S.fresh.length
    ? `<ul class="hm-list">${S.fresh.slice(0, 6).map((a) => row(ctx, a, `Not analysed yet · ${a.project}`, 'Start')).join('')}</ul>`
    : '';

  const projBody = `<div class="hm-projects">${projects.map((p) => {
    const n = (p.analyses || []).length, w = (p.analyses || []).filter((a) => a.status === 'waiting' || a.needs).length;
    return `<a class="hm-proj" href="#/project/${encodeURIComponent(p.id)}"><span class="hm-proj-ic">${icon(p.missing ? 'hard-drive' : 'folder', 18)}</span>
      <span class="hm-txt"><span class="hm-name">${esc(p.name)}</span><span class="hm-sub">${n} experiment${n === 1 ? '' : 's'}${w ? ` · <b>${w} need${w === 1 ? 's' : ''} you</b>` : ''}</span></span></a>`;
  }).join('')}<a class="hm-proj add" href="#/projects"><span class="hm-proj-ic">${icon('folder-plus', 18)}</span>
      <span class="hm-txt"><span class="hm-name">Add a project folder</span><span class="hm-sub">On this computer, a lab server or a cloud folder</span></span></a></div>`;

  // the page scrolls under the floating AI window (the shell mounts it in #composer-wrap: questions across the lab)
  ctx.main().innerHTML = `<div class="xpage" id="home-shell"><div class="xscroll"><div class="page home">
    <header class="hm-hero">
      <div><div class="hm-date">${esc(date)}</div><h1>${esc(greeting(now))}</h1>
        <p class="hm-lede">${needs ? `${needs} analys${needs === 1 ? 'is needs' : 'es need'} you` : 'Nothing needs you'}${S.running.length ? `, ${S.running.length} running` : ''}.
          Drop data files anywhere in the window to start an analysis.</p></div>
      <div class="hm-actions"><button type="button" class="btn" data-home="ask">${icon('message-square', 15)}Ask across the lab</button>
        <a class="btn primary" href="#/new">${icon('plus', 15)}New analysis</a></div>
    </header>
    ${conflicts ? `<a class="hm-banner" href="#/conflicts">${icon('git-compare-arrows', 16)}<span><b>${conflicts} result${conflicts === 1 ? '' : 's'} disagree</b> across experiments in the lab's knowledge base.</span><span class="hm-go">Look</span></a>` : ''}
    <div class="hm-grid">
      ${card({ title: 'Needs you', count: needs || null, body: waitingBody, cls: 'wide needs' })}
      ${card({ title: 'Running', count: S.running.length || null, body: runningBody })}
      ${card({ title: 'Recently finished', body: doneBody })}
      ${freshBody ? card({ title: 'Ready to analyse', count: S.fresh.length, body: freshBody }) : ''}
      ${card({ title: 'Projects', body: projBody, link: { href: '#/projects', label: 'All' }, cls: 'wide' })}
    </div></div></div><div class="composer-wrap" id="composer-wrap"></div></div>`;
  if (ctx.afterRender) ctx.afterRender();
  ctx.main().querySelector('[data-home="ask"]')?.addEventListener('click', () => {
    const wrap = document.getElementById('composer-wrap');
    if (wrap) wrap.classList.remove('quiet');
    document.getElementById('composer-text')?.focus();
  });
}

// the count beside Home in the sidebar
export function needsCount(tree) {
  const S = sortAnalyses(allAnalyses(tree));
  return S.waiting.length + S.failed.length;
}
