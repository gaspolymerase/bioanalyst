"""Score the jobs the running matrix driver loses at a time limit (eval/QWEN4-MATRIX-NOTES.md, check-ins 4-6).

The driver started at 02:28 kills a run at its limit with os.killpg, and on macOS that can raise PermissionError (EPERM
when the group's only members left are zombies). The worker then logs "ERROR in {job}" and leaves the run without a
score. eval/qwen4_matrix.py now treats EPERM as ended, but the running driver keeps the old code. This loop reads
runs.log every 2 minutes and scores each such job the way the driver would have: rc "timeout" at the job's limit, with
whatever output the run wrote. It exits when the chain's PID is gone.

    nohup .venv/bin/python eval/rescue_eperm.py <chain pid> >> eval/results/2026-12-06-qwen4-matrix/rescue.log 2>&1 &
"""

import ast
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import qwen4_matrix as m  # noqa: E402

ERR = re.compile(r"ERROR in (\{.*?\}): PermissionError")


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def rescue():
    lines = (m.OUT / "runs.log").read_text(errors="replace").splitlines()
    for i, line in enumerate(lines):
        hit = ERR.search(line)
        if not hit:
            continue
        job = ast.literal_eval(hit.group(1))
        run = m.run_dir(job["arm"], job["set"], job["task"], job["rep"])
        if (run / "score.json").exists():
            continue
        # a job started again after its crash (by hand, or set aside as infrastructure) is not this crash's to score:
        # 2026-12-06 10:46 this loop scored and pruned bi wb r1's re-run in progress
        again = f"start {job['arm']} {job['set']} {job['task']} r{job['rep']}"
        if any(again in later for later in lines[i + 1:]):
            continue
        log_f = run.parent / f"{run.name}.log"
        if log_f.exists() and time.time() - log_f.stat().st_mtime < 600:
            continue
        lim = float(job["limit"])
        run.mkdir(parents=True, exist_ok=True)
        meta = run / "meta.json"
        if not meta.exists():
            meta.write_text(json.dumps({"status": "timeout", "finished": False, "wall_s": lim,
                                        "note": f"the driver's kill raised PermissionError (macOS EPERM) at the "
                                                f"{int(lim)} s limit; scored by eval/rescue_eperm.py as a timeout"}))
        rec = m.score_run(job["arm"], job["set"], job["task"], job["rep"], run, "timeout", lim)
        (run / "score.json").write_text(json.dumps(rec, default=str))
        m.prune(run)
        m.log(f"scored by rescue_eperm: {job['arm']} {job['set']} {job['task']} r{job['rep']} (job crashed at its "
              f"{int(lim)} s limit on PermissionError from killpg): {rec['status']} accuracy {rec['accuracy']:.3f}")
        try:
            m.triage(job, run, rec)
        except Exception:  # noqa: BLE001
            pass


def main():
    chain = int(sys.argv[1])
    while alive(chain):
        try:
            rescue()
        except Exception as e:  # noqa: BLE001 - keep watching
            print(time.strftime("%F %T"), "rescue failed:", type(e).__name__, e, flush=True)
        time.sleep(120)
    rescue()


if __name__ == "__main__":
    main()
