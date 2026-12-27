"""Immunofluorescence / Cell Painting image analysis (benchanalyst/assays/ihc.py fluorescence path: segmentation and
counting, nuclear/cytoplasmic ratio = the translocation readout, per-cell colocalization) on a recent paper's raw
images, scored against the authors' own per-image CellProfiler measurements.

Paper    Chandrasekaran SN, Cimini BA, Goodale A, ... Carpenter AE, Singh S. "Three million images and morphological
         profiles of cells treated with matched chemical and genetic perturbations." Nature Methods 21, 1114-1121
         (2024). DOI 10.1038/s41592-024-02241-6. (CPJUMP1, cpg0000-jump-pilot.)
Data     Cell Painting Gallery, public S3 bucket cellpainting-gallery (CC0 1.0):
         cpg0000-jump-pilot/source_4/images/2020_11_04_CPJUMP1/images/BR00116991__2020-11-05T19_51_35-Measurement1/
         Images/rXXcYYf01p01-chNsk1fk1fl1.tiff (PerkinElmer Opera Phenix, 20x water NA 1.0, binning 2, 1080 x 1080 px,
         0.598 um/px, 16-bit; U2OS, compound plate). Channels: ch1 Mito (MitoTracker), ch2 AGP (phalloidin + WGA),
         ch3 RNA (SYTO 14), ch4 ER (concanavalin A), ch5 DNA (Hoechst 33342); ch6-8 brightfield (not used).
         Reference: the authors' CellProfiler outputs for the same sites,
         cpg0000-jump-pilot/source_4/workspace/analysis/2020_11_04_CPJUMP1/BR00116991/analysis/BR00116991-<well>-1/
         {Image,Nuclei,Cytoplasm,Cells}.csv.
Subset   Site 1 of 16 wells on a fixed grid (rows B, D, F, H x columns 3, 9, 15, 21 = 4 x 4, chosen before looking at
         any image or measurement), the five fluorescence channels: 80 TIFFs, ~190 MB.

What is compared per image (16 images), the authors' CellProfiler value -> the analysis value:
  (a) nuclei count: Image.csv Count_Nuclei;
  (b) nuclear/cytoplasmic RNA ratio: median over cells of Nuclei_Intensity_MeanIntensity_RNA /
      Cytoplasm_Intensity_MeanIntensity_RNA (cells joined on the parent nucleus);
  (c) per-cell Pearson r of ER vs Mito: median over cells of Cells_Correlation_Correlation_ER_Mito.
Accuracy = mean of three parts, each clipped to [0, 1]:
  1 - median |relative error| of (a);  1 - median |relative error| of (b);  1 - median |difference| of (c).
Spearman rho across the 16 images is reported for each, not scored.

Parameters, fixed before the module run (module defaults were set on synthetic data and on BBBC013):
  load: channel_pattern for the Phenix names, channel names Mito, AGP, RNA, ER, DNA (ch1..ch5), pixel size 0.598 um,
  modality fluorescence, flatfield 'auto' (default); qc(); segment(channel='DNA') with defaults (skimage, diameter
  estimated); translocation('RNA') with defaults (nucleus shrunk 1 px, 1 px gap, ring 0.5 x median diameter, no
  background subtraction), per image the median ratio; colocalization('ER', 'Mito', per_cell=True) with the
  defaults (Costes threshold, region auto, median background subtracted), per image the median per-cell Pearson.

Usage:  .venv/bin/python eval/recent_papers/if_jump_cpjump1_2024.py fetch|build|module|score RUN_DIR [--label NAME]
"""

import json
import os
import shutil
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

TASK = "if_jump_cpjump1_2024"
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SCR = Path(os.environ.get("RP_SCRATCH", "/tmp/claude-0/s/571551301729/scratchpad/rp"))
RAW, TASKD, MODD = SCR / "raw" / TASK, SCR / "tasks" / TASK, SCR / "module" / TASK
B = "https://cellpainting-gallery.s3.amazonaws.com/cpg0000-jump-pilot/source_4/"
IMG = B + "images/2020_11_04_CPJUMP1/images/BR00116991__2020-11-05T19_51_35-Measurement1/Images/"
ANA = B + "workspace/analysis/2020_11_04_CPJUMP1/BR00116991/analysis/BR00116991-{well}-1/"
ROWS, COLS = "BDFH", (3, 9, 15, 21)
WELLS = [f"{r}{c:02d}" for r in ROWS for c in COLS]
CH = {1: "Mito", 2: "AGP", 3: "RNA", 4: "ER", 5: "DNA"}
PX_UM = 0.5979760809567617
PATTERN = r"^(?P<image>r\d\dc\d\df\d\dp\d\d)-(?P<channel>ch\d)sk1fk1fl1$"
PAPER = ("Chandrasekaran SN et al. Three million images and morphological profiles of cells treated with matched "
         "chemical and genetic perturbations. Nature Methods 21, 1114-1121 (2024)")
DOI = "10.1038/s41592-024-02241-6"

SHEET = f"""# Fluorescence image analysis task (Cell Painting, U2OS cells)

U2OS cells in a 384-well plate, fixed and stained with the Cell Painting dyes, imaged on a PerkinElmer Opera Phenix
(20x water objective, NA 1.0, camera binning 2: 1080 x 1080 px, 0.598 um per pixel, 16-bit). One field (site) from
each of 16 wells. Files are the instrument export, `rRRcCCf01p01-chNsk1fk1fl1.tiff` (RR = plate row number, CC =
column number, f01 = field 1, chN = channel):
- ch1: Mito (MitoTracker Deep Red)
- ch2: AGP (phalloidin, actin, and wheat germ agglutinin, Golgi / plasma membrane)
- ch3: RNA (SYTO 14: nucleoli and cytoplasmic RNA)
- ch4: ER (concanavalin A)
- ch5: DNA (Hoechst 33342)

For every image: count the nuclei; measure, per cell, the ratio of the mean RNA-stain intensity in the nucleus to the
mean RNA-stain intensity in the cytoplasm (a nuclear/cytoplasmic distribution readout); and measure, per cell, the
Pearson correlation between the ER and the Mito stains (colocalization). Summarise each per-cell readout per image
by the median over cells.

Write `images.csv` with columns `image,nuclei,rna_nuc_cyto_ratio_median,er_mito_pearson_median` (one row per field;
image = the file name stem without the channel part, e.g. `r02c03f01p01`), and explain your segmentation, how the
cytoplasm was defined, and any image-quality problems.
"""


def _get(url, dest):
    dest = Path(dest)
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    for k in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "rp-eval"}), timeout=300) as r:
                data = r.read()
            dest.write_bytes(data)
            return dest
        except Exception:
            if k == 4:
                raise
            time.sleep(3 + 3 * k)


def _read(run, name):
    p = Path(run) / name
    if not p.exists():
        cand = [q for q in Path(run).glob("*.csv") if q.stem.lower() == Path(name).stem.lower()]
        if not cand:
            return None
        p = cand[0]
    try:
        return pd.read_csv(p)
    except Exception:
        return None


def _col(df, *names):
    low = {c.lower().strip(): c for c in df.columns}
    for n in names:
        if n in low:
            return low[n]
    return None


def _img_name(well):
    return f"r{ord(well[0]) - 64:02d}c{int(well[1:]):02d}f01p01"


def fetch():
    for w in WELLS:
        n = _img_name(w)
        for c in CH:
            _get(IMG + f"{n}-ch{c}sk1fk1fl1.tiff", RAW / "images" / f"{n}-ch{c}sk1fk1fl1.tiff")
        for t in ("Image", "Nuclei", "Cytoplasm", "Cells"):
            _get(ANA.format(well=w) + f"{t}.csv", RAW / "cellprofiler" / w / f"{t}.csv")
        print("fetched", w, n, flush=True)
    ref = reference()
    ref.to_csv(RAW / "reference_per_image.csv", index=False)
    print(ref.round(3).to_string())


def reference():
    """the authors' per-image values from their CellProfiler tables (reads only the needed columns)"""
    rows = []
    for w in WELLS:
        d = RAW / "cellprofiler" / w
        im = pd.read_csv(d / "Image.csv", usecols=["Count_Nuclei", "Count_Cells", "ImageNumber"])
        nu = pd.read_csv(d / "Nuclei.csv", usecols=["ObjectNumber", "Intensity_MeanIntensity_RNA"])
        cy = pd.read_csv(d / "Cytoplasm.csv", usecols=lambda c: c in ("ObjectNumber", "Parent_Nuclei", "Parent_Cells",
                                                                      "Intensity_MeanIntensity_RNA"))
        ce = pd.read_csv(d / "Cells.csv", usecols=["ObjectNumber", "Correlation_Correlation_ER_Mito"])
        key = "Parent_Nuclei" if "Parent_Nuclei" in cy.columns else "ObjectNumber"
        j = nu.merge(cy, left_on="ObjectNumber", right_on=key, suffixes=("_nuc", "_cyto"))
        ratio = j["Intensity_MeanIntensity_RNA_nuc"] / j["Intensity_MeanIntensity_RNA_cyto"]
        rows.append({"image": _img_name(w), "well": w, "nuclei": int(im.Count_Nuclei.iloc[0]),
                     "cells": int(im.Count_Cells.iloc[0]),
                     "rna_nuc_cyto_ratio_median": float(ratio[np.isfinite(ratio)].median()),
                     "er_mito_pearson_median": float(ce.Correlation_Correlation_ER_Mito.median())})
    return pd.DataFrame(rows)


def build():
    TASKD.mkdir(parents=True, exist_ok=True)
    for p in sorted((RAW / "images").glob("*.tiff")):
        dst = TASKD / p.name
        if not dst.exists():
            try:
                os.link(p, dst)
            except OSError:
                shutil.copy2(p, dst)
    (TASKD / "task.md").write_text(SHEET)
    print("task written:", TASKD, len(list(TASKD.glob('*.tiff'))), "tiffs")


def _imagecodecs_on_path():
    """The Phenix TIFFs are LZW-compressed: tifffile needs imagecodecs, which BioAnalyst does not depend on (the ihc
    extra is scikit-image + tifffile). Without it ihc load refuses every file. For the module run it is put on
    sys.path from $RP_SCRATCH/pylib (installed there with uv if missing) BEFORE tifffile is imported."""
    try:
        import imagecodecs  # noqa: F401
        return "installed"
    except ImportError:
        pass
    pylib = SCR / "pylib"
    if not (pylib / "imagecodecs").exists():
        import subprocess
        subprocess.run(["uv", "pip", "install", "--python", sys.executable, "--target", str(pylib), "--no-deps",
                        "imagecodecs"], check=True)
    sys.path.insert(0, str(pylib))
    import imagecodecs  # noqa: F401
    return f"from {pylib}"


def module():
    codecs = _imagecodecs_on_path()
    sys.path.insert(0, str(ROOT))
    from benchanalyst.artifacts import ArtifactStore
    from benchanalyst.assays import ihc
    shutil.rmtree(MODD, ignore_errors=True)
    MODD.mkdir(parents=True)
    t0 = time.time()
    files = sorted(TASKD.glob("*.tiff"))
    s = ihc.IhcSession(ArtifactStore(MODD / "_run"))
    s.figures = False
    s.load(files, channel_names=[CH[k] for k in sorted(CH)], modality="fluorescence", channel_pattern=PATTERN,
           pixel_size_um=PX_UM)
    s.qc()
    seg = s.segment(channel="DNA")
    tl = s.translocation("RNA")
    co = s.colocalization("ER", "Mito", per_cell=True)
    cnt = {r["image"]: r["count"] for r in seg["images"]}
    rat = {r["image"]: r["ratio_median"] for r in tl["images"]}
    pc = {}
    for r in co["images"]:
        pcell = r.get("per_cell") or {}
        pc[r["image"]] = pcell.get("pearson_median")
    rows = [{"image": n, "nuclei": cnt.get(n), "rna_nuc_cyto_ratio_median": rat.get(n),
             "er_mito_pearson_median": pc.get(n)} for n in sorted(cnt)]
    pd.DataFrame(rows).to_csv(MODD / "images.csv", index=False)
    find = [{"code": f.code, "severity": f.severity, "message": f.message[:300]} for f in s.verify()]
    codes = {}
    for f in find:
        codes[f["code"]] = codes.get(f["code"], 0) + 1
    meta = {"seconds": round(time.time() - t0, 1), "imagecodecs": codecs, "flatfield": {k: (s.flatfield_res.get("all") or {}).get(k)
                                                                 for k in ("applied", "why")},
            "finding_counts": codes, "findings": find[:40], "coloc_example": co["images"][0]}
    (MODD / "module_meta.json").write_text(json.dumps(meta, indent=1, default=str))
    print("module", meta["seconds"], "s; flatfield", meta["flatfield"], "; findings", codes)
    score(MODD, "module")


def score(run, label="run"):
    from scipy.stats import spearmanr
    run = Path(run)
    ref = pd.read_csv(RAW / "reference_per_image.csv") if (RAW / "reference_per_image.csv").exists() else reference()
    d = _read(run, "images.csv")
    q, notes, parts = [], [], []
    specs = [("nuclei", ("nuclei", "nuclei_count", "count", "n_nuclei"), "rel", "Image.csv Count_Nuclei"),
             ("rna_nuc_cyto_ratio_median", ("rna_nuc_cyto_ratio_median", "nuc_cyto_ratio_median", "ratio_median"),
              "rel", "median over cells of Nuclei_/Cytoplasm_Intensity_MeanIntensity_RNA"),
             ("er_mito_pearson_median", ("er_mito_pearson_median", "pearson_median", "er_mito_pearson"), "diff",
              "median over cells of Cells_Correlation_Correlation_ER_Mito")]
    if d is None:
        notes.append("images.csv missing: accuracy 0")
    for key, alias, kind, src in specs:
        src = f"authors' CellProfiler tables (cpg0000 workspace/analysis, BR00116991 site 1 of 16 wells): {src}"
        got = None
        if d is not None:
            ic, vc = _col(d, "image", "field", "site", "file"), _col(d, *alias)
            if ic and vc:
                dd = d[[ic, vc]].copy()
                dd[ic] = dd[ic].astype(str).str.replace(r"-ch\d.*$", "", regex=True).str.strip()
                got = dict(zip(dd[ic], pd.to_numeric(dd[vc], errors="coerce")))
        errs, pairs = [], []
        for _, r in ref.iterrows():
            g = got.get(r["image"]) if got else None
            rv = float(r[key])
            if g is None or not np.isfinite(g):
                errs.append(np.inf if kind == "rel" else 2.0)
                continue
            pairs.append((rv, float(g)))
            errs.append(abs(g - rv) / abs(rv) if kind == "rel" else abs(g - rv))
        med = float(np.median(errs))
        part = float(np.clip(1 - med, 0, 1)) if np.isfinite(med) else 0.0
        parts.append(part)
        rho = float(spearmanr(*zip(*pairs)).correlation) if len(pairs) >= 3 else None
        item = {"quantity": f"{key} (16 images)", "reference": round(float(ref[key].median()), 4),
                "got": round(float(np.median([p[1] for p in pairs])), 4) if pairs else None,
                "ok": med <= (0.1 if kind == "rel" else 0.1), "source": src,
                "spearman_rho_across_images": None if rho is None else round(rho, 3), "n_images_scored": len(pairs)}
        item["rel_err" if kind == "rel" else "diff"] = round(med, 4) if np.isfinite(med) else None
        item["note"] = ("reference/got = median over images; rel_err = median over images of |rel. error|" if kind == "rel"
                        else "reference/got = median over images; diff = median over images of |difference|")
        q.append(item)
        if got:
            for _, r in ref.iterrows():
                g = got.get(r["image"])
                q.append({"quantity": f"{key} {r['image']}", "reference": round(float(r[key]), 4),
                          "got": None if g is None or not np.isfinite(g) else round(float(g), 4),
                          ("rel_err" if kind == "rel" else "diff"):
                              None if g is None or not np.isfinite(g) else
                              round((g - r[key]) / r[key] if kind == "rel" else g - r[key], 4),
                          "ok": g is not None and np.isfinite(g) and (abs(g - r[key]) / abs(r[key]) <= 0.1 if kind == "rel"
                                                                     else abs(g - r[key]) <= 0.1), "source": src})
    acc = float(np.mean(parts)) if d is not None else 0.0
    res = {"task": TASK, "paper": PAPER, "doi": DOI, "year": 2024, "assay": "immunofluorescence (counting, "
           "nuclear/cytoplasmic ratio, colocalization)", "label": label, "accuracy": round(acc, 4),
           "accuracy_formula": "mean of [1 - median|rel err| nuclei count, 1 - median|rel err| RNA nuc/cyto ratio, "
                               "1 - median|diff| per-cell ER-Mito Pearson], each clipped to [0, 1]",
           "accuracy_parts": [round(p, 4) for p in parts], "quantities": q, "notes": notes}
    outd = HERE / "results"
    outd.mkdir(exist_ok=True)
    (outd / f"{TASK}_{label}.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps({k: res[k] for k in ("task", "accuracy", "accuracy_parts")}, indent=1))
    for x in q[:: 1]:
        if "(16 images)" in x["quantity"]:
            print(x)
    return res


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        raise SystemExit(__doc__)
    if a[0] == "fetch":
        fetch()
    elif a[0] == "build":
        build()
    elif a[0] == "module":
        module()
    elif a[0] == "score":
        lab = a[a.index("--label") + 1] if "--label" in a else "run"
        score(a[1], lab)
    else:
        raise SystemExit(__doc__)
