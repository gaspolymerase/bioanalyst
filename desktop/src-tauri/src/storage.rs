//! Network drives (NAS): which are mounted, mounting a saved share, and the lab's list of shares.
//!
//! The analysis server reads project folders where they are, so a project on a NAS can be read only while its share
//! is mounted. The shell keeps the lab's shares in settings.json, says which are mounted and where, mounts one when
//! asked, and at start mounts the shares marked "mount at start". The system asks for the password and keeps it in
//! its keychain (macOS `mount volume`, GNOME `gio mount`): this app never sees or stores a password, and an address
//! with a password in it is refused.

use serde::{Deserialize, Serialize};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

/// A share the lab saved: its address (smb://server/share, afp://…, nfs://…), a name to show, and whether the app
/// mounts it when it starts.
#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq)]
pub struct Share {
    pub url: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub label: Option<String>,
    #[serde(default)]
    pub auto: bool,
    /// where it was mounted last time: a project folder under it that is offline is offered "Mount" for this share
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub last_path: Option<String>,
}

/// A mounted network file system: where it is, what it mounts, and its kind (smb, nfs, afp, webdav, sshfs, …).
#[derive(Debug, Clone, Serialize, PartialEq)]
pub struct Volume {
    pub path: String,
    pub source: String,
    pub kind: String,
}

/// A saved share and, when it is mounted, the folder it is at.
#[derive(Debug, Clone, Serialize)]
pub struct ShareStatus {
    #[serde(flatten)]
    pub share: Share,
    pub mounted: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct StorageInfo {
    pub shares: Vec<ShareStatus>,
    /// network volumes mounted now, saved or not (the page offers to remember the others)
    pub volumes: Vec<Volume>,
    /// what mounting does on this system, for the page's help line
    pub how: &'static str,
}

/// A share's address, taken apart.
#[derive(Debug, Clone, PartialEq)]
pub struct ShareUrl {
    pub scheme: String,
    pub user: Option<String>,
    pub host: String,
    /// path segments, decoded; for SMB and AFP the first is the share's name
    pub path: Vec<String>,
}

impl ShareUrl {
    pub fn to_url(&self) -> String {
        let user = self
            .user
            .as_deref()
            .map(|u| format!("{u}@"))
            .unwrap_or_default();
        let path: Vec<String> = self.path.iter().map(|s| encode(s)).collect();
        format!("{}://{}{}/{}", self.scheme, user, self.host, path.join("/"))
    }
}

const SCHEMES: [&str; 3] = ["smb", "afp", "nfs"];

fn ok_host(h: &str) -> bool {
    !h.is_empty()
        && h.len() <= 253
        && !h.starts_with(['-', '.'])
        && h.chars()
            .all(|c| c.is_ascii_alphanumeric() || "-._".contains(c))
}

fn ok_user(u: &str) -> bool {
    !u.is_empty()
        && !u.starts_with('-')
        && u.chars()
            .all(|c| c.is_ascii_alphanumeric() || "-._".contains(c))
}

/// A path segment, decoded: letters of any script, digits, spaces and a few marks; never quotes, backslashes or
/// control characters (the address goes into an AppleScript string on macOS).
fn ok_segment(s: &str) -> bool {
    !s.is_empty()
        && s != "."
        && s != ".."
        && s.chars()
            .all(|c| c.is_alphanumeric() || " -_.~$+,()&#!@".contains(c))
}

fn decode(s: &str) -> Option<String> {
    let b = s.as_bytes();
    let mut out = Vec::with_capacity(b.len());
    let mut i = 0;
    while i < b.len() {
        if b[i] == b'%' {
            let hex = s.get(i + 1..i + 3)?;
            out.push(u8::from_str_radix(hex, 16).ok()?);
            i += 3;
        } else {
            out.push(b[i]);
            i += 1;
        }
    }
    String::from_utf8(out).ok()
}

fn encode(s: &str) -> String {
    let mut out = String::new();
    for c in s.chars() {
        if c.is_ascii_alphanumeric() || "-_.~$".contains(c) {
            out.push(c);
        } else {
            let mut buf = [0u8; 4];
            for b in c.encode_utf8(&mut buf).bytes() {
                out.push_str(&format!("%{b:02X}"));
            }
        }
    }
    out
}

/// Read an address the scientist typed: smb://[user@]server/share[/folder], afp://…, nfs://server/export, the
/// Windows form \\server\share, or cifs:// (taken as smb). A password in the address is refused.
pub fn parse(url: &str) -> Result<ShareUrl, String> {
    let url = url.trim();
    let (scheme, rest) = if let Some(unc) = url.strip_prefix("\\\\") {
        ("smb".to_string(), unc.replace('\\', "/"))
    } else {
        let (s, r) = url
            .split_once("://")
            .ok_or("Type the share's address, like smb://server/share")?;
        let s = s.to_ascii_lowercase();
        let s = if s == "cifs" { "smb".to_string() } else { s };
        if !SCHEMES.contains(&s.as_str()) {
            return Err(format!(
                "{s}:// is not a network share: use smb://, afp:// or nfs://"
            ));
        }
        (s, r.to_string())
    };
    let (auth_host, path) = rest.split_once('/').unwrap_or((rest.as_str(), ""));
    let (user, host) = match auth_host.rsplit_once('@') {
        Some((u, h)) => (Some(u), h),
        None => (None, auth_host),
    };
    if let Some(u) = user {
        if u.contains(':') {
            return Err("Leave the password out of the address: the system asks for it and keeps it in its keychain".into());
        }
        if !ok_user(u) {
            return Err(format!("{u:?} is not a user name"));
        }
    }
    if !ok_host(host) {
        return Err(format!("{host:?} is not a server name or address"));
    }
    let mut segs = Vec::new();
    for raw in path.split('/').filter(|s| !s.is_empty()) {
        let seg = decode(raw).ok_or_else(|| format!("{raw:?} is not a folder name"))?;
        if !ok_segment(&seg) {
            return Err(format!("{seg:?} is not a folder name this app can mount"));
        }
        segs.push(seg);
    }
    if segs.is_empty() {
        return Err("Add the share's name after the server, like smb://server/share".into());
    }
    Ok(ShareUrl {
        scheme,
        user: user.map(str::to_string),
        host: host.to_string(),
        path: segs,
    })
}

/// The kind of a network file system type, or None for a local one.
pub fn network_kind(fstype: &str) -> Option<&'static str> {
    let t = fstype.to_ascii_lowercase();
    Some(match t.as_str() {
        "smbfs" | "cifs" | "smb3" | "smb2" => "smb",
        "nfs" | "nfs4" => "nfs",
        "afpfs" => "afp",
        "webdav" | "davfs" | "fuse.davfs" => "webdav",
        "fuse.sshfs" | "macfuse.sshfs" => "sshfs",
        "fuse.rclone" => "rclone",
        _ => return None,
    })
}

/// /proc/mounts escapes spaces and a few other characters as \0NN.
fn unescape_octal(s: &str) -> String {
    let b = s.as_bytes();
    let mut out = Vec::with_capacity(b.len());
    let mut i = 0;
    while i < b.len() {
        if b[i] == b'\\'
            && i + 4 <= b.len()
            && b[i + 1..i + 4].iter().all(|c| (b'0'..=b'7').contains(c))
        {
            out.push(u8::from_str_radix(&s[i + 1..i + 4], 8).unwrap_or(b'?'));
            i += 4;
        } else {
            out.push(b[i]);
            i += 1;
        }
    }
    String::from_utf8_lossy(&out).into_owned()
}

/// Network mounts in Linux's /proc/mounts ("source mountpoint fstype options 0 0").
pub fn parse_proc_mounts(text: &str) -> Vec<Volume> {
    text.lines()
        .filter_map(|l| {
            let mut f = l.split_whitespace();
            let (src, mp, ty) = (f.next()?, f.next()?, f.next()?);
            let kind = network_kind(ty)?;
            Some(Volume {
                path: unescape_octal(mp),
                source: unescape_octal(src),
                kind: kind.into(),
            })
        })
        .collect()
}

/// Network mounts in the BSD `mount` output macOS prints:
/// "//user@server/share on /Volumes/share (smbfs, nodev, nosuid, mounted by user)".
#[cfg_attr(not(target_os = "macos"), allow(dead_code))]
pub fn parse_bsd_mount(text: &str) -> Vec<Volume> {
    text.lines()
        .filter_map(|l| {
            let (src, rest) = l.split_once(" on ")?;
            let open = rest.rfind(" (")?;
            let (mp, opts) = (&rest[..open], &rest[open + 2..]);
            let ty = opts.split([',', ')']).next()?.trim();
            let kind = network_kind(ty)?;
            Some(Volume {
                path: mp.to_string(),
                source: src.to_string(),
                kind: kind.into(),
            })
        })
        .collect()
}

/// GNOME mounts `gio mount smb://server/share` under /run/user/UID/gvfs/smb-share:server=…,share=…[,user=…].
pub fn parse_gvfs_name(name: &str) -> Option<(String, String, String)> {
    let (kind, args) = name.split_once(':')?;
    let kind = match kind {
        "smb-share" => "smb",
        "afp-volume" => "afp",
        "nfs" => "nfs",
        "dav" | "davs" => "webdav",
        "sftp" => "sshfs",
        _ => return None,
    };
    let mut server = None;
    let mut share = String::new();
    for kv in args.split(',') {
        match kv.split_once('=') {
            Some(("server" | "host", v)) => server = Some(v.to_string()),
            Some(("share" | "volume" | "prefix", v)) => {
                share = decode(&v.replace("%2F", "/")).unwrap_or_else(|| v.to_string());
            }
            _ => {}
        }
    }
    let share = share.trim_matches('/').to_string();
    Some((kind.to_string(), server?, share))
}

/// Network volumes mounted now.
pub fn list_volumes() -> Vec<Volume> {
    let mut vols = Vec::new();
    #[cfg(target_os = "linux")]
    {
        if let Ok(t) = std::fs::read_to_string("/proc/mounts") {
            vols.extend(parse_proc_mounts(&t));
        }
        let uid = unsafe { libc::getuid() };
        if let Ok(rd) = std::fs::read_dir(format!("/run/user/{uid}/gvfs")) {
            for e in rd.flatten() {
                let name = e.file_name().to_string_lossy().into_owned();
                if let Some((kind, server, share)) = parse_gvfs_name(&name) {
                    vols.push(Volume {
                        path: e.path().display().to_string(),
                        source: format!("//{server}/{share}"),
                        kind,
                    });
                }
            }
        }
    }
    #[cfg(target_os = "macos")]
    {
        if let Ok(o) = Command::new("/sbin/mount").output() {
            vols.extend(parse_bsd_mount(&String::from_utf8_lossy(&o.stdout)));
        }
    }
    vols
}

/// Where a share is mounted, if it is: the volume whose source names the same server and share, joined with the
/// folders the address names below the share.
pub fn mounted_at(share: &ShareUrl, vols: &[Volume]) -> Option<PathBuf> {
    let host = share.host.to_ascii_lowercase();
    for v in vols {
        let (vhost, vpath) = source_parts(&v.source);
        if vhost.to_ascii_lowercase() != host && !same_host(&vhost, &host) {
            continue;
        }
        let vsegs: Vec<String> = vpath
            .split('/')
            .filter(|s| !s.is_empty())
            .map(|s| decode(s).unwrap_or_else(|| s.to_string()).to_lowercase())
            .collect();
        let ssegs: Vec<String> = share.path.iter().map(|s| s.to_lowercase()).collect();
        if vsegs.is_empty() || vsegs.len() > ssegs.len() || ssegs[..vsegs.len()] != vsegs[..] {
            continue;
        }
        let mut p = PathBuf::from(&v.path);
        for s in &share.path[vsegs.len()..] {
            p.push(s);
        }
        return Some(p);
    }
    None
}

/// "nas" and "nas.local" are the same server on a lab network.
fn same_host(a: &str, b: &str) -> bool {
    let strip = |h: &str| h.trim_end_matches(".local").to_ascii_lowercase();
    strip(a) == strip(b)
}

/// (server, path) of a mount source: //user@server/share, user@server/share (afp), server:/export (nfs).
fn source_parts(src: &str) -> (String, String) {
    let s = src.trim_start_matches('/');
    if let Some((host, path)) = s.split_once(":/") {
        if !host.contains('/') {
            return (
                host.rsplit('@').next().unwrap_or(host).to_string(),
                path.to_string(),
            );
        }
    }
    let (auth_host, path) = s.split_once('/').unwrap_or((s, ""));
    let host = auth_host.rsplit('@').next().unwrap_or(auth_host);
    // afp sources can carry ";AUTH=…"
    let host = host.split(';').next().unwrap_or(host);
    (host.to_string(), path.to_string())
}

pub fn status(shares: &[Share], vols: &[Volume]) -> Vec<ShareStatus> {
    shares
        .iter()
        .map(|s| ShareStatus {
            share: s.clone(),
            mounted: parse(&s.url)
                .ok()
                .and_then(|u| mounted_at(&u, vols))
                .map(|p| p.display().to_string()),
        })
        .collect()
}

pub fn info(shares: &[Share]) -> StorageInfo {
    let vols = list_volumes();
    StorageInfo {
        shares: status(shares, &vols),
        volumes: vols,
        how: HOW,
    }
}

#[cfg(target_os = "macos")]
const HOW: &str =
    "macOS mounts the share and asks for the password once; it keeps it in the Keychain.";
#[cfg(target_os = "linux")]
const HOW: &str = "The share is mounted with gio, as the file manager does; a saved password comes from the keyring.";
#[cfg(target_os = "windows")]
const HOW: &str = "Windows opens \\\\server\\share directly; sign in once in File Explorer.";
#[cfg(not(any(target_os = "macos", target_os = "linux", target_os = "windows")))]
const HOW: &str = "Mount the share with the system's file manager.";

/// Run a command for at most `limit`; its error output when it fails.
fn run_for(mut cmd: Command, limit: Duration) -> Result<(), String> {
    let mut child = cmd
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| e.to_string())?;
    let t0 = Instant::now();
    loop {
        match child.try_wait() {
            Ok(Some(st)) => {
                if st.success() {
                    return Ok(());
                }
                let mut err = String::new();
                if let Some(mut e) = child.stderr.take() {
                    use std::io::Read;
                    let _ = e.read_to_string(&mut err);
                }
                let err = err.trim();
                return Err(if err.is_empty() {
                    format!("exit status {st}")
                } else {
                    err.to_string()
                });
            }
            Ok(None) if t0.elapsed() > limit => {
                let _ = child.kill();
                let _ = child.wait();
                return Err("the system did not answer in time".into());
            }
            Ok(None) => std::thread::sleep(Duration::from_millis(200)),
            Err(e) => return Err(e.to_string()),
        }
    }
}

/// Mount a share and wait until it shows: its folder. Blocks while the system asks for a password (up to three
/// minutes), so call it off the main thread.
pub fn mount(url: &str) -> Result<PathBuf, String> {
    let u = parse(url)?;
    if let Some(p) = mounted_at(&u, &list_volumes()) {
        return Ok(p);
    }
    let addr = u.to_url();
    #[cfg(target_os = "macos")]
    {
        // `addr` holds only the characters parse() lets through: no quote or backslash can end the string
        let mut cmd = Command::new("/usr/bin/osascript");
        cmd.args(["-e", &format!("mount volume \"{addr}\"")]);
        run_for(cmd, Duration::from_secs(180))?;
    }
    #[cfg(target_os = "linux")]
    {
        let mut cmd = Command::new("gio");
        cmd.args(["mount", "--", &addr]);
        run_for(cmd, Duration::from_secs(60)).map_err(|e| {
            format!(
                "{e}. Open {addr} once in the file manager to save the password, then try again."
            )
        })?;
    }
    #[cfg(target_os = "windows")]
    {
        let unc = format!("\\\\{}\\{}", u.host, u.path.join("\\"));
        if Path::new(&unc).is_dir() {
            return Ok(PathBuf::from(unc));
        }
        return Err(format!(
            "{unc} is not reachable: open it once in File Explorer to sign in"
        ));
    }
    let t0 = Instant::now();
    while t0.elapsed() < Duration::from_secs(8) {
        if let Some(p) = mounted_at(&u, &list_volumes()) {
            return Ok(p);
        }
        std::thread::sleep(Duration::from_millis(250));
    }
    #[allow(unreachable_code)]
    Err(format!("{addr} was mounted but its folder did not appear"))
}

/// At start, mount the saved shares marked "mount at start" that are not mounted (in the background: the system may
/// ask for a password). Errors go to the log.
pub fn mount_saved(shares: Vec<Share>, log: PathBuf) {
    let todo: Vec<Share> = shares.into_iter().filter(|s| s.auto).collect();
    if todo.is_empty() {
        return;
    }
    let _ = std::thread::Builder::new()
        .name("mount-shares".into())
        .spawn(move || {
            for s in todo {
                match mount(&s.url) {
                    Ok(p) => crate::backend::log_line(
                        &log,
                        &format!("[shell] mounted {} at {}", s.url, p.display()),
                    ),
                    Err(e) => crate::backend::log_line(
                        &log,
                        &format!("[shell] could not mount {}: {e}", s.url),
                    ),
                }
            }
        });
}

/// The saved share list with one added (or its label and "mount at start" changed if it is there).
pub fn with_share(
    mut shares: Vec<Share>,
    url: &str,
    label: Option<String>,
    auto: bool,
) -> Result<Vec<Share>, String> {
    let canon = parse(url)?.to_url();
    // server and share names are not case-sensitive on SMB and AFP
    let key = |u: &str| u.to_lowercase();
    let label = label
        .map(|l| l.trim().to_string())
        .filter(|l| !l.is_empty());
    match shares
        .iter_mut()
        .find(|s| parse(&s.url).map(|u| key(&u.to_url())).ok() == Some(key(&canon)))
    {
        Some(s) => {
            s.label = label.or(s.label.take());
            s.auto = auto;
        }
        None => shares.push(Share {
            url: canon,
            label,
            auto,
            last_path: None,
        }),
    }
    Ok(shares)
}

/// The saved share a folder lives on: the one last mounted at a folder above it, else (macOS, Linux mount points
/// named after the share) the one whose share name is the folder's volume name.
pub fn share_for<'a>(shares: &'a [Share], path: &Path) -> Option<&'a Share> {
    let by_last = shares
        .iter()
        .filter_map(|s| Some((s, s.last_path.as_deref()?)))
        .filter(|(_, lp)| path.starts_with(lp))
        .max_by_key(|(_, lp)| lp.len())
        .map(|(s, _)| s);
    if by_last.is_some() {
        return by_last;
    }
    let mut comps = path
        .components()
        .map(|c| c.as_os_str().to_string_lossy().to_lowercase());
    comps.next(); // the root
    let top = comps.next()?;
    if !["volumes", "mnt", "media"].contains(&top.as_str()) {
        return None;
    }
    let mut vol = comps.next()?;
    if top == "media" {
        // /media/USER/NAME
        vol = comps.next()?;
    }
    shares.iter().find(|s| {
        parse(&s.url)
            .ok()
            .and_then(|u| u.path.last().cloned())
            .is_some_and(|n| n.to_lowercase() == vol)
    })
}

/// Remember where a share was mounted.
pub fn remember_mount(shares: &mut [Share], url: &str, at: &Path) {
    if let Some(s) = shares.iter_mut().find(|s| s.url == url) {
        s.last_path = Some(at.display().to_string());
    }
}

/// True if `p` is the folder of a mounted network volume (or inside one): the interface may open only those.
pub fn is_on_volume(p: &Path, vols: &[Volume]) -> bool {
    vols.iter().any(|v| p.starts_with(&v.path))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_addresses() {
        let u = parse("smb://lab@nas.local/Lab%20Data/2024").unwrap();
        assert_eq!(u.scheme, "smb");
        assert_eq!(u.user.as_deref(), Some("lab"));
        assert_eq!(u.host, "nas.local");
        assert_eq!(u.path, vec!["Lab Data", "2024"]);
        assert_eq!(u.to_url(), "smb://lab@nas.local/Lab%20Data/2024");
        assert_eq!(
            parse("\\\\nas\\share\\sub").unwrap().to_url(),
            "smb://nas/share/sub"
        );
        assert_eq!(parse("CIFS://nas/x").unwrap().scheme, "smb");
    }

    #[test]
    fn refuses_bad_addresses() {
        assert!(parse("smb://me:secret@nas/share")
            .unwrap_err()
            .contains("password"));
        assert!(parse("http://nas/share").is_err());
        assert!(parse("smb://nas").is_err());
        assert!(parse("smb://-oProxy/share").is_err());
        assert!(parse("smb://nas/a%22b").is_err()); // a quote would end the AppleScript string
        assert!(parse("smb://nas/a\\b").is_err());
        assert!(parse("smb://nas/../etc").is_err());
    }

    #[test]
    fn reads_linux_mounts() {
        let t =
            "proc /proc proc rw 0 0\n//nas/Lab\\040Data /mnt/lab\\040data cifs rw,vers=3.0 0 0\n\
                 server:/export/home /mnt/home nfs4 rw 0 0\n/dev/sda1 / ext4 rw 0 0\n";
        let v = parse_proc_mounts(t);
        assert_eq!(v.len(), 2);
        assert_eq!(v[0].path, "/mnt/lab data");
        assert_eq!(v[0].source, "//nas/Lab Data");
        assert_eq!(v[1].kind, "nfs");
    }

    #[test]
    fn reads_macos_mounts() {
        let t = "/dev/disk3s1s1 on / (apfs, sealed, local, read-only, journaled)\n\
                 //lab@nas._smb._tcp.local/Lab%20Data on /Volumes/Lab Data (smbfs, nodev, nosuid, mounted by me)\n\
                 nas:/volume1/raw on /Volumes/raw (nfs, nodev, nosuid, mounted by me)\n";
        let v = parse_bsd_mount(t);
        assert_eq!(v.len(), 2);
        assert_eq!(v[0].path, "/Volumes/Lab Data");
        assert_eq!(v[0].kind, "smb");
        assert_eq!(v[1].source, "nas:/volume1/raw");
    }

    #[test]
    fn finds_where_a_share_is_mounted() {
        let vols = vec![
            Volume {
                path: "/Volumes/Lab Data".into(),
                source: "//lab@NAS.local/Lab%20Data".into(),
                kind: "smb".into(),
            },
            Volume {
                path: "/mnt/raw".into(),
                source: "nas:/volume1/raw".into(),
                kind: "nfs".into(),
            },
        ];
        let u = parse("smb://nas/lab%20data/2024/elisa").unwrap();
        assert_eq!(
            mounted_at(&u, &vols),
            Some(PathBuf::from("/Volumes/Lab Data/2024/elisa"))
        );
        let n = parse("nfs://nas/volume1/raw/x").unwrap();
        assert_eq!(mounted_at(&n, &vols), Some(PathBuf::from("/mnt/raw/x")));
        assert_eq!(
            mounted_at(&parse("smb://other/Lab%20Data").unwrap(), &vols),
            None
        );
        assert_eq!(mounted_at(&parse("smb://nas/Other").unwrap(), &vols), None);
    }

    #[test]
    fn reads_gvfs_names() {
        assert_eq!(
            parse_gvfs_name("smb-share:server=nas.local,share=lab data,user=me"),
            Some(("smb".into(), "nas.local".into(), "lab data".into()))
        );
        assert_eq!(parse_gvfs_name("trash:"), None);
    }

    #[test]
    fn finds_the_share_of_an_offline_folder() {
        let shares = vec![
            Share {
                url: "smb://nas/Lab%20Data".into(),
                last_path: Some("/Volumes/Lab Data".into()),
                ..Default::default()
            },
            Share {
                url: "smb://nas/raw".into(),
                ..Default::default()
            },
        ];
        let at = |p: &str| share_for(&shares, Path::new(p)).map(|s| s.url.as_str());
        assert_eq!(
            at("/Volumes/Lab Data/2024/ELISA"),
            Some("smb://nas/Lab%20Data")
        );
        assert_eq!(at("/Volumes/raw/x"), Some("smb://nas/raw"));
        assert_eq!(at("/media/me/RAW/x"), Some("smb://nas/raw"));
        assert_eq!(at("/Users/me/raw"), None);
        assert_eq!(at("/Volumes/Other/x"), None);
    }

    #[test]
    fn saving_a_share_twice_updates_it() {
        let s = with_share(vec![], "smb://nas/Lab%20Data", Some("Lab".into()), false).unwrap();
        let s = with_share(s, "smb://NAS/Lab Data", None, true).unwrap();
        // the host's case is kept as first typed; same server and share: one entry
        assert_eq!(s.len(), 1);
        assert_eq!(s[0].label.as_deref(), Some("Lab"));
        assert!(s[0].auto);
    }
}
