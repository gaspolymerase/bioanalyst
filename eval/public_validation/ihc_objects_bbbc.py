"""Public-data validation of ihc_count_objects / ihc_measure_objects (see eval/PUBLIC-VALIDATION.md, section 4d).

BBBC005 (Broad Bioimage Benchmark Collection, synthetic SIMCEP cells, CC BY 3.0): the true cell count is in each
file name (C<count>). The in-focus images (F1) are used: 600 fields per stain, counts 1-100. Both stains of a field
are loaded as one 2-channel image (channels w1, w2). w1 is the nuclear stain (small, mostly separate objects: about
13% of the field, median diameter ~34 px) and w2 the cell-body stain (large, overlapping: ~42% of the field, ~65 px).

BBBC039 (U2OS nuclei, Hoechst, 200 fields, CC0): instance masks. Each mask PNG colours touching nuclei differently
(values 1-3 in the first channel), so an instance is a connected component of one value.

Parameters were fixed before running and are not tuned per image:
  BBBC005  ihc_count_objects(channel=w1 or w2, method='threshold', threshold='auto', within='image') with the
           object diameter estimated from each image (no diameter given), and, for the nuclei, the existing
           ihc_segment(channel='w1') for comparison.
  BBBC039  ihc_segment(channel default = the only channel), ihc_measure_objects('nuclei');
           ihc_count_objects(method='threshold', threshold='auto'). Objects are matched to truth at IoU >= 0.5.

Usage: python ihc_objects_bbbc.py [--bbbc005-limit N] [--skip039]
Data: SCRATCH/bbbc005/extracted/BBBC005_v1_images/*_F1_*.TIF and SCRATCH/bbbc039/extracted/{images,masks}
(downloaded from https://data.broadinstitute.org/bbbc/BBBC005/ and /BBBC039/; not in the repository).
"""

import argparse
import json
import re
import sys
import tempfile
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import ndimage as ndi

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _common import RESULTS, SCRATCH  # noqa: E402

from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.assays.ihc import IhcError, IhcSession  # noqa: E402

warnings.filterwarnings("ignore")
CHUNK = 40


def _stats(truth, got):
    truth, got = np.asarray(truth, float), np.asarray(got, float)
    ok = np.isfinite(got)
    missing = int((~ok).sum())
    truth, got = truth[ok], got[ok]
    pe = 100 * (got - truth) / truth
    return {"n": int(len(truth)), "not_run": missing, "median_abs_pct_error": round(float(np.median(np.abs(pe))), 2),
            "mean_pct_error": round(float(np.mean(pe)), 2), "pearson_r": round(float(np.corrcoef(truth, got)[0, 1]), 4),
            "within_5pct": round(float(np.mean(np.abs(pe) <= 5) * 100), 1)}


def bbbc005(limit=None):
    d = SCRATCH / "bbbc005" / "extracted" / "BBBC005_v1_images"
    files = sorted(d.glob("*_F1_*.TIF"))
    fields = sorted({re.sub(r"_w\d\.TIF$", "", f.name) for f in files})
    if limit:
        fields = fields[:: max(1, len(fields) // limit)][:limit]
    rows = []
    for k in range(0, len(fields), CHUNK):
        chunk = fields[k:k + CHUNK]
        paths = [d / f"{f}_w{w}.TIF" for f in chunk for w in (1, 2)]
        with tempfile.TemporaryDirectory() as tmp:
            s = IhcSession(ArtifactStore(tmp))
            s.figures = False
            s.load(paths, modality="fluorescence", flatfield="off")
            cells = s.count_objects("w1", method="threshold", threshold="auto", name="nuclei_w1")
            nuc = s.count_objects("w2", method="threshold", threshold="auto", name="cellbodies_w2")
            sg = {}
            for n in s.images:       # one at a time: ihc_segment refuses an image whose nucleus size it cannot estimate
                try:
                    sg[n] = s.segment(channel="w1", images=[n])["images"][0]["count"]
                except IhcError:
                    sg[n] = np.nan
            by = lambda res: {r["image"]: r for r in res["images"]}  # noqa: E731
            c, nn = by(cells), by(nuc)
            for n in s.images:
                true = int(re.search(r"_C(\d+)_", n).group(1))
                rows.append({"image": n, "true_count": true, "count_objects_w1_nuclei": c[n]["count"],
                             "count_objects_w2_cellbodies": nn[n]["count"], "segment_w1_nuclei": sg[n],
                             "w1_diameter_px": c[n]["diameter_px"], "w2_diameter_px": nn[n]["diameter_px"]})
        print(f"BBBC005: {min(k + CHUNK, len(fields))}/{len(fields)} fields", flush=True)
    df = pd.DataFrame(rows)
    df.to_csv(RESULTS / "ihc_objects_bbbc005.csv", index=False)
    summ = {col: _stats(df.true_count, df[col]) for col in
            ("count_objects_w1_nuclei", "count_objects_w2_cellbodies", "segment_w1_nuclei")}
    bins = pd.cut(df.true_count, [0, 25, 50, 75, 100])
    summ["by_count_bin_median_abs_pct_error"] = {
        col: {str(b): round(float(np.nanmedian(np.abs(100 * (g[col] - g.true_count) / g.true_count))), 2)
              for b, g in df.groupby(bins, observed=True)}
        for col in ("count_objects_w1_nuclei", "count_objects_w2_cellbodies", "segment_w1_nuclei")}
    return summ


def _instances(mask_png):
    from skimage.io import imread
    m = imread(mask_png)
    m = m[..., 0] if m.ndim == 3 else m
    lab = np.zeros(m.shape, np.int32)
    nxt = 0
    for v in np.unique(m):
        if v == 0:
            continue
        cc, k = ndi.label(m == v)
        lab[cc > 0] = cc[cc > 0] + nxt
        nxt += k
    return lab


def _match_iou(pred, truth, thr=0.5):
    """[(pred label, truth label, IoU)] for pairs with IoU >= thr (each a unique best match at that threshold)."""
    p, t = pred.ravel(), truth.ravel()
    both = (p > 0) & (t > 0)
    pairs, inter = np.unique(np.stack([p[both], t[both]]), axis=1, return_counts=True)
    ap = np.bincount(p, minlength=pred.max() + 1)
    at = np.bincount(t, minlength=truth.max() + 1)
    out = []
    for (a, b), i in zip(pairs.T, inter):
        iou = i / (ap[a] + at[b] - i)
        if iou >= thr:
            out.append((int(a), int(b), float(iou)))
    return out, ap, at


def bbbc039():
    d = SCRATCH / "bbbc039" / "extracted"
    imgs = sorted((d / "images").glob("*.tif"))
    rows = []
    for k in range(0, len(imgs), CHUNK):
        chunk = imgs[k:k + CHUNK]
        with tempfile.TemporaryDirectory() as tmp:
            s = IhcSession(ArtifactStore(tmp))
            s.figures = False
            s.load(chunk, modality="fluorescence", channel_names=["hoechst"], flatfield="off")
            s.segment()
            s.measure_objects("nuclei", channels=["hoechst"])
            s.count_objects("hoechst", method="threshold", threshold="auto", name="nuclei_counted")
            for p in chunk:
                n = next(n for n, im in s.images.items() if im.path == p)
                truth = _instances(d / "masks" / (p.stem + ".png"))
                row = {"image": n, "true_count": int(truth.max())}
                for key, lab in (("segment", s.seg[n]["labels"]), ("count_objects", s.objects["nuclei_counted"]["labels"][n])):
                    m, ap, at = _match_iou(lab, truth)
                    row[f"{key}_count"] = int(len(np.unique(lab)) - 1)
                    row[f"{key}_matched"] = len(m)
                    tp = len(m)
                    fp, fn = row[f"{key}_count"] - tp, row["true_count"] - tp
                    row[f"{key}_f1_iou50"] = 2 * tp / max(2 * tp + fp + fn, 1)
                    ratios = [ap[a] / at[b] for a, b, _ in m]
                    row[f"{key}_area_ratio_median"] = float(np.median(ratios)) if ratios else np.nan
                    row[f"{key}_iou_median"] = float(np.median([x[2] for x in m])) if m else np.nan
                rows.append(row)
        print(f"BBBC039: {min(k + CHUNK, len(imgs))}/{len(imgs)} fields", flush=True)
    df = pd.DataFrame(rows)
    df.to_csv(RESULTS / "ihc_objects_bbbc039.csv", index=False)
    df = df[df.true_count > 0]
    summ = {}
    for key in ("segment", "count_objects"):
        summ[key] = {**_stats(df.true_count, df[f"{key}_count"]),
                     "f1_iou50_median": round(float(df[f"{key}_f1_iou50"].median()), 3),
                     "matched_area_ratio_median": round(float(df[f"{key}_area_ratio_median"].median()), 3),
                     "matched_iou_median": round(float(df[f"{key}_iou_median"].median()), 3)}
    return summ


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bbbc005-limit", type=int, default=None)
    ap.add_argument("--skip039", action="store_true")
    a = ap.parse_args()
    RESULTS.mkdir(exist_ok=True)
    out = {"parameters": {
        "bbbc005": "count_objects(w1|w2, method='threshold', threshold='auto', within='image'), diameter estimated "
                   "per image; segment(channel='w1', the nuclear stain) for comparison; flatfield off",
        "bbbc039": "segment() + measure_objects('nuclei'); count_objects(method='threshold', threshold='auto'); "
                   "matching at IoU >= 0.5; flatfield off"}}
    out["bbbc005"] = bbbc005(a.bbbc005_limit)
    print(json.dumps(out["bbbc005"], indent=1))
    if not a.skip039:
        out["bbbc039"] = bbbc039()
    elif (RESULTS / "ihc_objects_bbbc.json").exists():   # keep the earlier BBBC039 result
        out["bbbc039"] = json.loads((RESULTS / "ihc_objects_bbbc.json").read_text()).get("bbbc039")
        print(json.dumps(out["bbbc039"], indent=1))
    (RESULTS / "ihc_objects_bbbc.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
