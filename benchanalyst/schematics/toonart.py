"""Elements drawn by toon rendering (toon.py): a protein structure from its PDB entry, and a mouse built in 3D whose
pose and view are parameters. Both stay vector and recolour by part like any element.

"structure": pose {"pdb": "4HHB" (an entry id; fetched once and kept) or a path to a .pdb / .pdb.gz file,
"detail": "residues" | "atoms" | "blob", "by": "entity" | "chain" | "kind", "yaw", "pitch", "roll" (degrees),
"upright": true (a ring or trimer stands on its symmetry axis), "folds": false, "shade": "lit" | "occlusion" |
"bands" | "soft" | "ink" (how light and shade are drawn; a structure 120 pt or larger is drawn with every atom and
"lit", a key light's cast shadow, unless "detail" or "shade" says otherwise), "colors": {part: colour}}.
The parts are "e1", "e2"... (one per distinct molecule), chain letters with "by": "chain", or "protein", "nucleic",
"ligand" with "by": "kind"; "ligand" is any bound small molecule or glycan.

"mouse_3d": pose {"pose": "walk" | "rear" | "groom" | "curl" | "swim" | "grip", "view": "side" | "3/4" | "top" |
"front" | "back", "yaw", "pitch" (to set the view by hand), "fur": colour (or the element's own colour), "scene":
"open_field" | "cage" | "plus_maze" | "rotarod" | "water_maze" | "head_fixed" (the mouse in an arena, on a rod, in a
pool, or head-fixed on a wheel with a lick spout; a scene sets its own pose unless "pose" is given), "implant":
"fiber" | "electrode" | "headplate", "light": colour (the fibre's), "colors": {"ear", "paw", "tail", "nose", "eye",
"whisker", "floor", "wall", "bedding", "rod", "wheel", "water", "holder": colour}}.
"rat_3d": the same, with a rat's build (longer and heavier, smaller ears and eyes, a thicker tail; white with red
eyes unless "fur" says otherwise).

"zebrafish_3d": pose {"pose": "swim" | "turn" (the tail swept to one side), "view": "side" | "3/4" | "top",
"scene": "tank" (in a small tank of water), "colors": {"body", "stripe", "fin", "belly", "back", "eye": colour}}.
The stripes are painted on the 3D surface, so they wrap round the body in any view.
"""

from __future__ import annotations

import gzip
import math
import os
import re
import urllib.request
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import glyphs as G
from . import styles as S
from . import toon as T

# ------------------------------------------------------------------ structures: where they come from

PDB_ID = re.compile(r"^[0-9][A-Za-z0-9]{3}$")
# the wwPDB's own file server, then its open copy on AWS; tried in order, the first that answers is kept
SOURCES = ("https://files.rcsb.org/download/{id}.pdb.gz",
           "https://pdbsnapshots.s3.us-west-2.amazonaws.com/{snap}/pub/pdb/data/structures/divided/pdb/{mid}/pdb{lid}.ent.gz")
SNAPSHOTS = ("20260101", "20250101")
FETCH = {"allowed": True, "timeout": 20}


def cache_dir():
    d = Path(os.environ.get("BENCHANALYST_STRUCTURES") or Path.home() / ".benchanalyst" / "structures")
    return d


def structure_path(ref):
    """A local file for a PDB id or a path: a file given is used as it is; an id is looked up in the cache and,
    when fetching is allowed, downloaded once. None when there is no file."""
    ref = str(ref or "").strip()
    if not ref:
        return None
    p = Path(ref).expanduser()
    if p.suffix in (".pdb", ".gz", ".ent") and p.is_file():
        return p
    if not PDB_ID.match(ref):
        return None
    pid = ref.upper()
    hit = cache_dir() / f"{pid}.pdb.gz"
    if hit.is_file():
        return hit
    if not FETCH["allowed"]:
        return None
    for tpl in SOURCES:
        for snap in (SNAPSHOTS if "{snap}" in tpl else ("",)):
            url = tpl.format(id=pid, lid=pid.lower(), mid=pid.lower()[1:3], snap=snap)
            try:
                with urllib.request.urlopen(url, timeout=FETCH["timeout"]) as r:
                    data = r.read()
            except Exception:           # noqa: BLE001,S112  (offline, refused, not found: try the next source)
                continue
            if data[:2] != b"\x1f\x8b" or len(data) < 200:
                continue
            try:
                gzip.decompress(data)[:10]
            except OSError:
                continue
            hit.parent.mkdir(parents=True, exist_ok=True)
            hit.write_bytes(data)
            return hit
    return None


# light and shade: "occlusion" (flat tones; each part outlined in a deep tone of its own colour; a deeper tone
# where the surface is tucked in), "bands" (that and a lit tone), "soft" (fill and shadow only), "ink" (lines)
DEFAULT_SHADE = "occlusion"


BIG = 120         # pt: a structure drawn at least this large is a main picture, rendered finer (atoms, cast light)


def _shade(p, default=DEFAULT_SHADE):
    v = str(p.p.get("shade") or default)
    return v if v in T.SHADES else default


@lru_cache(maxsize=16)
def _read(path, mtime):
    return T.read_pdb(path)


@lru_cache(maxsize=64)
def _structure_body(path, mtime, detail, by, yaw, pitch, roll, upright, folds, size, cols, line_w, shade=DEFAULT_SHADE):
    body, W, H, _names = T.draw_structure(_read(path, mtime), dict(cols), by=by, detail=detail, yaw=yaw,
                                          pitch=pitch, roll=roll, upright=upright, size=size,
                                          folds=1.0 if folds else 0, line_w=line_w, shade=shade, group=True)
    return body, W, H


def _part_colors(p):
    """Colours for the parts: the pose's own, else the style's protein colours in turn (the element's own colour
    first when it was given one); bound ligands in the accent."""
    st = p.st
    roles = ["protein", "receptor", "enzyme", "kinase", "tf", "antibody"]
    base = [st.color(r) for r in roles]
    if not p.natural:
        base = [p.color] + base
    own = p.p.get("colors") if isinstance(p.p.get("colors"), dict) else {}
    seq = list(dict.fromkeys(base))
    return seq, {str(k): S.resolve_color(str(v), st, "protein") for k, v in own.items()}, st.color("accent")


def _place(p, body, W, H):
    k = min(p.w / W, p.h / H)
    x = p.x0 + (p.w - W * k) / 2
    y = p.y0 + (p.h - H * k) / 2
    p.out.append(f'<g transform="translate({x:.2f},{y:.2f}) scale({k:.4f})">{body}</g>')


def _fallback(p, glyph, note):
    """Draw the flat element instead, and say why in the figure's notes."""
    G.GLYPHS[glyph].draw(p)
    if not isinstance(getattr(p.doc, "notes", None), list):
        p.doc.notes = []
    if note not in p.doc.notes:
        p.doc.notes.append(note)


NO_LIBS = "toon elements need scipy and scikit-image (pip install scikit-image); drawn flat instead"


def _structure(p):
    if not T.available():
        return _fallback(p, "protein", NO_LIBS)
    ref = p.p.get("pdb") or p.p.get("structure") or p.p.get("file")
    path = structure_path(ref)
    if path is None:
        why = "no PDB id or file given" if not ref else f"structure {ref!r} could not be found or fetched"
        return _fallback(p, "protein", f"structure: {why}; drawn as a generic protein")
    big = max(p.w, p.h) >= BIG
    # small (an icon in a workflow): one sphere per residue, crevices shaded; large (the figure's subject): every
    # atom, lit by a key light whose cast shadow falls from one part onto the next
    detail = str(p.p.get("detail") or ("atoms" if big else "residues"))
    detail = detail if detail in ("atoms", "residues", "blob") else "residues"
    shade = _shade(p, "lit" if big else DEFAULT_SHADE)
    by = str(p.p.get("by") or "entity")
    by = by if by in ("entity", "chain", "kind") else "entity"
    seq, own, accent = _part_colors(p)
    st = _read(str(path), path.stat().st_mtime)
    names = T.structure_parts(st if detail == "atoms" else T.coarse(st), by)[0]
    cols = {}
    i = 0
    for n in names:
        if n in own:
            cols[n] = own[n]
        elif n == "ligand":
            cols[n] = own.get("ligand", accent)
        else:
            cols[n] = seq[i % len(seq)]
            i += 1
    size = int(max(260, min(900, 2.2 * max(p.w, p.h))))
    lw = max(0.6, size / 700)
    def num(key, d=0.0):
        try:
            return float(p.p.get(key, d))
        except (TypeError, ValueError):
            return d
    body, W, H = _structure_body(str(path), path.stat().st_mtime, detail, by, num("yaw"), num("pitch"), num("roll"),
                                 bool(p.p.get("upright")), p.p.get("folds", True) is not False, size,
                                 tuple(sorted(cols.items())), lw, shade)
    _place(p, body, W, H)


G.glyph("structure", "proteins", "Protein structure (from PDB)", 70, 70, "protein",
        aliases=("pdb", "pdb_structure", "protein_structure", "structure_toon"))(_structure)


# ------------------------------------------------------------------ the mouse, in 3D

def _v(*a):
    return np.array(a, float)


def _dir(pitch, yaw):
    """A unit vector: pitch up from the horizontal, yaw turning toward the mouse's left."""
    p, y = math.radians(pitch), math.radians(yaw)
    return _v(math.cos(p) * math.cos(y), math.sin(p), -math.cos(p) * math.sin(y))


POSES = {"walk": {"gait": 0.6},
         "rear": {"rear": 62, "head_pitch": -20, "paws": "chest", "tail": (-5, 10)},
         "groom": {"rear": 64, "head_pitch": -48, "paws": "face", "tail": (-5, 12)},
         "curl": {"curl": 250, "lie": 9, "head_pitch": -12, "paws": "tucked", "tail": (0, 0), "tail_wrap": 1},
         "swim": {"rear": 8, "head_pitch": 22, "gait": 0.9, "tail": (6, 4)},
         "grip": {"head_pitch": -4, "lie": 1, "tail": (-55, 6)}}
VIEWS = {"side": (0, 0), "3/4": (-35, 18), "top": (0, 89), "front": (-90, 8), "back": (90, 12),
         "below": (0, -60)}


# body proportions (mm): the mouse's, and the rat's, which is longer and heavier in the body, with a longer blunter
# head, smaller ears and eyes, and a thicker tail (drawn at the mouse's scale, so a scene fits either)
BUILDS = {"mouse": {"spine": 24, "neck": 15, "rump": (21, 16, 15.5), "chest": (18, 13.5, 12.5),
                    "head": (13.5, 9.6, 9.2), "snout": (17, 7.5), "ear": (5.8, 7.2, 1.6), "eye": 2.1, "eye_at": 7.5,
                    "tail": (3.4, 2.3)},
          "rat": {"spine": 29, "neck": 16, "rump": (26, 17, 16.5), "chest": (21, 14.5, 13.5),
                  "head": (15.5, 9.8, 9.4), "snout": (20, 7.9), "ear": (4.8, 5.4, 1.4), "eye": 2.0, "eye_at": 8.5,
                  "tail": (4.6, 3.3)}}


def mouse_rig(rear=0.0, curl=0.0, head_pitch=-8.0, head_yaw=0.0, gait=0.0, tail=(-10, 12), lie=0.0,
              paws="ground", tail_wrap=0, perch=0.0, tail_floor=1.5, build="mouse"):
    """The parts of a mouse (millimetres, x to the nose, y up), posed, and its whiskers as 3D lines: rear lifts the
    front of the body, curl bends it round sideways (a sleeping mouse), gait swings the legs, paws puts the
    forepaws on the ground, at the chest, the face or tucked; tail_wrap lays the tail round the body. perch: the
    radius of a rod or wheel the mouse stands on (its axis across the mouse, under x = PERCH_X, top at y = 0): the
    feet gather onto its curve and the tail hangs. tail_floor: the height the tail does not sink below. build: the
    proportions, "mouse" or "rat" (BUILDS). The head is always the third part."""
    B = BUILDS.get(build, BUILDS["mouse"])
    Pt, ELL, CONE = T.Part, T.ELL, T.CONE
    P = []
    sit = rear / 90                                   # up on the haunches: the rump sinks back and down
    R = _v(-20 - 6 * sit, 18 - lie - 3 * sit, 0)
    a1 = _dir(rear * 0.85, curl * 0.35)
    C = R + B["spine"] * a1
    a2 = _dir(rear + head_pitch * 0.4, curl * 0.75)
    N = C + B["neck"] * a2
    a3 = _dir(rear + head_pitch, curl + head_yaw)
    Hc = N + 8 * a3
    yaw1, yaw3 = curl * 0.7, curl + head_yaw
    P.append(Pt(ELL, "body", tuple(R), B["rump"], rot=(yaw1 * 0.5, rear * 0.6, 0), k=10))
    P.append(Pt(ELL, "body", tuple(C), B["chest"], rot=(yaw1, rear * 0.85, 0), k=12))
    P.append(Pt(ELL, "body", tuple(Hc), B["head"], rot=(yaw3, rear + head_pitch, 0), k=7))
    tip = Hc + B["snout"][0] * a3 + _v(0, -3, 0)
    P.append(Pt(CONE, "body", tuple(Hc + 4 * a3), tuple(tip), B["snout"][1], 2.4, k=5))
    P.append(Pt(ELL, "nose", tuple(tip + 1.2 * a3), (2.0, 1.7, 1.9), k=0.6))
    side = np.cross(a3, _v(0, 1, 0))
    side /= np.linalg.norm(side)
    up = np.cross(side, a3)
    for s in (1, -1):
        P.append(Pt(ELL, "eye", tuple(Hc + B["eye_at"] * a3 + 2.8 * up + s * 6.6 * side), (B["eye"],) * 3, k=0.4))
        P.append(Pt(ELL, "ear", tuple(Hc - 2.5 * a3 + 8.5 * up + s * 6.5 * side), B["ear"],
                    rot=(yaw3 - s * 35, rear + head_pitch + 10, s * 15), k=1.2))
    # whiskers: from the sides of the snout, fanning out and back, a little down
    strokes = []
    for s in (1, -1):
        root = tip - 2.6 * a3 + 0.4 * up + s * 2.4 * side
        for ang, lift in ((-28, 0.25), (-12, 0.05), (4, -0.2)):
            d = math.radians(ang)
            out = s * side * math.cos(d) - a3 * 0.35 + up * (lift + math.sin(d) * 0.3)
            out /= np.linalg.norm(out)
            bend = out - 0.25 * a3 - 0.15 * up
            strokes.append(([root, root + 7 * out, root + 7 * out + 6 * bend / np.linalg.norm(bend)], "whisker", 0.5))
    sideC = np.cross(a1, _v(0, 1, 0))
    sideC /= np.linalg.norm(sideC)
    def on(x):                                       # the height of the perch's top at x (0 on a flat floor)
        return math.sqrt(max(perch ** 2 - (x - PERCH_X) ** 2, 0.0)) - perch if perch else 0.0
    for s in (1, -1):
        ph = 0.0 if perch else gait * s
        hip = R + _v(-4, -5, 0) + s * 9 * sideC
        if perch:                                    # the hind feet gathered under the hips, on the curve
            heel = _v(PERCH_X - 10, on(PERCH_X - 10) + 1.6, hip[2])
            knee = _v(heel[0] - 1, (hip[1] + heel[1]) / 2 - 1, hip[2])
            toe = _v(PERCH_X - 1, on(PERCH_X - 1) + 1.5, hip[2])
        else:
            knee = _v(hip[0] + 6 + 4 * ph, 5 - lie * 0.25, hip[2])
            heel = _v(knee[0] - 1, 1.6, knee[2])
            toe = heel + _v(9, 0, 0)
        P.append(Pt(CONE, "body", tuple(hip), tuple(knee), 8.5, 3.0, k=4))
        P.append(Pt(CONE, "paw", tuple(heel), tuple(toe), 2.2, 1.8, k=1))
        sh = C + 4 * a1 + _v(0, -7, 0) + s * 6 * sideC
        if paws == "chest":
            fw = _dir(0, curl * 0.75)
            wr = C + 15 * fw + _v(0, 4 + rear * 0.08, 0) + s * 4.5 * sideC
            sh = C + 9 * fw + _v(0, -2, 0) + s * 6 * sideC
        elif paws == "face":
            # forepaws held up in front of the snout, a little below it, as when washing the face
            wr = tip - 4 * a3 - 5.5 * up + s * 2.6 * side + 3.0 * _v(math.cos(math.radians(curl)), 0, 0)
            sh = C + 8 * a1 + _v(0, -3, 0) + s * 6 * sideC
        elif paws == "tucked":
            wr = sh + 7 * _dir(0, curl * 0.6) + _v(0, -1, 0)
        elif perch:                                  # forepaws reaching down just ahead of the top
            wr = _v(PERCH_X + 8, on(PERCH_X + 8) + 2.5, sh[2])
        else:
            wr = _v(sh[0] + 2 - 4 * ph, 2.5 - lie * 0.1, sh[2])
        P.append(Pt(CONE, "body", tuple(sh), tuple(wr), 4.6, 2.2, k=3))
        big = (3.6, 2.0, 2.8) if paws == "face" else (3.0, 1.5, 2.2)
        P.append(Pt(ELL, "paw", tuple(wr + _v(1.8, -0.5, 0)), big, k=0.8))
    # the tail: from the rump, down and back, curving a little to one side; wrapped, it lies on the ground round
    # the outside of the body, the way round that keeps clear of the head
    t0 = R - 19 * _dir(rear * 0.3, curl * 0.25) + _v(0, -2, 0)
    ang_p, ang_y = tail
    if tail_wrap:
        cen = (R + C + Hc) / 3
        reach = max(np.linalg.norm((R - cen)[[0, 2]]) + 17, np.linalg.norm((C - cen)[[0, 2]]) + 15,
                    np.linalg.norm((Hc - cen)[[0, 2]]) + 13, np.linalg.norm((tip - cen)[[0, 2]]) + 4)

        def path(sign):
            back = _dir(0, 180 + curl * 0.25)
            pts = [t0, _v(*(t0 + 5 * back)[[0]], 2.2, *(t0 + 5 * back)[[2]])]
            q = pts[-1] - cen
            th, r0 = math.atan2(q[2], q[0]), float(np.hypot(q[0], q[2]))
            for i in range(12):
                r = r0 + (reach - r0) * min(1.0, (i + 1) / 3)
                th += sign * 6 / max(r, 1)
                pts.append(_v(cen[0] + r * math.cos(th), 2.2 - 0.04 * i, cen[2] + r * math.sin(th)))
            return pts
        # keep clear of the head: the way round whose points stay furthest from the snout
        pts = max((path(1), path(-1)), key=lambda q: min(np.linalg.norm(x - tip) for x in q))
    else:
        pts = [t0]
        for i in range(14):
            fr = i / 13
            d = _dir(ang_p * (1 - fr) + 8 * fr, 180 + curl * 0.25 + ang_y * fr * 2)
            nxt = pts[-1] + 6 * d
            nxt[1] = max(nxt[1], tail_floor)
            pts.append(nxt)
    n = len(pts) - 1
    for i in range(n):
        t0r, dt = B["tail"]
        P.append(Pt(CONE, "tail", tuple(pts[i]), tuple(pts[i + 1]), t0r - dt * i / n, t0r - dt * (i + 1) / n,
                    k=0.02 if i else 3))
    return P, strokes


PERCH_X = -4.0                                       # under the middle of the feet


def implant(parts, strokes, kind="fiber", posts=False):
    """A head implant on a posed mouse: a cemented ferrule on the skull and, for "fiber", the patch cord rising
    from it (optogenetics or photometry); "electrode" adds a headstage block instead."""
    head = parts[2]                                  # the rig's third part
    hc = np.array(head.a, float)
    top = hc + _v(-1.5, 9.0, 0)
    parts.append(T.Part(T.CONE, "implant", tuple(top - _v(0, 2.0, 0)), tuple(top + _v(0, 3.2, 0)), 4.4, 3.6, k=1.5))
    parts.append(T.Part(T.CONE, "ferrule", tuple(top + _v(0, 3.0, 0)), tuple(top + _v(0, 9.0, 0)), 1.5, 1.5, k=0.3))
    if kind == "electrode":
        parts.append(T.Part(T.ELL, "ferrule", tuple(top + _v(0, 12.0, 0)), (6.0, 4.0, 4.5), k=1.0))
        return
    if kind == "headplate":                          # a flat plate cemented on the skull, its bar held from the side
        parts.pop()
        parts.pop()
        parts.append(T.Part(T.ELL, "implant", tuple(hc + _v(-2.0, 8.2, 0)), (8.0, 1.6, 7.5), k=1.0))
        bar = hc + _v(-2.0, 9.6, 0)
        floor = -2 * PERCH["head_fixed"] - 8
        for s in (1, -1):                            # the bar, and with posts, the uprights down to the floor
            strokes.append(([bar + _v(0, 0, s * 4), bar + _v(0, 0, s * (46 if posts else 16))], "holder", 4.5))
            if posts:
                strokes.append(([bar + _v(0, 0, s * 46), _v(bar[0], floor, s * 46)], "holder", 5.5))
        return
    a = top + _v(0, 9.0, 0)
    strokes.append(([a, a + _v(1, 18, 0), a + _v(6, 40, 0), a + _v(14, 62, 0)], "fiber", 2.2))


def _box_faces(cx, cz, ax, az, h, cam, floor, wall, edge, see=0.32, y0=0.0):
    """A floor and four walls round it: far walls drawn behind the mouse, near walls in front and see-through."""
    c = [(cx - ax, cz - az), (cx + ax, cz - az), (cx + ax, cz + az), (cx - ax, cz + az)]
    under = [{"pts": [_v(x, y0, z) for x, z in c], "fill": floor, "stroke": edge, "width": 0.9, "bias": -1e4}]
    over = []
    for i in range(4):
        (x1, z1), (x2, z2) = c[i], c[(i + 1) % 4]
        n = _v(z2 - z1, 0, -(x2 - x1))                     # outward normal of this wall
        near = (cam @ n)[2] > 1e-6
        face = {"pts": [_v(x1, y0, z1), _v(x2, y0, z2), _v(x2, y0 + h, z2), _v(x1, y0 + h, z1)],
                "fill": wall, "stroke": edge, "width": 0.9}
        (over if near else under).append(dict(face, opacity=see) if near else face)
    return under, over


SCENES = ("none", "open_field", "cage", "plus_maze", "rotarod", "water_maze", "head_fixed")
SCENE_COLORS = {"floor": "#EEEBE6", "wall": "#E2E6EA", "edge": "#8E939A", "bedding": "#EADCC2",
                "maze": "#DCDDE0", "maze_side": "#C3C5CA", "fiber": "#3F86D0", "implant": "#E9E6E0",
                "ferrule": "#A7ADB5", "rod": "#C9CDD3", "wheel": "#D9D4CB", "water": "#D3E4EC",
                "ripple": "#A6C4D3", "holder": "#7F8791", "spout": "#9EA5AE", "platform": "#FFFFFF"}
PERCH = {"rotarod": 16.0, "head_fixed": 44.0}         # the radius of the rod or wheel the mouse stands on
POOL = {"c": (-20.0, -15.0), "r": 120.0, "level": 24.0, "rim": 14.0, "platform": (55.0, -75.0, 13.0)}


def _shade_of(c, dl=-0.09):
    L, C, h = S.to_oklch(c)
    return S.from_oklch(min(max(L + dl, 0.2), 0.98), C, h)


def _cylinder(cx, cy, r, z0, z1, cam, fill, edge, n=56, bias=0.0, cap=None):
    """A cylinder lying across the mouse (its axis along z through (cx, cy)), as flat faces: the side in two tones
    (the half toward the light and the half away), the near end, and its outline."""
    faces, light = [], np.array([-0.35, 0.85, 0.4]) / np.linalg.norm([-0.35, 0.85, 0.4])
    shade = _shade_of(fill)
    th = np.linspace(0, 2 * math.pi, n + 1)
    seen, tones = [], []
    for i in range(n):
        m = (th[i] + th[i + 1]) / 2
        nrm = _v(math.cos(m), math.sin(m), 0)
        seen.append((cam @ nrm)[2] > 1e-6)
        tones.append(fill if nrm @ light > 0.15 else shade)
    start = next((i for i in range(n) if not seen[i]), 0)        # walk round from a hidden strip
    run = []
    for j in range(n + 1):
        i = (start + j) % n
        if run and (j == n or not seen[i] or tones[i] != tones[run[-1]]):
            arc = [th[run[0]] + k * (th[1] - th[0]) for k in range(len(run) + 1)]
            q = ([_v(cx + r * math.cos(a), cy + r * math.sin(a), z0) for a in arc]
                 + [_v(cx + r * math.cos(a), cy + r * math.sin(a), z1) for a in arc[::-1]])
            t = tones[run[0]]
            faces.append({"pts": q, "fill": t, "stroke": t, "width": 0.4, "bias": bias})
            run = []
        if j < n and seen[i]:
            run.append(i)
    for i in range(n):                               # the outline along the side, where it turns from sight
        if seen[i] != seen[i - 1]:
            a = th[i]
            faces.append({"pts": [_v(cx + r * math.cos(a), cy + r * math.sin(a), z0),
                                  _v(cx + r * math.cos(a), cy + r * math.sin(a), z1)],
                          "stroke": edge, "width": 0.9, "closed": False, "bias": bias + 3e3})
    zn, zf = (z1, z0) if (cam @ _v(0, 0, 1))[2] > 0 else (z0, z1)
    vis = [i for i in range(start, start + n) if seen[i % n]]
    far = [_v(cx + r * math.cos(th[0] + i * (th[1] - th[0])), cy + r * math.sin(th[0] + i * (th[1] - th[0])), zf)
           for i in [*vis, vis[-1] + 1]] if vis else []
    if len(far) > 1:
        faces.append({"pts": far, "stroke": edge, "width": 0.9, "closed": False, "bias": bias + 3e3})
    ring = [_v(cx + r * math.cos(a), cy + r * math.sin(a), zn) for a in th[:-1]]
    faces.append({"pts": ring, "fill": cap or _shade_of(fill, -0.04), "stroke": edge, "width": 0.9,
                  "bias": bias + 6e3})
    return faces


def _disc(cx, cy, z, r, fill, edge, n=64, opacity=1.0, bias=0.0):
    return {"pts": [_v(cx + r * math.cos(a), cy + r * math.sin(a), z) for a in np.linspace(0, 2 * math.pi, n)[:-1]],
            "fill": fill, "stroke": edge, "width": 0.9, "opacity": opacity, "bias": bias}


def scene(kind, yaw, pitch, colors=None):
    """The props round a mouse in an arena, [under], [over]: an open field, a home cage with a wire lid, an
    elevated plus maze (open arms along the mouse, closed arms across), a rotarod (the rod across the mouse between
    two flanges), a water maze (the pool's walls and its hidden platform; the water itself is a part, see
    scene_parts), a wheel under a head-fixed mouse."""
    col = dict(SCENE_COLORS, **(colors or {}))
    cam = T._rot(yaw, pitch, 0.0)
    if kind == "rotarod":
        r = PERCH["rotarod"]
        under = _cylinder(PERCH_X, -r, r, -75, 75, cam, col["rod"], col["edge"], bias=-2e4)
        over = []
        z = -48 if (cam @ _v(0, 0, 1))[2] > 0 else 48     # the flange beyond the mouse (the near one would veil it)
        under.append(_disc(PERCH_X, -r, z, 3.6 * r, col["wall"], col["edge"], bias=-3e4))
        return under, over
    if kind == "head_fixed":
        r = PERCH["head_fixed"]
        floor = -2 * r - 8
        near = 1 if (cam @ _v(0, 0, 1))[2] > 0 else -1
        under = [{"pts": [_v(PERCH_X + x, floor, z) for x, z in ((-85, -60), (85, -60), (85, 60), (-85, 60))],
                  "fill": col["floor"], "stroke": col["edge"], "width": 0.8, "bias": -5e4}]
        under += _cylinder(PERCH_X, -r, r, -32, 32, cam, col["wheel"], col["edge"], bias=-2e4)
        for z in (-38, 38):                          # the axle's uprights (the far one behind the wheel)
            q = {"pts": [_v(PERCH_X - 3, floor, z), _v(PERCH_X + 3, floor, z), _v(PERCH_X + 3, -r, z),
                         _v(PERCH_X - 3, -r, z)], "fill": col["holder"], "stroke": col["edge"], "width": 0.7,
                 "bias": (1e4 if z * near > 0 else -4e4)}
            under.append(q)
        under.append(_disc(PERCH_X, -r, 33 * near, 4, col["holder"], col["edge"], n=24, bias=-1e4))
        return under, []
    if kind == "water_maze":
        (px, pz), R, lv, rim = POOL["c"], POOL["r"], POOL["level"], POOL["rim"]
        th = np.linspace(0, 2 * math.pi, 97)
        top, bot = lv + rim, lv - 45
        under, over = [], []
        for half in (True, False):                   # far half: the inner wall above the water; near: outside
            arc = [a for a in th if ((cam @ _v(math.cos(a), 0, math.sin(a)))[2] > 0) == half]
            if len(arc) < 2:
                continue
            # keep the arc in one piece (it may wrap past 0)
            k = next((i for i in range(1, len(arc)) if arc[i] - arc[i - 1] > 0.2), 0)
            arc = arc[k:] + arc[:k]
            rimp = [_v(px + R * math.cos(a), top, pz + R * math.sin(a)) for a in arc]
            if half:
                low = [_v(px + R * math.cos(a), bot, pz + R * math.sin(a)) for a in arc[::-1]]
                over.append({"pts": rimp + low, "fill": _shade_of(col["wall"], -0.04), "stroke": col["edge"],
                             "width": 0.9})
            else:
                low = [_v(px + R * math.cos(a), lv, pz + R * math.sin(a)) for a in arc[::-1]]
                under.append({"pts": rimp + low, "fill": col["wall"], "stroke": col["edge"], "width": 0.9,
                              "bias": -1e4})
        bx, bz, br = POOL["platform"]
        over.insert(0, {"pts": [_v(bx + br * math.cos(a), lv + 0.3, bz + br * math.sin(a)) for a in th[:-1]],
                        "fill": col["platform"], "opacity": 0.45, "stroke": col["ripple"], "width": 0.8})
        return under, over
    if kind == "open_field":
        return _box_faces(-12, 0, 115, 115, 55, cam, col["floor"], col["wall"], col["edge"], see=0.22)
    if kind == "cage":
        under, over = _box_faces(-12, 0, 120, 72, 85, cam, col["bedding"], col["wall"], col["edge"], see=0.22)
        for i in range(-5, 6):                            # the wire lid, bars across the top
            x = -12 + i * 21
            over.append({"pts": [_v(x, 85, -72), _v(x, 85, 72)], "stroke": col["edge"], "width": 0.7,
                         "closed": False, "bias": 1e4})
        over.append({"pts": [_v(-132, 85, -72), _v(108, 85, -72), _v(108, 85, 72), _v(-132, 85, 72)],
                     "stroke": col["edge"], "width": 1.1, "bias": 1e4})
        return under, over
    if kind == "plus_maze":
        L, Wd, th, wall = 165, 24, 7, 42
        under, over = [], []
        arms = [(1, 0), (-1, 0), (0, 1), (0, -1)]
        for dx, dz in arms:
            # the arm's top, and its side and end faces (only those that face the camera are seen)
            x0_, x1_ = sorted((0, dx * L)) if dx else (-Wd, Wd)
            z0_, z1_ = sorted((0, dz * L)) if dz else (-Wd, Wd)
            topf = [_v(x0_, 0, z0_), _v(x1_, 0, z0_), _v(x1_, 0, z1_), _v(x0_, 0, z1_)]
            under.append({"pts": topf, "fill": col["maze"], "stroke": col["edge"], "width": 0.9, "bias": -1e4})
            for (xa, za), (xb, zb) in (((x0_, z0_), (x1_, z0_)), ((x1_, z0_), (x1_, z1_)),
                                       ((x1_, z1_), (x0_, z1_)), ((x0_, z1_), (x0_, z0_))):
                n = _v(zb - za, 0, -(xb - xa))
                if (cam @ n)[2] > 1e-6:
                    under.append({"pts": [_v(xa, 0, za), _v(xb, 0, zb), _v(xb, -th, zb), _v(xa, -th, za)],
                                  "fill": col["maze_side"], "stroke": col["edge"], "width": 0.9, "bias": -2e4})
            if dz:                                       # closed arms: walls along both long sides
                for sx in (-Wd, Wd):
                    zs = sorted((dz * Wd, dz * L))
                    face = {"pts": [_v(sx, 0, zs[0]), _v(sx, 0, zs[1]), _v(sx, wall, zs[1]), _v(sx, wall, zs[0])],
                            "fill": col["wall"], "stroke": col["edge"], "width": 0.9}
                    near = (cam @ _v(sx, wall / 2, dz * L / 2))[2] > 30      # nearer the viewer than the centre
                    (over if near else under).append(dict(face, opacity=0.3) if near else face)
            # a leg under the end of each arm
            ex, ez = dx * (L - 12), dz * (L - 12)
            under.append({"pts": [_v(ex - 4, -th, ez), _v(ex + 4, -th, ez), _v(ex + 4, -110, ez), _v(ex - 4, -110, ez)],
                          "fill": col["maze_side"], "stroke": col["edge"], "width": 0.8, "bias": -3e4})
        return under, over
    return [], []


def scene_parts(kind, colors=None):
    """Parts a scene adds to the body itself, so the mouse goes into them: the water of a water maze (a thin slab
    at the water's level, which hides what is under it), and its ripples round the mouse as strokes."""
    if kind != "water_maze":
        return [], []
    (px, pz), R, lv = POOL["c"], POOL["r"], POOL["level"]
    slab = T.Part(T.ELL, "water", (px, lv - 2.5, pz), (R, 2.5, R), k=1e-3)
    rings = []
    for rad, w in ((34, 0.9), (46, 0.7)):
        ring = [_v(-4 + rad * 1.15 * math.cos(a), lv + 0.4, rad * 0.8 * math.sin(a))
                for a in np.linspace(0, 2 * math.pi, 49)]
        rings.append((ring, "ripple", w))
    return [slab], rings


# ------------------------------------------------------------------ zebrafish

FISH_K = 2.5                                         # model units per millimetre of an adult fish (about 40 mm)
FISH_BODY = ((14.0, (5.0, 3.1, 2.4), -4), (18.2, (2.6, 1.8, 1.5), 4), (4.0, (12.0, 3.9, 2.5), 0),
             (-8.0, (9.5, 2.7, 1.6), 0), (-15.5, (3.6, 1.45, 0.9), 0))


def _sway(x, bend):
    """The spine's sideways offset (mm) and its turn (degrees) at x: the head stays put, the tail sweeps."""
    xx = min(x - 6, 0)
    return bend * 0.022 * xx * xx, -math.degrees(math.atan(bend * 0.044 * xx))


def _fish_height(x):
    """The body's half height at each x (mm, an array), from the ellipsoids it is built of."""
    x = np.asarray(x, float)
    hs = [b[1] * np.sqrt(np.clip(1 - ((x - cx) / b[0]) ** 2, 0, None)) for cx, b, _ in FISH_BODY]
    return np.maximum(np.max(hs, axis=0), 0.6)


def fish_rig(bend=0.0):
    """An adult zebrafish (x to the snout, y up): a laterally flattened body, big eyes with a silver iris, a forked
    tail and thin fins; bend sweeps the tail to one side (a turn). Its stripes are painted on (FISH_PATTERNS)."""
    Pt, ELL, K = T.Part, T.ELL, FISH_K
    P = []
    for cx, b, pit in FISH_BODY:
        z, yw = _sway(cx, bend)
        P.append(Pt(ELL, "body", (K * cx, 0, K * z), tuple(K * v for v in b), rot=(yw, pit, 0), k=K * 2.2))
    for sd in (1, -1):
        P.append(Pt(ELL, "iris", (K * 15.0, K * 0.8, sd * K * 1.5), (K * 1.55,) * 3, k=K * 0.1))
        P.append(Pt(ELL, "eye", (K * 15.15, K * 0.85, sd * K * 2.2), (K * 0.98,) * 3, k=K * 0.05))
    z, yw = _sway(-18.5, bend)                       # the tail fin: two lobes and the web between them
    a = math.radians(yw)
    back, root = _v(-math.cos(a), 0, math.sin(a)), _v(-18.5, 0, z)
    for sg in (1, -1):
        P.append(Pt(ELL, "fin", tuple(K * (root + back * 4.6 + _v(0, sg * 2.4, 0))), (K * 5.6, K * 1.45, K * 0.22),
                    rot=(yw, -sg * 30, 0), k=K * 0.5))
    P.append(Pt(ELL, "fin", tuple(K * (root + back * 1.8)), (K * 2.6, K * 2.5, K * 0.22), rot=(yw, 0, 0), k=K * 0.5))
    z, yw = _sway(-4, bend)                          # dorsal and anal fins
    P.append(Pt(ELL, "fin", (K * -3.5, K * 3.6, K * z), (K * 4.0, K * 2.1, K * 0.22), rot=(yw, -16, 0), k=K * 0.5))
    z, yw = _sway(-6, bend)
    P.append(Pt(ELL, "fin", (K * -6.0, K * -3.0, K * z), (K * 5.4, K * 2.3, K * 0.22), rot=(yw, 14, 0), k=K * 0.5))
    for sd in (1, -1):                               # pectoral and pelvic fins, angled out and down
        P.append(Pt(ELL, "fin", (K * 9.8, K * -1.8, sd * K * 2.6), (K * 3.0, K * 0.22, K * 1.3),
                    rot=(sd * 25, 0, sd * 30), k=K * 0.4))
        P.append(Pt(ELL, "fin", (K * 1.5, K * -3.4, sd * K * 1.3), (K * 2.4, K * 0.22, K * 0.9),
                    rot=(sd * 15, 0, sd * 40), k=K * 0.4))
    return P


def _rel_height(xyz):
    x, y = xyz[:, 0] / FISH_K, xyz[:, 1] / FISH_K
    return x, y, y / _fish_height(x)


def _stripes(xyz):                                   # a broad middle stripe and a narrower one above and below
    x, _, u = _rel_height(xyz)
    mid = (np.abs(u) < 0.15) & (x < 10) & (x > -19)
    side = ((np.abs(u - 0.46) < 0.075) | (np.abs(u + 0.46) < 0.08)) & (x < 6) & (x > -16)
    return mid | side


def _belly(xyz):
    x, _, u = _rel_height(xyz)
    return (u < -0.68) & (x > -10)


def _back(xyz):
    return _rel_height(xyz)[2] > 0.72


def _fin_stripes(xyz):                               # the stripes run on into the tail and anal fins
    x, y = xyz[:, 0] / FISH_K, xyz[:, 1] / FISH_K
    tail = (x < -18.5) & ((np.abs(y) < 0.45) | (np.abs(np.abs(y) - 1.6) < 0.35))
    anal = (y < -2.8) & (x < 0) & (x > -12) & ((np.abs(y + 3.7) < 0.35) | (np.abs(y + 4.8) < 0.3))
    return tail | anal


FISH_PATTERNS = (("body", "stripe", _stripes), ("body", "belly", _belly), ("body", "back", _back),
                 ("fin", "fin_stripe", _fin_stripes))
FISH_COLORS = {"body": "#E8D9A4", "stripe": "#41608F", "fin_stripe": "#5872A0", "fin": "#EEE4C2", "iris": "#C9C3B4",
               "eye": "#242226", "belly": "#F3EEDF", "back": "#CDBF8E", "floor": "#E4DCC8", "wall": "#E2E6EA",
               "edge": "#8E939A", "water": "#D3E4EC"}
FISH_POSES = {"swim": 0.0, "turn": 0.75}
FISH_VIEWS = {"side": (0, 0), "3/4": (-30, 15), "top": (0, 89), "front": (-90, 8)}


def _tank(yaw, pitch, col):
    """A small tank round the fish: floor and far walls behind, the near walls see-through and tinted, and the
    water line."""
    cam = T._rot(yaw, pitch, 0.0)
    y0, h, lv = -45.0, 105.0, 42.0
    under, over = _box_faces(-6, 0, 100, 52, h, cam, col["floor"], col["wall"], col["edge"], see=0.2, y0=y0)
    for f in over:
        f["fill"] = col["water"]
    line = [_v(-106, lv, -52), _v(94, lv, -52), _v(94, lv, 52), _v(-106, lv, 52)]
    over.append({"pts": line, "stroke": col["edge"], "width": 0.7, "bias": 1e4})
    return under, over


@lru_cache(maxsize=32)
def _fish_body(pose, yaw, pitch, size, cols, line_w, place="none", shade=DEFAULT_SHADE):
    parts = fish_rig(FISH_POSES.get(pose, 0.0))
    under, over = _tank(yaw, pitch, dict(cols)) if place == "tank" else ([], [])
    return T.draw_body(parts, dict(cols), yaw=yaw, pitch=pitch, size=size, line_w=line_w, shade=shade, group=True,
                       no_folds=("fin", "iris", "eye"), patterns=FISH_PATTERNS, under=under, over=over)


def _zebrafish3d(p):
    if not T.available():
        return _fallback(p, "zebrafish", NO_LIBS)
    pose = str(p.p.get("pose") or "swim")
    place = "tank" if str(p.p.get("scene") or "").lower() in ("tank", "aquarium", "novel_tank") else "none"
    view = str(p.p.get("view") or ("3/4" if place == "tank" else "side"))
    yaw, pitch = FISH_VIEWS.get(view, FISH_VIEWS["side"])
    if place == "tank" and "view" not in p.p:
        yaw, pitch = -30, 18
    try:
        yaw = float(p.p.get("yaw", yaw))
        pitch = float(p.p.get("pitch", pitch))
    except (TypeError, ValueError):
        pass
    cols = dict(FISH_COLORS)
    if not p.natural:                                # the element's own colour tints the body, the stripes stay
        cols["body"] = p.color
    own = p.p.get("colors") if isinstance(p.p.get("colors"), dict) else {}
    for k, v in own.items():
        if k in cols:
            cols[k] = S.resolve_color(str(v), p.st, "organism")
    size = int(max(260, min(900, 2.2 * max(p.w, p.h))))
    body, W, H = _fish_body(pose, yaw, pitch, size, tuple(sorted(cols.items())), max(0.8, size / 520), place,
                            _shade(p))
    _place(p, body, W, H)


G.glyph("zebrafish_3d", "organisms", "Zebrafish (3D, adult, striped)", 90, 30, "organism",
        aliases=("zebrafish_toon", "zebrafish3d", "fish_3d"))(_zebrafish3d)
G.GLYPHS["zebrafish_3d"].extra["parts"] = ["body", "stripe", "fin", "belly", "back", "eye", "floor", "wall", "water"]


def mouse_parts(**kw):
    """The parts of a posed mouse (see mouse_rig), without its whiskers."""
    return mouse_rig(**kw)[0]


MOUSE_COLORS = {"body": "#DCD7CF", "ear": "#F2B9B0", "nose": "#E89A92", "paw": "#F2B9B0", "tail": "#EBC0B6",
                "eye": "#2E2A2A", "whisker": "#6B6870", "implant": "#E9E6E0", "ferrule": "#A7ADB5",
                "fiber": "#3F86D0"}


@lru_cache(maxsize=64)
def _mouse_body(pose, yaw, pitch, size, cols, line_w, place="none", head="none", shade=DEFAULT_SHADE, build="mouse"):
    rig = dict(POSES.get(pose, POSES["walk"]), build=build)
    if place in PERCH:                   # on a rod or a wheel: feet on its curve, the tail hanging
        rig.update(perch=PERCH[place], tail_floor=-1e3)
    elif place == "water_maze":          # swimming: the tail floats at the surface
        rig.update(tail_floor=POOL["level"] - 0.5)
    parts, strokes = mouse_rig(**rig)
    if place == "head_fixed" and head not in ("fiber", "electrode"):
        head = "headplate"
    if head in ("fiber", "electrode", "headplate"):
        implant(parts, strokes, head, posts=place == "head_fixed")
    if place == "head_fixed":            # the lick spout before the mouth
        hd = next(p for p in parts if p.part == "nose")
        nz = np.array(hd.a, float)
        strokes.append(([nz + _v(2.5, -3.5, 0), nz + _v(9, -6, 0), nz + _v(36, -12, 0)], "spout", 3.4))
    extra, rings = scene_parts(place)
    parts += extra
    strokes += rings
    under, over = scene(place, yaw, pitch, {k: v for k, v in cols if k in SCENE_COLORS})
    if place in ("open_field", "cage", "plus_maze"):   # on a floor the mouse casts its shadow (softly, under it)
        floor = dict(cols).get("bedding" if place == "cage" else "floor", "#EEEBE6")
        L, C, h = S.to_oklch(floor)
        tone = S.from_oklch(max(L - 0.12, 0.3), C + 0.01, h)
        under += [dict(f, fill=tone, opacity=0.85, bias=-5e3) for f in T.ground_shadow(parts, skip=("tail",))]
    body, W, H = T.draw_body(parts, dict(cols), yaw=yaw, pitch=pitch, size=size, line_w=line_w,
                             no_folds=("tail", "implant", "ferrule", "water"), strokes=strokes, under=under,
                             over=over,
                             shade=shade, group=True)
    return body, W, H


RAT_COLORS = dict(MOUSE_COLORS, body="#ECE8E1", eye="#A3313B", tail="#E8BDB2")     # albino: white, with red eyes


def _mouse3d(p, build="mouse"):
    if not T.available():
        return _fallback(p, build, NO_LIBS)
    pose = str(p.p.get("pose") or "walk")
    place = str(p.p.get("scene") or "none").replace("-", "_").replace(" ", "_")
    place = {"arena": "open_field", "home_cage": "cage", "epm": "plus_maze", "elevated_plus_maze": "plus_maze",
             "morris_water_maze": "water_maze", "mwm": "water_maze", "pool": "water_maze", "wheel": "head_fixed",
             "treadmill": "head_fixed", "head_fixed_wheel": "head_fixed", "rota_rod": "rotarod"}.get(place, place)
    place = place if place in SCENES else "none"
    if "pose" not in p.p:                        # the pose a scene implies
        pose = {"water_maze": "swim", "rotarod": "grip", "head_fixed": "grip"}.get(place, pose)
    head = str(p.p.get("implant") or "none")
    view = str(p.p.get("view") or "3/4")
    yaw, pitch = VIEWS.get(view, VIEWS["3/4"])
    if place != "none" and "view" not in p.p:   # an arena is seen from above and to one side; a rod nearly level
        yaw, pitch = {"rotarod": (-20, 10), "head_fixed": (-35, 15), "water_maze": (-35, 38)}.get(place, (-35, 32))
    try:
        yaw = float(p.p.get("yaw", yaw))
        pitch = float(p.p.get("pitch", pitch))
    except (TypeError, ValueError):
        pass
    cols = dict(RAT_COLORS if build == "rat" else MOUSE_COLORS)
    fur = p.p.get("fur")
    if fur:
        cols["body"] = S.resolve_color(str(fur), p.st, "organism")
    elif not p.natural:
        cols["body"] = p.color
    cols.update({k: v for k, v in SCENE_COLORS.items() if k not in cols})
    own = p.p.get("colors") if isinstance(p.p.get("colors"), dict) else {}
    for k, v in own.items():
        if k in cols:
            cols[k] = S.resolve_color(str(v), p.st, "organism")
    if p.p.get("light"):                         # the light carried by the fibre (a colour, or true for blue)
        cols["fiber"] = S.resolve_color(str(p.p["light"]), p.st, "accent") if p.p["light"] is not True else "#3F86D0"
    size = int(max(260, min(900, 2.2 * max(p.w, p.h))))
    body, W, H = _mouse_body(pose, yaw, pitch, size, tuple(sorted(cols.items())), max(0.8, size / 520), place, head,
                             _shade(p), build)
    _place(p, body, W, H)


G.glyph("mouse_3d", "organisms", "Mouse (3D, any pose and view)", 90, 55, "organism",
        aliases=("mouse_toon", "mouse3d"))(_mouse3d)
G.glyph("rat_3d", "organisms", "Rat (3D, any pose and view)", 100, 55, "organism",
        aliases=("rat_toon", "rat3d"))(lambda p: _mouse3d(p, "rat"))
for _n in ("mouse_3d", "rat_3d"):
    G.GLYPHS[_n].extra["parts"] = ["body", "ear", "paw", "tail", "nose", "eye", "whisker", "floor", "wall", "bedding",
                                   "rod", "wheel", "water", "holder"]
G.GLYPHS["structure"].extra["parts"] = ["e1", "e2", "e3", "ligand"]
