//! Streaming file hashes, several files at once (a share answers each read slowly; many in flight hide that).

use serde::{Deserialize, Serialize};
use std::fs::File;
use std::io::{self, Read};
use std::path::Path;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Mutex;

pub const BUF: usize = 1 << 20;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Algo {
    Blake3,
    /// 64-byte BLAKE2b, as Python's hashlib.blake2b(): what the Python fallback writes when blake3 is not installed.
    Blake2b,
}

impl Algo {
    pub fn name(self) -> &'static str {
        match self {
            Algo::Blake3 => "blake3",
            Algo::Blake2b => "blake2b",
        }
    }

    pub fn parse(s: &str) -> Option<Algo> {
        match s {
            "blake3" => Some(Algo::Blake3),
            "blake2b" => Some(Algo::Blake2b),
            _ => None,
        }
    }
}

pub enum Hasher {
    B3(Box<blake3::Hasher>),
    B2(Box<blake2::Blake2b512>),
}

impl Hasher {
    pub fn new(algo: Algo) -> Hasher {
        use blake2::Digest;
        match algo {
            Algo::Blake3 => Hasher::B3(Box::new(blake3::Hasher::new())),
            Algo::Blake2b => Hasher::B2(Box::new(blake2::Blake2b512::new())),
        }
    }

    pub fn update(&mut self, data: &[u8]) {
        use blake2::Digest;
        match self {
            Hasher::B3(h) => {
                h.update(data);
            }
            Hasher::B2(h) => h.update(data),
        }
    }

    pub fn finalize_hex(self) -> String {
        use blake2::Digest;
        match self {
            Hasher::B3(h) => h.finalize().to_hex().to_string(),
            Hasher::B2(h) => to_hex(&h.finalize()),
        }
    }
}

fn to_hex(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut s = String::with_capacity(bytes.len() * 2);
    for b in bytes {
        s.push(HEX[(b >> 4) as usize] as char);
        s.push(HEX[(b & 15) as usize] as char);
    }
    s
}

/// (bytes read, hex digest) of everything r yields.
pub fn hash_reader<R: Read>(mut r: R, algo: Algo) -> io::Result<(u64, String)> {
    let mut h = Hasher::new(algo);
    let mut buf = vec![0u8; BUF];
    let mut n = 0u64;
    loop {
        let k = match r.read(&mut buf) {
            Ok(0) => break,
            Ok(k) => k,
            Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
            Err(e) => return Err(e),
        };
        h.update(&buf[..k]);
        n += k as u64;
    }
    Ok((n, h.finalize_hex()))
}

pub fn hash_file(path: &Path, algo: Algo) -> io::Result<(u64, String)> {
    hash_reader(File::open(path)?, algo)
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct FileHash {
    pub path: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub size: Option<u64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub hash: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub algo: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
}

/// Hashes of paths, in the order given; a file that cannot be read gets an error instead.
pub fn hash_files(paths: &[String], algo: Algo, threads: usize) -> Vec<FileHash> {
    let out: Mutex<Vec<Option<FileHash>>> = Mutex::new(vec![None; paths.len()]);
    let next = AtomicUsize::new(0);
    let threads = threads.clamp(1, paths.len().max(1));
    std::thread::scope(|s| {
        for _ in 0..threads {
            s.spawn(|| loop {
                let i = next.fetch_add(1, Ordering::Relaxed);
                if i >= paths.len() {
                    break;
                }
                let p = &paths[i];
                let r = match hash_file(Path::new(p), algo) {
                    Ok((size, hash)) => FileHash {
                        path: p.clone(),
                        size: Some(size),
                        hash: Some(hash),
                        algo: Some(algo.name().into()),
                        error: None,
                    },
                    Err(e) => {
                        FileHash { path: p.clone(), size: None, hash: None, algo: None, error: Some(e.to_string()) }
                    }
                };
                out.lock().unwrap()[i] = Some(r);
            });
        }
    });
    out.into_inner().unwrap().into_iter().map(|r| r.expect("every file hashed")).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn known_digests() {
        let (n, h) = hash_reader(&b"abc"[..], Algo::Blake3).unwrap();
        assert_eq!(n, 3);
        assert_eq!(h, "6437b3ac38465133ffb63b75273a8db548c558465d79db03fd359c6cd5bd9d85");
        let (_, h) = hash_reader(&b"abc"[..], Algo::Blake2b).unwrap();
        assert!(h.starts_with("ba80a53f981c4d0d6a2797b69f12f6e94c212f14685ac4b74b12bb6fdbffa2d1"));
        assert_eq!(h.len(), 128);
    }
}
