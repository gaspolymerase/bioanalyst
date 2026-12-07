"""Replay stored SEA-AD NeuN runs without the model: the recorded tool calls, through the tool registry (2026-12-02).

    python eval/seaad_replay.py --out DIR [--code PROJECT_DIR] [--comply] RUN_DIR [RUN_DIR ...]

Each RUN_DIR is a BenchAnalyst run folder (trajectory.jsonl, meta.json). Its tool calls are re-executed in order, with
the recorded arguments, in a fresh workspace on the run's task folder (meta.json data_dir), through
`benchanalyst.tools.execute` (so JSON-text arguments are decoded and a failing call fails as it did for the model).
Calls that only read or talk (finish, verify, acknowledge, read_file, list_files, list_artifacts) are skipped; they
change no number. summary.csv is then whatever the replayed write call produced from the stored values it cites,
scored with eval/score_seaad_neun.py (missing table or missing layer = 2.0, errors capped at 2.0, as
eval/confirmatory_stats.py).

--code runs another checkout (e.g. `git archive main project | tar -x -C DIR`) so before/after use the same calls.

--comply also simulates a model that follows a blocking IHC finding raised by the call it just made: when
ihc_positive_cells raises a finding whose evidence holds `rerun_args`, the call is repeated at once with those
arguments (what the finding tells the model to do). This is an assumption about the model, reported separately from
the plain replay; only the model in the development check can confirm it.

Writes DIR/<arm>/<run>/ (workspace outputs, replay.json) and prints one JSON line per run.
"""

import argparse
import ast
import json
import shutil
import sys
from multiprocessing import Pool
from pathlib import Path

SKIP = {"finish", "verify", "acknowledge", "read_file", "list_files", "list_artifacts", "ask_user"}
LABELS = Path.home() / "Code/cs2680-scratch/benchanalyst-data/labels"
CAP = 2.0


def tool_calls(run):
    """[(turn, name, args)] in the order the model made them."""
    out = []
    for line in (Path(run) / "trajectory.jsonl").read_text().splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("event") != "assistant" or not e.get("tool_calls"):
            continue
        tc = e["tool_calls"]
        if isinstance(tc, str):
            try:
                tc = ast.literal_eval(tc)
            except (ValueError, SyntaxError):
                tc = []
        for c in tc:
            f = c.get("function", {})
            a = f.get("arguments")
            try:
                a = json.loads(a) if isinstance(a, str) else (a or {})
            except json.JSONDecodeError:
                a = None                      # unparseable arguments: the agent could not run it either
            out.append((e.get("turn"), f.get("name"), a))
    return out


def score(run_out, donor):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import score_seaad_neun as sn
    lab = LABELS / f"seaad_{donor}_NEUN.csv"
    rec, m = sn.one(lab, run_out)
    v = rec.get("median_rel_err")
    s = CAP if v is None or v != v or rec.get("missing_layers") else min(float(v), CAP)
    layers = {} if m is None else {r.layer: None if r.got != r.got else round(float(r.got), 1) for r in m.itertuples()}
    return round(s, 4), layers


def replay_one(job):
    code, out_root, run, comply = job
    if code:
        sys.path.insert(0, str(code))
    from benchanalyst import tools as T
    run = Path(run)
    meta = json.loads((run / "meta.json").read_text()) if (run / "meta.json").exists() else {}
    task = Path(meta.get("data_dir") or "")
    donor = next((p for p in task.name.split("_") if p.startswith("H2")), None)
    out = Path(out_root) / run.parent.parent.name / run.name
    if out.exists():
        shutil.rmtree(out)
    ws = T.Workspace(task, out)
    ws.sheet_text = (task / "task.md").read_text() if (task / "task.md").exists() else ""
    log = []
    for turn, name, args in tool_calls(run):
        if name in SKIP:
            continue
        if args is None:
            log.append({"turn": turn, "tool": name, "error": "unparseable arguments"})
            continue
        sess = ws.assays.get("ihc")
        seen = {id(f) for f in sess.findings} if sess is not None else set()
        text, err = T.execute(ws, name, args)
        if name == "ihc_load" and "ihc" in ws.assays:
            ws.assays["ihc"].figures = False
        entry = {"turn": turn, "tool": name, "error": text[:300] if err else None}
        if name == "ihc_positive_cells" and not err:
            # read the session, not the result text (a long result is cut at the model's limit)
            sess = ws.assays["ihc"]
            new = [f for f in sess.findings if id(f) not in seen]
            entry["objects"] = next((o.get("objects") for o in reversed(sess.ops) if o["op"] == "positive_cells"),
                                    None)
            entry["findings"] = [f.code for f in new]
            rerun = next((f.evidence["rerun_args"] for f in new if f.evidence.get("rerun_args")), None)
            if comply and rerun:
                args2 = {**args, **rerun}
                for k in [k for k, v in rerun.items() if v is None]:
                    args2.pop(k, None)
                t2, e2 = T.execute(ws, name, args2)
                entry["complied"] = {"args": rerun, "error": t2[:300] if e2 else None}
        log.append(entry)
    s, layers = score(out, donor) if donor else (CAP, {})
    rec = {"run": f"{run.parent.parent.name}/{run.name}", "donor": donor, "score": s, "layers": layers,
           "summary_written": (out / "summary.csv").exists(), "calls": log}
    (out / "replay.json").write_text(json.dumps(rec, indent=1, default=str))
    return {k: rec[k] for k in ("run", "donor", "score", "layers", "summary_written")} | {
        "objects": [c.get("objects") for c in log if c["tool"] == "ihc_positive_cells"],
        "complied": sum(1 for c in log if c.get("complied"))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--out", required=True)
    ap.add_argument("--code", help="project directory of the checkout to run (default: this one)")
    ap.add_argument("--comply", action="store_true", help="follow blocking IHC findings that name rerun_args")
    ap.add_argument("--procs", type=int, default=6)
    a = ap.parse_args()
    code = Path(a.code).resolve() if a.code else Path(__file__).resolve().parents[1]
    Path(a.out).mkdir(parents=True, exist_ok=True)
    jobs = [(code, a.out, r, a.comply) for r in a.runs if (Path(r) / "trajectory.jsonl").exists()]
    with Pool(a.procs) as pool:
        for rec in pool.imap_unordered(replay_one, jobs):
            print(json.dumps(rec), flush=True)


if __name__ == "__main__":
    main()
