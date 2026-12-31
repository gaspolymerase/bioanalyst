"""Working models: compartments as bands (outside to inside: extracellular, the membrane, the cytoplasm, organelles,
the nucleus) with each entity in its band, a plain left-to-right chain ("flow") for conceptual models, one closed
cell outline with the membrane proteins on its border ("closed"), or a series of states of one scene ("states").
Entities named as a cycle are set on a ring with curved steps, in any of the scenes.

Placement is deterministic: entities are ranked along the relations (longest path from the sources, cycles broken
where found), then within each band ordered and spaced so that related entities line up (barycentre sweeps), which
gives the vertical signalling column readers expect: ligand over receptor over kinase over transcription factor over
gene. Relations are curves from edge to edge; hypothesised ones are dashed and carry a question mark; a key of the
relation types used is set under the figure.
"""

import copy
import math
import re

from .. import glyphs as G
from .. import styles as S
from ..spec import COMPARTMENTS, RELATIONS
from ..svg import Doc, esc, f, measure, wrap
from .common import (
    callouts,
    MARGIN,
    Ctx,
    _equil,
    badge_row,
    brace,
    bus,
    clip_to_box,
    elbow,
    ends_clear_of_labels,
    glyph_size,
    is_gene_label,
    legend,
    ortho_route,
    pack_1d,
    seg_rect,
    rel_key_items,
    relation,
    step_badge,
    u_route,
)

OUTSIDE_ROLES = {"ligand", "small_molecule", "drug", "pathogen", "antibody"}
TEXT_GLYPHS = {"box", "text"}


def _genes_on_dna(spec):
    """A DNA entity that is expressed (or expresses), or that a transcription factor acts on, is a gene: drawn as the
    corpus draws one, a box on the DNA line with a bent arrow (Cell Rep PMC12003058), not as a free-floating helix."""
    tfs = {e["id"] for e in spec.get("entities", []) if e["glyph"] == "tf"}
    expr = {r[k] for r in spec.get("relations", []) if r.get("type") == "expresses" for k in ("from", "to")}
    expr |= {r["to"] for r in spec.get("relations", []) if r["from"] in tfs}
    if not any(e["glyph"] == "dna" and e["id"] in expr for e in spec.get("entities", [])):
        return spec
    spec = dict(spec)
    spec["entities"] = [dict(e, glyph="gene") if e["glyph"] == "dna" and e["id"] in expr else e
                        for e in spec["entities"]]
    return spec


def layout(doc, spec, W):
    spec = _genes_on_dna(spec)
    if spec.get("layout") == "states" and spec.get("states"):
        return _states(doc, spec, W)
    return _scene(_ctx(doc, spec), W)


def _ctx(doc, spec):
    ctx = Ctx(doc, spec)
    ctx.ghost = set(spec.get("_ghost") or ())       # laid out but not drawn: absent from this state of a series
    ctx.pending = []                                # relations drawn but not yet added: their labels come last
    ctx.ring_paths = []
    return ctx


def _scene(ctx, W):
    spec = ctx.spec
    lay = spec.get("scene") if spec.get("layout") == "states" else spec.get("layout")
    if lay == "closed":
        return _closed(ctx, W)
    if lay == "cartoon":
        return _cartoon(ctx, W)
    if lay == "flow" or not spec.get("compartments") and not any(
            G.GLYPHS.get(e["glyph"], G.GLYPHS["protein"]).membrane for e in spec["entities"]):
        return _flow(ctx, W)
    return _cell(ctx, W)


# ------------------------------------------------------------------ shared
def _ranks(ents, rels):
    """Longest-path rank of every entity along the relations (cycles broken by DFS order)."""
    ids = [e["id"] for e in ents]
    out = {i: [] for i in ids}
    for r in rels:
        if r["from"] in out and r["to"] in out and r["from"] != r["to"]:
            out[r["from"]].append(r["to"])
    state, order, back = {}, [], set()

    def dfs(u):
        state[u] = 1
        for v in out[u]:
            if state.get(v) == 1:
                back.add((u, v))
            elif not state.get(v):
                dfs(v)
        state[u] = 2
        order.append(u)

    for i in ids:
        if not state.get(i):
            dfs(i)
    rank = {i: 0 for i in ids}
    for u in reversed(order):
        for v in out[u]:
            if (u, v) not in back:
                rank[v] = max(rank[v], rank[u] + 1)
    return rank, back


def _k(W):
    return max(.8, min(1.6, W / 340))


def _kk(ctx, W):
    """The scale of the drawing: by the page width, unless the caller set it (a state of a series is drawn at the
    scale of the whole figure, not of its narrow column)."""
    return ctx.spec.get("_k") or _k(W)


def _soft(st):
    """The light grey of walls, wall proteins and module boxes where black is kept for text and arrows."""
    return S.mix(st.ink, st.bg, .675)


def _special(r):
    """A relation that is not one line between two entities: it ends on another relation, or gathers sources."""
    return bool(r.get("to_relation") or r.get("from_all"))


def _lay_rels(rels):
    """The relations as the placement reads them: one that ends on another relation stands before that relation's
    product, and one with several sources is a relation from each of them."""
    by = {r["id"]: r for r in rels}
    out = []
    for r in rels:
        if r.get("to_relation"):
            t = by.get(r["to"])
            if t is not None and not t.get("to_relation"):
                out.append(dict(r, to=t["to"]))
                if t["from"] != r["from"] and not t.get("from_all"):
                    out.append(dict(r, to=t["from"]))
        elif r.get("from_all"):
            out.extend(dict(r, **{"from": i}) for i in r["from_all"])
        else:
            out.append(r)
    return out


def _keyed(rels, nodes):
    """The relations drawn (both ends present), for the key."""
    return [r for r in rels if r["from"] in nodes and (r["to"] in nodes or r.get("to_relation"))]


def _lab_kw(ctx):
    """How a relation's label is set: in the plain manner black regular type at label size, elsewhere the small
    grey italic."""
    st = ctx.st
    if st.card == "plain" or getattr(ctx, "lab_plain", False):      # (and in a cartoon, whatever the style)
        return {"label_size": st.font_size, "label_italic": False, "label_color": st.ink}
    return {}


def _lab_size(ctx):
    return ctx.st.font_size if ctx.st.card == "plain" or getattr(ctx, "lab_plain", False) else ctx.st.small_size


def _step(ctx, r, g):
    """A relation's step number at the start of its line: ringed, on a filled disc, or plain."""
    doc, st = ctx.doc, ctx.st
    n = r.get("step")
    mode = ctx.spec.get("numbering") or (st.step_number if st.step_number != "none" else "circle")
    sid = f"step-{r['id']}"
    if not n or mode == "none" or ctx.hidden(sid) or not g.get("start"):
        return
    rad = max(4.0, st.font_size * .62) * getattr(ctx, "step_k", 1)
    (x0, y0), (ux, uy) = g["start"], g["u0"]
    cx, cy = ctx.at(sid, x0 + ux * (rad + 1), y0 + uy * (rad + 1))
    if mode == "plain":
        cx, cy = cx + uy * rad * 1.2, cy - abs(ux) * rad * 1.2
        body = doc.text(cx, cy, str(n), size=st.font_size, weight="bold", eid=f"lbl-{sid}")
    else:
        body = step_badge(doc, cx, cy, n, r=rad, filled=mode == "badge")
    doc.add("relations", f'<g id="{esc(sid)}" class="sc-el sc-step" data-kind="step" data-label="{esc(str(n))}">'
                         f'{body}</g>')
    doc.box(sid, cx - rad, cy - rad, 2 * rad, 2 * rad, kind="step", label=str(n))


_WEIGHTS = {"hairline": .35, "light": .5, "thin": .5, "regular": .75, "normal": .75, "medium": .75, "bold": 1.0,
            "heavy": 1.0, "strong": 1.0, "thick": 1.4}


def _heavy(st, w):
    """The style with its arrows drawn w pt heavy and their heads solid and as much larger; st itself when w is
    not a weight."""
    w = _WEIGHTS.get(str(w).lower().strip(), w)
    try:
        w = max(.25, min(3.0, float(w)))
    except (TypeError, ValueError):
        return st
    if abs(w - st.line) < .02:
        return st
    st2 = copy.copy(st)
    st2.line = w
    st2.arrow_size = max(2.4, st.arrow_size * (.55 + .45 * w / max(st.line, .1)))
    st2.arrow_head = f"solid{round(w * 100)}"       # (a solid head; and a marker of its own in the document)
    return st2


def _path_hits(path, rects, pad=1.0):
    """How many of the rects (x0, y0, x1, y1) a line runs through."""
    pts = _dense(path, 2.0)
    return sum(1 for q in rects if any(q[0] - pad < x < q[2] + pad and q[1] - pad < y < q[3] + pad for x, y in pts))


def _turn(a, b, order, hp, rmax):
    """The line of a relation told its route: from box a across and then down or up into box b ("hv"), or down or
    up and then across ("vh"), with one wide round turn. Straight where the two line up."""
    ax, ay, bx, by = a["x"], a["y"], b["x"], b["y"]
    sx, sy = (1 if bx >= ax else -1), (1 if by >= ay else -1)

    def straight(p, q):       # (the two too close for that: the plain line between them)
        if (q[0] - p[0]) * (bx - ax) + (q[1] - p[1]) * (by - ay) > 4:
            return [p, q]
        return [clip_to_box(ax, ay, a["w"], a["h"], bx, by), clip_to_box(bx, by, b["w"], b["h"], ax, ay, pad=hp)]
    if order == "hv":
        p0, c, p1 = (ax + sx * (a["w"] / 2 + 1.5), ay), (bx, ay), (bx, by - sy * (b["h"] / 2 + hp))
        if abs(bx - ax) <= a["w"] / 2 + 2:
            return straight((bx, ay + sy * (a["h"] / 2 + 1.5)), p1)
        if abs(by - ay) <= b["h"] / 2 + hp + 2:
            return straight(p0, (bx - sx * (b["w"] / 2 + hp), ay))
    else:
        p0, c, p1 = (ax, ay + sy * (a["h"] / 2 + 1.5)), (ax, by), (bx - sx * (b["w"] / 2 + hp), by)
        if abs(by - ay) <= a["h"] / 2 + 2:
            return straight((ax + sx * (a["w"] / 2 + 1.5), by), p1)
        if abs(bx - ax) <= b["w"] / 2 + hp + 2:   # b stands over or under a: from nearer a's end, if a has one
            x0 = bx - sx * (b["w"] / 2 + hp + rmax + 1)
            if abs(x0 - ax) > a["w"] / 2 - 2 or abs(by - ay) < a["h"] / 2 + b["h"] / 2 + 3:
                return straight(p0, (ax, by - sy * (b["h"] / 2 + hp)))
            p0, c = (x0, p0[1]), (x0, by)
    r = min(rmax, math.dist(p0, c) * .9, math.dist(c, p1) * .9)
    if r < 1:
        return [p0, c, p1]
    u0 = ((p0[0] - c[0]) / math.dist(p0, c), (p0[1] - c[1]) / math.dist(p0, c))
    u1 = ((p1[0] - c[0]) / math.dist(p1, c), (p1[1] - c[1]) / math.dist(p1, c))
    o = (c[0] + (u0[0] + u1[0]) * r, c[1] + (u0[1] + u1[1]) * r)
    arc = [(o[0] - u1[0] * r * math.cos(t) - u0[0] * r * math.sin(t),
            o[1] - u1[1] * r * math.cos(t) - u0[1] * r * math.sin(t)) for t in (i * math.pi / 16 for i in range(9))]
    return [p0] + arc + [p1]


def _m7_way(r, a, b, hp, rmax):
    """How a relation told its route runs from box a to box b, as keywords of _emit. "hv" / "vh": one turn with
    a round corner; with "sweep" the whole turn is one curve (a quarter of an oval); "loop": it leaves a and
    enters b on the same side in one round bow, "bend" of its length deep (to the right of its way; negative:
    to the left)."""
    rt = r.get("route")
    ax, ay, bx, by = a["x"], a["y"], b["x"], b["y"]
    if rt == "loop":
        bend = r.get("bend") if r.get("bend") is not None else .3
        L = math.hypot(bx - ax, by - ay) or 1
        nx, ny = -(by - ay) / L * (1 if bend >= 0 else -1), (bx - ax) / L * (1 if bend >= 0 else -1)
        if abs(nx) >= abs(ny):            # out of the side of each
            sg = 1 if nx >= 0 else -1
            p0, p1 = (ax + sg * (a["w"] / 2 + 1.5), ay), (bx + sg * (b["w"] / 2 + hp), by)
            d0, d1 = (sg, 0), (-sg, 0)
        else:                             # out of the top or the foot of each
            sg = 1 if ny >= 0 else -1
            p0, p1 = (ax, ay + sg * (a["h"] / 2 + 1.5)), (bx, by + sg * (b["h"] / 2 + hp))
            d0, d1 = (0, sg), (0, -sg)
        dd = math.dist(p0, p1) or 1
        reach = max(abs(bend) * L, 4.0) / .75         # (a cubic's bow is three quarters of its handles)
        return {"route": (p0, p1, d0, d1), "bend": reach / (dd * .9) - .25}
    if r.get("sweep") and rt in ("hv", "vh"):
        sx, sy = (1 if bx >= ax else -1), (1 if by >= ay else -1)
        if rt == "hv":
            p0, p1 = (ax + sx * (a["w"] / 2 + 1.5), ay), (bx, by - sy * (b["h"] / 2 + hp))
            d0, d1 = (sx, 0), (0, sy)
        else:                             # (from the part of a's top or foot nearer b: the middle is left free)
            p0 = (ax + sx * min(a["w"] * .3, abs(bx - ax) * .2), ay + sy * (a["h"] / 2 + 1.5))
            p1 = (bx - sx * (b["w"] / 2 + hp), by)
            d0, d1 = (0, sy), (sx, 0)
        if (p1[0] - p0[0]) * sx > 3 and (p1[1] - p0[1]) * sy > 3:
            dd = math.dist(p0, p1)
            reach = .58 * (abs(p1[0] - p0[0]) + abs(p1[1] - p0[1])) / 2
            return {"route": (p0, p1, d0, d1), "bend": reach / (dd * .9) - .25}
    return {"route": ("poly", _turn(a, b, rt, hp, rmax))}


def _bowed(a, b, bend, hp):
    """The ends and the bow of a relation told how far it bends: its middle `bend` of its length off the straight
    line, to the right of the way it runs (to the left when negative). Returns (ends, bend for relation())."""
    L = math.hypot(b["x"] - a["x"], b["y"] - a["y"]) or 1
    m = ((a["x"] + b["x"]) / 2 - (b["y"] - a["y"]) * 2 * bend, (a["y"] + b["y"]) / 2 + (b["x"] - a["x"]) * 2 * bend)
    if abs(bend) < .02:
        m = (b["x"], b["y"])
    p0 = clip_to_box(a["x"], a["y"], a["w"], a["h"], *m)
    p1 = clip_to_box(b["x"], b["y"], b["w"], b["h"], *(m if abs(bend) >= .02 else (a["x"], a["y"])), pad=hp)
    L = math.dist(p0, p1) or 1
    return (p0, p1), 2 * bend * L / min(L * .32, 28)


def _m8_bow(a, b, bend, hp):
    """A relation told how far it bends, as keywords of _emit. The bow's far point lies off the middle of the
    straight way, `bend` of its length times two to the right (so the bow's own middle is `bend` off); the line
    leaves the middle of the side of a that faces that point and meets the middle of the side of b that faces
    it, heading into b. (Clipping the ends toward the far point put the head on a corner of a wide name,
    running past it.)"""
    A, B = (a["x"], a["y"]), (b["x"], b["y"])
    if abs(bend) < .05:
        ends, bnd = _bowed(a, b, bend, hp)
        return {"ends": ends, "bend": bnd}
    C = ((A[0] + B[0]) / 2 - (B[1] - A[1]) * 2 * bend, (A[1] + B[1]) / 2 + (B[0] - A[0]) * 2 * bend)

    def face(box, pad):               # the middle of the side of a box that looks at the bow's far point
        dx, dy = C[0] - box["x"], C[1] - box["y"]
        if abs(dx) >= abs(dy):
            return (box["x"] + (box["w"] / 2 + pad) * (1 if dx >= 0 else -1), box["y"])
        return (box["x"], box["y"] + (box["h"] / 2 + pad) * (1 if dy >= 0 else -1))
    p0, p1 = face(a, 1.5), face(b, hp)
    l0, l1, dd = math.dist(p0, C), math.dist(C, p1), math.dist(p0, p1)
    if l0 < 1 or l1 < 1 or dd < 3:
        ends, bnd = _bowed(a, b, bend, hp)
        return {"ends": ends, "bend": bnd}
    d0, d1 = ((C[0] - p0[0]) / l0, (C[1] - p0[1]) / l0), ((p1[0] - C[0]) / l1, (p1[1] - C[1]) / l1)
    if (p0[0] - A[0]) * d0[0] + (p0[1] - A[1]) * d0[1] <= 0 or (B[0] - p1[0]) * d1[0] + (B[1] - p1[1]) * d1[1] <= 0:
        ends, bnd = _bowed(a, b, bend, hp)      # (the far point lies over one of the boxes: the plain bow)
        return {"ends": ends, "bend": bnd}
    return {"route": (p0, p1, d0, d1), "bend": (l0 + l1) / 3 / (dd * .9) - .25}


def _m8_loops(r, a, b, hp, rmax):
    """The ways a relation told to loop may run: as deep as told, then less deep step by step, for the first
    that keeps its distance from every name it passes."""
    bend = r.get("bend") if r.get("bend") is not None else .3
    return [_m7_way(dict(r, bend=bend * f_), a, b, hp, rmax) for f_ in (1, .8, .62, .46, .32)]


def _least_hits(ctx, r, a, b, geoms, avoid, tries, pad=1.0, land=0.0):
    """Draw a relation each way in tries (keywords of _emit) until one runs through nothing in avoid (rects of
    things and names; pad: the distance it keeps from them; land: the last stretch of the line that is let
    off, where it lands on a line that itself runs by a name); the way that runs through fewest is kept."""
    kept = None
    for kw in tries:
        _emit(ctx, r, a, b, geoms, **kw)
        g = geoms.get(r["id"]) or {}
        path = g.get("path")
        if path and land:
            path = [q for q in _dense(path, 2.0) if math.dist(q, g["path"][-1]) > land] or path[:1]
        h = _path_hits(path, avoid, pad) if path else 99
        if kept is None or h < kept[0]:
            kept = (h, ctx.pending[-1], g)
        ctx.pending.pop()
        if not h:
            break
    ctx.pending.append(kept[1])
    geoms[r["id"]] = kept[2]
    return kept[0]


def _clear_spot(path, rects, pad):
    """The place nearest the middle of a line where a mark of half-width pad lies on none of the rects."""
    for t in (.5, .42, .58, .34, .66, .26, .74, .18, .82):
        (x, y), _u = _along(path, t)
        if not any(q[0] - pad < x < q[2] + pad and q[1] - pad < y < q[3] + pad for q in rects):
            return (x, y)
    return None


def _emit(ctx, r, a, b, geoms, **kw):
    """Draw one relation in the manner of the style and keep where its line runs. Its label and its step number
    are set afterwards (_set_labels), once everything they must keep clear of has its place."""
    g = {}
    kw.pop("label_avoid", None)
    was = ctx.doc.style
    if r.get("weight"):                   # this arrow's own weight
        ctx.doc.style = _heavy(was, r["weight"])
    plain = bool(r.get("hypothesis")) and _m8_proposed_mark(ctx) != "badge"
    types = RELATIONS
    if kw.pop("headless", False) or r.get("head") is False:       # the line alone: it merges, or was told so
        types = dict(RELATIONS, **{r["type"]: (RELATIONS.get(r["type"], ("solid",))[0], "none", "")})
    try:
        svg = relation(ctx.doc, r, a, b, types, eid=r["id"], geom=g, label="", question=not plain, **kw)
    finally:
        ctx.doc.style = was
    if g:
        geoms[r["id"]] = g
    ctx.pending.append((r, g, svg))


def _m8_cloud_room(ctx, e, x, gw):
    """How far a receptor's cloud of faint loops may spread to the left and to the right of its middle, in
    widths of the receptor: 1.16, less where the page ends (the first and the last state of a row)."""
    if not ((e.get("pose") or {}).get("ensemble") and (e.get("pose") or {}).get("loop")) or gw <= 0:
        return None
    first, last = ctx.spec.get("_ends") or (True, True)
    left = min(1.16, (x + MARGIN - 2) / gw) if first else 1.16
    right = min(1.16, (ctx.doc.w - x + MARGIN - 2) / gw) if last else 1.16
    return max(.55, left), max(.55, right)


def _m8_proposed_mark(ctx):
    """How a proposed relation is marked: "badge" (the "?" on a coloured disc), "plain" (a "?" in the type of the
    names, beside the line) or "none". The spec's "proposed_mark", else plain where the style draws plain or
    outlined cards (the journals' manner) and the badge elsewhere."""
    return ctx.spec.get("proposed_mark") or ("plain" if ctx.st.card in ("plain", "outline") else "badge")


def _m8_question(ctx, r, g):
    """A plain "?" beside the middle of a proposed relation's line (under a line that runs across, right of one
    that runs down), an element of its own (q-<relation id>) that can be moved."""
    doc, st = ctx.doc, ctx.st
    qid = f"q-{r['id']}"
    if ctx.hidden(qid):
        return
    fs = st.font_size
    path = g.get("path") or [g["mid"]]
    i = min(range(len(path)), key=lambda j: math.dist(path[j], g["mid"]))
    a_, b_ = path[max(0, i - 1)], path[min(len(path) - 1, i + 1)]
    L = math.dist(a_, b_) or 1.0
    nx, ny = -(b_[1] - a_[1]) / L, (b_[0] - a_[0]) / L
    if ny < -.01 or (abs(ny) <= .01 and nx < 0):          # the side below the line, or to its right
        nx, ny = -nx, -ny
    x, y = ctx.at(qid, g["mid"][0] + nx * fs * .75, g["mid"][1] + ny * fs * .8)
    doc.add("relations", f'<g id="{esc(qid)}" class="sc-el sc-rel-question" data-kind="rel-mark" data-mark="?">'
                         + doc.text(x, y, "?", size=fs, color=st.ink, eid=f"lbl-{qid}") + '</g>')
    doc.box(qid, x - fs * .35, y - fs * .6, fs * .7, fs * 1.2, kind="rel-mark", label="?")


def _rel_mark(ctx, r, g):
    """A relation's mark on the middle of its line ("mark": "cross"): a small crossed circle, the sign for a step
    that is blocked or the one under study. Returns its box (x0, y0, x1, y1), or None."""
    doc, st = ctx.doc, ctx.st
    mid = f"mark-{r['id']}"
    if r.get("mark") != "cross" or not g.get("mid") or ctx.hidden(mid):
        return None
    rad = max(3.0, st.font_size * .5)
    x, y = ctx.at(mid, *g["mid"])
    d = rad * .7071
    paint = doc.line_paint(st.ink, max(.5, st.line * .9))
    doc.add("relations", f'<g id="{esc(mid)}" class="sc-el sc-rel-mark" data-kind="rel-mark" data-mark="cross">'
                         f'<circle cx="{f(x)}" cy="{f(y)}" r="{f(rad)}" fill="{st.bg}" stroke="{st.ink}" '
                         f'stroke-width="{f(max(.5, st.line * .9))}"/>'
                         f'<path d="M{f(x - d)},{f(y - d)} L{f(x + d)},{f(y + d)} M{f(x - d)},{f(y + d)} '
                         f'L{f(x + d)},{f(y - d)}" {paint}/></g>')
    doc.box(mid, x - rad, y - rad, 2 * rad, 2 * rad, kind="rel-mark", label="cross")
    return (x - rad, y - rad, x + rad, y + rad)


def _dense(path, step=3.0):
    """Points every `step` pt along a line given by its corners or by samples."""
    out = [path[0]]
    for p, q in zip(path, path[1:]):
        n = max(1, int(math.dist(p, q) / step))
        out.extend((p[0] + (q[0] - p[0]) * i / n, p[1] + (q[1] - p[1]) * i / n) for i in range(1, n + 1))
    return out


def _along(pts, t):
    """The point at the part t of a line's length, and the direction of the line there."""
    seg = [math.dist(p, q) for p, q in zip(pts, pts[1:])]
    want = sum(seg) * t
    for (p, q), ln in zip(zip(pts, pts[1:]), seg):
        if want <= ln and ln > 0:
            u = want / ln
            return (p[0] + (q[0] - p[0]) * u, p[1] + (q[1] - p[1]) * u), ((q[0] - p[0]) / ln, (q[1] - p[1]) / ln)
        want -= ln
    return pts[-1], (1.0, 0.0)


def _set_labels(ctx, W, top=MARGIN):
    """Add the relations drawn so far to the figure, each with its label where it lies on nothing: not on an
    entity, a name, another label or a line. The usual places come first (over the middle of the line, then
    along it and on its other side, then a little further off, then on two lines); when none is free the label
    moves out of the crowd on a short leader. What still overlaps is kept for the checks (a box of kind
    "rel-label" per label; doc.label_hits). Returns the lowest point a label reaches."""
    doc, st = ctx.doc, ctx.st
    pend, ctx.pending = ctx.pending, []
    doc.layer("relations")
    if _m8_proposed_mark(ctx) == "plain":
        for r_, g, _s in pend:        # a proposed step's plain "?" first: the labels keep clear of it
            if r_.get("hypothesis") and g.get("mid"):
                _m8_question(ctx, r_, g)
    lsz = _lab_size(ctx)
    lk = _lab_kw(ctx)
    # where each line runs, kept for the checks (a line through a name)
    doc.rel_paths = getattr(doc, "rel_paths", []) + [(r_["id"], _dense(g["path"])) for r_, g, _s in pend
                                                      if g.get("path")]
    hard = [(b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"]) for b in doc.boxes.values()
            if b.get("kind") in ("entity", "step", "exchange", "pump")]
    hard += [(t[1], t[2], t[1] + t[3], t[2] + t[4]) for t in doc.texts if t[3] > 0]
    lines = [q for _r, g, _s in pend for q in _dense(g["path"])] if pend else []
    lines += [q for path in getattr(ctx, "ring_paths", ()) for q in _dense(path)]
    mrad = max(3.0, st.font_size * .5) + 1
    hard += [(g["mid"][0] - mrad, g["mid"][1] - mrad, g["mid"][0] + mrad, g["mid"][1] + mrad)
             for r_, g, _s in pend if r_.get("mark") and g.get("mid")]
    rad = max(4.0, st.font_size * .62) * getattr(ctx, "step_k", 1) + 1
    hard += [(g["start"][0] + g["u0"][0] * rad - rad, g["start"][1] + g["u0"][1] * rad - rad,
              g["start"][0] + g["u0"][0] * rad + rad, g["start"][1] + g["u0"][1] * rad + rad)
             for r_, g, _s in pend if r_.get("step") and g.get("start")]
    low = 0.0
    hits = getattr(doc, "label_hits", [])
    doc.label_hits = hits

    def cost(B, leader=None):
        c = 0.0
        for q in hard:
            ox, oy = min(B[2], q[2]) - max(B[0], q[0]) + 2, min(B[3], q[3]) - max(B[1], q[1]) + 1
            if ox > .5 and oy > .5:                 # (a label keeps a little air round it)
                c += 20 + ox * oy
        c += 4 * sum(1 for x, y in lines if B[0] - 1 <= x <= B[2] + 1 and B[1] - 1 <= y <= B[3] + 1)
        c += 1e3 * (max(0, MARGIN - B[0]) + max(0, B[2] - (W - MARGIN)) + max(0, top - B[1]))
        if leader:
            (x0, y0), (x1, y1) = leader
            for i in range(1, 8):
                x, y = x0 + (x1 - x0) * i / 8, y0 + (y1 - y0) * i / 8
                c += 30 * sum(1 for q in hard if q[0] <= x <= q[2] and q[1] <= y <= q[3])
        return c

    for r, g, svg in pend:
        lbl = ctx.label(r["id"], r.get("label", ""))
        lid = f"lbl-{r['id']}"
        extra = ""
        if lbl and g.get("path") and not ctx.hidden(lid):
            path = _dense(g["path"])
            head = RELATIONS.get(r["type"], ("solid", "arrow", ""))[1]
            gap = 8 if r.get("hypothesis") else (5.5 if head == "equil" else 3.5)
            one = lbl.split("\n") if "\n" in lbl else [lbl]         # (a break the author set is kept)
            two = wrap(lbl, max(measure(lbl, lsz) * .56, 5 * lsz), lsz) if measure(lbl, lsz) > 7 * lsz \
                and len(one) == 1 else one
            told = {"left": (-1.0, 0.0), "right": (1.0, 0.0), "above": (0.0, -1.0),
                    "below": (0.0, 1.0)}.get(r.get("label_side"))

            def box(p, n, off, lines_):
                tw, th = max(measure(t_, lsz) for t_ in lines_), len(lines_) * lsz * 1.18
                d = off + abs(n[0]) * tw / 2 + abs(n[1]) * th / 2
                cx, cy = p[0] + n[0] * d, p[1] + n[1] * d
                return (cx - tw / 2, cy - th / 2, cx + tw / 2, cy + th / 2)

            def sides(u):
                n = (u[1], -u[0])
                if told:                            # the side the spec names, and no other
                    return (told,)
                if abs(u[0]) >= abs(u[1]):          # a line across: over it first (under a loop that dips)
                    first = n if (n[1] < 0) != bool(g.get("below")) else (-n[0], -n[1])
                else:                               # an upright line: to its right first
                    first = n if n[0] > 0 else (-n[0], -n[1])
                return first, (-first[0], -first[1])
            tries = [(lines_, off) for lines_ in ((one, two) if two != one else (one,))
                     for off in (gap, gap + lsz * .9)]
            for told in ((told, None) if told else (None,)):
                best = None
                for lines_, off in tries:
                    for t in (.5, .4, .6, .3, .7):
                        p, u = _along(path, t)
                        for n in sides(u):
                            B = box(p, n, off, lines_)
                            c = cost(B)
                            if best is None or c < best[0] - 1e-6:
                                best = (c, B, lines_, None)
                        if best[0] < .5:
                            break
                    if best[0] < .5:
                        break
                if best[0] < 500:                   # (the side asked, unless the label would leave the page there)
                    break
            if best[0] >= .5 and not told:          # no free place on the line: out of the crowd, on a leader
                lines_ = two
                for t in (.5, .35, .65):
                    p, u = _along(path, t)
                    n0 = sides(u)[0]
                    dirs = [n0, (-n0[0], -n0[1])]
                    dirs += [((a_[0] + sg * u[0]) * .7071, (a_[1] + sg * u[1]) * .7071) for a_ in dirs
                             for sg in (1, -1)]
                    for dist in (1.6, 2.6, 4, 5.5, 7.5, 10, 13):
                        for n in dirs:
                            B = box(p, n, dist * lsz, lines_)
                            near = (min(max(p[0], B[0]), B[2]), min(max(p[1], B[1]), B[3]))
                            c = cost(B, (p, near)) + 1 + dist * .2
                            if c < best[0] - 1e-6:
                                best = (c, B, lines_, p)
                        if best[3] is not None and best[0] < 1.5 + dist * .2:
                            break
            c, B, lines_, anchor = best
            x, y = ctx.at(lid, (B[0] + B[2]) / 2, (B[1] + B[3]) / 2)
            dx, dy = x - (B[0] + B[2]) / 2, y - (B[1] + B[3]) / 2
            B = (B[0] + dx, B[1] + dy, B[2] + dx, B[3] + dy)
            col = S.resolve_color(r["color"], st, "activate") if r.get("color") else lk.get("label_color", st.muted)
            if anchor is not None:
                near = (min(max(anchor[0], B[0] - 1.5), B[2] + 1.5), min(max(anchor[1], B[1] - 1), B[3] + 1))
                if math.dist(anchor, near) > 3:
                    extra += (f'<path class="sc-leader" d="M{f(anchor[0])},{f(anchor[1])} L{f(near[0])},{f(near[1])}" '
                              f'{doc.line_paint(st.muted, max(.35, st.line * .6))}/>')
            extra += doc.text(x, y, "\n".join(lines_), size=lsz, color=col, italic=lk.get("label_italic", True),
                              cls="sc-rel-label", eid=lid)
            doc.box(lid, B[0], B[1], B[2] - B[0], B[3] - B[1], kind="rel-label", label=lbl,
                    leader=anchor is not None)
            if any(min(B[2], q[2]) - max(B[0], q[0]) > 1.5 and min(B[3], q[3]) - max(B[1], q[1]) > 1.5 for q in hard):
                hits.append(lid)
            hard.append(B)
            low = max(low, B[3])
        doc.add("relations", svg[:-4] + extra + "</g>" if extra else svg)
        if g:
            _step(ctx, r, g)
    for r, g, _svg in pend:           # the marks last: over the lines that end on them
        _rel_mark(ctx, r, g)
    return low


def _stretch(e):
    """How much taller than its usual proportions an entity is drawn ("stretch": 1.6: a receptor that stands tall
    over its bilayer); 1 when not given."""
    try:
        return max(.5, min(2.5, float(e.get("stretch") or 1)))
    except (TypeError, ValueError):
        return 1.0


def _rod_box(length, thick, angle):
    """The box a rod of that length and thickness takes when turned by `angle` degrees."""
    a = math.radians(angle or 0)
    return (abs(math.cos(a)) * length + abs(math.sin(a)) * thick,
            abs(math.sin(a)) * length + abs(math.cos(a)) * thick)


def _node_size(ctx, e, k, box_w=None):
    st = ctx.st
    s = ctx.scale(e["id"])
    if e["glyph"] == "_ring":            # the stand-in for the entities of a cycle: the circle they sit on
        return e["ring_w"], e["ring_h"]
    if e["glyph"] in TEXT_GLYPHS:
        lines = wrap(ctx.label(e["id"], e["label"]), box_w or 80 * k, st.font_size)
        w = max(measure(l, st.font_size) for l in lines) + 12
        return w * s, (len(lines) * st.font_size * 1.2 + 9) * s
    if e.get("shape") == "rod":
        return _rod_box(26 * k * s, 7.5 * k * s, e.get("angle", 0))
    w, h = glyph_size(e["glyph"], k * s)
    h *= _stretch(e)
    if e["glyph"] in ("dna", "gene"):
        w *= 1.2
    if e.get("count", 1) > 1:
        w += (e["count"] - 1) * w * .45
    return w, h


def _draw_entity(ctx, e, n, label_pos="below"):
    """An entity: its glyph (or text box), copies, badges, knockout, highlight and label. Returns svg."""
    doc, st = ctx.doc, ctx.st
    eid = e["id"]
    x, y, w, h = n["x"], n["y"], n["w"], n["h"]
    lbl = ctx.label(eid, e["label"])
    color = ctx.color(eid, e.get("color"), (G.GLYPHS.get(e["glyph"]) or G.GLYPHS["protein"]).role
                      if e["glyph"] not in TEXT_GLYPHS else "neutral")
    parts = []
    lab_col = S.resolve_color(e["label_color"], st, "neutral") if e.get("label_color") else None
    if e["glyph"] in TEXT_GLYPHS:
        fill = S.mix(color, st.bg, .78) if e.get("color") or st.fill != "none" else st.bg
        stroke = S.darker(color, .3) if e["glyph"] == "box" else "none"
        sw = max(st.stroke, .5)
        if st.card == "plain" and not e.get("color") and not ctx.o(eid).get("color"):
            fill, stroke = st.bg, _soft(st)      # a module in the plain manner: white, a light grey hairline
        dash = ""
        if e.get("hypothesis"):      # proposed, not seen: a dashed, heavier outline round a paler fill
            dash = f' stroke-dasharray="{st.dash}"'
            stroke, sw = doc.proposed_edge(color), sw * st.proposed_stroke
            fill = S.mix(color, st.bg, max(.78, st.proposed_tint)) if st.fill != "none" else st.bg
        if e["glyph"] == "box":
            parts.append(f'<rect x="{f(x - w / 2)}" y="{f(y - h / 2)}" width="{f(w)}" height="{f(h)}" '
                         f'rx="{f(min(st.radius * 1.5, h / 2))}" fill="{fill}" stroke="{stroke}" '
                         f'stroke-width="{f(sw)}"{dash}/>')
        tcol = lab_col or (color if e["glyph"] == "text" and (e.get("color") or ctx.o(eid).get("color")) else None)
        parts.append(doc.text(x, y, lbl, max_w=n.get("bw") or (w - 10), eid=f"lbl-{eid}", weight=st.label_weight,
                              color=tcol))
        label_pos = None
    else:
        gw, gh = glyph_size(e["glyph"], n["k"])
        gh *= _stretch(e)
        if e["glyph"] in ("dna", "gene"):
            gw *= 1.2
        cnt = e.get("count", 1)
        pose = n.get("pose", e.get("pose"))
        if e.get("angle") and e.get("shape") != "rod":
            pose = dict(pose or {}, rotate=e["angle"])
        room_ = _m8_cloud_room(ctx, e, x, gw)
        if room_:
            pose = dict(pose or {}, ensemble_room=list(room_))
        for i in range(cnt if e.get("shape") != "rod" else 0):
            ox = (i - (cnt - 1) / 2) * gw * .45
            parts.append(G.draw(doc, e["glyph"], x + ox, y, gw, gh, proposed=bool(e.get("hypothesis")),
                                color=color if i % 2 == 0 else S.darker(color, .12),
                                params=pose))
        if e.get("shape") == "rod":                  # a plain cylinder seen from the side, turned as asked
            ln, th = n.get("rod") or (26 * n["k"], 7.5 * n["k"])
            was, doc.proposed = doc.proposed, bool(e.get("hypothesis")) or doc.proposed
            parts.append(f'<rect class="sc-rod" x="{f(x - ln / 2)}" y="{f(y - th / 2)}" width="{f(ln)}" '
                         f'height="{f(th)}" rx="{f(th * .22)}" {doc.paint(color, "linear", fill_alpha=1)} '
                         f'transform="rotate({f(e.get("angle", 0))} {f(x)} {f(y)})"/>')
            doc.proposed = was
        if (e.get("pose") or {}).get("loop"):        # a loop swung out reaches past the element's own box
            lp = _LOOPS.get(str(e["pose"]["loop"]).lower(), "wide")
            there = {"wide", "close", "left"} if e["pose"].get("ghosts") and not e["pose"].get("ensemble") \
                else {lp}
            doc.reach = getattr(doc, "reach", []) + [(x - gw * (.68 if "left" in there else .5),
                                                      x + gw * (.8 if "wide" in there else .5),
                                                      y + gh * .2, y + gh * LOOP_DROP)]
            if e["pose"].get("ensemble"):     # a cloud of faint loops spreads further: it may lie over a
                rl, rr_ = room_ or (1.16, 1.16)                    # neighbour's cloud, not past the page
                doc.reach.append((x - gw * rl, x + gw * rr_, y + gh * .2, y + gh * LOOP_DROP, "cloud"))
        if e.get("callouts"):
            own = _label_rect(ctx, n, label_pos) if label_pos else None
            parts.append(callouts(doc, e["callouts"], x, y, gw, gh, eid, size=st.font_size * .85,
                                  spread=12 if len(e["callouts"]) > 2 else 0, avoid=[own] if own else (),
                                  glyph=e["glyph"], pose=n.get("pose", e.get("pose"))))
        if e.get("marks"):
            parts.append(_marks(ctx, e, x, y, gw * (1 + (cnt - 1) * .45), gh))
    if e.get("highlight"):
        parts.append(f'<ellipse cx="{f(x)}" cy="{f(y)}" rx="{f(w / 2 + 4)}" ry="{f(h / 2 + 4)}" fill="none" '
                     f'stroke="{st.color("highlight")}" stroke-width="{f(st.line * 1.6)}"/>')
    if e.get("state"):
        parts.append(badge_row(doc, e["state"], x + w * .36, y - h * .36, size=max(6.5, st.font_size * .95)))
    if e.get("knockout"):
        parts.append(G.draw(doc, "knockout", x, y, min(w, h) * .8, min(w, h) * .8))
    lab = ""
    if label_pos and lbl:
        lx, ly = ctx.at(f"lbl-{eid}", *_label_xy(n, label_pos, st))
        anchor = "start" if label_pos == "right" else "middle"
        lab = doc.text(lx, ly, lbl, anchor=anchor, eid=f"lbl-{eid}", italic=is_gene_label(e["glyph"]),
                       baseline="top" if label_pos == "below" else "middle",
                       weight=st.label_weight, max_w=_lab_w(n, label_pos), color=lab_col,
                       cls="sc-label sc-movable")
    ida = esc(eid)
    return (f'<g id="{ida}" class="sc-el sc-entity" data-kind="entity" data-glyph="{e["glyph"]}" '
            f'data-label="{esc(lbl)}">{"".join(parts)}</g>{lab}')


def _marks(ctx, e, x, y, w, h):
    """Small signs at the ends of an element (the plus and minus ends of a filament, a cut site on a bar)."""
    doc, st = ctx.doc, ctx.st
    size = max(5.0, st.font_size * .9)
    out = []
    for j, m in enumerate(e["marks"]):
        dx, dy, anc = {"start": (-w / 2 - 1.5, 0, "end"), "end": (w / 2 + 1.5, 0, "start"),
                       "top": (0, -h / 2 - size * .6, "middle"), "bottom": (0, h / 2 + size * .6, "middle")}[m["at"]]
        mid = f"{e['id']}-mark{j + 1}"
        mx, my = ctx.at(mid, x + dx, y + dy)
        out.append(f'<g id="{esc(mid)}" class="sc-el sc-mark" data-kind="mark" data-label="{esc(m["text"])}">'
                   + doc.text(mx, my, m["text"], size=size, anchor=anc, eid=f"lbl-{mid}") + '</g>')
    return "".join(out)


def _label_xy(n, pos, st):
    if pos == "right":
        ring = 6 if n["e"].get("highlight") else 0       # clear of the highlight ring
        return n["x"] + n["w"] / 2 + 3 + ring, n.get("label_y", n["y"])
    return (n["x"] + n.get("lab_dx", 0),
            n["y"] + n["h"] / 2 + 2 + (3 if n["e"].get("highlight") else 0) + n.get("lab_dy", 0))


def _lab_w(n, pos):
    """The width an entity's label wraps at: 70 pt beside the glyph, wider under it, or what the layout set."""
    if n.get("lab_w"):
        return n["lab_w"]
    return 70 if pos == "right" else max(60, n["w"] * 1.8)


def _label_rect(ctx, n, pos):
    """The box an entity's label takes (x0, y0, x1, y1), as _draw_entity sets it; None without one."""
    e, st = n["e"], ctx.st
    lbl = ctx.label(e["id"], e["label"])
    if not pos or not lbl or e["glyph"] in TEXT_GLYPHS or ctx.hidden(f"lbl-{e['id']}"):
        return None
    lx, ly = _label_xy(n, pos, st)
    o = ctx.o(f"lbl-{e['id']}")
    lx += o.get("dx", 0) or 0
    ly += o.get("dy", 0) or 0
    bold = st.label_weight == "bold"
    lines = wrap(lbl, _lab_w(n, pos), st.font_size, bold)
    tw = max(measure(t, st.font_size, bold) for t in lines)
    th = len(lines) * st.font_size * 1.18
    if pos == "right":
        return lx, ly - th / 2, lx + tw, ly + th / 2
    return lx - tw / 2, ly, lx + tw / 2, ly + th


def _comp_label_x(ctx, nodes, text, size, y_mid, x_lo, x_hi, pad=2.0):
    """Where a compartment's name can sit along its band without lying on an element or an element's name: the
    usual place at the left, else the right end, else the first clear gap between; the left when none is clear."""
    tw = measure(text, size)
    h = size * 1.2
    taken = []
    for n in nodes.values():
        taken.append((n["x"] - n["w"] / 2, n["y"] - n["h"] / 2, n["x"] + n["w"] / 2, n["y"] + n["h"] / 2))
        lr = _label_rect(ctx, n, "below")
        if lr:
            taken.append(lr)

    def free(x0):
        return all(x0 + tw + pad <= a or x0 - pad >= c or y_mid + h / 2 <= b or y_mid - h / 2 >= d
                   for a, b, c, d in taken)
    right = x_hi - tw
    for x0 in [x_lo, right] + [x_lo + k * 6.0 for k in range(1, int(max(0, right - x_lo) / 6))]:
        if x0 <= right + 0.01 and free(x0):
            return x0
    return x_lo


def _label_h(ctx, e, w, pos="below", lab_w=None):
    if e["glyph"] in TEXT_GLYPHS or not ctx.label(e["id"], e["label"]):
        return 0
    lines = wrap(ctx.label(e["id"], e["label"]), lab_w or (70 if pos == "right" else max(60, w * 1.8)),
                 ctx.st.font_size)
    return len(lines) * ctx.st.font_size * 1.18 + 3


def _neighbors(rels):
    nb = {}
    for r in rels:
        nb.setdefault(r["from"], []).append(r["to"])
        nb.setdefault(r["to"], []).append(r["from"])
    return nb


# ------------------------------------------------------------------ cell: compartments as bands
def _cell(ctx, W):
    doc, st, spec = ctx.doc, ctx.st, ctx.spec
    k = _kk(ctx, W)
    all_ents = [e for e in spec["entities"] if not ctx.hidden(e["id"])]
    all_rels = [r for r in spec["relations"] if not ctx.hidden(r["id"])]
    ents, rels, rings = _collapse_rings(ctx, all_ents, _lay_rels(all_rels), k)
    comps = list(spec["compartments"])
    types = {c["type"] for c in comps}
    has_mem = "membrane" in types or any(G.GLYPHS.get(e["glyph"], G.GLYPHS["protein"]).membrane for e in ents)
    if has_mem and "membrane" not in types:
        comps.append({"id": "membrane", "type": "membrane", "label": "Plasma membrane", "color": None})
    cid = {c["id"]: c for c in comps}

    def place(e):
        if e.get("in") in cid:
            return e["in"]
        g = G.GLYPHS.get(e["glyph"], G.GLYPHS["protein"])
        if g.membrane:
            return next(c["id"] for c in comps if c["type"] == "membrane")
        want = "extracellular" if g.role in OUTSIDE_ROLES and has_mem else "cytoplasm"
        c = next((c["id"] for c in comps if c["type"] == want), None)
        if c is None:
            comps.append({"id": want, "type": want, "label": COMPARTMENTS[want][2], "color": None})
            cid[want] = comps[-1]
            c = want
        return c

    where = {e["id"]: place(e) for e in ents}
    if has_mem and not any(c["type"] == "cytoplasm" for c in comps):
        comps.append({"id": "cytoplasm", "type": "cytoplasm", "label": "Cytoplasm", "color": None})
    if has_mem and not any(c["type"] == "extracellular" for c in comps):
        comps.append({"id": "extracellular", "type": "extracellular", "label": "Extracellular", "color": None})
    comps.sort(key=lambda c: COMPARTMENTS[c["type"]][0])
    cid = {c["id"]: c for c in comps}

    rank, back = _ranks(ents, rels)
    nodes = {}
    for e in ents:
        w, h = _node_size(ctx, e, k)
        lab = ctx.label(e["id"], e["label"]) if e["glyph"] not in TEXT_GLYPHS else ""
        lw = w + (4 + min(max(measure(l, st.font_size) for l in wrap(lab, 70, st.font_size)), 70) if lab else 0)
        nodes[e["id"]] = {"w": w, "h": h, "k": k * ctx.scale(e["id"]), "band": where[e["id"]], "e": e, "lw": lw,
                          "off": (lw - w) / 2}
    # what binds a membrane protein from inside the cell is docked under it, touching: no stem between the two
    dock = {}
    pairs = [(r["from"], r["to"]) for r in all_rels if r["type"] == "binds" and not _special(r)]
    for a_, b_ in list(spec.get("_dock") or []) + pairs + [(q, p_) for p_, q in pairs]:
        if a_ in nodes and b_ in nodes and a_ not in dock and b_ not in dock.values() and b_ not in dock \
                and cid[where[b_]]["type"] == "membrane" and cid[where[a_]]["type"] == "cytoplasm" \
                and nodes[a_]["e"]["glyph"] not in TEXT_GLYPHS:
            dock[a_] = b_
    ctx.docked = {(a_, b_) for a_, b_ in dock.items()} | {(b_, a_) for a_, b_ in dock.items()}
    for a_, b_ in dock.items():        # a rod docked on a receptor seen from the side lies along its foot, as
        if nodes[a_]["e"].get("shape") == "rod" and _side_view(nodes[b_]["e"]):       # long and as thick as a helix
            e_ = nodes[a_]["e"] = dict(nodes[a_]["e"], angle=nodes[a_]["e"].get("angle") or 62)
            nodes[a_]["rod"] = (nodes[b_]["h"] * .36 * ctx.scale(a_), min(nodes[b_]["w"], nodes[b_]["h"]) * .15)
            nodes[a_]["w"], nodes[a_]["h"] = _rod_box(*nodes[a_]["rod"], e_["angle"])
            nodes[a_]["lw"], nodes[a_]["off"] = nodes[a_]["w"], 0
    # a bare word that binds a membrane protein from outside names what sits in its pocket: set beside the
    # pocket on a short leader, not in a row of its own
    tags = {}
    for a_, b_ in pairs + [(q, p_) for p_, q in pairs]:
        if a_ in nodes and b_ in nodes and a_ not in tags and a_ not in dock and nodes[a_]["e"]["glyph"] == "text" \
                and cid[where[b_]]["type"] == "membrane" and cid[where[a_]]["type"] == "extracellular":
            tags[a_] = b_
    ctx.docked |= {(a_, b_) for a_, b_ in tags.items()} | {(b_, a_) for a_, b_ in tags.items()}
    # the side reactions of the membrane's proteins: under them (inside) and over them (outside)
    react = {}
    for i, n in nodes.items():
        if cid[where[i]]["type"] == "membrane" and (n["e"].get("exchange") or n["e"].get("pumps")):
            nbs = [j for r in rels for j in ((r["to"],) if r["from"] == i else (r["from"],) if r["to"] == i else ())]
            ins = [j for j in nbs if j in where and COMPARTMENTS[cid[where[j]]["type"]][0]
                   > COMPARTMENTS["membrane"][0]]
            shapes, along, inw, outw = _reactions(ctx, n["e"], "top", n["h"] / 2, n["w"] / 2, bool(ins),
                                                  len(ins) < len(nbs))
            react[i] = shapes
            n["react_in"], n["react_out"] = inw, outw
            n["lw"] = max(n["lw"], along)
    named = spec.get("_comp_labels") is not False and any(ctx.label(c["id"], c.get("label") or "") for c in comps)
    x0, x1 = MARGIN + (34 * k if named or "_k" not in spec else 8), W - MARGIN - 8
    maxr = max(rank.values(), default=0) or 1
    xs = {i: x0 + (x1 - x0) * (.12 + .76 * rank[i] / maxr) for i in nodes}
    nb = _neighbors(rels)
    gap = 10 * k

    # rows within a band when its entities do not fit side by side
    rows_of = {}
    for c in comps:
        mem = [i for i in nodes if nodes[i]["band"] == c["id"] and i not in dock and i not in tags]
        need = sum(nodes[i]["lw"] + gap for i in mem)
        nrows = 1 if c["type"] == "membrane" else max(1, math.ceil(need / max(1, (x1 - x0) * .92)))
        mem.sort(key=lambda i: (rank[i], i))
        rows_of[c["id"]] = [[i for j, i in enumerate(mem) if j % nrows == r] for r in range(nrows)]
    for _ in range(10):
        xs.update({a_: xs[b_] for a_, b_ in dock.items()})
        for c in comps:
            for row in rows_of[c["id"]]:
                if not row:
                    continue
                desired = []
                for i in row:
                    ns = [xs[j] for j in nb.get(i, []) if j in xs]
                    want = .35 * xs[i] + .65 * (sum(ns) / len(ns)) if ns else xs[i]
                    desired.append(want + nodes[i]["off"])          # pack the glyph with its label beside it
                pos = pack_1d(desired, [nodes[i]["lw"] for i in row], gap, x0, x1)
                for i, p in zip(row, pos):
                    xs[i] = p - nodes[i]["off"]

    xs.update({a_: xs[b_] for a_, b_ in dock.items()})
    # a receptor's posed loop hangs where a docked binder's name would go: that name is set under the loop
    hung = {a_ for a_, b_ in dock.items() if (nodes[b_]["e"].get("pose") or {}).get("loop")}
    if "_k" in spec and nodes:        # a state of a series: the scene centred in its column
        left = min(xs[i] - nodes[i]["w"] / 2 for i in nodes)
        shift = (x0 + x1) / 2 - (left + max(xs[i] - nodes[i]["w"] / 2 + nodes[i]["lw"] for i in nodes)) / 2
        if dock or spec.get("membrane") == "short":       # the drawing itself in the middle of the column, moved
            shift = (x0 + x1) / 2 - (left + max(xs[i] + nodes[i]["w"] / 2 for i in nodes)) / 2   # left only as
            over = max(xs[i] + nodes[i]["w"] / 2 + 3 + (_name_w(ctx, nodes[i]) if i not in dock else 0)
                       for i in nodes) + shift - x1                                        # far
            if over > 0:                                                                   # as its names need
                shift -= min(over, max(0, left + shift - x0))
        xs = {i: v + shift for i, v in xs.items()}
    # labels beside the glyph, unless a relation leaves toward a neighbour on that side: then below it
    side = {}
    for i in nodes:
        right = [j for j in nb.get(i, []) if j in nodes and nodes[j]["band"] == nodes[i]["band"] and xs[j] > xs[i]]
        side[i] = "below" if (right and cid[nodes[i]["band"]]["type"] != "membrane") or i in dock else "right"
        nodes[i]["side"] = side[i]
    # a crowded membrane: names go under their proteins, wrapped narrow, every other one a line lower where two
    # neighbours would still collide
    mem_row = sorted((i for i in nodes if cid[nodes[i]["band"]]["type"] == "membrane"), key=lambda i: xs[i])
    mem_lab = 0
    if mem_row and sum(nodes[i]["lw"] + gap for i in mem_row) > (x1 - x0):
        slot = (x1 - x0) / len(mem_row)
        for i in mem_row:
            n = nodes[i]
            n["lab_w"] = max(30, min(max(60, n["w"] * 1.8), slot * 1.5))
            n["lw"], n["off"] = max(n["w"], min(slot - gap, n["lab_w"])), 0
            side[i] = n["side"] = "below"
        mc = next(c for c in comps if c["type"] == "membrane")
        mlab = ctx.label(mc["id"], mc.get("label") or "") if spec.get("_comp_labels") is not False else ""
        lo = max(x0, MARGIN + 7 + measure(mlab, st.small_size)) if mlab else x0     # clear of the membrane's name
        pos = pack_1d([xs[i] for i in mem_row], [nodes[i]["lw"] for i in mem_row], gap, lo, x1)
        placed = []                  # (x0, x1, top, bottom) of the names set so far, top measured from the first line
        for i, p in zip(mem_row, pos):
            n = nodes[i]
            xs[i] = p
            lab = ctx.label(i, n["e"]["label"])
            lines = wrap(lab, n["lab_w"], st.font_size) if lab else []
            if not lines:
                continue
            tw = max(measure(t_, st.font_size) for t_ in lines)
            th = len(lines) * st.font_size * 1.18
            for dy in [0] + sorted(q[3] + 1.5 for q in placed):
                if not any(q[0] - 3 < p + tw / 2 and q[1] + 3 > p - tw / 2 and q[2] < dy + th and q[3] > dy
                           for q in placed):
                    break
            if dy:
                n["lab_dy"] = dy
            placed.append((p - tw / 2, p + tw / 2, dy, dy + th))
            mem_lab = max(mem_lab, th + dy + 3)

    # vertical: band by band
    T = 12 * k                                     # bilayer thickness
    if spec.get("membrane") == "short":            # a short piece under a protein drawn large is as much thicker
        T *= max([1.0] + [min(3.0, ctx.scale(i)) * .6 for i in nodes if cid[nodes[i]["band"]]["type"] == "membrane"])
        # (a receptor seen from the side as a bundle stands about twice as tall as its bilayer)
        T = max([T] + [n["h"] * .34 for n in nodes.values() if cid[n["band"]]["type"] == "membrane"
                       and _side_view(n["e"])])
    under = {b_: nodes[a_]["h"] + (_label_h(ctx, nodes[a_]["e"], nodes[a_]["w"]) + 3 if side[a_] == "below" else 0)
             for a_, b_ in dock.items()}
    mem_ids_ = [i for i in nodes if cid[nodes[i]["band"]]["type"] == "membrane"]
    for a_ in hung:                                # (the loop hangs about one receptor height under the bilayer)
        drop = max(0, nodes[dock[a_]]["h"] * (LOOP_DROP - _FOOT.get(nodes[dock[a_]]["e"]["glyph"], .47))
                   - nodes[a_]["h"])
        nodes[a_]["lab_dy"] = nodes[a_].get("lab_dy", 0) + drop
        under[dock[a_]] += drop
    for i in mem_ids_:                             # a posed loop hangs under the receptor whatever is docked
        if (nodes[i]["e"].get("pose") or {}).get("loop") or (nodes[i]["e"].get("pose") or {}).get("binder"):
            under[i] = max(under.get(i, 0), nodes[i]["h"] * (LOOP_DROP - .5 + (
                .05 if _own_bilayer(nodes[i]["e"], spec) else 0)) + 2)
    for i in nodes:                                # the name of a binder the pose draws at the receptor's foot
        bn = _binder_label(ctx, nodes[i]["e"])
        if bn and cid[nodes[i]["band"]]["type"] == "membrane":
            under[i] = under.get(i, 0) + len(wrap(bn, 70, st.font_size)) * st.font_size * 1.18 + 5
    mem_ids = [i for i in nodes if cid[nodes[i]["band"]]["type"] == "membrane"]
    mem_over = max([nodes[i]["h"] / 2 - T / 2 + under.get(i, 0) + nodes[i].get("react_in", 0) for i in mem_ids]
                   + [0])
    mem_up = max([nodes[i]["h"] / 2 - T / 2 + nodes[i].get("react_out", 0) for i in mem_ids] + [0])
    for i in mem_ids:
        if nodes[i].get("react_in") and side[i] == "below":
            nodes[i]["lab_dy"] = nodes[i].get("lab_dy", 0) + nodes[i]["react_in"]
    mem_over += mem_lab + (7 if mem_lab else 0)        # the names under the proteins, and room for an arrow below
    y = MARGIN + (st.title_size * 2 if spec.get("show_title") and spec.get("title") else 0)
    bands = {}
    for c in comps:
        rows = rows_of[c["id"]]
        top = y
        if c["type"] == "membrane":
            bands[c["id"]] = (y, y + T)
            for i in rows[0]:
                nodes[i]["y"] = y + T / 2 + (nodes[i]["h"] * .05 if _own_bilayer(nodes[i]["e"], spec) else 0)
                if side[i] == "right":
                    nodes[i]["label_y"] = y + T + 4 + st.font_size * .3
            y += T
            continue
        pad_top = st.font_size * 1.8 + 4
        if c["type"] in ("cytoplasm",) and has_mem:
            pad_top = max(pad_top, mem_over + 8)
        inset = c["type"] not in ("extracellular", "cytoplasm", "region", "cell")
        if inset:
            pad_top += 6
        y += pad_top
        for row in rows:
            if not row:
                continue
            rh = max(nodes[i]["h"] for i in row)
            lh = max((_label_h(ctx, nodes[i]["e"], nodes[i]["w"], "right") - nodes[i]["h"]) if side[i] == "right"
                     else _label_h(ctx, nodes[i]["e"], nodes[i]["w"]) for i in row)
            lh = max(lh, 0)
            for i in row:
                nodes[i]["y"] = y + rh / 2
            y += rh + lh + 8
        if not any(rows):
            y += 14 if "_k" not in spec or st.card != "plain" else 2
        if c["type"] == "extracellular" and has_mem:
            y += max(0, mem_up - 4)
        y += 8 if inset else 2
        bands[c["id"]] = (top, y)
        if inset:
            y += 6
    H = y + MARGIN

    for a_, b_ in dock.items():
        nodes[a_]["y"] = nodes[b_]["y"] + nodes[b_]["h"] * _FOOT.get(nodes[b_]["e"]["glyph"], .47) \
            + nodes[a_]["h"] / 2
        nodes[a_]["band"] = nodes[b_]["band"]
        if nodes[a_].get("rod"):                   # its upper end tucked under the feet of the helices
            ang = math.radians(nodes[a_]["e"]["angle"])
            ln = nodes[a_]["rod"][0]
            xs[a_] = xs[b_] + nodes[b_]["w"] * .13 + math.cos(ang) * ln / 2
            nodes[a_]["y"] = nodes[b_]["y"] + nodes[b_]["h"] * .24 + math.sin(ang) * ln / 2
        lab = ctx.label(a_, nodes[a_]["e"]["label"])
        if a_ in hung and lab:                     # its name at the lower right, as far as the page lets it
            bold = st.label_weight == "bold"
            tw = max(measure(t_, st.font_size, bold) for t_ in wrap(lab, _lab_w(nodes[a_], "below"), st.font_size,
                                                                    bold))
            nodes[a_]["lab_dx"] = max(0, min(nodes[a_]["w"] * .5 + tw / 2, W - 1 - tw / 2 - xs[a_]))
    for a_, b_ in tags.items():
        (px, py), top_ = _pocket(nodes[b_], xs[b_]), nodes[b_]["y"] - nodes[b_]["h"] / 2
        xs[a_] = px - nodes[a_]["w"] * .25
        nodes[a_]["y"] = min(top_, py) - nodes[a_]["h"] / 2 - 1
        nodes[a_]["leader"] = (px, py)
        nodes[a_]["band"] = nodes[b_]["band"]
    for i in nodes:
        nodes[i]["x"], nodes[i]["y"] = ctx.at(i, xs[i], nodes[i]["y"])
        if "label_y" in nodes[i]:
            nodes[i]["label_y"] += ctx.o(i).get("dy", 0) or 0
    _expand_rings(ctx, nodes, rings, all_ents, rels, k)
    rels = all_rels

    # draw the compartments
    cell_top = next((bands[c["id"]][0] for c in comps if c["type"] == "membrane"), None)
    cyto = [c for c in comps if c["type"] in ("cytoplasm", "cell", "region")]
    lab_x = MARGIN + 3
    for c in comps:
        t, b = bands[c["id"]]
        role = COMPARTMENTS[c["type"]][1]
        colr = S.resolve_color(c.get("color"), st, role)
        cl = ctx.label(c["id"], c.get("label") or "") if spec.get("_comp_labels") is not False else ""
        lab_size = st.small_size
        parts = []
        if c["type"] == "membrane":
            on = [nodes[i] for i in mem_ids if i not in ctx.ghost]
            if spec.get("membrane") == "short" and on:      # a short piece of bilayer either side of its proteins
                bx0 = min(n["x"] - n["w"] * (.3 if _side_view(n["e"]) else .5) for n in on)
                bx1 = max(n["x"] + n["w"] * (.4 if _side_view(n["e"]) else .5) for n in on)
                pale = c.get("heads") == "pale" or spec.get("_heads") == "pale" or any(
                    str((n["e"].get("pose") or {}).get("heads") or "").lower() in _PALE for n in on)
                if all(_own_bilayer(n["e"], spec) for n in on):       # (each draws its own lipids)
                    doc.reach = getattr(doc, "reach", []) + [
                        (n["x"] - n["w"] * _m7_lipid_reach(n["e"])[0], n["x"] + n["w"] * _m7_lipid_reach(n["e"])[1],
                         (t + b) / 2 - n["h"] * .2, (t + b) / 2 + n["h"] * .2) for n in on]
                else:
                    parts.append(_bilayer(doc, bx0, bx1, (t + b) / 2, T,
                                          colr if c.get("color") else st.color("membrane"), pale=pale,
                                          given=bool(c.get("color"))))
            else:
                parts.append(G.draw(doc, "membrane", W / 2, (t + b) / 2, W - 2 * MARGIN, T,
                                    color=colr if c.get("color") else None))
            if cl:
                lx = _comp_label_x(ctx, nodes, cl, lab_size, t - 3, lab_x, W - MARGIN - 3)
                parts.append(doc.text(lx, t - 3, cl, size=lab_size, anchor="start", color=st.muted,
                                      eid=f"lbl-{c['id']}", cls="sc-label sc-comp-label"))
        elif c["type"] == "extracellular":
            if cl:
                lx = _comp_label_x(ctx, nodes, cl, lab_size, t + lab_size + 1, lab_x, W - MARGIN - 3)
                parts.append(doc.text(lx, t + lab_size + 1, cl, size=lab_size, anchor="start", color=st.muted,
                                      eid=f"lbl-{c['id']}", cls="sc-label sc-comp-label"))
        elif c in cyto:
            bottom = H - MARGIN
            a = st.compartment_fill
            if a > 0 and spec.get("_ground") is not False:
                parts.append(f'<rect x="{f(MARGIN)}" y="{f(t)}" width="{f(W - 2 * MARGIN)}" height="{f(bottom - t)}" '
                             f'fill="{S.mix(st.bg, colr, a)}"/>')
            if cl and not (has_mem and c["type"] == "cytoplasm" and cell_top is None):
                cy_ = t + (mem_over + 6 if has_mem else 0) + lab_size + 1
                parts.append(doc.text(_comp_label_x(ctx, nodes, cl, lab_size, cy_, lab_x, W - MARGIN - 3), cy_, cl,
                                      size=lab_size, anchor="start", color=st.muted, eid=f"lbl-{c['id']}",
                                      cls="sc-label sc-comp-label"))
        else:   # organelles and the nucleus: rounded containers with an envelope
            ins = MARGIN + 8
            a = min(.6, st.compartment_fill * 4) if st.fill != "none" else 0
            fill = S.mix(st.bg, colr, a) if a else "none"
            r = 14 if c["type"] == "nucleus" else 10
            edge = S.darker(colr, .35) if st.fill != "none" else st.ink
            parts.append(f'<rect x="{f(ins)}" y="{f(t)}" width="{f(W - 2 * ins)}" height="{f(b - t)}" rx="{f(r)}" '
                         f'fill="{fill}" stroke="{edge}" stroke-width="{f(max(st.stroke, .5))}"/>')
            if c["type"] == "nucleus":
                parts.append(f'<rect x="{f(ins + 2.5)}" y="{f(t + 2.5)}" width="{f(W - 2 * ins - 5)}" '
                             f'height="{f(b - t - 5)}" rx="{f(r - 2)}" fill="none" stroke="{edge}" '
                             f'stroke-width="{f(max(st.stroke * .7, .35))}"/>')
                for px in range(int(ins + 30), int(W - ins - 20), 46):   # nuclear pores
                    parts.append(f'<rect x="{f(px)}" y="{f(t - 1)}" width="3" height="5" '
                                 f'fill="{fill if fill != "none" else st.bg}"/>')
            if cl:
                parts.append(doc.text(ins + 8, t + lab_size + 5, cl, size=lab_size, anchor="start",
                                      color=st.muted if st.key != "dark" else S.lighter(colr, .3),
                                      eid=f"lbl-{c['id']}", cls="sc-label sc-comp-label"))
        doc.add("compartments", f'<g id="{esc(c["id"])}" class="sc-el sc-compartment" data-kind="compartment" '
                                f'data-type="{c["type"]}">{"".join(parts)}</g>')
        doc.box(c["id"], MARGIN, t, W - 2 * MARGIN, b - t, kind="compartment", label=cl,
                name=ctx.label(c["id"], c.get("label") or ""), type=c["type"])

    nodes = {i: n for i, n in nodes.items() if i not in ctx.ghost}
    _draw_relations(ctx, rels, nodes, back, rings=rings)
    for i, n in sorted(nodes.items(), key=lambda q: not q[1].get("rod")):      # (a docked rod lies under the feet)
        n["x0"] = n["x"]
        e = n["e"]
        lig = (e.get("pose") or {}).get("ligand")
        named = isinstance(lig, dict) and str(lig.get("label") or "").strip() and not ctx.hidden(f"{i}-ligand")
        if named:                         # the ligand's name is set here, as text of its own: not by the drawing
            n["pose"] = dict(e["pose"], ligand={k_: v for k_, v in lig.items() if k_ != "label"} or True)
        bn = _binder_label(ctx, e)
        if bn:                            # and so is the name of a binder drawn at its foot
            n["pose"] = dict(n.get("pose", e["pose"]), binder={k_: v for k_, v in e["pose"]["binder"].items()
                                                               if k_ not in ("label", "name", "text")} or True)
        if _own_bilayer(e, spec) and not (e.get("pose") or {}).get("heads"):
            n["pose"] = dict(n.get("pose", e.get("pose") or {}), heads="pale")
        if (e.get("pose") or {}).get("binder") and _side_view(e):       # (the rod reaches under the glyph's box)
            doc.reach = getattr(doc, "reach", []) + [(n["x"] + n["w"] * .1, n["x"] + n["w"] * .5,
                                                      n["y"] + n["h"] * .3, n["y"] + n["h"] * .74)]
        doc.add("entities", _draw_entity(ctx, e, n, n["side"]))
        if n.get("leader"):               # the name of what is in the pocket: a short leader down to it
            doc.add("entities", _leader(ctx, f"{i}-leader", (n["x"] + n["w"] * .25, n["y"] + n["h"] / 2 - 3),
                                        n["leader"]))
        if named:
            doc.add("entities", _ligand_name(ctx, i, n, str(lig["label"]).strip(), str(lig.get("side") or "")))
        if bn:
            doc.add("entities", _binder_name(ctx, i, n, bn))
        if react.get(i):
            doc.add("entities", _draw_reactions(ctx, i, n["x"], n["y"], "top", react[i]))
        doc.box(i, n["x"] - n["w"] / 2, n["y"] - n["h"] / 2, n["w"], n["h"], kind="entity", label=e["label"],
                glyph=e["glyph"])
    H = max(H, _set_labels(ctx, W) + MARGIN)
    H = _key(ctx, _keyed(rels, nodes), H, W)
    doc.h = H


_POCKET = {"gpcr": (.5, .22)}       # where a ligand sits in a membrane protein, as parts of its box


def _pocket(n, x=None):
    """The point of a membrane protein's ligand pocket (the top of its middle when the element names none)."""
    g = n["e"]["glyph"]
    gw, gh = glyph_size(g, n["k"])
    gh *= _stretch(n["e"])
    pose = n["e"].get("pose") or {}
    fx, fy = G.part_at(g, "pocket", pose) or G.part_at(g, "ligand", pose) or _POCKET.get(g, (.5, .1))
    if g == "gpcr" and str(pose.get("view") or "").lower() == "bundle":
        fx, fy = .525, .13                # (seen from the side, the pocket lies between the two rows of helices)
    return (n["x"] if x is None else x) + (fx - .5) * gw, n["y"] + (fy - .5) * gh


def _leader(ctx, lid, p0, p1):
    """A hairline from a name to the thing it names."""
    doc, st = ctx.doc, ctx.st
    if ctx.hidden(lid) or math.dist(p0, p1) < 2.5:
        return ""
    doc.box(lid, min(p0[0], p1[0]), min(p0[1], p1[1]), abs(p1[0] - p0[0]) or 1, abs(p1[1] - p0[1]) or 1,
            kind="leader", label="")
    return (f'<g id="{esc(lid)}" class="sc-el sc-leader" data-kind="leader"><path d="M{f(p0[0])},{f(p0[1])} '
            f'L{f(p1[0])},{f(p1[1])}" {doc.line_paint(st.ink, max(.35, st.line * .6))}/></g>')


def _m9_ligand_spot(n, tw, fs):
    """Free ground for a ligand's name over a receptor drawn from the side as a bundle: above the helices' tops and
    the loops, ending to the left of the lid, as low as nothing drawn there is in its way. Returns the name's
    middle and the two ends of its leader ((cx, cy), from, to), or None for another drawing."""
    e = n["e"]
    pose = e.get("pose") or {}
    crown = getattr(G, "_m9_gpcr_crown", None)
    if e["glyph"] != "gpcr" or str(pose.get("view") or "").lower() != "bundle" or crown is None:
        return None
    gw, gh = glyph_size(e["glyph"], n["k"])
    gh *= _stretch(e)

    def at(u, v):
        return n["x"] + (u - 50) / 100 * gw, n["y"] + (v - 50) / 100 * gh
    edge, busy = crown(pose)
    rects = [at(x0, y0) + at(x1, y1) for x0, y0, x1, y1 in busy]
    xr = at(edge, 0)[0] - 1.5
    yb, stop = at(0, 11)[1] - 1, at(0, -30)[1]
    while yb > stop and any(xr - tw - 1 < r[2] and r[0] < xr + 1 and yb - fs * 1.2 - 1 < r[3] and r[1] < yb + 1
                            for r in rects):
        yb -= 1
    return (xr - tw / 2, yb - fs * .6), (xr - min(4.0, tw * .1), yb + .5), at(46.5, 14.5)


def _m9_letter_room(doc, spec):
    """How far in from the left a thing at the top of the page must begin to stand on the panel letter's line
    without sending the whole drawing down under it (0 with no letter)."""
    L = spec.get("letter")
    if not L or (spec.get("overrides") or {}).get("panel-letter", {}).get("hidden"):
        return 0.0
    st = doc.style
    return max(st.title_size, st.font_size * 1.15) * .75 * len(str(L)) + 5.5


def _ligand_name(ctx, eid, n, name, side=""):
    """The name of the ligand a pose puts in a membrane protein ("ligand": {"label": ...}): over the protein, set
    to the left so that it ends over the pocket, on a short leader down to it; with "side" left or right, beside
    the top of the protein on that side. Over a bundle seen from the side the name stands on free ground above the
    helices, to the left of the lid ("side" right still sets it to the right)."""
    doc, st = ctx.doc, ctx.st
    px, py = _pocket(n)
    tw = measure(name, st.font_size)
    top = min(n["y"] - n["h"] / 2, py) - st.font_size * .75
    paint = doc.line_paint(st.ink, max(.35, st.line * .6))
    spot = _m9_ligand_spot(n, tw, st.font_size) if side != "right" else None
    if spot:
        (cx, cy), l0, l1 = spot
        dx, dy = ctx.at(f"{eid}-ligand", cx, cy)[0] - cx, ctx.at(f"{eid}-ligand", cx, cy)[1] - cy
        cx, cy = cx + dx, cy + dy
        lead = f'<path d="M{f(l0[0] + dx)},{f(l0[1] + dy)} L{f(l1[0])},{f(l1[1])}" {paint}/>'
        doc.reach = getattr(doc, "reach", []) + [(cx - tw / 2, cx + tw / 2, cy - st.font_size * .6,
                                                  cy + st.font_size * .6)]
    elif side in ("left", "right"):
        sg = -1 if side == "left" else 1
        ex, ey = px + sg * n["w"] * .2, min(py - n["h"] * .09, top + st.font_size * .9)
        cx, cy = ctx.at(f"{eid}-ligand", ex + sg * (2 + tw / 2), ey)
        lead = f'<path d="M{f(px + sg * 2)},{f(py - 1)} L{f(cx - sg * (tw / 2 + 1.5))},{f(cy)}" {paint}/>'
        doc.reach = getattr(doc, "reach", []) + [(cx - tw / 2, cx + tw / 2, cy - st.font_size * .6,
                                                  cy + st.font_size * .6)]
    else:
        cx, cy = ctx.at(f"{eid}-ligand", px - tw * .25, top)
        lead = f'<path d="M{f(cx + tw * .25)},{f(cy + st.font_size * .6)} L{f(px)},{f(py - 1)}" {paint}/>' \
            if py - 1 - (cy + st.font_size * .6) > 2 else ""
    lx, ly = cx, cy
    body = doc.text(lx, ly, name, eid=f"lbl-{eid}-ligand", weight=st.label_weight)
    doc.box(f"{eid}-ligand", lx - tw / 2, ly - st.font_size * .6, tw, st.font_size * 1.2, kind="callout", label=name)
    return (f'<g id="{esc(eid)}-ligand" class="sc-el sc-callout sc-ligand-name" data-kind="callout" '
            f'data-label="{esc(name)}">{lead}{body}</g>')


_LOOPS = {"out": "wide", "extended": "wide", "open": "wide", "right": "wide", "in": "close", "compact": "close",
          "closed": "close", "folded": "close", "away": "left", "close": "close", "left": "left", "wide": "wide"}
def _binder_label(ctx, e):
    """The name of the binder a pose draws at a membrane protein's foot ("binder": {"label": ...}), or ""."""
    b = (e.get("pose") or {}).get("binder")
    name = str(b.get("label") or b.get("name") or b.get("text") or "").strip() if isinstance(b, dict) else ""
    return "" if ctx.hidden(f"{e['id']}-binder") else name


def _binder_name(ctx, eid, n, name):
    """The binder's name as text of its own: at the lower right of the protein, under its foot and its loop."""
    doc, st = ctx.doc, ctx.st
    pose = n["e"].get("pose") or {}
    cloud = bool(pose.get("loop") and pose.get("ensemble"))
    # (a long name is set on two lines of about one length)
    lines = wrap(name, max(30, measure(name, st.font_size) * .58) if cloud and " " in name.strip() else 70,
                 st.font_size)
    tw, th = max(measure(t_, st.font_size) for t_ in lines), len(lines) * st.font_size * 1.18
    loop = pose.get("loop") and (pose.get("ghosts") or pose.get("ensemble")
                                 or _LOOPS.get(str(pose["loop"]).lower(), "wide") == "wide")
    x0 = max(1.0, min(n["x"] + n["w"] * .3, doc.w - 1 - tw))       # (under the rod's end, inside the page)
    y0 = n["y"] + n["h"] * (LOOP_DROP if loop else .72) + 2
    if cloud:                 # over a cloud of faint loops: beside the rod's end, the cloud behind it
        last = (ctx.spec.get("_ends") or (0, 0))[1]
        x0 = max(1.0, min(n["x"] + n["w"] * .5 + 2, doc.w - 1 - tw + (MARGIN - 2 if last else 0)))
        y0 = n["y"] + n["h"] * .6 if x0 >= n["x"] + n["w"] * .56 else n["y"] + n["h"] * .715
    cx, cy = ctx.at(f"{eid}-binder", x0 + tw / 2, y0 + th / 2)
    body = doc.text(cx, cy - th / 2, "\n".join(lines), baseline="top", eid=f"lbl-{eid}-binder",
                    weight=st.label_weight)
    doc.box(f"{eid}-binder", cx - tw / 2, cy - th / 2, tw, th, kind="callout", label=name)
    return (f'<g id="{esc(eid)}-binder" class="sc-el sc-callout sc-binder-name" data-kind="callout" '
            f'data-label="{esc(name)}">{body}</g>')


LOOP_DROP = 0.8             # how far below its centre a receptor's posed loop reaches, as a part of its height
_FOOT = {"gpcr": .3}        # where a membrane protein's body ends below its centre, as a part of its height


def _name_w(ctx, n):
    """The width of an entity's name as it is set beside the glyph (0 for a text entity or no name)."""
    lab = ctx.label(n["e"]["id"], n["e"]["label"]) if n["e"]["glyph"] not in TEXT_GLYPHS else ""
    return max(measure(t_, ctx.st.font_size) for t_ in wrap(lab, 70, ctx.st.font_size)) if lab else 0


def _side_view(e):
    """Whether an entity is a receptor drawn from the side as a bundle of helices (gpcr pose "view": "bundle")."""
    return e["glyph"] == "gpcr" and str((e.get("pose") or {}).get("view") or "").lower().strip() in getattr(
        G, "_GPCR_BUNDLE_VIEWS", ("bundle", "side"))


_PALE = ("pale", "plain", "light", "soft", "grey", "gray")


def _m7_lipid_reach(e):
    """How far the piece of bilayer a receptor draws for itself reaches left and right of its centre, in widths of
    the receptor (pose "lipids": how many each side, "lipid_size": how large)."""
    q = e.get("pose") or {}
    try:
        each = max(1, min(5, int(float(q.get("lipids") or 2))))
        big = max(1.0, min(2.2, float(q.get("lipid_size") or 1)))
    except (TypeError, ValueError):
        each, big = 2, 1.0
    out = 4.6 * big * (2 + 2.6 * (each - 1)) / 100
    return .479 + out, .509 + out


def _own_bilayer(e, spec=None):
    """Whether the element draws its own piece of bilayer (a gpcr seen from the side with pale heads: the lipids
    are part of the drawing, centred a twentieth of its height above its middle)."""
    return _side_view(e) and (str((e.get("pose") or {}).get("heads") or "").lower().strip() in _PALE
                              or (spec or {}).get("_heads") == "pale")


def _bilayer(doc, x0, x1, cy, T, colr, each=2, pale=False, given=False):
    """A short piece of lipid bilayer T thick from x0 to x1 and `each` lipids further on both sides, drawn large
    enough to read as lipids (a head a fifth of the thickness, two tails). pale: soft grey heads with no outline
    and wavy tails, a little slimmer (the manner of a structural cartoon)."""
    st = doc.style
    pitch = T * (.27 if pale else .36)
    r = T * (.12 if pale else .16)
    n = max(1, round((x1 - x0) / pitch)) + 2 * each
    start = (x0 + x1) / 2 - (n - 1) * pitch / 2
    tail = doc.line_paint(S.darker(colr, .3) if st.fill != "none" else st.ink, max(.3, st.line * .6))
    doc.reach = getattr(doc, "reach", []) + [(start - r, start + (n - 1) * pitch + r, cy - T / 2, cy + T / 2)]
    out = []
    if pale:
        soft = S.mix(colr, st.bg, .5) if given else S.mix(st.ink, st.bg, .82)
        tail = doc.line_paint(S.mix(colr, st.bg, .3) if given else S.mix(st.ink, st.bg, .72), max(.3, st.line * .55))
        for i in range(n):
            x = start + i * pitch
            for sg in (-1, 1):
                hy = cy + sg * (T / 2 - r)
                y1, y2 = hy - sg * r * .9, cy + sg * T * .03
                q = (y2 - y1) / 4
                for dx in (-r * .42, r * .42):          # two wavy tails
                    a = r * .3
                    out.append(f'<path d="M{f(x + dx)},{f(y1)} Q{f(x + dx + a)},{f(y1 + q * .5)} '
                               f'{f(x + dx)},{f(y1 + q)} '
                               f'Q{f(x + dx - a)},{f(y1 + q * 1.5)} {f(x + dx)},{f(y1 + q * 2)} '
                               f'Q{f(x + dx + a)},{f(y1 + q * 2.5)} {f(x + dx)},{f(y1 + q * 3)} '
                               f'Q{f(x + dx - a)},{f(y1 + q * 3.5)} {f(x + dx)},{f(y2)}" {tail}/>')
                out.append(f'<circle cx="{f(x)}" cy="{f(hy)}" r="{f(r)}" fill="{soft}"/>')
        return f'<g class="sc-bilayer sc-bilayer-pale">{"".join(out)}</g>'
    for i in range(n):
        x = start + i * pitch
        for sg in (-1, 1):
            hy = cy + sg * (T / 2 - r)
            y1, y2 = hy - sg * r, cy + sg * T * .04
            out.append(f'<path d="M{f(x - r * .4)},{f(y1)} L{f(x - r * .4)},{f(y2)} M{f(x + r * .4)},{f(y1)} '
                       f'L{f(x + r * .4)},{f(y2)}" {tail}/>')
            out.append(f'<circle cx="{f(x)}" cy="{f(hy)}" r="{f(r)}" {doc.paint(colr, "radial")}/>')
    return f'<g class="sc-bilayer">{"".join(out)}</g>'


def _route_box(ctx, n):
    """The box a connector must leave from: the glyph, with its label when the label sits under it."""
    box = {"x": n["x"], "y": n["y"], "w": n["w"] + (8 if n["e"].get("highlight") else 0),
           "h": n["h"] + (8 if n["e"].get("highlight") else 0)}
    if n.get("react_in"):               # and with the side reactions written under a membrane protein
        box["y"], box["h"] = box["y"] + n["react_in"] / 2, box["h"] + n["react_in"]
    q = _label_rect(ctx, n, n.get("side"))
    if q and n.get("side") == "below":
        top, bot = box["y"] - box["h"] / 2, q[3] + 1
        box["y"], box["h"] = (top + bot) / 2, bot - top
    return box


def _rel(ctx, r):
    """The relation as drawn: a colour given by hand (overrides) wins over the spec's."""
    c = ctx.o(r["id"]).get("color")
    if not c and not r.get("color") and ctx.st.card == "plain" \
            and RELATIONS.get(r["type"], ("", "", ""))[1] == "tbar":
        c = ctx.st.ink            # in the plain manner an inhibition bar is black unless the figure colours it
    return dict(r, color=c) if c else r


def _draw_relations(ctx, rels, nodes, back, rings=()):
    curved = ctx.spec.get("routing") == "curved"
    drawn = []
    lab_rects = []
    geoms = {}
    on_ring = _draw_rings(ctx, rings, rels, nodes, lab_rects, geoms)
    every = rels
    # the straight ones first: they have the fewest choices
    rels = sorted(rels, key=lambda r: (r["from"] in nodes and r["to"] in nodes and
                                       abs(nodes[r["from"]]["x"] - nodes[r["to"]]["x"]) > 4 and
                                       abs(nodes[r["from"]]["y"] - nodes[r["to"]]["y"]) > 4))
    for r in rels:
        if r["from"] not in nodes or r["to"] not in nodes or r["id"] in on_ring or _special(r):
            continue
        if (r["from"], r["to"]) in getattr(ctx, "docked", ()):        # the two touch: nothing to draw between them
            continue
        r = _rel(ctx, r)
        a, b = nodes[r["from"]], nodes[r["to"]]
        head = RELATIONS.get(r["type"], ("solid", "arrow", ""))[1]
        ra, rb = _label_rect(ctx, a, a.get("side")), _label_rect(ctx, b, b.get("side"))
        avoid = []
        for j, n in nodes.items():
            q = _label_rect(ctx, n, n.get("side"))
            if j in (r["from"], r["to"]):
                if q and n.get("side") != "below":
                    avoid.append(q)
                continue
            avoid.append((n["x"] - n["w"] / 2, n["y"] - n["h"] / 2, n["x"] + n["w"] / 2, n["y"] + n["h"] / 2))
            if q:
                avoid.append(q)
        bow = a.get("bow") and a.get("band") == b.get("band")       # two things in one strip outside a closed cell
        hp_ = 2.5 if head != "none" else 1.5
        if r.get("route") == "loop":      # told to loop: as deep as told unless it then runs against a name
            _least_hits(ctx, r, a, b, geoms, avoid,
                        _m8_loops(r, _route_box(ctx, a), _route_box(ctx, b), hp_, ctx.st.font_size * 1.4),
                        pad=max(2.5, ctx.st.font_size * .45))
            continue
        if r.get("route"):                # told its way: one turn, a sweep, a loop, or a bow of a given depth
            way = _m7_way(r, _route_box(ctx, a), _route_box(ctx, b), hp_, ctx.st.font_size * 1.4)
            if way["route"][0] == "poly":
                drawn.extend(zip(way["route"][1], way["route"][1][1:]))
            _emit(ctx, r, a, b, geoms, **way)
            continue
        if r.get("bend") is not None:
            _emit(ctx, r, a, b, geoms, **_m8_bow(a, b, r["bend"], hp_))
            continue
        if not curved and not bow:
            prefer = a.get("prefer") or b.get("prefer") or ("v" if a["band"] != b["band"] else "h")
            pts = ortho_route(_route_box(ctx, a), _route_box(ctx, b), avoid, head_pad=2.5 if head != "none" else 1.5,
                              prefer=prefer, lines=drawn)
            if sum(math.dist(p, q) for p, q in zip(pts, pts[1:])) < 2:      # the two touch: a stub between them
                ba, bb = _route_box(ctx, a), _route_box(ctx, b)
                pts = [clip_to_box(ba["x"], ba["y"], ba["w"], ba["h"], bb["x"], bb["y"], pad=0),
                       clip_to_box(bb["x"], bb["y"], bb["w"], bb["h"], ba["x"], ba["y"], pad=0)]
                if math.dist(*pts) < 2:
                    continue
            drawn.extend(zip(pts, pts[1:]))
            _emit(ctx, r, a, b, geoms, route=("poly", pts), avoid=avoid, label_avoid=lab_rects)
            continue
        bend = ctx.st.curve * (1.6 if (r["from"], r["to"]) in back else 1)
        if bow:
            bend = ctx.st.curve * 1.8 * a["bow"] * (1 if b["y"] > a["y"] else -1)
        if abs(a["x"] - b["x"]) < 6:
            bend *= .25
        if getattr(ctx, "pinned", False) and not bow and min(abs(a["x"] - b["x"]), abs(a["y"] - b["y"])) < 3:
            bend = 0                      # two things an author set in line: a straight arrow
        p0 = clip_to_box(a["x"], a["y"], a["w"], a["h"], b["x"], b["y"])
        p1 = clip_to_box(b["x"], b["y"], b["w"], b["h"], a["x"], a["y"], pad=2.5 if head != "none" else 1.5)
        ends = ends_clear_of_labels(p0, p1, ra, rb)
        _emit(ctx, r, a, b, geoms, bend=bend, ends=ends, avoid=None if bow else avoid, label_avoid=lab_rects)
        g = geoms.get(r["id"])
        hit = _path_hits(g["path"], avoid) if g and g.get("path") else 0
        if hit:                           # every bow runs through a name or a thing: other bows, then round it
            kept = (hit, ctx.pending[-1], g)
            base = abs(bend) if abs(bend) > .05 else (ctx.st.curve or .3)
            tries = [{"bend": sg * base * m, "ends": ends} for m in (.5, 1.4, 2.8, 5, 7) for sg in (1, -1)]
            for pf in ("h", "v"):
                pts = ortho_route(_route_box(ctx, a), _route_box(ctx, b), avoid,
                                  head_pad=2.5 if head != "none" else 1.5, prefer=pf, lines=drawn)
                if sum(math.dist(p_, q_) for p_, q_ in zip(pts, pts[1:])) > 4:
                    tries.append({"route": ("poly", pts)})
            for kw_ in tries:
                ctx.pending.pop()
                _emit(ctx, r, a, b, geoms, **kw_)
                g2 = geoms.get(r["id"]) or {}
                h2 = _path_hits(g2.get("path") or [], avoid) if g2.get("path") else 99
                if h2 < kept[0]:
                    kept = (h2, ctx.pending[-1], g2)
                if not h2:
                    break
            ctx.pending[-1] = kept[1]
            geoms[r["id"]] = kept[2]
    names = [q for n in nodes.values() for q in (
        (n["x"] - n["w"] / 2, n["y"] - n["h"] / 2, n["x"] + n["w"] / 2, n["y"] + n["h"] / 2),
        _label_rect(ctx, n, n.get("side"))) if q]
    for r in every:                       # a mark on a line sits on the line alone, clear of every name
        g = geoms.get(r["id"])
        if r.get("mark") == "cross" and g and g.get("path"):
            g["mid"] = _clear_spot(g["path"], names, max(3.0, ctx.st.font_size * .5) + 1.5) or g["mid"]
    _draw_special(ctx, every, nodes, geoms, lab_rects, lambda n: _route_box(ctx, n))


def _draw_special(ctx, rels, nodes, geoms, lab_rects, box_of):
    """The relations that are not a line between two entities: one that ends on the middle of another relation's
    line (a regulator of a step), and one that gathers several sources with a brace, or at a junction, into one
    arrow. box_of(node) is the box a connector leaves an entity from."""
    doc, st = ctx.doc, ctx.st
    curved = ctx.spec.get("routing") == "curved"

    def others(*own):         # the things and names a line from `own` must not run through
        out = []
        for j, n in nodes.items():
            q = _label_rect(ctx, n, n.get("side"))
            if j not in own:
                out.append((n["x"] - n["w"] / 2, n["y"] - n["h"] / 2, n["x"] + n["w"] / 2, n["y"] + n["h"] / 2))
            if q and (j not in own or n.get("side") != "below"):
                out.append(q)
        return out
    for r in rels:
        if not _special(r) or r["from"] not in nodes:
            continue
        r = _rel(ctx, r)
        head = RELATIONS.get(r["type"], ("solid", "arrow", ""))[1]
        # what flows into another flow merges with it: no head of its own (two heads in a row otherwise)
        merge = bool(r.get("to_relation")) and r["type"] == "converts" and r.get("head") is not True
        if merge or r.get("head") is False:
            head = "none"
        hp = 2.5 if head not in ("none", "tbar") else 1.2
        a = nodes[r["from"]]
        if r.get("to_relation"):
            g = geoms.get(r["to"])
            if not g:
                continue
            tx, ty = g["mid"]
            if r.get("at") is not None and g.get("path"):      # at the part of that line the spec names
                tx, ty = _along(_dense(g["path"]), r["at"])[0]
            ba = box_of(a)
            x0, x1, y0, y1 = ba["x"] - ba["w"] / 2, ba["x"] + ba["w"] / 2, ba["y"] - ba["h"] / 2, ba["y"] + ba["h"] / 2
            if curved or (x0 - 1 <= tx <= x1 + 1) or (y0 - 1 <= ty <= y1 + 1):
                if x0 - 1 <= tx <= x1 + 1 and not curved:            # straight up or down onto the line
                    p0 = (tx, y1 + 1.5 if ty > ba["y"] else y0 - 1.5)
                elif y0 - 1 <= ty <= y1 + 1 and not curved:          # or straight across
                    p0 = (x1 + 1.5 if tx > ba["x"] else x0 - 1.5, ty)
                else:
                    p0 = clip_to_box(ba["x"], ba["y"], ba["w"], ba["h"], tx, ty)
                L = math.dist(p0, (tx, ty)) or 1
                pts = [p0, (tx - (tx - p0[0]) / L * hp, ty - (ty - p0[1]) / L * hp)]
            elif g.get("horiz"):               # the line runs across there: come at it from above or below
                p0 = (x1 + 1.5 if tx > ba["x"] else x0 - 1.5, ba["y"])
                pts = [p0, (tx, ba["y"]), (tx, ty - hp if ty > ba["y"] else ty + hp)]
            else:
                p0 = (ba["x"], y1 + 1.5 if ty > ba["y"] else y0 - 1.5)
                pts = [p0, (ba["x"], ty), (tx - hp if tx > ba["x"] else tx + hp, ty)]
            if math.dist(pts[0], pts[-1]) < 3:
                continue
            tip = {"x": tx, "y": ty, "w": 0, "h": 0}
            ways = [{"route": ("poly", _turn(ba, tip, o_, hp, st.font_size * 1.4))} for o_ in ("hv", "vh")]
            ways += [dict(zip(("ends", "bend"), _bowed(ba, tip, v, hp))) for v in (.15, -.15, .3, -.3)]
            clear = 1.0
            if r.get("route") == "loop":  # told to loop: as deep as told unless it then runs against a name
                # (then less deep, then a plain bow from the side that is free)
                clear = max(2.5, st.font_size * .45)
                sd_ = -1 if (r.get("bend") or 0) < 0 else 1
                ways = _m8_loops(r, ba, tip, hp, st.font_size * 1.4) + [
                    dict(zip(("ends", "bend"), _bowed(ba, tip, v * sd_, hp))) for v in (.1, -.1, .2, -.2, .32, -.32)]
            elif r.get("route"):          # told its way
                ways = [_m7_way(r, ba, tip, hp, st.font_size * 1.4)]
            elif r.get("bend") is not None:
                ways = [dict(zip(("ends", "bend"), _bowed(ba, tip, r["bend"], hp)))]
            else:                         # straight, unless that runs through a name: then round it
                ways = [{"route": ("poly", pts)}] + ways
            if merge:
                ways = [dict(w_, headless=True) for w_ in ways]
            _least_hits(ctx, r, a, dict(tip, w=1, h=1), geoms, others(r["from"]), ways, pad=clear,
                        land=clear * 2 + 2 if clear > 1 else 0)
            continue
        b = nodes.get(r["to"])
        srcs = [box_of(nodes[i]) for i in r["from_all"] if i in nodes]
        if b is None or len(srcs) < 2:
            if b is not None and srcs:          # one source left (the others are not in this state): a plain arrow
                bb = box_of(b)
                pts = ortho_route(srcs[0], bb, (), head_pad=hp)
                _emit(ctx, r, a, b, geoms, route=("poly", pts), label_avoid=lab_rects)
            continue
        bb = box_of(b)
        col = S.resolve_color(r["color"], st, "activate") if r.get("color") else st.color("activate")
        xl, xr = min(q["x"] - q["w"] / 2 for q in srcs), max(q["x"] + q["w"] / 2 for q in srcs)
        yt, yb = min(q["y"] - q["h"] / 2 for q in srcs), max(q["y"] + q["h"] / 2 for q in srcs)
        across = max(q["x"] for q in srcs) - min(q["x"] for q in srcs) \
            >= max(q["y"] for q in srcs) - min(q["y"] for q in srcs)
        d = max(5.0, st.font_size * .8)
        if across:
            sgn = 1 if bb["y"] >= (yt + yb) / 2 else -1
            edge = (yb + 2) if sgn > 0 else (yt - 2)
            if r.get("join") == "junction":
                tip = ((xl + xr) / 2, edge + sgn * d)
                gather = bus(doc, [(q["x"], (q["y"] + sgn * q["h"] / 2 + sgn * 1.5)) for q in srcs], tip, tip[1],
                             color=col, axis="v")
            else:
                gather, tip = brace(doc, (xl, edge), (xr, edge), sgn * d, color=col)
            tip_box = {"x": tip[0], "y": tip[1] - sgn * 1.5, "w": 1, "h": 1}
            prefer = "v"
        else:
            sgn = 1 if bb["x"] >= (xl + xr) / 2 else -1
            edge = (xr + 2) if sgn > 0 else (xl - 2)
            if r.get("join") == "junction":
                tip = (edge + sgn * d, (yt + yb) / 2)
                gather = bus(doc, [(q["x"] + sgn * q["w"] / 2 + sgn * 1.5, q["y"]) for q in srcs], tip, tip[0],
                             color=col, axis="h")
            else:
                gather, tip = brace(doc, (edge, yt), (edge, yb), sgn * d, color=col)
            tip_box = {"x": tip[0] - sgn * 1.5, "y": tip[1], "w": 1, "h": 1}
            prefer = "h"
        if not across and xl - 2 <= bb["x"] <= xr + 2:       # the target stands in the sources' own column:
            run = tip[0] + sgn * 7                            # out from the brace, along, and into its side
            pts = [tip, (run, tip[1]), (run, bb["y"]), (bb["x"] + sgn * (bb["w"] / 2 + hp), bb["y"])]
        elif across and yt - 2 <= bb["y"] <= yb + 2:
            run = tip[1] + sgn * 7
            pts = [tip, (tip[0], run), (bb["x"], run), (bb["x"], bb["y"] + sgn * (bb["h"] / 2 + hp))]
        elif curved:
            p1 = clip_to_box(bb["x"], bb["y"], bb["w"], bb["h"], tip[0], tip[1], pad=hp)
            pts = [tip, p1]
        else:
            pts = ortho_route(tip_box, bb, (), head_pad=hp, prefer=prefer)
            pts = [tip] + [q for q in pts[1:]] if len(pts) > 1 else [tip, (bb["x"], bb["y"])]
            if abs(pts[1][0] - tip[0]) > .5 and abs(pts[1][1] - tip[1]) > .5:      # keep the first run square
                pts.insert(1, (tip[0], pts[1][1]) if across else (pts[1][0], tip[1]))
        doc.add("relations", f'<g id="{esc(r["id"])}-join" class="sc-el sc-join" data-kind="join" '
                             f'data-join="{r.get("join", "brace")}">{gather}</g>')
        ways = [{"route": ("poly", pts)}]
        tb = dict(tip_box, w=0, h=0, x=tip[0], y=tip[1])
        if math.dist(tip, clip_to_box(bb["x"], bb["y"], bb["w"], bb["h"], tip[0], tip[1], pad=0)) \
                < max(9.0, st.arrow_size * 2.2) and not r.get("route") and r.get("bend") is None:
            continue                      # the brace's point stands at the word it gathers into: no arrow between
        if r.get("route") in ("hv", "vh") and not r.get("sweep"):
            ways = [{"route": ("poly", [tip] + _turn(tb, bb, r["route"], hp, st.font_size * 1.4)[1:])}]
        elif r.get("route"):
            ways = [_m7_way(r, tb, bb, hp, st.font_size * 1.4)]
        elif curved:          # straight from the brace, unless that runs through a name: then with one turn
            ways += [{"route": ("poly", [tip] + _turn(tb, bb, o_, hp, st.font_size * 1.4)[1:])}
                     for o_ in (("vh", "hv") if across else ("hv", "vh"))]
        _least_hits(ctx, r, a, b, geoms, others(r["to"], *r["from_all"]), ways)


def _key(ctx, rels, H, W):
    if not rels or ctx.spec.get("legend") is False or ctx.hidden("key"):
        return H
    items = rel_key_items(rels)
    if len(items) < 2:
        return H
    x, y = ctx.at("key", MARGIN + 2, H + 2)
    svg, h = legend(ctx.doc, items, x, y, W - 2 * MARGIN)
    ctx.doc.add("key", svg)
    return H + h + 4


# ------------------------------------------------------------------ flow: a layered chain
def _flow(ctx, W):
    doc, st, spec = ctx.doc, ctx.st, ctx.spec
    k = _kk(ctx, W)
    all_ents = [e for e in spec["entities"] if not ctx.hidden(e["id"])]
    all_rels = [r for r in spec["relations"] if not ctx.hidden(r["id"])]
    ents, rels, rings = _collapse_rings(ctx, all_ents, _lay_rels(all_rels), k)
    rank, back = _ranks(ents, rels)
    down = spec.get("direction") == "down"
    curved = spec.get("routing") == "curved"
    R = max(rank.values(), default=0) + 1
    by_rank = [[e["id"] for e in ents if rank[e["id"]] == r] for r in range(R)]
    cont = spec.get("container")
    cpad = 10 * k if cont else 0                 # room for the outline of a container round the flow
    outside = {e["id"] for e in ents if e.get("outside")} if cont else set()
    mx = MARGIN + cpad
    box_w = 96 * k

    def gaps(nodes, k):
        """The gap after each column: it holds the label of each forward relation across it (rank r to r + 1)."""
        need_gap = [18 * k] * max(R - 1, 0)
        for rr in rels:
            a_, b_ = rr["from"], rr["to"]
            if a_ in rank and b_ in rank and rank[b_] == rank[a_] + 1 and (a_, b_) not in back:
                lab = ctx.label(rr["id"], rr.get("label", ""))
                if lab or rr.get("step"):
                    edge = (nodes[a_]["lw"] - nodes[a_]["w"]) / 2 + (nodes[b_]["lw"] - nodes[b_]["w"]) / 2
                    room = measure(lab, _lab_size(ctx)) + 14 - edge if lab else 0
                    if rr.get("step"):                      # the step's number at the start of the arrow
                        room = max(room, 14) + max(8.0, st.font_size * 1.24) + 2
                    need_gap[rank[a_]] = max(need_gap[rank[a_]], room)
                if (a_ in outside) != (b_ in outside):          # the arrow crosses the container's outline
                    need_gap[rank[a_]] += cpad
        return need_gap

    for _ in range(9):       # shrink text boxes and glyphs until the columns and the labels between them fit
        _size_rings(ctx, rings, {e["id"]: e for e in all_ents}, k)
        nodes = {}
        for e in ents:
            w, h = _node_size(ctx, e, k, box_w)
            lh = _label_h(ctx, e, w)
            nodes[e["id"]] = {"w": w, "h": h, "k": k * ctx.scale(e["id"]), "e": e, "lh": lh, "bw": box_w,
                              "lw": max(w, min(measure(ctx.label(e["id"], e["label"]), st.font_size), max(60, w * 1.8)))}
        if down:
            break
        need_gap = gaps(nodes, k)
        need = sum(max([nodes[i]["lw"] for i in col] or [0]) for col in by_rank) + sum(need_gap)
        if need <= W - 2 * mx:
            break
        box_w *= .85
        k *= .92
    else:                 # the names and the labels between them are wider than the page whatever the drawings'
        if getattr(doc, "scale", 1) > 1 and "_k" not in spec:      # size: enlarged type is stepped down (render)
            doc.tight = "the chain"
    nb = _neighbors(rels)
    top = MARGIN + (st.title_size * 2 if spec.get("show_title") and spec.get("title") else 0)
    if cont:
        top += cpad + (st.small_size * 1.5 if cont.get("label") else 0)
    # the main axis: columns (right) or rows (down)
    if not down:
        colw = [max(nodes[i]["lw"] for i in col) if col else 0 for col in by_rank]
        total = sum(colw)
        spare = W - 2 * mx - total - sum(need_gap)
        if spare < 0 and sum(need_gap) > 0:      # still too wide: the gaps give way first, then the columns
            fit = max(0.0, (W - 2 * mx - total)) / sum(need_gap)
            need_gap = [g * fit for g in need_gap]
        extra = max(0, spare) / max(R, 1)
        main, cur, mids = {}, mx + extra / 2, []
        for r, col in enumerate(by_rank):
            mids.append(cur + colw[r] / 2)
            cur += colw[r] + (need_gap[r] if r < R - 1 else 0) + extra
        if R > 1 and mids[-1] + colw[-1] / 2 > W - mx + .5:      # wider than the page still: the columns close up
            sq = max(0.0, W - 2 * mx - colw[0] / 2 - colw[-1] / 2) / (mids[-1] - mids[0])
            mids = [mx + colw[0] / 2 + (m - mids[0]) * sq for m in mids]
        for r, col in enumerate(by_rank):
            for i in col:
                main[i] = mids[r]
        size = {i: nodes[i]["h"] + nodes[i]["lh"] for i in nodes}
    else:
        rowh = [max(nodes[i]["h"] + nodes[i]["lh"] for i in row) if row else 0 for row in by_rank]
        main, cur = {}, top + 4
        for r, row in enumerate(by_rank):
            for i in row:
                main[i] = cur + rowh[r] / 2
            cur += rowh[r] + 22 * k
        size = {i: nodes[i]["lw"] for i in nodes}
    # outside a container but in a column with things inside it: it sits over the outline (a ligand on a cell)
    over = {i for col in by_rank for i in col if i in outside and any(j not in outside for j in col)} \
        if not down else set()
    cols_all, by_rank = by_rank, [[i for i in col if i not in over] for col in by_rank]
    # the cross axis: barycentre sweeps
    span = max(sum(size[i] + 12 for i in col) for col in by_rank if col) if nodes else 0
    hulls = any(e.get("in") for e in ents) and spec.get("compartments")
    lo = top + 4 + (12 + st.small_size * 1.6 if hulls else 0) if not down else MARGIN
    hi = (lo + max(span, 60)) if not down else W - MARGIN
    cross = {}
    for col in by_rank:
        for j, i in enumerate(col):
            cross[i] = lo + (hi - lo) * (j + 1) / (len(col) + 1)
    for _ in range(10):
        for col in by_rank + by_rank[::-1]:
            if not col:
                continue
            desired = []
            for i in col:
                ns = [cross[j] for j in nb.get(i, []) if j in cross]
                desired.append(.4 * cross[i] + .6 * sum(ns) / len(ns) if ns else cross[i])
            pos = pack_1d(desired, [size[i] for i in col], 12 * k, lo, hi)
            for i, p in zip(col, pos):
                cross[i] = p
    lh_max = max((n["lh"] for n in nodes.values()), default=0)
    if over:
        roof = min(cross[i] - lh_max / 2 - nodes[i]["h"] / 2 for i in cross) - cpad * .8 \
            - (st.small_size * 1.5 if cont.get("label") else 0)
        for i in over:
            cross[i] = roof - 4 - nodes[i]["lh"] - nodes[i]["h"] / 2 + lh_max / 2
        rise = top + 4 - min(cross[i] - lh_max / 2 - nodes[i]["h"] / 2 for i in over)
        if rise > 0:
            cross = {i: v + rise for i, v in cross.items()}
    by_rank = cols_all
    for i, n in nodes.items():
        if down:
            x, y = cross[i], main[i] - n["lh"] / 2
        else:       # glyph centres on one line when their columns line up, whatever the height of each label
            x, y = main[i], cross[i] - lh_max / 2
        n["x"], n["y"] = ctx.at(i, x, y)
    for c in rings:
        rank.update({m: rank[c["id"]] for m in c["members"]})
    _expand_rings(ctx, nodes, rings, all_ents, all_rels, k)
    for n in nodes.values():
        n.setdefault("lh", 0)
    ring_ids = {m for c in rings for m in c["members"]}
    rels = all_rels
    all_nodes, nodes = nodes, {i: n for i, n in nodes.items() if i not in ctx.ghost}
    # feedback (a relation back along the flow): a loop out above or below the row, clear of what lies between
    loops = {}
    if not down:
        def top_(n):
            return n["y"] - n["h"] / 2 - (5 if n["e"].get("state") else 0)

        def bot_(n):
            return n["y"] + n["h"] / 2 + n["lh"]
        taken = []       # (side, x from, x to) of the loops so far: a later one over the same span goes further out
        for r in rels:
            if r["from"] not in nodes or r["to"] not in nodes or r["from"] in ring_ids or r["to"] in ring_ids \
                    or _special(r):
                continue
            fwd = (r["from"], r["to"]) not in back and rank[r["to"]] > rank[r["from"]]
            a, b = nodes[r["from"]], nodes[r["to"]]
            xl, xr = sorted((a["x"], b["x"]))
            between = [n for i, n in nodes.items() if i not in (r["from"], r["to"]) and xl - n["w"] / 2 < n["x"] < xr + n["w"] / 2]
            if fwd:           # a step that skips a column goes round what stands in its way, as feedback does
                way = [n for n in between if a["x"] < n["x"] < b["x"]]
                lo_ = max(a["y"], b["y"]) - min(a["h"], b["h"]) / 2 + 2
                hi_ = min(a["y"], b["y"]) + min(a["h"], b["h"]) / 2 - 2
                if lo_ <= hi_:                    # it would run straight across at this height
                    yy = min(max((a["y"] + b["y"]) / 2, lo_), hi_)
                    hit = any(top_(n) + 1 < yy < bot_(n) - 1 for n in way)
                else:                             # or jog halfway
                    mid = (a["x"] + a["w"] / 2 + b["x"] - b["w"] / 2) / 2
                    hit = any((top_(n) + 1 < a["y"] < bot_(n) - 1 and n["x"] - n["lw"] / 2 < mid)
                              or (top_(n) + 1 < b["y"] < bot_(n) - 1 and n["x"] + n["lw"] / 2 > mid) for n in way)
                if rank[r["to"]] - rank[r["from"]] < 2 or not hit:
                    continue
            row = (a["y"] + b["y"]) / 2
            above_block = [n for n in between if n["y"] < row - 4]
            below_block = [n for n in between if n["y"] > row + 4]
            side = "above" if len(above_block) < len(below_block) else "below"
            if side == "below":
                p0 = (a["x"], bot_(a) + 1)
                p1 = (b["x"], bot_(b) + 3)
                floor = max([bot_(n) for n in between] + [p0[1], p1[1]])
                depth = (floor + (12 + 9 * sum(1 for s_, l_, r_ in taken if s_ == side and l_ < xr and r_ > xl)) * k
                         - max(p0[1], p1[1])) / .75
            else:
                p0 = (a["x"], top_(a) - 1)
                p1 = (b["x"], top_(b) - 3)
                ceil = min([top_(n) for n in between] + [p0[1], p1[1]])
                depth = -(min(p0[1], p1[1]) - ceil
                          + (12 + 9 * sum(1 for s_, l_, r_ in taken if s_ == side and l_ < xr and r_ > xl)) * k) / .75
            taken.append((side, xl, xr))
            loops[r["id"]] = [p0, p1, depth]
        low = min([min(p0[1], p1[1]) + .75 * d for p0, p1, d in loops.values()] + [top])
        if low < top:                     # loops over the row: move everything down to make room
            dy = top - low + (st.small_size + 4)
            for n in all_nodes.values():
                n["y"] += dy
            for c in rings:
                c["cy"] += dy
            for lp in loops.values():
                lp[0] = (lp[0][0], lp[0][1] + dy)
                lp[1] = (lp[1][0], lp[1][1] + dy)
    ymax = max((n["y"] + n["h"] / 2 + n["lh"] for n in nodes.values()), default=top + 40)
    ymax = max([ymax] + [max(p0[1], p1[1]) + .75 * d + st.small_size + 6 for p0, p1, d in loops.values() if d > 0])
    H = ymax + MARGIN + 4
    if cont:                 # the flow inside one cell: a closed outline round everything not marked "outside"
        ins = [n for i, n in all_nodes.items() if n["e"]["id"] not in outside] or list(all_nodes.values())
        outs = [n for i, n in all_nodes.items() if n["e"]["id"] in outside]
        x_0 = min(n["x"] - n["lw"] / 2 for n in ins) - cpad
        x_1 = max(n["x"] + n["lw"] / 2 for n in ins) + cpad
        left = [n["x"] + n["lw"] / 2 for n in outs if n["x"] < min(m["x"] for m in ins)]
        right = [n["x"] - n["lw"] / 2 for n in outs if n["x"] > max(m["x"] for m in ins)]
        x_0 = max([x_0] + [v + 4 for v in left])
        x_1 = min([x_1] + [v - 4 for v in right])
        y_0 = min([n["y"] - n["h"] / 2 for n in ins] +
                  [min(p0[1], p1[1]) + .75 * d - st.small_size - 4 for p0, p1, d in loops.values() if d < 0]) \
            - cpad * .8 - (st.small_size * 1.5 if cont.get("label") else 0)
        y_1 = ymax + cpad * .8
        role = "pathogen" if cont.get("envelope") == "double" else "cell"
        colr = S.resolve_color(ctx.o(cont["id"]).get("color") or cont.get("color"), st, role)
        cl = ctx.label(cont["id"], cont.get("label") or "")
        svg = _outline(ctx, x_0, y_0, x_1, y_1, cont.get("envelope"), colr, 12 * k, 3.2 * k)
        if cl:
            svg += doc.text(x_0 + 8 * k, y_0 + 5 * k + st.small_size, cl, size=st.small_size, anchor="start",
                            color=st.muted, eid=f"lbl-{cont['id']}", cls="sc-label sc-comp-label")
        doc.add("compartments", f'<g id="{esc(cont["id"])}" class="sc-el sc-compartment sc-container" '
                                f'data-kind="compartment" data-type="cell">{svg}</g>')
        doc.box(cont["id"], x_0, y_0, x_1 - x_0, y_1 - y_0, kind="compartment", label=cl)
        H = y_1 + MARGIN + 2

    # optional groups (entities' "in"): soft hulls behind
    comps = {c["id"]: c for c in spec.get("compartments", [])}
    for c_id, c in comps.items():
        mem = [n for n in nodes.values() if n["e"].get("in") == c_id]
        if not mem:
            continue
        x_0 = min(n["x"] - n["lw"] / 2 for n in mem) - 8
        x_1 = max(n["x"] + n["lw"] / 2 for n in mem) + 8
        y_0 = min(n["y"] - n["h"] / 2 for n in mem) - 8 - st.small_size * 1.6
        y_1 = max(n["y"] + n["h"] / 2 + n["lh"] for n in mem) + 4
        colr = S.resolve_color(c.get("color"), st, COMPARTMENTS[c["type"]][1])
        cl = ctx.label(c_id, c.get("label") or "")
        doc.add("compartments", f'<g id="{esc(c_id)}" class="sc-el sc-compartment" data-kind="compartment">'
                f'<rect x="{f(x_0)}" y="{f(y_0)}" width="{f(x_1 - x_0)}" height="{f(y_1 - y_0)}" rx="{f(st.radius * 2)}" '
                f'fill="{S.mix(st.bg, colr, max(.12, min(.3, st.compartment_fill * 2)))}" stroke="none"/>'
                + (doc.text(x_0 + 6, y_0 + st.small_size + 2, cl, size=st.small_size, anchor="start", color=st.muted,
                            eid=f"lbl-{c_id}", cls="sc-label sc-comp-label") if cl else "") + "</g>")
        doc.box(c_id, x_0, y_0, x_1 - x_0, y_1 - y_0, kind="compartment", label=cl)
        H = max(H, y_1 + MARGIN)

    lab_rects = []
    geoms = {}
    on_ring = _draw_rings(ctx, rings, rels, nodes, lab_rects, geoms)
    for r in rels:
        if r["from"] not in nodes or r["to"] not in nodes or r["id"] in on_ring or _special(r):
            continue
        r = _rel(ctx, r)
        a, b = nodes[r["from"]], nodes[r["to"]]
        ringed = r["from"] in ring_ids or r["to"] in ring_ids      # to or from a cycle: no place on the row's axis
        fwd = (r["from"], r["to"]) not in back and rank[r["to"]] > rank[r["from"]] and not ringed
        avoid = []
        for j, n in nodes.items():
            lab = (n["x"] - n["lw"] / 2, n["y"] + n["h"] / 2 + 1, n["x"] + n["lw"] / 2, n["y"] + n["h"] / 2 + n["lh"])
            if n["lh"]:
                avoid.append(lab)
            if j not in (r["from"], r["to"]):
                avoid.append((n["x"] - n["w"] / 2, n["y"] - n["h"] / 2, n["x"] + n["w"] / 2, n["y"] + n["h"] / 2))
        head = RELATIONS.get(r["type"], ("solid", "arrow", ""))[1]
        hp = 3 if head != "none" else 1.5
        if fwd and not down and r["id"] not in loops:
            p0, p1 = (a["x"] + a["w"] / 2 + 2, a["y"]), (b["x"] - b["w"] / 2 - hp, b["y"])
            lo, hi = max(a["y"], b["y"]) - min(a["h"], b["h"]) / 2 + 2, min(a["y"], b["y"]) + min(a["h"], b["h"]) / 2 - 2
            if lo <= hi:      # their glyphs overlap in height: one straight line, no jog
                yy = min(max((a["y"] + b["y"]) / 2, lo), hi)
                p0, p1 = (p0[0], yy), (p1[0], yy)
            at = None
            if lo > hi:       # a jog: its upright run stays clear of the name under the entity it passes
                at = (p0[0] + p1[0]) / 2
                if p1[1] > p0[1] and a["lh"]:
                    at = max(at, a["x"] + a["lw"] / 2 + 2.5)
                if p1[1] < p0[1] and b["lh"]:
                    at = min(at, b["x"] - b["lw"] / 2 - 2.5)
                at = min(max(at, p0[0] + 3), p1[0] - 3)
            route = ("poly", elbow(p0, p1, "h", at=at)) if not curved else (p0, p1, (1, 0), (1, 0))
        elif fwd and down:
            p0, p1 = (a["x"], a["y"] + a["h"] / 2 + a["lh"] + 1), (b["x"], b["y"] - b["h"] / 2 - hp)
            route = ("poly", elbow(p0, p1, "v")) if not curved else (p0, p1, (0, 1), (0, 1))
        elif r["id"] in loops:
            p0, p1, depth = loops[r["id"]]
            route = ("poly", u_route(p0, p1, max(p0[1], p1[1]) + .75 * depth if depth > 0 else
                                     min(p0[1], p1[1]) + .75 * depth)) if not curved else ("arc", p0, p1, depth)
        elif not curved:
            bx = lambda n: {"x": n["x"], "y": n["y"] + n["lh"] / 2, "w": n["w"], "h": n["h"] + n["lh"]}
            route = ("poly", ortho_route(bx(a), bx(b), avoid, head_pad=hp))
        else:
            route = None
        _emit(ctx, r, a, b, geoms, route=route, avoid=avoid, label_avoid=lab_rects,
              bend=st.curve * ((.5 if ringed else 2.2) if route is None else .6))
    _draw_special(ctx, rels, nodes, geoms, lab_rects,
                  lambda n: {"x": n["x"], "y": n["y"] + n["lh"] / 2, "w": max(n["w"], n["lw"] if n["lh"] else 0),
                             "h": n["h"] + n["lh"]})
    for i, n in nodes.items():
        doc.add("entities", _draw_entity(ctx, n["e"], n, "below"))
        doc.box(i, n["x"] - n["w"] / 2, n["y"] - n["h"] / 2, n["w"], n["h"], kind="entity", label=n["e"]["label"],
                glyph=n["e"]["glyph"])
    H = max(H, _set_labels(ctx, W) + MARGIN)
    doc.h = _key(ctx, _keyed(rels, nodes), H, W)


# ------------------------------------------------------------------ cycles: entities on a ring
def _collapse_rings(ctx, ents, rels, k):
    """The entities and relations as the layouts place them: the members of each cycle stand as one round thing
    (their ring), and a relation to a member is a relation to the ring. Returns (entities, relations, rings)."""
    present = {e["id"]: e for e in ents}
    rings = []
    for c in ctx.spec.get("cycles") or []:
        mem = [m for m in c["members"] if m in present]
        if len(mem) >= 3 and not ctx.hidden(c["id"]):
            rings.append(dict(c, members=mem))
    if not rings:
        return ents, rels, []
    of = {m: c["id"] for c in rings for m in c["members"]}
    out, done = [], set()
    for e in ents:
        c = next((c for c in rings if e["id"] in c["members"]), None)
        if c is None:
            out.append(e)
        elif c["id"] not in done:
            done.add(c["id"])
            c["stand_in"] = {"id": c["id"], "glyph": "_ring", "label": "", "in": e.get("in"), "state": []}
            if c.get("at"):
                c["stand_in"]["at"] = c["at"]
            out.append(c["stand_in"])
    _size_rings(ctx, rings, present, k)
    lrels = []
    for r in rels:
        a, b = of.get(r["from"], r["from"]), of.get(r["to"], r["to"])
        if a != b:
            lrels.append(dict(r, **{"from": a, "to": b}))
    return out, lrels, rings


def _size_rings(ctx, rings, present, k):
    """Each ring's radius at scale k: its members, with their names, fit round it and clear the name in the middle."""
    for c in rings:
        sizes = []
        for m in c["members"]:          # a member with its name under it
            w, h = _node_size(ctx, present[m], k, 70 * k)
            lh = _label_h(ctx, present[m], w)
            name_w = measure(ctx.label(m, present[m]["label"]), ctx.st.font_size)
            lw = max(w, min(name_w, max(60, w * 1.8))) if lh else w
            sizes.append((lw, h + lh))
        span = sum(max(w * .75, h) for w, h in sizes) + len(sizes) * 16 * k
        c["mw"], c["mh"] = max(w for w, _ in sizes), max(h for _, h in sizes)
        name_w = measure(ctx.label(c["id"], c.get("label") or ""), ctx.st.font_size)
        c["R"] = max(24 * k, span / (2 * math.pi), c["mw"] / 2 + min(name_w, 60) / 2 + 6 * k) * ctx.scale(c["id"])
        c["stand_in"].update(ring_w=2 * c["R"] + c["mw"], ring_h=2 * c["R"] + c["mh"])


def _tight_rings(ctx, rings, present, k):
    """A ring's stand-in no larger than its members reach (a wide name at the top of the ring does not widen
    it), and the turns (c["turns"]) that keep it so, among which _expand_rings chooses."""
    for c in rings:
        mem = c["members"]
        n = len(mem)
        sizes = []
        for m in mem:
            w, h = _node_size(ctx, present[m], k, 70 * k)
            lh = _label_h(ctx, present[m], w)
            name_w = measure(ctx.label(m, present[m]["label"]), ctx.st.font_size)
            sizes.append((max(w, min(name_w, max(60, w * 1.8))) if lh else w, h + lh))
        sgn = 1 if c.get("clockwise", True) else -1
        ext = []
        for j in range(n):
            ang = [-math.pi / 2 + sgn * 2 * math.pi * ((i - j) % n) / n for i in range(n)]
            ext.append((2 * max(abs(c["R"] * math.cos(a)) + w / 2 for a, (w, _h) in zip(ang, sizes)),
                        2 * max(abs(c["R"] * math.sin(a)) + h / 2 for a, (_w, h) in zip(ang, sizes)), j))
        least = min(e_[0] for e_ in ext)
        c["turns"] = [j for bw, _bh, j in ext if bw <= least * 1.04]      # the turns that keep it narrow
        c["stand_in"].update(ring_w=min(least * 1.04, c["stand_in"]["ring_w"]),
                             ring_h=min(max(bh for bw, bh, j in ext if j in c["turns"]), c["stand_in"]["ring_h"]))


def _ring_cols(width, cw, k, dn):
    """The grid columns a ring takes: packed close (dn < 1) it may spill a third of a column, which the columns
    then give it."""
    if dn < 1:
        return max(1, math.ceil((width - .5 * cw) / cw))
    return max(1, math.ceil((width + 6 * k) / cw))


def _expand_rings(ctx, nodes, rings, ents, rels, k):
    """Once a ring has its place: its members on the circle in their order (clockwise unless told otherwise), turned
    so that the relations to things outside the ring are shortest."""
    by = {e["id"]: e for e in ents}
    for c in rings:
        sn = nodes.pop(c["id"])
        cx, cy, R = sn["x"], sn["y"], c["R"]
        mem = c["members"]
        n = len(mem)
        sgn = 1 if c.get("clockwise", True) else -1
        best = None
        for j in c.get("turns") or range(n):
            ang = [-math.pi / 2 + sgn * 2 * math.pi * ((i - j) % n) / n for i in range(n)]
            cost = 0.0
            for r in rels:
                for u, v in ((r["from"], r["to"]), (r["to"], r["from"])):
                    if u in mem and v not in mem and v in nodes and "x" in nodes[v]:
                        a = ang[mem.index(u)]
                        cost += math.hypot(cx + R * math.cos(a) - nodes[v]["x"], cy + R * math.sin(a) - nodes[v]["y"])
            if best is None or cost < best[0] - 1e-6:
                best = (cost, ang)
        for m, a in zip(mem, best[1]):
            e = by[m]
            w, h = _node_size(ctx, e, k, 70 * k)
            x, y = ctx.at(m, cx + R * math.cos(a), cy + R * math.sin(a))
            lh = _label_h(ctx, e, w)
            lw = max(w, min(measure(ctx.label(m, e["label"]), ctx.st.font_size), max(60, w * 1.8))) if lh else w
            nodes[m] = dict(sn, x=x, y=y - lh / 2, w=w, h=h, e=e, lw=lw, off=0, bw=70 * k, side="below", ang=a,
                            ring=c["id"], k=k * ctx.scale(m), lh=lh)
            nodes[m].pop("label_y", None)
        c["cx"], c["cy"] = cx, cy


def _draw_rings(ctx, rings, rels, nodes, lab_rects=None, geoms=None):
    """Each ring's steps as arcs of its circle (a relation between two neighbours on the ring), and the name in
    its centre. Returns the ids of the relations drawn here."""
    doc, st = ctx.doc, ctx.st
    done = set()
    doc.layer("relations")
    for c in rings:
        mem = [m for m in c["members"] if m in nodes]
        full = c["members"]
        n = len(full)
        cx, cy, R = c["cx"], c["cy"], c["R"]
        for r in rels:
            if r["from"] not in mem or r["to"] not in mem or _special(r):
                continue
            i, j = full.index(r["from"]), full.index(r["to"])
            if (j - i) % n == 1:
                d = 1
            elif (i - j) % n == 1:
                d = -1
            else:
                continue                      # across the ring: drawn as any other relation
            r = _rel(ctx, r)
            done.add(r["id"])
            d *= 1 if c.get("clockwise", True) else -1
            A, B = nodes[r["from"]], nodes[r["to"]]
            a0 = A["ang"]
            a1 = a0 + d * 2 * math.pi / n
            line, head, _ = RELATIONS.get(r["type"], ("solid", "arrow", ""))

            def pt(a):
                return cx + R * math.cos(a), cy + R * math.sin(a)

            def clear(nd, a, pad):          # off the member and the name under it
                x, y = pt(a)
                if y > nd["y"] + nd["h"] / 2:
                    return abs(x - nd["x"]) > nd["lw"] / 2 + pad or y > nd["y"] + nd["h"] / 2 + nd["lh"] + pad
                return abs(x - nd["x"]) > nd["w"] / 2 + pad or y < nd["y"] - nd["h"] / 2 - pad
            t0, t1, step = a0, a1, d * .02
            while not clear(A, t0, 2) and abs(t0 - a0) < abs(a1 - a0) * .45:
                t0 += step
            while not clear(B, t1, 3.5 if head != "none" else 2) and abs(t1 - a1) < abs(a1 - a0) * .45:
                t1 -= step
            p0, p1 = pt(t0), pt(t1)
            col = st.color("inhibit") if head == "tbar" and st.key not in ("line",) else st.color("activate")
            if r.get("color"):
                col = S.resolve_color(r["color"], st, "activate")
            dash = st.dash if (line == "dashed" or r.get("hypothesis") or r.get("dashed")) else None
            path = f"M{f(p0[0])},{f(p0[1])} A{f(R)},{f(R)} 0 0 {1 if d > 0 else 0} {f(p1[0])},{f(p1[1])}"
            if head == "equil":
                u0 = (-math.sin(t0) * d, math.cos(t0) * d)
                u1 = (-math.sin(t1) * d, math.cos(t1) * d)
                out = [_equil(doc, path, col, st.line, dash, p0, u0, p1, u1)]
            else:
                m_ = "" if head == "none" else f' marker-end="{doc.marker(head, col)}"'
                out = [f'<path d="{path}" {doc.line_paint(col, st.line, dash)}{m_}/>']
            am = (t0 + t1) / 2
            ctx.ring_paths.append([pt(t0 + (t1 - t0) * i_ / 10) for i_ in range(11)])
            if geoms is not None:
                geoms[r["id"]] = {"start": p0, "end": p1, "u0": (-math.sin(t0) * d, math.cos(t0) * d), "mid": pt(am),
                                  "horiz": abs(math.sin(am)) > abs(math.cos(am))}
            if r.get("hypothesis"):
                out.append(G.draw(doc, "question", *pt(am), 8, 8, color=st.color("accent")))
            lbl = ctx.label(r["id"], r.get("label", ""))
            if lbl:
                lk = _lab_kw(ctx)
                lsz = _lab_size(ctx)
                lx, ly = cx + (R + 5) * math.cos(am), cy + (R + 5 + lsz * .4) * math.sin(am)
                anc = "middle" if abs(math.cos(am)) < .35 else ("start" if math.cos(am) > 0 else "end")
                out.append(doc.text(lx, ly, lbl, size=lsz, anchor=anc, italic=lk.get("label_italic", True),
                                    cls="sc-rel-label", eid=f"lbl-{r['id']}",
                                    color=col if r.get("color") else lk.get("label_color", st.muted)))
                tw = measure(lbl, lsz)
                bx = lx - (tw / 2 if anc == "middle" else (tw if anc == "end" else 0))
                if lab_rects is not None:
                    lab_rects.append((bx, ly - lsz * .6, bx + tw, ly + lsz * .6))
            doc.add("relations", f'<g id="{esc(r["id"])}" class="sc-el sc-relation sc-ring-step" data-kind="relation" '
                                 f'data-type="{r["type"]}" data-from="{esc(r["from"])}" data-to="{esc(r["to"])}">'
                                 f'{"".join(out)}</g>')
            if geoms is not None:
                _step(ctx, r, geoms[r["id"]])
                _rel_mark(ctx, r, geoms[r["id"]])
        cl = ctx.label(c["id"], c.get("label") or "")
        if cl:
            x, y = ctx.at(c["id"], cx, cy)
            name = doc.text(x, y, cl, max_w=R * 1.3, eid="lbl-" + c["id"], weight=st.label_weight)
            doc.add("entities", f'<g id="{esc(c["id"])}" class="sc-el sc-cycle" data-kind="cycle" '
                                f'data-label="{esc(cl)}">{name}</g>')
            doc.box(c["id"], x - R * .6, y - st.font_size, R * 1.2, st.font_size * 2, kind="cycle", label=cl)
    return done


# ------------------------------------------------------------------ outlines
def _outline(ctx, x0, y0, x1, y1, envelope, colr, r, T, given=False):
    """A cell's closed outline (x0..x1, y0..y1): one line, or two with white between for an envelope. In the
    plain manner the inside stays white and the line is light grey, so that black is kept for text and arrows;
    elsewhere a pale fill with a darker edge. envelope "none": a tinted region with no line round it (given: the
    colour was asked for, and is used as it is)."""
    st = ctx.st
    plain = st.card == "plain" or st.fill == "none"
    if envelope == "none":
        fill = colr if given else S.mix(st.bg, colr, .3)
        if st.fill == "none":
            return (f'<rect x="{f(x0)}" y="{f(y0)}" width="{f(x1 - x0)}" height="{f(y1 - y0)}" rx="{f(r)}" '
                    f'fill="none" stroke="{st.muted}" stroke-width="{f(max(st.stroke, .5))}" '
                    f'stroke-dasharray="1 2"/>')
        return (f'<rect x="{f(x0)}" y="{f(y0)}" width="{f(x1 - x0)}" height="{f(y1 - y0)}" rx="{f(r)}" '
                f'fill="{fill}" stroke="none"/>')
    edge = (_soft(st) if st.card == "plain" else st.muted) if plain else S.darker(colr, .35)
    fill = st.bg if plain else S.mix(st.bg, colr, min(.5, st.compartment_fill * 1.5))
    sw = max(st.stroke, .5)
    out = (f'<rect x="{f(x0)}" y="{f(y0)}" width="{f(x1 - x0)}" height="{f(y1 - y0)}" rx="{f(r)}" '
           f'fill="{st.bg if envelope == "double" else fill}" stroke="{edge}" stroke-width="{f(sw)}"/>')
    if envelope == "double":
        out += (f'<rect x="{f(x0 + T)}" y="{f(y0 + T)}" width="{f(x1 - x0 - 2 * T)}" height="{f(y1 - y0 - 2 * T)}" '
                f'rx="{f(max(r - T, 2))}" fill="{fill}" stroke="{edge}" stroke-width="{f(sw)}"/>')
    return out


_TURN = {"left": -90, "right": 90, "bottom": 180, "top": 0}
_STADIUM = {"transporter", "channel", "receptor", "gpcr"}
_APPENDAGE = {"flagellum"}          # on the wall by its foot only, always drawn as itself
PAGE_H = 247 * 72 / 25.4            # the height of a journal page, pt


# ------------------------------------------------------------------ side reactions of a membrane protein
def _reactions(ctx, e, side, tv, ta, busy_in=False, busy_out=False, big=False, beside=False):
    """What a membrane protein does beside its main arrows, in the small type such things are written in: each
    "exchange" a curved arrow that touches the protein on the inside, its substrate at one end and its product at
    the head; each of "pumps" a short arrow through the membrane with the ion at its outer end. Worked out in the
    protein's own frame (a: along the membrane, v: into the cell, from its centre; tv and ta are its half
    thickness and half length there). side: the wall it sits on. busy_in / busy_out: a relation leaves the
    middle of that face. big: the substrates and products of an exchange are set at the label size (a closed
    cell, where they are read with the pathway), the ions stay small. Returns (shapes, along, inward, outward):
    the room they take along the membrane (in
    all, centred on the protein), into the cell and out of it (from the protein's faces). beside: on a top or
    bottom wall only the first exchange stands over the protein's inner face; each further one is set beside
    the protein's end in the small type, its two names one over the other (a stack, not a row along the wall)."""
    st = ctx.st
    ss = max(5.0, st.font_size * .75)
    es = st.font_size if big else ss            # the type of an exchange's two names
    stack = side in ("left", "right")
    shapes = []
    inward = outward = 0.0
    depth = es * 1.1
    c = depth / .75
    spans = []
    aside = []                # (exchanges set beside the protein's end)
    for x_ in e.get("exchange") or []:
        wi, wo = measure(x_["in"], es), measure(x_["out"], es)
        if beside and not stack and spans:
            aside.append(x_)
            continue
        if stack:
            d = es * (1.0 if busy_in else .72)
            spans.append((d, 2 * d + es * 1.15, wi, wo, x_))
            inward = max(inward, depth + 3 + max(wi, wo))
        else:
            d = max(es * .9, (wi + wo) / 4 + 1.5)
            spans.append((d, 2 * d + (wi + wo) / 2 + 3, wi, wo, x_))
            inward = max(inward, depth + es * 1.5)
    total = sum(sp[1] for sp in spans) + 2 * max(len(spans) - 1, 0)
    a = -total / 2
    lo = hi = 0.0
    for j, (d, span, wi, wo, x_) in enumerate(spans):
        a0 = a + span / 2
        a += span + 2
        lo, hi = min(lo, a0 - span / 2), max(hi, a0 + span / 2)
        v1 = tv + depth
        if stack:
            texts = [(a0 - d, v1 + 2.5, x_["in"], "in"), (a0 + d, v1 + 2.5, x_["out"], "in")]
        else:
            texts = [(a0 - d, v1 + es * .75, x_["in"], "mid"), (a0 + d, v1 + es * .75, x_["out"], "mid")]
        shapes.append({"kind": "exchange", "n": j + 1, "curve": [(a0 - d, v1), (a0 - d, v1 - c), (a0 + d, v1 - c),
                                                                (a0 + d, v1)],
                       "tip": (a0 + d, v1), "dir": (0, 1), "texts": texts, "size": es,
                       "label": f"{x_['in']} > {x_['out']}"})
    reach_a = ta
    for j, x_ in enumerate(aside):            # beside the protein's left end, the product nearer the cell
        d, dp = ss * .62, ss * .8
        a1 = -(reach_a + dp + 1)
        cc = dp / .75
        shapes.append({"kind": "exchange", "n": len(spans) + j + 1,
                       "curve": [(a1, -d), (a1 + cc, -d), (a1 + cc, d), (a1, d)], "tip": (a1, d), "dir": (-1, 0),
                       "texts": [(a1 - 2, -d, x_["in"], "end"), (a1 - 2, d, x_["out"], "end")], "size": ss,
                       "label": f"{x_['in']} > {x_['out']}"})
        reach_a = -a1 + 2 + max(measure(x_["in"], ss), measure(x_["out"], ss)) + 1
        lo, hi = min(lo, -reach_a), max(hi, ta)
    L = max(8.0, ss * 1.7)
    pumps = e.get("pumps") or []
    for j, pm in enumerate(pumps):
        wl = measure(pm["label"], ss)
        ext = L + 2.5 + (wl if stack else ss * 1.25) + 1
        inside = pm.get("at") == "inside"
        pa = (j - (len(pumps) - 1) / 2) * (ss * 1.5 if stack else wl + 6)
        if inside and spans:
            pa = lo - ss * (1 if stack else .6) - (0 if stack else wl / 2) - j * (ss * 1.5 if stack else wl + 6)
        elif (busy_in if inside else busy_out) and len(pumps) == 1:
            pa = ta * .55                    # beside the arrow that leaves the middle of that face
        sg = 1 if inside else -1
        lo, hi = min(lo, pa - (ss * .6 if stack else wl / 2)), max(hi, pa + (ss * .6 if stack else wl / 2))
        near, far = sg * (tv + 1.5), sg * (tv + L)
        away = (pm["direction"] == "out") != inside        # the head at the end away from the protein
        line = [(pa, near), (pa, far)] if away else [(pa, far), (pa, near)]
        text = (pa, sg * (tv + L + 2.5), pm["label"], "in" if inside else "out") if stack else \
            (pa, sg * (tv + L + 2 + ss * .6), pm["label"], "mid")
        shapes.append({"kind": "pump", "n": j + 1, "line": line, "tip": line[1],
                       "dir": (0, sg if away else -sg), "texts": [text], "label": pm["label"]})
        if inside:
            inward = max(inward, ext)
        else:
            outward = max(outward, ext)
    return shapes, 2 * max(-lo, hi), inward, outward


def _draw_reactions(ctx, eid, x, y, side, shapes):
    """The side reactions of a membrane protein centred at (x, y) on the wall `side` (see _reactions)."""
    doc, st = ctx.doc, ctx.st
    ss = max(5.0, st.font_size * .75)
    hs = max(2.2, st.arrow_size * .72)
    col = st.color("activate")

    def at(a, v):
        return {"left": (x + v, y + a), "right": (x - v, y + a), "top": (x + a, y + v), "bottom": (x + a, y - v)}[side]

    def way(da, dv):
        return {"left": (dv, da), "right": (-dv, da), "top": (da, dv), "bottom": (da, -dv)}[side]
    out = []
    for sh in shapes:
        sid = f"{eid}-{sh['kind']}{sh['n']}"
        if ctx.hidden(sid):
            continue
        if sh["kind"] == "exchange":
            p = [at(*q) for q in sh["curve"]]
            d = (f"M{f(p[0][0])},{f(p[0][1])} C{f(p[1][0])},{f(p[1][1])} {f(p[2][0])},{f(p[2][1])} "
                 f"{f(p[3][0])},{f(p[3][1])}")
        else:
            p = [at(*q) for q in sh["line"]]
            d = f"M{f(p[0][0])},{f(p[0][1])} L{f(p[1][0])},{f(p[1][1])}"
        (tx, ty), (ux, uy) = at(*sh["tip"]), way(*sh["dir"])
        body = [f'<path d="{d}" {doc.line_paint(col, max(.35, st.line * .85))}/>',
                f'<path d="M{f(tx + ux * hs * .35)},{f(ty + uy * hs * .35)} '
                f'L{f(tx - ux * hs * .65 - uy * hs * .42)},{f(ty - uy * hs * .65 + ux * hs * .42)} '
                f'L{f(tx - ux * hs * .65 + uy * hs * .42)},{f(ty - uy * hs * .65 - ux * hs * .42)} Z" fill="{col}"/>']
        for n_, (a, v, txt, mode) in enumerate(sh["texts"]):
            lx, ly = at(a, v)
            anc = "middle"
            if mode in ("start", "end"):      # (beside the protein's end: set from the arrow, away from it)
                anc = mode
            elif mode != "mid":               # beside a side wall: set from the arrow's end, away from the wall
                inward = (mode == "in")
                anc = "start" if (side == "left") == inward else "end"
            body.append(doc.text(lx, ly, txt, size=sh.get("size", ss), anchor=anc,
                                 eid=f"lbl-{sid}" + ("" if not n_ else f"-{n_ + 1}"),
                                 cls="sc-label sc-side-label"))
        bx, by = at(*sh["tip"])
        doc.box(sid, bx - ss, by - ss, 2 * ss, 2 * ss, kind=sh["kind"], label=sh["label"])
        out.append(f'<g id="{esc(sid)}" class="sc-el sc-{sh["kind"]}" data-kind="{sh["kind"]}" '
                   f'data-label="{esc(sh["label"])}">{"".join(body)}</g>')
    return "".join(out)


# ------------------------------------------------------------------ closed: one cell as a closed outline
def _m7_shape(e):
    """The outline a wall protein is drawn in when the spec names one: "box" (a small box with round corners),
    "disc" (a circle) or "lozenge" (a long round-ended shape); None: by its glyph."""
    return e.get("shape") if e.get("shape") in ("box", "disc", "lozenge") else None


def _m7_drawn(doc, own):
    """Everything drawn so far that a name set afterwards must not lie on: every piece of type and the boxes of
    the entities and their side reactions (x0, y0, x1, y1), without `own`."""
    out = [(t[1], t[2], t[1] + t[3], t[2] + t[4]) for t in doc.texts if t[3] > 0]
    out += [(b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"]) for i, b in doc.boxes.items()
            if b.get("kind") in ("entity", "exchange", "pump") and i != own]
    return out


def _m7_name_at(ctx, n, lbl, cands, lines_too=True):
    """Where the name of something on a cell's wall goes: the first of the places in cands ((x, y, anchor), the
    usual place first) where it lies on nothing drawn (n["avoid"]), on neither line of the wall and inside the
    page (n["walls"]); when none is clear, the one that covers least. The entity stays where it is."""
    avoid, walls = n.get("avoid"), n.get("walls") if lines_too else None
    if avoid is None or not lbl:
        return cands[0]
    fs = ctx.st.font_size
    lines = lbl.split("\n")
    tw, th = max(measure(t_, fs) for t_ in lines), len(lines) * fs * 1.2

    def cost(c):
        x, y, anc = c
        x0 = x - tw if anc == "end" else (x if anc == "start" else x - tw / 2)
        B = (x0 - 2, y - th / 2 - .5, x0 + tw + 2, y + th / 2 + .5)
        v = sum(max(0.0, min(B[2], q[2]) - max(B[0], q[0])) * max(0.0, min(B[3], q[3]) - max(B[1], q[1]))
                for q in avoid)
        if walls:
            (ox0, oy0, ox1, oy1), (jx0, jy0, jx1, jy1), (px0, px1) = walls
            outside = B[2] <= ox0 or B[0] >= ox1 or B[3] <= oy0 or B[1] >= oy1
            inside = B[0] >= jx0 and B[2] <= jx1 and B[1] >= jy0 and B[3] <= jy1
            if not (outside or inside):       # across a line of the wall, or between the two
                v += 40 + tw
            v += 1e3 * (max(0.0, px0 - B[0]) + max(0.0, B[2] - px1))
        return v
    best = None
    for c in cands:
        v = cost(c)
        if v < .5:
            return c
        if best is None or v < best[0] - 1e-6:
            best = (v, c)
    return best[1]


def _closed(ctx, W):
    """One cell drawn as a closed rounded outline that fills the figure: membrane entities sit on the outline at
    their "side" (with their side reactions), the rest inside in columns, what is extracellular (or marked
    "outside") in a strip outside the wall it faces, and a region set "beside" the cell (a neighbouring cell, a
    tissue) as a soft tint there. What is tied to a side wall stands next to that wall and a chain that starts
    there runs inward from it, so the arrows to the walls are short and do not cross the cell. With envelope
    "none" the cell is a tinted region with no line round it, no wider than what it holds."""
    doc, st, spec = ctx.doc, ctx.st, ctx.spec
    k = _kk(ctx, W)
    all_ents = [e for e in spec["entities"] if not ctx.hidden(e["id"])]
    all_rels = [r for r in spec["relations"] if not ctx.hidden(r["id"])]
    comps = {c["id"]: c for c in spec["compartments"]}
    plain = st.card == "plain"
    cellc = (next((c for c in comps.values() if c["type"] in ("cell", "cytoplasm")), None)
             or next((c for c in comps.values() if c["type"] == "membrane"), None) or {"id": "cell", "label": ""})
    env = next((c["envelope"] for c in comps.values() if c.get("envelope")), "single")
    bare = env == "none"
    wide = spec.get("wall") == "double" or any(c.get("wall") == "double" for c in comps.values())
    if wide:                  # two parallel outlines well apart, the wall's proteins lying across both
        env = "double"
    beside = {}
    for c in comps.values():
        if c.get("beside") in ("left", "right") and c["type"] not in ("membrane", "cell", "cytoplasm"):
            beside.setdefault(c["beside"], c)

    def place(e):
        c = comps.get(e.get("in") or "")
        g = G.GLYPHS.get(e["glyph"])
        if c is not None and c in beside.values():
            return "out"
        if e.get("outside"):
            return "out"
        if e.get("wall") or (c is not None and c["type"] == "membrane") or (
                c is None and g is not None and g.membrane):
            return "wall"
        if c is not None and c["type"] == "extracellular":
            return "out"
        return "in"
    # pinned: every thing inside says where it stands ("at"), or the figure says so ("arrange"). Nothing is then
    # packed: the cell is a fixed part of the page and "at" a part of its inside, so that size.scale changes the
    # type and the elements and nothing else (zs: the scale; the page is laid out that much narrower)
    ring_at = {m: c.get("at") for c in spec.get("cycles") or [] for m in c["members"]}
    held = [isinstance(e.get("at"), (list, tuple)) or isinstance(ring_at.get(e["id"]), (list, tuple))
            for e in all_ents if place(e) == "in"]
    pinned = bool(held) and not bare and "_k" not in spec and (spec.get("arrange") == "pinned" or all(held))
    zs = float(getattr(doc, "scale", 1) or 1) if pinned else 1.0
    ctx.pinned = pinned
    if pinned:
        k = _k(W * zs)
    T = ((15 * k if wide else 5.5 * k) if env == "double" else 0) / zs
    ents, rels, rings = _collapse_rings(ctx, all_ents, _lay_rels(all_rels), k)
    nb = _neighbors(rels)
    where = {e["id"]: place(e) for e in ents}
    side = {}
    on_wall = [e for e in ents if where[e["id"]] == "wall"]
    for n_, e in enumerate(on_wall):          # the wall it is told, or the one its neighbours suggest: what it
        s_ = e.get("side")                    # is linked to outside, then the wall proteins declared next to it
        for j in (nb.get(e["id"], []) if not s_ else ()):
            o = next((q for q in ents if q["id"] == j and where[j] == "out"), None)
            c = comps.get((o or {}).get("in") or "")
            s_ = s_ or (c.get("beside") if c is not None and c in beside.values() else (o or {}).get("side"))
        for q in ((on_wall[n_ - 1:n_] + on_wall[n_ + 1:n_ + 2]) if not s_ else ()):
            s_ = s_ or q.get("side")
        side[e["id"]] = s_ or "top"
    for e in ents:
        if where[e["id"]] == "out":
            c = comps.get(e.get("in") or "")
            lone = None
            if e.get("outside") and not e.get("side"):      # beside nothing on the wall: by what it does
                gives = any(r["from"] == e["id"] for r in rels)
                takes = any(r["to"] == e["id"] for r in rels)
                lone = "left" if gives and not takes else ("right" if takes and not gives else "top")
            side[e["id"]] = (c.get("beside") if c is not None and c in beside.values() else None) or e.get("side") \
                or next((side[j] for j in nb.get(e["id"], []) if where.get(j) == "wall"), None) or lone \
                or (next(iter(beside)) if beside and c is not None and c["type"] != "extracellular" else "top")
    fs = st.font_size
    nodes = {}
    spans = {}

    def size(e, kk, box_w):
        i = e["id"]
        pl = where[i]
        lab = ctx.label(i, e["label"])
        pill = pl == "wall" and e["glyph"] not in _APPENDAGE and (e["glyph"] in TEXT_GLYPHS or _m7_shape(e) or (
            plain and not e.get("color") and not ctx.o(i).get("color")) or e.get("face"))
        if pl == "wall" and e["glyph"] in _APPENDAGE:       # only its foot is in the wall: the rest sticks out
            gw, gh = glyph_size(e["glyph"], kk * ctx.scale(i))
            w, h = (gw, gw * .5) if side[i] in ("top", "bottom") else (gw * .5, gw)
            lw, lh = w, 0
            nodes[i] = {"w": w, "h": h, "k": kk * ctx.scale(i), "e": e, "lw": lw, "lh": lh, "bw": box_w, "pill": False,
                        "band": pl, "side": None, "reach": gh}
            return
        if pill:
            lines = wrap(lab, (34 if wide and side[i] in ("top", "bottom") else 62) * kk, fs) if lab else [""]
            shp, face = _m7_shape(e), e.get("face")
            h = len(lines) * fs * 1.2 + (4.5 if shp == "box" else 7)
            w = max(max(measure(t_, fs) for t_ in lines) + (7 if shp else 9), h)
            if shp == "disc":                               # a round protein: as wide as its name
                w = h = max(w, h)
            # (how far past the wall's lines it reaches: a lozenge well past both, a small box just past them)
            over = {"box": (5, 3.5), "disc": (8, 8)}.get(shp, (12, 7))
            if face:                                        # it lies against one line of the wall: no wider than
                spans[i] = 0.0                              # its name, and it takes no room outside the wall
            elif wide and side[i] in ("left", "right"):     # a lozenge that spans the double wall
                spans[i] = max(w, T * zs + over[0] * kk) / 2     # (as wide as it is at most, at any size of type)
                w = max(w, T + over[0] * kk)
            elif wide:
                spans[i] = max(h, T * zs + over[1] * kk) / 2
                h = max(h, T + over[1] * kk)
            if shp == "disc":
                w = h = max(w, h)
                if i in spans and not face:
                    spans[i] = max(spans[i], w / 2)
            lw, lh = w, 0
        else:
            w, h = _node_size(ctx, e, kk, box_w)
            if pl == "wall" and side[i] in ("left", "right"):
                w, h = h, w
            lh = 0 if pl == "wall" else _label_h(ctx, e, w)
            lw = w if pl == "wall" or not lh else max(w, min(measure(lab, fs), max(60, w * 1.8)))
        nodes[i] = {"w": w, "h": h, "k": kk * ctx.scale(i), "e": e, "lw": lw, "lh": lh, "bw": box_w, "pill": pill,
                    "band": pl if pl != "out" else f"out-{side[i]}", "side": None if pl == "wall" else "below"}
    for e in ents:            # (pinned, a module's name goes on two lines: its box is placed, not fitted)
        size(e, k, (24 if pinned and e["glyph"] == "box" else 70) * k)

    def ids(pl, s=None):
        return [e["id"] for e in ents if where[e["id"]] == pl and (s is None or side[e["id"]] == s)]
    sides = ("left", "right", "top", "bottom")
    wall = {s: ids("wall", s) for s in sides}
    outs = {s: ids("out", s) for s in sides}
    # at a corner of the cell ("side": "bottom right"): the end of that wall, an appendage out of the bend itself
    corner = {i: nodes[i]["e"]["corner"] for s in ("top", "bottom") for i in wall[s]
              if nodes[i]["e"].get("corner") in ("left", "right")}
    for i in [i for i in corner if list(corner.values()).count(corner[i]) > 1 and
              [j for j in corner if corner[j] == corner[i] and side[j] == side[i]][0] != i]:
        del corner[i]                             # (one thing a corner)
    wpad = {s: max([(nodes[i]["w"] if s in ("left", "right") else nodes[i]["h"]) / 2 for i in wall[s]
                    if not nodes[i]["e"].get("face")] + [0]) for s in sides}
    # the side reactions of the wall's proteins: room along the wall, inside it and outside it
    react = {}
    wex, wout = dict.fromkeys(sides, 0.0), dict.fromkeys(sides, 0.0)

    def reacts(i, s):         # (worked out again when a wall protein is given a width of its own)
        n = nodes[i]
        tv, ta = (n["w"] / 2, n["h"] / 2) if s in ("left", "right") else (n["h"] / 2, n["w"] / 2)
        row = n["e"].get("exchange_style")
        shapes, along, inw, outw = _reactions(ctx, n["e"], s, tv, ta,
                                              any(where.get(j) == "in" for j in nb.get(i, [])),
                                              any(where.get(j) == "out" for j in nb.get(i, [])), big=True,
                                              beside=row == "stacked" or (pinned and row != "row"))
        react[i] = shapes
        n["span"] = max(2 * ta, along)
        return inw, outw
    for s in sides:
        for i in wall[s]:
            if not (nodes[i]["e"].get("exchange") or nodes[i]["e"].get("pumps")):
                continue
            inw, outw = reacts(i, s)
            wex[s], wout[s] = max(wex[s], inw), max(wout[s], outw)
    for s in sides:           # an appendage reaches out of the cell: room for it, and for its name beside it
        for i in wall[s]:
            if nodes[i].get("reach") and i in corner:       # out of a bend it runs at 45 degrees
                wout[s] = max(wout[s], nodes[i]["reach"] * .76 + 2)
                wout[corner[i]] = max(wout[corner[i]], nodes[i]["reach"] * .72)
            elif nodes[i].get("reach"):
                name = measure(ctx.label(i, nodes[i]["e"]["label"]), fs) + 6
                wout[s] = max(wout[s], nodes[i]["reach"] + (name if s in ("left", "right") else 0))
    # the wall's proteins that are drawn as shapes carry their names outside the wall
    wlab = {s: max([(max(0, min(measure(ctx.label(i, nodes[i]["e"]["label"]), fs), 60) + 4 - nodes[i]["w"] / 2)
                     if s in ("left", "right") else fs * 1.3 + 3) for i in wall[s] if not nodes[i]["pill"]
                    and not nodes[i].get("reach") and ctx.label(i, nodes[i]["e"]["label"])] + [0]) for s in sides}
    lsz = _lab_size(ctx)

    def said(group):          # the widest label on a relation from one of the group to the wall (on two lines
        return min(9 * lsz, max([measure(ctx.label(r["id"], r.get("label") or ""), lsz) for r in rels   # if long)
                                 if r.get("label") and (r["from"] in group) != (r["to"] in group)] + [0]))
    def strips(dn_):          # the room outside each wall (less room for the arrows when things stand close)
        out = {}
        for s in sides:
            if s in ("left", "right"):
                v = (max(nodes[i]["lw"] for i in outs[s])
                     + max(22 * k * max(dn_, .5), said(outs[s]) + 10)) if outs[s] else 0
                if s in beside and not pinned:
                    v = max(v, W * .17)
            else:
                v = (max(nodes[i]["h"] + nodes[i]["lh"] for i in outs[s]) + 16 * k) if outs[s] else 0
            v = v + wlab[s] if s in ("left", "right") else max(v, wlab[s])
            out[s] = max(v, wout[s] + 1 if wout[s] else 0)
        return out
    strip = strips(1.0)
    widest = max([nodes[i]["lw"] for i in nodes if where[i] == "in"] + [30 * k])
    # how close things stand: as open as the page allows, closer (smaller gaps, the ring held tight) when the
    # type is large for the cell, so that a ring still leaves two columns beside it
    inner_all = ids("in")
    inner = [] if pinned else inner_all           # (pinned: nothing for the grid to place)
    ring_ids = {c["id"] for c in rings}
    present = {e["id"]: e for e in all_ents}
    dn, trimmed = 1.0, False
    for dn in ((1.0,) if bare or not inner else (1.0, .34)):
        strip = strips(dn)
        if dn < 1 and not trimmed:                # bare words stand closer: half the air round each
            trimmed = True
            for i in inner:
                if nodes[i]["e"]["glyph"] == "text":
                    nodes[i].update(w=nodes[i]["w"] - 6, lw=nodes[i]["lw"] - 6)
                elif nodes[i]["e"]["glyph"] == "box":       # and a module's name goes on two lines
                    w_, h_ = _node_size(ctx, nodes[i]["e"], k, 34 * k)
                    nodes[i].update(w=w_, lw=w_, h=h_, bw=34 * k)
        if dn < 1:
            _tight_rings(ctx, rings, present, k)
            for c in rings:
                nodes[c["id"]].update(w=c["stand_in"]["ring_w"], lw=c["stand_in"]["ring_w"],
                                      h=c["stand_in"]["ring_h"])
        width = W - 2 * MARGIN - strip["left"] - strip["right"] - 2 * (wpad["left"] + wpad["right"]) - 2 - 2 * T \
            - 2 * 9 * k * dn - wex["left"] - wex["right"]
        ws = sorted(nodes[i]["lw"] for i in inner if i not in ring_ids) or [20 * k]
        cw_ = max(ws[len(ws) // 2], ws[-1] * .6) + 12 * k * dn
        rc = max([_ring_cols(nodes[c["id"]]["lw"], cw_, k, dn) for c in rings] + [0])
        want = min(rc + 2 if rings else 3, math.ceil(math.sqrt(1.5 * len(inner))))
        if int((width + 12 * k * dn) // cw_) >= want:
            break
    room = W - 2 * MARGIN - strip["left"] - strip["right"] - 2 * (wpad["left"] + wpad["right"]) - 2 - 2 * T \
        - 2 * (12 if bare else 9 * dn) * k - wex["left"] - wex["right"]
    if room < widest:         # a narrow page: the strips outside give up the room they keep for arrow labels
        floor = {s: (max(nodes[i]["lw"] for i in outs[s]) + 10 * k + wlab[s]) if outs[s] and s not in beside
                 else strip[s] for s in ("left", "right")}
        spare = sum(max(0, strip[s] - floor[s]) for s in ("left", "right"))
        for s in ("left", "right"):
            strip[s] -= max(0, strip[s] - floor[s]) * min(1.0, (widest - room) / max(spare, 1e-6))
    top = MARGIN + (st.title_size * 2 if spec.get("show_title") and spec.get("title") else 0)
    cx0 = MARGIN + strip["left"] + wpad["left"] + 1
    cx1 = W - MARGIN - strip["right"] - wpad["right"] - 1
    cy0 = top + strip["top"] + wpad["top"] + 1
    pad = (12 if bare else 9 * dn) * k
    ix0, ix1 = cx0 + T + wpad["left"] + pad + wex["left"], cx1 - T - wpad["right"] - pad - wex["right"]
    iy0 = cy0 + T + wpad["top"] + pad + wex["top"]

    # inside: a grid over the whole interior. The first chain the spec declares runs along the top from its wall
    # inward; everything else takes the cell that keeps its arrows short, straight and uncrossed (several
    # placements are tried, the one with the fewest crossings is kept); the grid is then spread over the cell
    inset = set(inner)
    in_ents = [e for e in ents if e["id"] in inner]
    in_rels = [r for r in rels if r["from"] in inset and r["to"] in inset]
    rank, back = _ranks(in_ents, in_rels)
    ties = [(i, side[j], j) for i in inner for j in dict.fromkeys(nb.get(i, []))
            if where.get(j) in ("wall", "out") and side.get(j)]
    gathered = [[i for i in r["from_all"] if i in inset] for r in all_rels if r.get("from_all")]
    gap = 9 * k * max(dn, .7)
    cgap = 7.0 if dn < 1 else 0.0                 # packed close, an arrow along a row still has a length
    ones = [i for i in inner if i not in ring_ids]
    lws = sorted(nodes[i]["lw"] for i in ones) or [20 * k]
    cw0 = max(lws[len(lws) // 2], lws[-1] * .6) + 12 * k * dn     # a grid cell: as wide as most things are
    # room for what an author placed ("at"): the grid then has eight columns whatever the size of the type, and
    # a name too wide for one of them takes two
    keepC = 0
    if "_k" not in spec and not bare and any(isinstance(nodes[i]["e"].get("at"), (list, tuple)) for i in inner):
        keepC = 8
        if keepC > int((ix1 - ix0 + 12 * k * dn) // cw0):
            cw0 = (ix1 - ix0 + 12 * k * dn) / keepC - .01
        else:
            keepC = 0
    for _ in range(6):        # (a grid too wide for the cell is laid again with wider cells: fewer columns,
        ch0 = max([nodes[i]["h"] + nodes[i]["lh"] for i in ones] + [10 * k]) + 2 * gap
        cells = {i: (_ring_cols(nodes[i]["lw"], cw0, k, dn) if i in ring_ids or (dn < 1 and not keepC) else
                     max(1, math.ceil((nodes[i]["lw"] + (3 if keepC else 6) * k) / cw0)),
                     max(1, math.ceil((nodes[i]["h"] + nodes[i]["lh"] + gap * (.4 if dn < 1 and i in ring_ids else 1))
                                      / ch0))) for i in inner}
        ones = [i for i in inner if cells[i] == (1, 1)]
        fit = max(1, int((ix1 - ix0 + 12 * k * dn) // cw0))
        lsz_gap = max([measure(ctx.label(r["id"], r.get("label") or ""), lsz) for r in in_rels if r.get("label")] + [0])
        if bare:                  # a region with no outline is no wider than what it holds
            fit = min(fit, max(2, math.ceil(math.sqrt(sum(a_ * b_ for a_, b_ in cells.values()) * 1.3)),
                               max([a_ for a_, _b in cells.values()] + [1])))
        edges = list(dict.fromkeys((r["from"], r["to"]) for r in in_rels if r["from"] != r["to"]
                                   and not r.get("to_relation")))
        onto = {}                 # what acts on a step stands beside the middle of that step's line
        for r in rels:
            if r.get("to_relation") and r["from"] in inset:
                onto.setdefault((r["from"], r["id"]), []).append(r["to"])
        edges += [(a_, tuple(v)) for (a_, _id), v in onto.items() if len(v) == 2 and all(q in inset for q in v)
                  and a_ not in v]
        edges += [(a_, v[0]) for (a_, _id), v in onto.items() if len(v) == 1 and v[0] in inset and a_ != v[0]]
        head = next((b_ if b_ in inset and a_ not in inset else a_ if a_ in inset else b_
                     for a_, b_ in ((r["from"], r["to"]) for r in rels) if a_ in inset or b_ in inset), None)
        chain = []
        while head is not None and head not in ring_ids and head not in chain:
            chain.append(head)
            head = next((r["to"] for r in in_rels if r["from"] == head and r["to"] not in chain), None)
        chain_side = next((s_ for i, s_, _j in ties if chain and i == chain[0] and s_ in ("left", "right")), "left")
        pins = {i: tuple(nodes[i]["e"]["at"]) for i in inner if isinstance(nodes[i]["e"].get("at"), (list, tuple))}
        chain = [i for i in chain if i not in pins] if pins else chain      # (what is pinned is where it is put)
        grid, nC, nR = None, 1, 1
        if inner:
            tried = []
            for C, start in ((fit, 0), (fit, 1), (fit, 2), (fit - 1, 0)):
                C = max(C, max(a_ for a_, _b in cells.values()), 1)
                tried.append(_grid_place(inner, cells, edges, ties, gathered, chain[:C], chain_side, C, (cw0, ch0),
                                         start, pins))
                if tried[-1][0] <= 0:
                    break
            # (packed close, a wide grid is worth a crossing more than a narrow, tall one)
            _cost, grid, nC, nR = min(tried, key=lambda t_: t_[0] + (.75 * t_[3] if dn < 1 else 0))
        colw, rowh = [0.0] * nC, [0.0] * nR
        for i in ones:
            colw[grid[i][0]] = max(colw[grid[i][0]], nodes[i]["lw"])
            rowh[grid[i][1]] = max(rowh[grid[i][1]], nodes[i]["h"] + nodes[i]["lh"])
        for i in inner:           # a ring spans several columns and rows: together they are as large as it is
            if i not in ones:
                (c0, r0), (bw, bh) = grid[i], cells[i]
                lack = nodes[i]["lw"] - sum(colw[c0:c0 + bw]) - (bw - 1) * 12 * k
                for c_ in range(c0, c0 + bw):
                    colw[c_] += max(0, lack) / bw
                lack = nodes[i]["h"] + nodes[i]["lh"] - sum(rowh[r0:r0 + bh]) - (bh - 1) * 2 * gap
                for r_ in range(r0, r0 + bh):
                    rowh[r_] += max(0, lack) / bh
        if nC == 1 or sum(colw) + (nC - 1) * max(4 * k * dn, cgap) <= (ix1 - ix0) * (1 if dn == 1 else 1.03) + .5:
            break
        if keepC:                 # (the columns are kept: they close up, and each row is spread clear below)
            break
        # (one column fewer; a cell never narrower than it was, or a wide ring would span ever more of them)
        cw0 = cw0 * 1.4 if dn == 1 else max(cw0 * 1.12, (ix1 - ix0 + 12 * k * dn) / max(min(nC, fit) - 1, 1) - .5)
    R = nC
    if bare:
        want = max(sum(colw) + (R - 1) * max(30 * k, lsz_gap + 12), 64 * k)
        cut = (ix1 - ix0 - want) / 2
        if cut > 0:
            ix0, ix1, cx0, cx1 = ix0 + cut, ix1 - cut, cx0 + cut, cx1 - cut
    if dn < 1 and nC < min(want, 3) and getattr(doc, "scale", 1) > 1:
        doc.tight = "the cell"                    # type too large for the cell: render steps the scale down
    spare = max(0, ix1 - ix0 - sum(colw) - (R - 1) * cgap) / max(R, 1)
    colx, cur = [], ix0 + spare / 2
    for r in range(R):
        colx.append(cur + colw[r] / 2)
        cur += colw[r] + spare + cgap
    if R > 1 and colx[-1] + colw[-1] / 2 > ix1 + .5:             # wider than the cell: the columns close up
        sq = max(0.0, ix1 - ix0 - colw[0] / 2 - colw[-1] / 2) / (colx[-1] - colx[0])
        colx = [ix0 + colw[0] / 2 + (c - colx[0]) * sq for c in colx]
    foot = st.small_size * 1.7 if ctx.label(cellc["id"], cellc.get("label") or "") else 0
    while True:               # taller than a page: the spacing gives way first
        need = [sum(rowh) + len(rowh) * gap * 2,
                max(sum(nodes[i].get("span", nodes[i]["h"]) + gap for i in wall[s]) for s in ("left", "right"))
                - 2 * pad,
                max(sum(nodes[i]["h"] + nodes[i]["lh"] + gap * 2.2 for i in outs[s]) for s in ("left", "right"))
                - 2 * pad,
                (40 if bare else 70) * k]
        iy1 = iy0 + max(need) + foot
        cy1 = iy1 + pad + wpad["bottom"] + T + wex["bottom"]
        H = cy1 + wpad["bottom"] + strip["bottom"] + MARGIN + 1
        if "_k" in spec or ((H <= W * .66 or gap <= max(6.5 if dn < 1 else 5.0, 5.5 * k * dn))
                            and (H <= PAGE_H or gap <= 2.5)):
            break                 # (and a cell much taller than it is wide closes up a little before that)
        gap *= .9
    room = iy1 - foot - iy0
    slack = max(0, room - sum(rowh)) / max(nR, 1)
    rowy, cur = [], iy0 + slack / 2
    for r in range(nR):
        rowy.append(cur + rowh[r] / 2)
        cur += rowh[r] + slack
    rr = 14 * k if not bare else max(6 * k, min((cx1 - cx0) * .45, (cy1 - cy0) * .45, 3.2 * pad))
    if wide:                  # (the inner outline keeps a round corner too)
        rr = min(14 * k + T, (cy1 - cy0) * .3)

    if pinned:                # the cell as a part of the page, the same at every size of type
        inner = inner_all
        head = max(1.5, zs)                       # room outside the wall for type up to 1.5 times as large
        strip = strips(1.0)
        need = {s: max(0.0, head * (strip[s] + max([spans.get(i, nodes[i]["w" if s in ("left", "right") else "h"] / 2)
                                                    for i in wall[s]] + [0])) - T * zs / 2) for s in sides}
        for s, c in beside.items():               # the region beside it: the part of the page it is given
            need[s] = c["width"] * W * zs - MARGIN if c.get("width") else max(need[s], W * zs * .2)
        top = (MARGIN + (st.title_size * 2 * head if spec.get("show_title") and spec.get("title") else 0)) / zs
        cx0, cx1 = (MARGIN + need["left"] + .5) / zs, W - (MARGIN + need["right"] + .5) / zs
        cy0 = top + (need["top"] + .5) / zs
        ix0, ix1, iy0 = cx0 + T, cx1 - T, cy0 + T
        asp = spec.get("aspect")
        if not asp:                               # as tall as its rows of things need, between 2:1 and 5:4
            rows_ = len({round(nodes[i]["e"]["at"][1], 1) for i in inner if nodes[i]["e"].get("at")}) or 1
            tall = max([nodes[i]["h"] + nodes[i]["lh"] for i in inner] + [10 * k]) * 2.2 * rows_ * head / zs
            asp = max(1.25, min(2.0, (ix1 - ix0) / max(tall, 1)))
        iy1 = iy0 + (ix1 - ix0) / asp
        cy1 = iy1 + T
        H = cy1 + (need["bottom"] + MARGIN + 1) / zs
        rr = min(14 * k / zs + T, (cy1 - cy0) * .3)
        pad = -6 * k / zs
        for c in rings:                           # a ring as large as the spec says, its first member at the top
            c["R"] = c["radius"] * (ix1 - ix0) if c.get("radius") else c["R"] * head / zs
            c["turns"] = [0]

    # every row and column of things takes its order and spacing from what its members are related to
    pos = {}
    lines = []            # (ids, free axis, lo, hi, gap)
    loose = [i for i in inner if pinned and not nodes[i]["e"].get("at")]
    for j, i in enumerate(loose):                 # (pinned, but this one was given no place: along the foot)
        pos[i] = [ix0 + (ix1 - ix0) * (j + 1) / (len(loose) + 1), iy1 - nodes[i]["h"] / 2 - nodes[i]["lh"] - 4]
        doc.notes = list(getattr(doc, "notes", []) or []) + [
            f"'{i}' has no \"at\" in a pinned cell: it is set at the foot of the cell"]
    for i in inner:
        if pinned:
            if i not in pos:
                ax_, ay_ = nodes[i]["e"]["at"]
                pos[i] = [ix0 + ax_ * (ix1 - ix0), iy0 + ay_ * (iy1 - iy0)]
            continue
        (c0, r0), (bw, bh) = grid[i], cells[i]
        pos[i] = [(colx[c0] - colw[c0] / 2 + colx[c0 + bw - 1] + colw[c0 + bw - 1] / 2) / 2,
                  (rowy[r0] - rowh[r0] / 2 + rowy[r0 + bh - 1] + rowh[r0 + bh - 1] / 2) / 2 - nodes[i]["lh"] / 2]
    if keepC:                 # things of one row keep clear of each other, inside the cell
        for r_ in range(nR):
            row = sorted((i for i in inner if grid[i][1] <= r_ < grid[i][1] + cells[i][1]), key=lambda i: pos[i][0])
            if len(row) > 1 or (row and (pos[row[0]][0] - nodes[row[0]]["lw"] / 2 < ix0
                                         or pos[row[0]][0] + nodes[row[0]]["lw"] / 2 > ix1)):
                for i, x_ in zip(row, pack_1d([pos[i][0] for i in row], [nodes[i]["lw"] for i in row], 4 * k,
                                              ix0 - pad * .5, ix1 + pad * .5)):
                    pos[i][0] = x_
    fixed = {"left": cx0 + T / 2, "right": cx1 - T / 2, "top": cy0 + T / 2, "bottom": cy1 - T / 2}
    for s in sides:
        ax = 1 if s in ("left", "right") else 0
        lo, hi = (cy0 + rr, cy1 - rr) if ax else (cx0 + rr, cx1 - rr)
        for j, i in enumerate(wall[s]):
            free = lo + (hi - lo) * (j + 1) / (len(wall[s]) + 1)
            pos[i] = [fixed[s], free] if ax else [free, fixed[s]]
        for i in [i for i in wall[s] if i in corner]:
            sg = 1 if corner[i] == "right" else -1
            vs = 1 if s == "bottom" else -1
            n = nodes[i]
            if n.get("reach"):                # its foot in the bend, its name under the wall beside it
                bend = (rr - T / 2) * .7071
                pos[i] = [(cx1 - rr if sg > 0 else cx0 + rr) + sg * bend,
                          (cy1 - rr if vs > 0 else cy0 + rr) + vs * bend]
                take = rr * .3 + n["w"] / 2 + 4 + measure(ctx.label(i, n["e"]["label"]), fs)
            else:
                pos[i] = [(cx1 - rr - n["w"] / 2) if sg > 0 else (cx0 + rr + n["w"] / 2), fixed[s]]
                take = n["w"] + gap
            lo, hi = (lo + take, hi) if sg < 0 else (lo, hi - take)
        put = set()
        for i in wall[s]:                     # where along its wall the spec says ("along": 0 to 1)
            if i not in corner and nodes[i]["e"].get("along") is not None:
                a0, a1 = (cy0, cy1) if ax else (cx0, cx1)
                pos[i][ax] = a0 + nodes[i]["e"]["along"] * (a1 - a0)
                put.add(i)
        for i in wall[s]:                     # as wide as the spec says, and against one line of the wall ("face")
            n = nodes[i]
            if i in corner or not n.get("pill"):
                continue
            if n["e"].get("width"):
                n["w"] = n["lw"] = max(n["w"] if n["e"]["glyph"] in TEXT_GLYPHS else n["h"],
                                       n["e"]["width"] * (ix1 - ix0))
                if i in react:
                    reacts(i, s)
            if n["e"].get("face"):
                half = (n["w"] if ax else n["h"]) / 2
                into = (1 if s in ("left", "top") else -1) * (1 if n["e"]["face"] == "inner" else -1)
                pos[i][1 - ax] = fixed[s] + into * (T / 2 + half - .5)
        lines.append(([i for i in wall[s] if i not in corner and i not in put], ax, lo, hi, gap))
        own = strip[s] - wlab[s]              # the part of the strip the things outside stand in
        if s == "left":
            at = cx0 - 1 - wpad[s] - wlab[s] - (own / 2 + 4 * k if s not in beside else own * .55)
        elif s == "right":
            at = cx1 + 1 + wpad[s] + wlab[s] + (own / 2 + 4 * k if s not in beside else own * .55)
        elif s == "top":
            at = top + (strip[s] - 8 * k) / 2
        else:
            at = H - MARGIN - (strip[s] - 8 * k) / 2
        lo, hi = (cy0 + 4, cy1 - 4 - (st.small_size * 2 if s in beside else 0)) if ax else (cx0, cx1)
        for j, i in enumerate(outs[s]):
            free = lo + (hi - lo) * (j + 1) / (len(outs[s]) + 1)
            pos[i] = [at, free] if ax else [free, at]
            if ax:
                nodes[i]["bow"] = 1 if s == "left" else -1
        put = set()
        box_ = {"left": (MARGIN / zs, cy0, cx0, cy1), "right": (cx1, cy0, W - MARGIN / zs, cy1),
                "top": (cx0, top, cx1, cy0), "bottom": (cx0, cy1, cx1, H - MARGIN / zs)}[s]
        for i in outs[s]:                     # where in its strip, or in the region beside the cell ("at")
            if isinstance(nodes[i]["e"].get("at"), (list, tuple)):
                ax_, ay_ = nodes[i]["e"]["at"]
                pos[i] = [box_[0] + ax_ * (box_[2] - box_[0]), box_[1] + ay_ * (box_[3] - box_[1])]
                put.add(i)
        lines.append(([i for i in outs[s] if i not in put], ax, lo, hi, gap * 2.2))

    def extent(i, ax):
        n = nodes[i]
        if where[i] == "wall":
            return n.get("span") or (n["h"] if ax else n["lw"])
        return n["h"] + n["lh"] if ax else n["lw"]

    def wanted(i, ax, members, gap_, keep):
        # a neighbour in its own row or column counts three times: an arrow along the row should not have to
        # pass over what stands between the two
        ns = [pos[j][ax] for j in nb.get(i, []) if j in pos for _ in range(3 if j in members else 1)]
        want = keep * pos[i][ax] + (1 - keep) * sum(ns) / len(ns) if ns else pos[i][ax]
        only = nb.get(i, [])
        if len(set(only)) == 1 and only[0] in members:      # tied to one neighbour in its own row: on the side
            j = only[0]                                     # of it away from the neighbour's other ties
            rest = [pos[q][ax] for q in nb.get(j, []) if q != i and q in pos]
            if rest:
                sgn = -1 if sum(rest) / len(rest) > pos[j][ax] else 1
                want = pos[j][ax] + sgn * ((extent(i, ax) + extent(j, ax)) / 2 + gap_)
        return want + (nodes[i]["lh"] / 2 if ax else 0)
    for _ in range(0 if pinned else 12):          # (pinned: what has no place of its own stays evenly spread)
        for members, ax, lo, hi, gap_ in lines:
            if not members:
                continue
            desired = [wanted(i, ax, members, gap_, .35) for i in members]
            sizes = [extent(i, ax) for i in members]
            for i, p in zip(members, pack_1d(desired, sizes, gap_, lo, hi)):
                pos[i][ax] = p - (nodes[i]["lh"] / 2 if ax else 0)
    for i, n in nodes.items():
        n["x"], n["y"] = ctx.at(i, *pos[i])
        if where[i] == "wall":
            n["prefer"] = "h" if side[i] in ("left", "right") else "v"
            n["corner"] = corner.get(i)
    _expand_rings(ctx, nodes, rings, all_ents, rels, k)
    for i, n in nodes.items():
        n.setdefault("pill", False)

    # the region beside the cell, then the cell over it
    for s, c in beside.items():
        colr = S.resolve_color(ctx.o(c["id"]).get("color") or c.get("color"), st, "organelle")
        x_0, x_1 = (cx1 - rr, W - MARGIN / zs) if s == "right" else (MARGIN / zs, cx0 + rr)
        gid = doc.uid("fade")
        soft = S.mix(st.bg, colr, .75 if plain else .5)
        stops = [(0, soft, 1), (.72, soft, 1), (1, soft, 0)] if s == "right" else [(0, soft, 0), (.28, soft, 1),
                                                                                 (1, soft, 1)]
        doc.defs[gid] = (f'<linearGradient id="{gid}" x1="0" y1="0" x2="1" y2="0">' + "".join(
            f'<stop offset="{f(o)}" stop-color="{col}" stop-opacity="{f(a)}"/>' for o, col, a in stops)
            + '</linearGradient>')
        cl = ctx.label(c["id"], c.get("label") or "") if spec.get("_comp_labels") is not False else ""
        mid = (cx1 + wpad["right"] + W - MARGIN) / 2 if s == "right" else (MARGIN + cx0 - wpad["left"]) / 2
        svg = (f'<rect x="{f(x_0)}" y="{f(cy0)}" width="{f(x_1 - x_0)}" height="{f(cy1 - cy0)}" rx="{f(rr)}" '
               f'fill="url(#{gid})"/>')
        if cl:
            svg += doc.text(mid, cy1 - st.small_size * 1.3, cl, weight="bold", eid=f"lbl-{c['id']}",
                            cls="sc-label sc-comp-label")
        doc.add("compartments", f'<g id="{esc(c["id"])}" class="sc-el sc-compartment sc-region" '
                                f'data-kind="compartment" data-type="{c["type"]}">{svg}</g>')
        doc.box(c["id"], min(x_0, x_1), cy0, abs(x_1 - x_0), cy1 - cy0, kind="compartment", label=cl)
    given = ctx.o(cellc["id"]).get("color") or cellc.get("color")
    colr = S.resolve_color(given, st, "cell")
    cl = ctx.label(cellc["id"], cellc.get("label") or "") if spec.get("_comp_labels") is not False else ""
    svg = _outline(ctx, cx0, cy0, cx1, cy1, env, colr, rr, T, given=bool(given))
    if cl:
        svg += doc.text(ix0 - pad * .3, iy1 - st.small_size * .5, cl, size=st.small_size, anchor="start",
                        color=st.muted, eid=f"lbl-{cellc['id']}", cls="sc-label sc-comp-label")
    doc.add("compartments", f'<g id="{esc(cellc["id"])}" class="sc-el sc-compartment sc-closed" '
                            f'data-kind="compartment" data-type="cell" data-envelope="{env}">{svg}</g>')
    doc.box(cellc["id"], cx0, cy0, cx1 - cx0, cy1 - cy0, kind="compartment", label=cl)

    nodes = {i: n for i, n in nodes.items() if i not in ctx.ghost}
    # the arrows' weight: the figure's "weight", else in the plain manner the heavier line such maps are drawn in
    ctx.st = doc.style = _heavy(st, spec.get("weight") or (1.0 if plain and "_k" not in spec else None))
    try:
        _draw_relations(ctx, all_rels, nodes, back, rings=rings)
    finally:
        ctx.st = doc.style = st
    edge = (_soft(st) if plain else st.muted) if plain or st.fill == "none" else S.darker(colr, .35)
    # (what carries its name outside the wall is drawn last: the name keeps clear of everything on the wall)
    for i, n in sorted(nodes.items(), key=lambda q: where.get(q[0]) == "wall" and not q[1].get("pill")):
        e = n["e"]
        if where.get(i) == "wall":
            if not n.get("pill"):
                n["avoid"] = _m7_drawn(doc, i)
                n["walls"] = ((cx0, cy0, cx1, cy1), (cx0 + T, cy0 + T, cx1 - T, cy1 - T),
                              (MARGIN / zs, W - MARGIN / zs))
            doc.add("entities", _draw_wall_entity(ctx, e, n, side[i], edge))
            if react.get(i):
                doc.add("entities", _draw_reactions(ctx, i, n["x"], n["y"], side[i], react[i]))
        else:
            doc.add("entities", _draw_entity(ctx, e, n, n["side"]))
        doc.box(i, n["x"] - n["w"] / 2, n["y"] - n["h"] / 2, n["w"], n["h"], kind="entity", label=e["label"],
                glyph=e["glyph"])
    H = max(H, _set_labels(ctx, W) + MARGIN)
    doc.h = _key(ctx, _keyed(all_rels, nodes), H, W)


_PLACED = {}        # placements already worked out (the same cell drawn again, at another scale or in the editor)


def _grid_place(order, cells, edges, ties, groups, chain, chain_side, C, unit, start=0, pins=None):
    """_grid_place_ as it was worked out before for the same things (the proportions of a grid cell rounded, so
    that one arrangement serves every scale)."""
    ratio = max(.3, min(3.0, round(unit[1] / max(unit[0], 1e-6) * 5) / 5))
    key = repr((order, sorted(cells.items()), edges, ties, groups, chain, chain_side, C, ratio, start,
                sorted((pins or {}).items())))
    if key not in _PLACED:
        if len(_PLACED) > 400:
            _PLACED.clear()
        _PLACED[key] = _grid_place_(order, cells, edges, ties, groups, chain, chain_side, C, (10.0, 10.0 * ratio),
                                    start, pins)
    cost, out, nc, nr = _PLACED[key]
    return cost, dict(out), nc, nr


def _grid_place_(order, cells, edges, ties, groups, chain, chain_side, C, unit, start=0, pins=None):
    """Places for the things inside a closed cell on a grid C columns wide. order: their ids as declared; cells:
    {id: (columns, rows)} each takes (a ring takes several); edges: [(a, b)] the relations between them; ties:
    [(id, side, key)] what is linked to something on or outside a wall; groups: what one brace gathers; chain:
    the first declared chain, set along the top row from chain_side inward; unit: the size of a grid cell in pt.
    Greedy, then moves and swaps while they help: an arrow costs its length (more when it is not straight along
    a row or a column), a crossing of two arrows or an arrow over a third thing costs far more.
    pins: {id: (x, y)} places an author gave (0 to 1 across and down the cell): those things take the grid cell
    there and stay, the rest is packed round them.
    Returns (crossings and overlaps left, {id: (column, row)}, columns, rows) with empty rows and columns dropped."""
    cw, ch = unit
    need = sum(a * b for a, b in cells.values())
    R = max(math.ceil(need / C) + 2, max(b for _a, b in cells.values()) + 1, 2)
    X = 3.0 * max(cw, ch)
    pos, occ = {}, {}
    linked = {u for a, b in edges for u in (a,) + (b if isinstance(b, tuple) else (b,))} \
        | {t[0] for t in ties} | {u for g in groups for u in g}
    loose = [u for u in order if u not in linked]
    segs = [(a, b, None) for a, b in edges] + [(u, None, s) for u, s, _j in ties]
    pairs = [(a, b, 1.5) for g in groups for i, a in enumerate(g) for b in g[i + 1:]]
    by_key = {}
    for u, _s, j in ties:
        by_key.setdefault(j, []).append(u)
    pairs += [(a, b, 1.0) for g in by_key.values() for i, a in enumerate(g) for b in g[i + 1:]]
    of = {}
    for n, (a, b, _s) in enumerate(segs):
        for u in (a,) + (b if isinstance(b, tuple) else (b,) if b is not None else ()):
            of.setdefault(u, []).append(n)

    def centre(u):
        (c, r), (bw, bh) = pos[u], cells[u]
        return (c + bw / 2) * cw, (r + bh / 2) * ch

    def rect(u):
        if u not in rcache:
            (c, r), (bw, bh) = pos[u], cells[u]
            rcache[u] = (c * cw + cw * .12, r * ch + ch * .15, (c + bw) * cw - cw * .12, (r + bh) * ch - ch * .15)
        return rcache[u]

    lcache = {}

    def line(n):
        if n not in lcache:
            lcache[n] = line_(n)
        return lcache[n]

    def touch(*us):
        for u in us:
            for n in of.get(u, ()):
                lcache.pop(n, None)
            rcache.pop(u, None)
    rcache = {}

    def line_(n):
        a, b, s = segs[n]
        if a not in pos or (b is not None and any(u not in pos for u in (b if isinstance(b, tuple) else (b,)))):
            return None
        p = centre(a)
        if isinstance(b, tuple):                 # onto the middle of the line between two others
            (x1, y1), (x2, y2) = centre(b[0]), centre(b[1])
            return p, ((x1 + x2) / 2, (y1 + y2) / 2)
        if b is not None:
            return p, centre(b)
        return p, {"left": (-cw * .6, p[1]), "right": (C * cw + cw * .6, p[1]), "top": (p[0], -ch * .6),
                   "bottom": (p[0], R * ch + ch * .6)}[s]

    def crosses(l1, l2):
        (a, b), (c, d) = l1, l2
        d1 = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        d2 = (b[0] - a[0]) * (d[1] - a[1]) - (b[1] - a[1]) * (d[0] - a[0])
        d3 = (d[0] - c[0]) * (a[1] - c[1]) - (d[1] - c[1]) * (a[0] - c[0])
        d4 = (d[0] - c[0]) * (b[1] - c[1]) - (d[1] - c[1]) * (b[0] - c[0])
        return d1 * d2 < -1e-9 and d3 * d4 < -1e-9

    def local(us):
        """(bad, length) of everything that touches the things us: crossings and overlaps, and arrow length."""
        mine = sorted({n for u in us for n in of.get(u, ())})
        ls = {n: line(n) for n in range(len(segs))}
        bad, ln = 0, 0.0
        for n in mine:
            l1 = ls[n]
            if l1 is None:
                continue
            a, b, s = segs[n]
            dx, dy = abs(l1[1][0] - l1[0][0]), abs(l1[1][1] - l1[0][1])
            ln += (math.hypot(dx, dy) + .6 * min(dx, dy)) if s is None else .3 * (dx + dy)
            for m, l2 in ls.items():
                if l2 is None or m == n or (m in mine and m < n):
                    continue
                if not {a, b} & {segs[m][0], segs[m][1]} - {None} and crosses(l1, l2):
                    bad += 1
            bad += sum(1 for w in pos if w != a and w != b and seg_rect(l1[0], l1[1], rect(w)))
            if isinstance(b, tuple):
                ln += math.hypot(dx, dy)         # (and it is short: it stands next to the step, not on it)
                bad += 2 * (math.hypot(dx, dy) < min(cw, ch) * .6)
        for m, l2 in ls.items():
            if l2 is not None and m not in mine:
                bad += sum(1 for u in us if u in pos and seg_rect(l2[0], l2[1], rect(u)))
        for a, b, wgt in pairs:
            if (a in us or b in us) and a in pos and b in pos:
                (xa, ya), (xb, yb) = centre(a), centre(b)
                ln += wgt * (abs(xa - xb) + abs(ya - yb)) + (X if wgt > 1 and xa != xb and ya != yb else 0)
        return bad, ln

    def free(u, c, r, but=()):
        bw, bh = cells[u]
        return c >= 0 and r >= 0 and c + bw <= C and r + bh <= R and all(
            occ.get((c + i, r + j)) in (None, u) + tuple(but) for i in range(bw) for j in range(bh))

    def put(u, c, r):
        for cell in [q for q, w in occ.items() if w == u]:
            del occ[cell]
        pos[u] = (c, r)
        touch(u)
        for i in range(cells[u][0]):
            for j in range(cells[u][1]):
                occ[(c + i, r + j)] = u

    fixed = set()
    rows_ = max(1, R - 2, len({round(float(v[1]), 2) for v in (pins or {}).values()}))
    if pins and rows_ + 1 > R:
        R = rows_ + 1
    for u in order:       # what the author placed: the grid cell there (the nearest free one), and it stays
        if pins and u in pins and u in cells:
            bw, bh = cells[u]
            fx, fy = (max(0.0, min(1.0, float(v))) for v in pins[u])
            want = (fx * (C - bw), fy * max(rows_ - bh, 0))
            spots = sorted(((c, r) for r in range(R) for c in range(C) if free(u, c, r)),
                           key=lambda q: (q[0] - want[0]) ** 2 + (q[1] - want[1]) ** 2)
            if spots:
                put(u, *spots[0])
                fixed.add(u)
    at = 0
    for u in chain:
        if at + cells[u][0] > C:
            break
        if not free(u, C - at - cells[u][0] if chain_side == "right" else at, 0):
            break
        put(u, C - at - cells[u][0] if chain_side == "right" else at, 0)
        at += cells[u][0]
        fixed.add(u)
    todo = [u for u in order if u in linked and u not in pos]
    nbr = {}
    for a, b in edges:
        for v in (b if isinstance(b, tuple) else (b,)):
            nbr.setdefault(a, []).append(v)
            nbr.setdefault(v, []).append(a)
    if start == 1:        # a second try: the most tied things first
        todo.sort(key=lambda u: -len(nbr.get(u, ())))
    while todo:           # next: what is linked to something already placed (a ring before single things)
        u = next((u for u in todo if cells[u] != (1, 1) and (not pos or any(v in pos for v in nbr.get(u, ())))),
                 None) or next((u for u in todo if any(v in pos for v in nbr.get(u, ()))), todo[0])
        if start == 2:    # a third: as declared
            u = todo[0]
        todo.remove(u)
        best = None
        for r in range(R):
            for c in range(C):
                if free(u, c, r):
                    put(u, c, r)
                    bad, ln = local([u])
                    sc = (bad * X + ln, r, c)
                    if best is None or sc < best:
                        best = sc
        if best is None:
            R += cells[u][1]
            lcache.clear()
            best = (0, R - cells[u][1], 0)
        put(u, best[2], best[1])
    movable = [u for u in order if u in pos and u not in fixed]
    for _ in range(4):
        moved = False
        for u in movable:
            c0, r0 = pos[u]
            b0, l0 = local([u])
            best = (b0 * X + l0 - 1e-6, None)
            for r in range(R):
                for c in range(C):
                    if (c, r) == (c0, r0):
                        continue
                    if free(u, c, r):
                        put(u, c, r)
                        bad, ln = local([u])
                        if bad * X + ln < best[0]:
                            best = (bad * X + ln, (c, r, None))
                        put(u, c0, r0)
                    elif cells[u] == (1, 1):
                        v = occ.get((c, r))
                        if v is None or v in fixed or cells[v] != (1, 1):
                            continue
                        bb, lb = local([u, v])
                        pos[u], pos[v] = (c, r), (c0, r0)
                        touch(u, v)
                        bad, ln = local([u, v])
                        pos[u], pos[v] = (c0, r0), (c, r)
                        touch(u, v)
                        if bad * X + ln - (bb * X + lb) + b0 * X + l0 < best[0]:
                            best = (bad * X + ln - (bb * X + lb) + b0 * X + l0, (c, r, v))
            if best[1]:
                c, r, v = best[1]
                if v is not None:
                    put(v, c0, r0)
                    pos[u] = (c, r)
                    touch(u)
                    occ[(c, r)] = u
                else:
                    put(u, c, r)
                moved = True
        if not moved:
            break
    for u in [u for u in loose if u not in pos]:      # related to nothing: a free cell no arrow runs over, low
        ls = [l_ for l_ in (line(n) for n in range(len(segs))) if l_]
        used_r = max([r + cells[w][1] for w, (_c, r) in pos.items()] + [1])
        if used_r + 1 > R:
            lcache.clear()
        R = max(R, used_r + 1)
        best = None
        used_c = {c + i for w, (c, _r) in pos.items() for i in range(cells[w][0])}
        for r in range(used_r + 1):
            for c in range(C):
                if free(u, c, r):
                    q = (c * cw + cw * .12, r * ch + ch * .15, (c + 1) * cw - cw * .12, (r + 1) * ch - ch * .15)
                    sc = (sum(1 for l_ in ls if seg_rect(l_[0], l_[1], q)), bool(used_c) and c not in used_c,
                          r == used_r, -r, c)
                    if best is None or sc < best[0]:
                        best = (sc, c, r)
        if best is None:      # (wider than the grid: a row of its own under the rest)
            best = (None, 0, used_r)
        R = max(R, best[2] + 1)
        put(u, best[1], best[2])
    total = sum(local([u])[0] for u in pos) / 2
    cols = sorted({c + i for u, (c, _r) in pos.items() for i in range(cells[u][0])})
    rows = sorted({r + j for u, (_c, r) in pos.items() for j in range(cells[u][1])})
    out = {u: (cols.index(c), rows.index(r)) for u, (c, r) in pos.items()}
    return total, out, len(cols), len(rows)


def _draw_wall_entity(ctx, e, n, side, edge):
    """A membrane entity on the outline of a closed cell. In the plain manner (and for a box) a white shape with
    the wall's own thin line and its name inside; given a colour, or in a style that draws cards, its glyph turned
    to face out of the cell, the name outside the wall."""
    doc, st = ctx.doc, ctx.st
    eid = e["id"]
    x, y, w, h = n["x"], n["y"], n["w"], n["h"]
    lbl = ctx.label(eid, e["label"])
    lab_col = S.resolve_color(e["label_color"], st, "neutral") if e.get("label_color") else None
    parts, lab = [], ""
    if n.get("pill"):
        rx = min(w, h) / 2 if (_m7_shape(e) or ("lozenge" if e["glyph"] in _STADIUM else "box")) != "box" \
            else min(st.radius + 1.5, h / 2)
        dash = f' stroke-dasharray="{st.dash}"' if e.get("hypothesis") else ""
        parts.append(f'<rect x="{f(x - w / 2)}" y="{f(y - h / 2)}" width="{f(w)}" height="{f(h)}" rx="{f(rx)}" '
                     f'fill="{st.bg}" stroke="{edge}" stroke-width="{f(max(st.stroke, .5))}"{dash}/>')
        if lbl:
            parts.append(doc.text(x, y, lbl, max_w=w - 6, eid=f"lbl-{eid}", weight=st.label_weight, color=lab_col))
    else:
        g = G.GLYPHS.get(e["glyph"]) or G.GLYPHS["protein"]
        color = ctx.color(eid, e.get("color"), g.role)
        gw, gh = glyph_size(e["glyph"], n["k"])
        turn = _TURN[side]
        gx, gy = x, y
        crn = n.get("corner") if n.get("reach") and side in ("top", "bottom") else None
        if n.get("reach"):                # its foot on the wall, the rest out of the cell
            if st.card == "plain" and not e.get("color") and not ctx.o(eid).get("color"):
                color = S.mix(st.ink, st.bg, .45)
            out = gh / 2 - gw * .2
            gx, gy = {"left": (x - out, y), "right": (x + out, y), "top": (x, y - out), "bottom": (x, y + out)}[side]
        if crn:                           # out of the bend of the wall, at 45 degrees
            sg, vs = (1 if crn == "right" else -1), (1 if side == "bottom" else -1)
            turn = {(1, 1): 135, (-1, 1): 225, (1, -1): 45, (-1, -1): 315}[(sg, vs)]
            gx, gy = x + sg * out * .7071, y + vs * out * .7071
        parts.append(G.draw(doc, e["glyph"], gx, gy, gw, gh, proposed=bool(e.get("hypothesis")), color=color,
                            params=dict(e.get("pose") or {}, **({"rotate": turn} if turn else {})) or None))
        fs_ = st.font_size
        if lbl and crn:                   # its name under the wall, beside its foot: clear of the wall's line and
            a_ = "end" if sg > 0 else "start"                  # of what stands next to it on the wall
            ly = y + vs * fs_ * 1.5
            if n.get("walls"):
                ly = max(ly, n["walls"][0][3] + fs_ * .75 + 1) if vs > 0 else min(ly, n["walls"][0][1] - fs_ * .75 - 1)
            near, far = x - sg * (gw * .8 + 5), x - sg * (gw * .42 + 2)
            cands = [(near, ly, a_), (far, ly + vs * fs_ * .35, a_), (far, ly + vs * fs_ * 1.3, a_),
                     (near, ly + vs * fs_ * 1.3, a_), (far, ly + vs * fs_ * 2.4, a_),
                     (gx + sg * (gw * .55 + 4), gy + vs * gh * .12, "start" if sg > 0 else "end"),
                     (gx, gy + vs * (gh * .5 + fs_), "middle")]
            lx, ly, a_ = _m7_name_at(ctx, n, lbl, cands)
            lx, ly = ctx.at(f"lbl-{eid}", lx, ly)
            lab = doc.text(lx, ly, lbl, anchor=a_, eid=f"lbl-{eid}",
                           weight=st.label_weight, color=lab_col, cls="sc-label sc-movable")
        elif lbl and n.get("reach"):      # its name beside its far end
            far = gh * .8
            up_, dn_ = y - gw / 2 - fs_ * .7, y + gw / 2 + fs_ * .7
            cands = {"left": [(x - far, up_, "middle"), (x - far, dn_, "middle"), (x - gh - 2, y, "end")],
                     "right": [(x + far, up_, "middle"), (x + far, dn_, "middle"), (x + gh + 2, y, "start")],
                     "top": [(x + gw / 2 + 3, y - far, "start"), (x - gw / 2 - 3, y - far, "end"),
                             (x, y - gh - fs_ * .7, "middle")],
                     "bottom": [(x - gw / 2 - 3, y + far, "end"), (x + gw / 2 + 3, y + far, "start"),
                                (x, y + gh + fs_ * .7, "middle")]}[side]
            lx, ly, anc = _m7_name_at(ctx, n, lbl, cands)
            lx, ly = ctx.at(f"lbl-{eid}", lx, ly)
            lab = doc.text(lx, ly, lbl, anchor=anc, eid=f"lbl-{eid}", weight=st.label_weight, color=lab_col,
                           cls="sc-label sc-movable")
        elif lbl:
            up = y - h / 2 - fs_ * .75                   # over the glyph, outside the wall: clear of its arrows
            dn = y + h / 2 + fs_ * .75
            cands = {"left": [(x - 1, up, "end"), (x - 1, dn, "end"), (x - w / 2 - 3, y, "end")],
                     "right": [(x + 1, up, "start"), (x + 1, dn, "start"), (x + w / 2 + 3, y, "start")],
                     "top": [(x, y - h / 2 - fs_ * .7, "middle"), (x - w / 2 - 3, y - h / 2 - fs_ * .7, "end"),
                             (x + w / 2 + 3, y - h / 2 - fs_ * .7, "start"), (x, y - h / 2 - fs_ * 1.9, "middle")],
                     "bottom": [(x, y + h / 2 + fs_ * .8, "middle"), (x - w / 2 - 3, y + h / 2 + fs_ * .8, "end"),
                                (x + w / 2 + 3, y + h / 2 + fs_ * .8, "start"),
                                (x, y + h / 2 + fs_ * 2.0, "middle")]}[side]
            lx, ly, anc = _m7_name_at(ctx, n, lbl, cands, lines_too=False)
            lx, ly = ctx.at(f"lbl-{eid}", lx, ly)
            lab = doc.text(lx, ly, lbl, anchor=anc, eid=f"lbl-{eid}", weight=st.label_weight, color=lab_col,
                           max_w=60 if anc != "middle" else None, cls="sc-label sc-movable")
    if e.get("highlight"):
        parts.append(f'<rect x="{f(x - w / 2 - 3)}" y="{f(y - h / 2 - 3)}" width="{f(w + 6)}" height="{f(h + 6)}" '
                     f'rx="{f(min(h / 2 + 3, 8))}" fill="none" stroke="{st.color("highlight")}" '
                     f'stroke-width="{f(st.line * 1.6)}"/>')
    if e.get("state"):
        parts.append(badge_row(doc, e["state"], x + w * .36, y - h * .36, size=max(6.5, st.font_size * .95)))
    if e.get("knockout"):
        parts.append(G.draw(doc, "knockout", x, y, min(w, h) * .8, min(w, h) * .8))
    return (f'<g id="{esc(eid)}" class="sc-el sc-entity sc-on-wall" data-kind="entity" data-glyph="{e["glyph"]}" '
            f'data-side="{side}" data-label="{esc(lbl)}">{"".join(parts)}</g>{lab}')


# ------------------------------------------------------------------ cartoon: drawn groups inside one cell
_DOCK = (-50, -132, 12, 168, 90, -90)      # where the second, third ... part of a group sits round the first, degrees
_STRANDS = {"rna", "mrna", "dna", "peptide", "fibril"}


# a genomic locus: the points a closed loop of DNA runs through, as parts of its box; the gene's box lies on the
# first stretch. What stands "with" the locus sits at _LOCUS_DOCK (on the DNA twice, then loose inside the loop).
_LOCUS = ((.10, .16), (.36, .16), (.64, .10), (.90, .22), (.96, .56), (.80, .90), (.56, .93), (.43, .72), (.30, .52),
          (.15, .64), (.04, .48), (.03, .28))
_LOCUS_DOCK = ((.30, .52), (.06, .12), (.66, .50), (.80, .90))
# a long locus (a plasmid, a chromosome): a wide meander; the gene's box lies on its top stretch (from the second
# point), the array's box on the stretch that runs down its middle. Its upper right corner is left open (right of
# _M8_LOCUS_OPEN of its width, over half its height): what the locus leads to is written there.
_M8_LOCUS = ((.05, .38), (.18, .13), (.44, .08), (.60, .17), (.67, .42), (.82, .56), (.96, .70), (.94, .90),
             (.79, .95), (.64, .80), (.53, .58), (.39, .52), (.31, .72), (.16, .88), (.04, .66))
_M8_LOCUS_DOCK = ((.05, .38), (.53, .58), (.80, .74), (.20, .62))
_M8_LOCUS_OPEN = .70
_M8_SCATTER = (150, 28, 330, 212, 268, 185, 5, 90)       # where loose scraps lie round their group, degrees


def _glow(doc, x, y, r, color):
    """A soft halo behind something (activation): a disc that fades out to nothing."""
    key = f"g-glow-{color.lstrip('#')}"
    if key not in doc.defs:
        doc.defs[key] = (f'<radialGradient id="{key}" cx="0.5" cy="0.5" r="0.5"><stop offset="0" stop-color="{color}" '
                         f'stop-opacity="0.85"/><stop offset="0.5" stop-color="{color}" stop-opacity="0.45"/>'
                         f'<stop offset="1" stop-color="{color}" stop-opacity="0"/></radialGradient>')
    return f'<circle class="sc-glow" cx="{f(x)}" cy="{f(y)}" r="{f(r)}" fill="url(#{key})"/>'


def _glow_color(ctx, v):
    """The colour of an entity's glow: its own ("glow": "#9CC9E3" or a palette role) or a soft sky blue."""
    return S.resolve_color(v, ctx.st, "accent") if isinstance(v, str) and v.lower() not in ("true", "yes") \
        else S.mix("#6FB1DC", ctx.st.bg, .25)


def _locus_art(ctx, e, x, y, w, h, color, long=False):
    """A gene on its genomic locus: a long closed loop of DNA and on it the gene's box with its bent arrow, the
    gene's name inside the box in italics. long: the wide meander of a plasmid. The entity's "array" adds a
    second, plain box lying along the DNA further on (a repeat array), its name beside it. Returns svg."""
    doc, st = ctx.doc, ctx.st
    pts = [(x - w / 2 + u * w, y - h / 2 + v * h) for u, v in (_M8_LOCUS if long else _LOCUS)]
    n = len(pts)
    d = f"M{f(pts[0][0])},{f(pts[0][1])}"
    for i in range(n):                 # a smooth closed curve through the points
        p0, p1, p2, p3 = pts[i - 1], pts[i], pts[(i + 1) % n], pts[(i + 2) % n]
        d += (f" C{f(p1[0] + (p2[0] - p0[0]) / 6)},{f(p1[1] + (p2[1] - p0[1]) / 6)} "
              f"{f(p2[0] - (p3[0] - p1[0]) / 6)},{f(p2[1] - (p3[1] - p1[1]) / 6)} {f(p2[0])},{f(p2[1])}")
    lw = max(.8, st.line * 1.5)
    out = f'<path class="sc-locus-dna" d="{d} Z" {doc.line_paint(color, lw)}/>'
    name = ctx.label(e["id"], e["label"])
    fs = st.font_size * .92
    bw, bh = max(measure(name, fs) + 6, w * (.14 if long else .2)), fs * 1.45
    bx, by = pts[0][0] + w * .05, pts[0][1] - bh / 2
    if long:
        (ax_, ay_), (cx_, cy_) = pts[1], pts[2]
        bx = ax_ + w * .05
        by = ay_ + (cy_ - ay_) * min(1.0, (bx + bw / 2 - ax_) / max(cx_ - ax_, 1)) - bh / 2 - h * .012
    ink = st.ink
    out += (f'<rect class="sc-locus-gene" x="{f(bx)}" y="{f(by)}" width="{f(bw)}" height="{f(bh)}" '
            f'fill="{S.mix(color, st.bg, .86)}" stroke="{ink}" stroke-width="{f(max(.5, st.line * .8))}"/>')
    ay = by - bh * .42
    out += (f'<path d="M{f(bx - 1.5)},{f(by + bh * .2)} L{f(bx - 1.5)},{f(ay)} L{f(bx + 5)},{f(ay)}" '
            f'{doc.line_paint(ink, max(.5, st.line * .8))} marker-end="{doc.marker("arrow", ink)}"/>')
    if name and not ctx.hidden(f"lbl-{e['id']}"):
        out += doc.text(bx + bw / 2, by + bh / 2, name, size=fs, italic=True, eid=f"lbl-{e['id']}")
    if e.get("array") and not ctx.hidden(f"{e['id']}-array"):
        (ax_, ay_), (cx_, cy_) = (pts[12], pts[11]) if long else (pts[8], pts[7])
        mx, my = ctx.at(f"{e['id']}-array", (ax_ + cx_) / 2, (ay_ + cy_) / 2)
        deg = math.degrees(math.atan2(cy_ - ay_, cx_ - ax_))
        aw, ah = max(fs * 2.3, math.dist((ax_, ay_), (cx_, cy_)) * .62), fs * 1.05
        lw_ = max(.5, st.line * .8)
        out += (f'<g class="sc-locus-array" transform="rotate({f(deg)} {f(mx)} {f(my)})">'
                f'<rect x="{f(mx - aw / 2)}" y="{f(my - ah / 2)}" width="{f(aw)}" height="{f(ah)}" fill="{st.bg}" '
                f'stroke="{ink}" stroke-width="{f(lw_)}"/>'
                f'<path d="M{f(mx - aw / 2 - 1.5)},{f(my - ah * .1)} L{f(mx - aw / 2 - 1.5)},{f(my - ah * .92)} '
                f'L{f(mx - aw / 2 + 4)},{f(my - ah * .92)}" {doc.line_paint(ink, lw_)} '
                f'marker-end="{doc.marker("arrow", ink)}"/></g>')
        an = ctx.label(f"{e['id']}-array", e["array"]) if isinstance(e["array"], str) else ""
        if an:
            tx, ty = ctx.at(f"lbl-{e['id']}-array", mx + aw * .5 + 2, my + ah * .9)
            out += doc.text(tx, ty, an, size=st.small_size, anchor="start", italic=True, eid=f"lbl-{e['id']}-array")
        doc.box(f"{e['id']}-array", mx - aw / 2, my - aw / 2, aw, aw, kind="part", label=an or "array")
    return out


def _cartoon_parts(ctx, e, k, loop=1.0):
    """The drawn parts of one entity: its "complex" (each {glyph, color?, label?, size?}), or itself.
    loop: how much of its full size a long locus loop keeps (it gives way before the row's arrows do)."""
    out = []
    if e.get("locus"):
        long = e["locus"] == "long"
        s_ = ctx.scale(e["id"]) * (loop if long else 1.0)
        return [{"id": e["id"], "glyph": "_locus", "color": e.get("color"), "label": e["label"],
                 "w": (124 if long else 64) * k * s_, "h": (92 if long else 46) * k * s_, "e": e, "pose": None,
                 "own": True, "locus": True, "long": long}]
    sh = ctx.spec.get("shaded")

    def posed(pose):                  # (the figure's "shaded" reaches every part that does not say itself)
        return dict(pose or {}, shaded=sh) if sh is not None and "shaded" not in (pose or {}) else pose
    for n_, p_ in enumerate(e.get("complex") or []):
        pid = f"{e['id']}-p{n_ + 1}"
        w, h = glyph_size(p_["glyph"], k * ctx.scale(e["id"]) * float(p_.get("size") or 1) * ctx.scale(pid))
        h *= float(p_.get("stretch") or 1)
        pose = dict(p_.get("pose") or {}, rotate=p_["angle"]) if p_.get("angle") else p_.get("pose")
        out.append({"id": pid, "glyph": p_["glyph"], "color": p_.get("color"), "label": p_.get("label") or "",
                    "w": w, "h": h, "e": e, "pose": posed(pose), "at": p_.get("at"),
                    "behind": bool(p_.get("behind")), "scatter": p_.get("scatter")})
    if out and all(p_["scatter"] for p_ in out):
        out[0]["scatter"] = None      # (something must stand for the scraps to lie round)
    if not out:
        w, h = glyph_size(e["glyph"], k * ctx.scale(e["id"]))
        cnt = e.get("count", 1)
        far = 1.3 if e.get("released") else 1.0          # (several copies let go lie further apart)
        out.append({"id": e["id"], "glyph": e["glyph"], "color": e.get("color"), "label": e["label"],
                    "w": w * (1 + (cnt - 1) * .55 * far), "h": h * (1 if cnt < 2 else 2.4 * far), "e": e,
                    "pose": posed(e.get("pose")), "own": True, "count": cnt, "gw": w, "gh": h, "far": far})
    return out


def _cartoon_dock(parts, apart=False):
    """Places for the parts of a group round the first one, each touching its neighbour (apart: released, a
    little way off). Sets x, y (from the first part's centre) and the side its name goes to."""
    def reach(p_, ux, uy):          # how far an oval the size of the part reaches from its centre that way
        return 1 / math.sqrt((ux / (p_["w"] / 2)) ** 2 + (uy / (p_["h"] / 2)) ** 2)
    loose = [p_ for p_ in parts if p_.get("scatter")]
    for p_ in loose:                   # (scraps are set round the finished group when it is drawn)
        p_.update(x=0.0, y=0.0, side="below")
    parts = [p_ for p_ in parts if not p_.get("scatter")]
    base = parts[0]
    base.update(x=0.0, y=0.0, side="right" if len(parts) > 1 else "below", dy=base["h"] * .22)
    n_ = 0
    if base.get("locus"):              # what stands with a locus is bound on its DNA
        dock = _M8_LOCUS_DOCK if base.get("long") else _LOCUS_DOCK
        for j, p_ in enumerate(parts[1:]):
            u, v = dock[j % len(dock)]
            p_.update(x=(u - .5) * base["w"], y=(v - .5) * base["h"], side="right" if u > .5 else "left")
        return parts + loose
    for p_ in parts[1:]:
        if p_.get("at"):                   # docked where the spec says, in widths and heights of the first part
            fx, fy = p_["at"]
            p_.update(x=fx * base["w"], y=fy * base["h"],
                      side="right" if fx > .12 else ("left" if fx < -.12 else ("above" if fy < 0 else "below")))
            continue
        if p_["glyph"] in _STRANDS and not apart:      # a strand lies across the first part, held by it
            p_.update(x=base["w"] * .22, y=base["h"] * .12, side="right")
            continue
        a = math.radians(_DOCK[n_ % len(_DOCK)])
        n_ += 1
        ux, uy = math.cos(a), math.sin(a)
        d = (reach(base, ux, uy) + reach(p_, ux, uy)) * (1.45 if apart else .8)
        p_.update(x=ux * d, y=uy * d, side="right" if ux > .3 else ("left" if ux < -.3 else "above"))
    return parts + loose


def _cartoon_names(parts, fs):
    """Where the name of each part of a group goes, from the group's origin (nx, ny): beside its part, past any
    other part in the way at that height, the names of one side a line apart."""
    for side, sg in (("right", 1), ("left", -1)):
        last = None
        for p_ in sorted((p_ for p_ in parts if p_["name"] and p_["side"] == side),
                         key=lambda p_: p_["y"] + p_.get("dy", 0)):
            y = p_["y"] + p_.get("dy", 0)
            if last is not None and y < last + fs * 1.15:
                y = last + fs * 1.15
            last = y
            edge = [sg * (q_["x"] + sg * q_["w"] / 2) for q_ in parts
                    if q_ is p_ or abs(q_["y"] - y) < q_["h"] / 2 + fs * .4]
            p_.update(nx=sg * (max(edge) + 2), ny=y)
    for p_ in parts:
        if p_["name"] and p_["side"] in ("above", "below"):
            sg = -1 if p_["side"] == "above" else 1
            p_.update(nx=p_["x"], ny=p_["y"] + sg * (p_["h"] / 2 + fs * .7))


def _m9_arrow_min(ctx):
    """The shortest arrow a cartoon draws between two groups (pt): under it only the head is left."""
    return max(9.0, ctx.st.font_size * 1.5)


def _m9_between(ra, rb):
    """The way from one drawn rect (x0, y0, x1, y1) to another, centre to centre, kept clear of both."""
    ca, cb = ((ra[0] + ra[2]) / 2, (ra[1] + ra[3]) / 2), ((rb[0] + rb[2]) / 2, (rb[1] + rb[3]) / 2)
    p0 = clip_to_box(ca[0], ca[1], ra[2] - ra[0], ra[3] - ra[1], cb[0], cb[1], pad=3)
    p1 = clip_to_box(cb[0], cb[1], rb[2] - rb[0], rb[3] - rb[1], ca[0], ca[1], pad=4)
    inside = ra[0] - 3 < p1[0] < ra[2] + 3 and ra[1] - 3 < p1[1] < ra[3] + 3
    ahead = (p1[0] - p0[0]) * (cb[0] - ca[0]) + (p1[1] - p0[1]) * (cb[1] - ca[1]) > 0
    return p0, p1, (math.dist(p0, p1) if ahead and not inside else 0.0)


def _cartoon(ctx, W):
    """An in-cell cartoon: one large rounded cell outline that fills the page, and inside it free-standing groups
    of drawn elements that touch each other (an entity's "complex" parts, or entities joined by "with"), each with
    its caption under it. Plain short arrows run between the groups, left to right along the relations, with the
    step number at the start of an arrow and its word beside it. An entity "at": "wall" stands on the outline
    (a phage) and what it sends in hangs inside as a thread; "released": true draws a group's parts apart."""
    doc, st, spec = ctx.doc, ctx.st, ctx.spec
    fs = st.font_size
    ctx.lab_plain = True              # the word beside an arrow is set as the names are
    ctx.step_k = 1.25                 # and the ringed step numbers a little larger than them
    ents = [e for e in spec["entities"] if not ctx.hidden(e["id"])]
    rels = [r for r in spec["relations"] if not ctx.hidden(r["id"])]
    by = {e["id"]: e for e in ents}
    order = [e["id"] for e in ents]
    lead = {i: i for i in order}

    def find(i):
        while lead[i] != i:
            i = lead[i]
        return i
    for e in ents:                    # entities joined by "with" stand as one group, led by the first declared
        for j in e.get("with") or []:
            if j in by:
                a, b = sorted((find(e["id"]), find(j)), key=order.index)
                lead[b] = a
    on_wall = [e["id"] for e in ents if e.get("wall")]
    gids = [i for i in order if find(i) == i and i not in on_wall]
    grels = [dict(r, **{"from": find(r["from"]), "to": find(r["to"])}) for r in _lay_rels(rels)
             if r["from"] in by and r["to"] in by]
    inner = [r for r in grels if r["from"] != r["to"] and r["from"] in gids and r["to"] in gids]
    rank, back = _ranks([by[i] for i in gids], inner)
    R = max(rank.values(), default=0) + 1
    cols = [[i for i in gids if rank[i] == c] for c in range(R)]
    cont = spec.get("container") or {"id": "container", "label": "", "envelope": "single"}
    k = _kk(ctx, W) * 1.25            # (few things, drawn large)
    top = MARGIN + (st.title_size * 2 if spec.get("show_title") and spec.get("title") else 0)
    outdeg = {g: sum(1 for r in inner if r["from"] == g) for g in gids}

    def tall(g):
        return groups[g]["y1"] - groups[g]["y0"] + groups[g]["cap_h"]

    def lift(g):                      # (a name set over its drawing: the drawing starts that much lower)
        return groups[g]["cap_h"] if groups[g].get("cap_up") else 0

    def stack(vgap):                  # each group's top, from the line of its row
        offs = {}
        for col in cols:
            ups = [g for g in col if by[g].get("branch") == "up"]
            downs = [g for g in col if by[g].get("branch") == "down"]
            rest = [g for g in col if g not in ups and g not in downs]
            col[:] = ups + rest + downs   # ("branch": above or below the row's line, whatever goes on from it)
            main = next((g for g in rest if outdeg[g]), None) if len(col) > 1 else (col[0] if col else None)
            if main is None and rest and (ups or downs):
                main = rest[0]
            if len(col) == 1 and not rest:             # one branch alone: off the line, its own way
                offs[col[0]] = -tall(col[0]) - vgap / 2 if ups else vgap / 2
                continue
            if main is None and not rest:         # branches only: those up over the row's line, those down under it
                y = -vgap / 2
                for g in reversed(ups):
                    y -= tall(g)
                    offs[g] = y
                    y -= vgap
                y = vgap / 2
                for g in downs:
                    offs[g] = y
                    y += tall(g) + vgap
                continue
            if main is None:              # a column of ends: stacked round the middle
                y = -(sum(tall(g) for g in col) + (len(col) - 1) * vgap) / 2
                for g in col:
                    offs[g] = y
                    y += tall(g) + vgap
                continue
            offs[main] = -tall(main) / 2
            up, down = -tall(main) / 2, tall(main) / 2
            for g in reversed(col[:col.index(main)]):      # declared before the one that goes on: above it
                up -= vgap + tall(g)
                offs[g] = up
            for g in col[col.index(main) + 1:]:
                offs[g] = down + vgap
                down += vgap + tall(g)
        return offs

    def drawn(g):                     # what a group draws, as rects from its column's middle and its row's line
        q = groups[g]
        dx, dy = -(q["ix0"] + q["ix1"]) / 2, offs[g] - q["y0"] + lift(g)
        out = [(q["ix0"] + dx, q["y0"] + dy - lift(g), q["ix1"] + dx, q["y1"] + q["cap_h"] + dy - lift(g))]
        return out + [(p_["nx0"] + dx, p_["ny"] - fs * .6 + dy, p_["nx1"] + dx, p_["ny"] + fs * .6 + dy)
                      for p_ in q["parts"] if p_.get("name")]
    badge = _m8_proposed_mark(ctx) == "badge"
    srad = max(4.0, fs * .62) * ctx.step_k        # a ringed step number's radius
    ag = 20.0
    amin = _m9_arrow_min(ctx)         # no arrow between two groups is shorter than this, whatever else gives way
    lk = 1.0                          # how much of its size a long locus loop keeps
    looped = any(e.get("locus") == "long" for e in ents)

    def rect(g, c):                   # a group's drawing (with a number set before it), from its column's start
        q = groups[g]
        ox = colw[c] / 2 - (q["ix0"] + q["ix1"]) / 2
        oy = offs[g] - q["y0"] + lift(g)
        sx = q["step_at"][0] - srad - 1 if q.get("step_at") and q["step_at"][0] < q["x0"] else q["x0"]
        return (ox + min(sx, q["x0"]), oy + q["y0"], ox + q["x1"], oy + q["y1"])
    for _ in range(34):               # shorter arrows, then smaller, until the columns and the arrows fit the cell
        pad, agap = 12 * k, max(ag * k, amin + 7)
        groups = {}
        for g in gids:
            parts = [p_ for e in ents if find(e["id"]) == g for p_ in _cartoon_parts(ctx, e, k, lk)]
            text = len(parts) == 1 and parts[0]["glyph"] in TEXT_GLYPHS
            if text:
                # (words keep their measure when the drawings give way)
                w, h = _node_size(ctx, by[g], k, max(90 * k, fs * 10))
                sw_ = 2 * max(4.0, fs * .62) * ctx.step_k + 2 if by[g].get("step") else 0
                groups[g] = {"parts": [], "text": True, "x0": -w / 2, "x1": w / 2, "y0": -h / 2, "y1": h / 2,
                             "lx0": -w / 2 - sw_, "lx1": w / 2, "cap": "", "cap_h": 0,
                             "ix0": -w / 2 - sw_, "ix1": w / 2}
                continue
            _cartoon_dock(parts, apart=bool(by[g].get("released")))
            firm = [p_ for p_ in parts if not p_.get("scatter")]
            x0, x1 = min(p_["x"] - p_["w"] / 2 for p_ in firm), max(p_["x"] + p_["w"] / 2 for p_ in firm)
            y0, y1 = min(p_["y"] - p_["h"] / 2 for p_ in firm), max(p_["y"] + p_["h"] / 2 for p_ in firm)
            lx0, lx1 = x0, x1
            single = len(firm) == 1
            said = ctx.label(f"cap-{g}", str(by[g].get("caption") or ""))      # the line under the group
            cap = said or (ctx.label(g, by[g]["label"]) if (single or by[g].get("complex")) else "")
            if parts[0].get("locus") and not said:
                cap = ""              # (a locus carries its gene's name in the gene's box)
            for p_ in parts:          # the names of the parts, beside them
                p_["name"] = "" if (p_.get("own") and (single or p_["id"] == g) and cap == p_["label"]) \
                    else ctx.label(p_["id"] if not p_.get("own") else f"lbl-{p_['id']}", p_["label"])
                if single:            # (one thing with a caption of its own keeps its name, over it)
                    p_["name"] = ctx.label(g, p_["label"]) if said and said != p_["label"] else ""
                    p_["side"] = "above"
                if p_.get("locus") or p_.get("scatter"):
                    p_["name"] = ""
            _cartoon_names(parts, fs)
            for p_ in parts:
                if not p_["name"]:
                    continue
                tw = measure(p_["name"], fs)
                p_["nx0"], p_["nx1"] = {"right": (p_["nx"], p_["nx"] + tw), "left": (p_["nx"] - tw, p_["nx"])}.get(
                    p_["side"], (p_["nx"] - tw / 2, p_["nx"] + tw / 2))
                lx0, lx1 = min(lx0, p_["nx0"]), max(lx1, p_["nx1"])
                y0, y1 = min(y0, p_["ny"] - fs * .6), max(y1, p_["ny"] + fs * .6)
            ix0, ix1 = x0, x1         # what stands at the height of the row's arrows, and under it
            for r in rels:            # room beside the thread that comes in through the wall for its word
                if r["from"] in on_wall and find(r["to"]) == g and (r.get("label") or r.get("step")):
                    lx0 = ix0 = min(lx0, x0 - 6 * k - measure(ctx.label(r["id"], r.get("label") or ""),
                                                              _lab_size(ctx))
                                    - (max(8.0, fs * 1.55) + 3 if r.get("step") else 0))
            if not single and not by[g].get("complex") and parts[0]["label"] and not cap \
                    and not parts[0].get("locus"):
                cap = ctx.label(g, parts[0]["label"])         # (the first of a "with" group names it)
            step = bool(by[g].get("step")) and not ctx.hidden(f"step-{g}")
            beside = by[g].get("label_side") == "right" and bool(cap)
            # (a branch above the row has its name over it: the arrow from the row then meets the drawing)
            cap_up = not beside and bool(cap) and (by[g].get("label_side") == "above" or (
                by[g].get("branch") == "up" and by[g].get("label_side") != "below"))
            # (a branch off the row's line has room beside it: its name stays on one line longer)
            lines = wrap(cap, max(70 * k, x1 - x0 + 20 * k, fs * 10 if by[g].get("branch") else 0), fs) \
                if cap and not beside else []
            cw_ = max([measure(t_, fs) for t_ in lines] + [0])
            cap_h = len(lines) * fs * 1.2 + (4 if lines else 0)
            q = {"parts": parts, "x0": x0, "x1": x1, "cap": "\n".join(lines), "cap_h": cap_h, "cap_dx": 0.0,
                 "cap_up": cap_up}
            if beside:                # the drawing, its number, its name: one line
                q.update(cap=cap, side_cap=x1 + 4 + (2 * srad + 3 if step else 0))
                if step:
                    q["step_at"] = (x1 + 4 + srad, (y0 + y1) / 2)
                lx1 = ix1 = max(lx1, q["side_cap"] + measure(cap, fs))
            elif step and lines:      # the number stands before the name, on the name's line
                q["cap_dx"] = srad + 1.5
                q["step_at"] = ((x0 + x1) / 2 + q["cap_dx"] - measure(lines[0], fs) / 2 - srad - 3,
                                y0 - cap_h + 1 + fs * .6 if cap_up else y1 + 3 + fs * .6)
                cw_ += 2 * srad + 3
            elif step:                # nothing named: the number before the drawing
                q["step_at"] = (min(lx0, x0) - srad - 4, (y0 + y1) / 2)
                lx0 = ix0 = min(lx0, x0) - 2 * srad - 5
            ya = (y0 + y1 + (-cap_h if cap_up else cap_h)) / 2
            for p_ in parts:          # a name at the arrows' height is in their way; one above or below is not
                if p_["name"] and abs(p_["ny"] - ya) < fs * .6 + 4:
                    ix0, ix1 = min(ix0, p_["nx0"]), max(ix1, p_["nx1"])
            cc = (x0 + x1) / 2
            ix0, ix1 = min(ix0, cc - cw_ / 2), max(ix1, cc + cw_ / 2)
            q.update(y0=y0, y1=y1, lx0=min(lx0, ix0), lx1=max(lx1, ix1), ix0=ix0, ix1=ix1)
            groups[g] = q
        offs = stack(12 * k)
        srcs = {}
        for r in inner:               # (what an arrow off the row's line must reach)
            if rank[r["to"]] - rank[r["from"]] in (0, 1):
                srcs.setdefault(r["to"], []).append(r["from"])
        # a column is as wide as what stands on the row's line; a branch above or below it, and the names beside
        # the parts, may reach past the column into the room of the arrows, where nothing else is at that height
        colw = [max([groups[g]["ix1"] - groups[g]["ix0"] for g in col if not by[g].get("branch")]
                    or [groups[g]["ix1"] - groups[g]["ix0"] for g in col] or [0]) for col in cols]
        boxes = [[b_ for g in col for b_ in drawn(g)] for col in cols]
        colL = [max([-b_[0] - cw_c / 2 for b_ in bs] + [0]) for bs, cw_c in zip(boxes, colw)]
        colR = [max([b_[2] - cw_c / 2 for b_ in bs] + [0]) for bs, cw_c in zip(boxes, colw)]
        gaps_ = [max([agap + (max(8.0, fs * 1.55) if any(r.get("step") for r in inner if rank[r["from"]] == c
                                                          and rank[r["to"]] == c + 1) else 0)]
                     + [a_[2] - colw[c] / 2 - b_[0] - colw[c + 1] / 2 + 5 for a_ in boxes[c] for b_ in boxes[c + 1]
                        if a_[1] < b_[3] + 2 and b_[1] < a_[3] + 2]) for c in range(R - 1)]
        hard = [max([a_[2] - colw[c] / 2 - b_[0] - colw[c + 1] / 2 + 5 for a_ in boxes[c] for b_ in boxes[c + 1]
                     if a_[1] < b_[3] + 2 and b_[1] < a_[3] + 2] + [0]) for c in range(R - 1)]
        tuck = {}                     # what a long locus leads to stands in the open corner of its loop
        for c in range(R - 1):
            (ga_, gb_) = (cols[c][0], cols[c + 1][0]) if len(cols[c]) == len(cols[c + 1]) == 1 else (None, None)
            lp = groups[ga_]["parts"][0] if ga_ and groups[ga_]["parts"] else None
            if lp and lp.get("long") and groups[gb_].get("text") and not by[gb_].get("branch") \
                    and groups[gb_]["y1"] - groups[gb_]["y0"] <= lp["h"] * .8:
                tuck[c] = (ga_, gb_, lp)
                bare = 5 if by[gb_]["glyph"] == "text" else 0     # (plain words need no margin of their own)
                box_ = max(measure(ctx.label(ga_, by[ga_]["label"]), fs * .92) + 6, lp["w"] * .14) - lp["w"] * .27
                gaps_[c] = max(lp["w"] * (_M8_LOCUS_OPEN - .5) + 3 - bare, box_ + 3) - groups[ga_]["ix1"]
                if c == R - 2:
                    colR[-1] -= bare
        for _i in range(4):           # an arrow up or down to a branch has its length too: the branch moves off
            moved = False
            for g, froms in srcs.items():
                way = by[g].get("branch")
                if not way or g in [gb_ for _, gb_, _ in tuck.values()]:
                    continue
                c = rank[g]
                for a_ in froms:
                    ca = rank[a_]
                    if abs(offs[a_] + tall(a_) / 2 - offs[g] - tall(g) / 2) < 3:
                        continue
                    ra, rb = rect(a_, ca), rect(g, c)
                    if ca < c:
                        dx_ = colw[ca] + gaps_[ca]
                        rb = (rb[0] + dx_, rb[1], rb[2] + dx_, rb[3])
                    short = amin + 1 - _m9_between(ra, rb)[2]
                    if short > 0:
                        offs[g] += (-1 if way == "up" else 1) * min(short * 1.25 + 1, 30 * k)
                        moved = True
            if not moved:
                break
        need = sum(colw) + sum(gaps_) + (colL[0] + colR[-1] if R else 0)
        room = W - 2 * MARGIN - 2 * pad - 2
        if need <= room or k < .46:
            break
        if ag > 14:
            ag -= 2
        else:                         # the loop and the drawings give way; the arrows keep their length
            k, lk = k * .95, (max(.72, lk - .04) if looped else lk)
    if need > room and sum(colw) + sum(gaps_) * .5 <= room:       # a little too wide: the arrows give way
        held = sum(g_ for c, g_ in enumerate(gaps_) if c in tuck)
        fit = (room - sum(colw) - (colL[0] + colR[-1] if R else 0) - held) / max(sum(gaps_) - held, 1)
        gaps_ = [g_ if c in tuck else max(g_ * fit, hard[c], min(g_, amin + 3)) for c, g_ in enumerate(gaps_)]
    lines_, cur_, wsum = [], [], 0.0     # wider than the cell: the chain goes on in a second row (and enlarged
    for c in range(R):                   # type is stepped down first)
        wc = colw[c] + (gaps_[c - 1] if cur_ else colL[c])
        if cur_ and wsum + wc + colR[c] > room + .5:
            lines_.append(cur_)
            cur_, wsum, wc = [], 0.0, colw[c] + colL[c]
        cur_.append(c)
        wsum += wc
    lines_.append(cur_)
    if len(lines_) > 1 and getattr(doc, "scale", 1) > 1:
        doc.tight = "the cell"
    if len(lines_) > 1:
        doc.notes = list(getattr(doc, "notes", []) or []) + [
            f"cartoon: the groups do not fit one row on this page, drawn in {len(lines_)} rows (a wider size, "
            "shorter names or a smaller size.scale keeps one row)"]
    wall_h = max([glyph_size(by[i]["glyph"], k * ctx.scale(i))[1] for i in on_wall] + [0])
    cy0 = top + wall_h * .78 + (2 if wall_h else 0)
    for ga_, gb_, lp in tuck.values():
        # (its last line stands clear over the loop's falling stretch; a deep text rises over the loop's top)
        offs[gb_] = offs[ga_] + lift(ga_) - lp["h"] / 2 - groups[ga_]["y0"] + min(
            lp["h"] * .25 - tall(gb_) / 2, lp["h"] * .42 - tall(gb_))
    tucked = {(ga_, gb_) for ga_, gb_, _ in tuck.values()}
    cl = ctx.label(cont["id"], cont.get("label") or "")
    head = st.small_size * 1.6 if cl else 0
    # (a row is as deep as what stands above its line and what stands below it: the line need not be its middle)
    rise = [max([-offs[g] for c in ln for g in cols[c]] + [0]) for ln in lines_]
    fall = [max([offs[g] + tall(g) for c in ln for g in cols[c]] + [0]) for ln in lines_]
    lineh = [max(a_ + b_, 50 * k if len(lines_) == 1 else 0) for a_, b_ in zip(rise, fall)]
    inner_h = sum(lineh) + (len(lines_) - 1) * 16 * k
    cy1 = cy0 + pad + head + inner_h + pad
    cx0, cx1 = MARGIN + 1, W - MARGIN - 1
    nodes = {}
    mids, starts, spares = {}, {}, {}
    y = cy0 + pad + head
    for ln, lh_, a_, b_ in zip(lines_, lineh, rise, fall):
        used = sum(colw[c] for c in ln) + sum(gaps_[c] for c in ln[:-1]) + colL[ln[0]] + colR[ln[-1]]
        for c in ln:
            mids[c], spares[c] = y + a_ + (lh_ - a_ - b_) / 2, max(0, room - used) / len(ln)
        starts[ln[0]] = True
        y += lh_ + 16 * k
    x = 0.0
    for c, col in enumerate(cols):
        midy, spare = mids[c], spares[c]
        if starts.get(c):
            x = cx0 + pad + spare / 2 + colL[c]
        for g in col:
            q = groups[g]
            gx = x + colw[c] / 2 - (q["ix0"] + q["ix1"]) / 2          # the group's own origin
            gy = midy + offs[g] - q["y0"] + lift(g)
            ox, oy = ctx.at(g, gx, gy)
            q.update(ox=ox, oy=oy)
            nodes[g] = {"x": ox + (q["x0"] + q["x1"]) / 2, "y": oy + (q["y0"] + q["y1"]) / 2, "w": q["x1"] - q["x0"],
                        "h": q["y1"] - q["y0"], "lw": q["lx1"] - q["lx0"], "lh": q["cap_h"], "e": by[g],
                        "k": k * ctx.scale(g), "bw": max(90 * k, fs * 10), "side": "below",
                        "bx": ox + (q["lx0"] + q["lx1"]) / 2,
                        "ix": ox + (q["ix0"] + q["ix1"]) / 2, "iw": q["ix1"] - q["ix0"],
                        "cy": oy + (q["y0"] + q["y1"]) / 2 + q["cap_h"] * (-.5 if q.get("cap_up") else .5),
                        "rect": (ox + (min(q["step_at"][0] - srad - 1, q["x0"]) if q.get("step_at") else q["x0"]),
                                 oy + q["y0"], ox + q["x1"], oy + q["y1"])}
        x += colw[c] + spare + (gaps_[c] if c < R - 1 else 0)
    # the cell
    rr = min((cy1 - cy0) / 2, 46 * k)
    colr = S.resolve_color(ctx.o(cont["id"]).get("color") or cont.get("color"), st, "cell")
    svg = _outline(ctx, cx0, cy0, cx1, cy1, cont.get("envelope"), colr, rr, 2.6 * k)
    if cl:
        svg += doc.text(cx0 + rr * .6, cy0 + 4 * k + st.small_size, cl, size=st.small_size, anchor="start",
                        color=st.muted, eid=f"lbl-{cont['id']}", cls="sc-label sc-comp-label")
    doc.add("compartments", f'<g id="{esc(cont["id"])}" class="sc-el sc-compartment sc-container sc-cartoon" '
                            f'data-kind="compartment" data-type="cell">{svg}</g>')
    doc.box(cont["id"], cx0, cy0, cx1 - cx0, cy1 - cy0, kind="compartment", label=cl)
    # what stands on the wall, and the thread it sends in
    geoms = {}
    for n_, i in enumerate(on_wall):
        e = by[i]
        gw, gh = glyph_size(e["glyph"], k * ctx.scale(i))
        to = [find(r["to"]) for r in rels if r["from"] == i and find(r["to"]) in nodes]
        if to:                        # over the near edge of the group it acts on
            tx = nodes[to[0]]["x"] - nodes[to[0]]["w"] / 2 - gw * .2
        else:
            tx = cx0 + (cx1 - cx0) * (n_ + 1) / (len(on_wall) + 1)
        tx = min(max(tx, cx0 + rr), cx1 - rr)
        wx, wy = ctx.at(i, tx, cy0 - gh / 2 + gh * .1)
        nodes[i] = {"x": wx, "y": wy, "w": gw, "h": gh, "lw": gw, "lh": 0, "e": e, "k": k * ctx.scale(i),
                    "side": "right", "wall": True}
        for r in rels:
            if r["from"] != i or find(r["to"]) not in nodes or ctx.hidden(r["id"]):
                continue
            b = nodes[find(r["to"])]
            y0_, y1_ = wy + gh / 2, min(b["y"] - b["h"] * .2, wy + gh / 2 + 30 * k)
            amp, n_w = 3.2 * k, 3
            pts = [(wx, y0_)]
            for j in range(1, n_w * 2 + 1):       # a loose thread hanging into the cell, toward what it meets
                t = j / (n_w * 2)
                pts.append((wx + (b["x"] - b["w"] * .3 - wx) * t * .5 + amp * (1 if j % 2 else -1) * (1 + t),
                            y0_ + (y1_ - y0_) * t))
            d = f"M{f(pts[0][0])},{f(pts[0][1])} " + " ".join(
                f"Q{f(p_[0])},{f((p_[1] + q_[1]) / 2 - (q_[1] - p_[1]) * .5)} {f((p_[0] + q_[0]) / 2)},"
                f"{f((p_[1] + q_[1]) / 2)}" for p_, q_ in zip(pts[1:], pts[2:] + [pts[-1]]))
            col = S.resolve_color(r["color"], st, "rna") if r.get("color") else S.mix(st.ink, st.bg, .45)
            lab = ctx.label(r["id"], r.get("label") or "")
            body = f'<path d="{d}" {doc.line_paint(col, max(.6, st.line * 1.1))}/>'
            ym, xl = y0_ + (y1_ - y0_) * .5, min(p_[0] for p_ in pts) - amp - 2
            if r.get("step"):
                _step(ctx, r, {"start": (xl, ym), "u0": (-1.0, 0.0)})
                xl -= 2 * max(4.0, fs * .62) * ctx.step_k + 3
            if lab:
                lx_, ly_ = ctx.at(f"lbl-{r['id']}", xl, ym)
                body += doc.text(lx_, ly_, lab, size=_lab_size(ctx), anchor="end",
                                 italic=_lab_kw(ctx).get("label_italic", True), eid=f"lbl-{r['id']}",
                                 color=_lab_kw(ctx).get("label_color", st.muted), cls="sc-rel-label")
            doc.add("relations", f'<g id="{esc(r["id"])}" class="sc-el sc-relation sc-thread" data-kind="relation" '
                                 f'data-type="{r["type"]}" data-from="{esc(r["from"])}" data-to="{esc(r["to"])}">'
                                 f'{body}</g>')
            doc.box(r["id"], min(p_[0] for p_ in pts) - amp, y0_, 2 * amp + abs(pts[-1][0] - pts[0][0]), y1_ - y0_,
                    kind="thread", label=lab)
    # plain short arrows between the groups
    for r in rels:
        if r["from"] not in by or r["to"] not in by or _special(r):
            continue
        ga, gb = find(r["from"]), find(r["to"])
        if ga == gb or ga not in nodes or gb not in nodes or nodes[ga].get("wall") or (ga, gb) in tucked:
            continue                  # (what stands inside the loop it comes from needs no arrow)
        a, b = nodes[ga], nodes[gb]
        r = _rel(ctx, r)
        ba = {"x": a.get("bx", a["x"]), "y": a["y"] + a["lh"] / 2, "w": max(a["lw"], a["w"]), "h": a["h"] + a["lh"]}
        bb = {"x": b.get("bx", b["x"]), "y": b["y"] + b["lh"] / 2, "w": max(b["lw"], b["w"]), "h": b["h"] + b["lh"]}
        along = "iw" in a and "iw" in b and abs(a.get("cy", ba["y"]) - b.get("cy", bb["y"])) < 3
        if along:
            # along the row: from what stands at the arrow's height (a name higher up may reach over the arrow)
            ba, bb = dict(ba, x=a["ix"], w=a["iw"], y=a["cy"]), dict(bb, x=b["ix"], w=b["iw"], y=b["cy"])
        p0 = clip_to_box(ba["x"], ba["y"], ba["w"], ba["h"], bb["x"], bb["y"], pad=3)
        p1 = clip_to_box(bb["x"], bb["y"], bb["w"], bb["h"], ba["x"], ba["y"], pad=4)
        L = math.dist(p0, p1)
        if not along and "rect" in a and "rect" in b:      # up or down to a branch: from drawing to drawing
            p0, p1, L = _m9_between(a["rect"], b["rect"])
        if L < amin - 6.5:            # (no room was to be had: said, never left out without a word)
            doc.notes = list(getattr(doc, "notes", []) or []) + [
                f"cartoon: no room for the arrow from {r['from']!r} to {r['to']!r}, it is not drawn (a wider "
                "size, smaller parts or a smaller size.scale makes room)"]
            continue
        hyp = bool(r.get("hypothesis")) and badge
        want = min(L, max(ag * k, amin, min(L * .6, 40 * k))
                   + (max(8.0, fs * 1.55) + 2 if r.get("step") else 0) + (12 if hyp else 0))
        want = max(want, min(amin, L + 6))        # (the clear ground at both ends is given up before the length)
        if abs(L - want) > .5:        # (a short arrow in the middle of the way, as such cartoons draw it)
            m_ = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
            ux, uy = (p1[0] - p0[0]) / L, (p1[1] - p0[1]) / L
            p0, p1 = (m_[0] - ux * want / 2, m_[1] - uy * want / 2), (m_[0] + ux * want / 2, m_[1] + uy * want / 2)
        ahead = 2 * max(4.0, fs * .62) * ctx.step_k + 2 if r.get("step") else 0
        if ahead and math.dist(p0, p1) - ahead >= (15 if hyp else 7):
            # the ringed number first, the arrow after it (so a "?" on the arrow is not under the number)
            ux, uy = (p1[0] - p0[0]) / math.dist(p0, p1), (p1[1] - p0[1]) / math.dist(p0, p1)
            _emit(ctx, r, a, b, geoms, route=("poly", [(p0[0] + ux * ahead, p0[1] + uy * ahead), p1]))
            if r["id"] in geoms:
                geoms[r["id"]]["start"] = p0
            continue
        _emit(ctx, r, a, b, geoms, route=("poly", [p0, p1]))
        if ahead and hyp and r["id"] in geoms:     # too short for both: the number beside the arrow
            L = math.dist(p0, p1)
            ux, uy = (p1[0] - p0[0]) / L, (p1[1] - p0[1]) / L
            rad = ahead / 2 - 1
            geoms[r["id"]]["start"] = (p0[0] + ux * (L / 2 - rad - 1) + uy * (rad + 4),
                                       p0[1] + uy * (L / 2 - rad - 1) - ux * (rad + 4))
    # the groups
    for g in gids:
        q, e = groups[g], by[g]
        n = nodes[g]
        if e.get("step") and not ctx.hidden(f"step-{g}"):     # the outcome's number: before its name, or it
            if q.get("step_at"):
                sx, sy = q["ox"] + q["step_at"][0] + srad + 1, q["oy"] + q["step_at"][1]
            else:
                sx, sy = n["x"] - n["w"] / 2 - 3 + (4 if q.get("text") and e["glyph"] == "text" else 0), n["y"]
            _step(ctx, {"id": g, "step": e["step"]}, {"start": (sx, sy), "u0": (-1.0, 0.0)})
        if q.get("text"):
            doc.add("entities", _draw_entity(ctx, e, dict(n, x=n["x"], y=n["y"]), None))
            doc.box(g, n["x"] - n["w"] / 2, n["y"] - n["h"] / 2, n["w"], n["h"], kind="entity", label=e["label"],
                    glyph=e["glyph"])
            continue
        body, later, nsc = [], [], 0
        for p_ in q["parts"]:          # a soft halo behind what is active
            if p_["e"].get("glow") and (p_["id"] == p_["e"]["id"] or p_ is q["parts"][0]) or (
                    (p_.get("pose") or {}).get("glow") and p_["glyph"] != "protein_lobed"):
                mine = [o_ for o_ in q["parts"] if o_["e"] is p_["e"]] if not (p_.get("pose") or {}).get("glow") \
                    else [p_]
                gx0, gx1 = min(o_["x"] - o_["w"] / 2 for o_ in mine), max(o_["x"] + o_["w"] / 2 for o_ in mine)
                gy0, gy1 = min(o_["y"] - o_["h"] / 2 for o_ in mine), max(o_["y"] + o_["h"] / 2 for o_ in mine)
                gv = (p_.get("pose") or {}).get("glow") or p_["e"].get("glow")
                body.append(_glow(doc, q["ox"] + (gx0 + gx1) / 2, q["oy"] + (gy0 + gy1) / 2,
                                  max(gx1 - gx0, gy1 - gy0) * 1.25 + 4, _glow_color(ctx, gv)))
        for p_ in sorted(q["parts"], key=lambda p_: (not p_.get("behind"), p_["glyph"] in _STRANDS)):
            px, py = q["ox"] + p_["x"], q["oy"] + p_["y"]
            if p_["id"] != g:
                px, py = ctx.at(p_["id"], px, py)
            g_ = G.GLYPHS.get(p_["glyph"]) or G.GLYPHS["protein"]
            colr = ctx.color(p_["id"], p_["color"], g_.role)
            if p_.get("locus"):
                colr = ctx.color(p_["id"], p_["color"], "neutral") if p_["color"] or ctx.o(p_["id"]).get("color") \
                    else S.mix(st.ink, st.bg, .55)
                body.append(_locus_art(ctx, p_["e"], px, py, p_["w"], p_["h"], colr, long=bool(p_.get("long"))))
                continue
            if p_.get("scatter"):              # loose scraps round the group, each turned its own way
                mx, my = q["ox"] + (q["x0"] + q["x1"]) / 2, q["oy"] + (n["h"] / 2 + q["y0"])
                rx, ry = (q["x1"] - q["x0"]) / 2 + p_["w"] * .62 + 1, n["h"] / 2 + p_["w"] * .3
                ox_, oy_ = px - (q["ox"] + p_["x"]), py - (q["oy"] + p_["y"])
                art = ""
                for j in range(p_["scatter"]):
                    a_ = math.radians(_M8_SCATTER[(j + 3 * nsc) % len(_M8_SCATTER)])
                    art += G.draw(doc, p_["glyph"], mx + ox_ + rx * math.cos(a_), my + oy_ + ry * math.sin(a_),
                                  p_["w"], p_["h"], color=colr,
                                  params=dict(p_.get("pose") or {}, rotate=(-28, 22, 64, -52, 12, 96, -14, 40)[j % 8]))
                nsc += 1
                later.append(f'<g id="{esc(p_["id"])}" class="sc-el sc-entity sc-part sc-scraps" data-kind="entity" '
                             f'data-glyph="{p_["glyph"]}" data-label="{esc(p_["label"])}">{art}</g>')
                doc.box(p_["id"], mx + ox_ - rx, my + oy_ - ry, 2 * rx, 2 * ry, kind="scraps", label=p_["label"],
                        glyph=p_["glyph"])
                continue
            if p_.get("count", 1) > 1:         # several of a thing: loose copies, each turned a little
                art = "".join(G.draw(
                    doc, p_["glyph"], px + (j - (p_["count"] - 1) / 2) * p_["gw"] * .55 * p_["far"],
                    py + ((j % 2) - .5) * p_["gh"] * 1.3 * p_["far"], p_["gw"], p_["gh"], color=colr,
                    params=dict(p_.get("pose") or {}, rotate=(-24, 18, -8, 30)[j % 4])) for j in range(p_["count"]))
            else:
                art = G.draw(doc, p_["glyph"], px, py, p_["w"], p_["h"], color=colr, params=p_.get("pose"),
                             proposed=bool(p_["e"].get("hypothesis")))
            name = ""
            if p_["name"]:
                anc = {"right": "start", "left": "end"}.get(p_["side"], "middle")
                nx, ny = ctx.at(f"lbl-{p_['id']}", px + p_["nx"] - p_["x"], py + p_["ny"] - p_["y"])
                name = doc.text(nx, ny, p_["name"], anchor=anc, eid=f"lbl-{p_['id']}", weight=st.label_weight,
                                italic=is_gene_label(p_["glyph"]), cls="sc-label sc-movable")
            if p_["id"] == g:
                body.append(art + name)
            else:
                later.append(f'<g id="{esc(p_["id"])}" class="sc-el sc-entity sc-part" data-kind="entity" '
                             f'data-glyph="{p_["glyph"]}" data-label="{esc(p_["label"])}">{art}{name}</g>')
                doc.box(p_["id"], px - p_["w"] / 2, py - p_["h"] / 2, p_["w"], p_["h"], kind="part",
                        label=p_["label"], glyph=p_["glyph"])
        if q["cap"] and q.get("side_cap") is not None:
            cx_, cy_ = ctx.at(f"cap-{g}", q["ox"] + q["side_cap"], n["y"])
            body.append(doc.text(cx_, cy_, q["cap"], anchor="start", eid=f"cap-{g}", weight=st.label_weight,
                                 cls="sc-label sc-caption sc-movable"))
        elif q["cap"]:
            cx_, cy_ = ctx.at(f"cap-{g}", q["ox"] + (q["x0"] + q["x1"]) / 2 + q["cap_dx"],
                              q["oy"] + (q["y0"] - q["cap_h"] + 1 if q.get("cap_up") else q["y1"] + 3))
            body.append(doc.text(cx_, cy_, q["cap"], baseline="top", eid=f"cap-{g}", weight=st.label_weight,
                                 cls="sc-label sc-caption sc-movable"))
        doc.add("entities", f'<g id="{esc(g)}" class="sc-el sc-entity sc-group" data-kind="entity" '
                            f'data-glyph="{e["glyph"]}" data-label="{esc(e["label"])}">{"".join(body)}</g>'
                            + "".join(later))
        doc.box(g, n["x"] - n["w"] / 2, n["y"] - n["h"] / 2, n["w"], n["h"], kind="entity", label=e["label"],
                glyph=e["glyph"])
    for i in on_wall:
        n, e = nodes[i], by[i]
        colr = ctx.color(i, e.get("color"), (G.GLYPHS.get(e["glyph"]) or G.GLYPHS["protein"]).role)
        art = G.draw(doc, e["glyph"], n["x"], n["y"], n["w"], n["h"], color=colr, params=e.get("pose"))
        lab = ctx.label(i, e["label"])
        if lab:
            lx, ly = ctx.at(f"lbl-{i}", n["x"] + n["w"] / 2 + 3, n["y"] - n["h"] * .15)
            art += doc.text(lx, ly, lab, anchor="start", eid=f"lbl-{i}", weight=st.label_weight,
                            cls="sc-label sc-movable")
        doc.add("entities", f'<g id="{esc(i)}" class="sc-el sc-entity sc-on-wall" data-kind="entity" '
                            f'data-glyph="{e["glyph"]}" data-side="top" data-label="{esc(lab)}">{art}</g>')
        doc.box(i, n["x"] - n["w"] / 2, n["y"] - n["h"] / 2, n["w"], n["h"], kind="entity", label=e["label"],
                glyph=e["glyph"])
    H = max(cy1 + MARGIN + 1, _set_labels(ctx, W, top=top) + MARGIN)
    doc.h = _key(ctx, _keyed(rels, nodes), H, W) if spec.get("legend") is True else H


# ------------------------------------------------------------------ states: one scene, drawn once per state
def _states(doc, spec, W):
    """The same scene two to five times side by side: a heading over each, what the state changes (an entity
    recoloured, moved, swapped for another shape, added or taken away), a result line under it that can take a
    colour, and between neighbours an arrow, a pair of half arrows, or nothing. Every state is laid out with every
    entity of the series, drawn or not, so a thing keeps its place from state to state."""
    ctx = _ctx(doc, spec)
    st = doc.style
    k = _k(W)
    states = [s for s in spec["states"] if not ctx.hidden(s["id"])]
    n = len(states)
    trs = (spec.get("transitions") or [])[:max(n - 1, 0)]
    shown = [t for t in trs if (t["type"] != "none" or t["label"]) and not ctx.hidden(t["id"])]
    gap = 12 * k
    tlen = max(.5, min(3.0, float(spec.get("transition_length") or 1)))      # the arrows between states, as long
    if shown:
        gap = max([(4 + 26 * tlen) * k]
                  + [min(measure(ctx.label(t["id"], t["label"]), st.small_size), 70 * k) + 8 for t in shown])
    gutter = 0
    adds = {}
    for s in states:
        for e in s["add"]:
            adds.setdefault(e["id"], e)
    mode = spec.get("compartment_labels") or "first"
    ov = spec.get("overrides") or {}
    banded = spec.get("scene") == "cell"
    # what binds a membrane protein in any state keeps its place under it in every state
    docks = [(r["from"], r["to"]) for s in states for r in list(spec["relations"]) + list(s["relations"])
             if r["type"] == "binds" and not _special(r)]
    docks += [(b_, a_) for a_, b_ in docks]

    # (the manner of the bilayer's lipids is one for the whole series, whichever state's pose names it)
    heads_ = "pale" if any(str((p_.get("pose") or {}).get("heads") or "").lower() in _PALE
                           for p_ in list(spec["entities"]) + [c_ for s in states for c_ in s["changes"].values()]) \
        else None

    inset = [0.0]             # how far the row of states is set in from the page's edges

    def cloud_lift(sd, q):
        """A faint cloud's lowest strands thin out: the line under the state may stand a little way into it."""
        return (q[3] - q[2]) * .12

    def rects(sd):
        """What a state draws, as (x0, x1, y0, y1): its entities, its type and what reaches past them (a loop
        swung out, the ends of a piece of bilayer, a name set beside)."""
        out = [(b["x"], b["x"] + b["w"], b["y"], b["y"] + b["h"]) for b in sd.boxes.values()
               if b.get("kind") == "entity"]
        out += [(t_[1], t_[1] + t_[3], t_[2], t_[2] + t_[4]) for t_ in sd.texts if t_[3] > 0]
        out += [(q[0], q[1], q[2], q[3]) if len(q) > 3 else (q[0], q[1], -1e9, 1e9) for q in getattr(sd, "reach", [])
                if len(q) < 5]
        return out

    def arrow_y(sd):
        """Where the arrow between two states runs, down a state: at its piece of bilayer, else at mid height."""
        if spec.get("membrane") == "short":
            for b in sd.boxes.values():
                if b.get("kind") == "compartment" and b.get("type") == "membrane":
                    return b["y"] + b["h"] / 2
        return None

    def need(subs, cw):
        """How much too wide the widest state is (1 or less: all fit). A drawing may reach into the gap as far as
        its middle (to the page's edge at the ends of the row), and where the arrow runs it leaves the arrow room."""
        worst = 0.0
        room = (cw + gap) / 2 - 1
        at_arrow = (cw + gap - ((14 + 26 * max(0.0, tlen - 1)) * k + 6 if shown else 4)) / 2
        edge = cw / 2 + inset[0] + MARGIN - 1.5
        for si, (_s, _p, sd) in enumerate(subs):
            ty = arrow_y(sd)
            ty = sd.h / 2 if ty is None else ty
            for x0_, x1_, y0_, y1_ in rects(sd):
                hit = y0_ - 5 < ty < y1_ + 5
                left = edge if si == 0 else (min(room, at_arrow) if hit else room)
                right = edge if si == len(subs) - 1 else (min(room, at_arrow) if hit else room)
                worst = max(worst, (cw / 2 - x0_) / left, (x1_ - cw / 2) / right)
            for q in getattr(sd, "reach", []):       # a faint cloud may lie over its neighbour's, not past the page
                if len(q) > 4:
                    worst = max(worst, (cw / 2 - q[0]) / edge if si == 0 else 0,
                                (q[1] - cw / 2) / edge if si == len(subs) - 1 else 0)
        return worst

    def draw_all(cw):
        """Every state, at the size asked for when the row has room for it; when a state spills, all are drawn
        as much smaller as it takes (and a note says so when a size was asked for)."""
        shrink = 1.0
        for _try in range(7):
            subs, all_rels = [], []
            for si, s in enumerate(states):
                subs.append(draw_one(si, s, cw, all_rels, shrink))
            over = need(subs, cw)
            if over <= 1.003 or shrink < .25:
                break
            shrink = shrink / over * (.985 if _try < 5 else .9)
        if over <= 1.003 and shrink < 1 and over < .97:
            # (type does not shrink with the drawing, so the step can take too much: as large as still fits)
            lo, hi = shrink, min(1.0, shrink / max(over, .5))
            for _try in range(4):
                mid_ = (lo + hi) / 2
                subs2, rels2 = [], []
                for si, s in enumerate(states):
                    subs2.append(draw_one(si, s, cw, rels2, mid_))
                o2 = need(subs2, cw)
                if o2 <= 1.003:
                    lo, subs, all_rels, shrink, over = mid_, subs2, rels2, mid_, o2
                else:
                    hi = mid_
        return subs, all_rels, shrink, over

    def judge(shrink, over):
        """What a row drawn smaller than asked leaves behind: the scale stepped down, or a note."""
        slim = W / len(states) < 28 * 72 / 25.4            # (a state under 28 mm of the page is too narrow to read)
        if (over > 1.003 or shrink < .3 or slim) and getattr(doc, "scale", 1) > 1:
            doc.tight = "the state row"       # type too large for the row: render steps the scale down
        big = [(e["id"], e["size"]) for e in list(spec["entities"]) + list(adds.values())
               if float(e.get("size") or 1) > 1.01]
        if shrink < .97 and big and not getattr(doc, "tight", None):
            i_, sz = max(big, key=lambda q: q[1])
            doc.notes = list(getattr(doc, "notes", []) or []) + [
                f"states: '{i_}' is drawn at size {round(sz * shrink, 2)}, not the {round(sz, 2)} asked: the row "
                f"has room for no more (every size in the states is {round(shrink, 2)} of what was asked; a wider "
                f"page, fewer states, a shorter \"transition_length\" or a lower size.scale make room; \"stretch\" "
                f"makes an entity taller without making it wider)"]

    def draw_one(si, s, cw, all_rels, shrink=1.0):
        ghost = {i for i in s["remove"]}
        ents = [dict(e, **s["changes"].get(e["id"], {})) for e in spec["entities"]]
        mine = {e["id"]: e for e in s["add"]}
        for i, e in adds.items():
            ents.append(mine.get(i, e))
            if i not in mine:
                ghost.add(i)
        rels = [r for r in spec["relations"] if r["id"] not in s["remove"]] + list(s["relations"])
        all_rels += [r for r in rels if r["from"] not in ghost and r["to"] not in ghost]
        pre = f"{s['id']}--"
        few = 1.5 if len(ents) <= 3 else (1.25 if len(ents) <= 5 else 1.0)     # few things per state: drawn larger
        ks = min(_k(W), max(_k(cw), _k(cw) * 5 / max(len(ents), 1))) * few * shrink
        sub = dict(spec, entities=ents, relations=rels, legend=False, show_title=False, _ghost=ghost, _k=ks,
                   _dock=docks, _heads=heads_, _ends=(si == 0, si == len(states) - 1),
                   _ground=st.card != "plain",          # in the plain manner a state stands on white
                   _comp_labels=mode == "all" or (mode == "first" and si == 0 and not banded),
                   overrides={i[len(pre):]: o for i, o in ov.items() if i.startswith(pre)})
        sd = Doc(st, cw, cw * .6)
        sd.defs = doc.defs
        sd._n = doc._n + 1000
        _scene(_ctx(sd, _genes_on_dna(sub)), cw)
        doc._n = sd._n
        return s, pre, sd

    # the compartments named once, in a margin left of the first state (a banded scene)
    cw = (W - 2 * MARGIN - gap * (n - 1)) / max(n, 1)
    names = []
    if banded and mode == "first" and states:
        _s, _p, trial = draw_one(0, states[0], cw, [])
        names = [(b["name"], b["type"], b["y"], b["h"]) for b in trial.boxes.values()
                 if b.get("kind") == "compartment" and b.get("name")]
        if names:
            gutter = max(measure(nm, st.small_size) for nm, *_ in names) + 5
            cw = (W - 2 * MARGIN - gutter - gap * (n - 1)) / max(n, 1)
    subs, all_rels, shrink, over = draw_all(cw)
    judge(shrink, over)
    bold = "bold" if st.card != "plain" else st.label_weight
    heads = [wrap(ctx.label(f"title-{s['id']}", s["title"]), cw, st.font_size, bold == "bold") if s["title"] else []
             for s in states]
    head_h = max([len(h_) for h_ in heads] + [0]) * st.font_size * 1.2
    top = MARGIN + (st.title_size * 2 if spec.get("show_title") and spec.get("title") else 0)
    y0 = top + (head_h + 4 if head_h else 0)
    Hs = max([sd.h for _s, _p, sd in subs] + [20])
    up = 0.0
    loose = spec.get("membrane") == "short" and not names and st.card == "plain"
    deep = 0.0
    if (banded or loose) and st.card == "plain":       # on white the state ends where its drawing ends: the
        lows = []                                      # result line sits close under it
        for s, _p, sd in subs:
            res = s.get("result") or {}
            rw = max([measure(l_, st.font_size) for l_ in wrap(ctx.label(f"result-{s['id']}", res.get("text") or ""),
                                                               cw, st.font_size)] + [0]) if loose else cw
            x0_, x1_ = (cw - rw) / 2 - 4, (cw + rw) / 2 + 4       # (a name that stands clear beside the result's
            for lo, hi, yb in ([(b["x"], b["x"] + b["w"], b["y"] + b["h"]) for b in sd.boxes.values()  # words
                                if b.get("kind") == "entity"]                    # does not send them down)
                               + [(t_[1], t_[1] + t_[3], t_[2] + t_[4]) for t_ in sd.texts]
                               + [(q[0], q[1], q[3] - (cloud_lift(sd, q) if len(q) > 4 else 0))
                                  for q in getattr(sd, "reach", []) if len(q) > 3]):
                deep = max(deep, yb)
                if not rw or (lo < x1_ and hi > x0_):
                    lows.append(yb)
        Hs = min(Hs, max(lows + [20]) + 3)
    if loose:                                 # and begins where it begins: the heading close over it
        lift = min([b["y"] for _s, _p, sd in subs for b in sd.boxes.values() if b.get("kind") == "entity"]
                   + [t_[2] for _s, _p, sd in subs for t_ in sd.texts if t_[3] > 0]
                   + [q[2] for _s, _p, sd in subs for q in getattr(sd, "reach", []) if len(q) > 3] + [Hs]) - 2
        if lift > 1:
            y0 -= lift            # (the states are set that much higher; their headings stay)
            up = lift
    res_h = 0
    xs = []
    # (headings close over their drawings stand on the panel letter's line when nothing is drawn in its corner)
    clear_ = _m9_letter_room(doc, spec) if loose else 0.0
    for si, (s, pre, sd) in enumerate(subs):
        x, y = ctx.at(s["id"], MARGIN + gutter + inset[0] + si * (cw + gap), y0)
        xs.append(x)
        inner = "".join(svg for _key, _lab, items in sd.layers for svg in items)
        inner = re.sub(r'(\sid=")', r"\1" + pre, inner)
        inner = re.sub(r'(\sdata-(?:from|to)=")', r"\1" + pre, inner)
        parts = [f'<g transform="translate({f(x)} {f(y)})">{inner}</g>']
        for (eid, tx, ty, tw, th, ts) in sd.texts:
            doc.texts.append((pre + eid if eid else "", x + tx, y + ty, tw, th, ts))
        for eid, b in sd.boxes.items():
            bh = b["h"]
            if b.get("kind") == "compartment":            # (a band ends where its state ends)
                bh = max(1.0, min(bh, Hs - b["y"]))
            bx_ = x + b["x"]
            if clear_ and si == 0 and b.get("kind") == "compartment" and bx_ < clear_:
                bx_ = clear_          # (an empty region's box leaves the letter's corner to the letter)
            doc.box(pre + eid, bx_, y + b["y"], b["w"] - (bx_ - x - b["x"]), bh,
                    **{kk: v for kk, v in b.items() if kk not in ("x", "y", "w", "h")})
        if heads[si]:
            parts.append(doc.text(x + cw / 2, y + up - 4 - head_h, "\n".join(heads[si]), weight=bold, baseline="top",
                                  eid=f"title-{s['id']}", cls="sc-label sc-state-title"))
        res = s.get("result")
        if res and res["text"]:
            col = S.resolve_color(res["color"], st, "neutral") if res.get("color") else st.ink
            txt = ctx.label(f"result-{s['id']}", res["text"])
            lines = wrap(txt, cw, st.font_size)
            parts.append(doc.text(x + cw / 2, y + Hs + 2, "\n".join(lines), color=col, baseline="top",
                                  eid=f"result-{s['id']}", cls="sc-label sc-state-result"))
            res_h = max(res_h, len(lines) * st.font_size * 1.2 + 4)
        doc.add("states", f'<g id="{esc(s["id"])}" class="sc-el sc-state" data-kind="state" '
                          f'data-label="{esc(s["title"])}">{"".join(parts)}</g>')
        sx_ = max(x, clear_) if si == 0 else x
        doc.box(s["id"], sx_, y + up - head_h - 4, cw - (sx_ - x), Hs - up + head_h + 4, kind="state",
                label=s["title"])
    if names:
        parts = []
        for nm, ty, by, bh in names:
            ly = y0 + by + (bh / 2 if ty == "membrane" else st.small_size * 1.2)
            parts.append(doc.text(MARGIN + gutter - 4, ly, nm, size=st.small_size, anchor="end", color=st.muted,
                                  cls="sc-label sc-comp-label"))
        doc.add("states", f'<g id="compartment-names" class="sc-el sc-comp-names" data-kind="compartment-names">'
                          f'{"".join(parts)}</g>')
        doc.box("compartment-names", MARGIN, y0, gutter, Hs, kind="compartment-names", label="")
    for si, t in enumerate(trs):
        if t not in shown or si + 1 >= len(xs):
            continue
        ay = arrow_y(subs[si][2])
        ty = y0 + (Hs / 2 if ay is None else ay)
        xa = xs[si] + max([cw] + [q[1] for q in rects(subs[si][2]) if q[2] - 5 < ty - y0 < q[3] + 5]) + 3
        xb = xs[si + 1] + min([0] + [q[0] for q in rects(subs[si + 1][2]) if q[2] - 5 < ty - y0 < q[3] + 5]) - 3
        ln = min(xb - xa, 26 * k * tlen)
        mid, ty = ctx.at(t["id"], (xa + xb) / 2, ty)
        xa, xb = mid - ln / 2, mid + ln / 2
        col = S.resolve_color(t["color"], st, "activate") if t.get("color") else st.color("activate")
        dash = st.dash if t.get("dashed") else None
        d = f"M{f(xa)},{f(ty)} L{f(xb)},{f(ty)}"
        parts = []
        if t["type"] == "reversible":
            parts.append(_equil(doc, d, col, st.line, dash, (xa, ty), (1, 0), (xb, ty), (1, 0)))
        elif t["type"] == "arrow":
            head = doc.marker("arrow", col)
            parts.append(f'<path d="{d}" {doc.line_paint(col, st.line, dash)} marker-end="{head}"/>')
        lab = ctx.label(t["id"], t["label"])
        if lab:
            lines = wrap(lab, max(gap - 4, 30), st.small_size)
            parts.append(doc.text(mid, ty - 6 - len(lines) * st.small_size * 1.18, "\n".join(lines), baseline="top",
                                  size=st.small_size, color=col if t.get("color") else st.muted,
                                  eid=f"lbl-{t['id']}", cls="sc-rel-label"))
        doc.add("relations", f'<g id="{esc(t["id"])}" class="sc-el sc-transition" data-kind="transition" '
                             f'data-type="{t["type"]}">{"".join(parts)}</g>')
        doc.box(t["id"], xa, ty - 4, xb - xa, 8, kind="transition", label=lab)
    H = max(y0 + Hs + res_h, y0 + deep) + MARGIN
    doc.h = _key(ctx, all_rels, H, W)
