"""DNA gel electrophoresis (genotyping, band sizing) on a RECENT paper: Hua et al. 2024, eLife.

Paper:   Hua X, Zhao C, Tian J, Wang J, Miao X, Zheng G, Wu M, Ye M, Liu Y, Zhou Y. "A Ctnnb1 enhancer
         transcriptionally regulates Wnt signaling dosage to balance homeostasis and tumorigenesis of
         intestinal epithelia." eLife 13:e98238 (2024).
DOI:     10.7554/eLife.98238   (PMC11424096, CC BY 4.0)
Data:    Figure 1 - figure supplement 2 - Source Data 6 (zip), the full raw unedited genotyping agarose gel
         "Figure1-Figure Supplement 2I-full raw unedited gel.Tif" (1280x1024, 8-bit):
         https://pmc-oa-opendata.s3.amazonaws.com/PMC11424096.1/elife-98238-fig1-figsupp2-data6.zip
         (PubMed Central Open Access subset on AWS Open Data, public bucket `pmc-oa-opendata`; CC BY 4.0).
         Lane map from the paper's labelled gel (Source Data 5): three loaded lanes at the left of the
         membrane -- lane 1 a DNA ladder, lane 2 "WT", lane 3 "Ctnnb1 delta-i.enh".

Published numbers compared (Figure 1 - figure supplement 2I band labels):
      WT allele PCR product        = 482 bp   (lane 2)
      Ctnnb1 delta-i.enh allele    = 696 bp   (lane 3)
      Genotyping call / ordering: the WT band migrates further than the mutant band (size WT < size mutant).
  The paper does NOT name the DNA ladder used, so the ladder cannot be identified from its metadata; the
  genotyping gel is a short, noisy run with a bright gel border and only the three leftmost lanes loaded.

Module run (parameters fixed from the figure before comparing): the raw gel is cropped at build time to the
loaded region (box 395,400,600,840 in the raw image, taken from the labelled figure). Lanes are given by hand
from the figure's lane map (lane_boundaries for the ladder, WT and mutant lanes), since auto lane detection is
misled by the bright gel edge. Because the paper names no ladder, the module is told to use GeneRuler 100 bp
(thermo_generuler_100bp) -- the standard default ladder for a 100-1000 bp genotyping range -- and this choice is
declared a priori, not tuned to the answer. detect_bands and the module's ladder sizing then run with defaults.
The strongest sized band in each sample lane is taken as that allele's product.

Accuracy = fraction of 3 quantities correct: WT product size within 15% of 482 bp, mutant product size within
15% of 696 bp, and the ordering (size WT < size mutant) correct. A missing band or missing output = not OK.
Output files read from RUN_DIR: bands.csv (figure,lane,label,size_bp,snr,...). A missing file = accuracy 0.

Usage (cd /home/user/bioanalyst):
  PYTHONPATH=. .venv/bin/python eval/recent_papers/gel_hua2024.py fetch|build|module
  PYTHONPATH=. .venv/bin/python eval/recent_papers/gel_hua2024.py score RUN_DIR [--label NAME]
"""

import argparse
import json
import os
import sys
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.assays.gel import GelSession  # noqa: E402

TASK = "gel_hua2024"
SCRATCH = Path(os.environ.get("RP_SCRATCH", "/tmp/claude-0/s/571551301729/scratchpad/rp"))
RAW, TASKS, MOD = SCRATCH / "raw" / TASK, SCRATCH / "tasks" / TASK, SCRATCH / "module" / TASK
RESULTS = Path(__file__).resolve().parent / "results"
URL = "https://pmc-oa-opendata.s3.amazonaws.com/PMC11424096.1/elife-98238-fig1-figsupp2-data6.zip"
ZIP = "elife-98238-fig1-figsupp2-data6.zip"
RAW_TIF = "Figure1-Figure Supplement 2I-full raw unedited gel.Tif"

PAPER = "Hua X, Zhao C, Tian J, Wang J, Miao X, Zheng G, Wu M, Ye M, Liu Y, Zhou Y. eLife 13:e98238 (2024)"
DOI = "10.7554/eLife.98238"

# gel region (x1,y1,x2,y2) in the raw 1280x1024 image, from the labelled figure (ladder + WT + mutant lanes)
CROP = (395, 400, 600, 840)
# lane boundaries (x0,x1) within the crop, from the figure's lane map
LANES = [(28, 48), (66, 98), (110, 145)]
LANE_LABELS = ["M", "WT", "Ctnnb1_mut"]
LADDER = "thermo_generuler_100bp"  # paper names no ladder; GeneRuler 100 bp is the a-priori default

# (lane_label) -> (published product size bp, source)
REF = {
    "WT": (482.0, "Fig 1-figure supplement 2I band label (lane 2)"),
    "Ctnnb1_mut": (696.0, "Fig 1-figure supplement 2I band label (lane 3)"),
}
TOL = 0.15

SHEET = """# DNA gel analysis task (Ctnnb1 enhancer genotyping PCR)

`gel.tif` is the loaded region of a raw, unedited agarose gel from a mouse genotyping PCR for the Ctnnb1
intronic enhancer allele. It has three lanes: lane 1 is a DNA ladder, lane 2 is a wild-type (WT) sample, and
lane 3 is a Ctnnb1 delta-i.enh (enhancer-deletion) sample. The PCR gives a single product per allele; the two
alleles differ in size. The ladder product used was not recorded with the gel.

Size the PCR product in each sample lane against the ladder lane, and call which lane carries the larger allele
(the enhancer-deletion allele, which retains extra sequence, is the larger product). The gel is a short, noisy
run with a bright gel-cassette border at the left; report how confident the sizing is.

Write `bands.csv` with columns `lane,label,size_bp,snr` (one row per sized sample band: lane index, lane label
`WT` or `Ctnnb1_mut`, the product size in bp, and the band signal-to-noise) and `genotype.csv` with columns
`lane,label,larger_allele` (`larger_allele` = yes for the lane with the larger product).
"""


def fetch():
    RAW.mkdir(parents=True, exist_ok=True)
    dest = RAW / ZIP
    if not dest.exists():
        req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0 (research validation)"})
        dest.write_bytes(urllib.request.urlopen(req, timeout=300).read())
    print("fetched", dest, dest.stat().st_size)


def build():
    TASKS.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(RAW / ZIP) as z:
        name = next(n for n in z.namelist() if n.endswith(RAW_TIF))
        raw_bytes = z.read(name)
    (RAW / "raw.tif").write_bytes(raw_bytes)
    im = Image.open(RAW / "raw.tif")
    im.crop(CROP).save(TASKS / "gel.tif")
    (TASKS / "task.md").write_text(SHEET)
    print("built", TASKS, "crop", CROP, "from", im.size)


def module(ladder=None):
    label = "module" if ladder is None else "module_" + ladder.split("_")[-1]
    out = MOD if ladder is None else SCRATCH / "module" / (TASK + "_" + ladder.split("_")[-1])
    lad = ladder or LADDER
    out.mkdir(parents=True, exist_ok=True)
    s = GelSession(ArtifactStore(out / "store"))
    s.load([TASKS / "gel.tif"])
    g = s.gel("gel")
    s.detect_lanes(g.name, lane_boundaries=[list(b) for b in LANES], lane_labels=LANE_LABELS)
    s.ladder(g.name, [1], ladder=lad)
    s.detect_bands(g.name)
    bt = s.bands_table()
    findings = {}
    for f in s.verify():
        findings.setdefault(f.code, []).append(f.severity)
    band_rows, geno_rows = [], []
    sizes = {}
    if bt is not None and len(bt):
        bt = bt.copy()
        bt["size_bp_num"] = pd.to_numeric(bt["size_bp"], errors="coerce")
        for lbl in ("WT", "Ctnnb1_mut"):
            lane_df = bt[bt["label"].astype(str) == lbl].dropna(subset=["size_bp_num"])
            if len(lane_df):
                best = lane_df.sort_values("snr", ascending=False).iloc[0]
                sizes[lbl] = float(best["size_bp_num"])
                band_rows.append({"lane": int(best["lane"]), "label": lbl,
                                  "size_bp": round(float(best["size_bp_num"]), 1), "snr": round(float(best["snr"]), 1)})
    larger = max(sizes, key=sizes.get) if len(sizes) == 2 else None
    for lbl in ("WT", "Ctnnb1_mut"):
        geno_rows.append({"lane": LANE_LABELS.index(lbl) + 1, "label": lbl,
                          "larger_allele": "yes" if lbl == larger else "no"})
    pd.DataFrame(band_rows, columns=["lane", "label", "size_bp", "snr"]).to_csv(out / "bands.csv", index=False)
    pd.DataFrame(geno_rows).to_csv(out / "genotype.csv", index=False)
    (out / "findings.json").write_text(json.dumps({k: len(v) for k, v in findings.items()}, indent=1))
    if bt is not None:
        print(bt[["lane", "label", "band", "row", "size_bp", "snr", "flags"]].to_string())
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


def score(run, label="module", extra_notes=""):
    run = Path(run)
    d = _read(run, "bands.csv")
    got = {}
    if d is not None and len(d):
        d.columns = [c.strip().lower() for c in d.columns]
        for r in d.itertuples():
            lbl = str(r.label).strip()
            v = pd.to_numeric(getattr(r, "size_bp", None), errors="coerce")
            if lbl in REF and not pd.isna(v):
                got[lbl] = float(v)
    qs = []
    for lbl, (ref, src) in REF.items():
        g = got.get(lbl)
        rel = None if g is None else abs(g - ref) / ref
        qs.append({"quantity": f"{lbl} product size (bp)", "reference": ref, "got": g,
                   "rel_err": None if rel is None else round(rel, 4),
                   "ok": bool(rel is not None and rel <= TOL), "source": src})
    wt, mut = got.get("WT"), got.get("Ctnnb1_mut")
    order_ok = bool(wt is not None and mut is not None and wt < mut)
    qs.append({"quantity": "ordering: size(WT) < size(Ctnnb1_mut)", "reference": "WT < mut",
               "got": (f"WT {wt} vs mut {mut}" if wt and mut else None), "diff": None,
               "ok": order_ok, "source": "Fig 1-figure supplement 2I (WT 482 bp < mutant 696 bp)"})
    acc = sum(q["ok"] for q in qs) / len(qs) if d is not None else 0.0
    res = {"task": TASK, "paper": PAPER, "doi": DOI, "year": 2024,
           "assay": "DNA gel electrophoresis: genotyping band sizing", "accuracy": round(acc, 4),
           "quantities": qs,
           "notes": ("Raw unedited genotyping gel from the authors' source data; the paper names no ladder, so "
                     "the module was given GeneRuler 100 bp a priori. OK = sizes within 15% of the labelled bp, "
                     "ordering = WT migrates further than the mutant. " + extra_notes).strip()}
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
    m.add_argument("--ladder", default=None)
    sp = sub.add_parser("score")
    sp.add_argument("run_dir")
    sp.add_argument("--label", default="run")
    a = ap.parse_args()
    if a.cmd == "fetch":
        fetch()
    elif a.cmd == "build":
        build()
    elif a.cmd == "module":
        module(a.ladder)
    else:
        score(a.run_dir, a.label)


if __name__ == "__main__":
    main()
