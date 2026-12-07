"""Marker-first detection of stained cells in brightfield IHC (ihc_positive_cells objects='marker').

A per-nucleus call (segment nuclei on hematoxylin, then threshold each nucleus's DAB) works when the marker sits in
nuclei that the counterstain segmentation finds one by one. It fails for markers that fill the cell body: on the
SEA-AD NeuN slides (DAB in the soma of every neuron, faint hematoxylin, granular DAB neuropil) the hematoxylin
segmentation split somata into fragments, missed DAB-filled nuclei and turned neuropil texture into thousands of
'nuclei' (up to 27,000 per mm^2 against ~1,000 real nuclei), so positives were 2-8x the HALO truth whatever the
threshold. Here the stained cells are detected in the marker plane itself:

  1. the marker plane (DAB OD) is smoothed lightly (SMOOTH_UM) and compared with the local level of the tissue
     around it (BG_UM-wide average of the tissue, capped at its 80th percentile so cells do not raise it): candidate
     pixels are at least MARGIN_OD above that level (and above FLOOR_OD);
  2. an opening (OPEN_UM) removes processes and granules, holes are filled, touching cells are split by a
     distance-transform watershed (SPLIT_UM apart), and objects smaller than min_area_um2 (default: half the area
     of an 8 um nucleus, 25 um^2) are dropped;
  3. each candidate's peak marker OD (the maximum of the smoothed plane inside it) is its value, and its local
     tissue level is kept for the contrast rule.

The positivity threshold is set once for the batch (one stain run): 'auto' = isodata on log peak OD of all
candidates of the images, i.e. the midpoint (in log space) between the weak class (neuropil clumps, glia touched by
stain) and the stained cells. Log space makes the rule scale with the slide's overall staining, so a weakly stained
slide is not read as empty and a strongly stained one does not count its neuropil. A positive cell must also stand
out MIN_CONTRAST-fold above the tissue level around it. Cells cut by the image edge are counted with an unbiased
counting frame (those touching the bottom or right edge are left out; those touching the top or left edge are
counted), so densities from small tiles are not inflated by the cells along their borders.

Developed on SEA-AD donor H20.33.001 and the 12 eval-v1.1 donors (2026-11-27, eval/SEAAD-DIAGNOSIS.md): median
relative error of NeuN+ cells/mm^2 per layer 0.13 (per donor median over layers, median over donors) against the
HALO quantification, from > 1.0 with the per-nucleus defaults.
"""

import numpy as np
import pandas as pd
from scipy import ndimage as ndi

SMOOTH_UM = 0.5          # light smoothing of the marker plane before the threshold and the peak
BG_UM = 20.0             # width of the local tissue level (Gaussian sigma)
BG_CAP_Q = 0.8           # the local level averages tissue capped at this quantile (stained cells do not raise it)
MARGIN_OD = 0.04         # candidate pixels: this much above the local level ...
FLOOR_OD = 0.08          # ... and above this OD
OPEN_UM = 1.5            # opening radius: removes processes and DAB granules
SPLIT_UM = 4.0           # minimum distance between the centres of two touching cells
MIN_AREA_UM2 = 25.0      # half the area of an 8-um nucleus
MIN_CONTRAST = 4.0       # a positive cell's peak is at least this many times the local tissue level
CAP_CONTRAST = 8.0       # ... and a cell this many times above the typical level is positive whatever the split
DEFAULT_UM_PER_PX = 0.5  # only for images without a pixel size (sizes then assume 20x)
WEAK_STAIN_OD = 0.35     # a batch threshold below this peak OD = a weakly stained slide (development slides: 0.47-0.62
#                          typical, 0.25 on the weakest, 0.89 on the strongest)


def _disk(r):
    y, x = np.mgrid[-r:r + 1, -r:r + 1]
    return (x * x + y * y) <= r * r


def detect(plane, tissue, pixel_size_um, min_area_um2=None):
    """Candidate stained cells in one marker plane. Returns (labels, table) where table has one row per candidate:
    label, y, x, area_px, area_um2, peak (max smoothed OD), mean (mean raw OD), local_level, solidity,
    edge_counting (touches the bottom or right edge: left out by the counting frame), edge (touches any edge)."""
    from skimage.feature import peak_local_max
    from skimage.measure import regionprops_table
    from skimage.segmentation import watershed
    ps = float(pixel_size_um or DEFAULT_UM_PER_PX)
    um = lambda x: x / ps                                   # noqa: E731  (um -> px)
    min_area = float(min_area_um2 or MIN_AREA_UM2)
    empty = pd.DataFrame(columns=["label", "y", "x", "area_px", "area_um2", "peak", "mean", "local_level",
                                  "solidity", "edge_counting", "edge"])
    tis = np.ones(plane.shape, bool) if tissue is None else np.asarray(tissue, bool)
    if tis.sum() < max(100, min_area / ps ** 2):              # no tissue (a glass-only field): no cells
        return np.zeros(plane.shape, np.int32), empty
    ds = ndi.gaussian_filter(plane.astype(np.float32), max(0.5, um(SMOOTH_UM)))
    cap = float(np.quantile(ds[tis], BG_CAP_Q))
    w = ndi.gaussian_filter(tis.astype(np.float32), um(BG_UM))
    level = ndi.gaussian_filter(np.where(tis, np.minimum(ds, cap), 0).astype(np.float32), um(BG_UM)) / \
        np.maximum(w, 1e-3)
    cand = (ds > np.maximum(level + MARGIN_OD, FLOOR_OD)) & tis
    r_open = max(1, int(round(um(OPEN_UM))))
    cand = ndi.binary_opening(cand, structure=_disk(r_open))
    cand = ndi.binary_fill_holes(cand)
    lab0, k = ndi.label(cand)
    if k:
        sizes = np.bincount(lab0.ravel())
        keep = sizes >= 0.6 * min_area / ps ** 2
        keep[0] = False
        cand = keep[lab0]
    if not cand.any():
        return np.zeros(plane.shape, np.int32), empty
    dist = ndi.gaussian_filter(ndi.distance_transform_edt(cand), max(0.5, um(SMOOTH_UM)))
    cc, _ = ndi.label(cand)
    md = max(2, int(round(um(SPLIT_UM))))
    pk = peak_local_max(dist, min_distance=md, labels=cc, exclude_border=False, threshold_abs=max(1.0, um(1.0)))
    markers = np.zeros(cand.shape, np.int32)
    markers[tuple(pk.T)] = np.arange(1, len(pk) + 1)
    missing = np.setdiff1d(np.unique(cc[cand]), np.unique(cc[markers > 0]))
    if len(missing):
        for j, (y, x) in enumerate(ndi.maximum_position(dist, cc, missing)):
            markers[y, x] = len(pk) + 1 + j
    labels = watershed(-dist, markers, mask=cand)
    sizes = np.bincount(labels.ravel())
    keep = sizes >= min_area / ps ** 2
    keep[0] = False
    relab = np.zeros(len(sizes), np.int32)
    relab[keep] = np.arange(1, keep.sum() + 1)
    labels = relab[labels]
    if labels.max() == 0:
        return labels, empty
    t = pd.DataFrame(regionprops_table(labels, properties=("label", "area", "centroid", "solidity")))
    t = t.rename(columns={"centroid-0": "y", "centroid-1": "x", "area": "area_px"})
    idx = t["label"].to_numpy()
    t["area_um2"] = t["area_px"] * ps ** 2
    t["peak"] = np.asarray(ndi.maximum(ds, labels, idx), float)
    t["mean"] = np.asarray(ndi.mean(plane, labels, idx), float)
    t["local_level"] = np.asarray(ndi.mean(level, labels, idx), float)
    br = np.unique(np.concatenate([labels[-1], labels[:, -1]]))
    tl = np.unique(np.concatenate([labels[0], labels[:, 0]]))
    t["edge_counting"] = np.isin(idx, br)
    t["edge"] = t["edge_counting"] | np.isin(idx, tl)
    return labels, t[["label", "y", "x", "area_px", "area_um2", "peak", "mean", "local_level", "solidity",
                      "edge_counting", "edge"]]


def batch_threshold(peaks, levels=None):
    """'auto' threshold for a batch: isodata on log peak OD, capped at CAP_CONTRAST x the median tissue level around
    the candidates (when every candidate is a stained cell, e.g. a clean background, the split would otherwise cut
    through the stained cells; on the SEA-AD development slides the cap never binds). Returns (threshold OD,
    evidence dict)."""
    from skimage.filters import threshold_isodata
    v = np.asarray(peaks, float)
    v = v[np.isfinite(v) & (v > 0)]
    if len(v) < 4 or np.ptp(np.log(v)) == 0:
        return float("nan"), {"n_candidates": int(len(v)), "note": "too few candidate cells for an automatic split"}
    lv = np.log(v)
    t = float(np.exp(threshold_isodata(lv)))
    capped = None
    lev = np.asarray(levels if levels is not None else [], float)
    lev = lev[np.isfinite(lev) & (lev > 0)]
    if len(lev) and t > CAP_CONTRAST * float(np.median(lev)):
        capped = round(t, 4)
        t = CAP_CONTRAST * float(np.median(lev))
    lo, hi = lv[lv <= np.log(t)], lv[lv > np.log(t)]
    d = float(np.sqrt(2) * abs(hi.mean() - lo.mean()) / (np.sqrt(lo.var() + hi.var()) or 1e-12)) \
        if len(lo) >= 3 and len(hi) >= 3 else None
    ev = {"rule": "isodata on log peak OD of all candidate cells of the batch",
          "n_candidates": int(len(v)), "ashman_d_log": None if d is None else round(d, 2),
          "pct_candidates_above": round(100.0 * len(hi) / len(v), 1),
          "pct_within_20pct_of_threshold": round(100.0 * float(np.mean(np.abs(v - t) <= 0.2 * t)), 1),
          "candidate_peak_quantiles": {k: round(float(x), 3) for k, x in
                                       zip(("p10", "p25", "p50", "p75", "p90"), np.quantile(v, [.1, .25, .5, .75, .9]))}}
    if len(lev):
        ev["median_tissue_level"] = round(float(np.median(lev)), 4)
    if capped is not None:
        ev["note"] = (f"isodata ({capped}) lay above {CAP_CONTRAST:g}x the tissue level around the candidates: nearly "
                      "all candidates are stained cells, so the threshold is that cap")
    return t, ev


def call(table, threshold, min_contrast=MIN_CONTRAST):
    """Boolean positive call per candidate: peak above the threshold and min_contrast-fold above the local level."""
    if not len(table) or not np.isfinite(threshold):
        return np.zeros(len(table), bool)
    return (table["peak"].to_numpy() > threshold) & \
        (table["peak"].to_numpy() >= min_contrast * table["local_level"].to_numpy())


def nuclei_correspondence(table, labels, nuclei_objects, positive=None):
    """How the stained candidates (positive ones when `positive` is given) map onto segmented nuclei: the number
    containing no nucleus centroid, exactly one, or several. A per-nucleus call represents the stained cells only
    when most contain exactly one nucleus."""
    sel = table if positive is None else table[np.asarray(positive, bool)]
    if not len(sel) or nuclei_objects is None or not len(nuclei_objects):
        return {"cells": int(len(sel)), "with_0_nuclei": int(len(sel)), "with_1_nucleus": 0, "with_2plus_nuclei": 0}
    ys = np.clip(np.round(nuclei_objects["y"].to_numpy()).astype(int), 0, labels.shape[0] - 1)
    xs = np.clip(np.round(nuclei_objects["x"].to_numpy()).astype(int), 0, labels.shape[1] - 1)
    hit = labels[ys, xs]
    cnt = np.bincount(hit[hit > 0], minlength=int(labels.max()) + 1)
    c = cnt[sel["label"].to_numpy().astype(int)]
    return {"cells": int(len(sel)), "with_0_nuclei": int((c == 0).sum()), "with_1_nucleus": int((c == 1).sum()),
            "with_2plus_nuclei": int((c >= 2).sum())}
