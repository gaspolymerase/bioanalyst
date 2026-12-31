// Settings › Storage and servers: the lab's network drives (NAS) and compute servers reached over SSH.
//
// The desktop shell does the work (src-tauri/src/storage.rs, tunnel.rs, connections.rs): it mounts a share with the
// system's own dialog (the password stays in the keychain), keeps an SSH tunnel to a GPU server's model port up, and
// asks a server what it has. This page lists both, adds and removes them, and can point new analyses at a server's
// model through its tunnel. Offline project folders anywhere in the app get a "Mount" button (data-mount-root) that
// mounts the saved share they live on. In a browser the page says where to do it instead.
//
// "Run analyses here" moves the analysis server itself to a server (remote.rs): the app starts BioAnalyst there over
// SSH and talks to it through the tunnel. Its files are then the server's: toServer() gives a dropped or chosen path
// as the server sees it (a share both computers mount, from the folder pairs saved with the server) or uploads it.

const BA = () => window.BA;
export const C = { storage: null, servers: null, engine: null, probes: {}, busy: {}, err: null, loading: false, listening: false };

const safeDecode = (u) => { try { return decodeURI(u); } catch { return u; } };
const gb = (mb) => `${Math.round(mb / 1024)} GB`;

function probeWords(p) {
  if (!p) return '';
  if (p.error) return p.error;
  const bits = [];
  if (p.gpus.length) {
    const byName = {};
    for (const g of p.gpus) (byName[`${g.name.replace(/^NVIDIA\s+/, '')} ${gb(g.memory_mb)}`] ||= []).push(g);
    bits.push(Object.entries(byName).map(([n, gs]) => `${gs.length} × ${n}`).join(', '));
    const busy = p.gpus.filter((g) => g.util > 50).length;
    if (busy) bits.push(`${busy} busy`);
  } else bits.push('no GPU');
  if (p.cpus) bits.push(`${p.cpus} CPUs`);
  if (p.memory_gb) bits.push(`${p.memory_gb} GB memory`);
  if (p.slurm) bits.push('Slurm');
  bits.push(p.model_server ? (p.models.length ? `serves ${p.models.join(', ')}` : 'model server answers') : 'no model server on that port');
  bits.push(p.bioanalyst ? `BioAnalyst ${p.bioanalyst} installed` : 'BioAnalyst not installed there');
  return bits.join(' · ');
}

const STATE_WORDS = { off: 'Not connected', connecting: 'Connecting…', connected: 'Connected', retrying: 'Reconnecting…', failed: 'Could not connect' };

export async function loadConnections(force = false) {
  const { DESKTOP, invoke } = BA();
  if (!DESKTOP || C.loading || (C.storage && !force)) return;
  C.loading = true;
  try {
    let ds;
    [C.storage, C.servers, ds] = await Promise.all([invoke('storage_info'), invoke('list_servers'), invoke('get_settings')]);
    C.engine = (ds && ds.engine) || null;
    C.err = null;
  } catch (e) { C.err = String(e.message || e); }
  C.loading = false;
  if (!C.listening && window.__TAURI__?.event) {
    C.listening = true;
    window.__TAURI__.event.listen('tunnel-state', (e) => {
      const t = e.payload;
      const s = (C.servers || []).find((x) => x.name === t.name);
      if (s) { s.tunnel = t; redraw(); }
    });
  }
  redraw();
}

function redraw() {
  if (BA().state.route.view === 'settings') window.BASettings?.redraw?.();
}

// ------------------------------------------------------------------ the groups
export function connectionGroups(row) {
  const { esc, DESKTOP } = BA();
  if (!DESKTOP) {
    return [{ group: 'Network drives and servers', rows: [row({ key: 'storage.browser', label: 'In the desktop app',
      help: 'The desktop app mounts the lab’s network drives and keeps a connection to a compute server. Here, mount a share in Finder or the file manager and add its folder under Projects.',
      search: 'nas network drive share smb server ssh gpu compute', value: '<a class="st-link" href="#/projects">Projects</a>' })] }];
  }
  if (!C.storage) {
    loadConnections();
    return [{ group: 'Network drives', rows: [row({ key: 'storage.loading', label: C.err ? 'Could not read the drives' : 'Loading…', help: C.err || '', search: 'nas network drive', value: '' })] }];
  }
  return [engineGroup(row, esc), drivesGroup(row, esc), ...mountedGroup(row, esc), serversGroup(row, esc)];
}

// Where analyses run: this computer, or one of the servers (the whole analysis server moves there: remote.rs)
function engineGroup(row, esc) {
  const { state, APP_NAME } = BA();
  const b = state.backend || {};
  const here = !C.engine;
  const status = (name) => (b.remote === name || (!b.remote && name === null))
    ? (b.status === 'ready' ? 'Running' : b.status === 'failed' ? `Stopped: ${b.error || 'see the log'}` : 'Starting…') : '';
  const rows = [row({ key: 'engine.here', label: 'This computer', cls: `st-engine ${here ? 'on' : ''}`,
    help: [here ? status(null) : '', 'Analyses read files where they are and keep their folders on this computer.'].filter(Boolean).join(' · '),
    search: 'where analyses run this computer local engine',
    value: here ? '<span class="st-chosen">Chosen</span>' : '<button type="button" class="btn small" data-cx="engine" data-name="">Run here</button>' })];
  for (const s of C.servers || []) {
    const on = C.engine === s.name;
    const p = C.probes[s.name];
    const pairs = (s.paths || []).map((m) => `${m.local} = ${m.remote}`).join(', ');
    rows.push(row({ key: `engine.${s.name}`, label: s.name, cls: `st-engine ${on ? 'on' : ''}`,
      help: [on ? status(s.name) : '', `${APP_NAME} on ${s.host}${s.python ? ` (${s.python})` : ''}, data in ${s.data_home || '~/.bioanalyst'} there`,
        pairs ? `shared folders: ${pairs}` : 'no shared folders: files are sent to it', p && !p.error && !p.bioanalyst ? 'BioAnalyst is not installed there' : ''].filter(Boolean).join(' · '),
      search: `where analyses run remote server engine cluster ${s.name} ${s.host}`,
      value: `<button type="button" class="btn small" data-cx="engine-setup" data-name="${esc(s.name)}">Set up…</button>
        ${on ? '<span class="st-chosen">Chosen</span>' : `<button type="button" class="btn small primary" data-cx="engine" data-name="${esc(s.name)}">Run analyses here</button>`}` }));
  }
  return { group: 'Where analyses run', rows };
}

// "Set up…": BioAnalyst's Python there, its data folder, and the folders both computers see, as lines of text
function setupText(s) {
  return [`python = ${s.python || ''}`, `data = ${s.data_home || ''}`, ...(s.paths || []).map((m) => `${m.local} = ${m.remote}`)].join('\n');
}
function parseSetup(text) {
  const out = { python: null, data_home: null, paths: [] };
  for (const line of text.split('\n').map((l) => l.trim()).filter(Boolean)) {
    const i = line.indexOf('=');
    if (i < 0) throw new Error(`“${line}”: write it as name = value`);
    const k = line.slice(0, i).trim(), v = line.slice(i + 1).trim();
    if (k === 'python') out.python = v || null;
    else if (k === 'data') out.data_home = v || null;
    else out.paths.push({ local: k, remote: v });
  }
  return out;
}

function drivesGroup(row, esc) {
  const st = C.storage;
  const rows = st.shares.map((s) => {
    const name = s.label || decodeURIComponent(s.url.split('/').pop());
    const busy = C.busy[`share:${s.url}`];
    const where = s.mounted ? `Mounted at ${s.mounted}` : 'Not mounted';
    return row({ key: `share.${s.url}`, label: name, cls: `st-share ${s.mounted ? 'on' : ''}`,
      help: `${safeDecode(s.url)} · ${where}`, search: `nas network drive share smb ${name} ${s.url}`,
      value: `<span class="st"><span class="dot ${s.mounted ? 'ready' : 'stopped'}"></span></span>
        ${s.mounted ? `<button type="button" class="btn small" data-cx="open-volume" data-path="${esc(s.mounted)}">Show</button>`
          : `<button type="button" class="btn small primary" data-cx="mount" data-url="${esc(s.url)}" ${busy ? 'disabled' : ''}>${busy ? 'Mounting…' : 'Mount'}</button>`}
        <label class="st-check" title="Mount this share when the app starts"><input type="checkbox" data-cx="share-auto" data-url="${esc(s.url)}" ${s.auto ? 'checked' : ''}> At start</label>
        <button type="button" class="btn small ghost" data-cx="remove-share" data-url="${esc(s.url)}" aria-label="Forget ${esc(name)}">Forget</button>` });
  });
  rows.push(row({ key: 'share.add', label: 'Add a share', help: st.how, search: 'add nas network drive share smb afp nfs mount',
    value: `<form class="st-inline-form cx-form" data-cx-form="share">
      <input type="text" name="url" class="st-wide" placeholder="smb://nas.local/LabData" aria-label="Share address" required>
      <input type="text" name="label" placeholder="Name (optional)" aria-label="Name" size="14">
      <button class="btn small">Save</button></form>` }));
  return { group: 'Network drives', rows };
}

function mountedGroup(row, esc) {
  const saved = new Set(C.storage.shares.map((s) => s.mounted).filter(Boolean));
  const others = C.storage.volumes.filter((v) => !saved.has(v.path));
  if (!others.length) return [];
  return [{ group: 'Mounted now', rows: others.map((v) => {
    const url = v.kind === 'smb' || v.kind === 'afp' ? `${v.kind}:${v.source.startsWith('//') ? v.source : `//${v.source}`}`
      : v.kind === 'nfs' ? `nfs://${v.source.replace(':/', '/')}` : '';
    return row({ key: `vol.${v.path}`, label: v.path.split('/').pop() || v.path, help: `${safeDecode(v.source)} (${v.kind}) at ${v.path}`,
      search: `mounted network drive share ${v.path} ${v.source}`,
      value: `<button type="button" class="btn small" data-cx="open-volume" data-path="${esc(v.path)}">Show</button>
        ${url ? `<button type="button" class="btn small" data-cx="remember" data-url="${esc(url.replace(/^(\w+:\/\/)[^@/]*@/, '$1'))}">Remember</button>` : ''}` });
  }) }];
}

function serversGroup(row, esc) {
  const { state } = BA();
  const cur = (state.config || {}).base_url || '';
  const rows = (C.servers || []).map((s) => {
    const t = s.tunnel || { state: 'off' };
    const p = C.probes[s.name];
    const inUse = t.url && cur.startsWith(t.url.replace(/\/v1$/, ''));
    const where = t.state === 'connected' && t.local_port ? `, on this computer at 127.0.0.1:${t.local_port}` : '';
    const help = [`${s.host}${s.ssh_port ? `:${s.ssh_port}` : ''}, model port ${s.remote_port || 8000}`,
      `${STATE_WORDS[t.state] || t.state}${where}${t.error && t.state !== 'connected' ? `: ${t.error}` : ''}`,
      p ? probeWords(p) : '', inUse ? 'New analyses use this server' : ''].filter(Boolean).join(' · ');
    const on = t.state === 'connected' || t.state === 'connecting' || t.state === 'retrying';
    const probing = C.busy[`probe:${s.name}`];
    return row({ key: `server.${s.name}`, label: s.name, cls: `st-server ${t.state}`, help, search: `compute server ssh gpu tunnel model ${s.name} ${s.host}`,
      value: `<span class="st"><span class="dot ${t.state === 'connected' ? 'ready' : t.state === 'failed' ? 'failed' : on ? 'starting' : 'stopped'}"></span></span>
        <button type="button" class="btn small" data-cx="probe" data-name="${esc(s.name)}" ${probing ? 'disabled' : ''}>${probing ? 'Checking…' : 'Check'}</button>
        ${on ? `<button type="button" class="btn small" data-cx="disconnect" data-name="${esc(s.name)}">Disconnect</button>`
          : `<button type="button" class="btn small primary" data-cx="connect" data-name="${esc(s.name)}">Connect</button>`}
        ${t.state === 'connected' && t.url && !inUse ? `<button type="button" class="btn small primary" data-cx="use" data-name="${esc(s.name)}">Use for analyses</button>` : ''}
        <button type="button" class="btn small ghost" data-cx="remove-server" data-name="${esc(s.name)}" aria-label="Remove ${esc(s.name)}">Remove</button>` });
  });
  rows.push(row({ key: 'server.add', label: 'Add a server', search: 'add compute server ssh gpu cluster tunnel vllm sglang ollama',
    help: 'Uses your own SSH keys and ~/.ssh/config (jump hosts too); no password is asked for or kept. The model port is where vLLM, SGLang or Ollama listens on that server.',
    value: `<form class="st-inline-form cx-form" data-cx-form="server">
      <input type="text" name="name" placeholder="Name" aria-label="Server name" size="10" required>
      <input type="text" name="host" placeholder="user@gpu01.lab.edu" aria-label="SSH host" size="20" required>
      <input type="number" name="remote_port" placeholder="8000" min="1" max="65535" aria-label="Model port" title="Model port on the server" class="cx-port">
      <details class="cx-more"><summary>More</summary>
        <input type="number" name="ssh_port" placeholder="SSH port 22" min="1" max="65535" aria-label="SSH port" class="cx-port wide">
        <input type="text" name="identity" placeholder="Key file (optional)" aria-label="Key file" size="18"></details>
      <button class="btn small">Save</button></form>` }));
  return { group: 'Compute servers', rows };
}

// ------------------------------------------------------------------ actions
async function act(fn, key) {
  const { toast } = BA();
  if (key) { C.busy[key] = true; redraw(); }
  try { return await fn(); } catch (e) { toast(String(e.message || e), true); return null; } finally { if (key) { delete C.busy[key]; redraw(); } }
}

async function useServer(name) {
  const { api, invoke, state, toast } = BA();
  const s = C.servers.find((x) => x.name === name);
  const t = s && s.tunnel;
  if (!t || !t.url) return;
  const p = C.probes[name] || await invoke('probe_server', { name }).catch(() => null);
  const model = (p && p.models && p.models[0]) || (state.config || {}).model || '';
  state.config = await api('/api/config', { method: 'PUT', json: { base_url: t.url, model } });
  const ds = await invoke('get_settings');
  await invoke('save_settings', { settings: { ...ds, base_url: state.config.base_url, model: state.config.model } });
  await invoke('keep_server_port', { name, port: t.local_port });
  C.servers = await invoke('list_servers');
  toast(`New analyses and chats use ${model || 'the model'} on ${name}. The connection comes back when the app starts.`);
}

document.addEventListener('click', async (e) => {
  const b = e.target.closest('[data-cx]');
  if (!b || b.tagName === 'INPUT') return;
  const { invoke, toast } = BA();
  const { cx, url, name, path } = b.dataset;
  e.preventDefault();
  if (cx === 'mount') {
    const at = await act(() => invoke('mount_share', { url }), `share:${url}`);
    if (at) { toast(`Mounted at ${at}.`); C.storage = await invoke('storage_info'); BA().refreshLibrary?.(); }
  } else if (cx === 'open-volume') await act(() => invoke('open_volume', { path }));
  else if (cx === 'remove-share') { const r = await act(() => invoke('remove_share', { url })); if (r) C.storage = r; }
  else if (cx === 'remember') { const r = await act(() => invoke('save_share', { url, label: null, auto: false })); if (r) { C.storage = r; toast('Saved: it can be mounted from here, and at start.'); } }
  else if (cx === 'connect') await act(() => invoke('connect_server', { name }));
  else if (cx === 'disconnect') await act(() => invoke('disconnect_server', { name }));
  else if (cx === 'probe') {
    const p = await act(() => invoke('probe_server', { name }), `probe:${name}`);
    C.probes[name] = p || { error: 'The server did not answer: see the message above.' };
  } else if (cx === 'use') await act(() => useServer(name));
  else if (cx === 'engine') {
    const target = name || null;
    try {
      await invoke('set_engine', { name: target });
      C.engine = target;
      toast(target ? `Starting BioAnalyst on ${target}…` : 'Analyses run on this computer again.');
    } catch (err) { toast(String(err.message || err), true); }
  } else if (cx === 'engine-setup') await act(() => setupServer(name));
  else if (cx === 'remove-server') { const r = await act(() => invoke('remove_server', { name })); if (r) C.servers = r; }
  redraw();
});

document.addEventListener('change', async (e) => {
  const t = e.target;
  if (t.dataset?.cx !== 'share-auto') return;
  const s = C.storage.shares.find((x) => x.url === t.dataset.url);
  const r = await act(() => BA().invoke('save_share', { url: s.url, label: s.label || null, auto: t.checked }));
  if (r) C.storage = r;
  redraw();
});

document.addEventListener('submit', async (e) => {
  const f = e.target.closest('[data-cx-form]');
  if (!f) return;
  e.preventDefault();
  e.stopImmediatePropagation();
  const { invoke, toast } = BA();
  const v = (k) => (f.elements[k] ? f.elements[k].value.trim() : '');
  const num = (k) => (v(k) ? Number(v(k)) : null);
  if (f.dataset.cxForm === 'share') {
    const r = await act(() => invoke('save_share', { url: v('url'), label: v('label') || null, auto: false }));
    if (r) { C.storage = r; toast('Share saved. Mount it when you need it, or tick “At start”.'); }
  } else {
    const server = { name: v('name'), host: v('host'), remote_port: num('remote_port') || 8000, ssh_port: num('ssh_port'), identity: v('identity') || null, auto: false };
    const r = await act(() => invoke('save_server', { server, previous: null }));
    if (r) { C.servers = r; toast(`${server.name} saved. Check asks it what it has; Connect opens the tunnel.`); }
  }
  redraw();
}, true);

async function setupServer(name) {
  const { invoke, toast } = BA();
  const { ask } = await import('./lib/dialog.js');
  const s = C.servers.find((x) => x.name === name);
  const text = await ask(`Running analyses on ${name}`, { value: setupText(s), multiline: true, okLabel: 'Save',
    placeholder: 'python = ~/envs/bioanalyst/bin/python\ndata = ~/.bioanalyst\n/Volumes/LabShare = /mnt/labshare' });
  if (text == null) return;
  const got = parseSetup(text);
  const { tunnel, ...plain } = s;
  C.servers = await invoke('save_server', { server: { ...plain, ...got }, previous: name });
  toast(C.engine === name ? 'Saved. It takes effect when BioAnalyst starts there again (Run here, then back).' : 'Saved.');
}

// Paths of this computer as the analysis server reads them. On this computer: the same. On a server: the path
// there for a file on a share both mount, else the file is sent to it first (a toast shows how far it is).
export async function toServer(paths) {
  const { invoke, state, toast } = BA();
  if (!state.backend || !state.backend.remote || !paths || !paths.length) return paths;
  const mapped = await invoke('server_paths', { paths });
  const need = paths.filter((_, i) => !mapped[i]);
  let sent = [];
  if (need.length) {
    const t = toast(`Sending ${need.length === 1 ? need[0].split('/').pop() : `${need.length} items`} to ${state.backend.remote}…`, false, { ms: 3600000 });
    const label = t && t.element && t.element.querySelector('span');
    const off = window.__TAURI__?.event ? await window.__TAURI__.event.listen('upload-progress', (e) => {
      const p = e.payload;
      if (label && p.total) label.textContent = `Sending to ${state.backend.remote}: ${Math.round((100 * p.done) / p.total)}%${p.file ? ` (${p.file})` : ''}`;
    }) : null;
    try { sent = await invoke('upload_paths', { paths: need }); } finally { if (off) off(); if (t) t.close(); }
  }
  let k = 0;
  return paths.map((p, i) => mapped[i] || sent[k++]);
}

// ------------------------------------------------------------------ "Mount" on an offline project folder, anywhere
export function mountButton(path) {
  const { DESKTOP, esc, icon } = BA();
  return DESKTOP ? `<button type="button" class="btn small" data-mount-root="${esc(path)}">${icon('hard-drive', 14)} Mount</button>` : '';
}

document.addEventListener('click', async (e) => {
  const b = e.target.closest('[data-mount-root]');
  if (!b) return;
  e.preventDefault();
  const { invoke, toast, go } = BA();
  b.disabled = true;
  try {
    const at = await invoke('mount_for', { path: b.dataset.mountRoot });
    if (at == null) {
      toast('No saved network drive holds this folder: add its share in Settings › Storage and servers.');
      go('#/settings/storage');
      return;
    }
    toast(`Mounted at ${at}.`);
    C.storage = null;
    await BA().refreshLibrary?.();
  } catch (err) { toast(String(err.message || err), true); } finally { b.disabled = false; }
});
