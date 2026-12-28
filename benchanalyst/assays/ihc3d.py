"""3-D (z-stack) fluorescence/IHC images: load, per-plane QC, projections, 3-D nuclei segmentation, per-object
3-D measurements, positive calls and spots per nucleus.

The 2-D image module (ihc.py) refuses arrays that are not one plane; this module takes z-stacks:
OME-TIFF and ImageJ hyperstacks (ZYX, ZCYX, ZYXC; the axes come from the file's metadata and a file whose axes
are not stored is refused rather than guessed), or one file per plane (<image>_z01.tif, <image>_z01_DAPI.tif, or a
z_pattern regex with named groups image, z and optionally channel). Time series (T > 1) are refused.

Every length is physical: the voxel size (z, y, x in um) comes from OME PhysicalSize*, ImageJ spacing/resolution,
or the tool argument. Smoothing, distance transforms (scipy's distance_transform_edt with sampling=), spot
filters and surface meshes (marching cubes with spacing=) use it, so an anisotropic stack (z step several times
the pixel) is measured in um, not in voxels. Without a voxel size no volume in um^3 and no density per mm^3 is
reported.

Segmentation: anisotropic Gaussian smoothing (sigma = diameter / 12 in um on each axis), a threshold (Otsu per
stack 'auto', Otsu over all stacks 'auto_batch', or a number in 0-1 of the camera range), hole filling, the 3-D
Euclidean distance transform in um, h-maxima seeds (h = 0.08 x the nucleus diameter) and a 3-D watershed, then a
size filter in um^3. Objects touching the first or last plane are cut by the stack: they are counted separately
and their volumes are left out of the volume quantiles. Densities are objects per mm^3 of the imaged volume, and a
counting-frame density (objects touching the three 'exclusion' faces z=0, y=0, x=0 left out; Gundersen's unbiased
brick) that does not overcount objects crossing the stack border.

Measurements per object: volume (voxels x voxel volume), surface area (marching cubes on the lightly smoothed
object mask, with spacing), sphericity pi^(1/3) (6V)^(2/3) / A (1 for a sphere), equivalent diameter, centroid and
extent in um; per channel mean, integrated and background-corrected integrated intensity (3-D CTCF = integrated -
voxels x background, background = the median outside the objects) and % saturated voxels.

Spots: a scale-normalized 3-D Laplacian of Gaussian with anisotropic sigma (lateral spot_diameter / (2 sqrt 3);
axial twice that or half a z step, whichever is larger: the axial PSF is about twice as long), local maxima above
a threshold ('auto': median + 6 robust SD of the filter response). The response is about half a spot's peak
height above its local background, in 0-1 camera units.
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
from ..findings import Finding
from . import ihc_fluor as fl
from .ihc import _maybe_json, _otsu, _quant, _r, _read_pixel_size, _robust_sd, _sample_from_name, _spec_for, \
    _split_quality, _stem, codec_hint, tiff_asarray

STACK_SUFFIXES = {".tif", ".tiff"}
ANISO_WARN = 4.0             # z step / xy pixel above this: 3-D shape measures are unreliable
MIN_PLANES = 5
ATTEN_WARN_PCT = 30.0        # % signal lost from the first to the last plane with signal
SAT_PLANE_PCT = 1.0          # % of a plane's signal voxels at the camera maximum = saturated plane
FOCUS_REL = 0.25             # edge sharpness below this fraction of the stack median = out-of-focus plane
EMPTY_REL = 0.02             # signal fraction below this fraction of the fullest plane = empty plane
CUT_WARN_FRAC = 0.10
H_FRAC = 0.08                # h-maxima height as a fraction of the nucleus diameter (0.15 merged touching pairs)
MIN_VOL_FRAC = 0.2           # default size filter: objects below 0.2 x the expected nucleus volume
ASPECT_MIN, ASPECT_MAX = 1.25, 4.0   # seeds: z is stretched by the objects' width/height when they are this flat
SPOT_K = 6.0
AXIAL_RATIO = 3.0            # axial / lateral size of a diffraction-limited spot (confocal/widefield, high NA)
Z_PATTERN = r"^(?P<image>.+?)[_\-. ]z(?P<z>\d{1,4})(?:[_\-. ](?P<channel>[A-Za-z][A-Za-z0-9.+\-]*))?$"
PROJ_METHODS = ("max", "mean", "sum", "edf")
UNDERCOUNT_NOTE = ("A projection flattens the stack: objects that overlap in z merge into one, so counts and "
                   "densities on a projection undercount overlapping objects (and an area per mm^2 is not a "
                   "density per mm^3). Use ihc3d_segment for counts in 3-D.")


class Ihc3dError(ValueError):
    pass


def _unit(u):
    u = str(u or "").strip().lower().replace("\\u00b5", "µ").replace("μ", "µ")
    return {"nm": 1e-3, "µm": 1.0, "um": 1.0, "micron": 1.0, "microns": 1.0, "micrometer": 1.0,
            "micrometre": 1.0, "mm": 1e3, "cm": 1e4, "m": 1e6}.get(u)


def _ome_voxel(xml):
    """{z, y, x: um} from the first OME <Pixels> element."""
    m = re.search(r"<(?:\w+:)?Pixels\b[^>]*>", xml or "")
    out = {}
    if not m:
        return out
    tag = m.group(0)
    for ax in "XYZ":
        v = re.search(rf'\bPhysicalSize{ax}="([\d.eE+-]+)"', tag)
        if v:
            u = re.search(rf'\bPhysicalSize{ax}Unit="([^"]+)"', tag)
            f = _unit(u.group(1)) if u else 1.0
            if f and float(v.group(1)) > 0:
                out[ax.lower()] = float(v.group(1)) * f
    return out


def read_stack(path):
    """Read one TIFF: {arr (Z, Y, X, C), planar (no Z axis), axes, axes_source, voxel {z,y,x}, voxel_source,
    channel_names, significant_bits}. Raises Ihc3dError for time series and for files whose axes are not stored."""
    import tifffile
    path = Path(path)
    with tifffile.TiffFile(path) as tif:
        s = tif.series[0]
        axes = s.axes.upper()
        arr = tiff_asarray(tif, path)
        if tif.is_ome:
            src = "OME metadata"
        elif tif.is_imagej:
            src = "ImageJ metadata"
        elif getattr(tif, "is_shaped", False):
            src = "tifffile metadata"
        else:
            src = None
        ome = tif.ome_metadata if tif.is_ome else None
        ij = tif.imagej_metadata or {}
        names = fl.ome_channel_names(ome) if ome else None
        sigbits = fl.ome_significant_bits(ome) if ome else None
        vox, vsrc = {}, {}
        if ome:
            vox = _ome_voxel(ome)
            vsrc = {k: "OME metadata" for k in vox}
        if "x" not in vox:
            ps, pssrc = _read_pixel_size(tif)
            if ps:
                vox["y"] = vox["x"] = float(ps)
                vsrc["y"] = vsrc["x"] = pssrc
        if "z" not in vox and ij.get("spacing"):
            f = _unit(ij.get("unit", "")) or (1.0 if "x" in vox and vsrc.get("x") == "ImageJ metadata" else None)
            if f:
                vox["z"] = float(ij["spacing"]) * f
                vsrc["z"] = "ImageJ metadata"
        labels = ij.get("Labels")
    if len(axes) != arr.ndim:
        raise Ihc3dError(f"{path.name}: axes {axes!r} do not match the data shape {arr.shape}")
    if "T" in axes and arr.shape[axes.index("T")] > 1:
        raise Ihc3dError(f"{path.name} is a time series ({arr.shape[axes.index('T')]} time points, axes {axes}); "
                         "the 3-D tools take one z-stack per file. Export each time point as its own stack.")
    if "S" in axes and "C" not in axes:
        axes = axes.replace("S", "C")
    unknown = [a for i, a in enumerate(axes) if a not in "ZCYX" and arr.shape[i] > 1]
    if unknown:
        if src is None or set(unknown) & set("IQ"):
            raise Ihc3dError(f"{path.name}: the file does not say what its {arr.shape[axes.index(unknown[0])]} "
                             f"pages are (axes {axes}: z planes, channels or time points?). Save it as an OME-TIFF "
                             "or an ImageJ hyperstack, or as one file per plane (<image>_z01.tif).")
        raise Ihc3dError(f"{path.name}: cannot use axis {unknown[0]!r} (axes {axes}); give z-stacks (Z, C, Y, X)")
    keep = [i for i, a in enumerate(axes) if a in "ZCYX"]
    arr = arr.reshape([arr.shape[i] for i in keep])
    ax = "".join(axes[i] for i in keep)
    if "C" not in ax:
        arr, ax = arr[..., None], ax + "C"
    planar = "Z" not in ax
    if planar:
        arr, ax = arr[None], "Z" + ax
    arr = np.transpose(arr, [ax.index(a) for a in "ZYXC"])
    nc = arr.shape[-1]
    if names and len(names) != nc:
        names = None
    if names is None and isinstance(labels, (list, tuple)) and len(labels) >= nc:
        lab = [str(x) for x in labels]
        if len(lab) == nc or (len(lab) >= 2 * nc and lab[nc:2 * nc] == lab[:nc]):
            names = lab[:nc]
    return {"arr": arr, "planar": planar, "axes": ax, "axes_source": src or "plane file",
            "voxel": vox, "voxel_source": vsrc, "channel_names": names, "significant_bits": sigbits}


def find_stacks(data_dir):
    from ..datafiles import data_files          # never earlier analyses' outputs (BenchAnalyst/) or hidden folders
    return data_files(data_dir, STACK_SUFFIXES)


def zstack_hint(path):
    """'stack' (a TIFF with a z axis of more than one plane), 'plane' (a file named like one z plane), or None;
    from the TIFF header and the name only, for folder detection."""
    path = Path(path)
    if re.match(Z_PATTERN, _stem(path), re.I):
        return "plane"
    if path.suffix.lower() not in STACK_SUFFIXES:
        return None
    try:
        import tifffile
        with tifffile.TiffFile(path) as t:
            s = t.series[0]
            ax = s.axes.upper()
            if "Z" in ax and s.shape[ax.index("Z")] > 1 and not ("T" in ax and s.shape[ax.index("T")] > 1):
                return "stack"
    except Exception:  # noqa: BLE001 - detection is a hint
        return None
    return None


def folder_has_zstacks(data_dir, max_files=40):
    files = find_stacks(data_dir)[:max_files]
    hints = [zstack_hint(p) for p in files]
    return bool(files) and sum(h is not None for h in hints) >= max(1, len(files) / 2)


def _parse_voxel(v):
    """voxel_size_um as [z, y, x], [z, xy], {'z':, 'y':, 'x':, 'xy':} or 'z,y,x' -> {axis: um}."""
    v = _maybe_json(v)
    if v is None or v == "" or v == {}:
        return {}
    if isinstance(v, str):
        try:
            v = [float(x) for x in re.split(r"[,x×\s]+", v.strip()) if x]
        except ValueError:
            raise Ihc3dError(f"cannot read voxel_size_um {v!r}; give [z, y, x] in um") from None
    if isinstance(v, (int, float)):
        raise Ihc3dError("give voxel_size_um as [z, y, x] in um (or [z, xy], or {'z': .., 'xy': ..}); one number "
                         "does not say which axis it is")
    if isinstance(v, (list, tuple)):
        v = [float(x) for x in v]
        if len(v) == 3:
            out = {"z": v[0], "y": v[1], "x": v[2]}
        elif len(v) == 2:
            out = {"z": v[0], "y": v[1], "x": v[1]}
        else:
            raise Ihc3dError("voxel_size_um is [z, y, x] or [z, xy] in um")
    elif isinstance(v, dict):
        d = {str(k).lower(): v[k] for k in v}
        out = {}
        if d.get("xy") is not None:
            out["y"] = out["x"] = float(d["xy"])
        for a in "zyx":
            if d.get(a) is not None:
                out[a] = float(d[a])
    else:
        raise Ihc3dError("voxel_size_um is [z, y, x] in um")
    if any(not np.isfinite(x) or x <= 0 for x in out.values()):
        raise Ihc3dError("voxel sizes must be positive numbers (um)")
    return out


# ------------------------------------------------------------------- stack
class Stack:
    def __init__(self, name, paths, arr, channel_names, voxel, voxel_source, axes, axes_source, bit_depth=None,
                 significant_bits=None):
        self.name = name
        self.paths = [Path(p) for p in paths]
        self.path = self.paths[0]
        arr = np.asarray(arr)
        self.arr = arr                                   # Z, Y, X, C in the file's dtype
        self.dtype = str(arr.dtype)
        n_ch = arr.shape[-1]
        names = list(channel_names or [])[:n_ch]
        names += [f"c{i}" for i in range(len(names), n_ch)]
        self.channels = [str(c).lower() for c in names]
        self.voxel = dict(voxel)                         # z, y, x um (missing axes absent)
        self.voxel_source = dict(voxel_source)
        self.axes, self.axes_source = axes, axes_source
        self.sample = name
        self.sample_source = "file name"
        self.bit_depth, self.bit_depth_source = None, ""
        if np.issubdtype(arr.dtype, np.integer):
            self.vmax = float(np.iinfo(arr.dtype).max)
            if bit_depth:
                self.bit_depth, self.bit_depth_source = int(bit_depth), "given"
            elif significant_bits and int(significant_bits) < np.iinfo(arr.dtype).bits:
                self.bit_depth, self.bit_depth_source = int(significant_bits), "OME SignificantBits"
            else:
                b = fl.infer_bit_depth(float(arr.max()), arr.dtype)
                if b and b < 16:
                    self.bit_depth, self.bit_depth_source = b, "inferred from the largest value"
            if self.bit_depth:
                self.vmax = float(2 ** self.bit_depth - 1)
        else:
            self.vmax = max(1.0, float(np.nanmax(arr)))
        self.sha = hashlib.sha256(np.ascontiguousarray(arr).tobytes() + str(arr.shape).encode()).hexdigest()
        self._vol = {}

    @property
    def shape(self):
        return self.arr.shape[:3]

    def spacing(self):
        """(z, y, x) um, or None when any axis is unknown."""
        if all(a in self.voxel for a in "zyx"):
            return tuple(float(self.voxel[a]) for a in "zyx")
        return None

    def anisotropy(self):
        if "z" in self.voxel and "x" in self.voxel:
            return self.voxel["z"] / self.voxel["x"]
        return None

    def vol(self, ch):
        """One channel as float32 in 0-1 of the camera range."""
        i = self.channels.index(ch)
        if i not in self._vol:
            self._vol[i] = self.arr[..., i].astype(np.float32) / self.vmax
        return self._vol[i]

    def raw(self, ch):
        return self.arr[..., self.channels.index(ch)]

    def imaged_volume_mm3(self):
        sp = self.spacing()
        return float(np.prod(self.shape) * np.prod(sp) * 1e-9) if sp else None


def _nuclear_channel(st):
    return next((c for c in st.channels if fl.is_nuclear(c)), st.channels[0])


def _half_max(v):
    """Automatic object threshold: Otsu splits the voxels, the threshold is halfway between the median of each
    side. For blurred bright objects on a dark background that is the half-maximum edge, where the true boundary
    of a uniformly stained object lies; Otsu itself sits lower (the blurred rim pulls the bright class mean down)
    and makes objects too large."""
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    t0 = _otsu(v)
    if not np.isfinite(t0):
        return t0
    lo, hi = v[v <= t0], v[v > t0]
    if not len(lo) or not len(hi):
        return t0
    return 0.5 * (float(np.median(lo)) + float(np.median(hi)))


def _subsample(v, n=2_000_000, seed=0):
    v = np.asarray(v).ravel()
    if v.size <= n:
        return v
    return v[np.random.default_rng(seed).choice(v.size, n, replace=False)]


def _ellipsoid_footprint(r):
    """Boolean ellipsoid with semi-axes r (voxels, per axis)."""
    r = [max(1, int(round(x))) for x in r]
    g = np.ogrid[tuple(slice(-k, k + 1) for k in r)]
    return sum((gi / max(k, 1e-9)) ** 2 for gi, k in zip(g, r)) <= 1.0


# ----------------------------------------------------------------- session
class Ihc3dSession:
    def __init__(self, store: ArtifactStore):
        self.store = store
        self.stacks: "OrderedDict[str, Stack]" = OrderedDict()
        self.findings: list[Finding] = []
        self.ops: list[dict] = []
        self.figures = True
        self.qc_results: dict[str, dict] = {}
        self.seg: dict[str, dict] = {}            # stack -> {labels, objects df, channel, threshold, ...}
        self.meas: dict[str, pd.DataFrame] = {}   # stack -> per-object measurements
        self.meas_params: dict = {}
        self.pos: "OrderedDict[str, dict]" = OrderedDict()   # population -> {params, stacks: {stack: res}}
        self.spots: "OrderedDict[str, dict]" = OrderedDict()  # channel -> {params, stacks: {stack: res}}
        self.projections: "OrderedDict[str, dict]" = OrderedDict()   # projection image name -> {path, stack, ...}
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
        self.findings = [f for f in self.findings if not (f.code == code and f.samples == list(samples))]

    def _need(self):
        if not self.stacks:
            raise Ihc3dError("no z-stacks loaded; call ihc3d_load first")

    def _names(self, images):
        self._need()
        images = _maybe_json(images)
        if isinstance(images, str):
            images = [images]
        if not images:
            return list(self.stacks)
        out = []
        for n in images:
            key = str(n) if str(n) in self.stacks else clean_id_part(_stem(str(n)))
            if key not in self.stacks:
                hits = [k for k, st in self.stacks.items() if str(n) in (st.sample, st.path.name)]
                if not hits:
                    raise Ihc3dError(f"unknown stack {n!r}; stacks are {list(self.stacks)}")
                out += hits
                continue
            out.append(key)
        return list(OrderedDict.fromkeys(out))

    def _channel(self, st, channel):
        if channel is None or str(channel).strip() == "":
            return _nuclear_channel(st)
        key = str(channel).strip().lower()
        if key in st.channels:
            return key
        nk = fl.norm_channel(key)
        for c in st.channels:
            if fl.norm_channel(c) == nk:
                return c
        if re.fullmatch(r"c?\d+", key):
            i = int(key.lstrip("c"))
            if 0 <= i < len(st.channels):
                return st.channels[i]
        raise Ihc3dError(f"{st.name} has no channel {channel!r}; channels are {st.channels}")

    def _P(self, st):
        return f"ihc3d/{st.name}"

    # --------------------------------------------------------------- load
    def load(self, paths, voxel_size_um=None, channel_names=None, sample_map=None, bit_depth=None, z_pattern=None):
        channel_names = _maybe_json(channel_names)
        if isinstance(channel_names, str):
            channel_names = [c.strip() for c in channel_names.split(",") if c.strip()]
        sample_map = _maybe_json(sample_map) or {}
        sample_map = {str(k): str(v) for k, v in sample_map.items()}
        if bit_depth is not None and int(bit_depth) not in (8, 10, 12, 14, 16):
            raise Ihc3dError("bit_depth is 8, 10, 12, 14 or 16")
        given = _parse_voxel(voxel_size_um)
        if z_pattern:
            try:
                re.compile(z_pattern)
            except re.error as e:
                raise Ihc3dError(f"z_pattern is not a valid regex: {e}") from None
            if "(?P<image>" not in z_pattern or "(?P<z>" not in z_pattern:
                raise Ihc3dError("z_pattern needs named groups image and z (and optionally channel), e.g. "
                                 "'(?P<image>.+)_t(?P<z>\\d+)_(?P<channel>\\w+)'")
        entries, unreadable = self._read_entries([Path(p) for p in paths], z_pattern or Z_PATTERN, channel_names)
        self.stacks = OrderedDict()
        conflicts, planar = {}, []
        for e in entries:
            name = clean_id_part(e["stem"])
            if name in self.stacks:
                name = clean_id_part(e["path"].name)
            vox, vsrc = dict(e["voxel"]), dict(e["voxel_source"])
            for a, val in given.items():
                if a in vox and abs(vox[a] - val) / vox[a] > 0.1:
                    conflicts.setdefault(name, {})[a] = {"file": vox[a], "given": val}
                vox[a], vsrc[a] = val, "argument"
            fnames = e.get("channel_names")
            names = list(channel_names) if channel_names else fnames
            st = Stack(name, e["paths"], e["arr"], names, vox, vsrc, e["axes"], e["axes_source"], bit_depth,
                       e.get("significant_bits"))
            if st.shape[0] < 2:
                planar.append(e["path"].name)
                continue
            st.file_channels = fnames
            smp = sample_map.get(e["path"].name, sample_map.get(e["stem"], sample_map.get(name)))
            st.sample = clean_id_part(smp or _sample_from_name(e["stem"]))
            st.sample_source = "sample_map" if smp else "file name"
            self.stacks[name] = st
        if planar:
            unreadable += [{"file": f, "error": "one plane only: a 2-D image (use ihc_load)"} for f in planar]
        if not self.stacks:
            raise Ihc3dError(f"no z-stack could be read: {unreadable}")
        if unreadable:
            self._add(Finding("ihc3d.unreadable_file", "warn",
                              f"{len(unreadable)} file(s) could not be used as z-stacks and are left out: "
                              f"{[u['file'] for u in unreadable][:10]}.{codec_hint(unreadable)}",
                              [u["file"] for u in unreadable],
                              {"errors": unreadable[:20]}))
        if conflicts:
            ex = next(iter(conflicts.items()))
            self._add(Finding("ihc3d.voxel_size_conflict", "warn",
                              f"the voxel size given differs from the file's metadata by more than 10% in "
                              f"{len(conflicts)} stack(s) (e.g. {ex[0]}: {ex[1]}); the given value is used. Check "
                              "the objective and the z step.", list(conflicts), {"conflicts": conflicts}))
        self._record("load", files=[Path(p).name for p in paths], voxel_size_um=voxel_size_um,
                     channel_names=channel_names, sample_map=sample_map or None, bit_depth=bit_depth,
                     z_pattern=z_pattern)
        self._load_checks()
        for st in self.stacks.values():
            P = self._P(st)
            self.store.number(f"{P}/planes", st.shape[0], "", f"z planes in {st.name}", {"tool": "ihc3d_load"})
            for a in "zyx":
                if a in st.voxel:
                    self.store.number(f"{P}/voxel_{a}_um", st.voxel[a], "um",
                                      f"voxel size along {a} of {st.name} ({st.voxel_source.get(a)})",
                                      {"tool": "ihc3d_load"})
            if st.anisotropy():
                self.store.number(f"{P}/anisotropy", st.anisotropy(), "", f"z step / xy pixel of {st.name}",
                                  {"tool": "ihc3d_load"})
            if st.imaged_volume_mm3():
                self.store.number(f"{P}/imaged_volume_mm3", st.imaged_volume_mm3(), "mm3",
                                  f"imaged volume of {st.name}", {"tool": "ihc3d_load"})
        return self.describe()

    def _read_entries(self, paths, pattern, channel_names):
        rx = re.compile(pattern, re.I)
        groups, entries, unreadable = OrderedDict(), [], []
        for p in sorted(paths):
            if p.suffix.lower() not in STACK_SUFFIXES:
                unreadable.append({"file": p.name, "error": "not a TIFF (z-stacks are OME-TIFF, ImageJ TIFF or "
                                                            "one TIFF per plane)"})
                continue
            m = rx.match(_stem(p))
            if m:
                image, z = m.group("image"), int(m.group("z"))
                ch = m.groupdict().get("channel")
                if not ch:
                    sp = fl.split_channel_stem(image, channel_names or ())
                    if sp:
                        image, ch = sp
                groups.setdefault(image, []).append((z, ch, p))
                continue
            try:
                r = read_stack(p)
            except Exception as e:  # noqa: BLE001 - an unreadable file is reported, the rest load
                unreadable.append({"file": p.name, "error": f"{e}"[:300]})
                continue
            entries.append({"stem": _stem(p), "path": p, "paths": [p], **r})
        for image, items in groups.items():
            try:
                entries.append(self._stack_planes(image, items, channel_names))
            except Exception as e:  # noqa: BLE001
                unreadable += [{"file": p.name, "error": f"{e}"[:300]} for _, _, p in items]
        entries.sort(key=lambda e: str(e["path"]))
        return entries, unreadable

    def _stack_planes(self, image, items, channel_names):
        """One file per plane (and per channel): stack them, z in the order of the plane numbers."""
        chans = sorted({c for _, c, _ in items if c}, key=str)
        if chans and any(c is None for _, c, _ in items):
            raise Ihc3dError(f"{image}: some plane files name a channel and some do not")
        zs = sorted({z for z, _, _ in items})
        by = {}
        for z, c, p in items:
            if (z, c) in by:
                raise Ihc3dError(f"{image}: two files for plane {z} channel {c}")
            by[(z, c)] = p
        order = fl.order_channels(chans, channel_names) if chans else [None]
        missing = [(z, c) for z in zs for c in order if (z, c) not in by]
        if missing:
            raise Ihc3dError(f"{image}: plane files missing for (z, channel) {missing[:5]}")
        gaps = [z for z in range(zs[0], zs[-1] + 1) if z not in zs]
        planes, vox, vsrc, names, sig = [], {}, {}, None, None
        for z in zs:
            chs = []
            for c in order:
                r = read_stack(by[(z, c)])
                if r["arr"].shape[0] != 1:
                    raise Ihc3dError(f"{by[(z, c)].name} holds {r['arr'].shape[0]} planes, not one")
                chs.append(r["arr"][0])
                if not vox:
                    vox, vsrc = dict(r["voxel"]), dict(r["voxel_source"])
                    names = r["channel_names"]
                    sig = r["significant_bits"]
            if len({a.shape for a in chs}) > 1 or len({a.dtype for a in chs}) > 1:
                raise Ihc3dError(f"{image}: plane files differ in size or bit depth")
            planes.append(np.concatenate(chs, -1))
        if len({a.shape for a in planes}) > 1:
            raise Ihc3dError(f"{image}: plane files differ in size")
        vox = {k: v for k, v in vox.items() if k in "yx"}   # a plane file's z size is its thickness, not the step
        vsrc = {k: v for k, v in vsrc.items() if k in vox}
        arr = np.stack(planes, 0)
        return {"stem": image, "path": by[(zs[0], order[0])], "paths": [by[(z, c)] for z in zs for c in order],
                "arr": arr, "planar": False, "axes": "ZYXC", "axes_source": "file names (one file per plane)",
                "voxel": vox, "voxel_source": vsrc, "channel_names": list(chans) if chans else names,
                "significant_bits": sig, "z_gaps": gaps}

    def _load_checks(self):
        sts = list(self.stacks.values())
        noxy = [s.name for s in sts if "x" not in s.voxel]
        if noxy:
            self._add(Finding("ihc3d.no_voxel_size", "warn",
                              f"{len(noxy)} stack(s) have no pixel size ({noxy[:6]}): volumes in um^3, surface "
                              "areas and densities per mm^3 cannot be computed. Give voxel_size_um=[z, y, x] to "
                              "ihc3d_load from the sheet or the microscope.", noxy, {}))
        noz = [s.name for s in sts if "z" not in s.voxel and "x" in s.voxel]
        if noz:
            self._add(Finding("ihc3d.z_step_missing", "warn",
                              f"{len(noz)} stack(s) have an xy pixel size but no z step ({noz[:6]}); without it "
                              "volumes, 3-D distances and densities are unknown. Give voxel_size_um=[z, y, x].",
                              noz, {}))
        aniso = {s.name: round(s.anisotropy(), 2) for s in sts if s.anisotropy() and s.anisotropy() > ANISO_WARN}
        if aniso:
            self._add(Finding("ihc3d.anisotropic", "warn",
                              f"the z step is more than {ANISO_WARN:g}x the xy pixel in {len(aniso)} stack(s) "
                              f"({dict(list(aniso.items())[:4])}): 3-D shape measures (surface area, sphericity) "
                              "are unreliable at this sampling; counts and volumes are less affected.", list(aniso),
                              {"anisotropy": aniso}))
        few = {s.name: s.shape[0] for s in sts if s.shape[0] < MIN_PLANES}
        if few:
            self._add(Finding("ihc3d.few_planes", "warn",
                              f"{len(few)} stack(s) have fewer than {MIN_PLANES} z planes ({few}): most objects "
                              "are cut by the top or bottom of the stack, so 3-D counts and volumes are biased.",
                              list(few), {"planes": few}))
        by = {}
        for s in sts:
            by.setdefault(s.sha, []).append(s.name)
        dups = [v for v in by.values() if len(v) > 1]
        if dups:
            self._add(Finding("ihc3d.duplicate_stack", "warn",
                              f"identical pixel data in {dups}: the same stack saved twice counts as two "
                              "replicates. Keep one.", [n for d in dups for n in d], {"groups": dups}))
        gaps = {}
        for s in sts:
            vs = [s.voxel.get(a) for a in "zx"]
            gaps[s.name] = vs
        for a, i in (("z", 0), ("xy", 1)):
            vals = {n: v[i] for n, v in gaps.items() if v[i]}
            if len(vals) >= 2 and max(vals.values()) / min(vals.values()) > 1.1:
                self._add(Finding(f"ihc3d.voxel_size_differs_{a}", "warn",
                                  f"the {a} voxel size differs between stacks ({vals}): a different objective or "
                                  "z step. Volumes are in um^3 and comparable, but segmentation and detection "
                                  "differ with sampling.", list(vals), {"voxel_um": vals}))

    def describe(self):
        rows = []
        for st in self.stacks.values():
            sp = st.spacing()
            rows.append({"stack": st.name, "sample": st.sample, "files": len(st.paths),
                         "file": st.path.name, "shape_zyx": list(st.shape), "planes": st.shape[0],
                         "channels": st.channels, "dtype": st.dtype, "bit_depth": st.bit_depth,
                         "bit_depth_source": st.bit_depth_source or None,
                         "axes": st.axes, "axes_source": st.axes_source,
                         "voxel_size_um_zyx": [_r(st.voxel.get(a), 4) for a in "zyx"],
                         "voxel_source": {a: st.voxel_source.get(a) for a in "zyx" if a in st.voxel},
                         "anisotropy": _r(st.anisotropy(), 2),
                         "imaged_volume_mm3": _r(st.imaged_volume_mm3(), 6) if sp else None})
        return {"n_stacks": len(rows), "stacks": rows,
                "note": "voxel sizes are (z, y, x) in um; anisotropy = z step / xy pixel"}

    # ----------------------------------------------------------------- qc
    def qc(self, images=None):
        names = self._names(images)
        out = []
        for n in names:
            out.append(self._qc_one(self.stacks[n]))
        self._record("qc", images=images)
        return {"stacks": out}

    def _qc_one(self, st):
        P = f"{self._P(st)}/qc"
        Z = st.shape[0]
        dz = st.voxel.get("z")
        zpos = np.arange(Z) * (dz or 1.0)
        ref = _nuclear_channel(st)
        rows, chres = [], {}
        for ch in st.channels:
            v = st.vol(ch)
            raw = st.raw(ch)
            t = _otsu(_subsample(v))
            fg = v > t
            nfg = fg.reshape(Z, -1).sum(1)
            frac = nfg / float(np.prod(st.shape[1:]))
            p90 = np.array([float(np.quantile(v[z][fg[z]], 0.9)) if nfg[z] >= 20 else np.nan for z in range(Z)])
            sat = (raw >= st.vmax).reshape(Z, -1)
            sat_pct = 100.0 * sat.mean(1)
            sat_fg = np.array([100.0 * (sat[z] & fg[z].ravel()).sum() / nfg[z] if nfg[z] else 0.0 for z in range(Z)])
            mean = v.reshape(Z, -1).mean(1)
            # focus: variance of the Laplacian of the lightly smoothed plane (x1e4, as in 2-D), and an edge
            # sharpness that does not grow with the amount of signal in the plane: the mean squared Laplacian in a
            # band around the signal edges / (signal - background)^2
            focus, focus_norm = np.zeros(Z), np.full(Z, np.nan)
            for z in range(Z):
                lap = ndi.laplace(ndi.gaussian_filter(v[z], 1.0))
                focus[z] = float(lap.var())
                if nfg[z] < 50 or nfg[z] > fg[z].size - 50:
                    continue
                band = ndi.binary_dilation(fg[z], iterations=2) & ~ndi.binary_erosion(fg[z], iterations=2)
                contrast = float(v[z][fg[z]].mean() - v[z][~fg[z]].mean())
                if band.sum() >= 50 and contrast > 0:
                    focus_norm[z] = float((lap[band] ** 2).mean()) / contrast ** 2
            # empty planes at the ends
            mx = frac.max() if frac.max() > 0 else 1.0
            empty = frac < EMPTY_REL * mx
            lead = int(np.argmax(~empty)) if (~empty).any() else Z
            trail = int(np.argmax(~empty[::-1])) if (~empty).any() else 0
            # depth attenuation: the bright (90th percentile) signal of each plane against z, fitted exponential
            use = (frac >= 0.25 * mx) & np.isfinite(p90) & (p90 > 0)
            att = {"loss_pct": None, "decay_length_um": None, "r2": None, "direction": None, "planes_fitted": int(use.sum())}
            if use.sum() >= 4:
                zz, yy = zpos[use], np.log(p90[use])
                b, a = np.polyfit(zz, yy, 1)
                pred = a + b * zz
                ss = ((yy - yy.mean()) ** 2).sum()
                r2 = 1 - ((yy - pred) ** 2).sum() / ss if ss > 0 else 0.0
                lo_z, hi_z = zpos[lead], zpos[Z - 1 - trail]
                ratio = float(np.exp(b * (hi_z - lo_z)))
                loss = 100.0 * (1 - min(ratio, 1 / ratio))
                att = {"loss_pct": _r(loss, 1), "decay_length_um": _r(-1 / b, 1) if b < 0 and dz else None,
                       "r2": _r(r2, 2), "planes_fitted": int(use.sum()),
                       "direction": "dimmer toward the last plane" if b < 0 else "dimmer toward the first plane",
                       "per": "um" if dz else "plane"}
                self.store.number(f"{P}/{ch}/depth_loss_pct", loss, "%",
                                  f"{ch} signal lost across the depth of {st.name} (exponential fit)",
                                  {"tool": "ihc3d_qc", "r2": r2, "direction": att["direction"]})
            inner = use & np.isfinite(focus_norm)       # planes through the bulk of the objects, not their caps
            med_f = float(np.nanmedian(focus_norm[inner])) if inner.sum() >= 6 else float("nan")
            blur = [int(z) for z in np.where(inner & (focus_norm < FOCUS_REL * med_f))[0]] if np.isfinite(med_f) else []
            satp = [int(z) for z in np.where(sat_fg > SAT_PLANE_PCT)[0]]
            chres[ch] = {"threshold": _r(t, 4), "depth_attenuation": att, "saturated_planes": satp,
                         "out_of_focus_planes": blur, "empty_planes_start": lead, "empty_planes_end": trail,
                         "signal_p90_by_plane": [_r(x, 4) for x in p90]}
            self.store.number(f"{P}/{ch}/saturated_planes", len(satp), "", f"{ch} planes of {st.name} with >"
                              f"{SAT_PLANE_PCT:g}% signal voxels saturated", {"tool": "ihc3d_qc"})
            for z in range(Z):
                rows.append({"stack": st.name, "channel": ch, "z": z, "z_um": zpos[z] if dz else None,
                             "mean": mean[z], "signal_fraction": frac[z], "signal_p90": p90[z],
                             "focus": 1e4 * focus[z], "focus_normalized": focus_norm[z],
                             "saturated_pct": sat_pct[z], "saturated_signal_pct": sat_fg[z]})
        df = pd.DataFrame(rows)
        self.store.table(f"{P}/planes", df, f"per-plane QC of {st.name}", {"tool": "ihc3d_qc"})
        r0 = chres[ref]
        res = {"stack": st.name, "planes": Z, "reference_channel": ref,
               "empty_planes": {"start": r0["empty_planes_start"], "end": r0["empty_planes_end"]},
               "channels": {ch: {k: v for k, v in r.items() if k != "signal_p90_by_plane"} for ch, r in chres.items()},
               "ids": {"planes": f"{P}/planes", "depth_loss": f"{P}/<channel>/depth_loss_pct"}}
        self.store.number(f"{P}/empty_planes", r0["empty_planes_start"] + r0["empty_planes_end"], "",
                          f"empty planes at the ends of {st.name}", {"tool": "ihc3d_qc"})
        # findings
        # a marker's bright signal also changes with which objects a plane cuts, so a loss counts only when the
        # exponential fit explains most of the plane-to-plane variation (r^2 >= 0.5)
        att = {ch: r["depth_attenuation"]["loss_pct"] for ch, r in chres.items()
               if r["depth_attenuation"]["loss_pct"] is not None and r["depth_attenuation"]["loss_pct"] > ATTEN_WARN_PCT
               and (r["depth_attenuation"]["r2"] or 0) >= 0.5}
        if att:
            self._add(Finding("ihc3d.depth_attenuation", "warn",
                              f"{st.name}: signal falls with depth ({', '.join(f'{c} {v:.0f}%' for c, v in att.items())}"
                              " lost from one end of the stack to the other). Thresholds catch fewer and smaller "
                              "objects in the dim planes, so counts, volumes and positive calls are biased with depth. "
                              "Report it, compare objects at the same depth, or correct the attenuation.", [st.name],
                              {"loss_pct": att}))
        else:
            self._drop("ihc3d.depth_attenuation", [st.name])
        satc = {ch: r["saturated_planes"] for ch, r in chres.items() if r["saturated_planes"]}
        if satc:
            self._add(Finding("ihc3d.saturated_planes", "warn",
                              f"{st.name}: planes with more than {SAT_PLANE_PCT:g}% of their signal at the camera "
                              f"maximum ({ {c: v[:8] for c, v in satc.items()} }); intensities there are clipped, "
                              "so integrated intensities and positive calls are underestimated.", [st.name],
                              {"planes": satc}))
        else:
            self._drop("ihc3d.saturated_planes", [st.name])
        if r0["out_of_focus_planes"]:
            self._add(Finding("ihc3d.out_of_focus_planes", "warn",
                              f"{st.name}: {len(r0['out_of_focus_planes'])} plane(s) of the {ref} channel are much "
                              f"less sharp than the rest of the stack (planes {r0['out_of_focus_planes'][:10]}); "
                              "objects there are segmented poorly. Check for drift or a bad z range.", [st.name],
                              {"planes": r0["out_of_focus_planes"]}))
        else:
            self._drop("ihc3d.out_of_focus_planes", [st.name])
        if r0["empty_planes_start"] + r0["empty_planes_end"]:
            self._add(Finding("ihc3d.empty_end_planes", "info",
                              f"{st.name}: {r0['empty_planes_start']} empty plane(s) at the start and "
                              f"{r0['empty_planes_end']} at the end of the stack (no {ref} signal); they add imaged "
                              "volume without tissue, which lowers densities per mm^3.", [st.name],
                              {"start": r0["empty_planes_start"], "end": r0["empty_planes_end"]}))
        self.qc_results[st.name] = {"channels": chres, "reference": ref}
        if self.figures:
            self._depth_figure(st, chres, zpos, bool(dz))
        return res

    # ------------------------------------------------------------ project
    def project(self, method="max", channels=None, z_range=None, images=None, out_dir=None):
        method = str(method or "max").lower()
        if method not in PROJ_METHODS:
            raise Ihc3dError(f"method is one of {PROJ_METHODS}")
        names = self._names(images)
        channels = _maybe_json(channels)
        if isinstance(channels, str):
            channels = [c.strip() for c in channels.split(",") if c.strip()]
        z_range = _maybe_json(z_range)
        if isinstance(z_range, str):
            z_range = [int(x) for x in re.split(r"[,:\-\s]+", z_range.strip()) if x]
        out_dir = Path(out_dir) if out_dir else self.store.run_dir / "projections"
        out_dir.mkdir(parents=True, exist_ok=True)
        import tifffile
        made = []
        for n in names:
            st = self.stacks[n]
            chs = [self._channel(st, c) for c in channels] if channels else list(st.channels)
            Z = st.shape[0]
            z0, z1 = 0, Z - 1
            if z_range:
                if len(z_range) != 2:
                    raise Ihc3dError("z_range is [first, last] plane (0-based, inclusive)")
                z0, z1 = int(z_range[0]), int(z_range[1])
                if not 0 <= z0 <= z1 < Z:
                    raise Ihc3dError(f"{n}: z_range {z_range} is outside planes 0-{Z - 1}")
            idx = [st.channels.index(c) for c in chs]
            a = st.arr[z0:z1 + 1][..., idx]                  # z, y, x, c
            if method == "max":
                p = a.max(0)
            elif method == "mean":
                p = a.mean(0)
                p = np.round(p).astype(a.dtype) if np.issubdtype(a.dtype, np.integer) else p.astype(np.float32)
            elif method == "sum":
                p = a.astype(np.float32).sum(0)
            else:   # extended depth of field: per pixel, the plane where the summed channels are sharpest
                s = sum(a[..., i].astype(np.float32) / st.vmax for i in range(a.shape[-1]))
                sharp = np.stack([ndi.gaussian_filter(ndi.laplace(ndi.gaussian_filter(s[z], 1.0)) ** 2, 2.0)
                                  for z in range(s.shape[0])], 0)
                best = sharp.argmax(0)
                p = np.take_along_axis(a, best[None, ..., None].repeat(a.shape[-1], -1), 0)[0]
            pname = clean_id_part(f"{st.name}_{method}")
            path = out_dir / f"{pname}.ome.tif"
            md = {"axes": "CYX", "Channel": {"Name": list(chs)}}
            if "x" in st.voxel:
                md.update(PhysicalSizeX=st.voxel["x"], PhysicalSizeY=st.voxel["y"], PhysicalSizeXUnit="µm",
                          PhysicalSizeYUnit="µm")
            if st.bit_depth and method != "sum":
                md["SignificantBits"] = st.bit_depth
            tifffile.imwrite(path, np.moveaxis(p, -1, 0), ome=True, metadata=md, photometric="minisblack")
            rec = {"image": pname, "stack": st.name, "sample": st.sample, "path": path, "method": method,
                   "channels": list(chs), "z_range": [z0, z1], "pixel_size_um": st.voxel.get("x"),
                   "bit_depth": st.bit_depth if method != "sum" else None}
            self.projections[pname] = rec
            made.append(rec)
            self.store.text(f"{self._P(st)}/projection/{method}/file", str(path.relative_to(self.store.run_dir))
                            if self.store.run_dir in path.parents else str(path),
                            f"{method} projection of {st.name}", {"tool": "ihc3d_project", "z_range": [z0, z1]})
        self._record("project", method=method, channels=channels, z_range=z_range, images=images)
        return {"method": method, "projections": [{k: (str(v) if isinstance(v, Path) else v) for k, v in r.items()}
                                                  for r in made], "note": UNDERCOUNT_NOTE}

    # ------------------------------------------------------------ segment
    def segment(self, channel=None, nucleus_diameter_um=None, nucleus_diameter_px=None, threshold="auto",
                min_volume_um3=None, max_volume_um3=None, images=None):
        names = self._names(images)
        threshold = _maybe_json(threshold)
        plan = {}
        for n in names:
            st = self.stacks[n]
            ch = self._channel(st, channel)
            sp = st.spacing()
            units = "um"
            if sp is None:
                if not nucleus_diameter_px:
                    raise Ihc3dError(f"{n} has no complete voxel size {[st.voxel.get(a) for a in 'zyx']}: give "
                                     "voxel_size_um=[z, y, x] to ihc3d_load, or nucleus_diameter_px to segment in "
                                     "voxels (treated as cubic; no volumes in um^3 or densities)")
                sp, units = (1.0, 1.0, 1.0), "voxels"
            if nucleus_diameter_px:
                d = float(nucleus_diameter_px) * sp[2]
                d_src = "given in px"
            elif nucleus_diameter_um:
                d, d_src = float(nucleus_diameter_um), "given in um"
            else:
                d, d_src = self._estimate_diameter(st, ch, sp), "estimated from the stack"
            sig = [max(0.5, (d / 12) / s) for s in sp]
            p = ndi.gaussian_filter(st.vol(ch), sig)
            plan[n] = {"ch": ch, "sp": sp, "units": units, "d": d, "d_src": d_src, "p": p}
        pooled = None
        if any(str(_spec_for(threshold, self.stacks[n])).lower() == "auto_batch" for n in names):
            pooled = _half_max(np.concatenate([_subsample(plan[n]["p"], 1_000_000 // max(1, len(names)))
                                           for n in names]))
        out = []
        for n in names:
            st, pl = self.stacks[n], plan[n]
            spec = _spec_for(threshold, st)
            mode = str(spec).lower() if isinstance(spec, str) else None
            if mode in ("auto", "otsu"):
                th, how = _half_max(_subsample(pl["p"])), "half-maximum (Otsu-split medians) per stack"
            elif mode == "auto_batch":
                th, how = pooled, "half-maximum (Otsu-split medians) over all stacks"
            else:
                try:
                    th, how = float(spec), "given"
                except (TypeError, ValueError):
                    raise Ihc3dError("threshold is 'auto', 'auto_batch', a number (0-1 of the camera range) or "
                                     "{stack or sample: one of these, '*': the rest}") from None
            labels, info = self._seg_one(st, pl, th, min_volume_um3, max_volume_um3, refine=how != "given")
            out.append(self._seg_summary(st, labels, pl, th, how, info))
        self._seg_cross_checks()
        self._record("segment", channel=channel, nucleus_diameter_um=nucleus_diameter_um,
                     nucleus_diameter_px=nucleus_diameter_px, threshold=threshold, min_volume_um3=min_volume_um3,
                     max_volume_um3=max_volume_um3, images=images)
        return {"stacks": out}

    def segment_marked(self, marks, **kw):
        """3-D segmentation from the scientist's + / − marks: a pixel classifier (assays/marks.py), then this module's
        object stage (_seg_one: threshold, distance transform, h-maxima seeds, watershed). Recorded as an op, so
        replay() gives the same labels."""
        from .marks import segment_marked_3d
        return segment_marked_3d(self, marks, **kw)

    def _estimate_diameter(self, st, ch, sp):
        v = ndi.gaussian_filter(st.vol(ch), [max(0.5, 0.5 / s) for s in sp])
        t = _otsu(_subsample(v))
        lab, k = ndi.label(v > t)
        if k >= 5:
            vols = np.bincount(lab.ravel())[1:] * float(np.prod(sp))
            vols = np.sort(vols[vols >= 8 * float(np.prod(sp))])
            if len(vols) >= 5:
                single = vols[: max(3, int(0.66 * len(vols)))]
                return float((6 * np.median(single) / np.pi) ** (1 / 3))
        raise Ihc3dError(f"{st.name}: cannot estimate the nucleus size; give nucleus_diameter_um")

    def _seg_one(self, st, pl, th, min_volume_um3, max_volume_um3, refine=True):
        from skimage.morphology import h_maxima
        from skimage.segmentation import watershed
        sp, d, p = pl["sp"], pl["d"], pl["p"]
        vox = float(np.prod(sp))
        exp_vol = np.pi / 6 * d ** 3
        min_v = float(min_volume_um3) if min_volume_um3 else MIN_VOL_FRAC * exp_vol
        min_vox = max(4, int(np.ceil(min_v / vox)))
        fg = p > th
        fg = ndi.binary_fill_holes(fg)
        cc, k = ndi.label(fg)
        if k:
            sizes = np.bincount(cc.ravel())
            fg &= (sizes >= min_vox)[cc]
            cc[~fg] = 0
        # seeds: h-maxima of the distance transform in um, with z stretched by the nuclei's flatness. Flat nuclei
        # (hiPSC, epithelia: half as tall as wide) have a distance transform capped by their half-height, so
        # side-by-side neighbours share one flat ridge and merge; in the z-scaled metric they are round again.
        aspect = _shape_aspect(cc, fg, sp, d) if k else 1.0
        dsp = (sp[0] * aspect, sp[1], sp[2])
        dist = ndi.distance_transform_edt(fg, sampling=dsp).astype(np.float32)
        dist = ndi.gaussian_filter(dist, [max(0.3, 0.05 * d / s) for s in dsp]) * fg
        h = max(H_FRAC * d, 0.5 * max(dsp))
        peaks = h_maxima(dist, h)
        markers, nm = ndi.label(peaks, structure=np.ones((3, 3, 3)))
        missing = np.setdiff1d(np.unique(cc[fg]), np.unique(cc[markers > 0]))
        if len(missing):
            pos = ndi.maximum_position(dist, cc, missing)
            for j, c in enumerate(pos):
                markers[c] = nm + 1 + j
        labels = watershed(-dist, markers, mask=fg).astype(np.int32)
        if refine and labels.max():
            labels = _refine_local(p, labels, th, sp, d, ndi.gaussian_filter(st.vol(pl["ch"]), [max(0.4, 0.15 / s) for s in sp]))
        sizes = np.bincount(labels.ravel())
        drop = sizes < min_vox
        dropped_large = 0
        if max_volume_um3:
            big = sizes > float(max_volume_um3) / vox
            big[0] = False
            dropped_large = int(big[1:].sum())
            drop |= big
        drop[0] = True
        dropped_small = int(drop[1:].sum()) - dropped_large
        keep = ~drop
        newid = np.zeros(len(sizes), np.int32)
        newid[keep] = np.arange(1, keep.sum() + 1)
        labels = newid[labels]
        return labels, {"min_volume": min_v, "dropped_small": dropped_small, "dropped_large": dropped_large,
                        "h": h, "fg_fraction": float(fg.mean()), "z_scale": round(float(aspect), 3)}

    def _seg_summary(self, st, labels, pl, th, how, info):
        from skimage.measure import regionprops_table
        P = f"{self._P(st)}/objects"
        sp, units = pl["sp"], pl["units"]
        vox = float(np.prod(sp))
        Z, Y, X = st.shape
        props = pd.DataFrame(regionprops_table(labels, properties=("label", "area", "centroid", "bbox")))
        props = props.rename(columns={"area": "voxels", "centroid-0": "z", "centroid-1": "y", "centroid-2": "x"})
        n = len(props)
        vol_col = "volume_um3" if units == "um" else "volume_voxels"
        if n:
            props[vol_col] = props["voxels"] * (vox if units == "um" else 1.0)
            if units == "um":
                for a, s in zip("zyx", sp):
                    props[f"{a}_um"] = props[a] * s
            props["touches_top_bottom"] = (props["bbox-0"] == 0) | (props["bbox-3"] == Z)
            props["touches_xy_border"] = (props["bbox-1"] == 0) | (props["bbox-2"] == 0) | \
                (props["bbox-4"] == Y) | (props["bbox-5"] == X)
            props["exclusion_face"] = (props["bbox-0"] == 0) | (props["bbox-1"] == 0) | (props["bbox-2"] == 0)
            props["eq_diameter"] = (6 * props[vol_col] / np.pi) ** (1 / 3)
        else:
            for c in (vol_col, "touches_top_bottom", "touches_xy_border", "exclusion_face", "eq_diameter"):
                props[c] = []
        props = props.drop(columns=[c for c in props.columns if c.startswith("bbox-")])
        cut = int(props["touches_top_bottom"].sum()) if n else 0
        border = int(props["touches_xy_border"].sum()) if n else 0
        complete = props[~props["touches_top_bottom"]] if n else props
        vols = complete[vol_col].to_numpy() if n else np.array([])
        imaged = st.imaged_volume_mm3() if units == "um" else None
        frame_n = int((~props["exclusion_face"]).sum()) if n else 0
        prov = {"tool": "ihc3d_segment", "channel": pl["ch"], "threshold": th, "diameter_um": pl["d"]}
        self.store.number(f"{P}/count", n, "", f"objects segmented in {st.name} (all, cut ones included)", prov)
        self.store.number(f"{P}/count_complete", n - cut, "", f"objects in {st.name} not cut by the top/bottom planes",
                          prov)
        self.store.number(f"{P}/cut_top_bottom", cut, "", f"objects in {st.name} touching the first or last plane",
                          prov)
        self.store.number(f"{P}/touch_xy_border", border, "", f"objects in {st.name} touching the xy border", prov)
        self.store.number(f"{P}/threshold", th, "", f"segmentation threshold on {pl['ch']} (0-1) in {st.name}", prov)
        med_vol = float(np.median(vols)) if len(vols) else float("nan")
        mean_vol = float(np.mean(vols)) if len(vols) else float("nan")
        if units == "um":
            self.store.number(f"{P}/volume_um3_median", med_vol, "um3",
                              f"median volume of complete objects in {st.name}", prov)
            self.store.number(f"{P}/volume_um3_mean", mean_vol, "um3",
                              f"mean volume of complete objects in {st.name} (objects cut by the first/last plane "
                              "left out)", prov)
        if imaged:
            self.store.number(f"{P}/density_per_mm3", n / imaged, "per mm3",
                              f"objects per mm^3 of the imaged volume of {st.name}", prov)
            self.store.number(f"{P}/density_counting_frame_per_mm3", frame_n / imaged, "per mm3",
                              f"objects per mm^3 of {st.name}, counting frame (objects on the z=0, y=0, x=0 faces "
                              "left out)", prov)
        self.store.table(P, props, f"3-D objects of {st.name}", prov)
        ldir = self.store.run_dir / "labels3d"
        ldir.mkdir(exist_ok=True)
        lpath = ldir / f"{st.name}.npz"
        np.savez_compressed(lpath, labels=labels, spacing_um=np.array(sp))
        self.store.text(f"{P}/labels_file", str(lpath.relative_to(self.store.run_dir)),
                        f"3-D label volume of {st.name} (npz: labels, spacing_um)", prov)
        self.seg[st.name] = {"labels": labels, "objects": props, "channel": pl["ch"], "threshold": th,
                             "diameter_um": pl["d"], "spacing": sp, "units": units, "how": how}
        q = np.quantile(vols, [0.1, 0.5, 0.9]) if len(vols) else [np.nan] * 3
        r = {"stack": st.name, "sample": st.sample, "channel": pl["ch"], "threshold": _r(th, 4),
             "threshold_how": how, "expected_diameter_um" if units == "um" else "expected_diameter_vox": _r(pl["d"], 2),
             "diameter_source": pl["d_src"], "count": n, "count_complete": n - cut, "cut_by_top_bottom": cut,
             "touching_xy_border": border,
             f"volume_{'um3' if units == 'um' else 'voxels'}_p10_p50_p90_complete": [_r(x, 1) for x in q],
             "dropped_small": info["dropped_small"], "dropped_large": info["dropped_large"],
             "seed_z_scale": info.get("z_scale", 1.0),
             "pct_of_volume_in_objects": _r(100 * float((labels > 0).mean()), 2),
             "ids": {"count": f"{P}/count", "count_complete": f"{P}/count_complete", "objects": P}}
        if imaged:
            r["imaged_volume_mm3"] = _r(imaged, 6)
            r["density_per_mm3"] = _r(n / imaged, 0)
            r["density_counting_frame_per_mm3"] = _r(frame_n / imaged, 0)
            r["ids"]["density"] = f"{P}/density_per_mm3"
        else:
            r["density_note"] = "no voxel size: densities not computed"
        if units == "um":
            r["ids"]["volume_median"] = f"{P}/volume_um3_median"
            r["ids"]["volume_mean"] = f"{P}/volume_um3_mean"
            r["volume_um3_mean_complete"] = _r(mean_vol, 1)
        # findings
        if n and cut:
            frac = cut / n
            self._add(Finding("ihc3d.objects_cut_by_stack", "warn" if frac >= CUT_WARN_FRAC else "info",
                              f"{st.name}: {cut} of {n} objects ({100 * frac:.0f}%) touch the first or last plane, "
                              "so they are cut by the stack: their volumes are too small and they are left out of the "
                              "volume quantiles; counts are given with and without them (count_complete).",
                              [st.name], {"cut": cut, "count": n}))
        else:
            self._drop("ihc3d.objects_cut_by_stack", [st.name])
        if n and border:
            self._add(Finding("ihc3d.objects_touch_xy_border", "info",
                              f"{st.name}: {border} of {n} objects touch the xy border of the field and are only "
                              "partly imaged; use the counting-frame density (density_counting_frame_per_mm3) to "
                              "compare densities.", [st.name], {"touching": border, "count": n}))
        else:
            self._drop("ihc3d.objects_touch_xy_border", [st.name])
        problems = []
        if n < 3 and info["fg_fraction"] > 0.01:
            problems.append(f"only {n} objects found")
        if float((labels > 0).mean()) > 0.6:
            problems.append(f"objects fill {100 * float((labels > 0).mean()):.0f}% of the stack (threshold too low?)")
        if len(vols) >= 3 and pl["d_src"] != "estimated from the stack":
            med_d = float((6 * np.median(vols) / np.pi) ** (1 / 3))
            if not 0.55 <= med_d / pl["d"] <= 1.7:
                problems.append(f"median equivalent diameter {med_d:.2f} is {med_d / pl['d']:.2f}x the stated "
                                f"{pl['d']:.2f}")
        if problems:
            self._add(Finding("ihc3d.segmentation_failed", "warn",
                              f"{st.name}: 3-D segmentation looks wrong: {'; '.join(problems)}. Check the channel, "
                              "the threshold and the nucleus diameter.", [st.name], {"count": n}))
        else:
            self._drop("ihc3d.segmentation_failed", [st.name])
        if self.figures:
            self._ortho_figure(st, pl["ch"], labels, None, f"{self._P(st)}/fig/objects", f"{n} objects ({cut} cut)")
        return r

    def _seg_cross_checks(self):
        meds = {}
        for n, s in self.seg.items():
            if s["units"] != "um" or not len(s["objects"]):
                continue
            o = s["objects"][~s["objects"]["touches_top_bottom"]]
            if len(o) >= 3:
                meds[n] = float(np.median(o["eq_diameter"]))
        if len(meds) < 2:
            return
        med = float(np.median(list(meds.values())))
        odd = [n for n, v in meds.items() if max(v / med, med / v) > 1.5]
        if odd:
            self._add(Finding("ihc3d.nucleus_size_differs", "warn",
                              f"median object diameter differs from the batch median ({med:.2g} um) in "
                              f"{ {n: round(meds[n], 2) for n in odd} }: a mis-stated voxel size, a different "
                              "objective, or a segmentation that merged/split objects.", odd,
                              {"median_diameter_um": {n: round(v, 3) for n, v in meds.items()}}))

    def _need_seg(self, names):
        missing = [n for n in names if n not in self.seg]
        if missing:
            raise Ihc3dError(f"segment first (ihc3d_segment); not segmented: {missing}")

    # ------------------------------------------------------------ measure
    def measure(self, channels=None, background="percentile", images=None):
        from skimage.measure import marching_cubes, mesh_surface_area
        names = self._names(images)
        self._need_seg(names)
        background = str(background or "percentile").lower()
        if background not in ("percentile", "none"):
            raise Ihc3dError("background is 'percentile' (median outside the objects) or 'none'")
        channels = _maybe_json(channels)
        if isinstance(channels, str):
            channels = [c.strip() for c in channels.split(",") if c.strip()]
        out = []
        for n in names:
            st, sg = self.stacks[n], self.seg[n]
            labels, obj = sg["labels"], sg["objects"]
            sp, um = sg["spacing"], sg["units"] == "um"
            chs = [self._channel(st, c) for c in channels] if channels else list(st.channels)
            idx = obj["label"].to_numpy()
            rows = {"label": idx}
            vox = float(np.prod(sp))
            nvox = obj["voxels"].to_numpy().astype(float)
            V = nvox * vox
            A = np.full(len(idx), np.nan)
            Vm = np.full(len(idx), np.nan)          # volume enclosed by the same mesh (for sphericity)
            ext = np.full((len(idx), 3), np.nan)
            sl = ndi.find_objects(labels)
            for j, lab in enumerate(idx):
                s = sl[lab - 1]
                if s is None:
                    continue
                pad = tuple(slice(max(0, x.start - 2), x.stop + 2) for x in s)
                m = (labels[pad] == lab).astype(np.float32)
                m = np.pad(m, 2)
                ext[j] = [(x.stop - x.start) * spx for x, spx in zip(s, sp)]
                ms = ndi.gaussian_filter(m, [0.5 * max(sp) / x for x in sp])
                try:
                    verts, faces, _, _ = marching_cubes(ms, 0.5, spacing=sp)
                    A[j] = mesh_surface_area(verts, faces)
                    t = verts[faces]
                    Vm[j] = abs(float(np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum())) / 6.0
                except (ValueError, RuntimeError):
                    pass
            u = "um" if um else "vox"
            rows[f"volume_{u}3"] = V
            rows[f"surface_area_{u}2"] = A
            with np.errstate(divide="ignore", invalid="ignore"):
                # volume and area of the same smoothed mesh: a voxel count against a smoothed area would push
                # sphericity above 1
                rows["sphericity"] = np.pi ** (1 / 3) * (6 * Vm) ** (2 / 3) / A
            rows[f"eq_diameter_{u}"] = (6 * V / np.pi) ** (1 / 3)
            for i, a in enumerate("zyx"):
                rows[f"centroid_{a}_{u}"] = obj[a].to_numpy() * sp[i]
            for i, a in enumerate("zyx"):
                rows[f"extent_{a}_{u}"] = ext[:, i]
            rows["cut_top_bottom"] = obj["touches_top_bottom"].to_numpy()
            rows["touches_xy_border"] = obj["touches_xy_border"].to_numpy()
            bgs = {}
            if len(idx):
                bgmask = ~ndi.binary_dilation(labels > 0, structure=np.ones((1, 3, 3)), iterations=2)
            for ch in chs:
                v = st.vol(ch)
                bg = float(np.median(_subsample(v[bgmask]))) if (background == "percentile" and len(idx)
                                                                 and bgmask.any()) else 0.0
                bgs[ch] = bg
                mean = np.asarray(ndi.mean(v, labels, idx), float) if len(idx) else np.array([])
                integ = mean * nvox
                rows[f"{ch}_mean"] = mean
                rows[f"{ch}_integrated"] = integ
                rows[f"{ch}_ctcf"] = integ - nvox * bg
                sat = (st.raw(ch) >= st.vmax)
                rows[f"{ch}_saturated_pct"] = 100 * np.asarray(ndi.mean(sat, labels, idx), float) if len(idx) \
                    else np.array([])
            df = pd.DataFrame(rows)
            self.meas[n] = df
            P = f"{self._P(st)}/measure"
            prov = {"tool": "ihc3d_measure", "background": background, "channels": chs}
            self.store.table(P, df, f"per-object 3-D measurements of {st.name}", prov)
            comp = df[~df["cut_top_bottom"]]
            r = {"stack": st.name, "objects": len(df), "complete_objects": len(comp), "background": {
                 c: _r(b, 5) for c, b in bgs.items()}, "medians_complete_objects": {}, "ids": {"table": P}}
            keys = [f"volume_{u}3", f"surface_area_{u}2", "sphericity", f"eq_diameter_{u}"] + \
                [f"{c}_{k}" for c in chs for k in ("mean", "integrated", "ctcf")]
            for k in keys:
                vals = comp[k].to_numpy(float)
                vals = vals[np.isfinite(vals)]
                if not len(vals):
                    continue
                med = float(np.median(vals))
                r["medians_complete_objects"][k] = _r(med, 4)
                unit = {"volume_um3": "um3", "surface_area_um2": "um2", "eq_diameter_um": "um"}.get(k, "")
                self.store.number(f"{P}/{k}_median", med, unit, f"median {k} of complete objects in {st.name}", prov)
            if len(comp):
                r["quantiles_complete_objects"] = {k: _quant(comp[k]) for k in keys[:4]}
            r["saturated_objects"] = {c: int((df[f"{c}_saturated_pct"] > 1).sum()) for c in chs}
            out.append(r)
        self.meas_params = {"channels": channels, "background": background}
        self._record("measure", channels=channels, background=background, images=images)
        return {"stacks": out, "note": "medians over objects not cut by the top/bottom planes; intensities in 0-1 of "
                                       "the camera range, integrated = mean x voxels, ctcf = integrated - voxels x "
                                       "background"}

    # ----------------------------------------------------------- positive
    def positive(self, marker_channel, threshold="auto_batch", measure="mean", name=None, images=None):
        names = self._names(images)
        self._need_seg(names)
        measure = str(measure or "mean").lower()
        if measure not in ("mean", "max", "median"):
            raise Ihc3dError("measure is 'mean', 'max' or 'median'")
        threshold = _maybe_json(threshold)
        first = self.stacks[names[0]]
        ch0 = self._channel(first, marker_channel)
        pop = clean_id_part(name or f"{ch0}_pos").lower()
        vals = {}
        for n in names:
            st = self.stacks[n]
            ch = self._channel(st, marker_channel)
            idx = self.seg[n]["objects"]["label"].to_numpy()
            fn = {"mean": ndi.mean, "max": ndi.maximum, "median": ndi.median}[measure]
            vals[n] = (np.asarray(fn(st.vol(ch), self.seg[n]["labels"], idx), float) if len(idx) else np.array([]), ch)
        from skimage.filters import threshold_isodata

        def iso(v):
            v = np.asarray(v, float)
            v = v[np.isfinite(v)]
            if len(v) < 2 or np.ptp(v) == 0:
                return float("nan")
            return float(threshold_isodata(v))
        pooled = None
        if any(str(_spec_for(threshold, self.stacks[n])).lower() == "auto_batch" for n in names):
            allv = np.concatenate([v for v, _ in vals.values()]) if vals else np.array([])
            pooled = iso(allv)
        rec = self.pos.setdefault(pop, {"params": {}, "stacks": {}})
        rec["params"] = {"marker_channel": marker_channel, "threshold": threshold, "measure": measure}
        out = []
        for n in names:
            st = self.stacks[n]
            v, ch = vals[n]
            spec = _spec_for(threshold, st)
            mode = str(spec).lower() if isinstance(spec, str) else None
            if mode in ("auto", "otsu", "isodata"):
                t, how = iso(v), "isodata per stack"
            elif mode == "auto_batch":
                t, how = pooled, "isodata over all stacks"
            else:
                try:
                    t, how = float(spec), "given"
                except (TypeError, ValueError):
                    raise Ihc3dError("threshold is 'auto_batch' (default), 'auto', a number (0-1 of the camera "
                                     "range) or {stack or sample: one of these, '*': the rest}") from None
            rec["stacks"][n] = self._pos_one(st, pop, ch, v, t, how, measure)
            out.append(rec["stacks"][n])
        self._record("positive", marker_channel=marker_channel, threshold=threshold, measure=measure, name=name,
                     images=images)
        return {"population": pop, "stacks": out}

    def _pos_one(self, st, pop, ch, v, t, how, measure):
        P = f"{self._P(st)}/{pop}"
        sg = self.seg[st.name]
        n = len(v)
        posmask = v > t if np.isfinite(t) else np.zeros(n, bool)
        k = int(posmask.sum())
        pct = 100.0 * k / n if n else float("nan")
        cutm = sg["objects"]["touches_top_bottom"].to_numpy() if n else np.zeros(0, bool)
        kc, nc = int((posmask & ~cutm).sum()), int((~cutm).sum())
        prov = {"tool": "ihc3d_positive", "channel": ch, "threshold": t, "measure": measure}
        self.store.number(f"{P}/count", k, "", f"{pop} objects in {st.name}", prov)
        self.store.number(f"{P}/pct_of_objects", pct, "%", f"{pop} as % of 3-D objects in {st.name}", prov)
        self.store.number(f"{P}/threshold", t, "", f"{pop} threshold on {ch} (0-1) in {st.name}", prov)
        r = {"stack": st.name, "sample": st.sample, "channel": ch, "threshold": _r(t, 4), "threshold_how": how,
             "objects": n, "positive": k, "pct_positive": _r(pct, 2),
             "pct_positive_complete_objects": _r(100.0 * kc / nc, 2) if nc else None,
             "marker_per_object": _quant(v, 4), **_split_quality(v, t),
             "ids": {"count": f"{P}/count", "pct": f"{P}/pct_of_objects"}}
        imaged = st.imaged_volume_mm3() if sg["units"] == "um" else None
        if imaged:
            self.store.number(f"{P}/density_per_mm3", k / imaged, "per mm3", f"{pop} objects per mm^3 of {st.name}",
                              prov)
            r["density_per_mm3"] = _r(k / imaged, 0)
            r["ids"]["density"] = f"{P}/density_per_mm3"
        else:
            r["density_per_mm3"] = None
            r["density_note"] = "no voxel size: density not computed"
        obj = sg["objects"][["label"]].copy()
        obj[f"{ch}_{measure}"] = v
        obj["positive"] = posmask
        obj["cut_top_bottom"] = cutm
        self.store.table(f"{P}/objects", obj, f"per-object {ch} and {pop} call in {st.name}", prov)
        if r.get("ashman_d") is not None and r["ashman_d"] < 2 and 2 <= k <= n - 2:
            self._add(Finding("ihc3d.weak_positive_split", "info",
                              f"{st.name}: {pop} positives and negatives are not cleanly separated (Ashman's D "
                              f"{r['ashman_d']}); % positive depends on the threshold.", [st.name],
                              {"population": pop, "ashman_d": r["ashman_d"]}))
        if self.figures:
            pos_labels = sg["objects"]["label"].to_numpy()[posmask]
            self._ortho_figure(st, ch, sg["labels"], pos_labels, f"{self._P(st)}/fig/{pop}",
                               f"{pop}: {k}/{n} ({pct:.1f}%)")
        return r

    # -------------------------------------------------------------- spots
    def count_spots(self, channel, spot_diameter_um, threshold="auto", within="image", images=None):
        from skimage.feature import peak_local_max
        names = self._names(images)
        within = str(within or "image").lower()
        if within not in ("image", "objects"):
            raise Ihc3dError("within is 'image' or 'objects'")
        if within == "objects":
            self._need_seg(names)
        if not spot_diameter_um or float(spot_diameter_um) <= 0:
            raise Ihc3dError("give spot_diameter_um (the lateral spot size, e.g. 0.5 for diffraction-limited spots)")
        d = float(spot_diameter_um)
        threshold = _maybe_json(threshold)
        key = None
        out = []
        for n in names:
            st = self.stacks[n]
            ch = self._channel(st, channel)
            key = key or ch
            sp = st.spacing()
            if sp is None:
                raise Ihc3dError(f"{n} has no complete voxel size; spot detection needs [z, y, x] in um")
            s_lat = d / 2.355                       # the spot diameter is its FWHM
            s_ax = max(AXIAL_RATIO * s_lat, 0.5 * sp[0])
            sig = [max(0.5, s_ax / sp[0]), max(0.5, s_lat / sp[1]), max(0.5, s_lat / sp[2])]
            v = st.vol(ch)
            resp = np.zeros(v.shape, np.float32)
            for i in range(3):
                order = [0, 0, 0]
                order[i] = 2
                resp -= (sig[i] ** 2) * ndi.gaussian_filter(v, sig, order=order).astype(np.float32)
            spec = _spec_for(threshold, st)
            mode = str(spec).lower() if isinstance(spec, str) else None
            sub = _subsample(resp)
            med, sd = float(np.median(sub)), float(_robust_sd(sub))
            fp = _ellipsoid_footprint([max(1.0, 1.5 * x) for x in sig])
            split = None
            if spec is None or mode == "auto":
                # noise is higher where the channel is brighter (shot noise inside stained nuclei), so a global
                # noise SD lets noise maxima through there. The candidate maxima above a low floor are split in two
                # on a log scale (Otsu); when the split is clean (Ashman's D >= 2) the spots are the upper class.
                floor = med + 3 * sd
                cand = peak_local_max(resp, footprint=fp, threshold_abs=floor, exclude_border=False)
                t, how = med + SPOT_K * sd, f"median + {SPOT_K:g} robust SD of the filter response"
                if len(cand) >= 10:
                    lr = np.log10(np.maximum(resp[tuple(cand.T)], 1e-9))
                    t2 = _otsu(lr)
                    split = _split_quality(lr, t2)
                    if (split.get("ashman_d") or 0) >= 2 and 10 ** t2 > t:
                        t, how = float(10 ** t2), (f"Otsu split of the candidate maxima (log response, Ashman's D "
                                                   f"{split['ashman_d']})")
            else:
                try:
                    t, how = float(spec), "given"
                except (TypeError, ValueError):
                    raise Ihc3dError("threshold is 'auto' or a number (filter response, about half the spot's "
                                     "peak height above background, 0-1 camera units)") from None
            pk = peak_local_max(resp, footprint=fp, threshold_abs=t, exclude_border=False)
            pk = pk[np.argsort(-resp[tuple(pk.T)])] if len(pk) else pk
            df = pd.DataFrame({"z": pk[:, 0] if len(pk) else [], "y": pk[:, 1] if len(pk) else [],
                               "x": pk[:, 2] if len(pk) else []}).astype(int)
            for i, a in enumerate("zyx"):
                df[f"{a}_um"] = df[a] * sp[i]
            df["response"] = resp[tuple(pk.T)] if len(pk) else []
            df["intensity"] = v[tuple(pk.T)] if len(pk) else []
            P = f"{self._P(st)}/spots/{ch}"
            prov = {"tool": "ihc3d_count_spots", "channel": ch, "spot_diameter_um": d, "threshold": t,
                    "sigma_um": [s_ax, s_lat, s_lat]}
            r = {"stack": st.name, "sample": st.sample, "channel": ch, "threshold": _r(t, 5), "threshold_how": how,
                 "noise_sd": _r(sd, 6), "spots": len(df), "response_quantiles": _quant(df["response"], 4),
                 "log_sigma_um_zyx": [_r(s_ax, 3), _r(s_lat, 3), _r(s_lat, 3)], "ids": {"count": f"{P}/count"}}
            self.store.number(f"{P}/count", len(df), "", f"{ch} spots in {st.name}", prov)
            imaged = st.imaged_volume_mm3()
            if imaged:
                self.store.number(f"{P}/density_per_mm3", len(df) / imaged, "per mm3", f"{ch} spots per mm^3 of "
                                  f"{st.name}", prov)
            per_obj = None
            if within == "objects":
                sg = self.seg[n]
                lab = sg["labels"]
                df["object"] = lab[tuple(pk.T)] if len(pk) else []
                idx = sg["objects"]["label"].to_numpy()
                counts = np.bincount(df["object"].to_numpy(int), minlength=int(lab.max()) + 1) if len(df) else \
                    np.zeros(int(lab.max()) + 1, int)
                per = counts[idx] if len(idx) else np.array([], int)
                cutm = sg["objects"]["touches_top_bottom"].to_numpy() if len(idx) else np.zeros(0, bool)
                per_obj = pd.DataFrame({"label": idx, "spots": per, "cut_top_bottom": cutm})
                pc = per[~cutm] if len(per) else per
                outside = int((df["object"] == 0).sum()) if len(df) else 0
                hist = {str(i): int((pc == i).sum()) for i in range(0, 10)}
                hist[">=10"] = int((pc >= 10).sum())
                mean = float(pc.mean()) if len(pc) else float("nan")
                medv = float(np.median(pc)) if len(pc) else float("nan")
                pct1 = 100.0 * float((pc >= 1).mean()) if len(pc) else float("nan")
                self.store.number(f"{P}/per_object_mean", mean, "", f"{ch} spots per object (mean, complete objects) "
                                  f"in {st.name}", prov)
                self.store.number(f"{P}/per_object_median", medv, "", f"{ch} spots per object (median) in {st.name}",
                                  prov)
                self.store.number(f"{P}/pct_objects_with_spots", pct1, "%", f"% of objects with >= 1 {ch} spot in "
                                  f"{st.name}", prov)
                self.store.number(f"{P}/outside_objects", outside, "", f"{ch} spots outside every object in "
                                  f"{st.name}", prov)
                self.store.table(f"{P}/per_object", per_obj, f"{ch} spots per object in {st.name}", prov)
                r.update({"objects": int(len(pc)), "spots_per_object_mean": _r(mean, 3),
                          "spots_per_object_median": _r(medv, 2), "pct_objects_with_spots": _r(pct1, 1),
                          "spots_outside_objects": outside, "spots_per_object_distribution": hist,
                          "note": "per-object values over objects not cut by the top/bottom planes"})
                r["ids"].update({"per_object_mean": f"{P}/per_object_mean", "pct_with": f"{P}/pct_objects_with_spots"})
            self.store.table(P, df, f"{ch} spots in {st.name}", prov)
            rec = self.spots.setdefault(ch, {"params": {}, "stacks": {}})
            rec["params"] = {"spot_diameter_um": d, "threshold": threshold, "within": within}
            rec["stacks"][n] = {**r, "table": df, "per_object": per_obj}
            out.append(r)
        self._record("count_spots", channel=channel, spot_diameter_um=spot_diameter_um, threshold=threshold,
                     within=within, images=images)
        return {"channel": key, "stacks": out}

    # ---------------------------------------------------------- summarize
    def is_excluded(self, n, excluded):
        st = self.stacks[n]
        excluded = excluded or {}
        return next((excluded[k] for k in (n, st.sample, st.path.name, _stem(st.path)) if k in excluded), None)

    def stack_table(self, excluded=None):
        rows = []
        for n, st in self.stacks.items():
            row = {"stack": n, "sample": st.sample, "file": st.path.name, "planes": st.shape[0],
                   "voxel_z_um": st.voxel.get("z"), "voxel_xy_um": st.voxel.get("x"),
                   "imaged_volume_mm3": st.imaged_volume_mm3()}
            if n in self.qc_results:
                losses = [r["depth_attenuation"]["loss_pct"] for r in self.qc_results[n]["channels"].values()
                          if r["depth_attenuation"]["loss_pct"] is not None]
                row["depth_loss_pct_max"] = max(losses) if losses else None
            if n in self.seg:
                o = self.seg[n]["objects"]
                cut = int(o["touches_top_bottom"].sum()) if len(o) else 0
                row["objects_count"] = len(o)
                row["objects_count_complete"] = len(o) - cut
                row["objects_cut_top_bottom"] = cut
                if row["imaged_volume_mm3"] and self.seg[n]["units"] == "um":
                    row["objects_density_per_mm3"] = len(o) / row["imaged_volume_mm3"]
                    row["objects_density_counting_frame_per_mm3"] = \
                        int((~o["exclusion_face"]).sum()) / row["imaged_volume_mm3"] if len(o) else 0.0
                    comp = o[~o["touches_top_bottom"]] if len(o) else o
                    row["volume_um3_mean"] = float(np.mean(comp["volume_um3"])) if len(comp) else None
                    row["volume_um3_median"] = float(np.median(comp["volume_um3"])) if len(comp) else None
            if n in self.meas:
                m = self.meas[n]
                comp = m[~m["cut_top_bottom"]]
                for k in ("sphericity", "surface_area_um2"):
                    if k in comp and len(comp):
                        row[f"{k}_median"] = float(np.nanmedian(comp[k])) if comp[k].notna().any() else None
            for pop, rec in self.pos.items():
                r = rec["stacks"].get(n)
                if r:
                    row[f"{pop}_count"] = r["positive"]
                    row[f"{pop}_pct_of_objects"] = r["pct_positive"]
                    row[f"{pop}_density_per_mm3"] = r["density_per_mm3"]
                    row[f"{pop}_threshold"] = r["threshold"]
            for ch, rec in self.spots.items():
                r = rec["stacks"].get(n)
                if r:
                    row[f"{ch}_spots_count"] = r["spots"]
                    if "spots_per_object_mean" in r:
                        row[f"{ch}_spots_per_object_mean"] = r["spots_per_object_mean"]
                        row[f"{ch}_spots_per_object_median"] = r["spots_per_object_median"]
                        row[f"{ch}_pct_objects_with_spots"] = r["pct_objects_with_spots"]
            why = self.is_excluded(n, excluded)
            row["excluded"] = why or ""
            rows.append(row)
        return pd.DataFrame(rows)

    METRIC_ENDS = ("_count", "_count_complete", "_cut_top_bottom", "_density_per_mm3", "_counting_frame_per_mm3",
                   "_pct_of_objects", "volume_um3_median", "volume_um3_mean", "sphericity_median",
                   "surface_area_um2_median",
                   "_spots_per_object_mean", "_spots_per_object_median", "_pct_objects_with_spots", "depth_loss_pct_max")

    def summarize(self, group_by="sample", excluded=None, conditions=None):
        self._need()
        df = self.stack_table(excluded)
        inc = df[df.excluded == ""]
        metrics = [c for c in df.columns if c.endswith(self.METRIC_ENDS)]
        rows = []
        for s, g in inc.groupby("sample", sort=False):
            row = {"sample": s, "n_stacks": len(g), "stacks": ";".join(g["stack"])}
            base = f"ihc3d/sample/{clean_id_part(s)}"
            self.store.number(f"{base}/n_stacks", len(g), "", f"z-stacks of {s} used", {"tool": "ihc3d_summarize"})
            for m in metrics:
                v = pd.to_numeric(g[m], errors="coerce").dropna()
                if not len(v):
                    continue
                row[m] = float(v.mean())
                row[m + "_sd"] = float(v.std(ddof=1)) if len(v) > 1 else None
                self.store.number(f"{base}/{m}", v.mean(), _unit_of(m), f"{m} of {s}, mean over {len(v)} stack(s)",
                                  {"tool": "ihc3d_summarize", "stacks": list(g["stack"])})
            for pop in self.pos:
                if f"{pop}_count" in g and "objects_count" in g:
                    num = pd.to_numeric(g[f"{pop}_count"], errors="coerce").sum()
                    den = pd.to_numeric(g["objects_count"], errors="coerce").sum()
                    if den:
                        row[f"{pop}_pct_of_objects_pooled"] = 100.0 * num / den
                        self.store.number(f"{base}/{pop}_pct_of_objects_pooled", 100.0 * num / den, "%",
                                          f"{pop} % of all objects pooled over the stacks of {s}",
                                          {"tool": "ihc3d_summarize"})
            rows.append(row)
        sdf = pd.DataFrame(rows) if rows else pd.DataFrame(columns=["sample", "n_stacks", "stacks"])
        self.store.table("ihc3d/samples", sdf, "per-sample 3-D image summary")
        self.store.table("ihc3d/stacks", df, "per-stack 3-D image results")
        res = {"group_by": "sample", "samples": _jsonable(sdf), "excluded_stacks": list(df["stack"][df.excluded != ""]),
               "id_pattern": "ihc3d/sample/<sample>/<metric>, e.g. ihc3d/sample/<s>/objects_count"}
        gdf = None
        if group_by and group_by != "sample":
            conditions = conditions or {}
            sdf["group"] = [conditions.get(s, {}).get(group_by) for s in sdf["sample"]]
            if sdf["group"].isna().all():
                raise Ihc3dError(f"no sample has a {group_by!r} condition; known fields: "
                                 f"{sorted({k for c in conditions.values() for k in c})}")
            grow = []
            for gv, gg in sdf.dropna(subset=["group"]).groupby("group", sort=False):
                row = {group_by: gv, "n_samples": len(gg), "samples": ";".join(gg["sample"])}
                gbase = f"ihc3d/group/{clean_id_part(group_by)}/{clean_id_part(gv)}"
                self.store.number(f"{gbase}/n_samples", len(gg), "", f"samples in {group_by}={gv}",
                                  {"tool": "ihc3d_summarize"})
                for m in metrics:
                    v = pd.to_numeric(gg[m], errors="coerce").dropna() if m in gg else pd.Series(dtype=float)
                    if len(v):
                        row[m] = float(v.mean())
                        row[m + "_sd"] = float(v.std(ddof=1)) if len(v) > 1 else None
                        self.store.number(f"{gbase}/{m}", v.mean(), _unit_of(m),
                                          f"{m} in {group_by}={gv}, mean over {len(v)} sample(s)",
                                          {"tool": "ihc3d_summarize"})
                grow.append(row)
            gdf = pd.DataFrame(grow)
            self.store.table(f"ihc3d/groups/{clean_id_part(group_by)}", gdf, f"3-D image summary by {group_by}")
            res["groups"] = _jsonable(gdf)
            res["group_by"] = group_by
        self.summary = {"samples": sdf, "groups": gdf, "group_by": group_by}
        self._record("summarize", group_by=group_by, excluded=dict(excluded or {}),
                     conditions=conditions if group_by != "sample" else None)
        return res

    def objects_table(self):
        frames = []
        for n, sg in self.seg.items():
            d = sg["objects"].copy()
            if n in self.meas:
                m = self.meas[n]
                d = d.merge(m.drop(columns=[c for c in m.columns if c in d.columns and c != "label"]), on="label",
                            how="left")
            for pop, rec in self.pos.items():
                if n in rec["stacks"]:
                    a = self.store.get(f"{self._P(self.stacks[n])}/{pop}/objects")
                    if a is not None:
                        calls = pd.read_csv(self.store.run_dir / a.path)
                        d[f"{pop}"] = d["label"].map(dict(zip(calls["label"], calls["positive"])))
            for ch, rec in self.spots.items():
                po = rec["stacks"].get(n, {}).get("per_object")
                if po is not None:
                    d[f"{ch}_spots"] = d["label"].map(dict(zip(po["label"], po["spots"])))
            d.insert(0, "sample", self.stacks[n].sample)
            d.insert(0, "stack", n)
            frames.append(d)
        if not frames:
            raise Ihc3dError("no objects yet; run ihc3d_segment")
        return pd.concat(frames, ignore_index=True)

    def spots_table(self):
        frames = []
        for ch, rec in self.spots.items():
            for n, r in rec["stacks"].items():
                d = r["table"].copy()
                d.insert(0, "channel", ch)
                d.insert(0, "sample", self.stacks[n].sample)
                d.insert(0, "stack", n)
                frames.append(d)
        if not frames:
            raise Ihc3dError("no spots yet; run ihc3d_count_spots")
        return pd.concat(frames, ignore_index=True)

    # ------------------------------------------------------------ figures
    def _ortho_figure(self, st, ch, labels, pos_labels, fid, title):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from skimage.segmentation import find_boundaries
        v = st.vol(ch)
        hi = max(float(np.quantile(v, 0.995)), 1e-6)
        Z, Y, X = st.shape
        if labels is not None and labels.max():
            zc = int(np.argmax((labels > 0).reshape(Z, -1).sum(1)))
            ys, xs = np.nonzero((labels > 0).any(0))
            yc, xc = int(np.median(ys)), int(np.median(xs))
        else:
            zc, yc, xc = Z // 2, Y // 2, X // 2
        views = [("xy", v[zc], None if labels is None else labels[zc]),
                 ("xz", v[:, yc, :], None if labels is None else labels[:, yc, :]),
                 ("yz", v[:, :, xc], None if labels is None else labels[:, :, xc])]
        an = st.anisotropy() or 1.0
        fig, axs = plt.subplots(1, 3, figsize=(10, 3.6), gridspec_kw={"width_ratios": [1, 1, 1]})
        for ax, (nm, im, lab) in zip(axs, views):
            rgb = np.repeat(np.clip(im / hi, 0, 1)[..., None], 3, -1)
            if lab is not None:
                b = find_boundaries(lab, mode="inner")
                rgb[b] = (0.0, 0.85, 1.0)
                if pos_labels is not None and len(pos_labels):
                    rgb[b & np.isin(lab, pos_labels)] = (1.0, 0.1, 0.1)
            ax.imshow(rgb, aspect=1.0 if nm == "xy" else an, interpolation="nearest")
            where = {"xy": f"z={zc}", "xz": f"y={yc}", "yz": f"x={xc}"}[nm]
            ax.set_title(f"{nm} ({where})", fontsize=8)
            ax.axis("off")
        fig.suptitle(f"{st.name} [{ch}]: {title}", fontsize=9)
        self.store.figure(fid, fig, f"{st.name}: orthogonal views, {title}", {"tool": "ihc3d"})
        plt.close(fig)

    def _depth_figure(self, st, chres, zpos, physical):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(4.8, 3.4))
        for ch, r in chres.items():
            y = np.array([np.nan if x is None else x for x in r["signal_p90_by_plane"]], float)
            if np.isfinite(y).any():
                y = y / np.nanmax(y)
                att = r["depth_attenuation"]
                lab = f"{ch}" + (f" (-{att['loss_pct']:.0f}%)" if att.get("loss_pct") is not None else "")
                ax.plot(zpos, y, marker="o", ms=2.5, lw=1, label=lab)
        ax.set_xlabel("depth (um)" if physical else "plane")
        ax.set_ylabel("bright signal (90th pct), / max")
        ax.set_ylim(0, 1.05)
        ax.legend(fontsize=7)
        ax.set_title(f"{st.name}: signal vs depth", fontsize=9)
        self.store.figure(f"{self._P(st)}/fig/depth", fig, f"{st.name}: depth attenuation", {"tool": "ihc3d_qc"})
        plt.close(fig)

    # ------------------------------------------------------------- verify
    def verify(self, ws=None) -> list[Finding]:
        out = list(self.findings)
        excluded = getattr(ws, "excluded", {}) if ws is not None else {}
        inc = [n for n in self.stacks if not self.is_excluded(n, excluded)]
        groups = [("objects", {n: s["threshold"] for n, s in self.seg.items()})]
        groups += [(pop, {n: r["threshold"] for n, r in rec["stacks"].items()}) for pop, rec in self.pos.items()]
        for what, th in groups:
            th = {n: t for n, t in th.items() if n in inc and t is not None and np.isfinite(t) and t > 0}
            if len(th) >= 2:
                lo, hi = min(th.values()), max(th.values())
                if hi / lo > 2.0:
                    med = float(np.median(list(th.values())))
                    odd = [n for n, t in th.items() if max(t / med, med / t) > 1.5] or list(th)
                    out.append(Finding("ihc3d.threshold_inconsistent", "warn",
                                       f"{what}: per-stack thresholds range {lo:.3g}-{hi:.3g} ({hi / lo:.1f}x), so "
                                       "stacks are not classified by the same rule. Use threshold='auto_batch' or "
                                       "one number, or explain why the stacks differ.", odd,
                                       {"what": what, "thresholds": {n: round(t, 5) for n, t in th.items()}}))
        att = [n for f in self.findings if f.code == "ihc3d.depth_attenuation" for n in f.samples]
        used = [n for n in att if n in inc and n in self.seg]
        if used:
            out.append(Finding("ihc3d.attenuated_stacks_in_results", "warn",
                               f"{len(used)} stack(s) with strong depth attenuation are in the 3-D results "
                               f"({used}); state the bias (fewer/smaller objects and fewer positives deep in the "
                               "stack) or exclude them.", used, {}))
        for n in inc:
            st = self.stacks[n]
            if st.spacing() is None and self.store.get(f"{self._P(st)}/objects/density_per_mm3") is not None:
                out.append(Finding("ihc3d.density_without_voxel_size", "block",
                                   f"{n}: a density was stored without a voxel size.", [n], {}))
        per = {}
        for n in inc:
            per.setdefault(self.stacks[n].sample, []).append(n)
        single = sorted(s for s, ims in per.items() if len(ims) == 1)
        if single and len(per) > 1 and (self.seg or self.pos):
            out.append(Finding("ihc3d.single_stack_sample", "info",
                               f"{len(single)} sample(s) rest on a single z-stack ({single}); field-to-field "
                               "variation is unknown for them.", single, {}))
        return out

    def recipe(self):
        return {"version": 1, "ops": self.ops}

    def projection_paths(self):
        return [r["path"] for r in self.projections.values()]


# ------------------------------------------------------------------ helpers
def _shape_aspect(cc, fg, sp, d):
    """How flat the objects are: the expected xy diameter d over their median height (um), from the foreground
    components that do not touch the first or last plane (cut ones look flatter) and are at least half a nucleus
    across in xy; 1 for round objects, at most ASPECT_MAX. Merged neighbours keep the height of one nucleus,
    so the estimate holds in dense colonies too."""
    Z = fg.shape[0]
    heights = []
    for sl in ndi.find_objects(cc):
        if sl is None:
            continue
        z0, z1 = sl[0].start, sl[0].stop
        wy, wx = (sl[1].stop - sl[1].start) * sp[1], (sl[2].stop - sl[2].start) * sp[2]
        if z0 == 0 or z1 == Z or min(wy, wx) < 0.5 * d:
            continue
        heights.append((z1 - z0) * sp[0])
    if len(heights) < 3:
        return 1.0
    a = d / float(np.median(heights))
    return float(np.clip(a, 1.0, ASPECT_MAX)) if a >= ASPECT_MIN else 1.0


def _refine_local(p, labels, th, sp, d, fine=None):
    """Local half-maximum boundaries. A global threshold makes dim objects (weaker staining, or deeper in an
    attenuated stack) too small and bright ones too large. Each object is first grown into the voxels above a
    quarter-maximum level (watershed on intensity from the seeds of the global segmentation), then cut at halfway
    between its own bright level (90th percentile inside) and the background in a shell around it (within
    0.25 x the nucleus diameter, outside every object). Holes are filled and the largest piece kept."""
    from skimage.segmentation import watershed
    near = ndi.binary_dilation(labels > 0, iterations=2)
    bg = float(np.median(_subsample(p[~near]))) if (~near).any() else 0.0
    t_low = bg + 0.5 * (th - bg)
    lab2 = watershed(-p, labels, mask=(p > t_low) | (labels > 0))
    out = np.zeros_like(labels)
    reach = [int(np.ceil(0.25 * d / s)) + 1 for s in sp]
    for k, s in enumerate(ndi.find_objects(lab2), start=1):
        if s is None:
            continue
        pad = tuple(slice(max(0, x.start - r), min(n, x.stop + r)) for x, r, n in zip(s, reach, p.shape))
        sub_l, sub_p = lab2[pad], (p if fine is None else fine)[pad]
        m = sub_l == k
        if m.sum() < 4:
            continue
        plateau = float(np.quantile(sub_p[m], 0.9))
        shell = (ndi.distance_transform_edt(~m, sampling=sp) <= 0.25 * d) & (sub_l == 0)
        lb = float(np.median(sub_p[shell])) if shell.sum() >= 20 else bg
        if plateau <= lb:
            continue
        keep = m & (sub_p > 0.5 * (plateau + lb))
        keep = ndi.binary_fill_holes(keep) & m
        cc, nc = ndi.label(keep)
        if nc > 1:
            sizes = np.bincount(cc.ravel())
            sizes[0] = 0
            keep = cc == sizes.argmax()
        out[pad][keep] = k
    return out


def _unit_of(m):
    if m.endswith("_per_mm3"):
        return "per mm3"
    if m.endswith(("_pct_of_objects", "_pct_objects_with_spots", "_pct_max")):
        return "%"
    if m.endswith(("volume_um3_median", "volume_um3_mean")):
        return "um3"
    if m.endswith("surface_area_um2_median"):
        return "um2"
    return ""


def _jsonable(df):
    if df is None:
        return []
    return json.loads(df.to_json(orient="records"))


def methods_text(rec):
    """A methods paragraph for the recorded 3-D steps."""
    ops = rec.get("ops", []) if isinstance(rec, dict) else rec
    s = []
    load = next((o for o in ops if o["op"] == "load"), None)
    if load:
        v = load.get("voxel_size_um")
        vt = ""
        try:
            pv = _parse_voxel(v)
            if pv:
                vt = " (voxel size " + " x ".join(f"{pv[a]:g}" for a in "zyx" if a in pv) + " µm, z, y, x)"
        except Ihc3dError:
            pass
        s.append(f"Z-stacks ({len(load.get('files') or [])} file(s)){vt} were analyzed in 3-D with physical voxel "
                 "spacing throughout.")
    if any(o["op"] == "qc" for o in ops):
        s.append("Each plane was checked for focus (variance of the Laplacian), saturation and signal, and depth "
                 "attenuation was estimated by an exponential fit of the bright signal against depth.")
    seg = next((o for o in reversed(ops) if o["op"] == "segment"), None)
    if seg:
        th = seg.get("threshold", "auto")
        tt = {"auto": "an Otsu threshold per stack", "auto_batch": "one Otsu threshold for all stacks"}.get(
            str(th).lower(), f"a threshold of {th}")
        d = seg.get("nucleus_diameter_um")
        s.append(f"Nuclei were segmented in 3-D on the {seg.get('channel') or 'nuclear'} channel after anisotropic "
                 f"Gaussian smoothing, with {tt}, a 3-D Euclidean distance transform in µm, h-maxima seeds and a 3-D "
                 "watershed" + (f" (expected diameter {d:g} µm)" if d else "") + "; objects touching the first or last "
                 "plane were counted separately and left out of volume statistics.")
    segm = next((o for o in reversed(ops) if o["op"] == "segment_marked"), None)
    if segm:
        from .marks import marks_methods_text
        s.append(marks_methods_text(segm, "voxel", "3-D distance transform, h-maxima seeds and a 3-D watershed"))
    if any(o["op"] == "measure" for o in ops):
        s.append("Object volume was the voxel count times the voxel volume; surface area came from a marching-cubes "
                 "mesh with the voxel spacing, sphericity as π^(1/3)(6V)^(2/3)/A, and background-corrected "
                 "integrated intensity as integrated intensity minus voxels × the median intensity outside objects.")
    for o in ops:
        if o["op"] == "positive":
            th = o.get("threshold", "auto_batch")
            tt = {"auto_batch": "an isodata threshold set once over all stacks",
                  "auto": "an isodata threshold per stack"}.get(str(th).lower(), f"a threshold of {th}")
            s.append(f"An object was called {o.get('name') or 'positive'} when its {o.get('measure', 'mean')} "
                     f"{o.get('marker_channel')} intensity exceeded {tt}.")
        if o["op"] == "count_spots":
            s.append(f"Spots in {o.get('channel')} were detected with a scale-normalized 3-D Laplacian of Gaussian "
                     f"(lateral spot diameter {o.get('spot_diameter_um')} µm, anisotropic sigma) and local maxima "
                     "above a noise-based threshold" + (", and assigned to the 3-D object containing them."
                                                         if o.get("within") == "objects" else "."))
    if any(o["op"] == "project" for o in ops):
        ms = sorted({o.get("method", "max") for o in ops if o["op"] == "project"})
        s.append(f"Intensity projections ({', '.join(ms)}) were made for 2-D analysis; counts on projections "
                 "undercount objects that overlap in z.")
    summ = next((o for o in reversed(ops) if o["op"] == "summarize"), None)
    if summ:
        s.append(f"Values were summarized per {summ.get('group_by') or 'sample'}, pooling its stacks.")
    return " ".join(s)


def replay(recipe, data, store: ArtifactStore) -> Ihc3dSession:
    """Re-run a recorded 3-D analysis on the stack files, without the model. data: a folder or a list of paths."""
    if isinstance(recipe, (str, Path)):
        recipe = json.loads(Path(recipe).read_text())
    if "ops" not in recipe and "assays" in recipe:
        recipe = recipe["assays"]["ihc3d"]
    paths = find_stacks(data) if isinstance(data, (str, Path)) else [Path(p) for p in data]
    sess = Ihc3dSession(store)
    for op in recipe["ops"]:
        kw = {k: v for k, v in op.items() if k != "op"}
        if op["op"] == "load":
            want = set(kw.pop("files", []) or [])
            use = [p for p in paths if p.name in want] if want else paths
            sess = Ihc3dSession(store)
            sess.load(use or paths, **kw)
            continue
        getattr(sess, op["op"])(**kw)
    return sess


# ======================================================================================================================
# Time series (calcium imaging movies; assays/calcium.py). read_stack above still refuses time series (T > 1) and its
# z-stack behaviour is unchanged: this block is a separate path that reads the same OME / ImageJ axis metadata, plus
# ScanImage files and plain multi-page TIFFs whose pages are frames, without loading the whole movie (memory-mapped
# when the file is uncompressed and contiguous, otherwise page by page in chunks).
# ======================================================================================================================
TIME_UNITS = {"s": 1.0, "sec": 1.0, "second": 1.0, "seconds": 1.0, "ms": 1e-3, "msec": 1e-3, "millisecond": 1e-3,
              "milliseconds": 1e-3, "µs": 1e-6, "us": 1e-6, "min": 60.0, "minute": 60.0, "minutes": 60.0,
              "h": 3600.0, "hr": 3600.0, "hour": 3600.0}


def _time_unit(u, default=1.0):
    u = str(u or "").strip().lower().replace("\\u00b5", "µ").replace("μ", "µ")
    return TIME_UNITS.get(u, default) if u else default


def _ome_frame_interval(xml):
    """Seconds per frame from OME metadata: Pixels TimeIncrement, else the median step of the Planes' DeltaT over
    TheT (first channel and plane). None when neither is stored."""
    m = re.search(r"<(?:\w+:)?Pixels\b[^>]*>", xml or "")
    if m:
        tag = m.group(0)
        v = re.search(r'\bTimeIncrement="([\d.eE+-]+)"', tag)
        if v and float(v.group(1)) > 0:
            u = re.search(r'\bTimeIncrementUnit="([^"]+)"', tag)
            return float(v.group(1)) * _time_unit(u.group(1) if u else "s")
    ts = {}
    for pm in re.finditer(r"<(?:\w+:)?Plane\b[^>]*>", xml or ""):
        p = pm.group(0)
        t, dt = re.search(r'\bTheT="(\d+)"', p), re.search(r'\bDeltaT="([\d.eE+-]+)"', p)
        c, z = re.search(r'\bTheC="(\d+)"', p), re.search(r'\bTheZ="(\d+)"', p)
        if t and dt and (not c or c.group(1) == "0") and (not z or z.group(1) == "0"):
            u = re.search(r'\bDeltaTUnit="([^"]+)"', p)
            ts[int(t.group(1))] = float(dt.group(1)) * _time_unit(u.group(1) if u else "s")
    if len(ts) >= 3:
        k = sorted(ts)
        d = np.diff([ts[i] for i in k]) / np.maximum(np.diff(k), 1)
        d = d[d > 0]
        if len(d):
            return float(np.median(d))
    return None


def _scanimage_info(tif):
    """{frame_rate_hz, channels, slices, source} from ScanImage metadata: the SI2016+ header (FrameData), or the
    'SI.' / 'scanimage.SI.' key = value text in the Software tag or the image description (ScanImage 5), or the
    per-frame frameTimestamps_sec."""
    out = {"frame_rate_hz": None, "channels": 1, "slices": 1, "source": None}
    try:
        fd = (tif.scanimage_metadata or {}).get("FrameData") or {}
    except Exception:  # noqa: BLE001 - a header tifffile cannot parse: fall back to the text tags
        fd = {}
    text = ""
    for page in tif.pages[:2]:
        text += "\n" + str(getattr(page, "software", "") or "") + "\n" + str(getattr(page, "description", "") or "")

    def key(k):
        for name in (f"SI.{k}", f"scanimage.SI.{k}"):
            if name in fd:
                return fd[name]
            m = re.search(re.escape(name) + r"\s*=\s*([^\n\r]+)", text)
            if m:
                return m.group(1).strip()
        return None
    rate = key("hRoiManager.scanFrameRate")
    try:
        rate = float(str(rate).strip("[]' ")) if rate is not None else None
    except ValueError:
        rate = None
    if rate and rate > 0:
        out.update(frame_rate_hz=rate, source="ScanImage metadata (scanFrameRate)")
    save = key("hChannels.channelSave")
    if save is not None:
        out["channels"] = max(1, len(save) if isinstance(save, (list, tuple)) else len(re.findall(r"\d+", str(save))))
    sl = key("hStackManager.numSlices")
    try:
        out["slices"] = max(1, int(float(str(sl).strip("[]' ")))) if sl is not None else 1
    except ValueError:
        out["slices"] = 1
    if not out["frame_rate_hz"]:
        ts = []
        for page in tif.pages[: 16 * out["channels"]: out["channels"]]:
            m = re.search(r"frameTimestamps_sec\s*=\s*([\d.eE+-]+)", str(getattr(page, "description", "") or ""))
            if m:
                ts.append(float(m.group(1)))
        d = [x for x in (np.diff(ts) if len(ts) >= 3 else []) if x > 0]
        if d:
            out.update(frame_rate_hz=1.0 / float(np.median(d)), source="ScanImage frame timestamps")
    return out


class TimeSeriesError(ValueError):
    pass


class TimeSeriesTiff:
    """One TIFF movie, opened without reading its pixels. Attributes: n_frames, n_channels, height, width, dtype,
    axes, axes_source, frame_rate_hz / frame_rate_source (None when the file does not store it), pixel_um /
    pixel_source, channel_names, significant_bits, memmapped, assumed (a note when the axes were assumed).
    read(t0, t1) -> ndarray (t1 - t0, Y, X, C) in the file's dtype. Use as a context manager (or close()).

    pages_are: None reads the axes from the metadata (a plain multi-page TIFF with no axes is taken as frames, and
    `assumed` says so); 'frames' also takes z planes or unnamed pages as frames (an ImageJ stack saved with its
    frames as slices). Refused: z-stacks (a z axis and no time axis), volumetric movies (z and t), files whose
    pages cannot be frames."""

    def __init__(self, path, pages_are=None):
        import tifffile
        self.path = Path(path)
        self._tif = tifffile.TiffFile(self.path)
        try:
            self._setup(pages_are)
        except Exception:
            self._tif.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def close(self):
        if self._tif is not None:
            self._tif.close()
            self._tif = None

    def _setup(self, pages_are):
        import tifffile
        tif = self._tif
        s = tif.series[0]
        axes, shape = s.axes.upper(), tuple(s.shape)
        self.assumed = None
        self.frame_rate_hz, self.frame_rate_source = None, None
        ome = tif.ome_metadata if tif.is_ome else None
        ij = tif.imagej_metadata or {}
        self.channel_names = fl.ome_channel_names(ome) if ome else None
        self.significant_bits = fl.ome_significant_bits(ome) if ome else None
        px, pxs = None, None
        if ome:
            v = _ome_voxel(ome)
            if "x" in v:
                px, pxs = v["x"], "OME metadata"
        if px is None:
            ps, src = _read_pixel_size(tif)
            if ps:
                px, pxs = float(ps), src
        self.pixel_um, self.pixel_source = px, pxs
        self.memmapped, self._mm, self._mode = False, None, None
        if tif.is_scanimage and not (tif.is_ome or tif.is_imagej):
            info = _scanimage_info(tif)
            if info["slices"] > 1:
                raise TimeSeriesError(f"{self.path.name}: a volumetric ScanImage movie ({info['slices']} slices per "
                                      "volume); export one plane per file (only single-plane movies are read)")
            page0, n_pages, nc = tif.pages[0], len(tif.pages), info["channels"]
            if n_pages % nc:
                raise TimeSeriesError(f"{self.path.name}: {n_pages} pages do not divide into {nc} saved channels")
            self.axes, self.axes_source = "TCYX", "ScanImage metadata (pages interleaved by channel)"
            self.n_frames, self.n_channels = n_pages // nc, nc
            self.height, self.width = page0.shape[:2]
            self.dtype = np.dtype(page0.dtype)
            self.frame_rate_hz, self.frame_rate_source = info["frame_rate_hz"], info["source"]
            self._mode, self._lead, self._lead_axes = "file_pages", (self.n_frames, nc), "TC"
            return
        if tif.is_ome:
            src = "OME metadata"
        elif tif.is_imagej:
            src = "ImageJ metadata"
        elif getattr(tif, "is_shaped", False):
            src = "tifffile metadata"
        else:
            src = None
        if len(axes) != len(shape):
            raise TimeSeriesError(f"{self.path.name}: axes {axes!r} do not match the data shape {shape}")
        if "S" in axes and "C" not in axes:
            axes = axes.replace("S", "C")
        size = dict(zip(axes, shape))
        T, Z = size.get("T", 1), size.get("Z", 1)
        unknown = [a for a in axes if a not in "TZCYX" and size[a] > 1]
        if Z > 1 and T > 1:
            raise TimeSeriesError(f"{self.path.name}: a volumetric movie ({T} time points x {Z} z planes, axes "
                                  f"{axes}); only single-plane movies are read. Export one plane per file.")
        rename = None
        if T <= 1 and Z > 1:
            if pages_are != "frames":
                raise TimeSeriesError(f"{self.path.name} is a z-stack ({Z} z planes, axes {axes}), not a time series "
                                      "(use the 3-D tools). If its planes are really frames saved as slices, load it "
                                      "with pages_are='frames'.")
            rename = "Z"
            self.assumed = f"the file calls its {Z} pages z planes; they were read as frames (pages_are='frames')"
        elif T <= 1 and unknown:
            a = unknown[0]
            if len(unknown) > 1:
                raise TimeSeriesError(f"{self.path.name}: cannot tell frames from the other page axes {unknown} "
                                      f"(axes {axes})")
            if src in ("OME metadata", "ImageJ metadata") and pages_are != "frames":
                raise TimeSeriesError(f"{self.path.name}: cannot use axis {a!r} (axes {axes}) as time; give "
                                      "pages_are='frames' if its pages are frames")
            rename = a
            self.assumed = (f"axis {a!r} ({size[a]} pages) was read as frames (pages_are='frames')"
                            if pages_are == "frames" else f"the file does not say what its {size[a]} pages are; "
                            "they were read as frames of one channel")
        elif T <= 1:
            raise TimeSeriesError(f"{self.path.name}: one frame only (axes {axes}); a movie has a time axis or one "
                                  "file per frame")
        if rename:
            axes = axes.replace(rename, "T")
        size = dict(zip(axes, shape))
        drop = [a for a in axes if a not in "TCYX"]
        if any(size[a] > 1 for a in drop):
            raise TimeSeriesError(f"{self.path.name}: cannot use axes {drop} (axes {axes}); give movies as T, C, Y, X")
        self.axes, self.axes_source = axes, (src or "page order (assumed)")
        self.n_frames, self.n_channels = size["T"], size.get("C", 1)
        self.height, self.width = size["Y"], size["X"]
        self.dtype = np.dtype(s.dtype)
        if self.channel_names and len(self.channel_names) != self.n_channels:
            self.channel_names = None
        labels = ij.get("Labels")
        if self.channel_names is None and isinstance(labels, (list, tuple)) and self.n_channels > 1 and \
                len(labels) >= self.n_channels and len(set(map(str, labels[:self.n_channels]))) == self.n_channels:
            self.channel_names = [str(x) for x in labels[:self.n_channels]]
        if ome:
            dt = _ome_frame_interval(ome)
            if dt:
                self.frame_rate_hz, self.frame_rate_source = 1.0 / dt, "OME metadata (TimeIncrement/DeltaT)"
        if self.frame_rate_hz is None and ij:
            if ij.get("finterval"):
                f = float(ij["finterval"]) * _time_unit(ij.get("tunit", "s"))
                if f > 0:
                    self.frame_rate_hz, self.frame_rate_source = 1.0 / f, "ImageJ metadata (finterval)"
            elif ij.get("fps"):
                self.frame_rate_hz, self.frame_rate_source = float(ij["fps"]), "ImageJ metadata (fps)"
        self._axes_full = axes
        self._lead_axes = "".join(a for a in axes if a not in "YX")
        self._lead = tuple(size[a] for a in self._lead_axes)
        try:
            mm = tifffile.memmap(self.path, series=0, mode="r")
            if tuple(mm.shape) == tuple(shape):
                self._mm, self.memmapped, self._mode = mm, True, "memmap"
        except Exception:  # noqa: BLE001 - compressed or scattered pages: read page by page
            self._mm = None
        if self._mm is None:
            self._mode = "series_pages"
            if axes[-2:] != "YX":
                raise TimeSeriesError(f"{self.path.name}: pages are not Y, X planes (axes {axes})")

    def read(self, t0, t1):
        t0, t1 = max(0, int(t0)), min(self.n_frames, int(t1))
        n, C = max(0, t1 - t0), self.n_channels
        if n == 0:
            return np.zeros((0, self.height, self.width, C), self.dtype)
        if self._mode == "memmap":
            idx = [slice(t0, t1) if a == "T" else slice(None) if a in "CYX" else 0 for a in self._axes_full]
            sub = np.asarray(self._mm[tuple(idx)])
            ax = "".join(a for a in self._axes_full if a in "TCYX")
            if "C" not in ax:
                sub, ax = sub[..., None], ax + "C"
            return np.transpose(sub, [ax.index(a) for a in "TYXC"])
        keys = []                       # page k holds the Y, X plane at np.unravel_index(k, lead shape)
        for t in range(t0, t1):
            for c in range(C):
                ix = [t if a == "T" else c if a == "C" else 0 for a in self._lead_axes]
                keys.append(int(np.ravel_multi_index(ix, self._lead)))
        data = tiff_asarray(self._tif, self.path, series=None, key=keys) if self._mode == "file_pages" else \
            tiff_asarray(self._tif, self.path, series=0, key=keys)
        return np.transpose(np.asarray(data).reshape(n, C, self.height, self.width), (0, 2, 3, 1))


def timeseries_hint(path):
    """'movie' (a TIFF whose metadata has a time axis of more than one frame, or a ScanImage file), 'pages' (a plain
    multi-page TIFF of 50+ pages that does not say what they are), or None; from the TIFF header only, for folder
    detection. A z-stack is never a movie here (zstack_hint is unchanged)."""
    path = Path(path)
    if path.suffix.lower() not in STACK_SUFFIXES:
        return None
    try:
        import tifffile
        with tifffile.TiffFile(path) as t:
            if t.is_scanimage and not (t.is_ome or t.is_imagej):
                return "movie"
            s = t.series[0]
            ax = s.axes.upper()
            if "T" in ax and s.shape[ax.index("T")] > 1 and not ("Z" in ax and s.shape[ax.index("Z")] > 1):
                return "movie"
            if not (t.is_ome or t.is_imagej) and ax[:1] in ("I", "Q") and len(ax) == 3 and s.shape[0] >= 50:
                return "pages"
    except Exception:  # noqa: BLE001 - detection is a hint
        return None
    return None
