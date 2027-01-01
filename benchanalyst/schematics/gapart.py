"""Elements the pool lacked, drawn flat through the pen, each part taking its own colour and each with a detailed
version when drawn large (Pen.rich).

    nuclear_envelope   the double membrane in section with its nuclear pore complexes; pose "pores": n, "cargo":
                       true (a cargo passing a pore; "export" sends it the other way)
    clathrin_pit       the membrane folding in under a clathrin coat; pose "stage": "pit" | "budding" (dynamin
                       round the neck) | "vesicle" (the coated vesicle cut free); coated_vesicle is the last stage
    alveolus           a cluster of alveolar sacs at the end of an airway, the capillaries over them; large, one sac
                       is open: type I and type II cells lining it, a macrophage inside
    epithelium         pose "form": "squamous" | "cuboidal" | "columnar" | "pseudostratified" | "stratified" |
                       "transitional" (no form: the row of cells it always drew); <form>_epithelium names each
    junction           two cells' membranes held together; pose "type": "tight" | "gap" | "adherens" |
                       "desmosome" (tight_junction, gap_junction, adherens_junction and desmosome name each)
    synapse            a chemical synapse: the presynaptic terminal with its vesicles, one releasing transmitter
                       into the cleft, the receptors on the postsynaptic spine; pose "release": false, "vesicles": n
"""

import math
import re

from . import glyphs as G
from . import styles as S
from .fauna import _edge, _ep
from .glyphs import _c, _count, _thin, _truthy, glyph
from .organart import _tube


# ------------------------------------------------------------------ small geometry
def _chain(x, y, segs, n=14):
    """Points along a path: segs of ("L", (x, y)) and ("C", c1, c2, end)."""
    pts = [(x, y)]
    for s in segs:
        if s[0] == "L":
            (x1, y1) = s[1]
            k = max(2, int(math.hypot(x1 - x, y1 - y) / 3))
            pts += [(x + (x1 - x) * i / k, y + (y1 - y) * i / k) for i in range(1, k + 1)]
            x, y = x1, y1
        else:
            (ax, ay), (bx, by), (ex, ey) = s[1], s[2], s[3]
            for i in range(1, n + 1):
                t = i / n
                u = 1 - t
                pts.append((u ** 3 * x + 3 * u * u * t * ax + 3 * u * t * t * bx + t ** 3 * ex,
                            u ** 3 * y + 3 * u * u * t * ay + 3 * u * t * t * by + t ** 3 * ey))
            x, y = ex, ey
    return pts


def _normals(pts):
    """The unit normal at each point, (-ty, tx): below a path drawn left to right."""
    out = []
    for i in range(len(pts)):
        a, b = pts[max(0, i - 1)], pts[min(len(pts) - 1, i + 1)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        d = math.hypot(dx, dy) or 1
        out.append((-dy / d, dx / d))
    return out


def _offset(pts, d):
    return [(x + nx * d, y + ny * d) for (x, y), (nx, ny) in zip(pts, _normals(pts))]


def _along(pts, step, start=0.0):
    """(x, y, nx, ny) every step units of length along the points."""
    nrm = _normals(pts)
    out, acc, want = [], 0.0, start
    for i in range(1, len(pts)):
        (x0, y0), (x1, y1) = pts[i - 1], pts[i]
        seg = math.hypot(x1 - x0, y1 - y0)
        while seg and want <= acc + seg:
            t = (want - acc) / seg
            out.append((x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, *nrm[i]))
            want += step
        acc += seg
    return out


def _d(pts, close=False):
    return "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + (" Z" if close else "")


def _hex(cx, cy, r, ang):
    return _d([(cx + r * math.cos(ang + k * math.pi / 3), cy + r * math.sin(ang + k * math.pi / 3))
               for k in range(6)], True)


def _circle_pts(cx, cy, r, a0=0.0, a1=-2 * math.pi, n=60):
    """A circle from angle a0 to a1 (counter-clockwise on the page by default, so normals point out)."""
    return [(cx + r * math.cos(a0 + (a1 - a0) * i / n), cy + r * math.sin(a0 + (a1 - a0) * i / n))
            for i in range(n + 1)]


def _line(p):
    return p.st.fill == "none"


def _dot(p, x, y, r, col):
    """A small flat dot with no outline (outlined where the style draws outlines only)."""
    p.circ(x, y, r, p.solid(col) if _line(p) else p.fill_only(col))


def _flat_fill(p, d, col):
    """A flat region with no outline (a cytoplasm behind the parts); nothing in an outline-only style."""
    if not _line(p):
        p.out.append(f'<path d="{p.d(d)}" {p.fill_only(col)}/>')


def _bilayer(p, pts, col, w, rich):
    """A membrane along the points, w units thick: one band at icon size; large, the two leaflets' heads as
    rows of dots over the paler tails."""
    d = _d(pts)
    if not rich or _line(p):
        return _tube(p, d, w, col)
    _tube(p, d, w, S.tone(col, .1, chroma=.55))
    r = w * .2
    for x, y, nx, ny in _along(pts, r * 2.55, r):
        for s in (-1, 1):
            _dot(p, x + nx * s * (w / 2 - r * .95), y + ny * s * (w / 2 - r * .95), r, col)


def _parts(name, parts, where=None):
    G.GLYPHS[name].extra["parts"] = list(parts)
    if where:
        G.PARTS[name] = where


def _form_of(parent, pose):
    """A glyph that draws its parent with a pose fixed: a form found by its own name and aliases."""
    def run(p):
        p.p = dict(pose, **p.p)
        G.GLYPHS[parent].draw(p)
    return run


# ------------------------------------------------------------------ nuclear envelope
def _pill(x0, x1, y0, y1, left, right):
    """A band from x0 to x1, its ends round where left / right say so (else cut straight)."""
    r = (y1 - y0) / 2
    k = .5523 * r
    ym = (y0 + y1) / 2
    d = f"M{x0 + (r if left else 0):.1f},{y0:.1f} L{x1 - (r if right else 0):.1f},{y0:.1f} "
    d += (f"C{x1 - r + k:.1f},{y0:.1f} {x1:.1f},{ym - k:.1f} {x1:.1f},{ym:.1f} "
          f"C{x1:.1f},{ym + k:.1f} {x1 - r + k:.1f},{y1:.1f} {x1 - r:.1f},{y1:.1f} " if right
          else f"L{x1:.1f},{y1:.1f} ")
    d += f"L{x0 + (r if left else 0):.1f},{y1:.1f} "
    d += (f"C{x0 + r - k:.1f},{y1:.1f} {x0:.1f},{ym + k:.1f} {x0:.1f},{ym:.1f} "
          f"C{x0:.1f},{ym - k:.1f} {x0 + r - k:.1f},{y0:.1f} {x0 + r:.1f},{y0:.1f} Z" if left
          else f"L{x0:.1f},{y0:.1f} Z")
    return d


def _top_half(x0, x1, y0, ym, left, right):
    r = ym - y0
    k = .5523 * r
    d = f"M{x0:.1f},{ym:.1f} "
    d += (f"C{x0:.1f},{ym - k:.1f} {x0 + r - k:.1f},{y0:.1f} {x0 + r:.1f},{y0:.1f} " if left
          else f"L{x0:.1f},{y0:.1f} ")
    d += (f"L{x1 - r:.1f},{y0:.1f} C{x1 - r + k:.1f},{y0:.1f} {x1:.1f},{ym - k:.1f} {x1:.1f},{ym:.1f} Z" if right
          else f"L{x1:.1f},{y0:.1f} L{x1:.1f},{ym:.1f} Z")
    return d


@glyph("nuclear_envelope", "organelles", "Nuclear envelope (pore complexes)", 60, 25, "nucleus",
       aliases=("nuclear envelope", "nuclear pore", "nuclear pore complex", "npc",
                "nuclear membrane", "nuclear import", "nuclear export", "nucleocytoplasmic transport",
                "nuclear lamina", "perinuclear space"))
def _nuclear_envelope(p):
    """The nuclear envelope in section, the cytoplasm above and the nucleus below: the outer and inner membranes
    with the lumen between, joined round each pore; a nuclear pore complex in each pore (large: its cytoplasmic
    filaments, the FG meshwork in the channel and the nuclear basket), the lamina under the inner membrane.
    pose: {"pores": n (1-6, 3), "cargo": true | "export" (a cargo on its carrier passing the middle pore),
    "colors": {"outer", "inner", "lumen", "pore", "lamina", "cargo", "carrier", "nucleoplasm"}}."""
    p.space(240, 100)
    rich = p.rich
    line = _line(p)
    mem = p.nat("#E7B98F")
    outer = p.part("outer", mem)
    inner = p.part("inner", mem)
    lumen = p.part("lumen", p.nat("#F7E6D3"))
    pore = p.part("pore", p.nat("#6F8FC4"))
    lamina = p.part("lamina", p.nat("#B6A2D6"))
    n = _count(p.p.get("pores"), 3, 1, 6) or 3
    y0, y1, t = 30.0, 58.0, 8.0
    gap = 30.0
    cxs = [(i + .5) * 240 / n for i in range(n)]
    if rich:                                          # the nucleoplasm under the envelope
        _flat_fill(p, "M0,56 L240,56 L240,100 L0,100 Z", p.part("nucleoplasm", S.tone(_c(p, "nucleus"), .12, .5)))
    # the lamina: a band under the inner membrane (large, a mesh of filaments)
    lam_d = "M0,59 L240,59 L240,64.5 L0,64.5 Z"
    if rich and not line:
        _flat_fill(p, lam_d, S.tone(lamina, .1, .6))
        zz = "M0,60 " + " ".join(f"L{x + 4:.0f},{64 if (x // 8) % 2 == 0 else 60}" for x in range(0, 240, 8))
        p.stroke(zz, lamina, w=_thin(p, .9))
    else:
        p.path(lam_d, p.solid(lamina))
    # the envelope: one band between pores, the membrane running round the lumen at each pore's edge
    edges = [0.0] + [v for c in cxs for v in (c - gap / 2, c + gap / 2)] + [240.0]
    for i in range(0, len(edges), 2):
        a, b = edges[i], edges[i + 1]
        left, right = i > 0, i + 2 < len(edges)
        p.path(_pill(a, b, y0, y1, left, right), p.solid(inner))
        p.path(_top_half(a, b, y0, (y0 + y1) / 2, left, right), p.solid(outer))
        p.path(_pill(a + (t if left else -1), b - (t if right else -1), y0 + t, y1 - t, left, right),
               p.solid(lumen))
    # the pore complexes
    pale = S.tone(pore, .16, .7)
    for c in cxs:
        if rich:
            for s in (-1, 1):                         # cytoplasmic filaments and the nuclear basket
                p.stroke(f"M{c + s * 11:.1f},28 C{c + s * 13:.1f},20 {c + s * 20:.1f},16 {c + s * 22:.1f},8",
                         pore, w=_thin(p, 1.6))
                p.stroke(f"M{c + s * 5:.1f},28 C{c + s * 5:.1f},22 {c + s * 8:.1f},16 {c + s * 8:.1f},11",
                         pore, w=_thin(p, 1.3))
                p.stroke(f"M{c + s * 11:.1f},62 C{c + s * 11:.1f},74 {c + s * 7:.1f},82 {c + s * 6:.1f},86",
                         pore, w=_thin(p, 1.3))
            p.path(_pill(c - 8, c + 8, 84, 89, True, True), p.solid(pore))
            for x in (c + s * 22 for s in (-1, 1)):
                p.circ(x, 8, 2.2, p.solid(pore))
            p.circ(c + 8, 11, 1.8, p.solid(pore))
            p.circ(c - 8, 11, 1.8, p.solid(pore))
        for s in (-1, 1):                             # the spoke ring, either side of the channel
            p.path(_rrect(min(c + s * 17, c + s * 6), 25, max(c + s * 17, c + s * 6), 63, 4), p.solid(pore))
        if rich and not line:                         # the FG meshwork filling the channel
            for k in (-3.5, 0, 3.5):
                p.stroke(f"M{c + k:.1f},27 C{c + k + 3:.1f},36 {c + k - 3:.1f},44 {c + k:.1f},52 "
                         f"C{c + k + 3:.1f},56 {c + k - 2:.1f},60 {c + k:.1f},62", pale, w=_thin(p, .7))
        elif not rich:
            p.path(_pill(c - 9, c + 9, 21, 27, True, True), p.solid(pore))
            p.path(_pill(c - 7, c + 7, 61, 66, True, True), p.solid(pore))
    cargo = p.p.get("cargo")
    if _truthy(cargo):
        c = cxs[len(cxs) // 2]
        out = str(cargo).lower().strip() in ("export", "out", "up", "outward")
        col = p.part("cargo", p.nat("#E3A25C"))
        car = p.part("carrier", p.nat("#8BBF8A"))
        cy = 44
        if rich:
            p.path(_ep(c, cy + (-3 if out else 3), 6.4, 4.6), p.solid(car))
            for k, yy in enumerate((16, 8, 1) if not out else (74, 82, 90)):
                _dot(p, c + (k - 1) * 3, yy, 2.6 - k * .6, S.tone(col, .08 + .06 * k, .7))
        p.circ(c, cy + (2 if out else -2), 5.2, p.solid(col))


_parts("nuclear_envelope", ("outer", "inner", "lumen", "pore", "lamina", "cargo", "carrier", "nucleoplasm"),
       {"outer": (.1, .33), "outer membrane": (.1, .33), "inner": (.1, .55), "inner membrane": (.1, .55),
        "lumen": (.28, .44), "perinuclear space": (.28, .44), "pore": (.5, .44), "npc": (.5, .44),
        "nuclear pore": (.5, .44), "basket": (.5, .86), "filaments": (.59, .1), "lamina": (.72, .62),
        "cargo": (.5, .42), "cytoplasm": (.3, .1), "nucleoplasm": (.3, .85), "nucleus": (.3, .85)})


# ------------------------------------------------------------------ clathrin-coated pit
_PIT = {
    "pit": ((0, 34), (("L", (40, 34)), ("C", (56, 34), (54, 86), (80, 86)), ("C", (106, 86), (104, 34), (120, 34)),
                      ("L", (160, 34)))),
    "budding": ((0, 34), (("L", (62, 34)), ("C", (70, 34), (73, 38), (73, 46)), ("L", (73, 56)),
                          ("C", (73, 62), (56, 64), (56, 86)), ("C", (56, 104), (70, 112), (80, 112)),
                          ("C", (90, 112), (104, 104), (104, 86)), ("C", (104, 64), (87, 62), (87, 56)),
                          ("L", (87, 46)), ("C", (87, 38), (90, 34), (98, 34)), ("L", (160, 34)))),
}
_PIT_STAGE = {"pit": "pit", "coatedpit": "pit", "early": "pit", "shallow": "pit", "invagination": "pit",
              "budding": "budding", "bud": "budding", "neck": "budding", "scission": "budding", "deep": "budding",
              "dynamin": "budding", "vesicle": "vesicle", "free": "vesicle", "coatedvesicle": "vesicle",
              "ccv": "vesicle", "detached": "vesicle"}


def _coat(p, pts, col, off, size, rich):
    """The clathrin coat beside the membrane: large, a lattice of cells; small, one band."""
    band = _offset(pts, off)
    if not rich or _line(p):
        return _tube(p, _d(band), size, col)
    for x, y, nx, ny in _along(band, size * .92, size * .4):
        p.path(_hex(x, y, size * .56, math.atan2(ny, nx)), p.solid(col))
    for x, y, nx, ny in _along(band, size * .92, size * .86):       # the triskelion legs between the cells
        p.stroke(f"M{x - nx * size * .5:.1f},{y - ny * size * .5:.1f} L{x + nx * size * .5:.1f},"
                 f"{y + ny * size * .5:.1f}", _edge(p, col), w=_thin(p, .9))


def _cargo(p, pts, col, off, step, rich):
    for x, y, nx, ny in _along(pts, step, step * .5):
        cx, cy = x - nx * off, y - ny * off
        if rich:
            p.stroke(f"M{x - nx * 3:.1f},{y - ny * 3:.1f} L{cx:.1f},{cy:.1f}", _edge(p, col), w=_thin(p, .9))
        p.circ(cx - nx * 1.2, cy - ny * 1.2, 2.9, p.solid(col))


@glyph("clathrin_pit", "organelles", "Clathrin-coated pit", 40, 30, "membrane",
       aliases=("clathrin", "coated pit", "clathrin-coated pit", "clathrin coated pit", "endocytosis",
                "clathrin-mediated endocytosis", "cme", "endocytic pit", "receptor-mediated endocytosis",
                "membrane invagination"))
def _clathrin_pit(p):
    """The plasma membrane (outside above, cytoplasm below) folding in under a coat of clathrin, the cargo on its
    receptors inside the pit. pose: {"stage": "pit" (a shallow pit) | "budding" (a deep bud on a narrow neck,
    dynamin round it) | "vesicle" (the coated vesicle cut free under the flat membrane), "cargo": false,
    "colors": {"membrane", "coat", "cargo", "dynamin"}}."""
    p.space(160, 120)
    rich = p.rich
    stage = _PIT_STAGE.get(re.sub(r"[^a-z]", "", str(p.p.get("stage") or "pit").lower()), "pit")
    mem = p.part("membrane", p.nat("#E9C29B"))
    coat = p.part("coat", p.nat("#8FB7D9"))
    cargo = p.part("cargo", p.nat("#D9828A"))
    dyn = p.part("dynamin", p.nat("#9A86C8"))
    show_cargo = p.p.get("cargo") is None or _truthy(p.p.get("cargo"))
    w = 7.5
    if stage == "vesicle":
        flat = _chain(0, 30, (("L", (160, 30)),))
        ring = _circle_pts(80, 80, 22)
        _coat(p, ring, coat, w / 2 + 6, 10, rich)
        _bilayer(p, ring, mem, w, rich)
        if show_cargo:
            _cargo(p, ring, cargo, w / 2 + 2.5, 11 if rich else 17, rich)
        _bilayer(p, flat, mem, w, rich)
        return
    x0, segs = _PIT[stage]
    pts = _chain(*x0, segs)
    inside = [q for q in pts if q[1] > 36]           # the part of the membrane that has folded in
    cut = 20 if stage == "budding" else 0
    coated = [q for q in inside if q[1] > 36 + cut] if cut else inside
    if stage == "budding":                           # the coat only on the bud, below the neck
        coated = [q for q in inside if q[1] > 63]
    _coat(p, coated, coat, w / 2 + 6, 10, rich)
    _bilayer(p, pts, mem, w, rich)
    if show_cargo:
        _cargo(p, coated, cargo, w / 2 + 2.5, 11 if rich else 17, rich)
    if stage == "budding":                           # dynamin: a helix of rings round the neck
        for y in ((43, 49, 55) if rich else (46, 54)):
            p.path(f"M66,{y + 1.5:.1f} C66,{y - 1:.1f} 94,{y - 3.5:.1f} 94,{y - 1:.1f} "
                   f"C94,{y + 1.5:.1f} 66,{y + 4:.1f} 66,{y + 1.5:.1f} Z", p.solid(dyn))


_parts("clathrin_pit", ("membrane", "coat", "cargo", "dynamin"),
       {"membrane": (.1, .28), "plasma membrane": (.1, .28), "coat": (.5, .8), "clathrin": (.5, .8),
        "cargo": (.5, .62), "receptor": (.5, .62), "dynamin": (.5, .4), "neck": (.5, .4),
        "outside": (.15, .1), "cytoplasm": (.15, .6)})


@glyph("coated_vesicle", "organelles", "Clathrin-coated vesicle", 40, 30, "membrane",
       aliases=("clathrin-coated vesicle", "clathrin coated vesicle", "ccv", "endocytic vesicle"))
def _coated_vesicle(p):
    _form_of("clathrin_pit", {"stage": "vesicle"})(p)


_parts("coated_vesicle", ("membrane", "coat", "cargo"))


# ------------------------------------------------------------------ alveolus
_SACS = ((100, 40, 22), (134, 68, 20), (64, 62, 20), (128, 106, 21), (92, 120, 20), (54, 102, 20))
_FRONT = (94, 82, 25)


def _capillaries(p, cx, cy, r, col, rich, seed):
    """The capillary bed over a sac: a web of vessels, a ring of nodes round the middle joined to it, to each
    other and out to the sac's rim (small: three strands across)."""
    w = _thin(p, 2.6 if rich else 1.3)
    if not rich:
        for k in range(3):
            a = seed + k * 2.1
            x0, y0 = cx + r * .8 * math.cos(a), cy + r * .8 * math.sin(a)
            x1, y1 = cx + r * .8 * math.cos(a + 2.6), cy + r * .8 * math.sin(a + 2.6)
            p.stroke(f"M{x0:.1f},{y0:.1f} Q{cx:.1f},{cy:.1f} {x1:.1f},{y1:.1f}", col, w=w)
        return
    n = 5
    ring = [(cx + r * .45 * math.cos(seed + k * 2 * math.pi / n + (k % 2) * .25),
             cy + r * .45 * math.sin(seed + k * 2 * math.pi / n + (k % 2) * .25)) for k in range(n)]
    d = ""
    for k, (x, y) in enumerate(ring):
        x2, y2 = ring[(k + 1) % n]
        mx, my = (x + x2) / 2, (y + y2) / 2
        bx, by = mx + (mx - cx) * .25, my + (my - cy) * .25
        d += f"M{x:.1f},{y:.1f} Q{bx:.1f},{by:.1f} {x2:.1f},{y2:.1f} "
        a = math.atan2(y - cy, x - cx)
        ex, ey = cx + r * .93 * math.cos(a + .15), cy + r * .93 * math.sin(a + .15)
        d += f"M{x:.1f},{y:.1f} Q{(x + ex) / 2 + 1.5:.1f},{(y + ey) / 2:.1f} {ex:.1f},{ey:.1f} "
        if k % 2 == 0:
            d += f"M{x:.1f},{y:.1f} Q{(x + cx) / 2 + 1:.1f},{(y + cy) / 2 - 1:.1f} {cx:.1f},{cy:.1f} "
    p.stroke(d, col, w=w)


@glyph("alveolus", "organs", "Alveoli (air sacs)", 36, 32, "tissue",
       aliases=("alveoli", "air sac", "air sacs", "alveolar sac", "alveolar sacs", "pulmonary alveolus",
                "lung alveoli", "alveolar unit", "gas exchange", "acinus", "pulmonary acinus"))
def _alveolus(p):
    """A cluster of alveolar sacs at the end of a bronchiole, the capillaries over them. Large, the front sac is
    shown open: flat type I cells lining its wall, a rounded type II cell with its granules, an alveolar macrophage
    in the air space. pose: {"open": false (the front sac closed like the rest), "colors": {"wall", "air",
    "capillary", "type1", "type2", "macrophage"}}."""
    p.space(160, 142)
    rich = p.rich
    line = _line(p)
    wall = p.part("wall", p.nat("#EDB7B4"))
    air = p.part("air", p.nat("#FBEDEA"))
    cap = p.part("capillary", p.nat("#C8625E"))
    open_ = rich and p.p.get("open") is None or _truthy(p.p.get("open"))
    # the bronchiole running in from the upper left
    _tube(p, "M12,10 C26,22 38,34 60,52", 18, wall)
    if not line:
        p.stroke("M12,10 C26,22 38,34 60,52", air, w=p.sx(8))
    sacs = list(_SACS) + ([] if open_ else [_FRONT])
    th = 3.6
    for i, (cx, cy, r) in enumerate(sacs):
        p.circ(cx, cy, r, p.solid(wall))             # a closed sac: its outer surface, lit from the upper left
        if not line:
            p.circ(cx - r * .12, cy - r * .14, r * .72, p.fill_only(S.tone(wall, .06, .8)))
        _capillaries(p, cx, cy, r * .96, cap, rich, i * 1.3)
    if not open_:
        return
    cx, cy, r = _FRONT
    t1 = p.part("type1", p.nat("#E49AA0"))
    t2 = p.part("type2", p.nat("#C99BCB"))
    mac = p.part("macrophage", p.nat("#E8BE78"))
    nuc = _c(p, "nucleus")
    p.circ(cx, cy, r, p.solid(wall))
    p.circ(cx, cy, r - th, p.solid(air))
    ri = r - th
    for a0, a1 in ((-2.9, -1.2), (-0.9, 0.9), (1.25, 2.55)):          # type I cells: thin, flat, along the wall
        k = 14
        outer = [(cx + ri * math.cos(a0 + (a1 - a0) * j / k), cy + ri * math.sin(a0 + (a1 - a0) * j / k))
                 for j in range(k + 1)]
        inner = [(cx + (ri - 2.2 - 1.6 * math.sin(math.pi * j / k)) * math.cos(a0 + (a1 - a0) * j / k),
                  cy + (ri - 2.2 - 1.6 * math.sin(math.pi * j / k)) * math.sin(a0 + (a1 - a0) * j / k))
                 for j in range(k, -1, -1)]
        p.path(_d(outer + inner, True), p.solid(t1))
        am = (a0 + a1) / 2
        p.out.append(f'<ellipse cx="{p.X(cx + (ri - 2.6) * math.cos(am)):.2f}" '
                     f'cy="{p.Y(cy + (ri - 2.6) * math.sin(am)):.2f}" rx="{p.sx(3.4):.2f}" ry="{p.sy(1.5):.2f}" '
                     f'transform="rotate({math.degrees(am) + 90:.1f} {p.X(cx + (ri - 2.6) * math.cos(am)):.2f} '
                     f'{p.Y(cy + (ri - 2.6) * math.sin(am)):.2f})" {p.solid(nuc)}/>')
    a = 1.05                                                           # a type II cell bulging into the air
    x2, y2 = cx + (ri - 4.6) * math.cos(a), cy + (ri - 4.6) * math.sin(a)
    p.path(_ep(x2, y2, 6.2, 5.6), p.solid(t2))
    p.circ(x2 + 1.2, y2 + 1.4, 2.2, p.solid(nuc))
    for gx, gy in ((-2.6, -1.8), (-.6, -3.2), (-3.2, .8)):
        _dot(p, x2 + gx, y2 + gy, 1.05, S.tone(t2, .14, .6))
    # the macrophage: an amoeboid cell in the air space
    mx, my = cx - 4, cy - 2
    p.path(f"M{mx - 8:.1f},{my:.1f} C{mx - 10:.1f},{my - 6:.1f} {mx - 4:.1f},{my - 9:.1f} {mx:.1f},{my - 7:.1f} "
           f"C{mx + 4:.1f},{my - 11:.1f} {mx + 10:.1f},{my - 6:.1f} {mx + 8:.1f},{my - 2:.1f} "
           f"C{mx + 13:.1f},{my + 1:.1f} {mx + 9:.1f},{my + 7:.1f} {mx + 4:.1f},{my + 6:.1f} "
           f"C{mx + 1:.1f},{my + 10:.1f} {mx - 6:.1f},{my + 9:.1f} {mx - 6:.1f},{my + 5:.1f} "
           f"C{mx - 10:.1f},{my + 5:.1f} {mx - 11:.1f},{my + 2:.1f} {mx - 8:.1f},{my:.1f} Z", p.solid(mac))
    p.path(f"M{mx - 3:.1f},{my - 2:.1f} C{mx - 3:.1f},{my - 5:.1f} {mx + 3:.1f},{my - 5:.1f} {mx + 3:.1f},{my - 1:.1f} "
           f"C{mx + 3:.1f},{my + 2:.1f} {mx + 1:.1f},{my + 3:.1f} {mx:.1f},{my + 1:.1f} "
           f"C{mx - 1:.1f},{my + 3:.1f} {mx - 3:.1f},{my + 1:.1f} {mx - 3:.1f},{my - 2:.1f} Z", p.solid(nuc))


_parts("alveolus", ("wall", "air", "capillary", "type1", "type2", "macrophage"),
       {"wall": (.82, .18), "air": (.58, .58), "air space": (.58, .58), "capillary": (.62, .28),
        "capillaries": (.62, .28), "bronchiole": (.1, .1), "airway": (.1, .1), "type1": (.44, .42),
        "type i": (.44, .42), "type2": (.66, .79), "type ii": (.66, .79), "macrophage": (.56, .56)})


# ------------------------------------------------------------------ epithelium and its forms
_EPI = {"squamous": "squamous", "simplesquamous": "squamous", "endothelium": "squamous", "flat": "squamous",
        "cuboidal": "cuboidal", "simplecuboidal": "cuboidal", "cube": "cuboidal",
        "columnar": "columnar", "simplecolumnar": "columnar", "tall": "columnar", "brushborder": "columnar",
        "pseudostratified": "pseudostratified", "ciliated": "pseudostratified", "respiratory": "pseudostratified",
        "pseudostratifiedcolumnar": "pseudostratified", "ciliatedpseudostratified": "pseudostratified",
        "stratified": "stratified", "stratifiedsquamous": "stratified", "layered": "stratified",
        "transitional": "transitional", "urothelium": "transitional", "urothelial": "transitional"}
_EPI_DEFAULT = G.GLYPHS["epithelium"].draw


def _epi_form(v):
    k = re.sub(r"[^a-z]", "", str(v or "").lower()).replace("epithelium", "").replace("epithelial", "")
    return _EPI.get(k) or _EPI.get(k.replace("simple", "")) or _EPI.get(k.replace("ciliated", ""))


def _rrect(x0, y0, x1, y1, r):
    r = min(r, (x1 - x0) / 2, (y1 - y0) / 2)
    return (f"M{x0 + r:.1f},{y0:.1f} L{x1 - r:.1f},{y0:.1f} Q{x1:.1f},{y0:.1f} {x1:.1f},{y0 + r:.1f} "
            f"L{x1:.1f},{y1 - r:.1f} Q{x1:.1f},{y1:.1f} {x1 - r:.1f},{y1:.1f} L{x0 + r:.1f},{y1:.1f} "
            f"Q{x0:.1f},{y1:.1f} {x0:.1f},{y1 - r:.1f} L{x0:.1f},{y0 + r:.1f} "
            f"Q{x0:.1f},{y0:.1f} {x0 + r:.1f},{y0:.1f} Z")


class _Epi:
    """The colours and small drawing steps the epithelium's forms share."""

    def __init__(self, p):
        self.p = p
        self.rich = p.rich
        self.cell = p.part("cell", p.color)
        self.alt = S.tone(self.cell, -.035) if self.rich else self.cell
        self.nuc = p.part("nucleus", _c(p, "nucleus"))
        self.base = p.part("basement", p.nat("#C9B48E"))
        self.apical = p.part("apical", S.tone(self.cell, -.12, 1.1))
        self.cilia = p.part("cilia", p.nat("#8FA7C9"))
        self.villi = p.part("microvilli", S.tone(self.cell, -.1, 1.1))

    def body(self, d, i=0):
        self.p.path(d, self.p.solid(self.alt if i % 2 else self.cell))

    def nucleus(self, cx, cy, rx, ry):
        p = self.p
        p.ell(cx, cy, rx, ry, p.solid(self.nuc))
        if self.rich and not _line(p) and min(rx, ry) > 2.6:
            _dot(p, cx + rx * .25, cy - ry * .2, min(rx, ry) * .3, S.tone(self.nuc, -.14))

    def basement(self):
        self.p.path("M0,88 L200,88 L200,93 L0,93 Z", self.p.solid(self.base))


def _epi_squamous(e):
    n, w = 5, 40
    for i in range(n):
        x = i * w
        e.body(f"M{x:.1f},88 L{x:.1f},70 C{x + 10:.1f},70 {x + 12:.1f},60 {x + 20:.1f},60 "
               f"C{x + 28:.1f},60 {x + 30:.1f},70 {x + w:.1f},70 L{x + w:.1f},88 Z", i)
        e.nucleus(x + 20, 72, 10, 4.6)
    e.basement()


def _epi_cuboidal(e):
    n = 7
    w = 200 / n
    for i in range(n):
        x = i * w
        e.body(_rrect(x, 56, x + w, 88, 3), i)
        e.nucleus(x + w / 2, 72, 7.2, 7)
    e.basement()


def _brush(e, x0, x1, y):
    p = e.p
    if e.rich:
        for k in range(int((x1 - x0 - 2) / 3.2)):
            xx = x0 + 2 + k * 3.2
            p.path(_rrect(xx, y - 5.5, xx + 1.8, y + .5, .9), p.solid(e.villi))
    else:
        p.path(_rrect(x0 + .5, y - 3.5, x1 - .5, y + .5, 1.2), p.solid(e.apical))


def _epi_columnar(e):
    p = e.p
    n = 9
    w = 200 / n
    goblet = 4 if e.rich else -1
    for i in range(n):
        x = i * w
        e.body(_rrect(x, 24, x + w, 88, 3.5), i)
        if i == goblet:                               # a goblet cell: a mucus cup on top, the nucleus pressed down
            p.path(f"M{x + 4:.1f},26 C{x + 2:.1f},40 {x + 3:.1f},56 {x + w / 2:.1f},62 C{x + w - 3:.1f},56 "
                   f"{x + w - 2:.1f},40 {x + w - 4:.1f},26 Z", p.solid(p.part("mucus", p.nat("#E4E9F2"))))
            e.nucleus(x + w / 2, 74, 5.5, 4.6)
            continue
        _brush(e, x, x + w, 24)
        e.nucleus(x + w / 2, 66, 5.2, 9)
    e.basement()


def _cilia(e, x0, x1, y):
    p = e.p
    if e.rich:
        for k in range(int((x1 - x0 - 2) / 3.4)):
            xx = x0 + 2 + k * 3.4
            p.stroke(f"M{xx:.1f},{y:.1f} C{xx + 1.5:.1f},{y - 5:.1f} {xx - 1.5:.1f},{y - 9:.1f} "
                     f"{xx + 1:.1f},{y - 14:.1f}", e.cilia, w=_thin(p, .9))
    else:
        for k in range(int((x1 - x0) / 5)):
            xx = x0 + 2.5 + k * 5
            p.stroke(f"M{xx:.1f},{y:.1f} L{xx + 1:.1f},{y - 8:.1f}", e.cilia, w=_thin(p, 1.2))


def _epi_pseudo(e):
    p = e.p
    n = 7
    w = 200 / n
    goblet = 3 if e.rich else -1
    for i in range(n - 1):                            # the short basal cells, between the tall cells' feet
        b = (i + 1) * w
        e.body(f"M{b:.1f},54 C{b + 7:.1f},62 {b + w / 2 - 3:.1f},76 {b + w / 2 - 4:.1f},88 L{b - w / 2 + 4:.1f},88 "
               f"C{b - w / 2 + 3:.1f},76 {b - 7:.1f},62 {b:.1f},54 Z", i + 1)
        e.nucleus(b, 79, 4.8, 4.4)
    for i in range(n):                                # the tall cells: wide at the top, narrowing to a foot
        a, b, c = i * w, (i + 1) * w, (i + .5) * w
        e.body(f"M{a:.1f},20 L{b:.1f},20 L{b:.1f},52 C{b:.1f},64 {c + 4:.1f},74 {c + 4:.1f},88 L{c - 4:.1f},88 "
               f"C{c - 4:.1f},74 {a:.1f},64 {a:.1f},52 Z", i)
        if i == goblet:
            p.path(f"M{a + 4:.1f},22 C{a + 2:.1f},34 {a + 4:.1f},44 {c:.1f},48 C{b - 4:.1f},44 {b - 2:.1f},34 "
                   f"{b - 4:.1f},22 Z", p.solid(p.part("mucus", p.nat("#E4E9F2"))))
            e.nucleus(c, 58, 4.6, 5.4)
            continue
        _cilia(e, a, b, 20)
        e.nucleus(c, 38 if i % 2 else 48, 5.4, 8)
    e.basement()


def _epi_stratified(e):
    rows = ((9, 70, 88, 4.6, 4.4, 0), (7, 53, 70, 5.2, 4.6, .5), (6, 39, 53, 6, 3.6, 0),
            (4, 30, 39, 8, 2.2, .5), (4, 22, 30, 8, 1.6, 0))
    for r, (n, y0, y1, rx, ry, shift) in enumerate(rows):
        w = 200 / n
        xs = [(i + shift - (1 if shift else 0)) * w for i in range(n + (1 if shift else 0))]
        for i, x in enumerate(xs):
            a, b = max(0, x), min(200, x + w)
            if b - a < 3:
                continue
            e.body(_rrect(a, y0, b, y1, 2.5 if r < 3 else 3.5), i + r)
            if r < 4 or e.rich:                       # the top squames keep only a flat trace of a nucleus
                e.nucleus((a + b) / 2, (y0 + y1) / 2, min(rx, (b - a) / 2 - 1), ry)
    e.basement()


def _epi_transitional(e):
    p = e.p
    n = 9
    w = 200 / n
    for i in range(n):
        x = i * w
        e.body(_rrect(x, 70, x + w, 88, 2.5), i)
        e.nucleus(x + w / 2, 79, 4.4, 4.2)
    n2 = 6
    w2 = 200 / n2
    for i in range(n2):
        x = i * w2
        e.body(_rrect(x, 48, x + w2, 70, 3), i + 1)
        e.nucleus(x + w2 / 2, 59, 5.6, 5)
    n3 = 4
    w3 = 200 / n3
    for i in range(n3):                               # the umbrella cells, domed, one with two nuclei
        x = i * w3
        e.body(f"M{x:.1f},48 L{x:.1f},32 C{x:.1f},20 {x + w3 * .2:.1f},16 {x + w3 / 2:.1f},16 "
               f"C{x + w3 * .8:.1f},16 {x + w3:.1f},20 {x + w3:.1f},32 L{x + w3:.1f},48 Z", i)
        if e.rich and not _line(p):                   # the stiff apical plaque of the umbrella cells
            p.stroke(f"M{x + 2:.1f},31 C{x + 2:.1f},21 {x + w3 * .22:.1f},18.5 {x + w3 / 2:.1f},18.5 "
                     f"C{x + w3 * .78:.1f},18.5 {x + w3 - 2:.1f},21 {x + w3 - 2:.1f},31", e.apical, w=_thin(p, 1.6))
        if i == 1:
            e.nucleus(x + w3 * .33, 33, 6, 5.4)
            e.nucleus(x + w3 * .67, 33, 6, 5.4)
        else:
            e.nucleus(x + w3 / 2, 33, 7, 6)
    e.basement()


_EPI_DRAW = {"squamous": _epi_squamous, "cuboidal": _epi_cuboidal, "columnar": _epi_columnar,
             "pseudostratified": _epi_pseudo, "stratified": _epi_stratified, "transitional": _epi_transitional}


def _epithelium(p):
    """A sheet of epithelial cells on its basement membrane. With no form, a row of tall cells with their nuclei
    (as it has always been drawn). pose: {"form": "squamous" | "cuboidal" | "columnar" (a brush border; large, a
    goblet cell among them) | "pseudostratified" (ciliated, the nuclei at different heights, short basal cells) |
    "stratified" (squamous: basal cells, polygonal cells, flat squames on top) | "transitional" (umbrella cells on
    top), "colors": {"cell", "nucleus", "apical", "basement", "cilia", "microvilli", "mucus"}}."""
    form = _epi_form(p.p.get("form") or p.p.get("type"))
    if form:
        p.space(200, 94)
        return _EPI_DRAW[form](_Epi(p))
    col = p.color
    p.color = p.part("cell", col)
    try:
        _EPI_DEFAULT(p)
    finally:
        p.color = col
    if p.rich:                                        # the basement membrane under the row
        p.path("M0,96 L100,96 L100,100 L0,100 Z", p.solid(p.part("basement", p.nat("#C9B48E"))))


G.GLYPHS["epithelium"].draw = _epithelium
_parts("epithelium", ("cell", "nucleus", "apical", "basement", "cilia", "microvilli", "mucus"),
       {"cell": (.3, .5), "nucleus": (.5, .72), "apical": (.5, .22), "apical surface": (.5, .22),
        "basement": (.5, .97), "basement membrane": (.5, .97), "cilia": (.3, .12), "microvilli": (.3, .22),
        "brush border": (.3, .22), "goblet": (.5, .4)})
for _form in _EPI_DRAW:
    _aliases = {
        "squamous": ("simple squamous epithelium", "squamous epithelium", "mesothelium",
                     "endothelium", "simple squamous"),
        "cuboidal": ("simple cuboidal epithelium", "cuboidal epithelium", "simple cuboidal",
                     "glandular epithelium"),
        "columnar": ("simple columnar epithelium", "columnar epithelium", "simple columnar", "brush border"),
        "pseudostratified": ("pseudostratified epithelium", "pseudostratified columnar epithelium",
                             "ciliated epithelium", "respiratory epithelium", "ciliated pseudostratified epithelium"),
        "stratified": ("stratified squamous epithelium", "stratified epithelium", "stratified squamous",
                       "squamous stratified epithelium"),
        "transitional": ("transitional epithelium", "urothelium", "bladder epithelium", "umbrella cells"),
    }[_form]
    glyph(f"{_form}_epithelium", "organs", f"{_form.capitalize()} epithelium", 64, 30, "cell", aliases=_aliases)(
        _form_of("epithelium", {"form": _form}))
    _parts(f"{_form}_epithelium", G.GLYPHS["epithelium"].extra["parts"])


# ------------------------------------------------------------------ cell junctions
_JUNCTION = {"tight": "tight", "tj": "tight", "occluding": "tight", "zonulaoccludens": "tight", "claudin": "tight",
             "gap": "gap", "connexon": "gap", "connexin": "gap", "electrical": "gap", "communicating": "gap",
             "adherens": "adherens", "adherent": "adherens", "aj": "adherens", "zonulaadherens": "adherens",
             "cadherin": "adherens", "anchoring": "adherens", "desmosome": "desmosome", "desmosomal": "desmosome",
             "maculaadherens": "desmosome", "spotdesmosome": "desmosome", "desmoglein": "desmosome"}


@glyph("junction", "membrane", "Cell junction (tight, gap, adherens, desmosome)", 40, 30, "membrane",
       aliases=("cell junction", "cell-cell junction", "intercellular junction", "junctional complex",
                "cell junctions"))
def _junction(p):
    """Two neighbouring cells' membranes in section, one cell above and one below, held together. pose: {"type":
    "tight" (the membranes meet at kissing points, where claudin strands seal the space; large, the adaptors on
    the inner face) | "gap" (the membranes close and parallel, bridged by connexon channels; large, small molecules
    passing) | "adherens" (cadherin pairs across the space, catenins on the inner face holding a bundle of actin) |
    "desmosome" (cadherins meeting at a dense midline, a thick plaque inside each membrane, keratin filaments
    looping into it), "colors": {"membrane", "protein", "cytoplasm", "adaptor", "cargo", "plaque",
    "filament"}}."""
    p.space(160, 120)
    rich = p.rich
    kind = _JUNCTION.get(re.sub(r"[^a-z]", "", str(p.p.get("type") or p.p.get("form") or "tight").lower()), "tight")
    mem = p.part("membrane", p.nat("#E9C29B"))
    prot = p.part("protein", p.nat("#6FA8A0" if kind == "gap" else "#8C84C6"))
    cyto = p.part("cytoplasm", S.mix(p.st.color("cell"), p.st.bg, .6))
    w = 8.0
    _flat_fill(p, "M0,0 L160,0 L160,44 L0,44 Z", cyto)
    _flat_fill(p, "M0,76 L160,76 L160,120 L0,120 Z", cyto)
    if kind in ("adherens", "desmosome"):
        return _anchoring(p, kind, mem, cyto, w, rich)
    if kind == "tight":
        kiss = (40, 80, 120)
        def y_of(x, base, s):
            return base + s * 10 * sum(math.exp(-((x - k) / 10) ** 2) for k in kiss)
        up = [(x, y_of(x, 46, 1)) for x in range(0, 161, 2)]
        lo = [(x, y_of(x, 74, -1)) for x in range(0, 161, 2)]
        _bilayer(p, up, mem, w, rich)
        _bilayer(p, lo, mem, w, rich)
        for k in kiss:
            for dx in ((-6, 0, 6) if rich else (0,)):
                x = k + dx
                yu, yl = y_of(x, 46, 1), y_of(x, 74, -1)
                m = (yu + yl) / 2
                p.path(_rrect(x - 2.6, yu - 6, x + 2.6, m, 2.4), p.solid(prot))
                p.path(_rrect(x - 2.6, m, x + 2.6, yl + 6, 2.4), p.solid(prot))
            if rich:                                  # the adaptors (ZO proteins) on the cytoplasmic faces
                ad = p.part("adaptor", p.nat("#D4A35E"))
                for y in (y_of(k, 46, 1) - 11, y_of(k, 74, -1) + 11):
                    p.path(_ep(k, y, 9, 3.6), p.solid(ad))
        return
    # gap junction: parallel membranes bridged by connexon pairs
    up = _chain(0, 50, (("L", (160, 50)),))
    lo = _chain(0, 70, (("L", (160, 70)),))
    _bilayer(p, up, mem, w, rich)
    _bilayer(p, lo, mem, w, rich)
    xs = (18, 44, 70, 96, 122, 148) if rich else (24, 64, 104, 144)
    cargo = p.part("cargo", p.nat("#E3A25C"))
    for i, x in enumerate(xs):
        for y0, y1 in ((41, 60), (60, 79)):
            for s in (-1, 1):
                p.path(_rrect(x + s * 2 - (5.5 if s < 0 else 0), y0, x + s * 2 + (5.5 if s > 0 else 0), y1, 2.6),
                       p.solid(prot))
        if rich and i in (1, 4):                      # small molecules passing through the channel
            for y in (48, 58, 68):
                _dot(p, x, y, 1.5, cargo)


def _cadherin(p, x, y0, y1, col, rich, lean=1.0):
    """One cadherin reaching from a membrane (y0) to the middle of the space (y1): a chain of domains, leaning
    a little, as the extracellular repeats are drawn. At icon size one rounded rod."""
    if not rich:
        p.path(_rrect(x - 2.2, min(y0, y1), x + 2.2, max(y0, y1), 2.1), p.solid(col))
        return
    n = 4
    for i in range(n):
        a = y0 + (y1 - y0) * i / n
        b = y0 + (y1 - y0) * (i + 1) / n
        cx = x + lean * (1.6 if i % 2 else -1.6)
        p.path(_ep(cx, (a + b) / 2, 2.6, abs(b - a) / 2 + .4), p.solid(col))


def _anchoring(p, kind, mem, cyto, w, rich):
    """The anchoring junctions: two parallel membranes about 20 nm apart, bridged by cadherins. An adherens
    junction holds a bundle of actin on each side through its catenins; a desmosome has a dense midline in the
    space and a thick plaque inside each membrane with keratin filaments looping into it."""
    des = kind == "desmosome"
    prot = p.part("protein", p.nat("#8C84C6" if des else "#6FA8A0"))
    adapt = p.part("adaptor", p.nat("#D4A35E"))
    plaque = p.part("plaque", p.nat("#9A86C8" if des else "#D4A35E"))
    fil = p.part("filament", p.nat("#C8625E" if not des else "#B08D62"))
    yu, yl = 44.0, 76.0                                # the two membranes (their middle lines)
    up = _chain(0, yu, (("L", (160, yu)),))
    lo = _chain(0, yl, (("L", (160, yl)),))
    _bilayer(p, up, mem, w, rich)
    _bilayer(p, lo, mem, w, rich)
    x0, x1 = (30, 130) if des else (14, 146)
    n = (6 if des else 7) if rich else 4
    xs = [x0 + (x1 - x0) * i / (n - 1) for i in range(n)]
    mid = (yu + yl) / 2
    for i, x in enumerate(xs):                         # cadherin pairs meeting in the middle of the space
        _cadherin(p, x, yu + w / 2, mid, prot, rich, lean=1 if i % 2 else -1)
        _cadherin(p, x, yl - w / 2, mid, prot, rich, lean=-1 if i % 2 else 1)
    if des:
        if rich and not _line(p):                      # the dense midline where the cadherins overlap
            _flat_fill(p, _rrect(x0 - 4, mid - 1.2, x1 + 4, mid + 1.2, 1.2), S.mix(prot, p.st.ink, .25))
        for y, s in ((yu - w / 2, -1), (yl + w / 2, 1)):     # the outer dense plaque against each membrane
            a, b = (y - 9, y - 1.5) if s < 0 else (y + 1.5, y + 9)
            p.path(_rrect(x0 - 6, a, x1 + 6, b, 3), p.solid(plaque))
            if rich:                                   # the fainter inner plaque beyond it
                a2, b2 = (y - 14, y - 10) if s < 0 else (y + 10, y + 14)
                p.path(_rrect(x0 - 2, a2, x1 + 2, b2, 2), p.solid(S.mix(plaque, cyto, .5)))
        # keratin filaments: each comes in from the cytoplasm, dips into the plaque and turns back out
        loops = ((40, 60), (70, 90), (100, 120)) if rich else ((58, 102),)
        for y, s in ((yu - w / 2 - 9, -1), (yl + w / 2 + 9, 1)):
            for j, (a, b) in enumerate(loops):
                far = y + s * (28 if rich else 22)
                tip = y + s * 1.5
                sway = (3 if j % 2 else -3) if rich else 0
                d = (f"M{a + sway:.1f},{far:.1f} C{a - 2:.1f},{(far + tip) / 2:.1f} {a:.1f},{tip:.1f} "
                     f"{(a + b) / 2:.1f},{tip:.1f} C{b:.1f},{tip:.1f} {b + 2:.1f},{(far + tip) / 2:.1f} "
                     f"{b - sway:.1f},{far:.1f}")
                p.stroke(d, fil, w=max(_thin(p, .9), p.sx(2.2)))
        return
    # adherens: catenins on the inner face and a bundle of actin running along it
    for y, s in ((yu - w / 2, -1), (yl + w / 2, 1)):
        for i, x in enumerate(xs):
            yb = y + s * 4.5                           # beta-catenin on the cadherin's tail
            p.path(_ep(x, yb, 3.4, 2.6), p.solid(adapt))
            if rich:                                   # alpha-catenin reaching to the actin
                p.path(_ep(x + 1.5, yb + s * 6, 2.8, 3.4), p.solid(S.tone(adapt, -.08)))
        ya = y + s * (17 if rich else 11)              # the actin bundle, a cable of beads
        rows = (ya - 2.6, ya + 2.6) if rich else (ya,)
        for k, yy in enumerate(rows):
            step = 5.2 if rich else 9
            n = int(150 / step)
            for j in range(n):
                _dot(p, 6 + j * step + (step / 2 if k % 2 else 0), yy, 2.3 if rich else 3.2, fil)


_parts("junction", ("membrane", "protein", "cytoplasm", "adaptor", "cargo", "plaque", "filament"),
       {"membrane": (.08, .38), "protein": (.5, .5), "claudin": (.5, .5), "connexon": (.5, .5),
        "cadherin": (.5, .5), "cytoplasm": (.5, .12), "space": (.1, .5), "adaptor": (.5, .3),
        "catenin": (.5, .3), "plaque": (.5, .26), "filament": (.3, .1), "actin": (.5, .22),
        "keratin": (.3, .1), "intermediate filament": (.3, .1)})
for _k, _al in (("tight", ("tight junction", "tj", "zonula occludens", "occluding junction", "claudin", "occludin",
                           "tight junctions")),
                ("gap", ("gap junction", "connexon", "connexin", "gap junctions", "electrical synapse",
                         "communicating junction")),
                ("adherens", ("adherens junction", "adherens junctions", "adherent junction", "zonula adherens",
                              "cadherin junction", "anchoring junction", "e-cadherin junction", "belt desmosome",
                              "cadherin", "cadherins")),
                ("desmosome", ("desmosomes", "macula adherens", "spot desmosome", "desmosomal junction",
                               "desmoglein", "desmocollin", "desmoplakin"))):
    _nm = "desmosome" if _k == "desmosome" else f"{_k}_junction"
    glyph(_nm, "membrane", "Desmosome" if _k == "desmosome" else f"{_k.capitalize()} junction", 40, 30,
          "membrane", aliases=_al)(_form_of("junction", {"type": _k}))
    _parts(_nm, G.GLYPHS["junction"].extra["parts"])


# ------------------------------------------------------------------ synapse
_PRE = ("M58,0 L82,0 C82,8 84,12 92,16 C118,26 130,46 128,64 C126,80 114,86 98,86 L42,86 C26,86 14,80 12,64 "
        "C10,46 22,26 48,16 C56,12 58,8 58,0 Z")
_POST = ("M22,98 C40,95 100,95 118,98 C126,100 126,112 116,118 C104,124 88,124 82,130 L82,134 L140,134 L140,150 "
         "L0,150 L0,134 L58,134 L58,130 C52,124 36,124 24,118 C14,112 14,100 22,98 Z")
_VES = ((44, 34), (62, 28), (80, 30), (98, 36), (36, 52), (54, 48), (72, 46), (90, 52), (108, 54), (46, 68),
        (64, 64), (84, 68), (102, 70))


@glyph("synapse", "cells", "Synapse (chemical)", 30, 32, "cell_3",
       aliases=("chemical synapse", "synaptic terminal", "synaptic cleft", "presynaptic terminal", "axon terminal",
                "synaptic bouton", "bouton", "neurotransmission", "neurotransmitter release",
                "dendritic spine", "synaptic transmission", "neuromuscular junction"))
def _synapse(p):
    """A chemical synapse: the presynaptic terminal above with its vesicles, two docked at the active zone and
    one fusing to release transmitter into the cleft; the postsynaptic spine below with receptors in its membrane
    (large: the postsynaptic density under them, transmitter in every vesicle, a mitochondrion in the terminal).
    pose: {"release": false, "vesicles": n (4-13), "colors": {"presynaptic", "postsynaptic", "vesicles",
    "transmitter", "receptor", "mitochondria", "density"}}."""
    p.space(140, 150)
    rich = p.rich
    line = _line(p)
    pre = p.part("presynaptic", p.nat("#A9C3E6"))
    post = p.part("postsynaptic", p.nat("#F2C7A8"))
    ves = p.part("vesicles", p.nat("#FBF1D2"))
    tx = p.part("transmitter", p.nat("#E08A58"))
    rec = p.part("receptor", p.nat("#8C7CC4"))
    release = p.p.get("release") is None or _truthy(p.p.get("release"))
    p.path(_POST, p.solid(post))
    if rich:                                          # the postsynaptic density under the membrane
        dens = p.part("density", S.tone(post, -.14, 1.1))
        p.path("M34,101 C52,99 88,99 106,101 L104,107 C88,105 52,105 36,107 Z", p.solid(dens))
    nrec = 7 if rich else 4
    for i in range(nrec):
        x = 38 + i * 64 / (nrec - 1)
        p.path(_rrect(x - 2.8, 92, x + 2.8, 102, 2.4), p.solid(rec))
    p.path(_PRE, p.solid(pre))
    if rich:
        mito = p.part("mitochondria", _c(p, "mitochondrion"))
        p.path(_ep(36, 40, 13, 7), p.solid(mito))
        if not line:
            p.stroke("M26,40 C28,35 30,45 32,40 C34,35 36,45 38,40 C40,35 42,45 44,40 C45,37 46,42 47,40",
                     _edge(p, mito), w=_thin(p, .8))
    n = _count(p.p.get("vesicles"), 13 if rich else 6, 4, 13) or (13 if rich else 6)
    places = _VES if rich else ((50, 40), (74, 34), (96, 44), (44, 62), (68, 58), (92, 64))
    if rich:
        places = [v for v in places if not (v[0] < 52 and v[1] < 46)]      # clear of the mitochondrion
    r = 6.2 if rich else 8
    for (x, y) in list(places)[:n]:
        p.circ(x, y, r, p.solid(ves))
        if rich and not line:
            for dx, dy in ((-2, -1.5), (2, -1), (0, 2.2)):
                _dot(p, x + dx, y + dy, 1.05, tx)
    for x in ((50, 70) if rich else (56,)):           # docked at the active zone
        p.circ(x, 86 - r - .5, r, p.solid(ves))
    if release:                                       # one vesicle fused, open into the cleft
        x = 96 if rich else 90
        p.path(f"M{x - 7:.1f},86 C{x - 8:.1f},80 {x - 7:.1f},74 {x:.1f},74 C{x + 7:.1f},74 {x + 8:.1f},80 "
               f"{x + 7:.1f},86 Z", p.solid(ves))
        for dx, dy in ((-6, 90), (0, 92), (6, 89), (-2, 95), (10, 94), (-10, 93)) if rich else ((-4, 91), (4, 92)):
            _dot(p, x + dx, dy, 1.5 if rich else 2.2, tx)


_parts("synapse", ("presynaptic", "postsynaptic", "vesicles", "transmitter", "receptor", "mitochondria", "density"),
       {"presynaptic": (.5, .12), "terminal": (.5, .12), "bouton": (.5, .12), "axon": (.5, .02),
        "postsynaptic": (.5, .8), "spine": (.5, .8), "dendrite": (.5, .95), "vesicles": (.5, .3),
        "vesicle": (.5, .3), "cleft": (.86, .61), "synaptic cleft": (.86, .61), "transmitter": (.68, .61),
        "neurotransmitter": (.68, .61), "receptor": (.38, .64), "receptors": (.38, .64), "mitochondria": (.26, .27),
        "density": (.5, .69), "psd": (.5, .69), "active zone": (.5, .57)})


# the nucleus no longer answers to "nuclear envelope": the element drawn for it is here; "chemicals" still means a
# small molecule, not the chemical synapse
G.GLYPHS["nucleus"].aliases = tuple(a for a in G.GLYPHS["nucleus"].aliases if a.lower() != "nuclear envelope")
G.GLYPHS["small_molecule"].aliases += ("chemicals",)
G._INDEX = None
