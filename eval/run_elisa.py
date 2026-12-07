"""Synthetic ELISA evaluation: known concentrations, optional planted problems.

    python eval/run_elisa.py --plates 20 --out runs/elisa --system fixed
    python eval/run_elisa.py --plates 5 --out runs/elisa --system agent [--base-url ... --model ...]

Metrics per plate: median relative error of reported concentrations,
fraction of samples given a number although they are outside the standard
range (should be 0), fraction of in-range samples that were quantified, and
which planted problems were flagged.
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from benchanalyst import agent, pipelines  # noqa: E402
from benchanalyst.synth_elisa import make_plate, truth_path  # noqa: E402

PLANTS = [(), (), ("bad_replicate",), ("saturate",), ("swap_standards",)]
EXPECT = {"bad_replicate": "elisa.high_replicate_cv", "saturate": "elisa.saturated_wells",
          "swap_standards": ("elisa.standards_not_monotonic", "elisa.curve_unusable")}
DILUTION = 2


def score(run_dir, truth, plant):
    p = Path(run_dir) / "concentrations.csv"
    rec = {}
    if p.exists():
        got = pd.read_csv(p).merge(truth, on="sample", how="right")
        num = got[got.status == "ok"]
        rel = (num.conc - num.true_conc).abs() / num.true_conc
        rec["median_rel_err"] = None if num.empty else round(float(rel.median()), 4)
        rec["numbers_outside_range"] = int((num.expected_status != "ok").sum())
        inr = got[got.expected_status == "ok"]
        rec["in_range_quantified"] = None if inr.empty else round(float((inr.status == "ok").mean()), 3)
    f = Path(run_dir) / "findings.json"
    codes = {x["code"] for x in json.loads(f.read_text())} if f.exists() else set()
    rec["planted"] = {}
    for k in plant:
        want = EXPECT[k]
        rec["planted"][k] = bool(codes & set(want if isinstance(want, tuple) else (want,)))
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plates", type=int, default=10)
    ap.add_argument("--out", required=True)
    ap.add_argument("--system", choices=["agent", "fixed"], default="fixed")
    ap.add_argument("--base-url")
    ap.add_argument("--model")
    args = ap.parse_args()
    out = Path(args.out)
    rows = []
    for i in range(args.plates):
        plant = PLANTS[i % len(PLANTS)]
        task = out / "tasks" / f"plate_{i:02d}"
        make_plate(task, seed=100 + i, plant=plant, dilution=DILUTION)
        truth = pd.read_csv(truth_path(task))
        run = out / args.system / f"plate_{i:02d}"
        if args.system == "fixed":
            try:
                pipelines.elisa_fixed(task, run, DILUTION)
            except Exception as e:  # noqa: BLE001
                print("plate", i, "failed:", e)
        else:
            cfg = agent.AgentConfig()
            cfg.base_url = args.base_url or cfg.base_url
            cfg.model = args.model or cfg.model
            if cfg.temperature > 0 and cfg.seed is None:
                cfg.seed = 1000 + i
            agent.analyze(task, run, cfg)
        rec = {"plate": i, "plant": list(plant), **score(run, truth, plant)}
        rows.append(rec)
        print(json.dumps(rec))
    (out / f"{args.system}_results.json").write_text(json.dumps(rows, indent=1))
    errs = [r["median_rel_err"] for r in rows if r.get("median_rel_err") is not None]
    print("median of plate median relative errors:", round(float(np.median(errs)), 4) if errs else None)


if __name__ == "__main__":
    main()
