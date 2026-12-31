// The sheet that shows where dropped files would go, before anything is copied (organize.py; POST /api/organize/*).
//
//   openOrganize(ctx, { paths, project, experiment }) -> Promise<{ done: 'organized', experiments } | { done: 'in-place',
//       experiment } | { done: 'as-is' } | null>
//
// One row per experiment the files go to: what they are, where (a folder already there, or a new one named as the
// project's folders are), and why; the files under it, each can be left out. The scientist chooses Copy (the
// default: the originals stay) or Move, or "Analyse where they are" to leave the files alone. After it is done a
// toast offers Undo, which removes the copies (or moves the files back).
import { esc } from './lib/dom.js';
import { icon } from './icons.js';
import { toast } from './lib/toast.js';

const fmtSize = (n) => (n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(0)} KB` : n < 1073741824 ? `${(n / 1048576).toFixed(1)} MB` : `${(n / 1073741824).toFixed(2)} GB`);
const base = (p) => String(p).split(/[\\/]/).filter(Boolean).pop() || p;

function relTo(root, p) {
  const r = String(root).replace(/[\\/]+$/, '');
  return String(p).startsWith(r) ? String(p).slice(r.length + 1) : String(p);
}

function sheetHtml(P, mode) {
  const root = P.root;
  const groups = P.groups.map((g, gi) => {
    const files = g.files.map((i) => {
      const f = P.files[i];
      const st = f.status === 'same' ? '<span class="org-tag">already there</span>' : f.status === 'renamed' ? '<span class="org-tag warn">renamed</span>' : '';
      return `<li><label><input type="checkbox" data-org-file="${i}" ${f.status === 'same' ? 'disabled' : 'checked'}>
        <span class="org-fname" title="${esc(f.src)}">${esc(base(f.src))}</span>${st}
        <span class="org-fdst" title="${esc(f.dst)}">${esc(relTo(g.dest, f.dst))}</span><span class="org-fsize">${fmtSize(f.size)}</span></label></li>`;
    }).join('');
    const isNew = g.match.kind === 'new';
    return `<section class="org-group">
      <div class="org-ghead"><span class="org-gic">${icon(isNew ? 'folder-plus' : 'folder', 18)}</span>
        <div class="org-gtxt"><b>${esc(relTo(root.path, g.dest))}</b>
          <span>${g.files.length} file${g.files.length === 1 ? '' : 's'} · ${esc(g.label)} · ${isNew ? 'a new experiment' : 'an experiment already there'}</span>
          <span class="org-why">${esc(g.why)}</span></div></div>
      <details ${P.groups.length === 1 && g.files.length <= 8 ? 'open' : ''}><summary>${icon('chevron-right', 14)}The files</summary><ul class="org-files">${files}</ul></details>
    </section>`;
  }).join('');
  return `<form method="dialog" class="org-form">
    <header class="org-head"><h2>Put these files in place</h2>
      <p>Into <b>${esc(root.label || base(root.path))}</b> <span class="org-path">${esc(root.path)}</span>. Nothing is copied until you say so, and nothing is overwritten.</p></header>
    <div class="org-body">${groups}${(P.notes || []).map((n) => `<p class="org-note">${esc(n)}</p>`).join('')}</div>
    <footer class="org-foot">
      <div class="seg org-mode" role="radiogroup" aria-label="Copy or move">
        <button type="button" role="radio" data-org-mode="copy" aria-checked="${mode === 'copy'}" class="${mode === 'copy' ? 'on' : ''}">Copy</button>
        <button type="button" role="radio" data-org-mode="move" aria-checked="${mode === 'move'}" class="${mode === 'move' ? 'on' : ''}">Move</button></div>
      <span class="org-total">${fmtSize(P.total_bytes || 0)}</span>
      <span class="grow"></span>
      <button type="button" class="btn" data-org="as-is">Analyse where they are</button>
      <button type="button" class="btn" data-org="cancel">Cancel</button>
      <button class="btn primary" data-org="go">${mode === 'move' ? 'Move' : 'Copy'} and open</button>
    </footer></form>`;
}

export async function openOrganize(ctx, { paths, project = null, experiment = null }) {
  let P;
  try {
    P = await ctx.api('/api/organize/plan', { method: 'POST', json: { paths, project, experiment } });
  } catch (e) {
    // no project folder yet (or none chosen): the files can still be analysed where they are
    if (/project/.test(e.message)) return { done: 'as-is', reason: e.message };
    ctx.toast(e.message, true);
    return null;
  }
  if (P.in_place) return { done: 'in-place', experiment: P.in_place.experiment };

  let mode = 'copy';
  const d = document.createElement('dialog');
  d.className = 'org-dialog';
  document.body.append(d);
  const draw = () => { d.innerHTML = sheetHtml(P, mode); };
  draw();
  d.showModal();
  return new Promise((resolve) => {
    let busy = false;
    const finish = (v) => { d.close(); d.remove(); resolve(v); };
    d.addEventListener('cancel', (e) => { e.preventDefault(); if (!busy) finish(null); });
    d.addEventListener('click', async (e) => {
      const m = e.target.closest('[data-org-mode]');
      if (m) { mode = m.dataset.orgMode; const keep = new Set([...d.querySelectorAll('[data-org-file]:not(:checked)')].map((x) => x.dataset.orgFile)); draw(); keep.forEach((i) => { const c = d.querySelector(`[data-org-file="${i}"]`); if (c) c.checked = false; }); return; }
      const b = e.target.closest('[data-org]');
      if (!b || busy) return;
      if (b.dataset.org === 'cancel') { e.preventDefault(); finish(null); return; }
      if (b.dataset.org === 'as-is') { e.preventDefault(); finish({ done: 'as-is' }); return; }
      if (b.dataset.org !== 'go') return;
      e.preventDefault();
      busy = true;
      b.disabled = true; b.textContent = mode === 'move' ? 'Moving…' : 'Copying…';
      const skip = [...d.querySelectorAll('[data-org-file]:not(:checked):not(:disabled)')].map((x) => +x.dataset.orgFile);
      let r;
      try { r = await ctx.api(`/api/organize/${encodeURIComponent(P.id)}/apply`, { method: 'POST', json: { mode, skip } }); }
      catch (err) { busy = false; b.disabled = false; b.textContent = `${mode === 'move' ? 'Move' : 'Copy'} and open`; ctx.toast(err.message, true); return; }
      const BAD = ['failed', 'not_started', 'error'];
      const done = (r.ops || []).filter((o) => !BAD.includes(o.status) && o.status !== 'exists').length;
      const failed = (r.ops || []).filter((o) => BAD.includes(o.status));
      finish({ done: 'organized', experiments: r.experiment_ids || [], dests: r.experiments || [] });
      if (failed.length) { ctx.toast(`${failed.length} file${failed.length === 1 ? '' : 's'} could not be ${mode === 'move' ? 'moved' : 'copied'}: ${failed[0].error || failed[0].status}`, true); }
      toast(`${mode === 'move' ? 'Moved' : 'Copied'} ${done} file${done === 1 ? '' : 's'} into ${r.experiments.length === 1 ? base(r.experiments[0]) : `${r.experiments.length} folders`}.`, {
        action: { label: 'Undo', run: async () => {
          try {
            const u = await ctx.api(`/api/organize/${encodeURIComponent(P.id)}/undo`, { method: 'POST' });
            const kept = (u.ops || []).filter((o) => o.status === 'changed');
            ctx.toast(kept.length ? `Put back, except ${kept.length} file${kept.length === 1 ? '' : 's'} changed since: left in place.` : 'Put back as they were.');
            ctx.reload();
          } catch (err) { ctx.toast(err.message, true); }
        } } });
    });
  });
}
