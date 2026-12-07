"""Run BenchAnalyst (or the fixed no-model pipeline) on the FlowCAP-I HSCT task and score it.

Uses the same task directory, labels and scorer as the Oct 28 baselines
(baselines/make_hsct_task.py, baselines/score.py), so the numbers sit in the
same table.

    python eval/run_flowcap.py --task DATA/task_hsct --labels DATA/labels/hsct_labels.csv \
        --system agent --reps 3 --out runs/ [--base-url URL --model NAME]
    python eval/run_flowcap.py ... --system fixed

Each run directory gets score.json; a line per run is appended to runs/results.jsonl.
"""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from benchanalyst import agent, pipelines  # noqa: E402

SCORE = HERE.parent / "baselines" / "score.py"


def score(labels, run_dir):
    out = subprocess.run([sys.executable, str(SCORE), "--labels", str(labels), "--run", str(run_dir)],
                         capture_output=True, text=True)
    if out.returncode:
        return {"error": out.stderr[-2000:]}
    s = json.loads(out.stdout)
    (Path(run_dir) / "score.json").write_text(json.dumps(s, indent=1))
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", required=True)
    ap.add_argument("--labels", required=True)
    ap.add_argument("--system", choices=["agent", "fixed"], default="agent")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--out", required=True)
    ap.add_argument("--tag", default="")
    ap.add_argument("--base-url")
    ap.add_argument("--model")
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for rep in range(1, args.reps + 1):
        name = f"{args.system}{'_' + args.tag if args.tag else ''}_r{rep}"
        run = out / name
        t0 = time.time()
        if args.system == "fixed":
            pipelines.flow_fixed_thresholds(args.task, run)
            meta = {"finished": True}
        else:
            cfg = agent.AgentConfig()
            if args.base_url:
                cfg.base_url = args.base_url
            if args.model:
                cfg.model = args.model
            if cfg.temperature > 0 and cfg.seed is None:
                cfg.seed = 1000 + rep          # sampled repeats: a different, recorded seed per rep
            meta = agent.analyze(args.task, run, cfg)
        s = score(args.labels, run)
        rec = {"run": name, "system": args.system, "model": meta.get("model"), "finished": meta.get("finished"),
               "temperature": meta.get("temperature"), "seed": meta.get("seed"),
               "tool_errors": meta.get("tool_errors"),
               "reason": meta.get("reason"), "turns": meta.get("turns"),
               "prompt_tokens": meta.get("prompt_tokens"), "completion_tokens": meta.get("completion_tokens"),
               "wall_s": round(time.time() - t0, 1), "gating_f1": s.get("mean_gating_f1"),
               "summary_mae_pp": s.get("summary_mae_pp"),
               "f1_by_subject": {k: v.get("gating_f1") for k, v in s.get("subjects", {}).items()}}
        with open(out / "results.jsonl", "a") as f:
            f.write(json.dumps(rec) + "\n")
        print(json.dumps(rec))


if __name__ == "__main__":
    main()
