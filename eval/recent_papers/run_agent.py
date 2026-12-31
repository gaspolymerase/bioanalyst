"""Agent-mode runs on the recent-paper tasks (eval/RECENT-PAPERS-EVAL.md).

Each task folder $RP_SCRATCH/tasks/<task>/ (data + task.md, built by eval/recent_papers/<task>.py build) is analysed by
`bioanalyst analyze --provider claude` (batch mode, the task.md as the experiment sheet), then scored by the task's own
`score` subcommand against the paper's published numbers. The module-only result (`<task>.py module`) is the
no-model reference for the same data.

    .venv/bin/python eval/recent_papers/run_agent.py run [--only a,b] [--model claude-sonnet-5-5] [--jobs 2] [--reps 1]
    .venv/bin/python eval/recent_papers/run_agent.py run --patched    # exploratory arm (agent_patched.py)
    .venv/bin/python eval/recent_papers/run_agent.py score            # (re)score every finished run
    .venv/bin/python eval/recent_papers/run_agent.py table            # accuracy table: module vs agent runs

Layout: $RP_SCRATCH/runs/<model>/<task>/r<k>/ (the --out folder, with meta.json, trajectory.jsonl, the output CSVs);
scores: eval/recent_papers/results/<task>_<model>-r<k>.json.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
RES = HERE / "results"
SCR = Path(os.environ.get("RP_SCRATCH", "/tmp/claude-0/s/571551301729/scratchpad/rp"))
PY = ROOT / ".venv" / "bin" / "python"
BA = ROOT / ".venv" / "bin" / "bioanalyst"
TIMEOUT_MIN = 60
PROVIDER = "claude"            # --provider local: a model served on a local endpoint (deploy/ca5090_env.sh)


def tasks(only=None):
    out = sorted(p.name for p in (SCR / "tasks").iterdir() if (p / "task.md").exists() and (HERE / f"{p.name}.py").exists())
    return [t for t in out if not only or t in only]


def arm_name(model, patched=False, tag=None):
    return model + ("-patched" if patched else "") + (f"-{tag}" if tag else "")


def run_one(task, model, rep, patched=False, tag=None):
    arm = arm_name(model, patched, tag)
    out = SCR / "runs" / arm / task / f"r{rep}"
    if (out / "meta.json").exists():
        return task, rep, "exists"
    out.parent.mkdir(parents=True, exist_ok=True)
    log = out.parent / f"r{rep}.log"
    head = [str(PY), str(HERE / "agent_patched.py")] if patched else [str(BA)]
    if PROVIDER == "local":     # the endpoint and served model come from BENCHANALYST_BASE_URL / _MODEL
        cmd = head + ["analyze", str(SCR / "tasks" / task), "--out", str(out), "--provider", "local",
                      "--home", str(SCR / "bahome")]
    else:
        cmd = head + ["analyze", str(SCR / "tasks" / task), "--out", str(out), "--provider", "claude", "--model", model,
                      "--home", str(SCR / "bahome")]
    t0 = time.time()
    with open(log, "w") as f:
        try:
            rc = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, cwd=ROOT, timeout=TIMEOUT_MIN * 60).returncode
        except subprocess.TimeoutExpired:
            rc = "timeout"
    (out.parent / f"r{rep}.status.json").write_text(json.dumps({"rc": rc, "wall_s": round(time.time() - t0)}))
    score_one(task, arm, rep)
    return task, rep, rc


def score_one(task, model, rep):
    out = SCR / "runs" / model / task / f"r{rep}"
    if not out.exists():
        return None
    r = subprocess.run([str(PY), str(HERE / f"{task}.py"), "score", str(out), "--label", f"{model}-r{rep}"],
                       cwd=ROOT, capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(ROOT)})
    if r.returncode:
        print(f"score failed {task} r{rep}: {r.stderr[-500:]}", file=sys.stderr)
    return r.returncode


def facts(out):
    m = out / "meta.json"
    if not m.exists():
        return {}
    meta = json.loads(m.read_text())
    return {k: meta.get(k) for k in ("finished", "reason", "turns", "tool_calls", "tool_errors", "wall_s")}


def table():
    rows = []
    for f in sorted(RES.glob("*.json")):
        try:
            d = json.loads(f.read_text())
        except Exception:
            continue
        if "accuracy" not in d:
            continue
        label = f.stem[len(d.get("task", "")) + 1:] if f.stem.startswith(d.get("task", "") + "_") else f.stem
        rows.append((d.get("assay"), d.get("task"), label, d.get("accuracy")))
    for r in sorted(rows, key=lambda r: (str(r[0]), str(r[1]), r[2])):
        print(f"{str(r[0]):28s} {str(r[1]):34s} {r[2]:28s} {r[3] if r[3] is None else round(r[3], 3)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("run", "score", "table"))
    ap.add_argument("--only")
    ap.add_argument("--model", default="claude-sonnet-5-5")
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--tag", help="arm label appended to the model name, e.g. 'fixed' for a rerun on changed code: "
                                  "runs/<model>-<tag>/, scores <task>_<model>-<tag>-r<k>.json")
    ap.add_argument("--patched", action="store_true",
                    help="exploratory arm: eval/recent_papers/agent_patched.py (native-call salvage); runs/<model>-patched/")
    ap.add_argument("--provider", choices=("claude", "local"), default="claude",
                    help="local: the endpoint in BENCHANALYST_BASE_URL/_MODEL (source deploy/ca5090_env.sh first); "
                         "--model is then only the arm label, e.g. --model local-qwen")
    a = ap.parse_args()
    global PROVIDER
    PROVIDER = a.provider
    if PROVIDER == "local":
        global TIMEOUT_MIN
        TIMEOUT_MIN = 90       # a local model is slower than the Claude CLI
    only = set(a.only.split(",")) if a.only else None
    if a.cmd == "table":
        return table()
    ts = tasks(only)
    if a.cmd == "score":
        for t in ts:
            arm = arm_name(a.model, a.patched, a.tag)
            for d in sorted((SCR / "runs" / arm / t).glob("r*/")):
                if d.name[1:].isdigit():
                    score_one(t, arm, int(d.name[1:]))
        return table()
    jobs = [(t, a.model, k, a.patched, a.tag) for k in range(1, a.reps + 1) for t in ts]
    print(f"{len(jobs)} runs: {', '.join(ts)}", flush=True)
    with ThreadPoolExecutor(a.jobs) as ex:
        for task, rep, rc in ex.map(lambda j: run_one(*j), jobs):
            print(f"{time.strftime('%H:%M:%S')} {task} r{rep}: {rc} {facts(SCR / 'runs' / arm_name(a.model, a.patched, a.tag) / task / f'r{rep}')}",
                  flush=True)


if __name__ == "__main__":
    main()
