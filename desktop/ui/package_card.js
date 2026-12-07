// The approval card of an extra Python package (tools_packages.py, review kind "package"): the agent asks to add a
// package from PyPI for a custom step. The card shows the name, the exact version, the agent's reason, the PyPI page,
// the licence and summary (when PyPI answered) and where it goes: BenchAnalyst's extensions environment, for custom
// steps only, never the app's own. Approve installs it and the run continues; Decline: the agent continues without it.
import { icon } from './icons.js';

const ctx = {};
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
export function bindPackageCard(o) { Object.assign(ctx, o); }

export function packageCard(r) {
  const rows = [['Package', `<span class="mono">${esc(r.name)}</span>`], ['Version', `<span class="mono">${esc(r.version)}</span> (exactly this version)`],
    ['Licence', r.license ? esc(r.license) : '<span class="hint">not stated on PyPI</span>'],
    ['On PyPI', `<a href="${esc(r.pypi)}" target="_blank" rel="noopener">${esc(r.pypi)} ${icon('external-link', 12)}</a>`],
    ...(r.summary ? [['What it is', esc(r.summary)]] : []), ...(r.requires_python ? [['Python', esc(r.requires_python)]] : []),
    ['Goes into', esc(r.where || 'the extensions environment, for custom steps only')]];
  return `<div class="question review pkg-review" role="alert" data-rid="${esc(r.id)}">
    <div class="who">${esc(r.title)}: the agent is waiting for you</div>
    <p class="pkg-reason"><b>Why:</b> ${esc(r.reason || 'no reason given')}</p>
    <dl class="pkg-facts">${rows.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join('')}</dl>
    ${r.pypi_error ? `<p class="pkg-warn">${icon('circle-alert', 14)}<span>${esc(r.pypi_error)}</span></p>` : ''}
    <p class="hint">${esc(r.help || '')}</p>
    <div class="cs-actions"><button type="button" class="btn primary" data-pkg-act="approve">${icon('check', 14)} Approve and install</button>
      <button type="button" class="btn" data-pkg-act="reject">${icon('x', 14)} Decline</button></div></div>`;
}

document.addEventListener('click', async (e) => {
  const t = e.target.closest && e.target.closest('[data-pkg-act]');
  if (!t || !ctx.api) return;
  const card = t.closest('.pkg-review');
  const decision = t.dataset.pkgAct;
  card.querySelectorAll('[data-pkg-act]').forEach((b) => { b.disabled = true; });
  try {
    await ctx.api(`/api/runs/${encodeURIComponent(ctx.runId())}/review`, { method: 'POST', json: { decision, comment: '' } });
    ctx.toast(decision === 'approve' ? 'Approved: the package is installed into the extensions environment and the agent continues.' : 'Declined: the agent continues without it.');
    const host = card.parentElement;
    if (host) { host.innerHTML = ''; host.dataset.rid = ''; }
    setTimeout(() => ctx.reload(ctx.runId()), 300);
  } catch (err) {
    card.querySelectorAll('[data-pkg-act]').forEach((b) => { b.disabled = false; });
    ctx.toast(String(err.message || err), true);
  }
});
