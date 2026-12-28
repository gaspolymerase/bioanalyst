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
        return S.mix(color, self.color, keep) if keep else color

    def solid(self, color=None, kind="radial"):
        """Like paint, but opaque in outline-only styles too: for a part that hides what is behind it."""
        return self.doc.paint(color or self.color, kind, fill_alpha=1)

    def fill_only(self, color=None, kind="radial"):
        """The style's fill for this colour with no outline (the outline is then drawn as open strokes)."""
        return re.sub(r' stroke[-\w]*="[^"]*"', "", self.doc.paint(color or self.color, kind, fill_alpha=1))

    def shade(self, path, color, alpha=0.5):
        """A soft patch of shading or light with no outline; skipped where shapes are outlines only."""
        if self.st.fill != "none":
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
        return self.doc.line_paint(color or (S.darker(self.color, .38) if self.st.fill != "none" else self.st.ink),
                                   w, dash)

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
    """A role's colour in this style (for glyph parts that have their own role, such as a cell's nucleus)."""
    return pen.st.color(role)


# ================================================================== molecules
@glyph("protein", "molecules", "Protein", 24, 20, "protein", aliases=("polypeptide", "factor", "molecule"))
def _protein(p):
    p.path("M18,52 C12,26 38,8 60,13 C86,19 94,44 86,66 C78,88 44,94 27,81 C17,73 21,62 18,52 Z")
    p.shine(42, 30, 14, 8)


@glyph("protein_complex", "molecules", "Protein complex", 34, 24, "protein", aliases=("complex", "heterodimer"))
def _complex(p):
    p.path("M6,58 C4,34 22,20 38,24 C54,28 58,48 52,66 C46,84 22,88 12,78 C7,72 7,64 6,58 Z",
           p.paint(p.tone(.25)))
    p.path("M40,46 C38,20 60,8 76,14 C94,20 98,44 90,62 C82,82 58,86 46,74 C41,68 41,56 40,46 Z")
    p.path("M30,74 C30,62 42,56 52,60 C62,64 64,76 58,86 C52,95 36,95 32,88 C30,84 30,79 30,74 Z",
           p.paint(p.tone(-.15)))
    p.shine(64, 28, 10, 6)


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
    p.circ(50, 50, 44)
    p.shine(38, 34, 16, 12)


@glyph("cytokine", "molecules", "Cytokine", 14, 14, "ligand", aliases=("chemokine", "interleukin", "interferon"))
def _cytokine(p):
    for cx, cy in ((34, 32), (66, 32), (34, 68), (66, 68)):
        p.ell(cx, cy, 24, 24)
    p.shine(30, 26, 10, 8)


@glyph("peptide", "molecules", "Peptide", 30, 10, "ligand", aliases=("amino acid chain", "polypeptide chain"))
def _peptide(p):
    xs = [10, 26, 42, 58, 74, 90]
    ys = [50, 40, 58, 42, 56, 48]
    p.stroke("M" + " L".join(f"{x},{y}" for x, y in zip(xs, ys)), w=max(p.st.line, .6))
    for x, y in zip(xs, ys):
        p.circ(x, y, 26)


@glyph("small_molecule", "molecules", "Small molecule", 18, 14, "small_molecule",
       aliases=("compound", "metabolite", "inhibitor", "chemical"))
def _smallmol(p):
    p.path("M20,50 L35,24 L65,24 L80,50 L65,76 L35,76 Z")
    p.stroke("M80,50 L96,50")
    p.stroke("M30,50 L40,33 L60,33", w=max(p.st.stroke, .4))


@glyph("drug", "molecules", "Drug", 22, 10, "drug", aliases=("pill", "capsule", "treatment", "medication"))
def _drug(p):
    p.path("M50,8 L26,8 C4,8 4,92 26,92 L50,92 Z")
    p.path("M50,8 L74,8 C96,8 96,92 74,92 L50,92 Z", p.paint(p.tone(.55)))
    p.shine(30, 28, 14, 8)


@glyph("lipid", "molecules", "Lipid", 8, 18, "lipid", aliases=("phospholipid", "fatty acid"))
def _lipid(p):
    p.circ(50, 18, 40)
    p.stroke("M38,32 C34,50 42,66 36,94")
    p.stroke("M62,32 C66,50 58,66 64,94")


@glyph("ion", "molecules", "Ion", 9, 9, "neutral", aliases=("calcium", "ca2+", "na+", "k+", "cation"))
def _ion(p):
    p.circ(50, 50, 46)
    p.text(50, 50, p.p.get("text", "+"), size=p.h * .6)


@glyph("ribosome", "molecules", "Ribosome", 24, 22, "organelle", aliases=("translation",))
def _ribosome(p):
    p.ell(50, 64, 44, 30)
    p.ell(50, 26, 32, 22, p.paint(p.tone(.25)))


@glyph("cas9", "molecules", "Cas9 with guide RNA", 26, 22, "enzyme", aliases=("crispr", "cas", "cas9 rnp", "cas12"))
def _cas9(p):
    # two lobes (recognition above, nuclease below) round a channel where the guide RNA meets the DNA
    p.path("M10,58 C6,36 20,16 42,14 C56,13 62,22 60,34 C58,42 48,44 40,46 C30,48 26,52 26,60 Z", p.paint(p.tone(.22)))
    p.path("M26,60 C26,50 34,46 46,46 C62,46 70,36 70,24 C70,14 82,12 88,22 C98,38 96,64 82,80 C66,96 32,96 18,82 "
           "C12,76 10,68 10,58 Z")
    p.stroke("M2,62 C20,62 30,54 44,54 C58,54 66,62 98,62", _c(p, "dna") if p.st.fill != "none" else p.st.ink,
             w=max(.6, p.st.line * 1.2))
    p.stroke("M44,54 C40,40 52,30 62,34 C70,37 74,30 72,20", _c(p, "rna") if p.st.fill != "none" else p.st.ink,
             w=max(.6, p.st.line * 1.4))
    p.shine(34, 26, 10, 6)


# ================================================================== membrane proteins
# One geometry for everything that spans the membrane (the corpus's modular receptors, Cell Rep PMC12302909;
# channels as half-pills, Neuron PMC11602199): the bilayer the cell layout draws covers y = 35-65 of the glyph, so the
# transmembrane part spans that band, what is outside sits above 33 and what is inside below 67.
TM = (33, 67)


def _tm_helix(p, x, w=9):
    p.rect(x - w / 2, TM[0] - 2, w, TM[1] - TM[0] + 4, 30, p.paint(p.tone(-.05), "linear"))


def _ig(p, cx, cy, rx=17, ry=7.5, t=0.0):
    """An Ig-like domain: a bead with a fold line (the corpus draws them as rounded beads or crescents)."""
    p.ell(cx, cy, rx, ry, p.paint(p.tone(t)))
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
    _ig(p, 50, 7, 30, 6.5, .2)
    _ig(p, 50, 20.5, 30, 6.5, .1)
    p.rect(44, 26, 12, 9, 20, p.paint(p.tone(.05), "linear"))
    _tm_helix(p, 50, 12)
    _kinase_lobes(p, 50, 66, w=80)
    p.shine(40, 5, 10, 2.5)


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
    # fibronectin type III modules (rounded rectangles), one helix, and a JAK bound under the membrane
    p.rect(26, 2, 40, 12, 30, p.paint(p.tone(.18), "linear"))
    p.rect(30, 16, 36, 12, 30, p.paint(p.tone(.08), "linear"))
    p.rect(44, 28, 9, 6, 20, p.paint(p.tone(.05), "linear"))
    _tm_helix(p, 48.5, 9)
    p.rect(44, 67, 9, 8, 20, p.paint(p.tone(-.05), "linear"))
    jak = _c(p, "kinase") if p.st.fill != "none" else p.color
    p.path("M48,74 C30,72 18,80 20,88 C22,97 44,99 54,94 C64,90 66,78 58,75 C55,74 52,74 48,74 Z", p.paint(jak))


@glyph("gpcr", "membrane", "GPCR (7TM)", 34, 36, "receptor", membrane=True,
       aliases=("g protein coupled receptor", "7tm", "seven transmembrane", "frizzled"))
def _gpcr(p):
    xs = [9 + i * 13.66 for i in range(7)]
    loop_col = S.darker(p.color, .25) if p.st.fill != "none" else p.st.ink
    lw = max(.7, p.st.line * 1.25)
    for i in range(6):                       # loops: out above (between 1-2, 3-4, 5-6), in below
        x, x2 = xs[i], xs[i + 1]
        if i % 2 == 0:
            y = 66
            p.stroke(f"M{x},{y} C{x},{y + 16} {x2},{y + 16} {x2},{y}", loop_col, w=lw)
        else:
            y = 34
            p.stroke(f"M{x},{y} C{x},{y - 16} {x2},{y - 16} {x2},{y}", loop_col, w=lw)
    p.stroke(f"M{xs[0]},30 C{xs[0]},18 {xs[0] + 6},10 {xs[0] + 2},2", loop_col, w=lw)       # N terminus outside
    p.stroke(f"M{xs[6]},70 C{xs[6]},84 {xs[6] - 8},90 {xs[6] - 16},96", loop_col, w=lw)    # C terminus inside
    for i, x in enumerate(xs):
        p.rect(x - 5.2, 27, 10.4, 46, 50, p.paint(p.tone(.12 if i % 2 else 0), "linear"))


@glyph("g_protein", "membrane", "G protein (heterotrimer)", 26, 18, "kinase",
       aliases=("heterotrimeric g protein", "gαβγ", "gnaq", "gαs", "gαi", "galpha"))
def _gprotein(p):
    p.path("M6,52 C4,24 28,10 46,16 C60,20 60,40 52,52 C46,62 50,80 38,88 C22,96 8,80 6,52 Z")
    p.ell(70, 46, 20, 26, p.paint(_c(p, "accent_2") if p.st.fill != "none" else p.color))
    p.ell(88, 20, 10, 12, p.paint(S.lighter(_c(p, "accent_2"), .2) if p.st.fill != "none" else p.color))
    for x, y, t, c in ((28, 50, "α", p.color), (70, 48, "β", _c(p, "accent_2")), (88, 21, "γ", _c(p, "accent_2"))):
        p.text(x, y, t, size=min(p.w, p.h) * (.3 if t != "γ" else .2), weight="normal",
               color=S.text_on(c, p.st) if p.st.fill != "none" else p.st.ink)


@glyph("channel", "membrane", "Ion channel", 22, 34, "receptor", membrane=True,
       aliases=("ion channel", "pore", "transient receptor potential", "trp", "nav", "kv", "piezo"))
def _channel(p):
    # the back subunit, then two front half-pills whose inner edges narrow to the selectivity filter
    p.rect(30, 14, 40, 72, 20, p.paint(p.tone(.3), "linear"))
    p.path("M6,22 C6,10 40,8 44,18 L44,40 C40,46 40,54 44,60 L44,82 C40,92 6,90 6,78 Z")
    p.path("M94,22 C94,10 60,8 56,18 L56,40 C60,46 60,54 56,60 L56,82 C60,92 94,90 94,78 Z", p.paint(p.tone(-.1)))
    p.shine(20, 22, 7, 6)


@glyph("transporter", "membrane", "Transporter", 22, 34, "receptor", membrane=True,
       aliases=("pump", "carrier", "abc transporter", "solute carrier", "slc", "symporter", "antiporter"))
def _transporter(p):
    # two halves round a cavity open to the outside (the rocker-switch picture), its substrate inside
    p.path("M14,12 L40,12 L49,86 L14,86 C8,86 6,82 6,76 L6,22 C6,16 8,12 14,12 Z")
    p.path("M86,12 L60,12 L51,86 L86,86 C92,86 94,82 94,76 L94,22 C94,16 92,12 86,12 Z", p.paint(p.tone(-.1)))
    p.circ(50, 30, 7, p.paint(_c(p, "small_molecule") if p.st.fill != "none" else p.st.bg))
    p.shine(18, 22, 6, 6)


@glyph("membrane", "membrane", "Lipid bilayer", 60, 16, "membrane", aliases=("bilayer", "plasma membrane"))
def _membrane(p):
    n = max(4, int(p.w / 5))
    step = 100 / n
    r = min(p.w / n * .42, p.h * .16)                       # head radius in pt
    k = min(p.w, p.h) / 100
    for i in range(n):
        x = step * (i + .5)
        dx = 1.2 * 100 / p.w
        p.stroke(f"M{x - dx},26 L{x - dx},46 M{x + dx},26 L{x + dx},46 M{x - dx},54 L{x - dx},74 "
                 f"M{x + dx},54 L{x + dx},74", S.darker(p.color, .3), w=.35)
        p.circ(x, 16, r / k)
        p.circ(x, 84, r / k)


# ================================================================== nucleic acids
@glyph("dna", "nucleic", "DNA", 44, 16, "dna", aliases=("double helix", "genome", "chromatin dna", "dsdna"))
def _dna(p):
    # two strands, two turns: the back strand paler, base pairs between them, the front strand drawn over its crossings
    turns, amp = 2.0, 34
    ink = p.st.fill == "none"
    ca = p.st.ink if ink else p.color
    cb = p.st.ink if ink else S.darker(p.color, .3)
    wv = max(.8, p.st.line * 2.1)

    def y(i, s_):
        return 50 + s_ * amp * math.sin(i / 100 * 2 * math.pi * turns)
    for i in range(5, 100, 6):
        if abs(math.sin(i / 100 * 2 * math.pi * turns)) < .25:
            continue
        p.stroke(f"M{i},{y(i, 1)} L{i},{50}", S.lighter(ca, .35) if not ink else p.st.muted, w=max(.5, p.st.line * .9))
        p.stroke(f"M{i},{50} L{i},{y(i, -1)}", S.lighter(cb, .35) if not ink else p.st.muted, w=max(.5, p.st.line * .9))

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
        p.stroke(seg(i0, i1, front), ca if front == 1 else cb, w=wv)


@glyph("gene", "nucleic", "Gene on DNA", 44, 18, "dna",
       aliases=("gene locus", "target gene", "promoter and gene", "transcription unit", "genomic locus"))
def _gene_dna(p):
    # how the corpus puts a gene in a model (Cell Rep PMC12003058): the DNA as a line, the gene as a box, and a bent
    # arrow at its start
    ink = p.st.ink
    p.stroke("M0,64 L100,64", ink, w=max(.6, p.st.line * 1.1))
    col = p.color
    p.rect(34, 44, 52, 40, 10, p.paint(col, "linear"))
    p.stroke("M24,64 L24,18 L44,18", ink, w=max(.6, p.st.line * 1.2))
    p.path("M42,9 L52,18 L42,27 Z", f'fill="{ink}"')


@glyph("rna", "nucleic", "RNA", 40, 10, "rna", aliases=("ssrna", "transcript", "lncrna", "mirna", "sirna"))
def _rna(p):
    pts = [f"{i},{50 + 34 * math.sin(i / 100 * 2 * math.pi * 2.2)}" for i in range(0, 101, 3)]
    p.stroke("M" + " L".join(pts), p.color if p.st.fill != "none" else p.st.ink, w=p.st.line * 1.8)


@glyph("mrna", "nucleic", "mRNA", 44, 12, "rna", aliases=("messenger rna",))
def _mrna(p):
    pts = [f"{i},{50 + 26 * math.sin(i / 100 * 2 * math.pi * 1.8)}" for i in range(12, 76, 3)]
    p.stroke("M" + " L".join(pts), p.color if p.st.fill != "none" else p.st.ink, w=p.st.line * 1.8)
    p.circ(8, 50, 34)
    p.out.append(f'<text x="{f(p.X(80))}" y="{f(p.Y(50) + p.h * .2)}" font-family="{esc(p.st.font)}" '
                 f'font-size="{f(p.h * .55)}" fill="{p.st.muted}">AAAA</text>')


@glyph("plasmid", "nucleic", "Plasmid", 26, 26, "dna", aliases=("vector", "circular dna", "construct"))
def _plasmid(p):
    k = min(p.w, p.h) / 100
    cx, cy, r = p.X(50), p.Y(50), 38 * k
    p.out.append(f'<circle cx="{f(cx)}" cy="{f(cy)}" r="{f(r)}" fill="none" '
                 f'stroke="{p.color if p.st.fill != "none" else p.st.ink}" stroke-width="{f(p.st.line * 2)}"/>')
    a0, a1 = -1.9, -0.2
    x0, y0 = cx + r * math.cos(a0), cy + r * math.sin(a0)
    x1, y1 = cx + r * math.cos(a1), cy + r * math.sin(a1)
    col = p.st.color("accent")
    p.out.append(f'<path d="M{f(x0)},{f(y0)} A{f(r)},{f(r)} 0 0 1 {f(x1)},{f(y1)}" fill="none" stroke="{col}" '
                 f'stroke-width="{f(p.st.line * 4)}" stroke-linecap="butt"/>')
    p.out.append(f'<path d="M{f(x1 - 4 * k * 10 * .1)},{f(y1 - 3)} L{f(x1 + 2)},{f(y1 + 4)} L{f(x1 - 5)},{f(y1 + 3)} Z" '
                 f'fill="{col}"/>')


@glyph("chromosome", "nucleic", "Chromosome", 18, 28, "dna", aliases=("chromatid",))
def _chromosome(p):
    p.path("M10,6 C22,2 34,20 46,46 C34,74 22,96 10,94 C4,92 6,84 12,74 C22,60 26,52 26,46 C24,38 16,28 8,16 "
           "C4,10 6,7 10,6 Z")
    p.path("M90,6 C78,2 66,20 54,46 C66,74 78,96 90,94 C96,92 94,84 88,74 C78,60 74,52 74,46 C76,38 84,28 92,16 "
           "C96,10 94,7 90,6 Z", p.paint(p.tone(-.1)))
    p.circ(50, 46, 9, p.paint(p.tone(-.3)))


@glyph("nucleosome", "nucleic", "Nucleosome", 22, 20, "protein", aliases=("histone", "chromatin", "histone octamer"))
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
def _cell_body(p, body, nucleus=None, nuc_role="nucleus", nucleolus=True):
    p.path(body)
    if nucleus:
        cx, cy, rx, ry = nucleus
        p.ell(cx, cy, rx, ry, p.paint(_c(p, nuc_role)))
        if nucleolus:
            p.ell(cx + rx * .2, cy - ry * .15, rx * .22, ry * .22, p.paint(S.darker(_c(p, nuc_role), .2)))


@glyph("cell", "cells", "Cell", 44, 38, "cell", aliases=("generic cell", "mammalian cell", "host cell"))
def _cell(p):
    _cell_body(p, "M50,4 C80,4 97,24 96,50 C95,78 76,96 48,96 C20,96 3,76 4,48 C5,22 22,4 50,4 Z", (56, 54, 22, 22))
    p.shine(30, 22, 16, 8)


@glyph("cell_blob", "cells", "Cell (irregular)", 46, 36, "cell", aliases=("amorphous cell",))
def _cell_blob(p):
    _cell_body(p, "M14,40 C6,20 28,4 52,8 C74,10 96,18 94,44 C92,64 98,82 76,92 C56,100 30,96 16,82 "
                  "C6,72 20,56 14,40 Z", (52, 50, 20, 20))


@glyph("cancer_cell", "cells", "Cancer cell", 44, 40, "cell_2", aliases=("tumor cell", "tumour cell", "malignant cell"))
def _cancer(p):
    _cell_body(p, "M50,4 C62,10 70,2 80,12 C90,22 84,32 94,42 C100,54 90,62 94,74 C96,88 80,92 70,94 "
                  "C58,98 50,90 38,96 C24,100 12,90 10,78 C8,66 2,58 6,46 C10,34 4,24 14,14 C24,4 38,10 50,4 Z",
               None)
    p.path("M38,34 C48,28 64,32 68,42 C72,54 66,68 54,70 C42,72 30,64 30,52 C30,44 32,38 38,34 Z",
           p.paint(_c(p, "nucleus")))
    p.ell(56, 46, 6, 5, p.paint(S.darker(_c(p, "nucleus"), .25)))


@glyph("stem_cell", "cells", "Stem cell", 40, 40, "cell_3", aliases=("progenitor", "ipsc", "es cell"))
def _stem(p):
    p.circ(50, 50, 48, f'fill="none" stroke="{p.color}" stroke-width="{f(p.st.line)}" stroke-dasharray="2 2"')
    _cell_body(p, "M50,12 C72,12 88,28 88,50 C88,72 72,88 50,88 C28,88 12,72 12,50 C12,28 28,12 50,12 Z",
               (50, 50, 22, 22))


@glyph("neuron", "cells", "Neuron", 56, 34, "cell_3", aliases=("nerve cell", "neural cell", "neurone"))
def _neuron(p):
    c = p.color if p.st.fill != "none" else p.st.ink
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
    _cell_body(p, "M8,10 C8,2 92,2 92,10 L92,96 L8,96 Z", (50, 72, 24, 13))


@glyph("epithelium", "organs", "Epithelium", 64, 30, "cell", aliases=("epithelial layer", "monolayer", "barrier"))
def _epithelium(p):
    for i in range(5):
        x = i * 20
        _cell_body(p, f"M{x + 1},12 C{x + 1},3 {x + 19},3 {x + 19},12 L{x + 19},96 L{x + 1},96 Z",
                   (x + 10, 72, 6, 11), nucleolus=False)


@glyph("fibroblast", "cells", "Fibroblast", 48, 20, "cell_2", aliases=("stromal cell", "mesenchymal cell", "caf"))
def _fibro(p):
    _cell_body(p, "M2,52 C20,40 34,22 52,24 C70,26 80,40 98,44 C82,54 72,74 52,76 C32,78 20,60 2,52 Z",
               (52, 50, 12, 14))


@glyph("rbc", "cells", "Red blood cell", 24, 18, "accent", aliases=("erythrocyte", "red cell"))
def _rbc(p):
    p.ell(50, 50, 48, 46)
    p.ell(50, 50, 26, 22, p.paint(p.tone(-.15)))


@glyph("platelet", "cells", "Platelet", 16, 10, "highlight", aliases=("thrombocyte",))
def _platelet(p):
    p.path("M10,50 C10,20 40,12 60,16 C86,20 96,40 90,62 C84,82 50,90 30,82 C16,76 10,64 10,50 Z")


@glyph("organoid", "cells", "Organoid", 40, 40, "cell", aliases=("spheroid", "embryoid body", "3d culture"))
def _organoid(p):
    k = []
    for i in range(14):
        a = i / 14 * 2 * math.pi
        k.append((50 + 36 * math.cos(a), 50 + 36 * math.sin(a)))
    for x, y in k:
        p.circ(x, y, 13)
        p.circ(50 + (x - 50) * 1.02, 50 + (y - 50) * 1.02, 5, p.paint(_c(p, "nucleus")))
    # the lumen: a pale wash of the cells' colour, not a hole in the page
    p.circ(50, 50, 20, f'fill="{S.mix(p.color, "#FFFFFF", .4)}" fill-opacity=".55" '
                       f'stroke="{S.darker(p.color, .3)}" stroke-width="{f(p.st.stroke)}"')


# ================================================================== immune cells
def _lymph(p, mark):
    _cell_body(p, "M50,8 C74,8 92,26 92,50 C92,74 74,92 50,92 C26,92 8,74 8,50 C8,26 26,8 50,8 Z",
               (52, 52, 30, 30), nucleolus=False)
    for a in (-2.2, -1.2, -0.2):
        x, y = 50 + 44 * math.cos(a), 50 + 44 * math.sin(a)
        dx, dy = math.cos(a), math.sin(a)
        if mark == "y":
            p.stroke(f"M{x},{y} L{x + dx * 7},{y + dy * 7} M{x + dx * 7},{y + dy * 7} L{x + dx * 11 - dy * 4},"
                     f"{y + dy * 11 + dx * 4} M{x + dx * 7},{y + dy * 7} L{x + dx * 11 + dy * 4},{y + dy * 11 - dx * 4}",
                     _c(p, "receptor"), w=p.st.line * 1.2)
        else:
            p.circ(x + dx * 5, y + dy * 5, 5, p.paint(_c(p, "receptor")))
    p.shine(34, 24, 12, 6)


@glyph("t_cell", "immune", "T cell", 34, 34, "cell", aliases=("t lymphocyte", "cd4", "cd8", "treg", "car t"))
def _tcell(p):
    _lymph(p, "y")


@glyph("b_cell", "immune", "B cell", 34, 34, "cell_3", aliases=("b lymphocyte", "plasma cell"))
def _bcell(p):
    _lymph(p, "dot")


@glyph("nk_cell", "immune", "NK cell", 34, 34, "cell_2", aliases=("natural killer",))
def _nk(p):
    _cell_body(p, "M50,8 C74,8 92,26 92,50 C92,74 74,92 50,92 C26,92 8,74 8,50 C8,26 26,8 50,8 Z",
               (46, 52, 24, 24), nucleolus=False)
    for x, y in ((74, 34), (78, 58), (66, 74)):
        p.circ(x, y, 6, p.paint(_c(p, "accent")))


@glyph("macrophage", "immune", "Macrophage", 50, 40, "cell_2", aliases=("monocyte", "microglia", "kupffer cell"))
def _macro(p):
    p.path("M20,30 C10,18 22,6 34,14 C42,4 60,2 66,14 C78,6 96,14 90,30 C100,40 96,56 86,60 C96,74 84,92 70,84 "
           "C62,98 40,98 34,86 C20,94 4,82 12,68 C0,60 2,40 20,30 Z")
    p.path("M36,48 C36,36 52,32 60,40 C66,46 62,52 58,54 C64,58 64,68 54,70 C42,72 36,60 36,48 Z",
           p.paint(_c(p, "nucleus")))


@glyph("dendritic_cell", "immune", "Dendritic cell", 50, 44, "cell_3", aliases=("dc", "antigen presenting cell", "apc"))
def _dc(p):
    p.path("M40,36 L18,4 L46,30 L60,2 L58,32 L94,14 L66,42 L98,58 L64,58 L80,96 L52,64 L30,98 L36,62 L2,72 "
           "L30,50 L2,30 Z")
    p.ell(48, 48, 12, 11, p.paint(_c(p, "nucleus")))


@glyph("neutrophil", "immune", "Neutrophil", 34, 34, "cell", aliases=("granulocyte", "pmn"))
def _neut(p):
    p.circ(50, 50, 44)
    for x, y in ((34, 46), (52, 38), (64, 56), (46, 62)):
        p.circ(x, y, 13, p.paint(_c(p, "nucleus")))
    for x, y in ((24, 30), (76, 32), (28, 72), (74, 76), (60, 22)):
        p.circ(x, y, 3, p.paint(p.tone(-.35)))


# ================================================================== organelles
@glyph("nucleus", "organelles", "Nucleus", 36, 30, "nucleus", aliases=("nuclear envelope",))
def _nucleus(p):
    p.ell(50, 50, 47, 46)
    p.ell(50, 50, 41, 40, f'fill="none" stroke="{S.darker(p.color, .3)}" stroke-width="{f(max(.3, p.st.stroke * .6))}"')
    p.ell(60, 42, 13, 12, p.paint(p.tone(-.22)))


@glyph("mitochondrion", "organelles", "Mitochondrion", 36, 18, "mitochondrion", aliases=("mitochondria", "mito"))
def _mito(p):
    p.rect(2, 6, 96, 88, 45)
    p.stroke("M12,50 C16,20 22,20 24,50 C26,80 32,80 36,50 C38,20 44,20 48,50 C50,80 56,80 60,50 C62,20 68,20 72,50 "
             "C74,80 80,80 84,50 C86,30 88,30 90,40", S.darker(p.color, .35), w=max(.4, p.st.stroke))


@glyph("er", "organelles", "Endoplasmic reticulum", 40, 24, "organelle", aliases=("endoplasmic reticulum", "rough er"))
def _er(p):
    for i, y in enumerate((14, 40, 66)):
        p.path(f"M4,{y} C20,{y - 8} 34,{y + 8} 50,{y} C66,{y - 8} 80,{y + 8} 96,{y} L96,{y + 14} "
               f"C80,{y + 22} 66,{y + 6} 50,{y + 14} C34,{y + 22} 20,{y + 6} 4,{y + 14} Z",
               p.paint(p.tone(.08 * i)))


@glyph("golgi", "organelles", "Golgi apparatus", 36, 26, "organelle", aliases=("golgi",))
def _golgi(p):
    for i in range(4):
        y = 18 + i * 18
        p.path(f"M{8 + i * 3},{y} C30,{y - 14} 70,{y - 14} {92 - i * 3},{y} L{90 - i * 3},{y + 9} "
               f"C70,{y - 4} 30,{y - 4} {10 + i * 3},{y + 9} Z", p.paint(p.tone(.06 * i)))
    for x, y in ((4, 90), (96, 88), (14, 98)):
        p.circ(x, y, 5)


@glyph("vesicle", "organelles", "Vesicle", 14, 14, "organelle", aliases=("secretory vesicle", "liposome"))
def _vesicle(p):
    p.circ(50, 50, 46)
    p.circ(50, 50, 34, f'fill="none" stroke="{S.darker(p.color, .3)}" stroke-width="{f(max(.3, p.st.stroke * .6))}"')


@glyph("exosome", "organelles", "Extracellular vesicle", 14, 14, "organelle", aliases=("ev", "exosomes"))
def _exo(p):
    p.circ(50, 50, 44)
    for a in range(0, 360, 45):
        r = math.radians(a)
        p.circ(50 + 44 * math.cos(r), 50 + 44 * math.sin(r), 7, p.paint(_c(p, "receptor")))


@glyph("endosome", "organelles", "Endosome", 22, 22, "organelle", aliases=("multivesicular body", "mvb"))
def _endosome(p):
    p.circ(50, 50, 46)
    for x, y in ((36, 40), (60, 36), (52, 62), (34, 64)):
        p.circ(x, y, 10, p.paint(p.tone(.3)))


@glyph("lysosome", "organelles", "Lysosome", 18, 18, "accent", aliases=("lysosomes",))
def _lyso(p):
    p.circ(50, 50, 46)
    for x, y in ((38, 40), (60, 36), (54, 62), (34, 62), (66, 54)):
        p.circ(x, y, 4, p.paint(p.tone(-.3)))


@glyph("autophagosome", "organelles", "Autophagosome", 24, 22, "organelle", aliases=("autophagy",))
def _autophagosome(p):
    p.ell(50, 50, 48, 46)
    p.ell(50, 50, 40, 38, p.paint(S.lighter(p.color, .4)))
    p.ell(44, 46, 16, 10, p.paint(_c(p, "mitochondrion")))


# ================================================================== microbes
@glyph("bacterium", "microbes", "Bacterium", 40, 18, "pathogen", aliases=("bacteria", "e. coli", "rod", "bacillus"))
def _bact(p):
    p.stroke("M80,50 C88,30 94,70 99,46", w=p.st.line)
    p.rect(2, 14, 80, 72, 40)
    p.shine(28, 32, 18, 8)


@glyph("cocci", "microbes", "Cocci", 30, 24, "pathogen", aliases=("staphylococcus", "streptococcus", "coccus"))
def _cocci(p):
    for x, y in ((26, 36), (52, 30), (74, 46), (40, 66), (64, 72)):
        p.circ(x, y, 20)


@glyph("yeast", "microbes", "Yeast", 30, 24, "pathogen", aliases=("s. cerevisiae", "fungus", "candida"))
def _yeast(p):
    p.ell(40, 54, 36, 40)
    p.ell(82, 32, 16, 18, p.paint(p.tone(.2)))
    p.ell(36, 56, 12, 12, p.paint(_c(p, "nucleus")))


@glyph("virus", "microbes", "Virus", 24, 24, "pathogen", aliases=("virion", "sars-cov-2", "aav", "lentivirus"))
def _virus(p):
    for a in range(0, 360, 30):
        r = math.radians(a)
        x0, y0 = 50 + 34 * math.cos(r), 50 + 34 * math.sin(r)
        x1, y1 = 50 + 46 * math.cos(r), 50 + 46 * math.sin(r)
        p.stroke(f"M{x0},{y0} L{x1},{y1}", w=p.st.line)
        p.circ(x1, y1, 5, p.paint(p.tone(-.15)))
    p.path("M50,14 L81,32 L81,68 L50,86 L19,68 L19,32 Z")
    p.shine(38, 34, 12, 8)


@glyph("phage", "microbes", "Bacteriophage", 18, 32, "pathogen", aliases=("bacteriophage", "t4"))
def _phage(p):
    p.path("M50,2 L80,16 L80,40 L50,54 L20,40 L20,16 Z")
    p.rect(44, 54, 12, 26, 1)
    p.stroke("M44,80 L22,98 M56,80 L78,98 M46,80 L36,99 M54,80 L64,99", w=p.st.line)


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


def _rodent(p, body, tail, tail_w, ear, far_ear, eye, nose, hind, fore, haunch, belly, whisk):
    pink = _pink(p)
    line = S.darker(p.color, .3) if p.st.fill != "none" else p.st.ink
    _ribbon(p, tail, tail_w, p.solid(pink), n=14)
    p.ell(*far_ear, p.solid(p.tone(-.14)))
    p.path(fore[1], p.solid(pink))                      # the far fore paw
    p.path(hind[1], p.solid(pink))
    p.path(body, p.solid())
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


@glyph("mouse", "organisms", "Mouse", 48, 26, "organism", aliases=("mice", "mus musculus", "rodent", "c57bl/6"))
def _mouse(p):
    p.space(240, 130)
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
        whisk="M226,91 L238,98 M225,93 L234,103")


@glyph("rat", "organisms", "Rat", 58, 26, "organism", aliases=("rattus", "rats", "sprague dawley", "wistar"))
def _rat(p):
    p.space(290, 130)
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
        whisk="M276,95 L288,102 M275,97 L284,107")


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
    base = p.nat("#EFE6C9")
    line = S.darker(base, .4) if p.st.fill != "none" else p.st.ink
    # the fin fold round the trunk and tail, the body, the yolk, the notochord, the eye
    p.path("M196,12 C150,4 70,6 10,30 C4,32 4,36 10,38 C70,58 150,56 190,50 Z",
           p.doc.paint(S.lighter(base, .45), fill_alpha=.55))
    p.path("M262,30 C262,16 246,8 226,10 C196,12 120,22 14,32 C10,33 10,35 14,36 C100,42 160,46 196,50 "
           "C214,60 250,56 258,44 C262,40 262,34 262,30 Z", p.solid(base, kind="linear"))
    p.ell(214, 47, 22, 9.5, p.solid(p.nat("#F0CF73") if p.natural else p.tone(.25)))
    p.stroke("M196,26 C140,28 80,32 22,34", line, w=_thin(p, .7), dash="2 1.6")
    p.circ(240, 27, 9, p.solid(S.lighter(base, .6)))
    _eye(p, 241, 27, 6)
    if p.st.fill != "none":
        for x, y in ((206, 20), (190, 21), (174, 23), (158, 24)):
            p.dot(x, y, 1.8, S.darker(base, .55))


@glyph("fly", "organisms", "Fruit fly", 32, 30, "organism",
       aliases=("drosophila", "d. melanogaster", "insect", "fruit fly", "flies"))
def _fly(p):
    p.space(160, 150)
    tan = p.nat("#DDA452")
    dark = S.darker(tan, .55)
    line = S.darker(tan, .42) if p.st.fill != "none" else p.st.ink
    red = p.nat("#C93A2E") if p.natural else S.darker(p.color, .3)
    cx = 80
    for sgn in (-1, 1):                                    # legs, behind everything
        def q(x, y, s_=sgn):
            return f"{cx + s_ * x:.0f},{y:.0f}"
        p.stroke(f"M{q(10, 46)} L{q(32, 38)} L{q(42, 20)}", dark, w=_thin(p, 1.5))
        p.stroke(f"M{q(12, 58)} L{q(40, 50)} L{q(58, 60)}", dark, w=_thin(p, 1.5))
        p.stroke(f"M{q(10, 70)} L{q(34, 92)} L{q(40, 116)}", dark, w=_thin(p, 1.5))
    wing = p.doc.paint(p.nat("#DCE6EE") if p.natural else p.tone(.5), fill_alpha=.72)
    for sgn in (-1, 1):
        def q(x, y, s_=sgn):
            return f"{cx + s_ * x:.0f},{y:.0f}"
        p.path(f"M{q(8, 58)} C{q(36, 54)} {q(70, 84)} {q(72, 116)} C{q(72, 134)} {q(56, 142)} {q(42, 132)} "
               f"C{q(22, 118)} {q(8, 88)} {q(4, 66)} Z", wing)
        p.stroke(f"M{q(10, 62)} C{q(34, 70)} {q(56, 96)} {q(64, 122)} M{q(8, 66)} C{q(22, 86)} {q(36, 112)} "
                 f"{q(48, 130)} M{q(40, 86)} L{q(30, 98)}", S.mix(line, "#8A949C", .6) if p.natural else line,
                 w=_thin(p, .5))
    # abdomen with its dark bands, thorax, head, eyes
    abd = _mirror((cx, 70), [("C", ((cx + 18, 70), (cx + 24, 92), (cx + 20, 112))),
                             ("C", ((cx + 17, 126), (cx + 8, 138), (cx, 140)))], cx)
    p.path(abd, p.solid(tan))
    for y, wd, hw in ((92, 4.5, 21.5), (104, 5, 21), (116, 5.5, 18.5), (127, 7, 13)):
        _ribbon(p, [(cx - hw, y - 2), (cx - hw / 2, y + 2.5), (cx + hw / 2, y + 2.5), (cx + hw, y - 2)],
                lambda t, w_=wd: w_ * (.55 + .45 * math.sin(math.pi * t)),
                f'fill="{dark}"' if p.st.fill != "none" else p.doc.line_paint(p.st.ink, _thin(p, .5)), n=8)
    p.ell(cx, 56, 19, 20, p.solid(S.darker(tan, .08)))
    p.shade(f"M{cx - 10},44 C{cx - 4},38 {cx + 4},38 {cx + 10},44 C{cx + 4},42 {cx - 4},42 {cx - 10},44 Z",
            "#FFFFFF", .45)
    p.stroke(f"M{cx - 11},72 C{cx - 5},78 {cx + 5},78 {cx + 11},72", line, w=_thin(p, .7))
    p.ell(cx, 28, 15, 11, p.solid(tan))
    p.ell(cx - 15, 28, 8.5, 11, p.solid(red))
    p.ell(cx + 15, 28, 8.5, 11, p.solid(red))
    for sgn in (-1, 1):                                    # a glint on each eye
        ex = cx + sgn * 15
        p.shade(f"M{ex - 4},22 C{ex - 1},19 {ex + 2},20 {ex + 3},23 C{ex + 1},22 {ex - 2},22 {ex - 4},22 Z",
                "#FFFFFF", .5)
    p.stroke(f"M{cx - 4},18 L{cx - 7},10 M{cx + 4},18 L{cx + 7},10", dark, w=_thin(p, 1.1))


_WORM = [(10, 50), (30, 12), (66, 8), (96, 38), (126, 68), (156, 74), (186, 46), (208, 24), (240, 16), (268, 36)]


def _worm_w(t):
    head = min(1.0, .62 + t / .1 * .38) * min(1.0, (t / .03 + .015) ** .5)
    tail = 1.0 if t < .55 else max(.03, math.cos((t - .55) / .45 * math.pi / 2) ** 1.3)
    return 19 * head * tail


@glyph("worm", "organisms", "C. elegans", 56, 17, "organism", aliases=("c. elegans", "nematode", "worm", "elegans"))
def _worm(p):
    p.space(280, 85)
    base = p.nat("#EBDDB8")
    gut = S.darker(base, .22)
    _ribbon(p, _WORM, _worm_w, p.solid(base, kind="linear"), n=40)

    def gut_w(t):                                                  # thin where the pharynx is, then the gut
        return _worm_w(t) * (.2 + .24 * min(1.0, max(0.0, (t - .12) / .06)))

    if p.st.fill != "none":
        _ribbon(p, _WORM, gut_w, n=40, t0=.05, t1=.9, shade=(gut, .9))
        pts = _bez(_WORM, 40)
        for t in (.42, .47, .52, .57):                             # eggs
            x, y = pts[int(t * (len(pts) - 1))]
            p.dot(x, y, 3.3, S.lighter(base, .6))
    else:
        _ribbon(p, _WORM, lambda t: _worm_w(t) * .42, p.doc.line_paint(p.st.ink, _thin(p, .5)), n=40, t0=.17, t1=.9)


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
    p.space(250, 155)
    base = p.nat("#F2B9BD")
    deep = S.darker(base, .14)
    hoof = S.darker(base, .5)
    line = S.darker(base, .36) if p.st.fill != "none" else p.st.ink
    lw = max(p.st.stroke, .01) if p.st.outline != "none" else .01
    p.stroke("M40,66 C28,64 24,50 32,46 C40,42 46,52 38,56", S.darker(base, .3), w=_thin(p, 2.2))   # the curly tail

    def leg(x, far):
        d = f"M{x},110 L{x + 1},136 C{x + 1},147 {x + 19},147 {x + 19},136 L{x + 21},110"
        tone = S.darker(base, .2 if far else .07)
        p.path(d + " Z", f'fill="{tone}"' if p.st.fill in ("gradient", "flat") and not p.doc.flat
               else p.fill_only(deep if far else base))
        p.path(f"M{x + 1},135 L{x + 1},138 C{x + 1},147 {x + 19},147 {x + 19},138 L{x + 19},135 Z", p.solid(hoof))
        if p.st.outline != "none" and p.st.stroke > 0:
            p.stroke(d, line, w=lw)

    leg(84, True)
    leg(184, True)
    body = ("M38,80 C36,50 76,32 124,32 C156,32 182,38 198,50 C210,52 222,60 230,70 L244,76 C249,78 249,96 244,98 "
            "L230,102 C224,112 212,120 198,122 C190,128 180,130 170,130 L78,130 C54,130 38,110 38,80 Z")
    p.path(body, p.solid(base))
    p.shade("M60,124 C100,132 160,132 200,118 C170,112 100,112 60,124 Z", "#FFFFFF", .3)
    leg(60, False)
    leg(156, False)
    p.stroke("M196,60 C188,76 190,102 200,118", line, w=_thin(p, .7))                               # the jowl
    p.path("M190,50 C190,32 202,22 216,26 C218,42 210,56 198,62 Z", p.solid(deep))                  # the ear
    p.ell(245, 87, 4.4, 11, p.solid(S.darker(base, .1)))                                            # the snout
    p.dot(245.5, 83, 1.4, hoof)
    p.dot(245.5, 91, 1.4, hoof)
    _eye(p, 220, 72, 3.8)
    p.stroke("M228,104 C222,106 216,104 212,100", line, w=_thin(p, .8))


@glyph("frog", "organisms", "Frog (Xenopus)", 34, 36, "organism",
       aliases=("xenopus", "xenopus laevis", "african clawed frog", "amphibian", "toad"))
def _frog(p):
    p.space(170, 180)
    green = p.nat("#93A85C")
    deep = S.darker(green, .22)
    line = S.darker(green, .4) if p.st.fill != "none" else p.st.ink
    cx = 85
    for sgn in (-1, 1):
        def q(x, y, s_=sgn):
            return f"{cx + s_ * x:.0f},{y:.0f}"
        # a hind leg folded beside the body, with its webbed foot
        p.path(f"M{q(22, 108)} C{q(50, 96)} {q(70, 108)} {q(66, 128)} C{q(64, 140)} {q(50, 150)} {q(36, 150)} "
               f"L{q(60, 156)} L{q(72, 172)} L{q(54, 164)} L{q(48, 178)} L{q(40, 164)} L{q(26, 172)} "
               f"L{q(30, 154)} C{q(20, 146)} {q(14, 130)} {q(22, 108)} Z", p.solid(deep))
        # a fore limb with four fingers
        p.path(f"M{q(30, 58)} C{q(44, 56)} {q(56, 46)} {q(62, 34)} L{q(74, 26)} L{q(66, 38)} L{q(78, 40)} "
               f"L{q(66, 46)} L{q(72, 56)} L{q(60, 50)} C{q(54, 62)} {q(42, 70)} {q(30, 72)} Z", p.solid(deep))
    body = _mirror((cx, 8), [("C", ((cx + 18, 8), (cx + 30, 20), (cx + 32, 38))),
                             ("C", ((cx + 44, 60), (cx + 46, 96), (cx + 34, 124))),
                             ("C", ((cx + 26, 140), (cx + 12, 146), (cx, 146)))], cx)
    p.path(body, p.solid(green))
    p.shade(f"M{cx - 8},40 C{cx - 4},34 {cx + 4},34 {cx + 8},40 C{cx + 14},70 {cx + 12},110 {cx},128 "
            f"C{cx - 12},110 {cx - 14},70 {cx - 8},40 Z", "#FFFFFF", .16)
    if p.st.fill != "none":
        for x, y, r in ((-18, 70, 4), (16, 84, 5), (-10, 104, 4.4), (22, 58, 3.2), (-24, 96, 3), (8, 118, 3.4),
                        (-4, 62, 2.6)):
            p.dot(cx + x, y, r, S.darker(green, .32))
    for sgn in (-1, 1):
        p.circ(cx + sgn * 17, 22, 7.5, p.solid(S.lighter(green, .25)))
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
    p.space(180, 180)
    fur = p.nat("#B49A7A")
    deep = S.darker(fur, .16)
    skin = p.nat("#E8B8A4") if p.natural else S.lighter(p.color, .45)
    line = S.darker(fur, .38) if p.st.fill != "none" else p.st.ink
    # sitting, facing right: tail, far arm, body, bent leg, near arm, head with its bare face
    _ribbon(p, [(40, 150), (22, 162), (6, 150), (10, 128), (12, 116), (20, 110), (26, 112)],
            lambda t: 9 - 5 * t, p.solid(deep), n=12)
    p.path("M112,84 C124,96 132,120 134,146 C134,154 146,156 148,148 C150,120 140,92 126,76 Z", p.solid(deep))
    p.path("M133,144 C133,156 138,162 144,160 C149,158 149,150 148,144 Z", p.solid(skin))
    body = ("M110,52 C84,44 52,62 40,100 C30,130 32,158 46,168 L96,168 C112,168 122,156 120,140 "
            "C128,118 130,90 122,66 C120,58 116,54 110,52 Z")
    p.path(body, p.solid(fur))
    p.shade("M108,70 C116,90 114,124 104,150 C120,130 124,96 118,72 Z", "#FFFFFF", .3)
    # the bent leg: thigh, shin and foot
    p.path("M60,168 C52,140 70,118 96,122 C116,126 128,140 132,156 L150,160 C158,162 158,172 150,172 "
           "L70,172 C64,172 61,171 60,168 Z", p.solid(fur))
    p.path("M132,158 L152,160 C160,162 160,173 152,173 L128,173 Z", p.solid(skin))
    # the near arm, resting on the knee
    p.path("M96,74 C84,84 82,104 90,122 C96,134 108,142 118,142 C126,142 128,132 120,128 C112,122 108,108 110,92 "
           "C112,82 106,72 96,74 Z", p.solid(fur))
    p.path("M114,128 C122,126 130,130 130,137 C130,144 120,144 114,141 Z", p.solid(skin))
    p.circ(98, 42, 9, p.solid(skin))                                             # the ear
    p.circ(124, 44, 30, p.solid(fur))
    p.path("M128,24 C146,22 158,36 156,52 C162,58 162,70 152,74 C142,78 126,76 120,64 C112,50 114,28 128,24 Z",
           p.solid(skin))
    _eye(p, 142, 44, 3.4)
    _eye(p, 128, 45, 3.2)
    p.stroke("M148,58 L150,60 M142,66 C146,69 152,68 155,65", line, w=_thin(p, .8))


@glyph("plant", "organisms", "Plant", 30, 36, "pathogen", aliases=("arabidopsis", "seedling", "leaf"))
def _plant(p):
    p.stroke("M50,96 L50,30", S.darker(p.color, .2), w=p.st.line * 1.4)
    for d in ("M50,70 C30,74 10,62 8,48 C26,46 42,54 50,70 Z", "M50,62 C70,66 90,54 92,40 C74,38 58,46 50,62 Z",
              "M50,32 C44,20 46,8 54,2 C60,12 58,24 50,32 Z"):
        p.path(d)
    p.rect(30, 88, 40, 12, 2, p.paint(_c(p, "equipment")))


# ================================================================== organs and tissue
@glyph("heart", "organs", "Heart", 28, 30, "tissue", aliases=("cardiac", "myocardium"))
def _heart(p):
    p.path("M50,94 C24,74 6,58 8,34 C10,14 34,6 50,26 C66,6 90,14 92,34 C94,58 76,74 50,94 Z", p.paint(_c(p, "accent")))
    p.shine(28, 28, 10, 7)


@glyph("lung", "organs", "Lungs", 34, 30, "tissue", aliases=("lungs", "pulmonary", "airway"))
def _lung(p):
    p.stroke("M50,4 L50,30 M50,30 L40,40 M50,30 L60,40", w=p.st.line * 1.6)
    p.path("M42,32 C30,26 8,40 6,70 C4,92 26,98 38,90 C44,86 44,60 42,32 Z")
    p.path("M58,32 C70,26 92,40 94,70 C96,92 74,98 62,90 C56,86 56,60 58,32 Z", p.paint(p.tone(-.08)))


@glyph("liver", "organs", "Liver", 36, 24, "tissue", aliases=("hepatic", "hepatocyte"))
def _liver(p):
    p.path("M4,30 C10,10 60,4 94,12 C98,30 78,60 50,82 C40,90 30,84 28,74 C18,70 2,52 4,30 Z",
           p.paint(_c(p, "mitochondrion")))


@glyph("brain", "organs", "Brain", 34, 28, "tissue", aliases=("cortex", "cns", "cerebrum"))
def _brain(p):
    p.path("M14,60 C2,52 6,30 22,26 C24,10 46,4 56,14 C70,4 92,14 90,32 C100,42 96,62 82,66 C80,80 62,84 54,76 "
           "C44,86 24,82 22,70 C18,68 15,64 14,60 Z")
    for d in ("M30,34 C38,30 44,40 52,36", "M58,28 C66,32 66,44 76,42", "M28,56 C36,50 46,60 56,54",
              "M62,56 C68,62 74,58 80,52", "M50,14 C48,30 52,44 50,62"):
        p.stroke(d, S.darker(p.color, .3), w=max(.35, p.st.stroke * .8))


@glyph("kidney", "organs", "Kidney", 22, 30, "tissue", aliases=("renal", "nephron"))
def _kidney(p):
    p.path("M50,4 C80,4 96,28 94,54 C92,82 74,98 50,96 C30,94 28,80 40,70 C50,62 50,40 40,32 C28,22 26,4 50,4 Z",
           p.paint(_c(p, "accent")))


@glyph("intestine", "organs", "Intestine", 34, 30, "tissue", aliases=("gut", "colon", "bowel", "small intestine"))
def _gut(p):
    p.stroke("M10,20 L90,20 C98,20 98,40 90,40 L14,40 C4,40 4,60 14,60 L86,60 C96,60 96,80 86,80 L20,80",
             S.darker(p.color, .25), w=p.h * .18)
    p.stroke("M10,20 L90,20 C98,20 98,40 90,40 L14,40 C4,40 4,60 14,60 L86,60 C96,60 96,80 86,80 L20,80",
             p.color, w=p.h * .12)


@glyph("tumour", "organs", "Tumour", 32, 28, "cell_2", aliases=("tumor", "neoplasm", "xenograft", "mass"))
def _tumour(p):
    p.path("M20,30 C26,10 50,6 62,14 C80,8 98,26 90,44 C98,62 86,86 66,86 C54,96 30,94 22,80 C6,74 2,50 20,30 Z")
    for x, y in ((40, 36), (60, 34), (70, 58), (44, 64), (54, 48)):
        p.circ(x, y, 6, p.paint(p.tone(-.2)))


@glyph("blood_vessel", "organs", "Blood vessel", 56, 18, "tissue", aliases=("vessel", "artery", "capillary", "vein"))
def _vessel(p):
    p.rect(0, 10, 100, 80, 0, p.paint(_c(p, "tissue"), kind="linear"))
    p.rect(0, 24, 100, 52, 0, p.paint(S.lighter(_c(p, "accent"), .55), kind="linear"))
    for x in (16, 44, 72):
        p.ell(x, 50, 9, 14, p.paint(_c(p, "accent")))


# ================================================================== lab equipment
@glyph("tube", "lab", "Microcentrifuge tube", 12, 30, "equipment", aliases=("eppendorf", "microtube", "sample", "pcr tube"))
def _tube(p):
    p.rect(10, 4, 80, 10, 2)
    p.path("M14,14 L86,14 L80,60 L58,96 L42,96 L20,60 Z", p.paint(S.mix(p.color, p.st.bg, .55), kind="linear"))
    p.path("M19,52 L81,52 L80,60 L58,94 L42,94 L20,60 Z", p.paint(p.p.get("liquid") or _c(p, "liquid"), kind="linear"))


@glyph("falcon", "lab", "Conical tube", 14, 40, "equipment", aliases=("falcon tube", "15 ml tube", "50 ml tube"))
def _falcon(p):
    p.rect(14, 2, 72, 10, 2, p.paint(_c(p, "accent_2")))
    p.path("M18,12 L82,12 L82,78 L56,98 L44,98 L18,78 Z", p.paint(S.mix(p.color, p.st.bg, .6), kind="linear"))
    p.path("M19,46 L81,46 L81,78 L56,96 L44,96 L19,78 Z", p.paint(p.p.get("liquid") or _c(p, "liquid"), kind="linear"))


@glyph("flask", "lab", "Culture flask", 40, 24, "equipment", aliases=("t75", "t25", "cell culture flask"))
def _flask(p):
    p.path("M4,20 L64,20 L80,36 L96,36 L96,64 L80,64 L64,80 L4,80 Z", p.paint(S.mix(p.color, p.st.bg, .6), kind="linear"))
    p.path("M5,56 L70,56 L64,79 L5,79 Z", p.paint(p.p.get("liquid") or _c(p, "liquid"), kind="linear"))
    p.rect(90, 32, 10, 36, 1, p.paint(_c(p, "accent_2")))


@glyph("erlenmeyer", "lab", "Erlenmeyer flask", 24, 30, "equipment", aliases=("conical flask", "culture"))
def _erlen(p):
    p.path("M38,4 L62,4 L62,34 L94,92 C96,96 94,98 90,98 L10,98 C6,98 4,96 6,92 L38,34 Z",
           p.paint(S.mix(p.color, p.st.bg, .6), kind="linear"))
    p.path("M24,66 L76,66 L93,94 L7,94 Z", p.paint(p.p.get("liquid") or _c(p, "liquid"), kind="linear"))


@glyph("beaker", "lab", "Beaker", 24, 28, "equipment", aliases=("buffer", "solution", "medium"))
def _beaker(p):
    p.path("M10,6 L90,6 L86,96 L14,96 Z", p.paint(S.mix(p.color, p.st.bg, .6), kind="linear"))
    p.path("M12,44 L88,44 L86,94 L14,94 Z", p.paint(p.p.get("liquid") or _c(p, "liquid"), kind="linear"))


@glyph("dish", "lab", "Petri dish", 36, 16, "equipment", aliases=("petri dish", "culture dish", "plate culture"))
def _dish(p):
    p.ell(50, 60, 48, 36, p.paint(S.mix(p.color, p.st.bg, .6)))
    p.ell(50, 52, 46, 32, p.paint(p.p.get("liquid") or _c(p, "liquid")))
    p.ell(50, 44, 48, 34, f'fill="none" stroke="{S.darker(p.color, .3)}" stroke-width="{f(max(.4, p.st.stroke))}"')


@glyph("well_plate", "lab", "96-well plate", 44, 30, "equipment", aliases=("96 well plate", "microplate", "plate", "384"))
def _plate(p):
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
    p.rect(26, 2, 48, 8, 2, p.paint(_c(p, "accent_2")))
    p.rect(14, 10, 72, 50, 20)
    p.path("M30,60 L70,60 L56,98 L44,98 Z", p.paint(S.mix(p.color, p.st.bg, .6), kind="linear"))


@glyph("syringe", "lab", "Syringe", 44, 12, "equipment", aliases=("injection", "inject", "i.p.", "i.v.", "needle"))
def _syringe(p):
    p.rect(2, 30, 8, 40, 1)
    p.rect(10, 46, 12, 8, 0)
    p.rect(22, 20, 50, 60, 4, p.paint(S.mix(p.color, p.st.bg, .6), kind="linear"))
    p.rect(46, 24, 25, 52, 2, p.paint(p.p.get("liquid") or _c(p, "liquid"), kind="linear"))
    p.rect(72, 40, 6, 20, 0)
    p.stroke("M78,50 L99,50", S.darker(p.color, .4), w=max(.5, p.st.line))


@glyph("microscope", "lab", "Microscope", 30, 36, "equipment", aliases=("imaging", "confocal", "fluorescence microscopy"))
def _microscope(p):
    p.rect(14, 88, 72, 10, 3)
    p.path("M60,88 C78,80 82,50 66,36 L60,42 C70,52 68,74 52,82 Z")
    p.path("M36,8 L52,4 L64,46 L48,50 Z", p.paint(p.tone(.15)))
    p.rect(26, 62, 40, 6, 1)
    p.rect(44, 50, 8, 12, 1, p.paint(p.tone(-.15)))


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
    p.path("M6,40 C6,24 94,24 94,40 L94,90 C94,96 6,96 6,90 Z")
    p.ell(50, 36, 40, 12, p.paint(p.tone(-.15)))
    p.rect(70, 66, 16, 8, 2, p.paint(_c(p, "accent")))


@glyph("incubator", "lab", "Incubator", 30, 34, "equipment", aliases=("37 c", "co2 incubator"))
def _incub(p):
    p.rect(4, 4, 92, 92, 5)
    p.rect(12, 12, 76, 70, 3, f'fill="{S.mix(p.color, p.st.bg, .6)}"')
    p.stroke("M14,40 L86,40 M14,62 L86,62", S.darker(p.color, .3), w=max(.4, p.st.stroke))
    p.rect(78, 40, 4, 20, 1, p.paint(p.tone(-.3)))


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


@glyph("transwell", "lab", "Transwell insert", 30, 30, "equipment", aliases=("insert", "boyden chamber", "migration assay"))
def _transwell(p):
    p.path("M6,30 L94,30 L94,96 L6,96 Z", p.paint(S.mix(p.color, p.st.bg, .6), kind="linear"))
    p.path("M7,56 L93,56 L93,95 L7,95 Z", p.paint(_c(p, "liquid"), kind="linear"))
    p.path("M20,6 L80,6 L80,66 L20,66 Z", p.paint(S.mix(p.color, p.st.bg, .4), kind="linear"))
    p.stroke("M20,66 L80,66", S.darker(p.color, .4), w=p.st.line * 1.4, dash="1.5 1.5")


@glyph("mass_spec", "lab", "Mass spectrometer", 44, 28, "equipment", aliases=("mass spectrometry", "ms", "lc-ms", "proteomics"))
def _ms(p):
    p.rect(2, 30, 96, 66, 6)
    p.rect(8, 8, 26, 26, 3, p.paint(p.tone(.15)))
    p.stroke("M40,56 C52,40 66,40 78,56", _c(p, "accent"), w=p.st.line * 1.4)
    p.circ(82, 60, 4, p.paint(_c(p, "accent")))


@glyph("computer", "lab", "Computer", 34, 28, "equipment", aliases=("analysis", "software", "laptop", "model", "ai"))
def _computer(p):
    p.rect(4, 4, 92, 64, 6)
    p.rect(10, 10, 80, 52, 3, f'fill="{S.mix(_c(p, "accent_2"), p.st.bg, .55)}"')
    p.path("M40,68 L60,68 L64,86 L36,86 Z")
    p.rect(24, 86, 52, 8, 3)


@glyph("scissors", "lab", "Scissors", 24, 20, "equipment", aliases=("dissection", "harvest", "cut"))
def _scissors(p):
    p.stroke("M30,70 L92,14 M30,30 L92,86", S.darker(p.color, .4), w=p.st.line * 1.8)
    p.circ(18, 76, 14, f'fill="none" stroke="{S.darker(p.color, .3)}" stroke-width="{f(p.st.line * 1.6)}"')
    p.circ(18, 24, 14, f'fill="none" stroke="{S.darker(p.color, .3)}" stroke-width="{f(p.st.line * 1.6)}"')


@glyph("clock", "lab", "Timer", 18, 18, "equipment", aliases=("time", "timepoint", "wait", "incubation"))
def _clock(p):
    p.circ(50, 50, 46, p.paint(S.mix(p.color, p.st.bg, .7)))
    p.stroke("M50,22 L50,50 L70,60", S.darker(p.color, .5), w=p.st.line * 1.4)


@glyph("electrode", "lab", "Electrode", 12, 36, "equipment", aliases=("patch clamp", "recording", "electrophysiology"))
def _electrode(p):
    p.path("M30,2 L70,2 L70,50 L52,98 L48,98 L30,50 Z", p.paint(S.mix(p.color, p.st.bg, .55), kind="linear"))
    p.stroke("M50,10 L50,94", _c(p, "accent"), w=max(.4, p.st.line * .8))


@glyph("light", "lab", "Light stimulus", 18, 24, "highlight", aliases=("optogenetics", "laser", "illumination", "uv"))
def _light(p):
    p.path("M56,2 L20,56 L46,56 L36,98 L82,38 L54,38 L66,2 Z")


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
    vals = [.1, .5, .9, .3, .7, .2, .8, .4, .6, .95, .15, .55, .35, .75, .25, .65]
    for i, v in enumerate(vals):
        r, c = divmod(i, 4)
        p.rect(6 + c * 22, 6 + r * 22, 21, 21, 0, f'fill="{S.mix(_c(p, "accent_2"), p.color, v)}"')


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
    if not k:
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


def catalog():
    return [{"name": g.name, "category": g.category, "label": g.label, "w": g.w, "h": g.h, "role": g.role,
             "membrane": g.membrane, "baseline": g.baseline, "aliases": list(g.aliases), "source": g.source,
             "license": g.license}
            for g in GLYPHS.values()]
