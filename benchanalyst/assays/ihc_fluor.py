"""Fluorescence helpers for the image module (ihc.py): channel vocabulary, file reading details,
background estimation, colocalization statistics and the methods paragraph.

Everything here is a plain function on arrays or recipe ops; the session state (which images, which
cells, which artifacts) lives in ihc.IhcSession, which calls these.

Colocalization follows the usual definitions (Manders et al. 1993; Costes et al. 2004; Fiji's Coloc 2):
  Pearson's r      over the pixels of the region, saturated pixels left out.
  Costes threshold fit the orthogonal (total least squares) line B = a*A + b through the pixels, then
                   lower the threshold t on A (and a*t + b on B) until the pixels below both
                   thresholds are no longer positively correlated (r <= 0). Those are the thresholds.
  Manders M1/M2    M1 = sum of A over pixels with A > tA and B > tB / sum of A over pixels with A > tA
                   (the fraction of A's signal that sits where B is), M2 the same with A and B swapped.
"""

import re

import numpy as np

# nuclear counterstains: the default segmentation channel, and never a "marker" for bleed-through checks
NUCLEAR = {"dapi", "hoechst", "hoechst33342", "hoechst33258", "h33342", "draq5", "drac5", "topro3", "to-pro-3",
           "sytox", "nuc", "nuclei", "nuclear", "nucblue", "sirdna"}

# approximate emission peaks (nm), to find spectral neighbours (the channel a dye bleeds into)
EMISSION_NM = {
    "dapi": 461, "hoechst": 461, "hoechst33342": 461, "hoechst33258": 461, "h33342": 461, "nucblue": 461,
    "bfp": 450, "ebfp": 450, "tagbfp": 457, "af405": 421, "bv421": 421, "pacificblue": 455,
    "cfp": 475, "ecfp": 475, "mturquoise": 474, "cerulean": 475,
    "gfp": 510, "egfp": 510, "fitc": 520, "af488": 520, "alexa488": 520, "cy2": 506, "mneongreen": 517,
    "venus": 528, "yfp": 527, "eyfp": 527, "citrine": 529,
    "cy3": 570, "tritc": 572, "af546": 573, "af555": 565, "alexa555": 565, "alexa546": 573, "pe": 575,
    "dsred": 583, "tdtomato": 581, "rfp": 584, "tagrfp": 584, "af568": 603, "alexa568": 603, "mcherry": 610,
    "texasred": 615, "af594": 617, "alexa594": 617, "mscarlet": 594, "mkate": 633,
    "cy5": 670, "af647": 668, "alexa647": 668, "af633": 647, "apc": 660, "draq5": 697, "topro3": 661,
    "sirdna": 674, "cy5.5": 694, "af680": 702, "cy7": 776, "af750": 775,
}
NEIGHBOUR_GAP_NM = 120          # two dyes closer than this are spectral neighbours

GENERIC_RE = re.compile(r"^(?:c|ch|channel|w|wave|cam)?[_\-]?\d{1,2}$", re.I)
# a file-name token that names a channel: a known dye, or a numbered channel (ch1, c0, w2)
NUMBERED_TOKEN_RE = re.compile(r"^(?:ch|c|w)\d{1,2}$", re.I)


def norm_channel(name) -> str:
    """'Alexa Fluor 488' -> 'af488', 'Hoechst 33342' -> 'hoechst33342', 'GFP' -> 'gfp'."""
    s = str(name).strip().lower()
    s = re.sub(r"alexa\s*fluor\s*|alexa\s*", "af", s)
    return re.sub(r"[\s_\-]+", "", s)


def is_generic(name) -> bool:
    return bool(GENERIC_RE.match(str(name)))


def is_nuclear(name) -> bool:
    n = norm_channel(name)
    return n in NUCLEAR or any(n.startswith(k) for k in ("dapi", "hoechst", "draq5"))


def emission_nm(name):
    n = norm_channel(name)
    if n in EMISSION_NM:
        return EMISSION_NM[n]
    # e.g. 'gfp_nls', 'anti-gfp', 'af488-neun': the longest known dye name inside the channel name
    hits = [k for k in EMISSION_NM if len(k) >= 3 and k in n]
    return EMISSION_NM[max(hits, key=len)] if hits else None


def spectral_neighbours(channels):
    """Pairs (a, b) of channels whose emission peaks are adjacent and within NEIGHBOUR_GAP_NM."""
    known = sorted((emission_nm(c), c) for c in channels if emission_nm(c) is not None)
    return [(a, b) for (ea, a), (eb, b) in zip(known[:-1], known[1:]) if eb - ea <= NEIGHBOUR_GAP_NM]


def known_channel_token(token, extra=()) -> bool:
    t = norm_channel(token)
    return (t in EMISSION_NM or t in NUCLEAR or bool(NUMBERED_TOKEN_RE.match(t))
            or t in {norm_channel(x) for x in extra})


def split_channel_stem(stem, extra=(), pattern=None):
    """'img01_DAPI' -> ('img01', 'DAPI') when the last token names a channel; else None.
    pattern: a regex with named groups 'image' and 'channel' (matched against the stem)."""
    if pattern:
        m = re.match(pattern, stem)
        if not m:
            return None
        return m.group("image"), m.group("channel")
    m = re.match(r"^(.+?)[_\-. ]+([A-Za-z][A-Za-z0-9.]*)$", stem)
    if m and known_channel_token(m.group(2), extra):
        return m.group(1), m.group(2)
    # the channel first, as screening microscopes name files (BBBC013 / IN Cell: 'Channel1-01-A-01', 'w2_B03_s1')
    m = re.match(r"^((?:channel|ch|c|w)\d{1,2})[_\-. ]+(.+)$", stem, re.I)
    if m:
        return m.group(2), m.group(1)
    m = re.match(r"^([A-Za-z][A-Za-z0-9]*)[_\-. ]+(.+)$", stem)
    if m and known_channel_token(m.group(1), extra) and not m.group(1).isdigit():
        return m.group(2), m.group(1)
    return None


def order_channels(names, wanted=None):
    """Order per-file channel tokens: as in `wanted` when it names the same channels, else the
    nuclear stain first, then by emission wavelength, then by name."""
    if wanted:
        w = [norm_channel(x) for x in wanted]
        if sorted(w) == sorted(norm_channel(x) for x in names):
            return sorted(names, key=lambda x: w.index(norm_channel(x)))
    return sorted(names, key=lambda x: (not is_nuclear(x), emission_nm(x) or 10_000, norm_channel(x)))


def ome_channel_names(ome_xml):
    if not ome_xml:
        return None
    names = re.findall(r"<Channel\b[^>]*?\bName=\"([^\"]*)\"", ome_xml)
    return names or None


def ome_significant_bits(ome_xml):
    m = re.search(r"SignificantBits=\"(\d+)\"", ome_xml or "")
    return int(m.group(1)) if m else None


def infer_bit_depth(max_value, dtype):
    """Smallest camera bit depth (8, 10, 12, 14, 16) whose range holds max_value, for 16-bit
    containers; 12-bit cameras save into 16-bit files, so the dtype alone overstates the range."""
    if np.dtype(dtype) != np.uint16:
        return None
    for b in (12, 14, 16):
        if max_value <= 2 ** b - 1:
            return b
    return 16


def guess_image_modality(paths, max_files=6):
    """'fluorescence', 'brightfield' or None for a set of image files, from names and TIFF headers only
    (no pixel data is read), for folder detection: OME/ImageJ multichannel stacks, single-plane 16-bit
    files and <image>_<channel> names vote fluorescence; 8-bit RGB TIFFs, JPEGs and PNGs vote brightfield."""
    from pathlib import Path
    votes = {"fluorescence": 0, "brightfield": 0}
    for p in [Path(x) for x in paths][:max_files]:
        stem = p.stem[:-4] if p.stem.lower().endswith(".ome") else p.stem
        if split_channel_stem(stem):
            votes["fluorescence"] += 1
            continue
        suf = p.suffix.lower()
        if suf in (".jpg", ".jpeg", ".png", ".bmp", ".svs", ".ndpi"):
            votes["brightfield"] += 1
            continue
        if suf not in (".tif", ".tiff"):
            continue
        try:
            import tifffile
            with tifffile.TiffFile(p) as t:
                page = t.pages[0]
                ij = t.imagej_metadata or {}
                if t.is_ome or int(ij.get("channels", 1) or 1) > 1:
                    votes["fluorescence"] += 1
                elif page.samplesperpixel in (3, 4) and page.dtype == np.uint8:
                    votes["brightfield"] += 1
                elif page.samplesperpixel == 1 and page.dtype != np.uint8:
                    votes["fluorescence"] += 1
        except Exception:  # noqa: BLE001 - detection is a hint; unreadable files do not vote
            continue
    if not any(votes.values()):
        return None
    return max(votes, key=votes.get)


# ------------------------------------------------------------- background
def rolling_ball_background(x, radius_px):
    """Rolling-ball background (skimage.restoration.rolling_ball) of a 2-D plane. Large radii are
    computed on a block-averaged copy (factor radius/10) and interpolated back, which keeps the cost
    flat; the background varies on the scale of the ball anyway."""
    from skimage.restoration import rolling_ball
    from skimage.transform import downscale_local_mean, resize
    f = max(1, int(radius_px // 10))
    xs = downscale_local_mean(x, (f, f)) if f > 1 else x
    bg = rolling_ball(xs.astype(np.float64), radius=max(1.0, radius_px / f))
    if f > 1:
        bg = resize(bg, x.shape, order=1, mode="edge", anti_aliasing=False)
    return np.minimum(bg.astype(np.float32), x)


# --------------------------------------------------------- colocalization
def pearson(a, b):
    a = np.asarray(a, float)
    b = np.asarray(b, float)
    if len(a) < 3:
        return float("nan")
    a = a - a.mean()
    b = b - b.mean()
    d = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / d) if d > 0 else float("nan")


def tls_line(a, b):
    """Orthogonal (total least squares) fit b = slope * a + intercept."""
    ma, mb = a.mean(), b.mean()
    sxx = ((a - ma) ** 2).mean()
    syy = ((b - mb) ** 2).mean()
    sxy = ((a - ma) * (b - mb)).mean()
    if sxy == 0:
        return 0.0, float(mb)
    slope = (syy - sxx + np.sqrt((syy - sxx) ** 2 + 4 * sxy ** 2)) / (2 * sxy)
    return float(slope), float(mb - slope * ma)


def costes_threshold(a, b, steps=128, min_below=50):
    """Costes automatic thresholds. Returns (tA, tB, info); tA/tB are None when the method does not
    apply (no positive regression slope, or the pixels below never stop correlating)."""
    a = np.asarray(a, float)
    b = np.asarray(b, float)
    slope, icpt = tls_line(a, b)
    info = {"slope": slope, "intercept": icpt}
    if not np.isfinite(slope) or slope <= 0:
        info["reason"] = "no positive correlation between the channels (regression slope <= 0)"
        return None, None, info

    def r_below(t):
        m = (a < t) & (b < slope * t + icpt)
        if m.sum() < min_below:
            return None
        return pearson(a[m], b[m])

    hi, lo = float(a.max()), float(a.min())
    grid = np.linspace(hi, lo, steps)
    prev = hi
    found = None
    for t in grid[1:]:
        r = r_below(t)
        if r is None:
            break
        if not np.isfinite(r) or r <= 0:
            found = (t, prev)     # r <= 0 at t, still > 0 at prev
            break
        prev = t
    if found is None:
        info["reason"] = "pixels below the thresholds stayed positively correlated down to the lowest intensities"
        return None, None, info
    lo_t, hi_t = found
    for _ in range(20):               # bisection: the highest threshold with r <= 0
        mid = 0.5 * (lo_t + hi_t)
        r = r_below(mid)
        if r is not None and (not np.isfinite(r) or r <= 0):
            lo_t = mid
        else:
            hi_t = mid
    ta = lo_t
    tb = slope * ta + icpt
    info["r_below"] = r_below(ta)
    return float(ta), float(tb), info


def manders(a, b, ta, tb):
    """Thresholded Manders coefficients (M1: fraction of A above tA that coincides with B above tB)."""
    a = np.asarray(a, float)
    b = np.asarray(b, float)
    above_a, above_b = a > ta, b > tb
    both = above_a & above_b
    sa, sb = a[above_a].sum(), b[above_b].sum()
    m1 = float(a[both].sum() / sa) if sa > 0 else float("nan")
    m2 = float(b[both].sum() / sb) if sb > 0 else float("nan")
    return m1, m2


# ------------------------------------------------------------ methods text
def _fmt(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return str(x)
    return f"{x:g}"


def fluorescence_methods_text(recipe_ops) -> str:
    """A methods paragraph for the fluorescence steps of an IHC/IF recipe (recipe['ops']).
    Returns '' when the recipe holds no fluorescence-specific step."""
    ops = list(recipe_ops or [])
    fl_ops = [o for o in ops if o.get("op") in ("cell_intensities", "positive_combinations", "colocalization",
                                                 "translocation")]
    load = next((o for o in ops if o.get("op") == "load"), None)
    if not fl_ops and not (load and load.get("modality") == "fluorescence"):
        return ""
    s = []
    if load:
        ch = load.get("channel_names")
        bd = load.get("bit_depth")
        s.append(f"{len(load.get('files') or [])} fluorescence image file(s) were analyzed"
                 + (f" (channels {', '.join(map(str, ch))})" if ch else " (channel names from the file metadata or names)")
                 + (f", intensities scaled to the {bd}-bit range" if bd else ", intensities scaled to the camera range")
                 + ".")
    seg = next((o for o in reversed(ops) if o.get("op") == "segment"), None)
    if seg:
        m = {"skimage": "a threshold and distance-transform watershed (scikit-image)", "cellpose": "Cellpose",
             "stardist": "StarDist"}.get(seg.get("method", "skimage"), seg.get("method"))
        s.append(f"Nuclei were segmented on the {seg.get('channel') or 'nuclear (DAPI/Hoechst)'} channel with {m}.")
    bgs = {o.get("background", "percentile") for o in fl_ops if o.get("op") in ("cell_intensities", "colocalization")}
    for o in fl_ops:
        if o.get("op") not in ("cell_intensities", "colocalization"):
            continue
        b = o.get("background", "percentile")
        if b in bgs:
            bgs.discard(b)
            if b == "percentile":
                s.append(f"Background was subtracted per image and channel as the "
                         f"{_fmt(o.get('background_percentile', 50))}th percentile of pixels outside cells.")
            elif b == "rolling_ball":
                s.append("Background was subtracted per image and channel with a rolling ball"
                         + (f" of radius {_fmt(o['rolling_ball_radius_px'])} px." if o.get("rolling_ball_radius_px")
                            else " (radius twice the cell diameter)."))
            elif b == "none":
                s.append("No background was subtracted.")
    ci = next((o for o in reversed(ops) if o.get("op") == "cell_intensities"), None)
    if ci:
        ring = (f"{_fmt(ci['ring_um'])} µm" if ci.get("ring_um") else
                f"{_fmt(ci['ring_px'])} px" if ci.get("ring_px") else "half a nucleus diameter")
        s.append(f"Each cell was the nucleus expanded by {ring} without overlapping its neighbours; mean and "
                 "integrated intensities were measured per channel in the nucleus, the ring around it and "
                 "the whole cell.")
    for o in (x for x in ops if x.get("op") == "positive_combinations"):
        th = o.get("threshold", "auto")
        if isinstance(th, dict):
            th_txt = "thresholds " + ", ".join(f"{k}: {_fmt(v)}" for k, v in th.items())
        elif isinstance(th, str) and th.startswith("auto"):
            th_txt = ("an automatic (isodata) threshold on the per-cell values"
                      + (", set once for all images" if th == "auto_batch" else ", set per image"))
        elif th == "valley":
            th_txt = "the density valley of the per-cell values"
        else:
            th_txt = f"a threshold of {_fmt(th)} (fraction of the camera range, background-subtracted)"
        comp = o.get("compartment", "cell")
        comp = ", ".join(f"{k}: {v}" for k, v in comp.items()) if isinstance(comp, dict) else comp
        s.append(f"Cells were called positive for {', '.join(map(str, o.get('markers') or []))} when their "
                 f"{o.get('measure', 'mean')} intensity in the {comp} exceeded {th_txt}; marker combinations "
                 "(e.g. double-positive) were counted from these calls, as counts and % of all cells"
                 + (" and per mm² of the imaged field." if o.get("density_area", "image") == "image"
                    else " and per mm² of tissue."))
    for o in (x for x in ops if x.get("op") == "colocalization"):
        th = o.get("threshold", "costes")
        th_txt = ("Costes automatic thresholds" if th == "costes" else "Otsu thresholds per channel" if th == "otsu"
                  else f"thresholds of {_fmt(th) if not isinstance(th, (list, tuple)) else ' and '.join(map(_fmt, th))}")
        s.append(f"Colocalization of {o.get('channel_a')} and {o.get('channel_b')} was measured "
                 f"{'within cells' if o.get('region', 'auto') in ('auto', 'cells') else 'in the ' + str(o.get('region'))} "
                 f"as Pearson's r and Manders' M1/M2 with {th_txt}, leaving out saturated pixels"
                 + ("; it was also computed per cell." if o.get("per_cell") else "."))
    return " ".join(s)


def image_extra_methods_text(recipe_ops, flatfield=None, reviews=None) -> str:
    """Sentences for the illumination correction, the translocation readout, Z' and the threshold review.
    flatfield: {batch: {"images": n, "method": str, "automatic": bool}} for the corrections that were applied
    (read from the run's artifacts ihc/flatfield/...); reviews: reviews.json entries."""
    ops = list(recipe_ops or [])
    s = []
    for b in (flatfield or {}).values():
        surf = "second-order polynomial surface" if "polynomial" in str(b.get("method")) else "Gaussian-smoothed surface"
        s.append(f"Uneven illumination was corrected retrospectively: for each channel a flat field was estimated from "
                 f"all {b.get('images')} images of the batch (per-pixel median of the lightly smoothed images, through "
                 f"which a {surf} was fitted, normalized to a mean of 1) and divided out of every image before "
                 "segmentation and measurement"
                 + (", applied automatically because image QC found uneven illumination" if b.get("automatic") else "")
                 + ".")
        break
    for o in (x for x in ops if x.get("op") == "translocation"):
        ring = (f"{_fmt(o['ring_um'])} µm" if o.get("ring_um") else f"{_fmt(o['ring_px'])} px" if o.get("ring_px")
                else "half a nucleus diameter")
        shrink, gap = o.get("nucleus_shrink_px", 1), o.get("gap_px", 1)
        s.append(f"Nuclear translocation of {o.get('channel')} was measured per cell as the ratio of its mean intensity "
                 f"in the nucleus (shrunk by {_fmt(shrink)} px) to its mean intensity in a cytoplasmic ring of {ring} "
                 f"starting {_fmt(gap)} px outside the nucleus, not overlapping neighbouring cells, "
                 + ("without background subtraction" if o.get("background", "none") == "none" else
                    f"after subtracting the {_fmt(o.get('background_percentile', 50))}th percentile of pixels outside cells")
                 + "; each image is summarized by the median of the per-cell ratios.")
    if any(o.get("op") == "zprime" for o in ops):
        s.append("Assay quality was summarized by the Z'-factor between positive and negative control wells, "
                 "1 - 3(SD+ + SD-)/|mean+ - mean-| (Zhang et al. 1999), each well being the mean of its images.")
    for r in reviews or []:
        req, resp = r.get("request") or {}, r.get("response") or {}
        if req.get("kind") != "cells":
            continue
        if not resp:
            s.append("The positivity thresholds were offered for review but not reviewed.")
            continue
        bits = []
        for m, v in (resp.get("thresholds") or {}).items():
            bits.append(f"{m} threshold set to " + (", ".join(f"{k}: {_fmt(x)}" for k, x in v.items())
                                                    if isinstance(v, dict) else _fmt(v)))
        if resp.get("exclude_images"):
            bits.append("image(s) " + ", ".join(map(str, resp["exclude_images"])) + " excluded")
        if resp.get("flatfield") is not None:
            bits.append("flat-field correction " + ("on" if resp["flatfield"] else "off"))
        verdict = {"approve": "approved them", "adjust": "approved them", "reject": "rejected them"}.get(
            resp.get("decision"), "approved them")
        s.append("The scientist reviewed the per-cell intensity distributions, positivity thresholds and example images"
                 + (f" and {verdict}" if not bits else "; changes: " + "; ".join(bits)) + ".")
    return " ".join(s)
