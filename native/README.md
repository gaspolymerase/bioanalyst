# ba-native

BioAnalyst's file-system work in Rust: the library's folder scan, file hashes, and copy or move with a journal so the
batch can be undone. The Python server calls the `ba-native` binary and reads JSON from stdout
(`benchanalyst/native.py`). The desktop shell can link the crate (`ba_native`) directly and ship the binary as a
sidecar. When the binary is missing, `native.py` does the same work in Python and returns results of the same shape.

Build: `cd native && cargo build --release` (then `cargo test`). `native.py` looks for the binary at
`$BIOANALYST_NATIVE`, then `native/target/release/ba-native`, then `ba-native` on PATH. `BIOANALYST_NATIVE=off`
forces the Python fallback.

## Commands

A command that cannot run prints `{"error": ...}` and exits with code 2.

- `ba-native scan <root> [--max-depth N] [--max-dirs N] [--skip NAME...] [--threads N]`
  prints `{"dirs": [{"path", "rel", "depth", "mtime", "files": [{"name", "size", "mtime"}], "subdirs": [...]}], "capped", "lossy"}`.
  - It visits the same folders in the same order as `os.walk` in `Library.scan`: hidden and skipped folders are
    left out, names are sorted, folders at `max-depth` are listed but not entered, and symlinked folders are listed
    in `subdirs` but not entered. The `max-dirs` cap is counted in that same order.
  - Listings run ahead on worker threads, which helps on network shares where every request waits for the server.
  - `files` holds the regular files (symlinks followed), in directory order.
  - `lossy` is true when a name is not UTF-8. Python then walks the tree itself.
- `ba-native hash [--algo blake3|blake2b] <file>...` prints `{"files": [{"path", "size", "hash", "algo"} | {"path", "error"}]}`.
- `ba-native copy --plan <plan.json|-> [--journal <j.jsonl>]`
  - The plan is `{"ops": [{"src", "dst", "mode": "copy"|"move"}], "dst_root"?}`.
  - It prints progress lines `{"progress", "total", "op"}`, then the result `{"ops": [...], "ok"}` as the last line.
  - It never overwrites: a destination that already exists gets status `exists`.
  - Each copy is hashed (blake3) while it is written, synced to disk, then read back and compared. The file's mtime
    is kept.
  - A move is a no-replace rename when source and destination are on the same volume. Otherwise it is a verified
    copy, and the source is removed only after that.
  - Each finished op is appended to the journal right away and synced:
    `{"src", "dst", "mode", "status", "size", "hash", "algo", "made_dirs", "error"?}`.
  - When the destination volume disappears (ENOTCONN, EIO, ESTALE, a missing destination parent, or `dst_root`
    gone), the batch stops and the remaining ops get status `not_started`. Pass `dst_root` for a share: without it,
    an unmounted share leaves an empty mount point, and the copy could land on the local disk.
- `ba-native undo --journal <j.jsonl>` prints `{"ops": [...], "ok"}`. It works from the last op back to the first.
  - A copy is removed if its hash still matches. If it was edited since, it is left alone and reported as `changed`.
  - A move goes back to its source, unless something now exists there (`src_exists`).
  - Folders the batch created are removed again if they are empty.
  - Undo verifies with the algorithm the journal recorded. The Python fallback writes blake2b because `hashlib` has
    no blake3, and the binary can read both.

A crash in the middle of a copy can leave a partly written destination that is not in the journal. Every op that
finished is in the journal.
