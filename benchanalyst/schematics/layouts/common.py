"""What the layouts share: overrides (hand moves and relabels), labels, relation arrows and the key."""

import math

from .. import glyphs as G
from .. import styles as S
from ..svg import esc, f, measure

MARGIN = 6.0           # pt around the figure


class Ctx:
    """A layout's view of the spec: the overrides and the style."""

    def __init__(self, doc, spec):
        self.doc = doc
        self.spec = spec
        self.st = doc.style
        self.ov = spec.get("overrides") or {}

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
            return max(.2, min(5.0, float(self.o(eid).get("scale") or 1)))
        except (TypeError, ValueError):
            return 1.0

    def case(self, text):
        if self.st.case == "upper":
            return text.upper()
        return text


def glyph_size(name, k=1.0):
    g = G.find(name) or G.GLYPHS["protein"]
    return g.w * k, g.h * k


GENE_GLYPHS = {"dna", "chromosome", "nucleosome", "plasmid", "mrna", "rna"}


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


def relation(doc, r, a, b, reltypes, bend=None, eid=None, label=None, route=None, ends=None, avoid=None):
    """An arrow from box a to box b ({x, y, w, h} centred), drawn in the relation's line and head. route is
    (p0, p1, d0, d1) for a cubic, or ("arc", p0, p1, depth) for a loop out to one side and back; ends replaces
    the clipped end points of the plain bow. avoid: rects (x0, y0, x1, y1) of other elements and labels: a plain
    bow takes the side that crosses fewest of them, and the relation's label the place along it that overlaps
    least."""
    st = doc.style
    line, head, _ = reltypes.get(r["type"], ("solid", "arrow", ""))
    col = st.color("inhibit") if head == "tbar" and st.key not in ("line",) else st.color("activate")
    if r.get("color"):
        col = S.resolve_color(r["color"], st, "activate")
    dash = st.dash if (line == "dashed" or r.get("hypothesis")) else None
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
    m = "" if head == "none" else f' marker-end="{doc.marker(head, col)}"'
    w = st.line * (1.0 if not r.get("hypothesis") else .9)
    out = [f'<path d="{d}" {doc.line_paint(col, w, dash)}{m}/>']
    if r.get("hypothesis"):
        out.append(G.draw(doc, "question", mid[0], mid[1], 8, 8, color=st.color("accent")))
    lbl = label if label is not None else r.get("label")
    if lbl:
        across = abs(p1[0] - p0[0]) >= abs(p1[1] - p0[1])
        below = arc is not None and arc > 0
        tw, th = measure(lbl, st.small_size), st.small_size * 1.2
        gap = 8 if r.get("hypothesis") else 4

        def place(t):
            x, y = pt(t)
            if across:       # a horizontal-ish line: the label centred over it (under a loop that dips below)
                ly = y + (st.small_size + 3 if below else -gap)
                return (x, ly, "middle"), (x - tw / 2, ly - th / 2, x + tw / 2, ly + th / 2)
            return (x + gap, y, "start"), (x + gap, y - th / 2, x + gap + tw, y + th / 2)
        spots = [place(t) for t in (.5, .4, .6, .3, .7)]
        if avoid:
            spots.sort(key=lambda sp: sum(_overlap(sp[1], q) for q in avoid))   # stable: the middle when clear
        (lx, ly, anc), _ = spots[0]
        out.append(doc.text(lx, ly, lbl, size=st.small_size, anchor=anc, color=st.muted, italic=True,
                            cls="sc-rel-label"))
    ida = f' id="{esc(eid)}"' if eid else ""
    return (f'<g{ida} class="sc-el sc-relation" data-kind="relation" data-type="{r["type"]}" '
            f'data-from="{esc(r.get("from", ""))}" data-to="{esc(r.get("to", ""))}">{"".join(out)}</g>')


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
        out.append(f'<path d="M{f(cx)},{f(cy)} L{f(cx + 12)},{f(cy)}" {doc.line_paint(col, st.line, dash)}{m}/>')
        out.append(doc.text(cx + 16, cy, lbl, size=st.small_size, anchor="start", color=st.muted))
        cx += w
    return f'<g id="key" class="sc-el sc-key" data-kind="key">{"".join(out)}</g>', cy - y + lh


def rel_key_items(relations):
    from ..spec import RELATIONS
    names = {"activates": "activates", "inhibits": "inhibits", "binds": "binds", "phosphorylates": "phosphorylates",
             "translocates": "translocates", "catalyzes": "catalyses", "converts": "is converted to",
             "secretes": "secretes", "expresses": "expresses", "recruits": "recruits", "degrades": "degrades",
             "associates": "associated", "cleaves": "cleaves", "ubiquitinates": "ubiquitinates"}
    seen, items = set(), []
    for r in relations:
        if r["type"] not in seen and r["type"] in RELATIONS:
            seen.add(r["type"])
            items.append((r["type"], names.get(r["type"], r["type"])))
    if any(r.get("hypothesis") for r in relations):
        items.append(("hypothesis", "hypothesised"))
    return items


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
