"""Round 4 (eval/CONFIRMATORY-4.md): run both arms on the drawn scRNA sets, in the registered order and layout.

    python eval/run_round4.py names DRAW.jsonl          # "name version_id" per drawn dataset, in draw order (the build)
    python eval/run_round4.py plan --tasks a,b          # the run order, without running anything
    python eval/run_round4.py run --data DIR --tasks a,b,... --out OUT --cc-venv VENV [--arms ba,cc] [--reps 1,2,3]
                                  [--code ROOT] [--ba-python PY] [--cap 0.5] [--max-pairs N]

Per set, in the order given, the runs alternate BA r1, CC r1, BA r2, CC r2, BA r3, CC r3. The BA and CC runs with the
same rep run at the same time (at most one of each), and the next pair starts when both have ended, so both arms meet
the model service over the same hours.

- BA: `python -m benchanalyst.cli analyze TASK --out RUN --provider claude --model claude-sonnet-5-5 --home HOME`,
  with BENCHANALYST_EFFORT=high, the code at --code on PYTHONPATH and a fresh HOME per run.
- CC: `baselines/run_claude_code.sh TASK RUN VENV` (from --code), with CC_MODEL, CC_EFFORT=high and CC_ISOLATED=1.
- Both: DISABLE_AUTOUPDATER=1 and an outer limit of 60 minutes.

Layout: OUT/ba/scrna/agent_<task>_r<n> and OUT/cc/scrna/claude_<task>_r<n> (what eval/confirmatory_stats.py reads),
OUT/runs.jsonl (one line per run ended), OUT/homes/<run>. A run stopped by the usage limit is an infrastructure
failure: its folder moves to OUT/infra_failed_limit/ and it is run again. A run that ended otherwise is never re-run.

The user's cap: before each pair the 5-hour window's utilisation is read from the CLI (a one-word Haiku request's
rate_limit_event). At --cap or above, no run starts until the window resets.
"""

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MODEL = "claude-sonnet-5-5"
EFFORT = "high"
LIMIT_S = 60 * 60
PROBE_MODEL = "claude-haiku-5-5"
ARMS = {"ba": "agent", "cc": "claude"}       # arm folder: run-name prefix
LIMIT_RE = re.compile(r"usage limit|limit reached|resets at|rate.limit|overloaded|hit your .*limit|limit · resets", re.I)


# ------------------------------------------------------------------ names and order

def slug(text, n=24):
    s = re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_")
    return s[:n].rstrip("_") or "set"


def task_names(rows):
    """r4_<draw position>_<first tissue>, fixed by rule before the draw (no name is chosen by hand)."""
    return [f"r4_{i:02d}_{slug((r.get('tissue') or ['set'])[0])}" for i, r in enumerate(rows, 1)]


def order(tasks, reps=(1, 2, 3), arms=("ba", "cc")):
    """The pairs in run order: [[(arm, task, rep), ...], ...], one pair per task and rep."""
    return [[(a, t, r) for a in arms] for t in tasks for r in reps]


def run_dir(out, arm, task, rep):
    return Path(out) / arm / "scrna" / f"{ARMS[arm]}_{task}_r{rep}"


# ------------------------------------------------------------------ the usage limit

def cc_limited(run):
    """Claude Code stopped by the usage limit (eval/claude_code_suite.sh's rule): the final result is an error that
    says so, or there is no result and stderr does. Routine rate_limit_event lines do not count."""
    last = None
    try:
        for line in open(Path(run) / "trajectory.jsonl"):
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if e.get("type") == "result":
                last = e
    except FileNotFoundError:
        pass
    if last is not None:
        return bool(last.get("is_error") and (last.get("api_error_status") == 429
                                               or LIMIT_RE.search(str(last.get("result", "")))))
    try:
        return bool(LIMIT_RE.search((Path(run) / "stderr.txt").read_text()))
    except FileNotFoundError:
        return False


def ba_limited(log_text):
    """BioAnalyst's provider raises CLIUsageLimit when the CLI reports the plan limit."""
    return "CLIUsageLimit" in (log_text or "")


def five_hour(stream_text):
    """(utilisation 0-1, resets-at epoch) of the 5-hour window from a stream-json output, or (None, None)."""
    util = resets = None
    for line in (stream_text or "").splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("type") != "rate_limit_event":
            continue
        info = e.get("rate_limit_info") or {}
        w = (info.get("unifiedWindows") or {}).get("five_hour") or {}
        if w.get("utilization") is not None:
            util, resets = float(w["utilization"]), w.get("resetsAt") or info.get("resetsAt")
    return util, resets


def probe(env=None):
    """Read the 5-hour window with a one-word request on the cheapest model."""
    cmd = ["claude", "-p", "Reply with the word ok.", "--model", PROBE_MODEL, "--output-format", "stream-json",
           "--verbose", "--tools", "", "--setting-sources", "", "--max-turns", "1", "--no-session-persistence"]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=180, env=env, cwd=str(Path.home()))
    return five_hour(p.stdout)


def wait_for_room(cap, log, env=None, read=probe, sleep=time.sleep, now=time.time):
    """Block until the window is under the cap. Gives up (False) after 5 unreadable probes in a row."""
    bad = 0
    while True:
        try:
            util, resets = read(env)
        except (subprocess.SubprocessError, OSError) as e:
            util, resets = None, None
            log(f"usage probe failed: {e}")
        if util is None:
            bad += 1
            if bad >= 5:
                return False
            sleep(60)
            continue
        bad = 0
        if util < cap:
            log(f"5-hour window at {util:.0%}: go")
            return util
        wait = max(int((resets or now() + 600) - now()) + 120, 300)
        log(f"5-hour window at {util:.0%} (cap {cap:.0%}): waiting {wait // 60} min for the reset")
        sleep(wait)


# ------------------------------------------------------------------ one run

def kill(p):
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        p.kill()


def run_one(arm, task, rep, a, env):
    """Run one arm on one task; returns its record. Never raises for the run's own failure."""
    run = run_dir(a.out, arm, task, rep)
    run.parent.mkdir(parents=True, exist_ok=True)
    tdir = Path(a.data) / f"task_scrna_{task}"
    log_path = Path(a.out) / "logs" / f"{run.name}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    e = dict(env, DISABLE_AUTOUPDATER="1")
    if arm == "ba":
        home = Path(a.out) / "homes" / run.name
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(run, ignore_errors=True)
        e.update(PYTHONPATH=str(a.code), BENCHANALYST_EFFORT=EFFORT)
        cmd = [a.ba_python, "-m", "benchanalyst.cli", "analyze", str(tdir), "--out", str(run), "--provider", "claude",
               "--model", MODEL, "--home", str(home)]
        cwd = str(a.code)
    else:
        e.update(CC_MODEL=MODEL, CC_EFFORT=EFFORT, CC_ISOLATED="1")
        cmd = ["bash", str(Path(a.code) / "baselines" / "run_claude_code.sh"), str(tdir), str(run), str(a.cc_venv)]
        cwd = str(Path.home())
    start = time.time()
    with open(log_path, "w") as lf:
        p = subprocess.Popen(cmd, cwd=cwd, env=e, stdout=lf, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            rc = p.wait(timeout=LIMIT_S)
        except subprocess.TimeoutExpired:
            kill(p)
            p.wait()
            rc = "timeout"
    wall = round(time.time() - start, 1)
    limited = ba_limited(log_path.read_text(errors="replace")) if arm == "ba" else cc_limited(run)
    status = "limit" if limited else ("timeout" if rc == "timeout" else ("ok" if rc == 0 else "error"))
    return {"arm": arm, "task": task, "rep": rep, "run": str(run), "rc": rc, "status": status, "wall_s": wall,
            "start": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(start)), "model": MODEL, "effort": EFFORT}


def ended(out):
    """{(arm, task, rep)} of runs that ended other than by the usage limit (never re-run)."""
    f = Path(out) / "runs.jsonl"
    done = set()
    if f.exists():
        for line in f.read_text().splitlines():
            r = json.loads(line)
            if r["status"] != "limit":
                done.add((r["arm"], r["task"], int(r["rep"])))
    return done


def set_aside(rec, out):
    """A run stopped by the usage limit: keep its folder under infra_failed_limit/ and run it again later."""
    src = Path(rec["run"])
    if src.exists():
        dst = Path(out) / "infra_failed_limit" / rec["arm"] / f"{src.name}.{time.strftime('%Y%m%d-%H%M%S')}"
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))


def run_all(a, runner=run_one, room=None, log=print):
    """Run every pair not yet ended; returns the records written. room(cap) -> falsy stops (usage unknown)."""
    room = room or (lambda cap: wait_for_room(cap, log))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    written, pairs = [], 0
    lock = threading.Lock()
    for pair in order(a.tasks, a.reps, a.arms):
        while True:
            todo = [x for x in pair if x not in ended(out)]
            if not todo:
                break
            if a.max_pairs is not None and pairs >= a.max_pairs:
                log(f"stopped after {pairs} pairs (--max-pairs)")
                return written
            util = room(a.cap)
            if util is False or util is None:
                log("usage unreadable 5 times in a row: stopped (run again to resume)")
                return written
            pairs += 1
            recs = []

            def go(x):
                rec = runner(*x, a, dict(os.environ))
                rec["window_before"] = util
                with lock:
                    recs.append(rec)
            threads = [threading.Thread(target=go, args=(x,)) for x in todo]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            for rec in recs:
                with open(out / "runs.jsonl", "a") as f:
                    f.write(json.dumps(rec) + "\n")
                written.append(rec)
                log(f"{rec['arm']} {rec['task']} r{rec['rep']}: {rec['status']} in {rec['wall_s']:.0f} s")
                if rec["status"] == "limit":
                    set_aside(rec, out)
    return written


# ------------------------------------------------------------------ command line

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("names")
    n.add_argument("draw")
    p = sub.add_parser("plan")
    r = sub.add_parser("run")
    for x in (p, r):
        x.add_argument("--tasks", required=True, help="comma-separated, in the drawn order")
        x.add_argument("--arms", default="ba,cc")
        x.add_argument("--reps", default="1,2,3")
    r.add_argument("--data", required=True, help="the folder with task_scrna_<task>/")
    r.add_argument("--out", required=True)
    r.add_argument("--cc-venv", help="the Claude Code arm's Python environment (needed for cc)")
    r.add_argument("--code", default=str(ROOT), help="BioAnalyst's code for both arms (the tag's worktree)")
    r.add_argument("--ba-python", help="default: <code>/.venv/bin/python")
    r.add_argument("--cap", type=float, default=0.5, help="no run starts at this share of the 5-hour window or above")
    r.add_argument("--max-pairs", type=int)
    a = ap.parse_args(argv)
    if a.cmd == "names":
        rows = [json.loads(x) for x in Path(a.draw).read_text().splitlines() if x.strip()]
        for name, row in zip(task_names(rows), rows):
            print(name, row["version_id"])
        return
    a.tasks = [t for t in a.tasks.split(",") if t]
    a.arms = tuple(x for x in a.arms.split(",") if x)
    a.reps = tuple(int(x) for x in a.reps.split(","))
    if set(a.arms) - set(ARMS):
        ap.error(f"arms are {', '.join(ARMS)}")
    if a.cmd == "plan":
        for i, pair in enumerate(order(a.tasks, a.reps, a.arms), 1):
            print(i, "  ".join(f"{arm} {t} r{rep}" for arm, t, rep in pair))
        return
    if "cc" in a.arms and not a.cc_venv:
        ap.error("--cc-venv is needed for the cc arm")
    a.code = Path(a.code).resolve()
    a.ba_python = a.ba_python or str(a.code / ".venv" / "bin" / "python")
    stamp = lambda m: print(f"{time.strftime('%F %T')} {m}", flush=True)   # noqa: E731
    stamp(f"round 4: {len(a.tasks)} sets, arms {','.join(a.arms)}, reps {a.reps}; code {a.code}; out {a.out}")
    run_all(a, log=stamp)


if __name__ == "__main__":
    sys.exit(main())
