"""Flow cytometry (benchanalyst/assays/flow.py) on a recent paper's raw FCS files: APCDD1 on KOLF-derived neural
progenitors, caudal ventral midbrain (cVM) vs dorsal forebrain (dFB).

Paper: Schorling AL, Salvador A, Rifes P, ..., Parmar M, Kirkeby A. "APCDD1 shows high specificity for ventral midbrain
dopaminergic progenitors in a cell surface marker benchmarking study." npj Parkinson's Disease (2026).
DOI 10.1038/s41531-026-01467-9.

Data: the authors' GitHub repository github.com/kirkebylab/Benchmarking (MIT licence), commit 6904488f3fb2 (2026-09-18),
folder py_flow/regional_spec_kolf/fcs_files/ALS_250513_KOLF_regional_spec/: 14 FCS 3.0 files from a BD FACSDiva
instrument (14 files, 11 MB; channels FSC/SSC A-W-H, DAPI-A, APC-A): 8 fully stained samples (3 cVM, 5 dFB
differentiations), FMO APCDD1, FMO DAPI, fully unstained and 3 compensation controls. The task folder gets every FCS file
(not the FACSDiva XML or its batch-analysis export, which hold the authors' gates and statistics).

References (both from the authors, neither is shown to the analysis):
  1. PRIMARY: the paper's Python analysis (FlowCal), notebook py_flow/regional_spec_kolf/regional_spec_kolf.ipynb, cell 19
     output (the table behind the KOLF figure): per sample, % live cells (DAPI- of single cells) and % APCDD1+ of live
     single cells at the cut-off mean + 3 SD of the APCDD1 FMO (live singlets); cell 13 prints the cut-off (74.99 APC-A).
  2. SECONDARY (information only, not in the accuracy): the authors' manual FACSDiva gates, batch-analysis export
     ALS_250513_KOLF_regional_spec-Batch_Analysis.csv (Live %Parent, "apcdd1 pos" %Parent); compensated, hand-drawn gates.

What is compared (17 quantities): % APCDD1+ of live singlets for the 8 fully stained samples (ok if |diff| <= 5
percentage points), % live of single cells for the 8 samples (ok if |diff| <= 3 points), and the FMO cut-off (ok if
relative error <= 20%). accuracy = fraction of the 17 that are ok (a missing file or row counts as not ok).

Module run (`module`): FlowSession exactly as the flow tools compute, gates fixed from the authors' methods before any
comparison: cells = ellipse on FSC-A/SSC-A (centre 1.3e5, 0.6e5; half-axes 1e5, 0.5e5; 40 degrees), FSC singlets =
ellipse on FSC-A/FSC-H (centre 0.8e5, 0.8e5; half-axes 1e5, 2e4; 40 degrees), SSC singlets = density gate keeping the
densest 97% on SSC-H/SSC-W (FlowCal density2d defaults: 1024 bins, logicle, sigma 10), live = DAPI-A <= 400, APCDD1+ =
APC-A > a control-tube cut-off: mean + 3 SD (population SD) of APC-A in the FMO APCDD1 live singlets. No compensation,
as in the authors' Python analysis. `module_auto` uses no author coordinates: cells = the FSC-A density valley per tube
(tubes without one are skipped), FSC singlets = densest 97% on FSC-A/FSC-H, then the authors' SSC density gate, DAPI
cut-off and FMO mean + 3 SD rule. `fixed` runs `bioanalyst fixed-flow` (no model: a density valley on every channel) and reads
% APC-A+ among DAPI-A- events, as the no-model baseline.

Usage:
  .venv/bin/python eval/recent_papers/flow_schorling2026.py fetch|build|module|fixed
  .venv/bin/python eval/recent_papers/flow_schorling2026.py score RUN_DIR [--label NAME]
"""

import argparse
import json
import math
import os
import shutil
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

TASK = "flow_schorling2026"
PAPER = ("Schorling AL, Salvador A, Rifes P, et al., Kirkeby A. APCDD1 shows high specificity for ventral midbrain "
         "dopaminergic progenitors in a cell surface marker benchmarking study. npj Parkinson's Disease (2026)")
DOI = "10.1038/s41531-026-01467-9"
COMMIT = "6904488f3fb209436384ca1e357967302a561122"
SUB = "py_flow/regional_spec_kolf/fcs_files/ALS_250513_KOLF_regional_spec/"
BASE = f"https://raw.githubusercontent.com/kirkebylab/Benchmarking/{COMMIT}/"
SAMPLES = {  # file stem -> (region, line)
    "Fully stained cVM_KL10": ("cVM", "KL10"), "Fully stained cVM_KL11": ("cVM", "KL11"),
    "Fully stained cVM_NKN134": ("cVM", "NKN134"), "Fully stained dFB_BH35": ("dFB", "BH35"),
    "Fully stained dFB_BH36": ("dFB", "BH36"), "Fully stained dFB_BH37": ("dFB", "BH37"),
    "Fully stained dFB_TT6": ("dFB", "TT6"), "Fully stained dFB_louise": ("dFB", "louise")}
CONTROLS = ["Ctrls_FMO APCDD1", "Ctrls_FMO DAPI", "Ctrls_Fully unstained", "Compensation Controls_APC Stained Control",
            "Compensation Controls_DAPI Stained Control", "Compensation Controls_Unstained Control"]
FILES = [f"{s}.fcs" for s in list(SAMPLES) + CONTROLS] + ["ALS_250513_KOLF_regional_spec-Batch_Analysis.csv"]
NOTEBOOK = "py_flow/regional_spec_kolf/regional_spec_kolf.ipynb"

# reference 1: the authors' Python analysis (notebook cell 19 output: pct_live, 3sd_per_pos; cell 13: cut-off)
SRC1 = f"{NOTEBOOK} cell 19 output (authors' FlowCal analysis)"
REF_POS = {"KL10": 99.480857, "KL11": 86.455271, "NKN134": 97.952773, "BH35": 0.867110, "BH36": 0.660132,
           "BH37": 0.821777, "TT6": 0.638729, "louise": 0.228441}
REF_LIVE = {"KL10": 92.036631, "KL11": 93.098729, "NKN134": 91.315529, "BH35": 96.422322, "BH36": 94.624267,
            "BH37": 93.193567, "TT6": 96.715383, "louise": 93.988191}
REF_CUTOFF = 74.99261283874512   # cell 13: "Mean+3SD cutoff ... 'APC': 74.99"
# reference 2 (information only): FACSDiva batch analysis (Live %Parent of SSC singlets; apcdd1 pos %Parent of Live)
DIVA_LIVE = {"KL10": 95.5, "KL11": 96.3, "NKN134": 95.0, "BH35": 98.0, "BH36": 97.5, "BH37": 96.1, "TT6": 98.2,
             "louise": 95.9}
DIVA_POS = {"KL10": 92.8, "KL11": 52.3, "NKN134": 81.1, "BH35": 0.1, "BH36": 0.0, "BH37": 0.1, "TT6": 0.0, "louise": 0.0}
TOL_POS, TOL_LIVE, TOL_CUT = 5.0, 3.0, 0.20

SCR = Path(os.environ.get("RP_SCRATCH", "/tmp/claude-0/s/571551301729/scratchpad/rp"))
RAW, TASKS, MOD = SCR / "raw" / TASK, SCR / "tasks" / TASK, SCR / "module" / TASK
RESULTS = Path(__file__).resolve().parent / "results"

SHEET = """# Flow cytometry task: APCDD1 on stem-cell-derived neural progenitors (KOLF line)

Human iPSCs (KOLF line) were differentiated to two regional fates: caudal ventral midbrain (cVM, the dopaminergic
progenitors used for cell therapy) and dorsal forebrain (dFB). On day 16 the cells were dissociated, stained live with an
anti-APCDD1 antibody detected in APC, and with DAPI as a viability dye (DAPI-positive = dead), and acquired on a BD
FACSDiva instrument on 13 May 2025. The FCS 3.0 files are in this folder, one per tube:

- `Fully stained cVM_<batch>.fcs`: 3 independent cVM differentiations (batches KL10, KL11, NKN134);
- `Fully stained dFB_<batch>.fcs`: 5 independent dFB differentiations (BH35, BH36, BH37, TT6, louise);
- `Ctrls_FMO APCDD1.fcs` (fluorescence-minus-one for APCDD1: DAPI but no anti-APCDD1), `Ctrls_FMO DAPI.fcs`,
  `Ctrls_Fully unstained.fcs`;
- `Compensation Controls_*.fcs`: single-stain compensation controls (unstained, DAPI, APC).

Channels: Time, FSC-A/W/H, SSC-A/W/H, DAPI-A, APC-A (linear scale as stored).

Question: what fraction of live single cells express APCDD1 in each sample, and does it differ between cVM and dFB?
Gate cells on FSC-A/SSC-A (exclude debris), single cells (FSC-A vs FSC-H, and on SSC), live cells (DAPI-negative), then
APCDD1-positive cells. The lab sets the positivity cut-off from the FMO control: the mean + 3 standard deviations of the
APC-A signal of the live single cells in the APCDD1 FMO tube; apply that one cut-off to every sample.

Write, in the output folder:
- `populations.csv` with columns `sample,region,batch,live_singlets,pct_live,pct_apcdd1_pos`: one row per fully stained
  sample (the 8 files above); `region` is cVM or dFB, `batch` the batch name (e.g. KL10), `live_singlets` the number of
  live single cells, `pct_live` the live cells as % of single cells, `pct_apcdd1_pos` the APCDD1+ cells as % of live
  single cells;
- `cutoff.csv` with columns `quantity,value` and the row `apcdd1_cutoff` (the APC-A cut-off on the stored scale);
- `comparison.csv` with columns `quantity,value`: rows `mean_pct_cvm`, `mean_pct_dfb` and `p_value` (a test of cVM vs
  dFB on the per-sample % APCDD1+; name the test in your report).

Report the gating strategy and anything in the data that needs attention.
"""


def fetch():
    RAW.mkdir(parents=True, exist_ok=True)
    for f in FILES + [NOTEBOOK]:
        rel = f if f.startswith("py_flow/") else SUB + f
        dest = RAW / Path(f).name
        if dest.exists() and dest.stat().st_size:
            continue
        url = BASE + urllib.parse.quote(rel)
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (recent-paper validation)"})
        with urllib.request.urlopen(req, timeout=300) as r, open(dest, "wb") as out:
            shutil.copyfileobj(r, out)
        print("fetched", dest.name, dest.stat().st_size)
    return RAW


def build():
    if TASKS.exists():
        shutil.rmtree(TASKS)
    TASKS.mkdir(parents=True)
    for f in FILES:
        if f.endswith(".fcs"):
            shutil.copy2(RAW / f, TASKS / f)
    (TASKS / "task.md").write_text(SHEET)
    print("task folder", TASKS, len(list(TASKS.glob("*.fcs"))), "FCS files")


def module(out=MOD, compensate=False, auto=False):
    from benchanalyst.artifacts import ArtifactStore
    from benchanalyst.assays.flow import FlowSession
    out = Path(out)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    fs = FlowSession(ArtifactStore(out / "store"))
    fs.load(sorted(TASKS.glob("*.fcs")))
    if compensate:
        fs.compensate("file")
    if auto:      # no author coordinates: the FSC-A valley per tube (skips tubes without one), density singlets
        fs.gate("cells", "root", [{"channel": "FSC-A", "op": ">", "threshold": "auto"}])
        fs.gate_2d("fsc_singlets", "cells", "FSC-A", "FSC-H", density=0.97)
    else:
        fs.gate_2d("cells", "root", "FSC-A", "SSC-A",
                   ellipse={"center": [1.3e5, 0.6e5], "axes": [1e5, 0.5e5], "angle": 40})
        fs.gate_2d("fsc_singlets", "cells", "FSC-A", "FSC-H",
                   ellipse={"center": [0.8e5, 0.8e5], "axes": [1e5, 2e4], "angle": 40})
    fs.gate_2d("singlets", "fsc_singlets", "SSC-H", "SSC-W", density=0.97)   # FlowCal density2d, gate_fraction 0.97
    fs.gate("live", "singlets", [{"channel": "DAPI-A", "op": "<", "threshold": 400}])
    fmo = "Ctrls_FMO APCDD1"
    pos_gate = fs.gate("apcdd1_pos", "live", [{"channel": "APC-A", "op": ">", "threshold": "control", "control": fmo,
                                               "k": 3}])
    cut = float(pos_gate["control_cut"][0]["value"])
    live = fs.metric("pct_live", "live", "singlets")["samples"]
    pos = fs.metric("pct_apcdd1_pos", "apcdd1_pos", "live")["samples"]
    rows = []
    for s, (reg, b) in SAMPLES.items():
        rows.append({"sample": s, "region": reg, "batch": b, "live_singlets": pos[s]["denominator_events"],
                     "pct_live": live[s]["value"], "pct_apcdd1_pos": pos[s]["value"]})
    df = pd.DataFrame(rows)
    df.to_csv(out / "populations.csv", index=False)
    pd.DataFrame({"quantity": ["apcdd1_cutoff"], "value": [cut]}).to_csv(out / "cutoff.csv", index=False)
    _comparison(df, out)
    fs.population_table().to_csv(out / "population_table.csv", index=False)
    comp = fs.compensation_findings() if hasattr(fs, "compensation_findings") else []
    (out / "module_notes.json").write_text(json.dumps({"tree": fs.tree(), "fmo_cutoff": cut, "compensated": compensate,
                                                       "compensation_findings": [getattr(f, "message", str(f))
                                                                                 for f in comp]}, indent=1))
    return out


def _comparison(df, out):
    from scipy import stats
    a = df.loc[df.region == "cVM", "pct_apcdd1_pos"].to_numpy(float)
    b = df.loc[df.region == "dFB", "pct_apcdd1_pos"].to_numpy(float)
    p = float(stats.ttest_ind(a, b, equal_var=False).pvalue)
    pd.DataFrame({"quantity": ["mean_pct_cvm", "mean_pct_dfb", "p_value"],
                  "value": [a.mean(), b.mean(), p]}).to_csv(out / "comparison.csv", index=False)


def fixed(out=SCR / "module" / (TASK + "_fixed")):
    """the no-model pipeline (bioanalyst fixed-flow): % APC-A+ among DAPI-A- events, % DAPI-A- of all events"""
    from benchanalyst import pipelines
    out = Path(out)
    if out.exists():
        shutil.rmtree(out)
    pipelines.flow_fixed_thresholds(TASKS, out / "fixed")
    pr = pd.read_csv(out / "fixed" / "predictions.csv")
    th = pd.read_csv(out / "fixed" / "thresholds.csv").set_index("subject")
    rows = []
    for s, (reg, b) in SAMPLES.items():
        lab = pr.loc[pr.subject == s, "population"].astype(str)
        live = lab.str.contains("DAPI-A-", regex=False) if lab.str.contains("DAPI-A", regex=False).any() else \
            pd.Series(True, index=lab.index)
        pos = lab.str.contains("APC-A+", regex=False)
        rows.append({"sample": s, "region": reg, "batch": b, "live_singlets": int(live.sum()),
                     "pct_live": 100 * live.mean(), "pct_apcdd1_pos": 100 * (pos & live).sum() / max(live.sum(), 1)})
    df = pd.DataFrame(rows)
    df.to_csv(out / "populations.csv", index=False)
    cut = th.loc["Ctrls_FMO APCDD1", "APC-A"] if "APC-A" in th.columns else float("nan")
    pd.DataFrame({"quantity": ["apcdd1_cutoff"], "value": [cut]}).to_csv(out / "cutoff.csv", index=False)
    _comparison(df, out)
    return out


# ------------------------------------------------------------------------------------------------ scoring
def _read(run, name):
    p = Path(run) / name
    if not p.exists():
        cand = [q for q in Path(run).glob("*.csv") if q.stem.lower() == Path(name).stem.lower()]
        if not cand:
            return None
        p = cand[0]
    return pd.read_csv(p)


def _num(x):
    try:
        v = float(str(x).strip().rstrip("%"))
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _col(df, *names):
    low = {str(c).strip().lower(): c for c in df.columns}
    for n in names:
        if n in low:
            return low[n]
    return None


def score(run, label="run"):
    run = Path(run)
    q = []
    pops = _read(run, "populations.csv")
    by = {}
    if pops is not None and len(pops):
        cb, cs = _col(pops, "batch", "line"), _col(pops, "sample", "file")
        for _, r in pops.iterrows():
            key = None
            txt = " ".join(str(r[c]) for c in (cb, cs) if c is not None)
            for b in REF_POS:
                if (cb is not None and str(r[cb]).strip().lower() == b.lower()) or b.lower() in txt.lower():
                    key = b
                    break
            if key:
                by[key] = r
    cpos, clive = (_col(pops, "pct_apcdd1_pos"), _col(pops, "pct_live")) if pops is not None else (None, None)
    for b in REF_POS:
        r = by.get(b)
        got = _num(r[cpos]) if (r is not None and cpos is not None) else None
        if got is not None and got <= 1.0 and REF_POS[b] > 5:      # a fraction instead of a percentage
            got *= 100
        d = None if got is None else got - REF_POS[b]
        q.append({"quantity": f"% APCDD1+ of live singlets, {b}", "reference": REF_POS[b], "got": got, "diff": d,
                  "ok": d is not None and abs(d) <= TOL_POS, "source": SRC1,
                  "info_facsdiva_manual": DIVA_POS[b]})
    for b in REF_LIVE:
        r = by.get(b)
        got = _num(r[clive]) if (r is not None and clive is not None) else None
        d = None if got is None else got - REF_LIVE[b]
        q.append({"quantity": f"% live of single cells, {b}", "reference": REF_LIVE[b], "got": got, "diff": d,
                  "ok": d is not None and abs(d) <= TOL_LIVE, "source": SRC1, "info_facsdiva_manual": DIVA_LIVE[b]})
    cdf = _read(run, "cutoff.csv")
    got = None
    if cdf is not None and cdf.shape[1] >= 2:
        kv = {str(a).strip().lower(): _num(v) for a, v in zip(cdf.iloc[:, 0], cdf.iloc[:, 1])}
        got = kv.get("apcdd1_cutoff")
    rel = None if got is None else (got - REF_CUTOFF) / REF_CUTOFF
    q.append({"quantity": "APC-A cut-off (FMO mean + 3 SD)", "reference": REF_CUTOFF, "got": got, "rel_err": rel,
              "ok": rel is not None and abs(rel) <= TOL_CUT, "source": f"{NOTEBOOK} cell 13 output"})
    acc = sum(x["ok"] for x in q) / len(q)
    comp = _read(run, "comparison.csv")
    res = {"task": TASK, "paper": PAPER, "doi": DOI, "year": 2026, "assay": "flow cytometry", "label": label,
           "accuracy": round(acc, 4), "quantities": q,
           "comparison_csv": None if comp is None else {str(a): _num(b) for a, b in zip(comp.iloc[:, 0], comp.iloc[:, 1])},
           "notes": ("Reference = the authors' published FlowCal analysis (FMO mean+3SD cut-off). The authors' manual "
                     "FACSDiva gate statistics are shown per row as info_facsdiva_manual (not scored): their APCDD1 "
                     "gate is stricter (KL11 52% vs 86%). The authors' density2d SSC-singlet gate (97% densest) has no "
                     "BioAnalyst equivalent and the module run omits it.")}
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"{TASK}_{label}.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps({k: res[k] for k in ("task", "label", "accuracy")}, indent=1))
    for x in q:
        print(f"  {'OK ' if x['ok'] else 'BAD'} {x['quantity']}: ref {x['reference']:.3f} got "
              f"{'-' if x['got'] is None else round(x['got'], 3)}")
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "build", "module", "fixed", "score"])
    ap.add_argument("run", nargs="?")
    ap.add_argument("--label", default="run")
    a = ap.parse_args()
    if a.cmd == "fetch":
        fetch()
    elif a.cmd == "build":
        build()
    elif a.cmd == "module":
        score(module(), "module")
        score(module(SCR / "module" / (TASK + "_compensated"), compensate=True), "module_compensated")
        score(module(SCR / "module" / (TASK + "_auto"), auto=True), "module_auto")
    elif a.cmd == "fixed":
        score(fixed(), "fixed")
    else:
        score(a.run, a.label)


if __name__ == "__main__":
    main()
