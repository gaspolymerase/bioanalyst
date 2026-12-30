"""Calcium imaging: time-lapse fluorescence movies (GCaMP and other genetically encoded indicators, dyes such as
Fluo-4/Cal-520, Fura-2 as a 340/380 ratio) from cultures, slices or in vivo two-photon imaging.

Reading (assays/ihc3d.py, the time-series block): OME-TIFF / ImageJ hyperstacks with a time axis (TYX, TCYX), ScanImage
TIFFs (frame rate from scanFrameRate or the frame timestamps; channels interleaved), plain multi-page TIFFs (pages taken
as frames, and the result says so), or one file per frame (<movie>_t0001.tif, image00001.tiff, or a frame_pattern
regex with named groups movie and t). Frames are read memory-mapped (uncompressed files) or page by page in chunks and
reduced on the way in (crop, frame range, spatial and temporal binning); a movie whose float32 working copy would pass
MAX_WORK_BYTES is binned automatically and the result says how. The frame rate comes from the argument, else the
metadata; without one no rate, rise or decay time is reported (counts and amplitudes only).

Pipeline (each step a session method and an agent tool):
1. motion_correct: rigid registration by phase cross-correlation (skimage.registration.phase_cross_correlation, in
   the Fourier domain, subpixel with upsample_factor) against a reference averaged over the most stable segment of the
   movie (the window whose frames correlate best with their own mean, refined by registering it to itself twice). The
   frames compared (_RegFilter) have hot pixels removed, the vignetting divided out and their edges tapered, and are
   band-passed at cell scale (an eighth to one cell diameter) without the zero-frequency row and column, so
   low-structure one-photon frames register on vessels and texture, not on the fixed frame border, the vignetting or a
   column pattern. A frame whose correlation peak is weak (MOTION_PEAK_MIN robust SD above the rest of the
   correlation surface) is registered as the mean of the frames around it, else keeps its shift only if that agrees
   with its neighbours' (else takes theirs and counts as failed); a movie where most frames stay weak is left
   uncorrected and reported (calcium.motion_unreliable). Shifts are applied in the
   Fourier domain; the border that wraps around is left out of every ROI. Per frame: shift (dy, dx), peak strength and
   the correlation with the reference after correction (residual motion).
2. detect_rois: (a) 'correlation': the local correlation image (each pixel's mean Pearson correlation with its 8
   neighbours, on temporally binned and high-passed traces), lightly smoothed, minus its local background (a Gaussian
   blur of one cell diameter); seeds at local maxima above median + k robust SD of that contrast; watershed; each ROI
   cut at its own half-maximum above its local background and kept within 0.75 cell diameters of its seed; size
   filter 0.25-2.5 x the area of a disk of the given diameter. 'mean': the same on the mean image (cells that are
   loaded but silent, dyes). (b) 'labels': a label image (TIFF/PNG/NPY of
   integer labels) or an ImageJ ROI set (.roi/.zip: polygon, freehand, traced, rectangle, oval). (c) 'grid' (square
   tiles) and 'whole_field' (one ROI) for cultures with synchronous activity. (d) 'cellpose': Cellpose-SAM
   (cellpose 4, model cpsam_v2, installed outside the lock) on a two-channel image, the mean image and the
   correlation image, rescaled to the stated diameter, cellpose's own thresholds; size filter 0.25-4 x the disk. It finds
   cells by their shape, so silent cells too. 'auto' (the default) is 'cellpose' when cellpose and its model are on
   this computer, else 'correlation'; the method used is recorded.
3. traces: mean fluorescence per ROI and in a neuropil ring around it (from 2 px outside the ROI to one cell diameter
   further, without any ROI's pixels); F = F_roi - r * F_neuropil (r = neuropil_r, 0.7 by default). Ratio mode (two
   channels named 340/380, or ratio_channels): each channel's ROI trace minus that frame's background (5th
   percentile of the field), R = F_340 / F_380.
4. dF/F: F0 is a rolling percentile (baseline_percentile, default 10th) over baseline_window_s (default 30 s) of the
   trace after averaging blocks of frames (so the window spans about 40 blocks), interpolated back to every frame;
   or the mean over a stated baseline_period. dF/F = (F - F0) / F0 (dR/R0 in ratio mode). Artifact frames (blank,
   residual motion or failed registration, the whole field dimmed by more than 6 robust SD) do not set F0: for it
   they are filled in from the good frames on either side; and no event may peak within 2 s of one.
5. events: noise sigma = 1.4826 x MAD of the trace minus its running median (about 1 s; the larger of the raw and
   the lightly smoothed trace's); an event is a peak of the smoothed trace (Gaussian, 1 frame) more than
   threshold_mad x sigma above the median and above the trough before it (so a transient on the decay of the
   previous one is its own event), at least min_duration_s (0.2 s by default) wide at half its prominence. Per event:
   amplitude (dF/F above the median), prominence, and on the unsmoothed trace the 10-90% rise time, decay half-time
   and an exponential decay time constant. Per ROI: rate (events/min), median amplitude, SNR (median amplitude /
   sigma). Active ROIs: the largest event, in noise sigma, exceeds what 95% of background sites reach (soma-sized
   disks on a grid away from every ROI, with their own neuropil subtracted, analysed the same way; neuropil
   fluctuations alone pass the event test on many of them). With fewer than 20 such sites (a dense field) or in
   ratio mode, active = at least one event.
6. stimulus: peri-stimulus dF/F per ROI and trial (pre_s before to post_s after each stimulus); response = mean over
   response_s after minus mean over pre_s before. Responders: one-sided Wilcoxon signed-rank test of post vs pre
   over trials with Benjamini-Hochberg FDR 5% across the ROIs of a movie (6 or more trials), or with fewer trials a
   trial-averaged response above 3 SD of the pre-stimulus baseline; the test used is stored.
7. synchrony: pairwise Pearson correlation of dF/F (all pairs and pairs at least 2 cell diameters apart), and network
   bursts: runs of frames in which at least burst_fraction of the ROIs are in an event (rate, participation,
   inter-burst intervals).
8. summarize: per movie (ROIs averaged within the movie), then per sample (movies averaged within the sample): ROIs
   are nested in their movie and movies in their sample, so the sample is the replicate, never the cell.

Checks (findings): photobleaching (exponential fit of the field's mean trace, % lost), large or abrupt motion and
frames with residual motion after correction, saturated ROIs, low SNR, neuropil contamination (ROI and neuropil
traces too correlated), ROIs that are not cells (size, elongation, irregular shape, no soma in the mean image), no
frame rate, too few frames for the baseline window, focus drift (sharpness of the mean image over time), duplicate
movies, and cells (or fields of one sample) used as replicates.

IDs: calcium/<movie>/<metric>, calcium/<movie>/motion/..., calcium/sample/<sample>/<metric>,
calcium/group/<field>/<value>/<metric>; tables calcium/<movie>/rois, calcium/<movie>/events, calcium/movies,
calcium/samples, calcium/figure_data (final-figure panels by group). Traces and ROI masks are saved as
calcium_traces/<movie>.npz and calcium_rois/<movie>.npz in the run folder.
"""

import hashlib
import json
import math
import re
import zipfile
from collections import OrderedDict
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import ndimage as ndi

from ..artifacts import ArtifactStore, clean_id_part
from ..environment import outside_lock_command, record_backend
from ..findings import Finding
from . import ihc_fluor as fl
from .ihc import _maybe_json, _r, _sample_from_name, _stem
from .ihc3d import STACK_SUFFIXES, TimeSeriesError, TimeSeriesTiff

FRAME_SUFFIXES = {".tif", ".tiff", ".png"}
LABEL_SUFFIXES = {".tif", ".tiff", ".png", ".npy", ".roi", ".zip"}
T_PATTERN = r"^(?P<movie>.+?)[_\-. ]?(?:t|frame|f)?(?P<t>\d{3,6})$"
MAX_WORK_BYTES = 1.5e9          # float32 working copy of a movie (analysed channels) after crop and binning
MIN_FRAMES = 20
MIN_FRAME_FILES = 20            # one file per frame: at least this many files share a name
METHODS = ("correlation", "mean", "labels", "grid", "whole_field", "cellpose")
CELLPOSE_MODEL = "cpsam_v2"     # cellpose 4's default Cellpose-SAM weights
CELLPOSE_CELLPROB = 0.0         # cellpose's own cell-probability threshold. -1 found a few more annotated cells on
                                # Neurofinder 00.00's development quadrants (F1 0.628 vs 0.613) but drew masks about
                                # twice the cells' area on the synthetic movies (more neuropil in each trace; PROTOCOL.md)
DEFAULT_DIAMETER_UM = 12.0
DEFAULT_DIAMETER_PX = 10.0
NEUROPIL_GAP_PX = 2
BLEACH_WARN_PCT = 20.0
MOTION_LARGE_FRAC = 0.3         # max displacement > this fraction of a cell diameter (and > 3 px): large motion
MOTION_JUMP_FRAC = 0.25         # frame-to-frame jump > this fraction of a diameter (and > 2 px): abrupt motion
RESIDUAL_Z = 6.0                # correlation with the reference below median - 6 robust SD (and 0.05 below): residual
# registration image (_RegFilter): band-pass from MOTION_LO_FRAC to MOTION_HI_FRAC of a cell diameter, so one-photon
# frames register on vessels and cell-scale texture rather than on shot noise or the vignetting. When over 5% of the
# frames have a weak correlation peak (under MOTION_PEAK_MIN robust SD above the rest of the correlation surface), the
# reference is rebuilt from the well-placed frames of the whole movie. A frame still weak is registered as the mean of
# MOTION_AVG_FRAMES frames around it; if that is weak too, the frame keeps its own shift when it agrees with the shift
# interpolated from its neighbours, else takes the interpolated one and counts as failed. When over
# MOTION_UNRELIABLE_FRAC of the frames stay weak, the movie is left uncorrected and reported (unreliable). Set on
# synthetic one-photon movies with known shifts and on real frames with known added shifts (PROTOCOL.md 2026-12-30),
# not on the evaluation recording: pure shot-noise frames against a real reference peak at 2.4-3.8 (median to
# maximum, 96-128 px frames), real frames at 3.2-14. A strong peak is no proof of a right shift (fixed dust on the lens
# gives a strong peak at zero), hence the neighbour check rather than the peak alone.
MOTION_LO_FRAC = 0.125
MOTION_HI_FRAC = 1.0
MOTION_PEAK_MIN = 4.5
MOTION_AVG_FRAMES = 5
MOTION_UNRELIABLE_FRAC = 0.5
SAT_MIN_FRAMES = 3
LOW_SNR = 4.0                   # median event SNR of active ROIs below this
LOW_SNR_NOISE = 0.15            # or median noise sigma (dF/F) above this with few active ROIs
NP_CORR_WARN = 0.85             # ROI vs neuropil correlation (high-passed raw traces) above this ...
NP_FLUCT_RATIO = 2.0            # ... and the ROI fluctuating less than this many times its neuropil: contaminated
FOCUS_CHANGE_PCT = 30.0
SHAPE_ECC = 0.92
SHAPE_SOLIDITY = 0.75
SEED_WEAK_K = 2.5               # seeds between this and the full level (3.5 robust SD) are kept only if the ROI shows
WEAK_SEED_SNR = 10.0            # a real transient: peak of its high-passed mean trace above its median, in robust SD
SOMA_CUT = 0.3                  # a correlation ROI is cut at this fraction of its seed's score (half-maximum left
                                # three in ten ROIs under 40% of a soma's area on Neurofinder 00.00)
RESPONDER_MIN_TRIALS_WILCOXON = 6
# one-photon / wide-field movies (miniscope, epifluorescence): cell bodies barely show in the mean image above a bright
# out-of-focus background, and that background fluctuates broadly. A movie is treated as one-photon when all three
# hold: (1) the mean image's cell-scale structure is under ONE_PHOTON_HF_REL of its broad level, (2) over
# ONE_PHOTON_BG_VAR of a median pixel's high-passed variance is spatially smooth (Gaussian 2 cell diameters), and (3)
# the ROIs' median mean-image contrast is under ONE_PHOTON_ROI_CONTRAST. (Measured 2026-12-28, thresholds set between
# them, not fitted: DANDI 000718 UCLA Miniscope CA1 0.059 / 0.53 / 0.012; Neurofinder 00.00 two-photon (900 frames)
# 0.37 / 0.018 / 0.17; the synthetic two-photon movies of the tests >= 0.10 / - / >= 0.30.) There the shape check on
# the mean image (no_soma_in_mean_image) and the
# neuropil-ring check flag real cells, so they are not used to call ROIs "not cells".
ONE_PHOTON_HF_REL = 0.15
ONE_PHOTON_BG_VAR = 0.05
ONE_PHOTON_ROI_CONTRAST = 0.1
# ROIs on one-photon movies ('correlation' when the movie is one-photon), after CNMF-E (Zhou et al. 2018 eLife) and
# Minian: each frame band-passed (Gaussian of d/4 minus a box of one diameter: the smooth background goes), then
# seeds at peaks of peak-to-noise ratio x local correlation. Calcium transients are positive, so the same two measures
# on the negative excursions of the band-passed movie are the null of noise and filter residue: a seed must exceed
# ONE_PHOTON_NULL_Q percent of the null on both (the filter's negative surround of active cells is not part of the
# null). A seed whose activity still correlates one diameter away is an out-of-focus source; seeds closer than a
# diameter with correlated traces are one cell. (Set on synthetic one-photon movies (tests/test_round4_calcium.py) and
# checked on another mouse of DANDI:000718, not on the evaluation recording.)
ONE_PHOTON_MAX_FRAMES = 1000    # the movie is binned in time to at most this many frames
ONE_PHOTON_NULL_Q = 99.5
ONE_PHOTON_HALO_SD = 4.0        # null samples within a diameter of a positive excursion over this many robust SD: out
ONE_PHOTON_RING_MAX = 0.1       # correlation at 0.8-1.2 diameters over this fraction of the seed centre's: out of focus
ONE_PHOTON_MERGE_R = 0.8
ONE_PHOTON_FOOT = 0.2           # ROI: pixels within 0.75 d correlating with the seed over this fraction of its centre
MODALITIES = ("auto", "one_photon", "two_photon")
ONE_PHOTON_WORDS = ("one-photon", "one photon", "1-photon", "1p ", "miniscope", "mini-scope", "inscopix", "nvista",
                    "widefield", "wide-field", "wide field", "epifluorescence", "epi-fluorescence", "single-photon",
                    "fiber photometry")
TWO_PHOTON_WORDS = ("two-photon", "two photon", "2-photon", "2p ", "multiphoton", "multi-photon", "three-photon",
                    "resonant scan", "scanimage", "galvo")
ARTIFACT_MARGIN_S = 2.0         # no event peaks within this of an artifact frame (blank, residual motion, dimmed)
DIM_FRAME_Z = 6.0               # a frame whose field mean is this many robust SD below the median is dimmed
BG_SITES_MIN = 20               # background sites needed to calibrate the 'active' call (else: at least one event)
BG_SITES_MAX = 200
BG_ACTIVE_Q = 95.0              # an ROI is active when its largest event exceeds this percentile of the background
                                # sites' largest events (soma-sized disks away from every ROI, analysed the same way)


class CalciumError(ValueError):
    pass


def cellpose_model_dir():
    """Where cellpose 4 keeps its weights (its own rule: $CELLPOSE_LOCAL_MODELS_PATH, else ~/.cellpose/models)."""
    import os
    env = os.environ.get("CELLPOSE_LOCAL_MODELS_PATH")
    return Path(env) if env else Path.home() / ".cellpose" / "models"


def cellpose_missing():
    """Why 'auto' does not use cellpose here (None when it does): the package, or its weights (about 1.2 GB, which
    'auto' never downloads; method='cellpose' downloads them once from Hugging Face, mouseland/cellpose-sam)."""
    import importlib.util
    from importlib.metadata import PackageNotFoundError, version
    if importlib.util.find_spec("cellpose") is None:
        return f"cellpose is not installed ({outside_lock_command('cellpose')})."
    try:
        major = int(version("cellpose").split(".")[0])
    except (PackageNotFoundError, ValueError):
        major = 0
    if major < 4:
        return f"cellpose {version('cellpose')} is installed; Cellpose-SAM needs cellpose 4 or later."
    if not (cellpose_model_dir() / CELLPOSE_MODEL).is_file():
        return (f"cellpose is installed but its model {CELLPOSE_MODEL} is not downloaded (in {cellpose_model_dir()}); "
                "method='cellpose' downloads it once (about 1.2 GB).")
    return None


def cellpose_ready():
    return cellpose_missing() is None


_CELLPOSE = {}


def _cellpose_model():
    """The Cellpose-SAM model, loaded once per process, on the GPU when there is one. Returns (model, gpu used)."""
    if "model" not in _CELLPOSE:
        try:
            from cellpose import models
        except ImportError:
            raise CalciumError("method 'cellpose' needs cellpose 4, which is not installed here "
                               f"({outside_lock_command('cellpose')}); use method='correlation'") from None
        try:
            local = cellpose_model_dir() / CELLPOSE_MODEL
            mdl = models.CellposeModel(gpu=True, pretrained_model=str(local) if local.is_file() else CELLPOSE_MODEL)
        except Exception as e:  # noqa: BLE001 - a download or device failure is the tool's error, said plainly
            raise CalciumError(f"cellpose could not load its model {CELLPOSE_MODEL} ({e}); use method='correlation'") \
                from None
        _CELLPOSE["model"], _CELLPOSE["gpu"] = mdl, bool(getattr(mdl, "gpu", False))
    return _CELLPOSE["model"], _CELLPOSE["gpu"]


def _f(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _mad_sd(v):
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    return float(1.4826 * np.median(np.abs(v - np.median(v)))) if len(v) else 0.0


def _nanmedian(v):
    v = np.asarray([x for x in v if x is not None], float)
    v = v[np.isfinite(v)]
    return float(np.median(v)) if len(v) else None


def _nanmean(v):
    v = np.asarray([x for x in v if x is not None], float)
    v = v[np.isfinite(v)]
    return float(np.mean(v)) if len(v) else None


def _two(v, what):
    v = _maybe_json(v)
    if v is None or v == "" or v == []:
        return None
    if isinstance(v, str):
        v = [float(x) for x in re.split(r"[,:\s]+", v.strip()) if x]
    if not isinstance(v, (list, tuple)) or len(v) != 2:
        raise CalciumError(f"{what} is [first, last]")
    return [float(v[0]), float(v[1])]


# ------------------------------------------------------------------- files
def find_movies(data_dir):
    from ..datafiles import data_files
    return data_files(data_dir, FRAME_SUFFIXES)


def timeseries_hint(path):
    from .ihc3d import timeseries_hint as h
    return h(path)


def frame_series_hint(names, min_files=MIN_FRAME_FILES):
    """{movie: n files} for file names that look like one file per frame (a shared prefix and a 3-6 digit frame
    number), with at least min_files files each."""
    rx = re.compile(T_PATTERN, re.I)
    groups = {}
    for n in names:
        if Path(n).suffix.lower() not in FRAME_SUFFIXES:
            continue
        m = rx.match(_stem(n))
        if m:
            groups.setdefault(m.group("movie"), []).append(n)
    return {k: len(v) for k, v in groups.items() if len(v) >= min_files}


def folder_has_movies(data_dir, max_files=4000):
    """A folder of calcium-imaging movies: TIFFs whose metadata has a time axis (or ScanImage files), or 20+ files
    named as frames of one movie, making up at least half of its image files; a plain multi-page TIFF counts when
    the experiment sheet talks about calcium imaging."""
    files = find_movies(data_dir)[:max_files]
    if not files:
        return False
    tifs = [p for p in files if p.suffix.lower() in STACK_SUFFIXES]
    frames = frame_series_hint([p.name for p in files])
    in_frames = sum(frames.values())
    rest = [p for p in tifs if not _frame_like(p.name, frames)][:40]
    hints = [timeseries_hint(p) for p in rest]
    movies = sum(h == "movie" for h in hints)
    pages = sum(h == "pages" for h in hints)
    n_units = len(rest) + len(frames)
    if n_units == 0:
        return False
    if movies + len(frames) >= max(1, n_units / 2) and (movies or in_frames):
        return True
    if pages and _sheet_says_calcium(data_dir):
        return True
    return False


def _frame_like(name, frames):
    m = re.match(T_PATTERN, _stem(name), re.I)
    return bool(m and m.group("movie") in frames)


CALCIUM_WORDS = ("calcium", "gcamp", "fluo-4", "fluo4", "fura-2", "fura2", "cal-520", "oregon green", "rhod-2",
                 "jrgeco", "rcamp", "δf/f", "df/f", "dff", "two-photon", "2-photon", "spontaneous activity",
                 "calcium transient", "frame rate", "neuropil")


def _sheet_says_calcium(data_dir):
    for p in sorted(Path(data_dir).iterdir()) if Path(data_dir).is_dir() else []:
        if p.is_file() and p.suffix.lower() in (".md", ".txt", ".yaml", ".yml"):
            try:
                t = p.read_text(errors="replace").lower()
            except OSError:
                continue
            if any(w in t for w in CALCIUM_WORDS):
                return True
    return False


class FrameSeries:
    """One file per frame, sorted by frame number: the same read() as TimeSeriesTiff."""

    def __init__(self, name, items):
        self.items = sorted(items)                 # [(t, path)]
        self.path = self.items[0][1]
        self.paths = [p for _, p in self.items]
        first = self._img(self.path)
        if first.ndim == 2:
            first = first[..., None]
        if first.ndim != 3 or first.shape[-1] > 4:
            raise CalciumError(f"{self.path.name}: a frame file must be one 2-D image (got shape {first.shape})")
        self.height, self.width, self.n_channels = first.shape
        self.dtype = first.dtype
        self.n_frames = len(self.items)
        ts = [t for t, _ in self.items]
        self.gaps = [t for t in range(ts[0], ts[-1] + 1) if t not in set(ts)][:20]
        self.axes, self.axes_source = "TYX", "file names (one file per frame)"
        self.frame_rate_hz = self.frame_rate_source = None
        self.channel_names, self.significant_bits, self.assumed = None, None, None
        self.pixel_um, self.pixel_source = None, None
        if self.path.suffix.lower() in STACK_SUFFIXES:
            import tifffile
            from .ihc import _read_pixel_size
            with tifffile.TiffFile(self.path) as t:
                ps, src = _read_pixel_size(t)
            if ps:
                self.pixel_um, self.pixel_source = float(ps), src
        self.memmapped = False

    @staticmethod
    def _img(p):
        if p.suffix.lower() in STACK_SUFFIXES:
            import tifffile
            return np.asarray(tifffile.imread(p))
        from PIL import Image
        with Image.open(p) as im:
            return np.asarray(im)

    def read(self, t0, t1):
        out = []
        for _, p in self.items[t0:t1]:
            a = self._img(p)
            if a.ndim == 2:
                a = a[..., None]
            if a.shape != (self.height, self.width, self.n_channels):
                raise CalciumError(f"{p.name}: frame size {a.shape} differs from the first frame "
                                   f"{(self.height, self.width, self.n_channels)}")
            out.append(a)
        return np.stack(out, 0) if out else np.zeros((0, self.height, self.width, self.n_channels), self.dtype)

    def close(self):
        pass


def _is_single_frame(p):
    """One 2-D image (a PNG, or a TIFF with one page of up to 4 samples)."""
    if p.suffix.lower() not in STACK_SUFFIXES:
        return True
    try:
        import tifffile
        with tifffile.TiffFile(p) as t:
            s = t.series[0]
            return len(t.pages) == 1 and (len(s.shape) == 2 or (len(s.shape) == 3 and min(s.shape) <= 4))
    except Exception:  # noqa: BLE001
        return False


def _open_sources(paths, pattern, pages_are):
    """[(name, source)] and [unreadable]: multi-frame TIFFs one movie each, single-frame files grouped by name."""
    rx = re.compile(pattern, re.I)
    groups, out, bad = OrderedDict(), [], []
    for p in sorted(Path(x) for x in paths):
        if p.suffix.lower() not in FRAME_SUFFIXES:
            bad.append({"file": p.name, "error": "not a TIFF/PNG movie or frame"})
            continue
        m = rx.match(_stem(p))
        if m:
            groups.setdefault(m.group("movie"), []).append((int(m.group("t")), p))
    single = {}
    for movie, items in groups.items():                  # a numbered series of single frames (checked on the first)
        if len(items) >= 2 and _is_single_frame(sorted(items)[0][1]):
            single[movie] = items
    in_groups = {p for items in single.values() for _, p in items}
    for p in sorted(Path(x) for x in paths):
        if p in in_groups or p.suffix.lower() not in STACK_SUFFIXES:
            if p.suffix.lower() == ".png" and p not in in_groups:
                bad.append({"file": p.name, "error": "a single PNG frame is not a movie"})
            continue
        try:
            out.append((_stem(p), TimeSeriesTiff(p, pages_are=pages_are)))
        except Exception as e:  # noqa: BLE001 - an unreadable file is reported, the rest load
            bad.append({"file": p.name, "error": f"{e}"[:300]})
    for movie, items in single.items():
        try:
            out.append((movie, FrameSeries(movie, items)))
        except Exception as e:  # noqa: BLE001
            bad += [{"file": p.name, "error": f"{e}"[:300]} for _, p in items[:5]]
    out.sort(key=lambda x: str(x[1].path))
    return out, bad


# ------------------------------------------------------------------- ImageJ ROI sets
def _imagej_roi(data, shape):
    """One ImageJ .roi (polygon, rect, oval, freehand, traced, polyline areas) as a boolean mask of `shape`."""
    from skimage.draw import ellipse, polygon
    if data[:4] != b"Iout":
        raise CalciumError("not an ImageJ ROI (no 'Iout' header)")

    def i16(o):
        return int.from_bytes(data[o:o + 2], "big", signed=True)

    def u16(o):
        return int.from_bytes(data[o:o + 2], "big", signed=False)
    typ = data[6]
    top, left, bottom, right = i16(8), i16(10), i16(12), i16(14)
    n = u16(16)
    options = u16(50)
    mask = np.zeros(shape, bool)
    if typ == 1:                                           # rectangle
        mask[max(0, top):max(0, bottom), max(0, left):max(0, right)] = True
    elif typ == 2:                                         # oval
        rr, cc = ellipse((top + bottom - 1) / 2, (left + right - 1) / 2, (bottom - top) / 2, (right - left) / 2,
                         shape=shape)
        mask[rr, cc] = True
    elif typ in (0, 7, 8, 4, 5) and n >= 3:
        if options & 128:                                  # subpixel coordinates (floats after the integer ones)
            base = 64 + 4 * n
            xs = np.frombuffer(data[base:base + 4 * n], ">f4").astype(float)
            ys = np.frombuffer(data[base + 4 * n:base + 8 * n], ">f4").astype(float)
        else:
            xs = np.array([i16(64 + 2 * k) for k in range(n)], float) + left
            ys = np.array([i16(64 + 2 * n + 2 * k) for k in range(n)], float) + top
        rr, cc = polygon(ys, xs, shape=shape)
        mask[rr, cc] = True
    else:
        raise CalciumError(f"ImageJ ROI type {typ} is not an area (polygon, rectangle, oval, freehand)")
    return mask


def read_labels(path, shape):
    """A label image (integers, 0 = background) of `shape` from a TIFF/PNG/NPY label image or an ImageJ ROI set."""
    path = Path(path)
    suf = path.suffix.lower()
    if suf in (".roi", ".zip"):
        blobs = []
        if suf == ".zip":
            with zipfile.ZipFile(path) as z:
                for n in sorted(z.namelist()):
                    if n.lower().endswith(".roi"):
                        blobs.append(z.read(n))
        else:
            blobs.append(path.read_bytes())
        lab = np.zeros(shape, np.int32)
        for k, b in enumerate(blobs, 1):
            m = _imagej_roi(b, shape)
            lab[m & (lab == 0)] = k
        return lab
    if suf == ".npy":
        lab = np.load(path, allow_pickle=False)
    elif suf in STACK_SUFFIXES:
        import tifffile
        lab = np.asarray(tifffile.imread(path))
    else:
        from PIL import Image
        with Image.open(path) as im:
            lab = np.asarray(im)
    lab = np.squeeze(lab)
    if lab.ndim != 2:
        raise CalciumError(f"{path.name}: a label image is one 2-D image of integer labels (got {lab.shape})")
    if lab.dtype == bool or (lab.max() == 1 and lab.min() == 0):
        lab = ndi.label(lab > 0)[0]
    if lab.shape != tuple(shape):
        raise CalciumError(f"{path.name}: label image {lab.shape} does not match the frames {tuple(shape)}")
    return lab.astype(np.int32)


# ------------------------------------------------------------------- numerics
def _bandpass(shape, lo=1.0, hi=None):
    """Transfer function of a difference of Gaussians (sigma lo and hi px) on the full fft2 grid."""
    Y, X = shape
    hi = hi or max(4.0, min(Y, X) / 4)
    fy = np.fft.fftfreq(Y)[:, None]
    fx = np.fft.fftfreq(X)[None, :]
    f2 = fy ** 2 + fx ** 2
    return (np.exp(-2 * np.pi ** 2 * lo ** 2 * f2) - np.exp(-2 * np.pi ** 2 * hi ** 2 * f2)).astype(np.float32)


def _fft2(a):
    import scipy.fft as sf
    return sf.fft2(np.asarray(a, np.float32), workers=1)


def _ifft2r(F):
    import scipy.fft as sf
    return sf.ifft2(F, workers=1).real.astype(np.float32)


def _corr_f(a, b):
    """Pearson-like correlation of two band-passed images given as fft2 arrays (the band-pass removes the mean)."""
    num = float(np.real(np.vdot(a, b)))
    den = float(np.sqrt(np.real(np.vdot(a, a)) * np.real(np.vdot(b, b))))
    return num / den if den > 0 else 0.0


def _ramp(shape):
    Y, X = shape
    return np.fft.fftfreq(Y)[:, None].astype(np.float32), np.fft.fftfreq(X)[None, :].astype(np.float32)


def _phase_shift(F, shift, ramp):
    """fft2 F of an image shifted by (dy, dx) px (subpixel; the content moves by +dy rows, +dx columns)."""
    fy, fx = ramp
    return F * np.exp((-2j * np.pi) * (fy * np.float32(shift[0]) + fx * np.float32(shift[1]))).astype(np.complex64)


def _register(ref_b, Fb, upsample):
    """Shift (dy, dx) that registers the moving image (band-passed fft2 Fb) onto the reference (band-passed fft2
    ref_b): skimage's phase_cross_correlation in the Fourier domain, without phase normalization (more robust for
    noisy fluorescence frames)."""
    from skimage.registration import phase_cross_correlation
    sh, _, _ = phase_cross_correlation(ref_b, Fb, space="fourier", upsample_factor=upsample, normalization=None)
    return np.asarray(sh, float)


class _RegFilter:
    """The image the registration compares (MOTION_*): hot pixels removed (pixels of the mean image far above their
    3 x 3 median, replaced by the mean of their four neighbours in every frame), the vignetting divided out
    (the movie's mean image blurred by an eighth of the frame), the frame edges tapered (Tukey window, so the fixed
    frame border does not pull the shift to zero), then a band-pass from MOTION_LO_FRAC to MOTION_HI_FRAC of a cell
    diameter with the zero-frequency row and column removed (fixed row/column sensor patterns)."""

    def __init__(self, wk, d):
        from scipy.signal.windows import tukey
        T, Y, X = wk.shape
        idx = np.unique(np.linspace(0, T - 1, min(T, 200)).astype(int))
        mean = wk[idx].mean(0).astype(np.float32)
        res = mean - ndi.median_filter(mean, 3)
        sd = _mad_sd(res.ravel())
        hy, hx = np.nonzero(res > max(6 * sd, 1e-6))
        keep = (hy > 0) & (hy < Y - 1) & (hx > 0) & (hx < X - 1)
        self.hot = (hy[keep], hx[keep])
        flat = ndi.gaussian_filter(mean, max(Y, X) / 8)
        flat = flat / max(float(flat.mean()), 1e-9)
        self.flat = np.where(flat > 0.05, flat, 0.05).astype(np.float32)
        self.win = (tukey(Y, 0.25)[:, None] * tukey(X, 0.25)[None, :]).astype(np.float32)
        lo = max(1.0, MOTION_LO_FRAC * d)
        hi = min(max(4.0, MOTION_HI_FRAC * d), max(4.0, min(Y, X) / 4))
        bp = _bandpass((Y, X), lo, hi)
        bp[0, :] = 0
        bp[:, 0] = 0
        self.bp = bp
        self.excl = max(2, int(round(lo * 2)))

    def __call__(self, frame):
        f = np.array(frame, np.float32)
        hy, hx = self.hot
        if len(hy):
            f[hy, hx] = 0.25 * (f[hy - 1, hx] + f[hy + 1, hx] + f[hy, hx - 1] + f[hy, hx + 1])
        f /= self.flat
        f = (f - float(f.mean())) * self.win
        return _fft2(f) * self.bp


def _register_q(ref_b, Fb, upsample, excl):
    """(shift, peak strength): the shift as _register, and the height of the cross-correlation peak above the rest of
    the correlation surface in robust SD (pixels within excl px of the peak left out). A weak peak (MOTION_PEAK_MIN)
    means the frame has too little structure in common with the reference to place it."""
    import scipy.fft as sf
    c = sf.ifft2(ref_b * np.conj(Fb), workers=1).real
    i, j = np.unravel_index(int(np.argmax(c)), c.shape)
    c = np.roll(c, (-i, -j), (0, 1))
    Y, X = c.shape
    keep = np.ones((Y, X), bool)
    for a in range(-excl, excl + 1):
        for b in range(-excl, excl + 1):
            keep[a % Y, b % X] = False
    rest = c[keep]
    med = float(np.median(rest))
    sd = 1.4826 * float(np.median(np.abs(rest - med)))
    q = (float(c[0, 0]) - med) / sd if sd > 0 else 0.0
    return _register(ref_b, Fb, upsample), q


def _rolling_percentile(x, w, q):
    """Rolling q-th percentile over w frames of each column of x (T, N), on block means (so the window spans about
    40 blocks), interpolated back to every frame."""
    x = np.asarray(x, float)
    T = x.shape[0]
    w = int(max(3, min(w, T)))
    b = max(1, w // 40)
    nb = max(1, T // b)
    xb = x[:nb * b].reshape(nb, b, -1).mean(1)
    wb = max(3, int(round(w / b)))
    fb = ndi.percentile_filter(xb, q, size=(wb, 1), mode="nearest")
    if b == 1:
        out = fb
        if T > nb:
            out = np.vstack([out, np.repeat(out[-1:], T - nb, 0)])
        return out
    centers = (np.arange(nb) + 0.5) * b - 0.5
    t = np.arange(T)
    return np.column_stack([np.interp(t, centers, fb[:, i]) for i in range(fb.shape[1])])


def _bleach_fit(t, y):
    """(loss %, tau, fitted curve) of an exponential decay a exp(-t/tau) + c fitted to the trace's slow lower
    envelope; loss = 1 - fit(end) / fit(start)."""
    from scipy.optimize import curve_fit
    y = np.asarray(y, float)
    n = len(y)
    if n < 10 or not np.isfinite(y).all():
        return None, None, None
    w = max(3, n // 10)
    env = ndi.percentile_filter(y, 20, size=w, mode="nearest")
    env = ndi.uniform_filter1d(env, max(3, w // 2), mode="nearest")
    t = np.asarray(t, float)
    span = max(t[-1] - t[0], 1e-9)

    def f(tt, a, tau, c):
        return a * np.exp(-(tt - t[0]) / tau) + c
    a0 = max(env[0] - env[-1], 1e-6)
    try:
        p, _ = curve_fit(f, t, env, p0=(a0, span / 3, max(env[-1], 1e-6)),
                         bounds=([0, span / 200, -np.inf], [np.inf, span * 50, np.inf]), maxfev=4000)
        fit = f(t, *p)
        tau = float(p[1])
    except Exception:  # noqa: BLE001 - no decay to fit: a straight line
        b, a = np.polyfit(t, env, 1)
        fit = a + b * t
        tau = None
    if fit[0] <= 0:
        return None, tau, fit
    loss = 100.0 * (1.0 - fit[-1] / fit[0])
    return float(loss), tau, fit


def _bh(p):
    p = np.asarray(p, float)
    n = len(p)
    if not n:
        return p
    o = np.argsort(p)
    q = p[o] * n / np.arange(1, n + 1)
    q = np.minimum.accumulate(q[::-1])[::-1]
    out = np.empty(n)
    out[o] = np.minimum(q, 1.0)
    return out


def _runs(mask):
    """[(start, stop)] of True runs in a 1-D boolean array (stop exclusive)."""
    m = np.concatenate([[False], np.asarray(mask, bool), [False]])
    d = np.diff(m.astype(np.int8))
    return list(zip(np.where(d == 1)[0], np.where(d == -1)[0]))


# ------------------------------------------------------------------- movie
class Movie:
    def __init__(self, name, src):
        self.name = name
        self.src = src
        self.paths = list(getattr(src, "paths", [src.path]))
        self.path = self.paths[0]
        self.sample, self.sample_source = name, "file name"
        self.data = {}                     # channel -> float32 (T, Y, X) working copy
        self.channels = []
        self.analysis_channel = None
        self.ratio = None                  # (numerator, denominator) channels in ratio mode
        self.frame_rate_hz = None
        self.frame_rate_source = None
        self.pixel_um, self.pixel_source = None, None
        self.spatial_bin = self.temporal_bin = 1
        self.crop, self.frame_range = None, None
        self.n_frames_file = src.n_frames
        self.vmax = None
        self.bit_depth, self.bit_depth_source = None, ""
        self.sat_count = None              # (Y, X) frames with a clipped pixel in the bin
        self.mean_trace = None             # field mean per frame (before motion correction)
        self.sha = None
        self.assumed = getattr(src, "assumed", None)
        self.shifts = None
        self.shift_r = None
        self.valid = None
        self.mean_img = self.max_img = self.corr_img = None
        self.soma_img = self._soma_key = None   # soma-scale correlation contrast (per diameter)
        self.labels = None
        self.rois = None                   # DataFrame
        self.diameter_px = None
        self.roi_method = None
        self.np_masks = None
        self.removed = {}                  # roi id -> reason
        self.tr = None                     # traces dict
        self.ev = None                     # per-event DataFrame
        self.stim = None
        self.sync = None
        self.qc = {}
        self.modality = None               # 'one_photon' / 'two_photon' (detect_rois), with the reason
        self.modality_info = {}

    @property
    def shape(self):
        a = self.work()
        return a.shape

    def work(self):
        """The movie the ROIs and traces are computed on: the analysis channel, or in ratio mode the sum of the two
        channels (registration and ROI detection)."""
        if self.ratio:
            key = "__sum__"
            if key not in self.data:
                self.data[key] = self.data[self.ratio[0]] + self.data[self.ratio[1]]
            return self.data[key]
        return self.data[self.analysis_channel]

    def duration_s(self):
        T = self.work().shape[0]
        return T / self.frame_rate_hz if self.frame_rate_hz else None

    def good_frames(self):
        """Frames with signal (blank frames are not part of the time used for rates)."""
        return self.work().shape[0] - len(getattr(self, "blank_frames", []) or [])

    def time(self):
        T = self.work().shape[0]
        return np.arange(T) / self.frame_rate_hz if self.frame_rate_hz else np.arange(T, dtype=float)


# ------------------------------------------------------------------- session
class CalciumSession:
    def __init__(self, store: ArtifactStore, data_dir=None):
        self.store = store
        self.data_dir = Path(data_dir) if data_dir else None
        self.movies: "OrderedDict[str, Movie]" = OrderedDict()
        self.findings: list[Finding] = []
        self.ops: list[dict] = []
        self.figures = True
        self.params = {}
        self.summary = None

    # ------------------------------------------------------------ helpers
    def _record(self, op, **kw):
        self.ops.append({"op": op, **kw})

    def _add(self, f: Finding):
        key = (f.code, tuple(sorted(map(str, f.samples))))
        self.findings = [g for g in self.findings if (g.code, tuple(sorted(map(str, g.samples)))) != key]
        self.findings.append(f)
        return f

    def _drop(self, code, samples):
        self.findings = [f for f in self.findings if not (f.code == code and list(f.samples) == list(samples))]

    def _need(self):
        if not self.movies:
            raise CalciumError("no movies loaded; call calcium_load first")

    def _names(self, images):
        self._need()
        images = _maybe_json(images)
        if isinstance(images, str):
            images = [images]
        if not images:
            return list(self.movies)
        out = []
        for n in images:
            key = str(n) if str(n) in self.movies else clean_id_part(_stem(str(n)))
            if key not in self.movies:
                hits = [k for k, m in self.movies.items() if str(n) in (m.sample, m.path.name)]
                if not hits:
                    raise CalciumError(f"unknown movie {n!r}; movies are {list(self.movies)}")
                out += hits
                continue
            out.append(key)
        return list(OrderedDict.fromkeys(out))

    def _P(self, m):
        return f"calcium/{m.name}"

    def _num(self, id, v, unit="", label="", tool="calcium"):
        if v is None:
            return
        self.store.number(id, v, unit, label, {"tool": tool})

    def sample_names(self):
        return sorted({m.sample for m in self.movies.values()})

    def roi_names(self):
        return {r for m in self.movies.values() if m.rois is not None for r in m.rois["roi"]}

    def is_excluded(self, n, excluded):
        m = self.movies[n]
        excluded = excluded or {}
        return next((excluded[k] for k in (n, m.sample, m.path.name, _stem(m.path)) if k in excluded), None)

    def _file(self, name):
        p = Path(str(name))
        if not p.is_absolute() and self.data_dir is not None:
            p = self.data_dir / p
        if not p.exists():
            raise CalciumError(f"no file {name}")
        return p

    # --------------------------------------------------------------- load
    def load(self, paths, frame_rate_hz=None, channel=None, channel_names=None, ratio_channels=None,
             pixel_size_um=None, sample_map=None, pages_are=None, frame_pattern=None, spatial_bin=None,
             temporal_bin=None, frame_range=None, crop=None, max_frames=None, bit_depth=None, offset=0.0):
        channel_names = _maybe_json(channel_names)
        if isinstance(channel_names, str):
            channel_names = [c.strip() for c in channel_names.split(",") if c.strip()]
        ratio_channels = _maybe_json(ratio_channels)
        if isinstance(ratio_channels, str):
            ratio_channels = [c.strip() for c in re.split(r"[,/]", ratio_channels) if c.strip()]
        if ratio_channels is not None and len(ratio_channels) != 2:
            raise CalciumError("ratio_channels is [numerator, denominator], e.g. ['340', '380'] for Fura-2")
        sample_map = {str(k): str(v) for k, v in (_maybe_json(sample_map) or {}).items()}
        if pages_are not in (None, "", "auto", "frames"):
            raise CalciumError("pages_are is 'frames' (or leave it out)")
        pages_are = "frames" if pages_are == "frames" else None
        if frame_rate_hz is not None:
            frame_rate_hz = _f(frame_rate_hz)
            if not frame_rate_hz or frame_rate_hz <= 0:
                raise CalciumError("frame_rate_hz must be a positive number (frames per second)")
        if pixel_size_um is not None and (not _f(pixel_size_um) or float(pixel_size_um) <= 0):
            raise CalciumError("pixel_size_um must be a positive number")
        for nm, v in (("spatial_bin", spatial_bin), ("temporal_bin", temporal_bin)):
            if v is not None and (int(v) != float(v) or int(v) < 1 or int(v) > 16):
                raise CalciumError(f"{nm} is a whole number from 1 to 16")
        if bit_depth is not None and int(bit_depth) not in (8, 10, 12, 13, 14, 16):
            raise CalciumError("bit_depth is 8, 10, 12, 13, 14 or 16")
        fr = _two(frame_range, "frame_range")
        cr = _maybe_json(crop)
        if cr is not None and cr != []:
            if not isinstance(cr, (list, tuple)) or len(cr) != 4:
                raise CalciumError("crop is [y0, y1, x0, x1] in pixels")
            cr = [int(x) for x in cr]
        else:
            cr = None
        if frame_pattern:
            try:
                re.compile(frame_pattern)
            except re.error as e:
                raise CalciumError(f"frame_pattern is not a valid regex: {e}") from None
            if "(?P<movie>" not in frame_pattern or "(?P<t>" not in frame_pattern:
                raise CalciumError("frame_pattern needs named groups movie and t, e.g. '(?P<movie>.+)_(?P<t>\\d+)'")
        sources, unreadable = _open_sources(paths, frame_pattern or T_PATTERN, pages_are)
        self.movies = OrderedDict()
        conflicts, notes = {}, []
        try:
            for name0, src in sources:
                name = clean_id_part(name0)
                if name in self.movies:
                    name = clean_id_part(src.path.name)
                m = Movie(name, src)
                try:
                    self._read_movie(m, frame_rate_hz, channel, channel_names, ratio_channels, pixel_size_um,
                                     spatial_bin, temporal_bin, fr, cr, max_frames, bit_depth, float(offset or 0.0),
                                     conflicts, notes)
                except (CalciumError, TimeSeriesError, ValueError) as e:
                    unreadable.append({"file": src.path.name, "error": f"{e}"[:300]})
                    continue
                smp = sample_map.get(src.path.name, sample_map.get(name0, sample_map.get(name)))
                m.sample = clean_id_part(smp or _sample_from_name(name0))
                m.sample_source = "sample_map" if smp else "file name"
                self.movies[name] = m
        finally:
            for _, src in sources:
                src.close()
        if not self.movies:
            raise CalciumError(f"no movie could be read: {unreadable[:6]}")
        if unreadable:
            self._add(Finding("calcium.unreadable_file", "warn",
                              f"{len(unreadable)} file(s) could not be used as movies and are left out: "
                              f"{[u['file'] for u in unreadable][:10]}.", [u["file"] for u in unreadable],
                              {"errors": unreadable[:20]}))
        if conflicts:
            ex = next(iter(conflicts.items()))
            self._add(Finding("calcium.frame_rate_conflict", "warn",
                              f"the frame rate given differs from the file's metadata by more than 5% in "
                              f"{len(conflicts)} movie(s) (e.g. {ex[0]}: {ex[1]}); the given value is used. Check "
                              "the acquisition settings: every rate, rise and decay time scales with it.",
                              list(conflicts), {"conflicts": conflicts}))
        found_ratio = {m.ratio for m in self.movies.values()}
        if ratio_channels is None and len(found_ratio) == 1 and None not in found_ratio:
            ratio_channels = list(found_ratio.pop())     # detected from the channel names: recorded as used
        self._record("load", files=[Path(p).name for p in paths], frame_rate_hz=frame_rate_hz, channel=channel,
                     channel_names=channel_names, ratio_channels=ratio_channels, pixel_size_um=pixel_size_um,
                     sample_map=sample_map or None, pages_are=pages_are, frame_pattern=frame_pattern,
                     spatial_bin=spatial_bin, temporal_bin=temporal_bin, frame_range=frame_range, crop=crop,
                     max_frames=max_frames, bit_depth=bit_depth, offset=offset or 0.0)
        self._load_checks(notes)
        for m in self.movies.values():
            P = self._P(m)
            T = m.work().shape[0]
            self._num(f"{P}/frames", T, "", f"frames analysed in {m.name}", "calcium_load")
            self._num(f"{P}/frame_rate_hz", m.frame_rate_hz, "Hz", f"frame rate of {m.name} ({m.frame_rate_source})",
                      "calcium_load")
            self._num(f"{P}/duration_s", m.duration_s(), "s", f"duration of {m.name}", "calcium_load")
            self._num(f"{P}/pixel_um", m.pixel_um, "um", f"pixel size of {m.name} after binning ({m.pixel_source})",
                      "calcium_load")
        return self.describe()

    def _read_movie(self, m, rate, channel, channel_names, ratio_channels, pixel, sb, tb, fr, cr, max_frames,
                    bit_depth, offset, conflicts, notes):
        src = m.src
        names = list(channel_names) if channel_names else list(src.channel_names or [])
        names = names[:src.n_channels] + [f"c{i}" for i in range(len(names), src.n_channels)]
        m.channels = [str(c).lower() for c in names]
        # which channels to read: the analysis channel, or the ratio pair
        ratio = None
        if ratio_channels:
            ratio = [self._chan(m, c) for c in ratio_channels]
        elif len(m.channels) == 2 and {_ratio_wl(c) for c in m.channels} == {340, 380} and channel is None:
            ratio = sorted(m.channels, key=_ratio_wl)
        if ratio:
            m.ratio = tuple(ratio)
            use = list(ratio)
        else:
            m.analysis_channel = self._chan(m, channel) if channel is not None else m.channels[0]
            use = [m.analysis_channel]
        ci = [m.channels.index(c) for c in use]
        # frame rate and pixel size
        if rate:
            if src.frame_rate_hz and abs(src.frame_rate_hz - rate) / rate > 0.05:
                conflicts[m.name] = {"file_hz": round(src.frame_rate_hz, 4), "given_hz": rate}
            m.frame_rate_hz, m.frame_rate_source = float(rate), "argument"
        elif src.frame_rate_hz:
            m.frame_rate_hz, m.frame_rate_source = float(src.frame_rate_hz), src.frame_rate_source
        if pixel:
            m.pixel_um, m.pixel_source = float(pixel), "argument"
        elif src.pixel_um:
            m.pixel_um, m.pixel_source = float(src.pixel_um), src.pixel_source
        T0 = src.n_frames
        t0, t1 = 0, T0
        if fr:
            t0, t1 = int(fr[0]), int(fr[1]) + 1
            if not 0 <= t0 < t1 <= T0:
                raise CalciumError(f"{m.name}: frame_range {fr} is outside frames 0-{T0 - 1}")
        if max_frames:
            t1 = min(t1, t0 + int(max_frames))
        Y, X = src.height, src.width
        y0, y1, x0, x1 = 0, Y, 0, X
        if cr:
            y0, y1, x0, x1 = cr
            if not (0 <= y0 < y1 <= Y and 0 <= x0 < x1 <= X):
                raise CalciumError(f"{m.name}: crop {cr} is outside the {Y} x {X} frame")
        sb = int(sb or 1)
        tb = int(tb or 1)
        auto = []
        est = (t1 - t0) / tb * ((y1 - y0) // sb) * ((x1 - x0) // sb) * 4 * len(use)
        if est > MAX_WORK_BYTES:
            if tb == 1 and m.frame_rate_hz and m.frame_rate_hz >= 8:
                tb = int(min(math.ceil(est / MAX_WORK_BYTES), max(1, m.frame_rate_hz // 4)))
                auto.append(f"temporal_bin={tb}")
            est = (t1 - t0) / tb * ((y1 - y0) // sb) * ((x1 - x0) // sb) * 4 * len(use)
            while est > MAX_WORK_BYTES and sb < 8:
                sb += 1
                est = (t1 - t0) / tb * ((y1 - y0) // sb) * ((x1 - x0) // sb) * 4 * len(use)
                auto = [a for a in auto if not a.startswith("spatial")] + [f"spatial_bin={sb}"]
            if est > MAX_WORK_BYTES:
                raise CalciumError(f"{m.name}: too large to analyse ({est / 1e9:.1f} GB as float32 after binning); "
                                   "give frame_range, crop, spatial_bin or temporal_bin")
            notes.append({"movie": m.name, "auto": auto, "gb": round(est / 1e9, 2)})
        nT = (t1 - t0) // tb
        if nT < 2:
            raise CalciumError(f"{m.name}: fewer than 2 frames after binning")
        Yb, Xb = (y1 - y0) // sb, (x1 - x0) // sb
        m.spatial_bin, m.temporal_bin, m.crop = sb, tb, ([y0, y1, x0, x1] if cr else None)
        m.frame_range = [t0, t1 - 1] if (fr or max_frames) else None
        if m.frame_rate_hz and tb > 1:
            m.frame_rate_hz = m.frame_rate_hz / tb
            m.frame_rate_source = f"{m.frame_rate_source}, / temporal_bin {tb}"
        if m.pixel_um and sb > 1:
            m.pixel_um = m.pixel_um * sb
            m.pixel_source = f"{m.pixel_source}, x spatial_bin {sb}"
        dt = np.dtype(src.dtype)
        levels = []
        if np.issubdtype(dt, np.integer):
            imax = float(np.iinfo(dt).max)
            levels = sorted({float(2 ** b - 1) for b in (8, 10, 12, 13, 14, 16) if 2 ** b - 1 <= imax} | {imax})
        out = {c: np.empty((nT, Yb, Xb), np.float32) for c in use}
        sat = {L: np.zeros((Yb, Xb), np.int32) for L in levels}
        mx = -np.inf
        frame_bytes = Y * X * src.n_channels * dt.itemsize
        chunk = max(tb, int(max(1, 256e6 // max(frame_bytes, 1)) // tb * tb))
        h = hashlib.sha256(str((src.n_frames, Y, X)).encode())
        k = 0
        for a in range(t0, t0 + nT * tb, chunk):
            b = min(a + chunk, t0 + nT * tb)
            raw = src.read(a, b)[:, y0:y1, x0:x1][..., ci]
            if a == t0:
                h.update(np.ascontiguousarray(raw[: min(len(raw), 8)]).tobytes())
            if levels:
                mx = max(mx, float(raw.max()))
                for L in levels:
                    if L <= mx:
                        hit = (raw >= L).any(-1)
                        if sb > 1:
                            hit = hit[:, :Yb * sb, :Xb * sb].reshape(len(raw), Yb, sb, Xb, sb).any((2, 4))
                        sat[L] += hit.sum(0).astype(np.int32)
            else:
                mx = max(mx, float(np.nanmax(raw)))
            f = raw.astype(np.float32)
            if offset:
                f -= np.float32(offset)
            if sb > 1:
                f = f[:, :Yb * sb, :Xb * sb].reshape(len(f), Yb, sb, Xb, sb, len(use)).mean((2, 4))
            n = len(f) // tb
            if tb > 1:
                f = f[:n * tb].reshape(n, tb, Yb, Xb, len(use)).mean(1)
            for j, c in enumerate(use):
                out[c][k:k + n] = f[..., j]
            k += n
        m.data = {c: out[c][:k] for c in use}
        m.sha = h.hexdigest()
        if levels:
            if bit_depth:
                m.bit_depth, m.bit_depth_source = int(bit_depth), "given"
            elif src.significant_bits and int(src.significant_bits) < dt.itemsize * 8:
                m.bit_depth, m.bit_depth_source = int(src.significant_bits), "OME SignificantBits"
            else:
                bd = fl.infer_bit_depth(mx, dt) if dt == np.uint16 else None
                if bd:
                    m.bit_depth, m.bit_depth_source = bd, "inferred from the largest value"
            m.vmax = float(2 ** m.bit_depth - 1) if m.bit_depth else float(np.iinfo(dt).max)
            L = max([x for x in levels if x <= m.vmax] or [levels[-1]])
            m.sat_count = sat.get(L, np.zeros((Yb, Xb), np.int32))
            if m.vmax < mx:
                m.sat_count = np.zeros((Yb, Xb), np.int32)
        else:
            m.vmax, m.sat_count = None, np.zeros((Yb, Xb), np.int32)
        m.dtype = str(dt)
        wk = m.work()
        m.mean_trace = wk.reshape(len(wk), -1).mean(1).astype(float)
        # blank frames (dropped frames, a closed shutter: no signal) break registration and dF/F; they are replaced by
        # the mean of the other frames (no event can arise there) and left out of the time used for rates
        fsd = wk.reshape(len(wk), -1).std(1)
        med_m = float(np.median(m.mean_trace))
        blank = (m.mean_trace <= 0.2 * med_m) | (fsd <= 1e-6 * max(float(np.median(fsd)), 1e-12))
        if blank.any() and blank.sum() < len(wk) / 2:
            for c in list(m.data):
                arr = m.data[c]
                arr[blank] = arr[~blank].mean(0)
            m.data.pop("__sum__", None)
            wk = m.work()
            m.mean_trace = wk.reshape(len(wk), -1).mean(1).astype(float)
        m.blank_frames = [int(t) for t in np.where(blank)[0]] if blank.sum() < len(wk) / 2 else []
        m.valid = np.ones(wk.shape[1:], bool)
        m.shifts = np.zeros((len(wk), 2))
        if getattr(src, "gaps", None):
            notes.append({"movie": m.name, "gaps": src.gaps})

    def _chan(self, m, c):
        key = str(c).strip().lower()
        if key in m.channels:
            return key
        nk = fl.norm_channel(key)
        for x in m.channels:
            if fl.norm_channel(x) == nk:
                return x
        if re.fullmatch(r"c?\d+", key) and int(key.lstrip("c")) < len(m.channels) and not re.fullmatch(r"\d{3}", key):
            return m.channels[int(key.lstrip("c"))]
        raise CalciumError(f"{m.name} has no channel {c!r}; channels are {m.channels}")

    def _load_checks(self, notes):
        ms = list(self.movies.values())
        norate = [m.name for m in ms if not m.frame_rate_hz]
        if norate:
            self._add(Finding("calcium.no_frame_rate", "warn",
                              f"{len(norate)} movie(s) have no frame rate ({norate[:6]}): event counts and amplitudes "
                              "are reported, but no event rates, rise or decay times, and the baseline window is in "
                              "frames. Give frame_rate_hz to calcium_load from the sheet or the acquisition "
                              "software.", norate, {}))
        else:
            self._drop("calcium.no_frame_rate", norate)
        few = {m.name: m.work().shape[0] for m in ms if m.work().shape[0] < MIN_FRAMES}
        if few:
            self._add(Finding("calcium.few_frames", "warn", f"{len(few)} movie(s) have fewer than {MIN_FRAMES} frames "
                              f"({few}): too short for a baseline or event detection.", list(few), {"frames": few}))
        assumed = {m.name: m.assumed for m in ms if m.assumed}
        if assumed:
            self._add(Finding("calcium.axes_assumed", "info",
                              f"{len(assumed)} file(s) do not store their axes, so their pages were read as frames "
                              f"({list(assumed)[:6]}). If the pages are z planes or channels, the analysis is wrong.",
                              list(assumed), {"notes": assumed}))
        auto = [n for n in notes if n.get("auto")]
        if auto:
            self._add(Finding("calcium.downsampled", "info",
                              "large movie(s) were binned on reading to fit in memory: " + "; ".join(
                                  f"{n['movie']}: {', '.join(n['auto'])}" for n in auto) + ". Rates and kinetics use "
                              "the binned frame rate; give frame_range or crop to keep full resolution.",
                              [n["movie"] for n in auto], {"binning": auto}))
        blank = {m.name: m.blank_frames for m in ms if getattr(m, "blank_frames", None)}
        if blank:
            self._add(Finding("calcium.blank_frames", "warn",
                              f"{len(blank)} movie(s) contain blank frames (no signal: dropped frames or a closed "
                              "shutter): " + "; ".join(f"{n}: {len(v)} frame(s) from {v[0]} to {v[-1]}"
                                                       for n, v in list(blank.items())[:6])
                              + ". They were replaced by the movie's mean image (so no event arises there) and left "
                              "out of the time used for rates; check the acquisition log.", list(blank),
                              {"frames": {n: v[:200] for n, v in blank.items()}}))
        gaps = [n for n in notes if n.get("gaps")]
        if gaps:
            self._add(Finding("calcium.missing_frames", "warn",
                              "frame files are missing from a numbered series: " + "; ".join(
                                  f"{n['movie']}: {n['gaps'][:8]}" for n in gaps) + ". Times after a gap are shifted.",
                              [n["movie"] for n in gaps], {"gaps": gaps}))
        by = {}
        for m in ms:
            by.setdefault(m.sha, []).append(m.name)
        dups = [v for v in by.values() if len(v) > 1]
        if dups:
            self._add(Finding("calcium.duplicate_movie", "warn",
                              f"identical pixel data in {dups}: the same recording saved twice counts as two fields. "
                              "Keep one.", [n for d in dups for n in d], {"groups": dups}))

    def describe(self):
        rows = []
        for m in self.movies.values():
            T, Y, X = m.work().shape
            rows.append({"movie": m.name, "sample": m.sample, "files": len(m.paths), "file": m.path.name,
                         "frames": T, "frames_in_file": m.n_frames_file, "height": Y, "width": X,
                         "channels": m.channels, "analysis": ("ratio " + "/".join(m.ratio)) if m.ratio
                         else m.analysis_channel, "frame_rate_hz": _r(m.frame_rate_hz, 4),
                         "frame_rate_source": m.frame_rate_source, "duration_s": _r(m.duration_s(), 2),
                         "pixel_um": _r(m.pixel_um, 4), "pixel_source": m.pixel_source,
                         "spatial_bin": m.spatial_bin, "temporal_bin": m.temporal_bin,
                         "axes_source": m.src.axes_source, "dtype": m.dtype, "bit_depth": m.bit_depth,
                         "memory_mapped": bool(getattr(m.src, "memmapped", False)),
                         "assumed": m.assumed})
        return {"n_movies": len(rows), "movies": rows,
                "note": "frames and frame rate are after any temporal binning; pixel size after spatial binning"}

    # ------------------------------------------------------------ motion
    def motion_correct(self, images=None, reference_frames=None, max_shift_px=None, upsample=10):
        names = self._names(images)
        out = []
        for n in names:
            out.append(self._motion_one(self.movies[n], reference_frames, max_shift_px, int(upsample or 10)))
        self._record("motion_correct", images=images, reference_frames=reference_frames, max_shift_px=max_shift_px,
                     upsample=upsample)
        return {"movies": out}

    def _motion_one(self, m, reference_frames, max_shift_px, upsample):
        if m.qc.get("motion"):
            raise CalciumError(f"{m.name} is already motion-corrected (largest shift "
                               f"{m.qc['motion']['max_shift_px']:.1f} px); call calcium_load again to redo it with "
                               "other settings")
        wk = m.work()
        T, Y, X = wk.shape
        shape = (Y, X)
        bp = _bandpass(shape)              # the correlation-with-reference measure (residual motion), as before
        ramp = _ramp(shape)
        rfil = _RegFilter(wk, m.diameter_px or self._default_diameter(m))
        nref = int(min(T, max(10, min(100, T // 10))))
        rf = _two(reference_frames, "reference_frames")
        if rf:
            s0 = int(rf[0])
            seg = slice(s0, min(T, int(rf[1]) + 1))
            how = "given frames"
        else:
            starts = np.unique(np.linspace(0, T - nref, min(12, max(1, T // nref))).astype(int))
            best, bs = -np.inf, 0
            for s in starts:
                mean_b = rfil(wk[s:s + nref].mean(0))
                sc = np.mean([_corr_f(mean_b, rfil(wk[t])) for t in range(s, s + nref, max(1, nref // 20))])
                if sc > best:
                    best, bs = sc, s
            seg = slice(bs, bs + nref)
            how = f"most stable segment (frames {bs}-{bs + nref - 1})"

        def segment_ref():
            ref_b = rfil(wk[seg].mean(0))
            for _ in range(2):                             # refine: register the segment onto its own mean
                acc = np.zeros(shape, np.complex128)
                for t in range(seg.start, seg.stop):
                    Fb = rfil(wk[t])
                    acc += _phase_shift(Fb, _register(ref_b, Fb, upsample), ramp)
                ref_b = (acc / (seg.stop - seg.start)).astype(np.complex64)
            return ref_b

        lim = float(max_shift_px) if max_shift_px else max(Y, X) / 4
        ref_b = segment_ref()
        shifts, q = np.zeros((T, 2)), np.zeros(T)
        for t in range(T):
            shifts[t], q[t] = _register_q(ref_b, rfil(wk[t]), upsample, rfil.excl)
        ok = (q >= MOTION_PEAK_MIN) & (np.abs(shifts).max(1) <= lim)
        if (~ok).sum() > 0.05 * T and ok.sum() >= 10:
            # a noisy reference (a short or dim segment): average the well-placed frames of the whole movie (up to
            # 300, spread over it) at their shifts, and register again on that reference
            use = np.nonzero(ok)[0]
            use = use[np.unique(np.linspace(0, len(use) - 1, min(len(use), 300)).astype(int))]
            acc = np.zeros(shape, np.complex128)
            for t in use:
                acc += _phase_shift(rfil(wk[t]), shifts[t], ramp)
            ref_b = (acc / len(use)).astype(np.complex64)
            for t in range(T):
                shifts[t], q[t] = _register_q(ref_b, rfil(wk[t]), upsample, rfil.excl)
            how += ", then the whole movie"
        weak = [t for t in range(T) if q[t] < MOTION_PEAK_MIN or np.abs(shifts[t]).max() > lim]
        averaged, still = [], []
        h = MOTION_AVG_FRAMES // 2
        for t in weak:
            # too little structure in one frame: the mean of the frames around it
            s2, q2 = _register_q(ref_b, rfil(wk[max(0, t - h):min(T, t + h + 1)].mean(0)), upsample, rfil.excl)
            if q2 >= MOTION_PEAK_MIN and np.abs(s2).max() <= lim:
                shifts[t], q[t] = s2, q2
                averaged.append(int(t))
            else:
                still.append(int(t))
        # still weak: the shift interpolated from the well-placed frames on either side; a frame whose own estimate
        # disagrees with it by more than a third of a cell (or is out of range) could not be placed and is failed
        failed = []
        weak_frames = list(still)
        unreliable = len(still) > MOTION_UNRELIABLE_FRAC * T
        if still:
            good = np.setdiff1d(np.arange(T), still)
            interp = np.zeros((len(still), 2))
            if len(good):
                for k in range(2):
                    interp[:, k] = np.interp(still, good, shifts[good, k])
            lim_iso = max(3.0, 0.3 * self._default_diameter(m))
            off = (np.hypot(*(shifts[still] - interp).T) > lim_iso) | (np.abs(shifts[still]).max(1) > lim)
            if unreliable:
                shifts[:] = 0.0               # left uncorrected and reported as a whole (calcium.motion_unreliable)
            else:
                shifts[np.array(still)[off]] = interp[off]
                failed = [t for t, o in zip(still, off) if o]
        for t in range(T):
            wk[t] = _ifft2r(_phase_shift(_fft2(wk[t]), shifts[t], ramp))
            if m.ratio:
                for c in m.ratio:
                    m.data[c][t] = _ifft2r(_phase_shift(_fft2(m.data[c][t]), shifts[t], ramp))
        # an isolated shift far from its neighbours' (a frame the registration could not lock on: too little
        # structure) is a failure, not motion: it is replaced by the running median of the shifts (5 frames)
        if T >= 5:
            med5 = ndi.median_filter(shifts, size=(5, 1), mode="nearest")
            lim_iso = max(3.0, 0.3 * self._default_diameter(m))
            iso = np.where(np.hypot(*(shifts - med5).T) > lim_iso)[0]
            for t in iso:
                delta = med5[t] - shifts[t]
                wk[t] = _ifft2r(_phase_shift(_fft2(wk[t]), delta, ramp))
                if m.ratio:
                    for c in m.ratio:
                        m.data[c][t] = _ifft2r(_phase_shift(_fft2(m.data[c][t]), delta, ramp))
                shifts[t] = med5[t]
            failed = sorted(set(failed) | {int(t) for t in iso})
        ref = wk[seg].mean(0)
        ref_q = _fft2(ref) * bp
        r = np.array([_corr_f(ref_q, _fft2(wk[t]) * bp) for t in range(T)])
        m.shifts, m.shift_r = shifts, r
        dy, dx = shifts[:, 0], shifts[:, 1]
        top, bot = int(math.ceil(max(0.0, dy.max()))), int(math.ceil(max(0.0, -dy.min())))
        left, right = int(math.ceil(max(0.0, dx.max()))), int(math.ceil(max(0.0, -dx.min())))
        valid = np.zeros(shape, bool)
        valid[top:Y - bot, left:X - right] = True
        m.valid = valid
        disp = np.hypot(dy - np.median(dy), dx - np.median(dx))
        jump = np.r_[0.0, np.hypot(np.diff(dy), np.diff(dx))]
        # residual motion: how well each corrected frame's fine structure (sign of a 1-4 px difference of Gaussians)
        # agrees with the reference's. Cells lighting up keep that pattern (a correlation of intensities does not:
        # it drops whenever many cells fire), while out-of-plane motion, blur or a failed registration change it.
        # Abrupt drops against the running median count; slow declines (bleaching) do not.
        med = float(np.median(r))
        rb = ndi.gaussian_filter(ref, 1.0) - ndi.gaussian_filter(ref, 4.0)
        rs = np.sign(rb[valid]) if valid.any() else np.sign(rb.ravel())
        agree = np.zeros(T)
        for t in range(T):
            fb = ndi.gaussian_filter(wk[t], 1.0) - ndi.gaussian_filter(wk[t], 4.0)
            agree[t] = 2.0 * float(np.mean(np.sign(fb[valid] if valid.any() else fb.ravel()) == rs)) - 1.0
        loc = ndi.median_filter(agree, size=min(T, max(15, int(round((m.frame_rate_hz or 10) * 5)) | 1)), mode="nearest")
        dev = agree - loc
        sd = _mad_sd(dev)
        resid = [int(t) for t in np.where((dev < -RESIDUAL_Z * max(sd, 1e-3)) & (dev < -0.05))[0]]
        m.structure_agreement = agree
        m.qc["motion"] = {"reference": how, "max_shift_px": float(np.abs(shifts).max()),
                          "max_displacement_px": float(disp.max()), "mean_displacement_px": float(disp.mean()),
                          "max_jump_px": float(jump.max()), "jump_frames": [], "residual_frames": resid,
                          "failed_frames": failed, "r_median": med, "border_px": [top, bot, left, right],
                          "peak_strength_median": float(np.median(q)), "averaged_frames": averaged,
                          "weak_frames": weak_frames, "unreliable": bool(unreliable)}
        P = f"{self._P(m)}/motion"
        self._num(f"{P}/max_shift_px", float(np.abs(shifts).max()), "px", f"largest frame shift in {m.name}",
                  "calcium_motion_correct")
        self._num(f"{P}/mean_displacement_px", float(disp.mean()), "px", f"mean displacement of {m.name}",
                  "calcium_motion_correct")
        self._num(f"{P}/residual_motion_frames", len(resid), "", f"frames of {m.name} with residual motion",
                  "calcium_motion_correct")
        self.store.table(f"{P}/shifts", pd.DataFrame({"frame": np.arange(T), "dy_px": dy, "dx_px": dx,
                                                      "corr_with_reference": r, "structure_agreement": agree,
                                                      "peak_strength": q}),
                         f"per-frame rigid shifts of {m.name}", {"tool": "calcium_motion_correct"})
        # mean image and the field mean after correction
        m.mean_trace = wk[:, valid].mean(1).astype(float) if valid.any() else m.mean_trace
        m.corr_img = m.soma_img = None        # summary images are recomputed on the corrected movie
        self._motion_findings(m)
        if self.figures:
            self._motion_figure(m)
        return {"movie": m.name, "reference": how, "max_shift_px": _r(np.abs(shifts).max(), 2),
                "max_displacement_px": _r(disp.max(), 2), "max_jump_px": _r(jump.max(), 2),
                "residual_motion_frames": resid[:20], "n_residual_motion_frames": len(resid),
                "failed_frames": failed[:20], "border_left_out_px": [top, bot, left, right],
                "registration": {"peak_strength_median": _r(float(np.median(q)), 1),
                                 "frames_registered_as_a_mean": len(averaged),
                                 "frames_interpolated": len(weak_frames), "unreliable": bool(unreliable)},
                "ids": {"shifts": f"{P}/shifts", "max_shift": f"{P}/max_shift_px"}}

    def _motion_findings(self, m):
        q = m.qc.get("motion")
        if not q:
            return
        d = m.diameter_px or self._default_diameter(m)
        big = max(3.0, MOTION_LARGE_FRAC * d)
        jmp = max(2.0, MOTION_JUMP_FRAC * d)
        dy, dx = m.shifts[:, 0], m.shifts[:, 1]
        jump = np.r_[0.0, np.hypot(np.diff(dy), np.diff(dx))]
        jf = [int(t) for t in np.where(jump > jmp)[0]]
        q["jump_frames"] = jf
        if q["max_displacement_px"] > big or jf:
            self._add(Finding("calcium.large_motion", "warn",
                              f"{m.name}: the field moved up to {q['max_displacement_px']:.1f} px (a cell is about "
                              f"{d:.0f} px)" + (f", with abrupt jumps at frames {jf[:8]}" if jf else "") + ". Rigid "
                              "correction was applied; check the corrected movie, and treat transients at the jump "
                              "frames with care (motion can mimic or hide calcium events).", [m.name],
                              {"max_displacement_px": round(q["max_displacement_px"], 2), "jump_frames": jf[:50],
                               "cell_diameter_px": round(d, 1), "rerun_tool": "calcium_motion_correct"}))
        else:
            self._drop("calcium.large_motion", [m.name])
        if q["residual_frames"] or q["failed_frames"]:
            rf = sorted(set(q["residual_frames"]) | set(q["failed_frames"]))
            self._add(Finding("calcium.residual_motion", "warn",
                              f"{m.name}: {len(rf)} frame(s) still differ from the reference after rigid correction "
                              f"(frames {rf[:10]}): out-of-plane (z) motion, non-rigid deformation or a failed "
                              "registration. Events in those frames may be motion, not calcium.", [m.name],
                              {"frames": rf[:200], "r_median": round(q["r_median"], 3)}))
        else:
            self._drop("calcium.residual_motion", [m.name])
        if q.get("unreliable"):
            n = len(q.get("weak_frames") or [])
            self._add(Finding("calcium.motion_unreliable", "warn",
                              f"{m.name}: {n} of {len(m.shifts)} frames had too little structure in common with the "
                              "reference to be placed, even as the mean of neighbouring frames, so the movie was left "
                              "uncorrected. Check it for motion, or give reference_frames from a still, sharp "
                              "stretch.", [m.name],
                              {"weak_frames": n, "frames": len(m.shifts),
                               "peak_strength_median": round(q.get("peak_strength_median", 0.0), 1)}))
        else:
            self._drop("calcium.motion_unreliable", [m.name])

    def _default_diameter(self, m):
        if m.pixel_um:
            return DEFAULT_DIAMETER_UM / m.pixel_um
        return DEFAULT_DIAMETER_PX

    # ------------------------------------------------------- summary images
    def _summary_images(self, m):
        wk = m.work()
        T, Y, X = wk.shape
        v = m.valid
        m.mean_img = wk.mean(0)
        m.max_img = wk.max(0)
        # the movie for the correlation image: binned to at most 500 frames, then high-passed in time (minus a running
        # mean of about 30 s). (A spatial high-pass against the neuropil was tried: its negative halos around active
        # cells correlate with themselves and drowned the cells; the ROI step uses local contrast instead.)
        b = max(1, T // 500)
        Tb = T // b
        hpm = np.empty((Tb, Y, X), np.float32)
        for a in range(0, Tb, 64):
            n = min(64, Tb - a)
            hpm[a:a + n] = wk[a * b:(a + n) * b].reshape(n, b, Y, X).mean(1) if b > 1 else wk[a:a + n]
        rate_b = (m.frame_rate_hz / b) if m.frame_rate_hz else None
        w = int(max(3, min(Tb // 4, round(30 * rate_b) if rate_b else Tb // 4)))
        corr = np.zeros((Y, X), np.float64)
        band = max(8, int(32e6 // max(1, Tb * X)))
        for r0 in range(0, Y, band):
            r1 = min(Y, r0 + band)
            a0, a1 = max(0, r0 - 1), min(Y, r1 + 1)
            sub = hpm[:, a0:a1].copy()
            sub = sub - ndi.uniform_filter1d(sub, size=w, axis=0, mode="nearest")
            sub -= sub.mean(0)
            sd = sub.std(0)
            z = np.where(sd > 0, sub / np.where(sd > 0, sd, 1), 0).astype(np.float32)
            z *= v[a0:a1][None]
            zp = np.pad(z, ((0, 0), (1, 1), (1, 1)))
            off = r0 - a0 + 1                       # row of r0 in zp
            acc = np.zeros((r1 - r0, X), np.float64)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if dy == 0 and dx == 0:
                        continue
                    nb = zp[:, off + dy:off + dy + (r1 - r0), 1 + dx:1 + dx + X]
                    acc += (zp[:, off:off + (r1 - r0), 1:1 + X] * nb).mean(0)
            corr[r0:r1] = acc
        cnt = ndi.convolve(v.astype(float), np.array([[1, 1, 1], [1, 0, 1], [1, 1, 1]], float), mode="constant")
        m.corr_img = np.where(v, corr / np.maximum(cnt, 1), 0).astype(np.float32)

    # ------------------------------------------------------------- ROIs
    def _soma_contrast(self, m, d):
        """Each pixel's partial correlation with the mean of a soma-sized disk around it (radius d / 2), the signal
        of the ring beyond (0.6-1.0 d, the neuropil) taken out of both: high on a cell body, whose pixels share
        activity beyond what the neuropil carries. (Subtracting the ring's correlation instead lost cells that fire
        with the population, such as stimulus responders, whose neuropil carries the same stimulus.) The movie is binned to at most 600 frames and high-passed in time (minus a running mean of
        about 30 s), as for the correlation image; the sums run over chunks of frames."""
        key = round(float(d), 2)
        if m.soma_img is not None and m._soma_key == key:
            return m.soma_img
        from scipy.signal import fftconvolve
        wk = m.work()
        T, Y, X = wk.shape
        v = m.valid
        b = max(1, T // 600)
        Tb = T // b
        mv = np.empty((Tb, Y, X), np.float32)
        for a in range(0, Tb, 64):
            n = min(64, Tb - a)
            mv[a:a + n] = wk[a * b:(a + n) * b].reshape(n, b, Y, X).mean(1) if b > 1 else wk[a:a + n]
        rate_b = (m.frame_rate_hz / b) if m.frame_rate_hz else None
        w = int(max(3, min(Tb // 4, round(30 * rate_b) if rate_b else Tb // 4)))
        mv -= ndi.uniform_filter1d(mv, size=w, axis=0, mode="nearest")
        mv -= mv.mean(0)
        sd = mv.std(0)
        mv /= np.where(sd > 0, sd, np.inf)[None]
        mv *= v[None]

        def ring(r0, r1):
            R = int(math.ceil(r1))
            yy, xx = np.mgrid[-R:R + 1, -R:R + 1]
            r = np.hypot(yy, xx)
            k = ((r > r0) & (r <= r1)).astype(np.float32)
            return k / max(k.sum(), 1)
        kd, kr = ring(0.5, d / 2)[None], ring(0.6 * d, d)[None]
        acc = {k: np.zeros((Y, X)) for k in ("xy", "xz", "yz", "yy", "zz")}
        for a in range(0, Tb, 64):
            x = mv[a:a + 64]
            y = fftconvolve(x, kd, mode="same", axes=(1, 2))
            z = fftconvolve(x, kr, mode="same", axes=(1, 2))
            acc["xy"] += (x * y).sum(0)
            acc["xz"] += (x * z).sum(0)
            acc["yz"] += (y * z).sum(0)
            acc["yy"] += (y * y).sum(0)
            acc["zz"] += (z * z).sum(0)
        sy, sz = np.sqrt(np.maximum(acc["yy"], 1e-12)), np.sqrt(np.maximum(acc["zz"], 1e-12))
        sx = math.sqrt(Tb)                       # each pixel is z-scored over Tb frames
        r_xy, r_xz, r_yz = acc["xy"] / (sx * sy), acc["xz"] / (sx * sz), acc["yz"] / (sy * sz)
        img = (r_xy - r_xz * r_yz) / np.sqrt(np.maximum((1 - r_xz ** 2) * (1 - r_yz ** 2), 1e-6))
        m.soma_img = np.where(v, img, 0).astype(np.float32)
        m._soma_key = key
        return m.soma_img

    def _transient_snr(self, wk, mask, m):
        tr = wk[:, mask].mean(1).astype(float)
        T = len(tr)
        w = int(max(3, min(T // 4, round(30 * m.frame_rate_hz) if m.frame_rate_hz else T // 4)))
        hp = tr - ndi.uniform_filter1d(tr, size=w, mode="nearest")
        return float((hp.max() - np.median(hp)) / max(_mad_sd(hp), 1e-9))

    def _one_photon_labels(self, m, d, threshold, amin, amax):
        """ROI labels on a one-photon movie (ONE_PHOTON_*): band-pass each binned frame, seed on peak-to-noise ratio x
        local correlation against the null of the negative excursions, drop out-of-focus seeds, merge correlated
        neighbours, and draw each ROI from its seed's correlation footprint. Returns (labels, threshold record)."""
        from skimage.feature import peak_local_max
        wk = m.work()
        T, Y, X = wk.shape
        v = m.valid
        b = max(1, int(math.ceil(T / ONE_PHOTON_MAX_FRAMES)))
        Tb = T // b
        gs, rk = d / 4, max(1, int(math.ceil(d / 2)))
        f = np.empty((Tb, Y, X), np.float32)
        vf = v.astype(np.float32)                    # filters normalised over the valid (motion-covered) pixels, so the
        gv = np.maximum(ndi.gaussian_filter(vf, gs, truncate=rk / gs), 1e-3)     # border makes no edge
        bv = np.maximum(ndi.uniform_filter(vf, 2 * rk + 1), 1e-3)
        for k in range(Tb):
            fr = (wk[k * b:(k + 1) * b].mean(0) if b > 1 else np.array(wk[k], np.float32)) * vf
            f[k] = (ndi.gaussian_filter(fr, gs, truncate=rk / gs) / gv - ndi.uniform_filter(fr, 2 * rk + 1) / bv) * vf
        # residual motion (registration error of a fraction of a pixel) turns static structure (vessels, texture) into
        # flicker along its edges: each frame minus its least-squares fit on the gradients of the mean band-passed
        # frame (the first-order effect of a small shift)
        gy, gx = np.gradient(f.mean(0))
        G = np.stack([gy[v], gx[v]], 1).astype(np.float64)
        GtG = G.T @ G
        if np.linalg.cond(GtG) < 1e8:
            P = np.linalg.solve(GtG, G.T)
            for k in range(Tb):
                c = P @ f[k][v]
                f[k] -= (c[0] * gy + c[1] * gx).astype(np.float32)
        sn, sd, rsd = (np.ones((Y, X), np.float32) for _ in range(3))
        pnr = np.zeros((Y, X), np.float32)
        band = max(4, int(16e6 // max(1, Tb * X)))
        for r0 in range(0, Y, band):
            r1 = min(Y, r0 + band)
            sub = f[:, r0:r1]
            sub -= np.median(sub, 0)[None]
            s = 1.4826 * np.median(np.abs(np.diff(sub, axis=0)), 0) / math.sqrt(2)
            sn[r0:r1] = np.maximum(s, 1e-6)
            sd[r0:r1] = np.maximum(sub.std(0), 1e-6)
            rsd[r0:r1] = np.maximum(1.4826 * np.median(np.abs(sub), 0), 1e-6)
            pnr[r0:r1] = sub.max(0) / sn[r0:r1]
        # the null leaves out the negative surround the filter puts around an active cell: samples within one diameter
        # of a positive transient (over ONE_PHOTON_HALO_SD robust SD) in the same frame
        halo = np.empty((Tb, Y, X), bool)
        npnr = np.zeros((Y, X), np.float32)
        hsz = int(2 * math.ceil(d) + 1)
        for k in range(Tb):
            halo[k] = ndi.maximum_filter(f[k] > ONE_PHOTON_HALO_SD * rsd, size=hsz)
            np.maximum(npnr, np.where(halo[k], 0, -f[k]) / sn, out=npnr)
        # local correlation (8 neighbours) of the band-passed movie with values under 2 noise SD set to 0, on the
        # positive side (the cells) and the negative side (the null)
        cn, cnn = np.zeros((Y, X)), np.zeros((Y, X))
        band = max(4, int(8e6 // max(1, Tb * X)))
        for r0 in range(0, Y, band):
            r1 = min(Y, r0 + band)
            a0, a1 = max(0, r0 - 1), min(Y, r1 + 1)
            for sign, out in ((1, cn), (-1, cnn)):
                g = sign * f[:, a0:a1]
                g = np.where((g >= 2 * sn[None, a0:a1]) & ((sign > 0) | ~halo[:, a0:a1]), g, 0).astype(np.float32)
                g -= g.mean(0)
                gsd = g.std(0)
                z = np.where(gsd > 0, g / np.where(gsd > 0, gsd, 1), 0).astype(np.float32) * v[None, a0:a1]
                zp = np.pad(z, ((0, 0), (1, 1), (1, 1)))
                off = r0 - a0 + 1
                acc = np.zeros((r1 - r0, X))
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        if dy or dx:
                            acc += (zp[:, off:off + r1 - r0, 1:1 + X]
                                    * zp[:, off + dy:off + dy + r1 - r0, 1 + dx:1 + dx + X]).mean(0)
                out[r0:r1] = acc
        cnt = ndi.convolve(v.astype(float), np.array([[1, 1, 1], [1, 0, 1], [1, 1, 1]], float), mode="constant")
        cn, cnn = (np.where(v, a / np.maximum(cnt, 1), 0) for a in (cn, cnn))
        # a motion-corrected movie (shifted by Fourier interpolation) rings in the first pixels inside its valid area:
        # no null samples or seeds there
        vc = v
        if m.shifts is not None and np.abs(np.asarray(m.shifts)).max() > 0:
            vc = ndi.binary_erosion(v, iterations=2, border_value=0)
            vc = vc if vc.sum() >= 0.5 * v.sum() else v
        auto = str(threshold).lower() in ("auto", "", "none")
        if auto:
            p_min, c_min = (float(np.percentile(a[vc], ONE_PHOTON_NULL_Q)) for a in (npnr, cnn))
        else:                                        # a number: robust SD above the null's median, on both measures
            p_min, c_min = (float(np.median(a[vc]) + float(threshold) * _mad_sd(a[vc])) for a in (npnr, cnn))
        score = np.where(vc, cn * pnr, 0)
        pk = peak_local_max(score, min_distance=max(2, int(round(d / 4))), labels=vc.astype(int), exclude_border=False)
        pk = [tuple(p) for p in pk if pnr[tuple(p)] > p_min and cn[tuple(p)] > c_min]
        pk.sort(key=lambda p: -score[p])
        R = int(math.ceil(1.2 * d))
        yy, xx = np.mgrid[-R:R + 1, -R:R + 1]
        rr = np.hypot(yy, xx)
        ring = (rr >= 0.8 * d) & (rr <= 1.2 * d)
        best = np.zeros((Y, X), np.float32)          # each pixel goes to the seed it correlates with most (/ centre)
        lab = np.zeros((Y, X), np.int32)
        kept, traces, n_oof, n_merged, n_size = [], [], 0, 0, 0
        for (py, px) in pk:
            y0, y1, x0, x1 = max(0, py - 1), py + 2, max(0, px - 1), px + 2
            t = f[:, y0:y1, x0:x1].mean((1, 2)).astype(float)
            t = (t - t.mean()) / max(t.std(), 1e-12)
            if any(math.hypot(py - q[0], px - q[1]) < d and float(t @ u) / Tb > ONE_PHOTON_MERGE_R
                   for q, u in zip(kept, traces)):
                n_merged += 1
                continue
            wy0, wy1, wx0, wx1 = max(0, py - R), min(Y, py + R + 1), max(0, px - R), min(X, px + R + 1)
            win = f[:, wy0:wy1, wx0:wx1]
            c = np.tensordot(t, win, axes=(0, 0)) / Tb / sd[wy0:wy1, wx0:wx1]
            vw = v[wy0:wy1, wx0:wx1]
            sl = (slice(wy0 - py + R, wy1 - py + R), slice(wx0 - px + R, wx1 - px + R))
            r_w, ring_w = rr[sl], ring[sl] & vw
            c0 = float(c[(r_w <= 1) & vw].mean())
            if c0 <= 0 or (ring_w.sum() >= 5 and float(c[ring_w].mean()) > ONE_PHOTON_RING_MAX * c0):
                n_oof += 1
                continue
            cc, _ = ndi.label((c >= ONE_PHOTON_FOOT * c0) & (r_w <= 0.75 * d) & vw)
            own = cc == cc[py - wy0, px - wx0]
            own = ndi.binary_fill_holes(own) if cc[py - wy0, px - wx0] else own & False
            if not amin <= own.sum() <= amax:
                n_size += 1
                continue
            kept.append((py, px))
            traces.append(t)
            rel = np.where(own, c / c0, 0).astype(np.float32)
            take = rel > best[wy0:wy1, wx0:wx1]
            best[wy0:wy1, wx0:wx1][take] = rel[take]
            lab[wy0:wy1, wx0:wx1][take] = len(kept)
        out = np.zeros((Y, X), np.int32)
        k2 = 0
        for i, (py, px) in enumerate(kept, 1):
            cc, _ = ndi.label(lab == i)
            if not cc[py, px]:
                continue
            keep = cc == cc[py, px]
            if keep.sum() < 0.5 * amin:
                n_size += 1
                continue
            k2 += 1
            out[keep] = k2
        thr = {"on": "one-photon: band-passed frames (Gaussian d/4 minus a box of one diameter), peak-to-noise ratio x "
                     "local correlation; null = the same on the negative excursions",
               "pnr_min": round(p_min, 3), "corr_min": round(c_min, 3),
               "null_percentile": ONE_PHOTON_NULL_Q if auto else None,
               "k_robust_sd_above_null": None if auto else float(threshold), "frames_binned": b, "seeds": len(pk),
               "out_of_focus_dropped": n_oof, "merged": n_merged, "size_dropped": n_size, "rois": k2}
        return out, thr

    def detect_rois(self, method="auto", cell_diameter_um=None, cell_diameter_px=None, threshold="auto",
                    label_file=None, grid_px=None, min_area_px=None, max_area_px=None, images=None, modality="auto"):
        method = str(method or "auto").lower()
        modality = str(modality or "auto").lower().replace("-", "_").replace(" ", "_")
        modality = {"1p": "one_photon", "onephoton": "one_photon", "miniscope": "one_photon", "widefield": "one_photon",
                    "wide_field": "one_photon", "2p": "two_photon", "twophoton": "two_photon"}.get(modality, modality)
        if modality not in MODALITIES:
            raise CalciumError("modality is 'auto', 'one_photon' (miniscope, wide-field) or 'two_photon'")
        if method == "auto" and (modality if modality != "auto" else self._sheet_modality()) == "one_photon":
            method = "correlation"      # cell bodies do not show in a one-photon mean image: seed on activity
            self._drop("calcium.no_cellpose", [])
        elif method == "auto":
            method, why = ("cellpose", None) if cellpose_ready() else ("correlation", cellpose_missing())
            if why:
                self._add(Finding("calcium.no_cellpose", "info", f"ROIs were found from activity (correlation), so "
                                  f"cells that do not fire in the movie are missed: {why}", [], {}))
            else:
                self._drop("calcium.no_cellpose", [])
        if method not in METHODS:
            raise CalciumError(f"method is one of {METHODS} or 'auto'")
        if method == "labels" and not label_file:
            raise CalciumError("method 'labels' needs label_file (a label image, or an ImageJ ROI set .zip/.roi)")
        names = self._names(images)
        out = []
        for n in names:
            m = self.movies[n]
            if cell_diameter_px:
                d = float(cell_diameter_px) / m.spatial_bin
            elif cell_diameter_um:
                if not m.pixel_um:
                    raise CalciumError(f"{n}: no pixel size, so a diameter in um cannot be used; give pixel_size_um to "
                                       "calcium_load or cell_diameter_px")
                d = float(cell_diameter_um) / m.pixel_um
            else:
                d = self._default_diameter(m)
            if d < 2:
                raise CalciumError(f"{n}: a cell diameter of {d:.1f} px is too small to segment; check the pixel size "
                                   "and binning")
            m.diameter_px = d
            if m.corr_img is None or m.mean_img is None:
                self._summary_images(m)
            out.append(self._rois_one(m, method, d, threshold, label_file, grid_px, min_area_px, max_area_px,
                                      modality))
            self._motion_findings(m)
        self._record("detect_rois", method=method, cell_diameter_um=cell_diameter_um,
                     cell_diameter_px=cell_diameter_px, threshold=threshold,
                     label_file=Path(str(label_file)).name if label_file else None, grid_px=grid_px,
                     min_area_px=min_area_px, max_area_px=max_area_px, images=images,
                     **({"modality": modality} if modality != "auto" else {}),
                     **({"seeding": "one_photon"} if any("pnr_min" in (o.get("threshold") or {}) for o in out) else {}))
        return {"movies": out}

    def _sheet_modality(self):
        """'one_photon' / 'two_photon' when the folder's sheet (.md/.txt/.yaml) names only one kind, else None."""
        found = set()
        d = self.data_dir
        for p in sorted(d.iterdir()) if d is not None and d.is_dir() else []:
            if p.is_file() and p.suffix.lower() in (".md", ".txt", ".yaml", ".yml"):
                try:
                    t = " " + re.sub(r"\s+", " ", p.read_text(errors="replace").lower()) + " "
                except OSError:
                    continue
                if any(w in t for w in ONE_PHOTON_WORDS):
                    found.add("one_photon")
                if any(w in t for w in TWO_PHOTON_WORDS):
                    found.add("two_photon")
        return found.pop() if len(found) == 1 else None

    def _modality_stats(self, m, d):
        """The image measures of ONE_PHOTON_*: the mean image's cell-scale structure relative to its broad level, and
        the median fraction of a pixel's high-passed variance that is spatially smooth (at most 300 binned frames)."""
        v = m.valid
        if v is None or not v.any():
            return {}
        mi = np.where(v, m.mean_img.astype(float), float(np.median(m.mean_img[v])))
        bg = ndi.gaussian_filter(mi, 2 * d)
        hf = ndi.gaussian_filter(mi, max(0.6, d / 10)) - bg
        hf_rel = float(np.std(hf[v]) / max(abs(float(np.mean(bg[v]))), 1e-9))
        wk = m.work()
        T = wk.shape[0]
        b = max(1, T // 300)
        Tb = T // b
        if Tb < 10:
            return {"mean_image_structure": round(hf_rel, 4)}
        Y, X = wk.shape[1:]
        mv = np.empty((Tb, Y, X), np.float32)
        for a in range(0, Tb, 64):
            n = min(64, Tb - a)
            mv[a:a + n] = wk[a * b:(a + n) * b].reshape(n, b, Y, X).mean(1) if b > 1 else wk[a:a + n]
        rate_b = (m.frame_rate_hz / b) if m.frame_rate_hz else None
        w = int(max(3, min(Tb // 4, round(30 * rate_b) if rate_b else Tb // 4)))
        mv -= ndi.uniform_filter1d(mv, size=w, axis=0, mode="nearest")
        mv -= mv.mean(0)
        tot = mv.var(0)
        low = ndi.gaussian_filter(np.where(v[None], mv, 0), (0, 2 * d, 2 * d))
        frac = float(np.median((low.var(0) / np.maximum(tot, 1e-12))[v]))
        return {"mean_image_structure": round(hf_rel, 4), "smooth_background_var_frac": round(frac, 4)}

    def _set_modality(self, m, d, want, decided=None):
        """m.modality from the argument, else the sheet, else the image measures (ONE_PHOTON_*) (or as decided, a
        (modality, info) pair); on one-photon movies the mean-image soma flag is taken off the ROIs (cells do not stand
        out from the out-of-focus background there)."""
        if decided:
            m.modality, m.modality_info = decided
        elif want in ("one_photon", "two_photon"):
            m.modality, m.modality_info = want, {"source": "stated (modality)"}
        else:
            sheet = self._sheet_modality()
            st = self._modality_stats(m, d)
            c = pd.to_numeric(m.rois["mean_image_contrast"], errors="coerce") if m.rois is not None else pd.Series()
            st["roi_contrast_median"] = _r(float(np.nanmedian(c)), 4) if c.notna().any() else None
            if sheet:
                m.modality, m.modality_info = sheet, {"source": "the sheet", **st}
            else:
                one = (st.get("mean_image_structure", 1) < ONE_PHOTON_HF_REL
                       and st.get("smooth_background_var_frac", 0) > ONE_PHOTON_BG_VAR
                       and st["roi_contrast_median"] is not None and st["roi_contrast_median"] < ONE_PHOTON_ROI_CONTRAST)
                m.modality, m.modality_info = ("one_photon" if one else "two_photon"), {"source": "the images", **st}
        if m.modality == "one_photon" and m.rois is not None and len(m.rois):
            m.rois["flags"] = [",".join(x for x in str(f).split(",") if x and x != "no_soma_in_mean_image")
                               for f in m.rois["flags"]]
            self._add(Finding("calcium.one_photon", "info",
                              f"{m.name}: treated as a one-photon / wide-field recording ({m.modality_info['source']}"
                              + (f"; mean-image structure {m.modality_info.get('mean_image_structure')}, smooth "
                                 f"background {m.modality_info.get('smooth_background_var_frac')} of the variance"
                                 if m.modality_info.get("source") == "the images" else "")
                              + "): cell bodies barely stand out in the mean image and the out-of-focus background "
                              "moves with the cells, so ROIs are not flagged for a missing soma or for neuropil "
                              "correlation, and the ring subtraction removes only part of the background. Give "
                              "modality='two_photon' to calcium_detect_rois if this is a two-photon movie.",
                              [m.name], dict(m.modality_info)))
        else:
            self._drop("calcium.one_photon", [m.name])

    def _rois_one(self, m, method, d, threshold, label_file, grid_px, min_area, max_area, modality="auto"):
        from skimage.feature import peak_local_max
        from skimage.segmentation import watershed
        Y, X = m.valid.shape
        v = m.valid
        exp_area = math.pi * (d / 2) ** 2
        amin = float(min_area) / m.spatial_bin ** 2 if min_area else 0.25 * exp_area
        amax = float(max_area) / m.spatial_bin ** 2 if max_area else 2.5 * exp_area
        thr_used = None
        m._elongated = set()
        # one-photon movies get their own seeding (_one_photon_labels) when the modality is known beforehand (stated or
        # the sheet); when it comes from the images (which need ROIs to measure), after the first pass below
        pre = modality if modality in ("one_photon", "two_photon") else self._sheet_modality()
        one_done = method == "correlation" and pre == "one_photon"
        if one_done:
            lab, thr_used = self._one_photon_labels(m, d, threshold, amin, amax)
        elif method in ("correlation", "mean"):
            auto = str(threshold).lower() in ("auto", "", "none")
            if method == "correlation":
                # activity at the scale of a cell body: the soma-scale partial correlation (_soma_contrast) through
                # a Laplacian of Gaussian matched to the diameter, in robust SD units (S); seeds are its local maxima
                # above k. On Neurofinder 00.00's three quadrants outside the benchmark crop (1,800 frames) this found
                # twice the annotated cells of the 8-neighbour correlation image at higher precision.
                score = self._soma_contrast(m, d).astype(float)
                fill = float(np.median(score[v])) if v.any() else 0.0
                L = -ndi.gaussian_laplace(np.where(v, score, fill), d / (2 * math.sqrt(2)))
                lv = L[v]
                lmed, lsd = float(np.median(lv)), max(_mad_sd(lv), 1e-12)
                S = (L - lmed) / lsd
                Bg = np.zeros_like(S)
                k = 3.5 if auto else float(threshold)
                on = "soma-scale partial correlation (pixel with its disk, the surrounding ring taken out), Laplacian of Gaussian"
                min_dist = 0.3 * d
            else:
                # the mean image lightly smoothed (S) minus its local background, a Gaussian blur of one cell
                # diameter (B): cells are blobs that stand out from their surroundings, whatever the broad level
                # (uneven loading); seeds are local maxima of S - B above median + k robust SD
                score = m.mean_img.astype(float)
                fill = float(np.median(score[v])) if v.any() else 0.0
                score = np.where(v, score, fill)
                S = ndi.gaussian_filter(score, max(0.6, d / 10))
                Bg = ndi.gaussian_filter(score, d)
                k = 3.0 if auto else float(threshold)
                on = "mean image minus its local background (Gaussian, one cell diameter)"
                min_dist = 0.4 * d
            D = S - Bg
            vals = D[v]
            med, sd = float(np.median(vals)), max(_mad_sd(vals), 1e-9)
            k_lo = SEED_WEAK_K if method == "correlation" and auto else k
            thr = med + k_lo * sd
            thr_used = {"k_robust_sd": k, "level": round(thr, 5), "median": round(med, 5), "robust_sd": round(sd, 6),
                        "on": on}
            cut = SOMA_CUT if method == "correlation" else 0.5
            Dm = np.where(v, D, med)
            pk = peak_local_max(Dm, min_distance=max(2, int(round(min_dist))), threshold_abs=thr,
                                labels=v.astype(int), exclude_border=False)
            markers = np.zeros((Y, X), np.int32)
            for i, (yy, xx) in enumerate(pk, 1):
                markers[yy, xx] = i
            low = med + 0.35 * (thr - med)
            ws = watershed(-Dm, markers, mask=(Dm > low) & v)
            lab = np.zeros((Y, X), np.int32)
            yy, xx = np.mgrid[0:Y, 0:X]
            rad = 0.75 * d
            k2 = 0
            elong = set()
            from skimage.measure import regionprops
            Sm = S
            wk_t = m.work() if method == "correlation" else None
            for i, (py, px) in enumerate(pk, 1):
                reg = ws == i
                if not reg.any():
                    continue
                weak = method == "correlation" and Dm[py, px] < med + k * sd
                peak, base = float(S[py, px]), float(Bg[py, px])        # each ROI cut at its own level (half-maximum;
                half = reg & (Sm > base + cut * (peak - base))           # lower on the smooth soma-scale score)
                keep = half & ((yy - py) ** 2 + (xx - px) ** 2 <= rad ** 2)
                cc, nc = ndi.label(keep)
                if nc == 0 or cc[py, px] == 0:
                    continue
                keep = ndi.binary_fill_holes(cc == cc[py, px])
                a = int(keep.sum())
                if a < amin or a > amax:
                    continue
                if weak and self._transient_snr(wk_t, keep, m) < WEAK_SEED_SNR:
                    continue
                k2 += 1
                lab[keep & (lab == 0)] = k2
                # a seed on an elongated structure (a dendrite or vessel cut to soma size by the radius limit): its
                # own half-maximum region before the cut is much larger and long and thin
                # (on the soma-scale score the region is not limited to the seed's watershed basin: neighbouring seeds
                # on one vessel split it into soma-sized basins)
                hc, _ = ndi.label((Sm > base + cut * (peak - base)) & v if method == "correlation" else half)
                if hc[py, px]:
                    full = hc == hc[py, px]
                    rp = regionprops(full.astype(np.uint8))[0]
                    if full.sum() > 1.5 * a and rp.axis_major_length > 2.5 * d and \
                            rp.axis_major_length / max(rp.axis_minor_length, 1e-6) > 3.0:
                        elong.add(k2)
            m._elongated = elong
        elif method == "cellpose":
            # cellpose draws each cell's own outline: the upper size limit is looser (4 x the disk's area), so an
            # understated diameter does not drop real cells; the table still flags ROIs over 2 x as large
            lab = self._cellpose_labels(m, d, amin, float(max_area) / m.spatial_bin ** 2 if max_area else 4.0 * exp_area)
        elif method == "labels":
            p = self._file(label_file)
            full = (m.src.height, m.src.width)
            lab0 = read_labels(p, full)
            if m.crop:
                y0, y1, x0, x1 = m.crop
                lab0 = lab0[y0:y1, x0:x1]
            sb = m.spatial_bin
            if sb > 1:
                Yb, Xb = lab0.shape[0] // sb, lab0.shape[1] // sb
                blocks = lab0[:Yb * sb, :Xb * sb].reshape(Yb, sb, Xb, sb).transpose(0, 2, 1, 3).reshape(Yb, Xb, -1)
                from scipy import stats as sst
                lab0 = sst.mode(blocks, axis=-1, keepdims=False).mode.astype(np.int32)
            lab0 = lab0 * v
            uniq = [u for u in np.unique(lab0) if u > 0]
            lab = np.zeros((Y, X), np.int32)
            for i, u in enumerate(uniq, 1):
                lab[lab0 == u] = i
        elif method == "grid":
            g = int(round(float(grid_px) / m.spatial_bin)) if grid_px else int(max(8, round(4 * d)))
            lab = np.zeros((Y, X), np.int32)
            ys, xs = np.where(v)
            yA, yB, xA, xB = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
            k2 = 0
            for y0 in range(yA, yB - g + 1, g):
                for x0 in range(xA, xB - g + 1, g):
                    k2 += 1
                    lab[y0:y0 + g, x0:x0 + g] = k2
        else:                                               # whole field: the valid area minus a small margin
            lab = ndi.binary_erosion(v, iterations=2).astype(np.int32)
        m.labels = lab
        m.roi_method = method
        m.removed = {}
        m.tr = m.ev = m.stim = m.sync = None
        self._roi_table(m, method)
        self._set_modality(m, d, modality)
        if method == "correlation" and not one_done and m.modality == "one_photon":
            decided = (m.modality, dict(m.modality_info))
            m.labels, thr_used = self._one_photon_labels(m, d, threshold, amin, amax)
            self._roi_table(m, method)
            self._set_modality(m, d, modality, decided=decided)
        n = len(m.rois)
        P = self._P(m)
        self._num(f"{P}/rois_detected", n, "", f"ROIs found in {m.name} ({method})", "calcium_detect_rois")
        flagged = m.rois[m.rois["flags"] != ""]
        self._num(f"{P}/rois_flagged_not_cells", len(flagged), "", f"ROIs of {m.name} whose shape or mean image do "
                  "not look like a cell body", "calcium_detect_rois")
        self.store.table(f"{P}/rois", m.rois, f"ROIs of {m.name}", {"tool": "calcium_detect_rois"})
        rd = self.store.run_dir / "calcium_rois"
        rd.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(rd / f"{m.name}.npz", labels=m.labels, mean=m.mean_img, corr=m.corr_img, valid=m.valid)
        if n == 0:
            self._add(Finding("calcium.no_rois", "warn", f"{m.name}: no ROI was found ({method}). Check the cell "
                              "diameter, the threshold, or use the mean image or a grid.", [m.name], {}))
        else:
            self._drop("calcium.no_rois", [m.name])
        if len(flagged) and method in ("correlation", "mean", "labels", "cellpose"):
            ex = flagged.head(8)
            one = m.modality == "one_photon"
            # the flags are a heuristic: removing the ROIs is suggested (two-photon), never forced; on one-photon movies
            # (where shape on a blurred background misleads) it is only a prompt to review them
            ev = {"rois": dict(zip(flagged.roi, flagged["flags"])), "modality": m.modality}
            if not one:
                ev.update(rerun_args={"remove_rois": "flagged"}, rerun_tool="calcium_traces", rerun_removes_data=True)
            self._add(Finding("calcium.rois_not_cells", "warn",
                              f"{m.name}: {len(flagged)} of {n} ROI(s) do not look like cell bodies (" + "; ".join(
                                  f"{r.roi}: {r.flags}" for r in ex.itertuples()) + "). " + (
                                  "On a one-photon recording shape flags are unreliable: review them and remove only "
                                  "ROIs that are clearly not cells (calcium_traces remove_rois=[...]), or say why "
                                  "they are kept." if one else
                                  "They may be dendrites, vessels, merged cells or neuropil. Check them; remove those "
                                  "that are not cells (calcium_traces remove_rois='flagged' or the review) or say why "
                                  "they are kept."), [m.name], ev))
        else:
            self._drop("calcium.rois_not_cells", [m.name])
        if self.figures:
            self._roi_figure(m)
        return {"movie": m.name, "method": method, "modality": m.modality, "cell_diameter_px": _r(d, 1), "rois": n,
                "flagged_not_cells": {r.roi: r.flags for r in flagged.head(20).itertuples()},
                "threshold": thr_used, "ids": {"table": f"{P}/rois", "count": f"{P}/rois_detected"}}

    def _cellpose_labels(self, m, d, amin, amax):
        """Cellpose-SAM on [mean image, correlation image] (pixels outside the motion-valid area set to each image's
        median), rescaled so the stated diameter is cellpose's 30 px; masks outside the valid area are cut away and
        the size filter applied as for the other methods. The GPU is used when there is one (Apple MPS or CUDA: on
        Neurofinder 00.00 the masks agreed with the CPU's on 99.97% of pixels, in under 1 s instead of 108 s)."""
        model, gpu = _cellpose_model()
        v = m.valid
        chans = []
        for im in (m.mean_img, m.corr_img):
            a = np.asarray(im, np.float32)
            chans.append(np.where(v, a, float(np.median(a[v])) if v.any() else 0.0))
        masks = model.eval(np.stack(chans, -1), channel_axis=-1, diameter=float(d),
                           cellprob_threshold=CELLPOSE_CELLPROB, min_size=8)[0]
        masks = np.asarray(masks, np.int32) * v
        lab = np.zeros(masks.shape, np.int32)
        k = 0
        if masks.max() > 0:
            area = np.bincount(masks.ravel())
            for i in np.flatnonzero(area):
                if i == 0 or not (amin <= area[i] <= amax):
                    continue
                k += 1
                lab[masks == i] = k
        from importlib.metadata import PackageNotFoundError, version
        try:
            cp_version = version("cellpose")
        except PackageNotFoundError:
            cp_version = None
        record_backend(self.store, "calcium.segmentation", {
            "method": "cellpose", "model_name": CELLPOSE_MODEL, "cellpose": cp_version,
            "gpu": gpu, "cellprob_threshold": CELLPOSE_CELLPROB, "channels": "mean image, correlation image",
            "path": str(cellpose_model_dir() / CELLPOSE_MODEL)})
        return lab

    def _roi_table(self, m, method):
        from skimage.measure import regionprops
        lab = m.labels
        d = m.diameter_px or self._default_diameter(m)
        exp_area = math.pi * (d / 2) ** 2
        mi = m.mean_img
        ci = m.corr_img if m.corr_img is not None else np.zeros_like(mi)
        allc = ndi.binary_dilation(lab > 0, iterations=NEUROPIL_GAP_PX)
        rows = []
        for rp in regionprops(lab):
            sl = rp.slice
            pad = int(math.ceil(d)) + NEUROPIL_GAP_PX + 2
            s2 = tuple(slice(max(0, s.start - pad), min(n, s.stop + pad)) for s, n in zip(sl, lab.shape))
            mk = lab[s2] == rp.label
            dist = ndi.distance_transform_edt(~mk)
            ring = (dist > NEUROPIL_GAP_PX) & (dist <= NEUROPIL_GAP_PX + max(3.0, d)) & ~allc[s2] & m.valid[s2]
            ring_mean = float(mi[s2][ring].mean()) if ring.sum() >= 5 else float("nan")
            roi_mean = float(mi[s2][mk].mean())
            contrast = (roi_mean - ring_mean) / abs(ring_mean) if np.isfinite(ring_mean) and ring_mean != 0 else None
            ratio_ax = rp.axis_major_length / max(rp.axis_minor_length, 1e-6)
            flags = []
            if method in ("correlation", "mean", "labels", "cellpose"):
                if rp.area < 0.4 * exp_area:
                    flags.append("small")
                if rp.area > 2.0 * exp_area:
                    flags.append("large")
                if (rp.eccentricity > SHAPE_ECC and ratio_ax > 2.5) or rp.label in getattr(m, "_elongated", ()):
                    flags.append("elongated")
                if rp.solidity < SHAPE_SOLIDITY:
                    flags.append("irregular")
                if method == "correlation" and contrast is not None and contrast <= 0:
                    flags.append("no_soma_in_mean_image")
            rows.append({"roi": f"roi{rp.label:03d}", "label": rp.label, "y": round(rp.centroid[0], 2),
                         "x": round(rp.centroid[1], 2), "area_px": int(rp.area),
                         "area_um2": round(rp.area * m.pixel_um ** 2, 2) if m.pixel_um else None,
                         "eq_diameter_px": round(rp.equivalent_diameter_area, 2), "eccentricity": round(rp.eccentricity, 3),
                         "axis_ratio": round(ratio_ax, 2), "solidity": round(rp.solidity, 3),
                         "mean_image_contrast": _r(contrast, 3), "corr_image_mean": round(float(ci[sl][rp.image].mean()), 4),
                         "neuropil_px": int(ring.sum()), "flags": ",".join(flags)})
        m.rois = pd.DataFrame(rows, columns=["roi", "label", "y", "x", "area_px", "area_um2", "eq_diameter_px",
                                             "eccentricity", "axis_ratio", "solidity", "mean_image_contrast",
                                             "corr_image_mean", "neuropil_px", "flags"])

    # ----------------------------------------------------------- traces
    def traces(self, neuropil_r=0.7, baseline="rolling", baseline_window_s=30.0, baseline_window_frames=None,
               baseline_percentile=10.0, baseline_period=None, remove_rois=None, images=None):
        names = self._names(images)
        r = float(0.7 if neuropil_r is None else neuropil_r)
        if not 0 <= r <= 1.5:
            raise CalciumError("neuropil_r is a coefficient from 0 to 1.5 (0.7 is usual for two-photon GCaMP)")
        q = float(10 if baseline_percentile is None else baseline_percentile)
        if not 0 < q < 100:
            raise CalciumError("baseline_percentile is between 0 and 100")
        baseline = str(baseline or "rolling").lower()
        period = _two(baseline_period, "baseline_period")
        if period and baseline == "rolling":
            baseline = "period"
        if baseline not in ("rolling", "period"):
            raise CalciumError("baseline is 'rolling' (rolling percentile) or 'period' (with baseline_period)")
        if baseline == "period" and not period:
            raise CalciumError("baseline 'period' needs baseline_period=[start, end] (s, or frames without a rate)")
        rm = _maybe_json(remove_rois)
        out = []
        for n in names:
            m = self.movies[n]
            if m.labels is None:
                raise CalciumError(f"{n}: no ROIs yet; call calcium_detect_rois first")
            out.append(self._traces_one(m, r, baseline, baseline_window_s, baseline_window_frames, q, period, rm))
        self.params.update(neuropil_r=r, baseline=baseline, baseline_window_s=baseline_window_s,
                           baseline_window_frames=baseline_window_frames, baseline_percentile=q,
                           baseline_period=period)
        self._record("traces", neuropil_r=r, baseline=baseline, baseline_window_s=baseline_window_s,
                     baseline_window_frames=baseline_window_frames, baseline_percentile=q, baseline_period=period,
                     remove_rois=remove_rois, images=images)
        return {"movies": out}

    def _removal(self, m, rm):
        out = {}
        if rm is None or rm == "" or rm == []:
            return out
        if isinstance(rm, str):
            rm = [x.strip() for x in rm.split(",") if x.strip()]
        if isinstance(rm, list) and rm == ["flagged"]:
            rm = "flagged"
        if rm == "flagged":
            return {r: f"flagged: {f}" for r, f in zip(m.rois.roi, m.rois["flags"]) if f}
        if isinstance(rm, dict):
            spec = rm.get(m.name, rm.get(m.sample, rm.get("*")))
            if spec is None:
                return out
            return self._removal(m, spec)
        if isinstance(rm, list):
            known = set(m.rois.roi)
            for x in rm:
                key = str(x) if str(x) in known else (f"roi{int(x):03d}" if str(x).isdigit() else str(x))
                if key == "flagged":
                    out.update(self._removal(m, "flagged"))
                    continue
                if key not in known:
                    raise CalciumError(f"{m.name} has no ROI {x!r}; ROIs are roi001..roi{len(known):03d}")
                out[key] = "removed"
            return out
        raise CalciumError("remove_rois is 'flagged', a list of ROI ids, or {movie: [ids]}")

    def _traces_one(self, m, r, baseline, win_s, win_frames, q, period, rm):
        import scipy.sparse as sp
        m.removed = self._removal(m, rm)
        wk = m.work()
        T, Y, X = wk.shape
        P_ = Y * X
        lab = m.labels
        d = m.diameter_px or self._default_diameter(m)
        rows, cols, vals, nrows, ncols, nvals = [], [], [], [], [], []
        allc = ndi.binary_dilation(lab > 0, iterations=NEUROPIL_GAP_PX)
        objs = ndi.find_objects(lab)
        labels = list(m.rois.label)
        npx = []
        for i, k in enumerate(labels):
            sl = objs[k - 1]
            pad = int(math.ceil(d)) + NEUROPIL_GAP_PX + 2
            s2 = tuple(slice(max(0, s.start - pad), min(n, s.stop + pad)) for s, n in zip(sl, lab.shape))
            mk = lab[s2] == k
            yy, xx = np.nonzero(mk)
            yy, xx = yy + s2[0].start, xx + s2[1].start
            fl_ = yy * X + xx
            rows += [i] * len(fl_)
            cols += list(fl_)
            vals += [1.0 / len(fl_)] * len(fl_)
            w = max(3.0, d)
            ring = np.zeros_like(mk)
            for _ in range(4):
                dist = ndi.distance_transform_edt(~mk)
                ring = (dist > NEUROPIL_GAP_PX) & (dist <= NEUROPIL_GAP_PX + w) & ~allc[s2] & m.valid[s2]
                if ring.sum() >= 20 or s2[0].start == 0 and s2[0].stop == Y:
                    break
                w *= 1.5
                pad = int(math.ceil(NEUROPIL_GAP_PX + w)) + 2
                s2 = tuple(slice(max(0, s.start - pad), min(n, s.stop + pad)) for s, n in zip(sl, lab.shape))
                mk = lab[s2] == k
            ry, rx = np.nonzero(ring)
            ry, rx = ry + s2[0].start, rx + s2[1].start
            rf = ry * X + rx
            npx.append(len(rf))
            if len(rf):
                nrows += [i] * len(rf)
                ncols += list(rf)
                nvals += [1.0 / len(rf)] * len(rf)
        N = len(labels)
        Wr = sp.csr_matrix((vals, (rows, cols)), shape=(N, P_), dtype=np.float64)
        Wn = sp.csr_matrix((nvals, (nrows, ncols)), shape=(N, P_), dtype=np.float64)

        def extract(movie, A=Wr, B=Wn):
            n_ = A.shape[0]
            F = np.zeros((T, n_))
            Fn = np.zeros((T, n_))
            for a in range(0, T, 500):
                blk = movie[a:a + 500].reshape(-1, P_).astype(np.float64)
                F[a:a + 500] = (A @ blk.T).T
                Fn[a:a + 500] = (B @ blk.T).T
            return F, Fn
        fps = m.frame_rate_hz
        if win_frames:
            w = int(win_frames)
        elif fps:
            w = int(round(float(win_s or 30.0) * fps))
        else:
            w = int(win_frames or 300)
        if m.ratio:
            parts = {}
            for c in m.ratio:
                mv = m.data[c]
                bg = np.percentile(mv[:, m.valid], 5, axis=1)[:, None] if m.valid.any() else 0
                F, Fn = extract(mv)
                parts[c] = (F - bg, Fn - bg)
            num, den = parts[m.ratio[0]][0], parts[m.ratio[1]][0]
            Fc = np.where(np.abs(den) > 1e-9, num / np.where(np.abs(den) > 1e-9, den, 1), np.nan)
            F, Fn = extract(wk)
            mode = "ratio"
        else:
            F, Fn = extract(wk)
            Fc = F - r * Fn
            mode = "neuropil"
        # artifact frames (blank, residual motion, failed registration, the field dimmed) do not set the baseline:
        # for it they are filled in from the good frames on either side (a dropout otherwise pulls the rolling
        # percentile down for a whole window and inflates dF/F there)
        art = self._artifact_frames(m, T)
        tt = np.arange(T)

        def for_baseline(Fc_):
            if not art.any() or art.all():
                return Fc_
            out_ = Fc_.copy()
            for i in range(out_.shape[1]):
                out_[art, i] = np.interp(tt[art], tt[~art], Fc_[~art, i])
            return out_

        def to_dff(Fc_):
            n_ = Fc_.shape[1]
            Fb_ = for_baseline(Fc_)
            if baseline == "period":
                a, b = period
                if fps:
                    fa, fb = int(round(a * fps)), int(round(b * fps))
                else:
                    fa, fb = int(a), int(b)
                fa, fb = max(0, fa), min(T, fb + 1)
                if fb - fa < 3:
                    raise CalciumError(f"{m.name}: baseline_period {period} covers fewer than 3 frames of {T}")
                F0_ = np.repeat(np.nanmean(Fb_[fa:fb], 0)[None], T, 0)
            else:
                F0_ = _rolling_percentile(Fb_, w, q)
            med_f0 = float(np.nanmedian(np.abs(F0_))) if np.isfinite(F0_).any() else 0.0
            bad_ = (np.nanmin(F0_, 0) <= max(1e-6, 0.01 * med_f0)) if n_ else np.zeros(0, bool)
            dff_ = np.where(F0_ > 0, (Fc_ - F0_) / np.where(F0_ > 0, F0_, 1), np.nan)
            dff_[:, bad_] = np.nan
            return F0_, dff_, bad_

        def noise_of(dff_):
            return np.array([_mad_sd(dff_[:, i] - ndi.median_filter(
                dff_[:, i], size=max(5, int(round((fps or 10) * 1.0))) | 1, mode="nearest"))
                if np.isfinite(dff_[:, i]).all() else np.nan for i in range(dff_.shape[1])])
        F0, dff, bad = to_dff(Fc)
        # background sites (soma-sized disks away from every ROI), analysed as the ROIs are: what neuropil alone
        # gives, for the 'active' call in calcium_events
        bg = None
        if mode == "neuropil":
            Ws, Wsn = self._background_sites(m, lab, d, allc)
            if Ws is not None and Ws.shape[0] >= BG_SITES_MIN:
                Fs, Fns = extract(wk, Ws, Wsn)
                _, dffs, _ = to_dff(Fs - r * Fns)
                bg = {"dff": dffs, "noise": noise_of(dffs), "n": int(Ws.shape[0])}
        # neuropil contamination: correlation of the high-passed raw ROI and neuropil traces
        hw = max(5, int(round((fps or 10) * 10)))
        def hp(x):
            return x - ndi.uniform_filter1d(x, size=min(hw, T), axis=0, mode="nearest")
        Fh, Nh, Ch = hp(F), hp(Fn), hp(np.nan_to_num(Fc))
        npc = np.array([np.corrcoef(Fh[:, i], Nh[:, i])[0, 1] if np.std(Fh[:, i]) > 0 and np.std(Nh[:, i]) > 0
                        else np.nan for i in range(N)])
        npc2 = np.array([np.corrcoef(Ch[:, i], Nh[:, i])[0, 1] if np.std(Ch[:, i]) > 0 and np.std(Nh[:, i]) > 0
                         else np.nan for i in range(N)])
        # how much more the ROI fluctuates than its neuropil: a cell's own transients are several times larger than
        # the diluted neuropil signal; an ROI that is mostly neuropil fluctuates about as much as its ring
        npr = np.array([np.std(Fh[:, i]) / np.std(Nh[:, i]) if np.std(Nh[:, i]) > 0 else np.nan for i in range(N)])
        # saturation per ROI: frames in which the ROI's worst pixel was clipped
        satf = np.zeros(N)
        if m.sat_count is not None and m.sat_count.any():
            sc = m.sat_count.astype(float).ravel()
            for i in range(N):
                pix = Wr[i].indices
                satf[i] = sc[pix].max() if len(pix) else 0
        noise = noise_of(dff)
        m.tr = {"F": F, "Fn": Fn, "Fc": Fc, "F0": F0, "dff": dff, "mode": mode, "r": r, "window_frames": w,
                "percentile": q, "baseline": baseline, "period": period, "bad_baseline": bad, "np_corr": npc,
                "np_corr_corrected": npc2, "np_ratio": npr, "sat_frames": satf, "noise": noise,
                "neuropil_px": np.array(npx), "bg": bg, "artifact_frames": int(art.sum())}
        m.ev = m.stim = m.sync = None
        used = self._used(m)
        rois = m.rois
        rois["removed"] = [m.removed.get(x, "") for x in rois.roi]
        rois["f0_median"] = np.round(np.nanmedian(F0, 0), 3) if N else []
        rois["noise_dff"] = np.round(noise, 4) if N else []
        rois["np_corr"] = np.round(npc, 3) if N else []
        rois["np_corr_corrected"] = np.round(npc2, 3) if N else []
        rois["np_fluct_ratio"] = np.round(npr, 3) if N else []
        rois["saturated_frames"] = satf.astype(int) if N else []
        rois["bad_baseline"] = bad if N else []
        td = self.store.run_dir / "calcium_traces"
        td.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(td / f"{m.name}.npz", time=m.time(), F=F.astype(np.float32), Fn=Fn.astype(np.float32),
                            dff=dff.astype(np.float32), rois=np.array(list(rois.roi)))
        P = self._P(m)
        self._num(f"{P}/rois_used", int(used.sum()), "", f"ROIs of {m.name} used for traces", "calcium_traces")
        self._num(f"{P}/noise_dff_median", _nanmedian(noise[used]), "dF/F", f"median noise of {m.name} (1.4826 MAD)",
                  "calcium_traces")
        self.store.table(f"{P}/rois", rois, f"ROIs of {m.name}", {"tool": "calcium_traces"})
        # findings
        T_s = (T / fps) if fps else None
        if baseline == "rolling" and T < 2 * w:
            self._add(Finding("calcium.short_for_baseline", "warn",
                              f"{m.name}: {T} frames" + (f" ({T_s:.0f} s)" if T_s else "") + f" is less than twice the "
                              f"baseline window ({w} frames): the rolling percentile follows the transients, so F0 is "
                              "too high and dF/F too low. Use a shorter baseline_window_s or a stated baseline_period.",
                              [m.name], {"frames": T, "window_frames": w}))
        else:
            self._drop("calcium.short_for_baseline", [m.name])
        if bad.any():
            ids = list(rois.roi[bad])
            self._add(Finding("calcium.baseline_not_positive", "warn",
                              f"{m.name}: {len(ids)} ROI(s) have a baseline F0 at or below zero after neuropil "
                              f"subtraction (r = {r:g}): {ids[:10]}. dF/F is undefined for them and they are left "
                              "out. A lower neuropil_r, an offset correction or removing them is needed.", [m.name],
                              {"rois": ids}))
        else:
            self._drop("calcium.baseline_not_positive", [m.name])
        hi = used & (npc > NP_CORR_WARN) & (npr < NP_FLUCT_RATIO)
        if used.sum() and hi.sum() >= 1 and mode == "neuropil" and m.modality == "one_photon":
            ids = list(rois.roi[hi])
            # one-photon: the out-of-focus background around every cell moves with it, so a high correlation with the
            # ring is expected of real cells; a note, not a call that they are not cells
            self._add(Finding("calcium.neuropil_contamination", "info",
                              f"{m.name}: {len(ids)} of {int(used.sum())} ROI(s) have traces correlated > "
                              f"{NP_CORR_WARN} with their surrounding ring ({ids[:10]}). On a one-photon recording "
                              "the out-of-focus background moves with the cells, so this is expected and does not "
                              f"mean they are not cells; the ring subtraction (r = {r:g}) removes only part of that "
                              "background, so dF/F amplitudes are approximate.", [m.name],
                              {"rois": ids, "np_corr": dict(zip(ids, np.round(npc[hi], 3).tolist())),
                               "fraction": round(float(hi.sum() / used.sum()), 3), "modality": "one_photon"}))
        elif used.sum() and hi.sum() >= 1 and mode == "neuropil":
            ids = list(rois.roi[hi])
            self._add(Finding("calcium.neuropil_contamination", "warn",
                              f"{m.name}: {len(ids)} of {int(used.sum())} ROI(s) have traces correlated > "
                              f"{NP_CORR_WARN} with their neuropil ring and fluctuating less than {NP_FLUCT_RATIO:g}x as "
                              f"much ({ids[:10]}): their signal is mostly out-of-focus neuropil rather than a cell. "
                              f"Check the neuropil coefficient (r = {r:g}), the focus, and whether these ROIs are "
                              "cells; remove them or report them separately.", [m.name],
                              {"rois": ids, "np_corr": dict(zip(ids, np.round(npc[hi], 3).tolist())),
                               "fraction": round(float(hi.sum() / used.sum()), 3)}))
        else:
            self._drop("calcium.neuropil_contamination", [m.name])
        sat = used & (satf >= SAT_MIN_FRAMES)
        if sat.any():
            ids = list(rois.roi[sat])
            self._add(Finding("calcium.saturated_rois", "warn",
                              f"{m.name}: {len(ids)} ROI(s) reach the camera maximum (in up to "
                              f"{int(satf[sat].max())} frames; {ids[:10]}): their peaks are clipped, so dF/F "
                              "amplitudes are underestimated. Lower the laser power or gain, or leave them out of "
                              "amplitude statistics.", [m.name],
                              {"rois": ids, "frames": dict(zip(ids, satf[sat].astype(int).tolist()))}))
        else:
            self._drop("calcium.saturated_rois", [m.name])
        self._bleach(m)
        self._focus(m)
        if baseline == "rolling" and m.frame_rate_hz:
            self._num(f"{self._P(m)}/baseline_window_s", round(w / m.frame_rate_hz, 2), "s",
                      f"rolling baseline window of {m.name}", "calcium_traces")
        res = {"movie": m.name, "rois": N, "rois_used": int(used.sum()), "removed": len(m.removed),
               "mode": mode, "neuropil_r": r if mode == "neuropil" else None, "baseline": baseline,
               "baseline_window_frames": w if baseline == "rolling" else None, "baseline_percentile": q,
               "noise_dff_median": _r(_nanmedian(noise[used]), 4),
               "np_corr_median": _r(_nanmedian(npc[used]), 3),
               "bleach_pct": _r(m.qc.get("bleach", {}).get("loss_pct"), 1),
               "focus_change_pct": _r(m.qc.get("focus", {}).get("change_pct"), 1),
               "ids": {"rois": f"{P}/rois", "noise": f"{P}/noise_dff_median", "bleach": f"{P}/bleach_pct"}}
        return res

    def _background_sites(self, m, lab, d, allc):
        """Soma-sized disks (diameter d) on a grid one diameter apart, in the motion-valid area at least half a
        diameter plus the neuropil gap from every ROI, each with a neuropil ring as an ROI's (2 px out, one diameter
        wide, no ROI pixels). Returns sparse (disk, ring) averaging matrices, or (None, None)."""
        import scipy.sparse as sp
        Y, X = lab.shape
        rad = d / 2
        R = int(math.ceil(rad))
        yy, xx = np.mgrid[-R:R + 1, -R:R + 1]
        disk = np.hypot(yy, xx) <= rad
        free = m.valid & ~ndi.binary_dilation(lab > 0, iterations=max(1, int(round(rad))) + NEUROPIL_GAP_PX)
        fits = ndi.binary_erosion(free, structure=disk)
        step = max(2, int(round(d)))
        cand = [(y, x) for y in range(R, Y - R, step) for x in range(R, X - R, step) if fits[y, x]]
        if not cand:
            return None, None
        if len(cand) > BG_SITES_MAX:
            cand = [cand[int(i)] for i in np.linspace(0, len(cand) - 1, BG_SITES_MAX)]
        w = max(3.0, d)
        pad = R + NEUROPIL_GAP_PX + int(math.ceil(w)) + 1
        ry_, rx_ = np.mgrid[-pad:pad + 1, -pad:pad + 1]
        dist = np.hypot(ry_, rx_)
        ring_k = (dist > rad + NEUROPIL_GAP_PX) & (dist <= rad + NEUROPIL_GAP_PX + w)
        rows, cols, vals, nrows, ncols, nvals = [], [], [], [], [], []
        k = 0
        for (cy, cx) in cand:
            dy, dx = np.nonzero(disk)
            fy, fx = cy + dy - R, cx + dx - R
            ky, kx = np.nonzero(ring_k)
            gy, gx = cy + ky - pad, cx + kx - pad
            ok = (gy >= 0) & (gy < Y) & (gx >= 0) & (gx < X)
            gy, gx = gy[ok], gx[ok]
            ok = m.valid[gy, gx] & ~allc[gy, gx]
            gy, gx = gy[ok], gx[ok]
            if len(gy) < 20:
                continue
            rows += [k] * len(fy)
            cols += list(fy * X + fx)
            vals += [1.0 / len(fy)] * len(fy)
            nrows += [k] * len(gy)
            ncols += list(gy * X + gx)
            nvals += [1.0 / len(gy)] * len(gy)
            k += 1
        if not k:
            return None, None
        return (sp.csr_matrix((vals, (rows, cols)), shape=(k, Y * X)),
                sp.csr_matrix((nvals, (nrows, ncols)), shape=(k, Y * X)))

    def _used(self, m):
        if m.rois is None or m.tr is None:
            return np.zeros(0, bool)
        rem = np.array([x in m.removed for x in m.rois.roi], bool)
        return ~rem & ~np.asarray(m.tr["bad_baseline"], bool)

    def _bleach(self, m):
        t = m.time()
        y = m.mean_trace
        loss, tau, fit = _bleach_fit(t, y)
        m.qc["bleach"] = {"loss_pct": loss, "tau": tau, "fit": fit}
        P = self._P(m)
        self._num(f"{P}/bleach_pct", loss, "%", f"fluorescence lost to photobleaching over {m.name} (exponential fit)",
                  "calcium_traces")
        if loss is not None and loss > BLEACH_WARN_PCT:
            fixed = (m.tr or {}).get("baseline") == "period"
            self._add(Finding("calcium.photobleaching", "warn",
                              f"{m.name}: the field's fluorescence falls {loss:.0f}% over the recording (exponential "
                              f"fit{f', tau {tau:.0f} ' + ('s' if m.frame_rate_hz else 'frames') if tau else ''}). "
                              + ("With a fixed baseline period dF/F drifts down over time: use the rolling baseline. "
                                 if fixed else "The rolling baseline follows slow bleaching, but late transients are "
                                 "smaller in absolute F and the SNR falls. ")
                              + "Lower the excitation, or compare early and late epochs with care.", [m.name],
                              {"loss_pct": round(loss, 1), "tau": _r(tau, 2)}))
        else:
            self._drop("calcium.photobleaching", [m.name])

    def _focus(self, m):
        wk = m.work()
        T = wk.shape[0]
        K = int(min(10, T // 20))
        if K < 4:
            m.qc["focus"] = {"change_pct": None}
            return
        v = m.valid
        sh = []
        edges = np.linspace(0, T, K + 1).astype(int)
        # sharpness of each segment's mean image: energy of the fine band (difference of Gaussians 1-2 px) over the
        # energy of a coarser band (2-4 px); defocus removes the fine band first; the ratio ignores brightness
        # (bleaching) and the 1 px smoothing of a segment average removes most shot noise
        for a, b in zip(edges[:-1], edges[1:]):
            im = wk[a:b].mean(0)
            g1, g2, g4 = (ndi.gaussian_filter(im, s) for s in (1.0, 2.0, 4.0))
            fine, coarse = (g1 - g2)[v], (g2 - g4)[v]
            sh.append(float((fine ** 2).mean()) / max(float((coarse ** 2).mean()), 1e-12))
        sh = np.array(sh)
        x = np.arange(K)
        b, a = np.polyfit(x, sh, 1)
        pred = a + b * x
        ss = ((sh - sh.mean()) ** 2).sum()
        r2 = 1 - ((sh - pred) ** 2).sum() / ss if ss > 0 else 0.0
        change = 100.0 * (pred[-1] / pred[0] - 1) if pred[0] > 0 else None
        m.qc["focus"] = {"change_pct": change, "r2": r2, "sharpness": sh.tolist()}
        P = self._P(m)
        self._num(f"{P}/focus_change_pct", change, "%", f"change in mean-image sharpness over {m.name}",
                  "calcium_traces")
        if change is not None and abs(change) > FOCUS_CHANGE_PCT and r2 >= 0.6:
            self._add(Finding("calcium.focus_drift", "warn",
                              f"{m.name}: the mean image gets {'less' if change < 0 else 'more'} sharp over the "
                              f"recording ({change:+.0f}% from the first to the last tenth, r² {r2:.2f}): the focal "
                              "plane drifted (z drift). Cells leave the ROIs, so late dF/F and event rates are biased; "
                              "compare epochs with care or exclude the drifted part (frame_range).", [m.name],
                              {"change_pct": round(change, 1), "r2": round(r2, 2)}))
        else:
            self._drop("calcium.focus_drift", [m.name])

    # ----------------------------------------------------------- events
    def events(self, threshold_mad=3.0, min_duration_s=0.2, min_duration_frames=None, images=None):
        names = self._names(images)
        k = float(3.0 if threshold_mad is None else threshold_mad)
        if not 1.0 <= k <= 20:
            raise CalciumError("threshold_mad is between 1 and 20 (robust SDs of the noise)")
        out = []
        for n in names:
            m = self.movies[n]
            if m.tr is None:
                raise CalciumError(f"{n}: no traces yet; call calcium_traces first")
            out.append(self._events_one(m, k, min_duration_s, min_duration_frames))
        self.params.update(threshold_mad=k, min_duration_s=min_duration_s, min_duration_frames=min_duration_frames)
        self._record("events", threshold_mad=k, min_duration_s=min_duration_s,
                     min_duration_frames=min_duration_frames, images=images)
        return {"movies": out}

    def _artifact_frames(self, m, T):
        bad = np.zeros(T, bool)
        for t in getattr(m, "blank_frames", None) or []:
            if 0 <= t < T:
                bad[t] = True
        q = (getattr(m, "qc", None) or {}).get("motion") or {}
        for t in set(q.get("residual_frames") or []) | set(q.get("failed_frames") or []):
            if 0 <= t < T:
                bad[t] = True
        if m.valid is not None and m.valid.any() and T > 20:
            fm = m.work()[:, m.valid].mean(1)
            ok = ~bad
            if ok.sum() > 10:
                med, sd = float(np.median(fm[ok])), _mad_sd(fm[ok])
                bad |= fm < med - DIM_FRAME_Z * sd
        return bad

    def _events_one(self, m, k, min_s, min_f):
        from scipy.signal import find_peaks, peak_widths
        dff = m.tr["dff"]
        T, N = dff.shape
        fps = m.frame_rate_hz
        mind = int(min_f) if min_f else (max(1, int(round(float(min_s or 0.2) * fps))) if fps else 2)
        used = self._used(m)
        hp = max(5, int(round((fps or 10) * 1.0))) | 1
        rows = []
        per = []
        inev = np.zeros((T, N), bool)

        # artifact frames (blank, residual motion or failed registration, the whole field dimmed) are flattened to the
        # trace's median and no event may peak within ARTIFACT_MARGIN_S of them: around a dropout the shutter, focus
        # and registration recover over seconds, which reads as events in ROIs and background sites alike
        blank = self._artifact_frames(m, T)
        margin = max(2, mind) + (int(round(ARTIFACT_MARGIN_S * fps)) if fps else 14)
        near_blank = ndi.binary_dilation(blank, iterations=margin) if blank.any() else blank
        m.tr["event_excluded_frames"] = int(near_blank.sum())

        def detect(y, noise_i):
            if blank.any():
                y = np.where(blank, float(np.median(y[~blank])), y)
            ys = ndi.gaussian_filter1d(y, 1.0)
            sd = max(_mad_sd(ys - ndi.median_filter(ys, size=hp, mode="nearest")), 1e-9)
            b0 = float(np.median(ys))
            # an event is a peak of the smoothed trace at least k sigma above the median and k sigma above the trough
            # before it (so a transient riding on the decay of the previous one counts as its own event), at least
            # min_duration wide at half its prominence; it spans its width at 90% of the prominence
            # the thresholds use the larger of the smoothed trace's noise and the raw trace's noise, so that small
            # slow fluctuations (crosstalk from neighbours) in a very clean trace do not count as events
            sd = max(sd, float(noise_i) if np.isfinite(noise_i) else 0.0)
            pks, props = find_peaks(ys, height=b0 + k * sd, prominence=k * sd, width=mind, rel_height=0.5)
            if len(pks) and near_blank.any():
                keep = ~near_blank[pks]
                pks, props = pks[keep], {key: v[keep] for key, v in props.items()}
            top = float((ys[pks].max() - b0) / sd) if len(pks) else 0.0
            return ys, sd, b0, pks, props, top
        # the 'active' level: the BG_ACTIVE_Q percentile of the background sites' largest events (in their sigma)
        bg = m.tr.get("bg")
        level, bg_tops = None, None
        if bg is not None:
            bg_tops = np.array([detect(bg["dff"][:, j], bg["noise"][j])[5] for j in range(bg["dff"].shape[1])
                                if np.isfinite(bg["dff"][:, j]).all()])
            if len(bg_tops) >= BG_SITES_MIN:
                level = max(k, float(np.percentile(bg_tops, BG_ACTIVE_Q)))
        for i in range(N):
            y = dff[:, i]
            if not used[i] or not np.isfinite(y).all():
                per.append(None)
                continue
            ys, sd, b0, pks, props, top = detect(y, m.tr["noise"][i])
            evs = []
            if len(pks):
                w90 = peak_widths(ys, pks, rel_height=0.9, prominence_data=(props["prominences"], props["left_bases"],
                                                                             props["right_bases"]))
                for j, pk in enumerate(pks):
                    s = int(max(0, np.floor(w90[2][j])))
                    e = int(min(T, np.ceil(w90[3][j]) + 1))
                    evs.append((s, e, int(pk), float(props["prominences"][j]), float(props["left_ips"][j]),
                                float(props["right_ips"][j])))
            amps = []
            for s, e, pk, prom, l50, r50 in evs:
                A = float(ys[pk] - b0)
                amps.append(A)
                inev[int(np.floor(l50)):int(np.ceil(r50)) + 1, i] = True
                # kinetics on the unsmoothed trace (smoothing lengthens the rise): 10-90% rise from the onset to the
                # raw peak, decay half-time and an exponential fit from the raw peak down to 20%
                rise = decay = tau = None
                pkr = s + int(np.argmax(y[s:e]))
                Ar = float(y[pkr] - b0)
                seg = y[s:pkr + 1] - b0
                if len(seg) >= 2 and Ar > 0:
                    def cross(level):
                        i = int(np.argmax(seg >= level))
                        if i > 0 and seg[i] > seg[i - 1]:
                            return i - (seg[i] - level) / (seg[i] - seg[i - 1])
                        return float(i)
                    rise = max(cross(0.9 * Ar) - cross(0.1 * Ar), 0.0)
                tail = y[pkr:min(T, e + int(3 * (e - s)) + 2)] - b0
                below = np.where(tail < 0.5 * Ar)[0]
                if len(below):
                    j = int(below[0])
                    decay = float(j - (0.5 * Ar - tail[j]) / (tail[j - 1] - tail[j])) if j > 0 and tail[j - 1] != tail[j] \
                        else float(j)
                fit = tail[: (np.where(tail < 0.2 * Ar)[0][0] if (tail < 0.2 * Ar).any() else len(tail))]
                if len(fit) >= 3 and (fit > 0).all():
                    sl = np.polyfit(np.arange(len(fit)), np.log(fit), 1)[0]
                    tau = float(-1.0 / sl) if sl < 0 else None
                row = {"roi": m.rois.roi.iloc[i], "onset_frame": int(s), "peak_frame": int(pk), "end_frame": int(e),
                       "amplitude_dff": round(A, 4), "prominence_dff": round(prom, 4),
                       "snr": round(A / max(m.tr["noise"][i], 1e-9), 2),
                       "rise_frames": _r(rise, 2), "decay_half_frames": _r(decay, 2), "decay_tau_frames": _r(tau, 2)}
                if fps:
                    row.update(onset_s=round(s / fps, 3), rise_s=_r(rise / fps if rise is not None else None, 3),
                               decay_half_s=_r(decay / fps if decay is not None else None, 3),
                               decay_tau_s=_r(tau / fps if tau is not None else None, 3))
                rows.append(row)
            per.append({"n": len(evs), "amp_med": float(np.median(amps)) if amps else None, "sd": sd, "top": top})
        cols = ["roi", "onset_frame", "peak_frame", "end_frame", "amplitude_dff", "prominence_dff", "snr", "rise_frames",
                "decay_half_frames", "decay_tau_frames"] + (["onset_s", "rise_s", "decay_half_s", "decay_tau_s"]
                                                            if fps else [])
        ev = pd.DataFrame(rows, columns=cols)
        m.ev = ev
        m.tr["in_event"] = inev
        dur_min = (m.good_frames() / fps / 60.0) if fps else None
        rois = m.rois
        rois["n_events"] = [p["n"] if p else None for p in per]
        rois["event_rate_per_min"] = [round(p["n"] / dur_min, 4) if (p and dur_min) else None for p in per]
        rois["amplitude_dff_median"] = [_r(p["amp_med"], 4) if p else None for p in per]
        rois["snr"] = [_r(p["amp_med"] / max(m.tr["noise"][i], 1e-9), 2) if p and p["amp_med"] is not None else None
                       for i, p in enumerate(per)]
        rois["peak_sigma"] = [_r(p["top"], 2) if p else None for p in per]
        rois["active"] = [bool(p and p["n"] > 0 and (level is None or p["top"] >= level)) for p in per]
        m.tr["active_level"], m.tr["bg_tops"] = level, bg_tops
        if fps and len(ev):
            g = ev.groupby("roi")
            for c in ("rise_s", "decay_half_s", "decay_tau_s"):
                rois[f"{c}_median"] = rois.roi.map(g[c].median())
        n_used = int(used.sum())
        act = rois[used & rois.active.to_numpy(bool)]
        P = self._P(m)
        T_ = "calcium_events"
        self._num(f"{P}/n_events", len(ev), "", f"calcium events in {m.name}", T_)
        self._num(f"{P}/fraction_active_pct", 100.0 * len(act) / n_used if n_used else None, "%",
                  f"ROIs of {m.name} whose largest event exceeds what {BG_ACTIVE_Q:g}% of background sites reach"
                  if level is not None else f"ROIs of {m.name} with at least one event", T_)
        if level is not None:
            self._num(f"{P}/active_level_sigma", level, "noise SD", f"the largest event an ROI of {m.name} needs to "
                      f"count as active: the {BG_ACTIVE_Q:g}th percentile over {len(bg_tops)} background sites", T_)
            self._num(f"{P}/background_sites_with_events_pct", 100.0 * float((bg_tops >= k).mean()), "%",
                      f"background sites of {m.name} (no cell) with at least one event at {k:g} SD", T_)
            self._drop("calcium.active_uncalibrated", [m.name])
        else:
            self._add(Finding("calcium.active_uncalibrated", "info",
                              f"{m.name}: 'active' means at least one event; it could not be checked against "
                              "background sites (" + ("ratio mode" if m.tr.get("mode") == "ratio" else
                                                      f"fewer than {BG_SITES_MIN} soma-sized places away from every "
                                                      "ROI") + "), and neuropil fluctuations alone can pass the event "
                              "test, so the fraction active may be overstated.", [m.name], {}))
        if dur_min:
            rates = pd.to_numeric(rois.event_rate_per_min[used], errors="coerce")
            self._num(f"{P}/event_rate_per_min_mean", _nanmean(rates), "events/min",
                      f"mean event rate over the ROIs of {m.name} (inactive ROIs count as 0)", T_)
            self._num(f"{P}/event_rate_per_min_active_mean",
                      _nanmean(pd.to_numeric(act.event_rate_per_min, errors="coerce")), "events/min",
                      f"mean event rate over the active ROIs of {m.name}", T_)
            for c, u in (("rise_s", "s"), ("decay_half_s", "s"), ("decay_tau_s", "s")):
                if f"{c}_median" in rois:
                    self._num(f"{P}/{c}_median", _nanmedian(pd.to_numeric(rois[f"{c}_median"][used], errors="coerce")),
                              u, f"median {c.replace('_s', '').replace('_', ' ')} time over the ROIs of {m.name}", T_)
        self._num(f"{P}/amplitude_dff_median", _nanmedian(pd.to_numeric(act.amplitude_dff_median, errors="coerce")),
                  "dF/F", f"median event amplitude over the active ROIs of {m.name}", T_)
        snr_med = _nanmedian(pd.to_numeric(act.snr, errors="coerce"))
        self._num(f"{P}/snr_median", snr_med, "", f"median event SNR (amplitude / noise) over the active ROIs of {m.name}",
                  T_)
        self.store.table(f"{P}/events", ev, f"calcium events of {m.name}", {"tool": T_})
        self.store.table(f"{P}/rois", rois, f"ROIs of {m.name}", {"tool": T_})
        noise_med = _nanmedian(m.tr["noise"][used])
        low = (snr_med is not None and snr_med < LOW_SNR) or (
            noise_med is not None and noise_med > LOW_SNR_NOISE and len(act) < max(3, 0.2 * n_used))
        if n_used and low:
            self._add(Finding("calcium.low_snr", "warn",
                              f"{m.name}: low signal-to-noise (noise {noise_med:.3f} dF/F" +
                              (f", median event SNR {snr_med:.1f}" if snr_med is not None else "") + f", {len(act)} of "
                              f"{n_used} ROIs active): single transients are near the noise, so events are missed and "
                              "rates are underestimated. Report with this caveat, or bin frames/average trials.",
                              [m.name], {"noise_dff_median": _r(noise_med, 4), "snr_median": _r(snr_med, 2)}))
        else:
            self._drop("calcium.low_snr", [m.name])
        if self.figures:
            self._trace_figure(m)
            self._raster_figure(m)
        return {"movie": m.name, "events": len(ev), "rois_used": n_used, "active_rois": len(act),
                "active_level_sigma": _r(level, 2), "frames_excluded_from_events": m.tr["event_excluded_frames"],
                "fraction_active_pct": _r(100.0 * len(act) / n_used if n_used else None, 1),
                "event_rate_per_min_mean": _r(_nanmean(pd.to_numeric(rois.event_rate_per_min[used], errors="coerce")), 3)
                if dur_min else None,
                "amplitude_dff_median": _r(_nanmedian(pd.to_numeric(act.amplitude_dff_median, errors="coerce")), 3),
                "snr_median": _r(snr_med, 2), "min_duration_frames": mind,
                "note": None if fps else "no frame rate: counts and amplitudes only (no rates or kinetics)",
                "ids": {"events": f"{P}/events", "rate": f"{P}/event_rate_per_min_mean",
                        "active": f"{P}/fraction_active_pct"}}

    # --------------------------------------------------------- stimulus
    def stimulus(self, stim_times_s=None, stim_frames=None, stim_file=None, pre_s=2.0, post_s=5.0, response_s=None,
                 test="auto", alpha=0.05, images=None):
        names = self._names(images)
        test = str(test or "auto").lower()
        if test not in ("auto", "wilcoxon", "zscore"):
            raise CalciumError("test is 'auto', 'wilcoxon' (signed-rank, FDR across ROIs) or 'zscore' (3 SD)")
        times = _maybe_json(stim_times_s)
        frames = _maybe_json(stim_frames)
        if stim_file:
            times = self._stim_file(stim_file)
        if times is None and frames is None:
            raise CalciumError("give stim_times_s (seconds), stim_frames, or stim_file (a CSV with a time column)")
        out = []
        for n in names:
            m = self.movies[n]
            if m.tr is None:
                raise CalciumError(f"{n}: no traces yet; call calcium_traces first")
            out.append(self._stim_one(m, times, frames, float(pre_s or 2.0), float(post_s or 5.0), response_s, test,
                                      float(alpha or 0.05)))
        self._record("stimulus", stim_times_s=stim_times_s, stim_frames=stim_frames,
                     stim_file=Path(str(stim_file)).name if stim_file else None, pre_s=pre_s, post_s=post_s,
                     response_s=response_s, test=test, alpha=alpha, images=images)
        return {"movies": out}

    def _stim_file(self, name):
        p = self._file(name)
        df = pd.read_csv(p, sep=None, engine="python")
        cols = {c.lower(): c for c in df.columns}
        mcol = next((cols[c] for c in ("movie", "file", "recording", "image") if c in cols), None)
        tcol = next((cols[c] for c in cols if c in ("time_s", "time", "t", "onset", "onset_s", "stim_time", "seconds")),
                    None)
        if tcol is None:
            raise CalciumError(f"{p.name}: no time column (time_s, time, onset)")
        if mcol:
            return {clean_id_part(_stem(str(k))): list(g[tcol].astype(float)) for k, g in df.groupby(mcol)}
        return list(df[tcol].astype(float))

    def _stim_one(self, m, times, frames, pre, post, resp, test, alpha):
        from scipy import stats as sst
        fps = m.frame_rate_hz
        dff = m.tr["dff"]
        T, N = dff.shape
        sel = times
        if isinstance(sel, dict):
            sel = sel.get(m.name, sel.get(m.sample, sel.get("*")))
        if frames is not None:
            fr = frames.get(m.name, frames.get("*")) if isinstance(frames, dict) else frames
            on = [int(x) for x in (fr or [])]
        else:
            if sel is None:
                return {"movie": m.name, "skipped": "no stimulus times for this movie"}
            if not fps:
                raise CalciumError(f"{m.name}: stimulus times in seconds need a frame rate; give stim_frames or "
                                   "frame_rate_hz")
            on = [int(round(float(t) * fps)) for t in sel]
        f = fps or 1.0
        npre, npost = max(1, int(round(pre * f))), max(1, int(round(post * f)))
        resp = _maybe_json(resp)
        if resp is None or resp == "":
            rw = [0.0, min(2.0, post)]
        elif isinstance(resp, (int, float)):
            rw = [0.0, float(resp)]
        else:
            rw = _two(resp, "response_s")
        rw = [max(0.0, rw[0]), min(post, rw[1])]
        r0, r1 = int(round(rw[0] * f)), max(int(round(rw[0] * f)) + 1, int(round(rw[1] * f)))
        trials = [t for t in on if t - npre >= 0 and t + npost <= T]
        dropped = len(on) - len(trials)
        used = self._used(m)
        if not trials:
            raise CalciumError(f"{m.name}: no stimulus has {pre:g} s before and {post:g} s after it inside the movie")
        seg = np.stack([dff[t - npre:t + npost] for t in trials], 0)          # trials, time, rois
        base = seg[:, :npre].mean(1)                                          # trials, rois
        post_m = seg[:, npre + r0:npre + r1].mean(1)
        delta = post_m - base
        resp_mean = np.nanmean(delta, 0)
        nt = len(trials)
        how = test if test != "auto" else ("wilcoxon" if nt >= RESPONDER_MIN_TRIALS_WILCOXON else "zscore")
        p = np.full(N, np.nan)
        if how == "wilcoxon":
            for i in range(N):
                if used[i] and np.isfinite(delta[:, i]).all() and np.any(delta[:, i] != 0):
                    p[i] = sst.wilcoxon(delta[:, i], alternative="greater").pvalue
            q = np.full(N, np.nan)
            ok = np.isfinite(p)
            q[ok] = _bh(p[ok])
            resp_flag = ok & (q < alpha) & (resp_mean > 0)
            rule = (f"one-sided Wilcoxon signed-rank test of the mean dF/F {rw[0]:g}-{rw[1]:g} s after vs {pre:g} s "
                    f"before each stimulus over {nt} trials, Benjamini-Hochberg FDR {alpha:g} across ROIs")
        else:
            avg = np.nanmean(seg, 0)
            bsd = np.nanstd(avg[:npre], 0, ddof=1) if npre > 1 else np.nanstd(seg[:, :npre].reshape(-1, N), 0)
            bsd = np.where(bsd > 0, bsd, np.nan)
            z = (np.nanmean(avg[npre + r0:npre + r1], 0) - np.nanmean(avg[:npre], 0)) / bsd
            q = np.full(N, np.nan)
            resp_flag = used & np.isfinite(z) & (z > 3)
            p = z
            rule = (f"trial-averaged dF/F {rw[0]:g}-{rw[1]:g} s after the stimulus more than 3 SD above the "
                    f"{pre:g} s pre-stimulus baseline ({nt} trial(s); fewer than {RESPONDER_MIN_TRIALS_WILCOXON} for "
                    "the signed-rank test)")
        resp_flag = resp_flag & used
        rois = m.rois
        rois["response_dff"] = np.round(resp_mean, 4)
        rois["responder"] = resp_flag
        rois["responder_stat"] = np.round(p, 5)
        if how == "wilcoxon":
            rois["responder_q"] = np.round(q, 5)
        m.stim = {"trials": trials, "pre": npre, "post": npost, "rule": rule, "test": how,
                  "psth": np.nanmean(seg, 0), "seg": seg, "window": rw}
        P = f"{self._P(m)}/stim"
        T_ = "calcium_stimulus"
        nu = int(used.sum())
        self._num(f"{P}/n_trials", nt, "", f"stimuli with full windows in {m.name}", T_)
        self._num(f"{P}/responders_pct", 100.0 * resp_flag.sum() / nu if nu else None, "%",
                  f"ROIs of {m.name} responding to the stimulus", T_)
        self._num(f"{P}/response_dff_mean", _nanmean(resp_mean[used]), "dF/F",
                  f"mean stimulus response over the ROIs of {m.name}", T_)
        self._num(f"{P}/response_dff_mean_responders", _nanmean(resp_mean[resp_flag]), "dF/F",
                  f"mean stimulus response over the responding ROIs of {m.name}", T_)
        self.store.text(f"{P}/test", rule, "responder test", {"tool": T_})
        self.store.table(f"{self._P(m)}/rois", rois, f"ROIs of {m.name}", {"tool": T_})
        if self.figures:
            self._stim_figure(m)
        return {"movie": m.name, "trials": nt, "trials_outside_movie": dropped, "test": how, "rule": rule,
                "responders": int(resp_flag.sum()), "rois_used": nu,
                "responders_pct": _r(100.0 * resp_flag.sum() / nu if nu else None, 1),
                "response_dff_mean": _r(_nanmean(resp_mean[used]), 4),
                "ids": {"responders": f"{P}/responders_pct", "test": f"{P}/test"}}

    # -------------------------------------------------------- synchrony
    def synchrony(self, burst_fraction=0.5, min_burst_s=None, images=None):
        names = self._names(images)
        bf = float(0.5 if burst_fraction is None else burst_fraction)
        if not 0 < bf <= 1:
            raise CalciumError("burst_fraction is between 0 and 1 (fraction of ROIs in an event at once)")
        out = []
        for n in names:
            m = self.movies[n]
            if m.ev is None:
                raise CalciumError(f"{n}: no events yet; call calcium_events first")
            out.append(self._sync_one(m, bf, min_burst_s))
        self._record("synchrony", burst_fraction=bf, min_burst_s=min_burst_s, images=images)
        return {"movies": out}

    def _sync_one(self, m, bf, min_s):
        used = self._used(m)
        dff = m.tr["dff"][:, used]
        T, N = dff.shape
        fps = m.frame_rate_hz
        P = f"{self._P(m)}/sync"
        T_ = "calcium_synchrony"
        res = {"movie": m.name, "rois_used": N}
        if N >= 2:
            C = np.corrcoef(dff.T)
            iu = np.triu_indices(N, 1)
            cv = C[iu]
            yx = m.rois.loc[used, ["y", "x"]].to_numpy(float)
            dist = np.hypot(*(yx[:, None, :] - yx[None, :, :]).transpose(2, 0, 1))[iu]
            far = dist >= 2 * (m.diameter_px or self._default_diameter(m))
            res.update(corr_mean=_r(np.nanmean(cv), 4), corr_median=_r(np.nanmedian(cv), 4),
                       corr_mean_distant=_r(np.nanmean(cv[far]), 4) if far.any() else None, pairs=int(len(cv)))
            self._num(f"{P}/corr_mean", np.nanmean(cv), "r", f"mean pairwise dF/F correlation in {m.name}", T_)
            if far.any():
                self._num(f"{P}/corr_mean_distant", np.nanmean(cv[far]), "r",
                          f"mean dF/F correlation of ROI pairs >= 2 diameters apart in {m.name}", T_)
        inev = m.tr["in_event"][:, used]
        frac = inev.mean(1) if N else np.zeros(T)
        mind = int(round(float(min_s) * fps)) if (min_s and fps) else 1
        bursts = [(a, b) for a, b in _runs(frac >= bf) if b - a >= mind] if N >= 3 else []
        gap = int(round(0.5 * fps)) if fps else 2
        merged = []
        for a, b in bursts:
            if merged and a - merged[-1][1] <= gap:
                merged[-1] = (merged[-1][0], b)
            else:
                merged.append((a, b))
        part = [float(inev[a:b].any(0).mean()) for a, b in merged]
        res.update(bursts=len(merged), burst_fraction=bf,
                   burst_participation_pct=_r(100 * np.mean(part), 1) if part else None)
        self._num(f"{P}/bursts", len(merged), "", f"network bursts in {m.name} (>= {bf:g} of ROIs in an event)", T_)
        if part:
            self._num(f"{P}/burst_participation_pct", 100 * np.mean(part), "%",
                      f"mean % of ROIs active in a network burst of {m.name}", T_)
        if fps:
            dur_min = m.good_frames() / fps / 60
            self._num(f"{P}/burst_rate_per_min", len(merged) / dur_min, "bursts/min", f"network burst rate of {m.name}",
                      T_)
            res["burst_rate_per_min"] = _r(len(merged) / dur_min, 3)
            if len(merged) >= 3:
                ibi = np.diff([a for a, _ in merged]) / fps
                self._num(f"{P}/ibi_s_mean", float(ibi.mean()), "s", f"mean inter-burst interval in {m.name}", T_)
                self._num(f"{P}/ibi_cv", float(ibi.std(ddof=1) / ibi.mean()) if ibi.mean() > 0 else None, "",
                          f"coefficient of variation of the inter-burst interval in {m.name}", T_)
                res.update(ibi_s_mean=_r(ibi.mean(), 2), ibi_cv=_r(ibi.std(ddof=1) / ibi.mean(), 3))
        m.sync = {"frac": frac, "bursts": merged}
        if self.figures:
            self._raster_figure(m)
        res["ids"] = {"corr": f"{P}/corr_mean", "bursts": f"{P}/bursts"}
        return res

    # ---------------------------------------------------------- summary
    METRICS = (("fraction_active_pct", "%"), ("event_rate_per_min_mean", "events/min"),
               ("event_rate_per_min_active_mean", "events/min"), ("amplitude_dff_median", "dF/F"),
               ("snr_median", ""), ("rise_s_median", "s"), ("decay_half_s_median", "s"), ("decay_tau_s_median", "s"),
               ("noise_dff_median", "dF/F"), ("bleach_pct", "%"), ("stim/responders_pct", "%"),
               ("stim/response_dff_mean", "dF/F"), ("sync/corr_mean", "r"), ("sync/corr_mean_distant", "r"),
               ("sync/burst_rate_per_min", "bursts/min"), ("sync/burst_participation_pct", "%"),
               ("rois_used", ""), ("n_events", ""))

    def movie_table(self, excluded=None):
        rows = []
        for n, m in self.movies.items():
            T = m.work().shape[0]
            row = {"movie": n, "sample": m.sample, "file": m.path.name, "frames": T,
                   "frame_rate_hz": m.frame_rate_hz, "duration_s": m.duration_s(), "pixel_um": m.pixel_um,
                   "rois_detected": len(m.rois) if m.rois is not None else None,
                   "max_shift_px": (m.qc.get("motion") or {}).get("max_shift_px")}
            for key, _ in self.METRICS:
                a = self.store.get(f"{self._P(m)}/{key}")
                if a is not None and a.kind == "number":
                    row[key.replace("/", "_")] = a.value if a.value == a.value else None
            row["excluded"] = self.is_excluded(n, excluded) or ""
            rows.append(row)
        return pd.DataFrame(rows)

    def roi_table(self, excluded=None):
        frames = []
        for n, m in self.movies.items():
            if m.rois is None:
                continue
            d = m.rois.copy()
            d.insert(0, "sample", m.sample)
            d.insert(0, "movie", n)
            if excluded:
                d["movie_excluded"] = self.is_excluded(n, excluded) or ""
            frames.append(d)
        if not frames:
            raise CalciumError("no ROIs yet; run calcium_detect_rois")
        return pd.concat(frames, ignore_index=True)

    def event_table(self):
        frames = []
        for n, m in self.movies.items():
            if m.ev is not None and len(m.ev):
                d = m.ev.copy()
                d.insert(0, "sample", m.sample)
                d.insert(0, "movie", n)
                frames.append(d)
        if not frames:
            raise CalciumError("no events yet; run calcium_events")
        return pd.concat(frames, ignore_index=True)

    def summarize(self, group_by="sample", excluded=None, conditions=None):
        self._need()
        df = self.movie_table(excluded)
        inc = df[df.excluded == ""]
        metrics = [k.replace("/", "_") for k, _ in self.METRICS if k.replace("/", "_") in df.columns]
        units = {k.replace("/", "_"): u for k, u in self.METRICS}
        rows, fig = [], []
        for s, g in inc.groupby("sample", sort=False):
            row = {"sample": s, "n_movies": len(g), "movies": ";".join(g["movie"])}
            base = f"calcium/sample/{clean_id_part(s)}"
            self.store.number(f"{base}/n_movies", len(g), "", f"movies (fields) of {s} used",
                              {"tool": "calcium_summarize"})
            for mtr in metrics:
                v = pd.to_numeric(g[mtr], errors="coerce").dropna()
                if not len(v):
                    continue
                row[mtr] = float(v.mean())
                row[mtr + "_sd"] = float(v.std(ddof=1)) if len(v) > 1 else None
                self.store.number(f"{base}/{mtr}", v.mean(), units.get(mtr, ""),
                                  f"{mtr} of {s}: ROIs averaged within each movie, then the mean over {len(v)} movie(s)",
                                  {"tool": "calcium_summarize", "movies": list(g["movie"])})
            act = tot = 0
            for mv in g["movie"]:
                mm = self.movies[mv]
                if mm.rois is not None and "active" in mm.rois:
                    u = self._used(mm)
                    act += int((mm.rois.active.to_numpy(bool) & u).sum())
                    tot += int(u.sum())
            if tot:
                row["fraction_active_pct_pooled"] = 100.0 * act / tot
                row["rois_total"] = tot
                self.store.number(f"{base}/fraction_active_pct_pooled", 100.0 * act / tot, "%",
                                  f"active ROIs as % of all ROIs pooled over the movies of {s}",
                                  {"tool": "calcium_summarize"})
            rows.append(row)
            for mtr, label in (("event_rate_per_min_mean", "Event rate"), ("fraction_active_pct", "Active ROIs"),
                               ("amplitude_dff_median", "Event amplitude"), ("stim_responders_pct", "Stimulus responders"),
                               ("sync_burst_rate_per_min", "Network burst rate")):
                if mtr in row:
                    fig.append({"sample": s, "measure": label, "value": row[mtr], "unit": units.get(mtr, ""),
                                "value_id": f"calcium/sample/{{sample}}/{mtr}"})
        sdf = pd.DataFrame(rows) if rows else pd.DataFrame(columns=["sample", "n_movies", "movies"])
        self.store.table("calcium/samples", sdf, "per-sample calcium imaging summary")
        self.store.table("calcium/movies", df, "per-movie calcium imaging results")
        if fig:
            self.store.table("calcium/figure_data", pd.DataFrame(fig), "per-sample calcium values for final figures")
        res = {"group_by": "sample", "samples": json.loads(sdf.to_json(orient="records")),
               "excluded_movies": list(df["movie"][df.excluded != ""]),
               "id_pattern": "calcium/sample/<sample>/<metric>, e.g. calcium/sample/<s>/event_rate_per_min_mean",
               "note": "ROIs are averaged within each movie and movies within each sample: the sample is the "
                       "replicate for group statistics (compare_groups value_id calcium/sample/{sample}/<metric>)"}
        gdf = None
        if group_by and group_by != "sample":
            conditions = conditions or {}
            sdf["group"] = [conditions.get(s, {}).get(group_by) for s in sdf["sample"]]
            if sdf["group"].isna().all():
                raise CalciumError(f"no sample has a {group_by!r} condition; known fields: "
                                   f"{sorted({k for c in conditions.values() for k in c})}")
            grow = []
            for gv, gg in sdf.dropna(subset=["group"]).groupby("group", sort=False):
                row = {group_by: gv, "n_samples": len(gg), "samples": ";".join(gg["sample"])}
                gbase = f"calcium/group/{clean_id_part(group_by)}/{clean_id_part(gv)}"
                self.store.number(f"{gbase}/n_samples", len(gg), "", f"samples in {group_by}={gv}",
                                  {"tool": "calcium_summarize"})
                for mtr in metrics:
                    v = pd.to_numeric(gg[mtr], errors="coerce").dropna() if mtr in gg else pd.Series(dtype=float)
                    if len(v):
                        row[mtr] = float(v.mean())
                        row[mtr + "_sd"] = float(v.std(ddof=1)) if len(v) > 1 else None
                        self.store.number(f"{gbase}/{mtr}", v.mean(), units.get(mtr, ""),
                                          f"{mtr} in {group_by}={gv}, mean over {len(v)} sample(s)",
                                          {"tool": "calcium_summarize"})
                grow.append(row)
            gdf = pd.DataFrame(grow)
            self.store.table(f"calcium/groups/{clean_id_part(group_by)}", gdf, f"calcium summary by {group_by}")
            res["groups"] = json.loads(gdf.to_json(orient="records"))
            res["group_by"] = group_by
        self.summary = {"samples": sdf, "groups": gdf, "group_by": group_by}
        if self.figures:
            self._rate_figure(excluded)
        self._record("summarize", group_by=group_by, excluded=dict(excluded or {}),
                     conditions=conditions if group_by != "sample" else None)
        return res

    # ------------------------------------------------------------- review
    def review_payload(self, out_dir, prefix="calcium_review"):
        """Per movie: the mean and correlation images as PNGs (paths relative to out_dir), the ROI outlines, flags and
        per-ROI numbers; and the current parameters."""
        from skimage.measure import approximate_polygon, find_contours
        d = Path(out_dir) / prefix
        d.mkdir(parents=True, exist_ok=True)
        movies = []
        for n, m in self.movies.items():
            if m.labels is None:
                continue
            imgs = {}
            for key, im in (("mean", m.mean_img), ("corr", m.corr_img)):
                if im is None:
                    continue
                lo, hi = np.percentile(im[m.valid] if m.valid.any() else im, [1, 99.7])
                u8 = (np.clip((im - lo) / max(hi - lo, 1e-9), 0, 1) * 255).astype(np.uint8)
                from PIL import Image
                p = d / f"{n}_{key}.png"
                Image.fromarray(u8).save(p)
                imgs[key] = str(p.relative_to(out_dir))
            rois = []
            used = self._used(m) if m.tr is not None else np.ones(len(m.rois), bool)
            for i, r in enumerate(m.rois.itertuples()):
                mk = m.labels == r.label
                ys, xs = np.nonzero(mk)
                y0, x0 = max(0, ys.min() - 1), max(0, xs.min() - 1)
                sub = np.pad(mk[y0:ys.max() + 2, x0:xs.max() + 2], 1)
                cs = find_contours(sub.astype(float), 0.5)
                c = max(cs, key=len) if cs else np.array([[ys.mean() - y0 + 1, xs.mean() - x0 + 1]])
                c = approximate_polygon(c, 0.4)
                pts = [[round(float(x + x0 - 1 + 0.5), 1), round(float(y + y0 - 1 + 0.5), 1)] for y, x in c]
                row = {"roi": r.roi, "y": float(r.y), "x": float(r.x), "area_px": int(r.area_px),
                       "flags": [f for f in str(r.flags).split(",") if f], "removed": r.roi in m.removed,
                       "contour": pts}
                for k in ("snr", "event_rate_per_min", "n_events", "np_corr", "saturated_frames", "responder"):
                    if k in m.rois.columns:
                        v = getattr(r, k)
                        row[k] = None if v is None or (isinstance(v, float) and not np.isfinite(v)) else \
                            (bool(v) if isinstance(v, (bool, np.bool_)) else (float(v) if isinstance(v, (int, float, np.number)) else v))
                row["used"] = bool(used[i]) if i < len(used) else True
                rois.append(row)
            Y, X = m.labels.shape
            movies.append({"movie": n, "sample": m.sample, "width": X, "height": Y, "images": imgs,
                           "frame_rate_hz": m.frame_rate_hz, "method": m.roi_method,
                           "cell_diameter_px": _r(m.diameter_px, 1), "rois": rois})
        params = {k: self.params.get(k) for k in ("neuropil_r", "baseline_window_s", "baseline_percentile",
                                                  "threshold_mad", "min_duration_s")}
        return {"movies": movies, "params": params}

    # ------------------------------------------------------------ figures
    def _plt(self):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        return plt

    def _roi_figure(self, m):
        from skimage.segmentation import find_boundaries
        plt = self._plt()
        fig, axs = plt.subplots(1, 2, figsize=(9, 4.6))
        for ax, (title, im) in zip(axs, (("mean image", m.mean_img), ("correlation image", m.corr_img))):
            if im is None:
                ax.axis("off")
                continue
            lo, hi = np.percentile(im[m.valid] if m.valid.any() else im, [1, 99.7])
            g = np.clip((im - lo) / max(hi - lo, 1e-9), 0, 1)
            rgb = np.repeat(g[..., None], 3, -1)
            if m.labels is not None and m.labels.max():
                b = find_boundaries(m.labels, mode="inner")
                rgb[b] = (0.0, 0.85, 1.0)
                if m.rois is not None:
                    fl_ = [int(r.label) for r in m.rois.itertuples() if r.flags]
                    rm = [int(r.label) for r in m.rois.itertuples() if r.roi in m.removed]
                    rgb[b & np.isin(m.labels, fl_)] = (1.0, 0.6, 0.0)
                    rgb[b & np.isin(m.labels, rm)] = (1.0, 0.15, 0.15)
            ax.imshow(rgb, interpolation="nearest")
            if m.rois is not None and len(m.rois) <= 80:
                for r in m.rois.itertuples():
                    ax.text(r.x, r.y, str(int(r.label)), color="yellow", fontsize=5, ha="center", va="center")
            ax.set_title(title, fontsize=9)
            ax.axis("off")
        fig.suptitle(f"{m.name}: {0 if m.rois is None else len(m.rois)} ROIs ({m.roi_method}); cyan kept, orange "
                     "flagged, red removed", fontsize=9)
        self.store.figure(f"{self._P(m)}/fig/rois", fig, f"{m.name}: ROIs on the mean and correlation images",
                          {"tool": "calcium_detect_rois"})
        plt.close(fig)

    def _motion_figure(self, m):
        plt = self._plt()
        t = m.time()
        fig, axs = plt.subplots(2, 1, figsize=(6.4, 3.8), sharex=True)
        axs[0].plot(t, m.shifts[:, 0], lw=0.8, label="dy")
        axs[0].plot(t, m.shifts[:, 1], lw=0.8, label="dx")
        axs[0].set_ylabel("shift (px)")
        axs[0].legend(fontsize=7, frameon=False)
        sr = getattr(m, "structure_agreement", m.shift_r)
        axs[1].plot(t, sr, lw=0.8, color="k")
        rf = (m.qc.get("motion") or {}).get("residual_frames") or []
        if rf:
            axs[1].plot(t[rf], sr[rf], "r.", ms=4, label="residual motion")
            axs[1].legend(fontsize=7, frameon=False)
        axs[1].set_ylabel("structure vs ref.")
        axs[1].set_xlabel("time (s)" if m.frame_rate_hz else "frame")
        fig.suptitle(f"{m.name}: rigid motion correction", fontsize=9)
        self.store.figure(f"{self._P(m)}/fig/motion", fig, f"{m.name}: per-frame shifts and residual motion",
                          {"tool": "calcium_motion_correct"})
        plt.close(fig)

    def _trace_figure(self, m, n=8):
        plt = self._plt()
        used = self._used(m)
        r = m.rois
        order = r.assign(_s=pd.to_numeric(r.get("snr"), errors="coerce").fillna(-1))[used].sort_values(
            "_s", ascending=False).index[:n]
        if not len(order):
            return
        t = m.time()
        dff = m.tr["dff"]
        fig, ax = plt.subplots(figsize=(7.2, 0.62 * len(order) + 1.0))
        off = 0.0
        step = max(0.3, float(np.nanpercentile(dff[:, order], 99.5)) * 0.9)
        for i in order[::-1]:
            y = dff[:, i]
            ax.plot(t, y + off, lw=0.7, color="#0072B2")
            if m.ev is not None and len(m.ev):
                e = m.ev[m.ev.roi == r.roi.iloc[i]]
                ax.plot(t[e.peak_frame.to_numpy(int)], y[e.peak_frame.to_numpy(int)] + off, "v", color="#D55E00", ms=3)
            ax.text(t[0] - (t[-1] - t[0]) * 0.01, off, r.roi.iloc[i], fontsize=6, ha="right", va="bottom")
            off += step
        ax.set_yticks([])
        ax.set_xlabel("time (s)" if m.frame_rate_hz else "frame")
        ax.plot([t[-1], t[-1]], [0, min(step, 1.0)], color="k", lw=1.5)
        ax.text(t[-1], min(step, 1.0) / 2, f" {min(step, 1.0):.2g} dF/F", fontsize=6, va="center")
        for s in ("left", "top", "right"):
            ax.spines[s].set_visible(False)
        ax.set_title(f"{m.name}: dF/F of example ROIs (highest SNR); triangles mark event peaks", fontsize=9)
        self.store.figure(f"{self._P(m)}/fig/traces", fig, f"{m.name}: dF/F traces of example ROIs",
                          {"tool": "calcium_events"})
        plt.close(fig)

    def _raster_figure(self, m):
        plt = self._plt()
        used = self._used(m)
        if not used.any():
            return
        dff = m.tr["dff"][:, used]
        rr = m.rois[used]
        rate = pd.to_numeric(rr.get("n_events", pd.Series([0] * len(rr))), errors="coerce").fillna(0).to_numpy()
        order = np.argsort(-rate, kind="stable")
        t = m.time()
        fig, axs = plt.subplots(2, 1, figsize=(7.2, 4.6), sharex=True, gridspec_kw={"height_ratios": [4, 1]})
        vmax = float(np.nanpercentile(dff, 99)) if np.isfinite(dff).any() else 1.0
        im = axs[0].imshow(dff[:, order].T, aspect="auto", cmap="magma", vmin=0, vmax=max(vmax, 1e-3),
                           extent=[t[0], t[-1], len(order), 0], interpolation="nearest")
        axs[0].set_ylabel("ROI (by activity)")
        cb = fig.colorbar(im, ax=axs[0], fraction=0.03, pad=0.01)
        cb.set_label("dF/F", fontsize=7)
        if "in_event" in m.tr:
            frac = m.tr["in_event"][:, used].mean(1)
            axs[1].plot(t, 100 * frac, lw=0.8, color="k")
            if m.sync:
                for a, b in m.sync["bursts"]:
                    axs[1].axvspan(t[a], t[min(b, len(t) - 1)], color="#E69F00", alpha=0.4, lw=0)
            axs[1].set_ylabel("% ROIs\nin event", fontsize=7)
        axs[1].set_xlabel("time (s)" if m.frame_rate_hz else "frame")
        fig.suptitle(f"{m.name}: dF/F of all ROIs" + ("; shaded: network bursts" if m.sync else ""), fontsize=9)
        self.store.figure(f"{self._P(m)}/fig/raster", fig, f"{m.name}: dF/F heatmap of all ROIs",
                          {"tool": "calcium_events"})
        plt.close(fig)

    def _stim_figure(self, m):
        plt = self._plt()
        s = m.stim
        used = self._used(m)
        f = m.frame_rate_hz or 1.0
        t = (np.arange(s["pre"] + s["post"]) - s["pre"]) / f
        resp = m.rois.responder.to_numpy(bool) & used
        non = used & ~resp
        fig, axs = plt.subplots(1, 2, figsize=(8.4, 3.4), gridspec_kw={"width_ratios": [1.1, 1]})
        trial_mean = s["seg"]                                  # trials, time, rois
        for sel, lab, col in ((resp, "responders", "#D55E00"), (non, "non-responders", "#0072B2")):
            if sel.any():
                per = np.nanmean(trial_mean[:, :, sel], 0)    # time, rois
                mu = np.nanmean(per, 1)
                se = np.nanstd(per, 1, ddof=1) / np.sqrt(max(sel.sum(), 1)) if sel.sum() > 1 else np.zeros_like(mu)
                axs[0].plot(t, mu, color=col, lw=1.2, label=f"{lab} (n={int(sel.sum())})")
                axs[0].fill_between(t, mu - se, mu + se, color=col, alpha=0.25, lw=0)
        axs[0].axvline(0, color="k", lw=0.8, ls="--")
        axs[0].axvspan(s["window"][0], s["window"][1], color="#999999", alpha=0.15, lw=0)
        axs[0].set_xlabel("time from stimulus (s)" if m.frame_rate_hz else "frames from stimulus")
        axs[0].set_ylabel("dF/F (mean ± SEM over ROIs)")
        axs[0].legend(fontsize=7, frameon=False)
        psth = s["psth"][:, used]
        order = np.argsort(-np.nanmean(psth[s["pre"]:], 0))
        im = axs[1].imshow(psth[:, order].T, aspect="auto", cmap="RdBu_r",
                           vmin=-np.nanpercentile(np.abs(psth), 99), vmax=np.nanpercentile(np.abs(psth), 99),
                           extent=[t[0], t[-1], len(order), 0], interpolation="nearest")
        axs[1].axvline(0, color="k", lw=0.8, ls="--")
        axs[1].set_ylabel("ROI (by response)")
        axs[1].set_xlabel("time from stimulus (s)" if m.frame_rate_hz else "frames")
        fig.colorbar(im, ax=axs[1], fraction=0.04, pad=0.01).set_label("dF/F", fontsize=7)
        fig.suptitle(f"{m.name}: peri-stimulus dF/F ({len(s['trials'])} trials; {s['test']})", fontsize=9)
        self.store.figure(f"{self._P(m)}/fig/stimulus", fig, f"{m.name}: peri-stimulus averages",
                          {"tool": "calcium_stimulus"})
        plt.close(fig)

    def _rate_figure(self, excluded=None):
        """Per-ROI event rates within each sample (small points, coloured by movie) and each movie's mean (large):
        ROIs are nested in movies and movies in samples, so the sample means are the replicates."""
        plt = self._plt()
        rows = []
        for n, m in self.movies.items():
            if self.is_excluded(n, excluded) or m.rois is None or "event_rate_per_min" not in m.rois:
                continue
            u = self._used(m)
            v = pd.to_numeric(m.rois.event_rate_per_min[u], errors="coerce").dropna()
            if len(v):
                rows.append((m.sample, n, v.to_numpy()))
        if not rows:
            return
        samples = list(dict.fromkeys(r[0] for r in rows))
        fig, ax = plt.subplots(figsize=(max(3.2, 0.9 * len(samples) + 1.6), 3.4))
        rng = np.random.default_rng(0)
        pal = ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00", "#7A5BA6", "#6C757D"]
        for j, (s, n, v) in enumerate(rows):
            x = samples.index(s)
            ax.scatter(x + rng.uniform(-0.18, 0.18, len(v)), v, s=5, alpha=0.35, color=pal[j % 8], lw=0)
            ax.scatter([x], [v.mean()], s=36, color=pal[j % 8], edgecolor="k", lw=0.6, zorder=3)
        for s in samples:
            mm = [v.mean() for s2, _, v in rows if s2 == s]
            ax.hlines(np.mean(mm), samples.index(s) - 0.3, samples.index(s) + 0.3, color="k", lw=1.5)
        ax.set_xticks(range(len(samples)))
        ax.set_xticklabels(samples, rotation=30, ha="right", fontsize=7)
        ax.set_ylabel("event rate (events/min)")
        ax.set_title("Event rate: ROIs (small), movies (large), sample mean (bar)", fontsize=8)
        self.store.figure("calcium/fig/event_rate_by_sample", fig, "event rates per ROI, movie and sample",
                          {"tool": "calcium_summarize"})
        plt.close(fig)

    # ------------------------------------------------------------- verify
    def verify(self, ws=None) -> list[Finding]:
        out = list(self.findings)
        excluded = getattr(ws, "excluded", {}) if ws is not None else {}
        conds = getattr(ws, "conditions", {}) if ws is not None else {}
        rois = {r.lower() for r in self.roi_names()}
        movies_roi = {f"{n}_{r}".lower() for n, m in self.movies.items() if m.rois is not None for r in m.rois.roi}
        samples = {s.lower() for s in self.sample_names()} | {n.lower() for n in self.movies}
        as_cells = sorted(s for s in conds if s.lower() not in samples and (
            s.lower() in rois or s.lower() in movies_roi
            or re.fullmatch(r"(?:.*[_\-/])?(?:roi|cell|neuron)[_\-]?\d+", s.lower())))
        if as_cells:
            out.append(Finding("calcium.cells_as_replicates", "block",
                               f"conditions were recorded for {len(as_cells)} ROIs/cells ({as_cells[:6]}): cells of one "
                               "animal or culture are not independent replicates. Record conditions per sample "
                               "(animal, slice or culture) and compare calcium/sample/{sample}/<metric>.", as_cells[:50],
                               {"n": len(as_cells)}))
        # fields (movies) of one sample used as replicates in a group test
        per = {}
        for n, m in self.movies.items():
            if not self.is_excluded(n, excluded):
                per.setdefault(m.sample, []).append(n)
        multi = {s: v for s, v in per.items() if len(v) > 1}
        movie_conds = [s for s in conds if s in self.movies and self.movies[s].sample != s
                       and self.movies[s].sample in multi]
        if ws is not None and movie_conds:
            tested = [a for a in ws.store.items.values() if a.id.startswith("stats/") and a.id.endswith("/test")
                      and str((a.provenance or {}).get("value_id", "")).startswith("calcium/{sample}")]
            if tested:
                out.append(Finding("calcium.fields_as_replicates", "warn",
                                   f"group statistics treat movies (fields of view) as replicates, but several come "
                                   f"from one sample ({ {s: multi[s] for s in list(multi)[:4]} }). Fields of one "
                                   "animal or culture are not independent: compare calcium/sample/{sample}/<metric>.",
                                   movie_conds[:50], {}))
        single = sorted(s for s, v in per.items() if len(v) == 1)
        if single and len(per) > 1 and any(m.ev is not None for m in self.movies.values()):
            out.append(Finding("calcium.single_movie_sample", "info",
                               f"{len(single)} sample(s) rest on a single movie ({single[:8]}); field-to-field "
                               "variation is unknown for them.", single, {}))
        return out

    def recipe(self):
        return {"version": 1, "ops": self.ops}


def _ratio_wl(c):
    m = re.search(r"(340|380)", str(c))
    return int(m.group(1)) if m else None


def methods_text(rec):
    """A methods paragraph for the recorded calcium-imaging steps."""
    ops = rec.get("ops", []) if isinstance(rec, dict) else rec
    s = []
    load = next((o for o in reversed(ops) if o["op"] == "load"), None)
    if load:
        bits = []
        if load.get("frame_rate_hz"):
            bits.append(f"frame rate {load['frame_rate_hz']:g} Hz")
        if load.get("spatial_bin") and int(load["spatial_bin"]) > 1:
            bits.append(f"{load['spatial_bin']} x {load['spatial_bin']} spatial binning")
        if load.get("temporal_bin") and int(load["temporal_bin"]) > 1:
            bits.append(f"temporal binning by {load['temporal_bin']} frames")
        if load.get("ratio_channels"):
            bits.append("ratio " + "/".join(map(str, load["ratio_channels"])))
        s.append(f"Calcium imaging movies ({len(load.get('files') or [])} file(s)"
                 + (f"; {', '.join(bits)}" if bits else "") + ") were analysed in BioAnalyst.")
    if any(o["op"] == "motion_correct" for o in ops):
        s.append("Frames were corrected for rigid motion by subpixel phase cross-correlation (scikit-image "
                 "phase_cross_correlation, upsampling 10) of band-passed frames against a reference averaged over the "
                 "most stable segment of each movie; the border displaced by the shifts was excluded.")
    det = next((o for o in reversed(ops) if o["op"] == "detect_rois"), None)
    if det:
        mth = det.get("method", "correlation")
        dtxt = (f"{det['cell_diameter_um']:g} µm" if det.get("cell_diameter_um") else
                f"{det['cell_diameter_px']:g} px" if det.get("cell_diameter_px") else "the default size")
        if mth == "correlation" and det.get("seeding") == "one_photon":
            thr = str(det.get("threshold", "auto"))
            s.append("The recording was treated as one-photon, and ROIs were seeded as in CNMF-E (Zhou et al. 2018) "
                     "and Minian: each frame (binned to at most 1,000 frames) was band-passed (Gaussian of a quarter "
                     "cell diameter minus a box of one diameter) and its residual-motion component removed; seeds were "
                     "local maxima of peak-to-noise ratio x local correlation (values under 2 noise SD set to zero) "
                     "where both measures exceeded "
                     + ("the 99.5th percentile" if thr in ("auto", "None") else f"the median + {thr} robust SD")
                     + " of the same measures on the movie's negative excursions away from positive transients (the "
                     "null). Seeds whose activity "
                     "still correlated one diameter away (out-of-focus sources) were dropped, seeds within one "
                     "diameter whose traces correlated above 0.8 were merged, and each ROI was drawn from the pixels "
                     "within 0.75 diameters correlating with its seed's trace above 0.2 of the seed centre's "
                     f"(expected diameter {dtxt}; ROIs of 0.25-2.5 times the expected area kept).")
        elif mth == "correlation":
            s.append("Regions of interest (ROIs) were detected on the local correlation image (mean correlation of "
                     "each pixel's high-passed trace with its eight neighbours) minus its local background (Gaussian "
                     "blur of one cell diameter): local maxima above the median + "
                     f"{det.get('threshold') if str(det.get('threshold', 'auto')) not in ('auto', 'None') else 3} "
                     f"robust SD seeded a watershed, each ROI was cut at its own half-maximum within 0.75 cell "
                     f"diameters of its seed (expected diameter {dtxt}), and ROIs of 0.25-2.5 times the expected "
                     "area were kept.")
        elif mth == "cellpose":
            s.append("Regions of interest (ROIs) were segmented with Cellpose-SAM (cellpose 4, model "
                     f"{CELLPOSE_MODEL}) on a two-channel image of the mean image and the local correlation image "
                     "(mean correlation of each pixel's high-passed trace with its eight neighbours), rescaled to the "
                     f"expected cell diameter ({dtxt}) with a cell-probability threshold of {CELLPOSE_CELLPROB:g}; "
                     "ROIs of 0.25-4 times the expected area were kept.")
        elif mth == "mean":
            s.append(f"ROIs were detected on the mean image after a difference-of-Gaussians filter at the cell scale "
                     f"(expected diameter {dtxt}), by seeded watershed and half-maximum boundaries.")
        elif mth == "labels":
            s.append(f"ROIs were taken from the investigator's label image / ImageJ ROI set ({det.get('label_file')}).")
        elif mth == "grid":
            s.append("The field was divided into square grid ROIs.")
        else:
            s.append("The whole field was analysed as one ROI.")
    tr = next((o for o in reversed(ops) if o["op"] == "traces"), None)
    if tr:
        r = tr.get("neuropil_r", 0.7)
        base = (f"a rolling {tr.get('baseline_percentile', 10):g}th percentile over "
                + (f"{tr['baseline_window_frames']} frames" if tr.get("baseline_window_frames")
                   else f"{tr.get('baseline_window_s', 30):g} s") + " (on block-averaged traces)"
                if tr.get("baseline", "rolling") == "rolling" else
                f"the mean over the baseline period {tr.get('baseline_period')}")
        ratio = bool(load and load.get("ratio_channels"))
        s.append(("For each ROI the mean fluorescence was extracted and the neuropil signal (mean of a ring from 2 px "
                  f"outside the ROI to one cell diameter further, excluding other ROIs) subtracted with a coefficient "
                  f"of {r:g}; " if not ratio else "For each ROI the background-subtracted (5th percentile of the field) "
                  "fluorescence ratio of the two excitation wavelengths was computed; ")
                 + f"the baseline F0 was {base}, and ΔF/F = (F − F0)/F0; frames with residual motion, failed "
                   "registration, no signal or a dimmed field were left out of the baseline (filled in from the "
                   "neighbouring frames) and no event was accepted within 2 s of them." + (
                     f" ROIs removed: {tr['remove_rois']}." if tr.get("remove_rois") else ""))
    ev = next((o for o in reversed(ops) if o["op"] == "events"), None)
    if ev:
        dur = (f"{ev['min_duration_frames']} frames" if ev.get("min_duration_frames")
               else f"{ev.get('min_duration_s', 0.2):g} s")
        s.append(f"Calcium events were detected as peaks of the smoothed ΔF/F (Gaussian, σ = 1 frame) rising "
                 f"{ev.get('threshold_mad', 3):g} times the noise (1.4826 × median absolute deviation of the "
                 "high-passed trace) above both the trace median and the preceding trough, at least "
                 f"{dur} wide at half prominence; event amplitude, 10-90% rise time and decay half-time were measured "
                 "per event. An ROI was counted as active when its largest event exceeded the 95th percentile of the "
                 "largest events of soma-sized background sites (disks on a grid away from every ROI, neuropil-"
                 "corrected and analysed in the same way); where fewer than 20 such sites fitted, or in ratio mode, "
                 "ROIs with at least one event were counted as active.")
    st = next((o for o in reversed(ops) if o["op"] == "stimulus"), None)
    if st:
        s.append(f"Stimulus-aligned responses were the mean ΔF/F after each stimulus minus the mean over "
                 f"{st.get('pre_s', 2):g} s before it; responders were classified by "
                 + ("a one-sided Wilcoxon signed-rank test across trials with Benjamini-Hochberg correction across "
                    "ROIs" if st.get("test") == "wilcoxon" else "a trial-averaged response above 3 SD of the "
                    "pre-stimulus baseline" if st.get("test") == "zscore" else
                    "a one-sided Wilcoxon signed-rank test across trials (Benjamini-Hochberg FDR across ROIs) with six "
                    "or more trials, otherwise a trial-averaged response above 3 SD of the pre-stimulus baseline")
                 + ".")
    sy = next((o for o in reversed(ops) if o["op"] == "synchrony"), None)
    if sy:
        s.append(f"Synchrony was measured as the mean pairwise Pearson correlation of ΔF/F traces, and network bursts "
                 f"as periods in which at least {100 * float(sy.get('burst_fraction', 0.5)):g}% of ROIs were in an "
                 "event.")
    if any(o["op"] == "summarize" for o in ops):
        s.append("Values were averaged over ROIs within each movie and over movies within each sample, so samples "
                 "(not cells) were the replicates for group statistics.")
    return " ".join(s)


def replay(recipe, data, store: ArtifactStore) -> CalciumSession:
    """Re-run a recorded calcium analysis on the movie files, without the model. data: a folder or a list of paths."""
    if isinstance(recipe, (str, Path)):
        recipe = json.loads(Path(recipe).read_text())
    if "ops" not in recipe and "assays" in recipe:
        recipe = recipe["assays"]["calcium"]
    data_dir = Path(data) if isinstance(data, (str, Path)) else (Path(data[0]).parent if data else None)
    paths = find_movies(data) if isinstance(data, (str, Path)) else [Path(p) for p in data]
    sess = CalciumSession(store, data_dir)
    for op in recipe["ops"]:
        kw = {k: v for k, v in op.items() if k not in ("op", "seeding")}      # seeding: a record, not an argument
        if op["op"] == "load":
            want = set(kw.pop("files", []) or [])
            use = [p for p in paths if p.name in want] if want else paths
            sess = CalciumSession(store, data_dir)
            sess.load(use or paths, **kw)
            continue
        getattr(sess, op["op"])(**kw)
    return sess
