"""Score the author's timed by-hand analysis of the FlowCAP-I HSCT task (the proposal's by-hand baseline) the way every
system was scored (baselines/score.py): summary error in percentage points against the FlowCAP expert labels, and, when
the gates are given as thresholds, gating F1 with the same Hungarian matching.

The by-hand folder (made for the author in OneDrive, "by-hand baseline"):
    summary.csv   subject,pct_donor_of_live,pct_mac1_of_donor,pct_mac1_of_host     (required)
    gates.csv     subject,gate,channel,op,value                                     (optional; enables gating F1)
                  subject "all" applies to every mouse; a mouse's own rows replace "all" rows for the same gate.
                  gate: live | donor | host | donor_mac1 | host_mac1; op: > or <; each gate is the AND of its rows.
                  live is under all events, donor and host under live, donor_mac1 under donor, host_mac1 under host.
    log.md        start and end time (HH:MM), the program and its version, anything that went wrong

    .venv/bin/python eval/score_byhand.py --dir <by-hand folder> \
        --labels ~/Code/cs2680-scratch/benchanalyst-data/labels/hsct_labels.csv \
        --fcs ~/Code/cs2680-scratch/benchanalyst-data/task_hsct
"""

import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "baselines"))
from score import gating_f1, norm_subject, truth_summary  # noqa: E402

GATES = ("live", "donor", "host", "donor_mac1", "host_mac1")
PARENT = {"live": None, "donor": "live", "host": "live", "donor_mac1": "donor", "host_mac1": "host"}


def read_fcs(path):
    import flowio
    f = flowio.FlowData(str(path))
    return pd.DataFrame(f.as_array(preprocess=False), columns=list(f.pnn_labels))


def rules_for(gates, subject):
    """{gate: [(channel, op, value)]} for one mouse: its own rows, else the "all" rows"""
    out = {}
    for g in GATES:
        own = gates[(gates["subject"] == subject) & (gates["gate"] == g)]
        rows = own if len(own) else gates[(gates["subject"] == "all") & (gates["gate"] == g)]
        out[g] = [(r.channel, r.op, float(r.value)) for r in rows.itertuples()]
    return out


def populations(ev, rules):
    """one label per event, in the scorer's population names, from the threshold gates"""
    inside = {}
    for g in GATES:
        m = np.ones(len(ev), bool) if PARENT[g] is None else inside[PARENT[g]].copy()
        for ch, op, v in rules[g]:
            if ch not in ev:
                raise SystemExit(f"gates.csv names channel {ch!r}; the files have {list(ev.columns)}")
            m &= (ev[ch].to_numpy() > v) if op == ">" else (ev[ch].to_numpy() < v)
        inside[g] = m
    lab = np.full(len(ev), "ungated", dtype=object)
    lab[~inside["live"]] = "dead"
    for side in ("donor", "host"):
        lab[inside[side] & inside[f"{side}_mac1"]] = f"{side}_mac1pos"
        lab[inside[side] & ~inside[f"{side}_mac1"]] = f"{side}_mac1neg"
    return lab


def minutes(log):
    times = re.findall(r"\b(\d{1,2}):(\d{2})\b", log)
    if len(times) < 2:
        return None
    (h0, m0), (h1, m1) = times[0], times[1]
    d = (int(h1) * 60 + int(m1)) - (int(h0) * 60 + int(m0))
    return d if d >= 0 else d + 24 * 60


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--labels", required=True)
    ap.add_argument("--fcs", required=True)
    a = ap.parse_args()
    d, labels = Path(a.dir), pd.read_csv(a.labels)
    out = {"subjects": {}}

    s = pd.read_csv(d / "summary.csv")
    s.columns = [c.strip().lower() for c in s.columns]
    s["subject"] = norm_subject(s["subject"])
    errs = []
    for subj, g in labels.groupby("subject"):
        row = s[s["subject"] == subj]
        for k, v in truth_summary(g["truth_population"]).items():
            got = float(row[k].iloc[0]) if len(row) and k in row and pd.notna(row[k].iloc[0]) else np.nan
            out["subjects"].setdefault(subj, {})[k] = {"truth": round(v, 1), "got": got}
            errs.append(abs(got - v))
    out["summary_mae_pp"] = None if np.all(np.isnan(errs)) else round(float(np.nanmean(errs)), 2)
    out["summary_max_pp"] = None if np.all(np.isnan(errs)) else round(float(np.nanmax(errs)), 2)

    if (d / "gates.csv").exists():
        gates = pd.read_csv(d / "gates.csv", dtype={"subject": str})
        gates.columns = [c.strip().lower() for c in gates.columns]
        gates["subject"] = gates["subject"].str.strip().map(
            lambda x: "all" if x.lower() == "all" else norm_subject(pd.Series([x])).iloc[0])
        gates["gate"], gates["op"] = gates["gate"].str.strip(), gates["op"].str.strip()
        f1s = []
        for subj, g in labels.groupby("subject"):
            ev = read_fcs(Path(a.fcs) / f"{subj}.fcs")
            pred = populations(ev, rules_for(gates, subj))[g["event_index"].to_numpy()]
            f1, per = gating_f1(g["label"].to_numpy(), pred)
            out["subjects"][subj]["gating_f1"] = round(f1, 3)
            f1s.append(f1)
        out["mean_gating_f1"] = round(float(np.mean(f1s)), 3)
    else:
        out["mean_gating_f1"] = None

    log = (d / "log.md").read_text() if (d / "log.md").exists() else ""
    out["minutes"] = minutes(log)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
