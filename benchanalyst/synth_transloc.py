"""Synthetic translocation screening plate (BBBC013-like) with known truth, for the flat-field correction, the
nuclear/cytoplasmic ratio readout and Z'.

One two-channel OME-TIFF per well, `<well>_field1.ome.tif` (DAPI, GFP; 12-bit in 16-bit files). Each cell is a
nucleus (DAPI) with a cytoplasm ring around it. GFP in a cell is at level c in the cytoplasm and c x r_cell in the
nucleus, where r_cell = the well's true nuclear/cytoplasmic ratio x a log-normal cell-to-cell factor (sd 0.1), and
c varies 2-fold between cells (expression level); with p_express < 1, a share of cells expresses no GFP (for
intensity-threshold tests). All emitted light (DAPI, GFP, autofluorescence) is multiplied by one illumination field
shared by every image, 1 - vignette x (r / r_corner)^2 (corners at 1 - vignette of the centre); a camera offset is
added after it; then blur, noise and 12-bit quantization.

Truth (returned, and written to <dir>_truth.csv outside the image folder): per well the true ratio, the median of
r_cell over expressing cells, cells, expressing cells; `vignette_field(size, vignette)` is the illumination.

Default plate: 6 negative-control wells (ratio 0.6), 6 positive-control wells (ratio 3.0) and an 8-point dose series
whose ratio follows a Hill curve (EC50 = dose 10, Hill 1.5) between them.
"""

from pathlib import Path

import numpy as np
import pandas as pd
from scipy import ndimage as ndi

NEG_RATIO, POS_RATIO = 0.6, 3.0
DOSES = [0.3, 1, 3, 10, 30, 100, 300, 1000]
EC50, HILL = 10.0, 1.5


def vignette_field(size, vignette):
    yy, xx = (np.mgrid[0:size, 0:size] - (size - 1) / 2) / ((size - 1) / 2)
    return 1 - vignette * (yy ** 2 + xx ** 2) / 2


def dose_ratio(dose):
    return NEG_RATIO + (POS_RATIO - NEG_RATIO) / (1 + (EC50 / dose) ** HILL)


def default_wells():
    w = {f"A{c:02d}": ("negative", NEG_RATIO, None) for c in range(1, 7)}
    w.update({f"B{c:02d}": ("positive", POS_RATIO, None) for c in range(1, 7)})
    w.update({f"C{i + 1:02d}": ("dose", dose_ratio(d), d) for i, d in enumerate(DOSES)})
    return w


def _render(rng, size, d_px, ring_px, ratio, vign, offset, p_express, bits):
    from skimage.segmentation import expand_labels
    spacing = d_px + 1.3 * ring_px
    n_target = int(0.8 * (size / spacing) ** 2)
    centers, tries = [], 0
    while len(centers) < n_target and tries < 80 * n_target:
        tries += 1
        c = rng.uniform(-d_px / 2, size + d_px / 2, 2)      # cells cut by the edge too, as in real fields
        if centers and np.min(np.hypot(*(np.asarray(centers) - c).T)) < spacing:
            continue
        centers.append(c)
    nuc = np.zeros((size, size), np.int32)
    yy, xx = np.mgrid[0:size, 0:size]
    for i, (cy, cx) in enumerate(centers):
        a, b = d_px / 2 * rng.uniform(1.0, 1.15), d_px / 2 * rng.uniform(0.85, 0.95)
        th = rng.uniform(0, np.pi)
        u = ((xx - cx) * np.cos(th) + (yy - cy) * np.sin(th)) / a
        v = (-(xx - cx) * np.sin(th) + (yy - cy) * np.cos(th)) / b
        nuc[(u ** 2 + v ** 2 < 1) & (nuc == 0)] = i + 1
    n = len(centers)
    cell = expand_labels(nuc, ring_px)
    express = rng.random(n) < p_express
    c = np.where(express, rng.uniform(0.12, 0.24, n), 0.0)
    r_cell = ratio * np.exp(rng.normal(0, 0.1, n))
    dapi_lv = np.r_[0, rng.uniform(0.35, 0.5, n)]
    gfp = np.where(nuc > 0, np.r_[0, c * r_cell][nuc], np.r_[0, c][cell])
    dapi = dapi_lv[nuc]
    auto = 0.01
    planes = []
    for sig in (dapi, gfp):
        x = ndi.gaussian_filter(sig, 1.0)
        x = offset + vign * (x + auto)
        x = x + rng.standard_normal(x.shape) * (0.002 + 0.01 * np.sqrt(np.clip(x - offset, 0, None)))
        planes.append(x)
    maxv = 2 ** bits - 1
    img = np.clip(np.round(np.stack(planes) * maxv), 0, maxv).astype(np.uint16)
    truth = {"n_cells": n, "n_express": int(express.sum()), "pct_express": 100.0 * express.mean() if n else np.nan,
             "median_cell_ratio": float(np.median(r_cell[express])) if express.any() else np.nan}
    return img, truth


def make_plate(out_dir, seed=0, wells=None, size=256, d_px=14, ring_px=8, vignette=0.5, offset=0.0,
               p_express=1.0, bits=12):
    """Write one OME-TIFF per well and return the truth table (also <out_dir>_truth.csv)."""
    import tifffile
    rng = np.random.default_rng(seed)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    wells = wells or default_wells()
    vign = vignette_field(size, vignette)
    rows = []
    for well, (role, ratio, dose) in wells.items():
        img, t = _render(rng, size, d_px, ring_px, ratio, vign, offset, p_express, bits)
        p = out / f"{well}_field1.ome.tif"
        tifffile.imwrite(p, img, photometric="minisblack",
                         metadata={"axes": "CYX", "Channel": {"Name": ["DAPI", "GFP"]}, "PhysicalSizeX": 0.65,
                                   "PhysicalSizeXUnit": "µm", "PhysicalSizeY": 0.65, "PhysicalSizeYUnit": "µm",
                                   "SignificantBits": bits})
        rows.append({"well": well, "image": f"{well}_field1", "role": role, "dose": dose, "true_ratio": ratio, **t})
    truth = pd.DataFrame(rows)
    truth.to_csv(out.parent / f"{out.name}_truth.csv", index=False)
    return truth
