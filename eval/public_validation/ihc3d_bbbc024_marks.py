"""Segmentation from + / − marks (benchanalyst/assays/marks.py, ihc3d_segment_marked) on BBBC024: does a handful of
marks on one stack reach the automatic segmentation's F1 on the other stacks?

Data and matching as in ihc3d_bbbc024.py (synthetic 3-D HL60 nuclei, Svoboda et al. 2009, BBBC, CC BY 3.0; high-SNR
subsets c00 and c50, 20 nuclei per stack, ground-truth label stacks; one-to-one matches at IoU >= 0.5).

The protocol, fixed on 2026-12-04 before the first run (a simulated scientist: the ground truth only says where a
person looking at the stack would paint, never how the classifier or the objects are made):
  marks        on the first stack of each subset (image 0000) only, 5 + and 5 − strokes, all on xy planes:
               + : 5 nuclei drawn with a fixed seed (numpy default_rng(0)); a horizontal stroke through the nucleus's
                   centroid on its central plane, half its equivalent diameter long, brush radius 1 um;
               − : 5 background voxels drawn with a fixed seed (default_rng(1)) among those at least 3 um from every
                   nucleus; a horizontal stroke 3 um long through each, brush radius 1 um.
  classifier   trained once on those marks; applied to every stack of the subset (the training stack included, and
               reported apart); ihc3d_segment_marked defaults (64 trees, random_state 0, scales 1, 2, 4 working
               voxels, all five feature kinds, P(object) > 0.5) with nucleus_diameter_um = 9 and the voxel size
               0.123806 um, exactly the automatic run's two parameters.
  reference    the automatic segmentation's per-stack results from results/ihc3d_bbbc024.csv (same stacks, same
               matching).

One change after a trial (stated, not hidden): the first trial (stacks 0000 and 0001 of each subset) used the
classifier's own P = 0.5 contour as the object edge (now edges='probability'). Objects came out 28-70% too large and
touching nuclei fused (F1 at IoU 0.5: c00 0.96, c50 0.32), because multi-scale features smear the probability past
an object's edge and background marks 3 um away do not say where the edge is. edges='image' was then added and made
the default: the classifier says where objects are, and each region's edge is put at its own half-maximum, the
automatic segmentation's edge rule. The marks protocol above did not change. The full run is with the default.

Usage: PYTHONPATH=. python eval/public_validation/ihc3d_bbbc024_marks.py [n_per_subset]
"""

import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import RESULTS, assay_dir, save  # noqa: E402
from ihc3d_bbbc024 import DIAMETER_UM, SUBSETS, VOXEL_UM, iou_match, read_lzw_stack, subset_files  # noqa: E402

from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.assays import ihc3d  # noqa: E402

N_PLUS, N_MINUS, BRUSH_UM, BG_MARGIN_UM, MINUS_LEN_UM = 5, 5, 1.0, 3.0, 3.0


def simulated_marks(gt, stack):
    """The 5 + and 5 − strokes of the protocol, from the ground truth of the training stack."""
    from scipy import ndimage as ndi
    marks = []
    labs = [int(v) for v in np.unique(gt) if v]
    pick = np.random.default_rng(0).choice(labs, N_PLUS, replace=False)
    for lab in sorted(int(x) for x in pick):
        zz, yy, xx = np.nonzero(gt == lab)
        zc = int(round(zz.mean()))
        on = gt[zc] == lab
        ys, xs = np.nonzero(on)
        yc, xc = ys.mean(), xs.mean()
        half = 0.25 * (6 * len(zz) * VOXEL_UM ** 3 / np.pi) ** (1 / 3) / VOXEL_UM
        marks.append({"label": "+", "kind": "stroke", "plane": "xy", "index": zc, "radius_um": BRUSH_UM,
                      "points": [[xc - half, yc], [xc + half, yc]], "stack": stack})
    far = ndi.distance_transform_edt(gt == 0, sampling=[VOXEL_UM] * 3) >= BG_MARGIN_UM
    cand = np.argwhere(far)
    rng = np.random.default_rng(1)
    half = 0.5 * MINUS_LEN_UM / VOXEL_UM
    for z, y, x in cand[np.sort(rng.choice(len(cand), N_MINUS, replace=False))]:
        marks.append({"label": "-", "kind": "stroke", "plane": "xy", "index": int(z), "radius_um": BRUSH_UM,
                      "points": [[float(x) - half, float(y)], [float(x) + half, float(y)]], "stack": stack})
    return marks


def main(n_per=30):
    import tifffile
    tmp = assay_dir("ihc3d_bbbc024") / "converted_marks"
    tmp.mkdir(exist_ok=True)
    auto = pd.read_csv(RESULTS / "ihc3d_bbbc024.csv", dtype={"image": str}) if (RESULTS / "ihc3d_bbbc024.csv").exists() \
        else None
    rows, marks_used = [], {}
    for sub in SUBSETS:
        files = subset_files(sub)[:n_per]
        train_f = files[0]
        tidx = train_f.stem.split("_")[-1]
        tconv = tmp / f"{sub}_{tidx}.ome.tif"
        if not tconv.exists():
            tifffile.imwrite(tconv, read_lzw_stack(train_f), ome=True, metadata={"axes": "ZYX"})
        tgt = read_lzw_stack(train_f.with_name(f"image-labels_{tidx}.tif")).astype(np.int32)
        tname = tconv.name.split(".")[0]
        marks = simulated_marks(tgt, tname)
        marks_used[sub] = marks
        for f in files:
            idx = f.stem.split("_")[-1]
            gt = read_lzw_stack(f.with_name(f"image-labels_{idx}.tif")).astype(np.int32)
            conv = tmp / f"{sub}_{idx}.ome.tif"
            if not conv.exists():
                tifffile.imwrite(conv, read_lzw_stack(f), ome=True, metadata={"axes": "ZYX"})
            name = conv.name.split(".")[0]
            t0 = time.time()
            s = ihc3d.Ihc3dSession(ArtifactStore(tmp / f"run_{sub}_{idx}"))
            s.figures = False
            s.load(sorted({tconv, conv}), voxel_size_um=[VOXEL_UM] * 3)
            r = s.segment_marked(marks, channel="c0", nucleus_diameter_um=DIAMETER_UM, images=[name])
            pred = s.seg[name]["labels"]
            dt = time.time() - t0
            mt = iou_match(pred, gt)
            ngt, npred, tp = int(len(np.unique(gt)) - 1), int(pred.max()), len(mt)
            fp, fn = npred - tp, ngt - tp
            verr = [p / g - 1 for _, _, _, p, g in mt]
            row = {"subset": sub, "image": idx, "training_stack": idx == tidx, "truth": ngt, "predicted": npred,
                   "count_error": npred - ngt, "tp": tp, "fp": fp, "fn": fn,
                   "f1_iou50": 2 * tp / (2 * tp + fp + fn) if ngt + npred else 1.0,
                   "mean_iou_matched": float(np.mean([m[2] for m in mt])) if mt else None,
                   "volume_err_median": float(np.median(verr)) if verr else None,
                   "oob_accuracy": r["classifier"]["oob_accuracy"], "seconds": round(dt, 1)}
            if auto is not None:
                a = auto[(auto.subset == sub) & (auto.image == idx)]
                if len(a):
                    row.update({"auto_tp": int(a.tp.iloc[0]), "auto_fp": int(a.fp.iloc[0]), "auto_fn": int(a.fn.iloc[0]),
                                "auto_f1_iou50": float(a.f1_iou50.iloc[0])})
            rows.append(row)
            print(row, flush=True)
            if conv != tconv:
                conv.unlink()
    df = pd.DataFrame(rows)
    summ = {}
    for sub, g in df.groupby("subset"):
        out = {}
        for part, gg in (("other_stacks", g[~g.training_stack]), ("training_stack", g[g.training_stack]),
                         ("all", g)):
            tp, fp, fn = gg.tp.sum(), gg.fp.sum(), gg.fn.sum()
            d = {"stacks": int(len(gg)), "f1_iou50_pooled": float(2 * tp / (2 * tp + fp + fn)), "tp": int(tp),
                 "fp": int(fp), "fn": int(fn), "images_exact_count": int((gg.count_error == 0).sum()),
                 "mean_iou_matched": float(gg.mean_iou_matched.mean()),
                 "volume_err_median_of_images": float(gg.volume_err_median.median())}
            if "auto_tp" in gg:
                atp, afp, afn = gg.auto_tp.sum(), gg.auto_fp.sum(), gg.auto_fn.sum()
                d.update({"auto_f1_iou50_pooled": float(2 * atp / (2 * atp + afp + afn)), "auto_tp": int(atp),
                          "auto_fp": int(afp), "auto_fn": int(afn)})
            out[part] = d
        out["seconds_per_stack"] = float(g.seconds.mean())
        summ[sub] = out
    save("ihc3d_bbbc024_marks", df, {"protocol": {"plus": N_PLUS, "minus": N_MINUS, "brush_um": BRUSH_UM,
                                                  "background_margin_um": BG_MARGIN_UM, "voxel_um": VOXEL_UM,
                                                  "nucleus_diameter_um": DIAMETER_UM, "trained_on": "image 0000",
                                                  "marks": marks_used}, "summary": summ})
    print(summ)


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 30)
