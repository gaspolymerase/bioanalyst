"""Synthetic fluorescence z-stacks with known truth, for the 3-D image tools (assays/ihc3d.py).

Each stack holds N ellipsoid nuclei (known semi-axes, so known volumes; some pairs touching), a nuclear
channel (DAPI), a nuclear marker with a known positive subset (Ki67) and diffraction-limited spots with a known
number per nucleus (FISH). Voxels are anisotropic (default 1.0 um in z, 0.3 um in x and y). Nuclei are drawn
with partial-volume rendering (z supersampled), blurred with an anisotropic Gaussian PSF, optionally dimmed with
depth (exp(-k z)), scaled to a 12-bit camera and given Poisson and read noise.

    make_stacks(out_dir, layout="ome" | "imagej" | "planes", ...) -> truth DataFrame (one row per nucleus)

The truth (and the label volumes, with keep_labels=True) is returned, never written into the data folder.
"""

from pathlib import Path

import numpy as np
import pandas as pd

CHANNELS = ("DAPI", "Ki67", "FISH")


def _place(rng, n, box_um, radius_um, touching_pairs, cut, margin_xy=1.0, spheres=False):
    """Centres and semi-axes (z, y, x, um) of n ellipsoids that do not overlap, except `touching_pairs` pairs
    whose surfaces meet (centre distance 0.95 x the sum of their radii) and `cut` nuclei centred on the top or
    bottom plane."""
    Z, Y, X = box_um
    out = []

    def axes():
        r = rng.uniform(*radius_um)
        if spheres:
            return np.array([r, r, r])
        return np.array([r * rng.uniform(0.9, 1.1), r * rng.uniform(0.85, 1.15), r * rng.uniform(0.85, 1.15)])

    def free(c, a, skip=()):
        for k, (c2, a2, *_rest) in enumerate(out):
            if k in skip:
                continue
            if np.linalg.norm(c - c2) < a.max() + a2.max() + 1.0:
                return False
        return True

    tries = 0
    pairs_left, cut_left = touching_pairs, cut
    while len(out) < n and tries < 20000:
        tries += 1
        a = axes()
        if cut_left:
            z = 0.0 if cut_left % 2 else Z - 1e-3
            c = np.array([z, rng.uniform(a[1] + margin_xy, Y - a[1] - margin_xy),
                          rng.uniform(a[2] + margin_xy, X - a[2] - margin_xy)])
            if free(c, a):
                out.append((c, a, -1, "cut"))
                cut_left -= 1
            continue
        lo = a + np.array([0.6, margin_xy, margin_xy])
        if np.any(2 * lo >= np.array(box_um)):
            continue                              # too big for the box
        c = np.array([rng.uniform(lo[0], Z - lo[0]), rng.uniform(lo[1], Y - lo[1]), rng.uniform(lo[2], X - lo[2])])
        if not free(c, a):
            continue
        if pairs_left and len(out) < n - 1:
            a2 = axes()
            for _ in range(60):
                d = rng.normal(size=3)
                d[0] *= 0.3                       # partners side by side rather than stacked in z
                d /= np.linalg.norm(d)
                # distance along d at which the two ellipsoids' surfaces meet, shortened 5%: they touch
                r1 = 1.0 / np.sqrt(np.sum((d / a) ** 2))
                r2 = 1.0 / np.sqrt(np.sum((d / a2) ** 2))
                c2 = c + d * 0.95 * (r1 + r2)
                inside = np.all(c2 - a2 - np.array([0.6, margin_xy, margin_xy]) > 0) and \
                    np.all(c2 + a2 + np.array([0.6, margin_xy, margin_xy]) < np.array(box_um))
                if inside and free(c2, a2):
                    k = len(out)
                    out.append((c, a, k + 1, "touching"))
                    out.append((c2, a2, k, "touching"))
                    pairs_left -= 1
                    break
            else:
                continue
        else:
            out.append((c, a, -1, "single"))
    return out[:n]


def _render(shape, voxel, nuclei, sub=5):
    """Fraction of each voxel inside each nucleus (z supersampled) and the truth labels (voxel centre inside;
    where two touching nuclei overlap the nearer one in normalized distance wins)."""
    Z, Y, X = shape
    dz, dy, dx = voxel
    frac = np.zeros(shape, np.float32)
    labels = np.zeros(shape, np.int32)
    best = np.full(shape, np.inf, np.float32)
    owner_frac = {}
    for k, (c, a, *_rest) in enumerate(nuclei, start=1):
        z0, z1 = max(0, int((c[0] - a[0]) / dz) - 1), min(Z, int((c[0] + a[0]) / dz) + 2)
        y0, y1 = max(0, int((c[1] - a[1]) / dy) - 1), min(Y, int((c[1] + a[1]) / dy) + 2)
        x0, x1 = max(0, int((c[2] - a[2]) / dx) - 1), min(X, int((c[2] + a[2]) / dx) + 2)
        if z1 <= z0 or y1 <= y0 or x1 <= x0:
            continue
        yy = (np.arange(y0, y1) + 0.5) * dy
        xx = (np.arange(x0, x1) + 0.5) * dx
        zs = (np.arange(z0 * sub, z1 * sub) + 0.5) * dz / sub
        q = (((zs[:, None, None] - c[0]) / a[0]) ** 2 + ((yy[None, :, None] - c[1]) / a[1]) ** 2
             + ((xx[None, None, :] - c[2]) / a[2]) ** 2)
        inside = (q <= 1).reshape(z1 - z0, sub, y1 - y0, x1 - x0).mean(1).astype(np.float32)
        zc = (np.arange(z0, z1) + 0.5) * dz
        qc = (((zc[:, None, None] - c[0]) / a[0]) ** 2 + ((yy[None, :, None] - c[1]) / a[1]) ** 2
              + ((xx[None, None, :] - c[2]) / a[2]) ** 2).astype(np.float32)
        sl = (slice(z0, z1), slice(y0, y1), slice(x0, x1))
        frac[sl] = np.maximum(frac[sl], inside)
        win = (qc <= 1) & (qc < best[sl])
        labels[sl][win] = k
        best[sl][win] = qc[win]
        owner_frac[k] = (sl, inside)
    return frac, labels, owner_frac


def make_stack(shape=(30, 160, 160), voxel=(1.0, 0.3, 0.3), n_nuclei=20, radius_um=(2.8, 3.8), touching_pairs=2,
               cut=0, pos_frac=0.4, spots_mean=2.0, attenuation=0.0, blur=True, noise=True, bit_depth=12, seed=0,
               saturate=False, spheres=False):
    """One stack: (array Z, C, Y, X uint16, truth DataFrame, label volume)."""
    rng = np.random.default_rng(seed)
    from scipy import ndimage as ndi
    Z, Y, X = shape
    dz, dy, dx = voxel
    box = (Z * dz, Y * dy, X * dx)
    nuclei = _place(rng, n_nuclei, box, radius_um, touching_pairs, cut, spheres=spheres)
    frac, labels, owner = _render(shape, voxel, nuclei)
    n = len(nuclei)
    positive = rng.random(n) < pos_frac
    # spots: Poisson per nucleus (at most 6), inside 0.6 of the radius, >= 1.6 um apart (scaled for the long axial PSF)
    spots, nspots = [], np.zeros(n, int)
    for k, (c, a, *_rest) in enumerate(nuclei):
        want = min(6, rng.poisson(spots_mean))
        mine = []
        for _ in range(400):
            if len(mine) >= want:
                break
            u = rng.normal(size=3)
            u = u / np.linalg.norm(u) * 0.6 * rng.random() ** (1 / 3)
            p = c + u * a
            if not (0.5 * dz < p[0] < box[0] - 0.5 * dz):
                continue
            if all(np.linalg.norm((p - q) / np.array([2.0, 1.0, 1.0])) >= 0.8 for q in mine):
                mine.append(p)
        nspots[k] = len(mine)
        spots += [(k + 1, *p) for p in mine]
    # channels in 0-1 signal units
    dapi = np.zeros(shape, np.float32)
    ki = np.zeros(shape, np.float32)
    nuc_level = rng.uniform(0.75, 1.0, n).astype(np.float32)
    for k in range(1, n + 1):
        if k not in owner:
            continue
        sl, inside = owner[k]
        dapi[sl] = np.maximum(dapi[sl], nuc_level[k - 1] * inside)
        ki[sl] = np.maximum(ki[sl], (rng.uniform(0.6, 0.8) if positive[k - 1] else rng.uniform(0.06, 0.12)) * inside)
    fish = 0.05 * frac.copy()
    zz, yy, xx = np.arange(Z), np.arange(Y), np.arange(X)
    s_z, s_xy = 0.6, 0.2                                     # spot PSF sigma, um
    for _k, pz, py, px in spots:
        z0, z1 = max(0, int(pz / dz - 3 * s_z / dz)), min(Z, int(pz / dz + 3 * s_z / dz) + 2)
        y0, y1 = max(0, int(py / dy - 4 * s_xy / dy)), min(Y, int(py / dy + 4 * s_xy / dy) + 2)
        x0, x1 = max(0, int(px / dx - 4 * s_xy / dx)), min(X, int(px / dx + 4 * s_xy / dx) + 2)
        g = (np.exp(-(((zz[z0:z1] + 0.5) * dz - pz) ** 2) / (2 * s_z ** 2))[:, None, None]
             * np.exp(-(((yy[y0:y1] + 0.5) * dy - py) ** 2) / (2 * s_xy ** 2))[None, :, None]
             * np.exp(-(((xx[x0:x1] + 0.5) * dx - px) ** 2) / (2 * s_xy ** 2))[None, None, :])
        fish[z0:z1, y0:y1, x0:x1] += rng.uniform(0.5, 0.8) * g.astype(np.float32)
    chans = [dapi, ki, fish]
    if blur:
        psf = (0.5 / dz, 0.15 / dy, 0.15 / dx)
        chans = [ndi.gaussian_filter(c, psf) for c in chans[:2]] + [chans[2]]   # spots already carry their PSF
    bg = (0.05, 0.04, 0.03)
    if attenuation:
        k = -np.log(1 - attenuation) / ((Z - 1) * dz)
        att = np.exp(-k * np.arange(Z) * dz).astype(np.float32)[:, None, None]
        chans = [c * att for c in chans]
    top = 2 ** bit_depth - 1
    gain = (top - 200) * (1.3 if saturate else 0.8)
    out = []
    for c, b in zip(chans, bg):
        x = (c + b) * gain + 100
        if noise:
            x = rng.poisson(np.clip(x, 0, None)).astype(np.float32) + rng.normal(0, 4, x.shape)
        out.append(np.clip(np.round(x), 0, top).astype(np.uint16))
    arr = np.stack(out, 1)                                    # Z, C, Y, X
    vox_vol = dz * dy * dx
    counts = np.bincount(labels.ravel(), minlength=n + 1)
    rows = []
    for k, (c, a, partner, kind) in enumerate(nuclei, start=1):
        rows.append({"nucleus": k, "z_um": c[0], "y_um": c[1], "x_um": c[2], "a_z_um": a[0], "a_y_um": a[1],
                     "a_x_um": a[2], "volume_um3": 4 / 3 * np.pi * a.prod(),
                     "voxel_volume_um3": counts[k] * vox_vol, "touching": kind == "touching",
                     "cut": kind == "cut", "positive": bool(positive[k - 1]), "n_spots": int(nspots[k - 1])})
    truth = pd.DataFrame(rows)
    truth.attrs["spots"] = spots
    return arr, truth, labels


def write_stack(out_dir, name, arr, voxel, layout="ome", channels=CHANNELS, bit_depth=12, voxel_in_file=True):
    """Write one Z, C, Y, X stack: 'ome' (<name>.ome.tif, ZCYX with physical sizes and channel names), 'imagej'
    (an ImageJ hyperstack with spacing, unit and labels) or 'planes' (<name>_z01_<channel>.tif, one 2-D file per
    plane and channel, the xy pixel size in each file and no z step)."""
    import tifffile
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    dz, dy, dx = voxel
    channels = list(channels)[:arr.shape[1]]
    if layout == "ome":
        md = {"axes": "ZCYX", "Channel": {"Name": channels}}
        if voxel_in_file:
            md.update(PhysicalSizeZ=dz, PhysicalSizeY=dy, PhysicalSizeX=dx, PhysicalSizeZUnit="µm",
                      PhysicalSizeYUnit="µm", PhysicalSizeXUnit="µm", SignificantBits=bit_depth)
        tifffile.imwrite(out_dir / f"{name}.ome.tif", arr, ome=True, metadata=md, photometric="minisblack")
        return [out_dir / f"{name}.ome.tif"]
    if layout == "imagej":
        md = {"axes": "ZCYX", "Labels": channels * arr.shape[0]}
        kw = {}
        if voxel_in_file:
            md.update(spacing=dz, unit="um")
            kw["resolution"] = (1 / dx, 1 / dy)
        tifffile.imwrite(out_dir / f"{name}.tif", arr, imagej=True, metadata=md, **kw)
        return [out_dir / f"{name}.tif"]
    if layout == "planes":
        paths = []
        for z in range(arr.shape[0]):
            for c, ch in enumerate(channels):
                p = out_dir / f"{name}_z{z + 1:02d}_{ch}.tif"
                kw = {"resolution": (1 / dx, 1 / dy)} if voxel_in_file else {}
                tifffile.imwrite(p, arr[z, c], imagej=True, metadata={"unit": "um"} if voxel_in_file else {}, **kw)
                paths.append(p)
        return paths
    raise ValueError("layout is 'ome', 'imagej' or 'planes'")


def make_stacks(out_dir, n_stacks=3, layout="ome", names=None, seed=0, keep_labels=False, voxel=(1.0, 0.3, 0.3),
                attenuation=0.0, voxel_in_file=True, **kw):
    """Write n_stacks stacks into out_dir; return the truth (one row per nucleus, with a 'stack' column).
    attenuation: a number, or one per stack (fraction of signal lost from the first to the last plane)."""
    names = names or [f"stack{i + 1:02d}" for i in range(n_stacks)]
    att = attenuation if isinstance(attenuation, (list, tuple)) else [attenuation] * len(names)
    frames, labels, spots = [], {}, {}
    for i, nm in enumerate(names):
        arr, truth, lab = make_stack(voxel=voxel, seed=seed * 100 + i, attenuation=att[i], **kw)
        write_stack(out_dir, nm, arr, voxel, layout=layout, voxel_in_file=voxel_in_file,
                    bit_depth=kw.get("bit_depth", 12))
        truth.insert(0, "stack", nm)
        spots[nm] = truth.attrs.get("spots", [])
        truth.attrs = {}
        frames.append(truth)
        if keep_labels:
            labels[nm] = lab
    t = pd.concat(frames, ignore_index=True)
    t.attrs["spots"] = spots
    if keep_labels:
        t.attrs["labels"] = labels
    return t
