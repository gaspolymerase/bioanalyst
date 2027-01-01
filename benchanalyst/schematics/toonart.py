"""Elements drawn by toon rendering (toon.py): a protein structure from its PDB entry, and a mouse built in 3D whose
pose and view are parameters. Both stay vector and recolour by part like any element.

"structure": pose {"pdb": "4HHB" (an entry id; fetched once and kept) or a path to a .pdb / .pdb.gz file,
"detail": "residues" | "atoms" | "blob", "by": "entity" | "chain" | "kind", "yaw", "pitch", "roll" (degrees),
"upright": true (a ring or trimer stands on its symmetry axis), "folds": false, "shade": "lit" | "occlusion" |
"bands" | "soft" | "ink" (how light and shade are drawn; a structure 120 pt or larger is drawn with every atom and
"lit", a key light's cast shadow, unless "detail" or "shade" says otherwise), "colors": {part: colour}}.
The parts are "e1", "e2"... (one per distinct molecule), chain letters with "by": "chain", or "protein", "nucleic",
"ligand" with "by": "kind"; "ligand" is any bound small molecule or glycan.

"mouse_3d": pose {"pose": "walk" | "run" | "rear" | "groom" | "curl" | "swim" | "grip" | "prone" | "held" |
"upright" | "hang", "view": "side" | "3/4" | "top" | "front" | "back", "yaw", "pitch" (to set the view by hand),
"fur": colour (or the element's own colour), "scene": "open_field" | "cage" | "plus_maze" | "rotarod" |
"water_maze" | "head_fixed" (the mouse in an arena, on a rod, in a pool, or head-fixed with a lick spout; "under":
"wheel" | "ball" | "treadmill", "objective": true, "spout": false; an arena's "track": true draws the path taken,
"object": true a novel object), or a procedure (the mouse handled, and what holds it): "stereotaxic" (prone in a
frame with ear bars and a nose cone, "tool": "syringe" | "fiber" | "electrode" | "drill" | "cannula" on the arm
above the skull, "target": false hides the mark on the skull), "tail_vein" (in a restrainer tube, a syringe at the
lateral tail vein), "ip_injection" (scruffed in a gloved hand, belly up and head down, a syringe into the lower
belly), "sc_injection" (on the bench, the skin over the shoulders pinched into a tent, the needle into its base),
"im_injection" (scruffed belly up, a hind leg drawn out, the needle into the back of the thigh), "retro_orbital"
(anaesthetised on a warming pad, the needle in at the inner corner of the eye), "intranasal" (scruffed upright, a
pipette's drop on the nostrils), "gavage" (scruffed upright, a curved gavage needle into the mouth),
"tail_suspension" (hung by the tail from a bar), "running_wheel" (running in a wheel). Short names find them: "sc",
"im", "ro", "in", "ip", "iv". A scene sets its own pose and view unless they are given. "implant":
"fiber" | "electrode" | "headplate", "light": colour (the fibre's), "liquid": colour (a syringe's dose), "colors":
{"ear", "paw", "tail", "nose", "eye", "belly", "whisker", "floor", "wall", "bedding", "rod", "wheel", "water",
"holder", "frame", "pad", "glove", "cuff", "sleeve", "syringe", "liquid", "needle", "plunger", "tape", "tube",
"cone", "tubing", "target", "vein", "ball", "probe", "bar", "track", "object", "pipette", "tip": colour}}.
On the dark style the props are drawn in deep slate and middle tones (DARK_PROPS) so the animal stands out.
"rat_3d": the same, with a rat's build (longer and heavier, smaller ears and eyes, a thicker tail; white with red
eyes unless "fur" says otherwise).
The flat scene elements (mouse_head_fixed, stereotaxic_frame, mouse_injection, running_wheel, open_field,
water_maze, rotarod, tail_suspension) draw the matching scene here when they are drawn large (fauna._toon).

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
         "grip": {"head_pitch": -4, "lie": 1, "tail": (-55, 6)},
         "run": {"gait": 1.0, "rear": 5, "head_pitch": -2, "tail": (-4, 5)},
         # off its feet: built standing, then the whole mouse turned ("turn": yaw, pitch, roll of the animal)
         "prone": {"lie": 3, "head_pitch": -3, "paws": "forward", "hind": "back", "tail": (0, 3)},
         "held": {"head_pitch": -8, "paws": "out", "hind": "out", "tail": (0, 0), "turn": (0, -25, -90)},
         "upright": {"head_pitch": 14, "paws": "out", "hind": "dangle", "tail": (0, 0), "turn": (0, 72, 0)},
         "hang": {"head_pitch": 4, "paws": "out", "hind": "out", "tail": (0, 0), "turn": (0, -90, -90)}}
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
              paws="ground", tail_wrap=0, perch=0.0, tail_floor=1.5, build="mouse", hind="ground"):
    """The parts of a mouse (millimetres, x to the nose, y up), posed, and its whiskers as 3D lines: rear lifts the
    front of the body, curl bends it round sideways (a sleeping mouse), gait swings the legs, paws puts the
    forepaws on the ground, at the chest, the face or tucked, "forward" (flat beside the chin, a mouse lying prone)
    or "out" (held out to the sides, a scruffed mouse); hind: "ground", "back" (stretched out behind, soles up),
    "out" (splayed to the sides) or "dangle" (hanging toward the tail); tail_wrap lays the tail round the body. perch: the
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
    upC = np.cross(sideC, a1)
    for s in (1, -1):
        ph = 0.0 if perch else gait * s
        hip = R + _v(-4, -5, 0) + s * 9 * sideC
        if hind in ("back", "out", "dangle"):        # off the ground: a thigh, a shin and the foot
            back, out_ = -a1, s * sideC
            if hind == "back":                       # lying prone: stretched out behind, the sole up
                knee = hip + 9 * back + 7 * out_ - 6 * upC
                knee[1] = max(knee[1], 3.0)
                heel = knee + 7 * back + 2 * out_
                heel[1] = 1.8
                toe = heel + 8 * back + 1.5 * out_
                toe[1] = 1.4
            elif hind == "out":                      # splayed to the sides, the knees bent forward
                knee = hip + 6 * a1 + 11 * out_ - 6 * upC
                heel = knee - 4 * a1 + 7 * out_ - 4 * upC
                toe = heel + 8 * a1 + 3 * out_ - 1.5 * upC
            else:                                    # hanging loose toward the tail
                knee = hip + 6 * back + 4 * out_ - 7 * upC
                heel = knee + 8 * back + 1.5 * out_ - 1 * upC
                toe = heel + 7 * back + 1 * out_ - 2.5 * upC
            P.append(Pt(CONE, "body", tuple(hip), tuple(knee), 8.5, 3.0, k=4))
            P.append(Pt(CONE, "body", tuple(knee), tuple(heel), 3.0, 2.2, k=1.5))
            P.append(Pt(CONE, "paw", tuple(heel), tuple(toe), 2.2, 1.8, k=1))
            knee = heel = toe = None
        elif perch:                                  # the hind feet gathered under the hips, on the curve
            heel = _v(PERCH_X - 10, on(PERCH_X - 10) + 1.6, hip[2])
            knee = _v(heel[0] - 1, (hip[1] + heel[1]) / 2 - 1, hip[2])
            toe = _v(PERCH_X - 1, on(PERCH_X - 1) + 1.5, hip[2])
        else:
            knee = _v(hip[0] + 6 + 4 * ph, 5 - lie * 0.25, hip[2])
            heel = _v(knee[0] - 1, 1.6, knee[2])
            toe = heel + _v(9, 0, 0)
        if knee is not None:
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
        elif paws == "forward":                      # lying prone: flat on the ground beside the chin
            wr = C + 17 * a1 + s * 7.5 * sideC
            wr[1] = 2.2
            sh = C + 5 * a1 + s * 6 * sideC - 5 * upC
        elif paws == "out":                          # held by the scruff: the forelegs out to the sides
            wr = sh + 8 * a1 + s * 13 * sideC - 6 * upC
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


def _euler(M):
    """Yaw, pitch, roll (degrees) of a rotation, as T._rot_xyz builds it (ry @ rz @ rx)."""
    sb = float(np.clip(M[1, 0], -1.0, 1.0))
    b = math.asin(sb)
    if abs(math.cos(b)) < 1e-6:                      # straight up or down: the yaw folds into the roll
        return 0.0, math.degrees(b), math.degrees(math.atan2(M[0, 2] / sb, -M[0, 1] / sb))
    return (math.degrees(math.atan2(-M[2, 0], M[0, 0])), math.degrees(b),
            math.degrees(math.atan2(-M[1, 2], M[1, 1])))


def _rotm(yaw=0.0, pitch=0.0, roll=0.0):
    """A rotation of the whole animal: roll about its long axis, then pitch (nose up), then yaw (to its left)."""
    return T._rot_xyz(yaw, pitch, roll)


def turn(parts, strokes, M, pivot=(0, 0, 0), to=(0, 0, 0)):
    """Turn a posed body (its parts and strokes) by the rotation M about pivot, then move pivot to `to`: a mouse
    held by the scruff, or hung by its tail, is the standing rig turned."""
    M, pv, to = np.asarray(M, float), _v(*pivot), _v(*to)

    def mv(q):
        return M @ (np.asarray(q, float) - pv) + to
    for i, p in enumerate(parts):
        if p.kind in (T.ELL, T.BOX):
            parts[i] = T.Part(p.kind, p.part, tuple(mv(p.a)), p.b, p.r1, p.r2,
                              _euler(M @ T._rot_xyz(*p.rot)), p.k, p.round)
        else:
            parts[i] = T.Part(p.kind, p.part, tuple(mv(p.a)), tuple(mv(p.b)), p.r1, p.r2, p.rot, p.k, p.round)
    for i, st_ in enumerate(strokes):
        strokes[i] = ([mv(q) for q in st_[0]], *st_[1:])


def surface(parts, start, direction, reach=60.0):
    """Where a ray from start along direction first meets the body (the blended surface the renderer draws), or
    None: a needle's entry point, the skull under a drill."""
    P = np.zeros((len(parts), 17))                   # slot 16: carved (never, for a body we aim at)
    kinds = np.array([p.kind for p in parts], np.int64)
    K = np.array([max(p.k, 1e-3) for p in parts], float)
    for i, p in enumerate(parts):
        if p.kind in (T.ELL, T.BOX):
            P[i, :3], P[i, 3:6], P[i, 6:15] = p.a, p.b, T._rot_xyz(*p.rot).reshape(-1)
            P[i, 15] = min(max(p.r1, 0.0), min(p.b)) if p.kind == T.BOX else 0.0
        else:
            P[i, :3], P[i, 3:6], P[i, 6], P[i, 7] = p.a, p.b, p.r1, p.r2
            if p.kind == T.CYL:
                P[i, 8] = min(max(p.round, 0.0), 0.45 * min(p.r1, p.r2, float(np.linalg.norm(_v(*p.b) - _v(*p.a)))))
    cand = np.arange(len(parts), dtype=np.int64)
    q, d = _v(*start), _v(*direction) / np.linalg.norm(direction)
    t = 0.0
    while t < reach:
        dist, _ = T._sd_scene(kinds, P, K, cand, len(parts), *(q + t * d))
        if dist < 0.05:
            return q + t * d
        t += max(dist, 0.05)
    return None


def anchors(parts):
    """Points on a posed body that props hold on to: the nape (where it is scruffed), the skull top, the mouth, the
    lower belly, the base and tip of the tail, the ears; and the head's and body's own axes."""
    head = parts[2]
    hc = np.asarray(head.a, float)
    Rh = T._rot_xyz(*head.rot)
    fwd, up = Rh[:, 0], Rh[:, 1]
    nose = np.asarray(next(p.a for p in parts if p.part == "nose"), float)
    rump, chest = parts[0], parts[1]
    rc, cc = np.asarray(rump.a, float), np.asarray(chest.a, float)
    Rb = T._rot_xyz(*chest.rot)
    bup, bside = Rb[:, 1], Rb[:, 2]
    tail = [p for p in parts if p.part == "tail"]
    ears = [np.asarray(p.a, float) for p in parts if p.part == "ear"]
    skull = surface(parts, hc - 1.0 * fwd + 30 * up, -up)
    low = rc + 0.3 * (cc - rc) + 3.0 * bside
    belly = surface(parts, low - 40 * bup, bup)
    return {"head": hc, "fwd": fwd, "up": up, "side": np.cross(fwd, up), "nose": nose,
            "skull": skull if skull is not None else hc + 9.5 * up - 1.0 * fwd, "nape": hc - 9.0 * fwd + 6.5 * up,
            "mouth": nose - 3.2 * up - 2.5 * fwd, "belly": belly if belly is not None else low - 13.5 * bup,
            "body_up": bup, "body_side": bside, "rump": rc, "chest": cc,
            "tail_base": np.asarray(tail[0].a, float) if tail else rc,
            "tail_tip": np.asarray(tail[-1].b, float) if tail else rc, "ears": ears}


def retail(parts, pts, build="mouse"):
    """Lay the tail along new points (a tail held taut, or hanging): its old segments are replaced."""
    t0r, dt = BUILDS.get(build, BUILDS["mouse"])["tail"]
    keep = [p for p in parts if p.part != "tail"]
    n = len(pts) - 1
    for i in range(n):
        keep.append(T.Part(T.CONE, "tail", tuple(pts[i]), tuple(pts[i + 1]), t0r - dt * i / n, t0r - dt * (i + 1) / n,
                           k=0.02 if i else 3))
    parts[:] = keep


def implant(parts, strokes, kind="fiber", posts=False, floor=None):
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
        floor = -2 * PERCH["head_fixed"] - 8 if floor is None else floor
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
                "ripple": "#A6C4D3", "holder": "#7F8791", "spout": "#9EA5AE", "platform": "#F7F8F8"}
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


# ------------------------------------------------------------------ procedures: the mouse handled, and its props
# A procedure is a scene whose props hold the mouse: a stereotaxic frame, a restrainer, a gloved hand, a bar it hangs
# from, a wheel it runs in. Props are drawn in the mouse's own camera: flat faces laid under or over the body, rods
# and syringes as 3D strokes (hidden where the body is in front of them), and solid parts (a nose cone, a glove, a
# strip of tape) rendered with the body itself so the mouse goes into them.

PROCEDURES = ("stereotaxic", "tail_vein", "ip_injection", "gavage", "tail_suspension", "running_wheel", "sc_injection",
              "im_injection", "retro_orbital", "intranasal")
PROC_POSE = {"stereotaxic": "prone", "tail_vein": "walk", "ip_injection": "held", "gavage": "upright",
             "tail_suspension": "hang", "running_wheel": "run", "sc_injection": "walk", "im_injection": "held",
             "retro_orbital": "prone", "intranasal": "upright"}
PROC_VIEW = {"stereotaxic": (-38, 30), "tail_vein": (-30, 26), "ip_injection": (-15, 22), "gavage": (-22, 6),
             "tail_suspension": (-30, 8), "running_wheel": (-24, 12), "sc_injection": (-30, 24),
             "im_injection": (-15, 22), "retro_orbital": (-22, 22), "intranasal": (-22, 6)}
PROC_COLORS = {"frame": "#BCC1C8", "pad": "#EBD7C6", "glove": "#C3CBE6", "syringe": "#EEF1F2", "liquid": "#9CC7DA",
               "needle": "#A3AAB2", "plunger": "#858C95", "tape": "#EADFC2", "tube": "#DCE7EC", "cone": "#D6DEE3",
               "tubing": "#C2D5CB", "target": "#E08B7E", "vein": "#9C98C8", "ball": "#F0EEE8",
               "probe": "#8FA7C9", "bar": "#A9B0B8", "sleeve": "#E8EBEE", "track": "#D58F7E", "object": "#B9B2D6",
               "pipette": "#E3E7EB", "tip": "#E9E3CF"}
# On a dark ground (the "dark" style) the props step back: floors, benches, walls, frames and sleeves in deep slate
# (a little lighter than the page, so they read as things, and cool like it); the glove, the syringe and the pipette
# in middle tones so the hand and the tool still read; liquids, marks and light a little brighter. The animal keeps
# its own light colours and is what the eye goes to. See-through walls keep their see-through opacity.
DARK_PROPS = {"floor": "#2B3039", "wall": "#38404C", "edge": "#6F7885", "bedding": "#4A4236", "maze": "#3F4651",
              "maze_side": "#2F353F", "fiber": "#5B9BE2", "implant": "#B9B4AB", "ferrule": "#7E8692", "rod": "#56606C",
              "wheel": "#444B55", "water": "#27404F", "ripple": "#557E91", "holder": "#5A6470", "spout": "#79828E",
              "platform": "#6A7480", "frame": "#56606C", "pad": "#5B4B43", "glove": "#737CA6", "syringe": "#C3CAD1",
              "liquid": "#63A7C8", "needle": "#98A1AB", "plunger": "#6C7480", "tape": "#8A8266", "tube": "#3B4A56",
              "cone": "#5C6671", "tubing": "#5E8C79", "target": "#E3826F", "vein": "#8D88C8", "ball": "#4D545E",
              "probe": "#6F8FBD", "bar": "#6C7480", "sleeve": "#48505B", "track": "#DA8871", "object": "#8D84BD",
              "pipette": "#AEB6BE", "tip": "#B4AB90", "dish": "#34414A", "agarose": "#3C4A50"}
TOOLS = ("syringe", "fiber", "electrode", "drill", "cannula")
_LIGHT = _v(-0.35, 0.85, 0.4) / np.linalg.norm([-0.35, 0.85, 0.4])


class _Kit:
    """The props of a procedure, seen by the body's camera (yaw, pitch)."""

    def __init__(self, yaw, pitch, col):
        self.cam = T._rot(yaw, pitch, 0.0)
        self.view = self.cam[2]                      # toward the viewer, in model axes
        self.col = col
        self.under, self.over, self.parts, self._rods = [], [], [], []

    def near(self, n):
        return float(self.view @ np.asarray(n, float)) > 1e-6

    def z(self, pts):
        return float(np.mean([self.view @ np.asarray(q, float) for q in pts]))

    def _tone(self, n, fill):
        if n[1] > 0.7:                               # a top: lit from above
            return _shade_of(fill, 0.035)
        return fill if n @ _LIGHT > 0.05 else _shade_of(fill, -0.07)

    def block(self, lo, hi, fill, over=False, yaw=0.0, width=1.1, bias=0.0, opacity=1.0):
        """A box from corner lo to corner hi (turned by yaw about its centre): the faces toward the viewer."""
        lo, hi = _v(*lo), _v(*hi)
        c, h = (lo + hi) / 2, np.abs(hi - lo) / 2
        R = T._rot_xyz(yaw, 0, 0)
        edge = T.edge_tone(fill)
        for ax in range(3):
            for sg in (1, -1):
                n = R[:, ax] * sg
                if not self.near(n):
                    continue
                u, w = (R[:, i] * h[i] for i in range(3) if i != ax)
                fc = c + n * h[ax]
                face = {"pts": [fc + u + w, fc - u + w, fc - u - w, fc + u - w], "fill": self._tone(n, fill),
                        "stroke": edge, "width": width, "bias": bias, "opacity": opacity}
                (self.over if over else self.under).append(face)

    def tube(self, a, b, r, fill, over=False, r2=None, width=1.1, bias=0.0, n=40, cap=None):
        """A solid tube from a to b (radius r, r2 at b): its side in two tones, the near end, the outline."""
        a, b = _v(*a), _v(*b)
        u = (b - a) / np.linalg.norm(b - a)
        v = np.cross(u, _v(0, 1, 0) if abs(u[1]) < 0.9 else _v(1, 0, 0))
        v /= np.linalg.norm(v)
        w = np.cross(u, v)
        r2 = r if r2 is None else r2
        th = np.linspace(0, 2 * math.pi, n + 1)
        edge, shade = T.edge_tone(fill), _shade_of(fill, -0.07)
        out = []

        def ring(t, c, rr):
            return c + rr * (math.cos(t) * v + math.sin(t) * w)
        seen, tones = [], []
        for i in range(n):
            m = (th[i] + th[i + 1]) / 2
            nrm = math.cos(m) * v + math.sin(m) * w
            seen.append(self.near(nrm))
            tones.append(fill if nrm @ _LIGHT > 0.1 else shade)
        start = next((i for i in range(n) if not seen[i]), 0)
        run = []
        for j in range(n + 1):
            i = (start + j) % n
            if run and (j == n or not seen[i] or tones[i] != tones[run[-1]]):
                arc = [th[run[0]] + k * (th[1] - th[0]) for k in range(len(run) + 1)]
                t = tones[run[0]]
                out.append({"pts": [ring(x, a, r) for x in arc] + [ring(x, b, r2) for x in arc[::-1]],
                            "fill": t, "stroke": t, "width": 0.4, "bias": bias})
                run = []
            if j < n and seen[i]:
                run.append(i)
        for i in range(n):                           # the outline along the side, where it turns from sight
            if seen[i] != seen[i - 1]:
                out.append({"pts": [ring(th[i], a, r), ring(th[i], b, r2)], "stroke": edge, "width": width,
                            "closed": False, "bias": bias + 3e3})
        near_end, rr, far_end, fr = (b, r2, a, r) if self.near(u) else (a, r, b, r2)
        vis = [i for i in range(start, start + n) if seen[i % n]]
        if vis:
            out.append({"pts": [ring(th[0] + i * (th[1] - th[0]), far_end, fr) for i in [*vis, vis[-1] + 1]],
                        "stroke": edge, "width": width, "closed": False, "bias": bias + 3e3})
        out.append({"pts": [ring(t, near_end, rr) for t in th[:-1]], "fill": cap or _shade_of(fill, 0.03),
                    "stroke": edge, "width": width, "bias": bias + 6e3})
        (self.over if over else self.under).extend(out)

    def glass(self, a, b, r, fill, see=0.28, width=1.0):
        """A see-through tube (a restrainer): its far wall behind the body, its near wall over it, tinted."""
        a, b = _v(*a), _v(*b)
        u = (b - a) / np.linalg.norm(b - a)
        v = np.cross(u, _v(0, 1, 0) if abs(u[1]) < 0.9 else _v(1, 0, 0))
        v /= np.linalg.norm(v)
        w = np.cross(u, v)
        edge = T.edge_tone(fill)
        th = np.linspace(0, 2 * math.pi, 73)
        ring = [math.cos(t) * v + math.sin(t) * w for t in th]
        seen = [self.near(q) for q in ring]
        k = next((i for i in range(1, len(th)) if seen[i] != seen[i - 1]), 0)
        order = list(range(k, len(th) - 1)) + list(range(0, k))
        for half in (False, True):
            idx = [i for i in order if seen[i] == half]
            if len(idx) < 2:
                continue
            pts = [a + r * ring[i] for i in idx] + [b + r * ring[i] for i in idx[::-1]]
            face = {"pts": pts, "fill": fill if half else _shade_of(fill, -0.05), "opacity": see if half else 0.55,
                    "stroke": edge, "width": width * 0.6}
            (self.over if half else self.under).append(face if half else dict(face, bias=-6e3))
        for c in (a, b):                             # both rims
            self.over.append({"pts": [c + r * q for q in ring[:-1]], "stroke": edge, "width": width, "bias": 2e3})

    def disc(self, c, n, r, fill, over=True, width=1.0, opacity=1.0, bias=0.0):
        """A flat disc at c facing along n."""
        c, n = _v(*c), _v(*n) / np.linalg.norm(n)
        v = np.cross(n, _v(0, 1, 0) if abs(n[1]) < 0.9 else _v(1, 0, 0))
        v /= np.linalg.norm(v)
        w = np.cross(n, v)
        pts = [c + r * (math.cos(t) * v + math.sin(t) * w) for t in np.linspace(0, 2 * math.pi, 49)[:-1]]
        face = {"pts": pts, "fill": fill, "stroke": T.edge_tone(fill), "width": width, "opacity": opacity, "bias": bias}
        (self.over if over else self.under).append(face)

    def ball(self, c, r, fill, over=False, bias=0.0):
        """A sphere, as the flat disc it is seen as, with its shadow side in a second tone."""
        c = _v(*c)
        rt, up = self.cam[0], self.cam[1]
        th = np.linspace(0, 2 * math.pi, 73)[:-1]
        circ = [c + r * (math.cos(t) * rt + math.sin(t) * up) for t in th]
        lit = c + 0.42 * r * (-0.55 * rt + 0.83 * up)   # the lit circle, toward the upper left
        n = len(th)
        out_ = [np.linalg.norm(q - lit) > r for q in circ]
        k = next((i for i in range(n) if out_[i] and not out_[i - 1]), 0)
        arc = [circ[(k + i) % n] for i in range(n) if out_[(k + i) % n]]
        ring = [lit + r * (math.cos(t) * rt + math.sin(t) * up) for t in th]
        inb = [np.linalg.norm(q - c) < r for q in ring]
        j = next((i for i in range(n) if inb[i] and not inb[i - 1]), 0)
        back = [ring[(j + i) % n] for i in range(n) if inb[(j + i) % n]]
        faces = [{"pts": circ, "fill": fill, "stroke": T.edge_tone(fill), "width": 1.1, "bias": bias}]
        if len(arc) > 2 and len(back) > 2:          # the crescent: the outer arc, then back along the lit circle
            if np.linalg.norm(back[0] - arc[-1]) > np.linalg.norm(back[-1] - arc[-1]):
                back = back[::-1]
            sh = _shade_of(fill, -0.07)
            faces.append({"pts": arc + back, "fill": sh, "stroke": sh, "width": 0.3, "bias": bias + 1})
        (self.over if over else self.under).extend(faces)

    def rod(self, pts, fill, d, cap="round", z=None, px=3.0, opacity=1.0):
        """A rod (a bar, a needle, a tube) of diameter d along pts, outlined in a deep tone of its colour."""
        pts = [_v(*q) for q in pts]
        g = [(pts, T.edge_tone(fill), d, {"model": True, "px": px, "opacity": opacity, "cap": cap}),
             (pts, fill, d, {"model": True, "opacity": opacity, "cap": cap})]
        self._rods.append((self.z(pts) if z is None else z, g))

    def line(self, pts, color, d, z=None, **opt):
        pts = [_v(*q) for q in pts]
        self._rods.append((self.z(pts) if z is None else z, [(pts, color, d, dict({"model": True}, **opt))]))

    def group(self, fn, z):
        """Rods drawn together in one place of the depth order (the parts of a syringe)."""
        keep, self._rods = self._rods, []
        fn()
        items = [s for _, g in self._rods for s in g]
        self._rods = keep + [(z, items)]

    def strokes(self):
        return [s for _, g in sorted(self._rods, key=lambda t: t[0]) for s in g]

    def syringe(self, tip, d, col, needle=14.0, barrel=34.0, r=3.4, liquid=0.6, plunger=14.0):
        """A syringe whose needle tip is at tip and points along d: needle, hub, barrel part-filled, plunger."""
        tip, d = _v(*tip), _v(*d) / np.linalg.norm(d)
        hub = tip - needle * d
        b0, b1 = hub - 3.0 * d, hub - (3.0 + barrel) * d
        fill_end = b0 + (b1 - b0) * liquid

        def parts():
            self.rod([tip, hub], col["needle"], 0.8, px=2.0)
            self.rod([hub, b0 - 0.5 * d], col["needle"], 2.4, cap="butt")
            self.rod([b0, b1], col["syringe"], 2 * r, cap="butt")
            self.line([b0 - 0.6 * d, fill_end], col["liquid"], 2 * r - 1.6, cap="butt", opacity=1)
            self.line([fill_end, fill_end - 2.2 * d], col["plunger"], 2 * r - 1.6, cap="butt", opacity=1)
            self.rod([b1 + 0.2 * d, b1 - 1.4 * d], col["syringe"], 2 * r + 5.0, cap="butt")   # the finger flange
            self.rod([fill_end - 2.2 * d, b1 - plunger * d], col["plunger"], 1.8, cap="butt")
            self.rod([b1 - plunger * d, b1 - (plunger + 1.6) * d], col["plunger"], 2 * r + 1.5, cap="butt")
        self.group(parts, self.z([tip, b1]))
        return hub


def _stereotaxic(kit, parts, strokes, A, opts):
    """Prone in a stereotaxic frame: base plate and warming pad, ear bars from both sides, a nose cone with its
    anaesthetic line, and a manipulator arm holding the tool above the skull (a syringe, an optic fibre, an
    electrode, a drill or a guide cannula), aimed at a target marked on the skull."""
    col = kit.col
    st = col["frame"]
    strokes[:] = [s for s in strokes if s[1] != "whisker"]     # inside the nose cone
    kit.block((-132, -9, -60), (84, -2.5, 60), _shade_of(st, 0.05), bias=-3e4)
    kit.block((-74, -2.5, -30), (30, 0, 30), col["pad"], bias=-2e4)
    hc, fwd, up, side = A["head"], A["fwd"], A["up"], A["side"]
    for s in (1, -1):                                # the ear bars, each on its post
        canal = hc - 2.0 * fwd + 2.6 * up + s * 8.4 * side
        far = canal + s * 36 * side
        near = kit.near(s * side)
        kit.rod([canal, canal + s * 5 * side], st, 1.5)
        kit.rod([canal + s * 4 * side, far], st, 3.0)
        kit.block(far + _v(-5, -5.5, -3.5), far + _v(5, 5.5, 3.5), st, over=near)
        kit.block(_v(far[0] - 3, -2.5, far[2] - 2.5), _v(far[0] + 3, far[1] - 5.5, far[2] + 2.5), st, over=near)
    snout = parts[3]                                 # the rig's snout cone
    a, b = np.asarray(snout.a, float), np.asarray(snout.b, float)
    ax = (b - a) / np.linalg.norm(b - a)
    c0, c1 = b - 10.5 * ax, b + 3.0 * ax
    kit.parts.append(T.Part(T.CONE, "cone", tuple(c0), tuple(c1), 8.2, 5.4, k=1e-3))
    front = _v(80, c1[1], 0)
    kit.rod([c1 + 1.5 * ax, front], st, 3.2)
    kit.block(_v(front[0] - 3, -2.5, -3), _v(front[0] + 3, front[1] + 3, 3), st, over=kit.near(_v(1, 0, 0)))
    top = c0 + 0.45 * (c1 - c0) + 6.5 * up
    kit.rod([top, top + _v(3, 6, 0), top + _v(14, 10, -6), top + _v(40, 8, -20)], col["tubing"], 2.0)
    # the manipulator: a post behind the mouse, an arm across, the holder and the tool
    entry = A["skull"]
    px, pz = entry[0], -56.0
    ytop = entry[1] + 84
    kit.block(_v(px - 4, -2.5, pz - 4), _v(px + 4, ytop + 4, pz + 4), st, over=kit.near(_v(0, 0, -1)))
    kit.block(_v(px - 6, ytop - 8, pz - 6), _v(px + 6, ytop + 6, pz + 6), st, over=kit.near(_v(0, 0, -1)))
    kit.rod([_v(px, ytop, pz + 6), _v(px, ytop, -4)], st, 5.0)
    hold = _v(px, ytop, 0)
    kit.block(hold + _v(-5, -12, -5), hold + _v(5, 5, 5), st, over=True)
    tool = opts.get("tool", "syringe")
    down = _v(0, -1, 0)
    if tool == "syringe":
        kit.syringe(entry + 0.4 * up, down, col, needle=22, barrel=42, r=3.6, liquid=0.55, plunger=9)
    elif tool == "fiber":                            # an optic fibre in its ferrule, the patch cord above
        fer = entry + 4.0 * up
        kit.rod([entry + 0.3 * up, fer], col["needle"], 0.9, px=2.0)
        kit.rod([fer, fer + 10 * up], col["implant"], 2.6)
        kit.rod([fer + 10 * up, hold + _v(0, -12, 0)], col["needle"], 1.6)
        kit.rod([fer + 10 * up, fer + _v(-6, 30, 0), fer + _v(-28, 58, 10), fer + _v(-60, 66, 20)], col["fiber"],
                1.7, z=kit.z([hold]) + 1)
    elif tool == "electrode":                        # a probe shank up to its headstage, and its cable
        kit.rod([entry + 0.3 * up, entry + 20 * up], col["plunger"], 0.9, px=2.0)
        hs = entry + 20 * up
        kit.block(hs + _v(-1.6, 0, -6), hs + _v(1.6, 20, 6), col["probe"], over=True)
        kit.rod([hs + 20 * up, hold + _v(0, -12, 0)], col["needle"], 1.6)
        kit.rod([hs + _v(0, 20, 0), hs + _v(-10, 44, 4), hs + _v(-40, 60, 18)], col["plunger"], 1.6)
    elif tool == "drill":                            # a dental drill: the bur and the handpiece
        kit.rod([entry + 0.3 * up, entry + 9 * up], col["needle"], 1.0, px=2.0)
        kit.rod([entry + 9 * up, entry + 13 * up], st, 4.0)
        kit.rod([entry + 13 * up, hold + _v(0, -12, 0)], _shade_of(st, 0.03), 7.0)
        kit.rod([hold + _v(0, 5, 0), hold + _v(-8, 20, 0), hold + _v(-36, 28, 14)], col["plunger"], 2.2)
    else:                                            # a guide cannula on its pedestal
        kit.rod([entry + 0.3 * up, entry + 8 * up], col["needle"], 1.0, px=2.0)
        kit.rod([entry + 8 * up, entry + 13 * up], col["implant"], 4.5)
        kit.rod([entry + 13 * up, hold + _v(0, -12, 0)], col["needle"], 1.6)
    if opts.get("target", True):
        kit.parts.append(T.Part(T.ELL, "target", tuple(entry - 0.2 * up), (3.0, 0.8, 3.0), k=1e-3))


def _tail_vein(kit, parts, strokes, A, opts):
    """In a see-through restrainer tube on the bench, the tail out through the back and a syringe at its lateral
    vein, the needle pointing toward the body."""
    col = kit.col
    kit.block((-160, -6, -58), (86, -1.5, 58), col["floor"], bias=-4e4)
    rump = parts[0]                                  # the tube fits the animal: plug behind the rump, cap at the nose
    r, y = max(rump.b[1], rump.b[2]) + 2.0, 16.0 + max(rump.b[1] - 16.0, 0)
    x0, x1 = rump.a[0] - rump.b[0] - 0.5, A["nose"][0] + 8.0
    kit.glass(_v(x0 + 1, y, 0), _v(x1, y, 0), r, col["tube"])
    for a, b in ((x1, x1 + 4.5), (x0 - 5, x0 + 1)):     # the front cap and the back plug the tail leaves by
        kit.parts.append(T.Part(T.CYL, "frame", (a, y, 0), (b, y, 0), r + 1.4, r + 1.4, k=1e-3, round=1.6))
    tail = [p for p in parts if p.part == "tail"]
    i = int(len(tail) * 0.55)
    seg = tail[i]
    c, nx = np.asarray(seg.a, float), np.asarray(seg.b, float) - np.asarray(seg.a, float)
    along = nx / np.linalg.norm(nx)
    facing = kit.view - (kit.view @ along) * along
    lat = _v(0, 0, 1) - along[2] * along
    lat /= np.linalg.norm(lat)
    vdir = lat + 0.5 * facing / max(np.linalg.norm(facing), 1e-6)
    vdir /= np.linalg.norm(vdir)
    vein = []
    for p in tail[2:]:
        q = np.asarray(p.a, float)
        vein.append(q + vdir * p.r1 * 1.0)
    kit.line(vein, col["vein"], 0.9, opacity=0.9, z=kit.z([c]) + 5)
    tip = c + vdir * seg.r1 * 0.9
    kit.syringe(tip, -along * 0.97 - _v(0, 0.08, 0) - 0.2 * vdir, col, needle=13, barrel=34, r=3.2)


def _glove(kit, A, out, arm):
    """A gloved hand scruffing the mouse: a fist over the nape on the side out (in the mouse's axes: "up" its back,
    "right" its right side), thumb and forefinger pinching the skin down either side of the neck (the thumb on the
    side toward the viewer), the forearm leaving along arm (model axes)."""
    n, axis = A["nape"], A["chest"] - A["rump"]
    axis /= np.linalg.norm(axis)
    o = sum(w * A[k] for k, w in zip(("body_up", "body_side"), out))
    o = o - (o @ axis) * axis
    o /= np.linalg.norm(o)
    near = np.cross(axis, o)
    if near @ kit.view < 0:
        near = -near
    P = kit.parts
    fist = n + 14 * o - 7 * axis
    frame = np.column_stack([axis, o, np.cross(axis, o)])
    P.append(T.Part(T.BOX, "glove", tuple(fist), (10.5, 7.5, 11.5), r1=6.0, rot=_euler(frame), k=1e-3))
    for s, reach, r in ((1, 0.0, 4.3), (-1, 1.5, 4.0)):    # the thumb toward the viewer, the forefinger behind
        root = fist + 5 * axis - 3 * o + s * 8 * near
        tip = n + (2.0 + reach) * axis + 1.5 * o + s * 6.8 * near
        P.append(T.Part(T.CONE, "glove", tuple(root), tuple(tip), r, r - 1.0, k=1.2))
    a = _v(*arm) / np.linalg.norm(arm)
    wrist = fist - 6 * axis + 1.5 * o
    P.append(T.Part(T.CONE, "glove", tuple(wrist), tuple(wrist + 16 * a), 8.0, 7.6, k=2.5))
    P.append(T.Part(T.CYL, "cuff", tuple(wrist + 14 * a), tuple(wrist + 21 * a), 9.4, 9.6, k=1e-3, round=2.0))
    P.append(T.Part(T.CONE, "sleeve", tuple(wrist + 21 * a), tuple(wrist + 36 * a), 10.2, 11.0, k=1e-3))


def _ip_injection(kit, parts, strokes, A, opts):
    """Scruffed and held belly up, the head tilted down, a syringe into the lower right of the belly with the
    needle toward the head."""
    col = kit.col
    _glove(kit, A, out=(0.8, 1.0), arm=(0.45, 1.0, -0.25))
    tb = A["tail_base"]
    away = A["rump"] - A["chest"]
    away /= np.linalg.norm(away)
    retail(parts, [tb + away * 6 * i + _v(0, -0.55 * i * i, 0) for i in range(11)])
    belly = A["belly"]
    axis = A["chest"] - A["rump"]
    axis /= np.linalg.norm(axis)
    d = 0.8 * axis + 0.5 * A["body_up"] - 0.2 * A["body_side"]
    kit.syringe(belly, d, col, needle=12, barrel=36, r=3.3)
    if opts.get("target"):
        kit.parts.append(T.Part(T.ELL, "target", tuple(belly), (2.0, 2.0, 2.0), k=1e-3))


def _gavage(kit, parts, strokes, A, opts):
    """Scruffed and held upright, the head and neck in line, a curved gavage needle into the mouth and down the
    throat, its syringe above."""
    col = kit.col
    _glove(kit, A, out=(1.0, 0.15), arm=(-1.0, 0.3, -0.35))
    mouth, fwd, up = A["mouth"], A["fwd"], A["up"]
    axis = A["chest"] - A["rump"]
    axis /= np.linalg.norm(axis)
    inside = [mouth - 26 * axis + 2 * A["body_up"], mouth - 12 * axis + 1.5 * A["body_up"], mouth]
    hub = mouth + 9 * fwd + 14 * axis - 2 * up + 5 * A["side"] * 0
    curve = [mouth + t * (hub - mouth) + math.sin(math.pi * t) * 5.0 * fwd for t in np.linspace(0, 1, 9)]
    kit.rod(inside[:-1] + curve, col["needle"], 1.3, px=2.0)
    kit.rod([inside[0], inside[0] + 0.01 * axis], col["needle"], 3.0)          # the ball tip (hidden in the body)
    d = hub - curve[-2]
    d /= np.linalg.norm(d)
    kit.syringe(hub + 0.5 * d, -d, col, needle=0.5, barrel=34, r=3.3, liquid=0.5)
    tb, pts = A["tail_base"], [A["tail_base"]]
    for i in range(12):                              # hanging, then curling forward under the belly
        a = math.radians(-100 + 11 * i)
        pts.append(pts[-1] + 6.2 * _v(math.cos(a), math.sin(a), 0.15))
    retail(parts, pts)


def _bench(kit, parts, pad=False):
    """The bench under a mouse on its feet or lying down (and a warming pad under it)."""
    lo = min(min(p.a[1], p.b[1]) if p.kind in (T.CONE, T.CYL) else p.a[1] - p.b[1] for p in parts)
    fl = min(lo, 0.0) - 1.5
    kit.block((-150, fl - 4.5, -58), (86, fl, 58), kit.col["floor"], bias=-4e4)
    if pad:
        kit.block((-78, fl, -30), (34, fl + 2.5, 30), kit.col["pad"], bias=-2e4)


def _near_one(kit, parts, pick):
    """Of a left-right pair of parts (pick chooses them), the one toward the viewer."""
    two = [p for p in parts if pick(p)]
    return max(two, key=lambda p: kit.view @ np.asarray(p.a, float)) if two else None


def _sc_injection(kit, parts, strokes, A, opts):
    """On the bench, scruffed from above: the skin over the shoulders pinched up into a tent and the needle into
    its base from behind, along the back."""
    col = kit.col
    _bench(kit, parts)
    axis = A["chest"] - A["rump"]
    axis /= np.linalg.norm(axis)
    bup = A["body_up"]
    base = surface(parts, A["chest"] - 4 * axis + 40 * bup, -bup)
    base = base if base is not None else A["nape"] - 8 * axis
    tent = base + 5.0 * bup
    frame = np.column_stack([axis, bup, np.cross(axis, bup)])
    kit.parts.append(T.Part(T.ELL, "body", tuple(tent), (6.5, 7.5, 3.4), rot=_euler(frame), k=3.0))
    near = A["body_side"] if kit.near(A["body_side"]) else -A["body_side"]
    far = -1.0 if kit.near(A["body_side"]) else 1.0  # the fist leans to the far side, the tent left in sight
    top = dict(A, nape=tent + 6.0 * bup + 3.5 * axis)
    _glove(kit, top, out=(1.0, 0.55 * far), arm=(0.15, 1.0, -0.8))
    tip = base + 2.2 * bup + 1.0 * axis
    kit.syringe(tip, axis - 0.15 * bup - 0.2 * near, col, needle=12, barrel=34, r=3.2)
    if opts.get("target"):
        kit.parts.append(T.Part(T.ELL, "target", tuple(tip), (1.8, 1.8, 1.8), k=1e-3))


def _im_injection(kit, parts, strokes, A, opts):
    """Scruffed and held belly up, the near hind leg drawn out straight behind, the needle into the muscle at the
    back of the thigh."""
    col = kit.col
    _glove(kit, A, out=(0.8, 1.0), arm=(0.45, 1.0, -0.25))
    tb = A["tail_base"]
    away = A["rump"] - A["chest"]
    away /= np.linalg.norm(away)
    retail(parts, [tb + away * 6 * i + _v(0, -0.55 * i * i, 0) for i in range(11)])
    legs = [i for i, p in enumerate(parts) if p.part == "body" and p.kind == T.CONE and abs(p.r1 - 8.5) < 1e-6]
    i = max(legs, key=lambda j: kit.view @ np.asarray(parts[j].a, float))
    hip = np.asarray(parts[i].a, float)
    bs = A["body_side"]
    out = bs if (hip - A["rump"]) @ bs > 0 else -bs
    low = -A["body_up"]                              # toward the belly (the viewer, held belly up)
    knee = hip + 9 * away + 6 * out + 2 * low
    heel = knee + 9 * away + 2.5 * out + 1 * low
    toe = heel + 7.5 * away + 1.0 * out
    parts[i] = T.Part(T.CONE, "body", tuple(hip), tuple(knee), 8.5, 3.0, k=4)
    if i + 2 < len(parts) and parts[i + 2].part == "paw":
        parts[i + 1] = T.Part(T.CONE, "body", tuple(knee), tuple(heel), 3.0, 2.2, k=1.5)
        parts[i + 2] = T.Part(T.CONE, "paw", tuple(heel), tuple(toe), 2.2, 1.8, k=1)
    mid = hip + 0.6 * (knee - hip)
    d = -(0.75 * out + 0.35 * low) + 0.25 * away
    d /= np.linalg.norm(d)
    hit = surface(parts, mid - 30 * d, d)
    tip = (hit if hit is not None else mid) + 2.5 * d
    kit.syringe(tip, d, col, needle=11, barrel=34, r=3.2)
    if opts.get("target"):
        kit.parts.append(T.Part(T.ELL, "target", tuple(tip - 2.5 * d), (1.8, 1.8, 1.8), k=1e-3))


def _retro_orbital(kit, parts, strokes, A, opts):
    """Anaesthetised, lying on a warming pad, the needle in at the inner corner of the near eye (toward the nose)
    and on behind the eyeball, at about 35 degrees to the side of the head."""
    col = kit.col
    _bench(kit, parts, pad=True)
    fwd, up = A["fwd"], A["up"]
    eye = _near_one(kit, parts, lambda p: p.part == "eye")
    e = np.asarray(eye.a, float)
    near = A["side"] if kit.near(A["side"]) else -A["side"]
    canthus = e + 1.9 * fwd - 0.9 * up + 0.6 * near
    d = -0.72 * fwd - 0.3 * near - 0.5 * up
    d /= np.linalg.norm(d)
    kit.syringe(canthus + 2.5 * d, d, col, needle=12, barrel=30, r=2.9)
    if opts.get("target"):
        kit.parts.append(T.Part(T.ELL, "target", tuple(canthus), (1.3, 1.3, 1.3), k=1e-3))


def _intranasal(kit, parts, strokes, A, opts):
    """Scruffed and held upright, the head tilted back, a pipette letting a drop fall onto the nostrils."""
    col = kit.col
    _glove(kit, A, out=(1.0, 0.15), arm=(-1.0, 0.3, -0.35))
    nose, fwd, up = A["nose"], A["fwd"], A["up"]
    near = A["side"] if kit.near(A["side"]) else -A["side"]
    drop = nose + 2.9 * fwd + 0.6 * up
    kit.parts.append(T.Part(T.ELL, "liquid", tuple(drop), (1.7, 1.9, 1.7), k=0.3))
    tip = drop + 2.7 * fwd + 0.5 * up
    d = -(fwd + 0.25 * up + 0.35 * near)
    d /= np.linalg.norm(d)
    seg = [(0.0, 7.0, 0.9), (7.0, 14.0, 1.7), (14.0, 20.0, 2.6), (20.0, 24.0, 3.6)]

    def pip():
        for s0, s1, w in seg:                        # the tip, in steps, to its collar
            kit.rod([tip - s0 * d, tip - s1 * d], col["tip"], w, cap="butt", px=2.0)
        kit.rod([tip - 24 * d, tip - 38 * d], col["pipette"], 5.0, cap="butt")
        kit.rod([tip - 38 * d, tip - 62 * d], col["pipette"], 8.5, cap="round")
        kit.rod([tip - 50 * d + 4.5 * near, tip - 50 * d + 8.5 * near], col["plunger"], 2.2)
        kit.rod([tip - 62 * d, tip - 68 * d], col["plunger"], 3.0, cap="butt")
        kit.rod([tip - 68 * d, tip - 71 * d], col["plunger"], 6.0, cap="round")
    kit.group(pip, kit.z([tip, tip - 70 * d]))
    tb, pts = A["tail_base"], [A["tail_base"]]
    for i in range(12):
        a = math.radians(-100 + 11 * i)
        pts.append(pts[-1] + 6.2 * _v(math.cos(a), math.sin(a), 0.15))
    retail(parts, pts)


def _tail_suspension(kit, parts, strokes, A, opts):
    """Hung by the tail from a bar with a strip of tape near its tip, the body hanging, limbs splayed."""
    col = kit.col
    tb = A["tail_base"]
    hold = tb + _v(0, 74, 0)
    retail(parts, [tb + (hold - tb) * t for t in np.linspace(0, 1, 9)])
    bar = hold + _v(0, 7.5, 0)
    kit.parts.append(T.Part(T.BOX, "tape", tuple(hold + _v(0, 1.0, 0)), (3.6, 8.5, 2.6), r1=1.4, k=1e-3))
    span = 50.0                                      # the bar runs across the picture, its posts clear of the mouse
    kit.rod([bar + _v(-span, 0, 0), bar + _v(span, 0, 0)], col["bar"], 5.0)
    floor = min(min(p.a[1], p.b[1]) if p.kind in (T.CONE, T.CYL) else p.a[1] for p in parts) - 30
    for s in (1, -1):
        kit.rod([bar + _v(s * span, 0, 0), _v(bar[0] + s * span, floor, bar[2])], col["frame"], 5.0)
    kit.block(_v(bar[0] - span - 12, floor - 5, bar[2] - 34), _v(bar[0] + span + 12, floor, bar[2] + 34),
              col["floor"], bias=-4e4)


WHEEL = {"r": 62.0, "w": 24.0}


def _running_wheel(kit, parts, strokes, A, opts):
    """Running in a wheel: the solid back, the rungs it runs on, the open front rim, and its stand."""
    col = kit.col
    R, hw = WHEEL["r"], WHEEL["w"]
    c = _v(PERCH_X, R, 0)
    near = 1 if kit.near(_v(0, 0, 1)) else -1
    back, front = c - near * hw * _v(0, 0, 1), c + near * hw * _v(0, 0, 1)
    wall = col["wheel"]
    foot = -12.0
    kit.block(_v(c[0] - 46, foot - 5, back[2] - 26 * near), _v(c[0] + 46, foot, back[2] + 30 * near) if near > 0
              else _v(c[0] + 46, foot, back[2] - 30), col["floor"], bias=-5e4)
    for s in (-1, 1):                               # the stand's legs, from the hub down behind the wheel
        kit.tube(back - near * 4 * _v(0, 0, 1), _v(c[0] + s * 34, foot, back[2] - near * 6), 2.4, col["frame"],
                 bias=-4e4, n=16)
    kit.disc(back, _v(0, 0, 1), R + 1.5, wall, over=False, bias=-3e4)
    kit.disc(back, _v(0, 0, 1), 6, col["frame"], over=False, bias=-2.9e4)
    tail = [p for p in parts if p.part == "tail"]
    if tail:                                        # the tail lies along the wheel's curve behind the mouse
        t0 = np.asarray(tail[0].a, float)
        q0 = t0 - c
        th0 = math.atan2(q0[1], q0[0])
        rr = R - 3.0
        pts = [t0] + [c + _v(rr * math.cos(th0 - 0.055 * i), rr * math.sin(th0 - 0.055 * i), t0[2] + 0.4 * i)
                      for i in range(1, 14)]
        retail(parts, pts)
    for a in np.arange(0, 360, 9):                  # the rungs
        ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
        p0 = c + _v(R * ca, R * sa, 0)
        kit.rod([p0 - hw * _v(0, 0, 1), p0 + hw * _v(0, 0, 1)], col["frame"], 1.8, px=2.0)
    rim = [front + _v(R * math.cos(t), R * math.sin(t), 0) for t in np.linspace(0, 2 * math.pi, 97)]
    kit.rod(rim, col["frame"], 3.0, z=kit.z([front]) + 10)


HEAD_FIXED_UNDER = ("wheel", "ball", "treadmill", "none")
BALL_R = 33.0                                        # the floating ball under a head-fixed mouse
HEAD_FIXED_FLOOR = {"ball": -2 * BALL_R - 30, "treadmill": -40.0, "none": -40.0}


def _head_fixed(kit, parts, strokes, A, opts):
    """What a head-fixed mouse stands on when it is not the wheel: a floating ball in its cup, or a belt."""
    col = kit.col
    kind = opts.get("under")
    fl = HEAD_FIXED_FLOOR[kind]
    kit.block(_v(PERCH_X - 85, fl - 5, -60), _v(PERCH_X + 85, fl, 60), col["floor"], bias=-6e4)
    if kind == "ball":
        r = BALL_R
        kit.tube(_v(PERCH_X, fl, 0), _v(PERCH_X, -2 * r + 6, 0), 5.0, col["holder"], bias=-5e4, n=20)
        kit.tube(_v(PERCH_X, -2 * r - 2, 0), _v(PERCH_X, -1.55 * r, 0), 0.55 * r, col["frame"], bias=-4.5e4, r2=0.85 * r)
        kit.ball(_v(PERCH_X, -r, 0), r, col["ball"], bias=-3e4)
    elif kind == "treadmill":
        belt = _shade_of(col["frame"], -0.12)
        kit.block(_v(-92, -6, -20), _v(70, 0, 20), belt, bias=-3e4)
        for x in (-92, 70):
            kit.tube(_v(x, -3, -21), _v(x, -3, 21), 4.5, col["frame"], bias=-2.5e4, n=20)
        for x in (-80, 58):
            for z in (-17, 17):
                kit.tube(_v(x, fl, z), _v(x, -6, z), 2.2, col["holder"], bias=-5e4, n=14)


def _extras(kit, parts, strokes, A, opts):
    """What an arena can add: the path the mouse took ("track"), a novel object, a microscope objective over a
    head-fixed mouse."""
    col, place = kit.col, opts.get("place")
    if opts.get("track") and place in ("open_field", "water_maze"):
        y = POOL["level"] + 0.6 if place == "water_maze" else 0.5
        pts = [_v(-12 + 70 * math.cos(t) * (0.55 + 0.35 * math.sin(2.3 * t)), y,
                  55 * math.sin(t) * (0.7 + 0.25 * math.cos(1.7 * t))) for t in np.linspace(0.3, 5.6, 80)]
        if place == "water_maze":                   # from the wall to the platform
            bx, bz, _ = POOL["platform"]
            pts = [_v(-100 + (bx + 100) * t + 30 * math.sin(3 * t), y, 40 - (40 - bz) * t + 35 * math.sin(2 * t))
                   for t in np.linspace(0, 1, 50)]
            kit.line(pts, col["track"], 1.6, opacity=0.9, dash=(5, 3.5), z=1e9)
        else:
            kit.line(pts, col["track"], 1.6, opacity=0.9, z=1e9)
    if opts.get("object") and place == "open_field":
        kit.parts.append(T.Part(T.CYL, "object", (55, 0, -55), (55, 26, -55), 10, 8, k=1e-3, round=2.5))
    if opts.get("objective") and place == "head_fixed":
        top = A["skull"]
        kit.tube(top + _v(0, 9, 0), top + _v(0, 22, 0), 5.5, col["frame"], over=True, r2=9.0)
        kit.tube(top + _v(0, 22, 0), top + _v(0, 70, 0), 11.0, col["frame"], over=True)
        kit.tube(top + _v(0, 48, 0), top + _v(0, 53, 0), 11.4, col["track"], over=True)


_PROC_FN = {"head_fixed": _head_fixed, "extras": _extras, "stereotaxic": _stereotaxic, "tail_vein": _tail_vein, "ip_injection": _ip_injection, "gavage": _gavage,
            "tail_suspension": _tail_suspension, "running_wheel": _running_wheel, "sc_injection": _sc_injection,
            "im_injection": _im_injection, "retro_orbital": _retro_orbital, "intranasal": _intranasal}
PROC_PARTS = ("frame", "pad", "glove", "syringe", "liquid", "needle", "plunger", "tape", "tube", "cone", "tubing",
              "target", "vein", "ball", "probe", "bar", "belly", "sleeve", "cuff", "track", "object", "pipette", "tip")


def procedure(kind, parts, strokes, yaw, pitch, colors, opts=None):
    """The props of a procedure round a posed mouse: adds its solid parts to parts and its rods to strokes, and
    returns the faces [under], [over]."""
    kit = _Kit(yaw, pitch, dict(colors))
    _PROC_FN[kind](kit, parts, strokes, anchors(parts), dict(opts or {}))
    parts += kit.parts
    strokes += kit.strokes()
    return kit.under, kit.over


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
    if p.st.dark:                                    # the tank steps back on a dark ground
        cols.update({k: v for k, v in DARK_PROPS.items() if k in ("floor", "wall", "edge", "water")})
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


def posed(pose, build="mouse", **over):
    """The rig in a named pose (POSES), turned when the pose is off its feet: parts, strokes."""
    rig = dict(POSES.get(pose, POSES["walk"]), build=build)
    rig.update(over)
    rot = rig.pop("turn", None)
    if rot:
        rig["tail_floor"] = -1e3
    parts, strokes = mouse_rig(**rig)
    if not rot:
        return parts, strokes, None
    frame = (_rotm(*rot), _v(-8, 15, 0), _v(0, 0, 0))
    turn(parts, strokes, *frame)
    return parts, strokes, frame


def _belly(frame):
    """A paler belly painted on a mouse held off its feet (where the belly is seen), in the rig's own axes."""
    M, pv, to = frame

    def fn(xyz):
        q = (xyz - to) @ M + pv
        return (q[:, 1] < 10.5) & (q[:, 0] > -38) & (q[:, 0] < 40)
    return (("body", "belly", fn),)


@lru_cache(maxsize=64)
def _mouse_body(pose, yaw, pitch, size, cols, line_w, place="none", head="none", shade=DEFAULT_SHADE, build="mouse",
                opts=()):
    opts = dict(opts)
    under_fix = opts.get("under", "wheel") if place == "head_fixed" else None
    under_fix = under_fix if under_fix in HEAD_FIXED_UNDER else "wheel"
    over = {}
    if place == "tail_vein" and pose == "walk":      # crouched in the tube, the tail straight out behind
        over.update(gait=0.1, tail=(-11, 0), lie=1.5)
    if place in PERCH and under_fix not in ("treadmill", "none"):   # on a rod, a wheel or a ball: feet on its curve
        over.update(perch=BALL_R if under_fix == "ball" else PERCH[place], tail_floor=-1e3)
    elif place == "water_maze":          # swimming: the tail floats at the surface
        over.update(tail_floor=POOL["level"] - 0.5)
    elif place == "head_fixed":          # on a belt: the tail hangs over its end
        over.update(tail_floor=-1e3 if under_fix == "treadmill" else 1.5)
    parts, strokes, frame = posed(pose, build, **over)
    if place == "head_fixed" and head not in ("fiber", "electrode"):
        head = "headplate"
    if head in ("fiber", "electrode", "headplate"):
        implant(parts, strokes, head, posts=place == "head_fixed",
                floor=HEAD_FIXED_FLOOR.get(under_fix, -2 * PERCH["head_fixed"] - 8))
    if place == "head_fixed" and opts.get("spout", True) is not False:     # the lick spout before the mouth
        hd = next(p for p in parts if p.part == "nose")
        nz = np.array(hd.a, float)
        strokes.append(([nz + _v(2.5, -3.5, 0), nz + _v(9, -6, 0), nz + _v(36, -12, 0)], "spout", 3.4))
    extra, rings = scene_parts(place)
    parts += extra
    strokes += rings
    if place in PROCEDURES:
        under, over = procedure(place, parts, strokes, yaw, pitch, cols, opts)
    elif place == "head_fixed" and under_fix != "wheel":
        under, over = procedure("head_fixed", parts, strokes, yaw, pitch, cols, dict(opts, under=under_fix))
    else:
        under, over = scene(place, yaw, pitch, {k: v for k, v in cols if k in SCENE_COLORS})
    if place in ("open_field", "water_maze", "head_fixed") and (opts.get("track") or opts.get("object")
                                                                or opts.get("objective")):
        u2, o2 = procedure("extras", parts, strokes, yaw, pitch, cols, dict(opts, place=place))
        under, over = under + u2, over + o2
    if place in ("open_field", "cage", "plus_maze"):   # on a floor the mouse casts its shadow (softly, under it)
        floor = dict(cols).get("bedding" if place == "cage" else "floor", "#EEEBE6")
        L, C, h = S.to_oklch(floor)
        tone = S.from_oklch(max(L - 0.12, 0.3) if L > 0.5 else max(L - 0.09, 0.14), C + 0.01, h)
        under += [dict(f, fill=tone, opacity=0.85, bias=-5e3) for f in T.ground_shadow(parts, skip=("tail", "object"))]
    body, W, H = T.draw_body(parts, dict(cols), yaw=yaw, pitch=pitch, size=size, line_w=line_w,
                             no_folds=("tail", "implant", "ferrule", "water", "cone", "glove", "cuff", "sleeve",
                                       "tape", "target", "object"),
                             strokes=strokes, under=under,
                             over=over, patterns=_belly(frame) if frame else (),
                             folds=0.55 if frame else 1.0, shade=shade, group=True)
    return body, W, H


RAT_COLORS = dict(MOUSE_COLORS, body="#ECE8E1", eye="#A3313B", tail="#E8BDB2")     # albino: white, with red eyes


PLACES = {"arena": "open_field", "home_cage": "cage", "epm": "plus_maze", "elevated_plus_maze": "plus_maze",
          "morris_water_maze": "water_maze", "mwm": "water_maze", "pool": "water_maze", "wheel": "head_fixed",
          "treadmill": "head_fixed", "head_fixed_wheel": "head_fixed", "rota_rod": "rotarod",
          "stereotax": "stereotaxic", "stereotactic": "stereotaxic", "stereotaxic_frame": "stereotaxic",
          "stereotaxic_surgery": "stereotaxic", "stereotaxic_injection": "stereotaxic", "iv": "tail_vein",
          "tail_vein_injection": "tail_vein", "restrainer": "tail_vein", "ip": "ip_injection",
          "intraperitoneal": "ip_injection", "intraperitoneal_injection": "ip_injection", "oral_gavage": "gavage",
          "tst": "tail_suspension", "tail_suspension_test": "tail_suspension", "wheel_running": "running_wheel",
          "exercise_wheel": "running_wheel", "voluntary_wheel": "running_wheel", "sc": "sc_injection",
          "subcutaneous": "sc_injection", "s.c.": "sc_injection", "subcutaneous_injection": "sc_injection",
          "im": "im_injection", "intramuscular": "im_injection", "i.m.": "im_injection",
          "intramuscular_injection": "im_injection", "ro": "retro_orbital", "retroorbital": "retro_orbital",
          "retro_orbital_injection": "retro_orbital", "retrobulbar": "retro_orbital", "in": "intranasal",
          "i.n.": "intranasal", "nasal": "intranasal", "intranasal_instillation": "intranasal",
          "intranasal_dosing": "intranasal"}
OPTS = ("tool", "target", "under", "objective", "spout", "track", "object")


def _opts(p):
    """A procedure's or an arena's options from the pose, hashable for the cache."""
    out = []
    for k in OPTS:
        if k in p.p and p.p[k] is not None:
            v = p.p[k]
            out.append((k, v if isinstance(v, bool) else str(v).strip().lower()))
    return tuple(out)


def _mouse3d(p, build="mouse"):
    if not T.available():
        return _fallback(p, build, NO_LIBS)
    pose = str(p.p.get("pose") or "walk")
    place = str(p.p.get("scene") or "none").strip().lower().replace("-", "_").replace(" ", "_")
    place = PLACES.get(place, place)
    place = place if place in SCENES or place in PROCEDURES else "none"
    if "pose" not in p.p:                        # the pose a scene implies
        pose = {"water_maze": "swim", "rotarod": "grip", "head_fixed": "grip", **PROC_POSE}.get(place, pose)
    head = str(p.p.get("implant") or "none")
    view = str(p.p.get("view") or "3/4")
    yaw, pitch = VIEWS.get(view, VIEWS["3/4"])
    if place != "none" and "view" not in p.p:   # an arena is seen from above and to one side; a rod nearly level
        yaw, pitch = {"rotarod": (-20, 10), "head_fixed": (-35, 15), "water_maze": (-35, 38),
                      **PROC_VIEW}.get(place, (-35, 32))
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
    cols["belly"] = S.tone(cols["body"], .06, chroma=.7)
    cols.update({k: v for k, v in SCENE_COLORS.items() if k not in cols})
    cols.update({k: v for k, v in PROC_COLORS.items() if k not in cols})
    if p.st.dark:                                # props step back on a dark ground (DARK_PROPS)
        cols.update({k: v for k, v in DARK_PROPS.items() if k in cols})
    cols["cuff"] = cols["glove"]
    own = p.p.get("colors") if isinstance(p.p.get("colors"), dict) else {}
    for k, v in own.items():
        if k in cols:
            cols[k] = S.resolve_color(str(v), p.st, "organism")
    if p.p.get("light"):                         # the light carried by the fibre (a colour, or true for blue)
        cols["fiber"] = S.resolve_color(str(p.p["light"]), p.st, "accent") if p.p["light"] is not True else "#3F86D0"
    if "cuff" not in own:                       # the glove's cuff, a deeper tone of the glove
        cols["cuff"] = _shade_of(cols["glove"], -0.08)
    if p.p.get("liquid") and "liquid" not in own:    # what a syringe holds
        cols["liquid"] = S.resolve_color(str(p.p["liquid"]), p.st, "liquid")
    size = int(max(260, min(900, 2.2 * max(p.w, p.h))))
    body, W, H = _mouse_body(pose, yaw, pitch, size, tuple(sorted(cols.items())), max(0.8, size / 520), place, head,
                             _shade(p), build, _opts(p))
    _place(p, body, W, H)


G.glyph("mouse_3d", "organisms", "Mouse (3D, any pose and view)", 90, 55, "organism",
        aliases=("mouse_toon", "mouse3d"))(_mouse3d)
G.glyph("rat_3d", "organisms", "Rat (3D, any pose and view)", 100, 55, "organism",
        aliases=("rat_toon", "rat3d"))(lambda p: _mouse3d(p, "rat"))
for _n in ("mouse_3d", "rat_3d"):
    G.GLYPHS[_n].extra["parts"] = ["body", "ear", "paw", "tail", "nose", "eye", "whisker", "floor", "wall", "bedding",
                                   "rod", "wheel", "water", "holder", *PROC_PARTS]
G.GLYPHS["structure"].extra["parts"] = ["e1", "e2", "e3", "ligand"]
