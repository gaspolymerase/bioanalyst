"""Immunofluorescence (per-cell, two-channel) on BBBC013: FKHR-GFP nuclear translocation, Z' vs published.

Source: Broad Bioimage Benchmark Collection BBBC013v1 (Ljosa et al., Nat Methods 2012), images by
Ilya Ravkin (Vitra Bioscience), CC BY 3.0, https://bbbc.broadinstitute.org/BBBC013 . U2OS cells
expressing FKHR-EGFP (Channel1) with DRAQ nuclear stain (Channel2), IN Cell Analyzer 3000, 640 x 640
8-bit BMP, one field per well of a 96-well plate. Rows A-D: wortmannin 0.98-250 nM (columns 3-11),
column 1 = no drug (negative), column 12 = 150 nM wortmannin (positive). Rows E-H: LY294002
0.31-80 uM, controls swapped (column 1 = positive, column 12 = negative), as in the Logan & Carpenter
metadata file BBBC013_reproduce_logan.zip (Bioimage_CP2_Dose_WellMetadata_LY294002_Corrected_EFGH01_
Controls.csv). Inhibiting PI3K moves FKHR from the cytoplasm into the nucleus.

Published (BBBC013 page): Z'-factor both drugs 0.91 (Carpenter et al., Genome Biol 2006, CellProfiler);
Z' wortmannin 0.94 and LY294002 0.90 (Logan & Carpenter, J Biomol Screen 2010).

Conversion: none for the images (the module reads the BMPs; per-channel files are paired by the
pattern Channel<k>-<index>-<row>-<col>). The per-well readouts the module produces are written as a
96-well long table and fed to the plate-reader module for Z' and the dose-response fit.

Readouts (both from the module's per-cell table; parameters fixed before comparing):
  pct_nuclear_pos  % of cells whose mean nuclear FKHR-GFP is above one threshold for the whole batch
                   (ihc positive_combinations, compartment nucleus, threshold auto_batch);
  nuc_ring_ratio   mean over cells of nuclear / perinuclear-ring FKHR-GFP mean intensity (the module's
                   nucleus and ring means; the ratio is the translocation measure CellProfiler used).

Usage: PYTHONPATH=. python eval/public_validation/if_bbbc013.py
"""

import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import assay_dir, converted_dir, fetch, findings_list, save, task_sheet  # noqa: E402

from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.assays import ihc, platereader as pr  # noqa: E402

URL = "https://data.broadinstitute.org/bbbc/BBBC013/"
W_DOSES = [0.98, 1.95, 3.91, 7.81, 15.63, 31.25, 62.5, 125, 250]          # nM, columns 3-11
LY_DOSES = [0.31, 0.63, 1.25, 2.50, 5.00, 10.00, 20.00, 40.00, 80.00]     # uM
PUBLISHED = {"both": 0.91, "wortmannin": 0.94, "LY294002": 0.90}


def plate_files(readout, values, out):
    """values: {well: number}. Writes one reads table and three plate maps (wortmannin, LY, both)."""
    pd.DataFrame({"well": list(values), readout: list(values.values())}).to_csv(out / f"bbbc013_{readout}.csv",
                                                                              index=False)
    maps = {}
    for half, rows in (("wortmannin", "ABCD"), ("LY294002", "EFGH"), ("both", "ABCDEFGH")):
        recs = []
        for r in rows:
            w_half = r in "ABCD"
            neg, pos = (1, 12) if w_half else (12, 1)
            recs.append({"well": f"{r}{neg}", "role": "vehicle", "name": "no drug", "conc": ""})
            recs.append({"well": f"{r}{pos}", "role": "positive", "name": "150 nM wortmannin" if w_half else
                         "80 uM LY294002", "conc": ""})
            recs.append({"well": f"{r}2", "role": "sample", "name": "column 2 (no drug, not a control)", "conc": ""})
            for c, dose in zip(range(3, 12), W_DOSES if w_half else LY_DOSES):
                recs.append({"well": f"{r}{c}", "role": "compound", "name": "wortmannin_nM" if w_half else
                             "LY294002_uM", "conc": dose})
        maps[half] = f"bbbc013_map_{half}.csv"
        pd.DataFrame(recs).to_csv(out / maps[half], index=False)
    return f"bbbc013_{readout}.csv", maps


def main():
    root = assay_dir("if") / "bbbc013"
    z = fetch(URL + "BBBC013_v1_images_bmp.zip", root / "BBBC013_v1_images_bmp.zip")
    imgdir = root / "BBBC013_v1_images_bmp"
    if not imgdir.exists():
        with zipfile.ZipFile(z) as zf:
            zf.extractall(root)
    files = sorted(imgdir.glob("*.BMP"))
    s = ihc.IhcSession(ArtifactStore(root / "run"))
    s.load(files, channel_names=["FKHR-GFP", "DRAQ5"], modality="fluorescence", bit_depth=8,
           channel_pattern=r"^(?P<channel>Channel\d)-(?P<image>\d+-[A-H]-\d+)$")
    qc = s.qc()
    seg = s.segment(channel="DRAQ5")
    ci = s.cell_intensities()
    pc = s.positive_combinations(["FKHR-GFP"], threshold="auto_batch", compartment="nucleus")
    # colocalization of FKHR-GFP with the nuclear stain: no published value; a check of direction only
    # (translocation should raise Pearson's r between FKHR and DRAQ5)
    co = {x["image"]: x for x in s.colocalization("FKHR-GFP", "DRAQ5")["images"]}
    per = []
    for n, img in s.images.items():
        well = n.split("-", 1)[1].replace("-", "")            # '06-a-06' -> 'a06'
        well = f"{well[0].upper()}{int(well[1:])}"
        df = s.cells[n]["df"]
        nuc, ring = df["fkhr-gfp_nucleus_mean"].to_numpy(float), df["fkhr-gfp_ring_mean"].to_numpy(float)
        ok = np.isfinite(nuc) & np.isfinite(ring) & (ring > 0)
        pct = next((a for k, a in s.store.items.items() if k.startswith(f"ihc/{n}/") and k.endswith("_pos/pct_of_cells")), None)
        per.append({"image": n, "well": well, "cells": int(len(df)),
                    "pct_nuclear_pos": pct.value if pct is not None else np.nan,
                    "nuc_ring_ratio": float(np.mean(nuc[ok] / ring[ok])) if ok.any() else np.nan,
                    "pearson_gfp_draq5": co.get(n, {}).get("pearson")})
    # post-hoc sensitivity (chosen after the first run): the same ratio without background subtraction,
    # since subtracting the image median leaves near-zero cytoplasm values in translocated cells
    s.cell_intensities(background="none")
    for p_ in per:
        df = s.cells[p_["image"]]["df"]
        nuc, ring = df["fkhr-gfp_nucleus_mean"].to_numpy(float), df["fkhr-gfp_ring_mean"].to_numpy(float)
        ok = np.isfinite(nuc) & np.isfinite(ring) & (ring > 0)
        p_["nuc_ring_ratio_nobg"] = float(np.mean(nuc[ok] / ring[ok])) if ok.any() else np.nan
    per = pd.DataFrame(per).sort_values("well")
    out = converted_dir("if")
    res, rows = {}, []
    for readout in ("pct_nuclear_pos", "nuc_ring_ratio", "pearson_gfp_draq5", "nuc_ring_ratio_nobg"):
        fr, maps = plate_files(readout, dict(zip(per.well, per[readout])), out)
        for half, fm in maps.items():
            ps = pr.PlateSession(ArtifactStore(root / "plate_runs" / f"{readout}_{half}"), resolve=lambda n: out / n)
            ps.load(half, fm, plate_file=fr, readout="fluorescence")
            q = ps.qc(half)
            dr = None
            if half != "both":
                dr = ps.dose_response(half, direction="activation", blank_subtract=False,
                                      units="nM" if half == "wortmannin" else "uM")["compounds"][0]
            res[f"{readout}/{half}"] = {"qc": q, "dose_response": dr, "findings": findings_list(ps.verify())}
            rows.append({"readout": readout, "drug": half, "zprime_benchanalyst": q.get("zprime"),
                         "zprime_published": PUBLISHED[half],
                         "ec50": (dr or {}).get("ec50"), "ec50_status": (dr or {}).get("status"),
                         "ec50_units": "nM" if half == "wortmannin" else ("uM" if half == "LY294002" else None),
                         "hill": (dr or {}).get("hill"), "r2": (dr or {}).get("r2")})
    tab = pd.DataFrame(rows)
    summary = {"images": len(s.images), "cells_total": int(per.cells.sum()),
               "cells_per_image_median": float(per.cells.median()),
               "segmentation": [{k: v for k, v in x.items() if k in ("image", "nuclei", "diameter_px",
                                                                      "diameter_source")} for x in seg["images"][:3]],
               "positive_threshold": pc["images"][0].get("thresholds") if pc["images"] else None,
               "qc_flags": qc.get("flags") if isinstance(qc, dict) else None,
               "image_findings": findings_list(s.verify()), "plate": res, "per_well": per.to_dict("records")}
    save("if_bbbc013_zprime", tab, summary)
    save("if_bbbc013_per_well", per)
    with pd.option_context("display.width", 200):
        print(tab.round(3).to_string())
    print("cells/image median", per.cells.median(), "range", per.cells.min(), per.cells.max())
    codes = {}
    for f in s.verify():
        codes[f.code] = codes.get(f.code, 0) + 1
    print("image findings:", codes)
    task_sheet("if", "if_bbbc013", """# Immunofluorescence analysis task (public data: BBBC013, FKHR-GFP translocation)

U2OS cells stably expressing FKHR-EGFP, fixed 1 h after drug addition and stained with DRAQ5;
one 640 x 640 field per well of a 96-well plate (IN Cell Analyzer 3000, 8-bit). `Channel1-*`
is FKHR-GFP, `Channel2-*` is DRAQ5 (file names `Channel<k>-<index>-<row>-<column>.BMP`).
Rows A-D: wortmannin, 0.98-250 nM in columns 3-11; column 1 no drug (negative control),
column 12 150 nM wortmannin (positive control). Rows E-H: LY294002, 0.31-80 uM in columns 3-11;
column 1 80 uM LY294002 (positive control), column 12 no drug (negative). Column 2: no drug.
PI3K inhibition moves FKHR from the cytoplasm into the nucleus.

Segment nuclei on DRAQ5, measure nuclear and cytoplasmic FKHR-GFP per cell, and report per well the
% of cells with nuclear FKHR and the nuclear/cytoplasmic ratio; give the assay Z'-factor for each
drug and both together, and the EC50 of each drug.
""")


if __name__ == "__main__":
    main()
