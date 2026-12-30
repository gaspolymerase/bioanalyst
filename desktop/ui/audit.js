// The run audit (web_audit.py, audit.py): PASS / REVIEW / FAIL after the run's status on the run page, and an
// "Audit" row on the Results page, next to the full report, with what failed or needs review, the numbers the AI chose
// and the signs found in the input data. Plain ES module, no build step; app.js and results.js call window.BAAudit.

const BA = () => window.BA;
const cache = {};          // run id -> the last answer of GET /api/runs/{id}/audit
const polling = {};
const openRows = {};       // run id -> the Audit row was left open (the Results page redraws often)
const WORD = { PASS: 'Passed', REVIEW: 'Needs review', FAIL: 'Failed' };
const CLS = { PASS: 'pass', REVIEW: 'review', FAIL: 'fail' };
const CLASS_WORDS = { verified: 'verified by replay', traced: 'traced to a stored result', custom: 'from custom steps',
  traced_custom: 'from custom steps', input: 'equal to an input value', label: 'identifiers or design values',
  computed: 'written by a write tool', untraced: 'untraced', mismatch: 'differ on replay' };

async function load(id, opts = {}) {
  const { api } = BA();
  const enc = encodeURIComponent(id);
  const a = opts.post ? await api(`/api/runs/${enc}/audit`, { method: 'POST', json: { replay: !!opts.replay } })
    : await api(`/api/runs/${enc}/audit`);
  cache[id] = a;
  if (a.state === 'running') poll(id);
  return a;
}

function poll(id) {
  if (polling[id]) return;
  polling[id] = setTimeout(async () => {
    polling[id] = null;
    let a;
    try { a = await load(id); } catch { return; }
    if (a.state !== 'running') paint(id);
  }, 2500);
}

function verdictOf(a) { return a && (a.state === 'done' || a.verdict) ? a.verdict : null; }

function badgeHtml(a, id) {
  const { esc, icon } = BA();
  if (!a || a.state === 'not_finished') return '';
  const v = verdictOf(a);
  const busy = a.state === 'running';
  if (!v) {
    return `<a class="audit-badge busy" href="#/run/${encodeURIComponent(id)}/audit" title="The run audit checks every number against the stored results">${icon('loader-circle', 14)}${busy ? 'Auditing…' : a.state === 'error' ? 'Audit could not run' : 'Not audited'}</a>`;
  }
  const n = (a.fails || []).length + (a.reviews || []).length;
  return `<a class="audit-badge ${CLS[v]}" href="#/run/${encodeURIComponent(id)}/audit" title="${esc(`Audit: ${WORD[v]}${n ? `, ${n} item${n > 1 ? 's' : ''}` : ''}. Open the audit.`)}">${icon(v === 'PASS' ? 'circle-check' : 'circle-alert', 14)}<span>Audit${busy ? ' (checking again)' : ''}</span><b>${v}</b></a>`;
}

// the badge in the run page's status line (app.js renderRun)
function badge(el, d) {
  if (!el || !d) return;
  el.querySelector('.audit-badge')?.remove();
  if (d.status !== 'finished' || !d.report_html) return;
  const put = () => {
    const line = document.querySelector('#run-meta');
    if (!line || !state().run || state().run.id !== d.id) return;
    line.querySelector('.audit-badge')?.remove();
    line.insertAdjacentHTML('beforeend', badgeHtml(cache[d.id], d.id));
  };
  if (cache[d.id]) put();
  if (!cache[d.id] || cache[d.id].state === 'running') load(d.id).then(put).catch(() => {});
}

const state = () => BA().state;

function itemsHtml(items, cls) {
  const { esc } = BA();
  if (!items || !items.length) return '';
  return `<ul class="audit-items ${cls}">${items.map((r) => `<li><span class="audit-check">${esc(r.check)}</span>${esc(r.text)}</li>`).join('')}</ul>`;
}

function fmt(v) {
  if (Array.isArray(v)) return JSON.stringify(v).slice(0, 80);
  if (typeof v === 'number') return Number.isInteger(v) ? String(v) : String(Number(v.toPrecision(6)));
  return String(v);
}

function bodyHtml(a, id) {
  const { esc, icon } = BA();
  if (!a) return '<p class="empty">Reading the audit…</p>';
  if (a.state === 'not_finished') return '<p class="empty">The audit runs when the analysis has finished.</p>';
  const v = verdictOf(a);
  const busy = a.state === 'running';
  const out = [];
  if (busy) out.push(`<p class="audit-busy">${icon('loader-circle', 14)}${a.running_replay ? 'Re-running every step without the model and comparing each result…' : 'Checking the run…'}</p>`);
  if (a.state === 'error') out.push(`<div class="error-box">The audit could not run: ${esc(a.error || '')}</div>`);
  if (v) {
    const head = v === 'PASS' ? 'Every check passed: inputs unchanged, stored results match their ledger, output files unchanged since written, and every output value and report number traced to a stored result.'
      : v === 'FAIL' ? 'Something in this run does not match what was computed. The items below say what and where.'
        : 'Nothing was found altered, but some things could not be checked or deserve a look.';
    out.push(`<div class="audit-head ${CLS[v]}"><b>${WORD[v]}</b><span>${esc(head)}</span></div>`);
    if ((a.fails || []).length) out.push(`<div class="slabel">Failed</div>${itemsHtml(a.fails, 'fail')}`);
    if ((a.reviews || []).length) out.push(`<div class="slabel">Needs review</div>${itemsHtml(a.reviews, 'review')}`);
    const tot = Object.entries(a.totals || {}).filter(([, n]) => n);
    if (tot.length) out.push(`<div class="slabel">Output values</div><p class="audit-tot">${tot.map(([k, n]) => `<span><b>${n}</b> ${esc(CLASS_WORDS[k] || k)}</span>`).join('')}</p>`);
    const rp = a.replay || {};
    if (rp.ran && rp.artifacts) out.push(`<p class="hint">Replay without the model: ${rp.artifacts.match} stored results reproduced, ${rp.artifacts.mismatch} differ, ${rp.artifacts.not_replayed} not recomputed.</p>`);
    else if (rp.ran) out.push(`<p class="hint">The replay without the model did not run to the end${rp.error ? `: ${esc(rp.error)}` : ''}.</p>`);
    const ch = a.chosen_numbers || [];
    if (ch.length) {
      out.push(`<div class="slabel">Numbers the AI chose</div><p class="hint">Settings typed into tool calls that the experiment sheet does not name, such as gates, cut-offs and dilutions. They are not results, so tracing cannot check them; check them against the protocol.</p>
        <table class="labels-table audit-chosen"><thead><tr><th>Step</th><th>Tool</th><th>Setting</th><th>Value</th></tr></thead><tbody>
        ${ch.map((c) => `<tr><td>${esc(c.turn ?? '')}</td><td><code>${esc(c.tool)}</code></td><td><code>${esc(c.arg)}</code></td><td class="num">${esc(fmt(c.value))}</td></tr>`).join('')}</tbody></table>
        ${a.chosen_total > ch.length ? `<p class="hint">${a.chosen_total - ch.length} more in audit.json.</p>` : ''}`);
    }
    const fx = a.forensics || [];
    if (fx.length) {
      out.push(`<div class="slabel">Signs in the input data</div><p class="hint">Screens for copied numbers or image regions, impossible means and substituted values. A sign to check, not proof.</p>
        <ul class="audit-items forensics">${fx.map((f) => `<li><span class="audit-check ${f.severity === 'info' ? '' : 'warn'}">${esc(f.code.replace(/^forensics\./, '').replace(/_/g, ' '))}</span>${esc(f.message)}${f.acknowledged ? `<span class="hint"> The run's handling: ${esc(f.acknowledged)}</span>` : ''}</li>`).join('')}</ul>`);
    } else out.push('<p class="hint">No signs of copied or substituted values in the input data.</p>');
    const seal = a.seal || {};
    const ex = (seal.exports || []);
    out.push(`<p class="hint audit-seal">${icon('lock', 13)}${seal.present ? `Sealed at finish${seal.signature_ok ? ', signature checked' : ''}.` : 'Not sealed at finish.'}${ex.length ? ` Exported copies: ${ex.map((x) => `${esc(x.dest)} (${esc({ matches: 'matches', differs: 'differs', absent: 'not there', unread: 'not readable here' }[x.status] || x.status)})`).join(', ')}.` : ''}</p>`);
    if ((a.notes || []).length) out.push(`<details class="audit-notes"><summary>${icon('chevron-right', 13)}${a.notes.length} note${a.notes.length > 1 ? 's' : ''}</summary>${itemsHtml(a.notes, 'note')}</details>`);
  }
  out.push(`<div class="audit-actions"><button type="button" class="btn small" data-audit="again" ${busy ? 'disabled' : ''}>Check again</button>
    <button type="button" class="btn small" data-audit="replay" ${busy ? 'disabled' : ''} title="Re-run every recorded step without the model and compare each stored result (can take minutes)">Check again with replay</button>
    <span class="hint">Same as <code>bioanalyst audit</code>${a.at ? `, last run ${new Date(a.at * 1000).toLocaleString()}` : ''}.</span></div>`);
  return out.join('');
}

function hintOf(a) {
  if (!a || a.state === 'not_finished') return '';
  const v = verdictOf(a);
  if (!v) return a.state === 'running' ? 'checking…' : '';
  const n = (a.fails || []).length, r = (a.reviews || []).length;
  return [n ? `${n} failed` : '', r ? `${r} to review` : '', (a.chosen_numbers || []).length ? `${a.chosen_total} numbers chosen by the AI` : '']
    .filter(Boolean).join(', ') || 'every check passed';
}

function rowHtml(a, id, open) {
  const { esc, icon } = BA();
  const v = verdictOf(a);
  return `<details class="fq-row audit-row" id="fc-audit" ${open ? 'open' : ''}><summary>${icon('list-checks', 16)}<span class="fq-title">Audit</span>
    ${v ? `<span class="audit-pill ${CLS[v]}">${v}</span>` : ''}<span class="fq-hint">${esc(hintOf(a))}</span>${icon('chevron-right', 15, 'fq-chev')}</summary>
    <div class="fq-body" id="audit-body">${bodyHtml(a, id)}</div></details>`;
}

// the Audit row on the Results page, before the full report (results.js draw); the full report's row gets the pill too
function mount(root, d) {
  if (!root || !d || d.status !== 'finished') return;
  const report = root.querySelector('#report-details');
  const wasOpen = root.querySelector('#fc-audit')?.open || openRows[d.id];
  root.querySelector('#fc-audit')?.remove();
  const open = wasOpen || state().route.tab === 'audit';
  const html = rowHtml(cache[d.id], d.id, open);
  if (report) report.insertAdjacentHTML('beforebegin', html); else root.insertAdjacentHTML('beforeend', html);
  if (state().route.tab === 'audit' && !wasOpen) root.querySelector('#fc-audit')?.scrollIntoView({ block: 'start' });
  decorateReport(root, cache[d.id]);
  if (!cache[d.id] || cache[d.id].state === 'running') load(d.id).then(() => paint(d.id)).catch(() => {});
}

function decorateReport(root, a) {
  const sum = root.querySelector('#report-details > summary');
  if (!sum) return;
  sum.querySelector('.audit-pill')?.remove();
  const v = verdictOf(a);
  if (v) sum.querySelector('.fq-title')?.insertAdjacentHTML('afterend', `<span class="audit-pill ${CLS[v]}" title="Audit: ${WORD[v]}">${v}</span>`);
}

function paint(id) {
  const d = state().run;
  if (!d || d.id !== id) return;
  const a = cache[id];
  const row = document.querySelector('#fc-audit');
  if (row) {
    const open = row.open;
    row.outerHTML = rowHtml(a, id, open);
    const root = document.querySelector('#results-root');
    if (root) decorateReport(root, a);
  }
  const line = document.querySelector('#run-meta');
  if (line && d.status === 'finished') { line.querySelector('.audit-badge')?.remove(); line.insertAdjacentHTML('beforeend', badgeHtml(a, id)); }
}

document.addEventListener('click', async (e) => {
  const b = e.target.closest('[data-audit]');
  if (!b) return;
  e.preventDefault(); e.stopPropagation();
  const d = state().run;
  if (!d) return;
  try {
    await load(d.id, { post: true, replay: b.dataset.audit === 'replay' });
    paint(d.id);
  } catch (err) { BA().toast(`Could not start the audit: ${err.message || err}`, true); }
}, true);

document.addEventListener('toggle', (e) => {
  if (e.target.id === 'fc-audit' && state().run) openRows[state().run.id] = e.target.open;
}, true);

window.BAAudit = { badge, mount, load, badgeHtml, bodyHtml };
