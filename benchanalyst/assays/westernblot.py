"""Western blots: lanes, bands, background, integrated density, saturation, loading-control normalization.

The model decides what to run; this module computes every number. A blot image is described to the
model as numbers (size, bit depth, whether it was inverted, where the lanes and the band rows are,
band heights and noise), never as pixels.

Images. TIFF (8/16-bit, one plane or a channel of a multichannel file), PNG, JPG or BMP. Colour files
are averaged to one plane unless a channel is named (a two-colour fluorescent scan saved as RGB).
Densitometry needs signal-positive intensities (more protein = larger value), so an image with dark
bands on a light background (film scans, most imager exports) is detected (the background median is
nearer the bright end than the dark end of the intensity range) and inverted against its bit-depth
ceiling: signal = ceiling - raw. The ceiling is the dtype maximum, or 4095 / 16383 when a 16-bit file
holds 12- or 14-bit camera data (its maximum never exceeds that), so clipped pixels are found either way.

Lanes. The column intensity profile (mean over rows, minus a wide morphological opening that removes
the background slope) peaks at each lane. Lanes sit on a regular grid (a comb), so the lane pitch and
first-lane position are fitted to the peaks; with a lane count given, the grid is fitted to that many
lanes, which keeps an empty lane inside the blot in its place. Lane boundaries can also be given, or
copied from another image of the same membrane (a reprobe, the other fluorescence channel). Each
lane is integrated over the central `width_frac` (default 0.8) of the pitch so neighbours do not bleed in.

Bands. In each lane the row profile (mean over the lane's columns) is searched within a row window:
given as rows, as a position +- a half-window, from a molecular weight (a ladder lane with known sizes:
log10(MW) is fitted linearly against migration distance), or, when the image holds one dominant band
row, around it. A band is present when its height above a straight baseline across the window is
SNR_MIN times the profile noise (median absolute second difference), it is at least MIN_REL_HEIGHT of
the median band and at most MAX_REL_FWHM times as broad (a background blotch in an empty lane is
broad and low), and it sits within one FWHM of the row its neighbouring lanes give. Every lane of a band set is
integrated over a box of the same height, BAND_HALF_FWHM x the median band FWHM above and below its own
band row (so a smiling band is followed lane by lane); an absent band is measured at the median row.

Quantification. The lane profile's background is removed per lane, by one of
  rolling_ball  a morphological opening of the (lightly smoothed) profile with a flat element of width
                2r+1 px, r = radius_px (default 1.5 x the band FWHM, at least 10 px): the curve a ball of
                radius r traces rolling under the profile when the intensity axis is compressed;
  linear        a straight line between the profile just outside the band on both sides (ImageJ's
                gel-analyzer baseline);
  border_median one background level per band: the median of a border border_px wide (default 3)
                just outside the band box, on its top and bottom ('top_bottom'), its left and right
                ('left_right': the lane edges, i.e. the gaps between lanes) or all four sides ('all').
                This is LI-COR Image Studio's "Median" background (border width 3, segments
                Top/Bottom, Right/Left or All); signal = box sum - background x box area, which
                reproduces Image Studio's Signal exactly on the public cPARP scans;
  none          no subtraction.
Integrated density = sum over the band rows of (profile - background) x lane width in px, i.e. the
background-subtracted sum of the band's pixels, in raw intensity units (a.u.). A band box can be set
by hand (`boxes`, from the interactive review): its rows and columns then replace the detected ones.

Total protein. A total-protein image of the same membrane (REVERT 700, stain-free, Ponceau S,
Coomassie) is measured per whole lane (`total_protein`): lanes are those found on the image itself
(checked against the target image's lanes after the median offset) or the target image's lanes moved
by an offset, given or found by cross-correlating the two column profiles (the membranes are scanned
separately, so the lanes sit some pixels apart). The lane box spans the stained rows; its background
is the border median (default top/bottom, width 3, as LI-COR recommends for whole-lane shapes).
Normalization factor = lane total protein / mean over the sample lanes; normalized signal = target
density / factor; wb_normalize with loading='total_protein' then expresses it relative to the
control lanes. Findings: uneven total protein (a lane's factor outside 0.67-1.5), saturated stain,
lanes that do not line up with the target's.

Linear range. With a loading (dilution) series on a blot (`linear_range`, {lane: amount loaded}),
the signal is fitted against the load: the linear range is the widest run of consecutive loads whose
straight-line fit has R^2 >= 0.98 with every point within 15% of the line. Bands of that target on the
same blot (or other blots of the same exposure) above or below the signal of that range are flagged:
normalization and fold changes are only valid inside it (JBC / Nature blot guidance).

Film and 8-bit scans. A film scan (8-bit, dark bands on a light background, or imaging='film') is
flagged: film responds nonlinearly (a sigmoid in optical density) and saturates before the scanner's
ceiling, so clipped pixels alone do not find every saturated band; a flat-topped band profile is
reported as well, and a dilution series is the way to show the band is in range.

Saturation. A band whose pixels are clipped cannot be quantified: its density is a lower bound. The
percentage of band pixels at the bit-depth ceiling, or at the image maximum when at least
MIN_FLAT_PX pixels share it (a flat top clipped below the ceiling by the scanner or an export), above
max_saturated_pct (default 1%) blocks that band: no density is stored and its lane is not normalized.

Normalization. ratio = target density / loading-control density in the same lane; normalized =
ratio / mean ratio of the control lane(s), so the control is 1. Target and loading control may be in one
image (two row windows) or in two images of the same membrane (lanes matched by number).
Replicates are separate blots (biological samples run on another membrane), never lanes re-measured:
`summarize` averages a sample's lanes within a blot first and counts blots as n. With a biological-replicate map
(replicates=) it averages each replicate's lanes and blots first and counts biological replicates as n;
`check_replicate_unit` raises wb.blots_as_replicates when blots or lanes of one sample are counted as replicates.

Findings: saturated band (block), uneven loading (loading control varies more than 2x across lanes),
smiling/skewed bands (band row differs across lanes), missing band, empty lane, low signal-to-background,
lane count mismatch, duplicate or lossy images, film scan / flat-topped band, uneven or saturated total
protein, total-protein lanes that do not line up, no linear range / bands outside it.

Review. `review_payload()` gives the browser everything to check a blot in image pixels (the stored
display image, lanes, band boxes, raw / background / net per band, flags); a scientist's changes
(CHANGE_KINDS: blot_lanes, blot_bands, blot_exclude, blot_background) are applied by rewriting the
recorded operations (`rewrite_ops`) or tool calls (`apply_changes_to_call`) and replaying them.

Every operation is recorded, so the analysis replays from recipe.json via
`replay(recipe, image_paths_or_dir, store)`; `methods_text(recipe)` writes the methods paragraph.
"""

import hashlib
import json
import re
from collections import OrderedDict
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import ndimage as ndi
from scipy.signal import find_peaks

from ..artifacts import ArtifactStore, clean_id_part
from ..findings import Finding

IMAGE_SUFFIXES = {".tif", ".tiff", ".png", ".jpg", ".jpeg", ".bmp"}
LANE_WIDTH_FRAC = 0.8       # integrate the central 80% of each lane's pitch
LANE_SNAP_FRAC = 0.35       # a lane is centred on its own column peak when it lies within this x pitch of the grid
LANE_SNAP_NOTE_FRAC = 0.15  # ... and a shift above this x pitch is reported (uneven lane spacing)
WEAK_LANE_FRAC = 0.3        # with a lane count: column peaks down to 30% of the median of the n strongest count
SNR_MIN = 6.0               # band height / profile noise to call a band present
MIN_REL_HEIGHT = 0.05       # ... and at least 5% of the median band height of the lanes
MAX_REL_FWHM = 2.5          # ... and not more than 2.5x as broad as the median band
BAND_HALF_FWHM = 1.5        # band box: 1.5 FWHM above and below the band row (+-3.5 sigma of a Gaussian)
DEFAULT_HALF_WINDOW = 20    # px above and below a given position or molecular weight
SATURATED_PCT = 1.0         # % of band pixels clipped that blocks quantification
MIN_FLAT_PX = 5             # pixels sharing the image maximum before it counts as a clipped flat top
UNEVEN_LOADING_RATIO = 2.0  # loading control max/min across lanes
LOW_SBR = 0.5               # band height / local background below this = low signal-to-background
LOW_SNR = 12.0              # or band height / noise below this
SKEW_MIN_PX = 3.0           # band rows differing by more than max(this, half the FWHM) = smile/skew
# words an experiment sheet uses for a blot and not for histology (actin and tubulin are left out: SMA and
# beta-III tubulin are common IHC markers)
BLOT_RE = re.compile(r"\b(western|immunoblots?|blots?|blotting|loading controls?|kda|chemiluminescen\w*|ecl|"
                     r"gapdh|vinculin|densitometr\w*|sds-page|protein ladder|molecular weight markers?)\b", re.I)
BACKGROUND_METHODS = ("rolling_ball", "linear", "border_median", "none")
BORDER_SEGMENTS = ("top_bottom", "left_right", "all")
BORDER_PX = 3               # Image Studio's default border width
TP_BACKGROUNDS = ("border_median", "none")
TP_FACTOR_RANGE = (1 / 1.5, 1.5)   # a lane's total protein this far from the mean = uneven loading
TP_ROW_FRAC = 0.02          # whole-lane rows: lanes above the gaps by 2% of the maximum difference
TP_MISALIGN_FRAC = 0.25    # a total-protein lane more than this x pitch from the target's lane = mismatch
TP_CLIP_FRAC = 0.7         # a total-protein lane narrower than this x the target's lane = cut off (image edge)
TP_FACTOR_EXTREME = (0.25, 4.0)   # a lane's total protein this far from the median cannot be a loading difference
LIN_R2 = 0.98               # linear range: R^2 of the straight-line fit ...
LIN_MAX_DEV = 0.15          # ... and every point within 15% of it
FLAT_TOP_RATIO = 0.5        # film: rows within 5% of the peak / rows above half the peak (Gaussian ~0.27)
DESKEW_MAX_DEG = 6.0         # wb transform deskew='auto' searches this many degrees either way
DISPLAY_MAX_PX = 1600       # the stored display image (review, figures) is at most this many px on its long side


def all_saturated_sentence(what, n_lanes, pct, pair=False):
    """The one standard sentence (finding wb.all_bands_saturated) for a protein whose every band is saturated, or a
    target / loading pair where every lane has a saturated band: the same wording in every run that declines."""
    which = (f"every one of the {n_lanes} lane pairs has a saturated band (target or loading control)" if pair
             else f"every band is saturated ({n_lanes} of {n_lanes} lanes have more than {pct:g}% of the band's pixels "
                  "at the image ceiling)")
    return (f"{what}: {which}, so no band densities or ratios were computed for it: a saturated band's density is "
            "only a lower bound, and a ratio of lower bounds does not measure the difference between lanes. Re-image "
            "with a shorter exposure; no ratios are reported for this blot.")


class WbError(ValueError):
    """A request the western blot module cannot carry out; the message says what to do instead."""


def _r(x, nd=4):
    if x is None:
        return None
    x = float(x)
    return round(x, nd) if np.isfinite(x) else None


def _noise(profile):
    """Noise of a 1-D profile from second differences (insensitive to bands and slopes)."""
    d2 = np.diff(np.asarray(profile, float), 2)
    if len(d2) < 3:
        return 0.0
    return float(1.4826 * np.median(np.abs(d2 - np.median(d2))) / np.sqrt(6))


# ------------------------------------------------------------------ images
def read_blot(path, channel=None):
    """Return (2-D float array of raw intensities, dtype name, ceiling, ceiling source, note)."""
    path = Path(path)
    if path.suffix.lower() in (".tif", ".tiff"):
        import tifffile
        try:
            arr = tifffile.imread(path)
        except ValueError as e:
            # a compressed TIFF (LZW, Deflate: common imager exports) needs imagecodecs, which may not be installed;
            # Pillow decodes them (8/16-bit grey, RGB)
            if "imagecodecs" not in str(e):
                raise
            from PIL import Image
            with Image.open(path) as im:
                arr = np.asarray(im)
    else:
        from skimage.io import imread
        arr = imread(path)
    arr = np.asarray(arr)
    while arr.ndim > 3 and arr.shape[0] == 1:
        arr = arr[0]
    note = ""
    if arr.ndim == 3:
        if arr.shape[0] <= 4 and arr.shape[-1] > 4:
            arr = np.moveaxis(arr, 0, -1)          # channels first (ImageJ/OME) -> last
        if arr.shape[-1] > 4:
            raise WbError(f"{path.name}: a stack of {arr.shape[-1]} planes; give one 2-D image per blot")
        names = {"r": 0, "red": 0, "g": 1, "green": 1, "b": 2, "blue": 2}
        if channel is not None:
            ci = names.get(str(channel).lower(), channel)
            try:
                ci = int(ci)
                arr = arr[..., ci]
            except (ValueError, IndexError):
                raise WbError(f"{path.name}: no channel {channel!r}; it has {arr.shape[-1]} "
                              "(give 0-based index or red/green/blue)") from None
            note = f"channel {ci} of {path.name}"
        else:
            if arr.shape[-1] == 4:
                arr = arr[..., :3]                  # drop alpha
            if all(np.array_equal(arr[..., 0], arr[..., k]) for k in range(1, arr.shape[-1])):
                arr = arr[..., 0]                   # grey saved as RGB
            else:
                note = f"{arr.shape[-1]} colour channels averaged (name a channel for a two-colour scan)"
                dt = arr.dtype
                arr = arr.astype(np.float64).mean(axis=-1)
                if np.issubdtype(dt, np.integer):
                    arr = arr.astype(np.float64)
                    ceiling = float(np.iinfo(dt).max)
                    return arr, str(dt), ceiling, f"{dt} maximum", note
    if arr.ndim != 2:
        raise WbError(f"{path.name}: cannot read a {arr.ndim}-D image (shape {arr.shape})")
    dt = arr.dtype
    if np.issubdtype(dt, np.integer):
        ceiling, src = float(np.iinfo(dt).max), f"{dt} maximum"
        mx = int(arr.max())
        if dt == np.uint16 and mx <= 4095:
            ceiling, src = 4095.0, "12-bit data in a 16-bit file (maximum <= 4095)"
        elif dt == np.uint16 and mx <= 16383:
            ceiling, src = 16383.0, "14-bit data in a 16-bit file (maximum <= 16383)"
    else:
        ceiling, src = max(1.0, float(np.nanmax(arr))), "floating point: no bit-depth ceiling (image maximum)"
    return arr.astype(np.float64), str(dt), ceiling, src, note


class Blot:
    def __init__(self, name, path, raw, dtype, ceiling, ceiling_source, inverted, inverted_source, note):
        self.name, self.path = name, Path(path)
        self.raw = raw
        self.dtype, self.ceiling, self.ceiling_source = dtype, ceiling, ceiling_source
        self.inverted, self.inverted_source, self.note = inverted, inverted_source, note
        self.signal = (ceiling - raw) if inverted else raw.copy()
        self.max_signal = float(self.signal.max())
        self.lanes: list[dict] = []            # {lane, x0, x1, center, role}
        self.labels: dict[int, str] = {}       # lane -> sample label
        self.excluded: dict[int, str] = {}     # lane -> reason (excluded in review or by the agent)
        self.film = False                      # film-like scan (nonlinear response)
        self.pitch = None
        self.sha = hashlib.sha256(np.ascontiguousarray(raw).tobytes()).hexdigest()

    @property
    def shape(self):
        return self.signal.shape

    def lane(self, k):
        for ln in self.lanes:
            if ln["lane"] == int(k):
                return ln
        raise WbError(f"{self.name}: no lane {k}; lanes are {[ln['lane'] for ln in self.lanes]}")

    def sample_lanes(self):
        return [ln for ln in self.lanes if ln["role"] == "sample"]

    def profile(self, ln):
        """Row profile of a lane: mean over its columns."""
        return self.signal[:, ln["x0"]:ln["x1"]].mean(axis=1)


def _detect_inverted(raw):
    """Dark bands on a light background: the background (median) is nearer the bright end."""
    lo, med, hi = np.percentile(raw, [0.5, 50, 99.5])
    return bool((med - lo) > (hi - med))


def _row_peaks(signal, x0=0, x1=None, max_peaks=8):
    """Band rows of the whole image (mean over columns x0:x1): row, relative height, FWHM."""
    prof = signal[:, x0:x1].mean(axis=1)
    h = len(prof)
    sm = ndi.gaussian_filter1d(prof, 1.5)
    base = ndi.grey_opening(sm, size=max(9, h // 4))
    d = sm - base
    if d.max() <= 0:
        return []
    pk, _ = find_peaks(d, prominence=0.08 * d.max(), distance=5)
    out = []
    for p in pk:
        half = d[p] / 2
        lft = p
        while lft > 0 and d[lft] > half:
            lft -= 1
        rgt = p
        while rgt < h - 1 and d[rgt] > half:
            rgt += 1
        out.append({"row": int(p), "height_rel": _r(d[p] / d.max(), 3), "fwhm_px": int(rgt - lft)})
    out.sort(key=lambda r: -r["height_rel"])
    return out[:max_peaks]


def _fit_grid(peaks, prom, width, n=None):
    """Lane centres on a regular grid fitted to the column-profile peaks. Returns (centres, pitch,
    off_grid): off_grid counts clear peaks (prominence at least 30% of the matched ones' median) that
    no lane of the grid explains, the sign of a wrong lane count."""
    peaks = np.asarray(peaks, float)
    prom = np.asarray(prom, float)
    if n is not None:
        n = int(n)
        if len(peaks) == 0:
            pitch = width / n
            return [pitch * (k + 0.5) for k in range(n)], pitch, 0
        best = None
        hi = width / max(n - 0.6, 1)
        # (the lanes may fill only part of the image, e.g. a film scan with a wide margin: down to a sixth of it)
        lo = max(4.0, width / (n * 6.0))
        topn = np.sort(prom)[::-1][:n]
        clear = prom >= 0.3 * float(np.median(topn))
        for pitch in np.linspace(lo, hi, 300):
            tol = 0.25 * pitch
            for p in peaks:
                for j in range(n):
                    c0 = p - j * pitch
                    if c0 < -0.3 * pitch or c0 + (n - 1) * pitch > width - 1 + 0.3 * pitch:
                        continue
                    k = np.clip(np.round((peaks - c0) / pitch), 0, n - 1)
                    hit = np.abs(peaks - (c0 + k * pitch)) < tol
                    # lanes matched first (prominence alone lets one overexposed lane pull the grid),
                    # then the share of the profile's prominence matched and how close the peaks sit to
                    # the nodes; ties go to the larger pitch (a half-pitch grid matches the same peaks
                    # with lanes in the gaps)
                    resid = np.abs(peaks - (c0 + k * pitch))[hit]
                    # a clear peak between two lanes of the comb is a lane the comb skipped (a double pitch, or the
                    # sheet's lanes are a run of a longer comb): it costs as much as a lane is worth
                    inside = (peaks > c0 - 0.5 * pitch) & (peaks < c0 + (n - 0.5) * pitch)
                    skipped = int(np.sum(inside & ~hit & clear))
                    # a lane counts fully on its node and half at the edge of the tolerance (combs are not
                    # perfectly regular, but a comb that only grazes its peaks, e.g. stretched to reach a bright
                    # marker blob beside the lanes, is worse than one through them)
                    fit = {}
                    for kk, rr in zip(k[hit], resid):
                        fit[kk] = max(fit.get(kk, 0.0), 1.0 - 0.5 * (rr / tol) ** 2)
                    score = (sum(fit.values()) + 0.5 * prom[hit].sum() / prom.sum() - 0.75 * skipped
                             - 0.2 * (resid.mean() / pitch if len(resid) else 0) + 1e-6 * pitch)
                    if best is None or score > best[0]:
                        best = (score, c0, pitch, hit.copy(), k.copy())
        _, c0, pitch, hit, k = best
        if hit.sum() >= 2 and len(set(k[hit])) >= 2:
            pitch, c0 = np.polyfit(k[hit], peaks[hit], 1)
        strong = prom >= 0.3 * float(np.median(prom[hit])) if hit.any() else prom > 0
        return [c0 + j * pitch for j in range(n)], float(pitch), int(np.sum(strong & ~hit))
    return _periodic_grid(peaks, prom)


def _periodic_grid(peaks, prom):
    """No lane count given: lanes are the regular comb that best explains the clear column-profile peaks. Peaks weaker
    than a quarter of the typical strong peak (membrane texture, specks, a faint smear) are not lanes by themselves;
    every pitch suggested by the spacing of the clear peaks (and half and a third of it) is tried, scored by the
    lanes it explains, less 1 per grid node inside the comb with no peak and 0.75 per clear peak outside it, so a
    half-pitch comb (a lane in every gap) and a double-pitch comb (every other lane) both lose to the true one."""
    order = np.argsort(peaks)
    peaks, prom = np.asarray(peaks, float)[order], np.asarray(prom, float)[order]
    if len(peaks) < 2:
        raise WbError("found fewer than two lanes in the column profile; give n_lanes (from the sheet) or "
                      "lane_boundaries")
    top = np.sort(prom)[::-1][:max(2, (len(prom) + 1) // 2)]
    strong = prom >= 0.25 * float(np.median(top))
    sp, spr = peaks[strong], prom[strong]
    if len(sp) < 2:
        raise WbError("found fewer than two clear lanes in the column profile; give n_lanes (from the sheet) or "
                      "lane_boundaries")
    cands = {float(d / k) for d in np.diff(sp) for k in (1, 2, 3) if d / k >= 4}
    cands.add(float(np.median(np.diff(sp))))
    best = None
    for pitch in sorted(cands):
        tol = 0.25 * pitch
        for c0 in sp:
            k = np.round((sp - c0) / pitch)
            hit = np.abs(sp - (c0 + k * pitch)) < tol
            ks = sorted(set(k[hit].astype(int)))
            if len(ks) < 2:
                continue
            # the comb is the run of grid nodes that pays best: lanes explained, less 1 per empty node inside it and
            # 0.75 per clear peak outside it (a stray peak far along the grid does not stretch the comb to it)
            for i in range(len(ks)):
                for j in range(i + 1, len(ks)):
                    inside = (k >= ks[i]) & (k <= ks[j]) & hit
                    n_in = j - i + 1
                    empty = (ks[j] - ks[i] + 1) - n_in
                    score = n_in - 1.0 * empty - 0.75 * int((~inside).sum()) + 1e-4 * pitch
                    if best is None or score > best[0]:
                        best = (score, pitch, c0, k[inside], sp[inside], spr[inside])
    if best is None:
        raise WbError("the column-profile peaks are not on a regular lane grid; give n_lanes (from the sheet) or "
                      "lane_boundaries")
    _, pitch, c0, k, hp, hpr = best
    # a comb is not extended by weak peaks at its ends (texture that happens to fall on the grid): end lanes weaker
    # than a quarter of the comb's median lane are dropped (give n_lanes to keep a faint end lane)
    order = np.argsort(k)
    k, hp, hpr = k[order], hp[order], hpr[order]
    while len(k) > 2:
        med = float(np.median(hpr))
        if hpr[0] < 0.25 * med:
            k, hp, hpr = k[1:], hp[1:], hpr[1:]
        elif hpr[-1] < 0.25 * med:
            k, hp, hpr = k[:-1], hp[:-1], hpr[:-1]
        else:
            break
    pitch, c0 = np.polyfit(k, hp, 1)
    kk = np.round((hp - c0) / pitch).astype(int)
    return [c0 + j * pitch for j in range(kk.min(), kk.max() + 1)], float(pitch), 0


def band_row_mask(signal):
    """Rows of the image's bands, for the column profile lanes are found from: the strongest band row whose column
    profile shows at least two clear lanes (peaks at least 30% of its strongest: a marker lane's bands show one, a
    sample band row every loaded lane), +- its FWHM (at least 3 px), and every
    other band row at least 40% as high whose column profile follows it (correlation >= 0.7: the same lanes). None
    when no band row shows two lanes. Averaging only these rows keeps membrane edges, texture and blank areas (most of
    a film scan) out of the lane profile. Returns (mask, (row, half-window)) of the band row chosen, or (None, None)."""
    h, w = signal.shape
    rp = _row_peaks(signal)
    if not rp:
        return None, None

    def window(p):
        hw = max(3, int(p["fwhm_px"]))
        return max(0, p["row"] - hw), min(h, p["row"] + hw + 1)

    def colprof(p):
        a, z = window(p)
        c = ndi.gaussian_filter1d(signal[a:z].mean(axis=0), max(1.0, w / 400))
        return c - ndi.grey_opening(c, size=max(5, w // 4))

    profs = [colprof(p) for p in rp]
    n_clear = []
    for c in profs:
        if c.max() <= 0:
            n_clear.append(0)
            continue
        _, pr = find_peaks(c, prominence=max(1e-12, 0.005 * c.max()), distance=max(3, w // 60))
        pr = pr["prominences"]
        n_clear.append(int(np.sum(pr >= 0.3 * pr.max())) if len(pr) else 0)
    i0 = next((i for i in range(len(rp)) if n_clear[i] >= 2), None)     # rp is strongest first
    if i0 is None:
        return None, None
    mask = np.zeros(h, bool)
    a0, z0 = window(rp[i0])
    mask[a0:z0] = True
    h0 = rp[i0]["height_rel"] or 1e-12
    for i, p in enumerate(rp):
        if i == i0 or (p["height_rel"] or 0) < 0.4 * h0:
            continue
        c, c0 = profs[i], profs[i0]
        if np.std(c) > 0 and np.std(c0) > 0 and np.corrcoef(c, c0)[0, 1] >= 0.7:
            a, z = window(p)
            mask[a:z] = True
    return mask, (rp[i0]["row"], max(3, int(rp[i0]["fwhm_px"])))


def find_lane_grid(signal, n_lanes=None, rows=None, width_frac=LANE_WIDTH_FRAC, band_rows=False):
    """Lanes from the column intensity profile on a fitted regular grid: the detection wb_detect_lanes runs (the DNA
    gel module, assays/gel.py, uses it too). With band_rows (and no rows given) the profile is the mean over the
    image's band rows only (band_row_mask). Returns {"lanes": [{lane, x0, x1, center, role, clipped}], "pitch",
    "off_grid" (clear peaks no lane explains), "n_peaks", "snapped" ({lane: px moved onto its own peak}),
    "profile_rows" (how many rows made the profile)}."""
    h, w = signal.shape
    r0, r1 = (int(rows[0]), int(rows[1])) if rows else (0, h)
    mask, brow = band_row_mask(signal) if band_rows and not rows else (None, None)
    if mask is not None and mask.sum() >= 3:
        prof = signal[mask].mean(axis=0)
    else:
        mask = None
        prof = signal[max(0, r0):min(h, r1)].mean(axis=0)
    sm = ndi.gaussian_filter1d(prof, max(1.0, w / 400))
    d = sm - ndi.grey_opening(sm, size=max(5, w // 4))
    # (not from the lane count: the lanes may fill only part of the image, e.g. a film scan with a wide margin)
    dist = max(3, w // (2 * max(int(n_lanes or 0), 30)))
    if band_rows:
        # the scan's frame (a dark line along the image edge, bright once inverted) is no lane and sets no scale
        m = max(3, w // 50)
        d = d.copy()
        d[:m], d[w - m:] = np.minimum(d[:m], 0), np.minimum(d[w - m:], 0)
    thr = (0.04 if n_lanes else 0.1) * d.max()
    if n_lanes:
        # one lane far brighter than the rest (a marker, an overloaded lane) must not push the weak
        # sample lanes under the threshold: scale it to the typical lane among the n strongest too
        _, p0 = find_peaks(d, prominence=max(1e-12, 0.005 * d.max()), distance=dist)
        top = np.sort(p0["prominences"])[-int(n_lanes):]
        if len(top):
            thr = min(thr, WEAK_LANE_FRAC * float(np.median(top)))
    pk, props = find_peaks(d, prominence=max(1e-12, thr), distance=dist)
    # a band is flat across most of its lane, so the profile's maximum lands anywhere on the plateau:
    # take the midpoint of the half-maximum crossings as the lane centre
    spans = {}
    for p, pr in zip(pk, props["prominences"]):
        half = d[p] / 2
        a, z = p, p
        while a > 0 and d[a - 1] > half:
            a -= 1
        while z < w - 1 and d[z + 1] > half:
            z += 1
        if (a, z) not in spans or pr > spans[(a, z)]:      # two peaks on one plateau are one lane
            spans[(a, z)] = float(pr)
    ref = [(a + z) / 2 for a, z in spans]
    prom = np.array(list(spans.values()))
    widths = np.array([z - a + 1 for a, z in spans], float)
    if band_rows and len(ref):
        # a lane is as wide as a lane: column peaks much narrower than the strong ones (a speck, membrane texture,
        # a scratch caught in the band rows) are not lanes, and strength is prominence x width
        area = prom * widths
        topw = widths[np.argsort(area)[::-1][:max(2, (len(area) + 1) // 3)]]
        keep = widths >= 0.4 * float(np.median(topw))
        if brow is not None:
            # ... and a lane carries the band: its own row profile peaks at the band row (a texture blob caught
            # in the band-row window peaks anywhere in it)
            r, hw = brow
            y0, y1 = max(0, r - 3 * hw), min(h, r + 3 * hw + 1)
            for i, (a, z) in enumerate(spans):
                rpf = ndi.gaussian_filter1d(signal[y0:y1, a:z + 1].mean(axis=1), 1.0)
                pk_r, pr_r = find_peaks(rpf, prominence=1e-12)
                pr_r = pr_r["prominences"]
                near = [q for q, v in zip(pk_r, pr_r) if abs(y0 + q - r) <= max(3, hw // 2) and v >= 0.5 * pr_r.max()]
                if not near:
                    keep[i] = False
        if keep.sum() >= 2:
            ref, prom = [r for r, k in zip(ref, keep) if k], area[keep]
        else:
            prom = area
    centers, pitch, off_grid = _fit_grid(ref, prom, w, n_lanes)
    # real combs are not perfectly regular (a marker lane set apart, a well loaded off-centre): a
    # lane with its own column peak near its grid node is centred on that peak; a lane without
    # one (empty) keeps the grid position
    snapped = {}
    if len(ref):
        refs = np.asarray(ref, float)
        for k, c in enumerate(centers):
            j = int(np.argmin(np.abs(refs - c)))
            if 0.5 < abs(refs[j] - c) <= LANE_SNAP_FRAC * pitch:
                snapped[k + 1] = float(refs[j] - c)
                centers[k] = float(refs[j])
    half = width_frac * pitch / 2
    lanes = []
    for k, c in enumerate(centers, 1):
        x0, x1 = int(round(c - half)), int(round(c + half))
        if lanes and x0 < lanes[-1]["x1"]:          # snapped neighbours never share columns
            x0 = lanes[-1]["x1"]
        lanes.append({"lane": k, "x0": max(0, x0), "x1": min(w, max(x1, x0 + 1)), "center": float(c),
                      "role": "sample", "clipped": x0 < 0 or x1 > w})
    return {"lanes": lanes, "pitch": pitch, "off_grid": off_grid, "n_peaks": len(ref), "snapped": snapped,
            "profile_rows": int(mask.sum()) if mask is not None else int(min(h, r1) - max(0, r0))}


def _looks_sideways(signal):
    """Bands running down the image instead of across it: the strongest column-profile peaks (of the transposed
    image) are less than half as wide as the strongest row-profile peaks, both with at least two peaks. Bands are
    narrow in the migration direction and lanes wide across it, so a blot the right way up shows the opposite."""
    rows = _row_peaks(signal, max_peaks=4)
    cols = _row_peaks(signal.T, max_peaks=4)
    if len(rows) < 2 or len(cols) < 2:
        return False
    fr = float(np.median([p["fwhm_px"] for p in rows[:3]]))
    fc = float(np.median([p["fwhm_px"] for p in cols[:3]]))
    return fc * 2 < fr


def _skew_angle(signal, max_deg=None):
    """The small rotation (degrees clockwise) that makes the bands horizontal. Measured on the bands only: a box
    around the strongest band row (+- twice its FWHM plus the drift a max_deg tilt gives over the bands' width),
    across the columns where that row's column profile is above 30% of its peak (the lanes), so membrane edges, the
    scan's frame and blotches do not steer it. The angle within +-max_deg whose row profile of the box (mean over
    columns, inner part no turned corner enters) has the most energy in its first differences wins: a tilt smears
    each band over several rows. A coarse 0.5-degree search, then 0.1 degree around the best; 0 below 0.15."""
    max_deg = DESKEW_MAX_DEG if max_deg is None else max_deg
    sig = np.asarray(signal, float)
    h, w = sig.shape
    rp = _row_peaks(sig)
    if rp:
        p = rp[0]
        hw = max(3, int(p["fwhm_px"]))
        c = sig[max(0, p["row"] - hw):p["row"] + hw + 1].mean(axis=0)
        c = c - np.median(c)
        on = np.where(c >= 0.3 * c.max())[0] if c.max() > 0 else np.array([], int)
        if len(on) >= 8:
            c0, c1 = int(on[0]), int(on[-1]) + 1
            drift = int(np.ceil(np.tan(np.radians(max_deg + 0.5)) * (c1 - c0) / 2))
            R = 2 * hw + 2 * drift + 2
            pad = drift + 2
            sig = sig[max(0, p["row"] - R):min(h, p["row"] + R + 1), max(0, c0 - pad):min(w, c1 + pad)]
    sig = sig - np.median(sig)
    hh, ww = sig.shape
    t = np.tan(np.radians(max_deg + 0.5))
    mr, mc = int(np.ceil(t * ww / 2)) + 1, int(np.ceil(t * hh / 2)) + 1   # the inner box no turned corner enters
    if hh - 2 * mr < 5 or ww - 2 * mc < 5:
        mr, mc = 0, 0

    def sharp(a):
        r = ndi.rotate(sig, -a, reshape=False, order=1, mode="nearest")[mr:hh - mr or None, mc:ww - mc or None]
        prof = r.mean(axis=1)
        return float(np.sum(np.diff(prof) ** 2))

    coarse = np.arange(-max_deg, max_deg + 1e-9, 0.5)
    a0 = float(coarse[int(np.argmax([sharp(a) for a in coarse]))])
    fine = np.arange(a0 - 0.5, a0 + 0.5 + 1e-9, 0.1)
    best = float(fine[int(np.argmax([sharp(a) for a in fine]))])
    return 0.0 if abs(best) < 0.15 else round(best, 2)


def _rotate_keep_clipped(raw, angle, clip_values):
    """raw turned by angle degrees clockwise (bilinear, same size, corners filled with the median); pixels at any of
    clip_values (clipped) are turned as a mask (nearest) and set back to that value."""
    out = ndi.rotate(raw, -angle, reshape=False, order=1, mode="constant", cval=float(np.median(raw)))
    for v in clip_values:
        m = raw == v
        if m.any():
            mr = ndi.rotate(m.astype(np.uint8), -angle, reshape=False, order=0, mode="constant", cval=0) > 0
            out[mr] = v
    return out


def border_median(img, x0, x1, y0, y1, width=BORDER_PX, segments="top_bottom"):
    """Image Studio's "Median" background of the box img[y0:y1, x0:x1] (x1, y1 exclusive): the median of the
    pixels in a border `width` px wide just outside the box, on the top and bottom, left and right, or all
    sides. Sides that fall outside the image are left out; with none left, the box's own edge pixels are used.
    Returns (background level per pixel, number of border pixels)."""
    h, w = img.shape
    parts = []
    if segments in ("top_bottom", "all"):
        parts += [img[max(0, y0 - width):y0, x0:x1], img[y1:min(h, y1 + width), x0:x1]]
    if segments in ("left_right", "all"):
        parts += [img[y0:y1, max(0, x0 - width):x0], img[y0:y1, x1:min(w, x1 + width)]]
    vals = np.concatenate([p.ravel() for p in parts]) if parts else np.array([])
    if vals.size == 0:
        box = img[y0:y1, x0:x1]
        vals = np.concatenate([box[:width].ravel(), box[-width:].ravel()])
    return float(np.median(vals)), int(vals.size)


def _profile_for_xcorr(signal):
    prof = signal.mean(axis=0)
    prof = prof - ndi.grey_opening(prof, size=max(5, len(prof) // 4))
    return (prof - prof.mean()) / (prof.std() + 1e-12)


def xcorr_offset(sig_a, sig_b, max_lag):
    """Column offset dx (b's column = a's column + dx) that best lines up the column profiles of two images of
    one membrane (lanes appear as peaks in both). Returns (dx, Pearson r at dx)."""
    pa, pb = _profile_for_xcorr(sig_a), _profile_for_xcorr(sig_b)
    best = (0, -2.0)
    for lag in range(-int(max_lag), int(max_lag) + 1):
        a0, a1 = max(0, -lag), min(len(pa), len(pb) - lag)
        if a1 - a0 < max(10, min(len(pa), len(pb)) // 2):
            continue
        x, y = pa[a0:a1], pb[a0 + lag:a1 + lag]
        r = float(np.corrcoef(x, y)[0, 1]) if x.std() > 0 and y.std() > 0 else -1.0
        if r > best[1]:
            best = (lag, r)
    return best


def register_lanes(lanes, sig_b, max_lag):
    """Column offset dx that puts the given lanes (x0, x1 on another image of the membrane) onto the stained lanes
    of image b: the dx maximizing the summed column signal of b inside the moved lanes, all lanes inside b.
    Whole-lane stains are bright in every loaded lane, so the sum peaks when each lane sits on its own stained
    lane; a one-lane slip puts a lane on the marker, an empty well or bare membrane and loses signal.
    Returns (dx, runner-up ratio): the second-best local maximum's score / the best (near 1 = ambiguous)."""
    prof = sig_b.mean(axis=0)
    prof = prof - ndi.grey_opening(prof, size=max(5, len(prof) // 3))
    cs = np.concatenate([[0.0], np.cumsum(prof)])
    w = len(prof)
    lo = -min(ln["x0"] for ln in lanes)
    hi = w - max(ln["x1"] for ln in lanes)
    lags = [d for d in range(int(-max_lag), int(max_lag) + 1) if lo <= d <= hi]
    if not lags:
        raise WbError("the lanes do not fit inside the total-protein image at any offset; give offset_px or "
                      "lane_boundaries")
    score = np.array([sum(cs[ln["x1"] + d] - cs[ln["x0"] + d] for ln in lanes) for d in lags])
    i = int(np.argmax(score))
    peaks, _ = find_peaks(np.r_[-np.inf, score, -np.inf])
    others = [score[p - 1] for p in peaks if abs(lags[p - 1] - lags[i]) > 3]
    ratio = float(max(others) / score[i]) if others and score[i] > 0 else 0.0
    return int(lags[i]), ratio


def linear_window(load, sig, r2_min=LIN_R2, max_dev=LIN_MAX_DEV):
    """The widest run of consecutive points (sorted by load, at least 3) whose straight-line fit has R^2 >= r2_min
    and every point within max_dev of the line. Returns (i, j, slope, intercept, r2) for points i..j, or None."""
    load, sig = np.asarray(load, float), np.asarray(sig, float)
    n = len(load)
    best = None
    for i in range(n):
        for j in range(i + 2, n):
            x, y = load[i:j + 1], sig[i:j + 1]
            slope, icpt = np.polyfit(x, y, 1)
            pred = icpt + slope * x
            ss = np.sum((y - y.mean()) ** 2)
            r2 = 1 - np.sum((y - pred) ** 2) / ss if ss > 0 else 0.0
            dev = np.max(np.abs(y - pred) / np.maximum(np.abs(pred), 1e-12))
            if slope <= 0 or r2 < r2_min or dev > max_dev:
                continue
            key = (j - i, r2)
            if best is None or key > best[0]:
                best = (key, (i, j, float(slope), float(icpt), float(r2)))
    return best[1] if best else None


def _box_key(lane):
    return str(int(lane))


# ------------------------------------------------------------------ image sets (one figure / membrane)
FIGURE_KEY_RE = re.compile(r"(?<![a-z])(?:supp(?:lementary)?[_\-\s.]*)?(fig(?:ure)?|panel)[_\-\s.]*(s?\d+)", re.I)


def figure_key(stem):
    """The figure an image file belongs to, from its name ('Figure9_gel1_x' -> 'figure 9'), or None."""
    m = FIGURE_KEY_RE.search(str(stem))
    return f"figure {m.group(2).lower()}" if m else None


def _first_token(stem):
    return re.split(r"[_\-\s.]+", str(stem).strip())[0].lower()


def _transform_text(ts):
    parts = []
    for t in ts or []:
        if t.get("rotate"):
            parts.append(f"rotate {t['rotate']}")
        if t.get("deskew_deg"):
            parts.append(f"deskew {t['deskew_deg']:g} deg")
        if t.get("crop"):
            parts.append(f"crop {t['crop']}")
    return ", ".join(parts) or "none"


# ------------------------------------------------------------------ session
class WesternBlotSession:
    def __init__(self, store: ArtifactStore):
        self.store = store
        self.blots: "OrderedDict[str, Blot]" = OrderedDict()
        self.ladders: dict[str, dict] = {}
        self.bands: "OrderedDict[tuple, dict]" = OrderedDict()   # (blot, target) -> {window, params, lanes}
        self.norm: "OrderedDict[tuple, dict]" = OrderedDict()    # (blot, target) -> {loading, control, lanes}
        self.tp: "OrderedDict[str, dict]" = OrderedDict()        # total-protein blot -> {lanes, rows, ...}
        self.linear: "OrderedDict[tuple, dict]" = OrderedDict()  # (blot, target) -> linear-range fit
        self.summary = None
        self.replicates = None                                   # per biological replicate (summarize replicates=)
        self.findings: list[Finding] = []
        self.ops: list[dict] = []
        self.figures = True

    # ------------------------------------------------------------ helpers
    def _record(self, op, **kw):
        self.ops.append({"op": op, **kw})

    def _add(self, f: Finding):
        key = (f.code, tuple(sorted(map(str, f.samples))))
        self.findings = [g for g in self.findings if (g.code, tuple(sorted(map(str, g.samples)))) != key]
        self.findings.append(f)
        return f

    def _drop(self, code, sample):
        self.findings = [g for g in self.findings if not (g.code == code and sample in g.samples)]

    def _image_sets(self):
        """{set name: [blots]} for images that belong together: the same figure in the file name, else the same
        first name token shared by two or more files. Blots of a set that is a single file are left out."""
        files = {}
        for b in self.blots.values():
            files.setdefault(b.path, []).append(b)
        tok = {}
        for p in files:
            tok.setdefault(_first_token(p.stem), set()).add(p)
        out = {}
        for p, bl in files.items():
            key = figure_key(p.stem)
            if key is None and len(tok.get(_first_token(p.stem), ())) >= 2:
                key = f"the '{_first_token(p.stem)}' images"
            if key is not None:
                out.setdefault(key, []).extend(bl)
        return {k: v for k, v in out.items() if len({b.path for b in v}) >= 2}

    def _set_of(self, b):
        return next(((k, v) for k, v in self._image_sets().items() if b in v), (None, []))

    def _check_transform_sets(self):
        """wb.transform_inconsistent: in one set of images (a figure, a membrane's exposures), some files were turned,
        deskewed or cropped (transform) and others not, or they were turned by different angles."""
        self.findings = [f for f in self.findings if f.code != "wb.transform_inconsistent"]
        for key, bl in self._image_sets().items():
            done = [b for b in bl if getattr(b, "transforms", None)]
            if not done:
                continue
            done_files = {b.path for b in done}
            bare = [b for b in bl if not getattr(b, "transforms", None) and b.path not in done_files]
            rot = {b.name: sum(int(t.get("rotate") or 0) for t in b.transforms) % 360 for b in done}
            with_txt = "; ".join(f"{b.name}: {_transform_text(b.transforms)}" for b in done[:4])
            if bare:
                self._add(Finding("wb.transform_inconsistent", "warn",
                                  f"{', '.join(b.name for b in bare)} belong(s) to {key} with {with_txt}, but "
                                  "was loaded without a transform. Images of one figure or membrane usually need the "
                                  "same turn and a crop to the same membrane region; a lane grid found on the whole "
                                  "image can then miss the lanes (wb.lane_count_mismatch). Load it with its transform "
                                  "(wb_load transform {blot: {rotate, deskew, crop}}), or say why it needs none.",
                                  sorted(b.name for b in bare),
                                  {"set": key, "without": [b.name for b in bare],
                                   "with": {b.name: b.transforms for b in done}}))
            elif len(set(rot.values())) > 1:
                self._add(Finding("wb.transform_inconsistent", "warn",
                                  f"the images of {key} were turned by different angles ({rot}): check that each is "
                                  "upright with lane 1 on the left.", sorted(rot), {"set": key, "rotate": rot}))

    def _transform_hint(self, b):
        """A sentence for wb.lane_count_mismatch about the transform of this blot and its set."""
        if getattr(b, "transforms", None):
            return ""
        key, bl = self._set_of(b)
        done = [x for x in bl if getattr(x, "transforms", None)]
        if done:
            return (f" Other images of {key} were loaded with a transform ("
                    + "; ".join(f"{x.name}: {_transform_text(x.transforms)}" for x in done[:3])
                    + ") and this one was not: load it with the same transform before finding lanes.")
        return (" The image was not transformed: if it holds more than this membrane (a second strip or panel, a "
                "ladder, labels) or is turned, crop or rotate it first (wb_load transform), then find the lanes.")

    def blot(self, name) -> Blot:
        if not self.blots:
            raise WbError("no blot images loaded; call wb_load first")
        key = str(name)
        if key not in self.blots:
            key = clean_id_part(Path(key).stem)
        if key not in self.blots:
            raise WbError(f"unknown blot {name!r}; blots are {list(self.blots)}")
        return self.blots[key]

    def _bandset(self, blot, target):
        key = (self.blot(blot).name, clean_id_part(str(target).lower()))
        if key not in self.bands:
            have = [f"{b}:{t}" for b, t in self.bands]
            raise WbError(f"no bands for {target!r} on {blot!r}; call wb_detect_bands first (have {have})")
        return key, self.bands[key]

    # --------------------------------------------------------------- load
    def load(self, paths, names=None, inverted="auto", channel=None, imaging="auto"):
        if imaging not in ("auto", "film", "digital"):
            raise WbError("imaging is 'auto', 'film' (X-ray film scan) or 'digital' (CCD/CMOS imager, laser scanner)")
        names = {str(k): str(v) for k, v in (names or {}).items()}
        seen = {}
        resolved = {}
        for p in paths:
            p = Path(p)
            name = clean_id_part(names.get(p.name) or names.get(p.stem) or p.stem)
            try:
                raw, dt, ceil, csrc, note = read_blot(p, channel)
            except Exception as e:  # noqa: BLE001 - one bad file must not stop the rest
                self._add(Finding("wb.unreadable_file", "warn", f"{p.name} could not be read as an image: {e}",
                                  [p.name], {}))
                continue
            if inverted == "auto":
                inv, isrc = _detect_inverted(raw), "auto (background brighter than bands)"
                if not inv:
                    isrc = "auto (bands brighter than background)"
            else:
                if isinstance(inverted, str):           # "true" / "false" as text from a model
                    inverted = inverted.strip().lower() in ("true", "yes", "1")
                inv, isrc = bool(inverted), "given"
                looks = _detect_inverted(raw)
                if inv != looks:
                    self._add(Finding("wb.polarity_contradicts_image", "warn",
                                      f"{name}: inverted={inv} was given, but the image has "
                                      f"{'dark bands on a light background' if looks else 'bright bands on a dark background'} "
                                      f"({'film or a colorimetric scan' if looks else 'a fluorescence or chemiluminescence imager'}): "
                                      "the bands are now measured as their opposite. Load it again with inverted='auto' "
                                      "unless you are sure.", [name], {"given": inv, "detected": looks}))
            b = Blot(name, p, raw, dt, ceil, csrc, inv, isrc, note)
            if name in self.blots:          # loaded again (a later wb_load call): its earlier lanes and results go
                self._forget(name)
            if b.sha in seen:
                self._add(Finding("wb.duplicate_image", "warn",
                                  f"{name} has exactly the same pixels as {seen[b.sha]}: one file saved twice, so "
                                  "it is not an independent blot or exposure.", sorted([name, seen[b.sha]]), {}))
            seen.setdefault(b.sha, name)
            if p.suffix.lower() in (".jpg", ".jpeg"):
                self._add(Finding("wb.lossy_format", "info",
                                  f"{p.name} is a JPEG: lossy compression changes pixel values; quantify from the "
                                  "imager's TIFF export when there is one.", [name], {}))
            b.film = imaging == "film" or (imaging == "auto" and inv and dt == "uint8")
            if b.film:
                self._add(Finding("wb.film_nonlinear", "warn",
                                  f"{name} looks like a scanned film ({'given' if imaging == 'film' else '8-bit, dark bands on a light background'}). "
                                  "Film darkens nonlinearly with the amount of light (a sigmoid in optical density) and "
                                  "saturates before the scanner's ceiling, so a band can be saturated without clipped "
                                  "pixels, and band ratios are compressed at both ends. Report densities as "
                                  "semi-quantitative unless a dilution series (wb_linear_range) or several exposures "
                                  "show the bands are in the linear range; quantify from a digital imager when there is one.",
                                  [name], {"dtype": dt, "inverted": inv}))
            elif dt == "uint8" and not b.note:
                self._add(Finding("wb.eight_bit", "info",
                                  f"{name} is an 8-bit image (256 grey levels): weak bands are coarsely quantized and the "
                                  "dynamic range is narrow; use the imager's 16-bit export when there is one.", [name], {}))
            if _looks_sideways(b.signal):
                self._add(Finding("wb.maybe_rotated", "info",
                                  f"{name}: the bands look vertical (the column profile has narrow band-like peaks, the "
                                  "row profile broad lane-like ones): the image may be turned 90 degrees. Rotate it "
                                  "(wb_load transform {rotate: 90 or 270}) before finding lanes if so.", [name], {}))
            self.blots[name] = b
            resolved[name] = {"inverted": inv, "ceiling": ceil, "film": b.film}
            self._display_image(b)
        if not self.blots:
            raise WbError("no readable blot images")
        self._record("load", files=[Path(p).name for p in paths], names=names or None, inverted=inverted,
                     channel=channel, imaging=imaging, _resolved=resolved)
        if any(getattr(b, "transforms", None) for b in self.blots.values()):
            self._check_transform_sets()       # images loaded in an earlier call with a transform: compare with them
        return self.describe()

    def _forget(self, name):
        """Drop what the session holds for a blot that is loaded again: lanes go with the old Blot; ladders,
        bands, results and the findings about it (not those about other blots) are cleared."""
        self.ladders.pop(name, None)
        self.tp.pop(name, None)
        for dct in (self.bands, self.norm, self.linear):
            for k in [k for k in dct if k[0] == name]:
                dct.pop(k)
        for k in [k for k, v in self.norm.items() if (v.get("loading") or ("",))[0] == name]:
            self.norm.pop(k)
        self.findings = [f for f in self.findings
                         if not any(str(x) == name or str(x).startswith(name + "/") for x in f.samples)]

    def _display_image(self, b: Blot):
        """A grey 8-bit PNG of the blot (bands dark, contrast from the 0.5-99.8th percentiles), at most DISPLAY_MAX_PX
        on its long side, stored as wb/<blot>/image: the picture the review and the final figure draw on. Its
        provenance holds the scale (display px per image px) and the image size."""
        if not self.figures:
            return
        from skimage.io import imsave
        from skimage.transform import resize
        from ..artifacts import Artifact
        h, w = b.shape
        lo, hi = (float(v) for v in np.percentile(b.signal, [0.5, 99.8]))
        img = 1 - np.clip((b.signal - lo) / max(hi - lo, 1e-12), 0, 1)
        scale = min(1.0, DISPLAY_MAX_PX / max(h, w))
        if scale < 1:
            img = resize(img, (max(1, round(h * scale)), max(1, round(w * scale))), anti_aliasing=True)
        aid = f"wb/{b.name}/image"
        path = self.store.dir / (aid.replace("/", "__") + ".png")
        imsave(path, np.round(255 * img).astype(np.uint8), check_contrast=False)
        self.store._put(Artifact(aid, "figure", None, "", f"{b.name}: blot image (display copy, bands dark)",
                                 str(path.relative_to(self.store.run_dir)),
                                 {"tool": "wb_load", "scale": scale, "width_px": w, "height_px": h,
                                  "display_width_px": int(img.shape[1]), "display_height_px": int(img.shape[0]),
                                  "contrast": [lo, hi], "inverted": b.inverted}))

    def describe(self):
        out = []
        for b in self.blots.values():
            out.append({"blot": b.name, "file": b.path.name, "height_px": b.shape[0], "width_px": b.shape[1],
                        "dtype": b.dtype, "bit_depth_ceiling": b.ceiling, "ceiling_source": b.ceiling_source,
                        "inverted": b.inverted, "inverted_source": b.inverted_source, "film_like": b.film,
                        "background_median": _r(np.median(b.signal), 1), "max_signal": _r(b.max_signal, 1),
                        "pct_pixels_at_ceiling": _r(100 * np.mean(b.signal >= b.ceiling), 3),
                        "band_rows": _row_peaks(b.signal), "note": b.note or None,
                        "lanes": len(b.lanes)})
        return {"blots": out}

    # ---------------------------------------------------------- transform
    def transform(self, blot, rotate=0, deskew=None, crop=None):
        """Turn and cut a blot image before lanes are found: rotate by 90/180/270 degrees clockwise (exact), deskew by
        a small angle (degrees clockwise, or 'auto': the angle within +-DESKEW_MAX_DEG that makes the band rows
        sharpest, i.e. bands horizontal), then crop to [x0, y0, x1, y1] (px of the turned image, x1/y1 exclusive).
        A deskew interpolates (bilinear); pixels clipped at the ceiling or the image maximum stay clipped (they are
        turned as a mask), so the saturation check still finds them. Lanes, bands and every result of this blot are
        cleared (find them again); the step is recorded and replayed."""
        b = self.blot(blot)
        rot = int(rotate or 0) % 360
        if rot not in (0, 90, 180, 270):
            raise WbError("rotate is 0, 90, 180 or 270 (degrees clockwise); use deskew for a small angle")
        raw = b.raw
        flat = self._clip_value(b)
        if rot:
            raw = np.rot90(raw, k=-rot // 90)               # clockwise
        angle = 0.0
        if deskew is not None and str(deskew).strip().lower() not in ("", "0", "none", "false"):
            if str(deskew).strip().lower() == "auto":
                sig = (b.ceiling - raw) if b.inverted else raw
                angle = _skew_angle(sig)
            else:
                try:
                    angle = float(deskew)
                except ValueError:
                    raise WbError("deskew is 'auto' or an angle in degrees (clockwise)") from None
                if abs(angle) > 20:
                    raise WbError("deskew is for small angles (|angle| <= 20 degrees); use rotate for 90/180/270")
            if abs(angle) >= 0.05:
                raw = _rotate_keep_clipped(raw, angle, flat)
        h, w = raw.shape
        box = None
        if crop:
            x0, y0, x1, y1 = (round(float(v)) for v in crop)
            x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
            if x1 - x0 < 8 or y1 - y0 < 8:
                raise WbError(f"crop {list(crop)} leaves less than 8 x 8 px of the {w} x {h} image (after rotation)")
            raw = raw[y0:y1, x0:x1]
            box = [x0, y0, x1, y1]
        b.raw = np.ascontiguousarray(raw)
        b.signal = (b.ceiling - b.raw) if b.inverted else b.raw.copy()
        b.max_signal = float(b.signal.max())
        cleared = bool(b.lanes) or any(k[0] == b.name for k in self.bands)
        b.lanes, b.pitch, b.excluded = [], None, {}
        self.ladders.pop(b.name, None)
        self.tp.pop(b.name, None)
        for dct in (self.bands, self.norm, self.linear):
            for k in [k for k in dct if k[0] == b.name]:
                dct.pop(k)
        for k in [k for k, v in self.norm.items() if (v.get("loading") or ("",))[0] == b.name]:
            self.norm.pop(k)
        self.findings = [f for f in self.findings
                         if not any(str(x) == b.name and f.code not in ("wb.film_nonlinear", "wb.eight_bit",
                                                                        "wb.lossy_format", "wb.duplicate_image",
                                                                        "wb.polarity_contradicts_image", "wb.transformed")
                                    or str(x).startswith(b.name + "/") for x in f.samples)]
        b.transforms = getattr(b, "transforms", []) + [{"rotate": rot, "deskew_deg": _r(angle, 2), "crop": box}]
        if abs(angle) >= 0.05:
            self._add(Finding("wb.transformed", "info",
                              f"{b.name} was deskewed by {angle:.2f} degrees (bilinear interpolation; clipped pixels "
                              "kept clipped). Densities are sums of interpolated pixels: compare lanes within this "
                              "image, not with an image that was not turned.", [b.name], {"deskew_deg": _r(angle, 2)}))
        self._record("transform", blot=b.name, rotate=rot, deskew=deskew, crop=list(crop) if crop else None,
                     _resolved={"deskew_deg": _r(angle, 3), "crop": box, "shape": [int(h), int(w)]})
        self._check_transform_sets()
        self._display_image(b)
        return {"blot": b.name, "rotated_deg": rot, "deskew_deg": _r(angle, 2), "crop": box,
                "height_px": b.shape[0], "width_px": b.shape[1],
                "cleared": "lanes, bands and results of this blot (detect lanes again)" if cleared else None,
                "band_rows": _row_peaks(b.signal)}

    @staticmethod
    def _clip_value(b):
        """Raw values of clipped pixels: the ceiling (in raw units) and a flat image maximum (MIN_FLAT_PX pixels)."""
        vals = [0.0 if b.inverted else float(b.ceiling)]
        top = float(b.signal.max())
        if np.sum(b.signal >= top) >= MIN_FLAT_PX:
            vals.append(float(b.ceiling - top) if b.inverted else top)
        return vals

    # -------------------------------------------------------------- lanes
    def detect_lanes(self, blot, n_lanes=None, lane_boundaries=None, lanes_from=None, rows=None,
                     lane_labels=None, width_frac=LANE_WIDTH_FRAC, exclude_lanes=None, exclude_reason=None):
        b = self.blot(blot)
        h, w = b.shape
        n_peaks = None
        prev_labels = dict(b.labels)
        src = self.blot(lanes_from) if lanes_from else None
        if src is not None and not src.lanes:
            raise WbError(f"detect lanes on {src.name} first")
        if lane_boundaries:
            # boundaries win over lanes_from (a review moved the lanes of a copied blot); labels still come from it
            lanes = []
            for k, bd in enumerate(lane_boundaries, 1):
                x0, x1 = int(round(bd[0])), int(round(bd[1]))
                if not 0 <= x0 < x1 <= w:
                    raise WbError(f"lane {k} boundaries {bd} are outside the image width {w}")
                lanes.append({"lane": k, "x0": x0, "x1": x1, "center": (x0 + x1) / 2, "role": "sample"})
            if src is not None and len(src.lanes) == len(lanes):
                for ln, sl in zip(lanes, src.lanes):
                    ln["role"] = sl["role"] if sl["role"] != "excluded" else "sample"
            b.lanes = lanes
            b.pitch = float(np.median(np.diff([ln["center"] for ln in lanes]))) if len(lanes) > 1 else None
            how = "given boundaries"
        elif src is not None:
            if src.shape[1] != w:
                raise WbError(f"{src.name} is {src.shape[1]} px wide and {b.name} {w} px: lanes cannot be copied "
                              "(for a total-protein image scanned separately use wb_total_protein, which registers "
                              "the lanes)")
            b.lanes = [dict(ln) for ln in src.lanes]
            for ln in b.lanes:
                if ln["role"] == "excluded":
                    ln["role"] = "sample"          # exclusions are set below, from this blot's and the source's
            b.pitch = src.pitch
            how = f"copied from {src.name}"
        else:
            grid = find_lane_grid(b.signal, n_lanes, rows, width_frac, band_rows=True)
            lanes, pitch, off_grid = grid["lanes"], grid["pitch"], grid["off_grid"]
            n_peaks, snapped = grid["n_peaks"], grid["snapped"]
            if any(abs(v) > LANE_SNAP_NOTE_FRAC * pitch for v in snapped.values()):
                big = {k: round(v, 1) for k, v in snapped.items() if abs(v) > LANE_SNAP_NOTE_FRAC * pitch}
                self._add(Finding("wb.uneven_lane_spacing", "info",
                                  f"{b.name}: lanes {sorted(big)} sit off the regular lane grid (by {big} px); each "
                                  "was centred on its own column-profile peak. Check the lane overlay.", [b.name],
                                  {"shift_px": big, "pitch_px": _r(pitch, 2)}))
            else:
                self._drop("wb.uneven_lane_spacing", b.name)
            b.lanes, b.pitch = lanes, pitch
            how = ("column-profile peaks on a fitted lane grid" + ("" if rows or grid["profile_rows"] >= h else
                                                                    f" (profile from the {grid['profile_rows']} band rows)"))
            if n_lanes and off_grid:
                hint = self._transform_hint(b)
                self._add(Finding("wb.lane_count_mismatch", "warn",
                                  f"{b.name}: {off_grid} clear lane peak(s) in the column profile fall between the "
                                  f"{n_lanes} lanes of the fitted grid: the lane count may be wrong or the lanes "
                                  "unevenly spaced. Check the count on the sheet; give lane_boundaries if the grid "
                                  "is off." + hint, [b.name],
                                  {"n_lanes": int(n_lanes), "peaks_off_grid": off_grid, "peaks_found": n_peaks,
                                   **({"transform_hint": hint.strip()} if hint else {})}))
            else:
                self._drop("wb.lane_count_mismatch", b.name)
            if any(ln["clipped"] for ln in lanes):
                self._add(Finding("wb.lane_outside_image", "warn",
                                  f"{b.name}: the fitted lane grid runs past the image edge; the lane count or "
                                  "the crop may be wrong.", [b.name], {}))
        if lane_labels:
            labels = list(lane_labels)
            if len(labels) != len(b.lanes):
                raise WbError(f"{len(labels)} lane labels for {len(b.lanes)} lanes")
            b.labels = {ln["lane"]: str(lab) for ln, lab in zip(b.lanes, labels)}
        elif src is not None and (not lane_boundaries or len(src.lanes) == len(b.lanes)):
            b.labels = dict(src.labels)
        elif len(prev_labels) == len(b.lanes):
            b.labels = prev_labels
        else:
            b.labels = {}
        # excluded lanes keep their place but are not quantified (a torn lane, a bubble, a wrong sample)
        b.excluded = {k: v for k, v in (src.excluded.items() if src is not None else [])
                      if any(ln["lane"] == k for ln in b.lanes)}
        nums = {ln["lane"] for ln in b.lanes}
        for k in exclude_lanes or []:
            if int(k) not in nums:
                raise WbError(f"{b.name}: no lane {k} to exclude; lanes are {sorted(nums)}")
            b.excluded[int(k)] = str(exclude_reason or "excluded")
        for ln in b.lanes:
            if ln["lane"] in b.excluded:
                ln["role"] = "excluded"
        # per-lane column signal, so a text-only reader can see empty lanes
        colsig = [float(b.signal[:, ln["x0"]:ln["x1"]].mean()) for ln in b.lanes]
        bg = float(np.percentile(b.signal, 10))
        med = float(np.median([c - bg for c in colsig])) or 1e-12
        self.store.number(f"wb/{b.name}/n_lanes", len(b.lanes), "", f"{b.name}: lanes",
                          {"tool": "wb_detect_lanes", "how": how})
        self._lanes_table(b)
        self._record("detect_lanes", blot=b.name, n_lanes=n_lanes, lane_boundaries=lane_boundaries,
                     lanes_from=lanes_from, rows=rows, lane_labels=lane_labels, width_frac=width_frac,
                     exclude_lanes=[int(k) for k in exclude_lanes] if exclude_lanes else None,
                     exclude_reason=exclude_reason)
        self._overlay(b)
        return {"blot": b.name, "method": how, "pitch_px": _r(b.pitch, 2), "width_frac": width_frac,
                "lanes": [{"lane": ln["lane"], "label": b.labels.get(ln["lane"]), "x0": ln["x0"], "x1": ln["x1"],
                           "column_signal_rel": _r((c - bg) / med, 2)}
                          | ({"excluded": b.excluded[ln["lane"]]} if ln["lane"] in b.excluded else {})
                          for ln, c in zip(b.lanes, colsig)],
                "band_rows": _row_peaks(b.signal, b.lanes[0]["x0"], b.lanes[-1]["x1"]) if b.lanes else []}

    def _lanes_table(self, b: Blot):
        df = pd.DataFrame([{"lane": ln["lane"], "label": b.labels.get(ln["lane"]), "x0": ln["x0"], "x1": ln["x1"],
                            "center": ln["center"], "role": ln["role"], "excluded": b.excluded.get(ln["lane"])}
                           for ln in b.lanes])
        self.store.table(f"wb/{b.name}/lanes", df, f"{b.name}: lane positions (image px; x1 exclusive)",
                         {"tool": "wb_detect_lanes", "width_px": b.shape[1], "height_px": b.shape[0]})

    # ------------------------------------------------------------- ladder
    def ladder(self, blot, lane, sizes_kda, rows=None):
        b = self.blot(blot)
        ln = b.lane(lane)
        sizes = sorted((float(s) for s in sizes_kda), reverse=True)   # big proteins migrate least
        prof = b.profile(ln)
        r0, r1 = (int(rows[0]), int(rows[1])) if rows else (0, len(prof))
        seg = ndi.gaussian_filter1d(prof[r0:r1], 1.0)
        seg = seg - ndi.grey_opening(seg, size=max(9, len(seg) // 4))
        pk, props = find_peaks(seg, prominence=0.05 * max(seg.max(), 1e-12), distance=3)
        if len(pk) < len(sizes):
            raise WbError(f"lane {lane} of {b.name} shows {len(pk)} ladder bands but {len(sizes)} sizes were given; "
                          "give the sizes visible on this blot, or a row range")
        top = np.sort(pk[np.argsort(props["prominences"])[::-1][:len(sizes)]]) + r0
        y = np.log10(sizes)
        slope, icpt = np.polyfit(top, y, 1)
        pred = icpt + slope * top
        r2 = 1 - np.sum((y - pred) ** 2) / max(np.sum((y - y.mean()) ** 2), 1e-12)
        ln["role"] = "ladder"
        self.ladders[b.name] = {"lane": int(lane), "slope": float(slope), "intercept": float(icpt), "r2": float(r2),
                                "rows": [int(t) for t in top], "sizes_kda": sizes}
        self.store.number(f"wb/{b.name}/ladder/r2", r2, "", f"{b.name}: ladder fit R^2 of log10(MW) vs row",
                          {"tool": "wb_ladder"})
        self.store.table(f"wb/{b.name}/ladder", pd.DataFrame({"row": [int(t) for t in top], "kda": sizes}),
                         f"{b.name}: ladder bands (row, kDa) in lane {lane}",
                         {"tool": "wb_ladder", "lane": int(lane), "slope": float(slope), "intercept": float(icpt)})
        self._lanes_table(b)
        if r2 < 0.98:
            self._add(Finding("wb.ladder_poor_fit", "warn",
                              f"{b.name}: log10(MW) vs migration fits the ladder with R^2 = {r2:.3f}; band sizes "
                              "from it are approximate (check the sizes given match the bands visible).",
                              [b.name], {"r2": _r(r2, 4)}))
        self._record("ladder", blot=b.name, lane=int(lane), sizes_kda=list(sizes_kda), rows=rows)
        return {"blot": b.name, "lane": int(lane), "r2": _r(r2, 4),
                "bands": [{"row": int(t), "kda": s, "fit_kda": _r(10 ** p, 1)} for t, s, p in zip(top, sizes, pred)]}

    def row_for_kda(self, blot, kda):
        lad = self.ladders.get(self.blot(blot).name)
        if lad is None:
            # a ladder on another image of the same membrane (same height) serves too
            lad = next((v for k, v in self.ladders.items() if self.blots[k].shape == self.blot(blot).shape), None)
        if lad is None:
            raise WbError("no ladder fitted; call wb_ladder with the ladder lane and its sizes first")
        return (np.log10(float(kda)) - lad["intercept"]) / lad["slope"]

    # -------------------------------------------------------------- bands
    def detect_bands(self, blot, target, rows=None, position=None, window=None, mw_kda=None, lanes=None, boxes=None):
        b = self.blot(blot)
        if not b.lanes:
            raise WbError(f"detect lanes on {b.name} first (wb_detect_lanes)")
        h, w = b.shape
        boxes = {int(k): [int(round(float(v))) for v in bx] for k, bx in (boxes or {}).items()}
        for k, bx in boxes.items():
            b.lane(k)
            if len(bx) != 4 or not (0 <= bx[0] < bx[2] <= w and 0 <= bx[1] < bx[3] <= h) or bx[3] - bx[1] < 3:
                raise WbError(f"band box for lane {k} must be [x0, y0, x1, y1] inside the {w} x {h} image (x1, y1 "
                              f"exclusive, at least 3 rows); got {bx}")
        tname = clean_id_part(str(target).lower())
        self._drop("wb.band_row_assumed", f"{b.name}/{tname}")
        half = int(window) if window else DEFAULT_HALF_WINDOW
        if rows:
            r0, r1 = int(rows[0]), int(rows[1])
            src = "rows given"
        elif position is not None:
            r0, r1 = int(position) - half, int(position) + half
            src = f"row {position} +- {half}"
        elif mw_kda is not None:
            pos = self.row_for_kda(b.name, mw_kda)
            r0, r1 = int(round(pos)) - half, int(round(pos)) + half
            src = f"{mw_kda} kDa from the ladder (row {pos:.0f}) +- {half}"
        else:
            pk = _row_peaks(b.signal, b.lanes[0]["x0"], b.lanes[-1]["x1"])
            strong = [p for p in pk if p["height_rel"] >= 0.5]
            if len(strong) != 1 and boxes:
                # the hand-set boxes give the window
                ys = [v for bx in boxes.values() for v in (bx[1], bx[3])]
                strong = [{"row": (min(ys) + max(ys)) // 2, "fwhm_px": max(5, (max(ys) - min(ys)) // 3)}]
            amb = None
            if len(strong) != 1:
                # no single strong row over the whole width (a film margin, a ladder, two proteins): the band row
                # the lanes themselves carry, the row peak found in the most lanes (lane centres only)
                p, amb = self._lane_band_row(b)
                if p is None:
                    raise WbError(f"{b.name} has {len(strong)} strong band rows ({pk[:5]}) and no band row common to "
                                  "the lanes; give rows=[top, bottom], a position, or mw_kda for the target")
            else:
                p = strong[0]
            hw = max(3 * p["fwhm_px"], 15)
            r0, r1 = p["row"] - hw, p["row"] + hw
            src = (f"the image's one strong band row ({p['row']}) +- {hw}" if amb is None else
                   f"the band row found in most lanes ({p['row']}, {p['lanes']} of {p['of']} lanes) +- {hw}")
            if amb is not None:
                self._add(Finding("wb.band_row_assumed", "warn",
                                  f"{b.name}/{tname}: no rows, position or mw_kda given and the image has no single "
                                  f"strong band row; the row found in most lanes ({p['row']}) was used. Other band "
                                  f"rows: {amb or 'none in half the lanes'}. Give rows / position / mw_kda if {target} is "
                                  "another band.",
                                  [f"{b.name}/{tname}"], {"row": p["row"], "others": amb}))
        r0, r1 = max(0, r0), min(h, r1)
        if r1 - r0 < 7:
            raise WbError(f"row window {r0}-{r1} is too narrow")
        use = b.sample_lanes() if not lanes else [b.lane(k) for k in lanes if int(k) not in b.excluded]
        use += [b.lane(k) for k in boxes if all(ln["lane"] != k for ln in use) and k not in b.excluded]
        use.sort(key=lambda ln: ln["lane"])
        res = OrderedDict()
        for ln in use:
            prof = b.profile(ln)
            seg = ndi.gaussian_filter1d(prof[r0:r1], 1.0)
            base = np.linspace(np.median(seg[:3]), np.median(seg[-3:]), len(seg))
            d = seg - base
            i = int(np.argmax(d))
            height = float(d[i])
            noise = _noise(prof[r0:r1]) or 1e-12
            detected = height > SNR_MIN * noise and 0 < i < len(d) - 1
            hl, hr = i, i
            while hl > 0 and d[hl] > height / 2:
                hl -= 1
            while hr < len(d) - 1 and d[hr] > height / 2:
                hr += 1
            res[ln["lane"]] = {"lane": ln["lane"], "detected": bool(detected), "row": r0 + i,
                               "fwhm_px": int(hr - hl), "height": height, "noise": noise, "snr": height / noise,
                               "x0": ln["x0"], "x1": ln["x1"], "manual": False}
        det = [r for r in res.values() if r["detected"]]
        # Pixel noise alone lets a smooth background bump in an empty lane pass as a band. A band is also
        # band-shaped and of a size comparable to the others: not much broader than the typical band, and
        # at least MIN_REL_HEIGHT of the median band height.
        if len(det) >= 3:
            med_h = float(np.median([r["height"] for r in det]))
            med_w = float(np.median([r["fwhm_px"] for r in det]))
            for r in det:
                if r["height"] < MIN_REL_HEIGHT * med_h or r["fwhm_px"] > MAX_REL_FWHM * med_w:
                    r["detected"] = False
            # the band row follows a smooth curve across the lanes (straight, or a smile): drop the lane
            # farthest from a quadratic fit of row against lane while it is more than one FWHM off
            cand = [r for r in det if r["detected"]]
            while len(cand) >= 4:
                ln_, rw_ = np.array([r["lane"] for r in cand], float), np.array([r["row"] for r in cand], float)
                resid = np.abs(rw_ - np.polyval(np.polyfit(ln_, rw_, 2 if len(cand) >= 5 else 1), ln_))
                worst = int(np.argmax(resid))
                if resid[worst] <= max(SKEW_MIN_PX, med_w):
                    break
                cand[worst]["detected"] = False
                cand.pop(worst)
            det = [r for r in res.values() if r["detected"]]
        # every lane gets a box of the same height (BAND_HALF_FWHM x the median FWHM above and below its own
        # band row), so lanes are measured alike; per-lane edges found by walking down the tails vary
        # with noise more than the bands do
        fwhm = int(np.median([r["fwhm_px"] for r in det])) if det else 8
        half_box = int(np.ceil(BAND_HALF_FWHM * fwhm))
        row_med = int(round(np.median([r["row"] for r in det]))) if det else (r0 + r1) // 2
        for r in res.values():
            if not r["detected"]:
                # measure the empty place where the band would be, at the median row of the others
                r.update(row=row_med)
            r.update(top=max(0, r["row"] - half_box), bottom=min(h - 1, r["row"] + half_box))
        for k, (x0, y0, x1, y1) in boxes.items():
            # a box set by hand (review): its rows and columns are used as given; the band counts as present
            r = res[k]
            r.update(detected=True, manual=True, top=y0, bottom=y1 - 1, row=(y0 + y1 - 1) // 2, x0=x0, x1=x1)
        key = (b.name, tname)
        self.bands[key] = {"blot": b.name, "target": tname, "window": [r0, r1], "window_source": src,
                           "lanes": res, "quant": None}
        for r in res.values():
            sid = f"{b.name}/lane{r['lane']}/{tname}"
            self.store.number(f"wb/{sid}/band_row", r["row"], "px", f"{sid}: band row",
                              {"tool": "wb_detect_bands"})
            if not r["detected"]:
                self._add(Finding("wb.missing_band", "warn",
                                  f"{sid}: no {tname} band in rows {r0}-{r1} (the highest point is {r['snr']:.1f}x "
                                  f"the noise, FWHM {r['fwhm_px']} px; a band needs {SNR_MIN:g}x, at least "
                                  f"{100 * MIN_REL_HEIGHT:g}% of the other lanes' bands and their width). The lane may "
                                  "be empty, the protein absent, or the window wrong; this lane's ratio is not "
                                  "reported.",
                                  [sid], {"snr": _r(r["snr"], 2), "window": [r0, r1]}))
            else:
                self._drop("wb.missing_band", sid)
        self._skew_check(b.name, tname, det)
        self._lane_checks()
        self._record("detect_bands", blot=b.name, target=target, rows=rows,
                     position=position, window=window, mw_kda=mw_kda, lanes=lanes,
                     boxes={_box_key(k): v for k, v in boxes.items()} or None, _window=[r0, r1],
                     _box_half_px=half_box)
        self._overlay(b)
        return {"blot": b.name, "target": tname, "window": [r0, r1], "window_source": src,
                "lanes": [{"lane": r["lane"], "label": b.labels.get(r["lane"]), "detected": r["detected"],
                           "row": r["row"], "rows": [r["top"], r["bottom"]], "fwhm_px": r["fwhm_px"],
                           "snr": _r(r["snr"], 1)} | ({"set_by_hand": True} if r["manual"] else {})
                          for r in res.values()]}

    def _lane_band_row(self, b):
        """The band row the sample lanes share: row peaks of the image restricted to the lanes' columns, each counted
        in the lanes whose own row profile peaks within its FWHM (at SNR_MIN x the lane's noise); the row found in the
        most lanes wins (ties to the higher peak). Returns ({row, fwhm_px, lanes, of}, [other rows]) or (None, None)."""
        use = b.sample_lanes() or b.lanes
        if not use:
            return None, None
        cols = np.concatenate([np.arange(ln["x0"], ln["x1"]) for ln in use])
        rp = _row_peaks(b.signal[:, cols])
        if not rp:
            return None, None
        prof = {ln["lane"]: ndi.gaussian_filter1d(b.profile(ln), 1.0) for ln in use}
        peaks = {}
        for k, pr in prof.items():
            d = pr - ndi.grey_opening(pr, size=max(9, len(pr) // 4))
            noise = _noise(b.profile(b.lane(k))) or 1e-12
            peaks[k], _ = find_peaks(d, prominence=SNR_MIN * noise, distance=3)
        scored = []
        for p in rp:
            tol = max(2, p["fwhm_px"] / 2)
            n = sum(1 for v in peaks.values() if len(v) and np.min(np.abs(v - p["row"])) <= tol)
            scored.append((n, p["height_rel"] or 0, p))
        scored.sort(key=lambda t: (t[0], t[1]), reverse=True)
        n, _, p = scored[0]
        if n < max(2, int(np.ceil(0.5 * len(use)))):
            return None, None
        others = [{"row": q["row"], "lanes": m} for m, _, q in scored[1:4] if m >= 2]
        return dict(p, lanes=n, of=len(use)), others

    def _skew_check(self, blot, target, det):
        key = f"{blot}/{target}"
        self._drop("wb.band_skew", key)
        if len(det) < 3:
            return
        rows = np.array([r["row"] for r in det], float)
        lanes = np.array([r["lane"] for r in det], float)
        fwhm = float(np.median([r["fwhm_px"] for r in det]))
        spread = rows.max() - rows.min()
        if spread <= max(SKEW_MIN_PX, 0.5 * fwhm):
            return
        # a smile is curvature (edges vs middle), a skew is a straight tilt across the gel
        lin = np.polyfit(lanes, rows, 1)
        quad = np.polyfit(lanes, rows, 2) if len(det) >= 4 else None
        res_lin = float(np.std(rows - np.polyval(lin, lanes)))
        shape = "smiling (curved)" if quad is not None and res_lin > 0.3 * spread / 2 else "skewed (tilted)"
        self._add(Finding("wb.band_skew", "warn",
                          f"{key}: the band sits {spread:.0f} px higher in some lanes than others (FWHM {fwhm:.0f} px): "
                          f"{shape} bands from uneven running or heating. Bands were followed lane by lane, but "
                          "check that the same band is measured in every lane, and caveat the comparison.",
                          [key], {"rows": {int(l): int(r) for l, r in zip(lanes, rows)}, "spread_px": _r(spread, 1)}))

    def _lane_checks(self):
        """A lane in which no band set finds anything is empty (a loading error or a skipped well)."""
        per = {}
        for bs in self.bands.values():
            for k, r in bs["lanes"].items():
                per.setdefault(k, []).append(r["detected"])
        self.findings = [f for f in self.findings if f.code != "wb.empty_lane"]
        if len(self.bands) < 2:
            return
        empty = sorted(k for k, v in per.items() if len(v) >= 2 and not any(v))
        for k in empty:
            self._add(Finding("wb.empty_lane", "warn",
                              f"lane {k} has no band for any target or loading control: an empty or failed lane. "
                              "Nothing from it can be reported; check the loading record.", [f"lane{k}"], {}))

    # ---------------------------------------------------------- quantify
    def quantify(self, blot, target, background="rolling_ball", radius_px=None, max_saturated_pct=SATURATED_PCT,
                 border_px=BORDER_PX, border_segments="top_bottom"):
        key, bs = self._bandset(blot, target)
        b = self.blots[key[0]]
        tname = key[1]
        if background not in BACKGROUND_METHODS:
            raise WbError(f"background is one of {BACKGROUND_METHODS}")
        if border_segments not in BORDER_SEGMENTS:
            raise WbError(f"border_segments is one of {BORDER_SEGMENTS}")
        border_px = int(border_px or BORDER_PX)
        det = [r for r in bs["lanes"].values() if r["detected"]]
        fwhm = float(np.median([r["fwhm_px"] for r in det])) if det else 8.0
        rad = int(radius_px) if radius_px else int(max(10, round(1.5 * fwhm)))
        h = b.shape[0]
        out = OrderedDict()
        for k, r in bs["lanes"].items():
            bx0, bx1 = r.get("x0", b.lane(k)["x0"]), r.get("x1", b.lane(k)["x1"])
            prof = b.signal[:, bx0:bx1].mean(axis=1)
            ncol = bx1 - bx0
            a, z = r["top"], r["bottom"]
            e0, e1 = max(0, a - 2 * rad), min(h, z + 2 * rad + 1)
            seg = prof[e0:e1]
            if background == "rolling_ball":
                sm = ndi.gaussian_filter1d(seg, 1.5)
                bg = ndi.grey_opening(sm, size=2 * rad + 1)
                bg = np.minimum(ndi.uniform_filter1d(bg, max(3, rad // 2)), sm)
            elif background == "linear":
                m = 3
                left = np.median(prof[max(0, a - m - 1):max(1, a - 1)])
                right = np.median(prof[min(h - 1, z + 2):min(h, z + m + 2)])
                xs = np.arange(e0, e1)
                bg = left + (right - left) * (xs - (a - 1)) / max(1, (z + 1) - (a - 1))
            elif background == "border_median":
                lvl, _ = border_median(b.signal, bx0, bx1, a, z + 1, border_px, border_segments)
                bg = np.full_like(seg, lvl)
            else:
                bg = np.zeros_like(seg)
            sub = seg - bg
            band = sub[a - e0:z - e0 + 1]
            density = float(band.sum() * ncol)
            raw_sum = float(seg[a - e0:z - e0 + 1].sum() * ncol)
            pk = r["row"] - e0
            bg_at_peak = float(bg[pk]) if 0 <= pk < len(bg) else float("nan")
            height = float(sub[pk]) if 0 <= pk < len(sub) else float("nan")
            # saturation on the band's pixels
            box = b.signal[a:z + 1, bx0:bx1]
            n_ceil = int(np.sum(box >= b.ceiling))
            n_max = int(np.sum(box >= b.max_signal))
            clipped = max(n_ceil, n_max if n_max >= MIN_FLAT_PX else 0)
            sat_pct = 100.0 * clipped / max(box.size, 1)
            sid = f"{b.name}/lane{k}/{tname}"
            status = "ok"
            if sat_pct > max_saturated_pct:
                status = "saturated"
            elif not r["detected"]:
                status = "not_detected"
            sbr = height / bg_at_peak if bg_at_peak > 0 else float("inf")
            # a flat-topped band profile: film saturates gradually, below the scanner's ceiling
            flat = None
            if status == "ok" and band.size >= 5 and band.max() > 0:
                bsm = ndi.gaussian_filter1d(band, 1.0)
                top = float(bsm.max())
                n95, n50 = int(np.sum(bsm >= 0.95 * top)), int(np.sum(bsm >= 0.5 * top))
                flat = n95 / max(n50, 1) if n95 >= 3 else 0.0
            out[k] = {"lane": k, "density": density if status != "saturated" else None, "status": status,
                      "saturated_pct": sat_pct, "background_at_peak": bg_at_peak, "height": height,
                      "sbr": sbr, "snr": r["snr"], "rows": [a, z], "ncols": ncol, "columns": [bx0, bx1],
                      "raw": raw_sum, "background_total": raw_sum - density, "flat_top_ratio": flat,
                      "manual": bool(r.get("manual"))}
            prov = {"tool": "wb_quantify", "background": background, "radius_px": rad if background == "rolling_ball"
                    else None, "rows": [a, z], "columns": [bx0, bx1]}
            if background == "border_median":
                prov |= {"border_px": border_px, "border_segments": border_segments}
            self.store.number(f"wb/{sid}/saturated_pct", sat_pct, "%", f"{sid}: % band pixels clipped", prov)
            if status == "saturated":
                if self.store.get(f"wb/{sid}/density") is not None:
                    self.store.items.pop(f"wb/{sid}/density")
                    self.store.save()
                self._add(Finding("wb.saturated_band", "block",
                                  f"{sid}: {sat_pct:.1f}% of the band's pixels are at the "
                                  f"{'bit-depth ceiling' if n_ceil >= clipped else 'image maximum (flat top)'}, so its "
                                  "density is only a lower bound. It is not quantified and its lane is not normalized; "
                                  "re-image with a shorter exposure (or use a non-saturated exposure).",
                                  [sid], {"saturated_pct": _r(sat_pct, 2), "ceiling": b.ceiling}))
            else:
                self._drop("wb.saturated_band", sid)
                self.store.number(f"wb/{sid}/density", density, "a.u.",
                                  f"{sid}: integrated density (background-subtracted)", prov)
            self.store.number(f"wb/{sid}/signal_to_background", sbr if np.isfinite(sbr) else float("nan"), "",
                              f"{sid}: band height / background", prov)
            if status == "ok" and (sbr < LOW_SBR or r["snr"] < LOW_SNR):
                self._add(Finding("wb.low_signal", "warn",
                                  f"{sid}: weak band (height {sbr:.2f}x the background under it, {r['snr']:.0f}x the "
                                  "noise); its density depends strongly on the background method. Report with a caveat "
                                  "or re-image with a longer exposure.", [sid],
                                  {"signal_to_background": _r(sbr, 3), "snr": _r(r["snr"], 1)}))
            else:
                self._drop("wb.low_signal", sid)
            if b.film and flat is not None and flat > FLAT_TOP_RATIO:
                self._add(Finding("wb.flat_top", "warn",
                                  f"{sid}: the band's profile is flat-topped ({100 * flat:.0f}% of its rows above half "
                                  "the peak are within 5% of the peak; a band in range is peaked, ~27%). On film this is "
                                  "saturation below the scanner's ceiling: the density underestimates the band. Use a "
                                  "shorter exposure or report the lane with a caveat.", [sid],
                                  {"flat_top_ratio": _r(flat, 3)}))
            else:
                self._drop("wb.flat_top", sid)
        # every band of this protein saturated: one standard finding instead of one per lane (uniform decline)
        nk = f"{b.name}/{tname}"
        sat_lanes = [k for k, v in out.items() if v["status"] == "saturated"]
        self._drop("wb.all_bands_saturated", nk)
        if sat_lanes and not any(v["status"] == "ok" for v in out.values()):
            for k in sat_lanes:
                self._drop("wb.saturated_band", f"{b.name}/lane{k}/{tname}")
            self._add(Finding("wb.all_bands_saturated", "block",
                              all_saturated_sentence(f"{b.name} {tname}", len(sat_lanes), max_saturated_pct), [nk],
                              {"lanes": sat_lanes, "saturated_pct": {int(k): _r(out[k]["saturated_pct"], 2)
                                                                     for k in sat_lanes}}))
        bs["quant"] = {"background": background, "radius_px": rad if background == "rolling_ball" else None,
                       "border_px": border_px if background == "border_median" else None,
                       "border_segments": border_segments if background == "border_median" else None,
                       "max_saturated_pct": max_saturated_pct, "lanes": out}
        df = pd.DataFrame([{"lane": v["lane"], "label": b.labels.get(v["lane"]), "density": v["density"],
                            "status": v["status"], "saturated_pct": v["saturated_pct"],
                            "rows": f"{v['rows'][0]}-{v['rows'][1]}", "top": v["rows"][0], "bottom": v["rows"][1],
                            "x0": v["columns"][0], "x1": v["columns"][1], "raw": v["raw"],
                            "background_total": v["background_total"], "set_by_hand": v["manual"]}
                           for v in out.values()])
        self.store.table(f"wb/{b.name}/{tname}/bands", df, f"{b.name} {tname}: band densities",
                         {"tool": "wb_quantify", "background": background})
        self._record("quantify", blot=b.name, target=target, background=background, radius_px=radius_px,
                     max_saturated_pct=max_saturated_pct,
                     **({"border_px": border_px, "border_segments": border_segments}
                        if background == "border_median" else {}),
                     _radius_px=rad if background == "rolling_ball" else None)
        self._overlay(b)
        return {"blot": b.name, "target": tname, "background": background,
                "radius_px": rad if background == "rolling_ball" else None,
                **({"border_px": border_px, "border_segments": border_segments} if background == "border_median" else {}),
                "lanes": [{"lane": v["lane"], "label": b.labels.get(v["lane"]), "status": v["status"],
                           "density": _r(v["density"], 1), "density_id": f"wb/{b.name}/lane{v['lane']}/{tname}/density"
                           if v["density"] is not None else None, "saturated_pct": _r(v["saturated_pct"], 2),
                           "signal_to_background": _r(v["sbr"], 2)} for v in out.values()],
                "refused": [f"lane{v['lane']}" for v in out.values() if v["status"] == "saturated"]}

    # ------------------------------------------------------ total protein
    def total_protein(self, blot, target_blot=None, offset_px=None, rows=None, background="border_median",
                      border_px=BORDER_PX, border_segments="top_bottom", max_saturated_pct=SATURATED_PCT,
                      lane_boundaries=None, exclude_lanes=None, exclude_reason=None, lanes=None, register=False):
        """Whole-lane signal of a total-protein image (REVERT, stain-free, Ponceau, Coomassie) per lane. lanes: the
        lanes to measure (default: the lanes the target image has bands in, else every sample lane). register: drop
        the lanes found on the total-protein image itself and register the target's lanes onto it."""
        b = self.blot(blot)
        h, w = b.shape
        if background not in TP_BACKGROUNDS:
            raise WbError(f"total-protein background is one of {TP_BACKGROUNDS}")
        if border_segments not in BORDER_SEGMENTS:
            raise WbError(f"border_segments is one of {BORDER_SEGMENTS}")
        border_px = int(border_px or BORDER_PX)
        t = self.blot(target_blot) if target_blot else None
        if t is not None and t.name == b.name:
            raise WbError("the total-protein image must be another image than the target")
        reg = {"source": None, "dx": None, "r": None}
        if t is not None and not t.lanes:
            raise WbError(f"detect lanes on {t.name} first (the total-protein lanes are matched to its lanes)")
        if register:
            if t is None:
                raise WbError("register needs target_blot (the image whose lanes are registered onto this one)")
            b.lanes = []
            self._drop("wb.lane_outside_image", b.name)
        want = [int(k) for k in lanes] if lanes else None
        if want is None and t is not None:
            got = sorted({k for (bl, _), bs in self.bands.items() if bl == t.name for k in bs["lanes"]})
            want = got or None
        if lane_boundaries:
            lanes = []
            for k, bd in enumerate(lane_boundaries, 1):
                x0, x1 = int(round(bd[0])), int(round(bd[1]))
                if not 0 <= x0 < x1 <= w:
                    raise WbError(f"lane {k} boundaries {bd} are outside the image width {w}")
                lanes.append({"lane": k, "x0": x0, "x1": x1, "center": (x0 + x1) / 2, "role": "sample"})
            if t is not None and len(t.lanes) == len(lanes):
                for ln, tl_ in zip(lanes, t.lanes):
                    ln["role"] = tl_["role"] if tl_["role"] != "excluded" else "sample"
                b.labels = dict(t.labels)
            b.lanes = lanes
            b.pitch = float(np.median(np.diff([ln["center"] for ln in lanes]))) if len(lanes) > 1 else None
            b.excluded = {}
        elif offset_px is not None or (t is not None and not b.lanes):
            if t is None:
                raise WbError("offset_px needs target_blot (the image whose lanes are moved onto this one)")
            if offset_px is not None:
                dx = float(offset_px[0] if isinstance(offset_px, (list, tuple)) else offset_px)
                reg = {"source": "given", "dx": dx, "r": None}
            else:
                samp = ([t.lane(k) for k in want] if want else [ln for ln in t.lanes if ln["role"] == "sample"]) \
                    or t.lanes
                dx, amb = register_lanes(samp, b.signal, max_lag=max(w, t.shape[1]))
                reg = {"source": "lane registration (whole-lane signal)", "dx": float(dx), "ambiguity": _r(amb, 3),
                       "r": None}
            lanes = []
            for ln in t.lanes:
                x0, x1 = int(round(ln["x0"] + reg["dx"])), int(round(ln["x1"] + reg["dx"]))
                if x1 <= 0 or x0 >= w:
                    continue
                lanes.append(dict(ln, x0=max(0, x0), x1=min(w, x1), center=ln["center"] + reg["dx"]))
            if not lanes:
                raise WbError(f"the {t.name} lanes moved by {reg['dx']:.0f} px fall outside {b.name}")
            b.lanes, b.pitch = lanes, t.pitch
            b.labels = dict(t.labels)
            b.excluded = {k: v for k, v in t.excluded.items() if any(ln["lane"] == k for ln in lanes)}
            self._lanes_table(b)
        elif not b.lanes:
            raise WbError(f"{b.name} has no lanes: give target_blot (its lanes are registered onto this image) or "
                          "call wb_detect_lanes on it first")
        for k in exclude_lanes or []:
            ln = b.lane(k)
            ln["role"] = "excluded"
            b.excluded[int(k)] = str(exclude_reason or "excluded")
        if lane_boundaries or exclude_lanes:
            self._lanes_table(b)
        self._drop("wb.tp_lane_mismatch", b.name)
        if t is not None:
            tl = {ln["lane"]: ln for ln in t.lanes}
            common = [ln for ln in b.lanes if ln["lane"] in tl]
            if reg["source"] is None and common:
                d = np.array([ln["center"] - tl[ln["lane"]]["center"] for ln in common])
                reg = {"source": "lanes found on both images", "dx": float(np.median(d)), "r": None}
                off = np.abs(d - np.median(d))
                pitch = t.pitch or 1.0
                bad = [ln["lane"] for ln, o in zip(common, off) if o > TP_MISALIGN_FRAC * pitch]
                cut = [ln["lane"] for ln in common if (want is None or ln["lane"] in want)
                       and (ln["x1"] - ln["x0"]) < TP_CLIP_FRAC * (tl[ln["lane"]]["x1"] - tl[ln["lane"]]["x0"])]
                if cut:
                    self._add(Finding("wb.tp_lane_mismatch", "block",
                                      f"{b.name}: total-protein lanes {cut} are narrower than {t.name}'s same lanes "
                                      f"(under {TP_CLIP_FRAC:g} x their width; the lanes found on the total-protein "
                                      "image are cut off, usually by the image edge), so those lanes would be divided "
                                      "by part of their total protein. Call wb_total_protein again with target_blot and "
                                      "register=true (the target's lanes are registered onto the total-protein image; "
                                      "wb_detect_lanes is not needed on it), or give offset_px.", [b.name],
                                      {"lanes_cut": cut, "widths": {int(ln["lane"]): int(ln["x1"] - ln["x0"])
                                                                    for ln in common if ln["lane"] in cut}}))
                elif bad or len(b.lanes) != len(t.lanes):
                    self._add(Finding("wb.tp_lane_mismatch", "warn",
                                      f"{b.name}: the total-protein lanes do not line up with {t.name}'s ("
                                      + (f"{len(b.lanes)} lanes against {len(t.lanes)}" if len(b.lanes) != len(t.lanes)
                                         else f"lanes {bad} sit more than {TP_MISALIGN_FRAC:g} x the lane spacing off "
                                              f"after the median offset of {np.median(d):.0f} px")
                                      + "), so a lane may be divided by its neighbour's total protein. Give the same "
                                        "lane count on both, or let wb_total_protein register the target's lanes "
                                        "(target_blot, no lanes on the total-protein image).",
                                      [b.name], {"offset_px": _r(np.median(d), 1), "lanes_off": bad}))
            elif reg.get("ambiguity") is not None and reg["ambiguity"] > 0.97:
                self._add(Finding("wb.tp_lane_mismatch", "warn",
                                  f"{b.name}: the registration of {t.name}'s lanes onto the total-protein image is "
                                  f"ambiguous (another offset fits {100 * reg['ambiguity']:.0f}% as well as "
                                  f"{reg['dx']:.0f} px), so the lanes may be one lane off. Check the overlay; give "
                                  "offset_px or lane_boundaries.", [b.name],
                                  {"offset_px": reg["dx"], "ambiguity": reg["ambiguity"]}))
        use = [ln for ln in b.lanes if ln["role"] == "sample" and (want is None or ln["lane"] in want)]
        if not use:
            raise WbError(f"no lanes to measure on {b.name} (lanes {want})")
        # whole lane, well to dye front: the rows where the lanes are stained more than the membrane between them
        # (lane row profile minus the gap row profile above TP_ROW_FRAC of its maximum), leaving room for the
        # top/bottom border
        if rows:
            r0, r1 = int(rows[0]), int(rows[1])
            rsrc = "rows given"
        else:
            r0, r1 = self._stained_rows(b, use)
            rsrc = f"stained rows (lanes above the gaps between them by {100 * TP_ROW_FRAC:g}% of the maximum)"
        pad = border_px if background == "border_median" and border_segments != "left_right" else 0
        r0, r1 = max(pad, r0), min(h - pad, r1)
        if r1 - r0 < 5:
            raise WbError(f"total-protein rows {r0}-{r1} are too few")
        lanes = OrderedDict()
        for ln in use:
            x0, x1 = ln["x0"], ln["x1"]
            box = b.signal[r0:r1, x0:x1]
            total = float(box.sum())
            if background == "border_median":
                lvl, _ = border_median(b.signal, x0, x1, r0, r1, border_px, border_segments)
            else:
                lvl = 0.0
            sig = total - lvl * box.size
            n_ceil = int(np.sum(box >= b.ceiling))
            n_max = int(np.sum(box >= b.max_signal))
            sat_pct = 100.0 * max(n_ceil, n_max if n_max >= MIN_FLAT_PX else 0) / max(box.size, 1)
            st = "saturated" if sat_pct > max_saturated_pct else ("ok" if sig > 0 else "no signal")
            lanes[ln["lane"]] = {"lane": ln["lane"], "signal": sig, "status": st, "background": lvl, "raw": total,
                                 "saturated_pct": sat_pct, "box": [x0, r0, x1, r1]}
        ok = [v["signal"] for v in lanes.values() if v["status"] == "ok"]
        if not ok:
            raise WbError(f"{b.name}: no lane has a usable total-protein signal")
        mean = float(np.mean(ok))
        for k, v in lanes.items():
            v["factor"] = v["signal"] / mean if v["status"] == "ok" else None
            sid = f"{b.name}/lane{k}/total_protein"
            prov = {"tool": "wb_total_protein", "box": v["box"], "background": background,
                    "border_px": border_px if background == "border_median" else None,
                    "border_segments": border_segments if background == "border_median" else None}
            self.store.number(f"wb/{sid}/saturated_pct", v["saturated_pct"], "%", f"{sid}: % lane pixels clipped", prov)
            for m in ("signal", "factor"):
                if self.store.get(f"wb/{sid}/{m}") is not None:
                    self.store.items.pop(f"wb/{sid}/{m}")
            if v["status"] == "ok":
                self.store.number(f"wb/{sid}/signal", v["signal"], "a.u.",
                                  f"{sid}: whole-lane total-protein signal (background-subtracted)", prov)
                self.store.number(f"wb/{sid}/factor", v["factor"], "",
                                  f"{sid}: normalization factor (lane total protein / mean over lanes)", prov)
                self._drop("wb.tp_saturated", sid)
            elif v["status"] == "saturated":
                self._add(Finding("wb.tp_saturated", "block",
                                  f"{sid}: {v['saturated_pct']:.1f}% of the lane's total-protein stain is clipped, so it "
                                  "cannot serve as this lane's loading measure; the lane is not normalized. Re-image "
                                  "the stain with a shorter exposure.", [sid], {"saturated_pct": _r(v["saturated_pct"], 2)}))
        self.store.save()
        # uneven total protein
        self._drop("wb.uneven_total_protein", b.name)
        fac = {k: v["factor"] for k, v in lanes.items() if v["factor"] is not None}
        off = {k: f for k, f in fac.items() if not TP_FACTOR_RANGE[0] <= f <= TP_FACTOR_RANGE[1]}
        if len(fac) >= 2:
            self.store.number(f"wb/{b.name}/total_protein/max_over_min", max(fac.values()) / min(fac.values()), "",
                              f"{b.name}: total protein max/min across lanes", {"tool": "wb_total_protein"})
        self._drop("wb.tp_factor_extreme", b.name)
        if len(fac) >= 3:
            med = float(np.median(list(fac.values())))
            ext = {k: f / med for k, f in fac.items() if not TP_FACTOR_EXTREME[0] <= f / med <= TP_FACTOR_EXTREME[1]}
            if ext:
                self._add(Finding("wb.tp_factor_extreme", "block",
                                  f"{b.name}: the total protein of lanes {sorted(ext)} is "
                                  + ", ".join(f"{r:.2f}" for r in ext.values())
                                  + f" x the median lane's. No loading difference is that large: the lane box most "
                                    "likely misses the lane (cut off at the image edge, or lanes out of register). "
                                    "Normalizing by it would scale those lanes by the same factor. Check the overlay "
                                    "and register the lanes from the target image (target_blot with register=true), or "
                                    "exclude the lanes with a reason.", [b.name],
                                  {"ratio_to_median": {int(k): _r(v, 3) for k, v in ext.items()}}))
        if off:
            self._add(Finding("wb.uneven_total_protein", "warn",
                              f"{b.name}: total protein is uneven across lanes (factors {', '.join(f'lane {k}: {f:.2f}' for k, f in off.items())}; "
                              f"outside {TP_FACTOR_RANGE[0]:.2f}-{TP_FACTOR_RANGE[1]:.2f} x the mean). Normalization "
                              "corrects for loading only while target and stain are both in their linear range; check "
                              "the loading (or a dilution series) and caveat those lanes.", [b.name],
                              {"factors": {int(k): _r(f, 3) for k, f in fac.items()}}))
        self.tp[b.name] = {"blot": b.name, "target_blot": t.name if t is not None else None, "rows": [r0, r1],
                           "rows_source": rsrc, "background": background, "border_px": border_px,
                           "border_segments": border_segments, "registration": reg, "mean_signal": mean,
                           "lanes": lanes}
        self.store.table(f"wb/{b.name}/total_protein", pd.DataFrame(
            [{"lane": v["lane"], "label": b.labels.get(v["lane"]), "x0": v["box"][0], "y0": v["box"][1],
              "x1": v["box"][2], "y1": v["box"][3], "raw": v["raw"], "background_per_px": v["background"],
              "signal": v["signal"], "factor": v["factor"], "status": v["status"]} for v in lanes.values()]),
            f"{b.name}: total protein per lane", {"tool": "wb_total_protein"})
        self._record("total_protein", blot=b.name, target_blot=t.name if t is not None else None, offset_px=offset_px,
                     rows=rows, background=background, border_px=border_px, border_segments=border_segments,
                     max_saturated_pct=max_saturated_pct, lane_boundaries=lane_boundaries,
                     exclude_lanes=[int(k) for k in exclude_lanes] if exclude_lanes else None,
                     exclude_reason=exclude_reason, lanes=[int(k) for k in lanes] if lanes else None,
                     _registration=reg, _rows=[r0, r1], _lanes=[ln["lane"] for ln in use])
        self._overlay(b)
        return {"blot": b.name, "target_blot": t.name if t is not None else None, "registration": reg,
                "rows": [r0, r1], "rows_source": rsrc, "background": background,
                **({"border_px": border_px, "border_segments": border_segments} if background == "border_median" else {}),
                "lanes": [{"lane": v["lane"], "label": b.labels.get(v["lane"]), "status": v["status"],
                           "signal": _r(v["signal"], 1), "factor": _r(v["factor"], 4),
                           "factor_id": f"wb/{b.name}/lane{v['lane']}/total_protein/factor" if v["factor"] else None,
                           "box": v["box"]} for v in lanes.values()],
                "next": f"wb_normalize(target_blot=..., target=..., loading_blot='{b.name}', loading='total_protein')"}

    @staticmethod
    def _stained_rows(b, use):
        h, w = b.shape
        lane_cols = np.zeros(w, bool)
        for ln in use:
            lane_cols[ln["x0"]:ln["x1"]] = True
        x_lo, x_hi = min(ln["x0"] for ln in use), max(ln["x1"] for ln in use)
        gap = ~lane_cols
        gap[:x_lo] = gap[x_hi:] = False
        lane_p = b.signal[:, lane_cols].mean(axis=1)
        if gap.sum() >= 2:
            d = lane_p - b.signal[:, gap].mean(axis=1)
        else:
            d = lane_p - np.percentile(lane_p, 2)
        d = ndi.gaussian_filter1d(d, 2.0)
        on = d > TP_ROW_FRAC * d.max()
        lab, n = ndi.label(on)
        if n == 0:
            return 0, h
        sizes = ndi.sum(on, lab, range(1, n + 1))
        idx = np.where(lab == int(np.argmax(sizes)) + 1)[0]
        return int(idx[0]), int(idx[-1]) + 1

    # ------------------------------------------------------- linear range
    def linear_range(self, blot, target, loads, unit="ug", r2_min=LIN_R2, max_dev=LIN_MAX_DEV, apply_to=None):
        """Fit signal vs load over a dilution / loading series on one blot; flag bands outside the linear range."""
        b = self.blot(blot)
        tname = clean_id_part(str(target).lower())
        loads = {int(k): float(v) for k, v in (loads or {}).items()}
        if len(loads) < 3:
            raise WbError("give at least 3 lanes of a loading series as {lane: amount loaded}")
        if tname == "total_protein":
            if b.name not in self.tp:
                raise WbError(f"measure total protein on {b.name} first (wb_total_protein)")
            q = {k: {"density": v["signal"] if v["status"] == "ok" else None, "status": v["status"]}
                 for k, v in self.tp[b.name]["lanes"].items()}
        else:
            key, bs = self._bandset(b.name, target)
            if not bs["quant"]:
                raise WbError(f"quantify {tname} on {b.name} first (wb_quantify)")
            q = bs["quant"]["lanes"]
        missing = [k for k in loads if k not in q]
        if missing:
            raise WbError(f"lanes {missing} have no {tname} value on {b.name}")
        pts = sorted((loads[k], k) for k in loads)
        sat = [k for _, k in pts if q[k]["status"] == "saturated"]
        use = [(x, k, q[k]["density"]) for x, k in pts if q[k]["density"] is not None and q[k]["status"] != "saturated"]
        x = np.array([u[0] for u in use])
        y = np.array([u[2] for u in use])
        win = linear_window(x, y, r2_min, max_dev) if len(use) >= 3 else None
        base = f"wb/{b.name}/{tname}/linear_range"
        for a in [a for a in self.store.items if a.startswith(base + "/")]:
            self.store.items.pop(a)
        for code in ("wb.no_linear_range", "wb.series_nonlinear"):
            self._drop(code, f"{b.name}/{tname}")
        res = {"blot": b.name, "target": tname, "unit": unit, "points": [], "saturated_lanes": sat}
        if win is None:
            self._add(Finding("wb.no_linear_range", "warn",
                              f"{b.name}/{tname}: no 3 consecutive loads of the series fit a straight line (R^2 >= "
                              f"{r2_min:g}, every point within {100 * max_dev:g}%); the signal is not proportional to "
                              "the load anywhere in the series, so band ratios on this blot are not quantitative. Load "
                              "a wider or finer series, or shorten the exposure.", [f"{b.name}/{tname}"], {}))
            self.linear[(b.name, tname)] = dict(res, range=None)
            self._record("linear_range", blot=b.name, target=target, loads={str(k): v for k, v in loads.items()},
                         unit=unit, r2_min=r2_min, max_dev=max_dev, apply_to=apply_to)
            return res | {"linear_range": None}
        i, j, slope, icpt, r2 = win
        lo_x, hi_x = float(x[i]), float(x[j])
        s_lo, s_hi = float(y[i:j + 1].min()), float(y[i:j + 1].max())
        for n, (xx, k, yy) in enumerate(use):
            pred = icpt + slope * xx
            where = "in" if i <= n <= j else ("below" if n < i else "above")
            res["points"].append({"lane": k, "load": xx, "signal": _r(yy, 2), "fit": _r(pred, 2),
                                  "pct_of_line": _r(100 * yy / pred, 1) if pred > 0 else None, "range": where})
        prov = {"tool": "wb_linear_range", "lanes": {str(k): v for k, v in loads.items()}, "unit": unit,
                "r2_min": r2_min, "max_dev": max_dev}
        self.store.number(f"{base}/r2", r2, "", f"{b.name} {tname}: R^2 of signal vs load in the linear range", prov)
        self.store.number(f"{base}/min_load", lo_x, unit, f"{b.name} {tname}: lowest load of the linear range", prov)
        self.store.number(f"{base}/max_load", hi_x, unit, f"{b.name} {tname}: highest load of the linear range", prov)
        self.store.number(f"{base}/slope", slope, f"a.u./{unit}", f"{b.name} {tname}: signal per {unit} loaded", prov)
        self.store.number(f"{base}/min_signal", s_lo, "a.u.", f"{b.name} {tname}: signal at the low end of the range", prov)
        self.store.number(f"{base}/max_signal", s_hi, "a.u.", f"{b.name} {tname}: signal at the high end of the range", prov)
        above = [p for p in res["points"] if p["range"] == "above"]
        if above or sat:
            worst = min((p["pct_of_line"] for p in above if p["pct_of_line"] is not None), default=None)
            self._add(Finding("wb.series_nonlinear", "info",
                              f"{b.name}/{tname}: the signal stops rising in proportion to the load above {hi_x:g} {unit}"
                              + (f" (the highest load gives {worst:.0f}% of the straight line)" if worst is not None else "")
                              + (f"; lanes {sat} are saturated" if sat else "")
                              + ". Load samples below that amount for quantification.", [f"{b.name}/{tname}"],
                              {"max_load": hi_x, "unit": unit}))
        # bands of this target outside the range, on this blot and the blots given (same exposure and imaging)
        flagged = {}
        for bl in [b.name] + [self.blot(x).name for x in (apply_to or []) if self.blot(x).name != b.name]:
            if tname == "total_protein":
                if bl not in self.tp:
                    continue
                vals = {k: (v["signal"] if v["status"] == "ok" else None) for k, v in self.tp[bl]["lanes"].items()}
            else:
                bk = (bl, tname)
                if bk not in self.bands or not self.bands[bk]["quant"]:
                    continue
                vals = {k: v["density"] for k, v in self.bands[bk]["quant"]["lanes"].items()}
            for k, v in vals.items():
                sid = f"{bl}/lane{k}/{tname}"
                self._drop("wb.outside_linear_range", sid)
                if bl == b.name and k in loads or v is None:
                    continue
                if v > s_hi * (1 + max_dev) or v < s_lo * (1 - max_dev):
                    side = "above" if v > s_hi else "below"
                    flagged[sid] = side
                    self._add(Finding("wb.outside_linear_range", "warn",
                                      f"{sid}: signal {v:.4g} is {side} the linear range of the {b.name} loading series "
                                      f"({s_lo:.4g}-{s_hi:.4g}, i.e. {lo_x:g}-{hi_x:g} {unit}); its normalized value is "
                                      + ("compressed (underestimated)" if side == "above" else "near the noise floor")
                                      + ". Re-run with a load inside the range or caveat the lane.", [sid],
                                      {"signal": _r(v, 2), "range": [_r(s_lo, 2), _r(s_hi, 2)]}))
        self.linear[(b.name, tname)] = dict(res, range=[lo_x, hi_x], signal_range=[s_lo, s_hi], slope=slope,
                                            intercept=icpt, r2=r2, flagged=flagged)
        self._linear_figure(b.name, tname, use, win, unit)
        self._record("linear_range", blot=b.name, target=target, loads={str(k): v for k, v in loads.items()},
                     unit=unit, r2_min=r2_min, max_dev=max_dev, apply_to=apply_to)
        return res | {"linear_range": {"min_load": lo_x, "max_load": hi_x, "unit": unit, "r2": _r(r2, 4),
                                       "signal_range": [_r(s_lo, 2), _r(s_hi, 2)], "id": f"{base}/max_load"},
                      "outside": flagged}

    def _linear_figure(self, blot, tname, use, win, unit):
        if not self.figures:
            return
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        i, j, slope, icpt, _ = win
        x = np.array([u[0] for u in use])
        y = np.array([u[2] for u in use])
        fig, ax = plt.subplots(figsize=(4, 3))
        ax.axvspan(x[i], x[j], color="#dddddd", lw=0, label="linear range")
        ax.scatter(x, y, s=16, color="black", zorder=3)
        xs = np.linspace(0, x.max(), 50)
        ax.plot(xs, icpt + slope * xs, color="tab:blue", lw=0.8, label="fit in range")
        ax.set_xlabel(f"load ({unit})")
        ax.set_ylabel(f"{tname} signal (a.u.)")
        ax.set_title(f"{blot}: {tname} linear range", fontsize=8)
        ax.legend(fontsize=6, frameon=False)
        self.store.figure(f"wb/{blot}/{tname}/fig/linear_range", fig, f"{blot} {tname}: signal vs load",
                          {"tool": "wb_linear_range"})
        plt.close(fig)

    # --------------------------------------------------------- normalize
    def normalize(self, target_blot, target, loading_blot, loading, control_lanes=(1,), lanes=None, lane_offset=0):
        """Target density / loading density lane by lane, relative to the control lane(s). lane_offset n pairs target
        lane k with loading lane k + n (two strips of one scan with the lanes found across both: e.g. a phospho strip
        in lanes 1-4 and its total-protein strip in lanes 5-8 -> lane_offset 4); lanes and control_lanes are target
        lanes. When no control lane has a usable ratio because its bands are saturated, the ratios of the unsaturated
        pairs are still stored and reported (not relative to a control), saturated lanes marked, and
        wb.no_usable_control is raised."""
        try:
            off = int(lane_offset or 0)
        except (TypeError, ValueError):
            raise WbError(f"lane_offset is a whole number of lanes (loading lane = target lane + offset), "
                          f"not {lane_offset!r}") from None
        tkey, tbs = self._bandset(target_blot, target)
        tp_mode = clean_id_part(str(loading).lower()) in ("total_protein", "totalprotein", "tp", "revert")
        if tp_mode:
            lb = self.blot(loading_blot)
            if lb.name not in self.tp:
                raise WbError(f"measure total protein on {lb.name} first (wb_total_protein)")
            lkey = (lb.name, "total_protein")
            lq = {k: {"density": v["signal"] if v["status"] == "ok" else None,
                      "status": {"ok": "ok", "saturated": "saturated"}.get(v["status"], "not_detected"),
                      "factor": v["factor"]} for k, v in self.tp[lb.name]["lanes"].items()}
        else:
            lkey, lbs = self._bandset(loading_blot, loading)
            if not lbs["quant"]:
                raise WbError(f"quantify {lkey[1]} on {lkey[0]} first (wb_quantify)")
            lq = lbs["quant"]["lanes"]
        if not tbs["quant"]:
            raise WbError(f"quantify {tkey[1]} on {tkey[0]} first (wb_quantify)")
        tb = self.blots[tkey[0]]
        tq = tbs["quant"]["lanes"]
        if off and lkey[0] == tkey[0] and lkey[1] == tkey[1]:
            raise WbError("lane_offset pairs a target with a different loading control (or another blot)")
        use = [k for k in tq if k + off in lq and (not lanes or k in [int(x) for x in lanes])]
        if off and not use:
            raise WbError(f"lane_offset {off}: no target lane k has a loading lane k{off:+d} "
                          f"(target lanes {sorted(tq)}, loading lanes {sorted(lq)})")
        control = [int(c) for c in (control_lanes or [1])]
        rows = OrderedDict()
        for k in use:
            t, l = tq[k], lq[k + off]
            st, ratio = "ok", None
            lname = "total protein" if tp_mode else "loading control"
            if t["status"] == "saturated" or l["status"] == "saturated":
                st = "refused: saturated " + ("target" if t["status"] == "saturated" else lname)
            elif l["status"] == "not_detected":
                st = f"refused: {lname} not detected"
            elif t["status"] == "not_detected":
                st = "target not detected"
            elif l["density"] <= 0:
                st = f"refused: {lname} density <= 0"
            else:
                ratio = t["density"] / l["density"]
            rows[k] = {"lane": k, "label": tb.labels.get(k), "target_density": t["density"],
                       "loading_density": l["density"], "ratio": ratio, "normalized": None, "status": st}
            if off:
                rows[k]["loading_lane"] = k + off
            if tp_mode:
                rows[k]["tp_factor"] = l.get("factor")
                rows[k]["tp_normalized_signal"] = (t["density"] / l["factor"]
                                                   if ratio is not None and l.get("factor") else None)
        for k, why in tb.excluded.items():
            if not lanes or k in [int(x) for x in lanes]:
                rows[k] = {"lane": k, "label": tb.labels.get(k), "target_density": None, "loading_density": None,
                           "ratio": None, "normalized": None, "status": f"excluded: {why}"}
        rows = OrderedDict(sorted(rows.items()))
        ctrl = [rows[c]["ratio"] for c in control if c in rows and rows[c]["ratio"] is not None]
        tname = tkey[1]
        lname = "total protein" if tp_mode else lkey[1]
        nk = f"{tb.name}/{tname}"
        self._drop("wb.no_usable_control", nk)
        # every lane refused because a band is saturated: a uniform decline (status 'saturated' in every lane, no
        # ratios, one standard finding) instead of an error the caller has to work around
        pair_key = f"{nk}/over_{clean_id_part(str(lkey[1]).lower())}"
        self._drop("wb.all_bands_saturated", pair_key)
        live = [r for r in rows.values() if not str(r["status"]).startswith("excluded")]
        declined = bool(live) and all("saturated" in r["status"] for r in live)
        sentence = None
        if declined:
            for r in live:
                r["saturated_band"] = r["status"].replace("refused: saturated ", "")
                r["status"] = "saturated"
            cover = [f for f in self.findings if f.code == "wb.all_bands_saturated"
                     and set(map(str, f.samples)) & {nk, f"{lkey[0]}/{lkey[1]}"}]
            sentence = cover[0].message if cover else all_saturated_sentence(
                f"{tb.name} {tname} / {lname}", len(live), SATURATED_PCT, pair=True)
            if not cover:
                self._add(Finding("wb.all_bands_saturated", "block", sentence, [pair_key],
                                  {"lanes": [r["lane"] for r in live],
                                   "saturated_band": {int(r["lane"]): r["saturated_band"] for r in live}}))
        if not ctrl and not declined:
            # only saturation falls back to ratios: an excluded or missing control lane is a choice to make again
            if not any("saturated" in rows[c]["status"] for c in control if c in rows) \
                    or not any(r["ratio"] is not None for r in rows.values()):
                raise WbError(f"no usable control lane among {control} (statuses: "
                              f"{ {c: rows[c]['status'] for c in control if c in rows} }); choose other control_lanes")
            # every control lane is saturated or missing: keep the unsaturated pairs' ratios (not relative to a
            # control) rather than an empty table; saturated lanes keep their 'refused: saturated' status
            ok = [k for k, r in rows.items() if r["ratio"] is not None]
            self._add(Finding("wb.no_usable_control", "warn",
                              f"{nk}: no control lane among {control} has a usable ratio "
                              f"({'; '.join(f'lane {c}: ' + rows[c]['status'] for c in control if c in rows) or 'not measured'}). "
                              f"The {tname} / {lname} ratios of the {len(ok)} lane(s) without a saturated or missing "
                              f"band (lanes {ok}) are stored (ratio, not relative to a control) and the saturated lanes "
                              "are marked. Choose an unsaturated control lane (control_lanes=) to express them relative "
                              "to it, or report the ratios with the saturated lanes named; never fill in the saturated "
                              "lanes.", [nk], {"control_lanes": control, "lanes_with_ratio": ok,
                                               "saturated": [k for k, r in rows.items() if "saturated" in r["status"]]}))
        ref = float(np.mean(ctrl)) if ctrl else None
        for k, r in rows.items():
            sid = f"{tb.name}/lane{k}/{tname}"
            prov = {"tool": "wb_normalize", "loading": f"{lkey[0]}:{lkey[1]}", "control_lanes": control}
            if off:
                prov["loading_lane"] = k + off
            if r["ratio"] is not None and ref is None:
                self.store.number(f"wb/{sid}/ratio", r["ratio"], "", f"{sid}: {tname} / {lname} (no usable control "
                                  "lane: not relative to a control)", prov)
                if self.store.get(f"wb/{sid}/normalized") is not None:
                    self.store.items.pop(f"wb/{sid}/normalized")
                    self.store.save()
            elif r["ratio"] is not None:
                r["normalized"] = r["ratio"] / ref
                self.store.number(f"wb/{sid}/ratio", r["ratio"], "", f"{sid}: {tname} / {lname}", prov)
                self.store.number(f"wb/{sid}/normalized", r["normalized"], "x control",
                                  f"{sid}: {tname} / {lname}, relative to control lane(s) {control}", prov)
                if r.get("tp_normalized_signal") is not None:
                    self.store.number(f"wb/{sid}/tp_normalized_signal", r["tp_normalized_signal"], "a.u.",
                                      f"{sid}: {tname} density / total-protein normalization factor", prov)
            else:
                for m in ("ratio", "normalized", "tp_normalized_signal"):
                    if self.store.get(f"wb/{sid}/{m}") is not None:
                        self.store.items.pop(f"wb/{sid}/{m}")
                self.store.save()
        # uneven loading: loading-control densities across the lanes that have one (total protein has its own check)
        ld = {k: lq[k + off]["density"] for k in use
              if lq[k + off]["status"] == "ok" and lq[k + off]["density"] and lq[k + off]["density"] > 0}
        lk = f"{lkey[0]}/{lkey[1]}"
        self._drop("wb.uneven_loading", lk)
        if len(ld) >= 2 and not tp_mode:
            mx, mn = max(ld.values()), min(ld.values())
            self.store.number(f"wb/{lkey[0]}/{lkey[1]}/loading_max_over_min", mx / mn, "",
                              f"{lk}: loading control max/min across lanes", {"tool": "wb_normalize"})
            if mx / mn > UNEVEN_LOADING_RATIO:
                med = float(np.median(list(ld.values())))
                self._add(Finding("wb.uneven_loading", "warn",
                                  f"{lk}: the loading control varies {mx / mn:.1f}x across lanes (more than "
                                  f"{UNEVEN_LOADING_RATIO:g}x). Normalization assumes target and loading control are "
                                  "both in their linear range; with loading this uneven that is doubtful, so the "
                                  "normalized values need a caveat (or reload the gel).", [lk],
                                  {"relative_loading": {int(k): _r(v / med, 3) for k, v in ld.items()},
                                   "max_over_min": _r(mx / mn, 3)}))
        self.norm[tkey] = {"loading": lkey, "control_lanes": control, "reference_ratio": ref, "lanes": rows,
                           "total_protein": tp_mode, **({"lane_offset": off} if off else {})}
        df = pd.DataFrame(list(rows.values()))
        self.store.table(f"wb/{tb.name}/{tname}/normalized", df, f"{tb.name} {tname} / {lname}",
                         {"tool": "wb_normalize"})
        self._record("normalize", target_blot=tkey[0], target=target, loading_blot=lkey[0], loading=loading,
                     control_lanes=control, lanes=lanes, **({"lane_offset": off} if off else {}))
        out = {"target": f"{tkey[0]}:{tname}", "loading": f"{lkey[0]}:{lkey[1]}", "control_lanes": control,
               "lanes": [{"lane": r["lane"], "label": r["label"], "ratio": _r(r["ratio"], 4),
                          "normalized": _r(r["normalized"], 4), "status": r["status"],
                          "id": f"wb/{tb.name}/lane{r['lane']}/{tname}/normalized" if r["normalized"] is not None
                          else None} | ({"tp_factor": _r(r.get("tp_factor"), 4)} if tp_mode else {})
                         | ({"loading_lane": r["loading_lane"]} if "loading_lane" in r else {})
                         | ({"ratio_id": f"wb/{tb.name}/lane{r['lane']}/{tname}/ratio"}
                            if ref is None and r["ratio"] is not None else {})
                         for r in rows.values()]}
        if off:
            out["lane_offset"] = off
        if declined:
            out["note"] = sentence
        elif ref is None:
            out["note"] = ("no usable control lane: ratios of the unsaturated pairs only (not relative to a control); "
                           "saturated lanes are marked in status")
        return out

    # --------------------------------------------------------- summarize
    def summarize(self, target=None, excluded=None, replicates=None):
        """Per sample label and target, across blots. Without replicates: a blot is one replicate (lanes of one
        sample on a blot are averaged first, as technical repeats). With replicates ({"<blot>/lane<k>" | label |
        "lane<k>": biological replicate}): lanes, then blots, of one biological replicate are averaged first (they
        are technical), and the label's mean, SD and n are over biological replicates."""
        excluded = excluded or {}
        rep_map = {str(k): str(v) for k, v in (replicates or {}).items() if v not in (None, "")}
        recs, unmapped = [], set()
        for (bl, t), nm in self.norm.items():
            if target and t != clean_id_part(str(target).lower()):
                continue
            for k, r in nm["lanes"].items():
                if r["normalized"] is None or self._lane_excluded(bl, k, excluded):
                    continue
                lab = r["label"] or f"lane{k}"
                rec = {"blot": bl, "lane": k, "target": t, "label": lab, "normalized": r["normalized"]}
                if rep_map:
                    rep = next((rep_map[x] for x in (f"{bl}/lane{k}", lab, f"lane{k}") if x in rep_map), None)
                    if rep is None:
                        unmapped.add(f"{bl}/lane{k} ({lab})")
                        rep = lab
                    rec["replicate"] = rep
                recs.append(rec)
        if not recs and any(r["status"] == "saturated" for nm in self.norm.values() for r in nm["lanes"].values()):
            raise WbError("no normalized values to summarize: every lane normalized so far has a saturated band "
                          "(finding wb.all_bands_saturated); report that ratios were not computed and why")
        if not recs:
            raise WbError("nothing normalized yet; call wb_normalize first")
        df = pd.DataFrame(recs)
        if rep_map:
            return self._summarize_replicates(df, target, rep_map, sorted(unmapped))
        per_blot = df.groupby(["target", "label", "blot"], as_index=False)["normalized"].mean()
        rows = []
        for (t, lab), g in per_blot.groupby(["target", "label"], sort=False):
            v = g["normalized"].to_numpy()
            sd = float(np.std(v, ddof=1)) if len(v) > 1 else float("nan")
            sid = f"wb/sample/{clean_id_part(lab)}/{t}"
            self.store.number(f"{sid}/normalized", float(v.mean()), "x control", f"{lab} {t}: mean normalized over blots",
                              {"tool": "wb_summarize", "blots": list(g["blot"])})
            self.store.number(f"{sid}/n_blots", len(v), "", f"{lab} {t}: blots (replicates)", {"tool": "wb_summarize"})
            if len(v) > 1:
                self.store.number(f"{sid}/sd", sd, "x control", f"{lab} {t}: SD over blots", {"tool": "wb_summarize"})
            rows.append({"target": t, "label": lab, "normalized_mean": float(v.mean()), "sd": sd, "n_blots": len(v)})
        self.summary = pd.DataFrame(rows)
        self.replicates = None
        self.findings = [f for f in self.findings if f.code != "wb.single_blot"]
        if all(r["n_blots"] == 1 for r in rows):
            self._add(Finding("wb.single_blot", "info",
                              "every value rests on one blot: there is no blot-to-blot replicate, and lanes "
                              "re-measured on the same membrane are not replicates.", [], {}))
        self._record("summarize", target=target)
        out = {"samples": json.loads(self.summary.to_json(orient="records")),
               "unit": "blot: each blot is counted as an independent biological replicate"}
        if any(r["n_blots"] > 1 for r in rows):
            out["unit_note"] = ("n and SD are over blots. If the blots re-run the same lysates, they are technical: "
                                "give replicate= (a condition field such as 'subject', or {lane or label: biological "
                                "replicate}) so lanes and blots of one biological sample are averaged first")
        return out

    def _summarize_replicates(self, df, target, rep_map, unmapped):
        """summarize with a biological-replicate map: lanes of one replicate on one blot, then its blots, are averaged
        (technical); each label's mean, SD and n are over biological replicates. Per replicate values are stored as
        wb/bio/<replicate>/<target>/normalized (wb/bio/<replicate>_<label>/... when a replicate carries several
        labels), the per-label results under the old IDs wb/sample/<label>/<target>/..."""
        per_blot = df.groupby(["target", "label", "replicate", "blot"], as_index=False).agg(
            normalized=("normalized", "mean"), n_lanes=("lane", "count"))
        per_rep = per_blot.groupby(["target", "label", "replicate"], as_index=False, sort=False).agg(
            normalized=("normalized", "mean"), n_blots=("blot", "nunique"), n_lanes=("n_lanes", "sum"))
        labels_of = per_rep.groupby(["target", "replicate"])["label"].nunique()
        rep_rows = []
        for _, r in per_rep.iterrows():
            key = r["replicate"] if labels_of[(r["target"], r["replicate"])] == 1 else f"{r['replicate']}_{r['label']}"
            bid = f"wb/bio/{clean_id_part(key)}/{r['target']}"
            prov = {"tool": "wb_summarize", "replicate": r["replicate"], "label": r["label"]}
            self.store.number(f"{bid}/normalized", float(r["normalized"]), "x control",
                              f"{r['replicate']} ({r['label']}) {r['target']}: mean of its lanes and blots", prov)
            self.store.number(f"{bid}/n_lanes", int(r["n_lanes"]), "", f"{r['replicate']} {r['target']}: lanes "
                              "(technical)", prov)
            self.store.number(f"{bid}/n_blots", int(r["n_blots"]), "", f"{r['replicate']} {r['target']}: blots "
                              "(technical)", prov)
            rep_rows.append({"target": r["target"], "label": r["label"], "replicate": r["replicate"], "sample": key,
                             "normalized": float(r["normalized"]), "n_lanes": int(r["n_lanes"]),
                             "n_blots": int(r["n_blots"])})
        self.replicates = pd.DataFrame(rep_rows)
        rows = []
        for (t, lab), g in per_rep.groupby(["target", "label"], sort=False):
            v = g["normalized"].to_numpy()
            sd = float(np.std(v, ddof=1)) if len(v) > 1 else float("nan")
            nb = int(df[(df["target"] == t) & (df["label"] == lab)]["blot"].nunique())
            sid = f"wb/sample/{clean_id_part(lab)}/{t}"
            prov = {"tool": "wb_summarize", "replicates": list(g["replicate"]), "unit": "biological replicate"}
            self.store.number(f"{sid}/normalized", float(v.mean()), "x control",
                              f"{lab} {t}: mean normalized over biological replicates", prov)
            self.store.number(f"{sid}/n_blots", nb, "", f"{lab} {t}: blots", prov)
            self.store.number(f"{sid}/n_bio", len(v), "", f"{lab} {t}: biological replicates", prov)
            if len(v) > 1:
                self.store.number(f"{sid}/sd", sd, "x control", f"{lab} {t}: SD over biological replicates", prov)
            rows.append({"target": t, "label": lab, "normalized_mean": float(v.mean()), "sd": sd, "n_blots": nb,
                         "n_bio": len(v), "unit": "biological replicate"})
        self.summary = pd.DataFrame(rows)
        self.findings = [f for f in self.findings if f.code not in ("wb.single_blot", "wb.blots_as_replicates")]
        if all(r["n_bio"] == 1 for r in rows):
            self._add(Finding("wb.single_blot", "info",
                              "every value rests on one biological replicate: lanes and blots of one sample are "
                              "technical repeats, not replicates.", [], {}))
        self.store.table("wb/replicates", self.replicates, "normalized value per biological replicate",
                         {"tool": "wb_summarize"})
        self._record("summarize", target=target, replicates=rep_map)
        out = {"samples": json.loads(self.summary.to_json(orient="records")),
               "replicates": json.loads(self.replicates.to_json(orient="records")),
               "unit": "biological replicate: lanes and blots of one replicate were averaged first",
               "value_id": "wb/bio/{sample}/<target>/normalized (conditions keyed by the replicate), or "
                           "wb/sample/{sample}/<target>/normalized when each label is one replicate"}
        if unmapped:
            out["unmapped_lanes"] = unmapped[:20]
            out["unmapped_note"] = "these lanes have no replicate in the map: each label was taken as its own replicate"
        return out

    def check_replicate_unit(self, conditions=None, tests=None):
        """wb.blots_as_replicates (warn): the summary counts blots of one biological sample as replicates (the
        conditions give each label one subject, yet it has several blots), or a group test on lane-level values
        counts lanes of one sample (same label or same biological replicate) as separate samples."""
        self.findings = [f for f in self.findings if f.code != "wb.blots_as_replicates"]
        msgs, samples, ev = [], [], {}
        conditions = conditions or {}
        if self.summary is not None and "n_bio" not in self.summary.columns:
            fields = ("subject", "animal", "mouse", "rat", "donor", "patient", "individual", "lysate", "replicate",
                      "biological_replicate", "bio_rep", "culture", "experiment")
            hit = []
            for _, r in self.summary.iterrows():
                c = conditions.get(str(r["label"])) or {}
                f = next((f for f in fields if f in {k.lower() for k in c}), None)
                if f and int(r["n_blots"]) > 1:
                    hit.append((str(r["label"]), int(r["n_blots"]), f))
            if hit:
                msgs.append("the summary counts blots as replicates, but the conditions give "
                            + ", ".join(f"{lab} one {f} ({n} blots)" for lab, n, f in hit[:6])
                            + ": those blots re-run one biological sample, so their SD and n are technical")
                samples += [lab for lab, _, _ in hit]
                ev["labels"] = {lab: n for lab, n, _ in hit}
        lane_re = re.compile(r"^wb/([^/]+)/(?:lane)?\{sample\}/")
        for e in tests or []:
            m = lane_re.match(str(e.get("value_id") or ""))
            if not m or m.group(1) == "sample" or m.group(1) == "bio":
                continue
            bl = m.group(1)
            b = self.blots.get(bl)
            if b is None:
                continue
            rep_of = {}
            for s in e.get("samples") or []:
                k = re.sub(r"^lane", "", str(s))
                if k.isdigit() and b.labels.get(int(k)):
                    rep_of[s] = b.labels[int(k)]
            dup = {lab for lab in rep_of.values() if list(rep_of.values()).count(lab) > 1}
            if dup:
                msgs.append(f"the test {e.get('name')} counts lanes of {bl} as samples, and lanes "
                            + ", ".join(sorted(s for s, lab in rep_of.items() if lab in dup)[:8])
                            + f" carry the same sample ({', '.join(sorted(dup)[:4])})")
                samples += sorted(dup)
                ev.setdefault("tests", []).append(e.get("name"))
        if msgs:
            self._add(Finding("wb.blots_as_replicates", "warn",
                              "Technical repeats counted as replicates: " + "; ".join(msgs) + ". Run wb_summarize "
                              "with replicate= (a condition field such as 'subject', or {lane or label: biological "
                              "replicate}) and test one value per biological replicate.", sorted(set(samples)), ev))
        return [f for f in self.findings if f.code == "wb.blots_as_replicates"]

    @staticmethod
    def _lane_excluded(blot, lane, excluded):
        return any(k in excluded for k in (f"{blot}/lane{lane}", f"lane{lane}", f"{blot}"))

    # ------------------------------------------------------------- tables
    def lanes_table(self, target=None, excluded=None):
        excluded = excluded or {}
        rows = []
        for (bl, t), nm in self.norm.items():
            if target and t != clean_id_part(str(target).lower()):
                continue
            for k, r in nm["lanes"].items():
                ex = self._lane_excluded(bl, k, excluded) or (r["label"] in excluded if r["label"] else False)
                note = next((excluded[x] for x in (f"{bl}/lane{k}", f"lane{k}", bl, r["label"]) if x in excluded), "")
                rows.append({"blot": bl, "lane": k, "label": r["label"], "target": t, "loading": nm["loading"][1],
                             "target_density": None if ex else r["target_density"],
                             "loading_density": None if ex else r["loading_density"],
                             "ratio_raw": None if ex else r["ratio"],
                             "target_over_loading": None if ex else r["normalized"],
                             "status": ("excluded: " + note) if ex else r["status"]}
                            | ({"tp_factor": None if ex else r.get("tp_factor")} if nm.get("total_protein") else {})
                            | ({"loading_lane": r.get("loading_lane")} if nm.get("lane_offset") else {}))
        if not rows:
            raise WbError("nothing normalized yet; call wb_normalize first")
        return pd.DataFrame(rows)

    def bands_table(self):
        rows = []
        for (bl, t), bs in self.bands.items():
            q = (bs["quant"] or {}).get("lanes", {})
            for k, r in bs["lanes"].items():
                qq = q.get(k, {})
                rows.append({"blot": bl, "lane": k, "label": self.blots[bl].labels.get(k), "target": t,
                             "detected": r["detected"], "row": r["row"], "top": r["top"], "bottom": r["bottom"],
                             "density": qq.get("density"), "saturated_pct": qq.get("saturated_pct"),
                             "status": qq.get("status", "not quantified")})
        return pd.DataFrame(rows)

    # ------------------------------------------------------------- figure
    def _overlay(self, b: Blot):
        if not self.figures:
            return
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import Rectangle
        lo, hi = np.percentile(b.signal, [1, 99.8])
        h, w = b.shape
        fig, ax = plt.subplots(figsize=(min(9, 2 + w / 80), min(6, 1 + h / 80)))
        ax.imshow(b.signal, cmap="gray_r", vmin=lo, vmax=hi, aspect="auto")   # bands dark, as on film
        for ln in b.lanes:
            col = {"ladder": "tab:green", "excluded": "tab:gray"}.get(ln["role"], "tab:blue")
            ax.add_patch(Rectangle((ln["x0"], 0), ln["x1"] - ln["x0"], h - 1, fill=False, ec=col, lw=0.6,
                                   ls="--" if ln["role"] == "excluded" else "-"))
            ax.text(ln["center"], 2, str(ln["lane"]), color=col, fontsize=6, ha="center", va="top")
        tp = self.tp.get(b.name)
        if tp:
            for v in tp["lanes"].values():
                x0, y0, x1, y1 = v["box"]
                ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, fill=False, lw=0.9,
                                       ec="red" if v["status"] == "saturated" else "tab:purple"))
        for (bl, t), bs in self.bands.items():
            if bl != b.name:
                continue
            q = (bs["quant"] or {}).get("lanes", {})
            for k, r in bs["lanes"].items():
                ln = b.lane(k)
                st = q.get(k, {}).get("status")
                col = "red" if st == "saturated" else ("orange" if not r["detected"] else "tab:cyan")
                x0, x1 = r.get("x0", ln["x0"]), r.get("x1", ln["x1"])
                ax.add_patch(Rectangle((x0, r["top"]), x1 - x0, r["bottom"] - r["top"] + 1,
                                       fill=False, ec=col, lw=0.9, ls=":" if r.get("manual") else "-"))
            ax.text(w - 1, bs["window"][0], t, color="tab:cyan", fontsize=6, ha="right", va="bottom")
        ax.set_title(f"{b.name}: lanes and bands (red = saturated, orange = not detected"
                     + (", purple = total-protein lanes" if tp else "") + ")", fontsize=7)
        ax.set_xticks([])
        ax.set_yticks([])
        self.store.figure(f"wb/{b.name}/fig/overlay", fig, f"{b.name}: detected lanes and bands", {"tool": "wb"})
        plt.close(fig)

    # ------------------------------------------------------------- review
    def review_payload(self, blots=None):
        """Everything the scientist needs to check a blot, in image pixels (x1, y1 exclusive): the stored display
        image, lanes, band boxes per target with raw / background / net values and flags, total-protein lanes."""
        out = []
        codes = {}
        for f in self.findings:
            for smp in f.samples:
                codes.setdefault(str(smp), set()).add(f.code)
        for b in self.blots.values():
            if blots and b.name not in blots:
                continue
            img = self.store.get(f"wb/{b.name}/image")
            prov = img.provenance if img is not None else {}
            entry = {"blot": b.name, "file": b.path.name, "width_px": b.shape[1], "height_px": b.shape[0],
                     "image": ({"path": img.path, "scale": prov.get("scale"),
                                "display_width_px": prov.get("display_width_px"),
                                "display_height_px": prov.get("display_height_px")} if img is not None else None),
                     "inverted": b.inverted, "film_like": b.film,
                     "lanes": [{"lane": ln["lane"], "label": b.labels.get(ln["lane"]), "x0": ln["x0"], "x1": ln["x1"],
                                "role": ln["role"], "excluded": b.excluded.get(ln["lane"])} for ln in b.lanes],
                     "ladder": ({"lane": self.ladders[b.name]["lane"],
                                 "bands": [{"row": r, "kda": k} for r, k in zip(self.ladders[b.name]["rows"],
                                                                                self.ladders[b.name]["sizes_kda"])]}
                                if b.name in self.ladders else None),
                     "targets": {}, "total_protein": None,
                     "flags": sorted(codes.get(b.name, set()))}
            for (bl, t), bs in self.bands.items():
                if bl != b.name:
                    continue
                q = bs["quant"] or {}
                ql = q.get("lanes", {})
                det = [r for r in bs["lanes"].values() if r["detected"]]
                med_row = float(np.median([r["row"] for r in det])) if det else None
                skew = "wb.band_skew" in codes.get(f"{b.name}/{t}", set())
                bands = {}
                for k, r in bs["lanes"].items():
                    v = ql.get(k, {})
                    sid = f"{b.name}/lane{k}/{t}"
                    c = codes.get(sid, set())
                    flags = []
                    if v.get("status") == "saturated":
                        flags.append("saturated")
                    if not r["detected"]:
                        flags.append("missing")
                    if skew and med_row is not None and abs(r["row"] - med_row) > SKEW_MIN_PX:
                        flags.append("tilted")
                    for code, fl in (("wb.low_signal", "low_signal"), ("wb.flat_top", "flat_top"),
                                     ("wb.outside_linear_range", "outside_linear_range")):
                        if code in c:
                            flags.append(fl)
                    if r.get("manual"):
                        flags.append("set_by_hand")
                    bands[str(k)] = {"box": [r.get("x0", b.lane(k)["x0"]), r["top"], r.get("x1", b.lane(k)["x1"]),
                                             r["bottom"] + 1],
                                     "row": r["row"], "detected": r["detected"],
                                     "status": v.get("status", "not quantified"),
                                     "raw": _r(v.get("raw"), 2), "background": _r(v.get("background_total"), 2),
                                     "net": _r(v.get("density"), 2), "saturated_pct": _r(v.get("saturated_pct"), 3),
                                     "density_id": f"wb/{sid}/density" if v.get("density") is not None else None,
                                     "flags": flags}
                entry["targets"][t] = {"window": bs["window"],
                                       "background": ({"method": q["background"], "radius_px": q.get("radius_px"),
                                                       "border_px": q.get("border_px"),
                                                       "border_segments": q.get("border_segments")} if q else None),
                                       "bands": bands, "flags": sorted(codes.get(f"{b.name}/{t}", set()))}
            tp = self.tp.get(b.name)
            if tp:
                entry["total_protein"] = {
                    "target_blot": tp["target_blot"], "registration": tp["registration"], "rows": tp["rows"],
                    "background": {"method": tp["background"], "border_px": tp["border_px"],
                                   "border_segments": tp["border_segments"]},
                    "lanes": {str(k): {"box": v["box"], "raw": _r(v["raw"], 2),
                                       "background": _r(v["background"] * (v["box"][2] - v["box"][0])
                                                        * (v["box"][3] - v["box"][1]), 2),
                                       "net": _r(v["signal"], 2), "factor": _r(v["factor"], 4), "status": v["status"],
                                       "flags": (["saturated"] if v["status"] == "saturated" else [])
                                       + (["uneven"] if v["factor"] is not None and not
                                          TP_FACTOR_RANGE[0] <= v["factor"] <= TP_FACTOR_RANGE[1] else [])}
                              for k, v in tp["lanes"].items()}}
            out.append(entry)
        return out

    def normalized_summary(self):
        """Per normalized (blot, target): lane -> normalized value and status, for the review's 'now' block."""
        return [{"target": f"{bl}:{t}", "loading": f"{nm['loading'][0]}:{nm['loading'][1]}",
                 "lanes": {str(k): {"normalized": _r(r["normalized"], 4), "status": r["status"]}
                           for k, r in nm["lanes"].items()}} for (bl, t), nm in self.norm.items()]

    # ------------------------------------------------------------- verify
    def verify(self, ws=None) -> list[Finding]:
        if ws is not None:
            self.check_replicate_unit(getattr(ws, "conditions", None), ws.__dict__.get("stats_tests"))
        out = list(self.findings)
        quantified = {k for k, bs in self.bands.items() if bs["quant"]}
        loadings = {nm["loading"] for nm in self.norm.values()}
        lone = sorted(f"{b}/{t}" for (b, t) in quantified - set(self.norm) - loadings)
        if lone and self.norm:
            out.append(Finding("wb.not_normalized", "info",
                               f"{lone} were quantified but not normalized to a loading control; raw densities "
                               "differ with loading and exposure and are not comparable between lanes.", lone, {}))
        return out

    def recipe(self):
        return {"version": 1, "ops": self.ops}


# ------------------------------------------------------------------ review changes
CHANGE_KINDS = ("blot_lanes", "blot_bands", "blot_exclude", "blot_background")


def change_key(c):
    """The key revise.regate expects for an applied change (same rule as revise._change_key)."""
    return c.get("key") or f"{c['kind']}:{c.get('target') or c.get('plate') or c.get('blot') or ''}"


def changes_from_response(response):
    """A review_blot answer as a list of change dicts (the CHANGE kinds revise.regate takes):
    {"kind": "blot_lanes", "blot", "lanes": [[x0, x1], ...]}
    {"kind": "blot_bands", "blot", "target", "boxes": {lane: [x0, y0, x1, y1]}}
    {"kind": "blot_exclude", "blot", "lanes": [k, ...], "reason"}
    {"kind": "blot_background", "blot" (or "*"), "target" (optional), "method", "radius_px", "border_px",
     "border_segments"}"""
    out = []
    for bl, lanes in (response.get("lanes") or {}).items():
        if lanes:
            out.append({"kind": "blot_lanes", "blot": bl, "lanes": [[float(a), float(z)] for a, z in lanes],
                        "key": f"blot_lanes:{bl}"})
    for bl, per in (response.get("bands") or {}).items():
        for t, boxes in (per or {}).items():
            if boxes:
                out.append({"kind": "blot_bands", "blot": bl, "target": t,
                            "boxes": {str(k): [float(v) for v in bx] for k, bx in boxes.items()},
                            "key": f"blot_bands:{bl}/{clean_id_part(str(t).lower())}"})
    for bl, lanes in (response.get("exclude_lanes") or {}).items():
        if lanes:
            out.append({"kind": "blot_exclude", "blot": bl, "lanes": [int(k) for k in lanes],
                        "reason": (response.get("comment") or "excluded in review").strip()[:200],
                        "key": f"blot_exclude:{bl}"})
    bg = response.get("background") or {}
    items = [("*", bg)] if "method" in bg else list(bg.items())
    for bl, spec in items:
        if not spec:
            continue
        if spec.get("method") not in BACKGROUND_METHODS:
            raise WbError(f"background method must be one of {BACKGROUND_METHODS}; got {spec.get('method')!r}")
        if spec.get("border_segments") is not None and spec["border_segments"] not in BORDER_SEGMENTS:
            raise WbError(f"border_segments must be one of {BORDER_SEGMENTS}")
        c = {"kind": "blot_background", "blot": bl, "method": spec["method"]}
        for k in ("target", "radius_px", "border_px", "border_segments"):
            if spec.get(k) is not None:
                c[k] = spec[k]
        c["key"] = f"blot_background:{bl}" + (f"/{clean_id_part(str(c['target']).lower())}" if c.get("target") else "")
        out.append(c)
    return out


def _same_blot(a, b):
    if a is None or b is None:
        return False
    if str(b) == "*":
        return True
    ca = {clean_id_part(str(a)), clean_id_part(Path(str(a)).stem)}
    cb = {clean_id_part(str(b)), clean_id_part(Path(str(b)).stem)}
    return bool(ca & cb)


def _same_target(a, b):
    return a is not None and b is not None and clean_id_part(str(a).lower()) == clean_id_part(str(b).lower())


def apply_changes_to_call(name, args, changes):
    """A recorded wb tool call (name 'wb_detect_lanes' ...) or session op ('detect_lanes' ...) with the review's
    changes put in. Returns (new args, keys of the changes applied) or None when no change concerns it."""
    op = name[3:] if name.startswith("wb_") else name
    args = dict(args or {})
    keys = set()
    blot = args.get("blot")
    for c in changes or ():
        kind = c.get("kind")
        if kind not in CHANGE_KINDS or not _same_blot(blot, c.get("blot")):
            continue
        if kind == "blot_lanes" and op in ("detect_lanes", "total_protein") and c.get("blot") != "*":
            args["lane_boundaries"] = [[float(a), float(z)] for a, z in c["lanes"]]
            if op == "detect_lanes":
                args.pop("n_lanes", None)
                args.pop("rows", None)
            else:
                args.pop("offset_px", None)
            keys.add(change_key(c))
        elif kind == "blot_exclude" and op in ("detect_lanes", "total_protein") and c.get("blot") != "*":
            args["exclude_lanes"] = sorted({int(k) for k in (args.get("exclude_lanes") or [])}
                                           | {int(k) for k in c["lanes"]})
            args["exclude_reason"] = c.get("reason") or args.get("exclude_reason") or "excluded in review"
            keys.add(change_key(c))
        elif kind == "blot_bands" and op == "detect_bands" and _same_target(args.get("target"), c.get("target")):
            boxes = {str(k): v for k, v in (args.get("boxes") or {}).items()}
            boxes.update({str(int(k)): [float(v) for v in bx] for k, bx in c["boxes"].items()})
            args["boxes"] = boxes
            keys.add(change_key(c))
        elif kind == "blot_background":
            tgt = c.get("target")
            tp_call = op == "total_protein"
            if op == "quantify" and (tgt is None or _same_target(args.get("target"), tgt)) \
                    and not _same_target(tgt, "total_protein"):
                args["background"] = c["method"]
            elif tp_call and (tgt is None or _same_target(tgt, "total_protein")) and c["method"] in TP_BACKGROUNDS:
                args["background"] = c["method"]
            else:
                continue
            for k in ("radius_px", "border_px", "border_segments"):
                if c.get(k) is not None and not (tp_call and k == "radius_px"):
                    args[k] = c[k]
            keys.add(change_key(c))
    return (args, keys) if keys else None


def rewrite_ops(ops, changes):
    """The session's recorded operations with the review's changes applied (the originals are untouched).
    Returns (ops, keys of the changes applied)."""
    out, applied = [], set()
    for op in ops:
        kw = {k: v for k, v in op.items() if k != "op" and not k.startswith("_")}
        got = apply_changes_to_call(op["op"], kw, changes)
        if got is not None:
            kw, keys = got
            applied |= keys
        out.append({"op": op["op"], **kw})
    return out, applied


def change_text(c):
    """One line per change, for the version note and the methods."""
    k = c.get("kind")
    if k == "blot_lanes":
        return f"{c.get('blot')}: lanes set by hand ({len(c.get('lanes') or [])} lanes)"
    if k == "blot_bands":
        return (f"{c.get('blot')} {c.get('target')}: band boxes set by hand in lane(s) "
                f"{', '.join(str(x) for x in sorted(int(v) for v in (c.get('boxes') or {})))}")
    if k == "blot_exclude":
        return (f"{c.get('blot')}: lane(s) {', '.join(map(str, c.get('lanes') or []))} excluded"
                + (f" ({c['reason']})" if c.get("reason") else ""))
    if k == "blot_background":
        extra = (f", border {c.get('border_px', BORDER_PX)} px {c.get('border_segments', 'top_bottom')}"
                 if c.get("method") == "border_median" else
                 (f", radius {c['radius_px']} px" if c.get("radius_px") else ""))
        return (f"{'all blots' if c.get('blot') == '*' else c.get('blot')}"
                + (f" {c['target']}" if c.get("target") else "") + f": background {c.get('method')}{extra}")
    return f"{k}: {c}"


# ------------------------------------------------------------------ replay
def find_images(data_dir):
    from ..datafiles import data_files          # never earlier analyses' figures (BenchAnalyst/) or hidden folders
    return data_files(data_dir, IMAGE_SUFFIXES)


def replay(recipe, images, store: ArtifactStore, figures=False) -> WesternBlotSession:
    """Re-run a recorded western blot analysis on the image files (a list of paths or a folder)."""
    if isinstance(recipe, (str, Path)):
        recipe = json.loads(Path(recipe).read_text())
    if "ops" not in recipe and "assays" in recipe:
        recipe = recipe["assays"]["westernblot"]
    paths = find_images(images) if isinstance(images, (str, Path)) else [Path(p) for p in images]
    sess = WesternBlotSession(store)
    sess.figures = figures
    for op in recipe["ops"]:
        kw = {k: v for k, v in op.items() if k != "op" and not k.startswith("_")}
        if op["op"] == "load":
            want = list(kw.pop("files", []) or [])
            by = {p.name: p for p in paths}
            use = [by[n] for n in want if n in by] or paths
            sess.load(use, **kw)
            continue
        getattr(sess, op["op"])(**kw)
    return sess


# ----------------------------------------------------------------- methods
def methods_text(recipe) -> str:
    """The western blot methods paragraph, every parameter taken from the recipe."""
    if "ops" not in recipe and "assays" in recipe:
        recipe = recipe["assays"].get("westernblot") or {"ops": []}
    ops = recipe.get("ops", [])
    s = []
    load = next((o for o in ops if o["op"] == "load"), None)
    if load:
        res = load.get("_resolved") or {}
        inv = sorted(n for n, r in res.items() if r.get("inverted"))
        s.append(f"{len(load.get('files', []))} blot image(s) were analyzed in BioAnalyst"
                 + (f" (channel {load['channel']})" if load.get("channel") is not None else "") + "."
                 + (f" Images with dark bands on a light background ({', '.join(inv)}) were inverted against their "
                    "bit-depth ceiling so that intensity increases with signal." if inv else ""))
        film = sorted(n for n, r in res.items() if r.get("film"))
        if film:
            s.append(f"{', '.join(film)} {'is a film scan' if len(film) == 1 else 'are film scans'}; film responds "
                     "nonlinearly to light and saturates below the scanner's ceiling, so densities from "
                     f"{'it' if len(film) == 1 else 'them'} are semi-quantitative unless a dilution series shows the "
                     "bands in the linear range.")
    for o in ops:
        if o["op"] != "transform":
            continue
        r = o.get("_resolved") or {}
        parts = ([f"rotated {o['rotate']} degrees clockwise"] if o.get("rotate") else []) + \
                ([f"deskewed by {r['deskew_deg']:g} degrees (bilinear interpolation, clipped pixels kept clipped)"]
                 if r.get("deskew_deg") else []) + \
                ([f"cropped to x {r['crop'][0]}-{r['crop'][2]}, y {r['crop'][1]}-{r['crop'][3]} px"] if r.get("crop")
                 else [])
        if parts:
            s.append(f"{o['blot']} was " + ", then ".join(parts) + " before lanes were located.")
    for o in ops:
        if o["op"] != "detect_lanes":
            continue
        if o.get("lane_boundaries"):
            s.append(f"Lanes of {o['blot']} were set by hand ({len(o['lane_boundaries'])} lanes).")
        elif o.get("lanes_from"):
            s.append(f"Lanes of {o['blot']} were taken from {o['lanes_from']} (same membrane).")
        else:
            s.append(f"Lanes of {o['blot']} were located from the column intensity profile"
                     + (f" ({o['n_lanes']} lanes on a regular grid fitted to the profile peaks)" if o.get("n_lanes")
                        else " (peaks on a regular lane grid)")
                     + f"; each lane was integrated over the central {100 * float(o.get('width_frac') or LANE_WIDTH_FRAC):.0f}% "
                     "of the lane spacing.")
        if o.get("exclude_lanes"):
            s.append(f"Lane(s) {', '.join(map(str, o['exclude_lanes']))} of {o['blot']} were excluded"
                     + (f" ({o['exclude_reason']})" if o.get("exclude_reason") else "") + ".")
    for o in ops:
        if o["op"] == "ladder":
            s.append(f"Molecular weights on {o['blot']} were estimated from the ladder in lane {o['lane']} "
                     f"({', '.join(f'{x:g}' for x in o['sizes_kda'])} kDa) by a linear fit of log10(MW) against "
                     "migration distance.")
    for o in ops:
        if o["op"] != "detect_bands":
            continue
        if o.get("rows"):
            where = f"rows {o['rows'][0]}-{o['rows'][1]}"
        elif o.get("position") is not None:
            where = f"row {o['position']} +- {o.get('window') or DEFAULT_HALF_WINDOW} px"
        elif o.get("mw_kda") is not None:
            where = f"{o['mw_kda']} kDa +- {o.get('window') or DEFAULT_HALF_WINDOW} px"
        else:
            where = "a window around the image's single strong band row"
        if o.get("_window") and not o.get("rows"):
            where += f" (rows {o['_window'][0]}-{o['_window'][1]})"
        s.append(f"The {o['target']} band on {o['blot']} was located in each lane's row profile within {where}, and "
                 f"called present when its height exceeded {SNR_MIN:g} times the profile noise"
                 + (f"; each lane was integrated over {2 * o['_box_half_px'] + 1} rows centred on its own band row"
                    if o.get("_box_half_px") else "") + "."
                 + (f" The band boxes of lane(s) {', '.join(sorted(o['boxes'], key=int))} were set by hand on review."
                    if o.get("boxes") else ""))
    for o in ops:
        if o["op"] != "quantify":
            continue
        bg = o.get("background", "rolling_ball")
        rad = o.get("radius_px") or o.get("_radius_px")
        how = {"rolling_ball": "a rolling-ball baseline (morphological opening of the lane profile, radius "
                               + (f"{rad} px" if rad else "1.5 times the band FWHM, at least 10 px")
                               + ("" if o.get("radius_px") or not rad else ", 1.5 times the band FWHM") + ")",
               "linear": "a straight baseline between the profile just outside the band",
               "border_median": (f"the median of a {o.get('border_px') or BORDER_PX}-px border outside the band box "
                                 f"({(o.get('border_segments') or 'top_bottom').replace('_', '/')} segments; Image "
                                 "Studio's median background) subtracted from every pixel of the box"),
               "none": "no background subtraction"}[bg]
        s.append(f"{o['target']} on {o['blot']}: integrated density was the sum of the band's background-subtracted "
                 f"pixel intensities, with {how}; bands with more than {float(o.get('max_saturated_pct', SATURATED_PCT)):g}% "
                 "of their pixels at the bit-depth ceiling or the image maximum were treated as saturated and not "
                 "quantified.")
    for o in ops:
        if o["op"] != "total_protein":
            continue
        reg = o.get("_registration") or {}
        if o.get("lane_boundaries"):
            where = f"lanes set by hand ({len(o['lane_boundaries'])} lanes)"
        elif reg.get("source") == "given":
            where = f"the lanes of {o['target_blot']} moved by the given offset of {reg.get('dx'):g} px"
        elif reg.get("source") == "lane registration (whole-lane signal)":
            where = (f"the lanes of {o['target_blot']} registered onto it at the offset that puts the most stain inside "
                     f"them ({reg.get('dx'):g} px)")
        else:
            where = "its own lanes" + (f", matched to {o['target_blot']}'s by lane number" if o.get("target_blot") else "")
        bgt = (f"the median of a {o.get('border_px') or BORDER_PX}-px border "
               f"({(o.get('border_segments') or 'top_bottom').replace('_', '/')}) subtracted per pixel"
               if o.get("background", "border_median") == "border_median" else "no background subtraction")
        rr = o.get("_rows")
        s.append(f"Total protein on {o['blot']} was measured per whole lane ({where}"
                 + (f"; rows {rr[0]}-{rr[1]}" if rr else "") + f"), with {bgt}; each lane's normalization factor was its "
                 "total-protein signal divided by the mean over the sample lanes.")
        if o.get("exclude_lanes"):
            s.append(f"Lane(s) {', '.join(map(str, o['exclude_lanes']))} of {o['blot']} were excluded"
                     + (f" ({o['exclude_reason']})" if o.get("exclude_reason") else "") + ".")
    for o in ops:
        if o["op"] == "linear_range":
            s.append(f"The linear range of {o['target']} on {o['blot']} was taken from a loading series "
                     f"({', '.join(f'{v:g}' for v in sorted(o['loads'].values()))} {o.get('unit') or 'ug'}) as the widest "
                     f"run of consecutive loads fitting a straight line with R^2 >= {float(o.get('r2_min') or LIN_R2):g} "
                     f"and every point within {100 * float(o.get('max_dev') or LIN_MAX_DEV):g}% of it; bands outside "
                     "the signal of that range were flagged.")
    for o in ops:
        if o["op"] != "normalize":
            continue
        if clean_id_part(str(o["loading"]).lower()) in ("total_protein", "totalprotein", "tp", "revert"):
            s.append(f"{o['target']} densities ({o['target_blot']}) were divided by the total-protein normalization "
                     f"factor of the same lane ({o['loading_blot']}) and expressed relative to the mean of control "
                     f"lane(s) {', '.join(map(str, o.get('control_lanes') or [1]))}.")
        elif o.get("lane_offset"):
            s.append(f"{o['target']} densities ({o['target_blot']}) were divided by the {o['loading']} loading-control "
                     f"density of lane k {int(o['lane_offset']):+d} ({o['loading_blot']}; the loading-control strip of "
                     f"the same scan) and expressed relative to the mean of control lane(s) "
                     f"{', '.join(map(str, o.get('control_lanes') or [1]))}.")
        else:
            s.append(f"{o['target']} densities ({o['target_blot']}) were divided by the {o['loading']} loading-control "
                     f"density of the same lane ({o['loading_blot']}) and expressed relative to the mean of control "
                     f"lane(s) {', '.join(map(str, o.get('control_lanes') or [1]))}.")
    summ = [o for o in ops if o["op"] == "summarize"]
    if summ and summ[-1].get("replicates"):
        s.append("Lanes and blots of one biological replicate were averaged first (technical repeats); means, SDs "
                 "and n are over biological replicates.")
    elif summ:
        s.append("Values were averaged per sample within a blot and then across blots, with blots as replicates.")
    return " ".join(s)


def is_blot_folder(folder):
    """True when a folder's experiment sheet describes western blots (BLOT_RE) rather than histology.
    Without a sheet there is no reliable way to tell a blot scan from a grey IHC image: False."""
    f = Path(folder)
    for name in ("experiment.md", "experiment.yaml", "experiment.yml", "sheet.md", "task.md", "readme.md",
                 "README.md"):
        p = f / name
        if p.exists():
            txt = p.read_text(errors="ignore").lower()
            return bool(BLOT_RE.search(txt))
    return False
