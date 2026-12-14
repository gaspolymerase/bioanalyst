"""Calcium-imaging ROI detection (benchanalyst/assays/calcium.py) on Neurofinder training data with manual ROI
annotations (CodeNeuro Neurofinder challenge; two-photon GCaMP6 movies, labels in regions/regions.json).

What is checked: the ROIs that calcium_detect_rois finds against the annotated regions, as recall and precision at
two matching rules: Neurofinder's own (one-to-one, centroids within 5 px) and one-to-one IoU >= 0.3 / >= 0.5. Motion
correction, traces and events run too (their numbers are in the result table), but Neurofinder has no event truth.

Size limits (shared laptop): the movie is converted once from the zip to one uncompressed OME-TIFF (TYX, uint16, frame
rate and pixel size in the metadata), the zip is then deleted, and BenchAnalyst reads it memory-mapped, one 256 x 256
quadrant at a time at full resolution and all frames (about 0.8 GB float32 per quadrant).

Parameters, fixed on 2026-12-02 BEFORE the first run on Neurofinder (the module defaults were set on synthetic movies):
  frame rate   from info.json (rate-hz), given to calcium_load
  pixel size   1 / pixels-per-micron from info.json, given to calcium_load
  diameter     12 um (the module's default soma size; layer 2/3 cortical somata are roughly 10-15 um), not fitted
  detection    calcium_detect_rois(method='correlation', cell_diameter_um=12, threshold='auto'), every other default;
               a second arm with method='mean' (mean image), same diameter
  matching     neurofinder rule: one-to-one by centroid distance <= 5 px (greedy, closest first); IoU >= 0.3 and
               >= 0.5 (greedy, highest IoU first). An annotated region counts in a quadrant when its centroid lies in
               the quadrant's analysed (motion-valid) area; detected ROIs likewise.

Runs (2026-12-02):
  run 1  the parameters above, the module as committed in 392b796d: motion correction failed on 61 blank (all-zero)
         frames (2179-2240) of 00.00 (shifts up to 63 px), so the motion-valid area shrank and only 144 of the 330
         annotated regions were scored. Results kept as results/calcium_neurofinder_run1.{csv,json}.
  run 2  after adding the blank-frame check (frames replaced by the mean image and left out of rates; a new finding)
         and a guard against isolated registration failures. No ROI parameter changed. results/calcium_neurofinder.*

  run 4  (2026-12-13) a third arm, method='cellpose' (Cellpose-SAM on the mean and correlation images, the stated 12 um;
         PROTOCOL.md 2026-12-13): --methods correlation,mean,cellpose. Run folders go to $CALCIUM_RUNS when set.

Usage: PYTHONPATH=. python eval/public_validation/calcium_neurofinder.py [--methods m1,m2] [set ...]
(default: 00.00, correlation and mean)
"""

import json
import os
import shutil
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import save  # noqa: E402

from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.assays.calcium import CalciumSession  # noqa: E402

ROOT = Path.home() / "Code" / "cs2680-scratch" / "public-calcium"
URL = "https://s3.amazonaws.com/neuro.datasets/challenges/neurofinder/neurofinder.{s}.zip"
DIAMETER_UM = 12.0
QUAD = 256
RUNS = Path(os.environ["CALCIUM_RUNS"]) if os.environ.get("CALCIUM_RUNS") else ROOT / "runs"


def fetch_and_convert(s):
    """The movie as one OME-TIFF and the annotations; the zip is deleted after conversion (disk limit)."""
    d = ROOT / f"nf{s.replace('.', '')}"
    d.mkdir(parents=True, exist_ok=True)
    movie, regions, info = d / f"neurofinder.{s}.ome.tif", d / "regions.json", d / "info.json"
    if movie.exists() and regions.exists() and info.exists():
        return movie, json.loads(regions.read_text()), json.loads(info.read_text())
    z = d / f"neurofinder.{s}.zip"
    if not z.exists():
        req = urllib.request.Request(URL.format(s=s), headers={"User-Agent": "Mozilla/5.0 (BenchAnalyst validation)"})
        with urllib.request.urlopen(req, timeout=3600) as r, open(z, "wb") as f:
            shutil.copyfileobj(r, f)
    import tifffile
    with zipfile.ZipFile(z) as zf:
        names = sorted(n for n in zf.namelist() if "/images/" in n and n.endswith((".tiff", ".tif")))
        regions.write_bytes(zf.read(f"neurofinder.{s}/regions/regions.json"))
        info.write_bytes(zf.read(f"neurofinder.{s}/info.json"))
        meta = json.loads(info.read_text())
        first = tifffile.imread(zf.open(names[0]))
        Y, X = first.shape

        def frames():
            for n in names:
                yield np.asarray(tifffile.imread(zf.open(n)), np.uint16)
        px = 1.0 / float(meta["pixels-per-micron"])
        tifffile.imwrite(movie, frames(), shape=(len(names), Y, X), dtype=np.uint16, ome=True,
                         metadata={"axes": "TYX", "TimeIncrement": 1.0 / float(meta["rate-hz"]),
                                   "TimeIncrementUnit": "s", "PhysicalSizeX": px, "PhysicalSizeY": px,
                                   "PhysicalSizeXUnit": "µm", "PhysicalSizeYUnit": "µm"})
    z.unlink()
    return movie, json.loads(regions.read_text()), json.loads(info.read_text())


def masks_from_regions(regions, shape):
    out = []
    for r in regions:
        c = np.asarray(r["coordinates"], int)
        c = c[(c[:, 0] >= 0) & (c[:, 0] < shape[0]) & (c[:, 1] >= 0) & (c[:, 1] < shape[1])]
        if len(c):
            out.append(c)
    return out


def match_centroids(a, b, thr=5.0):
    """Greedy one-to-one matching of centroid lists (closest pairs first) within thr px."""
    if not len(a) or not len(b):
        return []
    d = np.hypot(a[:, None, 0] - b[None, :, 0], a[:, None, 1] - b[None, :, 1])
    pairs = sorted((d[i, j], i, j) for i, j in zip(*np.where(d <= thr)))
    ua, ub, out = set(), set(), []
    for v, i, j in pairs:
        if i in ua or j in ub:
            continue
        ua.add(i)
        ub.add(j)
        out.append((i, j, v))
    return out


def match_iou(true_masks, labels, thr):
    """true_masks: list of (N_i, 2) pixel arrays; labels: label image. Greedy one-to-one by IoU."""
    area_l = np.bincount(labels.ravel())
    pairs = []
    for i, c in enumerate(true_masks):
        lv = labels[c[:, 0], c[:, 1]]
        ids, cnt = np.unique(lv[lv > 0], return_counts=True)
        for j, inter in zip(ids, cnt):
            u = len(c) + area_l[j] - inter
            v = inter / u if u else 0
            if v >= thr:
                pairs.append((v, i, int(j)))
    pairs.sort(reverse=True)
    ut, ul, out = set(), set(), []
    for v, i, j in pairs:
        if i in ut or j in ul:
            continue
        ut.add(i)
        ul.add(j)
        out.append((i, j, v))
    return out


def run_set(s, methods=("correlation", "mean")):
    movie, regions, info = fetch_and_convert(s)
    import tifffile
    with tifffile.TiffFile(movie) as t:
        T, Y, X = t.series[0].shape
    true_all = masks_from_regions(regions, (Y, X))
    rows = []
    for method in methods:
        for y0 in range(0, Y, QUAD):
            for x0 in range(0, X, QUAD):
                t0 = time.time()
                run = RUNS / f"{s}_{method}_{y0}_{x0}"
                shutil.rmtree(run, ignore_errors=True)
                sess = CalciumSession(ArtifactStore(run), movie.parent)
                sess.figures = False
                sess.load([movie], frame_rate_hz=float(info["rate-hz"]),
                          pixel_size_um=1.0 / float(info["pixels-per-micron"]), crop=[y0, y0 + QUAD, x0, x0 + QUAD])
                sess.motion_correct()
                sess.detect_rois(method=method, cell_diameter_um=DIAMETER_UM)
                m = next(iter(sess.movies.values()))
                sess.traces()
                ev = sess.events()["movies"][0]
                valid = m.valid
                lab = m.labels
                # annotated regions in this quadrant's analysed area, in quadrant coordinates
                tm = []
                for c in true_all:
                    cc = c - [y0, x0]
                    inq = (cc[:, 0] >= 0) & (cc[:, 0] < QUAD) & (cc[:, 1] >= 0) & (cc[:, 1] < QUAD)
                    if not inq.any():
                        continue
                    cy, cx = cc.mean(0)
                    if 0 <= cy < QUAD and 0 <= cx < QUAD and valid[int(cy), int(cx)]:
                        tm.append(cc[inq])
                tcent = np.array([c.mean(0) for c in tm]) if tm else np.zeros((0, 2))
                det = m.rois[["y", "x"]].to_numpy(float) if len(m.rois) else np.zeros((0, 2))
                mc = match_centroids(tcent, det, 5.0)
                unfl = (m.rois["flags"] == "").to_numpy() if len(m.rois) else np.zeros(0, bool)
                mc_unfl = match_centroids(tcent, det[unfl], 5.0) if unfl.any() else []
                m3 = match_iou(tm, lab, 0.3)
                m5 = match_iou(tm, lab, 0.5)
                # how many annotated regions have a correlation-image value above the detection threshold
                cim = m.corr_img
                thr = float(np.median(cim[valid]) + 3 * 1.4826 * np.median(np.abs(cim[valid] - np.median(cim[valid]))))
                tvals = np.array([cim[c[:, 0], c[:, 1]].mean() for c in tm]) if tm else np.zeros(0)
                rows.append({"set": s, "method": method, "quadrant": f"{y0},{x0}", "frames": int(T),
                             "true": len(tm), "found": len(det), "tp_centroid5": len(mc), "tp_iou03": len(m3),
                             "tp_iou05": len(m5), "max_shift_px": round(m.qc["motion"]["max_shift_px"], 2),
                             "events": ev["events"], "active_pct": ev["fraction_active_pct"],
                             "true_mean_corr_above_threshold_pct": round(100 * float((tvals > thr).mean()), 1)
                             if len(tvals) else None,
                             "flagged_not_cells": int((m.rois["flags"] != "").sum()) if len(m.rois) else 0,
                             "found_unflagged": int(unfl.sum()), "tp_centroid5_unflagged": len(mc_unfl),
                             "blank_frames": len(getattr(m, "blank_frames", []) or []),
                             "seconds": round(time.time() - t0, 1)})
                print(rows[-1], flush=True)
                shutil.rmtree(run, ignore_errors=True)
    return pd.DataFrame(rows)


def summarize(df):
    out = {}
    for (s, method), g in df.groupby(["set", "method"]):
        t, f = int(g.true.sum()), int(g.found.sum())
        rec = {}
        for k in ("tp_centroid5", "tp_iou03", "tp_iou05"):
            tp = int(g[k].sum())
            r, p = tp / t if t else 0, tp / f if f else 0
            rec[k] = {"tp": tp, "recall": round(r, 3), "precision": round(p, 3),
                      "f1": round(2 * r * p / (r + p), 3) if r + p else 0}
        fu, tu = int(g.found_unflagged.sum()), int(g.tp_centroid5_unflagged.sum())
        rec["unflagged_centroid5"] = {"found": fu, "tp": tu, "recall": round(tu / t, 3) if t else 0,
                                      "precision": round(tu / fu, 3) if fu else 0}
        out[f"{s}/{method}"] = {"true": t, "found": f, **rec, "seconds": float(g.seconds.sum())}
    return out


if __name__ == "__main__":
    args = sys.argv[1:]
    methods = ("correlation", "mean")
    if args[:1] == ["--methods"]:
        methods, args = tuple(args[1].split(",")), args[2:]
    sets = args or ["00.00"]
    frames = [run_set(s, methods) for s in sets]
    df = pd.concat(frames, ignore_index=True)
    summ = summarize(df)
    print(json.dumps(summ, indent=1))
    save("calcium_neurofinder", df=df, obj=summ)
