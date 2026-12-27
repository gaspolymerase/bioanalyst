"""What the layouts share: overrides (hand moves and relabels), labels, relation arrows and the key."""

import math

from .. import glyphs as G
from .. import styles as S
from ..svg import curve_path, esc, f, measure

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


def relation(doc, r, a, b, reltypes, bend=None, eid=None, label=None, route=None):
    """An arrow from box a to box b ({x, y, w, h} centred), drawn in the relation's line and head."""
    st = doc.style
    line, head, _ = reltypes.get(r["type"], ("solid", "arrow", ""))
    col = st.color("inhibit") if head == "tbar" and st.key not in ("line",) else st.color("activate")
    if r.get("color"):
        col = S.resolve_color(r["color"], st, "activate")
    dash = st.dash if (line == "dashed" or r.get("hypothesis")) else None
    if route is not None:
        p0, p1, d0, d1 = route
    else:
        p0 = clip_to_box(a["x"], a["y"], a["w"], a["h"], b["x"], b["y"])
        p1 = clip_to_box(b["x"], b["y"], b["w"], b["h"], a["x"], a["y"], pad=2.5 if head != "none" else 1.5)
        d0 = d1 = None
    bnd = st.curve if bend is None else bend
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    L = math.hypot(dx, dy) or 1
    if d0 is None:
        # bow sideways: a curve offset perpendicular to the chord, the same way for every relation
        nx, ny = -dy / L, dx / L
        off = bnd * min(L * .32, 28)
        mx, my = (p0[0] + p1[0]) / 2 + nx * off, (p0[1] + p1[1]) / 2 + ny * off
        d = f"M{f(p0[0])},{f(p0[1])} Q{f(mx)},{f(my)} {f(p1[0])},{f(p1[1])}"
        mid = (0.25 * p0[0] + 0.5 * mx + 0.25 * p1[0], 0.25 * p0[1] + 0.5 * my + 0.25 * p1[1])
    else:
        d = curve_path(p0, p1, bnd + .25, d0, d1)
        mid = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
    m = "" if head == "none" else f' marker-end="{doc.marker(head, col)}"'
    w = st.line * (1.0 if not r.get("hypothesis") else .9)
    out = [f'<path d="{d}" {doc.line_paint(col, w, dash)}{m}/>']
    if r.get("hypothesis"):
        out.append(G.draw(doc, "question", mid[0], mid[1], 8, 8, color=st.color("accent")))
    lbl = label if label is not None else r.get("label")
    if lbl:
        ly = mid[1] - (8 if r.get("hypothesis") else 4)
        out.append(doc.text(mid[0] + 2, ly, lbl, size=st.small_size, anchor="start", color=st.muted,
                            italic=True, cls="sc-rel-label"))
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
