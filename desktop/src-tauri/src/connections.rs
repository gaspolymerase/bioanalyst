//! Commands for Settings › Storage and servers: network drives (storage.rs) and compute servers over SSH (tunnel.rs).
//! Both lists are kept in the app's settings.json; slow work (mounting, which may wait on a password dialog, and
//! asking a server what it has) runs on a blocking thread, never on the interface's.

use crate::commands::AppState;
use crate::settings::Settings;
use crate::storage::{self, StorageInfo};
use crate::tunnel::{self, Probe, Server, TunnelStatus, Tunnels};
use serde::Serialize;
use std::path::Path;
use std::sync::Arc;
use tauri::{AppHandle, State};

type Res<T> = Result<T, String>;

fn update(state: &AppState, f: impl FnOnce(&mut Settings) -> Res<()>) -> Res<Settings> {
    let mut s = state.backend.settings();
    f(&mut s)?;
    s.save(&state.settings_path).map_err(|e| e.to_string())?;
    state.backend.set_settings(s.clone());
    Ok(s)
}

async fn blocking<T: Send + 'static>(f: impl FnOnce() -> Res<T> + Send + 'static) -> Res<T> {
    tauri::async_runtime::spawn_blocking(f)
        .await
        .map_err(|e| e.to_string())?
}

// ------------------------------------------------------------------ network drives

#[tauri::command]
pub fn storage_info(state: State<'_, AppState>) -> StorageInfo {
    storage::info(&state.backend.settings().shares)
}

/// Save a share (or change its name and "mount at start"): the address is checked and written in one form.
#[tauri::command]
pub fn save_share(
    state: State<'_, AppState>,
    url: String,
    label: Option<String>,
    auto: bool,
) -> Res<StorageInfo> {
    let s = update(&state, |s| {
        s.shares = storage::with_share(std::mem::take(&mut s.shares), &url, label, auto)?;
        Ok(())
    })?;
    Ok(storage::info(&s.shares))
}

#[tauri::command]
pub fn remove_share(state: State<'_, AppState>, url: String) -> Res<StorageInfo> {
    let s = update(&state, |s| {
        s.shares.retain(|x| x.url != url);
        Ok(())
    })?;
    Ok(storage::info(&s.shares))
}

/// Mount a share; the folder it is at (remembered, see `mount_for`). The system may ask for the password first.
#[tauri::command]
pub async fn mount_share(state: State<'_, AppState>, url: String) -> Res<String> {
    let u = url.clone();
    let at = blocking(move || storage::mount(&u)).await?;
    let _ = update(&state, |s| {
        storage::remember_mount(&mut s.shares, &url, &at);
        Ok(())
    });
    Ok(at.display().to_string())
}

/// Mount the saved share an offline project folder lives on. None when no saved share fits it (the page then
/// opens Settings › Storage to add one).
#[tauri::command]
pub async fn mount_for(state: State<'_, AppState>, path: String) -> Res<Option<String>> {
    let shares = state.backend.settings().shares;
    let Some(share) = storage::share_for(&shares, Path::new(&path)).cloned() else {
        return Ok(None);
    };
    mount_share(state, share.url).await.map(Some)
}

/// Show a mounted network volume in Finder / the file manager (only those: the interface names the path).
#[tauri::command]
pub fn open_volume(path: String) -> Res<()> {
    let p = Path::new(&path);
    if !storage::is_on_volume(p, &storage::list_volumes()) {
        return Err(format!("{path} is not on a mounted network drive"));
    }
    crate::commands::open_with_system(p)
}

// ------------------------------------------------------------------ compute servers

#[derive(Serialize)]
pub struct ServerView {
    #[serde(flatten)]
    pub server: Server,
    pub tunnel: TunnelStatus,
}

fn views(servers: &[Server], tunnels: &Tunnels) -> Vec<ServerView> {
    servers
        .iter()
        .map(|s| ServerView {
            server: s.clone(),
            tunnel: tunnels.status(&s.name),
        })
        .collect()
}

fn find(state: &AppState, name: &str) -> Res<Server> {
    state
        .backend
        .settings()
        .servers
        .into_iter()
        .find(|s| s.name == name)
        .ok_or_else(|| format!("No server named {name:?}"))
}

#[tauri::command]
pub fn list_servers(
    state: State<'_, AppState>,
    tunnels: State<'_, Arc<Tunnels>>,
) -> Vec<ServerView> {
    views(&state.backend.settings().servers, &tunnels)
}

/// Add a server, or replace the one named `previous` (a rename keeps its place in the list).
#[tauri::command]
pub fn save_server(
    app: AppHandle,
    state: State<'_, AppState>,
    tunnels: State<'_, Arc<Tunnels>>,
    server: Server,
    previous: Option<String>,
) -> Res<Vec<ServerView>> {
    let server = tunnel::validated(server)?;
    let old = previous.unwrap_or_else(|| server.name.clone());
    let s = update(&state, |s| {
        if server.name != old && s.servers.iter().any(|x| x.name == server.name) {
            return Err(format!("There is already a server named {:?}", server.name));
        }
        match s.servers.iter_mut().find(|x| x.name == old) {
            Some(x) => *x = server.clone(),
            None => s.servers.push(server.clone()),
        }
        Ok(())
    })?;
    // a changed host or port takes effect at the next connect
    tunnels.disconnect(&app, &old);
    Ok(views(&s.servers, &tunnels))
}

#[tauri::command]
pub fn remove_server(
    app: AppHandle,
    state: State<'_, AppState>,
    tunnels: State<'_, Arc<Tunnels>>,
    name: String,
) -> Res<Vec<ServerView>> {
    tunnels.disconnect(&app, &name);
    let s = update(&state, |s| {
        s.servers.retain(|x| x.name != name);
        Ok(())
    })?;
    Ok(views(&s.servers, &tunnels))
}

#[tauri::command]
pub fn connect_server(
    app: AppHandle,
    state: State<'_, AppState>,
    tunnels: State<'_, Arc<Tunnels>>,
    name: String,
) -> Res<TunnelStatus> {
    let server = find(&state, &name)?;
    tunnels.inner().connect(&app, server)
}

#[tauri::command]
pub fn disconnect_server(app: AppHandle, tunnels: State<'_, Arc<Tunnels>>, name: String) {
    tunnels.disconnect(&app, &name);
}

/// Keep the tunnel's local port from now on (the model endpoint is about to point at it) and connect at start.
#[tauri::command]
pub fn keep_server_port(state: State<'_, AppState>, name: String, port: u16) -> Res<()> {
    update(&state, |s| {
        let x = s
            .servers
            .iter_mut()
            .find(|x| x.name == name)
            .ok_or("No such server")?;
        x.local_port = Some(port);
        x.auto = true;
        Ok(())
    })
    .map(|_| ())
}

#[tauri::command]
pub async fn probe_server(state: State<'_, AppState>, name: String) -> Res<Probe> {
    let server = find(&state, &name)?;
    blocking(move || tunnel::probe(&server)).await
}

/// At start: the servers marked "connect at start".
pub fn connect_saved(app: &AppHandle, tunnels: &Arc<Tunnels>, servers: &[Server], log: &Path) {
    for s in servers.iter().filter(|s| s.auto) {
        if let Err(e) = tunnels.connect(app, s.clone()) {
            crate::backend::log_line(
                log,
                &format!("[shell] could not connect to {}: {e}", s.name),
            );
        }
    }
}

// ------------------------------------------------------------------ analyses on a server (remote.rs)

/// Run analyses on this server (a name), or on this computer again (None): saved, then the server restarts there.
#[tauri::command]
pub fn set_engine(state: State<'_, AppState>, name: Option<String>) -> Res<()> {
    update(&state, |s| {
        if let Some(n) = &name {
            if !s.servers.iter().any(|x| &x.name == n) {
                return Err(format!("No server named {n:?}"));
            }
        }
        s.engine = name.clone();
        Ok(())
    })?;
    state.backend.restart();
    Ok(())
}

/// Paths of this computer as the analysis server reads them: the same paths when it runs here; on a lab server, the
/// path there for a file on a share both mount (the server's folder pairs), None for one it cannot read.
#[tauri::command]
pub fn server_paths(state: State<'_, AppState>, paths: Vec<String>) -> Vec<Option<String>> {
    let s = state.backend.settings();
    let server = s
        .engine
        .as_ref()
        .and_then(|n| s.servers.iter().find(|x| &x.name == n));
    match server {
        None => paths.into_iter().map(Some).collect(),
        Some(sv) => paths
            .iter()
            .map(|p| crate::remote::map_path(&sv.paths, p))
            .collect(),
    }
}

/// Send files and folders of this computer to the analysis server on a lab server: their paths there, in order.
/// Progress goes to the interface as "upload-progress" events.
#[tauri::command]
pub async fn upload_paths(
    app: AppHandle,
    state: State<'_, AppState>,
    paths: Vec<String>,
) -> Res<Vec<String>> {
    let Some((port, token, remote)) = state.backend.endpoint() else {
        return Err("The analysis server is not answering".into());
    };
    if !remote {
        return Ok(paths); // it reads this computer's files where they are
    }
    blocking(move || {
        crate::remote::upload(port, &token, &paths, |p| {
            let _ = tauri::Emitter::emit(&app, "upload-progress", p);
        })
    })
    .await
}
