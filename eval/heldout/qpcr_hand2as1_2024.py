"""HELD-OUT qPCR task: HAND2-AS1 and CDK1 in hepatoblastoma vs paired adjacent liver (Heliyon 2024).

Paper:  HAND2-AS1 plays a tumor-suppressive role in hepatoblastoma through the negative regulation of CDK1.
        Heliyon 2024;10(17):e35930 (PMC11402935, CC BY). DOI 10.1016/j.heliyon.2024.e35930.
Data:   the paper's "Supplementary Material_2" (raw experimental data; mmc2.xlsx on the PMC open-access bucket,
        pmc-oa-opendata.s3.amazonaws.com/PMC11402935.1/). Sheet 'Fig 2' (Fig. 2A, HAND2-AS1) and sheet 'Fig 4'
        (Fig. 4C, CDK1): for each of 20 hepatoblastoma tissues and its paired adjacent normal tissue, three technical
        Ct values of the target and three of GAPDH (SYBR, 2^-ddCt method), plus the authors' own per-sample relative
        expression (mean of the three technical 2^-ddCt). The authors' calibrator is not stated: their values are a
        constant multiple of 2^-(dCt - mean adjacent dCt) (x1.27 for HAND2-AS1, x1.11 for CDK1), i.e. a different
        calibrator dCt, which only rescales every sample of a target by the same factor.
        The task folder gets the raw Ct values only (as a long well table; the sheet gives no plate positions, so
        wells are numbered in order); the authors' derived columns stay with the scorer.
Paper numbers:
  - per-sample relative expression of HAND2-AS1 (40 tissues) and CDK1 (40 tissues): the authors' 'Relative
    expression' rows in mmc2.xlsx (their computation; parsed at score time from the downloaded file);
  - Results 3.2: "HAND2-AS1 expression was dramatically decreased within HB tissue samples than paired adjacent normal
    tissue samples (n = 20; P < 0.001)";
  - Results 3.4: "CDK1 mRNA expression was upregulated in HB tissue samples when compared with paired adjacent normal
    tissue samples (P < 0.001)"; "HAND2-AS1 mRNA expression was negatively linked to CDK1 mRNA expression" in the
    collected HB tissues (P < 0.001, Fig. 4B).

Compared:
  A. 80 per-sample relative expression values (target x tissue), compared calibrator-free: both the authors' values
     and the submitted values are divided by the geometric mean of their own 20 adjacent-tissue values for that
     target (any choice of calibrator cancels); ok when the rescaled value is within 10% of the authors' rescaled
     value (the authors average 2^-ddCt over technical replicates, the usual alternative averages Ct first; 10%
     covers that difference and nothing larger);
  B. 3 claims: HAND2-AS1 lower in HB with p < 0.001; CDK1 higher in HB with p < 0.001; HAND2-AS1 vs CDK1 correlation
     negative with p < 0.001.
Accuracy = 0.5 x (fraction of A ok) + 0.5 x (fraction of B ok). Missing files score their part 0.

Module run: QpcrSession.load on the two plate files, relative_expression(["GAPDH"], control_group="adjacent",
method="livak") per plate (the paper's 2^-ddCt with GAPDH, calibrated on the adjacent group); paired t-test on
log2 relative expression (stats.compare design="paired", subjects = tissue pair), Pearson correlation of log2
HAND2-AS1 vs log2 CDK1 over the 40 tissues.

    PYTHONPATH=. .venv/bin/python eval/heldout/qpcr_hand2as1_2024.py fetch|build|module|score RUN_DIR [--label L]
"""

import argparse
import math
import re
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ROOT, cols, dirs, fetch_pmc, num, read_out, save  # noqa: E402

TASK = "qpcr_hand2as1_2024"
PMCID = "PMC11402935.1"
PAPER = ("HAND2-AS1 plays a tumor-suppressive role in hepatoblastoma through the negative regulation of CDK1. "
         "Heliyon 2024;10:e35930")
DOI = "10.1016/j.heliyon.2024.e35930"
RAW, TASKD, MODD = dirs(TASK)
PANELS = {"HAND2-AS1": "Fig 2", "CDK1": "Fig 4"}
REL_TOL = 0.10
SRC_TAB = "mmc2.xlsx (Supplementary Material_2), 'Relative expression' rows, sheets Fig 2 (2A) and Fig 4 (4C)"
SRC_TXT = "Heliyon 2024;10:e35930, Results 3.2 and 3.4"

SHEET = """# qPCR analysis task: a lncRNA and CDK1 in hepatoblastoma vs paired adjacent liver

Twenty hepatoblastoma (HB) tumours and the adjacent non-tumour liver of the same patients were collected. Total RNA
(TRIzol), reverse transcription and SYBR Green qPCR; GAPDH is the reference gene. Each cDNA was run in technical
triplicate for the target and for GAPDH. Two targets were measured on separate runs, each with its own GAPDH wells:
the lncRNA HAND2-AS1 (`run_HAND2-AS1.csv`) and CDK1 (`run_CDK1.csv`).

Each run file is a results table with columns `Well`, `Sample Name`, `Target Name`, `Cq`. Samples are named
`Adjacent_<k>` and `Hepatoblastoma_<k>`; the same k is the same patient (k = 1..20). The lab rebuilt these tables
from its Ct sheet, which did not keep plate positions, so the wells are numbered in order and say nothing about
the plate layout.

Questions: is each target lower or higher in tumour than in the paired adjacent tissue (relative expression by the
2^-ddCt method against GAPDH, with the adjacent tissues as the calibrator group, so the adjacent group averages about
1), how significant is the difference, and are HAND2-AS1 and CDK1 levels correlated across the tissues?

Write:
- `qpcr_samples.csv` with columns `target,sample,group,relative_expression` (one row per target and tissue sample;
  group `adjacent` or `tumour`);
- `qpcr_tests.csv` with columns `analysis,estimate,p_value,test` and three rows: `HAND2-AS1 tumour vs adjacent` and
  `CDK1 tumour vs adjacent` (estimate = tumour/adjacent fold change), and `HAND2-AS1 vs CDK1 correlation`
  (estimate = correlation coefficient).
State how you treated technical replicates and the pairing.
"""


def fetch():
    fetch_pmc(PMCID, ["mmc2.xlsx", f"{PMCID}.txt"], RAW)
    print("fetched", RAW)


def parse():
    """{target: DataFrame(sample, group, pair, rep, ct_target, ct_ref, authors_rel)} from mmc2.xlsx."""
    out = {}
    for target, sheet in PANELS.items():
        v = pd.read_excel(RAW / "mmc2.xlsx", sheet_name=sheet, header=None)
        rows = []
        for i in range(len(v)):
            if str(v.iat[i, 0]).strip() != "Sample" or not re.match(r"(Adjacent|Hepatoblastoma)_\d+$", str(v.iat[i, 1])):
                continue
            samples = [str(x) for x in v.iloc[i, 1:].tolist() if re.match(r"(Adjacent|Hepatoblastoma)_\d+$", str(x))]
            assert str(v.iat[i + 1, 0]).startswith("Ct value of target") and \
                str(v.iat[i + 4, 0]).startswith("Ct value of internal reference"), (sheet, i)
            rel_i = next(k for k in range(i, i + 25) if str(v.iat[k, 0]).strip() == "Relative expression")
            for j, s in enumerate(samples):
                for r in range(3):
                    rows.append({"sample": s, "group": "adjacent" if s.startswith("Adjacent") else "tumour",
                                 "pair": int(s.split("_")[1]), "rep": r + 1,
                                 "ct_target": float(v.iat[i + 1 + r, j + 1]), "ct_ref": float(v.iat[i + 4 + r, j + 1]),
                                 "authors_rel": float(v.iat[rel_i, j + 1])})
        d = pd.DataFrame(rows)
        assert d["sample"].nunique() == 40, (target, d["sample"].nunique())
        out[target] = d
    return out


def build():
    if TASKD.exists():
        shutil.rmtree(TASKD)
    TASKD.mkdir(parents=True)
    rows384 = "ABCDEFGHIJKLMNOP"
    for target, d in parse().items():
        wells, k = [], 0
        for _, r in d.iterrows():
            for tname, ct in ((target, r.ct_target), ("GAPDH", r.ct_ref)):
                wells.append({"Well": f"{rows384[k // 24]}{k % 24 + 1}", "Sample Name": r["sample"],
                              "Target Name": tname, "Cq": round(ct, 3)})
                k += 1
        pd.DataFrame(wells).to_csv(TASKD / f"run_{target}.csv", index=False)
    (TASKD / "task.md").write_text(SHEET)
    print("build:", TASKD, sorted(p.name for p in TASKD.iterdir()))


def module():
    sys.path.insert(0, str(ROOT))
    from scipy import stats as ss

    from benchanalyst import stats
    from benchanalyst.artifacts import ArtifactStore
    from benchanalyst.assays import qpcr
    if MODD.exists():
        shutil.rmtree(MODD)
    MODD.mkdir(parents=True)
    samp, tests = [], []
    for target in PANELS:
        s = qpcr.QpcrSession(ArtifactStore(MODD / f"store_{target}"))
        s.load([f"run_{target}.csv"], lambda n: TASKD / n)
        groups = {x: ("adjacent" if x.startswith("Adjacent") else "tumour") for x in s.sample_names()}
        s.relative_expression(["GAPDH"], groups=groups, control_group="adjacent", method="livak")
        e = s.expr[s.expr.target == target]
        rq_col = next(c for c in ("rq", "fold_change", "fc", "relative_expression") if c in e.columns)
        for _, r in e.iterrows():
            samp.append({"target": target, "sample": r["sample"], "group": groups[r["sample"]],
                         "relative_expression": float(r[rq_col])})
        vals = {r["sample"]: math.log2(float(r[rq_col])) for _, r in e.iterrows()}
        res, _ = stats.compare(vals, groups, design="paired", subjects={k: k.split("_")[1] for k in vals},
                               order=["adjacent", "tumour"])
        p = res.get("p")
        fc = 2 ** (np.mean([v for k, v in vals.items() if groups[k] == "tumour"]) -
                   np.mean([v for k, v in vals.items() if groups[k] == "adjacent"]))
        tests.append({"analysis": f"{target} tumour vs adjacent", "estimate": fc, "p_value": p,
                      "test": res.get("test")})
    S = pd.DataFrame(samp)
    S.to_csv(MODD / "qpcr_samples.csv", index=False)
    w = S.pivot(index="sample", columns="target", values="relative_expression").dropna()
    r, p = ss.pearsonr(np.log2(w["HAND2-AS1"]), np.log2(w["CDK1"]))
    tests.append({"analysis": "HAND2-AS1 vs CDK1 correlation", "estimate": r, "p_value": p,
                  "test": f"Pearson, log2 relative expression, n = {len(w)} tissues"})
    pd.DataFrame(tests).to_csv(MODD / "qpcr_tests.csv", index=False)
    return score(MODD, "module")


def _gmean(v):
    v = [x for x in v if x is not None and x == x and x > 0]
    return float(np.exp(np.mean(np.log(v)))) if len(v) >= 10 else None


def score(run, label="run"):
    run = Path(run)
    ref = parse()
    S, T = read_out(run, "qpcr_samples.csv"), read_out(run, "qpcr_tests.csv")
    qa, qb = [], []
    got = {}
    if S is not None:
        c = cols(S)
        for _, r in S.iterrows():
            t = str(r.get(c.get("target"), "")).upper().replace(" ", "")
            t = "HAND2-AS1" if "HAND2" in t else ("CDK1" if "CDK1" in t else None)
            got[(t, str(r.get(c.get("sample"), "")).strip())] = num(r.get(c.get("relative_expression")))
    for target, d in ref.items():
        auth = d.groupby("sample")["authors_rel"].first()
        adj = [s for s in auth.index if s.startswith("Adjacent")]
        ka = _gmean([auth[s] for s in adj])
        kg = _gmean([got.get((target, s)) for s in adj])
        for s, a in auth.items():
            g = got.get((target, s))
            gs = None if g is None or kg is None or not g > 0 else g / kg
            qa.append({"quantity": f"{target} relative expression / adjacent geometric mean, {s}",
                       "reference": round(a / ka, 4), "got": None if gs is None else round(gs, 4),
                       "ok": gs is not None and abs(gs - a / ka) <= REL_TOL * a / ka, "source": SRC_TAB})
    tests = {}
    if T is not None:
        c = cols(T)
        for _, r in T.iterrows():
            a = str(r.get(c.get("analysis"), "")).lower()
            key = "corr" if "corr" in a else ("HAND2-AS1" if "hand2" in a else ("CDK1" if "cdk1" in a else None))
            if key:
                tests[key] = (num(r.get(c.get("estimate"))), num(r.get(c.get("p_value") or c.get("p"))))
    for key, want, txt in (("HAND2-AS1", lambda e: e < 1, "HAND2-AS1 lower in tumour, p < 0.001"),
                           ("CDK1", lambda e: e > 1, "CDK1 higher in tumour, p < 0.001"),
                           ("corr", lambda e: e < 0, "HAND2-AS1 vs CDK1 negative correlation, p < 0.001")):
        e, p = tests.get(key, (None, None))
        qb.append({"quantity": txt, "reference": "direction as stated, P < 0.001", "got": {"estimate": e, "p": p},
                   "ok": e is not None and p is not None and want(e) and p < 0.001, "source": SRC_TXT})
    fa = sum(x["ok"] for x in qa) / len(qa)
    fb = sum(x["ok"] for x in qb) / len(qb)
    acc = 0.5 * fa + 0.5 * fb
    return save(TASK, label, {"task": TASK, "paper": PAPER, "doi": DOI, "year": 2024, "assay": "qPCR (2^-ddCt)",
                              "label": label, "accuracy": round(acc, 4), "per_sample_fraction_ok": round(fa, 4),
                              "claims_fraction_ok": round(fb, 4), "quantities": qb + qa,
                              "notes": "Per-sample references are the authors' own 2^-ddCt (mean over technical "
                                       "replicates), both sides rescaled to the geometric mean of the adjacent "
                                       "tissues; claims are from the Results text."})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "build", "module", "score"])
    ap.add_argument("run", nargs="?")
    ap.add_argument("--label", default="run")
    a = ap.parse_args()
    if a.cmd == "score":
        score(a.run, a.label)
    else:
        {"fetch": fetch, "build": build, "module": module}[a.cmd]()


if __name__ == "__main__":
    main()
