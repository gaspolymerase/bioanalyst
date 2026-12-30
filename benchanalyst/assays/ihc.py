"""IHC / histology images: load, QC, segment nuclei, count positive cells, measure stained area.

The model decides what to run; this module computes every number. The model
may not read images, so each image is described as numbers: tissue fraction,
a sharpness score (variance of the Laplacian of the lightly smoothed gray
image), clipped-pixel fractions, intensity quantiles of each stain after
colour deconvolution, Otsu thresholds, nucleus size distributions and how
cleanly the positive/negative split separates.

Brightfield RGB images are converted to optical density (OD, log10) against
the glass background and unmixed with a stain matrix (default: skimage's
H-E-DAB vectors, the matrix behind skimage.color.rgb2hed; 'hdx' is H-DAB with
a residual channel, or pass three custom RGB vectors). Stain values are in
log10 OD units: ~0.05 is background, 0.2 faint, 0.5 and above strong.
Multichannel fluorescence images are used as intensities scaled to 0-1 of the
dtype range, one plane per named channel.

Nuclei are segmented with scikit-image (smoothing, Otsu or a given
threshold, distance-transform watershed to split touching nuclei, size
filter). Cellpose or StarDist are used only if already installed
(method='cellpose' / 'stardist'). Each nucleus is called positive when its
marker intensity (mean or max over the nucleus, optionally plus a ring for
cytoplasmic stains) is above a per-image threshold; densities are positive
cells per mm^2 of tissue and need a pixel size (TIFF metadata, else a tool
argument; without one no density is reported).

Immunofluorescence (multichannel) images get their own steps: per-cell intensities of every channel
in the nucleus, a ring around it and the whole cell after per-image background subtraction
(cell_intensities), per-marker positive calls and marker combinations such as double-positives
(positive_combinations), Pearson/Manders colocalization with Costes thresholds (colocalization), and
fluorescence QC (per-channel saturation, signal-to-background, vignetting, bleed-through measured in
single-stained controls). Loading reads OME/ImageJ channel names, channels-first or -last stacks, one
file per channel, and 12-bit data in 16-bit files. The statistics live in ihc_fluor.py.

Every operation is recorded, so the analysis replays from recipe.json via
`replay(recipe, image_paths, store)` without the model.
"""

import hashlib
import json
import re
from collections import OrderedDict
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import ndimage as ndi

from ..artifacts import ArtifactStore, clean_id_part
from ..environment import record_backend
from ..findings import Finding
from . import ihc_flatfield as ff
from . import ihc_fluor as fl
from .ihc_fluor import fluorescence_methods_text, image_extra_methods_text  # noqa: F401  (for methods.py)

IMAGE_SUFFIXES = {".tif", ".tiff", ".png", ".jpg", ".jpeg", ".bmp"}

STAIN_PRESETS = {
    "hed": (["hematoxylin", "eosin", "dab"], [[0.65, 0.70, 0.29], [0.07, 0.99, 0.11], [0.27, 0.57, 0.78]]),
    "hdx": (["hematoxylin", "dab", "residual"], [[0.65, 0.704, 0.286], [0.268, 0.57, 0.776], None]),
}
ALIASES = {"h": "hematoxylin", "hem": "hematoxylin", "hema": "hematoxylin", "hematoxylin": "hematoxylin",
           "haematoxylin": "hematoxylin", "e": "eosin", "eosin": "eosin", "d": "dab", "dab": "dab",
           "brown": "dab", "od": "od", "od_sum": "od", "odsum": "od", "optical_density": "od"}

SAMPLE_SUFFIX_RE = re.compile(r"[_\-. ](?:roi|field|fov|img|image|region|tile|area|section|sec|slide|"
                              r"s|r|f|x)?\d+$", re.I)

TISSUE_OD = 0.04            # mean OD over RGB above glass (smoothed) for a pixel to count as tissue ...
PALE_TISSUE_OD = 0.015      # ... or this much when the pixel is tinted (spread of its R, G, B OD > PALE_CHROMA_OD)
PALE_CHROMA_OD = 0.006      # or textured (local SD > PALE_TEXTURE grey levels). Pale neuropil of weakly stained
PALE_TEXTURE = 2.0          # SEA-AD slides sits 0.015-0.04 OD above glass and was counted as glass until 2026-11-27,
#                             shrinking the density denominator up to 20-fold; glass, even dimmed by vignetting, is
#                             neutral (spread < 0.005 OD) and flat (SD < 1 level)
GLASS_FLAT_FRAC = 0.03      # an image holds glass when this fraction of it is within GLASS_FLAT_LEVELS of its
GLASS_FLAT_LEVELS = 3.0     # brightest smoothed level (8-bit grey levels); tiles inside tissue have < 1.5%
MIN_TISSUE_FRACTION = 0.2
BLUR_REL = 0.35             # sharpness below this fraction of the batch median = out of focus
BLUR_ABS = 2.0              # sharpness score (x1e4) below this = out of focus, unless the image is at least
BLUR_ABS_REL = 0.7          # this fraction of its batch median (a pale slide is soft everywhere)
CLIPPED_NEAR_STAIN_PCT = 5.0
POS_FLOOR_OD = 0.10         # auto thresholds on brightfield stains never go below this OD
NUC_FLOOR_OD = 0.10
STAIN_ABSENT_P99 = {"dab": 0.08, "hematoxylin": 0.15}
DEFAULT_DIAMETER_UM = 8.0
THRESHOLD_RATIO_WARN = 2.0
MAG_RATIO_WARN = 1.5
OD_VS_HEMA_RATIO = 3.0      # 'od' segmentation finding this many times the hematoxylin nuclei is suspect
QC_FAIL_CODES = ("ihc.out_of_focus", "ihc.mostly_background", "ihc.saturated", "ihc.segmentation_failed")
# fluorescence QC
FL_SATURATED_SIGNAL_PCT = 1.0   # % of a channel's signal pixels at the camera maximum = saturated channel
FL_LOW_SBR = 3.0                # 99th percentile / background median below this = low signal-to-background
FL_ILLUM_INFO, FL_ILLUM_WARN = 20.0, 25.0   # % range of tile brightness of the nuclear stain
BLEED_RATIO = 0.05              # in a single-stained control, another channel carrying >5% of the dye's signal
BLEED_R = 0.5                   # ... and following it pixel by pixel (Pearson r above this)
BLEED_SUSPECT_R = 0.9           # without controls: neighbouring channels this correlated are suspicious
COLOC_SATURATED_WARN_PCT = 5.0
NOISE_SD_FLOOR = 3.0            # colocalization thresholds never below this many background noise SDs
BG_METHODS = ("percentile", "rolling_ball", "none")
FLATFIELD_MODES = ("auto", "on", "off")
BF_ILLUM_INFO = 15.0            # brightfield: % range of glass brightness across the field
TRANSLOC_BG = ("none", "percentile")
TRANSLOC_CYTO = ("ring", "cell")
ZPRIME_GOOD, ZPRIME_MARGINAL = 0.5, 0.0
POS_OBJECTS = ("auto", "nuclei", "marker")   # positive_cells: what is called (ihc_marker.py for 'marker')
POS_ONE_TO_ONE = 0.7        # 'auto' keeps the per-nucleus call when this share of stained cells holds one nucleus


class IhcError(ValueError):
    """A request the IHC module cannot carry out; the message says what to do instead."""


def _r(x, nd=3):
    if x is None:
        return None
    x = float(x)
    return round(x, nd) if np.isfinite(x) else None


def _quant(v, nd=3):
    v = np.asarray(v, dtype=float)
    v = v[np.isfinite(v)]
    if not len(v):
        return {}
    q = np.quantile(v, [0.01, 0.1, 0.5, 0.9, 0.99])
    return dict(zip(["p1", "p10", "p50", "p90", "p99"], [_r(x, nd) for x in q]))


def _border_note(excluded):
    """One sentence: how the nuclei compare with CellProfiler's usual pipeline (it discards objects touching the
    image border)."""
    if excluded:
        return ("Comparable with CellProfiler's usual pipeline on this point: nuclei touching the image edge were "
                "dropped (exclude_border=True), as its default 'discard objects touching the border' does.")
    return ("Nuclei touching the image edge are kept (exclude_border=False): counts include cut nuclei. CellProfiler's "
            "usual pipeline discards them; use exclude_border=True to compare per-cell sizes, intensities or ratios "
            "with it.")


def _transloc_note(border_excluded, cytoplasm, cell_channel=None):
    """One sentence: which options make the translocation ratio comparable with CellProfiler's usual pipeline."""
    b = "dropped" if border_excluded else "kept (CellProfiler drops them: exclude_border=True in ihc_segment)"
    if cytoplasm == "cell":
        c = ("the whole propagated cell minus the nucleus, as CellProfiler's Cytoplasm = Cells - Nuclei"
             + ("" if cell_channel else ", but outlined from the other channels' mean, not a cell stain"))
    else:
        c = ("a ring around each nucleus (CellProfiler's ring = nuclei expanded by N px minus the nuclei); a pipeline "
             "with Cytoplasm = Cells - Nuclei matches cytoplasm='cell' instead, which gives other ratios")
    return f"For comparison with CellProfiler: nuclei touching the image edge were {b}; the cytoplasm is {c}."


def _otsu(v):
    from skimage.filters import threshold_otsu
    v = np.asarray(v, dtype=float)
    v = v[np.isfinite(v)]
    if len(v) < 2 or np.ptp(v) == 0:
        return float(v[0]) if len(v) else float("nan")
    return float(threshold_otsu(v))


def _valley(v):
    """Deepest density valley between two peaks (None if unimodal)."""
    from .density import _peaks, kde_curve
    v = np.asarray(v, dtype=float)
    v = v[np.isfinite(v)]
    res = kde_curve(v)
    if res is None or len(res[0]) == 1:
        return None
    g, d, *_ = res
    pk = _peaks(g, d, v)
    best = None
    for a, b in zip(pk[:-1], pk[1:]):
        i = a + int(np.argmin(d[a:b + 1]))
        depth = d[i] / min(d[a], d[b])
        if best is None or depth < best[1]:
            best = (float(g[i]), float(depth))
    return best


def _split_quality(v, t):
    """Ashman's D between the two classes (>2: clean bimodal split) and % of values near t."""
    v = np.asarray(v, dtype=float)
    v = v[np.isfinite(v)]
    lo, hi = v[v <= t], v[v > t]
    out = {"pct_within_20pct_of_threshold": _r(100 * np.mean(np.abs(v - t) <= 0.2 * abs(t)), 1) if len(v) else None}
    if len(lo) >= 3 and len(hi) >= 3:
        s = np.sqrt(lo.var() + hi.var()) or 1e-12
        out["ashman_d"] = _r(np.sqrt(2) * abs(hi.mean() - lo.mean()) / s, 2)
    else:
        out["ashman_d"] = None
    return out


def _sample_from_name(name):
    s = SAMPLE_SUFFIX_RE.sub("", name)
    return s or name


def _stain_matrix(spec):
    """Return (names, 3x3 matrix with unit rows) from a preset name, a list of 3 RGB OD vectors,
    or {name: vector}."""
    if spec is None or isinstance(spec, str):
        key = (spec or "hed").lower()
        if key not in STAIN_PRESETS:
            raise IhcError(f"unknown stain matrix {spec!r}; presets are {list(STAIN_PRESETS)} or give "
                           "three RGB optical-density vectors as {name: [r, g, b]}")
        names, vecs = STAIN_PRESETS[key]
        vecs = [list(v) if v is not None else None for v in vecs]
    elif isinstance(spec, dict):
        names, vecs = [str(k).lower() for k in spec], [list(map(float, v)) for v in spec.values()]
    else:
        vecs = [list(map(float, v)) for v in spec]
        names = ["stain1", "stain2", "stain3"][:len(vecs)]
    if len(vecs) == 2:
        names, vecs = names + ["residual"], vecs + [None]
    if len(vecs) != 3:
        raise IhcError("a stain matrix needs 2 or 3 RGB vectors")
    m = np.zeros((3, 3))
    for i, v in enumerate(vecs):
        if v is not None:
            m[i] = np.asarray(v, float) / (np.linalg.norm(v) or 1)
    for i, v in enumerate(vecs):
        if v is None:
            j, k = [x for x in range(3) if x != i]
            c = np.cross(m[j], m[k])
            m[i] = c / (np.linalg.norm(c) or 1)
    if abs(np.linalg.det(m)) < 1e-6:
        raise IhcError("the stain vectors are linearly dependent; give three different colours")
    return [ALIASES.get(n, n) for n in names], m


# ------------------------------------------------------------------ reading
def _read_pixel_size(tif):
    """(um per pixel, source) from TIFF metadata, or (None, reason)."""
    page = tif.pages[0]
    desc = page.tags.get("ImageDescription")
    desc = str(desc.value) if desc is not None else ""
    m = re.search(r"PhysicalSizeX=\"([\d.eE+-]+)\"", tif.ome_metadata or "") if tif.is_ome else None
    if m:
        unit = re.search(r"PhysicalSizeXUnit=\"([^\"]+)\"", tif.ome_metadata or "")
        f = {"nm": 1e-3, "mm": 1e3, "cm": 1e4}.get(unit.group(1) if unit else "µm", 1.0)
        return float(m.group(1)) * f, "OME metadata"
    m = re.search(r"\bMPP\s*=\s*([\d.]+)", desc)
    if m:
        return float(m.group(1)), "Aperio MPP"
    xr = page.tags.get("XResolution")
    unit = page.tags.get("ResolutionUnit")
    if xr is None:
        return None, "no resolution tag"
    num, den = xr.value if isinstance(xr.value, tuple) else (xr.value, 1)
    ppu = num / den if den else 0
    if ppu <= 0:
        return None, "zero resolution"
    u = int(unit.value) if unit is not None else 2
    ij = tif.imagej_metadata or {}
    ij_unit = str(ij.get("unit", "")).lower().replace("\\u00b5", "u")
    if ij_unit in ("micron", "um", "µm", "microns", "micrometer"):
        return 1.0 / ppu, "ImageJ metadata"
    if u == 3:
        return 1e4 / ppu, "TIFF resolution (cm)"
    if u == 2:
        if ppu in (72, 96, 150, 200, 300, 600) or ppu < 1000:
            return None, f"TIFF resolution {ppu:g} dpi looks like a screen/print default, not a scan"
        return 25400.0 / ppu, "TIFF resolution (inch)"
    return None, "resolution has no unit"


def _codec_missing(e):
    """tifffile's error for a compressed TIFF (LZW, Deflate, JPEG, ...) it cannot decode without imagecodecs."""
    return "imagecodecs" in str(e)


def codec_hint(unreadable):
    """' Compressed TIFFs ...' when a file failed for lack of a TIFF codec, else ''."""
    if any("imagecodecs" in str(u.get("error", "")) for u in unreadable):
        return (" Some are compressed TIFFs (LZW/Deflate/JPEG) that could not be decoded: install imagecodecs "
                "(the 'ihc' extra) or save the images uncompressed.")
    return ""


def tiff_asarray(tif, path, series=0, key=None):
    """tif.series[series] (or pages `key`) as an array. A compressed TIFF that tifffile cannot decode because
    imagecodecs is missing is decoded with Pillow (LZW, Deflate, PackBits; 8/16-bit grey, 8-bit RGB) instead;
    if that fails too, an IhcError says why and how to fix it."""
    try:
        if key is None:
            return tif.series[series].asarray()
        return tif.asarray(key=key) if series is None else tif.asarray(key=key, series=series)
    except Exception as e:  # only the missing-codec case is handled; anything else is re-raised
        if not _codec_missing(e):
            raise
        first = e
    path = Path(path)
    comp = getattr(getattr(tif.pages[0], "compression", None), "name", "compressed")
    s = tif.series[series or 0]
    try:
        from PIL import Image, ImageSequence
        with Image.open(path) as im:
            frames = [np.asarray(f) for f in ImageSequence.Iterator(im)]
        if key is not None:
            idx = [key] if np.isscalar(key) else list(key)
            arr = np.stack([frames[int(i)] for i in idx])     # series 0 of a plain or ImageJ TIFF: page order
            return arr[0] if np.isscalar(key) else arr
        arr = np.stack(frames) if len(frames) > 1 else frames[0]
        if arr.size != int(np.prod(s.shape)):
            raise ValueError(f"Pillow read {arr.shape}, the file says {tuple(s.shape)}")
        return arr.reshape(s.shape).astype(s.dtype, copy=False)
    except Exception as e2:  # noqa: BLE001
        raise IhcError(f"{comp} TIFF not decodable: install imagecodecs (the 'ihc' extra) or save the images "
                       f"uncompressed. tifffile: {first}; Pillow fallback: {type(e2).__name__}: {e2}") from None


def read_image(path):
    """Return (array, pixel size um or None, pixel-size source)."""
    m = read_image_meta(path)
    return m["arr"], m["pixel_size_um"], m["ps_source"]


def read_image_meta(path):
    """Read one image file: {arr, pixel_size_um, ps_source, channel_names, significant_bits}.
    Multichannel TIFFs whose axes name a channel axis (OME 'CYX', ImageJ 'CZYX', ...) come back
    channels-last with singleton axes dropped; channel names come from OME <Channel Name=...> or
    ImageJ Labels when the file has them."""
    path = Path(path)
    out = {"channel_names": None, "significant_bits": None}
    if path.suffix.lower() in (".tif", ".tiff"):
        try:
            import tifffile
        except ImportError:
            tifffile = None
        if tifffile is not None:
            with tifffile.TiffFile(path) as tif:
                arr = tiff_asarray(tif, path)
                ps, src = _read_pixel_size(tif)
                axes = tif.series[0].axes if tif.series else ""
                names = fl.ome_channel_names(tif.ome_metadata) if tif.is_ome else None
                if names is None and tif.imagej_metadata:
                    labels = tif.imagej_metadata.get("Labels")
                    names = list(labels) if isinstance(labels, (list, tuple)) else None
                out["significant_bits"] = fl.ome_significant_bits(tif.ome_metadata) if tif.is_ome else None
            if len(axes) == arr.ndim and "C" in axes:
                # drop singleton axes other than Y/X/C, then put C last
                keep = [i for i, a in enumerate(axes) if a in "YXCS" or arr.shape[i] > 1]
                arr = arr.reshape([arr.shape[i] for i in keep])
                ax = "".join(axes[i] for i in keep)
                arr = np.moveaxis(arr, ax.index("C"), -1)
                if names and len(names) != arr.shape[-1]:
                    names = None
            elif names and not (arr.ndim == 3 and len(names) in (arr.shape[0], arr.shape[-1])):
                names = None
            out.update(arr=arr, pixel_size_um=ps, ps_source=src, channel_names=names)
            return out
    from skimage.io import imread
    out.update(arr=imread(path), pixel_size_um=None, ps_source=f"{path.suffix.lower()} files carry no pixel size")
    return out


def _stem(p):
    """File stem without '.ome' (img.ome.tif -> img)."""
    st = Path(p).stem
    return st[:-4] if st.lower().endswith(".ome") else st


class IhcImage:
    def __init__(self, name, path, arr, pixel_size_um, ps_source, modality="auto", channel_names=None,
                 bit_depth=None):
        self.name, self.path = name, Path(path)
        self.paths = [self.path]                    # one file per channel: all of them
        arr = np.asarray(arr)
        if arr.ndim == 4 and arr.shape[0] == 1:
            arr = arr[0]
        if arr.ndim == 3 and arr.shape[0] <= 8 and arr.shape[0] < arr.shape[-1] and arr.shape[-1] > 8:
            arr = np.moveaxis(arr, 0, -1)          # channels first (ImageJ/OME) -> last
        if arr.ndim not in (2, 3):
            raise IhcError(f"{path.name}: cannot read a {arr.ndim}-D image (shape {arr.shape}); give 2-D "
                           "images (one plane, or one z/time point)")
        self.dtype = str(arr.dtype)
        self.vmax = float(np.iinfo(arr.dtype).max) if np.issubdtype(arr.dtype, np.integer) else \
            max(1.0, float(np.nanmax(arr)))
        self.bit_depth, self.bit_depth_source = None, ""
        if bit_depth and np.issubdtype(arr.dtype, np.integer):
            self.vmax = float(2 ** int(bit_depth) - 1)
            self.bit_depth, self.bit_depth_source = int(bit_depth), "given"
        if arr.ndim == 3 and arr.shape[-1] == 4 and modality != "fluorescence" and \
                (modality == "brightfield" or np.all(arr[..., 3] == arr[..., 3].flat[0])):
            arr = arr[..., :3]                      # drop alpha (a constant 4th plane, not a 4th dye)
        self.arr = arr
        self.sha = hashlib.sha256(np.ascontiguousarray(arr).tobytes() + str(arr.shape).encode()).hexdigest()
        n_ch = 1 if arr.ndim == 2 else arr.shape[-1]
        bright = float(np.median(arr)) / self.vmax
        if modality == "auto":
            modality = "brightfield" if bright > 0.45 and n_ch in (1, 3) else "fluorescence"
        if modality == "brightfield" and n_ch == 1:
            modality = "grayscale"
        if modality == "brightfield" and n_ch != 3:
            raise IhcError(f"{path.name}: brightfield needs RGB, this image has {n_ch} channels")
        self.modality = modality
        if modality == "fluorescence":
            names = list(channel_names or [])[:n_ch]
            names += [f"c{i}" for i in range(len(names), n_ch)]
            self.channels = [str(c).lower() for c in names]
        elif modality == "grayscale":
            self.channels = ["od"]
        else:
            self.channels = ["r", "g", "b"]
        self.pixel_size_um, self.ps_source = pixel_size_um, ps_source
        self.sample = name
        self._planes = {}
        self.background = None
        self.background_source = ""
        # fluorescence: per-channel background subtracted from the planes ({channel: scalar or 2-D map})
        self.fl_bg = None
        self.fl_bg_desc = ""
        self.control_channel = None                 # single-stained control: the one channel stained
        self.file_channels = None                   # channel names the file itself carried
        # illumination (flat-field) correction, ihc_flatfield.py: {channel index: 2-D field with mean 1} and the
        # dark field (camera offset, fraction of the camera range) per channel index; None = not corrected
        self.flat = None
        self.dark = {}

    def set_vmax(self, bits, source):
        self.vmax = float(2 ** int(bits) - 1)
        self.bit_depth, self.bit_depth_source = int(bits), source
        self._planes = {}

    def saturated(self, ch_index):
        """Pixels at the top of the camera range in one channel (raw values)."""
        a = self.arr if self.arr.ndim == 3 else self.arr[..., None]
        return a[..., ch_index] >= self.vmax

    @property
    def shape(self):
        return self.arr.shape[:2]

    def gray(self):
        a = self.arr.astype(np.float32) / self.vmax
        return a if a.ndim == 2 else a.mean(axis=-1)


# ------------------------------------------------------------------ session
class IhcSession:
    def __init__(self, store: ArtifactStore):
        self.store = store
        self.images: "OrderedDict[str, IhcImage]" = OrderedDict()
        self.stain_names, self.stain_m = _stain_matrix("hed")
        self.stain_spec = "hed"
        self.background_spec = "auto"
        self.tissue_od = TISSUE_OD
        self.qc_results: dict[str, dict] = {}
        self.seg: dict[str, dict] = {}            # image -> {labels, objects df, summary}
        self.pos: "OrderedDict[str, dict]" = OrderedDict()    # population -> {params, images: {img: res}}
        self.area: "OrderedDict[str, dict]" = OrderedDict()   # key -> {params, images: {img: res}}
        self.summary = None
        self.findings: list[Finding] = []
        self.ops: list[dict] = []
        self.figures = True
        # fluorescence (IF) results
        self.cells: dict[str, dict] = {}          # image -> {df, nuc, cell labels, ring_px, background}
        self.combos: "OrderedDict[str, dict]" = OrderedDict()  # marker set -> {params, images: {img: res}}
        self.coloc: "OrderedDict[str, dict]" = OrderedDict()   # 'a_b' -> {params, images: {img: res}}
        # illumination correction: 'auto' applies a flat field before segmentation when uneven illumination is
        # found and a batch has >= ff.MIN_IMAGES images per channel; 'on' always (>= 3 images); 'off' never
        self.flatfield_mode = "auto"
        self.flatfield_decided = False
        self.flatfield_res: dict = {}             # batch -> what was estimated / why not
        self.transloc: "OrderedDict[str, dict]" = OrderedDict()  # channel -> {params, images: {img: res}}
        self.zprimes: "OrderedDict[str, dict]" = OrderedDict()   # readout -> result
        # objects counted in any channel (ihc_count_objects) and per-object measurements (ihc_measure_objects)
        self.objects: "OrderedDict[str, dict]" = OrderedDict()   # name -> {params, images, labels, tables}
        self.measured: "OrderedDict[str, dict]" = OrderedDict()  # nuclei|cells|<name> -> {params, images}

    # ------------------------------------------------------------ helpers
    def _record(self, op, **kw):
        self.ops.append({"op": op, **kw})

    def _add(self, f: Finding):
        key = (f.code, tuple(sorted(map(str, f.samples))))
        self.findings = [g for g in self.findings if (g.code, tuple(sorted(map(str, g.samples)))) != key]
        self.findings.append(f)
        return f

    def _images(self, images):
        if not images:
            return list(self.images)
        out = []
        for n in images:
            key = clean_id_part(Path(str(n)).stem) if str(n) not in self.images else str(n)
            if key not in self.images:
                raise IhcError(f"unknown image {n!r}; images are {list(self.images)}")
            out.append(key)
        return out

    def _need(self):
        if not self.images:
            raise IhcError("no images loaded; call ihc_load first")

    def plane_names(self, img: IhcImage):
        if img.modality == "brightfield":
            return list(self.stain_names) + ["od"]
        return list(img.channels) + (["sum"] if img.modality == "fluorescence" and len(img.channels) > 1 else [])

    def _resolve_channel(self, img: IhcImage, channel):
        key = str(channel).strip().lower()
        key = ALIASES.get(key, key)
        names = self.plane_names(img)
        if key in names:
            return key
        hits = [n for n in names if key in n or n in key]
        if len(hits) == 1:
            return hits[0]
        if img.modality == "grayscale" and key in ("hematoxylin", "dab", "eosin"):
            raise IhcError(f"{img.name} is a grayscale image, so stains cannot be separated; the only "
                           "plane is 'od' (optical density of everything)")
        raise IhcError(f"{img.name}: no channel {channel!r}; channels are {names}")

    def _bright_estimate(self, img: IhcImage):
        """(glass estimate per channel, has_glass) for one brightfield image: the median raw value of the
        brightest 0.5% of the lightly smoothed image (smoothing first keeps camera noise from biasing the
        estimate upwards, by ~6-8 grey levels on SEA-AD scans), and whether a flat region near that level
        covers >= GLASS_FLAT_FRAC of the field (glass; a tile lying wholly inside tissue has only scattered
        bright gaps, < 1.5%)."""
        key = ("_bright", img.flat is not None)
        cached = getattr(img, "_bright_cache", None)
        if cached is not None and cached[0] == key:
            return cached[1]
        a = self._arr(img)
        g = ndi.gaussian_filter(a.mean(axis=-1), 2)
        hi = g >= np.quantile(g, 0.995)
        est = np.median(a[hi], axis=0)
        levels = GLASS_FLAT_LEVELS * img.vmax / 255.0
        has_glass = bool((g >= est.mean() - levels).mean() >= GLASS_FLAT_FRAC)
        img._bright_cache = (key, (est, has_glass))
        return est, has_glass

    def _glass_reference(self):
        """Glass level of the batch, {camera maximum: per-channel median of the estimates of the brightfield images
        that hold glass} (empty when no image does). Used for images that lie wholly inside tissue, whose own
        brightest pixels are tissue (up to 0.035 OD darker than glass on dense SEA-AD tiles)."""
        ests = {}
        for im in self.images.values():
            if im.modality == "fluorescence":
                continue
            est, has_glass = self._bright_estimate(im)
            if has_glass and est.mean() >= 0.75 * im.vmax:
                ests.setdefault(im.vmax, []).append(est)
        return {v: np.median(np.asarray(e), axis=0) for v, e in ests.items()}

    def _background(self, img: IhcImage):
        if img.background is not None:
            return img.background
        a = self._arr(img)
        spec = self.background_spec
        if isinstance(spec, (list, tuple)):
            bg = np.asarray(spec, float)[: a.shape[-1]]
            src = "given"
        elif spec == "max":
            bg, src = np.full(a.shape[-1], img.vmax), "dtype maximum"
        else:
            bg, has_glass = self._bright_estimate(img)
            ref = self._glass_reference().get(img.vmax) if not has_glass else None
            if bg.mean() < 0.75 * img.vmax and ref is None:
                bg, src = np.full(a.shape[-1], img.vmax), "dtype maximum (no glass-bright pixels)"
            elif has_glass:
                src = "glass in the image (brightest flat region, smoothed)"
            elif ref is not None and len(ref) == len(bg) and ref.mean() >= bg.mean():
                bg, src = np.asarray(ref, float), ("glass of the batch (median over the images that show glass): "
                                                   "this image lies wholly inside tissue")
            else:
                src = "brightest 0.5% of pixels (no glass in this image or the batch)"
        img.background = np.clip(bg, 1, None)
        img.background_source = src
        return img.background

    def _arr(self, img: IhcImage):
        """The image as float32 (H, W, C) in raw units, flat-field corrected when a flat field is set."""
        a = img.arr.astype(np.float32)
        a = a[..., None] if a.ndim == 2 else a
        if img.flat:
            a = a.copy()
            for i, f in img.flat.items():
                d = img.dark.get(i, 0.0) * img.vmax
                a[..., i] = ff.apply(a[..., i], f, d)
        return a

    def plane(self, img: IhcImage, name):
        if name in img._planes:
            return img._planes[name]
        if img.modality == "fluorescence":
            a = self._arr(img) / img.vmax
            for i, c in enumerate(img.channels):
                p = a[..., i]
                if img.fl_bg is not None and c in img.fl_bg:
                    # background-subtracted, clipped at zero (ihc_cell_intensities / ihc_colocalization)
                    p = np.clip(p - img.fl_bg[c], 0, None)
                img._planes[c] = p
            img._planes["sum"] = np.mean([img._planes[c] for c in img.channels], axis=0)
        else:
            bg = self._background(img)
            a = self._arr(img)
            od = -np.log10(np.clip(a, 1, None) / bg.astype(np.float32))
            od = np.clip(od, 0, None)
            img._planes["od"] = od.mean(axis=-1)
            if img.modality == "brightfield":
                st = od.reshape(-1, 3) @ np.linalg.inv(self.stain_m).astype(np.float32)
                st = np.clip(st, 0, None).reshape(od.shape)
                for i, n in enumerate(self.stain_names):
                    img._planes[n] = st[..., i]
        return img._planes[name]

    def tissue(self, img: IhcImage):
        if "_tissue" in img._planes:
            return img._planes["_tissue"]
        if img.modality == "fluorescence":
            s = ndi.gaussian_filter(self.plane(img, "sum"), 4)
            t = _otsu(s)
            m = s > 0.5 * t
        else:
            sod = ndi.gaussian_filter(self.plane(img, "od"), 2)
            m = sod > self.tissue_od
            if img.modality == "brightfield" and self.tissue_od > PALE_TISSUE_OD:
                m |= (sod > PALE_TISSUE_OD) & ((self._od_chroma(img) > PALE_CHROMA_OD) |
                                               (self._texture(img) > PALE_TEXTURE))
        min_px = max(16, int(0.002 * m.size))
        m = _drop_small(m, min_px)
        m = ~_drop_small(~m, min_px)          # fill small holes (nuclei-free gaps stay tissue)
        img._planes["_tissue"] = m
        return m

    def _od_chroma(self, img: IhcImage):
        """Colour of each (smoothed) pixel in OD space: the spread of its R, G, B optical densities. Glass is
        neutral (< 0.005 even where vignetting dims it); a stain tints even pale tissue."""
        bg = self._background(img).astype(np.float32)
        od = np.clip(-np.log10(np.clip(self._arr(img), 1, None) / bg), 0, None)
        sm = np.stack([ndi.gaussian_filter(od[..., i], 2) for i in range(od.shape[-1])], -1)
        return sm.max(-1) - sm.min(-1)

    def _texture(self, img: IhcImage):
        """Local texture: SD (8-bit grey levels) of the lightly smoothed grey image in a ~4 px neighbourhood.
        Glass is flat (< 1 level on SEA-AD scans, ~0.7 for camera noise of 4 levels); tissue, even pale and
        neutral, has structure (> 3 levels)."""
        g = ndi.gaussian_filter(self._arr(img).mean(axis=-1) * (255.0 / img.vmax), 1.0)
        return np.sqrt(np.clip(ndi.gaussian_filter(g * g, 4) - ndi.gaussian_filter(g, 4) ** 2, 0, None))

    def _seg_region(self, img: IhcImage):
        """Where nuclei are looked for. Brightfield: the tissue mask. Fluorescence: the whole field, because
        the tissue mask comes from the mean of all channels and drops nuclei of marker-negative cells."""
        if img.modality == "fluorescence":
            return np.ones(img.shape, bool)
        return self.tissue(img)

    def _px_area_mm2(self, img):
        return None if not img.pixel_size_um else img.pixel_size_um ** 2 / 1e6

    # ------------------------------------------------------------------ io
    def load(self, paths, pixel_size_um=None, sample_map=None, modality="auto", channel_names=None,
             stain_matrix=None, background=None, bit_depth=None, channel_pattern=None,
             single_stain_controls=None, sheet_text=None, flatfield="auto"):
        flatfield = str(flatfield if flatfield is not None else "auto").lower()
        flatfield = {"true": "on", "false": "off", "yes": "on", "no": "off"}.get(flatfield, flatfield)
        if flatfield not in FLATFIELD_MODES:
            raise IhcError(f"flatfield is one of {FLATFIELD_MODES}")
        self.flatfield_mode = flatfield
        self.flatfield_decided = False
        channel_names = _maybe_json(channel_names)
        if isinstance(channel_names, str):          # "DAPI, GFP, RFP" (a pinned setting is text)
            channel_names = [c.strip() for c in channel_names.split(",") if c.strip()]
        if bit_depth is not None and int(bit_depth) not in (8, 10, 12, 14, 16):
            raise IhcError("bit_depth is 8, 10, 12, 14 or 16 (the camera's, e.g. 12 for a 12-bit camera "
                           "saving 16-bit files)")
        if stain_matrix is not None:
            self.stain_names, self.stain_m = _stain_matrix(stain_matrix)
            self.stain_spec = stain_matrix
        if background is not None:
            if isinstance(background, str) and background not in ("auto", "max"):
                raise IhcError("background is 'auto', 'max' or [r, g, b] glass intensities")
            self.background_spec = background
        sample_map = {str(k): str(v) for k, v in (sample_map or {}).items()}
        entries, unreadable = self._read_entries(paths, modality, channel_names, channel_pattern)
        mismatch = {}
        for e in entries:
            p, stem = e["path"], e["stem"]
            name = clean_id_part(stem)
            if name in self.images:
                name = clean_id_part(p.name)
            ps, src = e["pixel_size_um"], e["ps_source"]
            meta_ps = ps
            arg_ps = pixel_size_um.get(p.name, pixel_size_um.get(stem)) if isinstance(pixel_size_um, dict) \
                else pixel_size_um
            if arg_ps:
                if meta_ps and abs(meta_ps - float(arg_ps)) / meta_ps > 0.1:
                    self._add(Finding("ihc.pixel_size_conflict", "warn",
                                      f"{name}: the file says {meta_ps:.4g} um/px but {float(arg_ps):g} um/px "
                                      "was given; the given value is used. Check the scan magnification.",
                                      [name], {"metadata_um": meta_ps, "given_um": float(arg_ps)}))
                ps, src = float(arg_ps), "argument"
            # channel names: the tool argument wins over the file's own names (OME, ImageJ labels,
            # per-channel file names), but a disagreement is reported
            fnames = e.get("channel_names")
            names = list(channel_names) if channel_names else fnames
            if channel_names and fnames and not all(fl.is_generic(x) for x in fnames) and \
                    [fl.norm_channel(x) for x in fnames] != [fl.norm_channel(x) for x in channel_names][:len(fnames)]:
                mismatch[name] = {"file": list(fnames), "given": list(channel_names)}
            try:
                img = IhcImage(name, p, e["arr"], ps, src, e.get("modality") or modality, names, bit_depth)
            except IhcError as err:
                unreadable.append({"file": p.name, "error": str(err)})
                continue
            img.paths = e["paths"]
            img.file_channels = fnames
            img.significant_bits = e.get("significant_bits")
            img.sample = sample_map.get(p.name, sample_map.get(stem, sample_map.get(name)))
            img.sample_source = "sample_map" if img.sample else "file name"
            if not img.sample:
                img.sample = clean_id_part(_sample_from_name(stem))
            img.sample = clean_id_part(img.sample)
            self.images[name] = img
        if not self.images:
            raise IhcError(f"no image could be read: {unreadable}")
        if unreadable:
            self._add(Finding("ihc.unreadable_file", "warn",
                              f"{len(unreadable)} file(s) could not be read as images and are left out: "
                              f"{[u['file'] for u in unreadable]}.{codec_hint(unreadable)}",
                              [u["file"] for u in unreadable],
                              {"errors": unreadable}))
        if mismatch:
            ex = next(iter(mismatch.values()))
            self._add(Finding("ihc.channel_name_mismatch", "warn",
                              f"the channel names given ({ex['given']}) differ from the names stored in "
                              f"{len(mismatch)} file(s) (e.g. {ex['file']}); the given names are used, in the given "
                              "order. Check the acquisition order: a swapped name puts every marker call on the "
                              "wrong channel.", list(mismatch), {"names": mismatch}))
        self._fluor_load_setup(bit_depth, single_stain_controls)
        self._record("load", files=[Path(p).name for p in paths], pixel_size_um=pixel_size_um,
                     sample_map=sample_map or None, modality=modality, channel_names=channel_names,
                     stain_matrix=stain_matrix, background=background, bit_depth=bit_depth,
                     channel_pattern=channel_pattern, single_stain_controls=single_stain_controls,
                     flatfield=flatfield)
        self._load_checks()
        if sheet_text:
            self._sheet_channel_check(sheet_text)
        for img in self.images.values():
            if img.pixel_size_um:
                self.store.number(f"ihc/{img.name}/pixel_size_um", img.pixel_size_um, "um",
                                  f"pixel size of {img.name} ({img.ps_source})", {"tool": "ihc_load"})
        return self.describe()

    def _read_entries(self, paths, modality, channel_names, channel_pattern):
        """Read the files; single-plane files named <image>_<channel> (img01_DAPI.tif, img01_GFP.tif, or
        a given regex with groups 'image' and 'channel') are stacked into one multichannel image."""
        raw, unreadable = [], []
        for p in sorted(map(Path, paths)):
            try:
                raw.append((p, read_image_meta(p)))
            except Exception as e:  # unreadable or corrupt file: report, keep going
                unreadable.append({"file": p.name, "error": f"{type(e).__name__}: {e}"[:200]})
        groups, entries = OrderedDict(), []
        for p, m in raw:
            sp = None
            if modality != "brightfield" and np.asarray(m["arr"]).ndim == 2:
                sp = fl.split_channel_stem(_stem(p), channel_names or (), channel_pattern)
            if sp:
                groups.setdefault(sp[0], []).append((sp[1], p, m))
            else:
                entries.append({"stem": _stem(p), "path": p, "paths": [p], **m})
        for prefix, items in groups.items():
            toks = [t for t, _, _ in items]
            if len(items) < 2 or len({fl.norm_channel(t) for t in toks}) < len(items):
                # a lone file, or the same channel twice: not a per-channel set
                entries += [{"stem": _stem(p), "path": p, "paths": [p], **m} for _, p, m in items]
                continue
            if len({m["arr"].shape for _, _, m in items}) > 1 or len({m["arr"].dtype for _, _, m in items}) > 1:
                unreadable += [{"file": p.name, "error": f"channel files of {prefix} differ in size or bit depth"}
                               for _, p, _ in items]
                continue
            order = fl.order_channels(toks, channel_names)
            by = {t: (p, m) for t, p, m in items}
            p0, m0 = by[order[0]]
            entries.append({"stem": prefix, "path": p0, "paths": [by[t][0] for t in order],
                            "arr": np.stack([by[t][1]["arr"] for t in order], -1),
                            "pixel_size_um": m0["pixel_size_um"], "ps_source": m0["ps_source"],
                            "channel_names": order, "significant_bits": m0.get("significant_bits"),
                            "modality": "fluorescence" if modality == "auto" else modality})
        entries.sort(key=lambda e: str(e["path"]))
        return entries, unreadable

    def _fluor_load_setup(self, bit_depth, single_stain_controls):
        """Bit depth of 16-bit containers, and single-stained controls, for the fluorescence images."""
        fluo = [i for i in self.images.values() if i.modality == "fluorescence"]
        if not fluo:
            return
        if not bit_depth:
            # one bit depth for the whole batch: inferring it per image would scale images differently
            for img in fluo:
                if getattr(img, "significant_bits", None) and np.dtype(img.dtype) == np.uint16:
                    img.set_vmax(img.significant_bits, "OME SignificantBits")
            rest = [i for i in fluo if i.bit_depth is None and np.dtype(i.dtype) == np.uint16]
            if rest:
                mx = max(int(i.arr.max()) for i in rest)
                b = fl.infer_bit_depth(mx, np.uint16)
                for img in rest:
                    if b < 16:
                        img.set_vmax(b, f"inferred: the largest value in the 16-bit files ({mx}) fits {b} bits")
                    else:
                        img.bit_depth, img.bit_depth_source = 16, "file dtype"
            for img in fluo:
                if img.bit_depth is None and np.issubdtype(np.dtype(img.dtype), np.integer):
                    img.bit_depth, img.bit_depth_source = np.iinfo(np.dtype(img.dtype)).bits, "file dtype"
        ctrl = {str(k): str(v) for k, v in (single_stain_controls or {}).items()}
        for img in fluo:
            want = next((ctrl[k] for k in (img.name, img.path.name, _stem(img.path), img.sample) if k in ctrl), None)
            img.control_channel = self._resolve_channel(img, want) if want else _guess_control(img)
        found = {i.name: i.control_channel for i in fluo if i.control_channel}
        if found:
            self._add(Finding("ihc.single_stain_controls", "info",
                              f"single-stained controls: {found}. ihc_qc uses them to measure bleed-through into "
                              "the other channels; they are controls, not samples, so exclude them from the "
                              "reported results.", list(found), {"controls": found}))

    def _sheet_channel_check(self, sheet_text):
        """Channel names that do not match the dyes/markers the experiment sheet names."""
        low = sheet_text.lower()
        words = {fl.norm_channel(w) for w in re.findall(r"[a-z][a-z0-9\-]*", low)}
        words |= {"af" + m for m in re.findall(r"alexa\s*(?:fluor\s*)?(\d{3})", low)}   # Alexa Fluor 488 -> af488
        sheet_dyes = {w for w in words if w in fl.EMISSION_NM or w in fl.NUCLEAR}
        bad, generic = {}, []
        for img in self.images.values():
            if img.modality != "fluorescence":
                continue
            if all(fl.is_generic(c) for c in img.channels):
                generic.append(img.name)
                continue
            missing = [c for c in img.channels if fl.norm_channel(c) not in words and not fl.is_generic(c)]
            # only when the sheet names a dye the image lacks: a marker name (NeuN) the sheet never
            # mentions is not by itself a mismatch
            if missing and sheet_dyes - {fl.norm_channel(c) for c in img.channels}:
                bad[img.name] = missing
        if bad:
            ex = next(iter(bad.values()))
            self._add(Finding("ihc.channel_not_in_sheet", "warn",
                              f"channel(s) {ex} of {len(bad)} image(s) are not named in the experiment sheet, which "
                              f"names {sorted(sheet_dyes)}. The channel names or their order may be wrong: give "
                              "channel_names to ihc_load in acquisition order, or explain the difference.",
                              list(bad), {"not_in_sheet": bad, "sheet_names": sorted(sheet_dyes)}))
        if generic and sheet_dyes:
            self._add(Finding("ihc.channel_names_generic", "info",
                              f"{len(generic)} fluorescence image(s) carry no channel names (c0, c1, ...); the sheet "
                              f"names {sorted(sheet_dyes)}. Give channel_names to ihc_load in acquisition order.",
                              generic, {"sheet_names": sorted(sheet_dyes)}))

    def _load_checks(self):
        by_sha: dict[str, list[str]] = {}
        for img in self.images.values():
            by_sha.setdefault(img.sha, []).append(img.name)
        for names in by_sha.values():
            if len(names) > 1:
                self._add(Finding("ihc.duplicate_image", "block",
                                  f"{', '.join(names)} have identical pixels: one image saved under "
                                  f"{len(names)} names, so they cannot count as separate fields or samples. "
                                  "Keep at most one (exclude the others).", names, {"identical_pixels": True}))
        mods = {img.modality for img in self.images.values()}
        gray = [img.name for img in self.images.values() if img.modality == "grayscale"]
        if gray:
            self._add(Finding("ihc.grayscale_image", "warn",
                              f"{gray} are single-channel brightfield images: colour deconvolution is not "
                              "possible, so DAB cannot be told apart from hematoxylin. Only the total "
                              "optical density ('od') is available; get the RGB export.", gray, {}))
        if len(mods - {"grayscale"}) > 1:
            self._add(Finding("ihc.mixed_modality", "warn",
                              f"the images mix modalities {sorted(mods)}; thresholds are not comparable "
                              "between them.", list(self.images),
                              {"modality": {i.name: i.modality for i in self.images.values()}}))
        ps = {i.name: i.pixel_size_um for i in self.images.values() if i.pixel_size_um}
        if len(ps) >= 2 and max(ps.values()) / min(ps.values()) > MAG_RATIO_WARN:
            med = float(np.median(list(ps.values())))
            odd = [n for n, v in ps.items() if max(v / med, med / v) > 1.2]
            self._add(Finding("ihc.magnification_mismatch", "warn",
                              f"pixel sizes differ up to {max(ps.values()) / min(ps.values()):.1f}x between "
                              f"images ({ {n: round(v, 4) for n, v in ps.items()} } um/px): they were scanned "
                              "at different magnifications. Counts per image are not comparable; use densities "
                              "per mm^2 and give nucleus sizes in um.", odd or list(ps), {"pixel_size_um": ps}))
        nops = [i.name for i in self.images.values() if not i.pixel_size_um]
        if nops:
            self._add(Finding("ihc.no_pixel_size", "warn",
                              f"{len(nops)} image(s) have no pixel size in their metadata ({nops[:8]}"
                              f"{'...' if len(nops) > 8 else ''}), so tissue areas and densities per mm^2 "
                              "cannot be computed for them. Give pixel_size_um to ihc_load if the sheet "
                              "states it.", nops, {}))

    def describe(self):
        rows = []
        for img in self.images.values():
            rows.append({"image": img.name, "file": img.path.name, "sample": img.sample,
                         "size": list(img.shape), "dtype": img.dtype, "modality": img.modality,
                         "channels": self.plane_names(img), "pixel_size_um": _r(img.pixel_size_um, 4),
                         "pixel_size_source": img.ps_source})
            if img.modality == "fluorescence":
                rows[-1].update({"bit_depth": img.bit_depth, "bit_depth_source": img.bit_depth_source,
                                 "channel_source": "file" if img.file_channels and
                                 [str(c).lower() for c in img.file_channels] == img.channels else
                                 "unnamed (c0, c1, ...)" if all(fl.is_generic(c) for c in img.channels)
                                 else "argument",
                                 "nuclear_channel": _nuclear_channel(img)})
                if len(img.paths) > 1:
                    rows[-1]["files"] = [p.name for p in img.paths]
                if img.control_channel:
                    rows[-1]["single_stain_control_for"] = img.control_channel
        samples = OrderedDict()
        for img in self.images.values():
            samples.setdefault(img.sample, []).append(img.name)
        return {"images": rows, "samples": samples,
                "stains": self.stain_names if any(i.modality == "brightfield" for i in self.images.values())
                else None}

    # ------------------------------------------------------------ flat field
    def flatfield(self, apply="on", dark=None, sigma_frac=None, method="polynomial", images=None):
        """Retrospective illumination correction: one flat field per channel and batch (images of one size and
        channel set), estimated from all its images (ihc_flatfield.py) and divided out of every plane used for
        segmentation and measurement. apply: 'on', 'auto' (only when uneven illumination is found, the batch
        has >= 8 images per channel and the images share the pattern) or 'off' (remove a correction)."""
        self._need()
        apply = {"true": "on", "false": "off"}.get(str(apply).lower(), str(apply).lower())
        if apply not in FLATFIELD_MODES:
            raise IhcError(f"apply is one of {FLATFIELD_MODES}")
        if dark is not None and not (isinstance(dark, str) and dark.lower() == "auto"):
            try:
                dark = float(dark)
            except (TypeError, ValueError):
                raise IhcError("dark is a camera offset in raw counts (e.g. 100) or 'auto'") from None
        if method not in ("polynomial", "gaussian"):
            raise IhcError("method is 'polynomial' (default) or 'gaussian'")
        names = self._images(images)
        res = self._flatfield(names, apply, dark, sigma_frac, method=method)
        self._record("flatfield", apply=apply, dark=dark, sigma_frac=sigma_frac, method=method, images=images)
        return res

    def _batches(self, names):
        out = OrderedDict()
        for n in names:
            img = self.images[n]
            out.setdefault((img.modality, tuple(img.shape), tuple(img.channels)), []).append(n)
        return out

    def _flatfield(self, names, mode, dark, sigma_frac, automatic=False, method="polynomial"):
        self.flatfield_decided = True
        batches = self._batches(names)
        out = {"mode": mode, "automatic": automatic, "batches": []}
        for k, (key, ims) in enumerate(batches.items()):
            bid = "all" if len(batches) == 1 else f"batch{k + 1}"
            modality, shape, chans = key
            rec = {"batch": bid, "images": len(ims), "modality": modality, "applied": False}
            out["batches"].append(rec)
            if mode == "off":
                for n in ims:
                    if self.images[n].flat:
                        self._set_flat(self.images[n], None, {})
                        self._drop_results(n)
                rec["why"] = "flat-field correction is off"
                continue
            if modality == "grayscale":
                rec["why"] = "grayscale brightfield images: not corrected"
                continue
            ranges = {}
            for n in ims:
                v = (self.qc_results.get(n) or {}).get("illumination_range_pct")
                if v is None:
                    try:
                        v = self._illum_range(self.images[n])[0]
                    except Exception:  # noqa: BLE001 - a failed check means no evidence of unevenness
                        v = None
                ranges[n] = v
            lim = FL_ILLUM_INFO if modality == "fluorescence" else BF_ILLUM_INFO
            uneven = [n for n, v in ranges.items() if v is not None and v > lim]
            known = [v for v in ranges.values() if v is not None]
            rec["illumination_range_pct_before_median"] = _r(float(np.median(known)), 1) if known else None
            rec["uneven_images"] = len(uneven)
            need = ff.MIN_IMAGES if mode == "auto" else ff.MIN_IMAGES_FORCED
            if mode == "auto" and not uneven:
                rec["why"] = (f"no uneven illumination found (brightness range across the field <= {lim:g}% in every "
                              "image), so no flat field was applied")
                continue
            if len(ims) < need:
                rec["why"] = (f"only {len(ims)} image(s) per channel; a retrospective flat field needs >= {need} so the "
                              "cells average out")
                self._add(Finding("ihc.flatfield_too_few_images", "warn" if uneven else "info",
                                  f"{len(uneven)} image(s) show uneven illumination, but the batch has only {len(ims)} "
                                  f"image(s) per channel; a flat field estimated from the images themselves needs at "
                                  f"least {ff.MIN_IMAGES} (with fewer it still shows the cells). Not corrected: image a "
                                  "uniform fluorescent slide (or blank glass for brightfield) with the same settings as "
                                  "a flat-field reference, use the central region only, or report with a caveat.",
                                  uneven or ims, {"images_per_channel": len(ims), "needed": ff.MIN_IMAGES,
                                                  "illumination_range_pct": ranges}))
                continue
            flats, darks, infos = {}, {}, {}
            for i, ch in enumerate(chans):
                planes = [(self.images[n].arr if self.images[n].arr.ndim == 3 else self.images[n].arr[..., None])
                          [..., i].astype(np.float32) / self.images[n].vmax for n in ims]
                d = 0.0
                if isinstance(dark, str):
                    d = ff.auto_dark(planes)
                elif dark:
                    d = float(dark) / self.images[ims[0]].vmax
                f, info = ff.estimate(planes, d, float(sigma_frac) if sigma_frac else ff.SIGMA_FRAC, method)
                info["dark"] = _r(d, 5)
                flats[i], darks[i], infos[ch] = f, d, info
            top = max(v["range_pct"] for v in infos.values())
            rec["channels"] = infos
            if mode == "auto" and top < ff.SHARED_RANGE_PCT:
                rec["why"] = (f"the images do not share an illumination pattern (the batch flat field varies only "
                              f"{top:.0f}% across the field): the unevenness is image-specific (or biological), which "
                              "a retrospective flat field cannot correct")
                self._add(Finding("ihc.uneven_illumination_not_shared", "info",
                                  f"{len(uneven)} image(s) look unevenly lit, but the {len(ims)} images do not share the "
                                  f"pattern (batch flat field range {top:.0f}%), so no flat field was applied; the "
                                  "per-image findings stand.", uneven, {"flat_range_pct": top}))
                continue
            prev = {n: (self.images[n].flat, self.images[n].dark) for n in ims}
            for n in ims:
                self._set_flat(self.images[n], flats, darks)
            after = {}
            for n in ims:
                try:
                    after[n] = self._illum_range(self.images[n])[0]
                except Exception:  # noqa: BLE001
                    after[n] = None
            ka = [v for v in after.values() if v is not None]
            kb = rec["illumination_range_pct_before_median"]
            if ka and kb is not None and float(np.median(ka)) >= kb:
                # the images did not become more even: the estimate holds structure of the specimen (cell density,
                # a few unevenly lit fields), not a shared illumination pattern
                worse = _r(float(np.median(ka)), 1)
                if mode == "auto":
                    for n in ims:
                        self._set_flat(self.images[n], *prev[n])
                    rec["why"] = (f"a batch flat field did not even out the images (median brightness range {kb}% -> "
                                  f"{worse}%): the unevenness is image-specific (or biological) rather than a shared "
                                  "illumination pattern, so it was not kept")
                    self._add(Finding("ihc.uneven_illumination_not_shared", "info",
                                      f"{len(uneven)} image(s) look unevenly lit, but a flat field estimated from the "
                                      f"{len(ims)} images did not even them out (median range {kb}% -> {worse}%), so "
                                      "none was applied; the per-image findings stand.", uneven,
                                      {"before_median": kb, "after_median": worse}))
                    continue
                self._add(Finding("ihc.flatfield_not_helping", "warn",
                                  f"the flat field (applied because flatfield='on') did not even out the images: median "
                                  f"brightness range {kb}% before, {worse}% after. The images may not share an "
                                  "illumination pattern, or are too few/too crowded to estimate it; consider "
                                  "flatfield='off' or a reference flat-field image.", [bid],
                                  {"before_median": kb, "after_median": worse}))
            stale = [n for n in ims if n in self.seg]
            for n in stale:
                self._drop_results(n)
            rec.update({"applied": True,
                        "illumination_range_pct_after_median": _r(float(np.median(ka)), 1) if ka else None,
                        "ids": {"range_pct": f"ihc/flatfield/{bid}/<channel>/range_pct",
                                "field": f"ihc/flatfield/{bid}/<channel>/field",
                                "per_image_after": "ihc/<image>/qc/illumination_range_pct_corrected"}})
            if len(ims) <= 20:
                rec["per_image"] = {n: {"before": _r(ranges[n], 1), "after": _r(after[n], 1)} for n in ims}
            if stale:
                rec["cleared"] = stale
                rec["note"] = "segmentation and measurements made before the correction were cleared: segment again"
            prov = {"tool": "ihc_flatfield", "method": f"median of smoothed images, {method} surface", "images": len(ims),
                    "mode": mode, "automatic": automatic}
            for i, ch in enumerate(chans):
                P = f"ihc/flatfield/{bid}/{clean_id_part(ch)}"
                self.store.number(f"{P}/range_pct", infos[ch]["range_pct"], "%",
                                  f"range of the {ch} flat field across the field ({bid})", prov)
                self.store.number(f"{P}/corner_to_centre", infos[ch]["corner_to_centre"], "",
                                  f"{ch} flat field, corners relative to the centre ({bid})", prov)
                self.store.table(f"{P}/field", pd.DataFrame(ff.grid(flats[i])),
                                 f"{ch} flat field ({bid}) on a 32 x 32 grid (1 = mean)", prov)
            for n in ims:
                if after[n] is not None:
                    self.store.number(f"ihc/{n}/qc/illumination_range_pct_corrected", after[n], "%",
                                      f"brightness range across the field of {n} after flat-field correction", prov)
            if self.figures:
                self._flat_figure(bid, chans, flats)
            b, a = rec["illumination_range_pct_before_median"], rec["illumination_range_pct_after_median"]
            self._add(Finding("ihc.flatfield_applied", "info",
                              f"uneven illumination corrected: a flat field per channel was estimated from the {len(ims)} "
                              f"images of the batch (a smooth {method} surface through the median of the smoothed images; the field varies up to {top:.0f}% "
                              f"across the image) and divided out before segmentation and measurement"
                              + (f"; the brightness range across the field went from {b}% to {a}% (median over images)"
                                 if b is not None and a is not None else "")
                              + (" (applied automatically: flatfield='auto')" if automatic else "") + ".", [bid],
                              {"batch": bid, "images": ims, "range_pct": {c: v["range_pct"] for c, v in infos.items()},
                               "before_median": b, "after_median": a, "automatic": automatic}))
            for n in uneven:
                if after.get(n) is not None and after[n] <= lim:
                    old = next((f for f in self.findings if f.code == "ihc.uneven_illumination" and f.samples == [n]), None)
                    if old is not None:
                        self._add(Finding("ihc.uneven_illumination", "info",
                                          f"{n}: uneven illumination ({_r(ranges[n], 1)}% range) is now corrected by the "
                                          f"flat field ({_r(after[n], 1)}% after correction).", [n],
                                          {**old.evidence, "corrected": True, "after_pct": _r(after[n], 1)}))
        self.flatfield_res = {b["batch"]: b for b in out["batches"]}
        return out

    def _set_flat(self, img, flats, darks):
        img.flat = dict(flats) if flats else None
        img.dark = dict(darks or {})
        img._planes = {}
        img.background = None
        img._bright_cache = None
        img._marker_cache = None
        img.fl_bg, img.fl_bg_desc = None, ""

    def _drop_results(self, n):
        self.seg.pop(n, None)
        self.cells.pop(n, None)
        for d in (self.pos, self.area, self.combos, self.coloc, self.transloc):
            for rec in d.values():
                rec["images"].pop(n, None)

    def _flat_figure(self, bid, chans, flats):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        k = len(chans)
        fig, axes = plt.subplots(1, k, figsize=(2.4 * k, 2.4), squeeze=False)
        for ax, (i, ch) in zip(axes[0], enumerate(chans)):
            im = ax.imshow(flats[i], cmap="magma")
            ax.set_title(f"{ch} flat field", fontsize=8)
            ax.axis("off")
            fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04).ax.tick_params(labelsize=6)
        self.store.figure(f"ihc/flatfield/{bid}/fig", fig, f"flat fields ({bid}; 1 = mean)", {"tool": "ihc_flatfield"})
        plt.close(fig)

    # ------------------------------------------------------------------ qc
    def qc(self, images=None, tissue_od=None):
        self._need()
        if tissue_od is not None:
            self.tissue_od = float(tissue_od)
            for img in self.images.values():
                img._planes.pop("_tissue", None)
                img._marker_cache = None
        names = self._images(images)
        out = []
        for n in names:
            img = self.images[n]
            r = self._qc_one(img)
            self.qc_results[n] = r
            out.append(r)
        # out of focus, relative to the batch (all loaded images that have been QC'd)
        sharp = {n: r["sharpness"] for n, r in self.qc_results.items() if r["sharpness"] is not None}
        med = float(np.median(list(sharp.values()))) if len(sharp) >= 3 else None
        for n in names:
            s = sharp.get(n)
            if s is None:
                continue
            rel = s / med if med else None
            # the absolute floor only where the batch cannot judge: a pale (weakly stained) slide has low Laplacian
            # variance throughout, and its sharper half is not out of focus (SEA-AD v1.2 check, 2026-11-27: four
            # tiles at 75-89% of their batch median were flagged and excluded)
            if (rel is not None and rel < BLUR_REL) or (s < BLUR_ABS and (rel is None or rel < BLUR_ABS_REL)):
                self._add(Finding("ihc.out_of_focus", "warn",
                                  f"{n}: sharpness {s:.3g}" + (f" is {100 * rel:.0f}% of the batch median "
                                                               f"{med:.3g}" if rel is not None else "") +
                                  ": the image is out of focus, so touching nuclei merge and faint "
                                  "staining spreads. Exclude it or rescan.", [n],
                                  {"sharpness": s, "batch_median": med}))
        bleed = self._bleed_through_checks(names)
        self._record("qc", images=images, tissue_od=tissue_od)
        res = {"images": out, "batch_median_sharpness": _r(med),
               "notes": "stain values are log10 optical density (0.05 background, 0.2 faint, >0.5 strong); "
                        "sharpness = 1e4 x variance of the Laplacian inside tissue"}
        if any(self.images[n].modality == "fluorescence" for n in names):
            res["notes"] = ("fluorescence intensities are fractions of the camera range (0-1, raw); "
                            "signal_to_background = 99th percentile / median of pixels outside cells; "
                            "sharpness = 1e4 x variance of the Laplacian of the image scaled to its 99.9th percentile")
            res["bleed_through"] = bleed
        return res

    def _qc_one(self, img: IhcImage):
        P = f"ihc/{img.name}/qc"
        tis = self.tissue(img)
        tf = float(tis.mean())
        gray = img.gray()
        if img.modality == "fluorescence":
            # fluorescence uses a small part of the camera range: scale so sharpness compares across exposures
            gray = gray / max(float(np.quantile(gray, 0.999)), 1e-6)
        lap = ndi.laplace(ndi.gaussian_filter(gray, 1.0))
        sharp = float(lap[tis].var() * 1e4) if tis.sum() > 100 else float(lap.var() * 1e4)
        a = img.arr if img.arr.ndim == 3 else img.arr[..., None]
        at_max = (a >= img.vmax).any(axis=-1)
        at_zero = (a <= 0).all(axis=-1)
        r = {"image": img.name, "sample": img.sample, "modality": img.modality,
             "tissue_fraction": _r(tf), "sharpness": _r(sharp),
             "clipped_bright_pct": _r(100 * at_max.mean(), 2), "clipped_dark_pct": _r(100 * at_zero.mean(), 2)}
        if img.pixel_size_um:
            r["tissue_area_mm2"] = _r(tis.sum() * self._px_area_mm2(img), 4)
        if img.modality != "fluorescence":
            r["background_rgb"] = [_r(x, 1) for x in self._background(img)]
            r["background_source"] = img.background_source
            stained = ndi.binary_dilation(self.plane(img, "od") > 0.25, iterations=4)
            near = stained & ~(self.plane(img, "od") > 0.25)
            r["clipped_near_stain_pct"] = _r(100 * at_max[near].mean(), 2) if near.sum() > 100 else 0.0
            r["illumination_range_pct"] = _r(self._illum_range(img)[0], 1)
        else:
            r.update(self._qc_fluor(img, P))
        stains = {}
        for ch in self.plane_names(img):
            v = self.plane(img, ch)[tis] if tis.sum() > 100 else self.plane(img, ch).ravel()
            if len(v) > 200_000:
                v = v[:: len(v) // 200_000 + 1]
            stains[ch] = {**_quant(v), "otsu": _r(_otsu(v))}
        r["stains_in_tissue"] = stains
        for k, v in (("tissue_fraction", tf), ("sharpness", sharp), ("clipped_bright_pct", r["clipped_bright_pct"])):
            self.store.number(f"{P}/{k}", v, "%" if k.endswith("pct") else "", f"{k} of {img.name}",
                              {"tool": "ihc_qc"})
        if tf < MIN_TISSUE_FRACTION and img.modality == "fluorescence":
            # a culture well is mostly cell-free, and nuclear-only signal covers little: not a failed image
            self._add(Finding("ihc.sparse_field", "info",
                              f"{img.name}: signal covers {100 * tf:.1f}% of the field (a sparse culture, or the "
                              "markers are nuclear); counts rest on the cells present.", [img.name],
                              {"signal_fraction": tf}))
        elif tf < MIN_TISSUE_FRACTION:
            self._add(Finding("ihc.mostly_background", "warn",
                              f"{img.name}: tissue covers only {100 * tf:.1f}% of the image; counts from it "
                              "rest on few cells and the field is mostly glass. Exclude it or report with "
                              "a caveat.", [img.name], {"tissue_fraction": tf}))
        # (fluorescence saturation is judged per channel in _qc_fluor: dark pixels there are background)
        if img.modality != "fluorescence" and (r.get("clipped_near_stain_pct", 0) > CLIPPED_NEAR_STAIN_PCT
                                               or r["clipped_dark_pct"] > 1):
            self._add(Finding("ihc.saturated", "warn",
                              f"{img.name}: {r.get('clipped_near_stain_pct')}% of the tissue around stained "
                              f"structures is clipped at white ({r['clipped_bright_pct']}% of all pixels at "
                              f"the maximum, {r['clipped_dark_pct']}% at zero). The image is overexposed, "
                              "so faint stain and tissue are lost and optical densities are too low.",
                              [img.name], {k: r.get(k) for k in ("clipped_near_stain_pct", "clipped_bright_pct",
                                                                 "clipped_dark_pct")}))
        if img.modality != "fluorescence" and r.get("illumination_range_pct") and r["illumination_range_pct"] > 15:
            self._add(Finding("ihc.uneven_illumination", "warn" if r["illumination_range_pct"] > 25 else "info",
                              f"{img.name}: glass brightness varies {r['illumination_range_pct']}% across the "
                              "field (uneven illumination / vignetting); thresholds may favour one side. A "
                              "flat-field correction (ihc_flatfield) evens it out when the batch shares it.",
                              [img.name], {"illumination_range_pct": r["illumination_range_pct"]}))
        if img.modality == "brightfield" and tf >= 0.02:
            for st, lim in STAIN_ABSENT_P99.items():
                if st in stains and (stains[st].get("p99") or 0) < lim:
                    self._add(Finding("ihc.stain_absent", "warn",
                                      f"{img.name}: {st} is at background everywhere in the tissue (99th "
                                      f"percentile {stains[st].get('p99')} OD < {lim}). For DAB this is either "
                                      "a true negative or a failed stain (check the positive control); for "
                                      "hematoxylin, nuclei cannot be segmented.", [img.name],
                                      {"stain": st, "p99": stains[st].get("p99")}))
        return r

    # ------------------------------------------------------------ segment
    def segment_marked(self, marks, **kw):
        """Nuclei from the scientist's + / − marks: a pixel classifier (assays/marks.py), then peaks and a watershed
        as in segment(). Recorded as an op, so replay() gives the same labels."""
        from .marks import segment_marked_2d
        return segment_marked_2d(self, marks, **kw)

    def segment(self, method="skimage", channel=None, nucleus_diameter_um=None, nucleus_diameter_px=None,
                threshold="auto", images=None, min_size_frac=0.25, exclude_border=False):
        """exclude_border: drop nuclei touching the image edge (CellProfiler's 'discard objects touching the
        border'): they are cut, so their size and intensities are wrong; counts then cover whole nuclei only."""
        self._need()
        exclude_border = _truthy(exclude_border)
        ffres = None
        if not self.flatfield_decided:
            ffres = self._flatfield(list(self.images), self.flatfield_mode, None, None, automatic=True)
        names = self._images(images)
        method = str(method).lower()
        out = []
        suspect = {}
        for n in names:
            img = self.images[n]
            ch = self._resolve_channel(img, channel or ("hematoxylin" if img.modality == "brightfield" else
                                                        "od" if img.modality == "grayscale" else _nuclear_channel(img)))
            d_px, d_src = self._diameter(img, ch, nucleus_diameter_um, nucleus_diameter_px)
            if method == "skimage":
                labels, th = self._seg_skimage(img, ch, d_px, threshold, min_size_frac)
            elif method in ("cellpose", "stardist"):
                labels, th = self._seg_model(img, ch, d_px, method), None
            else:
                raise IhcError(f"unknown method {method!r}; use 'skimage' (default), 'cellpose' or 'stardist'")
            n_border = 0
            if exclude_border and labels.max():
                from skimage.segmentation import clear_border
                kept = clear_border(labels)
                n_border = int(len(np.unique(labels[labels > 0]))) - int(len(np.unique(kept[kept > 0])))
                labels = _relabel_drop_small(kept, 1)
            out.append(self._seg_summary(img, labels, ch, d_px, d_src, th, method))
            if exclude_border:
                out[-1]["border_nuclei_excluded"] = n_border
                self.seg[n]["border_excluded"] = n_border
            if method == "skimage" and img.modality == "brightfield" and ch == "od":
                # 'od' sums every stain: in H-DAB tissue it segments DAB-stained neuropil and background as nuclei.
                # Cross-check with the counterstain (found on the SEA-AD development donor: 23,000 vs 1,100 per mm2).
                try:
                    hd, _ = self._diameter(img, "hematoxylin", nucleus_diameter_um, nucleus_diameter_px)
                    hl, _ = self._seg_skimage(img, "hematoxylin", hd, "auto", min_size_frac)
                    od_n, h_n = int(labels.max()), int(hl.max())
                    if h_n > 0 and od_n > OD_VS_HEMA_RATIO * h_n:
                        suspect[n] = {"od": od_n, "hematoxylin": h_n}
                except Exception:  # noqa: BLE001 - the cross-check is advice; never fail the segmentation for it
                    pass
        if suspect:
            self._add(Finding("ihc.segmentation_channel_suspect", "warn",
                              "Segmenting on 'od' (all stains) found far more nuclei than the hematoxylin counterstain "
                              f"in {len(suspect)} image(s) (e.g. " + ", ".join(
                                  f"{k}: {v['od']} vs {v['hematoxylin']}" for k, v in list(suspect.items())[:4])
                              + "). 'od' also picks up DAB-stained neuropil and background as nuclei, which inflates "
                              "counts and positive calls. Segment on the hematoxylin channel unless it clearly misses "
                              "nuclei.", list(suspect), {"counts": suspect}))
        self._seg_cross_checks()
        self._record("segment", method=method, channel=channel, nucleus_diameter_um=nucleus_diameter_um,
                     nucleus_diameter_px=nucleus_diameter_px, threshold=threshold, images=images,
                     min_size_frac=min_size_frac, exclude_border=exclude_border)
        res = {"images": out, "comparability": _border_note(exclude_border)}
        if ffres is not None:
            res["flatfield"] = ffres
        return res

    def _diameter(self, img, ch, d_um, d_px):
        if d_px:
            return float(d_px), "given in px"
        if d_um:
            if not img.pixel_size_um:
                raise IhcError(f"{img.name} has no pixel size, so a diameter in um cannot be converted; give "
                               "nucleus_diameter_px or pixel_size_um to ihc_load")
            return float(d_um) / img.pixel_size_um, "given in um"
        # estimate from compact connected components of the thresholded stain
        p = ndi.gaussian_filter(self.plane(img, ch), 1.0)
        tis = self._seg_region(img)
        t = self._auto_threshold(img, p[tis] if tis.sum() > 100 else p.ravel(), "nucleus")
        lab, k = ndi.label((p > t) & tis)
        if k >= 5:
            areas = np.bincount(lab.ravel())[1:]
            areas = areas[areas >= 12]
            if len(areas) >= 5:
                # single nuclei: the lower two thirds of component areas (clumps are the large tail)
                a = np.sort(areas)[: max(3, int(0.66 * len(areas)))]
                return float(2 * np.sqrt(np.median(a) / np.pi)), "estimated from the image"
        if img.pixel_size_um:
            return DEFAULT_DIAMETER_UM / img.pixel_size_um, f"default {DEFAULT_DIAMETER_UM} um"
        raise IhcError(f"{img.name}: cannot estimate the nucleus size; give nucleus_diameter_px")

    def _auto_threshold(self, img, v, kind):
        """Automatic thresholds. nucleus (pixels): halfway between the tissue background (median
        below Otsu) and Otsu, because Otsu on a background-dominated histogram cuts off weakly
        counterstained (e.g. DAB-filled) nuclei. objects (per-nucleus marker values): isodata, the
        midpoint of the two class means; Otsu sits next to the tight negative class when the
        positives are spread out. area (pixels): Otsu. Brightfield thresholds have an OD floor so
        a stain that is absent does not turn noise into positives."""
        v = np.asarray(v, dtype=float)
        v = v[np.isfinite(v)]
        if len(v) < 2 or np.ptp(v) == 0:
            return float("nan") if not len(v) else float(v.max())
        if kind == "nucleus":
            t1 = _otsu(v)
            below = v[v <= t1]
            t = 0.5 * (float(np.median(below)) + t1) if len(below) else t1
        elif kind == "objects":
            from skimage.filters import threshold_isodata
            t = float(threshold_isodata(v))
        else:
            t = _otsu(v)
        if img.modality != "fluorescence":
            t = max(t, NUC_FLOOR_OD if kind == "nucleus" else POS_FLOOR_OD)
        return t

    def _seg_skimage(self, img, ch, d_px, threshold, min_size_frac):
        from skimage.feature import peak_local_max
        from skimage.segmentation import watershed
        p = ndi.gaussian_filter(self.plane(img, ch), max(0.7, d_px / 12))
        tis = self._seg_region(img)
        if isinstance(threshold, str) and threshold.lower() in ("auto", "otsu"):
            th = self._auto_threshold(img, p[tis] if tis.sum() > 100 else p.ravel(), "nucleus")
        else:
            try:
                th = float(threshold)
            except (TypeError, ValueError):
                raise IhcError(f"threshold must be 'auto' or a number, not {threshold!r}") from None
        fg = ndi.binary_fill_holes((p > th) & tis)
        exp_area = np.pi * (d_px / 2) ** 2
        fg = _drop_small(fg, max(4, int(min_size_frac * exp_area)))
        dist = ndi.distance_transform_edt(fg)
        dist = ndi.gaussian_filter(dist, max(0.5, d_px / 16))
        cc, _ = ndi.label(fg)
        r = max(2, int(round(0.3 * d_px)))
        fp = _disk(r)
        peaks = peak_local_max(dist, min_distance=r, footprint=fp, labels=cc, exclude_border=False,
                               threshold_abs=max(1.0, 0.18 * d_px))
        markers = np.zeros(fg.shape, np.int32)
        markers[tuple(peaks.T)] = np.arange(1, len(peaks) + 1)
        # components with no peak (small, flat) keep one marker at their max
        missing = np.setdiff1d(np.unique(cc[fg]), np.unique(cc[markers > 0]))
        if len(missing):
            pos = ndi.maximum_position(dist, cc, missing)
            for k, (y, x) in enumerate(pos):
                markers[y, x] = len(peaks) + 1 + k
        labels = watershed(-dist, markers, mask=fg)
        labels = _relabel_drop_small(labels, max(4, int(min_size_frac * exp_area)))
        return labels, th

    def _seg_model(self, img, ch, d_px, method):
        x = self.plane(img, ch)
        if method == "cellpose":
            try:
                from cellpose import models
            except ImportError:
                raise IhcError("cellpose is not installed here; use method='skimage'") from None
            model = models.CellposeModel(gpu=False)
            masks = model.eval(x, diameter=d_px, channels=[0, 0])[0]
        else:
            try:
                from csbdeep.utils import normalize
                from stardist.models import StarDist2D
            except ImportError:
                raise IhcError("stardist is not installed here; use method='skimage'") from None
            model = StarDist2D.from_pretrained("2D_versatile_fluo")
            masks = model.predict_instances(normalize(x))[0]
        # the segmentation backend and its model, in the run's environment.json (a replay without it is refused)
        record_backend(self.store, "ihc.segmentation", {"method": method, "model_name": "cellpose default (CellposeModel)"
                                                        if method == "cellpose" else "2D_versatile_fluo",
                                                        "gpu": False if method == "cellpose" else None})
        return _relabel_drop_small(np.asarray(masks, np.int32), 4)

    def _seg_summary(self, img, labels, ch, d_px, d_src, th, method):
        from skimage.measure import regionprops_table
        P = f"ihc/{img.name}/nuclei"
        tis = self.tissue(img)
        props = pd.DataFrame(regionprops_table(labels, properties=("label", "area", "centroid", "eccentricity",
                                                                    "solidity")))
        props = props.rename(columns={"centroid-0": "y", "centroid-1": "x"})
        n = len(props)
        ps = img.pixel_size_um
        if ps:
            props["area_um2"] = props["area"] * ps ** 2
        diam = 2 * np.sqrt(props["area"].to_numpy() / np.pi) if n else np.array([])
        med_d = float(np.median(diam)) if n else float("nan")
        cover = float((labels > 0).sum() / max(tis.sum(), 1))
        self.seg[img.name] = {"labels": labels, "objects": props, "channel": ch, "threshold": th,
                              "diameter_px": d_px, "median_diameter_px": med_d, "method": method}
        self.store.number(f"{P}/count", n, "", f"nuclei segmented in {img.name}",
                          {"tool": "ihc_segment", "method": method, "channel": ch, "threshold": th})
        self.store.number(f"{P}/median_diameter_px", med_d, "px", f"median nucleus diameter in {img.name}",
                          {"tool": "ihc_segment"})
        if th is not None:
            self.store.number(f"{P}/threshold", th, "OD" if img.modality != "fluorescence" else "",
                              f"nucleus threshold on {ch} in {img.name}", {"tool": "ihc_segment"})
        area_mm2 = tis.sum() * self._px_area_mm2(img) if ps else None
        if ps:
            self.store.number(f"{P}/median_diameter_um", med_d * ps, "um", f"median nucleus diameter in {img.name}",
                              {"tool": "ihc_segment"})
            self.store.number(f"ihc/{img.name}/tissue/area_mm2", area_mm2, "mm2", f"tissue area of {img.name}",
                              {"tool": "ihc_segment"})
            if area_mm2:
                self.store.number(f"{P}/density_per_mm2", n / area_mm2, "per mm2",
                                  f"nuclei per mm^2 of tissue in {img.name}", {"tool": "ihc_segment"})
        self.store.table(f"{P}/objects", props, f"segmented nuclei of {img.name}")
        if self.figures:
            self._overlay(img, labels, None, f"ihc/{img.name}/fig/nuclei", f"{n} nuclei")
        q = np.quantile(diam, [0.1, 0.5, 0.9]) if n else [np.nan] * 3
        r = {"image": img.name, "channel": ch, "method": method, "threshold": _r(th),
             "expected_diameter_px": _r(d_px, 1), "diameter_source": d_src, "count": n,
             "diameter_px_p10_p50_p90": [_r(x, 1) for x in q],
             "pct_of_tissue_covered": _r(100 * cover, 1), "count_id": f"{P}/count"}
        if ps:
            r["median_diameter_um"] = _r(med_d * ps, 2)
            r["density_per_mm2"] = _r(n / area_mm2, 1) if area_mm2 else None
        ratio = med_d / d_px if d_px and n else None
        tf = float(tis.mean())
        problems = []
        if n < 10 and tf > 0.05:
            problems.append(f"only {n} nuclei found")
        # fluorescence: the tissue mask is the signal of all channels, the nuclear stain included, so it is
        # little more than the nuclei when the other markers are nuclear or absent (FKHR-GFP after
        # translocation, BBBC013); there nuclei covering most of the field, not of the mask, is the failure
        fcover = float((labels > 0).mean())
        if img.modality == "fluorescence" and fcover > 0.7:
            problems.append(f"nuclei cover {100 * fcover:.0f}% of the field (threshold too low?)")
        elif img.modality != "fluorescence" and cover > 0.7:
            problems.append(f"nuclei cover {100 * cover:.0f}% of the tissue (threshold too low?)")
        if ratio is not None and d_src != "estimated from the image" and not 0.55 <= ratio <= 1.7:
            problems.append(f"median diameter {med_d:.1f} px is {ratio:.2f}x the stated {d_px:.1f} px")
        if problems:
            self._add(Finding("ihc.segmentation_failed", "warn",
                              f"{img.name}: segmentation looks wrong: {'; '.join(problems)}. Check the "
                              "channel, the threshold and the nucleus diameter.", [img.name],
                              {"count": n, "pct_covered": _r(100 * cover, 1), "diameter_ratio": _r(ratio, 2)}))
        else:
            self.findings = [f for f in self.findings
                             if not (f.code == "ihc.segmentation_failed" and f.samples == [img.name])]
        return r

    def _seg_cross_checks(self):
        meds = {n: s["median_diameter_px"] for n, s in self.seg.items() if np.isfinite(s["median_diameter_px"])}
        if len(meds) < 2:
            return
        ps = {n: self.images[n].pixel_size_um for n in meds}
        if all(ps.values()):
            vals = {n: meds[n] * ps[n] for n in meds}
            unit = "um"
        else:
            vals, unit = meds, "px"
        med = float(np.median(list(vals.values())))
        odd = [n for n, v in vals.items() if max(v / med, med / v) > MAG_RATIO_WARN]
        if odd:
            self._add(Finding("ihc.nucleus_size_differs", "warn",
                              f"median nucleus diameter differs from the batch median ({med:.2g} {unit}) in "
                              f"{ {n: round(vals[n], 2) for n in odd} } {unit}: a different magnification, "
                              "a mis-stated pixel size, or a segmentation that merged/split nuclei.", odd,
                              {"median_diameter": {n: round(v, 3) for n, v in vals.items()}, "unit": unit}))

    # ---------------------------------------------------- positive cells
    def positive_cells(self, marker_channel="dab", threshold="auto", measure="mean", ring_px=0, images=None,
                       name=None, objects="auto", min_area_um2=None):
        self._need()
        names = self._images(images)
        for n in names:
            self._resolve_channel(self.images[n], marker_channel)
        measure = str(measure).lower()
        if measure not in ("mean", "max", "median"):
            raise IhcError("measure is 'mean', 'max' or 'median'")
        ring_px = int(ring_px or 0)
        objects = str(objects or "auto").strip().lower()
        objects = {"cells": "marker", "stained_cells": "marker", "nucleus": "nuclei"}.get(objects, objects)
        if objects not in POS_OBJECTS:
            raise IhcError(f"objects is one of {POS_OBJECTS}: 'nuclei' calls each segmented nucleus, 'marker' "
                           "detects the stained cells in the marker plane, 'auto' picks")
        mode, why, corr = self._objects_mode(names, marker_channel, objects, measure, ring_px, min_area_um2)
        if mode == "marker":
            return self._positive_marker(names, marker_channel, threshold, name, min_area_um2, images, why, corr)
        missing = [n for n in names if n not in self.seg]
        if missing:
            raise IhcError(f"segment nuclei first (ihc_segment); not segmented: {missing}")
        first = self.images[names[0]]
        ch0 = self._resolve_channel(first, marker_channel)
        pop = clean_id_part(name or f"{ch0}_pos").lower()
        vals = {}
        for n in names:
            img = self.images[n]
            ch = self._resolve_channel(img, marker_channel)
            labels = self.seg[n]["labels"]
            if ring_px > 0:
                from skimage.segmentation import expand_labels
                labels = expand_labels(labels, ring_px)
            idx = self.seg[n]["objects"]["label"].to_numpy()
            x = self.plane(img, ch)
            fn = {"mean": ndi.mean, "max": ndi.maximum, "median": ndi.median}[measure]
            vals[n] = (np.asarray(fn(x, labels, idx), float) if len(idx) else np.array([]), ch)
        asked = _maybe_json(threshold)
        # several brightfield images: 'auto' is one threshold for the batch, as in 'marker' mode (recorded as the
        # 'auto_batch' it ran as, so the recipe and the methods text say what was computed)
        threshold = _batch_auto(asked, names, self.images)
        pooled = None
        if any(str(_spec_for(threshold, self.images[n])).lower() == "auto_batch" for n in names):
            allv = np.concatenate([v for v, _ in vals.values()]) if vals else np.array([])
            pooled = self._auto_threshold(first, allv, "objects") if len(allv) else float("nan")
        rec = self.pos.setdefault(pop, {"params": {}, "images": {}})
        rec["params"] = {"marker_channel": marker_channel, "threshold": threshold, "measure": measure,
                         "ring_px": ring_px, "objects": "nuclei"}
        out = []
        for n in names:
            img = self.images[n]
            v, ch = vals[n]
            spec = _spec_for(threshold, img)
            mode = str(spec).lower() if isinstance(spec, str) else None
            if mode in ("auto", "auto_image", "otsu"):
                t, how = (self._auto_threshold(img, v, "objects") if len(v) >= 2 else float("nan")), "isodata per image"
                if img.modality != "fluorescence" and np.isfinite(t) and t <= POS_FLOOR_OD:
                    how = f"isodata per image, raised to the {POS_FLOOR_OD} OD floor"
            elif mode == "auto_batch":
                t, how = pooled, "isodata over all images"
                if str(_spec_for(asked, img)).strip().lower() == "auto":
                    how += (" ('auto' with several brightfield images is one threshold for the batch; 'auto_image' "
                            "sets one per image)")
            elif mode == "valley":
                vb = _valley(v) if len(v) >= 10 else None
                if vb is None:
                    raise IhcError(f"{n}: the {ch} distribution has no valley; use 'auto' or a number")
                t, how = vb[0], f"density valley (depth {vb[1]:.2f})"
            else:
                try:
                    t, how = float(spec), "given"
                except (TypeError, ValueError):
                    raise IhcError("threshold is 'auto', 'auto_image', 'auto_batch', 'valley', a number, or {sample "
                                   "or image: one of these, '*': the rest}") from None
            rec["images"][n] = self._pos_one(img, pop, ch, v, t, how, measure, ring_px)
            out.append(rec["images"][n])
        self._record("positive_cells", marker_channel=marker_channel, threshold=threshold, measure=measure,
                     ring_px=ring_px, images=images, name=name, objects="nuclei")
        res = {"population": pop, "objects": "nuclei", "images": out}
        if why:
            res["objects_why"] = why
        if corr:
            res["stained_cells_vs_nuclei"] = corr
        cross = self._flag_nuclei_not_cells(names, pop, marker_channel, corr, min_area_um2) if why == "requested" \
            else None
        if cross:
            res["cross_check"] = cross
            res["objects_why"] = ("requested, but the segmented nuclei do not represent the stained cells (finding "
                                  "ihc.nuclei_not_cells): objects='auto' detects the stained cells")
            res = {k: res[k] for k in ("population", "objects", "objects_why", "cross_check")} | res
        return res

    # ------------------------------------------- marker-first detection (ihc_marker.py)
    def _objects_mode(self, names, marker_channel, objects, measure, ring_px, min_area_um2):
        """('nuclei' | 'marker', why, correspondence) for a positive_cells call. 'auto' detects the stained cells
        in the marker plane for brightfield images unless the call asks for a per-nucleus measure (a ring, max or
        median) or the segmented nuclei already match the stained cells one to one."""
        imgs = [self.images[n] for n in names]
        chans = {self._resolve_channel(i, marker_channel) for i in imgs}
        bf = all(i.modality in ("brightfield", "grayscale") for i in imgs)
        if objects == "nuclei":
            # the one-to-one check 'auto' makes is made for a requested per-nucleus call too (when 'auto' would have
            # made it), so a nucleus count that is not a cell count is flagged (ihc.nuclei_not_cells), not silent
            checkable = (bf and not chans & {"hematoxylin"} and ring_px == 0 and measure == "mean"
                         and all(i.pixel_size_um for i in imgs) and all(n in self.seg for n in names)
                         and not {self.seg[n]["channel"] for n in names
                                  if self.images[n].modality == "brightfield"} - {"hematoxylin"})
            return "nuclei", "requested", (self._correspondence(names, marker_channel, min_area_um2)
                                           if checkable else None)
        if objects == "marker":
            if not bf:
                raise IhcError("objects='marker' detects stained cells in brightfield images; for fluorescence use "
                               "ihc_cell_intensities and ihc_positive_combinations (or objects='nuclei')")
            return "marker", "requested", None
        if not bf:
            return "nuclei", "fluorescence: each segmented nucleus is called", None
        if chans & {"hematoxylin"}:
            return "nuclei", "the marker is the counterstain: each segmented nucleus is called", None
        if ring_px > 0 or measure != "mean":
            return "nuclei", (f"a per-nucleus measure was asked ({'ring ' + str(ring_px) + ' px' if ring_px else measure}"
                              "): each segmented nucleus is called"), None
        if not all(i.pixel_size_um for i in imgs):
            return "nuclei", ("no pixel size, so cell sizes cannot be set in um: each segmented nucleus is called "
                              "(give pixel_size_um to ihc_load to detect stained cells directly)"), None
        if not all(n in self.seg for n in names):
            return "marker", "no nuclei were segmented: the stained cells are detected in the marker plane", None
        segch = {self.seg[n]["channel"] for n in names if self.images[n].modality == "brightfield"}
        if segch - {"hematoxylin"}:
            return "marker", (f"the nuclei were segmented on {sorted(segch)}, a plane that holds the marker itself, so "
                              "calling them by the marker is circular: the stained cells are detected in the marker "
                              "plane"), None
        corr = self._correspondence(names, marker_channel, min_area_um2)
        if not _nuclei_miss_cells(corr):
            return "nuclei", (f"{corr['pct_with_1_nucleus']}% of the {corr['cells']} stained cells contain exactly one "
                              "segmented nucleus: each segmented nucleus is called"), corr
        return "marker", (f"only {corr['pct_with_1_nucleus']}% of the {corr['cells']} stained cells contain exactly one "
                          f"segmented nucleus ({corr['with_0_nuclei']} none, {corr['with_2plus_nuclei']} several): the "
                          "segmentation does not represent the stained cells (a stain that fills the cell body, or "
                          "nuclei the counterstain misses or splits), so the stained cells are detected in the marker "
                          "plane; pass objects='nuclei' to call segmented nuclei instead"), corr

    def _correspondence(self, names, marker_channel, min_area_um2=None):
        """Do the stained cells correspond one to one to segmented nuclei? Threshold-free: every candidate that stands
        out MIN_CONTRAST-fold from the tissue around it, mapped onto the nuclei (ihc_marker.nuclei_correspondence),
        summed over the images."""
        from . import ihc_marker as mk
        tot = {"cells": 0, "with_0_nuclei": 0, "with_1_nucleus": 0, "with_2plus_nuclei": 0}
        for n in names:
            img = self.images[n]
            labels, table = self._marker_candidates(img, self._resolve_channel(img, marker_channel), min_area_um2)
            strong = mk.call(table, 0.0) if len(table) else np.zeros(0, bool)
            c = mk.nuclei_correspondence(table, labels, self.seg[n]["objects"], strong)
            for k in tot:
                tot[k] += c[k]
        one = tot["with_1_nucleus"] / tot["cells"] if tot["cells"] else 1.0
        return {**tot, "pct_with_1_nucleus": _r(100 * one, 1)}

    def _marker_batch(self, names, marker_channel, min_area_um2=None):
        """The stained cells detected in the marker plane over a batch at its 'auto' threshold, for comparison with a
        per-nucleus call: (threshold, positives in the counting frame, tissue mm^2)."""
        from . import ihc_marker as mk
        det = {}
        for n in names:
            img = self.images[n]
            det[n] = self._marker_candidates(img, self._resolve_channel(img, marker_channel), min_area_um2)[1]
        pk = np.concatenate([t["peak"].to_numpy(float) for t in det.values()]) if det else np.array([])
        lv = np.concatenate([t["local_level"].to_numpy(float) for t in det.values()]) if det else np.array([])
        t, _ = mk.batch_threshold(pk, lv)
        if np.isfinite(t) and t < POS_FLOOR_OD:
            t = POS_FLOOR_OD
        k, area = 0, 0.0
        for n, table in det.items():
            img = self.images[n]
            if len(table):
                k += int((mk.call(table, t) & ~table["edge_counting"].to_numpy(bool)).sum())
            area += float(self.tissue(img).sum() * self._px_area_mm2(img)) if img.pixel_size_um else 0.0
        return t, k, area

    def _flag_nuclei_not_cells(self, names, pop, marker_channel, corr, min_area_um2):
        """A requested per-nucleus call whose nuclei do not represent the stained cells (the 'auto' rule would have
        detected the stained cells instead): a blocking finding with both densities. Returns the cross-check for the
        result, or None when the nuclei do represent the cells."""
        if not corr or not _nuclei_miss_cells(corr):
            return None
        t, k_m, area = self._marker_batch(names, marker_channel, min_area_um2)
        k_n = sum(self.pos[pop]["images"][n]["positive"] for n in names)
        d_n = k_n / area if area else float("nan")
        d_m = k_m / area if area else float("nan")
        ratio = d_n / d_m if d_m else float("nan")
        cross = {"per_nucleus_density_per_mm2_pooled": _r(d_n, 1),
                 "stained_cells_density_per_mm2_pooled": _r(d_m, 1), "per_nucleus_to_stained_cells": _r(ratio, 2),
                 "stained_cells_threshold": _r(t, 4), "rerun_args": {"objects": "auto"}}
        self._add(Finding(
            "ihc.nuclei_not_cells", "block",
            f"{pop}: objects='nuclei' calls segmented nuclei, but here they do not represent the stained cells: only "
            f"{corr['pct_with_1_nucleus']}% of the {corr['cells']} stained cells contain exactly one segmented nucleus "
            f"({corr['with_0_nuclei']} none, {corr['with_2plus_nuclei']} several; 'auto' calls nuclei only from "
            f"{100 * POS_ONE_TO_ONE:.0f}%). Per-nucleus positives give {d_n:.0f} per mm^2 over the batch, the stained "
            f"cells detected in the marker plane {d_m:.0f} per mm^2 ({ratio:.2g}x). A count of nuclei is not a count of "
            "cells when the stain fills the cell body or the counterstain misses, splits or invents nuclei, and it "
            "moves with the segmentation settings. Re-run ihc_positive_cells with objects='auto' (it detects the "
            "stained cells), or acknowledge why a per-nucleus call is right for this marker.",
            list(names), {"population": pop, "stained_cells_vs_nuclei": corr, **cross}))
        return cross

    def _marker_candidates(self, img, ch, min_area_um2=None):
        from . import ihc_marker as mk
        key = (ch, float(min_area_um2 or mk.MIN_AREA_UM2), self.tissue_od)
        cache = getattr(img, "_marker_cache", None) or {}
        if key not in cache:
            cache[key] = mk.detect(self.plane(img, ch), self.tissue(img), img.pixel_size_um, min_area_um2)
            img._marker_cache = cache
        return cache[key]

    def _positive_marker(self, names, marker_channel, threshold, name, min_area_um2, images_arg, why, corr):
        from . import ihc_marker as mk
        first = self.images[names[0]]
        ch0 = self._resolve_channel(first, marker_channel)
        pop = clean_id_part(name or f"{ch0}_pos").lower()
        det = {}
        for n in names:
            img = self.images[n]
            ch = self._resolve_channel(img, marker_channel)
            det[n] = (ch, *self._marker_candidates(img, ch, min_area_um2))
        threshold = _maybe_json(threshold)
        allpk = np.concatenate([d[2]["peak"].to_numpy(float) for d in det.values()]) if det else np.array([])
        allev = np.concatenate([d[2]["local_level"].to_numpy(float) for d in det.values()]) if det else np.array([])
        t_batch, evidence = mk.batch_threshold(allpk, allev)
        if np.isfinite(t_batch) and t_batch < POS_FLOOR_OD:
            evidence["note"] = f"raised to the {POS_FLOOR_OD} OD floor"
            t_batch = POS_FLOOR_OD
        evidence["threshold"] = _r(t_batch, 4)
        rec = self.pos.setdefault(pop, {"params": {}, "images": {}})
        rec["params"] = {"marker_channel": marker_channel, "threshold": threshold, "measure": "peak",
                         "ring_px": 0, "objects": "marker", "min_area_um2": min_area_um2}
        out = []
        for n in names:
            img = self.images[n]
            ch, labels, table = det[n]
            spec = _spec_for(threshold, img)
            mode = str(spec).lower() if isinstance(spec, str) else None
            if mode in ("auto", "auto_batch", "auto_image", "otsu", "recommended"):
                t, how = t_batch, (f"isodata on log peak {ch.upper()} OD of the {evidence.get('n_candidates', 0)} "
                                   f"candidate cells of all {len(names)} images (one threshold for the batch)")
            elif mode == "valley":
                pk = allpk[np.isfinite(allpk) & (allpk > 0)]
                vb = _valley(np.log(pk)) if len(pk) >= 10 else None
                if vb is None:
                    raise IhcError(f"the peak {ch} distribution of the candidate cells has no valley; use 'auto' or "
                                   "a number")
                t, how = float(np.exp(vb[0])), f"density valley of log peak OD over the batch (depth {vb[1]:.2f})"
            else:
                try:
                    t, how = float(spec), "given (peak OD)"
                except (TypeError, ValueError):
                    raise IhcError("threshold is 'auto', 'auto_batch', 'valley', a number (peak OD), or {sample or "
                                   "image: one of these, '*': the rest}") from None
            rec["images"][n] = self._pos_marker_one(img, pop, ch, labels, table, t, how)
            r = rec["images"][n]
            # compact per-image rows for the model (the full records are stored): 20 tiles must fit in one result
            out.append({"image": n, "threshold": r["threshold"], "candidates": r["candidates"],
                        "positive": r["positive"], "positive_incl_edge": r["positive_incl_edge"],
                        "pct_positive": r["pct_positive"], "density_per_mm2": r["density_per_mm2"],
                        "tissue_area_mm2": r.get("tissue_area_mm2"), "ashman_d": r["ashman_d"],
                        "peak_p50_p90": [r["peak_per_candidate"].get("p50"), r["peak_per_candidate"].get("p90")]})
        self._record("positive_cells", marker_channel=marker_channel, threshold=threshold, images=images_arg,
                     name=name, objects="marker", min_area_um2=min_area_um2)
        k = sum(r["positive"] for r in out)
        area = sum(r.get("tissue_area_mm2") or 0 for r in out)
        hows = sorted({rec["images"][n]["threshold_how"] for n in names})
        res = {"population": pop, "objects": "marker", "objects_why": why,
               "threshold_how": hows[0] if len(hows) == 1 else hows,
               "ids": f"ihc/<image>/{pop}/count, pct_of_nuclei, density_per_mm2, objects",
               "how": ("stained cells detected in the marker plane: DAB above the local tissue level, opened "
                       f"({mk.OPEN_UM} um) to drop processes and granules, split by watershed, >= "
                       f"{min_area_um2 or mk.MIN_AREA_UM2:g} um^2; positive = peak OD above the threshold and "
                       f">= {mk.MIN_CONTRAST:g}x the tissue level around the cell; cells touching the bottom/right "
                       "image edge are left out (unbiased counting frame)"),
               "recommended_threshold": {"value": _r(t_batch, 4), **evidence},
               "batch": {"positive": k, "tissue_area_mm2": _r(area, 4),
                         "density_per_mm2_pooled": _r(k / area, 1) if area else None},
               "images": out}
        if corr:
            res["stained_cells_vs_nuclei"] = corr
        if np.isfinite(t_batch) and t_batch < mk.WEAK_STAIN_OD and k:
            self._add(Finding("ihc.marker_weak_stain", "warn",
                              f"{pop}: the stained cells are weak: the batch threshold on peak {ch0.upper()} OD is "
                              f"{t_batch:.3g} (below {mk.WEAK_STAIN_OD}; 0.45-0.9 on well-stained DAB slides). The "
                              "counts are the cells that stand out on this slide; an analysis with one fixed OD "
                              "threshold for a whole cohort (HALO/QuPath-style settings) would count far fewer here. "
                              "Report the densities with this caveat and check the stain against a positive control.",
                              list(names), {"population": pop, "threshold": _r(t_batch, 4),
                                            "candidate_peak_quantiles": evidence.get("candidate_peak_quantiles")}))
        d = evidence.get("ashman_d_log")
        if d is not None and d < 2:
            self._add(Finding("ihc.weak_positive_split", "info",
                              f"{pop}: stained cells and weakly stained candidates are not cleanly separated "
                              f"(Ashman's D {d} on log peak OD over the batch, "
                              f"{evidence.get('pct_within_20pct_of_threshold')}% of candidates within 20% of the "
                              f"threshold {t_batch:.3g}); counts depend on the threshold.", list(names),
                              {"population": pop, "ashman_d_log": d}))
        note = self._exceeds_nuclei(pop, names)
        if note:
            res["pct_of_nuclei_note"] = note
        return res

    def _exceeds_nuclei(self, pop, names):
        """Marker mode: images with more stained cells than segmented nuclei (pct_of_nuclei above 100%). That says
        the nuclei are undercounted (or cells split), not that the stained-cell count is wrong, which does not use the
        nuclei; a model reading '>100%' as impossible must not switch to a per-nucleus call. An info finding and the
        note for the result."""
        rec = self.pos[pop]["images"]
        over = [(n, rec[n]["positive"], rec[n]["nuclei"]) for n in names
                if rec[n].get("nuclei") and rec[n]["positive"] > rec[n]["nuclei"]]
        if not over:
            return None
        seg_op = next((o for o in reversed(self.ops) if o["op"] == "segment"), {})
        given = next((f"{k}={seg_op[k]:g}" for k in ("nucleus_diameter_um", "nucleus_diameter_px")
                      if isinstance(seg_op.get(k), (int, float))), None)
        n0, k0, m0 = max(over, key=lambda x: x[1] / x[2])
        msg = (f"{pop}: {len(over)} of {len(names)} images have more stained cells than segmented nuclei (e.g. {n0}: "
               f"{k0} stained cells, {m0} nuclei), so pct_of_nuclei is above 100% there. Every stained cell has a "
               "nucleus, so the nuclei are undercounted (a DAB-filled cell hides its counterstain"
               + (f"; {given} was given, which merges or drops smaller nuclei" if given else "") +
               ") or stained cells are split. The stained-cell counts and densities do not use the nuclei; "
               "pct_of_nuclei is not a fraction of cells in these images. A per-nucleus call (objects='nuclei') "
               "would count at most the segmented nuclei, an undercount here.")
        self._add(Finding("ihc.stained_cells_exceed_nuclei", "info", msg, [n for n, _, _ in over],
                          {"population": pop, "images": {n: {"stained_cells": k, "nuclei": m} for n, k, m in over},
                           "segmentation": given or "diameter estimated from the image"}))
        return msg

    def _pos_marker_one(self, img, pop, ch, labels, table, t, how):
        from . import ihc_marker as mk
        P = f"ihc/{img.name}/{pop}"
        posmask = mk.call(table, t)
        counted = posmask & ~table["edge_counting"].to_numpy(bool) if len(table) else posmask
        k = int(counted.sum())
        nuclei = len(self.seg[img.name]["objects"]) if img.name in self.seg else None
        pct = 100.0 * k / nuclei if nuclei else float("nan")
        prov = {"tool": "ihc_positive_cells", "objects": "marker", "channel": ch, "threshold": t, "measure": "peak"}
        self.store.number(f"{P}/count", k, "", f"{pop} cells in {img.name} (counting frame)", prov)
        if nuclei:
            self.store.number(f"{P}/pct_of_nuclei", pct, "%", f"{pop} as % of segmented nuclei in {img.name}", prov)
        self.store.number(f"{P}/threshold", t, "OD", f"{pop} threshold (peak {ch} OD) in {img.name}", prov)
        tis = self.tissue(img)
        pk = table["peak"].to_numpy(float) if len(table) else np.array([])
        r = {"image": img.name, "sample": img.sample, "channel": ch, "objects": "marker", "threshold": _r(t),
             "threshold_how": how, "candidates": int(len(table)), "positive": k,
             "positive_incl_edge": int(posmask.sum()), "nuclei": nuclei,
             "pct_positive": _r(pct, 2) if nuclei else None, "peak_per_candidate": _quant(pk),
             "ashman_d": _split_quality(np.log(np.clip(pk, 1e-4, None)), np.log(t))["ashman_d"]
             if np.isfinite(t) and t > 0 and len(pk) else None,
             "ids": {"count": f"{P}/count"}}
        if nuclei:
            r["ids"]["pct"] = f"{P}/pct_of_nuclei"
        if img.pixel_size_um:
            area = tis.sum() * self._px_area_mm2(img)
            dens = k / area if area else float("nan")
            if area:
                self.store.number(f"{P}/density_per_mm2", dens, "per mm2", f"{pop} cells per mm^2 of tissue in "
                                  f"{img.name}", prov)
                r["ids"]["density"] = f"{P}/density_per_mm2"
            r["density_per_mm2"] = _r(dens, 1)
            r["tissue_area_mm2"] = _r(area, 4)
        else:
            r["density_per_mm2"] = None
            r["density_note"] = "no pixel size: density not computed"
        obj = table[["label", "y", "x", "area_px", "area_um2"]].copy()
        obj[f"{ch}_max"] = pk
        obj[f"{ch}_mean"] = table["mean"].to_numpy(float) if len(table) else []
        obj["local_level"] = table["local_level"].to_numpy(float) if len(table) else []
        obj["edge_counting"] = table["edge_counting"].to_numpy(bool) if len(table) else []
        obj["positive"] = posmask
        obj["counted"] = counted
        self.store.table(f"{P}/objects", obj, f"candidate stained cells, peak {ch} and {pop} call in {img.name}", prov)
        if self.figures:
            self._overlay(img, labels, table["label"].to_numpy()[posmask] if len(table) else [],
                          f"ihc/{img.name}/fig/{pop}", f"{pop}: {k} stained cells ({len(table)} candidates)")
        return r

    def _pos_one(self, img, pop, ch, v, t, how, measure, ring_px):
        P = f"ihc/{img.name}/{pop}"
        seg = self.seg[img.name]
        n = len(v)
        posmask = v > t if np.isfinite(t) else np.zeros(n, bool)
        k = int(posmask.sum())
        pct = 100.0 * k / n if n else float("nan")
        prov = {"tool": "ihc_positive_cells", "channel": ch, "threshold": t, "measure": measure, "ring_px": ring_px}
        self.store.number(f"{P}/count", k, "", f"{pop} nuclei in {img.name}", prov)
        self.store.number(f"{P}/pct_of_nuclei", pct, "%", f"{pop} as % of nuclei in {img.name}", prov)
        self.store.number(f"{P}/threshold", t, "OD" if img.modality != "fluorescence" else "",
                          f"{pop} threshold on {ch} in {img.name}", prov)
        tis = self.tissue(img)
        r = {"image": img.name, "sample": img.sample, "channel": ch, "threshold": _r(t), "threshold_how": how,
             "nuclei": n, "positive": k, "pct_positive": _r(pct, 2),
             "marker_per_nucleus": _quant(v), **_split_quality(v, t),
             "ids": {"count": f"{P}/count", "pct": f"{P}/pct_of_nuclei"}}
        if img.pixel_size_um:
            area = tis.sum() * self._px_area_mm2(img)
            dens = k / area if area else float("nan")
            self.store.number(f"{P}/density_per_mm2", dens, "per mm2", f"{pop} cells per mm^2 of tissue in "
                              f"{img.name}", prov)
            r["density_per_mm2"] = _r(dens, 1)
            r["tissue_area_mm2"] = _r(area, 4)
            r["ids"]["density"] = f"{P}/density_per_mm2"
        else:
            r["density_per_mm2"] = None
            r["density_note"] = "no pixel size: density not computed"
        obj = seg["objects"][["label", "y", "x", "area"]].copy()
        obj[f"{ch}_{measure}"] = v
        obj["positive"] = posmask
        self.store.table(f"{P}/objects", obj, f"per-nucleus {ch} and {pop} call in {img.name}", prov)
        if r.get("ashman_d") is not None and r["ashman_d"] < 2 and 2 <= k <= n - 2:
            self._add(Finding("ihc.weak_positive_split", "info",
                              f"{img.name}: {pop} positives and negatives are not cleanly separated "
                              f"(Ashman's D {r['ashman_d']}, {r['pct_within_20pct_of_threshold']}% of nuclei "
                              f"within 20% of the threshold {t:.3g}); % positive depends on the threshold.",
                              [img.name], {"population": pop, "ashman_d": r["ashman_d"]}))
        if self.figures:
            self._overlay(img, seg["labels"], seg["objects"]["label"].to_numpy()[posmask],
                          f"ihc/{img.name}/fig/{pop}", f"{pop}: {k}/{n} nuclei ({pct:.1f}%)")
        return r

    # ------------------------------------------------------- stained area
    def stained_area(self, channel="dab", threshold="auto", images=None, name=None):
        self._need()
        names = self._images(images)
        first = self.images[names[0]]
        key = clean_id_part(name or self._resolve_channel(first, channel)).lower()
        rec = self.area.setdefault(key, {"params": {}, "images": {}})
        rec["params"] = {"channel": channel, "threshold": threshold}
        mode = str(threshold).lower() if isinstance(threshold, str) else None
        pooled = None
        if mode == "auto_batch":
            allv = np.concatenate([self.plane(self.images[n], self._resolve_channel(self.images[n], channel))
                                   [self.tissue(self.images[n])][::7] for n in names])
            pooled = self._auto_threshold(first, allv, "area")
        out = []
        for n in names:
            img = self.images[n]
            ch = self._resolve_channel(img, channel)
            x = self.plane(img, ch)
            tis = self.tissue(img)
            v = x[tis]
            if mode in ("auto", "otsu"):
                t, how = (self._auto_threshold(img, v, "area") if len(v) > 10 else float("nan")), "otsu per image"
            elif mode == "auto_batch":
                t, how = pooled, "otsu over all images"
            else:
                try:
                    t, how = float(threshold), "given"
                except (TypeError, ValueError):
                    raise IhcError("threshold is 'auto', 'auto_batch' or a number") from None
            m = (ndi.gaussian_filter(x, 0.7) > t) & tis
            pct = 100.0 * m.sum() / tis.sum() if tis.sum() else float("nan")
            P = f"ihc/{img.name}/{key}"
            prov = {"tool": "ihc_stained_area", "channel": ch, "threshold": t}
            self.store.number(f"{P}/area_pct", pct, "%", f"% of tissue area with {ch} above threshold in {img.name}",
                              prov)
            self.store.number(f"{P}/area_threshold", t, "OD" if img.modality != "fluorescence" else "",
                              f"{ch} area threshold in {img.name}", prov)
            r = {"image": img.name, "sample": img.sample, "channel": ch, "threshold": _r(t), "threshold_how": how,
                 "area_pct": _r(pct, 2), "tissue_px": int(tis.sum()), "in_tissue": _quant(v),
                 "id": f"{P}/area_pct"}
            if img.pixel_size_um:
                a = m.sum() * self._px_area_mm2(img)
                self.store.number(f"{P}/area_mm2", a, "mm2", f"{ch}-stained area in {img.name}", prov)
                r["area_mm2"] = _r(a, 5)
            rec["images"][n] = r
            out.append(r)
            if self.figures:
                self._overlay(img, None, None, f"ihc/{img.name}/fig/{key}_area",
                              f"{ch} above {t:.3g}: {pct:.1f}% of tissue", mask=m, tissue=tis)
        self._record("stained_area", channel=channel, threshold=threshold, images=images, name=name)
        return {"name": key, "images": out}

    # ------------------------------------- channel export, object counts, per-object measurements
    def split_channels(self, images=None, format="tif", previews=True):
        """Write every channel / stain plane as its own file in channels/ (ihc_objects.py)."""
        from . import ihc_objects
        return ihc_objects.split_channels(self, images=images, format=format, previews=previews)

    def count_objects(self, channel, method="threshold", diameter_um=None, diameter_px=None, threshold="auto",
                      min_size_um2=None, max_size_um2=None, within="image", name=None, images=None,
                      object_type=None, second_chromogen=None, classify=None, background_by=None):
        """Count spots (LoG) or blobs (threshold + watershed) in any channel (ihc_objects.py)."""
        from . import ihc_objects
        return ihc_objects.count_objects(self, channel, method=method, diameter_um=diameter_um,
                                         diameter_px=diameter_px, threshold=threshold, min_size_um2=min_size_um2,
                                         max_size_um2=max_size_um2, within=within, name=name, images=images,
                                         object_type=object_type, second_chromogen=second_chromogen,
                                         classify=classify, background_by=background_by)

    def measure_objects(self, objects="nuclei", channels=None, background="percentile", images=None):
        """Per-object morphology and intensities with CTCF (ihc_objects.py)."""
        from . import ihc_objects
        return ihc_objects.measure_objects(self, objects=objects, channels=channels, background=background,
                                           images=images)

    # ===================================================== fluorescence (IF)
    def _raw(self, img: IhcImage, i):
        """Raw channel i as a fraction of the camera range (no background subtraction)."""
        a = img.arr if img.arr.ndim == 3 else img.arr[..., None]
        x = a[..., i].astype(np.float32) / img.vmax
        if img.flat and i in img.flat:
            x = ff.apply(x, img.flat[i], img.dark.get(i, 0.0))
        return x

    def _unclipped(self, img: IhcImage, i):
        """Channel i minus its background, negative values kept (for colocalization statistics)."""
        x = self._raw(img, i)
        bg = (img.fl_bg or {}).get(img.channels[i])
        return x - bg if bg is not None else x

    def _fg_mask(self, img: IhcImage):
        """Pixels with signal in any channel (each channel scaled to its 99.5th percentile, averaged,
        smoothed, above half the Otsu threshold), grown by 3 px. Used where no cells are segmented."""
        if "_fg_raw" in img._planes:
            return img._planes["_fg_raw"]
        planes = [self._raw(img, i) for i in range(len(img.channels))]
        s = np.mean([p / max(float(np.quantile(p, 0.995)), 1e-6) for p in planes], axis=0)
        s = ndi.gaussian_filter(s, 2)
        m = ndi.binary_dilation(s > 0.5 * _otsu(s[::2, ::2].ravel()), iterations=3)
        img._planes["_fg_raw"] = m
        return m

    def _noncell(self, img: IhcImage):
        """(mask of background pixels, how it was defined): outside the segmented cells grown by a
        nucleus diameter when nuclei are segmented, else outside the signal mask."""
        if img.name in self.seg:
            from skimage.segmentation import expand_labels
            d = self.seg[img.name]["median_diameter_px"]
            grow = int(np.ceil(d if np.isfinite(d) else 10))
            m = expand_labels(self.seg[img.name]["labels"], grow) == 0
            if m.mean() >= 0.02:
                return m, f"pixels farther than {grow} px from any nucleus"
        m = ~self._fg_mask(img)
        if m.mean() >= 0.02:
            return m, "pixels outside the signal mask"
        # the field is full of cells: the dimmest 5% of pixels stand in for background
        g = img.gray()
        return g <= np.quantile(g, 0.05), "dimmest 5% of pixels (no cell-free area)"

    def _illum_range(self, img: IhcImage, noncell=None):
        """(% range of brightness across a 4x4 grid of tiles, channel): fluorescence = the 90th percentile of the
        nuclear stain's signal pixels per tile; brightfield = the median of the glass per tile. Flat-field
        corrected when a flat field is set. None when too few tiles qualify."""
        h, w = img.shape
        vals = []
        if img.modality != "fluorescence":
            tis = self.tissue(img)
            gray = self._arr(img).mean(axis=-1) / img.vmax
            for i in range(4):
                for j in range(4):
                    sl = (slice(i * h // 4, (i + 1) * h // 4), slice(j * w // 4, (j + 1) * w // 4))
                    glass = ~tis[sl]
                    if glass.mean() > 0.2:
                        vals.append(float(np.median(gray[sl][glass])))
            ok = len(vals) >= 4
            return (100 * (max(vals) - min(vals)) / max(vals) if ok and max(vals) > 0 else None), "glass"
        if noncell is None:
            noncell, _ = self._noncell(img)
        ch = _nuclear_channel(img)
        raw = self._raw(img, img.channels.index(ch)) if ch in img.channels else img.gray()
        x = raw - float(np.median(raw[noncell]))
        t = 0.5 * _otsu(x[::2, ::2].ravel())
        for i in range(4):
            for j in range(4):
                tile = x[i * h // 4:(i + 1) * h // 4, j * w // 4:(j + 1) * w // 4]
                on = tile[tile > t]
                if on.size >= 0.03 * tile.size:
                    vals.append(float(np.quantile(on, 0.9)))
        rng = 100 * (max(vals) - min(vals)) / max(vals) if len(vals) >= 6 and max(vals) > 0 else None
        return rng, ch

    def _qc_fluor(self, img: IhcImage, P):
        """Per-channel saturation, signal-to-background and uneven illumination of one fluorescence image."""
        noncell, _ = self._noncell(img)
        chans, sat_ch, low_ch = {}, {}, {}
        for i, ch in enumerate(img.channels):
            raw = self._raw(img, i)
            sat = img.saturated(i)
            sig = raw > _otsu(raw[::2, ::2].ravel())
            bg = float(np.median(raw[noncell]))
            p99 = float(np.quantile(raw, 0.99))
            sbr = p99 / max(bg, 0.5 / img.vmax)
            c = {"saturated_pct": _r(100 * sat.mean(), 3),
                 "saturated_pct_of_signal": _r(100 * sat[sig].mean(), 2) if sig.any() else 0.0,
                 "background_median": _r(bg, 4), "p99": _r(p99, 4), "signal_to_background": _r(sbr, 2)}
            chans[ch] = c
            self.store.number(f"{P}/{ch}/saturated_pct", c["saturated_pct"], "%",
                              f"% of {ch} pixels at the camera maximum in {img.name}", {"tool": "ihc_qc"})
            self.store.number(f"{P}/{ch}/signal_to_background", sbr, "",
                              f"{ch} 99th percentile / background median in {img.name}", {"tool": "ihc_qc"})
            if (c["saturated_pct_of_signal"] or 0) > FL_SATURATED_SIGNAL_PCT:
                sat_ch[ch] = c["saturated_pct_of_signal"]
            # in a single-stained control the unstained channels are dark by design
            if sbr < FL_LOW_SBR and not (img.control_channel and ch != img.control_channel and not fl.is_nuclear(ch)):
                low_ch[ch] = _r(sbr, 2)
        out = {"channels": chans}
        if sat_ch:
            self._add(Finding("ihc.channel_saturated", "warn",
                              f"{img.name}: {', '.join(f'{k} ({v}% of its signal pixels)' for k, v in sat_ch.items())} "
                              "at the camera maximum. Saturated pixels hide real intensity differences: mean and "
                              "integrated intensities are underestimated and colocalization leaves those pixels "
                              "out. Re-image at a shorter exposure, or exclude the image from intensity results.",
                              [img.name], {"saturated_pct_of_signal": sat_ch}))
        if low_ch:
            self._add(Finding("ihc.low_signal", "warn",
                              f"{img.name}: low signal-to-background in {low_ch} (99th percentile / background "
                              f"median < {FL_LOW_SBR}). Either no cell expresses the marker or the stain/exposure "
                              "failed; positive calls in this channel rest on noise. Check the positive control.",
                              [img.name], {"signal_to_background": low_ch}))
        rng, ch = self._illum_range(img, noncell)
        out["illumination_range_pct"] = _r(rng, 1)
        out["illumination_channel"] = ch
        if rng is not None:
            self.store.number(f"{P}/illumination_range_pct", rng, "%",
                              f"range of {ch} brightness across the field of {img.name}", {"tool": "ihc_qc"})
        if rng is not None and rng > FL_ILLUM_INFO:
            self._add(Finding("ihc.uneven_illumination", "warn" if rng > FL_ILLUM_WARN else "info",
                              f"{img.name}: {ch} brightness of nuclei varies {rng:.0f}% across the field (uneven "
                              "illumination / vignetting): cells at the dim edges fall below intensity thresholds, "
                              "so positive counts and intensities depend on position. Apply a flat-field "
                              "correction (ihc_flatfield; with flatfield='auto', the default, it is applied before "
                              "segmentation when the batch has >= 8 images per channel), use only the central "
                              "region, or report with a caveat.", [img.name],
                              {"illumination_range_pct": _r(rng, 1), "channel": ch}))
        return out

    def _bleed_through_checks(self, names):
        """Bleed-through from single-stained controls (a stained dye showing up in another channel), or,
        without controls, suspiciously correlated spectral neighbours."""
        fluo = [n for n in names if self.images[n].modality == "fluorescence"]
        if not fluo:
            return []
        recs, flagged = [], []
        ctrls = [n for n in fluo if self.images[n].control_channel]
        for n in ctrls:
            img = self.images[n]
            x = img.control_channel
            ix = img.channels.index(x)
            noncell, _ = self._noncell(img)
            X = self._raw(img, ix)
            X = X - float(np.median(X[noncell]))
            sig = (X > _otsu(X[::2, ::2].ravel())) & ~img.saturated(ix)
            for iy, y in enumerate(img.channels):
                if y == x or fl.is_nuclear(y) or sig.sum() < 50:
                    continue
                Y = self._raw(img, iy)
                Y = Y - float(np.median(Y[noncell]))
                xs, ys = X[sig], Y[sig]
                r = fl.pearson(xs, ys)
                ratio = float((xs * ys).sum() / max((xs * xs).sum(), 1e-12))   # slope through the origin
                nb = any({x, y} == set(p) for p in fl.spectral_neighbours(img.channels))
                rec = {"control": n, "stained": x, "into": y, "pearson_r": _r(r, 3), "ratio": _r(ratio, 3),
                       "spectral_neighbours": nb, "id": f"ihc/{n}/qc/bleed_{x}_into_{y}"}
                self.store.number(rec["id"], ratio, "", f"{y} signal per unit {x} signal in the {x}-only control "
                                  f"{n} (bleed-through ratio)", {"tool": "ihc_qc", "pearson_r": r})
                recs.append(rec)
                if np.isfinite(r) and r > BLEED_R and ratio > BLEED_RATIO:
                    flagged.append(rec)
        if flagged:
            ex = flagged[0]
            self._add(Finding("ihc.bleed_through", "warn",
                              f"bleed-through: in the {ex['stained']}-only control {ex['control']}, {ex['into']} "
                              f"carries {100 * ex['ratio']:.0f}% of the {ex['stained']} signal and follows it pixel by "
                              f"pixel (r = {ex['pearson_r']})" + (f"; also {[(f['stained'], f['into']) for f in flagged[1:]]}"
                                                                  if len(flagged) > 1 else "") +
                              f". {ex['stained']}-bright cells will look {ex['into']}-positive, inflating "
                              f"{ex['into']}+ and double-positive counts and the {ex['stained']}/{ex['into']} "
                              "colocalization. Set the threshold from the control, unmix/compensate, or report with a "
                              "caveat.", sorted({f["control"] for f in flagged}), {"bleed": flagged}))
        elif not ctrls:
            sus = {}
            for n in fluo:
                img = self.images[n]
                fg = self._fg_mask(img)
                for a, b in fl.spectral_neighbours([c for c in img.channels if not fl.is_nuclear(c)]):
                    r = fl.pearson(self._raw(img, img.channels.index(a))[fg], self._raw(img, img.channels.index(b))[fg])
                    if np.isfinite(r) and r > BLEED_SUSPECT_R:
                        sus.setdefault(f"{a}->{b}", {})[n] = _r(r, 3)
            if sus:
                self._add(Finding("ihc.bleed_through_suspected", "info",
                                  f"spectrally neighbouring channels are almost perfectly correlated ({sus}). This is "
                                  "either true colocalization or bleed-through; without single-stained controls it "
                                  "cannot be told apart. Image single-stained controls with the same settings.",
                                  sorted({n for v in sus.values() for n in v}), {"pearson_r": sus}))
        return recs

    def _set_background(self, names, method="percentile", percentile=50, radius_px=None):
        """Per-image, per-channel background subtracted from the fluorescence planes."""
        method = str(method or "percentile").lower()
        if method not in BG_METHODS:
            raise IhcError(f"background is one of {BG_METHODS}")
        percentile = float(50 if percentile is None else percentile)
        if not 0 <= percentile <= 100:
            raise IhcError("background_percentile is between 0 and 100")
        out = {}
        for n in names:
            img = self.images[n]
            if img.modality != "fluorescence":
                raise IhcError(f"{n} is a {img.modality} image; background subtraction here is for fluorescence")
            desc = (method, percentile, radius_px)
            if img.fl_bg_desc != desc:
                bg, how = {}, ""
                if method == "percentile":
                    m, where = self._noncell(img)
                    for i, ch in enumerate(img.channels):
                        bg[ch] = float(np.percentile(self._raw(img, i)[m], percentile))
                    how = f"{percentile:g}th percentile of {where}"
                elif method == "rolling_ball":
                    d = self.seg[n]["median_diameter_px"] if n in self.seg else None
                    rad = float(radius_px) if radius_px else (2.0 * d if d and np.isfinite(d) else 25.0)
                    for i, ch in enumerate(img.channels):
                        bg[ch] = fl.rolling_ball_background(self._raw(img, i), rad)
                    how = f"rolling ball, radius {rad:.0f} px"
                img.fl_bg = bg or None
                img.fl_bg_desc = desc
                img.fl_bg_how = how or "none subtracted"
                img._planes = {}
                for ch, v in bg.items():
                    self.store.number(f"ihc/{n}/intensity/{ch}/background", float(np.mean(v)), "",
                                      f"{ch} background subtracted in {n} ({how}; fraction of the camera range)",
                                      {"tool": "ihc", "method": method})
            out[n] = {"method": getattr(img, "fl_bg_how", "none subtracted"),
                      "per_channel": {ch: _r(float(np.mean(v)), 4) for ch, v in (img.fl_bg or {}).items()}}
        return out

    def _fluor_names(self, images, what):
        names = self._images(images)
        bad = [n for n in names if self.images[n].modality != "fluorescence"]
        if bad:
            raise IhcError(f"{what} is for fluorescence images; {bad} are brightfield (use ihc_positive_cells)")
        return names

    def cell_intensities(self, ring_px=None, ring_um=None, background="percentile", background_percentile=50,
                         rolling_ball_radius_px=None, images=None):
        """Per-cell mean and integrated intensity of every channel in the nucleus, a ring around it and
        the whole cell (nucleus expanded by ring_px without overlapping neighbours)."""
        from skimage.segmentation import expand_labels
        self._need()
        names = self._fluor_names(images, "ihc_cell_intensities")
        missing = [n for n in names if n not in self.seg]
        if missing:
            raise IhcError(f"segment nuclei first (ihc_segment on the nuclear channel, e.g. DAPI); not segmented: {missing}")
        bgres = self._set_background(names, background, background_percentile, rolling_ball_radius_px)
        out = []
        for n in names:
            img = self.images[n]
            seg = self.seg[n]
            if ring_um:
                if not img.pixel_size_um:
                    raise IhcError(f"{n} has no pixel size, so ring_um cannot be converted; give ring_px")
                rp = max(1, int(round(float(ring_um) / img.pixel_size_um)))
            elif ring_px:
                rp = int(ring_px)
            else:
                d = seg["median_diameter_px"]
                rp = max(2, int(round(0.5 * d))) if np.isfinite(d) else 4
            nuc = seg["labels"]
            cell = expand_labels(nuc, rp)
            ring = np.where(nuc > 0, 0, cell)
            idx = seg["objects"]["label"].to_numpy()
            df = seg["objects"][["label", "y", "x"]].copy()
            df["area_nucleus_px"] = ndi.sum(np.ones_like(nuc), nuc, idx) if len(idx) else []
            df["area_cell_px"] = ndi.sum(np.ones_like(cell), cell, idx) if len(idx) else []
            for i, ch in enumerate(img.channels):
                x = self.plane(img, ch)
                sat = img.saturated(i).astype(np.float32)
                for comp, lab in (("nucleus", nuc), ("ring", ring), ("cell", cell)):
                    if len(idx):
                        s = np.asarray(ndi.sum(x, lab, idx), float)
                        a = np.asarray(ndi.sum(np.ones_like(x), lab, idx), float)
                        df[f"{ch}_{comp}_mean"] = np.where(a > 0, s / np.maximum(a, 1), np.nan)
                        df[f"{ch}_{comp}_integrated"] = s
                    else:
                        df[f"{ch}_{comp}_mean"] = []
                        df[f"{ch}_{comp}_integrated"] = []
                df[f"{ch}_saturated_frac"] = np.asarray(ndi.mean(sat, cell, idx), float) if len(idx) else []
            self.cells[n] = {"df": df, "nuc": nuc, "cell": cell, "ring_px": rp, "background": bgres[n]["method"]}
            P = f"ihc/{n}/cells"
            prov = {"tool": "ihc_cell_intensities", "ring_px": rp, "background": bgres[n]["method"]}
            self.store.number(f"{P}/count", len(df), "", f"cells (segmented nuclei) in {n}", prov)
            self.store.table(f"{P}/intensities", df, f"per-cell intensities in {n} (fraction of the camera range, "
                             "background-subtracted; integrated = sum over the pixels)", prov)
            per_ch = {}
            for ch in img.channels:
                per_ch[ch] = {}
                for comp in ("nucleus", "ring", "cell"):
                    v = df[f"{ch}_{comp}_mean"].to_numpy(float) if len(df) else np.array([])
                    med = float(np.nanmedian(v)) if np.isfinite(v).any() else float("nan")
                    self.store.number(f"ihc/{n}/intensity/{ch}/{comp}_mean_median", med, "",
                                      f"median over cells of the mean {ch} intensity in the {comp} in {n}", prov)
                    per_ch[ch][comp] = _quant(v, 4)
            out.append({"image": n, "sample": img.sample, "cells": len(df), "ring_px": rp,
                        "ring_um": _r(rp * img.pixel_size_um, 2) if img.pixel_size_um else None,
                        "background": bgres[n], "cell_mean_quantiles": {c: v["cell"] for c, v in per_ch.items()},
                        "nucleus_mean_quantiles": {c: v["nucleus"] for c, v in per_ch.items()},
                        "ids": {"count": f"{P}/count", "table": f"{P}/intensities",
                                "median": f"ihc/{n}/intensity/<channel>/<nucleus|ring|cell>_mean_median"}})
        self._record("cell_intensities", ring_px=ring_px, ring_um=ring_um, background=background,
                     background_percentile=background_percentile, rolling_ball_radius_px=rolling_ball_radius_px,
                     images=images)
        return {"images": out, "intensity_scale": "fraction of the camera range (x 2^bits-1 = raw counts), "
                "background-subtracted", "columns": "per channel: <ch>_<nucleus|ring|cell>_<mean|integrated>, "
                "<ch>_saturated_frac"}

    def positive_combinations(self, markers, threshold="auto", compartment="cell", measure="mean",
                              combinations=None, density_area="image", images=None):
        """Call each cell positive/negative for each marker, then count marker combinations."""
        self._need()
        names = self._fluor_names(images, "ihc_positive_combinations")
        if not markers:
            raise IhcError("give markers, e.g. ['GFP', 'RFP']")
        markers = _maybe_json(markers)
        markers = [markers] if isinstance(markers, str) else list(markers)
        threshold, compartment, combinations = (_maybe_json(x) for x in (threshold, compartment, combinations))
        missing = [n for n in names if n not in self.cells]
        if missing:
            raise IhcError(f"measure cells first (ihc_cell_intensities); not measured: {missing}")
        measure = str(measure).lower()
        if measure not in ("mean", "integrated"):
            raise IhcError("measure is 'mean' or 'integrated'")
        if density_area not in ("image", "tissue"):
            raise IhcError("density_area is 'image' (the imaged field) or 'tissue'")
        first = self.images[names[0]]
        mk = [self._resolve_channel(first, m) for m in markers]
        if len(set(mk)) < len(mk):
            raise IhcError(f"markers {markers} name the same channel twice")
        comp = {m: (compartment.get(orig, compartment.get(m, "cell")) if isinstance(compartment, dict)
                    else compartment) for orig, m in zip(markers, mk)}
        for c in comp.values():
            if c not in ("nucleus", "ring", "cell"):
                raise IhcError("compartment is 'nucleus', 'ring' or 'cell' (or {marker: compartment})")
        if isinstance(threshold, dict) and not any(_norm_key(k) in {_norm_key(x) for x in list(markers) + mk}
                                                   for k in threshold):
            raise IhcError(f"threshold {threshold}: give it per marker ({markers}), e.g. {{\"{markers[0]}\": 0.1}} or "
                           f"{{\"{markers[0]}\": {{\"<sample>\": 0.1, \"*\": \"auto_batch\"}}}}")
        th = {m: (_lookup(threshold, orig, m) if isinstance(threshold, dict) else threshold)
              for orig, m in zip(markers, mk)}
        combos = self._combo_list(mk, combinations)
        vals = {}
        for n in names:
            img = self.images[n]
            for m in mk:
                if self._resolve_channel(img, m) != m:
                    raise IhcError(f"{n} has no channel {m!r}; channels are {img.channels}")
            df = self.cells[n]["df"]
            vals[n] = {m: df[f"{m}_{comp[m]}_{measure}"].to_numpy(float) for m in mk}
        pooled = {}
        for m in mk:
            if any(str(_spec_for(th[m], self.images[n])).lower() == "auto_batch" for n in names):
                allv = np.concatenate([vals[n][m] for n in names])
                allv = allv[np.isfinite(allv)]
                pooled[m] = self._auto_threshold(first, allv, "objects") if len(allv) >= 2 else float("nan")
        key = "+".join(mk)
        rec = self.combos.setdefault(key, {"params": {}, "images": {}})
        rec["params"] = {"markers": mk, "threshold": th, "compartment": comp, "measure": measure,
                         "combinations": [c["id"] for c in combos], "density_area": density_area}
        out = []
        for n in names:
            img = self.images[n]
            calls, thr = {}, {}
            for m in mk:
                v = vals[n][m]
                t, how = self._marker_threshold(img, v, _spec_for(th[m], img), pooled.get(m), m)
                thr[m] = (t, how)
                calls[m] = np.where(np.isfinite(v), v > t, False) if np.isfinite(t) else np.zeros(len(v), bool)
            rec["images"][n] = self._combo_one(img, mk, comp, measure, vals[n], calls, thr, combos, density_area)
            out.append(rec["images"][n])
        self._record("positive_combinations", markers=markers, threshold=threshold, compartment=compartment,
                     measure=measure, combinations=combinations, density_area=density_area, images=images)
        return {"markers": mk, "populations": [f"{m}_pos" for m in mk] + [c["id"] for c in combos if len(c["signs"]) > 1],
                "images": out, "id_pattern": "ihc/<image>/<population>/count|pct_of_cells|density_per_mm2"}

    def _marker_threshold(self, img, v, mode, pooled, m):
        fv = v[np.isfinite(v)]
        s = str(mode).lower() if isinstance(mode, str) else None
        if s in ("auto", "otsu"):
            return (self._auto_threshold(img, fv, "objects") if len(fv) >= 2 else float("nan")), "isodata per image"
        if s == "auto_batch":
            return pooled, "isodata over all images"
        if s == "valley":
            vb = _valley(fv) if len(fv) >= 10 else None
            if vb is None:
                raise IhcError(f"{img.name}: the {m} distribution has no valley; use 'auto' or a number")
            return vb[0], f"density valley (depth {vb[1]:.2f})"
        try:
            return float(mode), "given"
        except (TypeError, ValueError):
            raise IhcError("threshold is 'auto', 'auto_batch', 'valley', a number, or {marker: one of these}") from None

    @staticmethod
    def _combo_list(mk, combinations):
        """[{id, signs: {marker: bool}, label}]: the given combinations (strings like 'GFP+ RFP-'), else
        every +/- combination of up to 3 markers (with more markers: each pair double-positive)."""
        out = []
        if combinations:
            for c in ([combinations] if isinstance(combinations, str) else combinations):
                signs = _parse_combo(c, mk)
                out.append(signs)
        elif len(mk) <= 3:
            import itertools
            for bits in itertools.product([True, False], repeat=len(mk)):
                out.append(dict(zip(mk, bits)))
        else:
            import itertools
            out = [{a: True, b: True} for a, b in itertools.combinations(mk, 2)]
        res = []
        for signs in out:
            ordered = {m: signs[m] for m in mk if m in signs}
            cid = "_".join(f"{m}_{'pos' if s else 'neg'}" for m, s in ordered.items())
            res.append({"id": clean_id_part(cid).lower(), "signs": ordered,
                        "label": " ".join(f"{m.upper()}{'+' if s else '-'}" for m, s in ordered.items())})
        return res

    def _combo_one(self, img, mk, comp, measure, vals, calls, thr, combos, density_area):
        n_cells = len(next(iter(vals.values()))) if vals else 0
        area = None
        if img.pixel_size_um:
            px = self.tissue(img).sum() if density_area == "tissue" else img.shape[0] * img.shape[1]
            area = px * self._px_area_mm2(img)
        prov = {"tool": "ihc_positive_combinations", "measure": measure, "density_area": density_area}
        r = {"image": img.name, "sample": img.sample, "cells": n_cells, "markers": {}, "combinations": {}}
        if area:
            r["area_mm2"] = _r(area, 5)
        seg = self.seg[img.name]

        def store_pop(pop, mask, label, extra):
            k = int(mask.sum())
            pct = 100.0 * k / n_cells if n_cells else float("nan")
            P = f"ihc/{img.name}/{pop}"
            p = {**prov, **extra}
            self.store.number(f"{P}/count", k, "", f"{label} cells in {img.name}", p)
            self.store.number(f"{P}/pct_of_cells", pct, "%", f"{label} cells as % of all cells in {img.name}", p)
            d = {"count": k, "pct_of_cells": _r(pct, 2), "ids": {"count": f"{P}/count", "pct": f"{P}/pct_of_cells"}}
            if area:
                self.store.number(f"{P}/density_per_mm2", k / area, "per mm2",
                                  f"{label} cells per mm^2 of {'tissue' if density_area == 'tissue' else 'imaged field'} "
                                  f"in {img.name}", p)
                d["density_per_mm2"] = _r(k / area, 1)
                d["ids"]["density"] = f"{P}/density_per_mm2"
            return d

        for m in mk:
            t, how = thr[m]
            v = vals[m]
            d = store_pop(f"{m}_pos", calls[m], f"{m.upper()}+", {"channel": m, "compartment": comp[m], "threshold": t})
            self.store.number(f"ihc/{img.name}/{m}_pos/threshold", t, "",
                              f"{m} positive threshold ({comp[m]} {measure}) in {img.name}", {**prov, "how": how})
            fv = v[np.isfinite(v)]
            d.update({"threshold": _r(t, 4), "threshold_how": how, "compartment": comp[m],
                      "per_cell": _quant(fv, 4), **(_split_quality(fv, t) if np.isfinite(t) and len(fv) else {})})
            r["markers"][m] = d
            if d.get("ashman_d") is not None and d["ashman_d"] < 2 and 2 <= d["count"] <= n_cells - 2:
                self._add(Finding("ihc.weak_positive_split", "info",
                                  f"{img.name}: {m}+ and {m}- cells are not cleanly separated (Ashman's D "
                                  f"{d['ashman_d']}, {d['pct_within_20pct_of_threshold']}% of cells within 20% of the "
                                  f"threshold {t:.3g}); % positive depends on the threshold.", [img.name],
                                  {"population": f"{m}_pos", "ashman_d": d["ashman_d"]}))
        obj = seg["objects"][["label", "y", "x"]].copy()
        for m in mk:
            obj[f"{m}_{comp[m]}_{measure}"] = vals[m]
            obj[f"{m}_pos"] = calls[m]
        labels = np.array([" ".join(f"{m.upper()}{'+' if calls[m][i] else '-'}" for m in mk) for i in range(n_cells)],
                          dtype=object)
        obj["phenotype"] = labels
        for c in combos:
            mask = np.ones(n_cells, bool)
            for m, s in c["signs"].items():
                mask &= calls[m] if s else ~calls[m]
            if len(c["signs"]) == 1:
                continue        # single-marker populations are stored above
            d = store_pop(c["id"], mask, c["label"], {"combination": c["label"]})
            # share of each marker's positives in this combination (e.g. % of GFP+ cells that are RFP+)
            for m, s in c["signs"].items():
                if s:
                    k_m = int(calls[m].sum())
                    v = 100.0 * d["count"] / k_m if k_m else float("nan")
                    self.store.number(f"ihc/{img.name}/{c['id']}/pct_of_{m}_pos", v, "%",
                                      f"{c['label']} as % of {m.upper()}+ cells in {img.name}", prov)
                    d[f"pct_of_{m}_pos"] = _r(v, 2)
            r["combinations"][c["id"]] = {"label": c["label"], **d}
        self.store.table(f"ihc/{img.name}/combos/objects", obj, f"per-cell marker calls in {img.name}", prov)
        if self.figures:
            for m in mk:
                self._overlay(img, seg["labels"], seg["objects"]["label"].to_numpy()[calls[m]],
                              f"ihc/{img.name}/fig/{m}_pos", f"{m}+: {int(calls[m].sum())}/{n_cells} cells", channel=m)
        return r

    def colocalization(self, channel_a, channel_b, threshold="costes", region="auto", per_cell=False,
                       background="percentile", background_percentile=50, rolling_ball_radius_px=None, images=None):
        """Pearson's r and Manders' M1/M2 of two channels per image (and per cell), saturated pixels out."""
        from skimage.segmentation import expand_labels
        self._need()
        names = self._fluor_names(images, "ihc_colocalization")
        first = self.images[names[0]]
        a, b = self._resolve_channel(first, channel_a), self._resolve_channel(first, channel_b)
        if a == b:
            raise IhcError("give two different channels")
        threshold = _maybe_json(threshold)
        region = str(region).lower()
        if region not in ("auto", "cells", "nuclei", "foreground", "image"):
            raise IhcError("region is 'auto', 'cells', 'nuclei', 'foreground' or 'image'")
        if isinstance(threshold, str) and threshold.lower() not in ("costes", "otsu"):
            try:
                threshold = float(threshold)
            except ValueError:
                raise IhcError("threshold is 'costes', 'otsu', a number, or [threshold_a, threshold_b]") from None
        bgres = self._set_background(names, background, background_percentile, rolling_ball_radius_px)
        pair = f"{a}_{b}"
        rec = self.coloc.setdefault(pair, {"params": {}, "images": {}})
        rec["params"] = {"channel_a": a, "channel_b": b, "threshold": threshold, "region": region,
                         "per_cell": per_cell}
        out, costes_failed, sat_heavy = [], {}, {}
        for n in names:
            img = self.images[n]
            ia, ib = img.channels.index(self._resolve_channel(img, a)), img.channels.index(self._resolve_channel(img, b))
            # background-subtracted but NOT clipped at zero: clipping piles background pixels up at 0 in
            # both channels, which keeps the Costes 'below threshold' set correlated down to zero
            A, B = self._unclipped(img, ia), self._unclipped(img, ib)
            # the region the statistics run over
            cell_lab = None
            reg = region
            if reg == "auto":
                reg = "cells" if (n in self.cells or n in self.seg) else "foreground"
            if reg == "cells":
                if n in self.cells:
                    cell_lab = self.cells[n]["cell"]
                elif n in self.seg:
                    d = self.seg[n]["median_diameter_px"]
                    cell_lab = expand_labels(self.seg[n]["labels"], max(2, int(round(0.5 * d))) if np.isfinite(d) else 4)
                else:
                    raise IhcError(f"{n}: region 'cells' needs ihc_segment (or ihc_cell_intensities) first")
                mask = cell_lab > 0
            elif reg == "nuclei":
                if n not in self.seg:
                    raise IhcError(f"{n}: region 'nuclei' needs ihc_segment first")
                cell_lab = self.seg[n]["labels"]
                mask = cell_lab > 0
            elif reg == "foreground":
                mask = self._fg_mask(img)
            else:
                mask = np.ones(img.shape, bool)
            sat = img.saturated(ia) | img.saturated(ib)
            n_region = int(mask.sum())
            use = mask & ~sat
            sat_pct = 100.0 * (mask & sat).sum() / max(n_region, 1)
            av, bv = A[use].astype(float), B[use].astype(float)
            r_p = fl.pearson(av, bv)
            info = {}
            # noise floor: 3 robust SDs of each channel in the background. Costes thresholds can land at
            # the noise level (blur tails of co-expressing cells keep the dim pixels correlated); a
            # threshold there lets noise in single-positive cells count as colocalized signal.
            bgm, _ = self._noncell(img)
            fa, fb = (NOISE_SD_FLOOR * _robust_sd(X[bgm]) for X in (A, B))
            if isinstance(threshold, str) and threshold.lower() == "costes":
                ta, tb, info = fl.costes_threshold(av, bv)
                how = "Costes"
                if ta is None:
                    ta, tb = fa, fb
                    how = (f"{NOISE_SD_FLOOR:g} x background noise SD per channel (Costes did not apply: "
                           f"{info.get('reason')})")
                    costes_failed[n] = info.get("reason")
                elif ta < fa or tb < fb:
                    how = f"Costes, raised to {NOISE_SD_FLOOR:g} x background noise SD where lower " \
                          f"(Costes gave {ta:.4g} / {tb:.4g})"
                    ta, tb = max(ta, fa), max(tb, fb)
            elif isinstance(threshold, str):
                ta, tb, how = _otsu(av), _otsu(bv), "Otsu per channel"
            elif isinstance(threshold, (list, tuple)):
                ta, tb, how = float(threshold[0]), float(threshold[1]), "given"
            else:
                ta = tb = float(threshold)
                how = "given"
            m1, m2 = fl.manders(av, bv, ta, tb)
            P = f"ihc/{n}/coloc/{pair}"
            prov = {"tool": "ihc_colocalization", "region": reg, "threshold_how": how, "background": bgres[n]["method"]}
            for k, v, u in (("pearson", r_p, ""), ("manders_m1", m1, ""), ("manders_m2", m2, ""),
                            ("threshold_a", ta, ""), ("threshold_b", tb, ""), ("n_pixels", len(av), ""),
                            ("saturated_pct_excluded", sat_pct, "%")):
                self.store.number(f"{P}/{k}", v, u, f"{k} of {a} vs {b} in {n} ({reg}; {how})", prov)
            res = {"image": n, "sample": img.sample, "region": reg, "pearson": _r(r_p, 4), "manders_m1": _r(m1, 4),
                   "manders_m2": _r(m2, 4), "threshold_a": _r(ta, 4), "threshold_b": _r(tb, 4),
                   "threshold_how": how, "n_pixels": len(av), "saturated_pct_excluded": _r(sat_pct, 2),
                   "m1_means": f"fraction of {a} signal (above its threshold) where {b} is above its threshold",
                   "ids": {"pearson": f"{P}/pearson", "m1": f"{P}/manders_m1", "m2": f"{P}/manders_m2"}}
            if sat_pct > COLOC_SATURATED_WARN_PCT:
                sat_heavy[n] = _r(sat_pct, 1)
            if per_cell:
                if cell_lab is None:
                    if n not in self.seg:
                        raise IhcError(f"{n}: per-cell colocalization needs ihc_segment first")
                    cell_lab = self.cells[n]["cell"] if n in self.cells else self.seg[n]["labels"]
                res.update(self._coloc_cells(img, pair, A, B, sat, cell_lab, ta, tb, prov))
            rec["images"][n] = res
            out.append(res)
        if costes_failed:
            self._add(Finding("ihc.costes_failed", "info",
                              f"the Costes threshold could not be found for {a}/{b} in {list(costes_failed)} "
                              f"({next(iter(costes_failed.values()))}); thresholds of {NOISE_SD_FLOOR:g} background noise SDs "
                              "per channel were used for Manders' coefficients there.", list(costes_failed), {"reasons": costes_failed}))
        if sat_heavy:
            self._add(Finding("ihc.coloc_saturation", "warn",
                              f"{a}/{b} colocalization: {sat_heavy} % of the region's pixels are saturated in one of the "
                              "channels and were left out; the brightest structures are missing from r and M1/M2.",
                              list(sat_heavy), {"saturated_pct": sat_heavy, "pair": pair}))
        self._record("colocalization", channel_a=channel_a, channel_b=channel_b, threshold=threshold, region=region,
                     per_cell=per_cell, background=background, background_percentile=background_percentile,
                     rolling_ball_radius_px=rolling_ball_radius_px, images=images)
        return {"pair": pair, "images": out,
                "notes": "Pearson's r over the region's unsaturated pixels; M1 = share of channel_a signal above "
                         "its threshold that lies where channel_b is above its threshold; M2 the reverse",
                "id_pattern": f"ihc/<image>/coloc/{pair}/pearson|manders_m1|manders_m2"}

    def _coloc_cells(self, img, pair, A, B, sat, lab, ta, tb, prov):
        rows = []
        for i, sl in enumerate(ndi.find_objects(lab)):
            if sl is None:
                continue
            k = i + 1
            m = (lab[sl] == k) & ~sat[sl]
            av, bv = A[sl][m].astype(float), B[sl][m].astype(float)
            m1, m2 = fl.manders(av, bv, ta, tb)
            rows.append({"label": k, "n_pixels": int(m.sum()), "pearson": fl.pearson(av, bv),
                         "manders_m1": m1, "manders_m2": m2})
        df = pd.DataFrame(rows, columns=["label", "n_pixels", "pearson", "manders_m1", "manders_m2"])
        P = f"ihc/{img.name}/coloc/{pair}"
        self.store.table(f"{P}/cells", df, f"per-cell colocalization {pair} in {img.name}", prov)
        med = float(df["pearson"].median()) if len(df) and df["pearson"].notna().any() else float("nan")
        self.store.number(f"{P}/per_cell_pearson_median", med, "", f"median per-cell Pearson's r ({pair}) in {img.name}",
                          prov)
        self.store.number(f"{P}/per_cell_n", len(df), "", f"cells with per-cell colocalization in {img.name}", prov)
        return {"per_cell": {"cells": len(df), "pearson_median": _r(med, 4), "pearson": _quant(df["pearson"], 3),
                             "table": f"{P}/cells"}}

    # ------------------------------------------------ translocation (IF)
    def translocation(self, channel, nucleus_shrink_px=1, gap_px=1, ring_px=None, ring_um=None, background="none",
                      background_percentile=50, min_cyto_px=8, images=None, cytoplasm="ring", cell_channel=None):
        """Nuclear/cytoplasmic ratio of one channel per cell (the standard translocation readout, as
        CellProfiler's MeasureObjectIntensity + CalculateMath): mean intensity in the nucleus (shrunk by
        nucleus_shrink_px so the blurred edge does not count) over the mean in the cytoplasm, on flat-field
        corrected images. cytoplasm 'ring': from gap_px to gap_px + ring width outside the nucleus, not overlapping
        neighbours; 'cell': the whole cell (propagated from each nucleus over the thresholded cell signal, as
        CellProfiler's IdentifySecondaryObjects) minus the nucleus grown by gap_px. Per image: the median (and
        mean) of the per-cell ratios and the median nuclear fraction."""
        from skimage.segmentation import expand_labels, find_boundaries
        self._need()
        cytoplasm = str(cytoplasm or "ring").lower()
        cytoplasm = {"whole_cell": "cell", "cells": "cell", "propagated": "cell", "propagate": "cell"}.get(cytoplasm,
                                                                                                         cytoplasm)
        if cytoplasm not in TRANSLOC_CYTO:
            raise IhcError(f"cytoplasm is 'ring' (a band around each nucleus) or 'cell' (the propagated whole cell "
                           f"minus the nucleus), not {cytoplasm!r}")
        names = self._fluor_names(images, "ihc_translocation")
        missing = [n for n in names if n not in self.seg]
        if missing:
            raise IhcError(f"segment nuclei first (ihc_segment on the nuclear channel); not segmented: {missing}")
        background = str(background or "none").lower()
        if background not in TRANSLOC_BG:
            raise IhcError(f"background is one of {TRANSLOC_BG}")
        first = self.images[names[0]]
        ch0 = self._resolve_channel(first, channel)
        if ch0 == "sum":
            raise IhcError("give one marker channel, e.g. 'GFP'")
        rec = self.transloc.setdefault(ch0, {"params": {}, "images": {}})
        out, dropped, neg_cyto = [], {}, {}
        for n in names:
            img = self.images[n]
            ch = self._resolve_channel(img, channel)
            ci = img.channels.index(ch)
            seg = self.seg[n]
            d = seg["median_diameter_px"]
            if ring_um:
                if not img.pixel_size_um:
                    raise IhcError(f"{n} has no pixel size, so ring_um cannot be converted; give ring_px")
                w = max(1, int(round(float(ring_um) / img.pixel_size_um)))
            elif ring_px:
                w = int(ring_px)
            else:
                w = max(2, int(round(0.5 * d))) if np.isfinite(d) else 4
            g = max(0, int(gap_px or 0))
            nuc = seg["labels"]
            core = nuc.copy()
            for _ in range(max(0, int(nucleus_shrink_px or 0))):
                core = np.where(find_boundaries(core, mode="inner"), 0, core)
            inner = expand_labels(nuc, g) if g else nuc
            cell_how = None
            ring_alt = None
            if cytoplasm == "cell":
                cells, cell_how = self._propagated_cells(img, nuc, d, seg["channel"], cell_channel)
                ring = np.where(inner > 0, 0, cells)
                outer = cells
                ring_alt = np.where(inner > 0, 0, expand_labels(nuc, g + w))   # the default ring, for comparison
            else:
                ring = np.where(inner > 0, 0, expand_labels(nuc, g + w))
                outer = expand_labels(nuc, g + w)
            x = self._raw(img, ci)
            bg = 0.0
            if background == "percentile":
                nonc, _ = self._noncell(img)
                bg = float(np.percentile(x[nonc], float(background_percentile)))
                x = x - bg
            idx = seg["objects"]["label"].to_numpy()
            ones = np.ones_like(x)
            if len(idx):
                a_core = np.asarray(ndi.sum(ones, core, idx), float)
                a_nuc = np.asarray(ndi.sum(ones, nuc, idx), float)
                s_core = np.asarray(ndi.sum(x, core, idx), float)
                s_nuc = np.asarray(ndi.sum(x, nuc, idx), float)
                # a nucleus too small to shrink keeps its full area
                nm = np.where(a_core > 0, s_core / np.maximum(a_core, 1), s_nuc / np.maximum(a_nuc, 1))
                a_ring = np.asarray(ndi.sum(ones, ring, idx), float)
                cm = np.where(a_ring > 0, np.asarray(ndi.sum(x, ring, idx), float) / np.maximum(a_ring, 1), np.nan)
                sat = np.asarray(ndi.mean(img.saturated(ci).astype(np.float32), outer, idx), float)
            else:
                nm = cm = a_ring = sat = np.array([])
            ok = (a_ring >= int(min_cyto_px)) & np.isfinite(cm) & (cm > 0) & (sat <= 0.05)
            ratio = np.where(ok, nm / np.where(cm > 0, cm, np.nan), np.nan)
            ring_med = None
            if ring_alt is not None and len(idx):
                a_alt = np.asarray(ndi.sum(ones, ring_alt, idx), float)
                c_alt = np.where(a_alt > 0, np.asarray(ndi.sum(x, ring_alt, idx), float) / np.maximum(a_alt, 1),
                                 np.nan)
                ok_alt = (a_alt >= int(min_cyto_px)) & np.isfinite(c_alt) & (c_alt > 0) & (sat <= 0.05)
                ring_med = float(np.median(nm[ok_alt] / c_alt[ok_alt])) if ok_alt.any() else float("nan")
            frac = np.where(ok, nm / np.where(nm + cm > 0, nm + cm, np.nan), np.nan)
            df = seg["objects"][["label", "y", "x"]].copy()
            df[f"{ch}_nucleus_mean"] = nm
            df[f"{ch}_cytoplasm_mean"] = cm
            df["cytoplasm_px"] = a_ring
            df["saturated_frac"] = sat
            df["nuc_cyto_ratio"] = ratio
            df["log2_ratio"] = np.log2(np.where(ratio > 0, ratio, np.nan))
            df["nuclear_fraction"] = frac
            df["measured"] = ok
            k = int(ok.sum())
            rv, fv = ratio[ok], frac[ok]
            med = float(np.median(rv)) if k else float("nan")
            mean = float(np.mean(rv)) if k else float("nan")
            fmed = float(np.median(fv)) if k else float("nan")
            enr = 100.0 * float((rv > 1).mean()) if k else float("nan")
            P = f"ihc/{n}/translocation/{clean_id_part(ch)}"
            prov = {"tool": "ihc_translocation", "channel": ch, "cytoplasm": cytoplasm, "ring_px": w, "gap_px": g,
                    "nucleus_shrink_px": nucleus_shrink_px, "background": background,
                    "flatfield": bool(img.flat)}
            for key, v, u, lab in (("ratio_median", med, "", "median over cells of nuclear / cytoplasmic mean"),
                                   ("ratio_mean", mean, "", "mean over cells of nuclear / cytoplasmic mean"),
                                   ("nuclear_fraction_median", fmed, "", "median over cells of nucleus / (nucleus + "
                                    "cytoplasm) mean"),
                                   ("pct_nuclear_enriched", enr, "%", "% of cells with nuclear > cytoplasmic mean"),
                                   ("cells_measured", k, "", "cells with a measurable cytoplasm ring")):
                self.store.number(f"{P}/{key}", v, u, f"{lab} of {ch} in {n}", prov)
            if ring_med is not None:
                self.store.number(f"{P}/ratio_median_ring", ring_med, "",
                                  f"median over cells of nuclear / cytoplasmic mean of {ch} in {n} with a {w} px ring "
                                  "as the cytoplasm (for comparison with the whole-cell ratio)", {**prov, "ring_px": w})
            self.store.table(f"{P}/cells", df, f"per-cell nuclear/cytoplasmic {ch} in {n}", prov)
            if len(idx) and k < 0.8 * len(idx):
                dropped[n] = len(idx) - k
            if background == "percentile" and len(idx) and (cm <= 0).mean() > 0.1:
                neg_cyto[n] = _r(100 * float((cm <= 0).mean()), 1)
            r = {"image": n, "sample": img.sample, "channel": ch, "cells": int(len(idx)), "cells_measured": k,
                 "ratio_median": _r(med, 4), "ratio_mean": _r(mean, 4), "nuclear_fraction_median": _r(fmed, 4),
                 "pct_nuclear_enriched": _r(enr, 2), "cytoplasm": cytoplasm,
                 **({"ring_px": w} if cytoplasm == "ring" else {"cell_mask": cell_how}), "gap_px": g,
                 "background": background,
                 "background_value": _r(bg, 5), "flatfield": bool(img.flat),
                 "ratio_quantiles": _quant(rv, 3),
                 **({"ratio_median_ring": _r(ring_med, 4), "ring_px_compared": w} if ring_med is not None else {}),
                 "ids": {"ratio": f"{P}/ratio_median", "mean": f"{P}/ratio_mean", "table": f"{P}/cells"}}
            rec["images"][n] = r
            out.append(r)
        rec["params"] = {"channel": ch0, "nucleus_shrink_px": nucleus_shrink_px, "gap_px": gap_px, "ring_px": ring_px,
                         "ring_um": ring_um, "background": background, "cytoplasm": cytoplasm,
                         "cell_channel": cell_channel}
        if dropped:
            self._add(Finding("ihc.translocation_cells_dropped", "info",
                              f"{ch0} nuclear/cytoplasmic ratio: in {len(dropped)} image(s) more than 20% of cells had "
                              f"no usable cytoplasm ring (fewer than {min_cyto_px} px, crowded by neighbours, or "
                              f"saturated) and are left out of the ratio (e.g. {next(iter(dropped.items()))}).",
                              list(dropped), {"dropped_cells": dropped}))
        self.findings = [f for f in self.findings if not (f.code == "ihc.whole_cell_ratio"
                                                          and set(map(str, f.samples)) <= set(names))]
        if cytoplasm == "cell":
            cmp_ = {r["image"]: (r["ratio_median"], r.get("ratio_median_ring")) for r in out}
            ex = list(cmp_.items())[:3]
            no_stain = not cell_channel
            self._add(Finding("ihc.whole_cell_ratio", "warn" if no_stain else "info",
                              f"{ch0} nuclear/cytoplasmic ratio with cytoplasm='cell': the cytoplasm is the whole "
                              "propagated cell minus the nucleus"
                              + (" and the cell outline comes from the mean of the other channels, not a cell "
                                 "stain (give cell_channel, a membrane/actin/cytoplasmic stain, or use the ring)"
                                 if no_stain else f" (cell outline from {cell_channel})")
                              + ". It averages the far cytoplasm with the region next to the nucleus, where a ring "
                              "samples only the latter, so the two give different ratios: median whole-cell vs ring "
                              "ratio " + ", ".join(f"{k}: {a} vs {b}" for k, (a, b) in ex)
                              + ". Say which cytoplasm the numbers use (the sheet's, or CellProfiler's Cytoplasm = "
                              "Cells - Nuclei when comparing with such a pipeline).", list(cmp_),
                              {"cell_channel": cell_channel, "ratio_cell_vs_ring": {k: list(v) for k, v in cmp_.items()},
                               "ring_px": rec["params"].get("ring_px")}))
        if neg_cyto:
            self._add(Finding("ihc.translocation_background_floor", "warn",
                              f"after background subtraction the cytoplasm of many cells is at or below zero "
                              f"({neg_cyto} % of cells), so their ratio is undefined and the rest are inflated. Use "
                              "background='none' (the standard for ratios on flat-field corrected images).",
                              list(neg_cyto), {"pct_cells_cytoplasm_le_0": neg_cyto}))
        self._record("translocation", channel=channel, nucleus_shrink_px=nucleus_shrink_px, gap_px=gap_px,
                     ring_px=ring_px, ring_um=ring_um, background=background,
                     background_percentile=background_percentile, min_cyto_px=min_cyto_px, images=images,
                     cytoplasm=cytoplasm, cell_channel=cell_channel)
        border = all("border_excluded" in self.seg[n] for n in names)
        return {"channel": ch0, "images": out,
                "comparability": _transloc_note(border, cytoplasm, cell_channel),
                "readout": f"{ch0}_nuc_cyto_ratio (per image: median over cells of nuclear / cytoplasmic mean)",
                "id_pattern": f"ihc/<image>/translocation/{clean_id_part(ch0)}/ratio_median|ratio_mean|"
                              "nuclear_fraction_median|pct_nuclear_enriched"}

    def _propagated_cells(self, img, nuc, d, nuc_channel, cell_channel=None):
        """Whole cells grown from the nuclei: watershed on the gradient of the cell signal, seeded by the nuclei and
        limited to the cell area (minimum cross-entropy threshold, as CellProfiler; it keeps the dim edges of the
        cytoplasm) and to 3 nucleus diameters from the nucleus (CellProfiler's propagation, without its regularization).
        The cell signal is cell_channel, else the mean of the other channels, each scaled to its 99th
        percentile. Returns (labels with the nucleus labels, description)."""
        from skimage.filters import sobel
        from skimage.segmentation import expand_labels, watershed
        if cell_channel:
            ch = self._resolve_channel(img, cell_channel)
            p = self.plane(img, ch).astype(np.float32)
            how = f"{ch} signal"
        else:
            others = [c for c in img.channels if c != nuc_channel] or list(img.channels)
            p = np.zeros(img.shape, np.float32)
            for c in others:
                q = self.plane(img, c).astype(np.float32)
                p += q / max(float(np.percentile(q, 99)), 1e-9)
            p /= len(others)
            how = f"mean of {others} (each scaled to its 99th percentile)"
        # cell area: minimum cross-entropy (Li) threshold, CellProfiler's usual choice for whole cells: it keeps
        # the dim edges of the cytoplasm (Otsu, or halfway to it, keeps only the bright perinuclear part, and the
        # cytoplasm mean runs high)
        from skimage.filters import threshold_li
        ps = ndi.gaussian_filter(p, 1.0)
        t = float(threshold_li(ps[::2, ::2]))
        dmax = max(3, int(round(3 * d))) if np.isfinite(d) else 30
        mask = ((ps > t) | (nuc > 0)) & (expand_labels(nuc, dmax) > 0)
        cells = watershed(sobel(ps), nuc, mask=mask)
        return cells, (f"propagated from the nuclei over the {how} above {t:.4g} (minimum cross-entropy), at most "
                       f"{dmax} px from the nucleus")

    def _readout_column(self, readout, df):
        r = str(readout).strip()
        if r in df.columns:
            return r
        if r.lower() in ("translocation", "nuc_cyto_ratio", "ratio") and self.transloc:
            return f"{next(reversed(self.transloc))}_nuc_cyto_ratio"
        if self.images:
            try:
                ch = self._resolve_channel(next(iter(self.images.values())), r)
                if f"{ch}_nuc_cyto_ratio" in df.columns:
                    return f"{ch}_nuc_cyto_ratio"
            except IhcError:
                pass
        cols = [c for c in df.columns if c not in ("image", "sample", "file", "excluded", "pixel_size_um")]
        raise IhcError(f"no readout {readout!r}; per-image readouts are {cols}")

    def zprime(self, readout, positive, negative, per="sample", excluded=None):
        """Z'-factor of a screening plate from the positive and negative control wells (samples, or images):
        per-well value = the mean of the readout over the well's images."""
        import fnmatch
        self._need()
        if per not in ("sample", "image"):
            raise IhcError("per is 'sample' (well) or 'image'")
        positive, negative = _maybe_json(positive), _maybe_json(negative)
        positive = [positive] if isinstance(positive, str) else list(positive or [])
        negative = [negative] if isinstance(negative, str) else list(negative or [])
        if not positive or not negative:
            raise IhcError("give the positive and the negative control wells (sample names, image names or "
                           "patterns such as '*-12')")
        df = self.image_table(excluded)
        col = self._readout_column(readout, df)
        inc = df[df.excluded == ""]
        vals = pd.to_numeric(inc[col], errors="coerce")
        wells = (pd.DataFrame({"well": inc[per], "value": vals}).groupby("well", sort=False)["value"].mean()
                 if per == "sample" else pd.Series(vals.to_numpy(), index=inc["image"]))

        def match(pats):
            out = []
            for w in wells.index:
                ims = list(inc.image[inc["sample"] == w]) if per == "sample" else [w]
                if any(fnmatch.fnmatch(str(w), str(p)) or str(w) == str(p) or
                       any(fnmatch.fnmatch(i, str(p)) for i in ims) for p in pats):
                    out.append(w)
            return out
        pw, nw = match(positive), match(negative)
        both = sorted(set(pw) & set(nw))
        if both:
            raise IhcError(f"wells {both} match both the positive and the negative controls")
        if not pw or not nw:
            raise IhcError(f"no {'positive' if not pw else 'negative'} control wells matched; wells are "
                           f"{list(wells.index)[:20]}{'...' if len(wells) > 20 else ''}")
        st = ff.zprime(wells[pw].to_numpy(float), wells[nw].to_numpy(float))
        key = clean_id_part(col)
        P = f"ihc/zprime/{key}"
        prov = {"tool": "ihc_zprime", "readout": col, "positive": pw, "negative": nw, "per": per}
        for k in ("zprime", "robust_zprime", "ssmd", "mean_pos", "mean_neg", "sd_pos", "sd_neg", "n_pos", "n_neg",
                  "signal_to_background"):
            if k in st:
                v = st[k]
                self.store.number(f"{P}/{k}", v if np.isfinite(v) else float("nan"), "",
                                  f"{k} of {col} between positive and negative control wells", prov)
        tab = pd.DataFrame({"well": list(wells.index), "value": wells.to_numpy(float),
                            "control": ["positive" if w in pw else "negative" if w in nw else "" for w in wells.index]})
        self.store.table(f"{P}/wells", tab, f"per-well {col} with control roles", prov)
        z = st.get("zprime")
        if z is not None and np.isfinite(z) and z < ZPRIME_GOOD:
            sev, what = ("warn", "the control distributions overlap: no usable assay window") if z < ZPRIME_MARGINAL \
                else ("info", "a marginal assay window (0 <= Z' < 0.5)")
            self._add(Finding("ihc.zprime_low", sev,
                              f"{col}: Z' = {z:.2f} between {len(pw)} positive and {len(nw)} negative control wells, "
                              f"{what}. Check the controls, the readout (a translocation needs the nuclear/cytoplasmic "
                              "ratio, not nuclear intensity alone) and illumination correction.", [key],
                              {"readout": col, "zprime": z, "robust_zprime": st.get("robust_zprime")}))
        res = {"readout": col, "per": per, "positive_wells": pw, "negative_wells": nw,
               **{k: (_r(v, 4) if isinstance(v, float) else v) for k, v in st.items()},
               "ids": {"zprime": f"{P}/zprime", "robust": f"{P}/robust_zprime", "wells": f"{P}/wells"},
               "meaning": "Z' = 1 - 3(sd_pos + sd_neg)/|mean_pos - mean_neg|: >= 0.5 excellent, 0-0.5 marginal, "
                          "< 0 controls overlap"}
        self.zprimes[col] = res
        self._record("zprime", readout=readout, positive=positive, negative=negative, per=per,
                     excluded=dict(excluded or {}))
        return res

    # ---------------------------------------------------- dose-response of a per-well readout
    def dose_response(self, readout, doses, per="sample", units="nM", excluded=None):
        """A four-parameter logistic fit of a per-well readout (the translocation ratio, a % positive...) against
        dose: per-well value = the mean over the well's images; doses {well or pattern: dose} (0 = untreated,
        shown but not fitted). Stores the EC50 (curve midpoint) with its 95% CI, the plateaus, Hill slope, R^2."""
        import fnmatch
        from scipy import stats as sps
        from .platereader import fit_4pl, logistic4
        self._need()
        doses = _maybe_json(doses)
        if not isinstance(doses, dict) or not doses:
            raise IhcError("give doses as {well or pattern: dose}, e.g. {\"*-03\": 0.98, \"*-04\": 1.95}")
        df = self.image_table(excluded)
        col = self._readout_column(readout, df)
        inc = df[df.excluded == ""]
        vals = pd.to_numeric(inc[col], errors="coerce")
        wells = (pd.DataFrame({"well": inc[per], "value": vals}).groupby("well", sort=False)["value"].mean()
                 if per == "sample" else pd.Series(vals.to_numpy(), index=inc["image"]))
        rows = []
        for w, v in wells.items():
            ims = list(inc.image[inc["sample"] == w]) if per == "sample" else [w]
            d = next((float(dv) for pat, dv in doses.items() if str(w) == str(pat) or fnmatch.fnmatch(str(w), str(pat))
                      or any(fnmatch.fnmatch(i, str(pat)) or i == str(pat) for i in ims)), None)
            if d is not None and np.isfinite(v):
                rows.append({"well": w, "dose": d, "value": float(v)})
        fit_rows = [r for r in rows if r["dose"] > 0]
        if len({r["dose"] for r in fit_rows}) < 4:
            raise IhcError(f"fewer than 4 doses above 0 matched wells ({len(fit_rows)} wells); wells are "
                           f"{list(wells.index)[:20]}")
        lx = np.log10([r["dose"] for r in fit_rows])
        y = np.array([r["value"] for r in fit_rows])
        fit = fit_4pl(lx, y)
        key = clean_id_part(col)
        P = f"ihc/dose_response/{key}"
        prov = {"tool": "ihc_dose_response", "readout": col, "doses": doses, "per": per, "units": units}
        self.store.table(f"{P}/wells", pd.DataFrame(rows), f"per-well {col} against dose", prov)
        if fit is None:
            raise IhcError("the four-parameter fit did not converge")
        pred = logistic4(lx, fit["a"], fit["d"], fit["logc"], fit["h"])
        ss_tot = float(np.sum((y - y.mean()) ** 2))
        r2 = 1 - float(np.sum((y - pred) ** 2)) / ss_tot if ss_tot > 0 else float("nan")
        ec50 = 10 ** fit["logc"]
        se = fit["se"].get("logc", float("nan"))
        tq = sps.t.ppf(0.975, fit["df"]) if fit["df"] > 0 else float("nan")
        lo, hi = (10 ** (fit["logc"] - tq * se), 10 ** (fit["logc"] + tq * se)) if np.isfinite(se) and np.isfinite(tq) \
            else (float("nan"), float("nan"))
        lxmin, lxmax = float(lx.min()), float(lx.max())
        inside = lxmin <= fit["logc"] <= lxmax
        for k, v, u in (("ec50", ec50, units), ("ec50_ci_low", lo, units), ("ec50_ci_high", hi, units),
                        ("bottom", fit["a"], ""), ("top", fit["d"], ""), ("hill", fit["h"], ""), ("r2", r2, "")):
            self.store.number(f"{P}/{k}", v, u, f"{k} of {col} against dose", prov)
        if not inside:
            self._add(Finding("ihc.ec50_outside_doses", "warn",
                              f"{col}: the fitted EC50 ({ec50:.3g} {units}) lies outside the tested doses "
                              f"({10 ** lxmin:.3g}-{10 ** lxmax:.3g} {units}); report it as outside the range.", [key],
                              {"ec50": ec50}))
        self._record("dose_response", readout=readout, doses=doses, per=per, units=units, excluded=dict(excluded or {}))
        return {"readout": col, "n_wells": len(fit_rows), "ec50": _r(ec50, 4), "ec50_ci": [_r(lo, 4), _r(hi, 4)],
                "units": units, "bottom": _r(fit["a"], 4), "top": _r(fit["d"], 4), "hill": _r(fit["h"], 3),
                "r2": _r(r2, 4), "ec50_inside_doses": inside,
                "ids": {"ec50": f"{P}/ec50", "ci": [f"{P}/ec50_ci_low", f"{P}/ec50_ci_high"], "wells": f"{P}/wells"}}

    # ---------------------------------------------------- marker review
    def review_markers(self, examples=3, bins=120, excluded=None, prefix="review/cells"):
        """Per marker population (brightfield positive_cells and fluorescence positive_combinations), what a
        scientist needs to check the positivity threshold: the per-cell values as a log-scale histogram per
        sample, the thresholds, % positive per sample and a few overlay PNGs (segmentation outlines, positive
        cells filled red)."""
        out = []
        for pop, rec in self.pos.items():
            vals, calls, thr = {}, {}, {}
            for n, r in rec["images"].items():
                a = self.store.get(f"ihc/{n}/{pop}/objects")
                if a is None or not (self.store.run_dir / a.path).exists():
                    continue
                d = pd.read_csv(self.store.run_dir / a.path)
                vcol = next((c for c in d.columns if c.endswith(("_mean", "_max", "_median"))), None)
                if vcol is None:
                    continue
                vals[n], calls[n], thr[n] = d[vcol].to_numpy(float), d["positive"].to_numpy(bool), r["threshold"]
            if vals:
                ch = next(iter(rec["images"].values()))["channel"]
                out.append(self._review_entry(pop, "dab_od" if ch != "od" and self.images[next(iter(vals))].modality
                                              != "fluorescence" else "intensity", pop, ch,
                                              "stained cell (detected in the marker plane)"
                                              if rec["params"].get("objects") == "marker" else
                                              "nucleus" + (f" + {rec['params'].get('ring_px')} px ring"
                                                           if rec["params"].get("ring_px") else ""),
                                              rec["params"].get("measure", "mean"), rec["params"].get("threshold"),
                                              vals, calls, thr, examples, bins, excluded, prefix))
        for key, rec in self.combos.items():
            p = rec["params"]
            for m in p["markers"]:
                vals, calls, thr = {}, {}, {}
                for n, r in rec["images"].items():
                    if n not in self.cells:
                        continue
                    df = self.cells[n]["df"]
                    v = df[f"{m}_{p['compartment'][m]}_{p['measure']}"].to_numpy(float)
                    t = r["markers"][m]["threshold"]
                    vals[n], thr[n] = v, t
                    calls[n] = np.where(np.isfinite(v), v > t, False) if t is not None and np.isfinite(t) \
                        else np.zeros(len(v), bool)
                if vals:
                    out.append(self._review_entry(m, "fluorescence", f"{m}_pos", m, p["compartment"][m], p["measure"],
                                                  p["threshold"].get(m), vals, calls, thr, examples, bins, excluded, prefix))
        return out

    def _review_entry(self, marker, kind, pop, ch, comp, measure, rule, vals, calls, thr, examples, bins, excluded,
                      prefix="review/cells"):
        excluded = excluded or {}
        imgs = [n for n in vals if not self.is_excluded(n, excluded)] or list(vals)
        allv = np.concatenate([vals[n] for n in imgs]) if imgs else np.array([])
        allv = allv[np.isfinite(allv)]
        posv = allv[allv > 0]
        if len(posv) >= 2:
            lo, hi = (float(np.log10(x)) for x in np.quantile(posv, [0.005, 0.999]))
        else:
            lo, hi = -4.0, 0.0
        if hi <= lo:
            hi = lo + 1.0
        edges = np.linspace(lo, hi, bins + 1)
        samples = OrderedDict()
        for n in imgs:
            samples.setdefault(self.images[n].sample, []).append(n)
        hist, pct, cells, th_s = {}, {}, {}, {}
        for s, ims in samples.items():
            v = np.concatenate([vals[n] for n in ims])
            v = v[np.isfinite(v)]
            lv = np.log10(np.clip(v, 10 ** lo, None))
            c, _ = np.histogram(lv, bins=edges)
            hist[s] = {"counts": c.tolist(), "below": int((v < 10 ** lo).sum()), "above": int((lv > hi).sum()),
                       "n": int(len(v))}
            k = sum(int(calls[n].sum()) for n in ims)
            tot = sum(len(calls[n]) for n in ims)
            pct[s] = _r(100.0 * k / tot, 2) if tot else None
            cells[s] = tot
            ts = sorted({_r(thr[n], 5) for n in ims if thr[n] is not None and np.isfinite(thr[n])})
            th_s[s] = ts[0] if len(ts) == 1 else ts
        # example images: lowest, middle and highest % positive
        order = sorted(imgs, key=lambda n: (calls[n].mean() if len(calls[n]) else 0.0))
        pick = []
        for q in ([0.0, 0.5, 1.0][:max(1, int(examples))] if len(order) > 1 else [0.0]):
            n = order[int(round(q * (len(order) - 1)))]
            if n not in pick:
                pick.append(n)
        ex = []
        for n in pick:
            img = self.images[n]
            seg = self.seg.get(n)
            if seg is None:
                continue
            lab = seg["labels"]
            pos_labels = seg["objects"]["label"].to_numpy()[calls[n]] if len(calls[n]) == len(seg["objects"]) \
                else np.array([], int)
            ex.append({"image": n, "sample": img.sample, "pct_positive": _r(100 * float(calls[n].mean()), 2)
                       if len(calls[n]) else None, "threshold": _r(thr[n], 5),
                       **self._review_png(img, lab, pos_labels, ch, f"{prefix}/{clean_id_part(marker)}/{n}")})
        unit = "OD (log10)" if kind == "dab_od" else "fraction of the camera range (background-subtracted)"
        return {"marker": marker, "kind": kind, "population": pop, "channel": ch, "compartment": comp,
                "measure": measure, "unit": unit, "threshold_rule": rule,
                "thresholds": {"per_image": {n: _r(thr[n], 5) for n in vals}, "per_sample": th_s},
                "pct_positive": pct, "cells": cells,
                "hist": {"scale": "log10", "bins": bins, "lo": round(lo, 4), "hi": round(hi, 4),
                         "note": "edges = 10^(lo + i (hi - lo) / bins); 'below' holds values <= 10^lo (zero and "
                                 "negative included), 'above' values > 10^hi", "samples": hist},
                "examples": ex}

    def _review_png(self, img, labels, pos_labels, channel, fid, max_px=384):
        """A small overlay PNG (no axes, one pixel per `step` image pixels): the image (brightfield RGB, or the
        marker channel stretched to its 99.5th percentile in gray), nucleus outlines cyan, positive cells red."""
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from skimage.segmentation import find_boundaries
        from ..artifacts import Artifact
        if img.modality == "fluorescence":
            i = img.channels.index(channel) if channel in img.channels else 0
            g = self._raw(img, i)
            g = np.clip(g / max(float(np.quantile(g, 0.995)), 1e-6), 0, 1)
            rgb = np.repeat(g[..., None], 3, -1)
        else:
            rgb = np.clip(self._arr(img)[..., :3] / img.vmax, 0, 1)
            if rgb.shape[-1] == 1:
                rgb = np.repeat(rgb, 3, -1)
        b = find_boundaries(labels, mode="inner")
        posm = np.isin(labels, pos_labels) if len(pos_labels) else np.zeros(labels.shape, bool)
        rgb = rgb.copy()
        rgb[posm] = 0.55 * rgb[posm] + 0.45 * np.array([1.0, 0.15, 0.1])
        rgb[b & ~posm] = (0.0, 0.85, 1.0)
        rgb[b & posm] = (1.0, 0.1, 0.1)
        step = max(1, int(np.ceil(max(img.shape) / max_px)))
        small = np.ascontiguousarray(rgb[::step, ::step])
        path = self.store.dir / (fid.replace("/", "__") + ".png")
        plt.imsave(path, small)
        ps = img.pixel_size_um * step if img.pixel_size_um else None
        self.store._put(Artifact(fid, "figure", None, "", f"{img.name}: outlines cyan, positive red",
                                 str(path.relative_to(self.store.run_dir)),
                                 {"tool": "review_cells", "step": step, "um_per_px": ps, "image": img.name,
                                  "channel": channel}))
        return {"png": str(path.relative_to(self.store.run_dir)), "artifact": fid, "width_px": int(small.shape[1]),
                "height_px": int(small.shape[0]), "um_per_px": _r(ps, 4) if ps else None}

    def _norm_marker(self, m):
        k = str(m).strip().lower()
        if self.images:
            try:
                return self._resolve_channel(next(iter(self.images.values())), k)
            except IhcError:
                pass
        return k

    def cells_table(self):
        """One row per cell: intensities, and the marker calls of the latest combination analysis."""
        frames = []
        for n, c in self.cells.items():
            d = c["df"].copy()
            for key, rec in self.combos.items():
                if n in rec["images"]:
                    a = self.store.get(f"ihc/{n}/combos/objects")
                    if a is not None:
                        calls = pd.read_csv(self.store.run_dir / a.path)
                        keep = [x for x in calls.columns if x.endswith("_pos") or x == "phenotype"]
                        d = d.merge(calls[["label"] + keep], on="label", how="left")
                    break
            d.insert(0, "sample", self.images[n].sample)
            d.insert(0, "image", n)
            frames.append(d)
        if not frames:
            raise IhcError("no per-cell measurements yet; run ihc_cell_intensities")
        return pd.concat(frames, ignore_index=True)

    # ---------------------------------------------------------- summarize
    def is_excluded(self, n, excluded):
        img = self.images[n]
        excluded = excluded or {}
        return next((excluded[k] for k in (n, img.sample, img.path.name, img.path.stem) if k in excluded), None)

    def image_table(self, excluded=None):
        rows = []
        for n, img in self.images.items():
            row = {"image": n, "sample": img.sample, "file": img.path.name,
                   "pixel_size_um": img.pixel_size_um}
            tis = self.tissue(img) if (n in self.seg or any(n in a["images"] for a in self.area.values())
                                       or any(n in a["images"] for a in self.pos.values())) else None
            if tis is not None:
                row["tissue_fraction"] = float(tis.mean())
                row["tissue_area_mm2"] = tis.sum() * self._px_area_mm2(img) if img.pixel_size_um else None
            if n in self.seg:
                row["nuclei_count"] = len(self.seg[n]["objects"])
                row["nuclei_density_per_mm2"] = (row["nuclei_count"] / row["tissue_area_mm2"]
                                                 if row.get("tissue_area_mm2") else None)
            for pop, rec in self.pos.items():
                r = rec["images"].get(n)
                if r:
                    row[f"{pop}_count"] = r["positive"]
                    row[f"{pop}_pct_of_nuclei"] = r["pct_positive"]
                    row[f"{pop}_density_per_mm2"] = r["density_per_mm2"]
                    row[f"{pop}_threshold"] = r["threshold"]
            for key, rec in self.area.items():
                r = rec["images"].get(n)
                if r:
                    row[f"{key}_area_pct"] = r["area_pct"]
            # fluorescence: cells, marker and combination calls, colocalization
            if n in self.cells:
                row["cells_count"] = len(self.cells[n]["df"])
            for key, rec in self.combos.items():
                r = rec["images"].get(n)
                if not r:
                    continue
                for m, d in r["markers"].items():
                    row[f"{m}_pos_count"] = d["count"]
                    row[f"{m}_pos_pct_of_cells"] = d["pct_of_cells"]
                    row[f"{m}_pos_density_per_mm2"] = d.get("density_per_mm2")
                    row[f"{m}_pos_threshold"] = d["threshold"]
                for cid, d in r["combinations"].items():
                    row[f"{cid}_count"] = d["count"]
                    row[f"{cid}_pct_of_cells"] = d["pct_of_cells"]
                    row[f"{cid}_density_per_mm2"] = d.get("density_per_mm2")
            for ch, rec in self.transloc.items():
                r = rec["images"].get(n)
                if r:
                    row[f"{ch}_nuc_cyto_ratio"] = r["ratio_median"]
                    row[f"{ch}_nuc_cyto_ratio_mean"] = r["ratio_mean"]
                    row[f"{ch}_nuclear_fraction"] = r["nuclear_fraction_median"]
            for pair, rec in self.coloc.items():
                r = rec["images"].get(n)
                if r:
                    row[f"coloc_{pair}_pearson"] = r["pearson"]
                    row[f"coloc_{pair}_manders_m1"] = r["manders_m1"]
                    row[f"coloc_{pair}_manders_m2"] = r["manders_m2"]
            if self.objects or self.measured:
                from . import ihc_objects
                row.update(ihc_objects.image_columns(self, n))
            why = self.is_excluded(n, excluded)
            row["excluded"] = why or ""
            rows.append(row)
        return pd.DataFrame(rows)

    def summarize(self, group_by="sample", excluded=None, conditions=None, sample_map=None, sample_pattern=None):
        self._need()
        remap = self._remap_samples(sample_map, sample_pattern) if (sample_map or sample_pattern) else None
        df = self.image_table(excluded)
        inc = df[df.excluded == ""]
        fields_of = self._sample_fields(inc)
        metrics = [c for c in df.columns if c.endswith(("_count", "_pct_of_nuclei", "_density_per_mm2", "_area_pct",
                                                        "_pct_of_cells", "_pearson", "_manders_m1", "_manders_m2",
                                                        "_nuc_cyto_ratio", "_nuc_cyto_ratio_mean",
                                                        "_nuclear_fraction"))]
        objcols = {}
        if self.objects or self.measured:
            from . import ihc_objects
            objcols = ihc_objects.metric_columns(self)
            metrics += [c for c in df.columns if c in objcols and c not in metrics]
        rows = []
        for s, g in inc.groupby("sample", sort=False):
            row = {"sample": s, **fields_of.get(s, {}), "n_images": len(g), "images": ";".join(g.image)}
            base = f"ihc/sample/{clean_id_part(s)}"
            self.store.number(f"{base}/n_images", len(g), "", f"images of {s} used", {"tool": "ihc_summarize"})
            for m in metrics:
                v = pd.to_numeric(g[m], errors="coerce").dropna()
                if not len(v):
                    continue
                row[m] = float(v.mean())
                row[m + "_sd"] = float(v.std(ddof=1)) if len(v) > 1 else None
                self.store.number(f"{base}/{objcols[m][0] if m in objcols else _metric_path(m)}", v.mean(),
                                  objcols[m][1] if m in objcols else _metric_unit(m),
                                  f"{m} of {s}, mean over {len(v)} image(s)",
                                  {"tool": "ihc_summarize", "images": list(g.image)})
            for pop in self.pos:
                if f"{pop}_count" in g:
                    num = pd.to_numeric(g[f"{pop}_count"], errors="coerce").sum()
                    den = pd.to_numeric(g["nuclei_count"], errors="coerce").sum() if "nuclei_count" in g else 0
                    if den:
                        row[f"{pop}_pct_of_nuclei_pooled"] = 100.0 * num / den
                        self.store.number(f"{base}/{pop}/pct_of_nuclei_pooled", 100.0 * num / den, "%",
                                          f"{pop} % of all nuclei pooled over the images of {s}",
                                          {"tool": "ihc_summarize"})
                    a = pd.to_numeric(g.get("tissue_area_mm2"), errors="coerce")
                    if a is not None and a.notna().all() and a.sum() > 0:
                        row[f"{pop}_density_per_mm2_pooled"] = num / a.sum()
                        self.store.number(f"{base}/{pop}/density_per_mm2_pooled", num / a.sum(), "per mm2",
                                          f"{pop} per mm^2 pooled over the tissue of {s}", {"tool": "ihc_summarize"})
            # fluorescence populations: % of all cells pooled over the sample's images
            pops = [c[: -len("_pct_of_cells")] for c in g.columns if c.endswith("_pct_of_cells")]
            if pops and "cells_count" in g:
                den = pd.to_numeric(g["cells_count"], errors="coerce").sum()
                for pop in pops:
                    num = pd.to_numeric(g.get(f"{pop}_count"), errors="coerce").sum()
                    if den:
                        row[f"{pop}_pct_of_cells_pooled"] = 100.0 * num / den
                        self.store.number(f"{base}/{pop}/pct_of_cells_pooled", 100.0 * num / den, "%",
                                          f"{pop} % of all cells pooled over the images of {s}",
                                          {"tool": "ihc_summarize"})
            if self.objects:
                # counted objects pooled over the sample's images: all objects / all area counted in, and the sizes
                # of all its objects (an image with little tissue weighs by its tissue, not as a full field)
                row.update(ihc_objects.pooled(self, list(g.image), base, f"the images of {s}"))
            rows.append(row)
        sdf = pd.DataFrame(rows) if rows else pd.DataFrame(columns=["sample", "n_images", "images"])
        self.store.table("ihc/samples", sdf, "per-sample IHC summary")
        self.store.table("ihc/images", df, "per-image IHC results")
        res = {"group_by": "sample", "samples": _jsonable(sdf), "excluded_images": list(df.image[df.excluded != ""]),
               "id_pattern": "ihc/sample/<sample>/<metric>, e.g. ihc/sample/<s>/nuclei/count"}
        if remap:
            res["sample_assignment"] = remap
        if self.objects:
            res["pooled_note"] = ("<population>_count_pooled, _area_mm2_pooled (tissue with within='tissue', else the "
                                  "field), _density_per_mm2_pooled = all objects / all area of the sample's images "
                                  "(not a mean of image densities), _size_um2_median_pooled/_mean_pooled over all "
                                  "its objects; cite ihc/sample/<sample>/<population>/density_per_mm2_pooled.")
        gdf = None
        if group_by and group_by != "sample":
            conditions = conditions or {}
            groups, by_image = self._group_values(sdf["sample"], inc, conditions, group_by, fields_of)
            sdf["group"] = groups
            if sdf["group"].isna().all():
                keys = sorted(conditions)
                raise IhcError(f"no sample has a {group_by!r} condition; known fields: "
                               f"{sorted({k for c in conditions.values() for k in c})}; conditions are recorded for "
                               f"{keys[:4]}{' ...' if len(keys) > 4 else ''} but the samples are "
                               f"{list(sdf['sample'][:4])}{' ...' if len(sdf) > 4 else ''}: record them under the "
                               "sample (or image) names")
            if by_image:
                res["conditions_note"] = (f"{by_image} sample(s) took their {group_by!r} from conditions recorded "
                                          "under their image names")
            grow = []
            for gv, gg in sdf.dropna(subset=["group"]).groupby("group", sort=False):
                row = {group_by: gv, "n_samples": len(gg), "samples": ";".join(gg["sample"])}
                gbase = f"ihc/group/{clean_id_part(group_by)}/{clean_id_part(gv)}"
                self.store.number(f"{gbase}/n_samples", len(gg), "", f"samples in {group_by}={gv}",
                                  {"tool": "ihc_summarize"})
                for m in metrics:
                    v = pd.to_numeric(gg.get(m), errors="coerce").dropna() if m in gg else pd.Series(dtype=float)
                    if len(v):
                        row[m] = float(v.mean())
                        row[m + "_sd"] = float(v.std(ddof=1)) if len(v) > 1 else None
                        self.store.number(f"{gbase}/{objcols[m][0] if m in objcols else _metric_path(m)}", v.mean(),
                                          objcols[m][1] if m in objcols else _metric_unit(m),
                                          f"{m} in {group_by}={gv}, mean over {len(v)} sample(s)",
                                          {"tool": "ihc_summarize"})
                # pooled over every image of the group: all positives / all nuclei or all tissue (an image with
                # little tissue weighs by its tissue instead of counting as much as a full field)
                gi = inc[inc["sample"].isin(set(gg["sample"]))]
                for pop in self.pos:
                    if f"{pop}_count" not in gi:
                        continue
                    num = pd.to_numeric(gi[f"{pop}_count"], errors="coerce").sum()
                    den = pd.to_numeric(gi["nuclei_count"], errors="coerce").sum() if "nuclei_count" in gi else 0
                    if den:
                        row[f"{pop}_pct_of_nuclei_pooled"] = 100.0 * num / den
                        self.store.number(f"{gbase}/{pop}/pct_of_nuclei_pooled", 100.0 * num / den, "%",
                                          f"{pop} % of all nuclei pooled over the images of {group_by}={gv}",
                                          {"tool": "ihc_summarize"})
                    a = pd.to_numeric(gi.get("tissue_area_mm2"), errors="coerce")
                    if a is not None and len(a) and a.notna().all() and a.sum() > 0:
                        row[f"{pop}_density_per_mm2_pooled"] = num / a.sum()
                        self.store.number(f"{gbase}/{pop}/density_per_mm2_pooled", num / a.sum(), "per mm2",
                                          f"{pop} per mm^2 pooled over the tissue of the {len(gi)} image(s) of "
                                          f"{group_by}={gv}", {"tool": "ihc_summarize", "images": list(gi.image)})
                if self.objects:
                    row.update(ihc_objects.pooled(self, list(gi.image), gbase, f"the {len(gi)} image(s) of "
                                                                              f"{group_by}={gv}"))
                grow.append(row)
            gdf = pd.DataFrame(grow)
            self.store.table(f"ihc/groups/{clean_id_part(group_by)}", gdf, f"IHC summary by {group_by}")
            res["groups"] = _jsonable(gdf)
            res["group_by"] = group_by
            if self.objects and not self.pos:
                res["groups_note"] = ("per group, <population>_density_per_mm2_pooled is all its objects over all "
                                      "the area of its images (pooling its samples' images); "
                                      f"cite ihc/group/{clean_id_part(group_by)}/<value>/<population>/"
                                      "density_per_mm2_pooled.")
            if self.pos:
                res["groups_note"] = ("per group, <population>_density_per_mm2 is the mean over its samples; "
                                      "<population>_density_per_mm2_pooled is all its positive cells over all its "
                                      "tissue (pooling its images, e.g. 'per layer, pooling that layer's tiles'). "
                                      f"Cite ihc/group/{clean_id_part(group_by)}/<value>/<population>/"
                                      "density_per_mm2_pooled.")
            # the groups first: a long per-sample list must not push them past what a model reads
            first = ("group_by", "groups_note", "pct_of_nuclei_note", "groups")
            res["pct_of_nuclei_note"] = self._pct_over_100_note(gdf, sdf)
            res = {k: res[k] for k in first if res.get(k) is not None} | \
                {k: v for k, v in res.items() if k not in first}
        elif note := self._pct_over_100_note(sdf):
            res = {"group_by": res.pop("group_by"), "pct_of_nuclei_note": note} | res
        if self.figures and (self.pos or self.combos):
            # representative overlays (lowest, middle, highest % positive) for the final figure's image panel
            try:
                self.review_markers(examples=3, excluded=excluded, prefix="ihc/fig/representative")
            except Exception:  # noqa: BLE001 - a figure must never fail the summary
                pass
        self.summary = {"samples": sdf, "groups": gdf, "group_by": group_by}
        self._record("summarize", group_by=group_by, excluded=dict(excluded or {}),
                     conditions=conditions if group_by != "sample" else None,
                     **({"sample_map": dict(_maybe_json(sample_map))} if sample_map else {}),
                     **({"sample_pattern": sample_pattern} if sample_pattern else {}))
        return res

    def _remap_samples(self, sample_map=None, sample_pattern=None):
        """Re-assign images to samples for pooling (e.g. several tiles per donor and layer): sample_map {image, file
        or file stem: sample} first, then sample_pattern, a regex searched in the image name (else the file stem).
        Its named groups are the sample's fields (e.g. donor, layer: columns of the samples table and group_by
        values); the sample is the group 'sample' if there is one, else the named groups joined by '_', else group 1
        or the whole match. Images matched by neither keep their sample. The assignment stays for later steps."""
        sample_map = {str(k): str(v) for k, v in (_maybe_json(sample_map) or {}).items()}
        rx = None
        if sample_pattern:
            try:
                rx = re.compile(str(sample_pattern))
            except re.error as e:
                raise IhcError(f"sample_pattern is not a valid regular expression ({e}): {sample_pattern!r}") from None
        unknown = set(sample_map) - {k for n, img in self.images.items() for k in (n, img.path.name, img.path.stem)}
        if unknown:
            raise IhcError(f"sample_map names images that are not loaded: {sorted(unknown)[:5]}; images are "
                           f"{list(self.images)[:5]}{' ...' if len(self.images) > 5 else ''}")
        unmatched, by_map, by_pat = [], 0, 0
        for n, img in self.images.items():
            smp = next((sample_map[k] for k in (n, img.path.name, img.path.stem) if k in sample_map), None)
            if smp is not None:
                img.sample, img.sample_source, img.sample_fields = clean_id_part(smp), "ihc_summarize sample_map", {}
                by_map += 1
                continue
            if rx is None:
                continue
            m = rx.search(n) or rx.search(img.path.stem)
            if not m:
                unmatched.append(n)
                continue
            named = {k: v for k, v in m.groupdict().items() if v is not None}
            fields = {k: v for k, v in named.items() if k != "sample"}
            smp = named.get("sample") or ("_".join(fields.values()) if fields else
                                          (m.group(1) if m.re.groups else m.group(0)))
            img.sample, img.sample_source, img.sample_fields = clean_id_part(smp), "ihc_summarize sample_pattern", fields
            by_pat += 1
        if rx is not None and not by_pat:
            raise IhcError(f"sample_pattern {sample_pattern!r} matches none of the image names (e.g. "
                           f"{list(self.images)[:3]}); e.g. '(?P<donor>[^_]+)_(?P<layer>[^_]+)_t\\d+'")
        samples = sorted({img.sample for img in self.images.values()})
        out = {"images_by_sample_map": by_map, "images_by_pattern": by_pat, "samples": len(samples),
               "samples_preview": samples[:12]}
        if unmatched:
            out["unmatched_images_keep_their_sample"] = unmatched[:20]
            self._add(Finding("ihc.sample_pattern_unmatched", "warn",
                              f"{len(unmatched)} image(s) do not match sample_pattern {sample_pattern!r} and keep their "
                              f"own sample: {unmatched[:5]}{' ...' if len(unmatched) > 5 else ''}.", unmatched[:50],
                              {"pattern": str(sample_pattern)}))
        return out

    def _sample_fields(self, inc):
        """{sample: {field: value}} from the sample pattern's named groups, where all the sample's images agree."""
        out = {}
        for s, g in inc.groupby("sample", sort=False):
            fs = [getattr(self.images[n], "sample_fields", None) or {} for n in g.image]
            keys = set().union(*fs) if fs else set()
            row = {k: fs[0].get(k) for k in sorted(keys, key=lambda k: list(fs[0]).index(k) if k in fs[0] else 99)
                   if all(f.get(k) == fs[0].get(k) for f in fs)}
            if row:
                out[s] = {k: v for k, v in row.items() if k not in ("sample", "n_images", "images")}
        return out

    def _group_values(self, samples, inc, conditions, group_by, fields_of=None):
        """Each sample's group_by value: from the conditions recorded under the sample's name, else a field of the
        sample pattern (ihc_summarize sample_pattern), else from the conditions recorded under its images' names
        (image, file or file stem), when they agree. Returns (values, how many came from image names)."""
        imgs = {s: list(g.image) for s, g in inc.groupby("sample", sort=False)}
        out, by_image = [], 0
        for s in samples:
            v = conditions.get(s, {}).get(group_by)
            if v is None:
                v = (fields_of or {}).get(s, {}).get(group_by)
            if v is None:
                found = set()
                for n in imgs.get(s, []):
                    p = self.images[n].path
                    c = next((conditions[k] for k in (n, p.name, p.stem) if k in conditions), {})
                    found.add(c.get(group_by))
                if len(found) == 1 and None not in found:
                    v = found.pop()
                    by_image += 1
            out.append(v)
        return out, by_image

    def _pct_over_100_note(self, *dfs):
        """A note for summaries where a marker-mode population's % of nuclei is above 100 (see _exceeds_nuclei)."""
        pops = [p for p, r in self.pos.items() if r["params"].get("objects") == "marker"]
        hit = sorted({p for df in dfs if df is not None for p in pops for c in (f"{p}_pct_of_nuclei",
                                                                                f"{p}_pct_of_nuclei_pooled")
                      if c in df and (pd.to_numeric(df[c], errors="coerce") > 100).any()})
        if not hit:
            return None
        return (f"{', '.join(hit)}_pct_of_nuclei is above 100% in some rows: these are stained cells detected in the "
                "marker plane, divided by segmented nuclei, and more stained cells than nuclei means the nuclei are "
                "undercounted (or cells split), not that the cells are overcounted; the densities do not use the "
                "nuclei (finding ihc.stained_cells_exceed_nuclei)")

    def objects_table(self, which=None):
        """One row per object. which: a measured or counted population (ihc_measure_objects / ihc_count_objects:
        'nuclei', 'cells', a counted name) or a positive-cell population; default the latest measured objects,
        else the positive-cell calls, else the segmented nuclei."""
        if which is not None or self.measured:
            from . import ihc_objects
            df = ihc_objects.objects_table(self, which)
            if df is not None:
                return df
            if which is not None and str(which).lower() not in self.pos:
                raise IhcError(f"no objects {which!r}; measured: {list(self.measured)}, counted: {list(self.objects)}, "
                               f"positive populations: {list(self.pos)}")
        frames = []
        for pop, rec in self.pos.items():
            if which is not None and pop != str(which).lower():
                continue
            for n in rec["images"]:
                a = self.store.get(f"ihc/{n}/{pop}/objects")
                if a is not None:
                    d = pd.read_csv(self.store.run_dir / a.path)
                    d.insert(0, "population", pop)
                    d.insert(0, "image", n)
                    frames.append(d)
        if not frames:
            for n, s in self.seg.items():
                d = s["objects"].copy()
                d.insert(0, "image", n)
                frames.append(d)
        if not frames:
            raise IhcError("no objects yet; run ihc_segment")
        return pd.concat(frames, ignore_index=True)

    # ------------------------------------------------------------ figures
    def _overlay(self, img, labels, pos_labels, fid, title, mask=None, tissue=None, channel=None):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from skimage.segmentation import find_boundaries
        a = img.arr
        if img.modality == "fluorescence":
            i = img.channels.index(channel) if channel in img.channels else 0
            a = a[..., i] if a.ndim == 3 else a
        rgb = (a.astype(np.float32) / img.vmax)
        if img.modality == "fluorescence" and channel is not None:
            rgb = np.clip(rgb / max(float(np.quantile(rgb, 0.995)), 1e-6), 0, 1)   # dim channels: stretch
        rgb = np.repeat(rgb[..., None], 3, -1) if rgb.ndim == 2 else rgb[..., :3].copy()
        step = max(1, int(np.ceil(max(img.shape) / 1024)))
        if labels is not None:
            b = find_boundaries(labels, mode="inner")
            rgb[b] = (0.0, 0.85, 1.0)
            if pos_labels is not None and len(pos_labels):
                pb = b & np.isin(labels, pos_labels)
                rgb[pb] = (1.0, 0.1, 0.1)
        if mask is not None:
            rgb[find_boundaries(mask, mode="inner")] = (0.1, 1.0, 0.1)
        if tissue is not None:
            rgb[find_boundaries(tissue, mode="inner")] = (1.0, 0.9, 0.0)
        fig, ax = plt.subplots(figsize=(4.5, 4.5))
        ax.imshow(rgb[::step, ::step])
        ax.set_title(f"{img.name}: {title}", fontsize=8)
        ax.axis("off")
        self.store.figure(fid, fig, f"{img.name}: {title}", {"tool": "ihc"})
        plt.close(fig)

    # ------------------------------------------------------------- verify
    def verify(self, ws=None) -> list[Finding]:
        out = list(self.findings)
        excluded = getattr(ws, "excluded", {}) if ws is not None else {}
        inc = [n for n in self.images if not self.is_excluded(n, excluded)]
        # thresholds that differ wildly between images of the batch
        groups = [("nuclei", {n: s["threshold"] for n, s in self.seg.items() if s["threshold"] is not None})]
        groups += [(pop, {n: r["threshold"] for n, r in rec["images"].items()}) for pop, rec in self.pos.items()]
        groups += [(f"{k} area", {n: r["threshold"] for n, r in rec["images"].items()}) for k, rec in self.area.items()]
        if self.objects:
            from . import ihc_objects
            groups += ihc_objects.threshold_groups(self)
        for rec in self.combos.values():
            for m in rec["params"]["markers"]:
                groups.append((f"{m}_pos", {n: r["markers"][m]["threshold"] for n, r in rec["images"].items()
                                            if r["markers"].get(m, {}).get("threshold") is not None}))
        for what, th in groups:
            th = {n: t for n, t in th.items() if n in inc and t is not None and np.isfinite(t) and t > 0}
            if len(th) >= 2:
                lo, hi = min(th.values()), max(th.values())
                if hi / lo > THRESHOLD_RATIO_WARN and hi - lo > 0.05:
                    med = float(np.median(list(th.values())))
                    odd = [n for n, t in th.items() if max(t / med, med / t) > 1.5] or list(th)
                    out.append(Finding("ihc.threshold_inconsistent", "warn",
                                       f"{what}: per-image thresholds range {lo:.3g}-{hi:.3g} ({hi / lo:.1f}x) "
                                       "across the batch, so images are not classified by the same rule. Use "
                                       "threshold='auto_batch' or one number, or explain why the images differ.",
                                       odd, {"what": what, "thresholds": {n: round(t, 4) for n, t in th.items()}}))
        # images that failed QC but still contribute results
        used = set(self.seg) | {n for r in self.pos.values() for n in r["images"]} | \
            {n for r in self.area.values() for n in r["images"]}
        if self.objects or self.measured:
            from . import ihc_objects
            used |= ihc_objects.used_images(self)
        bad = {}
        for f in self.findings:
            if f.code in QC_FAIL_CODES:
                for n in f.samples:
                    if n in self.images and n in inc and n in used:
                        bad.setdefault(n, []).append(f.code)
        dup_names = [n for f in self.findings if f.code == "ihc.duplicate_image" for n in f.samples]
        dups_in = [n for n in dup_names if n in inc]
        if len(dups_in) > 1:
            for n in dups_in:
                bad.setdefault(n, []).append("ihc.duplicate_image")
        if bad:
            out.append(Finding("ihc.failed_qc_included", "warn",
                               f"{len(bad)} image(s) that failed QC are still in the results: "
                               f"{ {n: c for n, c in bad.items()} }. Exclude them (exclude_samples with the image "
                               "names) or state why their numbers can be trusted.", sorted(bad),
                               {"codes": bad}))
        # densities requested but impossible
        # single-stained controls are not samples
        fl_used = set(self.cells) | {n for r in self.combos.values() for n in r["images"]} | \
            {n for r in self.coloc.values() for n in r["images"]} | {n for r in self.transloc.values() for n in r["images"]}
        ctrl_in = sorted(n for n in inc if n in fl_used and self.images[n].control_channel)
        if ctrl_in:
            out.append(Finding("ihc.control_in_results", "warn",
                               f"single-stained controls {ctrl_in} are still in the results; they are controls for "
                               "bleed-through, not samples. Exclude them (exclude_samples with the image names).",
                               ctrl_in, {"controls": {n: self.images[n].control_channel for n in ctrl_in}}))
        nops = [n for n in inc if not self.images[n].pixel_size_um]
        if (self.pos or self.combos) and nops:
            out.append(Finding("ihc.density_unavailable", "warn",
                               f"positive cells were counted but {nops} have no pixel size, so no density per "
                               "mm^2 is reported for them. Give pixel_size_um to ihc_load (from the sheet) or "
                               "report counts and percentages only.", nops, {}))
        for pop, rec in self.pos.items():
            for n in rec["images"]:
                if self.store.get(f"ihc/{n}/{pop}/density_per_mm2") is not None and not self.images[n].pixel_size_um:
                    out.append(Finding("ihc.density_without_pixel_size", "block",
                                       f"{n}: a density was stored without a pixel size.", [n], {}))
        # samples resting on one image
        per = {}
        for n in inc:
            per.setdefault(self.images[n].sample, []).append(n)
        single = sorted(s for s, ims in per.items() if len(ims) == 1)
        if single and len(per) > 1:
            out.append(Finding("ihc.single_image_sample", "info",
                               f"{len(single)} sample(s) rest on a single image ({single}); their values have "
                               "no within-sample replicate and field-to-field variation is unknown.", single,
                               {"images_per_sample": {s: len(v) for s, v in per.items()}}))
        return out

    def recipe(self):
        return {"version": 1, "ops": self.ops}


# ------------------------------------------------------------------ helpers
def _maybe_json(x):
    """Tool arguments may arrive as JSON text ('{"GFP": 0.1}', '[0.05, 0.04]'); decode those."""
    if isinstance(x, str) and x.strip()[:1] in ("{", "["):
        try:
            return json.loads(x)
        except json.JSONDecodeError:
            raise IhcError(f"cannot read {x!r} as JSON") from None
    return x


def _new_spec(old, value):
    """A threshold spec with the scientist's value: a number for every image, or {sample: number} for the samples
    named (the others keep the old rule, under '*')."""
    value = _maybe_json(value)
    if isinstance(value, dict):
        old = _maybe_json(old)
        base = dict(old) if isinstance(old, dict) else {"*": old if old is not None else "auto"}
        base.update({str(k): float(v) for k, v in value.items()})
        return base
    return float(value)


def threshold_args(op, args, marker, value, norm=None):
    """Arguments of one recorded call (op 'positive_cells' / 'positive_combinations', or the tool names with the
    ihc_ prefix) with `marker`'s positivity threshold set to `value`; None when the call does not call that marker.
    marker: a channel ('DAB', 'GFP') or a population name ('dab_pos', 'gfp_pos')."""
    import copy
    norm = norm or (lambda m: str(m).strip().lower())
    op = str(op).replace("ihc_", "")
    want = str(marker).strip().lower()
    want_ch = want[:-4] if want.endswith("_pos") else want
    if op == "positive_cells":
        ch = args.get("marker_channel") or "DAB"
        pop = clean_id_part(args.get("name") or f"{norm(ch)}_pos").lower()
        if want != pop and norm(want_ch) != norm(ch) and _norm_key(want_ch) != _norm_key(ch):
            return None
        new = copy.deepcopy(args)
        new["threshold"] = _new_spec(args.get("threshold", "auto"), value)
        return new
    if op == "positive_combinations":
        mk = _maybe_json(args.get("markers"))
        mk = [mk] if isinstance(mk, str) else list(mk or [])
        hit = next((m for m in mk if norm(m) == norm(want_ch) or _norm_key(m) == _norm_key(want_ch)), None)
        if hit is None:
            return None
        new = copy.deepcopy(args)
        th = _maybe_json(args.get("threshold", "auto"))
        per = {m: (_lookup(th, m) if isinstance(th, dict) else th) for m in mk}
        per[hit] = _new_spec(per[hit], value)
        new["threshold"] = per
        return new
    return None


def set_marker_threshold(ops, marker, value, norm=None):
    """(ops with the last call of `marker` given the new threshold, True) or (ops, False) when no call has it."""
    import copy
    ops = copy.deepcopy(ops)
    for i in range(len(ops) - 1, -1, -1):
        o = ops[i]
        if o.get("op") not in ("positive_cells", "positive_combinations"):
            continue
        args = {k: v for k, v in o.items() if k != "op"}
        new = threshold_args(o["op"], args, marker, value, norm)
        if new is not None:
            ops[i] = {"op": o["op"], **new}
            return ops, True
    return ops, False


def set_flatfield(ops, on):
    """ops with flat-field correction forced on or off (the load mode, and any explicit flatfield call)."""
    import copy
    ops = copy.deepcopy(ops)
    for o in ops:
        if o.get("op") == "load":
            o["flatfield"] = "on" if on else "off"
        elif o.get("op") == "flatfield":
            o["apply"] = "on" if on else "off"
    return ops


def _norm_key(k):
    return re.sub(r"[^a-z0-9]", "", str(k).lower())


def _lookup(d, *keys, default="auto"):
    """d[key] for the first of keys found, matching names loosely ('GFP' = 'gfp', 'FKHR-GFP' = 'fkhr_gfp')."""
    norm = {_norm_key(k): v for k, v in d.items()}
    for k in keys:
        if k in d:
            return d[k]
        if _norm_key(k) in norm:
            return norm[_norm_key(k)]
    return default


def _spec_for(spec, img):
    """A threshold spec for one image: a per-sample/per-image map {image or sample: spec, '*': the rest} is looked
    up (image name first, then sample); anything else is the spec itself."""
    spec = _maybe_json(spec)
    if isinstance(spec, dict):
        for k in (img.name, img.sample, img.path.name, img.path.stem):
            if k in spec:
                return spec[k]
        return spec.get("*", "auto")
    return spec


def _nuclei_miss_cells(corr):
    """True when the segmented nuclei do not represent the stained cells (ihc_marker.nuclei_correspondence summed over
    a batch): at least 10 stained cells and fewer than POS_ONE_TO_ONE of them hold exactly one nucleus."""
    return bool(corr) and corr["cells"] >= 10 and corr["with_1_nucleus"] < POS_ONE_TO_ONE * corr["cells"]


def _batch_auto(spec, names, images):
    """A per-nucleus threshold spec with 'auto' read as one threshold for the batch ('auto_batch') when the call covers
    several brightfield images (slides stained in one run; per-image isodata always splits an image in two and calls
    false positives where real positives are few). 'auto_image' keeps one threshold per image."""
    if len(names) < 2 or any(images[n].modality == "fluorescence" for n in names):
        return spec
    spec = _maybe_json(spec)
    is_auto = lambda v: isinstance(v, str) and v.strip().lower() == "auto"  # noqa: E731
    if isinstance(spec, dict):
        return {**{k: ("auto_batch" if is_auto(v) else v) for k, v in spec.items()},
                "*": "auto_batch" if is_auto(spec.get("*", "auto")) else spec["*"]}
    return "auto_batch" if is_auto(spec) else spec


def _robust_sd(v):
    """1.4826 x median absolute deviation (the SD for Gaussian noise, ignoring outliers)."""
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    return float(1.4826 * np.median(np.abs(v - np.median(v)))) if len(v) else 0.0


def _nuclear_channel(img):
    """The nuclear counterstain of a fluorescence image (DAPI, Hoechst, ...), else its first channel."""
    return next((c for c in img.channels if fl.is_nuclear(c)), img.channels[0])


def _guess_control(img):
    """A single-stained control named like ctrl_GFP_only / GFP_single / control_RFP: the one non-nuclear
    channel its name mentions. None when the name does not look like a control."""
    low = img.name.lower()
    if not re.search(r"only|single|ctrl|control|ssc", low):
        return None
    toks = {fl.norm_channel(t) for t in re.split(r"[_\-. ]+", low) if t}
    hits = [c for c in img.channels if not fl.is_nuclear(c) and fl.norm_channel(c) in toks]
    return hits[0] if len(hits) == 1 else None


def _parse_combo(spec, markers):
    """'GFP+ RFP-', 'GFP+RFP-', 'gfp_pos_rfp_neg' or {GFP: true, RFP: false} -> {marker: bool}."""
    if isinstance(spec, dict):
        out = {}
        for k, v in spec.items():
            m = next((x for x in markers if fl.norm_channel(x) == fl.norm_channel(k)), None)
            if m is None:
                raise IhcError(f"combination {spec}: {k!r} is not one of the markers {markers}")
            out[m] = bool(v) if not isinstance(v, str) else v.strip().lower() in ("+", "pos", "true", "yes")
        return out
    s = re.sub(r"_pos\b", "+", str(spec).strip(), flags=re.I)
    s = re.sub(r"_neg\b", "-", s, flags=re.I)
    s = re.sub(r"[\s_,/]+", "", s)
    out = {}
    for name, sign in re.findall(r"([A-Za-z0-9.]+?)([+\-])", s):
        m = next((x for x in markers if fl.norm_channel(x) == fl.norm_channel(name)), None)
        if m is None:
            raise IhcError(f"combination {spec!r}: {name!r} is not one of the markers {markers}; write e.g. "
                           f"'{markers[0].upper()}+ {markers[-1].upper()}-'")
        out[m] = sign == "+"
    if not out:
        raise IhcError(f"cannot read the combination {spec!r}; write e.g. 'GFP+ RFP-'")
    return out


def _disk(r):
    y, x = np.mgrid[-r:r + 1, -r:r + 1]
    return (x * x + y * y) <= r * r


def _drop_small(mask, min_px):
    lab, k = ndi.label(mask)
    if k == 0:
        return mask
    sizes = np.bincount(lab.ravel())
    keep = sizes >= min_px
    keep[0] = False
    return keep[lab]


def _truthy(x):
    if isinstance(x, str):
        return x.strip().lower() not in ("false", "no", "0", "off", "", "none")
    return bool(x)


def _relabel_drop_small(labels, min_px):
    sizes = np.bincount(labels.ravel())
    keep = sizes >= min_px
    keep[0] = False
    new = np.zeros(len(sizes), np.int32)
    new[keep] = np.arange(1, keep.sum() + 1)
    return new[labels]


def _metric_path(col):
    """images-table column -> artifact path below ihc/sample/<s>/ (e.g. dab_pos_pct_of_nuclei ->
    dab_pos/pct_of_nuclei)."""
    m = re.match(r"^coloc_(.+)_(pearson|manders_m1|manders_m2)$", col)
    if m:
        return f"coloc/{m.group(1)}/{m.group(2)}"
    for suf in ("_pct_of_nuclei", "_pct_of_cells", "_density_per_mm2", "_area_pct", "_count", "_nuc_cyto_ratio_mean",
                "_nuc_cyto_ratio", "_nuclear_fraction"):
        if col.endswith(suf):
            return col[: -len(suf)] + "/" + suf[1:]
    return col


def _metric_unit(col):
    if col.endswith(("_pct", "_pct_of_nuclei", "_pct_of_cells")):
        return "%"
    if col.endswith("_density_per_mm2"):
        return "per mm2"
    return ""


def _jsonable(df):
    if df is None:
        return []
    return json.loads(df.to_json(orient="records"))


def replay(recipe, image_paths, store: ArtifactStore) -> IhcSession:
    """Re-run a recorded IHC analysis on image files, without the model."""
    if isinstance(recipe, (str, Path)):
        recipe = json.loads(Path(recipe).read_text())
    if "ops" not in recipe and "assays" in recipe:
        recipe = recipe["assays"]["ihc"]
    sess = IhcSession(store)
    paths = [Path(p) for p in image_paths]
    for op in recipe["ops"]:
        kw = {k: v for k, v in op.items() if k != "op"}
        if op["op"] == "load":
            want = set(kw.pop("files", []) or [])
            use = [p for p in paths if p.name in want] if want else paths
            sess = IhcSession(store)
            sess.load(use or paths, **kw)
            continue
        if kw.get("images"):
            kw["images"] = [n for n in kw["images"] if clean_id_part(Path(n).stem) in sess.images or n in sess.images] \
                or None
        getattr(sess, op["op"])(**kw)
    return sess


def find_images(data_dir):
    from ..datafiles import data_files          # never earlier analyses' figures (BenchAnalyst/) or hidden folders
    return data_files(data_dir, IMAGE_SUFFIXES)
