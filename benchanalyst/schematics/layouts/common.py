"""What the layouts share: overrides (hand moves and relabels), labels, relation arrows and the key."""

import math
import re

from .. import glyphs as G
from .. import styles as S
from ..svg import Doc, esc, f, measure, wrap

MARGIN = 6.0           # pt around the figure


class Ctx:
    """A layout's view of the spec: the overrides and the style."""

    def __init__(self, doc, spec):
        self.doc = doc
        self.spec = spec
        self.st = doc.style
        self.ov = spec.get("overrides") or {}
        # an entity drawn larger or smaller than its kind ("size": 1.6): the thing the figure is about
        self.sizes = {e["id"]: e["size"] for e in spec.get("entities") or []
                      if isinstance(e, dict) and e.get("size") and e.get("id")}

    def o(self, eid):
        return self.ov.get(eid) or {}

    def hidden(self, eid):
        return bool(self.o(eid).get("hidden"))

    def at(self, eid, x, y):
        self.doc.moved.add(eid)
        o = self.o(eid)
        return x + float(o.get("dx") or 0), y + float(o.get("dy") or 0)

    def label(self, eid, text):
        o = self.o(eid)
        return str(o["label"]) if "label" in o and o["label"] is not None else text

    def color(self, eid, c, role="neutral"):
        o = self.o(eid)
        return S.resolve_color(o.get("color") or c, self.st, role)

    def scale(self, eid):
        try:
            return max(.2, min(5.0, float(self.o(eid).get("scale") or 1) * float(self.sizes.get(eid) or 1)))
        except (TypeError, ValueError):
            return 1.0

    def case(self, text):
        if self.st.case == "upper":
            return text.upper()
        return text


def glyph_size(name, k=1.0):
    g = G.find(name) or G.GLYPHS["protein"]
    return g.w * k, g.h * k


GENE_GLYPHS = {"gene", "dna", "chromosome", "nucleosome", "plasmid", "mrna", "rna"}


def is_gene_label(glyph):
    return glyph in GENE_GLYPHS


def clip_to_box(cx, cy, w, h, tx, ty, pad=1.5):
    """Where the line from a box's centre toward (tx, ty) leaves the box (an ellipse-ish box: corners rounded)."""
    dx, dy = tx - cx, ty - cy
    if dx == 0 and dy == 0:
        return cx, cy
    hw, hh = w / 2 + pad, h / 2 + pad
    # the ellipse through the box's edge midpoints, blended with the box: glyphs are mostly round
    t_box = min(hw / abs(dx) if dx else 1e9, hh / abs(dy) if dy else 1e9)
    t_ell = 1 / math.sqrt((dx / hw) ** 2 + (dy / hh) ** 2)
    t = 0.5 * t_box + 0.5 * t_ell
    return cx + dx * t, cy + dy * t


def seg_rect(p, q, rect):
    """Where the segment p→q enters and leaves rect (x0, y0, x1, y1): (t_in, t_out) in 0..1, or None."""
    (x0, y0), (x1, y1) = p, q
    dx, dy = x1 - x0, y1 - y0
    t_in, t_out = 0.0, 1.0
    for pp, qq in ((-dx, x0 - rect[0]), (dx, rect[2] - x0), (-dy, y0 - rect[1]), (dy, rect[3] - y0)):
        if pp == 0:
            if qq < 0:
                return None
            continue
        t = qq / pp
        if pp < 0:
            t_in = max(t_in, t)
        else:
            t_out = min(t_out, t)
        if t_in > t_out:
            return None
    return t_in, t_out


def ends_clear_of_labels(p0, p1, rect_a=None, rect_b=None, pad0=1.5, pad1=2.5):
    """Move an arrow's ends off the labels of its two entities: it starts where it leaves the source's label and
    stops where it reaches the target's, so no arrow runs through a name."""
    L = math.dist(p0, p1) or 1
    ux, uy = (p1[0] - p0[0]) / L, (p1[1] - p0[1]) / L
    q0, q1 = p0, p1
    if rect_b:
        hit = seg_rect(p0, p1, rect_b)
        if hit and 0 < hit[0] < 1:
            t = hit[0] * L - pad1
            q1 = (p0[0] + ux * t, p0[1] + uy * t)
    if rect_a:
        hit = seg_rect(p0, q1, rect_a)
        if hit and 0 <= hit[0] < hit[1] < 1:
            t = hit[1] * math.dist(p0, q1) + pad0
            q0 = (p0[0] + ux * t, p0[1] + uy * t)
    if math.dist(q0, q1) < 6:          # too short once cleared: keep the plain ends
        return p0, p1
    return q0, q1


def _curve(p0, p1, bnd, d0=None, d1=None, arc=None):
    """The path of a relation and its point at t: (d, pt(t))."""
    (x0, y0), (x3, y3) = p0, p1
    if arc is not None:
        c1, c2 = (x0, y0 + arc), (x3, y3 + arc)
    elif d0 is None:
        dx, dy = x3 - x0, y3 - y0
        L = math.hypot(dx, dy) or 1
        off = bnd * min(L * .32, 28)
        m = ((x0 + x3) / 2 - dy / L * off, (y0 + y3) / 2 + dx / L * off)
        d = f"M{f(x0)},{f(y0)} Q{f(m[0])},{f(m[1])} {f(x3)},{f(y3)}"
        return d, lambda t: ((1 - t) ** 2 * x0 + 2 * (1 - t) * t * m[0] + t * t * x3,
                             (1 - t) ** 2 * y0 + 2 * (1 - t) * t * m[1] + t * t * y3)
    else:
        dd = math.hypot(x3 - x0, y3 - y0) or 1
        k = dd * max(bnd + .25, 0.0001) * 0.9
        c1, c2 = (x0 + d0[0] * k, y0 + d0[1] * k), (x3 - d1[0] * k, y3 - d1[1] * k)
    d = f"M{f(x0)},{f(y0)} C{f(c1[0])},{f(c1[1])} {f(c2[0])},{f(c2[1])} {f(x3)},{f(y3)}"
    return d, lambda t: tuple((1 - t) ** 3 * a_ + 3 * (1 - t) ** 2 * t * b_ + 3 * (1 - t) * t * t * c_ + t ** 3 * e_
                              for a_, b_, c_, e_ in zip(p0, c1, c2, p1))


def _hits(pt, rects, n=24, pad=1.5):
    """How many of n points along a curve fall in any of the rects (x0, y0, x1, y1)."""
    c = 0
    for i in range(1, n):
        x, y = pt(i / n)
        c += any(r[0] - pad <= x <= r[2] + pad and r[1] - pad <= y <= r[3] + pad for r in rects)
    return c


def _overlap(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def _equil(doc, d, col, w, dash, p0, u0, p1, u1, ortho=False):
    """A reversible step: the path drawn twice, side by side, each ending in half an arrowhead (a harpoon), one
    pointing each way. u0 and u1 are the directions of travel at the start and the end."""
    st = doc.style
    off = max(1.15, st.line * 1.7)
    n1 = (-u1[1], u1[0])
    if ortho and abs(u0[0] * u1[0] + u0[1] * u1[1]) < .5:     # a corner between: shift on the diagonal
        t = (off, off)
    elif ortho and len(d.split("L")) + len(d.split("Q")) > 3:
        t = (off * .8, off * .8)
    else:
        t = (n1[0] * off, n1[1] * off)
    ln, hw = st.arrow_size * 1.15, st.arrow_size * .6
    out = []
    for sgn, (e, u) in ((1, (p1, u1)), (-1, (p0, (-u0[0], -u0[1])))):
        tx, ty = t[0] * sgn, t[1] * sgn
        n = (-u[1], u[0])
        side = 1 if (tx * n[0] + ty * n[1]) >= 0 else -1      # the barb on the outer side of the pair
        ex, ey = e[0] + tx, e[1] + ty
        bx, by = ex - u[0] * ln + n[0] * hw * side, ey - u[1] * ln + n[1] * hw * side
        cx, cy = ex - u[0] * ln * .82, ey - u[1] * ln * .82
        out.append(f'<path d="{d}" transform="translate({f(tx)},{f(ty)})" {doc.line_paint(col, w, dash)}/>')
        out.append(f'<path d="M{f(ex)},{f(ey)} L{f(bx)},{f(by)} L{f(cx)},{f(cy)} Z" fill="{col}" stroke="{col}" '
                   f'stroke-width="{f(w * .5)}" stroke-linejoin="round"/>')
    return "".join(out)


def _unit(a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    ln = math.hypot(dx, dy) or 1.0
    return dx / ln, dy / ln


def relation(doc, r, a, b, reltypes, bend=None, eid=None, label=None, route=None, ends=None, avoid=None,
             label_ids=False, label_avoid=None, label_size=None, label_italic=True, label_color=None, geom=None,
             question=True):
    """An arrow from box a to box b ({x, y, w, h} centred), drawn in the relation's line and head. route is
    (p0, p1, d0, d1) for a cubic, or ("arc", p0, p1, depth) for a loop out to one side and back; ends replaces
    the clipped end points of the plain bow. avoid: rects (x0, y0, x1, y1) of other elements and labels: a plain
    bow takes the side that crosses fewest of them, and the relation's label the place along it that overlaps
    least. The relation's own "color" (a palette role or a hex) paints the line, the head and the label; "dashed"
    dashes the line without calling it proposed. label_ids: the label's text gets the id lbl-<eid>.
    label_avoid: more rects that only the label keeps clear of (the labels of relations already drawn).
    label_size, label_italic, label_color: how the label is set (default: small grey italic; a coloured relation's
    label keeps the relation's colour). geom: a dict that is filled with where the line runs: "start" and "end"
    (its two ends), "u0" (its direction at the start), "mid" (its middle) and "horiz" (whether it runs across
    there), for what is drawn onto the line afterwards (a step number, a relation that ends on this one), and
    "path" (points along the line, for a caller that passes label="" and sets the label itself). question: False
    leaves out the "?" badge on a proposed relation (the caller sets its own mark)."""
    st = doc.style
    lab_avoid = list(avoid or []) + list(label_avoid or [])
    line, head, _ = reltypes.get(r["type"], ("solid", "arrow", ""))
    col = st.color("inhibit") if head == "tbar" and st.key not in ("line",) else st.color("activate")
    if r.get("color"):
        col = S.resolve_color(r["color"], st, "activate")
    dash = st.dash if (line == "dashed" or r.get("hypothesis") or r.get("dashed")) else None
    lab_col = col if r.get("color") else (label_color or st.muted)   # a coloured relation's label is in its colour
    lsz = label_size or st.small_size
    if route is not None and route[0] == "poly":       # right angles with rounded corners
        pts = route[1]
        m = "" if head == "none" else f' marker-end="{doc.marker(head, col)}"'
        if head == "equil":
            out = [_equil(doc, poly_path(pts, max(2.5, st.radius)), col, st.line, dash, pts[0],
                          _unit(pts[0], pts[1]), pts[-1], _unit(pts[-2], pts[-1]), ortho=True)]
        else:
            out = [f'<path d="{poly_path(pts, max(2.5, st.radius))}" {doc.line_paint(col, st.line, dash)}{m}/>']
        (mx, my), horiz = longest_run(pts)
        if geom is not None and len(pts) > 1:
            pm, ph = poly_at(pts, .5)
            geom.update(start=pts[0], end=pts[-1], u0=_unit(pts[0], pts[1]), mid=pm, horiz=ph, path=list(pts))
        if r.get("hypothesis") and question:
            out.append(G.draw(doc, "question", mx, my, 8, 8, color=st.color("accent")))
        lbl = label if label is not None else r.get("label")
        if lbl:
            gap = 8 if r.get("hypothesis") else (5.5 if head == "equil" else 3.5)
            tw, th = measure(lbl, lsz), lsz * 1.2
            if horiz:
                spots = [((mx, my - gap - th * .15, "middle"), (mx - tw / 2, my - gap - th, mx + tw / 2, my - gap)),
                         ((mx, my + gap + th * .55, "middle"), (mx - tw / 2, my + gap, mx + tw / 2, my + gap + th))]
            else:
                spots = [((mx + gap, my, "start"), (mx + gap, my - th / 2, mx + gap + tw, my + th / 2)),
                         ((mx - gap, my, "end"), (mx - gap - tw, my - th / 2, mx - gap, my + th / 2))]
            if lab_avoid:
                spots.sort(key=lambda sp: sum(_overlap(sp[1], q) for q in lab_avoid))
            (lx, ly, anc), spot = spots[0]
            if label_avoid is not None:
                label_avoid.append(spot)
            out.append(doc.text(lx, ly, lbl, size=lsz, anchor=anc, color=lab_col, italic=label_italic,
                                cls="sc-rel-label", eid=f"lbl-{eid}" if eid and label_ids else None))
        ida = f' id="{esc(eid)}"' if eid else ""
        return (f'<g{ida} class="sc-el sc-relation" data-kind="relation" data-type="{r["type"]}" '
                f'data-from="{esc(r.get("from", ""))}" data-to="{esc(r.get("to", ""))}">{"".join(out)}</g>')
    arc = None
    d0 = d1 = None
    if route is not None and route[0] == "arc":
        _, p0, p1, arc = route
    elif route is not None:
        p0, p1, d0, d1 = route
    elif ends is not None:
        p0, p1 = ends
    else:
        p0 = clip_to_box(a["x"], a["y"], a["w"], a["h"], b["x"], b["y"])
        p1 = clip_to_box(b["x"], b["y"], b["w"], b["h"], a["x"], a["y"], pad=2.5 if head != "none" else 1.5)
    bnd = st.curve if bend is None else bend
    d, pt = _curve(p0, p1, bnd, d0, d1, arc)
    if avoid and route is None:
        best = (_hits(pt, avoid), 0)
        base = bnd if abs(bnd) > .05 else (st.curve or .3)
        for i, b2 in enumerate((-base, base * 2, -base * 2, base * 3.5, -base * 3.5, base * .2), 1):
            dd, pp = _curve(p0, p1, b2)
            h = _hits(pp, avoid)
            if h < best[0]:
                best, d, pt = (h, i), dd, pp
    mid = pt(.5)
    if geom is not None:
        q0, q1 = pt(.45), pt(.55)
        geom.update(start=pt(0), end=pt(1), u0=_unit(pt(0), pt(.04)), mid=mid,
                    horiz=abs(q1[0] - q0[0]) >= abs(q1[1] - q0[1]), path=[pt(i / 24) for i in range(25)],
                    below=arc is not None and arc > 0)
    m = "" if head == "none" else f' marker-end="{doc.marker(head, col)}"'
    w = st.line * (1.0 if not r.get("hypothesis") else .9)
    if head == "equil":
        out = [_equil(doc, d, col, w, dash, pt(0), _unit(pt(0), pt(.04)), pt(1), _unit(pt(.96), pt(1)))]
    else:
        out = [f'<path d="{d}" {doc.line_paint(col, w, dash)}{m}/>']
    if r.get("hypothesis") and question:
        out.append(G.draw(doc, "question", mid[0], mid[1], 8, 8, color=st.color("accent")))
    lbl = label if label is not None else r.get("label")
    if lbl:
        across = abs(p1[0] - p0[0]) >= abs(p1[1] - p0[1])
        below = arc is not None and arc > 0
        tw, th = measure(lbl, lsz), lsz * 1.2
        gap = 8 if r.get("hypothesis") else (6 if head == "equil" else 4)

        def span(x):         # the highest and lowest point of the line under a label centred at x
            ys = [q[1] for q in (pt(i / 40) for i in range(41)) if abs(q[0] - x) <= tw / 2 + 1]
            return (min(ys), max(ys)) if ys else None

        def place(t, flip=False):
            x, y = pt(t)
            if across:       # a horizontal-ish line: the label centred over it (under a loop that dips below)
                y0 = y1 = y
                if label_avoid is not None and span(x):       # a sloping line: clear of all of it, not of one point
                    y0, y1 = span(x)
                ly = (y1 + lsz + 3) if below != flip else (y0 - gap)
                return (x, ly, "middle"), (x - tw / 2, ly - th / 2, x + tw / 2, ly + th / 2)
            return (x + gap, y, "start"), (x + gap, y - th / 2, x + gap + tw, y + th / 2)
        spots = [place(t) for t in (.5, .4, .6, .3, .7)]
        if label_avoid is not None and across:      # with other labels to keep clear of: the line's other side too
            spots += [place(t, True) for t in (.5, .4, .6)]
        if lab_avoid:
            spots.sort(key=lambda sp: sum(_overlap(sp[1], q) for q in lab_avoid))   # stable: the middle when clear
        (lx, ly, anc), spot = spots[0]
        if label_avoid is not None:
            label_avoid.append(spot)
        out.append(doc.text(lx, ly, lbl, size=lsz, anchor=anc, color=lab_col, italic=label_italic,
                            cls="sc-rel-label", eid=f"lbl-{eid}" if eid and label_ids else None))
    ida = f' id="{esc(eid)}"' if eid else ""
    return (f'<g{ida} class="sc-el sc-relation" data-kind="relation" data-type="{r["type"]}" '
            f'data-from="{esc(r.get("from", ""))}" data-to="{esc(r.get("to", ""))}">{"".join(out)}</g>')


# ------------------------------------------------------------------ orthogonal routing
# What 119 figures from Cell, Nature, Science and their sister journals do (docs/SCHEMATICS-DESIGN-STUDY.md):
# connectors run straight or at right angles with small rounded corners; a split is a spine with branches (a bus or
# bracket), never a fan of S-curves; curves are kept for loops and feedback.
def _clean(pts, eps=.01):
    out = []
    for p in pts:
        if out and math.dist(out[-1], p) < eps:
            continue
        out.append(p)
    i = 1
    while i < len(out) - 1:            # drop points in the middle of a straight run
        (ax, ay), (bx, by), (cx, cy) = out[i - 1], out[i], out[i + 1]
        if abs((bx - ax) * (cy - ay) - (by - ay) * (cx - ax)) < eps:
            out.pop(i)
        else:
            i += 1
    return out


def poly_path(pts, r=3.0):
    """An SVG path through pts with every corner rounded by r (less where a run is short)."""
    pts = _clean(pts)
    if not pts:
        return ""
    d = [f"M{f(pts[0][0])},{f(pts[0][1])}"]
    for i in range(1, len(pts) - 1):
        a, b, c = pts[i - 1], pts[i], pts[i + 1]
        la, lc = math.dist(a, b), math.dist(b, c)
        rr = min(r, la / 2, lc / 2)
        if rr < .3:
            d.append(f"L{f(b[0])},{f(b[1])}")
            continue
        pin = (b[0] + (a[0] - b[0]) / la * rr, b[1] + (a[1] - b[1]) / la * rr)
        pout = (b[0] + (c[0] - b[0]) / lc * rr, b[1] + (c[1] - b[1]) / lc * rr)
        d.append(f"L{f(pin[0])},{f(pin[1])} Q{f(b[0])},{f(b[1])} {f(pout[0])},{f(pout[1])}")
    d.append(f"L{f(pts[-1][0])},{f(pts[-1][1])}")
    return " ".join(d)


def poly_at(pts, t):
    """The point a fraction t along a polyline, and whether that run is horizontal."""
    pts = _clean(pts)
    segs = [(a, b, math.dist(a, b)) for a, b in zip(pts, pts[1:])]
    total = sum(s[2] for s in segs) or 1
    want = total * t
    for a, b, L in segs:
        if want <= L or (a, b, L) == segs[-1]:
            u = want / L if L else 0
            return (a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u), abs(b[1] - a[1]) <= abs(b[0] - a[0])
        want -= L
    return pts[-1], True


def longest_run(pts):
    """The middle of a polyline's longest run, and whether it is horizontal (for a connector's label)."""
    pts = _clean(pts)
    if len(pts) < 2:                    # a route of no length (two boxes that touch): its one point
        return (pts[0] if pts else (0.0, 0.0)), True
    a, b = max(zip(pts, pts[1:]), key=lambda s: math.dist(*s))
    return ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), abs(b[1] - a[1]) <= abs(b[0] - a[0])


def elbow(p0, p1, first="h", at=None):
    """Right-angled points from p0 to p1. first="h": across to x=at (default halfway), down/up, across;
    first="v": down to y=at, across, down. Straight when p0 and p1 line up."""
    (x0, y0), (x1, y1) = p0, p1
    if first == "h":
        if abs(y1 - y0) < .5:
            return [p0, (x1, y0)]
        m = (x0 + x1) / 2 if at is None else at
        return [p0, (m, y0), (m, y1), p1]
    if abs(x1 - x0) < .5:
        return [p0, (x0, y1)]
    m = (y0 + y1) / 2 if at is None else at
    return [p0, (x0, m), (x1, m), p1]


def _poly_cost(pts, avoid, pad=1.5):
    """How badly a right-angled route runs through other elements: crossings weighted by length inside."""
    c = 0.0
    for p, q in zip(pts, pts[1:]):
        L = math.dist(p, q)
        if L < .1:
            continue
        for r in avoid:
            hit = seg_rect(p, q, (r[0] - pad, r[1] - pad, r[2] + pad, r[3] + pad))
            if hit:
                c += 1 + (hit[1] - hit[0]) * L / 10
    return c


def _lines_cost(pts, lines, pad=2.0):
    """How much a route runs along or across routes already drawn: a crossing costs a little, running on top of
    one costs by the length shared."""
    c = 0.0
    for p, q in zip(pts, pts[1:]):
        L = math.dist(p, q)
        if L < .1:
            continue
        for u, v in lines:
            r = (min(u[0], v[0]) - pad, min(u[1], v[1]) - pad, max(u[0], v[0]) + pad, max(u[1], v[1]) + pad)
            hit = seg_rect(p, q, r)
            if hit:
                c += .5 + (hit[1] - hit[0]) * L / 5
    return c


def ortho_route(a, b, avoid=(), head_pad=2.5, lane=None, prefer=None, lines=()):
    """Right-angled points from box a to box b (each {x, y, w, h}, centred): straight when they share a column
    or a row, else the one of V-H-V, H-V-H, V-H and H-V that crosses least of avoid (rects x0, y0, x1, y1) and of
    lines (routes already drawn, [(p, q)] segments), leaving and entering at the middle of a side or a little off
    it, with fewer corners and a shorter run breaking ties. lane: the y of a V-H-V's horizontal run, else halfway.
    prefer: "v" or "h" to favour leaving a vertically or sideways. Returns the points."""
    ax0, ax1, ay0, ay1 = a["x"] - a["w"] / 2, a["x"] + a["w"] / 2, a["y"] - a["h"] / 2, a["y"] + a["h"] / 2
    bx0, bx1, by0, by1 = b["x"] - b["w"] / 2, b["x"] + b["w"] / 2, b["y"] - b["h"] / 2, b["y"] + b["h"] / 2
    s0, s1 = 1.5, head_pad
    cands = []
    down = b["y"] > a["y"]
    right = b["x"] > a["x"]
    offs = (0, -.22, .22)
    # a shared column: straight down or up
    lo, hi = max(ax0, bx0) + 3, min(ax1, bx1) - 3
    if lo <= hi and (by0 > ay1 or ay0 > by1):
        for x in sorted({min(max((a["x"] + b["x"]) / 2, lo), hi), lo, hi}, key=lambda x: abs(x - (lo + hi) / 2)):
            cands.append(([(x, ay1 + s0), (x, by0 - s1)] if down else [(x, ay0 - s0), (x, by1 + s1)], 0,
                          .25 * (abs(x - (lo + hi) / 2) > .5)))
    lo, hi = max(ay0, by0) + 2, min(ay1, by1) - 2
    if lo <= hi and (bx0 > ax1 or ax0 > bx1):
        y = min(max((a["y"] + b["y"]) / 2, lo), hi)
        cands.append(([(ax1 + s0, y), (bx0 - s1, y)] if right else [(ax0 - s0, y), (bx1 + s1, y)], 0, 0))
    for oa in offs:
        for ob in offs:
            off = .15 * ((oa != 0) + (ob != 0))
            xa, xb = a["x"] + oa * a["w"], b["x"] + ob * b["w"]
            ya, yb = a["y"] + oa * a["h"], b["y"] + ob * b["h"]
            if by0 > ay1 + 4 or ay0 > by1 + 4:                   # V-H-V through the gap between them
                p0 = (xa, ay1 + s0) if down else (xa, ay0 - s0)
                p1 = (xb, by0 - s1) if down else (xb, by1 + s1)
                for m in ([lane] if lane is not None else [(p0[1] + p1[1]) / 2, p0[1] + (p1[1] - p0[1]) * .3,
                                                           p0[1] + (p1[1] - p0[1]) * .7]):
                    cands.append(([p0, (p0[0], m), (p1[0], m), p1], 2, off))
            if bx0 > ax1 + 4 or ax0 > bx1 + 4:                   # H-V-H through the gap between them
                p0 = (ax1 + s0, ya) if right else (ax0 - s0, ya)
                p1 = (bx0 - s1, yb) if right else (bx1 + s1, yb)
                for m in ((p0[0] + p1[0]) / 2, p0[0] + (p1[0] - p0[0]) * .3, p0[0] + (p1[0] - p0[0]) * .7):
                    cands.append(([p0, (m, p0[1]), (m, p1[1]), p1], 2, off))
            # L shapes: down (or up) out of a and into b's side; or out of a's side and down into b
            if (bx0 > xa + 2 or bx1 < xa - 2) and (yb > ay1 + 4 or yb < ay0 - 4):
                p0 = (xa, ay1 + s0) if yb > a["y"] else (xa, ay0 - s0)
                p1 = (bx0 - s1, yb) if bx0 > xa else (bx1 + s1, yb)
                cands.append(([p0, (p0[0], p1[1]), p1], 1, off))
            if (by0 > ya + 2 or by1 < ya - 2) and (xb > ax1 + 4 or xb < ax0 - 4):
                p0 = (ax1 + s0, ya) if xb > a["x"] else (ax0 - s0, ya)
                p1 = (xb, by0 - s1) if by0 > ya else (xb, by1 + s1)
                cands.append(([p0, (p1[0], p0[1]), p1], 1, off))
    if not cands:                                            # overlapping boxes: a short straight stub
        return [(a["x"], a["y"]), (b["x"], b["y"])]

    def score(c):
        pts, corners, off = c
        first_v = abs(pts[1][0] - pts[0][0]) < .5
        bias = 0 if prefer is None or (prefer == "v") == first_v else .4
        length = sum(math.dist(p, q) for p, q in zip(pts, pts[1:]))
        return _poly_cost(pts, avoid) * 3 + _lines_cost(pts, lines) * 2 + corners * .45 + bias + off + length / 400
    return min(cands, key=score)[0]


def u_route(p0, p1, level, head_pad=0.0):
    """A U from p0 out to the horizontal line y=level and back to p1 (feedback under or over a row)."""
    return [p0, (p0[0], level), (p1[0], level), (p1[0], p1[1] + (head_pad if level > p1[1] else -head_pad))]


def bus(doc, src, dsts, spine, color=None, w=None, head=None, axis="h", dash=None, r=2.5):
    """One source to many targets (or, with src a list and dsts one point, many to one) along a spine:
    axis "h": the source runs across to x=spine, a vertical spine joins the targets' rows, and a branch runs
    across into each target. Returns svg."""
    st = doc.style
    col = color or st.muted
    w = w if w is not None else st.line
    m = f' marker-end="{doc.marker(head, col)}"' if head else ""
    paint = doc.line_paint(col, w, dash)
    out = []
    fan_in = isinstance(src, list)
    many = src if fan_in else dsts
    one = dsts if fan_in else src
    if axis == "h":
        ys = [p[1] for p in many] + [one[1]]
        out.append(f'<path d="M{f(spine)},{f(min(ys))} L{f(spine)},{f(max(ys))}" {paint}/>')
        if fan_in:
            for p in many:
                out.append(f'<path d="M{f(p[0])},{f(p[1])} L{f(spine)},{f(p[1])}" {paint}/>')
            out.append(f'<path d="M{f(spine)},{f(one[1])} L{f(one[0])},{f(one[1])}" {paint}{m}/>')
        else:
            out.append(f'<path d="M{f(one[0])},{f(one[1])} L{f(spine)},{f(one[1])}" {paint}/>')
            for p in many:
                out.append(f'<path d="M{f(spine)},{f(p[1])} L{f(p[0])},{f(p[1])}" {paint}{m}/>')
    else:
        xs = [p[0] for p in many] + [one[0]]
        out.append(f'<path d="M{f(min(xs))},{f(spine)} L{f(max(xs))},{f(spine)}" {paint}/>')
        if fan_in:
            for p in many:
                out.append(f'<path d="M{f(p[0])},{f(p[1])} L{f(p[0])},{f(spine)}" {paint}/>')
            out.append(f'<path d="M{f(one[0])},{f(spine)} L{f(one[0])},{f(one[1])}" {paint}{m}/>')
        else:
            out.append(f'<path d="M{f(one[0])},{f(one[1])} L{f(one[0])},{f(spine)}" {paint}/>')
            for p in many:
                out.append(f'<path d="M{f(p[0])},{f(spine)} L{f(p[0])},{f(p[1])}" {paint}{m}/>')
    del r
    return "".join(out)


def bracket(doc, x, y0, y1, side="left", tick=4.0, color=None, w=None):
    """A square bracket from y0 to y1 at x, its ticks pointing right (side="left") or left. Returns svg."""
    st = doc.style
    s = 1 if side == "left" else -1
    return (f'<path d="M{f(x + s * tick)},{f(y0)} L{f(x)},{f(y0)} L{f(x)},{f(y1)} L{f(x + s * tick)},{f(y1)}" '
            f'{doc.line_paint(color or st.muted, w if w is not None else st.line)}/>')


def hbracket(doc, x0, x1, y, below=True, tick=3.0, color=None, w=None):
    """A bracket under (below=True) or over a span x0..x1, its ticks pointing at the span. Returns svg."""
    st = doc.style
    s = -1 if below else 1
    return (f'<path d="M{f(x0)},{f(y + s * tick)} L{f(x0)},{f(y)} L{f(x1)},{f(y)} L{f(x1)},{f(y + s * tick)}" '
            f'{doc.line_paint(color or st.muted, w if w is not None else max(.5, st.line * .8))}/>')


def brace(doc, p0, p1, depth, color=None, w=None):
    """A curly brace along the span p0 to p1 (a horizontal or an upright span), its point depth away from the
    span (negative: on the other side). Returns (svg, the point's (x, y))."""
    st = doc.style
    (x0, y0), (x1, y1) = p0, p1
    d = depth / 2
    if abs(x1 - x0) >= abs(y1 - y0):
        xm, y = (x0 + x1) / 2, (y0 + y1) / 2
        q = min(abs(d), abs(x1 - x0) / 4) * (1 if x1 >= x0 else -1)
        path = (f"M{f(x0)},{f(y)} Q{f(x0)},{f(y + d)} {f(x0 + q)},{f(y + d)} L{f(xm - q)},{f(y + d)} "
                f"Q{f(xm)},{f(y + d)} {f(xm)},{f(y + 2 * d)} Q{f(xm)},{f(y + d)} {f(xm + q)},{f(y + d)} "
                f"L{f(x1 - q)},{f(y + d)} Q{f(x1)},{f(y + d)} {f(x1)},{f(y)}")
        tip = (xm, y + 2 * d)
    else:
        ym, x = (y0 + y1) / 2, (x0 + x1) / 2
        q = min(abs(d), abs(y1 - y0) / 4) * (1 if y1 >= y0 else -1)
        path = (f"M{f(x)},{f(y0)} Q{f(x + d)},{f(y0)} {f(x + d)},{f(y0 + q)} L{f(x + d)},{f(ym - q)} "
                f"Q{f(x + d)},{f(ym)} {f(x + 2 * d)},{f(ym)} Q{f(x + d)},{f(ym)} {f(x + d)},{f(ym + q)} "
                f"L{f(x + d)},{f(y1 - q)} Q{f(x + d)},{f(y1)} {f(x)},{f(y1)}")
        tip = (x + 2 * d, ym)
    return f'<path d="{path}" {doc.line_paint(color or st.ink, w if w is not None else st.line)}/>', tip


def callout_room(calls, size, max_w=None):
    """The width the labels of an element's call-outs need at its left and at its right (a label longer than
    max_w is set on two or more lines)."""
    room = [0.0, 0.0]
    for c in calls or []:
        k = 0 if (c.get("side") or ("right" if c["at"][0] >= .5 else "left")) == "left" else 1
        lines = wrap(c["label"], max_w, size) if max_w else [c["label"]]
        room[k] = max(room[k], max(measure(ln, size) for ln in lines) + size * 1.6)
    return room[0], room[1]


def callouts(doc, calls, cx, cy, gw, gh, eid, size=None, color=None, w=None, max_w=None, spread=0, avoid=(),
             glyph=None, pose=None):
    """Labels beside an element, each on a hairline leader from a small dot on the part it names. The labels of a
    side stand in the order of their parts, evenly apart, so no two leaders cross. spread: the least angle, in
    degrees, between two neighbouring leaders of a side (the labels then stand further apart and a little further
    out: airy call-outs round a small element). avoid: rects (x0, y0, x1, y1) no label may lie on (the element's
    own name, other labels); a label moves down its column past them. glyph, pose: the element and how it is
    drawn this time, so that a part that moves with the pose (a loop's tip) is found where it is."""
    st = doc.style
    if glyph and isinstance(pose, dict):
        calls = [dict(c, at=G.part_at(glyph, c.get("part"), pose) or c["at"]) if c.get("part") else c
                 for c in calls or []]
    size = size or st.font_size * .9
    color = color or st.ink
    w = w if w is not None else max(.35, st.line * .7)
    out = []
    sides = {"left": [], "right": []}
    for n, c in enumerate(calls or []):
        ax, ay = cx + (c["at"][0] - .5) * gw, cy + (c["at"][1] - .5) * gh
        sides[c.get("side") or ("right" if c["at"][0] >= .5 else "left")].append((ay, ax, n, c))
    for side, rows in sides.items():
        rows.sort()
        texts = ["\n".join(wrap(r[3]["label"], max_w, size)) if max_w else r[3]["label"] for r in rows]
        ys = [r[0] for r in rows]
        for i in range(1, len(ys)):                 # push apart, then centre the column back on its parts
            lines = (texts[i - 1].count("\n") + texts[i].count("\n")) / 2 + 1
            ys[i] = max(ys[i], ys[i - 1] + size * (1.2 * lines + .3))
        out_x = gw / 2 + size * (1.3 if not spread else 2.1)
        if spread and len(rows) > 1:                # neighbouring leaders at least `spread` degrees apart
            step = math.radians(min(max(spread, 0), 45))
            for i in range(1, len(ys)):
                d0, d1 = (abs(cx + (out_x if side == "right" else -out_x) - rows[j][1]) or 1 for j in (i - 1, i))
                prev = math.atan2(ys[i - 1] - rows[i - 1][0], d0)
                ys[i] = max(ys[i], rows[i][0] + d1 * math.tan(min(prev + step, 1.35)))
        if rows:
            shift = (sum(r[0] for r in rows) - sum(ys)) / len(rows)
            ys = [y + shift for y in ys]
        if avoid:                                   # clear of what is named: down the column, past it
            floor = -1e9
            for i, (r_, txt) in enumerate(zip(rows, texts)):
                th = size * 1.2 * (txt.count("\n") + 1)
                tw = max(measure(t_, size) for t_ in txt.split("\n"))
                x0 = cx + (out_x if side == "right" else -out_x - tw)
                ys[i] = max(ys[i], floor)
                for _ in range(6):
                    hit = [q for q in avoid if q[0] < x0 + tw and q[2] > x0 and q[1] < ys[i] + th / 2 + 1
                           and q[3] > ys[i] - th / 2 - 1]
                    if not hit:
                        break
                    ys[i] = max(q[3] for q in hit) + th / 2 + 1.5
                floor = ys[i] + th + size * .3
        for (ay, ax, n, c), ly, txt in zip(rows, ys, texts):
            lx = cx + out_x * (1 if side == "right" else -1)
            cid = f"{eid}-part{n + 1}"
            body = (f'<path d="M{f(ax)},{f(ay)} L{f(lx - (size * .3 if side == "right" else -size * .3))},{f(ly)}" '
                    f'{doc.line_paint(color, w)}/>'
                    f'<circle cx="{f(ax)}" cy="{f(ay)}" r="{f(max(.6, w * 1.5))}" fill="{color}"/>'
                    + doc.text(lx, ly, txt, size=size, color=color,
                               anchor="start" if side == "right" else "end", eid=f"lbl-{cid}"))
            out.append(f'<g id="{esc(cid)}" class="sc-el sc-callout" data-kind="callout" '
                       f'data-label="{esc(c["label"])}">{body}</g>')
    return "".join(out)


def block_arrow(doc, x0, x1, cy, h, label="", color=None, eid=None, size=None):
    """A block arrow from x0 to x1 centred on cy, h tall at the head: flat grey with a thin darker edge, its caption
    inside when it fits and above it when not (how Science joins the steps of a workflow)."""
    st = doc.style
    col = color or (S.mix(st.color("neutral"), st.bg, .35) if st.fill != "none" else st.bg)
    edge = S.darker(col, .28) if st.fill != "none" else st.ink
    t = h * .31                                       # half the shaft
    hl = min((x1 - x0) * .45, h * .62)
    bx = x1 - hl
    pts = [(x0, cy - t), (bx, cy - t), (bx, cy - h / 2), (x1, cy), (bx, cy + h / 2), (bx, cy + t), (x0, cy + t)]
    out = (f'<path d="M{" L".join(f"{f(x)},{f(y)}" for x, y in pts)} Z" fill="{col}" stroke="{edge}" '
           f'stroke-width="{f(max(.3, st.stroke * .7))}" stroke-linejoin="round"/>')
    if label:
        size = size or st.small_size
        if measure(label, size) <= (bx - x0) - 3 and size * 1.05 <= 2 * t:
            out += doc.text((x0 + bx) / 2 + 1, cy, label, size=size, color=S.text_on(col, st), eid=eid)
        else:
            out += doc.text((x0 + x1) / 2, cy - h / 2 - size * .55, label, size=size, color=st.muted, eid=eid)
    return out


def step_badge(doc, x, y, n, r=None, filled=False):
    """A step's number in a small circle (centre x, y); filled: white on a disc of the accent colour."""
    st = doc.style
    r = r or st.small_size * .72
    if filled and st.fill != "none":
        return (f'<circle cx="{f(x)}" cy="{f(y)}" r="{f(r * 1.1)}" fill="{S.darker(st.color("accent"), .1)}"/>'
                + doc.text(x, y, str(n), size=r * 1.4, weight="bold", color="#FFFFFF"))
    return (f'<circle cx="{f(x)}" cy="{f(y)}" r="{f(r)}" fill="{st.bg}" stroke="{st.ink}" '
            f'stroke-width="{f(max(.4, st.stroke * .8))}"/>'
            + doc.text(x, y, str(n), size=r * 1.3, color=st.ink))


def fit_glyph(name, box):
    """A glyph's (w, h) scaled to fit a square box, keeping its proportions: icons in one row share one size."""
    g = G.find(name) or G.GLYPHS["protein"]
    s = box / max(g.w, g.h)
    return g.w * s, g.h * s


def legend(doc, items, x, y, max_w):
    """A one-line key of the relation types used: [(type, label)], wrapping when needed. Returns (svg, height)."""
    st = doc.style
    from ..spec import RELATIONS
    out = []
    cx, cy, lh = x, y, st.small_size * 2
    for ty, lbl in items:
        line, head, _ = RELATIONS.get(ty, ("solid", "arrow", ""))
        hyp = ty == "hypothesis"
        w = 16 + measure(lbl, st.small_size) + 10
        if cx + w > x + max_w and cx > x:
            cx, cy = x, cy + lh
        col = st.color("inhibit") if head == "tbar" and st.key != "line" else st.color("activate")
        if hyp:
            col = st.color("activate")
            head = "arrow"
        dash = st.dash if (line == "dashed" or hyp) else None
        m = "" if head == "none" else f' marker-end="{doc.marker(head, col)}"'
        if head == "equil":
            out.append(_equil(doc, f"M{f(cx)},{f(cy)} L{f(cx + 12)},{f(cy)}", col, st.line, dash, (cx, cy), (1, 0),
                              (cx + 12, cy), (1, 0)))
        else:
            out.append(f'<path d="M{f(cx)},{f(cy)} L{f(cx + 12)},{f(cy)}" {doc.line_paint(col, st.line, dash)}{m}/>')
        out.append(doc.text(cx + 16, cy, lbl, size=st.small_size, anchor="start", color=st.muted))
        cx += w
    return f'<g id="key" class="sc-el sc-key" data-kind="key">{"".join(out)}</g>', cy - y + lh


def rel_key_items(relations):
    from ..spec import RELATIONS
    names = {"activates": "activates", "inhibits": "inhibits", "binds": "binds", "phosphorylates": "phosphorylates",
             "translocates": "translocates", "catalyzes": "catalyses", "converts": "is converted to",
             "secretes": "secretes", "expresses": "expresses", "recruits": "recruits", "degrades": "degrades",
             "associates": "associated", "cleaves": "cleaves", "ubiquitinates": "ubiquitinates",
             "reversible": "reversible"}
    seen, items = set(), []
    for r in relations:
        if r["type"] not in seen and r["type"] in RELATIONS:
            seen.add(r["type"])
            items.append((r["type"], names.get(r["type"], r["type"])))
    return items            # what is proposed has its own key, for the whole figure (render.py: seen / proposed)


def badge_row(doc, states, x, y, size=7.0):
    """Modification badges (P, Ub, Ac, Me) in a row starting at (x, y)."""
    out = []
    for i, s in enumerate(states):
        if s in ("active", "inactive"):
            continue
        out.append(G.draw(doc, s, x + i * (size * .9), y, size, size, cls="sc-badge"))
    return "".join(out)


def pack_1d(desired, widths, gap, lo, hi):
    """Positions as close to the desired centres as possible, in the same order, at least gap apart, within
    [lo, hi] when they fit."""
    n = len(desired)
    if not n:
        return []
    order = sorted(range(n), key=lambda i: desired[i])
    pos = [0.0] * n
    prev_r = -1e9
    for i in order:
        c = max(desired[i], prev_r + gap + widths[i] / 2)
        pos[i] = c
        prev_r = c + widths[i] / 2
    # shift back to the desired mean, then into the bounds
    shift = (sum(desired) - sum(pos)) / n
    pos = [p + shift for p in pos]
    left = min(pos[i] - widths[i] / 2 for i in range(n))
    right = max(pos[i] + widths[i] / 2 for i in range(n))
    if right - left <= hi - lo:
        if left < lo:
            pos = [p + lo - left for p in pos]
        elif right > hi:
            pos = [p - (right - hi) for p in pos]
    else:   # does not fit: squeeze evenly
        k = (hi - lo) / (right - left)
        pos = [lo + (p - left) * k for p in pos]
    return pos


def seen_key(doc, x_right, cy, size=None, labels=("seen", "proposed"), eid="seen-key", anchor="end"):
    """The key every Claude Conjectures figure carries: a solid box for what was seen and a dashed one for what is
    proposed, drawn the way the figure draws them. Ends at x_right (or starts there with anchor "start").
    Returns (svg, width)."""
    st = doc.style
    size = size or st.small_size
    bw, bh = size * 1.5, size * 0.95
    w1, w2 = measure(labels[0], size), measure(labels[1], size)
    total = bw + size * .45 + w1 + size * 1.1 + bw + size * .45 + w2
    x = x_right - total if anchor == "end" else x_right
    edge = st.edge or st.ink
    sw = max(st.stroke, .5)
    rx = min(st.radius, bh / 3)
    out = [f'<rect x="{f(x)}" y="{f(cy - bh / 2)}" width="{f(bw)}" height="{f(bh)}" rx="{f(rx)}" fill="none" '
           f'stroke="{edge}" stroke-width="{f(sw)}"/>',
           doc.text(x + bw + size * .45, cy, labels[0], size=size, anchor="start", color=st.muted, eid=f"{eid}-seen")]
    x2 = x + bw + size * .45 + w1 + size * 1.1
    out.append(f'<rect x="{f(x2)}" y="{f(cy - bh / 2)}" width="{f(bw)}" height="{f(bh)}" rx="{f(rx)}" fill="none" '
               f'stroke="{edge}" stroke-width="{f(sw * st.proposed_stroke)}" stroke-dasharray="{st.dash}"/>')
    out.append(doc.text(x2 + bw + size * .45, cy, labels[1], size=size, anchor="start", color=st.muted,
                        eid=f"{eid}-proposed"))
    doc.box(eid, x, cy - bh / 2, total, bh, kind="key", label=f"{labels[0]} / {labels[1]}")
    return f'<g id="{esc(eid)}" class="sc-el sc-key sc-seen-key" data-kind="key">{"".join(out)}</g>', total


def embed(doc, sub_spec, x, y, w, prefix, layer="items", max_h=None):
    """Another schematic (a model, a map, a concept ...) laid out w wide and drawn at (x, y) inside this one, at
    the same type size, its element ids prefixed so they stay unique. Shrunk to max_h when it is taller.
    Returns the height it takes."""
    from ..spec import normalize
    from . import concept, experiment, model, sequence
    sub, _ = normalize(dict(sub_spec, style=doc.style.key if doc.style.key in S.STYLES else None))
    mods = {"model": model, "sequence": sequence, "experiment": experiment, "concept": concept}
    L = mods.get(sub["kind"])
    if L is None:
        doc.add(layer, doc.text(x + w / 2, y + 10, f"a {sub['kind']} cannot be drawn inside another figure",
                                color=doc.style.color("inhibit")))
        return 20
    if sub["kind"] == "model" and "legend" not in sub_spec:
        sub["legend"] = False
    sd = Doc(doc.style, w, w * .5)
    sd.defs = doc.defs
    sd._n = doc._n + 1000
    try:
        L.layout(sd, sub, w)
    except Exception as e:      # a figure that cannot be drawn: say so in its place
        doc.add(layer, doc.text(x + w / 2, y + 10, f"{sub['kind']}: {e}", color=doc.style.color("inhibit")))
        return 20
    doc._n = sd._n
    s = min(1.0, max_h / sd.h) if max_h and sd.h > 0 else 1.0
    ox = x + (w - w * s) / 2
    pre = f"{prefix}--"
    inner = "".join(svg for _key, _lab, items in sd.layers for svg in items)
    inner = re.sub(r'(\sid=")', r"\1" + pre, inner)
    inner = re.sub(r'(\sdata-(?:from|to)=")', r"\1" + pre, inner)
    doc.add(layer, f'<g id="{esc(prefix)}-figure" class="sc-el sc-embedded" data-kind="{sub["kind"]}" '
                   f'transform="translate({f(ox)} {f(y)}) scale({f(s)})">{inner}</g>')
    for (eid, tx, ty, tw, th, ts) in sd.texts:
        doc.texts.append((pre + eid if eid else "", ox + tx * s, y + ty * s, tw * s, th * s, ts * s))
    for eid, b in sd.boxes.items():
        doc.box(pre + eid, ox + b["x"] * s, y + b["y"] * s, b["w"] * s, b["h"] * s,
                **{k: v for k, v in b.items() if k not in ("x", "y", "w", "h")})
    return sd.h * s
