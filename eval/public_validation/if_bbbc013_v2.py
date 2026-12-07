"""BBBC013 re-run with the two features the first validation found missing: flat-field correction and the
nuclear/cytoplasmic translocation ratio (see eval/PUBLIC-VALIDATION.md, IF section, and if_bbbc013.py for the data,
the control layout and the published values).

Parameters, fixed on 2026-11-23 BEFORE this script was first run on BBBC013 (written into the docstring first; the
module defaults were set on synthetic data only):
  load        channel names FKHR-GFP, DRAQ5; 8-bit; pattern as in if_bbbc013.py; flatfield='auto' (module default:
              applied when QC finds uneven illumination and there are >= 8 images per channel; polynomial surface,
              sigma 0.1 of the shorter side, no dark offset)
  qc, segment ihc qc(); segment(channel='DRAQ5'), skimage, diameter estimated (unchanged from the first run)
  readout     PRIMARY: translocation('FKHR-GFP') with the module defaults: nucleus shrunk 1 px, ring from 1 px outside
              the nucleus, width 0.5 x median nucleus diameter, no background subtraction; per well = per-image
              median of the per-cell nuclear/cytoplasmic ratios.
              SECONDARY (all reported, none chosen after looking): (e) the same with flatfield='off' (what the flat
              field adds); (f) per-well MEAN of the per-cell ratios (CellProfiler's per-image mean); (g) the same as
              primary with background='percentile' (median of non-cell pixels subtracted).
  statistics  Z' per drug half and both, controls as in Logan & Carpenter's corrected metadata, through the
              plate-reader module (as in the first run) and ihc zprime (the same formula; a cross-check);
              dose-response 4PL through the plate-reader module (direction activation, no blank subtraction).
The first run's numbers (results/if_bbbc013_zprime.csv) are left as they are.

Usage: PYTHONPATH=. python eval/public_validation/if_bbbc013_v2.py
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import assay_dir, converted_dir, findings_list, save  # noqa: E402
from if_bbbc013 import PUBLISHED, plate_files  # noqa: E402

from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.assays import ihc, platereader as pr  # noqa: E402

PATTERN = r"^(?P<channel>Channel\d)-(?P<image>\d+-[A-H]-\d+)$"


def well_of(n):
    w = n.split("-", 1)[1].replace("-", "")
    return f"{w[0].upper()}{int(w[1:])}"


def run(files, root, flatfield):
    s = ihc.IhcSession(ArtifactStore(root / f"run_v2_ff_{flatfield}"))
    s.figures = False
    s.load(files, channel_names=["FKHR-GFP", "DRAQ5"], modality="fluorescence", bit_depth=8,
           channel_pattern=PATTERN, flatfield=flatfield)
    s.qc()
    seg = s.segment(channel="DRAQ5")
    tl = s.translocation("FKHR-GFP")
    per = {}
    for r in tl["images"]:
        df = pd.read_csv(s.store.run_dir / s.store.get(r["ids"]["table"]).path)
        per[well_of(r["image"])] = {"image": r["image"], "cells": r["cells"], "cells_measured": r["cells_measured"],
                                    "ratio_median": r["ratio_median"], "ratio_mean": r["ratio_mean"]}
    return s, seg, per


def zprime_ihc(s, readout):
    out = {}
    halves = {"wortmannin": ("ABCD", 12, 1), "LY294002": ("EFGH", 1, 12)}
    for half, (rows, pos_col, neg_col) in halves.items():
        pos = [f"*-{r}-{pos_col:02d}" for r in rows]
        neg = [f"*-{r}-{neg_col:02d}" for r in rows]
        out[half] = s.zprime(readout, positive=pos, negative=neg, per="image")["zprime"]
    pos = [f"*-{r}-12" for r in "ABCD"] + [f"*-{r}-01" for r in "EFGH"]
    neg = [f"*-{r}-01" for r in "ABCD"] + [f"*-{r}-12" for r in "EFGH"]
    out["both"] = s.zprime(readout, positive=pos, negative=neg, per="image")["zprime"]
    return out


def main():
    root = assay_dir("if") / "bbbc013"
    files = sorted((root / "BBBC013_v1_images_bmp").glob("*.BMP"))
    if not files:
        raise SystemExit("run if_bbbc013.py first (it downloads the images)")
    out = converted_dir("if")
    s_on, seg_on, per_on = run(files, root, "auto")
    s_off, _, per_off = run(files, root, "off")
    s_bg = ihc.IhcSession(ArtifactStore(root / "run_v2_bg"))
    s_bg.figures = False
    s_bg.load(files, channel_names=["FKHR-GFP", "DRAQ5"], modality="fluorescence", bit_depth=8, channel_pattern=PATTERN)
    s_bg.qc()
    s_bg.segment(channel="DRAQ5")
    per_bg = {well_of(r["image"]): r["ratio_median"] for r in s_bg.translocation("FKHR-GFP", background="percentile")["images"]}
    wells = sorted(per_on, key=lambda w: (w[0], int(w[1:])))
    per = pd.DataFrame({"well": wells, "image": [per_on[w]["image"] for w in wells],
                        "cells": [per_on[w]["cells"] for w in wells],
                        "cells_measured": [per_on[w]["cells_measured"] for w in wells],
                        "ratio_ff": [per_on[w]["ratio_median"] for w in wells],
                        "ratio_noff": [per_off[w]["ratio_median"] for w in wells],
                        "ratio_ff_mean": [per_on[w]["ratio_mean"] for w in wells],
                        "ratio_ff_bg": [per_bg[w] for w in wells]})
    readouts = {"ratio_ff": "(primary) nuc/cyto ratio, flat field, median per well",
                "ratio_noff": "(e) same, no flat field", "ratio_ff_mean": "(f) flat field, mean per well",
                "ratio_ff_bg": "(g) flat field, background subtracted"}
    res, rows = {}, []
    for readout, label in readouts.items():
        fr, maps = plate_files(readout, dict(zip(per.well, per[readout])), out)
        for half, fm in maps.items():
            ps = pr.PlateSession(ArtifactStore(root / "plate_runs_v2" / f"{readout}_{half}"), resolve=lambda n: out / n)
            ps.load(half, fm, plate_file=fr, readout="fluorescence")
            q = ps.qc(half)
            dr = None
            if half != "both":
                dr = ps.dose_response(half, direction="activation", blank_subtract=False,
                                      units="nM" if half == "wortmannin" else "uM")["compounds"][0]
            res[f"{readout}/{half}"] = {"qc": q, "dose_response": dr, "findings": findings_list(ps.verify())}
            rows.append({"readout": readout, "label": label, "drug": half, "zprime_benchanalyst": q.get("zprime"),
                         "zprime_published": PUBLISHED[half], "ec50": (dr or {}).get("ec50"),
                         "ec50_status": (dr or {}).get("status"),
                         "ec50_units": "nM" if half == "wortmannin" else ("uM" if half == "LY294002" else None),
                         "hill": (dr or {}).get("hill"), "r2": (dr or {}).get("r2")})
    tab = pd.DataFrame(rows)
    zi = {"ff": zprime_ihc(s_on, "FKHR-GFP"), "noff": zprime_ihc(s_off, "FKHR-GFP")}
    ffb = s_on.flatfield_res.get("all", {})
    neg = per[per.well.str.match(r"^[A-D]1$") | per.well.str.match(r"^[E-H]12$")]
    pos = per[per.well.str.match(r"^[A-D]12$") | per.well.str.match(r"^[E-H]1$")]
    summary = {"flatfield": {k: ffb.get(k) for k in ("applied", "why", "illumination_range_pct_before_median",
                                                      "illumination_range_pct_after_median", "channels")},
               "zprime_ihc_tool": zi,
               "control_ratio_ff": {"negative": [float(neg.ratio_ff.min()), float(neg.ratio_ff.max())],
                                    "positive": [float(pos.ratio_ff.min()), float(pos.ratio_ff.max())]},
               "cells_total": int(per.cells.sum()), "cells_measured_total": int(per.cells_measured.sum()),
               "segmentation_first3": seg_on["images"][:3], "image_findings": findings_list(s_on.verify()),
               "plate": res}
    save("if_bbbc013_v2_zprime", tab, summary)
    save("if_bbbc013_v2_per_well", per)
    with pd.option_context("display.width", 220, "display.max_colwidth", 60):
        print(tab.drop(columns=["label"]).round(3).to_string())
    print("flat field:", {k: summary["flatfield"][k] for k in ("applied", "illumination_range_pct_before_median",
                                                                "illumination_range_pct_after_median")})
    print("flat range per channel:", {c: v.get("range_pct") for c, v in (ffb.get("channels") or {}).items()})
    print("ihc zprime cross-check:", zi)
    print("control ratios:", summary["control_ratio_ff"])
    codes = {}
    for f in s_on.verify():
        codes[f.code] = codes.get(f.code, 0) + 1
    print("image findings:", codes)


if __name__ == "__main__":
    main()
