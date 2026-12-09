// The environment an analysis ran in (environment.py): Settings › About › Environment, a run's record and rebuild
// command (the Files tab), and the confirmation a replay asks for when the environment changed since the analysis ran.
// Plain ES module. No install button anywhere: the uv command is shown to copy, never run from here.

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const short = (s, n = 12) => (s ? String(s).slice(0, n) : '–');
const yes = (b) => (b ? 'yes' : 'no');

function cmd(text, label = 'Copy') {
  return `<span class="env-cmd"><code>${esc(text)}</code><button type="button" class="btn small" data-env-copy="${esc(text)}">${esc(label)}</button></span>`;
}

// ------------------------------------------------------------------ Settings › About › Environment
// row: settings.js's row builder ({key, label, help, value, search}) -> {key, search, html}
export function aboutGroups(row, env, error) {
  if (error) return [{ group: 'Environment', rows: [row({ key: 'env.error', label: 'Environment', help: String(error), value: '<span class="st-text">Could not be read</span>', search: 'environment python uv lock' })] }];
  if (!env) return [{ group: 'Environment', rows: [row({ key: 'env.loading', label: 'Environment', help: 'Reading the installed packages and the lock…', value: '<span class="spinner" aria-hidden="true"></span>', search: 'environment python uv lock packages' })] }];
  const b = env.benchanalyst || {}, py = env.python || {}, lk = env.lock || {}, be = env.backends || {};
  const mism = env.lock_mismatches || {};
  const nm = Object.values(mism).reduce((n, x) => n + x.length, 0);
  const match = env.matches_lock === true ? `<span class="env-ok">${'●'} matches the lock</span>`
    : env.matches_lock === false ? `<span class="env-bad">${'●'} does not match the lock, ${nm} difference${nm === 1 ? '' : 's'}</span>` : '<span class="st-text">no lock to compare</span>';
  const mismRows = Object.entries(mism).flatMap(([kind, rows]) => rows.slice(0, 30).map((r) => `<li><b>${esc(r.name)}</b> ${kind === 'version' ? `locked ${esc(r.locked)}, installed ${esc(r.installed)}` : kind === 'missing' ? `locked ${esc(r.locked)}, not installed` : `installed ${esc(r.installed)}, not in the lock`}</li>`)).join('');
  const general = [
    row({ key: 'env.python', label: 'Python', help: `${py.implementation || ''}, ${env.env_dir || py.prefix || ''}`, search: 'python version interpreter venv environment',
      value: `<span class="st-text">${esc(py.version)}</span>` }),
    row({ key: 'env.benchanalyst', label: 'BioManager Analyst', help: b.commit ? `commit ${b.commit}${b.ref ? ` (${b.ref.replace('refs/heads/', '')})` : ''}${b.dirty ? ', uncommitted changes' : ''}` : 'not a git checkout: the version identifies it',
      search: 'benchanalyst version commit git', value: `<span class="st-text">${esc(b.version)}${b.commit ? `, <span class="mono">${esc(short(b.commit))}</span>` : ''}</span>` }),
    row({ key: 'env.platform', label: 'Computer', help: (env.platform || {}).platform || '', search: 'platform operating system machine',
      value: `<span class="st-text">${esc((env.platform || {}).system)} ${esc((env.platform || {}).machine)}</span>` }),
  ];
  const lock = [
    row({ key: 'env.lock', label: 'uv.lock', help: lk.path || lk.note || 'no lock found next to the package', search: 'uv lock sha256 lock file',
      value: `<span class="st-text${lk.sha256 ? ' mono' : ''}" title="${esc(lk.sha256 || '')}">${lk.sha256 ? esc(short(lk.sha256, 16)) + '…' : 'no lock'}</span>` }),
    row({ key: 'env.match', label: 'Installed packages', help: `${env.n_installed} distributions, installed-set sha256 ${short(env.installed_sha256, 16)}…`, search: 'installed packages match lock mismatch',
      value: match }),
  ];
  const extras = Object.entries(env.extras || {}).map(([k, v]) => `<span class="env-chip ${v ? 'on' : 'off'}">${v ? '✓' : '–'} ${esc(k)}</span>`).join('');
  const cl = be['scrna.clustering'] || {};
  const torch = be.torch;
  const ct = be.celltypist || {};
  const found = [...new Set((env.celltypist_models || []).map((m) => m.folder))];
  const ctHelp = !ct.available ? 'not installed (the celltypist extra)' : found.length
    ? `${(env.celltypist_models || []).length} model${(env.celltypist_models || []).length === 1 ? '' : 's'} found in ${found.join(', ')}`
    : `no models found (looked in ${(ct.folders || []).join(', ')}); analyses run offline, so download them first`;
  const present = [
    row({ key: 'env.extras', label: 'Extras', help: 'Optional parts of the environment (pyproject.toml); the setup installs all of them.', search: 'extras optional scrna leiden celltypist ihc web dev',
      value: `<span class="env-chips">${extras || '<span class="st-text">–</span>'}</span>` }),
    row({ key: 'env.clustering', label: 'scRNA clustering', help: cl.value === 'leiden' ? `igraph ${cl.igraph || '?'}${cl.leidenalg ? `, leidenalg ${cl.leidenalg}` : ''}` : 'igraph/leidenalg not installed: Louvain gives other clusters than the evaluated versions',
      search: 'clustering leiden louvain igraph backend', value: `<span class="st-text">${cl.value === 'leiden' ? 'Leiden' : 'Louvain (fallback)'}</span>` }),
    row({ key: 'env.segmentation', label: 'Nucleus segmentation', help: 'scikit-image watershed is always there; Cellpose and StarDist are used only when installed.', search: 'cellpose stardist segmentation backend',
      value: `<span class="env-chips"><span class="env-chip on">✓ scikit-image</span>${['cellpose', 'stardist'].map((m) => { const x = be[`ihc.${m}`] || {}; return `<span class="env-chip ${x.available ? 'on' : 'off'}">${x.available ? `✓ ${m} ${esc(x.version || '')}` : `– ${m}`}</span>`; }).join('')}</span>` }),
    row({ key: 'env.torch', label: 'torch', help: torch ? `${torch.build} build${torch.gpu === true ? ', GPU available' : torch.gpu === false ? ', CPU only' : ''}` : 'not installed (only Cellpose needs it)', search: 'torch gpu cuda cpu mps',
      value: `<span class="st-text">${torch ? esc(torch.version) : '–'}</span>` }),
    row({ key: 'env.celltypist', label: 'CellTypist', help: ctHelp,
      search: 'celltypist models reference annotation', value: `<span class="st-text">${ct.available ? esc(ct.version) : '–'}</span>` }),
  ];
  const models = (env.celltypist_models || []);
  const modelRows = models.length ? [row({ key: 'env.models', label: 'CellTypist models', search: 'celltypist models list version',
    help: models.slice(0, 6).map((m) => `${m.name.replace(/\.pkl$/, '')}${m.version ? ` ${m.version}` : ''}`).join(', ') + (models.length > 6 ? ` and ${models.length - 6} more` : ''),
    value: `<details class="env-more"><summary>${models.length} models</summary><ul class="env-list">${models.map((m) => `<li><b>${esc(m.name)}</b> ${esc(m.version || '')}${m.date ? `, ${esc(String(m.date).slice(0, 10))}` : ''}</li>`).join('')}</ul></details>` })] : [];
  const fix = [
    row({ key: 'env.sync', label: env.matches_lock === false ? 'Make it match the lock' : 'Rebuild this environment', search: 'uv sync command install fix mismatch',
      help: env.matches_lock === false ? 'Run this in a terminal: it installs exactly the locked versions (nothing here installs anything).' : 'The command that installs exactly the locked versions, all extras.',
      value: cmd(env.sync_command) }),
    ...(env.lock_check ? [row({ key: 'env.lockcheck', label: 'Check the lock', help: 'Confirms uv.lock still matches pyproject.toml.', search: 'uv lock check', value: cmd(env.lock_check) })] : []),
    row({ key: 'env.refresh', label: 'Read the environment again', help: 'After running a command above, the engine keeps the packages it already loaded until it restarts.', search: 'refresh reload environment',
      value: '<button type="button" class="btn small" data-env-refresh="1">Check again</button>' }),
  ];
  const groups = [{ group: 'Environment', rows: general }, { group: 'Lock', rows: lock, extra: mismRows ? `<details class="env-mism" open><summary>Differences from the lock</summary><ul class="env-list">${mismRows}</ul></details>` : '' },
    { group: 'Extras and backends', rows: [...present, ...modelRows] }, { group: 'Rebuild', rows: fix }];
  if ((env.stored_locks || []).length) {
    groups[3].rows.push(row({ key: 'env.stored', label: 'Stored locks', help: 'One copy of each uv.lock analyses ran with, under the data folder (environments/), so an old analysis can be rebuilt.', search: 'stored locks environments rebuild',
      value: `<span class="st-text">${env.stored_locks.length}</span>` }));
  }
  return groups;
}

// ------------------------------------------------------------------ a run's record (Files tab)
export async function loadRunEnvironment(el, runId, api) {
  if (!el) return;
  try {
    const r = await api(`/api/runs/${encodeURIComponent(runId)}/environment`);
    el.innerHTML = runEnvironmentHtml(r);
  } catch (e) { el.innerHTML = `<p class="hint">Environment: ${esc(e.message)}</p>`; }
}

export function runEnvironmentHtml(r) {
  if (!r.recorded) {
    return `<section class="env-run"><h3>Environment</h3><p class="hint">This analysis was made before BioManager Analyst recorded its environment: its package versions are not known.${r.check && r.check.level === 'refuse' ? ` ${esc(r.check.message)}` : ''}</p></section>`;
  }
  const s = r.record || {}, b = r.benchanalyst || {}, rb = r.rebuild || {};
  const used = Object.entries(r.backends_used || {}).map(([k, d]) => `<span class="env-chip on">${esc(k.replace('scrna.clustering', 'clustering').replace('ihc.segmentation', 'segmentation'))}: ${esc((d && (d.value || d.model || d.detail)) || d)}</span>`).join('');
  const lvl = (r.check || {}).level;
  const state = { same: ['env-ok', 'Same environment here'], info: ['env-ok', 'Differs here, not in what the analysis used'], warn: ['env-bad', 'Changed here: a replay asks first'],
    refuse: ['env-bad', 'Cannot be replayed here'], unknown: ['', ''] }[lvl] || ['', ''];
  const pk = Object.entries(r.tool_packages || {}).filter(([, v]) => v).map(([k, v]) => `${k} ${v}`).join(', ');
  return `<section class="env-run"><h3>Environment</h3>
    <dl class="env-dl"><dt>uv.lock</dt><dd><span class="mono" title="${esc(s.lock_sha256 || '')}">${esc(short(s.lock_sha256, 16))}…</span>${s.matches_lock === false ? ' <span class="env-bad">installed set did not match</span>' : ''}</dd>
      <dt>Installed set</dt><dd class="mono">${esc(short(s.installed_sha256, 16))}…</dd>
      <dt>Python</dt><dd>${esc(s.python)}${r.platform ? `, ${esc(r.platform.system)} ${esc(r.platform.machine)}` : ''}</dd>
      <dt>BioManager Analyst</dt><dd>${esc(b.version || '')}${b.commit ? `, <span class="mono">${esc(short(b.commit))}</span>` : ''}</dd>
      ${used ? `<dt>Backends</dt><dd><span class="env-chips">${used}</span></dd>` : ''}
      ${pk ? `<dt>Packages used</dt><dd class="env-pk">${esc(pk)}</dd>` : ''}
      ${state[1] ? `<dt>Here</dt><dd><span class="${state[0]}">${esc(state[1])}</span></dd>` : ''}</dl>
    ${r.replay ? `<p class="hint">A replay of ${esc(r.replay.source)}${r.replay.confirmed ? ', run after the scientist confirmed the differences' : ''}: ${esc((r.replay.differences || []).filter((d) => d.level !== 'info').map((d) => d.message).join(' ') || 'same packages and backends')}</p>` : ''}
    ${rb.command ? `<div class="env-rebuild"><p class="hint">Rebuild this environment (in a terminal; replace &lt;dir&gt; with a new folder)${rb.commit ? ', then check out the BioManager Analyst commit it ran with' : ''}:</p>${cmd(rb.command)}${rb.checkout ? cmd(rb.checkout) : ''}</div>` : ''}
  </section>`;
}

// ------------------------------------------------------------------ a workflow package's environment (import preview)
export function importEnvironmentHtml(e) {
  const sec = (body, note = '') => `<section class="wfe-group" id="gal-sec-env"><h3>Environment</h3><div class="wfe-list">${body}</div>${note ? `<p class="wfe-note">${note}</p>` : ''}</section>`;
  if (!e) return sec('<p class="wfe-row wfe-help">The package does not say which environment it was made in (made before BioManager Analyst recorded environments): a replay cannot check its package versions.</p>');
  const line = (label, value, help = '', bad = false) => `<div class="wfe-row"><div class="wfe-label"><span class="wfe-name-s">${esc(label)}</span>${help ? `<span class="wfe-help">${help}</span>` : ''}</div><span class="${bad ? 'env-bad' : 'st-text'}">${value}</span></div>`;
  const rows = [line('uv.lock', `<span class="mono">${esc(short(e.lock_sha256, 12))}</span>`, e.same_lock ? 'the same lock as this computer' : `this computer: ${esc(short(e.lock_here, 12))}`, !e.same_lock && !!e.lock_sha256)];
  for (const x of e.extras || []) rows.push(line(`Extra: ${x.name}`, x.present ? '✓ installed here' : 'missing here', '', !x.present));
  for (const b of e.backends || []) {
    rows.push(line(b.name.replace('scrna.clustering', 'Clustering').replace('ihc.segmentation', 'Segmentation').replace(/^celltypist\.model:?/, 'CellTypist model '),
      `${esc(b.value)}${b.version ? ` ${esc(b.version)}` : ''}, ${b.present ? '✓ here' : 'missing here'}`, '', !b.present));
  }
  const pins = Object.entries(e.pins || {});
  if (pins.length) rows.push(line('Pins', esc(pins.map(([k, v]) => `${k} = ${v}`).join(', ')), 'a guided run asks (or stops in batch) when a pinned backend is missing'));
  const diff = e.different_packages || [];
  rows.push(line('Package versions', diff.length ? `${diff.length} differ here` : 'the same here', diff.length ? esc(diff.slice(0, 8).join(', ')) + (diff.length > 8 ? ' …' : '') : '', diff.length > 0));
  const note = e.install ? `To add what is missing, run in a terminal: ${cmd(e.install)}` : (e.missing || []).length ? 'Some of what it used cannot be installed from the lock: replays of it are refused here.' : 'This computer has everything it needs.';
  return sec(rows.join(''), note);
}

// ------------------------------------------------------------------ the replay confirmation
// call(allow) makes the request; on a 409 carrying an environment check it shows the differences and, after the
// scientist confirms, calls again with allow = true. A refusal (a missing backend) shows the install command only.
export async function withEnvConfirm(call) {
  try { return await call(false); } catch (e) {
    const chk = e && e.data && e.data.environment;
    if (!chk) throw e;
    const ok = await confirmDialog(chk, !!e.data.can_confirm);
    if (!ok) { const c = new Error('Not replayed: the environment changed.'); c.cancelled = true; throw c; }
    return call(true);
  }
}

export function confirmDialog(chk, canConfirm) {
  return new Promise((resolve) => {
    const dlg = document.createElement('dialog');
    dlg.className = 'env-dialog'; dlg.id = 'env-dialog';
    dlg.setAttribute('aria-labelledby', 'env-dlg-title');
    const items = (chk.items || []).filter((i) => i.level !== 'info');
    const info = (chk.items || []).filter((i) => i.level === 'info');
    const rows = (list) => list.map((i) => `<tr class="lvl-${esc(i.level)}"><th scope="row">${esc(i.what)}</th><td>${esc(i.recorded ?? '–')}</td><td>${esc(i.current ?? '–')}</td></tr>
      ${i.install ? `<tr class="env-install"><td colspan="3">${cmd(i.install)}</td></tr>` : ''}`).join('');
    // no <form method="dialog">: the app's CSP (form-action 'none') blocks its submission, so the buttons close it
    dlg.innerHTML = `<div class="env-card">
      <h2 id="env-dlg-title">${canConfirm ? 'The environment changed since this analysis ran' : 'This analysis cannot be replayed here'}</h2>
      <p>${canConfirm ? 'These differences can change its numbers. Replay anyway? The new version records both environments.' : 'Replaying it here would use another method without saying so. Install what is missing (the command below, in a terminal), then try again.'}</p>
      <table class="env-diff"><thead><tr><th>What</th><th>When it ran</th><th>Here</th></tr></thead><tbody>${rows(items)}</tbody></table>
      ${info.length ? `<details class="env-more"><summary>${info.length} other difference${info.length === 1 ? '' : 's'} (do not change the numbers)</summary><ul class="env-list">${info.map((i) => `<li>${esc(i.message)}</li>`).join('')}</ul></details>` : ''}
      <div class="row env-actions">${canConfirm ? '<button type="button" class="btn primary" data-env-answer="yes" data-env-confirm="1">Replay anyway</button>' : ''}<button type="button" class="btn" data-env-answer="no">${canConfirm ? 'Cancel' : 'Close'}</button></div></div>`;
    document.body.appendChild(dlg);
    dlg.addEventListener('click', (e) => { const b = e.target.closest('[data-env-answer]'); if (b) dlg.close(b.dataset.envAnswer); });
    dlg.addEventListener('close', () => { const v = dlg.returnValue === 'yes'; dlg.remove(); resolve(v); });
    dlg.showModal();
    const first = dlg.querySelector('[data-env-answer]'); if (first) first.focus();
  });
}

document.addEventListener('click', async (e) => {
  const c = e.target.closest && e.target.closest('[data-env-copy]');
  if (!c) return;
  e.preventDefault();
  try { await navigator.clipboard.writeText(c.dataset.envCopy); c.textContent = 'Copied'; } catch { c.textContent = 'Select and copy'; }
  setTimeout(() => { c.textContent = 'Copy'; }, 1600);
});
