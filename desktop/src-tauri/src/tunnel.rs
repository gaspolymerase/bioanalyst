//! Compute servers over SSH: a lab GPU server's model port forwarded to this machine, kept up while the app runs.
//!
//! A server is a name, an SSH host (`user@gpu01` or an alias from ~/.ssh/config) and the port its model server
//! (vLLM, SGLang, Ollama) listens on there. Connecting runs `ssh -N -L 127.0.0.1:LOCAL:127.0.0.1:REMOTE host` with the
//! user's own SSH setup (keys, agent, config, jump hosts): this app keeps no password or key. One thread per tunnel
//! owns the ssh process: it reports "connected" once the local port answers, restarts ssh with backoff when the
//! connection drops (a laptop that slept, a flaky VPN), and gives up on errors a retry cannot fix (a refused key, an
//! unknown host). The analysis server then reaches the model at http://127.0.0.1:LOCAL/v1, a local address, so the
//! endpoint rules (no public addresses) hold. `probe` asks the server what it has: GPUs, CPUs, memory, Slurm, and
//! the models its server lists.

use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::io::{BufRead, BufReader};
use std::net::{SocketAddr, TcpStream};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use tauri::{AppHandle, Emitter};

#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq)]
pub struct Server {
    pub name: String,
    /// `user@host`, `host` or an alias from ~/.ssh/config
    pub host: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub ssh_port: Option<u16>,
    /// a key file; empty means ssh's own choice (agent, config, default keys)
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub identity: Option<String>,
    /// the model server's port on that machine (e.g. 8000 for vLLM)
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub remote_port: Option<u16>,
    /// the port on this machine; kept once the model endpoint points at it, so the address stays the same
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub local_port: Option<u16>,
    /// connect when the app starts
    #[serde(default)]
    pub auto: bool,
    /// the Python with BioAnalyst installed there, to run analyses on it (remote.rs); empty: ~/.bioanalyst/venv's,
    /// else python3 on the login PATH
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub python: Option<String>,
    /// the data folder there (its runs, uploads, knowledge base); empty: ~/.bioanalyst
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub data_home: Option<String>,
    /// shares both computers mount, each as (this computer's folder, the server's): their files are not uploaded
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub paths: Vec<PathMap>,
}

/// One folder seen from both computers: /Volumes/Lab here is /mnt/lab on the server.
#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq)]
pub struct PathMap {
    pub local: String,
    pub remote: String,
}

/// A path that goes into the server's shell script inside double quotes (remote.rs): plain characters only.
fn ok_remote_path(p: &str, absolute: bool) -> bool {
    let body = p.strip_prefix("~/").unwrap_or(p);
    !p.is_empty()
        && (!absolute || p.starts_with('/'))
        && (p.starts_with('/') || p.starts_with("~/"))
        && !body.split('/').any(|x| x == "..")
        && body
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || "/._-+ ".contains(c))
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum State {
    Off,
    Connecting,
    Connected,
    Retrying,
    Failed,
}

#[derive(Debug, Clone, Serialize)]
pub struct TunnelStatus {
    pub name: String,
    pub state: State,
    pub local_port: Option<u16>,
    /// the model endpoint through this tunnel
    pub url: Option<String>,
    pub error: Option<String>,
    pub restarts: u32,
}

impl TunnelStatus {
    fn off(name: &str) -> TunnelStatus {
        TunnelStatus {
            name: name.into(),
            state: State::Off,
            local_port: None,
            url: None,
            error: None,
            restarts: 0,
        }
    }
}

fn ok_host(h: &str) -> bool {
    let (user, host) = h
        .rsplit_once('@')
        .map(|(u, h)| (Some(u), h))
        .unwrap_or((None, h));
    let word = |s: &str| {
        !s.is_empty()
            && !s.starts_with('-')
            && s.chars()
                .all(|c| c.is_ascii_alphanumeric() || "-._".contains(c))
    };
    user.map_or(true, word) && word(host)
}

/// The server as typed, cleaned, or what is wrong with it.
pub fn validated(mut s: Server) -> Result<Server, String> {
    s.name = s.name.trim().to_string();
    s.host = s.host.trim().to_string();
    if s.name.is_empty() || s.name.chars().count() > 40 {
        return Err("Give the server a short name".into());
    }
    if !ok_host(&s.host) {
        return Err(format!(
            "{:?} is not an SSH host: use user@server or a name from ~/.ssh/config",
            s.host
        ));
    }
    s.identity = s
        .identity
        .map(|i| i.trim().to_string())
        .filter(|i| !i.is_empty());
    if s.identity.as_deref().is_some_and(|i| i.starts_with('-')) {
        return Err("The key file must be a path".into());
    }
    if matches!(s.ssh_port, Some(0))
        || matches!(s.remote_port, Some(0))
        || matches!(s.local_port, Some(0))
    {
        return Err("A port is a number from 1 to 65535".into());
    }
    let clean = |o: Option<String>| o.map(|x| x.trim().to_string()).filter(|x| !x.is_empty());
    s.python = clean(s.python);
    s.data_home = clean(s.data_home);
    for (what, v) in [
        ("The Python on the server", &s.python),
        ("The data folder on the server", &s.data_home),
    ] {
        if v.as_deref().is_some_and(|p| !ok_remote_path(p, false)) {
            return Err(format!("{what} must be a path like /opt/ba/bin/python or ~/ba (letters, digits, / . _ - +)"));
        }
    }
    s.paths
        .retain(|m| !m.local.trim().is_empty() || !m.remote.trim().is_empty());
    for m in &mut s.paths {
        m.local = m.local.trim().trim_end_matches('/').to_string();
        m.remote = m.remote.trim().trim_end_matches('/').to_string();
        if !std::path::Path::new(&m.local).is_absolute() || !ok_remote_path(&m.remote, true) {
            return Err(format!(
                "{} = {}: give both folders as full paths",
                m.local, m.remote
            ));
        }
    }
    Ok(s)
}

pub fn base_args(s: &Server) -> Vec<String> {
    let mut a: Vec<String> = [
        "-o",
        "BatchMode=yes", // never wait on a password prompt nobody can see
        "-o",
        "ConnectTimeout=10",
        "-o",
        "ServerAliveInterval=15",
        "-o",
        "ServerAliveCountMax=3",
        "-o",
        "StrictHostKeyChecking=accept-new",
    ]
    .iter()
    .map(|x| x.to_string())
    .collect();
    if let Some(p) = s.ssh_port {
        a.extend(["-p".into(), p.to_string()]);
    }
    if let Some(i) = &s.identity {
        a.extend([
            "-i".into(),
            crate::settings::expand(i).display().to_string(),
        ]);
    }
    a
}

/// ssh's arguments for the tunnel. The host comes last, after "--", so it can never be read as an option.
pub fn tunnel_args(s: &Server, local: u16) -> Vec<String> {
    let remote = s.remote_port.unwrap_or(8000);
    let mut a = vec![
        "-N".to_string(),
        "-T".to_string(),
        "-o".into(),
        "ExitOnForwardFailure=yes".into(),
    ];
    a.extend(base_args(s));
    a.extend([
        "-L".into(),
        format!("127.0.0.1:{local}:127.0.0.1:{remote}"),
        "--".into(),
        s.host.clone(),
    ]);
    a
}

/// Errors a retry cannot fix: stop and say so.
fn fatal(err: &str) -> bool {
    let e = err.to_ascii_lowercase();
    [
        "permission denied",
        "host key verification failed",
        "could not resolve hostname",
        "no such identity",
        "bad configuration option",
        "address already in use",
        "cannot listen to port",
    ]
    .iter()
    .any(|w| e.contains(w))
}

fn port_answers(port: u16) -> bool {
    TcpStream::connect_timeout(
        &SocketAddr::from(([127, 0, 0, 1], port)),
        Duration::from_millis(300),
    )
    .is_ok()
}

struct Entry {
    status: TunnelStatus,
    stop: Arc<AtomicBool>,
}

#[derive(Default)]
pub struct Tunnels {
    map: Mutex<HashMap<String, Entry>>,
}

const CRASH_WINDOW: Duration = Duration::from_secs(120);
const MAX_CRASHES: usize = 6;

impl Tunnels {
    fn lock(&self) -> std::sync::MutexGuard<'_, HashMap<String, Entry>> {
        self.map.lock().unwrap_or_else(|e| e.into_inner())
    }

    pub fn status(&self, name: &str) -> TunnelStatus {
        self.lock()
            .get(name)
            .map(|e| e.status.clone())
            .unwrap_or_else(|| TunnelStatus::off(name))
    }

    fn set(&self, app: &AppHandle, name: &str, f: impl FnOnce(&mut TunnelStatus)) {
        let st = {
            let mut m = self.lock();
            let Some(e) = m.get_mut(name) else { return };
            f(&mut e.status);
            e.status.clone()
        };
        let _ = app.emit("tunnel-state", st);
    }

    /// Start the tunnel (a no-op if it is up or coming up). The local port is the server's, or a free one.
    pub fn connect(
        self: &Arc<Self>,
        app: &AppHandle,
        server: Server,
    ) -> Result<TunnelStatus, String> {
        let server = validated(server)?;
        {
            let m = self.lock();
            if let Some(e) = m.get(&server.name) {
                if !matches!(e.status.state, State::Off | State::Failed) {
                    return Ok(e.status.clone());
                }
            }
        }
        let local = match server.local_port {
            Some(p) => p,
            None => crate::backend::free_port().map_err(|e| e.to_string())?,
        };
        if port_answers(local) {
            return Err(format!(
                "Port {local} on this computer is taken by another program"
            ));
        }
        let stop = Arc::new(AtomicBool::new(false));
        let status = TunnelStatus {
            name: server.name.clone(),
            state: State::Connecting,
            local_port: Some(local),
            url: server
                .remote_port
                .map(|_| format!("http://127.0.0.1:{local}/v1")),
            error: None,
            restarts: 0,
        };
        self.lock().insert(
            server.name.clone(),
            Entry {
                status: status.clone(),
                stop: Arc::clone(&stop),
            },
        );
        let _ = app.emit("tunnel-state", status.clone());
        let me = Arc::clone(self);
        let app = app.clone();
        std::thread::Builder::new()
            .name(format!("tunnel-{}", server.name))
            .spawn(move || me.supervise(&app, &server, local, &stop))
            .map_err(|e| e.to_string())?;
        Ok(status)
    }

    pub fn disconnect(&self, app: &AppHandle, name: &str) {
        if let Some(e) = self.lock().get(name) {
            e.stop.store(true, Ordering::SeqCst);
        }
        self.set(app, name, |s| {
            s.state = State::Off;
            s.error = None;
        });
    }

    pub fn shutdown(&self) {
        for e in self.lock().values() {
            e.stop.store(true, Ordering::SeqCst);
        }
    }

    fn supervise(&self, app: &AppHandle, server: &Server, local: u16, stop: &AtomicBool) {
        let mut crashes: Vec<Instant> = Vec::new();
        let mut backoff = Duration::from_secs(2);
        while !stop.load(Ordering::SeqCst) {
            let err = self.run_once(app, server, local, stop);
            if stop.load(Ordering::SeqCst) {
                break;
            }
            let now = Instant::now();
            crashes.retain(|t| now.duration_since(*t) < CRASH_WINDOW);
            crashes.push(now);
            if fatal(&err) || crashes.len() >= MAX_CRASHES {
                self.set(app, &server.name, |s| {
                    s.state = State::Failed;
                    s.error = Some(err);
                });
                return;
            }
            self.set(app, &server.name, |s| {
                s.state = State::Retrying;
                s.error = Some(err);
                s.restarts += 1;
            });
            let until = Instant::now() + backoff;
            while Instant::now() < until && !stop.load(Ordering::SeqCst) {
                std::thread::sleep(Duration::from_millis(200));
            }
            backoff = (backoff * 2).min(Duration::from_secs(30));
        }
    }

    /// One ssh process, from start to exit: its last error line.
    fn run_once(&self, app: &AppHandle, server: &Server, local: u16, stop: &AtomicBool) -> String {
        let mut child: Child = match Command::new("ssh")
            .args(tunnel_args(server, local))
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::piped())
            .spawn()
        {
            Ok(c) => c,
            Err(e) => return format!("ssh did not start: {e}"),
        };
        let last = Arc::new(Mutex::new(String::new()));
        if let Some(err) = child.stderr.take() {
            let last = Arc::clone(&last);
            let _ = std::thread::Builder::new()
                .name("tunnel-stderr".into())
                .spawn(move || {
                    for line in BufReader::new(err).lines().map_while(Result::ok) {
                        let line = line.trim().to_string();
                        if !line.is_empty() && !line.starts_with("Warning: Permanently added") {
                            *last.lock().unwrap_or_else(|e| e.into_inner()) = line;
                        }
                    }
                });
        }
        let mut up = false;
        loop {
            if stop.load(Ordering::SeqCst) {
                let _ = child.kill();
                let _ = child.wait();
                return String::new();
            }
            match child.try_wait() {
                Ok(Some(st)) => {
                    // give the reader a moment to take ssh's last words
                    std::thread::sleep(Duration::from_millis(100));
                    let e = last.lock().unwrap_or_else(|e| e.into_inner()).clone();
                    return if e.is_empty() {
                        format!("ssh ended ({st})")
                    } else {
                        e
                    };
                }
                Ok(None) => {}
                Err(e) => return e.to_string(),
            }
            if !up && port_answers(local) {
                up = true;
                self.set(app, &server.name, |s| {
                    s.state = State::Connected;
                    s.error = None;
                });
            }
            std::thread::sleep(Duration::from_millis(250));
        }
    }
}

#[derive(Debug, Clone, Default, Serialize, PartialEq)]
pub struct Gpu {
    pub name: String,
    pub memory_mb: u64,
    pub used_mb: u64,
    pub util: u32,
}

/// What a server has, from one SSH command.
#[derive(Debug, Clone, Default, Serialize, PartialEq)]
pub struct Probe {
    pub gpus: Vec<Gpu>,
    pub cpus: Option<u32>,
    pub memory_gb: Option<u32>,
    pub slurm: bool,
    /// the models the server at remote_port lists (OpenAI /v1/models), when it answers
    pub models: Vec<String>,
    pub model_server: bool,
    /// BioAnalyst's version there, and the Python that has it: analyses can run on this server
    pub bioanalyst: Option<String>,
    pub python: Option<String>,
}

const SEP: &str = "@@ba@@";

/// The command `probe` runs on the server: one POSIX script as `sh -c '…'` (whatever the login shell: tcsh is common
/// on clusters), with no single quote inside. Fixed text, a port number and the saved Python path (checked by
/// `validated`): nothing typed reaches the remote shell otherwise.
pub fn probe_script(s: &Server) -> String {
    let mut c = format!(
        "nvidia-smi --query-gpu=name,memory.total,memory.used,utilization.gpu --format=csv,noheader,nounits 2>/dev/null; \
         echo {SEP}; nproc 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null; \
         echo {SEP}; awk \"/MemTotal/ {{print int(\\$2/1048576)}}\" /proc/meminfo 2>/dev/null; \
         echo {SEP}; command -v sbatch >/dev/null 2>&1 && echo slurm; echo {SEP}"
    );
    if let Some(p) = s.remote_port {
        c.push_str(&format!(
            " ; curl -s -m 4 http://127.0.0.1:{p}/v1/models 2>/dev/null"
        ));
    }
    // BioAnalyst there, for running analyses on it (remote.rs): its version and the Python that has it
    c.push_str(&format!(
        " ; echo {SEP}; {}; if [ -n \"$PY\" ]; then \"$PY\" -c \"import benchanalyst; print(benchanalyst.__version__)\"; echo \"$PY\"; fi",
        crate::remote::find_python(s)
    ));
    c
}

pub fn probe_command(s: &Server) -> String {
    format!("sh -c '{}'", probe_script(s))
}

pub fn parse_probe(out: &str) -> Probe {
    let parts: Vec<&str> = out.split(SEP).collect();
    let part = |i: usize| parts.get(i).copied().unwrap_or("").trim();
    let gpus = part(0)
        .lines()
        .filter_map(|l| {
            let f: Vec<&str> = l.split(',').map(str::trim).collect();
            if f.len() < 4 {
                return None;
            }
            Some(Gpu {
                name: f[0].to_string(),
                memory_mb: f[1].parse().ok()?,
                used_mb: f[2].parse().unwrap_or(0),
                util: f[3].parse().unwrap_or(0),
            })
        })
        .collect();
    let models_json: Option<serde_json::Value> = serde_json::from_str(part(4)).ok();
    let models = models_json
        .as_ref()
        .and_then(|v| v.get("data"))
        .and_then(|d| d.as_array())
        .map(|a| {
            a.iter()
                .filter_map(|m| m.get("id")?.as_str().map(str::to_string))
                .collect()
        })
        .unwrap_or_default();
    Probe {
        gpus,
        cpus: part(1).lines().next().and_then(|l| l.trim().parse().ok()),
        memory_gb: part(2).lines().next().and_then(|l| l.trim().parse().ok()),
        slurm: part(3).contains("slurm"),
        models,
        model_server: models_json.is_some(),
        bioanalyst: part(5)
            .lines()
            .next()
            .map(|v| v.trim().to_string())
            .filter(|v| !v.is_empty()),
        python: part(5)
            .lines()
            .nth(1)
            .map(|v| v.trim().to_string())
            .filter(|v| !v.is_empty()),
    }
}

/// Ask the server what it has (blocks up to 25 s: call it off the main thread).
pub fn probe(server: &Server) -> Result<Probe, String> {
    let server = validated(server.clone())?;
    let mut args = base_args(&server);
    args.extend([
        "-T".into(),
        "--".into(),
        server.host.clone(),
        probe_command(&server),
    ]);
    let mut child = Command::new("ssh")
        .args(&args)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("ssh did not start: {e}"))?;
    let t0 = Instant::now();
    loop {
        match child.try_wait().map_err(|e| e.to_string())? {
            Some(_) => break,
            None if t0.elapsed() > Duration::from_secs(25) => {
                let _ = child.kill();
                let _ = child.wait();
                return Err(format!("{} did not answer in 25 s", server.host));
            }
            None => std::thread::sleep(Duration::from_millis(150)),
        }
    }
    let out = child.wait_with_output().map_err(|e| e.to_string())?;
    let stdout = String::from_utf8_lossy(&out.stdout);
    if !stdout.contains(SEP) {
        let err = String::from_utf8_lossy(&out.stderr);
        let line = err
            .lines()
            .rev()
            .find(|l| !l.trim().is_empty())
            .unwrap_or("no answer")
            .trim()
            .to_string();
        return Err(if line.to_ascii_lowercase().contains("permission denied") {
            format!(
                "{line}. Set up an SSH key for {} first (ssh-copy-id), then try again.",
                server.host
            )
        } else {
            line
        });
    }
    Ok(parse_probe(&stdout))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn srv() -> Server {
        Server {
            name: "gpu01".into(),
            host: "me@gpu01.lab".into(),
            remote_port: Some(8000),
            ..Default::default()
        }
    }

    #[test]
    fn tunnel_arguments() {
        let a = tunnel_args(
            &Server {
                ssh_port: Some(2222),
                ..srv()
            },
            41000,
        );
        let j = a.join(" ");
        assert!(j.starts_with("-N -T -o ExitOnForwardFailure=yes"));
        assert!(j.contains("BatchMode=yes"));
        assert!(j.contains("-p 2222"));
        assert!(j.ends_with("-L 127.0.0.1:41000:127.0.0.1:8000 -- me@gpu01.lab"));
    }

    #[test]
    fn hosts_cannot_be_options() {
        assert!(validated(Server {
            host: "-oProxyCommand=x".into(),
            ..srv()
        })
        .is_err());
        assert!(validated(Server {
            host: "me@-x".into(),
            ..srv()
        })
        .is_err());
        assert!(validated(Server {
            host: "a b".into(),
            ..srv()
        })
        .is_err());
        assert!(validated(Server {
            identity: Some("-i".into()),
            ..srv()
        })
        .is_err());
        assert!(validated(Server {
            name: " ".into(),
            ..srv()
        })
        .is_err());
        assert_eq!(
            validated(Server {
                host: " gpu ".into(),
                ..srv()
            })
            .unwrap()
            .host,
            "gpu"
        );
    }

    #[test]
    fn fatal_errors_stop_retrying() {
        assert!(fatal("me@gpu01: Permission denied (publickey)."));
        assert!(fatal(
            "ssh: Could not resolve hostname gpu01: nodename nor servname provided"
        ));
        assert!(!fatal("Connection reset by peer"));
        assert!(!fatal("client_loop: send disconnect: Broken pipe"));
    }

    #[test]
    fn reads_a_probe() {
        let out = format!(
            "NVIDIA A100-SXM4-80GB, 81920, 1024, 3\nNVIDIA A100-SXM4-80GB, 81920, 70000, 97\n{SEP}\n64\n{SEP}\n503\n{SEP}\nslurm\n{SEP}\n\
             {{\"object\":\"list\",\"data\":[{{\"id\":\"Qwen/Qwen3-32B\",\"object\":\"model\"}}]}}"
        );
        let p = parse_probe(&out);
        assert_eq!(p.gpus.len(), 2);
        assert_eq!(p.gpus[1].util, 97);
        assert_eq!(p.cpus, Some(64));
        assert_eq!(p.memory_gb, Some(503));
        assert!(p.slurm);
        assert_eq!(p.models, vec!["Qwen/Qwen3-32B"]);
        assert!(p.model_server);
        let none = parse_probe(&format!("{SEP}\n8\n{SEP}\n{SEP}\n{SEP}\n"));
        assert!(none.gpus.is_empty() && !none.slurm && !none.model_server);
    }

    #[test]
    fn the_probe_is_one_posix_script() {
        let with = probe_script(&srv());
        assert!(with.contains("curl -s -m 4 http://127.0.0.1:8000/v1/models 2>/dev/null"));
        assert!(!probe_script(&Server {
            remote_port: None,
            ..srv()
        })
        .contains("curl"));
        assert!(!with.contains('\''), "{with}"); // it travels as sh -c '…'
        let cmd = probe_command(&srv());
        assert!(
            cmd.starts_with("sh -c '") && cmd.ends_with('\'') && cmd.matches('\'').count() == 2
        );
    }

    #[test]
    fn the_probe_says_whether_bioanalyst_is_there() {
        let p = parse_probe(&format!(
            "{SEP}\n8\n{SEP}\n16\n{SEP}\n{SEP}\n{SEP}\n0.2.2\n/opt/ba/bin/python\n"
        ));
        assert_eq!(p.bioanalyst.as_deref(), Some("0.2.2"));
        assert_eq!(p.python.as_deref(), Some("/opt/ba/bin/python"));
        assert_eq!(
            parse_probe(&format!("{SEP}\n{SEP}\n{SEP}\n{SEP}\n{SEP}\n")).bioanalyst,
            None
        );
    }

    /// A real ssh against a real server: BA_SSH_TEST_HOST=user@host [BA_SSH_TEST_PORT, BA_SSH_TEST_KEY,
    /// BA_SSH_TEST_REMOTE (a port there that answers /v1/models)] cargo test -- --ignored live_
    #[test]
    #[ignore = "needs an SSH server (BA_SSH_TEST_HOST)"]
    fn live_tunnel_and_probe() {
        let env = |k: &str| std::env::var(k).ok().filter(|v| !v.is_empty());
        let server = Server {
            name: "live".into(),
            host: env("BA_SSH_TEST_HOST").expect("BA_SSH_TEST_HOST"),
            ssh_port: env("BA_SSH_TEST_PORT").and_then(|p| p.parse().ok()),
            identity: env("BA_SSH_TEST_KEY"),
            remote_port: Some(
                env("BA_SSH_TEST_REMOTE")
                    .and_then(|p| p.parse().ok())
                    .unwrap_or(8000),
            ),
            ..Default::default()
        };
        let p = probe(&server).expect("probe");
        assert!(p.cpus.unwrap_or(0) > 0, "{p:?}");
        assert!(p.model_server && !p.models.is_empty(), "{p:?}");

        let local = crate::backend::free_port().unwrap();
        let mut child = Command::new("ssh")
            .args(tunnel_args(&server, local))
            .spawn()
            .expect("ssh");
        let t0 = Instant::now();
        while !port_answers(local) {
            assert!(
                t0.elapsed() < Duration::from_secs(15),
                "the tunnel did not come up"
            );
            std::thread::sleep(Duration::from_millis(100));
        }
        let (code, body) =
            crate::backend::http_get(local, "/v1/models").expect("GET through the tunnel");
        child.kill().ok();
        child.wait().ok();
        assert_eq!(code, 200);
        assert!(body.contains(&p.models[0]), "{body}");
    }
}
