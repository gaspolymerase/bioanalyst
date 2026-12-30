// Results as finding cards (redesign option 7A) and the headline on the experiment overview.
// Plain ES module, no build step. app.js calls window.BAResults and lends its helpers through window.BA.
//
// A card is one conclusion: a sentence whose every number is a stored value (a button that opens the inspector), the
// figure panel that shows it, the stored test's statistics line and what was checked. The headline card (the answer to
// the run's question, else the strongest result) comes first and large; the rest follow shorter, and the data checks,
// how it was analyzed, the methods text and the full report sit collapsed underneath.

import { copyButtons } from './figcopy.js';    // Copy and Copy data on every figure (the clipboard)

const BA = () => window.BA;
const SECTION ={ answer: 'Answer to your question', significant: 'Significant', result: 'Results', not_significant: 'Not significant' };

function partsHtml(parts) {
  const { esc } = BA();
  return (parts || []).map((p) => {
    if (p.cite) {
      return `<button type="button" class="cite-num fc-num" data-cite="${esc(p.cite)}" title="${esc(p.title ? `${p.title}. ` : '')}Where this comes from: ${esc(p.cite)}">${esc(p.t)}</button>`;
    }
    return p.name ? `<span class="fc-name">${esc(p.t)}</span>` : esc(p.t);
  }).join('');
}

function figureHtml(c, runId, big) {
  const { esc, fileUrl } = BA();
  const f = c.figure;
  if (!f) return '';
  const img = `<img src="${esc(fileUrl(runId, f.file))}" alt="${esc(f.title || 'Figure')}" loading="lazy">`;
  const lab = f.letter ? `panel ${f.letter}` : (f.title || 'this panel');
  const copy = f.panel ? copyButtons(esc, runId, f.panel, lab) : '';
  if (!big) {
    return `<span class="fc-thumbwrap"><button type="button" class="fc-thumb" data-fig="${esc(f.file)}" aria-label="Enlarge the figure: ${esc(f.title || '')}">${img}</button>${f.panel ? copyButtons(esc, runId, f.panel, lab, { iconOnly: true }) : ''}</span>`;
  }
  return `<figure class="fc-fig"><button type="button" class="fc-figbtn" data-fig="${esc(f.file)}" aria-label="Enlarge the figure: ${esc(f.title || '')}">${img}</button>
    <figcaption>${f.letter ? `<b>${esc(f.letter)}</b>` : ''}<span>${esc(f.title || '')}</span>${copy}<a href="#/run/${encodeURIComponent(runId)}/figures">Open in Figures</a></figcaption></figure>`;
}

function detailsHtml(c, withChecks) {
  const { esc, icon } = BA();
  const rows = (c.details || []).filter((d) => !d.sample);
  const samples = (c.details || []).filter((d) => d.sample);
  const checks = withChecks && (c.checks || []).length ? `<ul class="fc-checks">${c.checks.map((x) => `<li>${icon('check', 13)}<span>${partsHtml(x)}</span></li>`).join('')}</ul>` : '';
  if (!rows.length && !samples.length && !checks && !(c.figure && c.figure.legend)) return '';
  return `<details class="fc-details"><summary>${icon('chevron-right', 14)}Details</summary>
    ${checks}${rows.length ? `<dl class="fc-dl">${rows.map((d) => `<dt>${esc(d.label)}</dt><dd>${partsHtml(d.parts)}</dd>`).join('')}</dl>` : ''}
    ${samples.length ? `<div class="fc-sub">Per sample</div><dl class="fc-dl samples">${samples.map((d) => `<dt>${esc(d.label)}</dt><dd>${partsHtml(d.parts)}</dd>`).join('')}</dl>` : ''}
    ${c.figure && c.figure.legend ? `<p class="fc-legend"><b>Figure${c.figure.letter ? ` ${esc(c.figure.letter)}` : ''}.</b> ${esc(c.figure.legend)}</p>` : ''}
    <p class="hint">Bracketed intervals are 95% confidence intervals. Every number above is a stored result: click it to see where it was computed.</p></details>`;
}

// one card; kind: headline (large, figure first after the sentence), card (sentence, thumbnail, statistics), compact
function cardHtml(c, runId, kind = 'card', eyebrow = '') {
  const { esc, icon } = BA();
  const stats = (c.stats || []).length ? `<div class="fc-stats">${icon(c.kind === 'descriptive' ? 'chart-column' : 'sigma', 14)}<span>${partsHtml(c.stats)}</span></div>` : '';
  const flag = c.reworded ? '<span class="fc-flag" title="Worded by the model; every number is still the stored value">reworded</span>' : '';
  const note = (c.note || []).length ? `<p class="fc-note">${partsHtml(c.note)}</p>` : '';
  if (kind === 'headline') {
    const checks = (c.checks || []).length ? `<ul class="fc-checks">${c.checks.map((x) => `<li>${icon('check', 13)}<span>${partsHtml(x)}</span></li>`).join('')}</ul>` : '';
    return `<article class="fc-card headline" data-finding="${esc(c.id)}">
      ${eyebrow ? `<div class="fc-eyebrow">${esc(eyebrow)}${flag}</div>` : flag}
      <h2 class="fc-sentence">${partsHtml(c.sentence)}</h2>${note}
      ${figureHtml(c, runId, true)}${stats}${checks}${detailsHtml(c, false)}</article>`;
  }
  if (kind === 'compact') {
    return `<article class="fc-card compact" data-finding="${esc(c.id)}"><p class="fc-sentence">${partsHtml(c.sentence)}${flag}</p>${note}${stats}${detailsHtml(c, true)}</article>`;
  }
  const thumb = figureHtml(c, runId, false);
  return `<article class="fc-card ${thumb ? 'with-thumb' : ''}" data-finding="${esc(c.id)}">${thumb}
    <div class="fc-body"><p class="fc-sentence">${partsHtml(c.sentence)}${flag}</p>${note}${stats}${detailsHtml(c, true)}</div></article>`;
}

function headlineEyebrow(c) {
  if (c.answers_question) return SECTION.answer;
  if (c.section === 'significant') return 'Main finding';
  if (c.section === 'result') return c.kind === 'untested' ? 'Main result (not tested)' : 'Main result';
  return 'Main result: no significant difference';
}

function cardsHtml(F, runId) {
  const { esc } = BA();
  const cards = F.findings || [];
  if (!cards.length) return '';
  const [head, ...rest] = cards;
  const out = [];
  if (F.question && F.question.text) out.push(`<p class="fc-question"><span>Your question</span>${esc(F.question.text)}</p>`);
  out.push(cardHtml(head, runId, 'headline', headlineEyebrow(head)));
  out.push('<div id="fc-after-headline"></div>');
  const by = (s) => rest.filter((c) => c.section === s);
  const sig = by('significant'), res = by('result'), ns = by('not_significant');
  if (sig.length) out.push(`<div class="slabel fc-slabel">${head.section === 'significant' ? 'Also significant' : 'Significant findings'}</div>
    <div class="fc-list">${sig.map((c) => cardHtml(c, runId)).join('')}</div>`);
  if (res.length) {
    const shown = res.slice(0, 4), more = res.slice(4);
    out.push(`<div class="slabel fc-slabel">${head.section === 'result' ? 'Other results' : 'Results'}</div>
      <div class="fc-list">${shown.map((c) => cardHtml(c, runId)).join('')}</div>
      ${more.length ? `<details class="fc-more"><summary>${more.length} more result${more.length > 1 ? 's' : ''}</summary><div class="fc-list">${more.map((c) => cardHtml(c, runId)).join('')}</div></details>` : ''}`);
  }
  if (ns.length) out.push(`<div class="slabel fc-slabel">Not significant</div><div class="fc-list compact">${ns.map((c) => cardHtml(c, runId, 'compact')).join('')}</div>`);
  return out.join('');
}

function quietHtml(F, R, S, d) {
  const { esc, icon, tabFindings, tabReport, stepThumb } = BA();
  const notes = F.notes || [];
  const open = notes.filter((n) => (n.severity === 'warn' || n.severity === 'block') && !n.acknowledged).length;
  const handled = notes.filter((n) => n.acknowledged).length;
  const excluded = Object.keys(d.excluded || {}).length;
  const noteWord = notes.length ? `${notes.length} data-quality note${notes.length > 1 ? 's' : ''}` : 'No data-quality problems';
  const noteHint = [open ? `${open} open` : '', handled ? `${handled} handled in the report` : '', excluded ? `${excluded} sample${excluded > 1 ? 's' : ''} left out` : ''].filter(Boolean).join(', ');
  const steps = (S && S.steps) || [];
  const strip = steps.map((s) => `<a class="strip-card ${s.thumb || s.summary ? '' : 'no-thumb'}" href="#/run/${encodeURIComponent(d.id)}/analysis">${stepThumb(d, s)}
      <div class="sc-n">Step ${s.n}</div><div class="sc-title">${esc(s.edit && s.edit.kind === 'threshold' && s.edit.value != null ? s.param : s.title)}</div></a>`).join('');
  const cards = (R.cards || []).map((c) => `<div class="stat-card" data-key="${esc(c.key)}"><div class="sc-head"><span class="sdot" data-bg="${esc(c.color)}" aria-hidden="true"></span>${esc(c.sample)}${c.group ? `<span class="hint">, ${esc(c.group)}</span>` : ''}</div>
      <div class="sc-num"><button type="button" class="cite-num" data-cite="${esc(c.key)}" title="Where this number comes from">${esc(c.number)}</button><span class="unit">${esc(c.unit === '%' ? '%' : c.unit ? ` ${c.unit}` : '')}</span></div></div>`).join('');
  const reportOpen = ['report', 'findings'].includes(BA().state.route.tab);
  const row = (id, ic, title, hint, body, isOpen = false, cls = '') => `<details class="fq-row ${cls}" id="${id}" ${isOpen ? 'open' : ''}><summary>${icon(ic, 16)}<span class="fq-title">${title}</span>${hint ? `<span class="fq-hint">${esc(hint)}</span>` : ''}${icon('chevron-right', 15, 'fq-chev')}</summary><div class="fq-body">${body}</div></details>`;
  return `<div class="fc-quiet">
    ${row('fc-notes', 'list-checks', esc(noteWord), noteHint, tabFindings(d), BA().state.route.tab === 'findings')}
    ${cards ? row('fc-values', 'table', `${esc((R.metric && R.metric.label) || 'Values')} per sample`, `${R.cards.length} sample${R.cards.length > 1 ? 's' : ''}`, `<div class="stat-cards">${cards}</div>`) : ''}
    ${strip ? row('fc-steps', 'route', 'How it was analyzed', `${steps.length} step${steps.length > 1 ? 's' : ''}`, `<div class="step-strip">${strip}</div><p class="fc-edit-steps"><a href="#/run/${encodeURIComponent(d.id)}/analysis">Edit steps</a></p>`) : ''}
    ${row('methods-details', 'file-text', 'Methods text', 'written from the recorded steps', '<div id="methods-slot"></div>', false, 'methods-block')}
    ${row('report-details', 'file', 'Full report', d.report_cited_html ? 'every highlighted number is a stored result' : '', tabReport(d), reportOpen)}
    ${BA().tabFiles ? row('fc-files', 'folder', 'Files', 'tables, figures, report and methods, data and environment',
    BA().tabFiles(d, { where: 'results', defaultOpen: ['tables'] })) : ''}
  </div>`;
}

function calloutsHtml(R, d) {
  const { esc } = BA();
  return (R.callouts || []).map((c) => `<div class="callout"><span class="bang">!</span><span class="grow">${esc(c.text)}</span>
      ${c.action ? `<a href="#/run/${encodeURIComponent(d.id)}/${c.action.stage}">${esc(c.action.label)}</a>` : ''}</div>`).join('');
}

function footHtml(F) {
  const n = (F.findings || []).length;
  if (!n) return '';
  const rew = (F.findings || []).some((c) => c.reworded);
  return `<div class="fc-foot"><span>${rew ? 'Reworded by the model; every number is still the stored value it cites.' : 'Sentences written from the stored results, no model involved.'}</span>
    <button type="button" class="fc-link" data-act="fc-reword">${rew ? 'Reword again' : 'Reword with the model'}</button></div>`;
}

const cache = {};      // run id -> {F, R, S}

async function load(id) {
  const { api } = BA();
  const enc = encodeURIComponent(id);
  const [F, R, S] = await Promise.all([api(`/api/runs/${enc}/findings`), api(`/api/runs/${enc}/results`).catch(() => ({})),
    api(`/api/runs/${enc}/step-cards`).catch(() => ({ steps: [] }))]);
  cache[id] = { F, R, S };
  const st = BA().state;
  st.results = R; st.stepData = S; st.findings = F;
  return cache[id];
}

function draw(body, d) {
  const el = body.querySelector('#results-root');
  const got = cache[d.id];
  if (!el || !got) return;
  const { F, R, S } = got;
  const st = BA().state;
  const ed = st.edit && st.edit.current;
  const rerunning = ed && ['threshold', 'labels', 'revise', 'propose_step'].includes(ed.kind) && ed.status === 'running';
  const stale = (R.stale || []).includes('results') ? `<div class="callout"><span class="bang">!</span><span class="grow">The labels changed after these results: they need a re-run.</span><button type="button" data-act="labels-rerun">Re-run now</button></div>` : '';
  const keepMethods = el.querySelector('#methods-root');
  // a redraw (a refresh of the run) keeps what the scientist opened
  const openKey = (x) => x.id || `${(x.closest('[data-finding]') || {}).dataset?.finding || ''}|${x.className}`;
  const wasOpen = new Set([...el.querySelectorAll('details[open]')].map(openKey));
  const cards = cardsHtml(F, d.id);
  el.innerHTML = `${stale}<div class="fc-root ${rerunning ? 'dimmed' : ''}">
    ${cards || '<p class="empty">This analysis stored no results to state as findings yet.</p>'}
    ${quietHtml(F, R, S, d)}${footHtml(F)}</div>`;
  if (wasOpen.size) el.querySelectorAll('details').forEach((x) => { if (wasOpen.has(openKey(x))) x.open = true; });
  const after = el.querySelector('#fc-after-headline');
  const co = calloutsHtml(R, d);
  if (after) after.outerHTML = co; else if (co) el.querySelector('.fc-root').insertAdjacentHTML('afterbegin', co);
  if (keepMethods) { const det = el.querySelector('#methods-details'); det.open = true; el.querySelector('#methods-slot').replaceWith(keepMethods); }
  else if (st.route.tab === 'methods') { const det = el.querySelector('#methods-details'); if (det) { det.open = true; BA().tabMethods(el.querySelector('#methods-slot'), d); } }
  window.BAAudit?.mount(el.querySelector('.fc-quiet'), d);     // the Audit row before the full report (audit.js)
}

// the Results stage (replaces app.js's stageResults body)
async function stage(body, d, fresh) {
  const { tabReport, esc } = BA();
  if (!d.report_html && d.status !== 'finished') { body.innerHTML = tabReport(d); return; }
  if (fresh || !body.querySelector('#results-root') || body.dataset.run !== d.id || !cache[d.id]) {
    body.dataset.run = d.id;
    const keep = body.querySelector('#methods-root');
    body.innerHTML = '<section id="results-root" class="fc-stage"><p class="empty">Reading the stored results…</p></section>';
    try { await load(d.id); } catch (e) { const el = body.querySelector('#results-root'); if (el) el.innerHTML = `<div class="error-box">${esc(e.message)}</div>`; return; }
    if (keep && body.querySelector('#results-root')) body.querySelector('#results-root').appendChild(keep);
  }
  draw(body, d);
}

// the headline of the experiment's latest finished analysis, first on the experiment overview
async function experimentHeadline(x) {
  const { api, esc } = BA();
  const host = document.querySelector('#exp-body');
  if (!host || !x || !x.runs) return;
  const runs = x.runs.filter((r) => r.status === 'finished').sort((a, b) => (b.started || 0) - (a.started || 0));
  if (!runs.length) return;
  const r = runs[0];
  let F;
  try { F = await api(`/api/runs/${encodeURIComponent(r.id)}/findings`); } catch { return; }
  if (!document.querySelector('#exp-body') || !(F.findings || []).length) return;
  const c = F.findings[0];
  document.querySelector('#exp-headline')?.remove();
  host.insertAdjacentHTML('afterbegin', `<section class="fc-exp" id="exp-headline">
    <div class="fc-exp-head"><span>Latest analysis: <a href="#/run/${encodeURIComponent(r.id)}/results">${esc(r.title || r.id)}</a></span>
      <a class="btn small" href="#/run/${encodeURIComponent(r.id)}/results">All results</a></div>
    ${cardHtml(c, r.id, 'headline', headlineEyebrow(c))}
    ${F.findings.length > 1 ? `<p class="hint">${F.findings.length - 1} more finding${F.findings.length > 2 ? 's' : ''} in the analysis.</p>` : ''}</section>`);
  // this page is not the run's: its numbers and figure open from that run, not from the run on screen
  const sec = document.querySelector('#exp-headline');
  sec.querySelectorAll('[data-cite]').forEach((b) => { b.dataset.fcCite = b.dataset.cite; delete b.dataset.cite; b.dataset.run = r.id; });
  sec.querySelectorAll('[data-fig]').forEach((b) => { b.dataset.fcFig = b.dataset.fig; delete b.dataset.fig; b.dataset.run = r.id; });
}

document.addEventListener('click', (e) => {
  const b = e.target.closest('[data-fc-cite],[data-fc-fig]');
  if (!b) return;
  e.preventDefault(); e.stopPropagation();
  const { openCite, fileUrl } = BA();
  if (b.dataset.fcCite) { openCite({ dataset: { cite: b.dataset.fcCite }, classList: b.classList }, b.dataset.run); return; }
  const img = document.querySelector('#lightbox-img');
  img.src = fileUrl(b.dataset.run, b.dataset.fcFig);
  document.querySelector('#lightbox-cap').textContent = b.dataset.fcFig.replace(/^final_figures\//, '');
  document.querySelector('#lightbox').showModal();
}, true);

document.addEventListener('click', async (e) => {
  const t = e.target.closest('[data-act="fc-reword"]');
  if (!t) return;
  e.preventDefault(); e.stopPropagation();
  const { api, toast, state } = BA();
  const d = state.run;
  if (!d) return;
  t.disabled = true; t.textContent = 'Rewording…';
  try {
    const F = await api(`/api/runs/${encodeURIComponent(d.id)}/findings/reword`, { method: 'POST' });
    cache[d.id] = { ...(cache[d.id] || {}), F };
    const n = F.findings.filter((c) => c.reworded).length;
    toast(n ? `Reworded ${n} of ${F.findings.length} sentences; the numbers are the same stored values.`
      : 'The model gave no usable rewording, so the computed sentences stay.');
    const body = document.querySelector('#run-body');
    if (body) draw(body, d);
  } catch (err) { toast(`Could not reword: ${err.message || err}`, true); t.disabled = false; t.textContent = 'Reword with the model'; }
}, true);

window.BAResults = { stage, experimentHeadline, partsHtml, cardHtml };
