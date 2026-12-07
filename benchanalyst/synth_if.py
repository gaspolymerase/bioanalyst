"""Synthetic multichannel immunofluorescence (IF) images with known per-cell positivity and colocalization.

Each field is a cell culture / tissue-like layer of cells: elliptical nuclei (DAPI) and a cell body
around each nucleus (the nucleus grown by ring_um without overlapping its neighbours). A known
subset of cells expresses GFP, another RFP (RFP is more likely in GFP+ cells, so double-positives
are enriched); both markers are mostly cytoplasmic and share part of a sub-cellular texture, so
their pixel-level colocalization is known from the noise-free images. Acquisition adds a camera
offset, a little autofluorescence, optical blur and shot-like noise, then quantizes to the bit depth.

Truth per field: cells, GFP+, RFP+, the four GFP/RFP combinations, Pearson's r and Manders' M1/M2
of GFP and RFP computed on the noise-free images inside cells (M1 = share of GFP signal where RFP is
present, M2 the reverse). Two single-stained controls (ctrl_GFP_only, ctrl_RFP_only) are written
too: they are what a bleed-through check needs.

Planted problems (`plant`):
  saturated_channel   one field's GFP exposure is 4x too long: GFP clips at the camera maximum
  bleed_through       GFP leaks into the RFP channel at 35% (a filter-set problem: every field and
                      the GFP-only control show it), so GFP+ RFP- cells look double-positive
  uneven_illumination one field is vignetted (corners at ~40% of the centre)
  blur                one field is out of focus
  low_signal          one field's RFP signal is ~6% of normal (failed stain / exposure)

layout: 'ome' (one OME-TIFF per field with channel names and pixel size), 'per_channel'
(<field>_DAPI.tif, <field>_GFP.tif, <field>_RFP.tif, ImageJ pixel size) or 'channels_last'
(one Y,X,C TIFF per field with no channel names; pixel size as TIFF resolution).

Writes the images and task.md into DIR and the truth to DIR_truth.csv next to it (outside DIR).

Usage: python -m benchanalyst.synth_if --out DIR [--seed N] [--plant saturated_channel,...]
"""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import ndimage as ndi

CHANNELS = ["DAPI", "GFP", "RFP"]
BLEED = 0.35
TRUTH_EPS = 0.02          # noise-free intensity above which a marker counts as present (truth Manders)

TASK = """# Immunofluorescence quantification task

{n} fields of a GFP/RFP reporter co-culture, three channels: DAPI (nuclei), GFP and RFP (both
cytoplasmic), {bits}-bit, from {n_samples} wells. {files} {pixel}
Two single-stained controls (`ctrl_GFP_only`, `ctrl_RFP_only`) were imaged with the same settings to
check bleed-through; they are controls, not samples.

For each field, count the cells (nuclei) and the GFP+, RFP+ and GFP+ RFP+ (double-positive) cells,
as counts and percentages of all cells, and measure the colocalization of GFP and RFP inside cells
(Pearson's r, and Manders' M1/M2 with Costes automatic thresholds, saturated pixels excluded).
Write `if_fields.csv` with columns `image,sample,cells,gfp_pos_pct,rfp_pos_pct,double_pos_count,double_pos_pct,pearson_r,manders_m1,manders_m2`
(one row per field), and explain any problems with the images.
"""


def _smooth_noise(rng, shape, sigma):
    z = ndi.gaussian_filter(rng.standard_normal(shape), sigma)
    return z / (z.std() + 1e-12)


def _cells(rng, size, d_px, ring_px, density):
    """Nucleus labels (soft-edged profile too) and cell labels for one field."""
    from skimage.segmentation import expand_labels
    shape = (size, size)
    spacing = d_px + 1.2 * ring_px
    n_target = int(density * (size / spacing) ** 2)
    centers, attempts = [], 0
    while len(centers) < n_target and attempts < 60 * n_target:
        attempts += 1
        c = rng.uniform(d_px / 2, size - d_px / 2, 2)
        if centers and np.min(np.hypot(*(np.asarray(centers) - c).T)) < spacing:
            continue
        centers.append(c)
    nuc = np.zeros(shape, np.int32)
    prof = np.zeros(shape, np.float32)
    for i, (cy, cx) in enumerate(centers):
        a = d_px / 2 * rng.uniform(1.0, 1.2)
        b = d_px / 2 * rng.uniform(0.8, 0.95)
        th = rng.uniform(0, np.pi)
        R = int(np.ceil(a + 3))
        y0, y1 = max(0, int(cy) - R), min(size, int(cy) + R + 1)
        x0, x1 = max(0, int(cx) - R), min(size, int(cx) + R + 1)
        yy, xx = np.mgrid[y0:y1, x0:x1]
        dy, dx = yy - cy, xx - cx
        u = (dx * np.cos(th) + dy * np.sin(th)) / a
        v = (-dx * np.sin(th) + dy * np.cos(th)) / b
        rho = np.sqrt(u ** 2 + v ** 2)
        inside = rho < 1.0
        nuc[y0:y1, x0:x1][inside] = i + 1
        prof[y0:y1, x0:x1] = np.maximum(prof[y0:y1, x0:x1], np.clip((1.0 - rho) / 0.2, 0, 1))
    cell = expand_labels(nuc, ring_px)
    return nuc, prof, cell, len(centers)


def _render(rng, size, d_px, ring_px, p_gfp, q_rfp_given_gfp, q_rfp_given_neg, prob, bleed, bits,
            density=0.85, only=None):
    nuc, prof, cell, n = _cells(rng, size, d_px, ring_px, density)
    shape = (size, size)
    if only == "GFP":
        gfp_pos, rfp_pos = rng.random(n) < 0.5, np.zeros(n, bool)
    elif only == "RFP":
        gfp_pos, rfp_pos = np.zeros(n, bool), rng.random(n) < 0.5
    else:
        gfp_pos = rng.random(n) < p_gfp
        rfp_pos = np.where(gfp_pos, rng.random(n) < q_rfp_given_gfp, rng.random(n) < q_rfp_given_neg)
    dapi_i = np.r_[0, rng.uniform(0.35, 0.55, n)]
    g_i = np.r_[0, np.where(gfp_pos, rng.uniform(0.25, 0.5, n), 0.0)]
    r_i = np.r_[0, np.where(rfp_pos, rng.uniform(0.25, 0.5, n), 0.0)]
    s_shared, s_g, s_r = (_smooth_noise(rng, shape, 1.5) for _ in range(3))
    tex_g = np.clip(1 + 0.35 * (0.8 * s_shared + 0.6 * s_g), 0.2, None)
    tex_r = np.clip(1 + 0.35 * (0.8 * s_shared + 0.6 * s_r), 0.2, None)
    in_cell = cell > 0
    in_nuc = nuc > 0
    comp = np.where(in_nuc, 0.3, np.where(in_cell, 1.0, 0.0))   # markers mostly cytoplasmic
    dapi = dapi_i[nuc] * prof * (1 + 0.1 * _smooth_noise(rng, shape, 1.0))
    gfp = g_i[cell] * comp * tex_g
    rfp = r_i[cell] * comp * tex_r
    psf = 0.8 if prob != "blur" else 3.0
    dapi0, gfp0, rfp0 = (ndi.gaussian_filter(x, 0.8) for x in (dapi, gfp, rfp))     # truth: normal optics
    dapi, gfp, rfp = (ndi.gaussian_filter(x, psf) for x in (dapi, gfp, rfp))

    # truth colocalization (noise-free, normal optics, inside cells)
    m = in_cell
    gv, rv = gfp0[m], rfp0[m]
    pear = float(np.corrcoef(gv, rv)[0, 1]) if gv.std() > 0 and rv.std() > 0 else float("nan")
    m1 = float(gv[rv > TRUTH_EPS].sum() / gv.sum()) if gv.sum() > 0 else float("nan")
    m2 = float(rv[gv > TRUTH_EPS].sum() / rv.sum()) if rv.sum() > 0 else float("nan")

    # acquisition
    if prob == "saturated_channel":
        gfp = gfp * 4.0
    if prob == "low_signal":
        rfp = rfp * 0.06
    rfp_obs = rfp + bleed * gfp
    yy, xx = (np.mgrid[0:size, 0:size] - (size - 1) / 2) / ((size - 1) / 2)
    vign = 1 - 0.6 * (yy ** 2 + xx ** 2) / 2 if prob == "uneven_illumination" else np.ones(shape)
    offset = 0.03
    stack = []
    for sig in (dapi, gfp, rfp_obs):
        auto = 0.008 * (1 + 0.5 * _smooth_noise(rng, shape, 20))
        v = offset + vign * (sig + auto)
        v = v + rng.standard_normal(shape) * (0.002 + 0.015 * np.sqrt(np.clip(v - offset, 0, None)))
        stack.append(v)
    maxv = 2 ** bits - 1
    img = np.clip(np.round(np.stack(stack) * maxv), 0, maxv).astype(np.uint8 if bits <= 8 else np.uint16)

    both = gfp_pos & rfp_pos
    truth = {"n_cells": n, "n_gfp_pos": int(gfp_pos.sum()), "n_rfp_pos": int(rfp_pos.sum()),
             "n_gfp_pos_rfp_pos": int(both.sum()), "n_gfp_pos_rfp_neg": int((gfp_pos & ~rfp_pos).sum()),
             "n_gfp_neg_rfp_pos": int((~gfp_pos & rfp_pos).sum()), "n_gfp_neg_rfp_neg": int((~gfp_pos & ~rfp_pos).sum()),
             "pearson_gfp_rfp": pear, "manders_m1": m1, "manders_m2": m2}
    for k in ("gfp_pos", "rfp_pos", "gfp_pos_rfp_pos", "gfp_pos_rfp_neg"):
        truth[f"pct_{k}"] = 100.0 * truth[f"n_{k}"] / n if n else float("nan")
    return img, truth


def make_if_images(out_dir, seed=0, n_images=6, n_samples=3, plant=(), size=384, pixel_size_um=0.65,
                   nucleus_diameter_um=9.0, ring_um=4.0, bits=16, layout="ome", controls=True):
    """Write n_images fields (+ controls, + task.md) into out_dir and the truth to <out_dir>_truth.csv."""
    rng = np.random.default_rng(seed)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    plant = set(plant)
    d_px = nucleus_diameter_um / pixel_size_um
    ring_px = int(round(ring_um / pixel_size_um))
    bleed = BLEED if "bleed_through" in plant else 0.0
    per = int(np.ceil(n_images / n_samples))
    names = [(f"W{s + 1:02d}", f"W{s + 1:02d}_field{k + 1}") for s in range(n_samples) for k in range(per)][:n_images]
    order = list(rng.permutation(n_images))
    slots = {}
    for p in ("saturated_channel", "uneven_illumination", "blur", "low_signal"):
        if p in plant and order:
            slots[order.pop()] = p
    rows = []
    jobs = [(sample, name, slots.get(i, ""), None) for i, (sample, name) in enumerate(names)]
    if controls:
        jobs += [("ctrl_GFP_only", "ctrl_GFP_only", "", "GFP"), ("ctrl_RFP_only", "ctrl_RFP_only", "", "RFP")]
    for sample, name, prob, only in jobs:
        p_gfp = float(rng.uniform(0.3, 0.6))
        img, t = _render(rng, size, d_px, ring_px, p_gfp, float(rng.uniform(0.55, 0.8)), float(rng.uniform(0.1, 0.3)),
                         prob, bleed, bits, only=only)
        files = _write(out, name, img, pixel_size_um, layout, bits)
        area = size * size * pixel_size_um ** 2 / 1e6
        rows.append({"image": name, "sample": sample, "files": ";".join(files), "planted": prob,
                     "bleed_through": bleed, "control_for": only or "", "pixel_size_um": pixel_size_um,
                     "nucleus_diameter_um": nucleus_diameter_um, "ring_um": ring_um, "ring_px": ring_px,
                     "field_area_mm2": area, **t,
                     "gfp_pos_per_mm2": t["n_gfp_pos"] / area, "gfp_pos_rfp_pos_per_mm2": t["n_gfp_pos_rfp_pos"] / area})
    files_txt = {"ome": "Files are `<well>_field<k>.ome.tif` (OME-TIFF with channel names).",
                 "per_channel": "Each field is three files, `<well>_field<k>_DAPI.tif`, `..._GFP.tif`, `..._RFP.tif`.",
                 "channels_last": "Files are `<well>_field<k>.tif`, channels in the order DAPI, GFP, RFP."}[layout]
    pixel = (f"The pixel size is {pixel_size_um} um." if layout == "channels_last"
             else "The pixel size is stored in the files.")
    (out / "task.md").write_text(TASK.format(n=n_images, bits=bits, n_samples=n_samples, files=files_txt, pixel=pixel))
    truth = pd.DataFrame(rows)
    truth.to_csv(truth_path(out), index=False)
    return truth


def _write(out, name, img, ps, layout, bits):
    import tifffile
    if layout == "ome":
        p = out / f"{name}.ome.tif"
        tifffile.imwrite(p, img, photometric="minisblack",
                         metadata={"axes": "CYX", "Channel": {"Name": CHANNELS}, "PhysicalSizeX": ps,
                                   "PhysicalSizeXUnit": "µm", "PhysicalSizeY": ps, "PhysicalSizeYUnit": "µm",
                                   "SignificantBits": bits})
        return [p.name]
    if layout == "per_channel":
        files = []
        for ch, plane in zip(CHANNELS, img):
            p = out / f"{name}_{ch}.tif"
            tifffile.imwrite(p, plane, imagej=True, resolution=(1 / ps, 1 / ps), metadata={"unit": "um"})
            files.append(p.name)
        return files
    if layout == "channels_last":
        p = out / f"{name}.tif"
        ppcm = 1e4 / ps
        tifffile.imwrite(p, np.moveaxis(img, 0, -1), photometric="rgb", resolution=(ppcm, ppcm),
                         resolutionunit="CENTIMETER")
        return [p.name]
    raise ValueError(f"unknown layout {layout!r}")


def truth_path(task_dir):
    task_dir = Path(task_dir)
    return task_dir.parent / f"{task_dir.name}_truth.csv"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--images", type=int, default=6)
    ap.add_argument("--plant", default="")
    ap.add_argument("--layout", default="ome", choices=["ome", "per_channel", "channels_last"])
    ap.add_argument("--bits", type=int, default=16)
    args = ap.parse_args()
    t = make_if_images(args.out, args.seed, args.images, plant=[p for p in args.plant.split(",") if p],
                       layout=args.layout, bits=args.bits)
    print(t[["image", "planted", "n_cells", "pct_gfp_pos", "pct_rfp_pos", "n_gfp_pos_rfp_pos", "pearson_gfp_rfp",
             "manders_m1", "manders_m2"]])


if __name__ == "__main__":
    main()
