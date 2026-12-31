"""File-system work done by the ba-native binary (native/, Rust), with the same work in Python when it is absent.

The binary is found at $BIOANALYST_NATIVE (the desktop app sets it to its bundled copy; "off" forces Python), then
native/target/release/ba-native in this repository, then ba-native on PATH. Each function returns the same shapes
either way, so callers (and tests) never need to know which ran:

  scan_tree(root, max_depth, max_dirs, skip) -> {"dirs": [...], "capped": bool}
  hash_files(paths, algo=None)               -> {"files": [{"path", "size", "hash", "algo"} | {"path", "error"}]}
  copy_plan(ops, journal_path, ...)          -> {"ops": [...], "ok": bool}
  undo(journal_path)                         -> {"ops": [...], "ok": bool}

Hashes: the binary writes blake3; Python writes blake3 when the blake3 module is installed, else blake2b (hashlib).
Each hash says its algo, and undo verifies with the algo the journal recorded (the binary reads both).
"""

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

try:
    import blake3 as _blake3
except ImportError:          # not a dependency: the binary does blake3, Python falls back to blake2b
    _blake3 = None

BUF = 1 << 20
_REPO_BIN = Path(__file__).resolve().parent.parent / "native" / "target" / "release" / (
    "ba-native.exe" if os.name == "nt" else "ba-native")


class NativeError(RuntimeError):
    pass


def binary():
    """Path of the ba-native binary, or None (use Python). Looked up each call: cheap, and tests switch it."""
    env = os.environ.get("BIOANALYST_NATIVE", "").strip()
    if env.lower() in ("off", "0", "no", "false", "python"):
        return None
    for cand in (env, str(_REPO_BIN)):
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return shutil.which("ba-native")


def available():
    return binary() is not None


def _run(args, stdin=None, timeout=None):
    """Run the binary; its last stdout line is the result. Raises NativeError on {"error"} or a crash."""
    exe = binary()
    if exe is None:
        raise NativeError("ba-native is not available")
    try:
        p = subprocess.run([exe, *args], input=stdin, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        raise NativeError(f"ba-native did not run: {e}") from e
    lines = p.stdout.strip().splitlines()
    try:
        out = json.loads(lines[-1]) if lines else None
    except ValueError:
        out = None
    if not isinstance(out, dict):
        raise NativeError(f"ba-native exited {p.returncode}: {p.stderr.strip()[-500:]}")
    if "error" in out or p.returncode != 0:
        raise NativeError(out.get("error") or f"ba-native exited {p.returncode}")
    return out


# --------------------------------------------------------------------- scan
def scan_tree(root, max_depth, max_dirs, skip=()):
    """The folders Library.scan visits under root, in os.walk's top-down order, each with its files.

    {"dirs": [{"path", "rel", "depth", "mtime", "files": [{"name", "size", "mtime"}], "subdirs": [names]}],
     "capped": bool}. files: regular files (symlinks followed) in directory order; subdirs: every subfolder name,
    sorted. A walk is read-only, so if the binary fails for any reason Python walks instead."""
    root = str(root)
    if available():
        try:
            out = _run(["scan", root, "--max-depth", str(max_depth), "--max-dirs", str(max_dirs),
                        "--skip", *sorted(skip)] if skip else
                       ["scan", root, "--max-depth", str(max_depth), "--max-dirs", str(max_dirs)])
            if not out.pop("lossy", False):     # a name that is not UTF-8: only Python can spell its path
                return out
        except NativeError:
            pass
    return _scan_py(root, max_depth, max_dirs, set(skip))


def list_files(path):
    """One folder's regular files (symlinks followed) in directory order, and its subfolder names; None if it
    cannot be listed (as os.walk, which skips such a folder)."""
    files, subdirs = [], []
    try:
        with os.scandir(path) as it:
            for entry in it:
                try:
                    is_dir = entry.is_dir()
                except OSError:
                    is_dir = False
                if is_dir:
                    subdirs.append((entry.name, entry.is_symlink()))
                    continue
                try:
                    if not entry.is_file():
                        continue
                except OSError:
                    continue
                try:
                    st = entry.stat()
                    files.append({"name": entry.name, "size": st.st_size, "mtime": st.st_mtime})
                except OSError:
                    files.append({"name": entry.name, "size": 0, "mtime": 0.0})
    except OSError:
        return None
    return files, subdirs


def _scan_py(root, max_depth, max_dirs, skip):
    # os.walk's own top-down order (a stack, children pushed in reverse), so the folder cap falls on the same folder
    out, capped, n = [], False, 0
    stack = [(root, ".", 0)]
    while stack:
        path, rel, depth = stack.pop()
        listing = list_files(path)
        if listing is None:
            continue
        n += 1
        if n > max_dirs:
            capped = True
            break
        files, subdirs = listing
        try:
            mtime = os.stat(path).st_mtime
        except OSError:
            mtime = 0.0
        if depth < max_depth:
            keep = sorted(d for d, _ in subdirs if not d.startswith(".") and d not in skip)
            for name in reversed(keep):
                child = os.path.join(path, name)
                if not os.path.islink(child):     # os.walk lists a symlinked folder but does not enter it
                    stack.append((child, name if rel == "." else os.path.join(rel, name), depth + 1))
        out.append({"path": path, "rel": rel, "depth": depth, "mtime": mtime, "files": files,
                    "subdirs": sorted(d for d, _ in subdirs)})
    return {"dirs": out, "capped": capped}


# --------------------------------------------------------------------- hash
def _hasher(algo):
    if algo == "blake3":
        if _blake3 is None:
            raise NativeError("blake3 needs ba-native or the blake3 module")
        return _blake3.blake3()
    if algo == "blake2b":
        return hashlib.blake2b()
    raise NativeError(f"unknown hash algorithm {algo!r}")


def _py_algo():
    return "blake3" if _blake3 is not None else "blake2b"


def _hash_py(path, algo):
    h, n = _hasher(algo), 0
    with open(path, "rb") as f:
        while chunk := f.read(BUF):
            h.update(chunk)
            n += len(chunk)
    return n, h.hexdigest()


def hash_files(paths, algo=None):
    """{"files": [{"path", "size", "hash", "algo"}]} in the order given ({"path", "error"} for an unreadable file).
    algo None: blake3 when it can, else blake2b."""
    paths = [str(p) for p in paths]
    if available() and algo in (None, "blake3", "blake2b"):
        try:
            return _run(["hash", *paths, "--algo", algo or "blake3"])
        except NativeError:
            pass
    algo = algo or _py_algo()
    out = []
    for p in paths:
        try:
            n, h = _hash_py(p, algo)
            out.append({"path": p, "size": n, "hash": h, "algo": algo})
        except OSError as e:
            out.append({"path": p, "error": str(e)})
    return {"files": out}


# --------------------------------------------------------------- copy, undo
def copy_plan(ops, journal_path=None, dst_root=None, on_progress=None):
    """Copy or move files: ops [{"src", "dst", "mode": "copy"|"move"}]. Never overwrites, verifies each copy by
    reading it back, journals each finished op (journal_path, JSON lines) so undo() can reverse the batch, and stops
    when the destination volume disappears (the rest: not_started). dst_root: the folder every dst must be in, and
    that must still exist before each op (pass it for a share). on_progress(done_bytes, total_bytes, op_index).
    Returns {"ops": [{"src", "dst", "mode", "status", "size", "hash", "algo", "made_dirs", ["error"]}], "ok"}."""
    plan = {"ops": [{"src": str(o["src"]), "dst": str(o["dst"]), "mode": o.get("mode", "copy")} for o in ops]}
    if dst_root is not None:
        plan["dst_root"] = str(dst_root)
    exe = binary()
    if exe is None:
        return _copy_py(plan, journal_path, on_progress)
    args = [exe, "copy", "--plan", "-"] + (["--journal", str(journal_path)] if journal_path else [])
    # never retried in Python: a half-run batch is in the journal, and running it again would only report "exists"
    try:
        p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    except OSError as e:
        raise NativeError(f"ba-native did not run: {e}") from e
    p.stdin.write(json.dumps(plan))
    p.stdin.close()
    last = None
    for line in p.stdout:          # progress lines, then the result
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if "progress" in msg:
            if on_progress:
                on_progress(msg["progress"], msg["total"], msg["op"])
        else:
            last = msg
    err = p.stderr.read()
    p.wait()
    if not isinstance(last, dict) or "error" in last:
        raise NativeError((last or {}).get("error") or f"ba-native exited {p.returncode}: {err.strip()[-500:]}")
    return last


_GONE = {"ENOTCONN", "EIO", "ESTALE", "ENODEV", "ENXIO", "EHOSTDOWN", "ENETDOWN"}


def _volume_gone(e, dst_side):
    import errno
    if dst_side and isinstance(e, FileNotFoundError):
        return True
    return errno.errorcode.get(getattr(e, "errno", None) or -1) in _GONE


class _Stop(Exception):
    def __init__(self, msg, fatal):
        super().__init__(msg)
        self.fatal = fatal


def _classify(what, e, dst_side):
    return _Stop(f"{what}: {e}", _volume_gone(e, dst_side))


def _exists(p):
    return os.path.lexists(p)


def _make_parents(dst, made):
    missing, p = [], Path(dst).parent
    while str(p) not in ("", ".") and not _exists(p):
        missing.append(p)
        if p.parent == p:
            break
        p = p.parent
    for d in reversed(missing):
        try:
            os.mkdir(d)
            made.append(str(d))
        except FileExistsError:
            pass
        except OSError as e:
            raise _classify("cannot create the folder", e, True) from e


def _rename_noreplace(src, dst):
    # Python has no no-replace rename: a hard link is the atomic no-overwrite step, then the old name goes
    os.link(src, dst)
    try:
        os.unlink(src)
    except OSError:
        os.unlink(dst)
        raise


def _rename_unsupported(e):
    import errno
    codes = {getattr(errno, n, None) for n in ("EXDEV", "EPERM", "ENOTSUP", "EOPNOTSUPP", "EINVAL", "EMLINK", "ENOSYS")}
    return getattr(e, "errno", None) in codes - {None}


def _copy_verified(src, dst, algo, on_bytes=None):
    """Copy src to a new file dst, hashing on the way, read dst back and compare; (size, hash), or None if dst
    exists. dst is removed on any failure."""
    try:
        fin = open(src, "rb")
    except OSError as e:
        raise _classify("cannot open the source", e, False) from e
    with fin:
        st = os.fstat(fin.fileno())
        try:
            fout = open(dst, "xb")
        except FileExistsError:
            return None
        except OSError as e:
            raise _classify("cannot create the destination", e, True) from e
        try:
            with fout:
                h, n = _hasher(algo), 0
                while True:
                    try:
                        chunk = fin.read(BUF)
                    except OSError as e:
                        raise _classify("cannot read the source", e, False) from e
                    if not chunk:
                        break
                    h.update(chunk)
                    try:
                        fout.write(chunk)
                    except OSError as e:
                        raise _classify("cannot write the destination", e, True) from e
                    n += len(chunk)
                    if on_bytes:
                        on_bytes(len(chunk))
                try:
                    fout.flush()
                    os.fsync(fout.fileno())
                except OSError as e:
                    raise _classify("cannot flush the destination", e, True) from e
            try:
                shutil.copymode(src, dst)
                os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))
            except OSError:
                pass                    # some shares refuse times; the data still counts
            want = h.hexdigest()
            try:
                m, got = _hash_py(dst, algo)
            except OSError as e:
                raise _classify("cannot read back the destination", e, True) from e
            if m != n or got != want:
                raise _Stop("the copy read back differs from the source", False)
            return n, want
        except BaseException:
            try:
                os.unlink(dst)
            except OSError:
                pass
            raise


def _result(op, status):
    return {"src": op["src"], "dst": op["dst"], "mode": op["mode"], "status": status, "size": None, "hash": None,
            "algo": None, "made_dirs": []}


def _inside(root, p):
    root, p = Path(root), Path(p)
    return (p == root or root in p.parents) and ".." not in p.parts


def _do_op(op, dst_root, algo, on_bytes):
    r = _result(op, "failed")
    src, dst = op["src"], op["dst"]
    try:
        if dst_root is not None:
            if not os.path.isdir(dst_root):
                raise _Stop(f"the destination folder is not reachable: {dst_root}", True)
            if not _inside(dst_root, dst):
                raise _Stop("the destination is outside the destination folder", False)
        try:
            st = os.stat(src)
        except OSError as e:
            raise _classify("cannot read the source", e, False) from e
        import stat as _stat
        if not _stat.S_ISREG(st.st_mode):
            raise _Stop("the source is not a file", False)
        if _exists(dst):
            r["status"] = "exists"
            return r, False
        _make_parents(dst, r["made_dirs"])
        if op["mode"] == "move":
            try:
                _rename_noreplace(src, dst)
            except FileExistsError:
                r["status"] = "exists"
                return r, False
            except OSError as e:
                if not _rename_unsupported(e):
                    raise _classify("cannot move", e, True) from e
            else:
                size = os.stat(dst).st_size
                if size != st.st_size:
                    _rename_noreplace(dst, src)
                    raise _Stop("the moved file has a different size; moved back", False)
                r.update(status="moved", size=size)
                on_bytes(size)
                return r, False
        got = _copy_verified(src, dst, algo, on_bytes)
        if got is None:
            r["status"] = "exists"
            return r, False
        r.update(status="copied", size=got[0], hash=got[1], algo=algo)
        if op["mode"] == "move":
            try:
                os.unlink(src)
                r["status"] = "moved"
            except OSError as e:
                r["error"] = f"copied, but the source could not be removed: {e}"
        return r, False
    except _Stop as s:
        r["status"] = "failed"
        r["error"] = str(s)
        return r, s.fatal
    except OSError as e:
        s = _classify("cannot copy", e, True)
        r["status"] = "failed"
        r["error"] = str(s)
        return r, s.fatal


def _journal_write(f, r):
    if f is None:
        return
    f.write(json.dumps(r, separators=(",", ":")) + "\n")
    f.flush()
    os.fsync(f.fileno())


def _copy_py(plan, journal_path, on_progress):
    algo = _py_algo()
    jf = None
    if journal_path:
        Path(journal_path).parent.mkdir(parents=True, exist_ok=True)
        jf = open(journal_path, "a")
    try:
        total = 0
        for o in plan["ops"]:
            try:
                total += os.stat(o["src"]).st_size
            except OSError:
                pass
        state = {"done": 0, "last": 0}
        out, stopped = [], False
        for i, op in enumerate(plan["ops"]):
            if stopped:
                out.append(_result(op, "not_started"))
                continue
            if on_progress:
                on_progress(state["done"], total, i)

            def on_bytes(k, i=i):
                state["done"] += k
                if on_progress and state["done"] - state["last"] >= 8 << 20:
                    state["last"] = state["done"]
                    on_progress(state["done"], total, i)
            r, fatal = _do_op(op, plan.get("dst_root"), algo, on_bytes)
            _journal_write(jf, r)
            out.append(r)
            stopped = fatal
        if on_progress:
            on_progress(state["done"], total, len(plan["ops"]))
    finally:
        if jf:
            jf.close()
    ok = all(r["status"] in ("copied", "moved", "exists") and "error" not in r for r in out)
    return {"ops": out, "ok": ok}


def read_journal(journal_path):
    """The journal's ops; a torn last line (a crash while writing it) is ignored."""
    out = []
    with open(journal_path) as f:
        for line in f:
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict) and {"src", "dst", "mode", "status"} <= set(r):
                out.append(r)
    return out


def undo(journal_path):
    """Reverse a journal, last op first: a copy is removed if it still hashes as copied (else left: "changed"); a
    move goes back to its source unless something is there now ("src_exists"); folders the batch made are removed
    when empty. {"ops": [... with the undo status ...], "ok": bool}."""
    if available():
        return _run(["undo", "--journal", str(journal_path)])
    out = [_undo_one(e) for e in reversed(read_journal(journal_path))]
    return {"ops": out, "ok": not any(r["status"] in ("changed", "src_exists", "failed") for r in out)}


def _undo_one(e):
    r = {"src": e["src"], "dst": e["dst"], "mode": e["mode"], "status": e["status"], "size": e.get("size"),
         "hash": e.get("hash"), "algo": e.get("algo"), "made_dirs": list(e.get("made_dirs") or [])}
    src, dst = e["src"], e["dst"]
    try:
        if e["status"] == "copied":
            if not _exists(dst):
                r["status"] = "missing"
            else:
                try:
                    _, got = _hash_py(dst, e.get("algo"))
                except NativeError as x:
                    r.update(status="failed", error=f"cannot verify: {x}")
                else:
                    if got == e.get("hash"):
                        os.unlink(dst)
                        r["status"] = "removed"
                    else:
                        r["status"] = "changed"     # edited since: it is the scientist's file now
        elif e["status"] == "moved":
            if not _exists(dst):
                r["status"] = "missing"
            elif _exists(src):
                r["status"] = "src_exists"
            else:
                Path(src).parent.mkdir(parents=True, exist_ok=True)
                try:
                    _rename_noreplace(dst, src)
                    r["status"] = "restored"
                except FileExistsError:
                    r["status"] = "src_exists"
                except OSError as x:
                    if not _rename_unsupported(x):
                        raise
                    try:
                        got = _copy_verified(dst, src, _py_algo())
                    except _Stop as s:
                        r.update(status="failed", error=str(s))
                    else:
                        if got is None:
                            r["status"] = "src_exists"
                        else:
                            os.unlink(dst)
                            r["status"] = "restored"
        else:
            r["status"] = "skipped"
    except OSError as x:
        r.update(status="failed", error=str(x))
    for d in reversed(e.get("made_dirs") or []):
        try:
            os.rmdir(d)             # only succeeds when empty, which is the point
        except OSError:
            pass
    return r
