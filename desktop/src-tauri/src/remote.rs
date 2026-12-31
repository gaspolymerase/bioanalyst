//! The analysis server on a lab server or an HPC login node, reached over SSH (Settings › Storage and servers, "Run
//! analyses here").
//!
//! The supervisor (backend.rs) starts it the way it starts the local one, only the child is `ssh`: it runs
//! `benchanalyst web --uds SOCKET` there and forwards a free local port to that socket, so the interface talks to
//! http://127.0.0.1:PORT as always. A Unix socket in a folder only the user can open (0700), not a port: on a shared
//! login node any user can reach a port on 127.0.0.1, and GET requests carry no token. The token goes over ssh's
//! stdin, never on a command line `ps` shows. When ssh ends (the app quits, the laptop sleeps, the network drops) the
//! server exits with it (`--parent-pid`), and the supervisor starts it again as it restarts a crashed local server.
//!
//! The server cannot read this computer's files. A file on a share both machines mount is passed by its path on the
//! server (`map_path`, from the folder pairs saved with the server); any other file is uploaded (`upload`). An
//! analysis comes back as one zip (`download`). Both go through the same tunnel, as plain HTTP/1.0 on a socket.

use crate::tunnel::{self, PathMap, Server};
use serde::Serialize;
use std::fs::File;
use std::io::{self, BufRead, BufReader, Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::time::{Duration, Instant};

/// The Python on the server: the one saved with it, else ~/.bioanalyst/venv's, else python3 on the login PATH; the
/// first that can import benchanalyst. A shell fragment that sets $PY (empty when none can).
pub(crate) fn find_python(s: &Server) -> String {
    let own = s.python.as_deref().map(shell_path).unwrap_or_default();
    format!(
        "PY=; for c in {own} \"$HOME/.bioanalyst/venv/bin/python\" \"$(command -v python3)\"; do \
         if [ -n \"$c\" ] && [ -x \"$c\" ] && \"$c\" -c \"import benchanalyst\" 2>/dev/null; then PY=\"$c\"; break; fi; done"
    )
}

/// A path saved with a server, for a double-quoted shell word: ~/ becomes $HOME/. tunnel::validated allows only
/// characters that need no quoting inside double quotes.
fn shell_path(p: &str) -> String {
    match p.strip_prefix("~/") {
        Some(rest) => format!("\"$HOME/{rest}\""),
        None if p == "~" => "\"$HOME\"".into(),
        None => format!("\"{p}\""),
    }
}

/// Where the server's socket goes: in a folder of the user's home that only they can open.
pub fn socket_path(remote_home: &str, token: &str) -> String {
    format!(
        "{remote_home}/.bioanalyst/run/web-{}.sock",
        &token[..token.len().min(8)]
    )
}

/// The POSIX shell script ssh runs there: read the token from stdin, make the socket's folder private, find the
/// Python, then become the server. No single quote in it (it is passed as sh -c '…', whatever the login shell).
pub fn engine_script(s: &Server, sock: &str) -> String {
    let home = s
        .data_home
        .as_deref()
        .map(shell_path)
        .unwrap_or_else(|| "\"$HOME/.bioanalyst\"".into());
    let model = s
        .remote_port
        .map(|p| format!(" --base-url http://127.0.0.1:{p}/v1"))
        .unwrap_or_default();
    let dir = sock.rsplit_once('/').map(|x| x.0).unwrap_or(".");
    format!(
        "umask 077; IFS= read -r T || exit 3; export BENCHANALYST_WEB_TOKEN=\"$T\"; \
         mkdir -p \"{dir}\" && chmod 700 \"{dir}\" || exit 4; {find}; \
         if [ -z \"$PY\" ]; then echo \"BioAnalyst is not installed on $(hostname): no Python there can import benchanalyst\" >&2; exit 5; fi; \
         echo \"[remote] $(hostname): $PY\" >&2; \
         exec \"$PY\" -m benchanalyst.cli web --uds \"{sock}\" --home {home}{model} --exit-on-eof --parent-pid $PPID",
        find = find_python(s)
    )
}

/// ssh's arguments: forward 127.0.0.1:local to the socket, run the script. The host comes after "--".
pub fn engine_args(s: &Server, local: u16, sock: &str) -> Vec<String> {
    let mut a = vec![
        "-T".to_string(),
        "-o".into(),
        "ExitOnForwardFailure=yes".into(),
    ];
    a.extend(tunnel::base_args(s));
    a.extend([
        "-L".into(),
        format!("127.0.0.1:{local}:{sock}"),
        "--".into(),
        s.host.clone(),
        format!("sh -c '{}'", engine_script(s, sock)),
    ]);
    a
}

/// The user's home folder on the server ($HOME there), asked once per start: the socket's path must be absolute.
pub fn remote_home(s: &Server) -> Result<String, String> {
    let mut args = tunnel::base_args(s);
    args.extend([
        "-T".into(),
        "--".into(),
        s.host.clone(),
        "printf %s \"$HOME\"".into(),
    ]);
    let out = run_limited(Command::new("ssh").args(&args), Duration::from_secs(25))?;
    let home = out.trim().to_string();
    let ok = home.starts_with('/')
        && home.len() < 80   // a Unix socket's path has room for about 100 bytes
        && home.chars().all(|c| c.is_ascii_alphanumeric() || "/._-+".contains(c));
    if ok {
        Ok(home)
    } else {
        Err(format!(
            "the server's home folder {home:?} cannot hold the app's socket"
        ))
    }
}

fn run_limited(cmd: &mut Command, limit: Duration) -> Result<String, String> {
    let mut child = cmd
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("ssh did not start: {e}"))?;
    let t0 = Instant::now();
    while child.try_wait().map_err(|e| e.to_string())?.is_none() {
        if t0.elapsed() > limit {
            let _ = child.kill();
            let _ = child.wait();
            return Err(format!("no answer in {} s", limit.as_secs()));
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    let out = child.wait_with_output().map_err(|e| e.to_string())?;
    if out.status.success() {
        Ok(String::from_utf8_lossy(&out.stdout).into_owned())
    } else {
        let err = String::from_utf8_lossy(&out.stderr);
        Err(err
            .lines()
            .rev()
            .find(|l| !l.trim().is_empty())
            .unwrap_or("ssh failed")
            .trim()
            .to_string())
    }
}

/// Start the server there (the supervisor's child). Its output goes to the app's log, as the local server's does.
/// The returned stdin is the server's lifeline: it exits when this end is closed (dropped), or ssh ends.
pub fn spawn_engine(
    s: &Server,
    local: u16,
    token: &str,
    log: &Path,
) -> io::Result<(Child, ChildStdin)> {
    let home = remote_home(s).map_err(io::Error::other)?;
    let sock = socket_path(&home, token);
    let log_out = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(log)?;
    let mut cmd = Command::new("ssh");
    cmd.args(engine_args(s, local, &sock))
        .stdin(Stdio::piped())
        .stdout(Stdio::from(log_out.try_clone()?))
        .stderr(Stdio::from(log_out));
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        cmd.process_group(0);
    }
    let mut child = cmd.spawn()?;
    let mut stdin = child
        .stdin
        .take()
        .ok_or_else(|| io::Error::other("no stdin for ssh"))?;
    // the token, then nothing until the end: the script reads one line, the server waits for the end
    stdin.write_all(format!("{token}\n").as_bytes())?;
    stdin.flush()?;
    Ok((child, stdin))
}

/// A path on this computer as the server sees it: under a saved folder pair (the longest that fits), or None.
pub fn map_path(pairs: &[PathMap], local: &str) -> Option<String> {
    let p = Path::new(local);
    pairs
        .iter()
        .filter(|m| p.starts_with(&m.local))
        .max_by_key(|m| m.local.len())
        .map(|m| {
            let rest = p.strip_prefix(&m.local).unwrap_or(Path::new(""));
            let mut out = m.remote.trim_end_matches('/').to_string();
            for c in rest.components() {
                out.push('/');
                out.push_str(&c.as_os_str().to_string_lossy());
            }
            out
        })
}

// ------------------------------------------------------------------ HTTP through the tunnel

const TOKEN_HEADER: &str = "X-BenchAnalyst-Token";

fn connect(port: u16) -> io::Result<TcpStream> {
    let s = TcpStream::connect_timeout(
        &SocketAddr::from(([127, 0, 0, 1], port)),
        Duration::from_secs(5),
    )?;
    s.set_read_timeout(Some(Duration::from_secs(600)))?;
    s.set_write_timeout(Some(Duration::from_secs(600)))?;
    Ok(s)
}

/// Read an HTTP/1.0 response's status line and headers; the body is what is left in the reader.
fn read_head(r: &mut BufReader<TcpStream>) -> io::Result<(u16, Option<u64>)> {
    let mut line = String::new();
    r.read_line(&mut line)?;
    let code = line
        .split_whitespace()
        .nth(1)
        .and_then(|c| c.parse().ok())
        .unwrap_or(0);
    let mut len = None;
    loop {
        line.clear();
        if r.read_line(&mut line)? == 0 || line == "\r\n" || line == "\n" {
            break;
        }
        if let Some((k, v)) = line.split_once(':') {
            if k.eq_ignore_ascii_case("content-length") {
                len = v.trim().parse().ok();
            }
        }
    }
    Ok((code, len))
}

fn error_of(code: u16, body: &str) -> io::Error {
    let detail = serde_json::from_str::<serde_json::Value>(body)
        .ok()
        .and_then(|v| v.get("detail").and_then(|d| d.as_str()).map(str::to_string))
        .unwrap_or_else(|| body.chars().take(200).collect());
    io::Error::other(format!("the server answered {code}: {detail}"))
}

/// One request with a body read from `body` (len bytes); the response's JSON.
fn request(
    port: u16,
    token: &str,
    method: &str,
    path: &str,
    body: &mut dyn Read,
    len: u64,
) -> io::Result<serde_json::Value> {
    let mut s = connect(port)?;
    write!(
        s,
        "{method} {path} HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n{TOKEN_HEADER}: {token}\r\n\
         Content-Type: application/octet-stream\r\nContent-Length: {len}\r\n\r\n"
    )?;
    let sent = io::copy(&mut body.take(len), &mut s)?;
    if sent != len {
        return Err(io::Error::other("the file changed size while it was sent"));
    }
    let mut r = BufReader::new(s);
    let (code, _) = read_head(&mut r)?;
    let mut text = String::new();
    r.read_to_string(&mut text)?;
    if code != 200 {
        return Err(error_of(code, &text));
    }
    serde_json::from_str(&text).map_err(io::Error::other)
}

/// Percent-encode a query value or a path (slashes kept).
pub fn q(s: &str) -> String {
    let mut out = String::new();
    for b in s.bytes() {
        if b.is_ascii_alphanumeric() || b"-_.~/".contains(&b) {
            out.push(b as char);
        } else {
            out.push_str(&format!("%{b:02X}"));
        }
    }
    out
}

#[derive(Debug, Clone, Serialize)]
pub struct Progress {
    pub done: u64,
    pub total: u64,
    pub file: String,
}

/// Files under a dropped or chosen path, with their path relative to its parent (the folder's own name first, as
/// the server keeps it); hidden files and folders left out, as everywhere else in the app.
pub fn files_of(p: &Path) -> io::Result<Vec<(PathBuf, String, u64)>> {
    let base = p.parent().unwrap_or(Path::new(""));
    let mut out = Vec::new();
    let mut stack = vec![p.to_path_buf()];
    while let Some(x) = stack.pop() {
        let md = std::fs::metadata(&x)?;
        if md.is_dir() {
            let mut entries: Vec<_> = std::fs::read_dir(&x)?.filter_map(Result::ok).collect();
            entries.sort_by_key(|e| std::cmp::Reverse(e.file_name()));
            for e in entries {
                if !e.file_name().to_string_lossy().starts_with('.') {
                    stack.push(e.path());
                }
            }
        } else if md.is_file() {
            let rel = x
                .strip_prefix(base)
                .unwrap_or(&x)
                .to_string_lossy()
                .replace('\\', "/");
            out.push((x, rel, md.len()));
        }
    }
    Ok(out)
}

/// Send files and folders to the server (a new folder in its uploads): each one's path there, in order.
pub fn upload(
    port: u16,
    token: &str,
    paths: &[String],
    mut progress: impl FnMut(Progress),
) -> Result<Vec<String>, String> {
    let e = |x: io::Error| x.to_string();
    let mut all = Vec::new();
    let mut tops = Vec::new();
    for p in paths {
        let p = PathBuf::from(p);
        let name = p
            .file_name()
            .map(|n| n.to_string_lossy().into_owned())
            .ok_or("not a file or folder")?;
        all.extend(files_of(&p).map_err(e)?);
        tops.push(name);
    }
    let total: u64 = all.iter().map(|x| x.2).sum();
    let up = request(port, token, "POST", "/api/uploads", &mut io::empty(), 0).map_err(e)?;
    let (id, dir) = match (up["id"].as_str(), up["path"].as_str()) {
        (Some(i), Some(d)) => (i.to_string(), d.trim_end_matches('/').to_string()),
        _ => return Err("the server did not make an upload folder".into()),
    };
    let mut done = 0;
    for (local, rel, len) in &all {
        progress(Progress {
            done,
            total,
            file: rel.clone(),
        });
        let mut f = File::open(local).map_err(e)?;
        request(
            port,
            token,
            "PUT",
            &format!("/api/uploads/{id}?rel={}", q(rel)),
            &mut f,
            *len,
        )
        .map_err(|x| format!("{rel}: {x}"))?;
        done += len;
    }
    progress(Progress {
        done,
        total,
        file: String::new(),
    });
    Ok(tops.into_iter().map(|t| format!("{dir}/{t}")).collect())
}

/// GET a file from the server into `dest` (written beside it first, then renamed): its size.
pub fn download(port: u16, path: &str, dest: &Path) -> Result<u64, String> {
    let e = |x: io::Error| x.to_string();
    let mut s = connect(port).map_err(e)?;
    write!(s, "GET {path} HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n\r\n").map_err(e)?;
    let mut r = BufReader::new(s);
    let (code, len) = read_head(&mut r).map_err(e)?;
    if code != 200 {
        let mut text = String::new();
        let _ = r.read_to_string(&mut text);
        return Err(error_of(code, &text).to_string());
    }
    let tmp = dest.with_extension("part");
    let n = io::copy(&mut r, &mut File::create(&tmp).map_err(e)?).map_err(e)?;
    if len.is_some_and(|l| l != n) {
        let _ = std::fs::remove_file(&tmp);
        return Err("the download was cut off".into());
    }
    std::fs::rename(&tmp, dest).map_err(e)?;
    Ok(n)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn srv() -> Server {
        Server {
            name: "hpc".into(),
            host: "me@login.hpc.edu".into(),
            remote_port: Some(8000),
            python: Some("~/envs/ba/bin/python".into()),
            ..Default::default()
        }
    }

    #[test]
    fn the_script_has_no_single_quote_and_hides_the_token() {
        let sock = socket_path("/home/me", "0123456789abcdef");
        assert_eq!(sock, "/home/me/.bioanalyst/run/web-01234567.sock");
        let s = engine_script(&srv(), &sock);
        assert!(!s.contains('\''), "{s}");
        assert!(s.contains("IFS= read -r T"));
        assert!(!s.contains("0123456789abcdef")); // the token is read from stdin
        assert!(s.contains("\"$HOME/envs/ba/bin/python\""));
        assert!(s.contains("--uds \"/home/me/.bioanalyst/run/web-01234567.sock\""));
        assert!(s.contains("--base-url http://127.0.0.1:8000/v1"));
        assert!(s.contains("chmod 700 \"/home/me/.bioanalyst/run\""));
    }

    #[test]
    fn the_script_is_one_single_quoted_word() {
        let a = engine_args(&srv(), 41000, "/home/me/.bioanalyst/run/web-x.sock");
        let cmd = a.last().unwrap();
        assert!(cmd.starts_with("sh -c '") && cmd.ends_with('\''));
        assert_eq!(cmd.matches('\'').count(), 2, "{cmd}");
        assert!(a.contains(&"127.0.0.1:41000:/home/me/.bioanalyst/run/web-x.sock".to_string()));
        let host_at = a.iter().position(|x| x == "me@login.hpc.edu").unwrap();
        assert_eq!(a[host_at - 1], "--");
    }

    #[test]
    fn paths_on_a_shared_folder_are_translated() {
        let pairs = vec![
            PathMap {
                local: "/Volumes/Lab".into(),
                remote: "/mnt/lab".into(),
            },
            PathMap {
                local: "/Volumes/Lab/scratch".into(),
                remote: "/scratch/me".into(),
            },
        ];
        assert_eq!(
            map_path(&pairs, "/Volumes/Lab/2024/plate.csv").as_deref(),
            Some("/mnt/lab/2024/plate.csv")
        );
        assert_eq!(
            map_path(&pairs, "/Volumes/Lab/scratch/x").as_deref(),
            Some("/scratch/me/x")
        );
        assert_eq!(
            map_path(&pairs, "/Volumes/Lab").as_deref(),
            Some("/mnt/lab")
        );
        assert_eq!(map_path(&pairs, "/Volumes/Labels/x"), None); // a prefix of the name is not the folder
        assert_eq!(map_path(&pairs, "/Users/me/x.csv"), None);
    }

    #[test]
    fn a_folder_keeps_its_own_name_and_layout() {
        let d = std::env::temp_dir().join(format!("ba-remote-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(d.join("exp/sub")).unwrap();
        std::fs::write(d.join("exp/a.csv"), "1").unwrap();
        std::fs::write(d.join("exp/sub/b.csv"), "22").unwrap();
        std::fs::write(d.join("exp/.DS_Store"), "x").unwrap();
        let mut f: Vec<_> = files_of(&d.join("exp"))
            .unwrap()
            .into_iter()
            .map(|(_, r, n)| (r, n))
            .collect();
        f.sort();
        assert_eq!(
            f,
            vec![
                ("exp/a.csv".to_string(), 1),
                ("exp/sub/b.csv".to_string(), 2)
            ]
        );
        std::fs::remove_dir_all(&d).ok();
    }

    #[test]
    fn query_values_are_encoded() {
        assert_eq!(q("plate 1/raw&x.csv"), "plate%201/raw%26x.csv");
    }

    /// The whole round over a real ssh: BA_SSH_TEST_HOST=user@host [BA_SSH_TEST_PORT, BA_SSH_TEST_KEY,
    /// BA_SSH_TEST_PYTHON: a Python there with benchanalyst] cargo test -- --ignored live_engine
    #[test]
    #[ignore = "needs an SSH server with BioAnalyst installed (BA_SSH_TEST_HOST)"]
    fn live_engine_starts_takes_files_and_stops_with_ssh() {
        let env = |k: &str| std::env::var(k).ok().filter(|v| !v.is_empty());
        let data = std::env::temp_dir().join(format!("ba-engine-{}", std::process::id()));
        let server = Server {
            name: "live".into(),
            host: env("BA_SSH_TEST_HOST").expect("BA_SSH_TEST_HOST"),
            ssh_port: env("BA_SSH_TEST_PORT").and_then(|p| p.parse().ok()),
            identity: env("BA_SSH_TEST_KEY"),
            python: env("BA_SSH_TEST_PYTHON"),
            data_home: Some(data.join("home").display().to_string()),
            ..Default::default()
        };
        let token = "0123456789abcdef0123456789abcdef";
        let log = data.join("engine.log");
        std::fs::create_dir_all(&data).unwrap();
        let port = crate::backend::free_port().unwrap();
        let (mut child, lifeline) = spawn_engine(&server, port, token, &log).expect("ssh");
        let t0 = Instant::now();
        while !crate::backend::health_ok(port) {
            assert!(
                child.try_wait().unwrap().is_none(),
                "ssh ended: {}",
                std::fs::read_to_string(&log).unwrap_or_default()
            );
            assert!(
                t0.elapsed() < Duration::from_secs(120),
                "no answer: {}",
                std::fs::read_to_string(&log).unwrap_or_default()
            );
            std::thread::sleep(Duration::from_millis(200));
        }
        // a change without the token is refused; the upload carries it
        assert!(request(port, "wrong", "POST", "/api/uploads", &mut io::empty(), 0).is_err());
        let src = data.join("plate run");
        std::fs::create_dir_all(src.join("sub")).unwrap();
        std::fs::write(src.join("a.csv"), "Well,OD\nA1,0.1\n").unwrap();
        std::fs::write(src.join("sub/b.csv"), "x").unwrap();
        let mut seen = 0;
        let got = upload(port, token, &[src.display().to_string()], |_| seen += 1).expect("upload");
        assert_eq!(got.len(), 1);
        assert!(got[0].ends_with("/plate run"), "{got:?}");
        assert_eq!(
            std::fs::read_to_string(Path::new(&got[0]).join("sub/b.csv")).unwrap(),
            "x"
        ); // same machine here
        assert!(seen >= 3);
        // the socket is private, and goes with ssh
        let home = remote_home(&server).unwrap();
        let sock = socket_path(&home, token);
        assert!(Path::new(&sock).exists());
        drop(lifeline); // as the app does on stop; ssh stays, the server goes
        let t1 = Instant::now();
        while Path::new(&sock).exists() {
            assert!(
                t1.elapsed() < Duration::from_secs(20),
                "the server did not exit when its stdin closed"
            );
            std::thread::sleep(Duration::from_millis(200));
        }
        child.wait().unwrap();
        // and when ssh itself is killed (the laptop sleeps, the network drops): start again, kill ssh
        let (mut child, _lifeline) = spawn_engine(&server, port, token, &log).expect("ssh");
        let t0 = Instant::now();
        while !crate::backend::health_ok(port) {
            assert!(
                t0.elapsed() < Duration::from_secs(120),
                "no answer the second time"
            );
            std::thread::sleep(Duration::from_millis(200));
        }
        child.kill().unwrap();
        child.wait().unwrap();
        let t1 = Instant::now();
        while Path::new(&sock).exists() {
            assert!(
                t1.elapsed() < Duration::from_secs(20),
                "the server outlived ssh"
            );
            std::thread::sleep(Duration::from_millis(200));
        }
        std::fs::remove_dir_all(&data).ok();
    }
}
