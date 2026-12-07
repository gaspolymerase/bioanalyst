"""Score a rare-population task (make_rare_task.py) against the expert gate.

- named_f1: F1 of the events the system labelled with the required name (HSC / activated).
- best_f1: the best F1 of any single predicted population against the rare population
  (the Weber & Robinson 2016 convention for rare-population benchmarks; names do not matter).
- pct_reported / pct_truth: the requested percentage of all events, and the expert value.

    python eval/score_rare.py --labels DATA/labels/Nilsson_rare_labels.csv --target HSC --run RUN
"""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd


def f1(pred, true):
    tp = int((pred & true).sum())
    if tp == 0:
        return 0.0, tp
    p, r = tp / pred.sum(), tp / true.sum()
    return 2 * p * r / (p + r), tp


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels", required=True)
    ap.add_argument("--target", required=True)
    ap.add_argument("--run", required=True)
    args = ap.parse_args()
    lab = pd.read_csv(args.labels)
    run = Path(args.run)
    true = (lab["truth"] == args.target).to_numpy()
    out = {"run": str(run), "n_truth": int(true.sum()), "pct_truth": round(100 * true.mean(), 4)}
    pp = run / "predictions.csv"
    if pp.exists():
        p = pd.read_csv(pp)
        p.columns = [c.strip().lower() for c in p.columns]
        m = lab[["event_index"]].merge(p[["event_index", "population"]], on="event_index", how="left")
        pop = m["population"].astype(str).to_numpy()
        named = np.char.lower(pop.astype(str)) == args.target.lower()
        out["named_f1"], tp = f1(named, true)
        out["named_n"], out["named_tp"] = int(named.sum()), tp
        best = (0.0, None)
        for name in pd.unique(pop):
            sel = pop == name
            if sel.sum() > 0.5 * len(pop):
                continue                    # the background population is not a candidate
            s, _ = f1(sel, true)
            if s > best[0]:
                best = (s, name)
        out["best_f1"], out["best_population"] = round(best[0], 4), best[1]
        out["named_f1"] = round(out["named_f1"], 4)
        out["missing_events"] = int(m["population"].isna().sum())
    sp = run / "summary.csv"
    if sp.exists():
        s = pd.read_csv(sp)
        col = next((c for c in s.columns if c.lower().startswith("pct_")), None)
        if col is not None and len(s):
            try:
                out["pct_reported"] = float(s[col].iloc[0])
            except (TypeError, ValueError):
                out["pct_reported"] = None
    print(json.dumps(out))


if __name__ == "__main__":
    main()
