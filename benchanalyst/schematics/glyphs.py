"""The element library: parametric glyphs drawn by code, so every element follows the style (colour, fill mode,
outline, corner, shading) and the whole figure restyles at once.

A glyph is drawn at the size it is placed (no scaling transform, so line weights stay what the style says) from a
path in a 100 x 100 unit box, or in a design space of its own proportions (Pen.space), as the animals are. Genetic parts follow SBOL Visual (sbolstandard.org/visual), so a construct reads the
same as in any synthetic-biology paper. Imported icons (assets.py) join the same catalog with their licence.

    GLYPHS                         name -> Glyph(name, category, label, w, h, role, membrane, aliases, draw)
    CATEGORIES                     category key -> name, in the library's order
    find(name) -> Glyph | None     by name or alias (case, spaces and hyphens ignored)
    nearest(name) -> name          the closest glyph to a name a model invented ("t-lymphocyte" -> t_cell)
    draw(doc, name, x, y, w=None, h=None, color=None, eid=None, params=None) -> svg   centred at (x, y)
    catalog() -> [{name, category, label, w, h, role, membrane}]
"""

import difflib
import math
import re
from dataclasses import dataclass, field

from . import styles as S
from . import naturals as N
from .svg import esc, f

CATEGORIES = {
    "molecules": "Molecules",
    "membrane": "Membrane proteins",
    "nucleic": "DNA and RNA",
    "states": "Modifications",
    "cells": "Cells",
    "immune": "Immune cells",
    "organelles": "Organelles",
    "microbes": "Microbes and viruses",
    "organisms": "Organisms",
    "organs": "Organs and tissue",
    "lab": "Lab equipment",
    "readouts": "Readouts",
    "genetic": "Genetic parts (SBOL Visual)",
    "symbols": "Symbols",
}


@dataclass
class Glyph:
    name: str
    category: str
    label: str
    w: float
    h: float
    role: str
    draw: object
    membrane: bool = False          # spans a membrane (the layout centres it on the bilayer)
    aliases: tuple = ()
    baseline: bool = False          # a genetic part drawn on a DNA baseline at mid-height
    source: str = "built-in"
    license: str = "MIT (BioAnalyst)"
    extra: dict = field(default_factory=dict)


GLYPHS = {}


def glyph(name, category, label, w, h, role, membrane=False, aliases=(), baseline=False):
    def deco(fn):
        GLYPHS[name] = Glyph(name, category, label, w, h, role, fn, membrane, tuple(aliases), baseline)
        return fn
    return deco


# ------------------------------------------------------------------ the drawing context
_CMD = re.compile(r"([MLCQSTHVZmlcqsthvz])([^MLCQSTHVZmlcqsthvz]*)")
_NUM = re.compile(r"-?\d*\.?\d+(?:e-?\d+)?")


# the size (pt, the smaller side) from which an element is drawn in its detailed version: a figure's subject, not an
# icon in a row (pose "detail": "rich" or "simple" overrides it)
DETAIL_PT = 40.0
_ASKED = None                           # while the catalogue is built: the part names elements ask for


class Pen:
    """Draws in a 100 x 100 unit box mapped onto (x0, y0, w, h) in points."""

    def __init__(self, doc, x0, y0, w, h, color, params=None):
        self.doc, self.x0, self.y0, self.w, self.h = doc, x0, y0, w, h
        self.color = color
        self.st = doc.style
        self.p = params or {}
        self.out = []
        self.uw = self.uh = 100.0       # the design space; space() changes it
        self.natural = True             # False when the element was given its own colour

    @property
    def rich(self):
        """Whether to draw the detailed version: pose "detail" says so, or the element is drawn large (DETAIL_PT)."""
        d = str(self.p.get("detail", "")).strip().lower()
        if d in ("simple", "icon", "low", "false", "plain"):
            return False
        if d in ("rich", "detailed", "high", "true", "full"):
            return True
        return min(self.w, self.h) >= DETAIL_PT

    # coordinates
    def space(self, uw, uh):
        """Draw in a uw x uh design space (the glyph's own proportions) instead of 100 x 100, so circles stay
        round and widths mean the same in x and y."""
        self.uw, self.uh = float(uw), float(uh)

    def X(self, u):
        return self.x0 + u * self.w / self.uw

    def Y(self, v):
        return self.y0 + v * self.h / self.uh

    def sx(self, u):
        return u * self.w / self.uw

    def sy(self, v):
        return v * self.h / self.uh

    def d(self, path):
        """A unit path (absolute M L C Q S T H V Z) in points."""
        out = []
        for cmd, args in _CMD.findall(path):
            nums = [float(n) for n in _NUM.findall(args)]
            if cmd == "H":
                out.append("H" + " ".join(f(self.X(n)) for n in nums))
            elif cmd == "V":
                out.append("V" + " ".join(f(self.Y(n)) for n in nums))
            elif cmd in "Zz":
                out.append("Z")
            else:
                pts = [f"{f(self.X(nums[i]))},{f(self.Y(nums[i + 1]))}" for i in range(0, len(nums) - 1, 2)]
                out.append(cmd.upper() + " ".join(pts))
        return " ".join(out)

    # paints
    def paint(self, color=None, kind="radial", alpha=None):
        return self.doc.paint(color or self.color, kind, fill_alpha=alpha)

    def tone(self, t):
        """The glyph's colour, lighter (t > 0) or darker (t < 0)."""
        return S.lighter(self.color, t) if t > 0 else S.darker(self.color, -t)

    def nat(self, color, keep=0.0):
        """A part's natural colour (a fly's tan, a frog's green). An element given its own colour uses that
        instead, so one mouse can be drawn brown and another black."""
        if not self.natural:
            return self.color
        if getattr(self.st, "soft", True):    # drawn soft like the style's own colours (styles.soften), then
            color = N.snap(S.soften(color, self.st.dark))   # one of the natural table's colours when one is close
        return S.mix(color, self.color, keep) if keep else color

    def part(self, name, default):
        """A named part's colour: pose {"colors": {"nucleus": "#C2A9DF", ...}} recolours any part of any element
        that declares it; otherwise the default (usually a role colour of the style)."""
        if _ASKED is not None:
            _ASKED.add(name)
        cols = self.p.get("colors")
        v = cols.get(name) if isinstance(cols, dict) else None
        return S.resolve_color(str(v), self.st, "neutral") if v else default

    def solid(self, color=None, kind="radial"):
        """Like paint, but opaque in outline-only styles too: for a part that hides what is behind it."""
        return self.doc.paint(color or self.color, kind, fill_alpha=1)

    def fill_only(self, color=None, kind="radial"):
        """The style's fill for this colour with no outline (the outline is then drawn as open strokes)."""
        return re.sub(r' stroke[-\w]*="[^"]*"', "", self.doc.paint(color or self.color, kind, fill_alpha=1))

    def shade(self, path, color, alpha=0.5, asked=False):
        """A soft patch of shading or light with no outline; skipped where shapes are outlines only. A white patch
        is a gloss highlight: skipped too where the style draws no highlights (a flat look has no gloss), unless
        the pose asked for it (asked=True: a flat light streak on glass the spec wants)."""
        if self.st.fill != "none" and (asked or not (str(color).upper() == "#FFFFFF" and not self.st.highlight)):
            self.out.append(f'<path d="{self.d(path)}" fill="{color}" fill-opacity="{f(alpha)}"/>')

    def dot(self, cx, cy, r, color):
        """A plain filled dot of radius r design units (an eye, a nostril)."""
        k = min(self.w / self.uw, self.h / self.uh)
        self.out.append(f'<circle cx="{f(self.X(cx))}" cy="{f(self.Y(cy))}" r="{f(r * k)}" fill="{color}"/>')

    def line(self, color=None, w=None, dash=None):
        w = w if w is not None else max(self.st.stroke, .5)
        if self.doc.proposed and dash is None and w >= max(self.st.stroke, .5) * .95:
            # a proposed glyph made of strokes (a strand, a wave) is dashed like a proposed outline
            return self.doc.line_paint(color or self.doc.proposed_edge(self.color), w, self.st.dash)
        if not color:
            color = (self.st.ink if self.st.fill == "none" else S.edge_tone(self.color) if self.st.outline == "tone"
                     else S.darker(self.color, .38))
        return self.doc.line_paint(color, w, dash)

    # shapes
    def path(self, path, paint=None):
        self.out.append(f'<path d="{self.d(path)}" {paint or self.paint()}/>')

    def stroke(self, path, color=None, w=None, dash=None):
        self.out.append(f'<path d="{self.d(path)}" {self.line(color, w, dash)}/>')

    def ell(self, cx, cy, rx, ry, paint=None):
        self.out.append(f'<ellipse cx="{f(self.X(cx))}" cy="{f(self.Y(cy))}" rx="{f(self.sx(rx))}" '
                        f'ry="{f(self.sy(ry))}" {paint or self.paint()}/>')

    def circ(self, cx, cy, r, paint=None):
        """A circle of radius r units of the smaller side."""
        k = min(self.w / self.uw, self.h / self.uh) if self.uw != 100 or self.uh != 100 else min(self.w, self.h) / 100
        self.out.append(f'<circle cx="{f(self.X(cx))}" cy="{f(self.Y(cy))}" r="{f(r * k)}" '
                        f'{paint or self.paint()}/>')

    def rect(self, x, y, w, h, r=None, paint=None):
        rr = self.st.radius if r is None else r * min(self.w, self.h) / 100
        rr = max(0, min(rr, self.sx(w) / 2, self.sy(h) / 2))
        self.out.append(f'<rect x="{f(self.X(x))}" y="{f(self.Y(y))}" width="{f(self.sx(w))}" '
                        f'height="{f(self.sy(h))}" rx="{f(rr)}" {paint or self.paint(kind="linear")}/>')

    def text(self, cx, cy, s, size=None, color=None, weight="bold"):
        size = size or max(4.0, min(self.w, self.h) * 0.42)
        self.out.append(f'<text x="{f(self.X(cx))}" y="{f(self.Y(cy) + size * .35)}" font-family="{esc(self.st.font)}" '
                        f'font-size="{f(size)}" font-weight="{weight}" text-anchor="middle" '
                        f'fill="{color or S.text_on(self.color, self.st)}">{esc(s)}</text>')

    def shine(self, cx, cy, rx, ry):
        if self.st.highlight and not self.doc.flat:
            self.out.append(f'<ellipse cx="{f(self.X(cx))}" cy="{f(self.Y(cy))}" rx="{f(self.sx(rx))}" '
                            f'ry="{f(self.sy(ry))}" fill="#FFFFFF" fill-opacity="0.35"/>')

    def svg(self):
        return "".join(self.out)


def _c(pen, role):
    """A role's colour in this style (for glyph parts that have their own role, such as a cell's nucleus); pose
    {"colors": {role: colour}} recolours that part of the element."""
    return pen.part(role, pen.st.color(role))


# ================================================================== molecules
# Proteins and small molecules are flat shapes; drawn large (Pen.rich) each gains what a good illustration gives
# it, still flat: a second domain in a second tone, a binding pocket, a rim of light along the lit edge. The body
# is filled first, the details flat on top with no outline, and the outline drawn again over them (_rim).
def _rim(p, d, col):
    """The outline of a shape already filled, drawn again over the flat details laid on it."""
    paint = re.sub(r' fill-opacity="[^"]*"', "", re.sub(r'fill="[^"]*"', 'fill="none"', p.solid(col)))
    if "stroke=" in paint:
        p.out.append(f'<path d="{p.d(d)}" {paint}/>')


def _arc(cx, cy, rx, ry, a0, a1, n=12):
    """An open arc of an ellipse from a0 to a1 degrees (0 is to the right, 90 down)."""
    pts = [(cx + rx * math.cos(math.radians(a0 + (a1 - a0) * i / n)),
            cy + ry * math.sin(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]
    return "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts)


def _glint(p, cx, cy, rx, ry, col, a0=200, a1=250, w=1.0):
    """A rim of light: a short arc in a lighter tone of the shape's own colour along its lit (upper left) edge.
    Flat, not a gloss; nothing in an outline-only style."""
    if p.st.fill != "none":
        p.stroke(_arc(cx, cy, rx, ry, a0, a1), S.tone(col, .06, chroma=.9), w=max(_thin(p, .6), p.sx(w)))


def _groove(p, d, col):
    """A fold or a seam between two domains: a thin line in a tone between the outline and the fill."""
    p.stroke(d, p.st.ink if p.st.fill == "none" else S.mix(_edge_of(p, col), col, .45), w=_thin(p, .6))


@glyph("protein", "molecules", "Protein", 24, 20, "protein", aliases=("polypeptide", "factor", "molecule"))
def _protein(p):
    """A globular protein. Drawn large: a second domain in a second tone, the binding pocket between them, a rim
    of light. pose: "ligand": true sets a ligand in the pocket (so does a ligand colour); "colors": {"body",
    "domain", "ligand"}."""
    body = p.part("body", p.color)
    d = "M18,52 C12,26 38,8 60,13 C86,19 94,44 86,66 C78,88 44,94 27,81 C17,73 21,62 18,52 Z"
    p.path(d, p.solid(body))
    if not p.rich:
        return
    dom = p.part("domain", _tn(p, body, -.07))
    lig = p.part("ligand", None)
    if p.st.fill != "none":
        _fl(p, "M60,13 C86,19 94,44 86,66 C80,80 68,86 58,84 C62,72 54,62 58,52 C62,42 52,30 60,13 Z", dom)
        _fl(p, _ep(80, 50, 7, 8.5), _tn(p, dom, -.13))                           # the pocket
    _groove(p, "M60,13 C52,30 62,42 58,52 C54,62 62,72 58,84", body)
    _glint(p, 52, 50, 32, 33, body, 195, 250, 2.4)
    _rim(p, d, body)
    if lig or _truthy(p.p.get("ligand")):
        p.path(_ep(84, 50, 7, 6.5), p.solid(lig or p.st.color("ligand")))




@glyph("protein_complex", "molecules", "Protein complex", 34, 24, "protein", aliases=("complex", "heterodimer"))
def _complex(p):
    """A complex of three subunits; drawn large each has its rim of light. pose: "colors": {"subunit 1",
    "subunit 2", "subunit 3"} (the large one, the left one, the lower one)."""
    main = p.part("subunit 1", p.color)
    left = p.part("subunit 2", p.tone(.25))
    low = p.part("subunit 3", p.tone(-.15))
    p.path("M6,58 C4,34 22,20 38,24 C54,28 58,48 52,66 C46,84 22,88 12,78 C7,72 7,64 6,58 Z", p.solid(left))
    p.path("M40,46 C38,20 60,8 76,14 C94,20 98,44 90,62 C82,82 58,86 46,74 C41,68 41,56 40,46 Z", p.solid(main))
    p.path("M30,74 C30,62 42,56 52,60 C62,64 64,76 58,86 C52,95 36,95 32,88 C30,84 30,79 30,74 Z", p.solid(low))
    if p.rich:
        _glint(p, 29, 56, 20, 27, left, 200, 250, 2.2)
        _glint(p, 68, 46, 24, 30, main, 205, 255, 2.2)
        _glint(p, 46, 76, 14, 15, low, 195, 250, 2)
        _groove(p, "M56,30 C62,40 60,52 52,60", main)




@glyph("kinase", "molecules", "Kinase", 24, 22, "kinase", aliases=("protein kinase", "jak", "src", "mapk"))
def _kinase(p):
    p.path("M22,40 C18,20 38,8 54,12 C70,16 76,30 70,42 C64,52 30,54 22,40 Z", p.paint(p.tone(.2)))
    p.path("M10,66 C8,48 30,42 52,46 C78,50 94,58 90,76 C86,94 54,96 32,92 C18,89 11,80 10,66 Z")
    p.shine(40, 22, 10, 5)


@glyph("enzyme", "molecules", "Enzyme", 24, 22, "enzyme", aliases=("protease", "ligase", "polymerase"))
def _enzyme(p):
    p.path("M88,34 C80,16 62,8 46,10 C22,14 8,34 10,56 C12,80 34,94 56,92 C72,90 84,80 90,66 L56,52 Z")
    p.shine(36, 28, 12, 7)


@glyph("tf", "molecules", "Transcription factor", 26, 20, "tf",
       aliases=("transcription factor", "repressor", "activator", "stat", "nfkb"))
def _tf(p):
    p.ell(32, 50, 28, 36)
    p.ell(68, 50, 28, 36, p.paint(p.tone(-.1)))
    p.shine(26, 32, 10, 8)


@glyph("antibody", "molecules", "Antibody", 22, 26, "antibody", aliases=("igg", "immunoglobulin", "nanobody"))
def _antibody(p):
    p.path("M44,48 L44,94 C44,97 56,97 56,94 L56,48 Z")
    p.path("M44,50 L14,16 C11,12 18,6 22,10 L52,42 Z")
    p.path("M56,50 L86,16 C89,12 82,6 78,10 L48,42 Z")
    p.path("M38,44 L8,10 C6,7 2,10 3,13 L33,48 Z", p.paint(p.tone(.3)))
    p.path("M62,44 L92,10 C94,7 98,10 97,13 L67,48 Z", p.paint(p.tone(.3)))


@glyph("ligand", "molecules", "Ligand", 10, 10, "ligand", aliases=("agonist", "growth factor", "signal", "hormone"))
def _ligand(p):
    """A ligand. Drawn large: the face that binds in a second tone, a rim of light. pose: "colors": {"body",
    "binding site"}."""
    body = p.part("body", p.color)
    d = _ep(50, 50, 44, 44)
    p.path(d, p.solid(body))
    if not p.rich:
        return
    site = p.part("binding site", _tn(p, body, -.1))
    if p.st.fill != "none":
        _fl(p, "M84,22 C98,40 98,62 84,80 C76,66 74,36 84,22 Z", site)
        _fl(p, "M24,80 C36,92 56,96 72,88 C56,90 38,88 24,80 Z", _tn(p, body, -.05))
    _groove(p, "M84,22 C74,36 76,66 84,80", body)
    _glint(p, 50, 50, 36, 36, body, 195, 250, 3)
    _rim(p, d, body)




@glyph("cytokine", "molecules", "Cytokine", 14, 14, "ligand", aliases=("chemokine", "interleukin", "interferon"))
def _cytokine(p):
    """A four-helix-bundle cytokine: four round helices seen end on. Drawn large, the bundle seen from the side:
    four helices as rods joined by loops. pose: "colors": {"helices", "loops"}."""
    hel = p.part("helices", p.color)
    if not p.rich:
        for cx, cy in ((34, 32), (66, 32), (34, 68), (66, 68)):
            p.ell(cx, cy, 24, 24, p.solid(hel))
        return
    loop = p.part("loops", _tn(p, hel, -.12))
    lw = max(_thin(p, .9), p.sx(3.2))
    lc = p.st.ink if p.st.fill == "none" else loop
    p.stroke("M30,14 C30,2 48,2 48,12 M52,88 C52,98 70,98 70,88 M70,12 C72,4 84,4 86,12", lc, w=lw)
    for i, x in enumerate((21, 41, 61, 81)):
        col = hel if i % 2 == 0 else _tn(p, hel, -.06)
        y0, y1 = (10, 90) if i % 2 == 0 else (14, 86)
        d = _pill(x - 9, y0, x + 9, y1)
        p.path(d, p.solid(col))
        if p.st.fill != "none":
            p.stroke(" ".join(f"M{x - 8},{y} C{x - 3},{y + 5} {x + 3},{y + 5} {x + 8},{y}" for y in
                              range(y0 + 14, y1 - 8, 12)), S.mix(_edge_of(p, col), col, .5), w=_thin(p, .5))
            p.stroke(f"M{x - 4.5},{y0 + 9} L{x - 4.5},{y1 - 9}", S.tone(col, .1, chroma=.8), w=p.sx(2.2))




@glyph("peptide", "molecules", "Peptide", 30, 10, "ligand", aliases=("amino acid chain", "polypeptide chain"))
def _peptide(p):
    """A short peptide: residues as beads on the backbone, in two alternating tones. pose: "colors":
    {"residues", "backbone"}."""
    xs = [10, 26, 42, 58, 74, 90]
    ys = [50, 40, 58, 42, 56, 48]
    res = p.part("residues", p.color)
    bb = p.part("backbone", _edge_of(p, res))
    p.stroke("M" + " L".join(f"{x},{y}" for x, y in zip(xs, ys)), p.st.ink if p.st.fill == "none" else bb,
             w=max(p.st.line, .6))
    for i, (x, y) in enumerate(zip(xs, ys)):
        p.circ(x, y, 26, p.solid(res if i % 2 == 0 else S.tone(res, .1, chroma=.85)))




@glyph("small_molecule", "molecules", "Small molecule", 18, 14, "small_molecule",
       aliases=("compound", "metabolite", "inhibitor", "chemical"))
def _smallmol(p):
    """A small molecule as a ring with a side chain; drawn large, a fused ring system with its double bonds and a
    few heteroatoms. pose: "colors": {"ring", "bonds", "atoms"}."""
    ring = p.part("ring", p.color)
    bond = p.part("bonds", _edge_of(p, ring))
    bc = p.st.ink if p.st.fill == "none" else bond
    if not p.rich:
        p.path("M20,50 L35,24 L65,24 L80,50 L65,76 L35,76 Z", p.solid(ring))
        p.stroke("M80,50 L96,50", bc)
        p.stroke("M30,50 L40,33 L60,33", bc, w=max(p.st.stroke, .4))
        return
    p.space(100, 78)
    atoms = p.part("atoms", p.nat("#C8695F"))
    hexa = [(30 + 15 * math.cos(math.radians(a)), 39 + 15 * math.sin(math.radians(a))) for a in range(30, 390, 60)]
    pent = [(hexa[0][0], hexa[0][1]), (hexa[5][0], hexa[5][1]), (hexa[5][0] + 14, hexa[5][1] - 4),
            (hexa[0][0] + 22, 39), (hexa[0][0] + 14, hexa[0][1] + 4)]
    p.path(_poly(hexa), p.solid(ring))
    p.path(_poly(pent), p.solid(_tn(p, ring, -.06)))
    w = max(_thin(p, .9), p.sx(1.6))
    dbl = ""                                         # the double bonds: inside the ring, along every other edge
    for k in (1, 3, 5):
        (ax, ay), (bx, by) = hexa[k], hexa[(k + 1) % 6]
        (ax, ay), (bx, by) = [(30 + (x - 30) * .72, 39 + (y - 39) * .72) for x, y in ((ax, ay), (bx, by))]
        dbl += f"M{ax + (bx - ax) * .15:.1f},{ay + (by - ay) * .15:.1f} L{ax + (bx - ax) * .85:.1f},{ay + (by - ay) * .85:.1f} "
    p.stroke(dbl, bc, w=w)
    p.stroke(f"M{pent[3][0]:.1f},39 L80,39 L88,26 M80,39 L90,50 M{hexa[3][0]:.1f},39 L6,39", bc, w=w)
    het = p.st.ink if p.st.fill == "none" else atoms
    p.path(_ep(88, 24, 5, 5), p.solid(het))
    p.path(_ep(91, 52, 5, 5), p.solid(p.part("atoms 2", p.nat("#6E8FC8"))))
    p.path(_ep(pent[2][0], pent[2][1], 4.2, 4.2), p.solid(het))
    _glint(p, 30, 39, 10, 10, ring, 200, 260, 1.4)




@glyph("drug", "molecules", "Drug", 22, 10, "drug", aliases=("pill", "capsule", "treatment", "medication"))
def _drug(p):
    """A capsule: the body and the cap in two tones. Drawn large: the seam and a rim of light on each half.
    pose: "colors": {"body", "cap"}."""
    body = p.part("body", p.color)
    cap = p.part("cap", S.tone(body, .2, chroma=.55))
    left, right = "M50,8 L26,8 C4,8 4,92 26,92 L50,92 Z", "M50,8 L74,8 C96,8 96,92 74,92 L50,92 Z"
    p.path(left, p.solid(body))
    p.path(right, p.solid(cap))
    if _rich(p) and p.st.fill != "none":
        p.stroke("M26,22 C20,24 17,32 17,40", S.tone(body, .12, chroma=.8), w=p.sx(3))
        p.stroke("M60,22 L80,22", S.tone(cap, .1, chroma=.8), w=p.sx(3))
        p.path("M46,8 L54,8 L54,92 L46,92 Z", p.solid(_tn(p, cap, -.06)))




@glyph("lipid", "molecules", "Lipid", 8, 18, "lipid", aliases=("phospholipid", "fatty acid"))
def _lipid(p):
    """A phospholipid: the head and two tails. Drawn large: the phosphate and the glycerol told apart, one tail
    kinked at a double bond. pose: "colors": {"head", "glycerol", "tails"}."""
    head = p.part("head", p.color)
    tail = p.part("tails", S.mix(_edge_of(p, head), head, .35))
    tc = p.st.ink if p.st.fill == "none" else tail
    if not _rich(p):
        p.circ(50, 18, 40, p.solid(head))
        p.stroke("M38,32 C34,50 42,66 36,94", tc)
        p.stroke("M62,32 C66,50 58,66 64,94", tc)
        return
    p.space(40, 90)
    w = max(_thin(p, .9), p.sx(2.2))
    p.stroke("M14,30 L14,52 L12,88", tc, w=w)
    p.stroke("M26,30 L26,50 L34,62 L34,88", tc, w=w)
    gly = p.part("glycerol", _tn(p, head, -.1))
    p.path(_pill(8, 24, 32, 34), p.solid(gly))
    p.path(_ep(20, 13, 12, 11), p.solid(head))
    _glint(p, 20, 13, 8.5, 7.5, head, 195, 255, 1.6)




@glyph("ion", "molecules", "Ion", 9, 9, "neutral", aliases=("calcium", "ca2+", "na+", "k+", "cation"))
def _ion(p):
    """An ion with its charge. Drawn large, the shell of water round it. pose: "text": the charge; "colors":
    {"body", "shell"}."""
    body = p.part("body", p.color)
    if p.rich:
        shell = p.part("shell", _tn(p, p.st.color("liquid"), -.04))
        p.circ(50, 50, 47, f'fill="none" stroke="{shell if p.st.fill != "none" else p.st.muted}" '
                           f'stroke-width="{f(_thin(p, .6))}" stroke-dasharray="1.5 2"')
        _dots(p, [(50 + 43 * math.cos(math.radians(a)), 50 + 43 * math.sin(math.radians(a)))
                  for a in range(0, 360, 45)], 4.2, shell)
        p.circ(50, 50, 32, p.solid(body))
        _glint(p, 50, 50, 25, 25, body, 195, 250, 2.4)
        p.text(50, 50, p.p.get("text", "+"), size=p.h * .42, color=S.text_on(body, p.st))
        return
    p.circ(50, 50, 46, p.solid(body))
    p.text(50, 50, p.p.get("text", "+"), size=p.h * .6, color=S.text_on(body, p.st))




@glyph("ribosome", "molecules", "Ribosome", 24, 22, "organelle", aliases=("translation",))
def _ribosome(p):
    """A ribosome: the large subunit over the small one, the mRNA threaded between them. Drawn large: the central
    protuberance, rims of light, codons on the mRNA and the new peptide leaving through the tunnel. pose:
    "colors": {"large subunit", "small subunit", "mrna", "peptide"}."""
    p.space(120, 110)
    rich = p.rich
    ink = p.st.fill == "none"
    large = p.part("large subunit", p.color)
    small = p.part("small subunit", _tn(p, large, -.08, chroma=1.15))
    mrna = p.part("mrna", p.st.color("rna"))
    lg = "M14,52 C10,30 28,14 46,18 C52,10 68,10 74,18 C92,14 110,28 106,52 C104,66 88,70 60,69 C32,70 16,66 14,52 Z"
    sm = "M22,84 C20,74 40,72 60,74 C80,72 100,74 98,84 C96,98 80,106 60,105 C40,106 24,98 22,84 Z"
    if rich:
        pep = p.part("peptide", p.st.color("protein"))
        pts = [(66, 16), (74, 9), (84, 7), (92, 12), (101, 8), (110, 11)]
        p.stroke("M" + " L".join(f"{x},{y}" for x, y in pts), p.st.ink if ink else _edge_of(p, pep), w=_thin(p, .7))
        for x, y in pts[1:]:
            p.circ(x, y, 3.6, p.solid(pep))
    p.path(lg, p.solid(large))
    p.path(sm, p.solid(small))
    mc = p.st.ink if ink else mrna
    p.stroke("M0,72 C20,70 30,74 60,72 C90,70 100,74 120,71", mc, w=max(_thin(p, 1), p.sx(3.4 if rich else 4.4)))
    if rich:
        _groove(p, "M46,18 C50,26 56,30 60,40 M74,18 C72,26 66,32 60,40", large)
        _glint(p, 60, 44, 40, 22, large, 195, 245, 2.6)
        _glint(p, 60, 89, 34, 14, small, 190, 240, 2.4)
        if not ink:
            p.stroke(" ".join(f"M{x},{y} L{x},{y + 5}" for x, y in ((6, 69), (14, 69), (104, 69), (112, 68))), mc,
                     w=_thin(p, .8))


@glyph("rnap", "molecules", "RNA polymerase", 30, 24, "enzyme", aliases=("rna polymerase", "pol ii", "polymerase",
                                                                         "rnapii", "dna polymerase"))
def _rnap(p):
    """RNA polymerase: a claw-shaped body, its clamp in a second tone and the channel where the DNA runs. Drawn
    large, rims of light; pose "dna": true also draws the DNA running through it and the RNA leaving it (so do
    their colours). pose: "style": "oval" (a plain oval), "transcript": true, "label": a name inside, "ub": 1-5,
    "broken": true; "colors": {"body", "clamp", "dna", "rna"}."""
    if _lab_rnap_posed(p):
        return
    p.space(150, 120)
    ink = p.st.fill == "none"
    body = p.part("body", p.color)
    clamp = p.part("clamp", S.tone(body, .08, chroma=.85))
    dna, rna = p.part("dna", None), p.part("rna", None)
    nucleic = p.rich and (dna or rna or _truthy(p.p.get("dna")))
    if nucleic:                                          # the duplex runs behind it, in through the cleft
        dc = p.st.ink if ink else dna or p.st.color("dna")
        w = max(_thin(p, .9), p.sx(2.4))
        p.stroke("M0,62 L40,62 M0,72 L40,72 M110,72 L150,72 M110,82 L150,82", dc, w=w)
    d = ("M18,62 C18,30 48,10 82,12 C116,14 138,36 134,66 C132,92 108,110 78,108 C64,108 56,98 62,88 "
         "C68,78 84,80 86,70 C88,58 74,52 62,56 C50,60 48,76 34,78 C24,78 18,72 18,62 Z")
    p.path(d, p.solid(body))
    cl = "M18,62 C18,30 48,10 82,12 C96,13 108,17 116,24 C100,24 84,30 76,40 C70,48 66,54 62,56 C50,60 48,76 34,78 " \
         "C24,78 18,72 18,62 Z"
    if not ink:
        _fl(p, cl, clamp)
    _groove(p, "M116,24 C100,24 84,30 76,40 C70,48 66,54 62,56", body)
    p.ell(104, 50, 13, 10, p.solid(_tn(p, body, -.14)))
    if p.rich:
        _glint(p, 74, 60, 54, 46, clamp, 200, 245, 3)
        _rim(p, d, body)
    if nucleic:
        rc = p.st.ink if ink else rna or p.st.color("rna")
        p.stroke("M66,86 C54,96 40,92 30,104 C24,112 14,114 4,112", rc, w=max(_thin(p, .9), p.sx(2.6)))




@glyph("proteasome", "molecules", "Proteasome", 18, 34, "enzyme", aliases=("26s proteasome", "degradation"))
def _proteasome(p):
    """The 26S proteasome: a barrel of four rings capped at each end. pose "caps", "bound", "debris" (see
    _a7_proteasome); "colors": {"cap", "core"}."""
    if p.p and _a7_proteasome(p):                   # pose: caps in a second colour, a bound complex, debris
        return
    p.space(90, 170)
    core = p.part("core", p.color)
    cap = p.part("cap", S.lighter(core, .25))
    p.path("M22,40 C14,26 22,6 45,6 C68,6 76,26 68,40 Z", p.solid(cap))
    p.path("M22,130 C14,144 22,164 45,164 C68,164 76,144 68,130 Z", p.solid(cap))
    for i, y in enumerate((40, 62, 85, 108)):
        p.path(f"M18,{y} L72,{y} C80,{y} 80,{y + 22} 72,{y + 22} L18,{y + 22} C10,{y + 22} 10,{y} 18,{y} Z",
               p.solid(S.tone(core, -.06 if i in (1, 2) else .04), kind="linear"))




@glyph("cohesin", "molecules", "Cohesin ring", 26, 30, "protein", aliases=("condensin", "smc complex", "ring"))
def _cohesin(p):
    """A cohesin (SMC) ring: the two coiled-coil arms meeting at the hinge above, the ATPase heads below closed by
    the kleisin. pose: "colors": {"ring", "hinge", "head", "kleisin"}."""
    p.space(130, 150)
    ring_c = p.part("ring", p.color)
    c = ring_c if p.st.fill != "none" else p.st.ink
    edge = _edge_of(p, ring_c) if p.st.fill != "none" else p.st.ink
    ring = "M52,122 C8,104 8,34 65,14 C122,34 122,104 78,122"
    p.stroke(ring, edge, w=p.sx(11) + 2 * max(p.st.stroke, .4))
    p.stroke(ring, c if p.st.fill != "none" else p.st.bg, w=p.sx(11))
    p.circ(65, 14, 9, p.solid(p.part("hinge", ring_c)))
    head = p.part("head", _tn(p, ring_c, -.08))
    p.ell(48, 128, 17, 13, p.solid(head))
    p.ell(82, 128, 17, 13, p.solid(head))
    p.path("M50,138 L80,138 L80,148 L50,148 Z", p.solid(p.part("kleisin", S.tone(ring_c, .16, chroma=.8))))


@glyph("actin", "molecules", "Actin filament", 54, 9, "protein", aliases=("f-actin", "microfilament", "cytoskeleton"))
def _actin(p):
    """A filament as two strands of beads. pose: {"style": "rod"} draws it as one solid rod with round ends (as a
    figure that only says "a filament is here" draws it; the same pose gives a key its swatch); "colors":
    {"strand 1", "strand 2"}."""
    p.space(270, 45)
    if str(p.p.get("style") or "").lower().strip() in _LIV_ROD_STYLES:
        return _rod(p, 5, 22.5, 265, 22.5, 24, p.solid() if p.st.fill == "none" else f'fill="{p.color}"', r=.5)
    front_c = p.part("strand 1", p.color)
    back_c = p.part("strand 2", S.tone(front_c, .1, chroma=.8))
    k = .62
    for i in range(18):
        x = 10 + i * 14.7
        dy = 7.5 * math.sin(i * k)
        back, front = (-1, 1) if math.cos(i * k) >= 0 else (1, -1)
        p.circ(x, 22.5 + back * dy, 8.6, p.solid(back_c))
        p.circ(x, 22.5 + front * dy, 8.6, p.solid(front_c))





@glyph("aster", "molecules", "Actin aster", 26, 26, "protein",
       aliases=("actin aster", "microtubule aster", "star of filaments", "nucleation centre", "spindle aster"))
def _aster(p):
    """Short filaments radiating from one point, some branching once: plain lines in the element's colour.
    Drawn large, the centrosome at the middle (two centrioles in a pale cloud) and a bead at each plus end.
    pose: {"curved": true} draws fewer, longer rays that bend, one or two forked, one ending in a bead;
    "colors": {"filaments", "centrosome"}."""
    p.space(100, 100)
    w = _thin(p, 2.2)
    col = p.part("filaments", p.color) if p.st.fill != "none" else p.st.ink
    if p.p.get("arms") and _a8_aster(p, col):       # pose "arms": so many long bent arms
        return
    if _truthy(p.p.get("curved")):
        return _liv_aster_curved(p, col)
    d, tips = "", []
    for i, ln in enumerate((40, 30, 44, 34, 42, 28, 40, 36, 44)):
        a = i * 2 * math.pi / 9 + .3
        ex, ey = 50 + ln * math.cos(a), 50 + ln * math.sin(a)
        d += f"M50,50 L{ex:.1f},{ey:.1f} "
        tips.append((ex, ey))
        if i % 2 == 0:
            bx, by = 50 + ln * .55 * math.cos(a), 50 + ln * .55 * math.sin(a)
            d += f"M{bx:.1f},{by:.1f} L{bx + 16 * math.cos(a + 1.1):.1f},{by + 16 * math.sin(a + 1.1):.1f} "
            tips.append((bx + 16 * math.cos(a + 1.1), by + 16 * math.sin(a + 1.1)))
    p.stroke(d, col, w=w)
    if not p.rich:
        p.dot(50, 50, 5, col)
        return
    cen = p.part("centrosome", _tn(p, p.color, -.1)) if p.st.fill != "none" else p.st.ink
    _dots(p, tips, 2, col)
    p.circ(50, 50, 12, p.solid(S.tone(cen, .3, chroma=.35)))
    p.path(_pill(42, 45, 53, 51), p.solid(cen))
    p.path(_pill(51, 46, 57, 57), p.solid(cen))




@glyph("actin_network", "molecules", "Branched actin network", 44, 30, "protein",
       aliases=("actin mesh", "branched network", "actin cortex", "filament network", "meshwork",
                "cytoskeletal network"))
def _actin_network(p):
    """A connected mesh of filaments, each branching off another at an angle (as Arp2/3 builds it); drawn large,
    the Arp2/3 complex at each branch point. pose: {"dense": true} draws a dense mesh of curved filaments that
    fills the oval of its box (set it over a cell); "colors": {"filaments", "branch points"}."""
    p.space(160, 110)
    col = p.part("filaments", p.color) if p.st.fill != "none" else p.st.ink
    if p.p and _a8_fill_network(p, col):            # pose "fill": long filaments out to the oval's outline
        return
    if _truthy(p.p.get("dense")) or str(p.p.get("style") or "").lower().strip() in ("dense", "mesh", "curved"):
        return _liv_mesh(p, col)
    nodes = ((10, 60), (34, 44), (58, 62), (84, 40), (108, 58), (134, 42), (150, 64), (46, 88), (74, 92), (98, 84),
             (126, 90), (26, 18), (62, 16), (96, 12), (124, 20))
    edges = ((0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (5, 6), (2, 7), (2, 8), (4, 9), (4, 10), (1, 11), (3, 12),
             (3, 13), (5, 14), (8, 9), (12, 13), (1, 7), (9, 10))
    d = " ".join(f"M{nodes[a][0]},{nodes[a][1]} L{nodes[b][0]},{nodes[b][1]}" for a, b in edges)
    p.stroke(d, col, w=_thin(p, 2.2))
    if p.rich:
        arp = p.part("branch points", S.tone(p.st.color("accent"), 0, chroma=.8)) if p.st.fill != "none" else p.st.ink
        for i in (1, 2, 3, 4, 5, 9):
            p.circ(*nodes[i], 4.2, p.solid(arp))



@glyph("microtubule", "molecules", "Microtubule", 56, 11, "protein", aliases=("tubulin", "spindle", "mt"))
def _microtubule(p):
    """A microtubule: protofilaments of alpha and beta tubulin in alternating tones. pose: "colors":
    {"alpha tubulin", "beta tubulin"}."""
    p.space(280, 55)
    al = p.part("alpha tubulin", p.tone(-.06))
    be = p.part("beta tubulin", p.tone(.2))
    for row, y in enumerate((11, 27.5, 44)):
        for i in range(18):
            x = 9 + i * 15.4 + (7.7 if row == 1 else 0)
            if x > 272:
                continue
            p.circ(x, y, 8.6, p.solid(be if i % 2 else al))




@glyph("motor_protein", "molecules", "Motor protein", 22, 34, "protein", aliases=("kinesin", "dynein", "myosin"))
def _motor(p):
    p.space(110, 170)
    c = _stroke_col(p)
    p.circ(55, 34, 30, p.solid(_c(p, "organelle")))
    p.stroke("M48,64 C62,84 42,100 56,120 M62,64 C48,84 68,100 54,120", c, w=max(.6, p.st.line * 1.3))
    p.stroke("M55,120 L34,146 M55,120 L78,146", c, w=max(.6, p.st.line * 1.3))
    p.ell(30, 152, 17, 12, p.solid())
    p.ell(82, 152, 17, 12, p.solid())


@glyph("fibril", "molecules", "Fibril", 52, 10, "protein", aliases=("amyloid", "aggregate", "plaque", "tangle"))
def _fibril(p):
    """An amyloid fibril: stacked strands in two alternating tones. pose: "colors": {"strand 1", "strand 2"}."""
    p.space(260, 50)
    a = p.part("strand 1", p.tone(-.04))
    b = p.part("strand 2", p.tone(.16))
    for i in range(15):
        x = 8 + i * 16.4
        p.path(f"M{x:.1f},40 L{x + 9:.1f},8 L{x + 19:.1f},8 L{x + 10:.1f},40 Z", p.solid(b if i % 2 else a))




@glyph("condensate", "molecules", "Condensate", 32, 28, "organelle", aliases=("phase separation", "droplet",
                                                                           "stress granule", "p-body", "llps"))
def _condensate(p):
    p.space(128, 112)
    edge = S.darker(p.color, .2) if p.st.fill != "none" else p.st.ink
    blob = p.d("M18,58 C14,30 40,8 70,10 C100,12 120,34 114,62 C108,90 84,104 58,102 C36,100 20,82 18,58 Z")
    alpha = 0 if p.st.fill == "none" else .38
    p.out.append(f'<path d="{blob}" fill="{p.color}" fill-opacity="{alpha}" stroke="{edge}" '
                 f'stroke-width="{f(max(p.st.stroke, .4))}" stroke-dasharray="1.2 1.4"/>')
    for i, (x, y) in enumerate(((44, 40), (70, 30), (90, 52), (74, 76), (46, 72), (62, 54), (96, 76), (34, 56))):
        p.circ(x, y, 6.5, p.solid(_c(p, ("protein", "tf", "kinase")[i % 3])))
    p.stroke("M30,84 C40,76 46,92 56,86 M80,92 C86,84 94,94 102,86", _c(p, "rna") if p.st.fill != "none" else p.st.ink,
             w=max(.5, p.st.line))


@glyph("lnp", "molecules", "Lipid nanoparticle", 28, 28, "lipid", aliases=("lipid nanoparticle", "liposome",
                                                                          "nanoparticle", "mrna vaccine"))
def _lnp(p):
    p.space(120, 120)
    line = _stroke_col(p)
    for i in range(16):
        a = i / 16 * 2 * math.pi
        p.stroke(f"M{60 + 50 * math.cos(a):.1f},{60 + 50 * math.sin(a):.1f} L{60 + 58 * math.cos(a + .25):.1f},"
                 f"{60 + 58 * math.sin(a + .25):.1f}", line, w=_thin(p, .6))
    p.circ(60, 60, 48, p.solid(S.lighter(p.color, .5)))
    for i in range(18):
        a = i / 18 * 2 * math.pi
        p.circ(60 + 42 * math.cos(a), 60 + 42 * math.sin(a), 5.6, p.solid())
    rna = _c(p, "rna") if p.st.fill != "none" else p.st.ink
    for d in ("M36,50 C44,40 52,60 60,50 C68,40 76,60 84,50", "M38,70 C46,60 54,80 62,70 C70,60 76,78 84,70"):
        p.stroke(d, rna, w=max(.6, p.st.line * 1.2))


@glyph("nucleotide", "molecules", "Nucleotide", 22, 16, "small_molecule", aliases=("nucleoside", "ntp", "atp", "gtp",
                                                                              "camp", "nad", "dntp"))
def _nucleotide(p):
    p.space(132, 96)
    line = S.darker(p.color, .32) if p.st.fill != "none" else p.st.ink
    ph = _c(p, "accent") if p.st.fill != "none" else p.color
    for x in (14, 36):
        p.circ(x, 62, 11, p.solid(ph))
    p.stroke("M47,62 L58,62 M82,52 L92,40", line, w=max(.5, p.st.line))
    p.path("M70,46 L84,58 L79,76 L61,76 L56,58 Z", p.solid(S.lighter(p.color, .35)))
    p.path("M100,8 L118,18 L118,38 L100,48 L84,38 L84,18 Z", p.solid())


@glyph("cas9", "molecules", "Cas9 with guide RNA", 26, 22, "enzyme", aliases=("crispr", "cas", "cas9 rnp", "cas12"))
def _cas9(p):
    """Cas9 with its guide: two lobes (recognition above, nuclease below) round a channel where the guide RNA meets
    the DNA. Drawn large: the target strand apart from the other (the R-loop) and rims of light. pose: "colors":
    {"rec lobe", "nuc lobe", "dna", "rna"}."""
    ink = p.st.fill == "none"
    nuc = p.part("nuc lobe", p.color)
    rec = p.part("rec lobe", S.tone(nuc, .12, chroma=.85))
    p.path("M10,58 C6,36 20,16 42,14 C56,13 62,22 60,34 C58,42 48,44 40,46 C30,48 26,52 26,60 Z", p.solid(rec))
    p.path("M26,60 C26,50 34,46 46,46 C62,46 70,36 70,24 C70,14 82,12 88,22 C98,38 96,64 82,80 C66,96 32,96 18,82 "
           "C12,76 10,68 10,58 Z", p.solid(nuc))
    dc = _c(p, "dna") if not ink else p.st.ink
    w = max(.6, p.st.line * 1.2)
    if p.rich:
        p.stroke("M2,66 C20,66 30,62 44,62 C58,62 66,66 98,66", dc, w=w)
        p.stroke("M2,60 C20,60 30,52 44,52 C58,52 66,60 98,60", dc, w=w)
        _glint(p, 36, 38, 20, 17, rec, 205, 250, 2)
        _glint(p, 82, 50, 9, 26, nuc, 255, 300, 2)
    else:
        p.stroke("M2,62 C20,62 30,54 44,54 C58,54 66,62 98,62", dc, w=w)
    p.stroke("M44,54 C40,40 52,30 62,34 C70,37 74,30 72,20", _c(p, "rna") if not ink else p.st.ink,
             w=max(.6, p.st.line * 1.4))




# ---- shared by the drawn-from-life elements: a smooth closed outline through points, a path fitted into a box
def _smooth(pts, closed=True, k=1 / 6):
    """The cubic segments of a smooth curve through the points: [(control, control, end), ...] from pts[0]."""
    n = len(pts)
    segs = []
    for i in range(n if closed else n - 1):
        p0 = pts[(i - 1) % n] if closed or i > 0 else pts[i]
        p1, p2 = pts[i], pts[(i + 1) % n]
        p3 = pts[(i + 2) % n] if closed or i + 2 < n else p2
        segs.append(((p1[0] + (p2[0] - p0[0]) * k, p1[1] + (p2[1] - p0[1]) * k),
                     (p2[0] - (p3[0] - p1[0]) * k, p2[1] - (p3[1] - p1[1]) * k), p2))
    return segs


def _segs_path(start, segs, close=True):
    return (f"M{start[0]:.1f},{start[1]:.1f} "
            + " ".join("C" + " ".join(f"{x:.1f},{y:.1f}" for x, y in sg) for sg in segs) + (" Z" if close else ""))


# a fixed run of uneven factors round 1: what makes a hand-drawn outline or a group of cells uneven, the same
# way every time
_UNEVEN = (1.0, .93, 1.06, .97, 1.08, .9, 1.03, .95, 1.07, .92, 1.02, .96, 1.05, .91, 1.0, 1.09, .94)


def _uneven(i, amp=1.0):
    return 1 + (_UNEVEN[i % len(_UNEVEN)] - 1) * amp


def _blob_path(cx, cy, r, k=0, n=7, amp=1.0, ry=None, turn=0.0):
    """A closed rounded shape about r in radius whose outline is a little uneven (k picks which unevenness);
    ry and turn make it a flattened one lying at an angle."""
    pts = []
    ca, sa = math.cos(turn), math.sin(turn)
    for i in range(n):
        a = i / n * 2 * math.pi + k * .9
        q = _uneven(i * 5 + k * 3, amp)
        u, v = r * q * math.cos(a), (ry if ry is not None else r) * q * math.sin(a)
        pts.append((cx + u * ca - v * sa, cy + u * sa + v * ca))
    return _segs_path(pts[0], _smooth(pts))


def _fit_pt(x, y, box, k=1.0):
    x0, y0, x1, y1 = box
    return ((x0 + x1) / 2 + (x - 50) / 100 * (x1 - x0) * k, (y0 + y1) / 2 + (y - 50) / 100 * (y1 - y0) * k)


def _fit(path, box, k=1.0):
    """A path drawn in a 100 x 100 box, set into the box (x0, y0, x1, y1), shrunk about its middle by k."""
    out = []
    for cmd, args in _CMD.findall(path):
        nums = [float(n) for n in _NUM.findall(args)]
        pts = [_fit_pt(nums[i], nums[i + 1], box, k) for i in range(0, len(nums) - 1, 2)]
        out.append(cmd.upper() + " ".join(f"{x:.1f},{y:.1f}" for x, y in pts))
    return " ".join(out)


def _truthy(v):
    return bool(v) and str(v).lower().strip() not in ("false", "no", "none", "0", "off")


def _count(v, default, lo=1, hi=12):
    """A pose count: true gives the default, a number is kept within lo..hi, anything else is none."""
    if isinstance(v, bool):
        return default if v else 0
    try:
        return max(lo, min(hi, int(float(v)))) if float(v) > 0 else 0
    except (TypeError, ValueError):
        return default if _truthy(v) else 0


def _pose_colors(p, key, defaults):
    """pose key: a list of colours (or "a, b"), filled up from the defaults."""
    v = p.p.get(key)
    if isinstance(v, str):
        v = [t.strip() for t in re.split(r"[,;]", v) if t.strip()]
    v = list(v) if isinstance(v, (list, tuple)) else []
    return [S.resolve_color(str(v[i]), p.st, "neutral") if i < len(v) and v[i] else d
            for i, d in enumerate(defaults)]


@glyph("scfv", "molecules", "Single-chain antibody fragment (scFv)", 16, 26, "antibody",
       aliases=("single-chain variable fragment", "sc fv", "antigen-binding domain", "binder domain",
                "car binding domain", "vh-vl", "nanobody pair"))
def _scfv(p):
    """Two rounded lobes side by side (the two variable domains) joined over the top by a short linker, on a
    stalk. Drawn large, each domain shows its fold and its antigen-binding loops at the top. pose: {"colors":
    [left, right] (or {"vh", "vl", "linker"}), "stalk": false}; {"pair": true} draws the two lobes apart, joined
    by a linker that loops high over them, the stalk running down from between them; {"fill": false} leaves the
    lobes as outlines in their colour."""
    p.space(100, 162)
    if _truthy(p.p.get("pair")) or not _truthy(p.p.get("fill", True)):
        return _liv_scfv_pair(p)
    vh = p.part("vh", p.color)
    vl = p.part("vl", S.tone(vh, .12, chroma=.8))
    line = p.part("linker", _edge_of(p, vh)) if p.st.fill != "none" else p.st.ink
    lw = max(.6, p.st.line * 1.2)
    ca, cb = _pose_colors(p, "colors", [vh, vl])
    p.stroke("M27,24 C27,2 73,2 73,24", line, w=lw)
    if _truthy(p.p.get("stalk", True)):
        p.stroke("M27,86 C27,104 50,100 50,116 M73,86 C73,104 50,100 50,116 M50,114 L50,160", line, w=lw)
    for x, col in ((8, ca), (56, cb)):
        d = _pill(x, 14, x + 36, 94)
        p.path(d, p.solid(col, "linear"))
        if p.rich and p.st.fill != "none":
            _fl(p, f"M{x + 7},26 C{x + 12},16 {x + 24},16 {x + 29},26 C{x + 22},22 {x + 14},22 {x + 7},26 Z",
                _tn(p, col, -.12))
            _groove(p, f"M{x + 6},52 C{x + 14},60 {x + 22},44 {x + 30},54", col)
            p.stroke(f"M{x + 7},40 L{x + 7},78", S.tone(col, .1, chroma=.8), w=p.sx(2.4))
            _rim(p, d, col)


@glyph("protein_lobed", "molecules", "Protein (lobed subunit)", 30, 25, "protein",
       aliases=("lobed protein", "shaped subunit", "multidomain protein", "protein with lobes", "effector complex",
                "nuclease", "subunit"))
def _protein_lobed(p):
    """A protein as two or three lobes that fit into one another. pose: {"lobes": 2|3, "colors": [...],
    "cleft": true (a notch in the large lobe, where a substrate sits), "cut": true (a break through the second
    lobe: cleaved)}; {"shape": "crescent"|"bean"|"wedge"|"blob"|"trefoil"} draws one subunit of that shape in
    the element's colour instead, so that the members of a complex each have a shape of their own;
    {"glow": colour} sets a soft halo behind it (active)."""
    p.space(120, 100)
    _liv_glow(p)
    shape = _LIV_SHAPE_NAMES.get(str(p.p.get("shape") or "").lower().strip())
    if shape:
        return _liv_protein_shape(p, shape)
    n = 3 if str(p.p.get("lobes", 2)).strip() in ("3", "three") else 2
    ca, cb, cc = _pose_colors(p, "colors", [p.color, _c(p, "enzyme"), _c(p, "kinase")])
    if n == 3:
        p.path("M20,30 C14,14 30,2 46,6 C60,9 68,22 60,34 C54,44 36,46 28,40 C24,37 22,34 20,30 Z", p.solid(cc))
    notch = "C24,92 13,82 10,70 L30,61 L10,52" if _truthy(p.p.get("cleft")) else "C18,90 8,72 10,52"
    p.path(f"M30,24 C46,14 60,20 60,34 C60,42 52,46 50,56 C48,68 62,72 76,68 C92,64 104,72 100,84 "
           f"C96,96 60,99 40,95 {notch} C11,40 18,30 30,24 Z", p.solid(ca))
    p.path("M58,36 C60,20 78,13 93,19 C108,25 113,44 105,57 C97,68 77,71 64,62 C56,56 56,44 58,36 Z", p.solid(cb))
    if _truthy(p.p.get("cut")):
        zig = "M{0},15 L{1},28 L{2},40 L{3},52 L{4},69"
        edge = S.darker(cb, .4) if p.st.fill != "none" else p.st.ink
        p.stroke(zig.format(74, 84, 76, 86, 78), p.st.bg, w=max(1.6, p.st.line * 3.4))
        for dx in (-2.6, 2.6):
            p.stroke(zig.format(*(v + dx for v in (74, 84, 76, 86, 78))), edge, w=_thin(p, .8))
    p.shine(34, 44, 9, 6)



# ================================================================== membrane proteins
# One geometry for everything that spans the membrane (the corpus's modular receptors, Cell Rep PMC12302909;
# channels as half-pills, Neuron PMC11602199): the bilayer the cell layout draws covers y = 35-65 of the glyph, so the
# transmembrane part spans that band, what is outside sits above 33 and what is inside below 67.
TM = (33, 67)


def _tm_helix(p, x, w=9):
    """The transmembrane helix (part "tm")."""
    col = p.part("tm", p.tone(-.05))
    p.rect(x - w / 2, TM[0] - 2, w, TM[1] - TM[0] + 4, 30, p.paint(col, "linear"))
    if p.rich and p.st.fill != "none":                  # drawn large: the helix's turns
        for y in range(TM[0] + 4, TM[1] - 1, 6):
            p.stroke(f"M{x - w * .36},{y} L{x + w * .36},{y + 3}", S.tone(col, -.1), w=_thin(p, .5))


def _ig(p, cx, cy, rx=17, ry=7.5, t=0.0, color=None):
    """An Ig-like domain: a bead with a fold line (the corpus draws them as rounded beads or crescents)."""
    p.ell(cx, cy, rx, ry, p.paint(S.lighter(color, t) if color and t > 0 else color or p.tone(t)))
    p.stroke(f"M{cx - rx * .5},{cy + ry * .15} C{cx - rx * .2},{cy - ry * .45} {cx + rx * .2},{cy + ry * .45} "
             f"{cx + rx * .5},{cy - ry * .15}", S.darker(p.color, .3) if p.st.fill != "none" else p.st.ink,
             w=max(.3, p.st.line * .5))


def _kinase_lobes(p, cx, y0, w=44, t=-.14, color=None):
    """A kinase domain under the membrane: a small N-lobe over a larger C-lobe."""
    col = color or p.tone(t)
    p.ell(cx, y0 + 7, w * .34, 7, p.paint(S.lighter(col, .12)))
    p.path(f"M{cx - w / 2},{y0 + 18} C{cx - w / 2},{y0 + 10} {cx + w / 2},{y0 + 10} {cx + w / 2},{y0 + 18} "
           f"L{cx + w / 2},{y0 + 22} C{cx + w / 2},{y0 + 34} {cx - w / 2},{y0 + 34} {cx - w / 2},{y0 + 22} Z", p.paint(col))


@glyph("receptor", "membrane", "Receptor", 18, 40, "receptor", membrane=True,
       aliases=("cell surface receptor", "rtk", "receptor tyrosine kinase", "tlr", "single pass receptor"))
def _receptor(p):
    """A single-pass receptor (a receptor tyrosine kinase): two Ig-like domains outside (part "extracellular"),
    one helix through the membrane (part "tm"), a kinase inside (part "kinase"); drawn large, the helix's turns
    and two phosphorylated tyrosines on its tail (part "phospho")."""
    ext = p.part("extracellular", p.color)
    _ig(p, 50, 7, 30, 6.5, .12, color=ext)
    _ig(p, 50, 20.5, 30, 6.5, 0, color=ext)
    p.rect(44, 26, 12, 9, 20, p.paint(S.lighter(ext, .05), "linear"))
    _tm_helix(p, 50, 12)
    _kinase_lobes(p, 50, 66, w=80, color=p.part("kinase", p.tone(-.14)))
    if p.rich:
        ph = p.part("phospho", p.st.color("highlight"))
        p.stroke("M50,94 C50,97 54,99 58,99", S.tone(p.part("kinase", p.tone(-.14)), -.1), w=_thin(p, 1.2))
        for x, y in ((30, 95), (70, 95)):
            p.circ(x, y, 4, p.solid(ph))


@glyph("receptor_dimer", "membrane", "Receptor dimer", 30, 40, "receptor", membrane=True,
       aliases=("dimeric receptor", "egfr", "rtk dimer", "active rtk"))
def _rdimer(p):
    for cx, t in ((27, .12), (73, 0)):
        _ig(p, cx, 7, 20, 6.5, t + .1)
        _ig(p, cx, 20.5, 20, 6.5, t)
        p.rect(cx - 4, 26, 8, 9, 20, p.paint(p.tone(t), "linear"))
        _tm_helix(p, cx, 8)
        _kinase_lobes(p, cx, 66, w=46, t=t - .14)
    p.shine(22, 5, 6, 2.5)


@glyph("cytokine_receptor", "membrane", "Cytokine receptor (with JAK)", 22, 40, "receptor", membrane=True,
       aliases=("type i cytokine receptor", "gp130", "il receptor", "interleukin receptor", "jak stat receptor"))
def _cytokine_receptor(p):
    """A type I cytokine receptor: fibronectin type III modules outside (part "extracellular"), one helix (part
    "tm"), a short tail inside (part "intracellular") with a JAK bound to it (part "kinase"; drawn large, its
    pseudokinase and kinase lobes)."""
    ext = p.part("extracellular", p.color)
    p.rect(26, 2, 40, 12, 30, p.paint(S.lighter(ext, .1), "linear"))
    p.rect(30, 16, 36, 12, 30, p.paint(ext, "linear"))
    p.rect(44, 28, 9, 6, 20, p.paint(S.lighter(ext, .05), "linear"))
    _tm_helix(p, 48.5, 9)
    p.rect(44, 67, 9, 8, 20, p.paint(p.part("intracellular", p.tone(-.05)), "linear"))
    jak = _c(p, "kinase") if p.st.fill != "none" else p.color
    if p.rich:
        p.path("M48,74 C36,72 26,76 26,84 C26,90 36,92 46,90 C54,88 60,80 56,76 C54,75 51,74 48,74 Z",
               p.paint(S.tone(jak, .08, chroma=.85)))
        p.path("M30,86 C18,86 14,94 20,98 C26,101 40,100 46,96 C50,93 46,87 40,86 C37,86 33,86 30,86 Z",
               p.paint(jak))
    else:
        p.path("M48,74 C30,72 18,80 20,88 C22,97 44,99 54,94 C64,90 66,78 58,75 C55,74 52,74 48,74 Z", p.paint(jak))


@glyph("car", "membrane", "Chimeric antigen receptor", 16, 40, "receptor", membrane=True,
       aliases=("chimeric antigen receptor", "car construct", "synthetic receptor", "engineered receptor"))
def _car(p):
    """A chimeric antigen receptor: an antibody fragment (part "antibody"), a hinge (part "hinge"), one helix
    (part "tm") and its co-stimulatory and signalling domains inside (parts "kinase", "enzyme", "accent")."""
    line = S.darker(p.color, .3) if p.st.fill != "none" else p.st.ink
    p.stroke("M50,6 L50,96", line, w=max(.6, p.st.line * 1.2))
    p.ell(34, 9, 15, 8, p.paint(_c(p, "antibody")))                     # the antibody fragment: two small domains
    p.ell(66, 9, 15, 8, p.paint(S.lighter(_c(p, "antibody"), .25)))
    p.rect(40, 19, 20, 11, 30, p.paint(p.part("hinge", p.tone(.25)), "linear"))          # hinge
    _tm_helix(p, 50, 14)
    for y, role in ((70, "kinase"), (80, "enzyme"), (90, "accent")):    # co-stimulatory and signalling domains
        p.rect(28, y, 44, 8.5, 30, p.paint(_c(p, role), "linear"))


@glyph("gpcr", "membrane", "GPCR (7TM)", 34, 36, "receptor", membrane=True,
       aliases=("g protein coupled receptor", "7tm", "seven transmembrane", "frizzled"))
def _gpcr(p):
    """pose: {"loop": "wide"|"close"|"left" (the long inner loop between helices 5 and 6, swung out to the right,
    folded close under the core, or swung out to the left), "loop_color", "probes": true (a labelled site at the
    core and one at the loop's tip: near each other only when the loop is close), "ghosts": true (the other
    poses drawn faint behind: an ensemble), "ligand": true or a colour (a ligand lodged in the pocket)};
    "probes": [colour, colour] gives the two halves of each probe disc; "ligand": {"color", "label", "side"}
    names the ligand beside the pocket on a short leader; "view": "bundle" draws the receptor from the side as a
    tilted bundle of seven overlapping cylinders, taller than its bilayer, and takes the same keys. In the
    bundle view, "heads": "pale" draws the receptor's own piece of bilayer (two lipids each side, pale heads
    with no outline, wavy tails, half as thick as the bundle is tall) over whatever bilayer lies behind, and
    "binder": {"color", "label"} lays a rod along the bundle's foot (part "binder"), its name at the lower
    right."""
    if str(p.p.get("view") or "").lower().strip() in _GPCR_BUNDLE_VIEWS:
        return _gpcr_bundle(p)
    xs = [9 + i * 13.66 for i in range(7)]
    loop_col = p.part("loops", S.darker(p.color, .25)) if p.st.fill != "none" else p.st.ink
    hel = p.part("helices", p.color)
    lw = max(.7, p.st.line * 1.25)
    pose = str(p.p.get("loop") or "").lower()
    pose = {"out": "wide", "extended": "wide", "open": "wide", "right": "wide", "in": "close", "compact": "close",
            "closed": "close", "folded": "close", "away": "left"}.get(pose, pose)
    a, b = xs[4], xs[5]
    poses = {"wide": (f"M{a},70 C{a - 4},98 92,122 116,108 C130,100 124,84 108,86 C94,88 82,86 {b},70", (117, 104)),
             "close": (f"M{a},70 C{a - 10},88 56,104 68,104 C80,104 86,90 {b},70", (68, 102)),
             "left": (f"M{b},70 C{b + 2},94 44,84 16,92 C-6,98 -18,112 -6,118 C8,124 46,108 {a},70", (-9, 113))}
    if pose in poses:
        acc = S.resolve_color(p.p["loop_color"], p.st, "accent") if p.p.get("loop_color") else _c(p, "accent")
        if p.p.get("ensemble"):              # a cloud of faint loops: the loop is an ensemble
            _m7_gpcr_ensemble(p, (a, 70), (b, 70), acc, lw)
        elif p.p.get("ghosts"):              # the poses it is not in, faint
            for other, (d, _) in poses.items():
                if other != pose:
                    p.stroke(d, S.mix(acc, p.st.bg, .72), w=lw * 1.5)
    for i in range(6):                       # loops: out above (between 1-2, 3-4, 5-6), in below
        x, x2 = xs[i], xs[i + 1]
        if i == 4 and pose in poses:
            continue
        if i % 2 == 0:
            y = 66
            p.stroke(f"M{x},{y} C{x},{y + 16} {x2},{y + 16} {x2},{y}", loop_col, w=lw)
        else:
            y = 34
            p.stroke(f"M{x},{y} C{x},{y - 16} {x2},{y - 16} {x2},{y}", loop_col, w=lw)
    p.stroke(f"M{xs[0]},30 C{xs[0]},18 {xs[0] + 6},10 {xs[0] + 2},2", loop_col, w=lw)       # N terminus outside
    p.stroke(f"M{xs[6]},70 C{xs[6]},84 {xs[6] - 8},90 {xs[6] - 16},96", loop_col, w=lw)    # C terminus inside
    if pose in poses:
        p.stroke(poses[pose][0], acc, w=lw * 2.1)
    for i, x in enumerate(xs):
        p.rect(x - 5.2, 27, 10.4, 46, 50, p.paint(S.lighter(hel, .12) if i % 2 else hel, "linear"))
    if p.p.get("ligand"):                    # lodged in the pocket, between the tops of the middle helices
        lc, name, side = _gpcr_ligand(p)
        p.rect(41, 19, 18, 13, 40, p.paint(lc))
        _gpcr_ligand_name(p, 50, 19, name, side)
    if pose in poses and p.p.get("probes"):   # a labelled site on the core and one at the loop's tip
        _gpcr_probes(p, (((a + b) / 2, 79), poses[pose][1]))


_GPCR_BUNDLE_VIEWS = ("bundle", "side", "tilted", "helices", "3d", "cylinders")
# the seven helices of the bundle view, each (x, y) of its outer end and of its inner end; the first three stand
# behind the others. The fifth and the sixth carry the long inner loop.
_GPCR_HELICES = ((40, 13, 25, 73), (59, 11, 47, 76), (80, 15, 71, 74),
                 (22, 19, 41, 79), (41, 15, 62, 78), (63, 17, 78, 77), (89, 22, 87, 70))


def _gpcr_ligand(p):
    """Pose "ligand": true, a colour, or {"color", "label", "side"} -> (colour, name, side of the name)."""
    lig = p.p.get("ligand")
    name = side = ""
    if isinstance(lig, dict):
        name = str(lig.get("label") or lig.get("name") or lig.get("text") or "").strip()
        side = str(lig.get("side") or "").lower().strip()
        lig = lig.get("color") or lig.get("colour") or True
    lc = S.resolve_color(lig, p.st, "ligand") if isinstance(lig, str) and lig.lower() not in ("true", "yes") \
        else _c(p, "ligand")
    return lc, name, side


def _gpcr_ligand_name(p, x, y, name, side=""):
    """The ligand's name on a short leader from the pocket at (x, y): over it, or out to one side above the
    helices' tops."""
    if not name:
        return
    sz = max(3.4, min(p.st.small_size, p.w * .2))
    ink = p.st.ink
    k = 100 / max(p.h, 1)                    # design units per point, down the glyph
    if side in ("left", "right"):
        sg = -1 if side == "left" else 1
        x1, y1 = x + sg * 20, y - 9
        p.stroke(f"M{x + sg * 3},{y - 1} L{x1},{y1}", ink, w=max(.3, p.st.line * .6))
        tx, ty, anchor = x1 + sg * 2, y1, "end" if side == "left" else "start"
    else:
        y1 = y - 7
        p.stroke(f"M{x},{y - 1} L{x},{y1}", ink, w=max(.3, p.st.line * .6))
        tx, ty, anchor = x, y1 - 1.5 - sz * .5 * k, "middle"
    p.out.append(f'<text x="{f(p.X(tx))}" y="{f(p.Y(ty) + sz * .35)}" font-family="{esc(p.st.font)}" '
                 f'font-size="{f(sz)}" text-anchor="{anchor}" fill="{ink}">{esc(name[:28])}</text>')


def _gpcr_probes(p, places):
    """A two-coloured disc at each place: pose "probes" true, or [colour, colour] for its two halves."""
    v = p.p.get("probes")
    if isinstance(v, str) and re.search(r"[,;/]", v):
        v = [t.strip() for t in re.split(r"[,;/]", v) if t.strip()]
    if isinstance(v, (list, tuple)) and len(v) >= 2:
        ca, cb = S.resolve_color(str(v[0]), p.st, "accent_2"), S.resolve_color(str(v[1]), p.st, "highlight")
    else:
        ca, cb = _c(p, "accent_2"), _c(p, "highlight")
    rk = 5.6 * min(p.w, p.h) / 100
    for cx, cy in places:
        X, Y = p.X(cx), p.Y(cy)
        p.out.append(f'<path d="M{f(X)},{f(Y - rk)} A{f(rk)},{f(rk)} 0 0 0 {f(X)},{f(Y + rk)} Z" '
                     f'fill="{ca}"/>'
                     f'<path d="M{f(X)},{f(Y - rk)} A{f(rk)},{f(rk)} 0 0 1 {f(X)},{f(Y + rk)} Z" '
                     f'fill="{cb}"/>'
                     f'<circle cx="{f(X)}" cy="{f(Y)}" r="{f(rk)}" fill="none" stroke="{p.st.ink}" '
                     f'stroke-width="{f(max(.4, p.st.line * .8))}"/>')


def _rod(p, x0, y0, x1, y1, w, paint, r=.4):
    """A cylinder seen from the side between two points, w wide, its ends rounded. Built in points, so it keeps
    its width at any tilt and in a box of any proportions."""
    k = min(p.w / p.uw, p.h / p.uh)
    ax, ay, bx, by = p.X(x0), p.Y(y0), p.X(x1), p.Y(y1)
    ln = math.hypot(bx - ax, by - ay) or 1
    ux, uy = (bx - ax) / ln, (by - ay) / ln
    hw = w * k / 2
    rr = min(hw * 2 * r, ln / 2)

    def at(t, s_):
        return f"{f(ax + ux * t - uy * s_)},{f(ay + uy * t + ux * s_)}"

    p.out.append(f'<path d="M{at(rr, -hw)} L{at(ln - rr, -hw)} Q{at(ln, -hw)} {at(ln, rr - hw)} L{at(ln, hw - rr)} '
                 f'Q{at(ln, hw)} {at(ln - rr, hw)} L{at(rr, hw)} Q{at(0, hw)} {at(0, hw - rr)} L{at(0, rr - hw)} '
                 f'Q{at(0, -hw)} {at(rr, -hw)} Z" {paint}/>')


def _gpcr_bundle(p):
    """The receptor from the side: seven tilted cylinders that overlap, about twice as tall as the bilayer."""
    hs = _GPCR_HELICES
    loop_col = S.darker(p.color, .25) if p.st.fill != "none" else p.st.ink
    lw = max(.7, p.st.line * 1.25)
    pose = str(p.p.get("loop") or "").lower()
    pose = {"out": "wide", "extended": "wide", "open": "wide", "right": "wide", "in": "close", "compact": "close",
            "closed": "close", "folded": "close", "away": "left"}.get(pose, pose)
    (a, ya), (b, yb) = hs[4][2:], hs[5][2:]
    poses = {"wide": (f"M{a},{ya} C{a - 4},100 92,124 116,110 C130,102 124,86 108,88 C96,90 84,90 {b},{yb}",
                      (117, 106)),
             "close": (f"M{a},{ya} C{a - 8},94 58,108 70,108 C82,108 86,96 {b},{yb}", (70, 106)),
             "left": (f"M{b},{yb} C{b + 2},100 46,90 16,96 C-6,101 -18,114 -6,120 C8,126 46,112 {a},{ya}",
                      (-9, 115))}
    _liv_gpcr_bilayer(p)
    if pose in poses:
        acc = S.resolve_color(p.p["loop_color"], p.st, "accent") if p.p.get("loop_color") else _c(p, "accent")
        if p.p.get("ensemble"):
            _m7_gpcr_ensemble(p, (a, ya), (b, yb), acc, lw)
        elif p.p.get("ghosts"):
            for other, (d, _) in poses.items():
                if other != pose:
                    p.stroke(d, S.mix(acc, p.st.bg, .72), w=lw * 1.5)
    # the short loops that join the helices' ends, and the two tails (pose "lid": the outer ones are drawn
    # afterwards, in front of the helices)
    lid = _truthy(p.p.get("lid"))
    outer = ("M22,20 C21,11 36,6 40,13", "M41,16 C43,7 56,4 59,11", "M63,18 C65,9 78,8 80,15",
             "M22,20 C14,16 10,10 14,2")
    for d in (() if lid else outer) + ("M25,72 C23,83 38,87 41,79", "M47,76 C50,87 68,86 71,74",
                                       "M78,76 C80,84 87,80 87,70", "M87,70 C92,80 99,80 104,74"):
        p.stroke(d, loop_col, w=lw)
    if pose in poses:
        p.stroke(poses[pose][0], acc, w=lw * 2.1)
    else:
        p.stroke(f"M{a},{ya} C{a},92 {b},92 {b},{yb}", loop_col, w=lw)
    for i in range(3):
        x0, y0, x1, y1 = hs[i]
        _rod(p, x0, y0, x1, y1, 11.5 * _m8_helix_width(p), p.solid(p.tone(-.1 if i % 2 else -.04), "linear"))
    if p.p.get("ligand"):                    # in the pocket: between the back row and the front row
        lc, name, side = _gpcr_ligand(p)
        p.rect(44, 13, 17, 13, 40, p.solid(lc))
    for i in range(3, 7):
        x0, y0, x1, y1 = hs[i]
        _rod(p, x0, y0, x1, y1, 11.5 * _m8_helix_width(p), p.solid(p.tone(.14 if i % 2 else .04), "linear"))
    if lid:
        _m7_gpcr_lid(p, loop_col, lw)
    if p.p.get("ligand"):
        _gpcr_ligand_name(p, 52.5, 13 if not lid else 5, name, side)
    _liv_gpcr_binder(p)
    if pose in poses and p.p.get("probes"):
        _gpcr_probes(p, (((a + b) / 2, 86), poses[pose][1]))


# ---- (round 7, model) the receptor's ensemble of loops and its lid; outlines for the parts of a drawn complex
_M7_VARY = (.92, .58, 1.0, .7, .84, .62, .96, .66, .78)


def _m7_num(v, lo, hi, default):
    try:
        return max(lo, min(hi, float(v))) if v is not None and not isinstance(v, bool) else default
    except (TypeError, ValueError):
        return default


def _m7_smooth(pts, closed=False):
    """A smooth curve through design points (Catmull-Rom as cubics), as a unit path."""
    n = len(pts)
    d = f"M{pts[0][0]:.2f},{pts[0][1]:.2f}"
    for i in range(n if closed else n - 1):
        p0 = pts[i - 1] if (closed or i > 0) else pts[0]
        p1, p2 = pts[i], pts[(i + 1) % n]
        p3 = pts[(i + 2) % n] if (closed or i + 2 < n) else pts[-1]
        d += (f" C{p1[0] + (p2[0] - p0[0]) / 6:.2f},{p1[1] + (p2[1] - p0[1]) / 6:.2f} "
              f"{p2[0] - (p3[0] - p1[0]) / 6:.2f},{p2[1] - (p3[1] - p1[1]) / 6:.2f} {p2[0]:.2f},{p2[1]:.2f}")
    return d + (" Z" if closed else "")


def _m7_gpcr_ensemble(p, A, B, acc, lw):
    """Pose "ensemble": true or a count (3-9): a cloud of faint loops hanging from the two helix ends A and B,
    fanned from the far left round to the right, no two alike: the many places a flexible loop takes, behind
    the one bold loop of the pose. "ensemble_colors": [c1, c2] colours them in turn (default: the loop's own
    colour and the style's highlight); "ensemble_faint": 0.7 is how far they fade into the ground (0.4-0.92)."""
    v = p.p.get("ensemble")
    n = int(_m7_num(v, 3, 9, 6)) if not isinstance(v, bool) and str(v).strip().lower() not in ("true", "yes") else 6
    cols = p.p.get("ensemble_colors") or p.p.get("ensemble_color")
    if isinstance(cols, str):
        cols = [t for t in re.split(r"[,;/ ]+", cols) if t]
    cols = [S.resolve_color(str(c), p.st, "accent") for c in (cols or [])][:4] or [acc, _c(p, "highlight")]
    faint = _m7_num(p.p.get("ensemble_faint", p.p.get("faint")), .4, .92, .7)
    if str(p.p.get("ensemble_style") or "").lower().strip() not in ("ovals", "oval", "loops", "regular"):
        return _m8_gpcr_strands(p, A, B, n, cols, faint, lw)
    mx, my = (A[0] + B[0]) / 2, (A[1] + B[1]) / 2
    x_lo, x_hi, y_hi = -64.0, 164.0, 125.0       # the room the cloud has, in the glyph's units
    for j in range(n):
        var = _M7_VARY[(j * 2 + n) % len(_M7_VARY)]
        rho = (.76, .64, .72, .8, .68, .74)[j % 6]           # how far under the foot the lobe's middle hangs
        ry = min(9.5 / (1 - rho), (y_hi - my) / (1 + rho)) * (.84 + .16 * var)
        t = (j + .5) / n
        X = -(mx - x_lo) / 2.55 * (1 - t) + (x_hi - mx) / 2.55 * t + (4 if j % 2 else -3)
        if abs(X) < 9:
            X = 9 if X >= 0 else -9
        rx = max(12.0, abs(X) / math.sqrt(1 - rho * rho))
        cx, cy = mx + X, my + rho * ry
        a0 = math.atan2((my - cy) / ry, (mx - cx) / rx)      # where on the oval the foot is
        turn = -1 if X < 0 else 1                             # away from the foot, round, and back
        pts = [A, (A[0] + (X < 0 and -2 or 1), A[1] + 4)]
        for i_, u in enumerate((.12, .25, .38, .5, .62, .75, .88)):
            wob = .9 + .2 * _M7_VARY[(j * 3 + i_ * 2) % len(_M7_VARY)]
            a_ = a0 + turn * u * 2 * math.pi
            pts.append((min(max(cx + rx * wob * math.cos(a_), x_lo), x_hi),
                        min(max(cy + ry * wob * math.sin(a_), my - 8.5), y_hi)))
        pts += [(B[0] + (X < 0 and -1 or 2), B[1] + 4), B]
        far = min(.94, faint + .2 * (abs(X) / 50 - .5) + (.03 if j % 2 else -.03))
        p.stroke(_m7_smooth(pts), S.mix(cols[j % len(cols)], p.st.bg, max(.35, far)), w=lw * 1.5)


def _m7_gpcr_lid(p, loop_col, lw):
    """Bundle view, pose "lid": true: the outer loops in front of the helices' tops, and over them a short helix
    lying across the pocket's mouth."""
    ink = p.st.ink if p.st.outline == "ink" else loop_col
    # (each loop leaves a helix's top, dips in front of the helices between and ends on another's top)
    for d in ("M22,21 C24,33 37,31 40,15", "M41,17 C45,28 55,26 59,13", "M63,19 C67,30 77,27 80,17",
              "M22,21 C13,17 9,10 14,3", "M59,12 C54,5 48,2 54,-2", "M74,5 C84,8 88,15 89,23"):
        if p.st.fill != "none":
            p.stroke(d, p.st.bg, w=lw * 2.6)
        p.stroke(d, ink, w=lw * .9)
    _rod(p, 53, -1, 75, 5, 9 * _m8_helix_width(p), p.solid(p.tone(.1), "linear"), r=.3)


# One subunit of a drawn complex, each outline its own: (path in a 100 x 100 box, where its highlight lies)
_M7_PARTS = {
    "body": ("M38,5 C56,1 68,9 62,21 C54,34 50,46 57,57 C63,66 80,63 90,71 C101,81 93,96 74,97 "
             "C50,99 22,92 13,70 C5,48 14,11 38,5 Z", (28, 38, 6, 16)),
    "oval": ("M50,4 C73,4 87,25 86,51 C85,78 70,96 50,96 C30,96 15,78 14,51 C13,25 27,4 50,4 Z", (62, 28, 6, 13)),
    "saddle": ("M5,53 C3,35 19,24 35,32 C44,36 52,36 60,28 C72,16 94,22 96,42 C98,60 84,72 66,70 "
               "C52,68 44,72 30,75 C15,77 7,67 5,53 Z", (24, 44, 9, 5)),
    "cap": ("M11,67 C3,36 24,8 52,8 C78,8 98,36 89,67 C85,77 70,71 50,73 C30,71 15,77 11,67 Z", (36, 30, 10, 7)),
    "shield": ("M13,40 C13,20 34,10 56,14 C68,16 80,11 91,5 C90,22 93,40 88,58 C84,80 66,94 46,92 "
               "C24,90 13,66 13,40 Z", (36, 36, 9, 8)),
    "cloud": ("M5,58 C1,40 17,26 34,32 C44,18 70,16 80,32 C94,32 101,50 95,64 C89,80 66,84 50,78 "
              "C36,86 9,80 5,58 Z", (40, 42, 14, 6)),
    "tricorn": ("M50,5 C60,5 64,16 62,28 C61,36 68,42 77,44 C91,47 98,60 91,72 C84,82 70,80 62,72 "
                "C55,66 45,66 38,72 C30,80 16,82 9,72 C2,60 9,47 23,44 C32,42 39,36 38,28 C36,16 40,5 50,5 Z",
                (48, 22, 5, 9)),
}
_M7_PART_NAMES = {"body": "body", "kidney": "body", "boot": "body", "scaffold": "body", "oval": "oval",
                  "egg": "oval", "ellipse": "oval", "saddle": "saddle", "bridge": "saddle", "anvil": "saddle",
                  "cap": "cap", "dome": "cap", "head": "cap", "shield": "shield", "drop": "shield",
                  "teardrop": "shield", "cloud": "cloud", "lump": "cloud", "tricorn": "tricorn", "three": "tricorn",
                  "trefoil": "tricorn", "star": "tricorn"}


@glyph("protein_part", "molecules", "Protein (one shaped subunit of a complex)", 26, 26, "protein",
       aliases=("shaped subunit of a complex", "complex part", "subunit outline"))
def _m7_protein_part(p):
    """One subunit of a complex as a single outline with a thin dark edge and a soft highlight. pose: {"shape":
    "body" (a tall scaffold with a bay in its right side, where another part docks, and a foot), "oval",
    "saddle" (wide, two humps: it sits across the top of another), "cap" (a dome with a hollow base), "shield"
    (round with one pointed corner), "cloud" (a wide soft lump) or "tricorn" (three arms); "hook": true (a small
    dark hook in the bay of a body: the site that holds a substrate); "cut": true (a jagged break across it:
    cleaved)}. Parts of distinct outline are docked in a complex with "at" and "angle" (layout "cartoon")."""
    shape = _M7_PART_NAMES.get(str(p.p.get("shape") or "").lower().strip(), "oval")
    path, (hx, hy, hrx, hry) = _M7_PARTS[shape]
    p.path(path, p.solid(p.color))
    if _m8_shaded(p):
        _m8_part_shading(p, path)
    else:
        p.shine(hx, hy, hrx, hry)
    edge = S.darker(p.color, .5) if p.st.fill != "none" else p.st.ink
    if _truthy(p.p.get("hook")):
        # (on an oval it reaches out over its left edge, onto its host)
        hk = {"body": "M68,52 L50,38 C45,34 46,27 53,29",
              "oval": "M42,64 L13,45 C6,41 8,32 16,35"}.get(shape, "M62,62 L46,48 C41,44 42,37 49,39")
        p.stroke(hk, p.st.ink, w=max(.6, p.st.line * 1.1))
    if _truthy(p.p.get("cut")):
        y0, y1 = {"saddle": (33, 70), "cap": (9, 72), "cloud": (21, 79), "tricorn": (6, 68)}.get(shape, (6, 95))
        ys = [y0 + (y1 - y0) * i / 4 for i in range(5)]
        for dx, col, w in ((0, p.st.bg, max(1.6, p.st.line * 3.2)), (-3.2, edge, _thin(p, .8)),
                           (3.2, edge, _thin(p, .8))):
            p.stroke("M" + " L".join(f"{(46, 56, 44, 56, 46)[i] + dx:.1f},{ys[i]:.1f}" for i in range(5)), col, w=w)


# ---- (round 8, model) soft shading for the parts of a drawn complex; the receptor's ensemble as loose strands
def _m8_shift(path, dx, dy):
    """A unit path of absolute commands with "x,y" pairs, moved by (dx, dy)."""
    return re.sub(r"(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)",
                  lambda m: f"{float(m.group(1)) + dx:.2f},{float(m.group(2)) + dy:.2f}", path)


def _m8_shaded(p):
    """Whether a part is drawn with soft shading: pose "shaded": true / false, else as the style shades (a style
    with a highlight; none has one now, the cel fill shades instead). Never where shapes are outlines only."""
    v = p.p.get("shaded", p.p.get("shading"))
    if p.st.fill == "none" or p.doc.proposed:
        return False
    return bool(p.st.highlight and not p.doc.flat) if v is None else _truthy(v)


def _m8_part_shading(p, path, light=(6.5, 7.5), dark=(-8.5, -9.5)):
    """Soft shading inside a closed unit path, lit from the upper left: a pale band along the lit edge (the
    highlight) and a darker band along the far edge (the core shadow), both with soft inner edges and kept
    inside the outline. The outline's own stroke is drawn again over them."""
    doc = p.doc
    cid = doc.uid("m8sh")
    doc.defs[cid] = f'<clipPath id="{cid}"><path d="{p.d(path)}"/></clipPath>'
    dev = max(.3, round(min(p.w, p.h) * .035, 1))
    fid = f"m8-soft-{str(dev).replace('.', '_')}"
    if fid not in doc.defs:
        doc.defs[fid] = (f'<filter id="{fid}" x="-30%" y="-30%" width="160%" height="160%">'
                         f'<feGaussianBlur stdDeviation="{f(dev)}"/></filter>')
    bands = ""
    for (dx, dy), col, a in ((dark, S.darker(p.color, .3), .62), (light, "#FFFFFF", .5)):
        both = p.d(path) + " " + p.d(_m8_shift(path, dx, dy))
        bands += (f'<path class="sc-part-shade" d="{both}" fill="{col}" fill-opacity="{f(a)}" fill-rule="evenodd" '
                  f'filter="url(#{fid})"/>')
    p.out.append(f'<g clip-path="url(#{cid})">{bands}</g>')
    edge = re.sub(r'fill="[^"]*"( fill-opacity="[^"]*")?', 'fill="none"', p.solid(p.color))
    if "stroke=" in edge:
        p.out.append(f'<path d="{p.d(path)}" {edge}/>')


def _m8_helix_width(p):
    """Bundle view, pose "helix_width": 1.4 (or "fat"): the cylinders that much fatter (0.7-1.9)."""
    v = p.p.get("helix_width", p.p.get("helices"))
    if isinstance(v, str) and v.lower().strip() in ("fat", "wide", "thick", "bold"):
        return 1.4
    return _m7_num(v, .7, 1.9, 1.0)


def _m8_gpcr_strands(p, A, B, n, cols, faint, lw):
    """The ensemble of a flexible loop as n loose strands hanging from the helix ends A and B: each leaves one
    end, wanders out its own way (far to the left, down, far to the right), turns and wanders back to the other
    end; no two of a length or a course, the same at every drawing (the wobble is seeded by the strand's
    number). Colours in turn from cols, each faded into the ground by faint."""
    import random
    mx, my = (A[0] + B[0]) / 2, (A[1] + B[1]) / 2
    x_lo, x_hi, y_lo, y_hi = -64.0, 164.0, my - 7.0, 125.0
    room = p.p.get("ensemble_room")                # (left, right) in widths of the glyph, from the layout
    if isinstance(room, (list, tuple)) and len(room) == 2:
        x_lo, x_hi = 50 - 100 * _m7_num(room[0], .5, 1.2, 1.14) + 2, 50 + 100 * _m7_num(room[1], .5, 1.2, 1.14) - 2
    order = sorted(range(n), key=lambda j: (j * 5 + 2) % n)          # (near and far strands mixed along the fan)
    for rank_, j in enumerate(order):
        rnd = random.Random(7919 * (j + 1) + 31 * n)
        t = (rank_ + .5) / n
        ang = math.radians(172 - 164 * t + rnd.uniform(-6, 6))       # from the far left, down, to the far right
        ux, uy = math.cos(ang), math.sin(ang)
        far = (.56, 1.0, .7, .88, .62, .95, .78, .66, .9)[j % 9] * rnd.uniform(.94, 1.05)
        reach = far * (34 + 62 * abs(ux))                            # (longer out to the sides than down)
        half = min(reach * rnd.uniform(.3, .46), 21.0)                # how wide the strand opens at its far end
        px, py = -uy, ux
        sg = 1 if (A[0] - mx) * px + (A[1] - my) * py >= 0 else -1    # the leg that leaves A, on A's side
        pts = []
        legs = ((.28, .55), (.56, .9), (.84, 1.0))
        for u, wd in legs:                                            # out along one side, wobbling
            o = sg * half * wd + rnd.uniform(-.26, .26) * half
            pts.append((ux * reach * u + px * o, uy * reach * u + py * o + 5 * (1 - u)))
        pts.append((ux * reach * (1.03 + rnd.uniform(0, .07)) + px * rnd.uniform(-.25, .25) * half,
                    uy * reach * (1.03 + rnd.uniform(0, .07)) + py * rnd.uniform(-.25, .25) * half))
        for u, wd in reversed(legs):                                  # and back along the other
            o = -sg * half * wd * rnd.uniform(.7, 1.15) + rnd.uniform(-.26, .26) * half
            pts.append((ux * reach * u + px * o, uy * reach * u + py * o + 5 * (1 - u)))
        # the whole strand drawn in, about the foot, when it would leave its room (so it keeps its course)
        fit = min([1.0] + [(x_hi - mx) / x for x, _ in pts if x > x_hi - mx]
                  + [(x_lo - mx) / x for x, _ in pts if x < x_lo - mx]
                  + [(y_hi - my) / y for _, y in pts if y > y_hi - my])
        pts = [A] + [(mx + x * fit, max(y_lo, my + y * fit)) for x, y in pts] + [B]
        fade = min(.94, faint + .14 * (far - .78) + (.03 if rank_ % 2 else -.03))
        p.stroke(_m7_smooth(pts), S.mix(cols[rank_ % len(cols)], p.st.bg, max(.35, fade)), w=lw * 1.5)


def _m9_gpcr_crown(pose):
    """What a receptor drawn as a bundle carries over its helices, for a name to keep clear of: (the x a name set
    to the left must end before, [rects (x0, y0, x1, y1) in the glyph's 100 x 100 box])."""
    busy = [(20, 11, 92, 32)]                # the helices' tops and the loops in front of them
    lid = bool(pose.get("lid")) and str(pose.get("lid")).lower() not in ("false", "no", "0", "none")
    if lid:
        top = -1 - 4.5 * _m7_num(pose.get("helix_width") if pose.get("helix_width") != "fat" else 1.4, .7, 1.9, 1.0)
        busy += [(47, top - 2, 81, 13), (8, 2, 23, 21)]      # the helix lying across, the tail at the far left
    return (47 if lid else 50), busy


@glyph("g_protein", "membrane", "G protein (heterotrimer)", 26, 18, "kinase",
       aliases=("heterotrimeric g protein", "gαβγ", "gnaq", "gαs", "gαi", "galpha"))
def _gprotein(p):
    """A heterotrimeric G protein: the α subunit (part "alpha"), β (part "beta") and γ (part "gamma"); drawn
    large, the GDP in α's pocket (part "nucleotide"), the blades of β's propeller and the lipid anchors of α and
    γ reaching up to the membrane (part "anchor")."""
    line = p.st.fill == "none"
    al = p.part("alpha", p.color)
    be = p.part("beta", _c(p, "accent_2") if not line else p.color)
    ga = p.part("gamma", S.lighter(_c(p, "accent_2"), .2) if not line else p.color)
    if p.rich and not line:
        anc = p.part("anchor", S.tone(p.st.color("membrane"), -.1))
        for d in ("M24,16 C22,10 26,6 24,1", "M90,9 C88,6 92,4 90,1"):
            p.stroke(d, anc, w=_thin(p, 1.3))
    p.path("M6,52 C4,24 28,10 46,16 C60,20 60,40 52,52 C46,62 50,80 38,88 C22,96 8,80 6,52 Z", p.paint(al))
    p.ell(70, 46, 20, 26, p.paint(be))
    if p.rich and not line:
        for i in range(7):
            a = i / 7 * 2 * math.pi + .2
            p.stroke(f"M{70 + 6 * math.cos(a):.1f},{46 + 8 * math.sin(a):.1f} L{70 + 17 * math.cos(a):.1f},"
                     f"{46 + 23 * math.sin(a):.1f}", S.tone(be, -.08), w=_thin(p, .5))
        p.ell(70, 46, 6, 8, p.fill_only(S.tone(be, .06)))
    p.ell(88, 20, 10, 12, p.paint(ga))
    if p.rich and not line:
        p.circ(34, 70, 6, p.solid(p.part("nucleotide", p.st.color("highlight"))))
    for x, y, t, c in ((28, 46 if p.rich else 50, "α", al), (70, 48, "β", be), (88, 21, "γ", ga)):
        p.text(x, y, t, size=min(p.w, p.h) * (.3 if t != "γ" else .2), weight="normal",
               color=S.text_on(c, p.st) if not line else p.st.ink)


@glyph("channel", "membrane", "Ion channel", 22, 34, "receptor", membrane=True,
       aliases=("ion channel", "pore", "transient receptor potential", "trp", "nav", "kv", "piezo"))
def _channel(p):
    """An ion channel: the back subunit (part "back") and two front subunits (part "subunits") whose inner edges
    narrow to the selectivity filter; drawn large, each subunit's helices and ions passing the pore (part
    "ions")."""
    sub = p.part("subunits", p.color)
    p.rect(30, 14, 40, 72, 20, p.paint(p.part("back", S.lighter(sub, .3)), "linear"))
    if p.rich:
        ion = p.part("ions", p.st.color("highlight"))
        for y in (8, 50, 92):
            p.circ(50, y, 4.4, p.solid(ion))
    p.path("M6,22 C6,10 40,8 44,18 L44,40 C40,46 40,54 44,60 L44,82 C40,92 6,90 6,78 Z", p.paint(sub))
    p.path("M94,22 C94,10 60,8 56,18 L56,40 C60,46 60,54 56,60 L56,82 C60,92 94,90 94,78 Z",
           p.paint(S.darker(sub, .1)))
    if p.rich and p.st.fill != "none":
        for x in (17, 31, 69, 83):
            p.stroke(f"M{x},{22 if x in (17, 83) else 24} L{x},{78 if x in (17, 83) else 76}",
                     S.tone(sub, -.12), w=_thin(p, .6))


@glyph("transporter", "membrane", "Transporter", 22, 34, "receptor", membrane=True,
       aliases=("pump", "carrier", "abc transporter", "solute carrier", "slc", "symporter", "antiporter"))
def _transporter(p):
    """A transporter: two halves (part "domains") round a cavity open to the outside (the rocker-switch
    picture), its substrate inside (part "small_molecule"); drawn large, each half's helices and an ion bound
    with the substrate (part "ions")."""
    dom = p.part("domains", p.color)
    p.path("M14,12 L40,12 L49,86 L14,86 C8,86 6,82 6,76 L6,22 C6,16 8,12 14,12 Z", p.paint(dom))
    p.path("M86,12 L60,12 L51,86 L86,86 C92,86 94,82 94,76 L94,22 C94,16 92,12 86,12 Z", p.paint(S.darker(dom, .1)))
    if p.rich and p.st.fill != "none":
        for d in ("M16,18 L16,80", "M28,18 L30,80", "M84,18 L84,80", "M72,18 L70,80"):
            p.stroke(d, S.tone(dom, -.12), w=_thin(p, .6))
        p.circ(50, 44, 3.6, p.solid(p.part("ions", p.st.color("highlight"))))
    p.circ(50, 30, 7, p.paint(_c(p, "small_molecule") if p.st.fill != "none" else p.st.bg))


@glyph("flagellum", "membrane", "Flagellum", 14, 44, "receptor", membrane=True,
       aliases=("flagella", "flagellar motor", "cilium", "pilus"))
def _flagellum(p):
    # a basal body seated in the wall (the bottom of the box), a short hook, and a long wavy filament out of the cell
    _long_rich(p)
    if p.p and _a8_flagellum(p):                    # pose {"body": "white"}: a white egg-shaped body, a double line
        return
    line = p.st.fill == "none"
    col = p.part("filament", S.darker(p.color, .2)) if not line else p.st.ink
    p.stroke("M50,84 C22,74 20,62 48,54 C78,46 80,34 52,26 C28,19 26,10 46,2", col,
             w=max(1.1, p.st.line * 2.2, min(p.w, p.h) * .07))
    if p.rich:                      # drawn large: the hook, the rod and the rings of the motor in the envelope
        hook = p.part("hook", S.tone(p.color, -.06))
        _cell_tube(p, "M50,86 C50,82 48,80 50,77", 5, hook)
        motor = p.part("motor", p.color)
        for y, rx, ry in ((88, 16, 2.6), (91.5, 22, 2.4), (95, 30, 2.6), (98, 40, 2)):
            p.ell(50, y, rx, ry, p.solid(motor if y != 95 else S.tone(motor, -.08)))
    else:
        p.stroke("M50,92 L50,84", col, w=max(1.4, p.st.line * 2.8))
        p.ell(50, 93, 44, 7, p.paint(p.part("motor", p.color)))


@glyph("membrane", "membrane", "Lipid bilayer", 60, 16, "membrane", aliases=("bilayer", "plasma membrane"))
def _membrane(p):
    """A lipid bilayer: two rows of heads (part "heads") with their tails meeting in the middle (part
    "tails")."""
    n = max(4, int(p.w / 5))
    step = 100 / n
    r = min(p.w / n * .42, p.h * .16)                       # head radius in pt
    k = min(p.w, p.h) / 100
    heads = p.part("heads", p.color)
    tails = p.part("tails", S.darker(p.color, .3))
    for i in range(n):
        x = step * (i + .5)
        dx = 1.2 * 100 / p.w
        p.stroke(f"M{x - dx},26 L{x - dx},46 M{x + dx},26 L{x + dx},46 M{x - dx},54 L{x - dx},74 "
                 f"M{x + dx},54 L{x + dx},74", tails, w=.35)
        p.circ(x, 16, r / k, p.paint(heads))
        p.circ(x, 84, r / k, p.paint(heads))


def _ys_round(p, cx, cy, r, n, color, turn=-90.0, k=1.0):
    """n small Y-shaped receptors standing on a circle of radius r, evenly round it."""
    w = max(.5, p.st.line * 1.1)
    for i in range(n):
        a = math.radians(turn + i * 360 / n)
        dx, dy = math.cos(a), math.sin(a)
        x, y = cx + r * dx, cy + r * dy
        mx, my = x + dx * 6.5 * k, y + dy * 6.5 * k
        p.stroke(f"M{x:.1f},{y:.1f} L{mx:.1f},{my:.1f} M{mx:.1f},{my:.1f} "
                 f"L{mx + (dx * 5 - dy * 4.4) * k:.1f},{my + (dy * 5 + dx * 4.4) * k:.1f} M{mx:.1f},{my:.1f} "
                 f"L{mx + (dx * 5 + dy * 4.4) * k:.1f},{my + (dy * 5 - dx * 4.4) * k:.1f}", color, w=w)


def _receptor_color(p):
    v = p.p.get("receptor_color")
    if isinstance(v, str) and v:
        return S.resolve_color(v, p.st, "receptor")
    return S.darker(_c(p, "receptor"), .15) if p.st.fill != "none" else p.st.ink


@glyph("receptor_y", "membrane", "Surface receptor (small Y)", 9, 11, "receptor",
       aliases=("y receptor", "bcr", "b cell receptor", "tcr", "t cell receptor", "surface immunoglobulin",
                "small receptor", "surface marker"))
def _receptor_y(p):
    """A tiny Y standing on the surface: one stem, two arms. Small enough to be set several times round a cell
    (cells take pose "receptors": n to do that themselves). pose: {"tips": true (a small knob on each arm)}."""
    p.space(90, 110)
    col = S.darker(p.color, .15) if p.st.fill != "none" else p.st.ink
    w = max(.7, p.st.line * 1.5)
    p.stroke("M45,106 L45,56 M45,56 L16,12 M45,56 L74,12", col, w=w)
    if _truthy(p.p.get("tips")):
        for x in (16, 74):
            p.circ(x, 12, 9, p.solid(p.tone(.2)))



# ================================================================== nucleic acids
@glyph("dna", "nucleic", "DNA", 44, 16, "dna", aliases=("double helix", "genome", "chromatin dna", "dsdna"))
def _dna(p):
    """Two strands, two turns: the back strand paler, base pairs between them, the front strand drawn over its
    crossings. Drawn large the base pairs are coloured bars, each half its own base. pose: "upright": true
    (standing), "style": "ribbon" (a wide wavy ribbon ladder), "turns": 1-8; "colors": {"strand 1", "strand 2",
    "bases", "bases 2"}."""
    if _lab_dna_posed(p):
        return
    turns, amp = _lab_num(p, "turns", 2.0, 1, 8), 34
    ink = p.st.fill == "none"
    rich = _rich(p)
    s1 = p.part("strand 1", p.color)
    s2 = p.part("strand 2", S.darker(p.color, .3))
    ca = p.st.ink if ink else s1
    cb = p.st.ink if ink else s2
    wv = max(.8, p.st.line * 2.1)
    if rich:
        b1 = p.part("bases", S.tone(p.st.color("accent"), .06, chroma=.8))
        b2 = p.part("bases 2", S.tone(p.st.color("accent_2"), .06, chroma=.8))
        rw = max(_thin(p, 1), p.sy(4.5))
    else:
        b1, b2 = S.lighter(ca, .35), S.lighter(cb, .35)
        rw = max(.5, p.st.line * .9)

    def y(i, s_):
        return 50 + s_ * amp * math.sin(i / 100 * 2 * math.pi * turns)
    for n_, i in enumerate(range(5, 100, 6)):
        if abs(math.sin(i / 100 * 2 * math.pi * turns)) < .25:
            continue
        up, down = (b1, b2) if n_ % 3 else (b2, b1)
        p.stroke(f"M{i},{y(i, 1)} L{i},{50}", p.st.muted if ink else up, w=rw)
        p.stroke(f"M{i},{50} L{i},{y(i, -1)}", p.st.muted if ink else down, w=rw)

    def seg(i0, i1, s_):
        return "M" + " L".join(f"{i},{y(i, s_)}" for i in [i0 + (i1 - i0) * k / 12 for k in range(13)])
    half = 100 / turns / 2
    n = int(round(100 / half))
    for j in range(n):                       # back halves first
        i0, i1 = j * half, (j + 1) * half
        back = 1 if j % 2 else -1
        p.stroke(seg(i0, i1, back), S.lighter(ca if back == 1 else cb, .3) if not ink else p.st.muted, w=wv * .85)
    for j in range(n):
        i0, i1 = j * half, (j + 1) * half
        front = -1 if j % 2 else 1
        p.stroke(seg(i0, i1, front), ca if front == 1 else cb, w=wv * (1.25 if rich else 1))




@glyph("gene", "nucleic", "Gene on DNA", 44, 18, "dna",
       aliases=("gene locus", "target gene", "promoter and gene", "transcription unit", "genomic locus"))
def _gene_dna(p):
    """A gene on DNA: the DNA as a line, the gene as a box and a bent arrow at its start (how the corpus puts a
    gene in a model, Cell Rep PMC12003058). Drawn large the box is the gene's structure in the same place:
    untranslated ends, exons as blocks and introns as the thin line bent between them. pose: "colors": {"exons",
    "introns", "promoter", "utr"}."""
    ink = p.st.ink
    p.stroke("M0,64 L100,64", ink, w=max(.6, p.st.line * 1.1))
    col = p.part("exons", p.color)
    pro = p.part("promoter", ink)
    if _rich(p):
        intr = p.part("introns", ink if p.st.fill == "none" else _edge_of(p, col))
        utr = p.part("utr", S.tone(col, .14, chroma=.6))
        p.stroke("M50,64 L54.5,50 L59,64 M70,64 L73.5,52 L77,64", intr, w=max(.5, p.st.line))
        p.rect(31, 56, 5, 16, 0, p.solid(utr, "linear"))
        p.rect(86, 56, 5, 16, 0, p.solid(utr, "linear"))
        for x0, x1 in ((36, 50), (59, 70), (77, 86)):
            p.rect(x0, 46, x1 - x0, 36, 0, p.solid(col, "linear"))
            if p.st.fill != "none":
                p.stroke(f"M{x0 + 1.5},50 L{x1 - 1.5},50", S.tone(col, .1, chroma=.8), w=p.sy(2.2))
    else:
        p.rect(34, 44, 52, 40, 10, p.paint(col, "linear"))
    p.stroke("M24,64 L24,18 L44,18", pro, w=max(.6, p.st.line * 1.2))
    p.path("M42,9 L52,18 L42,27 Z", f'fill="{pro}"')




@glyph("gene_states", "nucleic", "Genes switched on or off", 56, 20, "dna",
       aliases=("gene on off", "on off genes", "gene switch", "gene state", "transcription on off",
                "genes on and off", "promoter state"))
def _gene_states(p):
    """One DNA line with a gene or more on it, each switched on (a green glow round its promoter, "ON") or off
    (a red glow, "OFF" in grey italics). pose: "genes": ["on", "off"] (one entry a gene, in order; the first
    gene is drawn short and the later ones long, as a short and a long gene are told apart), "strong": the
    number of a gene whose glow is larger, "lesion": true (a small burst on the last gene's body), "on" and
    "off": the two colours."""
    p.space(300, 100)
    ink = p.st.ink
    raw = p.p.get("genes") or p.p.get("states") or ["on", "off"]
    if isinstance(raw, str):
        raw = [x for x in re.split(r"[\s,;/]+", raw) if x]
    states = [str(x).strip().lower() in ("on", "1", "true", "yes", "active", "up") or x is True
              for x in list(raw)[:4]] or [True, False]
    n = len(states)
    line = p.st.fill == "none"
    on_c, off_c = _pc(p, "on", "activate"), _pc(p, "off", "inhibit")
    if not isinstance(p.p.get("on"), str):
        on_c = p.part("on", _soft(p, "#3FAE49"))
    if not isinstance(p.p.get("off"), str):
        off_c = p.part("off", _soft(p, "#D2315C"))
    body = p.part("gene", "#6E6E6E") if not line else p.st.bg
    w = _thin(p, 1.3)
    widths = [34 if i == 0 and n > 1 else 70 for i in range(n)]          # body lengths: short, then long
    gap = 46
    total = sum(widths) + gap * n
    x = (300 - total) / 2 + gap * .7
    y = 66
    p.stroke(f"M{x - gap * .7},{y} L{x - gap * .7 + total + 6},{y}", "#8A8A8A" if not line else ink, w=w)
    try:
        strong = int(p.p.get("strong") or 0)
    except (TypeError, ValueError):
        strong = 0
    tsz = max(3.6, min(p.sx(22), p.st.small_size * .95))
    for i, (on, bw) in enumerate(zip(states, widths)):
        col = on_c if on else off_c
        if not line:                     # the glow: two flat discs, the outer one fainter
            r = 26 * (1.45 if strong == i + 1 else 1)
            for rr, a in ((r, .22), (r * .68, .38)):
                p.out.append(f'<ellipse cx="{f(p.X(x + 4))}" cy="{f(p.Y(y - 8))}" rx="{f(p.sx(rr))}" '
                             f'ry="{f(p.sx(rr))}" fill="{col}" fill-opacity="{a}"/>')
        box = f'fill="{body}" stroke="none"' if not line else p.doc.line_paint(ink, w * .7).replace(
            'fill="none"', f'fill="{body}"')
        p.out.append(f'<rect x="{f(p.X(x))}" y="{f(p.Y(y - 7))}" width="{f(p.sx(bw))}" height="{f(p.sy(14))}" '
                     f'{box}/>')
        p.stroke(f"M{x + 2},{y - 7} L{x + 2},{y - 30} L{x + 17},{y - 30}", ink, w=w)
        p.path(f"M{x + 15},{y - 37} L{x + 25},{y - 30} L{x + 15},{y - 23} Z", f'fill="{ink}"')
        p.out.append(f'<text x="{f(p.X(x + 29))}" y="{f(p.Y(y - 30) + tsz * .35)}" font-family="{esc(p.st.font)}" '
                     f'font-size="{f(tsz * (1.25 if strong == i + 1 else 1))}" text-anchor="start" '
                     + (f'font-weight="bold" fill="{ink}">ON' if on else
                        f'font-style="italic" fill="{p.st.muted}">OFF') + '</text>')
        if p.p.get("lesion") and i == n - 1:          # damage on the last gene's body: a small burst
            cx, cy = x + bw * .82, y
            pts = []
            for k_ in range(16):
                a_ = math.pi * k_ / 8
                rr = 10 if k_ % 2 == 0 else 5.5
                pts.append(f"{cx + rr * math.cos(a_):.1f},{cy + rr * math.sin(a_):.1f}")
            p.path("M" + " L".join(pts) + " Z", f'fill="{p.st.bg if line else _soft(p, "#B45FD6")}" '
                                                 f'stroke="{ink if line else _soft(p, "#8A3FB0")}" '
                                                 f'stroke-width="{f(w * .5)}"')
        x += bw + gap


@glyph("rna", "nucleic", "RNA", 40, 10, "rna", aliases=("ssrna", "transcript", "lncrna", "mirna", "sirna"))
def _rna(p):
    """A single strand of RNA. Drawn large, its bases as short stubs off the backbone in four tones. pose:
    "colors": {"strand", "bases", "bases 2"}."""
    col = p.part("strand", p.color) if p.st.fill != "none" else p.st.ink

    def yy(i):
        return 50 + 34 * math.sin(i / 100 * 2 * math.pi * 2.2)
    if _rich(p):
        p.space(200, 50)
        ink = p.st.fill == "none"
        b1 = p.part("bases", S.tone(p.st.color("accent"), .06, chroma=.8))
        b2 = p.part("bases 2", S.tone(p.st.color("accent_2"), .06, chroma=.8))
        tones = (b1, b2, S.tone(b1, .14, chroma=.7), S.tone(b2, .14, chroma=.7))
        ds = ["", "", "", ""]
        for n_, k in enumerate(range(4, 200, 8)):
            t = k / 200 * 2 * math.pi * 2.2
            y0 = 25 + 14 * math.sin(t)
            dx, dy = -math.cos(t) * .45, 1
            nn = math.hypot(dx, dy)
            ds[(n_ * 7) % 4] += f"M{k},{y0:.1f} L{k + dx / nn * 9:.1f},{y0 + dy / nn * 9:.1f} "
        w = max(_thin(p, .9), p.sx(2.6))
        for d_, c_ in zip(ds, tones):
            p.stroke(d_, p.st.ink if ink else c_, w=w)
        pts = [f"{i},{25 + 14 * math.sin(i / 200 * 2 * math.pi * 2.2):.1f}" for i in range(0, 201, 3)]
        p.stroke("M" + " L".join(pts), col, w=max(p.st.line * 1.8, p.sx(3.2)))
        return
    pts = [f"{i},{yy(i)}" for i in range(0, 101, 3)]
    p.stroke("M" + " L".join(pts), col, w=p.st.line * 1.8)




@glyph("mrna", "nucleic", "mRNA", 44, 12, "rna", aliases=("messenger rna",))
def _mrna(p):
    """A messenger RNA: the 5' cap, the strand and the poly(A) tail. Drawn large: the coding sequence marked along
    the strand and its bases as stubs. pose: "colors": {"cap", "strand", "cds", "bases", "tail"}."""
    ink = p.st.fill == "none"
    col = p.part("strand", p.color) if not ink else p.st.ink
    cap = p.part("cap", p.color)
    tail = p.part("tail", p.st.muted)
    if _rich(p):
        p.space(220, 60)
        cds = p.part("cds", S.tone(p.color, -.02, chroma=1)) if not ink else p.st.ink
        base = p.part("bases", S.tone(p.st.color("accent"), .06, chroma=.8)) if not ink else p.st.ink

        def yy(x):
            return 30 + 12 * math.sin((x - 20) / 140 * 2 * math.pi * 1.8)
        d = ""
        for k in range(26, 160, 7):
            d += f"M{k},{yy(k):.1f} L{k},{yy(k) + 8:.1f} "
        p.stroke(d, base, w=max(_thin(p, .8), p.sx(2)))
        p.stroke("M" + " L".join(f"{x},{yy(x):.1f}" for x in range(18, 162, 2)), col,
                 w=max(p.st.line * 1.8, p.sx(3)))
        p.stroke("M" + " L".join(f"{x},{yy(x):.1f}" for x in range(54, 128, 2)), cds, w=max(p.st.line * 3, p.sx(6)))
        p.circ(13, 30, 9, p.solid(cap))
        p.circ(13, 30, 3.5, p.solid(_tn(p, cap, -.14)))
        sz = p.sy(16)
        p.out.append(f'<text x="{f(p.X(164))}" y="{f(p.Y(30) + sz * .35)}" font-family="{esc(p.st.font)}" '
                     f'font-size="{f(sz)}" fill="{tail}">AAAA</text>')
        return
    pts = [f"{i},{50 + 26 * math.sin(i / 100 * 2 * math.pi * 1.8)}" for i in range(12, 76, 3)]
    p.stroke("M" + " L".join(pts), col, w=p.st.line * 1.8)
    p.circ(8, 50, 34, p.solid(cap))
    p.out.append(f'<text x="{f(p.X(80))}" y="{f(p.Y(50) + p.h * .2)}" font-family="{esc(p.st.font)}" '
                 f'font-size="{f(p.h * .55)}" fill="{tail}">AAAA</text>')


@glyph("plasmid", "nucleic", "Plasmid", 26, 26, "dna", aliases=("vector", "circular dna", "construct"))
def _plasmid(p):
    k = min(p.w, p.h) / 100
    cx, cy, r = p.X(50), p.Y(50), 38 * k
    ring = p.color if p.st.fill != "none" else p.st.ink
    col = p.st.color("accent")
    if p.st.outline == "ink" and p.st.fill != "none":
        # the plain manner: a grey ring, and the one part that matters as a coloured arc
        ring, col = p.st.color("neutral"), (p.color if not p.natural else col)
    # pose: "arc" a colour (or true): a grey ring with that one arc in every style; "arrow" false: no arrowhead;
    # "arc_span": how many degrees the arc covers
    arc, span = p.p.get("arc"), p.p.get("arc_span")
    if _on(arc) and p.st.fill != "none":
        ring = p.st.color("neutral")
        col = _pose_col(p, "arc", p.color if not p.natural else p.st.color("accent"))
    p.out.append(f'<circle cx="{f(cx)}" cy="{f(cy)}" r="{f(r)}" fill="none" '
                 f'stroke="{ring}" stroke-width="{f(p.st.line * (3 if ring != p.color else 2))}"/>')
    a0, a1 = -1.9, -0.2
    if isinstance(span, (int, float)) and not isinstance(span, bool):
        a1 = a0 + math.radians(max(10, min(340, span)))
    x0, y0 = cx + r * math.cos(a0), cy + r * math.sin(a0)
    x1, y1 = cx + r * math.cos(a1), cy + r * math.sin(a1)
    p.out.append(f'<path d="M{f(x0)},{f(y0)} A{f(r)},{f(r)} 0 {1 if a1 - a0 > math.pi else 0} 1 {f(x1)},{f(y1)}" '
                 f'fill="none" stroke="{col}" stroke-width="{f(p.st.line * 4)}" stroke-linecap="butt"/>')
    if not _on(p.p.get("arrow", True)):
        return
    if a1 != -0.2:                       # the head at the arc's end, along the ring
        tx, ty, hl, hw = -math.sin(a1), math.cos(a1), max(3.0, 7 * k), p.st.line * 3.4
        p.out.append(f'<path d="M{f(x1 - ty * hw)},{f(y1 + tx * hw)} L{f(x1 + tx * hl)},{f(y1 + ty * hl)} '
                     f'L{f(x1 + ty * hw)},{f(y1 - tx * hw)} Z" fill="{col}"/>')
        return
    p.out.append(f'<path d="M{f(x1 - 4 * k * 10 * .1)},{f(y1 - 3)} L{f(x1 + 2)},{f(y1 + 4)} L{f(x1 - 5)},{f(y1 + 3)} Z" '
                 f'fill="{col}"/>')


def _bar(x0, y0, x1, y1, w):
    """A straight bar w wide with round ends from (x0, y0) to (x1, y1) (a chromosome arm)."""
    dx, dy = x1 - x0, y1 - y0
    ln = math.hypot(dx, dy) or 1
    ux, uy, nx, ny = dx / ln, dy / ln, -dy / ln * w / 2, dx / ln * w / 2
    r, k = w / 2, .5523 * w / 2

    def pt(x, y):
        return f"{x:.1f},{y:.1f}"
    return (f"M{pt(x0 + nx, y0 + ny)} L{pt(x1 + nx, y1 + ny)} "
            f"C{pt(x1 + nx + ux * k, y1 + ny + uy * k)} {pt(x1 + ux * r + nx * .55, y1 + uy * r + ny * .55)} "
            f"{pt(x1 + ux * r, y1 + uy * r)} "
            f"C{pt(x1 + ux * r - nx * .55, y1 + uy * r - ny * .55)} {pt(x1 - nx + ux * k, y1 - ny + uy * k)} "
            f"{pt(x1 - nx, y1 - ny)} L{pt(x0 - nx, y0 - ny)} "
            f"C{pt(x0 - nx - ux * k, y0 - ny - uy * k)} {pt(x0 - ux * r - nx * .55, y0 - uy * r - ny * .55)} "
            f"{pt(x0 - ux * r, y0 - uy * r)} "
            f"C{pt(x0 - ux * r + nx * .55, y0 - uy * r + ny * .55)} {pt(x0 + nx - ux * k, y0 + ny - uy * k)} "
            f"{pt(x0 + nx, y0 + ny)} Z")


@glyph("chromosome", "nucleic", "Chromosome", 18, 28, "dna", aliases=("chromatid",))
def _chromosome(p):
    """A metaphase chromosome: two sister chromatids joined at the centromere, the short arms above and the long
    ones below. Drawn large: the bands across the arms and the telomeres at their tips. pose: "colors": {"arms",
    "centromere", "bands", "telomere"}."""
    p.space(90, 140)
    rich = p.rich
    ink = p.st.fill == "none"
    arms = p.part("arms", p.color)
    cen = p.part("centromere", _tn(p, arms, -.16))
    w = 20
    # (root, tip) of the four arms: left and right chromatid, short arm up, long arm down
    segs = (((39, 60), (22, 14)), ((51, 60), (68, 14)), ((39, 76), (19, 126)), ((51, 76), (71, 126)))
    for i, ((x0, y0), (x1, y1)) in enumerate(segs):
        col = arms if i % 2 == 0 else S.tone(arms, -.04, chroma=.95)
        d = _bar(x0, y0, x1, y1, w)
        p.path(d, p.solid(col))
        if not rich or ink:
            continue
        band = p.part("bands", _tn(p, arms, -.14))
        tel = p.part("telomere", _tn(p, arms, -.08))
        ln = math.hypot(x1 - x0, y1 - y0)
        ux, uy, nx, ny = (x1 - x0) / ln, (y1 - y0) / ln, -(y1 - y0) / ln * w / 2, (x1 - x0) / ln * w / 2
        stops = (.22, .5, .72) if i < 2 else (.16, .3, .5, .64, .8)
        for j, t in enumerate(stops):
            bw = (4 if j % 2 else 6.5) if i < 2 else (3.5 if j % 2 else 6)
            cx, cy = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
            a, b = (cx - ux * bw / 2, cy - uy * bw / 2), (cx + ux * bw / 2, cy + uy * bw / 2)
            _fl(p, _poly([(a[0] + nx * .96, a[1] + ny * .96), (b[0] + nx * .96, b[1] + ny * .96),
                          (b[0] - nx * .96, b[1] - ny * .96), (a[0] - nx * .96, a[1] - ny * .96)]), band)
        _fl(p, _bar(x1 + ux * 1.5, y1 + uy * 1.5, x1 + ux * 2.5, y1 + uy * 2.5, w * .62), tel)
        p.stroke(f"M{x0 + nx * .55 + ux * 6:.1f},{y0 + ny * .55 + uy * 6:.1f} "
                 f"L{x0 + nx * .55 + ux * (ln - 6):.1f},{y0 + ny * .55 + uy * (ln - 6):.1f}",
                 S.tone(col, .07, chroma=.85), w=p.sx(1.6))
        _rim(p, d, col)
    p.ell(45, 68, 11, 9, p.solid(cen))




@glyph("nucleosome", "nucleic", "Nucleosome", 22, 20, "protein", aliases=("histone", "histone octamer"))
def _nucleosome(p):
    # the histone core as a short cylinder with DNA wrapped round it, the wrap's front pass over the core
    dna = _c(p, "dna") if p.st.fill != "none" else p.st.ink
    w = p.st.line * 1.8
    p.stroke("M0,40 C6,40 12,36 18,34", dna, w=w)                          # in from the left, behind
    p.path("M18,30 C18,18 82,18 82,30 L82,70 C82,82 18,82 18,70 Z", p.paint(p.tone(-.05), "linear"))
    p.ell(50, 30, 32, 11, p.paint(p.tone(.18)))
    p.stroke("M18,36 C30,52 70,54 82,44", dna, w=w)                        # two passes round the front
    p.stroke("M18,56 C30,72 70,74 82,64", dna, w=w)
    p.stroke("M82,64 C90,62 94,60 100,60", dna, w=w)                       # out to the right


@glyph("chromatin", "nucleic", "Chromatin", 56, 18, "protein", aliases=("nucleosome array", "beads on a string",
                                                                       "open chromatin", "histones"))
def _chromatin(p):
    p.space(280, 90)
    dna = _c(p, "dna") if p.st.fill != "none" else p.st.ink
    w = max(.7, p.st.line * 1.5)
    xs = (46, 108, 170, 232)
    d = "M0,58"
    for x in xs:
        d += f" C{x - 40},58 {x - 34},30 {x - 22},30"
        d += f" M{x + 22},60 C{x + 30},60 {x + 30},58 {x + 34},58"
    p.stroke(d + " L280,58", dna, w=w)
    for x in xs:
        p.ell(x, 45, 24, 27, p.solid())
        p.stroke(f"M{x - 23},34 C{x - 10},44 {x + 10},48 {x + 23},40 M{x - 23},52 C{x - 10},62 {x + 10},66 {x + 23},58",
                 dna, w=w)


@glyph("chromatin_loop", "nucleic", "Chromatin loop", 44, 34, "dna", aliases=("tad", "loop extrusion", "enhancer loop",
                                                                             "dna loop"))
def _chromatin_loop(p):
    p.space(220, 170)
    dna = p.color if p.st.fill != "none" else p.st.ink
    w = max(.8, p.st.line * 1.8)
    ring = _c(p, "accent")
    p.stroke("M88,150 C80,138 80,128 110,124 C140,128 140,138 132,150", S.darker(ring, .2), w=max(.8, p.sx(7)))
    p.stroke("M0,146 L96,146 C36,96 48,14 110,14 C172,14 184,96 124,146 L220,146", dna, w=w)
    p.stroke("M88,150 C84,166 136,166 132,150", ring, w=max(.8, p.sx(7)))
    for x in (66, 154):
        p.path(f"M{x - 9},134 L{x + 9},134 L{x + 9},158 L{x - 9},158 Z", p.solid(_c(p, "accent_2")))


@glyph("replication_fork", "nucleic", "Replication fork", 46, 26, "dna", aliases=("fork", "dna replication",
                                                                                 "replisome"))
def _fork(p):
    p.space(230, 130)
    ink = p.st.fill == "none"
    a = p.st.ink if ink else p.color
    b = p.st.ink if ink else S.darker(p.color, .3)
    new = p.st.ink if ink else _c(p, "accent")
    w = max(.7, p.st.line * 1.7)
    p.stroke("M0,58 L84,58 C110,58 130,24 150,18 L230,18", a, w=w)
    p.stroke("M0,72 L84,72 C110,72 130,106 150,112 L230,112", b, w=w)
    p.stroke("M124,40 C136,34 146,31 156,30 L230,30", new, w=w)
    p.stroke("M150,100 L182,100 M194,100 L230,100", new, w=w)
    for x in range(10, 84, 12):
        p.stroke(f"M{x},58 L{x},72", S.lighter(a, .3) if not ink else p.st.muted, w=_thin(p, .6))
    p.ell(92, 65, 17, 21, p.solid(_c(p, "enzyme")))



def _pc(p, key, role):
    """A part's colour when the element's pose names one ("inner": "#F5A623"), else that role's colour."""
    v = p.p.get(key)
    return S.resolve_color(v, p.st, role) if isinstance(v, str) and v else _c(p, role)


def _te_site(p, x, y, w, ink):
    """pose "site": the target site's sequence over a small bracket above it; "cuts": a filled triangle at each
    end of the element."""
    if p.p.get("site"):
        _lab_te_site(p, x + 4.5, y - .5, None if p.uh > 60 else x + 4.5, y - 9, w, ink)


# ---- a mobile element through its cycle: in the duplex, folded at a replication fork, cut out as a loop
def _te_hairpins(p, x, y, red, blue, w):
    """The element's two ends folded on one strand: a double hairpin and a single one, standing on the line.
    pose "hairpins": "kinked" (also with "primers"): a low and a tall hairpin joined above the line, and a single
    one with a head wider than its neck."""
    if _lab_te_new(p):
        _lab_te_hairpins(p, x, y, red, blue, w)
        return
    for x0 in (x, x + 11):
        p.stroke(f"M{x0},{y} L{x0},{y - 15} C{x0},{y - 23} {x0 + 8},{y - 23} {x0 + 8},{y - 15} L{x0 + 8},{y}",
                 red, w=w)
    x1 = x + 44
    p.stroke(f"M{x1},{y} L{x1},{y - 13} C{x1},{y - 21} {x1 + 8},{y - 21} {x1 + 8},{y - 13} L{x1 + 8},{y}", blue, w=w)


def _te_d(p):
    """How much further apart than usual the fork's two strands are drawn (the wide forms: 16 units)."""
    return getattr(p, "te_gap", 32) - 32


def _te_fork(p, ink, w):
    """Two strands held apart at the left that close into one duplex at the right."""
    d = _te_d(p)
    lo, a, b = 62 + d, 40 + d * .7, 46 + d * .7
    p.stroke(f"M6,30 L150,30 C160,30 162,{a} 172,{a} L196,{a} M6,{lo} L150,{lo} C160,{lo} 162,{b} 172,{b} L196,{b}",
             ink, w=w)
    # the new strand under the lower one
    p.stroke(f"M6,{lo + 6} L40,{lo + 6} M34,{lo + 3} L40,{lo + 6} L34,{lo + 9}", ink, w=w * .8)
    if _on(p.p.get("primers")):          # short primers under the upper strand, made away from the fork
        p.stroke("M24,36 L8,36 M13,33.4 L8,36 L13,38.6 M46,36 L30,36 M35,33.4 L30,36 L35,38.6", ink, w=w * .8)


@glyph("te_duplex", "nucleic", "Mobile element in the duplex", 50, 12, "dna",
       aliases=("transposon", "mobile element", "insertion sequence", "mge", "transposable element",
                "integrated element", "is element"))
def _te_duplex(p):
    """Two strands as hairlines; the element as a red end, a grey body and a blue end on both; the short target
    site as a dark block before it. pose: "colors": {"left end", "body", "right end"}."""
    p.space(200, 48)
    ink = p.st.ink
    w = _thin(p, 1.1)
    red = p.part("left end", p.nat("#D6312B"))
    blue = p.part("right end", p.nat("#2B8FD6") if p.natural else S.lighter(p.color, .4))
    grey = p.part("body", "#B4B4B4")
    p.stroke("M6,19 L194,19 M6,29 L194,29", ink, w=w)
    flat = 'stroke="none"'
    for x0, x1, col in ((50, 60, ink), (60, 82, red), (82, 122, grey), (122, 144, blue)):
        p.out.append(f'<rect x="{f(p.X(x0))}" y="{f(p.Y(16))}" width="{f(p.sx(x1 - x0))}" height="{f(p.sy(16))}" '
                     f'fill="{col if p.st.fill != "none" or col == ink else p.st.bg}" '
                     f'{flat if p.st.fill != "none" else _lab_edge_only(p, ink, w * .6)}/>')
    _te_site(p, 51, 16, w, ink)




@glyph("te_fork", "nucleic", "Element folded at a replication fork", 50, 20, "dna",
       aliases=("folded element at fork", "hairpin ends at replication fork", "single-strand transposon",
                "transposon at replication fork", "donor joint", "peel and paste donor"))
def _te_fork_g(p):
    """A replication fork; on its upper, single strand the element's ends fold into hairpins over a grey bracket."""
    p.space(200, 80 + _te_d(p))
    ink = p.st.ink
    w = _thin(p, 1.1)
    red, blue = p.nat("#D6312B"), p.nat("#2B8FD6") if p.natural else S.lighter(p.color, .4)
    _te_fork(p, ink, w)
    _te_hairpins(p, 58, 30, red, blue, w * 1.2)
    p.stroke("M56,35 L56,39 L112,39 L112,35", "#9A9A9A" if p.st.fill != "none" else ink, w=w * .8)
    p.rect(44, 27, 9, 6, r=0, paint=f'fill="{ink}"')
    if p.p.get("lower_copy"):            # the element still whole on the lower strand: red end, grey body, blue end
        p.rect(44, 59 + _te_d(p), 9, 6, r=0, paint=f'fill="{ink}"')
        for x0, x1, col in ((53, 68, red), (68, 100, "#B4B4B4"), (100, 115, blue)):
            p.stroke(f"M{x0},{62 + _te_d(p)} L{x1},{62 + _te_d(p)}", col if p.st.fill != "none" else ink, w=w * 2.6)
    if p.p.get("cuts"):                  # where the strand is cut: a triangle at each end of the element
        for x0 in (56, 112):
            p.path(f"M{x0 - 4},14 L{x0 + 4},14 L{x0},22 Z", f'fill="{red}"')
    _te_site(p, 44, 27, w, ink)


@glyph("te_excised", "nucleic", "Element cut out as a loop", 50, 24, "dna",
       aliases=("excised element", "excised transposon", "circular intermediate", "transposon circle",
                "acceptor joint", "excision product"))
def _te_excised(p):
    """The fork with the element gone from the strand: it floats above as a closed grey loop that still carries
    its two folded ends; the target site stays on the strand. pose: {"site": "TTGAT" (the site's name beside the
    loop, on a leader to the joint), "cuts": true (a mark at the joint and one on the loop), "lower_copy"}."""
    p.space(200, 96 + _te_d(p))
    ink = p.st.ink
    w = _thin(p, 1.1)
    red, blue = p.nat("#D6312B"), p.nat("#2B8FD6") if p.natural else S.lighter(p.color, .4)
    if _lab_te_new(p) or p.p.get("site"):
        _lab_te_excised(p, ink, w, red, blue)
        return
    p.out.append(f'<g transform="translate(0 {f(p.sy(16))})">')
    _te_fork(p, ink, w)
    p.rect(60, 27, 9, 6, r=0, paint=f'fill="{ink}"')
    if p.p.get("lower_copy"):
        p.rect(44, 59 + _te_d(p), 9, 6, r=0, paint=f'fill="{ink}"')
        for x0, x1, col in ((53, 68, red), (68, 100, "#B4B4B4"), (100, 115, blue)):
            p.stroke(f"M{x0},{62 + _te_d(p)} L{x1},{62 + _te_d(p)}", col if p.st.fill != "none" else ink, w=w * 2.6)
    p.out.append("</g>")
    grey = "#9A9A9A" if p.st.fill != "none" else ink
    p.stroke("M70,4 L132,4 C146,4 146,34 132,34 L70,34 C56,34 56,4 70,4 Z", grey, w=w)
    _te_hairpins(p, 72, 34, red, blue, w * 1.2)
    if p.p.get("cuts"):                  # where the strand was cut and where the loop was closed
        p.path("M60.5,58 L68.5,58 L64.5,50.5 Z", f'fill="{red}"')
        p.path("M100,43 L108,43 L104,35.5 Z", f'fill="{red}"')
    if p.p.get("site"):                  # the site's name beside the loop, a short leader down to the joint
        sz = max(3.6, min(p.w * .11, p.st.small_size * .9))
        p.stroke("M12,25 L12,28 L46,28 L46,25 M36,28 L61,41", ink, w=w * .7)
        p.out.append(f'<text x="{f(p.X(29))}" y="{f(p.Y(24))}" font-family="{esc(p.st.font)}" '
                     f'font-size="{f(sz)}" text-anchor="middle" fill="{ink}">{esc(str(p.p["site"])[:12])}</text>')

@glyph("te_fork_wide", "nucleic", "Element at a fork, strands wide apart", 50, 24, "dna",
       aliases=("wide replication fork with element", "open fork with hairpins"))
def _te_fork_wide(p):
    """te_fork with its two strands half as far apart again: a name can stand between them. Same pose."""
    p.te_gap = 48
    _te_fork_g(p)


@glyph("te_excised_wide", "nucleic", "Element cut out as a loop, strands wide apart", 50, 28, "dna",
       aliases=("wide fork with excised element", "open acceptor joint", "open donor joint"))
def _te_excised_wide(p):
    """te_excised with its two strands half as far apart again: a name can stand between them. Same pose."""
    p.te_gap = 48
    _te_excised(p)


@glyph("stem_loop", "nucleic", "RNA stem-loop", 20, 30, "rna", aliases=("hairpin", "guide rna", "trna", "aptamer",
                                                                    "rna structure", "crrna", "shrna"))
def _stem_loop(p):
    """An RNA stem-loop: the strand folded back on itself, its paired bases as rungs in the stem. pose: "colors":
    {"strand", "bases"}."""
    p.space(100, 150)
    c = p.part("strand", p.color) if p.st.fill != "none" else p.st.ink
    rung = p.part("bases", S.lighter(c, .3)) if p.st.fill != "none" else p.st.muted
    w = max(.8, p.st.line * 1.8)
    p.stroke("M4,144 L38,144 L38,52 C38,40 26,36 26,24 C26,10 38,4 50,4 C62,4 74,10 74,24 C74,36 62,40 62,52 "
             "L62,144 L96,144", c, w=w)
    for y in (64, 80, 96, 112, 128):
        p.stroke(f"M40,{y} L60,{y}", rung, w=_thin(p, .7))




@glyph("duplex", "nucleic", "Base-paired duplex", 44, 12, "rna", aliases=("rna-dna hybrid", "heteroduplex",
                                                                         "guide-target duplex", "base pairing",
                                                                         "r-loop"))
def _duplex(p):
    p.space(220, 60)
    ink = p.st.fill == "none"
    top = p.st.ink if ink else p.color
    bot = p.st.ink if ink else _c(p, "gene")
    w = max(.8, p.st.line * 1.8)
    p.stroke("M24,16 L196,16 C210,16 214,8 218,2", top, w=w)
    p.stroke("M2,44 L218,44", bot, w=w)
    for x in range(34, 196, 12):
        p.stroke(f"M{x},20 L{x},40", p.st.muted, w=_thin(p, .7))


@glyph("chromosome_loop", "nucleic", "Circular chromosome with a gene", 54, 30, "dna",
       aliases=("circular chromosome", "bacterial chromosome", "genome loop", "chromosome ring", "nucleoid dna"))
def _chromosome_loop(p):
    # a closed DNA ring, wider than tall and a little uneven, as a bacterial chromosome is drawn; one gene on it as
    # a coloured block with its bent arrow
    p.space(270, 150)
    ink = p.st.fill == "none"
    dna = p.st.ink if ink else (p.st.color("neutral") if p.st.outline == "ink" else S.darker(p.color, .1))
    gene = p.color if not ink else p.st.ink
    if p.natural and not ink:
        gene = _c(p, "gene")
    w = max(.8, p.st.line * 1.8)
    p.stroke("M40,44 C70,16 120,34 150,28 C190,20 250,24 256,66 C262,104 226,136 180,126 C150,120 128,138 96,134 "
             "C50,130 8,112 14,80 C16,64 26,54 40,44 Z", dna, w=w)
    p.path("M150,16 L206,18 L208,42 L152,40 Z", p.solid(gene))
    p.stroke("M150,14 L150,2 L170,2", p.st.ink, w=max(.5, p.st.line))
    p.path("M168,-3 L178,2 L168,7 Z", f'fill="{p.st.ink}"')


@glyph("plasmid_ring", "nucleic", "Plasmid (plain ring, one arc)", 26, 26, "dna",
       aliases=("plain plasmid", "ring plasmid", "expression plasmid", "plasmid without arrow"))
def _plasmid_ring(p):
    # the plasmid as a grey ring with the one part that matters as a coloured arc and no arrowhead (its colour is
    # the arc's); the same pose keys as plasmid
    p.p = dict({"arc": True, "arrow": False}, **p.p)
    _plasmid(p)


# ================================================================== modifications (badges)
def _badge(text, role="accent"):
    def fn(p):
        p.color = p.color or p.st.color(role)
        p.circ(50, 50, 46)
        p.text(50, 50, text, size=p.h * (.6 if len(text) == 1 else .46))
    return fn


for _n, _t, _l, _al in (("phospho", "P", "Phosphorylation", ("phosphate", "p", "phosphorylated")),
                        ("ubiquitin", "Ub", "Ubiquitination", ("ub", "ubiquitinated")),
                        ("acetyl", "Ac", "Acetylation", ("ac", "acetylated")),
                        ("methyl", "Me", "Methylation", ("me", "methylated", "methylation"))):
    glyph(_n, "states", _l, 9, 9, "accent", aliases=_al)(_badge(_t))


@glyph("glyco", "states", "Glycosylation", 10, 12, "highlight", aliases=("glycan", "sugar"))
def _glyco(p):
    p.stroke("M50,100 L50,60 L28,34 M50,60 L72,34", w=p.st.line)
    p.rect(40, 52, 20, 18, 0)
    p.circ(28, 26, 16)
    p.circ(72, 26, 16)


# ================================================================== cells
# ---- one treatment for every cell. The body is a membrane band round the cytoplasm, the nucleus has its
# nucleolus (and chromatin when large), and a cell drawn large (Pen.rich) shows a few flat organelles between the
# nucleus and the membrane. Each is a part: pose "colors": {"membrane", "cytoplasm", "nucleus", "nucleolus",
# "chromatin", "mitochondria", "er", "golgi", "vesicles"} recolours only that.
_PAIR = re.compile(r"(-?\d*\.?\d+),(-?\d*\.?\d+)")


def _scaled(path, cx, cy, k, ky=None):
    """A unit path (x,y pairs) scaled by k (and ky across) about (cx, cy)."""
    ky = k if ky is None else ky
    return _PAIR.sub(lambda m: f"{cx + (float(m.group(1)) - cx) * k:.2f},{cy + (float(m.group(2)) - cy) * ky:.2f}",
                     path)


def _ell_path(cx, cy, rx, ry):
    """An ellipse as a closed path (so it can be scaled and gathered with other shapes)."""
    c = .5523
    return (f"M{cx:.2f},{cy - ry:.2f} C{cx + rx * c:.2f},{cy - ry:.2f} {cx + rx:.2f},{cy - ry * c:.2f} "
            f"{cx + rx:.2f},{cy:.2f} C{cx + rx:.2f},{cy + ry * c:.2f} {cx + rx * c:.2f},{cy + ry:.2f} {cx:.2f},"
            f"{cy + ry:.2f} C{cx - rx * c:.2f},{cy + ry:.2f} {cx - rx:.2f},{cy + ry * c:.2f} {cx - rx:.2f},{cy:.2f} "
            f"C{cx - rx:.2f},{cy - ry * c:.2f} {cx - rx * c:.2f},{cy - ry:.2f} {cx:.2f},{cy - ry:.2f} Z")


def _xf(d, x, y, deg):
    """A path drawn about (0, 0), turned by deg degrees and moved to (x, y)."""
    ca, sa = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return _PAIR.sub(lambda m: f"{x + float(m.group(1)) * ca - float(m.group(2)) * sa:.2f},"
                               f"{y + float(m.group(1)) * sa + float(m.group(2)) * ca:.2f}", d)


def _cell_edge(p, c):
    """The outline colour of a part of colour c, as the style draws outlines."""
    if p.st.fill == "none" or p.st.outline == "ink":
        return p.st.edge or p.st.ink
    return S.edge_tone(c) if p.st.outline == "tone" else S.darker(c, .38)


def _cell_cols(p):
    """(membrane, cytoplasm): the membrane a deeper tone of the cell's colour, the cytoplasm a paler one (on a
    dark ground the membrane is the lighter, a lit rim)."""
    if S.luminance(p.st.bg) > .4:
        return p.part("membrane", S.tone(p.color, -.045)), p.part("cytoplasm", S.tone(p.color, .05, chroma=.78))
    return p.part("membrane", S.tone(p.color, .07)), p.part("cytoplasm", S.tone(p.color, -.01, chroma=.9))


def _unit_pt(p):
    return min(p.w / p.uw, p.h / p.uh)


def _membraned(p, path, cx, cy, r, memb=None, cyto=None):
    """A cell's body: the path in the membrane's colour and the cytoplasm inside it (the same path scaled about
    (cx, cy), r units its radius, or (rx, ry) for a long one), so the membrane reads as a band about 1-3 pt
    thick."""
    m0, c0 = (memb, cyto) if memb and cyto else _cell_cols(p)
    p.path(path, p.solid(memb or m0))
    if p.st.fill != "none":
        t = max(.9, min(2.8, .05 * min(p.w, p.h))) / _unit_pt(p)
        rx, ry = r if isinstance(r, tuple) else (r, r)
        p.path(_scaled(path, cx, cy, max(.6, 1 - t / rx), max(.6, 1 - t / ry)), p.fill_only(cyto or c0))


def _cell_union(p, shapes, col, edge=True):
    """Shapes drawn as one, outlined round the outside only: ("p", unit path) closed shapes and ("t", unit path,
    width) round-ended tubes (a lobed nucleus, the bridges between its lobes)."""
    line = p.st.fill == "none"
    k = _unit_pt(p)
    sw = (max(p.st.stroke, .3) if p.st.stroke and p.st.outline != "none" else 0) if edge else 0
    if sw:
        e = _cell_edge(p, col)
        for s in shapes:
            if s[0] == "p":
                p.out.append(f'<path d="{p.d(s[1])}" fill="{e}" stroke="{e}" stroke-width="{f(2 * sw)}" '
                             f'stroke-linejoin="round"/>')
            else:
                p.out.append(f'<path d="{p.d(s[1])}" fill="none" stroke="{e}" stroke-width="{f(s[2] * k + 2 * sw)}" '
                             f'stroke-linecap="round" stroke-linejoin="round"/>')
    body = p.st.bg if line else col
    for s in shapes:
        if s[0] == "t":
            p.out.append(f'<path d="{p.d(s[1])}" fill="none" stroke="{body}" stroke-width="{f(s[2] * k)}" '
                         f'stroke-linecap="round" stroke-linejoin="round"/>')
    for s in shapes:
        if s[0] == "p":
            p.path(s[1], p.fill_only(col) if not line else f'fill="{p.st.bg}"')


def _cell_tube(p, d, w, col):
    """A round-ended tube along a unit path, w units wide, outlined like a shape of colour col (a cisterna, an
    ER sheet, a process)."""
    _cell_union(p, [("t", d, w)], col)


def _cell_nucleus(p, cx, cy, rx, ry, path=None, nucleolus=True, chromatin=True, turn=0.0):
    """The nucleus every cell shares: a flat disc (or the path of a lobed one) in the nucleus colour, its
    nucleolus a deeper tone, and when drawn large a few chromatin patches."""
    col = _c(p, "nucleus")
    line = p.st.fill == "none"
    p.path(path or _ell_path(cx, cy, rx, ry), p.solid(col))
    if p.rich and chromatin and not line:
        ch = p.part("chromatin", S.tone(col, -.055, chroma=1.08))
        for i, (u, v, s) in enumerate(((-.45, .28, .2), (.36, .45, .17), (-.18, -.5, .15), (.55, -.05, .13),
                                       (-.02, .12, .11))):
            p.path(_blob_path(cx + u * rx, cy + v * ry, s * min(rx, ry) * 1.2, k=i, n=5, amp=2.2, ry=s * min(rx, ry),
                              turn=turn + i), p.fill_only(ch))
    if nucleolus:
        nc = p.part("nucleolus", S.tone(col, -.15, chroma=1.1))
        p.ell(cx + rx * .24, cy - ry * .2, rx * .26, ry * .26, p.solid(nc) if line else p.fill_only(nc))


class _org_cols(dict):
    """The organelles' colours, each read (and so offered as a part) only when an organelle is drawn."""

    def __init__(self, p):
        super().__init__()
        self.p = p

    def __missing__(self, key):
        p, nuc = self.p, self.p.st.color("nucleus")
        if key == "ribosomes":
            v = S.tone(nuc, -.2, chroma=1.2) if p.st.fill != "none" else p.st.ink
        else:
            v = p.part(key, {"mitochondria": p.st.color("mitochondrion"), "er": S.tone(nuc, .03, chroma=.85),
                             "golgi": p.st.color("organelle"),
                             "vesicles": S.tone(p.st.color("organelle"), -.05, chroma=1.1)}[key])
        self[key] = v
        return v


def _mini_mito(p, x, y, ln, wd, deg, col):
    """A small mitochondrion: a capsule with its cristae as one zigzag line."""
    a, b = ln / 2, wd / 2
    c = b * 1.33
    d = (f"M{-a + b},{-b} L{a - b},{-b} C{a - b + c},{-b} {a - b + c},{b} {a - b},{b} L{-a + b},{b} "
         f"C{-a + b - c},{b} {-a + b - c},{-b} {-a + b},{-b} Z")
    p.path(_xf(d, x, y, deg), p.solid(col))
    if p.st.fill != "none":
        n = 5
        pts = [(-a + b * .8 + i * (ln - 1.6 * b) / n, b * .5 * (1 if i % 2 else -1)) for i in range(n + 1)]
        p.stroke(_xf("M" + " L".join(f"{u:.2f},{v:.2f}" for u, v in pts), x, y, deg),
                 S.tone(col, -.2, chroma=1.1), w=_thin(p, .5))


def _mini_golgi(p, x, y, ln, tw, deg, col, ves):
    """A small Golgi stack: three curved cisternae, the first bowed round the nucleus, and vesicles budding off
    the far face. deg points away from the nucleus."""
    for i in range(3):
        off, a, bow = i * tw * 1.55, ln / 2 * (1 - .16 * i), ln * .2
        _cell_tube(p, _xf(f"M{-a},{off - bow} Q0,{off + bow} {a},{off - bow}", x, y, deg - 90), tw, col)
    for u, v in ((-ln * .42, tw * 4.2), (ln * .36, tw * 4.0), (ln * .02, tw * 5.4)):
        r = tw * .62
        ca, sa = math.cos(math.radians(deg - 90)), math.sin(math.radians(deg - 90))
        p.circ(x + u * ca - v * sa, y + u * sa + v * ca, r, p.solid(ves))


def _mini_er(p, nuc, a0, a1, gap, tw, col, rib, rows=2):
    """Rough ER wrapped round part of the nucleus (angles a0..a1, radians): a few sheets as tubes, ribosomes
    dotted along their outer side."""
    nx, ny, nrx, nry = nuc
    for j in range(rows):
        rr = gap + j * tw * 2.1
        m = 7
        pts = [(nx + (nrx + rr) * math.cos(a0 + (a1 - a0) * i / (m - 1)),
                ny + (nry + rr) * math.sin(a0 + (a1 - a0) * i / (m - 1))) for i in range(m)]
        _cell_tube(p, _segs_path(pts[0], _smooth(pts, closed=False), close=False), tw, col)
        if p.st.fill != "none":
            n = max(4, int(abs(a1 - a0) * (nrx + rr) / (tw * 1.6)))
            for i in range(1, n):
                a = a0 + (a1 - a0) * i / n
                p.dot(nx + (nrx + rr + tw * .95) * math.cos(a), ny + (nry + rr + tw * .95) * math.sin(a),
                      tw * .28, rib)


def _ray(body, x, y, a):
    """How far the edge of the ellipse body (cx, cy, rx, ry) lies from (x, y) inside it, in direction a."""
    cx, cy, rx, ry = body
    c, s = math.cos(a), math.sin(a)
    dx, dy = (x - cx) / rx, (y - cy) / ry
    A = (c / rx) ** 2 + (s / ry) ** 2
    B = 2 * (dx * c / rx + dy * s / ry)
    C = dx * dx + dy * dy - 1
    return (-B + math.sqrt(max(B * B - 4 * A * C, 0))) / (2 * A)


def _cell_organelles(p, body, nuc, turn=0.0, k=1.0, mito=3, ves=4, er=True, golgi=True, rows=2):
    """Drawn large only: flat organelles in the cytoplasm, in the band between the nucleus (cx, cy, rx, ry) and
    the membrane (the ellipse body), laid out round the nucleus from the angle turn (degrees): the ER wrapped
    round one side, the Golgi stack facing it, mitochondria and vesicles in the rest."""
    if not p.rich:
        return
    nx, ny, nrx, nry = nuc
    cols = _org_cols(p)
    s = min(body[2], body[3]) * .1 * k

    def spot(deg, frac):
        a = math.radians(turn + deg)
        c, si = math.cos(a), math.sin(a)
        t0 = 1 / math.sqrt((c / nrx) ** 2 + (si / nry) ** 2) if nrx and nry else 0
        t1 = _ray(body, nx, ny, a)
        t = t0 + (t1 - t0) * frac
        return nx + c * t, ny + si * t, t1 - t0, math.degrees(a)

    if er:
        a = math.radians(turn - 40)
        g = spot(-40, 0)[2]
        if g > s * 2.2:
            _mini_er(p, nuc, a - .7, a + .75, max(s * .55, g * .14), s * .52, cols["er"], cols["ribosomes"],
                     rows=rows if g > s * 4.2 else 1)
    if golgi:
        x, y, g, deg = spot(150, .4)
        if g > s * 3.2:
            _mini_golgi(p, x - math.cos(math.radians(deg)) * s * .8, y - math.sin(math.radians(deg)) * s * .8,
                        s * 3.4, s * .55, deg, cols["golgi"], cols["vesicles"])
    for i, deg in enumerate((45, 235, 95, 300, 190)[:mito]):
        x, y, g, d = spot(deg, .55)
        if g > s * 1.7:
            _mini_mito(p, x, y, s * 3.1, s * 1.25, d + 90 + (18 if i % 2 else -14), cols["mitochondria"])
    for deg, frac, r in ((70, .82, .62), (120, .78, .5), (205, .8, .56), (262, .8, .44), (10, .84, .5),
                         (170, .8, .4))[:ves]:
        x, y, g, _ = spot(deg, frac)
        if g > s * 1.2:
            p.circ(x, y, s * r, p.solid(cols["vesicles"]))


def _long_rich(p):
    """An elongated cell (a fibroblast, a sperm, a heart muscle cell) is drawn in detail once its long side is
    large: Pen.rich looks at the short side. A pose "detail" still decides."""
    d = str(p.p.get("detail", "")).strip().lower()
    if not p.rich and not d and max(p.w, p.h) >= 1.8 * DETAIL_PT:
        p.p = {**p.p, "detail": "rich"}


def _cell_body(p, body, nucleus=None, nuc_role="nucleus", nucleolus=True):
    p.path(body)
    if nucleus:
        cx, cy, rx, ry = nucleus
        p.ell(cx, cy, rx, ry, p.paint(_c(p, nuc_role)))
        if nucleolus:
            p.ell(cx + rx * .2, cy - ry * .15, rx * .22, ry * .22, p.paint(S.darker(_c(p, nuc_role), .2)))


@glyph("cell", "cells", "Cell", 44, 38, "cell", aliases=("generic cell", "mammalian cell", "host cell"))
def _cell(p):
    """A cell: membrane, cytoplasm, nucleus and nucleolus; drawn large, the ER, a Golgi stack, mitochondria and
    vesicles too (each a part, pose "colors")."""
    _membraned(p, "M50,4 C80,4 97,24 96,50 C95,78 76,96 48,96 C20,96 3,76 4,48 C5,22 22,4 50,4 Z", 50, 50, 46)
    _cell_organelles(p, (50, 50, 40, 40), (56, 54, 22, 22), turn=-10)
    _cell_nucleus(p, 56, 54, 22, 22)


@glyph("cell_blob", "cells", "Cell (irregular)", 46, 36, "cell", aliases=("amorphous cell",))
def _cell_blob(p):
    _cell_body(p, "M14,40 C6,20 28,4 52,8 C74,10 96,18 94,44 C92,64 98,82 76,92 C56,100 30,96 16,82 "
                  "C6,72 20,56 14,40 Z", (52, 50, 20, 20))


@glyph("cancer_cell", "cells", "Cancer cell", 44, 40, "cell_2", aliases=("tumor cell", "tumour cell", "malignant cell"))
def _cancer(p):
    """A cancer cell: an uneven outline, a large irregular nucleus with two nucleoli; drawn large, its organelles
    and a few spare vesicles."""
    _membraned(p, "M50,4 C62,10 70,2 80,12 C90,22 84,32 94,42 C100,54 90,62 94,74 C96,88 80,92 70,94 "
                  "C58,98 50,90 38,96 C24,100 12,90 10,78 C8,66 2,58 6,46 C10,34 4,24 14,14 C24,4 38,10 50,4 Z",
               51, 51, 44)
    _cell_organelles(p, (51, 51, 36, 36), (49, 51, 20, 19), turn=30, ves=5)
    _cell_nucleus(p, 49, 51, 20, 19, path="M38,34 C48,28 64,32 68,42 C72,54 66,68 54,70 C42,72 30,64 30,52 "
                  "C30,44 32,38 38,34 Z", nucleolus=False)
    nc = p.part("nucleolus", S.tone(_c(p, "nucleus"), -.15, chroma=1.1))
    for x, y, r in ((56, 46, 5.5), (42, 57, 4)):
        p.ell(x, y, r, r * .85, p.solid(nc) if p.st.fill == "none" else p.fill_only(nc))


@glyph("apoptotic_cell", "cells", "Apoptotic cell", 36, 34, "neutral", aliases=("dead cell", "dying cell", "apoptosis",
                                                                            "cell death", "necrotic cell"))
def _apoptotic(p):
    if p.p and _a8_apoptotic_plain(p):              # pose {"style": "plain"}: a lobed cloud, nothing else
        return
    """A cell in apoptosis: shrunken and blebbing, its chromatin condensed (pose "colors": {"membrane",
    "cytoplasm", "nucleus", "blebs"}); drawn large, the nucleus broken into fragments and each apoptotic body
    carrying a piece of it."""
    p.space(126, 120)
    _membraned(p, "M36,30 C30,14 50,6 60,18 C70,4 92,10 90,28 C108,28 114,50 100,60 C112,74 100,94 84,88 "
                  "C80,104 56,108 50,92 C34,102 14,88 24,72 C8,64 14,38 36,30 Z", 62, 56, 44)
    nuc = p.part("nucleus", S.tone(p.st.color("nucleus"), -.14, chroma=1.15))
    bleb = p.part("blebs", p.color)
    if p.rich:
        for i, (x, y, r) in enumerate(((52, 50, 9), (68, 46, 7.5), (66, 64, 8.5), (50, 68, 6), (80, 58, 5))):
            p.path(_blob_path(x, y, r, k=i, n=6, amp=1.4), p.solid(nuc))
        cols = _org_cols(p)
        for x, y, d in ((40, 40, 30), (84, 78, -20)):
            _mini_mito(p, x, y, 11, 4.6, d, cols["mitochondria"])
    else:
        p.path("M50,46 C58,40 70,44 72,54 C74,64 64,72 54,68 C46,64 44,52 50,46 Z", p.solid(nuc))
    for x, y, r in ((112, 96, 7), (16, 104, 5.5), (108, 14, 5), (10, 24, 4.5)):
        p.circ(x, y, r, p.solid(bleb))
        if p.rich and r > 5:
            p.circ(x + r * .15, y - r * .1, r * .42, p.solid(nuc))


@glyph("stem_cell", "cells", "Stem cell", 40, 40, "cell_3", aliases=("progenitor", "ipsc", "es cell"))
def _stem(p):
    """A stem cell: a round cell with a large nucleus and scant cytoplasm inside a dashed halo (its potential;
    part "halo"); drawn large, a few mitochondria and its ER."""
    halo = p.part("halo", S.tone(p.color, -.08))
    p.circ(50, 50, 48, f'fill="none" stroke="{halo if p.st.fill != "none" else p.st.ink}" '
                       f'stroke-width="{f(max(_thin(p, .9), p.st.line))}" stroke-dasharray="2 2"')
    _membraned(p, _ell_path(50, 50, 38, 38), 50, 50, 38)
    _cell_organelles(p, (50, 50, 33, 33), (50, 51, 21, 20), turn=10, golgi=False, mito=4, ves=3, rows=1)
    _cell_nucleus(p, 50, 51, 21, 20)


@glyph("round_cell", "cells", "Cell (round)", 36, 36, "cell", aliases=("round cell", "blood cell", "leukocyte",
                                                                       "white blood cell", "suspension cell",
                                                                       "hsc", "lymphocyte"))
def _round_cell(p):
    """A plain round cell with its nucleus: the one to colour by kind and scatter in a scene. pose:
    {"receptors": [{"name", "color", "angle", "shape"}]} stands named receptors on it (see _liv_receptors)."""
    recs = _liv_receptors(p)
    if recs:
        _liv_draw_receptors(p, recs)
        _cell_body(p, _LIV_BODY, (50, 50, 19, 19))
        return _liv_receptor_names(p, recs)
    _cell_body(p, "M50,4 C76,4 96,24 96,50 C96,76 76,96 50,96 C24,96 4,76 4,50 C4,24 24,4 50,4 Z", (50, 50, 24, 24))


@glyph("disc", "cells", "Cell (plain disc)", 34, 34, "cell", aliases=("plain cell", "flat cell", "dot cell",
                                                                    "circle", "bead", "particle"))
def _disc(p):
    """A flat disc with no nucleus: a cell, a bead or a particle told apart by colour alone. pose:
    {"receptors": n, "receptor_color"} sets n small Y-shaped receptors round it; "receptors": [{"name",
    "color", "angle", "shape"}] stands named receptors on it (see _liv_receptors)."""
    recs = _liv_receptors(p)
    if recs:
        _liv_draw_receptors(p, recs)
        p.circ(50, 50, 37)
        return _liv_receptor_names(p, recs)
    n = _count(p.p.get("receptors"), 6)
    if n:
        _ys_round(p, 50, 50, 37, n, _receptor_color(p), turn=-90 + 180 / n)
        return p.circ(50, 50, 37)
    p.circ(50, 50, 46)


@glyph("neuron", "cells", "Neuron", 56, 34, "cell_3", aliases=("nerve cell", "neural cell", "neurone"))
def _neuron(p):
    c = p.tone(-.3) if p.st.fill != "none" else p.st.ink       # processes are thin: a darker tone keeps them seen
    for d in ("M24,44 C16,30 12,22 4,16", "M22,52 C12,56 6,62 2,72", "M28,40 C26,24 30,14 34,4",
              "M14,24 L6,26", "M30,16 L22,10"):
        p.stroke(d, c, w=p.st.line * 1.6)
    p.stroke("M36,50 C54,46 70,54 88,50", c, w=p.st.line * 1.8)
    for d in ("M88,50 L97,42", "M88,50 L98,52", "M88,50 L95,60"):
        p.stroke(d, c, w=p.st.line * 1.4)
    p.path("M14,46 C14,34 24,28 32,32 C40,36 42,50 38,58 C34,66 22,68 18,62 C15,58 14,52 14,46 Z")
    p.ell(28, 48, 6, 7, p.paint(_c(p, "nucleus")))


@glyph("epithelial_cell", "cells", "Epithelial cell", 20, 36, "cell", aliases=("columnar cell", "enterocyte"))
def _epi(p):
    """A columnar epithelial cell: its nucleus low, a brush border of microvilli on top (part "microvilli");
    drawn large, the Golgi over the nucleus, mitochondria and secretory vesicles under the apical membrane, a
    tight junction at each upper corner (part "junctions")."""
    p.space(50, 90)
    line = p.st.fill == "none"
    vill = p.part("microvilli", S.tone(p.color, -.045))
    n = 8 if p.rich else 4
    for i in range(n):
        x = 8 + 34 * (i + .5) / n
        _cell_tube(p, f"M{x:.1f},3 L{x:.1f},9", 2.6 if p.rich else 4.2, vill)
    body = "M3,14 C3,9 6,8 10,8 L40,8 C44,8 47,9 47,14 L47,83 C47,87 45,88 41,88 L9,88 C5,88 3,87 3,83 Z"
    _membraned(p, body, 25, 48, 22)
    if p.rich:
        cols = _org_cols(p)
        for x, y in ((13, 15), (21, 15), (29, 15), (37, 15), (17, 21), (33, 21)):
            p.circ(x, y, 2.3, p.solid(cols["vesicles"]))
        _mini_golgi(p, 25, 38, 22, 2.2, 90, cols["golgi"], cols["vesicles"])
        for x, y, d in ((11, 32, 80), (39, 33, 100), (11, 79, 90), (39, 78, 90)):
            _mini_mito(p, x, y, 11, 4.4, d, cols["mitochondria"])
        if not line:
            jn = p.part("junctions", S.tone(p.color, -.2, chroma=1.1))
            for x in (4.6, 45.4):
                p.path(_ell_path(x, 13, 1.3, 3), p.fill_only(jn))
    _cell_nucleus(p, 25, 63, 13, 15)


@glyph("epithelium", "organs", "Epithelium", 64, 30, "cell", aliases=("epithelial layer", "monolayer", "barrier"))
def _epithelium(p):
    for i in range(5):
        x = i * 20
        _cell_body(p, f"M{x + 1},12 C{x + 1},3 {x + 19},3 {x + 19},12 L{x + 19},96 L{x + 1},96 Z",
                   (x + 10, 72, 6, 11), nucleolus=False)


@glyph("fibroblast", "cells", "Fibroblast", 48, 20, "cell_2", aliases=("stromal cell", "mesenchymal cell", "caf"))
def _fibro(p):
    """A fibroblast: a spindle with an oval nucleus; drawn large, stress fibres along its length (part
    "fibres"), the ER round the nucleus and mitochondria out in its arms."""
    _long_rich(p)
    p.space(240, 100)
    body = ("M4,56 C30,50 60,30 96,22 C116,18 132,20 150,26 C176,34 206,34 236,30 C214,44 190,56 170,68 "
            "C150,80 126,84 100,80 C70,76 40,64 4,56 Z")
    _membraned(p, body, 120, 52, (110, 28))
    line = p.st.fill == "none"
    if p.rich:
        cols = _org_cols(p)
        if not line:
            fb = p.part("fibres", S.tone(p.color, -.1, chroma=1.05))
            for d in ("M24,56 C60,46 90,34 118,32 C150,30 180,38 222,34",
                      "M30,60 C70,62 100,70 130,70 C160,70 186,56 214,42", "M70,48 C100,40 140,44 190,44"):
                p.stroke(d, fb, w=_thin(p, .55))
        _mini_er(p, (120, 52, 20, 13), 3.3, 4.6, 4, 3.2, cols["er"], cols["ribosomes"], rows=2)
        _mini_golgi(p, 146, 64, 16, 2.6, 30, cols["golgi"], cols["vesicles"])
        for x, y, d in ((58, 52, -14), (84, 38, -20), (176, 46, -8), (202, 42, -12), (96, 72, 6)):
            _mini_mito(p, x, y, 15, 5.4, d, cols["mitochondria"])
    _cell_nucleus(p, 120, 52, 20, 13, turn=.2)


@glyph("rbc", "cells", "Red blood cell", 24, 18, "accent", aliases=("erythrocyte", "red cell"))
def _rbc(p):
    p.ell(50, 50, 48, 46)
    p.ell(50, 50, 26, 22, p.paint(p.tone(-.15)))


@glyph("platelet", "cells", "Platelet", 16, 10, "highlight", aliases=("thrombocyte",))
def _platelet(p):
    """A platelet: a small disc with its granules (part "granules"); drawn large, pale alpha granules and small
    dark dense granules, and the ring of microtubules under its rim (part "microtubules")."""
    p.space(160, 100)
    body = "M8,50 C8,20 50,8 86,10 C128,12 154,30 152,54 C150,80 112,94 72,92 C34,90 8,78 8,50 Z"
    _membraned(p, body, 80, 51, (72, 42))
    gran = p.part("granules", S.tone(p.st.color("kinase"), .1, chroma=.75))
    line = p.st.fill == "none"
    if p.rich:
        if not line:
            p.stroke(_scaled(body, 80, 51, .8), p.part("microtubules", S.tone(p.color, -.12)), w=_thin(p, .6),
                     dash=None)
        for x, y, r in ((52, 42, 9), (84, 34, 8), (110, 50, 9.5), (70, 64, 8.5), (100, 72, 7), (42, 62, 6.5)):
            p.circ(x, y, r, p.solid(gran))
        dense = S.tone(gran, -.22, chroma=1.2)
        for x, y in ((72, 46), (124, 60), (56, 78), (92, 56)):
            p.circ(x, y, 3.4, p.solid(dense))
    else:
        for x, y, r in ((60, 44, 11), (98, 58, 12)):
            p.circ(x, y, r, p.solid(gran))


@glyph("organoid", "cells", "Organoid", 40, 40, "cell", aliases=("spheroid", "embryoid body", "3d culture"))
def _organoid(p):
    k = []
    for i in range(14):
        a = i / 14 * 2 * math.pi
        k.append((50 + 36 * math.cos(a), 50 + 36 * math.sin(a)))
    memb = _cell_cols(p)[0]
    for x, y in k:
        if p.rich:
            _membraned(p, _ell_path(x, y, 13, 13), x, y, 13)
        else:
            p.circ(x, y, 13, p.solid(memb))
    for x, y in k:
        if p.rich:
            _cell_nucleus(p, 50 + (x - 50) * 1.04, 50 + (y - 50) * 1.04, 5.5, 5.5, chromatin=False)
        else:
            p.circ(50 + (x - 50) * 1.02, 50 + (y - 50) * 1.02, 5, p.paint(_c(p, "nucleus")))
    # the lumen: a pale wash of the cells' colour, not a hole in the page (part "lumen")
    lum = p.part("lumen", S.mix(p.color, p.st.bg, .55))
    p.circ(50, 50, 20, p.solid(lum))
    if p.rich and p.st.fill != "none":
        for i, (x, y) in enumerate(((44, 46), (56, 44), (52, 56), (42, 56), (60, 53))):
            p.circ(x, y, 1.6 + .4 * (i % 2), p.fill_only(S.tone(lum, -.08)))


def _stroke_col(p):
    """The colour of a part drawn as a bare stroke (a process, a tail): the outline colour of the style."""
    if p.st.fill == "none":
        return p.st.ink
    if p.st.outline == "ink":
        return p.st.edge or p.st.ink
    return S.darker(p.color, .3)


def _processes(p, cx, cy, arms, paint=None, sub=True):
    """Tapering processes from a cell body: arms = [(angle in degrees, length, base width, bend)]."""
    for a, ln, w0, bend in arms:
        r = math.radians(a)
        ux, uy = math.cos(r), math.sin(r)
        nx, ny = -uy, ux
        q = [(cx, cy), (cx + ux * ln * .35 + nx * bend, cy + uy * ln * .35 + ny * bend),
             (cx + ux * ln * .7 - nx * bend, cy + uy * ln * .7 - ny * bend), (cx + ux * ln, cy + uy * ln)]
        _ribbon(p, q, lambda t, w0=w0: w0 * (1 - .82 * t), paint, n=10)
        if sub:
            mx, my = cx + ux * ln * .55, cy + uy * ln * .55
            for sgn in (-1, 1):
                r2 = r + sgn * .7
                q2 = [(mx, my), (mx + math.cos(r2) * ln * .15, my + math.sin(r2) * ln * .15),
                      (mx + math.cos(r2) * ln * .3, my + math.sin(r2) * ln * .3),
                      (mx + math.cos(r2 + sgn * .25) * ln * .42, my + math.sin(r2 + sgn * .25) * ln * .42)]
                _ribbon(p, q2, lambda t, w0=w0: w0 * .36 * (1 - .8 * t), paint, n=6)


@glyph("astrocyte", "cells", "Astrocyte", 34, 34, "cell_2", aliases=("astroglia", "glia"))
def _astro(p):
    p.space(120, 120)
    arms = [(-95, 54, 11, 4), (-40, 50, 10, -4), (10, 54, 11, 4), (62, 50, 10, -3), (118, 54, 11, 4),
            (170, 50, 10, -4), (-150, 52, 10, 3)]
    _processes(p, 60, 60, arms, p.solid())
    p.circ(60, 60, 17, p.solid())
    p.circ(60, 60, 9, p.solid(_c(p, "nucleus")))


@glyph("microglia", "cells", "Microglia", 32, 32, "cell_3", aliases=("microglial cell",))
def _microglia(p):
    p.space(120, 120)
    c = _stroke_col(p)
    w = max(.6, p.st.line * 1.3)
    for a, ln in ((-100, 50), (-45, 46), (5, 50), (55, 46), (110, 50), (160, 46), (-150, 48)):
        r = math.radians(a)
        x1, y1 = 60 + math.cos(r) * ln * .55, 60 + math.sin(r) * ln * .55
        x2, y2 = 60 + math.cos(r + .12) * ln, 60 + math.sin(r + .12) * ln
        d = f"M60,60 L{x1:.1f},{y1:.1f} L{x2:.1f},{y2:.1f}"
        for sgn in (-1, 1):
            r2 = r + sgn * .8
            d += f" M{x1:.1f},{y1:.1f} L{x1 + math.cos(r2) * ln * .32:.1f},{y1 + math.sin(r2) * ln * .32:.1f}"
        r3 = r - .5
        d += f" M{x2:.1f},{y2:.1f} L{x2 + math.cos(r3) * 8:.1f},{y2 + math.sin(r3) * 8:.1f}"
        p.stroke(d, c, w=w)
    p.ell(60, 60, 14, 12, p.solid())
    p.ell(60, 60, 8, 7, p.solid(_c(p, "nucleus")))


@glyph("oligodendrocyte", "cells", "Oligodendrocyte", 44, 30, "cell", aliases=("myelin", "opc", "schwann cell"))
def _oligo(p):
    p.space(180, 124)
    c = _stroke_col(p)
    axon = _c(p, "cell_3")
    for y in (78, 104):
        p.stroke(f"M2,{y} L178,{y}", S.darker(axon, .2) if p.st.fill != "none" else p.st.ink, w=max(.8, p.sy(5)))
    for d in ("M90,28 C70,40 54,56 48,72", "M90,28 C106,44 122,58 130,72", "M90,28 C84,56 86,80 90,98"):
        p.stroke(d, c, w=max(.6, p.st.line * 1.4))
    for x, y in ((22, 70), (106, 70), (64, 96)):
        p.path(f"M{x + 8},{y} L{x + 44},{y} C{x + 54},{y} {x + 54},{y + 16} {x + 44},{y + 16} L{x + 8},{y + 16} "
               f"C{x - 2},{y + 16} {x - 2},{y} {x + 8},{y} Z", p.solid(S.lighter(p.color, .3)))
    p.circ(90, 26, 19, p.solid())
    p.circ(90, 26, 10, p.solid(_c(p, "nucleus")))


@glyph("hepatocyte", "cells", "Hepatocyte", 30, 28, "cell_2", aliases=("liver cell",))
def _hepatocyte(p):
    """A hepatocyte: a polygonal cell with two nuclei; drawn large, its rough ER, many mitochondria, glycogen
    rosettes (part "glycogen") and a lipid droplet (part "lipid")."""
    p.space(120, 112)
    body = ("M34,6 L86,6 C92,6 96,8 99,13 L116,50 C118,54 118,58 116,62 L99,99 C96,104 92,106 86,106 L34,106 "
            "C28,106 24,104 21,99 L4,62 C2,58 2,54 4,50 L21,13 C24,8 28,6 34,6 Z")
    _membraned(p, body, 60, 56, 52)
    if p.rich:
        cols = _org_cols(p)
        line = p.st.fill == "none"
        _mini_er(p, (46, 52, 13, 13), 3.6, 5.0, 3.2, 2.6, cols["er"], cols["ribosomes"], rows=2)
        _mini_er(p, (78, 62, 13, 13), .2, 1.5, 3.2, 2.6, cols["er"], cols["ribosomes"], rows=2)
        _mini_golgi(p, 64, 30, 15, 2.2, -70, cols["golgi"], cols["vesicles"])
        for x, y, d in ((26, 34, 60), (32, 82, -30), (62, 92, 10), (94, 38, 70), (100, 78, -60), (20, 58, 95),
                        (84, 90, 20)):
            _mini_mito(p, x, y, 11, 4.4, d, cols["mitochondria"])
        if not line:
            gly = p.part("glycogen", S.tone(p.color, -.12, chroma=1.1))
            for gx, gy in ((40, 24), (50, 80), (88, 24), (104, 60)):
                for j in range(5):
                    a = j / 5 * 2 * math.pi
                    p.dot(gx + 2.4 * math.cos(a), gy + 2.4 * math.sin(a), 1.2, gly)
        p.circ(34, 68, 5.5, p.solid(p.part("lipid", p.nat("#F2DE9B"))))
    for x, y in ((46, 52), (78, 62)):
        _cell_nucleus(p, x, y, 13, 13)


@glyph("adipocyte", "cells", "Adipocyte", 28, 28, "cell_2", aliases=("fat cell", "adipose", "white adipocyte"))
def _adipocyte(p):
    """An adipocyte: one large lipid droplet (part "lipid") fills it, the cytoplasm a thin rim with the nucleus
    squeezed flat against the membrane; drawn large, small mitochondria and droplets in the rim."""
    p.space(110, 110)
    _membraned(p, _ell_path(55, 55, 51, 51), 55, 55, 51)
    p.circ(52, 53, 41, p.solid(p.part("lipid", p.nat("#F7E5A6") if p.natural else S.lighter(p.color, .55))))
    if p.rich:
        cols = _org_cols(p)
        for x, y, d in ((30, 14, 160), (12, 66, 100), (70, 100, 10)):
            _mini_mito(p, x, y, 9, 3.6, d, cols["mitochondria"])
        for x, y in ((50, 100), (100, 30), (14, 40)):
            p.circ(x, y, 2.4, p.solid(p.part("lipid", p.nat("#F7E5A6"))))
    _cell_nucleus(p, 0, 0, 0, 0, path="M86,78 C94,70 100,58 100,46 C104,60 100,76 90,86 Z", nucleolus=False,
                  chromatin=False)


@glyph("cardiomyocyte", "cells", "Cardiomyocyte", 44, 17, "tissue", aliases=("myocyte", "heart muscle cell"))
def _cardiomyocyte(p):
    """A cardiomyocyte: a branched rod striped by its sarcomeres (part "sarcomeres"), stepped intercalated discs
    at its ends (part "discs"); drawn large, the A bands as darker stripes between Z lines, rows of mitochondria
    between the myofibrils, and two central nuclei."""
    _long_rich(p)
    p.space(220, 84)
    red = p.part("cytoplasm", p.nat("#D97F74"))
    line = p.st.fill == "none"
    body = "M14,14 L196,14 L196,36 L210,36 L210,70 L24,70 L24,48 L10,48 L10,18 C10,16 12,14 14,14 Z"
    _membraned(p, body, 110, 42, (100, 28), cyto=red)
    z = p.part("sarcomeres", S.tone(red, -.12, chroma=1.05))
    if p.rich and not line:
        for x in range(34, 190, 14):
            p.rect(x + 3, 18, 8, 48, r=0, paint=p.fill_only(S.tone(red, -.04)))
        cols = _org_cols(p)
        for y in (30, 54):
            for x in range(41, 190, 28):
                if abs(x - 110) > 26:
                    _mini_mito(p, x, y, 10, 3.6, 0, cols["mitochondria"])
    for x in range(34, 196, 14):
        if abs(x - 110) > 22 or not p.rich:
            p.stroke(f"M{x},17 L{x},67", z if not line else p.st.ink, w=_thin(p, .5))
    disc = p.part("discs", S.tone(red, -.2, chroma=1.1))
    if not line:
        p.stroke("M196,16 L196,36 L210,36 L210,68", disc, w=_thin(p, 1.1))
        p.stroke("M12,16 L12,48 L24,48 L24,68", disc, w=_thin(p, 1.1))
    if p.rich:
        _cell_nucleus(p, 96, 42, 12, 8)
        _cell_nucleus(p, 124, 42, 12, 8)
    else:
        _cell_nucleus(p, 110, 42, 20, 11)


@glyph("sperm", "cells", "Sperm", 34, 10, "cell", aliases=("spermatozoon", "male gamete"))
def _sperm(p):
    """A sperm cell: the head (its nucleus under the acrosome cap; parts "nucleus", "acrosome"), the midpiece
    wound with mitochondria (part "midpiece") and the flagellum (part "flagellum"); drawn large, the
    mitochondrial helix and the tail tapering to its end piece."""
    _long_rich(p)
    p.space(170, 50)
    line = p.st.fill == "none"
    tail = p.part("flagellum", _stroke_col(p))
    mid = p.part("midpiece", p.st.color("mitochondrion") if p.rich else S.darker(p.color, .15))
    wave = [(48, 25), (62, 10), (78, 40), (96, 25), (112, 10), (128, 40), (146, 25), (154, 18), (162, 22), (168, 26)]
    if p.rich:
        _ribbon(p, [(48, 25), (60, 14), (78, 38), (96, 25), (112, 12), (128, 38), (146, 25), (154, 19), (162, 22),
                    (168, 26)], lambda t: 4.2 * (1 - .8 * t), p.solid(tail), n=14)
    else:
        p.stroke("M40,25 C60,8 76,42 96,25 C112,10 128,40 146,25 C154,18 162,22 168,26", tail,
                 w=max(.6, p.st.line * 1.2))
    del wave
    p.path("M34,19 L50,20.5 C52,21 52,29 50,29.5 L34,31 Z", p.solid(mid))
    if p.rich and not line:
        for x in range(36, 50, 3):
            p.stroke(f"M{x},{19.6 + (x - 34) * .09:.1f} L{x + 2.4},{30.4 - (x - 34) * .09:.1f}",
                     S.tone(mid, -.16, chroma=1.1), w=_thin(p, .5))
    p.ell(20, 25, 18, 12, p.solid(p.part("membrane", p.color)))
    if p.rich:
        p.path("M6,20 C8,12 16,12 22,14 C16,16 12,20 11,25 C10,30 12,34 16,36 C10,36 6,32 6,28 Z",
               p.solid(p.part("acrosome", S.tone(p.color, .08, chroma=.7))))
    p.ell(17 if p.rich else 15, 25, 10 if p.rich else 9, 8, p.fill_only(_c(p, "nucleus")) if not line else
          p.solid(_c(p, "nucleus")))


@glyph("oocyte", "cells", "Oocyte", 30, 30, "cell_2", aliases=("egg", "zygote", "ovum"))
def _oocyte(p):
    """An oocyte inside its zona pellucida (part "zona"), a polar body in the space under it (part "polar
    body"), the large nucleus (germinal vesicle) with its nucleolus; drawn large, cortical granules under the
    membrane (part "granules") and organelles scattered through the ooplasm."""
    p.space(120, 120)
    p.circ(60, 60, 56, p.solid(p.part("zona", S.lighter(p.color, .55))))
    if p.rich and p.st.fill != "none":
        p.circ(60, 60, 50.5, p.fill_only(S.mix(p.part("zona", S.lighter(p.color, .55)), p.st.bg, .45)))
    _membraned(p, _ell_path(60, 62, 45, 45), 60, 62, 45)
    p.circ(60, 12, 7, p.solid(p.part("polar body", S.lighter(p.color, .2))))
    if p.rich:
        gran = p.part("granules", S.tone(p.color, -.12, chroma=1.1))
        for i in range(22):
            a = i / 22 * 2 * math.pi + .1
            p.circ(60 + 39.5 * math.cos(a), 62 + 39.5 * math.sin(a), 1.5, p.solid(gran))
        cols = _org_cols(p)
        for x, y, d in ((38, 44, 30), (44, 84, -40), (80, 86, 20), (34, 66, 90)):
            _mini_mito(p, x, y, 8, 3.2, d, cols["mitochondria"])
        for x, y in ((52, 38), (86, 44), (62, 90), (30, 54)):
            p.circ(x, y, 2.2, p.solid(cols["vesicles"]))
    _cell_nucleus(p, 64, 62, 15, 15)


@glyph("blastocyst", "cells", "Blastocyst", 30, 30, "cell_3", aliases=("blastula", "preimplantation embryo"))
def _blastocyst(p):
    """pose: {"irregular": true} draws it by hand (uneven cells, an outline that is not a true circle);
    {"layer": "thin"} draws the outer layer as one thin stretched layer round a large cavity instead of a ring
    of ovals; {"zona": "shaded"} a grey shaded zona (false: none)."""
    p.space(120, 120)
    if _liv_thin_layer(p):
        return _liv_blastocyst_thin(p, False)
    if _truthy(p.p.get("irregular")):
        return _embryo_irregular(p, "blastocyst")
    if _liv_zona_kind(p, True) == "shaded":
        _liv_zona_shaded(p, 57, 8)
    else:
        p.circ(60, 60, 57, p.solid(p.part("zona", S.lighter(p.color, .6))))
        p.circ(60, 60, 49, p.solid(p.st.bg if p.st.fill == "none" else
                                   p.part("blastocoel", S.lighter(p.color, .82))))
    _trophectoderm(p, 14, 41, 10.5, 6.5)
    _blastomeres(p, ((40, 48), (34, 64), (48, 72), (52, 56), (42, 82)), 10, _icm(p), nuclei=p.rich)


def _zona(p, r=57, t=6):
    """The zona pellucida: a pale ring that every pre-implantation stage is drawn inside (pose "zona":
    "shaded" draws it as a grey shaded ring with no ink line)."""
    if _liv_zona_kind(p, True) == "shaded":
        return _liv_zona_shaded(p, r, t)
    p.circ(60, 60, r, p.solid(p.part("zona", S.lighter(p.color, .72))))
    p.circ(60, 60, r - t, p.solid(p.st.bg if p.st.fill == "none" else
                                  p.part("perivitelline", S.lighter(p.color, .9))))


def _blastomeres(p, places, r, color=None, nuclei=True):
    """Cells of an early embryo (part "blastomeres" unless a lineage colour is given); drawn large, each inside
    its membrane band with a nucleolus in its nucleus."""
    col = color or p.part("blastomeres", S.lighter(p.color, .25))
    for x, y in places:
        if p.rich:
            _membraned(p, _ell_path(x, y, r, r), x, y, r, memb=S.tone(col, -.06), cyto=col)
        else:
            p.circ(x, y, r, p.solid(col))
        if nuclei:
            nc = p.part("nucleus", S.mix(p.st.color("nucleus"), p.st.bg, .2))
            p.circ(x + r * .12, y - r * .1, r * .3, p.solid(nc))
            if p.rich and p.st.fill != "none":
                p.circ(x + r * .18, y - r * .16, r * .09, p.fill_only(p.part("nucleolus", S.tone(nc, -.16))))


def _tint(p, role, t):
    """A paler tone of a role's colour, or exactly the colour the pose gives that role (an older part name)."""
    return p.part(role, None) or S.lighter(p.st.color(role), t)


def _icm(p, key="inner"):
    """The inner cell mass's colour: pose "inner" (or "epi"), else the part "inner cell mass"."""
    v = p.p.get(key)
    if isinstance(v, str) and v:
        return S.resolve_color(v, p.st, "cell_2")
    return p.part("epiblast" if key == "epi" else "inner cell mass", _c(p, "cell_2"))


@glyph("zygote", "cells", "Zygote", 30, 30, "cell_3", aliases=("fertilised egg", "fertilized egg", "one-cell embryo",
                                                                "1-cell embryo", "pronuclear stage"))
def _zygote(p):
    p.space(120, 120)
    _zona(p)
    col = p.part("cytoplasm", S.lighter(p.color, .25))
    _membraned(p, _ell_path(60, 60, 44, 44), 60, 60, 44, memb=S.tone(col, -.06, chroma=1.1), cyto=col)
    nc = p.part("nucleus", S.mix(p.st.color("nucleus"), p.st.bg, .2))
    for x in (48, 72):                                   # the two pronuclei
        p.circ(x, 60, 10, p.solid(nc))
        if p.rich and p.st.fill != "none":
            for dx, dy in ((-2.5, -2), (2.6, 2.4)):
                p.circ(x + dx, 60 + dy, 2.2, p.fill_only(p.part("nucleolus", S.tone(nc, -.16))))
    p.circ(96, 24, 6, p.solid(p.part("polar body", col)))  # a polar body


@glyph("two_cell", "cells", "Two-cell embryo", 30, 30, "cell_3", aliases=("2-cell embryo", "2-cell", "two-cell",
                                                                           "cleavage stage"))
def _two_cell(p):
    p.space(120, 120)
    _zona(p)
    _blastomeres(p, ((38, 60), (82, 60)), 24)


@glyph("four_cell", "cells", "Four-cell embryo", 30, 30, "cell_3", aliases=("4-cell embryo", "4-cell", "four-cell"))
def _four_cell(p):
    p.space(120, 120)
    _zona(p)
    _blastomeres(p, ((40, 42), (80, 42), (40, 80), (80, 80)), 20)


@glyph("eight_cell", "cells", "Eight-cell embryo", 30, 30, "cell_3", aliases=("8-cell embryo", "8-cell", "eight-cell"))
def _eight_cell(p):
    """pose: {"irregular": true} draws it by hand: uneven cells inside an outline that is not a true circle."""
    p.space(120, 120)
    if _truthy(p.p.get("irregular")):
        return _embryo_irregular(p, "eight")
    _zona(p)
    _blastomeres(p, ((36, 34), (64, 28), (88, 44), (30, 62), (90, 74), (40, 88), (68, 92)), 15)
    _blastomeres(p, ((60, 60),), 16)


@glyph("morula", "cells", "Morula", 30, 30, "cell_3", aliases=("compacted embryo", "16-cell embryo", "16-cell",
                                                               "compaction"))
def _morula(p):
    """A compacted ball: outer cells in the element's colour, inner cells in a second colour. pose:
    {"irregular": true} draws it by hand: uneven cells inside an outline that is not a true circle."""
    p.space(120, 120)
    if _truthy(p.p.get("irregular")):
        return _embryo_irregular(p, "morula")
    _zona(p)
    _blastomeres(p, [(60 + 33 * math.cos(i / 10 * 2 * math.pi + .2), 60 + 33 * math.sin(i / 10 * 2 * math.pi + .2))
                     for i in range(10)], 12.5, p.part("outer cells", p.part("blastomeres", S.lighter(p.color, .25))),
                 nuclei=p.rich)
    _blastomeres(p, ((48, 50), (72, 52), (58, 72), (62, 40)), 12.5, _icm(p), nuclei=False)


def _trophectoderm(p, n, r, rx, ry):
    """The ring of flattened trophectoderm cells (part "trophectoderm"); drawn large, each with its nucleus."""
    col = p.part("trophectoderm", p.color)
    nc = p.part("nucleus", S.mix(p.st.color("nucleus"), p.st.bg, .2))
    for i in range(n):
        a = i / n * 2 * math.pi
        x, y = 60 + r * math.cos(a), 60 + r * math.sin(a)
        p.out.append(f'<ellipse cx="{f(p.X(x))}" cy="{f(p.Y(y))}" rx="{f(p.sx(rx))}" ry="{f(p.sy(ry))}" '
                     f'transform="rotate({math.degrees(a) + 90:.1f} {f(p.X(x))} {f(p.Y(y))})" {p.solid(col)}/>')
        if p.rich and ry > 4:
            p.out.append(f'<ellipse cx="{f(p.X(x))}" cy="{f(p.Y(y))}" rx="{f(p.sx(rx * .42))}" '
                         f'ry="{f(p.sy(ry * .45))}" transform="rotate({math.degrees(a) + 90:.1f} {f(p.X(x))} '
                         f'{f(p.Y(y))})" {p.fill_only(nc)}/>')


@glyph("early_blastocyst", "cells", "Early blastocyst", 30, 30, "cell_3",
       aliases=("cavitating embryo", "32-cell embryo", "b1 blastocyst", "b2 blastocyst"))
def _early_blastocyst(p):
    """A small cavity opening beside a large inner cell mass, inside a thick trophectoderm. pose:
    {"irregular": true} draws it by hand (uneven cells, an outline that is not a true circle)."""
    p.space(120, 120)
    if _truthy(p.p.get("irregular")):
        return _embryo_irregular(p, "early")
    _zona(p)
    p.circ(60, 60, 49, p.solid(p.st.bg if p.st.fill == "none" else p.part("blastocoel", S.lighter(p.color, .82))))
    _trophectoderm(p, 12, 40, 12, 8.5)
    _blastomeres(p, ((44, 44), (62, 40), (40, 62), (58, 58), (48, 78), (66, 72), (76, 54)), 10.5,
                 _icm(p), nuclei=p.rich)


@glyph("late_blastocyst", "cells", "Late blastocyst", 32, 32, "cell_3",
       aliases=("expanded blastocyst", "hatching blastocyst", "b6 blastocyst", "e4.5 blastocyst"))
def _late_blastocyst(p):
    """Expanded: a thin trophectoderm round a large cavity; the inner cell mass at one pole, the epiblast in a
    second colour under a one-cell layer of primitive endoderm in a third. pose: {"irregular": true} draws it
    by hand (uneven cells, an outline that is not a true circle); {"layer": "thin"} draws the trophectoderm as
    one thin stretched layer, a little thicker where a nucleus lies, not as a ring of ovals; {"zona": "shaded"}
    sets it inside a grey shaded zona (true: a plain one; "faint": a barely-there halo); {"layer": "patchy"}
    draws the layer as a hairline wall with uneven thick patches along it; {"tall": true | 1.0-1.4} draws the
    thin or patchy embryo taller than wide."""
    p.space(120, 120)
    if _liv_thin_layer(p) or _liv_zona_kind(p, False):
        return _liv_blastocyst_thin(p, True)
    if _truthy(p.p.get("irregular")):
        return _embryo_irregular(p, "late")
    p.circ(60, 60, 58, p.solid(p.st.bg if p.st.fill == "none" else p.part("blastocoel", S.lighter(p.color, .86))))
    _trophectoderm(p, 18, 53, 9.5, 4.6)
    _blastomeres(p, ((44, 96), (58, 100), (72, 97), (50, 106), (66, 106)), 8.5,
                 _icm(p, "epi") if p.p.get("epi") else _icm(p), nuclei=p.rich)
    pre = p.p.get("pre")
    _blastomeres(p, ((36, 86), (48, 84), (60, 86), (72, 85), (83, 88)), 6.8,
                 S.resolve_color(pre, p.st, "accent_2") if isinstance(pre, str) and pre else
                 p.part("primitive endoderm", _c(p, "accent_2")), nuclei=False)



def _embryo_irregular(p, stage):
    """The pre-implantation stages as drawn by hand: every cell its own size and a little out of round, the
    outline not a true circle. The lineage colours are those of the regular drawings (pose inner, epi, pre)."""
    line = p.st.fill == "none"
    outer = S.lighter(p.color, .25)
    inner = _pc(p, "inner", "cell_2")
    hollow = p.solid(p.st.bg if line else S.lighter(p.color, .86))

    def out_r(a):
        """How far the outline lies from the middle in the direction a: near a circle, not one."""
        return 1 + .035 * math.sin(2 * a + .6) + .024 * math.sin(3 * a + 2.1)

    def outline(r):
        pts = [(60 + r * out_r(a) * math.cos(a), 60 + r * out_r(a) * math.sin(a))
               for a in (i / 18 * 2 * math.pi for i in range(18))]
        return _segs_path(pts[0], _smooth(pts))

    def ring(n, r, rx, ry, k0, paint, a0=0.0, spread=.3):
        """n flattened cells along the (uneven) outline at radius r."""
        for i in range(n):
            a = a0 + (i + (_uneven(i * 3 + k0, 1) - 1) * spread * 4) / n * 2 * math.pi
            rr = r * out_r(a) * _uneven(i * 2 + k0 + 1, .12)
            p.path(_blob_path(60 + rr * math.cos(a), 60 + rr * math.sin(a), rx * _uneven(i * 7 + k0, 2.4), k=i + k0,
                              n=6, amp=.7, ry=ry * _uneven(i * 4 + k0 + 2, 2.2), turn=a + math.pi / 2), paint)

    def cells(places, color, k0=0):
        for i, (x, y, r) in enumerate(places):
            p.path(_blob_path(x, y, r, k=i + k0, n=6, amp=1.1), p.solid(color))

    if stage == "late":
        p.path(outline(57.5), hollow)
        ring(17, 52.5, 9.6, 4.4, 3, p.solid())
        epi = _pc(p, "epi", "cell_2") if p.p.get("epi") else inner
        cells(((43, 97, 8.6), (57, 101, 9.6), (72, 97, 7.8), (50, 107, 7.4), (65, 107, 8.8)), epi)
        cells(((35, 87, 6.4), (46, 84, 7.6), (58, 86, 6.2), (70, 84, 7.4), (82, 88, 6.0)), _pc(p, "pre", "accent_2"),
              4)
        return
    if _liv_zona_kind(p, True) == "shaded":
        _liv_zona_shaded(p, 56, 5.5, outline(56), outline(50.5))
    else:
        p.path(outline(56), p.solid(S.lighter(p.color, .72)))
        p.path(outline(50.5), p.solid(p.st.bg if line else S.lighter(p.color, .9)))
    if stage == "eight":
        cells(((37, 35, 15.5), (64, 29, 13.5), (87, 46, 16), (31, 63, 14), (89, 75, 13.5), (41, 87, 15.5),
               (68, 91, 13), (60, 60, 16.5)), outer)
    elif stage == "morula":
        ring(9, 32, 13.4, 12, 1, p.solid(outer), a0=.2, spread=.5)
        cells(((48, 51, 14), (71, 54, 11), (58, 73, 12.5), (63, 38, 9.5)), inner, 2)
    elif stage == "early":
        ring(12, 40.5, 12.5, 7.6, 5, p.solid(), spread=.4)
        cells(((43, 45, 11.5), (62, 40, 9.5), (40, 63, 10), (58, 58, 12), (48, 79, 9.5), (66, 73, 11),
               (77, 54, 8.5)), inner, 1)
    else:                                    # a blastocyst: a cavity, an inner cell mass at one side
        ring(14, 42, 11, 6.2, 2, p.solid())
        cells(((40, 48, 10.5), (34, 65, 9), (48, 72, 11.5), (52, 56, 9), (42, 83, 8.5)), _c(p, "cell_2"), 3)



# ---- after implantation: the egg cylinder, the gastrula and the head-fold stage, each as its mid-section
def _cup(p, x0, x1, y0, y1, paint):
    """A cylinder closed round at the bottom, flatter at the top (the conceptus in section)."""
    m, r = (x0 + x1) / 2, (x1 - x0) / 2
    p.path(f"M{x0},{y0 + r * .7} C{x0},{y0 + r * .1} {m - r * .6},{y0} {m},{y0} "
           f"C{m + r * .6},{y0} {x1},{y0 + r * .1} {x1},{y0 + r * .7} L{x1},{y1 - r} "
           f"C{x1},{y1 - r * .45} {m + r * .55},{y1} {m},{y1} C{m - r * .55},{y1} {x0},{y1 - r * .45} {x0},{y1 - r} Z",
           paint)


@glyph("egg_cylinder", "cells", "Egg cylinder (E5.5-E6.5)", 22, 34, "cell_3",
       aliases=("egg cylinder", "e5.5 embryo", "e5.0 embryo", "e6.0 embryo", "e6.5 embryo", "post-implantation embryo",
                "pre-streak embryo", "epiblast cup"))
def _egg_cylinder(p):
    """Visceral endoderm round a cylinder: extra-embryonic ectoderm above, the epiblast cup below, one narrow
    cavity through both, the ectoplacental cone as a cap. pose: {"palette": "soft"} draws it in a second
    palette: a green outline (the endoderm), pink above, blue below, a white keyhole cavity, a waist between the
    two halves ("colors": [pink, blue, green, purple] changes them)."""
    p.space(100, 156)
    if _liv_soft(p):
        return _liv_egg_cylinder_soft(p)
    line = p.st.fill == "none"
    p.path("M26,34 C28,8 72,8 74,34 C66,40 34,40 26,34 Z",
           p.solid(p.part("ectoplacental cone", _tint(p, "tissue", .25))))
    _cup(p, 18, 82, 26, 150, p.solid(p.part("visceral endoderm", S.lighter(p.color, .45))))
    _cup(p, 25, 75, 33, 143, p.solid(p.part("epiblast", _c(p, "accent_2"))))
    p.path("M25,88 L75,88 L75,60 C75,40 62,33 50,33 C38,33 25,40 25,60 Z",
           p.solid(p.part("extraembryonic ectoderm", _tint(p, "cell_2", .1))))
    _cup(p, 42, 58, 52, 128, p.solid(p.st.bg if line else p.part("cavity", S.lighter(p.color, .92))))


@glyph("gastrula", "cells", "Gastrula (E7.5)", 28, 36, "cell_3",
       aliases=("gastrulating embryo", "e7.0 embryo", "e7.5 embryo", "primitive streak stage", "mid-streak embryo",
                "late-streak embryo", "gastruloid stage"))
def _gastrula(p):
    """Wider, with three cavities one over another and the mesoderm as a wing between epiblast and endoderm on
    the streak side. pose: {"palette": "soft"}: green outline, a pink cap, a blue cup with a purple wing of
    mesoderm, white cavities."""
    p.space(120, 156)
    if _liv_soft(p):
        return _liv_gastrula_soft(p)
    line = p.st.fill == "none"
    hollow = p.solid(p.st.bg if line else p.part("cavity", S.lighter(p.color, .92)))
    p.path("M36,30 C38,6 82,6 84,30 C76,36 44,36 36,30 Z",
           p.solid(p.part("ectoplacental cone", _tint(p, "tissue", .25))))
    _cup(p, 12, 108, 22, 152, p.solid(p.part("visceral endoderm", S.lighter(p.color, .45))))
    _cup(p, 19, 101, 29, 145, p.solid(p.part("extraembryonic ectoderm", _tint(p, "cell_2", .1))))
    # the epiblast cup, with the mesoderm spreading up its posterior side
    p.path("M19,92 L101,92 L101,104 C101,128 82,145 60,145 C38,145 19,128 19,104 Z",
           p.solid(p.part("epiblast", _c(p, "accent_2"))))
    p.path("M101,66 C96,84 94,104 86,120 C80,131 70,138 60,139 C74,131 82,116 84,98 C85,86 88,74 91,64 Z",
           p.solid(p.part("mesoderm", _c(p, "inhibit"))))
    p.ell(60, 47, 24, 9, hollow)                       # ectoplacental cavity
    p.path("M30,62 L90,62 C92,72 90,82 86,88 L34,88 C30,82 28,72 30,62 Z", hollow)     # exocoelom
    p.path("M34,96 L82,96 C82,116 72,130 58,130 C44,130 34,116 34,96 Z", hollow)       # amniotic cavity


@glyph("headfold_embryo", "cells", "Head-fold embryo (E8.0)", 34, 34, "cell_3",
       aliases=("head fold stage", "headfold", "e8.0 embryo", "e8.25 embryo", "early somite embryo",
                "neural plate stage", "early organogenesis embryo"))
def _headfold_embryo(p):
    """Inside the yolk sac: the embryo as a deep U, two head folds at one end, a heart bulge under them, somite
    blocks along the trunk and the allantois reaching up from the tail end. pose: {"palette": "soft"}: a green
    outline with a pink cone on top, the embryo in blue, heart and allantois in purple."""
    if p.p and _a8_embryo_form(p):                  # pose "form": "upright" (E8.0) | "turned" (E8.5)
        return
    p.space(140, 140)
    if _liv_soft(p):
        return _liv_headfold_soft(p)
    line = p.st.fill == "none"
    p.circ(70, 70, 66, p.solid(p.part("yolk sac", S.lighter(p.color, .5))))
    p.circ(70, 70, 59, p.solid(p.st.bg if line else p.part("cavity", S.lighter(p.color, .92))))
    body = p.part("embryo", _c(p, "accent_2"))
    p.path("M30,40 C22,48 22,64 30,72 C34,92 50,108 72,108 C94,108 110,94 112,74 C113,66 108,60 102,62 "
           "C98,64 98,70 98,76 C96,88 86,95 72,95 C58,95 46,86 44,72 C50,62 50,48 42,40 C39,36 33,36 30,40 Z",
           p.solid(body))
    p.path("M30,40 C24,30 34,22 42,28 C48,33 48,40 42,40 C39,36 33,36 30,40 Z",
           p.solid(p.part("head folds", S.lighter(body, .3))))
    p.ell(52, 70, 9, 8, p.solid(p.part("heart", _c(p, "inhibit"))))                     # heart
    for x, y in ((60, 101), (72, 102), (84, 100), (95, 94)):                              # somites
        p.rect(x - 4, y - 5, 8, 8, r=1.5, paint=p.solid(p.part("somites", _tint(p, "cell_2", .1))))
    p.path("M104,62 C108,50 102,38 92,36 C88,36 86,40 90,44 C96,48 98,56 98,64 Z",
           p.solid(p.part("allantois", _tint(p, "tissue", .25))))                # allantois


# ================================================================== immune cells
# One family: every immune cell is a round body with the same membrane band (the cell kit above) and its nucleus
# drawn by the same rule (flat, with chromatin and a nucleolus when large). They are told apart at any size by
# their outline and one feature: the T cell's Y-shaped receptors, the B cell's knobbed ones, the NK cell's large
# granules, the monocyte's kidney nucleus and ruffled edge, the neutrophil's lobed nucleus, the eosinophil's two
# lobes and red granules, the mast cell packed with dark granules, the plasma cell's oval body and eccentric
# nucleus, the macrophage's pseudopods.
_IMM_R = 37.0


def _imm_body(p, r=_IMM_R, path=None, cx=50, cy=50):
    _membraned(p, path or _ell_path(cx, cy, r, r), cx, cy, r)


def _imm_nucleus(p, cx, cy, rx, ry=None, path=None, lobes=None, turn=0.0):
    """The family's nucleus: a disc, a path (a kidney) or lobes joined by thin bridges ([(x, y, r)], drawn as one
    shape); chromatin and a nucleolus only when drawn large."""
    ry = ry or rx
    if lobes:
        col = _c(p, "nucleus")
        shapes = [("p", _blob_path(x, y, r, k=i, n=6, amp=.8)) for i, (x, y, r) in enumerate(lobes)]
        for i in range(len(lobes) - 1):
            (x0, y0, r0), (x1, y1, r1) = lobes[i], lobes[i + 1]
            shapes.append(("t", f"M{x0:.1f},{y0:.1f} L{x1:.1f},{y1:.1f}", min(r0, r1) * .5))
        _cell_union(p, shapes, col)
        if p.rich and p.st.fill != "none":
            ch = p.part("chromatin", S.tone(col, -.055, chroma=1.08))
            for i, (x, y, r) in enumerate(lobes):
                p.path(_blob_path(x - r * .2, y + r * .25, r * .3, k=i, n=5, amp=2), p.fill_only(ch))
        return
    _cell_nucleus(p, cx, cy, rx, ry, path=path, nucleolus=p.rich, chromatin=True, turn=turn)


def _imm_granules(p, places, r, col, core=False):
    line = p.st.fill == "none"
    for i, (x, y) in enumerate(places):
        rr = r * (1 + .18 * ((i * 7) % 3 - 1))
        p.circ(x, y, rr, p.solid(col))
        if core and not line:
            p.circ(x + rr * .12, y + rr * .1, rr * .45, p.fill_only(S.tone(col, -.14, chroma=1.1)))


def _ring_spots(n, r, cx=50, cy=50, a0=0.0, jitter=0.0):
    return [(cx + r * (1 + jitter * (_uneven(i * 3) - 1) * 6) * math.cos(a0 + i / n * 2 * math.pi),
             cy + r * (1 + jitter * (_uneven(i * 3) - 1) * 6) * math.sin(a0 + i / n * 2 * math.pi)) for i in range(n)]


def _fill_spots(n, rx, ry, cx=50, cy=50, avoid=None, seed=0):
    """n spots scattered evenly through an ellipse (a Fibonacci spiral), outside the ellipse avoid."""
    out = []
    i = 0
    while len(out) < n and i < n * 4:
        t = (i + .5) / (n * 1.6)
        a = i * 2.39996 + seed
        x, y = cx + rx * math.sqrt(t) * math.cos(a), cy + ry * math.sqrt(t) * math.sin(a)
        i += 1
        if t > 1:
            break
        if avoid:
            ax, ay, arx, ary = avoid
            if ((x - ax) / arx) ** 2 + ((y - ay) / ary) ** 2 < 1:
                continue
        out.append((x, y))
    return out


def _imm_receptors(p, kind, angles):
    """Receptors standing on the membrane: "y" a T cell's thin forked TCR; "knob" a B cell's BCR (a knob on a
    stalk, drawn large as a small antibody)."""
    col = _c(p, "receptor")
    line = col if p.st.fill != "none" else p.st.ink
    R = _IMM_R + 1
    w = max(.55, p.st.line * (1.5 if not p.rich else 1.0))
    for a in angles:
        r = math.radians(a)
        dx, dy = math.cos(r), math.sin(r)
        x, y = 50 + R * dx, 50 + R * dy
        if kind == "y":
            m = 6.5 if not p.rich else 5.5
            mx, my = x + dx * m, y + dy * m
            t = 4.6 if not p.rich else 3.6
            p.stroke(f"M{x:.1f},{y:.1f} L{mx:.1f},{my:.1f} M{mx:.1f},{my:.1f} L{mx + dx * t - dy * t:.1f},"
                     f"{my + dy * t + dx * t:.1f} M{mx:.1f},{my:.1f} L{mx + dx * t + dy * t:.1f},"
                     f"{my + dy * t - dx * t:.1f}", line, w=w)
        elif p.rich:                        # a membrane antibody: a stem and two paddle-shaped arms
            mx, my = x + dx * 5, y + dy * 5
            p.stroke(f"M{x:.1f},{y:.1f} L{mx:.1f},{my:.1f}", line, w=w * 1.5)
            for sgn in (-1, 1):
                ux, uy = dx * .7 - sgn * dy * .72, dy * .7 + sgn * dx * .72
                p.path(_xf(_ell_path(0, 0, 2.9, 1.45), mx + ux * 3.1, my + uy * 3.1, math.degrees(math.atan2(uy, ux))),
                       p.solid(S.tone(col, .08, chroma=.9)))
        else:
            p.stroke(f"M{x:.1f},{y:.1f} L{x + dx * 4:.1f},{y + dy * 4:.1f}", line, w=w)
            p.circ(x + dx * 6.5, y + dy * 6.5, 3.8, p.solid(col))


def _lymph(p, mark):
    """pose: {"receptors": n, "receptor_color"} sets n small Y-shaped receptors evenly round the cell in place
    of its three marks; "receptors": [{"name": "KIT", "color": "#3A8FD0", "angle": 40, "shape": "y"}] stands
    named receptors on the cell, each at its own angle (see _liv_receptors)."""
    recs = _liv_receptors(p)
    if recs:
        _liv_draw_receptors(p, recs)
        _membraned(p, _LIV_BODY, 50, 50, 37)
        _imm_nucleus(p, 52, 52, 26)
        return _liv_receptor_names(p, recs)
    n = _count(p.p.get("receptors"), 6)
    if n:
        _ys_round(p, 50, 50, 37, n, _receptor_color(p), turn=-90 + 180 / n)
        _membraned(p, _LIV_BODY, 50, 50, 37)
        return _imm_nucleus(p, 52, 52, 26)
    _imm_receptors(p, mark, (-126, -69, -11) if not p.rich else (-150, -105, -60, -15, 30, 75, 120, 165, 210))
    _imm_body(p)
    _cell_organelles(p, (50, 50, 33, 33), (52, 52, 25, 25), turn=150, mito=2, ves=2, golgi=False, rows=1)
    _imm_nucleus(p, 52, 52, 25)


@glyph("t_cell", "immune", "T cell", 34, 34, "cell", aliases=("t lymphocyte", "cd4", "cd8", "treg", "car t"))
def _tcell(p):
    """A T cell: a small round lymphocyte, a large nucleus in scant cytoplasm, Y-shaped T cell receptors on its
    surface (part "receptor"): three small, a ring of them drawn large."""
    _lymph(p, "y")


@glyph("b_cell", "immune", "B cell", 34, 34, "cell_3", aliases=("b lymphocyte",))
def _bcell(p):
    """A B cell: the lymphocyte's body and nucleus, B cell receptors as knobs on stalks (part "receptor"), drawn
    large as small membrane antibodies."""
    _lymph(p, "dot")


@glyph("nk_cell", "immune", "NK cell", 34, 34, "cell_2", aliases=("natural killer",))
def _nk(p):
    """An NK cell: a large granular lymphocyte, its nucleus pushed to one side by large cytotoxic granules (part
    "granules"; drawn large, each with a dense core)."""
    _imm_body(p, 42)
    gran = p.part("granules", _c(p, "accent"))
    _cell_organelles(p, (50, 50, 37, 37), (42, 53, 23, 24), turn=-10, mito=3, ves=0, golgi=True, er=False)
    _imm_nucleus(p, 42, 53, 23, 24, path="M28,34 C36,26 52,26 60,32 C66,37 64,44 58,48 C56,52 58,58 62,62 "
                 "C66,70 58,78 46,78 C30,78 20,66 20,54 C20,45 23,38 28,34 Z")
    places = ((74, 34), (78, 58), (66, 74)) if not p.rich else ((70, 30), (80, 44), (82, 60), (72, 72), (60, 82),
                                                              (68, 46), (70, 60))
    _imm_granules(p, places, 6 if not p.rich else 4.6, gran, core=True)


@glyph("macrophage", "immune", "Macrophage", 50, 40, "cell_2", aliases=("kupffer cell", "tam"))
def _macro(p):
    """A macrophage: a large cell reaching out in pseudopods, a kidney-shaped nucleus; drawn large, phagosomes
    with engulfed particles (part "phagosomes", their cargo part "cargo"), lysosomes (part "lysosomes"),
    mitochondria and vesicles."""
    body = ("M20,30 C10,18 22,6 34,14 C42,4 60,2 66,14 C78,6 96,14 90,30 C100,40 96,56 86,60 C96,74 84,92 70,84 "
            "C62,98 40,98 34,86 C20,94 4,82 12,68 C0,60 2,40 20,30 Z")
    _membraned(p, body, 50, 50, 40)
    if p.rich:
        line = p.st.fill == "none"
        cols = _org_cols(p)
        ph = p.part("phagosomes", S.tone(p.color, .1, chroma=.6))
        cargo = p.part("cargo", p.st.color("pathogen"))
        for x, y, r, a in ((72, 44, 9, 20), (30, 64, 7.5, -30)):
            p.circ(x, y, r, p.solid(ph))
            p.path(_xf("M-5,-1.8 L5,-1.8 C7.4,-1.8 7.4,1.8 5,1.8 L-5,1.8 C-7.4,1.8 -7.4,-1.8 -5,-1.8 Z", x, y, a)
                   if r > 8 else _xf(_ell_path(0, 0, 3.6, 3), x, y, a), p.solid(cargo))
        lys = p.part("lysosomes", S.tone(p.st.color("accent"), .05, chroma=.8))
        for x, y in ((62, 72), (24, 44), (76, 66), (58, 22), (40, 78)):
            p.circ(x, y, 2.6, p.solid(lys))
        for x, y, d in ((30, 30, 40), (70, 24, -20), (48, 82, 10)):
            _mini_mito(p, x, y, 10, 4, d, cols["mitochondria"])
        for x, y in ((18, 56), (84, 52), (80, 32)):
            p.circ(x, y, 2, p.solid(cols["vesicles"]))
        del line
    _imm_nucleus(p, 50, 52, 14, path="M36,48 C36,36 52,32 60,40 C66,46 62,52 58,54 C64,58 64,68 54,70 "
                 "C42,72 36,60 36,48 Z")


@glyph("dendritic_cell", "immune", "Dendritic cell", 50, 44, "cell_3", aliases=("dc", "antigen presenting cell", "apc"))
def _dc(p):
    p.path("M40,36 L18,4 L46,30 L60,2 L58,32 L94,14 L66,42 L98,58 L64,58 L80,96 L52,64 L30,98 L36,62 L2,72 "
           "L30,50 L2,30 Z")
    p.ell(48, 48, 12, 11, p.paint(_c(p, "nucleus")))


@glyph("neutrophil", "immune", "Neutrophil", 34, 34, "cell", aliases=("granulocyte", "pmn"))
def _neut(p):
    """A neutrophil: a round granulocyte with a nucleus of three to five lobes joined by thin strands and fine
    pale granules through its cytoplasm (part "granules")."""
    _imm_body(p, 42)
    gran = p.part("granules", S.tone(p.color, -.12, chroma=.9))
    lobes = ((32, 44, 11), (48, 34, 10), (64, 44, 11), (58, 64, 10.5)) if not p.rich else \
        ((30, 50, 9.5), (40, 33, 9), (58, 32, 9.5), (68, 50, 9.5), (54, 66, 9))
    if p.rich:
        cols = _org_cols(p)
        for x, y, d in ((30, 70, 40), (74, 28, -30)):
            _mini_mito(p, x, y, 9, 3.6, d, cols["mitochondria"])
        spots = _fill_spots(34, 35, 35, seed=.4)
        _imm_granules(p, [q for q in spots if all(math.hypot(q[0] - x, q[1] - y) > r + 2.5 for x, y, r in lobes)],
                      1.6, gran)
    else:
        _imm_granules(p, ((24, 30), (76, 32), (28, 72), (74, 76), (60, 22)), 3, gran)
    _imm_nucleus(p, 0, 0, 0, lobes=lobes)


@glyph("fdc", "immune", "Follicular dendritic cell", 44, 40, "cell_2", aliases=("follicular dendritic cell",
                                                                                "stromal cell network"))
def _fdc(p):
    """A soft, uneven body with long arms that wave, a bead of antigen at each tip (pose: "arms" 3-8,
    "antigen" false for bare tips, "nucleus" false for a plain body, "uneven" true for thick finger-like arms
    of clearly different lengths, "dots" "plain" for small plain dots on plain rounded ends, no bead)."""
    p.space(132, 120)
    try:
        n = max(3, min(8, int(p.p.get("arms", 6))))
    except (TypeError, ValueError):
        n = 6
    off = (4, -7, 6, -3, 8, -6, 2, -8)              # each arm a little off its even place, longer or shorter,
    lens = (52, 42, 55, 44, 50, 40, 54, 45)         # bent one way or the other
    bends = (9, -11, 8, -8, 11, -9, 10, -10)
    uneven = _truthy(p.p.get("uneven"))
    body = p.part("cytoplasm", p.color)
    if uneven:
        lens = (58, 33, 50, 62, 30, 54, 38, 46)
    tips = []
    for i in range(n):
        r = math.radians(-80 + 360 * i / n + off[i])
        ux, uy = math.cos(r), math.sin(r)
        ln, bend = lens[i], bends[i]
        if uneven:                                  # (a long arm stops short of the edge of the box)
            ln = min(ln, 58 / max(abs(ux), .01), 52 / max(abs(uy), .01))
        q = [(66, 60), (66 + ux * ln * .35 - uy * bend, 60 + uy * ln * .35 + ux * bend),
             (66 + ux * ln * .7 + uy * bend * .8, 60 + uy * ln * .7 - ux * bend * .8),
             (66 + ux * ln, 60 + uy * ln)]
        _ribbon(p, q, (lambda t: 15 - 3.5 * t) if uneven else (lambda t: 15 * (1 - .5 * t)), p.solid(body), n=12)
        if _b7_plain_dots(p):                       # a plain rounded end, no bead: the arm's own width, no line
            p.circ(q[3][0], q[3][1], 5.85 if uneven else 3.9, p.solid(body))                   # across the arm
            _ribbon(p, q, (lambda t: 14 - 3.5 * t) if uneven else (lambda t: 14 - 7.5 * t), p.fill_only(body),
                    n=12)
        else:
            p.circ(q[3][0], q[3][1], 5.9 if uneven else 5.4, p.solid(body))
        tips.append(q[3])
    rr = (24, 21, 25, 22, 26, 21, 24, 20, 25, 22)   # an uneven round, not a disc
    pts = [(66 + rr[j] * math.cos(2 * math.pi * j / 10), 60 + rr[j] * .92 * math.sin(2 * math.pi * j / 10))
           for j in range(10)]
    d = f"M{pts[0][0]:.1f},{pts[0][1]:.1f}"
    for j in range(10):                             # a smooth closed curve through the points
        p0, p1, p2, p3 = pts[j - 1], pts[j], pts[(j + 1) % 10], pts[(j + 2) % 10]
        d += (f" C{p1[0] + (p2[0] - p0[0]) / 6:.1f},{p1[1] + (p2[1] - p0[1]) / 6:.1f} "
              f"{p2[0] - (p3[0] - p1[0]) / 6:.1f},{p2[1] - (p3[1] - p1[1]) / 6:.1f} {p2[0]:.1f},{p2[1]:.1f}")
    p.path(d + " Z", p.solid(body))
    if p.st.fill in ("flat", "tint") and not p.doc.proposed:      # the arms run into the body: no line at a join
        for (x, y) in tips:
            ux, uy = (x - 66) / math.hypot(x - 66, y - 60), (y - 60) / math.hypot(x - 66, y - 60)
            p.circ(66 + ux * 21, 60 + uy * 20, 6.2, p.fill_only(body, kind="flat"))
    if p.rich and p.st.fill != "none":               # drawn large: a few organelles round the nucleus
        cols = _org_cols(p)
        for x, y, d in ((52, 50, 60), (80, 68, -30)):
            _mini_mito(p, x, y, 8, 3.2, d, cols["mitochondria"])
        for x, y in ((76, 50), (54, 72)):
            p.circ(x, y, 2, p.solid(cols["vesicles"]))
    if p.p.get("nucleus", True) not in (False, 0, "none"):
        _cell_nucleus(p, 63, 61, 9.5, 8.5, nucleolus=p.rich)
    if p.p.get("antigen", True) not in (False, 0, "none"):
        plain = _b7_plain_dots(p)                 # {"dots": "plain"}: small plain dots, no ring round them
        for x, y in tips:
            p.circ(x, y, 2.7 if plain else 3.6, plain or p.solid(p.part("antigen", _c(p, "inhibit"))))


@glyph("monocyte", "immune", "Monocyte", 34, 34, "cell_2", aliases=("mono",))
def _monocyte(p):
    """A monocyte: the largest of the round cells, its edge a little ruffled, a kidney-shaped nucleus; drawn
    large, pale vacuoles (part "vacuoles"), fine granules and the Golgi in the nucleus's notch."""
    body = _blob_path(50, 50, 43, k=2, n=11, amp=.45)
    _imm_body(p, 43, path=body)
    nuc = ("M26,50 C26,32 42,24 58,26 C74,28 80,44 74,58 C70,66 62,68 58,62 C54,56 46,56 42,62 C36,70 26,64 "
           "26,50 Z")
    if p.rich:
        cols = _org_cols(p)
        vac = p.part("vacuoles", S.tone(p.color, .12, chroma=.5))
        for x, y, r in ((30, 76, 4.2), (72, 76, 3.4), (22, 36, 3)):
            p.circ(x, y, r, p.solid(vac))
        _mini_golgi(p, 50, 70, 13, 1.9, 90, cols["golgi"], cols["vesicles"])
        for x, y, d in ((80, 38, 70), (40, 86, 0), (62, 14, -10)):
            _mini_mito(p, x, y, 9, 3.6, d, cols["mitochondria"])
        _imm_granules(p, ((84, 56), (18, 56), (38, 16), (78, 22), (60, 86)), 1.4,
                      p.part("granules", S.tone(p.color, -.12)))
    _imm_nucleus(p, 50, 45, 24, 20, path=nuc)


@glyph("mast_cell", "immune", "Mast cell", 34, 34, "cell_3", aliases=("mastocyte", "basophil"))
def _mast(p):
    """A mast cell: a round nucleus in a cytoplasm packed with dark granules (part "granules")."""
    _imm_body(p, 42)
    gran = p.part("granules", S.tone(p.st.color("kinase"), -.02, chroma=.8))
    if p.rich:
        spots = _fill_spots(40, 36, 36, avoid=(50, 50, 20, 20), seed=1.1)
        _imm_granules(p, spots, 3.1, gran, core=True)
    else:
        _imm_granules(p, _ring_spots(12, 29, a0=.2, jitter=.6), 5, gran)
    _imm_nucleus(p, 50, 50, 16)


@glyph("eosinophil", "immune", "Eosinophil", 34, 34, "cell", aliases=("eos",))
def _eos(p):
    """An eosinophil: a nucleus of two lobes and large red-orange granules (part "granules")."""
    _imm_body(p, 42)
    gran = p.part("granules", _c(p, "accent"))
    lobes = ((36, 46, 14), (64, 54, 14))
    if p.rich:
        spots = _fill_spots(46, 36, 36, seed=.7)
        _imm_granules(p, [q for q in spots if all(math.hypot(q[0] - x, q[1] - y) > r + 4 for x, y, r in lobes)],
                      3.4, gran, core=True)
    else:
        _imm_granules(p, _ring_spots(11, 32), 4, gran)
    _imm_nucleus(p, 0, 0, 0, lobes=lobes)


@glyph("plasma_cell", "immune", "Plasma cell", 38, 30, "cell_3", aliases=("antibody-secreting cell", "asc"))
def _plasma(p):
    """A plasma cell: an oval cell, its nucleus to one side with the chromatin in blocks round its rim (a clock
    face), a pale Golgi zone beside it (part "golgi") and the rest filled with rough ER (part "er")."""
    p.space(126, 100)
    _membraned(p, _ell_path(63, 50, 58, 44), 63, 50, (58, 44))
    line = p.st.fill == "none"
    cols = _org_cols(p)
    hof = p.part("golgi", S.tone(p.color, .09, chroma=.55))
    p.ell(64, 50, 13, 17, p.solid(hof) if line else p.fill_only(hof))
    if p.rich:
        for r0, a0, a1 in ((17, 1.95, 4.33), (25, 1.85, 4.43), (33, 1.8, 4.48), (41, 1.78, 4.5), (49, 1.85, 4.43)):
            _mini_er(p, (72, 50, r0, r0 * .74), a0, a1, .01, 2.3, cols["er"], cols["ribosomes"], rows=1)
        _mini_golgi(p, 64, 50, 14, 1.9, 0, S.tone(hof, -.08), cols["vesicles"])
    else:
        for d in ("M22,38 C30,32 40,32 48,36", "M18,50 C28,46 38,46 46,50", "M22,62 C30,66 40,66 48,62"):
            _cell_tube(p, d, 3.6, cols["er"])
    _imm_nucleus(p, 90, 50, 22)
    if p.rich and not line:
        ch = p.part("chromatin", S.tone(_c(p, "nucleus"), -.1, chroma=1.1))
        for i in range(8):
            a = i / 8 * 2 * math.pi + .3
            p.path(_xf(_ell_path(0, 0, 4.2, 2.6), 90 + 15.5 * math.cos(a), 50 + 15.5 * math.sin(a),
                       math.degrees(a)), p.fill_only(ch))


# the ruffled cell: each side is a run of lobes (angle from the top in degrees, how far the lobe reaches, its
# half-width, how deep the bay after it) on an ellipse; a blebbing side is a run of round blebs instead
_RUFFLES = ((13, .97, 7, .66), (41, .84, 9, .6), (68, 1.0, 6, .7), (99, .9, 9, .62), (128, .98, 7, .68),
            (160, .86, 8, .7))
_BLEBS = ((15, 8.5, .58), (47, 6.5, .55), (80, 10, .57), (113, 6, .54), (143, 8, .57), (168, 5, .6))
_FREE_BLEBS = ((6, .95, 3.4), (28, 1.0, 5), (34, .8, 2.2), (60, 1.0, 3.2), (66, .86, 2), (97, 1.01, 5.6),
               (104, .82, 2.4), (126, .98, 3), (150, .97, 4.6), (158, .78, 2), (174, .92, 2.8))


@glyph("macrophage_ruffled", "immune", "Macrophage (ruffled outline)", 54, 36, "cell_2",
       aliases=("ruffled macrophage", "ruffled cell", "blebbing cell", "dying macrophage", "activated macrophage",
                "phagocyte", "lobed cell", "infected macrophage"))
def _macrophage_ruffled(p):
    """A large cell with a ruffled, lobed outline: wide enough to be the frame of a scene, plain enough for an
    icon. pose: {"blebbing": "right"|"left"|"all" (that side breaks up into round blebs and free vesicles, drawn
    pale inside a dotted outline: a cell that is dying), "nucleus": false (leave the middle free for what the
    scene sets inside)}."""
    p.space(150, 100)
    ax, ay = 70.0, 46.0
    bl = str(p.p.get("blebbing") or "").lower().strip()
    bl = {"both": "all", "true": "all", "yes": "all", "whole": "all", "r": "right", "l": "left"}.get(bl, bl)
    sides = {"right": bl in ("right", "all"), "left": bl in ("left", "all")}
    pointed = bool(p.p) and _a8_pointed(p.p)        # pose {"ruffles": "pointed"}: the ruffles as points

    def at(deg, q, sg, extra=0.0, edeg=0.0):
        a = math.radians(deg - 90)
        x, y = ax * q * math.cos(a), ay * q * math.sin(a)
        if extra:
            b = math.radians(deg - 90 + edeg)
            x, y = x + extra * math.cos(b), y + extra * math.sin(b)
        return (75 + sg * x, 50 + y)

    def side(sg, blebbing):
        """The points of one side, from the top of the cell down to its bottom."""
        pts = [at(0, .6 if blebbing else .7, sg)]
        if blebbing:
            for deg, r, q in _BLEBS:
                pts.append(at(deg - 5, q, sg))
                for e in (-115, -58, 0, 58, 115):
                    pts.append(at(deg, q + .13 + r / 90, sg, r, e))
                pts.append(at(deg + 5, q, sg))
        else:
            for deg, reach, hw, bay in (_A8_SPIKES if pointed else _RUFFLES):
                if pointed:                      # a narrow tip between two hollow flanks: a point, not a lobe
                    pts += [at(deg - hw, bay + (reach - bay) * .34, sg), at(deg - 1.2, reach * .97, sg),
                            at(deg + 1.2, reach * .97, sg), at(deg + hw, bay + (reach - bay) * .34, sg),
                            at(deg + hw + 6, bay, sg)]
                    continue
                pts += [at(deg - hw, reach * .88, sg), at(deg, reach, sg), at(deg + hw, reach * .88, sg),
                        at(deg + hw + 7, bay, sg)]
            pts.pop()
        pts.append(at(180, .6 if blebbing else .7, sg))
        return pts

    right, left = side(1, sides["right"]), side(-1, sides["left"])
    pts = right + left[-2:0:-1]
    segs = _smooth(pts)
    nr = len(right) - 1
    line = p.st.fill == "none"
    pale = p.st.bg if line else S.mix(p.color, p.st.bg, .78)
    edge = S.darker(p.color, .38) if not line else p.st.ink
    lw = max(p.st.stroke, .5)
    dots = f"0.01 {f(max(1.5, lw * 2.6))}"
    for sg, on in ((1, sides["right"]), (-1, sides["left"])):       # the vesicles that have come free
        for deg, q, r in (_FREE_BLEBS if on else ()):
            x, y = at(deg, q, sg)
            p.circ(x, y, r, f'fill="{pale}" {p.doc.line_paint(edge, lw, dots)[12:]}')
    if sides["right"] == sides["left"]:
        if sides["right"]:
            p.out.append(f'<path d="{p.d(_segs_path(pts[0], segs))}" fill="{pale}"/>')
            p.stroke(_segs_path(pts[0], segs), edge, w=lw * 1.1, dash=dots)
        else:
            p.path(_segs_path(pts[0], segs))
    else:
        halves = ((pts[0], segs[:nr], sides["right"]), (pts[nr], segs[nr:], sides["left"]))
        for start, sg_, on in halves:
            d = p.d(_segs_path(start, sg_, close=True))
            p.out.append(f'<path d="{d}" fill="{pale}"/>' if on else f'<path d="{d}" {p.fill_only()}/>')
        for start, sg_, on in halves:
            if on:
                p.stroke(_segs_path(start, sg_, close=False), edge, w=lw * 1.1, dash=dots)
            elif p.st.outline != "none" or line:
                p.stroke(_segs_path(start, sg_, close=False), edge, w=lw)
    if _truthy(p.p.get("nucleus", True)):
        nuc = _c(p, "nucleus")
        whole = sides["right"] and sides["left"]
        p.path("M58,44 C58,32 74,28 84,34 C92,39 92,46 86,50 C92,56 90,66 80,68 C66,70 58,58 58,44 Z",
               p.paint(S.mix(nuc, p.st.bg, .5) if whole and not line else nuc))



# ================================================================== living things, second manners
# Other ways of drawing the cells, embryos, membrane proteins, animals, viruses and proteins above: what a pose
# asks for. Helpers are named _liv_*; the parts these poses add are in _LIVING_PARTS and _liv_posed_parts.
_LIV_ROD_STYLES = ("rod", "solid", "bar", "line", "stick")


def _liv_aster_curved(p, col):
    """Six long rays that bend away from one centre, two of them forked, one ending in a bead."""
    w = _thin(p, 2.6)
    rays = ((-100, 46, 12, 1), (-38, 44, -10, 0), (8, 47, 11, 2), (62, 43, -12, 0), (128, 47, 10, 1),
            (190, 44, -11, 0))
    d = ""
    for deg, ln, bend, extra in rays:
        a = math.radians(deg)
        ux, uy = math.cos(a), math.sin(a)
        ex, ey = 50 + ux * ln, 50 + uy * ln
        mx, my = 50 + ux * ln * .55 - uy * bend, 50 + uy * ln * .55 + ux * bend
        d += f"M50,50 Q{mx:.1f},{my:.1f} {ex:.1f},{ey:.1f} "
        if extra == 1:                           # a fork two thirds of the way out, bending the other way
            t = .6
            bx = (1 - t) ** 2 * 50 + 2 * t * (1 - t) * mx + t * t * ex
            by = (1 - t) ** 2 * 50 + 2 * t * (1 - t) * my + t * t * ey
            b = a - math.copysign(.9, bend)
            fx, fy = bx + 20 * math.cos(b), by + 20 * math.sin(b)
            fx, fy = max(3, min(97, fx)), max(3, min(97, fy))
            d += (f"M{bx:.1f},{by:.1f} Q{bx + 12 * math.cos(b) + 4 * uy:.1f},{by + 12 * math.sin(b) - 4 * ux:.1f} "
                  f"{fx:.1f},{fy:.1f} ")
        elif extra == 2:
            p.dot(ex, ey, 3.4, col)
    p.stroke(d, col, w=w)
    p.dot(50, 50, 4.6, col)


def _liv_mesh(p, col):
    """A dense mesh: many small stars of curved filaments whose rays run into one another, all inside the oval
    that the box holds (every curve's control points lie inside it, so nothing leaves it)."""
    cx, cy, rx, ry = 80, 55, 78, 53
    w = _thin(p, 1.9)

    def inside(x, y, k=.985):
        q = math.hypot((x - cx) / rx, (y - cy) / ry)
        return (x, y) if q <= k else (cx + (x - cx) * k / q, cy + (y - cy) * k / q)

    d = ""
    n = 0
    for row, y in enumerate((12, 34, 56, 78, 99)):
        for col_i in range(6):
            x = 12 + col_i * 29 + (14 if row % 2 else 0)
            x, y2 = x + (_uneven(n * 3 + 1, 70) - 1), y + (_uneven(n * 5 + 2, 60) - 1)
            n += 1
            if math.hypot((x - cx) / rx, (y2 - cy) / ry) > 1.04:
                continue
            x, y2 = inside(x, y2, .9)
            rays = 5 + n % 2
            for j in range(rays):
                a = 2 * math.pi * j / rays + n * .83
                ln = 25 * _uneven(n + j * 3, 2.2)
                bend = (4.5 if (n + j) % 2 else -4.5) * _uneven(n * 2 + j, 3)
                ex, ey = inside(x + ln * math.cos(a), y2 + ln * math.sin(a))
                mx, my = inside(x + ln * .5 * math.cos(a) - bend * math.sin(a),
                                y2 + ln * .5 * math.sin(a) + bend * math.cos(a))
                d += f"M{x:.1f},{y2:.1f} Q{mx:.1f},{my:.1f} {ex:.1f},{ey:.1f} "
    p.stroke(d, col, w=w)


def _liv_zona_kind(p, default):
    """Pose "zona": "" (none), "plain" or "shaded"; default says whether the stage has one when nothing is said."""
    v = p.p.get("zona")
    if v is None:
        return "plain" if default else ""
    k = str(v).lower().strip()
    if k in ("shaded", "grey", "gray", "soft", "shade") or k in _B7_FAINT:      # (faint: drawn by _b7_zona_faint)
        return "shaded"
    return "plain" if _truthy(v) else ""


def _liv_thin_layer(p):
    return (str(p.p.get("layer") or "").lower().strip() in ("thin", "stretched", "flat", "squamous", "line")
            or _b7_patchy(p.p))


def _liv_zona_shaded(p, r=57, t=6, outer=None, inner=None):
    """The zona as a grey shaded ring: pale at its inner edge, grey at the rim, a soft grey line, no ink. outer
    and inner are its two outlines when it is not a true circle."""
    if str(p.p.get("zona")).lower().strip() in _B7_FAINT:       # {"zona": "faint"}: a barely-there halo
        return _b7_zona_faint(p, r, t, outer, inner)
    line = p.st.fill == "none"
    grey = S.mix(p.st.ink, p.st.bg, .7)
    if line:
        ring, hole = p.solid(), p.solid()
    else:
        edge = f'stroke="{S.mix(p.st.ink, p.st.bg, .55)}" stroke-width="{f(max(.3, p.st.stroke * .6))}"'
        fill = S.mix(grey, p.st.bg, .35)
        if not p.doc.flat:
            a = max(.5, (r - t * 1.5) / r)
            key = f"g-zona-{int(a * 100)}-" + re.sub(r"[^0-9A-Za-z]", "", grey + p.st.bg)
            if key not in p.doc.defs:
                p.doc.defs[key] = (f'<radialGradient id="{key}" cx="0.5" cy="0.5" r="0.5">'
                                   f'<stop offset="{a:.2f}" stop-color="{S.mix(grey, p.st.bg, .9)}"/>'
                                   f'<stop offset="0.93" stop-color="{S.mix(grey, p.st.bg, .45)}"/>'
                                   f'<stop offset="1" stop-color="{grey}"/></radialGradient>')
            fill = f"url(#{key})"
        ring = f'fill="{fill}" {edge}'
        hole = f'fill="{S.mix(p.color, p.st.bg, .93)}" {edge}'
    if outer:
        p.path(outer, ring)
        p.path(inner, hole)
    else:
        p.circ(60, 60, r, ring)
        p.circ(60, 60, r - t, hole)


def _liv_blastocyst_thin(p, late):
    """A blastocyst whose outer layer is one thin stretched layer round a large cavity, thicker in a few places
    (where its nuclei lie); the inner cells sit against it at one pole (late) or at one side."""
    line = p.st.fill == "none"
    zona = _liv_zona_kind(p, not late)
    hand = _truthy(p.p.get("irregular"))
    R = 49.0 if zona else 57.0
    k = R / 57.5
    kx = _b7_tall(p.p)                # {"tall": true}: a little taller than wide (1: round, and nothing changes)

    def out_r(a):
        return 1 + (.035 * math.sin(2 * a + .6) + .024 * math.sin(3 * a + 2.1) if hand else 0)

    def ring(r, thick=None):
        pts = []
        for i in range(72):
            a = i / 72 * 2 * math.pi
            rr = r * out_r(a) - (thick(a) if thick else 0)
            pts.append((60 + rr * math.cos(a), 60 + rr * math.sin(a)))
        if kx != 1:
            pts = [(60 + (x - 60) * kx, y) for x, y in pts]
        return _segs_path(pts[0], _smooth(pts))

    def thick(a):
        ph = a + .16 * math.sin(2 * a + 1.0) + .1
        return (2.7 + 4.4 * max(0.0, math.cos(5 * ph)) ** 4 + 3.8 * max(0.0, -math.cos(5 * ph + .4)) ** 5) * k

    if zona == "shaded":
        _liv_zona_shaded(p, R + 8, 6.5, ring(R + 8), ring(R + 1.5))
    elif zona:
        p.path(ring(R + 8), p.solid(S.lighter(p.color, .72)))
        p.path(ring(R + 1.5), p.solid(p.st.bg if line else S.lighter(p.color, .9)))
    if _b7_patchy(p.p):               # {"layer": "patchy"}: a hairline wall with uneven thick patches along it
        _a8_patches(p, R, out_r, kx)
    else:
        p.path(ring(R), p.solid())
        p.path(ring(R, thick), p.solid(p.st.bg if line else S.mix(p.color, p.st.bg, .88)))

    def cells(places, color, k0=0):
        for i, (x, y, r) in enumerate(places):
            x, y, r = 60 + (x - 60) * k * kx, 60 + (y - 60) * k, r * k * (kx if kx != 1 else 1)
            if hand:
                p.path(_blob_path(x, y, r, k=i + k0, n=6, amp=1.1), p.solid(color))
            else:
                p.circ(x, y, r, p.solid(color))

    if late:
        epi = _pc(p, "epi", "cell_2") if p.p.get("epi") else _pc(p, "inner", "cell_2")
        cells(((35, 88, 6.4), (46, 85, 7.6), (58, 86, 6.6), (70, 85, 7.4), (82, 88, 6.0)),
              _pc(p, "pre", "accent_2"), 4)
        cells(((43, 97, 8.6), (57, 100, 9.6), (72, 97, 7.8), (50, 106, 7.4), (65, 106, 8.8)), epi)
    else:
        cells(((26, 44, 9.5), (20, 60, 9), (26, 76, 9.5), (38, 52, 9), (36, 68, 10), (44, 84, 8)),
              _pc(p, "inner", "cell_2"), 3)


_LIV_SOFT = ("#F29CA8", "#8DBDE6", "#3FA650", "#8A56A5")       # pink, blue, green outline, purple


def _liv_soft(p):
    """Pose {"palette": "soft"} on the post-implantation stages (outline-only styles keep their own drawing)."""
    v = str(p.p.get("palette") or "").lower().strip()
    return v in ("soft", "pastel", "pink", "second", "2", "classic") and p.st.fill != "none"


def _liv_flat(p, color, edge=None, k=.5):
    """A flat fill with no line, or with a thin line in a colour of its own."""
    if edge:
        return f'fill="{color}" stroke="{edge}" stroke-width="{f(max(.3, p.st.stroke * k))}" stroke-linejoin="round"'
    return f'fill="{color}"'


def _liv_scaled(pts, cx, cy, kx, ky):
    return [(cx + (x - cx) * kx, cy + (y - cy) * ky) for x, y in pts]


def _liv_egg_cylinder_soft(p):
    pink, blue, green, _ = _pose_colors(p, "colors", _LIV_SOFT)
    out = [(50, 8), (72, 16), (82, 40), (76, 66), (70, 83), (78, 100), (83, 120), (73, 143), (50, 151),
           (27, 143), (17, 120), (22, 100), (30, 83), (24, 66), (18, 40), (28, 16)]
    inn = _liv_scaled(out, 50, 80, .8, .915)
    p.path(_segs_path(out[0], _smooth(out)), _liv_flat(p, green, S.darker(green, .25)))
    p.path(_segs_path(inn[0], _smooth(inn)), _liv_flat(p, blue))
    top = inn[12:] + inn[:5]                       # the upper half: from the waist on the left, over, to the right
    p.path(_segs_path(top[0], _smooth(top, closed=False), close=True), _liv_flat(p, pink))
    p.path("M50,36 C56,36 57,50 55,64 C54,80 63,92 63,110 C63,123 57,131 50,131 C43,131 37,123 37,110 "
           "C37,92 46,80 45,64 C43,50 44,36 50,36 Z", _liv_flat(p, "#FFFFFF", S.mix(blue, "#FFFFFF", .4), .4))


def _liv_gastrula_soft(p):
    pink, blue, green, purple = _pose_colors(p, "colors", _LIV_SOFT)
    out = [(60, 14), (84, 20), (97, 42), (93, 68), (97, 98), (90, 130), (60, 152), (30, 130), (23, 98), (27, 68),
           (23, 42), (36, 20)]
    inn = _liv_scaled(out, 60, 83, .86, .93)
    p.path(_segs_path(out[0], _smooth(out)), _liv_flat(p, green, S.darker(green, .25)))
    p.path(_segs_path(inn[0], _smooth(inn)), _liv_flat(p, "#FFFFFF"))
    cap = inn[10:] + inn[:3]                       # the pink cap: over the top, closed by a sagging floor
    seg = _smooth(cap, closed=False)
    p.path(_segs_path(cap[0], seg, close=False) + f" C{cap[-1][0] - 8:.1f},{cap[-1][1] + 14:.1f} "
           f"{cap[0][0] + 8:.1f},{cap[0][1] + 14:.1f} {cap[0][0]:.1f},{cap[0][1]:.1f} Z", _liv_flat(p, pink))
    for x, y, r in ((44, 12, 8), (57, 7, 9), (71, 8, 8.5), (82, 15, 7)):       # the cone on top, in bumps
        p.circ(x, y, r, _liv_flat(p, pink))
    # the mesoderm as a wing down the streak side, then the blue cup inside it
    p.path("M90,74 C93,98 88,124 62,146 C74,132 80,110 80,84 C80,78 84,74 90,74 Z", _liv_flat(p, purple))
    p.path("M30,88 C28,114 38,142 60,145 C76,142 83,114 82,88 L71,88 C72,110 68,130 60,131 C50,130 42,110 42,88 Z",
           _liv_flat(p, blue))
    p.stroke("M42,88 C50,80 64,80 71,88", purple, w=max(.5, p.st.line))


def _liv_headfold_soft(p):
    pink, blue, green, purple = _pose_colors(p, "colors", _LIV_SOFT)
    for x, y, r in ((40, 22, 9), (52, 13, 10.5), (66, 9, 11), (80, 11, 10.5), (93, 17, 9.5), (103, 26, 8)):
        p.circ(x, y, r, _liv_flat(p, pink))                                    # the cone on top, in bumps
    p.ell(70, 80, 62, 57, _liv_flat(p, green, S.darker(green, .25)))
    p.ell(70, 80, 56.5, 51.5, _liv_flat(p, S.mix(blue, "#FFFFFF", .9)))
    box = (7, 19, 97, 109)                           # the embryo of the regular drawing, set into the sac

    def fit(d):
        return _fit(d, box)

    p.path(fit("M30,40 C22,48 22,64 30,72 C34,92 50,108 72,108 C94,108 110,94 112,74 C113,66 108,60 102,62 "
               "C98,64 98,70 98,76 C96,88 86,95 72,95 C58,95 46,86 44,72 C50,62 50,48 42,40 C39,36 33,36 30,40 Z"),
           _liv_flat(p, blue, S.darker(blue, .3)))
    p.path(fit("M30,40 C24,30 34,22 42,28 C48,33 48,40 42,40 C39,36 33,36 30,40 Z"),
           _liv_flat(p, S.darker(blue, .18), S.darker(blue, .4)))
    hx, hy = _fit_pt(52, 70, box)
    p.ell(hx, hy, 8, 7, _liv_flat(p, pink, S.darker(pink, .3)))
    for x, y in ((60, 101), (72, 102), (84, 100), (95, 94)):
        sx_, sy_ = _fit_pt(x, y, box)
        p.rect(sx_ - 3.4, sy_ - 4, 6.8, 6.8, r=1.5, paint=_liv_flat(p, S.darker(blue, .22)))
    p.path(fit("M104,62 C108,50 102,38 92,36 C88,36 86,40 90,44 C96,48 98,56 98,64 Z"), _liv_flat(p, purple))


def _liv_scfv_pair(p):
    """Two tall lobes side by side with a gap between them, a linker looping high over both, a stalk that runs
    down from the gap."""
    line = p.st.fill == "none"
    ink = S.mix(p.st.ink, p.st.bg, .15)
    lw = max(.7, p.st.line * 1.5)
    ca, cb = _pose_colors(p, "colors", [p.color, p.color if _truthy(p.p.get("pair")) else p.tone(.22)])
    hollow = not _truthy(p.p.get("fill", True))
    if _truthy(p.p.get("stalk", True)):
        p.stroke("M50,52 L50,160", ink, w=lw)
    p.stroke("M24,26 C24,-6 76,-6 76,26", ink, w=lw)
    for x, col in ((6, ca), (58, cb)):
        if line:
            paint = p.solid(col, "linear")
        elif hollow:
            paint = f'fill="{p.st.bg}" stroke="{col}" stroke-width="{f(max(.9, p.st.line * 1.9))}"'
        else:
            paint = (f'fill="{S.mix(col, p.st.bg, .78)}" stroke="{col}" '
                     f'stroke-width="{f(max(.9, p.st.line * 1.9))}"')
        p.out.append(f'<rect x="{f(p.X(x))}" y="{f(p.Y(20))}" width="{f(p.sx(36))}" height="{f(p.sy(84))}" '
                     f'rx="{f(p.sx(16))}" {paint}/>')


def _liv_pale_heads(p):
    return str(p.p.get("heads") or "").lower().strip() in ("pale", "soft", "grey", "gray", "light", "plain")


def _liv_gpcr_bilayer(p):
    """Bundle view, pose "heads": "pale": the receptor's own piece of bilayer, two lipids each side of the bundle,
    half as thick as the bundle is tall; pale heads with no outline, two wavy tails each. A patch of the ground
    colour under it hides a bilayer drawn behind."""
    if not _liv_pale_heads(p):
        return
    st = p.st
    # "lipids": 2 (how many each side, 1-5) and "lipid_size": 1 (1-2.2: larger heads, set as far apart)
    try:
        each = max(1, min(5, int(float(p.p.get("lipids") or 2))))
        big = max(1.0, min(2.2, float(p.p.get("lipid_size") or 1)))
    except (TypeError, ValueError):
        each, big = 2, 1.0
    pale = S.mix(st.ink, st.bg, .84 if big == 1 and each == 2 else .8)
    tail = S.mix(st.ink, st.bg, .7)
    cy, half = 45.0, 17.0 + 3 * (big - 1)
    r = 4.6 * big                            # a head's radius, in units across
    ry = r * min(p.w, p.h) / 100 / max(p.h / 100, 1e-6)       # the same, in units down (heads stay round)
    ry = min(ry, half * .48)
    pitch = 2.6 * r
    xs = [-1 - (r - 4.6) - pitch * i for i in range(each)] + [104 + (r - 4.6) + pitch * i for i in range(each)]
    x_lo, x_hi = min(xs) - r - 3.4, max(xs) + r + 2.4
    p.out.append(f'<rect x="{f(p.X(x_lo))}" y="{f(p.Y(cy - half - 2.5))}" width="{f(p.sx(x_hi - x_lo))}" '
                 f'height="{f(p.sy(2 * half + 5))}" fill="{st.bg}"/>')
    d = ""
    for x in xs:
        for sg in (-1, 1):
            hy = cy + sg * (half - ry)
            for dx in (-1.7 * big, 1.7 * big):
                y0, y1 = hy - sg * ry * .9, cy + sg * 1.2
                ym, q = (y0 + y1) / 2, (y1 - y0) / 4
                d += (f"M{x + dx:.1f},{y0:.1f} Q{x + dx + 1.5:.1f},{y0 + q:.1f} {x + dx:.1f},{ym:.1f} "
                      f"Q{x + dx - 1.5:.1f},{ym + q:.1f} {x + dx:.1f},{y1:.1f} ")
    p.stroke(d, tail, w=max(.3, st.line * .55) * (1 + (big - 1) * .5))
    for x in xs:
        for sg in (-1, 1):
            p.circ(x, cy + sg * (half - ry), r, p.solid(pale) if st.fill == "none" else f'fill="{pale}"')


_LIV_BINDER = (71, 80, 92, 119)             # the binder's rod in the bundle view: from the foot, down and out


def _liv_gpcr_binder(p):
    """Bundle view, pose "binder": true, a colour or {"color", "label"}: a rod lying along the bundle's foot."""
    b = p.p.get("binder")
    if not b or (isinstance(b, str) and not _truthy(b)):
        return
    name = ""
    if isinstance(b, dict):
        name = str(b.get("label") or b.get("name") or b.get("text") or "").strip()
        b = b.get("color") or b.get("colour") or True
    col = S.resolve_color(b, p.st, "neutral") if isinstance(b, str) and b.lower() not in ("true", "yes") \
        else S.mix(p.st.ink, p.st.bg, .38)
    x0, y0, x1, y1 = _LIV_BINDER
    _rod(p, x0, y0, x1, y1, 15, p.solid(col, "linear"), r=.22)
    if name:
        sz = max(3.4, min(p.st.font_size, p.w * .16))
        k = 100 / max(p.h, 1)
        for i, ln in enumerate(name.split("\n")[:3]):
            p.out.append(f'<text x="{f(p.X(x1 + 9))}" y="{f(p.Y(y1 + 1 + i * sz * 1.2 * k) + sz * .35)}" '
                         f'font-family="{esc(p.st.font)}" font-size="{f(sz)}" text-anchor="start" '
                         f'fill="{p.st.ink}">{_liv_markup(ln[:32])}</text>')


def _liv_markup(text):
    """A short name with _{sub} and ^{sup} as tspans (as the layouts' labels read them)."""
    out, i = "", 0
    for m in re.finditer(r"([_^])\{([^{}]*)\}", text):
        out += esc(text[i:m.start()])
        shift = "sub" if m.group(1) == "_" else "super"
        out += f'<tspan baseline-shift="{shift}" font-size="70%">{esc(m.group(2))}</tspan>'
        i = m.end()
    return out + esc(text[i:])


# the N lumps of the soft particle: on a ring round the middle, the first where PARTS puts "n"
_LIV_N_RING = tuple((60 + 17.9 * math.cos(math.radians(211.7 + 72 * i)),
                     60 + 17.9 * math.sin(math.radians(211.7 + 72 * i))) for i in range(5))


def _liv_virion_soft(p, want, empty):
    """The particle as a pale grey disc inside a thin grey line, its proteins flat shapes of their own colours with
    no ink line: S flared clubs standing just off the membrane, M bars across it, E small triangles on it, N
    rounded lumps strung on a zigzag of RNA. The places are those of the plain detailed drawing (PARTS)."""
    ink = p.st.fill == "none"
    cols = p.p.get("colors") if isinstance(p.p.get("colors"), dict) else {}
    cols = {str(k_).strip().lower(): v for k_, v in cols.items()}

    def col(key, default):
        v = cols.get(key.lower()) or p.p.get(key) or p.p.get(key.lower()) or p.p.get(f"{key.lower()}_color")
        return S.resolve_color(v, p.st, "neutral") if isinstance(v, str) and v else default

    def flat(c):
        return p.solid(c) if ink else f'fill="{c}"'

    def at(a, pts, rad=37.0):
        r = math.radians(a)
        c_, s_ = math.cos(r), math.sin(r)
        return [(60 + (rad + v) * c_ - u * s_, 60 + (rad + v) * s_ + u * c_) for u, v in pts]

    def shape(a, cmds, paint):
        p.path("".join(cmd + " ".join(f"{x:.1f},{y:.1f}" for x, y in at(a, pts)) + " " for cmd, pts in cmds) + "Z",
               paint)

    grey = S.mix(p.st.ink, p.st.bg, .62)
    mem = col("membrane", grey if p.natural else p.color)
    if ink:
        p.circ(60, 60, 37, p.solid())
    else:
        fill = S.mix(mem, p.st.bg, .9)
        # pose "open": true (or "fill": false): an open ring, the page's own ground inside the thin line
        ring = _truthy(p.p.get("open")) or str(p.p.get("fill", "")).lower() in ("false", "none")
        if ring:
            fill = p.st.bg
        elif not p.doc.flat and p.st.fill in ("cel", "gradient"):     # the style's shadow band, no gloss
            fill = p.doc.cel(S.mix(mem, p.st.bg, .9))
        p.circ(60, 60, 37, f'fill="{fill}" stroke="{S.mix(mem, p.st.bg, .25)}" '
                           f'stroke-width="{f(max(.5, p.st.line * 1.1))}"')
    if "S" in want:                          # a flared club with a scalloped top, standing just off the membrane
        sc = col("S", _VIRION_COLORS["S"])
        for a in range(-30, 330, 60):
            shape(a, (("M", [(-3.2, 3)]), ("L", [(-7.4, 12.5)]), ("C", [(-8.4, 15.5), (-5.6, 17.6), (-3.6, 16.2)]),
                      ("C", [(-2, 18.6), (2, 18.6), (3.6, 16.2)]), ("C", [(5.6, 17.6), (8.4, 15.5), (7.4, 12.5)]),
                      ("L", [(3.2, 3)]), ("C", [(2.4, 1.6), (-2.4, 1.6), (-3.2, 3)])), flat(sc))
    if "M" in want:                          # a rounded bar across the membrane
        mc = col("M", _VIRION_COLORS["M"])
        for a in range(0, 360, 60):
            shape(a, (("M", [(-2.9, -7)]), ("C", [(-2.9, -8.6), (2.9, -8.6), (2.9, -7)]), ("L", [(2.9, 4.6)]),
                      ("C", [(2.9, 6.2), (-2.9, 6.2), (-2.9, 4.6)])), flat(mc))
    if "E" in want:                          # a small triangle standing just off the membrane
        ec = col("E", S.darker(_VIRION_COLORS["E"], .1))
        for a in (45, 165, 285):
            shape(a, (("M", [(-4.2, 1.2)]), ("L", [(4.2, 1.2), (0, 8.8)])), flat(ec))
    lumps = ((45, 51), (60, 51), (75, 51)) if empty else _LIV_N_RING
    if _b8_hairpin(p.p):                     # {"cargo": "hairpin"}: a tight row of N on a short RNA that ends in
        lumps, empty = _b8_cargo(p, col, ink, "N" in want), True                   # a stem-loop; no genome
    if not empty:                            # the genome: a zigzag from lump to lump, an end running to the middle
        rc = col("RNA", S.mix(p.st.ink, p.st.bg, .55)) if not ink else p.st.ink
        d = ""
        for i in range(4):
            (x0, y0), (x1, y1) = lumps[i], lumps[i + 1]
            ln = math.hypot(x1 - x0, y1 - y0)
            ux, uy = (x1 - x0) / ln, (y1 - y0) / ln
            pts = [(x0, y0)] + [(x0 + ux * ln * t + uy * sg * 3.6, y0 + uy * ln * t - ux * sg * 3.6)
                                for t, sg in ((.3, 1), (.42, -1), (.54, 1), (.66, -1))] + [(x1, y1)]
            d += "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + " "
        (xa, ya), (xb, yb) = lumps[0], lumps[4]        # the two free ends run in towards the middle
        d += (f"M{xa:.1f},{ya:.1f} L{xa + 8:.1f},{ya + 4.5:.1f} L{xa + 10:.1f},{ya - 1:.1f} L60,54 "
              f"M{xb:.1f},{yb:.1f} L{xb + 7:.1f},{yb - 5:.1f} L{xb + 10.5:.1f},{yb - .5:.1f} "
              f"L{xb + 13.5:.1f},{yb - 7:.1f}")
        p.stroke(d, rc, w=max(.5, p.st.line))
    elif "N" in want and not _b8_hairpin(p.p):       # an empty particle: its lumps in a row on one line
        p.stroke("M38,51 L84,51", col("N", _VIRION_COLORS["N"]) if not ink else p.st.ink, w=max(.5, p.st.line))
    if "N" in want:
        nc = col("N", S.mix(_VIRION_COLORS["N"], p.st.bg, .2))
        for x, y in lumps:
            p.rect(x - 6.6, y - 6.6, 13.2, 13.2, r=4.2, paint=flat(nc) if ink else
                   f'fill="{nc}" stroke="{S.darker(nc, .12)}" stroke-width="{f(max(.3, p.st.stroke * .5))}"')


# ---- named receptors standing on a round cell
_LIV_BODY = ("M50,13 C70.4,13 87,29.6 87,50 C87,70.4 70.4,87 50,87 C29.6,87 13,70.4 13,50 "
             "C13,29.6 29.6,13 50,13 Z")            # the cell's body when receptors stand round it: radius 37
_LIV_SIDES = {"right": 0, "east": 0, "bottom right": 45, "lower right": 45, "bottom": 90, "down": 90, "below": 90,
              "bottom left": 135, "lower left": 135, "left": 180, "west": 180, "top left": -135,
              "upper left": -135, "top": -90, "up": -90, "above": -90, "top right": -45, "upper right": -45}
_LIV_RECEPTOR_SHAPES = {"y": "y", "antibody": "y", "fork": "y", "rod": "rod", "bar": "rod", "stick": "rod",
                        "coil": "coil", "7tm": "coil", "serpentine": "coil", "gpcr": "coil", "loops": "coil",
                        "pair": "pair", "dimer": "pair", "integrin": "pair", "bean": "pair"}
_LIV_SPREAD = (-135, -45, 45, 135, -90, 0, 90, 180)


def _liv_receptors(p_or_pose):
    """Pose "receptors" as a list: [{"name": "KIT", "color": "#3A8FD0", "angle": 40, "shape": "y"|"rod"|"coil"|
    "pair", "size": 1, "drug": true|colour, "label": true}] or ["KIT", ...] -> [(name, colour or None, angle,
    shape, size, drug, label)]. angle: degrees clockwise from the right as the page is seen (0 right, 90 down,
    -90 up), or a side in words ("top left"); it is kept exactly, so that two cells' receptors can meet. Each
    may also be one string, "KIT, #3A8FD0, 40, y" (name first; then a colour, an angle or side, a shape, "drug"
    in any order), and the whole a dict {"KIT": "#3A8FD0, 40, y"}. An integer count is not a list: the cell
    then draws its n small Ys as before."""
    pose = p_or_pose if isinstance(p_or_pose, dict) else p_or_pose.p
    raw = pose.get("receptors")
    if isinstance(raw, dict):
        raw = [f"{k_}, {v_}" if isinstance(v_, (str, int, float)) and not isinstance(v_, bool) else
               dict(v_, name=k_) if isinstance(v_, dict) else str(k_) for k_, v_ in raw.items()]
    if not isinstance(raw, (list, tuple)):
        return []
    out = []
    for i, r in enumerate(raw[:8]):
        if isinstance(r, str):
            r = _liv_receptor_words(r)
        if not isinstance(r, dict):
            continue
        a = r.get("angle", r.get("at", r.get("side")))
        if isinstance(a, str) and re.sub(r"[\s_-]+", " ", a.lower()).strip() in _LIV_SIDES:
            a = _LIV_SIDES[re.sub(r"[\s_-]+", " ", a.lower()).strip()]
        try:
            a = float(a)
        except (TypeError, ValueError):
            a = float(_LIV_SPREAD[i % 8])
        try:
            k = max(.6, min(1.5, float(r.get("size") or 1)))
        except (TypeError, ValueError):
            k = 1.0
        shape = _LIV_RECEPTOR_SHAPES.get(str(r.get("shape") or r.get("glyph") or "y").lower().strip(), "y")
        col = r.get("color") or r.get("colour")
        out.append((str(r.get("name") or r.get("label_text") or r.get("id") or "").strip(),
                    col if isinstance(col, str) and col else None, a, shape, k, r.get("drug"), r.get("label")))
    return out


def _liv_receptor_words(text):
    """One receptor written as a string: the name, then in any order a colour, an angle (or a side in words), a
    shape and "drug" -> the dict form."""
    parts = [t.strip() for t in re.split(r"[,;|]", text) if t.strip()]
    if len(parts) == 1:
        parts = text.split()
    out = {"name": parts[0] if parts else ""}
    for t in parts[1:]:
        k = re.sub(r"[\s_-]+", " ", t.lower()).strip()
        if re.fullmatch(r"-?\d+(\.\d+)?", k.replace(" ", "")) or re.fullmatch(r"-\d+(\.\d+)?", t.strip()):
            out["angle"] = float(t.strip())
        elif k in _LIV_SIDES:
            out["angle"] = _LIV_SIDES[k]
        elif k in _LIV_RECEPTOR_SHAPES:
            out["shape"] = k
        elif k in ("drug", "blocked", "bound", "docked"):
            out["drug"] = True
        elif k in ("label", "named"):
            out["label"] = True
        else:
            out["color"] = t
    return out


def _liv_draw_receptors(p, recs, R=37.0):
    """Each receptor standing on the cell's surface (radius R about the middle of a 100 x 100 box) at its angle."""
    for name, col, a, shape, k, drug, _ in recs:
        c = S.resolve_color(col, p.st, "receptor") if col else _receptor_color(p)
        line = c if p.st.fill != "none" else p.st.ink
        ra = math.radians(a)
        dx, dy = math.cos(ra), math.sin(ra)

        def at(u, v):
            return 50 + (R + v * k) * dx - u * k * dy, 50 + (R + v * k) * dy + u * k * dx

        def path(cmds):
            return " ".join(cmd + " ".join("{:.1f},{:.1f}".format(*at(u, v)) for u, v in pts) for cmd, pts in cmds)

        w = max(1.0, p.st.line * 2.2) * min(1.6, max(.7, p.w / 34)) * k
        if shape == "rod":
            _rod(p, *at(0, -1), *at(0, 12), 5.4 * k, p.solid(c, "linear"), r=.5)
        elif shape == "pair":
            for u in (-2.9, 2.9):
                _rod(p, *at(u, -1), *at(u * 1.25, 11.5), 4.8 * k, p.solid(c, "linear"), r=.5)
        elif shape == "coil":
            p.stroke(path((("M", [(-6, -1)]), ("L", [(-6, 8)]), ("C", [(-6, 12.5), (-2, 12.5), (-2, 8)]),
                           ("L", [(-2, 3)]), ("C", [(-2, -.5), (2, -.5), (2, 3)]), ("L", [(2, 8)]),
                           ("C", [(2, 12.5), (6, 12.5), (6, 8)]), ("L", [(6, -1)]))), line, w=w * .8)
        else:
            p.stroke(path((("M", [(0, -1)]), ("L", [(0, 6.2)]), ("M", [(0, 6.2)]), ("L", [(-4.8, 12)]),
                           ("M", [(0, 6.2)]), ("L", [(4.8, 12)]))), line, w=w)
        if drug and _truthy(drug):               # something docked on its tip (a blocking drug, a bound ligand)
            dc = S.resolve_color(drug, p.st, "neutral") if isinstance(drug, str) and drug.lower() not in (
                "true", "yes") else S.mix(p.st.ink, p.st.bg, .1)
            x, y = at(0, 13.4)
            p.circ(x, y, 3.3 * k, p.solid(dc) if p.st.fill == "none" else f'fill="{dc}"')


def _liv_receptor_names(p, recs, R=37.0):
    """The names of the receptors that ask for one ("label": true, or pose "receptor_labels": true): beside
    each tip, in the receptor's colour."""
    every = _truthy(p.p.get("receptor_labels"))
    sz = max(3.4, min(p.st.small_size, p.w * .17))
    for name, col, a, shape, k, drug, lab in recs:
        text = lab if isinstance(lab, str) and lab.strip() and lab.lower() not in ("true", "yes") else name
        if not text or not (every or _truthy(lab)):
            continue
        c = S.resolve_color(col, p.st, "receptor") if col else _receptor_color(p)
        ra = math.radians(a)
        dx, dy = math.cos(ra), math.sin(ra)
        reach = R + (17.5 if drug and _truthy(drug) else 14) * k
        x, y = p.X(50 + reach * dx) + dx * 1.5, p.Y(50 + reach * dy) + dy * sz * .55
        anchor = "start" if dx > .3 else "end" if dx < -.3 else "middle"
        ink = S.darker(c, .15) if p.st.fill != "none" and S.luminance(c) < .75 else p.st.ink
        p.out.append(f'<text x="{f(x)}" y="{f(y + sz * .35)}" font-family="{esc(p.st.font)}" font-size="{f(sz)}" '
                     f'font-weight="bold" text-anchor="{anchor}" fill="{ink}">{_liv_markup(str(text)[:24])}</text>')


def _liv_receptor_parts(pose):
    """Where each named receptor of the pose stands, for part_at: {name: (fx, fy)} (its middle, on the shape)."""
    out = {}
    for name, _, a, _, k, _, _ in _liv_receptors(pose):
        if name:
            ra = math.radians(a)
            out[name.lower()] = (round(.5 + (37 + 8.5 * k) * math.cos(ra) / 100, 3),
                                 round(.5 + (37 + 8.5 * k) * math.sin(ra) / 100, 3))
    return out


# ---- animals: turned round, a darker back
class _LivFlip(Pen):
    """A pen that draws its design mirrored left to right (an animal facing the other way)."""

    def X(self, u):
        return self.x0 + (self.uw - u) * self.w / self.uw

    def rect(self, x, y, w, h, r=None, paint=None):
        Pen.rect(self, x + w, y, w, h, r, paint)


def _liv_faces_left(pose):
    v = str((pose or {}).get("facing") or (pose or {}).get("faces") or "").lower().strip()
    return v in ("left", "l", "west", "back", "other", "mirror", "mirrored")


def _liv_facing(p):
    """The pen itself, or one that mirrors the drawing when the pose says {"facing": "left"} (the animals here
    are drawn facing right)."""
    if not _liv_faces_left(p.p):
        return p
    q = _LivFlip(p.doc, p.x0, p.y0, p.w, p.h, p.color, p.p)
    q.natural, q.out = p.natural, p.out
    q.space(p.uw, p.uh)
    return q


def _liv_back(p):
    """Pose "back": "dark" (or true) -> a darker tone of the animal; a colour -> that colour; else None."""
    v = p.p.get("back")
    if not v or not _truthy(v):
        return None
    if isinstance(v, str) and v.lower().strip() not in ("dark", "darker", "true", "yes", "shaded", "black"):
        return S.resolve_color(v, p.st, "neutral")
    return S.mix(p.color, "#1A1A1A", .72) if isinstance(v, str) and v.lower().strip() == "black" else p.tone(-.55)


def _liv_mirror_parts(name):
    """For part_at: the parts of an animal mirrored when its pose says it faces left."""
    return lambda q: ({k: (round(1 - x, 3), y) for k, (x, y) in PARTS.get(name, {}).items()}
                      if _liv_faces_left(q) else {})


# ---- a protein subunit of one shape; a halo
_LIV_SHAPES = {
    "crescent": "M58,5 C28,3 7,25 7,53 C7,81 31,98 61,96 C85,94 103,80 108,60 C96,71 78,75 65,69 C49,61 45,43 53,31 "
                "C60,21 76,17 92,22 C84,11 71,6 58,5 Z",
    "bean": "M42,9 C66,0 97,15 102,43 C107,71 88,95 62,95 C40,95 24,82 28,63 C30,53 41,50 41,40 C41,29 28,17 42,9 Z",
    "wedge": "M18,19 C32,6 52,12 60,27 C70,12 93,8 104,25 C113,40 102,57 85,59 C83,76 73,94 58,94 C43,94 35,77 "
             "39,60 C21,58 5,35 18,19 Z",
}
_LIV_SHAPE_NAMES = {"crescent": "crescent", "c": "crescent", "horseshoe": "crescent", "cashew": "crescent",
                    "moon": "crescent", "bean": "bean", "kidney": "bean", "oval": "bean", "wedge": "wedge",
                    "y": "wedge", "heart": "wedge", "blob": "blob", "lump": "blob", "flat": "blob",
                    "trefoil": "trefoil", "three": "trefoil", "trimer": "trefoil", "clover": "trefoil"}


def _liv_protein_shape(p, shape):
    col = _pose_colors(p, "colors", [p.color])[0]
    if shape == "trefoil":                       # three round lobes about one middle
        pts = [(60 + (29 + 17 * math.cos(3 * a + math.pi / 2)) * 1.08 * math.cos(a),
                52 + (29 + 17 * math.cos(3 * a + math.pi / 2)) * math.sin(a))
               for a in (i / 30 * 2 * math.pi for i in range(30))]
        d = _segs_path(pts[0], _smooth(pts))
    else:
        d = _LIV_SHAPES.get(shape) or _blob_path(60, 52, 46, k=1, n=7, amp=1.5, ry=33, turn=-.12)
    p.path(d, p.solid(col))
    if shape == "crescent":
        p.shade("M20,40 C24,22 40,12 58,12 C42,18 30,30 26,48 Z", "#FFFFFF", .3)
    if _truthy(p.p.get("cut")):                  # cleaved: a break through the shape
        zig = "M{0},{5} L{1},{6} L{2},{7} L{3},{8} L{4},{9}"
        ys = (10, 30, 48, 66, 94)
        edge = S.darker(col, .4) if p.st.fill != "none" else p.st.ink
        p.stroke(zig.format(58, 68, 56, 66, 58, *ys), p.st.bg, w=max(1.6, p.st.line * 3.4))
        for dx in (-2.6, 2.6):
            p.stroke(zig.format(*(v + dx for v in (58, 68, 56, 66, 58)), *ys), edge, w=_thin(p, .8))


def _liv_glow(p, cx=None, cy=None, r=None):
    """Pose "glow": true or a colour: a soft halo behind the element, strongest at its middle, gone at its rim (a
    ring of short dashes where shapes are outlines only)."""
    v = p.p.get("glow")
    if not v or not _truthy(v):
        return
    col = S.resolve_color(v, p.st, "accent") if isinstance(v, str) and v.lower().strip() not in ("true", "yes") \
        else S.mix(p.color, _c(p, "accent"), .3)
    cx, cy = (p.uw / 2 if cx is None else cx), (p.uh / 2 if cy is None else cy)
    rr = (r or max(p.uw, p.uh) * .78) * min(p.w / p.uw, p.h / p.uh)
    if p.st.fill == "none":
        p.out.append(f'<circle cx="{f(p.X(cx))}" cy="{f(p.Y(cy))}" r="{f(rr * .8)}" fill="none" stroke="{p.st.ink}" '
                     f'stroke-width="{f(max(.3, p.st.line * .5))}" stroke-dasharray="1 2"/>')
        return
    key = "g-glow-" + re.sub(r"[^0-9A-Za-z]", "", col)
    if key not in p.doc.defs:
        p.doc.defs[key] = (f'<radialGradient id="{key}" cx="0.5" cy="0.5" r="0.5">'
                           f'<stop offset="0" stop-color="{col}" stop-opacity="0.75"/>'
                           f'<stop offset="0.5" stop-color="{col}" stop-opacity="0.42"/>'
                           f'<stop offset="1" stop-color="{col}" stop-opacity="0"/></radialGradient>')
    p.out.append(f'<circle class="sc-glow" cx="{f(p.X(cx))}" cy="{f(p.Y(cy))}" r="{f(rr)}" fill="url(#{key})"/>')


# ---- tissue: where the invading rods of epithelium_section lie (x, y, turn) for cells of height ch
def _liv_invaders(ch):
    return ((25, 2 + ch * 2, 4), (43, 4 + ch * 2.75, 28), (62, 6 + ch * 3.45, 12), (26, 2 + ch * 4, -5),
            (45, 3 + ch * 1.2, 24), (66, 5 + ch * 5.1, 10))


def _liv_tissue_parts(pose):
    n = _count(pose.get("cells"), 6, 3, 10) or 6
    rods = _liv_invaders(106 / n)
    k = max(1, min(3, _count(pose.get("invaders"), 3, 1, 6) or 3))
    out = {"invader": (rods[0][0] / 100, round(rods[0][1] / 110, 3)),
           "pamps": (rods[k - 1][0] / 100, round(rods[k - 1][1] / 110, 3))}
    out.update({"invaders": out["invader"], "invading cell": out["invader"], "bacterium": out["invader"],
                "bacteria": out["invader"], "pamp": out["pamps"], "microbe": out["invader"]})
    return out


# ---- insects as silhouettes that read at a few millimetres
def _liv_small(p):
    v = p.p.get("simple", p.p.get("silhouette"))
    return _truthy(v) if v is not None else p.w < 17


def _liv_mosquito_small(p):
    body = p.nat("#5E4E42")
    ink = p.st.fill == "none"
    dark = S.darker(body, .35) if not ink else p.st.ink
    w = max(.5, p.w * .042)
    fill = f'fill="{dark}"' if not ink else p.solid()
    p.stroke("M80,66 L58,96 L40,134 M90,70 L92,104 L84,136 M100,66 L130,50 L152,92 L170,134", dark, w=w)
    p.stroke("M54,54 L14,88", dark, w=w * 1.15)                                   # the proboscis
    p.stroke("M58,40 C50,26 38,20 26,24", dark, w=w * .7)                         # one antenna
    wing = p.nat("#E3ECF2") if p.natural else p.tone(.55)
    p.path("M90,48 C104,12 150,2 184,18 C166,44 126,58 94,58 Z",
           p.solid(wing) if ink else f'fill="{wing}" stroke="{dark}" stroke-width="{f(w * .7)}" '
                                     f'stroke-linejoin="round"')
    p.path("M94,50 C124,48 158,60 184,82 C156,92 120,88 94,72 Z", fill)           # abdomen
    p.ell(86, 60, 21, 19, fill)                                                   # thorax
    p.circ(58, 48, 12, fill)                                                      # head


def _liv_fly_small(p):
    tan = p.nat("#D39A45")
    ink = p.st.fill == "none"
    dark = S.darker(tan, .6) if not ink else p.st.ink
    red = p.nat("#C93A2E") if p.natural else S.darker(p.color, .3)
    w = max(.5, p.w * .045)
    cx = 80
    d = ""
    for sg in (-1, 1):
        d += (f"M{cx + sg * 12},48 L{cx + sg * 38},36 L{cx + sg * 50},14 M{cx + sg * 14},60 L{cx + sg * 46},54 "
              f"L{cx + sg * 68},66 M{cx + sg * 10},72 L{cx + sg * 30},100 L{cx + sg * 34},128 ")
    p.stroke(d, dark, w=w)
    wing = p.nat("#E3ECF2") if p.natural else p.tone(.55)
    for sg in (-1, 1):
        p.path(f"M{cx + sg * 6},56 C{cx + sg * 40},50 {cx + sg * 76},84 {cx + sg * 76},118 "
               f"C{cx + sg * 76},140 {cx + sg * 54},148 {cx + sg * 40},134 C{cx + sg * 20},116 {cx + sg * 6},88 "
               f"{cx + sg * 4},66 Z",
               p.solid(wing) if ink else f'fill="{wing}" fill-opacity="0.9" stroke="{dark}" '
                                         f'stroke-width="{f(w * .7)}" stroke-linejoin="round"')
    body = f'fill="{tan}" stroke="{dark}" stroke-width="{f(w * .7)}"' if not ink else p.solid()
    p.path(f"M{cx},68 C{cx + 20},68 {cx + 26},96 {cx + 20},116 C{cx + 15},132 {cx + 6},142 {cx},142 "
           f"C{cx - 6},142 {cx - 15},132 {cx - 20},116 C{cx - 26},96 {cx - 20},68 {cx},68 Z", body)
    if not ink:
        for y, hw in ((100, 21), (118, 17)):
            p.stroke(f"M{cx - hw},{y} L{cx + hw},{y}", dark, w=w * 1.2)
    p.ell(cx, 56, 21, 21, body)
    p.ell(cx, 28, 15, 12, body)
    for sg in (-1, 1):
        p.ell(cx + sg * 16, 28, 9.5, 12, f'fill="{red}"' if not ink else p.solid())


_LIVING_PARTS = {
    "coronavirus": {"s left": (.12, .28), "s right": (.88, .28), "spike left": (.12, .28), "spike right": (.88, .28),
                    "s top": (.72, .06), "s bottom": (.28, .94), "m left": (.21, .5), "m right": (.79, .5),
                    "e left": (.19, .583), "e right": (.736, .736), "e top": (.586, .178), "n left": (.373, .422),
                    "n right": (.646, .47), "rna right": (.55, .5), "rna left": (.5, .45)},
    "epithelium_section": _liv_tissue_parts({}),
    "gpcr": {"binder": (.815, .995), "nanobody": (.815, .995), "g protein": (.815, .995), "bilayer": (-.07, .45),
             "membrane": (-.07, .45), "lipid": (-.07, .45)},
}


# glyph -> fn(pose) -> {part: (fx, fy)}: parts that a pose of this block adds or moves
_LIV_POSED = {name: _liv_receptor_parts for name in ("b_cell", "t_cell", "round_cell", "disc")}
_LIV_POSED.update({name: _liv_mirror_parts(name) for name in ("mouse", "rat")})
_LIV_POSED["epithelium_section"] = _liv_tissue_parts


def _liv_join_parts(parts, posed):
    """The tables of PARTS with _LIVING_PARTS added to the parts an element already names (for PARTS.update);
    and it sets the posed parts of this block after those part_at already knows for the same element."""
    for name, fn in _LIV_POSED.items():
        old = posed.get(name)
        posed[name] = (lambda q, old=old, fn=fn: {**(old(q) if old else {}), **fn(q)})
    return {k: {**parts.get(k, {}), **v} for k, v in _LIVING_PARTS.items()}


# ================================================================== organelles
# Each organelle is a membrane band round its lumen (the cell kit's _membraned) and names its parts: pose
# "colors": {"membrane", "lumen", ...}. Drawn large (Pen.rich), its inner structure shows.
def _org_memb(p, r, cx=50, cy=50, path=None, lumen=None):
    """A round organelle's membrane band and lumen: (membrane colour, lumen colour)."""
    light = S.luminance(p.st.bg) > .4
    memb = p.part("membrane", S.tone(p.color, -.05 if light else .07, chroma=1.12))
    lum = p.part("lumen", lumen or S.tone(p.color, .05 if light else -.01, chroma=.72))
    _membraned(p, path or _ell_path(cx, cy, r, r), cx, cy, r, memb=memb, cyto=lum)
    return memb, lum


def _bilayer(p, cx, cy, r, memb, lum, bt=None):
    """Drawn large: the membrane as a lipid bilayer, bt units thick: a ring of tails (part "tails") between two
    rows of round heads (part "heads"), the lumen inside."""
    bt = bt or r * .2
    heads = p.part("heads", S.tone(memb, -.07 if S.luminance(p.st.bg) > .4 else .06, chroma=1.15))
    tails = p.part("tails", S.mix(memb, p.st.bg, .45))
    p.circ(cx, cy, r, p.solid(tails))
    p.circ(cx, cy, r - bt, p.solid(lum) if p.st.fill == "none" else p.fill_only(lum))
    if p.st.fill == "none":
        return
    hr = bt * .19
    for rr in (r - hr, r - bt + hr):
        n = int(2 * math.pi * rr / (hr * 2.35))
        for i in range(n):
            a = i / n * 2 * math.pi
            p.circ(cx + rr * math.cos(a), cy + rr * math.sin(a), hr, p.fill_only(heads))


@glyph("nucleus", "organelles", "Nucleus", 36, 30, "nucleus", aliases=("nuclear envelope",))
def _nucleus(p):
    """The nucleus: its envelope (part "envelope") round the nucleoplasm, chromatin patches (part "chromatin")
    and a nucleolus (part "nucleolus"); drawn large, the double envelope pierced by nuclear pores (part "pores")
    and heterochromatin lining it. pose: {"plain": true} draws one plain disc: no inner line, no nucleolus."""
    if _truthy(p.p.get("plain")):
        return p.ell(50, 50, 47, 46, p.paint() if p.st.fill == "none" else
                     f'fill="{p.color}" stroke="{S.darker(p.color, .14)}" stroke-width="{f(max(.4, p.st.stroke))}"')
    env = p.part("envelope", p.part("membrane", S.tone(p.color, -.09 if S.luminance(p.st.bg) > .4 else .08,
                                                       chroma=1.05)))
    plasm = p.part("nucleoplasm", S.tone(p.color, .04, chroma=.85))
    _membraned(p, _ell_path(50, 50, 47, 46), 50, 50, (47, 46), memb=env, cyto=plasm)
    line = p.st.fill == "none"
    ch = p.part("chromatin", S.tone(p.color, -.07, chroma=1.1))
    nuc = p.part("nucleolus", S.tone(p.color, -.2, chroma=1.15))
    if p.rich and not line:
        t = max(.9, min(2.8, .05 * min(p.w, p.h))) / _unit_pt(p)
        p.ell(50, 50, 47 - t * .5, 46 - t * .5, f'fill="none" stroke="{plasm}" stroke-width="{f(_thin(p, .45))}"')
        for i in range(10):                              # heterochromatin along the envelope
            a = i / 10 * 2 * math.pi + .35
            if i % 3 != 2:
                p.path(_blob_path(50 + 36 * math.cos(a), 50 + 35 * math.sin(a), 5.2, k=i, n=5, amp=1.8, ry=3.4,
                                  turn=a + math.pi / 2), p.fill_only(ch))
        for i, (x, y, r) in enumerate(((34, 56, 6), (46, 70, 4.5), (66, 66, 5), (30, 40, 4))):
            p.path(_blob_path(x, y, r, k=i + 3, n=6, amp=1.6), p.fill_only(ch))
        pore = p.part("pores", S.tone(env, -.16, chroma=1.1))
        for i in range(16):
            a = i / 16 * 2 * math.pi + .1
            p.ell(50 + (47 - t * .5) * math.cos(a), 50 + (46 - t * .5) * math.sin(a), t * .55, t * .55,
                  p.fill_only(pore))
        p.ell(60, 42, 13, 12, p.fill_only(nuc))
        p.ell(57, 40, 4.6, 4.2, p.fill_only(S.tone(nuc, .1, chroma=.8)))
    else:
        for i, (x, y, r) in enumerate(((34, 58, 7), (62, 66, 5))):
            if not line:
                p.path(_blob_path(x, y, r, k=i, n=6, amp=1.5), p.fill_only(ch))
        p.ell(60, 42, 13, 12, p.solid(nuc) if line else p.fill_only(nuc))


@glyph("mitochondrion", "organelles", "Mitochondrion", 36, 18, "mitochondrion", aliases=("mitochondria", "mito"))
def _mito(p):
    if _a7_mito_posed(p):                           # the cristae by default; pose "cristae": false for a plain
        return                                      # capsule with a wavy line (see _a7_mito_posed)
    p.rect(2, 6, 96, 88, 45, p.solid(p.part("membrane", p.color)))
    p.stroke("M12,50 C16,20 22,20 24,50 C26,80 32,80 36,50 C38,20 44,20 48,50 C50,80 56,80 60,50 C62,20 68,20 72,50 "
             "C74,80 80,80 84,50 C86,30 88,30 90,40", p.part("folds", S.darker(p.color, .35)), w=max(.4, p.st.stroke))


@glyph("er", "organelles", "Endoplasmic reticulum", 40, 24, "organelle", aliases=("endoplasmic reticulum", "rough er"))
def _er(p):
    for i, y in enumerate((14, 40, 66)):
        p.path(f"M4,{y} C20,{y - 8} 34,{y + 8} 50,{y} C66,{y - 8} 80,{y + 8} 96,{y} L96,{y + 14} "
               f"C80,{y + 22} 66,{y + 6} 50,{y + 14} C34,{y + 22} 20,{y + 6} 4,{y + 14} Z",
               p.paint(p.tone(.08 * i)))


@glyph("golgi", "organelles", "Golgi apparatus", 36, 26, "organelle", aliases=("golgi",))
def _golgi(p):
    """The Golgi apparatus: a stack of curved cisternae (part "cisternae"), the cis face on top a paler tone,
    vesicles budding from the trans face below (part "vesicles"); drawn large, each cisterna swollen at its
    rims with its lumen showing (part "lumen"), vesicles budding from the rims."""
    p.space(100, 72)
    base = p.part("cisternae", p.color)
    ves = p.part("vesicles", S.tone(base, -.04, chroma=1.05))
    line = p.st.fill == "none"
    n = 5 if p.rich else 4
    tw = 6.2 if p.rich else 8.0
    for i in range(n):
        y = 18 + i * (44 / (n - 1)) if n > 1 else 30
        x0, x1 = 10 + i * 4, 90 - i * 4
        col = base if i == 2 else S.tone(base, .07 - .035 * i, chroma=.85 + .06 * i)
        d = f"M{x0},{y + 2} Q50,{y - 20} {x1},{y + 2}"
        _cell_tube(p, d, tw, col)
        if p.rich:
            for x in (x0, x1):
                p.circ(x, y + 2.4, tw * .62, p.solid(col))
            if not line:
                p.stroke(f"M{x0 + 7},{y + .5} Q50,{y - 18.5} {x1 - 7},{y + .5}",
                         p.part("lumen", S.tone(base, .14, chroma=.6)), w=_thin(p, .6))
    vs = ((6, 66, 4.6), (94, 64, 4.2), (20, 70, 3.6)) if not p.rich else \
        ((8, 66, 3.8), (92, 64, 3.6), (24, 70, 3.2), (76, 70, 3.4), (50, 68, 3.6), (4, 14, 3), (96, 12, 3.2),
         (38, 66, 2.6))
    for x, y, r in vs:
        p.circ(x, y, r, p.solid(ves))


@glyph("vesicle", "organelles", "Vesicle", 14, 14, "organelle", aliases=("secretory vesicle", "liposome"))
def _vesicle(p):
    """A vesicle: a membrane (part "membrane") round its lumen (part "lumen"); drawn large, the membrane as a
    bilayer (part "tails") and its cargo inside (part "cargo")."""
    if p.rich:
        light = S.luminance(p.st.bg) > .4
        _bilayer(p, 50, 50, 47, p.part("membrane", S.tone(p.color, -.05 if light else .07, chroma=1.12)),
                 p.part("lumen", S.tone(p.color, .05 if light else -.01, chroma=.72)), 9)
        cargo = p.part("cargo", S.tone(p.st.color("small_molecule"), 0, chroma=.9))
        for x, y, r in ((40, 42, 5), (58, 38, 4), (56, 58, 5.5), (40, 60, 3.6), (66, 50, 3.2)):
            p.circ(x, y, r, p.solid(cargo))
    else:
        _org_memb(p, 46)


@glyph("exosome", "organelles", "Extracellular vesicle", 14, 14, "organelle", aliases=("ev", "exosomes"))
def _exo(p):
    """An extracellular vesicle: a small membrane sac (parts "membrane", "lumen") studded with surface proteins
    (part "receptor"); drawn large, the bilayer and its cargo of RNA (part "rna") and proteins (part
    "cargo")."""
    line = p.st.fill == "none"
    rec = p.part("receptor", S.tone(p.st.color("receptor"), .1, chroma=.75))
    n = 8 if not p.rich else 12
    for i in range(n):
        a = i / n * 2 * math.pi
        x, y = 50 + 43 * math.cos(a), 50 + 43 * math.sin(a)
        if p.rich:
            p.path(_xf("M0,-3 L7,-3.6 C10.5,-3.6 10.5,3.6 7,3.6 L0,3 Z", x, y, math.degrees(a)), p.solid(rec))
        else:
            p.circ(x, y, 7, p.solid(rec))
    if p.rich:
        light = S.luminance(p.st.bg) > .4
        _bilayer(p, 50, 50, 42, p.part("membrane", S.tone(p.color, -.05 if light else .07, chroma=1.12)),
                 p.part("lumen", S.tone(p.color, .05 if light else -.01, chroma=.72)), 8.5)
    else:
        _org_memb(p, 44)
    if p.rich:
        if not line:
            p.stroke("M34,50 C38,40 44,60 50,50 C56,40 62,60 66,50", p.part("rna", p.st.color("rna")),
                     w=_thin(p, 1.4))
        cargo = p.part("cargo", S.tone(p.st.color("protein"), .05, chroma=.8))
        for x, y, r in ((44, 34, 4.2), (60, 66, 4.6), (38, 64, 3.4), (62, 34, 3)):
            p.circ(x, y, r, p.solid(cargo))


@glyph("endosome", "organelles", "Endosome", 22, 22, "organelle", aliases=("multivesicular body", "mvb"))
def _endosome(p):
    """An endosome: a membrane sac (parts "membrane", "lumen") holding small intraluminal vesicles (part
    "vesicles"); drawn large, a multivesicular body, each inner vesicle with its membrane and cargo, a
    recycling tubule at one side."""
    if p.rich:
        _cell_tube(p, "M80,26 C88,18 92,12 97,6", 8, p.part("membrane", S.tone(p.color, -.05, chroma=1.12)))
        body = _blob_path(48, 52, 42, k=3, n=8, amp=.55)
        memb = _org_memb(p, 42, 48, 52, path=body)[0]
    else:
        memb = _org_memb(p, 46)[0]
    ilv = p.part("vesicles", S.tone(p.color, .16, chroma=.55))
    places = ((36, 40, 10), (60, 36, 10), (52, 62, 10), (34, 64, 10)) if not p.rich else \
        ((32, 40, 7.5), (52, 32, 7), (68, 46, 8), (44, 56, 8.5), (62, 66, 7), (30, 64, 7), (46, 76, 6))
    cargo = p.part("cargo", S.tone(p.st.color("protein"), .05, chroma=.8))
    for i, (x, y, r) in enumerate(places):
        if p.rich:
            p.circ(x, y, r, p.solid(memb))
            if p.st.fill != "none":
                p.circ(x, y, r * .72, p.fill_only(ilv))
                p.circ(x + r * .15, y - r * .1, r * .26, p.fill_only(cargo))
        else:
            p.circ(x, y, r, p.paint(ilv))


@glyph("lysosome", "organelles", "Lysosome", 18, 18, "accent", aliases=("lysosomes",))
def _lyso(p):
    """A lysosome: a membrane (part "membrane") round an acidic lumen (part "lumen") full of hydrolases (part
    "enzymes"); drawn large, proton pumps on the membrane (part "pumps") and dense half-digested material
    (part "cargo")."""
    line = p.st.fill == "none"
    if p.rich:
        pump = p.part("pumps", S.tone(p.st.color("kinase"), 0, chroma=.9))
        for i in range(7):
            a = i / 7 * 2 * math.pi + .3
            x, y = 50 + 44 * math.cos(a), 50 + 44 * math.sin(a)
            p.circ(x + 3 * math.cos(a), y + 3 * math.sin(a), 4.2, p.solid(pump))
    _org_memb(p, 44 if p.rich else 46, lumen=S.tone(p.color, .12, chroma=.75))
    enz = p.part("enzymes", S.tone(p.color, -.12, chroma=1.05))
    if p.rich:
        cargo = p.part("cargo", S.tone(p.color, -.1, chroma=.9))
        for i, (x, y, r) in enumerate(((44, 44, 10), (62, 60, 7), (36, 64, 6))):
            p.path(_blob_path(x, y, r, k=i, n=6, amp=2.2), p.solid(cargo))
        for x, y in ((60, 34), (70, 46), (30, 46), (52, 72), (66, 72), (46, 26), (28, 58)):
            p.circ(x, y, 2.6, p.solid(enz) if line else p.fill_only(enz))
    else:
        for x, y in ((38, 40), (60, 36), (54, 62), (34, 62), (66, 54)):
            p.circ(x, y, 4.5, p.solid(enz))


@glyph("autophagosome", "organelles", "Autophagosome", 24, 22, "organelle", aliases=("autophagy",))
def _autophagosome(p):
    """An autophagosome: a double membrane (parts "membrane", "inner membrane") closed round a piece of cytoplasm
    with its cargo (part "cargo": a worn mitochondrion; drawn large, ribosomes and a protein aggregate with it)."""
    memb = p.part("membrane", p.color)
    gap = p.part("lumen", S.tone(p.color, .1, chroma=.6))
    _membraned(p, _ell_path(50, 50, 48, 46), 50, 50, (48, 46), memb=memb, cyto=gap)
    inner = p.part("inner membrane", S.tone(p.color, -.03))
    cyt = p.part("cytoplasm", S.tone(p.color, .16, chroma=.45))
    _membraned(p, _ell_path(50, 50, 39, 37), 50, 50, (39, 37), memb=inner, cyto=cyt)
    cargo = p.part("cargo", _c(p, "mitochondrion"))
    if p.rich:
        _mini_mito(p, 44, 44, 34, 15, -18, cargo)
        agg = S.tone(p.st.color("protein"), .02, chroma=.8)
        for i, (x, y, r) in enumerate(((64, 62, 6), (70, 56, 4), (58, 68, 3.6))):
            p.path(_blob_path(x, y, r, k=i, n=6, amp=1.5), p.solid(agg))
        if p.st.fill != "none":
            for x, y in ((34, 64), (40, 70), (48, 66), (70, 36), (64, 30), (30, 50)):
                p.dot(x, y, 1.5, _org_cols(p)["ribosomes"])
    else:
        p.ell(44, 46, 16, 10, p.paint(cargo))


# ================================================================== microbes
# Microbes share a small kit: a detail drawn flat inside a shape with no outline of its own (_fl), dots, a capsule
# path, and the ten front faces of an icosahedral capsid. An icon is a few clean shapes; drawn large (Pen.rich) a
# microbe shows what it is made of: a bacterium its nucleoid, ribosomes, pili and flagellum, a capsid its faces
# and capsomeres. Every part takes pose "colors".
def _rich(p):
    """Pen.rich for a long element (a rod, a strand): drawn 80 pt long it is a figure's subject too, though its
    short side is under DETAIL_PT. Pose "detail" decides as for any element."""
    d = str(p.p.get("detail", "")).strip().lower()
    return p.rich if d else p.rich or max(p.w, p.h) >= 2 * DETAIL_PT


def _tn(p, c, dL, chroma=.88):
    """A darker tone of a part's colour for a detail on it (a pocket, a nucleoid), its chroma eased so that it
    stays within the soft rule."""
    t = S.tone(c, dL, chroma)
    return S.soften(t, p.st.dark) if getattr(p.st, "soft", True) else t


def _soft(p, c):
    """A colour an element carries itself, drawn soft like the style's own (Pen.nat without taking the element's
    colour when it was given one: for marks whose colours mean something, such as on and off)."""
    return S.soften(c, p.st.dark) if getattr(p.st, "soft", True) else c


def _edge_of(p, c):
    """The outline colour of a part of colour c, as the style draws outlines."""
    st = p.st
    if st.fill == "none" or st.outline == "ink":
        return st.edge or st.ink
    return S.edge_tone(c) if st.outline == "tone" else S.darker(c, .38)


def _fl(p, d, col):
    """A detail inside a shape: one flat tone, no outline (an outline-only style draws it as a thin line)."""
    if p.st.fill == "none":
        p.out.append(f'<path d="{p.d(d)}" fill="none" stroke="{p.st.ink}" stroke-width="{f(_thin(p, .5))}"/>')
    else:
        p.out.append(f'<path d="{p.d(d)}" fill="{col}"/>')


def _dots(p, pts, r, col):
    """Small flat dots (ribosomes, granules) of radius r design units, no outline."""
    if p.st.fill == "none":
        col = p.st.ink
    k = min(p.w / p.uw, p.h / p.uh)
    p.out.append("".join(f'<circle cx="{f(p.X(x))}" cy="{f(p.Y(y))}" r="{f(r * k)}" fill="{col}"/>'
                         for x, y in pts))


def _pill(x0, y0, x1, y1):
    """A capsule filling the box (x0, y0)-(x1, y1), round at its two short ends."""
    if x1 - x0 < y1 - y0:
        return _map_xy(_pill(y0, x0, y1, x1), lambda x, y: (y, x))
    r = (y1 - y0) / 2
    k = .5523 * r
    return (f"M{x0 + r:.1f},{y0:.1f} L{x1 - r:.1f},{y0:.1f} C{x1 - r + k:.1f},{y0:.1f} {x1:.1f},{y0 + r - k:.1f} "
            f"{x1:.1f},{y0 + r:.1f} C{x1:.1f},{y0 + r + k:.1f} {x1 - r + k:.1f},{y1:.1f} {x1 - r:.1f},{y1:.1f} "
            f"L{x0 + r:.1f},{y1:.1f} C{x0 + r - k:.1f},{y1:.1f} {x0:.1f},{y0 + r + k:.1f} {x0:.1f},{y0 + r:.1f} "
            f"C{x0:.1f},{y0 + r - k:.1f} {x0 + r - k:.1f},{y0:.1f} {x0 + r:.1f},{y0:.1f} Z")


def _map_xy(d, fn):
    """A path of absolute M L C Z commands with each point moved by fn(x, y)."""
    out = []
    for cmd, args in _CMD.findall(d):
        nums = [float(n) for n in _NUM.findall(args)]
        pts = [fn(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]
        out.append(cmd.upper() + " ".join(f"{x:.1f},{y:.1f}" for x, y in pts))
    return " ".join(out)


def _ep(cx, cy, rx, ry):
    """An ellipse as a path of four cubic arcs."""
    k = .5523
    return (f"M{cx + rx:.1f},{cy:.1f} C{cx + rx:.1f},{cy + ry * k:.1f} {cx + rx * k:.1f},{cy + ry:.1f} {cx:.1f},{cy + ry:.1f} "
            f"C{cx - rx * k:.1f},{cy + ry:.1f} {cx - rx:.1f},{cy + ry * k:.1f} {cx - rx:.1f},{cy:.1f} "
            f"C{cx - rx:.1f},{cy - ry * k:.1f} {cx - rx * k:.1f},{cy - ry:.1f} {cx:.1f},{cy - ry:.1f} "
            f"C{cx + rx * k:.1f},{cy - ry:.1f} {cx + rx:.1f},{cy - ry * k:.1f} {cx + rx:.1f},{cy:.1f} Z")


def _poly(pts):
    return "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + " Z"


def _wave(x0, x1, y, amp, waves, n=40, grow=.35):
    """An open wavy line from (x0, y) to (x1, y), its swing growing from the root (a flagellum, a tail)."""
    pts = []
    for i in range(n + 1):
        t = i / n
        pts.append((x0 + (x1 - x0) * t, y + amp * min(1, t / grow if grow else 1) * math.sin(t * waves * 2 * math.pi)))
    return "M" + " L".join(f"{x:.1f},{y_:.1f}" for x, y_ in pts)


def _tangle(cx, cy, rx, ry, loops=7, wob=.28, n=None, k=0):
    """A closed coil of curls round an oval (a nucleoid, a genome packed in a capsid): a point running round the
    oval while it turns on a small circle, loops times, so the line curls over itself."""
    n = n or loops * 10
    a = min(rx, ry) * .32
    pts = []
    for i in range(n):
        t = i / n * 2 * math.pi
        u = loops * t + k + .7 * math.sin(2 * t + k)
        big = 1 + wob * math.sin(3 * t + k)                     # the oval a little uneven
        curl = a * (.78 + .34 * math.sin(2 * t + 2 * k + 1))    # and the curls of uneven size
        pts.append((cx + (rx - a * .6) * big * math.cos(t) + curl * math.cos(u),
                    cy + (ry - a * .6) * big * math.sin(t) + curl * math.sin(u)))
    return _segs_path(pts[0], _smooth(pts))


_LIGHT = (-.6, -.8)                      # the light falls from the upper left


def _icosa(cx, cy, R, ri=.6):
    """The outline (a hexagon) and the ten front faces of an icosahedron seen down a threefold axis:
    [(points, facing)], facing -1 (away from the light) .. 1 (towards it)."""
    H = [(cx + R * math.cos(math.radians(-90 + 60 * k)), cy + R * math.sin(math.radians(-90 + 60 * k)))
         for k in range(6)]
    I = [(cx + R * ri * math.cos(math.radians(-90 + 120 * j)), cy + R * ri * math.sin(math.radians(-90 + 120 * j)))
         for j in range(3)]
    tris = [(I[0], I[1], I[2]), (I[0], I[1], H[1]), (I[1], I[2], H[3]), (I[2], I[0], H[5]), (I[0], H[0], H[1]),
            (I[0], H[5], H[0]), (I[1], H[1], H[2]), (I[1], H[2], H[3]), (I[2], H[3], H[4]), (I[2], H[4], H[5])]
    faces = []
    for t in tris:
        gx, gy = sum(q[0] for q in t) / 3 - cx, sum(q[1] for q in t) / 3 - cy
        faces.append((t, max(-1, min(1, (gx * _LIGHT[0] + gy * _LIGHT[1]) / (R * .62)))))
    return H, faces


def _capsid(p, cx, cy, R, col, rich, bumps=6, cut=None, genome=None):
    """An icosahedral capsid: the hexagon outlined as the style draws it, its faces in flat tones by how they face
    the light, and drawn large the capsomeres on each face. cut: the faces (indices) left open, showing the
    genome (its colour) packed inside."""
    H, faces = _icosa(cx, cy, R)
    ink = p.st.fill == "none"
    p.path(_poly(H), p.solid(col))
    if ink:
        p.stroke(" ".join(_poly(t) for t, _ in faces), p.st.ink, w=_thin(p, .5))
        return
    edge = _edge_of(p, col)
    steps = 5 if rich else 3
    inside = _tn(p, col, -.24)
    for i, (t, face) in enumerate(faces):
        if cut and i in cut:
            _fl(p, _poly(t), inside)
            continue
        q = round(face * (steps // 2)) / (steps // 2)
        _fl(p, _poly(t), S.tone(col, .07 * q, chroma=1 - .06 * q))
    if cut and genome:
        pts = [q for i in cut for q in faces[i][0]]
        gx, gy = sum(q[0] for q in pts) / len(pts), sum(q[1] for q in pts) / len(pts)
        p.stroke(_tangle(gx, gy + R * .02, R * .17, R * .16, loops=9, wob=.12, k=1), genome, w=_thin(p, .9))
    if rich:
        for i, (t, face) in enumerate(faces):
            if cut and i in cut:
                continue
            (ax, ay), (bx, by), (qx, qy) = t
            per = math.hypot(bx - ax, by - ay) + math.hypot(qx - bx, qy - by) + math.hypot(ax - qx, ay - qy)
            size = 2 * abs((bx - ax) * (qy - ay) - (qx - ax) * (by - ay)) / per       # twice the inradius
            tone = S.tone(col, .07 * round(face * (steps // 2)) / (steps // 2) + .05, chroma=.9)
            bary = ((4, 1, 1), (1, 4, 1), (1, 1, 4), (2.5, 2.5, 1), (1, 2.5, 2.5), (2.5, 1, 2.5)) if bumps > 3 else \
                ((2.9, 1.55, 1.55), (1.55, 2.9, 1.55), (1.55, 1.55, 2.9))
            _dots(p, [((u * ax + v * bx + w_ * qx) / 6, (u * ay + v * by + w_ * qy) / 6) for u, v, w_ in bary],
                  size * (.115 if bumps > 3 else .16), tone)
    d = " ".join(f"M{a[0]:.1f},{a[1]:.1f} L{b[0]:.1f},{b[1]:.1f}" for t, _ in faces for a, b in ((t[0], t[1]),
                                                                                              (t[1], t[2])))
    p.stroke(d, S.mix(edge, col, .35), w=_thin(p, .55 if rich else .45))
    p.path(_poly(H), f'fill="none" stroke="{edge}" stroke-width="{f(max(p.st.stroke, .4))}" '
                     f'stroke-linejoin="round"' if p.st.stroke else 'fill="none"')
    if cut:                                  # the cut edge of the shell, a band of the capsid's own tone
        rim = set()
        for i in cut:
            t = faces[i][0]
            for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
                shared = sum(1 for j, (u, _) in enumerate(faces) if j not in cut and a in u and b in u)
                if shared:
                    rim.add((a, b))
        d = " ".join(f"M{a[0]:.1f},{a[1]:.1f} L{b[0]:.1f},{b[1]:.1f}" for a, b in rim)
        p.stroke(d, _tn(p, col, -.03), w=p.sx(R * .06))
        p.stroke(d, edge, w=_thin(p, .5))


@glyph("bacterium", "microbes", "Bacterium", 40, 18, "pathogen", aliases=("bacteria", "e. coli", "rod", "bacillus"))
def _bact(p):
    """A rod: the cell wall round a paler cytoplasm, a flagellum at one pole. Drawn large it shows the inner
    membrane, the nucleoid, ribosomes, a small plasmid and pili. pose: "capsule": true (a slime capsule round it);
    "colors": {"wall", "membrane", "cytoplasm", "nucleoid", "ribosomes", "pili", "flagellum", "capsule"}."""
    if p.p and _a8_bact_flat(p):                    # pose {"style": "flat", "length": 5}: a plain long rod
        return
    p.space(200, 90)
    rich = _rich(p) and not p.doc.flat             # a figure asking for the plain body gets no small parts
    ink = p.st.fill == "none"
    wall = p.part("wall", p.color)
    cyto = p.part("cytoplasm", S.tone(wall, .12, chroma=.6))
    flag = p.part("flagellum", _edge_of(p, wall))
    cap = p.part("capsule", None)
    x0, y0, x1, y1 = (14, 18, 146, 72) if rich else (6, 14, 150, 76)
    if cap or _truthy(p.p.get("capsule")):
        p.path(_pill(x0 - 9, y0 - 9, x1 + 9, y1 + 9), p.solid(cap or S.tone(wall, .24, chroma=.35)))
    p.stroke(_wave(x1 - 4, 198, 45, 9 if rich else 11, 2.2 if rich else 1.6),
             p.st.ink if ink else flag, w=max(_thin(p, 1.1), p.sx(2.4 if rich else 4)))
    if rich:                                       # pili: short straight hairs all round
        pili = p.part("pili", S.mix(_edge_of(p, wall), wall, .3))
        d = ""
        for i in range(13):
            x = x0 + 22 + i * (x1 - x0 - 44) / 12
            lean = (i % 3 - 1) * 3
            d += f"M{x:.1f},{y0 + 2} L{x + lean:.1f},{y0 - 9 - (i % 2) * 2} M{x + 4:.1f},{y1 - 2} " \
                 f"L{x + 4 - lean:.1f},{y1 + 9 + ((i + 1) % 2) * 2} "
        for a in (150, 180, 210):
            r = math.radians(a)
            d += f"M{x0 + 27 + 24 * math.cos(r):.1f},{45 + 24 * math.sin(r):.1f} " \
                 f"L{x0 + 27 + 35 * math.cos(r):.1f},{45 + 35 * math.sin(r):.1f} "
        p.stroke(d, p.st.ink if ink else pili, w=_thin(p, .6))
    p.rect(x0, y0, x1 - x0, y1 - y0, 100, p.solid(wall, "linear"))
    b = 5.5 if rich else 6.5
    _fl(p, _pill(x0 + b, y0 + b, x1 - b, y1 - b), cyto)
    if not rich:
        return
    mem = p.part("membrane", _tn(p, wall, -.1))
    p.stroke(_pill(x0 + b, y0 + b, x1 - b, y1 - b), p.st.ink if ink else mem, w=_thin(p, .7))
    nuc = p.part("nucleoid", _tn(p, wall, -.16))
    if not ink:
        _fl(p, _blob_path(80, 45, 34, k=2, amp=1.2, ry=12), _tn(p, cyto, -.035))
    p.stroke(_tangle(80, 45, 30, 11, loops=12, wob=.14, k=1), p.st.ink if ink else nuc, w=_thin(p, .75))
    p.stroke(_ep(124, 36, 5, 4), p.st.ink if ink else nuc, w=_thin(p, .7))           # a plasmid
    ribo = p.part("ribosomes", _tn(p, cyto, -.2))
    _dots(p, [(30, 34), (38, 52), (30, 58), (44, 30), (46, 62), (56, 57), (108, 30), (118, 52), (128, 58),
              (112, 62), (134, 46), (98, 60), (66, 29), (92, 29), (24, 45), (104, 44), (57, 36)], 2.1, ribo)
    _fl(p, _pill(x0 + 18, y0 + b + 1.6, x1 - 18, y0 + b + 3.4), S.tone(cyto, .06))      # the lit rim inside


@glyph("cocci", "microbes", "Cocci", 30, 24, "pathogen", aliases=("staphylococcus", "streptococcus", "coccus"))
def _cocci(p):
    """A cluster of round cells, each a wall round a paler cytoplasm; drawn large each shows its nucleoid and
    ribosomes, and one is dividing. pose: "colors": {"wall", "cytoplasm", "nucleoid", "ribosomes"}."""
    p.space(150, 120)
    rich = p.rich
    ink = p.st.fill == "none"
    wall = p.part("wall", p.color)
    cyto = p.part("cytoplasm", S.tone(wall, .12, chroma=.6))
    nuc = p.part("nucleoid", _tn(p, wall, -.16)) if rich else None
    ribo = p.part("ribosomes", _tn(p, cyto, -.2)) if rich else None
    r = 25
    for i, (x, y) in enumerate(((40, 42), (84, 30), (118, 60), (54, 86), (96, 90))):
        p.circ(x, y, r, p.solid(wall))
        _fl(p, _ep(x, y, r - 5, r - 5), cyto)
        if not rich:
            continue
        if i == 2:                                  # dividing: the new wall grows in across the middle
            p.stroke(f"M{x - r + 5},{y} C{x - 8},{y - 2} {x + 8},{y + 2} {x + r - 5},{y}", p.st.ink if ink else
                     S.mix(_edge_of(p, wall), wall, .3), w=_thin(p, .8))
            for dy in (-9, 9):
                p.stroke(_tangle(x + 1, y + dy, 8, 4, loops=5, wob=.12, k=i + dy), p.st.ink if ink else nuc, w=_thin(p, .6))
            continue
        p.stroke(_tangle(x, y + 1, 11, 8, loops=7, wob=.14, k=i), p.st.ink if ink else nuc, w=_thin(p, .65))
        _dots(p, [(x - 12, y - 9), (x + 11, y - 11), (x + 13, y + 8), (x - 10, y + 12), (x + 1, y - 15)], 1.7, ribo)


@glyph("yeast", "microbes", "Yeast", 30, 24, "pathogen", aliases=("s. cerevisiae", "fungus", "candida"))
def _yeast(p):
    """A budding yeast cell: the wall round a paler cytoplasm, the nucleus, and a bud. Drawn large: the vacuole,
    bud scars on the mother's wall and granules. pose: "colors": {"wall", "cytoplasm", "nucleus", "nucleolus",
    "vacuole", "bud scar", "granules"}."""
    p.space(150, 120)
    rich = p.rich
    ink = p.st.fill == "none"
    wall = p.part("wall", p.color)
    cyto = p.part("cytoplasm", S.tone(wall, .12, chroma=.6))
    nucleus = _c(p, "nucleus")
    b = 5.5 if rich else 6.5
    p.ell(60, 66, 52, 50, p.solid(wall))
    _fl(p, _ep(60, 66, 52 - b, 50 - b), cyto)
    if rich:
        vac = p.part("vacuole", S.tone(p.st.color("liquid"), .04, chroma=.7))
        p.ell(74, 80, 20, 18, p.solid(vac))
        scar = p.part("bud scar", _tn(p, wall, -.12))
        for x, y, a in ((14, 76, 0), (22, 100, 38)):
            p.ell(x, y, 3.2, 6, p.solid(S.tone(wall, .06)) if ink else
                  f'fill="{S.tone(wall, .08)}" stroke="{scar}" stroke-width="{f(_thin(p, .9))}"')
        gran = p.part("granules", _tn(p, p.st.color("organelle"), -.04))
        _dots(p, [(30, 44), (38, 96), (50, 106), (86, 44), (96, 60), (26, 62)], 3, gran)
    p.ell(44, 54, 17 if rich else 15, 16 if rich else 14, p.solid(nucleus))
    if rich:
        _fl(p, _ep(49, 50, 6, 5.5), p.part("nucleolus", _tn(p, nucleus, -.14)))
    p.circ(118, 34, 24, p.solid(wall))                 # the bud, in front of the neck
    _fl(p, _ep(118, 34, 24 - b, 24 - b), cyto)
    if rich:
        _dots(p, [(112, 28), (126, 40)], 2.6, gran)


@glyph("virus", "microbes", "Virus", 24, 24, "pathogen", aliases=("virion", "adenovirus", "capsid"))
def _virus(p):
    """A non-enveloped virus: an icosahedral capsid in flat facets with a fibre at each vertex; drawn large the
    capsomeres show on every face. pose: "open": true cuts one face away to show the genome packed inside (so
    does a genome colour); "colors": {"capsid", "spikes", "genome"}."""
    p.space(120, 120)
    rich = p.rich
    ink = p.st.fill == "none"
    cap = p.part("capsid", p.color)
    spk = p.part("spikes", _tn(p, cap, -.04))
    gen = p.part("genome", None)
    cut = (0,) if rich and (gen or _truthy(p.p.get("open"))) else None
    gen = gen or S.tone(p.st.color("dna"), .12)
    stalk = p.st.ink if ink else S.mix(_edge_of(p, spk), spk, .3)
    for k in range(6):                           # one stroke a fibre (a figure's plain body keeps the largest shape)
        a = math.radians(-90 + 60 * k)
        p.stroke(f"M{60 + 38 * math.cos(a):.1f},{60 + 38 * math.sin(a):.1f} L{60 + 52 * math.cos(a):.1f},"
                 f"{60 + 52 * math.sin(a):.1f}", stalk, w=max(_thin(p, .9), p.sx(1.5 if rich else 3.2)))
    for k in range(6):
        a = math.radians(-90 + 60 * k)
        p.circ(60 + 53 * math.cos(a), 60 + 53 * math.sin(a), 4.2 if rich else 6, p.solid(spk))
    _capsid(p, 60, 60, 40, cap, rich, cut=cut, genome=p.st.ink if ink else gen)


@glyph("coronavirus", "microbes", "Enveloped virus", 28, 28, "pathogen",
       aliases=("sars-cov-2", "enveloped virus", "influenza", "hiv", "lentivirus", "virus particle"))
def _coronavirus(p):
    """pose: {"detail": true} or {"proteins": ["S", "M", "E", "N"]} (or "S,M,E,N") draws the structural proteins
    as distinct shapes in distinct colours: S tall club-shaped trimers (tan), M short bars across the membrane
    (purple), E small triangles on it (yellow), N beads on the RNA inside (green); "colors": {"S": "#D9B36C", ...}
    (or "S": a colour; also "RNA", "membrane") recolours a part; "empty": true leaves the genome out (a
    virus-like particle). Call-outs reach the parts s, m, e, n, membrane and rna in either drawing.
    "shaded": true draws the particle as a soft shaded sphere with a darker rim, the nucleocapsid inside as
    beads on a coil; it goes with all the keys above. "shaded" with "detail" (or "proteins") draws a pale grey
    particle inside a thin grey line with the proteins as flat shapes of their own round its margin: S flared
    clubs standing off it, M bars across it, E small triangles, N rounded lumps on a zigzag of RNA inside.
    With these two, "open": true leaves the inside the page's own ground: an open ring, not a ball.
    Parts on both sides: "s" / "s left", "m" / "m right", "e" / "e right", "n" / "n right"."""
    p.space(120, 120)
    want = p.p.get("proteins")
    if isinstance(want, str):
        want = re.findall(r"[SMEN]", want.upper()) if re.fullmatch(r"[\sSMENsmen,;/+&-]*", want) else \
            [w_ for w_ in ("S", "M", "E", "N") if w_ in want.upper().split()] or ["S", "M", "E", "N"]
    if isinstance(want, (list, tuple)):
        want = [str(w_).strip().upper()[:1] for w_ in want]
    elif want or p.p.get("detail"):
        want = ["S", "M", "E", "N"]
    empty = bool(p.p.get("empty")) and str(p.p.get("empty")).lower() not in ("false", "no")
    if _truthy(p.p.get("shaded")) and want:
        return _liv_virion_soft(p, [w_ for w_ in want if w_ in ("S", "M", "E", "N")], empty)
    if _truthy(p.p.get("shaded")):
        return _virion_shaded(p, [w_ for w_ in want if w_ in ("S", "M", "E", "N")] if want else None, empty)
    if want:
        return _virion_detail(p, [w_ for w_ in want if w_ in ("S", "M", "E", "N")], empty)
    spike = p.part("spikes", _c(p, "accent"))
    env = p.part("envelope", p.color)
    for i in range(12):
        a = i / 12 * 2 * math.pi
        x0, y0 = 60 + 38 * math.cos(a), 60 + 38 * math.sin(a)
        x1, y1 = 60 + 49 * math.cos(a), 60 + 49 * math.sin(a)
        p.stroke(f"M{x0:.1f},{y0:.1f} L{x1:.1f},{y1:.1f}", S.darker(spike, .25) if p.st.fill != "none" else p.st.ink,
                 w=max(.6, p.st.line * 1.2))
        p.out.append(f'<ellipse cx="{f(p.X(x1 + 4 * math.cos(a)))}" cy="{f(p.Y(y1 + 4 * math.sin(a)))}" '
                     f'rx="{f(p.sx(4.5))}" ry="{f(p.sy(7))}" transform="rotate({math.degrees(a) + 90:.1f} '
                     f'{f(p.X(x1 + 4 * math.cos(a)))} {f(p.Y(y1 + 4 * math.sin(a)))})" {p.solid(spike)}/>')
    p.circ(60, 60, 39, p.solid(env))
    p.circ(60, 60, 31, p.solid(S.lighter(env, .5)))
    if not empty:
        p.stroke(_VIRION_RNA, p.part("genome", _c(p, "rna")) if p.st.fill != "none" else p.st.ink,
                 w=max(.6, p.st.line * 1.2))


_VIRION_RNA = "M40,54 C46,42 54,66 60,54 C66,42 74,66 80,54 M44,72 C50,62 58,80 64,70 C68,64 74,74 78,70"
_VIRION_COLORS = {k_: S.soften(v) for k_, v in {"S": "#D9B36C", "M": "#B49AD6", "E": "#F2D43D",
                                                 "N": "#6FA85A"}.items()}
# where the N beads sit: on the two waves of the RNA (the first is the part "n" of PARTS)
_VIRION_BEADS = ((44.8, 50.6), (64.8, 50.6), (77.5, 55.6), (49.4, 68.6), (61.5, 73.5), (73.2, 69.3))


def _sphere_paint(p, color, rim=.2):
    """A pale ball drawn as the style draws a fill: in a style with a shadow band (cel) the band falls across its
    lower right, otherwise one flat pale tone; a darker rim as its outline. An outline in a style that draws
    outlines only. (rim is kept for callers; the rim is the outline now, not a gradient's last stop.)"""
    st = p.st
    if st.fill == "none":
        return p.solid(color)
    edge = f'stroke="{S.darker(color, .38)}" stroke-width="{f(max(st.stroke, .4))}"'
    light = S.lighter(color, .55)
    fill = p.doc.cel(light) if st.fill in ("cel", "gradient") and not p.doc.flat else light
    return f'fill="{fill}" {edge}'


def _coil(x0, x1, y, turns, a=3.6, b=6.5, n=14):
    """A coil seen from the side between x0 and x1: a line that loops as it runs."""
    pts = []
    for i in range(turns * n + 1):
        t = i / (turns * n)
        w_ = 2 * math.pi * turns * t
        pts.append((x0 + (x1 - x0) * t - a * math.sin(w_), y - b * math.cos(w_)))
    return "M" + " L".join(f"{x:.1f},{y_:.1f}" for x, y_ in pts)


def _virion_shaded(p, want, empty):
    """The particle as a shaded sphere (see _coronavirus): want is None for the plain particle, or the proteins
    to tell apart."""
    ink = p.st.fill == "none"
    cols = p.p.get("colors") if isinstance(p.p.get("colors"), dict) else {}
    cols = {str(k_).strip().lower(): v for k_, v in cols.items()}

    def col(key, default):
        v = cols.get(key.lower()) or p.p.get(key) or p.p.get(key.lower()) or p.p.get(f"{key.lower()}_color")
        return S.resolve_color(v, p.st, "neutral") if isinstance(v, str) and v else default

    def at(a, pts, rad=37.0):
        r = math.radians(a)
        c_, s_ = math.cos(r), math.sin(r)
        return [(60 + (rad + v) * c_ - u * s_, 60 + (rad + v) * s_ + u * c_) for u, v in pts]

    def shape(a, cmds, paint):
        p.path("".join(cmd + " ".join(f"{x:.1f},{y:.1f}" for x, y in at(a, pts)) + " " for cmd, pts in cmds) + "Z",
               paint)

    detail = want is not None
    mem = col("membrane", p.color)
    sc = col("S", _VIRION_COLORS["S"] if detail else _c(p, "accent"))
    if not detail or "S" in want:            # club-shaped spikes, six when told apart, twelve on the plain one
        for a in (range(-30, 330, 60) if detail else range(0, 360, 30)):
            k = 1.0 if detail else .72
            shape(a, (("M", [(-2.1 * k, -1)]), ("L", [(-2.1 * k, 6 * k)]),
                      ("C", [(-3 * k, 8.5 * k), (-7.4 * k, 10.5 * k), (-7 * k, 14.5 * k)]),
                      ("C", [(-6.6 * k, 19 * k), (6.6 * k, 19 * k), (7 * k, 14.5 * k)]),
                      ("C", [(7.4 * k, 10.5 * k), (3 * k, 8.5 * k), (2.1 * k, 6 * k)]),
                      ("L", [(2.1 * k, -1)])), _sphere_paint(p, sc, .1) if not ink else p.solid(sc))
    p.circ(60, 60, 37, _sphere_paint(p, mem))
    if detail and "M" in want:
        mc = col("M", _VIRION_COLORS["M"])
        for a in range(0, 360, 60):
            shape(a, (("M", [(-2.9, -8)]), ("L", [(2.9, -8), (2.9, 4.5), (-2.9, 4.5)])), p.solid(mc))
    if detail and "E" in want:
        ec = col("E", _VIRION_COLORS["E"])
        for a in (45, 165, 285):
            shape(a, (("M", [(-4, -1.5)]), ("L", [(4, -1.5), (0, 7.5)])), p.solid(ec))
    if not empty:                            # the genome: two turns of coil, one over the other
        rc = col("RNA", S.mix(_c(p, "rna"), p.st.ink, .15)) if not ink else p.st.ink
        for x0, x1, y, turns in ((39, 81, 52.5, 5), (44, 78, 71, 4)):
            p.stroke(_coil(x0, x1, y, turns), rc, w=max(.4, p.st.line * .8))
    if not empty or (detail and "N" in want):
        nc = col("N", _VIRION_COLORS["N"])
        if not detail or "N" in want:
            for x, y in _VIRION_BEADS:
                p.circ(x, y, 4.6, _sphere_paint(p, nc, .25) if not ink else p.solid(nc))


def _virion_detail(p, want, empty):
    """The particle with its structural proteins told apart by shape and colour (see _coronavirus)."""
    ink = p.st.fill == "none"
    cols = p.p.get("colors") if isinstance(p.p.get("colors"), dict) else {}
    cols = {str(k_).strip().lower(): v for k_, v in cols.items()}

    def col(key, default):
        v = cols.get(key.lower()) or p.p.get(key) or p.p.get(key.lower()) or p.p.get(f"{key.lower()}_color")
        return S.resolve_color(v, p.st, "neutral") if isinstance(v, str) and v else default

    def at(a, pts, R=37.0):
        """Points (u across, v outward from the membrane at radius R) turned to the angle a (degrees)."""
        r = math.radians(a)
        c_, s_ = math.cos(r), math.sin(r)
        return [(60 + (R + v) * c_ - u * s_, 60 + (R + v) * s_ + u * c_) for u, v in pts]

    def shape(a, cmds, paint):
        d = ""
        for cmd, pts in cmds:
            d += cmd + " ".join(f"{x:.1f},{y:.1f}" for x, y in at(a, pts)) + " "
        p.path(d + "Z", paint)

    mem = col("membrane", p.color)
    if "S" in want:                          # a trimer: a short stalk under a wide rounded head
        sc = col("S", _VIRION_COLORS["S"])
        for a in range(-30, 330, 60):
            shape(a, (("M", [(-2.1, -1)]), ("L", [(-2.1, 6)]), ("C", [(-3, 8.5), (-7.4, 10.5), (-7, 14.5)]),
                      ("C", [(-6.6, 19), (6.6, 19), (7, 14.5)]), ("C", [(7.4, 10.5), (3, 8.5), (2.1, 6)]),
                      ("L", [(2.1, -1)])), p.solid(sc))
    p.circ(60, 60, 37, p.solid(S.lighter(mem, .2)))
    p.circ(60, 60, 32, p.solid(S.lighter(mem, .82)))
    if "M" in want:                          # a short bar across the membrane
        mc = col("M", _VIRION_COLORS["M"])
        for a in range(0, 360, 60):
            shape(a, (("M", [(-2.9, -8)]), ("L", [(2.9, -8), (2.9, 4.5), (-2.9, 4.5)])), p.solid(mc))
    if "E" in want:                          # a small triangle standing on the membrane
        ec = col("E", _VIRION_COLORS["E"])
        for a in (45, 165, 285):
            shape(a, (("M", [(-4, -1.5)]), ("L", [(4, -1.5), (0, 7.5)])), p.solid(ec))
    if not empty:
        p.stroke(_VIRION_RNA, col("RNA", _c(p, "rna")) if not ink else p.st.ink, w=max(.6, p.st.line * 1.2))
    if "N" in want:                          # beads on the RNA (in an empty particle: the beads alone)
        nc = col("N", _VIRION_COLORS["N"])
        for x, y in _VIRION_BEADS:
            p.circ(x, y, 4.4, p.solid(nc))


@glyph("aav", "microbes", "AAV capsid", 26, 26, "pathogen", aliases=("adeno-associated virus", "viral vector",
                                                                     "icosahedral capsid"))
def _aav(p):
    """A small icosahedral capsid in flat facets; drawn large, the threefold protrusions on each face. pose:
    "open": true cuts one face away to show the single-stranded genome inside (so does a genome colour);
    "colors": {"capsid", "genome"}."""
    p.space(120, 120)
    rich = p.rich
    cap = p.part("capsid", p.color)
    gen = p.part("genome", None)
    cut = (0,) if rich and (gen or _truthy(p.p.get("open"))) else None
    _capsid(p, 60, 60, 54, cap, rich, bumps=3, cut=cut,
            genome=p.st.ink if p.st.fill == "none" else gen or S.tone(p.st.color("dna"), .12))


@glyph("microbiota", "microbes", "Microbiota", 40, 24, "pathogen", aliases=("microbiome", "commensals", "gut bacteria",
                                                                           "bacterial community"))
def _microbiota(p):
    p.space(200, 120)
    cols = (p.color, _c(p, "accent"), _c(p, "accent_2"), _c(p, "highlight"))

    def rod(x, y, a, ln, c):
        r = math.radians(a)
        ux, uy = math.cos(r) * ln / 2, math.sin(r) * ln / 2
        p.stroke(f"M{x - ux:.1f},{y - uy:.1f} L{x + ux:.1f},{y + uy:.1f}",
                 S.darker(c, .3) if p.st.fill != "none" else p.st.ink, w=p.sx(17) + 2 * max(p.st.stroke, .4))
        p.stroke(f"M{x - ux:.1f},{y - uy:.1f} L{x + ux:.1f},{y + uy:.1f}", c if p.st.fill != "none" else p.st.bg,
                 w=p.sx(17))
    rod(40, 38, -20, 34, cols[0])
    rod(112, 28, 12, 40, cols[2])
    rod(160, 72, -35, 34, cols[0])
    rod(64, 88, 8, 42, cols[1])
    for x, y in ((92, 62), (106, 70), (120, 62), (134, 72)):
        p.circ(x, y, 9, p.solid(cols[3]))
    for x, y in ((24, 80), (176, 30), (186, 100)):
        p.circ(x, y, 8, p.solid(cols[2]))


@glyph("phage", "microbes", "Bacteriophage", 18, 32, "pathogen", aliases=("bacteriophage", "t4"))
def _phage(p):
    """A tailed phage: a faceted head, a collar, the tail sheath, a baseplate and jointed tail fibres. Drawn large
    the head shows its facets and the sheath its rings. pose: "colors": {"head", "tail", "fibres"}."""
    p.space(90, 160)
    rich = p.rich
    ink = p.st.fill == "none"
    head = p.part("head", p.color)
    tail = p.part("tail", _tn(p, head, -.08))
    fib = p.part("fibres", _edge_of(p, tail))
    fw = max(_thin(p, .9), p.sx(2 if rich else 3.4))
    fc = p.st.ink if ink else fib
    if rich:                                        # the far fibres, paler, behind
        p.stroke("M40,128 L28,142 L36,157 M50,128 L62,142 L54,157", fc if ink else S.mix(fib, p.st.bg, .45), w=fw)
    p.stroke("M33,126 L12,139 L20,157 M57,126 L78,139 L70,157", fc, w=fw)
    hx = [(45, 3), (76, 18), (76, 50), (45, 65), (14, 50), (14, 18)]
    p.path(_poly(hx), p.solid(head))
    if not ink:
        edge = _edge_of(p, head)
        if rich:
            _fl(p, _poly([(45, 3), (14, 18), (14, 50), (45, 65), (35, 48), (35, 20)]), S.tone(head, .07))
            _fl(p, _poly([(45, 3), (76, 18), (76, 50), (45, 65), (55, 48), (55, 20)]), _tn(p, head, -.06))
            p.stroke("M45,3 L35,20 L35,48 L45,65 L55,48 L55,20 Z M14,18 L35,20 M76,18 L55,20 M14,50 L35,48 "
                     "M76,50 L55,48", S.mix(edge, head, .35), w=_thin(p, .5))
        else:
            _fl(p, _poly([(45, 3), (14, 18), (14, 50), (45, 65)]), S.tone(head, .07))
        p.path(_poly(hx), f'fill="none" stroke="{edge}" stroke-width="{f(max(p.st.stroke, .4))}" '
                          f'stroke-linejoin="round"' if p.st.stroke else 'fill="none"')
    p.path(_pill(35, 63, 55, 71), p.solid(_tn(p, tail, -.05)))                  # the collar
    p.path("M38,70 L52,70 L52,121 L38,121 Z", p.solid(tail))
    if rich and not ink:                           # the rings of the sheath
        p.stroke(" ".join(f"M38,{y} L52,{y}" for y in range(76, 120, 6)), S.mix(_edge_of(p, tail), tail, .3),
                 w=_thin(p, .6))
        _fl(p, "M39.5,71 L42.5,71 L42.5,120 L39.5,120 Z", S.tone(tail, .08))
    p.path("M28,121 L62,121 L58,129 L32,129 Z", p.solid(_tn(p, tail, -.05)))    # the baseplate


# ================================================================== organisms
# Animals are drawn the way illustration libraries for biology draw them: a clean silhouette in the animal's own
# proportions, flat colour with one soft light and one soft shade, an outline in the fill's own darker tone, and
# natural accents (pink ears and tail, red eyes, blue stripes). Each is designed in its own space (Pen.space), so
# what is round stays round.
def _bez(pts, n=12):
    """Points along a chain of cubic Beziers given as [p0, c1, c2, p1, c1, c2, p2, ...]."""
    out = []
    last = len(pts) - 4
    for i in range(0, len(pts) - 3, 3):
        a, b, c, d = pts[i:i + 4]
        for k in range(n + (1 if i == last else 0)):
            t = k / n
            m = 1 - t
            out.append((m * m * m * a[0] + 3 * m * m * t * b[0] + 3 * m * t * t * c[0] + t * t * t * d[0],
                        m * m * m * a[1] + 3 * m * m * t * b[1] + 3 * m * t * t * c[1] + t * t * t * d[1]))
    return out


def _ribbon(p, pts, width, paint=None, n=12, t0=0.0, t1=1.0, shade=None):
    """A ribbon along a Bezier chain, width(t) wide at t in 0..1: a tapering tail, a worm, a stripe, a leg.
    t0..t1 keeps only part of the chain. With shade=(colour, alpha) it is drawn as a soft patch instead."""
    c = _bez(pts, n)
    m = len(c) - 1
    i0, i1 = int(round(t0 * m)), int(round(t1 * m))
    left, right = [], []
    for i in range(i0, i1 + 1):
        x, y = c[i]
        xa, ya = c[max(i - 1, 0)]
        xb, yb = c[min(i + 1, m)]
        dx, dy = xb - xa, yb - ya
        d = math.hypot(dx, dy) or 1
        hw = width(i / m) / 2
        left.append((x - dy / d * hw, y + dx / d * hw))
        right.append((x + dy / d * hw, y - dx / d * hw))
    path = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in left + right[::-1]) + " Z"
    if shade:
        p.shade(path, *shade)
    else:
        p.path(path, paint)


def _mirror(start, segs, cx):
    """A closed path symmetric about x = cx, from its right half: start is on the axis, segs are ("L", (x, y)) or
    ("C", (c1, c2, end)) and the last one ends on the axis."""
    def pt(q):
        return f"{q[0]:.1f},{q[1]:.1f}"

    def mir(q):
        return (2 * cx - q[0], q[1])

    out = ["M" + pt(start)]
    ends = [start]
    for kind, a in segs:
        if kind == "L":
            out.append("L" + pt(a))
            ends.append(a)
        else:
            out.append("C" + " ".join(pt(q) for q in a))
            ends.append(a[2])
    for i in range(len(segs) - 1, -1, -1):
        kind, a = segs[i]
        to = mir(ends[i])
        if kind == "L":
            out.append("L" + pt(to))
        else:
            out.append("C" + " ".join((pt(mir(a[1])), pt(mir(a[0])), pt(to))))
    return " ".join(out) + " Z"


def _pink(p):
    """Bare skin: ears, nose, paws and tail."""
    return S.mix("#F3B4AE", _c(p, "tissue"), .3)


def _eye(p, x, y, r, glint=True):
    p.dot(x, y, r, "#2A2523" if S.luminance(p.st.bg) > .4 else "#15110F")
    if glint:
        p.dot(x + r * .32, y - r * .36, r * .34, "#FFFFFF")


def _thin(p, k=.7):
    return max(.3, p.st.stroke * k) if p.st.stroke else max(.3, p.st.line * .5)


def _rodent(p, body, tail, tail_w, ear, far_ear, eye, nose, hind, fore, haunch, belly, whisk, back=None):
    """pose: {"facing": "left"} turns the animal round; {"back": "dark"} (or a colour) gives it a darker back
    and tail, as an animal drawn cut open often has."""
    pink = _pink(p)
    line = S.darker(p.color, .3) if p.st.fill != "none" else p.st.ink
    dark = _liv_back(p) if back else None
    _ribbon(p, tail, tail_w, p.solid(dark or pink), n=14)
    p.ell(*far_ear, p.solid(p.tone(-.14)))
    p.path(fore[1], p.solid(pink))                      # the far fore paw
    p.path(hind[1], p.solid(pink))
    p.path(body, p.solid())
    if dark and p.st.fill != "none":
        p.path(back, f'fill="{dark}"')
    p.shade(belly, "#FFFFFF", .38 if S.luminance(p.color) > .25 else .18)
    p.stroke(haunch, line, w=_thin(p, .8))
    p.path(hind[0], p.solid(pink))
    p.path(fore[0], p.solid(pink))
    p.ell(*ear, p.solid(p.tone(.06)))
    ex, ey, erx, ery = ear
    if p.st.fill != "none":
        p.out.append(f'<ellipse cx="{f(p.X(ex + erx * .08))}" cy="{f(p.Y(ey + ery * .06))}" rx="{f(p.sx(erx * .6))}" '
                     f'ry="{f(p.sy(ery * .64))}" fill="{pink}"/>')
    _eye(p, *eye)
    p.dot(*nose, pink if p.st.fill != "none" else p.st.ink)
    p.stroke(whisk, line, w=_thin(p, .55))


# an organ drawn inside a rodent: each as a path in a 100 x 100 box that is set into the trunk (the head, for the
# brain), and the lines drawn on it
_RODENT_WINDOW = "M3,56 C3,24 26,4 52,4 C78,4 97,22 97,48 C97,76 90,96 70,97 L24,97 C10,97 3,80 3,56 Z"
_RODENT_ORGANS = {
    "lung": ("accent_2", "M9,56 C9,27 30,10 52,10 C74,10 91,25 91,46 C91,60 85,68 77,70 C70,72 69,85 60,89 "
                         "L28,91 C15,91 9,76 9,56 Z",
             "M40,11 C45,38 42,66 36,90 M66,13 C68,34 72,52 78,69"),
    "liver": ("tissue", "M30,24 C48,10 78,14 86,36 C92,54 86,80 66,86 C56,89 52,74 43,77 C28,82 16,62 20,44 "
                        "C22,35 25,28 30,24 Z", "M57,15 C60,40 56,60 49,76"),
    "gut": ("highlight", "M10,54 C10,30 28,16 50,16 C72,16 90,30 90,54 C90,76 76,90 54,90 L30,90 C16,90 10,74 "
                         "10,54 Z",
            "M22,42 C30,28 42,28 47,42 C52,54 62,54 67,42 C71,32 82,36 81,47 C80,58 70,62 60,61 C46,60 40,72 28,68 "
            "C19,65 20,54 29,55 M30,79 C42,85 60,84 73,73"),
    "brain": ("accent", "M5,56 C5,26 30,8 56,10 C80,12 96,30 94,54 C92,76 74,90 50,90 C40,90 36,82 28,85 "
                        "C14,88 5,74 5,56 Z", "M33,15 C26,36 28,62 30,84 M52,12 C60,30 76,36 93,46"),
}
_RODENT_ARROWS = ("M84,30 C70,21 54,21 40,30", "M86,40 C72,41 58,47 48,59", "M83,50 C78,61 70,70 58,77")


def _rodent_organ(p, trunk, head):
    """pose {"organ": "lung"|"liver"|"gut"|"brain", "organ_color", "cutaway": true, "arrows": true}: the organ
    as a patch where it lies; with cutaway the trunk (or the skull) is drawn open and the organ fills it; arrows
    are three small ones inside the organ (something passing through it)."""
    organ = re.sub(r"[^a-z]", "", str(p.p.get("organ") or "").lower())
    organ = {"lungs": "lung", "airway": "lung", "intestine": "gut", "colon": "gut", "bowel": "gut",
             "cns": "brain", "hepatic": "liver"}.get(organ, organ)
    if organ not in _RODENT_ORGANS:
        return
    role, shape, marks = _RODENT_ORGANS[organ]
    col = _pc(p, "organ_color", role)
    line = p.st.fill == "none"
    box = head if organ == "brain" else trunk
    k = 1.0
    if _truthy(p.p.get("cutaway")):
        # the cut edge as a pale rim, the hollow inside it, the organ filling the hollow
        p.path(_fit(_RODENT_WINDOW, box), p.solid(p.st.bg if line else S.lighter(p.color, .45)))
        p.path(_fit(_RODENT_WINDOW, box, .9), p.solid(p.st.bg if line else S.mix(S.darker(p.color, .5), col, .2)))
        k = .88
    else:
        k = .6 if organ != "brain" else .8
        x0, y0, x1, y1 = box
        dx = {"lung": .16, "liver": 0, "gut": -.16}.get(organ, 0) * (x1 - x0)
        box = (x0 + dx, y0, x1 + dx, y1)
    p.path(_fit(shape, box, k), p.solid(col))
    p.stroke(_fit(marks, box, k), S.darker(col, .32) if not line else p.st.ink, w=_thin(p, .8))
    if _truthy(p.p.get("arrows")):
        ac = _pc(p, "arrow_color", "kinase") if p.p.get("arrow_color") else \
            (S.mix(p.st.ink, col, .2) if not line else p.st.ink)
        w = max(.6, p.st.line * 1.2)
        hs = max(5.0, min(x1 - x0 for x0, _, x1, _ in (box,)) * .07)
        for d in _RODENT_ARROWS:
            nums = [float(v) for v in _NUM.findall(d)]
            (cx, cy), (ex, ey) = _fit_pt(nums[4], nums[5], box, k), _fit_pt(nums[6], nums[7], box, k)
            ln = math.hypot(ex - cx, ey - cy) or 1
            ux, uy = (ex - cx) / ln, (ey - cy) / ln
            p.stroke(_fit(d, box, k), ac, w=w)
            p.path(f"M{ex + ux * hs * .5:.1f},{ey + uy * hs * .5:.1f} "
                   f"L{ex - ux * hs * .6 - uy * hs * .5:.1f},{ey - uy * hs * .6 + ux * hs * .5:.1f} "
                   f"L{ex - ux * hs * .6 + uy * hs * .5:.1f},{ey - uy * hs * .6 - ux * hs * .5:.1f} Z", f'fill="{ac}"')


@glyph("mouse", "organisms", "Mouse", 48, 26, "organism", aliases=("mice", "mus musculus", "rodent", "c57bl/6"))
def _mouse(p):
    if p.p and _a7_rodent_flat(p):                  # pose {"style": "flat"}: a two-tone silhouette
        return
    p.space(240, 130)
    p = _liv_facing(p)
    _rodent(
        p,
        body=("M235,86 C229,73 216,61 200,56 C192,50 184,46 176,44 C160,32 138,24 114,24 C78,24 48,48 46,82 "
              "C45,98 52,110 68,112 L166,112 C180,112 190,108 197,101 C208,100 224,97 236,90 C237,88 237,87 235,86 Z"),
        tail=[(54, 100), (38, 112), (10, 108), (8, 82), (6, 60), (22, 44), (46, 40)],
        tail_w=lambda t: 6.5 - 4.5 * t,
        ear=(178, 42, 15, 18), far_ear=(198, 40, 12, 15),
        eye=(212, 72, 4.6), nose=(236, 87.5, 3.2),
        hind=("M80,110 C78,116 82,120 90,120 L116,120 C121,120 121,114 116,113 L98,110 Z",
              "M100,111 C99,116 102,120 109,120 L130,120 C135,120 135,115 130,114 L116,111 Z"),
        fore=("M166,110 C164,116 167,120 174,120 L188,120 C193,120 193,115 188,114 L180,110 Z",
              "M180,110 C179,115 182,119 188,119 L200,119 C204,119 204,115 200,114 L192,110 Z"),
        haunch="M62,104 C56,82 76,64 100,70 C120,76 126,96 114,110",
        belly="M66,102 C96,112 160,112 198,100 C170,93 104,92 66,102 Z",
        whisk="M226,91 L238,98 M225,93 L234,103",
        back=("M178,46 C160,32 138,24 114,24 C78,24 48,48 46,82 C45,92 48,101 54,106 C54,78 80,47 114,45 "
              "C138,44 158,52 172,62 C176,56 178,51 178,46 Z"))
    if p.p.get("organ"):
        _rodent_organ(p, (60, 31, 164, 107), (177, 50, 207, 72))


@glyph("rat", "organisms", "Rat", 58, 26, "organism", aliases=("rattus", "rats", "sprague dawley", "wistar"))
def _rat(p):
    if p.p and _a7_rodent_flat(p):                  # pose {"style": "flat"}: a two-tone silhouette
        return
    p.space(290, 130)
    p = _liv_facing(p)
    _rodent(
        p,
        body=("M285,90 C278,78 264,68 246,64 C238,58 230,55 222,54 C200,40 170,32 140,32 C98,32 64,52 60,84 "
              "C58,100 66,111 82,112 L210,112 C226,112 238,109 246,103 C258,103 274,100 286,94 C287,92 287,91 285,90 "
              "Z"),
        tail=[(68, 102), (48, 114), (12, 112), (8, 86), (4, 62), (20, 48), (42, 46)],
        tail_w=lambda t: 9.5 - 6.5 * t,
        ear=(224, 52, 12, 14), far_ear=(240, 50, 10, 12),
        eye=(258, 78, 4.0), nose=(286, 91.5, 3.2),
        hind=("M94,110 C92,116 96,120 104,120 L134,120 C139,120 139,114 134,113 L114,110 Z",
              "M118,111 C117,116 120,120 127,120 L152,120 C157,120 157,115 152,114 L136,111 Z"),
        fore=("M208,110 C206,116 209,120 216,120 L232,120 C237,120 237,115 232,114 L222,110 Z",
              "M224,110 C223,115 226,119 232,119 L246,119 C250,119 250,115 246,114 L236,110 Z"),
        haunch="M76,104 C70,84 90,68 116,74 C138,80 144,98 132,110",
        belly="M80,102 C120,112 200,112 246,101 C214,94 124,92 80,102 Z",
        whisk="M276,95 L288,102 M275,97 L284,107",
        back=("M224,56 C200,40 170,32 140,32 C98,32 64,52 60,84 C59,94 62,102 68,107 C68,80 100,54 140,52 "
              "C170,51 198,59 218,70 C222,65 224,60 224,56 Z"))
    if p.p.get("organ"):
        _rodent_organ(p, (74, 38, 212, 107), (228, 60, 254, 80))


@glyph("zebrafish", "organisms", "Zebrafish", 54, 19, "organism",
       aliases=("danio", "fish", "danio rerio", "adult fish"))
def _zfish(p):
    p.space(270, 95)
    base = p.nat("#D9D6C6")
    blue = _c(p, "accent_2") if p.natural else S.darker(p.color, .45)
    fin = p.doc.paint(S.lighter(base, .25), fill_alpha=.8)
    line = S.darker(base, .38) if p.st.fill != "none" else p.st.ink
    # fins behind the body: tail, dorsal, anal, pelvic
    p.path("M66,39 C50,32 28,16 8,8 C10,24 18,40 28,48 C18,56 10,72 8,88 C28,80 50,66 66,59 Z", fin)
    p.path("M156,22 C148,8 130,2 112,4 C116,12 120,20 122,28 Z", fin)
    p.path("M140,74 C130,88 110,92 92,88 C96,80 100,72 102,66 Z", fin)
    p.path("M172,76 C168,85 158,90 148,90 C152,84 154,78 156,74 Z", fin)
    body = ("M264,46 C256,32 226,20 180,20 C128,20 90,30 60,40 L60,58 C90,66 130,76 180,76 "
            "C224,76 256,64 264,50 C265,48 265,47 264,46 Z")
    p.path(body, p.fill_only(base, kind="linear"))
    p.shade("M264,46 C256,32 226,20 180,20 C128,20 90,30 60,40 L60,43 C96,35 136,31 180,31 C222,31 250,38 264,46 Z",
            p.nat("#8E8A56") if p.natural else S.darker(p.color, .2), .55)
    p.shade("M60,56 C90,63 132,70 180,70 C218,70 246,62 262,52 C250,68 222,76 180,76 C130,76 90,66 60,58 Z",
            "#FFFFFF", .6)
    # stripes: from behind the gill cover along the body and out onto the tail fin
    for y0, y1, y2 in ((34, 43, 22), (43.5, 47.5, 40), (53, 52, 58), (62.5, 56, 76)):
        _ribbon(p, [(206, y0), (160, y0), (110, y1), (62, y1), (48, y1), (34, y2), (16, y2)],
                lambda t: 4.3 * min(1, t / .08, (1.02 - t) / .34) * (1 - .3 * t), f'fill="{blue}"'
                if p.st.fill != "none" else p.doc.line_paint(p.st.ink, _thin(p, .5)), n=10)
    if p.st.outline != "none" and p.st.stroke > 0:          # the outline, open where the body runs into the tail
        p.stroke("M60,40 C90,30 128,20 180,20 C226,20 256,32 264,46 C265,47 265,48 264,50 C256,64 224,76 180,76 "
                 "C130,76 90,66 60,58", line, w=p.st.stroke)
    p.stroke("M214,26 C204,38 204,58 214,70", line, w=_thin(p, .8))                # the gill cover
    p.path("M208,54 C200,62 188,67 176,65 C182,58 190,54 198,50 Z", fin)           # the pectoral fin
    p.circ(240, 42, 7.5, p.solid(S.lighter(base, .5)))
    _eye(p, 241, 42, 4.6)
    p.stroke("M264,48 L256,52", line, w=_thin(p, .8))


@glyph("zebrafish_larva", "organisms", "Zebrafish larva", 54, 13, "organism",
       aliases=("larva", "larval zebrafish", "5 dpf", "fish larva", "zebrafish embryo"))
def _zlarva(p):
    p.space(270, 65)
    base = p.part("body", p.nat("#EFE6C9"))
    fin = p.part("fins", S.lighter(base, .45))
    yolk = p.part("yolk", p.nat("#F0CF73") if p.natural else p.tone(.25))
    line = S.darker(base, .4) if p.st.fill != "none" else p.st.ink
    # the fin fold round the trunk and tail, the body, the yolk, the notochord, the eye
    p.path("M196,12 C150,4 70,6 10,30 C4,32 4,36 10,38 C70,58 150,56 190,50 Z",
           p.doc.paint(fin, fill_alpha=.55))
    p.path("M262,30 C262,16 246,8 226,10 C196,12 120,22 14,32 C10,33 10,35 14,36 C100,42 160,46 196,50 "
           "C214,60 250,56 258,44 C262,40 262,34 262,30 Z", p.solid(base, kind="linear"))
    p.ell(214, 47, 22, 9.5, p.solid(yolk))
    p.stroke("M196,26 C140,28 80,32 22,34", line, w=_thin(p, .7), dash="2 1.6")
    p.circ(240, 27, 9, p.solid(S.lighter(base, .6)))
    _eye(p, 241, 27, 6)
    if p.st.fill != "none":
        for x, y in ((206, 20), (190, 21), (174, 23), (158, 24)):
            p.dot(x, y, 1.8, S.darker(base, .55))


@glyph("fly", "organisms", "Fruit fly", 32, 30, "organism",
       aliases=("drosophila", "d. melanogaster", "insect", "fruit fly", "flies"))
def _fly(p):
    """From above. Drawn small (under about 6 mm wide), or with pose {"simple": true}, it is a bold silhouette:
    body, two wings, six legs, nothing finer. Drawn large: the veins of the wings, bristles on the thorax, the
    facets of the red eyes, the segments of the banded abdomen, the halteres and aristae. pose "colors": {"body",
    "eye", "wings", "stripes", "legs"}."""
    p.space(160, 150)
    if _liv_small(p):
        return _liv_fly_small(p)
    tan = p.part("body", p.nat("#DDA452"))
    dark = p.part("legs", S.tone(tan, -.3))
    band = p.part("stripes", S.tone(tan, -.32, chroma=.8))
    line = _o_edge(p, tan)
    red = p.part("eye", p.nat("#C93A2E") if p.natural else S.darker(p.color, .3))
    rich = _o_rich(p)
    cx = 80
    for sgn in (-1, 1):                                    # legs, behind everything
        def q(x, y, s_=sgn):
            return f"{cx + s_ * x:.0f},{y:.0f}"
        w = _thin(p, 1.5 if not rich else 1.2)
        p.stroke(f"M{q(10, 46)} L{q(32, 38)} L{q(42, 20)}", dark, w=w)
        p.stroke(f"M{q(12, 58)} L{q(40, 50)} L{q(58, 60)}", dark, w=w)
        p.stroke(f"M{q(10, 70)} L{q(34, 92)} L{q(40, 116)}", dark, w=w)
        if rich:                                           # the last joints, a little finer
            p.stroke(f"M{q(42, 20)} L{q(45, 14)} M{q(58, 60)} L{q(64, 63)} M{q(40, 116)} L{q(41, 122)}", dark,
                     w=w * .7)
    wcol = p.part("wings", p.nat("#DCE6EE") if p.natural else p.tone(.5))
    wing = p.doc.paint(wcol, fill_alpha=.72)
    vein = S.mix(line, "#8A949C", .6) if p.natural else line
    for sgn in (-1, 1):
        def q(x, y, s_=sgn):
            return f"{cx + s_ * x:.0f},{y:.0f}"
        p.path(f"M{q(8, 58)} C{q(36, 54)} {q(70, 84)} {q(72, 116)} C{q(72, 134)} {q(56, 142)} {q(42, 132)} "
               f"C{q(22, 118)} {q(8, 88)} {q(4, 66)} Z", wing)
        if not rich:
            p.stroke(f"M{q(10, 62)} C{q(34, 70)} {q(56, 96)} {q(64, 122)} M{q(8, 66)} C{q(22, 86)} {q(36, 112)} "
                     f"{q(48, 130)} M{q(40, 86)} L{q(30, 98)}", vein, w=_thin(p, .5))
            continue
        # the longitudinal veins L2-L5 fanning from the base, and the two cross veins
        p.stroke(f"M{q(10, 60)} C{q(34, 64)} {q(58, 86)} {q(70, 108)} M{q(10, 62)} C{q(32, 72)} {q(52, 98)} "
                 f"{q(66, 128)} M{q(9, 64)} C{q(26, 82)} {q(42, 108)} {q(50, 136)} M{q(8, 66)} C{q(18, 88)} "
                 f"{q(28, 110)} {q(32, 124)} M{q(44, 96)} L{q(36, 102)} M{q(44, 121)} L{q(33, 115)}", vein,
                 w=_thin(p, .45))
    abd = _mirror((cx, 70), [("C", ((cx + 18, 70), (cx + 24, 92), (cx + 20, 112))),
                             ("C", ((cx + 17, 126), (cx + 8, 138), (cx, 140)))], cx)
    p.path(abd, p.solid(tan))
    for y, wd, hw in ((92, 4.5, 21.5), (104, 5, 21), (116, 5.5, 18.5), (127, 7, 13)):
        _ribbon(p, [(cx - hw, y - 2), (cx - hw / 2, y + 2.5), (cx + hw / 2, y + 2.5), (cx + hw, y - 2)],
                lambda t, w_=wd: w_ * (.55 + .45 * math.sin(math.pi * t)),
                f'fill="{band}"' if p.st.fill != "none" else p.doc.line_paint(p.st.ink, _thin(p, .5)), n=8)
    if rich:
        for y, hw in ((84, 20), (97, 21.5), (109, 20.5), (121, 16.5)):       # the segment edges
            _o_line(p, f"M{cx - hw},{y - 1.5} C{cx - hw / 2},{y + 2} {cx + hw / 2},{y + 2} {cx + hw},{y - 1.5}",
                    tan, .4)
        _o_lit(p, f"M{cx - 8},76 C{cx - 14},90 {cx - 14},108 {cx - 9},124 C{cx - 16},110 {cx - 18},90 {cx - 8},76 Z",
               tan)
        for sgn in (-1, 1):                                # the halteres
            p.circ(cx + sgn * 20, 72, 2.4, p.solid(S.tone(tan, -.05)))
    p.ell(cx, 56, 19, 20, p.solid(S.darker(tan, .08)))
    p.shade(f"M{cx - 10},44 C{cx - 4},38 {cx + 4},38 {cx + 10},44 C{cx + 4},42 {cx - 4},42 {cx - 10},44 Z",
            "#FFFFFF", .45)
    if rich:
        _o_lit(p, f"M{cx - 14},48 C{cx - 10},40 {cx},37 {cx + 8},39 C{cx},40 {cx - 8},44 {cx - 12},52 Z",
               S.darker(tan, .08))
        for sgn in (-1, 1):                                # bristles on the thorax
            p.stroke(f"M{cx + sgn * 6},48 L{cx + sgn * 8},40 M{cx + sgn * 12},56 L{cx + sgn * 16},49 "
                     f"M{cx + sgn * 7},64 L{cx + sgn * 10},72 M{cx + sgn * 14},66 L{cx + sgn * 19},71", dark,
                     w=_thin(p, .45))
    p.stroke(f"M{cx - 11},72 C{cx - 5},78 {cx + 5},78 {cx + 11},72", line, w=_thin(p, .7))
    p.ell(cx, 28, 15, 11, p.solid(tan))
    p.ell(cx - 15, 28, 8.5, 11, p.solid(red))
    p.ell(cx + 15, 28, 8.5, 11, p.solid(red))
    for sgn in (-1, 1):                                    # a glint on each eye
        ex = cx + sgn * 15
        p.shade(f"M{ex - 4},22 C{ex - 1},19 {ex + 2},20 {ex + 3},23 C{ex + 1},22 {ex - 2},22 {ex - 4},22 Z",
                "#FFFFFF", .5)
        if rich and p.st.fill != "none":                   # the facets
            for dx, dy in ((-3, 26), (1, 26), (-3, 31), (1, 31), (-1, 35), (-1, 21.5), (3.4, 28.5), (-5, 28.5)):
                p.dot(ex + sgn * dx, dy, .9, S.tone(red, .07, chroma=.8))
            _o_lit(p, f"M{ex - sgn * 7},26 C{ex - sgn * 7},20 {ex - sgn * 3},17.5 {ex + sgn * 1},17.5 "
                      f"C{ex - sgn * 3},20 {ex - sgn * 5},23 {ex - sgn * 5},28 Z", red, .06)
    p.stroke(f"M{cx - 4},18 L{cx - 7},10 M{cx + 4},18 L{cx + 7},10", dark, w=_thin(p, 1.1))
    if rich:                                               # the aristae, feathery
        p.stroke(f"M{cx - 7},10 C{cx - 10},6 {cx - 14},5 {cx - 18},6 M{cx + 7},10 C{cx + 10},6 {cx + 14},5 "
                 f"{cx + 18},6", dark, w=_thin(p, .4))


_WORM = [(10, 50), (30, 12), (66, 8), (96, 38), (126, 68), (156, 74), (186, 46), (208, 24), (240, 16), (268, 36)]


def _worm_w(t):
    head = min(1.0, .62 + t / .1 * .38) * min(1.0, (t / .03 + .015) ** .5)
    tail = 1.0 if t < .55 else max(.03, math.cos((t - .55) / .45 * math.pi / 2) ** 1.3)
    return 19 * head * tail



@glyph("mosquito", "organisms", "Mosquito", 38, 28, "organism",
       aliases=("aedes", "anopheles", "culex", "aedes aegypti", "mosquitoes", "vector insect", "gnat"))
def _mosquito(p):
    """Side view: a small head with a long proboscis, a humped thorax, a slim banded abdomen, long bent legs and
    one narrow wing laid back. Drawn small (under about 6 mm wide), or with pose {"simple": true}, it is a
    bold silhouette: body, a raised wing, long legs, the proboscis. Drawn large: white bands on the legs and
    abdomen, the lyre on the thorax, feathery antennae, the veins and fringe of the wing. pose "colors":
    {"body", "wings", "legs", "stripes", "eye"}."""
    p.space(190, 140)
    if _liv_small(p):
        return _liv_mosquito_small(p)
    body = p.part("body", p.nat("#6B5B4D"))
    dark = p.part("legs", S.tone(body, -.16) if p.st.fill != "none" else p.st.ink)
    band = p.part("stripes", p.nat("#EDE7DC") if p.natural else S.lighter(p.color, .7))
    eye = p.part("eye", S.tone(body, -.14))
    rich = _o_rich(p)
    w = _thin(p, 1.5)
    legs = ("M78,66 L60,92 L44,128", "M86,68 L88,100 L80,132", "M96,66 L126,44 L150,84 L166,126")
    for d in legs:
        p.stroke(d, dark, w=w)
    if rich and p.st.fill != "none":                       # white bands at the joints of the legs
        for x, y in ((57, 98), (51, 112), (47, 122), (87.6, 106), (85, 116), (82, 126), (153, 92), (158, 104),
                     (162, 116)):
            p.dot(x, y, w * .5 / min(p.w / p.uw, p.h / p.uh), S.mix(band, dark, .3))
    p.path("M96,52 C120,50 152,60 176,78 C150,84 118,80 96,68 Z", p.solid(S.lighter(body, .25)))
    for x0, y0, x1, y1 in ((112, 54, 110, 74), (128, 58, 124, 78), (144, 64, 140, 81), (158, 70, 156, 82)):
        p.stroke(f"M{x0},{y0} L{x1},{y1}", dark, w=_thin(p, 1.3))
        if rich:                                           # a pale band behind each dark one
            p.stroke(f"M{x0 + 4},{y0 + 1} L{x1 + 4},{y1 - .5}", band, w=_thin(p, .9))
    wcol = p.part("wings", p.nat("#DCE6EE") if p.natural else p.tone(.5))
    wing = p.doc.paint(wcol, fill_alpha=.72)
    wline = S.mix(dark, "#8A949C", .6) if p.natural else dark
    p.path("M88,50 C116,30 156,32 180,46 C158,58 118,60 90,58 Z", wing)
    p.stroke("M92,52 C120,42 152,42 172,47", wline, w=_thin(p, .5))
    if rich:                                               # the veins and the fringe of scales
        p.stroke("M96,54 C124,48 150,48 176,50 M104,56 C126,52 146,52 164,54 M120,40 C128,46 134,52 138,56 "
                 "M142,38 C148,44 152,48 154,53", wline, w=_thin(p, .4))
        p.stroke("M92,59 C120,61 158,58 181,47", wline, w=_thin(p, .9), dash="0.4 1.2")
    p.ell(84, 58, 17, 15, p.solid(body))
    if rich:                                               # the lyre of pale scales on the thorax
        p.stroke("M76,48 C72,56 74,64 80,68 M90,46 C86,54 86,62 90,68", band, w=_thin(p, .8))
    p.circ(60, 50, 9, p.solid(body))
    p.dot(57, 49, 3.4, eye)
    p.stroke("M53,54 L18,82", dark, w=_thin(p, 1.6))
    if rich:
        p.stroke("M54,55 L36,70", band, w=_thin(p, .7))      # the palps, pale-tipped
        p.stroke("M54,55 L40,66", dark, w=_thin(p, 1.1))
        for (x0, y0, x1, y1) in ((56, 43, 24, 30), (58, 42, 34, 18)):   # feathery antennae
            p.stroke(f"M{x0},{y0} L{x1},{y1}", dark, w=_thin(p, .7))
            for t in (.2, .35, .5, .65, .8):
                x, y = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
                p.stroke(f"M{x - 2.4:.1f},{y - 3:.1f} L{x + 2.4:.1f},{y + 3:.1f}", dark, w=_thin(p, .35))
    else:
        p.stroke("M56,43 C46,30 34,26 24,30 M58,42 C52,28 44,20 34,18", dark, w=_thin(p, .8))


def _mouse_organ(organ):
    spots = {"lung": ((84, 56, 21, 14),), "liver": ((108, 64, 15, 12),), "gut": ((128, 66, 22, 13),),
             "brain": ((36, 57, 12, 8),), "heart": ((92, 68, 8, 8),), "spleen": ((118, 52, 11, 5),),
             "tumour": ((150, 46, 12, 11),)}[organ]

    def fn(p):
        """A mouse from the side as a plain grey shape, one organ inside it in the element's colour: where
        something acts, or which tissue changes between two states."""
        p.space(204, 112)
        grey = p.part("body", "#8E9499") if p.st.fill != "none" else p.st.bg
        organ_c = p.part("organ", p.color)
        shape = ("M10,72 C14,60 28,50 44,46 C44,34 56,30 60,42 C90,24 140,22 164,44 C176,56 176,76 166,88 L162,98 "
                 "L146,98 L150,86 C120,92 92,92 68,88 L64,98 L48,98 L52,84 C36,84 18,80 10,72 Z")
        p.stroke("M168,62 C186,66 198,52 192,30", S.darker(grey, .1) if p.st.fill != "none" else p.st.ink,
                 w=_thin(p, 3.2))
        p.path(shape, p.solid(grey))
        p.dot(26, 64, 2.4, S.darker(grey, .6) if p.st.fill != "none" else p.st.ink)
        for cx, cy, rx, ry in spots:
            p.ell(cx, cy, rx, ry, p.solid(organ_c))
            if organ == "lung":
                p.stroke(f"M{cx - 6},{cy - ry + 2} C{cx - 2},{cy} {cx - 2},{cy + 4} {cx - 8},{cy + ry - 3}",
                         S.darker(organ_c, .3), w=_thin(p, .8))
    return fn


for _o, _role, _al in (("lung", "accent_2", ("mouse lungs", "lung in mouse", "airway of mouse")),
                       ("liver", "tissue", ("liver in mouse",)), ("gut", "highlight", ("mouse intestine in body",
                                                                                       "gut in mouse")),
                       ("brain", "accent", ("brain in mouse",)), ("heart", "inhibit", ("heart in mouse",)),
                       ("spleen", "kinase", ("spleen in mouse",)),
                       ("tumour", "inhibit", ("mouse tumor", "tumour-bearing mouse", "tumor-bearing mouse",
                                              "xenograft mouse"))):
    glyph("mouse_cns" if _o == "brain" else f"mouse_{_o}", "organisms", f"Mouse, {_o} shown", 44, 24, _role,
          aliases=_al)(_mouse_organ(_o))

@glyph("worm", "organisms", "C. elegans", 56, 17, "organism", aliases=("c. elegans", "nematode", "worm", "elegans"))
def _worm(p):
    """A nematode, head to the left. Drawn large: the pharynx with its two bulbs, the granular gut, the two arms
    of the gonad folded back on themselves, eggs in the uterus by the vulva, and the whip of the tail. pose
    "colors": {"body", "gut", "pharynx", "gonad", "eggs"}."""
    p.space(280, 85)
    base = p.part("body", p.nat("#EBDDB8"))
    gut = p.part("gut", S.darker(base, .22))
    _ribbon(p, _WORM, _worm_w, p.solid(base, kind="linear"), n=40)

    def gut_w(t):                                                  # thin where the pharynx is, then the gut
        return _worm_w(t) * (.2 + .24 * min(1.0, max(0.0, (t - .12) / .06)))

    if p.st.fill == "none":
        _ribbon(p, _WORM, lambda t: _worm_w(t) * .42, p.doc.line_paint(p.st.ink, _thin(p, .5)), n=40, t0=.17, t1=.9)
        return
    eggs = p.part("eggs", S.lighter(base, .6))
    if not _o_rich(p):
        _ribbon(p, _WORM, gut_w, n=40, t0=.05, t1=.9, shade=(gut, .9))
        pts = _bez(_WORM, 40)
        for t in (.42, .47, .52, .57):                             # eggs
            x, y = pts[int(t * (len(pts) - 1))]
            p.dot(x, y, 3.3, eggs)
        return
    phar = p.part("pharynx", S.tone(base, -.1, chroma=1.2))
    gon = p.part("gonad", S.tone(base, .04, chroma=.8))
    pts = _bez(_WORM, 40)
    m = len(pts) - 1

    def at(t, off=0.0):
        """The point a fraction t along the worm, moved off design units to its ventral side."""
        i = max(1, min(m - 1, int(round(t * m))))
        (xa, ya), (xb, yb) = pts[i - 1], pts[i + 1]
        d = math.hypot(xb - xa, yb - ya) or 1
        x, y = pts[i]
        return x - (yb - ya) / d * off, y + (xb - xa) / d * off, math.degrees(math.atan2(yb - ya, xb - xa))

    if p.st.fill != "none":                                          # the lit back
        lit = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y, _ in (at(t / 40, -_worm_w(t / 40) * .3) for t in range(3, 34)))
        p.out.append(f'<path d="{p.d(lit)}" fill="none" stroke="{S.tone(base, .06, chroma=.8)}" '
                     f'stroke-width="{p.sy(3):.2f}" stroke-linecap="round" stroke-linejoin="round"/>')
    # the gut, granular, from behind the pharynx to the anus
    _ribbon(p, _WORM, lambda t: _worm_w(t) * .42, p.fill_only(gut), n=40, t0=.17, t1=.87)
    for k in range(22):
        t = .19 + k * .031
        x, y, _ = at(t, ((k * 7) % 5 - 2) * .9)
        p.dot(x, y, 1.1, S.tone(gut, .08))
    # the gonad: two arms from the vulva, each turned back at its end, oocytes along them
    for t0, t1 in ((.5, .3), (.52, .72)):
        arm = [at(t0 + (t1 - t0) * k / 10, -3.4) for k in range(11)]
        back = [at(t1 + (t0 - t1) * k / 10 * .6, 3.6) for k in range(11)]
        d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y, _ in arm + back)
        p.stroke(d, gon, w=max(.6, p.sx(3.4)))
        for k in range(2, 9, 2):
            x, y, a = back[k]
            p.ell(x, y, 2.4, 1.9, p.fill_only(S.tone(gon, -.06)))
    for t in (.45, .48, .54, .57):                                  # eggs in the uterus
        x, y, a = at(t, .5)
        p.path(_blob_path(x, y, 3.6, k=int(t * 100), n=6, amp=.3, ry=2.6, turn=math.radians(a)), p.solid(eggs))
    x, y, a = at(.51, _worm_w(.51) / 2 - .6)                          # the vulva
    _o_line(p, f"M{x - 1.8:.1f},{y:.1f} L{x:.1f},{y - 2.4:.1f} L{x + 1.8:.1f},{y:.1f}", base, .6)
    x, y, a = at(.87, _worm_w(.87) / 2 - .8)                          # the anus
    p.dot(x, y, .9, S.tone(base, -.2))
    # the pharynx: a tube with its middle bulb and the terminal bulb with its grinder
    _ribbon(p, _WORM, lambda t: 3.2, p.solid(phar), n=40, t0=.02, t1=.15)
    for t, r in ((.07, 4.4), (.145, 5.6)):
        x, y, a = at(t)
        p.path(_blob_path(x, y, r * 1.35, n=8, amp=0, ry=r, turn=math.radians(a)), p.solid(phar))
    x, y, a = at(.145)
    p.dot(x, y, 1.6, S.tone(phar, -.12))


def _person(p, female=False):
    p.space(90, 200)
    cx = 45
    hip = 21 if female else 19
    waist = 14.5 if female else 17
    segs = [("L", (cx + 5.5, 38)),
            ("C", ((cx + 5.5, 43), (cx + 9, 46), (cx + 15, 47))),            # the neck into the shoulder
            ("C", ((cx + 27, 48), (cx + 34, 55), (cx + 34.5, 67))),
            ("L", (cx + 37, 110)),
            ("C", ((cx + 37.5, 118), (cx + 35, 123), (cx + 31, 123))),       # the hand
            ("C", ((cx + 27, 123), (cx + 25, 119), (cx + 25, 113))),
            ("L", (cx + 23.5, 76)),
            ("C", ((cx + 23, 71), (cx + 19, 71), (cx + 18.5, 76))),          # the armpit
            ("C", ((cx + 18.5, 86), (cx + waist, 92), (cx + waist, 100))),   # the waist
            ("C", ((cx + waist, 108), (cx + hip, 112), (cx + hip, 122))),    # the hip
            ("L", (cx + 16, 187)),
            ("C", ((cx + 16, 194), (cx + 13, 197), (cx + 9, 197))),          # the foot
            ("C", ((cx + 5, 197), (cx + 2.5, 194), (cx + 2.5, 189))),
            ("L", (cx + 1.6, 128)),
            ("C", ((cx + 1.6, 124), (cx, 123), (cx, 123)))]
    if female:                                                     # hair to the shoulders, behind the head
        p.path(f"M{cx - 15},22 C{cx - 18},-1 {cx + 18},-1 {cx + 15},22 L{cx + 16.5},35 C{cx + 16.5},40 {cx + 10},41 "
               f"{cx + 8},37 L{cx - 8},37 C{cx - 10},41 {cx - 16.5},40 {cx - 16.5},35 Z", p.solid(p.tone(-.22)))
    p.path(_mirror((cx, 38), segs, cx), p.solid(kind="linear"))
    p.ell(cx, 19, 13.5 if not female else 12.5, 16 if not female else 15.5, p.solid())


@glyph("human", "organisms", "Human", 18, 40, "organism", aliases=("patient", "person", "donor", "participant", "man"))
def _human(p):
    _person(p)


@glyph("human_female", "organisms", "Human (female)", 18, 40, "organism", aliases=("woman", "female patient", "mother"))
def _human_f(p):
    _person(p, True)


@glyph("rabbit", "organisms", "Rabbit", 40, 33, "organism",
       aliases=("rabbits", "bunny", "new zealand white", "lagomorph"))
def _rabbit(p):
    p.space(200, 165)
    pink = _pink(p)
    line = S.darker(p.color, .3) if p.st.fill != "none" else p.st.ink
    p.circ(34, 118, 11, p.solid(S.lighter(p.color, .6)))                            # the tail
    p.path("M158,62 C152,40 158,16 172,8 C180,20 180,44 170,64 Z", p.solid(p.tone(-.14)))      # the far ear
    p.path("M150,146 C146,152 150,156 158,156 L176,156 C182,156 182,149 176,148 L164,144 Z", p.solid(p.tone(-.1)))
    body = ("M190,84 C190,70 178,58 160,58 C150,58 142,62 136,68 C112,52 70,54 48,84 C32,106 34,140 52,150 "
            "L150,150 C160,150 164,140 160,130 C158,122 160,114 166,108 C180,106 190,96 190,84 Z")
    p.path(body, p.solid())
    p.shade("M60,146 C90,152 130,152 156,144 C140,136 90,136 60,146 Z", "#FFFFFF", .38)
    p.stroke("M62,146 C50,120 66,94 94,98 C116,102 124,128 110,148", line, w=_thin(p, .8))    # the haunch
    p.path("M60,146 C56,153 62,158 72,158 L112,158 C119,158 119,150 112,149 L84,146 Z", p.solid())  # the hind foot
    p.path("M134,146 C130,152 134,157 142,157 L160,157 C166,157 166,150 160,149 L148,144 Z", p.solid())
    p.path("M142,64 C132,44 134,16 146,4 C158,16 160,44 154,64 Z", p.solid(p.tone(.05)))       # the near ear
    p.shade("M145,58 C139,42 140,22 146,12 C153,22 154,42 151,58 Z", pink, 1)
    _eye(p, 168, 78, 4.6)
    p.dot(190, 85, 3.2, pink if p.st.fill != "none" else p.st.ink)
    p.stroke("M182,92 L194,100 M181,94 L190,104", line, w=_thin(p, .55))


@glyph("pig", "organisms", "Pig", 50, 31, "organism", aliases=("pigs", "swine", "minipig", "porcine", "sus scrofa"))
def _pig(p):
    """A pig from the side, facing right. Drawn large: a paler belly, the inside of the ear, the nostrils and
    mouth, cloven hooves, skin folds at the neck and a few bristles. pose "colors": {"body", "ear", "snout",
    "hooves", "tail"}."""
    p.space(250, 155)
    base = p.part("body", p.nat("#F2B9BD"))
    deep = S.darker(base, .14)
    hoof = p.part("hooves", S.tone(base, -.32, chroma=.6))
    ear = p.part("ear", deep)
    snout = p.part("snout", S.darker(base, .1))
    tail = p.part("tail", S.darker(base, .3))
    line = _o_edge(p, base)
    rich = _o_rich(p)
    lw = max(p.st.stroke, .01) if p.st.outline != "none" else .01
    p.stroke("M40,66 C28,64 24,50 32,46 C40,42 46,52 38,56", tail, w=_thin(p, 2.2))   # the curly tail

    def leg(x, far):
        d = f"M{x},110 L{x + 1},136 C{x + 1},147 {x + 19},147 {x + 19},136 L{x + 21},110"
        tone = S.darker(base, .2 if far else .07)
        p.path(d + " Z", f'fill="{tone}"' if p.st.fill in ("gradient", "cel", "flat") and not p.doc.flat
               else p.fill_only(deep if far else base))
        p.path(f"M{x + 1},135 L{x + 1},138 C{x + 1},147 {x + 19},147 {x + 19},138 L{x + 19},135 Z", p.solid(hoof))
        if rich:                                           # the cleft of the hoof
            _o_line(p, f"M{x + 10},137 L{x + 10},146", hoof, .5)
        if p.st.outline != "none" and p.st.stroke > 0:
            p.stroke(d, line, w=lw)

    leg(84, True)
    leg(184, True)
    body = ("M38,80 C36,50 76,32 124,32 C156,32 182,38 198,50 C210,52 222,60 230,70 L244,76 C249,78 249,96 244,98 "
            "L230,102 C224,112 212,120 198,122 C190,128 180,130 170,130 L78,130 C54,130 38,110 38,80 Z")
    p.path(body, p.solid(base))
    if rich:
        _o_lit(p, "M56,118 C80,128 140,130 196,118 C190,126 180,130 170,130 L78,130 C66,130 60,124 56,118 Z", base,
               .05)                                        # the paler belly
        _o_lit(p, "M48,70 C54,48 84,38 124,38 C150,38 172,42 188,50 C160,44 124,44 96,48 C72,52 56,60 48,70 Z",
               base, .05)
        for d in ("M202,56 C198,64 198,72 202,80", "M208,60 C205,66 205,72 208,78"):   # folds at the neck
            _o_line(p, d, base, .5)
        for x, y in ((96, 40), (120, 37), (146, 38), (170, 42), (70, 48)):            # bristles along the back
            _o_line(p, f"M{x},{y} L{x - 2},{y - 4} M{x + 4},{y} L{x + 3},{y - 4.5}", base, .4)
    else:
        p.shade("M60,124 C100,132 160,132 200,118 C170,112 100,112 60,124 Z", "#FFFFFF", .3)
    leg(60, False)
    leg(156, False)
    p.stroke("M196,60 C188,76 190,102 200,118", line, w=_thin(p, .7))                               # the jowl
    p.path("M190,50 C190,32 202,22 216,26 C218,42 210,56 198,62 Z", p.solid(ear))                   # the ear
    if rich:
        _o_lit(p, "M196,50 C196,38 204,31 212,32 C212,42 206,52 199,56 Z", ear, .06)
    p.ell(245, 87, 4.4, 11, p.solid(snout))                                                          # the snout
    p.dot(245.5, 83, 1.4, hoof)
    p.dot(245.5, 91, 1.4, hoof)
    _eye(p, 220, 72, 3.8)
    if rich:
        p.stroke("M215,68 L213,65 M218,67 L217,64 M221,67 L222,64", line, w=_thin(p, .4))  # lashes
    p.stroke("M228,104 C222,106 216,104 212,100", line, w=_thin(p, .8))


@glyph("frog", "organisms", "Frog (Xenopus)", 34, 36, "organism",
       aliases=("xenopus", "xenopus laevis", "african clawed frog", "amphibian", "toad"))
def _frog(p):
    """A clawed frog from above. Drawn large: the webbed hind feet with their black claws, the stitch-like
    lateral line organs along the back, the eyes on top of the head and the nostrils. pose "colors": {"body",
    "limbs", "spots", "eye"}."""
    p.space(170, 180)
    green = p.part("body", p.nat("#93A85C"))
    deep = p.part("limbs", S.darker(green, .22))
    spots = p.part("spots", S.darker(green, .32))
    eyec = p.part("eye", S.lighter(green, .25))
    line = _o_edge(p, green)
    rich = _o_rich(p)
    cx = 85
    for sgn in (-1, 1):
        def q(x, y, s_=sgn):
            return f"{cx + s_ * x:.0f},{y:.0f}"
        # a hind leg folded beside the body, with its webbed foot
        p.path(f"M{q(22, 108)} C{q(50, 96)} {q(70, 108)} {q(66, 128)} C{q(64, 140)} {q(50, 150)} {q(36, 150)} "
               f"L{q(60, 156)} L{q(72, 172)} L{q(54, 164)} L{q(48, 178)} L{q(40, 164)} L{q(26, 172)} "
               f"L{q(30, 154)} C{q(20, 146)} {q(14, 130)} {q(22, 108)} Z", p.solid(deep))
        if rich:
            _o_lit(p, f"M{q(40, 156)} L{q(62, 162)} L{q(54, 162)} L{q(48, 170)} L{q(42, 162)} L{q(32, 166)} Z",
                   deep, .07)                              # the web between the toes
            for x, y in ((72, 172), (48, 178), (26, 172)):  # the claws
                p.circ(cx + sgn * x, y, 2.2, p.fill_only(S.tone(deep, -.2, chroma=.5)))
            _o_line(p, f"M{q(30, 116)} C{q(46, 110)} {q(58, 116)} {q(58, 128)}", deep, .5)
        # a fore limb with four fingers
        p.path(f"M{q(30, 58)} C{q(44, 56)} {q(56, 46)} {q(62, 34)} L{q(74, 26)} L{q(66, 38)} L{q(78, 40)} "
               f"L{q(66, 46)} L{q(72, 56)} L{q(60, 50)} C{q(54, 62)} {q(42, 70)} {q(30, 72)} Z", p.solid(deep))
    body = _mirror((cx, 8), [("C", ((cx + 18, 8), (cx + 30, 20), (cx + 32, 38))),
                             ("C", ((cx + 44, 60), (cx + 46, 96), (cx + 34, 124))),
                             ("C", ((cx + 26, 140), (cx + 12, 146), (cx, 146)))], cx)
    p.path(body, p.solid(green))
    if rich:
        _o_lit(p, f"M{cx - 8},40 C{cx - 4},34 {cx + 4},34 {cx + 8},40 C{cx + 14},70 {cx + 12},110 {cx},128 "
                  f"C{cx - 12},110 {cx - 14},70 {cx - 8},40 Z", green, .05)
        _o_lit(p, f"M{cx + 30},40 C{cx + 42},62 {cx + 43},96 {cx + 32},122 C{cx + 24},138 {cx + 12},146 {cx},146 "
                  f"C{cx + 16},140 {cx + 30},124 {cx + 36},100 C{cx + 38},80 {cx + 36},58 {cx + 30},40 Z", green, -.05)
    else:
        p.shade(f"M{cx - 8},40 C{cx - 4},34 {cx + 4},34 {cx + 8},40 C{cx + 14},70 {cx + 12},110 {cx},128 "
                f"C{cx - 12},110 {cx - 14},70 {cx - 8},40 Z", "#FFFFFF", .16)
    if p.st.fill != "none":
        for x, y, r in ((-18, 70, 4), (16, 84, 5), (-10, 104, 4.4), (22, 58, 3.2), (-24, 96, 3), (8, 118, 3.4),
                        (-4, 62, 2.6)):
            p.dot(cx + x, y, r, spots)
    if rich:                                               # the lateral line organs: rows of short stitches
        for sgn in (-1, 1):
            for k in range(9):
                y = 40 + k * 10
                x = cx + sgn * (26 + 5 * math.sin((y - 40) / 90 * math.pi))
                _o_line(p, f"M{x:.1f},{y} L{x:.1f},{y + 4.5}", green, .55)
    for sgn in (-1, 1):
        p.circ(cx + sgn * 17, 22, 7.5, p.solid(eyec))
        if rich:
            p.circ(cx + sgn * 17, 22, 5.6, p.solid(p.nat("#C9A864") if p.natural else S.lighter(p.color, .3)))
        _eye(p, cx + sgn * 17, 22, 4.4)
    p.stroke(f"M{cx - 4},12 L{cx - 3},13 M{cx + 4},12 L{cx + 3},13", line, w=_thin(p, 1))


@glyph("embryo", "organisms", "Mouse embryo", 28, 32, "tissue",
       aliases=("mouse embryo", "e10.5", "e12.5", "fetus", "foetus", "embryonic"))
def _embryo(p):
    p.space(140, 160)
    base = p.color
    deep = S.darker(base, .14)
    line = S.darker(base, .36) if p.st.fill != "none" else p.st.ink
    # curled, head down to the right: tail, body with the head, limb buds, heart, eye, somites along the back
    _ribbon(p, [(64, 138), (84, 150), (104, 140), (100, 122), (98, 114), (90, 112), (86, 118)],
            lambda t: 11 - 8 * t, p.solid(base), n=12)
    body = ("M84,12 C112,12 130,30 130,54 C130,72 118,84 104,86 C96,88 92,94 96,102 C100,112 96,128 82,140 "
            "C66,152 42,150 28,134 C10,112 10,70 26,44 C38,24 60,12 84,12 Z")
    p.path(body, p.solid(base))
    p.shade("M84,20 C106,20 122,34 122,54 C122,66 114,76 104,78 C104,60 92,44 70,40 C74,30 78,22 84,20 Z",
            "#FFFFFF", .28)
    p.ell(84, 104, 9, 12, p.solid(deep))                                       # the fore limb bud
    p.ell(66, 136, 12, 8, p.solid(deep))                                       # the hind limb bud
    p.ell(100, 96, 10, 9, p.solid(S.mix(base, _c(p, "accent"), .45)))           # the heart
    if p.st.fill != "none":
        for i in range(9):                                                     # somites
            a = math.radians(150 + i * 14)
            p.dot(70 + 50 * math.cos(a), 90 - 50 * math.sin(a), 2.6, S.darker(base, .26))
    p.circ(106, 52, 5.6, p.solid(S.lighter(base, .5)))
    _eye(p, 106, 52, 3.4, glint=False)
    p.stroke("M112,76 C106,80 100,80 96,76", line, w=_thin(p, .7))


@glyph("monkey", "organisms", "Macaque", 36, 36, "organism",
       aliases=("macaque", "rhesus", "rhesus macaque", "nhp", "non-human primate", "primate", "cynomolgus"))
def _monkey(p):
    """A macaque sitting, facing right. Drawn large: tufts of fur at the crown and cheek, a paler chest, the brow,
    nostrils and mouth of the bare face, the inside of the ear, and fingers and toes. pose "colors": {"fur",
    "skin"}."""
    p.space(180, 180)
    fur = p.part("fur", p.nat("#B49A7A"))
    deep = S.darker(fur, .16)
    skin = p.part("skin", p.nat("#E8B8A4") if p.natural else S.lighter(p.color, .45))
    line = _o_edge(p, fur)
    rich = _o_rich(p)
    # sitting, facing right: tail, far arm, body, bent leg, near arm, head with its bare face
    _ribbon(p, [(40, 150), (22, 162), (6, 150), (10, 128), (12, 116), (20, 110), (26, 112)],
            lambda t: 9 - 5 * t, p.solid(deep), n=12)
    p.path("M112,84 C124,96 132,120 134,146 C134,154 146,156 148,148 C150,120 140,92 126,76 Z", p.solid(deep))
    p.path("M133,144 C133,156 138,162 144,160 C149,158 149,150 148,144 Z", p.solid(skin))
    body = ("M110,52 C84,44 52,62 40,100 C30,130 32,158 46,168 L96,168 C112,168 122,156 120,140 "
            "C128,118 130,90 122,66 C120,58 116,54 110,52 Z")
    p.path(body, p.solid(fur))
    if rich:
        _o_lit(p, "M108,70 C118,90 118,124 106,150 C122,130 126,96 118,72 Z", fur, .07)       # the paler chest
        _o_lit(p, "M44,104 C40,128 40,150 48,164 C38,150 36,126 44,104 Z", fur, -.05)
        for x, y in ((48, 92), (40, 118), (38, 142)):                                         # fur along the back
            _o_line(p, f"M{x},{y} C{x - 4},{y + 3} {x - 5},{y + 7} {x - 4},{y + 10}", fur, .45)
    else:
        p.shade("M108,70 C116,90 114,124 104,150 C120,130 124,96 118,72 Z", "#FFFFFF", .3)
    # the bent leg: thigh, shin and foot
    p.path("M60,168 C52,140 70,118 96,122 C116,126 128,140 132,156 L150,160 C158,162 158,172 150,172 "
           "L70,172 C64,172 61,171 60,168 Z", p.solid(fur))
    p.path("M132,158 L152,160 C160,162 160,173 152,173 L128,173 Z", p.solid(skin))
    if rich:
        _o_line(p, "M144,166 L156,166 M142,169.5 L156,169.5", skin, .4)                      # the toes
        _o_line(p, "M70,150 C80,136 96,132 110,138", fur, .45)
    # the near arm, resting on the knee
    p.path("M96,74 C84,84 82,104 90,122 C96,134 108,142 118,142 C126,142 128,132 120,128 C112,122 108,108 110,92 "
           "C112,82 106,72 96,74 Z", p.solid(fur))
    p.path("M114,128 C122,126 130,130 130,137 C130,144 120,144 114,141 Z", p.solid(skin))
    if rich:
        _o_line(p, "M122,133 L129,134 M121,137 L129,139", skin, .4)                          # the fingers
    p.circ(98, 42, 9, p.solid(skin))                                             # the ear
    if rich:
        p.circ(98.5, 42.5, 4.6, p.fill_only(S.tone(skin, -.08)))
    p.circ(124, 44, 30, p.solid(fur))
    if rich:                                                                     # tufts at the crown and cheek
        p.path("M104,26 C108,14 120,10 130,14 C122,14 116,18 112,26 C110,20 106,22 104,26 Z", p.solid(fur))
        p.path("M110,66 C104,70 102,76 104,80 C108,76 112,74 118,74 Z", p.solid(fur))
    p.path("M128,24 C146,22 158,36 156,52 C162,58 162,70 152,74 C142,78 126,76 120,64 C112,50 114,28 128,24 Z",
           p.solid(skin))
    if rich:
        _o_lit(p, "M124,34 C130,28 140,27 148,30 C138,32 130,38 127,44 Z", skin, .05)
        _o_line(p, "M124,38 C130,35 136,36 140,38 M138,38 C142,36 148,36 152,39", skin, .55)   # the brow
    _eye(p, 142, 44, 3.4)
    _eye(p, 128, 45, 3.2)
    p.stroke("M148,58 L150,60 M142,66 C146,69 152,68 155,65", line, w=_thin(p, .8))
    if rich:
        p.dot(153, 56, 1.1, S.tone(skin, -.25))


@glyph("plant", "organisms", "Plant", 26, 32, "organism", aliases=("arabidopsis", "crop", "leaf"))
def _plant(p):
    """pose: {"stage": "juvenile" (four round seed-pale leaves from above), "rosette" (the grown rosette from
    above), "flowering" (rosette and a tall flowering stalk), "bushy" (many thin shoots and small leaves from one
    base: a witches' broom)}: one plant through its life, or a normal one beside an overgrown one. Drawn large
    (the plain plant): the veins of the leaves, a bud at the tip, and the roots with their root hairs in the soil.
    pose "colors": {"leaves", "stem", "roots", "soil"}."""
    stage = re.sub(r"[^a-z]", "", str(p.p.get("stage") or "").lower())
    stage = {"adult": "rosette", "vegetative": "rosette", "flower": "flowering", "bolting": "flowering",
             "reproductive": "flowering", "broom": "bushy", "witchesbroom": "bushy", "bush": "bushy",
             "branched": "bushy", "young": "juvenile", "seedling": "juvenile"}.get(stage, stage)
    if p.p.get("detail") or p.p.get("style"):       # the fuller manner of each stage (_a7_plant_posed)
        if _a7_plant_posed(p, stage):
            return
    if stage in ("juvenile", "rosette", "flowering", "bushy"):
        return _plant_stage(p, stage)
    p.space(130, 160)
    green = p.part("leaves", p.nat("#74AD5A"))
    stem = p.part("stem", S.darker(green, .22))
    root = p.part("roots", p.nat("#B08D62") if p.natural else S.darker(p.color, .3))
    # detailed by size alone: pose "detail" picks a stage's fuller manner (above) and otherwise changes nothing
    rich = min(p.w, p.h) >= DETAIL_PT or max(p.w, p.h) >= 1.8 * DETAIL_PT
    roots = ("M65,112 C63,126 66,140 62,156", "M65,116 C56,124 50,134 40,140", "M65,118 C76,126 82,136 94,142",
             "M63,132 C56,138 54,146 50,152", "M66,134 C72,140 76,146 78,154")
    if rich:
        soil = p.part("soil", p.nat("#CDB393") if p.natural else S.lighter(p.color, .55))
        p.path("M4,112 L126,112 L126,158 C126,159 125,160 124,160 L6,160 C5,160 4,159 4,158 Z",
               p.solid(soil, kind="linear"))
        if p.st.fill != "none":
            for i in range(26):
                x, y = 10 + (i * 37) % 110, 118 + (i * 23) % 38
                p.dot(x, y, 1.1 + (i % 3) * .35, S.tone(soil, -.08 if i % 2 else .05))
        for d in roots:
            p.stroke(d, root, w=max(.6, p.st.line * 1.1))
        for x, y, a in ((62, 150, 200), (45, 138, 250), (88, 140, 300), (52, 150, 220), (77, 150, 330),
                        (64, 140, 160)):                  # root hairs
            r = math.radians(a)
            p.stroke(f"M{x},{y} L{x + 4 * math.cos(r):.1f},{y + 4 * math.sin(r):.1f}", root, w=_thin(p, .35))
    else:
        for d in roots:
            p.stroke(d, root, w=max(.5, p.st.line * .9))
        p.stroke("M10,112 L120,112", S.mix(root, p.st.bg, .35), w=max(.4, p.st.line * .7))
    p.stroke("M65,112 C64,90 66,60 64,34", stem, w=max(.8, p.st.line * 1.7))
    leaves = (("M64,96 C44,96 20,88 8,70 C30,62 54,72 64,96 Z", "M64,96 C48,84 28,76 8,70", -1),
              ("M65,84 C86,86 110,78 122,58 C100,52 76,62 65,84 Z", "M65,84 C82,70 102,62 122,58", 1),
              ("M64,64 C46,62 26,50 20,32 C40,30 58,42 64,64 Z", "M64,64 C52,50 36,38 20,32", -1),
              ("M65,52 C82,52 100,40 106,24 C88,22 70,34 65,52 Z", "M65,52 C76,40 92,30 106,24", 1),
              ("M64,36 C54,26 54,10 64,2 C74,10 74,26 64,36 Z", "M64,36 L64,2", 0))
    nums = re.compile(r"-?\d+\.?\d*")
    for i, (leaf, rib, side) in enumerate(leaves):
        col = S.lighter(green, .12) if i % 2 else green
        p.path(leaf, p.solid(col))
        if rich:
            v = [float(n) for n in nums.findall(rib)]
            (x0, y0), (x1, y1) = (v[0], v[1]), (v[-2], v[-1])
            # the lit half of the leaf: between the midrib and its upper edge
            _o_lit(p, leaf.split(" Z")[0].rsplit(" C", 1)[0] + " " + rib.replace("M", "L", 1) + " Z"
                   if side else f"M{x0},{y0} C57,26 58,12 64,2 Z", col, .05)
            for k in (.3, .5, .7):                        # the side veins
                mx, my = x0 + (x1 - x0) * k, y0 + (y1 - y0) * k
                dx, dy = (x1 - x0) / 7, (y1 - y0) / 7
                nx, ny = -(y1 - y0) / 9, (x1 - x0) / 9
                p.stroke(f"M{mx:.1f},{my:.1f} L{mx + dx + nx:.1f},{my + dy + ny:.1f} M{mx:.1f},{my:.1f} "
                         f"L{mx + dx - nx:.1f},{my + dy - ny:.1f}", stem, w=_thin(p, .4))
        p.stroke(rib, stem, w=_thin(p, .6))


@glyph("seedling", "organisms", "Seedling", 22, 26, "organism", aliases=("cotyledons", "sprout", "germinated seed",
                                                                     "young plant"))
def _seedling(p):
    """Two seed leaves on a short stem with a single root: the plant a few days old."""
    p.space(110, 130)
    green = p.part("leaves", p.nat("#8CC152"))
    stem = p.part("stem", S.darker(green, .25))
    root = p.part("roots", p.nat("#B08D62") if p.natural else S.darker(p.color, .3))
    p.stroke("M55,78 C54,92 57,106 53,126", root, w=max(.5, p.st.line * .9))
    p.stroke("M54,96 C48,102 46,108 40,112", root, w=max(.4, p.st.line * .7))
    p.stroke("M8,78 L102,78", S.mix(root, p.st.bg, .35), w=max(.4, p.st.line * .7))
    p.stroke("M55,78 C54,64 56,52 55,40", stem, w=max(.8, p.st.line * 1.7))
    p.path("M55,42 C40,46 16,40 6,22 C22,8 48,18 55,42 Z", p.solid(green))
    p.path("M55,42 C70,46 94,40 104,22 C88,8 62,18 55,42 Z", p.solid(S.lighter(green, .12)))
    p.stroke("M55,42 C42,34 24,26 6,22", stem, w=_thin(p, .6))
    p.stroke("M55,42 C68,34 86,26 104,22", stem, w=_thin(p, .6))


@glyph("rosette", "organisms", "Rosette (plant from above)", 30, 30, "organism",
       aliases=("vegetative plant", "arabidopsis rosette", "adult plant", "leaf rosette"))
def _rosette(p):
    """A rosette seen from above: eight leaves round a centre, the older ones longer."""
    green = p.part("leaves", p.nat("#4E9A4A"))
    rib = S.darker(green, .25)
    cx, cy = 50, 50
    for i in range(8):
        a = math.radians(i * 45 + (0 if i % 2 == 0 else 8))
        ln = 44 if i % 2 == 0 else 34
        wd = 13 if i % 2 == 0 else 11
        ca, sa = math.cos(a), math.sin(a)
        tx, ty = cx + ln * ca, cy + ln * sa
        mx, my = cx + ln * .55 * ca, cy + ln * .55 * sa
        lx, ly, rx, ry = mx - wd * sa, my + wd * ca, mx + wd * sa, my - wd * ca
        p.path(f"M{f(cx + 5 * ca)},{f(cy + 5 * sa)} Q{f(lx)},{f(ly)} {f(tx)},{f(ty)} Q{f(rx)},{f(ry)} "
               f"{f(cx + 5 * ca)},{f(cy + 5 * sa)} Z", p.solid(green if i % 2 == 0 else S.lighter(green, .14)))
        p.stroke(f"M{f(cx + 5 * ca)},{f(cy + 5 * sa)} L{f(cx + ln * .86 * ca)},{f(cy + ln * .86 * sa)}", rib,
                 w=_thin(p, .5))
    p.circ(cx, cy, 5, p.solid(S.lighter(green, .3)))


@glyph("flowering_plant", "organisms", "Flowering plant", 26, 40, "organism",
       aliases=("bolting plant", "inflorescence", "flowering arabidopsis", "mature plant"))
def _flowering(p):
    """A rosette at the base and a tall branched stalk with small flowers at the tips."""
    p.space(130, 200)
    green = p.part("leaves", p.nat("#4E9A4A"))
    stem = p.part("stem", S.darker(green, .2))
    petal = p.part("flowers", p.nat("#FFFFFF") if p.natural else S.lighter(p.color, .6))
    p.stroke("M65,168 C63,120 67,70 64,18", stem, w=max(.8, p.st.line * 1.5))
    for d, tip in (("M65,120 C76,108 86,96 96,76", (96, 76)), ("M65,96 C54,86 44,74 36,56", (36, 56)),
                   ("M65,66 C74,58 80,48 86,34", (86, 34)), ("M64,44 C58,38 52,30 48,20", (48, 20))):
        p.stroke(d, stem, w=max(.6, p.st.line * 1.1))
        p.circ(tip[0], tip[1], 5.5, f'fill="{petal}" stroke="{stem}" stroke-width="{f(_thin(p, .6))}"')
        p.circ(tip[0], tip[1], 1.8, f'fill="{p.nat("#E8C53A")}"')
    p.circ(64, 14, 6.5, f'fill="{petal}" stroke="{stem}" stroke-width="{f(_thin(p, .6))}"')
    p.circ(64, 14, 2.2, f'fill="{p.nat("#E8C53A")}"')
    for i, (leaf, rib) in enumerate((
            ("M65,172 C44,176 18,172 4,158 C24,146 52,152 65,172 Z", "M65,172 C46,164 24,160 4,158"),
            ("M65,172 C86,176 112,172 126,158 C106,146 78,152 65,172 Z", "M65,172 C84,164 106,160 126,158"),
            ("M65,174 C50,186 30,194 12,190 C24,176 48,168 65,174 Z", "M65,174 C48,180 28,188 12,190"),
            ("M65,174 C80,186 100,194 118,190 C106,176 82,168 65,174 Z", "M65,174 C82,180 102,188 118,190"),
            ("M65,170 C52,156 46,142 50,130 C62,138 68,154 65,170 Z", "M65,170 C58,156 52,142 50,130"),
            ("M65,170 C78,156 84,142 80,130 C68,138 62,154 65,170 Z", "M65,170 C72,156 78,142 80,130"))):
        p.path(leaf, p.solid(S.lighter(green, .12) if i % 2 else green))
        p.stroke(rib, stem, w=_thin(p, .5))


def _inset(p, uw, uh, foot=False):
    """A pen for a drawing of the proportions uw : uh set whole inside p's box (standing on its foot, or in its
    middle); what it draws goes into p."""
    k = min(p.w / uw, p.h / uh)
    w, h = uw * k, uh * k
    q = Pen(p.doc, p.x0 + (p.w - w) / 2, p.y0 + (p.h - h if foot else (p.h - h) / 2), w, h, p.color, p.p)
    q.natural, q.out = p.natural, p.out
    return q


def _plant_stage(p, stage):
    if stage == "rosette":
        return _rosette(_inset(p, 30, 30))
    if stage == "flowering":
        return _flowering(_inset(p, 26, 40, foot=True))
    if stage == "juvenile":
        q = _inset(p, 30, 30)
        green = q.nat("#B9D531")
        rib = S.darker(green, .25)
        for i, (ln, wd) in enumerate(((27, 15), (22, 13), (26, 14), (21, 12))):
            a = math.radians(i * 90 + 38)
            ca, sa = math.cos(a), math.sin(a)
            x, y = 50 + (ln * .62 + 5) * ca, 50 + (ln * .62 + 5) * sa
            q.out.append(f'<ellipse cx="{f(q.X(x))}" cy="{f(q.Y(y))}" rx="{f(q.sx(ln * .62))}" ry="{f(q.sy(wd))}" '
                         f'transform="rotate({math.degrees(a):.1f} {f(q.X(x))} {f(q.Y(y))})" '
                         f'{q.solid(green if i % 2 == 0 else S.lighter(green, .14))}/>')
            q.stroke(f"M{50 + 4 * ca:.1f},{50 + 4 * sa:.1f} L{50 + ln * ca:.1f},{50 + ln * sa:.1f}", rib,
                     w=_thin(q, .5))
        return q.circ(50, 50, 4.5, q.solid(S.lighter(green, .25)))
    # bushy: a crowded rosette at the foot and many thin shoots fanning up from it, each with small leaves
    q = _inset(p, 150, 160, foot=True)
    q.space(150, 160)
    green = q.nat("#3F9A48")
    stem = S.darker(green, .2)
    lw = max(.5, q.st.line * .9)

    def leaf(x, y, a, ln, wd, k):
        ca, sa = math.cos(a), math.sin(a)
        tx, ty = x + ln * ca, y + ln * sa
        mx, my = x + ln * .5 * ca, y + ln * .5 * sa
        q.path(f"M{x:.1f},{y:.1f} Q{mx - wd * sa:.1f},{my + wd * ca:.1f} {tx:.1f},{ty:.1f} "
               f"Q{mx + wd * sa:.1f},{my - wd * ca:.1f} {x:.1f},{y:.1f} Z",
               q.solid(green if k % 2 == 0 else S.lighter(green, .14)))

    tips = ((14, 44), (30, 20), (48, 34), (60, 8), (76, 26), (92, 6), (104, 30), (122, 16), (138, 46))
    for i, (tx, ty) in enumerate(tips):
        bx = 75 + (tx - 75) * .12
        c1, c2 = (bx + (tx - bx) * .2, 96), (tx - (tx - 75) * .12, ty + 34)
        q.stroke(f"M{bx:.1f},128 C{c1[0]:.1f},{c1[1]} {c2[0]:.1f},{c2[1]:.1f} {tx},{ty}", stem, w=lw)
        for j, t in enumerate((.5, .72, .9)):
            m = 1 - t
            x = m ** 3 * bx + 3 * m * m * t * c1[0] + 3 * m * t * t * c2[0] + t ** 3 * tx
            y = m ** 3 * 128 + 3 * m * m * t * c1[1] + 3 * m * t * t * c2[1] + t ** 3 * ty
            side = 1 if (i + j) % 2 else -1
            leaf(x, y, math.radians(-90 + side * (52 + 9 * ((i + j) % 3))), 11 - j * 2, 3.2, i + j)
        q.circ(tx, ty, 2.6, q.solid(S.lighter(green, .35)))
    for i, (a, ln) in enumerate(((182, 60), (194, 46), (207, 58), (222, 42), (242, 32), (298, 32), (318, 42),
                                 (333, 56), (346, 48), (358, 62), (203, 32), (252, 24), (288, 24), (337, 32))):
        a = math.radians(a)
        leaf(75 + 7 * math.cos(a), 141 + 3 * math.sin(a), a, ln, 9 if i < 10 else 7.5, i)



# ================================================================== organs and tissue
_ART, _VEIN = "#D9564C", "#5F88C6"


def _vessel_col(p, c):
    return p.nat(c) if p.natural else S.mix(c, p.color, .5)


# The organs share a few flat strokes: a part's lit side (the same hue a step lighter, no outline), a deeper fold of
# it, and lines (sulci, fissures, folds) in the darker tone of the part they are drawn on. An element drawn large
# (Pen.rich) shows its anatomy: vessels, the inside of a cut organ, folds; at icon size it stays its silhouette.
def _o_rich(p):
    """Pen.rich, and also an element drawn long (a bone, a person, a vessel) whose short side is under DETAIL_PT
    but whose long side is well over it; pose "detail" still decides when it is given."""
    d = str(p.p.get("detail", "")).strip().lower()
    if d in ("simple", "icon", "low", "false", "plain", "rich", "detailed", "high", "true", "full"):
        return p.rich
    return p.rich or max(p.w, p.h) >= 1.8 * DETAIL_PT


def _own(p, hexc, dl=0.0):
    """A part's natural colour, or (given a colour of its own) a tone of the element's colour."""
    return p.nat(hexc) if p.natural else (S.tone(p.color, dl) if dl else p.color)


def _o_edge(p, c):
    st = p.st
    if st.fill == "none" or st.outline == "ink":
        return st.edge or st.ink
    return S.edge_tone(c) if st.outline == "tone" else S.darker(c, .38)


def _o_lit(p, d, c, dl=.07):
    """A flat patch of c a step lighter (dl > 0) or deeper (dl < 0), no outline; nothing in an outline-only look."""
    if p.st.fill != "none":
        p.out.append(f'<path d="{p.d(d)}" fill="{S.tone(c, dl, chroma=.9 if dl > 0 else 1.06)}"/>')


def _o_line(p, d, c, k=.6):
    p.stroke(d, _o_edge(p, c), w=_thin(p, k))


def _o_tube(p, d, w, c, cap="round"):
    """A tube of width w design units along an open path, outlined at its edge (a vessel, a duct, a bronchus)."""
    k = min(p.w / p.uw, p.h / p.uh)
    sw = max(p.st.stroke, .35) if p.st.stroke else .5
    body = p.st.bg if p.st.fill == "none" else c
    p.out.append(f'<path d="{p.d(d)}" fill="none" stroke="{_o_edge(p, c)}" stroke-width="{w * k + 2 * sw:.2f}" '
                 f'stroke-linecap="{cap}" stroke-linejoin="round"/>')
    p.out.append(f'<path d="{p.d(d)}" fill="none" stroke="{body}" stroke-width="{w * k:.2f}" '
                 f'stroke-linecap="{cap}" stroke-linejoin="round"/>')


def _o_tree(p, c, root, trunk, branches, w0=6.0):
    """A branching tube drawn as one shape (only its outer edge outlined): trunk is a Bezier chain from root,
    branches are (x, y, angle, length, width, depth) trees forking from it. Returns the tips."""
    from .cellart import Silhouette
    sil = Silhouette(p, c)
    if trunk:
        sil.branch([root] + trunk, w0, w0 * .85, n=6)
    tips = []
    for x, y, a, ln, w, dep in branches:
        tips += sil.tree(x, y, a, ln, w, dep, spread=30, bend=.1, shrink=.66, tip=.45)
    sil.draw()
    return tips


def _o_clip(p, d):
    """Start a group clipped to the path d (what is drawn next stays inside the organ); close it with
    p.out.append("</g>")."""
    cid = p.doc.uid("oclip")
    p.doc.defs[cid] = f'<clipPath id="{cid}"><path d="{p.d(d)}"/></clipPath>'
    p.out.append(f'<g clip-path="url(#{cid})">')


def _o_scaled(d, cx, cy, kx, ky=None):
    """A path shrunk (or grown) about (cx, cy): the inner layer of a cut organ inside its outer one."""
    ky = kx if ky is None else ky
    out = []
    for cmd, args in _CMD.findall(d):
        nums = [float(n) for n in _NUM.findall(args)]
        out.append(cmd.upper() + " ".join(f"{cx + (nums[i] - cx) * kx:.1f},{cy + (nums[i + 1] - cy) * ky:.1f}"
                                          for i in range(0, len(nums) - 1, 2)))
    return " ".join(out)


@glyph("heart", "organs", "Heart", 28, 30, "tissue", aliases=("cardiac", "myocardium"))
def _heart(p):
    p.space(140, 150)
    red = p.nat("#D8675C")
    art, vein = _vessel_col(p, _ART), _vessel_col(p, _VEIN)
    line = S.darker(red, .32) if p.st.fill != "none" else p.st.ink
    # the great vessels behind the heart: vena cava, the aortic arch with its three branches, the pulmonary trunk
    p.path("M30,8 L44,8 L44,60 L30,60 Z", p.solid(vein))
    for x in (66, 79, 92):
        p.path(f"M{x},4 L{x + 8},4 L{x + 8},24 L{x},24 Z", p.solid(art))
    _ribbon(p, [(64, 66), (62, 40), (62, 18), (84, 18), (108, 18), (112, 40), (112, 62)], lambda t: 17, p.solid(art))
    _ribbon(p, [(86, 70), (84, 54), (70, 42), (48, 40)], lambda t: 15 - 2 * t, p.solid(vein))
    body = ("M40,54 C28,60 20,78 26,98 C32,120 54,138 76,146 C83,148 88,146 92,140 C112,118 126,94 122,72 "
            "C119,56 104,48 88,52 C74,46 54,46 40,54 Z")
    p.path(body, p.solid(red))
    p.ell(36, 68, 13, 15, p.solid(S.darker(red, .1)))          # right atrium
    p.ell(112, 66, 10, 11, p.solid(S.darker(red, .1)))         # left atrial appendage
    p.shade("M42,62 C34,72 32,90 38,104 C40,90 46,74 60,64 C54,58 46,58 42,62 Z", "#FFFFFF", .3)
    p.stroke("M72,54 C76,84 80,116 84,143", line, w=_thin(p, .8))
    p.stroke("M77,88 C88,92 96,100 100,112 M75,74 C66,82 58,92 54,104", line, w=_thin(p, .55))


@glyph("lung", "organs", "Lungs", 34, 30, "tissue", aliases=("lungs", "pulmonary", "airway"))
def _lung(p):
    """The lungs from the front with the trachea and main bronchi. Drawn large: the lobes and their fissures, the
    bronchial tree, the rings of the trachea and clusters of alveoli. pose "colors": {"lobes", "trachea",
    "bronchi"}."""
    p.space(170, 150)
    pink = p.part("lobes", p.nat("#EFA9A2"))
    tube = p.part("trachea", p.nat("#E6D9CF") if p.natural else S.lighter(p.color, .5))
    bron = p.part("bronchi", tube)
    right = "M72,36 C58,28 30,46 16,86 C8,110 8,132 18,140 C34,148 62,142 72,134 C78,120 78,62 72,36 Z"
    left = ("M98,36 C112,28 140,46 154,86 C162,110 162,132 152,140 C140,146 124,142 112,136 C104,128 110,112 104,100 "
            "C96,90 94,62 98,36 Z")
    p.path(right, p.solid(pink))
    p.path(left, p.solid(pink))
    if not _o_rich(p):
        p.shade("M66,42 C50,40 30,60 22,90 C36,66 52,52 68,50 Z", "#FFFFFF", .3)
        p.shade("M104,42 C120,40 140,60 148,90 C134,66 118,52 102,50 Z", "#FFFFFF", .3)
        for d in ("M22,92 C38,90 56,98 74,112", "M36,60 C48,66 60,64 72,58", "M150,100 C134,94 118,84 104,70"):
            _o_line(p, d, pink, .7)
        for d in ("M85,44 C76,56 62,66 50,72 M62,66 C56,78 52,90 50,102 M58,68 C48,64 40,66 34,72",
                  "M85,44 C94,56 108,66 120,72 M108,66 C114,78 118,90 120,102 M112,68 C122,64 130,66 136,72"):
            p.stroke(d, _o_edge(p, bron), w=max(1.0, p.sx(5)))
            p.stroke(d, bron if p.st.fill != "none" else p.st.bg, w=max(.5, p.sx(5) - 2 * max(p.st.stroke, .4)))
        p.path("M77,4 L93,4 L93,46 L77,46 Z", p.solid(tube))
        for y in (12, 20, 28, 36):
            _o_line(p, f"M77,{y} L93,{y}", tube, .6)
        return
    # the lit outer edge of each lung, a deeper fold at the base
    _o_lit(p, "M69,40 C54,36 32,54 22,84 C17,100 16,114 18,128 C22,104 32,78 48,60 C56,52 63,46 69,44 Z", pink)
    _o_lit(p, "M101,40 C116,36 138,54 148,84 C153,100 154,114 152,128 C148,104 138,78 122,60 C114,52 107,46 101,44 Z",
           pink)
    _o_lit(p, "M18,140 C34,148 62,142 72,134 L72,128 C58,136 36,139 18,133 Z", pink, -.05)
    _o_lit(p, "M152,140 C140,146 124,142 112,136 L111,130 C124,136 140,138 153,133 Z", pink, -.05)
    # the fissures: horizontal and oblique on the right lung, oblique on the left
    _o_line(p, "M73,88 C56,85 34,90 14,99", pink, .8)
    _o_line(p, "M14,99 C28,111 41,124 53,139", pink, .8)
    _o_line(p, "M155,91 C144,106 132,122 121,137", pink, .8)
    # the bronchial tree: main bronchi from the carina, lobar bronchi branching into the lobes
    tips = _o_tree(p, bron, (85, 44), [(80, 54), (70, 60), (60, 66)],
                   [(60, 66, -146, 14, 4.2, 2), (60, 66, 176, 16, 4.0, 2), (60, 66, 116, 24, 4.6, 3)], 6.5)
    tips += _o_tree(p, bron, (85, 44), [(90, 54), (100, 60), (110, 66)],
                    [(110, 66, -34, 14, 4.2, 2), (110, 66, 8, 16, 4.0, 2), (110, 66, 64, 24, 4.6, 3)], 6.5)
    # clusters of alveoli at a few of the finest branches
    alv = S.tone(pink, .06, chroma=.9) if p.st.fill != "none" else p.st.bg
    for x, y in tips[2::3]:
        for dx, dy in ((0, 0), (2.6, 1.6), (-2.2, 2.0), (.4, 3.4)):
            p.circ(x + dx, y + dy, 1.9, p.solid(alv))
    # the trachea with its cartilage rings
    p.path("M77,3 C77,1 93,1 93,3 L93,46 L77,46 Z", p.solid(tube))
    _o_lit(p, "M79,4 L82,4 L82,45 L79,45 Z", tube)
    for y in range(8, 44, 5):
        _o_line(p, f"M77,{y} C81,{y + 2.2} 89,{y + 2.2} 93,{y}", tube, .6)


@glyph("liver", "organs", "Liver", 36, 24, "tissue", aliases=("hepatic",))
def _liver(p):
    p.space(180, 120)
    brown = p.nat("#B45A4A")
    line = S.darker(brown, .32) if p.st.fill != "none" else p.st.ink
    p.ell(84, 100, 10, 14, p.solid(p.nat("#8DB05A") if p.natural else S.lighter(p.color, .35)))    # gallbladder
    p.path("M8,44 C10,18 44,8 88,10 C124,10 160,16 174,30 C178,38 168,48 152,54 C132,62 112,72 92,92 "
           "C80,106 56,112 36,104 C16,96 6,70 8,44 Z", p.solid(brown))
    p.shade("M18,40 C24,24 48,18 80,18 C56,24 34,34 26,56 C22,52 18,46 18,40 Z", "#FFFFFF", .28)
    p.stroke("M100,11 C98,36 102,58 96,86", line, w=_thin(p, .8))


@glyph("brain", "organs", "Brain", 34, 28, "tissue", aliases=("cortex", "cns", "cerebrum", "human brain"))
def _brain(p):
    """A human brain from the side, facing left. Drawn large: the sulci and gyri of the four lobes, the folia of
    the cerebellum and the pons on the brainstem. pose "colors": {"cortex", "cerebellum", "brainstem"}."""
    p.space(170, 140)
    pink = p.part("cortex", p.nat("#EDB3A8"))
    cer = p.part("cerebellum", S.tone(pink, -.06))
    stem = p.part("brainstem", S.tone(pink, .05, chroma=.9))
    stem_d = "M92,94 C96,110 100,124 104,138 L122,138 C118,122 114,108 112,92 Z"
    cortex = ("M14,74 C8,46 26,18 62,10 C96,2 138,10 156,40 C168,60 162,84 144,92 C132,98 118,96 108,100 "
              "C92,108 70,106 58,100 C40,104 18,96 14,74 Z")
    p.path(stem_d, p.solid(stem))
    if _o_rich(p):
        p.ell(105, 111, 9, 11, p.solid(S.tone(stem, -.03)))               # the pons
        _o_line(p, "M101,124 C104,128 107,132 109,137", stem, .5)
    p.path("M104,104 C104,88 122,84 138,86 C152,88 160,96 158,108 C156,120 142,124 128,122 C114,120 104,114 104,104 Z",
           p.solid(cer))
    folia = (("M108,96 C122,90 140,92 154,98", "M105,104 C122,99 142,100 157,106", "M108,112 C122,108 140,109 152,114")
             if not _o_rich(p) else
             tuple(f"M{106 + abs(y - 105) * .35:.0f},{y} C{118},{y - 4} {140},{y - 3.5} {157 - abs(y - 104) * .5:.0f},"
                   f"{y + 1}" for y in (92, 97, 102, 107, 112, 117)))
    for d in folia:
        _o_line(p, d, cer, .5 if _o_rich(p) else .55)
    p.path(cortex, p.solid(pink))
    if not _o_rich(p):
        p.shade("M24,60 C24,38 44,22 72,18 C52,28 38,44 34,66 C30,66 26,64 24,60 Z", "#FFFFFF", .3)
        _o_line(p, "M48,86 C66,76 92,76 118,62", pink, .9)
        _o_line(p, "M88,10 C82,28 92,46 84,68", pink, .9)
        for d in ("M40,26 C48,36 44,48 52,58", "M62,14 C66,26 60,40 68,54", "M26,48 C34,54 34,64 42,72",
                  "M110,12 C106,26 114,38 108,52", "M132,22 C126,34 134,46 128,58", "M150,44 C142,52 146,64 138,72",
                  "M66,92 C80,88 94,92 104,86", "M124,70 C132,74 138,82 148,82"):
            _o_line(p, d, pink, .6)
        return
    _o_lit(p, "M20,62 C20,38 42,20 70,14 C98,8 128,12 146,28 C124,18 96,16 72,22 C48,28 30,44 26,66 Z", pink)
    _o_lit(p, "M58,100 C70,106 92,108 108,100 C118,96 132,98 144,92 C136,98 122,100 110,104 C92,112 70,110 58,100 Z",
           pink, -.05)
    # the main sulci: lateral (Sylvian) fissure, central, pre- and postcentral, the frontal and temporal sulci
    for d in ("M46,88 C64,78 90,76 118,62", "M90,8 C84,26 94,44 86,70", "M72,10 C66,28 74,46 66,72",
              "M106,10 C100,28 110,46 102,66", "M66,28 C54,24 40,30 28,40", "M66,50 C54,48 38,54 24,64",
              "M50,96 C70,88 96,86 126,72", "M104,38 C118,34 134,40 148,52", "M146,26 C140,42 150,58 142,74"):
        _o_line(p, d, pink, 1.05)
    # the gyri between them: short folds
    for d in ("M36,22 C42,28 40,34 46,38", "M50,14 C54,20 52,24 56,28", "M22,50 C30,50 36,46 40,40",
              "M30,76 C38,70 46,72 54,64", "M78,20 C80,32 76,44 80,56", "M94,22 C98,34 94,46 98,58",
              "M114,20 C120,26 128,26 136,32", "M116,50 C122,56 132,56 138,62", "M118,76 C128,78 138,84 146,82",
              "M70,96 C80,94 90,96 100,92", "M42,60 C48,56 54,60 60,56", "M152,60 C156,66 156,74 152,80",
              "M124,12 C124,18 130,22 132,26", "M58,82 C62,78 68,80 72,76"):
        _o_line(p, d, pink, .72)


@glyph("kidney", "organs", "Kidney", 23, 30, "tissue", aliases=("renal", "nephron"))
def _kidney(p):
    """A kidney with its pelvis and ureter. Drawn large it is cut open: the cortex, the pyramids of the medulla
    with their papillae in the calyces, the pelvis draining into the ureter, and the renal artery and vein with
    their branches between the pyramids. pose "colors": {"cortex", "medulla", "pelvis", "ureter", "artery",
    "vein"}."""
    p.space(115, 150)
    red = p.part("cortex", p.nat("#B9594C"))
    gold = p.part("pelvis", _own(p, "#EAD6A6", .2))
    ure = p.part("ureter", gold)
    bean = ("M52,6 C22,6 6,36 6,76 C6,116 24,144 52,144 C72,144 84,130 80,112 C78,100 66,94 66,76 "
            "C66,58 78,50 80,38 C84,20 72,6 52,6 Z")
    if not _o_rich(p):
        _ribbon(p, [(74, 78), (88, 92), (90, 120), (96, 148)], lambda t: 11 - 3 * t, p.solid(ure))
        p.path(bean, p.solid(red))
        p.path("M66,58 C78,62 84,70 84,77 C84,84 78,90 66,94 C61,84 61,68 66,58 Z", p.solid(gold))
        p.shade("M18,54 C20,32 32,18 50,14 C36,26 28,44 28,70 C22,68 18,62 18,54 Z", "#FFFFFF", .3)
        return
    med = p.part("medulla", S.tone(red, -.07, chroma=1.05) if p.natural else S.tone(red, -.1))
    art = p.part("artery", _vessel_col(p, _ART))
    vein = p.part("vein", _vessel_col(p, _VEIN))
    cortex = p.nat("#D9897A") if p.natural else S.tone(red, .1)
    _o_tube(p, "M78,88 C90,96 90,120 96,148", 9, ure)                     # the ureter, behind
    _o_tube(p, "M72,62 C86,60 100,54 114,52", 7, vein)                    # renal vein and artery at the hilum
    _o_tube(p, "M72,70 C86,70 100,66 114,66", 5, art)
    p.path(bean, p.solid(red))                                            # the capsule
    inner = ("M52,12 C27,12 12,40 12,76 C12,112 28,138 52,138 C68,138 76,128 74,114 C72,104 60,96 60,76 "
             "C60,56 72,50 74,40 C77,24 68,12 52,12 Z")
    p.path(inner, p.fill_only(cortex))                                    # the cortex
    _o_lit(p, "M18,60 C20,36 32,20 50,16 C36,28 28,46 27,70 C22,68 18,64 18,60 Z", cortex)
    cx, cy = 70, 76
    apex = []
    for a in (112, 136, 158, 180, 202, 224, 248):                         # the pyramids, base out, apex in
        r = math.radians(a)
        ux, uy = math.cos(r), math.sin(r)
        nx, ny = -uy, ux
        bx, by = cx + 48 * ux * (1 - .12 * abs(uy)), cy + 58 * uy
        tx, ty = cx + 20 * ux, cy + 24 * uy
        hw = 10.5
        p.path(f"M{tx + nx * 2.2:.1f},{ty + ny * 2.2:.1f} L{bx + nx * hw:.1f},{by + ny * hw:.1f} "
               f"C{bx + ux * 5 + nx * 5:.1f},{by + uy * 5 + ny * 5:.1f} {bx + ux * 5 - nx * 5:.1f},"
               f"{by + uy * 5 - ny * 5:.1f} {bx - nx * hw:.1f},{by - ny * hw:.1f} L{tx - nx * 2.2:.1f},"
               f"{ty - ny * 2.2:.1f} C{tx - ux * 2:.1f},{ty - uy * 2:.1f} {tx - ux * 2:.1f},{ty - uy * 2:.1f} "
               f"{tx + nx * 2.2:.1f},{ty + ny * 2.2:.1f} Z", p.solid(med))
        for s_ in (-.5, 0, .5):                                           # the collecting ducts, converging
            _o_line(p, f"M{tx + ux * 4 + nx * s_ * 2:.1f},{ty + uy * 4 + ny * s_ * 2:.1f} "
                       f"L{bx - ux * 3 + nx * s_ * 13:.1f},{by - uy * 3 + ny * s_ * 13:.1f}", med, .45)
        apex.append((tx, ty, ux, uy))
    # the arcuate vessels along the bases of the pyramids, the interlobar ones between them
    for i, a in enumerate((124, 147, 169, 191, 213, 236)):
        r = math.radians(a)
        ux, uy = math.cos(r), math.sin(r)
        col = art if i % 2 == 0 else vein
        p.stroke(f"M{cx + 18 * ux:.1f},{cy + 22 * uy:.1f} L{cx + 50 * ux * (1 - .12 * abs(uy)):.1f},"
                 f"{cy + 60 * uy:.1f}", col if p.st.fill != "none" else p.st.ink, w=_thin(p, .9))
    # the calyces round each papilla, joined into the pelvis
    from .cellart import Silhouette
    sil = Silhouette(p, gold)
    sil.blob("M64,60 C74,58 86,66 86,76 C86,88 76,94 64,92 C58,84 58,68 64,60 Z")
    for tx, ty, ux, uy in apex:
        sil.branch([(72, 76), (72 + (tx - 72) * .35, 76 + (ty - 76) * .35), (tx - ux * 6, ty - uy * 6),
                    (tx - ux * 3, ty - uy * 3)], 6, 7, n=4)
        sil.disc(tx - ux * 1.5, ty - uy * 1.5, 4.6)
    sil.draw()
    for tx, ty, ux, uy in apex:                                           # the papilla sits in its calyx
        p.circ(tx + ux * .5, ty + uy * .5, 2.4, p.fill_only(med))


@glyph("intestine", "organs", "Intestine", 34, 30, "tissue", aliases=("gut", "colon", "bowel", "small intestine"))
def _gut(p):
    p.space(170, 150)
    pink = p.nat("#E9A79B")
    edge = S.darker(pink, .3) if p.st.fill != "none" else p.st.ink
    ow = max(p.st.stroke, .4) * 2

    def tube(d, w, c):
        p.stroke(d, edge, w=p.sx(w) + ow)
        p.stroke(d, c, w=p.sx(w))

    tube("M54,54 L112,54 C126,54 126,74 112,74 L58,74 C44,74 44,94 58,94 L112,94 C126,94 126,114 112,114 L70,114",
         13, S.lighter(pink, .3) if p.st.fill != "none" else p.st.bg)
    colon = "M30,138 L30,48 C30,28 42,20 60,20 L112,20 C130,20 142,30 142,48 L142,118 C142,134 130,140 116,140 L96,140"
    tube(colon, 22, pink if p.st.fill != "none" else p.st.bg)
    for d in ("M19,116 L41,116", "M19,92 L41,92", "M19,68 L41,68", "M62,9 L62,31", "M86,9 L86,31", "M110,9 L110,31",
              "M131,60 L153,60", "M131,84 L153,84", "M131,108 L153,108"):
        p.stroke(d, edge, w=_thin(p, .6))


@glyph("tumour", "organs", "Tumour", 32, 28, "cell_2", aliases=("tumor", "neoplasm", "xenograft", "mass"))
def _tumour(p):
    """A tumour: a cluster of cells. Drawn large it is a lobed mass cut across: a pale necrotic core, a rim of
    dividing cells and blood vessels growing in from outside. pose "colors": {"rim", "core", "nucleus",
    "vessels"}."""
    p.space(160, 140)
    rim = p.part("rim", p.color)
    core = p.part("core", S.tone(rim, -.06))
    nuc = p.part("nucleus", S.darker(rim, .3))
    if not _o_rich(p):
        cells = ((48, 42, 26), (92, 34, 28), (124, 66, 26), (104, 104, 28), (58, 100, 28), (30, 72, 24), (78, 70, 30))
        for i, (x, y, r) in enumerate(cells):
            c = core if i == 6 else S.tone(rim, (.05, 0, -.04)[i % 3])
            p.circ(x, y, r, p.solid(c))
            p.circ(x + (3, -2, 1)[i % 3], y + (2, 3, -2)[i % 3], r * .42, p.solid(nuc))
        return
    ves = p.part("vessels", _vessel_col(p, _ART))
    # vessels reaching in from the edge, branching in the rim
    for d in ("M2,30 C20,34 30,44 40,52 M28,42 C30,32 36,26 44,22", "M158,96 C142,94 130,88 118,82 "
              "M134,90 C136,100 132,108 126,114", "M86,138 C86,124 82,114 76,106 M84,120 C94,118 100,112 104,106"):
        _o_tube(p, d, 4.2, ves)
    p.path(_blob_path(80, 70, 48, k=3, n=9, amp=.6, ry=44), p.solid(rim))
    # the rim: cells packed in two rings, the outer one making the lobed edge, some of them dividing
    for ring, (rr, n, cr, dl) in enumerate(((47, 24, 8.6, 0), (33, 17, 7.4, .04))):
        for i in range(n):
            a = i / n * 2 * math.pi + .1 + ring * .2
            q = rr + 2.5 * math.sin(3 * a + 1)
            x, y = 80 + q * math.cos(a), 70 + q * .9 * math.sin(a)
            p.circ(x, y, cr, p.solid(S.tone(rim, dl + (.025, -.02, 0)[i % 3])))
            if i % 6 == 3:                                       # a mitosis: two sets of chromosomes
                p.ell(x - cr * .3, y, cr * .18, cr * .45, p.fill_only(nuc))
                p.ell(x + cr * .3, y, cr * .18, cr * .45, p.fill_only(nuc))
            else:
                p.circ(x + .8, y + .6, cr * .42, p.fill_only(nuc))
    # the necrotic core: pale, with fragments of dead cells
    p.path(_blob_path(80, 70, 21, k=5, n=7, amp=1.2, ry=18), p.solid(core))
    for x, y, r in ((76, 66, 2.2), (86, 73, 1.6), (79, 77, 1.9), (90, 64, 1.4), (70, 72, 1.3)):
        p.circ(x, y, r, p.fill_only(S.tone(nuc, .12)))
    for t in range(3):                                           # the vessels' tips in the mass
        x, y = ((46, 54), (114, 80), (74, 102))[t]
        p.circ(x, y, 2.6, p.solid(ves))


@glyph("blood_vessel", "organs", "Blood vessel", 56, 18, "tissue", aliases=("vessel", "artery", "capillary", "vein"))
def _vessel(p):
    """A blood vessel cut along its length, red cells in the lumen. Drawn large: the wall in its layers (the
    outer coat, the smooth muscle, the endothelium with its nuclei) and red cells seen face-on and edge-on among
    a white cell and platelets. pose "colors": {"wall", "lumen", "blood cells"}."""
    p.space(280, 90)
    wall = p.part("wall", p.nat("#E58E84"))
    red = p.part("blood cells", _vessel_col(p, _ART))
    lumen = p.part("lumen", S.tone(red, .3, chroma=.35) if p.st.fill != "none" else p.st.bg)
    if not _o_rich(p):
        p.path("M0,10 L280,10 L280,80 L0,80 Z", p.solid(wall, kind="linear"))
        p.path("M0,24 L280,24 L280,66 L0,66 Z", p.solid(lumen, kind="linear"))
        for x, y, t in ((40, 46, 0), (104, 40, 1), (150, 52, 0), (212, 44, 1), (250, 54, 0)):
            p.ell(x, y, 15, 9 if t else 11, p.solid(red))
            p.ell(x, y, 6, 3.5 if t else 4.5, p.fill_only(S.tone(red, -.06)))
        return
    outer = S.tone(wall, .08, chroma=.8)
    p.path("M0,4 L280,4 L280,86 L0,86 Z", p.solid(outer, kind="linear"))          # the outer coat
    p.path("M0,13 L280,13 L280,77 L0,77 Z", p.fill_only(wall))                     # the smooth muscle
    for y0 in (13, 71):
        for x in range(4, 280, 12):                                                 # its cells, wound round
            p.ell(x + (6 if y0 > 40 else 0), y0 + 3, 5.2, 1.5, p.fill_only(S.tone(wall, -.06)))
    endo = S.tone(wall, .12, chroma=.6)
    p.path("M0,19 L280,19 L280,71 L0,71 Z", p.fill_only(endo))                     # the endothelium
    p.path("M0,22 L280,22 L280,68 L0,68 Z", p.solid(lumen, kind="linear"))
    for x in range(14, 280, 34):
        p.ell(x, 20.6, 7, 1.3, p.fill_only(S.tone(wall, -.12)))
        p.ell(x + 17, 69.4, 7, 1.3, p.fill_only(S.tone(wall, -.12)))
    dish = S.tone(red, .06, chroma=.85)
    for x, y, kind in ((30, 44, "face"), (62, 36, "edge"), (96, 52, "face"), (128, 40, "face"), (168, 50, "edge"),
                       (200, 38, "face"), (236, 50, "face"), (264, 38, "edge"), (150, 58, "edge")):
        if kind == "face":
            p.ell(x, y, 12, 10, p.solid(red))
            p.ell(x, y, 5.5, 4.5, p.fill_only(dish))
        else:                                                   # edge-on: a dumbbell
            p.path(f"M{x - 1},{y - 11} C{x + 5},{y - 11} {x + 5},{y - 4} {x + 2},{y} C{x + 5},{y + 4} {x + 5},{y + 11} "
                   f"{x - 1},{y + 11} C{x - 6},{y + 11} {x - 6},{y + 4} {x - 3},{y} C{x - 6},{y - 4} {x - 6},{y - 11} "
                   f"{x - 1},{y - 11} Z", p.solid(red))
    wbc = p.nat("#E9E3EE") if p.natural else S.lighter(p.color, .6)
    p.circ(112, 56, 9.5, p.solid(wbc))
    p.path("M106,56 C106,50 112,50 113,54 C114,50 120,52 118,58 C116,62 108,62 106,56 Z",
           p.fill_only(p.nat("#9C86B8") if p.natural else S.darker(p.color, .3)))
    for x, y in ((82, 60), (184, 34), (218, 58), (48, 30)):     # platelets
        p.ell(x, y, 3.2, 1.8, p.solid(p.nat("#E8C9A8") if p.natural else S.lighter(p.color, .4)))


@glyph("stomach", "organs", "Stomach", 30, 28, "tissue", aliases=("gastric",))
def _stomach(p):
    """A stomach from the front, the oesophagus entering above and the duodenum leaving at the pylorus. Drawn
    large its front wall is cut away: the folds (rugae) of the lining, the ring of the pyloric sphincter and the
    vessels along the greater curvature. pose "colors": {"wall", "lining", "esophagus", "duodenum"}."""
    p.space(150, 140)
    pink = p.part("wall", p.nat("#E8A69A"))
    eso = p.part("esophagus", S.tone(pink, .04, chroma=.9))
    duo = p.part("duodenum", S.tone(pink, .04, chroma=.9))
    outline = ("M80,2 L96,2 L96,26 C122,30 140,56 136,88 C132,118 104,136 74,132 C58,130 48,122 42,112 L18,118 "
               "L12,100 L36,92 C46,82 62,76 70,62 C78,50 80,36 80,26 Z")
    if not _o_rich(p):
        p.path(outline, p.solid(pink))
        p.shade("M100,36 C118,44 128,62 126,84 C120,64 110,50 98,44 Z", "#FFFFFF", .3)
        for d in ("M92,52 C102,68 102,92 88,110", "M78,70 C86,82 82,100 70,114", "M60,90 C64,98 60,108 54,114"):
            _o_line(p, d, pink, .6)
        return
    lining = p.part("lining", S.tone(pink, -.05, chroma=1.1) if p.natural else S.tone(pink, -.1))
    art = _vessel_col(p, _ART)
    _o_tube(p, "M80,0 L88,0 L88,30", 15, eso, cap="butt")                         # the oesophagus
    _o_tube(p, "M40,104 L10,110 L4,128", 15, duo, cap="butt")                     # the duodenum
    _o_tube(p, "M114,28 C134,38 145,60 143,90 C140,122 108,140 72,137", 2.2, art)  # along the greater curvature
    body = ("M96,26 C122,30 140,56 136,88 C132,118 104,136 74,132 C58,130 48,122 42,112 L36,94 "
            "C46,82 62,76 70,62 C78,50 80,36 80,26 Z")
    p.path(body, p.solid(pink))
    _o_lit(p, "M98,32 C120,38 134,60 131,88 C124,62 112,46 96,40 Z", pink)
    # the cut-away front wall: the lining with its folds running toward the pylorus
    inner = ("M95,34 C116,40 128,60 126,86 C123,110 102,124 78,122 C64,121 54,114 49,105 L45,96 "
             "C54,88 68,82 76,68 C84,56 86,44 86,34 Z")
    p.path(inner, p.solid(lining))
    for d in ("M90,40 C100,56 104,78 96,100 C90,112 78,118 64,114", "M98,42 C112,58 116,82 106,104 "
              "C98,116 84,120 70,118", "M86,48 C92,64 92,82 84,96 C76,106 64,108 54,104",
              "M108,52 C120,70 120,92 110,110", "M82,60 C84,72 80,86 70,94 C64,98 56,100 50,98"):
        _o_line(p, d, lining, .75)
    _o_lit(p, "M92,38 C96,46 97,52 96,58 C93,50 90,44 86,40 Z", lining, .08)
    p.path("M38,92 C44,94 48,104 44,112 L40,113 C43,106 40,98 34,95 Z", p.solid(S.tone(pink, -.08)))  # pylorus
    # the gastroepiploic vessels along the greater curvature, with their branches
    for d in ("M144,70 L135,71", "M142,98 L134,96", "M128,124 L120,119", "M102,138 L100,130"):
        _o_line(p, d, art, .7)


@glyph("pancreas", "organs", "Pancreas", 42, 17, "tissue", aliases=("islet", "pancreatic"))
def _pancreas(p):
    """A pancreas: head, body and tail. Drawn large: its lobules, the main duct running the length of it into the
    duodenum that curves round the head, and the splenic artery and vein along its upper edge. pose "colors":
    {"body", "duct", "duodenum"}."""
    p.space(200, 80)
    tan = p.part("body", p.nat("#F0CE94"))
    outline = ("M12,44 C8,28 20,12 38,12 C48,4 60,10 66,18 C76,12 88,16 94,24 C104,18 116,22 122,30 C132,26 144,30 "
               "150,36 C162,32 176,36 188,44 C194,48 192,54 186,54 C176,58 164,56 156,60 C146,64 134,62 126,66 "
               "C116,70 104,68 96,72 C84,76 72,74 62,76 C48,80 30,76 20,66 C14,60 12,52 12,44 Z")
    if not _o_rich(p):
        p.path(outline, p.solid(tan))
        p.stroke("M26,48 C60,50 120,48 180,47 M60,49 L54,34 M96,49 L92,36 M130,48 L128,40 M78,49 L80,62",
                 _o_edge(p, tan), w=_thin(p, .6))
        return
    duct = p.part("duct", p.nat("#8DB37A") if p.natural else S.darker(p.color, .25))
    duo = p.part("duodenum", p.nat("#E6A497") if p.natural else S.tone(p.color, -.08))
    _o_tube(p, "M14,2 C2,14 0,40 4,60 C8,74 20,80 32,78", 13, duo)                    # the duodenum round the head
    _o_tube(p, "M40,8 C80,4 140,10 196,26", 3.4, _vessel_col(p, _VEIN))              # splenic vein and artery
    _o_tube(p, "M40,4 C70,0 100,8 120,4 C150,0 170,14 196,20", 2.6, _vessel_col(p, _ART))
    p.path(outline, p.solid(tan))
    _o_lit(p, "M18,40 C16,28 26,18 38,18 C48,12 58,16 64,24 C76,18 88,22 92,30 C70,26 46,28 24,44 Z", tan)
    # lobules: small rounded bays along the edge and in the body
    for x, y, r in ((30, 30, 7), (46, 24, 7), (62, 30, 6), (80, 28, 7), (98, 32, 6), (114, 34, 6), (132, 38, 6),
                    (150, 42, 5), (168, 44, 5), (26, 58, 7), (44, 64, 7), (64, 62, 6), (84, 60, 6), (104, 58, 6),
                    (124, 54, 6), (144, 52, 5), (162, 50, 4.5)):
        _o_line(p, f"M{x - r},{y} C{x - r},{y - r * .9} {x + r},{y - r * .9} {x + r},{y}", tan, .45)
    # the main duct with its side branches, opening into the duodenum
    d = "M184,48 C150,46 110,48 76,47 C50,47 30,48 14,52"
    p.stroke(d, _o_edge(p, duct), w=max(.8, p.sx(4.4)))
    p.stroke(d, duct if p.st.fill != "none" else p.st.bg, w=max(.5, p.sx(4.4) - 2 * max(p.st.stroke, .3)))
    for x, s_ in ((44, -1), (62, 1), (84, -1), (104, 1), (124, -1), (144, 1), (162, -1)):
        _o_line(p, f"M{x},47 L{x + 5},{47 + s_ * 9}", duct, .55)
    p.circ(10, 52, 3.2, p.solid(S.tone(duo, -.1)))                                  # the papilla


@glyph("spleen", "organs", "Spleen", 22, 28, "tissue", aliases=("splenic", "splenocytes"))
def _spleen(p):
    """A spleen from its inner side. Drawn large: the notches of its upper border, the splenic artery and vein
    branching into the hilum, and the white pulp glimpsed through the capsule. pose "colors": {"body",
    "white pulp", "artery", "vein"}."""
    p.space(110, 140)
    c = p.part("body", p.nat("#9A5068"))
    shape = ("M60,6 C88,10 104,40 100,76 C96,110 76,134 52,134 C36,134 30,122 34,108 C38,94 30,84 22,72 "
             "C10,54 26,2 60,6 Z")
    if not _o_rich(p):
        p.path(shape, p.solid(c))
        p.shade("M58,16 C76,20 88,42 88,66 C80,46 68,32 50,26 Z", "#FFFFFF", .28)
        _o_line(p, "M36,66 C44,76 46,90 42,104", c, .7)
        return
    art = p.part("artery", _vessel_col(p, _ART))
    vein = p.part("vein", _vessel_col(p, _VEIN))
    wp = p.part("white pulp", S.tone(c, .14, chroma=.6))
    p.path(shape, p.solid(c))
    _o_lit(p, "M60,12 C82,16 96,40 94,72 C88,46 76,28 54,22 C50,18 52,14 60,12 Z", c)
    _o_lit(p, "M34,108 C38,120 46,128 56,128 C72,128 88,112 94,92 C90,120 72,134 52,134 C38,134 32,122 34,108 Z",
           c, -.05)
    for x, y in ((28, 40), (24, 56), (30, 70)):                          # the notches of the upper border
        _o_line(p, f"M{x - 4},{y - 4} C{x},{y - 2} {x + 3},{y + 1} {x + 5},{y + 4}", c, .7)
    for x, y, r in ((66, 30, 3), (78, 48, 3.4), (84, 70, 3), (76, 92, 3.4), (62, 112, 3), (58, 56, 2.6),
                    (70, 74, 2.4), (52, 92, 2.6)):                        # white pulp, faint through the capsule
        p.circ(x, y, r, p.fill_only(S.mix(wp, c, .35)))
    # the hilum: artery and vein come in from the inner side and branch into the pulp
    for col, w, pts in ((vein, 4.6, ((0, 86), (24, 86), (36, 82), (48, 76))), (art, 3.4, ((0, 96), (24, 96),
                                                                                          (38, 92), (50, 88)))):
        _o_tube(p, "M{},{} C{},{} {},{} {},{}".format(*[v for q in pts for v in q]), w, col)
    for col, d in ((vein, "M48,76 C54,66 56,56 56,46 M48,76 C58,74 64,66 70,58"),
                   (art, "M50,88 C60,92 66,100 68,110 M50,88 C60,86 68,82 74,78")):
        p.stroke(d, _o_edge(p, col), w=max(.7, p.sx(2.2)))
        p.stroke(d, col if p.st.fill != "none" else p.st.bg, w=max(.4, p.sx(2.2) - 2 * max(p.st.stroke, .3) * .6))


@glyph("lymph_node", "organs", "Lymph node", 26, 26, "tissue", aliases=("node", "draining lymph node", "dln"))
def _lymph_node(p):
    """A lymph node with its follicles, the lymph vessels coming in and the one leaving at the hilum. Drawn large
    it is cut across: the capsule, the sinus under it, follicles with germinal centres in the cortex, the
    paracortex, the medullary cords, and the artery, vein and efferent vessel at the hilum. pose "colors":
    {"capsule", "follicles", "vessels", "medulla"}."""
    p.space(130, 130)
    c = p.part("capsule", p.nat("#DCCBEA"))
    dark = p.part("follicles", p.nat("#9F84C4") if p.natural else S.darker(p.color, .25))
    ves = p.part("vessels", S.tone(c, -.06))
    shape = ("M68,10 C100,10 120,36 120,68 C120,102 98,124 68,124 C48,124 42,112 46,98 C50,86 50,76 46,64 "
             "C38,44 38,10 68,10 Z")
    if not _o_rich(p):
        _ribbon(p, [(46, 74), (30, 80), (18, 78), (4, 86)], lambda t: 9 - 2 * t, p.solid(ves))
        for d in ("M70,12 L64,0", "M100,26 L112,14", "M118,60 L130,54"):
            p.stroke(d, _o_edge(p, c), w=max(.6, p.st.line * 1.3))
        p.path(shape, p.solid(c))
        for x, y in ((72, 30), (98, 48), (102, 80), (82, 104), (58, 106)):
            p.circ(x, y, 11, p.solid(dark))
            p.circ(x, y, 5, p.fill_only(S.lighter(dark, .45)))
        _o_line(p, "M52,70 C64,66 74,70 84,66 M54,82 C64,80 72,84 80,80", c, .6)
        return
    med = p.part("medulla", S.tone(c, -.1, chroma=1.2) if p.natural else S.tone(p.color, -.12))
    # afferent lymph vessels with their valves, into the convex side
    for d, (vx, vy, a) in (("M70,11 C68,6 66,3 64,0", (66.5, 4.5, 110)), ("M100,22 C104,18 108,14 113,10",
                           (106.5, 16, 40)), ("M119,56 C122,54 126,52 130,51", (124.5, 53, 15)),
                           ("M112,100 C116,104 120,108 126,111", (119, 106, -40))):
        _o_tube(p, d, 3.4, ves)
        r = math.radians(a)
        _o_line(p, f"M{vx - 1.6 * math.cos(r + 1.2):.1f},{vy - 1.6 * math.sin(r + 1.2):.1f} L{vx:.1f},{vy:.1f} "
                   f"L{vx - 1.6 * math.cos(r - 1.2):.1f},{vy - 1.6 * math.sin(r - 1.2):.1f}", ves, .45)
    # the hilum: efferent lymph vessel, vein and artery
    _o_tube(p, "M52,84 C36,86 24,92 2,94", 6.5, ves)
    _o_tube(p, "M54,72 C38,70 22,64 2,62", 4.6, _vessel_col(p, _VEIN))
    _o_tube(p, "M54,78 C38,78 22,76 2,76", 3.4, _vessel_col(p, _ART))
    p.path(shape, p.solid(c))                                                        # the capsule
    sinus = S.tone(c, .07, chroma=.6) if p.st.fill != "none" else p.st.bg
    p.path(_o_scaled(shape, 84, 67, .93, .93), p.fill_only(sinus))                   # the subcapsular sinus
    cortex = S.tone(c, -.02)
    p.path(_o_scaled(shape, 86, 67, .87, .88), p.fill_only(cortex))
    para = S.tone(c, -.05, chroma=1.1)
    p.path(_blob_path(82, 68, 29, k=2, n=8, amp=.6, ry=33), p.fill_only(para))       # the paracortex
    msin = S.tone(c, .04, chroma=.7) if p.st.fill != "none" else p.st.bg
    p.path("M50,58 C60,50 74,54 80,62 C86,72 84,86 74,94 C66,100 56,96 50,90 C54,80 54,68 50,58 Z",
           p.fill_only(msin))                                                        # the medulla: sinuses
    for d in ("M52,72 C62,70 68,64 76,58", "M52,76 C64,76 72,74 82,72", "M52,82 C62,84 70,88 76,94",
              "M56,66 C62,62 64,56 64,50", "M56,88 C60,94 64,98 68,102"):                # and medullary cords
        _o_tube(p, d, 3.6, med)
    for i in range(9):                                                               # follicles in the cortex
        a = math.radians(-118 + i * 29)
        x, y = 84 + 30 * math.cos(a), 67 + 44 * math.sin(a)
        r = 8.2 if i % 2 else 9
        p.circ(x, y, r, p.solid(dark))
        p.circ(x + r * .1, y + r * .1, r * .52, p.fill_only(S.tone(dark, .16, chroma=.7)))


_BONE = ("M56,30 L164,30 C166,14 184,6 196,14 C208,22 208,36 200,40 C208,44 208,58 196,66 C184,74 166,66 164,50 "
         "L56,50 C54,66 36,74 24,66 C12,58 12,44 20,40 C12,36 12,22 24,14 C36,6 54,14 56,30 Z")


def _bone_path(p, ivory):
    p.path(_BONE, p.solid(ivory))


@glyph("bone", "organs", "Bone", 44, 16, "tissue", aliases=("femur", "skeleton", "tibia"))
def _bone(p):
    """A long bone. Drawn large it is cut along its length: the hard cortical bone, the marrow in the shaft,
    spongy bone in the ends, the growth lines, caps of cartilage and a nutrient artery. pose "colors":
    {"cortical", "marrow", "spongy", "cartilage"}."""
    p.space(220, 80)
    ivory = p.part("cortical", p.nat("#EFE4CC"))
    if not _o_rich(p):
        _bone_path(p, ivory)
        p.shade("M60,34 L160,34 L160,38 L60,38 Z", "#FFFFFF", .55)
        return
    marrow = p.part("marrow", _vessel_col(p, "#D98273"))
    spongy = p.part("spongy", S.tone(ivory, -.05, chroma=1.3) if p.natural else S.tone(ivory, -.06))
    cart = p.part("cartilage", p.nat("#DCE8EE") if p.natural else S.lighter(p.color, .6))
    p.path(_BONE, p.solid(ivory))
    for m in (1, -1):                                                              # each end, mirrored
        def x(u, m_=m):
            return u if m_ == 1 else 220 - u
        sp = (f"M{x(22)},40 C{x(20)},30 {x(24)},20 {x(32)},17 C{x(42)},14 {x(50)},22 {x(54)},34 L{x(62)},35 "
              f"L{x(62)},45 L{x(54)},46 C{x(50)},58 {x(42)},66 {x(32)},63 C{x(24)},60 {x(20)},50 {x(22)},40 Z")
        p.path(sp, p.fill_only(spongy))
        for i, (u, v) in enumerate(((28, 26), (36, 22), (44, 26), (26, 34), (34, 31), (42, 33), (50, 35),
                                    (28, 42), (36, 40), (44, 42), (26, 50), (34, 49), (42, 51), (50, 45),
                                    (30, 57), (38, 57), (46, 54))):                # the pores of spongy bone
            p.ell(x(u + (i % 2) * .8), v, 2.6, 2.0 - (i % 3) * .3, p.fill_only(S.mix(marrow, spongy, .35)))
        _o_line(p, f"M{x(50)},20 C{x(46)},32 {x(46)},48 {x(50)},60", ivory, .6)      # the growth line
        _o_clip(p, _BONE)                                                          # articular cartilage
        p.path(f"M{x(38)},0 C{x(27)},7 {x(19)},18 {x(21)},28 C{x(22)},34 {x(25)},38 {x(25)},40 C{x(25)},42 "
               f"{x(22)},46 {x(21)},52 C{x(19)},62 {x(27)},73 {x(38)},80 L{x(0)},80 L{x(0)},0 Z", p.fill_only(cart))
        p.out.append("</g>")
    p.path("M58,35 L162,35 L162,45 L58,45 Z", p.fill_only(marrow))                 # the marrow cavity
    for u, v in ((70, 38), (84, 42), (98, 38), (112, 41), (126, 38), (140, 42), (152, 39)):
        p.circ(u, v, 1.4, p.fill_only(S.tone(marrow, -.08)))
    _o_lit(p, "M60,31.5 L160,31.5 L160,33.5 L60,33.5 Z", ivory, .05)
    if p.st.outline != "none" and p.st.stroke > 0:                                 # the outline over the caps
        p.stroke(_BONE, _o_edge(p, ivory), w=p.st.stroke)


@glyph("bone_marrow", "organs", "Bone marrow", 48, 18, "tissue", aliases=("marrow", "bm", "haematopoietic niche"))
def _bone_marrow(p):
    p.space(220, 80)
    ivory = p.part("cortical", p.nat("#EFE4CC"))
    red = p.part("marrow", _vessel_col(p, "#C9584F"))
    _bone_path(p, ivory)
    p.path("M48,33 L172,33 C182,33 182,47 172,47 L48,47 C38,47 38,33 48,33 Z", p.solid(S.lighter(red, .25)))
    for x, y in ((58, 40), (76, 37), (92, 43), (110, 38), (128, 42), (146, 37), (162, 42)):
        p.dot(x, y, 2.6, S.darker(red, .15))


@glyph("skin", "organs", "Skin", 40, 28, "tissue", aliases=("epidermis", "dermis", "wound"))
def _skin(p):
    """Skin in section: epidermis, dermis with its vessels, fat below, a hair. Drawn large: the horny layer and
    the basal cells, a hair follicle with its bulb, sebaceous gland and the small muscle that raises it, a coiled
    sweat gland with its duct, and capillary loops in the dermal papillae. pose "colors": {"epidermis", "dermis",
    "fat", "hair", "artery", "vein"}."""
    p.space(200, 140)
    fat = p.part("fat", p.nat("#F4DFA0") if p.natural else S.lighter(p.color, .5))
    dermis = p.part("dermis", p.nat("#F3C6B6"))
    epi = p.part("epidermis", p.nat("#E0A486") if p.natural else S.darker(p.color, .12))
    hair = p.part("hair", p.nat("#8A6A4C") if p.natural else S.darker(p.color, .4))
    art = p.part("artery", _vessel_col(p, _ART))
    vein = p.part("vein", _vessel_col(p, _VEIN))
    rich = _o_rich(p)
    p.path("M0,96 L200,96 L200,140 L0,140 Z", p.solid(fat, kind="linear"))
    cells = ((22, 118, 15), (56, 120, 16), (92, 118, 15), (128, 120, 16), (164, 118, 15), (190, 122, 12))
    if rich:
        cells = tuple((x + dx, y + dy, r * .72) for x, y, r in cells for dx, dy in ((-6, -6), (6, 7)))
    for x, y, r in cells:
        p.ell(x, y, r, r * .9, p.fill_only(S.lighter(fat, .45)))
    p.path("M0,36 L200,36 L200,96 L0,96 Z", p.solid(dermis, kind="linear"))
    if rich:                                           # the sweat gland, coiled in the deep dermis, and its duct
        sweat = S.tone(dermis, -.1, chroma=1.2) if p.st.fill != "none" else p.st.ink
        _o_tube(p, "M46,96 C36,92 36,84 46,84 C56,84 56,94 48,94 C40,94 42,86 50,88 C58,90 56,98 50,98", 3.2, sweat)
        _o_line(p, "M52,86 C56,74 48,66 54,56 C58,48 52,42 56,30", sweat, .9)
    p.stroke("M10,84 C40,74 70,90 100,80 C130,70 160,88 192,78", art, w=max(.5, p.st.line))
    p.stroke("M10,90 C40,80 70,96 100,86 C130,76 160,94 192,84", vein, w=max(.5, p.st.line))
    if rich:                                           # capillary loops up into the papillae
        for x in (24, 68, 112, 156):
            y = 80 - 6 * math.sin(x / 30)
            p.stroke(f"M{x - 3},{y:.0f} C{x - 4},50 {x + 4},50 {x + 3},{y + 4:.0f}", art, w=_thin(p, .6))
        p.path("M138,100 C136,92 138,84 142,76 L150,76 C154,84 156,92 154,100 C152,106 140,106 138,100 Z",
               p.solid(S.tone(dermis, .05, chroma=.8)))          # the follicle round the hair root
        p.ell(146, 100, 7, 6, p.solid(S.tone(hair, .2, chroma=.7)))     # the bulb
        p.ell(146, 102, 3, 2.6, p.fill_only(dermis))                    # its papilla
        p.path("M154,60 C164,54 172,58 170,66 C168,74 158,74 154,70 Z",
               p.solid(p.nat("#EFD68A") if p.natural else S.lighter(p.color, .45)))   # sebaceous gland
        _o_tube(p, "M150,80 C162,70 172,56 178,42", 2.4, S.tone(art, .1, chroma=.6))  # the arrector muscle
    _ribbon(p, [(146, 98), (144, 70), (140, 40), (130, 0)], lambda t: (6 if rich else 9) - (3 if rich else 5) * t,
            p.solid(hair))
    p.path("M0,18 L200,18 L200,40 C184,48 172,36 156,42 C140,48 128,36 112,42 C96,48 84,36 68,42 C52,48 40,36 24,42 "
           "C14,46 6,42 0,40 Z", p.solid(epi, kind="linear"))
    if not rich:
        p.shade("M0,18 L200,18 L200,23 L0,23 Z", S.darker(epi, .25), .6)
        return
    _o_lit(p, "M0,18 L200,18 L200,22.5 L0,22.5 Z", epi, .1)                  # the horny layer
    for x in range(8, 200, 16):
        _o_line(p, f"M{x},20.5 L{x + 9},20.5", epi, .45)
    for i in range(50):                                                      # the basal cells along the border
        x = 2 + i * 4
        k = (x % 44) / 44
        y = 40 + 4.5 * math.cos(k * 2 * math.pi) - 1.8
        p.circ(x, y, 1.5, p.fill_only(S.tone(epi, -.12)))


@glyph("eye", "organs", "Eye", 30, 24, "tissue", aliases=("eyeball", "retina", "ocular"))
def _eye_organ(p):
    """An eye in section, looking left: cornea, iris, lens, the retina lining the back, the optic nerve. Drawn
    large: the choroid under the retina, the ciliary body holding the lens, the fovea and optic disc, and the
    retinal vessels. pose "colors": {"sclera", "cornea", "iris", "lens", "retina", "nerve"}."""
    p.space(150, 120)
    sclera = p.part("sclera", p.nat("#F6F1EA") if p.natural else S.lighter(p.color, .7))
    retina = p.part("retina", p.nat("#E08A6A"))
    cornea = p.part("cornea", p.nat("#D9ECF5") if p.natural else p.st.bg)
    lens = p.part("lens", p.nat("#BFD9E8") if p.natural else S.lighter(p.color, .4))
    iris = p.part("iris", p.nat("#6E8FB0") if p.natural else S.darker(p.color, .2))
    nerve = p.part("nerve", p.nat("#E8CFA0"))
    vit = p.nat("#E4F0F6") if p.natural else p.st.bg
    rich = _o_rich(p)
    _ribbon(p, [(124, 62), (136, 64), (144, 70), (150, 74)], lambda t: 16 - 4 * t, p.solid(nerve))
    p.circ(78, 60, 54, p.solid(sclera))
    if rich:
        _o_lit(p, "M40,22 C56,8 84,4 104,12 C80,10 58,16 44,28 Z", sclera, -.03)
        arc = [(78 + 47.5 * math.cos(math.radians(a)), 60 + 47.5 * math.sin(math.radians(a))) for a in range(-118, 119, 8)]
        p.stroke("M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in arc),
                 p.nat("#9C5A52") if p.natural else S.darker(p.color, .3), w=max(1.0, p.sx(4)))   # the choroid
    p.circ(78, 60, 46, p.solid(vit))
    arc = [(78 + 43 * math.cos(math.radians(-112 + i * 224 / 24)), 60 + 43 * math.sin(math.radians(-112 + i * 224 / 24)))
           for i in range(25)]
    p.stroke("M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in arc), retina, w=max(1.0, p.sx(4.5 if rich else 6)))
    p.path("M40,26 C12,38 12,82 40,94 C30,74 30,46 40,26 Z", p.solid(cornea))
    if rich:
        cil = S.tone(iris, -.08)
        for s_ in (1, -1):                                  # the ciliary body and the zonule fibres to the lens
            def y(v, s_=s_):
                return 60 + s_ * v
            p.path(f"M44,{y(31)} C48,{y(27)} 54,{y(25)} 60,{y(27)} C56,{y(30)} 52,{y(32)} 48,{y(34)} Z",
                   p.solid(cil))
            _o_line(p, f"M50,{y(31)} L51,{y(21)} M54,{y(29)} L53,{y(20)} M57,{y(28)} L55,{y(19)}", lens, .4)
    p.ell(50, 60, 9, 20, p.solid(lens))
    if rich:
        _o_lit(p, "M45,48 C46,44 48,42 50,42 C48,46 47,52 47,58 Z", lens, .08)
    p.path("M38,30 L48,42 L42,46 L34,36 Z", p.solid(iris))
    p.path("M38,90 L48,78 L42,74 L34,84 Z", p.solid(iris))
    if not rich:
        return
    art = _vessel_col(p, _ART)
    p.ell(121, 64, 2.2, 5, p.solid(S.tone(nerve, .06)))                      # the optic disc
    p.circ(121.5, 53, 1.6, p.fill_only(S.tone(retina, -.12)))                # the fovea
    for d in ("M120,60 C116,44 106,28 92,21", "M120,68 C116,82 106,94 92,100", "M119,61 C112,50 104,40 96,34",
              "M119,67 C112,78 104,86 96,92"):                                # retinal vessels from the disc
        p.stroke(d, art, w=_thin(p, .55))
    _o_line(p, "M124,65 L148,72", nerve, .5)                                 # the central artery in the nerve


@glyph("muscle", "organs", "Muscle", 44, 16, "tissue", aliases=("skeletal muscle", "myofibre", "myofiber"))
def _muscle(p):
    """A skeletal muscle between its tendons. Drawn large it is cut across at one end: the fascicles packed in
    the cut face, one fascicle drawn out and from it a single striated fibre. pose "colors": {"fibres",
    "fascia", "tendon"}."""
    p.space(220, 80)
    red = p.part("fibres", p.nat("#C95D54"))
    tendon = p.part("tendon", p.nat("#F1E6D6") if p.natural else S.lighter(p.color, .6))
    fascia = p.part("fascia", S.tone(red, .12, chroma=.55))
    if not _o_rich(p):
        p.path("M2,40 C10,34 22,32 34,30 L34,50 C22,48 10,46 2,40 Z", p.solid(tendon))
        p.path("M218,40 C210,34 198,32 186,30 L186,50 C198,48 210,46 218,40 Z", p.solid(tendon))
        p.path("M30,40 C60,8 160,8 190,40 C160,72 60,72 30,40 Z", p.solid(red))
        p.shade("M52,30 C80,16 140,16 168,30 C140,22 80,22 52,30 Z", "#FFFFFF", .32)
        for d in ("M36,40 L184,40", "M42,36 C80,22 140,22 178,36", "M42,44 C80,58 140,58 178,44"):
            _o_line(p, d, red, .55)
        return
    p.path("M2,40 C10,34 22,32 34,30 L34,50 C22,48 10,46 2,40 Z", p.solid(tendon))
    for y in (36, 40, 44):
        _o_line(p, f"M6,40 C14,{y - 1} 24,{y} 34,{y}", tendon, .4)
    # the belly in its fascia, cut across at x = 140
    p.path("M30,40 C50,14 100,10 140,12 L140,68 C100,70 50,66 30,40 Z", p.solid(fascia))
    p.path("M36,40 C54,18 100,15 140,16 L140,64 C100,65 54,62 36,40 Z", p.fill_only(red))
    for i, y in enumerate((24, 32, 40, 48, 56)):                            # the fascicles, lengthwise
        _o_line(p, f"M{46 + abs(y - 40) * .8:.0f},{y + (40 - y) * .25:.0f} C80,{y - (40 - y) * .1:.0f} 110,{y} 140,{y}",
                red, .5)
    _o_lit(p, "M44,34 C62,20 100,17 140,18 L140,22 C102,21 66,24 44,34 Z", red)
    p.ell(140, 40, 9, 28, p.solid(fascia))                                  # the cut face
    for x, y, r in ((137, 22, 4.2), (142, 30, 4.6), (137, 38, 4.4), (142, 47, 4.6), (137, 55, 4.2), (142, 60, 3.2),
                    (137, 29, 2.0), (143, 21, 2.2), (138, 47, 2.4)):
        p.ell(x, y, r * .55, r, p.solid(S.tone(red, (.03, -.03, 0)[int(y) % 3])))
    # one fascicle drawn out, and from it a single fibre with its striations
    p.path("M146,34 L188,31 L188,45 L146,46 Z", p.solid(red))
    p.ell(188, 38, 3.2, 7, p.solid(fascia))
    for y in (34.5, 38, 41.5):
        p.ell(188, y, 1.2, 1.4, p.fill_only(red))
    p.path("M190,36.5 L214,35.5 L214,40.5 L190,40 Z", p.solid(S.tone(red, .06)))
    for x in range(193, 214, 3):
        _o_line(p, f"M{x},36.3 L{x},40.2", red, .4)
    p.ell(214, 38, 1.1, 2.5, p.solid(S.tone(red, .06)))


@glyph("mouse_brain", "organs", "Mouse brain", 40, 24, "tissue", aliases=("rodent brain", "sagittal brain"))
def _mouse_brain(p):
    p.space(220, 130)
    pink = p.part("cortex", p.nat("#EDB3A8"))
    line = S.darker(pink, .32) if p.st.fill != "none" else p.st.ink
    p.path("M104,86 C140,96 178,96 216,110 L214,126 C178,118 140,116 100,104 Z",
           p.solid(p.part("brainstem", S.lighter(pink, .22))))
    p.ell(178, 64, 30, 27, p.solid(p.part("cerebellum", S.darker(pink, .1))))
    for a in (-150, -120, -90, -60, -30, 0, 30):
        r = math.radians(a)
        p.stroke(f"M{178 + 8 * math.cos(r):.1f},{70 + 7 * math.sin(r):.1f} L{178 + 28 * math.cos(r):.1f},"
                 f"{64 + 25 * math.sin(r):.1f}", line, w=_thin(p, .55))
    p.path("M34,86 C28,56 50,26 96,22 C128,20 150,34 158,58 C160,72 154,86 140,90 C110,98 60,98 34,86 Z",
           p.solid(pink))
    p.ell(22, 80, 20, 13, p.solid(p.part("olfactory bulb", S.lighter(pink, .12))))
    p.shade("M44,70 C46,48 64,34 94,30 C74,40 60,54 56,74 C50,74 46,72 44,70 Z", "#FFFFFF", .3)
    p.stroke("M96,74 C104,58 124,54 136,66 C128,62 116,64 108,76", line, w=_thin(p, .7))    # hippocampus


@glyph("brain_slice", "organs", "Brain section", 34, 24, "tissue", aliases=("coronal section", "brain section",
                                                                         "coronal slice"))
def _brain_slice(p):
    p.space(170, 120)
    c = p.part("grey matter", p.nat("#F1D5CB"))
    line = S.darker(c, .32) if p.st.fill != "none" else p.st.ink
    p.path("M85,8 C120,6 160,26 164,62 C166,92 140,112 110,112 C100,112 92,108 85,108 C78,108 70,112 60,112 "
           "C30,112 4,92 6,62 C10,26 50,6 85,8 Z", p.solid(c))
    p.stroke("M26,58 C44,34 126,34 144,58", p.part("white matter", S.lighter(c, .7)) if p.st.fill != "none"
             else p.st.ink,
             w=max(.8, p.sx(6)))
    p.stroke("M20,62 C36,30 134,30 150,62 M85,9 L85,36 M85,60 L85,108", line, w=_thin(p, .6))
    vent = p.part("ventricles", S.darker(c, .45))
    p.path("M60,56 C66,52 74,54 78,62 C72,60 66,60 60,56 Z", p.solid(vent))
    p.path("M110,56 C104,52 96,54 92,62 C98,60 104,60 110,56 Z", p.solid(vent))
    p.ell(50, 78, 18, 14, p.fill_only(S.darker(c, .08)))
    p.ell(120, 78, 18, 14, p.fill_only(S.darker(c, .08)))


@glyph("spinal_cord", "organs", "Spinal cord", 28, 22, "tissue", aliases=("spinal cord section", "drg"))
def _spinal(p):
    """The spinal cord cut across: white matter round the butterfly of grey matter. Drawn large: the median
    sulcus and fissure, the central canal, and on each side the dorsal root with its ganglion and the ventral
    root joining into the spinal nerve. pose "colors": {"white matter", "grey matter", "roots", "ganglion"}."""
    p.space(130, 100)
    white = p.part("white matter", p.nat("#F3E7D8"))
    grey = p.part("grey matter", p.nat("#D9A99C") if p.natural else S.darker(p.color, .15))
    fly = ("M65,50 C58,40 50,24 38,22 C28,22 30,38 40,46 C30,54 24,74 36,80 C48,82 58,62 65,54 C72,62 82,82 94,80 "
           "C106,74 100,54 90,46 C100,38 102,22 92,22 C80,24 72,40 65,50 Z")
    if not _o_rich(p):
        p.ell(65, 50, 60, 45, p.solid(white))
        p.path(fly, p.solid(grey))
        p.dot(65, 52, 2.2, S.darker(grey, .4))
        return
    root = p.part("roots", p.nat("#EBD9B4") if p.natural else S.lighter(p.color, .4))
    gang = p.part("ganglion", S.tone(root, -.05))
    for m in (1, -1):                                          # the roots, the ganglion and the nerve, each side
        def x(u, m_=m):
            return 65 + m_ * (u - 65)
        _o_tube(p, f"M{x(84)},26 C{x(96)},20 {x(104)},22 {x(110)},28", 5, root)
        _o_tube(p, f"M{x(84)},74 C{x(96)},78 {x(108)},70 {x(117)},52", 5, root)
        _o_tube(p, f"M{x(112)},34 C{x(116)},44 {x(118)},52 {x(128)},56", 8, root)
        p.ell(x(112), 32, 7, 8.5, p.solid(gang))                  # the dorsal root ganglion
        for u, v in ((110, 30), (114, 34), (111, 36), (114, 29)):
            p.circ(x(u), v, 1.3, p.fill_only(S.tone(gang, -.1)))
    cord = "M65,16 C92,16 104,32 104,50 C104,70 90,84 65,84 C40,84 26,70 26,50 C26,32 38,16 65,16 Z"
    p.path(cord, p.solid(white))
    _o_lit(p, "M34,40 C38,26 50,19 64,19 C50,22 40,32 37,46 Z", white, .04)
    k = .58
    p.path(_o_scaled(fly, 65, 52, k, k * 1.05), p.solid(grey))
    _o_line(p, "M65,16.5 L65,33", white, .6)                                   # the dorsal median sulcus
    p.path("M62,84 L65,68 L68,84 Z", p.solid(S.tone(white, -.05)))            # the ventral median fissure
    p.circ(65, 84.5, 1.8, p.solid(_vessel_col(p, _ART)))                        # the anterior spinal artery
    p.circ(65, 52, 1.5, p.solid(S.tone(grey, .12)))                             # the central canal
    for u, v in ((52, 62), (78, 62), (49, 66), (81, 66)):                       # motor neurons in the ventral horn
        p.circ(u, v, 1.2, p.fill_only(S.tone(grey, -.14)))


@glyph("villus", "organs", "Villus and crypt", 26, 34, "cell", aliases=("crypt", "intestinal epithelium", "gut "
                                                                        "epithelium"))
def _villus(p):
    p.space(130, 170)
    core = p.nat("#F6D3C8") if p.natural else S.lighter(p.color, .6)
    line = S.darker(p.color, .32) if p.st.fill != "none" else p.st.ink
    stem = _c(p, "pathogen")
    p.path("M0,150 L130,150 L130,170 L0,170 Z", p.solid(core, kind="linear"))
    for x in (10, 96):                                   # the crypts either side of the villus
        p.path(f"M{x},118 L{x + 24},118 L{x + 24},154 C{x + 24},168 {x},168 {x},154 Z", p.solid())
        p.path(f"M{x + 9},118 L{x + 15},118 L{x + 15},152 C{x + 15},158 {x + 9},158 {x + 9},152 Z",
               p.fill_only(p.st.bg))
        p.ell(x + 12, 160, 5, 3.5, p.fill_only(stem))
    p.path("M44,150 L44,40 C44,6 86,6 86,40 L86,150 Z", p.solid())
    p.path("M54,150 L54,42 C54,20 76,20 76,42 L76,150 Z", p.solid(core))
    for y in (46, 62, 78, 94, 110, 126, 142):
        p.stroke(f"M44,{y} L54,{y} M76,{y} L86,{y}", line, w=_thin(p, .5))
    p.stroke("M65,150 L65,52 M65,80 L58,66 M65,100 L72,86", _vessel_col(p, _ART), w=max(.4, p.st.line * .8))


@glyph("epithelium_section", "organs", "Epithelium in section (with the cells behind it)", 40, 44, "cell",
       aliases=("tissue section", "epithelial barrier", "mucosa", "airway epithelium", "barrier tissue",
                "epithelium and immune cells", "tissue strip", "senescent tissue"))
def _epithelium_section(p):
    """A strip of tissue cut through: a column of tall epithelial cells (green, each with its nucleus), and behind
    it a layer of rounded cells (blue-grey). pose: {"cells": n (epithelial cells in the strip), "senescent": n (that
    many large, flattened red cells among the rounded ones), "infected": true (orange spindle shapes arriving
    from the outside and passing in), "signals": n (small red triangles spreading from the senescent cells, or
    from the layer), "colors": [epithelium, layer, senescent, pathogen, signal]}; "invaders": n (1-6) says how
    many orange rods lie on and between the cells (it implies "infected", which draws three). Parts for
    call-outs: "senescent", "signals", "invader" (the rod on the epithelium), "pamps" (the innermost rod),
    "pathogen" (the one arriving). The four states of one tissue are this one element in four poses, and they
    line up. {"style": "columnar"} draws the same strip as tall cells with oval nuclei, elongated leaf-shaped
    cells that overlap behind them, and the senescent cell a long red cell set among those (see _b7_epithelium)."""
    if _b7_columnar(p.p):     # {"style": "columnar"}: tall cells, leaf-shaped cells behind, a senescent one among them
        return _b7_epithelium(p)
    p.space(100, 110)
    line = p.st.fill == "none"
    green, blue, red, orange, sig = _pose_colors(
        p, "colors", [p.nat("#B4D98B"), "#8CC3CE", "#C9303A", "#F28A2E", "#B8323A"])
    n = _count(p.p.get("cells"), 6, 3, 10) or 6
    sen = _count(p.p.get("senescent"), 1, 1, 3)
    nsig = _count(p.p.get("signals"), 6, 1, 14)
    thin = _thin(p, .8)

    def nucleus(x, y, rx, ry, col):
        if line:
            return p.ell(x, y, rx * .8, ry * .8, f'fill="{p.st.ink}"')
        p.ell(x, y, rx, ry, p.fill_only(S.darker(col, .38), "linear"))

    def tilted(x, y, rx, ry, deg, paint):
        p.out.append(f'<ellipse cx="{f(p.X(x))}" cy="{f(p.Y(y))}" rx="{f(p.sx(rx))}" ry="{f(p.sy(ry))}" '
                     f'transform="rotate({deg:.1f} {f(p.X(x))} {f(p.Y(y))})" {paint}/>')

    # the rounded cells behind: two staggered columns, the nearer one over the other
    m = max(3, round(n * .8))
    step = 104 / m
    spots = [(.66, 0), (.24, 1), (.9, 2)][:sen]
    homes = [(57, 3 + 104 * fy) for fy, _ in spots]
    for col_x, off, rx, turn in ((61, .5, 8.6, 9), (47.5, 0, 9, -7)):
        for j in range(m + (1 if off else 0)):
            y = 3 + step * (j + .5 - off)
            y = min(max(y, 3 + step * .34), 107 - step * .34)
            if any(abs(y - hy) < 17 and col_x > 55 for _, hy in homes):
                continue
            ry = step * (.56 if 0 < j < m else .42) * _uneven(j * 3 + int(col_x), .7)
            tilted(col_x, y, rx * _uneven(j * 5 + int(col_x), .8), ry, turn * (1 if j % 2 else -1), p.solid(blue))
            nucleus(col_x + 1, y + ry * .12, 3.3, 3.6, blue)
    for x, y in homes:                       # a senescent cell: large, flattened against the layer
        p.path(f"M{x - 2},{y - 19} C{x + 7},{y - 18} {x + 10},{y - 7} {x + 6.5},{y + 1} C{x + 11},{y + 9} "
               f"{x + 9},{y + 19} {x},{y + 19.5} C{x - 8.5},{y + 19} {x - 9.5},{y + 8} {x - 7},{y} "
               f"C{x - 10},{y - 8} {x - 9},{y - 18} {x - 2},{y - 19} Z", p.solid(red))
        nucleus(x - .5, y - 6, 3.4, 6, red)
    # the epithelium: a column of cells, each wider than it is high in this cut
    ch = 106 / n
    for i in range(n):
        y = 2 + i * ch
        p.rect(14, y + .4, 24, ch - .8, r=3.2, paint=p.solid(green, "linear"))
        nucleus(27, y + ch / 2, 3.6, min(5.6, ch * .3), green)
    inv = _count(p.p.get("invaders"), 3, 1, 6) or (3 if _truthy(p.p.get("infected")) else 0)
    if inv:                                  # arriving from outside, lying on the surface, passing in
        tip = S.mix(orange, p.st.bg, .45) if not line else p.st.ink
        p.stroke("M3,22 C3,32 6,37 11,39", tip, w=max(1.0, p.st.line * 2.2))
        p.path("M13.5,40 L8.2,41.6 L10.4,35.6 Z", f'fill="{tip}"')
        for x, y, deg in ((6.5, 12, 58),) + _liv_invaders(ch)[:inv]:
            tilted(x, y, 8.6, 2.9, deg, p.solid(orange))
    if nsig:                                 # what the tissue gives off: small triangles spreading away
        srcs = [(x + 9, y) for x, y in homes] or [(68, 30), (68, 78)]
        offs = ((10, -13), (17, -2), (9, 9), (22, 12), (25, -11), (14, 21), (29, 2), (20, -22), (30, 20), (8, -24),
                (31, -19), (24, 28), (12, 31), (30, 11))
        if homes:                                # beside and above a senescent cell: its name stands below them
            offs = ((9, -10), (16, 0), (10, 10), (20, -9), (17, -18), (22, 9), (27, 1), (10, -19), (25, -18),
                    (31, -8), (19, -28), (30, 11), (29, -26), (16, 18))   # (clear of the last invading rod)
        for i in range(nsig):
            sx_, sy_ = srcs[i % len(srcs)]
            dx, dy = offs[(i // len(srcs) + (5 if i % len(srcs) else 0)) % len(offs)]
            # (short of the strip's right edge beside a senescent cell: a gauge box may stand against it)
            x, y = min(sx_ + dx, 92.5 if homes else 96), min(max(sy_ + dy, 5), 105)
            a = math.radians((i * 67) % 360)
            pts = [(x + 3.6 * math.cos(a + t), y + 3.6 * math.sin(a + t)) for t in (0, 2.3, 3.98)]
            p.path("M" + " L".join(f"{u:.1f},{v:.1f}" for u, v in pts) + " Z",
                   f'fill="{sig if not line else p.st.ink}" stroke="{S.darker(sig, .3) if not line else p.st.ink}" '
                   f'stroke-width="{f(thin * .6)}" stroke-linejoin="round"')



# ================================================================== lab equipment
# Drawn large (_o_rich), a piece of equipment shows what makes it read as the real thing: graduations, a cap's
# ribs, the meniscus of what it holds, a light streak down the glass (an opaque lighter tone, never a gloss), a
# control panel. Its parts take their own colour: glass, liquid, cap, body, screen, base, lid.
def _lab_glass(p, k=.6):
    return p.part("glass", S.mix(p.color, p.st.bg, k))


def _lab_liquid(p):
    return p.p.get("liquid") or _c(p, "liquid")


def _lab_ticks(p, x, ys, glass, side=1, long=6.0):
    """Graduation marks on a vessel's wall at x, every other one longer; side -1 draws them to the left."""
    d = " ".join(f"M{x:.1f},{y:.1f} L{x - side * (long if i % 2 == 0 else long * .55):.1f},{y:.1f}"
                 for i, y in enumerate(ys))
    p.stroke(d, _o_edge(p, glass) if p.st.fill != "none" else p.st.ink, w=_thin(p, .45))


def _lab_surface(p, x0, x1, y, dip, liq):
    """The top of a liquid: a band a step lighter, dipping dip units in the middle (the meniscus)."""
    _o_lit(p, f"M{x0},{y} C{x0 + (x1 - x0) * .3},{y + dip} {x1 - (x1 - x0) * .3},{y + dip} {x1},{y} "
              f"L{x1},{y + 2} C{x1 - (x1 - x0) * .3},{y + dip + 2} {x0 + (x1 - x0) * .3},{y + dip + 2} {x0},{y + 2} Z",
           liq, .07)


@glyph("tube", "lab", "Microcentrifuge tube", 12, 30, "equipment", aliases=("eppendorf", "microtube", "sample", "pcr tube"))
def _tube(p):
    """A microcentrifuge tube. Drawn large: the hinged lid on its strap, the rim, graduations, the meniscus of the
    liquid and a light streak down the wall. pose "colors": {"cap", "glass", "liquid"}."""
    glass = _lab_glass(p, .55)
    cap = p.part("cap", p.color)
    liq = _lab_liquid(p)
    if not _o_rich(p):
        p.rect(10, 4, 80, 10, 2, p.paint(cap, kind="linear"))
        p.path("M14,14 L86,14 L80,60 L58,96 L42,96 L20,60 Z", p.paint(glass, kind="linear"))
        p.path("M19,52 L81,52 L80,60 L58,94 L42,94 L20,60 Z", p.paint(liq, kind="linear"))
        return
    p.space(40, 100)
    p.stroke("M5,6 C-1,8 -1,18 6,20", _o_edge(p, cap), w=max(.8, p.sx(2.6)))        # the lid's strap
    p.stroke("M5,6 C-1,8 -1,18 6,20", cap if p.st.fill != "none" else p.st.bg, w=max(.5, p.sx(1.6)))
    body = "M6,18 L34,18 L32,60 L23,95 C22,98 18,98 17,95 L8,60 Z"
    p.path(body, p.solid(glass, kind="linear"))
    _level_fill(p, body, 52, p.solid(liq, kind="linear"))
    _lab_surface(p, 7.6, 32.4, 51, 2.4, liq)
    _o_lit(p, "M10,20 L13.5,20 L12.8,58 L18.5,90 L17,90 L10.2,60 Z", glass, .06)
    _outline(p, body, glass)
    _lab_ticks(p, 32.6, (28, 34, 40, 46), glass)
    p.rect(3, 13, 34, 6, 2, p.solid(cap, kind="linear"))                              # the rim
    p.path("M7,11 L33,11 L33,14 L7,14 Z", p.solid(S.tone(cap, -.05)))               # the plug
    p.rect(4, 2, 32, 10, 3, p.solid(cap, kind="linear"))                             # the lid
    _o_lit(p, "M7,4 L33,4 L33,6 L7,6 Z", cap, .06)


@glyph("culture_tube", "lab", "Round-bottom tube", 12, 34, "equipment", aliases=("test tube", "round-bottom tube",
                                                                              "facs tube", "glass tube"))
def _culture_tube(p):
    p.path("M14,6 L86,6 L86,62 C86,84 70,97 50,97 C30,97 14,84 14,62 Z",
           p.paint(S.mix(p.color, p.st.bg, .6), kind="linear"))
    p.path("M15,44 L85,44 L85,62 C85,83 69,96 50,96 C31,96 15,83 15,62 Z",
           p.paint(p.p.get("liquid") or _c(p, "liquid"), kind="linear"))
    p.rect(8, 2, 84, 7, 3)


@glyph("falcon", "lab", "Conical tube", 14, 40, "equipment", aliases=("falcon tube", "15 ml tube", "50 ml tube"))
def _falcon(p):
    """A conical tube. Drawn large: the ribbed screw cap, graduations, a frosted writing panel, the meniscus and
    the conical foot. pose "colors": {"cap", "glass", "liquid"}."""
    cap = p.part("cap", _c(p, "accent_2"))
    glass = _lab_glass(p)
    liq = _lab_liquid(p)
    if not _o_rich(p):
        p.rect(14, 2, 72, 10, 2, p.paint(cap))
        p.path("M18,12 L82,12 L82,78 L56,98 L44,98 L18,78 Z", p.paint(glass, kind="linear"))
        p.path("M19,46 L81,46 L81,78 L56,96 L44,96 L19,78 Z", p.paint(liq, kind="linear"))
        return
    p.space(35, 100)
    body = "M5,13 L30,13 L30,78 L20,97 C19.2,98.5 15.8,98.5 15,97 L5,78 Z"
    p.path(body, p.solid(glass, kind="linear"))
    _level_fill(p, body, 46, p.solid(liq, kind="linear"))
    _lab_surface(p, 5.6, 29.4, 45, 1.8, liq)
    _o_lit(p, "M7.5,15 L10,15 L10,77 L16,90 L15,90 L7.5,78 Z", glass, .06)
    p.path("M13,22 L28,22 L28,40 L13,40 Z", p.solid(S.mix(glass, p.st.bg, .6)))      # the writing panel
    _o_line(p, "M15,27 L26,27 M15,31 L24,31 M15,35 L25,35", glass, .35)
    _outline(p, body, glass)
    _lab_ticks(p, 30, tuple(range(44, 78, 5)), glass, long=5)
    p.rect(3, 1, 29, 12, 2, p.solid(cap, kind="linear"))                              # the cap and its ribs
    _o_line(p, " ".join(f"M{x},3 L{x},11" for x in range(7, 30, 3)), cap, .4)
    _o_lit(p, "M5,2.6 L30,2.6 L30,4.2 L5,4.2 Z", cap, .06)


@glyph("flask", "lab", "Culture flask", 40, 24, "equipment", aliases=("t75", "t25", "cell culture flask"))
def _flask(p):
    """A cell culture flask lying flat. pose: "cap" a colour (true: orange), "medium" the liquid's colour, "tilt"
    true: leaning, the medium level. Drawn large: the vented cap and its ribs, the canted neck, the frosted
    writing panel, the medium's surface and the ribs on the flask's top. pose "colors": {"cap", "glass",
    "medium"}."""
    body = "M4,20 L64,20 L80,36 L96,36 L96,64 L80,64 L64,80 L4,80 Z"
    cap = _pose_col(p, "cap", _c(p, "accent_2"), true=_CAP)
    liq = _pose_col(p, "medium", p.p.get("liquid") or _c(p, "liquid"))
    glass = _lab_glass(p)
    if _on(p.p.get("tilt")):
        tr = _turned(p, -13, .93)
        p.out.append(f'<g transform="{tr}">')
        p.path(body, p.solid(glass, kind="linear"))
        p.out.append("</g>")
        _level_fill(p, body, 60, p.solid(liq, kind="linear"), tr)
        p.out.append(f'<g transform="{tr}">')
        _outline(p, body)
        p.rect(90, 32, 10, 36, 1, p.solid(cap))
        p.out.append("</g>")
        return
    if not _o_rich(p):
        p.path(body, p.paint(glass, kind="linear"))
        p.path("M5,56 L70,56 L64,79 L5,79 Z", p.paint(liq, kind="linear"))
        p.rect(90, 32, 10, 36, 1, p.paint(cap))
        return
    p.space(100, 60)
    body = "M3,8 L62,8 L78,22 L88,22 L88,38 L78,38 L62,52 L3,52 C2,52 1,51 1,50 L1,10 C1,9 2,8 3,8 Z"
    p.path(body, p.solid(glass, kind="linear"))
    _level_fill(p, body, 36, p.solid(liq, kind="linear"))
    _lab_surface(p, 1.6, 66, 35.2, 0, liq)
    _o_lit(p, "M5,11 L60,11 L61,13 L5,13 Z", glass, .06)
    _o_line(p, " ".join(f"M{x},8.5 L{x},19" for x in range(10, 58, 8)), glass, .35)   # the ribs on its top
    p.path("M8,40 L34,40 L34,49 L8,49 Z", p.solid(S.mix(glass, p.st.bg, .6)))          # the writing panel
    _o_line(p, "M11,43.5 L30,43.5 M11,46.5 L26,46.5", glass, .35)
    _outline(p, body, glass)
    p.rect(87, 20, 12, 20, 1.5, p.solid(cap, kind="linear"))                            # the vented cap
    _o_line(p, " ".join(f"M{x},21.5 L{x},38.5" for x in (89.5, 92, 94.5, 97)), cap, .4)
    p.rect(98, 24, 2, 12, .5, p.solid(S.mix(cap, p.st.bg, .55)))                       # its filter


@glyph("erlenmeyer", "lab", "Erlenmeyer flask", 24, 30, "equipment", aliases=("conical flask", "culture"))
def _erlen(p):
    """A conical flask. Drawn large: the rolled rim of the neck, graduations, the liquid's surface seen a little
    from above and a light streak down the glass. pose "colors": {"glass", "liquid"}."""
    glass = _lab_glass(p)
    liq = _lab_liquid(p)
    if not _o_rich(p):
        p.path("M38,4 L62,4 L62,34 L94,92 C96,96 94,98 90,98 L10,98 C6,98 4,96 6,92 L38,34 Z", p.paint(glass, kind="linear"))
        p.path("M24,66 L76,66 L93,94 L7,94 Z", p.paint(liq, kind="linear"))
        return
    p.space(80, 100)
    body = "M30,6 L50,6 L50,34 L76,90 C78,95 76,98 71,98 L9,98 C4,98 2,95 4,90 L30,34 Z"
    p.path(body, p.solid(glass, kind="linear"))
    _level_fill(p, body, 64, p.solid(liq, kind="linear"))
    p.ell(40, 64, 17.2, 3, p.fill_only(S.tone(liq, .07, chroma=.9)))                 # the surface
    _o_lit(p, "M32,8 L35,8 L35,36 L12,88 L9,88 L32,35 Z", glass, .06)
    _outline(p, body, glass)
    _lab_ticks(p, 60, (50, 58, 66, 74, 82), glass, side=-1)
    p.rect(27, 2, 26, 6, 2.5, p.solid(glass, kind="linear"))                         # the rim


@glyph("beaker", "lab", "Beaker", 24, 28, "equipment", aliases=("buffer", "solution", "medium"))
def _beaker(p):
    """A beaker. Drawn large: the spout, the rim, graduations, the liquid's surface and a light streak down the
    glass. pose "colors": {"glass", "liquid"}."""
    glass = _lab_glass(p)
    liq = _lab_liquid(p)
    if not _o_rich(p):
        p.path("M10,6 L90,6 L86,96 L14,96 Z", p.paint(glass, kind="linear"))
        p.path("M12,44 L88,44 L86,94 L14,94 Z", p.paint(liq, kind="linear"))
        return
    p.space(86, 100)
    body = "M4,6 C2,4 2,2 6,2 L80,2 L80,8 L78,94 C78,97 76,98 73,98 L13,98 C10,98 8,97 8,94 L7,10 Z"
    p.path(body, p.solid(glass, kind="linear"))
    _level_fill(p, body, 42, p.solid(liq, kind="linear"))
    p.ell(43, 42, 35.4, 2.8, p.fill_only(S.tone(liq, .07, chroma=.9)))
    _o_lit(p, "M12,10 L17,10 L17,94 L13,94 Z", glass, .06)
    _outline(p, body, glass)
    _lab_ticks(p, 78, tuple(range(20, 90, 7)), glass, long=9)
    p.stroke("M3,4 C4,6 6,6 8,8", _o_edge(p, glass) if p.st.fill != "none" else p.st.ink, w=_thin(p, .5))


@glyph("dish", "lab", "Petri dish", 36, 16, "equipment", aliases=("petri dish", "culture dish", "plate culture"))
def _dish(p):
    """A Petri dish seen a little from above. Drawn large: its wall, the medium inside with its bright rim, and
    the lid resting a little askew over it. pose "colors": {"glass", "liquid", "lid"}."""
    glass = _lab_glass(p)
    liq = _lab_liquid(p)
    if not _o_rich(p):
        p.ell(50, 60, 48, 36, p.paint(glass))
        p.ell(50, 52, 46, 32, p.paint(liq))
        p.ell(50, 44, 48, 34, f'fill="none" stroke="{S.darker(p.color, .3)}" stroke-width="{f(max(.4, p.st.stroke))}"')
        return
    lid = p.part("lid", glass)
    p.space(180, 80)
    p.path("M4,40 L4,52 C4,68 46,78 90,78 C134,78 176,68 176,52 L176,40 Z", p.solid(glass, kind="linear"))
    p.ell(90, 40, 86, 24, p.solid(S.tone(glass, .03)))                                # the dish's floor and wall
    p.ell(90, 42, 80, 20, p.solid(liq))                                               # the medium
    _o_lit(p, "M14,44 C20,32 60,24 100,24 C60,28 28,34 18,46 Z", liq, .07)
    _o_lit(p, "M10,50 C12,60 40,70 70,73 C40,72 14,64 10,54 Z", glass, .06)
    p.path("M8,30 L8,36 C8,52 48,60 92,60 C136,60 176,52 176,36 L176,30 C176,46 136,54 92,54 C48,54 8,46 8,30 Z",
           p.doc.paint(lid, fill_alpha=.5))                                           # the lid, askew
    p.ell(92, 30, 84, 22, p.doc.paint(lid, fill_alpha=.28))
    _o_lit(p, "M30,20 C50,12 90,10 120,12 C90,13 56,16 36,22 Z", lid, .06)


@glyph("well_plate", "lab", "96-well plate", 44, 30, "equipment", aliases=("96 well plate", "microplate", "plate", "384"))
def _plate(p):
    # pose: "tilt": true (the plate lying in perspective, turned a little), "colors": a list (wells in blocks)
    if _on(p.p.get("tilt")):
        _lab_fit(p, 200, 110)
        _plate3d(p)
        return
    p.rect(2, 4, 96, 92, 6, p.paint(S.mix(p.color, p.st.bg, .55), kind="linear"))
    cols, rows = int(p.p.get("cols", 12)), int(p.p.get("rows", 8))
    hl = set(map(tuple, p.p.get("filled", [])))
    for r in range(rows):
        for c in range(cols):
            x = 10 + c * 80 / (cols - 1)
            y = 14 + r * 72 / (rows - 1)
            col = _c(p, "accent") if (r, c) in hl else S.mix(_c(p, "liquid"), p.st.bg, .2)
            p.ell(x, y, 30 / cols, 30 / rows * .95,
                  f'fill="{col}" stroke="{S.darker(p.color, .3)}" stroke-width="{f(max(.25, p.st.stroke * .5))}"')


@glyph("pipette", "lab", "Pipette", 8, 40, "equipment", aliases=("micropipette", "pipetting", "add"))
def _pipette(p):
    """A hand pipette. Drawn large: the plunger button, the volume window, the finger rest, the tip ejector, the
    shaft and a clear tip holding a little liquid. pose "colors": {"cap", "body", "screen", "tip", "liquid"}."""
    cap = p.part("cap", _c(p, "accent_2"))
    body = p.part("body", p.color)
    tip = p.part("tip", S.mix(p.color, p.st.bg, .6))
    if not _o_rich(p):
        p.rect(26, 2, 48, 8, 2, p.paint(cap))
        p.rect(14, 10, 72, 50, 20, p.paint(body))
        p.path("M30,60 L70,60 L56,98 L44,98 Z", p.paint(tip, kind="linear"))
        return
    p.space(22, 100)
    liq = _lab_liquid(p)
    screen = p.part("screen", S.mix(p.st.color("accent_2"), p.st.bg, .4))
    deep = S.tone(body, -.07)
    p.rect(9.4, 4.5, 3.2, 6, .6, p.solid(S.tone(body, -.1)))                          # the plunger rod
    p.rect(6.5, 1, 9, 4.4, 1.6, p.solid(cap))                                          # the plunger button
    _o_lit(p, "M8,1.9 L14,1.9 L14,2.7 L8,2.7 Z", cap, .07)
    p.path("M15.5,15 C20,15 21.6,18 21.6,20.5 C21.6,22 20.6,22.6 19.6,22 C18.6,19.6 17.4,19 15.5,19.5 Z",
           p.solid(deep))                                                              # the finger rest
    grip = ("M5,10 C5,8.6 6,8 7.4,8 L14.6,8 C16,8 17,8.6 17,10 L17,50 C17,55 14.6,57 14,60 L14,68 L8,68 "
            "L8,60 C7.4,57 5,55 5,50 Z")
    p.path(grip, p.solid(body))
    _o_lit(p, "M6.6,11 L8.4,11 L8.4,50 C8.4,53 9.4,55.6 10,58 L9,58 C7.6,55 6.6,53 6.6,50 Z", body, .07)
    _o_lit(p, "M15.2,12 L16,12 L16,50 C16,53.6 14.8,55.6 14,57.6 L13.6,57 C14.4,55 15.2,53 15.2,50 Z", body, -.06)
    p.rect(8, 20, 6, 13, 1.2, p.solid(screen))                                          # the volume window
    _o_line(p, "M9.6,23.6 L12.4,23.6 M9.6,26.6 L12.4,26.6 M9.6,29.6 L12.4,29.6", screen, .4)
    p.path("M3.6,52 L5.6,52 L5.6,68 L8,71 L8,72.6 L3.6,69 Z", p.solid(deep))             # the tip ejector
    p.path("M8.6,68 L13.4,68 L12.6,77 L9.4,77 Z", p.solid(S.tone(body, -.03)))            # the shaft
    tp = "M9.2,76 L12.8,76 L11.4,98.6 C11.3,99.4 10.7,99.4 10.6,98.6 Z"
    p.path(tp, p.solid(tip))
    _level_fill(p, tp, 91, p.solid(liq))
    _outline(p, tp, tip)
    _o_lit(p, "M9.9,77.4 L10.6,77.4 L10.6,90 L10.3,90 Z", tip, .06)


@glyph("syringe", "lab", "Syringe", 44, 12, "equipment", aliases=("injection", "inject", "i.p.", "i.v.", "needle"))
def _syringe(p):
    # pose: "style": "flat" (plain flat parts with marks on the barrel), "tilt": true (held at a slant, needle
    # down), "liquid": a colour
    if _lab_syringe_posed(p):
        return
    p.rect(2, 30, 8, 40, 1)
    p.rect(10, 46, 12, 8, 0)
    p.rect(22, 20, 50, 60, 4, p.paint(S.mix(p.color, p.st.bg, .6), kind="linear"))
    p.rect(46, 24, 25, 52, 2, p.paint(p.p.get("liquid") or _c(p, "liquid"), kind="linear"))
    p.rect(72, 40, 6, 20, 0)
    p.stroke("M78,50 L99,50", S.darker(p.color, .4), w=max(.5, p.st.line))


@glyph("microscope", "lab", "Microscope", 30, 36, "equipment", aliases=("imaging", "confocal", "fluorescence microscopy"))
def _microscope(p):
    """An upright microscope, seen from the side. Drawn large: the eyepiece on its inclined tube, the head, the
    turret with its objectives, the stage with a slide and its clips, the condenser, the focus knobs on the arm and
    the lamp in the base. pose "colors": {"body", "base", "stage", "objective", "eyepiece", "light"}."""
    body = p.part("body", p.color)
    base = p.part("base", body)
    if not _o_rich(p):
        p.rect(14, 88, 72, 10, 3, p.paint(base))
        p.path("M60,88 C78,80 82,50 66,36 L60,42 C70,52 68,74 52,82 Z", p.paint(body))
        p.path("M36,8 L52,4 L64,46 L48,50 Z", p.paint(p.part("eyepiece", p.tone(.15))))
        p.rect(26, 62, 40, 6, 1, p.paint(p.part("stage", body)))
        p.rect(44, 50, 8, 12, 1, p.paint(p.part("objective", p.tone(-.15))))
        return
    p.space(100, 120)
    eyep = p.part("eyepiece", S.tone(body, -.1))
    stage = p.part("stage", S.tone(body, -.16))
    obj = p.part("objective", p.nat("#C9CED4") if p.natural else S.lighter(body, .35))
    light = p.part("light", p.nat("#F2DE9A"))
    glass = S.mix(p.color, p.st.bg, .7)
    p.path("M68,108 C86,98 90,70 82,48 L72,44 C78,64 76,90 60,104 Z", p.solid(body))        # the arm
    _o_lit(p, "M80,52 C86,72 84,96 70,106 L66,106 C80,94 82,72 76,52 Z", body, -.06)
    p.rect(8, 104, 84, 12, 4, p.solid(base))                                                 # the base
    _o_lit(p, "M12,106 L88,106 L88,108 L12,108 Z", base, .06)
    p.rect(16, 116, 10, 3, 1, p.solid(S.tone(base, -.1)))
    p.rect(74, 116, 10, 3, 1, p.solid(S.tone(base, -.1)))
    p.ell(40, 104, 11, 3.2, p.solid(light))                                                  # the lamp's window
    p.rect(35, 86, 10, 10, 1.5, p.solid(S.tone(body, -.05)))                                 # the condenser
    p.path("M37,96 L43,96 L42,104 L38,104 Z", p.solid(S.tone(body, -.1)))
    p.path("M14,76 L78,76 L78,84 L14,84 Z", p.solid(stage))                                   # the stage
    _o_lit(p, "M16,77.2 L76,77.2 L76,78.6 L16,78.6 Z", stage, .07)
    p.path("M70,84 L80,84 L78,92 L70,92 Z", p.solid(S.tone(stage, -.06)))
    p.rect(22, 72.6, 36, 3.4, .5, p.solid(glass))                                             # the slide
    p.rect(28, 73, 10, 2.6, .3, p.solid(p.nat("#E3A3B6") if p.natural else _c(p, "tissue")))
    p.stroke("M18,74 L30,72.4 M62,74 L50,72.4", S.tone(stage, -.18) if p.st.fill != "none" else p.st.ink,
             w=_thin(p, .9))                                                                # the clips
    p.path("M30,40 L62,40 C66,40 68,42 68,46 L68,54 L26,54 L26,44 C26,42 28,40 30,40 Z",
           p.solid(body))                                                                    # the head
    _o_lit(p, "M30,42 L64,42 L64,44 L28,44 Z", body, .07)
    p.path("M32,54 L54,54 L50,60 L36,60 Z", p.solid(S.tone(body, -.08)))                    # the turret
    for x, y0, y1, k in ((30.5, 60, 68, .9), (46.5, 60, 68, .9), (38, 60, 72, 1.0)):       # the objectives
        w = 6 * k
        p.path(f"M{x},{y0} L{x + w},{y0} L{x + w - .8},{y1} L{x + .8},{y1} Z", p.solid(obj))
        p.rect(x + .2, y0 + 3, w - .4, 1.6, 0, p.solid(_c(p, "accent")))
    p.path("M38,40 L26,12 L36,8 L48,40 Z", p.solid(eyep))                                    # the inclined tube
    _o_lit(p, "M40,40 L29,13 L31,12.2 L43,40 Z", eyep, .07)
    p.path("M24.4,13.6 L20.6,4.6 L31.4,0.4 L35.2,9.4 Z", p.solid(S.tone(eyep, -.1)))          # the eyepiece
    p.circ(80, 80, 7, p.solid(S.tone(body, -.1)))                                             # the focus knobs
    p.circ(80, 80, 3.6, p.solid(S.tone(body, .04)))


@glyph("flow_cytometer", "lab", "Flow cytometer", 40, 30, "equipment", aliases=("facs", "flow cytometry", "cytometer", "sorter"))
def _flow(p):
    p.rect(2, 20, 96, 76, 8)
    p.rect(10, 30, 40, 26, 3, f'fill="{p.st.bg}" stroke="{S.darker(p.color, .3)}" stroke-width="{f(max(.4, p.st.stroke))}"')
    for x, y in ((18, 48), (24, 40), (30, 44), (36, 36), (40, 42), (22, 46), (34, 48)):
        p.circ(x, y, 2.4, f'fill="{_c(p, "accent_2")}"')
    p.rect(66, 6, 8, 20, 2, p.paint(S.mix(p.color, p.st.bg, .5)))
    p.stroke("M56,70 L92,70", _c(p, "accent"), w=p.st.line * 1.4)
    p.circ(70, 70, 4, p.paint(_c(p, "accent")))


@glyph("sequencer", "lab", "Sequencer", 40, 30, "equipment", aliases=("sequencing", "ngs", "illumina", "rna-seq"))
def _seq(p):
    p.rect(2, 6, 96, 90, 8)
    p.rect(12, 16, 44, 30, 3, f'fill="{S.mix(_c(p, "accent_2"), p.st.bg, .3)}"')
    for i, c in enumerate(("#3DAA4A", "#3F5BD6", "#E8C547", "#D7263D")):
        p.rect(64 + i * 7, 18, 5, 26, 1, f'fill="{c}"')
    p.rect(12, 60, 76, 8, 2, p.paint(p.tone(-.2)))


@glyph("centrifuge", "lab", "Centrifuge", 36, 28, "equipment", aliases=("spin", "pellet"))
def _centrifuge(p):
    """A bench centrifuge. Drawn large: the domed lid with a window onto the rotor and its tubes, the latch, the
    control panel with a display and buttons, the feet. pose "colors": {"body", "lid", "screen", "accent"}."""
    body = p.part("body", p.color)
    lid = p.part("lid", S.tone(body, -.1))
    acc = _c(p, "accent")
    if not _o_rich(p):
        p.path("M6,40 C6,24 94,24 94,40 L94,90 C94,96 6,96 6,90 Z", p.paint(body))
        p.ell(50, 36, 40, 12, p.paint(lid))
        p.rect(70, 66, 16, 8, 2, p.paint(acc))
        return
    p.space(100, 78)
    screen = p.part("screen", S.mix(p.st.color("accent_2"), p.st.bg, .4))
    for x in (14, 78):
        p.rect(x, 72, 8, 4, 1, p.solid(S.tone(body, -.16)))                                 # the feet
    p.path("M4,34 L96,34 L96,68 C96,71 94,73 91,73 L9,73 C6,73 4,71 4,68 Z", p.solid(body))
    _o_lit(p, "M90,36 L94,36 L94,68 C94,70 93,71 91,71 L90,71 Z", body, -.06)
    p.path("M8,34 C10,18 30,9 50,9 C70,9 90,18 92,34 Z", p.solid(lid))                      # the lid
    _o_lit(p, "M16,26 C24,17 36,12.6 50,12.6 C64,12.6 76,17 84,26 C74,19 62,16 50,16 C38,16 26,19 16,26 Z",
           lid, .07)
    win = S.mix(p.color, p.st.bg, .72)
    p.ell(50, 24, 22, 7.5, p.solid(win))                                                     # the window, the rotor
    p.ell(50, 24.5, 15, 4.6, p.solid(S.tone(body, -.2)))
    for k in range(6):
        a = k * math.pi / 3 + .3
        p.ell(50 + 12 * math.cos(a), 24.5 + 3.7 * math.sin(a), 2.6, 1.4,
              p.fill_only(S.mix(_lab_liquid(p), p.st.bg, .2)))
    p.circ(50, 24.5, 1.6, p.fill_only(S.tone(body, .05)))
    p.rect(44, 31, 12, 3, 1, p.solid(S.tone(lid, -.08)))                                    # the latch
    p.rect(12, 42, 76, 24, 3, p.solid(S.tone(body, -.05)))                                  # the panel
    p.rect(17, 47, 34, 14, 1.5, p.solid(screen))
    _o_line(p, "M21,51 L33,51 M21,54.5 L29,54.5 M37,51 L47,51 M37,54.5 L44,54.5", screen, .45)
    p.circ(61, 54, 4.2, p.solid(S.tone(body, .06)))
    p.circ(72, 54, 4.2, p.solid(S.tone(body, .06)))
    p.circ(82.5, 54, 4.2, p.solid(acc))


@glyph("incubator", "lab", "Incubator", 30, 34, "equipment", aliases=("37 c", "co2 incubator"))
def _incub(p):
    """A CO2 incubator with its outer door open. Drawn large: the control panel and display, the glass inner door
    with a light streak, shelves holding flasks and stacked dishes, the water pan and the door's handle.
    pose "colors": {"body", "glass", "shelves", "screen"}."""
    body = p.part("body", p.color)
    glass = _lab_glass(p)
    shelf = p.part("shelves", S.darker(p.color, .3) if p.st.fill != "none" else p.st.ink)
    if not _o_rich(p):
        p.rect(4, 4, 92, 92, 5, p.paint(body))
        p.rect(12, 12, 76, 70, 3, f'fill="{glass}"')
        p.stroke("M14,40 L86,40 M14,62 L86,62", shelf, w=max(.4, p.st.stroke))
        p.rect(78, 40, 4, 20, 1, p.paint(p.tone(-.3)))
        return
    p.space(100, 113)
    screen = p.part("screen", S.mix(p.st.color("accent_2"), p.st.bg, .4))
    liq = _lab_liquid(p)
    cap = _c(p, "accent_2")
    for x in (10, 80):
        p.rect(x, 108, 10, 4, 1, p.solid(S.tone(body, -.16)))
    p.rect(3, 3, 94, 106, 5, p.solid(body))
    _o_lit(p, "M91,8 L95,8 L95,104 C95,106 94,107 92,107 L91,107 Z", body, -.06)
    p.rect(8, 8, 84, 14, 2.5, p.solid(S.tone(body, -.05)))                                  # the control panel
    p.rect(12, 10.5, 28, 9, 1.5, p.solid(screen))
    _o_line(p, "M15,13.6 L26,13.6 M15,16.6 L22,16.6 M29,13.6 L37,13.6 M29,16.6 L34,16.6", screen, .45)
    for x, c in ((68, S.tone(body, .06)), (76, S.tone(body, .06)), (84, _c(p, "accent"))):
        p.circ(x, 15, 2.6, p.solid(c))
    p.rect(10, 26, 80, 78, 3, p.solid(glass))                                               # the glass door
    p.rect(13, 95.5, 74, 6.5, 1, p.solid(S.tone(glass, -.05)))                              # the water pan
    p.rect(14.5, 97.5, 71, 3.6, .5, p.fill_only(S.mix(liq, glass, .35)))
    for y in (52, 76):                                                                      # the shelves
        p.rect(12, y, 76, 2.2, .6, p.solid(shelf))
    flask = S.mix(p.color, p.st.bg, .82)
    for x0 in (16, 48):                                                                     # flasks lying flat
        d = (f"M{x0},{40} L{x0 + 18},{40} L{x0 + 22},{44} L{x0 + 26},{44} L{x0 + 26},{49} L{x0 + 22},{49} "
             f"L{x0 + 18},{52} L{x0},{52} Z")
        p.path(d, p.solid(flask))
        p.path(f"M{x0 + .6},{48} L{x0 + 19.6},{48} L{x0 + 18},{51.4} L{x0 + .6},{51.4} Z", p.fill_only(liq))
        p.rect(x0 + 26, 43.4, 3, 6.2, .6, p.solid(cap))
    p.rect(80, 44, 6, 8, 1, p.solid(flask))
    for i in range(4):                                                                      # a stack of dishes
        y = 72.6 - i * 3.6
        p.rect(18, y, 24, 3.2, .8, p.solid(flask))
        p.rect(19, y + 1.6, 22, 1.3, .3, p.fill_only(S.mix(liq, p.st.bg, .3)))
    for i in range(3):
        y = 72.6 - i * 3.6
        p.rect(50, y, 24, 3.2, .8, p.solid(flask))
        p.rect(51, y + 1.6, 22, 1.3, .3, p.fill_only(S.mix(liq, p.st.bg, .3)))
    _o_lit(p, "M64,28 L70,28 L46,80 L40,80 Z M74,28 L76.5,28 L52,80 L49.5,80 Z", glass, .04)    # light streaks
    _outline(p, "M10,29 C10,27.3 11.3,26 13,26 L87,26 C88.7,26 90,27.3 90,29 L90,101 C90,102.7 88.7,104 87,104 "
                "L13,104 C11.3,104 10,102.7 10,101 Z", glass)
    p.rect(82, 52, 3.4, 22, 1.2, p.solid(S.tone(body, -.2)))                                 # the handle


@glyph("cage", "lab", "Mouse cage", 46, 28, "equipment", aliases=("housing", "cage card", "home cage", "animal cage"))
def _cage(p):
    p.space(230, 140)
    col = p.color
    line = S.darker(col, .34) if p.st.fill != "none" else p.st.ink
    # a water bottle through the lid, the clear tub with bedding, the lid with its wire bars, a cage card
    p.path("M136,26 L168,6 C176,1 186,5 188,13 L192,26 Z", p.solid(S.mix(_c(p, "liquid"), p.st.bg, .25)))
    p.stroke("M144,26 L132,52", line, w=_thin(p, 1.6))
    tub = "M16,34 L214,34 L200,124 C199,131 194,134 188,134 L42,134 C36,134 31,131 30,124 Z"
    p.path(tub, p.doc.paint(S.mix(col, p.st.bg, .7), "linear", fill_alpha=.55))
    p.path("M27,106 C50,98 72,110 98,103 C124,96 150,110 178,102 C188,100 196,102 203,104 L200,124 "
           "C199,131 194,134 188,134 L42,134 C36,134 31,131 30,124 Z",
           p.solid(S.mix("#D8BC8A", col, .15) if p.natural else S.darker(col, .1)))
    if p.st.fill != "none":
        for x, y in ((52, 116), (84, 122), (118, 114), (150, 122), (178, 114), (66, 126), (134, 126)):
            p.dot(x, y, 1.8, S.darker("#D8BC8A", .25))
    for x in range(34, 128, 13):
        p.stroke(f"M{x},36 L{x + 5},56", line, w=_thin(p, .7))
    p.stroke("M30,56 L132,56", line, w=_thin(p, .7))
    p.rect(8, 24, 214, 12, 3, p.solid(S.darker(col, .08), kind="linear"))
    p.rect(150, 62, 44, 28, 2, p.solid(S.lighter(col, .8), kind="linear"))
    p.stroke("M157,71 L187,71 M157,78 L180,78", line, w=_thin(p, .7))


@glyph("slide", "lab", "Slide", 38, 14, "equipment", aliases=("tissue section", "histology", "section", "ihc",
                                                            "spatial slide"))
def _slide(p):
    """A microscope slide with a tissue section. Drawn large: the frosted label with writing, the stained section
    with its nuclei and spaces, and the coverslip over it. pose "liquid" (or "colors" "tissue") the stain; "colors":
    {"glass", "label", "tissue", "coverslip"}."""
    p.space(190, 70)
    glass = _lab_glass(p, .72)
    label = p.part("label", S.mix(p.color, p.st.bg, .3))
    tissue = p.p.get("liquid") or _c(p, "tissue")
    ink = S.darker(p.color, .3) if p.st.fill != "none" else p.st.ink
    sec = "M78,24 C92,12 124,14 142,22 C160,30 162,46 146,52 C128,60 96,58 82,50 C70,42 68,32 78,24 Z"
    p.path("M4,8 L186,8 L186,62 L4,62 Z", p.solid(glass, kind="linear"))
    p.path("M4,8 L42,8 L42,62 L4,62 Z", p.solid(label, kind="linear"))
    p.path(sec, p.solid(tissue))
    p.stroke("M12,24 L34,24 M12,34 L34,34 M12,44 L26,44", ink, w=_thin(p, .6))
    if not _o_rich(p):
        return
    _o_lit(p, "M92,26 C104,20 124,21 136,27 C146,32 148,42 138,46 C124,51 102,50 92,44 C84,40 84,31 92,26 Z",
           tissue, .06)                                                     # a paler inner zone of the section
    if p.st.fill != "none":
        for x, y, rx, ry in ((104, 34, 5, 3), (124, 40, 4, 2.6), (136, 30, 3.4, 2.2), (94, 44, 3, 2)):
            p.ell(x, y, rx, ry, p.fill_only(S.mix(tissue, p.st.bg, .7)))       # vessels and spaces in the tissue
        nuc = S.tone(tissue, -.2, chroma=1.05)
        for i in range(46):
            a, r = i * 2.39996, math.sqrt((i + .5) / 46)
            x, y = 116 + 40 * r * math.cos(a), 37 + 17 * r * math.sin(a)
            p.dot(x, y, .9 + .35 * (i % 3), nuc)                            # the nuclei
    p.path("M56,12 L178,12 L178,58 L56,58 Z", p.doc.paint(S.mix(glass, p.st.bg, .3), fill_alpha=.35))   # coverslip
    _o_lit(p, "M160,14 L168,14 L150,56 L142,56 Z", glass, .04)
    _o_line(p, "M4,52 L42,52", label, .5)


@glyph("cryovial", "lab", "Cryovial", 11, 26, "equipment", aliases=("vial", "frozen stock", "aliquot", "biobank"))
def _cryovial(p):
    p.space(55, 130)
    p.path("M8,4 L47,4 L47,30 L8,30 Z", p.solid(_c(p, "accent_2"), kind="linear"))
    p.path("M11,30 L44,30 L44,112 C44,126 11,126 11,112 Z", p.solid(S.mix(p.color, p.st.bg, .6), kind="linear"))
    p.path("M12,66 L43,66 L43,112 C43,124 12,124 12,112 Z", p.solid(p.p.get("liquid") or _c(p, "liquid"),
                                                                  kind="linear"))
    for y in (10, 17, 24):
        p.stroke(f"M8,{y} L47,{y}", S.darker(_c(p, "accent_2"), .3) if p.st.fill != "none" else p.st.ink,
                 w=_thin(p, .5))


@glyph("thermocycler", "lab", "Thermocycler", 32, 26, "equipment", aliases=("pcr", "qpcr", "pcr machine", "rt-pcr"))
def _thermocycler(p):
    p.space(160, 130)
    p.path("M10,40 L150,40 C156,40 158,44 158,50 L158,118 C158,124 154,126 150,126 L10,126 C6,126 2,124 2,118 L2,50 "
           "C2,44 4,40 10,40 Z", p.solid(kind="linear"))
    p.path("M16,6 L104,6 C110,6 112,10 112,16 L112,40 L8,40 L8,16 C8,10 10,6 16,6 Z",
           p.solid(p.tone(.2), kind="linear"))
    for r in range(2):
        for cidx in range(6):
            p.dot(22 + cidx * 15, 17 + r * 12, 3.4, S.darker(p.color, .3))
    p.path("M100,58 L146,58 L146,88 L100,88 Z", p.solid(S.mix(_c(p, "accent_2"), p.st.bg, .3)))
    p.stroke("M104,82 C114,82 116,66 124,66 C132,66 134,74 142,64", _c(p, "accent"), w=max(.5, p.st.line))
    for x in (20, 40, 60):
        p.circ(x, 100, 6, p.solid(p.tone(-.2)))


@glyph("chip", "lab", "Microfluidic chip", 38, 22, "equipment", aliases=("microfluidics", "droplet generator",
                                                                       "organ-on-chip", "10x chip", "single-cell chip"))
def _chip(p):
    p.space(190, 110)
    liq = p.p.get("liquid") or _c(p, "liquid")
    p.path("M10,6 L180,6 C184,6 188,10 188,14 L188,96 C188,100 184,104 180,104 L10,104 C6,104 2,100 2,96 L2,14 "
           "C2,10 6,6 10,6 Z", p.solid(S.mix(p.color, p.st.bg, .6), kind="linear"))
    ch = S.darker(liq, .15) if p.st.fill != "none" else p.st.ink
    p.stroke("M28,28 L70,55 M28,82 L70,55 M70,55 L162,55", ch, w=max(.8, p.sx(5)))
    for x, y in ((24, 26), (24, 84), (166, 55)):
        p.circ(x, y, 10, p.solid(liq))
    for x in (92, 112, 132):
        p.circ(x, 55, 6.5, p.solid(_c(p, "accent")))


@glyph("em_grid", "lab", "EM grid", 22, 22, "equipment", aliases=("cryo-em", "grid", "electron microscopy",
                                                               "cryo-em grid"))
def _em_grid(p):
    """A grid for electron microscopy: a metal rim around a square mesh. Drawn large: the mesh's bars, the ice in
    each square (thicker, darker ice in some; a few broken squares), the centre mark and the rim's flat edge.
    pose "colors": {"rim", "mesh", "ice"}."""
    p.space(110, 110)
    rim = p.part("rim", S.mix(p.color, "#C9A25A", .45) if p.natural else p.color)
    ice = p.part("ice", S.mix(p.color, p.st.bg, .7))
    if not _o_rich(p):
        mesh = p.part("mesh", S.darker(p.color, .35) if p.st.fill != "none" else p.st.ink)
        p.circ(55, 55, 51, p.solid(rim))
        p.circ(55, 55, 42, p.solid(ice))
        d = ""
        for k in (27, 41, 55, 69, 83):
            h = math.sqrt(max(0, 42 * 42 - (k - 55) ** 2))
            d += f"M{k},{55 - h:.1f} L{k},{55 + h:.1f} M{55 - h:.1f},{k} L{55 + h:.1f},{k} "
        p.stroke(d, mesh, w=_thin(p, .7))
        return
    bar = p.part("mesh", rim)
    p.circ(55, 55, 52, p.solid(rim))
    _o_lit(p, _band(55, 55, 46.5, 50.5, -2.6, -.5), rim, .07)
    p.circ(55, 55, 44, p.solid(bar))                                          # the mesh's bars, between squares
    step, half = 11.0, 4.3
    thick = S.tone(ice, -.06)
    for i in range(-4, 5):
        for j in range(-4, 5):
            cx, cy = 55 + i * step, 55 + j * step
            if math.hypot(abs(cx - 55) + half, abs(cy - 55) + half) > 44.5:
                continue
            k = (i * 7 + j * 13) % 9
            c = p.st.bg if k == 0 and (i, j) != (0, 0) else (thick if k in (3, 5) else ice)
            p.rect(cx - half, cy - half, 2 * half, 2 * half, .6, p.solid(c))
    p.path("M52,52 L58,52 L58,55 L55,58 L52,58 Z", p.solid(rim))             # the centre mark


@glyph("colonies", "lab", "Plate with colonies", 28, 28, "equipment", aliases=("agar plate", "colony", "petri dish "
                                                                              "from above", "cfu"))
def _colonies(p):
    p.space(120, 120)
    p.circ(60, 60, 56, p.solid(S.mix(p.color, p.st.bg, .5)))
    p.circ(60, 60, 49, p.solid(p.p.get("liquid") or S.mix(_c(p, "highlight"), p.st.bg, .6)))
    col = _c(p, "pathogen")
    for x, y, r in ((40, 40, 6), (64, 32, 4.5), (82, 50, 6.5), (70, 70, 5), (44, 66, 5), (56, 88, 6), (86, 80, 4.5),
                    (30, 54, 4), (60, 52, 4)):
        p.circ(x, y, r, p.solid(col))


@glyph("objective", "lab", "Objective lens", 16, 26, "equipment", aliases=("two-photon", "imaging window", "lens",
                                                                         "live imaging"))
def _objective(p):
    p.space(80, 130)
    p.path("M10,4 L70,4 L70,52 L10,52 Z", p.solid(kind="linear"))
    p.path("M14,52 L66,52 L58,86 L22,86 Z", p.solid(p.tone(-.12), kind="linear"))
    p.path("M24,86 L56,86 L52,100 L28,100 Z", p.solid(p.tone(.25), kind="linear"))
    p.stroke("M10,18 L70,18 M10,26 L70,26", S.darker(p.color, .3) if p.st.fill != "none" else p.st.ink, w=_thin(p, .6))
    p.path("M30,100 L50,100 L40,128 Z", p.fill_only(S.mix(_c(p, "accent_2"), p.st.bg, .45)))


@glyph("camera", "lab", "Camera", 28, 20, "equipment", aliases=("video", "behaviour tracking", "recording",
                                                              "photograph"))
def _camera(p):
    p.space(140, 100)
    p.path("M48,8 L92,8 L100,22 L40,22 Z", p.solid(p.tone(-.1)))
    p.path("M12,22 L128,22 C134,22 138,26 138,32 L138,84 C138,90 134,94 128,94 L12,94 C6,94 2,90 2,84 L2,32 "
           "C2,26 6,22 12,22 Z", p.solid(kind="linear"))
    p.circ(70, 58, 27, p.solid(p.tone(-.2)))
    p.circ(70, 58, 18, p.solid(S.mix(_c(p, "accent_2"), p.st.bg, .35)))
    p.dot(118, 36, 4, _c(p, "accent"))


@glyph("plate_3d", "lab", "Well plate (angled)", 40, 22, "equipment", aliases=("96-well plate", "384-well plate",
                                                                           "microplate", "screening plate",
                                                                           "multiwell plate"))
def _plate3d(p):
    # pose: "tilt": true (turned a little, as a plate lying on the bench is drawn), "colors": a list (the wells
    # in blocks of these colours, left to right)
    if _lab_plate_posed(p):
        return
    p.space(200, 110)
    p.path("M36,14 L196,14 L164,84 L4,84 Z", p.solid(S.mix(p.color, p.st.bg, .45), kind="linear"))
    p.path("M4,84 L164,84 L164,98 L4,98 Z", p.solid(p.tone(-.05), kind="linear"))
    p.path("M164,84 L196,14 L196,28 L164,98 Z", p.solid(p.tone(-.18), kind="linear"))
    liq = p.p.get("liquid") or _c(p, "liquid")
    for r in range(4):
        for c in range(8):
            x = 44 + c * 18.5 - r * 7.6
            y = 26 + r * 16
            col = _c(p, "accent") if (r, c) in ((1, 2), (2, 5), (0, 6)) else liq
            p.out.append(f'<ellipse cx="{f(p.X(x))}" cy="{f(p.Y(y))}" rx="{f(p.sx(6))}" ry="{f(p.sy(4.4))}" '
                         f'fill="{col if p.st.fill != "none" else p.st.bg}" stroke="{S.darker(p.color, .3)}" '
                         f'stroke-width="{f(_thin(p, .5))}"/>')


@glyph("column", "lab", "Chromatography column", 9, 40, "equipment", aliases=("chromatography", "purification column",
                                                                           "size exclusion", "affinity column",
                                                                           "fplc", "hplc"))
def _column(p):
    # pose: "resin" the bed's colour, "cap" the colour of the cap and the tip, "band" a colour, or false for none;
    # "tall": true (a long slim column with a stopper), "tip": the tip's colour
    if _on(p.p.get("tall")):
        _lab_column_tall(p)
        return
    p.space(45, 200)
    capped = isinstance(p.p.get("cap"), str) and p.p.get("cap")
    cap = _pose_col(p, "cap", _c(p, "accent_2"))
    bed = S.mix(p.p.get("liquid") or _c(p, "ligand"), p.st.bg, .45)
    if isinstance(p.p.get("resin"), str) and p.p.get("resin"):
        bed = S.mix(_pose_col(p, "resin", bed), p.st.bg, .2)
    band = p.p.get("band", True)
    p.path("M8,4 L37,4 L37,24 L8,24 Z", p.solid(cap, kind="linear"))
    p.path("M13,24 L32,24 L32,168 L13,168 Z", p.solid(S.mix(p.color, p.st.bg, .7), kind="linear"))
    p.path("M14,60 L31,60 L31,167 L14,167 Z", p.fill_only(bed))
    if _on(band):
        p.path("M14,96 L31,96 L31,112 L14,112 Z", p.fill_only(_pose_col(p, "band", _c(p, "accent"))))
    p.path("M13,168 L32,168 L26,184 L26,196 L19,196 L19,184 Z",
           p.solid(_pose_col(p, "tip", cap if capped else p.tone(-.1)), kind="linear"))


@glyph("infusion_bag", "lab", "Infusion bag", 16, 34, "equipment", aliases=("iv bag", "infusion", "transfusion",
                                                                          "cell product", "blood bag"))
def _infusion(p):
    """A bag for infusion on its hanger. Drawn large: the sealed top with its hanging hole, the printed label, the
    graduations, the liquid's level, the ports, the drip chamber with a falling drop, the roller clamp on the line.
    pose: "style": "flat" (a plain flat bag with a hanger, marks, a port and a drip chamber), "liquid" a colour;
    "colors": {"bag", "ligand" (what it holds), "label", "tubing"}."""
    if _lab_is(p, "style", "flat", "plain"):
        _lab_infusion_flat(p)
        return
    p.space(80, 170)
    line = p.part("tubing", S.darker(p.color, .32) if p.st.fill != "none" else p.st.ink)
    bag = p.part("bag", S.mix(p.color, p.st.bg, .7))
    liq = p.p.get("liquid") or S.mix(_c(p, "ligand"), p.st.bg, .3)
    shape = ("M14,28 L66,28 C72,28 74,32 74,38 L74,108 C74,118 66,122 58,122 L22,122 C14,122 6,118 6,108 L6,38 "
             "C6,32 8,28 14,28 Z")
    if not _o_rich(p):
        p.stroke("M40,4 C30,4 30,18 40,18 C50,18 50,4 40,4 M40,18 L40,28", line, w=max(.5, p.st.line))
        p.path(shape, p.solid(bag, kind="linear"))
        p.path("M8,62 L72,62 L72,108 C72,116 66,120 58,120 L22,120 C14,120 8,116 8,108 Z", p.fill_only(liq))
        p.stroke("M40,122 L40,150 M34,150 L46,150 M40,150 L40,168", line, w=max(.5, p.st.line))
        return
    label = p.part("label", S.mix(p.color, p.st.bg, .88))
    w = _thin(p, 1.2)
    p.stroke("M40,4 C31,4 31,17 40,17 C49,17 49,4 40,4", line, w=w)               # the hanger
    p.stroke("M40,17 L40,24", line, w=w)
    p.path(shape, p.solid(bag))
    _level_fill(p, shape, 56, p.solid(liq))
    _o_lit(p, "M7,56 L73,56 L73,58.4 L7,58.4 Z", liq, .07)
    p.path("M8,28.6 L72,28.6 L72,38 L8,38 Z", p.fill_only(S.tone(bag, -.04)))     # the sealed top
    p.circ(40, 33, 3, p.fill_only(p.st.bg))
    _o_lit(p, "M11,42 L15,42 L15,110 C15,113 16,115 18,117 L14,117 C12,115 11,112 11,108 Z", bag, .05)
    p.rect(22, 66, 36, 34, 2, p.solid(label))                                      # the label
    p.rect(22, 66, 36, 7, 2, p.solid(S.mix(_c(p, "accent_2"), p.st.bg, .25)))
    _o_line(p, "M26,79 L52,79 M26,84 L48,84 M26,89 L54,89 M26,94 L44,94", label, .45)
    _lab_ticks(p, 72.4, tuple(range(44, 116, 8)), bag, long=5)
    _outline(p, shape, bag)
    p.rect(30, 121, 7, 9, 1, p.solid(S.tone(bag, -.08)))                           # the ports
    p.rect(44, 121, 7, 7, 1, p.solid(S.tone(bag, -.08)))
    p.rect(43, 127, 9, 5, 1.2, p.solid(_c(p, "accent")))
    p.stroke("M33.5,130 L33.5,137", line, w=w)
    ch = "M28,137 L39,137 L39,154 C39,157 37,158 33.5,158 C30,158 28,157 28,154 Z"  # the drip chamber
    p.path(ch, p.solid(S.mix(bag, p.st.bg, .3)))
    _level_fill(p, ch, 151, p.solid(liq))
    _outline(p, ch, bag)
    p.path("M33.5,141 C34.6,142.6 35,143.6 35,144.4 C35,145.4 34.3,146 33.5,146 C32.7,146 32,145.4 32,144.4 "
           "C32,143.6 32.4,142.6 33.5,141 Z", p.fill_only(liq))                      # a falling drop
    p.stroke("M33.5,158 L33.5,169", line, w=w)
    p.rect(29.5, 162, 8, 5, 1.4, p.solid(S.tone(bag, -.14)))                        # the roller clamp


@glyph("sorter", "lab", "Cell sorter", 34, 30, "equipment", aliases=("facs sorting", "cell sorting", "sorting",
                                                                   "fluorescence-activated cell sorting"))
def _sorter(p):
    # pose: "view": "side" (a nozzle, a stream of drops through a laser, two angled tubes), "colors": [c1, c2]
    if _lab_is(p, "view", "side", "stream", "nozzle"):
        _lab_sorter_side(p)
        return
    p.space(170, 150)
    ink = S.darker(p.color, .45) if p.st.fill != "none" else p.st.ink
    p.path("M66,4 L104,4 L96,34 L74,34 Z", p.solid(p.tone(-.2)))
    p.stroke("M40,48 L130,48", _c(p, "accent"), w=max(.5, p.st.line))
    for y in (42, 56, 68):
        p.dot(85, y, 3.2, ink)
    p.path("M36,62 L46,62 L46,100 L36,100 Z", p.solid())
    p.path("M124,62 L134,62 L134,100 L124,100 Z", p.solid())
    for (x0, x1), col in (((80, 40), _c(p, "accent_2")), ((85, 85), p.st.muted), ((90, 130), _c(p, "accent"))):
        for t in (.3, .55, .8):
            p.dot(x0 + (x1 - x0) * t, 72 + (118 - 72) * t, 3, col)
    for x, col in ((40, _c(p, "accent_2")), (130, _c(p, "accent"))):
        p.path(f"M{x - 13},118 L{x + 13},118 L{x + 13},136 C{x + 13},150 {x - 13},150 {x - 13},136 Z",
               p.solid(S.mix(p.color, p.st.bg, .6)))
        p.dot(x - 4, 138, 3, col)
        p.dot(x + 5, 134, 3, col)


@glyph("speaker", "lab", "Sound stimulus", 20, 18, "equipment", aliases=("tone", "auditory cue", "sound", "audio"))
def _speaker(p):
    p.space(110, 100)
    ink = S.darker(p.color, .5) if p.st.fill != "none" else p.st.ink
    p.path("M8,36 L30,36 L56,14 L56,86 L30,64 L8,64 Z", p.solid(p.tone(-.3)))
    p.stroke("M68,36 C76,44 76,56 68,64 M80,26 C94,40 94,60 80,74 M92,16 C112,36 112,64 92,84", ink,
             w=max(.6, p.st.line * 1.2))


@glyph("house", "lab", "House", 24, 22, "equipment", aliases=("home", "household", "community"))
def _house(p):
    p.space(120, 110)
    p.path("M20,50 L100,50 L100,104 L20,104 Z", p.solid(S.mix(p.color, p.st.bg, .45)))
    p.path("M6,54 L60,8 L114,54 L104,54 L60,20 L16,54 Z", p.solid(p.tone(-.25)))
    p.path("M50,70 L70,70 L70,104 L50,104 Z", p.solid(p.tone(-.1)))


@glyph("building", "lab", "Building", 22, 24, "equipment", aliases=("workplace", "office", "work", "factory",
                                                                  "institute", "school", "city"))
def _building(p):
    p.space(110, 120)
    wall, dark, pane = S.mix(p.color, p.st.bg, .45), p.tone(-.25), S.mix(p.color, p.st.bg, .88)
    p.path("M10,112 L10,44 L58,44 L58,112 Z", p.solid(wall))
    p.path("M58,112 L58,12 L100,12 L100,112 Z", p.solid(S.mix(p.color, p.st.bg, .3)))
    p.path("M4,112 L106,112 L106,118 L4,118 Z", p.solid(dark))
    for x, y in [(18, 54), (36, 54), (18, 72), (36, 72), (18, 90), (66, 22), (82, 22), (66, 40), (82, 40),
                 (66, 58), (82, 58), (66, 76), (82, 76)]:
        p.path(f"M{x},{y} L{x + 10},{y} L{x + 10},{y + 10} L{x},{y + 10} Z", p.solid(pane))
    p.path("M72,94 L86,94 L86,112 L72,112 Z", p.solid(dark))


@glyph("hospital", "lab", "Hospital", 24, 22, "equipment", aliases=("clinic", "ward", "health centre", "icu"))
def _hospital(p):
    p.space(120, 110)
    wall, dark, pane = S.mix(p.color, p.st.bg, .45), p.tone(-.25), S.mix(p.color, p.st.bg, .88)
    p.path("M8,104 L8,48 L40,48 L40,104 Z M80,104 L80,48 L112,48 L112,104 Z", p.solid(wall))
    p.path("M40,104 L40,14 L80,14 L80,104 Z", p.solid(S.mix(p.color, p.st.bg, .3)))
    p.path("M2,104 L118,104 L118,110 L2,110 Z", p.solid(dark))
    p.path("M55,24 L65,24 L65,33 L74,33 L74,43 L65,43 L65,52 L55,52 L55,43 L46,43 L46,33 L55,33 Z",
           p.solid(_c(p, "inhibit")))
    for x, y in [(16, 58), (16, 78), (94, 58), (94, 78)]:
        p.path(f"M{x},{y} L{x + 10},{y} L{x + 10},{y + 10} L{x},{y + 10} Z", p.solid(pane))
    p.path("M52,78 L68,78 L68,104 L52,104 Z", p.solid(dark))


@glyph("train", "lab", "Train", 20, 24, "equipment", aliases=("transport", "commute", "railway", "metro", "bus"))
def _train(p):
    p.space(100, 120)
    body, dark, pane = S.mix(p.color, p.st.bg, .4), p.tone(-.25), S.mix(p.color, p.st.bg, .88)
    p.path("M22,6 L78,6 C88,6 92,12 92,22 L92,84 C92,92 86,96 78,96 L22,96 C14,96 8,92 8,84 L8,22 C8,12 12,6 22,6 Z",
           p.solid(body))
    p.path("M20,22 L80,22 L80,54 L20,54 Z", p.solid(pane))
    p.path("M38,10 L62,10 L62,15 L38,15 Z", p.solid(dark))
    p.dot(26, 76, 6, pane)
    p.dot(74, 76, 6, pane)
    p.path("M24,96 L12,116 L22,116 L34,96 Z M76,96 L88,116 L78,116 L66,96 Z", p.solid(dark))


@glyph("phone", "lab", "Phone", 12, 22, "equipment", aliases=("smartphone", "app", "mobile", "wearable"))
def _phone(p):
    p.space(60, 110)
    p.path("M12,4 L48,4 C54,4 56,8 56,12 L56,98 C56,104 52,106 48,106 L12,106 C8,106 4,104 4,98 L4,12 C4,8 6,4 12,4 Z",
           p.solid(p.tone(-.35)))
    p.path("M10,16 L50,16 L50,90 L10,90 Z", p.solid(S.mix(_c(p, "accent_2"), p.st.bg, .55)))
    p.dot(30, 98, 3, S.mix(p.color, p.st.bg, .5))


@glyph("pills", "lab", "Compound library", 26, 20, "drug", aliases=("drug library", "compounds", "capsules", "tablets",
                                                                  "small-molecule library", "pill"))
def _pills(p):
    p.space(130, 100)

    def cap(x, y, a, c1, c2):
        r = math.radians(a)
        ux, uy = math.cos(r) * 22, math.sin(r) * 22
        edge = S.darker(c1, .3) if p.st.fill != "none" else p.st.ink
        for (xa, ya, xb, yb), c in (((x - ux, y - uy, x + ux, y + uy), None), ((x - ux, y - uy, x, y), c1),
                                    ((x, y, x + ux, y + uy), c2)):
            if c is None:
                wo = p.sx(19) + 2 * max(p.st.stroke, .4)
                p.out.append(f'<path d="{p.d(f"M{xa:.1f},{ya:.1f} L{xb:.1f},{yb:.1f}")}" stroke="{edge}" '
                             f'stroke-width="{f(wo)}" stroke-linecap="round" fill="none"/>')
            else:
                cap_ = "round" if c is c1 else "butt"
                p.out.append(f'<path d="{p.d(f"M{xa:.1f},{ya:.1f} L{xb:.1f},{yb:.1f}")}" stroke="{c}" '
                             f'stroke-width="{f(p.sx(19))}" stroke-linecap="{cap_}" fill="none"/>')
        p.out.append(f'<circle cx="{f(p.X(x + ux))}" cy="{f(p.Y(y + uy))}" r="{f(p.sx(9.5))}" fill="{c2}"/>')
    white = p.st.bg if p.st.fill == "none" else S.lighter(p.color, .8)
    c = p.color if p.st.fill != "none" else p.st.bg
    cap(38, 34, 20, c, white)
    cap(92, 40, -35, _c(p, "accent_2") if p.st.fill != "none" else p.st.bg, white)
    cap(60, 74, 5, _c(p, "highlight") if p.st.fill != "none" else p.st.bg, white)


@glyph("transwell", "lab", "Transwell insert", 30, 30, "equipment", aliases=("insert", "boyden chamber", "migration assay"))
def _transwell(p):
    """An insert hanging in a well, cut through. Drawn large: the insert's flanges on the well's rim, the porous
    membrane with cells on top and a few that have crossed to its underside, the medium in both chambers with its
    meniscus. pose "colors": {"well", "insert", "membrane", "cells", "liquid"}."""
    well = p.part("well", S.mix(p.color, p.st.bg, .6))
    insert = p.part("insert", S.mix(p.color, p.st.bg, .4))
    liq = _lab_liquid(p)
    memb = p.part("membrane", S.darker(p.color, .4) if p.st.fill != "none" else p.st.ink)
    if not _o_rich(p):
        p.path("M6,30 L94,30 L94,96 L6,96 Z", p.paint(well, kind="linear"))
        p.path("M7,56 L93,56 L93,95 L7,95 Z", p.paint(liq, kind="linear"))
        p.path("M20,6 L80,6 L80,66 L20,66 Z", p.paint(insert, kind="linear"))
        p.stroke("M20,66 L80,66", memb, w=p.st.line * 1.4, dash="1.5 1.5")
        return
    cells = _c(p, "cell")
    wl = "M6,28 L94,28 L94,92 C94,95 92,97 89,97 L11,97 C8,97 6,95 6,92 Z"
    p.path(wl, p.solid(well))
    _level_fill(p, wl, 52, p.solid(liq))
    _lab_surface(p, 6.6, 93.4, 51, -1.6, liq)
    _o_lit(p, "M9,30 L12,30 L12,92 C12,93 12.6,94 13.4,94.6 L10.6,94.6 C9.6,94 9,93 9,92 Z", well, .06)
    _outline(p, wl, well)
    p.path("M2,26 L98,26 L98,30 L2,30 Z", p.solid(S.tone(well, -.05)))           # the well's rim
    ins = "M22,14 L78,14 L78,70 L22,70 Z"
    p.path(ins, p.solid(S.mix(insert, p.st.bg, .35)))
    _level_fill(p, ins, 38, p.solid(S.tone(liq, .02)))
    _lab_surface(p, 22.6, 77.4, 37, -1.4, liq)
    _outline(p, ins, insert)
    p.path("M12,10 L30,10 L30,16 L22,16 L22,70 L20,70 L20,16 L12,16 Z", p.solid(insert))   # the insert's walls
    p.path("M88,10 L70,10 L70,16 L78,16 L78,70 L80,70 L80,16 L88,16 Z", p.solid(insert))   # and flanges
    p.rect(20, 69, 60, 3, .4, p.solid(memb))                                         # the membrane
    if p.st.fill != "none":
        p.stroke(" ".join(f"M{x},69.4 L{x},71.6" for x in range(23, 79, 4)), S.mix(memb, p.st.bg, .6),
                 w=_thin(p, .6))                                                     # its pores
    for x in range(26, 78, 7):                                                       # cells on the membrane
        p.ell(x, 66.2, 3.4, 2.8, p.solid(cells))
        p.dot(x, 66.2, 1.1, S.tone(cells, -.2))
    for x in (33, 54, 68):                                                           # and some that crossed
        p.ell(x, 74.6, 3, 2.4, p.solid(cells))
        p.dot(x, 74.6, 1, S.tone(cells, -.2))


@glyph("mass_spec", "lab", "Mass spectrometer", 44, 28, "equipment", aliases=("mass spectrometry", "ms", "lc-ms", "proteomics"))
def _ms(p):
    """A mass spectrometer. Drawn large: the ion source at its front with the spray needle and the line feeding it,
    a display showing a spectrum, the status lights and the vents. pose "colors": {"body", "source", "screen",
    "accent"}."""
    body = p.part("body", p.color)
    acc = _c(p, "accent")
    if not _o_rich(p):
        p.rect(2, 30, 96, 66, 6, p.paint(body))
        p.rect(8, 8, 26, 26, 3, p.paint(p.part("source", p.tone(.15))))
        p.stroke("M40,56 C52,40 66,40 78,56", acc, w=p.st.line * 1.4)
        p.circ(82, 60, 4, p.paint(acc))
        return
    p.space(157, 100)
    src = p.part("source", S.tone(body, .06))
    screen = p.part("screen", S.mix(p.st.color("accent_2"), p.st.bg, .4))
    ink = S.darker(p.color, .35) if p.st.fill != "none" else p.st.ink
    for x in (40, 136):
        p.rect(x, 94, 12, 4, 1, p.solid(S.tone(body, -.16)))
    p.rect(30, 22, 124, 73, 6, p.solid(body))                                         # the main body
    _o_lit(p, "M34,25 L150,25 L150,28 L34,28 Z", body, .06)
    _o_lit(p, "M148,30 L151,30 L151,90 C151,91.6 150,92 148.6,92 L148,92 Z", body, -.06)
    p.stroke("M2,6 C14,6 16,20 20,36", ink, w=_thin(p, 1))                              # the line to the source
    p.rect(8, 34, 28, 40, 4, p.solid(src))                                              # the ion source
    p.rect(12, 40, 16, 12, 2, p.solid(S.mix(p.color, p.st.bg, .75)))                    # its window, the needle
    p.stroke("M20,36 L20,47", ink, w=_thin(p, .8))
    p.path("M20,47 L26,45 L26,49 Z", p.fill_only(S.mix(_lab_liquid(p), p.st.bg, .2)))
    p.rect(12, 58, 16, 4, 1, p.solid(S.tone(src, -.1)))
    p.rect(12, 65, 16, 4, 1, p.solid(S.tone(src, -.1)))
    p.rect(46, 30, 62, 38, 3, p.solid(screen))                                          # the display
    base = 62
    d = ""
    for x, h in ((52, 6), (57, 14), (61, 4), (66, 24), (71, 9), (76, 18), (80, 5), (85, 28), (90, 11), (95, 7),
                 (100, 16)):
        d += f"M{x},{base} L{x},{base - h} "
    p.stroke(d, acc, w=_thin(p, 1.4))
    _o_line(p, f"M50,{base} L104,{base}", screen, .5)
    for i, c in enumerate((acc, S.tone(body, .08), S.tone(body, .08))):                 # the status lights
        p.circ(122 + i * 9, 38, 2.6, p.solid(c))
    _o_line(p, " ".join(f"M116,{y} L146,{y}" for y in range(56, 86, 5)), body, .6)      # the vents


@glyph("computer", "lab", "Computer", 34, 28, "equipment", aliases=("analysis", "software", "laptop", "model", "ai"))
def _computer(p):
    p.rect(4, 4, 92, 64, 6)
    p.rect(10, 10, 80, 52, 3, f'fill="{S.mix(_c(p, "accent_2"), p.st.bg, .55)}"')
    p.path("M40,68 L60,68 L64,86 L36,86 Z")
    p.rect(24, 86, 52, 8, 3)


def _arc_pts(cx, cy, r, a0, a1, n=18):
    """Points along a circle's arc from angle a0 to a1 (radians, y down) as "x,y" strings: paths here are scaled
    point by point, so arcs are drawn as short straight steps."""
    return [f"{cx + r * math.cos(a0 + (a1 - a0) * k / n):.1f},{cy + r * math.sin(a0 + (a1 - a0) * k / n):.1f}"
            for k in range(n + 1)]


def _band(cx, cy, r0, r1, a0, a1, n=18):
    """A closed band between radii r0 < r1 from angle a0 to a1."""
    return "M" + " L".join(_arc_pts(cx, cy, r1, a0, a1, n) + _arc_pts(cx, cy, r0, a1, a0, n)) + " Z"


def _steel_blade(p, pts, w0, w1, paint):
    """A tapering steel shape from pts[0] (w0 wide) to pts[-1] (w1 wide), along a polyline."""
    n = len(pts) - 1
    left, right = [], []
    for i, (x, y) in enumerate(pts):
        xa, ya = pts[max(i - 1, 0)]
        xb, yb = pts[min(i + 1, n)]
        dx, dy = xb - xa, yb - ya
        d = math.hypot(dx, dy) or 1
        hw = (w0 + (w1 - w0) * i / n) / 2
        left.append((x - dy / d * hw, y + dx / d * hw))
        right.append((x + dy / d * hw, y - dx / d * hw))
    p.path("M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in left + right[::-1]) + " Z", paint)


def _annulus(cx, cy, r, t):
    """A ring (an annulus) as one path, drawn even-odd."""
    full = 2 * math.pi
    return ("M" + " L".join(_arc_pts(cx, cy, r, 0, full, 36)) + " Z M" +
            " L".join(_arc_pts(cx, cy, r - t, full, 0, 36)) + " Z")


@glyph("scissors", "lab", "Scissors", 24, 20, "equipment", aliases=("dissection", "harvest", "cut"))
def _scissors(p):
    """Fine dissecting scissors, a little open. Drawn large: the bevel along each blade, the pivot screw with its
    slot and the light on the finger rings. pose "colors": {"blades", "handles"}."""
    p.space(120, 100)
    steel = p.part("blades", p.nat("#C3CAD2") if p.natural else S.mix(p.color, p.st.bg, .3))
    hand = p.part("handles", S.tone(steel, -.08))
    rich = _o_rich(p)
    eo = ' fill-rule="evenodd"'
    for cy, tip, sgn in ((76, (118, 40), -1), (24, (118, 60), 1)):
        p.path(_annulus(18, cy, 15, 5.5), p.solid(hand) + eo)
        if rich:
            a0 = -2.4 if sgn < 0 else .8
            _o_lit(p, _band(18, cy, 10.6, 13.2, a0, a0 + 1.3, 8),
                   hand, .08)
        _steel_blade(p, [(29, cy + sgn * 8), (44, 50 - sgn * 9), (62, 50)], 5, 7, p.solid(hand))
        _steel_blade(p, [(56, 50 - sgn * 3), (62, 50), tip], 8, 1.2, p.solid(steel))
        if rich:
            mx, my = 62, 50
            p.stroke(f"M{mx + 4},{my - sgn * 1.2} L{tip[0] - 4},{tip[1] - sgn * .3}",
                     S.tone(steel, .08) if p.st.fill != "none" else p.st.bg, w=_thin(p, 1.2))
    p.circ(62, 50, 4.6 if rich else 3.6, p.solid(S.tone(steel, -.12)))
    if rich:
        _o_line(p, "M59.4,52.6 L64.6,47.4", steel, .7)


@glyph("clock", "lab", "Timer", 18, 18, "equipment", aliases=("time", "timepoint", "wait", "incubation"))
def _clock(p):
    """A stopwatch. Drawn large: the case with its crown and side button, the minute marks, the hands with a thin
    second hand and the small dial. pose "colors": {"body", "face", "hands", "ticks"}."""
    body = p.part("body", p.color)
    face = p.part("face", S.mix(p.color, p.st.bg, .78))
    hands = p.part("hands", S.darker(p.color, .5) if p.st.fill != "none" else p.st.ink)
    ticks = p.part("ticks", S.darker(p.color, .3) if p.st.fill != "none" else p.st.ink)
    p.space(100, 100)
    rich = _o_rich(p)
    p.rect(44, 2, 12, 8, 2, p.solid(S.tone(body, -.08)))                                  # the crown
    p.rect(47, 9, 6, 6, 1, p.solid(S.tone(body, -.12)))
    if rich:
        p.path("M77,19 L83,13 L89,19 L83,25 Z", p.solid(S.tone(body, -.08)))             # the side button
    p.circ(50, 56, 42, p.solid(body))
    p.circ(50, 56, 35, p.solid(face))
    if rich:
        _o_lit(p, _band(50, 56, 37.5, 40.5, -2.5, -.6), body, .07)
        d = ""
        for k in range(60):
            a = k * math.pi / 30
            r0 = 29 if k % 5 == 0 else 31.6
            d += (f"M{50 + r0 * math.sin(a):.1f},{56 - r0 * math.cos(a):.1f} "
                  f"L{50 + 33.4 * math.sin(a):.1f},{56 - 33.4 * math.cos(a):.1f} ")
        p.stroke(d, ticks, w=_thin(p, .5))
        p.stroke(" ".join(f"M{50 + 28.4 * math.sin(k * math.pi / 6):.1f},{56 - 28.4 * math.cos(k * math.pi / 6):.1f} "
                          f"L{50 + 33.4 * math.sin(k * math.pi / 6):.1f},{56 - 33.4 * math.cos(k * math.pi / 6):.1f}"
                          for k in range(12)), ticks, w=_thin(p, 1.2))
        p.circ(50, 70, 7, p.solid(S.tone(face, -.04)))                                   # the small dial
        _o_line(p, "M50,70 L53.6,65.6", face, .6)
    else:
        p.stroke("M50,25 L50,30 M81,56 L76,56 M50,87 L50,82 M19,56 L24,56", ticks, w=_thin(p, 1))
    p.stroke("M50,56 L50,31 M50,56 L68,64", hands, w=max(.6, p.sx(3.2)) if rich else _thin(p, 1.6))
    if rich:
        p.stroke("M50,62 L34,31", _c(p, "accent"), w=_thin(p, .7))                         # the second hand
    p.circ(50, 56, 3.2, p.solid(hands))


@glyph("electrode", "lab", "Electrode", 12, 36, "equipment", aliases=("patch clamp", "recording", "electrophysiology"))
def _electrode(p):
    """A glass recording electrode. Drawn large: the holder with its port and cable, the glass drawn out to a fine
    tip, the solution filling it and the silver wire down its middle. pose "colors": {"glass", "wire", "liquid",
    "holder"}."""
    glass = _lab_glass(p, .55)
    wire = p.part("wire", _c(p, "accent"))
    if not _o_rich(p):
        p.path("M30,2 L70,2 L70,50 L52,98 L48,98 L30,50 Z", p.paint(glass, kind="linear"))
        p.stroke("M50,10 L50,94", wire, w=max(.4, p.st.line * .8))
        return
    p.space(34, 100)
    holder = p.part("holder", p.color)
    liq = _lab_liquid(p)
    ink = S.darker(p.color, .35) if p.st.fill != "none" else p.st.ink
    p.stroke("M17,2 C17,6 12,6 12,10", ink, w=_thin(p, 1.1))                              # the cable
    p.rect(8, 9, 18, 24, 2.4, p.solid(holder))                                             # the holder
    _o_lit(p, "M10,11 L13,11 L13,31 L10,31 Z", holder, .07)
    p.rect(24, 16, 7, 4, 1, p.solid(S.tone(holder, -.1)))                                  # its suction port
    p.rect(7, 28, 20, 5, 1.2, p.solid(S.tone(holder, -.08)))                               # the cap that grips
    gl = "M11,33 L23,33 L23,52 L17.6,97.6 C17.4,98.6 16.6,98.6 16.4,97.6 L11,52 Z"
    p.path(gl, p.solid(glass))
    _level_fill(p, gl, 44, p.solid(S.mix(liq, glass, .3)))
    _lab_surface(p, 11.4, 22.6, 43.4, 1, liq)
    _o_lit(p, "M12.8,34 L14.4,34 L14.4,52 L16.6,86 L16,86 L12.8,52 Z", glass, .06)
    p.stroke("M17,26 L17,70", S.mix(wire, p.st.bg, .2) if p.st.fill != "none" else p.st.ink, w=_thin(p, .9))
    p.stroke("M17,62 L17,70", S.tone(wire, -.15) if p.st.fill != "none" else p.st.ink, w=_thin(p, 1.2))
    _outline(p, gl, glass)


@glyph("light", "lab", "Light stimulus", 18, 24, "highlight", aliases=("optogenetics", "laser", "illumination", "uv"))
def _light(p):
    p.path("M56,2 L20,56 L46,56 L36,98 L82,38 L54,38 L66,2 Z")


# ---- capped and open vessels, culture devices and samples, as workflow figures draw them
_CAP = "#E8833A"


def _on(v):
    """A pose switch: on unless it is false, 0, empty or says no."""
    return v not in (False, 0, None, "") and str(v).lower() not in ("false", "none", "no", "off", "0")


def _pose_col(p, key, default, true=None):
    """The colour a pose key names (a hex, a colour name, a role); `true` where it is only switched on; else the
    default."""
    v = p.p.get(key)
    if isinstance(v, str) and v and _on(v) and v.lower() not in ("true", "yes", "on"):
        return S.resolve_color(v, p.st, "neutral")
    own = p.part(key, None)             # or under "colors", like any part
    if own:
        return own
    return true if (true and _on(v)) else default


def _turned(p, angle, shrink=1.0):
    """The transform that turns a drawing by angle degrees about the middle of the element's box, drawn a little
    smaller so that its corners stay inside the box."""
    cx, cy = p.x0 + p.w / 2, p.y0 + p.h / 2
    tr = f"rotate({f(angle)} {f(cx)} {f(cy)})"
    if shrink != 1:
        tr += f" translate({f(cx * (1 - shrink))} {f(cy * (1 - shrink))}) scale({f(shrink)})"
    return tr


def _level_fill(p, vessel, y, paint, tr=None):
    """What a vessel holds: all that lies inside its outline (a unit path, turned by tr) below the height y, so the
    surface is level however the vessel leans."""
    cid = p.doc.uid("lv")
    t = f' transform="{tr}"' if tr else ""
    p.doc.defs[cid] = f'<clipPath id="{cid}"><path d="{p.d(vessel)}"{t}/></clipPath>'
    p.out.append(f'<rect x="{f(p.x0 - p.w)}" y="{f(p.Y(y))}" width="{f(p.w * 3)}" height="{f(p.h * 2)}" '
                 f'clip-path="url(#{cid})" {paint}/>')


def _outline(p, d, color=None):
    """A shape's outline once more, over what was drawn inside it (nothing in a style without outlines)."""
    paint = re.sub(r'fill="[^"]*"( fill-opacity="[^"]*")?', 'fill="none"', p.solid(color or p.color))
    if "stroke=" in paint:
        p.out.append(f'<path d="{p.d(d)}" {paint}/>')


def _unit(v, default):
    """A pose number between 0 and 1."""
    try:
        return max(0.0, min(1.0, float(v)))
    except (TypeError, ValueError):
        return default


@glyph("shake_flask", "lab", "Shake flask (capped, with medium)", 26, 32, "equipment",
       aliases=("capped flask", "capped erlenmeyer", "suspension culture", "shaker flask", "expression culture",
                "flask with cap", "cell suspension"))
def _shake_flask(p):
    # a conical flask with a screw cap and medium in it; its colour, if it is given one, is the medium's.
    # pose: "cap" a colour or false, "medium" a colour, "tilt" true: leaning, the medium level
    p.space(130, 160)
    body = "M51,24 L79,24 L79,58 L121,134 C127,145 121,153 111,153 L19,153 C9,153 3,145 9,134 L51,58 Z"
    glass = S.mix(_c(p, "equipment"), p.st.bg, .7)
    line = S.darker(_c(p, "equipment"), .34) if p.st.fill != "none" else p.st.ink
    med = _pose_col(p, "medium", p.nat("#F29CA6"))
    cap = _pose_col(p, "cap", _CAP)
    tr = _turned(p, 12, .9) if _on(p.p.get("tilt")) else None
    g0, g1 = (f'<g transform="{tr}">', "</g>") if tr else ("", "")
    p.out.append(g0)
    p.path(body, p.solid(glass, kind="linear"))
    p.out.append(g1)
    _level_fill(p, body, 106, p.solid(med, kind="linear"), tr)
    p.out.append(g0)
    _outline(p, body, glass)
    p.shade("M24,132 L48,88 L53,90 L31,134 Z", "#FFFFFF", .5)
    p.stroke("M76,72 L84,72 M82,84 L90,84 M89,96 L97,96", line, w=_thin(p, .6))
    if _on(p.p.get("cap", True)):
        p.path("M45,4 L85,4 C88,4 90,6 90,9 L90,28 L40,28 L40,9 C40,6 42,4 45,4 Z", p.solid(cap, kind="linear"))
        p.stroke("M50,9 L50,24 M60,9 L60,24 M70,9 L70,24 M80,9 L80,24",
                 S.darker(cap, .3) if p.st.fill != "none" else p.st.ink, w=_thin(p, .6))
    else:
        p.path("M47,18 L83,18 L83,26 L47,26 Z", p.solid(glass))
    p.out.append(g1)
    if p.p.get("shading"):                          # pose {"shading": "soft"}: drawn with volume
        _a7_soft(p, "flask")


@glyph("tube_round", "lab", "Open round-bottom tube", 12, 34, "equipment",
       aliases=("open tube", "uncapped tube", "open test tube", "glass tube open", "tube without cap"))
def _tube_round(p):
    # an uncapped glass tube; its colour, if it is given one, is the liquid's. pose: "liquid" a colour or false,
    # "level" 0-1, "beads" true or a colour: a settled layer of beads at the bottom
    p.space(60, 170)
    body = "M9,10 L9,126 C9,150 20,164 30,164 C40,164 51,150 51,126 L51,10 Z"
    ink = p.st.fill == "none"
    glass = S.mix(_c(p, "equipment"), p.st.bg, .78)
    liq = _pose_col(p, "liquid", p.color if not p.natural else _c(p, "liquid"))
    lv = _unit(p.p.get("level"), .45)
    p.path(body, p.solid(glass, kind="linear"))
    if lv > 0 and _on(p.p.get("liquid", True)):
        _level_fill(p, body, 160 - 136 * lv, p.solid(liq, kind="linear"))
    if _on(p.p.get("beads")):
        bead = _pose_col(p, "beads", _c(p, "neutral"))
        _level_fill(p, body, 124, p.solid(S.mix(bead, p.st.bg, .6)))
        for x, y in ((16, 132), (25, 131), (35, 132), (44, 131), (20, 141), (30, 140), (40, 141), (24, 150),
                     (35, 150), (30, 158)):
            p.dot(x, y, 3.3, p.st.ink if ink else S.darker(bead, .12))
    if p.p.get("shading"):                          # pose {"shading": "soft"}: drawn with volume
        _a7_soft(p, "tube")
    _outline(p, body, glass)
    p.ell(30, 10, 24, 6.5, p.solid(S.mix(_c(p, "equipment"), p.st.bg, .9)))


@glyph("tube_beads", "lab", "Open tube with beads", 12, 34, "equipment",
       aliases=("bead tube", "resin tube", "affinity beads", "beads in a tube", "pull-down", "bead slurry"))
def _tube_beads(p):
    # the open tube with a settled layer of beads and no liquid over it (its colour, if it is given one, is the
    # beads'); the same pose keys as tube_round
    own = None if p.natural else p.color
    p.p = dict({"beads": own or True, "liquid": False}, **p.p)
    _tube_round(p)


@glyph("well", "lab", "Culture well (side view)", 26, 20, "equipment",
       aliases=("single well", "culture well", "microwell", "static culture", "well with medium", "one well"))
def _well(p):
    # one well cut through, with medium; its colour, if it is given one, is the medium's. pose: "shape" "flat"
    # (default), "round" or "v" (a microwell that gathers the cells); "medium" a colour; "cells" true or a colour.
    # Drawn large: the plate's plastic cut through on either side, the medium's meniscus climbing the walls and a
    # light streak down the wall.
    p.space(130, 100)
    shape = str(p.p.get("shape") or "flat").lower()
    if shape.startswith("v") or shape in ("cone", "conical", "pyramid"):
        body, spots = "M14,14 L14,34 L57,92 L73,92 L116,34 L116,14 Z", ((58, 82), (72, 82), (65, 72), (65, 87))
    elif shape.startswith(("r", "u")):
        body = "M14,14 L14,48 C14,78 34,94 65,94 C96,94 116,78 116,48 L116,14 Z"
        spots = ((38, 78), (51, 85), (65, 88), (79, 85), (92, 78))
    else:
        body = "M14,14 L14,84 C14,90 18,94 24,94 L106,94 C112,94 116,90 116,84 L116,14 Z"
        spots = ((28, 87), (43, 87), (58, 87), (73, 87), (88, 87), (103, 87))
    glass = S.mix(_c(p, "equipment"), p.st.bg, .78)
    line = S.darker(_c(p, "equipment"), .34) if p.st.fill != "none" else p.st.ink
    med = _pose_col(p, "medium", p.color if not p.natural else _c(p, "liquid"))
    rich = _o_rich(p)
    if rich:                                                  # the plate's plastic either side of the well
        plastic = S.mix(_c(p, "equipment"), p.st.bg, .55)
        p.path("M2,14 L14,14 L14,98 L2,98 Z M116,14 L128,14 L128,98 L116,98 Z", p.solid(plastic))
    p.path(body, p.solid(glass, kind="linear"))
    _level_fill(p, body, 36, p.solid(med, kind="linear"))
    if rich:
        p.path("M14.6,36 L14.6,27 C16,31 19,35 24,36 Z M115.4,36 L115.4,27 C114,31 111,35 106,36 Z",
               p.fill_only(med))                              # the meniscus up the walls
        _lab_surface(p, 24, 106, 35.6, 0, med)
        _o_lit(p, "M20,16 L24,16 L24,30 L20,28 Z M20,40 L24,40 L24,80 L20,80 Z", glass, .06)
    if _on(p.p.get("cells")):
        cc = _pose_col(p, "cells", _c(p, "cell"))
        for x, y in spots:
            p.circ(x, y, 5.4, p.solid(cc))
            if rich:
                p.dot(x, y, 1.8, S.tone(cc, -.2))
    _outline(p, body, glass)
    p.stroke("M2,14 L14,14 M116,14 L128,14", line, w=max(.6, p.st.line * 1.2))


@glyph("shaker", "lab", "Orbital shaker", 34, 26, "equipment",
       aliases=("orbital shaker", "shaking platform", "plate shaker", "shaking culture", "rocker", "shaking"))
def _shaker(p):
    # a shaking platform with a plate on it (pose "load": "plate" or "flasks"; "medium" a colour)
    if p.p and _a7_view3d(p):                       # pose {"view": "3d"}: a shaded box seen at an angle
        return _a7_shaker(p)
    p.space(170, 130)
    line = S.darker(p.color, .4) if p.st.fill != "none" else p.st.ink
    liq = _pose_col(p, "medium", _c(p, "liquid"))
    glass = S.mix(p.color, p.st.bg, .7)
    if str(p.p.get("load") or "").lower().startswith("flask"):
        for c in (56, 114):
            p.path(f"M{c - 6},14 L{c + 6},14 L{c + 6},30 L{c + 23},60 L{c - 23},60 L{c - 6},30 Z", p.solid(glass))
            p.path(f"M{c - 15},46 L{c + 15},46 L{c + 23},60 L{c - 23},60 Z", p.solid(liq))
    else:
        p.path("M32,34 L138,34 L142,60 L28,60 Z", p.solid(glass, kind="linear"))
        for i in range(6):
            x = 44 + i * 16.4
            p.path(f"M{x - 6:.1f},35 L{x - 6:.1f},45 C{x - 6:.1f},54 {x + 6:.1f},54 {x + 6:.1f},45 L{x + 6:.1f},35 Z",
                   p.solid(liq))
    p.path("M8,60 L162,60 L162,70 L8,70 Z", p.solid(p.tone(.3), kind="linear"))
    p.path("M38,70 L50,70 L50,80 L38,80 Z M120,70 L132,70 L132,80 L120,80 Z", p.solid(p.tone(-.3)))
    p.path("M10,80 L160,80 C165,80 168,83 168,88 L168,118 C168,123 165,126 160,126 L10,126 C5,126 2,123 2,118 "
           "L2,88 C2,83 5,80 10,80 Z", p.solid(kind="linear"))
    p.path("M16,91 L58,91 L58,113 L16,113 Z", p.solid(S.mix(_c(p, "accent_2"), p.st.bg, .45)))
    p.circ(142, 102, 9, p.solid(p.tone(-.25)))
    p.dot(112, 102, 4, line)
    p.dot(94, 102, 4, line)
    p.stroke("M20,50 C13,44 13,30 20,24 M10,54 C1,45 1,29 10,20 M150,24 C157,30 157,44 150,50 "
             "M160,20 C169,29 169,45 160,54", line, w=_thin(p, .8))


@glyph("roller_culture", "lab", "Roller culture incubator", 36, 30, "equipment",
       aliases=("roller culture", "rotating bottle culture", "roller bottles", "rotating drum", "roller incubator",
                "ex utero culture device", "rotator", "rotating culture"))
def _roller_culture(p):
    # a cabinet with a turning drum that carries the culture bottles (seen end on), and its gas controller
    # beside it (pose "medium": the colour in the bottles)
    if p.p and _a7_view3d(p):                       # pose {"view": "3d"}: shaded boxes seen at an angle
        return _a7_ex_utero(p)
    p.space(180, 150)
    line = S.darker(p.color, .4) if p.st.fill != "none" else p.st.ink
    med = _pose_col(p, "medium", p.nat("#F29CA6") if p.natural else _c(p, "liquid"))
    p.stroke("M13,86 C13,56 22,46 32,46", line, w=max(.6, p.st.line * 1.2))
    p.path("M4,86 L24,86 L24,140 L4,140 Z", p.solid(p.tone(.25), kind="linear"))
    p.circ(14, 100, 5.5, p.solid(p.tone(-.25)))
    p.stroke("M9,116 L19,116 M9,124 L19,124", line, w=_thin(p, .7))
    p.path("M40,8 L170,8 C175,8 178,11 178,16 L178,132 C178,137 175,140 170,140 L40,140 C35,140 32,137 32,132 "
           "L32,16 C32,11 35,8 40,8 Z", p.solid(kind="linear"))
    p.path("M44,20 L166,20 L166,128 L44,128 Z", p.solid(S.mix(p.color, p.st.bg, .8)))
    p.circ(105, 74, 44, p.solid(S.mix(p.color, p.st.bg, .45)))
    for k in range(6):
        a = math.radians(30 + 60 * k)
        p.circ(105 + 27 * math.cos(a), 74 + 27 * math.sin(a), 9.5, p.solid(med))
    p.circ(105, 74, 7, p.solid(p.tone(-.3)))
    p.stroke("M144,30 C156,42 160,58 157,74", line, w=max(.6, p.st.line * 1.2))
    p.path("M150,72 L164,72 L156,86 Z", f'fill="{line}"')


@glyph("bluetooth_chip", "lab", "Bluetooth signal", 14, 14, "neutral",
       aliases=("bluetooth", "ble", "proximity sensing", "contact tracing", "wireless signal", "proximity app"))
def _bluetooth_chip(p):
    # a small rounded square that carries the rune: where a device is listening for others nearby
    ink = p.st.fill == "none"
    p.rect(4, 4, 92, 92, 18, p.solid(S.mix(p.color, p.st.bg, .55)))
    p.stroke("M33,34 L66,64 L50,80 L50,20 L66,36 L33,66", p.st.ink if ink else S.darker(p.color, .62),
             w=max(.7, min(p.w, p.h) * .055))


@glyph("bone_cut", "organs", "Bone cut open (marrow)", 40, 22, "tissue",
       aliases=("cut bone", "bone section", "marrow cavity", "bone marrow sample", "bone marrow aspirate",
                "opened bone", "long bone section"))
def _bone_cut(p):
    # a long bone with the near side of its shaft cut away: hard bone above and below, the marrow between, the
    # spongy ends left whole (pose "marrow": its colour; "view": "shaft": an upright cut piece of the shaft,
    # "needle": true an aspiration needle in it)
    if _lab_is(p, "view", "shaft", "piece", "upright", "section"):
        _lab_bone_shaft(p)
        return
    p.space(200, 110)
    ink = p.st.fill == "none"
    ivory = p.nat("#EFE4CC")
    red = _pose_col(p, "marrow", _vessel_col(p, "#C9584F"))
    line = p.st.ink if ink else S.darker(ivory, .34)
    p.path("M52,30 L148,30 C150,12 170,4 182,14 C194,24 194,44 184,55 C194,66 194,86 182,96 C170,106 150,98 148,80 "
           "L52,80 C50,98 30,106 18,96 C6,86 6,66 16,55 C6,44 6,24 18,14 C30,4 50,12 52,30 Z", p.solid(ivory))
    p.path("M46,40 L154,40 C166,40 173,47 173,55 C173,63 166,70 154,70 L46,70 C34,70 27,63 27,55 C27,47 34,40 46,40 Z",
           p.solid(S.lighter(red, .3)))
    for i, (x, y) in enumerate(((42, 50), (56, 61), (70, 48), (84, 60), (98, 49), (112, 62), (126, 49), (140, 60),
                                (154, 50), (164, 59), (63, 54), (105, 56), (147, 54))):
        p.dot(x, y, 3.2 if i < 10 else 4, p.st.ink if ink else (S.darker(red, .18) if i < 10 else S.lighter(ivory, .5)))
    p.stroke("M17,36 C23,40 23,48 19,54 M21,66 C27,70 29,80 25,86 M183,36 C177,40 177,48 181,54 "
             "M179,66 C173,70 171,80 175,86", line, w=_thin(p, .6))


@glyph("blood_cells", "cells", "Blood cells (a cluster)", 28, 24, "tissue",
       aliases=("blood", "peripheral blood", "blood sample", "cord blood", "red cells", "blood cell cluster", "pbmc"))
def _blood_cells(p):
    # a loose cluster of red cells with a few pale white cells among them (pose "count": 3-14 cells in all,
    # "white": how many of them are white cells)
    p.space(140, 120)
    ink = p.st.fill == "none"
    red = p.part("red cells", p.nat("#C8434B"))
    pale = p.part("white cells", S.mix(p.nat("#B9A6D9") if p.natural else p.color, p.st.bg, .35))
    spots = ((66, 58, 17, -20), (96, 44, 16, 15), (40, 42, 15, 30), (88, 80, 16, -10), (50, 86, 15, 10),
             (118, 66, 14, 25), (22, 68, 13, -30), (70, 26, 14, 0), (112, 96, 12, 20), (28, 98, 11, -15),
             (122, 30, 11, -25), (74, 104, 11, 5), (14, 38, 10, 20), (100, 14, 9, -5))

    def num(key, default, lo, hi):
        v = p.p.get(key)
        return max(lo, min(hi, int(v))) if isinstance(v, (int, float)) and not isinstance(v, bool) else default
    n = num("count", 9, 3, len(spots))
    whites = set([i for i in (1, 4, 6, 9, 11, 13, 2, 0) if i < n][:num("white", 2, 0, 8)])
    for i in sorted(range(n), key=lambda j: spots[j][1]):
        x, y, r, a = spots[i]
        if i in whites:
            p.circ(x, y, r * .92, p.solid(pale))
            p.circ(x + r * .12, y - r * .08, r * .5,
                   p.solid(p.part("nucleus", S.darker(pale, .3)) if not ink else p.st.bg))
            continue
        cx, cy = p.X(x), p.Y(y)
        k = min(p.w / p.uw, p.h / p.uh)
        p.out.append(f'<g transform="rotate({a} {f(cx)} {f(cy)})"><ellipse cx="{f(cx)}" cy="{f(cy)}" rx="{f(r * k)}" '
                     f'ry="{f(r * k * .8)}" {p.solid(red)}/><ellipse cx="{f(cx)}" cy="{f(cy)}" rx="{f(r * k * .48)}" '
                     f'ry="{f(r * k * .34)}" {p.fill_only(S.darker(red, .16))}/></g>')


# ---- lab ware, read-outs and nucleic acids in the manner of workflow figures (helpers are prefixed _lab_)
def _lab_fit(p, uw, uh):
    """Narrow or shorten the pen's box to the proportions uw : uh about its middle, and draw in that space."""
    k = min(p.w / uw, p.h / uh)
    w, h = uw * k, uh * k
    p.x0, p.y0, p.w, p.h = p.x0 + (p.w - w) / 2, p.y0 + (p.h - h) / 2, w, h
    p.space(uw, uh)


def _lab_sub(p, fx0, fy0, fx1, fy1, color=None, pose=None):
    """A pen for a part of the element's box (given as fractions of it) that writes into the same drawing."""
    q = Pen(p.doc, p.x0 + p.w * fx0, p.y0 + p.h * fy0, p.w * (fx1 - fx0), p.h * (fy1 - fy0), color or p.color,
            pose or {})
    q.out, q.natural = p.out, (p.natural if color is None else False)
    return q


def _lab_num(p, key, default, lo, hi):
    """A pose number kept between lo and hi (true, words and nothing give the default)."""
    v = p.p.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        return default
    return max(lo, min(hi, v))


def _lab_is(p, key, *words):
    return str(p.p.get(key) or "").lower().strip() in words


def _lab_flat(p, fill, edge=None, k=.8):
    """A flat fill with a soft outline in its own tone (ink on the ground where shapes are outlines only)."""
    if p.st.fill == "none":
        return f'fill="{p.st.bg}" stroke="{p.st.ink}" stroke-width="{f(_thin(p, k))}" stroke-linejoin="round"'
    return (f'fill="{fill}" stroke="{edge or S.darker(fill, .4)}" stroke-width="{f(_thin(p, k))}" '
            f'stroke-linejoin="round"')


def _lab_edge_only(p, color, w):
    """A stroke with no fill attribute, for a shape whose fill is already written."""
    return f'stroke="{color}" stroke-width="{f(w)}" stroke-linejoin="round"'


def _lab_raw(p, d, color, w, cap="butt"):
    """A stroke of a width given in points (a ribbon, a capsule), whatever the style's line weight."""
    p.out.append(f'<path d="{p.d(d)}" fill="none" stroke="{color}" stroke-width="{f(w)}" stroke-linecap="{cap}" '
                 f'stroke-linejoin="round"/>')


def _lab_turned(p, angle, length, thick):
    """A pen for a drawing length x thick points that is then turned by angle about the middle of the element's
    box; returns the pen and the function that puts what it drew into the element."""
    cx, cy = p.x0 + p.w / 2, p.y0 + p.h / 2
    q = Pen(p.doc, cx - length / 2, cy - thick / 2, length, thick, p.color, dict(p.p))
    q.natural = p.natural

    def done():
        p.out.append(f'<g transform="rotate({f(angle)} {f(cx)} {f(cy)})">{q.svg()}</g>')
    return q, done


# -- a cut piece of bone, a sorter from the side, a plate lying on the bench
def _lab_bone_shaft(p):
    """An upright piece cut from the shaft of a long bone: hard bone at either side, the marrow between, the cut
    ends uneven. pose "marrow": its colour; "needle": true, an aspiration needle in it."""
    _lab_fit(p, 80, 170)
    ink = p.st.fill == "none"
    ivory = p.nat("#EFE4CC")
    red = _pose_col(p, "marrow", _vessel_col(p, "#C9584F"))
    wall = ("M10,13 C18,8 24,16 32,11 C40,6 48,15 56,10 C62,7 66,11 70,13 C65,52 65,118 70,157 C62,162 56,154 48,159 "
            "C40,164 32,155 24,160 C18,163 14,159 10,157 C15,118 15,52 10,13 Z")
    p.path(wall, p.solid(ivory))
    cid = p.doc.uid("bs")
    p.doc.defs[cid] = f'<clipPath id="{cid}"><path d="{p.d(wall)}"/></clipPath>'
    p.path("M27,0 C31,52 31,118 27,170 L53,170 C49,118 49,52 53,0 Z",
           p.solid(S.lighter(red, .42)) + f' clip-path="url(#{cid})"')
    for i in range(1, 19):
        x, y = 33.5 + 13 * _halton(i, 2), 20 + 130 * _halton(i, 3)
        fat = i % 6 == 0
        p.dot(x, y, 2.6 if fat else 2.1, p.st.ink if ink else (S.lighter(ivory, .5) if fat else S.darker(red, .12)))
    _outline(p, wall, ivory)
    if _on(p.p.get("needle")):
        grey = p.st.ink if ink else "#8C8C8C"
        p.stroke("M41,56 L72,38", grey, w=_thin(p, .9))
        p.stroke("M70,39 L80,33", grey, w=max(.9, p.st.line * 2.2))


@glyph("bone_shaft", "organs", "Piece of bone shaft (marrow showing)", 14, 30, "tissue",
       aliases=("shaft of bone", "bone piece", "bone fragment", "femur shaft", "cut shaft", "bone biopsy"))
def _lab_bone_shaft_g(p):
    _lab_bone_shaft(p)


def _lab_sorter_side(p):
    """A sorter seen from the side: the nozzle, the stream breaking into drops as it passes the laser, two
    plates, and two collection tubes set at an angle. pose "colors": the two sorted populations."""
    _lab_fit(p, 220, 110)
    ink = p.st.fill == "none"
    dark = p.st.ink if ink else S.darker(p.color, .68)
    grey = p.st.ink if ink else S.darker(S.mix(p.color, p.st.bg, .2), .2)
    cols = _micro_stains(p, p.p.get("colors") or p.p.get("colours"), [_c(p, "accent_2"), _c(p, "accent")])
    cols = (cols * 2)[:2]
    p.path("M3,35 L20,35 L20,75 L3,75 Z", p.solid(S.mix(p.color, p.st.bg, .45)))
    p.path("M9,38 L33,38 L45,49 L45,61 L33,72 L9,72 Z", f'fill="{dark}"')
    p.path("M45,52 L57,53.6 L57,56.4 L45,58 Z", f'fill="{dark}"')
    p.stroke("M60,3 L60,10 C60,15 70,15 70,10 L70,3", grey, w=_thin(p, .8))
    p.stroke("M65,17 L65,97", p.st.ink if ink else "#E5484D", w=max(.5, p.st.line * .9))
    p.stroke("M57,55 L79,55", dark, w=max(.8, p.st.line * 1.6))
    for x, r in ((85, 2.7), (94, 2.7), (105, 2.4), (118, 2.2), (132, 2.2)):
        p.dot(x, 55, r, dark)
    _lab_raw(p, "M98,37 L134,29 M98,73 L134,81", grey, max(.9, p.sy(3.4)), "round")
    for sgn, col in ((-1, cols[0]), (1, cols[1])):
        a = math.radians(sgn * 21)
        ox, oy, ln, r = 150, 55 + sgn * 19, 64, 11.5

        def at(u, v):
            return f"{ox + u * math.cos(a) - v * math.sin(a):.1f},{oy + u * math.sin(a) + v * math.cos(a):.1f}"
        p.path(f"M{at(0, -r)} L{at(ln - r, -r)} C{at(ln + r * .4, -r)} {at(ln + r * .4, r)} {at(ln - r, r)} "
               f"L{at(0, r)} C{at(-r * .5, r)} {at(-r * .5, -r)} {at(0, -r)} Z", p.solid(S.mix(p.color, p.st.bg, .86)))
        for u, v in ((-14, 0), (-4, 2), (14, -4), (25, 3.5), (34, -3), (43, 4), (50, -2.5), (20, -1)):
            x, y = (float(t) for t in at(u, v).split(","))
            p.dot(x, y, 2.6, p.st.ink if ink else col)


@glyph("sorter_side", "lab", "Cell sorter (side view: nozzle, drops, two tubes)", 44, 22, "equipment",
       aliases=("sorter from the side", "sorting stream", "droplet sorter", "facs stream", "sort nozzle"))
def _lab_sorter_side_g(p):
    _lab_sorter_side(p)


def _lab_plate_posed(p):
    """plate_3d poses: "colors" (the wells in blocks of colour, more and smaller wells), "tilt" (turned a little
    about its middle, as a plate lying on a bench is drawn). False where neither is asked."""
    stains = _micro_stains(p, p.p.get("colors") or p.p.get("colours"), [])
    tilt = _on(p.p.get("tilt"))
    if not (stains or tilt):
        return False
    q, done = p, None
    if tilt:
        w0 = min(p.w / 1.08, p.h / .715)
        q, done = _lab_turned(p, -10, w0, w0 * .55)
    q.space(200, 110)
    ink = q.st.fill == "none"
    q.path("M36,14 L196,14 L164,84 L4,84 Z", q.solid(S.mix(q.color, q.st.bg, .45), kind="linear"))
    q.path("M4,84 L164,84 L164,98 L4,98 Z", q.solid(q.tone(-.05), kind="linear"))
    q.path("M164,84 L196,14 L196,28 L164,98 Z", q.solid(q.tone(-.18), kind="linear"))
    rows, cols = (6, 10) if stains else (4, 8)
    stains = stains or [q.p.get("liquid") or _c(q, "liquid")]
    edge = S.darker(q.color, .3)
    for r in range(rows):
        for c in range(cols):
            y = 23 + r * 52 / (rows - 1)
            x = 36 - (y - 14) * .457 + 13 + c * 134 / (cols - 1)
            u = (c + .5) / cols + (.5 - r / (rows - 1)) * .2
            col = stains[max(0, min(len(stains) - 1, int(u * len(stains))))]
            q.out.append(f'<ellipse cx="{f(q.X(x))}" cy="{f(q.Y(y))}" rx="{f(q.sx(5.2 if rows > 4 else 6))}" '
                         f'ry="{f(q.sy(3.6 if rows > 4 else 4.4))}" fill="{q.st.bg if ink else col}" '
                         f'stroke="{edge if len(stains) == 1 or ink else S.darker(col, .18)}" '
                         f'stroke-width="{f(_thin(q, .5))}"/>')
    if done:
        done()
    return True


@glyph("plate_tilted", "lab", "Well plate lying tilted, wells in colour", 40, 27, "equipment",
       aliases=("tilted plate", "plate in perspective", "coloured wells", "clonal expansion plate", "colony plate"))
def _lab_plate_tilted_g(p):
    p.p = dict({"tilt": True, "colors": ["#5B9BD5", "#3DAA4A", "#F0908A"]}, **p.p)
    _lab_plate_posed(p)


# -- the helix: upright, as a ribbon ladder, beside reads
def _lab_dna_posed(p):
    """dna poses: "upright" (the helix standing in its box), "style": "ribbon". False where neither is asked."""
    if _on(p.p.get("upright")):
        ln, th = p.h, min(p.w, p.h * .42)
        q, done = _lab_turned(p, -90, ln, th)
        q.p["upright"] = False
        _dna(q)
        done()
        return True
    if _lab_is(p, "style", "ribbon", "ladder", "wide"):
        _lab_dna_ribbon(p)
        return True
    return False


def _lab_dna_ribbon(p):
    """The double helix as two outlined ribbons that cross, with rungs between them, its axis gently waving: the
    helix drawn large, across a panel. pose "turns" (3.5), "wavy": false for a straight axis."""
    turns = _lab_num(p, "turns", 3.5, 1, 8)
    ink = p.st.fill == "none"
    c = p.st.ink if ink else S.darker(p.color, .12)
    face = p.st.bg if ink else S.lighter(p.color, .78)
    wob = 0 if p.p.get("wavy") is False else 11
    rw = max(1.5, p.h * .12)                                  # the ribbon's width, in points
    ow = max(.35, min(max(p.st.line, .5), rw * .2))
    amp = 44 - wob - rw / 2 / (p.h / 100)
    half = 100 / turns / 2

    def ax(i):
        return 50 + wob * math.sin(i / 100 * 2 * math.pi * .85 + .6)

    def y(i, s_):
        return ax(i) + s_ * amp * math.sin(i / 100 * 2 * math.pi * turns)

    def seg(i0, i1, s_):
        n = 10
        return "M" + " L".join(f"{i:.2f},{y(i, s_):.2f}" for i in [i0 + (i1 - i0) * k / n for k in range(n + 1)])
    lo, hi = 2.0, 98.0
    j = 0
    while j * half < hi:                                      # rungs first: three to a half turn
        for m in (1, 2, 3):
            i = j * half + half * m / 4
            if lo + 1 < i < hi - 1:
                _lab_raw(p, f"M{i:.2f},{y(i, 1):.2f} L{i:.2f},{y(i, -1):.2f}", c, max(.4, ow * 1.15))
        j += 1
    k = 0
    while (k - .5) * half < hi:                               # then the ribbons, one crossing at a time
        i0, i1 = max(lo, (k - .5) * half - .3), min(hi, (k + .5) * half + .3)
        if i1 > i0:
            for s_ in ((1, -1) if k % 2 else (-1, 1)):
                d = seg(i0, i1, s_)
                _lab_raw(p, d, c, rw)
                _lab_raw(p, d, face, rw - 2 * ow)
        k += 1


@glyph("dna_upright", "nucleic", "DNA helix, upright", 12, 30, "dna",
       aliases=("upright helix", "standing helix", "vertical dna", "helix upright"))
def _lab_dna_upright_g(p):
    p.p = dict({"upright": True}, **p.p)
    _dna(p)


@glyph("dna_ribbon", "nucleic", "DNA double helix (wide ribbon ladder)", 64, 20, "dna",
       aliases=("ribbon helix", "dna ladder", "wavy double helix", "long dna helix", "chromosomal dna"))
def _lab_dna_ribbon_g(p):
    p.p = dict({"style": "ribbon"}, **p.p)
    _dna(p)


def _lab_reads_thin(p):
    """Reads as thin lines, staggered, with marks in several colours where they differ."""
    p.space(130, 80)
    ink = p.st.fill == "none"
    c = p.st.ink if ink else p.color
    marks = ("#3DAA4A", "#E0393E", "#F2B705")
    for (x, y, w), dots in (((4, 20, 64), ((22, 0), (50, 1))), ((74, 30, 52), ((92, 2),)),
                            ((36, 52, 62), ((46, 1), (72, 0), (90, 2)))):
        _lab_raw(p, f"M{x},{y} L{x + w},{y}", c, max(.9, p.sy(5.5)), "round")
        for dx, k in dots:
            p.dot(dx, y, 4.2, p.st.ink if ink else marks[k])


def _lab_helix_reads(p):
    """An upright helix and, beside it, the reads made from it (pose "helix": true or the helix's colour)."""
    _lab_fit(p, 200, 110)
    hc = _pose_col(p, "helix", "#E0393E")
    q = _lab_sub(p, .02, 0, .26, 1, color=hc, pose={"upright": True, "turns": 1.5})
    _dna(q)
    r = _lab_sub(p, .38, .16, 1, .84)
    r.natural = p.natural
    _lab_reads_thin(r)


@glyph("helix_reads", "readouts", "DNA helix beside sequencing reads", 40, 22, "accent_2",
       aliases=("helix and reads", "genome sequencing", "whole-genome sequencing", "wgs", "dna and reads"))
def _lab_helix_reads_g(p):
    p.p = dict({"helix": True}, **p.p)
    _lab_helix_reads(p)


# -- a gel with a ladder, a long column, a bag and a syringe drawn flat
def _lab_gel(p):
    """A pale slab with a hairline: a ladder lane of thin bands at the left, then lanes of heavy bands.
    pose "ladder": false for none; "bands": heights down the gel (0-1) of one lane, or a list of such lists."""
    line = p.st.fill == "none"
    base = p.nat("#1FA2DD")                                   # the stain's blue unless it is given a colour
    raw = p.p.get("bands")
    raw = raw if isinstance(raw, list) and raw else [.3, .52]
    lanes = raw if all(isinstance(v, list) for v in raw) else [raw]
    lanes = [[float(v) / (100 if v > 1 else 1) for v in ln if isinstance(v, (int, float)) and not isinstance(v, bool)
              and 0 <= v <= 100][:6] for ln in lanes[:5]]
    ladder = _on(p.p.get("ladder", True))
    edge = p.st.ink if line else S.mix(base, p.st.ink, .45)
    p.rect(2, 2, 96, 96, 1, f'fill="{p.st.bg if line else S.mix(base, p.st.bg, .88)}" stroke="{edge}" '
                            f'stroke-width="{f(_thin(p, .7))}"')
    n = len(lanes) + (1 if ladder else 0)
    pitch = 88 / max(n, 2)
    lw = min(24, pitch * .58)
    band = f'fill="{p.st.ink if line else base}"'
    if ladder:
        cx = 6 + pitch * .5
        for fr in (.07, .16, .25, .37, .51, .67, .85):
            p.rect(cx - lw * .42, 9 + 80 * fr, lw * .84, 2.6, 0, band)
    for i, ln in enumerate(lanes):
        cx = 6 + pitch * (i + (1 if ladder else 0) + .5)
        for fr in ln:
            p.rect(cx - lw / 2, 7.5 + 80 * fr, lw, 5.6, 0, band)


def _lab_column_tall(p):
    """A long slim column: a stopper with a collar, a narrow glass tube with its bed, a pointed tip.
    pose "cap" and "tip" their colours (the tip takes the cap's), "resin", "band" as for column."""
    _lab_fit(p, 30, 240)
    cap = _pose_col(p, "cap", _c(p, "accent_2"))
    tip = _pose_col(p, "tip", cap)
    bed = S.mix(p.p.get("liquid") or _c(p, "ligand"), p.st.bg, .6)
    if isinstance(p.p.get("resin"), str) and p.p.get("resin"):
        bed = S.mix(_pose_col(p, "resin", bed), p.st.bg, .25)
    p.path("M11,2 L19,2 L19,12 L11,12 Z", p.solid(cap, kind="linear"))
    p.path("M6,12 L24,12 L24,24 L6,24 Z", p.solid(cap, kind="linear"))
    p.path("M9,24 L21,24 L19,38 L11,38 Z", p.solid(cap, kind="linear"))
    p.path("M11,38 L19,38 L19,204 L11,204 Z", p.solid(S.mix(p.color, p.st.bg, .8), kind="linear"))
    p.path("M12,62 L18,62 L18,203 L12,203 Z", p.fill_only(bed))
    if _on(p.p.get("band", False)):
        p.path("M12,112 L18,112 L18,128 L12,128 Z", p.fill_only(_pose_col(p, "band", _c(p, "accent"))))
    p.path("M11,204 L19,204 L18,220 L16,238 L14,238 L12,220 Z", p.solid(tip, kind="linear"))


@glyph("column_tall", "lab", "Long slim column (size exclusion)", 7, 54, "equipment",
       aliases=("long column", "size-exclusion column", "gel filtration column", "sec column", "tall column"))
def _lab_column_tall_g(p):
    _lab_column_tall(p)


def _lab_infusion_flat(p):
    """An infusion bag as a plain flat drawing: a hanger, the bag with its liquid and marks, a port, a drip
    chamber on the line."""
    p.space(80, 170)
    ink = p.st.fill == "none"
    glass = S.mix(p.color, p.st.bg, .82)
    liq = _pose_col(p, "liquid", S.mix(_c(p, "ligand"), p.st.bg, .35))
    edge = p.st.ink if ink else S.darker(S.mix(p.color, p.st.bg, .3), .25)
    bag = ("M14,20 L66,20 C72,20 76,24 76,30 L76,102 C76,116 66,124 54,126 L26,126 C14,124 4,116 4,102 L4,30 "
           "C4,24 8,20 14,20 Z")
    p.path("M29,4 L51,4 L51,20 L29,20 Z", _lab_flat(p, glass, edge))
    p.dot(40, 11, 3.4, p.st.ink if ink else p.st.bg)
    p.path(bag, _lab_flat(p, glass, edge))
    _level_fill(p, bag, 56, f'fill="{p.st.bg if ink else liq}"')
    p.stroke("M61,66 L70,66 M64,78 L70,78 M61,90 L70,90 M64,102 L70,102", edge, w=_thin(p, .7))
    p.path(bag, f'fill="none" stroke="{edge}" stroke-width="{f(_thin(p, .8))}" stroke-linejoin="round"')
    if ink:
        p.stroke("M4.5,56 L75.5,56", edge, w=_thin(p, .7))
    p.path("M34,126 L46,126 L46,136 L34,136 Z", _lab_flat(p, glass, edge))
    p.stroke("M40,136 L40,143 M40,158 L40,168", edge, w=max(.5, p.st.line))
    p.path("M35,143 L45,143 L45,155 C45,159 35,159 35,155 Z", _lab_flat(p, glass, edge))
    if not ink:
        p.path("M35.6,150 L44.4,150 L44.4,155 C44.4,158 35.6,158 35.6,155 Z", f'fill="{liq}"')


def _lab_syringe_flat(p):
    """A syringe as a plain flat drawing, needle to the right: thumb rest, rod, flange, a barrel with marks and
    its liquid, hub, needle."""
    p.space(220, 60)
    ink = p.st.fill == "none"
    glass = S.mix(p.color, p.st.bg, .84)
    liq = _pose_col(p, "liquid", _c(p, "liquid"))
    edge = p.st.ink if ink else S.darker(S.mix(p.color, p.st.bg, .3), .25)
    part = S.mix(p.color, p.st.bg, .45)
    p.path("M4,13 L10,13 L10,47 L4,47 Z", _lab_flat(p, part, edge))
    p.path("M10,26 L92,26 L92,34 L10,34 Z", _lab_flat(p, glass, edge))
    p.path("M56,15 L152,15 L152,45 L56,45 Z", _lab_flat(p, glass, edge))
    if not ink:
        p.path("M98,16 L151.4,16 L151.4,44 L98,44 Z", f'fill="{liq}"')
    p.path("M90,15.6 L98,15.6 L98,44.4 L90,44.4 Z", f'fill="{p.st.ink if ink else S.darker(part, .3)}"')
    p.stroke("M108,15 L108,24 M119,15 L119,21 M130,15 L130,24 M141,15 L141,21", edge, w=_thin(p, .7))
    p.path("M50,6 L56,6 L56,54 L50,54 Z", _lab_flat(p, part, edge))
    p.path("M152,24 L161,26 L161,34 L152,36 Z", _lab_flat(p, glass, edge))
    p.path("M161,23 L171,26 L171,34 L161,37 Z", _lab_flat(p, part, edge))
    p.stroke("M171,30 L217,30", edge, w=max(.5, p.st.line))


def _lab_syringe_posed(p):
    flat = _lab_is(p, "style", "flat", "plain")
    if _on(p.p.get("tilt")):
        ln = min(p.w, p.h) * 1.22 if p.w < p.h * 2 else p.h * 3.4
        q, done = _lab_turned(p, 128, ln, ln * 60 / 220)
        q.p["tilt"] = False
        _lab_syringe_flat(q)                 # held at a slant it is always the flat drawing
        done()
        return True
    if flat:
        _lab_fit(p, 220, 60)
        _lab_syringe_flat(p)
        return True
    return False


@glyph("syringe_tilted", "lab", "Syringe held at a slant", 24, 24, "equipment",
       aliases=("slanted syringe", "syringe for injection", "intraventricular injection", "dose syringe"))
def _lab_syringe_tilted_g(p):
    p.p = dict({"tilt": True, "style": "flat"}, **p.p)
    _lab_syringe_posed(p)


# -- folded RNA as one open line; a hooked strand over a guide
def _lab_rna_open(p, c, lead, w):
    """rna_fold, open: the strand as one line that outlines its arms, no rungs: an upright arm, a forked arm to
    the right, an arm below that hooks right, the end left free. pose "arms": 2 (no lower arm), 3, or 4 (a short
    side arm on the upright one as well)."""
    n = int(_lab_num(p, "arms", 3, 2, 4))
    if lead:
        p.stroke("M2,56 L30,56", lead, w=w)
    d = "M30,56 L30,15 C30,6 39,6 39,15 "
    if n >= 4:
        d += "L39,24 L52,24 L52,33 L39,33 "
    d += "L39,47 L51,47 L62,36 L62,15 C62,6 71,6 71,15 L71,33 L86,18 C93,11 101,19 94,26 L77,43 L64,56 "
    if n >= 3:
        d += "L39,56 L39,72 L66,72 C76,72 76,83 66,83 L38,83 L30,92 L30,98"
    else:
        d += "L39,56 L39,74 L32,84 L32,96"
    p.stroke(d, c, w=w)


def _lab_rna_hook(p, a, b, lead, w):
    """rna_duplex, hooked: the guide comes up from the lead and bends away; the other strand lies along it on
    the outside, then drops through a low hump and runs out. No rungs."""
    p.space(138, 76)
    if lead:
        p.stroke("M2,66 L66,66", lead, w=w)
    p.stroke("M30,12 L56,22 C63,25 66,30 66,38 L66,66", b, w=w)
    p.stroke("M36,3 L62,13 C71,17 75,24 75,34 L75,50 C75,62 87,62 87,50 L87,44 C87,33 99,33 99,44 L99,58 "
             "C99,68 106,72 116,73", a, w=w)


# -- a mobile element's folded ends in their own shapes, the site's name on a splayed bracket
def _lab_te_new(p):
    return _lab_is(p, "hairpins", "kinked", "kink", "shaped", "true") or _on(p.p.get("primers"))


def _lab_te_hairpins(p, x, y, red, blue, w):
    """A low and a tall hairpin joined above the line (the double end); a single hairpin whose head is wider than
    its neck (the other end)."""
    p.stroke(f"M{x},{y} L{x},{y - 12} C{x},{y - 19} {x + 7},{y - 19} {x + 7},{y - 12} L{x + 7},{y - 6} "
             f"L{x + 11},{y - 6} L{x + 11},{y - 16} C{x + 11},{y - 24} {x + 18},{y - 24} {x + 18},{y - 16} "
             f"L{x + 18},{y}", red, w=w)
    x1 = x + 44
    p.stroke(f"M{x1},{y} L{x1},{y - 8} L{x1 - 2.6},{y - 11} L{x1 - 2.6},{y - 16} C{x1 - 2.6},{y - 24} "
             f"{x1 + 8.6},{y - 24} {x1 + 8.6},{y - 16} L{x1 + 8.6},{y - 11} L{x1 + 6},{y - 8} L{x1 + 6},{y}",
             blue, w=w)


def _lab_te_site(p, sx, sy, tx, ty, w, ink, room=66):
    """The site's name over a bracket whose legs splay from the site (sx, sy) up to the ends of the word
    (centred at tx, standing on ty); the word is kept within `room` units."""
    s = str(p.p["site"])[:12]
    k = p.w / p.uw
    sz = max(3.2, min(p.w * .11, p.st.small_size * .9, room * k / max(1, len(s)) / .62))
    hw = len(s) * sz * .62 / 2 / k
    if tx is None:                       # the word ends just past the site, clear of what stands to its right
        tx = max(hw + 1, sx - 2 - hw)
    p.stroke(f"M{tx - hw:.1f},{ty - 2.5} L{tx - hw:.1f},{ty} L{sx - 4},{sy} M{tx + hw:.1f},{ty - 2.5} "
             f"L{tx + hw:.1f},{ty} L{sx + 4},{sy}", ink, w=w * .7)
    p.out.append(f'<text x="{f(p.X(tx))}" y="{f(p.Y(ty) - sz * .38)}" font-family="{esc(p.st.font)}" '
                 f'font-size="{f(sz)}" text-anchor="middle" fill="{ink}">{esc(s)}</text>')


def _lab_te_excised(p, ink, w, red, blue):
    """te_excised with a site name: the name stands at the upper left over a splayed bracket to the site, and the
    loop lies to its right, clear of it."""
    p.out.append(f'<g transform="translate(0 {f(p.sy(16))})">')
    _te_fork(p, ink, w)
    p.rect(44, 27, 9, 6, r=0, paint=f'fill="{ink}"')
    if p.p.get("lower_copy"):
        p.rect(44, 59 + _te_d(p), 9, 6, r=0, paint=f'fill="{ink}"')
        for x0, x1, col in ((53, 68, red), (68, 100, "#B4B4B4"), (100, 115, blue)):
            p.stroke(f"M{x0},{62 + _te_d(p)} L{x1},{62 + _te_d(p)}", col if p.st.fill != "none" else ink, w=w * 2.6)
    p.out.append("</g>")
    grey = "#9A9A9A" if p.st.fill != "none" else ink
    p.stroke("M90,4 L146,4 C160,4 160,34 146,34 L90,34 C76,34 76,4 90,4 Z", grey, w=w)
    _te_hairpins(p, 92, 34, red, blue, w * 1.2)
    if p.p.get("cuts"):
        p.path("M44.5,58 L52.5,58 L48.5,50.5 Z", f'fill="{red}"')
        p.path("M116,43 L124,43 L120,35.5 Z", f'fill="{red}"')
    if p.p.get("site"):
        _lab_te_site(p, 48.5, 42.5, 37, 27, w, ink)


# -- image tiles: a confluent lawn of cells; the words outside at the left
def _lab_micro_posed(p):
    return (_lab_is(p, "style", "confluent", "monolayer", "dense", "lawn", *_LAB_SPECKLE)
            or _lab_is(p, "labels_side", "left", "outside") or _lab_is(p, "label_side", "left", "outside"))


_LAB_SPECKLE = ("speckled", "speckle", "fluorescence", "fine", "stain", "field")


def _lab_rand(i, k):
    """A fixed number in 0-1 for cell i, stream k (no random module: the same drawing every time)."""
    v = math.sin(i * 12.9898 + k * 78.233) * 43758.5453
    return v - math.floor(v)


def _lab_confluent_tile(p, x0, y0, side, cols, dens, bar=False, skip=0, fine=False):
    """One image tile of a confluent layer: cells that touch, brighter here and dimmer there, with a few dark
    gaps; where there are several stains they lie in patches over the first one. fine: a low-power field, the
    cells small bright specks in their hundreds on the dark ground."""
    line = p.st.fill == "none"
    ground = p.st.bg if line else "#0B0B0D"
    edge = p.st.ink if line else (p.st.rule if S.luminance(p.st.bg) < .4 else ground)
    cid = p.doc.uid("mg")
    box = f'x="{f(x0)}" y="{f(y0)}" width="{f(side)}" height="{f(side)}"'
    p.doc.defs[cid] = f'<clipPath id="{cid}"><rect {box}/></clipPath>'
    p.out.append(f'<rect {box} fill="{ground}"/>')
    if not line:
        p.out.append(f'<rect {box} fill="{cols[0]}" fill-opacity="{".16" if fine else ".3"}"/>')
    n = 7 if line else int(30 + 14 * dens) if fine else int(10 + 14 * dens)
    pitch = side / n
    kinds = list(dict.fromkeys(cols))
    share, acc = [], 0.0
    for c in kinds:
        acc += cols.count(c) / len(cols)
        share.append(acc)
    out = [f'<g clip-path="url(#{cid})">']
    for j in range(n):
        for i in range(n):
            h = 1 + skip + i + j * n
            x = (i + .5 + (_lab_rand(h, 1) - .5) * .9) * pitch
            y = (j + .5 + (_lab_rand(h, 2) - .5) * .9) * pitch
            u, v = x / side, y / side
            fld = .5 + .26 * math.sin(u * 7.3 + 1.1 + skip) * math.cos(v * 5.1 + .4) + \
                .24 * math.sin((u + v) * 9.7 + 2 + skip * .3)
            lit = .3 + .85 * fld + (_lab_rand(h, 3) - .5) * .5
            if line:
                out.append(f'<circle cx="{f(x0 + x)}" cy="{f(y0 + y)}" r="{f(pitch * .36)}" fill="none" '
                           f'stroke="{p.st.ink}" stroke-width="{f(_thin(p, .5))}"/>')
                continue
            if lit < (.5 if fine else .34):
                continue                                         # a dark gap in the layer
            g = .5 + .5 * math.sin(u * 10.5 + 3 * math.sin(v * 6.2 + skip) + skip * .7) * math.cos(v * 8.7 - 1.3)
            if fine:                                             # specks of each stain mixed cell by cell, no bands
                g = .22 * g + .78 * _lab_rand(h, 4)
            g = max(0.0, min(.999, 1 - (g + (0 if fine else (_lab_rand(h, 4) - .5) * .3))))
            col = kinds[next((k for k, s_ in enumerate(share) if g < s_), len(kinds) - 1)]
            r = pitch * ((.3 + .22 * _lab_rand(h, 5)) if fine else (.46 + .22 * _lab_rand(h, 5)))
            out.append(f'<circle cx="{f(x0 + x)}" cy="{f(y0 + y)}" r="{f(r)}" fill="{col}" '
                       f'fill-opacity="{f(min(1.0, lit))}"/>')
    out.append("</g>")
    p.out.append("".join(out))
    p.out.append(f'<rect {box} fill="none" stroke="{edge}" stroke-width="{f(max(.4, p.st.stroke))}"/>')
    if bar:
        p.out.append(f'<path d="M{f(x0 + side * .7)},{f(y0 + side * .9)} L{f(x0 + side * .92)},{f(y0 + side * .9)}" '
                     f'fill="none" stroke="{p.st.ink if line else "#FFFFFF"}" '
                     f'stroke-width="{f(max(.6, side * .025))}"/>')


def _lab_micro(p, tiles, labels, dens, bar):
    """One or two image tiles, one above the other, in the manner the pose asks for: "style": "confluent" (a
    dense lawn of cells; "speckled": a low-power fluorescence field of small bright specks), "labels_side":
    "left" (each word outside its tile at the left, turned to read upwards)."""
    fine = _lab_is(p, "style", *_LAB_SPECKLE)
    conf = fine or _lab_is(p, "style", "confluent", "monolayer", "dense", "lawn")
    labels = [str(v or "")[:14] for v in labels] + [""] * len(tiles)
    left = any(labels) and not _lab_is(p, "labels_side", "", "inside") or _lab_is(p, "label_side", "left", "outside")
    left = bool(left) and any(labels)
    n = len(tiles)
    gap = p.h * (.012 if conf else .025) if n > 1 else 0
    fs = max(3.2, min(p.st.font_size, min(p.w, p.h / n) * .2)) if left else 0
    room = fs * 1.45
    side = min((p.w - room) * (.98 if n > 1 else .96), (p.h - gap * (n - 1)) / n - .5)
    x0 = p.x0 + room + (p.w - room - side) / 2
    y0 = p.y0 + (p.h - n * side - gap * (n - 1)) / 2
    for k, cols in enumerate(tiles):
        y = y0 + k * (side + gap)
        if conf:
            _lab_confluent_tile(p, x0, y, side, cols, dens, bar, skip=40 * k, fine=fine)
        else:
            _micro_tile(p, x0, y, side, cols, dens, "" if left else labels[k], bar, skip=40 * k)
        if labels[k] and (left or conf):
            if left:
                s_ = min(fs, side * .96 / max(1, len(labels[k])) / .58)
                tx, ty = x0 - room * .34, y + side / 2
                p.out.append(f'<text x="{f(tx)}" y="{f(ty)}" font-family="{esc(p.st.font)}" font-size="{f(s_)}" '
                             f'text-anchor="middle" fill="{p.st.ink}" transform="rotate(-90 {f(tx)} {f(ty)})">'
                             f'{esc(labels[k])}</text>')
            else:
                s_ = max(3.2, min(side * .14, side * .86 / max(1, len(labels[k])) / .56))
                p.out.append(f'<text x="{f(x0 + side * .06)}" y="{f(y + side * .06 + s_ * .85)}" '
                             f'font-family="{esc(p.st.font)}" font-size="{f(s_)}" '
                             f'fill="{p.st.ink if p.st.fill == "none" else "#FFFFFF"}">{esc(labels[k])}</text>')


# -- many drugs tied in a bundle
@glyph("drug_bundle", "lab", "Bundle of capsules and tablets (many drugs)", 24, 24, "drug",
       aliases=("many drugs", "drug collection", "bundle of drugs", "drug panel", "approved drugs",
                "clinically used drugs", "repurposing library", "bundle of pills"))
def _lab_drug_bundle(p):
    """Capsules of several colours fanned out and tied round the middle by a pale band, a tablet behind them.
    pose "count": 4-8 capsules; "colors": their colours; "pills": "short": short rounded pills of unlike
    lengths in pale colours inside a dark line, a wide white band across them (see _b8_bundle)."""
    if _b8_short_pills(p.p):
        return _b8_bundle(p)
    p.space(100, 100)
    ink = p.st.fill == "none"
    n = int(_lab_num(p, "count", 6, 4, 8))
    nat = ("#A9C7E8", "#6FA63A", "#F4D9B0", "#F2B45C", "#D9621E", "#4E8A2E", "#F0C7C0", "#8FB8DE")
    tones = nat if p.natural else tuple(S.lighter(p.color, t) if t > 0 else S.darker(p.color, -t)
                                        for t in (.55, -.1, .7, .3, -.25, .1, .45, .2))
    cols = _micro_stains(p, p.p.get("colors") or p.p.get("colours"), list(tones))
    th = p.sx(15.5)
    ow = max(.35, _thin(p, .9))

    def cap(x0, y0, x1, y1, col):
        d = f"M{x0:.1f},{y0:.1f} L{x1:.1f},{y1:.1f}"
        _lab_raw(p, d, p.st.ink if ink else S.darker(col, .42), th + 2 * ow, "round")
        _lab_raw(p, d, p.st.bg if ink else col, th, "round")
    tab = cols[(n + 1) % len(cols)]
    p.circ(24, 73, 11, _lab_flat(p, tab, S.darker(tab, .42), .9))
    p.stroke("M17,79 L31,67", p.st.ink if ink else S.darker(tab, .3), w=_thin(p, .6))
    order = sorted(range(n), key=lambda i: -abs(i - (n - 1) / 2))           # the outer ones lie behind
    for i in order:
        a = math.radians(-44 + 88 * i / (n - 1))
        off = (5, -5, 2, -3, 4, -2, 3, -4)[i]
        cx, cy = 50 + 7 * math.sin(a) + off * math.sin(a), 52 - off * math.cos(a)
        ux, uy = math.sin(a) * 27, -math.cos(a) * 27
        cap(cx - ux, cy - uy, cx + ux, cy + uy, cols[i % len(cols)])
    d = "M25,57 L75,51"
    _lab_raw(p, d, p.st.ink if ink else "#6E6E6E", p.sx(15) + 2 * ow, "round")
    _lab_raw(p, d, p.st.bg if ink else "#F7F7F7", p.sx(15), "round")


# -- the polymerase as a plain oval on its transcript; a bolt; a boxed pool of polymerases
def _lab_rnap_posed(p):
    """rnap poses: "style": "oval" (a plain blue oval), "transcript": true (a wavy transcript trailing from it),
    "label": its name inside, "ub": 1-5 (a short chain of ubiquitins docked on it; "ub_color"), "broken": true
    (cracked, with splinters). False where none of them is asked."""
    q = p.p
    name = str(q.get("label") or q.get("name") or "")[:10]
    ub = 3 if q.get("ub") is True else int(_lab_num(p, "ub", 0, 0, 5))
    broken = _on(q.get("broken"))
    if not (_lab_is(p, "style", "oval", "ellipse", "plain") or _on(q.get("transcript")) or ub or broken or name):
        return False
    p.space(150, 120)
    ink = p.st.fill == "none"
    blue = p.nat("#2F86D6")
    edge = p.st.ink if ink else S.darker(blue, .4)
    cx, cy, rx, ry = 86, 64, 45, 36
    if _on(q.get("transcript", True)):
        p.stroke("M46,80 C34,72 30,98 17,94 C9,92 7,84 2,86", edge, w=max(.7, p.st.line * 1.3))
    p.ell(cx, cy, rx, ry, p.solid(blue))
    p.shade("M52,50 C60,34 78,28 98,32 C80,36 66,44 58,58 Z", "#FFFFFF", .28)
    red = p.st.ink if ink else _pose_col(p, "ub_color", "#D5303E")
    if broken:
        crack = p.st.ink if ink else "#FFFFFF"
        cw = _thin(p, .8) if ink else max(.8, p.sx(4.2))
        for d in ("M68,26 L77,45 L66,60 L79,77 L70,102", "M97,24 L91,43 L104,58 L93,78 L102,102",
                  "M121,38 L113,53 L123,67 L115,88"):
            p.out.append(f'<path d="{p.d(d)}" fill="none" stroke="{crack}" stroke-width="{f(cw)}" '
                         f'stroke-linejoin="miter"/>')
        p.stroke("M38,30 L32,22 M56,20 L53,11 M132,100 L138,108 M52,106 L47,114 M112,104 L115,113 M30,56 L22,53",
                 edge if ink else blue, w=max(.6, p.st.line))
        if ub:
            p.circ(134, 26, 5, p.solid(red))
            p.stroke("M142,18 L147,13 M144,27 L150,28 M135,16 L136,9", red, w=max(.5, p.st.line * .9))
        return True
    for x, y in ((125, 34), (137, 23), (126, 13), (140, 9), (113, 9))[:ub]:
        p.circ(x, y, 7.6, p.solid(red))
    if name:
        size = max(3.0, min(p.sy(ry * 2) * .4, p.sx(rx * 2) * .88 / len(name) / .64))
        p.text(cx, cy, name, size=size, color=p.st.ink if ink else S.text_on(blue, p.st))
    return True


@glyph("uv_bolt", "lab", "UV bolt (damage)", 20, 22, "highlight",
       aliases=("uv light", "uv irradiation", "uv damage", "ultraviolet", "irradiation",
                "dna damage stimulus"))
def _lab_uv_bolt(p):
    """A broad jagged bolt striking down to the right, lilac unless it is given a colour."""
    p.space(100, 110)
    p.path("M8,10 L52,4 L44,32 L68,29 L59,56 L80,53 L95,106 L42,72 L59,70 L25,46 L43,44 Z",
           p.solid(p.nat("#B58BDD"), kind="linear"))


@glyph("pool_box", "readouts", "Pool box (many or few polymerases in a box)", 26, 20, "accent_2",
       aliases=("pool", "pool of polymerases", "polymerase pool", "counted pool", "boxed pool", "enzyme pool",
                "pool size"))
def _lab_pool_box(p):
    """A small keyline box that holds a pool of small polymerases, each an oval with its transcript.
    pose "count": 1-12 (8)."""
    p.space(130, 100)
    ink = p.st.fill == "none"
    n = int(_lab_num(p, "count", 8, 1, 12))
    blue = p.nat("#2F9BE0")
    edge = p.st.ink if ink else S.darker(blue, .35)
    ground = p.st.bg if (ink or S.luminance(p.st.bg) < .4) else "#FFFFFF"
    p.out.append(f'<rect x="{f(p.X(3))}" y="{f(p.Y(3))}" width="{f(p.sx(124))}" height="{f(p.sy(94))}" '
                 f'fill="{ground}" stroke="{p.st.ink if ink else p.st.muted}" stroke-width="{f(_thin(p, .7))}"/>')
    if n <= 2:
        spots = ((44, 36), (90, 66))[:n] if n == 2 else ((66, 50),)
    elif n <= 4:
        spots = ((40, 30), (94, 34), (44, 70), (98, 72))[:n]
    else:
        rows = (n + 2) // 3
        spots = [(30 + c * 37 + (9 if r % 2 else 0), 10 + 80 * (r + .5) / rows) for r in range(rows)
                 for c in range(3)][:n]
    for x, y in spots:
        p.stroke(f"M{x - 7},{y + 2} C{x - 12},{y - 2} {x - 13},{y + 8} {x - 19},{y + 5}", edge, w=_thin(p, .7))
        p.ell(x, y, 8.6, 6.2, p.solid(blue))


_LAB_PARTS = {
    "shake_flask": {"cap": (.5, .1), "medium": (.5, .82), "culture": (.5, .82), "neck": (.5, .26), "cells": (.5, .82)},
    "tube_round": {"liquid": (.5, .62), "beads": (.5, .86), "resin": (.5, .86), "rim": (.5, .06)},
    "column": {"cap": (.5, .07), "resin": (.5, .4), "bed": (.5, .4), "band": (.5, .52), "tip": (.5, .93)},
    "well": {"medium": (.5, .5), "cells": (.5, .86), "wall": (.11, .5)},
    "shaker": {"plate": (.5, .36), "platform": (.5, .5), "base": (.5, .8)},
    "roller_culture": {"drum": (.58, .5), "bottle": (.71, .59), "bottles": (.71, .59), "controller": (.08, .75),
                       "gas controller": (.08, .75), "cabinet": (.95, .5)},
    "bone_cut": {"marrow": (.5, .5), "cortex": (.5, .32), "cortical bone": (.5, .32), "head": (.09, .5),
                 "epiphysis": (.09, .5)},
    "blood_cells": {"red cell": (.47, .48), "red blood cell": (.47, .48), "white cell": (.69, .37),
                    "white blood cell": (.69, .37), "leukocyte": (.69, .37), "erythrocyte": (.47, .48)},
    "plasmid": {"arc": (.69, .17), "insert": (.69, .17), "backbone": (.5, .88)},
    "plasmid_ring": {"arc": (.69, .17), "insert": (.69, .17), "backbone": (.5, .88)},
    "rna_fold": {"lead": (.15, .72), "junction": (.47, .6), "stem": (.36, .3)},
    "rna_duplex": {"lead": (.12, .84), "guide": (.45, .68), "pairing": (.44, .58), "hairpin": (.76, .72),
                   "stem loop": (.76, .72)},
    "micrograph": {"label": (.16, .14), "scale bar": (.81, .9)},
    "micrograph_pair": {"control": (.5, .25), "top": (.5, .25), "treated": (.5, .75), "bottom": (.5, .75)},
    "scatter_pair": {"trend": (.6, .4), "line": (.6, .4)},
    "bone_shaft": {"marrow": (.5, .5), "cortex": (.2, .5), "cortical bone": (.2, .5), "needle": (.9, .2)},
    "sorter_side": {"nozzle": (.13, .5), "laser": (.3, .2), "stream": (.45, .5), "drops": (.45, .5),
                    "plates": (.52, .3), "upper tube": (.85, .22), "lower tube": (.85, .78), "tube": (.85, .22)},
    "plate_tilted": {"wells": (.5, .45), "well": (.5, .45)},
    "gel": {"ladder": (.24, .5), "band": (.72, .36), "bands": (.72, .36), "lane": (.72, .5)},
    "column_tall": {"cap": (.5, .06), "stopper": (.5, .06), "resin": (.5, .5), "bed": (.5, .5), "tip": (.5, .94)},
    "infusion_bag": {"bag": (.5, .45), "liquid": (.5, .55), "port": (.5, .77), "drip chamber": (.5, .88),
                     "hanger": (.5, .06)},
    "syringe": {"barrel": (.55, .5), "plunger": (.2, .5), "needle": (.9, .5), "liquid": (.57, .5)},
    "drug_bundle": {"band": (.5, .54), "capsule": (.5, .2), "capsules": (.5, .2), "tablet": (.24, .73)},
    "rnap": {"transcript": (.12, .76), "rna": (.12, .76), "ubiquitin": (.86, .2), "ub": (.86, .2),
             "chain": (.86, .2), "body": (.57, .53)},
    "pool_box": {"box": (.5, .04), "polymerase": (.5, .5)},
    "dna_ribbon": {"strand": (.12, .3), "base pairs": (.5, .5), "rungs": (.5, .5)},
    "helix_reads": {"helix": (.14, .5), "reads": (.68, .5)},
    "te_excised": {"loop": (.59, .04), "site": (.24, .44), "joint": (.24, .46), "fork": (.8, .65)},
    "te_fork": {"hairpins": (.42, .2), "fork": (.8, .55), "primers": (.14, .45), "site": (.24, .37)},
    "te_excised_wide": {"loop": (.59, .035), "site": (.24, .38), "joint": (.24, .4), "fork": (.8, .62)},
    "te_fork_wide": {"hairpins": (.42, .17), "fork": (.8, .56), "primers": (.14, .38), "site": (.24, .31)},
    "neural_net": {"input": (.12, .5), "input layer": (.12, .5), "hidden": (.5, .5), "hidden layer": (.5, .5),
                   "output": (.88, .5), "output layer": (.88, .5), "edges": (.31, .38), "weights": (.31, .38)},
    "fdc": {"antigen": (.6, .08), "dot": (.6, .08), "arm": (.55, .29), "process": (.55, .29), "body": (.5, .62),
            "nucleus": (.48, .51)},
    "late_blastocyst": {"trophectoderm": (.93, .36), "outer layer": (.93, .36), "te": (.93, .36), "cavity": (.5, .4),
                        "blastocoel": (.5, .4), "epiblast": (.5, .84), "epi": (.5, .84),
                        "primitive endoderm": (.5, .72), "pre": (.5, .72), "inner cell mass": (.5, .8)},
}


# ================================================================== readouts (data icons)
def _axes(p):
    p.stroke("M10,8 L10,90 L96,90", p.st.muted, w=max(.4, p.st.line * .8))


@glyph("bar_chart", "readouts", "Bar chart", 28, 22, "accent_2", aliases=("chart", "quantification", "plot", "graph"))
def _bars(p):
    _axes(p)
    for i, h in enumerate((40, 66, 30, 76)):
        p.rect(18 + i * 19, 88 - h, 13, h, 0.5, p.paint(p.color if i % 2 else S.lighter(p.color, .35), kind="linear"))


@glyph("scatter_plot", "readouts", "Scatter plot", 28, 22, "accent_2", aliases=("correlation", "dot plot"))
def _scatter(p):
    _axes(p)
    for x, y in ((22, 74), (30, 62), (40, 66), (46, 50), (56, 46), (64, 36), (72, 32), (82, 20), (36, 76), (60, 52)):
        p.circ(x, y, 3.5, f'fill="{p.color}"')


@glyph("line_plot", "readouts", "Line plot", 28, 22, "accent_2", aliases=("time course", "kinetics", "curve"))
def _lineplot(p):
    _axes(p)
    p.stroke("M14,80 C30,78 40,40 56,30 C70,22 80,20 94,18", p.color, w=p.st.line * 1.4)
    p.stroke("M14,84 C34,82 48,70 62,64 C76,60 84,58 94,58", _c(p, "accent"), w=p.st.line * 1.4)


@glyph("heatmap", "readouts", "Heat map", 26, 22, "accent", aliases=("expression heatmap", "clustering"))
def _heat(p):
    """A heat map on a fixed ramp from one colour to another (7 steps as an icon, so it stays a few clean
    fills). Drawn large: more rows and columns in two clusters, the tree joining the columns above, a colour bar
    marking the row clusters at the side."""
    lo, hi = _c(p, "accent_2"), p.color

    def cell(x, y, w, h, v, steps):
        q = round(v * (steps - 1)) / (steps - 1)
        p.rect(x, y, w, h, 0, f'fill="{S.mix(lo, hi, q)}"')
    if not _o_rich(p):
        vals = [.1, .5, .9, .3, .7, .2, .8, .4, .6, .95, .15, .55, .35, .75, .25, .65]
        for i, v in enumerate(vals):
            r, c = divmod(i, 4)
            cell(6 + c * 22, 6 + r * 22, 21, 21, v, 7)
        return
    p.space(120, 100)
    rows, cols = 7, 8
    x0, y0, cw, ch = 16, 22, 12.6, 10.8
    for r in range(rows):
        for c in range(cols):
            up = (r < 4) == (c < 4)                                  # two blocks: genes up in two sample groups
            v = (.74 if up else .24) + .2 * math.sin(r * 2.3 + c * 1.7) * math.cos(c * .9 - r * .4)
            cell(x0 + c * cw, y0 + r * ch, cw - .6, ch - .6, max(0, min(1, v)), 9)
    ink = p.st.muted if p.st.fill != "none" else p.st.ink
    d = ""                                                           # the tree joining the columns
    xs = [x0 + c * cw + cw / 2 - .3 for c in range(cols)]
    for a_, b_ in ((0, 1), (2, 3), (4, 5), (6, 7)):
        d += f"M{xs[a_]:.1f},20 L{xs[a_]:.1f},16 L{xs[b_]:.1f},16 L{xs[b_]:.1f},20 "
    for a_, b_ in ((0, 2), (4, 6)):
        m0, m1 = (xs[a_] + xs[a_ + 1]) / 2, (xs[b_] + xs[b_ + 1]) / 2
        d += f"M{m0:.1f},16 L{m0:.1f},10 L{m1:.1f},10 L{m1:.1f},16 "
    q0, q1 = (xs[0] + xs[3]) / 2, (xs[4] + xs[7]) / 2
    d += f"M{q0:.1f},10 L{q0:.1f},4 L{q1:.1f},4 L{q1:.1f},10"
    p.stroke(d, ink, w=_thin(p, .6))
    for r0, r1, c in ((0, 4, _c(p, "accent_2")), (4, 7, p.color)):      # the row clusters
        p.rect(8, y0 + r0 * ch, 5, (r1 - r0) * ch - .6, 0, p.fill_only(S.mix(c, p.st.bg, .35)))


@glyph("umap", "readouts", "UMAP / clusters", 28, 24, "accent_2", aliases=("tsne", "embedding", "single cell", "scrna-seq"))
def _umap(p):
    import random
    rnd = random.Random(7)
    cols = [p.st.color(k) for k in ("accent_2", "accent", "enzyme", "kinase")]
    for (cx, cy), col in zip(((28, 30), (70, 34), (36, 72), (74, 74)), cols):
        for _ in range(16):
            a, r = rnd.random() * 6.28, rnd.random() ** .5 * 16
            p.circ(cx + r * math.cos(a), cy + r * math.sin(a), 2.4, f'fill="{col}"')


@glyph("blot", "readouts", "Western blot", 30, 22, "neutral", aliases=("western", "immunoblot", "western blot"))
def _blot(p):
    p.rect(2, 2, 96, 96, 2, f'fill="{S.mix(p.color, p.st.bg, .85)}" stroke="{p.st.rule}" stroke-width=".4"')
    for row, ints in ((30, (.9, .7, .3, .1)), (70, (.6, .6, .62, .58))):
        for i, v in enumerate(ints):
            p.rect(10 + i * 22, row - 6, 16, 12, 6, f'fill="{S.mix(p.st.bg, "#1A1A1A", v)}"')


@glyph("gel", "readouts", "Gel", 26, 30, "neutral", aliases=("agarose gel", "dna gel", "pcr product", "electrophoresis"))
def _gel(p):
    # pose: "ladder": true (a ladder lane at the left), "bands": [0.3, 0.55] (heavy bands of one lane, as heights
    # down the gel; a list of lists for several lanes)
    if "ladder" in p.p or "bands" in p.p:
        _lab_gel(p)
        return
    if p.st.outline == "ink" or p.st.fill == "none" or not p.natural:
        # the drawn gel of a plain figure: a pale slab with a hairline, bands in one colour, the ladder at the left
        base = p.color if not p.natural else _c(p, "protein")
        line = p.st.fill == "none"
        p.rect(2, 2, 96, 96, 2, f'fill="{p.st.bg if line else S.mix(base, p.st.bg, .88)}" stroke="{p.st.ink}" '
                                f'stroke-width="{f(p.st.stroke)}"')
        for i in range(5):
            p.rect(8 + i * 18, 6, 14, 4, 0, f'fill="{p.st.ink if line else S.mix(base, p.st.bg, .6)}"')
        for i, ys in enumerate(((20, 34, 50, 70, 86), (40,), (40, 66), (52,), ())):
            for y in ys:
                band = p.st.ink if line else (S.mix(base, p.st.bg, .35) if i == 0 else base)
                p.rect(8 + i * 18, y, 14, 3.5, 0, f'fill="{band}"')
        return
    p.rect(2, 2, 96, 96, 2, f'fill="{S.mix("#1A1A1A", p.st.bg, .15)}"')
    for i in range(5):
        p.rect(8 + i * 18, 6, 14, 5, 0, f'fill="{S.mix("#1A1A1A", p.st.bg, .4)}"')
    for i, ys in enumerate(((20, 34, 50, 70, 86), (40,), (40, 66), (52,), ())):
        for y in ys:
            p.rect(8 + i * 18, y, 14, 3.5, 0, f'fill="{S.lighter(_c(p, "highlight"), .5)}"')


@glyph("spectrum", "readouts", "Histogram", 28, 22, "accent_2", aliases=("histogram", "distribution", "flow histogram"))
def _hist(p):
    _axes(p)
    p.path("M12,90 C30,88 34,20 46,20 C58,20 60,86 74,88 L96,90 Z", p.paint(p.color, alpha=.55))
    p.path("M30,90 C46,88 56,40 66,40 C76,40 78,86 92,88 L96,90 Z", p.paint(_c(p, "accent"), alpha=.55))


@glyph("facs_plot", "readouts", "Flow plot with a gate", 26, 24, "accent_2", aliases=("flow plot", "gate", "facs",
                                                                                "sorting gate", "cytometry plot"))
def _facs_plot(p):
    _axes(p)
    pts = ((30, 70), (36, 62), (28, 58), (40, 72), (44, 64), (34, 76), (48, 58), (24, 66), (38, 54), (46, 74),
           (66, 34), (72, 28), (62, 26), (76, 38), (70, 20), (80, 30), (58, 34), (68, 42), (84, 22), (74, 46))
    for i, (x, y) in enumerate(pts):
        p.circ(x, y, 2.6, f'fill="{p.color if i > 9 else S.mix(p.st.muted, p.st.bg, .35)}"')
    p.out.append(f'<path d="{p.d("M54,14 L90,12 L92,48 L62,52 L52,36 Z")}" fill="none" stroke="{_c(p, "accent")}" '
                 f'stroke-width="{f(max(.5, p.st.line))}" stroke-linejoin="round"/>')


@glyph("radar_chart", "readouts", "Radar chart", 26, 26, "accent_2", aliases=("spider plot", "breadth", "radar"))
def _radar(p):
    p.space(100, 100)
    def spoke(i, r):
        a = i * 2 * math.pi / 5
        return f"{50 + r * math.sin(a):.1f},{50 - r * math.cos(a):.1f}"

    def poly(rs):
        return "M" + " L".join(spoke(i, r) for i, r in enumerate(rs)) + " Z"
    grid = p.st.rule if p.st.fill != "none" else p.st.muted
    for r in (44, 29, 14):
        p.stroke(poly([r] * 5), grid, w=_thin(p, .6))
    for i in range(5):
        p.stroke(f"M50,50 L{spoke(i, 44)}", grid, w=_thin(p, .6))
    for rs, c in (((40, 34, 22, 30, 38), p.color), ((26, 14, 10, 12, 20), _c(p, "accent"))):
        p.out.append(f'<path d="{p.d(poly(rs))}" fill="{c}" fill-opacity="{0 if p.st.fill == "none" else .3}" '
                     f'stroke="{c if p.st.fill != "none" else p.st.ink}" stroke-width="{f(max(.5, p.st.line))}" '
                     f'stroke-linejoin="round"/>')


@glyph("contact_map", "readouts", "Contact map (Hi-C)", 34, 18, "accent", aliases=("hi-c", "tad map", "hic",
                                                                                "3d genome map"))
def _contact_map(p):
    p.space(170, 90)
    c = p.color if p.st.fill != "none" else p.st.ink
    p.path("M4,84 L85,4 L166,84 Z", p.solid(S.mix(c, p.st.bg, .82)))
    for x0, x1, t in ((4, 70, .45), (70, 124, .3), (124, 166, .5), (22, 52, .12), (84, 112, .1)):
        m = (x0 + x1) / 2
        p.path(f"M{x0},84 L{m},{84 - (x1 - x0) / 2 * .987:.1f} L{x1},84 Z", p.fill_only(S.mix(c, p.st.bg, t)))
    p.stroke("M4,84 L166,84", S.darker(c, .3) if p.st.fill != "none" else p.st.ink, w=_thin(p, .8))


@glyph("reads", "readouts", "Sequencing reads", 26, 16, "accent_2", aliases=("aligned reads", "read pile-up",
                                                                          "sequencing coverage", "variants"))
def _reads(p):
    # pose: "helix": true or a colour (an upright helix beside the reads), "thin": true (reads as thin lines
    # with marks in several colours)
    if _on(p.p.get("helix")):
        _lab_helix_reads(p)
        return
    if _on(p.p.get("thin")):
        _lab_reads_thin(p)
        return
    p.space(130, 80)
    c = p.color if p.st.fill != "none" else p.st.bg
    for i, (x, w, dots) in enumerate(((6, 78, (40,)), (30, 84, (52, 92)), (14, 70, (58,)), (46, 78, (70,)))):
        y = 6 + i * 19
        p.path(f"M{x},{y} L{x + w},{y} L{x + w},{y + 11} L{x},{y + 11} Z", p.solid(c, kind="linear"))
        for d in dots:
            p.dot(d, y + 5.5, 3.6, _c(p, "accent"))


@glyph("gauge", "readouts", "Level gauge", 14, 32, "highlight", aliases=("rheostat", "level", "dial", "threshold",
                                                                       "set point"))
def _gauge(p):
    p.space(70, 160)
    p.stroke("M35,16 L35,144 M24,16 L46,16 M24,144 L46,144", p.st.ink, w=max(.5, p.st.line))
    lvl = float(p.p.get("level", .7))
    y = 144 - 128 * max(0, min(1, lvl))
    p.path(f"M22,{y - 11:.1f} L48,{y - 11:.1f} L48,{y + 11:.1f} L22,{y + 11:.1f} Z", p.solid())


@glyph("neural_net", "readouts", "Neural network", 34, 24, "accent_2", aliases=("machine learning", "deep learning",
                                                                             "model training", "classifier", "ai"))
def _neural_net(p):
    # pose: "trained" true | false, "layers" [3, 3, 1], "colors" [input, hidden, output]: a drawn node-and-edge
    # network that reads small (see _b7_net); with none of them, the icon below
    if _b7_net_posed(p.p):
        return _b7_net(p)
    p.space(170, 120)
    layers = ((22, (24, 60, 96)), (66, (14, 44, 76, 106)), (110, (14, 44, 76, 106)), (150, (40, 80)))
    line = p.st.muted
    d = ""
    for (x0, ys0), (x1, ys1) in zip(layers, layers[1:]):
        for y0 in ys0:
            for y1 in ys1:
                d += f"M{x0},{y0} L{x1},{y1} "
    p.stroke(d, line, w=_thin(p, .45))
    for i, (x, ys) in enumerate(layers):
        for y in ys:
            p.circ(x, y, 9, p.solid(p.color if i in (1, 2) else _c(p, "accent") if i == 3 else S.lighter(p.color, .5)))


def _halton(i, b):
    """The i-th number of the base-b low-discrepancy sequence: a fixed, even scatter with no random module."""
    x, fr = 0.0, 1.0
    while i > 0:
        fr /= b
        x += fr * (i % b)
        i //= b
    return x


def _micro_stains(p, v, default):
    """The stain colours a pose value names: one colour or a list of them."""
    v = [v] if isinstance(v, str) else v if isinstance(v, list) else []
    return [S.resolve_color(c, p.st, "accent") for c in v if isinstance(c, str) and c] or default


def _micro_tile(p, x0, y0, side, cols, dens, label="", bar=True, skip=0):
    """One square image tile at (x0, y0), side points wide: a dark ground with stained cells as specks (an even,
    fixed scatter; skip starts later in it, so that two tiles differ)."""
    line = p.st.fill == "none"
    ground = p.st.bg if line else "#0B0B0D"
    edge = p.st.ink if line else (p.st.rule if S.luminance(p.st.bg) < .4 else ground)
    rim = (f'stroke="{edge}" stroke-width="{f(max(.4, p.st.stroke))}"' if edge != ground else 'stroke="none"')
    p.out.append(f'<rect x="{f(x0)}" y="{f(y0)}" width="{f(side)}" height="{f(side)}" fill="{ground}" {rim}/>')
    n = int(10 + 110 * dens)
    k = side / 100
    for i in range(1 + skip, (n // 2 if line else n) + 1 + skip):
        x, y = 6 + 88 * _halton(i, 2), 6 + 88 * _halton(i, 3)
        r = (1.5 + 2.4 * _halton(i, 5)) * k * (.6 if line else 1)
        c = p.st.ink if line else cols[min(len(cols) - 1, int(_halton(i, 7) * len(cols)))]
        p.out.append(f'<circle cx="{f(x0 + x * k)}" cy="{f(y0 + y * k)}" r="{f(r)}" fill="{c}" '
                     f'fill-opacity="{1 if line else .9}"/>')
    lit = p.st.ink if line else "#FFFFFF"
    if bar:
        p.out.append(f'<path d="M{f(x0 + side * .7)},{f(y0 + side * .9)} L{f(x0 + side * .92)},{f(y0 + side * .9)}" '
                     f'fill="none" stroke="{lit}" stroke-width="{f(max(.6, side * .025))}"/>')
    label = str(label or "")[:14]
    if label:
        size = max(3.2, min(side * .14, side * .86 / max(1, len(label)) / .56))
        p.out.append(f'<text x="{f(x0 + side * .06)}" y="{f(y0 + side * .06 + size * .85)}" '
                     f'font-family="{esc(p.st.font)}" font-size="{f(size)}" fill="{lit}">{esc(label)}</text>')


@glyph("micrograph", "readouts", "Micrograph (fluorescence image)", 26, 26, "neutral",
       aliases=("fluorescence image", "microscopy image", "immunofluorescence", "stained cells", "image tile",
                "fluorescence micrograph", "confocal image", "staining", "microscopy"))
def _micrograph(p):
    # a square image tile: a dark ground with stained cells as specks; its colour, if it is given one, is the
    # stain's. pose: "colors" the stains (a list; a colour named twice is twice as frequent), "density" 0-1,
    # "label" a word in the corner, "bar" false for no scale bar
    cols = _micro_stains(p, p.p.get("colors") or p.p.get("colours") or p.p.get("color"),
                         [p.color] if not p.natural else ["#3DAA4A"])
    # "style": "confluent" (a dense lawn of touching cells, uneven in brightness), "labels_side": "left" (the
    # word outside the tile, turned)
    if _lab_micro_posed(p):
        _lab_micro(p, [cols], [p.p.get("label")], _unit(p.p.get("density"), .6), _on(p.p.get("bar", True)))
        return
    side = min(p.w, p.h) * .96
    _micro_tile(p, p.x0 + (p.w - side) / 2, p.y0 + (p.h - side) / 2, side, cols, _unit(p.p.get("density"), .6),
                p.p.get("label"), _on(p.p.get("bar", True)))


@glyph("micrograph_pair", "readouts", "Two micrographs (control over treated)", 20, 41, "neutral",
       aliases=("micrograph pair", "control and treated images", "mock and infected images", "image pair",
                "before and after images", "two image tiles"))
def _micrograph_pair(p):
    # two image tiles, one above the other: the control in one stain, the treated sample with a second stain over
    # it (its colour, if it is given one, is that second stain's). pose: "top" and "bottom" the stains of each
    # tile (a colour or a list), "labels" a word for each, "density" 0-1
    second = p.color if not p.natural else "#3DAA4A"
    top = _micro_stains(p, p.p.get("top"), ["#D7263D"])
    bottom = _micro_stains(p, p.p.get("bottom"), [second, second, top[0]])
    labels = p.p.get("labels") if isinstance(p.p.get("labels"), list) else []
    labels = [str(v) for v in labels[:2]] + ["", ""]
    dens = _unit(p.p.get("density"), .8)
    if _lab_micro_posed(p):              # "style": "confluent", "labels_side": "left": as for micrograph
        _lab_micro(p, [top, bottom], labels, dens, False)
        return
    gap = p.h * .025
    side = min(p.w * .98, (p.h - gap) / 2 - .5)
    x0, y0 = p.x0 + (p.w - side) / 2, p.y0 + (p.h - 2 * side - gap) / 2
    _micro_tile(p, x0, y0, side, top, dens, labels[0], False)
    _micro_tile(p, x0, y0 + side + gap, side, bottom, dens, labels[1], False, skip=40)


@glyph("scatter_pair", "readouts", "Predicted against measured", 30, 30, "accent_2",
       aliases=("predicted vs measured", "parity plot", "calibration plot", "agreement plot", "compare plot",
                "model fit", "predicted against measured", "validation plot"))
def _scatter_pair(p):
    # a framed scatter of one quantity against another, the points along the diagonal. pose: "x" and "y" the
    # axis words (with none the frame fills the box), "trend" false for no line; "frame": "heavy" (or a factor)
    # draws a heavier frame; with "points", "dots": "small" draws them finer
    xl, yl = str(p.p.get("x") or "")[:16], str(p.p.get("y") or "")[:16]
    kf = _b8_frame(p.p)
    fs = max(3.2, min(p.w, p.h) * .15)
    bx, by = (fs * 1.3 if yl else 0), (fs * 1.3 if xl else 0)             # the room the words take, in points
    side = min(p.w - bx, p.h - by) - max(1.0, p.st.line)
    x0 = p.x0 + bx + (p.w - bx - side) / 2
    y0 = p.y0 + (p.h - by - side) / 2
    ink = p.st.ink
    p.out.append(f'<rect x="{f(x0)}" y="{f(y0)}" width="{f(side)}" height="{f(side)}" fill="{p.st.bg}" '
                 f'stroke="{ink}" stroke-width="{f(max(.5, p.st.line) * kf)}"/>')

    def at(u, v):
        return x0 + u * side, y0 + (1 - v) * side
    if _on(p.p.get("trend", True)):
        (xa, ya), (xb, yb) = at(.07, .07), at(.93, .93)
        p.out.append(f'<path d="M{f(xa)},{f(ya)} L{f(xb)},{f(yb)}" fill="none" stroke="{p.st.muted}" '
                     f'stroke-width="{f(max(.4, p.st.line * .8))}" '
                     f'stroke-dasharray="{f(side * .06)} {f(side * .045)}"/>')
    dot = ink if p.st.fill == "none" else p.color
    few = _b7_scatter_points(p.p)        # pose "points": n (3-40): that many, larger as they are fewer
    for u, v in few[0] if few else ((.12, .2), (.2, .12), (.26, .31), (.34, .27), (.4, .47), (.47, .39), (.55, .61),
                                    (.62, .52), (.68, .71), (.75, .7), (.83, .8), (.89, .9), (.3, .43), (.72, .58)):
        x, y = at(u, v)
        p.out.append(f'<circle cx="{f(x)}" cy="{f(y)}" r="{f(max(.6, side * (few[1] if few else .038)))}" '
                     f'fill="{dot}"/>')
    font = f'font-family="{esc(p.st.font)}" text-anchor="middle" fill="{ink}"'
    if xl:
        s = min(fs, side / max(1, len(xl)) / .56)
        p.out.append(f'<text x="{f(x0 + side / 2)}" y="{f(y0 + side + by * .5 + s * .38)}" font-size="{f(s)}" '
                     f'{font}>{esc(xl)}</text>')
    if yl:
        s = min(fs, side / max(1, len(yl)) / .56)
        tx, ty = x0 - bx * .5 + s * .3, y0 + side / 2
        p.out.append(f'<text x="{f(tx)}" y="{f(ty)}" font-size="{f(s)}" transform="rotate(-90 {f(tx)} {f(ty)})" '
                     f'{font}>{esc(yl)}</text>')

# ================================================================== round 7, block B: a columnar tissue strip, a
# node-and-edge network, a bold scatter, a faint zona and a patchy outer layer, plain antigen dots, fuller scenes
def _b7_columnar(q):
    """Pose {"style": "columnar"} on epithelium_section (q: the pose)."""
    return (str(q.get("style") or "").lower().strip() in ("columnar", "column", "tall", "leaf", "elongated")
            or _truthy(q.get("columnar")))


def _b7_tissue_plan(q):
    """Where things lie in the columnar strip (design units, 100 x 110): the cell height, the senescent cells
    (x, y, half-length), the invading rods (x, y, turn) and the y of the gap they enter by."""
    n = _count(q.get("cells") or q.get("rows"), 6, 3, 10) or 6
    ch = 106 / n
    sen = _count(q.get("senescent"), 1, 1, 3)
    homes = {0: (), 1: ((57, 71.5, 20.0),), 2: ((57, 71.5, 17.0), (57, 27.0, 17.0)),
             3: ((57, 60.0, 14.5), (57, 24.0, 14.5), (57, 93.0, 14.5))}[sen]
    yb = 2 + ch * max(1, round(35.4 / ch))                      # the gap between two cells nearest a third down
    tops = [y - half for _x, y, half in homes if y - half > ch * 1.5]
    if tops and yb + 22 > min(tops) and yb - ch >= ch * .9:    # rods end above a senescent cell, not across it
        yb -= ch
    yb2 = 2 + ch * min(n - 1, max(2, round(71 / ch)))
    rods = ((25.5, yb, 3), (42.5, yb + 10.5, 32), (64.5, yb + 16.5, 8), (25.5, yb2, -4), (44, yb - 14, 26),
            (67, yb - 8, -10))
    return ch, homes, rods, yb


def _b7_tissue_parts(q):
    """The call-out parts of the columnar strip, as fractions of the box."""
    ch, homes, rods, yb = _b7_tissue_plan(q)
    k = max(1, min(3, _count(q.get("invaders"), 3, 1, 6) or 3))
    out = {"invader": (rods[0][0] / 100, round(rods[0][1] / 110, 3)),
           "pamps": (rods[k - 1][0] / 100, round(rods[k - 1][1] / 110, 3)),
           "pathogen": (.065, round((yb - 25.4) / 110, 3)), "epithelium": (.255, .4), "layer": (.44, .2)}
    if homes:
        out["senescent"] = (homes[0][0] / 100, round(homes[0][1] / 110, 3))
        out["signals"] = (.84, round((homes[0][1] - 3) / 110, 3))
    for a, b in (("invaders", "invader"), ("invading cell", "invader"), ("bacterium", "invader"),
                 ("bacteria", "invader"), ("microbe", "invader"), ("pamp", "pamps"), ("virus", "pathogen"),
                 ("senescent cell", "senescent"), ("cytokines", "signals"), ("epithelial cell", "epithelium"),
                 ("immune cell", "layer"), ("immune layer", "layer")):
        if b in out:
            out[a] = out[b]
    return out


_LIV_POSED["epithelium_section"] = lambda q: _b7_tissue_parts(q) if _b7_columnar(q) else _liv_tissue_parts(q)


def _b7_turn(pts, cx, cy, deg):
    ca, sa = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return [(cx + x * ca - y * sa, cy + x * sa + y * ca) for x, y in pts]


def _b7_curve(pts):
    """A closed path from a start point and cubic triples."""
    return (f"M{pts[0][0]:.1f},{pts[0][1]:.1f} "
            + " ".join("C" + " ".join(f"{x:.1f},{y:.1f}" for x, y in pts[i:i + 3]) for i in range(1, len(pts), 3))
            + " Z")


def _b7_leaf(cx, cy, a, b, deg, k=0):
    """An elongated cell: narrow at the top, round below; a its half-width, b its half-length, turned by deg."""
    q = _uneven(k * 3 + 1, 1.5)
    pts = ((0, -b), (a * .7 * q, -b * .8), (a * 1.04, -b * .12), (a, b * .38), (a * .95, b * .86), (a * .46, b),
           (0, b), (-a * .46, b), (-a * .95, b * .86), (-a, b * .38), (-a * 1.04, -b * .12), (-a * .7 / q, -b * .8),
           (0, -b))
    return _b7_curve(_b7_turn(pts, cx, cy, deg))


def _b7_epithelium(p):
    """epithelium_section, pose {"style": "columnar"}: a column of tall epithelial cells with oval nuclei; behind
    it elongated cells that overlap one another like leaves, in two staggered files; a senescent cell is a long
    red cell set among them; invaders pass in between two epithelial cells. The other pose keys and the parts
    are those of the plain strip. {"bleed": true | share of the height | [top, bottom]}: the strip runs on past
    its box at both ends, its cells cut straight where it stops; {"graded": true}: each cell paler in its middle."""
    p.space(100, 110)
    line = p.st.fill == "none"
    base = [p.nat("#B4D98B"), "#8CC3CE", "#C9303A", "#F28A2E", "#B8323A"]
    green, blue, red, orange, sig = _pose_colors(p, "colors", base)
    ch, homes, rods, yb = _b7_tissue_plan(p.p)
    n = round(106 / ch)
    nsig = _count(p.p.get("signals"), 6, 1, 14)
    thin = _thin(p, .8)
    et, eb = _b8_bleed(p.p, ch)                  # how far the strip runs past its box, above and below
    graded = _truthy(p.p.get("graded")) and not line and not p.doc.flat and not p.doc.proposed
    mark = len(p.out)

    def core(col, i, own):
        """A nucleus colour: the tissue's own deep tone for the default colours, else the cell's colour, darker."""
        return own if (col == base[i] and p.natural) else S.darker(col, .4)

    def nucleus(x, y, rx, ry, col):
        if line:
            return p.ell(x, y, rx * .8, ry * .8, f'fill="{p.st.ink}"')
        p.ell(x, y, rx, ry, p.fill_only(col, "flat"))

    def tilted(x, y, rx, ry, deg, paint):
        p.out.append(f'<ellipse cx="{f(p.X(x))}" cy="{f(p.Y(y))}" rx="{f(p.sx(rx))}" ry="{f(p.sy(ry))}" '
                     f'transform="rotate({deg:.1f} {f(p.X(x))} {f(p.Y(y))})" {paint}/>')

    def cell(col, dark=.4):
        """A cell's paint: where the style outlines a shape in its own colour, a firmer line of it, so that cells
        that overlap stay apart."""
        if line or p.doc.proposed or p.st.outline != "darker":
            flat = p.solid(col, "flat")
            return re.sub(r'fill="[^"]*"', f'fill="{_b8_grade(p, col)}"', flat, count=1) if graded else flat
        return (f'fill="{_b8_grade(p, col) if graded else col}" stroke="{S.darker(col, dark)}" '
                f'stroke-width="{f(max(.4, p.st.stroke))}" stroke-linejoin="round"')

    m = max(3, round(106 / 21.5))
    pitch = 106 / m
    bb, a = pitch * .61, 7.2
    bcore = core(blue, 1, "#2F7F9A")

    def leaf(x, y, half, k):
        half = min(half, y - 1.2 + (400 if et else 0), 108.8 - y + (400 if eb else 0))
        deg = (5.5, -4, 7, -6, 3)[k % 5]
        p.path(_b7_leaf(x, y, a * _uneven(k * 5, .9), half, deg, k), cell(blue))
        nucleus(x + .4, y + half * .2, 3.2, 3.3, bcore)

    # the far file: half a cell out of step with the near one, and left out where a senescent cell lies
    kt, kb = (math.ceil(et / pitch) + 1 if et else 0), (math.ceil(eb / pitch) + 1 if eb else 0)
    far = [(2 + pitch * (j + 1), bb) for j in range(-kt, m - 1 + kb)]
    far = [(y, h) for y, h in far if not any(sy - sb + 5 < y < sy + sb - 5 for _, sy, sb in homes)]
    for _, sy, sb in homes:                      # a short cell fills what is left under (or over) a senescent one
        for y0, y1 in ((sy + sb - 2, 108.5), (1.5, sy - sb + 2)):
            if 9 < y1 - y0 < pitch * 1.3 and not any(y0 - 3 < y < y1 + 3 for y, _ in far):
                far.append(((y0 + y1) / 2, (y1 - y0) / 2))
    for j, (y, h) in enumerate(sorted(far, reverse=True)):
        leaf(55, y, h, (j - kb) * 2 + 1)
    for x, y, b in homes:                        # a senescent cell: long, waisted, set among the others
        s = b / 20
        xs = max(.86, s)
        pts = ((-1, -20), (3.5, -19.5), (7, -10), (8, -1), (9, 9), (9.5, 16.5), (5.5, 19.2), (1.5, 20.6), (-5, 20.3),
               (-7.2, 17), (-9.6, 12.5), (-7, 7), (-4.6, 3.2), (-3.2, .6), (-7.4, -2), (-8, -7), (-8.6, -14),
               (-5.5, -19.8), (-1, -20))
        p.path(_b7_curve([(x + u * xs, y + v * s) for u, v in pts]), cell(red))
        if not line:                             # the pale line inside its near edge
            hl = [(x + u * xs, y + v * s) for u, v in ((-5.8, -9), (-5.4, -4), (-1.2, -.6), (-2.4, 3.8), (-4.6, 8),
                                                        (-7, 12.5), (-4.6, 16.6))]
            p.stroke(f"M{hl[0][0]:.1f},{hl[0][1]:.1f} " + " ".join(
                "C" + " ".join(f"{u:.1f},{v:.1f}" for u, v in hl[i:i + 3]) for i in (1, 4)),
                S.lighter(red, .5), w=max(.3, thin * .8))
        nucleus(x + 1 * xs, y - 8.5 * s, 3.5 * xs, 5.6 * s, core(red, 2, "#8E1A22"))
    for j in range(m - 1 + kb, -1 - kt, -1):     # the near file, each cell over the one below it
        leaf(43.5, 2 + pitch * (j + .5), bb, j * 2)
    # the epithelium: tall cells side by side in this cut, each with an oval nucleus toward the layer
    gcore = core(green, 0, "#6F9427")
    for i in range(-math.ceil(et / ch), n + math.ceil(eb / ch)):
        y = 2 + i * ch
        p.rect(15, y + .35, 21, ch - .7, r=3.6, paint=cell(green, .26))
        if not line and ch > 9 and not graded:
            p.rect(16.6, y + 1.95, 17.8, ch - 3.9, r=2.6, paint=p.fill_only(S.lighter(green, .28), "flat"))
        nucleus(27.4, y + ch / 2, 3.3, min(5.4, ch * .3), gcore)
    inv = _count(p.p.get("invaders"), 3, 1, 6) or (3 if _truthy(p.p.get("infected")) else 0)
    if inv:                                      # arriving from outside, entering between two cells, passing in
        tip = S.mix(orange, p.st.bg, .45) if not line else p.st.ink
        dy = yb - 37.33
        fy = max(12.0, 12 + dy)                 # the arriving one stays whole, a cell that cuts the strip included
        y0 = min(fy + 10, 33 + dy)
        p.stroke(f"M3,{y0:.1f} C3,{y0 + (39 + dy - y0) * .6:.1f} 6,{37 + dy:.1f} 11,{39 + dy:.1f}", tip,
                 w=max(1.0, p.st.line * 2.2))
        p.path(f"M13.5,{40 + dy:.1f} L8.2,{41.6 + dy:.1f} L10.4,{35.6 + dy:.1f} Z", f'fill="{tip}"')
        for x, y, deg in ((6.5, fy, 58),) + rods[:inv]:
            tilted(x, y, 8.6, 2.9, deg, cell(orange))
    if nsig:                                     # what the tissue gives off: small triangles spreading away
        srcs = [(x + 5.5, y - 3) for x, y, _ in homes] or [(64, 30), (64, 78)]
        offs = ((10, -13), (17, -2), (9, 9), (22, 12), (25, -11), (14, 21), (29, 2), (20, -22), (30, 20), (8, -24),
                (31, -19), (24, 28), (12, 31), (30, 11))
        if homes:                                # beside and above a senescent cell: its name stands below them
            offs = ((9, -10), (16, 0), (10, 10), (20, -9), (17, -18), (22, 9), (27, 1), (10, -19), (25, -18),
                    (31, -8), (19, -28), (30, 11), (29, -26), (16, 18))   # (clear of the last invading rod)
        for i in range(nsig):
            sx_, sy_ = srcs[i % len(srcs)]
            dx, dy = offs[(i // len(srcs) + (5 if i % len(srcs) else 0)) % len(offs)]
            # (short of the strip's right edge beside a senescent cell: a gauge box may stand against it)
            x, y = min(sx_ + dx, 92.5 if homes else 96), min(max(sy_ + dy, 5), 105)
            ang = math.radians((i * 67) % 360)
            pts = [(x + 3.6 * math.cos(ang + t), y + 3.6 * math.sin(ang + t)) for t in (0, 2.3, 3.98)]
            p.path("M" + " L".join(f"{u:.1f},{v:.1f}" for u, v in pts) + " Z",
                   f'fill="{sig if not line else p.st.ink}" stroke="{S.darker(sig, .3) if not line else p.st.ink}" '
                   f'stroke-width="{f(thin * .6)}" stroke-linejoin="round"')
    if et or eb:                                 # cut straight where the strip stops
        _b8_cut(p, mark, -12, -et, 124, 110 + et + eb)


# ---- a network drawn as nodes and edges
def _b7_net_posed(q):
    return any(k in q for k in ("trained", "layers", "colors", "colours")) or str(q.get("style") or "").lower() in (
        "nodes", "drawn", "node-and-edge", "graph")


def _b7_net_layers(v):
    """Pose "layers": [3, 3, 1] or "3-3-1": two to five layers of one to six nodes."""
    if isinstance(v, str):
        v = re.findall(r"\d+", v)
    try:
        out = [max(1, min(6, int(float(n)))) for n in v][:5] if isinstance(v, (list, tuple)) else []
    except (TypeError, ValueError):
        out = []
    return out if len(out) >= 2 else [3, 3, 1]


def _b7_net(p):
    """neural_net with a pose: layers of round nodes, every node joined to each node of the next layer by a thin
    line. {"trained": true} colours the layers (input red, hidden yellow, output green; "colors" names others);
    false leaves every node grey-blue. The nodes are as large as the box allows, so that it reads small."""
    layers = _b7_net_layers(p.p.get("layers"))
    p.space(170, 120)
    k = min(p.w / 170, p.h / 120)
    m, nl = max(layers), len(layers)
    r = min(116 / (m * 2.75), 166 / (nl * 3.3), 20)
    gap = 0 if m == 1 else min((116 - 2 * r) / (m - 1), r * 3.4)
    xs = [r + 2 + (166 - 2 * r) * i / (nl - 1) for i in range(nl)]
    span = xs[1] - xs[0]
    if span > r * 4.6:                               # few layers in a wide box: drawn closer, in the middle
        xs = [85 + (i - (nl - 1) / 2) * r * 4.6 for i in range(nl)]
    spots = [[(x, 60 + (j - (n - 1) / 2) * gap) for j in range(n)] for x, n in zip(xs, layers)]
    line = p.st.fill == "none"
    d = " ".join(f"M{x0:.1f},{y0:.1f} L{x1:.1f},{y1:.1f}" for a, b in zip(spots, spots[1:])
                 for x0, y0 in a for x1, y1 in b)
    lw = max(.2, min(_thin(p, .5), r * k * .2))
    p.stroke(d, p.st.ink if line else S.mix(p.st.ink, p.st.bg, .3), w=lw)
    trained = _truthy(p.p.get("trained")) or bool(p.p.get("colors") or p.p.get("colours"))
    idle = "#C6CDE6" if p.natural else S.mix(p.color, p.st.bg, .55)
    c_in, c_mid, c_out = _pose_colors(p, "colors" if p.p.get("colors") else "colours",
                                      ["#E5282C", "#F5A31B", "#1E9B57"])
    ew = max(.2, min(max(p.st.stroke, .35), r * k * .22))
    for i, layer in enumerate(spots):
        col = (c_in if i == 0 else c_out if i == nl - 1 else c_mid) if trained else idle
        if line:                                     # outlines only: a trained network has its nodes filled
            paint = f'fill="{p.st.ink if trained and i else p.st.bg}" stroke="{p.st.ink}" stroke-width="{f(ew)}"'
        else:
            edge = (p.st.edge or p.st.ink) if p.st.outline == "ink" else S.darker(col, .5)
            paint = f'fill="{col}" stroke="{edge}" stroke-width="{f(ew)}"'
        for x, y in layer:
            p.circ(x, y, r, paint)


# ---- a scatter of a few large points
def _b7_scatter_points(q):
    """Pose "points" on scatter_pair: (the points along the diagonal, a dot's radius as a part of the frame's
    side), or None when the pose does not say."""
    n = _count(q.get("points"), 7, 3, 40)
    if not n or isinstance(q.get("points"), bool) and not q.get("points"):
        return None
    pts = []
    for i in range(n):
        u = .1 + .8 * (i + .5) / n
        v = u + (_halton(i + 1, 3) - .5) * .3 + (.03 if i % 2 else -.03)
        pts.append((u, min(.91, max(.09, v))))
    r = min(.06, max(.03, .15 / math.sqrt(n)))
    return pts, max(.024, r * .68) if _b8_word(q, "dots", "small", "fine", "tiny") else r   # "dots": "small"


# ---- a faint zona, an outer layer in patches, an embryo taller than wide
_B7_FAINT = ("faint", "halo", "pale", "light", "hairline", "barely")


def _b7_zona_faint(p, r, t, outer=None, inner=None):
    """The zona as a barely-there halo: two hairlines in a pale grey, almost nothing between them."""
    line = p.st.fill == "none"
    edge = p.st.rule if line else S.mix(p.st.ink, p.st.bg, .76)
    w = f(max(.25, p.st.stroke * .55))
    ring = f'fill="{p.st.bg if line else S.mix(p.st.ink, p.st.bg, .955)}" stroke="{edge}" stroke-width="{w}"'
    hole = f'fill="{p.st.bg if line else S.mix(p.color, p.st.bg, .965)}" stroke="{edge}" stroke-width="{w}"'
    if outer:
        p.path(outer, ring)
        p.path(inner, hole)
    else:
        p.circ(60, 60, r, ring)
        p.circ(60, 60, r - t * .8, hole)


def _b7_patchy(q):
    return str(q.get("layer") or "").lower().strip() in ("patchy", "patches", "patch", "uneven", "broken", "lumpy")


def _b7_tall(q):
    """Pose "tall": true (a tenth taller than wide) or the ratio of height to width (1-1.4), as the factor the
    widths are drawn at."""
    v = q.get("tall", q.get("aspect"))
    if v is None or v is False:
        return 1
    try:
        ratio = 1.1 if isinstance(v, bool) else float(v)
    except (TypeError, ValueError):
        ratio = 1.1 if _truthy(v) else 1.0
    return 1 if ratio <= 1 else round(1 / min(1.4, ratio), 3)


# (middle of the patch in degrees, clockwise from the right; how many degrees it spans; its thickness)
_B7_PATCHES = ((-92, 25, 5.4), (-58, 17, 4.0), (-27, 27, 6.0), (6, 19, 4.4), (31, 13, 3.6), (57, 17, 4.6),
               (90, 30, 3.4), (123, 15, 4.2), (150, 23, 5.6), (181, 17, 4.2), (209, 25, 5.8), (240, 15, 3.8))


def _b7_patches(p, wall, R, out_r, kx=1):
    """The outer layer of a stretched blastocyst: a hairline wall round the cavity and, along it, thick patches
    of uneven length that swell inward (where its cells lie)."""
    line = p.st.fill == "none"
    k = R / 57.5
    p.path(wall, p.solid(p.st.bg if line else S.mix(p.color, p.st.bg, .93)))
    for mid, span, th in _B7_PATCHES:
        a0, a1 = math.radians(mid - span / 2), math.radians(mid + span / 2)
        rim, belly = [], []
        for i in range(11):
            u = i / 10
            a = a0 + (a1 - a0) * u
            rr = R * out_r(a)
            dip = th * k * math.sin(math.pi * u) ** .7
            rim.append((60 + rr * math.cos(a) * kx, 60 + rr * math.sin(a)))
            belly.append((60 + (rr - dip) * math.cos(a) * kx, 60 + (rr - dip) * math.sin(a)))
        d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in rim + belly[::-1]) + " Z"
        p.path(d, f'fill="{p.st.ink}"' if line else p.solid(kind="flat"))


# ---- plain dots on a dendritic cell's arms
def _b7_plain_dots(p):
    """Pose {"dots": "plain"} on fdc: the paint of a small plain dot ("" when the pose does not ask for it)."""
    if str(p.p.get("dots") or "").lower().strip() not in ("plain", "small", "dot", "flat", "simple"):
        return ""
    return f'fill="{p.st.ink if p.st.fill == "none" else _c(p, "inhibit")}"'



# ---- fuller scenes for vignette: {"detail": "rich"} with "scene" "park" | "home" | "play"
def _b7_tree(t=.5, trunk=.1):
    """A tall tree whose crown has a wavy edge, a thin dark trunk with two branches drawn over it."""
    return [(t, [("P", "M0,-100 C10,-100 15,-92 14,-82 C20,-76 22,-64 18,-56 C25,-48 25,-32 17,-24 "
                       "C12,-18 -12,-18 -17,-24 C-25,-32 -25,-48 -18,-56 C-22,-64 -20,-76 -14,-82 "
                       "C-15,-92 -10,-100 0,-100 Z")]),
            (trunk, [("L", "M0,0 L0,-78 M0,-40 L9,-54 M0,-54 L-8,-68", 1.5)])]


def _b7_cloud():
    return [("white", [("L", "M-34,-12 L34,-12", 22), ("C", -10, -24, 17), ("C", 16, -20, 12)])]


def _b7_sofa(t=.68):
    """A wide low sofa from the front (100 tall, 230 wide: it shows either side of two people standing before
    it): a rounded back, a seat cushion, two fat arms that lean out, short splayed legs."""
    return [(t - .3, [("L", "M-84,-16 L-92,0 M84,-16 L92,0", 5.5)]),
            (t, [("P", "M-68,-100 L68,-100 C84,-100 94,-90 94,-74 L94,-15 L-94,-15 L-94,-74 "
                       "C-94,-90 -84,-100 -68,-100 Z")]),
            (t + .1, [("P", "M-76,-56 L76,-56 C86,-56 86,-30 76,-30 L-76,-30 C-86,-30 -86,-56 -76,-56 Z")]),
            (t - .1, [("P", "M-115,-58 C-115,-74 -104,-80 -94,-77 C-84,-74 -78,-66 -78,-56 L-81,-15 L-108,-15 Z"),
                      ("P", "M115,-58 C115,-74 104,-80 94,-77 C84,-74 78,-66 78,-56 L81,-15 L108,-15 Z")])]


def _b7_fern(t=.5):
    """A pot plant with three fronds, each a stem with small leaves either side."""
    out = []
    for k, (ex, ey, bx) in enumerate(((-24, -84, -4), (5, -100, 8), (28, -76, 22))):
        leaves = []
        for i in range(1, 9):
            u = i / 8.4
            x = (1 - u) ** 2 * 0 + 2 * u * (1 - u) * bx + u * u * ex
            y = -24 + (1 - (1 - u) ** 2) * (ey + 24) * .5 + u * u * (ey + 24) * .5
            side = 5 if i % 2 else -5
            leaves.append(("C", x + side * (1 - u * .4), y, 6.2 - u * 2.6))
        out.append((t + (.16 if k != 1 else 0), leaves + [("L", f"M0,-24 Q{bx},{(ey - 24) / 2:.0f} {ex},{ey}", 1.5)]))
    return out + [(t - .12, [("P", "M-15,-26 L15,-26 L11,0 L-11,0 Z")])]


def _b7_rich(q):
    return (str(q.get("detail") or "").lower().strip() in ("rich", "full", "fuller", "editorial", "high", "detailed")
            or q.get("detail") is True)


_B7_SCENES = {}


def _b7_scene(q, name, sc):
    """The fuller drawing of a vignette scene when the pose asks for it ("detail": "rich"), else sc. Each is the
    plain scene's subject at an illustration's level of detail: flat shapes in a few tones of one colour."""
    if not _b7_rich(q):
        return sc
    key = name if name in _ILL_SCENES else _ILL_SCENE_NAMES.get(name, "park")
    if not _B7_SCENES:
        _B7_SCENES.update(_b7_build_scenes())
    return _B7_SCENES.get(key, sc)


def _b7_build_scenes():
    def put(props, layers, x, y, h, front=False, flip=False):
        for tn, shapes in layers:
            props.append((_ill_at(shapes, x, y, h / 100, flip), 0, 0, 0, tn, {"front": front}))

    # a family in a park: trees either side, a far skyline, clouds, a bench, people walking a dog, a balloon
    park = []
    put(park, _b7_cloud(), 96, 32, 20)
    put(park, _b7_cloud(), 66, 44, 14, flip=True)
    park.append(([("P", _ill_box(42, 66, 100, 114) + " " + _ill_box(106, 36, 130, 114))], 0, 0, 0, .9))
    park.append(([("P", "M72,52 L101,40 L101,114 L72,114 Z")], 0, 0, 0, .8))
    park.append(([("P", " ".join(_ill_box(x, y, x + 4, y + 7) for x, y in (
        (66, 70), (86, 56), (86, 68), (110, 42), (118, 42))))], 0, 0, 0, "white"))
    put(park, _b7_tree(.7, .7), 45, 112, 56)
    put(park, _b7_tree(.4, .1), 24, 114, 92)
    put(park, _b7_tree(.8, .2), 139, 112, 50)
    put(park, _b7_tree(.6, .1), 122, 112, 64)
    park.append(([("P", "M5,110 L147,110 C153,118 149,134 134,134 L14,134 C2,134 0,118 5,110 Z")], 0, 0, 0, .7))
    park.append(([("P", "M2,122 L150,122 C151,128 146,134 134,134 L14,134 C4,134 1,128 2,122 Z")], 0, 0, 0, .8))
    park.append(([("L", "M14,128 L24,128 M34,128 L44,128 M54,128 L64,128 M74,128 L84,128 M94,128 L104,128 "
                        "M114,128 L124,128 M134,128 L140,128", 1.1)], 0, 0, 0, "white"))
    put(park, [(.4, _ill_bench()[0][1])], 17, 119, 13)
    park.append(([("C", 96, 110, 7), ("C", 104, 111, 5.5)], 0, 0, 0, .6))
    park.append(("person", 94, 117, 26, .3, {"kind": "child", "pose": "walk"}))
    park.append(("person", 111, 117, 40, .3, {"pose": "walk"}))
    park.append(([("L", "M115.6,97.5 L128,110", .8)], 0, 0, 0, .3))
    park.append(("dog", 131, 117, 9, 0))
    park.append(([("L", "M77.5,109 C79.5,103 78,97 80.5,91", .6)], 0, 0, 0, .2, {"front": True}))
    park.append(([("P", _ill_oval(81, 84.5, 4.6, 6.2) + " M79.6,91.8 L82.4,91.8 L81,89.6 Z")], 0, 0, 0, "accent",
                 {"front": True}))
    # a couple at home: a sofa behind them, a side table with a plant and books, a clock on the wall
    home = [([("P", _ill_oval(76, 113, 68, 8.5))], 0, 0, 0, .7)]
    put(home, [(tn if tn == "white" else .5, sh) for tn, sh in _ill_clock("12:15")], 121, 37, 13)
    put(home, _b7_sofa(.66), 66, 111, 56)
    put(home, [(tn + .55, sh) for tn, sh in _ill_cabinet()], 131, 114, 27)
    put(home, _b7_fern(.5), 125, 87, 31)
    home.append(("books", 139, 87, 6, .2))
    # two children and a ball
    play = [([("P", _ill_oval(54, 91, 46, 6.5))], 0, 0, 0, .7), ("ball", 95, 96, 18, 0, {"front": True})]
    return {
        "park": {"size": (152, 136),
                 "blob": "M14,134 C2,134 -2,116 6,102 C-6,80 -2,40 16,26 C28,14 46,18 54,30 C60,10 84,0 104,6 "
                         "C124,10 138,28 138,46 C150,58 154,80 146,98 C154,114 148,134 134,134 Z",
                 "props": park,
                 "people": [("adult", 43, 126, 57, "stand"), ("adult", 59, 126, 59, "stand"),
                            ("child", 29, 127, 34, "stand"), ("child", 73, 127, 33, "stand")], "halo": .5},
        "home": {"size": (150, 124),
                 "blob": "M30,36 C44,10 84,0 108,14 C134,30 142,60 132,86 C126,104 100,112 70,112 "
                         "C40,112 14,104 12,82 C10,62 20,50 30,36 Z",
                 "props": home,
                 "people": [("adult", 55, 116, 86, "stand"), ("adult", 80, 116, 90, "stand"),
                            ("child", 104, 116, 50, "stand")],
                 "n": 2, "halo": .5},
        "play": {"size": (112, 100),
                 "blob": "M24,28 C42,8 80,8 94,28 C108,48 106,74 90,86 C72,98 36,98 20,84 C4,70 8,46 24,28 Z",
                 "props": play,
                 "people": [("child", 36, 93, 68, "walk"), ("child", 66, 93, 58, "wave"),
                            ("child", 14, 93, 44, "stand")],
                 "n": 2, "core": (8, 22, 106, 100), "halo": .5},
    }


# ================================================================== round 8, block B: flat figures with arms
# out, pills in a bundle, a stem-loop in a particle and the particle's parts as marks for a key, a strip of
# tissue that runs off its box
def _b8_word(q, key, *words):
    return str(q.get(key) or "").lower().strip().replace("-", "_").replace(" ", "_") in words


def _b8_person_shapes(arms="down", child=False):
    """A flat figure in an 84 x 150 box: a round head clear of the body, a broad trunk that narrows to the hips,
    two straight legs a little apart, the arms as short bars: "down" (sloping away from the body), "out" (held
    out level, the hands dropping), "up" (raised)."""
    if child:                                   # a larger head on a shorter body
        head, top, hip, foot = ("C", 42, 17, 15), 38, 97, 143.2
    else:
        head, top, hip, foot = ("C", 42, 12.5, 12), 29, 90, 143.2
    body = (f"M30,{top} L54,{top} C60,{top} 63,{top + 3} 63,{top + 8} L57.5,{hip} L26.5,{hip} "
            f"L21,{top + 8} C21,{top + 3} 24,{top} 30,{top} Z")
    legs = ("L", f"M34,{hip - 4} L34,{foot} M50,{hip - 4} L50,{foot}", 13.4)
    sh = top + 5.6
    if arms == "out":
        arm = f"M25,{sh} L9,{sh + 2.4} L6.4,{sh + 11} M59,{sh} L75,{sh + 2.4} L77.6,{sh + 11}"
    elif arms == "up":
        arm = f"M24.5,{sh + 1.5} L9.5,{sh - 19} M59.5,{sh + 1.5} L74.5,{sh - 19}"
    else:
        arm = f"M25,{sh} L9,{sh + 39} M59,{sh} L75,{sh + 39}"
    return [head, ("P", body), legs, ("L", arm, 10.4)]


@glyph("person_flat", "organisms", "Person (flat figure)", 16, 28.6, "accent_2",
       aliases=("flat person", "flat figure", "arms-out person", "person with arms out", "contact", "subject",
                "individual", "stick person"))
def _b8_person_flat(p):
    """A person as journals' diagrams of contacts and cohorts draw one: flat, one colour, no line: a round head,
    a trunk, short arms, legs apart. pose: {"arms": "down" | "out" | "up"} ("pose": "arms_out" says the same),
    {"kind": "child"}. Where shapes are outlines only it is one outline round the whole figure."""
    q = p.p
    arms = "down"
    for key in ("arms", "pose", "stance"):
        if _b8_word(q, key, "out", "arms_out", "open", "wide", "t", "spread", "held_out"):
            arms = "out"
        elif _b8_word(q, key, "up", "arms_up", "raised", "wave", "waving"):
            arms = "up"
    pen = _inset(p, 84, 150, foot=True)
    pen.space(84, 150)
    fill, edge, ew = _ill_tones(pen, p.color, p.st.bg)(0)
    _ill_put(pen, _b8_person_shapes(arms, _b8_word(q, "kind", "child", "kid", "small")), fill, edge, ew)


# ---- short pills in a bundle
def _b8_short_pills(q):
    return any(_b8_word(q, key, "short", "stubby", "mixed", "rounded", "round", "pale") for key in ("pills", "style"))


# (middle x, middle y, the turn from upright in degrees, half-length between the round ends, thickness, colour)
_B8_PILLS = ((35, 41, 22, 22, 17, "#BFD6F0"), (17, 57, 30, 3, 17.5, "#F6DCCB"), (20, 41, -40, 5, 18, "#CFE3B4"),
             (51, 31, 30, 5, 15.5, "#F7EBDD"), (42, 41, -12, 4, 16.5, "#6FA63A"), (78, 38, 15, 18, 17.5, "#E0651C"),
             (57, 54, 17, 22, 17.5, "#F6C65A"), (66, 77, -26, 7.5, 17, "#5E9A2E"))


def _b8_bundle(p):
    """drug_bundle, pose {"pills": "short"}: pills of unlike lengths, most of them short and fat, pale, each
    inside a dark line and lit along one side, fanned out and held by a wide white band."""
    p.space(100, 100)
    ink = p.st.fill == "none"
    n = int(_lab_num(p, "count", 8, 4, 8))
    tones = [c for *_, c in _B8_PILLS] if p.natural else [
        S.lighter(p.color, t_) if t_ > 0 else S.darker(p.color, -t_) for t_ in (.6, .75, .5, .8, -.05, -.2, .3, .1)]
    cols = _micro_stains(p, p.p.get("colors") or p.p.get("colours"), tones)
    k = p.sx(1)
    ow = max(.35, min(_thin(p, 1.25), k * 1.5))
    dark = p.st.ink if ink else S.mix(p.st.ink, p.st.bg, .22)

    def pill(x0, y0, x1, y1, th, col, lit=True):
        d = f"M{x0:.1f},{y0:.1f} L{x1:.1f},{y1:.1f}"
        _lab_raw(p, d, dark, th * k + 2 * ow, "round")
        _lab_raw(p, d, p.st.bg if ink else col, th * k, "round")
        if lit and not ink and th * k > 2.4:        # paler along its middle: the pill is round
            _lab_raw(p, d, S.mix(col, "#FFFFFF", .2), th * k * .56, "round")
            _lab_raw(p, d, S.mix(col, "#FFFFFF", .4), th * k * .24, "round")
    keep = sorted(range(len(_B8_PILLS)), key=lambda i: (3, 6, 0, 5, 2, 7, 4, 1).index(i))[:n]
    for j, i in enumerate(sorted(keep)):
        x, y, deg, half, th, _ = _B8_PILLS[i]
        a = math.radians(deg)
        ux, uy = math.sin(a) * half, -math.cos(a) * half
        pill(x - ux, y - uy, x + ux, y + uy, th, cols[i % len(cols)] if p.natural else cols[j % len(cols)])
    pill(30, 54.5, 73, 56, 19, p.st.bg if ink else "#CDCDCD", lit=False)
    for i in range(0 if ink else 6):                 # the band's sheen: grey at its two ends, white between
        u = 2.2 + i * 2.5
        _lab_raw(p, f"M{30 + u:.1f},{54.5 + u * .035:.2f} L{73 - u:.1f},{56 - u * .035:.2f}",
                 S.mix("#CDCDCD", "#FDFDFD", (i + 1) / 6), k * 19, "butt")


# ---- a dose as a triangle with its number
@glyph("dose_mark", "symbols", "Dose mark (a triangle, with its number)", 9, 8.4, "accent",
       aliases=("dose triangle", "dose", "dosing mark", "injection mark", "treatment mark"))
def _b8_dose_mark(p):
    """A dose in a schedule: a filled triangle standing on its base, the dose's number in white low inside it.
    pose: {"n": 25 (the number; none: a plain triangle), "dir": "down" (a second agent: point down, grey unless
    the element has its own colour)}."""
    q = p.p
    down = any(_b8_word(q, key, "down", "inverted", "second") for key in ("dir", "direction", "point", "kind"))
    line = p.st.fill == "none"
    col = (S.mix(p.st.ink, p.st.bg, .3) if p.natural else p.color) if down else p.color
    pen = _inset(p, 100, 93)
    pen.space(100, 93)
    d = "M3,3 L97,3 L50,91 Z" if down else "M50,2 L97,90 L3,90 Z"
    pen.path(d, f'fill="{p.st.bg}" stroke="{p.st.ink}" stroke-width="{f(max(.4, p.st.stroke))}" '
                f'stroke-linejoin="round"' if line else f'fill="{col}"')
    n = q.get("n", q.get("number", q.get("dose", q.get("label"))))
    s = "" if n is None or isinstance(n, bool) else (str(int(n)) if isinstance(n, float) and n == int(n) else str(n))
    s = s.strip()[:4]
    if s:                                            # the number sits where the triangle is widest, inside it
        u = min(42.0, 89.7 / (.8 + .58 * len(s)))
        pen.text(50, 7 + u * .37 if down else 86 - u * .35, s, size=pen.sx(u),
                 color=p.st.ink if line else S.text_on(col, p.st))


# ---- a scatter's frame
def _b8_frame(q):
    """scatter_pair, pose "frame": "heavy" | a factor: how much heavier than the style's line the frame is drawn
    (1 when the pose does not say)."""
    fr = q.get("frame")
    if isinstance(fr, (int, float)) and not isinstance(fr, bool):
        return max(.5, min(3.0, float(fr)))
    return 1.7 if _b8_word(q, "frame", "heavy", "bold", "thick") else 1.0


# ---- a strip of tissue that runs past its box, and cells paler in their middle
def _b8_bleed(q, ch):
    """Pose "bleed" on the columnar strip: how far (design units of a 110-high strip) it is drawn past its box
    above and below. true: about a cell and a half, so that a cell is cut; a number: that share of the height;
    [top, bottom]: one for each end; "top" / "bottom": one end only."""
    v = q.get("bleed", q.get("runs_off", q.get("overflow")))
    auto = ch * 1.45 - 2

    def one(x):
        if isinstance(x, bool) or x is None:
            return auto if x else 0.0
        try:
            return max(0.0, min(2.0, float(x))) * 110
        except (TypeError, ValueError):
            return auto if _truthy(x) else 0.0
    if isinstance(v, (list, tuple)) and len(v) == 2:
        return one(v[0]), one(v[1])
    if isinstance(v, str) and v.lower().strip() in ("top", "up", "above"):
        return auto, 0.0
    if isinstance(v, str) and v.lower().strip() in ("bottom", "down", "below"):
        return 0.0, auto
    return one(v), one(v)


def _b8_grade(p, col):
    """A paint for a cell that is paler in its middle and its own colour at the edge."""
    key = f"b8g-{col.lstrip('#')}"
    if key not in p.doc.defs:
        k = .45 if S.luminance(col) < .42 else 1.0           # a deep colour stays deep
        p.doc.defs[key] = (f'<radialGradient id="{key}" cx="0.5" cy="0.46" r="0.62">'
                           f'<stop offset="0" stop-color="{S.lighter(col, .4 * k)}"/>'
                           f'<stop offset="0.5" stop-color="{S.lighter(col, .2 * k)}"/>'
                           f'<stop offset="1" stop-color="{S.darker(col, .05)}"/></radialGradient>')
    return f"url(#{key})"


def _b8_cut(p, mark, x, y, w, h):
    """Clip what the pen has drawn since mark to a box (design units)."""
    cid = p.doc.uid("tb")
    p.doc.defs[cid] = (f'<clipPath id="{cid}"><rect x="{f(p.X(x))}" y="{f(p.Y(y))}" width="{f(p.sx(w))}" '
                       f'height="{f(p.sy(h))}"/></clipPath>')
    p.out[mark:] = [f'<g clip-path="url(#{cid})">'] + p.out[mark:] + ["</g>"]


# ---- a stem-loop as the cargo of a particle, and the particle's parts as marks
def _b8_hairpin(q):
    return _b8_word(q, "cargo", "hairpin", "stem_loop", "stemloop", "reporter", "loop", "rna_hairpin")


def _b8_stem_loop(p, x, y, h, w, color, lw, rungs=4):
    """A stem with rungs and a round loop on top, standing on (x, y), h tall, the stem w wide."""
    r = w * .95
    top = y - h + 2 * r
    d = (f"M{x - w / 2:.1f},{y:.1f} L{x - w / 2:.1f},{top:.1f} M{x + w / 2:.1f},{y:.1f} L{x + w / 2:.1f},{top:.1f} "
         + " ".join(f"M{x - w / 2:.1f},{y - (y - top) * (i + .6) / rungs:.1f} "
                    f"L{x + w / 2:.1f},{y - (y - top) * (i + .6) / rungs:.1f}" for i in range(rungs)))
    p.stroke(d, color, w=lw)
    a0 = math.asin(min(1, w / 2 / r))
    cy = top - r * math.cos(a0)
    turns = [a0 + (2 * math.pi - 2 * a0) * i / 16 for i in range(17)]
    pts = [(x + r * math.sin(a), cy + r * math.cos(a)) for a in turns]
    p.stroke("M" + " L".join(f"{u:.1f},{v:.1f}" for u, v in pts), color, w=lw)


def _b8_cargo(p, col, ink, beads):
    """coronavirus (shaded, with its proteins), pose {"cargo": "hairpin"}: three N lumps touching in a row on
    a short RNA, which ends in a stem-loop beside them ("colors": {"cargo": ...} its colour). Returns where the
    lumps lie."""
    lumps = ((39.5, 63), (52.7, 63), (65.9, 63))
    own = p.p.get("colors") if isinstance(p.p.get("colors"), dict) else {}
    own = {str(k_).strip().lower(): v for k_, v in own.items()}
    blue = own.get("cargo") or own.get("hairpin") or own.get("reporter") or p.p.get("cargo_color")
    blue = p.st.ink if ink else S.resolve_color(blue, p.st, "neutral") if isinstance(blue, str) and blue else "#2F5FB0"
    lw = max(.5, p.st.line)
    if beads:
        p.stroke("M31,63 L77.5,63", (col("N", _VIRION_COLORS["N"])) if not ink else p.st.ink, w=lw)
    p.stroke("M72,63 L79.6,63", blue, w=lw)
    _b8_stem_loop(p, 77.5, 63, 24, 4.2, blue, max(.4, lw * .85))
    return lumps


_B8_PART_NAMES = {"s": "S", "spike": "S", "m": "M", "membrane": "M", "e": "E", "envelope": "E", "n": "N",
                  "nucleocapsid": "N", "bead": "N", "rna": "RNA", "grna": "RNA", "genome": "RNA", "zigzag": "RNA",
                  "hairpin": "HP", "reporter": "HP", "cargo": "HP", "stem_loop": "HP", "stem-loop": "HP"}


@glyph("virion_part", "microbes", "Part of an enveloped virus (a mark for a key)", 10, 10, "pathogen",
       aliases=("virus part", "structural protein mark", "virion protein", "virion key mark"))
def _b8_virion_part(p):
    """One part of the detailed particle, alone and upright, as the particle draws it: for a key beside it.
    pose: {"part": "S" | "M" | "E" | "N" | "gRNA" | "hairpin"}; its colour is the element's, else the part's
    own in the particle; "line": the colour of the RNA a hairpin stands on."""
    part = _B8_PART_NAMES.get(str(p.p.get("part") or p.p.get("protein") or "S").lower().strip(), "S")
    ink = p.st.fill == "none"
    own = p.natural or p.color.lower() == _c(p, "pathogen").lower()
    q = _inset(p, 100, 100)

    def flat(c):
        return q.solid(c) if ink else f'fill="{c}"'

    def pick(default):                           # pose "colors" names the part as the particle does
        name = {"S": "spikes", "M": "membrane protein", "E": "envelope protein", "N": "nucleocapsid",
                "RNA": "genome", "HP": "hairpin"}[part]
        return p.st.ink if ink and part in ("RNA", "HP") else p.part(name, p.nat(default) if own else p.color)
    lw = max(.45, q.sx(6.5))
    if part == "S":                                  # the flared club, its scalloped top up
        pts = ((-3.2, 3), (-7.4, 12.5), (-8.4, 15.5), (-5.6, 17.6), (-3.6, 16.2), (-2, 18.6), (2, 18.6), (3.6, 16.2),
               (5.6, 17.6), (8.4, 15.5), (7.4, 12.5), (3.2, 3), (2.4, 1.6), (-2.4, 1.6), (-3.2, 3))
        z = [(50 + u * 5.2, 96 - (v - 1.6) * 5.3) for u, v in pts]
        d = (f"M{z[0][0]:.1f},{z[0][1]:.1f} L{z[1][0]:.1f},{z[1][1]:.1f} "
             + " ".join("C" + " ".join(f"{x:.1f},{y:.1f}" for x, y in z[i:i + 3]) for i in (2, 5, 8))
             + f" L{z[11][0]:.1f},{z[11][1]:.1f} C" + " ".join(f"{x:.1f},{y:.1f}" for x, y in z[12:15]) + " Z")
        sc = pick(_VIRION_COLORS["S"])
        q.path(d, flat(sc))
        if q.rich and not ink:                       # drawn large: the three heads of the trimer, its stalk, its anchor
            ln = _tn(p, sc, -.16)
            q.stroke("M31.3,18.5 C34,28 38,34 42,40", ln, w=_thin(q, .7))
            q.stroke("M68.7,18.5 C66,28 62,34 58,40", ln, w=_thin(q, .7))
            q.stroke("M50,44 L50,88", _tn(p, sc, -.08), w=_thin(q, .7))
            _fl(q, "M37.5,88 L62.5,88 L62.5,96 L37.5,96 Z", _tn(p, sc, -.12))
    elif part == "M":                                # the rounded bar, upright
        q.rect(34, 6, 32, 88, r=14, paint=flat(pick(_VIRION_COLORS["M"])))
    elif part == "E":                                # the small triangle
        q.path("M24,76 L76,76 L50,30 Z", flat(pick(S.darker(_VIRION_COLORS["E"], .1))))
    elif part == "N":                                # the rounded lump
        nc = pick(S.mix(_VIRION_COLORS["N"], p.st.bg, .2))
        q.rect(12, 12, 76, 76, r=24, paint=flat(nc) if ink else
               f'fill="{nc}" stroke="{S.darker(nc, .12)}" stroke-width="{f(max(.3, p.st.stroke * .5))}"')
    elif part == "RNA":                              # the genome's zigzag
        q.stroke("M4,72 L14,30 L26,72 L38,30 L50,72 L62,30 L74,72 L86,30 L96,72",
                 pick(S.mix(p.st.ink, p.st.bg, .55)), w=lw)
    else:                                            # a short RNA that ends in a stem-loop
        line = _pose_col(p, "line", _VIRION_COLORS["N"]) if not ink else p.st.ink
        q.stroke("M2,86 L62,86", line, w=lw)
        blue = pick("#2F5FB0")
        q.stroke("M56,86 L78,86", blue, w=lw)
        _b8_stem_loop(q, 72, 86, 78, 13, blue, max(.4, lw * .85), rungs=3)



# ================================================================== genetic parts (SBOL Visual)
# One geometry for every part (the corpus's rule: one height for all parts in a row): the DNA baseline runs at
# y = 60; box parts (coding sequence, engineered region, operator) span 38-82, centred on it; marks that stand on
# the DNA (promoter, terminator, RBS, primer, guide) rise from it to at most y = 10. A layout that puts a label in a
# part centres it on BASE (and, for a coding sequence, on the body left of the head: cds_head()).
BASE = 60
BOX = (38, 82)


def _bl(p):
    """The DNA baseline through a genetic part."""
    p.stroke(f"M0,{BASE} L100,{BASE}", p.st.ink, w=max(.5, p.st.line))


def cds_head(w, h):
    """The arrowhead length (pt) of a coding sequence w x h pt: a fixed angle, whatever the part's width."""
    body = h * (BOX[1] - BOX[0]) / 100
    return min(w * .3, body * .62)


def _ink(p):
    return p.color if p.st.fill != "none" else p.st.ink


@glyph("promoter", "genetic", "Promoter", 14, 22, "accent", baseline=True, aliases=("pro", "p", "cag", "cmv", "ef1a"))
def _promoter(p):
    _bl(p)
    c = _ink(p)
    p.stroke(f"M16,{BASE} L16,18 L74,18", c, w=max(.7, p.st.line * 1.3))
    p.path("M70,6 L94,18 L70,30 Z", f'fill="{c}"')


@glyph("cds", "genetic", "Coding sequence", 40, 22, "protein", baseline=True,
       aliases=("coding sequence", "orf", "open reading frame", "transgene"))
def _cds(p):
    head = cds_head(p.w, p.h) * 100 / p.w
    y0, y1 = BOX
    p.path(f"M0,{y0} L{100 - head},{y0} L100,{BASE} L{100 - head},{y1} L0,{y1} Z")


@glyph("rbs", "genetic", "Ribosome binding site", 12, 22, "highlight", baseline=True,
       aliases=("ribosome binding site", "kozak", "shine dalgarno"))
def _rbs(p):
    _bl(p)
    p.path(f"M12,{BASE} C12,22 88,22 88,{BASE} Z")


@glyph("terminator", "genetic", "Terminator", 12, 22, "inhibit", baseline=True, aliases=("term", "stop", "t"))
def _terminator(p):
    _bl(p)
    c = _ink(p)
    p.stroke(f"M50,{BASE} L50,20 M16,20 L84,20", c, w=max(.7, p.st.line * 1.4))


@glyph("operator", "genetic", "Operator", 12, 22, "tf", baseline=True, aliases=("operator site", "binding site", "tre", "uas"))
def _operator(p):
    p.rect(12, 44, 76, 32, 0)
    _bl(p)


@glyph("insulator", "genetic", "Insulator", 14, 22, "neutral", baseline=True, aliases=("boundary element",))
def _insulator(p):
    p.rect(6, BOX[0], 88, BOX[1] - BOX[0], 0, f'fill="{p.st.bg}" stroke="{p.st.ink}" stroke-width="{f(max(.5, p.st.line))}"')
    p.rect(24, 50, 52, 20, 0)
    _bl(p)


@glyph("origin", "genetic", "Origin of replication", 14, 22, "neutral", baseline=True, aliases=("ori", "origin"))
def _origin(p):
    _bl(p)
    p.circ(50, BASE, 30)


@glyph("primer_binding", "genetic", "Primer binding site", 14, 22, "accent_2", baseline=True, aliases=("primer", "pbs"))
def _primer(p):
    _bl(p)
    p.stroke(f"M8,{BASE - 14} L90,{BASE - 14} L72,{BASE - 28}", _ink(p), w=max(.6, p.st.line * 1.2))


@glyph("restriction_site", "genetic", "Restriction site", 10, 22, "neutral", baseline=True,
       aliases=("cut site", "ecori", "bamhi", "restriction enzyme site"))
def _restriction(p):
    _bl(p)
    p.stroke(f"M50,{BASE - 24} L50,{BASE + 24}", p.st.ink, w=max(.6, p.st.line * 1.2))


@glyph("recombination_site", "genetic", "Recombination site", 12, 22, "highlight", baseline=True,
       aliases=("loxp", "frt", "lox", "attb", "attp", "recombinase site"))
def _recomb(p):
    _bl(p)
    p.path(f"M18,{BOX[0]} L84,{BASE} L18,{BOX[1]} Z")


@glyph("polyA", "genetic", "PolyA site", 16, 22, "neutral", baseline=True, aliases=("polya", "poly a", "pa", "bgh pa", "sv40 pa"))
def _polya(p):
    _bl(p)
    size = min(p.h * .26, p.w * .3)
    p.out.append(f'<text x="{f(p.X(50))}" y="{f(p.Y(BASE - 8))}" font-family="{esc(p.st.font)}" font-size="{f(size)}" '
                 f'font-weight="bold" text-anchor="middle" fill="{p.st.ink}">AAA</text>')


@glyph("itr", "genetic", "ITR / LTR", 12, 22, "neutral", baseline=True, aliases=("ltr", "inverted terminal repeat", "long terminal repeat"))
def _itr(p):
    _bl(p)
    p.path(f"M22,{BASE} L22,30 C22,18 78,18 78,30 L78,{BASE} Z", p.paint(S.mix(p.color, p.st.bg, .3)))


@glyph("engineered_region", "genetic", "Engineered region", 30, 22, "neutral", baseline=True,
       aliases=("region", "cassette", "insert", "element", "p2a", "t2a", "ires", "linker"))
def _engineered(p):
    p.rect(0, BOX[0], 100, BOX[1] - BOX[0], 0,
           f'fill="{S.mix(p.color, p.st.bg, .55) if p.st.fill != "none" else p.st.bg}" stroke="{S.darker(p.color, .3) if p.st.fill != "none" else p.st.ink}" '
           f'stroke-width="{f(max(.5, p.st.stroke))}"')


@glyph("utr", "genetic", "UTR", 12, 22, "neutral", baseline=True, aliases=("5' utr", "3' utr", "untranslated region", "wpre"))
def _utr(p):
    p.rect(0, 47, 100, 26, 0)
    _bl(p)


@glyph("sgrna_site", "genetic", "sgRNA target", 14, 22, "rna", baseline=True, aliases=("guide", "grna", "sgrna", "protospacer", "pam"))
def _sgrna(p):
    _bl(p)
    c = _ink(p)
    p.stroke(f"M8,{BASE - 22} L80,{BASE - 22}", c, w=max(.8, p.st.line * 1.6))
    p.path(f"M76,{BASE - 32} L96,{BASE - 22} L76,{BASE - 12} Z", f'fill="{c}"')
    p.stroke(f"M50,{BASE - 14} L50,{BASE + 16}", p.st.ink, w=max(.5, p.st.line), dash="1.5 1.5")


@glyph("crispr_array", "genetic", "CRISPR array", 40, 22, "rna", baseline=True,
       aliases=("repeat-spacer array", "crispr locus", "direct repeats", "spacers"))
def _crispr_array(p):
    """A CRISPR array: repeats (diamonds) between spacers (boxes) of their own colours. pose: "colors": {"gene"
    (the repeats), "accent_2", "pathogen", "kinase" (the spacers)}."""
    _bl(p)
    cols = (_c(p, "accent_2"), _c(p, "pathogen"), _c(p, "kinase"), _c(p, "accent"))
    rep = p.part("gene", S.tone(p.st.color("neutral"), .12 if p.st.dark else -.2))
    for i in range(4):
        x = 10 + i * 24
        p.path(f"M{x},{BASE} L{x + 5},{BASE - 14} L{x + 10},{BASE} L{x + 5},{BASE + 14} Z", p.solid(rep))
        if i < 3:
            p.rect(x + 12, BASE - 10, 10, 20, 0, p.solid(cols[i], kind="linear"))


# ================================================================== sequence-map elements
@glyph("end", "genetic", "Repeat end of a mobile element", 9, 22, "accent_2", baseline=True,
       aliases=("te", "ir", "tir", "repeat end", "transposon end", "terminal inverted repeat", "te end"))
def _repeat_end(p):
    # the end of a transposon as maps draw it: a pale square over the DNA line and one under it
    _bl(p)
    ink = p.st.fill == "none"
    pale = S.mix(p.color, p.st.bg, .5)
    paint = (f'fill="{p.st.bg if ink else pale}" stroke="{p.st.ink if ink else pale}" '
             f'stroke-width="{f(max(.3, p.st.stroke * .6))}"')
    p.rect(8, 28, 84, 27, 0, paint)
    p.rect(8, 65, 84, 27, 0, paint)


@glyph("rna_fold", "nucleic", "Folded RNA (three stems)", 34, 28, "rna",
       aliases=("multi-branch rna", "branched rna fold", "rna secondary structure", "structured rna", "ncrna fold",
                "three-way junction", "cloverleaf"))
def _rna_fold(p):
    # a strand that runs in from the left and folds into three stems round one junction, then runs out
    # pose: "stems" 2, 3 or 4 (three as drawn here); "lead" false for no lead line, or its colour
    # "open": true: the strand as one line with no rungs, its arms open outlines ("arms": 2, 3 or 4)
    p.space(122, 100)
    ink = p.st.fill == "none"
    c = p.st.ink if ink else p.color
    lead = p.st.ink if ink else _pose_col(p, "lead", _c(p, "gene"))
    w = max(.8, p.st.line * 1.8)
    rung = S.lighter(c, .3) if not ink else p.st.muted
    if _on(p.p.get("open")):
        _lab_rna_open(p, c, lead if _on(p.p.get("lead", True)) else None, w)
        return
    n = p.p.get("stems")
    if isinstance(n, (int, float)) and not isinstance(n, bool) and int(n) in (2, 4):
        _rna_stems(p, int(n), c, lead if _on(p.p.get("lead", True)) else None, rung, w)
        return
    if _on(p.p.get("lead", True)):
        p.stroke("M2,72 L36,72", lead, w=w)
    p.stroke("M36,72 L36,24 C36,8 52,8 52,24 L52,42 L60,42 L80,22 C88,14 99,25 91,33 L71,53 L71,58 "
             "L100,58 C116,58 116,74 100,74 L52,74 L52,96", c, w=w)
    for d in ("M38,30 L50,30", "M38,40 L50,40", "M69,37 L76,44", "M77,29 L84,36", "M82,60 L82,72", "M94,60 L94,72"):
        p.stroke(d, rung, w=_thin(p, .7))


@glyph("rna_duplex_hairpin", "nucleic", "Paired guide (a hairpin strand on a short strand)", 46, 22, "rna",
       aliases=("paired guide", "dual guide", "dual rna guide", "guide duplex", "crrna tracrrna",
                "tracrrna crrna duplex", "hairpin duplex"))
def _rna_duplex_hairpin(p):
    # one strand that carries a hairpin, base-paired along its start to a second, shorter strand
    p.space(138, 66)
    ink = p.st.fill == "none"
    a = p.st.ink if ink else p.color
    b = p.st.ink if ink else _c(p, "gene")
    w = max(.8, p.st.line * 1.8)
    p.stroke("M2,62 L18,46 L76,46", b, w=w)
    p.stroke("M20,30 L88,30 L88,16 C88,0 106,0 106,16 L106,30 L136,30", a, w=w)
    rung = p.st.muted
    for x in range(28, 76, 9):
        p.stroke(f"M{x},33 L{x},43", rung, w=_thin(p, .7))
    for y in (16, 24):
        p.stroke(f"M90,{y} L104,{y}", rung, w=_thin(p, .7))


def _rna_stems(p, n, c, lead, rung, w):
    """A strand folded into n stems round one junction (rna_fold with two or four): each stem two runs of the
    strand closed by a loop, the lead coming in from the left and the end leaving downwards."""
    jx, jy, r, s = (48, 62, 11, 14) if n == 2 else (56, 54, 13, 11)
    stems = ((-90, 38), (0, 44)) if n == 2 else ((-135, 24), (-75, 26), (-15, 28), (45, 22))

    def at(a, d, side=0.0):
        t = math.radians(a)
        return jx + d * math.cos(t) - side * math.sin(t), jy + d * math.sin(t) + side * math.cos(t)

    def pt(q):
        return f"{q[0]:.1f},{q[1]:.1f}"
    x0, y0 = at(180, r)
    d = f"M{pt((x0, y0))} "
    rungs = []
    for a, ln in stems:
        b0, b1, t0, t1 = at(a, r, -s / 2), at(a, r, s / 2), at(a, r + ln, -s / 2), at(a, r + ln, s / 2)
        d += (f"L{pt(b0)} L{pt(t0)} C{pt(at(a, r + ln + s, -s / 2))} {pt(at(a, r + ln + s, s / 2))} {pt(t1)} "
              f"L{pt(b1)} ")
        for k in (.45, .8):
            rungs.append(f"M{pt(at(a, r + ln * k, -s / 2 + 1.5))} L{pt(at(a, r + ln * k, s / 2 - 1.5))}")
    ex, ey = at(105, r)
    d += f"L{pt((ex, ey))} L{ex:.1f},97"
    if lead:
        p.stroke(f"M2,{y0:.1f} L{pt((x0, y0))}", lead, w=w)
    p.stroke(d, c, w=w)
    for q in rungs:
        p.stroke(q, rung, w=_thin(p, .7))


@glyph("rna_duplex", "nucleic", "Guide annealed to a longer strand with a hairpin", 44, 24, "rna",
       aliases=("annealed guide", "guide rna duplex", "tracrrna and crispr rna", "crrna:tracrrna",
                "rna duplex", "annealed rnas"))
def _rna_duplex(p):
    # a short strand that comes in along a lead line and rises to pair with a longer strand; past the pairing the
    # longer strand levels out and folds into one hairpin. pose: "hairpin" "down" (default) or "up"; "guide" the
    # short strand's colour; "lead" false for none, or its colour
    p.space(138, 76)
    ink = p.st.fill == "none"
    a = p.st.ink if ink else p.color
    b = p.st.ink if ink else _pose_col(p, "guide", p.st.ink)
    lead = p.st.ink if ink else _pose_col(p, "lead", _c(p, "gene"))
    w = max(.8, p.st.line * 1.8)
    if _lab_is(p, "style", "hook", "hooked"):    # a short hooked strand over the guide, no rungs
        _lab_rna_hook(p, a, b, lead if _on(p.p.get("lead", True)) else None, w)
        return
    up = str(p.p.get("hairpin") or "").lower() == "up"
    oy = 16 if up else 0                    # with the hairpin up the whole drawing sits lower
    if _on(p.p.get("lead", True)):
        p.stroke(f"M2,{64 + oy * .5:.0f} L34,{64 + oy * .5:.0f}", lead, w=w)

    def y(v):
        return v + oy * .5
    p.stroke(f"M34,{y(64)} L46,{y(64)} L84,{y(36)}", b, w=w)
    if up:
        p.stroke(f"M38,{y(55)} L78,{y(25.5)} L98,{y(25.5)} L98,{y(12)} C98,{y(-2)} 112,{y(-2)} 112,{y(12)} "
                 f"L112,{y(25.5)} L136,{y(25.5)}", a, w=w)
        loops = (f"M100,{y(10)} L110,{y(10)}", f"M100,{y(18)} L110,{y(18)}")
    else:
        p.stroke("M38,55 L78,25.5 L98,25.5 L98,50 C98,64 112,64 112,50 L112,25.5 L136,25.5", a, w=w)
        loops = ("M100,40 L110,40", "M100,49 L110,49")
    rung = p.st.muted
    for k in range(5):
        x0 = 50 + k * 7.6
        y0 = 61 - k * 5.6
        p.stroke(f"M{x0:.1f},{y(y0) - 1:.1f} L{x0 - 5.2:.1f},{y(y0) - 8:.1f}", rung, w=_thin(p, .7))
    for q in loops:
        p.stroke(q, rung, w=_thin(p, .7))


# ================================================================== symbols
@glyph("question", "symbols", "Question (hypothesis)", 12, 12, "accent", aliases=("hypothesis", "unknown", "?"))
def _question(p):
    p.circ(50, 50, 46)
    p.text(50, 52, "?", size=p.h * .7)


@glyph("knockout", "symbols", "Knockout (cross)", 12, 12, "inhibit", aliases=("ko", "deletion", "cross", "x", "loss"))
def _ko(p):
    c = p.color if p.st.fill != "none" else p.st.ink
    p.stroke("M14,14 L86,86 M86,14 L14,86", c, w=max(1.0, p.st.line * 2.4))


@glyph("blocked", "symbols", "Blocked (no entry)", 12, 12, "inhibit",
       aliases=("no_entry", "no entry", "stop", "prohibited", "blocked step"))
def _blocked(p):
    """A red ring with a bar across it, on white so it reads over an arrow (Cell graphical abstracts mark a step
    that no longer happens this way)."""
    c = p.color if p.st.fill != "none" else p.st.ink
    p.circ(50, 50, 42, f'fill="{p.st.bg}" stroke="{c}" stroke-width="{f(max(1.0, p.st.line * 2.0))}"')
    p.stroke("M22,78 L78,22", c, w=max(1.0, p.st.line * 2.0))


@glyph("check", "symbols", "Check", 12, 12, "enzyme", aliases=("tick", "yes", "positive"))
def _check(p):
    c = p.color if p.st.fill != "none" else p.st.ink
    p.stroke("M12,54 L40,82 L90,18", c, w=max(1.0, p.st.line * 2.4))


@glyph("stimulus", "symbols", "Stimulus (lightning)", 12, 18, "highlight", aliases=("lightning", "stress", "damage", "signal"))
def _stim(p):
    p.path("M58,2 L18,56 L46,56 L34,98 L84,38 L54,38 L70,2 Z")


@glyph("gradient", "symbols", "Gradient wedge", 44, 9, "accent_2", aliases=("wedge", "dose gradient", "concentration "
                                                                          "gradient", "increasing", "affinity"))
def _gradient(p):
    p.space(220, 45)
    gid = p.doc.uid("gw")
    c = p.color if p.st.fill != "none" else p.st.bg
    p.doc.defs[gid] = (f'<linearGradient id="{gid}" x1="0" y1="0" x2="1" y2="0">'
                       f'<stop offset="0" stop-color="{p.st.bg}"/><stop offset="1" stop-color="{c}"/></linearGradient>')
    edge = S.darker(p.color, .3) if p.st.fill != "none" else p.st.ink
    p.out.append(f'<path d="{p.d("M4,41 L216,41 L216,4 Z")}" fill="url(#{gid})" stroke="{edge}" '
                 f'stroke-width="{f(max(p.st.stroke, .4))}" stroke-linejoin="round"/>')


@glyph("magnifier", "symbols", "Zoom in", 18, 18, "neutral", aliases=("zoom", "inset", "detail", "magnify"))
def _magnifier(p):
    p.circ(40, 40, 30, f'fill="none" stroke="{p.st.ink}" stroke-width="{f(p.st.line * 1.6)}"')
    p.stroke("M62,62 L94,94", p.st.ink, w=p.st.line * 2.6)


@glyph("up", "symbols", "Increase", 10, 14, "enzyme", aliases=("increase", "upregulated", "up arrow"))
def _up(p):
    p.path("M50,4 L90,50 L64,50 L64,96 L36,96 L36,50 L10,50 Z")


@glyph("down", "symbols", "Decrease", 10, 14, "inhibit", aliases=("decrease", "downregulated", "down arrow"))
def _down(p):
    p.path("M50,96 L90,50 L64,50 L64,4 L36,4 L36,50 L10,50 Z")


# ------------------------------------------------------------------ lookup and drawing
def _key(s):
    return re.sub(r"[\s_\-./]+", "", str(s).lower())


_INDEX = None


def _index():
    global _INDEX
    if _INDEX is None:
        _INDEX = {}
        for g in GLYPHS.values():
            _INDEX.setdefault(_key(g.name), g.name)
            _INDEX.setdefault(_key(g.label), g.name)
            for a in g.aliases:
                _INDEX.setdefault(_key(a), g.name)
    return _INDEX


# ================================================================== drawn elements of round 7 (block A)
# Poses of mitochondrion, mouse / rat, virus_mix, dropper, plant, proteasome, shaker, roller_culture, shake_flask
# and the tubes, and the new elements they stand on. Everything here is named _a7_*.
def _a7_map(path, fn):
    """An absolute path with every point sent through fn((x, y)) -> (x, y)."""
    out = []
    for cmd, args in _CMD.findall(path):
        if cmd in "Zz":
            out.append("Z")
            continue
        nums = [float(n) for n in _NUM.findall(args)]
        pts = [fn((nums[i], nums[i + 1])) for i in range(0, len(nums) - 1, 2)]
        out.append(cmd.upper() + " ".join(f"{x:.2f},{y:.2f}" for x, y in pts))
    return " ".join(out)


def _a7_num(pose, key, default, lo, hi):
    v = (pose or {}).get(key)
    if isinstance(v, bool) or v is None:
        return default
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v)) if v == v else default


def _a7_raw(p, d, color, w, dash=None, cap="round", fill="none"):
    """A path already in points, stroked w points wide."""
    da = f' stroke-dasharray="{dash}"' if dash else ""
    p.out.append(f'<path d="{d}" fill="{fill}" stroke="{color}" stroke-width="{f(w)}" stroke-linecap="{cap}" '
                 f'stroke-linejoin="round"{da}/>')


# ---- a mitochondrion with its two membranes and cristae, and a damaged one
_A7_MITO_L, _A7_MITO_R, _A7_MITO_IN = 64.0, 46.0, 9.0      # half the straight part, the radius, the gap
_A7_MITO_TOP = (-43.5, -14.5, 14.5, 43.5)
_A7_MITO_BOT = (-58.0, -29.0, 0.0, 29.0, 58.0)


def _a7_capsule(half, r):
    k = r * .552
    return (f"M{-half},{-r} C{-half / 3},{-r} {half / 3},{-r} {half},{-r} C{half + k},{-r} {half + r},{-k} "
            f"{half + r},0 C{half + r},{k} {half + k},{r} {half},{r} C{half / 3},{r} {-half / 3},{r} {-half},{r} "
            f"C{-half - k},{r} {-half - r},{k} {-half - r},0 C{-half - r},{-k} {-half - k},{-r} {-half},{-r} Z")


def _a7_mito_matrix():
    """The inner membrane: a capsule folded in from both long sides, the folds deep and a little uneven."""
    r, half, hw = _A7_MITO_R - _A7_MITO_IN, _A7_MITO_L, 4.2
    k = r * .552
    d = [f"M{-half},{-r}"]
    for i, x in enumerate(_A7_MITO_TOP):
        tip = 10 + 9 * (_uneven(i * 3 + 1, 1.0) - 1) * 10
        lean = (-3, 2, -2, 3)[i % 4]
        d.append(f"L{x - hw - 2.5},{-r} Q{x - hw},{-r} {x - hw},{-r + 2.5} L{x - hw + lean},{tip - hw:.1f} "
                 f"C{x - hw + lean},{tip + hw * .4:.1f} {x + hw + lean},{tip + hw * .4:.1f} "
                 f"{x + hw + lean},{tip - hw:.1f} L{x + hw},{-r + 2.5} Q{x + hw},{-r} {x + hw + 2.5},{-r}")
    d.append(f"L{half},{-r} C{half + k},{-r} {half + r},{-k} {half + r},0 C{half + r},{k} {half + k},{r} {half},{r}")
    for i, x in enumerate(reversed(_A7_MITO_BOT)):
        deep = 26 if i in (0, len(_A7_MITO_BOT) - 1) else 46
        tip = r - deep - 9 * (_uneven(i * 5 + 2, 1.0) - 1) * 10
        lean = (2, -3, 2, -2, 3)[i % 5]
        d.append(f"L{x + hw + 2.5},{r} Q{x + hw},{r} {x + hw},{r - 2.5} L{x + hw + lean},{tip + hw:.1f} "
                 f"C{x + hw + lean},{tip - hw * .4:.1f} {x - hw + lean},{tip - hw * .4:.1f} "
                 f"{x - hw + lean},{tip + hw:.1f} L{x - hw},{r - 2.5} Q{x - hw},{r} {x - hw - 2.5},{r}")
    d.append(f"L{-half},{r} C{-half - k},{r} {-half - r},{k} {-half - r},0 C{-half - r},{-k} {-half - k},{-r} "
             f"{-half},{-r} Z")
    return " ".join(d)


def _a7_mito_frame(pose, w, h):
    """How the organelle sits in a box w x h: the function that sends a point of its own space (the long axis
    along x, the middle at 0, 0) to the box in units of bw x bh, and bw, bh. pose: "angle" (degrees, clockwise),
    "bend" (how far the ends hang, -20..20), "damaged" (room for the halo of dots)."""
    ang = math.radians(_a7_num(pose, "angle", 0.0, -180, 180))
    bend = _a7_num(pose, "bend", 5.0, -20, 20)
    halo = 15.0 if _truthy((pose or {}).get("damaged")) and _on((pose or {}).get("dots", True)) else 1.5
    ca, sa = math.cos(ang), math.sin(ang)
    full = _A7_MITO_L + _A7_MITO_R

    def turn(q):
        x, y = q[0], q[1] + bend * ((q[0] / full) ** 2 - .4)
        return x * ca - y * sa, x * sa + y * ca

    pts = []
    for i in range(48):
        a = i / 48 * 2 * math.pi
        cx = _A7_MITO_L if math.cos(a) >= 0 else -_A7_MITO_L
        pts.append(turn((cx + (_A7_MITO_R + halo) * math.cos(a), (_A7_MITO_R + halo) * math.sin(a))))
    x0, x1 = min(q[0] for q in pts), max(q[0] for q in pts)
    y0, y1 = min(q[1] for q in pts), max(q[1] for q in pts)
    bw, bh = x1 - x0, y1 - y0
    k = min(w / bw, h / bh)
    ox, oy = (w / k - bw) / 2 - x0, (h / k - bh) / 2 - y0

    def place(q):
        x, y = turn(q)
        return x + ox, y + oy
    return place, w / k, h / k


def _a7_mito_posed(p):
    """pose of mitochondrion: {"cristae": true} the two membranes, the inner one folded into deep cristae;
    {"damaged": true} white, a dotted outline, the folds faint, a halo of small dots ("dots": a colour or false);
    "angle" degrees (clockwise) turns it inside its box; "bend"; "folds" and "matrix" are colours. The cristae
    are drawn unless the pose says "cristae": false and asks for nothing else: then it returns False."""
    q_ = p.p
    damaged = _truthy(q_.get("damaged"))
    if not (damaged or _on(q_.get("cristae", True)) or q_.get("angle") not in (None, "", 0, False)):
        return False
    place, uw, uh = _a7_mito_frame(q_, p.w, p.h)
    p.space(uw, uh)
    k = p.w / uw
    line = p.st.fill == "none"
    light = S.luminance(p.st.bg) > .4
    white = "#FFFFFF" if light and not line else p.st.bg
    ink = p.st.ink if (line or p.st.outline == "ink") else S.darker(p.color, .68)
    lw = max(.5, p.st.stroke * 1.15) if p.st.stroke else max(.5, p.st.line)
    lw = min(lw, max(.3, 5.5 * k))
    outer = p.d(_a7_map(_a7_capsule(_A7_MITO_L, _A7_MITO_R), place))
    inner = p.d(_a7_map(_a7_mito_matrix() if _on(q_.get("cristae", True)) else
                        _a7_capsule(_A7_MITO_L, _A7_MITO_R - _A7_MITO_IN), place))
    if damaged:
        if _on(q_.get("dots", True)):
            dots = _pose_col(p, "dots", p.st.ink if line else p.nat("#3D4EC2"))
            per = 4 * _A7_MITO_L + 2 * math.pi * _A7_MITO_R
            r = max(.3, 1.25 * k)
            for i in range(1, 91):
                s_ = _halton(i, 2) * per
                off = _A7_MITO_R + 2.5 + 11.5 * _halton(i, 3) ** 1.4
                if s_ < 2 * _A7_MITO_L:
                    pt = (-_A7_MITO_L + s_, -off)
                elif s_ < 2 * _A7_MITO_L + math.pi * _A7_MITO_R:
                    a = (s_ - 2 * _A7_MITO_L) / _A7_MITO_R - math.pi / 2
                    pt = (_A7_MITO_L + off * math.cos(a), off * math.sin(a))
                elif s_ < 4 * _A7_MITO_L + math.pi * _A7_MITO_R:
                    pt = (_A7_MITO_L - (s_ - 2 * _A7_MITO_L - math.pi * _A7_MITO_R), off)
                else:
                    a = (s_ - 4 * _A7_MITO_L - math.pi * _A7_MITO_R) / _A7_MITO_R + math.pi / 2
                    pt = (-_A7_MITO_L + off * math.cos(a), off * math.sin(a))
                x, y = place(pt)
                p.out.append(f'<circle cx="{f(p.X(x))}" cy="{f(p.Y(y))}" r="{f(r)}" fill="{dots}"/>')
        _a7_raw(p, outer, p.st.ink, lw, dash=f"{f(lw * .1)} {f(lw * 1.9)}", fill=white)
        _a7_raw(p, inner, p.st.ink if line else S.mix(p.st.ink, white, .3), max(.35, lw * .7), fill=white)
        return True
    blue = "#2B3990" if S.luminance(p.color) > .3 else S.darker(p.color, .5)     # the folds' dark blue line
    tone = p.st.outline == "tone"                   # a flat look: every line a darker tone of the organelle's colour
    if tone:
        ink = S.edge_tone(p.color)
        blue = S.tone(p.color, -.2)
    fold = _pose_col(p, "folds", p.part("cristae", p.st.ink if line else (blue if light else S.lighter(p.color, .7))))
    matrix = _pose_col(p, "matrix", S.tone(p.color, .12, chroma=.6) if tone and light else
                       S.mix(p.color, "#FFFFFF" if light else p.st.ink, .62))
    p.out.append(f'<path d="{outer}" {p.solid(p.part("membrane", p.color))}/>')
    if not (line or p.st.outline == "ink") and p.st.stroke:      # the journals' dark keyline round the organelle
        _a7_raw(p, outer, ink, lw)
    _a7_raw(p, inner, fold, lw, fill=p.st.bg if line else matrix)
    if p.rich and not line and _on(q_.get("cristae", True)):     # drawn large: matrix granules and the mtDNA
        gr = p.part("granules", S.tone(matrix, -.2, chroma=1.3))
        for x, y in ((-29, -22), (0, -25), (29, -21), (-43.5, 24), (-14.5, 25), (14.5, 23), (43.5, 25), (-92, 8),
                     (94, -6), (74, 20)):
            gx, gy = place((x, y))
            p.out.append(f'<circle cx="{f(p.X(gx))}" cy="{f(p.Y(gy))}" r="{f(max(.35, 2.8 * k))}" fill="{gr}"/>')
        gx, gy = place((-86, -12))
        p.out.append(f'<circle cx="{f(p.X(gx))}" cy="{f(p.Y(gy))}" r="{f(6 * k)}" fill="none" '
                     f'stroke="{p.part("dna", S.tone(matrix, -.28, chroma=1.3))}" stroke-width="{f(_thin(p, .6))}"/>')
    return True


def _a7_mito_parts(pose):
    if not (_truthy(pose.get("damaged")) or _on(pose.get("cristae", True)) or pose.get("angle")):
        return {}
    g = GLYPHS["mitochondrion"]
    place, uw, uh = _a7_mito_frame(pose, g.w, g.h)

    def at(x, y):
        u, v = place((x, y))
        return (round(u / uw, 3), round(v / uh, 3))
    full = _A7_MITO_L + _A7_MITO_R
    out = {"outer membrane": at(-full, 0), "membrane": at(-full, 0), "inner membrane": at(full - _A7_MITO_IN, 0),
           "intermembrane space": at(full - _A7_MITO_IN / 2, 0), "cristae": at(0, 12), "crista": at(0, 12),
           "fold": at(0, 12), "folds": at(0, 12), "matrix": at(-7, -18)}
    if _truthy(pose.get("damaged")):
        out.update({k_: at(20, -_A7_MITO_R - 8) for k_ in ("halo", "dots", "leak", "cytochrome c", "release")})
    return out


@glyph("mitochondrion_cristae", "organelles", "Mitochondrion with cristae", 36, 18, "mitochondrion",
       aliases=("mitochondrion with cristae", "cristae", "mitochondrion in section", "healthy mitochondrion"))
def _a7_mito_cristae(p):
    p.p = dict({"cristae": True}, **p.p)
    _a7_mito_posed(p)


@glyph("mitochondrion_damaged", "organelles", "Damaged mitochondrion (dotted, leaking)", 36, 18, "mitochondrion",
       aliases=("damaged mitochondrion", "leaky mitochondrion", "depolarised mitochondrion",
                "depolarized mitochondrion", "permeabilised mitochondrion", "mitochondrial damage"))
def _a7_mito_damaged(p):
    p.p = dict({"damaged": True}, **p.p)
    _a7_mito_posed(p)


# ---- a rodent as a flat two-tone silhouette
_A7_RAT_LOWER = ("L52,116 C52,120 55,122 59,122 L100,122 C106,122 106,115 100,114 L86,110 C94,104 102,102 112,102 "
                 "C130,104 150,102 164,96 L165,116 C165,120 168,122 173,122 L186,122 C191,122 191,116 186,115 "
                 "L181,114 L184,99 C196,101 212,100 224,96 C230,94 235,91 234,88 Z")
_A7_RAT_BODY = ("M234,88 C230,76 220,64 206,56 C198,50 188,47 178,47 C174,47 171,46 168,43 C156,28 138,16 114,16 "
                "C80,16 52,36 44,68 C41,82 43,96 50,106 " + _A7_RAT_LOWER)
_A7_RAT_EDGE = "M234,88 C228,82 216,75 204,71 C192,67 182,67 172,62 C158,48 138,38 114,39 C80,40 58,68 56,98"
_A7_RAT_FRONT = _A7_RAT_EDGE + " C56,102 55,105 54,107 L50,106 " + _A7_RAT_LOWER
_A7_RAT_FAR = ("M178,98 L180,116 C180,120 183,122 188,122 L201,122 C206,122 206,116 201,115 L196,114 L198,99 Z "
               "M70,106 L72,118 C72,121 75,122 79,122 L122,122 C128,122 128,115 122,114 L100,104 Z")
_A7_FLAT_WORDS = ("flat", "silhouette", "two-tone", "twotone", "two tone", "solid", "plain")


def _a7_is_flat(pose):
    return str((pose or {}).get("style") or (pose or {}).get("manner") or "").lower().strip() in _A7_FLAT_WORDS


def _a7_rodent_flat(p):
    """pose of mouse / rat: {"style": "flat"} a flat two-tone silhouette seen from the side (the body in the
    element's colour, the back, the ears and the tail dark, no eye, no pink): with "organ" (and "cutaway",
    "organ_color", "arrows", "arrow_color") a flat window on the organ; "back": a colour or false; "facing".
    Returns False when the pose does not ask for it."""
    if not _a7_is_flat(p.p):
        return False
    if _a8_hunched(p.p):                            # "posture": "hunched": the back arched high
        _a8_rodent_hunched(p)
        return True
    wide = p.w * 130 / (max(p.h, .01) * 240)        # a longer box (the rat's) stretches the animal a little only
    q = _liv_facing(_inset(p, 240 * min(1.1, wide), 130) if wide > 1 else p)
    q.space(240, 130)
    line = q.st.fill == "none"
    body = q.color
    back = _liv_back(q) if "back" in q.p else \
        (S.mix(q.color, "#1C1C1C", .78) if S.luminance(q.st.bg) > .4 else S.lighter(q.color, .5))
    if "back" in q.p and not _on(q.p.get("back")):
        back = None
    dark = back or body
    if line:
        pen = f'fill="{q.st.bg}" stroke="{q.st.ink}" stroke-width="{f(max(.5, q.st.stroke))}" stroke-linejoin="round"'
        _ribbon(q, [(58, 98), (42, 116), (18, 122), (2, 108)], lambda t: 13 - 9 * t, pen, n=14)
        q.path(_A7_RAT_FAR, pen)
        q.ell(183, 47, 7, 9, pen)
        q.ell(196, 51, 6.5, 8.5, pen)
        q.path(_A7_RAT_BODY, pen)
        if back:
            q.stroke(_A7_RAT_EDGE, q.st.ink, w=_thin(q, .8))
    else:
        _ribbon(q, [(58, 98), (42, 116), (18, 122), (2, 108)], lambda t: 13 - 9 * t, f'fill="{dark}"', n=14)
        q.path(_A7_RAT_FAR, f'fill="{S.mix(body, dark if back else S.darker(body, .5), .45)}"')
        q.ell(183, 47, 7, 9, f'fill="{dark}"')
        q.ell(196, 51, 6.5, 8.5, f'fill="{dark}"')
        q.path(_A7_RAT_BODY, f'fill="{dark}"')
        if back:
            q.path(_A7_RAT_FRONT, f'fill="{body}"')
    organ = re.sub(r"[^a-z]", "", str(q.p.get("organ") or "").lower())
    organ = {"lungs": "lung", "airway": "lung", "intestine": "gut", "colon": "gut", "bowel": "gut",
             "cns": "brain", "hepatic": "liver"}.get(organ, organ)
    if organ not in _RODENT_ORGANS:
        return True
    role, shape, _marks = _RODENT_ORGANS[organ]
    col = _pc(q, "organ_color", role)
    box = (172, 50, 204, 72) if organ == "brain" else (62, 41, 168, 102)
    k = .6 if organ != "brain" else .9
    if _truthy(q.p.get("cutaway")):
        q.path(_fit(_RODENT_WINDOW, box), f'fill="{q.st.bg}" stroke="{q.st.ink}" stroke-width="{f(_thin(q, .7))}"'
               if line else f'fill="{S.mix(body, "#FFFFFF" if S.luminance(q.st.bg) > .4 else q.st.bg, .62)}"')
        k = .9
    lw = max(.4, q.st.stroke * .9) if q.st.stroke else max(.4, q.st.line * .8)
    q.path(_fit(shape, box, k), f'fill="{q.st.bg if line else col}" stroke="{q.st.ink if line else S.darker(col, .4)}" '
                                f'stroke-width="{f(lw)}" stroke-linejoin="round"')
    if _truthy(q.p.get("arrows")):
        ac = _pc(q, "arrow_color", "kinase") if q.p.get("arrow_color") else \
            (q.st.ink if line else S.mix(q.st.ink, col, .25))
        w = max(.6, q.st.line * 1.2)
        hs = max(5.0, (box[2] - box[0]) * .075)
        for d in _RODENT_ARROWS:
            nums = [float(v) for v in _NUM.findall(d)]
            (cx, cy), (ex, ey) = _fit_pt(nums[4], nums[5], box, k), _fit_pt(nums[6], nums[7], box, k)
            ln = math.hypot(ex - cx, ey - cy) or 1
            ux, uy = (ex - cx) / ln, (ey - cy) / ln
            q.stroke(_fit(d, box, k), ac, w=w)
            q.path(f"M{ex + ux * hs * .5:.1f},{ey + uy * hs * .5:.1f} "
                   f"L{ex - ux * hs * .6 - uy * hs * .5:.1f},{ey - uy * hs * .6 + ux * hs * .5:.1f} "
                   f"L{ex - ux * hs * .6 + uy * hs * .5:.1f},{ey - uy * hs * .6 - ux * hs * .5:.1f} Z", f'fill="{ac}"')
    return True


def _a7_rodent_parts(pose):
    if not _a7_is_flat(pose):
        return {}
    t = {"lung": (.49, .59), "trunk": (.49, .59), "organ": (.49, .59), "window": (.49, .59), "head": (.84, .5),
         "brain": (.85, .52), "tail": (.1, .9), "back": (.42, .2), "nose": (.97, .65), "belly": (.55, .84)}
    if _liv_faces_left(pose):
        t = {k_: (round(1 - x, 3), y) for k_, (x, y) in t.items()}
    return t


# ---- cartoon viruses with faces
_A7_VIRUSES = (("star", 88, 25, 23, "#5B8FD6"), ("spiky", 44, 40, 24, "#3FB5A8"), ("sun", 112, 66, 20, "#F2C037"),
               ("rod", 74, 82, 22, "#7CC043"), ("tentacle", 30, 92, 22, "#9A62B8"), ("gear", 15, 62, 14, "#D8453C"))
_A7_VIRUS_KINDS = {"spiky": "spiky", "ball": "spiky", "spikyball": "spiky", "corona": "spiky", "star": "star",
                   "sun": "sun", "rays": "sun", "rod": "rod", "bacillus": "rod", "capsule": "rod",
                   "tentacle": "tentacle", "arms": "tentacle", "manyarmed": "tentacle", "octopus": "tentacle",
                   "gear": "gear", "cog": "gear"}


def _a7_face(p, x, y, b, i, turn=0.0):
    """A cartoon face on a body about b in radius: two round eyes with pupils, slanted brows and a mouth (a grin
    with teeth, or a scowl)."""
    k = min(p.w / p.uw, p.h / p.uh)
    line = p.st.fill == "none"
    dark = p.st.ink if line else "#1F1B1A"
    white = p.st.bg if line else "#FFFFFF"
    ca, sa = math.cos(turn), math.sin(turn)

    def at(u, v):
        return p.X(x + (u * ca - v * sa) * b), p.Y(y + (u * sa + v * ca) * b)
    lw = max(.3, b * k * .07)
    for s_ in (-1, 1):
        ex, ey = at(s_ * .33, -.16)
        p.out.append(f'<circle cx="{f(ex)}" cy="{f(ey)}" r="{f(b * k * .24)}" fill="{white}" stroke="{dark}" '
                     f'stroke-width="{f(lw * .7)}"/>')
        px, py = at(s_ * .27, -.1)
        p.out.append(f'<circle cx="{f(px)}" cy="{f(py)}" r="{f(b * k * .1)}" fill="{dark}"/>')
        (ax, ay), (bx, by) = at(s_ * .62, -.56), at(s_ * .1, -.36)
        _a7_raw(p, f"M{f(ax)},{f(ay)} L{f(bx)},{f(by)}", dark, lw * 1.5)
    if i % 2 == 0:
        (ax, ay), (bx, by), (cx, cy), (dx, dy) = at(-.46, .3), at(.46, .3), at(.34, .68), at(-.34, .68)
        _a7_raw(p, f"M{f(ax)},{f(ay)} L{f(bx)},{f(by)} Q{f(cx)},{f(cy)} {f((cx + dx) / 2)},{f((cy + dy) / 2)} "
                   f"Q{f(dx)},{f(dy)} {f(ax)},{f(ay)} Z", dark, lw * .8, fill=white)
        if b * k > 2.2:
            zig = [at(-.4 + .8 * j / 6, .32 + (.17 if j % 2 else 0)) for j in range(7)]
            _a7_raw(p, "M" + " L".join(f"{f(u)},{f(v)}" for u, v in zig), dark, lw * .6)
    else:
        (ax, ay), (bx, by), (cx, cy) = at(-.36, .56), at(0, .3), at(.36, .56)
        _a7_raw(p, f"M{f(ax)},{f(ay)} Q{f(bx)},{f(by)} {f(cx)},{f(cy)}", dark, lw * 1.4)


def _a7_virus(p, kind, x, y, r, col, i):
    """One cartoon virus with a face, about r in radius at (x, y): "spiky" (a ball with knobbed spikes), "star",
    "sun" (a ball with pointed rays), "rod" (a capsule with short hairs), "tentacle" (a ball with waving arms),
    "gear" (a ball with blunt teeth)."""
    line = _stroke_col(p) if p.st.fill == "none" else S.darker(col, .32)
    w = max(.5, p.st.line * 1.1)
    body, knob = p.solid(col), p.solid(S.darker(col, .14) if p.st.fill != "none" else col)
    b, turn = r * .66, 0.0
    if kind == "spiky":
        for j in range(12):
            a = j / 12 * 2 * math.pi + .2
            p.stroke(f"M{x + r * .6 * math.cos(a):.1f},{y + r * .6 * math.sin(a):.1f} "
                     f"L{x + r * .86 * math.cos(a):.1f},{y + r * .86 * math.sin(a):.1f}", line, w=w)
            p.circ(x + r * .9 * math.cos(a), y + r * .9 * math.sin(a), r * .11, knob)
        p.circ(x, y, b, body)
    elif kind == "star":
        pts = [(x + u, y + v) for u, v in _ill_bumpy(r, r * .66, 7, .3)]
        p.path(_segs_path(pts[0], _smooth(pts, k=.2)), body)
        b = r * .6
    elif kind == "sun":
        pts = [(x + u, y + v) for u, v in _ill_bumpy(r, r * .7, 13, .1)]
        p.path("M" + " L".join(f"{u:.1f},{v:.1f}" for u, v in pts) + " Z", knob)
        p.circ(x, y, b, body)
    elif kind == "gear":
        for j in range(9):
            a = j / 9 * 2 * math.pi
            p.circ(x + r * .78 * math.cos(a), y + r * .78 * math.sin(a), r * .2, knob)
        b = r * .76
        p.circ(x, y, b, body)
    elif kind == "tentacle":
        for j in range(9):
            a = j / 9 * 2 * math.pi + .35
            c1 = (x + r * .7 * math.cos(a + .45), y + r * .7 * math.sin(a + .45))
            e = (x + r * .93 * math.cos(a), y + r * .93 * math.sin(a))
            p.stroke(f"M{x + r * .4 * math.cos(a):.1f},{y + r * .4 * math.sin(a):.1f} Q{c1[0]:.1f},{c1[1]:.1f} "
                     f"{e[0]:.1f},{e[1]:.1f}", line, w=w * 1.4)
            p.circ(e[0], e[1], r * .09, knob)
        b = r * .58
        p.circ(x, y, b, body)
    else:                                            # a rod, leaning
        turn = -.95
        ux, uy = math.cos(turn + math.pi / 2), math.sin(turn + math.pi / 2)
        for j in range(-3, 4):
            for s_ in (-1, 1):
                bx, by = x + ux * j * r * .24, y + uy * j * r * .24
                p.stroke(f"M{bx:.1f},{by:.1f} L{bx - uy * s_ * r * .66:.1f},{by + ux * s_ * r * .66:.1f}", line, w=w)
        _rod(p, x - ux * r * .96, y - uy * r * .96, x + ux * r * .96, y + uy * r * .96, r * 1.0, body, r=.5)
        b = r * .46
        x, y = x - ux * r * .3, y - uy * r * .3
    _a7_face(p, x, y, b, i, turn)


def _a7_virus_faces(p):
    """pose of virus_mix: {"faces": true} the viruses as cartoon characters with faces (eyes, brows, a mouth),
    drawn larger and closer together; "count" 1-6 (5), "kinds", "colors" as without faces. Returns False when the
    pose does not ask for it."""
    if not _truthy(p.p.get("faces") or p.p.get("face")):
        return False
    n = _count(p.p.get("count"), 5, 1, 6) or 5
    kinds = p.p.get("kinds")
    kinds = [_A7_VIRUS_KINDS.get(re.sub(r"[^a-z]", "", str(k_).lower())) for k_ in kinds] \
        if isinstance(kinds, (list, tuple)) else []
    use = _A7_VIRUSES[:n]
    cols = _pose_colors(p, "colors", [p.nat(c) for *_x, c in use])
    x0, y0 = min(x - r for _, x, _, r, _ in use), min(y - r for _, _, y, r, _ in use)
    x1, y1 = max(x + r for _, x, _, r, _ in use), max(y + r for _, _, y, r, _ in use)
    q = _inset(p, x1 - x0, y1 - y0)
    q.space(x1 - x0, y1 - y0)
    for i, (kind, x, y, r, _) in enumerate(use):
        _a7_virus(q, (kinds[i] if i < len(kinds) and kinds[i] else kind), x - x0, y - y0, r, cols[i], i)
    return True


def _a7_virus_parts(pose):
    if not _truthy(pose.get("faces") or pose.get("face")):
        return {}
    n = _count(pose.get("count"), 5, 1, 6) or 5
    use = _A7_VIRUSES[:n]
    x0, y0 = min(x - r for _, x, _, r, _ in use), min(y - r for _, _, y, r, _ in use)
    x1, y1 = max(x + r for _, x, _, r, _ in use), max(y + r for _, _, y, r, _ in use)
    g = GLYPHS["virus_mix"]
    k = min(g.w / (x1 - x0), g.h / (y1 - y0))
    ox, oy = (g.w - (x1 - x0) * k) / 2, (g.h - (y1 - y0) * k) / 2
    return {kind: (round((ox + (x - x0) * k) / g.w, 3), round((oy + (y - y0 - r * .7) * k) / g.h, 3))
            for kind, x, y, r, _ in use}


# ---- plants in the journals' manner: leaves on stalks, a rosette from above and at the foot of a stem
def _a7_leaf(p, x, y, a, ln, wd, green, stalk=None, pf=.3, sq=1.0, rib=None, blunt=False):
    """A leaf from its foot (x, y) along the direction a (radians): ln long, the blade wd to each side, on a
    stalk that takes pf of the length; sq flattens it (a rosette seen from the side)."""
    ca, sa = math.cos(a), math.sin(a)
    k = min(p.w / p.uw, p.h / p.uh)

    def at(u, v):
        return f"{x + u * ca - v * sa:.1f},{y + (u * sa + v * ca) * sq:.1f}"
    s0, bl = pf * ln, ln * (1 - pf)
    if pf > 0:
        p.stroke(f"M{at(0, 0)} L{at(s0 + bl * .1, 0)}", stalk or S.darker(green, .25),
                 w=max(.45, 2.0 * k) if p.st.fill != "none" else max(.4, min(p.st.line, 2.0 * k)))
    far, tip = (ln + bl * .02, wd * 1.3) if blunt else (ln - bl * .3, wd * .95)
    p.path(f"M{at(s0, 0)} C{at(s0 + bl * .1, wd * 1.05)} {at(far, tip)} {at(ln, 0)} "
           f"C{at(far, -tip)} {at(s0 + bl * .1, -wd * 1.05)} {at(s0, 0)} Z", p.solid(green))
    if rib is not False and bl * k > 3:
        p.stroke(f"M{at(s0, 0)} L{at(ln - bl * .12, 0)}",
                 p.st.ink if p.st.fill == "none" else rib or S.lighter(green, .3), w=max(.25, .9 * k))


_A7_ROSETTE = ((205, 1.0), (342, .97), (95, .93), (262, .88), (28, .84), (150, .78), (305, .7), (60, .6), (232, .5),
               (120, .42), (0, .34))


def _a7_rosette(p, cx, cy, r, green, stalk, sq=1.0, n=9, pf=.4, wide=.27):
    """A rosette of n leaves round (cx, cy), the oldest r long, each on its stalk; the ones behind drawn first
    when it is seen from the side (sq < 1)."""
    leaves = list(enumerate(_A7_ROSETTE[:n]))
    if sq < 1:
        leaves.sort(key=lambda t: (math.sin(math.radians(t[1][0])), -t[1][1]))
    for i, (deg, ln) in leaves:
        tone = green if i % 3 else S.darker(green, .1)
        _a7_leaf(p, cx, cy, math.radians(deg), r * ln, r * ln * wide, tone if i % 2 else S.lighter(tone, .08),
                 stalk, pf=pf if ln > .45 else pf * .6, sq=sq)


_A7_FOOT = ((250, .78), (292, .8), (270, .6), (222, 1.0), (318, .98), (196, .97), (344, 1.0), (170, .8), (11, .78),
            (148, .56), (32, .54), (100, .4), (70, .36))


def _a7_foot(p, cx, cy, r, green, stalk, n=11, wide=.3):
    """The rosette at a plant's foot seen from the side: broad leaves arching up and out, the nearest hanging
    forward, the ones behind drawn first."""
    for i, (deg, ln) in enumerate(_A7_FOOT[:n]):
        tone = green if i % 3 else S.darker(green, .1)
        _a7_leaf(p, cx, cy, math.radians(deg), r * ln, r * ln * wide, tone if i % 2 else S.lighter(tone, .08),
                 stalk, pf=.2)


def _a7_flower(p, x, y, r, petal, eye, edge):
    k = min(p.w / p.uw, p.h / p.uh)
    for j in range(4):
        a = j * math.pi / 2 + .5
        p.out.append(f'<circle cx="{f(p.X(x + r * .62 * math.cos(a)))}" cy="{f(p.Y(y + r * .62 * math.sin(a)))}" '
                     f'r="{f(r * .6 * k)}" fill="{petal}" stroke="{edge}" stroke-width="{f(max(.2, .5 * k))}"/>')
    p.dot(x, y, r * .36, eye)


def _a7_plant_colors(p, green, stalk):
    line = p.st.fill == "none"
    g = p.part("leaves", p.nat(green))
    return g, (p.st.ink if line else p.part("stalks", p.nat(stalk) if p.natural else S.darker(p.color, .35))), \
        (p.st.ink if line else p.part("stem", S.darker(g, .3)))


def _a7_plant_juvenile(p):
    """A young plant from above: four round leaves on short stalks, crosswise, a new pair at the middle."""
    q = _inset(p, 100, 100)
    q.space(100, 100)
    green, stalk, _stem = _a7_plant_colors(q, "#B7D433", "#93AF2B")
    for i, (deg, ln) in enumerate(((38, 46), (218, 44), (128, 40), (308, 41))):
        _a7_leaf(q, 50, 50, math.radians(deg), ln, ln * .3, green if i < 2 else S.lighter(green, .1), stalk, pf=.24,
                 blunt=True)
    for deg in (83, 263):
        _a7_leaf(q, 50, 50, math.radians(deg), 13, 4.5, S.lighter(green, .22), stalk, pf=0, rib=False)


def _a7_plant_rosette(p):
    """A grown rosette from above: dark leaves of several ages, each on a red-tinged stalk."""
    q = _inset(p, 100, 100)
    q.space(100, 100)
    green, stalk, _stem = _a7_plant_colors(q, "#2F8046", "#9A5A4C")
    n = _count(q.p.get("leaves"), 9, 5, 11) or 9
    _a7_rosette(q, 50, 51, 47, green, stalk, n=n)
    q.circ(50, 51, 2.6, q.solid(S.lighter(green, .25)))


def _a7_shoot(p, pts, stem, w):
    p.stroke(f"M{pts[0][0]:.1f},{pts[0][1]:.1f} C{pts[1][0]:.1f},{pts[1][1]:.1f} {pts[2][0]:.1f},{pts[2][1]:.1f} "
             f"{pts[3][0]:.1f},{pts[3][1]:.1f}", stem, w=w)


def _a7_on(pts, t):
    m = 1 - t
    return tuple(m ** 3 * pts[0][i] + 3 * m * m * t * pts[1][i] + 3 * m * t * t * pts[2][i] + t ** 3 * pts[3][i]
                 for i in (0, 1))


def _a7_plant_flowering(p):
    """A plant in flower: a rosette at the foot, a tall thin stem with side branches, small stem leaves, pods,
    buds and small white flowers at the tips."""
    q = _inset(p, 150, 220, foot=True)
    q.space(150, 220)
    green, stalk, stem = _a7_plant_colors(q, "#2F8046", "#7A8F3C")
    line = q.st.fill == "none"
    k = min(q.w / q.uw, q.h / q.uh)
    petal = q.st.bg if line else (q.nat("#FFFFFF") if q.natural else S.lighter(q.color, .7))
    eye = q.st.ink if line else q.nat("#E9C535")
    sw = max(.5, 2.1 * k)
    main = [(75, 188), (70, 138), (82, 80), (74, 20)]
    shoots = [main] + [[_a7_on(main, t), (_a7_on(main, t)[0] + s_ * 14, _a7_on(main, t)[1] - 18),
                        (_a7_on(main, t)[0] + s_ * (reach - 6), top + 26),
                        (_a7_on(main, t)[0] + s_ * reach, top)]
                       for t, s_, reach, top in ((.3, 1, 46, 62), (.44, -1, 44, 40), (.6, 1, 34, 28),
                                                 (.74, -1, 24, 14))]
    _a7_foot(q, 75, 190, 66, green, stalk)
    for i, sh in enumerate(shoots):
        _a7_shoot(q, sh, stem, sw if i == 0 else sw * .75)
        if i:
            _a7_leaf(q, sh[0][0], sh[0][1], math.radians(-90 + (62 if sh[3][0] > sh[0][0] else -62) * 1.3), 15, 3.6,
                     S.lighter(green, .1), stem, pf=0, rib=False)
        for j, t in enumerate((.62, .76, .88)):                    # the pods, standing off the upper stem
            x, y = _a7_on(sh, t)
            s_ = 1 if (i + j) % 2 else -1
            q.stroke(f"M{x:.1f},{y:.1f} L{x + s_ * 5:.1f},{y - 3:.1f} L{x + s_ * 9:.1f},{y - 12:.1f}", stem,
                     w=max(.35, 1.1 * k))
        x, y = sh[3]
        for dx, dy in ((-3.5, 2), (3, 3.5), (0, -1)):
            q.circ(x + dx, y + dy, 2.2, q.solid(S.lighter(green, .3)))
        _a7_flower(q, x + (4 if i % 2 else -4), y - 5, 5.2, petal, eye, stem)
        if i in (0, 1, 3):
            _a7_flower(q, x + (-6 if i % 2 else 6), y - 1, 4.4, petal, eye, stem)


def _a7_plant_bushy(p):
    """A witches' broom: a crowded pale rosette and many thin stems fanning out of it, each with small leaves,
    side twigs and buds, and no open flower."""
    q = _inset(p, 170, 170, foot=True)
    q.space(170, 170)
    green, stalk, stem = _a7_plant_colors(q, "#4DA648", "#7FA046")
    k = min(q.w / q.uw, q.h / q.uh)
    sw = max(.4, 1.25 * k)
    fan = (-64, -50, -38, -27, -16, -6, 5, 15, 26, 37, 50, 63)
    _a7_foot(q, 85, 144, 74, green, stalk, n=13, wide=.27)
    for i, deg in enumerate(fan):
        a = math.radians(-90 + deg)
        ln = 118 * _uneven(i * 3, 1.6) * (1 - abs(deg) / 300)
        tip = (85 + ln * math.cos(a), 140 + ln * math.sin(a))
        bow = 10 * (1 if deg > 0 else -1) * _uneven(i, 3)
        sh = [(85 + deg * .08, 140), (85 + ln * .3 * math.cos(a) - bow * .3, 140 + ln * .3 * math.sin(a)),
              (85 + ln * .7 * math.cos(a) + bow, 140 + ln * .7 * math.sin(a)), tip]
        _a7_shoot(q, sh, stem, sw)
        for j, t in enumerate((.42, .6, .78)):
            x, y = _a7_on(sh, t)
            s_ = 1 if (i + j) % 2 else -1
            _a7_leaf(q, x, y, a + s_ * 1.0, 12 - 2 * j, 2.9, S.lighter(green, .06 * ((i + j) % 3)), stem, pf=0,
                     rib=False)
        x, y = _a7_on(sh, .7)
        s_ = 1 if i % 2 else -1
        tw = (x + 15 * math.cos(a + s_ * .55), y + 15 * math.sin(a + s_ * .55))
        q.stroke(f"M{x:.1f},{y:.1f} L{tw[0]:.1f},{tw[1]:.1f}", stem, w=sw * .8)
        for bx, by in (tip, tw):
            q.circ(bx, by, 2.4, q.solid(S.lighter(green, .32)))
            q.circ(bx + 3, by + 2.2, 1.7, q.solid(S.lighter(green, .2)))


_A7_PLANTS = {"juvenile": _a7_plant_juvenile, "rosette": _a7_plant_rosette, "flowering": _a7_plant_flowering,
              "bushy": _a7_plant_bushy}


def _a7_plant_posed(p, stage):
    """pose of plant: with a "stage", {"detail": true} (or "style": "rich") draws it in the fuller manner (leaves
    on stalks, a branched flowering stem with pods, a many-stemmed broom). Returns False when not asked."""
    rich = _truthy(p.p.get("detail")) or str(p.p.get("style") or "").lower() in ("rich", "detailed", "journal",
                                                                                  "full")
    if not rich or stage not in _A7_PLANTS:
        return False
    _A7_PLANTS[stage](p)
    return True


@glyph("plant_juvenile", "organisms", "Young plant from above (four round leaves)", 24, 24, "organism",
       aliases=("juvenile plant", "four-leaf seedling", "seedling from above", "young rosette"))
def _a7_plant_juvenile_g(p):
    _a7_plant_juvenile(p)


@glyph("plant_rosette", "organisms", "Rosette on stalks (from above)", 30, 30, "organism",
       aliases=("rosette on stalks", "rosette with petioles", "adult rosette", "vegetative rosette"))
def _a7_plant_rosette_g(p):
    _a7_plant_rosette(p)


@glyph("plant_flowering", "organisms", "Flowering plant (branched stem, rosette at the foot)", 30, 44, "organism",
       aliases=("flowering plant branched", "plant in flower", "bolted plant", "wild-type adult plant"))
def _a7_plant_flowering_g(p):
    _a7_plant_flowering(p)


@glyph("plant_bushy", "organisms", "Witches' broom (many thin stems)", 36, 36, "organism",
       aliases=("witches broom", "witches' broom", "witch's broom", "bushy plant", "overbranched plant",
                "phytoplasma-infected plant"))
def _a7_plant_bushy_g(p):
    _a7_plant_bushy(p)


# ---- a proteasome in two colours: a barrel of rings with a cap at each end, a complex bound, debris leaving
_A7_BOUND = ("#8DB7E3", "#E26BB5", "#F0A030")


def _a7_proteasome_room(pose):
    """The design box of the posed proteasome (x0, y0, x1, y1): the barrel is 90 x 170, a bound complex stands
    above it and debris lies to its right."""
    bound, debris = _on(pose.get("bound")), _on(pose.get("debris"))
    return (0.0, -36.0 if bound else 0.0, 152.0 if debris else 90.0, 170.0)


def _a7_proteasome(p):
    """pose of proteasome: {"caps": true or a colour} the barrel in the element's colour and a jawed cap at each
    end in a second colour ("caps": "top" or "bottom" for one); {"bound": true or [colours]} a complex of three
    parts held on the upper cap; {"debris": true or a colour} small fragments leaving it. Returns False when the
    pose asks for none of these."""
    q_ = p.p
    if not any(_on(q_.get(k_)) for k_ in ("caps", "cap", "bound", "debris")):
        return False
    x0, y0, x1, y1 = _a7_proteasome_room(q_)
    q = _inset(p, x1 - x0, y1 - y0)
    q.space(x1 - x0, y1 - y0)
    line = q.st.fill == "none"

    def mv(d, flip=False):
        return _a7_map(d, lambda t: (t[0] - x0, (170 - t[1] if flip else t[1]) - y0))
    which = str(q_.get("caps") or q_.get("cap") or "").lower().strip()
    v = q_.get("caps") if q_.get("caps") is not None else q_.get("cap")
    capc = S.resolve_color(v, q.st, "neutral") if isinstance(v, str) and v and which not in (
        "true", "yes", "on", "top", "bottom", "both", "upper", "lower") else \
        (q.nat("#5A3D9A") if q.natural else S.darker(q.color, .4))
    barrel = q.nat("#8CC63F") if q.natural and _on(q_.get("caps", q_.get("cap", True))) else q.color
    tops = (False, True) if which not in ("top", "upper", "bottom", "lower") else \
        ((False,) if which in ("top", "upper") else (True,))
    if _on(q_.get("caps", q_.get("cap", True))):
        for flip in tops:
            q.path(mv("M17,30 C9,17 17,4 30,5 C39,6 43,16 41,30 Z", flip), q.solid(capc))
            q.path(mv("M49,30 C47,16 51,6 60,5 C73,4 81,17 73,30 Z", flip), q.solid(capc))
            q.path(mv("M17,27 L73,27 C79,27 79,41 73,41 L17,41 C11,41 11,27 17,27 Z", flip),
                   q.solid(S.darker(capc, .12) if not line else capc, kind="linear"))
    for i, y in enumerate((41, 63, 85, 107)):
        q.path(mv(f"M18,{y} L72,{y} C82,{y} 82,{y + 22} 72,{y + 22} L18,{y + 22} C8,{y + 22} 8,{y} 18,{y} Z"),
               q.solid(S.lighter(barrel, .08) if i in (0, 3) else S.darker(barrel, .06), kind="linear"))
    if _on(q_.get("bound")):
        c1, c2, c3 = _pose_colors(q, "bound", [q.nat(c) if q.natural else S.lighter(q.color, .15 + .2 * i)
                                               for i, c in enumerate(_A7_BOUND)])
        q.path(mv(_blob_path(27, -12, 19, k=1, n=7, amp=.7)), q.solid(c1))
        q.path(mv(_blob_path(66, -10, 17, k=3, n=7, amp=.9, ry=14, turn=-.3)), q.solid(c3))
        q.path(mv("M36,-6 L47,-18 L58,-6 L52,6 L42,6 Z"), q.solid(c2))
    if _on(q_.get("debris")):
        first = _pose_colors(q, "bound", [q.nat(_A7_BOUND[0]) if q.natural else S.lighter(q.color, .2)])[0]
        dc = _pose_col(q, "debris", first)
        for i, (x, y, s_, a) in enumerate(((104, 112, 7, .3), (118, 100, 5, 1.2), (128, 116, 8, 2.0),
                                           (112, 130, 6, 2.9), (138, 102, 4.5, .9), (142, 128, 6, 1.7),
                                           (126, 140, 5, .1), (106, 146, 4, 2.4))):
            pts = [(x + s_ * (1 if j != 1 else .55) * math.cos(a + j * 2.1),
                    y + s_ * (1 if j != 1 else .55) * math.sin(a + j * 2.1)) for j in range(3)]
            q.path(mv("M" + " L".join(f"{u:.1f},{w_:.1f}" for u, w_ in pts) + " Z"),
                   q.solid(dc if i % 2 else S.lighter(dc, .25)))
    return True


def _a7_proteasome_parts(pose):
    if not any(_on(pose.get(k_)) for k_ in ("caps", "cap", "bound", "debris")):
        return {}
    x0, y0, x1, y1 = _a7_proteasome_room(pose)
    g = GLYPHS["proteasome_active" if (x1 - x0) > 100 else "proteasome"]
    k = min(g.w / (x1 - x0), g.h / (y1 - y0))
    ox, oy = (g.w - (x1 - x0) * k) / 2, (g.h - (y1 - y0) * k) / 2

    def at(x, y):
        return (round((ox + (x - x0) * k) / g.w, 3), round((oy + (y - y0) * k) / g.h, 3))
    out = {"cap": at(72, 22), "lid": at(72, 22), "upper cap": at(72, 22), "19s": at(72, 22),
           "lower cap": at(72, 148), "base": at(72, 148), "barrel": at(80, 85), "core": at(80, 85),
           "20s": at(80, 85), "ring": at(80, 74), "rings": at(80, 74)}
    if _on(pose.get("bound")):
        out.update({k_: at(27, -14) for k_ in ("complex", "substrate", "bound complex", "cargo")})
        out.update({"effector": at(47, -8), "adaptor": at(47, -8), "receptor": at(68, -10)})
    if _on(pose.get("debris")):
        out.update({k_: at(122, 118) for k_ in ("debris", "fragments", "fragment", "peptides", "products")})
    return out


@glyph("proteasome_active", "molecules", "Proteasome at work (caps, a bound complex, debris)", 30, 41, "enzyme",
       aliases=("proteasome with substrate", "degrading proteasome", "26s proteasome with caps",
                "proteasome degrading", "capped proteasome"))
def _a7_proteasome_active(p):
    p.p = dict({"caps": True, "bound": True, "debris": True}, **p.p)
    _a7_proteasome(p)


# ---- culture devices as shaded drawings seen from above at an angle
def _a7_box(p, x, y, w, h, dx, dy, col, top=None, side=None):
    """A box in oblique view: the front face has its top left corner at (x, y) and is w x h; the depth runs up
    and to the right by (dx, dy)."""
    line = p.st.fill == "none"
    p.path(f"M{x},{y} L{x + dx},{y - dy} L{x + w + dx},{y - dy} L{x + w},{y} Z",
           p.solid(top or (col if line else S.lighter(col, .28))))
    p.path(f"M{x + w},{y} L{x + w + dx},{y - dy} L{x + w + dx},{y + h - dy} L{x + w},{y + h} Z",
           p.solid(side or (col if line else S.darker(col, .22))))
    p.path(f"M{x},{y} L{x + w},{y} L{x + w},{y + h} L{x},{y + h} Z", p.solid(col, kind="linear"))


_A7_CELL_COLORS = ("#E0564F", "#4F8FD6", "#5DAA4A")


def _a7_cells(p, places, r):
    cols = _pose_colors(p, "colors", [p.nat(c) if p.natural else S.lighter(p.color, .15 * i)
                                      for i, c in enumerate(_A7_CELL_COLORS)])
    line = p.st.fill == "none"
    k = min(p.w / p.uw, p.h / p.uh)
    for i, (x, y) in enumerate(places):
        c = cols[(i * 2 + i // 3) % len(cols)]
        p.out.append(f'<circle cx="{f(p.X(x))}" cy="{f(p.Y(y))}" r="{f(r * k)}" fill="{p.st.bg if line else c}" '
                     f'stroke="{p.st.ink if line else S.darker(c, .35)}" stroke-width="{f(max(.25, r * k * .2))}"/>')
        if r * k > 1.6 and not line:
            p.dot(x, y, r * .38, S.darker(c, .3))


def _a7_dish_cells(p):
    """A round culture dish seen from above at an angle, its medium pale, cells of several colours lying in it.
    pose: "count" 3-30 (12), "colors" the cells' colours, "medium" a colour."""
    q = _inset(p, 160, 100)
    q.space(160, 100)
    line = q.st.fill == "none"
    glass = S.mix(_c(q, "equipment"), q.st.bg, .62)
    med = _pose_col(q, "medium", S.mix(q.nat("#F7C9C4") if q.natural else q.color, q.st.bg, .35))
    q.path("M4,42 L8,62 C10,82 42,96 80,96 C118,96 150,82 152,62 L156,42 Z", q.solid(glass, kind="linear"))
    q.ell(80, 42, 76, 34, q.solid(S.mix(glass, q.st.bg, .5)))
    q.ell(80, 46, 68, 28, q.solid(med))
    q.shade("M18,66 C28,80 52,89 78,90 L78,94 C48,93 22,82 12,66 Z", "#FFFFFF", .5)
    n = _count(q.p.get("count"), 12, 3, 30) or 12
    places = []
    for i in range(1, n + 1):
        a, rr = _halton(i, 2) * 2 * math.pi, math.sqrt(.08 + .92 * _halton(i, 3))
        places.append((80 + 56 * rr * math.cos(a), 46 + 21 * rr * math.sin(a)))
    _a7_cells(q, sorted(places, key=lambda t: t[1]), 5.2 if n <= 16 else 4.0)
    if not line:
        q.out.append(f'<ellipse cx="{f(q.X(80))}" cy="{f(q.Y(42))}" rx="{f(q.sx(76))}" ry="{f(q.sy(34))}" fill="none" '
                     f'stroke="{S.darker(glass, .3)}" stroke-width="{f(max(.4, q.st.stroke))}"/>')


def _a7_microwell(p):
    """A tapered culture well (an inverted pyramid) seen from the side and a little above, cells of several
    colours settled at its foot. pose: "count" 3-20 (9), "colors", "medium" a colour."""
    q = _inset(p, 160, 110)
    q.space(160, 110)
    line = q.st.fill == "none"
    glass = S.mix(_c(q, "equipment"), q.st.bg, .7)
    edge = q.st.ink if line else S.darker(_c(q, "equipment"), .35)
    med = _pose_col(q, "medium", S.mix(q.nat("#BFD9EE") if q.natural else q.color, q.st.bg, .45))
    q.path("M4,22 L34,6 L126,6 L156,22 Z", q.solid(S.mix(glass, q.st.bg, .5)))
    q.path("M4,22 L156,22 L108,102 L52,102 Z", q.solid(glass, kind="linear"))
    if not line:
        q.path("M22,52 L138,52 L108,102 L52,102 Z", f'fill="{med}" fill-opacity=".8"')
    q.stroke("M34,6 L62,84 M126,6 L98,84 M62,84 L98,84 M62,84 L52,102 M98,84 L108,102", edge, w=_thin(q, .7))
    n = _count(q.p.get("count"), 9, 3, 20) or 9
    rows, places = ((0, 5), (5, 9), (9, 14), (14, 20)), []
    for j, (a, b) in enumerate(rows):
        m = min(b, n) - a
        for i in range(max(0, m)):
            places.append((80 + (i - (m - 1) / 2) * 10.4 + (2 if j % 2 else 0), 95 - j * 9.2))
    _a7_cells(q, places[::-1], 5.0)
    q.shade("M12,26 L30,26 L62,80 L56,90 Z", "#FFFFFF", .45)


@glyph("dish_cells", "lab", "Culture dish with cells (seen at an angle)", 40, 25, "equipment",
       aliases=("dish with cells", "static culture dish", "culture dish with cells",
                "petri dish with cells", "cells in a dish"))
def _a7_dish_cells_g(p):
    if str(p.p.get("shape") or "").lower() in ("well", "microwell", "pyramid", "tapered", "funnel"):
        return _a7_microwell(p)
    _a7_dish_cells(p)


@glyph("well_tapered", "lab", "Tapered culture well with cells (seen at an angle)", 34, 24, "equipment",
       aliases=("aggregation well", "pyramid well", "angled microwell", "static culture well",
                "tapered well", "aggregate well"))
def _a7_microwell_g(p):
    _a7_microwell(p)


def _a7_shaker(p):
    """A plate shaker as a shaded box seen at an angle: a coloured body with a display and two knobs, a dark
    platform on it and a well plate on the platform. pose: "body" a colour (blue), "medium" the wells' colour,
    "load": false for an empty platform."""
    q = _inset(p, 170, 132)
    q.space(170, 132)
    line = q.st.fill == "none"
    body = _pose_col(q, "body", q.nat("#3C5AAE") if q.natural else q.color)
    dark = S.mix(body, "#16181F", .7)
    grey = S.mix(_c(q, "equipment"), q.st.bg, .35)
    _a7_box(q, 12, 78, 112, 48, 34, 24, body)
    q.path("M22,90 L60,90 L60,112 L22,112 Z", q.solid(S.mix(body, q.st.bg, .78)))
    q.path("M27,95 L55,95 L55,107 L27,107 Z", q.solid(S.mix(_c(q, "liquid"), dark, .25)))
    for cx in (80, 104):
        q.circ(cx, 101, 8, q.solid(S.mix(body, q.st.bg, .6)))
        q.circ(cx, 101, 4.4, q.solid(dark))
    q.dot(92, 116, 1.8, q.st.ink if line else "#F2C037")
    _a7_box(q, 6, 66, 124, 7, 38, 27, dark)
    if _on(q.p.get("load", True)):
        _a7_box(q, 30, 54, 78, 8, 26, 18, grey, top=S.mix(grey, q.st.bg, .6))
        liq = _pose_col(q, "medium", S.mix(_c(q, "liquid"), q.st.bg, .1))
        k = min(q.w / q.uw, q.h / q.uh)
        for r_ in range(3):
            for c_ in range(6):
                u, v = (c_ + .6) / 6.2, (r_ + .5) / 3
                x, y = 30 + u * 78 + v * 26, 54 - v * 18
                q.out.append(f'<ellipse cx="{f(q.X(x))}" cy="{f(q.Y(y))}" rx="{f(4.2 * k)}" ry="{f(2.1 * k)}" '
                             f'fill="{q.st.bg if line else liq}" stroke="{q.st.ink if line else S.darker(grey, .3)}" '
                             f'stroke-width="{f(max(.2, .6 * k))}"/>')
    q.shade("M12,78 L124,78 L124,84 L12,84 Z", "#FFFFFF", .22)


@glyph("shaker_3d", "lab", "Plate shaker (shaded, seen at an angle)", 40, 31, "equipment",
       aliases=("shaker angled", "blue shaker", "platform shaker", "shaker with plate", "orbital shaker 3d",
                "shaking incubation"))
def _a7_shaker_g(p):
    _a7_shaker(p)


def _a7_ex_utero(p):
    """A culture device as shaded boxes seen at an angle: an incubator whose window shows the wheel of culture
    bottles, a gas module with two cylinders beside it, tubes from one to the other. pose: "medium" the colour in
    the bottles, "body" the cabinet's colour, "tubes" a colour or false."""
    q = _inset(p, 240, 150)
    q.space(240, 150)
    line = q.st.fill == "none"
    k = min(q.w / q.uw, q.h / q.uh)
    body = _pose_col(q, "body", q.nat("#D3CCBC") if q.natural else q.color)
    steel = S.mix(_c(q, "equipment"), "#7C8794", .5)
    dark = S.mix(body, "#1B1D24", .82)
    med = _pose_col(q, "medium", q.nat("#F29CA6") if q.natural else _c(q, "liquid"))
    tube = _pose_col(q, "tubes", q.st.ink if line else q.nat("#E2B93B"))
    blue = q.nat("#4F7FD0") if q.natural else S.darker(q.color, .2)
    _a7_box(q, 150, 78, 62, 62, 22, 15, steel)
    for x in (160, 186):
        q.path(f"M{x},74 L{x},48 C{x},42 {x + 18},42 {x + 18},48 L{x + 18},74 C{x + 18},79 {x},79 {x},74 Z",
               q.solid(blue, kind="linear"))
        q.path(f"M{x + 5},43 L{x + 5},36 L{x + 13},36 L{x + 13},43 Z", q.solid(S.darker(steel, .2)))
    q.path("M158,90 L186,90 L186,106 L158,106 Z", q.solid(S.mix(_c(q, "liquid"), dark, .2)))
    q.circ(199, 98, 5.5, q.solid(S.darker(steel, .35)))
    q.stroke("M160,118 L202,118 M160,126 L202,126", S.darker(steel, .35) if not line else q.st.ink, w=_thin(q, .7))
    _a7_box(q, 8, 50, 112, 90, 26, 18, body)
    q.path("M20,62 L108,62 L108,128 L20,128 Z", q.solid(dark))
    q.circ(64, 95, 29, q.solid(S.mix(steel, q.st.bg, .55)))
    for j in range(6):
        a = math.radians(30 + 60 * j)
        q.circ(64 + 18 * math.cos(a), 95 + 18 * math.sin(a), 6.6, q.solid(med))
    q.circ(64, 95, 4.6, q.solid(S.darker(steel, .3)))
    arc = q.st.ink if line else S.mix(body, q.st.bg, .5)
    q.stroke("M88,70 C98,79 102,92 99,104", arc, w=max(.5, 1.6 * k))
    q.path("M94,102 L104,102 L98,112 Z", f'fill="{arc}"')
    _a7_box(q, 44, 32, 40, 12, 14, 10, S.darker(body, .25))
    if _on(q.p.get("tubes", True)):
        w = max(.5, 2.0 * k)
        q.stroke("M62,28 C62,2 150,-2 169,36", tube, w=w)
        q.stroke("M80,28 C92,10 170,6 195,36", tube, w=w)


@glyph("ex_utero_device", "lab", "Ex utero culture device (incubator, bottle wheel, gas module)", 50, 31, "equipment",
       aliases=("ex utero device", "electronically controlled ex utero culture device", "roller culture system",
                "gas-regulated roller culture", "roller incubator with gas module", "ex utero roller system"))
def _a7_ex_utero_g(p):
    _a7_ex_utero(p)


def _a7_view3d(p):
    return str(p.p.get("view") or p.p.get("style") or "").lower().strip() in ("3d", "angled", "shaded", "oblique",
                                                                             "perspective", "device")


def _a7_soft(p, kind):
    """pose {"shading": "soft"} of a flask or an open tube: the liquid's surface as an ellipse, a darker foot and
    a long soft light on the glass, as a vessel is drawn with volume."""
    if str(p.p.get("shading") or "").lower().strip() not in ("soft", "3d", "volume", "true", "glass") \
            or p.st.fill == "none":
        return
    if kind == "flask":
        if _on(p.p.get("tilt")):
            return
        med = _pose_col(p, "medium", p.nat("#F29CA6"))
        p.shade("M9,134 C3,145 9,153 19,153 L111,153 C121,153 127,145 121,134 C100,146 30,146 9,134 Z",
                S.darker(med, .25), .45)
        p.out.append(f'<ellipse cx="{f(p.X(65))}" cy="{f(p.Y(106))}" rx="{f(p.sx(40.5))}" ry="{f(p.sy(7))}" '
                     f'fill="{S.darker(med, .16)}" stroke="{S.darker(med, .3)}" stroke-width="{f(_thin(p, .5))}"/>')
        p.shade("M88,62 L92,62 L116,134 C118,140 116,146 112,148 Z", "#FFFFFF", .4, asked=True)
        p.shade("M56,30 L62,30 L62,58 L34,112 L28,112 L56,58 Z", "#FFFFFF", .45, asked=True)
    else:
        lv = _unit(p.p.get("level"), .45)
        if lv > 0 and _on(p.p.get("liquid", True)):
            liq = _pose_col(p, "liquid", p.color if not p.natural else _c(p, "liquid"))
            y = 160 - 136 * lv
            p.shade("M9,138 C12,154 22,164 30,164 C38,164 48,154 51,138 C44,150 16,150 9,138 Z",
                    S.darker(liq, .25), .4)
            p.out.append(f'<ellipse cx="{f(p.X(30))}" cy="{f(p.Y(y))}" rx="{f(p.sx(20.6))}" ry="{f(p.sy(4.6))}" '
                         f'fill="{S.lighter(liq, .35)}" stroke="{S.darker(liq, .25)}" '
                         f'stroke-width="{f(_thin(p, .5))}"/>')
        p.shade("M14,18 L20,18 L20,130 C20,142 23,150 27,156 C19,152 14,142 14,130 Z", "#FFFFFF", .55, asked=True)
        p.shade("M44,18 L47,18 L47,130 C47,140 45,148 42,153 C44,146 44,138 44,130 Z", "#FFFFFF", .3, asked=True)


def _a7_one_color(p):
    """pose "color" of a drawn tool: every part in that one colour (a black dropper), or None."""
    v = p.p.get("color") or p.p.get("colour")
    if not isinstance(v, str) or not v or not _on(v):
        return None
    one = S.resolve_color(v, p.st, "neutral")
    # a colour that would vanish into the ground (black on a dark page) gives way to the style's ink
    return p.st.ink if abs(S.luminance(one) - S.luminance(p.st.bg)) < .12 and p.st.fill != "none" else one


_A7_PARTS = {
    "mitochondrion": {"inner membrane": (.9, .5), "intermembrane space": (.93, .5)},
    "proteasome": {"cap": (.5, .1), "lid": (.5, .1), "barrel": (.85, .5), "core": (.85, .5), "base": (.5, .9)},
    "proteasome_active": _a7_proteasome_parts({"caps": True, "bound": True, "debris": True}),
    "plant_juvenile": {"leaf": (.72, .68), "leaves": (.72, .68), "stalk": (.57, .56), "centre": (.5, .5)},
    "plant_rosette": {"leaf": (.2, .3), "leaves": (.2, .3), "stalk": (.4, .44), "petiole": (.4, .44),
                      "centre": (.5, .51)},
    "plant_flowering": {"flower": (.52, .07), "flowers": (.52, .07), "stem": (.5, .5), "branch": (.72, .42),
                        "rosette": (.25, .88), "leaf": (.25, .88), "pod": (.56, .2), "silique": (.56, .2)},
    "plant_bushy": {"stems": (.5, .4), "shoots": (.5, .4), "stem": (.5, .4), "rosette": (.2, .88),
                    "leaf": (.2, .88), "buds": (.5, .1), "broom": (.5, .3)},
    "dish_cells": {"cells": (.5, .46), "cell": (.5, .46), "medium": (.2, .46), "rim": (.5, .1), "wall": (.08, .7)},
    "well_tapered": {"cells": (.5, .84), "cell": (.5, .84), "medium": (.5, .58), "rim": (.5, .13), "wall": (.2, .5)},
    "shaker_3d": {"plate": (.47, .36), "platform": (.2, .5), "body": (.45, .86), "base": (.45, .86),
                  "display": (.24, .77), "knob": (.6, .77), "knobs": (.6, .77)},
    "ex_utero_device": {"wheel": (.27, .63), "drum": (.27, .63), "bottle": (.33, .53), "bottles": (.33, .53),
                        "incubator": (.06, .8), "cabinet": (.06, .8), "gas module": (.76, .8),
                        "gas controller": (.76, .8), "controller": (.76, .8), "cylinder": (.7, .4),
                        "cylinders": (.7, .4), "tubes": (.5, .1), "tubing": (.5, .1), "window": (.1, .5)},
    "mitochondrion_cristae": _a7_mito_parts({"cristae": True}),
    "mitochondrion_damaged": _a7_mito_parts({"damaged": True}),
}
_A7_POSED = {"mitochondrion": _a7_mito_parts, "mouse": _a7_rodent_parts, "rat": _a7_rodent_parts,
             "virus_mix": _a7_virus_parts,
             "proteasome": _a7_proteasome_parts,
             "proteasome_active": lambda q: _a7_proteasome_parts(dict({"caps": True, "bound": True, "debris": True},
                                                                      **q)),
             "mitochondrion_cristae": lambda q: _a7_mito_parts(dict({"cristae": True}, **q)),
             "mitochondrion_damaged": lambda q: _a7_mito_parts(dict({"damaged": True}, **q))}


def _a7_join_parts(parts, posed):
    """The tables of _A7_PARTS joined to what the elements already name (for PARTS.update), and the posed parts
    of this block set after those part_at already knows."""
    for name, fn in _A7_POSED.items():
        old = posed.get(name)
        posed[name] = (lambda q, old=old, fn=fn: {**(old(q) if old else {}), **fn(q)})
    return {k: {**parts.get(k, {}), **v} for k, v in _A7_PARTS.items()}


# ================================================================== drawn elements of round 8 (block A)
# A filament network that fills its cell, asters of so many arms, soft uneven patches of a stretched layer, a
# plain dying cell, the upright and the turned embryo, a flat rod, pointed ruffles, a hunched rodent, docked
# protein shapes, a flagellum with a white body. Everything here is named _a8_*.
def _a8_rand(i, seed=0.0):
    """A fixed number in 0..1 for the i-th thing of a seeded drawing (no random module: the same every time)."""
    v = math.sin(i * 12.9898 + seed * 78.233 + 1.3) * 43758.5453
    return v - math.floor(v)


def _a8_quad_in_disc(p0, p1, p2):
    """The part of a quadratic curve from p0 (inside the unit disc) that lies inside the disc, as (p0, control,
    end): a filament that runs out to the cell's outline ends on it."""
    def at(t):
        m = 1 - t
        return (m * m * p0[0] + 2 * m * t * p1[0] + t * t * p2[0], m * m * p0[1] + 2 * m * t * p1[1] + t * t * p2[1])
    t1 = 1.0
    for i in range(1, 25):
        x, y = at(i / 24)
        if x * x + y * y > 1:
            lo, hi = (i - 1) / 24, i / 24
            for _ in range(12):
                mid = (lo + hi) / 2
                x, y = at(mid)
                lo, hi = (lo, mid) if x * x + y * y > 1 else (mid, hi)
            t1 = lo
            break
    if t1 >= 1:
        return p0, p1, p2
    return p0, (p0[0] + (p1[0] - p0[0]) * t1, p0[1] + (p1[1] - p0[1]) * t1), at(t1)


def _a8_fill_network(p, col):
    """pose of actin_network: {"fill": true} long sweeping filaments that cross and branch and fill the oval of
    the box to its outline (set it over a round or oval cell, as large as the cell); "filaments" 3-16 (8) is the
    number of branch points, five long arms from each; "seed" another arrangement; "aspect" the oval's width to
    its height when the cell is rounder than the box (the oval keeps the box's width). Returns False when the
    pose does not ask for it."""
    if not _truthy(p.p.get("fill")) and str(p.p.get("style") or "").lower().strip() not in ("fill", "filled",
                                                                                           "sweeping", "long"):
        return False
    n = int(_a7_num(p.p, "filaments", 8, 3, 16))
    seed = _a7_num(p.p, "seed", 0, 0, 999)
    asp = _a7_num(p.p, "aspect", 0, .5, 3)
    w = max(_thin(p, 2.4), min(p.w, p.h) * .016)
    cx, cy = p.x0 + p.w / 2, p.y0 + p.h / 2
    rx = p.w / 2 - w / 2
    ry = (p.w / asp if asp else p.h) / 2 - w / 2

    def put(q):
        return f"{f(cx + q[0] * rx)},{f(cy + q[1] * ry)}"
    d = []
    for i in range(n):
        r, th = .86 * math.sqrt((i + .5) / n), i * 2.39996 + seed * 1.7 + .6
        x, y = r * math.cos(th), r * math.sin(th)
        turn = _a8_rand(i, seed) * 2 * math.pi
        for j in range(5):
            a = turn + j * 2 * math.pi / 5 + (_a8_rand(i * 7 + j, seed + 1) - .5) * .5
            ln = .58 + .42 * _a8_rand(i * 11 + j, seed + 2)
            bend = (1 if (i + j) % 2 else -1) * (.14 + .16 * _a8_rand(i * 13 + j, seed + 3)) * ln
            ca, sa = math.cos(a), math.sin(a)
            p0, p1, p2 = _a8_quad_in_disc((x, y), (x + ca * ln * .5 - sa * bend, y + sa * ln * .5 + ca * bend),
                                          (x + ca * ln, y + sa * ln))
            d.append(f"M{put(p0)} Q{put(p1)} {put(p2)}")
            if (i + j) % 3 == 0:                 # a branch off the arm, bending the other way
                t = .55
                bx = (1 - t) ** 2 * p0[0] + 2 * t * (1 - t) * p1[0] + t * t * p2[0]
                by = (1 - t) ** 2 * p0[1] + 2 * t * (1 - t) * p1[1] + t * t * p2[1]
                if bx * bx + by * by < .9:
                    b = a - math.copysign(.85, bend)
                    bl = .26 + .14 * _a8_rand(i * 17 + j, seed + 4)
                    q0, q1, q2 = _a8_quad_in_disc(
                        (bx, by), (bx + math.cos(b) * bl * .5 + math.sin(b) * bend * .4,
                                   by + math.sin(b) * bl * .5 - math.cos(b) * bend * .4),
                        (bx + math.cos(b) * bl, by + math.sin(b) * bl))
                    d.append(f"M{put(q0)} Q{put(q1)} {put(q2)}")
    _a7_raw(p, " ".join(d), col, w)
    return True


def _a8_aster(p, col):
    """pose of aster: {"arms": 3-9} so many long arms that bend away from one centre out to the edge of the box,
    every other one forked near its end, one ending in a bead; "seed" turns it and changes its unevenness (so
    that several in one cell are not one stamp). Returns False when the pose does not ask."""
    v = p.p.get("arms")
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 3 <= v <= 9:
        return False
    n = int(v)
    seed = int(_a7_num(p.p, "seed", 0, 0, 999))
    w = _thin(p, 2.6)
    d = ""
    for i in range(n):
        a = math.radians(-100 + seed * 47 + i * 360 / n + (_UNEVEN[(i * 3 + seed) % len(_UNEVEN)] - 1) * 160)
        ln = 47 * (.9 + .1 * _a8_rand(i, 2 + seed))
        bend = (14 if (i + seed) % 2 else -14) * _uneven(i + seed, 2)
        ux, uy = math.cos(a), math.sin(a)
        ex, ey = 50 + ux * ln, 50 + uy * ln
        mx, my = 50 + ux * ln * .55 - uy * bend, 50 + uy * ln * .55 + ux * bend
        d += f"M50,50 Q{mx:.1f},{my:.1f} {ex:.1f},{ey:.1f} "
        if i == n - 2:
            p.dot(ex, ey, 3.4, col)
        elif i % 2 == 0:
            t = .62
            bx = (1 - t) ** 2 * 50 + 2 * t * (1 - t) * mx + t * t * ex
            by = (1 - t) ** 2 * 50 + 2 * t * (1 - t) * my + t * t * ey
            b = a - math.copysign(.9, bend)
            fx, fy = max(3, min(97, bx + 19 * math.cos(b))), max(3, min(97, by + 19 * math.sin(b)))
            d += (f"M{bx:.1f},{by:.1f} Q{bx + 11 * math.cos(b) + 4 * uy:.1f},{by + 11 * math.sin(b) - 4 * ux:.1f} "
                  f"{fx:.1f},{fy:.1f} ")
    p.stroke(d, col, w=w)
    p.dot(50, 50, 4.2, col)
    return True


def _a8_patches(p, R, out_r, kx=1):
    """The outer layer of a stretched blastocyst ("layer": "patchy"): a thin wall in the layer's own colour, a
    little uneven, and along it soft thicker stretches of uneven length at uneven spacing (where its cells lie);
    no dark ring. pose "seed": another arrangement (so that two stages do not carry the same patches)."""
    line = p.st.fill == "none"
    k = R / 57.5
    s = min(p.w / p.uw, p.h / p.uh)
    seed = _a7_num(p.p, "seed", 0, 0, 999)
    col = p.st.ink if line else (p.color if S.luminance(p.color) < .62 else S.darker(p.color, .3))

    def pt(a, inset=0.0):
        rr = R * out_r(a) * (1 + .011 * math.sin(5 * a + seed) + .008 * math.sin(9 * a + 2 * seed + 1)) - inset
        return p.X(60 + rr * math.cos(a) * kx), p.Y(60 + rr * math.sin(a))

    def run(a0, a1, inset, n, closed=False):
        pts = [pt(a0 + (a1 - a0) * i / n, inset) for i in range(n + (0 if closed else 1))]
        return _segs_path(pts[0], _smooth(pts, closed=closed), close=closed)
    hair = max(.45, 1.5 * s * k)
    ground = p.st.bg if line else S.mix(p.color, "#FFFFFF" if S.luminance(p.st.bg) > .4 else p.st.bg, .92)
    soft = p.st.ink if line else col                # the wall's colour, let through a little: a soft tone
    wall = run(0, 2 * math.pi, 0, 72, True)
    _a7_raw(p, wall, ground, hair * .5, fill=ground)
    a, i, end = math.radians(-100 + 37 * seed), 0, math.radians(260 + 37 * seed)
    while i < 40:
        span = math.radians(10 + 24 * _a8_rand(i, seed) ** 1.5)
        gap = math.radians(3 + 15 * _a8_rand(i + 50, seed) ** 1.5)
        if a + span > end - math.radians(3):
            break
        th = (2.1 + 1.9 * _a8_rand(i + 100, seed)) * k * min(1, .55 + span * 1.1)
        n = max(4, int(span * 14))
        rim = [pt(a + span * j / n, .3 * k) for j in range(n + 1)]
        b1, b2 = pt(a + span * .72, th * 1.3), pt(a + span * .28, th * 1.3)
        d = (_segs_path(rim[0], _smooth(rim, closed=False), close=False)
             + f" C{f(b1[0])},{f(b1[1])} {f(b2[0])},{f(b2[1])} {f(rim[0][0])},{f(rim[0][1])} Z")
        p.out.append(f'<path d="{d}" fill="{soft}"' + ("/>" if line else ' fill-opacity="0.78"/>'))
        a += span + gap
        i += 1
    _a7_raw(p, wall, col, hair)


def _a8_apoptotic_plain(p):
    """pose of apoptotic_cell: {"style": "plain"} a grey lobed cloud and nothing else (no nucleus, no blebs).
    Returns False when the pose does not ask for it."""
    if str(p.p.get("style") or "").lower().strip() not in ("plain", "cloud", "simple", "flat", "lobed"):
        return False
    q = _inset(p, 110, 104)
    q.space(110, 104)
    cloud = ("M31,25 C24,7 47,-2 58,12 C69,-4 94,3 92,23 C112,23 119,48 103,59 C116,75 103,97 85,90 "
             "C80,108 54,113 47,95 C29,106 6,90 17,72 C-1,63 6,34 31,25 Z")
    q.path(_a7_map(cloud, lambda t: (4 + t[0] * .9, 4 + t[1] * .9)), q.solid())
    return True


def _a8_bact_flat(p):
    """pose of bacterium: {"style": "flat"} a plain rod in one flat colour with a thin dark outline, no light on
    it and no tail; "length" its length as so many widths (2.6; up to 12 for a long thin one: it keeps the box's
    width). Returns False when the pose does not ask for it."""
    if not _a7_is_flat(p.p) and p.p.get("length") in (None, "", False):
        return False
    ln = _a7_num(p.p, "length", 2.6, 1.2, 12)
    line = p.st.fill == "none"
    h = min(p.h, p.w / ln)
    lw = max(.5, p.st.stroke) if p.st.stroke else max(.5, p.st.line * .8)
    lw = min(lw, h * .18)
    edge = p.st.ink if (line or p.st.outline == "ink") else S.darker(p.color, .6)
    p.out.append(f'<rect x="{f(p.x0 + lw / 2)}" y="{f(p.y0 + (p.h - h) / 2 + lw / 2)}" width="{f(p.w - lw)}" '
                 f'height="{f(h - lw)}" rx="{f((h - lw) / 2)}" fill="{p.st.bg if line else p.color}" '
                 f'stroke="{edge}" stroke-width="{f(lw)}"/>')
    return True


# the pointed ruffles of one side: (angle from the top in degrees, how far the point reaches, the half-width of
# its foot, how deep the bay after it)
_A8_SPIKES = ((10, .9, 7, .62), (36, 1.0, 6, .56), (60, .84, 6, .6), (84, 1.0, 5, .55), (108, .88, 6, .6),
              (132, 1.0, 6, .58), (158, .9, 7, .64))


def _a8_pointed(pose):
    return str(pose.get("ruffles") or "").lower().strip() in ("pointed", "spiky", "spikes", "points", "sharp",
                                                              "horns", "filopodia")


def _a8_flagellum(p):
    """pose of flagellum: {"body": "white"} (or "style": "plain") the motor as a white egg-shaped body with a
    thin grey outline, standing through the wall, and the filament as a wavy double line (white inside). Returns
    False when the pose does not ask for it."""
    v = str(p.p.get("body") or p.p.get("style") or "").lower().strip()
    if v not in ("white", "plain", "open", "egg", "outline", "pale"):
        return False
    line = p.st.fill == "none"
    edge = p.st.ink if line else _pose_col(p, "edge", S.mix(p.st.ink, p.st.bg, .45))
    white = p.st.bg if line or S.luminance(p.st.bg) < .4 else "#FFFFFF"
    lw = max(.5, p.st.line)
    wave = p.d("M50,60 C24,54 22,44 46,38 C72,32 74,22 50,16 C32,11 30,6 42,1")
    wd = max(1.6, min(p.w * .2, lw * 3.2))
    _a7_raw(p, wave, edge, wd)
    _a7_raw(p, wave, white, max(.5, wd - 2 * min(lw, wd * .3)))
    p.out.append(f'<ellipse cx="{f(p.X(50))}" cy="{f(p.Y(79))}" rx="{f(p.sx(43))}" ry="{f(p.sy(20))}" '
                 f'fill="{white}" stroke="{edge}" stroke-width="{f(lw)}"/>')
    return True


# ---- the upright head-fold embryo and the larger turned one, in the soft palette of the earlier stages
def _a8_soft_paints(p):
    """(paint of a part given its colour and whether it has an edge, the four colours) for the staged embryos:
    flat soft colours, or plain outlines where shapes are outlines only."""
    pink, blue, green, purple = _pose_colors(p, "colors", _LIV_SOFT)
    line = p.st.fill == "none"
    lw = max(.3, p.st.stroke * .5) if p.st.stroke else max(.3, p.st.line * .5)

    def paint(col, edge=True, fill=True):
        if line:
            return f'fill="{p.st.bg if fill else "none"}" stroke="{p.st.ink}" stroke-width="{f(lw)}"'
        if not edge:
            return f'fill="{col}"'
        return f'fill="{col}" stroke="{S.darker(col, .3)}" stroke-width="{f(lw)}" stroke-linejoin="round"'
    return paint, (pink, blue, green, purple), line


def _a8_cone(p, bumps, body, paint, pink):
    """The cone on top of the sac: a low mound with a knobbly top."""
    for x, y, r in bumps:
        p.circ(x, y, r, paint(pink, edge=False))
    p.path(body, paint(pink, edge=False))


def _a8_tall_inset(p, uw, uh):
    """As _inset on its foot, but the drawing follows a box that is taller or lower than uw : uh by up to a
    third (an event's "tall"), so that a stage can be drawn slimmer or fuller like the earlier stages."""
    k = max(.8, min(1.4, (p.h / max(p.w, .01)) / (uh / uw)))
    q = _inset(p, uw, uh * k, foot=True)
    q.space(uw, uh)
    return q


def _a8_embryo_upright(p):
    """The head-fold embryo upright (E8.0): a tall sac under a knobbly cone, a pink arch inside its top, the
    amnion as a thin line sagging across, the allantois as a small bud, and the embryo in the lower half as a
    deep U with the thick head fold on one arm. pose "colors": [cone, embryo, outline, allantois]."""
    q = _a8_tall_inset(p, 100, 152)
    paint, (pink, blue, green, purple), line = _a8_soft_paints(q)
    s = min(q.w / q.uw, q.h / q.uh)
    _a8_cone(q, ((32, 22, 8), (41, 13, 9), (52, 9, 9.5), (63, 12, 9), (71, 21, 8)),
             "M24,34 C24,20 36,14 52,14 C68,14 80,20 80,34 Z", paint, pink)
    q.out.append(f'<ellipse cx="{f(q.X(50))}" cy="{f(q.Y(90))}" rx="{f(q.sx(40))}" ry="{f(q.sy(59))}" '
                 f'fill="{q.st.bg if line else "#FFFFFF"}" stroke="{q.st.ink if line else green}" '
                 f'stroke-width="{f(max(.5, 2.4 * s))}"/>')
    q.path("M13,76 C12,50 28,34 50,34 C72,34 88,50 87,76 L79,74 C79,56 67,45 50,45 C33,45 21,56 21,74 Z",
           paint(pink, edge=False))
    emb = [(20, 98), (13, 112), (15, 128), (27, 142), (50, 147), (73, 140), (85, 120), (86, 98), (82, 90),
           (77, 98), (76, 116), (67, 130), (52, 134), (41, 129), (44, 118), (51, 109), (46, 98), (35, 91)]
    q.path(_segs_path(emb[0], _smooth(emb)), paint(blue))
    q.stroke("M22,106 C31,108 35,116 29,124", q.st.ink if line else S.darker(blue, .3), w=max(.35, 1.2 * s))
    q.stroke("M14,74 C24,94 52,104 80,84", q.st.ink if line else purple, w=max(.4, 1.5 * s))
    for x, y, r in ((80, 70, 6), (75, 78, 5.5), (83, 79, 4.6), (78, 86, 4)):
        q.circ(x, y, r, paint(purple, edge=False))


def _a8_embryo_turned(p):
    """The early somite embryo as it turns (E8.5): a larger, wider sac, pale inside, under a broad knobbly cone;
    the amnion as a thin loop; the allantois as a stalk from the cone to the tail; the embryo a large U with a
    lobed head, a heart bulge and a row of somites. pose "colors": [cone, embryo, outline, allantois]."""
    q = _a8_tall_inset(p, 130, 162)
    paint, (pink, blue, green, purple), line = _a8_soft_paints(q)
    s = min(q.w / q.uw, q.h / q.uh)
    dark = q.st.ink if line else S.darker(blue, .3)
    _a8_cone(q, ((26, 30, 8), (34, 20, 9), (45, 12, 10), (58, 8, 10.5), (71, 9, 10.5), (84, 13, 10), (95, 21, 9),
                 (103, 31, 8)),
             "M18,44 C18,24 38,10 65,10 C92,10 112,24 112,44 Z", paint, pink)
    q.out.append(f'<ellipse cx="{f(q.X(65))}" cy="{f(q.Y(100))}" rx="{f(q.sx(58))}" ry="{f(q.sy(59))}" '
                 f'fill="{q.st.bg if line else S.mix("#DCDCDF", q.st.bg, .1)}" '
                 f'stroke="{q.st.ink if line else green}" stroke-width="{f(max(.5, 2.6 * s))}"/>')
    q.out.append(f'<ellipse cx="{f(q.X(60))}" cy="{f(q.Y(104))}" rx="{f(q.sx(46))}" ry="{f(q.sy(43))}" '
                 f'fill="none" stroke="{q.st.ink if line else purple}" stroke-width="{f(max(.35, 1.3 * s))}"/>')
    q.path("M76,42 L98,42 C99,58 103,72 108,88 L98,93 C92,76 84,58 76,42 Z", paint(purple, edge=False))
    q.stroke("M82,46 C88,60 95,76 101,90 M89,44 C93,58 99,72 104,86", q.st.ink if line else S.darker(purple, .3),
             w=max(.3, .9 * s))
    emb = [(30, 84), (20, 94), (24, 106), (29, 111), (19, 121), (23, 136), (42, 149), (70, 152), (95, 142),
           (107, 118), (108, 94), (103, 87), (97, 95), (95, 114), (86, 130), (69, 136), (55, 133), (50, 123),
           (59, 113), (55, 102), (48, 92), (40, 85)]
    q.path(_segs_path(emb[0], _smooth(emb)), paint(blue))
    q.stroke("M28,96 C37,98 41,105 36,111 M27,123 C36,123 40,128 39,135 M50,123 C46,116 46,108 52,103", dark,
             w=max(.35, 1.2 * s))
    for x, y in ((52, 142), (61, 144.5), (70, 145), (79, 143), (87, 138)):
        q.out.append(f'<ellipse cx="{f(q.X(x))}" cy="{f(q.Y(y))}" rx="{f(1.4 * s)}" ry="{f(2.9 * s)}" '
                     f'fill="{dark}"/>')


_A8_FORMS = {"upright": _a8_embryo_upright, "e80": _a8_embryo_upright, "headfold": _a8_embryo_upright,
             "tall": _a8_embryo_upright, "turned": _a8_embryo_turned, "turning": _a8_embryo_turned,
             "e85": _a8_embryo_turned, "somite": _a8_embryo_turned}


def _a8_embryo_form(p):
    """pose of headfold_embryo: {"form": "upright"} (E8.0) or {"form": "turned"} (E8.5): the two tall stages
    after the gastrula, in the soft palette. Returns False when the pose does not ask for one."""
    fn = _A8_FORMS.get(re.sub(r"[^a-z0-9]", "", str(p.p.get("form") or p.p.get("stage") or "").lower()))
    if not fn:
        return False
    fn(p)
    return True


@glyph("embryo_upright", "cells", "Head-fold embryo, upright in its sac (E8.0)", 26, 40, "cell_3",
       aliases=("upright head-fold embryo", "e8.0 embryo upright", "headfold upright", "head fold embryo in sac"))
def _a8_embryo_upright_g(p):
    _a8_embryo_upright(p)


@glyph("embryo_turned", "cells", "Early somite embryo, turning (E8.5)", 34, 42, "cell_3",
       aliases=("e8.5 embryo", "turning embryo", "early somite embryo turning", "embryo in yolk sac e8.5",
                "e8.5 embryo turned"))
def _a8_embryo_turned_g(p):
    _a8_embryo_turned(p)


# ---- the flat rodent hunched upright, the organ filling its trunk, arrows entering from the nose
_A8_RAT_LOWER = ("L44,138 C44,142 47,144 51,144 L92,144 C98,144 98,137 92,136 L78,133 C86,126 94,122 104,122 "
                 "C120,124 134,122 144,116 L146,136 C146,141 149,144 154,144 L164,144 C169,144 169,138 164,137 "
                 "L160,136 L162,118 C172,118 182,112 188,106 C191,104 193,101 192,98 Z")
_A8_RAT_BODY = ("M192,98 C188,88 178,80 166,76 C160,74 154,72 148,70 C142,62 134,44 122,30 C112,18 100,12 88,12 "
                "C62,12 42,34 36,66 C32,88 34,112 42,128 " + _A8_RAT_LOWER)
_A8_RAT_EDGE = ("M192,98 C186,94 176,89 166,87 C158,85 151,83 145,78 C138,66 128,52 118,43 C108,33 98,28 88,28 "
                "C66,29 51,48 48,74 C46,92 47,108 51,120")
_A8_RAT_FRONT = _A8_RAT_EDGE + " C49,124 46,127 42,128 " + _A8_RAT_LOWER
_A8_RAT_FAR = ("M156,118 L158,136 C158,141 161,144 166,144 L176,144 C181,144 181,138 176,137 L172,136 L174,116 Z "
               "M60,130 L62,140 C62,143 65,144 69,144 L110,144 C116,144 116,137 110,136 L92,128 Z")
_A8_RAT_TRUNK = ("M54,78 C55,54 70,35 90,34 C106,34 120,46 131,64 C140,80 142,100 130,110 C116,119 88,121 70,115 "
                 "C58,110 53,96 54,78 Z")
_A8_RAT_H = 120.0
_A8_RAT_ARROWS = ("M181,97 C164,80 142,62 114,56", "M181,99 C160,92 134,84 100,84", "M180,101 C164,104 146,108 120,104")


def _a8_hunched(pose):
    return str((pose or {}).get("posture") or (pose or {}).get("pose") or "").lower().strip() in (
        "hunched", "upright", "hunch", "sitting", "crouched high", "arched")


def _a8_rodent_hunched(p):
    """pose of mouse / rat: {"style": "flat", "posture": "hunched"} (and the element rat_hunched): the flat
    two-tone silhouette with its back arched high, the head low. "organ" fills the trunk inside a thin pale rim
    ("organ_color"); "arrows": true draws three arrows that enter at the nose and fan out into the organ
    ("arrow_color"; purple when none is given); "back", "facing" as for the flat rodent."""
    q = _liv_facing(_inset(p, 200, _A8_RAT_H, foot=True))
    q.space(200, 150)                   # drawn on 200 x 150 and set lower: a long low arch, not a dome
    line = q.st.fill == "none"
    light = S.luminance(q.st.bg) > .4
    body = q.part("body", q.color)
    back = _liv_back(q) if "back" in q.p else (S.mix(q.color, "#1C1C1C", .78) if light else S.lighter(q.color, .5))
    if "back" in q.p and not _on(q.p.get("back")):
        back = None
    dark = back or body
    tail = [(50, 122), (32, 140), (12, 142), (2, 124)]
    if line:
        pen = f'fill="{q.st.bg}" stroke="{q.st.ink}" stroke-width="{f(max(.5, q.st.stroke))}" stroke-linejoin="round"'
        _ribbon(q, tail, lambda t: 13 - 9 * t, pen, n=14)
        q.path(_A8_RAT_FAR, pen)
        q.ell(151, 70, 6, 8, pen)
        q.ell(161, 74, 5.5, 7.5, pen)
        q.path(_A8_RAT_BODY, pen)
        if back:
            q.stroke(_A8_RAT_EDGE, q.st.ink, w=_thin(q, .8))
    else:
        _ribbon(q, tail, lambda t: 13 - 9 * t, f'fill="{dark}"', n=14)
        q.path(_A8_RAT_FAR, f'fill="{S.mix(body, dark if back else S.darker(body, .5), .45)}"')
        q.ell(151, 70, 6, 8, f'fill="{dark}"')
        q.ell(161, 74, 5.5, 7.5, f'fill="{dark}"')
        q.path(_A8_RAT_BODY, f'fill="{dark}"')
        if back:
            q.path(_A8_RAT_FRONT, f'fill="{body}"')
    organ = re.sub(r"[^a-z]", "", str(q.p.get("organ") or "").lower())
    organ = {"lungs": "lung", "airway": "lung", "intestine": "gut", "colon": "gut", "bowel": "gut",
             "cns": "brain", "hepatic": "liver"}.get(organ, organ)
    if organ not in _RODENT_ORGANS:
        return
    col = _pc(q, "organ_color", _RODENT_ORGANS[organ][0])
    lw = max(.4, q.st.stroke * .9) if q.st.stroke else max(.4, q.st.line * .8)
    edge = f'stroke="{q.st.ink if line else S.darker(col, .4)}" stroke-width="{f(lw)}" stroke-linejoin="round"'
    if organ == "brain":
        q.ell(166, 86, 11, 7, f'fill="{q.st.bg if line else col}" {edge}')
        return
    if not line:
        q.path(_A8_RAT_TRUNK, f'fill="{S.mix(body, "#FFFFFF" if light else q.st.bg, .62)}"')
    q.path(_a7_map(_A8_RAT_TRUNK, lambda t: (97 + (t[0] - 97) * .9, 77 + (t[1] - 77) * .88)),
           f'fill="{q.st.bg if line else col}" {edge}')
    if _truthy(q.p.get("arrows")):
        ac = _pc(q, "arrow_color", "kinase") if q.p.get("arrow_color") else (q.st.ink if line else "#5B2D91")
        w = max(.7, q.st.line * 1.4)
        hs = 8.5
        for d in _A8_RAT_ARROWS:
            nums = [float(v) for v in _NUM.findall(d)]
            (cx, cy), (ex, ey) = (nums[4], nums[5]), (nums[6], nums[7])
            ln = math.hypot(ex - cx, ey - cy) or 1
            ux, uy = (ex - cx) / ln, (ey - cy) / ln
            q.stroke(d, ac, w=w)
            q.path(f"M{ex + ux * hs * .5:.1f},{ey + uy * hs * .5:.1f} "
                   f"L{ex - ux * hs * .6 - uy * hs * .5:.1f},{ey - uy * hs * .6 + ux * hs * .5:.1f} "
                   f"L{ex - ux * hs * .6 + uy * hs * .5:.1f},{ey - uy * hs * .6 - ux * hs * .5:.1f} Z", f'fill="{ac}"')


def _a8_hunched_parts(pose, name="rat_hunched"):
    t = {"lung": (.48, .52), "trunk": (.48, .52), "organ": (.48, .52), "window": (.48, .52), "head": (.84, .58),
         "brain": (.83, .57), "tail": (.1, .9), "back": (.4, .12), "nose": (.96, .65), "belly": (.6, .8)}
    g = GLYPHS[name]
    k = min(g.w / 200, g.h / _A8_RAT_H)
    ox, oy = (g.w - 200 * k) / 2, g.h - _A8_RAT_H * k
    t = {k_: (round((ox + x * 200 * k) / g.w, 3), round((oy + y * _A8_RAT_H * k) / g.h, 3))
         for k_, (x, y) in t.items()}
    if _liv_faces_left(pose):
        t = {k_: (round(1 - x, 3), y) for k_, (x, y) in t.items()}
    return t


@glyph("rat_hunched", "organisms", "Rodent, hunched (flat silhouette)", 45, 27, "organism",
       aliases=("hunched rat", "hunched rodent", "hunched mouse", "rodent silhouette hunched", "rat silhouette"))
def _a8_rat_hunched_g(p):
    _a8_rodent_hunched(p)


# ---- shaped parts that dock into one another in an assembly
def _a8_part(p, path, shine):
    p.path(path, p.solid(p.color))
    p.shine(*shine)


@glyph("part_cup", "molecules", "Protein part: a cup that holds the next part", 24, 24, "protein",
       aliases=("cup-shaped subunit", "docking cup", "notched protein", "part with a notch", "socket subunit"))
def _a8_part_cup(p):
    """A rounded body with a bay in its right side, where the next part sits. pose: {"notch": "v" (a pointed
    bay, the default) | "round"; "side": "left" turns it round}."""
    q = _liv_facing(p) if str(p.p.get("side") or "").lower().strip() not in ("left", "l") else \
        _liv_facing(_lab_sub(p, 0, 0, 1, 1, pose=dict(p.p, facing="left")))
    q.natural = p.natural
    if str(q.p.get("notch") or "").lower().strip() in ("round", "c", "bay", "cup"):
        d = ("M42,5 C62,5 80,8 92,18 C76,27 64,38 64,50 C64,62 76,73 92,82 C80,92 62,95 42,95 C18,95 4,75 4,50 "
             "C4,25 18,5 42,5 Z")
    else:
        d = ("M42,5 C62,5 80,10 93,20 C96,23 96,27 92,30 L64,50 L92,70 C96,73 96,77 93,80 C80,90 62,95 42,95 "
             "C18,95 4,75 4,50 C4,25 18,5 42,5 Z")
    _a8_part(q, d, (30, 28, 13, 9))


@glyph("part_wedge", "molecules", "Protein part: a wedge that enters a cup", 15, 16, "protein",
       aliases=("wedge-shaped subunit", "chevron subunit", "arrowhead protein", "effector wedge", "docking wedge"))
def _a8_part_wedge(p):
    """A wedge whose point (on the left) enters the bay of a cup, with a bay of its own behind for the next
    part. pose: {"notch": false} a plain back; {"side": "right"} points the other way."""
    q = p if str(p.p.get("side") or "").lower().strip() not in ("right", "r") else \
        _liv_facing(_lab_sub(p, 0, 0, 1, 1, pose=dict(p.p, facing="left")))
    q.natural = p.natural
    if "notch" in q.p and not _on(q.p.get("notch")):
        d = "M5,50 C4,47 5,45 8,42 L82,7 C89,4 95,8 95,15 L95,85 C95,92 89,96 82,93 L8,58 C5,55 4,53 5,50 Z"
    else:
        d = ("M5,50 C4,47 5,45 8,42 L80,6 C88,3 95,9 92,17 L66,50 L92,83 C95,91 88,97 80,94 L8,58 "
             "C5,55 4,53 5,50 Z")
    _a8_part(q, d, (44, 36, 12, 7))


@glyph("part_lobe", "molecules", "Protein part: a lobe on a stalk", 22, 24, "protein",
       aliases=("lobe on a stalk", "stalked domain", "tethered domain", "domain on a linker", "stalked lobe"))
def _a8_part_lobe(p):
    """An oval lobe held out on a short stalk from the lower left (where it joins the part before it). pose:
    {"stalk": false} the lobe alone; {"side": "left"} mirrors it."""
    q = p if str(p.p.get("side") or "").lower().strip() not in ("left", "l") else \
        _liv_facing(_lab_sub(p, 0, 0, 1, 1, pose=dict(p.p, facing="left")))
    q.natural = p.natural
    if _on(q.p.get("stalk", True)):
        q.path("M4,90 C14,74 26,62 40,54 L50,66 C36,72 24,84 16,98 C10,100 4,96 4,90 Z", q.solid(q.tone(-.12)))
    lobe = [(60 + 36 * math.cos(t) * math.cos(-.6) - 25 * math.sin(t) * math.sin(-.6),
             38 + 36 * math.cos(t) * math.sin(-.6) + 25 * math.sin(t) * math.cos(-.6))
            for t in (i * math.pi / 6 for i in range(12))]
    _a8_part(q, _segs_path(lobe[0], _smooth(lobe)), (52, 28, 11, 7))


_A8_PARTS = {
    "embryo_upright": {"cone": (.5, .08), "ectoplacental cone": (.5, .08), "sac": (.12, .5), "yolk sac": (.12, .5),
                       "amnion": (.4, .62), "allantois": (.79, .5), "embryo": (.5, .92), "head fold": (.2, .76),
                       "head": (.2, .76), "headfold": (.2, .76)},
    "embryo_turned": {"cone": (.5, .08), "ectoplacental cone": (.5, .08), "sac": (.07, .6), "yolk sac": (.07, .6),
                      "amnion": (.3, .4), "allantois": (.72, .42), "embryo": (.5, .9), "head": (.2, .62),
                      "heart": (.42, .7), "somites": (.52, .89), "somite": (.52, .89), "tail": (.8, .6)},
    "part_cup": {"notch": (.66, .5), "bay": (.66, .5), "pocket": (.66, .5), "body": (.3, .5)},
    "part_wedge": {"point": (.05, .5), "tip": (.05, .5), "notch": (.68, .5), "bay": (.68, .5)},
    "part_lobe": {"lobe": (.6, .38), "stalk": (.2, .78), "linker": (.2, .78), "foot": (.08, .94)},
    "flagellum": {"filament": (.5, .3), "body": (.5, .79), "motor": (.5, .79), "basal body": (.5, .79)},
}
_A8_POSED = {"mouse": lambda q: _a8_hunched_parts(q, "mouse") if _a7_is_flat(q) and _a8_hunched(q) else {},
             "rat": lambda q: _a8_hunched_parts(q, "rat") if _a7_is_flat(q) and _a8_hunched(q) else {},
             "rat_hunched": _a8_hunched_parts}
_A8_PARTS["rat_hunched"] = _a8_hunched_parts({})


def _a8_join_parts(parts, posed):
    """The tables of _A8_PARTS joined to what the elements already name (for PARTS.update), and the posed parts
    of this block set after those part_at already knows."""
    for name, fn in _A8_POSED.items():
        old = posed.get(name)
        posed[name] = (lambda q, old=old, fn=fn: {**(old(q) if old else {}), **fn(q)})
    return {k: {**parts.get(k, {}), **v} for k, v in _A8_PARTS.items()}


# Named parts of some elements, as fractions of the element's box: where a leader line to a label starts.
PARTS = {
    "coronavirus": {"spike": (.88, .28), "envelope": (.293, .7), "rna": (.5, .45), "membrane": (.293, .7),
                    "genome": (.5, .45), "nucleocapsid": (.373, .422), "s": (.88, .28), "m": (.21, .5),
                    "e": (.19, .583), "n": (.373, .422), "spike protein": (.88, .28), "s protein": (.88, .28),
                    "membrane protein": (.21, .5), "m protein": (.21, .5), "envelope protein": (.19, .583),
                    "e protein": (.19, .583), "n protein": (.373, .422), "nucleoprotein": (.373, .422),
                    "lipid": (.293, .7), "grna": (.5, .45)},
    "virus": {"capsid": (.5, .5), "fibre": (.93, .34), "spike": (.93, .34), "fiber": (.93, .34), "genome": (.5, .5)},
    "aav": {"capsid": (.25, .35), "genome": (.5, .62), "cargo": (.5, .62)},
    "phage": {"head": (.5, .25), "tail": (.5, .62), "fibres": (.3, .92), "capsid": (.5, .25), "fibers": (.3, .92)},
    "cell": {"nucleus": (.56, .46), "membrane": (.05, .45), "cytoplasm": (.24, .7), "nucleolus": (.61, .5),
             "plasma membrane": (.05, .45), "cytosol": (.24, .7)},
    "round_cell": {"nucleus": (.5, .5), "membrane": (.06, .5), "cytoplasm": (.18, .72)},
    "nucleus": {"nucleolus": (.47, .42), "envelope": (.03, .5), "chromatin": (.3, .68), "nuclear envelope": (.03, .5)},
    "neuron": {"soma": (.26, .5), "dendrite": (.08, .22), "axon": (.62, .49), "terminal": (.95, .5),
               "cell body": (.26, .5), "dendrites": (.08, .22), "synapse": (.95, .5)},
    "bacterium": {"body": (.4, .5), "flagellum": (.93, .52), "cell": (.4, .5)},
    "mitochondrion": {"cristae": (.5, .5), "outer membrane": (.04, .5), "matrix": (.5, .5), "membrane": (.04, .5)},
    "antibody": {"fab": (.2, .2), "fc": (.5, .8), "hinge": (.5, .47), "light chain": (.9, .12),
                 "heavy chain": (.3, .3), "variable region": (.12, .08), "antigen-binding site": (.12, .08)},
    "gpcr": {"pocket": (.5, .2), "ligand": (.5, .2), "binding pocket": (.5, .2), "loop tip": (1.17, 1.05),
             "loop": (1.0, 1.16), "icl3": (1.0, 1.16), "core": (.7, .82), "n terminus": (.13, .04),
             "c terminus": (.97, .78), "helices": (.3, .5), "bundle": (.3, .5)},
    "macrophage_ruffled": {"blebs": (.9, .3), "bleb": (.9, .3), "vesicles": (.97, .52), "ruffles": (.1, .32),
                           "ruffle": (.1, .32), "nucleus": (.5, .5), "membrane": (.25, .2), "cytoplasm": (.33, .6)},
    "epithelium_section": {"senescent cell": (.57, .65), "senescent": (.57, .65), "epithelium": (.26, .4),
                           "epithelial cell": (.26, .4), "layer": (.47, .2), "immune cell": (.47, .2),
                           "immune layer": (.47, .2), "signals": (.84, .62), "cytokines": (.84, .62),
                           "pathogen": (.065, .11), "virus": (.065, .11), "nucleus": (.27, .1)},
    "protein_lobed": {"cleft": (.2, .61), "cut": (.67, .4), "lobe 1": (.5, .84), "lobe 2": (.72, .3),
                      "lobe 3": (.33, .18), "active site": (.2, .61)},
    "scfv": {"linker": (.5, .05), "stalk": (.5, .85), "vh": (.26, .33), "vl": (.74, .33), "hinge": (.5, .85)},
    "mouse": {"lung": (.47, .5), "trunk": (.47, .5), "organ": (.47, .5), "head": (.86, .55), "tail": (.05, .6),
              "brain": (.8, .47)},
    "rat": {"lung": (.49, .55), "trunk": (.49, .55), "organ": (.49, .55), "head": (.87, .6), "tail": (.04, .65),
            "brain": (.83, .54)},
    "plant": {"shoot": (.5, .2), "leaf": (.2, .5), "root": (.5, .92), "rosette": (.5, .85), "flower": (.5, .08)},
}
# parts that move with the pose: glyph -> fn(pose) -> {part: (fx, fy)}; part_at looks here first when it is
# given the element's pose
_POSED_PARTS = {
    "gpcr": lambda q: (lambda tip: {"loop tip": tip, "loop": tip, "icl3": tip, "probe": tip})(
        {"close": (.69, 1.04), "left": (-.09, 1.14)}.get(
            {"in": "close", "compact": "close", "closed": "close", "folded": "close", "away": "left"}.get(
                str(q.get("loop") or "").lower(), str(q.get("loop") or "").lower()), (1.17, 1.05))),
    "macrophage_ruffled": lambda q: ({"blebs": (.1, .3), "bleb": (.1, .3), "vesicles": (.03, .52),
                                      "ruffles": (.9, .32), "ruffle": (.9, .32)}
                                     if str(q.get("blebbing") or "").lower() in ("left", "l") else {}),
}


def part_at(name, part, pose=None):
    """Where a named part of an element lies, as fractions of its box; None when the element names no such part.
    With the element's pose, a part that moves with the pose (a receptor's loop tip) is found where it is."""
    g = find(name)
    k = str(part or "").lower().strip()
    table = PARTS.get(g.name if g else "", {})
    if isinstance(pose, dict) and g and g.name in _POSED_PARTS:
        table = {**table, **_POSED_PARTS[g.name](pose)}
    return table.get(k) or table.get(k.rstrip("s")) or table.get(k.replace("_", " "))


PARTS.update(_liv_join_parts(PARTS, _POSED_PARTS))
PARTS.update(_LAB_PARTS)
PARTS.update(_a7_join_parts(PARTS, _POSED_PARTS))
PARTS.update(_a8_join_parts(PARTS, _POSED_PARTS))


def find(name):
    if not name:
        return None
    if name in GLYPHS:
        return GLYPHS[name]
    n = _index().get(_key(name))
    return GLYPHS.get(n) if n else None


def nearest(name, default="protein"):
    """The glyph closest to a name a model or a person typed: exact, alias, contained word, then fuzzy."""
    g = find(name)
    if g:
        return g.name
    k = _key(name or "")
    if len(k) < 3:                    # "A", "B", "II": a letter or a numeral names no element
        return default
    idx = _index()
    for alias, n in sorted(idx.items(), key=lambda kv: -len(kv[0])):
        if len(alias) >= 3 and (alias in k or (len(k) >= 4 and k in alias)):
            return n
    m = difflib.get_close_matches(k, list(idx), n=1, cutoff=0.6)
    return idx[m[0]] if m else default


def register(g):
    """Add a glyph (an imported icon) to the catalog."""
    global _INDEX
    GLYPHS[g.name] = g
    _INDEX = None


def draw(doc, name, x, y, w=None, h=None, color=None, eid=None, params=None, label=None, cls="sc-el",
         proposed=False):
    """The glyph centred at (x, y), w x h pt (its default size when not given), as an SVG group. proposed: drawn
    as something proposed, not seen (a dashed outline round a pale fill, in every style)."""
    g = find(name) or GLYPHS["protein"]
    w = w or g.w
    h = h or g.h
    col = color or doc.style.color(g.role)
    pen = Pen(doc, x - w / 2, y - h / 2, w, h, col, params)
    # natural colours unless the element was given a colour of its own (the role's colour is not one)
    pen.natural = color is None or str(color).lower() == str(doc.style.color(g.role)).lower()
    was = doc.proposed
    doc.proposed = bool(proposed) or was
    try:
        g.draw(pen)
    finally:
        doc.proposed = was
    body = pen.svg()
    filt = ""
    if proposed:
        cls += " sc-proposed"
    if doc.style.shadow and not doc.flat and not proposed and g.category not in ("genetic", "symbols", "states", "readouts", "nucleic"):
        filt = f' filter="{doc.shadow_filter()}"'
    rot = (params or {}).get("rotate")
    tr = f' transform="rotate({f(rot)} {f(x)} {f(y)})"' if rot else ""
    ida = f' id="{esc(eid)}"' if eid else ""
    lab = f' data-label="{esc(label)}"' if label else ""
    return f'<g{ida} class="{cls} sc-glyph-{g.name}" data-glyph="{g.name}"{lab}{filt}{tr}>{body}</g>'


_PARTS = {}


def parts(name):
    """The parts of an element that take their own colour (pose {"colors": {part: colour}}), found by drawing it
    once small and once large and noting what it asks for."""
    global _ASKED
    if name not in _PARTS:
        from .svg import Doc
        g = GLYPHS.get(name)
        got = set(g.extra.get("parts", ())) if g is not None else set()
        if g is not None and not g.extra.get("parts"):     # declared parts need no drawing (a 3D element)
            for size in (24, 80):
                _ASKED = set()
                try:
                    draw(Doc(S.DEFAULT, 200, 200), name, 100, 100, size * g.w / max(g.w, g.h),
                         size * g.h / max(g.w, g.h))
                except Exception:        # noqa: BLE001  a part list is a convenience, not a reason to fail
                    pass
                got |= _ASKED
        _ASKED = None
        _PARTS[name] = sorted(got)
    return _PARTS[name]


def catalog():
    return [{"name": g.name, "category": g.category, "label": g.label, "w": g.w, "h": g.h, "role": g.role,
             "membrane": g.membrane, "baseline": g.baseline, "aliases": list(g.aliases), "source": g.source,
             "license": g.license, "tier": g.extra.get("tier", "core"), "parent": g.extra.get("parent"),
             "parts": parts(g.name)}
            for g in GLYPHS.values()]


# ------------------------------------------------------------------ small editorial illustrations
# Flat scenes, figures and signs of the kind a journal sets beside its numbers: a few flat tones of one colour
# (dark figures in front, paler props behind, a pale soft backdrop) and one accent. Everything here is built from
# three flat shapes: ("P", path) a closed filled path, ("L", path, width) a round-ended stroke, ("C", cx, cy, r) a
# disc. A prop is a function that returns [(tone, shapes), ...] standing on (0, 0) and 100 tall, so a scene is a
# list of placements and a new scene is one more entry in _ILL_SCENES.
def _ill_tr(d, x, y, s=1.0, m=1, rot=0.0):
    """A path with its points scaled by s (mirrored when m is -1), turned by rot degrees and moved to (x, y)."""
    ca, sa = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    out = []
    for cmd, args in _CMD.findall(d):
        n = [float(v) for v in _NUM.findall(args)]
        pts = [(m * s * n[i], s * n[i + 1]) for i in range(0, len(n) - 1, 2)]
        out.append(cmd.upper() + " ".join(f"{x + u * ca - v * sa:.2f},{y + u * sa + v * ca:.2f}" for u, v in pts))
    return " ".join(out)


def _ill_at(shapes, x, y, s=1.0, flip=False, rot=0.0):
    """Shapes drawn about (0, 0), set at (x, y) at the scale s; flip mirrors them left to right."""
    m = -1 if flip else 1
    ca, sa = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    out = []
    for sh in shapes:
        if sh[0] == "C":
            u, v = m * s * sh[1], s * sh[2]
            out.append(("C", x + u * ca - v * sa, y + u * sa + v * ca, sh[3] * s))
        elif sh[0] == "P":
            out.append(("P", _ill_tr(sh[1], x, y, s, m, rot)))
        else:
            out.append(("L", _ill_tr(sh[1], x, y, s, m, rot), sh[2] * s))
    return out


def _ill_put(p, shapes, fill, edge=None, ew=0.0):
    """Flat shapes in one colour. With an edge the group is outlined once, round all of it together (the halo that
    parts one figure from the next, or the outline of a style that draws outlines only)."""
    k = min(p.w / p.uw, p.h / p.uh)
    passes = ([(edge, ew)] if edge and ew > 0 else []) + [(fill, 0.0)]
    hollow = bool(edge) and ew > 0 and fill == p.st.bg and p.st.fill == "none"
    for col, grow in passes:
        for sh in shapes:
            if sh[0] == "C":
                p.out.append(f'<circle cx="{f(p.X(sh[1]))}" cy="{f(p.Y(sh[2]))}" r="{f(sh[3] * k + grow)}" '
                             f'fill="{col}"/>')
            elif sh[0] == "P":
                more = f' stroke="{col}" stroke-width="{f(2 * grow)}" stroke-linejoin="round"' if grow else ""
                p.out.append(f'<path d="{p.d(sh[1])}" fill="{col}"{more}/>')
            else:
                w = sh[2] * k
                if hollow and w < 2.5 * ew:          # too thin to be drawn hollow: one plain line
                    if grow:
                        p.out.append(f'<path d="{p.d(sh[1])}" fill="none" stroke="{col}" stroke-width="'
                                     f'{f(max(w, ew))}" stroke-linecap="round" stroke-linejoin="round"/>')
                    continue
                p.out.append(f'<path d="{p.d(sh[1])}" fill="none" stroke="{col}" stroke-width="{f(w + 2 * grow)}" '
                             f'stroke-linecap="round" stroke-linejoin="round"/>')


def _ill_tones(p, color=None, ground=None, accent=None):
    """The paints of a flat illustration: tone(t) -> (fill, edge, edge width). t runs from 0 (the figures' colour)
    to 1 (the backdrop), below 0 darker than the figures; "accent", "white" and "ground" name the other paints.
    Where shapes are outlines only, every tone is the page colour inside an outline that greys as the tone pales."""
    st = p.st
    color = color or p.color
    ground = ground or S.mix(color, st.bg, .84)
    accent = accent or _c(p, "accent")
    pale = S.luminance(st.bg) > .4
    white = st.bg if pale else S.mix(color, "#FFFFFF", .75)

    def tone(t):
        if st.fill == "none":
            if t == "accent":
                return st.bg, accent, max(st.stroke, .4)
            k = {"white": .5, "ground": 1.0}.get(t, t)
            return (st.bg, st.ink if k < .25 else st.muted if k < .75 else st.rule,
                    max(st.stroke * (1 if k < .25 else .7), .3))
        if t in ("accent", "white", "ground"):
            return {"accent": accent, "white": white, "ground": ground}[t], None, 0.0
        t = float(t)
        return (S.darker(color, min(.6, -t)) if t < 0 else S.mix(color, ground, min(1.0, t))), None, 0.0
    tone.ground, tone.color, tone.accent = ground, color, accent
    return tone


def _ill_layers(p, tone, layers, base=0.0, halo=None):
    """A prop's layers [(tone, shapes), ...], each tone shifted by base (a prop set further back is paler)."""
    for t, shapes in layers:
        if isinstance(base, str):                    # the whole prop in one named paint
            t = base
        elif not isinstance(t, str):
            t = round(max(-.6, min(1.0, t + base)), 1)          # in steps, so a scene holds a few tones, not many
        fill, edge, ew = tone(t)
        if halo and not edge:
            edge, ew = halo
        _ill_put(p, shapes, fill, edge, ew)


def _ill_oval(cx, cy, rx, ry):
    k = .5523
    return (f"M{cx - rx},{cy} C{cx - rx},{cy - ry * k} {cx - rx * k},{cy - ry} {cx},{cy - ry} "
            f"C{cx + rx * k},{cy - ry} {cx + rx},{cy - ry * k} {cx + rx},{cy} "
            f"C{cx + rx},{cy + ry * k} {cx + rx * k},{cy + ry} {cx},{cy + ry} "
            f"C{cx - rx * k},{cy + ry} {cx - rx},{cy + ry * k} {cx - rx},{cy} Z")


def _ill_box(x0, y0, x1, y1):
    return f"M{x0},{y0} L{x1},{y0} L{x1},{y1} L{x0},{y1} Z"


def _ill_wedge(cx, cy, r, ax, ay, a0, a1):
    """A slice of a disc from the point (ax, ay) inside it to the arc a0..a1 (degrees) of its rim."""
    def at(a, q=1.0):
        return cx + r * q * math.cos(math.radians(a)), cy + r * q * math.sin(math.radians(a))
    (x0, y0), (x1, y1) = at(a0), at(a1)
    mx, my = at((a0 + a1) / 2, 1 / math.cos(math.radians((a1 - a0) / 2)))
    return f"M{ax:.1f},{ay:.1f} L{x0:.1f},{y0:.1f} Q{mx:.1f},{my:.1f} {x1:.1f},{y1:.1f} Z"


# ---- the figures
_ILL_POSES = {"standing": "stand", "front": "stand", "walking": "walk", "side": "walk", "run": "walk",
              "waving": "wave", "arm up": "wave", "reaching": "reach", "play": "reach", "playing": "reach",
              "sitting": "sit", "seated": "sit"}


def _ill_person(kind="adult", pose="stand", leg=None):
    """A flat figure with a round head standing on (0, 0), 100 tall: kind "adult" or "child" (a larger head, a
    shorter body: draw it smaller); pose "stand" (from the front), "wave" (one arm up), "walk" and "reach" (from
    the side, facing right), "sit" (from the front, the legs short). Returns the shapes of one silhouette."""
    child = str(kind).lower() in ("child", "kid", "infant", "boy", "girl")
    pose = _ILL_POSES.get(str(pose).lower(), str(pose).lower())
    hr, sh, aw, lw = (12.5, 13.0, 8.4, 11.4) if child else (9.6, 14.5, 8.0, 11.0)
    leg = (.62 if pose == "sit" else 1.0) if leg is None else leg
    o = (1 - leg) * 36                           # how far a shorter leg lowers the body
    top, hip = -100 + 2 * hr + 2.6 + o, (-38.0 if child else -40.0) + o
    side = pose in ("walk", "reach")
    if side:
        sh *= .62
    body = (f"M-5,{top:.1f} L5,{top:.1f} C{sh - 3:.1f},{top:.1f} {sh:.1f},{top + 3:.1f} {sh + .5:.1f},{top + 9:.1f} "
            f"L{sh - 2:.1f},{hip:.1f} L{-sh + 2:.1f},{hip:.1f} L{-sh - .5:.1f},{top + 9:.1f} "
            f"C{-sh:.1f},{top + 3:.1f} {-sh + 3:.1f},{top:.1f} -5,{top:.1f} Z")
    foot = -lw / 2
    out = [("C", 1.5 if side else 0.0, -100 + hr + o, hr), ("P", body)]
    if side:
        out += [("L", f"M-1,{hip - 3:.1f} L-10.5,{foot:.1f}", lw * .92),
                ("L", f"M1,{hip - 3:.1f} L9.5,{foot:.1f}", lw * .92),
                ("L", f"M-1,{top + 7:.1f} L-11,{hip - 7:.1f}", aw * .88),
                ("L", f"M2,{top + 7:.1f} L16,{top - 15:.1f}" if pose == "reach"
                 else f"M1,{top + 7:.1f} L11,{hip - 9:.1f}", aw * .88)]
    else:
        lx, ax = sh - lw / 2 - 2.0, sh + .8
        out += [("L", f"M{-lx:.1f},{hip - 3:.1f} L{-lx:.1f},{foot:.1f}", lw),
                ("L", f"M{lx:.1f},{hip - 3:.1f} L{lx:.1f},{foot:.1f}", lw),
                ("L", f"M{-ax:.1f},{top + 9.5:.1f} L{-ax - 3.2:.1f},{hip - 3:.1f}", aw),
                ("L", f"M{ax:.1f},{top + 8.5:.1f} L{ax + 7:.1f},{top - 19:.1f}" if pose == "wave"
                 else f"M{ax:.1f},{top + 9.5:.1f} L{ax + 3.2:.1f},{hip - 3:.1f}", aw)]
    return out


# ---- the props: each stands on (0, 0) and is 100 tall; a tone is added to the tone it is placed with
def _ill_tree(shape="tall", **_):
    shape = {"round": "round", "bush": "round", "lobed": "round", "bare": "bare", "winter": "bare",
             "pine": "pine", "conifer": "pine", "fir": "pine"}.get(str(shape).lower(), "tall")
    twigs = [("L", "M0,0 L0,-64 M0,-34 L13,-52 M0,-46 L-11,-62", 3.2)]
    if shape == "bare":
        return [(0, [("L", "M0,0 L0,-78 M0,-30 L20,-62 M0,-44 L-18,-74 M0,-62 L10,-94 M-9,-59 L-22,-62 M10,-46 L26,-48 "
                           "M0,-78 L-6,-100", 2.6)])]
    if shape == "pine":
        return [(-.2, [("L", "M0,0 L0,-30", 5)]),
                (0, [("P", "M0,-100 L20,-62 L11,-62 L27,-34 L15,-34 L32,-12 L-32,-12 L-15,-34 L-27,-34 L-11,-62 "
                           "L-20,-62 Z")])]
    if shape == "round":
        return [(0, [("C", -17, -52, 21), ("C", 16, -50, 23), ("C", 0, -72, 27)]), (-.2, twigs)]
    return [(0, [("P", "M0,-100 C21,-100 31,-68 31,-50 C31,-32 18,-20 0,-20 C-18,-20 -31,-32 -31,-50 "
                       "C-31,-68 -21,-100 0,-100 Z")]), (-.2, twigs)]


_ILL_BLOCKS = ((-78, 24, 60), (-52, 20, 86), (-30, 28, 70), (0, 19, 100), (21, 26, 56), (49, 28, 80), (-98, 18, 40),
               (79, 18, 46))


def _ill_skyline(count=6, **_):
    blocks = sorted(_ILL_BLOCKS[:max(2, min(len(_ILL_BLOCKS), int(count)))])
    off = -(blocks[0][0] + blocks[-1][0] + blocks[-1][1]) / 2
    walls = " ".join(_ill_box(x + off, -h, x + off + w, 0) for x, w, h in blocks)
    panes = " ".join(_ill_box(x + off + 4 + i * 8, -h + 8 + j * 15, x + off + 8 + i * 8, -h + 14 + j * 15)
                     for x, w, h in blocks for i in range(int((w - 6) // 8))
                     for j in range(int((h - 14) // 15)) if (i + j + int(x)) % 3)
    return [(0, [("P", walls)]), (.4, [("P", panes)])]


def _ill_sofa(**_):
    return [(0, [("P", "M-58,-100 L58,-100 C66,-100 70,-95 70,-88 L70,-30 L-70,-30 L-70,-88 C-70,-95 -66,-100 "
                       "-58,-100 Z")]),
            (-.3, [("L", "M-62,-8 L-64,0 M62,-8 L64,0", 4)]),
            (-.1, [("P", "M-60,-48 L60,-48 L60,-10 L-60,-10 Z")]),
            (.1, [("L", "M0,-46 L0,-13", 1.6)]),
            (-.1, [("P", "M-84,-66 C-84,-74 -78,-78 -71,-78 C-64,-78 -58,-74 -58,-66 L-58,-8 L-84,-8 Z"),
                    ("P", "M84,-66 C84,-74 78,-78 71,-78 C64,-78 58,-74 58,-66 L58,-8 L84,-8 Z")])]


def _ill_lamp(**_):
    return [(-.1, [("L", "M0,-2 L0,-76", 2.6), ("L", "M-11,-1.5 L11,-1.5", 3.4)]),
            (0, [("P", "M-10,-100 L10,-100 L19,-72 L-19,-72 Z")])]


def _ill_shelf(**_):
    return [(-.2, [("L", "M-52,-3 L52,-3", 6)]),
            (0, [("P", " ".join(_ill_box(x, -h, x + 12, -6) for x, h in ((-44, 74), (-18, 88), (-5, 70))))]),
            ("accent", [("P", _ill_box(-31, -62, -19, -6))]),
            (-.1, [("P", "M20,-34 L44,-34 L40,-6 L24,-6 Z"),
                   ("P", "M32,-34 Q22,-62 14,-80 Q32,-66 32,-34 Z M32,-34 Q34,-70 40,-96 Q46,-66 32,-34 Z "
                         "M32,-34 Q44,-58 56,-70 Q50,-48 32,-34 Z")])]


def _ill_cabinet(**_):
    return [(0, [("P", "M-46,-100 L46,-100 L46,-8 L-46,-8 Z")]), (-.3, [("L", "M-38,-8 L-39,0 M38,-8 L39,0", 5)]),
            (.4, [("P", _ill_box(-38, -90, 38, -56) + " " + _ill_box(-38, -48, 38, -16))]),
            (-.2, [("L", "M-7,-73 L7,-73 M-7,-32 L7,-32", 3.4)])]


def _ill_plant(**_):
    return [(0, [("P", "M0,-36 Q-26,-56 -40,-92 Q-8,-72 0,-36 Z M0,-36 Q-8,-72 0,-100 Q12,-70 0,-36 Z "
                       "M0,-36 Q16,-66 42,-84 Q30,-50 0,-36 Z M0,-36 Q-30,-44 -46,-58 Q-22,-62 0,-36 Z "
                       "M0,-36 Q28,-42 48,-52 Q26,-60 0,-36 Z")]),
            (-.2, [("P", "M-20,-38 L20,-38 L15,0 L-15,0 Z")])]


def _ill_books(**_):
    return [(0, [("P", _ill_box(-50, -34, 46, 0))]), ("accent", [("P", _ill_box(-42, -68, 50, -34))]),
            (-.2, [("P", _ill_box(-46, -100, 38, -68))])]


def _ill_clock(time="10:10", **_):
    m_ = re.match(r"\s*(\d{1,2})\s*[:.h]?\s*(\d{1,2})?", str(time))
    hh, mm = (int(m_.group(1)) % 12, int(m_.group(2) or 0) % 60) if m_ else (10, 10)
    ah, am = math.radians((hh + mm / 60) * 30 - 90), math.radians(mm * 6 - 90)
    hands = (f"M0,-50 L{22 * math.cos(ah):.1f},{-50 + 22 * math.sin(ah):.1f} "
             f"M0,-50 L{32 * math.cos(am):.1f},{-50 + 32 * math.sin(am):.1f}")
    ticks = " ".join(f"M{38 * math.cos(a):.1f},{-50 + 38 * math.sin(a):.1f} L{42 * math.cos(a):.1f},"
                     f"{-50 + 42 * math.sin(a):.1f}" for a in (i * math.pi / 2 for i in range(4)))
    return [(0, [("C", 0, -50, 50)]), ("white", [("C", 0, -50, 43)]), (0, [("L", hands, 5.5), ("L", ticks, 3.5)])]


def _ill_ball(**_):
    return [("accent", [("C", 0, -50, 50)]),
            ("white", [("P", " ".join(_ill_wedge(0, -50, 50, 12, -74, a0, a1)
                                      for a0, a1 in ((-38, 2), (62, 96), (136, 166), (200, 232), (268, 296))))]),
            ("accent", [("L", _ill_oval(0, -50, 48, 48), 4)])]


def _ill_balloon(**_):
    return [(-.1, [("L", "M0,-44 C4,-30 -4,-16 0,0", 1.6)]),
            ("accent", [("P", "M0,-100 C16,-100 24,-88 24,-74 C24,-60 12,-48 3,-45 L5,-40 L-5,-40 L-3,-45 "
                              "C-12,-48 -24,-60 -24,-74 C-24,-88 -16,-100 0,-100 Z")])]


def _ill_bench(**_):
    return [(0, [("L", "M-90,-52 L90,-52", 14), ("L", "M-90,-90 L90,-90", 12),
                 ("L", "M-70,-48 L-70,-4 M70,-48 L70,-4", 9),
                 ("L", "M-80,-88 L-80,-52 M80,-88 L80,-52", 7)])]


def _ill_dog(**_):
    return [("accent", [("L", "M-26,-46 L20,-46", 24), ("C", 36, -72, 15), ("L", "M44,-66 L58,-62", 9),
                        ("L", "M30,-86 L27,-98", 8),
                        ("L", "M-28,-38 L-31,-5 M-14,-38 L-12,-5 M14,-38 L12,-5 M26,-38 L29,-5", 7.5),
                        ("L", "M-36,-52 L-52,-74", 6.5)])]


def _ill_cloud(**_):
    return [(0, [("C", -30, -34, 30), ("C", 4, -56, 44), ("C", 44, -30, 28), ("L", "M-34,-16 L46,-16", 32)])]


def _ill_prop_person(kind="adult", pose="stand", **_):
    return [(0, _ill_person(kind, pose))]


_ILL_PROPS = {"tree": _ill_tree, "skyline": _ill_skyline, "sofa": _ill_sofa, "lamp": _ill_lamp, "shelf": _ill_shelf,
              "cabinet": _ill_cabinet, "plant": _ill_plant, "books": _ill_books, "clock": _ill_clock,
              "ball": _ill_ball, "balloon": _ill_balloon, "bench": _ill_bench, "dog": _ill_dog, "cloud": _ill_cloud,
              "person": _ill_prop_person}


def _ill_props(p, tone, props, front=False):
    """Set props into the drawing: each (name or shapes, x, foot y, height, tone, options). A name is one of
    _ILL_PROPS; plain shapes are drawn as they are, in the scene's own coordinates. Options: "flip", "front"
    (drawn before the figures or after them) and whatever the prop itself takes."""
    for name, x, y, h, t, *rest in props:
        opt = dict(rest[0]) if rest else {}
        if bool(opt.pop("front", False)) != front:
            continue
        if not isinstance(name, str):
            _ill_layers(p, tone, [(t, name)])
            continue
        flip = bool(opt.pop("flip", False))
        layers = _ILL_PROPS[name](**opt)
        _ill_layers(p, tone, [(lt, _ill_at(shapes, x, y, h / 100, flip)) for lt, shapes in layers], base=t)


def _ill_people(p, tone, people, n=None, colors=None, halo=None):
    """The figures of a scene, the first n of them: each (kind, x, foot y, height, pose, flip). They are drawn
    back to front, each with a thin edge of the ground colour so that two that overlap stay two (halo: that
    edge as a share of its usual weight)."""
    k = min(p.w / p.uw, p.h / p.uh)
    chosen = list(enumerate(people[:len(people) if n is None else max(0, n)]))
    for i, (kind, x, y, h, pose, *rest) in sorted(chosen, key=lambda e: e[1][2]):
        fill, edge, ew = tone(0)
        if colors and p.st.fill != "none":
            fill = colors[i % len(colors)]
        if not edge:
            edge, ew = tone.ground, max(.35, min(1.1, h * k * .022))
            if halo:
                ew = max(.3, ew * halo)
        _ill_put(p, _ill_at(_ill_person(kind, pose), x, y, h / 100, bool(rest and rest[0])), fill, edge, ew)


def _ill_edge(p, col, dark=.34):
    """The outline a style gives a drawn thing of this colour, and its weight (0: the style draws none). Drawn
    very small, a thing keeps a thinner outline, so that it does not close up."""
    line = p.st.fill == "none"
    ew = max(p.st.stroke, .35) if (line or (p.st.outline != "none" and p.st.stroke > 0)) else 0.0
    if ew:
        ew = max(.2, min(ew, min(p.w, p.h) * .045))
    edge = p.st.ink if line else (p.st.edge or p.st.ink) if p.st.outline == "ink" else S.darker(col, dark)
    return (edge if ew else None), ew


# name -> the drawing's size, the backdrop, the props and the figures (the most important first)
_ILL_SCENES = {
    "park": {
        "size": (160, 110),
        "blob": "M16,102 C4,102 0,88 8,76 C-2,62 4,40 22,36 C22,16 46,6 62,16 C74,2 102,2 112,16 C128,6 150,18 "
                "148,38 C162,46 164,66 154,78 C162,90 156,102 144,102 Z",
        "props": [("cloud", 44, 30, 9, "white"), ("skyline", 88, 90, 58, .8), ("tree", 26, 92, 64, .5),
                  ("tree", 46, 90, 38, .6), ("tree", 132, 91, 46, .6), ("tree", 147, 91, 34, .3, {"shape": "bare"}),
                  ([("P", "M10,89 L151,89 C160,93 158,102 144,102 L16,102 C4,102 2,93 10,89 Z")], 0, 0, 0, .8),
                  ([("L", "M26,97 L36,97 M48,97 L58,97 M70,97 L80,97 M92,97 L102,97 M114,97 L124,97 M136,97 L144,97",
                     1.3)], 0, 0, 0, "white"),
                  ("bench", 17, 96, 10, .3), ("person", 118, 93, 21, .4, {"pose": "walk"}),
                  ("person", 107, 93, 13, .4, {"kind": "child", "pose": "walk"}),
                  ("dog", 136, 95, 8, 0), ("balloon", 104, 78, 26, 0, {"front": True})],
        "people": [("adult", 62, 97, 47, "stand"), ("adult", 77, 97, 49, "stand"), ("child", 46, 98, 29, "stand"),
                   ("child", 94, 98, 27, "wave")]},
    "home": {
        "size": (150, 112),
        "blob": "M28,24 C50,2 102,0 126,20 C148,38 152,72 134,92 C118,108 38,110 20,92 C2,74 6,46 28,24 Z",
        "props": [([("P", _ill_oval(75, 99, 70, 8.5))], 0, 0, 0, .8),
                  ("lamp", 19, 100, 76, .6), ("shelf", 60, 25, 19, .6), ("clock", 110, 40, 19, .1),
                  ("sofa", 62, 101, 55, .7), ("cabinet", 126, 102, 30, .6), ("plant", 121, 72, 24, .4),
                  ("books", 134, 72, 7, .3)],
        "people": [("adult", 52, 103, 74, "sit"), ("adult", 72, 103, 78, "sit"), ("child", 91, 103, 44, "sit")],
        "n": 2},
    "play": {
        "size": (112, 100),
        "blob": "M24,28 C42,8 80,8 94,28 C108,48 106,74 90,86 C72,98 36,98 20,84 C4,70 8,46 24,28 Z",
        "props": [([("P", _ill_oval(54, 91, 46, 6.5))], 0, 0, 0, .7), ("ball", 95, 96, 18, 0, {"front": True})],
        "people": [("adult", 36, 93, 74, "walk"), ("child", 66, 93, 52, "wave"), ("child", 18, 93, 40, "walk")],
        "n": 2, "core": (6, 14, 106, 100)},
    "street": {
        "size": (160, 104),
        "blob": "M14,96 C2,96 0,80 10,70 C4,48 22,30 42,34 C52,12 92,8 108,28 C130,18 156,36 150,62 C162,74 160,96 "
                "146,96 Z",
        "props": [("cloud", 122, 34, 9, "white"), ("skyline", 80, 86, 62, .8, {"count": 8}),
                  ("tree", 20, 88, 40, .6, {"shape": "round"}), ("tree", 143, 88, 44, .6),
                  ([("P", "M8,85 L152,85 C161,88 160,96 146,96 L14,96 C2,96 0,88 8,85 Z")], 0, 0, 0, .8)],
        "people": [("adult", 58, 92, 48, "walk"), ("adult", 82, 92, 50, "walk", True), ("adult", 106, 92, 47, "walk"),
                   ("child", 126, 92, 30, "walk", True), ("adult", 36, 92, 46, "stand")],
        "n": 3},
}
_ILL_SCENE_NAMES = {"family": "park", "outdoors": "park", "outside": "park", "community": "park", "city": "street",
                    "town": "street", "crowd": "street", "public": "street", "work": "street", "commute": "street",
                    "household": "home", "house": "home", "indoors": "home", "sofa": "home", "living room": "home",
                    "inside": "home", "ball": "play", "playing": "play", "game": "play", "playground": "play",
                    "children": "play", "school": "play"}


@glyph("vignette", "symbols", "Scene with figures (park, home, play, street)", 62, 44, "accent_2",
       aliases=("illustration", "editorial illustration", "family scene", "park scene", "home scene",
                "family in a park", "family at home", "household scene"))
def _vignette(p):
    # a small flat scene on a soft pale backdrop. pose: "scene" "park" | "home" | "play" | "street"; "people" how
    # many figures; "color" the figures (the props are paler tones of it); "ground" the backdrop; "accent" the one
    # other colour (a ball, a balloon); "backdrop": false leaves the pale shape out; "detail": "rich" the fuller
    # drawing of the park, the home and the play scene (see _b7_build_scenes)
    name = str(p.p.get("scene") or "park").lower().strip()
    sc = _ILL_SCENES.get(name) or _ILL_SCENES[_ILL_SCENE_NAMES.get(name, "park")]
    sc = _b7_scene(p.p, name, sc)      # "detail": "rich": the fuller drawing of the park, the home and the play scene
    backdrop = _on(p.p.get("backdrop", True))
    bx0, by0, bx1, by1 = (0, 0) + sc["size"] if backdrop else sc.get("core", (0, 0) + sc["size"])
    q = _inset(p, bx1 - bx0, by1 - by0)
    q.space(bx1 - bx0, by1 - by0)
    q.x0, q.y0 = q.x0 - q.sx(bx0), q.y0 - q.sy(by0)     # without its backdrop a scene fills the box with the rest
    col = _pose_col(p, "color", p.color)
    ground = _pose_col(p, "ground", None)
    tone = _ill_tones(q, col, ground, _pose_col(p, "accent", None))
    if backdrop:
        _ill_layers(q, tone, [("ground", [("P", sc["blob"])])])
    _ill_props(q, tone, sc["props"])
    n = p.p.get("people")
    n = sc.get("n") if n is None or n is True else _count(n, sc.get("n") or len(sc["people"]), 0, len(sc["people"]))
    colors = _pose_colors(p, "colors", [col] * len(sc["people"])) if p.p.get("colors") else None
    _ill_people(q, tone, sc["people"], n, colors, sc.get("halo"))
    _ill_props(q, tone, sc["props"], front=True)


def _ill_group(p, figures, colors=None):
    """Figures side by side filling the element's box: each (kind, x, height, pose); drawn tallest first."""
    def half(pose, h):
        return (29 if _ILL_POSES.get(str(pose).lower(), str(pose).lower()) in ("wave", "reach") else 22.5) * h / 100
    x0 = min(x - half(pose, h) for _, x, h, pose in figures)
    x1 = max(x + half(pose, h) for _, x, h, pose in figures)
    top = max(h for _, _, h, _ in figures) + 1.5
    q = _inset(p, x1 - x0, top + 1.5, foot=True)
    q.space(x1 - x0, top + 1.5)
    tone = _ill_tones(q, p.color, p.st.bg)
    _ill_people(q, tone, [(k, x - x0, top, h, pose) for k, x, h, pose in figures], colors=colors)


def _ill_row(p, kind, default=1):
    n = _count(p.p.get("count"), default, 1, 6) or default
    pose = p.p.get("pose") or p.p.get("stance") or "stand"
    gap = 30 if kind == "adult" else 31
    _ill_group(p, [(kind, i * gap, 100, pose) for i in range(n)], _pose_colors(p, "colors", [p.color] * n))


@glyph("adult", "organisms", "Adult (silhouette)", 14, 32, "accent_2",
       aliases=("silhouette", "person silhouette", "pictogram person"))
def _adult(p):
    # a flat figure with a round head. pose: "count" 1-6 side by side, "colors" one for each, "pose" "stand" |
    # "wave" | "walk" | "reach" | "sit"
    _ill_row(p, "adult")


@glyph("child", "organisms", "Child (silhouette)", 13, 24, "accent_2",
       aliases=("kids", "children", "infant", "toddler"))
def _child(p):
    _ill_row(p, "child")


@glyph("family", "organisms", "Family (silhouettes)", 34, 30, "accent_2",
       aliases=("parents and children", "parents and child", "people"))
def _family(p):
    # adults in the middle, children at their sides. pose: "count" 2-6 in all (4), "adults" how many of them are
    # adults (2), "colors" one for each figure, adults first
    n = _count(p.p.get("count"), 4, 1, 6) or 4
    na = p.p.get("adults")
    na = max(0, min(n, _count(na, 2, 1, 4))) if na is not None else (1 if n <= 2 else 2)
    xs = [(i - (na - 1) / 2) * 25 for i in range(na)] or [0.0]
    figs = [("adult", x, 100 if i % 2 == 0 else 96, "stand") for i, x in enumerate(xs[:na])]
    left, right = xs[0] - (27 if na else 0), xs[-1] + (27 if na else 0)
    for j in range(n - na):
        h = (60, 54, 46, 40, 36, 32)[j]
        if j % 2 == 0:
            figs.append(("child", left, h, "stand"))
            left -= 19
        else:
            figs.append(("child", right, h, "stand"))
            right += 19
    _ill_group(p, figs, _pose_colors(p, "colors", [p.color] * n))


# ---- single props as elements
def _ill_single(p, layers, uw, base=0.0, accent=None):
    """One prop as an element of its own, uw wide and 100 tall, in tones of the element's colour."""
    q = _inset(p, uw + 2, 102, foot=True)
    q.space(uw + 2, 102)
    tone = _ill_tones(q, p.color, p.st.bg, accent)
    _ill_layers(q, tone, [(t, _ill_at(shapes, uw / 2 + 1, 101, 1.0)) for t, shapes in layers], base=base)


@glyph("tree", "organisms", "Tree", 20, 30, "enzyme", aliases=("trees", "woodland", "forest"))
def _tree_el(p):
    """A tree in flat tones of its colour. pose "shape": "tall" | "round" | "bare" | "pine". Drawn large (tall or
    round): the crown in lit and shaded lobes, branches showing through, bark on the trunk and a shadow on the
    ground. pose "colors": {"crown", "trunk"}."""
    shape = p.p.get("shape") or p.p.get("kind") or "tall"
    kind = {"round": "round", "bush": "round", "lobed": "round"}.get(str(shape).lower(),
                                                                       "tall" if str(shape).lower() not in
                                                                       ("bare", "winter", "pine", "conifer", "fir")
                                                                       else "")
    if not kind:
        _ill_single(p, _ill_tree(shape), 68, base=.1)
        return
    p.space(100, 150)
    crown = p.part("crown", p.color)
    trunk = p.part("trunk", p.nat("#8A6B52") if p.natural else S.tone(crown, -.16, chroma=.5))
    rich = _o_rich(p)
    if rich:
        p.ell(50, 146, 30, 3.5, p.fill_only(S.mix(crown, p.st.bg, .7)))            # the shadow on the ground
    p.path("M45,146 L47,92 L53,92 L55,146 Z", p.solid(trunk))
    if kind == "tall":
        outline = ("M50,4 C74,4 88,40 88,66 C88,92 72,106 50,106 C28,106 12,92 12,66 C12,40 26,4 50,4 Z")
        lobes = ((50, 30, 22), (34, 56, 20), (66, 56, 20), (38, 84, 19), (62, 84, 19), (50, 66, 18))
    else:
        outline = ("M50,14 C66,14 74,24 76,32 C92,34 98,52 92,64 C100,78 90,98 72,98 C64,108 40,108 30,98 "
                   "C12,98 2,80 10,66 C2,52 12,34 26,34 C28,22 38,14 50,14 Z")
        lobes = ((50, 34, 20), (28, 54, 18), (72, 54, 18), (30, 82, 17), (70, 82, 17), (50, 72, 20))
    if not rich:
        p.path(outline, p.solid(crown))
        p.stroke("M50,110 L50,62 M50,80 L62,66 M50,72 L40,60", trunk, w=max(.6, p.sx(3.2)))
        return
    p.path(outline, p.solid(crown))
    for i, (x, y, r) in enumerate(lobes):                                          # the crown in lobes
        p.path(_blob_path(x, y, r, k=i, n=7, amp=.5), p.fill_only(S.tone(crown, (-.025, .02, -.01)[i % 3])))
    _o_lit(p, "M50,8 C66,8 78,26 82,44 C72,26 60,18 44,18 C38,18 32,20 28,24 C34,14 42,8 50,8 Z"
           if kind == "tall" else "M50,18 C62,18 70,26 72,34 C62,28 50,26 40,30 C34,32 30,34 28,36 C32,24 40,18 50,18 Z",
           crown, .06)
    _o_lit(p, "M16,78 C20,96 34,104 50,104 C66,104 80,96 86,80 C80,98 66,108 50,108 C32,108 18,98 16,78 Z",
           crown, -.05)
    for d, w in (("M50,110 L50,64", 3.2), ("M50,84 L64,68", 2), ("M50,76 L38,62", 1.8), ("M50,94 L34,82", 1.6),
                 ("M50,92 L68,84", 1.5)):                                          # branches showing through
        p.stroke(d, trunk, w=max(.5, p.sx(w)))
    for x, y in ((40, 48), (60, 40), (72, 70), (28, 70), (54, 92)):                # leaf clusters over them
        p.path(_blob_path(x, y, 7, k=int(x), n=6, amp=.6), p.fill_only(S.tone(crown, .02)))
    _o_line(p, "M49,112 L48.5,140 M52,118 L52.5,144", trunk, .4)                     # bark


@glyph("skyline", "lab", "City skyline", 44, 26, "neutral", aliases=("city skyline", "town", "urban"))
def _skyline_el(p):
    # pose: "count" 2-8 blocks
    n = _count(p.p.get("count"), 6, 2, 8) or 6
    blocks = sorted(_ILL_BLOCKS[:n])
    _ill_single(p, _ill_skyline(n), blocks[-1][0] + blocks[-1][1] - blocks[0][0], base=.3)


@glyph("ball", "symbols", "Ball", 14, 14, "accent", aliases=("beach ball", "football"))
def _ball_el(p):
    _ill_single(p, _ill_ball(), 100, accent=p.color)


@glyph("clock_face", "symbols", "Clock face", 16, 16, "accent_2",
       aliases=("clock face", "o'clock"))
def _clock_face(p):
    # pose: "time" "10:10"
    _ill_single(p, _ill_clock(p.p.get("time") or "10:10"), 100)


@glyph("bolt", "symbols", "Lightning bolt", 11, 18, "highlight", aliases=("lightning bolt",))
def _bolt(p):
    _ill_single(p, [(0, [("P", "M8,-100 L-24,-42 L-3,-42 L-14,0 L26,-62 L4,-62 L20,-100 Z")])], 54)


# ---- pictograms: a dark sign in a rounded square, as a journal marks a place on a time line
_ILL_SIGNS = {
    "home": ([("P", "M50,19 L85,51 L76,51 L76,81 L58,81 L58,61 L42,61 L42,81 L24,81 L24,51 L15,51 Z"),
              ("P", "M65,23 L74,23 L74,40 L65,32 Z")], []),
    "train": ([("P", "M31,17 L69,17 C76,17 80,21 80,28 L80,64 C80,71 76,75 69,75 L31,75 C24,75 20,71 20,64 L20,28 "
                     "C20,21 24,17 31,17 Z"), ("L", "M31,76 L23,87 M69,76 L77,87", 5)],
              [("P", "M28,28 L72,28 L72,50 L28,50 Z"), ("C", 32, 63, 4.5), ("C", 68, 63, 4.5)]),
    "work": ([("P", "M15,82 L15,50 L33,38 L33,50 L51,38 L51,50 L62,50 L65,18 L76,18 L79,50 L85,50 L85,82 Z")],
             [("P", _ill_box(23, 59, 32, 68) + " " + _ill_box(40, 59, 49, 68) + " " + _ill_box(57, 59, 66, 68))]),
    "bluetooth": ([("L", "M33,35 L65,64 L50,80 L50,20 L65,36 L33,65", 6)], []),
    "clinic": ([("P", "M40,18 L60,18 L60,40 L82,40 L82,60 L60,60 L60,82 L40,82 L40,60 L18,60 L18,40 L40,40 Z")], []),
    "phone": ([("P", "M34,14 L66,14 C70,14 73,17 73,21 L73,79 C73,83 70,86 66,86 L34,86 C30,86 27,83 27,79 L27,21 "
                     "C27,17 30,14 34,14 Z")], [("P", _ill_box(32, 24, 68, 72)), ("C", 50, 79, 3)]),
    "school": ([("P", "M50,16 L88,36 L50,56 L12,36 Z"), ("L", "M28,50 L28,66 C40,78 60,78 72,66 L72,50", 7),
                ("L", "M84,38 L84,62", 4)], []),
    "person": ([("C", 50, 28, 12), ("P", "M32,84 L32,58 C32,48 40,44 50,44 C60,44 68,48 68,58 L68,84 Z")], []),
}
_ILL_SIGN_NAMES = {"house": "home", "household": "home", "train": "train", "rail": "train", "metro": "train",
                   "commute": "train", "transport": "train", "transit": "train", "bus": "train", "factory": "work",
                   "workplace": "work", "office": "work", "industry": "work", "plant": "work", "bt": "bluetooth",
                   "ble": "bluetooth", "proximity": "bluetooth", "hospital": "clinic", "health": "clinic",
                   "cross": "clinic", "test": "clinic", "app": "phone", "mobile": "phone", "smartphone": "phone",
                   "university": "school", "education": "school", "people": "person", "contact": "person"}


def _ill_sign(p, name, framed):
    """A dark sign, in a rounded square when framed. The element's colour tints the square; a sign without one
    is drawn in the element's colour (a layout that draws its own box passes the ink)."""
    name = str(name or "home").lower().strip()
    solid, holes = _ILL_SIGNS.get(name) or _ILL_SIGNS[_ILL_SIGN_NAMES.get(name, "home")]
    line = p.st.fill == "none"
    q = _inset(p, 100, 100)
    back = p.st.bg if line or not framed else S.mix(p.color, p.st.bg, .52)
    own = p.color if not (framed or p.natural or line) else p.st.ink if line else S.mix(p.st.ink, p.st.bg, .1)
    ink = _pose_col(p, "ink", own)
    if framed:
        k = min(q.w, q.h) / 100
        q.out.append(f'<rect x="{f(q.X(5))}" y="{f(q.Y(5))}" width="{f(q.sx(90))}" height="{f(q.sy(90))}" '
                     f'rx="{f(17 * k)}" fill="{back}" stroke="{ink}" stroke-width="{f(max(.35, min(.9, k * 3)))}"/>')
    s_ = 1.0 if framed else 1.16                    # alone, the sign fills the box
    _ill_put(q, _ill_at(solid, 50 - 50 * s_, 50 - 50 * s_, s_), ink)
    if holes:
        _ill_put(q, _ill_at(holes, 50 - 50 * s_, 50 - 50 * s_, s_), back)


@glyph("pictogram", "symbols", "Pictogram (sign in a rounded square)", 14, 14, "neutral",
       aliases=("pictogram sign", "sign in a square", "location sign"))
def _pictogram(p):
    # pose: "sign" "home" | "train" | "work" | "bluetooth" | "clinic" | "phone" | "school" | "person";
    # "frame": false draws the sign alone; "ink" the sign's colour. The element's colour tints the square.
    _ill_sign(p, p.p.get("sign") or p.p.get("icon") or "home", _on(p.p.get("frame", True)))


def _ill_sign_glyph(name, label, aliases):
    # the same signs under names of their own, for a place that takes an element's name and no pose (a room's
    # sign, a badge): drawn alone, since such a place draws its own box; pose "frame": true adds the square
    @glyph("sign_" + name, "symbols", label, 14, 14, "neutral", aliases=aliases)
    def _sign(p):
        _ill_sign(p, name, _on(p.p.get("frame", False)))
    return _sign


_ill_sign_glyph("home", "Home (sign)", ("home sign", "house sign", "home pictogram", "house pictogram"))
_ill_sign_glyph("train", "Train (sign)", ("train sign", "train pictogram", "railway sign"))
_ill_sign_glyph("work", "Factory (sign)", ("work sign", "factory sign", "factory pictogram"))
_ill_sign_glyph("bluetooth", "Bluetooth (sign)", ("bluetooth sign", "bluetooth rune"))


# ---- a hand and forearm from the side
@glyph("hand", "organisms", "Hand and forearm", 34, 15, "organism",
       aliases=("forearm", "human hand", "human arm", "sleeve", "bare arm", "hand and forearm"))
def _hand(p):
    # lying flat, seen from the side, the fingers to the right. pose: "sleeve" a colour, or false for a bare
    # arm; "skin" a colour; "flip": true points it left. The element's colour is the skin's.
    q = _inset(p, 150, 66)
    q.space(150, 66)
    line = p.st.fill == "none"
    skin = _pose_col(p, "skin", p.nat("#EBC3A2"))
    sleeve = _pose_col(p, "sleeve", _c(p, "accent_2"), true=_c(p, "accent_2"))
    bare = "sleeve" in p.p and not _on(p.p.get("sleeve"))
    flip = _truthy(p.p.get("flip"))
    ox = 150 if flip else 0

    def put(shapes, col):
        _ill_put(q, _ill_at(shapes, ox, 0, 1.0, flip), p.st.bg if line else col, *_ill_edge(q, col))
    x0 = 2 if bare else 50
    for d, w in (("M84,41 L106,57", 8.0), ("M100,40 L130,53", 6.6), ("M103,35 L141,47.5", 7.4),
                 ("M104,28 L146,38.5", 7.8), ("M102,21 L143,29.5", 7.6)):          # the thumb, then little to index
        put([("L", d, w)], skin)
    put([("P", f"M{x0},21 C64,19 76,14 88,13 C98,12 106,15 108,23 C110,32 108,40 102,44 C92,47 68,44 {x0},43 Z")],
        skin)
    if not bare:
        put([("P", "M2,10 L50,13 L50,50 L2,55 Z")], sleeve)
        put([("P", "M46,10.5 L55,11.5 L55,51 L46,52.5 Z")], S.darker(sleeve, .22) if not line else sleeve)


# ---- cartoon viruses of several kinds together
def _ill_bumpy(r_out, r_in, n, turn=0.0):
    pts = []
    for i in range(2 * n):
        a = turn + i * math.pi / n
        r = r_out if i % 2 == 0 else r_in
        pts.append((r * math.cos(a), r * math.sin(a)))
    return pts


def _ill_virus(p, kind, x, y, r, col):
    """One cartoon virus about r in radius at (x, y): "spiky" (a sphere with knobbed spikes), "star" (a rounded
    star), "sun" (a sphere with pointed rays), "rod" (a capsule with short hairs), "tentacle" (a small sphere
    with waving arms), "gear" (a sphere with blunt teeth)."""
    line = _stroke_col(p) if p.st.fill == "none" else S.darker(col, .3)
    w = max(.5, p.st.line * 1.1)
    body, knob = p.solid(col), p.solid(S.darker(col, .12) if p.st.fill != "none" else col)

    def ray(a, r0, r1):
        return (f"M{x + r * r0 * math.cos(a):.1f},{y + r * r0 * math.sin(a):.1f} "
                f"L{x + r * r1 * math.cos(a):.1f},{y + r * r1 * math.sin(a):.1f}")
    if kind == "spiky":
        for i in range(11):
            a = i / 11 * 2 * math.pi + .2
            p.stroke(ray(a, .6, .86), line, w=w)
            p.circ(x + r * .9 * math.cos(a), y + r * .9 * math.sin(a), r * .115, knob)
        p.circ(x, y, r * .64, body)
        p.circ(x - r * .14, y - r * .12, r * .2, p.solid(S.lighter(col, .45)))
    elif kind == "star":
        pts = [(x + u, y + v) for u, v in _ill_bumpy(r, r * .6, 7, .3)]
        p.path(_segs_path(pts[0], _smooth(pts, k=.2)), body)
        p.circ(x, y, r * .3, p.solid(S.lighter(col, .4)))
    elif kind == "sun":
        pts = [(x + u, y + v) for u, v in _ill_bumpy(r, r * .66, 12, .1)]
        p.path("M" + " L".join(f"{u:.1f},{v:.1f}" for u, v in pts) + " Z", knob)
        p.circ(x, y, r * .6, body)
    elif kind == "gear":
        for i in range(9):
            a = i / 9 * 2 * math.pi
            p.circ(x + r * .76 * math.cos(a), y + r * .76 * math.sin(a), r * .2, knob)
        p.circ(x, y, r * .74, body)
        p.circ(x + r * .1, y - r * .05, r * .26, p.solid(S.lighter(col, .4)))
    elif kind == "tentacle":
        for i in range(8):
            a = i / 8 * 2 * math.pi + .35
            b = a + .5
            c1 = (x + r * .62 * math.cos(b), y + r * .62 * math.sin(b))
            e = (x + r * .92 * math.cos(a), y + r * .92 * math.sin(a))
            p.stroke(f"M{x + r * .3 * math.cos(a):.1f},{y + r * .3 * math.sin(a):.1f} Q{c1[0]:.1f},{c1[1]:.1f} "
                     f"{e[0]:.1f},{e[1]:.1f}", line, w=w * 1.3)
            p.circ(e[0], e[1], r * .1, knob)
        p.circ(x, y, r * .46, body)
    else:                                            # a rod
        ux, uy = math.cos(-.6), math.sin(-.6)
        for i in range(-3, 4):
            for s_ in (-1, 1):
                bx, by = x + ux * i * r * .22, y + uy * i * r * .22
                p.stroke(f"M{bx:.1f},{by:.1f} L{bx - uy * s_ * r * .58:.1f},{by + ux * s_ * r * .58:.1f}", line, w=w)
        _rod(p, x - ux * r * .95, y - uy * r * .95, x + ux * r * .95, y + uy * r * .95, r * .78, body, r=.5)


_ILL_VIRUSES = (("spiky", 54, 34, 23, "protein"), ("star", 96, 22, 19, "accent_2"), ("sun", 100, 64, 17, "highlight"),
                ("rod", 64, 78, 19, "enzyme"), ("tentacle", 26, 82, 20, "kinase"), ("gear", 17, 44, 16, "accent"))


@glyph("virus_mix", "microbes", "Virus mix (several kinds)", 40, 34, "pathogen",
       aliases=("virus mix", "respiratory virus mix", "diverse virus mix", "virus assortment"))
def _virus_mix(p):
    # pose: "count" 1-6 (5), "colors" one for each, "kinds" a list of "spiky" | "star" | "sun" | "rod" |
    # "tentacle" | "gear" in the order drawn; "faces": true draws them as cartoon characters (_a7_virus_faces)
    if p.p and _a7_virus_faces(p):
        return
    n = _count(p.p.get("count"), 5, 1, 6) or 5
    kinds = p.p.get("kinds")
    kinds = [str(k_).lower() for k_ in kinds] if isinstance(kinds, (list, tuple)) else []
    use = _ILL_VIRUSES[:n]
    cols = _pose_colors(p, "colors", [_c(p, role) for *_x, role in use])
    if not p.natural:
        cols = _pose_colors(p, "colors", [p.color] * n)
    x0, y0 = min(x - r for _, x, _, r, _ in use), min(y - r for _, _, y, r, _ in use)
    x1, y1 = max(x + r for _, x, _, r, _ in use), max(y + r for _, _, y, r, _ in use)
    q = _inset(p, x1 - x0, y1 - y0)
    q.space(x1 - x0, y1 - y0)
    for i, (kind, x, y, r, _) in enumerate(use):
        _ill_virus(q, kinds[i] if i < len(kinds) else kind, x - x0, y - y0, r, cols[i])


# ---- a stop sign, a dropper and its drop, a lipid particle with strands
@glyph("stop_sign", "symbols", "Stop sign", 13, 13, "inhibit",
       aliases=("stop sign", "halt", "road sign"))
def _stop_sign(p):
    # pose: "text" the word on it ("STOP")
    q = _inset(p, 100, 100)
    line = p.st.fill == "none"
    octa = "M31,4 L69,4 L96,31 L96,69 L69,96 L31,96 L4,69 L4,31 Z"
    k = min(q.w, q.h) / 100
    _ill_put(q, [("P", octa)], p.st.bg if line else p.color, *_ill_edge(q, p.color))
    white = p.st.ink if line else "#FFFFFF"
    if not line:
        q.out.append(f'<path d="{q.d("M34,11 L66,11 L89,34 L89,66 L66,89 L34,89 L11,66 L11,34 Z")}" fill="none" '
                     f'stroke="{white}" stroke-width="{f(max(.3, 2.6 * k))}" stroke-linejoin="round"/>')
    word = str(p.p.get("text") if p.p.get("text") is not None else "STOP")[:6]
    if word and _on(p.p.get("text", True)):
        q.text(50, 51, word, size=q.w * .92 / max(4, len(word)), color=white)


@glyph("dropper", "lab", "Dropper with a drop", 20, 28, "equipment",
       aliases=("eye dropper", "pasteur pipette", "intranasal", "nasal drops", "drops", "instillation"))
def _dropper(p):
    # a glass dropper with a rubber bulb, leaning, a drop falling from its tip. pose: "tilt" degrees (35; 0 is
    # upright, a minus sign leans it the other way), "liquid" a colour, "drop" a colour or false, "bulb" a colour
    try:
        tilt = max(-80.0, min(80.0, float(p.p.get("tilt", 35))))
    except (TypeError, ValueError):
        tilt = 35.0
    line = p.st.fill == "none"
    liquid = _pose_col(p, "liquid", _c(p, "accent_2"))
    drop = _pose_col(p, "drop", liquid, true=liquid)
    bulb = _pose_col(p, "bulb", S.mix(p.st.ink, p.color, .18))
    glass = S.mix(p.color, p.st.bg, .62)
    one = _a7_one_color(p) if p.p else None         # pose "color": the whole dropper in one colour (black)
    if one:
        liquid = bulb = glass = one
        drop = _pose_col(p, "drop", one, true=one)
    # drawn upright about (0, 0): the bulb above, the tip at (0, 46); then turned, and the box found from it
    ca, sa = math.cos(math.radians(tilt)), math.sin(math.radians(tilt))
    tip = (-46 * sa, 46 * ca)
    ends = [(u * ca - v * sa, u * sa + v * ca) for u, v in ((-10, -46), (10, -46), (-10, -14), (10, -14), (0, 46))]
    has_drop = "drop" not in p.p or _on(p.p.get("drop"))
    xs = [e[0] for e in ends] + [tip[0] - 7, tip[0] + 7]
    ys = [e[1] for e in ends] + ([tip[1] + 25] if has_drop else [])
    x0, x1, y0, y1 = min(xs) - 2, max(xs) + 2, min(ys) - 2, max(ys) + 2
    q = _inset(p, x1 - x0, y1 - y0)
    q.space(x1 - x0, y1 - y0)

    def put(shapes, col, at=(0.0, 0.0), rot=tilt):
        _ill_put(q, _ill_at(shapes, at[0] - x0, at[1] - y0, 1.0, False, rot), p.st.bg if line else col,
                 *_ill_edge(q, col))
    put([("P", "M-5.5,-12 L5.5,-12 L5.5,22 C5.5,30 2.4,36 1.6,46 L-1.6,46 C-2.4,36 -5.5,30 -5.5,22 Z")], glass)
    if not line:
        _ill_put(q, _ill_at([("P", "M-3.6,8 L3.6,8 L3.6,22 C3.6,29 1.4,35 .9,43 L-.9,43 C-1.4,35 -3.6,29 -3.6,22 Z")],
                            -x0, -y0, 1.0, False, tilt), liquid)
    put([("P", "M-8,-18 L8,-18 L8,-11 L-8,-11 Z")], S.mix(bulb, p.st.bg, .25))
    put([("P", "M0,-46 C6,-46 9.5,-40 9.5,-33 C9.5,-26 7,-22 6,-17 L-6,-17 C-7,-22 -9.5,-26 -9.5,-33 "
               "C-9.5,-40 -6,-46 0,-46 Z")], bulb)
    if one and not line:
        _ill_put(q, _ill_at([("L", "M-2.6,-6 L-2.6,19", 1.5)], -x0, -y0, 1.0, False, tilt), S.mix(one, "#FFFFFF", .8))
    if has_drop:
        put([("P", "M0,-9 C4.6,-2.5 6,0 6,3.4 C6,7 3.3,9.5 0,9.5 C-3.3,9.5 -6,7 -6,3.4 C-6,0 -4.6,-2.5 0,-9 Z")],
            drop, at=(tip[0], tip[1] + 14), rot=0)


@glyph("lipid_particle", "molecules", "Lipoplex (lipid complex)", 30, 22, "neutral",
       aliases=("lipid complex", "lipoplex", "rna lipid complex", "lipid particles"))
def _lipid_particle(p):
    # a few small vesicles clustered, loose strands of nucleic acid among them. pose: "count" 1-6 vesicles (4),
    # "strands" 0-4 (3), "colors" [the vesicles' ring, a strand, another strand]
    q = _inset(p, 112, 78)
    q.space(112, 78)
    line = p.st.fill == "none"
    n = _count(p.p.get("count"), 4, 1, 6) or 4
    ns = p.p.get("strands")
    ns = 3 if ns is None else _count(ns, 3, 0, 4)
    ring, s1, s2 = _pose_colors(p, "colors", [p.st.ink if line or p.natural else S.darker(p.color, .5),
                                               p.st.muted, p.st.ink if line else S.mix(_c(p, "dna"), p.st.ink, .15)])
    strands = ("M4,20 C10,12 16,26 22,18 C28,10 32,22 38,16", "M72,40 C80,32 86,46 92,38 C98,30 102,42 108,36",
               "M58,10 C64,4 70,14 76,8 C82,2 86,12 92,7", "M10,60 C18,52 24,66 32,58 C36,54 40,60 44,58")
    k = min(q.w / q.uw, q.h / q.uh)
    for i in range(ns):
        q.stroke(strands[i], (s1, s2)[i % 2], w=max(.5, 1.5 * k))
    places = ((40, 26), (66, 22), (52, 50), (80, 50), (24, 46), (94, 26))[:n]
    off = (112 - (min(x for x, _ in places) + max(x for x, _ in places))) / 2 if n < 4 else 0
    for x, y in places:
        x += off
        q.out.append(f'<circle cx="{f(q.X(x))}" cy="{f(q.Y(y))}" r="{f(12 * k)}" fill="{p.st.bg}" stroke="{ring}" '
                     f'stroke-width="{f(max(.6, 4.4 * k))}"/>')
        if 12 * k > 3.5:                              # the beads of the lipid layer, where they can be seen
            q.out.append(f'<circle cx="{f(q.X(x))}" cy="{f(q.Y(y))}" r="{f(12 * k)}" fill="none" stroke="{p.st.bg}" '
                         f'stroke-width="{f(1.5 * k)}" stroke-dasharray="0 {f(3.1 * k)}" stroke-linecap="round"/>')


_ILLUS_PARTS = {
    "vignette": {"figures": (.45, .6), "people": (.45, .6), "backdrop": (.5, .12), "ground": (.5, .93)},
    "family": {"adult": (.5, .2), "parent": (.5, .2), "child": (.12, .6)},
    "hand": {"sleeve": (.17, .5), "cuff": (.34, .5), "wrist": (.44, .48), "palm": (.6, .42), "fingers": (.84, .58),
             "fingertips": (.96, .58), "thumb": (.67, .82), "skin": (.6, .42), "arm": (.42, .48)},
    "dropper": {"bulb": (.8, .12), "tip": (.22, .68), "drop": (.22, .88), "liquid": (.38, .5)},
    "stop_sign": {"sign": (.5, .5)},
    "pictogram": {"sign": (.5, .5), "frame": (.08, .5)},
    "lipid_particle": {"vesicle": (.36, .33), "lipid": (.36, .33), "strand": (.12, .2), "rna": (.12, .2),
                       "genome": (.12, .2)},
    "virus_mix": {"spiky": (.5, .28), "star": (.86, .18), "sun": (.9, .6), "rod": (.56, .76), "tentacle": (.2, .8)},
}
PARTS.update(_ILLUS_PARTS)
_INDEX = None

from . import fauna  # noqa: E402,F401  (redraws the mouse in its views)
from . import cellart  # noqa: E402,F401  (cells with processes, as one silhouette)
from . import molart  # noqa: E402,F401  (proteins redrawn flat)
from . import organart  # noqa: E402,F401  (organs and organelles redrawn flat)
from . import gapart  # noqa: E402,F401  (elements the pool lacked: nuclear envelope, synapse, junctions...)
from . import toonart  # noqa: E402,F401  (structures and a 3D mouse, toon-rendered)
from . import toonzoo  # noqa: E402,F401  (a zebrafish larva, a fly, a worm, an organoid and a cell cut open, in 3D)
from . import tiers  # noqa: E402,F401  (which elements are offered first)
