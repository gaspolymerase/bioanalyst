//! Watches the runs folder (FSEvents on macOS, inotify on Linux) and tells the interface which
//! runs changed, so it refreshes a run when its files change instead of polling the server.
//!
//! A run writes trajectory.jsonl each turn, job.json on each status change (including a question
//! for the scientist), and report.md/meta.json at the end, so every state the interface shows
//! has a file change behind it. Events are debounced (250 ms) and grouped by run ID.

use notify::RecursiveMode;
use notify_debouncer_mini::{new_debouncer, DebounceEventResult, Debouncer};
use serde::Serialize;
use std::collections::BTreeSet;
use std::path::{Component, Path, PathBuf};
use std::sync::Mutex;
use std::time::Duration;
use tauri::{AppHandle, Emitter};

#[derive(Clone, Serialize)]
struct RunsChanged {
    ids: Vec<String>,
}

pub struct RunsWatcher {
    current: Mutex<Option<(PathBuf, Debouncer<notify::RecommendedWatcher>)>>,
}

impl RunsWatcher {
    pub fn new() -> RunsWatcher {
        RunsWatcher {
            current: Mutex::new(None),
        }
    }

    /// Watch `home`/runs (again only if the data folder changed).
    pub fn follow(&self, app: &AppHandle, home: &Path) {
        let runs = home.join("runs");
        let mut cur = self.current.lock().unwrap_or_else(|e| e.into_inner());
        if cur.as_ref().is_some_and(|(p, _)| *p == runs) {
            return;
        }
        *cur = None; // stops the old watcher
        if let Err(e) = std::fs::create_dir_all(&runs) {
            eprintln!("cannot create {}: {e}", runs.display());
            return;
        }
        let app = app.clone();
        // FSEvents reports canonical paths (/private/var/... for /var/...), so match both spellings
        let roots = [
            runs.clone(),
            runs.canonicalize().unwrap_or_else(|_| runs.clone()),
        ];
        let deb = new_debouncer(
            Duration::from_millis(250),
            move |res: DebounceEventResult| {
                let Ok(events) = res else { return };
                let ids: BTreeSet<String> = events
                    .iter()
                    .filter_map(|e| roots.iter().find_map(|r| run_id(r, &e.path)))
                    .collect();
                if !ids.is_empty() {
                    let _ = app.emit(
                        "runs-changed",
                        RunsChanged {
                            ids: ids.into_iter().collect(),
                        },
                    );
                }
            },
        );
        match deb {
            Ok(mut d) => match d.watcher().watch(&runs, RecursiveMode::Recursive) {
                Ok(()) => *cur = Some((runs, d)),
                Err(e) => eprintln!("cannot watch {}: {e}", runs.display()),
            },
            Err(e) => eprintln!("cannot start the file watcher: {e}"),
        }
    }
}

/// `root`/ID/anything -> ID (hidden names such as .DS_Store are not runs).
pub fn run_id(root: &Path, path: &Path) -> Option<String> {
    let rel = path.strip_prefix(root).ok()?;
    match rel.components().next()? {
        Component::Normal(s) => s
            .to_str()
            .filter(|s| !s.starts_with('.'))
            .map(str::to_string),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn run_id_from_paths() {
        let root = Path::new("/h/runs");
        assert_eq!(
            run_id(root, Path::new("/h/runs/20261119-1-ab/trajectory.jsonl")).as_deref(),
            Some("20261119-1-ab")
        );
        assert_eq!(
            run_id(root, Path::new("/h/runs/x/artifacts/a.png")).as_deref(),
            Some("x")
        );
        assert_eq!(run_id(root, Path::new("/h/uploads/x")), None);
        assert_eq!(run_id(root, Path::new("/h/runs/.DS_Store")), None);
    }
}
