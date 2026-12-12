"""BioAnalyst's weakest analyses with Claude as the calling model (2026-12-11). The Qwen4 matrix
(eval/QWEN4-MATRIX-NOTES.md) mixed two causes: the local model's mistakes and the tools' own. With a strong model calling
the same tools, what still fails is mostly the tools'; those are fixed, and the same tasks run again.

    .venv/bin/python eval/claude_matrix.py run --models claude-sonnet-5-5 claude-opus-5-5 --tag before
    .venv/bin/python eval/claude_matrix.py table --tag before

Each run is `benchanalyst analyze <task> --provider claude --model <model>` (providers.CLIChatClient: the claude CLI
signed in on this computer, run as a plain model call with no tools of its own), this checkout's code, the agent's own
45-minute limit, and the matrix's scorers (qwen4_matrix.raw_score / accuracy: the same references, read-only). The
task folders are copies (TASKS_ROOT); nothing is written beside the course project's data.
"""
import argparse
import concurrent.futures as cf
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "eval"), str(ROOT)]
os.environ.setdefault("SB_ROOT", str(ROOT))             # the flow scorer (baselines/score.py) from this checkout
import qwen4_matrix as QM  # noqa: E402

TASKS_ROOT = Path(os.environ.get("CLAUDE_TASKS", Path.home() / "claude-tasks"))
OUT = Path(os.environ.get("CLAUDE_MATRIX_OUT", ROOT / "eval/results/claude-matrix"))
# (set, task): the analyses that scored worst with Qwen4, and Livak 2001 as a quick check of the harness
TASKS = [("public", "qpcr_livak2001"), ("public", "multiplex_drlumi"), ("public", "proteomics_hye"),
         ("public", "bulkrna_pasilla"), ("public", "calcium_neurofinder"), ("flow", "hsct"), ("elisa", "plate_03"),
         ("scrna", "r3_tonsil"), ("scrna", "r3_lung_tip_organoid"), ("scrna", "r3_prostate")]
# development sets for scRNA changes (round 2, seen; PROTOCOL.md): run only when named with --tasks
DEV = [("scrna", t) for t in ("r2_airway", "r2_crc_epithelial", "r2_eye_nonneuronal", "r2_forebrain_organoid",
                              "r2_heart_infarct", "r2_kidney_normal", "r2_medulla_sensory", "r2_muscle_vascular",
                              "r2_retina_adult", "r2_tendon_hamstring")]
QWEN4 = {"qpcr_livak2001": 1.0, "multiplex_drlumi": 0.378, "proteomics_hye": 0.642, "bulkrna_pasilla": 0.659,
         "calcium_neurofinder": 0.222, "hsct": 0.756, "plate_03": 0.325, "r3_tonsil": 0.184,
         "r3_lung_tip_organoid": 0.214, "r3_prostate": 0.339}


def task_dir(s, t):
    return {"public": TASKS_ROOT / "public" / t, "flow": TASKS_ROOT / "data/task_hsct",
            "elisa": TASKS_ROOT / "data/task_elisa" / t, "scrna": TASKS_ROOT / f"data/task_scrna_{t}"}[s]


def run_one(model, s, t, tag, effort=None, web=False):
    run = OUT / tag / model / t
    if (run / "score.json").exists():
        return json.loads((run / "score.json").read_text())
    run.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PYTHONPATH=str(ROOT), **({"BENCHANALYST_EFFORT": effort} if effort else {}))
    cmd = [sys.executable, "-m", "benchanalyst.cli", "analyze", str(task_dir(s, t)), "--out", str(run),
           "--provider", "claude", "--model", model, "--home", str(OUT / "home")] + (["--web-search"] if web else [])
    t0 = time.time()
    rc = None
    with open(OUT / tag / model / f"{t}.log", "w") as log:
        try:
            rc = subprocess.run(cmd, cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT,
                                timeout=60 * 60).returncode
        except subprocess.TimeoutExpired:
            rc = "timeout"
    rec = QM.score_run(model, s, t, 1, run, rc=rc, wall=round(time.time() - t0, 1))
    rec.update(model=model, tag=tag, qwen4=QWEN4.get(t))
    (run / "score.json").write_text(json.dumps(rec, indent=1, default=str))
    with open(OUT / tag / "results.jsonl", "a") as f:
        f.write(json.dumps(rec, default=str) + "\n")
    print(f"{tag} {model} {t}: accuracy {rec['accuracy']:.3f} (Qwen4 {QWEN4.get(t)}), {rec['status']}, "
          f"{rec['wall_s']} s", flush=True)
    return rec


def table(tag):
    rows = {}
    for p in sorted((OUT / tag).glob("*/*/score.json")):
        r = json.loads(p.read_text())
        rows.setdefault(r["task"], {})[r["model"]] = r
    models = sorted({m for v in rows.values() for m in v})
    print("| task | Qwen4 | " + " | ".join(models) + " |")
    print("|---|---|" + "---|" * len(models))
    for t, by in rows.items():
        cells = [f"{by[m]['accuracy']:.3f}" + ("" if by[m]["status"] == "ok" else f" ({by[m]['status']})")
                 if m in by else "" for m in models]
        print(f"| {t} | {QWEN4.get(t)} | " + " | ".join(cells) + " |")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--models", nargs="+", default=["claude-sonnet-5-5"])
    r.add_argument("--tasks", nargs="*", help="task names (default: all of TASKS)")
    r.add_argument("--tag", default="before")
    r.add_argument("--effort")
    r.add_argument("--parallel", type=int, default=3)
    r.add_argument("--web", action="store_true", help="let the model search the web (a separate condition: own --tag)")
    t = sub.add_parser("table")
    t.add_argument("--tag", default="before")
    a = ap.parse_args()
    if a.cmd == "table":
        return table(a.tag)
    todo = [(m, s, tk) for m in a.models for s, tk in TASKS + DEV
            if (tk in a.tasks if a.tasks else (s, tk) in TASKS)]
    (OUT / a.tag).mkdir(parents=True, exist_ok=True)
    with cf.ThreadPoolExecutor(a.parallel) as ex:
        list(ex.map(lambda x: run_one(x[0], x[1], x[2], a.tag, a.effort, a.web), todo))
    table(a.tag)


if __name__ == "__main__":
    main()
