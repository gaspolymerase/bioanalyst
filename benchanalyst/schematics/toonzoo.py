"""More organisms and objects built in 3D and drawn by toon rendering (toon.py), the way toonart draws the mouse and
the adult zebrafish: each is a set of simple parts (ellipsoids, round cones, cuts) posed and turned to a view, with
its markings painted on the 3D surface, so they wrap round the body in any view and recolour by part.

"zebrafish_larva_3d": pose {"view": "side" | "top" | "3/4", "pose": "swim" | "bend" (the tail swept to one side),
"dpf": 3 | 4 | 5 (a younger larva has a bigger yolk and no swim bladder yet), "scene": "dish" (mounted in a drop on
the floor of a dish), "colors": {"body", "fin", "yolk", "eye", "iris", "melanophore", "bladder", "ear", "dish"}}.
"fly_3d": pose {"view": "side" | "top" | "3/4" | "front", "pose": "stand" | "fly" (wings raised and spread),
"colors": {"body", "thorax", "abdomen", "band", "eye", "wing", "vein", "leg", "bristle"}}.
"worm_3d": pose {"view": "side" | "top" | "3/4", "pose": "crawl" | "straight" | "coil", "colors": {"body",
"pharynx", "gut", "eggs"}}. Crawling, the worm bends in its dorsal-ventral plane, so "side" shows the waves.
"organoid_3d": pose {"pose": "organoid" | "spheroid", "cut": true | "quarter" | "octant" (a wedge cut out toward
the viewer to show the lumen and the wall in section), "view": "3/4" | "side" | "top", "colors": {"epithelium",
"cytoplasm", "junction", "lumen", "nucleus", "granules", "cells", "core"}}.
"cell_cutaway_3d": pose {"view": "3/4" | "side" | "top", "cut": "quarter" | "octant", "colors": {"membrane",
"cytoplasm", "nucleus", "nucleolus", "mitochondria", "cristae", "er", "golgi", "vesicles"}}.
Every element takes "yaw" and "pitch" (degrees) to set its view by hand, and "shade" as the other toon elements do.
Without scipy and scikit-image each is drawn as its flat element instead, with a note.
"""

from __future__ import annotations

import math
from functools import lru_cache

import numpy as np

from . import glyphs as G
from . import styles as S
from . import toon as T
from . import toonart as TA

ELL, CONE, Pt = T.ELL, T.CONE, T.Part


# ------------------------------------------------------------------ shared


def _v(*a):
    return np.array(a, float)


def _soft(palette):
    """An element's own colours, held to the soft rule (styles.soften) like every colour an element carries."""
    return {k: S.soften(v) for k, v in palette.items()}


def _num(p, key, d):
    try:
        return float(p.p.get(key, d))
    except (TypeError, ValueError):
        return d


def _view(p, views, default):
    yaw, pitch = views.get(str(p.p.get("view") or default), views[default])
    return _num(p, "yaw", yaw), _num(p, "pitch", pitch)


def _colors(p, base, tint="body", role="organism"):
    """The element's colours: its own palette; an element given a colour of its own tints the part named tint;
    pose {"colors": {part: colour}} recolours any part it names."""
    cols = dict(base)
    if tint and not p.natural:
        cols[tint] = p.color
    own = p.p.get("colors") if isinstance(p.p.get("colors"), dict) else {}
    for k, v in own.items():
        if k in cols:
            cols[k] = S.resolve_color(str(v), p.st, role)
    return cols


def _size(p, k=2.2, most=900):
    """The pixels across the render: finer for a long thin body (a larva, a worm), whose height is a small part of
    its length."""
    return int(max(260, min(most, k * max(p.w, p.h))))


def _draw(p, fn, *args):
    body, W, H = fn(*args)
    TA._place(p, body, W, H)


def _register(name, category, label, w, h, role, aliases, parts, fallback):
    def deco(fn):
        def draw(p):
            if not T.available():
                return TA._fallback(p, fallback, TA.NO_LIBS)
            return fn(p)
        G.glyph(name, category, label, w, h, role, aliases=aliases)(draw)
        G.GLYPHS[name].extra["parts"] = list(parts)
        G.GLYPHS[name].extra["guide"] = False        # the guides are full: found by name, alias and catalogue
        return fn
    return deco


def _sway(x, bend, start=6.0, k=0.022):
    """The spine's sideways offset and its turn (degrees) at x for a body bent to one side: the head stays put,
    everything behind `start` sweeps (as toonart's fish)."""
    xx = min(x - start, 0)
    return bend * k * xx * xx, -math.degrees(math.atan(bend * 2 * k * xx))


# ------------------------------------------------------------------ zebrafish larva
#
# A 3-5 day larva, about 4 mm long: 1 model unit is 40 micrometres, x to the snout, y up. The body is see-through in
# life, so it is drawn in a pale tone, with what shows through it painted on: the swim bladder, the notochord and
# the melanophores in their dorsal, ventral, lateral and yolk stripes.

LARVA_BODY = ((33.5, (4.6, 3.6, 3.7), -10), (27.0, (8.0, 4.7, 4.5), -2), (19.0, (7.0, 4.5, 3.7), 0),
              (4.0, (17.0, 4.1, 2.8), 0), (-26.0, (22.0, 3.0, 1.6), 0), (-46.0, (12.0, 1.5, 0.85), 0))
LARVA_COLORS = _soft({"body": "#EFE9DC", "fin": "#F5F3EC", "yolk": "#F0DDAA", "eye": "#3E3C45", "iris": "#B4AA8E",
                      "melanophore": "#5B545A", "bladder": "#B9C5CF", "notochord": "#E6DFCF", "ear": "#DCD3C0",
                      "dish": "#E6EEF1", "agarose": "#EEF3F2",
                      "edge": "#A3AEB5"})
LARVA_VIEWS = {"side": (0, 0), "top": (0, 89), "3/4": (-30, 22), "front": (-90, 8)}


def _larva_height(x):
    """The body's half height at x (an array), from the ellipsoids of the trunk and tail."""
    x = np.asarray(x, float)
    hs = [b[1] * np.sqrt(np.clip(1 - ((x - cx) / b[0]) ** 2, 0, None)) for cx, b, _ in LARVA_BODY]
    return np.maximum(np.max(hs, axis=0), 0.5)


def larva_rig(bend=0.0, dpf=5):
    """The parts of a larva. bend sweeps the tail to one side; dpf 3 or 4 gives the bigger yolk of a younger
    larva."""
    P = []
    for cx, b, pit in LARVA_BODY:
        z, yw = _sway(cx, bend, 10.0, 0.012)
        P.append(Pt(ELL, "body", (cx, 0, z), b, rot=(yw, pit, 0), k=3.0))
    for s in (1, -1):                               # big eyes, standing out at the sides of the head
        P.append(Pt(ELL, "iris", (28.6, 0.5, s * 4.0), (3.6, 3.4, 3.0), rot=(s * 12, 0, 0), k=0.6))
        P.append(Pt(ELL, "eye", (28.75, 0.55, s * 4.9), (3.3, 3.15, 2.7), rot=(s * 12, 0, 0), k=0.2))
    young = max(0.0, min(1.0, (5 - dpf) / 2))       # 5 dpf: 0, 3 dpf: 1
    P.append(Pt(ELL, "yolk", (13.5 - 1.5 * young, -3.8 - 1.2 * young, 0),
                (8.5 + 4 * young, 3.3 + 1.9 * young, 3.3 + 1.5 * young), rot=(0, -4, 0), k=1.6))
    P.append(Pt(CONE, "yolk", (7.0, -3.6 - 0.6 * young, 0), (-3.0 - 9 * young, -3.3, _sway(-5, bend, 10, .012)[0]),
                2.2 + 0.7 * young, 1.2, k=1.2))
    # the median fin fold: a thin sheet round the tail, from the back of the trunk round to behind the anus, in
    # pieces so that it bends with the tail
    def ramp(x, a, b):                              # 0 at a, 1 at b, smooth between
        t = min(max((x - a) / (b - a), 0.0), 1.0)
        return t * t * (3 - 2 * t)
    for xm in np.linspace(1, -55, 57):              # long pieces, much overlapped, so the edge runs smooth
        extra = -0.6 + 3.3 * ramp(xm, 3, -40) ** 0.8
        if xm < -44:                                 # round at the end of the tail
            extra *= math.sqrt(max(1 - ((xm + 44) / 18) ** 2, 0.05))
        top = _larva_height(xm) + extra
        low = _larva_height(xm) + extra * ramp(xm, -4, -16) - 1.0 * (1 - ramp(xm, -4, -16))   # below: behind the anus
        z, yw = _sway(xm, bend, 10.0, 0.012)
        P.append(Pt(ELL, "fin", (xm, (top - low) / 2, z), (6.0, (top + low) / 2, 0.42), rot=(yw, 0, 0), k=0.3))
    for s in (1, -1):                               # the pectoral fins, small and spread back
        P.append(Pt(ELL, "fin", (14.6, -0.6, s * 3.2), (2.2, 1.25, 0.35), rot=(s * 28, -18, s * 12), k=0.5))
    return P


def _through(xyz, d, centres, radii):
    """Which surface points see, along the line of sight d, into one of a set of spheres inside the body: how a
    structure shows through a see-through body (a swim bladder, a gut, a row of pigment cells), in any view."""
    xyz = np.asarray(xyz, float)
    C = np.asarray(centres, float).reshape(-1, 3)
    R2 = np.asarray(radii, float).reshape(-1) ** 2
    hit = np.zeros(len(xyz), bool)
    for k in range(0, len(C), 48):
        q = C[None, k:k + 48] - xyz[:, None]
        t = q @ d
        hit |= ((q * q).sum(-1) - t * t < R2[None, k:k + 48]).any(1)
    return hit


def _through_ell(xyz, d, c, r):
    """The same for one ellipsoid (axes along x, y, z)."""
    r = np.asarray(r, float)
    q = (np.asarray(xyz, float) - np.asarray(c, float)) / r
    e = np.asarray(d, float) / r
    e /= np.linalg.norm(e)
    t = q @ e
    return (q * q).sum(1) - t * t < 1


def _sight(yaw, pitch):
    """The line of sight in model coordinates."""
    return T._rot(yaw, pitch, 0.0).T @ _v(0, 0, 1)


def _larva_paint(bend, dpf, rich, d, grain):
    """The patterns painted on the larva: the melanophores (pigment cells) of its dorsal, ventral, lateral and yolk
    stripes, and the swim bladder, the ears (otic vesicles) and, drawn large, the notochord, all seen through the
    pale body along the line of sight d. grain: the smallest mark, in model units, that the picture can hold."""
    rng = np.random.default_rng(5)

    def sway(x):
        return np.array([_sway(v, bend, 10.0, 0.012)[0] for v in np.atleast_1d(x)]) if bend else np.zeros_like(x)

    def row(x0, x1, yfn, zs, gap, rad):
        xs = np.arange(x0, x1, gap)
        xs = xs + rng.uniform(-0.3, 0.3, len(xs)) * gap
        keep = rng.uniform(0, 1, len(xs)) > 0.18                     # a gap here and there, as in life
        xs = xs[keep]
        pts, rr = [], []
        for z in zs:
            pts += [np.stack([xs, yfn(xs), z(xs) if callable(z) else np.full_like(xs, z)], 1)]
            rr += [np.maximum(rad * rng.uniform(0.75, 1.2, len(xs)), grain)]
        P = np.concatenate(pts)
        P[:, 2] += sway(P[:, 0])
        return P, np.concatenate(rr)

    H = _larva_height
    line = max(0.3, grain)                                          # a continuous thread of pigment
    xs = np.linspace(-50, 16, 120)
    dors = (np.stack([xs, 0.8 * H(xs), sway(xs)], 1), np.full(len(xs), line))
    xs = np.linspace(-50, 1, 90)
    vent = (np.stack([xs, -0.82 * H(xs), sway(xs)], 1), np.full(len(xs), line))
    beads = [dors, vent]
    if rich:                                                        # the pigment cells along the threads
        beads += [row(-48, 15, lambda x: 0.8 * H(x), (0,), 3.1, 0.62), row(-48, 0, lambda x: -0.82 * H(x), (0,), 3.1,
                                                                             0.62)]
        half = lambda x: 0.92 * np.interp(x, [-60, -40, -20, 0, 10], [0.7, 1.2, 1.6, 2.7, 2.9])   # half width
        beads.append(row(-38, -4, lambda x: 0.05 * H(x), (half, lambda x: -half(x)), 5.5, 0.42))
    head = np.array([(23.5, 0.55 * H(23.5), 1.5), (21.5, 0.6 * H(21.5), -1.8), (18.5, 0.62 * H(18.5), 0.3),
                     (15.5, 0.65 * H(15.5), -1.1), (16.5, 0.65 * H(16.5), 1.6)])
    head_r = np.full(len(head), max(0.62, grain))
    yc, yr = (-3.8, 3.3) if dpf >= 5 else (-5.0, 5.2)
    yolk = row(3, 18, lambda x: np.full_like(x, yc - 0.55 * yr), (1.4, -1.4), 3.6, 0.55)

    def melano(xyz):
        m = _through(xyz, d, head, head_r)
        for b in beads:
            m |= _through(xyz, d, *b)
        return m

    def yolk_spots(xyz):
        return _through(xyz, d, *yolk)

    def bladder(xyz):
        q = xyz - np.stack([np.zeros(len(xyz)), np.zeros(len(xyz)), sway(xyz[:, 0])], 1)
        return _through_ell(q, d, (8.8, 0.9, 0), (4.3, 2.2, 2.0))

    def ear(xyz):
        q = xyz - np.stack([np.zeros(len(xyz)), np.zeros(len(xyz)), sway(xyz[:, 0])], 1)
        return _through_ell(q, d, (21.2, 1.3, 2.3), (1.7, 1.5, 1.3)) | \
            _through_ell(q, d, (21.2, 1.3, -2.3), (1.7, 1.5, 1.3))

    xs = np.linspace(-53, 14, 90)
    cord = (np.stack([xs, 0.1 * H(xs), sway(xs)], 1), np.maximum(0.2 * H(xs), grain))

    def notochord(xyz):
        return _through(xyz, d, *cord)

    rules = [("body", "melanophore", melano), ("yolk", "melanophore", yolk_spots), ("body", "ear", ear)]
    if dpf >= 5:
        rules.append(("body", "bladder", bladder))
    if rich:
        rules.append(("body", "notochord", notochord))
    return tuple(rules)


def _dish(yaw, pitch, col, y0=-9.0):
    """A larva mounted on the floor of a dish: the floor round it and a low dome of agarose over it, see-through."""
    th = np.linspace(0, 2 * math.pi, 73)[:-1]
    floor = {"pts": [_v(-8 + 74 * math.cos(a), y0, 46 * math.sin(a)) for a in th], "fill": col["dish"],
             "stroke": col["edge"], "width": 0.9, "bias": -1e4}
    drop = {"pts": [_v(-8 + 60 * math.cos(a), y0 + 0.2, 30 * math.sin(a)) for a in th], "fill": col["agarose"],
            "stroke": col["edge"], "width": 0.6, "bias": -9e3}
    return [floor, drop], []


@lru_cache(maxsize=32)
def _larva_body(pose, dpf, yaw, pitch, size, cols, line_w, place, shade, rich):
    bend = {"bend": 1.0, "turn": 1.0, "c_start": 1.6}.get(pose, 0.0)
    parts = larva_rig(bend, dpf)
    col = dict(cols)
    under, over = _dish(yaw, pitch, col) if place == "dish" else ([], [])
    if place == "dish":                              # lying on the floor, it casts its shadow on it
        L, C, h = S.to_oklch(col["dish"])
        tone = S.from_oklch(max(L - 0.1, 0.3), C + 0.01, h)
        under += [dict(f, fill=tone, opacity=0.8, bias=-5e3) for f in T.ground_shadow(parts, y0=-8.8, cell=0.5)]
    return T.draw_body(parts, col, yaw=yaw, pitch=pitch, size=size, line_w=line_w, shade=shade, group=True,
                       no_folds=("fin", "iris", "eye", "yolk"),
                       patterns=_larva_paint(bend, dpf, rich, _sight(yaw, pitch), 2.1 * 100 / size),
                       under=under, over=over, folds=0, tidy=True)


@_register("zebrafish_larva_3d", "organisms", "Zebrafish larva (3D, 3-5 dpf)", 64, 20, "organism",
           ("zebrafish_larva_toon", "larva_3d", "zebrafish_larva3d", "larval_zebrafish_3d"),
           ("body", "fin", "yolk", "eye", "iris", "melanophore", "bladder", "ear", "notochord", "dish"),
           "zebrafish_larva")
def _zebrafish_larva3d(p):
    place = "dish" if str(p.p.get("scene") or "").lower() in ("dish", "drop", "agarose", "mounted") else "none"
    yaw, pitch = _view(p, LARVA_VIEWS, "3/4" if place == "dish" and "view" not in p.p else "side")
    try:
        dpf = int(float(p.p.get("dpf", 5)))
    except (TypeError, ValueError):
        dpf = 5
    cols = _colors(p, LARVA_COLORS)
    own = p.p.get("colors") if isinstance(p.p.get("colors"), dict) else {}
    if p.st.dark:                                    # the dish steps back on a dark ground
        cols.update({k: TA.DARK_PROPS[k] for k in ("dish", "agarose") if k not in own})
    size = _size(p, 4.0, 1100)
    _draw(p, _larva_body, str(p.p.get("pose") or "swim"), max(3, min(5, dpf)), yaw, pitch, size,
          tuple(sorted(cols.items())), max(0.8, size / 520), place, TA._shade(p), p.rich)


# ------------------------------------------------------------------ fruit fly
#
# An adult Drosophila, about 2.5 mm long: 1 model unit is 50 micrometres, x to the head, y up, standing on the ground
# at y = FLY_GROUND. The wings are clear in life; where one lies over the body, the body shows through it (painted
# on the wing in a tone of the wing and the body together).

FLY_GROUND = -12.5
FLY_COLORS = _soft({"body": "#CFAE78", "thorax": "#B8956A", "abdomen": "#DDBE86", "band": "#6E5442",
                    "eye": "#C4564C", "wing": "#EDF1F3", "vein": "#A7B0B6", "leg": "#B0905F", "bristle": "#3F3630",
                    "wing_over": "#DCD3BF", "wing_band": "#B7AEA2"})
FLY_VIEWS = {"side": (0, 4), "top": (0, 89), "3/4": (-35, 35), "front": (-90, 10), "back": (90, 20)}
FLY_ABDOMEN = ((-12.0, -0.8, 0.0), (11.5, 6.8, 7.4), -9.0)          # centre, radii, pitch


FLY_WING = (21.5, 0.34, 8.0)                                        # half length, half thickness, half width


def _wing_frame(side, spread):
    """A wing's centre and its rotation (yaw, pitch, roll for toon.Part): folded back over the abdomen (spread 0)
    or held out to the side (spread 1). Its own x axis points to the hinge, its z axis to the front edge."""
    yaw = side * (14 + 66 * spread)                  # degrees away from straight back
    lift = 5 + 38 * spread
    a, l = math.radians(yaw), math.radians(lift)
    back = _v(-math.cos(a) * math.cos(l), math.sin(l), math.sin(a) * math.cos(l))
    hinge = _v(-0.5, 6.9, side * 2.4)
    return hinge + back * (FLY_WING[0] - 1.0), (yaw, -lift, -side * (14 - 10 * spread))


def _wing_local(xyz, side, spread):
    """Points in a wing's own frame: (along it from the hinge, across it toward the front edge, off its plane)."""
    c, rot = _wing_frame(side, spread)
    R = T._rot_xyz(*rot)
    q = (np.asarray(xyz, float) - c) @ R
    return FLY_WING[0] - q[:, 0], q[:, 2] * side, q[:, 1]


def fly_rig(spread=0.0, legs_up=0.0):
    """The parts of a fly, and its bristles and aristae as 3D lines. spread opens the wings (0 folded over the
    back, 1 held out as in flight); legs_up draws the legs in under the body."""
    P = [Pt(ELL, "thorax", (6.0, 2.2, 0), (9.6, 7.6, 8.2), rot=(0, 10, 0), k=2.5),
         Pt(ELL, "thorax", (-3.2, 6.6, 0), (3.6, 2.0, 3.6), rot=(0, -6, 0), k=1.5),      # the scutellum
         Pt(ELL, "body", (16.6, 2.6, 0), (4.0, 6.0, 7.4), rot=(0, 4, 0), k=1.6)]         # the head
    c, r, pit = FLY_ABDOMEN
    P.append(Pt(ELL, "abdomen", c, r, rot=(0, pit, 0), k=3.0))
    P.append(Pt(ELL, "abdomen", (-21.5, -2.6, 0), (4.6, 4.0, 4.6), rot=(0, -14, 0), k=3.0))
    for s in (1, -1):
        P.append(Pt(ELL, "eye", (17.4, 2.9, s * 5.0), (4.3, 5.5, 3.2), rot=(s * 10, 4, 0), k=0.5))
        P.append(Pt(ELL, "body", (21.3, 3.6, s * 1.4), (1.3, 1.6, 1.0), k=0.4))         # antenna
    P.append(Pt(CONE, "body", (18.6, -2.4, 0), (19.6, -4.6, 0), 1.5, 1.2, k=0.8))        # proboscis
    # the legs: from the underside of the thorax, front pair forward, hind pair back, feet on the ground
    hips = ((9.5, 14), (6.0, -8), (2.5, -32))
    for s in (1, -1):
        for (hx, ang) in hips:
            hip = _v(hx, -3.2, s * 2.2)
            a = math.radians(ang)
            out = _v(math.sin(a) * 0.9, 0, s * math.cos(a))
            fwd = _v(math.copysign(1, ang) if abs(ang) > 10 else 0.3, 0, 0)
            knee = hip + out * 7.5 + _v(0, 2.5 - 5 * legs_up, 0) + fwd * 2.0
            ankle = knee + out * 4.5 + _v(0, FLY_GROUND + 1.0 - knee[1], 0) * (1 - 0.7 * legs_up) + fwd * 3.0
            toe = ankle + out * 3.0 + fwd * 3.2 + _v(0, -0.7 * (1 - legs_up), 0)
            P += [Pt(CONE, "leg", tuple(hip), tuple(knee), 1.05, 0.8, k=0.6),
                  Pt(CONE, "leg", tuple(knee), tuple(ankle), 0.75, 0.55, k=0.3),
                  Pt(CONE, "leg", tuple(ankle), tuple(toe), 0.5, 0.38, k=0.2)]
    for s in (1, -1):                                  # the halteres, small knobs behind the wings
        P.append(Pt(CONE, "thorax", (-1.5, 2.5, s * 5.6), (-3.8, 2.0, s * 7.2), 0.45, 0.45, k=0.3))
        P.append(Pt(ELL, "thorax", (-4.2, 2.0, s * 7.5), (0.9, 0.9, 0.9), k=0.3))
    for s in (1, -1):                                  # the wings: thin, clear, longer than the abdomen
        centre, rot = _wing_frame(s, spread)
        P.append(Pt(ELL, "wing", tuple(centre), FLY_WING, rot=rot, k=0.6))
    strokes = []
    rng = np.random.default_rng(3)
    for (x, z) in ((10.5, 2.5), (10.5, -2.5), (6.0, 3.6), (6.0, -3.6), (2.0, 2.0), (2.0, -2.0), (4.5, 6.2),
                   (4.5, -6.2), (8.5, 6.0), (8.5, -6.0)):
        root = _v(x, 2.2 + 7.6 * math.sqrt(max(0.0, 1 - ((x - 6) / 9.6) ** 2 - (z / 8.2) ** 2)) - 0.3, z)
        tip = root + _v(-3.6, 1.6, z * 0.12) + rng.uniform(-0.4, 0.4, 3)
        strokes.append(([root, (root + tip) / 2 + _v(0, 0.4, 0), tip], "bristle", 0.55))
    for z in (1.6, -1.6):                              # the scutellar pair, long and crossing back
        root = _v(-5.6, 7.6, z)
        strokes.append(([root, root + _v(-2.5, 1.0, -z * 0.2), root + _v(-5.5, 1.2, -z * 0.55)], "bristle", 0.6))
    for s in (1, -1):                                  # the aristae, feathery bristles of the antennae
        root = _v(22.0, 4.2, s * 1.6)
        strokes.append(([root, root + _v(2.0, 2.4, s * 1.2), root + _v(3.0, 4.6, s * 2.0)], "bristle", 0.45))
    for (x, z) in ((16.0, 2.2), (16.0, -2.2), (14.6, 3.6), (14.6, -3.6)):   # on the top of the head
        root = _v(x, 8.4, z)
        strokes.append(([root, root + _v(-1.2, 1.8, z * 0.2), root + _v(-3.0, 2.6, z * 0.35)], "bristle", 0.5))
    return P, strokes


def _rot_pitch(q, pit):
    """Points turned into the frame of an ellipsoid pitched by pit degrees (about z)."""
    a = math.radians(pit)
    c, s = math.cos(a), math.sin(a)
    return np.stack([c * q[:, 0] + s * q[:, 1], -s * q[:, 0] + c * q[:, 1], q[:, 2]], 1)


def _abdomen_hit(xyz, d):
    """Where the line of sight through each point meets the abdomen (the first surface seen behind the point), or
    nan; the abdomen is taken as its main ellipsoid."""
    c, r, pit = FLY_ABDOMEN
    q = _rot_pitch(np.asarray(xyz, float) - c, pit) / r
    e = _rot_pitch(np.asarray(d, float)[None, :], pit)[0] / r
    a, b, cc = e @ e, q @ e, (q * q).sum(1) - 1
    disc = b * b - a * cc
    t = (-b + np.sqrt(np.where(disc > 0, disc, np.nan))) / a       # toward the viewer along d: the near side
    t2 = (-b - np.sqrt(np.where(disc > 0, disc, np.nan))) / a
    tt = np.where(t < 0, t, t2)                                     # the surface behind the point (away from d)
    tt = np.where(np.isfinite(tt) & (tt <= 0), tt, np.nan)
    return np.asarray(xyz, float) + tt[:, None] * np.asarray(d, float)[None, :]


def _bands(xyz):
    """The dark bands across the back of each segment of the abdomen (not underneath)."""
    c, r, pit = FLY_ABDOMEN
    q = _rot_pitch(np.asarray(xyz, float) - c, pit)
    x, y, z = q[:, 0], q[:, 1], q[:, 2]
    seg = np.mod((x + 7.5) / 4.2, 1.0)
    under = y < -0.45 * r[1] + 0.25 * np.abs(z)
    width = 0.42 + 0.16 * (y / r[1])                                # the band narrows down the sides
    return (seg > 1 - width) & (x < 6.5) & ~under


def _fly_paint(d, spread, grain):
    """The bands on the abdomen, the veins on the wings, and the body seen through the wings."""
    # the veins in a wing's own frame (along from the hinge, across toward the front edge): L2 to L5 fanning out
    # from the base to the margin, and the two cross-veins between them
    L = 2 * FLY_WING[0]
    VEINS = (((2, 1.2), (27, 6.2)), ((2, 0.6), (L - 1.2, 2.2)), ((3, -0.3), (L - 2.0, -2.6)),
             ((3, -1.2), (33, -6.6)), ((2, 1.6), (12, 7.0)), ((16.5, 2.2), (17.0, -0.9)), ((26.5, -1.6), (25.5, -4.6)))

    def veins(xyz):
        out = np.zeros(len(xyz), bool)
        for s in (1, -1):
            u, w, off = _wing_local(xyz, s, spread)
            on = (np.abs(off) < 1.2) & ((u - FLY_WING[0]) ** 2 / FLY_WING[0] ** 2 + w * w / FLY_WING[2] ** 2 < 0.93)
            for (u0, w0), (u1, w1) in VEINS:
                du, dw = u1 - u0, w1 - w0
                t = np.clip(((u - u0) * du + (w - w0) * dw) / (du * du + dw * dw), 0, 1)
                out |= on & (np.hypot(u - u0 - t * du, w - w0 - t * dw) < grain)
        return out

    def over(xyz):                                                  # the body seen through the wing
        hit = _abdomen_hit(xyz, d)
        return np.isfinite(hit[:, 0])

    def over_band(xyz):
        hit = _abdomen_hit(xyz, d)
        ok = np.isfinite(hit[:, 0])
        m = np.zeros(len(xyz), bool)
        m[ok] = _bands(hit[ok])
        return m

    return (("abdomen", "band", _bands), ("wing", "vein", veins), ("wing", "wing_band", over_band),
            ("wing", "wing_over", over))


@lru_cache(maxsize=32)
def _fly_body(pose, yaw, pitch, size, cols, line_w, shade):
    spread = {"fly": 1.0, "flight": 1.0, "spread": 0.6}.get(pose, 0.0)
    parts, strokes = fly_rig(spread, 1.0 if pose in ("fly", "flight") else 0.0)
    grain = max(0.3, 1.9 * (85 if spread else 62) / size)
    return T.draw_body(parts, dict(cols), yaw=yaw, pitch=pitch, size=size, line_w=line_w, shade=shade, group=True,
                       strokes=strokes, tidy=True, patterns=_fly_paint(_sight(yaw, pitch), spread, grain), folds=0)


@_register("fly_3d", "organisms", "Fruit fly (3D, Drosophila)", 44, 36, "organism",
           ("fly_toon", "drosophila_3d", "fly3d", "fruit_fly_3d"),
           ("body", "thorax", "abdomen", "band", "eye", "wing", "vein", "leg", "bristle"), "fly")
def _fly3d(p):
    yaw, pitch = _view(p, FLY_VIEWS, "3/4")
    cols = _colors(p, FLY_COLORS)
    if not p.natural:                                 # the element's own colour: the whole body in its tones
        cols.update(thorax=S.darker(p.color, 0.08), abdomen=S.lighter(p.color, 0.15), leg=S.darker(p.color, 0.12))
    cols["wing_over"] = S.mix(cols["wing"], cols["abdomen"], 0.42)
    cols["wing_band"] = S.mix(cols["wing"], cols["band"], 0.38)
    size = _size(p, 2.6)
    _draw(p, _fly_body, str(p.p.get("pose") or "stand"), yaw, pitch, size, tuple(sorted(cols.items())),
          max(0.8, size / 520), TA._shade(p))


# ------------------------------------------------------------------ C. elegans
#
# An adult hermaphrodite, about 1.1 mm long: 1 model unit is 10 micrometres. The body is a smooth tube, blunt at the
# head and drawn out to a fine point at the tail, following its spine; crawling, it bends in waves in its
# dorsal-ventral plane (x, y here), so the side view shows them. What shows through the cuticle is painted on: the
# pharynx with its two bulbs, the gut, and the eggs in the uterus either side of the vulva.

WORM_L, WORM_R = 110.0, 3.4
WORM_COLORS = _soft({"body": "#E9E1D3", "pharynx": "#D9AEA6", "gut": "#E3D4B2", "eggs": "#C3D1BD",
                     "plate": "#EEE9DC", "edge": "#A9A39A"})
WORM_VIEWS = {"side": (0, 0), "top": (0, 89), "3/4": (-25, 32)}
WORM_POSES = {"crawl": (0.62, 0.0), "straight": (0.06, 0.0), "coil": (0.0, 1.0)}


def _worm_radius(u):
    """The body's radius along it (u from 0 at the head to 1 at the tip of the tail)."""
    u = np.asarray(u, float)
    head = WORM_R * (0.32 + 0.68 * np.clip(u / 0.14, 0, 1) ** 0.55)
    tail = np.where(u < 0.8, WORM_R, np.where(u < 0.9, WORM_R * (1 - 5.0 * (u - 0.8)),
                                              WORM_R * (0.5 - 4.4 * (u - 0.9))))
    return np.minimum(head, tail)


def worm_spine(wave=0.62, coil=0.0, n=130):
    """Points along the spine from the head (s = 0) to the tail, and the arc length of each. wave: the largest
    turn of the body (radians) in its crawling waves; coil: 1 curls it round into a loop (an omega turn)."""
    s = np.linspace(0, WORM_L, n)
    lam = 0.66 * WORM_L
    theta = wave * np.sin(2 * math.pi * s / lam + 0.9) + coil * 5.2 * s / WORM_L
    ds = s[1] - s[0]
    d = np.stack([np.cos(theta), np.sin(theta), np.zeros_like(s)], 1)
    pts = -np.concatenate([[np.zeros(3)], np.cumsum(d[:-1] * ds, 0)])       # from the head back
    if coil:                                           # the tail passes beside the head, not through it
        pts[:, 2] += coil * 7.0 * (s / WORM_L) ** 2
    pts -= pts.mean(0)
    return pts, s


def worm_rig(wave=0.62, coil=0.0):
    pts, s = worm_spine(wave, coil)
    r = _worm_radius(s / WORM_L)
    P = []
    for i in range(len(pts) - 1):
        P.append(Pt(CONE, "body", tuple(pts[i]), tuple(pts[i + 1]), max(r[i], 0.18), max(r[i + 1], 0.15),
                    k=0.2))
    return P


def _worm_paint(wave, coil, d, grain):
    pts, s = worm_spine(wave, coil, 240)
    u = s / WORM_L
    R = _worm_radius(u)

    def along(u0, u1, rad):
        m = (u >= u0) & (u <= u1)
        return pts[m], np.maximum(rad(u[m]), grain)

    # the pharynx: a thin tube from the mouth with a middle bulb (metacorpus) and a terminal bulb
    def pharynx_r(x):
        bulbs = 0.62 * np.exp(-((x - 0.065) / 0.016) ** 2) + 0.78 * np.exp(-((x - 0.122) / 0.017) ** 2)
        return WORM_R * np.maximum(0.3, bulbs) * np.minimum(1, _worm_radius(x) / WORM_R + 0.2)
    phar = along(0.01, 0.14, pharynx_r)
    gut = along(0.145, 0.86, lambda x: 0.46 * _worm_radius(x))
    # eggs in the uterus either side of the vulva (the middle of the body), toward the ventral side
    eggs_c, eggs_r = [], []
    for k, uu in enumerate((0.33, 0.375, 0.42, 0.465, 0.535, 0.58, 0.625, 0.67)):
        i = int(np.argmin(np.abs(u - uu)))
        t = pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]
        t /= np.linalg.norm(t)
        ventral = np.cross(_v(0, 0, 1), t)             # the side the vulva opens on (down the page, side on)
        c0 = pts[i] + ventral * (0.2 + 0.12 * (k % 2)) * R[i] + _v(0, 0, 0.3 * R[i])
        rr = max(1.35, grain)
        eggs_c += [c0 + t * 0.75, c0, c0 - t * 0.75]      # an oval egg, about 50 by 30 micrometres
        eggs_r += [rr * 0.92, rr, rr * 0.92]

    def pharynx(xyz):
        return _through(xyz, d, *phar)

    def gut_(xyz):
        return _through(xyz, d, *gut)

    def eggs(xyz):
        return _through(xyz, d, np.array(eggs_c), np.array(eggs_r))

    return (("body", "eggs", eggs), ("body", "pharynx", pharynx), ("body", "gut", gut_))


@lru_cache(maxsize=32)
def _worm_body(pose, yaw, pitch, size, cols, line_w, shade):
    wave, coil = WORM_POSES.get(pose, WORM_POSES["crawl"])
    parts = worm_rig(wave, coil)
    return T.draw_body(parts, dict(cols), yaw=yaw, pitch=pitch, size=size, line_w=line_w, shade=shade, group=True,
                       folds=0, tidy=True, patterns=_worm_paint(wave, coil, _sight(yaw, pitch), 1.6 * 120 / size))


@_register("worm_3d", "organisms", "C. elegans (3D, adult)", 64, 24, "organism",
           ("worm_toon", "c_elegans_3d", "worm3d", "nematode_3d", "elegans_3d"),
           ("body", "pharynx", "gut", "eggs"), "worm")
def _worm3d(p):
    yaw, pitch = _view(p, WORM_VIEWS, "side")
    cols = _colors(p, WORM_COLORS)
    size = _size(p, 3.6, 1100)
    _draw(p, _worm_body, str(p.p.get("pose") or "crawl"), yaw, pitch, size, tuple(sorted(cols.items())),
          max(0.8, size / 520), TA._shade(p))


# ------------------------------------------------------------------ cut open: an organoid and a cell
#
# The cut is a wedge carved out of the body (toon.half) on the side that faces the viewer, whatever the view, so the
# inside is always in sight: "quarter" takes a quarter round the upright axis, "octant" only its upper half (a lid
# stays on). What the cut passes through is painted on its flat faces from the 3D shapes inside (a nucleus, the
# nuclei of an epithelium), so a section reads like a section.


def _cut_normals(yaw, kind):
    """The normals of the planes that bound the wedge cut toward a viewer at this yaw."""
    h = T._rot(yaw, 0.0, 0.0).T @ _v(0, 0, 1)         # toward the viewer, level
    out = []
    for a in (45, -45):
        c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
        out.append(_v(c * h[0] + s * h[2], 0, -s * h[0] + c * h[2]))
    if kind == "octant":
        out.append(_v(0, 1, 0))
    return out


def _fib(n, seed=0):
    """n directions spread evenly over the sphere."""
    i = np.arange(n) + 0.5
    phi = np.arccos(1 - 2 * i / n)
    th = math.pi * (1 + 5 ** 0.5) * i + seed
    return np.stack([np.cos(th) * np.sin(phi), np.cos(phi), np.sin(th) * np.sin(phi)], 1)


ORGANOID_R, ORGANOID_WALL = 14.0, 3.4
ORGANOID_VIEWS = {"3/4": (-35, 28), "side": (0, 6), "top": (0, 89)}


def _organoid_buds(n=7):
    """The crypts' directions: spread round the cyst, none straight at the viewer or the floor."""
    rng = np.random.default_rng(11)
    dirs = _fib(n, 0.7)
    dirs[:, 1] *= 0.8
    dirs += rng.normal(0, 0.08, dirs.shape)
    return dirs / np.linalg.norm(dirs, axis=1, keepdims=True)


def _bud(i):
    """A crypt's reach from the centre and its half width: some long, some short."""
    return ORGANOID_R + (4.5, 8.0, 6.0, 9.5, 5.0, 7.0, 3.5)[i % 7], (4.5, 4.2, 4.8, 4.0, 4.6, 4.3, 4.9)[i % 7]


def organoid_rig(kind="organoid", cut=None):
    """An intestinal organoid (a cyst of epithelium round a lumen, budding crypts) or a spheroid (a solid ball of
    cells). cut: (corner, normals) of a wedge to carve out, or None."""
    R, wall = ORGANOID_R, ORGANOID_WALL
    if kind == "spheroid":
        P = [Pt(ELL, "cells", (0, 0, 0), (R - 1.2,) * 3, k=1.0)]
        for d in _fib(150, 0.3):                      # the outer cells, each bulging a little
            P.append(Pt(ELL, "cells", tuple(d * (R - 1.9)), (2.2, 2.2, 2.2), k=0.9))
        if cut:
            P.append(T.half("cytoplasm", cut[0], *cut[1]))
        return P
    P = [Pt(ELL, "epithelium", (0, 0, 0), (R, R * 0.94, R), k=3.0)]
    buds = _organoid_buds(7)
    for i, d in enumerate(buds):
        reach, w = _bud(i)
        P.append(Pt(CONE, "epithelium", tuple(d * R * 0.55), tuple(d * reach), w + 0.3, w - 0.4, k=3.2))
        P.append(Pt(ELL, "epithelium", tuple(d * (reach + 0.6)), (w + 0.2,) * 3, k=2.0))
    P.append(Pt(ELL, "lumen", (0, 0, 0), (R - wall, R * 0.94 - wall, R - wall), k=1.2, sub=True))
    for i, d in enumerate(buds):                      # each crypt's narrow lumen, opening into the middle
        reach, _w = _bud(i)
        P.append(Pt(CONE, "lumen", tuple(d * (R - wall - 1)), tuple(d * (reach + 0.4)), 1.7, 1.2, k=1.0,
                    sub=True))
    if cut:
        P.append(T.half("cytoplasm", cut[0], *cut[1]))
    return P


def _to_surface(parts, pts, steps=5):
    """Points moved onto the body's surface along its distance field (inside or out), and the distance each had to
    go: how a point in a wall finds the patch of surface above it."""
    q = np.asarray(pts, float).copy()
    e = 0.05
    for _ in range(steps):
        d = T.field(parts, q)[0]
        g = np.stack([(T.field(parts, q + e * a)[0] - T.field(parts, q - e * a)[0]) / (2 * e)
                      for a in np.eye(3)], 1)
        q -= (d / np.maximum((g * g).sum(1), 1e-6))[:, None] * g
    return q


@lru_cache(maxsize=4)
def _surface_seeds(kind, spacing):
    """Points spread over the outer surface about `spacing` apart: one per cell (kept, as they cost a little)."""
    parts = [q for q in organoid_rig(kind) if not q.sub]
    rng = np.random.default_rng(4)
    if kind == "spheroid":                                # the cells are the bumps themselves
        return np.array([q.a for q in parts[1:]], float) * (ORGANOID_R + 0.2) / (ORGANOID_R - 1.9)
    box = ORGANOID_R + 14
    cand = _to_surface(parts, rng.uniform(-box, box, (9000, 3)))
    cand = cand[np.abs(T.field(parts, cand)[0]) < 0.2]
    keep = []                                             # thin them out to one every `spacing` (dart throwing)
    from scipy.spatial import cKDTree
    for pnt in cand[rng.permutation(len(cand))]:
        if not keep or cKDTree(np.array(keep)).query(pnt)[0] > spacing:
            keep.append(pnt)
        if len(keep) > 900:
            break
    return np.array(keep)


def _organoid_paint(kind, rich, grain, outer):
    """Cell borders on the outer surface and granular (Paneth) cells at the bottom of each crypt; on the cut faces
    the wall in section, one column of cells after another, each with its nucleus toward the outside; a spheroid's
    section is packed with cells round a pale necrotic core."""
    from scipy.spatial import cKDTree
    spacing = 2.5
    seeds = _surface_seeds(kind, spacing)
    rng = np.random.default_rng(8)
    if kind == "spheroid":                                # the inside of a spheroid: cells packed through it
        inner = rng.uniform(-ORGANOID_R, ORGANOID_R, (2600, 3))
        inner = inner[np.linalg.norm(inner, axis=1) < ORGANOID_R - 2.0]
        sel = []
        for pnt in inner:
            if not sel or np.min(np.linalg.norm(np.array(sel) - pnt, axis=1)) > 2.3:
                sel.append(pnt)
        seeds = np.concatenate([seeds, np.array(sel)])
    tree = cKDTree(seeds)
    line = max(0.2, 0.5 * grain)

    def cell_of(xyz):
        (d1, d2), (i1, _i2) = tree.query(xyz, 2)[0].T, tree.query(xyz, 2)[1].T
        return d1, d2, i1

    def junction(xyz):
        d1, d2, _ = cell_of(xyz)
        return d2 - d1 < 2 * line

    tips = np.array([d * (_bud(i)[0] + 0.8 + _bud(i)[1]) for i, d in enumerate(_organoid_buds())])
    paneth = np.zeros(len(seeds), bool)
    if kind == "organoid":
        near = np.min(np.linalg.norm(seeds[:, None] - tips[None], axis=2), axis=1) < 4.2
        paneth = near & (rng.uniform(0, 1, len(seeds)) < 0.6)

    def granules(xyz):                                    # whole cells at the bottom of each crypt
        return paneth[cell_of(xyz)[2]]

    def wall_cells(xyz):                                  # the cut face: each point's column, and its depth
        top = _to_surface(outer, xyz, 3)
        return np.linalg.norm(xyz - top, axis=1), *cell_of(top)

    def nuclei(xyz):
        if kind == "spheroid":
            d1, _, _ = cell_of(xyz)
            return (d1 < 0.95) & (np.linalg.norm(xyz, axis=1) > 6.0)
        h, d1, _, _ = wall_cells(xyz)
        return (h > 0.5) & (h < 2.0) & (d1 < 0.34 * spacing)

    def borders(xyz):
        if kind == "spheroid":
            d1, d2, _ = cell_of(xyz)
        else:
            _, d1, d2, _ = wall_cells(xyz)
        return d2 - d1 < 2 * line

    def core(xyz):
        return np.linalg.norm(xyz, axis=1) < 5.5

    surface = "cells" if kind == "spheroid" else "epithelium"
    rules = []
    if kind == "spheroid":
        rules.append(("cytoplasm", "core", core))
    rules.append(("cytoplasm", "nucleus", nuclei))
    if rich:
        rules += [("cytoplasm", "junction", borders), (surface, "junction", junction)]
        if kind == "organoid":
            rules.append(("epithelium", "granules", granules))
    return tuple(rules)


@lru_cache(maxsize=32)
def _organoid_body(kind, cut, yaw, pitch, size, cols, line_w, shade, rich):
    plan = ((0.0, 0.0, 0.0), tuple(tuple(n) for n in _cut_normals(yaw, cut))) if cut else None
    parts = organoid_rig(kind, plan)
    outer = [q for q in parts if not q.sub]
    grain = 3.4 * 56 / size                          # in model units: the finest line the picture holds
    return T.draw_body(parts, dict(cols), yaw=yaw, pitch=pitch, size=size, line_w=line_w, shade=shade, group=True,
                       folds=0, tidy=True, patterns=_organoid_paint(kind, rich, grain, outer))


def _cut_kind(p, default):
    v = p.p.get("cut", default)
    if v is True:
        return default or "octant"
    v = str(v or "").lower()
    return v if v in ("quarter", "octant") else ("" if v in ("", "none", "false", "no", "0") else default)


@_register("organoid_3d", "cells", "Organoid (3D, budding crypts; or a spheroid)", 50, 50, "cell",
           ("organoid_toon", "organoid3d", "spheroid_3d", "intestinal_organoid_3d", "enteroid_3d"),
           ("epithelium", "cytoplasm", "junction", "lumen", "nucleus", "granules", "cells", "core"), "organoid")
def _organoid3d(p):
    kind = "spheroid" if str(p.p.get("pose") or p.p.get("kind") or "").lower() in ("spheroid", "tumour_spheroid",
                                                                                       "tumor_spheroid") else "organoid"
    yaw, pitch = _view(p, ORGANOID_VIEWS, "3/4")
    base = {"epithelium": p.color, "cells": p.color, "junction": S.darker(p.color, 0.1),
            "cytoplasm": S.lighter(p.color, 0.42), "lumen": S.soften("#F2E6D2"),
            "nucleus": G._c(p, "nucleus"), "granules": S.soften("#E4C08F"), "core": S.soften("#CDBFB0")}
    cols = _colors(p, base, tint=None, role="cell")
    size = _size(p, 3.0)
    _draw(p, _organoid_body, kind, _cut_kind(p, ""), yaw, pitch, size, tuple(sorted(cols.items())),
          max(0.8, size / 520), TA._shade(p, "soft"), p.rich)


# the cell: a rounded cell cut open toward the viewer. The nucleus sits at the corner of the cut and stands out of
# it, itself cut a step further in to show the nucleolus; mitochondria lie half sunk in the cut faces; the ER's
# stacked sheets curve round the nucleus and the Golgi's cisternae stack on one side, drawn where the cut passes
# through them, with vesicles budding off.

CELL_R = (24.0, 19.0, 24.0)
CELL_NUC = ((0.0, 1.5, 0.0), 9.0)
CELL_VIEWS = {"3/4": (-35, 24), "side": (0, 6), "top": (0, 89), "front": (-35, 6)}


def cell_rig(cut_normals, kind="quarter"):
    """The parts of the cell cut open along the planes given (their normals point into the wedge removed)."""
    nrm = [np.asarray(n, float) for n in cut_normals]
    b = sum(nrm)
    b = b / np.linalg.norm(b)
    P = [Pt(ELL, "membrane", (0, 0, 0), CELL_R, k=1.0),
         T.half("cytoplasm", (0, 0, 0), *nrm)]
    nc, nr = CELL_NUC
    P.append(Pt(ELL, "nucleus", nc, (nr, nr * 0.92, nr), k=1.4))
    P.append(T.half("nucleus", tuple(np.asarray(nc) + b * 2.6), *nrm))
    # each cut face, as a frame: its normal (into the removed wedge), a level direction along it away from the
    # corner, and up
    up = _v(0, 1, 0)
    faces = []
    for i, n in enumerate(nrm[:2]):
        a = np.cross(up, n)
        a /= np.linalg.norm(a)
        if a @ nrm[1 - i] < 0:
            a = -a
        faces.append((n, a))
    # mitochondria: capsules lying in the cut faces, half sunk, at all angles
    spots = ((0, 15.0, -7.5, 25), (0, 12.5, 7.0, -30), (0, 19.0, 0.5, 80), (0, 7.5, -13.0, 5),
             (1, 14.5, -6.0, -35), (1, 12.0, 8.5, 20), (1, 18.5, 1.5, 100), (1, 8.0, -12.5, -10))
    for f, u, v, ang in spots:
        n, a = faces[f]
        c = a * u + up * v - n * 0.55
        t = math.radians(ang)
        dirn = a * math.cos(t) + up * math.sin(t)
        P.append(Pt(CONE, "mitochondria", tuple(c - dirn * 2.5), tuple(c + dirn * 2.5), 1.6, 1.6, k=0.5))
    if kind == "octant":                              # and on the level face
        a = faces[0][1] + faces[1][1]
        a /= np.linalg.norm(a)
        side = np.cross(up, a)
        for u, w in ((15.0, -3.0), (11.0, 5.0)):
            c = a * u + side * w - up * 0.55
            P.append(Pt(CONE, "mitochondria", tuple(c - side * 2.4), tuple(c + side * 2.4), 1.6, 1.6, k=0.5))
    # vesicles budding off the Golgi, on the faces
    for f, u, v in ((0, 8.5, 15.0), (0, 11.0, 13.5), (1, 9.5, 15.5), (1, 6.5, 16.5), (0, 5.0, 17.0)):
        n, a = faces[f]
        P.append(Pt(ELL, "vesicles", tuple(a * u + up * v - n * 0.3), (1.0, 1.0, 1.0), k=0.3))
    return P, b


def _cell_paint(normals, rich, grain, parts=()):
    """What the cut passes through, painted on its faces: the rim of the membrane, the nucleolus in the nucleus,
    the ER's sheets round the nucleus and the Golgi's cisternae; and the cristae across each mitochondrion."""
    nc, nr = CELL_NUC
    nc = np.asarray(nc)
    R = np.asarray(CELL_R)
    line = max(0.45, grain)

    def rim(xyz):
        k = np.linalg.norm(xyz / R, axis=1)
        return (1 - k) * min(R) < max(0.8, 1.6 * grain)

    b = sum(np.asarray(n, float) for n in normals)
    b /= np.linalg.norm(b)
    a0 = np.cross(_v(0, 1, 0), normals[0])
    a0 = a0 / np.linalg.norm(a0) * (1 if a0 @ normals[1] > 0 else -1)
    nuc_c = nc + b * 2.6 + a0 * 3.2 + _v(0, 1.0, 0)      # on the first of the nucleus's own cut faces

    def nucleolus(xyz):
        return np.linalg.norm((xyz - nuc_c) / _v(3.0, 2.7, 3.0), axis=1) < 1

    def er(xyz):                                       # sheets round the nucleus, below and to the sides
        r = np.linalg.norm(xyz - nc, axis=1)
        shell = np.zeros(len(xyz), bool)
        for rad in (nr + 2.2, nr + 3.9, nr + 5.6, nr + 7.3):
            shell |= np.abs(r - rad) < line * 0.5 + 0.12
        y = xyz[:, 1] - nc[1]
        return shell & (y < 0.55 * (r - nr + 3)) & (np.abs(np.sin(r * 0.9 + np.arctan2(y, r))) < 0.98)

    gc = nc + _v(0, 12.5, 0)

    def golgi(xyz):                                    # curved cisternae stacked over the nucleus
        q = xyz - (gc + _v(0, 5.5, 0))
        r = np.linalg.norm(q, axis=1)
        m = np.zeros(len(xyz), bool)
        for rad in (5.0, 6.6, 8.2, 9.8):
            m |= np.abs(r - rad) < line * 0.55 + 0.15
        return m & (q[:, 1] < -0.55 * r) & (np.linalg.norm(xyz, axis=1) > 0)

    mito = [(np.asarray(q.a, float), np.asarray(q.b, float)) for q in parts if q.part == "mitochondria"]

    def cristae(xyz):
        # the folds of the inner membrane: bands across each mitochondrion, clear of its rounded ends
        best = np.full(len(xyz), np.inf)
        m = np.zeros(len(xyz), bool)
        for a, b in mito:
            ax = b - a
            L = np.linalg.norm(ax)
            t = (xyz - a) @ ax / L
            dist = np.linalg.norm(xyz - a - np.outer(np.clip(t, 0, L), ax / L), axis=1)
            mine = dist < best
            best = np.where(mine, dist, best)
            band = (np.abs(np.mod(t / L * 3.0 + 0.5, 1.0) - 0.5) < max(0.2, grain / L * 1.5)) & (t > 0.6) & \
                (t < L - 0.6)
            m = np.where(mine, band, m)
        return m

    rules = [("cytoplasm", "membrane", rim), ("nucleus", "nucleolus", nucleolus)]
    if rich:
        rules += [("cytoplasm", "er", er), ("cytoplasm", "golgi", golgi), ("mitochondria", "cristae", cristae)]
    return tuple(rules)


@lru_cache(maxsize=32)
def _cell_body(cut, yaw, pitch, size, cols, line_w, shade, rich):
    normals = _cut_normals(yaw, cut)
    parts, _b = cell_rig(normals, cut)
    grain = 1.6 * 56 / size
    return T.draw_body(parts, dict(cols), yaw=yaw, pitch=pitch, size=size, line_w=line_w, shade=shade, group=True,
                       folds=0, tidy=True, patterns=_cell_paint(normals, rich, grain, parts))


@_register("cell_cutaway_3d", "cells", "Cell cut open (3D, organelles)", 50, 46, "cell",
           ("cell_cutaway", "cell_3d", "cell_toon", "cutaway_cell", "cell_interior_3d", "cell_section_3d"),
           ("membrane", "cytoplasm", "nucleus", "nucleolus", "mitochondria", "cristae", "er", "golgi", "vesicles"),
           "cell")
def _cell_cutaway3d(p):
    yaw, pitch = _view(p, CELL_VIEWS, "3/4")
    nuc = G._c(p, "nucleus")
    base = {"membrane": p.color, "cytoplasm": S.lighter(p.color, 0.5), "nucleus": nuc,
            "nucleolus": S.darker(nuc, 0.18), "mitochondria": S.soften("#E8A596"), "cristae": S.soften("#C97F72"),
            "er": S.soften("#E6CC7E"), "golgi": S.soften("#8FC4B0"), "vesicles": S.soften("#E7B3C6")}
    cols = _colors(p, base, tint=None, role="cell")
    size = _size(p, 2.6)
    seen_from_above = pitch > 60                      # a wedge would only notch the outline: take the lid off
    _draw(p, _cell_body, _cut_kind(p, "octant" if seen_from_above else "quarter") or "quarter", yaw, pitch, size, tuple(sorted(cols.items())),
          max(0.8, size / 520), TA._shade(p, "soft"), p.rich)
