"""Score a tool's output on the HSCT task against the FlowCAP-I expert labels.

Expert label numbers are per-file cluster IDs; make_hsct_task.py names each
cluster per mouse (truth_population: dead, donor/host x mac1pos/mac1neg).

Gating F1: per subject, predicted populations are matched one-to-one to expert
populations by the Hungarian method on the F1 matrix (FlowCAP style; names do
not matter); reported as the event-weighted mean F1 over expert populations.
Unmatched expert populations score 0.

Summary error: absolute error, in percentage points, of the three per-mouse
percentages in summary.csv.

Usage: python score.py --labels data/labels/hsct_labels.csv --run <dir with predictions.csv [summary.csv]>
"""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import linear_sum_assignment


def truth_summary(pop):
    n = pop.value_counts()
    get = lambda k: n.get(k, 0)
    donor = get("donor_mac1pos") + get("donor_mac1neg")
    host = get("host_mac1pos") + get("host_mac1neg")
    return {
        "pct_donor_of_live": 100 * donor / (donor + host),
        "pct_mac1_of_donor": 100 * get("donor_mac1pos") / donor if donor else np.nan,
        "pct_mac1_of_host": 100 * get("host_mac1pos") / host if host else np.nan,
    }


def norm_subject(s):
    # "subject_05", "subject_05.fcs", "05" and 5 all name the same mouse
    return s.astype(str).str.extract(r"(\d+)(?:\.fcs)?$")[0].astype(int).map("subject_{:02d}".format)


def gating_f1(true, pred):
    t_ids, t = np.unique(true, return_inverse=True)
    p_ids, p = np.unique(pred, return_inverse=True)
    cont = np.zeros((len(t_ids), len(p_ids)))
    np.add.at(cont, (t, p), 1)
    prec = cont / cont.sum(0, keepdims=True)
    rec = cont / cont.sum(1, keepdims=True)
    f = np.where(cont > 0, 2 * prec * rec / (prec + rec + 1e-12), 0)
    rows, cols = linear_sum_assignment(-f)
    best = np.zeros(len(t_ids))
    best[rows] = f[rows, cols]
    w = cont.sum(1) / cont.sum()
    return float((best * w).sum()), dict(zip(t_ids.tolist(), best.round(3).tolist()))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels", required=True)
    ap.add_argument("--run", required=True)
    args = ap.parse_args()

    labels = pd.read_csv(args.labels)
    run = Path(args.run)
    out = {"run": str(run), "subjects": {}}

    pred_path = run / "predictions.csv"
    if pred_path.exists():
        pred = pd.read_csv(pred_path)
        pred.columns = [c.strip().lower() for c in pred.columns]
        pred["subject"] = norm_subject(pred["subject"])
        m = labels.merge(pred, on=["subject", "event_index"], how="left")
        m["population"] = m["population"].fillna("__missing__").astype(str)
        for subj, g in m.groupby("subject"):
            f1, per = gating_f1(g["label"].to_numpy(), g["population"].to_numpy())
            out["subjects"].setdefault(subj, {})["gating_f1"] = round(f1, 3)
            out["subjects"][subj]["f1_by_expert_pop"] = per
            out["subjects"][subj]["missing_events"] = int((g["population"] == "__missing__").sum())
        out["mean_gating_f1"] = round(np.mean([s["gating_f1"] for s in out["subjects"].values()]), 3)
    else:
        out["mean_gating_f1"] = None

    sum_path = run / "summary.csv"
    if sum_path.exists():
        s = pd.read_csv(sum_path)
        s.columns = [c.strip().lower() for c in s.columns]
        s["subject"] = norm_subject(s["subject"])
        errs = []
        for subj, g in labels.groupby("subject"):
            truth = truth_summary(g["truth_population"])
            row = s[s["subject"] == subj]
            for k, v in truth.items():
                got = float(row[k].iloc[0]) if len(row) and k in row else np.nan
                out["subjects"].setdefault(subj, {})[k] = {"truth": round(v, 1), "got": got}
                errs.append(abs(got - v))
        out["summary_mae_pp"] = round(float(np.nanmean(errs)), 2) if not np.all(np.isnan(errs)) else None
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
