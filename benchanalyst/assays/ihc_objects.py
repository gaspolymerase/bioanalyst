"""Channel export, object counting and per-object measurement for 2-D IHC/IF images (IhcSession methods
split_channels, count_objects, measure_objects delegate here).

split_channels  writes each image's channels as separate files in the run folder channels/: fluorescence raw
                planes (same dtype), brightfield colour-deconvolved stain planes (float32 optical density) and,
                with previews, 8-bit PNGs (fluorescence: linear stretch between the 0.1th and 99.9th percentile)
                and an RGB rendering of each stain alone (I = I0 * 10^(-OD * stain vector), like ImageJ's Colour
                Deconvolution). Viewing/export only: no measurement changes.
count_objects   counts objects in any channel or stain plane: 'log' = Laplacian-of-Gaussian spot detection at a
                given diameter (puncta, foci, grains); 'threshold' = smoothing, threshold, distance-transform
                watershed and a size filter (plaques, cells, colonies). Objects can be counted in the whole field,
                in the tissue, or assigned to the segmented cells (objects per cell).
measure_objects per-object morphology (area, perimeter, circularity, solidity, eccentricity, axes, Feret) and
                per-channel intensity (mean, integrated, CTCF = integrated - area x background mean) for nuclei,
                cells or a counted population.
"""

from collections import OrderedDict

import numpy as np
import pandas as pd
from scipy import ndimage as ndi

from ..artifacts import clean_id_part
from ..findings import Finding
from .ihc import (POS_FLOOR_OD, IhcError, _disk, _drop_small, _maybe_json, _otsu, _quant, _r, _robust_sd,
                  _split_quality)

COUNT_METHODS = ("threshold", "log")
WITHIN = ("image", "tissue", "cells")
MEASURE_BG = ("percentile", "ring", "none")
RESERVED_NAMES = {"nuclei", "nucleus", "cells", "cell", "channels", "tissue", "intensity", "qc", "fig", "sample",
                  "combos", "coloc", "translocation"}
SIZE_LIMIT_PCT = 10.0      # % of objects removed by / sitting at the size limits that raises a finding
MERGED_RATIO = 3.0         # objects this many times the median area count as probably merged
DENSE_PCT = 25.0           # % of spots within DENSE_NN diameters of their neighbour = too dense for LoG
DENSE_NN = 1.5             # LoG resolves spots about one diameter apart: detections packed this close are merging
LOG_NOISE_SD = 5.0         # LoG auto threshold never below this many robust SDs of the LoG response
SAT_OBJ_PCT = 1.0          # an object with more than this % of its pixels saturated is flagged
# object_type='plaque' (alias 'deposit'): amyloid plaques and other extracellular deposits are 15-50 um across; the
# preset counts at a 25 um working diameter (smoothing, watershed scale) and drops objects smaller than a 10 um disc
# (78.5 um^2). The floor was a 15 um disc (177 um^2) until round 5: on 8 development donors (SEA-AD MTG 6e10, none in an
# evaluation set) it dropped about half of the deposits (the HALO reference's median object diameter is ~15 um), and a
# 10 um disc raised accuracy (1 - median relative error per donor x layer) from 0.31 to 0.52; it also counts more small
# 6e10+ objects on plaque-free tissue (7.5 -> 28 per mm^2 in the plaque-free donor), see classify='shape'
OBJECT_TYPES = ("cell", "plaque")
OBJECT_ALIASES = {"cells": "cell", "nucleus": "cell", "nuclei": "cell", "plaques": "plaque", "deposit": "plaque",
                  "deposits": "plaque", "aggregate": "plaque", "aggregates": "plaque"}
PLAQUE_DIAMETER_UM = 25.0
PLAQUE_MIN_DIAMETER_UM = 10.0
# classify= default for object_type='plaque' (see CLASSIFY below). Off: on 8 development donors (SEA-AD MTG 6e10,
# none in an evaluation set) the shape classes removed most false objects (APP+ somata) on plaque-free tissue but
# also small compact plaques in dense donors, which the preset already undercounts (dev accuracy 0.30 -> 0.28)
PLAQUE_CLASSIFY_DEFAULT = "none"
# background_by: which images share a background reference ('background' thresholds and the plaque preset).
# 'batch' = all images of the call; 'image' = each image its own; 'sample' = the images of one sample; or a regex
# searched in the image name whose match (or first group) names the slide (e.g. '^H\\d+\\.\\d+\\.\\d+')
# The plaque preset's default is 'sample' (each sample, e.g. one slide's or one region's tiles, against its own tissue
# background; stain uptake differs between slides): on the development donors it changed accuracy by < 0.01 and raised
# the donor rank correlation with the reference from 0.79 to 0.83 (batch: one reference for every slide)
BACKGROUND_BY = ("batch", "image", "sample")
PLAQUE_BACKGROUND_BY = "sample"
# plaque preset 'auto' threshold: the batch Otsu threshold moved with each sample's tissue background, i.e. each
# sample's background + PLAQUE_OTSU_HEIGHT x (batch Otsu - batch background), and never below the sample's background
# reference (BG_REF_SD). Until round 6 it was the higher of the batch Otsu and the background reference, so a slide
# with a darker background (diffuse DAB in stained neurons) kept the batch threshold and counted pale cell bodies:
# on 8 development donors (SEA-AD MTG 6e10, none in an evaluation set) the plaque-free donor went from 27.8 to 6.1
# objects/mm^2 (reference 0.03), accuracy 0.52 -> 0.53 and donor rank correlation 0.83 -> 0.95; 1.0 (the same height
# above the background in every sample) gave 2.8/mm^2 at accuracy 0.50
PLAQUE_OTSU_HEIGHT = 0.9
BG_REF_SD = 5.0            # background-referenced threshold: tissue background median + this many robust SDs ...
#                            (and, for brightfield stains, at least POS_FLOOR_OD above the background median)
# second chromogen of a duplex stain, as RGB optical-density vectors (ImageJ Colour Deconvolution, Ruifrok & Johnston)
CHROMOGENS = {"blue": [0.74862, 0.60624, 0.26706],      # Fast Blue / alkaline-phosphatase blue
              "red": [0.21393, 0.85112, 0.47794],       # Fast Red
              "aec": [0.2743, 0.6796, 0.6803],          # AEC (red-brown)
              "green": [0.98003, 0.144316, 0.133146]}   # methyl green
OBJ_CODES = ("ihc.objects_at_size_limit", "ihc.objects_dense", "ihc.objects_weak_split", "ihc.objects_no_pixel_size",
             "ihc.objects_none_found", "ihc.objects_cell_like_excluded")
# classify='shape': deposits vs stained cell bodies (e.g. APP+ neuronal somata on a 6e10 stain). A cell body is small
# (somata are 10-25 um across: at most a 22.5 um disc), compact (solidity), and sharply bounded: its stain falls off
# within a few um at its edge, while a plaque's diffuse/fibrillar halo fades out gradually. Edge sharpness = mean
# gradient (OD per um, 1 um smoothing) on a +-1.5 um band at the object boundary / the object's contrast over the
# tissue background; and it has no halo (little stain in the 4 um ring outside it). Limits set a priori (sizes) and
# on development tiles of SEA-AD donors outside any evaluation set (solidity, edge, halo), by visual labelling of the
# objects; not tuned on counts.
CLASSIFY = ("none", "shape")
CELL_MAX_AREA_UM2 = 400.0
CELL_MIN_SOLIDITY = 0.8
CELL_MIN_EDGE = 0.22            # per um: the edge rises by the object's contrast within ~4.5 um
CELL_MAX_HALO = 0.3             # stain in the 0-4 um ring outside / contrast: a deposit's halo or a touching fragment
CELL_EXCLUDED_PCT = 25.0        # % of objects excluded as cell-like that raises a finding


def _num(x):
    if x is None or x == "":
        return None
    try:
        return float(x)
    except (TypeError, ValueError):
        raise IhcError(f"expected a number, not {x!r}") from None


def _bool(x):
    if isinstance(x, str):
        return x.strip().lower() not in ("false", "no", "0", "off", "")
    return bool(x)


def _list(x):
    x = _maybe_json(x)
    if x is None or x == "":
        return None
    if isinstance(x, str):
        return [c.strip() for c in x.split(",") if c.strip()]
    return list(x)


def _ensure_state(s):
    if not hasattr(s, "objects"):
        s.objects = OrderedDict()
    if not hasattr(s, "measured"):
        s.measured = OrderedDict()


def _clear(s, codes, key):
    s.findings = [f for f in s.findings if not (f.code in codes and f.evidence.get("name") == key)]


# ================================================================== split channels
def split_channels(s, images=None, format="tif", previews=True):
    import tifffile
    from skimage.io import imsave
    s._need()
    fmt = str(format or "tif").lower().lstrip(".")
    fmt = {"tiff": "tif"}.get(fmt, fmt)
    if fmt not in ("tif", "png"):
        raise IhcError("format is 'tif' (default) or 'png'")
    previews = _bool(previews)
    names = s._images(_list(images))
    gray = [n for n in names if s.images[n].modality == "grayscale"]
    if len(gray) == len(names):
        raise IhcError(f"{gray} are grayscale images: they hold one plane only, so there are no channels to split "
                       "and no stains to separate (colour deconvolution needs an RGB image)")
    out = s.store.run_dir / "channels"
    out.mkdir(parents=True, exist_ok=True)
    rows = []

    def row(n, ch, kind, path, arr, units, stretch=""):
        a = np.asarray(arr)
        rows.append({"image": n, "channel": ch, "kind": kind, "path": str(path.relative_to(s.store.run_dir)),
                     "dtype": str(a.dtype), "min": float(np.nanmin(a)), "max": float(np.nanmax(a)), "units": units,
                     "stretch": stretch, "flatfield_corrected": bool(s.images[n].flat) and kind != "raw"})

    for n in names:
        img = s.images[n]
        if img.modality == "grayscale":
            continue
        stem = clean_id_part(n)
        if img.modality == "fluorescence":
            a = img.arr if img.arr.ndim == 3 else img.arr[..., None]
            for i, ch in enumerate(img.channels):
                plane = np.ascontiguousarray(a[..., i])
                ok_png = plane.dtype in (np.uint8, np.uint16)
                ext = fmt if ok_png else "tif"
                p = out / f"{stem}_{clean_id_part(ch)}.{ext}"
                if ext == "tif":
                    kw = {}
                    if img.pixel_size_um:
                        kw = {"resolution": (1e4 / img.pixel_size_um, 1e4 / img.pixel_size_um),
                              "resolutionunit": "CENTIMETER"}
                    tifffile.imwrite(p, plane, photometric="minisblack", **kw)
                else:
                    imsave(p, plane, check_contrast=False)
                row(n, ch, "raw", p, plane, f"raw camera counts ({plane.dtype}, camera maximum {img.vmax:g})")
                if previews:
                    lo, hi = (float(x) for x in np.percentile(plane, [0.1, 99.9]))
                    hi = hi if hi > lo else lo + 1
                    p8 = np.clip((plane.astype(np.float32) - lo) / (hi - lo) * 255, 0, 255).round().astype(np.uint8)
                    pp = out / f"{stem}_{clean_id_part(ch)}_preview.png"
                    imsave(pp, p8, check_contrast=False)
                    row(n, ch, "preview", pp, p8, "8-bit display only",
                        f"linear, {lo:g} to {hi:g} raw counts (0.1th-99.9th percentile) mapped to 0-255")
        else:
            bg = s._background(img).astype(np.float32)
            for k, st in enumerate(s.stain_names):
                od = np.ascontiguousarray(s.plane(img, st).astype(np.float32))
                p = out / f"{stem}_{clean_id_part(st)}_od.tif"
                tifffile.imwrite(p, od, photometric="minisblack")
                row(n, st, "od", p, od, "optical density (log10), float32")
                if previews:
                    rgb = bg[None, None, :] * 10 ** (-od[..., None] * s.stain_m[k].astype(np.float32)[None, None, :])
                    rgb8 = np.clip(rgb / img.vmax * 255, 0, 255).round().astype(np.uint8)
                    pp = out / f"{stem}_{clean_id_part(st)}_rgb.png"
                    imsave(pp, rgb8, check_contrast=False)
                    row(n, st, "preview", pp, rgb8, "8-bit RGB display only",
                        f"{st} alone rendered as transmitted light, glass at its measured intensity "
                        f"{[round(float(b)) for b in bg]} (no stretch)")
    df = pd.DataFrame(rows)
    tid = s.store.table("ihc/channels/files", df, "channel and stain-plane files written to channels/ "
                        "(export for viewing; no measurement changes)", {"tool": "ihc_split_channels"})
    s._record("split_channels", images=images, format=fmt, previews=previews)
    res = {"folder": "channels", "files_written": len(df), "table": tid,
           "files": df.drop(columns=["flatfield_corrected"]).head(60).to_dict("records"),
           "note": "export for viewing only; no measurement changes. Fluorescence raw planes keep the file's dtype "
                   "and units; brightfield stain planes are optical density (log10) after colour deconvolution with "
                   f"the {s.stain_spec if isinstance(s.stain_spec, str) else 'custom'} stain matrix; PNG previews are "
                   "8-bit with the stretch stated."}
    if gray:
        res["skipped_grayscale"] = gray
    if len(df) > 60:
        res["files_note"] = f"{len(df)} files; first 60 shown, all in table {tid}"
    return res


# ================================================================== count objects
def _region(s, img, within):
    if within == "tissue":
        return s.tissue(img), "tissue"
    if within == "cells":
        return np.ones(img.shape, bool), "imaged field (objects assigned to cells)"
    return np.ones(img.shape, bool), "imaged field"


def _cell_map(s, n):
    if n in s.cells:
        return s.cells[n]["cell"], "cells (ihc_cell_intensities)"
    return s.seg[n]["labels"], "nuclei (ihc_segment)"


def _log_response(p, sigma):
    return -(sigma ** 2) * ndi.gaussian_laplace(p.astype(np.float32), sigma)


def _log_prep(s, img, ch, d_px, region):
    from skimage.feature import peak_local_max
    p = s.plane(img, ch)
    sigma = d_px / (2 * np.sqrt(2))
    resp = _log_response(p, sigma)
    md = max(1, int(round(d_px / 2)))
    coords = peak_local_max(resp, min_distance=md, labels=region.astype(np.int32), exclude_border=False)
    vals = resp[tuple(coords.T)] if len(coords) else np.array([])
    rv = resp[region][::3]
    noise = _robust_sd(rv)
    floor = float(np.median(rv) + LOG_NOISE_SD * noise)
    return {"p": p, "resp": resp, "coords": coords, "vals": vals, "floor": floor, "sigma": sigma, "noise": noise}


def _log_auto(vals, floor):
    v = vals[vals > floor]
    if len(v) < 4:
        return floor
    # spots against the noise maxima that clear the floor: Otsu on log10 of the peak responses
    t = 10 ** _otsu(np.log10(v))
    lo = v[v <= t]
    # a unimodal spot population (no noise maxima above the floor) has no gap: keep the floor
    q = _split_quality(np.log10(v), np.log10(t))
    return float(t) if (q.get("ashman_d") or 0) >= 2 and len(lo) >= 0.05 * len(v) else floor


def _estimate_diameter(s, img, ch):
    """Object diameter (px) estimated from the image as for nuclei (ihc_segment); with fewer than 5 objects, the
    median equivalent diameter of the components above an Otsu threshold."""
    try:
        return s._diameter(img, ch, None, None)
    except IhcError:
        pass
    p = ndi.gaussian_filter(s.plane(img, ch), 1.0)
    lab, k = ndi.label(p > _thr_auto(img, p.ravel()))
    areas = np.bincount(lab.ravel())[1:] if k else np.array([])
    areas = areas[areas >= 12]
    if not len(areas):
        raise IhcError(f"{img.name}: cannot estimate the object size (nothing above threshold in {ch}); give "
                       "diameter_px or diameter_um")
    return float(2 * np.sqrt(np.median(areas) / np.pi)), f"estimated from the image ({len(areas)} components)"


def _thr_prep(s, img, ch, d_px, region, other=None):
    sig = max(0.7, d_px / 12)
    p = ndi.gaussian_filter(s.plane(img, ch), sig)
    v = p[region] if region.sum() > 100 else p.ravel()
    # pixels of a second chromogen are taken out of the objects only (hematoxylin-coloured background is closer
    # to a blue chromogen than to DAB too, so the threshold statistics keep every pixel)
    excl = _other_chromogen_mask(s, img, ch, other, sig) if other is not None else None
    # background reference: the smoothed plane in the tissue (brightfield) or the field (fluorescence)
    bgm = s.tissue(img) if img.modality != "fluorescence" else np.ones(img.shape, bool)
    bv = p[bgm][::5] if bgm.sum() > 100 else p.ravel()[::5]
    return {"p": p, "vals": v, "excl": excl, "bg_median": float(np.median(bv)), "bg_sd": float(_robust_sd(bv))}


def _chromogen_vector(spec):
    v = _maybe_json(spec)
    if isinstance(v, str):
        key = v.strip().lower()
        if key not in CHROMOGENS:
            raise IhcError(f"second_chromogen is one of {list(CHROMOGENS)} or an RGB optical-density vector "
                           f"[r, g, b], not {spec!r}")
        return key, np.asarray(CHROMOGENS[key], float)
    try:
        a = np.asarray(v, float).ravel()
    except (TypeError, ValueError):
        a = np.array([])
    if a.shape != (3,) or not np.isfinite(a).all() or (a < 0).any() or not a.any():
        raise IhcError(f"second_chromogen is one of {list(CHROMOGENS)} or three non-negative RGB optical densities, "
                       f"not {spec!r}")
    return f"[{', '.join(f'{x:g}' for x in a)}]", a


def _other_chromogen_mask(s, img, ch, other, sigma):
    """Pixels whose colour (smoothed RGB optical density) is closer in angle to the second chromogen than to the
    counted stain: in a duplex (e.g. DAB with a blue chromogen) the dark second chromogen leaks into the
    deconvolved stain plane, because three colour channels cannot separate four absorbers."""
    if ch not in s.stain_names:
        raise IhcError(f"second_chromogen needs a stain plane of the brightfield stain matrix ({s.stain_names}), "
                       f"not {ch!r}")
    own = np.asarray(s.stain_m[s.stain_names.index(ch)], float)
    bg = s._background(img).astype(np.float32)
    od = np.clip(-np.log10(np.clip(s._arr(img), 1, None) / bg), 0, None)
    od = np.stack([ndi.gaussian_filter(od[..., i], sigma) for i in range(3)], -1)
    nrm = np.linalg.norm(od, axis=-1) + 1e-9
    a = od @ (own / np.linalg.norm(own)).astype(np.float32)
    b = od @ (other / np.linalg.norm(other)).astype(np.float32)
    return (b > a) & (nrm > 1e-3)


def _thr_auto(img, v):
    t = _otsu(v)
    if img.modality != "fluorescence":
        t = max(t, POS_FLOOR_OD)
    return t


def _bg_reference(img, preps, label="the batch"):
    """(threshold, how) referenced to the tissue background of a group of images (the batch, a slide, one image):
    median over the images of their background median + max(BG_REF_SD robust SDs, POS_FLOOR_OD for brightfield
    stains). Unlike Otsu it does not have to split anything: a batch without stained objects gets a threshold above
    its background."""
    med = float(np.median([p["bg_median"] for p in preps]))
    sd = float(np.median([p["bg_sd"] for p in preps]))
    step = BG_REF_SD * sd
    if img.modality != "fluorescence":
        step = max(step, POS_FLOOR_OD)
    return med + step, (f"tissue background of {label} {med:.3g} + {step:.3g} (max of {BG_REF_SD:g} robust SDs"
                        + (f" and {POS_FLOOR_OD} OD" if img.modality != "fluorescence" else "") + ")")


def _bg_groups(s, names, by):
    """({image: group key}, describe(group key) -> text) for background_by (see BACKGROUND_BY)."""
    import re
    by = str(by).strip()
    if by.lower() == "batch":
        return {n: "" for n in names}, lambda g: "the batch"
    if by.lower() == "image":
        return {n: n for n in names}, lambda g: f"image {g}" if g is not None else "each image"
    if by.lower() == "sample":
        return {n: str(s.images[n].sample) for n in names}, lambda g: f"sample {g}" if g is not None else "each sample"
    try:
        rx = re.compile(by)
    except re.error as e:
        raise IhcError(f"background_by is 'batch', 'image', 'sample' or a regex naming the slide in the image name; "
                       f"{by!r} is not a valid regex ({e})") from None
    out, miss = {}, []
    for n in names:
        m = rx.search(n) or rx.search(s.images[n].path.stem)
        if not m:
            miss.append(n)
            continue
        out[n] = m.group(1) if m.groups() and m.group(1) is not None else m.group(0)
    if miss:
        raise IhcError(f"background_by regex {by!r} matches no slide name in {miss[:3]}"
                       + (f" and {len(miss) - 3} more" if len(miss) > 3 else ""))
    return out, lambda g: f"slide {g}" if g is not None else "each slide"


def _watershed(fg, d_px):
    from skimage.feature import peak_local_max
    from skimage.segmentation import watershed
    dist = ndi.distance_transform_edt(fg)
    dist = ndi.gaussian_filter(dist, max(0.5, d_px / 16))
    cc, _ = ndi.label(fg)
    r = max(2, int(round(0.3 * d_px)))
    peaks = peak_local_max(dist, min_distance=r, footprint=_disk(r), labels=cc, exclude_border=False,
                           threshold_abs=max(1.0, 0.18 * d_px))
    markers = np.zeros(fg.shape, np.int32)
    if len(peaks):
        markers[tuple(peaks.T)] = np.arange(1, len(peaks) + 1)
    missing = np.setdiff1d(np.unique(cc[fg]), np.unique(cc[markers > 0]))
    if len(missing):
        pos = ndi.maximum_position(dist, cc, missing)
        for k, (y, x) in enumerate(pos):
            markers[y, x] = len(peaks) + 1 + k
    return watershed(-dist, markers, mask=fg)


def _disks(shape, coords, radii):
    lab = np.zeros(shape, np.int32)
    for k, ((y, x), r) in enumerate(zip(coords, radii)):
        R = int(np.ceil(r))
        y0, y1 = max(0, y - R), min(shape[0], y + R + 1)
        x0, x1 = max(0, x - R), min(shape[1], x + R + 1)
        yy, xx = np.mgrid[y0:y1, x0:x1]
        m = ((yy - y) ** 2 + (xx - x) ** 2 <= r * r) & (lab[y0:y1, x0:x1] == 0)
        lab[y0:y1, x0:x1][m] = k + 1
    return lab


def count_objects(s, channel, method="threshold", diameter_um=None, diameter_px=None, threshold="auto",
                  min_size_um2=None, max_size_um2=None, within="image", name=None, images=None, object_type=None,
                  second_chromogen=None, classify=None, background_by=None):
    _ensure_state(s)
    s._need()
    otype = None
    if object_type not in (None, "", "auto"):
        otype = str(object_type).strip().lower()
        otype = OBJECT_ALIASES.get(otype, otype)
        if otype not in OBJECT_TYPES:
            raise IhcError(f"object_type is 'cell' (default behaviour) or 'plaque' (alias 'deposit': amyloid plaques "
                           f"and other 15-50 um deposits), not {object_type!r}")
    if not channel:
        raise IhcError("give the channel to count in (a fluorescence channel such as 'GFP', or a stain: 'dab', "
                       "'hematoxylin', 'eosin', 'od')")
    method = str(method or "threshold").lower()
    if method not in COUNT_METHODS:
        raise IhcError(f"method is 'threshold' (blobs: plaques, cells, colonies) or 'log' (spots/puncta at a "
                       f"given diameter), not {method!r}")
    within = str(within or "image").lower()
    if within not in WITHIN:
        raise IhcError(f"within is one of {WITHIN}")
    d_um, d_px_arg = _num(diameter_um), _num(diameter_px)
    mn_um2, mx_um2 = _num(min_size_um2), _num(max_size_um2)
    threshold = _maybe_json(threshold if threshold is not None else "auto")
    names = s._images(_list(images))
    first = s.images[names[0]]
    ch0 = s._resolve_channel(first, channel)
    preset = None
    if otype == "plaque":
        if method == "log":
            raise IhcError("object_type='plaque' counts blobs: use method 'threshold' (LoG is for spots)")
        no_ps = [n for n in names if not s.images[n].pixel_size_um]
        if no_ps and not d_px_arg:
            raise IhcError(f"object_type='plaque' sizes objects in um: give pixel_size_um to ihc_load (no pixel size "
                           f"for {no_ps[:3]}), or give diameter_px")
        preset = {}
        if not (d_um or d_px_arg):
            d_um = PLAQUE_DIAMETER_UM
            preset["diameter_um"] = d_um
        if mn_um2 is None and not no_ps:
            mn_um2 = float(np.pi * (PLAQUE_MIN_DIAMETER_UM / 2) ** 2)
            preset["min_size_um2"] = round(mn_um2, 1)
    cls = str(classify).strip().lower() if classify not in (None, "", "auto") else None
    if cls is not None and cls not in CLASSIFY:
        raise IhcError(f"classify is 'shape' (drop cell-body-like objects: small, compact, sharp-edged) or 'none', "
                       f"not {classify!r}")
    if cls is None:
        cls = PLAQUE_CLASSIFY_DEFAULT if otype == "plaque" else "none"
    if cls == "shape":
        if method != "threshold":
            raise IhcError("classify='shape' classifies blobs: use method 'threshold'")
        if any(not s.images[n].pixel_size_um for n in names):
            raise IhcError("classify='shape' measures objects in um: give pixel_size_um to ihc_load")
    other = other_name = None
    if second_chromogen not in (None, "", "none"):
        if any(s.images[n].modality != "brightfield" for n in names):
            raise IhcError("second_chromogen applies to brightfield (colour) images only")
        other_name, other = _chromogen_vector(second_chromogen)
    key = clean_id_part(name or f"{ch0}_{'spots' if method == 'log' else 'objects'}").lower()
    if key in RESERVED_NAMES:
        raise IhcError(f"name {key!r} is reserved; give another name, e.g. '{ch0}_puncta'")
    if key in s.pos:
        raise IhcError(f"{key!r} is already a positive-cell population; give another name")
    if method == "log" and not (d_um or d_px_arg):
        raise IhcError("method 'log' needs the spot diameter: diameter_um (with a pixel size) or diameter_px")
    if within == "cells":
        missing = [n for n in names if n not in s.seg]
        if missing:
            raise IhcError(f"within='cells' assigns objects to segmented cells: run ihc_segment first (and "
                           f"ihc_cell_intensities for whole cells rather than nuclei); not segmented: {missing}")
    if (mn_um2 or mx_um2) and any(not s.images[n].pixel_size_um for n in names):
        raise IhcError("min_size_um2/max_size_um2 need a pixel size; give pixel_size_um to ihc_load")
    spec_of = {}
    prep = {}
    for n in names:
        img = s.images[n]
        ch = s._resolve_channel(img, channel)
        if d_um or d_px_arg:
            d_px, d_src = s._diameter(img, ch, d_um, d_px_arg)
        else:
            d_px, d_src = _estimate_diameter(s, img, ch)
        region, rdesc = _region(s, img, within)
        pr = _log_prep(s, img, ch, d_px, region) if method == "log" else _thr_prep(s, img, ch, d_px, region, other)
        pr.update(ch=ch, d_px=d_px, d_src=d_src, region=region, rdesc=rdesc)
        prep[n] = pr
        spec = threshold
        if isinstance(spec, dict):
            spec = next((spec[k] for k in (n, img.sample, img.path.name, img.path.stem) if k in spec),
                        spec.get("*", "auto"))
        spec_of[n] = spec
    modes = {str(v).lower() for v in spec_of.values() if isinstance(v, str)}
    if otype == "plaque" and "auto" in modes:
        modes.add("auto_batch")
        modes.add("background")
    if method == "log" and "background" in modes:
        raise IhcError("threshold 'background' is for method 'threshold'; LoG's 'auto' is already referenced to "
                       "the noise of the filter response")
    pooled = bgref = None
    bg_by = background_by if background_by not in (None, "", "auto") else (
        PLAQUE_BACKGROUND_BY if otype == "plaque" else "batch")
    group_of, by_desc = _bg_groups(s, names, bg_by)
    if "auto_batch" in modes:
        if method == "log":
            allv = np.concatenate([p["vals"] for p in prep.values()])
            pooled = _log_auto(allv, float(np.median([p["floor"] for p in prep.values()])))
        else:
            allv = np.concatenate([np.asarray(p["vals"])[::7] for p in prep.values()])
            pooled = _thr_auto(first, allv)
    if "background" in modes:
        members = {}
        for n in names:
            members.setdefault(group_of[n], []).append(prep[n])
        refs = {g: _bg_reference(first, ps_, label=by_desc(g)) for g, ps_ in members.items()}
        bgref = {n: refs[group_of[n]] for n in names}
        gbg = {g: float(np.median([p["bg_median"] for p in ps_])) for g, ps_ in members.items()}
        batch_bg = float(np.median([p["bg_median"] for p in prep.values()]))
    rec = s.objects.setdefault(key, {"params": {}, "images": {}, "labels": {}, "tables": {}})
    rec["params"] = {"channel": channel, "method": method, "diameter_um": d_um, "diameter_px": d_px_arg,
                     "threshold": threshold, "min_size_um2": mn_um2, "max_size_um2": mx_um2, "within": within,
                     "object_type": otype, "second_chromogen": other_name, "classify": cls,
                     "background_by": bg_by if "background" in modes else None}
    _clear(s, OBJ_CODES, key)
    out, flags = [], {c: {} for c in OBJ_CODES}
    for n in names:
        img = s.images[n]
        pr = prep[n]
        spec = spec_of[n]
        mode = str(spec).lower() if isinstance(spec, str) else None
        if mode == "auto" and otype == "plaque":
            g = group_of[n]
            shifted = gbg[g] + PLAQUE_OTSU_HEIGHT * (pooled - batch_bg)
            t = max(shifted, bgref[n][0])
            how = (f"plaque preset: Otsu on all images pooled ({pooled:.3g}) moved with the tissue background of "
                   f"{by_desc(g)} ({gbg[g]:.3g}; batch {batch_bg:.3g}): {gbg[g]:.3g} + {PLAQUE_OTSU_HEIGHT:g} x "
                   f"({pooled:.3g} - {batch_bg:.3g}) = {shifted:.3g}, and at least the {bgref[n][1]}; zero objects "
                   "is a valid result")
        elif mode in ("auto", "otsu"):
            if method == "log":
                t, how = _log_auto(pr["vals"], pr["floor"]), (f"per image: Otsu on the LoG peak responses, not below "
                                                             f"{LOG_NOISE_SD:g} noise SDs")
            else:
                t, how = _thr_auto(img, pr["vals"]), "Otsu per image" + (
                    f" (OD floor {POS_FLOOR_OD})" if img.modality != "fluorescence" else "")
        elif mode == "auto_batch":
            t, how = pooled, "one threshold from all images pooled"
        elif mode == "background":
            t, how = bgref[n][0], bgref[n][1] + "; zero objects is a valid result"
        else:
            try:
                t, how = float(spec), "given"
            except (TypeError, ValueError):
                raise IhcError("threshold is 'auto', 'auto_batch', 'background', a number, or {image or sample: one "
                               "of these, '*': the rest}") from None
        if other is not None:
            how += f"; pixels coloured like the {other_name} chromogen excluded"
        res = _count_one(s, img, key, method, pr, t, how, mn_um2, mx_um2, within, flags, classify=cls == "shape")
        if mode in ("background",) or (mode == "auto" and otype == "plaque") or mode == "auto_batch":
            res["threshold_referenced"] = True
        rec["images"][n] = res
        out.append(res)
    _count_findings(s, key, method, flags, referenced=all(r.get("threshold_referenced") for r in out))
    s._record("count_objects", channel=channel, method=method, diameter_um=diameter_um, diameter_px=diameter_px,
              threshold=threshold, min_size_um2=min_size_um2, max_size_um2=max_size_um2, within=within, name=name,
              images=images, object_type=object_type, second_chromogen=second_chromogen, classify=classify,
              **({"background_by": background_by} if background_by not in (None, "", "auto") else {}))
    res = {"name": key, "method": method, "within": within, "images": out,
           "id_pattern": f"ihc/<image>/{key}/count|density_per_mm2|size_um2_median|threshold"
           + ("|per_cell_mean|per_cell_median|pct_cells_with_any" if within == "cells" else "")}
    if otype:
        res["object_type"] = otype
    if preset:
        res["preset_defaults"] = preset
    if other is not None:
        res["second_chromogen"] = other_name
    if "background" in modes:
        res["background_by"] = {"by": bg_by, "groups": len(set(group_of.values()))}
    if cls == "shape":
        exc = sum(r["classify"]["excluded_cell_like"] for r in out)
        res["classify"] = {"method": "shape", "excluded_cell_like": int(exc),
                           "kept": int(sum(r["count"] for r in out)),
                           "rule": (f"cell-like = area <= {CELL_MAX_AREA_UM2:g} um^2, solidity >= {CELL_MIN_SOLIDITY:g}"
                                    f", edge sharpness >= {CELL_MIN_EDGE:g}/um (boundary gradient / contrast) and "
                                    f"halo < {CELL_MAX_HALO:g} (stain just outside / contrast); "
                                    "excluded from the count, listed in each image's object_classes table")}
    return res


def shape_features(od, lab, ps, bg):
    """Per-object shape/texture features of a labelled stain plane (od: optical density or intensity; ps: um/px;
    bg: tissue background level). Returns a DataFrame: label, area_um2, solidity, eccentricity, contrast (mean -
    bg), edge_sharpness (boundary gradient per um / contrast), granularity (mean white top-hat at 1.5 um, absolute
    units: fibrillar/granular deposits are high, smooth cytoplasm low), halo (mean of the 0-4 um ring outside -
    bg, / contrast)."""
    from skimage.measure import regionprops
    from skimage.morphology import white_tophat
    od = np.asarray(od, np.float32)
    cols = ["label", "area_um2", "solidity", "eccentricity", "contrast", "edge_sharpness", "granularity", "halo"]
    if not lab.max():
        return pd.DataFrame(columns=cols)
    gm = ndi.gaussian_gradient_magnitude(od, max(0.5, 1.0 / ps)) / ps
    wth = white_tophat(ndi.gaussian_filter(od, max(0.3, 0.5 / ps)), footprint=_disk(max(1, int(round(1.5 / ps)))))
    pad = int(np.ceil(6.0 / ps))
    rows = []
    for rp in regionprops(lab):
        y0, x0, y1, x1 = rp.bbox
        Y0, X0, Y1, X1 = max(0, y0 - pad), max(0, x0 - pad), min(od.shape[0], y1 + pad), min(od.shape[1], x1 + pad)
        mk = lab[Y0:Y1, X0:X1] == rp.label
        o = od[Y0:Y1, X0:X1]
        con = float(o[mk].mean() - bg)
        c = max(con, 0.02)
        din = ndi.distance_transform_edt(mk) * ps
        dout = ndi.distance_transform_edt(~mk) * ps
        band = ((dout > 0) & (dout <= 1.5)) | (mk & (din <= 1.5))
        ring = (dout > 0) & (dout <= 4.0)
        rows.append((rp.label, rp.area * ps * ps, rp.solidity, rp.eccentricity, con,
                     float(gm[Y0:Y1, X0:X1][band].mean() / c), float(wth[Y0:Y1, X0:X1][mk].mean()),
                     float((o[ring].mean() - bg) / c) if ring.any() else 0.0))
    return pd.DataFrame(rows, columns=cols)


def classify_cell_like(feat):
    """True for objects shaped like a stained cell body rather than a deposit (see CELL_* above)."""
    if not len(feat):
        return np.zeros(0, bool)
    return ((feat["area_um2"].to_numpy(float) <= CELL_MAX_AREA_UM2)
            & (feat["solidity"].to_numpy(float) >= CELL_MIN_SOLIDITY)
            & (feat["edge_sharpness"].to_numpy(float) >= CELL_MIN_EDGE)
            & (feat["halo"].to_numpy(float) < CELL_MAX_HALO))


def _relabel_keep(lab, keep_labels):
    new = np.zeros(int(lab.max()) + 1, np.int32)
    new[np.asarray(keep_labels, int)] = np.arange(1, len(keep_labels) + 1)
    return new[lab]


def _count_one(s, img, key, method, pr, t, how, mn_um2, mx_um2, within, flags, classify=False):
    from skimage.measure import regionprops_table
    n = img.name
    ps = img.pixel_size_um
    d_px, ch, region = pr["d_px"], pr["ch"], pr["region"]
    exp_area = np.pi * (d_px / 2) ** 2
    min_px = mn_um2 / ps ** 2 if mn_um2 else None
    max_px = mx_um2 / ps ** 2 if mx_um2 else None
    extra = {}
    removed_small = removed_large = 0
    if method == "log":
        coords, vals = pr["coords"], pr["vals"]
        keep = vals > t if np.isfinite(t) else np.zeros(len(vals), bool)
        coords, vals = coords[keep], vals[keep]
        if len(coords):
            scales = np.array([0.6, 0.75, 0.9, 1.0, 1.15, 1.35, 1.6]) * pr["sigma"]
            R = np.stack([_log_response(pr["p"], sg)[tuple(coords.T)] for sg in scales])
            diam = 2 * np.sqrt(2) * scales[np.argmax(R, axis=0)]
        else:
            diam = np.array([])
        area_px = np.pi * (diam / 2) ** 2
        small = area_px < min_px if min_px else np.zeros(len(area_px), bool)
        large = area_px > max_px if max_px else np.zeros(len(area_px), bool)
        removed_small, removed_large = int(small.sum()), int(large.sum())
        ok = ~small & ~large
        coords, vals, diam, area_px = coords[ok], vals[ok], diam[ok], area_px[ok]
        has = len(coords) > 0
        obj = pd.DataFrame({"label": np.arange(1, len(coords) + 1),
                            "y": coords[:, 0].astype(float) if has else np.array([]),
                            "x": coords[:, 1].astype(float) if has else np.array([]),
                            "diameter_px": diam, "area_px": area_px, "log_response": vals,
                            f"{ch}_peak": pr["p"][tuple(coords.T)] if has else np.array([])})
        labels = _disks(img.shape, coords, np.maximum(diam / 2, 1.0))
        if len(coords) >= 3:
            from scipy.spatial import cKDTree
            dd, _ = cKDTree(coords).query(coords, k=2)
            nn = dd[:, 1]
            close = float(100 * np.mean(nn < DENSE_NN * d_px))
            extra["nn_distance_px_median"] = _r(np.median(nn), 2)
            extra["pct_within_1_5_diameters"] = _r(close, 1)
            if close > DENSE_PCT:
                flags["ihc.objects_dense"][n] = {"pct_within_1_5_diameters": _r(close, 1),
                                                 "diameter_px": _r(d_px, 2), "count": len(coords)}
        cand = pr["vals"][pr["vals"] > 0]
        sq = _split_quality(np.log10(cand), np.log10(t)) if len(cand) >= 6 and np.isfinite(t) and t > 0 else {}
        sq_basis = "LoG peak responses (log10)"
    else:
        p = pr["p"]
        hit = (p > t) & region
        if pr.get("excl") is not None:
            hit &= ~pr["excl"]
        fg = ndi.binary_fill_holes(hit) if np.isfinite(t) else np.zeros(img.shape, bool)
        floor_px = min_px if min_px else max(4.0, 0.25 * exp_area)
        fg = _drop_small(fg, max(2, int(0.5 * floor_px)))
        lab = _watershed(fg, d_px) if fg.any() else np.zeros(img.shape, np.int32)
        props = pd.DataFrame(regionprops_table(lab, intensity_image=s.plane(img, ch),
                                               properties=("label", "area", "centroid", "intensity_mean")))
        area = props["area"].to_numpy(float) if len(props) else np.array([])
        small = area < floor_px
        large = area > max_px if max_px else np.zeros(len(area), bool)
        removed_small, removed_large = int(small.sum()), int(large.sum())
        kept = props[~small & ~large].reset_index(drop=True)
        labels = _relabel_keep(lab, kept["label"].to_numpy()) if len(props) else lab
        obj = pd.DataFrame({"label": np.arange(1, len(kept) + 1),
                            "y": kept["centroid-0"].to_numpy(float) if len(kept) else np.array([]),
                            "x": kept["centroid-1"].to_numpy(float) if len(kept) else np.array([]),
                            "area_px": kept["area"].to_numpy(float) if len(kept) else np.array([]),
                            f"{ch}_mean": kept["intensity_mean"].to_numpy(float) if len(kept) else np.array([])})
        if classify:
            feat = shape_features(s.plane(img, ch), labels, ps, pr["bg_median"])
            cell = classify_cell_like(feat)
            feat.insert(1, "class", np.where(cell, "cell_like", "deposit"))
            feat["y"], feat["x"] = obj["y"].to_numpy(float), obj["x"].to_numpy(float)
            classes = feat
            if cell.any():
                keep_lab = obj["label"].to_numpy()[~cell]
                labels = _relabel_keep(labels, keep_lab)
                obj = obj[~cell].reset_index(drop=True)
                obj["label"] = np.arange(1, len(obj) + 1)
            for c in ("solidity", "edge_sharpness", "granularity"):
                obj[c] = feat.loc[~cell, c].to_numpy(float)
            n_cell = int(cell.sum())
            extra["classify"] = {"excluded_cell_like": n_cell, "deposits": int((~cell).sum()),
                                 "pct_excluded": _r(100.0 * n_cell / len(cell), 1) if len(cell) else 0.0}
            if len(cell) >= 3 and 100.0 * n_cell / len(cell) > CELL_EXCLUDED_PCT:
                flags["ihc.objects_cell_like_excluded"][n] = {"excluded": n_cell, "of": int(len(cell))}
        a = obj["area_px"].to_numpy(float)
        near = 0
        if min_px and len(a):
            near += int((a < 1.1 * min_px).sum())
        if max_px and len(a):
            near += int((a > 0.9 * max_px).sum())
        merged = int((a > MERGED_RATIO * np.median(a)).sum()) if len(a) >= 5 else 0
        total = len(a) + removed_large
        at_lim = near + removed_large + merged
        extra.update(objects_near_size_limits=near, objects_over_3x_median=merged)
        if total and 100.0 * at_lim / total > SIZE_LIMIT_PCT:
            flags["ihc.objects_at_size_limit"][n] = {"near_limits": near, "removed_large": removed_large,
                                                     "over_3x_median": merged, "count": len(a)}
        sq = _split_quality(np.asarray(pr["vals"])[::5], t) if np.isfinite(t) else {}
        sq_basis = "smoothed pixel values"
    # assign to cells
    per_df = None
    if within == "cells":
        cmap, cdesc = _cell_map(s, n)
        if len(obj):
            yi = np.clip(np.round(obj["y"].to_numpy(float)).astype(int), 0, img.shape[0] - 1)
            xi = np.clip(np.round(obj["x"].to_numpy(float)).astype(int), 0, img.shape[1] - 1)
            cell_of = cmap[yi, xi]
        else:
            cell_of = np.array([], int)
        inside = cell_of > 0
        obj["cell"] = cell_of
        obj = obj[inside].reset_index(drop=True)
        labels = _relabel_keep(labels, obj["label"].to_numpy()) if labels.max() else labels
        obj["label"] = np.arange(1, len(obj) + 1)
        idx = s.seg[n]["objects"]["label"].to_numpy()
        per = np.bincount(obj["cell"].to_numpy(int), minlength=int(cmap.max()) + 1)[idx] if len(idx) \
            else np.array([], int)
        per_df = pd.DataFrame({"label": idx, "n_objects": per})
        dist = {str(k): int((per == k).sum()) for k in range(10)}
        dist[">=10"] = int((per >= 10).sum())
        extra["per_cell"] = {"cells": int(len(per)), "assigned_to": cdesc,
                             "mean": _r(per.mean(), 3) if len(per) else None,
                             "median": _r(np.median(per), 2) if len(per) else None,
                             "pct_with_any": _r(100 * np.mean(per >= 1), 2) if len(per) else None,
                             "distribution": {k: v for k, v in dist.items() if v or k in ("0", "1")}}
        extra["objects_outside_cells"] = int((~inside).sum())
    if ps:
        obj["area_um2"] = obj["area_px"] * ps ** 2
    count = int(len(obj))
    P = f"ihc/{n}/{key}"
    prov = {"tool": "ihc_count_objects", "channel": ch, "method": method, "threshold": t, "diameter_px": d_px,
            "within": within}
    s.store.number(f"{P}/count", count, "", f"{key} counted in {img.name} ({pr['rdesc']})", prov)
    unit = "OD" if img.modality != "fluorescence" and method == "threshold" else ""
    s.store.number(f"{P}/threshold", t, unit, f"{key} threshold on {ch} in {img.name} ({how})", prov)
    sizes = obj["area_um2"].to_numpy(float) if ps else obj["area_px"].to_numpy(float)
    su = "um2" if ps else "px2"
    if count:
        s.store.number(f"{P}/size_{su}_median", float(np.median(sizes)), su.replace("2", "^2"),
                       f"median {key} size in {img.name}", prov)
    s.store.table(f"{P}/objects", obj, f"{key} objects in {img.name}", prov)
    if classify and method != "log":
        s.store.table(f"{P}/object_classes", classes, f"{key}: every candidate object with its shape features and "
                      f"class (deposit counted, cell_like excluded) in {img.name}", prov)
        r_ids_cls = f"{P}/object_classes"
    else:
        r_ids_cls = None
    r = {"image": n, "sample": img.sample, "channel": ch, "method": method, "threshold": _r(t, 4),
         "threshold_how": how, "diameter_px": _r(d_px, 2), "diameter_source": pr["d_src"], "count": count,
         "region": pr["rdesc"],
         f"size_{su}_p10_p50_p90": [_r(x, 2) for x in np.quantile(sizes, [0.1, 0.5, 0.9])] if count else None,
         "removed_small": removed_small, "removed_large": removed_large,
         "split_quality": {**sq, "basis": sq_basis} if sq else None,
         "ids": {"count": f"{P}/count", "objects": f"{P}/objects"}, **extra}
    if r_ids_cls:
        r["ids"]["object_classes"] = r_ids_cls
    if ps:
        area_mm2 = float(pr["region"].sum()) * ps ** 2 / 1e6
        dens = count / area_mm2 if area_mm2 else float("nan")
        s.store.number(f"{P}/density_per_mm2", dens, "per mm2", f"{key} per mm^2 of {pr['rdesc']} in {img.name}",
                       {**prov, "area_mm2": area_mm2})
        r["density_per_mm2"] = _r(dens, 2)
        r["area_mm2"] = _r(area_mm2, 5)
        r["ids"]["density"] = f"{P}/density_per_mm2"
    else:
        r["density_per_mm2"] = None
        r["density_note"] = "no pixel size: density not computed"
        flags["ihc.objects_no_pixel_size"][n] = {}
    if per_df is not None:
        pc = extra["per_cell"]
        for k, v in (("per_cell_mean", pc["mean"]), ("per_cell_median", pc["median"]),
                     ("pct_cells_with_any", pc["pct_with_any"])):
            if v is not None:
                s.store.number(f"{P}/{k}", v, "%" if k.startswith("pct") else "",
                               f"{key} per cell ({k}) in {img.name}, cells = {pc['assigned_to']}", prov)
        s.store.table(f"{P}/per_cell", per_df, f"{key} per cell in {img.name}", prov)
        r["ids"].update(per_cell_mean=f"{P}/per_cell_mean", pct_cells_with_any=f"{P}/pct_cells_with_any",
                        per_cell=f"{P}/per_cell")
    if count == 0:
        flags["ihc.objects_none_found"][n] = {"threshold": _r(t, 4)}
    if sq and sq.get("ashman_d") is not None and sq["ashman_d"] < 2 and count >= 2:
        flags["ihc.objects_weak_split"][n] = {"ashman_d": sq["ashman_d"], "basis": sq_basis}
    rec = s.objects[key]
    rec["labels"][n] = labels
    rec["tables"][n] = obj
    if s.figures:
        s._overlay(img, labels, None, f"ihc/{n}/fig/{key}", f"{key}: {count} ({method})",
                   tissue=pr["region"] if within == "tissue" else None,
                   channel=ch if img.modality == "fluorescence" else None)
    return r


def _count_findings(s, key, method, flags, referenced=False):
    msgs = {
        "ihc.objects_at_size_limit": ("warn", lambda ev: (
            f"{key}: many objects sit at the size limits or are far larger than the median ({ev}): touching objects "
            "were probably merged (large) or single objects fragmented (at the lower limit). Check the overlay, the "
            "diameter and the threshold, or set min_size_um2/max_size_um2; counts are uncertain.")),
        "ihc.objects_dense": ("warn", lambda ev: (
            f"{key}: spots are packed within 1.5 diameters of each other ({ev}): Laplacian-of-Gaussian detection "
            "merges spots closer than about one diameter, so the count is an undercount. Use a smaller diameter if the spots are "
            "smaller, or report the count as a lower bound.")),
        "ihc.objects_weak_split": ("info", lambda ev: (
            f"{key}: objects and background are not cleanly separated by the threshold ({ev}; Ashman's D < 2): the "
            "count depends on the threshold. Check the overlay or give a threshold.")),
        "ihc.objects_no_pixel_size": ("warn", lambda ev: (
            f"{key}: no pixel size for {sorted(ev)}, so no density per mm^2 is reported for them (counts only). "
            "Give pixel_size_um to ihc_load.")),
        "ihc.objects_none_found": ("warn", lambda ev: (
            f"{key}: no objects found in {sorted(ev)} ({ev}). Check the channel, the threshold and the diameter.")),
        "ihc.objects_cell_like_excluded": ("warn", lambda ev: (
            f"{key}: more than {CELL_EXCLUDED_PCT:g}% of the candidate objects were excluded as cell-like (small, "
            f"compact, sharp-edged: e.g. stained neuronal somata rather than deposits) in {sorted(ev)} ({ev}). Check "
            "the object_classes table and the overlay; if the stain marks cells you mean to count, give "
            "classify='none'.")),
    }
    if referenced:
        # a batch/background-referenced threshold: images without objects are a result (e.g. plaque-free tissue)
        msgs["ihc.objects_none_found"] = ("info", lambda ev: (
            f"{key}: no objects above the batch/background-referenced threshold in {sorted(ev)}: these images "
            "have none (a valid result, e.g. plaque-free tissue); check the overlay if objects were expected."))
    for code, ev in flags.items():
        if ev:
            sev, fn = msgs[code]
            s._add(Finding(code, sev, fn(ev), sorted(ev), {"name": key, "method": method, "per_image": ev}))


# ================================================================== measure objects
def _labels_for(s, n, which):
    from skimage.segmentation import expand_labels
    if which == "nuclei":
        if n not in s.seg:
            raise IhcError(f"segment nuclei first (ihc_segment); not segmented: {n}")
        return s.seg[n]["labels"], "segmented nuclei"
    if which == "cells":
        if n in s.cells:
            return s.cells[n]["cell"], f"cells (nucleus grown by {s.cells[n]['ring_px']} px, ihc_cell_intensities)"
        if n not in s.seg:
            raise IhcError(f"segment nuclei first (ihc_segment); not segmented: {n}")
        d = s.seg[n]["median_diameter_px"]
        rp = max(2, int(round(0.5 * d))) if np.isfinite(d) else 4
        return expand_labels(s.seg[n]["labels"], rp), f"cells (nucleus grown by {rp} px)"
    rec = s.objects.get(which)
    if rec is None:
        raise IhcError(f"unknown objects {which!r}: use 'nuclei', 'cells' or a population counted with "
                       f"ihc_count_objects ({list(s.objects)})")
    if n not in rec["labels"]:
        raise IhcError(f"{which!r} was not counted in {n}; run ihc_count_objects on it first")
    return rec["labels"][n], f"{which} (ihc_count_objects, {rec['params']['method']})"


def _measure_channels(s, img, channels):
    if img.modality == "fluorescence":
        allc = list(img.channels)
    elif img.modality == "brightfield":
        allc = [c for c in s.stain_names if c != "residual"]
    else:
        allc = ["od"]
    if not channels:
        return allc
    out = []
    for c in channels:
        k = s._resolve_channel(img, c)
        if k == "sum":
            raise IhcError("measure single channels, not 'sum'")
        if k not in out:
            out.append(k)
    return out


def _bg_mask(s, img, labels, d):
    from skimage.segmentation import expand_labels
    grow = max(3, int(round(0.5 * d))) if np.isfinite(d) else 5
    m = expand_labels(labels, grow) == 0
    if img.modality != "fluorescence":
        m &= s.tissue(img)
    if m.mean() >= 0.02:
        return m, f"median of pixels farther than {grow} px from any object" + (
            " (inside tissue)" if img.modality != "fluorescence" else "")
    if img.modality == "fluorescence":
        g = img.gray()
        return g <= np.quantile(g, 0.05), "median of the dimmest 5% of pixels (no object-free area)"
    return expand_labels(labels, 1) == 0, "median of pixels outside the objects"


def measure_objects(s, objects="nuclei", channels=None, background="percentile", images=None):
    from skimage.measure import regionprops_table
    from skimage.segmentation import expand_labels
    _ensure_state(s)
    s._need()
    which = clean_id_part(str(objects or "nuclei").strip()).lower()
    which = {"nucleus": "nuclei", "cell": "cells"}.get(which, which)
    bg_method = str(background or "percentile").lower()
    if bg_method not in MEASURE_BG:
        raise IhcError(f"background is one of {MEASURE_BG}: 'percentile' (median of the pixels away from all "
                       "objects), 'ring' (each object's own ring 2 px outside it), 'none'")
    chans = _list(channels)
    names = s._images(_list(images))
    labs = {n: _labels_for(s, n, which) for n in names}
    rec = s.measured.setdefault(which, {"params": {}, "images": {}})
    rec["params"] = {"objects": which, "channels": chans, "background": bg_method}
    s.findings = [f for f in s.findings if not (f.code == "ihc.objects_saturated" and f.evidence.get("name") == which)]
    sat_flag, out = {}, []
    for n in names:
        img = s.images[n]
        labels, odesc = labs[n]
        ps = img.pixel_size_um
        props = pd.DataFrame(regionprops_table(labels, properties=(
            "label", "area", "perimeter", "centroid", "eccentricity", "solidity", "axis_major_length",
            "axis_minor_length", "feret_diameter_max")))
        props = props.rename(columns={"centroid-0": "y", "centroid-1": "x"})
        idx = props["label"].to_numpy()
        df = props[["label", "y", "x"]].copy()
        A, Pm = props["area"].to_numpy(float), props["perimeter"].to_numpy(float)
        df["area_px"] = A
        circ = np.where(Pm > 0, 4 * np.pi * A / np.maximum(Pm, 1e-9) ** 2, np.nan)
        lu = "um" if ps else "px"
        f = ps if ps else 1.0
        if ps:
            df["area_um2"] = A * f * f
        df[f"perimeter_{lu}"] = Pm * f
        df["circularity"] = np.minimum(circ, 1.0)
        df["solidity"] = props["solidity"].to_numpy(float)
        df["eccentricity"] = props["eccentricity"].to_numpy(float)
        df[f"major_axis_{lu}"] = props["axis_major_length"].to_numpy(float) * f
        df[f"minor_axis_{lu}"] = props["axis_minor_length"].to_numpy(float) * f
        df[f"feret_max_{lu}"] = props["feret_diameter_max"].to_numpy(float) * f
        d_med = float(np.median(2 * np.sqrt(A / np.pi))) if len(A) else float("nan")
        chs = _measure_channels(s, img, chans)
        bgm, bg_where = _bg_mask(s, img, labels, d_med) if bg_method == "percentile" else (None, "")
        ring = None
        if bg_method == "ring":
            w = max(2, int(round(0.25 * d_med))) if np.isfinite(d_med) else 3
            outer, inner = expand_labels(labels, 2 + w), expand_labels(labels, 2)
            ring = np.where(inner == 0, outer, 0)
            bg_where = f"each object's ring from 2 to {2 + w} px outside it (not overlapping other objects)"
        if img.modality == "fluorescence":
            units = "raw camera counts" + (" (flat-field corrected)" if img.flat else "")
            raw_dark = None
        else:
            units = "optical density (log10)"
            a3 = img.arr if img.arr.ndim == 3 else img.arr[..., None]
            raw_dark = np.any(a3 <= 1, axis=-1)
        bg_vals = {}
        for ch in chs:
            if img.modality == "fluorescence":
                i = img.channels.index(ch)
                x = s._raw(img, i).astype(np.float64) * img.vmax
                sat = img.saturated(i)
            else:
                x = s.plane(img, ch).astype(np.float64)
                sat = raw_dark
            if len(idx):
                ssum = np.asarray(ndi.sum(x, labels, idx), float)
                df[f"{ch}_mean"] = ssum / np.maximum(A, 1)
                df[f"{ch}_integrated"] = ssum
                if bg_method == "percentile":
                    b = float(np.median(x[bgm]))
                    bvec = np.full(len(idx), b)
                    bg_vals[ch] = b
                elif bg_method == "ring":
                    far = expand_labels(labels, 3) == 0
                    b0 = float(np.median(x[far])) if far.any() else 0.0
                    rm = np.asarray(ndi.mean(x, ring, idx), float)
                    bvec = np.where(np.isfinite(rm), rm, b0)
                    bg_vals[ch] = float(np.median(bvec))
                else:
                    bvec = np.zeros(len(idx))
                    bg_vals[ch] = 0.0
                df[f"{ch}_background"] = bvec
                df[f"{ch}_ctcf"] = ssum - A * bvec
                df[f"{ch}_saturated_pct"] = 100 * np.asarray(ndi.mean(sat.astype(np.float32), labels, idx), float)
            else:
                for c in ("mean", "integrated", "background", "ctcf", "saturated_pct"):
                    df[f"{ch}_{c}"] = np.array([])
        sat_cols = [f"{c}_saturated_pct" for c in chs]
        df["saturated"] = (df[sat_cols].to_numpy(float) > SAT_OBJ_PCT).any(axis=1) if len(df) else np.array([], bool)
        n_sat = int(df["saturated"].sum()) if len(df) else 0
        if n_sat:
            sat_flag[n] = {"objects": n_sat, "of": len(df), "pct": _r(100 * n_sat / len(df), 1),
                           "channels": [c for c in chs if (df[f"{c}_saturated_pct"] > SAT_OBJ_PCT).any()]}
        P = f"ihc/{n}/{which}/measure"
        prov = {"tool": "ihc_measure_objects", "objects": which, "background": bg_method, "units": units}
        s.store.table(f"ihc/{n}/{which}/measurements", df,
                      f"per-object morphology and intensities of {odesc} in {n} (intensities in {units}; CTCF = "
                      f"integrated - area x background, background: {bg_where or 'none'})", prov)
        s.store.number(f"{P}/count", len(df), "", f"{which} measured in {n}", prov)
        summ = {}
        area_col = "area_um2" if ps else "area_px"
        for col, unit in ((area_col, f"{lu}^2"), ("circularity", ""), ("solidity", ""), ("eccentricity", ""),
                          (f"feret_max_{lu}", lu), (f"perimeter_{lu}", lu)):
            v = df[col].to_numpy(float) if len(df) else np.array([])
            if np.isfinite(v).any():
                s.store.number(f"{P}/{col}_median", float(np.nanmedian(v)), unit, f"median {col} of {which} in {n}",
                               prov)
            summ[col] = _quant(v, 4)
        inten = {}
        for ch in chs:
            inten[ch] = {"background": _r(bg_vals.get(ch), 5)}
            for c in ("mean", "integrated", "ctcf"):
                v = df[f"{ch}_{c}"].to_numpy(float) if len(df) else np.array([])
                if np.isfinite(v).any():
                    s.store.number(f"{P}/{ch}/{c}_median", float(np.nanmedian(v)), units,
                                   f"median {ch} {c} of {which} in {n} ({units})", prov)
                inten[ch][c] = _quant(v, 4)
        r = {"image": n, "sample": img.sample, "objects": odesc, "count": len(df), "morphology": summ,
             "intensity_units": units, "background": bg_method, "background_how": bg_where or "none subtracted",
             "intensity": inten, "saturated_objects": n_sat,
             "ids": {"table": f"ihc/{n}/{which}/measurements",
                     "medians": f"{P}/<metric>_median, {P}/<channel>/<mean|integrated|ctcf>_median"}}
        if which in ("nuclei", "cells") and n in s.seg and s.seg[n].get("method") == "skimage":
            r["area_note"] = ("nucleus outlines come from ihc_segment, whose automatic threshold sits halfway between "
                              "the background and Otsu so that weakly stained nuclei are kept; areas therefore run "
                              "larger than at half-maximum (+25% on BBBC039). For areas, count the nuclear channel "
                              "with ihc_count_objects (Otsu threshold) and measure that population.")
        rec["images"][n] = {"df": df, "summary": r, "channels": chs, "area_col": area_col}
        out.append(r)
    if sat_flag:
        ex = next(iter(sat_flag.items()))
        s._add(Finding("ihc.objects_saturated", "warn",
                       f"{which}: objects with more than {SAT_OBJ_PCT:g}% saturated pixels in {len(sat_flag)} image(s) "
                       f"(e.g. {ex[0]}: {ex[1]['objects']} of {ex[1]['of']} in {ex[1]['channels']}). Their mean, "
                       "integrated intensity and CTCF are underestimated (brightfield: pixels black in the scan, "
                       "optical density capped). Exclude them (column 'saturated' in the table) or re-image.",
                       sorted(sat_flag), {"name": which, "per_image": sat_flag}))
    s._record("measure_objects", objects=objects, channels=channels, background=background, images=images)
    return {"objects": which, "images": out,
            "intensity_note": "fluorescence intensities are raw camera counts (flat-field corrected when a flat field "
                              "is set); brightfield intensities are optical density (log10) of the colour-deconvolved "
                              "stain planes. CTCF = integrated - area x background mean.",
            "columns": "label, y, x, area_px, area_um2, perimeter, circularity (4 pi A / P^2, capped at 1), solidity, "
                       "eccentricity, major/minor axis, feret_max; per channel <ch>_mean, _integrated, _background, "
                       "_ctcf, _saturated_pct; saturated"}


# ================================================================== tables
def objects_table(s, which=None):
    """One row per object of a measured or counted population; None when `which` is neither (or, with no
    `which`, when nothing was measured)."""
    _ensure_state(s)
    if which is None:
        if not s.measured:
            return None
        which = next(reversed(s.measured))
    w = clean_id_part(str(which)).lower()
    w = {"nucleus": "nuclei", "cell": "cells"}.get(w, w)
    frames = []
    if w in s.measured:
        for n, d in s.measured[w]["images"].items():
            df = d["df"].copy()
            if w == "nuclei":
                for pop, rec in s.pos.items():
                    a = s.store.get(f"ihc/{n}/{pop}/objects") if n in rec["images"] else None
                    if a is not None:
                        calls = pd.read_csv(s.store.run_dir / a.path)[["label", "positive"]]
                        df = df.merge(calls.rename(columns={"positive": f"{pop}_positive"}), on="label", how="left")
            frames.append((n, df))
    elif w in s.objects:
        frames = [(n, df.copy()) for n, df in s.objects[w]["tables"].items()]
    else:
        return None
    out = []
    for n, df in frames:
        df.insert(0, "objects", w)
        df.insert(0, "sample", s.images[n].sample)
        df.insert(0, "image", n)
        out.append(df)
    if not out:
        raise IhcError(f"no objects in {w!r} yet")
    return pd.concat(out, ignore_index=True)


def image_columns(s, n):
    """Per-image columns of the counted and measured populations for the images table."""
    _ensure_state(s)
    row = {}
    for key, rec in s.objects.items():
        r = rec["images"].get(n)
        if not r:
            continue
        row[f"{key}_count"] = r["count"]
        row[f"{key}_density_per_mm2"] = r.get("density_per_mm2")
        su = next((k for k in r if k.startswith("size_") and k.endswith("_p10_p50_p90")), None)
        if su and r[su]:
            row[f"{key}_{su[:-len('_p10_p50_p90')]}_median"] = r[su][1]
        row[f"{key}_threshold"] = r["threshold"]
        if r.get("per_cell"):
            row[f"{key}_per_cell_mean"] = r["per_cell"]["mean"]
            row[f"{key}_pct_cells_with_any"] = r["per_cell"]["pct_with_any"]
    for which, rec in s.measured.items():
        d = rec["images"].get(n)
        if not d:
            continue
        df = d["df"]
        for col in (d["area_col"], "circularity"):
            v = df[col].to_numpy(float) if len(df) else np.array([])
            row[f"{which}_{col}_median"] = float(np.nanmedian(v)) if np.isfinite(v).any() else None
        for ch in d["channels"]:
            for c in ("mean", "ctcf"):
                v = df[f"{ch}_{c}"].to_numpy(float) if len(df) else np.array([])
                row[f"{which}_{ch}_{c}_median"] = float(np.nanmedian(v)) if np.isfinite(v).any() else None
    return row


def metric_columns(s):
    """{images-table column: (artifact path below ihc/sample/<s>/, unit)} for the per-sample summary."""
    _ensure_state(s)
    out = {}
    for key in s.objects:
        out[f"{key}_size_um2_median"] = (f"{key}/size_um2_median", "um^2")
        out[f"{key}_size_px2_median"] = (f"{key}/size_px2_median", "px^2")
        out[f"{key}_per_cell_mean"] = (f"{key}/per_cell_mean", "")
        out[f"{key}_pct_cells_with_any"] = (f"{key}/pct_cells_with_any", "%")
    for which, rec in s.measured.items():
        out[f"{which}_area_um2_median"] = (f"{which}/measure/area_um2_median", "um^2")
        out[f"{which}_area_px_median"] = (f"{which}/measure/area_px_median", "px^2")
        out[f"{which}_circularity_median"] = (f"{which}/measure/circularity_median", "")
        for ch in {c for d in rec["images"].values() for c in d["channels"]}:
            for c in ("mean", "ctcf"):
                out[f"{which}_{ch}_{c}_median"] = (f"{which}/measure/{ch}/{c}_median", "")
    return out


def pooled(s, image_names, base, where):
    """Each counted population pooled over `image_names` (the images of a sample or group): {column: value}, also
    stored under <base>/<population>/...: count_pooled (all objects), area_mm2_pooled (all area counted in: tissue
    with within='tissue', else the field), density_per_mm2_pooled = count / area (not a mean of image densities),
    size_<um2|px2>_median_pooled / _mean_pooled over all the objects."""
    _ensure_state(s)
    row = {}
    for key, rec in s.objects.items():
        names = [n for n in image_names if n in rec["images"]]
        if not names:
            continue
        prov = {"tool": "ihc_summarize", "population": key, "images": names}
        count = int(sum(rec["images"][n]["count"] for n in names))
        row[f"{key}_count_pooled"] = count
        s.store.number(f"{base}/{key}/count_pooled", count, "", f"{key} objects in {where} ({len(names)} images)", prov)
        areas = [rec["images"][n].get("area_mm2") for n in names]
        if all(a is not None for a in areas) and sum(areas) > 0:
            area = float(sum(areas))
            row[f"{key}_area_mm2_pooled"] = _r(area, 5)
            row[f"{key}_density_per_mm2_pooled"] = count / area
            s.store.number(f"{base}/{key}/area_mm2_pooled", area, "mm2",
                           f"area {key} was counted in ({rec['params'].get('within', 'image')}) over {where}", prov)
            s.store.number(f"{base}/{key}/density_per_mm2_pooled", count / area, "per mm2",
                           f"{key} per mm^2 pooled over {where}: all objects / all area", prov)
        tabs = [rec["tables"][n] for n in names if n in rec["tables"]]
        col = "area_um2" if tabs and all("area_um2" in t for t in tabs) else "area_px"
        sizes = np.concatenate([t[col].to_numpy(float) for t in tabs]) if tabs else np.array([])
        if len(sizes):
            su = "um2" if col == "area_um2" else "px2"
            for stat, v in (("median", float(np.median(sizes))), ("mean", float(np.mean(sizes)))):
                row[f"{key}_size_{su}_{stat}_pooled"] = v
                s.store.number(f"{base}/{key}/size_{su}_{stat}_pooled", v, su.replace("2", "^2"),
                               f"{stat} {key} size over all {len(sizes)} objects of {where}", prov)
    return row


def threshold_groups(s):
    """(what, {image: threshold}) for the batch threshold-consistency check in verify()."""
    _ensure_state(s)
    return [(f"{k} objects", {n: r["threshold"] for n, r in rec["images"].items()})
            for k, rec in s.objects.items() if rec["params"].get("method") == "threshold"]


def used_images(s):
    _ensure_state(s)
    return {n for r in s.objects.values() for n in r["images"]} | {n for r in s.measured.values() for n in r["images"]}


# ================================================================== methods text
def objects_methods_text(recipe_ops) -> str:
    """Methods sentences for split_channels, count_objects and measure_objects ('' when none ran)."""
    ops = list(recipe_ops or [])
    s = []
    if any(o.get("op") == "split_channels" for o in ops):
        s.append("Channels were exported as separate files for viewing (fluorescence planes in raw units; brightfield "
                 "stain planes as optical density after colour deconvolution); the export does not change any "
                 "measurement.")
    for o in (x for x in ops if x.get("op") == "count_objects"):
        ch = o.get("channel")
        th = o.get("threshold", "auto")
        auto = isinstance(th, str) and th.lower().startswith("auto")
        batch = isinstance(th, str) and th.lower() == "auto_batch"
        if o.get("method") == "log":
            d = f"{o['diameter_um']} µm" if o.get("diameter_um") else f"{o.get('diameter_px')} px"
            th_txt = ("an automatic threshold on the filter response (Otsu on the log peak responses, not below "
                      f"{LOG_NOISE_SD:g} robust noise SDs)" if auto else f"a filter response of {th}")
            s.append(f"Spots in the {ch} channel were detected as local maxima of a scale-normalized "
                     f"Laplacian-of-Gaussian filter matched to a diameter of {d} (sigma = diameter / 2√2), above "
                     f"{th_txt}" + (", set once for all images" if batch else "") + ".")
        else:
            plaque = OBJECT_ALIASES.get(str(o.get("object_type") or "").lower(), o.get("object_type")) == "plaque"
            bgtxt = (f"a threshold referenced to the tissue background of the batch (median + the larger of "
                     f"{BG_REF_SD:g} robust SDs and {POS_FLOOR_OD} OD for brightfield stains)")
            if isinstance(th, str) and th.lower() == "background":
                th_txt = bgtxt
            elif plaque and isinstance(th, str) and th.lower() == "auto":
                th_txt = (f"an Otsu threshold set once for all images and moved with each sample's tissue background "
                          f"(sample background + {PLAQUE_OTSU_HEIGHT:g} x the Otsu threshold's height above the batch "
                          f"background), and at least {bgtxt.replace('of the batch', 'of the sample')}")
            else:
                th_txt = (("an automatic (Otsu) threshold" + (", set once for all images" if batch else
                                                               ", set per image")) if auto else f"a threshold of {th}")
            lim = ""
            mn = o.get("min_size_um2") or (round(float(np.pi * (PLAQUE_MIN_DIAMETER_UM / 2) ** 2), 1) if plaque
                                           else None)
            if mn or o.get("max_size_um2"):
                lim = f", keeping objects of {mn or 0} to {o.get('max_size_um2') or 'any'} µm²"
            what = "Plaques/deposits" if plaque else "Objects"
            s.append(f"{what} in the {ch} channel were counted after Gaussian smoothing with {th_txt}, splitting "
                     f"touching objects by a distance-transform watershed{lim}.")
            if o.get("second_chromogen"):
                s.append(f"Pixels whose optical-density colour was closer to the second chromogen "
                         f"({o['second_chromogen']}) than to the counted stain were not counted.")
            cl = str(o.get("classify") or "").lower()
            if cl == "shape" or (plaque and cl in ("", "auto") and PLAQUE_CLASSIFY_DEFAULT == "shape"):
                s.append(f"Objects shaped like stained cell bodies (area ≤ {CELL_MAX_AREA_UM2:g} µm², solidity ≥ "
                         f"{CELL_MIN_SOLIDITY:g}, a sharp edge: boundary gradient ≥ {CELL_MIN_EDGE:g} per µm of the "
                         f"object's contrast, and stain in the 4 µm ring outside < {CELL_MAX_HALO:g} of it) were "
                         "classified as cell-like and not counted.")
        w = o.get("within", "image")
        if w == "cells":
            s.append("Each object was assigned to the segmented cell containing its centre, and objects per cell "
                     "were summarized (mean, median, % of cells with at least one).")
        elif w == "tissue":
            s.append("Objects were counted within the tissue mask; densities are per mm² of tissue.")
    for o in (x for x in ops if x.get("op") == "measure_objects"):
        bg = {"percentile": "the median of the pixels away from all objects", "ring": "each object's local ring",
              "none": "no background"}.get(str(o.get("background", "percentile")), o.get("background"))
        s.append(f"Each object ({o.get('objects', 'nuclei')}) was measured for area, perimeter, circularity "
                 "(4πA/P²), solidity, eccentricity, axis lengths and maximum Feret diameter, and per channel for mean "
                 "and integrated intensity and the corrected total cell fluorescence (CTCF = integrated intensity − "
                 f"area × background mean, background = {bg}); brightfield intensities are optical densities of "
                 "the deconvolved stain planes.")
    return " ".join(s)
