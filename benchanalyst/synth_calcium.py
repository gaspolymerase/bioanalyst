"""Synthetic calcium-imaging movies with known truth, for tests and the demo (nothing here is committed as data).

A movie is rendered from cells (soft-edged somata with a dimmer nucleus, as GCaMP is excluded from the nucleus) at
known positions, each with a Poisson spike train turned into a calcium transient (rise 50 ms, decay tau per cell,
amplitude in dF/F per spike), a neuropil background (a smooth field whose activity follows the population), optional
stimulus-evoked spikes in a known subset of cells (responders), synchronous network bursts (cultures), and planted
problems: rigid drift and an abrupt jump (known shifts), photobleaching (% lost), a saturated cell, an elongated
active vessel/dendrite (not a cell), out-of-plane frames (residual motion), progressive defocus (focus drift), and
camera noise (Poisson shot noise, read noise, offset, 12-bit clipping).

    make_movie(...) -> (movie uint16 (T, Y, X) or (T, 2, Y, X) for a 340/380 ratio movie, truth dict)
    write_movie(folder, name, movie, fps, pixel_um, layout=...) -> [paths]
    make_set(folder, ...) -> truth DataFrame for several movies and samples
    make_1p_motion_movie(...) -> (movie uint8, shifts): a one-photon (miniscope-like) movie whose tissue moves by known
        shifts while the optics and sensor (vignetting, dust, column pattern, hot pixels) stay in place
    roi_match(labels, truth_masks, iou=0.3) -> recall, precision, matches
"""

from pathlib import Path

import numpy as np
import pandas as pd
from scipy import ndimage as ndi


def _kernel(fps, tau_d, tau_r=0.05, length_s=None):
    n = int(np.ceil((length_s or 6 * tau_d) * fps)) + 1
    t = np.arange(n) / fps
    k = np.exp(-t / tau_d) - np.exp(-t / tau_r)
    return k / k.max()


def _place(rng, n, shape, d, margin, min_sep=1.15, tries=4000, avoid=None):
    """Up to n cell centres at least min_sep diameters apart (and at least one diameter from the points in avoid)."""
    Y, X = shape
    pts = []
    for _ in range(tries):
        if len(pts) >= n:
            break
        p = rng.uniform([margin, margin], [Y - margin, X - margin])
        if avoid is not None and len(avoid) and np.hypot(*(np.asarray(avoid) - p).T).min() < 1.2 * d:
            continue
        if all(np.hypot(*(p - q)) >= min_sep * d for q in pts):
            pts.append(p)
    return np.array(pts)


def _vessel_line(Y, X, d):
    y0 = int(Y * 0.15)
    x0, x1 = int(X * 0.2), int(X * 0.2 + 4.5 * d)
    return [(y0 + int(round(0.15 * (xk - x0))), xk) for xk in range(x0, min(x1, X - 2))]


def make_movie(shape=(600, 128, 128), fps=10.0, n_cells=20, diameter_px=10.0, seed=0, rate_hz=(0.05, 0.4),
               amp=(0.6, 1.2), tau_decay_s=(0.5, 1.0), baseline=(250, 600), read_noise=6.0, gain=1.0,
               neuropil=0.35, neuropil_activity=0.4, drift_px=0.0, jump=None, bleach_pct=0.0, saturate_cell=False,
               bit_depth=12, offset=100, stim_times_s=None, responder_frac=0.5, stim_spikes=3, vessel=False,
               z_motion_frames=(), focus_drift_px=0.0, bursts_s=None, burst_frac=0.8, silent_frac=0.0,
               ratio=False, donut=True):
    rng = np.random.default_rng(seed)
    T, Y, X = shape
    d = float(diameter_px)
    r = d / 2
    margin = max(d, 0.08 * min(Y, X)) + (abs(drift_px) + (max(abs(np.asarray(jump[1]))) if jump else 0))
    pos = _place(rng, n_cells, (Y, X), d, margin, avoid=_vessel_line(Y, X, d) if vessel else None)
    N = len(pos)
    yy, xx = np.mgrid[0:Y, 0:X]
    shapes = np.zeros((N, Y, X), np.float32)
    masks = np.zeros((Y, X), np.int32)
    radii = rng.uniform(0.85, 1.15, N) * r
    for i, (py, px) in enumerate(pos):
        rr = np.hypot(yy - py, xx - px)
        s = 1.0 / (1.0 + np.exp((rr - radii[i]) / 0.7))
        if donut:
            s = s * (1 - 0.55 / (1.0 + np.exp((rr - 0.45 * radii[i]) / 0.6)))
        shapes[i] = s
        masks[(rr <= radii[i]) & (masks == 0)] = i + 1
    base = rng.uniform(*baseline, N)
    rates = rng.uniform(*rate_hz, N)
    silent = rng.random(N) < silent_frac
    rates[silent] = 0.0
    amps = rng.uniform(*amp, N)
    taus = rng.uniform(*tau_decay_s, N)
    t = np.arange(T) / fps
    spikes = (rng.random((T, N)) < rates[None] / fps).astype(float)
    responders = np.zeros(N, bool)
    if stim_times_s is not None:
        responders = rng.random(N) < responder_frac
        for ts in stim_times_s:
            k = int(round(ts * fps)) + 1
            if 0 <= k < T:
                spikes[k, responders] += stim_spikes
    if bursts_s is not None:
        for tb in bursts_s:
            k = int(round(tb * fps))
            part = rng.random(N) < burst_frac
            for i in np.where(part)[0]:
                j = min(T - 1, k + int(rng.integers(0, 2)))
                spikes[j, i] += 2
    cal = np.zeros((T, N))
    for i in range(N):
        cal[:, i] = amps[i] * np.convolve(spikes[:, i], _kernel(fps, taus[i]))[:T]
    if saturate_cell and N:
        cand = np.where(responders)[0] if responders.any() else np.arange(N)
        j = int(cand[np.argmax((spikes[:, cand] > 0).sum(0))])
        base[j] = 0.55 * (2 ** bit_depth - 1 - offset)          # the baseline fits; events of 2+ spikes clip
        sat_cell = j
    else:
        sat_cell = None
    # neuropil: a smooth field whose activity follows the population
    npf = ndi.gaussian_filter(rng.standard_normal((Y, X)), 2 * d)
    npf = (npf - npf.min()) / max(np.ptp(npf), 1e-9)
    npf = (0.6 + 0.8 * npf) * neuropil * float(np.mean(base))
    # somata displace part of the neuropil: inside a cell the neuropil adds 0.7 x what it adds around it, so the true
    # neuropil coefficient of these movies is 0.7 (the default r)
    npf = npf * (1 - 0.3 * np.clip(shapes.sum(0) / max(float(shapes.max()), 1e-9), 0, 1))
    pop = cal.mean(1) if N else np.zeros(T)
    pop = pop / max(pop.max(), 1e-9)
    npa = 1 + neuropil_activity * pop
    # an elongated active structure (a vessel or a dendrite): not a cell
    vess = None
    if vessel:
        vs = np.zeros((Y, X), np.float32)
        for yk, xk in _vessel_line(Y, X, d):
            vs[max(0, yk - 1):yk + 2, xk] = 1.0
        vs = ndi.gaussian_filter(vs, 0.7)
        vt = 0.8 * np.convolve((rng.random(T) < 0.15 / fps).astype(float), _kernel(fps, 0.8))[:T]
        vess = (vs, vt, float(np.mean(base)) * 1.2)
    # motion: a slow random walk plus an optional jump
    sh = np.zeros((T, 2))
    if drift_px:
        w = np.cumsum(rng.standard_normal((T, 2)), 0)
        w = ndi.gaussian_filter1d(w, max(1.0, fps), axis=0)
        w -= w.mean(0)
        w *= drift_px / max(np.abs(w).max(), 1e-9)
        sh += w
    if jump:
        k, (jy, jx) = jump
        sh[k:] += [jy, jx]
    bl = np.ones(T)
    if bleach_pct:
        tau_b = -t[-1] / np.log(1 - bleach_pct / 100.0) if bleach_pct < 100 else t[-1] / 5
        bl = np.exp(-t / tau_b)
    zset = set(int(z) for z in z_motion_frames)
    vmax = 2 ** bit_depth - 1
    out = np.zeros((T, 2, Y, X) if ratio else (T, Y, X), np.uint16)
    for k in range(T):
        if ratio:
            f340 = np.tensordot(base * 0.6 * (1 + 0.8 * cal[k]), shapes, 1)
            f380 = np.tensordot(base * (1 - 0.35 * cal[k] / (1 + cal[k])), shapes, 1)
            chans = [f340 + npf * 0.3, f380 + npf * 0.3]
        else:
            f = np.tensordot(base * (1 + cal[k]), shapes, 1) + npf * npa[k]
            if vess is not None:
                f = f + vess[0] * vess[2] * (1 + vess[1][k])
            chans = [f]
        for ci, f in enumerate(chans):
            f = f * bl[k]
            if sh[k].any():
                f = ndi.shift(f, sh[k], order=1, mode="nearest")
            if focus_drift_px:
                s = focus_drift_px * k / max(T - 1, 1)
                if s > 0.05:
                    f = ndi.gaussian_filter(f, s)
            if k in zset:
                f = ndi.gaussian_filter(f, 3.0) * 0.75
            ph = rng.poisson(np.clip(f / gain, 0, None)) * gain
            img = ph + rng.normal(0, read_noise, f.shape) + offset
            img = np.clip(np.round(img), 0, vmax).astype(np.uint16)
            if ratio:
                out[k, ci] = img
            else:
                out[k] = img
    cells = pd.DataFrame({"cell": np.arange(1, N + 1), "y": pos[:, 0], "x": pos[:, 1], "radius_px": radii,
                          "baseline": base, "rate_hz": rates, "amp_dff": amps, "tau_s": taus,
                          "n_spikes": spikes.sum(0), "n_spike_frames": (spikes > 0).sum(0), "responder": responders,
                          "silent": silent, "saturated": [i == sat_cell for i in range(N)]})
    truth = {"cells": cells, "masks": masks, "calcium": cal, "spikes": spikes, "shifts": sh, "fps": fps,
             "bleach_pct": bleach_pct, "vessel": vess is not None, "diameter_px": d, "stim_times_s": stim_times_s,
             "z_motion_frames": sorted(zset), "focus_drift_px": focus_drift_px}
    return out, truth


def write_movie(folder, name, movie, fps=None, pixel_um=None, layout="ome", channel_names=None):
    """layouts: 'ome' (OME-TIFF TYX/TCYX with TimeIncrement), 'imagej' (hyperstack with finterval), 'plain' (multi-page
    TIFF without axes or rate), 'frames' (one TIFF per frame, <name>_t0001.tif), 'scanimage' (pages with ScanImage
    frame-rate text in the Software tag and per-frame timestamps). fps None: no rate stored."""
    import tifffile
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    ratio = movie.ndim == 4
    if layout == "ome":
        md = {"axes": "TCYX" if ratio else "TYX"}
        if fps:
            md.update(TimeIncrement=1.0 / fps, TimeIncrementUnit="s")
        if pixel_um:
            md.update(PhysicalSizeX=pixel_um, PhysicalSizeY=pixel_um, PhysicalSizeXUnit="µm", PhysicalSizeYUnit="µm")
        if channel_names:
            md["Channel"] = {"Name": list(channel_names)}
        p = folder / f"{name}.ome.tif"
        tifffile.imwrite(p, movie, ome=True, metadata=md, photometric="minisblack")
        return [p]
    if layout == "imagej":
        md = {"axes": "TCYX" if ratio else "TYX"}
        if fps:
            md["finterval"] = 1.0 / fps
        if pixel_um:
            md["unit"] = "um"
        if channel_names:
            md["Labels"] = list(channel_names) * movie.shape[0]
        p = folder / f"{name}.tif"
        tifffile.imwrite(p, movie, imagej=True, metadata=md,
                         resolution=(1 / pixel_um, 1 / pixel_um) if pixel_um else None)
        return [p]
    if layout == "plain":
        p = folder / f"{name}.tif"
        tifffile.imwrite(p, movie, metadata=None)
        return [p]
    if layout == "frames":
        out = []
        for k in range(movie.shape[0]):
            p = folder / f"{name}_t{k + 1:04d}.tif"
            tifffile.imwrite(p, movie[k], resolution=(1 / pixel_um, 1 / pixel_um) if pixel_um else None,
                             resolutionunit="MICROMETER" if pixel_um else None)
            out.append(p)
        return out
    if layout == "scanimage":
        p = folder / f"{name}.tif"
        nc = movie.shape[1] if ratio else 1
        soft = (f"SI.hRoiManager.scanFrameRate = {fps}\n" if fps else "") + \
            f"SI.hChannels.channelSave = [{';'.join(str(i + 1) for i in range(nc))}]\nSI.hStackManager.numSlices = 1\n"
        with tifffile.TiffWriter(p, bigtiff=True) as w:          # ScanImage 2016+ writes BigTIFF
            for k in range(movie.shape[0]):
                for c in range(nc):
                    img = movie[k, c] if ratio else movie[k]
                    # fixed-length descriptions, as ScanImage writes them (readers assume evenly spaced pages)
                    w.write(img, software=soft, contiguous=False,
                            description=f"frameNumbers = {k + 1}\nframeTimestamps_sec = {k / (fps or 1):.6f}\n".ljust(96))
        return [p]
    raise ValueError(f"unknown layout {layout!r}")


def make_set(folder, samples=("ctrl1", "ctrl2", "ctrl3", "drug1", "drug2", "drug3"), movies_per_sample=1,
             rate_scale=None, shape=(400, 96, 96), fps=10.0, pixel_um=1.0, n_cells=12, seed=0, layout="ome",
             rate_hz=(0.05, 0.4), diameter_um=10.0, **kw):
    """Several movies (<sample>_fov<k>), with rate_scale {sample prefix: factor} applied to the spike rates. Returns
    a DataFrame of the true cells with movie and sample columns, and {movie: truth} as .attrs['truth']."""
    rows, truths = [], {}
    rate_scale = rate_scale or {}
    k = 0
    for s in samples:
        for f in range(movies_per_sample):
            name = f"{s}_fov{f + 1}"
            fac = next((v for p, v in rate_scale.items() if s.startswith(p)), 1.0)
            mv, tr = make_movie(shape=shape, fps=fps, n_cells=n_cells, seed=seed + 101 * k,
                                rate_hz=(rate_hz[0] * fac, rate_hz[1] * fac), diameter_px=diameter_um / pixel_um,
                                **kw)
            write_movie(folder, name, mv, fps, pixel_um, layout=layout)
            c = tr["cells"].assign(movie=name, sample=s)
            rows.append(c)
            truths[name] = tr
            k += 1
    df = pd.concat(rows, ignore_index=True)
    df.attrs["truth"] = truths
    return df


def roi_match(labels, truth_masks, iou=0.3):
    """Greedy one-to-one matching of detected ROIs to true cells by intersection over union. Returns (recall,
    precision, [(true id, roi label, iou)])."""
    lab = np.asarray(labels)
    tm = np.asarray(truth_masks)
    nt, nr = int(tm.max()), int(lab.max())
    if nt == 0 or nr == 0:
        return 0.0, 0.0, []
    inter = np.zeros((nt + 1, nr + 1))
    np.add.at(inter, (tm.ravel(), lab.ravel()), 1)
    at = inter.sum(1)
    ar = inter.sum(0)
    pairs = []
    for i in range(1, nt + 1):
        for j in np.nonzero(inter[i, 1:])[0] + 1:
            u = at[i] + ar[j] - inter[i, j]
            v = inter[i, j] / u if u else 0
            if v >= iou:
                pairs.append((v, i, j))
    pairs.sort(reverse=True)
    ut, ur, out = set(), set(), []
    for v, i, j in pairs:
        if i in ut or j in ur:
            continue
        ut.add(i)
        ur.add(j)
        out.append((i, j, round(float(v), 3)))
    return len(out) / nt, len(out) / nr, out


def make_1p_motion_movie(T=300, Y=128, X=128, fps=20.0, d=12.0, n_cells=40, seed=0, drift_px=4.0,
                         jumps=((150, (5, -4)),), shake_px=0.0, vessel_contrast=0.08, texture=0.03, vignette=0.6,
                         dust=6, column_noise=1.5, background=120.0, gain=3.0, read_noise=2.0,
                         cell_amp=(0.05, 0.4)):
    """A low-structure one-photon movie with known rigid shifts (the motion-correction development data). The tissue
    (a smooth neuropil field, faint cell-scale texture, dark vessels of vessel_contrast, Gaussian cells with sparse
    transients, out-of-focus blobs) moves by the shifts (a smooth random walk of drift_px, jumps (frame, (dy, dx)),
    per-frame shake_px); vignetting, dust spots (25% dips), a column pattern and hot pixels stay fixed to the sensor;
    Poisson and read noise, 8-bit. Returns (movie uint8 (T, Y, X), shifts (T, 2)): the content of frame t is moved by
    shifts[t] (rows, columns), so a correct registration estimates -shifts up to a constant."""
    def kern(tau):
        t = np.arange(int(6 * tau * fps) + 1) / fps
        k = np.exp(-t / tau) - np.exp(-t / 0.06)
        return k / k.max()
    rng = np.random.default_rng(seed)
    m = int(np.ceil(drift_px + max([max(abs(a), abs(b)) for _, (a, b) in jumps] or [0]) + 3 * shake_px + 6))
    Yc, Xc = Y + 2 * m, X + 2 * m
    yy, xx = np.mgrid[0:Yc, 0:Xc]
    smooth = ndi.gaussian_filter(rng.standard_normal((Yc, Xc)), 3 * d)
    smooth = 1 + 0.15 * smooth / smooth.std()
    tex = ndi.gaussian_filter(rng.standard_normal((Yc, Xc)), d / 4)
    tissue = smooth * (1 + texture * tex / tex.std())
    for _ in range(3):
        a, c0, w = rng.uniform(0, np.pi), rng.uniform(0.2, 0.8, 2) * [Yc, Xc], rng.uniform(1.5, 3.5)
        curv = rng.uniform(-0.004, 0.004)
        u = (yy - c0[0]) * np.cos(a) - (xx - c0[1]) * np.sin(a)
        v = (yy - c0[0]) * np.sin(a) + (xx - c0[1]) * np.cos(a)
        tissue = tissue * (1 - vessel_contrast * np.exp(-np.abs(u - curv * v ** 2) ** 2 / (2 * w ** 2)))
    pos = rng.uniform(m + d, [Yc - m - d, Xc - m - d], (n_cells, 2))
    A = np.exp(-((yy[None] - pos[:, 0, None, None]) ** 2 + (xx[None] - pos[:, 1, None, None]) ** 2)
               / (2 * (d / 4) ** 2)).astype(np.float32).reshape(n_cells, -1)
    sp = rng.random((T, n_cells)) < rng.uniform(0.02, 0.3, n_cells) / fps
    C = np.stack([np.convolve(sp[:, i], kern(0.5))[:T] for i in range(n_cells)], 1) * rng.uniform(*cell_amp, n_cells)
    po = rng.uniform(0, [Yc, Xc], (30, 2))
    B = np.exp(-((yy[None] - po[:, 0, None, None]) ** 2 + (xx[None] - po[:, 1, None, None]) ** 2)
               / (2 * (1.5 * d) ** 2)).astype(np.float32).reshape(30, -1)
    spo = rng.random((T, 30)) < 0.2 / fps
    Co = np.stack([np.convolve(spo[:, i], kern(0.8))[:T] for i in range(30)], 1) * 0.15
    sh = np.zeros((T, 2))
    if drift_px:
        w = ndi.gaussian_filter1d(np.cumsum(rng.standard_normal((T, 2)), 0), fps, axis=0)
        w -= w.mean(0)
        sh += w * drift_px / max(np.abs(w).max(), 1e-9)
    for k, (jy, jx) in jumps:
        sh[k:] += [jy, jx]
    if shake_px:
        sh += rng.normal(0, shake_px, (T, 2))
    oy, ox = np.mgrid[0:Y, 0:X]
    vig = (1 - vignette) + vignette * np.exp(-((oy - Y / 2) ** 2 + (ox - X / 2) ** 2) / (0.55 * max(Y, X)) ** 2)
    for _ in range(dust):
        c, s = rng.uniform(0, [Y, X]), rng.uniform(2, 6)
        vig = vig * (1 - 0.25 * np.exp(-((oy - c[0]) ** 2 + (ox - c[1]) ** 2) / (2 * s ** 2)))
    fixed = rng.normal(0, column_noise, X)[None, :] + np.zeros((Y, 1))
    fixed.flat[rng.choice(Y * X, 30, replace=False)] += 60
    out = np.empty((T, Y, X), np.uint8)
    for k in range(T):
        f = tissue * (1 + 0.03 * np.sin(k / fps / 7)) + (C[k] @ A).reshape(Yc, Xc) + (Co[k] @ B).reshape(Yc, Xc)
        f = ndi.shift(f, sh[k], order=3, mode="nearest")[m:m + Y, m:m + X]
        f = background * f * vig + fixed
        f = rng.poisson(np.maximum(f, 0) * gain) / gain + rng.normal(0, read_noise, (Y, X))
        out[k] = np.clip(np.round(f), 0, 255)
    return out, sh
