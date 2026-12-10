// The threshold-adjusting layout (option A, with option B's "apply to all samples / this sample" link): the gate's
// plot large with its settings beside it. Drag the cut line or the polygon's corners, or type the value; the panel
// shows the effect before anything is applied: the population % for this sample and across samples (estimated from
// the board's events at once, then exact from a dry run of the regate on the server, no version written), and the
// downstream metrics and group test. Apply makes the new version exactly as "Adjust gates" does (POST .../regate).
import { icon } from './icons.js';
import { collectCard } from './review_cards.js';
import { withEnvConfirm } from './environment.js';   // a replay in a changed environment asks first
import { board as FB, popDesc, chan, stat, sampleColor, loadEvents, mask, scaleOf, fwd, ticks, axisName, range, tokens,
  setupCanvas, drawPlot } from './flowboard.js';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const f1 = (v) => (v == null || Number.isNaN(v) ? 'n/a' : Number(v).toFixed(1));
const sig = (v) => (v == null || Number.isNaN(v) ? '' : Number(Number(v).toPrecision(4)));
const ptxt = (p) => (p == null ? 'n/a' : p < 0.001 ? '< 0.001' : Number(p).toPrecision(2));

let A = null;      // the open adjustment

// Embedded in the analysis bench (bench.js): the gate's plot goes into plotHost (the Result pane) and its settings and
// effect into panelHost (the Adjust pane); without them it opens as a sheet over host, as before.
export async function openAdjust({ ctx, pop, sample, host, plotHost, panelHost, type, onSample, workbench, onClose, carry }) {
  closeAdjust();
  const d = popDesc(pop);
  const samples = FB.data.samples.map((s) => s.name);
  const gs = d.kind === '2d' ? Object.keys(d.polygons || {}) : Object.keys(d.thresholds || {});
  A = { ctx, pop, d, host, focus: gs.includes(sample) ? sample : gs[0], samples: gs.length ? gs : samples, mode: 'all',
    dirty: false, seq: 0, preview: null, waiting: false, est: {}, drag: null,
    embedded: !workbench && !!(plotHost && panelHost), plotHost, panelHost, type: type || 'pseudocolor', onSample,
    workbench: !!workbench, onClose, views: null };
  if (d.kind === 'threshold') {
    A.rules = d.rules.map((r) => r.channel);
    A.value = Object.fromEntries(A.rules.map((ch) => [ch, (d.thresholds[A.focus] || {})[ch]]));
    A.own = {};                                  // "this sample only": sample -> {channel: value}
  } else {
    A.poly = (d.polygons[A.focus] || []).map((p) => [...p]);
    A.ownPoly = {};
  }
  if (carry) Object.assign(A, carry);          // the edit so far, from the bench's embedded editor
  if (A.workbench) {
    document.body.insertAdjacentHTML('beforeend', `<div class="adj-sheet gw" role="dialog" aria-modal="true" aria-label="Gate workbench: ${esc(pop)}" id="adj-sheet"><p class="empty">Reading the events of every sample…</p></div>`);
    A.views = defaultViews();
    try { await Promise.all(A.samples.map(loadEvents)); } catch (e) { ctx.toast(e.message, true); }
    if (!A || A.pop !== pop) return;
    render();
    if (A.dirty) schedule();
    return;
  }
  if (A.embedded) {
    plotHost.dataset.adjRoot = '1'; panelHost.dataset.adjRoot = '1';
    panelHost.innerHTML = '<p class="hint">Reading the events of every sample…</p>';
    try { await Promise.all(A.samples.map(loadEvents)); } catch (e) { ctx.toast(e.message, true); }
    if (!A || A.pop !== pop) return;
    render();
    return;
  }
  host.insertAdjacentHTML('beforeend', `<div class="adj-sheet" role="dialog" aria-modal="true" aria-label="Adjust the ${esc(pop)} gate" id="adj-sheet"><p class="empty">Reading the events of every sample…</p></div>`);
  fitSheet();
  try { await Promise.all(A.samples.map(loadEvents)); } catch (e) { ctx.toast(e.message, true); }
  if (!A || A.pop !== pop) return;
  render();
}
// the sheet fills what is visible of the board, down to the composer
function fitSheet() {
  const el = document.querySelector('#adj-sheet');
  if (!el) return;
  const sc = el.closest('.ascroll');
  if (sc) { const fb = el.closest('.fb'); if (fb && fb.getBoundingClientRect().top < sc.getBoundingClientRect().top) fb.scrollIntoView({ block: 'start' }); }
  const top = el.getBoundingClientRect().top, bottom = sc ? sc.getBoundingClientRect().bottom : window.innerHeight;
  el.style.bottom = 'auto';
  el.style.height = `${Math.max(470, Math.round(bottom - top - 10))}px`;
}
export function closeAdjust() { document.querySelector('#adj-sheet')?.remove(); const oc = A && A.onClose; A = null; if (oc) oc(); }
export function adjustOpen() { return A ? { pop: A.pop, focus: A.focus, dirty: A.dirty } : null; }
// the root of the open adjustment (the sheet, or the bench's two panes)
function inAdj(el) { return !!(el && el.closest && el.closest('#adj-sheet, [data-adj-root]')); }
function adjRoot() { return A && A.embedded ? A.panelHost : document.querySelector('#adj-sheet'); }

// ------------------------------------------------------------------ values in force for a sample (the edit applied)
function cutsOf(s) {
  const orig = A.d.thresholds[s] || {};
  if (A.mode === 'all') return A.dirty ? { ...orig, ...A.value } : orig;
  return { ...orig, ...(A.own[s] || {}) };
}
function polyOf(s) {
  if (A.mode === 'all') return A.dirty ? A.poly : A.d.polygons[s];
  return A.ownPoly[s] || A.d.polygons[s];
}
function override() {
  const th = {}, pg = {};
  for (const s of A.samples) { if (A.d.kind === '2d') pg[s] = polyOf(s); else th[s] = cutsOf(s); }
  return { [A.pop]: A.d.kind === '2d' ? { polygons: pg } : { thresholds: th } };
}
// % of parent of the population in a sample with the edit, from the board's events (the estimate while dragging)
function estimate(s) {
  const ev = FB.events[s];
  if (!ev) return null;
  const pm = mask(s, A.d.parent);
  let n = 0, k = 0;
  if (A.d.kind === '2d') {
    const P = polyOf(s); if (!P) return null;
    const sx = scaleOf(A.d.x, 'gating'), sy = scaleOf(A.d.y, 'gating');
    const X = ev.cols[A.d.x], Y = ev.cols[A.d.y];
    for (let i = 0; i < ev.n; i++) { if (!pm[i]) continue; n++; if (inPoly(fwd(sx, X[i]), fwd(sy, Y[i]), P)) k++; }
  } else {
    const cuts = cutsOf(s);
    const rs = A.d.rules.map((r) => ({ col: ev.cols[r.channel], sc: scaleOf(r.channel, 'gating'), op: r.op, v: cuts[r.channel] }));
    for (let i = 0; i < ev.n; i++) {
      if (!pm[i]) continue; n++;
      let ok = true;
      for (const r of rs) { const v = fwd(r.sc, r.col[i]); if (r.op === '>' ? !(v > r.v) : !(v <= r.v)) { ok = false; break; } }
      if (ok) k++;
    }
  }
  return n ? 100 * k / n : null;
}
function inPoly(x, y, P) {
  let c = false;
  for (let i = 0, j = P.length - 1; i < P.length; j = i++) { const [xi, yi] = P[i], [xj, yj] = P[j]; if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / ((yj - yi) || 1e-12) + xi) c = !c; }
  return c;
}
function changes() {
  if (!A.dirty) return [];
  if (A.d.kind === '2d') {
    if (A.mode === 'all') return [{ gate: A.pop, polygon: A.poly.map(([x, y]) => [sig(x), sig(y)]) }];
    const own = Object.fromEntries(Object.entries(A.ownPoly).map(([s, P]) => [s, P.map(([x, y]) => [sig(x), sig(y)])]));
    return Object.keys(own).length ? [{ gate: A.pop, polygon: own }] : [];
  }
  const out = [];
  for (const ch of A.rules) {
    if (A.mode === 'all') { out.push({ gate: A.pop, channel: ch, threshold: sig(A.value[ch]) }); continue; }
    if (!Object.values(A.own).some((o) => o[ch] != null)) continue;
    out.push({ gate: A.pop, channel: ch, threshold: Object.fromEntries(A.samples.map((s) => [s, sig(cutsOf(s)[ch])])) });
  }
  return out;
}

// ------------------------------------------------------------------ layout
function render() {
  if (A && A.workbench) return renderWorkbench();
  if (A && A.embedded) return renderEmbedded();
  const el = document.querySelector('#adj-sheet');
  if (!el || !A) return;
  const d = A.d, parent = d.parent === 'root' ? 'all events' : d.parent;
  el.innerHTML = `<div class="adj-head"><div class="adj-title"><span class="fb-kicker">Adjust gate</span><b>${esc(A.pop)}</b>
      <span class="hint">${esc(d.words || '')} inside ${esc(parent)}</span></div>
      <button type="button" class="icon-btn" data-adj="close" aria-label="Close without applying">${icon('x', 18)}</button></div>
    <div class="adj-body">
      <div class="adj-plot">
        <div class="adj-samples-bar" role="group" aria-label="Sample shown">${A.samples.map((s) => `<button type="button" class="adj-stab ${s === A.focus ? 'on' : ''}" data-adj-sample="${esc(s)}">
          <span class="sdot" data-bg="${esc(sampleColor(s))}"></span>${esc(s)}${ownMark(s) ? '<span class="fb-tag">own cut</span>' : ''}</button>`).join('')}</div>
        <canvas class="adj-cv" id="adj-cv" role="img" aria-label="${esc(A.pop)} gate: drag to move it"></canvas>
        <p class="hint adj-hint">${d.kind === '2d' ? 'Drag a corner of the polygon; double-click a corner to remove it, or an edge to add one. Or type the corners →' : 'Drag the line, or type the value →'}</p>
      </div>
      <aside class="adj-panel" aria-label="Gate settings and effect">
        <div class="fb-label">Gate · ${esc(A.pop)}</div>
        ${settingsHtml()}
        <div class="fb-label">Apply to</div>
        <div class="seg small adj-mode" role="group" aria-label="Apply to"><button type="button" data-adj-mode="all" class="${A.mode === 'all' ? 'on' : ''}">All samples</button><button type="button" data-adj-mode="this" class="${A.mode === 'this' ? 'on' : ''}">This sample only</button></div>
        <p class="hint">${A.mode === 'all' ? 'One cut for every sample (the link is on).' : `Only ${esc(A.focus)} changes; the other samples keep their own cut.`}
          <button type="button" class="linkish" data-adj-mode="${A.mode === 'all' ? 'this' : 'all'}">${A.mode === 'all' ? `Apply to ${esc(A.focus)} only` : 'Apply to all samples'}</button></p>
        <div class="fb-label">Scale</div><p class="adj-scale">${esc(scaleWords())}</p>
        <div class="fb-label adj-eff-h">Effect <span class="adj-status" id="adj-status"></span></div>
        <div class="adj-effect" id="adj-effect"></div>
        <p class="hint adj-foot">Apply makes a new version from the agent's recorded steps with this gate, without the model. This version is kept.</p>
        <div class="adj-actions"><button type="button" class="btn primary" data-adj="apply" ${A.dirty ? '' : 'disabled'}>Apply</button><button type="button" class="btn" data-adj="reset" ${A.dirty ? '' : 'disabled'}>Reset</button></div>
      </aside></div>`;
  drawAdj();
  drawEffect();
}
function renderEmbedded() {
  const d = A.d, parent = d.parent === 'root' ? 'all events' : d.parent;
  A.plotHost.innerHTML = `<div class="adj-samples-bar" role="group" aria-label="Sample shown">${A.samples.map((s) => `<button type="button" class="adj-stab ${s === A.focus ? 'on' : ''}" data-adj-sample="${esc(s)}" aria-pressed="${s === A.focus}">
      <span class="sdot" data-bg="${esc(sampleColor(s))}"></span>${esc(s)}${ownMark(s) ? '<span class="fb-tag">own cut</span>' : ''}</button>`).join('')}</div>
    <canvas class="adj-cv" id="adj-cv" role="img" aria-label="${esc(A.pop)} gate in ${esc(A.focus)}: drag to move it"></canvas>
    <p class="hint adj-hint">${d.kind === '2d' ? 'Drag a corner of the gate; double-click a corner to remove it, or an edge to add one.' : 'Drag the line on the plot, or type the value under Adjust.'}</p>`;
  A.panelHost.innerHTML = `<div class="ba-sec"><h3 class="ba-h">Gate ${esc(A.pop)}</h3>
      <p class="ba-does">${esc(d.words ? `${d.words[0].toUpperCase()}${d.words.slice(1)}` : 'Events')} inside ${esc(parent)}.</p></div>
    <div class="ba-sec">${settingsHtml()}</div>
    <div class="ba-sec"><h3 class="ba-h">Apply to</h3>
      <div class="seg small adj-mode" role="group" aria-label="Apply to"><button type="button" data-adj-mode="all" class="${A.mode === 'all' ? 'on' : ''}" aria-pressed="${A.mode === 'all'}">All samples</button><button type="button" data-adj-mode="this" class="${A.mode === 'this' ? 'on' : ''}" aria-pressed="${A.mode === 'this'}">This sample only</button></div>
      <p class="ba-does">${A.mode === 'all' ? 'One cut for every sample.' : `Only ${esc(A.focus)} changes; the other samples keep their own cut.`}</p></div>
    <div class="ba-sec"><h3 class="ba-h">Scale</h3><p class="ba-does">${esc(scaleWords())}</p></div>
    <div class="ba-sec ba-effect-sec"><h3 class="ba-h">Effect <span class="ba-status" id="adj-status"></span></h3><div class="adj-effect" id="adj-effect"></div></div>
    <div class="ba-sec"><button type="button" class="btn small" data-adj="workbench">${icon('layout-grid', 14)}Gate workbench</button>
      <p class="ba-does">Every sample side by side and the gate's cells on other channels while you move it; draw a new gate.</p></div>
    <div class="ba-actions"><button type="button" class="btn primary" data-adj="apply" ${A.dirty ? '' : 'disabled'}>${byHand() ? 'Apply' : 'Apply as new version'}</button><button type="button" class="btn" data-adj="reset" ${A.dirty ? '' : 'disabled'}>Reset</button></div>
    <p class="ba-foot">${byHand() ? 'Apply changes this gate step and runs the analysis again from the files; Undo takes it back.' : 'Apply makes a new version from the recorded steps with this gate, without the model. This version is kept, and the new one can be undone.'}</p>`;
  drawAdj();
  drawEffect();
}
// ------------------------------------------------------------------ the gate workbench (full window)
function renderWorkbench() {
  const el = document.querySelector('#adj-sheet');
  if (!el || !A) return;
  const d = A.d, parent = d.parent === 'root' ? 'all events' : d.parent;
  el.innerHTML = `<div class="gw-head"><div class="adj-title"><span class="fb-kicker">Gate workbench</span><b>${esc(A.pop)}</b>
      <span class="hint">${esc(d.words || '')} inside ${esc(parent)}</span></div>
      <div class="gw-head-acts"><button type="button" class="btn small" data-gw="draw">${icon('plus', 14)}Draw a new gate</button>
        <button type="button" class="icon-btn" data-adj="close" aria-label="Close without applying">${icon('x', 18)}</button></div></div>
    <div class="gw-body">
      <section class="gw-main" aria-label="Plots">
        <div class="gw-plotbar"><span class="gw-sample"><span class="sdot" data-bg="${esc(sampleColor(A.focus))}"></span>${esc(A.focus)}</span>
          <span class="hint adj-hint">${d.kind === '2d' ? 'Drag a corner; double-click a corner to remove it, or an edge to add one.' : 'Drag the line, or type the value at the right.'}</span></div>
        <canvas class="adj-cv" id="adj-cv" role="img" aria-label="${esc(A.pop)} gate in ${esc(A.focus)}: drag to move it"></canvas>
        <h3 class="gw-h">Every sample <span class="hint">the gate on each, as it would be applied; click one to show it large</span></h3>
        <div class="gw-grid" role="group" aria-label="Every sample">${A.samples.map((smp) => `<button type="button" class="gw-tile ${smp === A.focus ? 'on' : ''}" data-adj-sample="${esc(smp)}" aria-pressed="${smp === A.focus}">
          <canvas data-gw-tile="${esc(smp)}" role="img" aria-label="${esc(A.pop)} in ${esc(smp)}"></canvas>
          <span class="gw-tile-lab"><span class="sdot" data-bg="${esc(sampleColor(smp))}"></span><span class="gw-tname">${esc(smp)}</span><b data-gw-pct="${esc(smp)}"></b>${ownMark(smp) ? '<span class="fb-tag">own</span>' : ''}</span></button>`).join('')}</div>
        <h3 class="gw-h">Other views <span class="hint">${esc(A.focus)}: the gate's cells (orange) among ${esc(parent)}, on other channels</span></h3>
        <div class="gw-views">${(A.views || []).map((v, i) => `<figure class="gw-view"><figcaption class="gw-view-axes">
            <select data-gw-view="${i}" data-axis="x" aria-label="View ${i + 1}, x axis">${chanOptions(v.x)}</select><span>×</span>
            <select data-gw-view="${i}" data-axis="y" aria-label="View ${i + 1}, y axis">${chanOptions(v.y)}</select>
            <button type="button" class="icon-btn small" data-gw="rm-view" data-i="${i}" aria-label="Remove view ${i + 1}">${icon('x', 13)}</button></figcaption>
            <canvas data-gw-vcv="${i}" role="img" aria-label="View ${i + 1}"></canvas></figure>`).join('')}
          ${(A.views || []).length < 6 ? `<button type="button" class="gw-addview" data-gw="add-view">${icon('plus', 15)}Add a view</button>` : ''}</div>
      </section>
      <aside class="adj-panel gw-panel" aria-label="Gate settings and effect">
        <div class="fb-label">Gate · ${esc(A.pop)}</div>
        ${settingsHtml()}
        <div class="fb-label">Apply to</div>
        <div class="seg small adj-mode" role="group" aria-label="Apply to"><button type="button" data-adj-mode="all" class="${A.mode === 'all' ? 'on' : ''}" aria-pressed="${A.mode === 'all'}">All samples</button><button type="button" data-adj-mode="this" class="${A.mode === 'this' ? 'on' : ''}" aria-pressed="${A.mode === 'this'}">This sample only</button></div>
        <p class="hint">${A.mode === 'all' ? 'One gate for every sample.' : `Only ${esc(A.focus)} changes; the other samples keep their own gate.`}</p>
        <div class="fb-label">Scale</div><p class="adj-scale">${esc(scaleWords())}</p>
        <div class="fb-label adj-eff-h">Effect <span class="adj-status" id="adj-status"></span></div>
        <div class="adj-effect" id="adj-effect"></div>
        <div class="adj-actions"><button type="button" class="btn primary" data-adj="apply" ${A.dirty ? '' : 'disabled'}>${byHand() ? 'Apply' : 'Apply as new version'}</button><button type="button" class="btn" data-adj="reset" ${A.dirty ? '' : 'disabled'}>Reset</button></div>
        <p class="hint adj-foot">${byHand() ? 'Apply changes this gate step and runs the analysis again from the files; Undo takes it back.' : 'Apply makes a new version from the recorded steps with this gate, without the model. This version is kept.'}</p>
      </aside></div>`;
  drawAdj();
  drawEffect();
}
function chanOptions(cur) {
  return (FB.data.channels || []).map((c) => `<option value="${esc(c.pnn)}" ${c.pnn === cur ? 'selected' : ''}>${esc(c.short || c.pnn)}</option>`).join('');
}
// views of the gate's cells on channels the gate does not use: scatter first, then the panel's other markers
function defaultViews() {
  const sp = plotSpec(), used = new Set([sp.x, sp.y].filter(Boolean));
  const ch = FB.data.channels || [];
  const scatter = ch.filter((c) => c.scatter && !/time/i.test(c.pnn));
  const fluor = ch.filter((c) => !c.scatter && !/time/i.test(c.pnn) && !used.has(c.pnn));
  const out = [];
  const fsc = scatter.find((c) => /^FSC-A$/i.test(c.pnn)) || scatter.find((c) => /^FSC/i.test(c.pnn));
  const ssc = scatter.find((c) => /^SSC-A$/i.test(c.pnn)) || scatter.find((c) => /^SSC/i.test(c.pnn));
  if (fsc && ssc && !(used.has(fsc.pnn) && used.has(ssc.pnn))) out.push({ x: fsc.pnn, y: ssc.pnn });
  for (let i = 0; i + 1 < fluor.length && out.length < 3; i += 2) out.push({ x: fluor[i].pnn, y: fluor[i + 1].pnn });
  if (out.length < 3 && fluor.length % 2 === 1 && sp.x) out.push({ x: sp.x, y: fluor[fluor.length - 1].pnn });
  if (!out.length && ch.length >= 2) out.push({ x: ch[0].pnn, y: ch[1].pnn });
  return out.slice(0, 3);
}
// is event k of sample s in the gate as edited (the parent's events only)
function memberFn(s) {
  const ev = FB.events[s];
  if (!ev) return () => false;
  const pm = mask(s, A.d.parent);
  if (A.d.kind === '2d') {
    const P = polyOf(s) || [], sx = scaleOf(A.d.x, 'gating'), sy = scaleOf(A.d.y, 'gating'), X = ev.cols[A.d.x], Y = ev.cols[A.d.y];
    return (k) => !!pm[k] && inPoly(fwd(sx, X[k]), fwd(sy, Y[k]), P);
  }
  const cuts = cutsOf(s);
  const rs = A.d.rules.map((r) => ({ col: ev.cols[r.channel], sc: scaleOf(r.channel, 'gating'), op: r.op, v: cuts[r.channel] }));
  return (k) => {
    if (!pm[k]) return false;
    for (const r of rs) { const v = fwd(r.sc, r.col[k]); if (r.op === '>' ? !(v > r.v) : !(v <= r.v)) return false; }
    return true;
  };
}
function drawGrid() {
  if (!A || !A.workbench) return;
  const sp = plotSpec();
  for (const cv of document.querySelectorAll('#adj-sheet [data-gw-tile]')) {
    const smp = cv.dataset.gwTile;
    if (sp.kind === 'hist') drawHistTile(cv, 176, 120, smp, sp.x);
    else drawPlot(cv, 176, 140, { sample: smp, pop: A.pop, x: sp.x, y: sp.y, type: 'pseudocolor', scale: 'gating', override: override(), small: true, hideLabels: true });
    const lab = document.querySelector(`#adj-sheet [data-gw-pct="${CSS.escape(smp)}"]`);
    if (lab) { const ex = exactFor(smp), est = estimate(smp); lab.textContent = `${f1(ex != null ? ex : est)}%${ex == null && A.dirty ? ' ≈' : ''}`; }
  }
}
function drawHistTile(cv, w, h, smp, ch) {
  const T = tokens(), g = setupCanvas(cv, w, h);
  const M = { l: 6, r: 6, t: 6, b: 6 }, pw = w - M.l - M.r, ph = h - M.t - M.b, bins = 80;
  const ev = FB.events[smp];
  g.fillStyle = T.surface; g.fillRect(M.l, M.t, pw, ph);
  if (!ev) return;
  const sc = scaleOf(ch, 'gating'), pm = mask(smp, A.d.parent), V = ev.cols[ch];
  const xr = A.xr && A.xrCh === ch ? A.xr : range(Array.from(V).filter((_, i) => pm[i] && i % 3 === 0).map((v) => fwd(sc, v)));
  const px = (v) => M.l + (v - xr[0]) / (xr[1] - xr[0]) * pw;
  const hst = new Float64Array(bins);
  for (let i = 0; i < ev.n; i++) if (pm[i]) { const b = Math.floor((fwd(sc, V[i]) - xr[0]) / (xr[1] - xr[0]) * bins); if (b >= 0 && b < bins) hst[b]++; }
  const mx = Math.max(...hst) || 1;
  const rule = A.d.rules.find((r) => r.channel === ch), cut = cutsOf(smp)[ch];
  if (cut != null) { g.fillStyle = '#0072B2'; g.globalAlpha = 0.09; if (rule.op === '>') g.fillRect(px(cut), M.t, M.l + pw - px(cut), ph); else g.fillRect(M.l, M.t, px(cut) - M.l, ph); g.globalAlpha = 1; }
  g.strokeStyle = sampleColor(smp); g.lineWidth = 1.4; g.beginPath();
  for (let i = 0; i < bins; i++) { const x = M.l + (i + 0.5) / bins * pw, y = M.t + ph - hst[i] / mx * (ph - 4); if (i) g.lineTo(x, y); else g.moveTo(x, y); }
  g.stroke();
  if (cut != null) { g.strokeStyle = T.ink; g.lineWidth = 1.6; g.beginPath(); g.moveTo(px(cut), M.t); g.lineTo(px(cut), M.t + ph); g.stroke(); }
  g.strokeStyle = T.hair; g.lineWidth = 1; g.strokeRect(M.l + 0.5, M.t + 0.5, pw - 1, ph - 1);
}
function drawViews() {
  if (!A || !A.workbench) return;
  const inGate = memberFn(A.focus);
  for (const cv of document.querySelectorAll('#adj-sheet [data-gw-vcv]')) {
    const v = A.views[Number(cv.dataset.gwVcv)];
    if (!v) continue;
    const w = Math.round(Math.max(240, Math.min(340, (cv.parentElement.clientWidth || 300) - 4)));
    drawPlot(cv, w, Math.round(w * 0.78), { sample: A.focus, pop: A.pop, of: A.d.parent, x: v.x, y: v.y, type: 'dot', scale: 'gating',
      highlight: inGate, hiColor: '#E69F00', hideLabels: true });
  }
}
document.addEventListener('change', (e) => {
  const t = e.target.closest && e.target.closest('#adj-sheet [data-gw-view]');
  if (!t || !A) return;
  A.views[Number(t.dataset.gwView)][t.dataset.axis] = t.value;
  drawViews();
});
document.addEventListener('click', (e) => {
  const t = e.target.closest && e.target.closest('#adj-sheet [data-gw], [data-adj-root] [data-adj="workbench"]');
  if (!t || !A) return;
  e.stopPropagation();
  if (t.dataset.adj === 'workbench') {               // from the bench's embedded editor: the edit comes along
    const { ctx, pop, focus, onSample } = A;
    if (A.embedded) {        // one editor on the page at a time (the same element ids): the bench draws its own again on close
      for (const h of [A.plotHost, A.panelHost]) { if (h) { h.innerHTML = '<p class="hint">Open in the gate workbench.</p>'; delete h.dataset.adjRoot; } }
    }
    const carry = { mode: A.mode, dirty: A.dirty, value: A.value && { ...A.value }, own: A.own && { ...A.own },
      poly: A.poly && A.poly.map((p) => [...p]), ownPoly: A.ownPoly && { ...A.ownPoly } };
    openAdjust({ ctx, pop, sample: focus, workbench: true, onSample, carry,
      onClose: () => import('./bench.js').then((m) => m.redrawBench()).catch(() => {}) });
    return;
  }
  const a = t.dataset.gw;
  if (a === 'add-view') { const ch = FB.data.channels || []; A.views.push({ x: (ch[0] || {}).pnn, y: (ch[1] || ch[0] || {}).pnn }); return render(); }
  if (a === 'rm-view') { A.views.splice(Number(t.dataset.i), 1); return render(); }
  if (a === 'draw') {
    const { ctx, onClose } = A, parent = A.d.parent, sp = plotSpec();
    // a 1-D gate has no y: draw against another marker, not a scatter channel
    const y = sp.y || ((FB.data.channels || []).find((c) => !c.scatter && c.pnn !== sp.x && !/time/i.test(c.pnn)) || {}).pnn;
    A.onClose = null; closeAdjust();
    import('./gatedraw.js').then((m) => m.openGateDraw({ ctx, parent, x: sp.x, y, onClose })).catch((err) => ctx.toast(String(err.message || err), true));
  }
}, true);

function ownMark(s) {
  if (A.d.kind === '2d') return A.mode === 'this' ? !!A.ownPoly[s] : JSON.stringify(A.d.polygons[s]) !== JSON.stringify(A.d.polygons[A.focus]) && !A.dirty;
  if (A.mode === 'this') return !!A.own[s];
  if (A.dirty) return false;
  const a = A.d.thresholds[s] || {}, b = A.d.thresholds[A.focus] || {};
  return A.rules.some((ch) => a[ch] != null && b[ch] != null && Math.abs(a[ch] - b[ch]) > 1e-9);
}
function scaleWords() {
  const ch = A.d.kind === '2d' ? [A.d.x, A.d.y] : A.rules;
  return ch.map((c) => { const g = scaleOf(c, 'gating'); return `${(chan(c) || {}).short || c} on ${g.kind === 'asinh' ? `asinh, cofactor ${g.cofactor}` : g.kind === 'log10' ? 'log10' : 'linear'}`; }).join('; ') + ', the scale the gate was set on.';
}
function settingsHtml() {
  if (A.d.kind === '2d') {
    const P = A.mode === 'this' ? (A.ownPoly[A.focus] || A.d.polygons[A.focus]) : (A.dirty ? A.poly : A.d.polygons[A.focus]);
    return `<div class="adj-verts">${(P || []).map(([x, y], i) => `<label class="adj-vert"><span>${i + 1}</span>
      <input type="number" step="any" data-vx="${i}" value="${sig(x)}" aria-label="corner ${i + 1} ${esc((chan(A.d.x) || {}).short || A.d.x)}">
      <input type="number" step="any" data-vy="${i}" value="${sig(y)}" aria-label="corner ${i + 1} ${esc((chan(A.d.y) || {}).short || A.d.y)}"></label>`).join('')}</div>
      <p class="hint">${esc((chan(A.d.x) || {}).short || A.d.x)}, ${esc((chan(A.d.y) || {}).short || A.d.y)} on the gating scale.</p>`;
  }
  return A.rules.map((ch) => {
    const orig = (A.d.thresholds[A.focus] || {})[ch], now = A.mode === 'this' ? cutsOf(A.focus)[ch] : A.value[ch];
    const r = A.d.rules.find((x) => x.channel === ch);
    return `<label class="adj-cut"><span>Cut on ${esc((chan(ch) || {}).short || ch)}, events ${r.op === '>' ? 'above' : 'below'} it</span>
      <span class="adj-cutrow"><input type="number" step="any" data-cut="${esc(ch)}" value="${sig(now)}" aria-label="${esc((chan(ch) || {}).short || ch)} cut"><span class="adj-was">was ${sig(orig)}</span></span></label>`;
  }).join('');
}

// ------------------------------------------------------------------ the plot
function plotSpec() {
  const d = A.d;
  if (d.kind === '2d') return { kind: '2d', x: d.x, y: d.y };
  if (A.rules.length >= 2) return { kind: '2d-lines', x: A.rules[0], y: A.rules[1] };
  return { kind: 'hist', x: A.rules[0] };
}
function drawAdj() {
  drawAdjMain();
  if (A && A.workbench && !A.sideRaf) A.sideRaf = requestAnimationFrame(() => { if (!A) return; A.sideRaf = 0; drawGrid(); drawViews(); });
}
function drawAdjMain() {
  const cv = document.querySelector('#adj-cv');
  if (!cv) return;
  const wrap = cv.parentElement;
  const bar = wrap.querySelector('.adj-samples-bar'), hint = wrap.querySelector('.adj-hint');
  let w, h;
  if (A.workbench) {
    w = Math.round(Math.max(360, Math.min(820, wrap.clientWidth - 8)));
    h = Math.round(Math.max(300, Math.min(500, w * 0.6)));
  } else if (A.embedded) {                // the Result pane: the plot as large as the pane allows, never below 300 px
    w = Math.round(Math.max(320, Math.min(880, wrap.clientWidth - 4)));
    h = Math.round(Math.max(300, Math.min(560, w * 0.64)));
  } else {
    const avail = wrap.clientHeight - (bar ? bar.offsetHeight : 0) - (hint ? hint.offsetHeight : 0) - 52;
    h = Math.round(Math.max(260, Math.min(470, avail)));
    w = Math.round(Math.max(360, Math.min(720, wrap.clientWidth - 16, h * 1.6)));
  }
  const sp = plotSpec();
  if (sp.kind === 'hist') A.plot = drawHistAdj(cv, w, h, sp.x);
  else {
    const type = A.embedded && A.type !== 'histogram' ? A.type : 'pseudocolor';
    const got = drawPlot(cv, w, h, { sample: A.focus, pop: A.pop, x: sp.x, y: sp.y, type, scale: 'gating', override: override(), hideLabels: true });
    A.plot = got;
    if (got) decorate2d(cv, got, sp);
  }
}
// histograms of the gated channel inside the parent, every sample (the shown one in ink), the cuts and the handle
function drawHistAdj(cv, w, h, ch) {
  const T = tokens(), g = setupCanvas(cv, w, h);
  const M = { l: 46, r: 16, t: 26, b: 44 }, pw = w - M.l - M.r, ph = h - M.t - M.b;
  const sc = scaleOf(ch, 'gating'), parent = A.d.parent, bins = 140;
  const all = [];
  for (const s of A.samples) {
    const ev = FB.events[s]; if (!ev) continue;
    const pm = mask(s, parent), V = ev.cols[ch];
    for (let i = 0; i < ev.n; i += 3) if (pm[i]) all.push(fwd(sc, V[i]));
  }
  const cuts0 = A.samples.map((s) => (A.d.thresholds[s] || {})[ch]).filter((v) => v != null);
  const xr = A.xr && A.xrCh === ch ? A.xr : range(all, [...cuts0]);
  A.xr = xr; A.xrCh = ch;
  const px = (v) => M.l + (v - xr[0]) / (xr[1] - xr[0]) * pw, ix = (p) => xr[0] + (p - M.l) / pw * (xr[1] - xr[0]);
  const py = (v) => M.t + ph - v / 112 * ph;
  g.fillStyle = T.surface; g.fillRect(M.l, M.t, pw, ph);
  // the gate's side, for the shown sample
  const rule = A.d.rules.find((r) => r.channel === ch), cut = cutsOf(A.focus)[ch];
  g.fillStyle = '#0072B2'; g.globalAlpha = 0.07;
  if (rule.op === '>') g.fillRect(px(cut), M.t, M.l + pw - px(cut), ph); else g.fillRect(M.l, M.t, px(cut) - M.l, ph);
  g.globalAlpha = 1;
  const order = [...A.samples.filter((s) => s !== A.focus), A.focus];
  for (const s of order) {
    const ev = FB.events[s]; if (!ev) continue;
    const pm = mask(s, parent), V = ev.cols[ch], hst = new Float64Array(bins);
    for (let i = 0; i < ev.n; i++) if (pm[i]) { const b = Math.floor((fwd(sc, V[i]) - xr[0]) / (xr[1] - xr[0]) * bins); if (b >= 0 && b < bins) hst[b]++; }
    const sm = hst.map((_, i) => { let a = 0, ws = 0; for (let t = -3; t <= 3; t++) { const j = i + t; if (j < 0 || j >= bins) continue; const wt = Math.exp(-t * t / 2.9); a += hst[j] * wt; ws += wt; } return a / ws; });
    const mx = Math.max(...sm) || 1, on = s === A.focus;
    g.strokeStyle = on ? T.ink : sampleColor(s); g.lineWidth = on ? 2 : 1.2; g.globalAlpha = on ? 1 : 0.75;
    g.setLineDash(FB.data.samples.find((x) => x.name === s)?.excluded ? [3, 3] : []);
    g.beginPath();
    for (let i = 0; i < bins; i++) { const x = px(xr[0] + (i + 0.5) / bins * (xr[1] - xr[0])), y = py(100 * sm[i] / mx); if (i) g.lineTo(x, y); else g.moveTo(x, y); }
    g.stroke(); g.globalAlpha = 1; g.setLineDash([]);
  }
  // every sample's cut before the change (thin, dashed), then the cut in force for the shown sample with its handle
  g.strokeStyle = T.muted; g.lineWidth = 1; g.setLineDash([3, 3]);
  for (const s of A.samples) { const v = (A.d.thresholds[s] || {})[ch]; if (v == null) continue; g.beginPath(); g.moveTo(px(v), M.t); g.lineTo(px(v), M.t + ph); g.stroke(); }
  g.setLineDash([]);
  if (A.mode === 'this') for (const s of A.samples) {
    if (s === A.focus || !A.own[s]) continue;
    const v = cutsOf(s)[ch]; g.strokeStyle = sampleColor(s); g.lineWidth = 1.4; g.beginPath(); g.moveTo(px(v), M.t); g.lineTo(px(v), M.t + ph); g.stroke();
  }
  const xc = px(cut);
  g.strokeStyle = T.ink; g.lineWidth = 2.2; g.beginPath(); g.moveTo(xc, M.t - 8); g.lineTo(xc, M.t + ph); g.stroke();
  g.fillStyle = T.ink; g.beginPath(); g.arc(xc, M.t - 10, 7, 0, Math.PI * 2); g.fill();
  g.fillStyle = T.onInk; g.font = `600 10px ${T.font}`; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText('↔', xc, M.t - 10);
  // the label: the population % in the shown sample with the edit (estimate now, exact after the dry run)
  const ex = exactFor(A.focus), est = estimate(A.focus);
  const lab = `${A.pop} ${f1(ex != null ? ex : est)}%${ex == null && A.dirty ? ' ≈' : ''}`;
  g.font = `600 12.5px ${T.font}`;
  const lw = g.measureText(lab).width + 14;
  const lx = rule.op === '>' ? Math.min(xc + 10, M.l + pw - lw - 4) : Math.max(xc - lw - 10, M.l + 4);
  g.fillStyle = T.ink; g.beginPath(); g.roundRect ? g.roundRect(lx, M.t + 8, lw, 22, 6) : g.rect(lx, M.t + 8, lw, 22); g.fill();
  g.fillStyle = T.onInk; g.textAlign = 'left'; g.fillText(lab, lx + 7, M.t + 19.5);
  // axes
  g.strokeStyle = T.hair; g.lineWidth = 1; g.strokeRect(M.l + 0.5, M.t + 0.5, pw - 1, ph - 1);
  g.fillStyle = T.muted; g.font = `11px ${T.font}`; g.textAlign = 'center'; g.textBaseline = 'top';
  for (const [v, t] of ticks(sc, xr[0], xr[1])) { const x = px(v); g.fillRect(x, M.t + ph, 1, 4); g.fillText(t, x, M.t + ph + 6); }
  g.fillStyle = T.ink; g.font = `12px ${T.font}`; g.textBaseline = 'alphabetic';
  g.fillText(axisName(ch, sc), M.l + pw / 2, h - 8);
  g.save(); g.translate(14, M.t + ph / 2); g.rotate(-Math.PI / 2); g.fillText('% of max', 0, 0); g.restore();
  return { kind: 'hist', px, ix, M, pw, ph, ch, handleX: xc };
}
// the 2-D plot's handles: draggable cut lines (two-rule gates) or the polygon's corners
function decorate2d(cv, got, sp) {
  const T = tokens(), g = cv.getContext('2d');
  const { px, py, M, pw } = got.map;
  g.save();
  if (sp.kind === '2d') {
    const P = polyOf(A.focus) || [];
    g.fillStyle = '#0072B2'; g.globalAlpha = 0.08; g.beginPath(); P.forEach(([x, y], i) => (i ? g.lineTo(px(x), py(y)) : g.moveTo(px(x), py(y)))); g.closePath(); g.fill(); g.globalAlpha = 1;
    for (const [x, y] of P) { g.fillStyle = T.surface; g.strokeStyle = T.ink; g.lineWidth = 1.6; g.beginPath(); g.arc(px(x), py(y), 5.5, 0, Math.PI * 2); g.fill(); g.stroke(); }
  } else {
    const c = cutsOf(A.focus);
    for (const [ch, axis] of [[sp.x, 'x'], [sp.y, 'y']]) {
      const v = c[ch]; if (v == null) continue;
      g.fillStyle = T.ink; g.beginPath();
      if (axis === 'x') g.arc(px(v), M.t + 7, 6, 0, Math.PI * 2); else g.arc(M.l + pw - 7, py(v), 6, 0, Math.PI * 2);
      g.fill();
    }
  }
  const ex = exactFor(A.focus), est = estimate(A.focus);
  const lab = `${A.pop} ${f1(ex != null ? ex : est)}%${ex == null && A.dirty ? ' ≈' : ''}`;
  g.font = `600 12.5px ${T.font}`; const lw = g.measureText(lab).width + 14;
  g.fillStyle = T.ink; g.beginPath(); g.roundRect ? g.roundRect(M.l + pw - lw - 8, M.t + 8, lw, 22, 6) : g.rect(M.l + pw - lw - 8, M.t + 8, lw, 22); g.fill();
  g.fillStyle = T.onInk; g.textAlign = 'left'; g.textBaseline = 'middle'; g.fillText(lab, M.l + pw - lw - 1, M.t + 19.5);
  g.restore();
}

// ------------------------------------------------------------------ the effect panel
function exactFor(s) {
  const p = A.preview && A.preview.populations && A.preview.populations[A.pop];
  return p && p[s] && A.preview._seq === A.seq ? p[s].after : null;
}
function drawEffect() {
  const el = document.querySelector('#adj-effect');
  if (!el) return;
  const P = A.preview && A.preview._seq === A.seq ? A.preview : null;
  const st = document.querySelector('#adj-status');
  if (st) st.textContent = !A.dirty ? 'Move the gate to see it' : A.waiting ? 'Dry run…' : P ? `Dry run, ${P.elapsed_s} s, nothing saved` : '';
  const parent = A.d.parent === 'root' ? 'all events' : A.d.parent;
  const rows = A.samples.map((s) => {
    const before = (stat(A.pop, s) || {}).pct_parent;
    const ex = P && P.populations[A.pop] && P.populations[A.pop][s] ? P.populations[A.pop][s].after : null;
    const after = !A.dirty ? before : ex != null ? ex : estimate(s);
    const excl = FB.data.samples.find((x) => x.name === s)?.excluded;
    const moved = A.dirty && after != null && before != null && Math.abs(after - before) >= 0.05;
    return `<tr class="${s === A.focus ? 'on' : ''} ${excl ? 'excl' : ''}"><td><span class="sdot" data-bg="${esc(sampleColor(s))}"></span>${esc(s)}${excl ? ' <span class="hint">excluded</span>' : ''}</td>
      <td class="num">${f1(before)}</td><td class="num ${moved ? 'chg' : ''}">${A.dirty ? `${f1(after)}${ex == null ? ' ≈' : ''}` : '–'}</td></tr>`;
  }).join('');
  const focusBefore = (stat(A.pop, A.focus) || {}).pct_parent, focusAfter = exactFor(A.focus) ?? (A.dirty ? estimate(A.focus) : null);
  let down = '';
  if (P) {
    const mets = Object.entries(P.metrics || {}).map(([name, vals]) => {
      const v = vals[A.focus]; if (!v) return '';
      return `<div class="adj-row"><span>${esc(name.replace(/_/g, ' '))}, ${esc(A.focus)}</span><span class="num">${f1(v.before)} → <b>${f1(v.after)}</b></span></div>`;
    }).join('');
    const inside = Object.entries(P.populations).filter(([p]) => p !== A.pop && insideOf(p)).map(([p, vals]) => {
      const v = vals[A.focus]; if (!v || v.before == null) return '';
      return `<div class="adj-row"><span>${esc(p)} in ${esc(popDesc(p).parent)}, ${esc(A.focus)}</span><span class="num">${f1(v.before)} → <b>${f1(v.after)}</b></span></div>`;
    }).join('');
    const tests = (P.tests || []).map((t) => `<div class="adj-row test"><span>${esc(groupsWords(t))} <span class="hint">${esc(t.test || '')}</span></span>
      <span class="num">p ${ptxt(t.before)} → <b>${ptxt(t.after)}</b></span></div>`).join('');
    down = `${mets}${inside}${tests || `<p class="hint">${esc(noTestWords())}</p>`}${(P.errors || []).length ? `<p class="hint err">${esc(P.errors.join('; '))}</p>` : ''}`;
  } else if (A.dirty) down = '<p class="hint">Recomputing the metrics and the test (dry run)…</p>';
  // the shown sample, then what follows downstream (metrics, populations inside, the test), then every sample
  el.innerHTML = `<div class="adj-row big"><span>${esc(A.pop)} in ${esc(A.focus)}, % of ${esc(parent)}</span><span class="num">${f1(focusBefore)} → <b>${A.dirty ? f1(focusAfter) : f1(focusBefore)}</b></span></div>
    ${down ? `<div class="adj-down">${down}</div>` : ''}
    <table class="fb-table adj-table"><thead><tr><th>Sample</th><th class="num">Now</th><th class="num">With the change</th></tr></thead><tbody>${rows}</tbody></table>`;
  const apply = document.querySelector('[data-adj="apply"]'), reset = document.querySelector('[data-adj="reset"]');
  if (apply) apply.disabled = !A.dirty || !changes().length;
  if (reset) reset.disabled = !A.dirty;
}
function insideOf(p) { let q = (popDesc(p) || {}).parent; while (q && q !== 'root') { if (q === A.pop) return true; q = (popDesc(q) || {}).parent; } return false; }
function groupsWords(t) { const g = Object.keys(t.means_after || t.means_before || {}); const n = String(t.name || '').replace(/_/g, ' '); return g.length ? `${g.join(' vs ')}, ${n}` : n; }
function noTestWords() {
  const groups = {};
  for (const s of FB.data.samples) if (!s.excluded && s.group) (groups[s.group] ||= []).push(s.name);
  const excl = FB.data.samples.filter((s) => s.excluded).map((s) => s.name);
  const g = Object.entries(groups);
  if (g.length < 2) return `No group test in this analysis: ${g.length ? `only ${g[0][0]} is left` : 'no groups are labeled'}${excl.length ? ` (${excl.join(', ')} excluded)` : ''}.`;
  return `No group test in this analysis${g.some(([, v]) => v.length < 3) ? ': fewer than 3 samples in a group' : ''}.`;
}

// ------------------------------------------------------------------ dry run
function schedule() {
  clearTimeout(A.timer);
  A.seq++;
  const seq = A.seq;
  drawEffect();
  if (!changes().length) { A.waiting = false; drawEffect(); return; }
  A.waiting = true; drawEffect();
  A.timer = setTimeout(async () => {
    if (!A || seq !== A.seq) return;
    try {
      const r = await A.ctx.api(`/api/runs/${encodeURIComponent(FB.run)}/board/preview`, { method: 'POST', json: { changes: changes() } });
      if (!A || seq !== A.seq) return;
      A.preview = { ...r, _seq: seq };
    } catch (e) { if (A && seq === A.seq) A.preview = { populations: {}, metrics: {}, tests: [], errors: [e.message], elapsed_s: 0, _seq: seq }; }
    if (!A || seq !== A.seq) return;
    A.waiting = false; drawAdj(); drawEffect();
  }, 220);
}
function setCut(ch, v) {
  if (!Number.isFinite(v)) return;
  if (A.mode === 'all') A.value[ch] = v; else (A.own[A.focus] ||= {})[ch] = v;
  A.dirty = true;
  const inp = adjRoot()?.querySelector(`input[data-cut="${CSS.escape(ch)}"]`);
  if (inp && document.activeElement !== inp) inp.value = sig(v);
}
function setPoly(P) {
  if (A.mode === 'all') A.poly = P; else A.ownPoly[A.focus] = P;
  A.dirty = true;
}
function curPoly() { return (A.mode === 'all' ? (A.dirty ? A.poly : A.d.polygons[A.focus]) : (A.ownPoly[A.focus] || A.d.polygons[A.focus])).map((p) => [...p]); }
function refresh(full) {
  drawAdj(); drawEffect();
  if (full) render();
  (A.embedded ? A.plotHost : document).querySelectorAll(A.embedded ? '.adj-stab' : '#adj-sheet .adj-stab').forEach((b) => { const s = b.dataset.adjSample; const tag = b.querySelector('.fb-tag'); if (ownMark(s) && !tag) b.insertAdjacentHTML('beforeend', '<span class="fb-tag">own cut</span>'); if (!ownMark(s) && tag) tag.remove(); });
}

// ------------------------------------------------------------------ pointer and keyboard
function local(e, cv) { const b = cv.getBoundingClientRect(); return [e.clientX - b.left, e.clientY - b.top]; }
document.addEventListener('pointerdown', (e) => {
  const cv = e.target.closest && e.target.closest('#adj-cv');
  if (!cv || !A || !A.plot) return;
  const [x, y] = local(e, cv);
  const sp = plotSpec();
  if (sp.kind === 'hist') {
    if (Math.abs(x - A.plot.handleX) < 12 || y < A.plot.M.t) A.drag = { kind: 'cut', ch: sp.x };
    else { A.drag = { kind: 'cut', ch: sp.x }; setCut(sp.x, A.plot.ix(x)); refresh(); }
  } else if (sp.kind === '2d-lines') {
    const { px, py } = A.plot.map, c = cutsOf(A.focus);
    const dx = c[sp.x] != null ? Math.abs(px(c[sp.x]) - x) : 1e9, dy = c[sp.y] != null ? Math.abs(py(c[sp.y]) - y) : 1e9;
    if (Math.min(dx, dy) < 12) A.drag = { kind: 'cut', ch: dx <= dy ? sp.x : sp.y, axis: dx <= dy ? 'x' : 'y' };
  } else {
    const { px, py } = A.plot.map, P = curPoly();
    let best = -1, bd = 12;
    P.forEach(([a, b], i) => { const dd = Math.hypot(px(a) - x, py(b) - y); if (dd < bd) { bd = dd; best = i; } });
    if (best >= 0) A.drag = { kind: 'vertex', i: best };
  }
  if (A.drag) { e.preventDefault(); cv.setPointerCapture?.(e.pointerId); }
});
document.addEventListener('pointermove', (e) => {
  if (!A || !A.drag) return;
  const cv = document.querySelector('#adj-cv'); if (!cv) return;
  const [x, y] = local(e, cv);
  if (A.drag.kind === 'cut') {
    if (plotSpec().kind === 'hist') setCut(A.drag.ch, A.plot.ix(Math.max(A.plot.M.l, Math.min(A.plot.M.l + A.plot.pw, x))));
    else setCut(A.drag.ch, A.drag.axis === 'x' ? A.plot.map.ix(x) : A.plot.map.iy(y));
  } else {
    const P = curPoly(); P[A.drag.i] = [A.plot.map.ix(x), A.plot.map.iy(y)]; setPoly(P);
  }
  A.preview = null;
  drawAdj(); drawEffect();
});
document.addEventListener('pointerup', () => {
  if (!A || !A.drag) return;
  A.drag = null;
  if (A.d.kind === '2d') { const box = adjRoot()?.querySelector('.adj-verts'); if (box) box.outerHTML = settingsHtml().split('<p class="hint">')[0]; }
  refresh(); schedule();
});
document.addEventListener('dblclick', (e) => {
  const cv = e.target.closest && e.target.closest('#adj-cv');
  if (!cv || !A || A.d.kind !== '2d' || !A.plot) return;
  e.preventDefault(); e.stopPropagation();
  const [x, y] = local(e, cv), { px, py, ix, iy } = A.plot.map;
  const P = curPoly();
  const hit = P.findIndex(([a, b]) => Math.hypot(px(a) - x, py(b) - y) < 9);
  if (hit >= 0) { if (P.length <= 3) return A.ctx.toast('A polygon needs at least 3 corners.', true); P.splice(hit, 1); }
  else {
    let best = 0, bd = Infinity;
    P.forEach(([a, b], k) => { const [c, dd] = P[(k + 1) % P.length]; const ax = px(a), ay = py(b), bx = px(c), by = py(dd);
      const t = Math.max(0, Math.min(1, ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / (((bx - ax) ** 2 + (by - ay) ** 2) || 1)));
      const q = (ax + t * (bx - ax) - x) ** 2 + (ay + t * (by - ay) - y) ** 2; if (q < bd) { bd = q; best = k; } });
    P.splice(best + 1, 0, [ix(x), iy(y)]);
  }
  setPoly(P); render(); schedule();
}, true);
document.addEventListener('input', (e) => {
  if (!A || !inAdj(e.target)) return;
  const t = e.target;
  if (t.dataset.cut !== undefined && t.value !== '') { setCut(t.dataset.cut, Number(t.value)); A.preview = null; drawAdj(); schedule(); }
  if ((t.dataset.vx !== undefined || t.dataset.vy !== undefined) && t.value !== '') {
    const P = curPoly(), i = +(t.dataset.vx ?? t.dataset.vy);
    P[i][t.dataset.vx !== undefined ? 0 : 1] = Number(t.value); setPoly(P); A.preview = null; drawAdj(); schedule();
  }
});
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && A && !A.embedded && document.querySelector('#adj-sheet')) closeAdjust(); });
document.addEventListener('click', async (e) => {
  if (!A || !inAdj(e.target)) return;
  const t = e.target.closest('[data-adj],[data-adj-mode],[data-adj-sample]');
  if (!t) return;
  e.stopPropagation();
  if (t.dataset.adjSample) {
    A.focus = t.dataset.adjSample;
    if (A.d.kind === 'threshold' && A.mode === 'all' && !A.dirty) A.value = { ...(A.d.thresholds[A.focus] || {}) };
    if (A.d.kind === '2d' && A.mode === 'all' && !A.dirty) A.poly = (A.d.polygons[A.focus] || []).map((p) => [...p]);
    try { await loadEvents(A.focus); } catch { /* the plot says so */ }
    A.onSample?.(A.focus);
    return render();
  }
  if (t.dataset.adjMode) {
    if (t.dataset.adjMode === A.mode) return;
    // carry the edit over: "all" -> this sample gets the common cut; "this" -> the common cut is this sample's
    if (t.dataset.adjMode === 'this') {
      if (A.dirty) { if (A.d.kind === '2d') A.ownPoly = { [A.focus]: A.poly.map((p) => [...p]) }; else A.own = { [A.focus]: { ...A.value } }; }
    } else if (A.d.kind === '2d') { if (A.ownPoly[A.focus]) A.poly = A.ownPoly[A.focus].map((p) => [...p]); else A.poly = (A.d.polygons[A.focus] || []).map((p) => [...p]); A.dirty = !!A.ownPoly[A.focus] || A.dirty; }
    else { A.value = { ...(A.d.thresholds[A.focus] || {}), ...(A.own[A.focus] || {}) }; A.dirty = !!A.own[A.focus] || A.dirty; }
    A.mode = t.dataset.adjMode;
    A.preview = null; render(); schedule(); return;
  }
  const a = t.dataset.adj;
  if (a === 'close') return closeAdjust();
  if (a === 'reset') {
    A.dirty = false; A.own = {}; A.ownPoly = {}; A.preview = null;
    if (A.d.kind === '2d') A.poly = (A.d.polygons[A.focus] || []).map((p) => [...p]); else A.value = { ...(A.d.thresholds[A.focus] || {}) };
    A.seq++; return render();
  }
  if (a === 'apply') {
    const ch = changes();
    if (!ch.length) return A.ctx.toast('Move the gate first.', true);
    t.disabled = true;
    const ctx = A.ctx;
    if (window.BAManual && window.BAManual.isManual(FB.run)) {   // built by hand (manual.js): the gate step itself changes
      const ok = await window.BAManual.applyGateChanges(FB.run, ch);
      if (ok) closeAdjust(); else t.disabled = false;
      return;
    }
    try {          // exactly what "Adjust gates…" sends: a new version from the recorded steps, without the model
      const r = await withEnvConfirm((allow) => ctx.api(`/api/runs/${encodeURIComponent(FB.run)}/regate`, { method: 'POST', json: { changes: ch, allow_env_change: allow } }));
      ctx.toast('Making the new version from the recorded steps (no model)…');
      window.BAKeep?.offerAdjust({ kind: 'gates', run: r.id, base: FB.run, changes: ch, label: `${A.pop} gate` });   // "Use this next time?"
      closeAdjust();
      await ctx.loadRuns();
      ctx.go(`#/run/${encodeURIComponent(r.id)}/analysis`);
    } catch (err) { t.disabled = false; ctx.toast(String(err.message || err), true); }
  }
});
function byHand() { return !!(window.BAManual && window.BAManual.isManual(FB.run)); }   // an analysis built by hand
window.addEventListener('resize', () => { if (A && document.querySelector('#adj-cv')) { clearTimeout(A.rt); A.rt = setTimeout(() => { if (!A) return; if (!A.embedded) fitSheet(); drawAdj(); }, 120); } });

// ------------------------------------------------------------------ "Adjust…" on the other assays: the live effect
// The review cards of a finished plate-reader, qPCR, IF/IHC or blot analysis (app.js showAdjust) get the same effect
// panel: each change is run as a dry run of the new version (POST .../adjust/preview) and the numbers the report cites,
// and the tests, are shown before and after. Apply stays the cards' own "Make a new version" button.
// TODO: the full plot-and-panel layout (a draggable cut on one large plot) for plate cut-offs and positivity thresholds;
// for now their cards keep their own plots and get this effect panel beside them.
let E = null;
export function mountAdjustEffect(root, { cards, run, api }) {
  if (!root || !cards || !cards.length) return;
  const sections = [...root.querySelectorAll('.adjust-card')];
  if (!sections.length) return;
  const grid = document.createElement('div');
  grid.className = 'adj-any';
  const left = document.createElement('div');
  sections[0].before(grid);
  grid.append(left);
  sections.forEach((s) => left.append(s));
  grid.insertAdjacentHTML('beforeend', `<aside class="adj-any-effect" id="adj-any-effect" aria-live="polite"><div class="fb-label adj-eff-h">Effect <span class="adj-status" id="adj-any-status"></span></div>
    <div id="adj-any-rows"><p class="hint">Change a cut-off, a threshold or an excluded well: the numbers the report cites are recomputed here before you make the new version (a dry run; nothing is saved).</p></div></aside>`);
  E = { root, cards, run, api, seq: 0, timer: null };
}
function collectAll() {
  return E.cards.map((r) => ({ kind: r.kind, decision: 'adjust', ...collectCard(r, E.root) })).filter((x) => Object.keys(x).length > 2);
}
function fmtAny(v, unit) {
  if (v == null) return 'n/a';
  if (typeof v !== 'number') return String(v);
  // counts exactly (3 significant digits showed 2977 cells as 2980); other values to 4 significant digits
  const s = unit === '%' ? v.toFixed(1) : Number.isInteger(v) ? v.toLocaleString() : Math.abs(v) < 0.001 && v !== 0 ? v.toExponential(2) : String(Number(v.toPrecision(4)));
  return s + (unit === '%' ? '%' : '');
}
function scheduleAny() {
  if (!E || !document.body.contains(E.root)) { E = null; return; }
  clearTimeout(E.timer);
  const seq = ++E.seq;
  E.timer = setTimeout(async () => {
    let responses;
    try { responses = collectAll(); } catch { return; }
    const st = document.querySelector('#adj-any-status'), rows = document.querySelector('#adj-any-rows');
    if (!st || !rows) return;
    if (!responses.length) { st.textContent = ''; return; }
    st.textContent = 'dry run…';
    try {
      const r = await E.api(`/api/runs/${encodeURIComponent(E.run)}/adjust/preview`, { method: 'POST', json: { responses } });
      if (!E || seq !== E.seq) return;
      st.textContent = `dry run, ${r.elapsed_s} s, nothing saved`;
      rows.innerHTML = r.rows.length ? r.rows.map((x) => `<div class="adj-row ${x.changed ? '' : 'same'}"><span>${esc(x.label || x.id)}</span>
        <span class="num">${esc(fmtAny(x.before, x.unit))} → <b>${esc(fmtAny(x.after, x.unit))}</b></span></div>`).join('')
        + `<p class="hint">${r.changed} stored number${r.changed === 1 ? '' : 's'} change${r.changed === 1 ? 's' : ''} in all${r.more ? `; ${r.more} more cited` : ''}.</p>`
        + ((r.errors || []).length ? `<p class="hint err">${esc(r.errors.join('; '))}</p>` : '')
        : '<p class="hint">No number the report cites changes.</p>';
    } catch (e) { if (E && seq === E.seq) { st.textContent = ''; rows.innerHTML = `<p class="hint err">${esc(e.message)}</p>`; } }
  }, 450);
}
for (const ev of ['input', 'change', 'pointerup', 'click']) {
  document.addEventListener(ev, (e) => { if (E && e.target.closest && e.target.closest('#adjust-editor') && !e.target.closest('#adj-any-effect')) scheduleAny(); });
}

// ------------------------------------------------------------------ the bench (bench_flow.js): the plot pane redrawn
// The Result pane is redrawn (a new sample, Before / After): the open gate goes on drawing into its new plot host.
export function adjustAttach(plotHost) {
  if (!A || !A.embedded || !plotHost) return false;
  A.plotHost = plotHost;
  plotHost.dataset.adjRoot = '1';
  renderEmbedded();
  return true;
}
export function adjustSetType(type) { if (A && A.embedded) { A.type = type; drawAdj(); } }
