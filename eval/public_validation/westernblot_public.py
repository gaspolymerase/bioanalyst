"""Western blot module on LI-COR Odyssey scans with the authors' Image Studio quantification.

Source: Pillai-Kastoori L, Schutz-Geschwender AR, Harford JA. "Data for: A systematic approach to
quantitative Western blot analysis", Mendeley Data V1, doi:10.17632/vwcy56z5jh.1 (CC BY 4.0);
the data of Anal Biochem 2020;593:113608. Each image folder is an Image Studio work folder: the
700 and 800 nm channel TIFFs (Odyssey CLx, 169 um, float16), the acquisition record (_acq.txt) and,
where the authors quantified, the shapes file (_shape.txt) with Image Studio's own numbers per
shape (Signal = background-corrected total intensity; background = median of the shape border).

Used here: the three "Lot# cPARP REV norm" experiments. In each, one scan (0000325_01, 0000327_01,
0000329_01) holds cleaved PARP (cPARP) in the 800 channel, 9 lanes, one band shape per lane, and
another scan of the same membrane (0000317_01, 0000319_01, 0000321_01) holds the REVERT total
protein stain in the 700 channel with one whole-lane shape per lane.

Conversion: none. The module reads the instrument TIFFs as they are; the reference numbers are
parsed from the _shape.txt files (column "Signal"), never edited.

Parameters were fixed before comparing: 9 lanes (the number of shapes), automatic band row,
rolling-ball background (module default) and, as a second run, the linear (ImageJ gel-analyzer)
baseline closest to Image Studio's border-median background.

Usage: PYTHONPATH=. python eval/public_validation/westernblot_public.py
"""

import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import assay_dir, fetch, findings_list, save, task_sheet  # noqa: E402

from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.assays import westernblot as wb  # noqa: E402

# (target scan, total-protein scan, lanes on the membrane, sample lanes). The dataset has no loading
# sheet: the lane layout was read off the scan (and its Image Studio thumbnail) the way the scientist
# who ran it would know it: lane 1 is the Chameleon Duo marker, then the 9 samples; on lots 2 and 3 one empty
# lane separates the marker from the samples. A first run with 9 lanes is kept as the "no sheet" case.
LOTS = {"Lot#1 cPARP REV norm 23Mar17": ("0000325_01", "0000317_01", 10, list(range(2, 11))),
        "Lot#2 cPARP REV norm 23Mar17": ("0000327_01", "0000319_01", 11, list(range(3, 12))),
        "Lot#3 cPARP REV norm 23Mar17": ("0000329_01", "0000321_01", 11, list(range(3, 12)))}


def download():
    """Every file of the dataset, unzipped under SCRATCH/westernblot/raw/<zip name>/."""
    import json
    import urllib.request
    root = assay_dir("westernblot")
    req = urllib.request.Request("https://data.mendeley.com/public-api/datasets/vwcy56z5jh/files?folder_id=root&version=1",
                                 headers={"User-Agent": "curl/8.0"})
    for x in json.load(urllib.request.urlopen(req)):
        z = fetch(x["content_details"]["download_url"], root / "zips" / x["filename"])
        out = root / "raw" / x["filename"][:-4]
        if not out.exists():
            with zipfile.ZipFile(z) as zf:
                for n in zf.namelist():
                    if not n.startswith("/") and ".." not in n:
                        zf.extract(n, out)
    return root / "raw"


def image_studio_shapes(path):
    """Shapes of an Image Studio _shape.txt: id, channel, name, x0, x1, y0, y1, signal, background."""
    rows = [l.rstrip("\n").split("\t") for l in open(path, encoding="latin-1")]
    defs = {(r[1], r[2]): r for r in rows if r[0] == "Shape Definition"}
    bnd = {(r[1], r[2]): [float(v) for v in r[4:] if v.strip()] for r in rows if r[0] == "Shape Boundary"}
    q = {(r[1], r[2]): r for r in rows if r[0] == "Shape Quantification"}
    out = []
    for k, d in defs.items():
        pts = bnd.get(k, [])
        xs, ys = pts[0::2], pts[1::2]
        out.append({"id": int(k[0]), "channel": k[1], "name": d[3], "x0": min(xs), "x1": max(xs), "y0": min(ys),
                    "y1": max(ys), "signal": float(q[k][9]) if k in q else np.nan,
                    "background": float(q[k][12]) if k in q else np.nan})
    return pd.DataFrame(out).sort_values("x0").reset_index(drop=True)


def main():
    raw = download()
    rows, summary = [], {}
    for lot, (tgt_id, rev_id, n_lanes, sample_lanes) in LOTS.items():
        folder = raw / lot
        ref = image_studio_shapes(folder / tgt_id / f"{tgt_id}_shape.txt")
        ref = ref[ref.channel == "800"].reset_index(drop=True)
        rev = image_studio_shapes(folder / rev_id / f"{rev_id}_shape.txt")
        rev = rev[rev.channel == "700"].reset_index(drop=True)
        tif = folder / tgt_id / f"{tgt_id}_800.TIF"
        res_lot = {"image": tif.name, "image_studio_signal": ref.signal.tolist(),
                   "image_studio_total_protein": rev.signal.tolist()}
        band_row = int(round(((ref.y0 + ref.y1) / 2).median()))
        # runs: no_sheet = 9 lanes over the whole image; sheet = the lane layout (marker, empty lane);
        # sheet_bandrows = the same, lanes found from the column profile of the band rows (+-25 px) only
        for run, bg, nl, use in (("no_sheet", "rolling_ball", len(ref), None),
                                 ("sheet", "rolling_ball", n_lanes, sample_lanes),
                                 ("sheet", "linear", n_lanes, sample_lanes),
                                 ("sheet_bandrows", "rolling_ball", n_lanes, sample_lanes)):
            tag = f"{run}_{bg}"
            s = wb.WesternBlotSession(ArtifactStore(assay_dir("westernblot") / "runs" / f"{lot[:5]}_{tag}"))
            s.figures = bg == "rolling_ball"
            desc = s.load([tif], names={tif.name: "cparp_800"})
            lanes = s.detect_lanes("cparp_800", n_lanes=nl,
                                   rows=[band_row - 25, band_row + 25] if run == "sheet_bandrows" else None)
            src = "automatic (one strong band row)"
            try:
                bands = s.detect_bands("cparp_800", "cparp", lanes=use)
            except wb.WbError as e:
                # several band rows (other bands, marker): as a scientist would, give the band's position,
                # here the row of the authors' cPARP shapes (their location only, not their values)
                res_lot[f"{tag}_automatic_band_row_error"] = str(e)
                pos = int(round(((ref.y0 + ref.y1) / 2).median()))
                src = f"position {pos} (centre of the Image Studio cPARP shapes) +- 12 px"
                bands = s.detect_bands("cparp_800", "cparp", position=pos, window=12, lanes=use)
            q = s.quantify("cparp_800", "cparp", background=bg)
            dens = [ln["density"] for ln in q["lanes"]]
            d = np.array([np.nan if v is None else v for v in dens], float)
            sig = ref.signal.to_numpy(float)
            ok = np.isfinite(d)
            r = float(np.corrcoef(d[ok], sig[ok])[0, 1]) if ok.sum() > 2 else np.nan
            # relative values (each lane / lane mean) remove the unit difference between the two programs
            rel_d, rel_s = d / np.nanmean(d[ok]), sig / sig[ok].mean()
            rel_err = np.abs(rel_d - rel_s) / rel_s
            # relative to sample lanes 1-3 (the first group of three), the way the blot would be reported
            n_d, n_s = d / np.nanmean(d[:3]), sig / sig[:3].mean()
            for i in range(len(sig)):
                rows.append({"lot": lot[:5], "run": run, "background": bg, "sample_lane": i + 1,
                             "membrane_lane": q["lanes"][i]["lane"], "benchanalyst_density": d[i],
                             "image_studio_signal": sig[i], "rel_benchanalyst": rel_d[i], "rel_image_studio": rel_s[i],
                             "rel_error": rel_err[i], "fold_vs_first3_benchanalyst": n_d[i],
                             "fold_vs_first3_image_studio": n_s[i], "status": q["lanes"][i]["status"]})
            res_lot[tag] = {"describe": desc["blots"][0] | {"band_rows": None}, "n_lanes": nl, "sample_lanes": use,
                            "lanes": [(ln["x0"], ln["x1"]) for ln in lanes["lanes"]],
                            "image_studio_shape_x": [(r_.x0, r_.x1) for r_ in ref.itertuples()],
                            "band_row_source": src, "band_window": bands["window"], "quant": q["lanes"],
                            "findings": findings_list(s.verify()), "pearson_r": r,
                            "median_rel_error": float(np.nanmedian(rel_err)), "max_rel_error": float(np.nanmax(rel_err))}
        summary[lot] = res_lot
    df = pd.DataFrame(rows)
    save("westernblot_comparison", df, summary)
    with pd.option_context("display.width", 220):
        print(df[df.run == "sheet"].round(3).to_string())
        print(df.groupby(["run", "background", "lot"]).agg(med=("rel_error", "median"), mx=("rel_error", "max")))
    for lot, v in summary.items():
        for tag in ("no_sheet_rolling_ball", "sheet_rolling_ball", "sheet_linear", "sheet_bandrows_rolling_ball"):
            print(lot, tag, "r", round(v[tag]["pearson_r"], 4), v[tag]["band_row_source"],
                  [f["code"] for f in v[tag]["findings"]])
    task_sheet("westernblot", "westernblot_licor_cparp", """# Western blot analysis task (public data: LI-COR cPARP, three antibody lots)

Each folder is one Odyssey CLx scan (169 um, 700 and 800 nm channels, saved by Image Studio).
`0000325_01_800.TIF`, `0000327_01_800.TIF` and `0000329_01_800.TIF` are the 800 nm channel of three
membranes probed for cleaved PARP (one antibody lot per membrane). Lane 1 is the Chameleon Duo
marker; the 9 samples follow (on the lot 2 and lot 3 membranes after one empty lane), lysates of
etoposide-treated cells in groups of three lanes. Bands are bright on a dark background (NIR
fluorescence). The same membranes were stained for total protein (REVERT, 700 nm) and scanned
separately (`0000317_01`, `0000319_01`, `0000321_01`).

Quantify the cPARP band in every sample lane and report each lane relative to the first three.
""")


if __name__ == "__main__":
    main()
