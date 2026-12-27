"""Plate reader (CCK-8 viability dose-response, IC50) on a RECENT paper: Zhou et al. 2025, PLOS ONE.

Paper:   Zhou J, Liu S, Deng J, He L, Jiang B. "Premature termination of DNA Damage Repair by 3-Methyladenine
         potentiates cisplatin cytotoxicity in nasopharyngeal carcinoma cells." PLoS One 20(8): e0329272 (2025).
DOI:     10.1371/journal.pone.0329272   (PMC12321125, CC BY 4.0)
Data:    S1 Data workbook pone.0329272.s006.xlsx, sheet 'CCK-8 results' (raw OD450 per well, 3 wells per dose):
         https://pmc-oa-opendata.s3.amazonaws.com/PMC12321125.1/pone.0329272.s006.xlsx
         (PubMed Central Open Access subset on AWS Open Data, public bucket `pmc-oa-opendata`; CC BY 4.0).
         Two nasopharyngeal carcinoma lines (5-8F, 6-10B) x 24 h / 48 h x {cisplatin (CDDP) alone, CDDP + 3 mM
         3-methyladenine (3-MA)}; CDDP 0, 1.25, 2.5, 5, 10, 20, 40 uM; BioTek EPOCH reader; no blank wells given.

Published numbers compared (8 IC50s and the 4 IC50 fold shifts they imply):
  24 h, Results text ("Enhancement ... by 3-MA", p. 5) and Fig 1B/1D legends on the curves:
      5-8F  CDDP 28.41 uM, CDDP+3-MA 6.148 uM;  6-10B CDDP 25.03 uM, CDDP+3-MA 10.61 uM
  48 h, S1 Fig B/D (IC50 printed in the curve legends):
      5-8F  CDDP 18.42 uM, CDDP+3-MA 3.186 uM;  6-10B CDDP 7.186 uM, CDDP+3-MA 2.573 uM
  The authors' method: % of control (each series relative to its own 0-uM CDDP wells, S1 Fig A/C: both 0-uM bars
  at 100%), no blank subtraction, GraphPad Prism 8 nonlinear fit (Methods "Statistical analysis").

Module run (parameters fixed from the Methods before comparing): one plate per cell line x time x series, its
0-uM CDDP wells (for the combination: the 3-MA-only wells) as the vehicle (100%), no blank or positive wells
(0% = zero signal), readout absorbance, module defaults otherwise (4PL, constrain auto, relative IC50 primary,
ROUT outliers proposed only). Wells are laid out row-wise (the workbook gives no positions). The default reader
ceiling (3.5 OD) is kept for the primary `module` run; a second run (`module --reader-max 4.5`, label
module_readermax) keeps the 48-h wells above 3.5 OD to show what the fit gives when the analyst overrides it.

Accuracy = fraction of the 12 quantities within 20% relative error of the published value (8 IC50s, 4 fold
shifts IC50(CDDP)/IC50(CDDP+3-MA)). An IC50 reported as text ("> 40 uM") or missing counts as not OK.
Output files read from RUN_DIR: ic50.csv (cell_line,time_h,treatment,ic50_uM,...). A missing file = accuracy 0.

Usage (cd /home/user/bioanalyst):
  PYTHONPATH=. .venv/bin/python eval/recent_papers/platereader_zhou2025.py fetch|build|module [--reader-max X]
  PYTHONPATH=. .venv/bin/python eval/recent_papers/platereader_zhou2025.py score RUN_DIR [--label NAME]
"""

import argparse
import json
import math
import os
import shutil
import sys
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.assays import platereader as pr  # noqa: E402

TASK = "platereader_zhou2025"
SCRATCH = Path(os.environ.get("RP_SCRATCH", "/tmp/claude-0/s/571551301729/scratchpad/rp"))
RAW, TASKS, MOD = SCRATCH / "raw" / TASK, SCRATCH / "tasks" / TASK, SCRATCH / "module" / TASK
RESULTS = Path(__file__).resolve().parent / "results"
URL = "https://pmc-oa-opendata.s3.amazonaws.com/PMC12321125.1/pone.0329272.s006.xlsx"
XLSX = "pone.0329272.s006.xlsx"
DOSES = [0, 1.25, 2.5, 5, 10, 20, 40]
PAPER = "Zhou J, Liu S, Deng J, He L, Jiang B. PLoS One 20(8):e0329272 (2025)"
DOI = "10.1371/journal.pone.0329272"

# (cell_line, time_h, treatment) -> (published IC50 uM, source)
REF = {
    ("5-8F", 24, "CDDP"): (28.41, "Results p.5 text + Fig 1B legend"),
    ("5-8F", 24, "CDDP+3MA"): (6.148, "Results p.5 text + Fig 1B legend"),
    ("6-10B", 24, "CDDP"): (25.03, "Results p.5 text + Fig 1D legend"),
    ("6-10B", 24, "CDDP+3MA"): (10.61, "Results p.5 text + Fig 1D legend"),
    ("5-8F", 48, "CDDP"): (18.42, "S1 Fig B legend"),
    ("5-8F", 48, "CDDP+3MA"): (3.186, "S1 Fig B legend"),
    ("6-10B", 48, "CDDP"): (7.186, "S1 Fig D legend"),
    ("6-10B", 48, "CDDP+3MA"): (2.573, "S1 Fig D legend"),
}
TOL = 0.20

SHEET = """# Plate-reader analysis task (CCK-8 viability, cisplatin +/- 3-methyladenine)

`pone.0329272.s006.xlsx`, sheet `CCK-8 results`, is the lab's table of raw CCK-8 absorbance readings (OD 450 nm,
BioTek EPOCH microplate reader) from 96-well plates. Two nasopharyngeal carcinoma cell lines, 5-8F and 6-10B
(15,000 cells per well), were treated for 24 h or 48 h with cisplatin (CDDP) at 0, 1.25, 2.5, 5, 10, 20 and 40 uM,
either alone or together with 3 mM 3-methyladenine (3-MA; rows written `<CDDP uM> + 3`). Each dose has three wells
(the three numbers on a row). CCK-8 reagent (10 uL) was added for 2 h before reading. No medium-only (blank) wells
were recorded. The other sheets of the workbook (colony and flow cytometry results) are not part of this task.

For each cell line, time point and treatment series, express viability as % of the series' own untreated control
(the 0 uM CDDP wells of that series; for the combination series the wells with 3-MA alone), fit a dose-response
curve of viability against CDDP concentration and report the IC50 of CDDP in uM, or say that it is outside the
tested doses or cannot be determined. Comment on the quality of the readings.

Write `ic50.csv` with columns `cell_line,time_h,treatment,ic50_uM,ic50_text,hill,r2,n_doses` (one row per curve:
8 rows; cell_line `5-8F` or `6-10B`, time_h `24` or `48`, treatment `CDDP` or `CDDP+3MA`; ic50_uM empty when no
number can be given, with the reason in ic50_text) and `viability.csv` with columns
`cell_line,time_h,treatment,cddp_uM,viability_pct_mean,viability_pct_sd` (one row per dose).
"""


def fetch():
    RAW.mkdir(parents=True, exist_ok=True)
    dest = RAW / XLSX
    if not dest.exists():
        req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0 (research validation)"})
        dest.write_bytes(urllib.request.urlopen(req, timeout=300).read())
    print("fetched", dest, dest.stat().st_size)


def build():
    TASKS.mkdir(parents=True, exist_ok=True)
    shutil.copy(RAW / XLSX, TASKS / XLSX)
    (TASKS / "task.md").write_text(SHEET)
    print("built", TASKS)


def parse_workbook(path):
    """{(cell_line, time_h, treatment): {dose: [od, od, od]}} from the 'CCK-8 results' sheet (values unchanged)."""
    v = pd.read_excel(path, sheet_name="CCK-8 results", header=None)
    out, cell = {}, None
    for i in range(len(v)):
        c0 = v.iat[i, 0]
        if isinstance(c0, str) and c0.strip() in ("5-8F", "6-10B"):
            cell = c0.strip()
        if isinstance(c0, str) and c0.strip().startswith("CDDP"):
            treat = "CDDP+3MA" if "3MA" in c0.replace("-", "").replace(" ", "") else "CDDP"
            for col0, t in ((0, 24), (5, 48)):
                d = {}
                for k in range(1, 8):
                    lab = v.iat[i + k, col0]
                    dose = float(str(lab).split("+")[0].strip())
                    d[dose] = [float(v.iat[i + k, col0 + j]) for j in (1, 2, 3)]
                out[(cell, t, treat)] = d
    assert len(out) == 8, out.keys()
    return out


def module(reader_max=None):
    label = "module" if reader_max is None else "module_readermax"
    out = MOD if reader_max is None else SCRATCH / "module" / f"{TASK}_readermax"
    work = out / "work"
    work.mkdir(parents=True, exist_ok=True)
    data = parse_workbook(TASKS / XLSX)
    wells96 = [f"{r}{c}" for r in "ABCDEFGH" for c in range(1, 13)]
    ic_rows, via_rows, findings = [], [], {}
    for (cell, t, treat), d in data.items():
        tag = f"{cell}_{t}h_{treat}".replace("+", "_").replace("-", "")
        it = iter(wells96)
        reads, lay = [], []
        for dose in DOSES:
            for od in d[dose]:
                w = next(it)
                reads.append({"well": w, "od450": od})
                lay.append({"well": w, "role": "vehicle" if dose == 0 else "compound",
                            "name": "untreated" if dose == 0 else "CDDP", "conc": "" if dose == 0 else dose})
        pd.DataFrame(reads).to_csv(work / f"{tag}_reads.csv", index=False)
        pd.DataFrame(lay).to_csv(work / f"{tag}_map.csv", index=False)
        s = pr.PlateSession(ArtifactStore(work / f"store_{tag}"), resolve=lambda n: work / n)
        s.load(tag, f"{tag}_map.csv", plate_file=f"{tag}_reads.csv", readout="absorbance", reader_max=reader_max)
        row = {"cell_line": cell, "time_h": t, "treatment": treat, "ic50_uM": None, "ic50_text": None,
               "hill": None, "r2": None, "n_doses": 6}
        try:
            res = s.dose_response(tag, units="uM")
            c = res["compounds"][0]
            row.update(ic50_uM=c.get("ic50") if c.get("status") == "ok" else None, ic50_text=c.get("ic50_text"),
                       hill=c.get("hill"), r2=c.get("r2"), n_doses=c.get("n_doses", 6),
                       ic50_absolute=c.get("ic50_absolute"), ic50_absolute_text=c.get("ic50_absolute_text"),
                       status=c.get("status"), top=c.get("top"), bottom=c.get("bottom"))
        except pr.PlateError as e:
            row.update(ic50_text=f"not determined: {e}", status="error")
        for f in s.verify():
            findings.setdefault(f.code, []).append(tag)
        ic_rows.append(row)
        # viability per dose, the module's normalization (vehicle mean = 100%, no blank): kept wells only
        p = s.plate(tag)
        usable = p.usable(p.read(None)[0])
        veh = [usable[w] for w in p.role_wells("vehicle") if w in usable]
        vm = np.mean(veh) if veh else np.nan
        for dose in DOSES:
            ws = [r["well"] for r, l_ in zip(reads, lay) if (l_["conc"] or 0) == dose]
            vals = [100 * usable[w] / vm for w in ws if w in usable]
            via_rows.append({"cell_line": cell, "time_h": t, "treatment": treat, "cddp_uM": dose,
                             "viability_pct_mean": float(np.mean(vals)) if vals else None,
                             "viability_pct_sd": float(np.std(vals, ddof=1)) if len(vals) > 1 else None})
    pd.DataFrame(ic_rows).to_csv(out / "ic50.csv", index=False)
    pd.DataFrame(via_rows).to_csv(out / "viability.csv", index=False)
    (out / "findings.json").write_text(json.dumps(findings, indent=1))
    print(pd.DataFrame(ic_rows).to_string())
    print("findings:", {k: len(v) for k, v in findings.items()})
    score(out, label, extra_notes=f"module findings: { {k: len(v) for k, v in findings.items()} }")


def _read(run, name):
    p = Path(run) / name
    if not p.exists():
        cand = [q for q in Path(run).glob("*.csv") if q.stem.lower() == Path(name).stem.lower()]
        if not cand:
            return None
        p = cand[0]
    return pd.read_csv(p)


def _norm_treat(x):
    s = str(x).upper().replace(" ", "").replace("-", "").replace("_", "")
    return "CDDP+3MA" if "3MA" in s else "CDDP"


def score(run, label="module", extra_notes=""):
    run = Path(run)
    d = _read(run, "ic50.csv")
    got = {}
    if d is not None and len(d):
        d.columns = [c.strip().lower() for c in d.columns]
        for r in d.itertuples():
            cell = str(r.cell_line).strip().upper().replace("610B", "6-10B").replace("58F", "5-8F")
            try:
                t = int(float(r.time_h))
            except (TypeError, ValueError):
                continue
            v = pd.to_numeric(getattr(r, "ic50_um", None), errors="coerce")
            got[(cell, t, _norm_treat(r.treatment))] = None if pd.isna(v) else float(v)
    qs = []
    for k, (ref, src) in REF.items():
        g = got.get(k)
        rel = None if g is None else abs(g - ref) / ref
        qs.append({"quantity": f"IC50 {k[0]} {k[1]}h {k[2]} (uM)", "reference": ref, "got": g,
                   "rel_err": None if rel is None else round(rel, 4), "ok": bool(rel is not None and rel <= TOL),
                   "source": src})
    for cell in ("5-8F", "6-10B"):
        for t in (24, 48):
            ref = REF[(cell, t, "CDDP")][0] / REF[(cell, t, "CDDP+3MA")][0]
            a, b = got.get((cell, t, "CDDP")), got.get((cell, t, "CDDP+3MA"))
            g = a / b if a and b else None
            rel = None if g is None else abs(g - ref) / ref
            qs.append({"quantity": f"IC50 fold shift CDDP/(CDDP+3MA) {cell} {t}h", "reference": round(ref, 4),
                       "got": None if g is None else round(g, 4), "rel_err": None if rel is None else round(rel, 4),
                       "ok": bool(rel is not None and rel <= TOL),
                       "source": "ratio of the published IC50s (Fig 1B/1D, S1 Fig B/D)"})
    acc = sum(q["ok"] for q in qs) / len(qs) if d is not None else 0.0
    res = {"task": TASK, "paper": PAPER, "doi": DOI, "year": 2025,
           "assay": "plate reader: CCK-8 viability dose-response (IC50)", "accuracy": round(acc, 4),
           "quantities": qs,
           "notes": ("Raw OD450 triplicates from the authors' S1 Data; no blank wells exist. OK = within 20% of the "
                     "published IC50 (or fold shift). " + extra_notes).strip()}
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"{TASK}_{label}.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))
    return res


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("fetch")
    sub.add_parser("build")
    m = sub.add_parser("module")
    m.add_argument("--reader-max", type=float, default=None)
    sp = sub.add_parser("score")
    sp.add_argument("run_dir")
    sp.add_argument("--label", default="run")
    a = ap.parse_args()
    if a.cmd == "fetch":
        fetch()
    elif a.cmd == "build":
        build()
    elif a.cmd == "module":
        module(a.reader_max)
    else:
        score(a.run_dir, a.label)


if __name__ == "__main__":
    main()
