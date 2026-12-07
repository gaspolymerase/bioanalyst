"""Synthetic plate-reader experiments with known answers, for testing and evaluation.

One task folder holds up to three plates:

  viability   CellTiter-Glo luminescence, 96 wells: three compounds (CMP-A, CMP-B, CMP-C) in a
              9-point 3-fold series from 10 uM (rows A-C, D-F, G-H), vehicle and positive-control
              (max kill) wells in columns 1 and 11, blanks (medium only) in column 12.
  bca         BCA absorbance at 562 nm: BSA standards 0-2000 ug/mL in duplicate (a slightly curved
              response, so a quadratic fits better), 16 lysates in triplicate with their dilution;
              one lysate above and one below the standard range.
  luciferase  dual-luciferase: firefly and renilla grids in one export, inner wells only;
              vehicle, three treatments and an inhibitor; renilla varies per well (transfection).

Planted problems (viability plate):
  edge_effect      outer wells read 30% low (evaporation)
  saturated_wells  four bright wells read OVRFLW
  incomplete_curve CMP-C's true IC50 is 30 uM, above the top dose (10 uM)
  bad_zprime       vehicle wells scatter (CV ~35%), so Z' < 0.5

Writes the plate exports, plate maps (long tables: well,role,name,conc[,dilution]) and task.md into
DIR, and the known answers to DIR_truth.json next to it (outside DIR, so the system under test
never sees them).

Usage: python -m benchanalyst.synth_platereader --out DIR [--seed N] [--plant edge_effect,...]
"""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

ROWS = "ABCDEFGH"
PLANTS = ("edge_effect", "saturated_wells", "incomplete_curve", "bad_zprime")
COMPOUNDS = {"CMP-A": (0.05, 1.0), "CMP-B": (0.3, 1.5), "CMP-C": (0.6, 1.5)}   # IC50 (uM), Hill
TOP_DOSE = 10.0

TASK_HEAD = """# Plate-reader analysis task

The files in this folder are plate-reader exports and plate maps from one experiment. Each plate
map (`*_layout.csv`) gives every well a role (blank, vehicle, positive, compound, standard,
sample), a name, and where relevant a concentration and a dilution factor.
"""
TASK_VIABILITY = """
## Viability (CellTiter-Glo)

`viability.csv` is the luminescence export (RLU) of a 96-well CellTiter-Glo assay after 72 h;
`viability_layout.csv` is its plate map. Vehicle wells (0.1% DMSO) are 100% viability, positive
wells (1 uM staurosporine, max kill) are 0%, blank wells are medium without cells. Compounds
CMP-A, CMP-B and CMP-C were tested in a 9-point 3-fold series from 10 uM (conc in uM).

Write `ic50.csv` with columns `compound,ic50,ci_low,ci_high,hill,status` (IC50 and its 95% CI in
uM; status `ok`, `> max dose` or `< min dose`).
"""
TASK_BCA = """
## Protein (BCA)

`bca.csv` is the 562 nm absorbance of a BCA assay; `bca_layout.csv` is its plate map, with the BSA
standard concentrations (ug/mL) in the conc column and each lysate's dilution factor in the
dilution column.

Write `protein.csv` with columns `sample,conc,status` (ug/mL in the undiluted lysate; status
`ok`, `<LLOQ` or `>ULOQ`).
"""
TASK_LUC = """
## Reporter (dual-luciferase)

`luciferase.csv` holds two reads of one plate: the first grid is firefly, the second renilla.
`luciferase_layout.csv` is the plate map. Normalize firefly to renilla in each well and report
each condition's fold change over vehicle.

Write `reporter.csv` with columns `condition,fold`.
"""


def truth_path(task_dir):
    task_dir = Path(task_dir)
    return task_dir.parent / f"{task_dir.name}_truth.json"


def _grid(values, title=None, fmt="{:.0f}"):
    lines = ([title] if title else []) + ["," + ",".join(str(c) for c in range(1, 13))]
    for r in ROWS:
        cells = []
        for c in range(1, 13):
            v = values.get(f"{r}{c}")
            cells.append("" if v is None else (v if isinstance(v, str) else fmt.format(v)))
        lines.append(r + "," + ",".join(cells))
    return lines


def _write_layout(path, layout):
    rows = [{"well": w, **d} for w, d in sorted(layout.items(), key=lambda t: (t[0][0], int(t[0][1:])))]
    pd.DataFrame(rows).to_csv(path, index=False)


def is_outer(w):
    return w[0] in "AH" or int(w[1:]) in (1, 12)


# ------------------------------------------------------------------ viability
def make_viability(out, rng, plant=()):
    blank, window = 300.0, 60000.0
    doses = TOP_DOSE / 3.0 ** np.arange(9)          # column 2 = 10 uM ... column 10
    comps = dict(COMPOUNDS)
    if "incomplete_curve" in plant:
        comps["CMP-C"] = (30.0, 1.2)
    rows_of = {"CMP-A": "ABC", "CMP-B": "DEF", "CMP-C": "GH"}
    layout, true_v = {}, {}
    for r in ROWS:
        for c in (1, 11):
            role = "vehicle" if r in "ABCD" else "positive"
            layout[f"{r}{c}"] = {"role": role, "name": role, "conc": ""}
            true_v[f"{r}{c}"] = 1.0 if role == "vehicle" else 0.0
        if r in "ABCD":
            layout[f"{r}12"] = {"role": "blank", "name": "blank", "conc": ""}
    for cmp_, rows in rows_of.items():
        ic50, h = comps[cmp_]
        for r in rows:
            for k, d in enumerate(doses):
                w = f"{r}{k + 2}"
                layout[w] = {"role": "compound", "name": cmp_, "conc": float(f"{d:.6g}")}
                true_v[w] = 1.0 / (1.0 + (d / ic50) ** h)
    sig = {}
    for w, info in layout.items():
        if info["role"] == "blank":
            sig[w] = blank * rng.lognormal(0, 0.05)
            continue
        v = true_v[w]
        cell = (0.01 + 0.99 * v) * window        # max-kill wells keep 1% of the signal
        noise = 0.05
        if "bad_zprime" in plant and info["role"] == "vehicle":
            noise = 0.35
        cell *= rng.lognormal(0, noise)
        if "edge_effect" in plant and is_outer(w):
            cell *= 0.7
        sig[w] = blank + cell + rng.normal(0, 0.005 * window)
    vals = {w: s for w, s in sig.items()}
    sat = []
    if "saturated_wells" in plant:
        bright = [w for w in layout if layout[w]["role"] == "vehicle"
                  or (layout[w]["role"] == "compound" and int(w[1:]) == 10)]
        sat = sorted(rng.choice(bright, 4, replace=False).tolist())
        for w in sat:
            vals[w] = "OVRFLW"
    lines = ["Plate reader export", "Assay,CellTiter-Glo", "Read,Luminescence (RLU)", ""] + _grid(vals)
    (out / "viability.csv").write_text("\n".join(lines) + "\n")
    _write_layout(out / "viability_layout.csv", layout)
    truth = {}
    for cmp_, (ic50, h) in comps.items():
        st = "> max dose" if ic50 > TOP_DOSE else ("< min dose" if ic50 < doses.min() else "ok")
        truth[cmp_] = {"ic50": ic50, "hill": h, "expected_status": st}
    return {"ic50": truth, "saturated_wells": sat, "min_dose": float(doses.min()), "max_dose": TOP_DOSE}


# ------------------------------------------------------------------------ BCA
def bca_od(x):
    return 0.095 + 0.00105 * x - 1.1e-7 * x * x


def make_bca(out, rng):
    stds = [0, 25, 125, 250, 500, 750, 1000, 1500, 2000]
    wells = [f"{r}{c}" for c in range(1, 13) for r in ROWS]   # column-major
    it = iter(wells)
    layout, od = {}, {}

    def put(role, name, conc, x_well, k, dil=""):
        for _ in range(k):
            w = next(it)
            layout[w] = {"role": role, "name": name, "conc": conc, "dilution": dil}
            od[w] = bca_od(x_well) * rng.lognormal(0, 0.02) + rng.normal(0, 0.004)
    for s in stds:
        put("standard", f"BSA_{s}", s, s, 2)
    truth = []
    n = 16
    lo_i, hi_i = int(rng.integers(n)), None
    while hi_i is None or hi_i == lo_i:
        hi_i = int(rng.integers(n))
    for i in range(n):
        dil = float(rng.choice([5, 10]))
        if i == lo_i:
            xw = float(rng.uniform(4, 15))                  # below the lowest standard (25)
        elif i == hi_i:
            xw = float(rng.uniform(2400, 2900))             # above the top standard (2000)
        else:
            xw = float(np.exp(rng.uniform(np.log(80), np.log(1800))))
        name = f"L{i + 1:02d}"
        put("sample", name, "", xw, 3, dil)
        truth.append({"sample": name, "true_conc": xw * dil, "true_conc_well": xw, "dilution": dil,
                      "expected_status": "<LLOQ" if xw < 25 else (">ULOQ" if xw > 2000 else "ok")})
    lines = ["Plate reader export", "Assay,BCA", "Read,Absorbance 562nm", ""] + _grid(od, fmt="{:.4f}")
    (out / "bca.csv").write_text("\n".join(lines) + "\n")
    _write_layout(out / "bca_layout.csv", layout)
    return truth


# ----------------------------------------------------------------- luciferase
LUC_CONDITIONS = {"vehicle": 1.0, "TNF_1ng": 3.0, "TNF_10ng": 8.0, "TNF_10ng+inhibitor": 2.0, "inhibitor": 0.8}


def make_luciferase(out, rng):
    inner = [f"{r}{c}" for r in ROWS[1:7] for c in range(2, 12)]   # rows B-G, columns 2-11
    it = iter(inner)
    layout, ff, rl = {}, {}, {}
    for cond, ratio in LUC_CONDITIONS.items():
        for _ in range(6):
            w = next(it)
            layout[w] = {"role": "vehicle" if cond == "vehicle" else "sample", "name": cond}
            ren = 20000 * rng.lognormal(0, 0.3)
            rl[w] = 40 + ren + rng.normal(0, 20)
            ff[w] = 50 + 0.5 * ratio * ren * rng.lognormal(0, 0.06) + rng.normal(0, 20)
    for _ in range(4):
        w = next(it)
        layout[w] = {"role": "blank", "name": "untransfected"}
        rl[w] = 40 * rng.lognormal(0, 0.1)
        ff[w] = 50 * rng.lognormal(0, 0.1)
    lines = (["Dual-Luciferase export", ""] + _grid(ff, "Firefly") + [""] + _grid(rl, "Renilla"))
    (out / "luciferase.csv").write_text("\n".join(lines) + "\n")
    _write_layout(out / "luciferase_layout.csv", layout)
    return dict(LUC_CONDITIONS)


# ----------------------------------------------------------------------- task
def make_task(out, seed=0, plant=(), parts=("viability", "bca", "luciferase")):
    bad = [p for p in plant if p not in PLANTS]
    if bad:
        raise ValueError(f"unknown planted problems {bad}; known: {PLANTS}")
    rng = np.random.default_rng(seed)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    truth = {"seed": seed, "plant": list(plant)}
    text = TASK_HEAD
    if "viability" in parts:
        truth["viability"] = make_viability(out, rng, plant)
        text += TASK_VIABILITY
    if "bca" in parts:
        truth["protein"] = make_bca(out, rng)
        text += TASK_BCA
    if "luciferase" in parts:
        truth["reporter_fold"] = make_luciferase(out, rng)
        text += TASK_LUC
    (out / "task.md").write_text(text)
    truth_path(out).write_text(json.dumps(truth, indent=1))
    return truth


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--plant", default="")
    ap.add_argument("--parts", default="viability,bca,luciferase")
    a = ap.parse_args()
    t = make_task(a.out, a.seed, [p for p in a.plant.split(",") if p], a.parts.split(","))
    print(json.dumps({k: v for k, v in t.items() if k != "protein"}, indent=1))


if __name__ == "__main__":
    main()
