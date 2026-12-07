"""Synthetic qPCR plates with known fold changes, for testing and evaluation.

One 384-well QuantStudio-style run: biological samples in two groups (vehicle
C01.., treated T01..), each in triplicate wells for two reference genes
(GAPDH, ACTB) and two target genes (IL6 up, TNF down); a 5-point 10-fold
dilution series of pooled cDNA for every gene in triplicate; and two NTC wells
per gene ("Undetermined"). Ct values follow
    Ct = C0 - log(input x expression) / log(amplification factor)
with per-sample input amount variation (cancelled by the reference genes),
biological variation of the target genes, and technical noise per well.

Optional planted problems:
  ntc_contamination   IL6 NTC wells amplify at Ct ~30 (block finding)
  high_replicate_sd   one sample's TNF wells spread by +/-0.45 Ct, no single outlier
  unstable_reference  GAPDH Ct is 1.5 cycles higher in treated samples
  low_efficiency      IL6 amplifies at 80% efficiency (Pfaffl needed)
  outlier_well        one IL6 well of one sample reads 2.5 Ct late (dropped)

Writes results.csv (export with a metadata header and a [Results] block) and
task.md into DIR, and the truth to DIR_truth.csv next to it (outside DIR):
one row per sample x target with the true fold change vs the vehicle mean,
and the true group fold change.

make_quantstudio_xlsx(DIR, ...) writes the same run as a QuantStudio .xlsx export with Results,
Amplification Data and Melt Curve Raw Data sheets, with optional melt problems:
  primer_dimer   two TNF wells of one sample get a second melt peak 8 degC below the product (40% height)
  tm_shift       one IL6 well melts 3 degC above the others
  ntc_dimer      the ACTB NTC wells show a primer-dimer peak (and amplify late, Ct ~37)

Usage: python -m benchanalyst.synth_qpcr --out DIR [--seed N] [--plant low_efficiency,...]
"""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

PLANTS = ("ntc_contamination", "high_replicate_sd", "unstable_reference", "low_efficiency", "outlier_well")
REFS = ("GAPDH", "ACTB")
TARGETS = {"IL6": 8.0, "TNF": 0.5}            # true group fold change, treated vs vehicle
C0 = {"GAPDH": 18.0, "ACTB": 19.5, "IL6": 27.0, "TNF": 26.0}   # Ct at unit input, control level
ROWS = "ABCDEFGHIJKLMNOP"

TASK = """# qPCR analysis task

`results.csv` is the QuantStudio export of one 384-well SYBR Green run. Samples
C01-C{n:02d} are vehicle-treated cultures and T01-T{n:02d} are LPS-treated cultures (one
culture per sample; each sample was run in triplicate wells). Targets: IL6 and TNF;
GAPDH and ACTB are the reference genes. Each gene has a 10-fold dilution series of
pooled cDNA (task STANDARD, quantities in the export) and NTC wells.

Report the expression of IL6 and TNF in each sample relative to the vehicle group,
normalized to both reference genes. Write `fold_changes.csv` with columns
`sample,target,fold_change`, compare LPS with vehicle for each target, and explain any
problems with the run.
"""


def truth_path(task_dir):
    task_dir = Path(task_dir)
    return task_dir.parent / f"{task_dir.name}_truth.csv"


def make_run(out, seed=0, n_per_group=4, plant=(), tech_sd=0.08, bio_sd=0.25):
    rng = np.random.default_rng(seed)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    bad = [p for p in plant if p not in PLANTS]
    if bad:
        raise ValueError(f"unknown plant {bad}; choose from {PLANTS}")
    genes = list(REFS) + list(TARGETS)
    # amplification factor per cycle: 97-101% efficient, so 2^-ddCt is close to the truth
    amp = {g: float(rng.uniform(1.97, 2.01)) for g in genes}
    if "low_efficiency" in plant:
        amp["IL6"] = 1.80

    def ct_of(g, quantity):
        """Ct for a relative template amount (1 = control expression at unit input)."""
        return C0[g] - np.log(quantity) / np.log(amp[g])

    wells = iter(f"{r}{c}" for r in ROWS for c in range(1, 25))
    rows, truth = [], []
    samples = [(f"C{i + 1:02d}", "vehicle") for i in range(n_per_group)] + \
              [(f"T{i + 1:02d}", "LPS") for i in range(n_per_group)]
    # biological expression (log2) of each target per sample, then centred so the
    # vehicle mean is exactly 0 and the treated mean exactly log2(fold change)
    expr = {}
    for t, fc in TARGETS.items():
        v = {s: rng.normal(0, bio_sd) for s, _ in samples}
        for grp, mu in (("vehicle", 0.0), ("LPS", np.log2(fc))):
            ss = [s for s, g in samples if g == grp]
            m = np.mean([v[s] for s in ss])
            for s in ss:
                v[s] = v[s] - m + mu
        expr[t] = v
    hi_sd_sample = samples[1][0]
    outlier_sample = samples[n_per_group + 2][0]
    for s, grp in samples:
        inp = 2 ** rng.normal(0, 0.4)                  # input amount, same for every gene of a sample
        for g in genes:
            level = inp * (2 ** expr[g][s] if g in TARGETS else 1.0)
            if g == "GAPDH" and grp == "LPS" and "unstable_reference" in plant:
                level /= amp[g] ** 1.5                 # 1.5 cycles later
            base = ct_of(g, level)
            offs = rng.normal(0, tech_sd, 3)
            if g == "TNF" and s == hi_sd_sample and "high_replicate_sd" in plant:
                offs = np.array([-0.45, 0.0, 0.45]) + rng.normal(0, 0.03, 3)
            if g == "IL6" and s == outlier_sample and "outlier_well" in plant:
                offs[2] += 2.5
            for o in offs:
                rows.append({"Well Position": next(wells), "Sample Name": s, "Target Name": g, "Task": "UNKNOWN",
                             "CT": f"{base + o:.3f}", "Quantity": ""})
        for t in TARGETS:
            truth.append({"sample": s, "group": grp, "target": t, "true_fold_change": 2 ** expr[t][s],
                          "true_group_fold_change": TARGETS[t] if grp == "LPS" else 1.0})
    for g in genes:
        for q in (100.0, 10.0, 1.0, 0.1, 0.01):
            for _ in range(3):
                # dilution series of pooled cDNA: quantity relative to a unit-input sample
                rows.append({"Well Position": next(wells), "Sample Name": f"STD_{q:g}", "Target Name": g,
                             "Task": "STANDARD", "CT": f"{ct_of(g, q) + rng.normal(0, tech_sd):.3f}",
                             "Quantity": f"{q:g}"})
        for _ in range(2):
            ct = "Undetermined"
            if g == "IL6" and "ntc_contamination" in plant:
                ct = f"{30 + rng.normal(0, 0.3):.3f}"
            rows.append({"Well Position": next(wells), "Sample Name": "NTC", "Target Name": g, "Task": "NTC",
                         "CT": ct, "Quantity": ""})
    df = pd.DataFrame(rows)
    df.insert(0, "Well", range(1, len(df) + 1))
    df["Reporter"] = "SYBR"
    pre = ["* Block Type = 384-Well Block", "* Chemistry = SYBR_GREEN",
           "* Experiment Name = synthetic qPCR run", "* Instrument Type = QuantStudio(TM) 7 Flex System", "",
           "[Results]"]
    (out / "results.csv").write_text("\n".join(pre) + "\n" + df.to_csv(index=False))
    (out / "task.md").write_text(TASK.format(n=n_per_group))
    pd.DataFrame(truth).to_csv(truth_path(out), index=False)
    return {"amplification_factor": amp, "plant": list(plant), "high_sd_sample": hi_sd_sample,
            "outlier_sample": outlier_sample, "samples": dict(samples)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--per-group", type=int, default=4)
    ap.add_argument("--plant", default="")
    args = ap.parse_args()
    print(make_run(args.out, args.seed, args.per_group, [p for p in args.plant.split(",") if p]))


if __name__ == "__main__":
    main()


MELT_TM = {"GAPDH": 84.0, "ACTB": 86.5, "IL6": 81.0, "TNF": 83.0}
MELT_PLANTS = ("primer_dimer", "tm_shift", "ntc_dimer")


def _melt_fluor(temps, peaks, rng, noise=0.004):
    """Raw melt fluorescence: 1 - sum of logistic melting transitions (height h at Tm), plus a sloping baseline."""
    f = 0.2 * (95 - temps) / 30
    for tm, h in peaks:
        f = f + h / (1 + np.exp((temps - tm) / 0.45))
    return f + rng.normal(0, noise, len(temps))


def _amp_curve(ct, cycles, rng):
    """A sigmoid amplification curve (Delta Rn) that crosses 0.2 at Ct (flat for not detected)."""
    if not np.isfinite(ct):
        return rng.normal(0, 0.005, len(cycles))
    fmax, k = 2.0, 1.6
    c50 = ct + k * np.log(fmax / 0.2 - 1)
    return fmax / (1 + np.exp(-(cycles - c50) / k)) + rng.normal(0, 0.005, len(cycles))


def make_quantstudio_xlsx(out, seed=0, plant=(), melt_plant=(), n_per_group=4, name="run.xlsx"):
    """The make_run plate as a QuantStudio workbook (Results, Amplification Data, Melt Curve Raw Data).
    Returns make_run's info plus the planted melt wells."""
    import openpyxl
    out = Path(out)
    info = make_run(out, seed=seed, plant=plant, n_per_group=n_per_group)
    rng = np.random.default_rng(seed + 100)
    lines = (out / "results.csv").read_text().splitlines()
    df = pd.read_csv(out / "results.csv", skiprows=lines.index("[Results]") + 1)
    (out / "results.csv").unlink()
    bad = [p for p in melt_plant if p not in MELT_PLANTS]
    if bad:
        raise ValueError(f"unknown melt plant {bad}; choose from {MELT_PLANTS}")
    dimer_sample = "C02"
    shift_well = None
    if "ntc_dimer" in melt_plant:
        df.loc[(df["Task"] == "NTC") & (df["Target Name"] == "ACTB"), "CT"] = "37.2"
    temps = np.round(np.arange(60.0, 95.01, 0.25), 2)
    cycles = np.arange(1, 41, dtype=float)
    amp_rows, melt_rows, planted = [], [], {"primer_dimer": [], "tm_shift": [], "ntc_dimer": []}
    for i, r in df.iterrows():
        ct = pd.to_numeric(r["CT"], errors="coerce")
        g, task = r["Target Name"], r["Task"]
        tm = MELT_TM[g] + rng.normal(0, 0.1)
        peaks = [] if (task == "NTC" and not np.isfinite(ct)) else [(tm, 1.0)]
        if "primer_dimer" in melt_plant and g == "TNF" and r["Sample Name"] == dimer_sample:
            peaks.append((tm - 8.0, 0.4))
            planted["primer_dimer"].append(r["Well Position"])
        if "tm_shift" in melt_plant and g == "IL6" and task == "UNKNOWN" and shift_well is None \
                and r["Sample Name"] == "C03":
            peaks = [(tm + 3.0, 1.0)]
            shift_well = r["Well Position"]
            planted["tm_shift"].append(shift_well)
        if "ntc_dimer" in melt_plant and g == "ACTB" and task == "NTC":
            peaks = [(tm - 9.0, 0.35)]
            planted["ntc_dimer"].append(r["Well Position"])
        f = _melt_fluor(temps, peaks, rng)
        d = -np.gradient(f, temps)
        for t, fv, dv in zip(temps, f, d):
            melt_rows.append([int(r["Well"]), r["Well Position"], float(t), float(fv), float(dv), g])
        a = _amp_curve(ct, cycles, rng)
        for c, av in zip(cycles, a):
            amp_rows.append([int(r["Well"]), r["Well Position"], int(c), g, float(av + 0.5), float(av)])
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Results"
    for line in ("Block Type", "Chemistry", "Experiment Name", "Instrument Type"):
        ws.append([line, {"Block Type": "384-Well Block", "Chemistry": "SYBR_GREEN",
                          "Experiment Name": "synthetic qPCR run",
                          "Instrument Type": "QuantStudio(TM) 7 Flex System"}[line]])
    ws.append([])
    cols = ["Well", "Well Position", "Omit", "Sample Name", "Target Name", "Task", "Reporter", "CT", "Quantity"]
    ws.append(cols)
    for _, r in df.iterrows():
        q = pd.to_numeric(r["Quantity"], errors="coerce")
        ct = r["CT"]
        ws.append([int(r["Well"]), r["Well Position"], "false", r["Sample Name"], r["Target Name"], r["Task"], "SYBR",
                   float(ct) if str(ct) not in ("Undetermined", "nan") else "Undetermined",
                   None if not np.isfinite(q) else float(q)])
    a = wb.create_sheet("Amplification Data")
    a.append(["Well", "Well Position", "Cycle", "Target Name", "Rn", "Delta Rn"])
    for row in amp_rows:
        a.append(row)
    m = wb.create_sheet("Melt Curve Raw Data")
    m.append(["Well", "Well Position", "Temperature", "Fluorescence", "Derivative", "Target Name"])
    for row in melt_rows:
        m.append(row)
    wb.save(out / name)
    return {**info, "melt_planted": planted, "melt_tm": MELT_TM}
