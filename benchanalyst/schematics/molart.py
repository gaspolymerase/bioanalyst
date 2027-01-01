"""Proteins drawn the way good figures draw them: a few soft flat shapes that say what the protein does.

A kinase is two lobes with the cleft between them, a transcription factor a saddle that sits astride DNA, an enzyme
a body with a rounded pocket, an antibody two heavy and two light chains. Each is flat in every style, outlined in a
darker tone of its own colour, and its parts take pose "colors" ({"n-lobe", "c-lobe", "heavy chain", "light
chain", ...}). This module replaces the drawings of elements registered in glyphs; glyphs imports it at the end.
"""

import math

from . import glyphs as G
from . import styles as S
from .cellart import Silhouette, _flat
from .fauna import _ep


def _capsule(x0, y0, x1, y1, w):
    """A rounded bar w wide from (x0, y0) to (x1, y1)."""
    dx, dy = x1 - x0, y1 - y0
    ln = math.hypot(dx, dy) or 1
    ux, uy = dx / ln, dy / ln
    nx, ny = -uy * w / 2, ux * w / 2
    k = .55 * w / 2
    a, b = (x0 + nx, y0 + ny), (x1 + nx, y1 + ny)
    c, d = (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)

    def pt(q):
        return f"{q[0]:.1f},{q[1]:.1f}"
    h = w / 2
    e1, e0 = (x1 + ux * h, y1 + uy * h), (x0 - ux * h, y0 - uy * h)      # the two ends' outermost points
    return " ".join((
        f"M{pt(a)} L{pt(b)}",
        f"C{pt((b[0] + ux * k, b[1] + uy * k))} {pt((e1[0] + nx * .55, e1[1] + ny * .55))} {pt(e1)}",
        f"C{pt((e1[0] - nx * .55, e1[1] - ny * .55))} {pt((c[0] + ux * k, c[1] + uy * k))} {pt(c)} L{pt(d)}",
        f"C{pt((d[0] - ux * k, d[1] - uy * k))} {pt((e0[0] - nx * .55, e0[1] - ny * .55))} {pt(e0)}",
        f"C{pt((e0[0] + nx * .55, e0[1] + ny * .55))} {pt((a[0] - ux * k, a[1] - uy * k))} {pt(a)} Z"))


def _replace(name, fn, parts=None):
    G.GLYPHS[name].draw = _flat(fn)
    if parts:
        G.PARTS[name] = {**G.PARTS.get(name, {}), **parts}


def _kinase(p):
    """A kinase: a smaller N-lobe over a larger C-lobe, joined at the hinge, the cleft open to the right. Drawn
    large: the cleft in shade, the activation loop on the C-lobe, rims of light. pose: "atp": true puts ATP in
    the cleft; "colors": {"n-lobe", "c-lobe", "atp", "activation loop"}."""
    p.space(100, 92)
    c_lobe = p.part("c-lobe", p.color)
    n_lobe = p.part("n-lobe", S.tone(p.color, .08, chroma=.85))
    c_d = "M14,64 C12,46 28,40 46,44 C56,46 62,50 70,50 C82,50 92,56 90,70 C88,86 66,92 46,90 C26,88 16,80 14,64 Z"
    n_d = "M18,40 C14,22 30,8 50,8 C68,8 82,18 80,30 C78,38 70,40 60,38 C48,36 40,42 34,48 C28,50 20,48 18,40 Z"
    p.path(c_d, p.solid(c_lobe))
    if p.rich and p.st.fill != "none":
        G._fl(p, "M46,44 C56,46 62,50 70,50 C78,50 84,53 86,58 C76,56 64,58 54,54 C48,52 44,48 46,44 Z",
              G._tn(p, c_lobe, -.12))                                     # the cleft, in shade under the N-lobe
        loop = p.part("activation loop", G._tn(p, c_lobe, -.16))
        p.stroke("M52,80 C54,70 62,66 68,70 C72,73 74,78 78,78", loop, w=G._thin(p, 1.4))
        G._glint(p, 52, 68, 36, 20, c_lobe, 175, 215, 2.2)
        G._rim(p, c_d, c_lobe)
    p.path(n_d, p.solid(n_lobe))
    if p.rich:
        G._glint(p, 48, 28, 28, 18, n_lobe, 190, 250, 2.2)
    if G._truthy(p.p.get("atp")):
        p.path(_ep(70, 44, 6, 4.5), p.solid(p.part("atp", p.st.color("highlight"))))


def _tf(p):
    """A transcription factor: a saddle with two feet, sitting astride the DNA below it. Drawn large: the
    DNA-binding feet in a second tone, the seam of the dimer, a rim of light. pose: "dimer": true draws it as two
    halves; "colors": {"body", "foot"}, {"left", "right"} for the halves of a dimer."""
    p.space(110, 85)
    body = "M10,58 C8,28 30,6 55,6 C80,6 102,28 100,58 C100,70 96,78 88,78 C80,78 78,70 76,62 C72,54 64,50 55,50 " \
           "C46,50 38,54 34,62 C32,70 30,78 22,78 C14,78 10,70 10,58 Z"
    if G._truthy(p.p.get("dimer")):
        left = p.part("left", p.color)
        right = p.part("right", G._tn(p, p.color, -.06))
        p.path("M55,6 C30,6 8,28 10,58 C10,70 14,78 22,78 C30,78 32,70 34,62 C38,54 46,50 55,50 Z", p.solid(left))
        p.path("M55,6 C80,6 102,28 100,58 C100,70 96,78 88,78 C80,78 78,70 76,62 C72,54 64,50 55,50 Z",
               p.solid(right))
        if p.rich:
            G._glint(p, 55, 44, 38, 32, left, 200, 250, 2.4)
        return
    col = p.part("body", p.color)
    p.path(body, p.solid(col))
    if not p.rich:
        return
    if p.st.fill != "none":
        foot = p.part("foot", G._tn(p, col, -.1))
        G._fl(p, "M10,58 C10,52 14,50 20,52 C28,54 34,58 34,62 C32,70 30,78 22,78 C14,78 10,70 10,58 Z", foot)
        G._fl(p, "M100,58 C100,52 96,50 90,52 C82,54 76,58 76,62 C78,70 80,78 88,78 C96,78 100,70 100,58 Z", foot)
    G._groove(p, "M55,8 C52,20 58,34 55,48", col)
    G._glint(p, 55, 44, 38, 32, col, 200, 250, 2.4)
    G._rim(p, body, col)


def _enzyme(p):
    """An enzyme: a soft body with a rounded pocket (the active site) on its right. Drawn large: a second domain
    below the pocket, the pocket's floor in shade, a rim of light. pose: "substrate": true sets a small molecule
    in the pocket; "colors": {"body", "domain", "substrate"}."""
    p.space(100, 92)
    col = p.part("body", p.color)
    d = ("M86,30 C78,14 60,6 44,8 C20,12 6,32 8,54 C10,78 32,92 56,90 C72,88 84,80 90,66 C92,60 86,56 78,58 "
         "C68,60 60,56 60,48 C60,40 68,36 76,38 C84,40 90,36 86,30 Z")
    p.path(d, p.solid(col))
    if p.rich:
        if p.st.fill != "none":
            dom = p.part("domain", G._tn(p, col, -.07))
            G._fl(p, "M8,54 C10,78 32,92 56,90 C72,88 84,80 90,66 C92,60 86,56 78,58 C68,60 60,56 60,48 "
                     "C48,56 30,60 8,54 Z", dom)
            G._fl(p, "M60,48 C60,40 68,36 76,38 C70,42 66,48 68,56 C64,54 60,52 60,48 Z", G._tn(p, col, -.15))
        G._groove(p, "M8,54 C30,60 48,56 60,48", col)
        G._glint(p, 46, 48, 34, 36, col, 195, 250, 2.6)
        G._rim(p, d, col)
    if G._truthy(p.p.get("substrate")):
        p.path("M70,42 L80,44 L82,52 L74,56 L66,50 Z", p.solid(p.part("substrate", p.st.color("small_molecule"))))


def _receptor_y(p):
    """A small Y standing on the surface: a stem and two arms, filled (part "receptor"; drawn large, the arms'
    variable domains paler, part "arms"). Small enough to be set several times round a cell. pose: {"tips":
    true (a knob on each arm)}."""
    p.space(90, 110)
    body = p.part("receptor", p.color)
    sil = Silhouette(p, body)
    sil.branch([(45, 106), (45, 90), (45, 72), (45, 58)], 11, 10, n=3)
    for x in (16, 74):
        sil.branch([(45, 60), (45 + (x - 45) * .3, 46), (x, 26), (x, 14)], 10, 9, n=4)
    sil.draw()
    if p.rich and p.st.fill != "none":          # drawn large: the variable domains at the arms' tips
        arms = p.part("arms", S.tone(body, .12, chroma=.8))
        for x in (16, 74):
            p.path(_capsule(x, 27, x, 14, 7), f'fill="{arms}"')
    if G._truthy(p.p.get("tips")):
        for x in (16, 74):
            p.path(_ep(x, 12, 9, 9), p.solid(p.part("tips", S.tone(p.color, .12))))


def _antibody(p):
    """An antibody (IgG): two heavy chains forming the stem (Fc) and the inner half of each arm, two light chains
    along the outer half of the arms. pose: "colors": {"heavy chain", "light chain"}."""
    p.space(100, 118)
    heavy = p.part("heavy chain", p.color)
    light = p.part("light chain", S.tone(p.color, .14, chroma=.8))
    p.path(_capsule(33, 62, 10, 22, 10), p.solid(light))
    p.path(_capsule(67, 62, 90, 22, 10), p.solid(light))
    p.path(_capsule(45, 60, 23, 16, 11), p.solid(heavy))
    p.path(_capsule(55, 60, 77, 16, 11), p.solid(heavy))
    p.path(_capsule(44.5, 112, 44.5, 60, 11), p.solid(heavy))
    p.path(_capsule(55.5, 112, 55.5, 60, 11), p.solid(heavy))
    if p.st.fill != "none":
        edge = S.edge_tone(heavy)
        for y in (78, 94):                                     # the domains of the Fc
            p.stroke(f"M39.5,{y} L60.5,{y}", edge, w=max(.25, p.st.stroke * .7))


_replace("kinase", _kinase, {"n-lobe": (.5, .25), "c-lobe": (.52, .75), "cleft": (.78, .48), "atp": (.7, .48),
                             "hinge": (.22, .5), "activation loop": (.69, .78)})
_replace("tf", _tf, {"foot": (.2, .9), "dna": (.5, .9), "body": (.5, .3), "left": (.3, .4), "right": (.7, .4)})
_replace("enzyme", _enzyme, {"active site": (.72, .52), "pocket": (.72, .52), "substrate": (.74, .52),
                             "body": (.35, .5), "domain": (.35, .82)})
_replace("receptor_y", _receptor_y)
_replace("antibody", _antibody, {"fab": (.2, .25), "fc": (.5, .8), "hinge": (.5, .5), "light chain": (.12, .3),
                                 "heavy chain": (.45, .7), "antigen-binding site": (.12, .12)})
