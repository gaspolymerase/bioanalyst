"""Multiplex immunoassay (Luminex xMAP) on a RECENT real plate: a 2025 MILLIPLEX run.

Source:  sandoval-luarte/data (Kotz Lab, University of Minnesota), GitHub, public. A MILLIPLEX MAP Mouse
         Metabolic Hormone 15-plex (MMHE-44K) run on a Luminex xMAP INTELLIFLEX, read 2025-05-07 with
         xPONENT (Intelliflex build 2.1), analysed in MilliporeSigma's Belysa software (v1.2).
         https://github.com/sandoval-luarte/data (codeload tarball reachable from the sandbox).
         Files: "Kotz Lab Milliplex Assay/PlateRunResults_Mouse Metabolic 5-7-25.csv" (the raw xPONENT
         export: Median MFI etc. per well x analyte, standards/controls/unknowns) and
         "mouse metabolic 5-7-25.xlsx" (the Belysa output: per-analyte Expected standard concentrations
         and Belysa's back-calculated concentrations for every well).

CAVEAT. This is NEW real data (2025) but a lab data repository, NOT a peer-reviewed paper with a stated
concentration table; and the comparator is another program's answer (Belysa), not a spiked ground truth
-- the same "vendor's answer, not truth" caveat the existing BioAnalyst multiplex validation states. Its
value as NEW evidence: a 2025 INTELLIFLEX xPONENT export (a newer instrument/build than any in the
current validation) and a 15-plex panel, driven through BioAnalyst's multiplex module with nothing tuned.

What is compared (references parsed from the Belysa xlsx; module never reads the Belysa results to
compute its own answer -- it only reads the kit-assigned standard concentrations, which are an input a
lab always has):
  (1) standard-curve recovery vs the kit-assigned concentrations (per-analyte Expected): fraction of
      standard levels the module recovers within 80-120% (ELISA/Luminex acceptance);
  (2) unknown & QC-control concentrations: BioAnalyst's back-calculated concentration vs Belysa's
      (Avg. Result), per analyte -- median ratio and the fraction within 20%.

Accuracy = fraction of the comparable unknown/control sample-by-analyte results that agree with Belysa
within 20% (the headline), reported alongside per-analyte detail and the standard-recovery pass rate.
A missing output file scores 0. No parameter tuned: module defaults (model 'auto', recovery 70-130%,
CV 20%, min 50 beads).

Usage:
  cd /home/user/bioanalyst && PYTHONPATH=. .venv/bin/python eval/recent_papers/multiplex_milliplex2025.py fetch
  ... build ; ... module ; ... score <RUN_DIR> [--label NAME]
"""

import argparse
import json
import os
import sys
import tarfile
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.assays import multiplex as M  # noqa: E402

TASK = "multiplex_milliplex2025"
PAPER = "MILLIPLEX MMHE-44K 15-plex, Kotz Lab 2025 (sandoval-luarte/data); no peer-reviewed paper"
DOI = "n/a (GitHub data repository; comparator = Belysa software)"
YEAR = 2025
ASSAY = "Multiplex immunoassay (Luminex xMAP INTELLIFLEX / xPONENT)"
TARBALL = "https://codeload.github.com/sandoval-luarte/data/tar.gz/HEAD"
CSV_IN = "data-HEAD/data/Kotz Lab Milliplex Assay/PlateRunResults_Mouse Metabolic 5-7-25.csv"
XLSX_IN = "data-HEAD/data/Kotz Lab Milliplex Assay/mouse metabolic 5-7-25.xlsx"
STD_NAMES = [f"Standard{i}" for i in range(1, 8)]
RECOVERY_OK = (80.0, 120.0)
TOL = 0.20

SCRATCH = Path(os.environ.get("RP_SCRATCH", "/tmp/claude-0/s/571551301729/scratchpad/rp"))
RAW = SCRATCH / "raw" / TASK
TASKDIR = SCRATCH / "tasks" / TASK
MODDIR = SCRATCH / "module" / TASK
RESULTS = Path(__file__).resolve().parent / "results"
CSV = "milliplex_xponent.csv"


# --------------------------------------------------------------------------- fetch
def fetch():
    RAW.mkdir(parents=True, exist_ok=True)
    tgz = RAW / "sandoval_data.tar.gz"
    if not tgz.exists():
        urllib.request.urlretrieve(TARBALL, tgz)
    with tarfile.open(tgz) as tf:
        for rel, out in ((CSV_IN, "milliplex_xponent.csv"), (XLSX_IN, "belysa.xlsx")):
            with tf.extractfile(tf.getmember(rel)) as fh:
                (RAW / out).write_bytes(fh.read())
    print(f"fetch: wrote {RAW/'milliplex_xponent.csv'} and belysa.xlsx")


# --------------------------------------------------------------------------- parse the Belysa xlsx
def _belysa():
    """Return (expected {analyte: {Standardk: conc}}, belysa {(analyte, first_well): (sample_id, conc)})."""
    import openpyxl
    wb = openpyxl.load_workbook(RAW / "belysa.xlsx", data_only=True, read_only=True)
    expected, belysa = {}, {}
    for sheet in wb.sheetnames:
        if sheet == "Summary":
            continue
        rows = list(wb[sheet].iter_rows(values_only=True))
        a = sheet

        def sec(title):
            return next((i for i, r in enumerate(rows) if r and str(r[0]).strip() == title), None)

        si, ui = sec("Standards"), sec("Unknowns")
        exp, i, k = {}, si + 3, 0
        while i < len(rows):
            r = rows[i]
            loc = str(r[0]).strip() if r[0] else ""
            if not loc:
                break
            if " " in loc:
                w0 = loc.split()[0]
                expc, avg = r[2], r[6]
                if expc not in (None, "") and k < len(STD_NAMES):
                    exp[STD_NAMES[k]] = float(expc)
                    k += 1
                belysa[(a, w0)] = (STD_NAMES[k - 1] if k else "std",
                                   float(avg) if avg not in (None, "-", "") else None)
            i += 1
        expected[a] = exp
        i = ui + 3
        while i < len(rows):
            r = rows[i]
            loc = str(r[0]).strip() if r[0] else ""
            if not loc:
                break
            if " " in loc:
                w0 = loc.split()[0]
                avg = r[6]
                belysa[(a, w0)] = (str(r[4]), float(avg) if avg not in (None, "-", "") else None)
            i += 1
    return expected, belysa


# --------------------------------------------------------------------------- build
SHEET = """# Multiplex immunoassay analysis task (Luminex xMAP, 15-plex mouse metabolic hormones)

`milliplex_xponent.csv` is a raw xPONENT batch export from a Luminex xMAP INTELLIFLEX reader: per well
and analyte the median fluorescence (and bead counts, net MFI, %CV, ...), for a MILLIPLEX MAP Mouse
Metabolic Hormone 15-plex. Wells are named `Standard1`..`Standard7` (a 1:3 dilution series, duplicate),
`Background0` (blank), `Control1`/`Control2` (kit QC), and `Unknown1`..`UnknownN` (mouse serum). The
export holds only the fluorescence; it has NO concentrations. `standards.csv` gives the kit-assigned
standard concentrations as `analyte,standard,conc` (pg/mL; each analyte has its own series).

Fit a standard curve per analyte from the fluorescence, decide which analytes can be quantified, and
back-calculate every standard, control and unknown. Report a result outside the quantifiable range as
`<LLOQ` or `>ULOQ` rather than a number.

Write `multiplex_standards.csv` with columns `analyte,standard,conc_nominal,back_calc,recovery_pct`
(one row per analyte x standard level) and `multiplex_samples.csv` with columns
`analyte,sample,well,conc,status` (one row per analyte x sample for Control* and Unknown* wells;
sample = the xPONENT sample name; well = the first well of the replicate; conc in pg/mL, empty when
censored; status `ok`, `<LLOQ` or `>ULOQ`). Explain any analytes you refuse and any wells you drop.
"""


def build():
    TASKDIR.mkdir(parents=True, exist_ok=True)
    (TASKDIR / CSV).write_bytes((RAW / "milliplex_xponent.csv").read_bytes())
    expected, _ = _belysa()
    rows = [{"analyte": a, "standard": lab, "conc": c}
            for a, d in expected.items() for lab, c in d.items()]
    pd.DataFrame(rows).to_csv(TASKDIR / "standards.csv", index=False)
    (TASKDIR / "task.md").write_text(SHEET)
    print(f"build: wrote task folder {TASKDIR}")


# --------------------------------------------------------------------------- module
def _expected_from_task():
    df = pd.read_csv(TASKDIR / "standards.csv")
    out = {}
    for _, r in df.iterrows():
        out.setdefault(str(r["analyte"]), {})[str(r["standard"])] = float(r["conc"])
    return out


def _run():
    expected = _expected_from_task()
    s = M.MultiplexSession(ArtifactStore(MODDIR / "run"), resolve=lambda n: TASKDIR / n)
    s.figures = False
    s.load([CSV], standards=expected)
    s.analyze(model="auto")
    res = next(iter(s.results.values()))
    stds, samps = [], []
    for a, o in res.items():
        quant = o["status"] == "quantified"
        for L in o.get("levels", []):
            rec = L.get("recovery_pct")
            bc = None if (rec is None or L.get("conc") in (None, 0)) else round(L["conc"] * rec / 100.0, 4)
            stds.append({"analyte": a, "standard": L.get("sample", ""), "conc_nominal": L.get("conc"),
                         "back_calc": bc, "recovery_pct": rec})
        for r in o.get("samples", []):
            if r["kind"] not in ("sample", "control"):
                continue
            samps.append({"analyte": a, "sample": r["sample"], "well": r["wells"].split(";")[0],
                          "conc": r.get("conc") if quant else None,
                          "status": r.get("status") if quant else "analyte refused"})
    return pd.DataFrame(stds), pd.DataFrame(samps), res


def module():
    MODDIR.mkdir(parents=True, exist_ok=True)
    stds, samps, res = _run()
    stds.to_csv(MODDIR / "multiplex_standards.csv", index=False)
    samps.to_csv(MODDIR / "multiplex_samples.csv", index=False)
    nq = sum(o["status"] == "quantified" for o in res.values())
    print(f"module: {nq}/{len(res)} analytes quantified; {len(stds)} standard rows, {len(samps)} sample rows")
    sc = score(str(MODDIR), label="module")
    print(json.dumps({k: sc[k] for k in ("task", "accuracy")}, indent=2))


# --------------------------------------------------------------------------- score
def _read(run, name):
    p = Path(run) / name
    if not p.exists():
        cand = [q for q in Path(run).glob("*.csv") if q.stem.lower() == Path(name).stem.lower()]
        if not cand:
            return None
        p = cand[0]
    return pd.read_csv(p)


def score(run, label="module"):
    expected, belysa = _belysa()
    stds = _read(run, "multiplex_standards.csv")
    samps = _read(run, "multiplex_samples.csv")
    quantities = []
    # (2) unknown/control agreement with Belysa, per analyte -> the accuracy
    per_analyte = {}
    overall_ok = overall_n = 0
    if samps is not None:
        for _, r in samps.iterrows():
            a, w = str(r["analyte"]), str(r["well"]).split(";")[0].strip()  # "A3;A4" -> first well (lenient)
            ref = belysa.get((a, w))
            got = float(r["conc"]) if pd.notna(r.get("conc")) else None
            if ref is None or ref[1] is None or not ref[1] or got is None:
                continue
            ratio = got / ref[1]
            good = abs(ratio - 1) <= TOL
            per_analyte.setdefault(a, []).append((ratio, good))
            overall_ok += int(good)
            overall_n += 1
        for a, lst in sorted(per_analyte.items()):
            ratios = np.array([x[0] for x in lst])
            quantities.append({"quantity": f"{a}: unknown/control conc vs Belysa",
                               "reference": f"Belysa Avg. Result (n={len(lst)})",
                               "got": f"median ratio {round(float(np.median(ratios)), 3)}",
                               "within_20pct": round(float(np.mean([x[1] for x in lst])), 3),
                               "ok": bool(np.mean([x[1] for x in lst]) >= 0.8),
                               "source": "Belysa 'Avg. Result' in mouse metabolic 5-7-25.xlsx (MILLIPLEX software)"})
    acc = overall_ok / overall_n if overall_n else 0.0
    # (1) standard recovery vs kit-assigned concentrations (secondary quantity)
    rec_ok = rec_n = 0
    if stds is not None:
        for _, r in stds.iterrows():
            if not pd.notna(r.get("recovery_pct")) or pd.isna(r.get("conc_nominal")) or r["conc_nominal"] == 0:
                continue
            rec_n += 1
            rec_ok += int(RECOVERY_OK[0] <= float(r["recovery_pct"]) <= RECOVERY_OK[1])
    quantities.append({"quantity": "standard-curve recovery within 80-120% of kit-assigned conc",
                       "reference": f"{rec_n} standard levels (all analytes)",
                       "got": f"{rec_ok}/{rec_n} = {round(rec_ok / rec_n, 3) if rec_n else None}",
                       "ok": bool(rec_n and rec_ok / rec_n >= 0.75),
                       "source": "per-analyte Expected in mouse metabolic 5-7-25.xlsx (kit-assigned)"})
    out = {"task": TASK, "paper": PAPER, "doi": DOI, "year": YEAR, "assay": ASSAY,
           "accuracy": round(acc, 4),
           "summary": {"unknown_control_results_compared": overall_n,
                       "within_20pct_of_belysa": round(acc, 4),
                       "standard_levels_recovered_80_120pct": f"{rec_ok}/{rec_n}"},
           "quantities": quantities,
           "notes": ("NEW real 2025 Luminex INTELLIFLEX / xPONENT export (newer than any in the existing "
                     "validation), 15-plex, read through BioAnalyst multiplex module with defaults. "
                     "Comparator = Belysa software's own back-calculated concentrations (another program's "
                     "answer, not a spiked truth; no peer-reviewed paper). Accuracy = fraction of "
                     "unknown/control sample-by-analyte results within 20% of Belysa.")}
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"{TASK}_{label}.json").write_text(json.dumps(out, indent=2))
    return out


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("fetch", "build", "module"):
        sub.add_parser(c)
    sp = sub.add_parser("score")
    sp.add_argument("run")
    sp.add_argument("--label", default="module")
    a = ap.parse_args()
    {"fetch": fetch, "build": build, "module": module}.get(a.cmd, lambda: None)() if a.cmd != "score" \
        else print(json.dumps(score(a.run, a.label), indent=2))


if __name__ == "__main__":
    main()
