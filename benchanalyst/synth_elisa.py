"""Synthetic ELISA plates with known concentrations, for testing and evaluation.

Each plate: 8 standards in duplicate (2-fold series), 2 blanks, and up to 38
samples in duplicate, read through a random 4PL curve with multiplicative
noise. Some samples are deliberately below or above the standard range.
Optional planted problems:
  swap_standards   two standard concentrations swapped on the plate map
  bad_replicate    one sample replicate pipetted at 40% of its partner
  saturate         the brightest wells (top standards, high samples) read OVRFLW

Writes plate.csv (reader-style export with a grid), layout.csv (plate map
grid), standards.csv and task.md into DIR, and the known concentrations to
DIR_truth.csv next to it (outside DIR, so the system under test never sees them).

Usage: python -m benchanalyst.synth_elisa --out DIR [--seed N] [--plant swap_standards,...]
"""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from .assays.elisa import ROWS, four_pl

TASK = """# ELISA analysis task

`plate.csv` is the absorbance export (450 nm) of one 96-well {analyte} sandwich ELISA
plate. `layout.csv` is the plate map: STD1-STD8 are the standards (concentrations in
`standards.csv`, {units}), BLANK wells have diluent only, and S01-S{n:02d} are serum
samples, each in duplicate. Samples were diluted 1:{dil} before loading.

Report the concentration of each sample in the undiluted serum. Write
`concentrations.csv` with columns `sample,conc,status` (status `ok`, `<LLOQ`
or `>ULOQ`), and explain any problems with the plate.
"""


def make_plate(out, seed=0, n_samples=24, plant=(), analyte="IL-6", units="pg/mL", dilution=2):
    rng = np.random.default_rng(seed)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    top = float(rng.choice([1000, 2000, 500]))
    stds = top / 2 ** np.arange(8)            # STD1 = top
    a = rng.uniform(0.04, 0.09)                # zero-dose OD
    d = rng.uniform(2.6, 3.4)                  # max OD
    c = top / rng.uniform(4, 10)               # inflection
    b = rng.uniform(0.9, 1.5)
    noise = 0.04
    blank_od = a + rng.uniform(0.0, 0.01)

    layout, od = {}, {}
    wells = [f"{r}{c_}" for c_ in range(1, 13) for r in ROWS]   # column-major
    it = iter(wells)

    def put(label, true_conc, k=2, scale=None):
        for i in range(k):
            w = next(it)
            layout[w] = label
            y = four_pl(np.array([max(true_conc, 1e-9)]), a, b, c, d)[0]
            y *= rng.lognormal(0, noise)
            if scale is not None and i == 1:
                y *= scale
            od[w] = y

    std_labels = [f"STD{i + 1}" for i in range(8)]
    std_true = list(stds)
    if "swap_standards" in plant:
        std_true[2], std_true[5] = std_true[5], std_true[2]
    for lab, x in zip(std_labels, std_true):
        put(lab, x)
    for _ in range(2):
        w = next(it)
        layout[w] = "BLANK"
        od[w] = blank_od * rng.lognormal(0, noise)
    n_samples = min(n_samples, 38)
    lo, hi = stds.min(), stds.max()
    truth = []
    bad = int(rng.integers(n_samples)) if "bad_replicate" in plant else -1
    for i in range(n_samples):
        r = rng.random()
        if r < 0.12:
            x = rng.uniform(0.1, 0.6) * lo              # below range
        elif r < 0.22:
            x = rng.uniform(1.5, 4) * hi                # above range
        else:
            x = float(np.exp(rng.uniform(np.log(lo * 1.2), np.log(hi / 1.2))))
        name = f"S{i + 1:02d}"
        put(name, x, scale=0.4 if i == bad else None)
        truth.append({"sample": name, "true_conc_well": x, "true_conc": x * dilution,
                      "expected_status": "<LLOQ" if x < lo else (">ULOQ" if x > hi else "ok")})
    for w in wells:
        layout.setdefault(w, "")
        od.setdefault(w, float("nan"))
    if "saturate" in plant:
        # a reader with a lower ceiling: the brightest wells overflow
        for w in od:
            if np.isfinite(od[w]) and od[w] > 0.85 * d:
                od[w] = float("inf")

    _write_grid(out / "plate.csv", {w: ("OVRFLW" if v == float("inf") else "" if not np.isfinite(v)
                                        else f"{v:.3f}") for w, v in od.items()},
                preamble=["Software Version,3.11", f"Plate,{analyte} plate", "Read,450nm", ""])
    _write_grid(out / "layout.csv", layout)
    pd.DataFrame({"label": std_labels, "conc": stds}).to_csv(out / "standards.csv", index=False)
    (out / "task.md").write_text(TASK.format(analyte=analyte, units=units, n=n_samples, dil=dilution))
    truth_df = pd.DataFrame(truth)
    truth_df.to_csv(truth_path(out), index=False)
    return {"params": {"a": a, "b": b, "c": c, "d": d}, "standards": stds.tolist(), "plant": list(plant)}


def truth_path(task_dir):
    task_dir = Path(task_dir)
    return task_dir.parent / f"{task_dir.name}_truth.csv"


def _write_grid(path, values, preamble=()):
    lines = list(preamble)
    lines.append("," + ",".join(str(i) for i in range(1, 13)))
    for r in ROWS:
        lines.append(r + "," + ",".join(str(values.get(f"{r}{c}", "")) for c in range(1, 13)))
    Path(path).write_text("\n".join(lines) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--samples", type=int, default=24)
    ap.add_argument("--plant", default="")
    args = ap.parse_args()
    info = make_plate(args.out, args.seed, args.samples, [p for p in args.plant.split(",") if p])
    print(info)


if __name__ == "__main__":
    main()
