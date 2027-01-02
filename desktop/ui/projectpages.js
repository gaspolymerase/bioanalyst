// Projects: the folders BioAnalyst scans for experiments, and one project's page.
// Split out of app.js (the shell): it shares the shell's state and helpers through app.js's exports.
import { $, DESKTOP, KIND, api, drawComposite, fileUrl, fullWhen, go, invoke, loadRuns, main, serverFolder, state, statusMark, statusOf, toast } from './app.js';
import { esc } from './lib/dom.js';
import { pageHead } from './lib/toolbar.js';   // the page toolbar: title, line, actions, one primary (P2.5)

// ------------------------------------------------------------------ projects
// A project is a folder the scientist gives BenchAnalyst: it is scanned, each experiment folder is identified from its
// files (with a confidence and the evidence), and every analysis in it is started and followed from one page.
const ASSAY_LABELS = { flow: 'Flow cytometry', scrna: 'Single-cell RNA-seq', ihc: 'IHC (brightfield)', if: 'Immunofluorescence',
  westernblot: 'Western blot', gel: 'DNA gel', elisa: 'ELISA', qpcr: 'qPCR', platereader: 'Plate reader' };
async function renderProjects() {
  main().innerHTML = `<div class="page">${pageHead({ title: 'Projects',
      sub: `Give BioAnalyst the folder a project lives in: on this computer, a mounted server or NAS share, or a cloud-sync folder.
      It scans every subfolder, recognizes each experiment from its files (FCS, count matrices, qPCR exports, plate grids and maps, blot scans, IHC and fluorescence images),
      and keeps the analyses next to the data. Nothing is copied or moved.` })}
    <div id="proj-body"><p class="empty">Loading…</p></div></div>`;
  try {
    const d = await api('/api/projects');
    const cards = d.projects.map((p) => `<a class="proj-card" href="#/project/${encodeURIComponent(p.id)}">
        <div class="row"><b class="grow">${esc(p.label)}</b><span class="tag">${esc(KIND[p.kind] || p.kind)}</span>${p.online ? '' : '<span class="tag block">offline</span>'}</div>
        <div class="hint mono">${esc(p.path)}</div>${p.description ? `<p>${esc(p.description)}</p>` : ''}
        <div class="proj-counts">${Object.entries(p.by_assay).map(([a, n]) => `<span class="tag">${n} ${esc(ASSAY_LABELS[a] || a)}</span>`).join(' ')}</div>
        <div class="hint">${p.n_experiments} experiments, ${p.analyzed} analyzed${p.running ? `, ${p.running} running` : ''}${p.attention ? `, <span class="unhandled">${p.attention} need you</span>` : ''}</div></a>`).join('');
    const sugg = (d.suggestions || []).map((s) => `<li><span class="tag">${esc(KIND[s.kind] || s.kind)}</span> <span class="mono">${esc(s.path)}</span>
      <button class="btn" data-newproj="${esc(s.path)}">Make a project</button></li>`).join('');
    $('#proj-body').innerHTML = `${cards ? `<div class="proj-grid">${cards}</div>` : ''}
      <form class="fieldset" id="project-form"><h2>New project</h2>
        <div class="row"><input type="text" name="name" placeholder="Name, e.g. Ifng knockout study" class="grow" required>
        <input type="text" name="path" class="grow" placeholder="Folder, e.g. /Volumes/LabShare/Ifng or ~/Library/CloudStorage/OneDrive-Lab/Ifng" required>
        ${DESKTOP ? '<button type="button" class="btn" data-act="pick-proj">Choose folder…</button>' : ''}</div>
        <input type="text" name="description" placeholder="What the project is about (optional)">
        <div class="row"><button class="btn primary">Scan and create</button><span class="hint">A server share must be mounted first; it then appears under /Volumes.</span></div></form>
      ${sugg ? `<section class="fieldset"><h2>Found on this computer</h2><ul class="suggest-roots">${sugg}</ul></section>` : ''}`;
  } catch (e) { $('#proj-body').innerHTML = `<div class="error-box">${esc(e.message)}</div>`; }
}
async function renderProject(id) {
  if (!$('#project-root') || state.projId !== id) main().innerHTML = `<div class="page" id="project-root"><p class="empty">Loading…</p></div>`;
  let d;
  try { d = await api(`/api/projects/${encodeURIComponent(id)}`); } catch (e) { main().innerHTML = `<div class="page"><div class="error-box">${esc(e.message)}</div></div>`; return; }
  state.projId = id; state.project = d;
  const p = d.project;
  const rows = d.experiments.map((e) => {
    const det = e.detected || {}, lr = e.latest;
    const conf = e.override ? 'confirmed' : det.confidence || 'low';
    const status = e.queued ? '<span class="st st-queued"><span class="dot"></span>Queued</span>'
      : lr ? `<a href="#/run/${encodeURIComponent(lr.id)}">${statusMark(statusOf(lr))}</a>` : '<span class="hint">not analyzed</span>';
    return `<tr class="${e.missing ? 'missing' : ''}"><td><a href="#/exp/${encodeURIComponent(e.id)}">${esc(e.name)}</a>${e.relpath !== e.name ? `<div class="hint mono">${esc(e.relpath)}</div>` : ''}</td>
      <td>${e.assay ? `<span class="tag">${esc(ASSAY_LABELS[e.assay] || e.assay)}</span>` : '<span class="unhandled">unknown</span>'}
        <span class="tag conf-${esc(conf)}" title="${esc((det.evidence || []).join('; '))}">${esc(conf)}</span>
        ${(det.issues || []).length ? `<div class="hint">${esc(det.issues[0])}</div>` : ''}</td>
      <td>${e.n_data_files || 0}${det.n_samples ? `, ${det.n_samples} samples` : ''}</td>
      <td>${e.sheet ? esc(e.sheet) : '<span class="unhandled">needs a sheet</span>'}</td><td>${status}</td>
      <td class="row">${e.sheet && !(lr && ['running', 'queued'].includes(lr.status)) ? `<button class="btn small" data-analyze="${esc(e.id)}">Analyze</button>` : ''}</td></tr>`;
  }).join('');
  const todo = d.experiments.filter((e) => e.sheet && !e.missing && !(e.latest && e.latest.status === 'finished')).length;
  const needSheet = d.experiments.filter((e) => !e.sheet).length;
  const act = d.activity.slice(0, 25).map((ev) => `<li><span class="when">${esc(ev.time.slice(5, 16))}</span> <a href="#/exp/${encodeURIComponent(ev.experiment_id)}">${esc(ev.experiment)}</a>
    <span class="what">${esc(ev.kind.replace('_', ' '))}</span> ${esc(ev.text || ev.title || ev.decision || ev.reason || ev.question || '')}</li>`).join('');
  main().innerHTML = `<div class="page" id="project-root">${pageHead({ title: p.label, back: { href: '#/projects', label: 'Projects' },
      actions: [{ label: 'Scan again', icon: 'refresh-cw', act: 'proj-scan' }],
      primary: { label: `Analyze all new (${todo})`, act: 'proj-analyze', disabled: !todo },
      sub: `<span class="mono">${esc(p.path)}</span><span class="tag">${esc(KIND[p.kind] || p.kind)}</span>${p.description ? `<span>${esc(p.description)}</span>` : ''}
      ${p.scanned ? `<span>Scanned ${esc(fullWhen(p.scanned))}</span>` : ''}` })}
    <div class="proj-summary">${Object.entries(p.by_assay).map(([a, n]) => `<span class="chip"><b>${n}</b> ${esc(ASSAY_LABELS[a] || a)}</span>`).join('')}
      <span class="chip"><b>${p.analyzed}</b> analyzed</span>${p.running ? `<span class="chip"><b>${p.running}</b> running</span>` : ''}
      ${p.attention ? `<span class="chip warn"><b>${p.attention}</b> need you</span>` : ''}${needSheet ? `<span class="chip warn"><b>${needSheet}</b> need a sheet</span>` : ''}</div>
    <table class="files experiments project-table"><thead><tr><th>Experiment</th><th>Identified as</th><th>Data</th><th>Sheet</th><th>Latest analysis</th><th></th></tr></thead>
      <tbody>${rows || '<tr><td colspan="6" class="empty">No experiments found in this folder.</td></tr>'}</tbody></table>
    <p class="hint">Confidence: <b>high</b> the files (and the sheet) are unambiguous; <b>medium</b> from the files alone; <b>low</b> a guess, check it.
      Open an experiment to correct its type or start its sheet from the draft.</p>
    <h2 class="section-title">Figure across analyses</h2>
    <section class="fieldset" id="proj-figure"><p class="hint">Put panels of several analyses of this project into one lettered figure (saved in
      <span class="mono">BenchAnalyst/figures</span> next to the data). Each panel keeps the style chosen in its analysis's Final figures tab.</p>
      <button class="btn" data-act="proj-fig-load" ${d.experiments.some((e) => e.latest && e.latest.status === 'finished') ? '' : 'disabled'}>Choose panels…</button>
      <div id="proj-fig-body"></div></section>
    <h2 class="section-title">Recent activity</h2>${act ? `<ol class="act-log">${act}</ol>` : '<p class="empty">Nothing yet.</p>'}</div>`;
  const busy = d.experiments.some((e) => e.queued || (e.latest && ['running', 'queued'].includes(e.latest.status)));
  clearTimeout(state.projTimer);
  if (busy) state.projTimer = setTimeout(() => { if (state.route.view === 'project' && state.route.id === id) renderProject(id); }, 4000);
}

// the page's handlers and hooks of this part, installed by app.js where they always were (same order)
function installProjectpages() {
  Object.assign(ASSAY_LABELS, { bulkrna: 'Bulk RNA-seq', proteomics: 'Proteomics' });   // omics assays
  Object.assign(ASSAY_LABELS, { calcium: 'Calcium imaging', multiplex: 'Multiplex immunoassay', survival: 'Survival and tumour growth',
    ihc3d: 'IHC or IF z-stacks', seahorse: 'Seahorse XF', plate: 'Plate reader' });
  document.addEventListener('click', async (e) => {
    const t = e.target.closest('[data-newproj],[data-analyze],[data-act="proj-scan"],[data-act="proj-analyze"],[data-act="pick-proj"],[data-act="proj-fig-load"],[data-act="proj-fig-make"]');
    if (!t) return;
    e.preventDefault(); e.stopPropagation();
    try {
      if (t.dataset.newproj) { const f = $('#project-form'); f.path.value = t.dataset.newproj; f.name.value ||= t.dataset.newproj.split('/').pop(); f.name.focus(); return; }
      if (t.dataset.analyze) {
        const r = await api(`/api/library/experiments/${encodeURIComponent(t.dataset.analyze)}/runs`, { method: 'POST', json: {} });
        await loadRuns(); return go(`#/run/${encodeURIComponent(r.id)}/steps`);
      }
      const act = t.dataset.act;
      if (act === 'proj-scan') { t.disabled = true; await api(`/api/projects/${encodeURIComponent(state.projId)}/scan`, { method: 'POST' }); toast('Scanned.'); return renderProject(state.projId); }
      if (act === 'proj-analyze') {
        const r = await api(`/api/projects/${encodeURIComponent(state.projId)}/analyze`, { method: 'POST', json: {} });
        toast(`${r.queued.length} analyses queued; they run one after another and stop for your reviews.`); return renderProject(state.projId);
      }
      if (act === 'proj-fig-load') {
        const body = $('#proj-fig-body'); body.innerHTML = '<p class="empty">Drawing each analysis\'s panels…</p>';
        const runs = state.project.experiments.filter((x) => x.latest && x.latest.status === 'finished');
        const lists = await Promise.all(runs.map(async (x) => {
          try { return { e: x, m: await api(`/api/runs/${encodeURIComponent(x.latest.id)}/final-figures`) }; } catch { return { e: x, m: null }; }
        }));
        const items = lists.filter((l) => l.m && l.m.panels.length).map((l) => `<fieldset class="proj-fig-exp"><legend>${esc(l.e.name)}</legend>
          ${l.m.panels.map((pn) => `<label class="proj-fig-pick"><input type="checkbox" data-run="${esc(l.e.latest.id)}" data-panel="${esc(pn.id)}">
            <img src="${esc(fileUrl(l.e.latest.id, pn.files.svg))}" alt=""><span>${esc(pn.title)}</span></label>`).join('')}</fieldset>`).join('');
        body.innerHTML = items ? `<p class="hint">Tick panels in the order they should appear (A, B, C…).</p>${items}
          <div class="row"><label>File name <input type="text" id="pf-name" value="Figure_1"></label>
            <label class="grow">Title <input type="text" id="pf-title" placeholder="e.g. Drug X reduces IL-6 in three assays"></label>
            <label>Page width <select id="pf-journal"><option value="double">double column (174 mm)</option><option value="onehalf">1.5 columns (114 mm)</option><option value="single">single column (85 mm)</option></select></label>
            <label>Columns <select id="pf-cols"><option>1</option><option selected>2</option><option>3</option><option>4</option></select></label>
            <button class="btn primary" data-act="proj-fig-make">Make the figure</button></div><div id="pf-out"></div>`
          : '<p class="empty">The finished analyses stored no per-sample results to draw.</p>';
        state.pfOrder = [];
        return;
      }
      if (act === 'proj-fig-make') {
        const order = (state.pfOrder || []).filter((k) => { const [r, pn] = k.split('|'); const c = document.querySelector(`[data-run="${CSS.escape(r)}"][data-panel="${CSS.escape(pn)}"]`); return c && c.checked; });
        if (!order.length) { toast('Tick at least one panel.', true); return; }
        const out = $('#pf-out'); out.innerHTML = '<p class="empty">Putting the panels together…</p>';
        const r = await api(`/api/projects/${encodeURIComponent(state.projId)}/figure`, { method: 'POST', json: {
          name: $('#pf-name').value, title: $('#pf-title').value, journal: $('#pf-journal').value, cols: Number($('#pf-cols').value),
          items: order.map((k) => { const [run, panel] = k.split('|'); return { run, panel }; }) } });
        out.innerHTML = drawComposite(r);
        return;
      }
      if (act === 'pick-proj') { const p = await serverFolder(await invoke('pick_folder')); if (p) { const f = $('#project-form'); f.path.value = p; f.name.value ||= p.split('/').pop(); } return; }
    } catch (err) { toast(String(err.message || err), true); }
  }, true);
  document.addEventListener('change', (e) => {
    const c = e.target;
    if (!c.dataset || !c.dataset.panel || !c.closest('#proj-figure')) return;
    const k = `${c.dataset.run}|${c.dataset.panel}`;
    state.pfOrder = (state.pfOrder || []).filter((x) => x !== k);
    if (c.checked) state.pfOrder.push(k);
    document.querySelectorAll('#proj-figure [data-panel]').forEach((i) => {
      const n = state.pfOrder.indexOf(`${i.dataset.run}|${i.dataset.panel}`);
      i.closest('label').dataset.letter = n >= 0 ? String.fromCharCode(65 + n) : '';
    });
  });
  document.addEventListener('submit', async (e) => {
    if (e.target.id !== 'project-form') return;
    e.preventDefault(); e.stopPropagation();
    const f = e.target, btn = f.querySelector('button.primary');
    btn.disabled = true; btn.textContent = 'Scanning…';
    try {
      const p = await api('/api/projects', { method: 'POST', json: { name: f.name.value.trim(), path: f.path.value.trim(), description: f.description.value.trim() } });
      go(`#/project/${encodeURIComponent(p.id)}`);
    } catch (err) { toast(String(err.message || err), true); btn.disabled = false; btn.textContent = 'Scan and create'; }
  }, true);
}

export { ASSAY_LABELS, installProjectpages, renderProject, renderProjects };
