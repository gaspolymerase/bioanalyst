"""HELD-OUT fluorescence image task: acidic vesicles in live Huh-7 cells after bafilomycin A1 or chloroquine
(acridine orange live-cell imaging, Mol Biol Cell 2025).

Paper:  Garcia-Fossa F, Moraes-Lacerda T, Rodrigues-da-Silva M, Diaz-Rohrer B, Singh S, Carpenter AE, Cimini BA,
        de Jesus MB. "Live-cell painting: Image-based profiling in live cells using acridine orange." Mol Biol Cell
        2025;36(7):mr7 (PMC12260182, CC BY). DOI 10.1091/mbc.E24-07-0308.
Data:   Cell Painting Gallery, public S3 bucket cellpainting-gallery (CC0 1.0), dataset cpg0039:
        cpg0039-garcia-fossa-livecellpainting/unicamp/images/2022_03_24_Acidification_AO/images/220408_131035_Plate_1/
        <well>_<nn>_<c>_<site>_<filter>_001.tif (BioTek Cytation 5, 20x NA 0.45, 1224 x 904 px, 0.3219 um/px,
        16-bit). Filters: DAPI (nuclei), GFP (AO green: cytoplasm and nucleoli), Propidium Iodide (AO red: acidic
        vesicles). Plate map (workspace/metadata/platemaps/2022_03_24_Acidification_AO/platemap/platemap_131035.txt):
        AO-stained wells B-D (0.5 h) and E-G (4 h) x columns 2 non-treated, 3 bafilomycin A1 1.5 uM, 4 chloroquine
        50 uM; three wells per condition and time.
        Reference: the authors' CellProfiler output for the same plate,
        workspace/backend/2022_03_24_Acidification_AO/220408_131035_Plate_1/220408_131035_Plate_1.sqlite, table Cells,
        column Cells_Children_Vesicles_Count (acidic vesicles per cell, AO-red objects 2-15 px).
Subset: sites 1-4 of each of the 18 wells (fixed before looking at any image), three filters: 216 TIFFs, ~480 MB.
        The task gets them renamed <well>_s<site>_<DAPI|AOgreen|AOred>.tif with a well map; the sqlite stays here.
Paper statements: Results, "Chloroquine shows a similar pattern of vesicle distribution compared with untreated
        cells, while bafilomycin A1 shows a distinct distribution that persists throughout 4 h of treatment" and
        bafilomycin reduced the number of acidic vesicles.

Compared:
  A. 4 fold changes of acidic vesicles per cell, drug / non-treated at the same time (bafilomycin and chloroquine,
     0.5 h and 4 h): condition mean of the well means over the mean of the non-treated wells. Reference = the same
     from the authors' Cells table (cells of sites 1-4). ok when |got - reference| <= 0.25 (absolute, on the fold
     change: vesicle calls depend on the detector, so only the size of the effect is compared).
  B. 4 statements from vesicle_tests.csv: bafilomycin lower than non-treated with p < 0.05 at 0.5 h and at 4 h;
     chloroquine not different from non-treated (p >= 0.05) at 0.5 h and at 4 h. A row without a p-value is not ok.
Accuracy = 0.5 x (fraction of A ok) + 0.5 x (fraction of B ok). Missing files score their part 0.
The authors' cell counts are not compared: their pipeline keeps only part of the cells (about 15 per site, against
about 40 nuclei on the DAPI image).

Module run (parameters fixed before the run): IhcSession load (channel pattern, channels DAPI, AOgreen, AOred,
0.3219 um/px, fluorescence, flatfield default); segment(channel='DAPI') with defaults; cell_intensities() (cells =
nuclei expanded, default ring); count_objects('AOred', method='log', diameter_um=1.0, within='cells'); per image the
mean vesicles per cell, per well the mean over its four images. Tests: stats.compare two_group (wells as replicates,
3 vs 3) per drug and time.

    PYTHONPATH=. .venv/bin/python eval/heldout/if_lcp_acidification_2025.py fetch|build|module|score RUN_DIR [--label L]
"""

import argparse
import json
import re
import shutil
import sqlite3
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ROOT, cols, dirs, num, read_out, save  # noqa: E402

TASK = "if_lcp_acidification_2025"
RAW, TASKD, MODD = dirs(TASK)
PAPER = ("Garcia-Fossa F et al. Live-cell painting: Image-based profiling in live cells using acridine orange. "
         "Mol Biol Cell 2025;36(7):mr7")
DOI = "10.1091/mbc.E24-07-0308"
BUCKET = "https://cellpainting-gallery.s3.amazonaws.com"
BASE = "cpg0039-garcia-fossa-livecellpainting/unicamp"
PLATE = "220408_131035_Plate_1"
IMG_PREFIX = f"{BASE}/images/2022_03_24_Acidification_AO/images/{PLATE}/"
SQLITE = f"{BASE}/workspace/backend/2022_03_24_Acidification_AO/{PLATE}/{PLATE}.sqlite"
PLATEMAP = f"{BASE}/workspace/metadata/platemaps/2022_03_24_Acidification_AO/platemap/platemap_131035.txt"
SITES = (1, 2, 3, 4)
FILTERS = {"DAPI": "DAPI", "GFP": "AOgreen", "Propidium Iodide": "AOred"}
COMPOUNDS = {2: "non-treated", 3: "bafilomycin A1", 4: "chloroquine"}
TIMES = {"B": 0.5, "C": 0.5, "D": 0.5, "E": 4.0, "F": 4.0, "G": 4.0}
WELLS = [f"{r}{c}" for r in "BCDEFG" for c in (2, 3, 4)]
PX_UM = 0.321895
TOL = 0.25
SRC_TAB = (f"authors' CellProfiler output (cpg0039 workspace/backend/{PLATE}.sqlite, Cells_Children_Vesicles_Count, "
           "cells of sites 1-4)")
SRC_TXT = "Mol Biol Cell 2025;36(7):mr7, Results (bafilomycin A1 vs chloroquine vesicle pattern, Figure 2)"

SHEET = """# Fluorescence image analysis task: acidic vesicles in live cells after lysosome-targeting drugs

Live Huh-7 hepatoma cells in a 96-well plate were treated with bafilomycin A1 (1.5 uM, a V-ATPase inhibitor),
chloroquine (50 uM, a lysosomotropic weak base) or left untreated, for 0.5 h or 4 h, then stained with acridine
orange (AO) and imaged live on a widefield plate imager (20x objective, NA 0.45, 0.3219 um per pixel). AO fluoresces
green in the cytoplasm and nucleus and red where it accumulates in acidic compartments (lysosomes, autophagic
vesicles). Three wells per treatment and time; four fields (sites) per well.

Files (16-bit TIFF, 1224 x 904):
- `<well>_s<site>_DAPI.tif`: DAPI filter (nuclei);
- `<well>_s<site>_AOgreen.tif`: AO green;
- `<well>_s<site>_AOred.tif`: AO red (acidic vesicles);
- `wells.csv`: `well,compound,time_h`.

Question: how does each drug change the number of acidic vesicles per cell, at 0.5 h and at 4 h?

Write:
- `vesicle_wells.csv` with columns `well,compound,time_h,cells,vesicles_per_cell` (one row per well; cells = cells
  analysed over the four fields, vesicles_per_cell = mean acidic vesicles per cell);
- `vesicle_tests.csv` with columns `compound,time_h,fold_change,p_value,test` (one row per drug and time: the mean
  vesicles per cell of the drug wells divided by that of the non-treated wells at the same time, and the p-value of
  drug vs non-treated with wells as replicates).
Say how you found cells and vesicles, and what you did about uneven illumination and out-of-focus fields.
"""


def _get(key, dest):
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    url = f"{BUCKET}/{urllib.parse.quote(key)}"
    data = urllib.request.urlopen(url, timeout=300).read()
    dest.write_bytes(data)
    return dest


def _list(prefix):
    keys, token = [], None
    while True:
        q = {"list-type": "2", "prefix": prefix}
        if token:
            q["continuation-token"] = token
        x = urllib.request.urlopen(f"{BUCKET}/?{urllib.parse.urlencode(q)}", timeout=60).read().decode()
        keys += re.findall(r"<Key>([^<]*)</Key>", x)
        m = re.search(r"<NextContinuationToken>([^<]*)</NextContinuationToken>", x)
        if not m:
            return keys
        token = m.group(1)


def _images():
    """{(well, site, channel): key} for the subset."""
    out = {}
    for k in _list(IMG_PREFIX):
        m = re.match(r"^([B-G]\d+)_\d+_\d_(\d+)_(DAPI|GFP|Propidium Iodide)_001\.tif$", k.rsplit("/", 1)[1])
        if m and m.group(1) in WELLS and int(m.group(2)) in SITES:
            out[(m.group(1), int(m.group(2)), FILTERS[m.group(3)])] = k
    return out


def fetch():
    (RAW / "images").mkdir(parents=True, exist_ok=True)
    _get(SQLITE, RAW / "backend.sqlite")
    _get(PLATEMAP, RAW / "platemap_131035.txt")
    imgs = _images()
    assert len(imgs) == len(WELLS) * len(SITES) * 3, len(imgs)
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda kv: _get(kv[1], RAW / "images" / f"{kv[0][0]}_s{kv[0][1]}_{kv[0][2]}.tif"), imgs.items()))
    (RAW / "source.json").write_text(json.dumps({"bucket": BUCKET, "images": sorted(imgs.values()),
                                                 "sqlite": SQLITE, "license": "CC0 1.0"}, indent=1))
    print("fetched", len(imgs), "images to", RAW)


def well_map():
    pm = pd.read_csv(RAW / "platemap_131035.txt", sep="\t")
    pm = pm[pm.Dye == "AO"].set_index("well_position")
    rows = []
    for w in WELLS:
        c = COMPOUNDS[int(w[1:])]
        assert pm.loc[w, "Compound"].lower().startswith(c.split()[0][:5]) and float(pm.loc[w, "Time_hr"]) == TIMES[w[0]], w
        rows.append({"well": w, "compound": c, "time_h": TIMES[w[0]]})
    return pd.DataFrame(rows)


def build():
    if TASKD.exists():
        shutil.rmtree(TASKD)
    TASKD.mkdir(parents=True)
    for p in sorted((RAW / "images").glob("*.tif")):
        shutil.copy(p, TASKD / p.name)
    well_map().to_csv(TASKD / "wells.csv", index=False)
    (TASKD / "task.md").write_text(SHEET)
    print("build:", TASKD, len(list(TASKD.glob("*.tif"))), "tif")


def reference():
    """DataFrame(well, compound, time_h, cells, vesicles_per_cell) from the authors' Cells table, sites 1-4."""
    con = sqlite3.connect(RAW / "backend.sqlite")
    q = ("select i.Metadata_Well as well, count(*) as cells, avg(c.Cells_Children_Vesicles_Count) as vesicles_per_cell "
         "from Cells c join Image i on c.ImageNumber = i.ImageNumber "
         f"where cast(i.Metadata_Site as integer) in ({','.join(map(str, SITES))}) group by i.Metadata_Well")
    d = pd.read_sql_query(q, con)
    return well_map().merge(d, on="well", how="left")


def fold_changes(d):
    """{(compound, time): fold change vs non-treated} from per-well vesicles_per_cell."""
    out = {}
    for t in (0.5, 4.0):
        nt = d[(d.compound == "non-treated") & (d.time_h == t)].vesicles_per_cell.mean()
        for c in ("bafilomycin A1", "chloroquine"):
            v = d[(d.compound == c) & (d.time_h == t)].vesicles_per_cell.mean()
            out[(c, t)] = float(v / nt) if nt and np.isfinite(nt) and np.isfinite(v) else None
    return out


def module():
    sys.path.insert(0, str(ROOT))
    from benchanalyst import stats
    from benchanalyst.artifacts import ArtifactStore
    from benchanalyst.assays import ihc
    if MODD.exists():
        shutil.rmtree(MODD)
    MODD.mkdir(parents=True)
    files = sorted(TASKD.glob("*.tif"))
    s = ihc.IhcSession(ArtifactStore(MODD / "_run"))
    s.figures = False
    s.load(files, channel_names=["DAPI", "AOgreen", "AOred"], modality="fluorescence", pixel_size_um=PX_UM,
           channel_pattern=r"^(?P<image>[B-G]\d+_s\d+)_(?P<channel>DAPI|AOgreen|AOred)$")
    s.qc()
    seg = s.segment(channel="DAPI")
    s.cell_intensities()
    cnt = s.count_objects("AOred", method="log", diameter_um=1.0, within="cells")
    per_img = {}
    for r in cnt["images"]:
        pc = r.get("per_cell") or {}
        per_img[r["image"]] = (pc.get("cells"), pc.get("mean"))
    wm = pd.read_csv(TASKD / "wells.csv")
    rows = []
    for _, w in wm.iterrows():
        v = [per_img[k] for k in per_img if k.split("_s")[0] == w.well]
        cells = sum(int(x[0] or 0) for x in v)
        means = [x[1] for x in v if x[1] is not None]
        rows.append({"well": w.well, "compound": w.compound, "time_h": w.time_h, "cells": cells,
                     "vesicles_per_cell": float(np.mean(means)) if means else None})
    W = pd.DataFrame(rows)
    W.to_csv(MODD / "vesicle_wells.csv", index=False)
    fc = fold_changes(W)
    tests = []
    for (c, t), f in fc.items():
        sub = W[(W.time_h == t) & W.compound.isin(["non-treated", c])].dropna(subset=["vesicles_per_cell"])
        res, _ = stats.compare(dict(zip(sub.well, sub.vesicles_per_cell)), dict(zip(sub.well, sub.compound)),
                               design="two_group", order=["non-treated", c])
        tests.append({"compound": c, "time_h": t, "fold_change": f, "p_value": res.get("p"), "test": res.get("test")})
    pd.DataFrame(tests).to_csv(MODD / "vesicle_tests.csv", index=False)
    meta = {"nuclei_per_image_median": float(np.median([r["count"] for r in seg["images"]])),
            "findings": sorted({f.code for f in s.verify()})}
    (MODD / "module_meta.json").write_text(json.dumps(meta, indent=1, default=str))
    print(W.to_string())
    print(pd.DataFrame(tests).to_string())
    print(json.dumps(meta))
    return score(MODD, "module")


def _compound(x):
    s = str(x).lower()
    if "baf" in s:
        return "bafilomycin A1"
    if "chloro" in s or s.strip() == "cq":
        return "chloroquine"
    return None


def score(run, label="run"):
    from scipy.stats import ttest_ind
    run = Path(run)
    ref = reference()
    rfc = fold_changes(ref)
    T = read_out(run, "vesicle_tests.csv")
    got = {}
    if T is not None:
        c = cols(T)
        for _, r in T.iterrows():
            cp, t = _compound(r.get(c.get("compound"), "")), num(r.get(c.get("time_h")))
            if cp and t is not None:
                got[(cp, 0.5 if t < 2 else 4.0)] = (num(r.get(c.get("fold_change"))),
                                                     num(r.get(c.get("p_value") or c.get("p"))))
    qa, qb = [], []
    for (cp, t), rv in rfc.items():
        g = got.get((cp, t), (None, None))[0]
        qa.append({"quantity": f"{cp} {t} h: acidic vesicles per cell / non-treated", "reference": round(rv, 4),
                   "got": None if g is None else round(g, 4), "ok": bool(g is not None and abs(g - rv) <= TOL),
                   "source": SRC_TAB})
    for (cp, t) in rfc:
        a = ref[(ref.compound == cp) & (ref.time_h == t)].vesicles_per_cell
        b = ref[(ref.compound == "non-treated") & (ref.time_h == t)].vesicles_per_cell
        rp = float(ttest_ind(a, b, equal_var=False).pvalue)
        f, p = got.get((cp, t), (None, None))
        if cp == "bafilomycin A1":
            want = "lower than non-treated, p < 0.05"
            ok = f is not None and p is not None and f < 1 and p < 0.05
        else:
            want = "not different from non-treated (p >= 0.05)"
            ok = p is not None and p >= 0.05
        qb.append({"quantity": f"{cp} vs non-treated, {t} h", "reference": want, "got": {"fold_change": f, "p": p},
                   "ok": bool(ok), "source": SRC_TXT, "authors_data_welch_p": round(rp, 5)})
    fa = sum(q["ok"] for q in qa) / len(qa)
    fb = sum(q["ok"] for q in qb) / len(qb)
    return save(TASK, label, {"task": TASK, "paper": PAPER, "doi": DOI, "year": 2025,
                              "assay": "fluorescence imaging (live acridine orange, puncta per cell)", "label": label,
                              "accuracy": round(0.5 * fa + 0.5 * fb, 4), "fold_change_fraction_ok": round(fa, 4),
                              "claims_fraction_ok": round(fb, 4), "quantities": qb + qa,
                              "notes": "Fold-change references from the authors' CellProfiler Cells table (same plate, "
                                       "sites 1-4); statements from the Results text."})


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
