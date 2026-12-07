"""BenchAnalyst's agent (the real model) on the public real datasets that eval/PUBLIC-VALIDATION.md validated
module-only, scored against the published values the same way the module-only validation scored them.

    # 1. task folders (data files as the module validation used them + an experiment sheet task.md, no answers)
    .venv/bin/python eval/public_agent_suite.py build
    # 2. the runs: batch mode (`benchanalyst analyze`), seeds 1001 and 1002, at most 2 at a time (start it detached)
    source deploy/cluster_env.sh
    .venv/bin/python eval/public_agent_suite.py run [--only plate_bca,...] [--seeds 1001,1002] [--jobs 2]
    # 3. scores next to the module-only numbers; copies the small outputs into eval/results/<date>-public-agent/
    .venv/bin/python eval/public_agent_suite.py score

Task folders: SCRATCH/agent_tasks/<task>/; runs: SCRATCH/agent_runs/<task>/s<seed>/ (SCRATCH =
~/Code/cs2680-scratch/public-validation, or PV_SCRATCH). The runs use `benchanalyst analyze` with this checkout's code
first on PYTHONPATH, BENCHANALYST_SEED=<seed>, BENCHANALYST_TEMPERATURE=0.7, BENCHANALYST_TOP_P=0.8.
"""

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
PV = ROOT / "eval" / "public_validation"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(PV))

SCRATCH = Path(os.environ.get("PV_SCRATCH", Path.home() / "Code" / "cs2680-scratch" / "public-validation"))
TASKS = SCRATCH / "agent_tasks"
RUNS = SCRATCH / "agent_runs"
MODRES = PV / "results"                                   # module-only results (PUBLIC-VALIDATION.md)
OUT = ROOT / "eval" / "results" / "2026-11-25-public-agent"
BENCH = Path(os.environ.get("BENCHANALYST_BIN", ROOT / ".venv" / "bin" / "benchanalyst"))
if not BENCH.exists():
    BENCH = Path.home() / "Code" / "cs2680" / "project" / ".venv" / "bin" / "benchanalyst"

QC = SCRATCH / "qpcr" / "converted"
PC = SCRATCH / "platereader" / "converted"
WB_LOT2 = SCRATCH / "westernblot" / "raw" / "Lot#2 cPARP REV norm 23Mar17"
BBBC = SCRATCH / "if" / "bbbc013" / "BBBC013_v1_images_bmp"
GDSC_SCAN = 2956                                          # DEL, 81 curves: the smallest of the 4 validated plates

# --------------------------------------------------------------------------------------------- task sheets
SHEETS = {
    "qpcr_yuan2006": ("""# qPCR analysis task

`yuan2006_results.csv` is a results table (QuantStudio layout) of Arabidopsis MT7 (target) and ubiquitin (UBQ,
reference gene) in control and treated plants. cDNA of each group was run at 10, 2, 0.4 and 0.08 ng/uL, three wells
each, for both genes. As in the original analysis, each dilution x replicate row is one sample: the samples are
named `<group>_<ng/uL>_<replicate>`, `CON_*` = control (12 samples) and `TRE_*` = treatment (12 samples); for each
sample the MT7 and UBQ wells of the same row belong together.

`yuan2006_std_control.csv` and `yuan2006_std_treatment.csv` hold the same Cts as dilution series (task STANDARD,
quantity = ng/uL cDNA) for each group. The two `dummy` wells in each are placeholders, not data.

Compare MT7 expression between treatment and control, normalized to UBQ, with a two-group test on the dCt values
(dCt = Ct MT7 - Ct UBQ; ddCt = mean dCt treatment - mean dCt control). Check the amplification efficiency of both
genes in both groups from the dilution series.

Write `ddct.csv` with columns `comparison,ddct,ci_low,ci_high,p` (one row, comparison `treatment vs control`; the 95%
CI of the ddCt) and `efficiency.csv` with columns `group,target,efficiency_pct` (one row per gene and group), and
explain any problems with the run.
""", [QC / "yuan2006_results.csv", QC / "yuan2006_std_control.csv", QC / "yuan2006_std_treatment.csv"]),

    "qpcr_livak2001": ("""# qPCR analysis task

`livak_ct1_results.csv` is a results table (QuantStudio layout) of one TaqMan run: total RNA from human brain and
kidney, c-myc (target) and GAPDH (reference gene) amplified in separate wells, six wells per tissue and gene
(technical replicates of one RNA per tissue). Brain is the calibrator.

`livak_dilution_table.csv` is the validation experiment: the mean Ct of c-myc and GAPDH for a dilution series of the
same cDNA (input 1 to 0.01, task STANDARD, quantity = relative input). The two `Kidney` wells at its end are not part
of the series.

Report c-myc expression in kidney relative to brain, normalized to GAPDH (comparative Ct). The lab gives the range of
the fold change as 2^-(ddCt +- s), with s = sqrt(s_cmyc^2 + s_GAPDH^2) from the replicate SDs of the kidney Cts.
Check whether target and reference amplify with similar efficiency: the slope of dCt (Ct c-myc - Ct GAPDH) against
log10 input, and each gene's efficiency.

Write `fold_change.csv` with columns `sample,target,ddct,fold_change,fold_low,fold_high` (one row: Kidney, c-myc) and
`validation.csv` with columns `quantity,value` (rows `dct_slope`, `efficiency_c-myc`, `efficiency_GAPDH`; efficiency
in %), and explain any problems.
""", [QC / "livak_ct1_results.csv", QC / "livak_dilution_table.csv"]),

    "plate_gdsc2_del": (f"""# Plate-reader analysis task (drug screen)

`gdsc_{GDSC_SCAN}_reads.csv` is one 1536-well plate of one cancer cell line (DEL): CellTiter-Glo luminescence read
72 h after drug addition (GDSC2 screen). `gdsc_{GDSC_SCAN}_map.csv` gives each well's role: blank (medium only),
vehicle (DMSO), compound (drug `D<id>` at a concentration in uM; 7 doses per drug, one well per dose, half-log or
4-fold dilutions), sample (untreated, positive-control and seeding-control wells: not used for normalization).
Wells not in the map were not used.

For every drug, normalize to the blank (0%) and DMSO (100%) wells, fit a dose-response curve and report the absolute
IC50: the concentration at which viability is 50% of DMSO (not the curve midpoint), or that it lies outside the
tested doses or cannot be determined. Report plate quality.

Write `ic50.csv` with columns `compound,ic50,status,ic50_text` (one row per drug; ic50 in uM; status `ok`,
`> max dose`, `< min dose`, `between doses` or `not determined`; ic50_text the IC50 as you would write it, e.g.
`between 0.1 and 0.4 uM`).
""", [PC / f"gdsc_{GDSC_SCAN}_reads.csv", PC / f"gdsc_{GDSC_SCAN}_map.csv"]),

    "plate_bca": ("""# Plate-reader analysis task (BCA protein assay)

`bca_lys_plate.csv` is a 96-well Pierce BCA plate (absorbance at 562 nm; each value is the mean of three reads of the
well). `bca_lys_map.csv` is its plate map: BSA standards `STD_A`-`STD_I` (2, 1.5, 1, 0.75, 0.5, 0.25, 0.125, 0.025
and 0 mg/mL, conc column, triplicate wells) and samples in triplicate wells (lysozyme and pepsin solutions after
ultrafiltration through different filters, the unfiltered solutions, and filter blanks). Samples were not diluted.

The lab fits a straight line through the mean absorbance of all nine standards, including the zero standard, with
no blank subtraction, and reads each sample's mean absorbance off that line.

Write `protein.csv` with columns `sample,conc,status` (one row per sample, conc in mg/mL; status `ok`, `<LLOQ` or
`>ULOQ`), and explain any problems with the plate.
""", [PC / "bca_lys_plate.csv", PC / "bca_lys_map.csv"]),

    "plate_dualluc": ("""# Plate-reader analysis task (dual-luciferase stop-codon readthrough)

Six plates, three biological replicates each of two experiments (`luc_figure_1a_rep_<k>_*` and
`luc_figure_1b_rep_<k>_*`, k = 1-3). Each `*_reads.csv` gives the raw firefly and renilla luminescence (RLU) per
well, `*_map.csv` the construct in each well (4 wells per construct). Constructs come in pairs: `<X> UGA` (firefly
behind a UGA stop codon) and `<X> UGG` (the same construct with a sense codon, the 100% control).

The lab's analysis: ratio = firefly / renilla per well (no background subtraction; all wells kept), mean ratio per
construct, and % readthrough of `<X>` = mean ratio of `<X> UGA` / mean ratio of `<X> UGG` x 100, separately for each
replicate plate.

Write `readthrough.csv` with columns `plate,construct,readthrough_pct` (one row per construct pair and plate; plate
= the file prefix without `luc_` and `_reads.csv`, e.g. `figure_1a_rep_1`; construct = `<X>` without the codon), and
explain any problems.
""", sorted(PC.glob("luc_figure_1[ab]_rep_*_*.csv"))),

    "wb_licor_cparp_lot2": ("""# Western blot analysis task (cleaved PARP, total-protein normalization)

Two Odyssey CLx scans (169 um, 16-bit float TIFF saved by Image Studio; NIR fluorescence, bright bands on a dark
background) of one membrane:
- `0000327_01_800.TIF`: the 800 nm channel, probed for cleaved PARP (cPARP, ~89 kDa).
- `0000319_01_700.TIF`: the same membrane stained for total protein (REVERT, 700 nm), scanned separately (the
  lanes are not at the same pixel positions as in the cPARP scan).

Lanes from the left: lane 1 is the Chameleon Duo marker, lane 2 is empty, lanes 3-11 are the 9 samples (sample 1-9),
lysates of etoposide-treated cells in groups of three (samples 1-3, 4-6, 7-9).

The lab quantifies as in Image Studio: background = median of a 3-px border around each shape, left and right sides
for the band boxes, top and bottom for the whole-lane total-protein boxes. Normalize the cPARP signal of each sample
to its lane's total protein, and express each sample relative to the mean of samples 1-3.

Write `ratios.csv` with columns `sample,cparp,total_protein,normalized` (one row per sample 1-9; cparp and
total_protein = background-corrected signals; normalized = (cparp / total protein) relative to samples 1-3), and
explain any problems with the blot.
""", [WB_LOT2 / "0000327_01" / "0000327_01_800.TIF", WB_LOT2 / "0000319_01" / "0000319_01_700.TIF"]),

    "if_bbbc013_wortmannin": ("""# Immunofluorescence analysis task (FKHR-GFP nuclear translocation)

U2OS cells stably expressing FKHR-EGFP, fixed 1 h after drug addition and stained with DRAQ5 (nuclei); one 640 x 640
field per well (IN Cell Analyzer 3000, 8-bit BMP). Files are named `Channel<k>-<index>-<row>-<column>.BMP`:
`Channel1` = FKHR-GFP, `Channel2` = DRAQ5; the well is `<row><column>` (e.g. `Channel1-13-B-01.BMP` is well B1).

These are rows A-D of a 96-well plate (48 wells), all treated with wortmannin:
- column 1: no drug (negative control);
- column 2: no drug (not a control; report it but leave it out of Z' and the fit);
- columns 3-11: wortmannin 0.98, 1.95, 3.91, 7.81, 15.63, 31.25, 62.5, 125, 250 nM;
- column 12: 150 nM wortmannin (positive control).
PI3K inhibition moves FKHR from the cytoplasm into the nucleus.

Segment nuclei on DRAQ5 and measure translocation per cell as the nuclear / cytoplasmic FKHR-GFP intensity ratio;
summarize each well as the median over its cells. Report the assay window as Z' between the control wells (column 1
vs column 12) and the EC50 of wortmannin.

Write `wells.csv` with columns `well,cells,nuc_cyto_ratio` (one row per well, wells written like `A1`) and
`summary.csv` with columns `quantity,value` (rows `zprime` and `ec50_nM`), and explain any problems.
""", sorted([f for r in "ABCD" for f in BBBC.glob(f"Channel[12]-*-{r}-*.BMP")])),
}


def build():
    for name, (sheet, files) in SHEETS.items():
        d = TASKS / name
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
        for f in files:
            if not f.exists():
                raise SystemExit(f"missing {f}: run the module validation scripts first")
            shutil.copy2(f, d / f.name)
        (d / "task.md").write_text(sheet)
        print(f"{name}: {len(files)} data files")


# ---------------------------------------------------------------------------------------------------- runs
def run_one(task, seed):
    run = RUNS / task / f"s{seed}"
    if (run / "meta.json").exists():
        return None
    if run.exists():
        shutil.rmtree(run)
    run.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, BENCHANALYST_SEED=str(seed), BENCHANALYST_TEMPERATURE="0.7", BENCHANALYST_TOP_P="0.8",
               PYTHONPATH=str(ROOT) + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else ""))
    t0 = time.time()
    print(f"{time.strftime('%F %T')} start {task} s{seed}", flush=True)
    log = RUNS / task / f"s{seed}.log"
    with open(log, "w") as lf:
        try:
            rc = subprocess.call([str(BENCH), "analyze", str(TASKS / task), "--out", str(run)], env=env, cwd=str(ROOT),
                                 stdout=lf, stderr=subprocess.STDOUT, timeout=100 * 60)
        except subprocess.TimeoutExpired:
            rc = "timeout"
    row = {"task": task, "seed": seed, "rc": rc, "wall_s": round(time.time() - t0, 1)}
    with open(RUNS / "runs.jsonl", "a") as f:
        f.write(json.dumps(row) + "\n")
    print(f"{time.strftime('%F %T')} done {task} s{seed} rc={rc} {row['wall_s']} s", flush=True)
    return row


def run_all(tasks, seeds, jobs):
    order = [(t, s) for t in tasks for s in seeds]
    with ThreadPoolExecutor(max_workers=jobs) as ex:
        list(ex.map(lambda ts: run_one(*ts), order))


# ------------------------------------------------------------------------------------------------- scoring
def _num(x):
    v = pd.to_numeric(x, errors="coerce")
    return None if pd.isna(v) else float(v)


def _rel(x, ref):
    return None if x is None else abs(x - ref) / abs(ref)


def _read(run, name):
    p = run / name
    if not p.exists():
        cand = [q for q in run.glob("*.csv") if q.stem.lower() == Path(name).stem.lower()]
        if not cand:
            return None
        p = cand[0]
    return pd.read_csv(p)


def _kv(df):
    """quantity,value table -> {quantity (lower): float}"""
    if df is None or df.shape[1] < 2:
        return {}
    k, v = df.columns[:2]
    return {str(a).strip().lower(): _num(b) for a, b in zip(df[k], df[v])}


def score_yuan(run):
    out = {}
    d = _read(run, "ddct.csv")
    if d is not None and len(d):
        r = d.iloc[0]
        dd, lo, hi, p = (_num(r.get(c)) for c in ("ddct", "ci_low", "ci_high", "p"))
        ci = sorted([lo, hi]) if lo is not None and hi is not None else [lo, hi]
        out.update(ddct=dd, ci_low=ci[0], ci_high=ci[1], p=p, ddct_rel_err=_rel(dd, -0.6848),
                   ci_low_rel_err=_rel(ci[0], -0.955), ci_high_rel_err=_rel(ci[1], -0.4147),
                   p_below_1e4=(p is not None and p < 1e-4))
    e = _read(run, "efficiency.csv")
    if e is not None and len(e):
        out["efficiency"] = {f"{getattr(r, 'target', '')} {getattr(r, 'group', '')}".strip(): _num(r.efficiency_pct)
                             for r in e.itertuples() if hasattr(r, "efficiency_pct")}
    return out


def score_livak(run):
    out = {}
    d = _read(run, "fold_change.csv")
    if d is not None and len(d):
        # the Kidney row (an agent may also write the brain calibrator, fold 1)
        kid = d[d.astype(str).apply(lambda c: c.str.contains("kidney", case=False)).any(axis=1)] if len(d) > 1 else d
        r = (kid if len(kid) else d).iloc[0]
        fc, dd, lo, hi = (_num(r.get(c)) for c in ("fold_change", "ddct", "fold_low", "fold_high"))
        out.update(fold_change=fc, ddct=dd, fold_low=lo, fold_high=hi, fold_rel_err=_rel(fc, 5.6),
                   ddct_rel_err=_rel(dd, -2.50))
    kv = _kv(_read(run, "validation.csv"))
    if kv:
        s = next((v for k, v in kv.items() if "slope" in k), None)
        out.update(dct_slope=s, dct_slope_abs_err=None if s is None else abs(s - 0.0471),
                   eff_cmyc=next((v for k, v in kv.items() if "myc" in k), None),
                   eff_gapdh=next((v for k, v in kv.items() if "gapdh" in k), None))
    return out


def _status(s, text):
    s, text = str(s).strip().lower(), str(text if isinstance(text, str) else "").strip()
    if s in ("ok", "in range"):
        return "ok"
    if ">" in s or "above" in s:
        return "> max dose"
    if "<" in s or "below" in s:
        return "< min dose"
    if "between" in s or "step" in s or text.lower().startswith("between"):
        return "step"
    return "no curve"


def _gdsc_published():
    m = pd.read_csv(MODRES / "platereader_gdsc_ic50.csv")
    return m[m.scan == GDSC_SCAN].copy()


def score_gdsc(run):
    from platereader_gdsc import compare
    d = _read(run, "ic50.csv")
    if d is None:
        return {}
    pub = _gdsc_published()
    d["drug_id"] = d.compound.astype(str).str.extract(r"(\d+)")[0].astype(float)
    textcol = next((c for c in ("ic50_text", "text") if c in d.columns), None)
    d["status_abs"] = [_status(s, t) for s, t in zip(d.status, d[textcol] if textcol else [""] * len(d))]
    d["ic50_abs"] = pd.to_numeric(d.ic50, errors="coerce")
    d["ic50_abs_text"] = [t if isinstance(t, str) and t.lower().startswith("between") else None
                          for t in (d[textcol] if textcol else [None] * len(d))]
    m = pub[["drug_id", "drug", "ic50_published", "pub_in_range", "published_call", "min_dose", "max_dose"]].merge(
        d[["drug_id", "ic50_abs", "status_abs", "ic50_abs_text"]], on="drug_id", how="left")
    missing = int(m.status_abs.isna().sum())
    m["status_abs"] = m.status_abs.fillna("no curve")
    # a "between a and b" without a parseable text cannot be checked
    m.loc[(m.status_abs == "step") & m.ic50_abs_text.isna(), "status_abs"] = "no curve"
    c = compare(m, "ic50_abs", "status_abs", "ic50_abs_text")
    c.update(n_published_curves=int(len(pub)), n_agent_rows=int(len(d)), n_missing_from_agent=missing)
    return c


def gdsc_module():
    from platereader_gdsc import compare
    return compare(_gdsc_published(), "ic50_abs", "status_abs", "ic50_abs_text")


def score_bca(run):
    from platereader_public import _norm
    d = _read(run, "protein.csv")
    if d is None:
        return {}
    pub = pd.read_csv(MODRES / "platereader_public_bca.csv")
    pub = pub[(pub.plate == "lysozyme and pepsin") & pub.conc_published.notna()]
    ref = {_norm(s): v for s, v in zip(pub["sample"], pub.conc_published)}
    got = {_norm(s): _num(v) for s, v in zip(d["sample"], d["conc"])}
    rel = [abs(got[k] / v - 1) for k, v in ref.items() if got.get(k) is not None]
    return {"n_compared": len(rel), "n_published": len(ref), "max_rel_diff": max(rel) if rel else None,
            "median_rel_diff": float(np.median(rel)) if rel else None}


def _cname(s):
    return re.sub(r"[\s_]+", " ", re.sub(r"[\s_]*(UGA|UGG)$", "", str(s).strip())).strip().lower()


def score_dualluc(run):
    d = _read(run, "readthrough.csv")
    if d is None:
        return {}
    pub = pd.read_csv(MODRES / "platereader_public_luciferase.csv")
    pub = pub[pub.sheet.isin(["Figure 1a", "Figure 1b"]) & pub.readthrough_pct_published.notna()]
    pub["plate"] = [re.sub(r"\W+", "_", f"{a}_{b}").lower() for a, b in zip(pub.sheet, pub.rep)]
    got = {}
    for r in d.itertuples():
        plate = re.sub(r"^luc_|_reads(\.csv)?$|\.csv$", "", str(r.plate).strip().lower())
        got[(plate, _cname(r.construct))] = _num(r.readthrough_pct)
    rel = []
    for r in pub.itertuples():
        v = got.get((r.plate, _cname(r.construct)))
        if v is not None:
            rel.append(abs(v / r.readthrough_pct_published - 1))
    return {"n_compared": len(rel), "n_published": int(len(pub)), "max_rel_diff": max(rel) if rel else None,
            "median_rel_diff": float(np.median(rel)) if rel else None}


def _wb_reference():
    from westernblot_public import image_studio_shapes
    ref = image_studio_shapes(WB_LOT2 / "0000327_01" / "0000327_01_shape.txt")
    sig = ref[ref.channel == "800"].signal.to_numpy(float)
    rv = image_studio_shapes(WB_LOT2 / "0000319_01" / "0000319_01_shape.txt")
    isr = rv[rv.channel == "700"].signal.to_numpy(float)
    return sig, isr, (sig / isr) / np.mean((sig / isr)[:3])


def score_wb(run):
    d = _read(run, "ratios.csv")
    if d is None:
        return {}
    sig, isr, is_norm = _wb_reference()
    key = next((c for c in ("sample", "lane") if c in d.columns), d.columns[0])
    d = d.sort_values(key, key=lambda c: pd.to_numeric(c.astype(str).str.extract(r"(\d+)$")[0], errors="coerce"))
    out = {"n_rows": int(len(d)), "key": key}
    if len(d) != 9:
        return out

    def num(col):
        return pd.to_numeric(d[col], errors="coerce").to_numpy(float)

    def r(a, b):
        m = np.isfinite(a) & np.isfinite(b)
        return float(np.corrcoef(a[m], b[m])[0, 1]) if m.sum() > 2 else None

    if "normalized" in d.columns:
        mine = num("normalized")
        rel = np.abs(mine - is_norm) / is_norm
        out.update(normalized_n_scored=int(np.isfinite(mine).sum()), normalized_median_rel=float(np.nanmedian(rel)),
                   normalized_max_rel=float(np.nanmax(rel)), normalized_pearson_r=r(mine, is_norm))
    if "cparp" in d.columns:
        c = num("cparp")
        fd, fs = c / np.nanmean(c[:3]), sig / sig[:3].mean()
        out.update(cparp_fold_median_rel=float(np.nanmedian(np.abs(fd - fs) / fs)), cparp_pearson_r=r(c, sig))
    if "total_protein" in d.columns:
        t = num("total_protein")
        out["tp_factor_abs_diff_median"] = float(np.nanmedian(np.abs(t / np.nanmean(t) - isr / isr.mean())))
    return out


def _zprime(pos, neg):
    pos, neg = np.asarray(pos, float), np.asarray(neg, float)
    return 1 - 3 * (pos.std(ddof=1) + neg.std(ddof=1)) / abs(pos.mean() - neg.mean())


def _if_module():
    per = pd.read_csv(MODRES / "if_bbbc013_v2_per_well.csv")
    return per[per.well.str[0].isin(list("ABCD"))].set_index("well").ratio_ff


def score_if(run):
    out = {}
    kv = _kv(_read(run, "summary.csv"))
    if kv:
        z = next((v for k, v in kv.items() if "z" in k), None)
        ec = next((v for k, v in kv.items() if "ec50" in k), None)
        out.update(zprime_reported=z, ec50_nM=ec, ec50_rel_to_module=_rel(ec, 12.28))
    w = _read(run, "wells.csv")
    if w is not None and "nuc_cyto_ratio" in w.columns:
        w["well"] = [re.sub(r"^([A-H])0*(\d+)$", r"\1\2", str(x).strip().upper()) for x in w.well]
        s = w.set_index("well").nuc_cyto_ratio.astype(float)
        mod = _if_module()
        common = s.index.intersection(mod.index)
        from scipy.stats import spearmanr
        out.update(n_wells=int(len(s)), n_common_with_module=int(len(common)),
                   spearman_vs_module=float(spearmanr(s[common], mod[common])[0]) if len(common) > 3 else None,
                   median_rel_diff_vs_module=float(np.median(np.abs(s[common] / mod[common] - 1))) if len(common) else None)
        pos = [s.get(f"{r}12") for r in "ABCD"]
        neg = [s.get(f"{r}1") for r in "ABCD"]
        if all(v is not None and np.isfinite(v) for v in pos + neg):
            out["zprime_from_wells"] = float(_zprime(pos, neg))
    return out


def if_module_zprime():
    mod = _if_module()
    return float(_zprime([mod[f"{r}12"] for r in "ABCD"], [mod[f"{r}1"] for r in "ABCD"]))


SCORERS = {"qpcr_yuan2006": score_yuan, "qpcr_livak2001": score_livak, "plate_gdsc2_del": score_gdsc,
           "plate_bca": score_bca, "plate_dualluc": score_dualluc, "wb_licor_cparp_lot2": score_wb,
           "if_bbbc013_wortmannin": score_if}


def run_facts(run):
    """finished, turns, tool calls/errors (with the failing tools and messages) from meta.json and the trajectory."""
    meta = json.loads((run / "meta.json").read_text()) if (run / "meta.json").exists() else {}
    errs = []
    tj = run / "trajectory.jsonl"
    if tj.exists():
        for line in tj.read_text().splitlines():
            e = json.loads(line)
            if e.get("event") == "tool" and e.get("is_error"):
                errs.append({"turn": e.get("turn"), "tool": e.get("name"), "error": str(e.get("result"))[:300]})
    return {"finished": meta.get("finished", False), "reason": meta.get("reason"), "turns": meta.get("turns"),
            "tool_calls": meta.get("tool_calls"), "tool_errors": meta.get("tool_errors"), "wall_s": meta.get("wall_s"),
            "outputs": meta.get("outputs"), "report": meta.get("report"), "errors": errs}


def module_only():
    """The module-only numbers from PUBLIC-VALIDATION.md (and its result files) for the same data."""
    tp = json.loads((MODRES / "westernblot_tp_normalization.json").read_text())["lots"]["Lot#2 cPARP REV norm 23Mar17"]
    lu = pd.read_csv(MODRES / "platereader_public_luciferase.csv")
    lu = lu[lu.sheet.isin(["Figure 1a", "Figure 1b"])].dropna(subset=["readthrough_pct_published"])
    lrel = (lu.readthrough_pct_benchanalyst / lu.readthrough_pct_published - 1).abs()
    bca = json.loads((MODRES / "platereader_public_bca.json").read_text())["lysozyme and pepsin"]
    return {
        "qpcr_yuan2006": {"ddct": -0.6848, "ci_low": -0.9561, "ci_high": -0.4136, "p": 3e-5,
                          "efficiency": {"MT7 control": 94.1, "UBQ control": 96.0, "MT7 treatment": 104.2,
                                         "UBQ treatment": 100.4}},
        "qpcr_livak2001": {"fold_change": 5.637, "ddct": -2.495, "fold_low": 5.28, "fold_high": 6.02,
                           "dct_slope": 0.0471, "eff_cmyc": 97.4, "eff_gapdh": 95.5},
        "plate_gdsc2_del": gdsc_module(),
        "plate_bca": {"n_compared": 10, "max_rel_diff": bca["max_rel_diff"], "median_rel_diff": bca["median_rel_diff"]},
        "plate_dualluc": {"n_compared": int(len(lu)), "max_rel_diff": float(lrel.max()),
                          "median_rel_diff": float(lrel.median())},
        "wb_licor_cparp_lot2": {"normalized_median_rel": tp["tp_auto"]["normalized_median_rel"],
                                "normalized_max_rel": tp["tp_auto"]["normalized_max_rel"],
                                "normalized_pearson_r": tp["tp_auto"]["normalized_pearson_r"],
                                "cparp_fold_median_rel": tp["border_median_left_right"]["fold_median_rel"],
                                "tp_factor_abs_diff_median": tp["tp_auto"]["factor_abs_diff_median"]},
        "if_bbbc013_wortmannin": {"zprime": if_module_zprime(), "ec50_nM": 12.28},
    }


PUBLISHED = {
    "qpcr_yuan2006": {"ddct": -0.6848, "ci": [-0.955, -0.4147], "p": "< 0.0001",
                      "efficiency": "dilution slopes not different from -1 (log2), i.e. ~100%"},
    "qpcr_livak2001": {"fold_change": 5.6, "ddct": -2.50, "range": [5.3, 6.0], "dct_slope": 0.0471},
    "plate_gdsc2_del": "GDSC2 LN_IC50 per drug (absolute IC50, NLME fit across cell lines)",
    "plate_bca": "author's per-sample concentrations, (A - 0.139) / 0.9996",
    "plate_dualluc": "authors' % readthrough per construct and replicate (workbook formulas)",
    "wb_licor_cparp_lot2": "authors' Image Studio cPARP Signal / REVERT Signal, relative to samples 1-3",
    "if_bbbc013_wortmannin": {"zprime": 0.94, "note": "Logan & Carpenter 2010 (CellProfiler); no published EC50"},
}


def score():
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for task in SHEETS:
        for run in sorted((RUNS / task).glob("s*")):
            if not run.is_dir():
                continue
            seed = int(run.name[1:])
            facts = run_facts(run)
            try:
                sc = SCORERS[task](run)
            except Exception as e:  # noqa: BLE001 - a broken output is a result, not a crash
                sc = {"score_error": f"{type(e).__name__}: {e}"}
            rows.append({"task": task, "seed": seed, **facts, "score": sc})
            dst = OUT / task / f"s{seed}"
            if dst.exists():
                shutil.rmtree(dst)
            dst.mkdir(parents=True)
            for f in list(run.glob("*.csv")) + [run / n for n in ("meta.json", "report.md", "findings.json",
                                                                   "recipe.json", "critic.json")]:
                if f.exists():
                    shutil.copy2(f, dst / f.name)
            log = RUNS / task / f"s{seed}.log"
            if log.exists():
                (dst / "cli_tail.log").write_text("\n".join(log.read_text(errors="replace").splitlines()[-40:]))
    (OUT / "scores.jsonl").write_text("".join(json.dumps(r, default=str) + "\n" for r in rows))
    (OUT / "reference.json").write_text(json.dumps({"published": PUBLISHED, "module_only": module_only()},
                                                   indent=1, default=str))
    flat = []
    for r in rows:
        f = {k: r[k] for k in ("task", "seed", "finished", "reason", "turns", "tool_calls", "tool_errors", "wall_s")}
        for k, v in r["score"].items():
            if not isinstance(v, (dict, list)):
                f[k] = v
        flat.append(f)
    pd.DataFrame(flat).to_csv(OUT / "scores.csv", index=False)
    with pd.option_context("display.width", 250, "display.max_columns", 40):
        print(pd.DataFrame(flat).to_string())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "run", "score"])
    ap.add_argument("--only", default="")
    ap.add_argument("--seeds", default="1001,1002")
    ap.add_argument("--jobs", type=int, default=2)
    a = ap.parse_args()
    if a.cmd == "build":
        build()
    elif a.cmd == "run":
        tasks = [t for t in a.only.split(",") if t in SHEETS] if a.only else list(SHEETS)
        run_all(tasks, [int(s) for s in a.seeds.split(",")], min(a.jobs, 2))
    else:
        score()


if __name__ == "__main__":
    main()
