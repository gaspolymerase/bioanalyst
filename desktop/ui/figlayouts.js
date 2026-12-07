// The Layout picker (the seven Layouts boards): thumbnails of the layouts that fit this analysis's assay. Picking one
// asks the server to arrange the page (figlayouts.py): the panels in rows at the journal preset's width, filled
// from this analysis's stored panels, the slots it cannot fill drawn on the page with what is missing.

const GLYPH = {           // a small drawing per kind of slot, inside a 40 x 28 box
  dots: '<path d="M4 4v20h33" class="ax"/><circle cx="12" cy="18" r="1.6"/><circle cx="14" cy="16" r="1.6"/><path d="M9 16.5h8" class="k"/><circle cx="27" cy="10" r="1.6" class="b"/><circle cx="29" cy="8" r="1.6" class="b"/><path d="M24 9h8" class="k"/>',
  strip: '<rect x="2" y="6" width="9" height="9" class="o"/><rect x="15" y="6" width="9" height="9" class="o"/><rect x="28" y="6" width="9" height="9" class="o"/><path d="M11.5 10.5h3M24.5 10.5h3" class="k"/><circle cx="6" cy="11" r="2" class="d"/><circle cx="19" cy="10" r="2" class="d"/><circle cx="32" cy="10" r="2" class="d"/>',
  grid: '<rect x="4" y="3" width="10" height="10" class="o"/><rect x="17" y="3" width="10" height="10" class="o"/><rect x="4" y="15" width="10" height="10" class="o"/><rect x="17" y="15" width="10" height="10" class="o"/><circle cx="8" cy="7" r="2" class="d"/><circle cx="21" cy="8" r="2" class="d"/><circle cx="9" cy="20" r="2" class="d"/><circle cx="22" cy="19" r="2" class="d"/>',
  curve: '<path d="M4 4v20h33" class="ax"/><path d="M5 7c10 0 12 14 31 15" class="ln"/><path d="M5 9c8 0 14 10 31 13" class="ln b"/>',
  hist: '<path d="M4 4v20h33" class="ax"/><path d="M5 23c6-1 7-15 11-15s6 15 20 15" class="ln"/><path d="M8 23c6-1 9-11 14-11s6 11 14 11" class="ln b"/>',
  bars: '<path d="M4 4v20h33" class="ax"/><rect x="8" y="8" width="6" height="16" class="f"/><rect x="18" y="11" width="6" height="13" class="f b"/><rect x="28" y="6" width="6" height="18" class="f g"/>',
  table: '<path d="M4 6h32M4 12h32M4 18h32M4 24h32" class="k"/><circle cx="7" cy="9" r="1.4"/><circle cx="7" cy="15" r="1.4" class="b"/><circle cx="7" cy="21" r="1.4" class="g"/>',
  forest: '<path d="M8 8h14M12 14h16M6 20h10" class="ln"/><circle cx="15" cy="8" r="1.8"/><circle cx="20" cy="14" r="1.8" class="b"/><circle cx="11" cy="20" r="1.8" class="g"/>',
  blot: '<rect x="3" y="7" width="34" height="6" class="o"/><rect x="3" y="16" width="34" height="5" class="o"/><path d="M6 10h4M13 10h4M20 10h4M27 10h4M6 18.5h4M13 18.5h4M20 18.5h4M27 18.5h4" class="band"/>',
  image: '<rect x="3" y="5" width="10" height="10" class="img"/><rect x="15" y="5" width="10" height="10" class="img"/><rect x="27" y="5" width="10" height="10" class="img"/><circle cx="7" cy="9" r="1.5" class="m"/><circle cx="20" cy="11" r="1.5" class="gn"/><circle cx="31" cy="9" r="1.5" class="m"/><circle cx="33" cy="12" r="1.5" class="gn"/>',
  umap: '<circle cx="10" cy="10" r="4" class="d"/><circle cx="24" cy="8" r="4" class="d b"/><circle cx="18" cy="20" r="4" class="d g"/>',
  missing: '<path d="M10 14h20" class="k"/>',
};
const ROLE_GLYPH = {
  group: 'dots', groups_row: 'dots', paired: 'dots', superplot: 'dots', summary: 'dots', mfi: 'dots', counts: 'dots',
  quant: 'dots', density: 'dots', area: 'dots', blot_quant: 'dots', elisa_samples: 'dots', analytes: 'dots', fc_one: 'dots',
  genes: 'dots', time_point: 'dots', strategy: 'strip', representatives: 'grid', histogram: 'hist', composition: 'bars',
  composition_sc: 'bars', elisa_curve: 'curve', dose: 'curve', dose_table: 'table', forest: 'forest', time: 'curve',
  blot_strip: 'blot', tp_strip: 'blot', channels: 'image', objects: 'image', umap: 'umap', dotplot: 'grid',
};
const WIDTH = { single: 0.5, onehalf: 0.68, double: 1 };

function thumb(L, missing) {
  const W = 120, gap = 3;
  const pw = W * (WIDTH[L.width] || 1);
  const rowH = 30;
  const rows = L.rows.length ? L.rows : [[{ role: 'missing', w: 1 }]];
  const H = rows.length * (rowH + gap) + 4;
  let y = 2, body = '';
  rows.forEach((row) => {
    const many = row.length === 1 && row[0].many;
    const slots = many ? [row[0], row[0], row[0]].map((s) => ({ ...s, w: 1 / 3 })) : row;
    const tot = slots.reduce((a, s) => a + s.w, 0);
    let x = 2;
    for (const s of slots) {
      const w = (pw - gap * (slots.length - 1) - 4) * (s.w / tot);
      const miss = missing && missing.has(s.role);
      const g = GLYPH[ROLE_GLYPH[s.role] || 'dots'];
      body += `<g transform="translate(${x.toFixed(1)} ${y})"><rect width="${w.toFixed(1)}" height="${rowH}" rx="2" class="slot ${miss ? 'miss' : ''}"/>
        <svg x="1" y="1" width="${(w - 2).toFixed(1)}" height="${rowH - 2}" viewBox="0 0 40 28" preserveAspectRatio="xMidYMid meet" class="${miss ? 'miss' : ''}">${miss ? GLYPH.missing : g}</svg></g>`;
      x += w + gap;
    }
    y += rowH + gap;
  });
  return `<svg class="fl-thumb" viewBox="0 0 ${W} ${H}" aria-hidden="true"><rect x="0.5" y="0.5" width="${pw - 1}" height="${H - 1}" class="page"/>${body}</svg>`;
}

const FIT_WORDS = { fits: 'Fits', partial: 'Some slots empty', empty: 'Nothing to fill it', listed: 'Not built yet' };

export function layoutGallery(E) {
  const { esc } = E.ctx;
  const items = E.S.data.layouts || [];
  if (!items.length) return '<p class="hint">No layouts for this analysis yet.</p>';
  const cur = E.page().template;
  const boards = [...new Set(items.map((x) => x.board))];
  return `<div class="fl-gallery" role="list" aria-label="Layouts">${boards.map((b) => {
    const its = items.filter((x) => x.board === b);
    return `<div class="slabel">${esc(its[0].board_name)}</div><div class="fl-grid">${its.map((L) => {
      const miss = new Set();
      if (L.fit === 'partial' && L.rows) for (const r of L.rows) for (const s of r) if ((L.missing || []).some((m) => m && s.role && missingFor(s.role, m))) miss.add(s.role);
      const dis = L.fit === 'listed' || L.fit === 'empty';
      return `<button type="button" role="listitem" class="fl-card ${cur === L.id ? 'on' : ''} fit-${L.fit}" data-fl="${esc(L.id)}" ${dis ? 'aria-disabled="true"' : ''}
          title="${esc(L.use || '')}${L.missing && L.missing.length ? `\n${L.fit === 'listed' ? 'Needs' : 'Missing'}: ${L.missing.join('; ')}` : ''}">
        ${thumb(L, miss)}
        <span class="fl-name"><b>${esc(L.board_name.split(/[ ,]/)[0])} ${esc(L.letter)}</b>, ${esc(L.name)}</span>
        <span class="fl-fit">${esc(FIT_WORDS[L.fit])}${L.fit === 'partial' ? `: ${esc(L.missing[0])}` : ''}${L.fit === 'listed' ? `: needs ${esc(L.missing[0])}` : ''}</span></button>`;
    }).join('')}</div>`;
  }).join('')}</div>`;
}

const ROLE_WORDS = { mfi: 'MFI', counts: 'absolute counts', time: 'time', time_point: 'time', area: 'area', paired: 'pairing',
  superplot: 'nested', analytes: 'analyte', groups_row: 'measure', summary: 'flow value', representatives: 'groups' };
function missingFor(role, text) { const w = ROLE_WORDS[role]; return w && String(text).toLowerCase().includes(w.toLowerCase()); }

export async function applyLayout(E, id) {
  const L = (E.S.data.layouts || []).find((x) => x.id === id);
  if (!L) return;
  if (L.fit === 'listed') { E.ctx.toast(`${L.name} is not built yet: it needs ${L.missing[0]}.`, true); return; }
  if (L.fit === 'empty') { E.ctx.toast(`Nothing in this analysis fills ${L.name}: ${L.missing.join('; ')}.`, true); return; }
  return E.serverEdit(`/api/runs/${encodeURIComponent(E.S.run.id)}/figure-layout`, { layout: id }, `Layout: ${L.name}`);
}
