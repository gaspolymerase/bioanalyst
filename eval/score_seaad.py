"""Score SEA-AD NeuN tasks (make_seaad_task.py): reported NeuN+ cells/mm^2 per layer vs HALO.

Per run: absolute and relative error per layer. Across runs (pass several --run/--labels pairs):
Pearson r and mean absolute error over all donor-layer pairs.

    python eval/score_seaad.py --pair LABELS.csv RUN [--pair LABELS2.csv RUN2 ...]
"""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd


def one(labels, run):
    truth = pd.read_csv(labels)
    p = Path(run) / "summary.csv"
    out = {"run": str(run), "donor": str(truth.donor.iloc[0])}
    if not p.exists():
        return out | {"scored": False}, None
    s = pd.read_csv(p)
    s.columns = [c.strip().lower() for c in s.columns]
    col = next((c for c in s.columns if "per_mm2" in c or "density" in c), None)
    lay = next((c for c in s.columns if "layer" in c), None)
    if col is None or lay is None:
        return out | {"scored": False, "why": f"columns {list(s.columns)}"}, None
    s[lay] = s[lay].astype(str).str.replace(" ", "").str.replace("layer", "Layer", case=False)
    m = truth.merge(s[[lay, col]].rename(columns={lay: "layer", col: "got"}), on="layer", how="left")
    m["abs_err"] = (m.got - m.neun_pos_per_mm2).abs()
    m["rel_err"] = m.abs_err / m.neun_pos_per_mm2
    out |= {"layers": m[["layer", "neun_pos_per_mm2", "got"]].round(1).to_dict("records"),
            "mae_per_mm2": round(float(m.abs_err.mean()), 1), "median_rel_err": round(float(m.rel_err.median()), 3),
            "missing_layers": int(m.got.isna().sum())}
    return out, m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pair", nargs=2, action="append", metavar=("LABELS", "RUN"), required=True)
    args = ap.parse_args()
    frames = []
    for labels, run in args.pair:
        rec, m = one(labels, run)
        print(json.dumps(rec))
        if m is not None:
            frames.append(m.assign(run=run))
    if len(frames) > 1:
        a = pd.concat(frames).dropna(subset=["got"])
        r = float(np.corrcoef(a.got, a.neun_pos_per_mm2)[0, 1]) if len(a) > 2 else None
        print(json.dumps({"pooled_pairs": len(a), "pearson_r": None if r is None else round(r, 3),
                          "mae_per_mm2": round(float(a.abs_err.mean()), 1),
                          "median_rel_err": round(float(a.rel_err.median()), 3)}))


if __name__ == "__main__":
    main()
