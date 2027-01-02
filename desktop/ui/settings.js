// Settings as grouped lists (redesign option 8A): a short list of categories, each a few grouped rows with the label on
// the left and the value on the right, rare settings under "Advanced", and a search box that filters rows across all
// categories. Plain ES module; app.js calls window.BASettings.render() and lends its helpers through window.BA.
//
// Every setting the old page had is a row here: the model provider and local endpoint, the lab's analysis settings
// (each saved on change through PUT /api/settings, which pins it for every analysis), the figure defaults, the theme,
// and the analysis engine (data folder, Python environment, log) in the desktop app.

import { connectionHtml, connection as bmConnection } from './biomanager.js';
import { galleryGroup } from './gallery.js';      // Lab › Community gallery: the sources of the Workflows page's gallery
import { aboutGroups } from './environment.js';  // About › Environment: Python, the lock, extras, backends (environment.py)
import { decideGroups } from './whodecides.js';  // Analysis › Who decides: per kind of decision, and per assay
import { notifyGroups } from './attention.js';   // Notifications: alerts when an analysis needs you, bring to front
import { groupTabsHtml, stripGridHtml } from './palettestrip.js';   // Figures › Palette as strips
import { connectionGroups, loadConnections } from './connections.js';   // Storage and servers: NAS shares, SSH compute servers
import { pageHead } from './lib/toolbar.js';   // the page toolbar: title, line, actions, one primary (P2.5)

const BA = () => window.BA;
const CATS = [['model', 'Model', 'monitor'], ['analysis', 'Analysis', 'sliders-horizontal'], ['figures', 'Figures', 'image'],
  ['lab', 'Lab', 'folder'], ['storage', 'Storage and servers', 'hard-drive'], ['biomanager', 'BioManager', 'biomanager'], ['privacy', 'Privacy', 'lock'], ['appearance', 'Appearance', 'paintbrush'], ['notifications', 'Notifications', 'bell'],
  ['about', 'About', 'info']];
export const SETTINGS_PAGES = CATS;     // ⌘K offers each page (omnibox.js)
const OLD_TABS = { advanced: 'lab' };          // the old page's tab names that moved
const S = { layout: null, settings: null, lab: null, q: '', open: {}, env: null, envError: null, envLoading: false };

const ASSAY_OF = { flow: 'Flow cytometry', scrna: 'Single-cell RNA-seq', ihc: 'Images', elisa: 'ELISA', qpcr: 'qPCR',
  platereader: 'Plate reader', westernblot: 'Western blot', gel: 'DNA gels', agent: 'Analyses' };
ASSAY_OF.survival = 'Survival / tumour growth';             // survival / tumour growth

// ------------------------------------------------------------------ row builders
function row({ key, label, help = '', value, cls = '', search = '' }) {
  const { esc } = BA();
  return { key, search: `${label} ${help} ${search}`.toLowerCase(),
    html: `<div class="st-row ${cls}" data-row="${esc(key)}"><div class="st-label"><span class="st-name">${esc(label)}</span>${help ? `<span class="st-help" title="${esc(help)}">${esc(help)}</span>` : ''}</div>
      <div class="st-value">${value}</div></div>` };
}

function toggle(name, on, attrs = '') {
  return `<label class="st-switch"><input type="checkbox" role="switch" ${on ? 'checked' : ''} ${attrs} aria-label="${BA().esc(name)}"><span class="st-track" aria-hidden="true"></span></label>`;
}

// readable names for choices whose stored values are keys (figure formats keep the journals' keys)
const CHOICE_LABELS = { 'figures.journal': { nature: 'Compact, 5–7 pt, a b c (Nature’s rules)', cell: 'Standard, 6–8 pt, A B C (Cell Press’s rules)',
  science: 'Narrow column, 57 mm (Science’s rules)', sciadv: 'Myriad sans, 8 pt (Science Advances’ rules)',
  plos: 'Large type, 8–12 pt (PLOS rules)', poster: 'Poster, 12–24 pt (app sizes)' } };

// what an unset choice means, for the settings the figures read
const UNSET_WORDS = { 'figures.journal': 'Default (Standard)', 'figures.palette': 'Default (Okabe–Ito)', 'figures.show_as': 'Automatic',
  'figures.error': 'Default (SD)' };
const choiceName = (s, c) => (CHOICE_LABELS[s.key] || {})[c] || (s.choice_labels || {})[c] || c;

// Figures › Palette: the same compact strips as the Figures editor's Colours (palettestrip.js), in its groups
function paletteControl(s) {
  const { esc } = BA();
  const cur = s.pinned ? s.value : 'colorblind';
  const pals = s.palettes || [];
  const groups = s.palette_groups || [];
  const curGroup = (pals.find((p) => p.key === cur) || {}).group;
  const tab = S.palTab || curGroup || (groups[0] || {}).key;
  const items = pals.filter((p) => p.group === tab).map((p) => ({ p, selected: p.key === cur,
    data: `data-spal="${esc(p.key)}"`, note: !s.pinned && p.key === 'colorblind' ? 'default' : '' }));
  return `<div class="st-pal">${groupTabsHtml(esc, groups.map((g) => ({ ...g, mark: g.key === curGroup && g.key !== tab })), tab, 'data-spaltab')}
    ${stripGridHtml(esc, items, { label: 'Palette new figures start in' })}</div>`;
}

function settingControl(s) {
  const { esc } = BA();
  if (s.key === 'figures.palette' && (s.palettes || []).length) return paletteControl(s);
  const v = s.pinned ? s.value : null;
  const attrs = `data-skey="${esc(s.key)}" aria-label="${esc(s.label)}"`;
  if (s.type === 'boolean' && s.default !== null && s.default !== undefined) return toggle(s.label, s.value === true, `data-skey="${esc(s.key)}" data-default="${s.default}"`);
  if (s.type === 'boolean') {
    return `<select ${attrs}><option value="">The agent decides</option><option value="true" ${v === true ? 'selected' : ''}>On</option><option value="false" ${v === false ? 'selected' : ''}>Off</option></select>`;
  }
  if (s.type === 'choice') {
    const dflt = UNSET_WORDS[s.key] && s.default == null ? UNSET_WORDS[s.key] : s.default == null ? 'The agent decides' : `Default (${s.default})`;
    return `<select ${attrs}><option value="">${esc(dflt)}</option>${s.choices.map((c) => `<option value="${esc(c)}" ${v === c ? 'selected' : ''}>${esc(choiceName(s, c))}</option>`).join('')}</select>`;
  }
  const num = (s.type === 'number' || s.type === 'integer') && s.key !== 'ihc.positive_threshold';
  const ph = s.default == null ? 'agent decides' : `default ${s.default}`;
  return `<span class="st-input"><input type="${num ? 'number' : 'text'}" ${num ? `step="${s.type === 'integer' ? 1 : 'any'}"` : ''} ${s.min != null ? `min="${s.min}"` : ''} ${s.max != null ? `max="${s.max}"` : ''}
    ${attrs} value="${v == null ? '' : esc(v)}" placeholder="${esc(ph)}">${s.unit ? `<span class="st-unit">${esc(s.unit)}</span>` : ''}</span>`;
}

function settingRow(s, place) {
  const { esc } = BA();
  const reset = s.pinned ? `<button type="button" class="st-reset" data-sreset="${esc(s.key)}" title="Back to the default: ${esc(s.default == null ? 'the agent decides' : String(s.default))}">Reset</button>` : '';
  return row({ key: s.key, label: s.label, help: s.help, cls: `${s.pinned ? 'pinned' : ''} ${s.key === 'figures.palette' ? 'st-palrow' : ''}`,
    search: `${s.key} ${place.group} ${ASSAY_OF[s.assay] || ''} ${s.tool || ''}`,
    value: `${reset}${settingControl(s)}<span class="st-saved" aria-live="polite"></span>` });
}

// ------------------------------------------------------------------ the categories: [{group, advanced, rows}]
function labGroups(cat) {
  const lay = S.layout, list = S.settings || [];
  if (!lay) return [];
  const by = {};
  for (const s of list) {
    const place = lay.rows[s.key];
    if (!place || place.category !== cat) continue;
    const k = `${place.advanced ? 1 : 0}|${place.group}`;
    (by[k] ||= { group: place.group, advanced: place.advanced, rows: [], order: place.order }).rows.push([place.order, settingRow(s, place)]);
  }
  return Object.values(by).sort((a, b) => a.order - b.order).map((g) => ({ ...g, rows: g.rows.sort((a, b) => a[0] - b[0]).map((r) => r[1]) }));
}

function modelGroups() {
  const { esc, icon, state, APP_NAME, PROVIDER_ICON } = BA();
  const P = state.providers || { providers: [] };
  const c = state.config || {};
  const prov = (P.providers || []).map((p) => {
    const chosen = p.id === P.current;
    const right = `${chosen ? `<span class="st-chosen">${icon('check', 15)}Default</span>` : p.status === 'ready' ? `<button type="button" class="btn small" data-provider="${esc(p.id)}">Make default</button>` : ''}
      ${p.can_sign_in ? `<button type="button" class="btn small" data-signin="${esc(p.id)}">Sign in</button>` : ''}`;
    const state_ = `${p.status === 'ready' ? '●' : p.status === 'signed_out' ? '○' : '!'} ${p.status_word}`;
    const detail = String(p.detail || '').replace(/\.\s*$/, '');
    const desc = p.id === 'local' ? `${p.base_url || ''}${detail ? `, ${detail}` : ''}` : `${detail}${detail ? '. ' : ''}${p.note || ''}`;
    return row({ key: `provider.${p.id}`, label: p.name, help: `${state_}${desc ? `, ${desc}` : ''}`, cls: `provider st-provider ${chosen ? 'on' : ''}`,
      search: 'model provider who runs local claude codex', value: `<span class="st-ic">${icon(PROVIDER_ICON[p.id] || 'monitor', 18)}</span>${right}` });
  });
  const endpoint = [
    row({ key: 'endpoint.url', label: 'Endpoint URL', help: 'An OpenAI-compatible server (SGLang, vLLM, Ollama) on this machine or the lab network.', search: 'local endpoint server address base url',
      value: `<input type="text" class="st-wide" form="endpoint-form" id="s-url" name="base_url" value="${esc(c.base_url || '')}" aria-label="Endpoint URL">` }),
    row({ key: 'endpoint.model', label: 'Model name', help: 'As the server lists it.', search: 'local endpoint model name',
      value: `<input type="text" class="st-wide" form="endpoint-form" id="s-model" name="model" value="${esc(c.model || '')}" aria-label="Model name">` }),
    row({ key: 'endpoint.save', label: 'Check', help: 'Saved as you change it, then checked; new analyses and chats use it. Public addresses and port 30000 are refused.', search: 'local endpoint check save',
      value: `<form id="endpoint-form" class="st-inline-form"><button type="button" class="btn small" data-act="check-settings">Check again</button></form><span class="endpoint-state" id="settings-endpoint"></span>` }),
  ];
  const limits = [
    row({ key: 'model.context', label: 'Context window', help: 'Tokens of the conversation the agent keeps (server setting).', search: 'context tokens',
      value: `<span class="st-text">${esc(c.context_tokens != null ? String(c.context_tokens) : '–')}</span>` }),
  ];
  const adv = labGroups('model');
  // the one model picker is the AI window's model button; here is what it starts from
  return [{ group: 'Who runs the analyses by default', rows: prov.map((r) => r) },
    { group: 'Local endpoint', rows: endpoint },
    ...adv.map((g) => ({ ...g, rows: g.advanced ? [...g.rows, ...limits] : g.rows })),
    { group: 'Keys', rows: [row({ key: 'model.keys', label: 'API keys', help: `${APP_NAME} never stores a model's API keys; Claude Code and Codex use their own sign-in. (Your BioManager token is kept on this computer, readable by you only: Settings → BioManager.)`, search: 'api key secret', value: '<span class="st-text">Never stored</span>' })] }];
}

function figuresGroups() {
  // the lab settings new figures read (figstyle.py, figures.load_style): format, palette, "Show data as", error bars,
  // "ns"; each figure can still change them in the Figures editor, and "Use this next time?" offers to set them there
  const n = (S.styles || []).length;
  return [...labGroups('figures'), { group: 'Lab styles', rows: [
    row({ key: 'fig.styles', label: 'Lab styles', help: 'A figure’s look kept by name: save one in the Figures editor (Colours › Save this look as a lab style) and apply it to any analysis.',
      search: 'lab style look palette colours reuse match', value: `<span class="st-text">${n ? `${n} saved` : 'None yet'}</span>` })] }];
}

// the choices kept from "Use this next time?" (keep.py): who, when, from which analysis, old → new, with Undo
function keptGroup() {
  const { esc } = BA();
  const items = (S.kept || []).slice(0, 25);
  const when = (t) => new Date(t * 1000).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
  const rows = items.map((e) => row({ key: `kept.${e.id}`, cls: e.undone ? 'kept-undone' : '', label: e.what || e.label || 'A kept choice',
    help: `${e.who || ''}, ${when(e.t)}${e.analysis_name ? `, from ${e.analysis_name}` : ''}${e.undone ? `, undone: ${e.undone.note || ''}` : ''}`,
    search: `kept choices history undo ${e.what || ''} ${e.analysis_name || ''}`,
    value: e.undone ? '<span class="st-text">Undone</span>' : `<button type="button" class="btn small" data-keep-undo="${esc(e.id)}">Undo</button>` }));
  return { group: 'Kept choices', rows: rows.length ? rows : [row({ key: 'kept.none', label: 'Nothing kept yet', search: 'kept choices',
    help: 'When you change a figure, a gate or the labels, “Use this next time?” offers to keep it as a lab default or in a workflow. What you keep is listed here, with Undo.',
    value: '' })] };
}

function labCatGroups() {
  const { esc, state, DESKTOP } = BA();
  const c = state.config || {}, b = state.backend || {}, ds = S.desktop || {};
  const exps = (state.experiments || []).length;
  const link = (href, text) => `<a class="st-link" href="${href}">${esc(text)}</a>`;
  const main = [
    row({ key: 'lab.home', label: 'Data folder', help: 'Analyses, uploads and the lab knowledge base. Shared with benchanalyst web.', search: 'data folder home directory', value: `<span class="st-text mono st-path">${esc(c.home || b.home || '')}</span>` }),
    row({ key: 'lab.projects', label: 'Projects', help: 'Folders BioAnalyst scans for experiments; nothing is copied or moved.', search: 'projects folders share nas', value: link('#/projects', 'Open') }),
    row({ key: 'lab.workflows', label: 'Saved workflows', help: 'Analysis plans the lab reuses.', search: 'workflows', value: link('#/workflows', 'Open') }),
    row({ key: 'lab.kb', label: 'Lab knowledge base', help: 'Finished analyses are filed here; the AI window on Home answers across the lab from it.', search: 'knowledge base chat experiments ask lab',
      value: link('#/home', exps ? `${exps} experiment${exps > 1 ? 's' : ''}` : 'Ask on Home') }),
  ];
  const engine = [
    row({ key: 'engine.status', label: 'Status', search: 'engine backend status', value: DESKTOP ? `<span class="st"><span class="dot ${esc(b.status)}"></span>${esc(b.status || '')}</span>${b.error ? ` <span class="unhandled">${esc(b.error)}</span>` : ''}` : '<span class="st-text">Served by benchanalyst web</span>' }),
    row({ key: 'engine.address', label: 'Address', search: 'engine server address url port', value: `<span class="st-text mono">${esc(state.api)}</span>` }),
  ];
  if (DESKTOP) {
    engine.push(
      row({ key: 'engine.process', label: 'Process', search: 'pid restarts', value: `<span class="st-text">${b.pid ? `pid ${esc(b.pid)}` : '–'}${b.restarts ? `, restarted ${esc(b.restarts)}×` : ''}</span>` }),
      row({ key: 'engine.venv', label: 'Python environment', help: "Leave empty to use the project's .venv. BENCHANALYST_VENV overrides this.", search: 'python venv environment',
        value: `<input type="text" class="st-wide" id="s-venv" value="${esc(ds.venv || '')}" placeholder="${esc(b.venv || 'project/.venv')}" aria-label="Python environment">` }),
      row({ key: 'engine.home', label: 'Data folder (desktop)', help: 'Where the desktop app keeps analyses; restart to apply.', search: 'data folder home',
        value: `<input type="text" class="st-wide" id="s-home" value="${esc(ds.home || '')}" placeholder="~/.benchanalyst" aria-label="Data folder">` }),
      row({ key: 'engine.actions', label: 'Engine', help: `The two fields above are saved as you change them and used from the next restart. ${b.log_path || ''}`, search: 'restart log',
        value: '<button type="button" class="btn small" data-act="restart">Restart</button><button type="button" class="btn small" data-act="open-log">Open log</button>' }));
  }
  const gallery = galleryGroup(row, S.gallery);
  return [{ group: 'Where your work lives', rows: main }, ...(gallery ? [gallery] : []), keptGroup(), { group: 'Analysis engine', advanced: true, rows: engine, extra: DESKTOP ? '<pre class="log" id="log-tail">Loading log…</pre>' : '' }];
}

function privacyGroups() {
  const { esc, state, APP_NAME } = BA();
  const P = state.providers || { providers: [] };
  const cur = (P.providers || []).find((p) => p.id === P.current);
  const c = state.config || {};
  return [{ group: 'What leaves this computer', rows: [
    row({ key: 'privacy.provider', label: 'Analyses run on', help: cur ? cur.note || '' : '', search: 'provider data leaves computer cloud',
      value: `<span class="st-text">${esc(cur ? cur.name : 'Local model')}${cur && cur.leaves_computer ? ', leaves this computer' : ', stays local'}</span>` }),
    row({ key: 'privacy.endpoints', label: 'Model endpoints', help: 'Only this machine or the lab network: public addresses are refused, and so are the reserved ports.', search: 'endpoint public address port refused',
      value: `<span class="st-text">Local only${(c.reserved_ports || []).length ? `, ports ${esc(c.reserved_ports.join(', '))} refused` : ''}</span>` }),
    row({ key: 'privacy.keys', label: 'API keys', help: `${APP_NAME} never stores API keys.`, search: 'api key secret', value: '<span class="st-text">Never stored</span>' }),
    row({ key: 'privacy.data', label: 'Your data', help: 'Analyses, uploads and the knowledge base stay in the data folder; project folders are read where they are.', search: 'data stays local folder',
      value: `<span class="st-text">Stays in the data folder</span>` }),
  ] }];
}

function appearanceGroups() {
  const { prefs, icon } = BA();
  const th = prefs.get('theme', 'system');
  const rail = !!document.querySelector('#shell.rail');
  return [{ group: 'Look', rows: [
    row({ key: 'appearance.theme', label: 'Theme', help: 'Figures keep their print colours in both themes.', search: 'theme dark light system mode',
      value: `<div class="seg small" role="group" aria-label="Theme">${[['system', 'System', 'monitor'], ['light', 'Light', 'sun'], ['dark', 'Dark', 'moon']].map(([k, l, ic]) => `<button type="button" data-pref="theme" data-val="${k}" class="${k === th ? 'on' : ''}">${icon(ic, 14)} ${l}</button>`).join('')}</div>` }),
    row({ key: 'appearance.rail', label: 'Compact sidebar', help: 'Show the sidebar as a rail of icons.', search: 'sidebar rail compact collapse', value: toggle('Compact sidebar', rail, 'data-rail="1"') }),
  ] }];
}

// BioManager › Connection: the lab's BioManager (biomanager.js draws the card, connects and disconnects)
function biomanagerGroups() {
  return [{ group: 'Connection', rows: [{ key: 'biomanager.connection', search: 'biomanager lab database token address server connect experiments',
    html: `<div class="st-row st-wide bm-settings">${connectionHtml(S.bm)}</div>` }] }];
}

function groupsOf(cat) {
  if (cat === 'model') return modelGroups();
  if (cat === 'analysis') return [...decideGroups(row, S.who), ...labGroups('analysis')];
  if (cat === 'figures') return figuresGroups();
  if (cat === 'lab') return labCatGroups();
  if (cat === 'storage') return connectionGroups(row);
  if (cat === 'biomanager') return biomanagerGroups();
  if (cat === 'privacy') return privacyGroups();
  if (cat === 'about') return aboutGroups(row, S.env, S.envError);
  if (cat === 'notifications') return notifyGroups(row);
  return appearanceGroups();
}

// About › Environment reads the installed packages and the lock (a fraction of a second): only when shown
async function loadEnvironment(force = false) {
  if (S.envLoading || (S.env && !force)) return;
  S.envLoading = true;
  try { S.env = await BA().api('/api/environment'); S.envError = null; } catch (e) { S.envError = e.message || String(e); }
  S.envLoading = false;
  if (BA().state.route.view === 'settings') drawPaneKeepFocus();
}

// ------------------------------------------------------------------ drawing
function groupHtml(g, prefix = '') {
  const { esc } = BA();
  return `<section class="st-group"><h3>${prefix ? `<span class="st-crumb">${esc(prefix)} › </span>` : ''}${esc(g.group)}</h3><div class="st-list">${g.rows.map((r) => r.html).join('')}</div>${g.extra || ''}</section>`;
}

function catHtml(cat) {
  const { esc, icon } = BA();
  const gs = groupsOf(cat);
  const main = gs.filter((g) => !g.advanced), adv = gs.filter((g) => g.advanced);
  const label = CATS.find(([k]) => k === cat)[1];
  const advWords = adv.flatMap((g) => g.rows.map((r) => r.html.match(/st-name">([^<]+)/)?.[1] || '')).slice(0, 3).join(', ');
  return `<h2 class="st-title">${esc(label)}</h2>${main.map((g) => groupHtml(g)).join('')}
    ${adv.length ? `<details class="st-adv" data-adv="${cat}" ${S.open[cat] ? 'open' : ''}><summary>${icon('chevron-right', 15)}Advanced<span class="st-adv-hint">${esc(advWords)}${adv.reduce((n, g) => n + g.rows.length, 0) > 3 ? '…' : ''}</span></summary>
      ${adv.map((g) => groupHtml(g)).join('')}</details>` : ''}`;
}

function searchHtml(q) {
  const { esc } = BA();
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const out = [];
  let n = 0;
  for (const [cat, label] of CATS) {
    for (const g of groupsOf(cat)) {
      const rows = g.rows.filter((r) => words.every((w) => r.search.includes(w)));
      if (rows.length) { out.push(groupHtml({ ...g, rows, extra: '' }, label + (g.advanced ? ' › Advanced' : ''))); n += rows.length; }
    }
  }
  return `<h2 class="st-title">${n} setting${n === 1 ? '' : 's'} matching “${esc(q)}”</h2>${out.join('') || '<p class="empty">No setting matches. Try a word from its name or what it does.</p>'}`;
}

function drawPane() {
  const pane = document.querySelector('#st-pane');
  if (!pane) return;
  const cat = currentCat();
  if ((cat === 'about' || S.q.trim()) && !S.env && !S.envError) loadEnvironment();
  pane.innerHTML = S.q.trim() ? searchHtml(S.q.trim()) : catHtml(cat);
  document.querySelectorAll('#st-nav a[data-cat]').forEach((a) => {
    const on = !S.q.trim() && a.dataset.cat === cat;
    a.classList.toggle('on', on);
    if (on) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  });
  if (BA().DESKTOP && pane.querySelector('#log-tail')) {
    BA().invoke('read_backend_log', { maxBytes: 6000 }).then((t) => { const el = document.querySelector('#log-tail'); if (el) el.textContent = t || '(empty)'; })
      .catch((e) => { const el = document.querySelector('#log-tail'); if (el) el.textContent = String(e); });
  }
}

function currentCat() {
  const t = BA().state.route.tab;
  const k = OLD_TABS[t] || t;
  return CATS.some(([c]) => c === k) ? k : 'model';
}

async function render() {
  const { api, state, esc, icon, DESKTOP, invoke, loadProviders, toast } = BA();
  if (OLD_TABS[state.route.tab]) S.open[OLD_TABS[state.route.tab]] = true;
  const first = !document.querySelector('#st-page');
  if (first) {
    BA().main().innerHTML = `<div class="page st-page" id="st-page">${pageHead({ title: 'Settings' })}
      <div class="st-shell"><nav class="st-nav" id="st-nav" aria-label="Settings categories">
        <div class="st-search">${icon('search', 15)}<input type="search" id="st-search" placeholder="Search settings" aria-label="Search settings" value="${esc(S.q)}"></div>
        ${CATS.map(([k, l, ic]) => `<a href="#/settings/${k}" data-cat="${k}">${icon(ic, 16)}<span>${l}</span></a>`).join('')}</nav>
        <div class="st-pane" id="st-pane"><p class="empty">Loading…</p></div></div></div>`;
  }
  try {
    const [cfg, lay, st, kept, styles, gal, who] = await Promise.all([api('/api/config').catch(() => null), S.layout ? Promise.resolve(S.layout) : api('/api/settings/layout'),
      api('/api/settings'), api('/api/keep/log').catch(() => ({ entries: [] })), api('/api/figure-styles').catch(() => ({ styles: [] })),
      api('/api/gallery/sources').catch(() => null), api('/api/whodecides').catch(() => null), loadProviders(first)]);
    S.bm = await bmConnection(true).catch(() => null);
    if (cfg) state.config = cfg;
    S.layout = lay; S.settings = st.settings; S.lab = st.lab; S.kept = kept.entries; S.styles = styles.styles; S.gallery = gal; S.who = who;
    if (DESKTOP) { try { S.desktop = await invoke('get_settings'); } catch { S.desktop = {}; } }
    if (DESKTOP && currentCat() === 'storage') loadConnections(true);     // mounts and tunnels change outside the page
  } catch (e) { toast(String(e.message || e), true); }
  if (state.route.view !== 'settings') return;
  drawPane();
}

// ------------------------------------------------------------------ saving one row
async function saveSetting(key, value, el) {
  const { api, toast } = BA();
  const rowEl = el && el.closest('.st-row');
  try {
    const cur = (await api('/api/settings')).lab || {};
    const vals = { ...cur };
    if (value === '' || value === null || value === undefined) delete vals[key]; else vals[key] = value;
    const r = await api('/api/settings', { method: 'PUT', json: { values: vals } });
    S.lab = r.lab; S.settings = r.settings;
    const label = (S.settings.find((s) => s.key === key) || {}).label || key;
    drawPaneKeepFocus(key);
    const saved = document.querySelector(`.st-row[data-row="${CSS.escape(key)}"] .st-saved`);
    if (saved) { saved.textContent = 'Saved'; setTimeout(() => { saved.textContent = ''; }, 1800); }
    toast(value === '' || value === null || value === undefined ? `${label}: back to the default.` : `${label} saved as the lab default.`);
  } catch (err) {
    toast(String(err.message || err), true);
    drawPaneKeepFocus(key);
    if (rowEl) rowEl.classList.add('st-failed');
  }
}
function drawPaneKeepFocus() {
  const pane = document.querySelector('#st-pane');
  const keep = pane ? pane.scrollTop : 0;
  drawPane();
  if (pane) pane.scrollTop = keep;
}

async function saveEngine() {
  const { invoke, toast } = BA();
  try {
    const s = await invoke('get_settings');
    await invoke('save_settings', { settings: { ...s, venv: document.getElementById('s-venv').value.trim() || null,
      home: document.getElementById('s-home').value.trim() || null } });
    toast('Saved. Restart the engine to use it.', false, { action: { label: 'Restart', run: () => invoke('restart_backend') } });
  } catch (err) { toast(String(err.message || err), true); }
}
document.addEventListener('change', (e) => {
  const t = e.target;
  if (!t.closest || !t.closest('#st-page')) return;
  if (t.dataset.skey) {
    if (t.type === 'checkbox') {
      const dflt = t.dataset.default === 'true';
      saveSetting(t.dataset.skey, t.checked === dflt ? '' : t.checked, t);
    } else saveSetting(t.dataset.skey, t.value.trim(), t);
    return;
  }
  // no Save buttons (BioManager's settings): the endpoint is saved and checked as it changes (app.js endpoint-form);
  // the engine's folders are saved for the next restart
  if (t.id === 's-url' || t.id === 's-model') { document.getElementById('endpoint-form')?.requestSubmit(); return; }
  if (t.id === 's-venv' || t.id === 's-home') { saveEngine(); return; }
  if (t.dataset.prefSelect) { BA().prefs.set(t.dataset.prefSelect, t.value); BA().toast('Saved: new figures start with this.'); return; }
  if (t.dataset.rail) { BA().prefs.set('rail', t.checked); BA().applyRail(); }
});
document.addEventListener('click', async (e) => {
  const u = e.target.closest('[data-keep-undo]');
  if (u && u.closest('#st-page')) {
    e.preventDefault();
    u.disabled = true;
    try {
      const r = await BA().api(`/api/keep/log/${encodeURIComponent(u.dataset.keepUndo)}/undo`, { method: 'POST' });
      BA().toast(`Undone: ${r.entry.undone.note}.`);
    } catch (err) { BA().toast(String(err.message || err), true); }
    return render();
  }
  const r = e.target.closest('[data-sreset]');
  if (r && r.closest('#st-page')) { e.preventDefault(); saveSetting(r.dataset.sreset, '', r); return; }
  const sp = e.target.closest('[data-spal]');
  if (sp && sp.closest('#st-page')) { e.preventDefault(); saveSetting('figures.palette', sp.dataset.spal, sp); return; }
  const st = e.target.closest('[data-spaltab]');
  if (st && st.closest('#st-page')) {
    e.preventDefault(); S.palTab = st.dataset.spaltab; drawPaneKeepFocus();
    document.querySelector(`[data-spaltab="${CSS.escape(S.palTab)}"]`)?.focus();
    return;
  }
  const er = e.target.closest('[data-env-refresh]');
  if (er && er.closest('#st-page')) { e.preventDefault(); er.disabled = true; loadEnvironment(true); return; }
  const a = e.target.closest('#st-nav a[data-cat]');
  if (a && S.q) {
    S.q = '';
    const s = document.querySelector('#st-search'); if (s) s.value = '';
    if (a.dataset.cat === currentCat()) { e.preventDefault(); drawPane(); }     // same hash: no route change to redraw
  }
});
document.addEventListener('toggle', (e) => {
  const d = e.target;
  if (d.classList && d.classList.contains('st-adv')) S.open[d.dataset.adv] = d.open;
}, true);
document.addEventListener('input', (e) => {
  if (e.target.id !== 'st-search') return;
  S.q = e.target.value;
  drawPane();
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && e.target.id === 'st-search' && S.q) { S.q = ''; e.target.value = ''; drawPane(); }
});
window.addEventListener('hashchange', () => { if (!location.hash.startsWith('#/settings')) S.q = ''; });

window.BASettings = { render, layoutState: S, redraw: drawPaneKeepFocus };
