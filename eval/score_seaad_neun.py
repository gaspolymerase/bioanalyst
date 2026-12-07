"""SEA-AD NeuN scoring with the column choice fixed (found 2026-11-25, after the held-out v1.2 suite).

eval/score_seaad.py (frozen at eval-v1.1 and eval-v1.2, left unchanged) scores the first summary.csv column whose name
contains "per_mm2" or "density". The sheet asks for `layer,neun_pos_per_mm2`. When a run writes a wider table that
lists `nuclei_density_per_mm2` (all nuclei) before `neun_pos_density_per_mm2`, the frozen scorer scores the all-nuclei
density as if it were the NeuN-positive density. This scorer picks the column this way instead:

  1. `neun_pos_per_mm2` (the sheet's name), case-insensitive;
  2. else a column naming NeuN and a density (`neun` and `per_mm2` or `density`), not a spread column (`_sd`, `_se`);
  3. else the frozen rule (so runs with a single density column score the same as before).

Everything else (layer matching, errors, pooling) is the frozen scorer's.

--layer-from-values (added 2026-11-26, after the Ornith held-out arm, secondary only): when the table has no column
named like "layer" but one column's values are all layer names (Layer1 ... Layer5-6), that column is used as the layer.
This scores runs that wrote the per-layer numbers under another column name (e.g. `sample`), which the sheet's format
does not allow; the strict numbers stay primary.

    python eval/score_seaad_neun.py --pair LABELS.csv RUN [--pair ...]           # as score_seaad.py
    python eval/score_seaad_neun.py --audit RESULTS_DIR [RESULTS_DIR ...]         # every run under seaad/: frozen vs fixed
"""

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import score_seaad as frozen  # noqa: E402

LABELS = Path.home() / "Code/cs2680-scratch/benchanalyst-data/labels"
DONOR = re.compile(r"H2\d\.33\.\d{3}")


def pick(columns):
    cols = [c.strip().lower() for c in columns]
    if "neun_pos_per_mm2" in cols:
        return "neun_pos_per_mm2"
    spread = re.compile(r"_(sd|se|sem|ci\w*)$")
    c = next((c for c in cols if "neun" in c and ("per_mm2" in c or "density" in c) and not spread.search(c)), None)
    return c or next((c for c in cols if "per_mm2" in c or "density" in c), None)


def frozen_pick(columns):
    cols = [c.strip().lower() for c in columns]
    return next((c for c in cols if "per_mm2" in c or "density" in c), None)


LAYER_FROM_VALUES = False
LAYER_RE = re.compile(r"^\s*layer\s*[0-9][0-9-]*\s*$", re.I)


def one(labels, run):
    """frozen.one with the fixed column: the summary is rewritten in memory to hold only that column."""
    p = Path(run) / "summary.csv"
    if not p.exists():
        return frozen.one(labels, run)
    s = pd.read_csv(p)
    s.columns = [c.strip().lower() for c in s.columns]
    col = pick(s.columns)
    lay = next((c for c in s.columns if "layer" in c), None)
    if lay is None and LAYER_FROM_VALUES:
        lay = next((c for c in s.columns if len(s) and s[c].astype(str).map(lambda v: bool(LAYER_RE.match(str(v)))).all()),
                   None)
    truth = pd.read_csv(labels)
    out = {"run": str(run), "donor": str(truth.donor.iloc[0]), "column": col}
    if col is None or lay is None:
        return out | {"scored": False, "why": f"columns {list(s.columns)}"}, None
    s[lay] = s[lay].astype(str).str.replace(" ", "").str.replace("layer", "Layer", case=False)
    m = truth.merge(s[[lay, col]].rename(columns={lay: "layer", col: "got"}), on="layer", how="left")
    m["got"] = pd.to_numeric(m.got, errors="coerce")
    m["abs_err"] = (m.got - m.neun_pos_per_mm2).abs()
    m["rel_err"] = m.abs_err / m.neun_pos_per_mm2
    out |= {"layers": m[["layer", "neun_pos_per_mm2", "got"]].round(1).to_dict("records"),
            "mae_per_mm2": round(float(m.abs_err.mean()), 1), "median_rel_err": round(float(m.rel_err.median()), 3),
            "missing_layers": int(m.got.isna().sum())}
    return out, m


def pooled(frames):
    if not frames:
        return {"pooled_pairs": 0}
    a = pd.concat(frames).dropna(subset=["got"])
    r = float(np.corrcoef(a.got, a.neun_pos_per_mm2)[0, 1]) if len(a) > 2 else None
    return {"pooled_pairs": len(a), "pearson_r": None if r is None else round(r, 3),
            "mae_per_mm2": round(float(a.abs_err.mean()), 1), "median_rel_err": round(float(a.rel_err.median()), 3)}


def audit(roots):
    groups = defaultdict(list)
    for root in roots:
        for run in sorted(Path(root).rglob("*")):
            if not run.is_dir() or run.parent.name != "seaad" or not DONOR.search(run.name):
                continue
            donor = DONOR.search(run.name).group(0)
            lab = LABELS / f"seaad_{donor}_NEUN.csv"
            if lab.exists():
                groups[(str(run.parent), DONOR.sub("*", run.name))].append((lab, run))
    rows = []
    for (parent, pat), pairs in sorted(groups.items()):
        fz, fx, changed, scored = [], [], 0, 0
        for lab, run in pairs:
            _, m0 = frozen.one(lab, run)
            rec, m1 = one(lab, run)
            if m0 is not None:
                fz.append(m0)
            if m1 is not None:
                fx.append(m1)
                scored += 1
            p = run / "summary.csv"
            if p.exists() and frozen_pick(pd.read_csv(p, nrows=0).columns) != rec.get("column"):
                changed += 1
        rows.append({"results": parent, "runs": pat, "n_runs": len(pairs), "scored": scored,
                     "column_changed": changed, "frozen": pooled(fz), "fixed": pooled(fx)})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pair", nargs=2, action="append", metavar=("LABELS", "RUN"))
    ap.add_argument("--audit", nargs="+")
    ap.add_argument("--layer-from-values", action="store_true")
    a = ap.parse_args()
    global LAYER_FROM_VALUES
    LAYER_FROM_VALUES = a.layer_from_values
    if a.audit:
        for r in audit(a.audit):
            print(json.dumps(r))
        return
    frames = []
    for labels, run in a.pair or []:
        rec, m = one(labels, run)
        print(json.dumps(rec))
        if m is not None:
            frames.append(m.assign(run=run))
    if len(frames) > 1:
        print(json.dumps(pooled(frames)))


if __name__ == "__main__":
    main()
