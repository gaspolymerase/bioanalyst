"""Toon rendering: a 3D model drawn as a flat 2D picture (cel shading, "三渲二").

A scene is a set of spheres (atoms of a structure, or the samples of a body built from simple parts). It is rendered
once into buffers (depth, which part each pixel shows, smoothed normals), the buffers are cut into regions (a region
ends where the part changes or the depth jumps, which is where an illustrator draws a line), and each region is
traced into an SVG path: a flat fill, a shadow band in the same hue and an outline. The picture stays vector and
every part keeps its own colour, so a theme or a hand-picked colour recolours it like any other element.

Nothing here is drawn by hand: a new view is a new rotation, a new protein is a new structure file.
"""

from __future__ import annotations

import gzip
import itertools
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np


def available():
    """Whether the libraries the tracing needs (scipy, scikit-image) are installed."""
    try:
        import scipy.ndimage  # noqa: F401
        import skimage.measure  # noqa: F401
    except ImportError:
        return False
    return True


try:                                    # the rasteriser is a tight loop; numba makes it fast, numpy still works
    from numba import njit
except ImportError:                     # pragma: no cover
    def njit(*a, **k):
        return (lambda f: f) if not (a and callable(a[0])) else a[0]


# ------------------------------------------------------------------ structures

VDW = {"H": 1.1, "C": 1.7, "N": 1.55, "O": 1.52, "S": 1.8, "P": 1.8, "FE": 1.6, "MG": 1.4, "ZN": 1.4, "CA": 1.7}
WATER = {"HOH", "WAT", "DOD"}
NUCLEIC = {"DA", "DC", "DG", "DT", "DU", "A", "C", "G", "U", "T"}


@dataclass
class Structure:
    xyz: np.ndarray                     # (n, 3) in ångström
    radius: np.ndarray                  # (n,)
    chain: np.ndarray                   # (n,) chain id per atom
    kind: np.ndarray                    # (n,) "protein" | "nucleic" | "ligand"
    resseq: np.ndarray                  # (n,) residue number
    entity: dict = field(default_factory=dict)      # chain -> entity number (identical chains share one)
    names: dict = field(default_factory=dict)       # entity -> molecule name from the header
    title: str = ""


def read_pdb(path_or_text, *, waters=False, hydrogens=False, model=1) -> Structure:
    """Atoms from a PDB file (plain or .gz) or its text; the first model only, waters and hydrogens left out."""
    if isinstance(path_or_text, (str, Path)) and "\n" not in str(path_or_text):
        p = Path(path_or_text)
        if p.suffix == ".gz":
            with gzip.open(p, "rt", errors="replace") as fh:
                raw = fh.read()
        else:
            raw = p.read_text(errors="replace")
    else:
        raw = str(path_or_text)
    xyz, rad, ch, kind, res = [], [], [], [], []
    entity, names, title, mol, cur_model = {}, {}, [], None, 1
    for line in raw.splitlines():
        rec = line[:6]
        if rec == "TITLE ":
            title.append(line[10:80].strip())
        elif rec == "COMPND":
            t = line[10:80].strip()
            if t.startswith("MOL_ID:"):
                mol = int(t.split(":")[1].strip(" ;") or 0)
            elif t.startswith("MOLECULE:") and mol is not None:
                names[mol] = t.split(":", 1)[1].strip(" ;")
            elif t.startswith("CHAIN:") and mol is not None:
                for c in t.split(":", 1)[1].replace(";", "").split(","):
                    entity[c.strip()] = mol
        elif rec == "MODEL ":
            cur_model = int(line[10:14] or 1)
        elif rec in ("ATOM  ", "HETATM") and cur_model == model:
            resn = line[17:20].strip()
            if resn in WATER and not waters:
                continue
            el = (line[76:78].strip() or line[12:14].strip().lstrip("0123456789")).upper()
            if el == "H" and not hydrogens:
                continue
            try:
                xyz.append((float(line[30:38]), float(line[38:46]), float(line[46:54])))
            except ValueError:
                continue
            rad.append(VDW.get(el, 1.7))
            ch.append(line[21] or "A")
            kind.append("nucleic" if resn in NUCLEIC else "protein" if rec == "ATOM  " else "ligand")
            res.append(int(line[22:26]) if line[22:26].strip().lstrip("-").isdigit() else 0)
    if not xyz:
        raise ValueError("no atoms in the structure")
    return Structure(np.array(xyz, float), np.array(rad, float), np.array(ch), np.array(kind), np.array(res),
                     entity, names, " ".join(title).strip())


def coarse(st: Structure, per="residue", radius=None) -> Structure:
    """One sphere per residue (at its centre), for a smoother, larger-grained look."""
    key = [f"{c}|{r}|{k}" for c, r, k in zip(st.chain, st.resseq, st.kind)]
    order, inv = np.unique(key, return_inverse=True)
    n = len(order)
    xyz = np.zeros((n, 3))
    np.add.at(xyz, inv, st.xyz)
    cnt = np.bincount(inv, minlength=n)[:, None]
    xyz /= cnt
    first = np.zeros(n, int)
    first[inv[::-1]] = np.arange(len(inv))[::-1]
    r = np.full(n, radius or 3.0)
    r[st.kind[first] == "ligand"] = (radius or 3.0) * 0.8
    return Structure(xyz, r, st.chain[first], st.kind[first], st.resseq[first], st.entity, st.names, st.title)


# ------------------------------------------------------------------ views

def _rot(yaw=0.0, pitch=0.0, roll=0.0):
    a, b, c = (math.radians(v) for v in (yaw, pitch, roll))
    ry = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    rx = np.array([[1, 0, 0], [0, math.cos(b), -math.sin(b)], [0, math.sin(b), math.cos(b)]])
    rz = np.array([[math.cos(c), -math.sin(c), 0], [math.sin(c), math.cos(c), 0], [0, 0, 1]])
    return rz @ rx @ ry


def symmetry_axis(st: Structure):
    """For a ring or a trimer of identical chains (3 or more of one entity): the axis through the ring, as the
    normal of the plane through the chains' centres. None when there is no such ring."""
    groups = {}
    for c in dict.fromkeys(st.chain.tolist()):
        m = (st.chain == c) & (st.kind != "ligand")
        if m.sum() > 50:
            groups.setdefault(st.entity.get(c, c), []).append(st.xyz[m].mean(0))
    best = max(groups.values(), key=len, default=[])
    if len(best) < 3:
        return None
    # an object with a 3-fold or higher axis has two equal principal moments; the axis is the odd one out
    c = st.xyz - st.xyz.mean(0)
    w, v = np.linalg.eigh(np.cov(c.T))
    k = 0 if (w[2] - w[1]) < (w[1] - w[0]) else 2
    ax = v[:, k]
    third = ((c @ ax) ** 3).mean()
    return ax if third >= 0 else -ax                    # the heavier, wider end down


def _up_rotation(axis, xyz):
    """A rotation that puts `axis` up the page (y) and the model's widest remaining direction across it."""
    y = axis / np.linalg.norm(axis)
    c = xyz - xyz.mean(0)
    flat = c - np.outer(c @ y, y)
    _w, v = np.linalg.eigh(np.cov(flat.T))
    x = v[:, -1] - (v[:, -1] @ y) * y
    x /= np.linalg.norm(x)
    z = np.cross(x, y)
    return np.array([x, y, z])


def principal(xyz):
    """A rotation that lays the longest axis of the model across the page and the shortest into it."""
    c = xyz - xyz.mean(0)
    _w, v = np.linalg.eigh(np.cov(c.T))
    v = v[:, ::-1]
    if np.linalg.det(v) < 0:
        v[:, 2] *= -1
    return v.T


# ------------------------------------------------------------------ rasteriser

@njit(cache=True)
def _raster(px, py, pz, pr, W, H):
    depth = np.full((H, W), -1e9)
    idx = np.full((H, W), -1, np.int64)
    for i in range(px.shape[0]):
        r = pr[i]
        r2 = r * r
        x0, x1 = max(int(px[i] - r), 0), min(int(px[i] + r) + 1, W)
        y0, y1 = max(int(py[i] - r), 0), min(int(py[i] + r) + 1, H)
        for y in range(y0, y1):
            dy = y + 0.5 - py[i]
            for x in range(x0, x1):
                dx = x + 0.5 - px[i]
                d2 = dx * dx + dy * dy
                if d2 < r2:
                    z = pz[i] + math.sqrt(r2 - d2)
                    if z > depth[y, x]:
                        depth[y, x] = z
                        idx[y, x] = i
    return depth, idx


@njit(cache=True)
def _components(part, depth, jump, H, W):
    """Label regions: neighbours join when they show the same part and their depths are within `jump`."""
    lab = np.full((H, W), -1, np.int64)
    stack = np.empty(H * W, np.int64)
    n = 0
    for y0 in range(H):
        for x0 in range(W):
            if part[y0, x0] < 0 or lab[y0, x0] >= 0:
                continue
            lab[y0, x0] = n
            top = 0
            stack[0] = y0 * W + x0
            while top >= 0:
                k = stack[top]
                top -= 1
                y, x = k // W, k % W
                for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    yy, xx = y + dy, x + dx
                    if 0 <= yy < H and 0 <= xx < W and lab[yy, xx] < 0 and part[yy, xx] == part[y, x] \
                            and abs(depth[yy, xx] - depth[y, x]) < jump:
                        lab[yy, xx] = n
                        top += 1
                        stack[top] = yy * W + xx
            n += 1
    return lab, n


@dataclass
class Buffers:
    depth: np.ndarray
    part: np.ndarray                    # part index per pixel, -1 for background
    light: np.ndarray                   # n·l from smoothed normals, -1..1
    scale: float                        # pixels per model unit
    parts: list                         # part names, by index
    curv: np.ndarray = None             # the surface's smaller principal curvature (1 / model unit; < 0 concave)
    view: tuple = None                  # (camera rotation, x0, y0, step): model point -> pixel, for strokes


def render_buffers(xyz, radius, part_of, parts, *, rotation=None, size=640, pad=8, light=(-0.45, 0.6, 0.66),
                   smooth=2.2) -> Buffers:
    """Project spheres (model units) into buffers `size` pixels across the longer side."""
    R = rotation if rotation is not None else np.eye(3)
    p = (xyz - xyz.mean(0)) @ R.T
    lo = (p[:, :2] - radius[:, None]).min(0)
    hi = (p[:, :2] + radius[:, None]).max(0)
    s = (size - 2 * pad) / max(hi - lo)
    W = math.ceil((hi[0] - lo[0]) * s) + 2 * pad
    H = math.ceil((hi[1] - lo[1]) * s) + 2 * pad
    px = (p[:, 0] - lo[0]) * s + pad
    py = (hi[1] - p[:, 1]) * s + pad                       # y down on the page
    depth, idx = _raster(px, py, p[:, 2] * s, radius * s, W, H)
    part = np.where(idx >= 0, part_of[np.maximum(idx, 0)], -1)
    # shading from a smoothed depth: one shadow band over the whole form, not a crescent on every atom
    from scipy import ndimage as ndi
    bg = idx < 0
    d = np.where(bg, np.nan, depth)
    fill = np.nanmin(d) if np.isfinite(np.nanmin(d)) else 0.0
    d = np.where(bg, fill - 4 * s, d)
    ds = ndi.gaussian_filter(d, smooth * s / 2 + 1)
    gy, gx = np.gradient(ds)
    n = np.dstack([-gx, gy, np.ones_like(ds)])
    n /= np.linalg.norm(n, axis=2, keepdims=True)
    lv = np.array(light, float)
    lv /= np.linalg.norm(lv)
    lit = np.where(bg, -1, n @ lv)
    return Buffers(depth, part, lit, s, list(parts))



def cast_shadow(xyz, radius, *, rotation=None, size=640, pad=8, light=(-0.45, 0.6, 0.66), bias=1.2, soft=1.2):
    """Where the key light cannot reach, in the same frame as render_buffers: the spheres are drawn a second time
    as seen from the light, and a pixel whose surface point lies behind that light-side depth is in shadow (another
    part of the molecule is in the way). 0 lit .. 1 shaded, softened at the edge."""
    from scipy import ndimage as ndi
    R = rotation if rotation is not None else np.eye(3)
    p = (xyz - xyz.mean(0)) @ R.T
    lo = (p[:, :2] - radius[:, None]).min(0)
    hi = (p[:, :2] + radius[:, None]).max(0)
    s = (size - 2 * pad) / max(hi - lo)
    W = math.ceil((hi[0] - lo[0]) * s) + 2 * pad
    H = math.ceil((hi[1] - lo[1]) * s) + 2 * pad
    depth, idx = _raster((p[:, 0] - lo[0]) * s + pad, (hi[1] - p[:, 1]) * s + pad, p[:, 2] * s, radius * s, W, H)
    obj = idx >= 0
    yy, xx = np.mgrid[:H, :W]
    pts = np.dstack([(xx - pad) / s + lo[0], hi[1] - (yy - pad) / s, depth / s])[obj]
    z = np.array(light, float)
    z /= np.linalg.norm(z)
    x = np.cross([0.0, 1.0, 0.0], z)
    x = x / np.linalg.norm(x) if np.linalg.norm(x) > 1e-6 else np.array([1.0, 0.0, 0.0])
    L = np.array([x, np.cross(z, x), z])
    ql, qp = p @ L.T, pts @ L.T
    l_lo = (ql[:, :2] - radius[:, None]).min(0)
    l_hi = (ql[:, :2] + radius[:, None]).max(0)
    LW = math.ceil((l_hi[0] - l_lo[0]) * s) + 4
    LH = math.ceil((l_hi[1] - l_lo[1]) * s) + 4
    ld, _ = _raster((ql[:, 0] - l_lo[0]) * s + 2, (l_hi[1] - ql[:, 1]) * s + 2, ql[:, 2] * s, radius * s, LW, LH)
    u = np.clip(((qp[:, 0] - l_lo[0]) * s + 2).astype(int), 0, LW - 1)
    v = np.clip(((l_hi[1] - qp[:, 1]) * s + 2).astype(int), 0, LH - 1)
    sh = np.zeros((H, W))
    sh[obj] = qp[:, 2] * s < ld[v, u] - bias * s
    sh = ndi.gaussian_filter(sh, soft * s / 2 + 0.6)
    return np.where(obj, sh, 0.0)


# ------------------------------------------------------------------ tracing

def _trace(mask, sigma=0.9, tol=0.6, min_area=6.0):
    """A boolean mask -> one SVG path string of smooth closed contours (holes kept with evenodd)."""
    from scipy import ndimage as ndi
    from skimage import measure
    m = np.pad(mask.astype(float), 2)
    if sigma:
        m = ndi.gaussian_filter(m, sigma)
    out = []
    for c in measure.find_contours(m, 0.5):
        if len(c) < 4:
            continue
        a = 0.5 * abs(np.dot(c[:, 0], np.roll(c[:, 1], 1)) - np.dot(c[:, 1], np.roll(c[:, 0], 1)))
        if a < min_area:
            continue
        c = measure.approximate_polygon(c, tol)
        pts = c[:, ::-1] - 2                               # (x, y), undo the padding
        out.append(_smooth_path(pts))
    return " ".join(out)


def _smooth_path(pts):
    """Closed Catmull-Rom through the points, as cubic Béziers."""
    if np.allclose(pts[0], pts[-1]):
        pts = pts[:-1]
    n = len(pts)
    if n < 3:
        return ""
    f = lambda v: f"{v[0]:.1f},{v[1]:.1f}"                
    seg = [f"M{f(pts[0])}"]
    for i in range(n):
        p0, p1, p2, p3 = pts[i - 1], pts[i], pts[(i + 1) % n], pts[(i + 2) % n]
        c1 = p1 + (p2 - p0) / 6
        c2 = p2 - (p3 - p1) / 6
        seg.append(f"C{f(c1)} {f(c2)} {f(p2)}")
    return "".join(seg) + "Z"


@dataclass
class Region:
    part: int
    depth: float
    area: int
    fill: str                            # path of the region
    shadow: str                          # path of its shadow band ("" when it has none)
    deep: str = ""                       # path of its deepest shade: tucked in behind something, or in a crevice
    lit: str = ""                        # path of its lit face (the brightest tone), when tones are banded


def occlusion(buf: Buffers, radius=None, bias=0.5, smooth=None, scales=(0.5, 1.0)):
    """How tucked in each pixel of the surface is (0 open .. 1 shut in), from the depth map alone: across each of a
    few directions, how far the surface on both sides stands in front of it (a smooth convex face counts nothing,
    since one side falls away). A crevice, a fold, and the strip of a part just behind another's edge come out shut
    in; a face turned to the viewer, and every outer rim, come out open."""
    from scipy import ndimage as ndi
    obj = buf.part >= 0
    H, W = obj.shape
    r = radius or max(4.0, 0.03 * max(H, W))
    if not obj.any():
        return np.zeros((H, W))
    floor = float(buf.depth[obj].min())
    d = np.where(obj, buf.depth, floor - 3 * r)             # the background lies far behind (open)
    d = ndi.gaussian_filter(d, smooth if smooth is not None else max(1.0, 0.25 * r))
    acc = np.zeros_like(d)
    n = 0
    for sc in scales:
        rad = sc * r
        for a in np.linspace(0, np.pi, 6, endpoint=False):
            dx, dy = round(rad * np.cos(a)), round(rad * np.sin(a))
            qp = np.roll(np.roll(d, dy, 0), dx, 1)
            qm = np.roll(np.roll(d, -dy, 0), -dx, 1)
            both = np.minimum(qp, qm) - d                   # both sides in front: a valley across this direction
            one = np.maximum(qp, qm) - d                    # one side far in front: just behind an edge
            v = np.maximum(np.clip((both - bias) / rad, 0, 1), 0.6 * np.clip((one - 2 * bias) / (2.5 * rad), 0, 1)
                           * (np.minimum(qp, qm) > d - 0.6 * rad))
            acc += v
            n += 1
    ao = ndi.gaussian_filter(acc / n, 1.0) * 2.2
    return np.where(obj, np.clip(ao, 0, 1), 0.0)


def regions(buf: Buffers, *, jump=None, shadow_at=0.18, min_px=None, ao=None, deep_at=0.3, lit_at=None) -> list[Region]:
    """Cut the buffers into regions, back to front. `jump`: a depth step (model units) that draws a line. ao: an
    occlusion map (occlusion()); where it passes deep_at the region gets its deepest shade. lit_at: the light above
    which a region gets its lit tone."""
    H, W = buf.depth.shape
    j = (jump if jump is not None else 3.0) * buf.scale
    lab, n = _components(buf.part, buf.depth, j, H, W)
    min_px = min_px if min_px is not None else max(12, int(H * W / 6000))
    from scipy import ndimage as ndi
    idx = np.arange(n)
    area = ndi.sum(np.ones_like(lab), lab, idx)
    mean_d = ndi.mean(buf.depth, lab, idx)
    objs = ndi.find_objects(lab + 1)
    out = []
    for k in np.argsort(mean_d):
        if area[k] < min_px or objs[k] is None:
            continue
        sl = objs[k]
        sub = lab[sl] == k
        y0, x0 = sl[0].start, sl[1].start
        fill = _shift(_trace(sub), x0, y0)
        if not fill:
            continue
        sh = sub & (buf.light[sl] < shadow_at)
        shadow = _shift(_trace(sh, sigma=1.6, min_area=min_px * 0.6), x0, y0) if sh.sum() > min_px else ""
        deep = lit = ""
        if ao is not None:
            dm = sub & (ao[sl] > deep_at)
            deep = _shift(_trace(dm, sigma=1.8, min_area=min_px * 1.2), x0, y0) if dm.sum() > min_px else ""
        if lit_at is not None:
            lm = sub & (buf.light[sl] > lit_at)
            lit = _shift(_trace(lm, sigma=1.8, min_area=min_px * 0.6), x0, y0) if lm.sum() > min_px else ""
        part = int(buf.part[sl][sub][0])
        out.append(Region(part, float(mean_d[k]), int(area[k]), fill, shadow, deep, lit))
    return out


def _shift(d, dx, dy):
    if not d or (dx == 0 and dy == 0):
        return d
    import re

    def mv(m):
        return f"{float(m.group(1)) + dx:.1f},{float(m.group(2)) + dy:.1f}"
    return re.sub(r"(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)", mv, d)


def creases(buf: Buffers, *, reach=4.0, depth=1.0, width=None, min_px=None, grain=0.0, rim=0.0, radius=None):
    """Concave folds as ink: valleys of the surface (it curves up on both sides across them, measured at the scale of
    `reach` model units, deeper than `depth`), a fold, a groove, a neck, or the far side of an overlap. One line runs
    down each fold, thicker where it is deeper; each part's folds come back as one path in its line colour."""
    from scipy import ndimage as ndi
    obj = buf.part >= 0
    if not obj.any():
        return []
    sig = max(reach * buf.scale, 1.0)
    # beyond the silhouette the surface is taken to fall away, so a rim that curves away reads as convex (no line)
    # and only true folds read as concave; the far side of an overlap reads as concave, which thickens its line
    far = buf.depth[obj].min() - 2 * sig
    d = np.where(obj, buf.depth, far)
    if grain:                                                           # smooth away bumps smaller than a fold
        d = ndi.gaussian_filter(d, grain * buf.scale)
    # a valley: the surface curves up on both sides across it, whatever it does along it (a neck between a convex
    # head and a convex body is still a valley); the larger Hessian eigenvalue, scaled by sigma², is in depth units
    from skimage.feature import hessian_matrix, hessian_matrix_eigvals
    lam = hessian_matrix_eigvals(hessian_matrix(d, sigma=sig, order="rc", use_gaussian_derivatives=True))[0]
    cav = np.where(obj, lam * sig * sig, 0.0)
    t = depth * buf.scale
    if radius and buf.curv is not None:                 # a body: its own surface curvature, no guessing from depth
        cav = np.where(obj, -np.nan_to_num(buf.curv, nan=0.0), 0.0)
        t = 1.0 / radius
    mask = obj & (cav > t)
    mask &= ndi.binary_erosion(obj, iterations=max(2, int(rim * sig)))  # the silhouette has its own line
    # one line down the middle of each fold, thicker where the fold is deeper (a hand-drawn line swells and tapers)
    from skimage.morphology import remove_small_objects, skeletonize
    skel = skeletonize(mask)
    skel = remove_small_objects(skel, max_size=max(4, int(sig * 0.8)), connectivity=2)
    if not skel.any():
        return []
    w0 = width or max(1.3, buf.depth.shape[1] / 400)
    dist, (iy, ix) = ndi.distance_transform_edt(~skel, return_indices=True)
    strength = np.clip(cav[iy, ix] / t - 1.0, 0.0, 1.5)
    mask = obj & (dist <= w0 * (0.75 + 0.45 * strength))
    min_px = min_px if min_px is not None else max(8, int(buf.depth.size / 20000))
    out = []
    for k in range(len(buf.parts)):
        m = mask & (buf.part == k)
        if m.sum() < min_px:
            continue
        path = _trace(m, sigma=0.8, tol=0.5, min_area=min_px)
        if path:
            out.append((k, path))
    return out


def silhouette(buf: Buffers):
    return _trace(buf.part >= 0, sigma=1.0)


# ------------------------------------------------------------------ colours and SVG

def tones(hexc, dark_bg=False):
    """(fill, shadow, line) for a part colour: the shadow in the same hue, the line a deep ink of it."""
    from . import styles as S
    L, C, h = S.to_oklch(hexc)
    shadow = S.from_oklch(max(L - 0.075, 0.25), min(C * 1.1, C + 0.02), h)
    line = S.from_oklch(min(0.32, L - 0.35), min(C, 0.06), h)
    return hexc, shadow, line


def soften(hexc, L=0.8):
    """The same hue at lightness L (chroma kept within reach of the lighter tone): flat fills, not saturated ones."""
    from . import styles as S
    l0, C, h = S.to_oklch(hexc)
    return S.from_oklch(max(L, l0) if l0 > 0.9 else L, min(C, 0.03 + 0.5 * C) if L > 0.85 else C * 0.85, h)


SHADES = ("ink", "soft", "occlusion", "bands", "lit")


def edge_tone(hexc, L=None):
    """The outline of a part: a deep tone of its own hue rather than black."""
    from . import styles as S
    l0, C, h = S.to_oklch(hexc)
    return S.from_oklch(L if L is not None else max(0.3, min(0.46, l0 - 0.36)), min(C * 1.2 + 0.015, 0.09), h)


def _shade_group(buf, regs, colors, *, shade, outline_w, haze, folds, edge_l=None, gid="toon"):
    """Light and shade without inner lines: each part outlined in a deep tone of its own colour (strokes laid under
    every fill, so only their outer half shows, along the silhouette); inside, flat tones: the fill, a shadow band,
    and with "occlusion" a deeper tone where the surface is tucked in (behind another part, in a crevice), with
    "bands" also a lit tone; folds become soft shade, not ink."""
    from . import styles as S
    zs = [r.depth for r in regs] or [0]
    z0, z1 = min(zs), max(zs)
    under, parts = [], []
    for r in regs:
        name = buf.parts[r.part]
        base = colors[r.part % len(colors)] if isinstance(colors, list) else colors.get(name, "#999999")
        if haze and z1 > z0:
            t = (z1 - r.depth) / (z1 - z0)
            L, C, h = S.to_oklch(base)
            base = S.from_oklch(L + haze * t * (1 - L), C * (1 - 0.5 * haze * t), h)
        L, C, h = S.to_oklch(base)
        sh = S.from_oklch(max(L - 0.085, 0.25), min(C * 1.12, C + 0.02), h)
        dp = S.from_oklch(max(L - 0.18, 0.22), min(C * 1.2, C + 0.03), h)
        hi = S.from_oklch(min(L + 0.06, 0.97), C * 0.85, h)
        eg = edge_tone(base, edge_l)
        under.append(f'<path data-part="{name}" data-tone="outline" d="{r.fill}" fill="{eg}" stroke="{eg}" '
                     f'stroke-width="{outline_w * 2:.2f}" stroke-linejoin="round"/>')
        parts.append(f'<path data-part="{name}" d="{r.fill}" fill="{base}" stroke="none"/>')
        if shade == "bands" and r.lit:
            parts.append(f'<path data-part="{name}" data-tone="lit" d="{r.lit}" fill="{hi}" stroke="none"/>')
        if r.shadow:
            parts.append(f'<path data-part="{name}" data-tone="shadow" d="{r.shadow}" fill="{sh}" stroke="none"/>')
        if r.deep and shade in ("occlusion", "bands", "lit"):
            parts.append(f'<path data-part="{name}" data-tone="deep" d="{r.deep}" fill="{dp}" stroke="none"/>')
    for k, path in folds:                            # folds as a soft shade of the part, not a line
        name = buf.parts[k]
        base = colors[k % len(colors)] if isinstance(colors, list) else colors.get(name, "#999999")
        L, C, h = S.to_oklch(base)
        parts.append(f'<path data-part="{name}" data-tone="fold" d="{path}" '
                     f'fill="{S.from_oklch(max(L - 0.2, 0.22), min(C * 1.2, C + 0.03), h)}" fill-opacity="0.8" '
                     f'stroke="none"/>')
    return f'<g id="{gid}">' + "".join(under) + "".join(parts) + "</g>"


def svg_group(buf, regs, colors, *, line_w=1.1, outline_w=2.2, outline=None, haze=0.0, ink=None, gid="toon",
              crack="#6B6870", folds=(), shade="ink", edge_l=None):
    """The regions as an SVG <g>: per part a <g data-part=...> is not kept (regions interleave in depth), so each
    path carries data-part; a recolour finds them by it. shade: "ink" (lines between regions and down folds),
    or "soft", "occlusion", "bands" (light and shade in flat tones, outlined in each part's own deep tone)."""
    from . import styles as S
    if shade != "ink":
        return _shade_group(buf, regs, colors, shade=shade, outline_w=outline_w, haze=haze, folds=folds,
                            edge_l=edge_l, gid=gid)
    zs = [r.depth for r in regs] or [0]
    z0, z1 = min(zs), max(zs)
    parts = []
    for r in regs:
        base = colors[r.part % len(colors)] if isinstance(colors, list) else colors.get(buf.parts[r.part], "#999999")
        if haze and z1 > z0:                         # farther regions a little paler (depth cue)
            t = (z1 - r.depth) / (z1 - z0)
            L, C, h = S.to_oklch(base)
            base = S.from_oklch(L + haze * t * (1 - L), C * (1 - 0.5 * haze * t), h)
        f, sh, ln = tones(base)
        ln = ink or ln
        name = buf.parts[r.part]
        parts.append(f'<path data-part="{name}" d="{r.fill}" fill="{f}" stroke="none"/>')
        if r.shadow:
            parts.append(f'<path data-part="{name}" data-tone="shadow" d="{r.shadow}" fill="{sh}" stroke="none"/>')
        parts.append(f'<path data-part="{name}" data-tone="line" d="{r.fill}" fill="none" stroke="{ln}" '
                     f'stroke-width="{line_w}" stroke-linejoin="round"/>')
    for k, path in folds:                            # concave folds, in the part's own line colour
        base = colors[k % len(colors)] if isinstance(colors, list) else colors.get(buf.parts[k], "#999999")
        parts.append(f'<path data-part="{buf.parts[k]}" data-tone="fold" d="{path}" fill="{ink or tones(base)[2]}" '
                     f'stroke="none"/>')
    sil = silhouette(buf)
    oc = outline or ink or "#2B2B33"
    under = f'<path d="{sil}" fill="{crack or oc}" stroke="none"/>'          # plugs hairline cracks between regions
    over = f'<path data-tone="outline" d="{sil}" fill="none" stroke="{oc}" stroke-width="{outline_w}" ' \
           f'stroke-linejoin="round"/>'
    return f'<g id="{gid}">' + under + "".join(parts) + over + "</g>"


def svg(buf, body, *, bg=None):
    H, W = buf.depth.shape
    b = f'<rect width="{W}" height="{H}" fill="{bg}"/>' if bg else ""
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">{b}{body}</svg>'


# ------------------------------------------------------------------ one call for a structure

def structure_parts(st: Structure, by="entity"):
    """Part names and the part of each atom: by entity (identical chains share a colour), chain, or kind."""
    if by == "chain":                                   # a chain of only hetero groups (glycans) is drawn as ligand
        lig = {c for c in set(st.chain.tolist()) if (st.kind[st.chain == c] == "ligand").all()}
        key = np.array(["ligand" if (k == "ligand" or c in lig) else c for c, k in zip(st.chain, st.kind)])
        names = sorted(set(key.tolist()), key=lambda n: (n == "ligand", n))
    elif by == "kind":
        names = [k for k in ("protein", "nucleic", "ligand") if (st.kind == k).any()]
        key = st.kind
    else:
        lab = np.array([("ligand" if k == "ligand" else f"e{st.entity.get(c, c)}") for c, k in zip(st.chain, st.kind)])
        names = sorted(set(lab.tolist()), key=lambda n: (n == "ligand", len(n), n))
        key = lab
    pos = {n: i for i, n in enumerate(names)}
    return names, np.array([pos[k] for k in key.tolist()])


def draw_structure(st: Structure, colors, *, by="entity", detail="atoms", yaw=0.0, pitch=0.0, roll=0.0, upright=False,
                   size=640, jump=None, haze=0.25, ink=None, line_w=None, bg=None, fill_l=0.8, folds=1.0,
                   shade="ink", group=False):
    """A structure as a toon SVG. detail: "atoms" (every atom, the illustrator's molecular look), "residues"
    (one sphere per residue, smoother), "blob" (larger spheres, the softest)."""
    if detail == "residues":
        st = coarse(st, radius=3.2)
    elif detail == "blob":
        st = coarse(st, radius=4.6)
    names, part_of = structure_parts(st, by)
    R = principal(st.xyz)
    if upright:                                         # the symmetry axis (or else the long axis) up the page
        ax = symmetry_axis(st)
        R = _up_rotation(ax, st.xyz) if ax is not None else _rot(0, 0, 90) @ R
    R = _rot(yaw, pitch, roll) @ R
    buf = render_buffers(st.xyz, st.radius, part_of, names, rotation=R, size=size,
                         smooth={"atoms": 2.5, "residues": 3.5, "blob": 5.0}[detail])
    jump = jump if jump is not None else {"atoms": 4.0, "residues": 6.0, "blob": 8.0}[detail]
    if shade == "lit":                                   # the key light's cast shadow joins the shadow band
        buf.light = np.where(cast_shadow(st.xyz, st.radius, rotation=R, size=size) > 0.5, -1.0, buf.light)
    ao = occlusion(buf) if shade in ("occlusion", "bands", "lit") else None
    regs = regions(buf, jump=jump, ao=ao, lit_at=0.62 if shade == "bands" else None,
                   shadow_at=0.12 if shade == "lit" else 0.18)
    if isinstance(colors, dict):
        cols = dict(colors)
    else:
        cols = {n: colors[i % len(colors)] for i, n in enumerate(names)}
    if fill_l:
        cols = {n: soften(c, fill_l) for n, c in cols.items()}
    lw = line_w or max(0.7, size / 700)
    fl = creases(buf, reach={"atoms": 4.0, "residues": 5.0, "blob": 7.0}[detail],
                 depth={"atoms": 7.5, "residues": 9.0, "blob": 11.0}[detail] / folds,
                 grain={"atoms": 1.0, "residues": 2.0, "blob": 2.5}[detail], rim=0.5) if folds and ao is None else ()
    body = svg_group(buf, regs, cols, line_w=lw, outline_w=lw * (2 if shade == "ink" else 1.4), haze=haze, ink=ink,
                     folds=fl, shade=shade)
    if group:                                           # the drawing alone, and its size in pixels, to place
        H, W = buf.depth.shape
        return body, W, H, names
    return svg(buf, body, bg=bg), names


# ------------------------------------------------------------------ bodies built from simple parts (signed distances)
#
# A body is a list of parts: ellipsoids and round cones (a tube whose radius goes from r1 to r2), blended into one
# smooth surface. It is ray-marched straight into the same buffers as a structure, so the same regions, shading and
# lines apply. A pose moves the parts; a view turns the camera. Props round a body (a frame, a syringe, a tube) use
# two more kinds with flat faces and sharp edges: a box (a=centre, b=half sizes, rot, r1 = how round its edges are)
# and a cylinder (a flat-ended tube from a to b, radius r1 at a and r2 at b).
#
# A part with sub=True is carved out of everything listed before it (a lumen out of a shell, a wedge out of a cell
# to show its inside); the face it leaves belongs to that part. HALF is the region on the inner side of one to three
# planes through a corner (a slab, a wedge, an octant): carved out, it cuts a body open with flat faces.

ELL, CONE, BOX, CYL, HALF = 0, 1, 2, 3, 4


@dataclass
class Part:
    kind: int
    part: str
    a: tuple                            # ellipsoid, box: centre; cone, cylinder: start
    b: tuple                            # ellipsoid: radii; box: half sizes; cone, cylinder: end
    r1: float = 0.0                     # box: the rounding of its edges
    r2: float = 0.0
    rot: tuple = (0.0, 0.0, 0.0)        # ellipsoid, box: yaw, pitch, roll in degrees
    k: float = 4.0                      # how softly it blends into what it touches (model units)
    round: float = 0.0                  # cylinder: how round the rims of its flat ends are
    sub: bool = False                   # carved out of the parts before it, not added


def half(part, corner, *normals, k=1e-3):
    """A cut: the region where every normal points away from the corner plane (n . (p - corner) > 0), carved out
    of the parts listed before it. One normal is a slab, two a wedge, three an octant."""
    flat = tuple(float(v) for n in normals for v in (np.asarray(n, float) / np.linalg.norm(n)))
    return Part(HALF, part, tuple(float(v) for v in corner), flat, k=k, sub=True)


def _rot_xyz(yaw, pitch, roll):
    """Rotation of a part: yaw about y (up), pitch about z (nose up), roll about x (the long axis)."""
    a, b, c = (math.radians(v) for v in (yaw, pitch, roll))
    ry = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    rz = np.array([[math.cos(b), -math.sin(b), 0], [math.sin(b), math.cos(b), 0], [0, 0, 1]])
    rx = np.array([[1, 0, 0], [0, math.cos(c), -math.sin(c)], [0, math.sin(c), math.cos(c)]])
    return ry @ rz @ rx


@njit(cache=True)
def _sd_prim(k, P, x, y, z):
    if k == 2:                                           # a box with rounded edges, in its own axes
        qx, qy, qz = x - P[0], y - P[1], z - P[2]
        r = P[15]
        bx = abs(P[6] * qx + P[9] * qy + P[12] * qz) - (P[3] - r)
        by = abs(P[7] * qx + P[10] * qy + P[13] * qz) - (P[4] - r)
        bz = abs(P[8] * qx + P[11] * qy + P[14] * qz) - (P[5] - r)
        ox, oy, oz = max(bx, 0.0), max(by, 0.0), max(bz, 0.0)
        return math.sqrt(ox * ox + oy * oy + oz * oz) + min(max(bx, max(by, bz)), 0.0) - r
    if k == 3:                                           # a cylinder (a cone's frustum) with flat ends
        rr = P[8]                                        # its rims rounded: the core shrunk by rr, then grown
        bax, bay, baz = P[3] - P[0], P[4] - P[1], P[5] - P[2]
        ln = math.sqrt(bax * bax + bay * bay + baz * baz) + 1e-12
        ux, uy, uz = bax / ln, bay / ln, baz / ln
        ax_, ay_, az_ = P[0] + ux * rr, P[1] + uy * rr, P[2] + uz * rr
        bax, bay, baz = bax - 2 * ux * rr, bay - 2 * uy * rr, baz - 2 * uz * rr
        pax, pay, paz = x - ax_, y - ay_, z - az_
        ra, rb = P[6] - rr, P[7] - rr
        baba = bax * bax + bay * bay + baz * baz
        if baba < 1e-9:
            return math.sqrt(pax * pax + pay * pay + paz * paz) - ra - rr
        papa = pax * pax + pay * pay + paz * paz
        paba = (pax * bax + pay * bay + paz * baz) / baba
        xx = math.sqrt(max(papa - paba * paba * baba, 0.0))
        cax = max(0.0, xx - (ra if paba < 0.5 else rb))
        cay = abs(paba - 0.5) - 0.5
        rba = rb - ra
        kk = rba * rba + baba
        f = min(max((rba * (xx - ra) + paba * baba) / kk, 0.0), 1.0)
        cbx = xx - ra - f * rba
        cby = paba - f
        s = -1.0 if (cbx < 0.0 and cay < 0.0) else 1.0
        return s * math.sqrt(min(cax * cax + cay * cay * baba, cbx * cbx + cby * cby * baba)) - rr
    if k == 0:
        qx, qy, qz = x - P[0], y - P[1], z - P[2]
        lx = P[6] * qx + P[9] * qy + P[12] * qz          # into the ellipsoid's own axes (R^T q)
        ly = P[7] * qx + P[10] * qy + P[13] * qz
        lz = P[8] * qx + P[11] * qy + P[14] * qz
        k0 = math.sqrt((lx / P[3]) ** 2 + (ly / P[4]) ** 2 + (lz / P[5]) ** 2)
        k1 = math.sqrt((lx / P[3] ** 2) ** 2 + (ly / P[4] ** 2) ** 2 + (lz / P[5] ** 2) ** 2)
        if k1 < 1e-9:
            return -min(P[3], min(P[4], P[5]))
        return k0 * (k0 - 1.0) / k1
    if k == 4:                                           # inside every plane of the corner: max of the distances
        d = -1e9
        for j in range(int(P[12])):
            v = P[3 + 3 * j] * (x - P[0]) + P[4 + 3 * j] * (y - P[1]) + P[5 + 3 * j] * (z - P[2])
            d = max(d, -v)
        return d
    # round cone (exact), a=P[0:3], b=P[3:6], r1=P[6], r2=P[7]
    bax, bay, baz = P[3] - P[0], P[4] - P[1], P[5] - P[2]
    pax, pay, paz = x - P[0], y - P[1], z - P[2]
    l2 = bax * bax + bay * bay + baz * baz
    if l2 < 1e-9:
        return math.sqrt(pax * pax + pay * pay + paz * paz) - P[6]
    rr = P[6] - P[7]
    a2 = l2 - rr * rr
    il2 = 1.0 / l2
    yy = pax * bax + pay * bay + paz * baz
    zz = yy - l2
    xx0, xx1, xx2 = pax * l2 - bax * yy, pay * l2 - bay * yy, paz * l2 - baz * yy
    x2 = xx0 * xx0 + xx1 * xx1 + xx2 * xx2
    y2 = yy * yy * l2
    z2 = zz * zz * l2
    kk = math.copysign(1.0, rr) * rr * rr * x2
    if math.copysign(1.0, zz) * a2 * z2 > kk:
        return math.sqrt(x2 + z2) * il2 - P[7]
    if math.copysign(1.0, yy) * a2 * y2 < kk:
        return math.sqrt(x2 + y2) * il2 - P[6]
    return (math.sqrt(x2 * a2 * il2) + yy * rr) * il2 - P[6]


@njit(cache=True)
def _sd_scene(kinds, P, K, cand, nc, x, y, z):
    d = 1e9
    best = 1e9
    bi = -1
    for j in range(nc):
        i = cand[j]
        di = _sd_prim(kinds[i], P[i], x, y, z)
        if P[i, 16] > 0.5:                               # carved out of what came before
            if d > 1e8:
                continue
            nd = -di
            if nd > d:                                   # the carved face is the surface here: it is this part's
                bi = i
                best = nd
            kk = K[i]
            h = max(kk - abs(d - nd), 0.0) / kk
            d = max(d, nd) + h * h * kk * 0.25
            continue
        if di < best:
            best = di
            bi = i
        if d > 1e8:
            d = di
        else:
            kk = K[i]
            h = max(kk - abs(d - di), 0.0) / kk
            d = min(d, di) - h * h * kk * 0.25
    return d, bi


@njit(cache=True)
def _curvature(kinds, P, K, cand, nc, x, y, z, h):
    """The smaller principal curvature of the surface at a point (finite differences of the distance field)."""
    f0, _b = _sd_scene(kinds, P, K, cand, nc, x, y, z)
    H = np.zeros((3, 3))
    g = np.zeros(3)
    pt = np.array([x, y, z])
    for a in range(3):
        e = np.zeros(3)
        e[a] = h
        fp, _b = _sd_scene(kinds, P, K, cand, nc, pt[0] + e[0], pt[1] + e[1], pt[2] + e[2])
        fm, _b = _sd_scene(kinds, P, K, cand, nc, pt[0] - e[0], pt[1] - e[1], pt[2] - e[2])
        g[a] = (fp - fm) / (2 * h)
        H[a, a] = (fp - 2 * f0 + fm) / (h * h)
    for a in range(3):
        for b in range(a + 1, 3):
            e1 = np.zeros(3)
            e2 = np.zeros(3)
            e1[a] = h
            e2[b] = h
            q = pt + e1 + e2
            fpp, _b = _sd_scene(kinds, P, K, cand, nc, q[0], q[1], q[2])
            q = pt + e1 - e2
            fpm, _b = _sd_scene(kinds, P, K, cand, nc, q[0], q[1], q[2])
            q = pt - e1 + e2
            fmp, _b = _sd_scene(kinds, P, K, cand, nc, q[0], q[1], q[2])
            q = pt - e1 - e2
            fmm, _b = _sd_scene(kinds, P, K, cand, nc, q[0], q[1], q[2])
            H[a, b] = H[b, a] = (fpp - fpm - fmp + fmm) / (4 * h * h)
    gn = math.sqrt(g[0] ** 2 + g[1] ** 2 + g[2] ** 2) + 1e-12
    n = g / gn
    Pm = np.eye(3) - np.outer(n, n)
    S = Pm @ H @ Pm / gn
    w, v = np.linalg.eigh(S)
    # drop the eigenvalue along the normal (zero); the smaller of the other two
    j = 0
    best = -1.0
    for i in range(3):
        al = abs(v[0, i] * n[0] + v[1, i] * n[1] + v[2, i] * n[2])
        if al > best:
            best = al
            j = i
    km = 1e9
    for i in range(3):
        if i != j and w[i] < km:
            km = w[i]
    return km


@njit(cache=True)
def _march(kinds, P, K, bb, x0, y0, step, W, H, zmax, zmin, lx, ly, lz, hc):
    depth = np.full((H, W), -1e9)
    part = np.full((H, W), -1, np.int64)
    light = np.full((H, W), -1.0)
    curv = np.full((H, W), np.nan)
    n = kinds.shape[0]
    cand = np.empty(n, np.int64)
    for py in range(H):
        y = y0 - (py + 0.5) * step
        for px in range(W):
            x = x0 + (px + 0.5) * step
            nc = 0
            for i in range(n):
                if bb[i, 0] <= x <= bb[i, 1] and bb[i, 2] <= y <= bb[i, 3]:
                    cand[nc] = i
                    nc += 1
            if nc == 0:
                continue
            z = zmax
            for _ in range(160):
                d, bi = _sd_scene(kinds, P, K, cand, nc, x, y, z)
                if d < step * 0.15:
                    e = step * 0.5
                    d1, _b = _sd_scene(kinds, P, K, cand, nc, x + e, y - e, z - e)
                    d2, _b = _sd_scene(kinds, P, K, cand, nc, x - e, y - e, z + e)
                    d3, _b = _sd_scene(kinds, P, K, cand, nc, x - e, y + e, z - e)
                    d4, _b = _sd_scene(kinds, P, K, cand, nc, x + e, y + e, z + e)
                    nx = d1 - d2 - d3 + d4
                    ny = -d1 - d2 + d3 + d4
                    nz = -d1 + d2 - d3 + d4
                    nn = math.sqrt(nx * nx + ny * ny + nz * nz) + 1e-12
                    depth[py, px] = z
                    part[py, px] = bi
                    light[py, px] = (nx * lx + ny * ly + nz * lz) / nn
                    if hc > 0:
                        curv[py, px] = _curvature(kinds, P, K, cand, nc, x, y, z, hc)
                    break
                z -= max(d, step * 0.25)
                if z < zmin:
                    break
    return depth, part, light, curv


def _scene_arrays(parts, cam):
    """The parts as the arrays the marcher reads, in the camera's frame: kinds, parameters, blends, the box round
    each part across the picture (x0, x1, y0, y1), and the box round everything that is added (lo, hi)."""
    kinds = np.array([p.kind for p in parts], np.int64)
    P = np.zeros((len(parts), 17))
    K = np.array([max(p.k, 1e-3) for p in parts], float)
    lo, hi = np.full(3, 1e9), np.full(3, -1e9)
    bb = np.zeros((len(parts), 4))
    for i, p in enumerate(parts):
        if p.kind == HALF:                               # a cut reaches everywhere and adds nothing to the picture
            nrm = np.asarray(p.b, float).reshape(-1, 3) @ cam.T
            P[i, :3], P[i, 3:3 + nrm.size], P[i, 12], P[i, 16] = cam @ np.array(p.a, float), nrm.reshape(-1), \
                len(nrm), 1.0
            bb[i] = (-1e18, 1e18, -1e18, 1e18)
            continue
        if p.kind == ELL:
            c = cam @ np.array(p.a, float)
            R = cam @ _rot_xyz(*p.rot)
            P[i, :3], P[i, 3:6], P[i, 6:15] = c, p.b, R.reshape(-1)
            ext = np.sqrt(((R * np.array(p.b, float)) ** 2).sum(1))      # the box around the turned ellipsoid
            mn, mx = c - ext, c + ext
        elif p.kind == BOX:
            c = cam @ np.array(p.a, float)
            R = cam @ _rot_xyz(*p.rot)
            P[i, :3], P[i, 3:6], P[i, 6:15] = c, p.b, R.reshape(-1)
            P[i, 15] = min(max(p.r1, 0.0), min(p.b))
            ext = np.abs(R) @ np.array(p.b, float)                          # the box around the turned box
            mn, mx = c - ext, c + ext
        else:
            a, b = cam @ np.array(p.a, float), cam @ np.array(p.b, float)
            P[i, :3], P[i, 3:6], P[i, 6], P[i, 7] = a, b, p.r1, p.r2
            if p.kind == CYL:
                P[i, 8] = min(max(p.round, 0.0), 0.45 * min(p.r1, p.r2, float(np.linalg.norm(b - a))))
            r = max(p.r1, p.r2)
            mn, mx = np.minimum(a, b) - r, np.maximum(a, b) + r
        m = p.k * 0.5
        bb[i] = (mn[0] - m, mx[0] + m, mn[1] - m, mx[1] + m)
        if p.sub:                                        # (slot 16: slot 15 is a box's rounding)
            P[i, 16] = 1.0
        else:
            lo, hi = np.minimum(lo, mn), np.maximum(hi, mx)
    return kinds, P, K, bb, lo, hi


def render_body(parts: list[Part], *, yaw=0.0, pitch=0.0, size=520, pad=10, light=(-0.45, 0.62, 0.65),
                curv_h=0.6, extra=None) -> Buffers:
    """Ray-march a body seen from yaw (turn about the vertical) and pitch (look down from above, degrees). extra:
    more model points the picture must hold (the props of a scene round the body)."""
    cam = _rot(yaw, pitch, 0.0)
    names = list(dict.fromkeys(p.part for p in parts))
    kinds, P, K, bb, lo, hi = _scene_arrays(parts, cam)
    if extra is not None and len(extra):
        q = np.asarray(extra, float) @ cam.T
        lo, hi = np.minimum(lo, q.min(0)), np.maximum(hi, q.max(0))
    step = max(hi[0] - lo[0], hi[1] - lo[1]) / (size - 2 * pad)
    W = math.ceil((hi[0] - lo[0]) / step) + 2 * pad
    H = math.ceil((hi[1] - lo[1]) / step) + 2 * pad
    x0, y0 = lo[0] - pad * step, hi[1] + pad * step
    lv = np.array(light, float)
    lv /= np.linalg.norm(lv)
    depth, pidx, lit, curv = _march(kinds, P, K, bb, x0, y0, step, W, H, hi[2] + 1, lo[2] - 1, *lv,
                                    max(step, curv_h))
    part_names = [p.part for p in parts]
    pos = {n: i for i, n in enumerate(names)}
    lut = np.array([pos[n] for n in part_names] + [-1])
    part = np.where(pidx >= 0, lut[pidx], -1)
    return Buffers(depth / step, part, np.where(part >= 0, lit, -1), 1.0 / step, names, curv, (cam, x0, y0, step))


@njit(cache=True)
def _field(kinds, P, K, pts):
    n = kinds.shape[0]
    cand = np.arange(n)
    d = np.empty(pts.shape[0])
    bi = np.empty(pts.shape[0], np.int64)
    for j in range(pts.shape[0]):
        d[j], bi[j] = _sd_scene(kinds, P, K, cand, n, pts[j, 0], pts[j, 1], pts[j, 2])
    return d, bi


def field(parts, xyz):
    """The body's signed distance at model points (negative inside) and the name of the part nearest each: what a
    pattern painted on a cut face needs to know (how deep under the outer surface a point lies)."""
    kinds, P, K, _bb, _lo, _hi = _scene_arrays(parts, np.eye(3))
    d, bi = _field(kinds, P, K, np.ascontiguousarray(np.asarray(xyz, float).reshape(-1, 3)))
    names = np.array([p.part for p in parts] + [""])
    return d, names[bi]


def ground_shadow(parts, *, y0=0.0, light=(-0.3, 0.9, 0.3), cell=1.0, skip=(), lift=0.05):
    """The shadow a body casts on the ground (the plane y = y0) under a light high overhead (a short contact
    shadow that sets the body on the floor), as flat faces to lay under it: every part's surface is sampled, each point slid down the light onto the ground, and the outline of what
    is covered traced. A part named in skip (a cord, a fibre) casts none."""
    from scipy import ndimage as ndi
    from skimage import measure
    L = np.array(light, float)
    L /= np.linalg.norm(L)
    if L[1] < 0.15:                                   # a light near the horizon: the shadow would run away
        L = np.array([L[0], 0.15, L[2]])
        L /= np.linalg.norm(L)
    u, v = np.meshgrid(np.linspace(0, np.pi, 9), np.linspace(0, 2 * np.pi, 16, endpoint=False))
    sphere = np.stack([np.sin(u) * np.cos(v), np.cos(u), np.sin(u) * np.sin(v)], -1).reshape(-1, 3)
    blobs = []
    for p in parts:
        if p.part in skip or p.sub or p.kind == HALF:
            continue
        if p.kind == ELL:
            pts = np.asarray(p.a, float) + (sphere * np.asarray(p.b, float)) @ _rot_xyz(*p.rot).T
        elif p.kind == BOX:                           # its corners
            cube = np.array(list(itertools.product((-1, 1), repeat=3)), float)
            pts = np.asarray(p.a, float) + (cube * np.asarray(p.b, float)) @ _rot_xyz(*p.rot).T
        else:
            a, b = np.asarray(p.a, float), np.asarray(p.b, float)
            pts = np.concatenate([a + sphere * p.r1, b + sphere * p.r2, (a + b) / 2 + sphere * (p.r1 + p.r2) / 2])
        g = pts - np.outer((pts[:, 1] - y0) / L[1], L)        # slid down the light onto the ground
        blobs.append(g[:, [0, 2]])
    if not blobs:
        return []
    allp = np.concatenate(blobs)
    lo = allp.min(0) - 3 * cell
    hi = allp.max(0) + 3 * cell
    nx, nz = (np.ceil((hi - lo) / cell).astype(int) + 1)
    grid = np.zeros((nz, nx), bool)
    from scipy.spatial import ConvexHull
    from skimage.draw import polygon as fill_poly
    for b in blobs:                                    # each part's footprint, filled as its convex outline
        q = (b - lo) / cell
        try:
            hull = q[ConvexHull(q).vertices]
        except Exception:                              # noqa: BLE001  (a flat or tiny part: its points alone)
            hull = q
        rr, cc = fill_poly(hull[:, 1], hull[:, 0], grid.shape)
        grid[rr, cc] = True
    soft = ndi.gaussian_filter(np.pad(grid, 4).astype(float), 1.5)     # a smooth outline, not the grid's steps
    out = []
    for c in measure.find_contours(soft, 0.5):
        if len(c) < 8:
            continue
        c = c[:: max(1, len(c) // 160)] - 4
        out.append({"pts": [np.array([lo[0] + x * cell, y0 + lift, lo[1] + z * cell]) for z, x in c]})
    return out


def _strokes(buf, strokes, colors, width, tol=1.5):
    """Thin lines in 3D (whiskers): each a list of model points, drawn where they are not behind the body. A stroke
    (points, colour or part, width[, options]) may say {"model": True} (the width in model units, so a rod keeps its
    thickness in any scene), "px" (pixels added to that width: an outline round a rod), "opacity", "cap" ("butt")
    and "dash" (model units)."""
    cam, x0, y0, step = buf.view
    H, W = buf.depth.shape
    out = []
    for st_ in strokes:
        pts, key, wk = st_[:3]
        opt = st_[3] if len(st_) > 3 else {}
        dense = []
        for a, b in itertools.pairwise(pts):
            a, b = np.asarray(a, float), np.asarray(b, float)
            n = max(2, int(np.linalg.norm(b - a) / step / 2))
            dense += [a + (b - a) * t for t in np.linspace(0, 1, n, endpoint=False)]
        dense.append(np.asarray(pts[-1], float))
        runs, cur = [], []
        for q in dense:
            c = cam @ q
            px, py, z = (c[0] - x0) / step, (y0 - c[1]) / step, c[2] / step
            i, j = round(py), round(px)
            seen = not (0 <= i < H and 0 <= j < W) or buf.part[i, j] < 0 or z >= buf.depth[i, j] - tol
            if seen:
                cur.append((px, py))
            elif cur:
                runs.append(cur)
                cur = []
        if cur:
            runs.append(cur)
        col = colors.get(key, key)
        w = (wk / step if opt.get("model") else width * wk) + opt.get("px", 0.0) * width
        extra = f' stroke-dasharray="{opt["dash"][0] / step:.1f} {opt["dash"][1] / step:.1f}"' if opt.get("dash") else ""
        for r in runs:
            if len(r) > 1:
                d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in r)
                out.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{w:.2f}" '
                           f'stroke-linecap="{opt.get("cap", "round")}" stroke-linejoin="round" '
                           f'stroke-opacity="{opt.get("opacity", 0.75)}"{extra} data-tone="stroke"/>')
    return "".join(out)


def _props(buf, props, lw):
    """Flat faces of a scene (a floor, walls, a maze's arms), projected with the body's camera; far ones first."""
    cam, x0, y0, step = buf.view
    done = []
    for pr in props:
        q = np.asarray(pr["pts"], float) @ cam.T
        xy = [((x - x0) / step, (y0 - y) / step) for x, y, _ in q]
        d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in xy) + (" Z" if pr.get("closed", True) else "")
        fill = pr.get("fill") or "none"
        op = pr.get("opacity", 1)
        stroke = pr.get("stroke")
        sw = lw * pr.get("width", 1.0)
        att = f' fill-opacity="{op}"' if op != 1 and fill != "none" else ""
        st = (f' stroke="{stroke}" stroke-width="{sw:.2f}" stroke-linejoin="round" stroke-linecap="round"'
              if stroke else "")
        done.append((float(q[:, 2].mean()) + pr.get("bias", 0.0),
                     f'<path d="{d}" fill="{fill}"{att}{st} data-tone="prop"/>'))
    return "".join(p for _, p in sorted(done, key=lambda t: t[0]))


def paint(buf, rules, tidy=False):
    """A pattern on the surface (stripes, a hood): rules [(part, new part, fn)], where fn takes the model points
    of that part's pixels, an (N, 3) array, and marks those that become the new part. The pattern then has its own
    colour and is traced into vector shapes like any part. tidy: a mark too small or too thin to be traced at this
    size (a speck, a hairline) is left unpainted, so it leaves no hole in the part it was painted on."""
    cam, x0, y0, step = buf.view
    H, W = buf.part.shape
    least = max(14, int(H * W / 5000))
    for on, new, fn in rules:
        if on not in buf.parts:
            continue
        ii, jj = np.nonzero(buf.part == buf.parts.index(on))
        if not len(ii):
            continue
        xyz = np.stack([x0 + jj * step, y0 - ii * step, buf.depth[ii, jj] * step], 1) @ cam   # camera -> model
        m = np.asarray(fn(xyz), bool)
        if m.any() and tidy:
            from scipy import ndimage as ndi
            mask = np.zeros((H, W), bool)
            mask[ii[m], jj[m]] = True
            mask = ndi.binary_opening(mask, iterations=1)
            lab, n = ndi.label(mask)
            if n:
                area = ndi.sum(mask, lab, np.arange(1, n + 1))
                mask &= np.concatenate([[False], area >= least])[lab]
            m = mask[ii, jj]
        if m.any():
            if new not in buf.parts:
                buf.parts.append(new)
            buf.part[ii[m], jj[m]] = buf.parts.index(new)
    return buf


def draw_body(parts, colors, *, yaw=0.0, pitch=0.0, size=520, jump=4.0, ink=None, line_w=None, bg=None,
              shadow_at=0.12, haze=0.0, folds=1.0, fold_radius=14.0, no_folds=(), strokes=(), under=(), over=(),
              shade="ink", group=False, patterns=(), tidy=False):
    """strokes: thin 3D lines drawn over the body where they are in sight, [(points, colour or part, width)].
    under, over: flat faces of a scene drawn behind and in front of the body, [{"pts": [3D points], "fill",
    "stroke", "width", "opacity", "closed", "bias"}] (a floor and far walls under; near walls over, see-through).
    patterns: marks painted on the surface, see paint() (and its tidy)."""
    pts = [q for pr in list(under) + list(over) for q in pr["pts"]] + [q for st_ in strokes for q in st_[0]]
    buf = render_body(parts, yaw=yaw, pitch=pitch, size=size, extra=pts or None)
    if patterns:
        paint(buf, patterns, tidy)
    buf.depth = buf.depth / buf.scale * buf.scale            # depth is in pixels; jump is in model units
    ao = occlusion(buf) if shade in ("occlusion", "bands", "lit") else None
    regs = regions(buf, jump=jump, shadow_at=shadow_at, ao=ao, lit_at=0.6 if shade == "bands" else None)
    cols = {n: colors.get(n, "#BBBBBB") for n in buf.parts}
    lw = line_w or max(0.8, size / 520)
    fl = creases(buf, reach=2.0, radius=fold_radius * folds) if folds else ()
    fl = [(k, d) for k, d in fl if buf.parts[k] not in no_folds]     # a thin tube (a tail) bends without folds
    body = svg_group(buf, regs, cols, line_w=lw, outline_w=lw * (1.8 if shade == "ink" else 1.7), haze=haze,
                     ink=ink, folds=fl, shade=shade)
    if strokes:
        body += _strokes(buf, strokes, colors, lw)
    if under:
        body = _props(buf, under, lw) + body
    if over:
        body += _props(buf, over, lw)
    if group:
        H, W = buf.depth.shape
        return body, W, H
    return svg(buf, body, bg=bg)
