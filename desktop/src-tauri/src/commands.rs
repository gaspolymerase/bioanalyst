//! Commands the interface calls (`window.__TAURI__.core.invoke`). Every path the interface names
//! is checked to stay inside a run folder of the data folder.

use crate::backend::{self, BackendInfo, Supervisor};
use crate::settings::Settings;
use std::fs::File;
use std::io;
use std::path::{Component, Path, PathBuf};
use std::sync::Arc;
use tauri::{AppHandle, Manager, State};
use tauri_plugin_dialog::DialogExt;

pub struct AppState {
    pub backend: Arc<Supervisor>,
    pub settings_path: PathBuf,
}

type Res<T> = Result<T, String>;

fn err(e: impl std::fmt::Display) -> String {
    e.to_string()
}

/// home/runs/ID/REL, or an error if ID or REL would leave it.
pub fn run_path(home: &Path, id: &str, rel: &str) -> Res<PathBuf> {
    let ok_id = !id.is_empty()
        && id != "."
        && id != ".."
        && id
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || "_.-".contains(c));
    if !ok_id {
        return Err(format!("not a run id: {id:?}"));
    }
    let rel = Path::new(rel);
    if rel.components().any(|c| !matches!(c, Component::Normal(_))) {
        return Err(format!("not a path inside the run: {}", rel.display()));
    }
    let p = home.join("runs").join(id).join(rel);
    if !p.exists() {
        return Err(format!("{} does not exist", p.display()));
    }
    Ok(p)
}

pub(crate) fn open_with_system(p: &Path) -> Res<()> {
    #[cfg(target_os = "macos")]
    let mut cmd = std::process::Command::new("open");
    #[cfg(target_os = "windows")]
    let mut cmd = std::process::Command::new("explorer");
    #[cfg(all(unix, not(target_os = "macos")))]
    let mut cmd = std::process::Command::new("xdg-open");
    let st = cmd.arg(p).status().map_err(err)?;
    if st.success() {
        Ok(())
    } else {
        Err(format!("could not open {}", p.display()))
    }
}

/// The group a run file goes under in the export, as in the interface's file lists (benchanalyst/outputs.py,
/// ui/outputs.js): Tables, Figures, Report and methods, or Data and environment (the rest, reproduce.py beside
/// recipe.json). The files on disk stay where they are.
pub fn export_group(rel: &str) -> &'static str {
    let name = rel.rsplit('/').next().unwrap_or(rel);
    let ext = match name.rsplit_once('.') {
        Some((stem, e)) if !stem.is_empty() => e.to_ascii_lowercase(),
        _ => String::new(),
    };
    match ext.as_str() {
        "csv" | "tsv" | "xlsx" | "xls" => "Tables",
        "png" | "svg" | "pdf" | "mp4" | "jpg" | "jpeg" | "gif" | "tif" | "tiff" | "webm" => "Figures",
        "md" | "html" | "htm" => "Report and methods",
        _ => "Data and environment",
    }
}

/// Zip a folder (files under it, hidden ones left out) into `dest`, entries under `prefix/<group>/` (export_group).
pub fn zip_dir(dir: &Path, dest: &Path, prefix: &str) -> io::Result<usize> {
    use zip::write::SimpleFileOptions;
    let mut zw = zip::ZipWriter::new(File::create(dest)?);
    let opts = SimpleFileOptions::default().compression_method(zip::CompressionMethod::Deflated);
    let mut stack = vec![dir.to_path_buf()];
    let mut n = 0;
    while let Some(d) = stack.pop() {
        let mut entries: Vec<_> = std::fs::read_dir(&d)?.filter_map(Result::ok).collect();
        entries.sort_by_key(|e| e.file_name());
        for e in entries {
            let name = e.file_name();
            if name.to_string_lossy().starts_with('.') {
                continue;
            }
            let p = e.path();
            let ft = e.file_type()?;
            if ft.is_dir() {
                stack.push(p);
            } else if ft.is_file() {
                let rel = p.strip_prefix(dir).map_err(io::Error::other)?;
                let rel = rel.to_string_lossy().replace('\\', "/");
                let entry = format!("{prefix}/{}/{rel}", export_group(&rel));
                zw.start_file(entry, opts).map_err(io::Error::other)?;
                io::copy(&mut File::open(&p)?, &mut zw)?;
                n += 1;
            }
        }
    }
    zw.finish().map_err(io::Error::other)?;
    Ok(n)
}

#[tauri::command]
pub fn backend_info(state: State<'_, AppState>) -> BackendInfo {
    state.backend.info()
}

#[tauri::command]
pub fn restart_backend(state: State<'_, AppState>) {
    state.backend.restart();
}

#[tauri::command]
pub fn get_settings(state: State<'_, AppState>) -> Settings {
    state.backend.settings()
}

#[tauri::command]
pub fn save_settings(state: State<'_, AppState>, settings: Settings) -> Res<Settings> {
    let s = settings.normalized();
    s.save(&state.settings_path).map_err(err)?;
    state.backend.set_settings(s.clone());
    Ok(s)
}

#[tauri::command]
pub async fn pick_files(app: AppHandle) -> Res<Vec<String>> {
    tauri::async_runtime::spawn_blocking(move || {
        let picked = app
            .dialog()
            .file()
            .set_title("Choose data files")
            .blocking_pick_files();
        picked
            .unwrap_or_default()
            .into_iter()
            .filter_map(|f| f.into_path().ok())
            .map(|p| p.display().to_string())
            .collect()
    })
    .await
    .map_err(err)
}

#[tauri::command]
pub async fn pick_folder(app: AppHandle) -> Res<Option<String>> {
    tauri::async_runtime::spawn_blocking(move || {
        app.dialog()
            .file()
            .set_title("Choose a folder of data files")
            .blocking_pick_folder()
            .and_then(|f| f.into_path().ok())
            .map(|p| p.display().to_string())
    })
    .await
    .map_err(err)
}

/// Open a run's folder in Finder, or one of its files in its default app.
#[tauri::command]
pub fn open_run_path(state: State<'_, AppState>, id: String, rel: String) -> Res<()> {
    if state.backend.is_remote() {
        return Err("This analysis is on the server: its folder is not on this computer. Export it to keep a copy.".into());
    }
    open_with_system(&run_path(&state.backend.home(), &id, &rel)?)
}

/// Where the scientist saves a file the server sends (an analysis on a lab server: remote.rs download).
fn log_request(app: &AppHandle, id: &str) {
    backend::log_line(app.state::<AppState>().backend.log_path(), &format!("[shell] saving {id} from the server"));
}

fn save_from_server(app: AppHandle, id: &str, url: String, name: String, title: &str) -> Res<Option<String>> {
    let Some((port, _, _)) = app.state::<AppState>().backend.endpoint() else {
        return Err("The analysis server is not answering".into());
    };
    log_request(&app, id);
    let Some(dest) = app
        .dialog()
        .file()
        .set_title(title)
        .set_file_name(name)
        .blocking_save_file()
    else {
        return Ok(None);
    };
    let dest = dest.into_path().map_err(err)?;
    crate::remote::download(port, &url, &dest)?;
    Ok(Some(dest.display().to_string()))
}

/// A run id as run_path accepts it (letters, digits, _ . -), for a request to the server.
fn ok_run_id(id: &str) -> Res<()> {
    let ok = !id.is_empty()
        && id != "."
        && id != ".."
        && id.chars().all(|c| c.is_ascii_alphanumeric() || "_.-".contains(c));
    if ok {
        Ok(())
    } else {
        Err(format!("not a run id: {id:?}"))
    }
}

/// Save the run folder as a .zip where the scientist chooses. Returns the path, or None if cancelled.
#[tauri::command]
pub async fn export_run(app: AppHandle, id: String) -> Res<Option<String>> {
    if app.state::<AppState>().backend.is_remote() {
        ok_run_id(&id)?;
        let url = format!("/api/runs/{id}/archive");    // the zip a browser downloads (web.py)
        let name = format!("benchanalyst-{id}.zip");
        return tauri::async_runtime::spawn_blocking(move || save_from_server(app, &id, url, name, "Export the run"))
            .await
            .map_err(err)?;
    }
    let dir = run_path(&app.state::<AppState>().backend.home(), &id, "")?;
    tauri::async_runtime::spawn_blocking(move || {
        let Some(dest) = app
            .dialog()
            .file()
            .set_title("Export the run")
            .set_file_name(format!("benchanalyst-{id}.zip"))
            .add_filter("Zip archive", &["zip"])
            .blocking_save_file()
        else {
            return Ok(None);
        };
        let dest = dest.into_path().map_err(err)?;
        zip_dir(&dir, &dest, &id).map_err(err)?;
        Ok(Some(dest.display().to_string()))
    })
    .await
    .map_err(err)?
}

/// Save one file of a run (reproduce.py) where the scientist chooses.
#[tauri::command]
pub async fn save_run_file(app: AppHandle, id: String, rel: String) -> Res<Option<String>> {
    if app.state::<AppState>().backend.is_remote() {
        ok_run_id(&id)?;
        if Path::new(&rel).components().any(|c| !matches!(c, Component::Normal(_))) {
            return Err(format!("not a path inside the run: {rel}"));
        }
        let name = rel.rsplit('/').next().unwrap_or(&rel).to_string();
        let url = format!("/runs/{id}/files/{}", crate::remote::q(&rel));
        return tauri::async_runtime::spawn_blocking(move || save_from_server(app, &id, url, name, "Save"))
            .await
            .map_err(err)?;
    }
    let src = run_path(&app.state::<AppState>().backend.home(), &id, &rel)?;
    let name = src
        .file_name()
        .map(|n| n.to_string_lossy().into_owned())
        .unwrap_or_default();
    tauri::async_runtime::spawn_blocking(move || {
        let Some(dest) = app
            .dialog()
            .file()
            .set_title("Save")
            .set_file_name(name)
            .blocking_save_file()
        else {
            return Ok(None);
        };
        let dest = dest.into_path().map_err(err)?;
        std::fs::copy(&src, &dest).map_err(err)?;
        Ok(Some(dest.display().to_string()))
    })
    .await
    .map_err(err)?
}

#[tauri::command]
pub fn read_backend_log(state: State<'_, AppState>, max_bytes: Option<u64>) -> Res<String> {
    match backend::tail(
        state.backend.log_path(),
        max_bytes.unwrap_or(8000).min(1 << 20),
    ) {
        Ok(s) => Ok(s),
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(String::new()),
        Err(e) => Err(err(e)),
    }
}

#[tauri::command]
pub fn open_backend_log(state: State<'_, AppState>) -> Res<()> {
    open_with_system(state.backend.log_path())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("ba-cmd-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(d.join("runs/r1/artifacts")).unwrap();
        std::fs::write(d.join("runs/r1/report.md"), "# r").unwrap();
        std::fs::write(d.join("runs/r1/artifacts/a.csv"), "x\n1\n").unwrap();
        std::fs::write(d.join("runs/r1/.job.json.tmp"), "{}").unwrap();
        d
    }

    #[test]
    fn run_path_stays_inside() {
        let home = tmp("path");
        assert!(run_path(&home, "r1", "").is_ok());
        assert!(run_path(&home, "r1", "report.md").is_ok());
        assert!(run_path(&home, "r1", "../r1/report.md").is_err());
        assert!(run_path(&home, "..", "").is_err());
        assert!(run_path(&home, "r1", "/etc/passwd").is_err());
        assert!(run_path(&home, "r1/..", "").is_err());
        assert!(run_path(&home, "nope", "").is_err());
        std::fs::remove_dir_all(home).ok();
    }

    #[test]
    fn zip_has_files_not_hidden() {
        let home = tmp("zip");
        let dest = home.join("out.zip");
        let n = zip_dir(&home.join("runs/r1"), &dest, "r1").unwrap();
        assert_eq!(n, 2);
        let z = zip::ZipArchive::new(File::open(&dest).unwrap()).unwrap();
        let mut names: Vec<_> = z.file_names().map(str::to_string).collect();
        names.sort();
        assert_eq!(names, ["r1/Report and methods/report.md", "r1/Tables/artifacts/a.csv"]);
        std::fs::remove_dir_all(home).ok();
    }

    #[test]
    fn export_groups_match_the_file_lists() {
        assert_eq!(export_group("summary.csv"), "Tables");
        assert_eq!(export_group("final_figures/Fig1.PNG"), "Figures");
        assert_eq!(export_group("movies/m.mp4"), "Figures");
        assert_eq!(export_group("METHODS.md"), "Report and methods");
        assert_eq!(export_group("reproduce.py"), "Data and environment");
        assert_eq!(export_group("recipe.json"), "Data and environment");
        assert_eq!(export_group("trajectory.jsonl"), "Data and environment");
        assert_eq!(export_group(".csv"), "Data and environment");
    }
}
