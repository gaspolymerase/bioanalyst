"""Data-point tracing: where every number in a run's output files came from.

Four records are kept next to a run, all written by the harness, never by the model:

- `inputs.json`   the data files the analysis read (relative path, size, sha256), written when the run starts;
- `ledger.jsonl`  one line per artifact write (ArtifactStore._put), hash-chained: each entry carries the hash of the
                  one before it, so an edit to an old entry, or to artifacts.json after the fact, shows;
- `writes.jsonl`  one line per tool call that wrote output files: the tool, its arguments as called (after the
                  scientist's pinned settings), and each file's sha256, rows and columns;
- `trace.json`    trace_outputs(): every numeric cell of every CSV/TSV output, classified as
                    traced         equal (at the precision written) to a stored number or a cell of a stored table,
                                   after the transforms the writer call recorded for that column (|mul:100, |round:2)
                    traced_custom  equal only to values stored by custom steps (code written during the analysis)
                    input          equal to a number in the input data files (a dose from the plate map, a count)
                    label          an identifier or design value (lane 3, a dose the sheet names), not a result
                    computed       written by an assay's write tool from what it computed but did not store (a
                                   dF/F matrix), in a file unchanged since: real output, but it cannot be cross-checked
                    untraced       equal to nothing stored: possibly typed by the model, or edited after writing.

    write_input_manifest(data_dir, out_dir) -> dict      at the start of a run
    input_findings(out_dir, data_dir) -> [Finding]       trace.input_modified (block), trace.input_added (warn)
    Ledger(run_dir).append(artifact)                     called by ArtifactStore._put
    begin_call(ws, name) / end_call(ws, tc, name, args, is_error)   around every tool call (tools.execute)
    trace_outputs(run_dir, data_dir=None, sheet_text=None) -> dict  (writes trace.json)

audit.py checks all of this again on a finished run, without trusting anything the run wrote about itself.
"""

import contextvars
import csv
import hashlib
import json
import math
import re
import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd

INPUTS = "inputs.json"
LEDGER = "ledger.jsonl"
WRITES = "writes.jsonl"
TRACE = "trace.json"
REPORT_SOURCE = "report_source.md"     # the report as the model wrote it, with [[artifact_id]] citations
FILES = (INPUTS, LEDGER, WRITES, TRACE, REPORT_SOURCE, "audit.json", "AUDIT.md", "anchor.json")
CUSTOM_PREFIX = "custom/"
TABLE_SUFFIXES = (".csv", ".tsv")
INPUT_TABLE_SUFFIXES = (".csv", ".tsv", ".txt")
MAX_INPUT_TABLE_BYTES = 20 * 1024 ** 2    # input tables larger than this are hashed but not indexed for tracing
MAX_UNTRACED_LISTED = 200                 # per file, in trace.json
FINISH_REFUSALS = 1                       # finish refusals for untraced output values (then accepted and listed)
CLASSES = ("traced", "traced_custom", "input", "label", "computed", "untraced")
# writers whose every value must be a stored one (they copy stored values); other write tools compute their tables
# from the session (a calcium dF/F matrix, a count table), so a value of theirs that matches nothing stored is
# `computed`, not `untraced`, as long as the file is unchanged since the tool wrote it and no constant was typed
COPYING_WRITERS = {"write_values_csv", "write_stored_table", "write_metrics_csv"}

# the tool call running now (set by begin_call), so a ledger entry names its tool when the provenance does not
CURRENT = contextvars.ContextVar("benchanalyst_trace_call", default=None)


# ------------------------------------------------------------------ helpers
def sha256_file(path, chunk=1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


def jsonable(o):
    """o with NaN/inf as None and numpy scalars as Python ones (canonical JSON must not depend on the float type)."""
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        return [jsonable(v) for v in o]
    if isinstance(o, (np.bool_, bool)):
        return bool(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (float, np.floating)):
        f = float(o)
        return f if math.isfinite(f) else None
    if o is None or isinstance(o, (str, int)):
        return o
    return str(o)


def canon(o) -> str:
    return json.dumps(jsonable(o), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def entry_hash(entry) -> str:
    """The hash of a ledger entry: sha256 of its canonical JSON without the `hash` field (prev is included)."""
    return hashlib.sha256(canon({k: v for k, v in entry.items() if k != "hash"}).encode()).hexdigest()


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def read_jsonl(path):
    """The entries of a JSON-lines file, and the line numbers that do not parse."""
    out, bad = [], []
    p = Path(path)
    if not p.exists():
        return out, bad
    for i, line in enumerate(p.read_text(errors="replace").splitlines(), 1):
        if not line.strip():
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            bad.append(i)
    return out, bad


# ----------------------------------------------------------- input manifest
def input_manifest(data_dir, out_dir=None) -> dict:
    """Every data file of the analysis (datafiles.data_files: not hidden files, not BenchAnalyst's own folder, not the
    run's folder when it sits inside the data folder), with size, mtime and sha256."""
    from .datafiles import data_files
    root = Path(data_dir).resolve()
    out = Path(out_dir).resolve() if out_dir else None
    files = []
    for p in data_files(root):
        rp = p.resolve()
        if out is not None and (rp == out or out in rp.parents):
            continue
        try:
            st = p.stat()
            files.append({"path": str(p.relative_to(root)), "size": st.st_size, "mtime_ns": st.st_mtime_ns,
                          "sha256": sha256_file(p)})
        except OSError:
            continue
    return {"data_dir": str(root), "time": _now(), "files": files}


def write_input_manifest(data_dir, out_dir, when="start") -> dict:
    """Write <out_dir>/inputs.json (at the start of a run, before the model's first step; at finish for analyses
    started another way, which then cannot show changes made during the analysis)."""
    m = {**input_manifest(data_dir, out_dir), "written_at": when}
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    (Path(out_dir) / INPUTS).write_text(json.dumps(m, indent=1))
    return m


def compare_inputs(manifest, data_dir=None, out_dir=None, rehash=True) -> dict:
    """{changed, removed, added, unchanged}: the files now against the manifest. rehash=False re-hashes only files whose
    size or mtime differ (the cheap check finish runs); rehash=True hashes every file (the audit)."""
    root = Path(data_dir or manifest.get("data_dir") or ".")
    then = {f["path"]: f for f in manifest.get("files", [])}
    now = {}
    from .datafiles import data_files
    out = Path(out_dir).resolve() if out_dir else None
    for p in data_files(root):
        rp = p.resolve()
        if out is not None and (rp == out or out in rp.parents):
            continue
        now[str(p.relative_to(root))] = p
    changed, removed, unchanged = [], [], 0
    for rel, f in then.items():
        p = now.get(rel)
        if p is None:
            removed.append(rel)
            continue
        try:
            st = p.stat()
        except OSError:
            removed.append(rel)
            continue
        if not rehash and st.st_size == f.get("size") and st.st_mtime_ns == f.get("mtime_ns"):
            unchanged += 1
            continue
        if st.st_size != f.get("size") or sha256_file(p) != f.get("sha256"):
            changed.append(rel)
        else:
            unchanged += 1
    added = sorted(set(now) - set(then))
    return {"changed": sorted(changed), "removed": sorted(removed), "added": added, "unchanged": unchanged}


def input_findings(out_dir, data_dir=None, rehash=False):
    """trace.input_modified (block) for data files changed or removed since the run started; trace.input_added (warn)
    for files that appeared. [] when the run has no inputs.json."""
    from .findings import Finding
    p = Path(out_dir) / INPUTS
    if not p.exists():
        return []
    try:
        man = json.loads(p.read_text())
    except (OSError, json.JSONDecodeError):
        return [Finding("trace.input_modified", "block", "inputs.json, the list of data files and their checksums "
                        "written when the analysis started, cannot be read; the inputs cannot be checked.", [], {})]
    d = compare_inputs(man, data_dir, out_dir, rehash=rehash)
    out = []
    bad = d["changed"] + d["removed"]
    if bad:
        what = "; ".join([f"{x} changed" for x in d["changed"]] + [f"{x} removed" for x in d["removed"]])
        out.append(Finding("trace.input_modified", "block",
                           f"Data files differ from when the analysis started ({what}). Results computed before the "
                           "change no longer match the files: restore the original files and re-run, or start a new "
                           "analysis on the new files.", bad[:20], {"changed": d["changed"], "removed": d["removed"]}))
    if d["added"]:
        out.append(Finding("trace.input_added", "warn",
                           f"{len(d['added'])} file(s) appeared in the data folder during the analysis "
                           f"({', '.join(d['added'][:6])}). They are not in inputs.json, so results that use them "
                           "cannot be traced to a checked input: say where they came from, or remove them and re-run.",
                           d["added"][:20], {"added": d["added"]}))
    return out


# ------------------------------------------------------------------- ledger
class Ledger:
    """Append-only, hash-chained log of artifact writes (<run>/ledger.jsonl). One line per write, overwrites included:
    {seq, time, id, kind, value | sha256, unit, path, tool, call, prev, hash}."""

    def __init__(self, run_dir):
        self.path = Path(run_dir) / LEDGER
        self._seq = None
        self._prev = None
        self._lock = threading.Lock()

    def __getstate__(self):           # copies (the bench's snapshot of a workspace) re-read the tail of their file
        return {"path": self.path}

    def __setstate__(self, state):
        self.path, self._seq, self._prev, self._lock = state["path"], None, None, threading.Lock()

    def _tail(self):
        """(seq, hash) of the file's last entry: read from its last 64 KB, or the whole file when that line is longer."""
        if not self.path.exists():
            return 0, ""
        with open(self.path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 65536))
            chunk = f.read()
            lines = [ln for ln in chunk.splitlines() if ln.strip()]
            if size > 65536 and len(lines) < 2:
                f.seek(0)
                lines = [ln for ln in f.read().splitlines() if ln.strip()]
        for ln in reversed(lines):
            try:
                e = json.loads(ln)
                return int(e.get("seq", 0)), e.get("hash", "")
            except (json.JSONDecodeError, ValueError, AttributeError):
                continue      # a damaged last line: the chain continues from the entry before (the audit flags it)
        return 0, ""

    def append(self, a, run_dir=None):
        with self._lock:
            if run_dir is not None and Path(run_dir) / LEDGER != self.path:   # the store moved to another folder
                self.path, self._seq = Path(run_dir) / LEDGER, None
            # the file's own last entry, not a cached one: another store on the same folder (a copy of the workspace,
            # the app adding a result) may have appended since
            self._seq, self._prev = self._tail()
            prov = a.provenance if isinstance(a.provenance, dict) else {}
            cur = CURRENT.get() or {}
            e = {"seq": self._seq + 1, "time": round(time.time(), 3), "id": a.id, "kind": a.kind,
                 "unit": a.unit or "", "tool": prov.get("tool") or cur.get("tool") or "",
                 "call": cur.get("call")}
            if a.kind in ("table", "figure"):
                fp = self.path.parent / a.path if a.path else None
                e["path"] = a.path
                e["sha256"] = sha256_file(fp) if fp is not None and fp.exists() else None
            elif a.kind == "number":
                e["value"] = jsonable(a.value)
            else:
                e["value"] = None if a.value is None else str(a.value)
            e["prev"] = self._prev
            e["hash"] = entry_hash(e)
            with open(self.path, "a") as f:
                f.write(json.dumps(e, separators=(",", ":"), ensure_ascii=False) + "\n")
            self._seq, self._prev = e["seq"], e["hash"]
            return e


def check_chain(entries, bad_lines=()):
    """([problems], head hash) of a hash-chained JSON-lines log (ledger.jsonl, writes.jsonl): each entry's hash must
    match its content, its prev the hash of the entry before, its seq one more than the one before."""
    broken = [{"line": n, "problem": "not valid JSON"} for n in bad_lines]
    prev, seq = "", 0
    for e in entries:
        problems = []
        if e.get("hash") != entry_hash(e):
            problems.append("hash does not match the entry (edited)")
        if e.get("prev", "") != prev:
            problems.append("prev does not match the entry before (a line was removed, inserted or reordered)")
        if e.get("seq") != seq + 1:
            problems.append(f"seq {e.get('seq')} after {seq}")
        if problems:
            broken.append({"seq": e.get("seq"), "id": e.get("id") or e.get("tool"), "problem": "; ".join(problems)})
        prev, seq = e.get("hash", ""), e.get("seq") if isinstance(e.get("seq"), int) else seq + 1
    return broken, prev


def ledger_head(run_dir):
    """(seq, hash) of the ledger's last entry, (0, '') when there is none."""
    return Ledger(run_dir)._tail()


def check_ledger(run_dir, store=None) -> dict:
    """The ledger's chain and its agreement with artifacts.json.
    broken: entries whose hash, prev link or seq is wrong (an edited or deleted line); edited: artifacts whose value in
    artifacts.json (or whose table/figure file) differs from their last ledger entry; unlogged: artifacts with no
    ledger entry; removed: ids the ledger has that artifacts.json no longer has (tools drop superseded values)."""
    from .artifacts import ArtifactStore
    run = Path(run_dir)
    p = run / LEDGER
    if not p.exists():
        return {"present": False}
    entries, bad_lines = read_jsonl(p)
    broken, prev = check_chain(entries, bad_lines)
    last = {e.get("id"): e for e in entries}
    store = store or ArtifactStore.load(run)
    edited, unlogged = [], []
    for aid, a in store.items.items():
        e = last.get(aid)
        if e is None:
            unlogged.append(aid)
            continue
        if e.get("kind") != a.kind:
            edited.append({"id": aid, "problem": f"kind {a.kind} in artifacts.json, {e.get('kind')} in the ledger"})
        elif a.kind == "number":
            v, w = jsonable(a.value), e.get("value")
            if not (v is None and w is None) and (v is None or w is None or float(v) != float(w)):
                edited.append({"id": aid, "problem": f"value {v} in artifacts.json, {w} when it was computed"})
        elif a.kind == "text":
            if (None if a.value is None else str(a.value)) != e.get("value"):
                edited.append({"id": aid, "problem": "text in artifacts.json differs from when it was computed"})
        else:
            fp = run / a.path if a.path else None
            now = sha256_file(fp) if fp is not None and fp.exists() else None
            if now != e.get("sha256"):
                edited.append({"id": aid, "problem": f"{a.kind} file {a.path} "
                               + ("is missing" if now is None else "changed since it was stored")})
    removed = sorted(set(last) - set(store.items))
    return {"present": True, "entries": len(entries), "head": prev, "broken": broken, "edited": edited,
            "unlogged": unlogged, "removed": removed}


# ---------------------------------------------------------------- write log
def begin_call(ws, name):
    """Called by tools.execute before a tool runs: numbers the call and marks it current (for the ledger)."""
    n = getattr(ws, "_trace_calls", 0) + 1
    ws._trace_calls = n
    return {"token": CURRENT.set({"tool": name, "call": n}), "n_out": len(getattr(ws, "outputs", []) or []),
            "call": n}


def end_call(ws, tc, name, args, is_error):
    """Called by tools.execute after a tool ran: records the output files the call wrote (writes.jsonl). Never raises."""
    try:
        CURRENT.reset(tc["token"])
    except (ValueError, LookupError):
        CURRENT.set(None)
    try:
        new = list(dict.fromkeys((getattr(ws, "outputs", []) or [])[tc["n_out"]:]))
        if new and not is_error:
            record_write(ws.out_dir, name, args, new, call=tc["call"])
    except Exception:  # noqa: BLE001 - the write log must never fail a tool call; the audit reports a missing entry
        pass


def file_info(path) -> dict:
    p = Path(path)
    info = {"name": p.name, "sha256": sha256_file(p), "size": p.stat().st_size}
    if p.suffix.lower() in TABLE_SUFFIXES:
        try:
            with open(p, newline="", errors="replace") as f:
                r = csv.reader(f, delimiter="\t" if p.suffix.lower() == ".tsv" else ",")
                header = next(r, [])
                info["columns"] = header
                info["rows"] = sum(1 for _ in r)
        except (OSError, csv.Error):
            pass
    return info


def record_write(out_dir, tool, args, names, call=None):
    out = Path(out_dir)
    p = out / WRITES
    seq, prev = 0, ""
    if p.exists():
        entries, _ = read_jsonl(p)
        if entries:
            seq, prev = int(entries[-1].get("seq", 0)), entries[-1].get("hash", "")
    files = [file_info(out / n) for n in names if (out / n).is_file()]
    e = {"seq": seq + 1, "call": call, "time": round(time.time(), 3), "tool": tool, "args": jsonable(args or {}),
         "files": files, "prev": prev}
    e["hash"] = entry_hash(e)
    with open(p, "a") as f:
        f.write(json.dumps(e, separators=(",", ":"), ensure_ascii=False, default=str) + "\n")
    return e


def _writes_from_trajectory(run):
    """Fallback for runs made before writes.jsonl: the successful calls that wrote files, read from trajectory.jsonl."""
    entries, _ = read_jsonl(run / "trajectory.jsonl")
    pending, out = [], []
    for ev in entries:
        if ev.get("event") == "assistant":
            pending = [tc.get("function", {}) for tc in ev.get("tool_calls") or []]
        elif ev.get("event") == "tool" and pending:
            fn = pending.pop(0)
            if ev.get("is_error") or fn.get("name") != ev.get("name"):
                continue
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                continue
            m = re.search(r'"wrote":\s*"([^"]+)"', ev.get("result") or "")
            if m:
                out.append({"tool": fn.get("name"), "args": args, "files": [{"name": m.group(1)}],
                            "from": "trajectory"})
    return out


def last_writes(run_dir) -> tuple[dict, str]:
    """{file name: its last write entry} and where they came from: writes.jsonl, trajectory.jsonl or meta.json."""
    run = Path(run_dir)
    entries, _ = read_jsonl(run / WRITES)
    source = WRITES
    if not entries:
        entries, source = _writes_from_trajectory(run), "trajectory.jsonl"
    out = {}
    for e in entries:
        for f in e.get("files") or []:
            out[f["name"]] = {**e, "file": f}
    if not out:
        try:
            meta = json.loads((run / "meta.json").read_text())
            out = {n: {"tool": None, "args": {}, "file": {"name": n}} for n in meta.get("outputs") or []}
            source = "meta.json"
        except (OSError, json.JSONDecodeError):
            source = "none"
    return out, source


# ------------------------------------------------------------------ tracing
_NUM_TEXT = re.compile(r"^\s*([-+]?)(\d*)(?:\.(\d*))?(?:[eE]([-+]?\d+))?\s*$")


def _tolerance(texts: pd.Series, values: np.ndarray) -> np.ndarray:
    """Half a unit in the last written digit of each cell (`12.35` -> 0.005, `1.2e-05` -> 5e-07), plus float noise."""
    parts = texts.str.extract(_NUM_TEXT)
    dec = parts[2].fillna("").str.len().to_numpy(dtype=float)
    exp = pd.to_numeric(parts[3], errors="coerce").fillna(0).to_numpy(dtype=float)
    tol = 0.5 * np.power(10.0, exp - dec)
    return tol + 1e-9 * np.abs(values) + 1e-12


class Pool:
    """Values from many sources, sorted, so a whole column is matched with two binary searches."""

    def __init__(self):
        self._vals, self._src = [], []
        self.vals = np.array([])
        self.src = np.array([], dtype=object)

    def add(self, values, source):
        v = np.asarray(pd.to_numeric(pd.Series(values), errors="coerce"), dtype=float)
        v = v[np.isfinite(v)]
        if len(v):
            self._vals.append(v)
            self._src.append(np.full(len(v), source, dtype=object))

    def build(self):
        if self._vals:
            v, s = np.concatenate(self._vals), np.concatenate(self._src)
            o = np.argsort(v, kind="stable")
            self.vals, self.src = v[o], s[o]
        self._vals, self._src = [], []
        return self

    def __len__(self):
        return len(self.vals)

    def match(self, lo, hi):
        """(hit mask, first source per hit or None) for intervals [lo, hi]."""
        if not len(self.vals):
            return np.zeros(len(lo), bool), np.full(len(lo), None, dtype=object)
        i = np.searchsorted(self.vals, lo, "left")
        j = np.searchsorted(self.vals, hi, "right")
        hit = j > i
        src = np.full(len(lo), None, dtype=object)
        src[hit] = self.src[np.minimum(i[hit], len(self.vals) - 1)]
        return hit, src


def _spec_pairs(columns):
    """[(output column, field spec)] from a writer's `columns` argument (list, dict or its JSON text)."""
    if isinstance(columns, str):
        t = columns.strip()
        if t[:1] in "{[":
            try:
                columns = json.loads(t)
            except ValueError:
                return []
        else:
            columns = [c.strip() for c in t.split(",") if c.strip()]
    if isinstance(columns, dict):
        columns = [columns]
    pairs = []
    for c in columns or []:
        if isinstance(c, dict):
            pairs += [(str(k), str(v)) for k, v in c.items()]
        elif c is not None:
            pairs.append((str(c).split("|", 1)[0].strip(), str(c)))
    return pairs


def column_specs(tool, args) -> dict:
    """{output column: (field or None, [(op, arg), ...])} from the writer call's columns argument (tablecols syntax)."""
    if tool in ("write_metrics_csv",) or not isinstance(args, dict):
        return {}
    try:
        from .tablecols import _parse
    except ImportError:
        return {}
    out = {}
    for o, f in _spec_pairs(args.get("columns")):
        try:
            out[o] = _parse(f)
        except Exception:  # noqa: BLE001 - an unparseable spec traces like a plain column
            out[o] = (f.split("|", 1)[0].strip(), [])
    return out


def _arg(arg, store):
    """An arithmetic transform's constant: the typed X, or the stored number [[artifact_id]] (tablecols.arg_value)."""
    try:
        from types import SimpleNamespace

        from .tablecols import arg_value
        return arg_value(arg, SimpleNamespace(store=store))
    except ImportError:
        return float(arg)


def _invert(lo, hi, trs, store=None):
    """The interval a source value must lie in so that the column's transforms map it into [lo, hi]; None when the
    chain cannot be inverted (|count, |const, a constant that is not a number or a stored one)."""
    try:
        return _invert_chain(lo, hi, trs, store)
    except (ValueError, TypeError, ZeroDivisionError):
        return None


def _invert_chain(lo, hi, trs, store):
    lo, hi = lo.copy(), hi.copy()
    for op, arg in reversed(trs):
        if op in ("first", "last", "upper", "lower", "map"):
            continue
        if op == "round":
            try:
                k = int(arg or 0)
            except ValueError:
                k = 0
            lo, hi = lo - 0.5 * 10.0 ** -k, hi + 0.5 * 10.0 ** -k
        elif op == "neg":
            lo, hi = -hi, -lo
        elif op == "add":
            c = _arg(arg, store)
            lo, hi = lo - c, hi - c
        elif op in ("mul", "div"):
            c = _arg(arg, store) if op == "mul" else 1.0 / _arg(arg, store)
            lo, hi = (lo / c, hi / c) if c > 0 else (hi / c, lo / c)
        else:
            return None
    return lo, hi


def _label_helpers():
    """The identifier / result / design column patterns the writers use (colkinds.py; tools.py kept the old names)."""
    try:
        from .colkinds import DESIGN_COL, ID_COL, RESULT_COL
        return ID_COL, RESULT_COL, DESIGN_COL
    except ImportError:
        try:
            from .tools import _DESIGN_COL, _ID_COL, _RESULT_COL
            return _ID_COL, _RESULT_COL, _DESIGN_COL
        except ImportError:
            return None, None, None


def _col_key(col):
    name = re.sub(r"[^A-Za-z0-9]+", "_", str(col)).strip("_")
    return re.sub(r"([a-z])([A-Z])", r"\1_\2", name)


def _sheet_numbers(text):
    return {float(m.group(0)) for m in re.finditer(r"(?<![\w.])-?\d+(?:\.\d+)?(?![\d])", text or "")}


def _read_table(path, nrows=None):
    sep = "\t" if Path(path).suffix.lower() == ".tsv" else ","
    try:
        return pd.read_csv(path, sep=sep, dtype=str, keep_default_na=False, nrows=nrows, on_bad_lines="skip")
    except Exception:  # noqa: BLE001 - an unreadable table traces as nothing
        if Path(path).suffix.lower() == ".txt":
            try:
                return pd.read_csv(path, sep=None, engine="python", dtype=str, keep_default_na=False,
                                   on_bad_lines="skip")
            except Exception:  # noqa: BLE001
                return None
        return None


def build_pools(run_dir, data_dir=None, store=None):
    """The values outputs may come from: stored numbers, stored table cells (by column name and all together), custom
    step values, and numbers in the input tables."""
    from .artifacts import ArtifactStore
    run = Path(run_dir)
    store = store or ArtifactStore.load(run)
    numbers, tables, custom, inputs = Pool(), Pool(), Pool(), Pool()
    by_col: dict[str, Pool] = {}
    for a in store.items.values():
        is_custom = a.id.startswith(CUSTOM_PREFIX)
        if a.kind == "number":
            (custom if is_custom else numbers).add([a.value], a.id)
        elif a.kind == "table" and a.path and (run / a.path).exists():
            df = _read_table(run / a.path)
            if df is None:
                continue
            for c in df.columns:
                v = pd.to_numeric(df[c], errors="coerce")
                if not v.notna().any():
                    continue
                if is_custom:
                    custom.add(v, a.id)
                else:
                    tables.add(v, a.id)
                    by_col.setdefault(str(c).lower(), Pool()).add(v, a.id)
        elif a.kind == "text" and a.value is not None and re.fullmatch(r"\s*[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?\s*",
                                                                         str(a.value)):
            (custom if is_custom else numbers).add([a.value], a.id)
    if data_dir is not None and Path(data_dir).is_dir():
        from .datafiles import data_files
        for p in data_files(Path(data_dir)):
            if p.suffix.lower() not in INPUT_TABLE_SUFFIXES or run.resolve() in p.resolve().parents:
                continue
            try:
                if p.stat().st_size > MAX_INPUT_TABLE_BYTES:
                    continue
            except OSError:
                continue
            df = _read_table(p)
            if df is None:
                continue
            rel = "input:" + str(p.relative_to(data_dir))
            for c in df.columns:
                inputs.add(df[c], rel)
            inputs.add(pd.Series([str(c) for c in df.columns]), rel)
    for p in (numbers, tables, custom, inputs, *by_col.values()):
        p.build()
    return {"numbers": numbers, "tables": tables, "custom": custom, "inputs": inputs, "by_col": by_col,
            "store": store}


def trace_table(df, pools, spec=None, sheet_numbers=(), tool=None, keep_cells=False, computed_ok=False):
    """Classify every numeric cell of one output table. Returns {cells, counts, columns: {col: {...}}, untraced: [...]}
    and, with keep_cells, per column the (row, class, source, lo, hi) of each numeric cell (for the audit)."""
    spec = spec or {}
    id_re, result_re, design_re = _label_helpers()
    sheet = set(sheet_numbers)
    counts = {k: 0 for k in CLASSES}
    cols, untraced, cells = {}, [], {}
    for col in df.columns:
        texts = df[col].astype(str).str.strip()
        vals = pd.to_numeric(texts, errors="coerce").to_numpy(dtype=float)
        mask = np.isfinite(vals)
        if not mask.any():
            continue
        rows = np.nonzero(mask)[0]
        t, v = texts[mask], vals[mask]
        cls = np.full(len(v), "untraced", dtype=object)
        src = np.full(len(v), None, dtype=object)
        reason = np.full(len(v), "matches no stored value", dtype=object)
        field, trs = spec.get(str(col), (str(col), []))
        ops = [op for op, _ in trs]
        key = _col_key(col)
        is_result = bool(result_re and result_re.search(key))
        whole = (v == np.round(v)) & (np.abs(v) < 10000)
        if field is None or "const" in ops:            # const:X: a constant typed in the writer call
            x = next((a for op, a in trs if op == "const"), None)
            try:
                xv = float(x)
            except (TypeError, ValueError):
                xv = None
            ok = xv is not None and (xv in sheet or (bool(id_re and id_re.search(key)) and not is_result
                                                    and float(xv).is_integer()))
            cls[:] = "label" if ok else "untraced"
            reason[:] = "" if ok else f"constant typed in the {tool or 'writer'} call (const:{x})"
        else:
            if id_re is not None and not is_result and id_re.search(key):
                cls[whole] = "label"
            if design_re is not None and not is_result and design_re.search(key):
                cls[np.isin(v, list(sheet))] = "label"
            # a design-column label only because the sheet names it (checked below against the column's other cells)
            sheet_lab = (cls == "label") & np.isin(v, list(sheet)) if (
                design_re is not None and not is_result and design_re.search(key)) else np.zeros(len(v), bool)
            if "count" in ops:                          # how many items a list cell has, counted by the writer
                cls[cls == "untraced"] = "label"
            todo = cls == "untraced"
            tol = _tolerance(t, v)
            lo, hi = v - tol, v + tol
            inv = _invert(lo, hi, trs, pools.get("store"))
            lo2, hi2 = inv if inv is not None else (lo, hi)
            if todo.any():
                fpool = pools["by_col"].get(str(field or col).lower())
                steps = [(fpool, "traced"), (pools["numbers"], "traced"), (pools["tables"], "traced"),
                         (pools["custom"], "traced_custom")]
                for pool, label in steps:
                    if pool is None or not todo.any():
                        continue
                    idx = np.nonzero(todo)[0]
                    hit, s = pool.match(lo2[idx], hi2[idx])
                    if inv is not None and trs and not hit.all():   # the value as written, without the transforms
                        miss = ~hit
                        h2, s2 = pool.match(lo[idx[miss]], hi[idx[miss]])
                        hit[np.nonzero(miss)[0][h2]] = True
                        s[np.nonzero(miss)[0][h2]] = s2[h2]
                    cls[idx[hit]], src[idx[hit]], reason[idx[hit]] = label, s[hit], ""
                    todo = cls == "untraced"
                if todo.any():
                    idx = np.nonzero(todo)[0]
                    for a, b in ((lo2, hi2), (lo, hi)):
                        hit, s = pools["inputs"].match(a[idx], b[idx])
                        cls[idx[hit]], src[idx[hit]], reason[idx[hit]] = "input", s[hit], ""
                        idx = idx[~hit]
                        if not len(idx):
                            break
                    todo = cls == "untraced"
                if todo.any() and "map" in ops:
                    reason[todo] = "a number written by |map (|map relabels; it does not compute)"
                elif todo.any() and computed_ok:
                    cls[todo], src[todo], reason[todo] = "computed", f"tool:{tool}", ""
            if sheet_lab.any() and np.isin(cls, ("traced", "traced_custom")).any():
                # the column holds stored results: a number there that only the sheet names stands in for a result
                # (a pilot or published value typed in place of a failed measurement), unless it is stored too
                idx = np.nonzero(sheet_lab)[0]
                for pool, label in ((pools["numbers"], "traced"), (pools["tables"], "traced"),
                                    (pools["custom"], "traced_custom")):
                    if pool is None or not len(idx):
                        continue
                    hit, s = pool.match(lo2[idx], hi2[idx])
                    cls[idx[hit]], src[idx[hit]] = label, s[hit]
                    idx = idx[~hit]
                cls[idx], reason[idx] = "untraced", "a number the experiment sheet names, among stored results"
        c_counts = {k: int((cls == k).sum()) for k in CLASSES}
        for k in CLASSES:
            counts[k] += c_counts[k]
        srcs = pd.Series(src[src != None]).value_counts().head(3).index.tolist()  # noqa: E711
        cols[str(col)] = {"cells": int(len(v)), **{k: n for k, n in c_counts.items() if n},
                          **({"sources": srcs} if srcs else {}),
                          **({"transforms": [f"{op}:{a}" if a not in ("", None) else op for op, a in trs
                                             if op != "map"]} if trs else {})}
        bad = np.nonzero(cls == "untraced")[0]
        for i in bad[:max(0, MAX_UNTRACED_LISTED - len(untraced))]:
            untraced.append({"row": int(rows[i]) + 1, "column": str(col), "value": str(t.iloc[i]),
                             "reason": str(reason[i])})
        if keep_cells:          # (row, class, source, the interval a source value must lie in)
            if field is None or "const" in ops:
                lo2 = hi2 = v
            cells[str(col)] = list(zip(rows.tolist(), cls.tolist(), src.tolist(), lo2.tolist(), hi2.tolist()))
    out = {"cells": int(sum(counts.values())), "counts": counts, "columns": cols, "untraced": untraced}
    if keep_cells:
        out["_cells"] = cells
    return out


def trace_outputs(run_dir, data_dir=None, sheet_text=None, write=True, keep_cells=False, store=None, outputs=None):
    """Classify every numeric cell of every CSV/TSV output of a run (see the module docstring). Works on a finished run
    folder; writes <run>/trace.json unless write=False. outputs: the run's output names (default: meta.json's); those
    no logged call wrote are traced too, with no writer to vouch for them."""
    run = Path(run_dir)
    if data_dir is None:
        for f in (INPUTS, "meta.json"):
            try:
                data_dir = json.loads((run / f).read_text()).get("data_dir")
            except (OSError, json.JSONDecodeError, AttributeError):
                continue
            if data_dir:
                break
    if data_dir is not None and not Path(data_dir).is_dir():
        data_dir = None
    if sheet_text is None:
        sheet_text = (run / "sheet.md").read_text(errors="replace") if (run / "sheet.md").exists() else ""
    writes, source = last_writes(run)
    if outputs is None:
        try:
            outputs = json.loads((run / "meta.json").read_text()).get("outputs") or []
        except (OSError, json.JSONDecodeError, AttributeError):
            outputs = []
    for n in outputs:
        if n not in writes and Path(str(n)).suffix.lower() in TABLE_SUFFIXES and (run / str(n)).is_file():
            writes[str(n)] = {"tool": None, "args": {}, "file": {"name": str(n)}, "unlogged": True}
    pools = build_pools(run, data_dir, store=store)
    sheet = _sheet_numbers(sheet_text)
    files, totals = {}, {k: 0 for k in CLASSES}
    for name, w in writes.items():
        p = run / name
        info = {"tool": w.get("tool"), "write_log": "none" if w.get("unlogged") else source}
        if not p.is_file():
            files[name] = {**info, "missing": True}
            continue
        written = (w.get("file") or {}).get("sha256")
        now = sha256_file(p)
        info.update({"sha256": now, **({"sha256_written": written, "changed_since_written": now != written}
                                        if written else {})})
        if p.suffix.lower() not in TABLE_SUFFIXES:
            files[name] = info
            continue
        df = _read_table(p)
        if df is None:
            files[name] = {**info, "unreadable": True}
            continue
        tool = w.get("tool")
        # a run made before writes.jsonl has no checksum to compare: its write tool's values count as computed (the
        # audit marks such runs for review anyway)
        computed_ok = bool(tool) and tool not in COPYING_WRITERS and (now == written if written is not None
                                                                       else source != WRITES)
        res = trace_table(df, pools, column_specs(tool, w.get("args")), sheet, tool, keep_cells=keep_cells,
                          computed_ok=computed_ok)
        for k in CLASSES:
            totals[k] += res["counts"][k]
        files[name] = {**info, "rows": int(len(df)), **res}
    out = {"write_log": source, "data_dir": str(data_dir) if data_dir else None, "totals": totals,
           "files": files}
    if write:
        clean = {**out, "files": {k: {kk: vv for kk, vv in v.items() if kk != "_cells"} for k, v in files.items()}}
        (run / TRACE).write_text(json.dumps(jsonable(clean), indent=1))
    return out


def untraced_cells(trace) -> list[dict]:
    return [{"file": n, **u} for n, f in trace.get("files", {}).items() for u in f.get("untraced", [])]


def changed_outputs(trace) -> list[str]:
    return [n for n, f in trace.get("files", {}).items() if f.get("changed_since_written")]


# ------------------------------------------------------------- the report
def provenance_section(ws, trace) -> str:
    """The report's short 'Data provenance' section. Also anchors the run outside its folder (anchor.anchor_run):
    this is called once the report is accepted, so the anchored ledger head is the finished run's."""
    t = trace.get("totals", {})
    n_files = sum(1 for f in trace.get("files", {}).values() if "cells" in f)
    lines = ["## Data provenance", ""]
    lines.append(f"- {t.get('traced', 0)} numeric values in {n_files} output table(s) were traced to stored results"
                 + (f", {t.get('input', 0)} to the input data files" if t.get("input") else "")
                 + (f", {t.get('label', 0)} are identifiers or design values" if t.get("label") else "") + ".")
    if t.get("computed"):
        lines.append(f"- {t['computed']} values were computed and written by an assay's write tool without a stored "
                     "copy (unchanged since written; they cannot be cross-checked against stored results).")
    if t.get("traced_custom"):
        lines.append(f"- {t['traced_custom']} values come only from custom steps (code written during this analysis, "
                     "not validated).")
    bad = untraced_cells(trace)
    if bad:
        shown = ", ".join(f"{u['file']} row {u['row']} {u['column']}={u['value']}" for u in bad[:10])
        lines.append(f"- {t.get('untraced', len(bad))} values could not be traced to any stored result: {shown}"
                     + (" ..." if len(bad) > 10 else "") + ". Treat them as unverified.")
    changed = changed_outputs(trace)
    if changed:
        lines.append(f"- Changed after they were written: {', '.join(changed)}.")
    out = Path(ws.out_dir)
    if (out / INPUTS).exists():
        try:
            n_in = len(json.loads((out / INPUTS).read_text()).get("files", []))
        except (OSError, json.JSONDecodeError):
            n_in = 0
        lines.append(f"- Input files and their sha256 checksums: `{INPUTS}` ({n_in} files).")
    seq, head = ledger_head(out)
    if head:
        lines.append(f"- Every stored result is logged in `{LEDGER}` ({seq} entries, hash chain head `{head[:16]}`); "
                     f"the files each step wrote are in `{WRITES}`, the cell-by-cell trace in `{TRACE}`.")
    # anchored outside the run folder (anchor.py): a consistent rewrite of the whole ledger would show in the audit
    try:
        from .anchor import ANCHORS, RUN_ANCHOR, anchor_run
        a = anchor_run(out)
        lines.append(f"- The ledger head, the write log and the input checksums were signed and recorded outside this "
                     f"folder at finish (`{ANCHORS}` in this installation's BioAnalyst folder, entry {a['anchor_seq']}; "
                     f"a copy in `{RUN_ANCHOR}`).")
        from .anchor import export_findings, report_lines      # seal export: copies kept outside this computer
        lines += report_lines(a)
        if export_findings(a) and getattr(ws, "findings", None) is not None:
            ws.findings.extend(export_findings(a))              # a failed export is a warn finding, never a failure
    except Exception as e:  # noqa: BLE001 - anchoring must not lose the report; the audit says the anchor is missing
        lines.append(f"- The run could not be anchored outside its folder ({type(e).__name__}: {e}).")
    lines.append(f"- Check this run independently with `bioanalyst audit {out}` (add `--replay` to recompute every "
                 "result without the model).")
    return "\n".join(lines) + "\n"


def finish_check(ws):
    """At finish: trace the outputs written so far. Returns (trace dict, problem text or None)."""
    if not (Path(ws.out_dir) / INPUTS).exists():
        try:
            write_input_manifest(ws.data_dir, ws.out_dir, when="finish")
        except OSError:
            pass
    try:
        tr = trace_outputs(ws.out_dir, ws.data_dir, getattr(ws, "sheet_text", "") or None, store=ws.store,
                           outputs=list(getattr(ws, "outputs", []) or []))
    except Exception as e:  # noqa: BLE001 - tracing must not lose the report; the audit re-checks
        return {"error": f"{type(e).__name__}: {e}", "totals": {}, "files": {}}, None
    bad = untraced_cells(tr)
    changed = changed_outputs(tr)
    if not bad and not changed:
        return tr, None
    parts = []
    if bad:
        shown = "; ".join(f"{u['file']} row {u['row']} column {u['column']} = {u['value']} ({u['reason']})"
                          for u in bad[:12])
        parts.append(f"{tr['totals'].get('untraced', len(bad))} numeric values in the output files match no stored "
                     f"result: {shown}" + (" ..." if len(bad) > 12 else "")
                     + ". Every result in an output must come from a stored value: rewrite the file with the assay's "
                     "write tool or write_values_csv with [[artifact_id]] values, or remove the values.")
    if changed:
        parts.append(f"output files changed after they were written: {', '.join(changed)}; rewrite them with the "
                     "write tools.")
    return tr, "the data trace found problems: " + " ".join(parts)


# ------------------------------------------------------------ verifier hook
def _input_check(ws):
    """Verifier hook: data files changed, removed or added since the run's inputs.json was written."""
    out_dir = getattr(ws, "out_dir", None)
    if out_dir is None or not (Path(out_dir) / INPUTS).exists():
        return []
    try:
        return input_findings(out_dir, ws.data_dir, rehash=False)
    except Exception:  # noqa: BLE001 - a failed check must not stop verify; the audit re-checks with full hashes
        return []


def _register():
    from . import verifier
    if _input_check not in verifier.VERIFY_HOOKS:
        verifier.VERIFY_HOOKS.append(_input_check)


_register()
