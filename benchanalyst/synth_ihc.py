"""Synthetic brightfield IHC images with known nuclei, positives and stained area.

Each image is composed in optical-density space (Beer-Lambert): a tissue
region with a light hematoxylin counterstain, a few hundred hematoxylin
nuclei (elliptical, some touching), a known subset of them DAB-positive (the
positive fraction differs between images), optional DAB "plaques" (stained
area that is not a nucleus, as for amyloid-beta or GFAP), then

    RGB = I0(x, y) * 10 ** -(H * h + DAB * d)

with the hematoxylin and DAB vectors h, d of skimage's H-E-DAB matrix, a mild
illumination gradient in I0, and shot-like Gaussian noise. Images are 8-bit
RGB TIFFs with the pixel size written as TIFF resolution (pixels per cm).

Planted problems (`plant`):
  blur          one image is out of focus (Gaussian blur before the noise)
  duplicate     one image is saved a second time under another sample's name
  saturate      one image is overexposed (x1.7, clipped at 255)
  no_tissue     one image holds almost no tissue (a small fragment on glass)
  no_pixel_size the TIFFs carry no pixel size
  magnification one image is scanned at twice the magnification (half the pixel size)

Writes the images and task.md into DIR, and the ground truth to
DIR_truth.csv next to it (outside DIR, so the system under test never sees it).

Usage: python -m benchanalyst.synth_ihc --out DIR [--seed N] [--plant blur,duplicate,...]
"""

import argparse
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import ndimage as ndi

STAINS = np.array([[0.65, 0.70, 0.29],     # hematoxylin  (skimage.color.rgb_from_hed)
                   [0.07, 0.99, 0.11],     # eosin
                   [0.27, 0.57, 0.78]])    # DAB
STAINS = STAINS / np.linalg.norm(STAINS, axis=1, keepdims=True)

TASK = """# IHC quantification task

{n} brightfield images (`*.tif`, 8-bit RGB) of {marker} immunohistochemistry (DAB, brown)
with a hematoxylin counterstain (blue nuclei), from {n_samples} donors. File names are
`<donor>_roi<k>.tif`; each donor has several regions of interest. {pixel}

For each image report the number of nuclei, the number and percentage of
{marker}-positive (DAB-positive) nuclei, the density of positive cells per mm^2 of tissue,
and the percentage of tissue area that is DAB-stained. Then summarize per donor.
Write `ihc_images.csv` (one row per image) and `ihc_samples.csv` (one row per donor),
and explain any problems with the images.
"""


def _smooth_noise(rng, shape, sigma):
    z = ndi.gaussian_filter(rng.standard_normal(shape), sigma)
    return z / (z.std() + 1e-12)


def _tissue_mask(rng, shape, small=False):
    h, w = shape
    yy, xx = np.mgrid[0:h, 0:w]
    if small:
        cy, cx = rng.uniform(0.3, 0.7) * h, rng.uniform(0.3, 0.7) * w
        r = 0.11 * min(h, w)
    else:
        cy, cx = rng.uniform(0.45, 0.55) * h, rng.uniform(0.45, 0.55) * w
        r = rng.uniform(0.58, 0.68) * min(h, w)
    rr = np.hypot((yy - cy) / r, (xx - cx) / r)
    edge = 0.12 * _smooth_noise(rng, shape, 12)
    return (rr + edge) < 1.0


def _render_one(rng, size, d_px, pos_frac, n_target, plaques, small_tissue, blur, saturate):
    shape = (size, size)
    tissue = _tissue_mask(rng, shape, small=small_tissue)
    H = np.where(tissue, 0.12 * (1 + 0.25 * _smooth_noise(rng, shape, 3)), 0.0)
    D = np.where(tissue, 0.012 * (1 + 0.3 * _smooth_noise(rng, shape, 4)), 0.0)
    H = np.clip(H, 0, None)
    D = np.clip(D, 0, None)

    # DAB plaques (stained area that is not a nucleus)
    plaque_mask = np.zeros(shape, bool)
    if plaques:
        yy, xx = np.mgrid[0:size, 0:size]
        tex = _smooth_noise(rng, shape, 2.5)
        for _ in range(int(rng.integers(3, 8))):
            for _try in range(50):
                cy, cx = rng.integers(0, size, 2)
                if tissue[cy, cx]:
                    break
            r = rng.uniform(1.2, 2.5) * d_px
            blob = (np.hypot(yy - cy, xx - cx) / r + 0.15 * tex) < 1.0
            plaque_mask |= blob & tissue
        D = D + np.where(plaque_mask, rng.uniform(0.3, 0.45) * (1 + 0.15 * _smooth_noise(rng, shape, 2)), 0)
        D = ndi.gaussian_filter(D, 0.7)
    keepout = ndi.binary_dilation(plaque_mask, iterations=int(0.6 * d_px)) if plaques else plaque_mask

    # nuclei: random sequential placement with a soft exclusion distance
    ty, tx = np.nonzero(tissue & ~keepout)
    centers, radii = [], []
    attempts = 0
    while len(centers) < n_target and attempts < 40 * n_target and len(ty):
        attempts += 1
        k = rng.integers(len(ty))
        cy, cx = float(ty[k]) + rng.uniform(-0.5, 0.5), float(tx[k]) + rng.uniform(-0.5, 0.5)
        a = d_px / 2 * rng.uniform(0.95, 1.25)
        b = d_px / 2 * rng.uniform(0.7, 0.95)
        rmean = (a + b) / 2
        if centers:
            c = np.asarray(centers)
            dist = np.hypot(c[:, 0] - cy, c[:, 1] - cx)
            if np.any(dist < 0.85 * (np.asarray(radii) + rmean)):
                continue
        centers.append((cy, cx))
        radii.append(rmean)
    n = len(centers)
    positive = rng.random(n) < pos_frac
    nuc_label = np.zeros(shape, np.int32)
    dab_truth = plaque_mask.copy()
    grain = _smooth_noise(rng, shape, 1.2)
    for i, ((cy, cx), rmean) in enumerate(zip(centers, radii)):
        a = rmean * rng.uniform(1.05, 1.2)
        b = rmean * rmean / a
        th = rng.uniform(0, np.pi)
        R = int(np.ceil(a + 3))
        y0, y1 = max(0, int(cy) - R), min(size, int(cy) + R + 1)
        x0, x1 = max(0, int(cx) - R), min(size, int(cx) + R + 1)
        yy, xx = np.mgrid[y0:y1, x0:x1]
        dy, dx = yy - cy, xx - cx
        u = (dx * np.cos(th) + dy * np.sin(th)) / a
        v = (-dx * np.sin(th) + dy * np.cos(th)) / b
        rho = np.sqrt(u ** 2 + v ** 2)
        prof = np.clip((1.0 - rho) / 0.18, 0, 1)     # soft 1-2 px edge
        inside = rho < 0.92
        nuc_label[y0:y1, x0:x1][inside] = i + 1
        g = 1 + 0.12 * grain[y0:y1, x0:x1]
        if positive[i]:
            h0, d0 = rng.uniform(0.3, 0.5), rng.uniform(0.35, 0.75)
            D[y0:y1, x0:x1] = np.maximum(D[y0:y1, x0:x1], d0 * prof * g)
            dab_truth[y0:y1, x0:x1] |= inside
        else:
            h0 = rng.uniform(0.55, 0.85)
        H[y0:y1, x0:x1] = np.maximum(H[y0:y1, x0:x1], h0 * prof * g)

    od = H[..., None] * STAINS[0] + D[..., None] * STAINS[2]
    yy, xx = np.mgrid[0:size, 0:size] / size
    ang = rng.uniform(0, 2 * np.pi)
    grad = 1 - 0.045 * (0.5 + 0.5 * ((xx - 0.5) * np.cos(ang) + (yy - 0.5) * np.sin(ang)) * 2)
    I0 = 242 * grad
    rgb = I0[..., None] * 10 ** (-od)
    if blur:
        rgb = ndi.gaussian_filter(rgb, sigma=(3.0, 3.0, 0))
    if saturate:
        rgb = rgb * 1.7
    rgb = rgb + rng.standard_normal(rgb.shape) * (0.25 * np.sqrt(np.clip(rgb, 1, None)) + 0.5)
    img = np.clip(np.round(rgb), 0, 255).astype(np.uint8)

    n_pos = int(positive.sum())
    truth = {"n_nuclei": n, "n_positive": n_pos,
             "pct_positive": 100.0 * n_pos / n if n else float("nan"),
             "tissue_fraction": float(tissue.mean()),
             "tissue_area_px": int(tissue.sum()),
             "dab_area_pct": 100.0 * float((dab_truth & tissue).sum()) / max(int(tissue.sum()), 1),
             "nucleus_diameter_px": float(d_px)}
    return img, truth


def make_images(out_dir, seed=0, n_images=6, plant=(), size=512, pixel_size_um=0.5, n_samples=3,
                nucleus_diameter_um=7.5, plaques=True, marker="NeuN"):
    """Write n_images TIFFs (+ task.md) into out_dir and the truth to <out_dir>_truth.csv."""
    rng = np.random.default_rng(seed)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    plant = set(plant)
    per = int(np.ceil(n_images / n_samples))
    names = [(f"D{s + 1:02d}", f"D{s + 1:02d}_roi{k + 1}") for s in range(n_samples) for k in range(per)][:n_images]
    # which image carries each planted problem (distinct images)
    order = list(rng.permutation(n_images))
    slots = {}
    for p in ("blur", "saturate", "no_tissue", "magnification"):
        if p in plant and order:
            slots[order.pop()] = p
    rows = []
    for i, (sample, name) in enumerate(names):
        prob = slots.get(i, "")
        ps = pixel_size_um / 2 if prob == "magnification" else pixel_size_um
        d_px = nucleus_diameter_um / ps
        pos_frac = float(rng.uniform(0.12, 0.6))
        dens = rng.uniform(0.16, 0.2)                 # nuclei per (diameter px)^2 of tissue
        n_target = int(dens * (size / d_px) ** 2 * (0.12 if prob == "no_tissue" else 1.0) * 1.4)
        img, t = _render_one(rng, size, d_px, pos_frac, n_target, plaques,
                             small_tissue=prob == "no_tissue", blur=prob == "blur",
                             saturate=prob == "saturate")
        path = out / f"{name}.tif"
        _write_tif(path, img, None if "no_pixel_size" in plant else ps)
        rows.append({"image": name, "sample": sample, "file": path.name, "pixel_size_um": ps,
                     "planted": prob, "duplicate_of": "", **t,
                     "tissue_area_mm2": t["tissue_area_px"] * ps ** 2 / 1e6,
                     "positive_per_mm2": t["n_positive"] / (t["tissue_area_px"] * ps ** 2 / 1e6)})
    if "duplicate" in plant and len(rows) >= 2:
        src = next((r for r in rows if not r["planted"]), rows[0])   # a clean image
        last = names[-1][0]
        k = sum(r["sample"] == last for r in rows) + 1
        dup = f"{last}_roi{k}"
        shutil.copy(out / src["file"], out / f"{dup}.tif")
        rows.append({**src, "image": dup, "sample": last, "file": f"{dup}.tif", "planted": "duplicate",
                     "duplicate_of": src["image"]})
    pixel = ("Pixel size is stored in the TIFF resolution tags." if "no_pixel_size" not in plant else
             f"The scanner pixel size is {pixel_size_um} um per pixel (not stored in the files).")
    (out / "task.md").write_text(TASK.format(n=len(rows), marker=marker, n_samples=n_samples, pixel=pixel))
    truth = pd.DataFrame(rows)
    truth.to_csv(truth_path(out), index=False)
    return truth


def _write_tif(path, img, pixel_size_um):
    import tifffile
    if pixel_size_um:
        ppcm = 1e4 / pixel_size_um
        tifffile.imwrite(path, img, photometric="rgb", resolution=(ppcm, ppcm), resolutionunit="CENTIMETER")
    else:
        tifffile.imwrite(path, img, photometric="rgb")


def truth_path(task_dir):
    task_dir = Path(task_dir)
    return task_dir.parent / f"{task_dir.name}_truth.csv"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--images", type=int, default=6)
    ap.add_argument("--plant", default="")
    args = ap.parse_args()
    t = make_images(args.out, args.seed, args.images, [p for p in args.plant.split(",") if p])
    print(t[["image", "sample", "planted", "n_nuclei", "n_positive", "pct_positive", "dab_area_pct"]])


if __name__ == "__main__":
    main()
