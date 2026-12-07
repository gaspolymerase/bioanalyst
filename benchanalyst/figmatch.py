"""Match an example figure's style, engine A (research §6): local, classical image analysis, no model.

From a pasted image it measures style tokens only, never data, text or images:

    palette      k-means in CIELAB on the non-white, non-grey pixels (k chosen by silhouette), ranked by pixel
                 share, snapped to the nearest known palette by CIEDE2000 (fills are matched with their transparency)
    background   the colour of the image border
    aspect       the plot area's height to width (and the image's)
    spines       box (all four) or L (left and bottom), and gridlines, from long straight runs of pixels
    chart type   a rough guess from the shapes (bars, boxes, dots, violins, lines), for the user to confirm

Font family and absolute text size are never claimed (the journal preset decides them). analyze() returns the
"what the app found" card; to_edits() turns a confirmed card into figure edits (figedits.py), with the preset's
limits winning and saying so.

    analyze(image_bytes) -> card
    to_edits(card, edits, scope="*", groups=(), preset=None) -> (edits, notes)
"""

import io
import math

import numpy as np

from . import figstyle as FS
from .figedits import delta_e

ALPHAS = (1.0, 0.75, 0.6, 0.5, 0.35, 0.25)
CHART_TYPES = ("bar", "box", "dots", "violin", "line", "histogram")


# ------------------------------------------------------------------ colour helpers (sRGB -> CIELAB, vectorised)
def _lab(rgb):
    """CIELAB of an (..., 3) array of sRGB values in 0..1 (D65)."""
    c = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    x = (c[..., 0] * 0.4124 + c[..., 1] * 0.3576 + c[..., 2] * 0.1805) / 0.95047
    y = c[..., 0] * 0.2126 + c[..., 1] * 0.7152 + c[..., 2] * 0.0722
    z = (c[..., 0] * 0.0193 + c[..., 1] * 0.1192 + c[..., 2] * 0.9505) / 1.08883

    def f(t):
        return np.where(t > 0.008856, np.cbrt(t), 7.787 * t + 16 / 116)
    fx, fy, fz = f(x), f(y), f(z)
    return np.stack([116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)], -1)


def _hex(rgb):
    r, g, b = (int(round(min(max(v, 0), 1) * 255)) for v in rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


def _rgb(hexc):
    h = hexc.lstrip("#")
    return np.array([int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)])


def _chroma(lab):
    return np.hypot(lab[..., 1], lab[..., 2])


# ------------------------------------------------------------------ image loading
def _load(image_bytes, max_side=900):
    from PIL import Image
    im = Image.open(io.BytesIO(image_bytes))
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        im = Image.alpha_composite(bg, im)
    im = im.convert("RGB")
    if max(im.size) > max_side:
        k = max_side / max(im.size)
        im = im.resize((max(1, int(im.width * k)), max(1, int(im.height * k))), Image.LANCZOS)
    return np.asarray(im, float) / 255.0


def _background(a):
    border = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
    q = np.round(border * 20) / 20
    vals, counts = np.unique(q, axis=0, return_counts=True)
    bg = vals[np.argmax(counts)]
    near = border[np.all(np.abs(border - bg) < 0.06, axis=1)]
    return near.mean(0) if len(near) else bg


# ------------------------------------------------------------------ lines: spines and gridlines
def _runs(mask_1d):
    """The longest run of True in a 1-D mask."""
    best = cur = 0
    for v in mask_1d:
        cur = cur + 1 if v else 0
        best = max(best, cur)
    return best


def _long_lines(mask, axis, min_frac):
    """Indices of rows (axis=0) or columns (axis=1) holding a straight run of at least min_frac of the image."""
    n = mask.shape[1] if axis == 0 else mask.shape[0]
    out = []
    lines = mask if axis == 0 else mask.T
    for i, row in enumerate(lines):
        if row.sum() >= min_frac * n and _runs(row) >= min_frac * n:
            out.append(i)
    return _merge(out)


def _grid_lines(grey, occ, axis):
    """Thin (at most 3 px) rows (axis 0) or columns (axis 1) where light grey covers at least 35% and grey plus
    whatever is drawn over it covers at least 90%."""
    g, o = (grey, occ) if axis == 0 else (grey.T, occ.T)
    n = g.shape[1]
    hit = [i for i in range(g.shape[0]) if g[i].sum() >= 0.35 * n and (g[i] | o[i]).sum() >= 0.9 * n]
    groups, cur = [], []
    for i in hit:
        if cur and i - cur[-1] > 1:
            groups.append(cur)
            cur = []
        cur.append(i)
    if cur:
        groups.append(cur)
    return [int(np.mean(c)) for c in groups if len(c) <= 3]


def _merge(idx):
    """Adjacent indices (a 2-px line) as one line at their middle."""
    out, cur = [], []
    for i in idx:
        if cur and i - cur[-1] > 1:
            out.append(int(round(np.mean(cur))))
            cur = []
        cur.append(i)
    if cur:
        out.append(int(round(np.mean(cur))))
    return out


def _run_bounds(mask_1d, gap=0):
    """(start, end) of the longest run of True in a 1-D mask, bridging gaps of up to `gap` False values (points
    sitting on an axis interrupt it); (0, -1) when there is none."""
    best, cur_s, last = (0, -1), None, None
    for i, v in enumerate(mask_1d):
        if not v:
            continue
        if cur_s is None or i - last - 1 > gap:
            cur_s = i
        last = i
        if last - cur_s > best[1] - best[0]:
            best = (cur_s, last)
    return best


def _run_from(mask_1d, gap, start_within=4):
    """How far a run starting in the first few values goes, bridging gaps of up to `gap` (0 when none starts)."""
    on = np.where(mask_1d)[0]
    if not len(on) or on[0] > start_within:
        return 0
    end = on[0]
    for i in on[1:]:
        if i - end - 1 > gap:
            break
        end = i
    return int(end)


def _axes_box(a, bg):
    """The plot area from its axis lines: (left, right, top, bottom, spines, grid lines). The x axis is the line at
    the foot of the y axis (left spine): points drawn on the axis (values of 0) may interrupt it, and lines further
    down (an axis arrow, a caption rule) are not the axis."""
    H, W = a.shape[:2]
    diff = np.abs(a - bg).max(-1)
    lum = a.mean(-1)
    dark = (diff > 0.35) & (lum < 0.45)
    hs = _long_lines(dark, 0, 0.32)
    vs = _long_lines(dark, 1, 0.30)
    if not vs:
        return None
    left = min(vs)
    band = dark[:, max(0, left - 1):left + 2].any(1)
    y0, y_bot = _run_bounds(band)
    foot = [h for h in hs if abs(h - y_bot) <= max(3, 0.02 * H)]
    if foot:
        bottom = foot[0]
    else:                                            # the axis interrupted by points sitting on it
        gap = max(4, int(0.06 * W))
        best = None
        for r in range(max(0, y_bot - 2), min(H, y_bot + 3)):
            e = _run_from(dark[r, max(0, left - 2):], gap)
            if e >= 0.25 * W and (best is None or e > best[1]):
                best = (r, e)
        if best is None:
            if not hs:
                return None
            bottom = max(h for h in hs)              # no line at the y axis's foot: the lowest long line
        else:
            bottom = best[0]
    right_c = [v for v in vs if v > left + 0.3 * W]
    top_c = [h for h in hs if h < bottom - 0.3 * H]
    right = max(right_c) if right_c else None
    top = min(top_c) if top_c else None
    # the plot's extent along the spines: the x axis's run from the y axis (bridging points on it), not past a gap
    e = _run_from(dark[bottom, left:] | dark[max(0, bottom - 1), left:] | dark[min(H - 1, bottom + 1), left:],
                  max(4, int(0.06 * W)))
    x1 = left + e if e > 0 else W - 1
    if top is not None and right is not None:        # a top spine runs from the left spine to the right one
        ts, te = _run_bounds(dark[top, left:right + 1], 3)
        if te - ts < 0.8 * (right - left):
            top = None
    box = right is not None and top is not None and abs((right or 0) - x1) < 0.04 * W
    r = right if box else x1
    t = top if box else y0
    lab = _lab(a)
    if not box:                                      # an x axis drawn shorter than the data (some apps stop it early)
        stop = min([v for v in vs if v > r + 3] + [W - 1])          # not into the next panel
        colour = (_chroma(lab[t:bottom, r:stop]) > 12) & (diff[t:bottom, r:stop] > 0.12)
        e = _run_from(colour.sum(0) >= 2, max(4, int(0.04 * W)), start_within=max(4, int(0.04 * W)))
        if e > 3:
            r = min(W - 1, r + e + 3)
    # gridlines: thin light-grey straight lines across the box (data drawn over them may interrupt them), at least
    # two, parallel to an axis
    grey = (diff > 0.04) & ~dark & (_chroma(lab) < 8) & (lum > 0.55)
    gh, gv = [], []
    if bottom - t > 10 and r - left > 10:
        gin = grey[t + 3:bottom - 2, left + 3:r - 2]
        occ = (diff > 0.04)[t + 3:bottom - 2, left + 3:r - 2]
        gh = _grid_lines(gin, occ, 0)
        gv = _grid_lines(gin, occ, 1)
    return {"left": left, "right": r, "top": t, "bottom": bottom, "box": bool(box), "grid_h": len(gh),
            "grid_v": len(gv), "dark": dark}


# ------------------------------------------------------------------ palette
def _plot_area(a, box):
    if box:
        sub = a[box["top"] + 2:box["bottom"] - 1, box["left"] + 2:box["right"] - 1]
        if sub.size:
            return sub
    return a


def _grey_fills(sub, bg):
    """Light-to-mid grey filled areas in the plot (a control group's grey violin or bar), not gridlines, text or
    anti-aliasing: [{lab, hex, x, count, edge}] (edge: the dark outline around it, if drawn)."""
    from scipy.ndimage import binary_dilation, binary_opening
    lab = _lab(sub)
    L, ch = lab[..., 0], _chroma(lab)
    diff = np.abs(sub - bg).max(-1)
    g = binary_opening((ch < 6) & (L > 55) & (L < 93) & (diff > 0.06), np.ones((3, 3), bool))
    n = int(g.sum())
    if n < max(30, 0.01 * g.size):
        return []
    ys, xs = np.where(g)
    med = np.median(lab[g], 0)
    ring = binary_dilation(g, np.ones((5, 5), bool)) & ~g
    dark = ring & (L < 30) & (ch < 8)
    edge = _hex(np.median(sub[dark], 0)) if dark.sum() >= 0.15 * ring.sum() else None
    return [{"lab": med.tolist(), "hex": _hex(_lab_to_rgb(med)), "x": round(float(np.median(xs)) / max(1, g.shape[1] - 1), 3),
             "count": n, "edge": edge, "achromatic": True}]


def _palette(a, bg, box):
    """Chromatic colours of the plot area by k-means in CIELAB, ranked by pixel share, each with where it sits
    across the plot (x, 0-1: groups read left to right) and, when a fill and its edge share a hue, the fill."""
    sub = _plot_area(a, box)
    lab = _lab(sub)
    Hs, Ws = lab.shape[:2]
    xs_all = np.tile(np.arange(Ws), Hs) / max(1, Ws - 1)
    px = lab.reshape(-1, 3)
    blab = _lab(np.asarray(bg)[None, :])[0]
    keep = (_chroma(px) > 14) & (px[:, 0] > 12) & (px[:, 0] < 97)
    keep &= np.hypot(*(px[:, 1:] - blab[1:]).T) + np.abs(px[:, 0] - blab[0]) > 6
    px = px[keep]
    xk = xs_all[keep]
    if len(px) < 30:
        return [], 0
    rng = np.random.default_rng(0)
    sample = px[rng.choice(len(px), min(4000, len(px)), replace=False)]
    from sklearn.cluster import KMeans
    from sklearn.metrics import silhouette_score
    best, best_s = None, -1
    for k in range(2, min(9, max(3, len(sample) // 50))):
        km = KMeans(n_clusters=k, n_init=4, random_state=0).fit(sample)
        if len(set(km.labels_)) < 2:
            continue
        sub = rng.choice(len(sample), min(1500, len(sample)), replace=False)
        s = silhouette_score(sample[sub], km.labels_[sub])
        if s > best_s + 0.01:
            best, best_s = km, s
    if best is None:
        best = KMeans(n_clusters=1, n_init=2, random_state=0).fit(sample)
    labels = best.predict(px)
    shares = np.bincount(labels, minlength=best.n_clusters) / len(px)
    out = []
    for j, (c, sh) in sorted(enumerate(zip(best.cluster_centers_, shares)), key=lambda x: -x[1][1]):
        if sh < 0.03:
            continue
        out.append({"lab": c.tolist(), "share": round(float(sh), 3), "x": round(float(np.median(xk[labels == j])), 3),
                    "count": int(round(sh * len(px)))})
    # merge clusters of the same hue (a fill and its edge): keep the more saturated as the colour, the lighter as
    # its fill
    merged = []
    for o in out:
        same = next((m for m in merged if _same_hue(m["lab"], o["lab"])), None)
        if same:
            same["share"] = round(same["share"] + o["share"], 3)
            same["count"] += o["count"]
            both =[same["lab"], o["lab"]] + ([same["fill_lab"]] if same.get("fill_lab") else [])
            colour = max(both, key=lambda v: float(_chroma(np.array(v))))
            light = max(both, key=lambda v: v[0])
            same["lab"] = colour
            if light[0] > colour[0] + 8:
                same["fill_lab"] = light
        else:
            merged.append(dict(o))
    for m in merged:
        m["hex"] = _hex(_lab_to_rgb(np.array(m["lab"])))
        if m.get("fill_lab"):
            m["fill_hex"] = _hex(_lab_to_rgb(np.array(m["fill_lab"])))
    return merged, len(px) / max(1, lab.shape[0] * lab.shape[1])


def _same_hue(l1, l2):
    h1, h2 = math.atan2(l1[2], l1[1]), math.atan2(l2[2], l2[1])
    dh = abs((h1 - h2 + math.pi) % (2 * math.pi) - math.pi)
    return dh < 0.22 and _chroma(np.array(l1)) > 10 and _chroma(np.array(l2)) > 10


def _lab_to_rgb(lab):
    L, A, B = lab
    fy = (L + 16) / 116
    fx, fz = fy + A / 500, fy - B / 200

    def inv(t):
        return t ** 3 if t ** 3 > 0.008856 else (t - 16 / 116) / 7.787
    x, y, z = inv(fx) * 0.95047, inv(fy), inv(fz) * 1.08883
    r = 3.2406 * x - 1.5372 * y - 0.4986 * z
    g = -0.9689 * x + 1.8758 * y + 0.0415 * z
    b = 0.0557 * x - 0.2040 * y + 1.0570 * z

    def gam(c):
        c = min(max(c, 0.0), 1.0)
        return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055
    return np.array([gam(r), gam(g), gam(b)])


def _chromatic(c):
    return _chroma(_lab(_rgb(c)[None, :])[0]) > 14


def _palette_targets():
    """For each categorical preset: its chromatic colours as CIELAB, each with its blends over white (transparent
    fills) and, for the example palettes, its own fill colours ("fill"); and its greys (achromatic colours and
    fills, with blends), which a grey-filled group is matched against."""
    out = {}
    for key in [k for k in FS.CATEGORICAL if not FS.PALETTES[k].get("built")]:   # what a paper may have used
        p = FS.PALETTES[key]
        cols = [c for c in p["colors"] if _chromatic(c)]
        tg = [(c, a, _lab((_rgb(c) * a + (1 - a))[None, :])[0]) for c in cols for a in ALPHAS]
        for c, f in zip(p["colors"], p.get("fills") or []):
            if _chromatic(f) and _chromatic(c):
                tg.append((c, "fill", _lab(_rgb(f)[None, :])[0]))
        greys = [c for c in list(p["colors"]) + list(p.get("fills") or []) if not _chromatic(c)]
        gt = [(c, a, _lab((_rgb(c) * a + (1 - a))[None, :])[0]) for c in greys for a in ALPHAS]
        n_ids = len(set(cols) | {f for f in (p.get("fills") or []) if _chromatic(f)})   # colours a figure can show
        out[key] = (tg, gt, n_ids)
    return out


_TARGETS = None
GREY_MISS = 12.0                 # what a grey-filled group costs a palette with no grey in it
BLEND_COST = 0.8                 # a transparent blend is a looser match than the palette's own colour


def snap_palette(colours, greys=()):
    """The known palette nearest the observed colours: [{key, name, delta_e, per colour}] best first. A palette
    is scored by the share-weighted CIEDE2000 from each observed colour to its nearest palette colour (or that
    colour's blend over white, for transparent fills, or its own fill colour); grey fills (a control group drawn in
    grey) weigh in against the palette's greys."""
    global _TARGETS
    if _TARGETS is None:
        _TARGETS = _palette_targets()
    if not colours:
        return []
    res = []
    n_grey = sum(g["count"] for g in greys)
    n_col = max(1, sum(c.get("count", 0) for c in colours)) if any(c.get("count") for c in colours) else None
    w_grey = (n_grey / (n_grey + n_col)) if (greys and n_col) else (0.3 if greys else 0.0)
    tot = sum(c["share"] for c in colours) or 1.0
    for key, (tg, gt, n_ids) in _TARGETS.items():
        if not tg:
            continue
        cost, per = 0.0, []
        for c in colours:
            d, hexc, a = min((delta_e(c["lab"], t[2]) + (BLEND_COST if t[1] not in (1.0, "fill") else 0.0), t[0], t[1])
                             for t in tg)
            cost += (1 - w_grey) * c["share"] / tot * d
            per.append({"hex": c["hex"], "nearest": hexc, "alpha": 1.0 if a == "fill" else a, "delta_e": round(d, 1),
                        **({"fill": True} if a == "fill" else {})})
        for g in greys:
            d = min((delta_e(g["lab"], t[2]) for t in gt), default=GREY_MISS)
            cost += w_grey / len(greys) * min(d, GREY_MISS)
        # a palette with fewer chromatic colours (and fills) than observed cannot be it
        if len(colours) > n_ids:
            cost += 8.0 * (len(colours) - n_ids)
        res.append({"key": key, "name": FS.PALETTES[key]["name"], "delta_e": round(cost, 1), "colours": per})
    return sorted(res, key=lambda r: r["delta_e"])


# ------------------------------------------------------------------ chart type
def _chart_type(a, bg, box, colours):
    """A rough guess (bar / box / dots / violin / line) with a confidence, from the shapes in the plot area: thin
    long strokes are lines; after removing strokes 1-2 px wide (whiskers, mean lines, outlines), filled shapes that
    stand on the axis are bars, rectangles that float are boxes, rounded shapes are violins, small round blobs are
    dots."""
    from scipy.ndimage import binary_fill_holes, binary_opening
    from skimage.measure import label, regionprops
    if not box:
        return {"value": "dots", "confidence": 0.2, "scores": {}, "points": False, "open_points": None}
    t, b, l, r = box["top"], box["bottom"], box["left"], box["right"]
    sub = a[t + 2:b - 1, l + 3:r - 1]
    if sub.size == 0:
        return {"value": "dots", "confidence": 0.2, "scores": {}, "points": False, "open_points": None}
    diff = np.abs(sub - bg).max(-1)
    slab = _lab(sub)
    ink = (diff > 0.12) & ((_chroma(slab) > 12) | (sub.mean(-1) < 0.35))    # colour or ink, not light-grey gridlines
    grey = binary_opening((diff > 0.12) & ~ink, np.ones((3, 3), bool))     # grey fills (a grey violin), not lines
    mask = ink | grey
    H, W = mask.shape
    for i in range(H):                                   # long straight rows (reference lines, row baselines)
        if mask[i].sum() > 0.6 * W and _runs(mask[i]) > 0.6 * W:
            mask[i] = False
    sc = {k: 0.0 for k in CHART_TYPES}
    raw = [p for p in regionprops(label(ink, connectivity=2)) if p.area >= 6]
    for p in raw:                                        # lines: long, thin strokes across the plot
        h, w = p.bbox[2] - p.bbox[0], p.bbox[3] - p.bbox[1]
        if w > 0.45 * W and p.area / max(1, h * w) < 0.25:
            sc["line"] += 2.0
    # an outlined shape (a white violin, an open circle) counts as filled
    filled = binary_fill_holes(mask) if sc["line"] == 0 else mask
    opened = binary_opening(filled, structure=np.ones((3, 3), bool))
    props = [p for p in regionprops(label(opened, connectivity=1)) if p.area >= 5]
    small = [p for p in props if p.area < 0.003 * H * W and p.extent > 0.45 and
             0.45 < (p.bbox[2] - p.bbox[0] + 1) / (p.bbox[3] - p.bbox[1] + 1) < 2.2]
    rows_hist = 0
    for p in props:
        if p.area < 0.003 * H * W:
            continue
        h, w = p.bbox[2] - p.bbox[0], p.bbox[3] - p.bbox[1]
        touches = p.bbox[2] >= H - 3
        widths = p.image.sum(1).astype(float)
        k = max(1, len(widths) // 8)
        mx = widths.max() or 1.0
        var = float(widths.std() / (widths.mean() or 1.0))
        low = widths[len(widths) // 2:]
        var_low = float(low.std() / (low.mean() or 1.0))
        rough = float(np.abs(np.diff(widths)).mean() / (widths.mean() or 1.0)) if len(widths) > 1 else 1.0
        tip_top, base = widths[:k].mean() / mx, widths[-k:].mean() / mx
        if touches and h > 0.12 * H and ((p.extent > 0.78 and var < 0.2) or (var_low < 0.12 and rough < 0.11)):
            sc["bar"] += 1.5                         # standing on the axis, straight-sided (points may sit on top)
        elif not touches and p.extent > 0.84:
            sc["box"] += 1.4
        elif ((w > 1.3 * h and base >= 0.55 and tip_top <= 0.45) or (base >= 0.75 and tip_top <= 0.3)) and \
                h > 0.05 * H and rough < 0.11:
            sc["histogram"] += 1.2                   # wide, standing on a baseline, a peak on top
            rows_hist += 1
        elif (0.3 < p.extent <= 0.84 and h > 0.5 * w and var > 0.15 and rough < 0.11
              and (not touches or p.extent < 0.75)):
            sc["violin"] += 1.4                      # a smooth outline whose width changes along it (a cluster of
            #                                          dots has a ragged one); it may reach the axis
    n_open = _open_circles(mask)
    # solid points: small, round, filled marks standing on their own (a ring has a hole; a mark touching a shape is
    # part of it, so it is not counted either way)
    n_solid = sum(1 for p in regionprops(label(mask, connectivity=1)) if 5 <= p.area < 0.003 * H * W
                  and p.extent > 0.55 and p.solidity > 0.85 and p.euler_number == 1
                  and 0.6 < (p.bbox[2] - p.bbox[0] + 1) / (p.bbox[3] - p.bbox[1] + 1) < 1.6)
    n_pts = max(len(small), n_open)
    sc["dots"] += min(n_pts, 30) / 8.0
    if sc["bar"] > 0 or sc["box"] > 0 or sc["violin"] > 0:
        sc["dots"] *= 0.35                           # points drawn on top of bars, boxes or violins
    if sc["line"] > 0:
        sc["dots"] *= 0.3                            # the markers of a line chart
    if rows_hist >= 2:
        sc["histogram"] += 1.5                       # stacked rows
    best = max(sc, key=sc.get)
    tot = sum(sc.values()) or 1.0
    return {"value": best, "confidence": round(sc[best] / tot, 2), "scores": {k: round(v, 2) for k, v in sc.items()},
            "points": n_pts >= 4, "open_points": (n_open >= 3 and n_open >= n_solid) if n_open + n_solid >= 3 else None,
            "circles": {"open": n_open, "solid": n_solid}, "histogram_rows": rows_hist}


def _open_circles(mask):
    """How many open circles (a drawn ring with the background inside) the plot holds: the small, round holes the
    drawing encloses. Overlapping rings still leave most of their middles; a white violin's or box's inside is too
    big to count, and text inside a plot is too small or too tall."""
    from scipy.ndimage import binary_fill_holes
    from skimage.measure import label, regionprops
    holes = binary_fill_holes(mask) & ~mask
    H, W = mask.shape
    n = 0
    for p in regionprops(label(holes, connectivity=1)):
        h, w = p.bbox[2] - p.bbox[0], p.bbox[3] - p.bbox[1]
        if 10 <= p.area <= max(60, 0.004 * H * W) and 0.62 <= h / max(w, 1) <= 1.6 and p.extent >= 0.55:
            n += 1
    return n


# ------------------------------------------------------------------ the card
def analyze(image_bytes):
    """What the app found in a pasted figure (style tokens only). Raises ValueError for an unreadable image."""
    try:
        a = _load(image_bytes)
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"not an image the app can read ({type(e).__name__})") from None
    if a.shape[0] < 40 or a.shape[1] < 40:
        raise ValueError("the image is too small to read a style from")
    bg = _background(a)
    box = _axes_box(a, bg)
    colours, frac = _palette(a, bg, box)
    greys = _grey_fills(_plot_area(a, box), bg) if box else []
    snaps = snap_palette(colours, greys)
    grey_only = not colours
    pal = None
    if snaps:
        top = snaps[0]
        pal = {"key": top["key"], "name": top["name"], "delta_e": top["delta_e"], "matched": top["delta_e"] <= MATCH_DE,
               "alternatives": [{"key": s["key"], "name": s["name"], "delta_e": s["delta_e"]} for s in snaps[1:3]],
               "from_examples": bool(FS.PALETTES[top["key"]].get("from_examples"))}
    elif grey_only:
        pal = {"key": "grayscale", "name": FS.PALETTES["grayscale"]["name"], "delta_e": 0.0, "matched": True,
               "alternatives": []}
    fill = None
    if snaps:
        alphas = [c["alpha"] for c in snaps[0]["colours"]]
        fill = round(float(min(alphas)), 2)
    chart = _chart_type(a, bg, box, colours)
    H, W = a.shape[:2]
    aspect = None
    if box and box["right"] > box["left"]:
        aspect = round((box["bottom"] - box["top"]) / max(1, box["right"] - box["left"]), 2)
    # the colours one per group, left to right as the groups stand (a grey control group first, if drawn in grey)
    found = sorted([{"hex": g["edge"] or g["hex"], "fill": g["hex"], "x": g["x"], "grey": True} for g in greys]
                   + [{"hex": c["hex"], "fill": c.get("fill_hex"), "x": c.get("x", 0.5)} for c in colours[:6]],
                   key=lambda c: c["x"])
    card = {
        "chart_type": chart, "colours": [{"hex": c["hex"], "share": c["share"]} for c in colours[:8]]
        + [{"hex": g["hex"], "share": round(g["count"] / max(1, g["count"] + sum(c["count"] for c in colours)), 3),
            "grey": True} for g in greys],
        "group_colours": found,
        "palette": pal, "fill_alpha": fill, "background": _hex(bg),
        "background_white": bool(np.all(bg > 0.975)), "aspect": aspect, "image_aspect": round(H / W, 2),
        "spines": ("box" if box["box"] else "open") if box else None,
        "grid": bool(box and (box["grid_h"] >= 2 or box["grid_v"] >= 2)) if box else None,
        "points": bool(chart.get("points")), "open_points": chart.get("open_points"), "size_px": [W, H],
        "use_colours": bool(pal and not pal["matched"] and found),
        "continuous": _continuous(a, bg),
        "not_matched": ["font family (the figure format's font is used: Arial)",
                        "absolute text size (the figure format decides it)",
                        "what the error bars mean (yours come from the stored statistics)"],
        "never": "No data, text or image is taken from the example: only these style tokens.",
    }
    try:                                             # a multi-panel figure: its rows of panels (figgrid.py)
        from . import figgrid
        grid = figgrid.detect(_load(image_bytes, max_side=figgrid.MAX_SIDE))
    except Exception:  # noqa: BLE001 - the layout is an extra; the style card stands without it
        grid = None
    if grid and (sum(grid["counts"]) >= 3 or not box):
        card["layout"] = grid
        if not box:                                  # a whole page: colours from many panels at once
            card["multi_panel"] = True
            card["use_colours"] = False
    card["suggested_style"] = suggest_style(card)
    return card


MATCH_DE = 8.0                   # a palette within this share-weighted CIEDE2000 is "matched"


def _continuous(a, bg):
    """A one-hue colour ramp (a feature plot's light-to-dark scale), snapped to the app's continuous maps:
    {key, name, delta_e, light, dark} or None. Needs most coloured pixels in one hue, spread over many lightness
    levels (a categorical fill and its edge make two levels, not a ramp)."""
    lab = _lab(a).reshape(-1, 3)
    diff = np.abs(a - bg).max(-1).reshape(-1)
    px = lab[(_chroma(lab) > 10) & (diff > 0.04)]
    if len(px) < 200:
        return None
    hue = np.degrees(np.arctan2(px[:, 2], px[:, 1])) % 360
    hist, edges = np.histogram(hue, bins=12, range=(0, 360))
    k = int(np.argmax(hist))
    sel = ((hue >= edges[k] - 30) & (hue < edges[k + 1] + 30)) | ((hue + 360 >= edges[k] - 30) & (hue + 360 < edges[k + 1] + 30))
    if sel.mean() < 0.6:
        return None
    ramp = px[sel]
    lh, _ = np.histogram(ramp[:, 0], bins=10, range=(20, 100))
    if (lh > 0.02 * len(ramp)).sum() < 5 or lh.max() > 0.5 * len(ramp):
        return None
    qs = [ramp[np.argsort(ramp[:, 0])][int(q * (len(ramp) - 1))] for q in (0.05, 0.25, 0.5, 0.75, 0.95)]
    best = None
    for key in FS.CONTINUOUS:
        cols = [_lab(_rgb(c)[None, :])[0] for c in FS.PALETTES[key]["colors"]]
        steps = [cols[i] + (cols[i + 1] - cols[i]) * t for i in range(len(cols) - 1) for t in np.linspace(0, 1, 8)]
        d = float(np.mean([min(delta_e(q, s) for s in steps) for q in qs]))
        if best is None or d < best[0]:
            best = (d, key)
    if best is None or best[0] > 12:
        return None
    return {"key": best[1], "name": FS.PALETTES[best[1]]["name"], "delta_e": round(best[0], 1),
            "light": _hex(_lab_to_rgb(qs[-1])), "dark": _hex(_lab_to_rgb(qs[0]))}


def suggest_style(card):
    """The built-in style (figstyle.BUILTIN_STYLES) the found tokens point to, or None: the chart type and the
    snapped example palette must agree (open circles back a violin or bar style up)."""
    pal = (card.get("palette") or {}).get("key")
    ct = (card.get("chart_type") or {}).get("value")
    cont = (card.get("continuous") or {}).get("key")
    if cont and not card.get("spines"):              # a colour ramp and no axes: a feature plot or heat map
        s = next((x for x in FS.BUILTIN_STYLES if x.get("continuous") == cont), None)
        if s:
            return {"slug": s["slug"], "name": s["name"], "why": f"a {FS.PALETTES[cont]['name']} colour scale"}
    for s in FS.BUILTIN_STYLES:
        if s.get("palette") and s["palette"] == pal and s["chart_type"] == ct and (card.get("palette") or {}).get("matched"):
            return {"slug": s["slug"], "name": s["name"], "why": f"{ct}, {FS.PALETTES[pal]['name'].lower()}"
                    + (", open circles" if card.get("open_points") else "")}
    return None


def to_edits(card, edits, scope="*", groups=(), preset=None):
    """The figure edits a confirmed card asks for (figedits.py), and notes on what the journal preset kept. scope:
    '*' for every panel, or a panel id. The card may have been edited in the app: its values win."""
    from . import figedits as FE
    ed = FE.normalize(edits)
    notes = []
    pal = card.get("palette") or {}
    found = card.get("group_colours") or [{"hex": c["hex"]} for c in card.get("colours") or []]
    if card.get("use_colours") and found and groups:
        cols = [c["hex"] for c in found]             # left to right, as the example's groups stand
        ed["colors"] = {**ed.get("colors", {}), **{g: cols[i] for i, g in enumerate(groups) if i < len(cols)}}
        notes.append("the example's colours, one per group from the left")
    elif card.get("multi_panel") and not pal.get("confirmed"):
        notes.append("a multi-panel figure: its colours mix many panels, so the palette is left as it is (choose "
                     "one in the card to apply it)")
    elif pal.get("key") in FS.CATEGORICAL:
        ed["palette"] = pal["key"]
        ed["colors"] = {}
        if FS.PALETTES[pal["key"]].get("cvd_safe") is False:
            notes.append(f"{pal['name']} is not colour-blind safe; the figure check flags it")
    ct = (card.get("chart_type") or {}).get("value")
    form = {"bar": "bar", "box": "box", "dots": "dots", "violin": "violin"}.get(ct)
    if form and card.get("spines") is None and not (card.get("chart_type") or {}).get("confirmed"):
        form = None                                  # no axes found: the chart type is only a guess
        notes.append("no axes found in the example: “Show data as” is left as it is")
    if (card.get("continuous") or {}).get("key") in FS.CONTINUOUS:
        ed["continuous"] = card["continuous"]["key"]
        notes.append(f"continuous colour map {card['continuous']['name']} (from the example's colour scale)")
    if form:
        ed["show_as"] = {**ed.get("show_as", {}), scope: form}
    elif ct == "line":
        notes.append("a line chart: group panels keep their form (lines are for curves and time courses)")
    det = dict((ed.get("details") or {}).get(scope) or {})
    if ct == "histogram":
        det["hist_layout"] = "stacked" if (card.get("chart_type") or {}).get("histogram_rows", 0) >= 2 else "overlay"
        notes.append("histograms: applies to the flow histogram panel; group panels keep their form")
    if card.get("open_points") is not None and form:
        det["point_fill"] = "open" if card["open_points"] else "solid"
    example_fills = bool(FS.PALETTES.get(pal.get("key") or "", {}).get("fills")) and not card.get("use_colours")
    if form in ("violin", "box", "bar") and (example_fills or (card.get("use_colours") and
                                                              any(c.get("fill") for c in found))):
        det["shape_fill"] = "tint"                   # a light fill under an edge of the group's colour
    if card.get("fill_alpha") is not None and form == "bar" and det.get("shape_fill") != "tint":
        det["bar_alpha"] = float(min(max(card["fill_alpha"], 0.0), 1.0))
    if card.get("spines") in ("box", "open"):
        det["spines"] = card["spines"]
    if card.get("grid") is not None:
        det["grid"] = "y" if card["grid"] else "none"
    if card.get("aspect"):
        det["aspect"] = float(min(max(card["aspect"], 0.4), 1.2))
    p = FS.preset(preset)
    if det.get("grid") == "y" and p["key"] in ("nature", "sciadv"):
        det["grid"] = "none"
        notes.append(f"gridlines left out: the {p['name']} format asks for none (the format wins)")
    ed["details"] = {**(ed.get("details") or {}), scope: det}
    if not card.get("background_white", True):
        notes.append("background kept white (journals print figures on white)")
    ed["match"] = {"palette": pal.get("key"), "chart_type": ct, "scope": scope, "notes": notes[:6]}
    return ed, notes
