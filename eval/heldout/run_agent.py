"""Agent-mode runs on the held-out recent-paper tasks (eval/heldout/README.md).

A thin wrapper around eval/recent_papers/run_agent.py (same commands, options and behaviour; that script is not
changed). Only the locations differ:

  task folders   $RP_SCRATCH/tasks_heldout/<task>/     (built by eval/heldout/<task>.py build)
  agent runs     $RP_SCRATCH/runs_heldout/<arm>/<task>/r<k>/
  scores         eval/heldout/results/<task>_<arm>-r<k>.json   (by eval/heldout/<task>.py score)
  BioAnalyst home, and the --patched arm's agent_patched.py: shared with eval/recent_papers.

    .venv/bin/python eval/heldout/run_agent.py run --model MODEL [--only a,b] [--jobs 2] [--reps 1] [--tag T]
    .venv/bin/python eval/heldout/run_agent.py score --model MODEL
    .venv/bin/python eval/heldout/run_agent.py table

The recent-papers script reads its task, run and home folders as $SCR/tasks, $SCR/runs and $SCR/bahome; this wrapper
points its SCR at $RP_SCRATCH/heldout_view/, whose tasks, runs and bahome entries are symlinks to tasks_heldout,
runs_heldout and the shared bahome.
"""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("recent_papers_run_agent", HERE.parent / "recent_papers" / "run_agent.py")
rp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rp)

BASE = rp.SCR
VIEW = BASE / "heldout_view"


def _view():
    VIEW.mkdir(parents=True, exist_ok=True)
    for name, target in (("tasks", "tasks_heldout"), ("runs", "runs_heldout"), ("bahome", "bahome")):
        (BASE / target).mkdir(parents=True, exist_ok=True)
        link = VIEW / name
        if not link.is_symlink():
            link.symlink_to(BASE / target, target_is_directory=True)


def tasks(only=None):
    root = BASE / "tasks_heldout"
    out = sorted(p.name for p in root.iterdir() if (p / "task.md").exists() and (HERE / f"{p.name}.py").exists())
    return [t for t in out if not only or t in only]


def score_one(task, model, rep):
    out = BASE / "runs_heldout" / model / task / f"r{rep}"
    if not out.exists():
        return None
    r = subprocess.run([str(rp.PY), str(HERE / f"{task}.py"), "score", str(out), "--label", f"{model}-r{rep}"],
                       cwd=rp.ROOT, capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(rp.ROOT)})
    if r.returncode:
        print(f"score failed {task} r{rep}: {r.stderr[-500:]}", file=sys.stderr)
    return r.returncode


def main():
    _view()
    rp.SCR = VIEW                 # $SCR/tasks, $SCR/runs, $SCR/bahome -> the held-out folders
    rp.RES = HERE / "results"     # table()
    rp.tasks = tasks              # task scripts live in eval/heldout
    rp.score_one = score_one      # rp.HERE stays eval/recent_papers, so --patched still finds agent_patched.py
    rp.main()


if __name__ == "__main__":
    main()
