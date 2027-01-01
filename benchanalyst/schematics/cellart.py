"""Cells with processes, drawn as one flat silhouette.

A neuron, a glial cell or a dendritic cell is a body with branches. Drawn as separate outlined shapes, every
branch shows a seam where it joins the body; here the body and all its branches are gathered first and drawn as
one shape: first everything in the outline colour, a little wider, then everything in the fill colour on top, so
only the outer edge of the whole cell is outlined. Branches are round-ended strokes that taper in steps.

Each element takes pose "colors" for its parts ({"nucleus": ..., "myelin": ..., "bouton": ...}); its body takes
the element's own colour. This module replaces the drawings of elements registered in glyphs; glyphs imports it
at the end.
"""

import math

from . import glyphs as G
from . import styles as S
from .fauna import _edge, _ep

THIN = .2                       # pt: the thinnest line a silhouette draws at any size


class Silhouette:
    """Shapes gathered and drawn as one: closed paths and tapering branches, outlined only at the outer edge."""

    def __init__(self, p, color=None):
        self.p, self.color = p, color or p.color
        self.fills, self.segs, self.cols = [], [], []
        self.k = min(p.w / p.uw, p.h / p.uh)

    def blob(self, d):
        self.fills.append(d)

    def disc(self, cx, cy, rx, ry=None):
        self.fills.append(_ep(cx, cy, rx, ry or rx))

    def branch(self, pts, w0, w1, n=6, color=None):
        """A branch along a cubic Bezier chain [p0, c1, c2, p1, ...], w0 wide at its root and w1 at its tip
        (color: a colour of its own, for an axon that is a part of its own; it then has no membrane band)."""
        c = G._bez(pts, n)
        m = len(c) - 1
        for i in range(m):
            w = w0 + (w1 - w0) * (i + .5) / m
            (x0, y0), (x1, y1) = c[i], c[i + 1]
            self.segs.append((f"M{x0:.1f},{y0:.1f} L{x1:.1f},{y1:.1f}", w))
            self.cols.append(color)

    def tree(self, x, y, ang, length, w, depth, spread=32.0, bend=.14, shrink=.62, tip=.3, color=None):
        """A branch that forks into two at its end, depth times; returns the tips."""
        r = math.radians(ang)
        ux, uy, nx, ny = math.cos(r), math.sin(r), -math.sin(r), math.cos(r)
        end = (x + ux * length, y + uy * length)
        c1 = (x + ux * length * .35 + nx * length * bend, y + uy * length * .35 + ny * length * bend)
        c2 = (x + ux * length * .7 - nx * length * bend * .5, y + uy * length * .7 - ny * length * bend * .5)
        w_end = w * (.58 if depth else tip)
        self.branch([(x, y), c1, c2, end], w, w_end, color=color)
        if not depth:
            return [end]
        tips = []
        for s, f in ((-1, .9), (1, 1.1)):
            tips += self.tree(end[0], end[1], ang + s * spread * f, length * shrink, w_end, depth - 1, spread * .92,
                              -bend, shrink, tip, color)
        return tips

    def draw(self, inner=None, band=None):
        """Draw the gathered shapes. inner: the colour of the cytoplasm, drawn inside a membrane band `band`
        units thick in the silhouette's own colour (a branch thinner than the band stays all membrane). No line
        is drawn thinner than THIN pt."""
        p = self.p
        line = p.st.fill == "none"
        sw = max(p.st.stroke, .35) if p.st.stroke else .5
        edge = _edge(p, self.color)
        body = p.st.bg if line else self.color
        out = p.out
        k = self.k
        for d in self.fills:
            out.append(f'<path d="{p.d(d)}" fill="{edge}" stroke="{edge}" stroke-width="{2 * sw:.2f}" '
                       f'stroke-linejoin="round"/>')
        for (d, w), c in zip(self.segs, self.cols):
            e = _edge(p, c) if c else edge
            out.append(f'<path d="{p.d(d)}" fill="none" stroke="{e}" '
                       f'stroke-width="{max(w * k, THIN) + 2 * sw:.2f}" stroke-linecap="round"/>')
        for (d, w), c in zip(self.segs, self.cols):
            out.append(f'<path d="{p.d(d)}" fill="none" stroke="{c or body if not line else body}" '
                       f'stroke-width="{max(w * k, THIN):.2f}" stroke-linecap="round"/>')
        for d in self.fills:
            out.append(f'<path d="{p.d(d)}" fill="{body}"/>')
        if inner is None or line or not band:
            return
        t = band * k
        for (d, w), c in zip(self.segs, self.cols):
            if w * k - 2 * t > .3 and not c:
                out.append(f'<path d="{p.d(d)}" fill="none" stroke="{inner}" '
                           f'stroke-width="{w * k - 2 * t:.2f}" stroke-linecap="round"/>')
        for d in self.fills:
            xs = [float(v[0]) for v in G._PAIR.findall(d)]
            ys = [float(v[1]) for v in G._PAIR.findall(d)]
            cx, cy, rx, ry = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2, (max(xs) - min(xs)) / 2, \
                (max(ys) - min(ys)) / 2
            out.append(f'<path d="{p.d(G._scaled(d, cx, cy, max(.5, 1 - band / rx), max(.5, 1 - band / ry)))}" '
                       f'fill="{inner}"/>')


def _flat(fn):
    """Drawn flat in every style: these cells read by their shape, not by shading."""
    def run(p):
        was = p.doc.flat
        p.doc.flat = True
        try:
            fn(p)
        finally:
            p.doc.flat = was
    run.__doc__ = fn.__doc__
    return run


def _nucleus(p, cx, cy, rx, ry, nucleolus=True):
    """The nucleus every cell shares (glyphs._cell_nucleus): chromatin and a nucleolus when drawn large."""
    G._cell_nucleus(p, cx, cy, rx, ry, nucleolus=nucleolus and (p.rich or rx > 7))


def _cols(p):
    """(membrane, cytoplasm) of a cell drawn as a silhouette: parts like any cell's."""
    return G._cell_cols(p)


def _band(p):
    """The membrane band, in design units: about 1-2.6 pt, as the other cells draw it."""
    return max(.9, min(2.6, .05 * min(p.w, p.h))) / min(p.w / p.uw, p.h / p.uh)


def _replace(name, fn):
    G.GLYPHS[name].draw = _flat(fn)


# ---------------------------------------------------------------- neuron
def _neuron(p):
    """A neuron: a soma with branching dendrites, an axon and its terminals, one silhouette inside a membrane
    band. pose: "myelin": true sheathes the axon; "boutons": false leaves the terminals bare; "colors":
    {"membrane", "cytoplasm", "dendrites", "axon", "nucleus", "nucleolus", "myelin", "bouton", "nissl"}. Drawn
    large, the dendrites fork once more and the soma shows its Nissl bodies (rough ER)."""
    p.space(200, 121)
    memb, cyto = _cols(p)
    dend, axon = p.part("dendrites", None), p.part("axon", None)
    depth = 2 if p.rich else 1
    sil = Silhouette(p, memb)
    sil.blob("M52,40 C60,41 70,52 71,62 C72,74 63,81 52,81 C41,81 33,74 34,62 C35,52 44,41 52,40 Z")
    sil.tree(51, 46, -96, 24, 6, depth, spread=30, color=dend)
    sil.tree(38, 54, -150, 22, 5.2, depth, spread=34, color=dend)
    sil.tree(37, 72, 158, 22, 5, depth, spread=32, color=dend)
    sil.tree(50, 79, 112, 17, 4.6, 1, spread=36, color=dend)
    ax = [(66, 66), (100, 56), (132, 72), (166, 62)]
    sil.branch([(64, 68), (66, 66), (68, 65), (72, 64)], 7, 4.4, n=3, color=axon)      # the axon hillock
    sil.branch(ax, 4.2, 2.6, n=10, color=axon)
    tips = []
    for end in ((186, 46), (191, 63), (184, 80)):
        sil.branch([(166, 62), (172, 62), (end[0] - 8, end[1]), end], 2.4, 1.6, n=4, color=axon)
        tips.append(end)
    sil.draw(inner=cyto, band=_band(p))
    if p.rich and p.st.fill != "none":
        nissl = p.part("nissl", S.tone(p.st.color("nucleus"), -.01, chroma=.85))
        for i, (x, y) in enumerate(((42, 56), (62, 54), (44, 72), (60, 74), (52, 50), (40, 64), (65, 65))):
            p.path(G._blob_path(x, y, 2.2, k=i, n=5, amp=2), f'fill="{nissl}"')
    if G._truthy(p.p.get("myelin")):
        col = p.part("myelin", S.tone(p.st.color("neutral"), .12, chroma=.6))
        for t in (.22, .42, .62, .82):
            x, y = G._bez(ax, 20)[int(t * 20)]
            p.path(_rr_cap(x - 8, y, 16, 7.5), p.solid(col))
    if p.p.get("boutons", True) is not False:
        col = p.part("bouton", memb)
        for x, y in tips:
            p.path(_ep(x, y, 3.6, 3.6), p.solid(col))
    _nucleus(p, 52, 63, 8, 7.5)


def _rr_cap(x, cy, w, h):
    """A capsule w long and h tall, centred on y = cy (a myelin sheath)."""
    r = h / 2
    return (f"M{x + r:.1f},{cy - r:.1f} L{x + w - r:.1f},{cy - r:.1f} C{x + w + r * .3:.1f},{cy - r:.1f} "
            f"{x + w + r * .3:.1f},{cy + r:.1f} {x + w - r:.1f},{cy + r:.1f} L{x + r:.1f},{cy + r:.1f} "
            f"C{x - r * .3:.1f},{cy + r:.1f} {x - r * .3:.1f},{cy - r:.1f} {x + r:.1f},{cy - r:.1f} Z")


# ---------------------------------------------------------------- glia
_ASTRO_ARMS = [(-92, 24, 6.4), (-38, 22, 6), (12, 25, 6.4), (64, 22, 6), (116, 24, 6.2), (168, 22, 6),
               (-146, 23, 6)]


def _astrocyte(p):
    """An astrocyte: a small body and many branching processes inside a membrane band. pose: "vessel": true
    wraps the tips of two processes round a blood vessel at the bottom (end-feet); "colors": {"membrane",
    "cytoplasm", "processes", "nucleus", "vessel", "endfeet"}. Drawn large, the processes fork once more and
    end in small feet."""
    p.space(120, 120)
    memb, cyto = _cols(p)
    proc = p.part("processes", None)
    vessel = G._truthy(p.p.get("vessel"))
    if vessel:
        col = p.part("vessel", p.st.color("accent"))
        p.path("M2,100 C40,96 80,96 118,100 L118,118 C80,114 40,114 2,118 Z", p.solid(S.tone(col, .18, chroma=.7)))
    sil = Silhouette(p, memb)
    sil.blob("M60,44 C69,44 76,51 76,60 C76,69 69,76 60,76 C50,76 44,68 44,60 C44,51 51,44 60,44 Z")
    tips = []
    for i, (a, ln, w) in enumerate(_ASTRO_ARMS):
        if vessel and a in (64, 116):
            r = math.radians(a)
            x1, y1 = 60 + math.cos(r) * 14, 60 + math.sin(r) * 14
            fx = 60 + (a - 90) * .9
            sil.branch([(x1, y1), (x1 + (fx - x1) * .3, 80), (fx, 88), (fx, 96)], w, 4, color=proc)
            sil.blob(f"M{fx - 9:.1f},99 C{fx - 9:.1f},93 {fx + 9:.1f},93 {fx + 9:.1f},99 Z")
            continue
        r = math.radians(a)
        tips += sil.tree(60 + math.cos(r) * 12, 60 + math.sin(r) * 12, a, ln, w, 2 if p.rich else 1,
                         spread=30 + (i % 3) * 4, bend=.12 if i % 2 else -.12, shrink=.6 if p.rich else .75,
                         color=proc)
    if p.rich:
        for i, (x, y) in enumerate(tips):
            if i % 3 == 0:
                sil.disc(x, y, 2.2)
    sil.draw(inner=cyto, band=_band(p))
    _nucleus(p, 60, 60, 8, 7.5, nucleolus=p.rich)


def _microglia(p):
    """A microglial cell. pose: "state": "ramified" (resting: a small body, long fine branches, the default) |
    "amoeboid" (activated: a larger round body, a few short thick processes, phagosomes inside when drawn
    large); "colors": {"membrane", "cytoplasm", "processes", "nucleus", "phagosomes"}."""
    p.space(120, 120)
    memb, cyto = _cols(p)
    proc = p.part("processes", None)
    state = str(p.p.get("state") or "ramified").lower()
    active = state in ("amoeboid", "activated", "reactive", "active", "phagocytic")
    sil = Silhouette(p, memb)
    if active:
        sil.blob("M60,38 C76,38 84,50 84,62 C84,76 74,84 60,84 C45,84 36,75 36,61 C36,48 45,38 60,38 Z")
        for a, ln in ((-70, 14), (20, 12), (110, 15), (200, 12), (250, 10)):
            r = math.radians(a)
            sil.tree(60 + math.cos(r) * 20, 61 + math.sin(r) * 20, a, ln, 7, 0, tip=.55, color=proc)
        sil.draw(inner=cyto, band=_band(p))
        if p.rich:
            ph = p.part("phagosomes", S.tone(memb, .1, chroma=.6))
            for x, y, r in ((46, 52, 4.5), (72, 70, 3.8), (70, 48, 3.2)):
                p.path(_ep(x, y, r, r), p.solid(ph))
        _nucleus(p, 60, 63, 11, 10)
        return
    sil.blob("M60,51 C68,50 73,55 73,60 C73,67 66,70 60,70 C53,70 47,66 47,60 C47,55 52,51 60,51 Z")
    for i, a in enumerate((-100, -48, 2, 52, 104, 154, 206)):
        r = math.radians(a)
        sil.tree(60 + math.cos(r) * 9, 60 + math.sin(r) * 8, a, 19, 3.6, 2 if p.rich else 1, spread=36,
                 bend=.18 if i % 2 else -.18, shrink=.66 if p.rich else .8, tip=.5, color=proc)
    sil.draw(inner=cyto, band=_band(p))
    _nucleus(p, 60, 60, 7, 6, nucleolus=False)


def _oligodendrocyte(p):
    """An oligodendrocyte: a body whose processes end in myelin sheaths round two axons. pose: "colors":
    {"membrane", "cytoplasm", "processes", "nucleus", "myelin", "axon"}. Drawn large, each sheath shows its
    wrapped layers and the nodes between sheaths."""
    p.space(180, 124)
    line = p.st.fill == "none"
    memb, cyto = _cols(p)
    axon = p.part("axon", G._c(p, "cell_3"))
    for y in (82, 106):
        p.stroke(f"M2,{y} L178,{y}", _edge(p, axon), w=p.sy(5) + 2 * max(p.st.stroke, .35))
        p.stroke(f"M2,{y} L178,{y}", p.st.bg if line else axon, w=p.sy(5))
    sil = Silhouette(p, memb)
    sil.blob("M90,10 C101,10 108,18 108,28 C108,38 100,45 90,45 C79,45 72,38 72,28 C72,18 79,10 90,10 Z")
    for end in ((48, 76), (132, 76), (90, 100)):
        sil.branch([(90, 34), (90 + (end[0] - 90) * .2, 50), (end[0], end[1] - 22), end], 4, 2.4, n=8,
                   color=p.part("processes", None))
    sil.draw(inner=cyto, band=_band(p))
    myelin = p.part("myelin", S.tone(p.color, .04, chroma=.85))
    for x, y in ((22, 82), (106, 82), (64, 106)):
        p.path(_rr_cap(x, y, 52, 13), p.solid(myelin))
        if p.rich and not line:
            for dy in (-3.2, 0, 3.2):
                p.stroke(f"M{x + 5},{y + dy} L{x + 47},{y + dy}", S.tone(myelin, -.1), w=G._thin(p, .45))
    _nucleus(p, 90, 28, 9, 8.5)


# ---------------------------------------------------------------- immune
def _dendritic_cell(p):
    """A dendritic cell: a body with long veil-like dendrites, some forked, inside the immune cells' membrane
    band. pose: "colors": {"membrane", "cytoplasm", "dendrites", "nucleus", "vesicles", "mitochondria"}. Drawn
    large, antigen-laden vesicles and mitochondria in the body."""
    p.space(100, 88)
    memb, cyto = _cols(p)
    den = p.part("dendrites", None)
    sil = Silhouette(p, memb)
    sil.blob("M50,29 C62,29 69,37 69,46 C69,57 61,63 50,63 C38,63 31,56 31,46 C31,36 38,29 50,29 Z")
    arms = [(-100, 30, 9, 1), (-40, 32, 8.5, 0), (8, 34, 9, 1), (58, 28, 8.5, 0), (112, 30, 9, 1),
            (160, 32, 8.5, 0), (-150, 28, 8, 1)]
    for i, (a, ln, w, fork) in enumerate(arms):
        r = math.radians(a)
        sil.tree(50 + math.cos(r) * 12, 46 + math.sin(r) * 11, a, ln * (.6 if fork else 1), w, fork, spread=26,
                 bend=.22 if i % 2 else -.22, shrink=.75, tip=.32, color=den)
    sil.draw(inner=cyto, band=_band(p))
    if p.rich:
        cols = G._org_cols(p)
        for x, y, r in ((39, 38, 2.2), (62, 40, 1.8), (60, 56, 2.4), (40, 56, 1.7)):
            p.path(_ep(x, y, r, r), p.solid(cols["vesicles"]))
        G._mini_mito(p, 50, 58, 7, 2.8, 5, cols["mitochondria"])
    _nucleus(p, 50, 45, 9.5, 8.5)


_replace("neuron", _neuron)
_replace("astrocyte", _astrocyte)
_replace("microglia", _microglia)
_replace("oligodendrocyte", _oligodendrocyte)
_replace("dendritic_cell", _dendritic_cell)
G.PARTS["neuron"] = {**G.PARTS.get("neuron", {}), "soma": (.26, .52), "nucleus": (.26, .52), "dendrite": (.1, .2),
                     "dendrites": (.1, .2), "axon": (.6, .5), "terminal": (.95, .52), "bouton": (.95, .52),
                     "myelin": (.5, .5)}
G.PARTS["astrocyte"] = {**G.PARTS.get("astrocyte", {}), "soma": (.5, .5), "process": (.85, .3),
                        "end-foot": (.62, .82), "endfoot": (.62, .82), "vessel": (.5, .9)}
G.PARTS["microglia"] = {**G.PARTS.get("microglia", {}), "soma": (.5, .5), "process": (.82, .32)}
G.PARTS["oligodendrocyte"] = {**G.PARTS.get("oligodendrocyte", {}), "soma": (.5, .22), "myelin": (.27, .66),
                              "sheath": (.27, .66), "axon": (.5, .86)}
G.PARTS["dendritic_cell"] = {**G.PARTS.get("dendritic_cell", {}), "body": (.5, .52), "dendrite": (.86, .2)}
