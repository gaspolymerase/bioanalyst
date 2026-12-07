"""3-D nucleus segmentation (benchanalyst/assays/ihc3d.py) on BBBC024: synthetic 3-D HL60 nuclei with ground-truth
label stacks (Svoboda, Kozubek, Stejskal, Cytometry A 2009; Broad Bioimage Benchmark Collection, CC BY 3.0).

Each stack holds exactly 20 nuclei. Two subsets, high SNR: c00 (0% clustering) and c50 (50% of nuclei in
clusters). The TIFFs are LZW-compressed multi-page files without axis metadata (the 3-D loader rightly refuses
them: 'the file does not say what its 129 pages are'), so each is read with Pillow and re-saved as a plain ZYX
OME-TIFF without physical sizes; the voxel size is then given to ihc3d_load, as a user would from the sheet.

Parameters, fixed on 2026-11-26 BEFORE the segmentation was first run on BBBC024 (the module defaults, including
the h-maxima height 0.08 x diameter and the local half-maximum refinement, were set on synthetic data only):
  voxel size   0.123806 um isotropic: the 'parameter scale' line of the dataset's ICS headers (x, y, z)
  diameter     9 um: HL60 nuclei are roughly 8-10 um across; a round number, not fitted
  segment      ihc3d segment(channel=c0, nucleus_diameter_um=9, threshold='auto'), all other defaults
  images       all 30 stacks of each subset
  matching     a predicted object matches a ground-truth nucleus when their IoU >= 0.5 (one-to-one: IoU > 0.5
               cannot match twice); F1 = 2 TP / (2 TP + FP + FN); volume error = predicted / true voxels - 1 over
               matched pairs; count error = predicted objects - 20.
  reference    Otsu on the same smoothed stack + 3-D connected components (no watershed), for scale.

Usage: PYTHONPATH=. python eval/public_validation/ihc3d_bbbc024.py [n_per_subset]
"""

import sys
import time
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import assay_dir, fetch, save  # noqa: E402

from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.assays import ihc3d  # noqa: E402

BASE = "https://data.broadinstitute.org/bbbc/BBBC024/"
SUBSETS = ("c00", "c50")
VOXEL_UM = 0.123806
DIAMETER_UM = 9.0


def read_lzw_stack(path):
    from PIL import Image
    im = Image.open(path)
    planes = []
    for i in range(im.n_frames):
        im.seek(i)
        planes.append(np.array(im))
    return np.stack(planes)


def subset_files(sub):
    d = assay_dir("ihc3d_bbbc024")
    z = fetch(BASE + f"BBBC024_v1_{sub}_highSNR_images_TIFF.zip", d / f"BBBC024_v1_{sub}_highSNR_images_TIFF.zip")
    raw = d / "raw" / sub
    if not (raw / "image-final_0000.tif").exists():
        with zipfile.ZipFile(z) as zf:
            zf.extractall(raw)
    return sorted(raw.glob("image-final_*.tif"))


def iou_match(pred, gt):
    """One-to-one matches at IoU >= 0.5: [(pred label, gt label, iou, pred voxels, gt voxels)]."""
    m = (pred > 0) | (gt > 0)
    p, g = pred[m].astype(np.int64), gt[m].astype(np.int64)
    npred, ngt = int(pred.max()) + 1, int(gt.max()) + 1
    inter = np.bincount(p * ngt + g, minlength=npred * ngt).reshape(npred, ngt)
    ps, gs = np.bincount(pred.ravel(), minlength=npred), np.bincount(gt.ravel(), minlength=ngt)
    out = []
    for i, j in zip(*np.nonzero(inter[1:, 1:])):
        i, j = i + 1, j + 1
        iou = inter[i, j] / (ps[i] + gs[j] - inter[i, j])
        if iou >= 0.5:
            out.append((i, j, float(iou), int(ps[i]), int(gs[j])))
    return out


def main(n_per=30):
    from scipy import ndimage as ndi
    tmp = assay_dir("ihc3d_bbbc024") / "converted"
    tmp.mkdir(exist_ok=True)
    rows = []
    for sub in SUBSETS:
        for f in subset_files(sub)[:n_per]:
            idx = f.stem.split("_")[-1]
            gt = read_lzw_stack(f.with_name(f"image-labels_{idx}.tif")).astype(np.int32)
            arr = read_lzw_stack(f)
            import tifffile
            conv = tmp / f"{sub}_{idx}.ome.tif"
            tifffile.imwrite(conv, arr, ome=True, metadata={"axes": "ZYX"})
            t0 = time.time()
            s = ihc3d.Ihc3dSession(ArtifactStore(tmp / f"run_{sub}_{idx}"))
            s.figures = False
            s.load([conv], voxel_size_um=[VOXEL_UM] * 3)
            r = s.segment("c0", nucleus_diameter_um=DIAMETER_UM)["stacks"][0]
            pred = s.seg[conv.name.split(".")[0]]["labels"]
            dt = time.time() - t0
            mt = iou_match(pred, gt)
            ngt, npred, tp = int(len(np.unique(gt)) - 1), int(pred.max()), len(mt)
            fp, fn = npred - tp, ngt - tp
            verr = [p / g - 1 for _, _, _, p, g in mt]
            # reference: Otsu on the same smoothing + connected components
            sig = [max(0.5, (DIAMETER_UM / 12) / VOXEL_UM)] * 3
            pv = ndi.gaussian_filter(arr.astype(np.float32) / 65535, sig)
            cc, ncc = ndi.label(pv > ihc3d._otsu(ihc3d._subsample(pv)))
            sizes = np.bincount(cc.ravel())[1:]
            ncc = int((sizes * VOXEL_UM ** 3 >= ihc3d.MIN_VOL_FRAC * np.pi / 6 * DIAMETER_UM ** 3).sum())
            rows.append({"subset": sub, "image": idx, "truth": ngt, "predicted": npred, "count_error": npred - ngt,
                         "tp": tp, "fp": fp, "fn": fn, "f1_iou50": 2 * tp / (2 * tp + fp + fn) if ngt + npred else 1.0,
                         "mean_iou_matched": float(np.mean([m[2] for m in mt])) if mt else None,
                         "volume_err_median": float(np.median(verr)) if verr else None,
                         "volume_abs_err_median": float(np.median(np.abs(verr))) if verr else None,
                         "cut_top_bottom": r["cut_by_top_bottom"], "threshold": r["threshold"],
                         "otsu_cc_count": ncc, "seconds": round(dt, 1)})
            print(rows[-1], flush=True)
            conv.unlink()
    df = pd.DataFrame(rows)
    summ = {}
    for sub, g in df.groupby("subset"):
        tp, fp, fn = g.tp.sum(), g.fp.sum(), g.fn.sum()
        summ[sub] = {"images": len(g), "truth_objects": int(g.truth.sum()), "predicted_objects": int(g.predicted.sum()),
                     "count_error_mean": float(g.count_error.mean()),
                     "count_abs_error_mean": float(g.count_error.abs().mean()),
                     "count_rel_error_total_pct": float(100 * (g.predicted.sum() - g.truth.sum()) / g.truth.sum()),
                     "images_exact_count": int((g.count_error == 0).sum()),
                     "f1_iou50_pooled": float(2 * tp / (2 * tp + fp + fn)), "tp": int(tp), "fp": int(fp), "fn": int(fn),
                     "volume_err_median_of_images": float(g.volume_err_median.median()),
                     "volume_abs_err_median_of_images": float(g.volume_abs_err_median.median()),
                     "otsu_cc_count_abs_error_mean": float((g.otsu_cc_count - g.truth).abs().mean()),
                     "seconds_per_stack": float(g.seconds.mean())}
    save("ihc3d_bbbc024", df, {"parameters": {"voxel_um": VOXEL_UM, "nucleus_diameter_um": DIAMETER_UM,
                                              "threshold": "auto"}, "summary": summ})
    print(summ)


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 30)
