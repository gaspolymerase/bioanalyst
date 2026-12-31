//! Supervision of the Python analysis server (`benchanalyst web`).
//!
//! One supervisor thread owns the child's lifecycle: pick a free 127.0.0.1 port, start the server
//! from the project's virtual environment with its output appended to a log file, probe
//! /api/health until it answers, then sleep until something happens. A separate waiter thread
//! blocks in wait() on the child, so a crash is noticed at once (no polling), and the supervisor
//! restarts it with backoff; five crashes inside a minute stop the loop and the interface shows
//! the log's last line. On app exit the whole process group gets SIGTERM, then SIGKILL. The server
//! is also started with --parent-pid, so it exits by itself if this app is killed outright.

use crate::settings::{self, Settings};
use crate::setup::{self, Kit, Layout, Progress};
use serde::Serialize;
use std::fs::{File, OpenOptions};
use std::io::{Read, Seek, SeekFrom, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, ExitStatus, Stdio};
use std::sync::{Arc, Condvar, Mutex, MutexGuard};
use std::time::{Duration, Instant};
use tauri::{AppHandle, Emitter};

const HEALTH_TIMEOUT: Duration = Duration::from_secs(90);
const REMOTE_HEALTH_TIMEOUT: Duration = Duration::from_secs(180);
const STOP_GRACE: Duration = Duration::from_secs(4);
const CRASH_WINDOW: Duration = Duration::from_secs(60);
const MAX_CRASHES: usize = 5;
const LOG_ROTATE_BYTES: u64 = 8 * 1024 * 1024;
/// Origins of this app's webview (macOS/Linux, Windows), allowed to call the API.
const APP_ORIGINS: [&str; 2] = ["tauri://localhost", "http://tauri.localhost"];

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Status {
    /// first start of an installer build: downloading Python and the analysis tools (`setup.rs`)
    Installing,
    Starting,
    Ready,
    Restarting,
    Failed,
    Stopped,
}

/// What the interface needs to reach the server and to show its state.
#[derive(Debug, Clone, Serialize)]
pub struct BackendInfo {
    pub status: Status,
    pub url: Option<String>,
    pub token: String,
    pub pid: Option<u32>,
    pub error: Option<String>,
    pub venv: Option<String>,
    pub home: String,
    pub log_path: String,
    pub restarts: u32,
    /// while installing: the step and uv's latest line
    pub setup: Option<Progress>,
    /// an installer build (it sets up its own environment)
    pub managed: bool,
    /// the server analyses run on (Settings › Storage and servers), None on this computer (remote.rs)
    pub remote: Option<String>,
}

struct Inner {
    status: Status,
    port: Option<u16>,
    pid: Option<u32>,
    error: Option<String>,
    venv: Option<PathBuf>,
    home: PathBuf,
    settings: Settings,
    restarts: u32,
    /// Bumped for each child, so a late exit report from an old child is ignored.
    generation: u64,
    exited: Option<ExitStatus>,
    restart_requested: bool,
    shutting_down: bool,
    setup: Option<Progress>,
    remote: Option<String>,
    /// the remote server's stdin: it exits when this is dropped (remote.rs)
    lifeline: Option<std::process::ChildStdin>,
}

pub struct Supervisor {
    app: AppHandle,
    inner: Mutex<Inner>,
    cv: Condvar,
    token: String,
    log_path: PathBuf,
    on_home: Box<dyn Fn(&Path) + Send + Sync>,
    /// the installer's kit (None in a developer build)
    kit: Option<Kit>,
    layout: Layout,
}

impl Supervisor {
    /// `on_home` is called with the data folder before each start (the runs watcher follows it).
    pub fn new(
        app: AppHandle,
        settings: Settings,
        log_path: PathBuf,
        kit: Option<Kit>,
        on_home: impl Fn(&Path) + Send + Sync + 'static,
    ) -> Arc<Supervisor> {
        let home = settings::data_home(&settings);
        let layout = Layout::under(&settings::home_dir());
        Arc::new(Supervisor {
            app,
            inner: Mutex::new(Inner {
                status: Status::Starting,
                port: None,
                pid: None,
                error: None,
                venv: resolve_venv(&settings, kit.as_ref()),
                home,
                settings,
                restarts: 0,
                generation: 0,
                exited: None,
                restart_requested: false,
                shutting_down: false,
                setup: None,
                remote: None,
                lifeline: None,
            }),
            cv: Condvar::new(),
            token: random_token(),
            log_path,
            on_home: Box::new(on_home),
            kit,
            layout,
        })
    }

    fn lock(&self) -> MutexGuard<'_, Inner> {
        // a panic while holding the lock must not take the app down with it
        self.inner.lock().unwrap_or_else(|e| e.into_inner())
    }

    pub fn info(&self) -> BackendInfo {
        let g = self.lock();
        BackendInfo {
            status: g.status,
            url: match (g.status, g.port) {
                (Status::Ready, Some(p)) => Some(format!("http://127.0.0.1:{p}")),
                _ => None,
            },
            token: self.token.clone(),
            pid: g.pid,
            error: g.error.clone(),
            venv: g.venv.as_ref().map(|v| v.display().to_string()),
            home: g.home.display().to_string(),
            log_path: self.log_path.display().to_string(),
            restarts: g.restarts,
            setup: g.setup.clone(),
            managed: self.kit.is_some(),
            remote: g.remote.clone(),
        }
    }

    /// The server's local port and token while it answers, and whether it runs on another computer (remote.rs):
    /// what a command needs to send files to it or fetch them.
    pub fn endpoint(&self) -> Option<(u16, String, bool)> {
        let g = self.lock();
        match (g.status, g.port) {
            (Status::Ready, Some(p)) => Some((p, self.token.clone(), g.remote.is_some())),
            _ => None,
        }
    }

    pub fn is_remote(&self) -> bool {
        self.lock().remote.is_some()
    }

    pub fn home(&self) -> PathBuf {
        self.lock().home.clone()
    }

    pub fn log_path(&self) -> &Path {
        &self.log_path
    }

    pub fn settings(&self) -> Settings {
        self.lock().settings.clone()
    }

    /// New settings take effect at the next (re)start.
    pub fn set_settings(&self, s: Settings) {
        self.lock().settings = s;
    }

    fn set_status(&self, status: Status, error: Option<String>) {
        {
            let mut g = self.lock();
            g.status = status;
            g.error = error;
        }
        let _ = self.app.emit("backend-state", self.info());
    }

    /// Stop the current server (if any) and start again with the current settings.
    pub fn restart(&self) {
        let mut g = self.lock();
        g.restart_requested = true;
        g.restarts = 0;
        self.cv.notify_all();
    }

    pub fn start(self: &Arc<Self>) {
        let me = Arc::clone(self);
        std::thread::Builder::new()
            .name("backend-supervisor".into())
            .spawn(move || me.supervise())
            .expect("spawn the backend supervisor thread");
    }

    fn supervise(self: Arc<Self>) {
        let mut crashes: Vec<Instant> = Vec::new();
        loop {
            {
                let mut g = self.lock();
                if g.shutting_down {
                    break;
                }
                g.restart_requested = false;
                g.venv = resolve_venv(&g.settings, self.kit.as_ref());
                g.home = settings::data_home(&g.settings);
            }
            let home = self.home();
            (self.on_home)(&home);
            match self.run_once(&home) {
                Ended::Shutdown => break,
                Ended::Restart => {
                    crashes.clear();
                    continue;
                }
                Ended::Crashed(why) => {
                    let now = Instant::now();
                    crashes.retain(|t| now.duration_since(*t) < CRASH_WINDOW);
                    crashes.push(now);
                    let n = {
                        let mut g = self.lock();
                        g.restarts += 1;
                        g.restarts
                    };
                    if crashes.len() >= MAX_CRASHES {
                        self.set_status(
                            Status::Failed,
                            Some(format!(
                                "{why} ({} times in a minute; stopped retrying)",
                                crashes.len()
                            )),
                        );
                        if !self.wait_for_request(None) {
                            break;
                        }
                        crashes.clear();
                    } else {
                        self.set_status(Status::Restarting, Some(why));
                        let backoff = Duration::from_millis(500 * 2u64.pow(n.min(5)));
                        if !self.wait_for_request(Some(backoff)) {
                            break;
                        }
                    }
                }
                Ended::CannotStart(why) => {
                    self.set_status(Status::Failed, Some(why));
                    if !self.wait_for_request(None) {
                        break;
                    }
                }
            }
        }
        self.set_status(Status::Stopped, None);
    }

    /// Sleep until a restart is asked for or the timeout passes (true), or the app quits (false).
    fn wait_for_request(&self, timeout: Option<Duration>) -> bool {
        let deadline = timeout.map(|t| Instant::now() + t);
        let mut g = self.lock();
        loop {
            if g.shutting_down {
                return false;
            }
            if g.restart_requested {
                return true;
            }
            match deadline {
                Some(d) => {
                    let now = Instant::now();
                    if now >= d {
                        return true;
                    }
                    g = self
                        .cv
                        .wait_timeout(g, d - now)
                        .unwrap_or_else(|e| e.into_inner())
                        .0;
                }
                None => g = self.cv.wait(g).unwrap_or_else(|e| e.into_inner()),
            }
        }
    }

    fn run_once(self: &Arc<Self>, home: &Path) -> Ended {
        let (venv, s) = {
            let g = self.lock();
            (g.venv.clone(), g.settings.clone())
        };
        // analyses on a lab server: the same supervision, only the child is ssh (remote.rs)
        let engine = s.engine.as_ref().map(|n| {
            s.servers.iter().find(|x| &x.name == n).cloned().ok_or_else(|| n.clone())
        });
        self.lock().remote = engine.as_ref().map(|e| match e {
            Ok(x) => x.name.clone(),
            Err(n) => n.clone(),
        });
        match engine {
            Some(Ok(server)) => return self.run_child(home, &s, Launch::Remote(server)),
            Some(Err(n)) => {
                return Ended::CannotStart(format!(
                    "Analyses are set to run on {n:?}, which is no longer among the servers: choose where they run \
                     in Settings › Storage and servers"
                ))
            }
            None => {}
        }
        if let Err(why) = self.ensure_setup(&venv) {
            return Ended::CannotStart(why);
        }
        let venv = venv.or_else(|| self.kit.as_ref().map(|_| self.layout.venv.clone()));
        let Some(venv) = venv else {
            return Ended::CannotStart(
                "No Python environment with BioAnalyst found. Run `uv sync --frozen --all-extras` in the \
                 BioAnalyst folder (see the README), or set the environment's path in Settings."
                    .into(),
            );
        };
        self.run_child(home, &s, Launch::Local(venv))
    }

    /// Start the server (here, or on a lab server over SSH) and supervise it until it exits, a restart or quitting.
    fn run_child(self: &Arc<Self>, home: &Path, s: &Settings, launch: Launch) -> Ended {
        let port = match free_port() {
            Ok(p) => p,
            Err(e) => return Ended::CannotStart(format!("no free local port: {e}")),
        };
        let (spawned, what, health_timeout) = match &launch {
            Launch::Local(venv) => (self.spawn(venv, home, port, s), venv.display().to_string(), HEALTH_TIMEOUT),
            Launch::Remote(server) => {
                rotate_log(&self.log_path);
                log_line(&self.log_path, &format!("[shell] starting the analysis server on {} ({})", server.name, server.host));
                // a first start on a cluster's shared disk can be slow (Python imports from NFS/GPFS)
                let spawned = crate::remote::spawn_engine(server, port, &self.token, &self.log_path).map(|(c, life)| {
                    self.lock().lifeline = Some(life);
                    c
                });
                (spawned, server.host.clone(), REMOTE_HEALTH_TIMEOUT)
            }
        };
        let mut child = match spawned {
            Ok(c) => c,
            Err(e) => return Ended::CannotStart(format!("could not start {what}: {e}")),
        };
        let pid = child.id();
        let gen = {
            let mut g = self.lock();
            g.generation += 1;
            g.exited = None;
            g.pid = Some(pid);
            g.port = Some(port);
            g.generation
        };
        self.set_status(Status::Starting, None);
        log_line(&self.log_path, &format!("started pid {pid} on 127.0.0.1:{port} from {what}"));

        // the waiter: blocks in wait() and reports the exit (no polling of the child)
        let me = Arc::clone(self);
        std::thread::Builder::new()
            .name("backend-waiter".into())
            .spawn(move || {
                let status = child.wait();
                let mut g = me.lock();
                if g.generation == gen {
                    g.exited = Some(status.unwrap_or_else(|_| exit_status_unknown()));
                    g.pid = None;
                }
                me.cv.notify_all();
            })
            .expect("spawn the backend waiter thread");

        // readiness: probe /api/health until it answers (startup only)
        let t0 = Instant::now();
        let mut ready = false;
        while t0.elapsed() < health_timeout {
            {
                let g = self.lock();
                if g.shutting_down || g.restart_requested || g.exited.is_some() {
                    break;
                }
            }
            if health_ok(port) {
                ready = true;
                break;
            }
            std::thread::sleep(Duration::from_millis(200));
        }
        if ready {
            self.set_status(Status::Ready, None);
        }

        // wait for the child to exit, a restart, or the app to quit
        let mut g = self.lock();
        if !ready && g.exited.is_none() && !g.shutting_down && !g.restart_requested {
            drop(g);
            self.stop_child(pid);
            return Ended::Crashed(format!(
                "the server did not answer within {} s",
                health_timeout.as_secs()
            ));
        }
        while g.exited.is_none() && !g.shutting_down && !g.restart_requested {
            g = self.cv.wait(g).unwrap_or_else(|e| e.into_inner());
        }
        if let Some(st) = g.exited {
            if g.shutting_down {
                return Ended::Shutdown;
            }
            let restart = g.restart_requested;
            drop(g);
            if restart {
                return Ended::Restart;
            }
            let last = last_log_line(&self.log_path).unwrap_or_default();
            return Ended::Crashed(format!(
                "the analysis server exited ({st}){}",
                if last.is_empty() {
                    String::new()
                } else {
                    format!(": {last}")
                }
            ));
        }
        let shutting = g.shutting_down;
        drop(g);
        self.set_status(
            if shutting {
                Status::Stopped
            } else {
                Status::Restarting
            },
            None,
        );
        self.stop_child(pid);
        if shutting {
            Ended::Shutdown
        } else {
            Ended::Restart
        }
    }

    fn spawn(&self, venv: &Path, home: &Path, port: u16, s: &Settings) -> std::io::Result<Child> {
        rotate_log(&self.log_path);
        if let Some(dir) = self.log_path.parent() {
            std::fs::create_dir_all(dir)?;
        }
        let log = OpenOptions::new()
            .create(true)
            .append(true)
            .open(&self.log_path)?;
        let mut cmd = Command::new(settings::python_of(venv));
        cmd.args(["-m", "benchanalyst.cli", "web", "--port", &port.to_string()])
            .arg("--home")
            .arg(home)
            .args(["--parent-pid", &std::process::id().to_string()]);
        for o in APP_ORIGINS {
            cmd.args(["--cors-origin", o]);
        }
        if let Some(u) = &s.base_url {
            cmd.args(["--base-url", u]);
        }
        if let Some(m) = &s.model {
            cmd.args(["--model", m]);
        }
        // the fast file tool (scan, hash, verified copy): shipped beside this app, or built in the checkout
        if std::env::var_os("BIOANALYST_NATIVE").is_none() {
            if let Some(n) = native_tool() {
                cmd.env("BIOANALYST_NATIVE", n);
            }
        }
        cmd.env("BENCHANALYST_WEB_TOKEN", &self.token)
            .env("PYTHONUNBUFFERED", "1")
            .stdin(Stdio::null())
            .stdout(Stdio::from(log.try_clone()?))
            .stderr(Stdio::from(log));
        #[cfg(unix)]
        {
            use std::os::unix::process::CommandExt;
            // its own process group, so stopping it also stops anything it started
            cmd.process_group(0);
        }
        cmd.spawn()
    }

    /// SIGTERM to the server's process group, SIGKILL if it has not exited after the grace period.
    fn stop_child(&self, pid: u32) {
        // a server on a lab server exits when its stdin closes (remote.rs); then ssh is stopped like a local child
        drop(self.lock().lifeline.take());
        signal_group(pid, false);
        let deadline = Instant::now() + STOP_GRACE;
        let mut g = self.lock();
        while g.pid == Some(pid) {
            let now = Instant::now();
            if now >= deadline {
                drop(g);
                log_line(
                    &self.log_path,
                    &format!("pid {pid} did not stop in time; killing it"),
                );
                signal_group(pid, true);
                return;
            }
            g = self
                .cv
                .wait_timeout(g, deadline - now)
                .unwrap_or_else(|e| e.into_inner())
                .0;
        }
    }

    /// An installer build with no environment of the scientist's own: set up ~/.bioanalyst/venv from the kit when it
    /// is missing or was made from another version's kit. Err is the sentence the interface shows.
    fn ensure_setup(&self, own: &Option<PathBuf>) -> Result<(), String> {
        let Some(kit) = &self.kit else { return Ok(()) };
        if own.is_some() || setup::is_current(kit, &self.layout) {
            return Ok(());
        }
        let log_path = self.log_path.clone();
        let log = move |l: &str| log_line(&log_path, l);
        let show = |p: Progress| {
            {
                let mut g = self.lock();
                if g.shutting_down {
                    return;
                }
                g.status = Status::Installing;
                g.error = None;
                g.setup = Some(p);
            }
            let _ = self.app.emit("backend-state", self.info());
        };
        let res = setup::install(kit, &self.layout, &log, &show);
        self.lock().setup = None;
        res
    }

    /// Called when the app exits: stop the server and wait (briefly) until it is gone.
    pub fn shutdown(&self) {
        setup::stop_running();
        let pid = {
            let mut g = self.lock();
            g.shutting_down = true;
            self.cv.notify_all();
            g.pid
        };
        if let Some(pid) = pid {
            self.stop_child(pid);
            log_line(&self.log_path, &format!("stopped pid {pid} (app exit)"));
        }
    }
}

/// The scientist's or developer's own environment; in an installer build without one, None until the setup has made
/// ~/.bioanalyst/venv (`run_once` fills it in); in a developer build, also ~/.bioanalyst/venv as before.
/// ba-native: beside the executable (a Tauri sidecar lands there), else the checkout's release build.
pub fn native_tool() -> Option<PathBuf> {
    let name = if cfg!(windows) {
        "ba-native.exe"
    } else {
        "ba-native"
    };
    let mut cands = Vec::new();
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            cands.push(dir.join(name));
        }
    }
    // project/desktop/src-tauri -> project/native/target/release
    let manifest = Path::new(env!("CARGO_MANIFEST_DIR"));
    if let Some(project) = manifest.parent().and_then(Path::parent) {
        cands.push(
            project
                .join("native")
                .join("target")
                .join("release")
                .join(name),
        );
    }
    cands.into_iter().find(|p| p.is_file())
}

fn resolve_venv(s: &Settings, kit: Option<&Kit>) -> Option<PathBuf> {
    match kit {
        Some(_) => settings::find_own_venv(s, false),
        None => settings::find_venv(s),
    }
}

enum Launch {
    Local(PathBuf),
    Remote(crate::tunnel::Server),
}

enum Ended {
    Shutdown,
    Restart,
    Crashed(String),
    CannotStart(String),
}

fn signal_group(pid: u32, kill: bool) {
    #[cfg(unix)]
    unsafe {
        // the child leads its own group (process_group(0)), so its pgid is its pid
        libc::killpg(
            pid as libc::pid_t,
            if kill { libc::SIGKILL } else { libc::SIGTERM },
        );
    }
    #[cfg(not(unix))]
    {
        let _ = kill;
        let _ = Command::new("taskkill")
            .args(["/PID", &pid.to_string(), "/T", "/F"])
            .status();
    }
}

fn exit_status_unknown() -> ExitStatus {
    #[cfg(unix)]
    {
        use std::os::unix::process::ExitStatusExt;
        ExitStatus::from_raw(1 << 8)
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::ExitStatusExt;
        ExitStatus::from_raw(1)
    }
}

pub fn free_port() -> std::io::Result<u16> {
    let l = TcpListener::bind(("127.0.0.1", 0))?;
    Ok(l.local_addr()?.port())
}

/// GET /api/health over a plain socket (no HTTP client needed for one local request).
pub fn health_ok(port: u16) -> bool {
    http_get(port, "/api/health")
        .map(|(code, body)| code == 200 && body.contains("\"app\":\"benchanalyst\""))
        .unwrap_or(false)
}

pub fn http_get(port: u16, path: &str) -> std::io::Result<(u16, String)> {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    let mut s = TcpStream::connect_timeout(&addr, Duration::from_millis(500))?;
    s.set_read_timeout(Some(Duration::from_secs(3)))?;
    s.set_write_timeout(Some(Duration::from_secs(3)))?;
    write!(
        s,
        "GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n"
    )?;
    let mut buf = String::new();
    s.read_to_string(&mut buf)?;
    let code = buf
        .split_whitespace()
        .nth(1)
        .and_then(|c| c.parse().ok())
        .unwrap_or(0);
    let body = buf
        .split_once("\r\n\r\n")
        .map(|x| x.1.to_string())
        .unwrap_or_default();
    Ok((code, body))
}

fn random_token() -> String {
    let mut bytes = [0u8; 16];
    let ok = File::open("/dev/urandom")
        .and_then(|mut f| f.read_exact(&mut bytes))
        .is_ok();
    if !ok {
        // no /dev/urandom (Windows): hash the clock and pid with the std's randomly seeded hasher
        use std::hash::{BuildHasher, Hasher};
        for chunk in bytes.chunks_mut(8) {
            let mut h = std::collections::hash_map::RandomState::new().build_hasher();
            h.write_u128(
                std::time::SystemTime::now()
                    .duration_since(std::time::UNIX_EPOCH)
                    .map(|d| d.as_nanos())
                    .unwrap_or(0),
            );
            h.write_u32(std::process::id());
            chunk.copy_from_slice(&h.finish().to_le_bytes()[..chunk.len()]);
        }
    }
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

fn rotate_log(path: &Path) {
    if std::fs::metadata(path)
        .map(|m| m.len() > LOG_ROTATE_BYTES)
        .unwrap_or(false)
    {
        let _ = std::fs::rename(path, path.with_extension("log.1"));
    }
}

pub fn log_line(path: &Path, msg: &str) {
    if let Some(dir) = path.parent() {
        let _ = std::fs::create_dir_all(dir);
    }
    if let Ok(mut f) = OpenOptions::new().create(true).append(true).open(path) {
        let secs = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_secs())
            .unwrap_or(0);
        let _ = writeln!(f, "[desktop {secs}] {msg}");
    }
}

/// The last `max` bytes of the log, as text.
pub fn tail(path: &Path, max: u64) -> std::io::Result<String> {
    let mut f = File::open(path)?;
    let len = f.metadata()?.len();
    f.seek(SeekFrom::Start(len.saturating_sub(max)))?;
    let mut buf = Vec::new();
    f.read_to_end(&mut buf)?;
    let s = String::from_utf8_lossy(&buf).into_owned();
    // drop a partial first line
    Ok(if len > max {
        s.split_once('\n').map(|x| x.1.to_string()).unwrap_or(s)
    } else {
        s
    })
}

fn last_log_line(path: &Path) -> Option<String> {
    let t = tail(path, 4096).ok()?;
    t.lines()
        .rev()
        .find(|l| !l.trim().is_empty() && !l.starts_with("[desktop"))
        .map(|l| l.chars().take(300).collect())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn token_is_32_hex() {
        let t = random_token();
        assert_eq!(t.len(), 32);
        assert!(t.chars().all(|c| c.is_ascii_hexdigit()));
        assert_ne!(t, random_token());
    }

    #[test]
    fn free_port_is_bindable() {
        let p = free_port().unwrap();
        assert!(p > 0);
        TcpListener::bind(("127.0.0.1", p)).unwrap();
    }

    #[test]
    fn http_get_reads_status_and_body() {
        let l = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let port = l.local_addr().unwrap().port();
        let h = std::thread::spawn(move || {
            let (mut s, _) = l.accept().unwrap();
            let mut req = Vec::new();
            let mut buf = [0u8; 256];
            while !req.ends_with(b"\r\n\r\n") {
                let n = s.read(&mut buf).unwrap();
                req.extend_from_slice(&buf[..n]);
            }
            s.write_all(b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\n\r\n{\"ok\":true,\"app\":\"benchanalyst\"}")
                .unwrap();
            s.shutdown(std::net::Shutdown::Write).unwrap();
        });
        assert!(health_ok(port));
        h.join().unwrap();
    }

    #[test]
    fn tail_and_last_line() {
        let dir = std::env::temp_dir().join(format!("ba-log-{}", std::process::id()));
        let p = dir.join("backend.log");
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(
            &p,
            "one\ntwo\nModuleNotFoundError: No module named 'benchanalyst'\n",
        )
        .unwrap();
        log_line(&p, "started");
        assert_eq!(
            last_log_line(&p).unwrap(),
            "ModuleNotFoundError: No module named 'benchanalyst'"
        );
        assert!(tail(&p, 40).unwrap().contains("started"));
        assert!(!tail(&p, 40).unwrap().contains("one"));
        std::fs::remove_dir_all(dir).ok();
    }
}
