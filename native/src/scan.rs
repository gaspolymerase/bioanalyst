//! The folder walk behind the library scan (benchanalyst/library.py, Library.scan).
//!
//! It must visit exactly the folders Python's os.walk visits there, in the same order, because the folder cap
//! (max_dirs) is counted in that order and the scan's result is compared with earlier scans. So the walk itself
//! is the same depth-first, sorted, top-down order; only the listing of each folder (readdir plus a stat per
//! file, the slow part on an SMB share) runs ahead on worker threads, for the next folders the walk will reach.

use serde::Serialize;
use std::collections::{HashMap, HashSet};
use std::ffi::OsString;
use std::fs::{self, Metadata};
use std::path::{Path, PathBuf};
use std::sync::{Condvar, Mutex};

#[derive(Clone, Debug)]
pub struct ScanOptions {
    pub max_depth: usize,
    pub max_dirs: usize,
    /// Folder names never entered (besides hidden ones), e.g. BenchAnalyst, node_modules.
    pub skip: HashSet<String>,
    pub threads: usize,
}

impl Default for ScanOptions {
    fn default() -> Self {
        ScanOptions { max_depth: 6, max_dirs: 20000, skip: HashSet::new(), threads: 16 }
    }
}

#[derive(Clone, Debug, Serialize, PartialEq)]
pub struct FileEntry {
    pub name: String,
    pub size: u64,
    pub mtime: f64,
}

#[derive(Clone, Debug, Serialize, PartialEq)]
pub struct Dir {
    pub path: String,
    pub rel: String,
    pub depth: usize,
    pub mtime: f64,
    /// Regular files (symlinks followed), in directory order: describe_folder picks the first sheet it meets.
    pub files: Vec<FileEntry>,
    /// Every subfolder name (symlinks to folders included, hidden and skipped ones too), sorted: the library uses
    /// them to tell whether all of an experiment's subfolders were seen before reusing an earlier detection.
    pub subdirs: Vec<String>,
}

#[derive(Clone, Debug, Serialize, PartialEq)]
pub struct Tree {
    pub dirs: Vec<Dir>,
    pub capped: bool,
    /// A name was not valid UTF-8 and is shown lossily; the Python side then walks the tree itself.
    pub lossy: bool,
}

struct Listing {
    mtime: f64,
    files: Vec<FileEntry>,
    subdirs: Vec<(String, OsString, bool)>, // (name, name as on disk, is a symlink)
    lossy: bool,
}

/// st_mtime exactly as CPython computes it (sec + nsec * 1e-9), so both sides compare equal.
#[cfg(unix)]
pub fn mtime_of(m: &Metadata) -> f64 {
    use std::os::unix::fs::MetadataExt;
    m.mtime() as f64 + m.mtime_nsec() as f64 * 1e-9
}

#[cfg(not(unix))]
pub fn mtime_of(m: &Metadata) -> f64 {
    use std::time::UNIX_EPOCH;
    match m.modified() {
        Ok(t) => match t.duration_since(UNIX_EPOCH) {
            Ok(d) => d.as_secs() as f64 + d.subsec_nanos() as f64 * 1e-9,
            Err(e) => -e.duration().as_secs_f64(),
        },
        Err(_) => 0.0,
    }
}

/// One folder, as os.walk sees it: a folder it cannot open (or that fails mid-listing) is skipped entirely.
fn list_dir(path: &Path) -> Option<Listing> {
    let rd = fs::read_dir(path).ok()?;
    let mut l = Listing {
        mtime: fs::metadata(path).map(|m| mtime_of(&m)).unwrap_or(0.0),
        files: Vec::new(),
        subdirs: Vec::new(),
        lossy: false,
    };
    for entry in rd {
        let entry = entry.ok()?;
        let os_name = entry.file_name();
        let name = match os_name.to_str() {
            Some(s) => s.to_owned(),
            None => {
                l.lossy = true;
                os_name.to_string_lossy().into_owned()
            }
        };
        let (is_link, mut is_dir, mut is_file) = match entry.file_type() {
            Ok(t) => (t.is_symlink(), t.is_dir(), t.is_file()),
            Err(_) => (false, false, false),
        };
        // like DirEntry.is_dir()/is_file() in Python: a symlink counts as what it points to
        let mut meta = None;
        if is_link {
            if let Ok(m) = fs::metadata(entry.path()) {
                is_dir = m.is_dir();
                is_file = m.is_file();
                meta = Some(m);
            }
        }
        if is_dir {
            l.subdirs.push((name, os_name, is_link));
        } else if is_file {
            // not a symlink: the entry's own metadata (fstatat on the open folder, no path lookup) is the file's
            let m = meta.or_else(|| entry.metadata().ok());
            let (size, mtime) = m.map(|m| (m.len(), mtime_of(&m))).unwrap_or((0, 0.0));
            l.files.push(FileEntry { name, size, mtime });
        }
    }
    Some(l)
}

struct Jobs {
    todo: Vec<(usize, PathBuf)>, // a stack: the folder pushed last is the one the walk needs soonest
    stop: bool,
}

struct Shared {
    jobs: Mutex<Jobs>,
    jobs_cv: Condvar,
    done: Mutex<HashMap<usize, Option<Listing>>>,
    done_cv: Condvar,
    threads: usize,
}

fn worker(sh: &Shared) {
    loop {
        let (id, path) = {
            let mut j = sh.jobs.lock().unwrap();
            loop {
                if j.stop {
                    return;
                }
                if let Some(job) = j.todo.pop() {
                    break job;
                }
                j = sh.jobs_cv.wait(j).unwrap();
            }
        };
        let l = list_dir(&path);
        sh.done.lock().unwrap().insert(id, l);
        sh.done_cv.notify_all();
    }
}

struct Node {
    path: PathBuf,
    path_str: String,
    rel: String,
    depth: usize,
}

fn join_str(parent: &str, name: &str) -> String {
    let sep = std::path::MAIN_SEPARATOR;
    if parent.ends_with(sep) || parent.ends_with('/') {
        format!("{parent}{name}")
    } else {
        format!("{parent}{sep}{name}")
    }
}

/// Walk root: every folder os.walk(root) would yield in Library.scan, with its files.
pub fn scan(root: &Path, opts: &ScanOptions) -> Tree {
    let threads = opts.threads.max(1);
    let window = threads * 4;
    let sh = Shared {
        jobs: Mutex::new(Jobs { todo: Vec::new(), stop: false }),
        jobs_cv: Condvar::new(),
        done: Mutex::new(HashMap::new()),
        done_cv: Condvar::new(),
        threads,
    };
    std::thread::scope(|s| {
        for _ in 0..threads {
            s.spawn(|| worker(&sh));
        }
        let tree = walk(root, opts, window, &sh);
        sh.jobs.lock().unwrap().stop = true;
        sh.jobs_cv.notify_all();
        tree
    })
}

fn walk(root: &Path, opts: &ScanOptions, window: usize, sh: &Shared) -> Tree {
    let root_str = root.to_string_lossy().into_owned();
    let mut nodes = vec![Node { path: root.to_path_buf(), path_str: root_str, rel: ".".into(), depth: 0 }];
    let mut submitted = vec![false];
    let mut stack = vec![0usize];
    let mut tree = Tree { dirs: Vec::new(), capped: false, lossy: root.to_str().is_none() };
    let mut n_dirs = 0usize;
    while !stack.is_empty() {
        // queue the listings of the next folders the walk will reach (the top of the stack, in that order)
        let lo = stack.len().saturating_sub(window);
        let mut queued = 0;
        {
            let mut j = sh.jobs.lock().unwrap();
            for &id in &stack[lo..] {
                if !submitted[id] {
                    submitted[id] = true;
                    j.todo.push((id, nodes[id].path.clone()));
                    queued += 1;
                }
            }
        }
        for _ in 0..queued.min(sh.threads) {
            sh.jobs_cv.notify_one();
        }
        let id = stack.pop().unwrap();
        // a folder no worker has started yet is listed here rather than waited for (on a fast local disk the
        // hand-off would cost more than the listing)
        let mine = {
            let mut j = sh.jobs.lock().unwrap();
            j.todo.iter().rposition(|(i, _)| *i == id).map(|k| j.todo.remove(k).1)
        };
        let listing = match mine {
            Some(path) => list_dir(&path),
            None => {
                let mut d = sh.done.lock().unwrap();
                loop {
                    if let Some(l) = d.remove(&id) {
                        break l;
                    }
                    d = sh.done_cv.wait(d).unwrap();
                }
            }
        };
        let Some(l) = listing else { continue };
        n_dirs += 1;
        if n_dirs > opts.max_dirs {
            tree.capped = true;
            break;
        }
        tree.lossy |= l.lossy;
        let (path_str, rel, depth) = {
            let n = &nodes[id];
            (n.path_str.clone(), n.rel.clone(), n.depth)
        };
        let mut keep: Vec<&(String, OsString, bool)> =
            l.subdirs.iter().filter(|(n, _, _)| !n.starts_with('.') && !opts.skip.contains(n)).collect();
        keep.sort_by(|a, b| a.0.cmp(&b.0));
        if depth < opts.max_depth {
            // os.walk lists a symlinked folder but does not enter it (followlinks=False)
            for (name, os_name, is_link) in keep.iter().rev() {
                if *is_link {
                    continue;
                }
                let parent = &nodes[id];
                let child = Node {
                    path: parent.path.join(os_name),
                    path_str: join_str(&parent.path_str, name),
                    rel: if parent.rel == "." { name.clone() } else { join_str(&parent.rel, name) },
                    depth: depth + 1,
                };
                nodes.push(child);
                submitted.push(false);
                stack.push(nodes.len() - 1);
            }
        }
        let mut subdirs: Vec<String> = l.subdirs.into_iter().map(|(n, _, _)| n).collect();
        subdirs.sort();
        tree.dirs.push(Dir { path: path_str, rel, depth, mtime: l.mtime, files: l.files, subdirs });
    }
    tree
}

#[cfg(test)]
mod tests {
    use super::*;

    fn opts(depth: usize, dirs: usize) -> ScanOptions {
        ScanOptions { max_depth: depth, max_dirs: dirs, skip: ["skipme".to_string()].into(), threads: 4 }
    }

    #[test]
    fn order_caps_and_skips() {
        let t = std::env::temp_dir().join(format!("ba-native-scan-{}", std::process::id()));
        let _ = fs::remove_dir_all(&t);
        for d in ["b/x", "a/y/z", ".hidden/q", "skipme/q", "c"] {
            fs::create_dir_all(t.join(d)).unwrap();
        }
        fs::write(t.join("a/f.txt"), b"hello").unwrap();
        let tree = scan(&t, &opts(6, 100));
        let rels: Vec<&str> = tree.dirs.iter().map(|d| d.rel.as_str()).collect();
        assert_eq!(rels, [".", "a", "a/y", "a/y/z", "b", "b/x", "c"]);
        assert_eq!(
            tree.dirs[1].files,
            vec![FileEntry { name: "f.txt".into(), size: 5, mtime: tree.dirs[1].files[0].mtime }]
        );
        assert_eq!(tree.dirs[0].subdirs, [".hidden", "a", "b", "c", "skipme"]);
        assert!(!tree.capped);
        // depth 1: the first level is listed but not entered
        let rels: Vec<String> = scan(&t, &opts(1, 100)).dirs.into_iter().map(|d| d.rel).collect();
        assert_eq!(rels, [".", "a", "b", "c"]);
        // the cap counts folders in walk order
        let tree = scan(&t, &opts(6, 3));
        assert!(tree.capped);
        assert_eq!(tree.dirs.len(), 3);
        assert_eq!(tree.dirs[2].rel, "a/y");
        fs::remove_dir_all(&t).unwrap();
    }
}
