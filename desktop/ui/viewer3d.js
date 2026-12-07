// The 3-D viewer: a z-stack (and its segmentation) in the Raw data stage's large preview and in the bench's Result pane
// for 3-D steps. Three views: orthogonal slices (XY / XZ / YZ with a crosshair and plane sliders), a maximum-intensity
// projection, and a rotatable volume rendering (WebGL 2 ray marching, MIP or translucent; written here, no library).
// Channels keep their colours (Okabe-Ito) with per-channel contrast; the voxel aspect comes from the voxel size. The
// segmentation shows as outlines on the slices and as surfaces in 3-D (marching cubes on the server, compact meshes);
// clicking an object shows its measurements.
//
// Payloads (web_viewer3d.py): /api/runs/{id}/v3d/volume (uint8 per channel, at most 256 per axis), .../slice (full
// resolution, one plane), .../labels (the label and probability planes), .../mesh (uint16 vertices, uint32 triangles).
//
//   mountViewer(el, opts) -> viewer     opts: { base, api, run, src: {file} | {stack}, labels: 'run' | 'scratch:<id>',
//                                        esc, icon, toast, compact, onReady(viewer) }
//   viewer: { el, header, cross, setLabels(src), redraw(), addLayer(fn), addTool(html), setPointerTool(tool|null),
//             panelOf(evt), channels(), destroy(), on(name, fn) }
//   attachBench(body, step, ctx)        the viewer (one kept per analysis) in the bench's Result pane for 3-D steps
//   attachRaw(viewEl, file, run, deps)  the viewer in Raw data for a z-stack file

const SVG = {
  box: '<path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/><path d="m3.3 7 8.7 5 8.7-5"/><path d="M12 22V12"/>',
  film: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M7 3v18"/><path d="M3 7.5h4"/><path d="M3 12h18"/><path d="M3 16.5h4"/><path d="M17 3v18"/><path d="M17 7.5h4"/><path d="M17 16.5h4"/>',
};
export const svgIcon = (name, size = 16) => `<svg class="ic" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${SVG[name] || ''}</svg>`;
const escH = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const enc = encodeURIComponent;
const AX = { z: 0, y: 1, x: 2 };
// the three panels: which voxel axis runs across (h), down (v), and which the plane is normal to (n)
export const PANELS = {
  xy: { n: 0, h: 2, v: 1, axis: 'z', label: 'XY' },
  xz: { n: 1, h: 2, v: 0, axis: 'y', label: 'XZ' },
  yz: { n: 2, h: 0, v: 1, axis: 'x', label: 'YZ' },
};
const OBJ_COLORS = ['#E69F00', '#56B4E9', '#009E73', '#F0E442', '#0072B2', '#D55E00', '#CC79A7'];
const hexRgb = (h) => { const s = String(h).replace('#', ''); return [0, 2, 4].map((i) => parseInt(s.slice(i, i + 2), 16) / 255); };
const fmtN = (v, d = 3) => (v == null || !Number.isFinite(v) ? '–' : Math.abs(v) >= 1000 ? Math.round(v).toLocaleString() : String(Number(v.toPrecision(d))));

function unpack(buf) {
  const dv = new DataView(buf);
  const n = dv.getUint32(0, true);
  const header = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, n)));
  return { header, offset: 4 + n };
}
function typed(buf, off, dtype, count) {
  const T = { uint8: Uint8Array, uint16: Uint16Array, uint32: Uint32Array, float32: Float32Array }[dtype];
  const bytes = T.BYTES_PER_ELEMENT * count;
  // copy so the view is aligned whatever the header length was
  return new T(buf.slice(off, off + bytes));
}

const WORDS = { volume_um3: ['Volume', 'µm³'], volume_vox3: ['Volume', 'voxels'], surface_area_um2: ['Surface', 'µm²'], sphericity: ['Sphericity', ''],
  eq_diameter_um: ['Diameter', 'µm'], cut_top_bottom: ['Cut by the stack', ''], touches_xy_border: ['At the edge', ''], voxels: ['Voxels', ''],
  touches_top_bottom: ['Cut by the stack', ''] };
function measWords(m) {
  const rows = [];
  for (const [k, v] of Object.entries(m || {})) {
    if (/^(centroid|extent)_|^[zyx](_um)?$|exclusion_face/.test(k)) continue;
    let w = WORDS[k];
    if (!w) {
      const mm = k.match(/^(.+)_(mean|integrated|ctcf|saturated_pct)$/);
      if (mm) w = [`${mm[1].toUpperCase()} ${({ mean: 'mean', integrated: 'integrated', ctcf: 'corrected total', saturated_pct: 'saturated' })[mm[2]]}`, mm[2] === 'saturated_pct' ? '%' : ''];
      else w = [k.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase()), ''];
    }
    rows.push([w[0], typeof v === 'boolean' ? (v ? 'Yes' : 'No') : `${fmtN(v)}${w[1] ? ` ${w[1]}` : ''}`]);
  }
  return rows.slice(0, 12);
}

// ------------------------------------------------------------------ WebGL 2 volume renderer (ray marching) and meshes
const VS_QUAD = `#version 300 es
in vec2 a_pos; out vec2 v_ndc;
void main(){ v_ndc = a_pos; gl_Position = vec4(a_pos, 0.0, 1.0); }`;
const FS_VOL = `#version 300 es
precision highp float; precision highp sampler3D;
in vec2 v_ndc; out vec4 o;
uniform sampler3D u_vol; uniform mat3 u_inv; uniform vec3 u_box; uniform float u_zoom; uniform float u_aspect;
uniform vec4 u_lo; uniform vec4 u_hi; uniform vec3 u_c0; uniform vec3 u_c1; uniform vec3 u_c2; uniform vec3 u_c3;
uniform vec4 u_on; uniform int u_mode; uniform float u_steps; uniform float u_gain; uniform float u_dim; uniform vec3 u_bg;
void main(){
  vec2 p = v_ndc * vec2(u_aspect, 1.0) / u_zoom;
  vec3 ro = u_inv * vec3(p, 2.0);
  vec3 rd = normalize(u_inv * vec3(0.0, 0.0, -1.0));
  vec3 inv = 1.0 / rd;
  vec3 t0 = (-u_box - ro) * inv; vec3 t1 = (u_box - ro) * inv;
  vec3 tmin = min(t0, t1); vec3 tmax = max(t0, t1);
  float tn = max(max(tmin.x, tmin.y), tmin.z); float tf = min(min(tmax.x, tmax.y), tmax.z);
  if (tf <= max(tn, 0.0)) { o = vec4(u_bg, 1.0); return; }
  float dt = (tf - tn) / u_steps; vec4 m = vec4(0.0); vec3 acc = vec3(0.0); float alpha = 0.0;
  for (int i = 0; i < 1024; i++) {
    if (float(i) >= u_steps) break;
    vec3 pos = ro + rd * (tn + (float(i) + 0.5) * dt);
    vec3 tc = pos / (2.0 * u_box) + 0.5;
    vec4 v = clamp((texture(u_vol, tc) - u_lo) / max(u_hi - u_lo, vec4(1e-4)), 0.0, 1.0) * u_on;
    if (u_mode == 0) { m = max(m, v); }
    else {
      vec3 c = v.r * u_c0 + v.g * u_c1 + v.b * u_c2 + v.a * u_c3;
      float a = clamp(max(max(v.r, v.g), max(v.b, v.a)) * u_gain * dt * 40.0, 0.0, 1.0);
      acc += (1.0 - alpha) * a * c; alpha += (1.0 - alpha) * a;
      if (alpha > 0.985) break;
    }
  }
  vec3 c = u_mode == 0 ? (m.r * u_c0 + m.g * u_c1 + m.b * u_c2 + m.a * u_c3) : acc + (1.0 - alpha) * u_bg;
  o = vec4(mix(u_bg, min(c, vec3(1.0)), u_dim), 1.0);
}`;
const VS_MESH = `#version 300 es
in vec3 a_q; in vec3 a_n; in float a_id;
uniform vec3 u_scale; uniform vec3 u_ext; uniform float u_max; uniform mat3 u_rot; uniform float u_zoom; uniform float u_aspect;
out vec3 v_n; flat out float v_id;
void main(){
  vec3 um = a_q * u_scale;                         // z, y, x in um
  vec3 p = (vec3(um.z, um.y, um.x) - 0.5 * u_ext) / u_max;
  vec3 r = u_rot * p;
  v_n = u_rot * a_n; v_id = a_id;
  gl_Position = vec4(r.xy * u_zoom / vec2(u_aspect, 1.0), -r.z * 0.5, 1.0);
}`;
const FS_MESH = `#version 300 es
precision highp float;
in vec3 v_n; flat in float v_id; out vec4 o;
uniform int u_pick; uniform float u_sel; uniform vec3 u_pal[7];
void main(){
  if (u_pick == 1) { float k = v_id + 1.0; o = vec4(mod(k, 256.0) / 255.0, mod(floor(k / 256.0), 256.0) / 255.0, floor(k / 65536.0) / 255.0, 1.0); return; }
  vec3 n = normalize(v_n); float l = 0.35 + 0.65 * abs(dot(n, normalize(vec3(0.3, 0.5, 0.8))));
  vec3 base = u_pal[int(mod(v_id, 7.0))];
  if (abs(v_id - u_sel) < 0.5) base = vec3(1.0, 1.0, 1.0);
  o = vec4(base * l, 1.0);
}`;

function compile(gl, vs, fs) {
  const mk = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s)); return s; };
  const p = gl.createProgram();
  gl.attachShader(p, mk(gl.VERTEX_SHADER, vs)); gl.attachShader(p, mk(gl.FRAGMENT_SHADER, fs)); gl.linkProgram(p);
  if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
  return p;
}
const mat3mul = (a, b) => { const o = new Array(9); for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) o[i * 3 + j] = a[i * 3] * b[j] + a[i * 3 + 1] * b[3 + j] + a[i * 3 + 2] * b[6 + j]; return o; };
const rotX = (t) => [1, 0, 0, 0, Math.cos(t), -Math.sin(t), 0, Math.sin(t), Math.cos(t)];
const rotY = (t) => [Math.cos(t), 0, Math.sin(t), 0, 1, 0, -Math.sin(t), 0, Math.cos(t)];
const transpose = (m) => [m[0], m[3], m[6], m[1], m[4], m[7], m[2], m[5], m[8]];
// row-major math, column-major upload
const glMat = (m) => new Float32Array(transpose(m));

class Volume3D {
  constructor(canvas, v) {
    this.v = v;
    this.canvas = canvas;
    const gl = canvas.getContext('webgl2', { antialias: true, preserveDrawingBuffer: true });
    if (!gl) throw new Error('WebGL 2 is not available in this window');
    this.gl = gl;
    this.prog = compile(gl, VS_QUAD, FS_VOL);
    this.mprog = compile(gl, VS_MESH, FS_MESH);
    this.quad = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, this.quad);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    // initial view: XY as on the slices (rows down), plane 0 nearest, then turned a little to show depth
    this.rot = mat3mul(rotX(-0.45), mat3mul(rotY(0.6), [1, 0, 0, 0, -1, 0, 0, 0, -1]));
    this.zoom = 1.25;
    this.mode = 0;
    this.gain = 1.0;
    this.upload();
  }
  upload() {
    const gl = this.gl, h = this.v.header, [dz, dy, dx] = h.dshape;
    const n = dz * dy * dx, data = new Uint8Array(n * 4);
    this.slots = this.v.chan.slice(0, 4).map((c, i) => i);
    this.v.vol.slice(0, 4).forEach((arr, c) => { for (let i = 0; i < n; i++) data[i * 4 + c] = arr[i]; });
    this.tex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_3D, this.tex);
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    gl.texImage3D(gl.TEXTURE_3D, 0, gl.RGBA8, dx, dy, dz, 0, gl.RGBA, gl.UNSIGNED_BYTE, data);
    for (const [k, val] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_R, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_3D, k, val);
    const sp = h.spacing_um || [1, 1, 1];
    const ext = [h.shape[2] * sp[2], h.shape[1] * sp[1], h.shape[0] * sp[0]];   // x, y, z um
    this.ext = ext;
    this.maxExt = Math.max(...ext);
    this.box = ext.map((e) => e / (2 * this.maxExt));
    this.steps = Math.min(768, Math.round(1.6 * Math.max(dz, dy, dx)));
  }
  setMesh(mesh) {
    const gl = this.gl;
    this.mesh = mesh;
    if (!mesh) return;
    const { verts, faces, header } = mesh;
    const nv = header.n_vertices;
    // per-vertex normals from the faces, and each vertex's object index
    const scale = header.scale_um, pos = new Float32Array(nv * 3), nrm = new Float32Array(nv * 3), ids = new Float32Array(nv);
    for (let i = 0; i < nv * 3; i++) pos[i] = verts[i] * scale[i % 3];
    header.objects.forEach((o, k) => { for (let i = o.v0; i < o.v0 + o.nv; i++) ids[i] = k; });
    for (let f = 0; f < faces.length; f += 3) {
      const a = faces[f] * 3, b = faces[f + 1] * 3, c = faces[f + 2] * 3;
      // positions in x, y, z order for the cross product
      const P = (i) => [pos[i + 2], pos[i + 1], pos[i]];
      const pa = P(a), pb = P(b), pc = P(c);
      const u = [pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]], w = [pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2]];
      const nx = u[1] * w[2] - u[2] * w[1], ny = u[2] * w[0] - u[0] * w[2], nz = u[0] * w[1] - u[1] * w[0];
      for (const i of [a, b, c]) { nrm[i] += nx; nrm[i + 1] += ny; nrm[i + 2] += nz; }
    }
    this.mbuf = { q: gl.createBuffer(), n: gl.createBuffer(), id: gl.createBuffer(), ix: gl.createBuffer(), count: faces.length };
    gl.bindBuffer(gl.ARRAY_BUFFER, this.mbuf.q); gl.bufferData(gl.ARRAY_BUFFER, pos, gl.STATIC_DRAW);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.mbuf.n); gl.bufferData(gl.ARRAY_BUFFER, nrm, gl.STATIC_DRAW);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.mbuf.id); gl.bufferData(gl.ARRAY_BUFFER, ids, gl.STATIC_DRAW);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.mbuf.ix); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, faces, gl.STATIC_DRAW);
  }
  resize() {
    const c = this.canvas, dpr = Math.min(2, window.devicePixelRatio || 1);
    const w = Math.max(1, Math.round(c.clientWidth * dpr)), h = Math.max(1, Math.round(c.clientHeight * dpr));
    if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
  }
  draw(opts = {}) {
    const gl = this.gl, v = this.v;
    this.resize();
    gl.viewport(0, 0, this.canvas.width, this.canvas.height);
    const aspect = this.canvas.width / this.canvas.height;
    const bg = v.bg();
    gl.disable(gl.DEPTH_TEST);
    gl.useProgram(this.prog);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.quad);
    const loc = gl.getAttribLocation(this.prog, 'a_pos');
    gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_3D, this.tex);
    const U = (n) => gl.getUniformLocation(this.prog, n);
    gl.uniform1i(U('u_vol'), 0);
    gl.uniformMatrix3fv(U('u_inv'), false, glMat(transpose(this.rot)));
    gl.uniform3fv(U('u_box'), this.box);
    gl.uniform1f(U('u_zoom'), this.zoom); gl.uniform1f(U('u_aspect'), aspect);
    const lo = [0, 0, 0, 0], hi = [1, 1, 1, 1], on = [0, 0, 0, 0], cols = [[0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0]];
    v.chan.slice(0, 4).forEach((c, i) => {
      const [r0, r1] = c.range;
      lo[i] = (c.lo - r0) / (r1 - r0); hi[i] = (c.hi - r0) / (r1 - r0); on[i] = c.on ? 1 : 0; cols[i] = hexRgb(c.color);
    });
    gl.uniform4fv(U('u_lo'), lo); gl.uniform4fv(U('u_hi'), hi); gl.uniform4fv(U('u_on'), on);
    ['u_c0', 'u_c1', 'u_c2', 'u_c3'].forEach((n, i) => gl.uniform3fv(U(n), cols[i]));
    gl.uniform1i(U('u_mode'), this.mode); gl.uniform1f(U('u_steps'), this.steps); gl.uniform1f(U('u_gain'), this.gain);
    const surfaces = !!(this.mesh && v.overlay && this.mbuf);
    gl.uniform1f(U('u_dim'), surfaces ? 0.4 : 1.0); gl.uniform3fv(U('u_bg'), bg);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    if (surfaces) this.drawMesh(aspect, false, opts.sel ?? v.selIndex());
  }
  drawMesh(aspect, pick, sel) {
    const gl = this.gl, p = this.mprog, h = this.mesh.header;
    gl.useProgram(p);
    gl.enable(gl.DEPTH_TEST); gl.clear(gl.DEPTH_BUFFER_BIT);
    const bind = (buf, name, n) => { const l = gl.getAttribLocation(p, name); gl.bindBuffer(gl.ARRAY_BUFFER, buf); gl.enableVertexAttribArray(l); gl.vertexAttribPointer(l, n, gl.FLOAT, false, 0, 0); };
    bind(this.mbuf.q, 'a_q', 3); bind(this.mbuf.n, 'a_n', 3); bind(this.mbuf.id, 'a_id', 1);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.mbuf.ix);
    const U = (n) => gl.getUniformLocation(p, n);
    gl.uniform3fv(U('u_scale'), [1, 1, 1]);
    gl.uniform3fv(U('u_ext'), this.ext); gl.uniform1f(U('u_max'), this.maxExt);
    gl.uniformMatrix3fv(U('u_rot'), false, glMat(this.rot));
    gl.uniform1f(U('u_zoom'), this.zoom); gl.uniform1f(U('u_aspect'), aspect);
    gl.uniform1i(U('u_pick'), pick ? 1 : 0); gl.uniform1f(U('u_sel'), sel == null ? -1 : sel);
    gl.uniform3fv(U('u_pal'), OBJ_COLORS.flatMap(hexRgb));
    gl.drawElements(gl.TRIANGLES, this.mbuf.count, gl.UNSIGNED_INT, 0);
    gl.disable(gl.DEPTH_TEST);
  }
  // scaled positions: the mesh's uint16 vertices times scale_um come in as floats already scaled (setMesh)
  pick(x, y) {
    if (!this.mesh || !this.mbuf) return null;
    const gl = this.gl, w = this.canvas.width, h = this.canvas.height;
    const fb = gl.createFramebuffer(), tex = gl.createTexture(), rb = gl.createRenderbuffer();
    gl.bindTexture(gl.TEXTURE_2D, tex); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
    gl.bindRenderbuffer(gl.RENDERBUFFER, rb); gl.renderbufferStorage(gl.RENDERBUFFER, gl.DEPTH_COMPONENT24, w, h);
    gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tex, 0);
    gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.RENDERBUFFER, rb);
    gl.viewport(0, 0, w, h); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    this.drawMesh(w / h, true, null);
    const px = new Uint8Array(4);
    gl.readPixels(Math.round(x), Math.round(h - y), 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.deleteFramebuffer(fb); gl.deleteTexture(tex); gl.deleteRenderbuffer(rb);
    const k = px[0] + px[1] * 256 + px[2] * 65536;
    return k ? k - 1 : null;
  }
  destroy() { const ext = this.gl.getExtension('WEBGL_lose_context'); if (ext) ext.loseContext(); }
}

// ------------------------------------------------------------------ the viewer
class Viewer {
  constructor(el, opts) {
    this.el = el;
    this.o = opts;
    this.tab = opts.tab || 'slices';
    this.cache = new Map();
    this.lcache = new Map();
    this.layers = [];
    this.handlers = {};
    this.tool = null;
    this.labels = opts.labels === undefined ? 'run' : opts.labels;
    this.overlay = true;
    this.sel = null;
    this.seq = 0;
  }
  on(name, fn) { (this.handlers[name] ||= []).push(fn); }
  emit(name, ...a) { for (const f of this.handlers[name] || []) f(...a); }
  q(extra = {}) {
    const s = this.o.src.stack ? { stack: this.o.src.stack } : { file: this.o.src.file };
    return new URLSearchParams({ ...s, ...extra }).toString();
  }
  url(path, extra) { return `${this.o.base}/api/runs/${enc(this.o.run)}/v3d/${path}?${this.q(extra)}`; }
  async getBin(path, extra) {
    const r = await fetch(this.url(path, extra));
    if (!r.ok) { let m = `HTTP ${r.status}`; try { m = (await r.json()).detail || m; } catch { /* binary */ } const e = new Error(m); e.status = r.status; throw e; }
    return r.arrayBuffer();
  }
  bg() { return [0, 0, 0]; }

  async load() {
    this.el.innerHTML = `<div class="v3d ${this.o.compact ? 'compact' : ''}"><div class="v3d-loading"><span class="spinner" aria-hidden="true"></span> Reading the stack</div></div>`;
    const buf = await this.getBin('volume', { max: this.o.maxSide || 256 });
    const { header, offset } = unpack(buf);
    this.header = header;
    const [dz, dy, dx] = header.dshape, n = dz * dy * dx;
    this.vol = header.channels.map((c, i) => new Uint8Array(buf, offset + i * n, n));
    this.chan = header.channels.map((c, i) => ({ ...c, lo: c.window[0], hi: c.window[1], on: i < 4 }));
    const [Z, Y, X] = header.shape;
    this.cross = [Math.floor(Z / 2), Math.floor(Y / 2), Math.floor(X / 2)];
    this.hasLabels = !!(header.labels && header.labels.run) || (this.labels && this.labels !== 'run');
    if (!this.hasLabels) this.labels = null;
    this.build();
    await this.refresh();
    if (this.o.onReady) this.o.onReady(this);
    this.emit('ready', this);
    return this;
  }
  sp() { return this.header.spacing_um || [1, 1, 1]; }

  build() {
    const h = this.header, icon = this.o.icon;
    const two = h.shape[0] === 1;
    this.el.innerHTML = `<div class="v3d ${this.o.compact ? 'compact' : ''}" data-v3d>
      <div class="v3d-bar">
        <div class="seg small" role="group" aria-label="View">
          <button type="button" data-v3d-tab="slices" class="${this.tab === 'slices' ? 'on' : ''}" aria-pressed="${this.tab === 'slices'}">Slices</button>
          ${two ? '' : `<button type="button" data-v3d-tab="mip" class="${this.tab === 'mip' ? 'on' : ''}" aria-pressed="${this.tab === 'mip'}">Projection</button>
          <button type="button" data-v3d-tab="3d" class="${this.tab === '3d' ? 'on' : ''}" aria-pressed="${this.tab === '3d'}">3-D</button>`}
        </div>
        <label class="switch v3d-ov" ${this.hasLabels ? '' : 'hidden'}><input type="checkbox" data-v3d-overlay ${this.overlay ? 'checked' : ''}> Objects</label>
        <span class="v3d-tools" data-v3d-tools></span>
        <span class="grow"></span>
        <span class="v3d-render" data-v3d-render hidden>
          <div class="seg small" role="group" aria-label="Rendering"><button type="button" data-v3d-mode="0" class="on" aria-pressed="true">Brightest</button><button type="button" data-v3d-mode="1" aria-pressed="false">Translucent</button></div>
          <button type="button" class="icon-btn small" data-v3d-reset title="Reset the view" aria-label="Reset the 3-D view">${icon('rotate-ccw', 16)}</button>
        </span>
      </div>
      <div class="v3d-main">
        <div class="v3d-stagewrap"><div class="v3d-stage" data-v3d-stage></div>
          <div class="v3d-pop" data-v3d-pop hidden role="dialog" aria-label="Object measurements"></div></div>
        <aside class="v3d-side" data-v3d-side>
          <section class="v3d-chsec" aria-label="Channels"><h3 class="v3d-h">Channels</h3><div class="v3d-chans" data-v3d-chans></div></section>
          <div class="v3d-extra" data-v3d-extra></div>
        </aside>
      </div>
      <p class="v3d-meta hint" data-v3d-meta></p>
    </div>`;
    this.root = this.el.querySelector('[data-v3d]');
    this.stage = this.root.querySelector('[data-v3d-stage]');
    this.drawChans();
    const sp = h.spacing_um;
    const f = h.factors;
    this.root.querySelector('[data-v3d-meta]').textContent = [
      `${h.shape[2]} × ${h.shape[1]} × ${h.shape[0]} voxels`,
      sp ? `voxel ${fmtN(sp[2])} × ${fmtN(sp[1])} × ${fmtN(sp[0])} µm (x, y, z)` : 'no voxel size: shown as cubic voxels',
      f.some((x) => x > 1) ? `3-D view and projection at ${h.dshape[2]} × ${h.dshape[1]} × ${h.dshape[0]}, slices at full resolution` : '',
    ].filter(Boolean).join('; ');
    this.bind();
  }
  drawChans() {
    const el = this.root.querySelector('[data-v3d-chans]');
    el.innerHTML = this.chan.map((c, i) => {
      const [r0, r1] = c.range, st = (r1 - r0) / 500;
      const max = Math.max(...c.hist, 1);
      const bars = c.hist.map((v, k) => `<rect x="${k}" y="${(20 - 20 * Math.sqrt(v / max)).toFixed(1)}" width="1" height="${(20 * Math.sqrt(v / max)).toFixed(1)}"/>`).join('');
      return `<div class="v3d-ch ${c.on ? '' : 'off'}" data-ch="${i}">
        <label class="v3d-chname"><input type="checkbox" data-v3d-chon="${i}" ${c.on ? 'checked' : ''}><span class="v3d-sw" data-sw="${escH(c.color)}"></span>${escH(c.name)}</label>
        <svg class="v3d-hist" viewBox="0 0 64 20" preserveAspectRatio="none" aria-hidden="true">${bars}</svg>
        <div class="v3d-range"><input type="range" min="${r0}" max="${r1}" step="${st}" value="${c.lo}" data-v3d-lo="${i}" aria-label="${escH(c.name)} black level"><input type="range" min="${r0}" max="${r1}" step="${st}" value="${c.hi}" data-v3d-hi="${i}" aria-label="${escH(c.name)} white level"></div>
        <div class="v3d-chnums"><span class="tnum" data-v3d-lov="${i}">${fmtN(c.lo, 4)}</span><button type="button" class="linkish" data-v3d-auto="${i}">Auto</button><span class="tnum" data-v3d-hiv="${i}">${fmtN(c.hi, 4)}</span></div></div>`;
    }).join('');
    el.querySelectorAll('[data-sw]').forEach((s) => { s.style.background = s.dataset.sw; });
  }
  bind() {
    const r = this.root;
    r.addEventListener('click', (e) => {
      const t = e.target.closest('[data-v3d-tab],[data-v3d-mode],[data-v3d-reset],[data-v3d-auto],[data-v3d-popx]');
      if (!t) return;
      if (t.dataset.v3dTab) { this.closePop(); this.tab = t.dataset.v3dTab; r.querySelectorAll('[data-v3d-tab]').forEach((b) => { const on = b.dataset.v3dTab === this.tab; b.classList.toggle('on', on); b.setAttribute('aria-pressed', on); }); this.refresh(); this.emit('tab', this.tab); }
      else if (t.dataset.v3dMode) { this.gl.mode = +t.dataset.v3dMode; r.querySelectorAll('[data-v3d-mode]').forEach((b) => { const on = b === t; b.classList.toggle('on', on); b.setAttribute('aria-pressed', on); }); this.draw3d(); }
      else if (t.dataset.v3dReset !== undefined) { this.gl.rot = mat3mul(rotX(-0.45), mat3mul(rotY(0.6), [1, 0, 0, 0, -1, 0, 0, 0, -1])); this.gl.zoom = 1.25; this.draw3d(); }
      else if (t.dataset.v3dAuto !== undefined) { const c = this.chan[+t.dataset.v3dAuto]; c.lo = c.window[0]; c.hi = c.window[1]; this.drawChans(); this.redraw(); }
      else if (t.dataset.v3dPopx !== undefined) { this.select(null); }
    });
    r.addEventListener('input', (e) => {
      const t = e.target;
      if (t.dataset.v3dLo !== undefined || t.dataset.v3dHi !== undefined) {
        const i = +(t.dataset.v3dLo ?? t.dataset.v3dHi), c = this.chan[i];
        const v = +t.value;
        if (t.dataset.v3dLo !== undefined) c.lo = Math.min(v, c.hi - (c.range[1] - c.range[0]) / 1000); else c.hi = Math.max(v, c.lo + (c.range[1] - c.range[0]) / 1000);
        r.querySelector(`[data-v3d-lov="${i}"]`).textContent = fmtN(c.lo, 4);
        r.querySelector(`[data-v3d-hiv="${i}"]`).textContent = fmtN(c.hi, 4);
        this.redrawSoon();
      } else if (t.dataset.v3dPlane) {
        const p = PANELS[t.dataset.v3dPlane];
        this.cross[p.n] = +t.value;
        this.redrawSoon(true);
        this.emit('cross', this.cross);
      }
    });
    r.addEventListener('change', (e) => {
      const t = e.target;
      if (t.dataset.v3dChon !== undefined) { this.chan[+t.dataset.v3dChon].on = t.checked; t.closest('.v3d-ch').classList.toggle('off', !t.checked); this.redraw(); this.emit('channels'); }
      else if (t.dataset.v3dOverlay !== undefined) { this.overlay = t.checked; this.ensureMesh(); this.redraw(); }
    });
    this.ro = new ResizeObserver(() => { clearTimeout(this.rt); this.rt = setTimeout(() => this.layout(), 60); });
    this.ro.observe(this.stage);
  }

  // ---------------------------------------------------------------- views
  async refresh() {
    const st = this.stage;
    this.root.querySelector('[data-v3d-render]').hidden = this.tab !== '3d';
    if (this.tab === 'slices') {
      const two = this.header.shape[0] === 1;
      st.innerHTML = `<div class="v3d-slices ${two ? 'two' : ''}">${(two ? ['xy'] : ['xy', 'yz', 'xz']).map((k) => `<div class="v3d-panel" data-panel="${k}">
          <canvas class="v3d-c" data-c="${k}" aria-label="${PANELS[k].label} slice"></canvas>
          <span class="v3d-tag">${PANELS[k].label} <span class="tnum" data-tag="${k}"></span></span>
          ${two ? '' : `<input type="range" class="v3d-plane" data-v3d-plane="${k}" min="0" max="${this.header.shape[PANELS[k].n] - 1}" value="${this.cross[PANELS[k].n]}" aria-label="${PANELS[k].label} plane">`}</div>`).join('')}
        ${two ? '' : '<div class="v3d-panel v3d-corner" data-panel="info"><p class="hint" data-corner>Click a slice to move the crosshair; scroll to step through planes.</p></div>'}</div>`;
      this.bindSlices();
      this.layout();
      await this.drawSlices();
    } else if (this.tab === 'mip') {
      st.innerHTML = `<div class="v3d-mipwrap"><div class="seg small v3d-mipax" role="group" aria-label="Project along">${['z', 'y', 'x'].map((a) => `<button type="button" data-mipax="${a}" class="${(this.mipAxis || 'z') === a ? 'on' : ''}">Along ${a}</button>`).join('')}</div><canvas class="v3d-c" data-c="mip" aria-label="Maximum-intensity projection"></canvas></div>`;
      st.querySelectorAll('[data-mipax]').forEach((b) => b.addEventListener('click', () => { this.mipAxis = b.dataset.mipax; st.querySelectorAll('[data-mipax]').forEach((x) => x.classList.toggle('on', x === b)); this.drawMip(); }));
      this.drawMip();
    } else {
      st.innerHTML = '<div class="v3d-glwrap"><canvas class="v3d-gl" data-c="gl" aria-label="3-D view: drag to turn, scroll to zoom, click an object for its measurements" tabindex="0"></canvas><p class="v3d-glhint hint">Drag to turn, scroll to zoom, click an object for its measurements.</p></div>';
      const c = st.querySelector('[data-c="gl"]');
      try {
        if (this.gl) this.gl.destroy();
        this.gl = new Volume3D(c, this);
        if (this.overlay && this.hasLabels) await this.ensureMesh();
        if (this.meshData) this.gl.setMesh(this.meshData);
        this.bindGl(c);
        this.draw3d();
      } catch (err) {
        st.innerHTML = `<p class="empty">${escH(err.message)}</p>`;
      }
    }
  }
  layout() {
    if (this.tab !== 'slices' || !this.root.isConnected) { if (this.tab === '3d') this.draw3d(); if (this.tab === 'mip') this.drawMip(); return; }
    const [Z, Y, X] = this.header.shape, [sz, sy, sx] = this.sp();
    const wrap = this.stage.querySelector('.v3d-slices');
    if (!wrap) return;
    const W = this.stage.clientWidth - 2, H = Math.max(240, this.stage.clientHeight - 2);
    const gap = 8, two = Z === 1;
    const wx = X * sx, hy = Y * sy, dz = two ? 0 : Z * sz;
    const s = Math.min((W - (two ? 0 : gap)) / (wx + dz), (H - (two ? 0 : gap)) / (hy + dz));
    const set = (k, w, h) => { const p = wrap.querySelector(`[data-panel="${k}"]`); if (p) { p.style.width = `${Math.max(40, Math.floor(w))}px`; p.style.height = `${Math.max(40, Math.floor(h))}px`; } };
    set('xy', wx * s, hy * s);
    if (!two) { set('yz', dz * s, hy * s); set('xz', wx * s, dz * s); set('info', dz * s, dz * s); }
    wrap.style.gridTemplateColumns = two ? `${Math.floor(wx * s)}px` : `${Math.floor(wx * s)}px ${Math.max(40, Math.floor(dz * s))}px`;
    this.scale = s;
    this.drawSlices();
  }
  redrawSoon(fetch = false) {
    clearTimeout(this.dt);
    if (!fetch) { this.redraw(); return; }
    this.drawSlices(true);
    this.dt = setTimeout(() => this.redraw(), 70);
  }
  redraw() {
    if (this.tab === 'slices') this.drawSlices();
    else if (this.tab === 'mip') this.drawMip();
    else this.draw3d();
  }

  // full-resolution planes, cached
  async slice(axis, index) {
    const key = `${axis}:${index}`;
    if (this.cache.has(key)) return this.cache.get(key);
    const p = this.getBin('slice', { axis, index }).then((buf) => {
      const { header, offset } = unpack(buf);
      const n = header.shape[0] * header.shape[1];
      const bpe = { uint8: 1, uint16: 2, float32: 4 }[header.dtype];
      return { ...header, chans: Array.from({ length: header.channels }, (_, i) => typed(buf, offset + i * n * bpe, header.dtype, n)) };
    });
    this.cache.set(key, p);
    if (this.cache.size > 90) this.cache.delete(this.cache.keys().next().value);
    try { const v = await p; this.cache.set(key, v); return v; } catch (e) { this.cache.delete(key); throw e; }
  }
  async labelSlice(axis, index) {
    if (!this.labels || !this.overlay) return null;
    const key = `${this.labels}|${axis}:${index}`;
    if (this.lcache.has(key)) return this.lcache.get(key);
    const p = this.getBin('labels', { axis, index, labels: this.labels }).then((buf) => {
      const { header, offset } = unpack(buf);
      const n = header.shape[0] * header.shape[1];
      const bpe = header.dtype === 'uint16' ? 2 : 4;
      return { ...header, lab: typed(buf, offset, header.dtype, n), prob: header.probability ? new Uint8Array(buf.slice(offset + n * bpe, offset + n * bpe + n)) : null };
    }).catch(() => null);
    this.lcache.set(key, p);
    if (this.lcache.size > 120) this.lcache.delete(this.lcache.keys().next().value);
    const v = await p; this.lcache.set(key, v); return v;
  }
  bindSlices() {
    this.stage.querySelectorAll('canvas[data-c]').forEach((c) => {
      const k = c.dataset.c;
      c.addEventListener('pointerdown', (e) => {
        const at = this.voxelAt(k, e);
        if (!at) return;
        if (this.tool && this.tool.down) { c.setPointerCapture(e.pointerId); this.tool.down(k, at, e); return; }
        this.pickSlice(k, at);
        this.dragging = k;
        c.setPointerCapture(e.pointerId);
      });
      c.addEventListener('pointermove', (e) => {
        const at = this.voxelAt(k, e, true);
        if (this.tool && this.tool.move && at) { this.tool.move(k, at, e); return; }
        if (this.dragging === k && at) this.setCross(k, at);
        if (at) this.hover(k, at);
      });
      const up = (e) => { if (this.tool && this.tool.up) this.tool.up(k, this.voxelAt(k, e, true), e); this.dragging = null; };
      c.addEventListener('pointerup', up); c.addEventListener('pointercancel', up);
      c.addEventListener('wheel', (e) => {
        if (k === 'mip' || k === 'gl') return;
        e.preventDefault();
        const p = PANELS[k], n = this.header.shape[p.n];
        this.cross[p.n] = Math.max(0, Math.min(n - 1, this.cross[p.n] + (e.deltaY > 0 ? 1 : -1)));
        const sl = this.stage.querySelector(`[data-v3d-plane="${k}"]`); if (sl) sl.value = this.cross[p.n];
        this.redrawSoon(true); this.emit('cross', this.cross);
      }, { passive: false });
    });
  }
  // a pointer position on a panel as voxel coordinates (z, y, x floats) and the panel geometry
  voxelAt(k, e, loose = false) {
    const g = this.geo && this.geo[k];
    if (!g) return null;
    const r = e.target.getBoundingClientRect();
    const px = e.clientX - r.left, py = e.clientY - r.top;
    const hv = (px - g.ox) / g.sh, vv = (py - g.oy) / g.sv;
    const p = PANELS[k], sh = this.header.shape;
    if (!loose && (hv < 0 || vv < 0 || hv >= sh[p.h] || vv >= sh[p.v])) return null;
    const at = [...this.cross];
    at[p.h] = Math.max(0, Math.min(sh[p.h] - 0.001, hv));
    at[p.v] = Math.max(0, Math.min(sh[p.v] - 0.001, vv));
    return at;
  }
  setCross(k, at) {
    const p = PANELS[k];
    this.cross[p.h] = Math.floor(at[p.h]); this.cross[p.v] = Math.floor(at[p.v]);
    for (const kk of Object.keys(PANELS)) { const sl = this.stage.querySelector(`[data-v3d-plane="${kk}"]`); if (sl) sl.value = this.cross[PANELS[kk].n]; }
    this.redrawSoon(true);
    this.emit('cross', this.cross);
  }
  async pickSlice(k, at) {
    this.setCross(k, at);
    if (!this.labels || !this.overlay) return;
    const p = PANELS[k];
    const ls = await this.labelSlice(p.axis, this.cross[p.n]);
    if (!ls) return;
    const [r, c] = this.planeRC(k, Math.floor(at[p.h]), Math.floor(at[p.v]));
    const lab = ls.lab[r * ls.shape[1] + c];
    if (lab) { await this.ensureMesh(); this.select(lab); } else this.select(null);
  }
  // row and column in the server's plane array for panel k at (h, v) voxel positions: the YZ plane comes as (z, y)
  planeRC(k, h, v) { return k === 'yz' ? [h, v] : [v, h]; }
  hover(k, at) {
    const tag = this.stage.querySelector(`[data-tag="${k}"]`);
    const cn = this.stage.querySelector('[data-corner]');
    const sp = this.sp(), [z, y, x] = at.map(Math.floor);
    if (cn) cn.textContent = `x ${x}, y ${y}, z ${z}${this.header.spacing_um ? ` (${fmtN(x * sp[2])}, ${fmtN(y * sp[1])}, ${fmtN(z * sp[0])} µm)` : ''}`;
    if (tag) tag.title = `x ${x}, y ${y}, z ${z}`;
  }

  composite(sl, k) {
    const [rows, cols] = sl.shape;
    const img = new ImageData(cols, rows);
    const d = img.data, n = rows * cols;
    const acc = new Float32Array(n * 3);
    this.chan.forEach((c, i) => {
      if (!c.on) return;
      const a = sl.chans[i], [r, g, b] = hexRgb(c.color), lo = c.lo, span = Math.max(1e-9, c.hi - c.lo);
      for (let j = 0; j < n; j++) {
        let t = (a[j] - lo) / span; if (t <= 0) continue; if (t > 1) t = 1;
        acc[j * 3] += t * r; acc[j * 3 + 1] += t * g; acc[j * 3 + 2] += t * b;
      }
    });
    for (let j = 0; j < n; j++) { d[j * 4] = Math.min(255, acc[j * 3] * 255); d[j * 4 + 1] = Math.min(255, acc[j * 3 + 1] * 255); d[j * 4 + 2] = Math.min(255, acc[j * 3 + 2] * 255); d[j * 4 + 3] = 255; }
    return img;
  }
  async drawSlices(quick = false) {
    if (this.tab !== 'slices' || !this.stage.querySelector('.v3d-slices')) return;
    const seq = ++this.seq;
    const ks = this.header.shape[0] === 1 ? ['xy'] : ['xy', 'yz', 'xz'];
    this.geo = this.geo || {};
    await Promise.all(ks.map(async (k) => {
      const p = PANELS[k], idx = this.cross[p.n];
      const c = this.stage.querySelector(`[data-c="${k}"]`);
      if (!c) return;
      let sl;
      try { sl = await this.slice(p.axis, idx); } catch (e) { if (!quick) this.o.toast && this.o.toast(e.message, true); return; }
      if (seq !== this.seq && quick) return;
      const ls = await this.labelSlice(p.axis, idx);
      this.paint(c, k, sl, ls);
      const tag = this.stage.querySelector(`[data-tag="${k}"]`);
      if (tag) tag.textContent = `${p.axis} ${idx + 1} of ${this.header.shape[p.n]}${this.header.spacing_um ? `, ${fmtN(idx * this.sp()[p.n])} µm` : ''}`;
    }));
  }
  paint(c, k, sl, ls) {
    const p = PANELS[k], sh = this.header.shape;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const W = c.clientWidth, H = c.clientHeight;
    if (!W || !H) return;
    c.width = Math.round(W * dpr); c.height = Math.round(H * dpr);
    const ctx = c.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = '#000'; ctx.fillRect(0, 0, W, H);
    const sh_ = W / sh[p.h], sv_ = H / sh[p.v];
    this.geo[k] = { ox: 0, oy: 0, sh: sh_, sv: sv_, w: W, h: H };
    let img = this.composite(sl, k);
    const off = document.createElement('canvas');
    // the YZ plane arrives as (z, y): turn it so z runs across
    if (k === 'yz') img = transposeImage(img);
    off.width = img.width; off.height = img.height;
    const octx = off.getContext('2d');
    octx.putImageData(img, 0, 0);
    if (ls) overlayLabels(octx, ls, k === 'yz', this.sel, ls.prob && this.showProb ? ls.prob : null);
    ctx.imageSmoothingEnabled = sh_ < 2;
    ctx.drawImage(off, 0, 0, W, H);
    for (const f of this.layers) f(ctx, k, this.geo[k], this);
    // the crosshair: the other two planes
    ctx.strokeStyle = 'rgba(90,169,236,.85)'; ctx.lineWidth = 1; ctx.setLineDash([4, 3]);
    const hx = (this.cross[p.h] + 0.5) * sh_, vy = (this.cross[p.v] + 0.5) * sv_;
    ctx.beginPath(); ctx.moveTo(hx, 0); ctx.lineTo(hx, H); ctx.moveTo(0, vy); ctx.lineTo(W, vy); ctx.stroke(); ctx.setLineDash([]);
    this.drawScale(ctx, k, W, H, sh_);
  }
  drawScale(ctx, k, W, H, pxPerVox) {
    if (!this.header.spacing_um || k !== 'xy') return;
    const um = this.sp()[2] / pxPerVox, target = 0.2 * W * um;
    const L = [1, 2, 5].flatMap((m) => [m, m * 10, m * 100, m * 0.1]).filter((v) => v <= target).sort((a, b) => b - a)[0] || target;
    const px = L / um, x0 = W - 12 - px, y0 = H - 26;
    ctx.fillStyle = '#fff'; ctx.fillRect(x0, y0, px, 3);
    ctx.font = '12px "Instrument Sans", sans-serif'; ctx.textAlign = 'right'; ctx.fillText(`${L} µm`, W - 12, y0 - 5); ctx.textAlign = 'left';
  }
  drawMip() {
    const c = this.stage.querySelector('[data-c="mip"]');
    if (!c) return;
    const h = this.header, [dz, dy, dx] = h.dshape, ax = AX[this.mipAxis || 'z'];
    const dims = [dz, dy, dx], rest = [0, 1, 2].filter((a) => a !== ax);
    // rows / columns of the projection (z: y by x; y: z by x; x: y by z)
    const rAx = ax === 2 ? 1 : rest[0], cAx = ax === 2 ? 0 : rest[1];
    const R = dims[rAx], C = dims[cAx];
    const out = new Float32Array(R * C * 3);
    const strides = [dy * dx, dx, 1];
    this.chan.forEach((ch, i) => {
      if (!ch.on) return;
      const v = this.vol[i], [r0, r1] = ch.range, lo = (ch.lo - r0) / (r1 - r0) * 255, span = Math.max(1e-6, (ch.hi - ch.lo) / (r1 - r0) * 255);
      const [cr, cg, cb] = hexRgb(ch.color);
      for (let r = 0; r < R; r++) for (let cc = 0; cc < C; cc++) {
        let m = 0, base = r * strides[rAx] + cc * strides[cAx];
        for (let k = 0; k < dims[ax]; k++) { const val = v[base + k * strides[ax]]; if (val > m) m = val; }
        let t = (m - lo) / span; if (t <= 0) continue; if (t > 1) t = 1;
        const o = (r * C + cc) * 3; out[o] += t * cr; out[o + 1] += t * cg; out[o + 2] += t * cb;
      }
    });
    const img = new ImageData(C, R);
    for (let j = 0; j < R * C; j++) { img.data[j * 4] = Math.min(255, out[j * 3] * 255); img.data[j * 4 + 1] = Math.min(255, out[j * 3 + 1] * 255); img.data[j * 4 + 2] = Math.min(255, out[j * 3 + 2] * 255); img.data[j * 4 + 3] = 255; }
    const sp = h.ds_spacing_um || [1, 1, 1];
    const wUm = C * sp[cAx], hUm = R * sp[rAx];
    const W = this.stage.clientWidth - 4, Hs = Math.max(240, this.stage.clientHeight - 48);
    const s = Math.min(W / wUm, Hs / hUm);
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    c.style.width = `${Math.floor(wUm * s)}px`; c.style.height = `${Math.floor(hUm * s)}px`;
    c.width = Math.floor(wUm * s * dpr); c.height = Math.floor(hUm * s * dpr);
    const off = document.createElement('canvas'); off.width = C; off.height = R; off.getContext('2d').putImageData(img, 0, 0);
    const ctx = c.getContext('2d'); ctx.imageSmoothingEnabled = true; ctx.drawImage(off, 0, 0, c.width, c.height);
    c.setAttribute('aria-label', `Maximum-intensity projection along ${this.mipAxis || 'z'}`);
  }
  async ensureMesh() {
    if (!this.labels || !this.overlay) return null;
    if (this.meshData && this.meshData.src === this.labels) return this.meshData;
    if (this.meshLoading) return this.meshLoading;
    this.meshLoading = this.getBin('mesh', { labels: this.labels }).then((buf) => {
      const { header, offset } = unpack(buf);
      const verts = typed(buf, offset, 'uint16', header.n_vertices * 3);
      const faces = typed(buf, offset + header.n_vertices * 6, 'uint32', header.n_triangles * 3);
      this.meshData = { header, verts, faces, src: this.labels };
      this.byLabel = new Map(header.objects.map((o, k) => [o.label, { ...o, k }]));
      if (this.gl) { this.gl.setMesh(this.meshData); this.draw3d(); }
      return this.meshData;
    }).catch(() => null).finally(() => { this.meshLoading = null; });
    return this.meshLoading;
  }
  selIndex() { const o = this.sel != null && this.byLabel && this.byLabel.get(this.sel); return o ? o.k : null; }
  select(label) {
    this.sel = label;
    const pop = this.root.querySelector('[data-v3d-pop]');
    if (label == null || !this.byLabel || !this.byLabel.get(label)) { pop.hidden = true; this.redraw(); this.emit('select', null); return; }
    const o = this.byLabel.get(label);
    const rows = measWords(o.m);
    pop.innerHTML = `<div class="v3d-poph"><b>Object ${label}</b><button type="button" class="icon-btn small" data-v3d-popx aria-label="Close">${this.o.icon('x', 14)}</button></div>
      ${rows.length ? `<dl>${rows.map(([k, v]) => `<dt>${escH(k)}</dt><dd class="tnum">${escH(v)}</dd>`).join('')}</dl>` : '<p class="hint">Measure the objects to see their volume and intensities here.</p>'}`;
    pop.hidden = false;
    if (o.m && o.m.centroid_z_um != null && this.header.spacing_um) {
      const sp = this.sp();
      const z = Math.round(o.m.centroid_z_um / sp[0]), y = Math.round(o.m.centroid_y_um / sp[1]), x = Math.round(o.m.centroid_x_um / sp[2]);
      const sh = this.header.shape;
      this.cross = [Math.min(sh[0] - 1, Math.max(0, z)), Math.min(sh[1] - 1, Math.max(0, y)), Math.min(sh[2] - 1, Math.max(0, x))];
      for (const kk of Object.keys(PANELS)) { const sl = this.stage.querySelector(`[data-v3d-plane="${kk}"]`); if (sl) sl.value = this.cross[PANELS[kk].n]; }
    }
    this.redraw();
    this.emit('select', label);
  }
  bindGl(c) {
    let drag = null, moved = false;
    c.addEventListener('pointerdown', (e) => { drag = [e.clientX, e.clientY]; moved = false; c.setPointerCapture(e.pointerId); });
    c.addEventListener('pointermove', (e) => {
      if (!drag) return;
      const dx = e.clientX - drag[0], dy = e.clientY - drag[1];
      if (Math.abs(dx) + Math.abs(dy) > 2) moved = true;
      drag = [e.clientX, e.clientY];
      this.gl.rot = mat3mul(rotX(dy * 0.01), mat3mul(rotY(dx * 0.01), this.gl.rot));
      this.draw3d();
      this.emit('rotate', this.gl.rot);
    });
    c.addEventListener('pointerup', (e) => {
      if (drag && !moved && this.meshData && this.overlay) {
        const r = c.getBoundingClientRect(), dpr = c.width / r.width;
        const k = this.gl.pick((e.clientX - r.left) * dpr, (e.clientY - r.top) * dpr);
        this.select(k == null ? null : this.meshData.header.objects[k].label);
      }
      drag = null;
    });
    c.addEventListener('wheel', (e) => { e.preventDefault(); this.gl.zoom = Math.max(0.3, Math.min(8, this.gl.zoom * (e.deltaY > 0 ? 0.9 : 1.1))); this.draw3d(); }, { passive: false });
    c.addEventListener('keydown', (e) => {
      const step = { ArrowLeft: [0, -0.15], ArrowRight: [0, 0.15], ArrowUp: [-0.15, 0], ArrowDown: [0.15, 0] }[e.key];
      if (!step) return;
      e.preventDefault();
      this.gl.rot = mat3mul(rotX(step[0]), mat3mul(rotY(step[1]), this.gl.rot));
      this.draw3d();
    });
  }
  draw3d() { if (this.tab === '3d' && this.gl) { cancelAnimationFrame(this.raf); this.raf = requestAnimationFrame(() => this.gl && this.gl.draw()); } }

  // ---------------------------------------------------------------- what other modules use
  addLayer(fn) { this.layers.push(fn); }
  addTool(html) { const t = this.root.querySelector('[data-v3d-tools]'); t.insertAdjacentHTML('beforeend', html); return t; }
  side() { return this.root.querySelector('[data-v3d-extra]'); }
  setPointerTool(t) { this.tool = t; this.root.classList.toggle('painting', !!t); if (t) this.closePop(); }
  closePop() { const pop = this.root && this.root.querySelector('[data-v3d-pop]'); if (pop && !pop.hidden) { pop.hidden = true; this.sel = null; } }
  channels() { return this.chan.map((c) => ({ name: c.name, color: c.color, window: [c.lo, c.hi], on: c.on })); }
  async setLabels(src) {
    this.labels = src;
    this.hasLabels = !!src;
    this.lcache.clear();
    this.meshData = null;
    if (this.gl) this.gl.mesh = null;
    const ov = this.root.querySelector('.v3d-ov'); if (ov) ov.hidden = !src;
    if (src && this.overlay) await this.ensureMesh();
    this.redraw();
  }
  destroy() { if (this.ro) this.ro.disconnect(); if (this.gl) this.gl.destroy(); this.gl = null; }
}

function transposeImage(img) {
  const out = new ImageData(img.height, img.width);
  const s = img.data, d = out.data, W = img.width, H = img.height;
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) { const i = (y * W + x) * 4, j = (x * H + y) * 4; d[j] = s[i]; d[j + 1] = s[i + 1]; d[j + 2] = s[i + 2]; d[j + 3] = s[i + 3]; }
  return out;
}
// object outlines (white, the selected one cerulean) and a probability wash, on the plane's own pixels
function overlayLabels(ctx, ls, transpose, sel, prob) {
  const [R, C] = ls.shape;
  const W = transpose ? R : C, H = transpose ? C : R;
  const img = ctx.getImageData(0, 0, W, H), d = img.data, L = ls.lab;
  const at = (r, c) => L[r * C + c];
  for (let r = 0; r < R; r++) for (let c = 0; c < C; c++) {
    const v = at(r, c);
    const x = transpose ? r : c, y = transpose ? c : r, i = (y * W + x) * 4;
    if (prob) {
      const p = prob[r * C + c] / 255;
      if (p > 0.02) { d[i] = d[i] * (1 - 0.5 * p) + 90 * 0.5 * p; d[i + 1] = d[i + 1] * (1 - 0.5 * p) + 169 * 0.5 * p; d[i + 2] = d[i + 2] * (1 - 0.5 * p) + 236 * 0.5 * p; }
    }
    if (!v) continue;
    const edge = (r > 0 && at(r - 1, c) !== v) || (r < R - 1 && at(r + 1, c) !== v) || (c > 0 && at(r, c - 1) !== v) || (c < C - 1 && at(r, c + 1) !== v);
    if (!edge) continue;
    if (v === sel) { d[i] = 90; d[i + 1] = 169; d[i + 2] = 236; } else { d[i] = 255; d[i + 1] = 255; d[i + 2] = 255; }
  }
  ctx.putImageData(img, 0, 0);
}

export async function mountViewer(el, opts) {
  const v = new Viewer(el, opts);
  await v.load();
  return v;
}

// ------------------------------------------------------------------ the bench's Result pane (3-D steps)
const BENCH = { run: null, stack: null, viewer: null, holder: null, sources: null, labels: 'run' };
const IS3D = (op) => /^ihc3d_(segment|segment_marked|measure|positive|count_spots|load|qc|project|summarize)$/.test(op);

export async function attachBench(body, step, ctx) {
  if (!body || !step) return;
  if (step.op === 'render_movie') { const m = await import('./movie.js'); return m.benchMovieCard(body, step, ctx); }
  if (!IS3D(step.op)) return;
  if (BENCH.run !== ctx.run) {
    if (BENCH.viewer) BENCH.viewer.destroy();
    Object.assign(BENCH, { run: ctx.run, stack: null, viewer: null, holder: null, sources: null, labels: 'run' });
  }
  const sec = document.createElement('div');
  sec.className = 'br-sec br-3d';
  body.insertBefore(sec, body.querySelector('.br-fig-tools') || body.firstChild);
  if (!BENCH.sources) {
    try { BENCH.sources = await ctx.api(`/api/runs/${enc(ctx.run)}/v3d/sources`); } catch { BENCH.sources = { stacks: [] }; }
  }
  const stacks = BENCH.sources.stacks || [];
  if (!stacks.length) { sec.remove(); return; }
  if (!BENCH.stack || !stacks.some((s) => s.name === BENCH.stack)) BENCH.stack = stacks[0].name;
  sec.innerHTML = `<div class="br-3dhead"><h3 class="ba-h">${svgIcon('box', 15)} 3-D view</h3>
    ${stacks.length > 1 ? `<div class="br-chips" role="group" aria-label="Stack">${stacks.map((s) => `<button type="button" class="chip ${s.name === BENCH.stack ? 'on' : ''}" data-v3d-stack="${escH(s.name)}" aria-pressed="${s.name === BENCH.stack}">${escH(s.name)}</button>`).join('')}</div>` : `<span class="hint">${escH(BENCH.stack)}</span>`}</div>
    <div class="br-3dslot"></div>`;
  sec.querySelectorAll('[data-v3d-stack]').forEach((b) => b.addEventListener('click', () => {
    if (b.dataset.v3dStack === BENCH.stack) return;
    BENCH.stack = b.dataset.v3dStack;
    if (BENCH.viewer) BENCH.viewer.destroy();
    BENCH.viewer = null; BENCH.holder = null;
    attachBench(body.isConnected ? body : document.querySelector('#bench-result .br-body'), step, ctx);
    sec.remove();
  }));
  const slot = sec.querySelector('.br-3dslot');
  if (BENCH.holder && BENCH.viewer && BENCH.viewer.o.src.stack === BENCH.stack) {
    slot.appendChild(BENCH.holder);               // the same viewer, moved into the redrawn pane (its state kept)
    BENCH.viewer.layout();
  } else {
    const holder = document.createElement('div');
    holder.className = 'v3d-holder';
    slot.appendChild(holder);
    BENCH.holder = holder;
    const st = stacks.find((s) => s.name === BENCH.stack);
    try {
      BENCH.viewer = await mountViewer(holder, { base: ctx.base, api: ctx.api, run: ctx.run, src: { stack: BENCH.stack },
        labels: st && st.has_labels ? 'run' : null, icon: ctx.icon, toast: ctx.toast, compact: true });
      const m = await import('./marks.js');
      m.attachMarks(BENCH.viewer, { ...ctx, src: { stack: BENCH.stack }, sources: BENCH.sources, finished: true });
      const mv = await import('./movie.js');
      mv.attachMovieButton(BENCH.viewer, { ...ctx, src: { stack: BENCH.stack }, finished: true });
    } catch (e) {
      holder.innerHTML = `<p class="bench-empty">The 3-D view could not be built: ${escH(e.message)}</p>`;
    }
  }
}

// ------------------------------------------------------------------ Raw data: a z-stack file
const RAW = { viewer: null, file: null };
export async function attachRaw(viewEl, file, run, deps) {
  if (RAW.viewer) RAW.viewer.destroy();
  RAW.file = file;
  const holder = document.createElement('div');
  holder.className = 'v3d-holder raw';
  viewEl.innerHTML = '';
  viewEl.appendChild(holder);
  let sources = { stacks: [] };
  try { sources = await deps.api(`/api/runs/${enc(run.id)}/v3d/sources`); } catch { /* no 3-D session */ }
  const stem = file.split('/').pop().replace(/(\.ome)?\.tiff?$/i, '');
  const st = (sources.stacks || []).find((s) => s.file === file || s.name === stem);
  const viewer = await mountViewer(holder, { base: deps.base, api: deps.api, run: run.id, src: { file }, labels: st && st.has_labels ? 'run' : null,
    icon: deps.icon, toast: deps.toast || (() => {}) });
  RAW.viewer = viewer;
  const finished = run.status === 'finished';
  const m = await import('./marks.js');
  m.attachMarks(viewer, { ...deps, run: run.id, src: { file }, sources, finished, go: deps.go, loadRuns: deps.loadRuns });
  const mv = await import('./movie.js');
  mv.attachMovieButton(viewer, { ...deps, run: run.id, src: { file }, finished, go: deps.go, loadRuns: deps.loadRuns });
  return viewer;
}
