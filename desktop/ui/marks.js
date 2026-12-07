// Segmentation from + / − marks, on the 3-D viewer's slices (assays/marks.py, web_viewer3d.py /marks/*).
//
// The scientist paints + on objects and − on background (or on false objects): brush strokes or boxes, on any plane.
// After each mark a pixel classifier (a random forest with a fixed seed, on Gaussian, LoG, DoG, gradient and
// structure-tensor features, anisotropic for the voxel size) is trained on this stack's marks and its probability is
// shown on the visible slices (a live preview). "Run on the whole stack" segments the stack exactly as the recorded step
// would, nothing saved; "Save as a step" makes a new version with ihc3d_segment_marked recorded (Adjust and replay give
// the same labels). The automatic segmentation can be the starting point (correct it with + and −). Where marks would
// help is suggested from the automatic segmentation's objects and checks; nothing is ever painted for the scientist.
//
//   attachMarks(viewer, ctx)   ctx: { api, base, run, src: {file} | {stack}, sources, finished, icon, toast, go }

import { PANELS } from './viewer3d.js';

const PLUS = '#009E73', MINUS = '#D55E00';            // Okabe-Ito bluish green and vermillion
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const enc = encodeURIComponent;
const PLANE_OF = { xy: 'xy', xz: 'xz', yz: 'yz' };

// a voxel position on panel k as a mark's in-plane point (xy: [x, y], xz: [x, z], yz: [y, z]) and back
const toPoint = (k, at) => (k === 'xy' ? [at[2], at[1]] : k === 'xz' ? [at[2], at[0]] : [at[1], at[0]]);
const pointPx = (k, pt, g) => (k === 'yz' ? [pt[1] * g.sh, pt[0] * g.sv] : [pt[0] * g.sh, pt[1] * g.sv]);

export function attachMarks(viewer, ctx) {
  const h = viewer.header;
  if (!h) return null;
  const stack = ctx.src.stack || h.name;
  const segArgs = (ctx.sources && ctx.sources.segment) || {};
  const S = {
    marks: [], tool: 'look', shape: 'stroke', radius: Math.max(0.3, Math.round((segArgs.nucleus_diameter_um || 6) * 0.08 * 10) / 10),
    draft: null, preview: {}, pending: null, live: true, seq: 0, info: null, run: null,
    diameter: segArgs.nucleus_diameter_um || null, threshold: 0.5, start: false, busy: false,
  };
  const hasAuto = !!viewer.hasLabels && !!(ctx.sources && (ctx.sources.stacks || []).some((s) => s.name === stack && s.has_labels));
  viewer.addTool(`<span class="mk-tools" role="group" aria-label="Marks">
      <span class="seg small" role="group" aria-label="Tool">
        <button type="button" data-mk-tool="look" class="on" aria-pressed="true" title="Look and pick objects">Look</button>
        <button type="button" data-mk-tool="plus" aria-pressed="false" title="Paint on objects"><span class="mk-dot plus" aria-hidden="true"></span>Object</button>
        <button type="button" data-mk-tool="minus" aria-pressed="false" title="Paint on background or false objects"><span class="mk-dot minus" aria-hidden="true"></span>Background</button>
      </span>
      <span class="seg small mk-shape" role="group" aria-label="Shape">
        <button type="button" data-mk-shape="stroke" class="on" aria-pressed="true" disabled>Brush</button><button type="button" data-mk-shape="box" aria-pressed="false" disabled>Box</button>
      </span>
      <label class="mk-brush hint">Size <input type="range" min="0.2" max="5" step="0.1" value="${S.radius}" data-mk-radius aria-label="Brush radius in µm" disabled> <span class="tnum" data-mk-rv>${S.radius} µm</span></label>
    </span>`);
  const side = viewer.side();
  side.insertAdjacentHTML('beforeend', `<section class="mk" data-mk aria-label="Segment from your marks">
      <h3 class="v3d-h">Segment from your marks</h3>
      <p class="hint mk-help">Paint <b class="mk-plus">Object</b> on a few nuclei and <b class="mk-minus">Background</b> around them, on any slice. The preview updates on these slices.</p>
      <div class="mk-count" data-mk-count></div>
      <ol class="mk-list" data-mk-list></ol>
      <div class="mk-row"><button type="button" class="btn small" data-mk="undo" disabled>Undo</button><button type="button" class="btn small" data-mk="clear" disabled>Clear</button>
        <label class="switch mk-live"><input type="checkbox" data-mk-live checked> Live preview</label></div>
      <details class="mk-set"><summary>Settings</summary>
        <label class="mk-f">Nucleus diameter <span><input type="number" class="num" min="2" max="60" step="0.5" value="${S.diameter ?? ''}" placeholder="from the stack" data-mk-diam> µm</span></label>
        <label class="mk-f">Object probability <span><input type="range" min="0.05" max="0.95" step="0.05" value="0.5" data-mk-th> <span class="tnum" data-mk-thv>0.5</span></span></label>
        ${hasAuto ? '<label class="switch"><input type="checkbox" data-mk-start> Start from the automatic segmentation</label>' : ''}
      </details>
      <p class="hint mk-status" data-mk-status role="status"></p>
      <div class="mk-row"><button type="button" class="btn small" data-mk="run" disabled>Run on the whole stack</button>
        <button type="button" class="btn small primary" data-mk="save" disabled title="${ctx.finished ? 'A new version with this step recorded' : 'Available once the analysis has finished'}">Save as a step</button></div>
      <div class="mk-result" data-mk-result></div>
      <div class="mk-sug" data-mk-sug></div>
    </section>`);
  const root = side.querySelector('[data-mk]');
  const bar = viewer.root.querySelector('.mk-tools');

  function settings() {
    const s = { probability_threshold: S.threshold };
    if (S.diameter) s.nucleus_diameter_um = S.diameter;
    if (S.start) s.start_from = 'automatic';
    return s;
  }
  const body = (extra = {}) => ({ ...(ctx.src.stack ? { stack: ctx.src.stack } : { file: ctx.src.file }), marks: S.marks, settings: settings(), ...extra });

  function drawList() {
    const np = S.marks.filter((m) => m.label === '+').length, nm = S.marks.length - np;
    root.querySelector('[data-mk-count]').innerHTML = S.marks.length ? `<span class="mk-plus">${np} on objects</span>, <span class="mk-minus">${nm} on background</span>` : '';
    root.querySelector('[data-mk-list]').innerHTML = S.marks.map((m, i) => `<li><button type="button" class="linkish" data-mk-go="${i}"><span class="mk-dot ${m.label === '+' ? 'plus' : 'minus'}" aria-hidden="true"></span>${m.kind === 'box' ? 'Box' : 'Stroke'} on ${PANELS[m.plane].label} ${PANELS[m.plane].axis} ${m.index + 1}</button><button type="button" class="icon-btn small" data-mk-del="${i}" aria-label="Remove this mark">${ctx.icon('x', 13)}</button></li>`).join('');
    const ok = np > 0 && nm > 0;
    root.querySelector('[data-mk="undo"]').disabled = !S.marks.length;
    root.querySelector('[data-mk="clear"]').disabled = !S.marks.length;
    root.querySelector('[data-mk="run"]').disabled = !ok || S.busy;
    root.querySelector('[data-mk="save"]').disabled = !ok || S.busy || !ctx.finished;
    if (!ok && S.marks.length) status(np ? 'Now paint some background (−) as well.' : 'Now paint on some objects (+) as well.');
  }
  function status(t) { root.querySelector('[data-mk-status]').textContent = t || ''; }

  // ---- painting on the slices
  const tool = {
    down(k, at) {
      const plane = PLANE_OF[k], p = PANELS[k];
      S.draft = { label: S.tool === 'plus' ? '+' : '-', kind: S.shape, plane, index: viewer.cross[p.n], points: [toPoint(k, at)], radius_um: S.radius, stack };
      if (S.shape === 'box') S.draft.points.push(toPoint(k, at));
      viewer.redraw();
    },
    move(k, at) {
      if (!S.draft || S.draft.plane !== PLANE_OF[k]) return;
      const pt = toPoint(k, at);
      if (S.draft.kind === 'box') S.draft.points[1] = pt;
      else {
        const last = S.draft.points[S.draft.points.length - 1];
        if (Math.hypot(pt[0] - last[0], pt[1] - last[1]) < 0.6) return;
        S.draft.points.push(pt);
      }
      viewer.redraw();
    },
    up() {
      if (!S.draft) return;
      const m = S.draft;
      S.draft = null;
      m.points = m.points.map(([u, v]) => [Math.round(u * 10) / 10, Math.round(v * 10) / 10]);
      if (m.kind === 'box' && Math.abs(m.points[0][0] - m.points[1][0]) < 1 && Math.abs(m.points[0][1] - m.points[1][1]) < 1) { viewer.redraw(); return; }
      S.marks.push(m);
      drawList();
      schedulePreview(60);
      viewer.redraw();
    },
  };
  viewer.addLayer((c2d, k, g) => {
    const p = PANELS[k];
    const idx = viewer.cross[p.n];
    // the live preview: P(object) as a cerulean wash, its threshold as a line
    const pv = S.preview[p.axis];
    if (pv && pv.index === idx && S.live) {
      const img = probImage(pv, k === 'yz', S.threshold);
      const off = document.createElement('canvas'); off.width = img.width; off.height = img.height;
      off.getContext('2d').putImageData(img, 0, 0);
      c2d.imageSmoothingEnabled = false;
      c2d.drawImage(off, 0, 0, g.w, g.h);
    }
    const sp = viewer.header.spacing_um || [1, 1, 1];
    for (const m of [...S.marks, ...(S.draft ? [S.draft] : [])]) {
      if (m.plane !== PLANE_OF[k] || m.index !== idx) continue;
      c2d.strokeStyle = m.label === '+' ? PLUS : MINUS;
      c2d.fillStyle = m.label === '+' ? 'rgba(0,158,115,.25)' : 'rgba(213,94,0,.25)';
      if (m.kind === 'box') {
        const [a, b] = m.points.map((pt) => pointPx(k, pt, g));
        c2d.lineWidth = 2; c2d.setLineDash([]);
        c2d.fillRect(Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.abs(a[0] - b[0]), Math.abs(a[1] - b[1]));
        c2d.strokeRect(Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.abs(a[0] - b[0]), Math.abs(a[1] - b[1]));
        continue;
      }
      const rpx = Math.max(2, m.radius_um / sp[p.h] * g.sh);
      c2d.lineWidth = 2 * rpx; c2d.lineCap = 'round'; c2d.lineJoin = 'round'; c2d.globalAlpha = 0.8;
      c2d.beginPath();
      m.points.forEach((pt, i) => { const [x, y] = pointPx(k, pt, g); if (i) c2d.lineTo(x + 0.5 * g.sh, y + 0.5 * g.sv); else c2d.moveTo(x + 0.5 * g.sh, y + 0.5 * g.sv); });
      if (m.points.length === 1) { const [x, y] = pointPx(k, m.points[0], g); c2d.lineTo(x + 0.5 * g.sh + 0.01, y + 0.5 * g.sv); }
      c2d.stroke(); c2d.globalAlpha = 1;
    }
  });

  // ---- the live preview on the visible planes
  function schedulePreview(ms = 250) {
    clearTimeout(S.pending);
    if (!S.live) return;
    const np = S.marks.filter((m) => m.label === '+').length;
    if (!np || np === S.marks.length) return;
    S.pending = setTimeout(runPreview, ms);
  }
  async function runPreview() {
    const seq = ++S.seq;
    status('Training on your marks…');
    const [z, y, x] = viewer.cross;
    try {
      const r = await ctx.api(`/api/runs/${enc(ctx.run)}/marks/preview`, { method: 'POST', json: body({ planes: { z, y, x } }) });
      if (seq !== S.seq) return;
      S.preview = {};
      for (const [ax, pl] of Object.entries(r.planes)) {
        const bin = atob(pl.probability), a = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) a[i] = bin.charCodeAt(i);
        S.preview[ax] = { index: pl.index, shape: pl.shape, prob: a };
      }
      S.info = r.classifier;
      if (!S.diameter && r.diameter_um) { S.diameter = r.diameter_um; root.querySelector('[data-mk-diam]').placeholder = `${r.diameter_um} (estimated)`; }
      const mv = r.classifier.marked_voxels || {};
      status(`Preview from ${mv['+'] || 0} object and ${mv['-'] || 0} background voxels${r.classifier.oob_accuracy != null ? `; right on ${Math.round(100 * r.classifier.oob_accuracy)}% of held-out marks` : ''} (${r.elapsed_s} s). Nothing saved.`);
      viewer.redraw();
    } catch (e) {
      if (seq === S.seq) status(e.message);
    }
  }
  viewer.on('cross', () => { if (S.marks.length) schedulePreview(320); });

  // ---- the whole stack, then a step
  async function runWhole() {
    S.busy = true; drawList();
    const res = root.querySelector('[data-mk-result]');
    res.innerHTML = '<div class="mk-progress"><span class="spinner" aria-hidden="true"></span> Segmenting the whole stack from your marks…</div>';
    try {
      let r = await ctx.api(`/api/runs/${enc(ctx.run)}/marks/run`, { method: 'POST', json: body() });
      while (r && r.pending) {
        await new Promise((ok) => setTimeout(ok, 500));
        res.querySelector('.mk-progress').lastChild.textContent = ` ${(r.progress && r.progress.step) || 'Working'}…`;
        r = await ctx.api(`/api/runs/${enc(ctx.run)}/marks/run/${enc(r.pending)}`);
      }
      S.run = r;
      await viewer.setLabels(r.labels);
      const acc = r.classifier && r.classifier.oob_accuracy;
      res.innerHTML = `<div class="mk-done" role="status"><b class="tnum">${r.count}</b> objects${r.count_complete != null && r.count_complete !== r.count ? ` (${r.count_complete} not cut by the stack)` : ''}${acc != null ? `; classifier right on ${Math.round(acc * 100)}% of held-out marks` : ''}. <span class="hint">Shown as outlines and surfaces; not saved yet (${r.elapsed_s} s).</span></div>
        ${(r.findings || []).map((f) => `<p class="mk-find sev-${esc(f.severity)}">${esc(f.message)}</p>`).join('')}`;
    } catch (e) {
      res.innerHTML = `<p class="mk-find sev-warn">${esc(e.message)}</p>`;
    }
    S.busy = false; drawList();
  }
  async function save() {
    S.busy = true; drawList();
    try {
      const { withEnvConfirm } = await import('./environment.js');
      const r = await withEnvConfirm((allow) => ctx.api(`/api/runs/${enc(ctx.run)}/marks/save`, { method: 'POST', json: body({ allow_env_change: allow }) }));
      (ctx.toast || (() => {}))('Making the new version with your marks, from the recorded steps (no model)…');
      if (ctx.loadRuns) await ctx.loadRuns();
      const go = ctx.go || ((h) => { location.hash = h; });
      go(`#/run/${enc(r.id)}/analysis`);
    } catch (e) {
      status(e.message);
      S.busy = false; drawList();
    }
  }

  // ---- where marks would help (from the automatic segmentation; the scientist paints)
  async function suggestions() {
    if (!hasAuto) return;
    let r;
    try { r = await ctx.api(`/api/runs/${enc(ctx.run)}/marks/suggest?stack=${enc(stack)}`); } catch { return; }
    const el = root.querySelector('[data-mk-sug]');
    if (!(r.suggestions || []).length && !(r.findings || []).length) { el.innerHTML = ''; return; }
    el.innerHTML = `<h4 class="mk-h4">Where marks would help</h4>
      <ul class="mk-sugs">${r.suggestions.map((s, i) => `<li><button type="button" class="linkish" data-mk-sug="${i}">Object ${s.label}</button>: ${esc(s.reason)} <span class="hint">${esc(s.mark)}.</span></li>`).join('')}</ul>
      <p class="hint">${esc(r.note || '')}</p>`;
    el._sug = r.suggestions;
  }

  // ---- events
  bar.addEventListener('click', (e) => {
    const t = e.target.closest('[data-mk-tool],[data-mk-shape]');
    if (!t) return;
    if (t.dataset.mkTool) {
      S.tool = t.dataset.mkTool;
      bar.querySelectorAll('[data-mk-tool]').forEach((b) => { const on = b === t; b.classList.toggle('on', on); b.setAttribute('aria-pressed', on); });
      const painting = S.tool !== 'look';
      // the shape and size stay where they are (no layout shift); they apply while painting
      bar.querySelectorAll('[data-mk-shape]').forEach((b) => { b.disabled = !painting; });
      bar.querySelector('[data-mk-radius]').disabled = !painting || S.shape === 'box';
      viewer.setPointerTool(painting ? tool : null);
      if (painting && viewer.tab !== 'slices') viewer.root.querySelector('[data-v3d-tab="slices"]').click();
    } else {
      S.shape = t.dataset.mkShape;
      bar.querySelectorAll('[data-mk-shape]').forEach((b) => { const on = b === t; b.classList.toggle('on', on); b.setAttribute('aria-pressed', on); });
      bar.querySelector('[data-mk-radius]').disabled = S.shape === 'box';
    }
  });
  bar.addEventListener('input', (e) => {
    if (e.target.dataset.mkRadius !== undefined) { S.radius = +e.target.value; bar.querySelector('[data-mk-rv]').textContent = `${S.radius} µm`; }
  });
  root.addEventListener('click', (e) => {
    const t = e.target.closest('[data-mk],[data-mk-go],[data-mk-del],[data-mk-sug]');
    if (!t) return;
    if (t.dataset.mk === 'undo') { S.marks.pop(); drawList(); schedulePreview(); viewer.redraw(); }
    else if (t.dataset.mk === 'clear') { S.marks = []; S.preview = {}; drawList(); status(''); viewer.redraw(); }
    else if (t.dataset.mk === 'run') runWhole();
    else if (t.dataset.mk === 'save') save();
    else if (t.dataset.mkGo !== undefined) {
      const m = S.marks[+t.dataset.mkGo], p = PANELS[m.plane];
      viewer.cross[p.n] = m.index;
      jumpTo(viewer.cross);
    } else if (t.dataset.mkDel !== undefined) { S.marks.splice(+t.dataset.mkDel, 1); drawList(); schedulePreview(); viewer.redraw(); }
    else if (t.dataset.mkSug !== undefined) {
      const s = root.querySelector('[data-mk-sug]')._sug[+t.dataset.mkSug];
      jumpTo([Math.round(s.z), Math.round(s.y), Math.round(s.x)]);
      if (viewer.labels) viewer.select(s.label);
    }
  });
  root.addEventListener('change', (e) => {
    const t = e.target;
    if (t.dataset.mkLive !== undefined) { S.live = t.checked; if (S.live) schedulePreview(0); else viewer.redraw(); }
    if (t.dataset.mkDiam !== undefined) { S.diameter = t.value ? +t.value : null; schedulePreview(); }
    if (t.dataset.mkStart !== undefined) { S.start = t.checked; schedulePreview(0); }
  });
  root.addEventListener('input', (e) => {
    if (e.target.dataset.mkTh !== undefined) { S.threshold = +e.target.value; root.querySelector('[data-mk-thv]').textContent = S.threshold; viewer.redraw(); }
  });
  function jumpTo(c) {
    const sh = viewer.header.shape;
    viewer.cross = c.map((v, i) => Math.max(0, Math.min(sh[i] - 1, v)));
    viewer.root.querySelectorAll('[data-v3d-plane]').forEach((sl) => { sl.value = viewer.cross[PANELS[sl.dataset.v3dPlane].n]; });
    if (viewer.tab !== 'slices') viewer.root.querySelector('[data-v3d-tab="slices"]').click(); else viewer.redrawSoon(true);
    schedulePreview(200);
  }
  drawList();
  suggestions();
  return S;
}

// where the classifier says "object" (P above the threshold): a cerulean wash, stronger the surer it is; nothing below
function probImage(pv, transpose, th) {
  const [R, C] = pv.shape, W = transpose ? R : C, H = transpose ? C : R;
  const img = new ImageData(W, H), d = img.data, P = pv.prob, t = th * 255;
  for (let r = 0; r < R; r++) for (let c = 0; c < C; c++) {
    const v = P[r * C + c];
    if (v < t) continue;
    const x = transpose ? r : c, y = transpose ? c : r, i = (y * W + x) * 4;
    d[i] = 62; d[i + 1] = 143; d[i + 2] = 214; d[i + 3] = Math.round(70 + 60 * (v - t) / Math.max(1, 255 - t));
  }
  return img;
}
