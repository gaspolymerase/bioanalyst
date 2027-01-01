"""Animals drawn with care: one animal in the views an experiment needs.

The mouse here is drawn flat, the way the best journal figures draw it: a few flat parts (fur, bare skin, the
inside of the ear, the belly, the eye), each outlined in a darker tone of its own colour, no gloss. Every part can be
recoloured on its own with pose {"colors": {"fur": ..., "skin": ..., "ear": ..., "belly": ..., "eye": ...}}, and
pose {"view": ...} picks the view:

    side      walking, seen from the side (the default)
    top       seen from above, lying flat (dorsal view: surgery, injection sites, tracking)
    supine    on its back, belly up, limbs out (intraperitoneal injection, abdominal surgery)
    rear      sitting up on its hind legs (rearing, grooming)
    curl      curled up asleep

All views face right, so {"facing": "left"} turns any of them round. Each view keeps its own proportions inside the
box it is given. Scenes made of a mouse and a piece of equipment (head fixation, a stereotaxic frame, a wheel) are
their own elements, built from these views.

This module adds to the element registry in glyphs; glyphs imports it at the end.
"""

import math

from . import glyphs as G
from . import styles as S

_HAIR = .2                  # pt: the thinnest line drawn (poolcheck's HAIR is .18)


# ---------------------------------------------------------------- path helpers (absolute M, L, C, Z only)
def _ep(cx, cy, rx, ry):
    """An ellipse as four cubic arcs, so it can be moved, turned and mirrored like any other path."""
    k = .5523
    return (f"M{cx + rx:.1f},{cy:.1f} C{cx + rx:.1f},{cy + ry * k:.1f} {cx + rx * k:.1f},{cy + ry:.1f} "
            f"{cx:.1f},{cy + ry:.1f} "
            f"C{cx - rx * k:.1f},{cy + ry:.1f} {cx - rx:.1f},{cy + ry * k:.1f} {cx - rx:.1f},{cy:.1f} "
            f"C{cx - rx:.1f},{cy - ry * k:.1f} {cx - rx * k:.1f},{cy - ry:.1f} {cx:.1f},{cy - ry:.1f} "
            f"C{cx + rx * k:.1f},{cy - ry:.1f} {cx + rx:.1f},{cy - ry * k:.1f} {cx + rx:.1f},{cy:.1f} Z")


def _map(path, fn):
    """The path with every point (x, y) replaced by fn(x, y)."""
    out = []
    for cmd, args in G._CMD.findall(path):
        nums = [float(n) for n in G._NUM.findall(args)]
        pts = [fn(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]
        out.append(cmd.upper() + " ".join(f"{x:.1f},{y:.1f}" for x, y in pts))
    return " ".join(out)


def _turn(shapes, H=240):
    """Shapes drawn upright (head at the top of a box H tall) turned to lie head right."""
    return [(k, part, _map(d, lambda x, y: (H - y, x)), *rest) for k, part, d, *rest in shapes]


# ---------------------------------------------------------------- the mouse
# Each view: (design width, design height, shapes). A shape is (kind, part, path[, width]):
#   fill  a closed shape in the part's colour, outlined in a darker tone of it
#   tube  a round-ended band (a tail), width in design units
#   patch a flat area with no outline (the paler belly)
#   line  an open line in the darker tone of the part (a haunch, a fold)
#   hair  a thin line (whiskers)
#   dot   a flat spot with no outline (an eye, its glint)
_SIDE = [
    ("tube", "tail", "M46,100 C30,110 26,126 46,128 C68,130 78,118 104,126", 2.6),
    ("fill", "skin", "M98,112 C96,120 100,124 106,124 L116,124 C120,124 120,119 116,118 L108,114 Z"),
    ("fill", "fur", "M214,90 C206,82 192,70 176,64 C164,60 152,55 140,49 C124,41 108,38 92,40 C64,43 42,63 40,87 "
                    "C39,99 46,107 56,111 C78,119 120,119 148,113 C164,110 178,104 196,99 C204,97 212,95 214,90 Z"),
    ("back", "back", "M170,62 C160,57 150,52 140,49 C124,41 108,38 92,40 C64,43 42,63 40,87 C40,92 41,96 43,99 "
                     "C46,74 68,56 96,55 C120,54 146,60 166,70 Z"),
    ("line", "fur", "M58,104 C56,84 72,70 92,74 C104,77 110,90 106,104"),
    ("fill", "skin", "M84,112 C82,121 86,126 94,126 L110,126 C115,126 115,120 110,119 L98,114 Z"),
    ("fill", "skin", "M150,110 C150,117 153,120 158,120 L168,120 C171,120 171,116 168,115 L160,111 Z"),
    ("fill", "earfur", "M150,58 C142,44 148,30 162,30 C176,30 181,44 175,54 C170,62 156,64 150,58 Z"),
    ("fill", "ear", "M154,55 C149,46 153,36 162,36 C171,36 174,45 170,52 C166,58 158,59 154,55 Z"),
    ("dot", "eye", _ep(188, 76, 3.8, 3.8)), ("dot", "glint", _ep(189.3, 74.7, 1.2, 1.2)),
    ("fill", "skin", _ep(212.5, 91, 2.8, 2.8)),
    ("hair", "whisker", "M203,92 L224,87 M203,94 L225,95 M202,96 L221,101"),
]

_TOP = _turn([
    ("tube", "tail", "M70,188 C70,206 58,212 62,224 C66,234 78,232 80,224", 2.6),
    ("fill", "skin", _ep(39, 166, 5.5, 8)), ("fill", "skin", _ep(101, 166, 5.5, 8)),
    ("fill", "skin", _ep(44, 84, 5, 6)), ("fill", "skin", _ep(96, 84, 5, 6)),
    ("fill", "fur", "M70,16 C76,16 80,26 83,38 C86,48 86,56 84,62 C96,72 104,98 104,130 C104,164 90,188 70,190 "
                    "C50,188 36,164 36,130 C36,98 44,72 56,62 C54,56 54,48 57,38 C60,26 64,16 70,16 Z"),
    ("back", "back", "M70,72 C84,74 94,98 94,130 C94,160 84,178 70,180 C56,178 46,160 46,130 C46,98 56,74 70,72 Z"),
    ("line", "fur", "M57,66 C64,70 76,70 83,66"),
    ("fill", "earfur", "M57,60 C45,64 37,58 37,50 C37,42 47,38 55,44 C59,48 61,56 57,60 Z"),
    ("fill", "earfur", "M83,60 C95,64 103,58 103,50 C103,42 93,38 85,44 C81,48 79,56 83,60 Z"),
    ("fill", "ear", "M56,57 C48,59 42,55 42,50 C42,45 48,43 53,46 C56,49 58,53 56,57 Z"),
    ("fill", "ear", "M84,57 C92,59 98,55 98,50 C98,45 92,43 87,46 C84,49 82,53 84,57 Z"),
    ("dot", "eye", _ep(62.5, 36, 2.3, 2.3)), ("dot", "eye", _ep(77.5, 36, 2.3, 2.3)),
    ("fill", "skin", _ep(70, 17.5, 2.4, 2.4)),
    ("hair", "whisker", "M64,21 L48,16 M64,23 L48,25 M76,21 L92,16 M76,23 L92,25"),
])

_SUPINE = _turn([
    ("tube", "tail", "M80,192 C80,208 92,216 88,228", 2.6),
    ("fill", "fur", "M62,80 C52,82 42,78 36,68 C33,62 40,58 44,63 C48,70 56,72 64,70 Z"),
    ("fill", "fur", "M98,80 C108,82 118,78 124,68 C127,62 120,58 116,63 C112,70 104,72 96,70 Z"),
    ("fill", "fur", "M52,154 C40,158 30,168 26,182 C24,190 32,192 35,186 C38,176 46,170 56,168 Z"),
    ("fill", "fur", "M108,154 C120,158 130,168 134,182 C136,190 128,192 125,186 C122,176 114,170 104,168 Z"),
    ("fill", "skin", _ep(37, 62, 4.5, 5.5)), ("fill", "skin", _ep(123, 62, 4.5, 5.5)),
    ("fill", "skin", _ep(29, 190, 5.5, 8)), ("fill", "skin", _ep(131, 190, 5.5, 8)),
    ("fill", "fur", "M80,22 C88,22 93,32 95,42 C98,50 98,56 96,60 C110,70 118,96 118,128 C118,166 104,192 80,194 "
                    "C56,192 42,166 42,128 C42,96 50,70 64,60 C62,56 62,50 65,42 C67,32 72,22 80,22 Z"),
    ("patch", "belly", "M80,70 C96,74 106,98 106,128 C106,160 96,180 80,182 C64,180 54,160 54,128 "
                       "C54,98 64,74 80,70 Z"),
    ("line", "fur", "M67,62 C75,66 85,66 93,62"),
    ("fill", "earfur", "M65,52 C56,54 50,48 52,42 C54,36 62,36 65,42 Z"),
    ("fill", "earfur", "M95,52 C104,54 110,48 108,42 C106,36 98,36 95,42 Z"),
    ("fill", "skin", _ep(80, 23.5, 2.4, 2.4)),
    ("hair", "whisker", "M74,28 L58,24 M74,30 L58,33 M86,28 L102,24 M86,30 L102,33"),
], H=240)

_REAR = [
    ("tube", "tail", "M56,180 C40,188 24,186 12,196", 2.6),
    ("fill", "fur", "M122,52 C116,40 104,32 92,32 C80,32 72,42 70,54 C64,80 52,110 48,140 C44,168 54,188 76,188 "
                    "C96,188 106,174 106,150 C106,124 100,100 100,86 C102,76 108,68 114,62 C118,58 122,56 122,52 Z"),
    ("line", "fur", "M56,172 C58,150 78,144 92,160"),
    ("fill", "skin", "M70,184 C64,192 68,197 76,197 L100,197 C105,197 105,190 98,188 L86,186 Z"),
    ("fill", "fur", "M98,90 C106,94 111,102 111,109 C111,114 105,114 104,110 C102,104 98,100 93,98 Z"),
    ("fill", "skin", _ep(107.5, 112, 4, 3)),
    ("fill", "earfur", "M80,46 C68,46 62,34 68,26 C74,18 86,22 88,32 C89,40 86,46 80,46 Z"),
    ("fill", "ear", "M80,42 C72,42 68,34 72,29 C76,24 84,26 85,33 C86,38 84,42 80,42 Z"),
    ("dot", "eye", _ep(104, 46, 3.4, 3.4)), ("dot", "glint", _ep(105.1, 45, 1.1, 1.1)),
    ("fill", "skin", _ep(121, 52.5, 2.4, 2.4)),
    ("hair", "whisker", "M114,55 L131,50 M114,57 L132,59"),
]

_CURL = [
    ("tube", "tail", "M32,98 C52,118 110,120 138,110 C148,106 152,102 148,100", 2.6),
    ("fill", "fur", "M150,82 C152,46 124,22 88,22 C52,22 26,46 26,74 C26,98 48,110 82,110 C106,110 124,106 140,100 Z"),
    ("line", "fur", "M44,96 C40,78 54,64 72,68"),
    ("fill", "fur", _ep(136, 88, 21, 15)),
    ("fill", "skin", _ep(155.5, 92, 2.3, 2.3)),
    ("line", "eye", "M135,85 C137.5,83 140.5,83 143,85"),
    ("fill", "earfur", "M120,78 C114,70 116,60 124,58 C132,56 136,64 133,72 C131,77 124,81 120,78 Z"),
    ("fill", "ear", "M122,75 C118,69 120,62 125,61 C130,60 132,66 130,71 C128,75 124,77 122,75 Z"),
    ("fill", "skin", _ep(146, 103, 5, 3)),
]

def _bbox_centre(d):
    nums = [float(n) for n in G._NUM.findall(d)]
    xs, ys = nums[0::2], nums[1::2]
    return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2


def _ratify(shapes, uw, long_axis="x", stretch=1.2):
    """A rat from a mouse view: the body drawn longer along its length, the ears and eyes smaller, the tail
    thicker. long_axis is "x" for views lying head right and "y" for an upright one."""
    out = []
    for kind, part, d, *rest in shapes:
        if long_axis == "x":
            d = _map(d, lambda x, y: (x * stretch, y))
        else:
            d = _map(d, lambda x, y: (x, y * stretch))
        if part in ("earfur", "ear", "eye", "glint"):
            cx, cy = _bbox_centre(d)
            k = .72 if part in ("earfur", "ear") else .85
            d = _map(d, lambda x, y: (cx + (x - cx) * k, cy + (y - cy) * k))
        if kind == "tube":
            rest = [rest[0] * 1.6]
        out.append((kind, part, d, *rest))
    return out


MOUSE_VIEWS = {"side": (240, 140, _SIDE), "top": (240, 140, _TOP), "supine": (240, 160, _SUPINE),
               "rear": (140, 200, _REAR), "curl": (180, 130, _CURL)}
RAT_VIEWS = {"side": (288, 140, _ratify(_SIDE, 240)), "top": (288, 140, _ratify(_TOP, 240)),
             "supine": (288, 160, _ratify(_SUPINE, 240)), "rear": (140, 240, _ratify(_REAR, 140, "y")),
             "curl": (216, 130, _ratify(_CURL, 180))}
_VIEW_ALIASES = {"lateral": "side", "walking": "side", "profile": "side", "dorsal": "top", "above": "top",
                 "prone": "top", "overhead": "top", "back": "supine", "ventral": "supine", "belly": "supine",
                 "belly up": "supine", "on its back": "supine", "rearing": "rear", "upright": "rear",
                 "sitting": "rear", "standing": "rear", "grooming": "rear", "sleeping": "curl", "asleep": "curl",
                 "curled": "curl", "huddled": "curl", "resting": "curl"}
# where things are in each view, as fractions of its box: for labels and arrows that point at a part
MOUSE_PARTS = {
    "side": {"head": (.80, .52), "nose": (.89, .65), "ear": (.68, .31), "eye": (.78, .54), "back": (.42, .3),
             "belly": (.45, .8), "flank": (.42, .58), "tail": (.18, .9), "hind leg": (.38, .86),
             "fore leg": (.66, .83), "brain": (.74, .48), "skull": (.74, .45)},
    "top": {"head": (.80, .5), "nose": (.93, .5), "ear": (.72, .27), "back": (.42, .5), "flank": (.42, .26),
            "tail": (.12, .5), "brain": (.76, .5), "skull": (.76, .5)},
    "supine": {"head": (.84, .5), "nose": (.91, .5), "belly": (.45, .5), "abdomen": (.42, .5),
               "chest": (.62, .5), "tail": (.10, .5), "fore leg": (.74, .15), "hind leg": (.22, .15)},
    "rear": {"head": (.7, .2), "nose": (.86, .26), "ear": (.56, .17), "belly": (.62, .62), "back": (.38, .5),
             "tail": (.18, .95), "fore leg": (.76, .52)},
    "curl": {"head": (.76, .68), "nose": (.86, .71), "ear": (.69, .53), "back": (.45, .25), "tail": (.4, .88)},
}


def mouse_view(params):
    """The view a pose asks for: one of MOUSE_VIEWS, side by default."""
    v = str((params or {}).get("view") or "side").strip().lower().replace("_", " ").replace("-", " ")
    v = _VIEW_ALIASES.get(v, v)
    return v if v in MOUSE_VIEWS else "side"


def _fit_view(p, uw, uh):
    """Draw in a uw x uh space kept in proportion and centred in the element's box."""
    k = min(p.w / uw, p.h / uh)
    w, h = uw * k, uh * k
    p.x0, p.y0 = p.x0 + (p.w - w) / 2, p.y0 + (p.h - h) / 2
    p.w, p.h = w, h
    p.space(uw, uh)


def _edge(p, c):
    """The outline colour of a part of colour c, as the style draws outlines."""
    st = p.st
    if st.fill == "none" or st.outline == "ink":
        return st.edge or st.ink
    if st.outline == "tone":
        return S.edge_tone(c)
    return S.darker(c, .38)


def _mouse_colors(p):
    line = p.st.fill == "none"
    fur = p.part("fur", p.color)
    skin = p.part("skin", G._pink(p))
    back = G._liv_back(p)
    dark_eye = "#2A2523" if S.luminance(p.st.bg) > .4 else "#15110F"
    return {
        "fur": fur, "skin": skin, "ear": p.part("ear", S.tone(skin, -.07, chroma=1.2)),
        "belly": p.part("belly", S.tone(fur, .07, chroma=.7)),
        "tail": p.part("tail", skin), "earfur": fur,
        "eye": p.part("eye", p.st.ink if line else dark_eye), "glint": "#FFFFFF",
        "whisker": S.tone(fur, -.12) if not line else p.st.muted, "back": p.part("back", back) if back else None,
    }


def draw_mouse(p, view=None, animal="mouse"):
    """The mouse (or the rat) in a view, flat in every style (no gradient, no gloss)."""
    was = p.doc.flat
    p.doc.flat = True
    try:
        _draw_mouse(p, view, animal)
    finally:
        p.doc.flat = was


def _draw_mouse(p, view=None, animal="mouse"):
    view = view or mouse_view(p.p)
    uw, uh, shapes = (RAT_VIEWS if animal == "rat" else MOUSE_VIEWS)[view]
    _fit_view(p, uw, uh)
    p = G._liv_facing(p)
    cols = _mouse_colors(p)
    line = p.st.fill == "none"
    k = min(p.w / uw, p.h / uh)
    sw = max(p.st.stroke, .35) if p.st.stroke else .5
    for kind, part, d, *rest in shapes:
        c = cols.get(part)
        if part == "tail" and p.p.get("tail") is False:
            continue
        if kind == "back":
            if c and not line:
                p.out.append(f'<path d="{p.d(d)}" fill="{c}"/>')
            continue
        if kind == "fill":
            p.path(d, p.solid(c))
        elif kind == "patch":
            if not line:
                p.out.append(f'<path d="{p.d(d)}" fill="{c}"/>')
        elif kind == "tube":
            w = rest[0] * k
            if cols["back"] and not line:
                c = cols["back"]
            if w < _HAIR:                              # a tail too thin for a fill inside its outline: one line
                p.stroke(d, _edge(p, c), w=max(w + sw, _HAIR))
                continue
            p.stroke(d, _edge(p, c), w=w + 2 * sw)
            p.stroke(d, p.st.bg if line else c, w=w)
        elif kind == "line":
            p.stroke(d, _edge(p, c), w=max(.3, sw * .9))
        elif kind == "hair":
            p.stroke(d, c, w=max(.25, sw * .55))
        elif kind == "dot":
            if part == "glint" and (line or k * 3.8 < .9):
                continue                               # no glint in line drawings or on a tiny eye
            p.out.append(f'<path d="{p.d(d)}" fill="{c}"/>')
    if view == "side" and p.p.get("organ"):
        r = 1.2 if animal == "rat" else 1.0
        G._rodent_organ(p, (58 * r, 50, 160 * r, 112), (156 * r, 58, 204 * r, 94))


def _mouse_glyph(p):
    if p.p and G._a7_rodent_flat(p):                # pose {"style": "flat"}: a two-tone silhouette
        return
    draw_mouse(p)


def mouse_parts(params, box=(48, 26), views=None):
    """Part positions, as fractions of an element's box (its default size unless given), for the view a pose
    asks for, mirrored when it faces left."""
    params = params or {}
    uw, uh, _ = (views or MOUSE_VIEWS)[mouse_view(params)]
    k = min(box[0] / uw, box[1] / uh)
    sx, sy = uw * k / box[0], uh * k / box[1]
    left = G._liv_faces_left(params)
    out = {}
    for name, (x, y) in MOUSE_PARTS[mouse_view(params)].items():
        x = 1 - x if left else x
        out[name] = (round(.5 + (x - .5) * sx, 3), round(.5 + (y - .5) * sy, 3))
    return out


def _rat_glyph(p):
    if p.p and G._a7_rodent_flat(p):
        return
    draw_mouse(p, animal="rat")


G.GLYPHS["mouse"].draw = _mouse_glyph
G.GLYPHS["rat"].draw = _rat_glyph
_old_posed = G._POSED_PARTS.get("mouse")
G._POSED_PARTS["mouse"] = lambda q: {**(_old_posed(q) if _old_posed else {}),
                                     **({} if G._a7_is_flat(q) else mouse_parts(q))}
G.PARTS["mouse"] = {**G.PARTS.get("mouse", {}), **mouse_parts({})}
_old_rat = G._POSED_PARTS.get("rat")
G._POSED_PARTS["rat"] = lambda q: {**(_old_rat(q) if _old_rat else {}),
                                   **({} if G._a7_is_flat(q) else mouse_parts(q, (58, 26), RAT_VIEWS))}
G.PARTS["rat"] = {**G.PARTS.get("rat", {}), **mouse_parts({}, (58, 26), RAT_VIEWS)}


# ---------------------------------------------------------------- scenes: a mouse and the equipment around it
# Each scene is drawn in its own design space; the mouse in it is one of the views above, placed in a sub-box, so
# it takes the same part colours (pose "colors") as the mouse element. The equipment is flat grey steel, the
# liquids take pose "liquid" (a colour or role), and "tool" or "route" pick what is done to the animal.
def _rr(x, y, w, h, r=0):
    """A rounded rectangle path."""
    r = max(0, min(r, w / 2, h / 2))
    if not r:
        return f"M{x:.1f},{y:.1f} L{x + w:.1f},{y:.1f} L{x + w:.1f},{y + h:.1f} L{x:.1f},{y + h:.1f} Z"
    k = r * .45
    return (f"M{x + r:.1f},{y:.1f} L{x + w - r:.1f},{y:.1f} C{x + w - k:.1f},{y:.1f} {x + w:.1f},{y + k:.1f} "
            f"{x + w:.1f},{y + r:.1f} L{x + w:.1f},{y + h - r:.1f} C{x + w:.1f},{y + h - k:.1f} {x + w - k:.1f},"
            f"{y + h:.1f} {x + w - r:.1f},{y + h:.1f} L{x + r:.1f},{y + h:.1f} C{x + k:.1f},{y + h:.1f} {x:.1f},"
            f"{y + h - k:.1f} {x:.1f},{y + h - r:.1f} L{x:.1f},{y + r:.1f} C{x:.1f},{y + k:.1f} {x + k:.1f},{y:.1f} "
            f"{x + r:.1f},{y:.1f} Z")


class _Scene:
    """Drawing helpers for a scene: flat shapes outlined in their own darker tone, lines in design units."""

    def __init__(self, p, uw, uh):
        _fit_view(p, uw, uh)
        self.p, self.st = p, p.st
        self.line_only = p.st.fill == "none"
        self.k = min(p.w / uw, p.h / uh)
        self.sw = max(p.st.stroke, .35) if p.st.stroke else .5
        eq = p.st.color("equipment")
        self.steel = p.part("frame", S.tone(eq, -.05) if S.luminance(p.st.bg) > .4 else S.tone(eq, -.25))
        self.dark = p.part("metal", S.tone(self.steel, -.22))
        self.pale = p.part("surface", S.tone(self.steel, .1, chroma=.6))
        self.liquid = G._pc(p, "liquid", "liquid") if p.p.get("liquid") else p.st.color("liquid")
        self.water = p.part("water", p.st.color("liquid"))

    def fill(self, d, c, outline=True):
        if outline:
            self.p.path(d, self.p.solid(c))
        elif not self.line_only:
            self.p.out.append(f'<path d="{self.p.d(d)}" fill="{c}"/>')

    def line(self, d, c=None, w=1.0, dash=None):
        self.p.stroke(d, c or _edge(self.p, self.steel), w=max(.25, w * self.k), dash=dash)      # never a hairline

    def edge(self, c):
        return _edge(self.p, c)

    def rod(self, d, c, w):
        """A round-ended bar w units thick, outlined (too thin to hold a fill inside its outline, it is one line
        in its own colour)."""
        if w * self.k < _HAIR:
            self.p.stroke(d, self.edge(c), w=max(w * self.k + self.sw, _HAIR))
            return
        self.p.stroke(d, self.edge(c), w=w * self.k + 2 * self.sw)
        self.p.stroke(d, self.st.bg if self.line_only else c, w=w * self.k)

    def mouse(self, x, y, w, h, view="side", rotate=0, extra=None):
        """The mouse in view, fitted into the design box (x, y, w, h) of the scene, turned by rotate degrees."""
        p = self.p
        params = {"view": view}
        for key in ("colors", "back", "organ", "organ_color", "cutaway", "facing"):
            if key in p.p:
                params[key] = p.p[key]
        params.update(extra or {})
        q = G.Pen(p.doc, p.X(x), p.Y(y), p.sx(w), p.sy(h), p.st.color("organism"), params)
        draw_mouse(q, view)
        body = q.svg()
        if rotate:
            cx, cy = p.X(x + w / 2), p.Y(y + h / 2)
            body = f'<g transform="rotate({rotate:.1f} {cx:.2f} {cy:.2f})">{body}</g>'
        p.out.append(body)
        uw, uh, _ = MOUSE_VIEWS[view]
        kk = min(w / uw, h / uh)
        ox, oy = x + (w - uw * kk) / 2, y + (h - uh * kk) / 2
        cx, cy = x + w / 2, y + h / 2
        ca, sa = math.cos(math.radians(rotate)), math.sin(math.radians(rotate))

        def at(u, v):                                     # a point of the mouse's design -> the scene
            px, py = ox + u * kk - cx, oy + v * kk - cy
            return cx + px * ca - py * sa, cy + px * sa + py * ca
        return at

    def standing(self, x, w, foot, view="side", **kw):
        """The mouse w units long with its feet on the line y = foot."""
        uw, uh, _ = MOUSE_VIEWS[view]
        k = w / uw
        return self.mouse(x, foot - 126 * k, w, uh * k, view, **kw)

    def syringe(self, tip, ang, length, liquid=None):
        """A syringe whose needle tip is at tip, pointing along ang degrees (0 = to the right), length units."""
        s = length / 80
        ca, sa = math.cos(math.radians(ang)), math.sin(math.radians(ang))

        def tr(d):
            return _map(d, lambda u, v: (tip[0] + (u * ca - v * sa) * s, tip[1] + (u * sa + v * ca) * s))
        self.line(tr("M0,0 L-20,0"), self.edge(self.steel), w=1.1 * s)
        self.fill(tr(_rr(-24, -2.2, 4.5, 4.4, 1)), self.steel)
        self.fill(tr(_rr(-62, -6.5, 39, 13, 1.5)), self.pale)
        self.fill(tr(_rr(-47, -5.3, 23, 10.6, 1)), liquid or self.liquid, outline=False)
        self.fill(tr(_rr(-50, -5.3, 3.5, 10.6, .8)), self.dark, outline=False)
        self.fill(tr(_rr(-64, -10, 2.5, 20, 1)), self.steel)
        self.fill(tr(_rr(-77, -1.6, 27, 3.2, 1)), self.steel)
        self.fill(tr(_rr(-80, -7, 3, 14, 1)), self.steel)


# parts of the flat scenes, as the 3D mouse names them
_TOON_PARTS = {"fur": ("body",), "skin": ("paw", "nose", "tail"), "ear": ("ear",), "tail": ("tail",),
               "eye": ("eye",), "belly": ("belly",), "frame": ("frame", "holder", "rod"), "metal": ("needle",),
               "water": ("water",), "liquid": ("liquid",), "wheel": ("wheel",), "rod": ("rod",), "floor": ("floor",),
               "wall": ("wall",), "track": ("track",), "tape": ("tape",), "platform": ("platform",), "ball": ("ball",),
               "pad": ("pad",), "object": ("object",), "site": ("target",), "ferrule": ("implant",),
               "cable": ("fiber",), "probe": ("probe",), "belt": ("frame",), "pipette": ("pipette",)}


_TOON_SCENE_PARTS = {"head_fixed": ("frame", "ball", "wheel", "water"), "stereotaxic": ("frame", "pad", "liquid",
                                                                                      "site", "metal"),
                     "ip_injection": ("liquid", "metal", "site"), "tail_vein": ("liquid", "metal", "frame"),
                     "gavage": ("liquid", "metal"), "running_wheel": ("wheel", "frame"),
                     "sc_injection": ("liquid", "metal", "site", "floor"), "im_injection": ("liquid", "metal", "site"),
                     "retro_orbital": ("liquid", "metal", "site", "pad", "floor"), "intranasal": ("liquid", "pipette"),
                     "open_field": ("floor", "wall", "track", "object"), "water_maze": ("water", "platform", "track"),
                     "rotarod": ("rod", "frame"), "tail_suspension": ("tape", "frame", "floor")}


def _toon(p, scene, **opts):
    """Draw the scene as the 3D mouse in it (toonart's mouse_3d) when the element is drawn large (Pen.rich) and the
    toon renderer is available; False when the flat drawing is wanted instead (an icon, pose "detail": "simple" or
    "3d": false, or no toon libraries)."""
    if not p.rich or str(p.p.get("3d", "")).strip().lower() in ("false", "no", "0", "flat"):
        return False
    from . import toon
    if not toon.available():
        return False
    from . import toonart
    for name in ("fur", "skin", "ear", "tail", "eye", "belly") + _TOON_SCENE_PARTS.get(scene, ()):
        p.part(name, None)                            # the parts it takes (glyphs.parts notes them)
    q = dict(scene=scene, **{k: v for k, v in opts.items() if v is not None})
    for key in ("view", "yaw", "pitch", "fur", "shade", "pose", "implant", "light", "liquid"):
        if key in p.p:
            q[key] = p.p[key]
    own = p.p.get("colors") if isinstance(p.p.get("colors"), dict) else {}
    cols = {}
    for k, v in own.items():                          # the flat scene's part names, then the 3D names as given
        for n in _TOON_PARTS.get(k, ()):
            cols.setdefault(n, v)
    cols.update({k: v for k, v in own.items() if k not in _TOON_PARTS or k in ("ear", "tail", "eye", "belly")})
    if cols:
        q["colors"] = cols
    pen = G.Pen(p.doc, p.x0, p.y0, p.w, p.h, p.color, q)
    pen.natural = p.natural
    toonart._mouse3d(pen, "mouse")
    p.out.extend(pen.out)
    return True


def _flat_scene(fn):
    """A scene drawn flat in every style."""
    def run(p):
        was = p.doc.flat
        p.doc.flat = True
        try:
            fn(p)
        finally:
            p.doc.flat = was
    run.__doc__ = fn.__doc__
    return run


def _scene_glyph(name, label, w, h, aliases, parts):
    def deco(fn):
        G.glyph(name, "organisms", label, w, h, "equipment", aliases=aliases)(_flat_scene(fn))
        G.PARTS[name] = parts
        return fn
    return deco


def _opt(p, key, default, table=None):
    v = str(p.p.get(key) or default).strip().lower().replace("-", " ").replace("_", " ")
    return (table or {}).get(v, v)


@_scene_glyph("mouse_head_fixed", "Head-fixed mouse", 60, 40,
              ("head-fixed mouse", "head fixed mouse", "head fixation", "head-fixed", "awake imaging",
               "two-photon imaging", "2p imaging", "in vivo imaging", "head-fixed behaviour", "head-fixed behavior"),
              {"mouse": (.42, .45), "head": (.6, .45), "headplate": (.62, .37), "plate": (.62, .37),
               "ball": (.42, .85), "wheel": (.42, .85), "treadmill": (.42, .85), "objective": (.6, .1),
               "spout": (.82, .5), "post": (.9, .4)})
def _head_fixed(p):
    """pose: "under": "ball" (default) | "wheel" | "treadmill" | "none"; "objective": true draws a microscope
    objective over the head; "spout": true a lick spout at the mouth; "colors" recolours the mouse's parts. Drawn
    large, it is the 3D mouse on its ball, wheel or belt (mouse_3d, scene "head_fixed")."""
    under = _opt(p, "under", "ball", {"sphere": "ball", "styrofoam ball": "ball", "disc": "wheel", "disk": "wheel",
                                       "running wheel": "wheel", "belt": "treadmill", "linear treadmill": "treadmill"})
    if _toon(p, "head_fixed", under=under, objective=_truthy(p.p.get("objective")), spout=_truthy(p.p.get("spout"))):
        return
    sc = _Scene(p, 240, 160)
    foot = 104 if under != "none" else 122
    if under == "ball":
        sc.fill("M84,160 L136,160 L130,146 L90,146 Z", sc.steel)
        sc.fill(_ep(110, foot + 24, 26, 24), sc.p.part("ball", S.tone(sc.pale, .04)))
        sc.line(f"M92,{foot + 14} C102,{foot + 8} 118,{foot + 8} 128,{foot + 14}", sc.edge(sc.pale), w=.8)
    elif under == "wheel":
        sc.fill(f"M104,{foot + 26} L116,{foot + 26} L122,160 L98,160 Z", sc.steel)
        sc.fill(_ep(110, foot + 26, 26, 26), sc.p.part("wheel", sc.pale))
        sc.fill(_ep(110, foot + 26, 20, 20), S.tone(sc.pale, .05), outline=False)
        sc.fill(_ep(110, foot + 26, 4, 4), sc.steel)
    elif under == "treadmill":
        sc.fill(_rr(40, foot, 140, 14, 7), sc.p.part("belt", S.tone(sc.steel, -.1)))
        for cx in (47, 173):
            sc.fill(_ep(cx, foot + 7, 5.5, 5.5), sc.steel)
        sc.fill(f"M60,{foot + 14} L64,150 L70,150 L72,{foot + 14} Z "
                f"M150,{foot + 14} L152,150 L158,150 L162,{foot + 14} Z", sc.steel)
    m = sc.standing(44, 148, foot)
    hx, hy = m(181, 65)                                  # the skull, in front of the ear
    sc.fill(_rr(hx - 9, hy - 4, 18, 4.5, 1.5), sc.dark)  # the head plate
    sc.rod(f"M{hx + 9:.1f},{hy - 1.8:.1f} L208,{hy - 1.8:.1f}", sc.steel, 3.2)
    sc.fill(_rr(204, hy - 6.5, 9, 10, 1.5), sc.dark)
    sc.rod(f"M208.5,{hy + 3.5:.1f} L208.5,154", sc.steel, 4)
    sc.fill(_rr(196, 152, 26, 6, 2), sc.steel)
    if _truthy(p.p.get("spout")):
        nx, ny = m(214, 92)
        sc.rod(f"M{nx + 3:.1f},{ny + 1:.1f} L{nx + 14:.1f},{ny + 1:.1f} L{nx + 22:.1f},{ny - 16:.1f}", sc.steel, 1.6)
        sc.fill(_ep(nx + 3, ny + 3, 1.6, 2), sc.water, outline=False)
    if _truthy(p.p.get("objective")):
        sc.fill(f"M{hx - 6:.1f},{hy - 14:.1f} L{hx + 6:.1f},{hy - 14:.1f} L{hx + 12:.1f},{hy - 30:.1f} "
                f"L{hx - 12:.1f},{hy - 30:.1f} Z", sc.dark)
        sc.fill(_rr(hx - 14, 0, 28, hy - 29, 2), sc.steel)
        sc.fill(_rr(hx - 14, hy - 40, 28, 4, 0), p.part("band", p.st.color("accent")), outline=False)


def _truthy(v):
    return G._truthy(v)


@_scene_glyph("stereotaxic_frame", "Stereotaxic surgery", 60, 40,
              ("stereotaxic surgery", "stereotaxic injection", "stereotactic injection", "stereotax",
               "stereotaxic frame", "intracranial injection", "brain injection", "viral injection", "aav injection",
               "fiber implant", "optic fiber implant", "cannula implant", "craniotomy"),
              {"mouse": (.42, .62), "head": (.68, .6), "skull": (.66, .55), "tool": (.66, .3), "needle": (.66, .4),
               "syringe": (.66, .2), "fiber": (.66, .3), "electrode": (.66, .3), "drill": (.66, .3),
               "ear bar": (.62, .62), "arm": (.88, .3), "frame": (.88, .5), "base": (.5, .95)})
def _stereotax(p):
    """pose: "tool": "syringe" (default, a glass syringe for an injection) | "fiber" (an optic fibre and its
    cable) | "electrode" | "drill" | "cannula"; "liquid": the colour of what is injected. Drawn large, it is the 3D
    mouse prone in the frame (mouse_3d, scene "stereotaxic")."""
    tool = _opt(p, "tool", "syringe", {"needle": "syringe", "hamilton": "syringe", "injection": "syringe",
                                        "pipette": "syringe", "virus": "syringe", "optic fiber": "fiber",
                                        "optical fiber": "fiber", "fibre": "fiber", "optic fibre": "fiber",
                                        "probe": "electrode", "recording": "electrode", "guide": "cannula"})
    tool = tool if tool in ("syringe", "fiber", "electrode", "drill", "cannula") else "syringe"
    if _toon(p, "stereotaxic", tool=tool, target=p.p.get("target", tool != "drill")):
        return
    sc = _Scene(p, 240, 160)
    sc.fill(_rr(14, 140, 212, 12, 3), sc.steel)                       # base plate
    sc.fill(_rr(30, 128, 150, 12, 3), sc.p.part("pad", sc.pale if not p.rich else S.tone(sc.pale, .02)))
    x0, w = 26, 160
    k = w / 240

    def at(u, v):                                                      # where the mouse below will be
        return x0 + u * k, 128 - 126 * k + v * k
    ex, ey = at(158, 68)
    nx, ny = at(204, 88)
    sc.rod(f"M{ex:.1f},{ey:.1f} L{ex:.1f},140", sc.steel, 3)           # ear bar and nose clamp posts, behind
    sc.rod(f"M{nx + 6:.1f},{ny:.1f} L{nx + 6:.1f},140", sc.steel, 3)
    m = sc.standing(x0, w, 128)
    sc.fill(_ep(ex, ey, 3.6, 3.6), sc.dark)                            # the ear bar's tip in the ear canal
    sc.fill(_rr(nx - 1, ny - 6, 12, 7, 2), sc.steel)
    sc.fill(_rr(212, 8, 9, 132, 2), sc.steel)                          # the arm's rail and carriage
    sc.fill(_rr(207, 22, 19, 16, 3), sc.dark)
    hx, hy = m(180, 64)
    sc.rod(f"M207,30 L{hx:.1f},30", sc.steel, 4)
    sc.fill(_rr(hx - 8, 23, 16, 14, 2), sc.dark)                       # holder
    if tool == "syringe":
        sc.syringe((hx, hy - 1), 90, 66)
    elif tool == "fiber":
        sc.rod(f"M{hx:.1f},{hy - 1:.1f} L{hx:.1f},{hy - 14:.1f}", sc.pale, 1.6)
        sc.fill(_rr(hx - 3, hy - 24, 6, 10, 1.5), sc.p.part("ferrule", "#E9E4DA"))
        sc.rod(f"M{hx:.1f},{hy - 24:.1f} C{hx:.1f},6 {hx - 30:.1f},20 {hx - 40:.1f},2", p.part("cable", "#F0A63A"), 2.2)
    elif tool == "electrode":
        sc.line(f"M{hx:.1f},{hy - 1:.1f} L{hx:.1f},{hy - 26:.1f}", sc.edge(sc.dark), w=1.2)
        sc.fill(_rr(hx - 4, hy - 46, 8, 20, 1.5), p.part("probe", S.tone(p.st.color("accent_2"), .05)))
        sc.rod(f"M{hx:.1f},{hy - 46:.1f} C{hx:.1f},8 {hx - 24:.1f},16 {hx - 36:.1f},2", sc.dark, 1.4)
    elif tool == "drill":
        sc.line(f"M{hx:.1f},{hy - 1:.1f} L{hx:.1f},{hy - 10:.1f}", sc.edge(sc.dark), w=1.6)
        sc.fill(_rr(hx - 5, hy - 40, 10, 30, 4), sc.p.part("drill", S.tone(sc.steel, .05)))
        sc.rod(f"M{hx:.1f},{hy - 40:.1f} C{hx:.1f},6 {hx - 24:.1f},14 {hx - 40:.1f},4", sc.dark, 2)
    else:
        sc.rod(f"M{hx:.1f},{hy - 1:.1f} L{hx:.1f},{hy - 20:.1f}", sc.steel, 1.8)
        sc.fill(_rr(hx - 5, hy - 28, 10, 8, 2), sc.dark)
    if tool in ("syringe", "fiber", "electrode", "cannula") and p.rich:     # (an icon keeps to nine colours)
        sc.fill(_ep(hx, hy - 1, 2, 1.2), p.part("site", p.st.color("accent")), outline=False)


_ROUTES = {"ip": "ip", "i.p.": "ip", "intraperitoneal": "ip", "sc": "sc", "s.c.": "sc", "subcutaneous": "sc",
           "iv": "iv", "i.v.": "iv", "intravenous": "iv", "tail vein": "iv", "oral": "oral", "gavage": "oral",
           "oral gavage": "oral", "po": "oral", "p.o.": "oral", "im": "im", "i.m.": "im", "intramuscular": "im",
           "ro": "ro", "retro orbital": "ro", "retroorbital": "ro", "intranasal": "in", "in": "in", "i.n.": "in",
           "nasal": "in"}


@_scene_glyph("mouse_injection", "Injection into a mouse", 56, 34,
              ("mouse injection", "injection", "injected mice", "intraperitoneal injection", "ip injection",
               "i.p. injection", "subcutaneous injection", "s.c. injection", "intravenous injection",
               "tail vein injection", "i.v. injection", "oral gavage", "gavage", "intramuscular injection",
               "retro-orbital injection", "intranasal", "dosing"),
              {"mouse": (.45, .55), "syringe": (.7, .82), "needle": (.55, .7), "site": (.45, .6)})
def _injection(p):
    """pose: "route": "ip" (default; the mouse on its back, the needle into the lower belly) | "sc" (under the skin
    of the back) | "iv" (tail vein) | "oral" (gavage) | "im" (hind leg) | "ro" (behind the eye) | "in" (a drop at
    the nose); "liquid": the colour of the dose. Drawn large, each route is the 3D mouse (mouse_3d, scenes
    "ip_injection", "sc_injection", "tail_vein", "gavage", "im_injection", "retro_orbital", "intranasal"): scruffed
    belly up, scruffed with the skin tented, in a restrainer, held upright, belly up with a hind leg out,
    anaesthetised on a pad, or held upright under a pipette."""
    route = _ROUTES.get(_opt(p, "route", "ip"), "ip")
    scene3d = {"ip": "ip_injection", "iv": "tail_vein", "oral": "gavage", "sc": "sc_injection", "im": "im_injection",
               "ro": "retro_orbital", "in": "intranasal"}[route]
    if scene3d and _toon(p, scene3d):
        return
    sc = _Scene(p, 240, 140)
    if route == "ip":
        m = sc.mouse(10, 8, 200, 133, "supine")
        tx, ty = m(84, 98)
        sc.syringe((tx, ty), -150, 84)
        site = (tx, ty)
    else:
        m = sc.mouse(10, 4, 200, 117, "side")
        if route == "sc":
            tx, ty = m(128, 46)
            sc.syringe((tx, ty), 160, 80)
        elif route == "iv":
            tx, ty = m(58, 128)
            sc.syringe((tx, ty), 168, 72)
        elif route == "im":
            tx, ty = m(80, 96)
            sc.syringe((tx, ty), -35, 74)
        elif route == "ro":
            tx, ty = m(184, 80)
            sc.syringe((tx, ty), -140, 66)
        elif route == "in":
            tx, ty = m(214, 88)
            sc.fill(_ep(tx + 5, ty - 4, 2.6, 3.4), sc.liquid)
            sc.fill(f"M{tx + 5:.1f},{ty - 12:.1f} L{tx + 18:.1f},{ty - 46:.1f} L{tx + 26:.1f},{ty - 44:.1f} "
                    f"L{tx + 7:.1f},{ty - 10:.1f} Z", sc.pale)
            sc.fill(_rr(tx + 14, ty - 74, 18, 30, 4), sc.p.part("pipette", S.tone(sc.steel, .02)))
            site = (tx, ty)
            return
        else:                                             # oral gavage: a ball-tipped tube into the mouth
            tx, ty = m(212, 92)
            sc.rod(f"M{tx - 16:.1f},{ty + 2:.1f} C{tx + 2:.1f},{ty + 6:.1f} {tx + 10:.1f},{ty + 2:.1f} "
                   f"{tx + 18:.1f},{ty - 6:.1f}", sc.steel, 1.4)
            sc.syringe((tx + 18, ty - 6), -135, 62)
        site = (tx, ty)
    sc.fill(_ep(site[0], site[1], 1.8, 1.8), p.part("site", p.st.color("accent")), outline=False)


@_scene_glyph("running_wheel", "Running wheel", 34, 38,
              ("running wheel", "wheel running", "voluntary running", "exercise wheel", "voluntary exercise"),
              {"wheel": (.5, .45), "mouse": (.5, .62), "stand": (.5, .95)})
def _wheel(p):
    """A mouse running inside a wheel on its stand (drawn large: the 3D mouse, scene "running_wheel")."""
    if _toon(p, "running_wheel"):
        return
    sc = _Scene(p, 150, 170)
    sc.fill("M66,80 L84,80 L104,166 L46,166 Z", sc.steel)
    sc.fill(_rr(34, 160, 82, 8, 3), sc.steel)
    sc.fill(_ep(75, 78, 70, 70), sc.p.part("wheel", sc.pale))
    sc.fill(_ep(75, 78, 62, 62), S.tone(sc.pale, .05), outline=False)
    for a in range(0, 360, 12):
        ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
        sc.line(f"M{75 + 62 * ca:.1f},{78 + 62 * sa:.1f} L{75 + 70 * ca:.1f},{78 + 70 * sa:.1f}",
                sc.edge(sc.pale), w=.7)
    sc.fill(_ep(75, 78, 6, 6), sc.dark)
    sc.standing(36, 78, 139, rotate=-8)


@_scene_glyph("open_field", "Open-field arena", 44, 36,
              ("open field", "open-field test", "open field test", "arena", "locomotor activity",
               "exploration arena", "behavioural arena", "behavioral arena", "novel object"),
              {"arena": (.5, .5), "mouse": (.5, .5), "center": (.5, .5), "track": (.3, .4), "wall": (.08, .5)})
def _open_field(p):
    """A square arena seen from above at a slant, the mouse in it; pose "track": false hides its path,
    "object": true adds a novel object. Drawn large, it is the 3D mouse in the arena (scene "open_field")."""
    if _toon(p, "open_field", track=_truthy(p.p.get("track", True)), object=_truthy(p.p.get("object"))):
        return
    sc = _Scene(p, 220, 180)
    floor = sc.p.part("floor", S.tone(sc.pale, .06))
    wall = sc.p.part("wall", sc.steel)
    sc.fill("M40,20 L180,20 L210,150 L10,150 Z", wall)
    sc.fill("M52,34 L168,34 L192,138 L28,138 Z", floor)
    sc.fill("M90,64 L130,64 L140,108 L80,108 Z", S.tone(floor, -.03), outline=False)
    if _truthy(p.p.get("track", True)):
        sc.line("M70,110 C60,90 74,60 100,56 C130,52 150,70 150,94 C150,118 120,124 104,112 C92,102 112,86 126,96",
                p.part("track", p.st.color("accent")), w=1.1)
    if _truthy(p.p.get("object")):
        sc.fill(_ep(150, 120, 9, 6), p.part("object", p.st.color("highlight")))
        sc.fill(_rr(141, 100, 18, 20, 4), p.part("object", p.st.color("highlight")))
    sc.mouse(98, 84, 60, 36, "top", rotate=-20)


@_scene_glyph("water_maze", "Water maze", 44, 34,
              ("water maze", "morris water maze", "mwm", "swim test", "forced swim", "spatial memory test"),
              {"pool": (.5, .5), "water": (.5, .5), "platform": (.72, .35), "mouse": (.38, .6), "track": (.5, .5)})
def _water_maze(p):
    """A round pool seen from above at a slant, a hidden platform and the swimming mouse; pose "track": false
    hides its path. Drawn large, it is the 3D mouse swimming in the pool (scene "water_maze")."""
    if _toon(p, "water_maze", track=_truthy(p.p.get("track", True))):
        return
    sc = _Scene(p, 220, 170)
    sc.fill(_ep(110, 92, 104, 72), sc.steel)
    sc.fill(_ep(110, 86, 96, 62), p.part("water", S.tone(p.st.color("liquid"), -.02)))
    for d in ("M54,70 C64,66 74,66 84,70", "M120,120 C130,116 140,116 150,120", "M70,112 C76,110 82,110 88,112"):
        sc.line(d, S.tone(p.st.color("liquid"), .08), w=1)
    sc.fill(_ep(158, 64, 14, 8), p.part("platform", S.tone(sc.steel, .12)), outline=True)
    if _truthy(p.p.get("track", True)):
        sc.line("M40,96 C52,120 88,128 104,108 C118,90 140,92 150,72", p.part("track", p.st.color("accent")), w=1.1,
                dash="2.5 2")
    sc.mouse(48, 82, 64, 38, "top", rotate=24)


@_scene_glyph("rotarod", "Rotarod", 48, 32,
              ("rotarod", "rota-rod", "rotating rod", "motor coordination test", "accelerating rotarod"),
              {"rod": (.5, .62), "mouse": (.5, .38), "base": (.5, .92)})
def _rotarod(p):
    """A mouse walking on the turning rod between two flanges (drawn large: the 3D mouse, scene "rotarod")."""
    if _toon(p, "rotarod"):
        return
    sc = _Scene(p, 240, 160)
    sc.fill(_rr(14, 140, 212, 14, 3), sc.steel)
    for x in (30, 196):
        sc.fill(_rr(x, 30, 14, 112, 3), sc.steel)
    sc.fill(_ep(120, 100, 6, 6), sc.dark)
    sc.fill(_rr(44, 94, 152, 14, 7), p.part("rod", S.tone(sc.pale, -.06)))
    for x in range(56, 190, 12):
        sc.line(f"M{x},95 L{x - 4},107", sc.edge(sc.pale), w=.6)
    for x in (52, 188):
        sc.fill(_ep(x, 100, 5, 40), p.part("flange", S.tone(sc.pale, .04)))
    sc.standing(60, 124, 95)


@_scene_glyph("tail_suspension", "Tail suspension", 30, 44,
              ("tail suspension", "tail suspension test", "tst", "hanging by the tail", "despair test"),
              {"mouse": (.5, .62), "tail": (.5, .3), "bar": (.5, .05), "tape": (.5, .14)})
def _tail_suspension(p):
    """A mouse hanging by its tail from a bar, head down (drawn large: the 3D mouse, scene "tail_suspension")."""
    if _toon(p, "tail_suspension"):
        return
    sc = _Scene(p, 140, 220)
    sc.fill(_rr(8, 6, 124, 10, 3), sc.steel)
    sc.rod("M70,16 L70,36", sc.dark, 2.0)
    sc.fill(_rr(62, 34, 16, 14, 2), p.part("tape", p.nat("#E9DDB9")))
    m = sc.mouse(-6, 86, 152, 89, "side", rotate=90, extra={"tail": False})
    bx, by = m(48, 100)
    c = _mouse_colors(p)["tail"]
    sc.rod(f"M{bx:.1f},{by:.1f} C{bx:.1f},{by - 14:.1f} 70,{by - 20:.1f} 70,44", c, 2.6 * 152 / 240)


__all__ = ["MOUSE_VIEWS", "MOUSE_PARTS", "draw_mouse", "mouse_view", "mouse_parts"]
