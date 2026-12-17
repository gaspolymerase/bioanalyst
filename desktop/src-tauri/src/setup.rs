//! First-start setup of the Python environment, for the installer build.
//!
//! The installer (`desktop/package.sh`) puts a small kit in the app's resources (`env/`): the `uv` binary, the
//! project (pyproject.toml, uv.lock, the `benchanalyst` package) and `manifest.json` (version, the lock's sha256,
//! the Python version). The app itself holds no Python. On the first start, and after an update whose kit differs,
//! the app copies the project to `~/.bioanalyst/app/<version>-<lock>/` and runs, with that `uv`:
//!
//!   uv python install <python>                                     -> ~/.bioanalyst/python
//!   uv sync --frozen --all-extras --python <python> --project ...   -> ~/.bioanalyst/venv
//!
//! which downloads Python and exactly the locked packages (about 1 GB, the first time), the same environment the
//! README's `uv sync --frozen --all-extras` makes. `uv` is copied out of the bundle first, so a quarantine flag on
//! the downloaded app never reaches the program it runs. `setup.json` in the environment records the kit it was made
//! from; a start whose kit matches skips all of this. The user's own uv settings are not read (UV_NO_CONFIG).

use serde::{Deserialize, Serialize};
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicU32, Ordering};

/// The uv process running now (0: none), so quitting the app can stop it.
static UV_PID: AtomicU32 = AtomicU32::new(0);

/// Stop a running uv (the app is quitting). The next start runs the setup again.
pub fn stop_running() {
    let pid = UV_PID.swap(0, Ordering::SeqCst);
    #[cfg(unix)]
    if pid != 0 {
        unsafe {
            libc::kill(pid as libc::pid_t, libc::SIGTERM);
        }
    }
    #[cfg(not(unix))]
    let _ = pid;
}

/// `manifest.json` in the kit, written by `desktop/package.sh`.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct Manifest {
    pub version: String,
    pub lock_sha256: String,
    pub python: String,
    #[serde(default)]
    pub uv_version: String,
}

/// The kit inside the app's resources.
#[derive(Debug, Clone)]
pub struct Kit {
    pub dir: PathBuf,
    pub manifest: Manifest,
}

impl Kit {
    /// `<resources>/env`, when this is an installer build.
    pub fn find(resource_dir: &Path) -> Option<Kit> {
        let dir = resource_dir.join("env");
        let raw = std::fs::read_to_string(dir.join("manifest.json")).ok()?;
        let manifest: Manifest = serde_json::from_str(&raw).ok()?;
        if !dir.join("uv").is_file() || !dir.join("project").join("uv.lock").is_file() {
            return None;
        }
        Some(Kit { dir, manifest })
    }

    /// A short name for this kit: the folder its project copy goes to.
    pub fn tag(&self) -> String {
        let sha: String = self.manifest.lock_sha256.chars().take(12).collect();
        format!("{}-{}", self.manifest.version, sha)
    }
}

/// Where the managed environment and its parts live (all under ~/.bioanalyst, uv's cache in ~/Library/Caches).
#[derive(Debug, Clone)]
pub struct Layout {
    pub root: PathBuf,
    pub venv: PathBuf,
    pub python_dir: PathBuf,
    pub apps: PathBuf,
    pub bin: PathBuf,
    pub cache: PathBuf,
}

impl Layout {
    pub fn under(home: &Path) -> Layout {
        let root = home.join(".bioanalyst");
        Layout {
            venv: root.join("venv"),
            python_dir: root.join("python"),
            apps: root.join("app"),
            bin: root.join("bin"),
            cache: home
                .join("Library")
                .join("Caches")
                .join("org.biomanager.bioanalyst")
                .join("uv"),
            root,
        }
    }

    fn record(&self) -> PathBuf {
        self.venv.join("setup.json")
    }
}

/// What a finished setup wrote: the kit's manifest and where its project copy is.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
struct Record {
    manifest: Manifest,
    project: String,
}

/// True when the environment was made from this kit and still has its Python.
pub fn is_current(kit: &Kit, lay: &Layout) -> bool {
    let Ok(raw) = std::fs::read_to_string(lay.record()) else {
        return false;
    };
    let Ok(rec) = serde_json::from_str::<Record>(&raw) else {
        return false;
    };
    rec.manifest == kit.manifest
        && Path::new(&rec.project).join("uv.lock").is_file()
        && crate::settings::python_of(&lay.venv).is_file()
}

/// One line of progress for the interface.
#[derive(Debug, Clone, Serialize)]
pub struct Progress {
    /// 1 = preparing, 2 = Python, 3 = analysis packages
    pub step: u8,
    pub steps: u8,
    pub title: String,
    pub line: Option<String>,
    /// packages fetched so far in step 3 (uv's "Downloaded" lines; small packages are not listed)
    pub downloaded: u32,
}

/// Make (or bring up to date) the environment from the kit. `log` gets every line uv prints; `progress` gets the
/// step and uv's latest line. Errors are short sentences for the interface.
pub fn install(
    kit: &Kit,
    lay: &Layout,
    log: &dyn Fn(&str),
    progress: &dyn Fn(Progress),
) -> Result<(), String> {
    let steps = 3;
    let report = |step: u8, title: &str, line: Option<String>, downloaded: u32| {
        progress(Progress {
            step,
            steps,
            title: title.into(),
            line,
            downloaded,
        })
    };
    report(1, "Preparing", None, 0);
    log(&format!(
        "setup: BioAnalyst {} (uv.lock {}), Python {}, into {}",
        kit.manifest.version,
        kit.manifest
            .lock_sha256
            .chars()
            .take(12)
            .collect::<String>(),
        kit.manifest.python,
        lay.venv.display()
    ));
    for d in [&lay.root, &lay.apps, &lay.bin, &lay.cache] {
        std::fs::create_dir_all(d).map_err(|e| format!("could not make {}: {e}", d.display()))?;
    }
    let uv = lay.bin.join("uv");
    copy_executable(&kit.dir.join("uv"), &uv)
        .map_err(|e| format!("could not copy uv to {}: {e}", uv.display()))?;
    let project = lay.apps.join(kit.tag());
    copy_project(&kit.dir.join("project"), &project)
        .map_err(|e| format!("could not copy the project to {}: {e}", project.display()))?;
    // the record is removed first: an interrupted setup must run again
    let _ = std::fs::remove_file(lay.record());

    let title2 = format!("Downloading Python {}", kit.manifest.python);
    report(2, &title2, None, 0);
    run_uv(
        &uv,
        lay,
        // --no-bin: no python3.x link in ~/.local/bin (the scientist's PATH is not BioAnalyst's business)
        &["python", "install", "--no-bin", &kit.manifest.python],
        log,
        &mut |line, _| report(2, &title2, Some(line.to_string()), 0),
    )
    .map_err(|e| step_error("Python could not be installed", e))?;

    let title3 = "Downloading and installing the analysis tools";
    report(3, title3, None, 0);
    let proj = project.display().to_string();
    let mut downloaded = 0u32;
    run_uv(
        &uv,
        lay,
        &[
            "sync",
            "--frozen",
            "--all-extras",
            "--python",
            &kit.manifest.python,
            "--project",
            &proj,
        ],
        log,
        &mut |line, _| {
            if line.trim_start().starts_with("Downloaded ") {
                downloaded += 1;
            }
            report(3, title3, Some(line.to_string()), downloaded)
        },
    )
    .map_err(|e| step_error("The analysis tools could not be installed", e))?;

    let rec = Record {
        manifest: kit.manifest.clone(),
        project: proj,
    };
    std::fs::write(
        lay.record(),
        serde_json::to_vec_pretty(&rec).map_err(|e| e.to_string())?,
    )
    .map_err(|e| format!("could not write {}: {e}", lay.record().display()))?;
    // earlier versions' project copies are no longer used (each run keeps its own uv.lock under the data folder)
    if let Ok(rd) = std::fs::read_dir(&lay.apps) {
        for e in rd.flatten() {
            if e.path() != project {
                let _ = std::fs::remove_dir_all(e.path());
            }
        }
    }
    log("setup: done");
    Ok(())
}

/// The environment uv runs with: only the kit's own places, nothing from the user's uv configuration.
fn uv_command(uv: &Path, lay: &Layout) -> Command {
    let mut cmd = Command::new(uv);
    for k in [
        "VIRTUAL_ENV",
        "UV_PYTHON",
        "UV_INDEX_URL",
        "UV_EXTRA_INDEX_URL",
        "UV_DEFAULT_INDEX",
        "UV_INDEX",
        "UV_OFFLINE",
        "CONDA_PREFIX",
        "PYTHONHOME",
        "PYTHONPATH",
    ] {
        cmd.env_remove(k);
    }
    cmd.env("UV_NO_CONFIG", "1")
        .env("UV_PROJECT_ENVIRONMENT", &lay.venv)
        .env("UV_PYTHON_INSTALL_DIR", &lay.python_dir)
        .env("UV_PYTHON_PREFERENCE", "only-managed")
        .env("UV_CACHE_DIR", &lay.cache)
        .env("UV_NO_PROGRESS", "1")
        .env("NO_COLOR", "1")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    cmd
}

/// Run uv, passing each line it prints (stdout and stderr) to `log` and `each`. Err is uv's last line.
fn run_uv(
    uv: &Path,
    lay: &Layout,
    args: &[&str],
    log: &dyn Fn(&str),
    each: &mut dyn FnMut(&str, bool),
) -> Result<(), String> {
    log(&format!("setup: uv {}", args.join(" ")));
    let mut child = uv_command(uv, lay)
        .args(args)
        .spawn()
        .map_err(|e| format!("uv did not start ({e})"))?;
    UV_PID.store(child.id(), Ordering::SeqCst);
    let (tx, rx) = std::sync::mpsc::channel::<(String, bool)>();
    let mut readers = Vec::new();
    if let Some(out) = child.stdout.take() {
        let tx = tx.clone();
        readers.push(std::thread::spawn(move || {
            for l in BufReader::new(out).lines().map_while(Result::ok) {
                let _ = tx.send((l, false));
            }
        }));
    }
    if let Some(err) = child.stderr.take() {
        let tx = tx.clone();
        readers.push(std::thread::spawn(move || {
            for l in BufReader::new(err).lines().map_while(Result::ok) {
                let _ = tx.send((l, true));
            }
        }));
    }
    drop(tx);
    let mut tail: Vec<String> = Vec::new();
    for (line, is_err) in rx {
        log(&format!("uv: {line}"));
        let t: String = line.trim().chars().take(300).collect();
        if !t.is_empty() {
            each(&t, is_err);
            tail.push(t);
            if tail.len() > 60 {
                tail.remove(0);
            }
        }
    }
    for r in readers {
        let _ = r.join();
    }
    let st = child.wait().map_err(|e| e.to_string());
    UV_PID.store(0, Ordering::SeqCst);
    let st = st?;
    if st.success() {
        Ok(())
    } else if tail.is_empty() {
        Err(format!("uv exited ({st})"))
    } else {
        Err(explain(&tail))
    }
}

const OFFLINE: &str = "BioAnalyst could not download what it needs.";

/// The step's name before uv's error, unless the error already says plainly that the download failed.
fn step_error(what: &str, e: String) -> String {
    if e.starts_with(OFFLINE) {
        e
    } else {
        format!("{what}: {e}")
    }
}

/// A sentence from uv's last lines: when they show the network failed, say so plainly; otherwise uv's own
/// `error:` line (or its last line).
fn explain(tail: &[String]) -> String {
    const NETWORK: [&str; 9] = [
        "dns error",
        "failed to lookup address",
        "tcp connect error",
        "connection refused",
        "timed out",
        "tunnel error",
        "network is unreachable",
        "certificate",
        "error sending request",
    ];
    let low = tail.join("\n").to_lowercase();
    if NETWORK.iter().any(|k| low.contains(k)) {
        return format!(
            "{OFFLINE} Check that this computer is online (and that a firewall or proxy lets it reach github.com \
             and pypi.org), then press Try again."
        );
    }
    tail.iter()
        .find_map(|l| l.strip_prefix("error:").map(|e| e.trim().to_string()))
        .unwrap_or_else(|| tail[tail.len() - 1].clone())
}

/// Copy a program and make sure it can run: executable bits, and no quarantine flag carried over from a download.
fn copy_executable(src: &Path, dst: &Path) -> std::io::Result<()> {
    let tmp = dst.with_extension("tmp");
    let _ = std::fs::remove_file(&tmp);
    std::fs::copy(src, &tmp)?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        std::fs::set_permissions(&tmp, std::fs::Permissions::from_mode(0o755))?;
    }
    clear_quarantine(&tmp);
    std::fs::rename(&tmp, dst)
}

#[cfg(target_os = "macos")]
fn clear_quarantine(p: &Path) {
    use std::ffi::CString;
    use std::os::unix::ffi::OsStrExt;
    if let (Ok(path), Ok(name)) = (
        CString::new(p.as_os_str().as_bytes()),
        CString::new("com.apple.quarantine"),
    ) {
        unsafe {
            libc::removexattr(path.as_ptr(), name.as_ptr(), 0);
        }
    }
}

#[cfg(not(target_os = "macos"))]
fn clear_quarantine(_p: &Path) {}

/// Copy the kit's project to its own folder (uv builds the package there, so it must be writable). A complete copy
/// already there is kept; otherwise it is made in a temporary folder and moved into place.
fn copy_project(src: &Path, dst: &Path) -> std::io::Result<()> {
    if dst.join("uv.lock").is_file()
        && std::fs::read(dst.join("uv.lock"))? == std::fs::read(src.join("uv.lock"))?
        && dst.join(".complete").is_file()
    {
        return Ok(());
    }
    let tmp = dst.with_extension("partial");
    let _ = std::fs::remove_dir_all(&tmp);
    copy_tree(src, &tmp)?;
    std::fs::write(tmp.join(".complete"), b"")?;
    let _ = std::fs::remove_dir_all(dst);
    std::fs::rename(&tmp, dst)
}

fn copy_tree(src: &Path, dst: &Path) -> std::io::Result<()> {
    std::fs::create_dir_all(dst)?;
    for e in std::fs::read_dir(src)? {
        let e = e?;
        let to = dst.join(e.file_name());
        if e.file_type()?.is_dir() {
            copy_tree(&e.path(), &to)?;
        } else {
            std::fs::copy(e.path(), &to)?;
            clear_quarantine(&to);
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("ba-setup-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(&d).unwrap();
        d
    }

    fn fake_kit(res: &Path, uv_script: &str) -> Kit {
        let env = res.join("env");
        std::fs::create_dir_all(env.join("project").join("benchanalyst")).unwrap();
        std::fs::write(env.join("project").join("uv.lock"), "version = 1\n").unwrap();
        std::fs::write(
            env.join("project").join("benchanalyst").join("__init__.py"),
            "",
        )
        .unwrap();
        std::fs::write(env.join("uv"), uv_script).unwrap();
        let m = Manifest {
            version: "9.9.9".into(),
            lock_sha256: "abcdef0123456789".into(),
            python: "3.13.7".into(),
            uv_version: "test".into(),
        };
        std::fs::write(env.join("manifest.json"), serde_json::to_vec(&m).unwrap()).unwrap();
        Kit::find(res).expect("kit")
    }

    #[test]
    fn no_kit_without_manifest() {
        let d = tmp("nokit");
        assert!(Kit::find(&d).is_none());
        std::fs::remove_dir_all(d).ok();
    }

    #[cfg(unix)]
    #[test]
    fn install_runs_uv_and_records_the_kit() {
        let d = tmp("install");
        // a stand-in uv: `sync` makes the venv's python, as the real one does
        let script = "#!/bin/sh\n\
            echo \"args: $*\"\n\
            if [ \"$1\" = sync ]; then\n\
              echo 'Downloaded numpy' >&2; echo 'Downloaded scipy' >&2\n\
              mkdir -p \"$UV_PROJECT_ENVIRONMENT/bin\" && touch \"$UV_PROJECT_ENVIRONMENT/bin/python\"\n\
              [ \"$UV_NO_CONFIG\" = 1 ] || exit 3\n\
            fi\n";
        let kit = fake_kit(&d.join("res"), script);
        let lay = Layout::under(&d.join("home"));
        assert!(!is_current(&kit, &lay));
        let lines = std::sync::Mutex::new(Vec::<String>::new());
        let last = std::sync::Mutex::new(None::<Progress>);
        install(
            &kit,
            &lay,
            &|l| lines.lock().unwrap().push(l.to_string()),
            &|p| *last.lock().unwrap() = Some(p),
        )
        .unwrap();
        assert!(is_current(&kit, &lay));
        let p = last.lock().unwrap().clone().unwrap();
        assert_eq!((p.step, p.downloaded), (3, 2));
        let log = lines.lock().unwrap().join("\n");
        assert!(log.contains("args: python install --no-bin 3.13.7"));
        assert!(log.contains("args: sync --frozen --all-extras --python 3.13.7 --project"));
        assert!(lay.apps.join(kit.tag()).join("uv.lock").is_file());
        // a different kit (an update) is not current
        let mut k2 = kit.clone();
        k2.manifest.version = "9.9.10".into();
        assert!(!is_current(&k2, &lay));
        std::fs::remove_dir_all(d).ok();
    }

    #[test]
    fn explain_prefers_the_error_line() {
        let t = |v: &[&str]| v.iter().map(|s| s.to_string()).collect::<Vec<_>>();
        assert_eq!(
            explain(&t(&[
                "Resolved 120 packages",
                "error: Disk quota exceeded",
                "  Caused by: os error 69"
            ])),
            "Disk quota exceeded"
        );
        assert!(explain(&t(&[
            "error: Failed to download",
            "Caused by: Connection refused (os error 61)"
        ]))
        .starts_with("BioAnalyst could not download"));
        assert_eq!(explain(&t(&["something odd"])), "something odd");
    }

    #[cfg(unix)]
    #[test]
    fn a_failed_sync_says_why_and_is_not_current() {
        let d = tmp("fail");
        let script = "#!/bin/sh\nif [ \"$1\" = sync ]; then echo 'error: Request failed after 3 retries: dns error' >&2; exit 2; fi\n";
        let kit = fake_kit(&d.join("res"), script);
        let lay = Layout::under(&d.join("home"));
        let err = install(&kit, &lay, &|_| {}, &|_| {}).unwrap_err();
        assert!(err.contains("Check that this computer is online"), "{err}");
        assert!(!is_current(&kit, &lay));
        std::fs::remove_dir_all(d).ok();
    }
}
