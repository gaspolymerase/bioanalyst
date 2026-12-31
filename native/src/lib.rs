//! BioAnalyst's file-system work in native code.
//!
//! The Python server calls the `ba-native` binary (JSON on stdout); the desktop shell links this crate directly.
//! Everything here is about files the scientist keeps on their own disks and shares, so it never overwrites,
//! verifies what it writes, and journals what it did so it can be undone.

pub mod hash;
pub mod scan;
pub mod transfer;

pub use hash::{hash_file, hash_files, Algo, FileHash};
pub use scan::{scan, ScanOptions, Tree};
pub use transfer::{run_plan, undo, Mode, Op, OpResult, Plan, Progress, Report};

use std::io;

/// Errors that mean the volume itself is gone (a share unmounted, a disk pulled), as opposed to one bad file.
/// A batch stops on these: every later op would fail the same way, or worse, write to the local disk where the
/// mount point used to be.
pub fn volume_gone(e: &io::Error, dst_side: bool) -> bool {
    if dst_side && e.kind() == io::ErrorKind::NotFound {
        return true;
    }
    let Some(code) = e.raw_os_error() else { return false };
    #[cfg(unix)]
    {
        [libc::ENOTCONN, libc::EIO, libc::ESTALE, libc::ENODEV, libc::ENXIO, libc::EHOSTDOWN, libc::ENETDOWN]
            .contains(&code)
    }
    #[cfg(windows)]
    {
        // ERROR_BAD_NETPATH, ERROR_DEV_NOT_EXIST, ERROR_UNEXP_NET_ERR, ERROR_NETNAME_DELETED, ERROR_NOT_READY
        [53, 55, 59, 64, 21].contains(&code)
    }
    #[cfg(not(any(unix, windows)))]
    {
        let _ = code;
        false
    }
}
