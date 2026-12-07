// Review card for DNA gels (kind "gel", tools_gel.review_gel): the annotated gel (lanes, band sizes, each lane's call)
// and a table where the scientist accepts each call or picks another, and excludes lanes. collectGel returns the answer
// tools_gel expects: {calls: {gel: {lane: call}}, exclude_lanes: {gel: [lane]}}; only changes are sent. Plain SVG and
// classes (the app runs under a strict CSP).

const G = new Map();                        // card state by card id
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const CALL_CLASS = ['gc-c0', 'gc-c1', 'gc-c2', 'gc-c3', 'gc-c4', 'gc-c5'];
const SHORT = { 'no amplification': 'none', unexpected: '?' };   // on the gel; the table has the full words

function callClass(g, call) {
  const i = (g.call_options || []).indexOf(call);
  return i >= 0 && i < (g.call_options.length - 2) ? CALL_CLASS[i % CALL_CLASS.length] : 'gc-cx';
}

function gelSvg(card, g, fileUrl) {
  const st = G.get(card).g[g.gel];
  const W = g.width_px, H = g.height_px, top = 34, bot = 26, side = 46;
  let s = `<image href="${esc(fileUrl(g.image.path))}" x="${side}" y="${top}" width="${W}" height="${H}" preserveAspectRatio="none"/>`;
  for (const l of g.lanes) {
    const x0 = side + l.x0, x1 = side + l.x1, cx = (x0 + x1) / 2;
    const ex = st.excl.has(l.lane);
    s += `<g class="gc-lane ${l.role === 'ladder' ? 'lad' : ''} ${ex ? 'off' : ''}"><rect class="gc-lane-r" x="${x0}" y="${top}" width="${x1 - x0}" height="${H}"/>
      <text class="gc-lane-n" x="${cx}" y="${top - 18}" text-anchor="middle">${l.lane}</text>
      <text class="gc-lane-l" x="${cx}" y="${top - 6}" text-anchor="middle">${esc((l.label || (l.role === 'ladder' ? 'ladder' : '')).slice(0, 9))}</text></g>`;
    for (const b of (g.bands[String(l.lane)] || [])) {
      const y = top + b.row, pd = (b.flags || []).includes('primer_dimer'), sat = (b.flags || []).includes('saturated');
      s += `<line class="gc-band ${pd ? 'pd' : ''} ${sat ? 'sat' : ''}" x1="${x0}" x2="${x1}" y1="${y}" y2="${y}"><title>lane ${l.lane}: ${esc(b.size)}${(b.flags || []).length ? ` (${esc(b.flags.join(', '))})` : ''}</title></line>
        <text class="gc-size ${pd ? 'pd' : ''}" x="${cx}" y="${y - 2.5}" text-anchor="middle">${esc(String(b.size).replace(' bp', ''))}</text>`;
    }
    const c = st.calls[String(l.lane)];
    if (c !== undefined && c !== null) {
      const changed = c !== (g.calls[String(l.lane)] || {}).call;
      const shown = SHORT[c] || c;
      s += `<text class="gc-call ${callClass(g, c)} ${changed ? 'changed' : ''}" x="${cx}" y="${top + H + 16}" text-anchor="middle"><title>${esc(c)}</title>${esc(shown)}${changed ? ' *' : ''}</text>`;
    }
  }
  if (g.ladder) {
    for (const [lane, lv] of Object.entries(g.ladder.lanes || {})) {
      const l = g.lanes.find((x) => String(x.lane) === lane);
      if (!l || l.lane !== g.lanes[0].lane) continue;            // ladder sizes once, at the left edge
      for (const b of lv.bands) s += `<text class="gc-lsize" x="${side + l.x0 - 3}" y="${top + b.row + 3}" text-anchor="end">${esc(b.bp)}</text>`;
    }
  }
  const total = W + 2 * side;
  const scale = Math.min(1.25, 760 / total);
  return `<svg class="gc-gel" viewBox="0 0 ${total} ${H + top + bot}" width="${Math.round(total * scale)}" role="img" aria-label="Gel ${esc(g.gel)}: lanes, band sizes and calls">${s}</svg>`;
}

function rowHtml(card, g, l) {
  const st = G.get(card).g[g.gel];
  const c = g.calls[String(l.lane)];
  if (!c) return '';
  const opts = [...new Set([...(g.call_options || []), c.call].filter(Boolean))];
  const sel = `<select class="gc-sel" data-card="${card}" data-gel="${esc(g.gel)}" data-lane="${l.lane}" aria-label="Call for lane ${l.lane}" ${c.call === null ? 'disabled' : ''}>
    ${opts.map((o) => `<option ${o === st.calls[String(l.lane)] ? 'selected' : ''}>${esc(o)}</option>`).join('')}</select>`;
  const warn = c.status !== 'ok' ? 'gc-warn' : '';
  return `<tr class="${st.excl.has(l.lane) ? 'gc-off' : ''}"><td>${l.lane}</td><td>${esc(l.label || '')}</td><td>${esc(c.role)}</td>
    <td>${esc((c.bands || []).join('; ') || '—')}</td><td>${sel}</td><td class="${warn}">${esc(c.status)}</td>
    <td><label class="gc-ex"><input type="checkbox" class="gc-exc" data-card="${card}" data-gel="${esc(g.gel)}" value="${l.lane}" ${st.excl.has(l.lane) ? 'checked' : ''}> exclude</label></td></tr>`;
}

export function renderGel(r, card, fileUrl) {
  const st = { g: {}, fileUrl };
  for (const g of r.gels) {
    const calls = Object.fromEntries(Object.entries(g.calls || {}).map(([k, v]) => [k, v.call]));
    st.g[g.gel] = { calls, excl: new Set(g.lanes.filter((l) => l.excluded).map((l) => l.lane)),
      origExcl: new Set(g.lanes.filter((l) => l.excluded).map((l) => l.lane)) };
  }
  G.set(card, st);
  return r.gels.map((g) => {
    const lad = g.ladder ? `${esc(g.ladder.product)}, ${esc(g.ladder.method)} fit, leave-one-out RMS ${Object.entries(g.ladder.lanes || {}).map(([k, v]) => `${v.rms_pct ?? 'n/a'}% (lane ${esc(k)})`).join(', ')}` : 'no ladder fitted';
    const rows = g.lanes.filter((l) => g.calls[String(l.lane)]).map((l) => rowHtml(card, g, l)).join('');
    const dig = Object.entries(g.digest || {});
    return `<div class="review-gate gc-card" data-card="${card}" data-gel="${esc(g.gel)}"><b>${esc(g.gel)}</b> <span class="hint">${esc(g.file || '')}, ${lad}${g.quantitative ? '' : ', 8-bit/JPEG: intensities approximate'}${g.tolerance_pct != null ? `, tolerance ${g.tolerance_pct}%` : ''}</span>
      ${(g.unreliable || []).length ? `<p class="gc-unrel" role="alert">Calls on this gel are unreliable: ${esc(g.unreliable.join('; '))}.</p>` : ''}
      ${(g.flags || []).length ? `<p class="hint">Findings: ${esc(g.flags.join(', '))}</p>` : ''}
      <div class="gc-wrap" data-card="${card}" data-gel="${esc(g.gel)}">${gelSvg(card, g, fileUrl)}</div>
      <p class="hint">Bands are labelled with their sizes (grey: primer dimers, red: saturated). Pick another call to correct a lane; * marks your corrections.</p>
      ${rows ? `<table class="review-table gc-table"><thead><tr><th>Lane</th><th>Sample</th><th>Role</th><th>Bands</th><th>Call</th><th>Status</th><th></th></tr></thead><tbody>${rows}</tbody></table>` : ''}
      ${dig.length ? `<table class="review-table"><thead><tr><th>Lane</th><th>Digest</th><th>Expected (bp)</th></tr></thead><tbody>${dig.map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v.verdict)}</td><td>${esc((v.expected || []).join(', '))}</td></tr>`).join('')}</tbody></table>` : ''}</div>`;
  }).join('');
}

export function collectGel(r, card) {
  const st = G.get(card), out = {}, calls = {}, ex = {};
  if (!st) return out;
  for (const g of r.gels) {
    const s = st.g[g.gel];
    for (const [lane, c] of Object.entries(s.calls)) {
      const orig = (g.calls[lane] || {}).call;
      if (c && c !== orig) (calls[g.gel] ||= {})[lane] = c;
    }
    const add = [...s.excl].filter((l) => !s.origExcl.has(l));
    if (add.length) ex[g.gel] = add;
  }
  if (Object.keys(calls).length) out.calls = calls;
  if (Object.keys(ex).length) out.exclude_lanes = ex;
  return out;
}

function redraw(card, gelName, reqOf) {
  const r = reqOf(card), st = G.get(card);
  if (!r || !st) return;
  const g = r.gels.find((x) => x.gel === gelName);
  const wrap = document.querySelector(`.gc-wrap[data-card="${card}"][data-gel="${CSS.escape(gelName)}"]`);
  if (wrap && g) wrap.innerHTML = gelSvg(card, g, st.fileUrl);
}

export function bindGel(reqOf) {
  document.addEventListener('change', (e) => {
    const t = e.target;
    if (!t.matches) return;
    if (t.matches('.gc-sel')) {
      const st = G.get(t.dataset.card); if (!st) return;
      st.g[t.dataset.gel].calls[t.dataset.lane] = t.value;
      redraw(t.dataset.card, t.dataset.gel, reqOf);
    } else if (t.matches('.gc-exc')) {
      const st = G.get(t.dataset.card); if (!st) return;
      const s = st.g[t.dataset.gel], l = Number(t.value);
      t.checked ? s.excl.add(l) : s.excl.delete(l);
      t.closest('tr')?.classList.toggle('gc-off', t.checked);
      redraw(t.dataset.card, t.dataset.gel, reqOf);
    }
  });
}
