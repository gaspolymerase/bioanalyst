//! ba-native: the command line the Python server calls (benchanalyst/native.py). JSON on stdout.
//!
//!   ba-native scan <root> [--max-depth N] [--max-dirs N] [--skip NAME...] [--threads N]
//!   ba-native hash [--algo blake3|blake2b] [--threads N] <file>...
//!   ba-native copy --plan <plan.json|-> [--journal <journal.jsonl>]
//!   ba-native undo --journal <journal.jsonl>
//!
//! copy prints progress lines {"progress","total","op"} before its result; the result is always the last line.
//! A command that cannot run prints {"error": ...} and exits with 2.

use ba_native::{hash_files, run_plan, scan, undo, Algo, Plan, ScanOptions};
use serde::Serialize;
use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};
use std::process::ExitCode;

fn emit<T: Serialize>(v: &T) {
    let mut out = io::stdout().lock();
    let _ = serde_json::to_writer(&mut out, v);
    let _ = out.write_all(b"\n");
    let _ = out.flush();
}

fn fail(msg: impl std::fmt::Display) -> ExitCode {
    emit(&serde_json::json!({ "error": msg.to_string() }));
    ExitCode::from(2)
}

struct Args {
    positional: Vec<String>,
    flags: Vec<(String, Vec<String>)>,
}

impl Args {
    /// "--name v1 v2 ..." takes every following value up to the next --flag (so --skip can list several names).
    fn parse(raw: &[String]) -> Args {
        let mut a = Args { positional: Vec::new(), flags: Vec::new() };
        for s in raw {
            if s.starts_with("--") && s.len() > 2 {
                a.flags.push((s[2..].to_string(), Vec::new()));
            } else if let Some((_, vals)) = a.flags.last_mut() {
                vals.push(s.clone());
            } else {
                a.positional.push(s.clone());
            }
        }
        a
    }

    fn all(&self, name: &str) -> Vec<String> {
        self.flags.iter().filter(|(n, _)| n == name).flat_map(|(_, v)| v.clone()).collect()
    }

    fn one(&self, name: &str) -> Option<String> {
        self.all(name).into_iter().next()
    }

    fn num(&self, name: &str, default: usize) -> Result<usize, String> {
        match self.one(name) {
            None => Ok(default),
            Some(v) => v.parse().map_err(|_| format!("--{name} wants a number, got {v:?}")),
        }
    }

    /// Values given after a flag that takes one value belong with the positional arguments (hash a --threads 4 b).
    fn rest(&self, single: &[&str]) -> Vec<String> {
        let mut out = self.positional.clone();
        for (n, v) in &self.flags {
            if single.contains(&n.as_str()) && v.len() > 1 {
                out.extend(v[1..].iter().cloned());
            }
        }
        out
    }
}

fn default_threads() -> usize {
    // latency-bound (network shares), not CPU-bound: more requests in flight than cores
    std::thread::available_parallelism().map(|n| n.get()).unwrap_or(4).clamp(4, 16) * 2
}

fn main() -> ExitCode {
    let argv: Vec<String> = std::env::args().skip(1).collect();
    let Some(cmd) = argv.first().cloned() else {
        return fail("usage: ba-native scan|hash|copy|undo ... (see native/README.md)");
    };
    let a = Args::parse(&argv[1..]);
    match cmd.as_str() {
        "scan" => {
            let Some(root) = a.positional.first() else { return fail("scan: give the folder") };
            let opts = ScanOptions {
                max_depth: match a.num("max-depth", 6) {
                    Ok(v) => v,
                    Err(e) => return fail(e),
                },
                max_dirs: match a.num("max-dirs", 20000) {
                    Ok(v) => v,
                    Err(e) => return fail(e),
                },
                skip: a.all("skip").into_iter().collect(),
                threads: match a.num("threads", default_threads()) {
                    Ok(v) => v,
                    Err(e) => return fail(e),
                },
            };
            let root = Path::new(root);
            if !root.is_dir() {
                return fail(format!("not a folder: {}", root.display()));
            }
            emit(&scan(root, &opts));
            ExitCode::SUCCESS
        }
        "hash" => {
            let algo = match a.one("algo").as_deref().map(Algo::parse) {
                None => Algo::Blake3,
                Some(Some(x)) => x,
                Some(None) => return fail("--algo is blake3 or blake2b"),
            };
            let threads = match a.num("threads", 8) {
                Ok(v) => v,
                Err(e) => return fail(e),
            };
            let files = hash_files(&a.rest(&["algo", "threads"]), algo, threads);
            emit(&serde_json::json!({ "files": files }));
            ExitCode::SUCCESS
        }
        "copy" => {
            let Some(src) = a.one("plan") else { return fail("copy: give --plan <file> (or - for stdin)") };
            let mut text = String::new();
            let read = if src == "-" {
                io::stdin().read_to_string(&mut text).map(|_| ())
            } else {
                std::fs::read_to_string(&src).map(|t| text = t)
            };
            if let Err(e) = read {
                return fail(format!("cannot read the plan: {e}"));
            }
            let plan: Plan = match serde_json::from_str(&text) {
                Ok(p) => p,
                Err(e) => return fail(format!("bad plan: {e}")),
            };
            let journal = a.one("journal").map(PathBuf::from);
            match run_plan(&plan, journal.as_deref(), &mut |p| emit(&p)) {
                Ok(rep) => {
                    emit(&rep);
                    ExitCode::SUCCESS
                }
                Err(e) => fail(format!("journal: {e}")),
            }
        }
        "undo" => {
            let Some(j) = a.one("journal") else { return fail("undo: give --journal <file>") };
            match undo(Path::new(&j)) {
                Ok(rep) => {
                    emit(&rep);
                    ExitCode::SUCCESS
                }
                Err(e) => fail(format!("cannot read the journal: {e}")),
            }
        }
        "--version" | "version" => {
            emit(&serde_json::json!({ "version": env!("CARGO_PKG_VERSION") }));
            ExitCode::SUCCESS
        }
        other => fail(format!("unknown command {other:?}: scan, hash, copy or undo")),
    }
}
