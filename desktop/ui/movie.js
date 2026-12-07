// Publication movies (movie.py, tools_marks.render_movie, web_viewer3d.py /movie/*): a rotating 3-D view or a z-sweep of
// the stack in the viewer, with a scale bar in µm, the channels' names in their colours, the plane, time or angle, and
// the segmentation's outlines when asked. The frames are rendered on the server from the data with the channels,
// colours and contrast the viewer shows. Output: an H.264 MP4 when the server has an encoder, always a zip of PNG
// frames at the chosen size and frame rate (for a journal-grade encode elsewhere), and, when the server has no encoder,
// a WebM (or MP4 where the browser can) recorded here with MediaRecorder from those frames. "Add to the analysis as a
// step" records the settings as a step (a new version), so Figures lists the movie with its provenance.
//
//   attachMovieButton(viewer, ctx)     a "Make a movie" button in the viewer's toolbar, and its dialog
//   mountMovieList(container, ctx)     the Movies section of the Figures stage
//   benchMovieCard(body, step, ctx)    the movie of a render_movie step in the bench's Result pane

import { svgIcon } from './viewer3d.js';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const enc = encodeURIComponent;
const SIZES = [['1920x1080', '1920 × 1080 (HD)'], ['1280x720', '1280 × 720'], ['1080x1080', '1080 × 1080 (square)'], ['3840x2160', '3840 × 2160 (4K)'], ['960x540', '960 × 540 (draft)']];
const KIND_WORDS = { rotate: 'Rotation', zsweep: 'Z-sweep', timelapse: 'Time-lapse' };

export function attachMovieButton(viewer, ctx) {
  if (!viewer.header || viewer.header.shape[0] < 2) return;
  const t = viewer.addTool(`<button type="button" class="btn small v3d-moviebtn" data-movie-open>${svgIcon('film', 15)}Make a movie</button>`);
  t.querySelector('[data-movie-open]').addEventListener('click', () => openDialog(viewer, ctx));
}

function settingsFrom(form, viewer) {
  const f = new FormData(form);
  const [w, h] = String(f.get('size') || '1280x720').split('x').map(Number);
  const mode = f.get('mode');
  const s = { mode, width: w, height: h, fps: +f.get('fps'), quality: f.get('quality'), background: f.get('background'),
    overlay: f.get('overlay') === 'on', labels: f.get('labels') === 'on', stamp: f.get('stamp') === 'on',
    title: (f.get('title') || '').trim(), channels: viewer.channels() };
  const sb = f.get('scalebar');
  s.scale_bar_um = sb === 'auto' ? 'auto' : sb === 'none' ? 'none' : +f.get('scalebar_um') || 'auto';
  if (mode === 'rotate') {
    s.seconds = +f.get('seconds');
    s.path = { axis: f.get('axis'), start_deg: +f.get('start'), end_deg: +f.get('end'), tilt_deg: +f.get('tilt'), ease: f.get('ease') === 'on' };
  } else {
    s.z_range = [Math.max(0, +f.get('z0') - 1), Math.max(0, +f.get('z1') - 1)];
    s.there_and_back = f.get('back') === 'on';
  }
  return s;
}

function openDialog(viewer, ctx) {
  document.querySelector('dialog.mv-dialog')?.remove();
  const h = viewer.header, Z = h.shape[0];
  const enc0 = (ctx.sources && ctx.sources.encoder) || null;
  const d = document.createElement('dialog');
  d.className = 'mv-dialog';
  d.setAttribute('aria-label', 'Make a movie');
  d.innerHTML = `<form method="dialog" class="mv-form">
    <header class="mv-head"><h2>Make a movie of ${esc(ctx.src.stack || h.name)}</h2><button type="button" class="icon-btn small" data-mv-close aria-label="Close">${ctx.icon('x', 16)}</button></header>
    <div class="mv-grid">
      <fieldset class="mv-sec"><legend>Kind</legend>
        <div class="seg small" role="radiogroup" aria-label="Kind">
          <label><input type="radio" name="mode" value="rotate" checked><span>Rotation</span></label>
          <label><input type="radio" name="mode" value="zsweep"><span>Z-sweep</span></label>
        </div>
        <div class="mv-rot" data-mv-rot>
          <label class="mv-f">Turn <select name="axis"><option value="y">Left to right</option><option value="x">Top over bottom</option></select></label>
          <label class="mv-f">From <span><input class="num" type="number" name="start" value="0" min="-720" max="720" step="5"> °</span></label>
          <label class="mv-f">To <span><input class="num" type="number" name="end" value="360" min="-720" max="720" step="5"> °</span></label>
          <label class="mv-f">Tilt <span><input class="num" type="number" name="tilt" value="20" min="-89" max="89" step="1"> °</span></label>
          <label class="mv-f">Length <span><input class="num" type="number" name="seconds" value="6" min="0.5" max="60" step="0.5"> s</span></label>
          <label class="switch"><input type="checkbox" name="ease"> Ease in and out</label>
        </div>
        <div class="mv-sweep" data-mv-sweep hidden>
          <label class="mv-f">Planes <span><input class="num" type="number" name="z0" value="1" min="1" max="${Z}"> to <input class="num" type="number" name="z1" value="${Z}" min="1" max="${Z}"></span></label>
          <label class="switch"><input type="checkbox" name="back"> There and back</label>
        </div>
      </fieldset>
      <fieldset class="mv-sec"><legend>Frames</legend>
        <label class="mv-f">Size <select name="size">${SIZES.map(([v, l]) => `<option value="${v}" ${v === '1280x720' ? 'selected' : ''}>${l}</option>`).join('')}</select></label>
        <label class="mv-f">Frame rate <span><input class="num" type="number" name="fps" value="24" min="1" max="60" step="1"> fps</span></label>
        <label class="mv-f">Quality <select name="quality"><option value="draft">Draft (quick)</option><option value="standard" selected>Standard</option><option value="high">High</option></select></label>
        <label class="mv-f">Background <select name="background"><option value="black">Black</option><option value="white">White</option></select></label>
      </fieldset>
      <fieldset class="mv-sec"><legend>On screen</legend>
        <label class="mv-f">Scale bar <span><select name="scalebar"><option value="auto">Automatic</option><option value="um">Length</option><option value="none">None</option></select> <input class="num" type="number" name="scalebar_um" value="10" min="0.1" step="0.1" aria-label="Scale bar length in µm"> µm</span></label>
        <label class="switch"><input type="checkbox" name="labels" checked> Channel names in their colours</label>
        <label class="switch"><input type="checkbox" name="stamp" checked> Plane or angle</label>
        <label class="switch" ${viewer.labels ? '' : 'hidden'}><input type="checkbox" name="overlay" ${viewer.labels ? 'checked' : ''}> Outline the objects</label>
        <label class="mv-f mv-title">Title <input type="text" name="title" maxlength="120" placeholder="Optional"></label>
        <p class="hint">Channels, colours and contrast as shown in the viewer: ${viewer.channels().filter((c) => c.on).map((c) => esc(c.name)).join(', ') || 'none shown'}.</p>
      </fieldset>
    </div>
    <p class="hint mv-enc" data-mv-enc>${enc0 ? (enc0.server_mp4 ? 'This computer writes MP4 (H.264) and the PNG frames.' : 'No video encoder on this computer: the PNG frames are written, and this window records a WebM from them.') : ''}</p>
    <div class="mv-out" data-mv-out></div>
    <footer class="mv-foot"><button type="button" class="btn primary" data-mv-render>Render</button>
      <button type="button" class="btn" data-mv-save ${ctx.finished ? '' : 'disabled'} title="${ctx.finished ? 'Records the settings as a step (a new version); Figures lists the movie' : 'Available once the analysis has finished'}">Add to the analysis as a step</button>
      <span class="grow"></span><button type="button" class="btn" data-mv-close>Close</button></footer>
  </form>`;
  document.body.appendChild(d);
  const form = d.querySelector('form');
  const out = d.querySelector('[data-mv-out]');
  const sync = () => { const m = new FormData(form).get('mode'); d.querySelector('[data-mv-rot]').hidden = m !== 'rotate'; d.querySelector('[data-mv-sweep]').hidden = m !== 'zsweep'; form.fps.value = m === 'rotate' ? (form.fps.value === '10' ? 24 : form.fps.value) : (form.fps.value === '24' ? 10 : form.fps.value); };
  form.addEventListener('change', (e) => { if (e.target.name === 'mode') sync(); });
  d.addEventListener('click', (e) => { if (e.target.closest('[data-mv-close]')) d.close(); });
  d.addEventListener('close', () => d.remove());
  d.querySelector('[data-mv-render]').addEventListener('click', () => render(viewer, ctx, settingsFrom(form, viewer), out, d));
  d.querySelector('[data-mv-save]').addEventListener('click', () => saveStep(viewer, ctx, settingsFrom(form, viewer), out, d));
  if (!enc0) ctx.api(`/api/runs/${enc(ctx.run)}/movie/encoder`).then((e) => { d.querySelector('[data-mv-enc]').textContent = e.server_mp4 ? 'This computer writes MP4 (H.264) and the PNG frames.' : 'No video encoder on this computer: the PNG frames are written, and this window records a WebM from them.'; }).catch(() => {});
  d.showModal();
}

const srcBody = (ctx) => (ctx.src.stack ? { stack: ctx.src.stack } : { file: ctx.src.file });

async function render(viewer, ctx, settings, out, dlg) {
  const btn = dlg.querySelector('[data-mv-render]');
  btn.disabled = true;
  out.innerHTML = '<div class="mv-progress" role="status"><div class="br-progress-bar"><span data-w="0"></span></div><span data-mv-p>Rendering the frames on this computer…</span></div>';
  try {
    let r = await ctx.api(`/api/runs/${enc(ctx.run)}/movie/render`, { method: 'POST', json: { ...srcBody(ctx), settings } });
    while (r && r.pending) {
      await new Promise((ok) => setTimeout(ok, 400));
      const g = r.progress || {};
      const bar = out.querySelector('[data-w]');
      if (bar && g.total) bar.style.width = `${Math.round(100 * g.done / g.total)}%`;
      const p = out.querySelector('[data-mv-p]'); if (p && g.total) p.textContent = `Rendering frame ${g.done} of ${g.total}…`;
      r = await ctx.api(`/api/runs/${enc(ctx.run)}/movie/render/${enc(r.pending)}`);
    }
    showResult(r, ctx, out, settings);
  } catch (e) {
    out.innerHTML = `<p class="mv-err">${esc(e.message)}</p>`;
  }
  btn.disabled = false;
}

function showResult(r, ctx, out, settings) {
  const u = (k) => (r.urls[k] ? `${ctx.base}${r.urls[k]}` : null);
  const words = `${KIND_WORDS[r.settings.mode] || r.settings.mode}, ${r.frames} frames at ${r.settings.fps} fps (${r.seconds} s), ${r.settings.width} × ${r.settings.height}`;
  out.innerHTML = `<div class="mv-result">
      ${u('mp4') ? `<video class="mv-video" src="${esc(u('mp4'))}" controls loop playsinline aria-label="${esc(words)}"></video>` : `<img class="mv-video" src="${esc(u('poster'))}" alt="${esc(`Poster frame: ${words}`)}">`}
      <div class="mv-rside"><p><b>${esc(words)}</b></p>
        <p class="hint">${r.encoder ? `Encoded here with ${esc(r.encoder)}.` : 'No encoder on this computer: record a WebM below, or encode the PNG frames elsewhere.'}</p>
        <div class="mv-dl">${u('mp4') ? `<a class="btn small" href="${esc(u('mp4'))}" download>Download MP4</a>` : ''}
          <a class="btn small" href="${esc(u('frames_zip'))}" download>PNG frames (zip)</a>
          <button type="button" class="btn small" data-mv-webm>Record ${typeof MediaRecorder !== 'undefined' && MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported('video/mp4;codecs=avc1') ? 'MP4' : 'WebM'} in this window</button></div>
        <p class="hint">The zip holds every frame at ${r.settings.width} × ${r.settings.height} and movie.json (the settings and an ffmpeg line for a journal encode). Not saved to the analysis until you add it as a step.</p>
        <div data-mv-rec></div></div></div>`;
  out.querySelector('[data-mv-webm]').addEventListener('click', (e) => recordInBrowser(r, ctx, out.querySelector('[data-mv-rec]'), e.target));
}

// MediaRecorder from the server's PNG frames, drawn at the movie's frame rate onto a canvas of its size
async function recordInBrowser(r, ctx, el, btn) {
  if (typeof MediaRecorder === 'undefined') { el.innerHTML = '<p class="mv-err">This window cannot record video; use the PNG frames.</p>'; return; }
  btn.disabled = true;
  const W = r.settings.width, H = r.settings.height, fps = r.settings.fps, n = r.frames;
  const types = ['video/mp4;codecs=avc1', 'video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm'];
  const type = types.find((t) => MediaRecorder.isTypeSupported(t)) || '';
  el.innerHTML = '<p class="hint" data-rec-p>Loading the frames…</p>';
  const frames = [];
  for (let i = 1; i <= n; i++) {
    const img = new Image();
    img.src = `${ctx.base}${r.urls.frames_zip}?frame=${i}`;
    await img.decode();
    frames.push(img);
    if (i % 10 === 0) el.querySelector('[data-rec-p]').textContent = `Loading the frames… ${i} of ${n}`;
  }
  const c = document.createElement('canvas'); c.width = W; c.height = H;
  const g = c.getContext('2d');
  g.drawImage(frames[0], 0, 0);
  const stream = c.captureStream(0);
  const track = stream.getVideoTracks()[0];
  const rec = new MediaRecorder(stream, { mimeType: type || undefined, videoBitsPerSecond: Math.round(W * H * fps * 0.15) });
  const chunks = [];
  rec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
  const done = new Promise((ok) => { rec.onstop = ok; });
  rec.start();
  el.querySelector('[data-rec-p]').textContent = `Recording ${n} frames at ${fps} fps (${(n / fps).toFixed(1)} s)…`;
  const t0 = performance.now();
  for (let i = 0; i < n; i++) {
    g.drawImage(frames[i], 0, 0, W, H);
    if (track.requestFrame) track.requestFrame();
    const wait = t0 + (i + 1) * 1000 / fps - performance.now();
    await new Promise((ok) => setTimeout(ok, Math.max(0, wait)));
  }
  rec.stop();
  await done;
  const blob = new Blob(chunks, { type: type || 'video/webm' });
  const ext = (type || '').includes('mp4') ? 'mp4' : 'webm';
  const href = URL.createObjectURL(blob);
  el.innerHTML = `<p><a class="btn small" href="${href}" download="${esc(r.name)}.${ext}">Download the ${ext.toUpperCase()} (${(blob.size / 1e6).toFixed(1)} MB)</a></p><p class="hint">Recorded in this window from the PNG frames (${esc(type || 'browser default')}).</p>`;
  btn.disabled = false;
}

async function saveStep(viewer, ctx, settings, out, dlg) {
  const btn = dlg.querySelector('[data-mv-save]');
  btn.disabled = true;
  try {
    const { withEnvConfirm } = await import('./environment.js');
    const r = await withEnvConfirm((allow) => ctx.api(`/api/runs/${enc(ctx.run)}/movie/save`, { method: 'POST', json: { ...srcBody(ctx), settings, allow_env_change: allow } }));
    (ctx.toast || (() => {}))('Making the new version with the movie step, from the recorded steps (no model)…');
    dlg.close();
    if (ctx.loadRuns) await ctx.loadRuns();
    const go = ctx.go || ((h) => { location.hash = h; });
    go(`#/run/${enc(r.id)}/figures`);
  } catch (e) {
    out.insertAdjacentHTML('afterbegin', `<p class="mv-err">${esc(e.message)}</p>`);
    btn.disabled = false;
  }
}

// ------------------------------------------------------------------ Figures: the movies of this version
export async function mountMovieList(container, ctx) {
  const run = ctx.run && ctx.run.id;
  if (!run) return;
  let r;
  try { r = await ctx.api(`/api/runs/${enc(run)}/movies`); } catch { return; }
  document.getElementById('movie-list')?.remove();
  if (!(r.movies || []).length) return;
  const sec = document.createElement('section');
  sec.id = 'movie-list';
  sec.className = 'mv-list';
  sec.setAttribute('aria-label', 'Movies');
  sec.innerHTML = `<div class="mv-listhead"><h2>${svgIcon('film', 16)} Movies</h2><span class="hint">${r.movies.length} movie${r.movies.length > 1 ? 's' : ''}, each made by a recorded step</span></div>
    <ul class="mv-cards">${r.movies.map((m) => movieCard(m, ctx)).join('')}</ul>`;
  container.appendChild(sec);
}
function movieCard(m, ctx) {
  const s = m.settings || {}, u = (k) => (m.urls && m.urls[k] ? `${ctx.base}${m.urls[k]}` : null);
  const what = s.mode === 'rotate' ? `turning ${s.path && s.path.axis === 'x' ? 'top over bottom' : 'left to right'} from ${s.path ? s.path.start_deg : 0}° to ${s.path ? s.path.end_deg : 360}°, tilt ${s.path ? s.path.tilt_deg : 0}°`
    : s.mode === 'zsweep' ? `planes ${(s.z_range || [0, 0])[0] + 1} to ${(s.z_range || [0, 0])[1] + 1}${s.there_and_back ? ', there and back' : ''}` : 'time-lapse';
  return `<li class="mv-card">
    ${u('mp4') ? `<video src="${esc(u('mp4'))}" poster="${esc(u('poster') || '')}" controls loop playsinline preload="metadata" aria-label="${esc(m.name)}"></video>` : `<img src="${esc(u('poster'))}" alt="${esc(`${m.name}, poster frame`)}">`}
    <div class="mv-cbody"><h3>${esc(KIND_WORDS[s.mode] || 'Movie')} of ${esc(m.stack || m.source)}</h3>
      <dl class="mv-kv"><dt>Shows</dt><dd>${esc(what)}</dd><dt>Frames</dt><dd class="tnum">${m.frames} at ${s.fps} fps, ${m.seconds} s, ${s.width} × ${s.height}</dd>
        <dt>On screen</dt><dd>${esc([s.scale_bar_um === 'none' ? '' : 'scale bar', s.labels ? 'channel names' : '', s.stamp ? (s.mode === 'rotate' ? 'angle' : 'plane') : '', s.overlay ? 'object outlines' : ''].filter(Boolean).join(', ') || 'nothing')}</dd>
        <dt>Channels</dt><dd>${esc((m.channels_shown || []).join(', '))}</dd>
        <dt>Made by</dt><dd>${m.step ? `Step ${m.step.n}, ${esc(m.step.name)}` : 'a recorded step'}; ${esc(m.encoder || 'PNG frames only (no encoder here)')}</dd></dl>
      <div class="mv-dl">${u('mp4') ? `<a class="btn small" href="${esc(u('mp4'))}" download>MP4</a>` : ''}<a class="btn small" href="${esc(u('frames_zip'))}" download>PNG frames (zip)</a></div></div></li>`;
}

// ------------------------------------------------------------------ the bench: a render_movie step's own movie
export async function benchMovieCard(body, step, ctx) {
  let r;
  try { r = await ctx.api(`/api/runs/${enc(ctx.run)}/movies`); } catch { return; }
  const m = (r.movies || []).find((x) => x.step && x.step.id === step.id) || (r.movies || []).find((x) => x.source === (step.args || {}).source);
  if (!m || !body.isConnected) return;
  const sec = document.createElement('div');
  sec.className = 'br-sec br-movie';
  sec.innerHTML = `<ul class="mv-cards one">${movieCard(m, ctx)}</ul>`;
  body.insertBefore(sec, body.firstChild);
  body.querySelector('.br-fig-tools')?.remove();
  body.querySelector('.br-fig')?.remove();
}
