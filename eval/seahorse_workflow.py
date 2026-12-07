"""Can BenchAnalyst, on the real local model, build a workflow for an assay it has no tool for, and reuse it?
(2026-12-06, the user asked; exploratory, not registered.)

No built-in tool reads Seahorse XF data (synth_seahorse.py), so every number must come from custom steps the model
writes (custom_step.py). The automated tests (tests/test_custom_step.py) cover this path with a scripted model only.
Here Qwen4-35B-A3B decides.

    A  discover  plate A (seed 0, B05 does not respond to FCCP): 3 runs, `benchanalyst analyze`
    B  control   plate B (seed 7, C04 does not respond): 3 runs, the same, no workflow
    C  guided    plate B: 3 runs following a workflow saved (Workflows.save_from_run) from the first discover run that
                 finished with both tables; the run is chosen before anything is scored

Settings for all three: the project checkout as it is (main), seeds 1001-1003, temperature 0.7, top_p 0.8, 45-minute
limit, batch mode (the custom-step policy "ask" runs each step and flags it unreviewed). The sheet is synth_seahorse's,
plus one sentence that names the two tables, so the outputs check holds the run to them.

Score per run, against the truth of the generated plate (the Agilent definitions on each well's own measurements; a
group's value is the mean of its responding wells):
  accuracy  mean over 3 groups x 6 parameters of max(0, 1 - |v - truth| / truth), 0 when the table is missing
  flag      whether the non-responding well is flagged, and how many responding wells were flagged
  custom    custom steps run; for guided runs, whether a step's code is the workflow's code unchanged

    .venv/bin/python eval/seahorse_workflow.py run        (needs BENCHANALYST_BASE_URL / _MODEL: deploy/cluster_env.sh)
    .venv/bin/python eval/seahorse_workflow.py score      (from results/: the per-run tables in runs/)
"""

import csv
import hashlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from benchanalyst import synth_seahorse as sh  # noqa: E402

OUT = Path(os.environ.get("SEAHORSE_OUT", ROOT / "results/2026-12-06-seahorse-workflow"))   # the results bundle
SCR = Path(os.environ.get("SEAHORSE_SCRATCH", OUT))     # data/ and runs/ (the bundle keeps each run's tables only)
HOME = SCR / "home"                                   # the app's data folder for these runs (the saved workflow)
PLATES = {"A": (0, "B05"), "B": (7, "C04")}
PARAMS = ("non_mito", "basal", "atp_linked", "proton_leak", "maximal", "spare_capacity")
LIMIT = 2700
OUTPUT_LINE = ("\nWrite `mito_params.csv` with columns `group,non_mito,basal,atp_linked,proton_leak,maximal,"
               "spare_capacity`, one row per group (pmol/min), and `flagged_wells.csv` with column `well`, one row per "
               "flagged well.\n")


def log(msg):
    line = f"{time.strftime('%F %T')} {msg}"
    print(line, flush=True)
    with open(OUT / "runs.log", "a") as f:
        f.write(line + "\n")


def prepare():
    OUT.mkdir(parents=True, exist_ok=True)
    truth = {}
    for name, (seed, bad) in PLATES.items():
        d = SCR / "data" / name
        t = sh.make_mito_stress(d, seed=seed, bad_well=bad)
        (d / "experiment.md").write_text(sh.SHEET.rstrip("\n") + "\n" + OUTPUT_LINE)
        truth[name] = t
    (OUT / "truth.json").write_text(json.dumps(truth, indent=1, default=float))
    return truth


def run_one(arm, plate, rep, extra=""):
    run = SCR / "runs" / arm / f"r{rep}"
    if (run / "meta.json").exists():
        return run
    run.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, BENCHANALYST_SEED=str(1000 + rep), BENCHANALYST_TEMPERATURE="0.7", BENCHANALYST_TOP_P="0.8")
    if extra:
        env["SEAHORSE_EXTRA"] = extra
    cmd = [sys.executable, __file__, "one", str(SCR / "data" / plate), str(run)]
    log(f"start {arm} r{rep}")
    t0 = time.time()
    with open(run.parent / f"r{rep}.log", "w") as fh:
        p = subprocess.Popen(cmd, env=env, stdout=fh, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            rc = p.wait(timeout=LIMIT)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(p.pid, signal.SIGTERM)
                time.sleep(10)
                os.killpg(p.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            rc = "timeout"
    if not (run / "meta.json").exists():
        run.mkdir(parents=True, exist_ok=True)
        (run / "meta.json").write_text(json.dumps({"finished": False, "reason": f"exit {rc}",
                                                   "wall_s": round(time.time() - t0, 1)}))
    log(f"done {arm} r{rep} rc={rc} {round(time.time() - t0)} s")
    return run


def one(data, out):
    """one analysis in this process: the guided text (if any) arrives in SEAHORSE_EXTRA, the pinned settings with it"""
    from benchanalyst import agent
    cfg = agent.AgentConfig()
    extra = ""
    if os.environ.get("SEAHORSE_EXTRA"):
        spec = json.loads(Path(os.environ["SEAHORSE_EXTRA"]).read_text())
        extra, cfg.settings = spec["text"], spec["settings"] or None
    meta = agent.analyze(data, out, cfg, extra_instructions=extra)
    from benchanalyst import environment as env_mod
    env_mod.attach_home(out, HOME)
    return 0 if meta.get("finished") else 1


def has_tables(run):
    return (run / "mito_params.csv").exists() and (run / "flagged_wells.csv").exists()


def save_workflow():
    from benchanalyst import workflows as wf_mod
    w = wf_mod.Workflows(HOME)
    for rep in (1, 2, 3):
        run = SCR / "runs" / "discover" / f"r{rep}"
        meta = json.loads((run / "meta.json").read_text()) if (run / "meta.json").exists() else {}
        if meta.get("finished") and has_tables(run):
            wf = w.save_from_run(run, "Seahorse Mito Stress (from plate A)",
                                 description="saved from discover r%d by eval/seahorse_workflow.py" % rep)
            settings, text = wf_mod.guided(wf)
            spec = OUT / "guided.json"
            spec.write_text(json.dumps({"from": f"discover r{rep}", "settings": settings, "text": text,
                                        "workflow": wf}, indent=1, default=str))
            log(f"workflow saved from discover r{rep}: {len(wf.get('steps') or [])} steps")
            return spec
    log("no discover run finished with both tables: no workflow to follow")
    return None


def run_all():
    prepare()
    threads = [threading.Thread(target=run_one, args=(arm, plate, rep))
               for rep in (1, 2, 3) for arm, plate in (("discover", "A"), ("control", "B"))]
    for t in threads:
        t.start()
        time.sleep(15)
    for t in threads:
        t.join()
    spec = save_workflow()
    if spec:
        threads = [threading.Thread(target=run_one, args=("guided", "B", rep, str(spec))) for rep in (1, 2, 3)]
        for t in threads:
            t.start()
            time.sleep(15)
        for t in threads:
            t.join()
    score()


def truth_table(t):
    out = {}
    for g in sh.GROUPS:
        good = [w for w in t["wells"].values() if w["group"] == g and not w["bad"]]
        out[g] = {p: sum(w[p] for w in good) / len(good) for p in PARAMS}
    return out


def read_csv(f):
    with open(f, newline="") as fh:
        return list(csv.DictReader(fh))


def code_hashes(run):
    try:
        steps = json.loads((run / "recipe.json").read_text()).get("custom_steps") or []
    except (OSError, ValueError):
        return []
    return [hashlib.sha256(s["custom"]["code"].encode()).hexdigest() for s in steps if (s.get("custom") or {}).get("code")]


def score():
    truth = json.loads((OUT / "truth.json").read_text())
    wf_codes = set()
    if (OUT / "guided.json").exists():
        wf = json.loads((OUT / "guided.json").read_text())["workflow"]
        wf_codes = {hashlib.sha256(s["custom"]["code"].encode()).hexdigest()
                    for s in (wf.get("steps") or []) + ((wf.get("recipe") or {}).get("custom_steps") or [])
                    if isinstance(s, dict) and (s.get("custom") or {}).get("code")}
    rows = []
    for arm, plate in (("discover", "A"), ("control", "B"), ("guided", "B")):
        tt, bad = truth_table(truth[plate]), truth[plate]["bad_well"]
        for rep in (1, 2, 3):
            run = SCR / "runs" / arm / f"r{rep}"
            if not (run / "meta.json").exists():
                continue
            meta = json.loads((run / "meta.json").read_text())
            acc, flag_bad, false_flags, cells = 0.0, False, None, 0
            if (run / "mito_params.csv").exists():
                got = {r.get("group", "").strip().lower(): r for r in read_csv(run / "mito_params.csv")}
                tot = 0.0
                for g, vals in tt.items():
                    r = next((v for k, v in got.items() if g.lower() in k), None)
                    for p in PARAMS:
                        try:
                            v = float(r[p]) if r else None
                        except (KeyError, TypeError, ValueError):
                            v = None
                        if v is not None:
                            cells += 1
                            tot += max(0.0, 1 - abs(v - vals[p]) / abs(vals[p]))
                acc = tot / (len(tt) * len(PARAMS))
            if (run / "flagged_wells.csv").exists():
                flagged = {(r.get("well") or "").strip().upper() for r in read_csv(run / "flagged_wells.csv")}
                flag_bad = bad in flagged
                false_flags = len(flagged - {bad, ""})
            codes = code_hashes(run)
            rows.append({"arm": arm, "rep": rep, "finished": meta.get("finished"), "reason": meta.get("reason"),
                         "turns": meta.get("turns"), "wall_s": meta.get("wall_s"), "accuracy": round(acc, 3),
                         "cells": cells, "bad_flagged": flag_bad, "false_flags": false_flags,
                         "custom_steps": len(codes), "workflow_code_reused": bool(wf_codes & set(codes)) if arm == "guided" else ""})
    with open(OUT / "scores.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["arm"])
        w.writeheader()
        w.writerows(rows)
    for r in rows:
        print(r)


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "run":
        run_all()
    elif cmd == "one":
        sys.exit(one(sys.argv[2], sys.argv[3]))
    elif cmd == "score":
        score()
