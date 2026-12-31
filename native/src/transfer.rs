//! Copying and moving the scientist's files into place, and undoing it.
//!
//! Rules, because these are raw data that may exist nowhere else:
//! - never overwrite: a destination that exists is reported and left alone;
//! - a copy is hashed while it is read, flushed to disk, read back and compared before it counts;
//! - a move is a rename on the same volume (no overwrite), else a verified copy and only then the source removed;
//! - every finished op is appended to the journal at once (and synced), so a crash still leaves a usable journal;
//! - if the volume disappears mid-batch (share unmounted, disk pulled) the batch stops: the rest is not_started.

use crate::hash::{hash_file, Algo, Hasher, BUF};
use crate::volume_gone;
use serde::{Deserialize, Serialize};
use std::fs::{self, File, OpenOptions};
use std::io::{self, BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Mode {
    Copy,
    Move,
}

fn default_mode() -> Mode {
    Mode::Copy
}

#[derive(Clone, Debug, Deserialize)]
pub struct Op {
    pub src: String,
    pub dst: String,
    #[serde(default = "default_mode")]
    pub mode: Mode,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Plan {
    pub ops: Vec<Op>,
    /// The folder every dst must be inside, and that must exist before each op: without it, a share that was
    /// unmounted would leave an empty mount point, and the copy would quietly land on the local disk.
    #[serde(default)]
    pub dst_root: Option<String>,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct OpResult {
    pub src: String,
    pub dst: String,
    pub mode: Mode,
    /// copy: copied | moved | exists | failed | not_started
    /// undo: removed | restored | missing | changed | src_exists | skipped | failed
    pub status: String,
    pub size: Option<u64>,
    /// None for a move done by rename: nothing was read, the size was checked instead.
    pub hash: Option<String>,
    pub algo: Option<String>,
    /// Folders this op created (outermost first); undo removes them again when they are empty.
    #[serde(default)]
    pub made_dirs: Vec<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
}

impl OpResult {
    fn new(op: &Op, status: &str) -> OpResult {
        OpResult {
            src: op.src.clone(),
            dst: op.dst.clone(),
            mode: op.mode,
            status: status.into(),
            size: None,
            hash: None,
            algo: None,
            made_dirs: Vec::new(),
            error: None,
        }
    }
}

#[derive(Clone, Debug, Serialize, PartialEq)]
pub struct Report {
    pub ops: Vec<OpResult>,
    pub ok: bool,
}

#[derive(Clone, Copy, Debug, Serialize)]
pub struct Progress {
    pub progress: u64,
    pub total: u64,
    pub op: usize,
}

/// Why an op stopped: Fatal also stops the batch.
enum Stop {
    Failed(String),
    Fatal(String),
}

fn classify(what: &str, e: io::Error, dst_side: bool) -> Stop {
    let msg = format!("{what}: {e}");
    if volume_gone(&e, dst_side) {
        Stop::Fatal(msg)
    } else {
        Stop::Failed(msg)
    }
}

fn exists(p: &Path) -> bool {
    fs::symlink_metadata(p).is_ok()
}

/// Create dst's missing parent folders one by one, recording which ones this op made.
fn make_parents(dst: &Path, made: &mut Vec<String>) -> Result<(), Stop> {
    let Some(parent) = dst.parent() else { return Ok(()) };
    let mut missing: Vec<&Path> = Vec::new();
    let mut p = parent;
    while !p.as_os_str().is_empty() && !exists(p) {
        missing.push(p);
        match p.parent() {
            Some(q) => p = q,
            None => break,
        }
    }
    for d in missing.into_iter().rev() {
        match fs::create_dir(d) {
            Ok(()) => made.push(d.to_string_lossy().into_owned()),
            Err(e) if e.kind() == io::ErrorKind::AlreadyExists => {}
            Err(e) => return Err(classify("cannot create the folder", e, true)),
        }
    }
    Ok(())
}

/// rename that refuses to replace an existing dst. Err(Unsupported-ish) means: try another way (copy).
pub fn rename_noreplace(src: &Path, dst: &Path) -> io::Result<()> {
    #[cfg(any(target_os = "linux", target_os = "android"))]
    {
        use std::ffi::CString;
        use std::os::unix::ffi::OsStrExt;
        let s = CString::new(src.as_os_str().as_bytes())?;
        let d = CString::new(dst.as_os_str().as_bytes())?;
        let r =
            unsafe { libc::renameat2(libc::AT_FDCWD, s.as_ptr(), libc::AT_FDCWD, d.as_ptr(), libc::RENAME_NOREPLACE) };
        if r == 0 {
            return Ok(());
        }
        let e = io::Error::last_os_error();
        match e.raw_os_error() {
            Some(libc::EINVAL) | Some(libc::ENOSYS) | Some(libc::EOPNOTSUPP) => {} // the file system lacks the flag
            _ => return Err(e),
        }
    }
    #[cfg(target_os = "macos")]
    {
        use std::ffi::CString;
        use std::os::unix::ffi::OsStrExt;
        let s = CString::new(src.as_os_str().as_bytes())?;
        let d = CString::new(dst.as_os_str().as_bytes())?;
        let r = unsafe { libc::renamex_np(s.as_ptr(), d.as_ptr(), libc::RENAME_EXCL) };
        if r == 0 {
            return Ok(());
        }
        let e = io::Error::last_os_error();
        match e.raw_os_error() {
            Some(libc::EINVAL) | Some(libc::ENOTSUP) => {}
            _ => return Err(e),
        }
    }
    // a hard link is an atomic no-overwrite rename in two steps
    fs::hard_link(src, dst)?;
    if let Err(e) = fs::remove_file(src) {
        let _ = fs::remove_file(dst);
        return Err(e);
    }
    Ok(())
}

/// True when a failed rename should fall back to copy + delete (another volume, or no rename/link support).
fn rename_unsupported(e: &io::Error) -> bool {
    #[cfg(unix)]
    {
        let codes =
            [libc::EXDEV, libc::EPERM, libc::ENOTSUP, libc::EOPNOTSUPP, libc::EINVAL, libc::EMLINK, libc::ENOSYS];
        e.raw_os_error().is_some_and(|c| codes.contains(&c))
    }
    #[cfg(not(unix))]
    {
        // ERROR_NOT_SAME_DEVICE, ERROR_NOT_SUPPORTED, ERROR_INVALID_FUNCTION, ERROR_ACCESS_DENIED
        matches!(e.raw_os_error(), Some(17) | Some(50) | Some(1) | Some(5))
    }
}

/// Copy src to a new file dst, hashing on the way, then read dst back and compare. Removes dst on any failure.
fn copy_verified(
    src: &Path,
    dst: &Path,
    algo: Algo,
    mut on_bytes: impl FnMut(u64),
) -> Result<Option<(u64, String)>, Stop> {
    let mut input = File::open(src).map_err(|e| classify("cannot open the source", e, false))?;
    let src_meta = input.metadata().map_err(|e| classify("cannot read the source", e, false))?;
    let mut out = match OpenOptions::new().write(true).create_new(true).open(dst) {
        Ok(f) => f,
        Err(e) if e.kind() == io::ErrorKind::AlreadyExists => return Ok(None),
        Err(e) => return Err(classify("cannot create the destination", e, true)),
    };
    let result = (|| -> Result<(u64, String), Stop> {
        let mut h = Hasher::new(algo);
        let mut buf = vec![0u8; BUF];
        let mut n = 0u64;
        loop {
            let k = match input.read(&mut buf) {
                Ok(0) => break,
                Ok(k) => k,
                Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
                Err(e) => return Err(classify("cannot read the source", e, false)),
            };
            h.update(&buf[..k]);
            out.write_all(&buf[..k]).map_err(|e| classify("cannot write the destination", e, true))?;
            n += k as u64;
            on_bytes(k as u64);
        }
        let _ = out.set_permissions(src_meta.permissions());
        if let Ok(t) = src_meta.modified() {
            let mut times = fs::FileTimes::new().set_modified(t);
            if let Ok(a) = src_meta.accessed() {
                times = times.set_accessed(a);
            }
            let _ = out.set_times(times); // some shares refuse times; the data still counts
        }
        out.sync_all().map_err(|e| classify("cannot flush the destination", e, true))?;
        let want = h.finalize_hex();
        let (m, got) = hash_file(dst, algo).map_err(|e| classify("cannot read back the destination", e, true))?;
        if m != n || got != want {
            return Err(Stop::Failed("the copy read back differs from the source".into()));
        }
        Ok((n, want))
    })();
    drop(out);
    match result {
        Ok(r) => Ok(Some(r)),
        Err(e) => {
            let _ = fs::remove_file(dst);
            Err(e)
        }
    }
}

fn inside(root: &Path, p: &Path) -> bool {
    p.starts_with(root) && !p.components().any(|c| matches!(c, std::path::Component::ParentDir))
}

fn do_op(op: &Op, dst_root: Option<&Path>, algo: Algo, on_bytes: &mut dyn FnMut(u64)) -> (OpResult, bool /* fatal */) {
    let mut r = OpResult::new(op, "failed");
    let src = PathBuf::from(&op.src);
    let dst = PathBuf::from(&op.dst);
    let fail = |mut r: OpResult, s: Stop| -> (OpResult, bool) {
        let fatal = matches!(s, Stop::Fatal(_));
        r.status = "failed".into();
        r.error = Some(match s {
            Stop::Failed(m) | Stop::Fatal(m) => m,
        });
        (r, fatal)
    };
    if let Some(root) = dst_root {
        if !root.is_dir() {
            return fail(r, Stop::Fatal(format!("the destination folder is not reachable: {}", root.display())));
        }
        if !inside(root, &dst) {
            return fail(r, Stop::Failed("the destination is outside the destination folder".into()));
        }
    }
    let meta = match fs::metadata(&src) {
        Ok(m) => m,
        Err(e) => return fail(r, classify("cannot read the source", e, false)),
    };
    if !meta.is_file() {
        return fail(r, Stop::Failed("the source is not a file".into()));
    }
    if exists(&dst) {
        r.status = "exists".into();
        return (r, false);
    }
    if let Err(s) = make_parents(&dst, &mut r.made_dirs) {
        return fail(r, s);
    }
    if op.mode == Mode::Move {
        match rename_noreplace(&src, &dst) {
            Ok(()) => {
                // nothing was read: the size says the right file arrived
                let size = fs::metadata(&dst).map(|m| m.len()).unwrap_or(u64::MAX);
                if size != meta.len() {
                    let _ = rename_noreplace(&dst, &src);
                    return fail(r, Stop::Failed("the moved file has a different size; moved back".into()));
                }
                r.status = "moved".into();
                r.size = Some(size);
                on_bytes(size);
                return (r, false);
            }
            Err(e) if e.kind() == io::ErrorKind::AlreadyExists => {
                r.status = "exists".into();
                return (r, false);
            }
            Err(e) if rename_unsupported(&e) => {} // another volume: copy, verify, then remove the source
            Err(e) => return fail(r, classify("cannot move", e, true)),
        }
    }
    match copy_verified(&src, &dst, algo, on_bytes) {
        Ok(None) => {
            r.status = "exists".into();
            (r, false)
        }
        Ok(Some((size, hash))) => {
            r.size = Some(size);
            r.hash = Some(hash);
            r.algo = Some(algo.name().into());
            r.status = "copied".into();
            if op.mode == Mode::Move {
                match fs::remove_file(&src) {
                    // the verified copy stays; undo treats it as a copy
                    Err(e) => r.error = Some(format!("copied, but the source could not be removed: {e}")),
                    Ok(()) => r.status = "moved".into(),
                }
            }
            (r, false)
        }
        Err(s) => fail(r, s),
    }
}

struct Journal(Option<File>);

impl Journal {
    fn open(path: Option<&Path>) -> io::Result<Journal> {
        Ok(Journal(match path {
            Some(p) => {
                if let Some(d) = p.parent() {
                    if !d.as_os_str().is_empty() {
                        fs::create_dir_all(d)?;
                    }
                }
                Some(OpenOptions::new().create(true).append(true).open(p)?)
            }
            None => None,
        }))
    }

    fn write(&mut self, r: &OpResult) -> io::Result<()> {
        if let Some(f) = &mut self.0 {
            let mut line = serde_json::to_vec(r).map_err(io::Error::other)?;
            line.push(b'\n');
            f.write_all(&line)?;
            f.sync_data()?;
        }
        Ok(())
    }
}

/// Run a plan, op by op, appending each finished op to the journal. progress gets cumulative bytes.
pub fn run_plan(plan: &Plan, journal: Option<&Path>, progress: &mut dyn FnMut(Progress)) -> io::Result<Report> {
    let mut j = Journal::open(journal)?;
    let total: u64 = plan.ops.iter().map(|o| fs::metadata(&o.src).map(|m| m.len()).unwrap_or(0)).sum();
    let dst_root = plan.dst_root.as_deref().map(Path::new);
    let mut done = 0u64;
    let mut out = Vec::with_capacity(plan.ops.len());
    let mut stopped = false;
    for (i, op) in plan.ops.iter().enumerate() {
        if stopped {
            out.push(OpResult::new(op, "not_started"));
            continue;
        }
        progress(Progress { progress: done, total, op: i });
        let mut last = done;
        let mut on_bytes = |k: u64| {
            done += k;
            if done - last >= 8 << 20 {
                last = done;
                progress(Progress { progress: done, total, op: i });
            }
        };
        let (r, fatal) = do_op(op, dst_root, Algo::Blake3, &mut on_bytes);
        j.write(&r)?;
        out.push(r);
        stopped = fatal;
    }
    progress(Progress { progress: done, total, op: plan.ops.len() });
    let ok = out.iter().all(|r| matches!(r.status.as_str(), "copied" | "moved" | "exists") && r.error.is_none());
    Ok(Report { ops: out, ok })
}

/// The journal's ops; a torn last line (a crash while writing it) is ignored.
pub fn read_journal(path: &Path) -> io::Result<Vec<OpResult>> {
    let f = File::open(path)?;
    let mut out = Vec::new();
    for line in BufReader::new(f).lines() {
        let line = line?;
        if line.trim().is_empty() {
            continue;
        }
        if let Ok(r) = serde_json::from_str::<OpResult>(&line) {
            out.push(r);
        }
    }
    Ok(out)
}

fn undo_one(e: &OpResult) -> OpResult {
    let mut r = e.clone();
    r.error = None;
    let src = Path::new(&e.src);
    let dst = Path::new(&e.dst);
    let status = |r: &mut OpResult, s: &str| r.status = s.into();
    match e.status.as_str() {
        "copied" => {
            if !exists(dst) {
                status(&mut r, "missing");
            } else {
                let algo = e.algo.as_deref().and_then(Algo::parse);
                match (algo, &e.hash) {
                    (Some(a), Some(h)) => match hash_file(dst, a) {
                        Ok((_, got)) if &got == h => match fs::remove_file(dst) {
                            Ok(()) => status(&mut r, "removed"),
                            Err(x) => {
                                status(&mut r, "failed");
                                r.error = Some(x.to_string());
                            }
                        },
                        Ok(_) => status(&mut r, "changed"), // edited since: it is the scientist's file now
                        Err(x) => {
                            status(&mut r, "failed");
                            r.error = Some(x.to_string());
                        }
                    },
                    _ => {
                        status(&mut r, "failed");
                        r.error = Some(format!("cannot verify a {:?} hash", e.algo));
                    }
                }
            }
        }
        "moved" => {
            if !exists(dst) {
                status(&mut r, "missing");
            } else if exists(src) {
                status(&mut r, "src_exists");
            } else {
                if let Some(p) = src.parent() {
                    let _ = fs::create_dir_all(p);
                }
                match rename_noreplace(dst, src) {
                    Ok(()) => status(&mut r, "restored"),
                    Err(x) if x.kind() == io::ErrorKind::AlreadyExists => status(&mut r, "src_exists"),
                    Err(x) if rename_unsupported(&x) => match copy_verified(dst, src, Algo::Blake3, |_| {}) {
                        Ok(Some(_)) => match fs::remove_file(dst) {
                            Ok(()) => status(&mut r, "restored"),
                            Err(y) => {
                                status(&mut r, "failed");
                                r.error = Some(format!("restored a copy, but could not remove {}: {y}", e.dst));
                            }
                        },
                        Ok(None) => status(&mut r, "src_exists"),
                        Err(Stop::Failed(m)) | Err(Stop::Fatal(m)) => {
                            status(&mut r, "failed");
                            r.error = Some(m);
                        }
                    },
                    Err(x) => {
                        status(&mut r, "failed");
                        r.error = Some(x.to_string());
                    }
                }
            }
        }
        _ => status(&mut r, "skipped"),
    }
    for d in e.made_dirs.iter().rev() {
        let _ = fs::remove_dir(d); // only succeeds when empty, which is the point
    }
    r
}

/// Reverse a journal, last op first.
pub fn undo(journal: &Path) -> io::Result<Report> {
    let ops: Vec<OpResult> = read_journal(journal)?.iter().rev().map(undo_one).collect();
    let ok = !ops.iter().any(|r| matches!(r.status.as_str(), "changed" | "src_exists" | "failed"));
    Ok(Report { ops, ok })
}

#[cfg(test)]
mod tests {
    use super::*;

    struct Tmp(PathBuf);
    impl Tmp {
        fn new(tag: &str) -> Tmp {
            let p = std::env::temp_dir().join(format!("ba-native-{tag}-{}", std::process::id()));
            let _ = fs::remove_dir_all(&p);
            fs::create_dir_all(&p).unwrap();
            Tmp(p)
        }
        fn p(&self, rel: &str) -> PathBuf {
            self.0.join(rel)
        }
        fn s(&self, rel: &str) -> String {
            self.p(rel).to_string_lossy().into_owned()
        }
    }
    impl Drop for Tmp {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    fn op(t: &Tmp, src: &str, dst: &str, mode: Mode) -> Op {
        Op { src: t.s(src), dst: t.s(dst), mode }
    }

    fn run(plan: &Plan, j: &Path) -> Report {
        run_plan(plan, Some(j), &mut |_| {}).unwrap()
    }

    #[test]
    fn copy_then_undo_restores() {
        let t = Tmp::new("copy");
        let data: Vec<u8> = (0..3_000_000u32).map(|i| (i * 7 % 251) as u8).collect();
        fs::write(t.p("a.fcs"), &data).unwrap();
        let j = t.p("j.jsonl");
        let plan = Plan { ops: vec![op(&t, "a.fcs", "out/x/a.fcs", Mode::Copy)], dst_root: None };
        let rep = run(&plan, &j);
        assert!(rep.ok, "{rep:?}");
        assert_eq!(rep.ops[0].status, "copied");
        assert_eq!(rep.ops[0].made_dirs, vec![t.s("out"), t.s("out/x")]);
        assert_eq!(fs::read(t.p("out/x/a.fcs")).unwrap(), data);
        let m0 = fs::metadata(t.p("a.fcs")).unwrap().modified().unwrap();
        assert_eq!(fs::metadata(t.p("out/x/a.fcs")).unwrap().modified().unwrap(), m0);
        assert_eq!(read_journal(&j).unwrap(), rep.ops);
        let u = undo(&j).unwrap();
        assert!(u.ok);
        assert_eq!(u.ops[0].status, "removed");
        assert!(!t.p("out").exists());
        assert_eq!(fs::read(t.p("a.fcs")).unwrap(), data);
        // a second undo finds nothing to do
        assert_eq!(undo(&j).unwrap().ops[0].status, "missing");
    }

    #[test]
    fn never_overwrites() {
        let t = Tmp::new("exists");
        fs::write(t.p("a"), b"new").unwrap();
        fs::write(t.p("b"), b"old").unwrap();
        let plan = Plan { ops: vec![op(&t, "a", "b", Mode::Copy), op(&t, "a", "b", Mode::Move)], dst_root: None };
        let rep = run(&plan, &t.p("j"));
        assert_eq!(rep.ops[0].status, "exists");
        assert_eq!(rep.ops[1].status, "exists");
        assert_eq!(fs::read(t.p("b")).unwrap(), b"old");
        assert_eq!(fs::read(t.p("a")).unwrap(), b"new");
        // undo of an "exists" op touches nothing
        let u = undo(&t.p("j")).unwrap();
        assert!(u.ops.iter().all(|r| r.status == "skipped"));
        assert_eq!(fs::read(t.p("b")).unwrap(), b"old");
    }

    #[test]
    fn move_and_undo() {
        let t = Tmp::new("move");
        fs::write(t.p("a"), b"data").unwrap();
        let j = t.p("j");
        let rep = run(&Plan { ops: vec![op(&t, "a", "sub/a", Mode::Move)], dst_root: None }, &j);
        assert_eq!(rep.ops[0].status, "moved");
        assert_eq!(rep.ops[0].size, Some(4));
        assert!(!t.p("a").exists());
        // undo never overwrites a source that came back
        fs::write(t.p("a"), b"other").unwrap();
        assert_eq!(undo(&j).unwrap().ops[0].status, "src_exists");
        fs::remove_file(t.p("a")).unwrap();
        let u = undo(&j).unwrap();
        assert_eq!(u.ops[0].status, "restored");
        assert_eq!(fs::read(t.p("a")).unwrap(), b"data");
        assert!(!t.p("sub").exists());
    }

    #[test]
    fn changed_copy_is_kept() {
        let t = Tmp::new("changed");
        fs::write(t.p("a"), b"data").unwrap();
        let j = t.p("j");
        run(&Plan { ops: vec![op(&t, "a", "d/a", Mode::Copy)], dst_root: None }, &j);
        fs::write(t.p("d/a"), b"edited").unwrap();
        let u = undo(&j).unwrap();
        assert!(!u.ok);
        assert_eq!(u.ops[0].status, "changed");
        assert_eq!(fs::read(t.p("d/a")).unwrap(), b"edited");
    }

    #[test]
    fn missing_destination_root_stops_the_batch() {
        let t = Tmp::new("gone");
        fs::write(t.p("a"), b"1").unwrap();
        fs::write(t.p("b"), b"2").unwrap();
        let plan = Plan {
            ops: vec![op(&t, "a", "share/a", Mode::Copy), op(&t, "b", "share/b", Mode::Copy)],
            dst_root: Some(t.s("share")),
        };
        let rep = run(&plan, &t.p("j"));
        assert_eq!(rep.ops[0].status, "failed");
        assert_eq!(rep.ops[1].status, "not_started");
        assert!(!t.p("share").exists());
        // a missing source is one bad op, not a vanished volume
        fs::create_dir(t.p("share")).unwrap();
        let plan = Plan {
            ops: vec![op(&t, "nope", "share/n", Mode::Copy), op(&t, "b", "share/b", Mode::Copy)],
            dst_root: Some(t.s("share")),
        };
        let rep = run(&plan, &t.p("j2"));
        assert_eq!(rep.ops[0].status, "failed");
        assert_eq!(rep.ops[1].status, "copied");
    }

    #[test]
    fn blake2b_journal_from_python_is_verified() {
        let t = Tmp::new("b2");
        fs::write(t.p("dst"), b"abc").unwrap();
        let (_, h) = hash_file(&t.p("dst"), Algo::Blake2b).unwrap();
        let line = serde_json::json!({"src": t.s("src"), "dst": t.s("dst"), "mode": "copy", "status": "copied",
                                      "size": 3, "hash": h, "algo": "blake2b", "made_dirs": []});
        fs::write(t.p("j"), format!("{line}\n{{\"torn")).unwrap();
        let u = undo(&t.p("j")).unwrap();
        assert_eq!(u.ops.len(), 1);
        assert_eq!(u.ops[0].status, "removed");
    }
}
