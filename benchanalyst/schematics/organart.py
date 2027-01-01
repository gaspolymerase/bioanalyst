"""Organs and organelles redrawn flat, in the manner of the kept figures: one smooth silhouette per organ, a lighter
tone of its own hue for the lit side instead of a gloss, tubes with round ends, and the parts named in PARTS.

    liver        two lobes, the falciform line, the gallbladder under the right lobe
    intestine    the colon as a frame with its pouches (haustra), the small intestine folded inside
    er           rough ER: stacked cisternae folded into one ribbon, ribosomes on its outer edges
                 (pose {"smooth": true} leaves them off; "colors": {"ribosome"})
    heart        the great vessels as round tubes (the arch, its three branches, the vena cava)
    human        a person with tapering arms and legs, the arms clear of the body (and the female figure)
    rbc          a red blood cell with its paler dished centre
    plasmid      a thick ring with its parts as coloured arcs (pose "parts": [colours] adds more)
"""

import math

from . import glyphs as G
from . import styles as S
from .cellart import Silhouette, _replace
from .fauna import _edge, _ep


def _lit(p, d, col, dl=.07):
    """The lit side of a flat shape: the same hue a step lighter, no outline (nothing in an outline-only look)."""
    if p.st.fill == "none":
        return
    p.out.append(f'<path d="{p.d(d)}" fill="{S.tone(col, dl, chroma=.9)}"/>')


def _line(p, d, col, k=.7):
    p.stroke(d, _edge(p, col), w=G._thin(p, k))


def _tube(p, d, w, col):
    """A round-ended tube along a path, outlined at its edge."""
    sw = max(p.st.stroke, .35) if p.st.stroke else .5
    k = min(p.w / p.uw, p.h / p.uh)
    body = p.st.bg if p.st.fill == "none" else col
    p.out.append(f'<path d="{p.d(d)}" fill="none" stroke="{_edge(p, col)}" stroke-width="{w * k + 2 * sw:.2f}" '
                 f'stroke-linecap="round" stroke-linejoin="round"/>')
    p.out.append(f'<path d="{p.d(d)}" fill="none" stroke="{body}" stroke-width="{w * k:.2f}" '
                 f'stroke-linecap="round" stroke-linejoin="round"/>')


# ---------------------------------------------------------------- liver
_LIVER = ("M10,46 C8,24 30,10 66,8 C100,6 140,10 164,20 C176,25 178,34 168,40 C150,50 124,58 106,72 "
          "C98,79 94,88 86,96 C76,106 56,112 38,108 C20,104 12,76 10,46 Z")


def _liver(p):
    """A liver seen from the front: the large right lobe, the left lobe tapering across, the falciform line, the
    gallbladder under the right lobe. Drawn large: the round ligament, the vessels at the hilum (portal vein,
    hepatic artery), the bile duct joined by the gallbladder's, and the vena cava behind. pose "colors": {"lobes",
    "gallbladder", "portal vein", "artery", "bile duct"}."""
    p.space(180, 120)
    col = p.part("lobes", p.nat("#C8735F"))
    gb = p.part("gallbladder", p.nat("#9DBE6A") if p.natural else S.tone(col, .14, chroma=.7))
    rich = G._o_rich(p)
    if rich:
        duct = p.part("bile duct", S.tone(gb, -.04))
        pv = p.part("portal vein", p.nat("#8C7FB8") if p.natural else S.tone(col, -.12))
        art = p.part("artery", G._vessel_col(p, G._ART))
        _tube(p, "M122,12 L122,0", 12, G._vessel_col(p, G._VEIN))                # the vena cava, behind
        _tube(p, "M108,70 C110,86 114,100 112,118", 8, pv)                        # portal vein
        _tube(p, "M103,70 C102,86 100,100 96,118", 3.2, art)                      # hepatic artery
        _tube(p, "M98,68 C96,80 94,92 90,102 C88,108 86,114 86,119", 3.6, duct)   # bile duct
        _tube(p, "M86,88 C88,94 90,98 91,100", 3, duct)                           # cystic duct
    p.path("M80,84 C75,98 78,112 88,114 C97,115 101,102 97,86 Z", p.solid(gb))
    p.path(_LIVER, p.solid(col))
    _lit(p, "M18,44 C18,26 38,16 66,14 C100,12 136,16 158,24 C130,22 96,24 66,30 C44,34 28,46 22,60 "
            "C19,56 18,50 18,44 Z", col)
    _line(p, "M98,9 C95,30 101,52 104,72", col, .8)
    if rich:
        _lit(p, "M14,70 C20,92 34,106 50,108 C66,110 80,104 90,94 C80,110 56,114 38,108 C22,102 14,86 14,70 Z",
             col, -.05)
        _lit(p, "M84,92 C82,102 84,108 88,110 C86,104 86,98 88,92 Z", gb)
        _line(p, "M104,72 C102,76 100,80 98,84", col, .6)                           # the round ligament
        _line(p, "M130,40 C120,46 112,52 108,58 M40,60 C46,70 56,78 66,80", col, .45)


# ---------------------------------------------------------------- intestine
def _serpent(x0, x1, ys, end):
    """A folded tube: runs between x0 and x1 at each y, turned round at the ends, then a last leg to end."""
    pts = [(x0, ys[0])]
    right = True
    for i, y in enumerate(ys):
        a, b = (x0, x1) if right else (x1, x0)
        pts += [(a + (b - a) / 3, y), (a + 2 * (b - a) / 3, y), (b, y)]
        if i + 1 < len(ys):
            y2 = ys[i + 1]
            bulge = 9 if right else -9
            pts += [(b + bulge, y), (b + bulge, y2), (b, y2)]
        right = not right
    lx, ly = pts[-1]
    pts += [(lx + (end[0] - lx) * .3, ly + 8), (end[0], end[1] - 8), end]
    return pts


def _gut(p):
    """The gut seen from the front: the colon as a frame round the folded small intestine, with its pouches.
    Drawn large: the appendix on the caecum, the rectum, and the lit crest of each loop. pose "colors": {"colon",
    "small"}."""
    p.space(170, 150)
    pink = p.nat("#E39A8C")
    colon = p.part("colon", pink)
    small = p.part("small", S.tone(colon, .08, chroma=.85) if p.st.fill != "none" else colon)
    si = Silhouette(p, small)
    si.branch(_serpent(60, 112, (44, 60, 76, 92, 108), (40, 130)), 9, 9, n=8)
    si.draw()
    if G._o_rich(p):
        if p.st.fill != "none":                          # the lit crest along the small intestine
            lit = S.tone(small, .06, chroma=.85)
            for d, w in si.segs[2:-3]:
                p.out.append(f'<path d="{p.d(d)}" fill="none" stroke="{lit}" stroke-width="{w * si.k * .3:.2f}" '
                             f'stroke-linecap="round" transform="translate(0 {-w * si.k * .16:.2f})"/>')
        _tube(p, "M40,140 C44,150 54,150 58,144", 4.5, colon)                  # the appendix
        _tube(p, "M110,138 C106,142 106,146 106,150", 14, S.tone(colon, -.04))  # the rectum
    frame = Silhouette(p, colon)
    path = [(36, 146), (36, 120), (36, 80), (36, 50), (36, 32), (46, 22), (64, 22), (84, 22), (104, 22),
            (120, 22), (134, 22), (138, 36), (138, 52), (138, 80), (138, 108), (138, 120), (138, 134),
            (128, 140), (114, 140)]
    frame.branch(path, 17, 17, n=6)
    for (x0, y0), (x1, y1) in zip(path, path[1:]):          # the pouches: bumps along both sides of the frame
        seg = math.hypot(x1 - x0, y1 - y0)
        n = max(1, int(seg // 11))
        for i in range(n):
            t = (i + .5) / n
            frame.disc(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, 10.2)
    frame.draw()
    for x, y, d in ((36, 64, "h"), (36, 96, "h"), (36, 124, "h"), (74, 22, "v"), (102, 22, "v"),
                    (138, 62, "h"), (138, 94, "h"), (138, 122, "h")):
        q = "M{a},{b} L{c},{e}".format(a=x - 8, b=y, c=x + 8, e=y) if d == "h" else \
            "M{a},{b} L{c},{e}".format(a=x, b=y - 8, c=x, e=y + 8)
        _line(p, q, colon, .55)


# ---------------------------------------------------------------- endoplasmic reticulum
def _er(p):
    """Rough ER: stacked cisternae folded into one ribbon, a paler lumen down its middle and ribosomes along its
    outer edges. pose {"smooth": true}: no ribosomes; "colors": {"membrane", "lumen", "ribosome"}."""
    p.space(100, 60)
    q = p.p or {}
    col = p.part("membrane", p.color)
    ys = (10, 24, 38, 52)
    pts = [(10, ys[0])]
    for i, y in enumerate(ys):
        right = i % 2 == 0
        a, b = (10, 88) if right else (88, 10)
        m = (a + b) / 2
        s_ = 1 if right else -1                     # every fold waves in step, so the gaps between them stay even
        pts += [(a + (m - a) * .5, y - 3 * s_), (m - (m - a) * .3, y + 3 * s_), (m, y),
                (m + (b - m) * .3, y - 3 * s_), (b - (b - m) * .5, y + 3 * s_), (b, y)]
        if i + 1 < len(ys):
            bulge = 7 if right else -7
            pts += [(b + bulge, y), (b + bulge, ys[i + 1]), (b, ys[i + 1])]
    sil = Silhouette(p, col)
    sil.branch(pts, 8.5, 8.5, n=8)
    sil.draw()
    if p.st.fill != "none":
        lumen = Silhouette(p, p.part("lumen", S.tone(col, .07, chroma=.8)))
        lumen.branch(pts, 3, 3, n=8)
        for d, w in lumen.segs:
            p.out.append(f'<path d="{p.d(d)}" fill="none" stroke="{lumen.color}" stroke-width="{w * lumen.k:.2f}" '
                         f'stroke-linecap="round"/>')
    if G._on(q.get("smooth", False)):
        return
    rib = p.part("ribosome", p.part("rna", None) or (S.tone(p.st.color("rna"), -.05) if p.st.fill != "none"
                                                     else p.st.ink))
    wave = G._bez(pts[:7], 24)                      # the first fold's wave: every fold follows it
    for off in (-7.0, 7.0, 21.0, 35.0, 49.0):        # above the top fold, in each gap, below the bottom one
        for x in range(15, 86, 6):
            y = min(wave, key=lambda c: abs(c[0] - x))[1]
            p.circ(x + (3 if off in (7.0, 35.0) else 0), y + off, 1.45, p.fill_only(rib))


# ---------------------------------------------------------------- heart: round vessels
def _heart(p):
    """A heart from the front: the ventricles, the two atria, the aortic arch with its three branches, the
    pulmonary trunk and the vena cava, all as round tubes. Drawn large: the coronary arteries and cardiac veins
    in their grooves, bedded in fat. pose "colors": {"ventricles", "atria", "artery", "vein", "fat"}."""
    p.space(140, 150)
    red = p.part("ventricles", p.nat("#D8675C"))
    atria = p.part("atria", S.tone(red, -.05))
    art = p.part("artery", G._vessel_col(p, G._ART))
    vein = p.part("vein", G._vessel_col(p, G._VEIN))
    _tube(p, "M37,62 L37,10", 13, vein)                                   # superior vena cava
    for x0, x1 in ((70, 68), (83, 84), (96, 100)):                         # the arch's three branches
        _tube(p, f"M{x0},26 C{x0},18 {x1},12 {x1},5", 7, art)
    _tube(p, "M63,68 C62,46 62,22 86,20 C108,18 112,40 112,64", 16, art)   # the aortic arch
    _tube(p, "M86,72 C84,56 72,44 52,42", 14, vein)                        # the pulmonary trunk
    body = ("M40,54 C28,60 20,78 26,98 C32,120 54,138 76,146 C83,148 88,146 92,140 C112,118 126,94 122,72 "
            "C119,56 104,48 88,52 C74,46 54,46 40,54 Z")
    p.path(body, p.solid(red))
    _lit(p, "M34,70 C30,88 34,106 46,120 C40,100 42,82 54,66 C48,60 38,62 34,70 Z", red)
    if G._o_rich(p):
        _lit(p, "M92,140 C112,118 126,94 122,72 C126,96 116,120 98,140 C96,144 94,146 92,140 Z", red, -.05)
    p.ell(36, 68, 13, 15, p.solid(atria))                                  # right atrium
    p.ell(112, 66, 10, 11, p.solid(atria))                                 # left atrial appendage
    if not G._o_rich(p):
        _line(p, "M72,54 C76,84 80,116 84,143", red, .8)
        _line(p, "M77,88 C88,92 96,100 100,112 M75,74 C66,82 58,92 54,104", red, .55)
        return
    fat = p.part("fat", p.nat("#F2D49A") if p.natural else S.lighter(p.color, .5))
    # fat along the grooves, then the vessels in it: the anterior interventricular artery with its diagonal
    # branches and the great cardiac vein beside it; the right coronary artery round the right side
    if p.st.fill != "none":
        for i, (x, y) in enumerate(((71, 60), (77, 66), (73, 78), (79, 90), (76, 104), (82, 114), (79, 126), (85, 134),
                                    (52, 64), (45, 74), (42, 88), (46, 100), (41, 108), (50, 120), (58, 130))):
            p.out.append(f'<path d="{p.d(G._blob_path(x, y, 3.4 - (i % 3) * .5, k=i, n=6, amp=.9))}" fill="{fat}"/>')
    _tube(p, "M70,56 C74,84 78,116 82,140", 1.6, vein)
    art = S.tone(art, -.07, chroma=1.1)                                    # a deeper red than the muscle
    _tube(p, "M74,54 C78,84 82,116 86,143", 2.6, art)
    for d in ("M77,76 C86,82 94,92 100,104", "M79,98 C88,104 96,114 100,124", "M76,70 C70,78 64,86 60,96",
              "M80,112 C74,120 68,126 62,130"):
        _tube(p, d, 1.6, art)
    _tube(p, "M52,58 C42,74 40,96 48,114 C54,126 64,134 74,140", 2.4, art)
    for d in ("M44,84 C50,90 56,92 62,92", "M46,106 C52,110 58,112 64,112"):
        _tube(p, d, 1.4, art)


_replace("liver", _liver)
_replace("intestine", _gut)
_replace("er", _er)
_replace("heart", _heart)
G.PARTS["liver"] = {"right lobe": (.25, .45), "left lobe": (.78, .3), "gallbladder": (.49, .86)}
G.PARTS["intestine"] = {"colon": (.21, .5), "small": (.5, .5), "cecum": (.21, .86)}
G.PARTS["er"] = {"ribosome": (.5, .06), "lumen": (.5, .4)}
G.PARTS["heart"] = {"aorta": (.62, .12), "vena cava": (.26, .2), "atrium": (.26, .45), "ventricle": (.6, .72)}


# ---------------------------------------------------------------- person
def _person(p, female=False):
    """A person from the front: a round head clear of the shoulders, sloping shoulders, arms tapering to the
    hands with a gap at the side, legs tapering to the feet. Drawn large the figure is dressed: skin, hair, a top,
    trousers and shoes, each its own colour. pose "colors": {"body"} at icon size; {"skin", "hair", "top",
    "trousers", "shoes"} drawn large."""
    p.space(90, 200)
    cx = 45
    hip = 20.5 if female else 19
    waist = 14 if female else 16.5
    sh = .93 if female else 1.0                        # shoulders a little narrower in the female figure
    segs = [("L", (cx + 5, 40)),
            ("C", ((cx + 5, 44), (cx + 9 * sh, 46.5), (cx + 15 * sh, 47.5))),          # the neck into the shoulder
            ("C", ((cx + 25 * sh, 49), (cx + 30.5 * sh, 54), (cx + 31.5 * sh, 62))),
            ("C", ((cx + 33 * sh, 78), (cx + 35.5 * sh, 96), (cx + 36.5 * sh, 110))),   # the outer arm
            ("C", ((cx + 37.5 * sh, 118), (cx + 35.5 * sh, 124), (cx + 32 * sh, 124))),  # the hand
            ("C", ((cx + 28.5 * sh, 124), (cx + 27 * sh, 120), (cx + 27 * sh, 115))),
            ("C", ((cx + 26 * sh, 100), (cx + 24 * sh, 86), (cx + 22.5 * sh, 76))),     # the inner arm
            ("C", ((cx + 22 * sh, 72), (cx + 18.5, 71), (cx + 18.5, 76))),             # the armpit
            ("C", ((cx + 18, 86), (cx + waist, 92), (cx + waist, 100))),               # the waist
            ("C", ((cx + waist, 108), (cx + hip, 113), (cx + hip, 123))),              # the hip
            ("C", ((cx + hip, 150), (cx + 15.5, 172), (cx + 14, 186))),                # the outer leg
            ("C", ((cx + 14, 193), (cx + 12.5, 197), (cx + 8.5, 197))),                # the foot
            ("C", ((cx + 5, 197), (cx + 3.5, 194), (cx + 3.8, 188))),
            ("C", ((cx + 4, 170), (cx + 3.2, 145), (cx + 2.4, 128))),                  # the inner leg
            ("C", ((cx + 2, 124.5), (cx + 1, 123.5), (cx, 123.5)))]
    if not G._o_rich(p):
        body = p.part("body", p.color)
        if female:                                     # hair to the shoulders, behind the head
            hair = p.part("hair", S.tone(body, -.16) if p.st.fill != "none" else p.st.bg)
            p.path(f"M{cx - 15},22 C{cx - 18},-1 {cx + 18},-1 {cx + 15},22 L{cx + 16},34 C{cx + 16},39 {cx + 10},40 "
                   f"{cx + 8},37 L{cx - 8},37 C{cx - 10},40 {cx - 16},39 {cx - 16},34 Z", p.solid(hair))
        p.path(G._mirror((cx, 40), segs, cx), p.solid(body, kind="linear"))
        p.ell(cx, 19, 12.5, 15, p.solid(body))
        return
    own = G._own
    skin = p.part("skin", own(p, "#E9BC9E", .12))
    hair = p.part("hair", own(p, "#6E5443", -.2))
    top = p.part("top", own(p, "#86A8CC", 0))
    legs = p.part("trousers", own(p, "#5F6E86", -.14))
    shoes = p.part("shoes", own(p, "#786A62", -.24))
    if female:                                         # long hair, behind the head and shoulders
        p.path(f"M{cx - 15},22 C{cx - 18},-1 {cx + 18},-1 {cx + 15},22 L{cx + 16},38 C{cx + 16},44 {cx + 10},46 "
               f"{cx + 7},42 L{cx - 7},42 C{cx - 10},46 {cx - 16},44 {cx - 16},38 Z", p.solid(hair))
    p.path(G._mirror((cx, 40), segs, cx), p.solid(skin, kind="linear"))
    # the top, long-sleeved, down over the waist
    so, si = 36.2 * sh, 25.4 * sh                      # the sleeve's outer and inner edge at the cuff
    p.path(G._mirror((cx, 43.5), [
        ("L", (cx + 4.2, 43)), ("C", ((cx + 7, 46.5), (cx + 9 * sh, 46.6), (cx + 15 * sh, 47.2))),
        ("C", ((cx + 25.5 * sh, 48.6), (cx + 31.3 * sh, 53.6), (cx + 32.3 * sh, 62))),
        ("C", ((cx + 33.6 * sh, 76), (cx + so - .6, 92), (cx + so, 104))), ("L", (cx + si, 105)),
        ("C", ((cx + 24.3 * sh, 92), (cx + 23.2 * sh, 84), (cx + 22 * sh, 77))),
        ("C", ((cx + 21.6 * sh, 73), (cx + 18.6, 72.4), (cx + 18.4, 77))),
        ("C", ((cx + 18, 86), (cx + waist + .6, 92), (cx + waist + .8, 104))), ("L", (cx, 106))], cx), p.solid(top))
    _line(p, f"M{cx + 18.4},80 C{cx + 17.6},88 {cx + waist + .6},94 {cx + waist + .6},100", top, .45)
    # trousers to the ankles, shoes
    p.path(G._mirror((cx, 103), [
        ("L", (cx + waist + .6, 103)), ("C", ((cx + waist + .8, 110), (cx + hip + .6, 114), (cx + hip + .6, 123))),
        ("C", ((cx + hip + .6, 150), (cx + 16.1, 172), (cx + 14.5, 184.5))), ("L", (cx + 3.4, 184.5)),
        ("C", ((cx + 3.8, 170), (cx + 3, 145), (cx + 2.2, 128))),
        ("C", ((cx + 1.8, 125.5), (cx + 1, 125), (cx, 125)))], cx), p.solid(legs))
    _line(p, f"M{cx + 9},132 L{cx + 8.6},182 M{cx - 9},132 L{cx - 8.6},182", legs, .4)
    for m in (1, -1):
        p.path(f"M{cx + m * 3.2},184 L{cx + m * 14.8},184 C{cx + m * 15.6},190 {cx + m * 15.4},196 {cx + m * 12},198 "
               f"L{cx + m * 5},198 C{cx + m * 2.6},197 {cx + m * 2.4},190 {cx + m * 3.2},184 Z", p.solid(shoes))
    p.ell(cx, 19, 12.5, 15, p.solid(skin))
    _lit(p, f"M{cx - 9},12 C{cx - 7},7 {cx - 3},5 {cx + 1},5 C{cx - 4},8 {cx - 7},12 {cx - 8},18 Z", skin)
    if female:                                         # a fringe over the forehead
        p.path(f"M{cx - 13},20 C{cx - 14},4 {cx + 14},4 {cx + 13},20 C{cx + 8},12 {cx - 2},10 {cx - 13},20 Z",
               p.solid(hair))
    else:                                              # short hair
        p.path(f"M{cx - 12.8},19 C{cx - 14},2 {cx + 14},2 {cx + 12.8},19 C{cx + 11},11 {cx + 6},8 {cx},8.5 "
               f"C{cx - 6},8 {cx - 11},11 {cx - 12.8},19 Z", p.solid(hair))


# ---------------------------------------------------------------- red blood cell
def _rbc(p):
    """A red blood cell: a disc (part "membrane") with its paler, dished centre (part "cytoplasm"); drawn large,
    the biconcave shape in flat tones: the lit upper rim, the shadow inside the dish."""
    col = p.part("membrane", p.color)
    p.ell(50, 50, 48, 44, p.solid(col))
    if p.st.fill == "none":
        p.ell(50, 52, 24, 19, p.solid(p.st.bg))
        return
    dish = p.part("cytoplasm", S.tone(col, .09, chroma=.85))
    if p.rich:
        rim = p.d("M12,44 C14,22 36,10 58,11 C78,12 92,26 90,40 C84,26 68,18 50,18 C32,18 16,28 12,44 Z")
        p.out.append(f'<path d="{rim}" fill="{S.tone(col, .045, chroma=.95)}"/>')
    p.out.append(f'<path d="{p.d(_ep(50, 51, 27, 21))}" fill="{dish}"/>')
    if p.rich:
        shadow = p.d("M25,48 C27,36 38,30 50,30 C64,30 74,38 75,48 C70,40 60,36 50,36 C38,36 29,41 25,48 Z")
        p.out.append(f'<path d="{shadow}" fill="{S.tone(dish, -.05, chroma=1.05)}"/>')
    p.stroke("M30,60 C38,72 62,72 72,60", _edge(p, col), w=G._thin(p, .6))


# ---------------------------------------------------------------- plasmid
def _plasmid(p):
    """A plasmid: a thick ring carrying its parts as coloured arcs, the gene with an arrowhead along the ring.
    Drawn large it carries a vector's usual parts as well: the promoter before the insert, a resistance gene
    running the other way and the origin. pose "arc": a colour for the gene arc; "arc_span": its degrees;
    "arrow": false: no head; "parts": [colours] for further arcs (a promoter, an origin, a resistance gene);
    "colors": {"backbone", "insert", "promoter", "resistance", "ori"}."""
    k = min(p.w, p.h) / 100
    cx, cy, r = p.X(50), p.Y(50), 36 * k
    band = 9 * k
    line = p.st.fill == "none"
    ring = p.st.bg if line else p.part("backbone", p.st.color("neutral") if p.st.outline == "ink" else
                                       S.tone(p.color, .1, chroma=.6))
    edge = _edge(p, ring if not line else p.st.ink)
    sw = max(p.st.stroke, .35)
    p.out.append(f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{r:.2f}" fill="none" stroke="{edge}" '
                 f'stroke-width="{band + 2 * sw:.2f}"/>')
    p.out.append(f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{r:.2f}" fill="none" stroke="{ring}" '
                 f'stroke-width="{band:.2f}"/>')
    own = p.color if not p.natural else p.st.color("accent")   # an element given a colour draws its gene in it
    gene = G._pose_col(p, "arc", own) if p.p.get("arc") else p.part("insert", own)
    if line:
        gene = p.st.ink
    span = p.p.get("arc_span")
    span = max(20, min(300, span)) if isinstance(span, (int, float)) and not isinstance(span, bool) else 110

    def arc(a0, a1, col, head=False, back=False):
        """An arc from a0 to a1 degrees; head: an arrowhead at its end (at its start when back)."""
        a0r, a1r = math.radians(a0), math.radians(a1)
        s0 = a0 + (13 if head and back else 0)
        s1 = a1 - (13 if head and not back else 0)
        x0, y0 = cx + r * math.cos(math.radians(s0)), cy + r * math.sin(math.radians(s0))
        x1, y1 = cx + r * math.cos(math.radians(s1)), cy + r * math.sin(math.radians(s1))
        big = 1 if s1 - s0 > 180 else 0
        p.out.append(f'<path d="M{x0:.2f},{y0:.2f} A{r:.2f},{r:.2f} 0 {big} 1 {x1:.2f},{y1:.2f}" fill="none" '
                     f'stroke="{col}" stroke-width="{band:.2f}"/>')
        if head:                                       # an arrowhead the band's own width, along the ring
            at, tip_a = (math.radians(s0), a0r) if back else (math.radians(s1), a1r)
            ro, ri = r + band * .95, r - band * .95
            tip = (cx + r * math.cos(tip_a), cy + r * math.sin(tip_a))
            p.out.append(f'<path d="M{cx + ro * math.cos(at):.2f},{cy + ro * math.sin(at):.2f} L{tip[0]:.2f},'
                         f'{tip[1]:.2f} L{cx + ri * math.cos(at):.2f},{cy + ri * math.sin(at):.2f} Z" fill="{col}"/>')

    a0 = -110
    arc(a0, a0 + span, gene, head=G._on(p.p.get("arrow", True)))
    parts = p.p.get("parts")
    cols = G._pose_colors(p, "parts", [p.st.color("highlight"), p.st.color("accent_2")]) if parts else []
    at = a0 + span + 22
    for c in cols[:4]:
        arc(at, at + 34, c)
        at += 52
    if p.rich and not parts and not line and span <= 150:
        pro = p.part("promoter", G._tn(p, gene, -.16))
        arc(a0 - 16, a0 - 3, pro)
        res = p.part("resistance", S.tone(p.st.color("accent_2"), .04, chroma=.85))
        arc(a0 + span + 40, a0 + span + 120, res, head=True, back=True)
        ori = p.part("ori", S.tone(p.st.color("highlight"), -.02, chroma=.9))
        arc(a0 + span + 140, a0 + span + 172, ori)
        tick = _edge(p, ring)
        for t in (a0 - 16, a0 - 3, a0 + span + 40, a0 + span + 120, a0 + span + 140, a0 + span + 172):
            tr = math.radians(t)
            p.out.append(f'<path d="M{cx + (r - band * .5) * math.cos(tr):.2f},{cy + (r - band * .5) * math.sin(tr):.2f}'
                         f' L{cx + (r + band * .5) * math.cos(tr):.2f},{cy + (r + band * .5) * math.sin(tr):.2f}" '
                         f'fill="none" stroke="{tick}" stroke-width="{max(.3, sw * .6):.2f}"/>')


_replace("human", _person)
_replace("human_female", lambda p: _person(p, True))
_replace("rbc", _rbc)
_replace("plasmid", _plasmid)
