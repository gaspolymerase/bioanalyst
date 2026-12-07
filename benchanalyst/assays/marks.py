"""Segmentation from the scientist's + / − marks: an ilastik-style pixel classifier, then objects.

The scientist paints + on objects and − on background (or on false objects) on any slice of a z-stack, or on a 2-D
image: brush strokes or boxes. A random forest (scikit-learn, fixed random_state) learns from the marked voxels on
per-voxel features, gives every voxel a probability of being inside an object, and the objects come from that map with
the 3-D module's own object stage (ihc3d: threshold, the distance transform with the voxel spacing, h-maxima seeds,
watershed, size filter; the 2-D module's peaks and watershed for an image).

Features (ilastik's set), at several scales, physical and so anisotropic for the voxel size: Gaussian smoothing,
Laplacian of Gaussian, difference of Gaussians, gradient magnitude, and the eigenvalues of the structure tensor; plus
the raw intensity. The scales are in "working" voxels: the classifier runs on a grid where the expected object is
about WORK_PER_DIAMETER voxels across (block means of the stack; never finer than the stack), and the probability is
interpolated back to the full resolution for the objects. Scale s means a Gaussian of s working voxels laterally and
the same distance in µm along z.

Two roles:
  - start_from='none': only the marks train the classifier (the manual tool);
  - start_from='automatic': the automatic segmentation of the same stack adds weak examples (inside its objects: +,
    well outside them: −, a fixed-seed sample, weight AUTO_WEIGHT), and the scientist's marks correct it (voxels near
    a mark are never taken from the automatic labels, and marks weigh more).

Everything is deterministic: the same marks, settings and data give the same labels (fixed seeds, single-threaded
prediction summed in a fixed order). A mark is

    {"label": "+" | "-", "kind": "stroke" | "box", "plane": "xy" | "xz" | "yz", "index": <plane position, voxels>,
     "points": [[u, v], ...] (in-plane voxel coordinates: xy -> [x, y], xz -> [x, z], yz -> [y, z]),
     "radius_um": brush radius (strokes), "stack": <stack name> (3-D)}

A 2-D image takes plane 'xy', index 0.
"""

import hashlib
import json
import math

import numpy as np
from scipy import ndimage as ndi

FEATURES = ("gaussian", "log", "dog", "gradient", "structure_tensor")
DEFAULT_SCALES = (1.0, 2.0, 4.0)        # working voxels (lateral)
WORK_PER_DIAMETER = 16.0                # working voxels across the expected object
MAX_WORK_VOXELS = 3_000_000             # the working grid is coarsened until it fits
MAX_SAMPLES_PER_CLASS = 30_000          # marked voxels used per class (a fixed-seed sample beyond this)
AUTO_SAMPLES_PER_CLASS = 4_000          # weak examples from the automatic labels (start_from='automatic')
AUTO_WEIGHT = 0.25                      # their weight; a scientist's mark weighs 1
N_TREES = 64
MAX_DEPTH = 16
RANDOM_STATE = 0
PREDICT_CHUNK = 262_144
DOG_RATIO = 0.625
MIN_MARKED = 20                         # fewer marked voxels in a class than this: refused
PLANES = {"xy": 0, "xz": 1, "yz": 2}    # the axis a plane is normal to (z, y, x)


class MarksError(ValueError):
    pass


# ------------------------------------------------------------------ marks
def parse_marks(marks, ndim=3):
    """Checked, normalized marks (a list of dicts), in order (a later mark wins where two overlap)."""
    if isinstance(marks, str):
        try:
            marks = json.loads(marks)
        except json.JSONDecodeError:
            raise MarksError("marks are a list of strokes and boxes") from None
    if isinstance(marks, dict):
        marks = marks.get("marks") or []
    if not isinstance(marks, (list, tuple)):
        raise MarksError("marks are a list of strokes and boxes")
    out = []
    for i, m in enumerate(marks):
        if not isinstance(m, dict):
            raise MarksError(f"mark {i + 1} is not a stroke or a box")
        lab = str(m.get("label", "")).strip()
        lab = {"+": "+", "plus": "+", "pos": "+", "object": "+", "1": "+",
               "-": "-", "−": "-", "minus": "-", "neg": "-", "background": "-", "0": "-"}.get(lab.lower())
        if lab is None:
            raise MarksError(f"mark {i + 1}: label is '+' (object) or '-' (background)")
        kind = str(m.get("kind", "stroke")).lower()
        if kind not in ("stroke", "box"):
            raise MarksError(f"mark {i + 1}: kind is 'stroke' or 'box'")
        plane = str(m.get("plane", "xy")).lower()
        if plane not in PLANES or (ndim == 2 and plane != "xy"):
            raise MarksError(f"mark {i + 1}: plane is 'xy'" + (", 'xz' or 'yz'" if ndim == 3 else ""))
        pts = m.get("points") or []
        try:
            pts = [[float(p[0]), float(p[1])] for p in pts]
        except (TypeError, ValueError, IndexError):
            raise MarksError(f"mark {i + 1}: points are [[u, v], ...]") from None
        if not pts or (kind == "box" and len(pts) < 2) or not all(math.isfinite(c) for p in pts for c in p):
            raise MarksError(f"mark {i + 1}: a stroke needs at least one point, a box two corners")
        try:
            index = int(round(float(m.get("index", 0))))
            r = float(m.get("radius_um", m.get("radius", 1.0)) or 1.0)
        except (TypeError, ValueError):
            raise MarksError(f"mark {i + 1}: index and radius_um are numbers") from None
        if not (0 < r <= 1000):
            raise MarksError(f"mark {i + 1}: radius_um is between 0 and 1000 µm")
        rec = {"label": lab, "kind": kind, "plane": plane, "index": index, "points": pts, "radius_um": r}
        if m.get("stack") is not None:
            rec["stack"] = str(m["stack"])
        if m.get("image") is not None:
            rec["stack"] = str(m["image"])
        out.append(rec)
    return out


def marks_digest(marks):
    return hashlib.sha256(json.dumps(marks, sort_keys=True).encode()).hexdigest()[:16]


def marks_methods_text(op, unit="voxel", objects="distance transform, seeds and a watershed"):
    """One methods sentence for a recorded segment_marked op."""
    mk = op.get("marks") or []
    npos = sum(1 for m in mk if m.get("label") == "+")
    scales = op.get("scales") or list(DEFAULT_SCALES)
    start = (", starting from the automatic segmentation, whose objects and background were added as weak examples"
             if op.get("start_from") == "automatic" else "")
    return (f"Nuclei were segmented from marks painted by the scientist ({npos} on nuclei, {len(mk) - npos} on "
            f"background{start}): a random forest ({op.get('n_trees') or N_TREES} trees, scikit-learn, fixed random "
            f"seed) on per-{unit} raw intensity, Gaussian, Laplacian-of-Gaussian, difference-of-Gaussians, "
            f"gradient-magnitude and structure-tensor eigenvalue features at {len(scales)} scales "
            f"({', '.join(f'{s:g}' for s in scales)} working {unit}s; physical, so anisotropic for the {unit} size) "
            f"gave each {unit} a probability of lying in a nucleus. "
            + (f"In each region the classifier called nucleus (probability above "
               f"{op.get('probability_threshold', 0.5):g}), the edge was placed at the region's own half-maximum "
               f"intensity (halfway between its 90th percentile and the background outside every region), and "
               f"objects were split by the {objects}."
               if (op.get("edges") or "image") == "image" else
               f"Objects were the {unit}s above {op.get('probability_threshold', 0.5):g}, split by the {objects}."))


def _plane_axes(plane):
    """(normal axis, axis of u, axis of v) in (z, y, x) order."""
    return {"xy": (0, 2, 1), "xz": (1, 2, 0), "yz": (2, 1, 0)}[plane]


def rasterize(marks, shape, spacing):
    """{'+': (n, ndim) voxel coordinates, '-': ...} at full resolution. Strokes are discs of radius_um around the
    polyline on their plane (physical, so round on an anisotropic slice); boxes fill their rectangle. A voxel marked
    twice keeps the later mark."""
    ndim = len(shape)
    shape3 = tuple(shape) if ndim == 3 else (1, *shape)
    sp3 = tuple(spacing) if ndim == 3 else (1.0, *spacing)
    owner = {}
    for k, m in enumerate(marks):
        n_ax, u_ax, v_ax = _plane_axes(m["plane"]) if ndim == 3 else (0, 2, 1)
        idx = m["index"] if ndim == 3 else 0
        if not 0 <= idx < shape3[n_ax]:
            continue
        nu, nv = shape3[u_ax], shape3[v_ax]
        su, sv = sp3[u_ax], sp3[v_ax]
        pts = np.asarray(m["points"], float)
        if m["kind"] == "box":
            u0, u1 = sorted((pts[0, 0], pts[1, 0]))
            v0, v1 = sorted((pts[0, 1], pts[1, 1]))
            uu, vv = np.meshgrid(np.arange(max(0, int(np.floor(u0))), min(nu, int(np.floor(u1)) + 1)),
                                 np.arange(max(0, int(np.floor(v0))), min(nv, int(np.floor(v1)) + 1)), indexing="ij")
            uu, vv = uu.ravel(), vv.ravel()
        else:
            r = m["radius_um"]
            ru, rv = r / su, r / sv
            # points along the polyline every quarter of the smaller radius
            seg = [pts[:1]]
            for a, b in zip(pts[:-1], pts[1:]):
                d = np.hypot((b[0] - a[0]) * su, (b[1] - a[1]) * sv)
                n = max(1, int(np.ceil(d / max(1e-6, 0.25 * r))))
                t = np.linspace(0, 1, n + 1)[1:, None]
                seg.append(a + (b - a) * t)
            path = np.concatenate(seg)
            got = set()
            du = np.arange(-int(np.ceil(ru)), int(np.ceil(ru)) + 1)
            dv = np.arange(-int(np.ceil(rv)), int(np.ceil(rv)) + 1)
            DU, DV = np.meshgrid(du, dv, indexing="ij")
            for pu, pv in path:
                cu, cv = int(np.floor(pu)), int(np.floor(pv))
                # voxel centres within r (physical) of the point
                ok = ((cu + DU + 0.5 - pu) * su) ** 2 + ((cv + DV + 0.5 - pv) * sv) ** 2 <= r * r
                if not ok.any():           # a radius under half a voxel still marks the voxel under the point
                    ok = (DU == 0) & (DV == 0)
                for a_, b_ in zip((cu + DU[ok]).tolist(), (cv + DV[ok]).tolist()):
                    if 0 <= a_ < nu and 0 <= b_ < nv:
                        got.add((a_, b_))
            if not got:
                continue
            arr = np.array(sorted(got))
            uu, vv = arr[:, 0], arr[:, 1]
        coords = np.zeros((len(uu), 3), np.int64)
        coords[:, n_ax] = idx
        coords[:, u_ax] = uu
        coords[:, v_ax] = vv
        for c in map(tuple, coords.tolist()):
            owner[c] = (k, m["label"])
    out = {"+": [], "-": []}
    for c, (_k, lab) in sorted(owner.items()):
        out[lab].append(c if ndim == 3 else c[1:])
    return {k: np.array(v, np.int64).reshape(-1, ndim) for k, v in out.items()}


# ------------------------------------------------------------------ the working grid
def working_factors(shape, spacing, diameter_um):
    """Integer block sizes per axis for the classifier's grid: the object ~WORK_PER_DIAMETER working voxels across
    laterally, z blocked to about the same µm where the stack is finer than that, and the grid under
    MAX_WORK_VOXELS."""
    ndim = len(shape)
    lat = spacing[-1]
    d_px = diameter_um / lat if diameter_um and lat else WORK_PER_DIAMETER
    f_lat = max(1, int(np.floor(d_px / WORK_PER_DIAMETER)))

    def grid(fl):
        f = [fl] * ndim
        if ndim == 3:
            f[0] = max(1, int(np.floor(fl * lat / spacing[0] + 1e-9)))
        return f
    f = grid(f_lat)
    while int(np.prod([math.ceil(n / k) for n, k in zip(shape, f)])) > MAX_WORK_VOXELS:
        f_lat += 1
        f = grid(f_lat)
    return tuple(int(k) for k in f)


def block_mean(a, factors):
    """Block means (edge blocks averaged over the voxels they have)."""
    a = np.asarray(a, np.float32)
    if all(k == 1 for k in factors):
        return a.copy()
    out = a
    for ax, k in enumerate(factors):
        if k == 1:
            continue
        n = out.shape[ax]
        m = math.ceil(n / k)
        pad = m * k - n
        if pad:
            widths = [(0, 0)] * out.ndim
            widths[ax] = (0, pad)
            padded = np.pad(out, widths, mode="constant")
            cnt = np.full(m, k, np.float32)
            cnt[-1] = k - pad
        else:
            padded = out
            cnt = np.full(m, k, np.float32)
        shp = list(padded.shape)
        shp[ax:ax + 1] = [m, k]
        s = padded.reshape(shp).sum(axis=ax + 1)
        bshape = [1] * s.ndim
        bshape[ax] = m
        out = (s / cnt.reshape(bshape)).astype(np.float32)
    return out


def upsample(w, factors, shape):
    """The working-grid map interpolated back to the full grid (linear, separable; block centres to voxel
    centres)."""
    out = np.asarray(w, np.float32)
    for ax, (k, n) in enumerate(zip(factors, shape)):
        if k == 1 and out.shape[ax] == n:
            continue
        m = out.shape[ax]
        pos = (np.arange(n, dtype=np.float64) - (k - 1) / 2.0) / k
        pos = np.clip(pos, 0, m - 1)
        i0 = np.floor(pos).astype(np.int64)
        i1 = np.minimum(i0 + 1, m - 1)
        wt = (pos - i0).astype(np.float32)
        bshape = [1] * out.ndim
        bshape[ax] = n
        wt = wt.reshape(bshape)
        out = np.take(out, i0, axis=ax) * (1 - wt) + np.take(out, i1, axis=ax) * wt
    return out.astype(np.float32)


def to_working(coords, factors):
    return np.asarray(coords, np.int64) // np.asarray(factors, np.int64)


# ------------------------------------------------------------------ features
def feature_names(ndim, scales=DEFAULT_SCALES, features=FEATURES):
    names = ["raw"]
    for s in scales:
        for f in features:
            if f == "structure_tensor":
                names += [f"structure_tensor_ev{i + 1}_s{s:g}" for i in range(ndim)]
            else:
                names.append(f"{f}_s{s:g}")
    return names


def _sig(s, sp):
    """Per-axis Gaussian sigma (voxels) for scale s in lateral voxels: the same physical size on every axis."""
    phys = s * sp[-1]
    return [max(0.3, phys / x) for x in sp]


def features(vol, spacing, scales=DEFAULT_SCALES, which=FEATURES):
    """Per-voxel features of a working-grid volume (or image): float32 (..., F), in feature_names order."""
    v = np.asarray(vol, np.float32)
    nd = v.ndim
    sp = [float(x) for x in spacing]
    out = [v]
    for s in scales:
        sig = _sig(s, sp)
        phys = s * sp[-1]
        g = ndi.gaussian_filter(v, sig)
        for f in which:
            if f == "gaussian":
                out.append(g)
            elif f == "log":
                acc = np.zeros_like(v)
                for ax in range(nd):
                    order = [0] * nd
                    order[ax] = 2
                    acc += ndi.gaussian_filter(v, sig, order=order) / (sp[ax] ** 2)
                out.append(acc * (phys ** 2))
            elif f == "dog":
                out.append(ndi.gaussian_filter(v, [x * DOG_RATIO for x in sig]) - g)
            elif f == "gradient":
                acc = np.zeros_like(v)
                for ax in range(nd):
                    order = [0] * nd
                    order[ax] = 1
                    d = ndi.gaussian_filter(v, sig, order=order) / sp[ax]
                    acc += d * d
                out.append(np.sqrt(acc) * phys)
            elif f == "structure_tensor":
                inner = [x * 0.5 for x in sig]
                grads = []
                for ax in range(nd):
                    order = [0] * nd
                    order[ax] = 1
                    grads.append(ndi.gaussian_filter(v, inner, order=order) / sp[ax] * phys)
                J = np.empty(v.shape + (nd, nd), np.float32)
                for i in range(nd):
                    for j in range(i, nd):
                        J[..., i, j] = J[..., j, i] = ndi.gaussian_filter(grads[i] * grads[j], sig)
                ev = np.linalg.eigvalsh(J)[..., ::-1]
                for i in range(nd):
                    out.append(np.ascontiguousarray(ev[..., i]))
            else:
                raise MarksError(f"unknown feature {f!r}; features are {list(FEATURES)}")
    return np.stack(out, axis=-1).astype(np.float32)


# ------------------------------------------------------------------ the classifier
def _check_settings(scales, which):
    scales = tuple(float(s) for s in (scales or DEFAULT_SCALES))
    if not scales or any(not (0.3 <= s <= 32) for s in scales) or len(scales) > 6:
        raise MarksError("scales are 1 to 6 numbers between 0.3 and 32 (working voxels)")
    which = tuple(which or FEATURES)
    bad = [f for f in which if f not in FEATURES]
    if bad:
        raise MarksError(f"unknown feature(s) {bad}; features are {list(FEATURES)}")
    return scales, which


def _sample(idx, cap, seed):
    if len(idx) <= cap:
        return idx
    return np.sort(np.random.default_rng(seed).choice(idx, cap, replace=False))


def training_set(F, marks_by_class, auto=None, near=None):
    """(X, y, w): marked working voxels (unique; a voxel marked both ways is dropped) and, for start_from='automatic',
    weak examples from the automatic labels away from every mark. F: (..., nF) features of one stack."""
    shp = F.shape[:-1]
    flat = {}
    for lab, coords in marks_by_class.items():
        if len(coords):
            ids = np.unique(np.ravel_multi_index(tuple(np.asarray(coords).T), shp))
            flat[lab] = ids
        else:
            flat[lab] = np.zeros(0, np.int64)
    both = np.intersect1d(flat["+"], flat["-"])
    pos = _sample(np.setdiff1d(flat["+"], both), MAX_SAMPLES_PER_CLASS, 1)
    neg = _sample(np.setdiff1d(flat["-"], both), MAX_SAMPLES_PER_CLASS, 2)
    Ff = F.reshape(-1, F.shape[-1])
    X = [Ff[pos], Ff[neg]]
    y = [np.ones(len(pos), np.int8), np.zeros(len(neg), np.int8)]
    w = [np.ones(len(pos), np.float32), np.ones(len(neg), np.float32)]
    n_auto = {"+": 0, "-": 0}
    if auto is not None:
        inside, outside = auto
        keep_out = near.ravel() if near is not None else np.zeros(Ff.shape[0], bool)
        ai = _sample(np.flatnonzero(inside.ravel() & ~keep_out), AUTO_SAMPLES_PER_CLASS, 3)
        ao = _sample(np.flatnonzero(outside.ravel() & ~keep_out), AUTO_SAMPLES_PER_CLASS, 4)
        X += [Ff[ai], Ff[ao]]
        y += [np.ones(len(ai), np.int8), np.zeros(len(ao), np.int8)]
        w += [np.full(len(ai), AUTO_WEIGHT, np.float32), np.full(len(ao), AUTO_WEIGHT, np.float32)]
        n_auto = {"+": int(len(ai)), "-": int(len(ao))}
    return (np.concatenate(X), np.concatenate(y), np.concatenate(w),
            {"pos": int(len(pos)), "neg": int(len(neg)), "conflicting": int(len(both)), "auto": n_auto})


def train(X, y, w, n_trees=N_TREES, max_depth=MAX_DEPTH, n_jobs=1):
    from sklearn.ensemble import RandomForestClassifier
    if (y == 1).sum() < 1 or (y == 0).sum() < 1:
        raise MarksError("mark both kinds: + on objects and − on background")
    import warnings
    clf = RandomForestClassifier(n_estimators=int(n_trees), max_depth=max_depth, min_samples_leaf=1,
                                 max_features="sqrt", bootstrap=True, oob_score=len(y) >= 50,
                                 random_state=RANDOM_STATE, n_jobs=n_jobs)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)        # "some inputs do not have OOB scores" with few marks
        clf.fit(X, y, sample_weight=w)
    return clf


def predict(clf, X):
    """P(object) for rows of X, single-threaded and summed over the trees in a fixed order (bit-for-bit the same on
    every run)."""
    X = np.asarray(X, np.float32)
    out = np.empty(len(X), np.float32)
    k = list(clf.classes_).index(1)
    for a in range(0, len(X), PREDICT_CHUNK):
        b = min(len(X), a + PREDICT_CHUNK)
        acc = np.zeros(b - a, np.float64)
        for t in clf.estimators_:
            acc += t.predict_proba(X[a:b], check_input=False)[:, k]
        out[a:b] = (acc / len(clf.estimators_)).astype(np.float32)
    return out


class PixelClassifier:
    """One volume (or image) on its working grid, its features (computed once), and a forest trained on marks."""

    def __init__(self, vol, spacing, diameter_um, scales=DEFAULT_SCALES, which=FEATURES, factors=None):
        self.full_shape = tuple(vol.shape)
        self.spacing = tuple(float(x) for x in spacing)
        self.scales, self.which = _check_settings(scales, which)
        self.factors = tuple(factors) if factors else working_factors(self.full_shape, self.spacing, diameter_um)
        self.work = block_mean(vol, self.factors)
        self.work_spacing = tuple(s * k for s, k in zip(self.spacing, self.factors))
        self._F = None
        self.clf = None
        self.info = {}

    @property
    def F(self):
        if self._F is None:
            self._F = features(self.work, self.work_spacing, self.scales, self.which)
        return self._F

    def fit(self, marks_full, auto_labels=None, n_trees=N_TREES):
        """marks_full: {'+': coords, '-': coords} at full resolution (rasterize). auto_labels: the automatic label
        volume (full resolution) for start_from='automatic'."""
        mk = {k: to_working(v, self.factors) for k, v in marks_full.items()}
        auto, near = _weak_examples(auto_labels, self, mk) if auto_labels is not None else (None, None)
        X, y, w, n = training_set(self.F, mk, auto, near)
        if n["pos"] < 1 or n["neg"] < 1:
            raise MarksError("mark both kinds: + on at least one object and − on background")
        self.clf = train(X, y, w, n_trees=n_trees)
        self.info = {"marked_voxels": {"+": n["pos"], "-": n["neg"]}, "conflicting_voxels": n["conflicting"],
                     "auto_examples": n["auto"], "working_factors": list(self.factors),
                     "working_shape": list(self.work.shape), "n_features": int(self.F.shape[-1]),
                     "oob_accuracy": float(self.clf.oob_score_) if getattr(self.clf, "oob_score", False) else None}
        return self

    def probability(self):
        """P(object) on the working grid."""
        F = self.F
        return predict(self.clf, F.reshape(-1, F.shape[-1])).reshape(F.shape[:-1])

    def probability_full(self):
        return upsample(self.probability(), self.factors, self.full_shape)

    def plane_probability(self, plane, index):
        """P(object) on one full-resolution plane (the live preview of the visible slices): the working plane through
        it, interpolated back to full resolution along the plane."""
        F = self.F
        if F.ndim == 3:                                   # a 2-D image: the whole image
            return self.probability_full()
        n_ax = PLANES[plane]
        wi = min(self.work.shape[n_ax] - 1, max(0, index // self.factors[n_ax]))
        Fp = np.take(F, wi, axis=n_ax)
        p = predict(self.clf, Fp.reshape(-1, Fp.shape[-1])).reshape(Fp.shape[:-1])
        other = [a for a in range(3) if a != n_ax]
        return upsample(p, [self.factors[a] for a in other], [self.full_shape[a] for a in other])


# ------------------------------------------------------------------ object edges
def edge_map(prob_w, factors, full_shape, img_smooth, threshold, diameter_um, spacing):
    """edges='image': where the classifier says objects are (P > threshold on the working grid, grown by 0.15 x the
    diameter so an edge can lie a little outside the classifier's contour), each connected region gets its own
    half-maximum, halfway between its bright level (90th percentile inside) and the background outside every region
    (the automatic segmentation's edge rule). Returns the image relative to those levels (1 = the region's
    half-maximum, 0 outside the regions), for the object stage with threshold 1. Multi-scale features smear the
    probability past an object's edge, so its 0.5 contour makes objects too large and fuses touching ones; the image
    puts the edge where the object's own signal falls to half."""
    obj = np.asarray(prob_w) > threshold
    wsp = [s * k for s, k in zip(spacing, factors)]
    r = [max(1, int(round(0.15 * diameter_um / s))) for s in wsp]
    g = np.ogrid[tuple(slice(-k, k + 1) for k in r)]
    ball = sum((gi / k) ** 2 for gi, k in zip(g, r)) <= 1.0
    grown = ndi.binary_dilation(obj, structure=ball) if obj.any() else obj
    region = upsample(grown.astype(np.float32), factors, full_shape) > 0.5
    out = np.zeros(full_shape, np.float32)
    if not region.any():
        return out
    rest = img_smooth[~region]
    if rest.size > 2_000_000:
        rest = rest[np.random.default_rng(0).choice(rest.size, 2_000_000, replace=False)]
    bg = float(np.median(rest)) if rest.size else 0.0
    cc, n = ndi.label(region)
    for k, sl in enumerate(ndi.find_objects(cc), start=1):
        if sl is None:
            continue
        m = cc[sl] == k
        vals = img_smooth[sl][m]
        plateau = float(np.quantile(vals, 0.9))
        if plateau <= bg:
            continue
        half = bg + 0.5 * (plateau - bg)
        sub = out[sl]
        sub[m] = (img_smooth[sl][m] - bg) / (half - bg)
    return np.clip(out, 0, None)


# ------------------------------------------------------------------ objects in 2-D (the 3-D ones use ihc3d._seg_one)
def objects_2d(prob, d_px, threshold=0.5, min_size_frac=0.25):
    """Labels from a probability image: threshold, holes filled, small pieces dropped, distance transform, peaks
    (as ihc.py's own segmentation: min distance 0.3 x diameter) and a watershed."""
    from skimage.feature import peak_local_max
    from skimage.segmentation import watershed
    fg = ndi.binary_fill_holes(prob > threshold)
    exp_area = np.pi * (d_px / 2) ** 2
    min_px = max(4, int(min_size_frac * exp_area))
    cc, k = ndi.label(fg)
    if k:
        sizes = np.bincount(cc.ravel())
        fg &= (sizes >= min_px)[cc]
        cc[~fg] = 0
    dist = ndi.distance_transform_edt(fg)
    dist = ndi.gaussian_filter(dist, max(0.5, d_px / 16))
    r = max(2, int(round(0.3 * d_px)))
    yy, xx = np.ogrid[-r:r + 1, -r:r + 1]
    fp = (yy * yy + xx * xx) <= r * r
    peaks = peak_local_max(dist, min_distance=r, footprint=fp, labels=cc, exclude_border=False,
                           threshold_abs=max(1.0, 0.18 * d_px))
    markers = np.zeros(fg.shape, np.int32)
    if len(peaks):
        markers[tuple(peaks.T)] = np.arange(1, len(peaks) + 1)
    missing = np.setdiff1d(np.unique(cc[fg]), np.unique(cc[markers > 0]))
    if len(missing):
        pos = ndi.maximum_position(dist, cc, missing)
        for j, (y, x) in enumerate(pos):
            markers[y, x] = len(peaks) + 1 + j
    labels = watershed(-dist, markers, mask=fg).astype(np.int32)
    sizes = np.bincount(labels.ravel())
    keep = sizes >= min_px
    keep[0] = False
    newid = np.zeros(len(sizes), np.int32)
    newid[keep] = np.arange(1, keep.sum() + 1)
    return newid[labels]


# ------------------------------------------------------------------ where marks would help (never painted by the AI)
def suggest_marks(objects, diameter_um=None, min_volume=None, max_volume=None, volume_col="volume_um3", limit=8):
    """Places where the scientist's marks would help most, from an automatic segmentation's objects table: objects
    much larger than the median (merged nuclei?), objects at the size limits (fragments or clumps), and objects cut
    by the stack. Returns [{label, z, y, x, reason, mark}]; the scientist decides and paints, nothing is marked."""
    import pandas as pd
    if objects is None or not len(objects):
        return []
    df = pd.DataFrame(objects)
    col = volume_col if volume_col in df.columns else ("voxels" if "voxels" in df.columns else None)
    if col is None:
        return []
    v = df[col].astype(float)
    med = float(np.median(v)) if len(v) else 0.0
    out = []
    for _, r in df.iterrows():
        vol = float(r[col])
        reason = mark = None
        if med > 0 and vol > 1.8 * med:
            reason = f"{vol / med:.1f}× the median size: two nuclei merged?"
            mark = "Paint − along the dim line between them, + inside each"
        elif max_volume and vol > 0.9 * float(max_volume):
            reason = "near the largest size kept"
            mark = "Check it is one object; paint − between nuclei if not"
        elif min_volume and vol < 1.3 * float(min_volume):
            reason = "near the smallest size kept: a fragment or debris?"
            mark = "Paint − on it if it is not a nucleus, + if it is"
        elif med > 0 and vol < 0.35 * med:
            reason = f"{vol / med:.2f}× the median size: a fragment?"
            mark = "Paint − if it is not a nucleus"
        if reason:
            out.append({"label": int(r.get("label", 0)), "z": float(r.get("z", 0)), "y": float(r.get("y", 0)),
                        "x": float(r.get("x", 0)), "reason": reason, "mark": mark,
                        "size_ratio": round(vol / med, 2) if med else None})
    out.sort(key=lambda d: -abs(math.log(max(1e-6, d["size_ratio"] or 1.0))))
    return out[:limit]


# ------------------------------------------------------------------ the session steps
def _settings(probability_threshold, start_from, scales, features, n_trees, edges="image"):
    edges = str(edges or "image").lower()
    if edges not in ("image", "probability"):
        raise MarksError("edges is 'image' (each object's edge at its own half-maximum) or 'probability' (the "
                         "classifier's contour)")
    try:
        th = float(probability_threshold)
    except (TypeError, ValueError):
        raise MarksError("probability_threshold is a number between 0.05 and 0.95") from None
    if not 0.05 <= th <= 0.95:
        raise MarksError("probability_threshold is a number between 0.05 and 0.95")
    start_from = str(start_from or "none").lower()
    if start_from not in ("none", "automatic"):
        raise MarksError("start_from is 'none' (the marks alone) or 'automatic' (correct the automatic segmentation)")
    scales, which = _check_settings(scales, features)
    n_trees = int(n_trees or N_TREES)
    if not 8 <= n_trees <= 256:
        raise MarksError("n_trees is between 8 and 256")
    return th, start_from, scales, which, n_trees, edges


def _group_marks(mk, resolve, names):
    """{target name: [marks]}; a mark without a target belongs to the only image or stack there is."""
    by = {}
    for m in mk:
        t = m.get("stack")
        if t is None:
            if len(names) != 1:
                raise MarksError(f"say which stack or image each mark is on (there are {len(names)})")
            t = names[0]
        by.setdefault(resolve(t), []).append(m)
    return by


def _fix_provenance(store, prefix, old, new):
    changed = False
    for aid, a in store.items.items():
        if aid.startswith(prefix) and (a.provenance or {}).get("tool") == old:
            a.provenance = {**a.provenance, "tool": new}
            changed = True
    if changed:
        store.save()


def _weak_examples(labels, pc, mkw):
    """start_from='automatic': (inside, outside) masks on the working grid from the automatic labels, and the voxels
    near a mark (never taken from the automatic labels)."""
    fg = block_mean(labels > 0, pc.factors)
    aut = (ndi.binary_erosion(fg > 0.99, iterations=1), ndi.binary_erosion(fg < 0.01, iterations=2))
    near = np.zeros(pc.work.shape, bool)
    for c in mkw.values():
        if len(c):
            near[tuple(c.T)] = True
    return aut, ndi.binary_dilation(near, iterations=3)


def _marks_figure(store, fid, title, vol, prob, labels, marks_full, spacing):
    """Orthogonal views through the marks: the image, the probability as a cerulean wash, the objects' outlines in
    white, + marks in bluish green and − marks in vermillion (Okabe-Ito)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from skimage.segmentation import find_boundaries
    parts = [c for c in (marks_full.get("+"), marks_full.get("-")) if c is not None and len(c)]
    Z, Y, X = vol.shape
    if parts:
        allm = np.concatenate(parts)
        zc, yc, xc = (int(np.median(allm[:, i])) for i in range(3))
    else:
        zc, yc, xc = Z // 2, Y // 2, X // 2
    hi = max(float(np.quantile(vol, 0.995)), 1e-6)
    an = spacing[0] / spacing[2] if spacing else 1.0
    fig, axs = plt.subplots(1, 3, figsize=(10, 3.6))
    centre = (zc, yc, xc)
    for ax, (nm, n_ax) in zip(axs, (("xy", 0), ("xz", 1), ("yz", 2))):
        sl = [slice(None)] * 3
        sl[n_ax] = centre[n_ax]
        sl = tuple(sl)
        im, pr, lab = vol[sl], prob[sl], labels[sl]
        g = np.clip(im / hi, 0, 1)
        rgb = np.stack([g, g, g], -1)
        wash = np.array([0.24, 0.56, 0.84])                          # --strand
        rgb = rgb * (1 - 0.45 * pr[..., None]) + wash * 0.45 * pr[..., None]
        rgb[find_boundaries(lab, mode="inner")] = (1.0, 1.0, 1.0)
        other = [a for a in range(3) if a != n_ax]
        for lab_k, col in (("+", (0.0, 0.62, 0.45)), ("-", (0.84, 0.37, 0.0))):
            c = marks_full.get(lab_k)
            if c is None or not len(c):
                continue
            on = c[c[:, n_ax] == centre[n_ax]]
            rgb[on[:, other[0]], on[:, other[1]]] = col
        ax.imshow(rgb, aspect=1.0 if nm == "xy" else an, interpolation="nearest")
        ax.set_title(f"{nm} ({'zyx'[n_ax]}={centre[n_ax]})", fontsize=8)
        ax.axis("off")
    fig.suptitle(title, fontsize=9)
    store.figure(fid, fig, title, {"tool": "ihc3d_segment_marked"})
    plt.close(fig)


def _finding(code, severity, message, samples, evidence):
    from ..findings import Finding
    return Finding(code, severity, message, samples, evidence)


def _mark_findings(sess, prefix, targets, npos, nneg, oob):
    def drop(code, samples):                       # the 2-D session has no _drop of its own
        sess.findings = [f for f in sess.findings if not (f.code == code and list(f.samples) == list(samples))]
    if npos < MIN_MARKED or nneg < MIN_MARKED:
        sess._add(_finding(f"{prefix}.marks_few", "warn",
                           f"only {npos} voxels are marked + and {nneg} marked −: with so few examples the classifier "
                           "may not tell objects from background elsewhere. Mark a few more objects and some "
                           "background, on more than one plane.", targets, {"plus": npos, "minus": nneg}))
    else:
        drop(f"{prefix}.marks_few", targets)
    if oob is not None and oob < 0.85:
        sess._add(_finding(f"{prefix}.marks_disagree", "warn",
                           f"the classifier gets only {100 * oob:.0f}% of the marked voxels right when they are held "
                           "out (out-of-bag): some + and − marks look alike. Check marks on object edges or on dim "
                           "objects.", targets, {"oob_accuracy": round(oob, 3)}))
    else:
        drop(f"{prefix}.marks_disagree", targets)


def segment_marked_3d(sess, marks, channel=None, nucleus_diameter_um=None, nucleus_diameter_px=None,
                      probability_threshold=0.5, start_from="none", scales=None, features=None,
                      min_volume_um3=None, max_volume_um3=None, images=None, n_trees=N_TREES, edges="image"):
    """ihc3d: train on the marks (on any stacks), segment every stack in images (default all) from the probability
    map with ihc3d's object stage. The labels replace the automatic ones (labels3d/<stack>.npz, the objects table,
    the counts), so measure, positive calls and spots use them."""
    from .ihc3d import Ihc3dError
    names = sess._names(images)
    th, start_from, scales, which, n_trees, edges = _settings(probability_threshold, start_from, scales, features,
                                                              n_trees, edges)
    mk = parse_marks(marks, 3)
    if not mk:
        raise MarksError("no marks: paint + on objects and − on background first")

    def resolve(t):
        try:
            return sess._names([t])[0]
        except Ihc3dError:
            raise MarksError(f"the marks were painted on stack {t!r}, which is not loaded here (stacks: "
                             f"{list(sess.stacks)}); a classifier is trained on the stack it was painted on") from None
    by = _group_marks(mk, resolve, list(sess.stacks))
    first = sess.stacks[next(iter(by))]
    ch = sess._channel(first, channel)
    sp = first.spacing()
    units = "um"
    if sp is None:
        if not nucleus_diameter_px:
            raise MarksError(f"{first.name} has no voxel size: give voxel_size_um to ihc3d_load, or "
                             "nucleus_diameter_px to segment in voxels")
        sp, units = (1.0, 1.0, 1.0), "voxels"
    if nucleus_diameter_px:
        d, d_src = float(nucleus_diameter_px) * sp[2], "given in px"
    elif nucleus_diameter_um:
        d, d_src = float(nucleus_diameter_um), "given in um"
    elif start_from == "automatic" and first.name in sess.seg:
        d, d_src = float(sess.seg[first.name]["diameter_um"]), "from the automatic segmentation"
    else:
        d, d_src = sess._estimate_diameter(first, ch, sp), "estimated from the stack"
    Xs, ys, ws, counts, cache, factors = [], [], [], {}, {}, None
    for sname, ms in by.items():
        st = sess.stacks[sname]
        if start_from == "automatic" and sname not in sess.seg:
            raise MarksError(f"start_from='automatic' needs the automatic segmentation of {sname} first "
                             "(ihc3d_segment)")
        sp_s = st.spacing() or sp
        pc = PixelClassifier(st.vol(sess._channel(st, channel)), sp_s, d, scales, which, factors)
        factors = pc.factors
        full = rasterize(ms, st.shape, sp_s)
        mkw = {k: to_working(v, pc.factors) for k, v in full.items()}
        aut, near = _weak_examples(sess.seg[sname]["labels"], pc, mkw) if start_from == "automatic" else (None, None)
        X, y, w, n = training_set(pc.F, mkw, aut, near)
        Xs.append(X)
        ys.append(y)
        ws.append(w)
        counts[sname] = {"marks": {"+": sum(m["label"] == "+" for m in ms), "-": sum(m["label"] == "-" for m in ms)},
                         "marked_voxels": {"+": n["pos"], "-": n["neg"]}, "auto_examples": n["auto"], "full": full}
        cache[sname] = pc
    X, y, w = np.concatenate(Xs), np.concatenate(ys), np.concatenate(ws)
    npos, nneg = int((y[w >= 1] == 1).sum()), int((y[w >= 1] == 0).sum())
    if npos < 1 or nneg < 1:
        raise MarksError("mark both kinds: + on at least one object and − on background")
    clf = train(X, y, w, n_trees=n_trees)
    oob = float(clf.oob_score_) if getattr(clf, "oob_score", False) else None
    _mark_findings(sess, "ihc3d", list(by), npos, nneg, oob)
    out = []
    for n in names:
        st = sess.stacks[n]
        ch_n = sess._channel(st, channel)
        sp_n = st.spacing() or sp
        pc = cache.pop(n, None) or PixelClassifier(st.vol(ch_n), sp_n, d, scales, which, factors)
        pc.clf = clf
        prob_w = pc.probability()
        pc._F = None
        prob = upsample(prob_w, pc.factors, st.shape)
        if edges == "image":
            img_s = ndi.gaussian_filter(st.vol(ch_n), [max(0.5, (d / 12) / s) for s in sp_n])
            p_obj, th_obj = edge_map(prob_w, pc.factors, st.shape, img_s, th, d, sp_n), 1.0
            del img_s
        else:
            p_obj, th_obj = prob, th
        pl = {"ch": ch_n, "sp": sp_n, "units": "um" if st.spacing() is not None else units, "d": d, "d_src": d_src,
              "p": p_obj}
        labels, info = sess._seg_one(st, pl, th_obj, min_volume_um3, max_volume_um3, refine=False)
        del p_obj
        how = (f"pixel classifier trained on the scientist's marks, P(object) > {th:g}"
               + (", each object's edge at its own half-maximum" if edges == "image" else ""))
        r = sess._seg_summary(st, labels, pl, th, how, info)
        P = sess._P(st)
        _fix_provenance(sess.store, f"{P}/objects", "ihc3d_segment", "ihc3d_segment_marked")
        prov = {"tool": "ihc3d_segment_marked", "channel": ch_n, "probability_threshold": th, "start_from": start_from}
        c = counts.get(n)
        if c:
            sess.store.number(f"{P}/marked/marks_plus", c["marks"]["+"], "", f"+ marks painted on {n}", prov)
            sess.store.number(f"{P}/marked/marks_minus", c["marks"]["-"], "", f"− marks painted on {n}", prov)
            sess.store.number(f"{P}/marked/voxels_plus", c["marked_voxels"]["+"], "",
                              f"voxels (classifier grid) marked + on {n}", prov)
            sess.store.number(f"{P}/marked/voxels_minus", c["marked_voxels"]["-"], "",
                              f"voxels (classifier grid) marked − on {n}", prov)
        if oob is not None:
            sess.store.number(f"{P}/marked/oob_accuracy", oob, "", "out-of-bag accuracy of the classifier on the "
                              "marked voxels", prov)
        ldir = sess.store.run_dir / "labels3d"
        ldir.mkdir(exist_ok=True)
        np.savez_compressed(ldir / f"{st.name}_probability.npz",
                            probability=np.round(prob * 255).astype(np.uint8), spacing_um=np.array(sp_n))
        if sess.figures:
            full = c["full"] if c else {"+": np.zeros((0, 3), np.int64), "-": np.zeros((0, 3), np.int64)}
            _marks_figure(sess.store, f"{P}/fig/marked", f"{st.name}: P(object) from the marks, {r['count']} objects",
                          st.vol(ch_n), prob, labels, full, sp_n)
        r.update({"method": "marked", "marks": c["marks"] if c else None, "probability_threshold": th})
        out.append(r)
    sess._seg_cross_checks()
    sess._record("segment_marked", marks=mk, channel=channel, nucleus_diameter_um=nucleus_diameter_um,
                 nucleus_diameter_px=nucleus_diameter_px, probability_threshold=th, start_from=start_from,
                 scales=list(scales), features=list(which), min_volume_um3=min_volume_um3,
                 max_volume_um3=max_volume_um3, images=images, n_trees=n_trees, edges=edges)
    return {"stacks": out, "classifier": {
        "trained_on": list(by), "marks": len(mk), "marked_voxels": {"+": npos, "-": nneg},
        "oob_accuracy": None if oob is None else round(oob, 4), "trees": n_trees, "random_state": RANDOM_STATE,
        "n_features": len(feature_names(3, scales, which)), "scales_working_voxels": list(scales),
        "start_from": start_from, "edges": edges,
        "working_factors_zyx": list(factors), "diameter_um": round(d, 3), "diameter_source": d_src,
        "digest": marks_digest(mk)},
        "note": "objects from the probability map with the 3-D object stage (distance transform, h-maxima seeds, "
                "watershed, size filter); measure, positive calls and spots now use these labels"}


def segment_marked_2d(sess, marks, channel=None, nucleus_diameter_um=None, nucleus_diameter_px=None,
                      probability_threshold=0.5, start_from="none", scales=None, features=None, images=None,
                      n_trees=N_TREES, min_size_frac=0.25, edges="image"):
    """ihc (2-D): the same classifier on images; objects by the 2-D module's peaks and watershed, stored as the
    image's nuclei (ihc/<image>/nuclei/...), so positive cells, cell intensities and the rest use them."""
    from .ihc import IhcError, _nuclear_channel
    sess._need()
    if not sess.flatfield_decided:
        sess._flatfield(list(sess.images), sess.flatfield_mode, None, None, automatic=True)
    names = sess._images(images)
    th, start_from, scales, which, n_trees, edges = _settings(probability_threshold, start_from, scales, features,
                                                              n_trees, edges)
    mk = parse_marks(marks, 2)
    if not mk:
        raise MarksError("no marks: paint + on objects and − on background first")

    def resolve(t):
        try:
            return sess._images([t])[0]
        except (IhcError, KeyError, ValueError):
            raise MarksError(f"the marks were painted on image {t!r}, which is not loaded here (images: "
                             f"{list(sess.images)})") from None
    by = _group_marks(mk, resolve, list(sess.images))

    def chan(img):
        return sess._resolve_channel(img, channel or ("hematoxylin" if img.modality == "brightfield" else
                                                      "od" if img.modality == "grayscale" else _nuclear_channel(img)))

    def geom(img):
        ps = img.pixel_size_um
        return (ps, ps) if ps else (1.0, 1.0)
    first = sess.images[next(iter(by))]
    d_px, d_src = sess._diameter(first, chan(first), nucleus_diameter_um, nucleus_diameter_px)
    d_um = d_px * geom(first)[1]
    Xs, ys, ws, counts, cache, factors = [], [], [], {}, {}, None
    for name, ms in by.items():
        img = sess.images[name]
        sp = geom(img)
        if start_from == "automatic" and name not in sess.seg:
            raise MarksError(f"start_from='automatic' needs the automatic segmentation of {name} first (ihc_segment)")
        pc = PixelClassifier(sess.plane(img, chan(img)), sp, d_um, scales, which, factors)
        factors = pc.factors
        full = rasterize(ms, pc.full_shape, sp)
        mkw = {k: to_working(v, pc.factors) for k, v in full.items()}
        aut, near = _weak_examples(sess.seg[name]["labels"], pc, mkw) if start_from == "automatic" else (None, None)
        X, y, w, n = training_set(pc.F, mkw, aut, near)
        Xs.append(X)
        ys.append(y)
        ws.append(w)
        counts[name] = {"+": sum(m["label"] == "+" for m in ms), "-": sum(m["label"] == "-" for m in ms),
                        "pixels": {"+": n["pos"], "-": n["neg"]}}
        cache[name] = pc
    X, y, w = np.concatenate(Xs), np.concatenate(ys), np.concatenate(ws)
    npos, nneg = int((y[w >= 1] == 1).sum()), int((y[w >= 1] == 0).sum())
    if npos < 1 or nneg < 1:
        raise MarksError("mark both kinds: + on at least one object and − on background")
    clf = train(X, y, w, n_trees=n_trees)
    oob = float(clf.oob_score_) if getattr(clf, "oob_score", False) else None
    _mark_findings(sess, "ihc", list(by), npos, nneg, oob)
    out = []
    for name in names:
        img = sess.images[name]
        sp = geom(img)
        ch = chan(img)
        pc = cache.pop(name, None) or PixelClassifier(sess.plane(img, ch), sp, d_um, scales, which, factors)
        pc.clf = clf
        prob_w = pc.probability()
        prob = upsample(prob_w, pc.factors, pc.full_shape)
        dp = d_um / sp[1]
        if edges == "image":
            img_s = ndi.gaussian_filter(sess.plane(img, ch), max(0.7, dp / 12))
            labels = objects_2d(edge_map(prob_w, pc.factors, pc.full_shape, img_s, th, d_um, sp), dp, 1.0,
                                min_size_frac)
        else:
            labels = objects_2d(prob, dp, th, min_size_frac)
        r = sess._seg_summary(img, labels, ch, dp, d_src, th, "marked")
        _fix_provenance(sess.store, f"ihc/{img.name}/nuclei", "ihc_segment", "ihc_segment_marked")
        prov = {"tool": "ihc_segment_marked", "channel": ch, "probability_threshold": th, "start_from": start_from}
        if name in counts:
            sess.store.number(f"ihc/{img.name}/marked/marks_plus", counts[name]["+"], "", f"+ marks on {name}", prov)
            sess.store.number(f"ihc/{img.name}/marked/marks_minus", counts[name]["-"], "", f"− marks on {name}", prov)
        if oob is not None:
            sess.store.number(f"ihc/{img.name}/marked/oob_accuracy", oob, "", "out-of-bag accuracy of the classifier "
                              "on the marked pixels", prov)
        ldir = sess.store.run_dir / "labels2d"
        ldir.mkdir(exist_ok=True)
        np.savez_compressed(ldir / f"{img.name}.npz", labels=labels.astype(np.int32),
                            probability=np.round(prob * 255).astype(np.uint8))
        r.update({"trained_on": list(by), "marks": counts.get(name), "probability_threshold": th,
                  "start_from": start_from, "edges": edges})
        out.append(r)
    sess._seg_cross_checks()
    sess._record("segment_marked", marks=mk, channel=channel, nucleus_diameter_um=nucleus_diameter_um,
                 nucleus_diameter_px=nucleus_diameter_px, probability_threshold=th, start_from=start_from,
                 scales=list(scales), features=list(which), images=images, n_trees=n_trees,
                 min_size_frac=min_size_frac, edges=edges)
    return {"images": out, "classifier": {
        "trained_on": list(by), "marks": len(mk), "marked_pixels": {"+": npos, "-": nneg},
        "oob_accuracy": None if oob is None else round(oob, 4), "trees": n_trees, "random_state": RANDOM_STATE,
        "n_features": len(feature_names(2, scales, which)), "working_factors_yx": list(factors),
        "diameter_px": round(d_px, 2), "diameter_source": d_src, "digest": marks_digest(mk)}}
