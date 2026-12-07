"""Western blot: total-protein normalization, Image Studio's background and the linear range, on the LI-COR
public data (Pillai-Kastoori L, Schutz-Geschwender AR, Harford JA, Mendeley Data vwcy56z5jh v1, CC BY 4.0; the data
of Anal Biochem 2020;593:113608). Run westernblot_public.py first: it downloads the dataset.

A. Image Studio's background. Each work folder's _acq.txt names the background the authors used (BackgroundMethod
   = Median, BackgroundWidth = 3, BackgroundSegments = Right/Left for the cPARP band shapes, Top/Bottom for the REVERT
   whole-lane shapes). wb.border_median on the authors' own shapes is compared with Image Studio's Background and
   Signal columns.
B. Band densities with the module's lanes and band boxes, three backgrounds: rolling ball (default), border median
   Right/Left (the authors' setting), border median Top/Bottom.
C. Total-protein normalization: the REVERT 700 nm scan of each membrane (scanned separately, lanes some px away)
   measured with wb_total_protein (lanes registered from the cPARP image, rows found automatically, and rows as the
   authors drew the whole-lane shapes), compared with Image Studio's REVERT lane signals (normalization factors), and
   cPARP / total protein relative to the first three sample lanes compared with the same ratio from the authors'
   Image Studio numbers (their cPARP Signal / their REVERT Signal).
D. Linear range: the "Linear range CPARP ACTB GAPDH COXIV Etoposide" blot (0000453_03): 40, 30, 20, 10, 5, 2.5 and
   1.25 ug of etoposide-treated lysate, cPARP, beta-actin and GAPDH in the 800 nm channel and REVERT in 700. The
   dataset holds no Image Studio numbers for it (only the text labels), so the module's linear ranges are reported,
   not compared.

Usage: PYTHONPATH=. python eval/public_validation/westernblot_tp_public.py
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import tifffile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import assay_dir, findings_list, save  # noqa: E402
from westernblot_public import LOTS, image_studio_shapes  # noqa: E402

from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.assays import westernblot as wb  # noqa: E402

SEG = {"Right/Left": "left_right", "Top/Bottom": "top_bottom", "All": "all"}


def acq(path):
    out = {}
    for line in open(path, encoding="latin-1"):
        if "=" in line:
            k, v = line.rstrip("\n").split("=", 1)
            out[k] = v
    return out


def part_a(raw):
    rows = []
    for lot, (tgt, rev, _, _) in LOTS.items():
        for sid, ch in ((tgt, "800"), (rev, "700")):
            folder = raw / lot / sid
            a = acq(folder / f"{sid}_acq.txt")
            seg = SEG[a["BackgroundSegments"]]
            width = int(a["BackgroundWidth"])
            img = tifffile.imread(folder / f"{sid}_{ch}.TIF").astype(float)
            sh = image_studio_shapes(folder / f"{sid}_shape.txt")
            rot = {int(r[1]): float(r[11]) for r in (l.rstrip("\n").split("\t") for l in
                                                     open(folder / f"{sid}_shape.txt", encoding="latin-1"))
                   if r[0] == "Shape Definition" and r[2] == ch}
            for r in sh[sh.channel == ch].itertuples():
                x0, x1, y0, y1 = int(r.x0), int(r.x1), int(r.y0), int(r.y1)
                bg, _ = wb.border_median(img, x0, x1, y0, y1, width, seg)
                sig = img[y0:y1, x0:x1].sum() - bg * (y1 - y0) * (x1 - x0)
                rows.append({"lot": lot[:5], "image": sid, "channel": ch, "shape": r.id, "segments": seg,
                             "rotation_deg": rot.get(r.id, 0.0), "is_background": r.background,
                             "module_background": bg, "is_signal": r.signal, "module_signal": sig,
                             "rel_diff": abs(sig - r.signal) / r.signal})
    return pd.DataFrame(rows)


def part_bc(raw):
    band_rows, tp_rows, summary = [], [], {}
    for lot, (tgt, rev, nl, use) in LOTS.items():
        f = raw / lot
        ref = image_studio_shapes(f / tgt / f"{tgt}_shape.txt")
        ref = ref[ref.channel == "800"].reset_index(drop=True)
        rv = image_studio_shapes(f / rev / f"{rev}_shape.txt")
        rv = rv[rv.channel == "700"].reset_index(drop=True)
        sig = ref.signal.to_numpy(float)
        isr = rv.signal.to_numpy(float)
        tifs = [f / tgt / f"{tgt}_800.TIF", f / rev / f"{rev}_700.TIF"]
        s = wb.WesternBlotSession(ArtifactStore(assay_dir("westernblot") / "runs" / f"{lot[:5]}_tp"))
        s.figures = True
        s.load(tifs, names={tifs[0].name: "cparp", tifs[1].name: "revert"})
        s.detect_lanes("cparp", n_lanes=nl)
        pos = int(round(((ref.y0 + ref.y1) / 2).median()))
        s.detect_bands("cparp", "cparp", position=pos, window=12, lanes=use)
        res = {}
        for bg, seg in (("rolling_ball", None), ("border_median", "left_right"), ("border_median", "top_bottom")):
            q = s.quantify("cparp", "cparp", background=bg, **({"border_segments": seg} if seg else {}))
            d = np.array([x["density"] for x in q["lanes"]], float)
            rel = np.abs(d / d.mean() - sig / sig.mean()) / (sig / sig.mean())
            fold_d, fold_s = d / d[:3].mean(), sig / sig[:3].mean()
            frel = np.abs(fold_d - fold_s) / fold_s
            tag = bg + (f"_{seg}" if seg else "")
            res[tag] = {"pearson_r": float(np.corrcoef(d, sig)[0, 1]), "median_rel": float(np.median(rel)),
                        "max_rel": float(rel.max()), "fold_median_rel": float(np.median(frel)),
                        "fold_max_rel": float(frel.max())}
            for i in range(len(sig)):
                band_rows.append({"lot": lot[:5], "background": tag, "sample_lane": i + 1, "module": d[i],
                                  "image_studio": sig[i], "rel_diff": rel[i], "fold_module": fold_d[i],
                                  "fold_image_studio": fold_s[i]})
        # the authors' band setting for the normalization below
        s.quantify("cparp", "cparp", background="border_median", border_segments="left_right")
        is_norm = (sig / isr) / np.mean((sig / isr)[:3])
        for rows_mode in ("auto", "authors_whole_lane"):
            rows = None if rows_mode == "auto" else [int(rv.y0.median()), int(rv.y1.median())]
            s.blots["revert"].lanes = []                     # register afresh
            t = s.total_protein("revert", target_blot="cparp", rows=rows)
            tps = np.array([x["signal"] for x in t["lanes"]], float)
            fac_d, fac_s = tps / tps.mean(), isr / isr.mean()
            n = s.normalize("cparp", "cparp", "revert", "total_protein", control_lanes=use[:3])
            mine = np.array([x["normalized"] for x in n["lanes"]], float)
            nrel = np.abs(mine - is_norm) / is_norm
            is_box_x = [(r.x0, r.x1) for r in rv.itertuples()]
            res[f"tp_{rows_mode}"] = {
                "registration": t["registration"], "rows": t["rows"],
                "lane_x_vs_image_studio_px": [float(b["box"][0] - x[0]) for b, x in zip(t["lanes"], is_box_x)],
                "factor_abs_diff_median": float(np.median(np.abs(fac_d - fac_s))),
                "factor_abs_diff_max": float(np.max(np.abs(fac_d - fac_s))),
                "normalized_median_rel": float(np.median(nrel)), "normalized_max_rel": float(nrel.max()),
                "normalized_pearson_r": float(np.corrcoef(mine, is_norm)[0, 1]),
                "findings": findings_list(s.verify())}
            for i in range(len(isr)):
                tp_rows.append({"lot": lot[:5], "rows": rows_mode, "sample_lane": i + 1, "tp_module": tps[i],
                                "tp_image_studio": isr[i], "factor_module": fac_d[i], "factor_image_studio": fac_s[i],
                                "normalized_module": mine[i], "normalized_image_studio": is_norm[i],
                                "normalized_rel_diff": nrel[i]})
        summary[lot] = res
    return pd.DataFrame(band_rows), pd.DataFrame(tp_rows), summary


LIN_LANES = [[57, 93], [147, 183], [197, 233], [247, 283], [297, 333], [347, 383], [397, 433]]   # read off the scan
LIN_LOADS = [40, 30, 20, 10, 5, 2.5, 1.25]
LIN_BANDS = {"cparp": 178, "actin": 225, "gapdh": 244}


def part_d(raw):
    folder = raw / "Linear range CPARP ACTB GAPDH COXIV Etoposide" / "0000453_03"
    tifs = [folder / "0000453_03_800.TIF", folder / "0000453_03_700.TIF"]
    s = wb.WesternBlotSession(ArtifactStore(assay_dir("westernblot") / "runs" / "linear_range"))
    s.figures = True
    s.load(tifs, names={tifs[0].name: "lr800", tifs[1].name: "lr700"})
    s.detect_lanes("lr800", lane_boundaries=LIN_LANES, lane_labels=[f"{v:g} ug" for v in LIN_LOADS])
    loads = {str(k + 1): v for k, v in enumerate(LIN_LOADS)}
    out, rows = {}, []
    for t, row in LIN_BANDS.items():
        s.detect_bands("lr800", t, position=row, window=8)
        s.quantify("lr800", t, background="border_median", border_segments="left_right")
        r = s.linear_range("lr800", t, loads)
        out[t] = {"linear_range": r["linear_range"], "points": r["points"], "saturated_lanes": r["saturated_lanes"]}
        for p in r["points"]:
            rows.append({"target": t, **p})
    s.detect_lanes("lr700", lane_boundaries=LIN_LANES)
    s.total_protein("lr700", lanes=list(range(1, 8)))
    r = s.linear_range("lr700", "total_protein", loads)
    out["total_protein"] = {"linear_range": r["linear_range"], "points": r["points"]}
    for p in r["points"]:
        rows.append({"target": "total_protein", **p})
    out["findings"] = findings_list(s.verify())
    return pd.DataFrame(rows), out


def main():
    raw = assay_dir("westernblot") / "raw"
    a = part_a(raw)
    bands, tp, summ = part_bc(raw)
    lin, lin_s = part_d(raw)
    save("westernblot_image_studio_background", a)
    save("westernblot_tp_bands", bands)
    save("westernblot_tp_normalization", tp, {"lots": summ, "linear_range": lin_s,
                                             "image_studio_background": a.groupby(["channel", "segments"]).agg(
                                                 median_rel=("rel_diff", "median"), max_rel=("rel_diff", "max"),
                                                 n=("rel_diff", "size")).reset_index().to_dict("records")})
    save("westernblot_linear_range", lin)
    with pd.option_context("display.width", 200):
        print("A. Image Studio background (module border median on the authors' shapes):")
        print(a.groupby(["channel", "segments", a.rotation_deg > 0]).agg(
            median_rel=("rel_diff", "median"), max_rel=("rel_diff", "max"), n=("rel_diff", "size")))
        print("\nB. band densities vs Image Studio:")
        for lot, r in summ.items():
            for k, v in r.items():
                if not k.startswith("tp_"):
                    print(f"  {lot[:5]} {k:28s} r {v['pearson_r']:.5f}  median {100 * v['median_rel']:.1f}%  max "
                          f"{100 * v['max_rel']:.1f}%  fold vs lanes 1-3: median {100 * v['fold_median_rel']:.1f}% "
                          f"max {100 * v['fold_max_rel']:.1f}%")
        print("\nC. total protein:")
        for lot, r in summ.items():
            for k in ("tp_auto", "tp_authors_whole_lane"):
                v = r[k]
                print(f"  {lot[:5]} {k:22s} dx {v['registration']['dx']:.0f} rows {v['rows']} factor |diff| median "
                      f"{v['factor_abs_diff_median']:.3f} max {v['factor_abs_diff_max']:.3f}; normalized median "
                      f"{100 * v['normalized_median_rel']:.1f}% max {100 * v['normalized_max_rel']:.1f}% r "
                      f"{v['normalized_pearson_r']:.4f}; lane x offsets {v['lane_x_vs_image_studio_px']}")
        print("\nD. linear ranges:")
        for t, v in lin_s.items():
            if t != "findings":
                print(f"  {t}: {v['linear_range']}")
                print("     ", [(p['load'], p['pct_of_line'], p['range']) for p in v["points"]])
        print("  findings", [f["code"] for f in lin_s["findings"]])


if __name__ == "__main__":
    main()
