// Inspector rows drawn from the figure system's details schema (figstyle.DETAILS): every detail that names an
// inspector "section" gets a row there, with its choices' own words ("names"), so a new look (open circles, tinted
// violins, paired lines, stacked histograms ...) needs no inspector code. The buttons use the inspector's own
// actions (data-fi="set" / "reset-k" with data-kind="detail"), so each change is a new version of the edit set and
// undo covers it.

// details that only mean something when the figure has such a panel
const NEEDS = {
  hist_layout: (E) => hasKind(E, 'histogram'),
  hist_highlight: (E) => hasKind(E, 'histogram'),
  volcano_labels: (E) => hasKind(E, 'volcano'),   // bulk RNA-seq / proteomics volcano plots
  // survival / tumour growth panels (figures_survival.py)
  growth_animals: (E) => hasKind(E, 'growth'),
  km_ci: (E) => hasKind(E, 'km'),
  km_risk: (E) => hasKind(E, 'km'),
};
function hasKind(E, kind) {
  return (E.S.data.panels || []).some((p) => (p.meta || {}).kind === kind);
}

function inForce(E, scope) {
  const d = {};
  for (const [k, s] of Object.entries(E.S.data.system.details || {})) d[k] = s.default;
  const det = E.S.edits.details || {};
  Object.assign(d, det['*'] || {});
  if (scope !== '*') Object.assign(d, det[scope] || {});
  return d;
}

export function schemaRows(E, section, scope = '*') {
  const { esc } = E.ctx;
  const d = inForce(E, scope);
  return Object.entries(E.S.data.system.details || {})
    .filter(([k, s]) => s.section === section && s.type === 'choice' && (!NEEDS[k] || NEEDS[k](E)))
    .map(([k, s]) => {
      const v = String(d[k]);
      const nondef = v !== String(s.default);
      return `<div class="fi-row ${nondef ? 'nondef' : ''}" data-schema="${esc(k)}"><span class="fi-lab">${esc(s.label)}</span>
        <div class="seg small fi-seg" role="group" aria-label="${esc(s.label)}">${s.choices.map((c) => `<button type="button" data-fi="set" data-kind="detail" data-k="${esc(k)}" data-v="${esc(c)}" data-scope="${esc(scope)}"
          class="${v === c ? 'on' : ''}" aria-pressed="${v === c}">${esc((s.names || {})[c] || c)}</button>`).join('')}</div>
        ${nondef ? `<button type="button" class="fi-reset" data-fi="reset-k" data-kind="detail" data-k="${esc(k)}" data-scope="${esc(scope)}" aria-label="Reset ${esc(s.label)}" title="Reset to the default"></button>` : ''}</div>`;
    }).join('');
}
