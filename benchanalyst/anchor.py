"""Anchoring a finished run outside its own folder, so a consistent rewrite of the whole ledger shows.

The ledger (trace.py) is hash-chained, which catches an edited or removed line. Someone with write access to the run
folder could still rewrite every line consistently. At finish the run is therefore anchored twice outside the folder:

- `<home>/anchors.jsonl`  one line per finished run on this installation, append-only and hash-chained like the
                          ledger: {seq, run, run_id, ledger_head, ledger_entries, inputs_sha256, writes_head,
                          writes_entries, time, signature, prev, hash};
- `<home>/anchor.key`     a per-installation secret (created 0600 on first use, never copied into a run folder);
                          each record is signed with HMAC-SHA256 under it.

The run keeps a copy of its signed record in `<run>/anchor.json`. The audit (audit.py) checks the ledger and write log
against the record, the record against the installation's anchors log, and the signature when the key is here (the
same installation). `bioanalyst audit --export-anchor RUN` prints the signed record, to keep somewhere else as well
(the lab database, a notebook entry, a commit).

    home_dir() -> Path                           BIOANALYST_HOME, set_home(), the app's home, or ~/.bioanalyst
    anchor_run(run_dir, home=None) -> dict       at finish: the signed record (also written to anchor.json)
    check(run_dir, home=None, exported=None)     the audit's checks: {"status", "problems", "reviews", "notes", ...}
"""

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import uuid
from pathlib import Path

from . import trace as T

ANCHORS = "anchors.jsonl"
KEY = "anchor.key"
RUN_ANCHOR = "anchor.json"
RECORD_FIELDS = ("run", "run_id", "ledger_head", "ledger_entries", "inputs_sha256", "writes_head", "writes_entries",
                 "time")
_HOME = [None]
_LOCK = threading.Lock()


def set_home(home):
    _HOME[0] = Path(home).expanduser() if home else None


def home_dir(home=None) -> Path:
    """Where the anchors log and the key live: the given folder, BIOANALYST_HOME, set_home(), the web app's home
    (extensions.set_home), else ~/.bioanalyst."""
    if home:
        return Path(home).expanduser()
    if os.environ.get("BIOANALYST_HOME"):
        return Path(os.environ["BIOANALYST_HOME"]).expanduser()
    if _HOME[0] is not None:
        return _HOME[0]
    try:
        from .extensions import home_dir as ext_home
        h = ext_home()
        if h is not None:
            return Path(h)
    except Exception:  # noqa: BLE001
        pass
    return Path("~/.bioanalyst").expanduser()


# ------------------------------------------------------------------ the key
def key_id(key: bytes) -> str:
    """A public fingerprint of the key (to tell 'another installation' from 'a wrong signature')."""
    return hashlib.sha256(b"bioanalyst-anchor-key-id:" + key).hexdigest()[:16]


def load_key(home=None, create=False):
    """The installation's signing key (bytes), created 0600 on first use when create is True; None if absent."""
    p = home_dir(home) / KEY
    if p.exists():
        try:
            return bytes.fromhex(p.read_text().strip())
        except (OSError, ValueError):
            return None
    if not create:
        return None
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:                       # created by another run at the same moment
        return load_key(home)
    with os.fdopen(fd, "w") as f:
        f.write(secrets.token_hex(32) + "\n")
    return load_key(home)


def sign(key: bytes, record: dict) -> str:
    return hmac.new(key, T.canon({k: record.get(k) for k in RECORD_FIELDS}).encode(), hashlib.sha256).hexdigest()


# ------------------------------------------------------------------ the record
def _chain_state(path):
    """(entries, head hash) of a hash-chained JSON-lines file."""
    entries, _ = T.read_jsonl(path)
    return len(entries), (entries[-1].get("hash", "") if entries else "")


def record_for(run_dir, run_id=None) -> dict:
    run = Path(run_dir).resolve()
    n_led, head = T.ledger_head(run)
    n_w, w_head = _chain_state(run / T.WRITES)
    inp = run / T.INPUTS
    return {"run": str(run), "run_id": run_id or uuid.uuid4().hex,
            "ledger_head": head, "ledger_entries": int(n_led),
            "inputs_sha256": T.sha256_file(inp) if inp.exists() else None,
            "writes_head": w_head, "writes_entries": n_w,
            "time": time.strftime("%Y-%m-%dT%H:%M:%S%z")}


class _FileLock:
    """An exclusive lock on <home>/anchors.jsonl.lock across processes (fcntl where there is one) and threads."""

    def __init__(self, path):
        self.path = Path(str(path) + ".lock")
        self.f = None

    def __enter__(self):
        _LOCK.acquire()
        try:
            import fcntl
            self.f = open(self.path, "a")
            fcntl.flock(self.f, fcntl.LOCK_EX)
        except (ImportError, OSError):
            self.f = None
        return self

    def __exit__(self, *exc):
        try:
            if self.f is not None:
                import fcntl
                fcntl.flock(self.f, fcntl.LOCK_UN)
                self.f.close()
        finally:
            _LOCK.release()


def anchor_run(run_dir, home=None) -> dict:
    """Sign the run's current ledger head, write-log head and inputs.json checksum, append the record to the
    installation's anchors log and write it to <run>/anchor.json. A run finished again gets a new record (same run_id),
    chained after the old one. Returns the record as written to anchor.json."""
    run = Path(run_dir).resolve()
    old = _read_json(run / RUN_ANCHOR) or {}
    rec = record_for(run, old.get("run_id"))
    h = home_dir(home)
    key = load_key(h, create=True)
    rec["signature"] = sign(key, rec)
    log = h / ANCHORS
    with _FileLock(log):
        entries, _ = T.read_jsonl(log)
        seq = int(entries[-1].get("seq") or len(entries)) if entries else 0
        prev = entries[-1].get("hash", "") if entries else ""
        e = {"seq": seq + 1, **{k: rec[k] for k in RECORD_FIELDS}, "signature": rec["signature"], "prev": prev}
        e["hash"] = T.entry_hash(e)
        with open(log, "a") as f:
            f.write(json.dumps(e, separators=(",", ":"), ensure_ascii=False) + "\n")
    out = {**rec, "key_id": key_id(key), "anchors_log": str(log), "anchor_seq": e["seq"], "anchor_hash": e["hash"]}
    (run / RUN_ANCHOR).write_text(json.dumps(out, indent=1))
    return out


def _read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError):
        return None


def export(run_dir) -> dict | None:
    """The run's signed record, to keep outside this computer (bioanalyst audit --export-anchor RUN)."""
    return _read_json(Path(run_dir) / RUN_ANCHOR)


# ------------------------------------------------------------------ the audit's checks
def _head_at(entries, n):
    """The hash of the n-th entry (1-based) of a chained log, None when it has fewer."""
    if n <= 0:
        return ""
    return entries[n - 1].get("hash", "") if len(entries) >= n else None


def _cited_ids(run):
    p = run / T.REPORT_SOURCE
    if not p.exists():
        return set()
    import re
    return set(re.findall(r"\[\[([^\]|]+)", p.read_text(errors="replace")))


def check(run_dir, home=None, exported=None) -> dict:
    """Check a run against its anchor. Returns {"present", "fail": [...], "review": [...], "note": [...], ...}.
    exported: a record kept elsewhere (bioanalyst audit --export-anchor), checked like the anchors log entry."""
    run = Path(run_dir).resolve()
    res = {"present": False, "fail": [], "review": [], "note": []}
    rec = _read_json(run / RUN_ANCHOR)
    if not rec:
        res["review"].append("no anchor.json: the ledger head was not anchored outside the run folder at finish (a run "
                             "made before anchoring, or not finished), so a consistent rewrite of the whole ledger "
                             "would not show.")
        return res
    res["present"] = True
    res["run_id"] = rec.get("run_id")
    # 1. the run's logs against the record
    entries, _ = T.read_jsonl(run / T.LEDGER)
    n = int(rec.get("ledger_entries") or 0)
    at = _head_at(entries, n)
    if at != (rec.get("ledger_head") or ""):
        res["fail"].append("ledger head not the one anchored at finish: the ledger was rewritten after the run "
                           f"finished (anchored entry {n} has hash {str(rec.get('ledger_head'))[:16]}, the ledger "
                           + ("has fewer entries" if at is None else f"has {str(at)[:16]}") + ").")
    elif len(entries) > n:
        later = {e.get("id") for e in entries[n:]}
        cited = later & _cited_ids(run)
        msg = (f"{len(entries) - n} results were stored after the run was anchored at finish (not anchored)"
               + (f"; the report cites {len(cited)} of them: {', '.join(sorted(cited)[:6])}" if cited else "") + ".")
        (res["review"] if cited else res["note"]).append(msg)
    wentries, _ = T.read_jsonl(run / T.WRITES)
    wn = int(rec.get("writes_entries") or 0)
    wat = _head_at(wentries, wn)
    if wat != (rec.get("writes_head") or ""):
        res["fail"].append("write log head not the one anchored at finish: writes.jsonl was rewritten after the run "
                           "finished.")
    elif len(wentries) > wn:
        res["note"].append(f"{len(wentries) - wn} output writes were logged after the anchor at finish.")
    inp = run / T.INPUTS
    now = T.sha256_file(inp) if inp.exists() else None
    if rec.get("inputs_sha256") != now:
        res["fail"].append("inputs.json is not the one anchored at finish: the input checksums were rewritten.")
    # 2. the record against the installation's anchors log
    h = home_dir(home)
    key = load_key(h)
    log = h / ANCHORS
    same_install = key is not None and rec.get("key_id") == key_id(key)
    lentries, lbad = T.read_jsonl(log)
    broken, _ = T.check_chain(lentries, lbad)
    if broken and same_install:
        res["review"].append(f"the installation's anchors log ({log}) has a broken hash chain at "
                             f"{len(broken)} entries.")
    mine = [e for e in lentries if e.get("run_id") == rec.get("run_id")]
    entry = next((e for e in mine if e.get("hash") == rec.get("anchor_hash")), None)
    if entry is None and mine:
        entry = mine[-1]
    fields = {k: rec.get(k) for k in RECORD_FIELDS}
    if entry is not None:
        res["log_entry"] = entry.get("seq")
        if {k: entry.get(k) for k in RECORD_FIELDS} != fields or entry.get("signature") != rec.get("signature"):
            res["fail"].append("anchor.json differs from this run's entry in the installation's anchors log: the "
                               "run's anchor was rewritten.")
        elif entry.get("hash") != rec.get("anchor_hash"):
            res["note"].append("the run was anchored again after the record in anchor.json.")
    elif same_install:
        res["fail"].append(f"this run's anchor is not in the installation's anchors log ({log}), although it was "
                           "signed with this installation's key: the anchor or the log was rewritten.")
    else:
        res["note"].append("the run was anchored on another installation (its anchors log is not here); checked "
                           "anchor.json against the run only.")
    # 3. the signature
    if key is None:
        res["note"].append("the signing key is not on this computer (the run was anchored on another installation): "
                           "the signature was not checked" + (", only the anchors log entry." if entry else "."))
    elif rec.get("key_id") != key_id(key):
        res["note"].append("the run was signed with another installation's key: the signature cannot be checked "
                           "here.")
    elif not hmac.compare_digest(sign(key, fields), str(rec.get("signature") or "")):
        res["fail"].append("the anchor's signature does not match its record: anchor.json was edited.")
    else:
        res["signature_ok"] = True
    # 4. a record kept elsewhere
    if exported:
        if {k: exported.get(k) for k in RECORD_FIELDS} != fields or exported.get("signature") != rec.get("signature"):
            res["fail"].append("anchor.json differs from the exported anchor record given with --anchor.")
        else:
            res["note"].append("anchor.json matches the exported anchor record.")
    return res
