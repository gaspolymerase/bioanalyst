// The page toolbar, as BioManager's pages have it (its base.html "toolbar"): the title, a line under it, the page's
// actions on the right, and at most one primary action: the one thing the page is for (P2.5). Every list and tool page
// draws its top with it; the analysis page and the experiment page keep their workspace headers (the stage strand,
// the tabs), which hold no primary action.
//
//   pageHead({ title, kicker, sub, back, icon, tools, actions, primary })
//     title    the page's name (text)
//     kicker   a word above the title, e.g. "Reproduce a paper" (text)
//     sub      the line under the title: HTML the caller has escaped (chips, a path, a link)
//     back     { href, label }: a way back, above the title
//     icon     an icon name shown before the title
//     tools    HTML at the start of the actions (a switch, a status chip)
//     actions  [action]: the page's other actions, as plain buttons
//     primary  action: the one primary button, last on the right
//   action: { label, icon?, href?, act? (data-act), id?, disabled?, title?, attrs? (escaped HTML attributes) }
import { esc } from './dom.js';
import { icon as svg } from '../icons.js';

function button(a, primary) {
  if (!a) return '';
  const cls = `btn${primary ? ' primary' : ''}`;
  const inner = `${a.icon ? svg(a.icon, 15) : ''}${esc(a.label)}`;
  const common = `${a.id ? ` id="${esc(a.id)}"` : ''}${a.title ? ` title="${esc(a.title)}"` : ''}${a.attrs ? ` ${a.attrs}` : ''}`;
  if (a.href && !a.disabled) return `<a class="${cls}" href="${esc(a.href)}"${common}>${inner}</a>`;
  return `<button type="button" class="${cls}"${a.act ? ` data-act="${esc(a.act)}"` : ''}${a.disabled ? ' disabled' : ''}${common}>${inner}</button>`;
}

export function pageHead(o) {
  const acts = `${o.tools || ''}${(o.actions || []).map((a) => button(a, false)).join('')}${button(o.primary, true)}`;
  return `<header class="page-head ptb">
    <div class="ptb-text">${o.back ? `<a class="ptb-back" href="${esc(o.back.href)}">${svg('chevron-left', 14)}${esc(o.back.label)}</a>` : ''}
      ${o.kicker ? `<div class="ptb-kicker">${esc(o.kicker)}</div>` : ''}
      <h1>${o.icon ? svg(o.icon, 22) : ''}${esc(o.title)}</h1>
      ${o.sub ? `<div class="page-meta ptb-sub">${o.sub}</div>` : ''}</div>
    ${acts ? `<div class="ptb-acts">${acts}</div>` : ''}</header>`;
}
