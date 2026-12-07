"""What the in-app 3-D viewer is sent: a z-stack downsampled for the volume rendering, full-resolution slices,
label slices for the outlines, and segmentation surfaces as compact meshes (web_viewer3d.py serves them).

    open_file(path)                   -> StackView of a z-stack file in a data folder (or a 2-D image, Z = 1)
    open_run_stack(run_dir, name)     -> StackView of a stack the run's 3-D session loaded (its own load arguments)
    volume_payload(view, max_side)    -> bytes: a JSON header and uint8 channels, each at most max_side per axis
    slice_payload(view, axis, index)  -> bytes: a JSON header and one full-resolution plane per channel
    labels_slice_payload(lab, axis, index, prob=None) -> bytes: the label plane (and the probability plane)
    mesh_payload(labels, spacing, objects=None) -> bytes: one marching-cubes surface per object

Every payload is a little-endian uint32 header length, the header (JSON) and the raw arrays, in C order. Volumes are
block means (each axis by its own integer factor, so the voxel aspect is kept and sent as spacing_um); planes and
labels are never resampled. Meshes come from a label volume blocked so an object is about MESH_VOXELS across, with
vertices quantized to uint16 over the stack's extent in um and uint32 triangle indices.
"""

import hashlib
import json
import math
import struct
import threading
from collections import OrderedDict
from pathlib import Path

import numpy as np

MAX_SIDE = 256
MESH_VOXELS = 14            # a mesh grid about this many voxels across the median object
MAX_MESH_OBJECTS = 3000
# fluorescence channels in Okabe-Ito colours: the nuclear stain sky blue, the others after it
NUCLEAR_COLOR = "#56B4E9"
COLORS = ["#E69F00", "#CC79A7", "#009E73", "#F0E442", "#D55E00", "#0072B2"]
_LOCK = threading.RLock()
_CACHE: "OrderedDict[str, StackView]" = OrderedDict()
_LABELS: "OrderedDict[str, dict]" = OrderedDict()
CACHE_MAX = 3


class ViewerError(ValueError):
    pass


class StackView:
    """A stack for viewing: arr (Z, Y, X, C) in the file's dtype, channel names, spacing (z, y, x) um or None."""

    def __init__(self, name, arr, channels, spacing, vmax, source, two_d=False):
        self.name = name
        self.arr = arr
        self.channels = list(channels)
        self.spacing = tuple(float(x) for x in spacing) if spacing else None
        self.vmax = float(vmax)
        self.source = source
        self.two_d = two_d
        self._stats = {}

    @property
    def shape(self):
        return tuple(int(x) for x in self.arr.shape[:3])

    def colors(self):
        from .assays import ihc_fluor as fl
        out, k = [], 0
        for c in self.channels:
            if fl.is_nuclear(c) and NUCLEAR_COLOR not in out:
                out.append(NUCLEAR_COLOR)
            else:
                while COLORS[k % len(COLORS)] in out and k < 2 * len(COLORS):
                    k += 1
                out.append(COLORS[k % len(COLORS)])
                k += 1
        if len(self.channels) == 1:
            out = ["#FFFFFF"]
        return out

    def stats(self, i):
        """(range lo, range hi, window lo, window hi, 64-bin histogram over the range) in raw units."""
        if i not in self._stats:
            a = self.arr[..., i]
            flat = a.ravel()
            if flat.size > 4_000_000:
                flat = flat[np.random.default_rng(0).choice(flat.size, 4_000_000, replace=False)]
            flat = flat.astype(np.float64)
            # the display window: from the median (most of a fluorescence stack is background, so it shows black) to
            # the 99.95th percentile; the range the uint8 volume covers is wider, so the contrast can be opened up
            r0, w0, w1, r1 = np.percentile(flat, [0.05, 50, 99.95, 99.995])
            if r1 <= r0:
                r1 = r0 + 1
            w0, w1 = max(w0, r0), min(max(w1, w0 + 1e-9), r1)
            hist, _ = np.histogram(np.clip(flat, r0, r1), bins=64, range=(r0, r1))
            self._stats[i] = (float(r0), float(r1), float(w0), float(w1), hist.tolist())
        return self._stats[i]


def _key(*parts):
    return hashlib.sha1(json.dumps([str(p) for p in parts]).encode()).hexdigest()[:20]


def _cached(key, make):
    with _LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return _CACHE[key]
    v = make()
    with _LOCK:
        _CACHE[key] = v
        while len(_CACHE) > CACHE_MAX:
            _CACHE.popitem(last=False)
    return v


def open_file(path):
    """A z-stack file (OME-TIFF, ImageJ hyperstack) or a 2-D image, read as (Z, Y, X, C)."""
    path = Path(path)
    st = path.stat()

    def make():
        from .assays.ihc import _stem
        from .assays.ihc3d import Ihc3dError, read_stack
        from .artifacts import clean_id_part
        try:
            r = read_stack(path)
        except Ihc3dError as e:
            raise ViewerError(str(e)) from None
        arr = r["arr"]
        vox = r["voxel"]
        sp = tuple(vox[a] for a in "zyx") if all(a in vox for a in "zyx") else None
        if sp is None and "x" in vox:
            sp = (vox["x"], vox["y"], vox["x"]) if r["planar"] else None
        names = r["channel_names"] or [f"c{i}" for i in range(arr.shape[-1])]
        vmax = float(np.iinfo(arr.dtype).max) if np.issubdtype(arr.dtype, np.integer) else float(arr.max() or 1)
        return StackView(clean_id_part(_stem(path)), arr, [str(n) for n in names], sp, vmax, str(path),
                         two_d=bool(r["planar"]))
    return _cached(_key("file", path.resolve(), st.st_size, st.st_mtime_ns), make)


def run_load_args(run_dir):
    """The run's 3-D load arguments (the last ihc3d load op of its recipe), or None."""
    try:
        rec = json.loads((Path(run_dir) / "recipe.json").read_text())
    except (OSError, ValueError):
        return None
    ops = ((rec.get("assays") or {}).get("ihc3d") or {}).get("ops") or []
    return next((o for o in reversed(ops) if o.get("op") == "load"), None)


def run_data_dir(run_dir):
    try:
        meta = json.loads((Path(run_dir) / "meta.json").read_text())
        return Path(meta["data_dir"])
    except (OSError, ValueError, KeyError):
        return None


def run_stacks(run_dir):
    """The stacks of the run's 3-D session: [{name, files, has_labels, has_probability}]."""
    load = run_load_args(run_dir)
    data = run_data_dir(run_dir)
    if not load or data is None:
        return []
    sess = _run_session(run_dir, load, data)
    out = []
    for n, s in sess.stacks.items():
        out.append({"name": n, "file": str(s.path.relative_to(data)) if data in s.path.parents else s.path.name,
                    "files": len(s.paths), "shape": list(s.shape), "channels": s.channels,
                    "spacing_um": list(s.spacing()) if s.spacing() else None,
                    "has_labels": (Path(run_dir) / "labels3d" / f"{n}.npz").exists(),
                    "has_probability": (Path(run_dir) / "labels3d" / f"{n}_probability.npz").exists()})
    return out


def _run_session(run_dir, load, data):
    """The run's stacks read with its own load arguments (voxel size, channel names, plane pattern), into a session
    whose store is a scratch folder (nothing is written to the run)."""
    from .assays.ihc3d import Ihc3dSession, find_stacks
    from .artifacts import ArtifactStore
    from .bench import scratch_root
    paths = find_stacks(data)
    want = set(load.get("files") or [])
    use = [p for p in paths if p.name in want] if want else paths
    stamp = [(p.name, p.stat().st_mtime_ns) for p in (use or paths)]

    def make():
        store = ArtifactStore(scratch_root() / "viewer" / _key("run", run_dir, stamp))
        sess = Ihc3dSession(store)
        sess.figures = False
        kw = {k: v for k, v in load.items() if k not in ("op", "files")}
        sess.load(use or paths, **kw)
        return sess
    return _cached(_key("runsess", Path(run_dir).resolve(), stamp, json.dumps(load, sort_keys=True, default=str)),
                   make)


def open_run_stack(run_dir, name):
    load = run_load_args(run_dir)
    data = run_data_dir(run_dir)
    if not load or data is None:
        raise ViewerError("this analysis has no z-stacks")
    sess = _run_session(run_dir, load, data)
    if name not in sess.stacks:
        raise ViewerError(f"no stack {name!r} in this analysis (stacks: {list(sess.stacks)})")
    s = sess.stacks[name]
    shown = getattr(s, "file_channels", None) or []
    names = [str(c) for c in shown] if len(shown) == len(s.channels) else list(s.channels)
    return StackView(name, s.arr, names, s.spacing(), s.vmax, str(s.path))


# ------------------------------------------------------------------ payloads
def pack(header, *arrays):
    h = json.dumps(header, default=_json).encode()
    parts = [struct.pack("<I", len(h)), h]
    for a in arrays:
        parts.append(np.ascontiguousarray(a).tobytes())
    return b"".join(parts)


def _json(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        f = float(o)
        return f if math.isfinite(f) else None
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)


def ds_factors(shape, max_side=MAX_SIDE):
    return tuple(max(1, math.ceil(n / max_side)) for n in shape)


def volume_payload(view: StackView, max_side=MAX_SIDE):
    """The stack for the volume rendering and the projection: each channel block-averaged (one integer factor per
    axis, at most max_side voxels per axis) and scaled to uint8 over the channel's range."""
    from .assays.marks import block_mean
    max_side = int(max(16, min(512, max_side)))
    f = ds_factors(view.shape, max_side)
    chans, data = [], []
    cols = view.colors()
    for i, name in enumerate(view.channels):
        r0, r1, w0, w1, hist = view.stats(i)
        v = block_mean(view.arr[..., i], f)
        data.append(np.clip(np.round((v - r0) / (r1 - r0) * 255), 0, 255).astype(np.uint8))
        chans.append({"name": name, "color": cols[i], "range": [r0, r1], "window": [w0, w1], "hist": hist})
    ds = list(data[0].shape)
    sp = list(view.spacing) if view.spacing else None
    header = {"name": view.name, "shape": list(view.shape), "dshape": ds, "factors": list(f), "spacing_um": sp,
              "ds_spacing_um": [s * k for s, k in zip(sp, f)] if sp else None, "dtype": str(view.arr.dtype),
              "vmax": view.vmax, "channels": chans, "two_d": view.two_d,
              "note": "uint8 per channel over its range (range[0] -> 0, range[1] -> 255); C order z, y, x"}
    return pack(header, *data)


AXES = {"z": 0, "y": 1, "x": 2}


def _plane(a, axis, index):
    ax = AXES[axis]
    n = a.shape[ax]
    if not 0 <= index < n:
        raise ViewerError(f"{axis} = {index} is outside the stack (0 to {n - 1})")
    return np.take(a, index, axis=ax)


def slice_payload(view: StackView, axis, index):
    """One full-resolution plane per channel, in the file's own values (uint8 or uint16; float data as float32)."""
    if axis not in AXES:
        raise ViewerError("axis is z, y or x")
    planes = [_plane(view.arr[..., i], axis, int(index)) for i in range(len(view.channels))]
    dt = view.arr.dtype
    if dt == np.uint8:
        typ, data = "uint8", planes
    elif np.issubdtype(dt, np.integer) and view.arr.dtype.itemsize <= 2:
        typ, data = "uint16", [p.astype(np.uint16) for p in planes]
    else:
        typ, data = "float32", [p.astype(np.float32) for p in planes]
    return pack({"axis": axis, "index": int(index), "shape": list(planes[0].shape), "dtype": typ,
                 "channels": len(planes)}, *data)


def load_labels(path):
    """{labels, spacing, probability?} from a labels3d npz (kept in memory for the next slices)."""
    path = Path(path)
    st = path.stat()
    key = _key(path.resolve(), st.st_mtime_ns)
    with _LOCK:
        if key in _LABELS:
            _LABELS.move_to_end(key)
            return _LABELS[key]
    with np.load(path) as z:
        rec = {"labels": z["labels"] if "labels" in z else None,
               "spacing": tuple(float(x) for x in z["spacing_um"]) if "spacing_um" in z else None,
               "probability": z["probability"] if "probability" in z else None}
    prob = path.with_name(path.stem + "_probability.npz")
    if rec["probability"] is None and prob.exists():
        with np.load(prob) as z:
            rec["probability"] = z["probability"]
    rec["key"] = key
    with _LOCK:
        _LABELS[key] = rec
        while len(_LABELS) > 2:
            _LABELS.popitem(last=False)
    return rec


def labels_slice_payload(rec, axis, index):
    lab = rec["labels"]
    if lab is None:
        raise ViewerError("no labels")
    if lab.ndim == 2:
        lab = lab[None]
    p = _plane(lab, axis, int(index))
    typ = "uint16" if int(lab.max(initial=0)) < 65535 else "uint32"
    arrays = [p.astype(np.uint16 if typ == "uint16" else np.uint32)]
    prob = rec.get("probability")
    has_prob = prob is not None
    if has_prob:
        pr = prob if prob.ndim == 3 else prob[None]
        arrays.append(_plane(pr, axis, int(index)).astype(np.uint8))
    return pack({"axis": axis, "index": int(index), "shape": list(p.shape), "dtype": typ, "probability": has_prob,
                 "objects": int(lab.max(initial=0))}, *arrays)


def mesh_payload(labels, spacing, objects=None, max_objects=MAX_MESH_OBJECTS):
    """One closed surface per object (marching cubes on the object's mask at a coarser grid, with the voxel spacing),
    vertices in um quantized to uint16 over the stack's extent, uint32 triangle indices; the header lists each object
    with its vertex and index ranges, centroid and measurements (objects: {label: {column: value}})."""
    from scipy import ndimage as ndi
    from skimage.measure import marching_cubes
    lab = labels if labels.ndim == 3 else labels[None]
    sp = tuple(spacing) if spacing else (1.0, 1.0, 1.0)
    ids = np.unique(lab)
    ids = ids[ids > 0]
    if len(ids) > max_objects:
        ids = ids[:max_objects]
    sizes = np.bincount(lab.ravel())
    med = float(np.median(sizes[ids])) if len(ids) else 1.0
    d_vox = (6 * med / math.pi) ** (1 / 3)
    k = max(1, int(round(d_vox / MESH_VOXELS)))
    f = (max(1, int(round(k * sp[2] / sp[0]))) if sp[0] < sp[2] * k else 1, k, k)
    small = lab[::f[0], ::f[1], ::f[2]]
    ssp = tuple(s * q for s, q in zip(sp, f))
    extent = [n * s for n, s in zip(lab.shape, sp)]
    scale = [max(e, 1e-9) / 65535.0 for e in extent]
    verts_all, faces_all, objs = [], [], []
    nv = nf = 0
    sl = ndi.find_objects(small)
    for lab_id in ids:
        s = sl[lab_id - 1] if lab_id - 1 < len(sl) else None
        if s is None:
            continue
        pad = tuple(slice(max(0, x.start - 1), min(n, x.stop + 1)) for x, n in zip(s, small.shape))
        m = (small[pad] == lab_id).astype(np.float32)
        m = np.pad(m, 1)
        # a coarse z step makes the surface a stack of terraces: resample z to about the lateral step first
        up = max(1, int(round(ssp[0] / ssp[2]))) if ssp[0] > 1.5 * ssp[2] else 1
        msp = ssp
        if up > 1:
            m = ndi.zoom(m, (up, 1, 1), order=1, grid_mode=True, mode="nearest")
            msp = (ssp[0] / up, ssp[1], ssp[2])
        m = ndi.gaussian_filter(m, (0.6 * up, 0.6, 0.6))
        try:
            v, fc, _, _ = marching_cubes(m, 0.5, spacing=msp)
        except (ValueError, RuntimeError):
            continue
        if up > 1:                                        # the padded grid's origin, in the fine z step
            v[:, 0] -= (up - 1) / 2 * msp[0]
        off = np.array([(x.start - 1) * q for x, q in zip(pad, ssp)])
        v = v + off                                       # um, z y x
        # block j covers full voxels [j f, (j + 1) f): its centre is at (j f + f / 2) voxel widths from the stack edge,
        # the convention of the volume texture and the slices (voxel i spans [i, i + 1))
        v = v + np.array([q / 2 * s for q, s in zip(f, sp)])
        vq = np.clip(np.round(v / np.array(scale)), 0, 65535).astype(np.uint16)
        verts_all.append(vq)
        faces_all.append(fc.astype(np.uint32) + nv)
        rec = {"label": int(lab_id), "v0": nv, "nv": int(len(vq)), "i0": nf * 3, "ni": int(len(fc) * 3)}
        if objects and int(lab_id) in objects:
            rec["m"] = objects[int(lab_id)]
        objs.append(rec)
        nv += len(vq)
        nf += len(fc)
    verts = np.concatenate(verts_all) if verts_all else np.zeros((0, 3), np.uint16)
    faces = np.concatenate(faces_all) if faces_all else np.zeros((0, 3), np.uint32)
    header = {"objects": objs, "n_vertices": int(nv), "n_triangles": int(nf), "extent_um": extent,
              "scale_um": scale, "shape": list(lab.shape), "spacing_um": list(sp), "mesh_factors": list(f),
              "order": "z, y, x", "truncated": int(len(np.unique(lab)) - 1) > len(ids)}
    return pack(header, verts, faces)


def objects_measurements(run_dir, stack, limit_cols=14):
    """{label: {column: value}} from the run's per-object table (measure, else objects) for the viewer's popover."""
    import pandas as pd
    from .artifacts import ArtifactStore
    run_dir = Path(run_dir)
    if not (run_dir / "artifacts.json").exists():
        return {}
    store = ArtifactStore.load(run_dir)
    out = {}
    for aid in (f"ihc3d/{stack}/measure", f"ihc3d/{stack}/objects"):
        a = store.get(aid)
        if a is None or not a.path or not (run_dir / a.path).exists():
            continue
        df = pd.read_csv(run_dir / a.path)
        if "label" not in df.columns:
            continue
        keep = [c for c in df.columns if c != "label" and not c.startswith(("centroid-", "bbox"))][:limit_cols]
        for _, r in df.iterrows():
            d = out.setdefault(int(r["label"]), {})
            for c in keep:
                v = r[c]
                if isinstance(v, (bool, np.bool_)):
                    d[c] = bool(v)
                elif isinstance(v, (int, float, np.integer, np.floating)) and np.isfinite(v):
                    d.setdefault(c, round(float(v), 4))
        break
    return out
