"""Synthetic images with a known number of objects, for ihc_count_objects / ihc_measure_objects / ihc_split_channels.

Two kinds of images, each with exact ground truth:

fluorescence (`make_fluor_puncta`): 3-channel 16-bit OME-TIFFs (12 significant bits) with channels
  DAPI    N nuclei (filled ellipses, soft 1-px edge), well separated or moderately touching;
  SPOTS   a known number of puncta per nucleus (Gaussian spots, sigma 1.2 px, i.e. a LoG diameter of
          about 3.4 px) inside the nucleus, plus a few puncta outside every nucleus;
  MARKER  each nucleus filled at its own known level (for per-object intensity / CTCF);
  background 100 counts in every channel, Gaussian read noise and shot noise.

brightfield (`make_bf_blobs`): 8-bit RGB TIFFs composed in optical density (Beer-Lambert) with skimage's
  H-E-DAB vectors: light hematoxylin tissue everywhere, hematoxylin-only nuclei as distractors, and a known
  number of DAB blobs (discs of known radius, flat OD with a soft edge), separated or moderately touching.

Truth per image and per object (area in px, from the same mask that is rendered) is returned and written next to
the output folder as <DIR>_truth_images.csv and <DIR>_truth_objects.csv (outside DIR).
"""

from pathlib import Path

import numpy as np
import pandas as pd
from scipy import ndimage as ndi

from .synth_ihc import STAINS

CHANNELS = ["DAPI", "SPOTS", "MARKER"]
SPOT_SIGMA = 1.2


def _place(rng, n, radius_fn, size, sep, margin, avoid=None, tries=4000):
    """Random sequential placement: centres at least sep * (r_i + r_j) apart. Returns [(cy, cx, r)]."""
    out = []
    t = 0
    while len(out) < n and t < tries * max(n, 1):
        t += 1
        r = radius_fn()
        cy, cx = rng.uniform(margin + r, size - margin - r, 2)
        if avoid is not None and avoid[int(cy), int(cx)]:
            continue
        if out:
            c = np.asarray(out)
            d = np.hypot(c[:, 0] - cy, c[:, 1] - cx)
            if np.any(d < sep * (c[:, 2] + r)):
                continue
        out.append((cy, cx, r))
    return out


def _ellipse(shape, cy, cx, a, b, th):
    """(mask of rho < 1, soft profile 0..1 with a ~1 px edge) of an ellipse."""
    yy, xx = np.mgrid[0:shape[0], 0:shape[1]]
    dy, dx = yy - cy, xx - cx
    u = (dx * np.cos(th) + dy * np.sin(th)) / a
    v = (-dx * np.sin(th) + dy * np.cos(th)) / b
    rho = np.sqrt(u * u + v * v)
    edge = 1.0 / min(a, b)                                # ~1 px soft edge
    prof = np.clip((1.0 - rho) / edge + 0.5, 0, 1)
    return rho < 1.0, prof


def _noise(rng, x, read_sd=12.0, gain=0.25):
    return x + rng.standard_normal(x.shape) * np.sqrt(read_sd ** 2 + gain * np.clip(x, 0, None))


def make_fluor_puncta(out_dir, seed=0, n_images=4, n_nuclei=30, size=512, pixel_size_um=0.325, diameter_px=28,
                      touching=False, max_puncta=8, outside_puncta=6, dense=False, n_samples=2):
    """Write n_images fluorescence OME-TIFFs. Returns {'images': df, 'objects': df (one row per nucleus)}."""
    import tifffile
    rng = np.random.default_rng(seed)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    sep = 0.85 if touching else 1.15
    spot_d = 2 * np.sqrt(2) * SPOT_SIGMA
    img_rows, obj_rows = [], []
    per = int(np.ceil(n_images / n_samples))
    for i in range(n_images):
        name = f"S{i // per + 1}_f{i % per + 1}"
        shape = (size, size)
        nuc = _place(rng, n_nuclei, lambda: diameter_px / 2 * rng.uniform(0.9, 1.1), size, sep, 4)
        labels = np.zeros(shape, np.int32)
        dapi = np.zeros(shape)
        marker = np.zeros(shape)
        spots = np.zeros(shape)
        yy, xx = np.mgrid[0:size, 0:size]
        levels = rng.permutation(np.linspace(200, 2000, len(nuc)))
        spot_xy = []
        for k, (cy, cx, r) in enumerate(nuc):
            a, b = r * rng.uniform(1.0, 1.15), r * rng.uniform(0.85, 1.0)
            th = rng.uniform(0, np.pi)
            m, prof = _ellipse(shape, cy, cx, a, b, th)
            m &= labels == 0
            labels[m] = k + 1
            dapi = np.maximum(dapi, rng.uniform(1500, 2500) * prof)
            marker = np.maximum(marker, levels[k] * prof)
            # puncta inside the nucleus, well inside its edge
            n_p = int(rng.integers(0, max_puncta + 1))
            pts = []
            min_sep = 0.8 * spot_d if dense else 2.6 * spot_d
            for _ in range(400):
                if len(pts) >= n_p:
                    break
                rr, ang = 0.7 * np.sqrt(rng.uniform()) * min(a, b), rng.uniform(0, 2 * np.pi)
                py, px = cy + rr * np.sin(ang), cx + rr * np.cos(ang)
                if all(np.hypot(py - q[0], px - q[1]) >= min_sep for q in pts):
                    pts.append((py, px))
            for py, px in pts:
                spot_xy.append((py, px, k + 1))
            obj_rows.append({"image": name, "label": k + 1, "cy": cy, "cx": cx, "area_px": int(m.sum()),
                             "n_puncta": len(pts), "marker_level": float(levels[k]),
                             "marker_integrated": float(levels[k] * m.sum())})
        # puncta outside every nucleus (grown by a few px)
        grown = ndi.binary_dilation(labels > 0, iterations=6)
        outside = 0
        for _ in range(2000):
            if outside >= outside_puncta:
                break
            py, px = rng.uniform(8, size - 8, 2)
            if grown[int(py), int(px)] or any(np.hypot(py - q[0], px - q[1]) < 3 * spot_d for q in spot_xy):
                continue
            spot_xy.append((py, px, 0))
            outside += 1
        for py, px, _ in spot_xy:
            amp = rng.uniform(900, 1500)
            y0, y1 = max(0, int(py) - 6), min(size, int(py) + 7)
            x0, x1 = max(0, int(px) - 6), min(size, int(px) + 7)
            spots[y0:y1, x0:x1] += amp * np.exp(-((yy[y0:y1, x0:x1] - py) ** 2 + (xx[y0:y1, x0:x1] - px) ** 2)
                                                / (2 * SPOT_SIGMA ** 2))
        spots += 40 * (labels > 0)                       # faint diffuse signal in the nuclei
        stack = np.stack([dapi, spots, marker]) + 100.0
        stack = np.clip(np.round(_noise(rng, stack)), 0, 4095).astype(np.uint16)
        p = out / f"{name}.ome.tif"
        tifffile.imwrite(p, stack, photometric="minisblack",
                         metadata={"axes": "CYX", "Channel": {"Name": CHANNELS}, "PhysicalSizeX": pixel_size_um,
                                   "PhysicalSizeXUnit": "µm", "PhysicalSizeY": pixel_size_um,
                                   "PhysicalSizeYUnit": "µm", "SignificantBits": 12})
        n_in = sum(1 for s in spot_xy if s[2] > 0)
        img_rows.append({"image": name, "file": p.name, "n_nuclei": len(nuc), "n_puncta_total": len(spot_xy),
                         "n_puncta_in_nuclei": n_in, "n_puncta_outside": outside,
                         "pixel_size_um": pixel_size_um, "spot_diameter_px": spot_d, "diameter_px": diameter_px})
    images, objects = pd.DataFrame(img_rows), pd.DataFrame(obj_rows)
    images.to_csv(out.parent / f"{out.name}_truth_images.csv", index=False)
    objects.to_csv(out.parent / f"{out.name}_truth_objects.csv", index=False)
    return {"images": images, "objects": objects}


def make_bf_blobs(out_dir, seed=0, n_images=4, n_blobs=40, size=512, pixel_size_um=0.5, radii_px=(6, 14),
                  touching=False, n_nuclei=60, n_samples=2):
    """Write n_images brightfield RGB TIFFs with DAB blobs. Returns {'images': df, 'objects': df (one row per blob)}."""
    import tifffile
    rng = np.random.default_rng(seed)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    img_rows, obj_rows = [], []
    sep = 0.85 if touching else 1.35
    per = int(np.ceil(n_images / n_samples))
    for i in range(n_images):
        name = f"B{i // per + 1}_roi{i % per + 1}"
        shape = (size, size)
        H = 0.10 * (1 + 0.2 * ndi.gaussian_filter(rng.standard_normal(shape), 3) * 3)
        H = np.clip(H, 0.03, None)
        D = np.full(shape, 0.01)
        blobs = _place(rng, n_blobs, lambda: rng.uniform(*radii_px), size, sep, 3)
        lab = np.zeros(shape, np.int32)
        for k, (cy, cx, r) in enumerate(blobs):
            m, prof = _ellipse(shape, cy, cx, r, r, 0.0)
            m &= lab == 0
            lab[m] = k + 1
            D = np.maximum(D, rng.uniform(0.5, 0.8) * prof)
            obj_rows.append({"image": name, "label": k + 1, "cy": cy, "cx": cx, "radius_px": r,
                             "area_px": int(m.sum()), "area_um2": float(m.sum() * pixel_size_um ** 2)})
        # hematoxylin-only nuclei away from the blobs (distractors for a DAB count)
        nuc = _place(rng, n_nuclei, lambda: rng.uniform(4, 6), size, 1.2, 3, avoid=ndi.binary_dilation(lab > 0, iterations=4))
        for cy, cx, r in nuc:
            _, prof = _ellipse(shape, cy, cx, r * 1.15, r * 0.85, rng.uniform(0, np.pi))
            H = np.maximum(H, rng.uniform(0.5, 0.8) * prof)
        od = H[..., None] * STAINS[0] + D[..., None] * STAINS[2]
        rgb = 240.0 * 10 ** (-od)
        rgb = rgb + rng.standard_normal(rgb.shape) * (0.25 * np.sqrt(np.clip(rgb, 1, None)) + 0.5)
        img = np.clip(np.round(rgb), 0, 255).astype(np.uint8)
        # a glass strip so the glass background is found
        img[:6, :, :] = np.clip(np.round(240 + rng.standard_normal((6, size, 3))), 0, 255).astype(np.uint8)
        p = out / f"{name}.tif"
        ppcm = 1e4 / pixel_size_um
        tifffile.imwrite(p, img, photometric="rgb", resolution=(ppcm, ppcm), resolutionunit="CENTIMETER")
        areas = [r["area_px"] for r in obj_rows if r["image"] == name]
        img_rows.append({"image": name, "file": p.name, "n_blobs": len(blobs), "n_nuclei": len(nuc),
                         "median_area_px": float(np.median(areas)) if areas else float("nan"),
                         "pixel_size_um": pixel_size_um})
    images, objects = pd.DataFrame(img_rows), pd.DataFrame(obj_rows)
    images.to_csv(out.parent / f"{out.name}_truth_images.csv", index=False)
    objects.to_csv(out.parent / f"{out.name}_truth_objects.csv", index=False)
    return {"images": images, "objects": objects}
