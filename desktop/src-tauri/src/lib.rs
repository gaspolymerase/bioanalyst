//! BioAnalyst desktop: a native window around the local analysis server.
//!
//! Rust does what a shell is for: it owns the Python server's process (start on a free local
//! port, health check, log to a file, restart on a crash, stop on exit), watches the runs folder
//! so the interface updates when a run's files change, and provides native file dialogs, opening
//! run folders and exporting runs. It also mounts the lab's network drives (storage.rs), keeps SSH tunnels to compute
//! servers up (tunnel.rs), and hands the server the ba-native file tool shipped beside it. The numbers are all computed
//! by the Python package.

mod attention;
mod backend;
mod commands;
mod connections;
mod links;
mod remote;
mod settings;
mod setup;
mod storage;
mod tunnel;
mod watch;

use commands::AppState;
use std::sync::Arc;
use tauri::{Manager, RunEvent};

pub fn run() {
    let app = tauri::Builder::default()
        // before setup: macOS hands over the link that started the app (links.rs) as early as it can
        .manage(links::Pending::default())
        .plugin(tauri_plugin_dialog::init())
        .invoke_handler(tauri::generate_handler![
            commands::backend_info,
            commands::restart_backend,
            commands::get_settings,
            commands::save_settings,
            commands::pick_files,
            commands::pick_folder,
            commands::open_run_path,
            commands::export_run,
            commands::save_run_file,
            commands::read_backend_log,
            commands::open_backend_log,
            attention::request_attention,
            attention::bring_to_front,
            attention::set_attention_badge,
            links::take_links,
            links::open_external,
            connections::storage_info,
            connections::save_share,
            connections::remove_share,
            connections::mount_share,
            connections::mount_for,
            connections::open_volume,
            connections::list_servers,
            connections::save_server,
            connections::remove_server,
            connections::connect_server,
            connections::disconnect_server,
            connections::keep_server_port,
            connections::probe_server,
            connections::set_engine,
            connections::server_paths,
            connections::upload_paths,
        ])
        .setup(|app| {
            let handle = app.handle().clone();
            let config_dir = app.path().app_config_dir()?;
            let log_dir = app.path().app_log_dir()?;
            let settings_path = config_dir.join("settings.json");
            let settings = settings::Settings::load(&settings_path);
            // network drives and compute servers marked "at start" (storage.rs, tunnel.rs)
            let tunnels = Arc::new(tunnel::Tunnels::default());
            storage::mount_saved(settings.shares.clone(), log_dir.join("backend.log"));
            connections::connect_saved(
                &handle,
                &tunnels,
                &settings.servers,
                &log_dir.join("backend.log"),
            );
            app.manage(Arc::clone(&tunnels));
            let watcher = Arc::new(watch::RunsWatcher::new());
            let w = Arc::clone(&watcher);
            let h = handle.clone();
            // an installer build carries a kit to set up Python on the first start (setup.rs)
            let kit = app
                .path()
                .resource_dir()
                .ok()
                .and_then(|d| setup::Kit::find(&d));
            let sup = backend::Supervisor::new(
                handle,
                settings,
                log_dir.join("backend.log"),
                kit,
                move |home| w.follow(&h, home),
            );
            sup.start();
            app.manage(AppState {
                backend: sup,
                settings_path,
            });
            app.manage(watcher);
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building the BioAnalyst app");

    app.run(|handle, event| match event {
        RunEvent::Exit => {
            // no orphaned analysis server: stop it before the process ends
            handle.state::<AppState>().backend.shutdown();
            handle.state::<Arc<tunnel::Tunnels>>().shutdown();
        }
        // a bioanalyst:// link (links.rs), also when macOS started the app for it
        #[cfg(any(target_os = "macos", target_os = "ios"))]
        RunEvent::Opened { urls } => {
            links::opened(handle, urls.iter().map(|u| u.to_string()).collect());
        }
        _ => {}
    });
}
