"""An independent audit of a finished run: it trusts nothing the run says about itself.

    bioanalyst audit RUN_DIR [--data DIR] [--replay]        exit 0 PASS, 1 REVIEW, 2 FAIL

It re-checks, from the files alone (trace.py writes them while the analysis runs):

  (a) inputs     the data files now against inputs.json (sha256 of every file);
  (b) ledger     the ledger's hash chain, and artifacts.json (and every stored table/figure file) against the last
                 ledger entry of each artifact: a value edited after it was computed shows here; and the ledger head,
                 write log head and inputs.json against the record signed at finish and kept outside the run folder
                 (anchor.py), so a consistent rewrite of the whole ledger shows too;
  (c) outputs    each output file against the sha256 recorded when its tool wrote it (writes.jsonl, hash-chained);
  (d) trace      every numeric cell of every output table traced to a stored value (trace.trace_outputs);
  (e) report     every number in the report: citations resolved, hand-written numbers matched to stored values, and
                 report.md compared with its source rendered from the stored values now;
  (f) replay     (--replay) reproduce.py re-runs the recorded steps without the model into a temporary folder; every
                 replayed artifact is compared with the recorded one (numbers: relative 1e-6 + absolute 1e-9; tables:
                 cell by cell), and each output cell is labelled verified / traced / custom / untraced / mismatch.

Verdict: FAIL when anything is untraced, mismatched, edited, or the inputs changed; REVIEW when something could not be
checked (a run made before the trace existed, custom-step values, a replay that did not run); PASS otherwise.
Writes <run>/audit.json and <run>/AUDIT.md.
"""

import json
import math
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from . import trace as T

RTOL, ATOL = 1e-6, 1e-9
EXIT = {"PASS": 0, "REVIEW": 1, "FAIL": 2}


class _Reasons:
    def __init__(self):
        self.items = []

    def fail(self, check, text):
        self.items.append({"level": "FAIL", "check": check, "text": text})

    def review(self, check, text):
        self.items.append({"level": "REVIEW", "check": check, "text": text})

    def note(self, check, text):
        self.items.append({"level": "note", "check": check, "text": text})

    def verdict(self):
        levels = {r["level"] for r in self.items}
        return "FAIL" if "FAIL" in levels else "REVIEW" if "REVIEW" in levels else "PASS"


def _json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError):
        return default


def _short(items, n=6):
    items = list(items)
    return ", ".join(map(str, items[:n])) + (f" (+{len(items) - n} more)" if len(items) > n else "")


# ---------------------------------------------------------------- (a) inputs
def check_inputs(run, data_dir, R):
    man = _json(run / T.INPUTS)
    if man is None:
        R.review("inputs", "no inputs.json: the run was made before input checksums were recorded, so the data files "
                           "cannot be checked against what the analysis read.")
        return {"present": False}
    src = data_dir or man.get("data_dir")
    data = Path(src) if src else None           # no folder named: not the current directory
    if data is None or not data.is_dir():
        R.review("inputs", f"the data folder {data or '(not recorded)'} is not here; give it with --data to check the "
                           "input files.")
        return {"present": True, "data_dir": str(data or ""), "found": False}
    d = T.compare_inputs(man, data, out_dir=run, rehash=True)
    if d["changed"] or d["removed"]:
        R.fail("inputs", "data files differ from the ones the analysis read: "
               + _short([f"{x} changed" for x in d["changed"]] + [f"{x} missing" for x in d["removed"]]) + ".")
    if d["added"]:
        R.review("inputs", f"files not in inputs.json are in the data folder: {_short(d['added'])}.")
    if man.get("written_at") == "finish":
        R.note("inputs", "inputs.json was written at finish (this analysis was not started by the agent), so changes "
                         "made during the analysis cannot be seen.")
    return {"present": True, "data_dir": str(data), "files": len(man.get("files", [])), **d}


# ---------------------------------------------------------------- (b) ledger
def check_ledger(run, store, R):
    led = T.check_ledger(run, store)
    if not led.get("present"):
        R.review("ledger", "no ledger.jsonl: the run was made before artifact writes were logged, so stored values "
                           "cannot be checked for edits.")
        return led
    if led["broken"]:
        R.fail("ledger", f"the ledger's hash chain is broken at {len(led['broken'])} entries (edited, removed or "
               f"reordered lines): {_short(b.get('seq') or b.get('line') for b in led['broken'])}.")
    if led["edited"]:
        R.fail("ledger", f"{len(led['edited'])} stored results differ from the value logged when they were computed: "
               + _short(f"{e['id']} ({e['problem']})" for e in led["edited"]) + ".")
    if led["unlogged"]:
        R.review("ledger", f"{len(led['unlogged'])} stored results have no ledger entry: {_short(led['unlogged'])}.")
    if led["removed"]:
        R.note("ledger", f"{len(led['removed'])} results logged during the analysis were later replaced or dropped by "
                         "their tools (normal for re-runs).")
    return led


# ---------------------------------------------------------- (b2) the anchor
def check_anchor(run, R, home=None, exported=None, export_logs=None):
    """The ledger head, write log and inputs.json against the record signed at finish and kept outside the run folder
    (anchor.py): a consistent rewrite of the whole ledger shows here; and the record against its exported copies."""
    from . import anchor as A
    res = A.check(run, home=home, exported=exported, export_logs=export_logs)
    for level, items in (("fail", res["fail"]), ("review", res["review"]), ("note", res["note"])):
        for text in items:
            getattr(R, level)("anchor", text)
    return {k: v for k, v in res.items() if k not in ("fail", "review", "note")}


# --------------------------------------------------------------- (c) outputs
def check_outputs(run, R):
    entries, bad = T.read_jsonl(run / T.WRITES)
    if not entries and (run / "ledger.jsonl").exists() and not (_json(run / "meta.json", {}) or {}).get("outputs"):
        R.note("outputs", "the run wrote no output files.")      # a traced run with nothing to check here
        return {"present": False, "outputs": 0}
    if not entries:
        R.review("outputs", "no writes.jsonl: the run was made before output writes were logged, so the output files "
                            "cannot be checked for edits after they were written.")
        return {"present": False}
    broken, _ = T.check_chain(entries, bad)
    if broken:
        R.fail("outputs", f"the write log's hash chain is broken at {len(broken)} entries (edited or removed lines).")
    last = {}
    for e in entries:
        for f in e.get("files") or []:
            last[f["name"]] = (e, f)
    changed, missing = [], []
    for name, (e, f) in last.items():
        p = run / name
        if not p.is_file():
            missing.append(name)
        elif T.sha256_file(p) != f.get("sha256"):
            changed.append(name)
    if changed:
        R.fail("outputs", f"output files changed after their tool wrote them: {_short(changed)}.")
    if missing:
        R.review("outputs", f"output files in the write log are missing: {_short(missing)}.")
    meta = _json(run / "meta.json", {}) or {}
    unlogged = sorted({n for n in meta.get("outputs") or [] if n not in last})
    if unlogged:
        R.review("outputs", f"outputs named in meta.json that no logged tool call wrote: {_short(unlogged)}.")
    return {"present": True, "files": len(last), "changed": changed, "missing": missing, "unlogged": unlogged,
            "broken": broken}


# ---------------------------------------------------------------- (e) report
def _seen_numbers(run):
    from .report import numbers_in
    seen = set()
    entries, _ = T.read_jsonl(run / "trajectory.jsonl")
    for ev in entries:
        if ev.get("event") == "tool" and not ev.get("is_error"):
            seen |= numbers_in(ev.get("result") or "")
    return seen


def _report_source(run):
    p = run / T.REPORT_SOURCE
    if p.exists():
        return p.read_text(), T.REPORT_SOURCE
    entries, _ = T.read_jsonl(run / "trajectory.jsonl")
    pending, src = [], None
    for ev in entries:
        if ev.get("event") == "assistant":
            pending = [tc.get("function", {}) for tc in ev.get("tool_calls") or []]
        elif ev.get("event") == "tool" and pending:
            fn = pending.pop(0)
            if fn.get("name") == "finish" and not ev.get("is_error"):
                try:
                    src = json.loads(fn.get("arguments") or "{}").get("report")
                except json.JSONDecodeError:
                    pass
    return (src, "trajectory.jsonl") if src else (None, None)


def check_report(run, store, R):
    from . import report as rep
    rpath = run / "report.md"
    if not rpath.exists():
        R.review("report", "no report.md (the analysis did not finish).")
        return {"present": False}
    md = rpath.read_text(errors="replace")
    sheet = (run / "sheet.md").read_text(errors="replace") if (run / "sheet.md").exists() else ""
    src, where = _report_source(run)
    out = {"present": True, "source": where}
    # numbers the model saw: tool results (trajectory.jsonl keeps them cut at a length, so the findings, which tool
    # results repeat, are read from their own files too)
    seen = _seen_numbers(run) | rep.numbers_in(md.split("\n## Data-quality findings", 1)[-1] if
                                               "\n## Data-quality findings" in md else "")
    if (run / "findings.json").exists():
        seen |= rep.numbers_in((run / "findings.json").read_text(errors="replace"))
    if src is not None:
        chk = rep.check(src, store, sheet, seen)
        rendered, _ = rep.render(src, store)
        if not md.startswith(rendered):
            R.fail("report", "report.md differs from its source rendered with the stored values now: the report "
                             "text or the values it cites were changed after finish.")
            out["edited"] = True
    else:
        body = md.split("\n## Data-quality findings")[0]
        chk = rep.check(body, store, sheet, seen)
        R.review("report", "the report's source with its [[citations]] is not saved; its numbers were matched to "
                           "stored values by value only.")
    out.update({"citations": len(chk["cited"]), "missing": chk["missing"], "unsupported": chk["unsupported"],
                "matched": len(chk["matched"]), "from_tool_output": len(chk["from_tool_output"]),
                "custom": chk.get("custom", [])})
    if chk["missing"]:
        R.fail("report", f"the report cites results that are not stored: {_short(chk['missing'])}.")
    if chk["unsupported"]:
        R.fail("report", "numbers in the report match no stored result: "
               + _short(f"{u['text']} (\"{u.get('context', '')[:60]}\")" for u in chk["unsupported"]) + ".")
    if chk["from_tool_output"]:
        R.note("report", f"{len(chk['from_tool_output'])} numbers in the report match a number shown in a tool result "
                         "but are not citations of stored results.")
    if chk.get("custom"):
        R.review("report", f"the report uses {len(chk['custom'])} values from custom steps (code written during the "
                           "analysis, not validated).")
    m = re.search(r"hash chain head `([0-9a-f]{8,64})`", md)
    if m:
        entries, _ = T.read_jsonl(run / T.LEDGER)
        if not any(str(e.get("hash", "")).startswith(m.group(1)) for e in entries):
            R.fail("report", "the ledger head the report recorded at finish is not in ledger.jsonl: the ledger was "
                             "rewritten after finish.")
            out["ledger_head_found"] = False
        else:
            out["ledger_head_found"] = True
    return out


# ---------------------------------------------------------------- (f) replay
def _table_equal(a_path, b_path):
    """(equal, cells compared, cells that differ) for two stored table CSVs."""
    try:
        a, b = pd.read_csv(a_path), pd.read_csv(b_path)
    except Exception as e:  # noqa: BLE001
        return False, 0, f"unreadable: {e}"
    if list(a.columns) != list(b.columns) or a.shape != b.shape:
        return False, int(a.size), f"shape {a.shape} vs {b.shape} or other columns"
    bad = 0
    for c in a.columns:
        x, y = pd.to_numeric(a[c], errors="coerce"), pd.to_numeric(b[c], errors="coerce")
        num = x.notna() | y.notna()
        if num.any():
            xv, yv = x.to_numpy(dtype=float), y.to_numpy(dtype=float)
            ok = np.isclose(xv, yv, rtol=RTOL, atol=ATOL, equal_nan=True)
            bad += int((~ok & num.to_numpy()).sum())
        sx = [("" if pd.isna(v) else str(v)) for v in a[c][~num]]
        sy = [("" if pd.isna(v) else str(v)) for v in b[c][~num]]
        bad += sum(1 for u, w in zip(sx, sy) if u != w)
    return bad == 0, int(a.size), bad


def compare_stores(rec_run, rec_store, rep_run, rep_store):
    """{artifact id: "match" | "mismatch" | "not_replayed"} (figures are not compared), and the details."""
    status, details = {}, {}
    for aid, a in rec_store.items.items():
        if a.kind == "figure":
            continue
        b = rep_store.get(aid)
        if b is None:
            status[aid] = "not_replayed"
            continue
        if a.kind != b.kind:
            status[aid], details[aid] = "mismatch", f"kind {a.kind} vs {b.kind}"
        elif a.kind == "number":
            x, y = a.value, b.value
            same = (x is None and y is None) or (x is not None and y is not None and
                                                 bool(np.isclose(float(x), float(y), rtol=RTOL, atol=ATOL,
                                                                 equal_nan=True)))
            status[aid] = "match" if same else "mismatch"
            if not same:
                details[aid] = f"recorded {x}, replayed {y}"
        elif a.kind == "text":
            same = str(a.value) == str(b.value)
            status[aid] = "match" if same else "mismatch"
            if not same:
                details[aid] = f"recorded {str(a.value)[:60]!r}, replayed {str(b.value)[:60]!r}"
        else:
            ok, n, bad = _table_equal(Path(rec_run) / a.path, Path(rep_run) / b.path)
            status[aid] = "match" if ok else "mismatch"
            if not ok:
                details[aid] = f"{bad} of {n} cells differ" if isinstance(bad, int) else bad
    return status, details


def run_replay(run, data_dir, timeout=1800):
    """Run the run's reproduce.py into a temporary folder. Returns (replay folder or None, info dict)."""
    script = run / "reproduce.py"
    if not script.exists():
        return None, {"ok": False, "error": "no reproduce.py"}
    tmp = Path(tempfile.mkdtemp(prefix="bioanalyst-audit-"))
    out = tmp / "replay"
    info = {"folder": str(out)}
    cmd = [sys.executable, str(script), str(data_dir), str(out)]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=tmp)
        if p.returncode == 3:              # the environment differs: replay anyway, and say so
            info["environment_differs"] = True
            p = subprocess.run(cmd + ["--allow-env-change"], capture_output=True, text=True, timeout=timeout,
                               cwd=tmp)
    except subprocess.TimeoutExpired:
        return None, {**info, "ok": False, "error": f"timed out after {timeout} s"}
    info.update({"ok": p.returncode == 0, "returncode": p.returncode, "stdout_tail": p.stdout[-2000:],
                 "stderr_tail": p.stderr[-2000:]})
    return (out if p.returncode == 0 else None), info


# ------------------------------------------------------------------ cells
CELL_LABELS = ("verified", "traced", "custom", "input", "label", "computed", "untraced", "mismatch")


def replay_pools(status, rep_run, rep_store):
    """For each table the replay changed: its replayed values, so a cell taken from an unchanged part of it still
    counts as reproduced."""
    pools = {}
    for aid, st in status.items():
        b = rep_store.get(aid) if st == "mismatch" else None
        if b is None or b.kind != "table" or not b.path:
            continue
        df = T._read_table(Path(rep_run) / b.path)
        if df is not None:
            p = T.Pool()
            for c in df.columns:
                p.add(df[c], aid)
            pools[aid] = p.build()
    return pools


def label_cells(trace, status, pools=None):
    """Per output file: counts of the final cell labels, given the replay status of each source artifact."""
    pools = pools or {}
    out = {}
    for name, f in trace.get("files", {}).items():
        cells = f.get("_cells")
        if not cells:
            continue
        counts = {k: 0 for k in CELL_LABELS}
        bad = []
        for col, items in cells.items():
            for row, cls, src, lo, hi in items:
                st = status.get(src) if src else None
                if st == "mismatch" and src in pools:      # the table changed, but maybe not where this cell came from
                    hit, _ = pools[src].match(np.array([lo]), np.array([hi]))
                    st = "match" if hit[0] else "mismatch"
                if cls == "traced":
                    lab = "verified" if st == "match" else "mismatch" if st == "mismatch" else "traced"
                elif cls == "traced_custom":
                    lab = "mismatch" if st == "mismatch" else "custom"
                else:
                    lab = cls
                counts[lab] += 1
                if lab == "mismatch" and len(bad) < 50:
                    bad.append({"row": row + 1, "column": col, "source": src})
        out[name] = {"counts": {k: v for k, v in counts.items() if v}, "mismatch": bad}
    return out


# ------------------------------------------------------------------ audit
# ------------------------------------------------------------------ numbers the model chose (settings, not results)
CHOSEN_SKIP_KEYS = re.compile(r"(?:^|_)(?:lane|lanes|index|idx|replicate|rep|row|col|column|well|plate|panel|figure|fig|"
                              r"k|n_jobs|seed|limit|max_rows|page|turn|order|grid|dpi|width|height)(?:$|_)", re.I)


UNIT_AFTER = (r"\s?(?:%|x\b|×|[µu]?[mnpf]?[MgLl]\b|mg|ng|[µu]g|pg|kg|mM|[µu]M|nM|pM|min|mins|minutes|h\b|hr|hrs|hours|"
              r"s\b|sec|days?|weeks?|months?|years?|°C|C\b|rpm|g\b|kDa|bp|kb|cycles?|passages?|doses?|mg/kg)")


def _small_named(sheet_text, k):
    """A small whole number the sheet names as a setting: a ratio or dilution (1:10, 1/10) or a number with a unit
    (10 uM, 3 days). A bare 3 or 10 elsewhere in a text is too common to count."""
    t = sheet_text or ""
    if re.search(r"(?<![\d.])1\s?[:/]\s?" + str(k) + r"(?![\d.])", t):
        return True
    return bool(re.search(r"(?<![\w.])" + str(k) + r"(?![\d.])" + UNIT_AFTER, t))


def _leaves(o):
    if isinstance(o, list):
        for x in o:
            yield from _leaves(x)
    else:
        yield o


def chosen_numbers(run, sheet_text=""):
    """Numbers the model typed into the arguments of tool calls that succeeded: gate thresholds, dilutions, standard
    concentrations, diameters, cut-offs. They are settings, not results, so the trace cannot check them; a scientist
    can, against the protocol. Numbers the experiment sheet names, booleans and identifier-like keys are left out.
    Returns [{tool, arg, value, turn}]."""
    traj = run / "trajectory.jsonl"
    if not traj.exists():
        return []
    sheet = {round(v, 9) for v in T._sheet_numbers(sheet_text or "")}
    calls, errors = [], []
    for e in T.read_jsonl(traj)[0]:
        if e.get("event") == "assistant":
            for c in e.get("tool_calls") or []:
                f = c.get("function") or {}
                try:
                    args = json.loads(f.get("arguments") or "{}")
                except (TypeError, json.JSONDecodeError):
                    args = {}
                calls.append((e.get("turn"), f.get("name"), args))
        elif e.get("event") == "tool":
            errors.append(bool(e.get("is_error")))
    out = []

    def walk(o, path, turn, name):
        if isinstance(o, bool) or o is None:
            return
        if isinstance(o, dict):
            for k, v in o.items():
                walk(v, f"{path}.{k}" if path else str(k), turn, name)
        elif isinstance(o, list):
            flat = [x for x in _leaves(o)]
            if flat and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in flat):
                out.append({"tool": name, "arg": path, "value": o, "turn": turn})   # a shape or a list: one row
                return
            for i, v in enumerate(o):
                walk(v, f"{path}[{i}]", turn, name)
        else:
            v = o if isinstance(o, (int, float)) else None
            if v is None and isinstance(o, str) and re.fullmatch(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", o.strip()):
                v = float(o)
            if v is None or not math.isfinite(v):
                return
            last = re.split(r"[.\[]", path)[-1] if path else ""
            # a number the sheet names is the sheet's; small whole numbers are too common in any text to tell
            small = float(v).is_integer() and abs(v) <= 10
            in_sheet = (round(float(v), 9) in sheet and not small) or (small and _small_named(sheet_text, int(v)))
            if CHOSEN_SKIP_KEYS.search(re.sub(r"\]$", "", last)) or in_sheet:
                return
            out.append({"tool": name, "arg": path, "value": v, "turn": turn})
    for i, (turn, name, args) in enumerate(calls):
        if i < len(errors) and errors[i]:
            continue
        if name in ("finish", "acknowledge", "exclude_samples", "ask_user", "list_artifacts", "read_file"):
            continue
        walk(args, "", turn, name)
    return out


def check_input_data(run, data, sheet_text, R):
    """The screens on the uploaded data (forensics.py), run again on the data folder: signs of copied numbers, copied
    image regions, impossible means or substituted values. Each warn-level sign is a REVIEW item (a sign to check,
    not proof); weaker ones are notes. Findings the run already raised and acknowledged say how they were handled."""
    if not data or not Path(data).is_dir():
        return []
    from . import forensics
    info = {}
    try:
        found = forensics.scan(data, None, sheet_text or "", report=info)
    except Exception as e:  # noqa: BLE001 - a screen that fails is a note, not a verdict
        R.note("input data", f"the screens on the input data could not run: {type(e).__name__}: {e}")
        return []
    acks = {}
    for f in _json(run / "findings.json", []) or []:
        if isinstance(f, dict) and f.get("acknowledged"):
            acks[f.get("key")] = f["acknowledged"]
    out = []
    for f in found:
        key = f.code + ":" + ",".join(sorted(map(str, f.samples)))
        how = acks.get(key)
        text = f.message + (f" (the run's handling: {how})" if how else " (not acknowledged in the run)")
        (R.review if f.severity in ("warn", "block") else R.note)("input data", text)
        out.append({"code": f.code, "severity": f.severity, "samples": list(f.samples), "message": f.message,
                    "evidence": f.evidence, "acknowledged": how})
    return out


def audit(run_dir, data_dir=None, replay=False, timeout=1800, write=True, home=None, anchor_record=None,
          anchor_logs=None):
    """Audit a finished run folder. Returns the audit dict (verdict, reasons, and each check's details).
    home: the BioAnalyst folder holding the anchors log and key (default: anchor.home_dir()); anchor_record: a signed
    record kept elsewhere (bioanalyst audit --export-anchor), checked against the run's; anchor_logs: exported seal
    logs (folders, git repositories or .jsonl files) checked besides the ones the settings name."""
    from .artifacts import ArtifactStore
    run = Path(run_dir).resolve()
    R = _Reasons()
    if not (run / "artifacts.json").exists():
        R.fail("run", f"{run} has no artifacts.json: not a finished BioAnalyst run.")
        res = {"run": str(run), "verdict": R.verdict(), "reasons": R.items}
        return _write(run, res) if write and run.is_dir() else res
    store = ArtifactStore.load(run)
    man = _json(run / T.INPUTS, {}) or {}
    meta = _json(run / "meta.json", {}) or {}
    src = data_dir or man.get("data_dir") or meta.get("data_dir")
    data = Path(src) if src else None           # no folder named: not the current directory
    res = {"run": str(run), "data_dir": str(data or "")}
    res["inputs"] = check_inputs(run, data, R)
    res["ledger"] = {k: v for k, v in check_ledger(run, store, R).items()}
    res["anchor"] = check_anchor(run, R, home, anchor_record, anchor_logs)
    res["outputs"] = check_outputs(run, R)
    tr = T.trace_outputs(run, str(data) if data and data.is_dir() else None, keep_cells=True, write=write,
                         store=store)
    tot = tr["totals"]
    bad = T.untraced_cells(tr)
    if bad:
        R.fail("trace", f"{tot.get('untraced', len(bad))} numeric values in the output files match no stored result "
               "(possibly typed or edited): " + _short(f"{u['file']} row {u['row']} {u['column']}={u['value']}"
                                                       for u in bad) + ".")
    if tot.get("traced_custom"):
        R.review("trace", f"{tot['traced_custom']} output values come only from custom steps (not validated).")
    if tot.get("computed"):
        if tr["write_log"] != T.WRITES:     # no checksum from when the file was written: cannot rule out an edit
            R.review("trace", f"{tot['computed']} output values match no stored result, and the run has no write log "
                              "with the files' checksums, so they cannot be told apart from values edited after the run: "
                     + _short(f"{n}: {f['counts']['computed']}" for n, f in tr["files"].items()
                              if f.get("counts", {}).get("computed")) + ".")
        else:
            R.note("trace", f"{tot['computed']} output values were computed by an assay's write tool without a stored "
                            "copy; they are checked only through the file's checksum.")
    if tr["write_log"] != T.WRITES and tr["files"]:
        R.review("trace", f"the output columns' transforms were read from {tr['write_log']}, not from the write log.")
    sheet_path = run / "sheet.md"
    res["chosen_numbers"] = chosen_numbers(run, sheet_path.read_text() if sheet_path.exists() else "")
    res["forensics"] = check_input_data(run, data, sheet_path.read_text() if sheet_path.exists() else "", R)
    res["trace"] = {"write_log": tr["write_log"], "totals": tot,
                    "files": {n: {k: v for k, v in f.items() if k not in ("_cells", "columns")}
                              for n, f in tr["files"].items()}}
    res["report"] = check_report(run, store, R)
    from .integrity_checks import audit_checks     # significance against its own p, sheet values, named findings
    res["integrity"] = audit_checks(run, store, sheet_path.read_text() if sheet_path.exists() else "", R)
    if replay:
        if not data or not data.is_dir():
            R.review("replay", "the replay needs the data folder; give it with --data.")
            res["replay"] = {"ok": False, "error": "no data folder"}
        else:
            folder, info = run_replay(run, data, timeout)
            res["replay"] = info
            if folder is None:
                R.review("replay", "the replay did not run to the end: " + (info.get("error") or
                                                                         info.get("stderr_tail", "")[-300:]))
            else:
                rep_store = ArtifactStore.load(folder)
                status, details = compare_stores(run, store, folder, rep_store)
                n = {k: sum(1 for v in status.values() if v == k) for k in ("match", "mismatch", "not_replayed")}
                info.update({"artifacts": n, "mismatch": [{"id": k, "detail": v} for k, v in details.items()][:200]})
                if n["mismatch"]:
                    R.fail("replay", f"{n['mismatch']} stored results differ when the recorded steps are re-run "
                           "without the model: " + _short(f"{k} ({v})" for k, v in details.items()) + ".")
                if n["not_replayed"]:
                    R.note("replay", f"{n['not_replayed']} stored results are not recomputed by reproduce.py "
                                     "(steps it does not replay); they stay `traced`.")
                if info.get("environment_differs"):
                    R.review("replay", "the replay ran in an environment that differs from the analysis's "
                                       "(see replay.stdout_tail).")
                res["cells"] = label_cells(tr, status, replay_pools(status, folder, rep_store))
                n_bad = sum(c["counts"].get("mismatch", 0) for c in res["cells"].values())
                if n_bad:
                    R.fail("replay", f"{n_bad} output values are not reproduced by the replay: " + _short(
                        f"{n} row {b['row']} {b['column']} (from {b['source']})"
                        for n, c in res["cells"].items() for b in c["mismatch"]) + ".")
    if "cells" not in res:
        res["cells"] = label_cells(tr, {})
    res["verdict"] = R.verdict()
    res["reasons"] = R.items
    return _write(run, res) if write else res


def _write(run, res):
    (run / "audit.json").write_text(json.dumps(T.jsonable(res), indent=1))
    (run / "AUDIT.md").write_text(summary_text(res))
    return res


def summary_text(res) -> str:
    lines = [f"# Audit: {res['verdict']}", "", f"Run: `{res['run']}`"]
    if res.get("data_dir"):
        lines.append(f"Data: `{res['data_dir']}`")
    lines.append("")
    fails = [r for r in res["reasons"] if r["level"] == "FAIL"]
    reviews = [r for r in res["reasons"] if r["level"] == "REVIEW"]
    notes = [r for r in res["reasons"] if r["level"] == "note"]
    if not fails and not reviews:
        lines.append("Every check passed: inputs unchanged, stored results match their ledger, output files unchanged "
                     "since written, every output value traced, and every number in the report matched.")
    for title, items in (("Failed", fails), ("Needs review", reviews), ("Notes", notes)):
        if items:
            lines += ["", f"## {title}", ""] + [f"- ({r['check']}) {r['text']}" for r in items]
    tot = (res.get("trace") or {}).get("totals") or {}
    if tot:
        lines += ["", "## Output values", "", "| class | cells |", "|---|---|"]
        lines += [f"| {k} | {v} |" for k, v in tot.items() if v]
    cells = res.get("cells") or {}
    if res.get("replay", {}).get("artifacts"):
        a = res["replay"]["artifacts"]
        lines += ["", "## Replay without the model", "",
                  f"{a['match']} stored results reproduced, {a['mismatch']} differ, {a['not_replayed']} not "
                  "recomputed by reproduce.py.", ""]
        for name, c in cells.items():
            lines.append(f"- {name}: " + ", ".join(f"{v} {k}" for k, v in c["counts"].items()))
    chosen = res.get("chosen_numbers") or []
    if chosen:
        lines += ["", "## Numbers the AI chose (check them against the protocol)", "",
                  "Settings typed into tool calls that the experiment sheet does not name. They are not results, so the "
                  "trace cannot check them; each one changes the results computed from it.", "",
                  "| step | tool | setting | value |", "|---|---|---|---|"]
        lines += [f"| {c['turn']} | `{c['tool']}` | `{c['arg']}` | "
                  + (f"{c['value']:g}" if isinstance(c["value"], (int, float)) else json.dumps(c["value"])) + " |"
                  for c in chosen[:40]]
        if len(chosen) > 40:
            lines.append(f"| | | ... {len(chosen) - 40} more in audit.json | |")
    lines += ["", "Classes: verified = traced to a stored result the replay reproduced; traced = equal to a stored "
              "result; custom = only from a custom step; input = equal to a number in the input files; label = an "
              "identifier or design value; computed = written by a write tool without a stored copy; untraced = "
              "equal to nothing stored; mismatch = its stored result differs on replay."]
    return "\n".join(lines) + "\n"


def main(run_dir, data_dir=None, replay=False, timeout=1800, as_json=False, home=None, anchor_file=None,
         export_anchor=False):
    if export_anchor:                     # the signed record, to keep somewhere else (the lab database, a commit)
        from . import anchor as A
        rec = A.export(run_dir)
        if rec is None:
            print(f"{run_dir} has no anchor.json (not finished, or made before anchoring).")
            return EXIT["REVIEW"]
        print(json.dumps({k: rec.get(k) for k in (*A.RECORD_FIELDS, "signature", "key_id")}, indent=1))
        return EXIT["PASS"]
    exported = _json(anchor_file) if anchor_file and not str(anchor_file).endswith(".jsonl") else None
    logs = None
    if anchor_file and not isinstance(exported, dict):
        p = Path(anchor_file).expanduser()
        if p.is_dir() or (p.is_file() and p.suffix == ".jsonl"):    # an exported seal log (seal export)
            exported, logs = None, [str(p)]
        else:
            print(f"cannot read the anchor record {anchor_file} (give the JSON that --export-anchor printed, an "
                  "exported seal log .jsonl, or the folder / git repository holding bioanalyst-anchors.jsonl).")
            return EXIT["REVIEW"]
    res = audit(run_dir, data_dir, replay=replay, timeout=timeout, home=home, anchor_record=exported,
                anchor_logs=logs)
    print(json.dumps(T.jsonable({k: v for k, v in res.items() if k != "cells"}), indent=1) if as_json
          else summary_text(res))
    return EXIT[res["verdict"]]
