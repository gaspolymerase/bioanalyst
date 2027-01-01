"""Graphical abstracts: the square first-page working model of a Cell paper, drawn as panels on a square page.

Drawn as Cell's graphical abstracts draw it (docs/SCHEMATICS-DESIGN-STUDY.md, the graphical-abstract section,
measured on Cell papers open in PMC): a square; about half of it left white, the rest pale tinted panels; two to four
saturated accents, used sparingly (red against blue most often); text far larger than in a figure (labels about a
fortieth of the width, headers a thirtieth); one of a few arrangements:

    bands      conditions stacked as full-width bands, a bold title top left, each a chain left to right
               (Cell PMC8525514, PMC8733787)
    compare    two conditions side by side under coloured header bars, a table of outcomes under them with the
               measure in the middle and an up / down / cross / +++ at each side (PMC8825346, PMC8808747, PMC8786603)
    flow       panels read in order with broad block arrows between them (PMC8784649, PMC8603072, PMC8809250)
    zoom       a context (organism, organ) on top and an enlarged detail below, joined by a callout from the part
               it enlarges (PMC8896887, PMC8808699)
    timeline   stages over a long arrow that darkens toward the end, its start and end named under it
               (PMC8786632, PMC8808699)
    hub        one subject in the middle and what was measured round it in round tinted badges (PMC8786632)

and, in any of them: a headline banner across the top (PMC8809250, PMC8896887), numbered steps in red circles
(PMC8598942), a blocked step crossed by a red no-entry sign (PMC8525514), counts drawn as rows of pictograms with the
affected ones in colour (PMC8733787, PMC8810349), a key in a rounded strip at the bottom (PMC8639396, PMC8769922) and
the take-home message in a band (PMC8825346).

    panels   [{id, title, color, items: [{id, glyph, label, sub, count, highlight, mark, step, color}], arrows,
               model, note, step}]
    links    [{from, to, type, label, blocked, hypothesis}] between items (thin arrows) or panels (block arrows)
    compare  [{label, values: [left, right]}]          timeline {start, end, label}
    zoom     {from: item, to: panel}                    legend   true | [{glyph, label}]
    headline the banner                                 takeaway the message band
"""

import math
import random
import re
import zlib

from .. import glyphs as G
from .. import styles as S
from ..spec import RELATIONS
from ..svg import Doc, esc, f, measure, wrap
from .common import (Ctx, _overlap, callout_room, callouts, clip_to_box, elbow, poly_at, poly_path, relation,
                     seg_rect)

PANEL_ROLES = ("accent_2", "accent", "cell_3", "highlight", "kinase", "tissue")
MARKS = {"up": ("up", "enzyme"), "down": ("down", "inhibit"), "up2": ("up", "enzyme"), "down2": ("down", "inhibit"),
         "x": ("knockout", "inhibit"),
         "check": ("check", "enzyme"), "block": ("blocked", "inhibit"), "?": ("question", "accent")}
# long drawings that carry small words: sized up so the words can be read
WIDE = {"gene_states"}
DETAILED = {"epithelium_section": 1.9}      # drawings with small parts inside: drawn that much larger than an icon
SMALL = {"ligand", "ion", "cytokine", "small_molecule", "drug", "peptide", "phospho", "ubiquitin", "acetyl", "methyl",
         "glyco", "vesicle", "exosome", "lipid", "up", "down", "check", "knockout", "question", "blocked"}



def _on_bar(bar, st):
    """White on a title bar, or the page's own dark where the bar is light (a dark page's luminous colours)."""
    return "#FFFFFF" if S.contrast("#FFFFFF", bar) >= S.contrast(st.bg, bar) else st.bg

class _K:
    """The page's type and spacing, scaled to its width (140 mm, Cell's square, is k = 1)."""

    def __init__(self, st, W):
        k = W / 397.0
        self.k = k
        self.m = 10 * k                               # page margin
        self.gap = 9 * k                              # between panels
        self.pad = 7 * k                              # inside a panel
        self.head = max(st.title_size, 10.5) * k      # panel titles and header bars
        self.lab = max(st.font_size, 8.5) * k         # item labels
        self.sub = max(st.small_size, 7.2) * k        # sub-labels, link labels, the key
        self.big = max(st.title_size, 12.5) * k       # the headline
        self.line = max(st.line, 1.0) * k
        if st.card != "tint":       # Nature and Science: the journal's own sizes, one hairline, no display type
            kt = max(1.0, min(k, 1.3))                # print sizes do not shrink with the page
            self.head, self.lab, self.sub = st.font_size * 1.08 * kt, st.font_size * kt, st.small_size * kt
            self.big = st.title_size * 1.1 * kt
            self.line = st.line * 1.15 * kt
            if st.card == "plain":                    # Nature sets a figure's second lines at the label size,
                self.sub = self.lab * .96             # and its heading barely larger
                self.big = self.lab * 1.12
        self.r = max(st.radius, 4) * k
        self.flow = 16 * k                            # the gap a block arrow between two panels sits in
        self._loose = (self.m, self.gap, self.pad, self.flow)
        self.tight = 1.0

    def tighten(self, t):
        """Margins, gaps and paddings at t of their size (the block-arrow gap at no less than .7): what gives
        way first when a square page is too small for its content."""
        m, gap, pad, flow = self._loose
        self.m, self.gap, self.pad, self.flow, self.tight = m * t, gap * t, pad * t, flow * max(.7, t), t


def layout(doc, spec, W):
    ctx = Ctx(doc, spec)
    st = doc.style
    K = _K(st, W * (getattr(doc, "scale", 1) or 1))    # size.scale enlarges type and glyphs, not the page
    if spec.get("compact"):              # a close-set page: margins, gaps and paddings at half their size
        K.tighten(.5)
    size = spec.get("size") or {}
    H = float(size.get("h_mm") or 0) * 72 / 25.4 or (W if (size.get("preset") in (None, "abstract")) else W * .75)
    doc.flat = True if st.fill == "gradient" and st.key not in ("soft3d", "cell", "dark") else doc.flat
    panels = [p for p in spec["panels"] if not ctx.hidden(p["id"])]
    for i, p in enumerate(panels):
        p["_role"] = PANEL_ROLES[i % len(PANEL_ROLES)]
        p["items"] = [it for it in p["items"] if not ctx.hidden(it["id"])]
    doc.layer("ground")
    A = _Abstract(ctx, K, spec, panels, W, H)
    if st.card != "tint" and not size.get("h_mm") and size.get("preset") != "abstract":
        need = A.need_height()         # a panel in a paper's figure is as tall as its content, not a square
        if need:
            # (bands stacked in one column may run taller than wide: a round scene over a strip)
            A.H = H = min(W * (1.5 if spec.get("arrangement") == "bands" else 1.1), max(need, W * .22))
    elif not size.get("h_mm") and spec.get("arrangement") in ("flow", "bands") and _c7_page_grows(spec, panels):
        # a square page whose scenes (or enlarged subjects) ask for more height than it has: the page grows a
        # little taller, the drawings are not shrunk
        need = A.need_height()
        if need and need > H:
            for t in (.85, .7, .55) if not spec.get("compact") else ():
                K.tighten(t)               # margins, gaps and paddings give way before the page grows
                need = A.need_height()
                if need <= H:
                    break
            # then the rows give a fifth of what they asked for; only past that does the page grow, and no
            # further than it must
            if need * .8 > H:
                A.H = H = min(need * .8, W * 1.18)
    A.draw()
    doc.h = max(H, A.bottom + K.m)
    ground = spec.get("ground") if spec.get("ground") is not None else st.ground
    if ground and st.fill != "none" and not ctx.hidden("ground"):
        # Cell's abstracts sit on one flat pale tint with a thin grey keyline round the square
        col = S.resolve_color(ground, st, "cell") if ground is not True else st.ground or A.tint(st.color("cell"))
        doc.add("ground", f'<rect id="ground" class="sc-el sc-ground" data-kind="ground" x="{f(K.line * .4)}" '
                          f'y="{f(K.line * .4)}" width="{f(W - K.line * .8)}" height="{f(doc.h - K.line * .8)}" '
                          f'fill="{col}" stroke="{st.rule}" stroke-width="{f(K.line * .8)}"/>')


class _Abstract:
    def __init__(self, ctx, K, spec, panels, W, H):
        self.ctx, self.K, self.spec, self.panels, self.W, self.H = ctx, K, spec, panels, W, H
        self.doc, self.st = ctx.doc, ctx.st
        self.items = {}               # item id -> {cx, cy, w, h, panel}
        self.rects = {}               # panel id -> (x, y, w, h)
        self.bottom = H
        self.glyph_max = 60 * K.k
        self.strip = spec.get("strip") if spec.get("strip") and not ctx.hidden(spec["strip"]["id"]) else None
        if self.strip:
            self.strip["_role"] = "neutral"
            self.strip["items"] = [it for it in self.strip["items"] if not ctx.hidden(it["id"])]

    def need_height(self):
        """The height the content asks for, for the arrangements whose panels say how tall they want to be."""
        K, spec, ps = self.K, self.spec, self.panels
        n = len(ps)
        if not n:
            return None
        kw_ = self._sc_key_w()
        w = self.W - 2 * K.m - (kw_ + K.gap if kw_ else 0)     # (a key set as a column at the right takes its width)
        arr = spec.get("arrangement") or "flow"
        if arr == "bands":
            body = sum(self._row_need(p, w) for p in ps) + K.gap * (n - 1)
        elif arr == "flow":
            cols = n if n <= 3 else 2 if n == 4 else 3
            if spec.get("per_row"):
                cols = max(1, min(n, int(spec["per_row"])))
            fg_ = _c7_flow_gap(self)
            cw = (w - fg_ * (cols - 1)) / cols
            rows = [ps[i:i + cols] for i in range(0, n, cols)]
            body = sum(max(self._row_need(p, cw) for p in row) for row in rows) + fg_ * (len(rows) - 1)
        elif arr in ("compare", "timeline"):
            cw = (w - K.gap * (n - 1)) / n
            body = max(self._row_need(p, cw) for p in ps)
            rows = [r for r in spec.get("compare") or [] if r.get("label")]
            body += (K.lab * 2.3 * sum(_row_units(rows)) + K.pad + K.gap) if rows and arr == "compare" else 0
            body += (40 * K.k if spec.get("timeline") or not spec.get("tracks") else 3 * K.k) \
                if arr == "timeline" else 0
            body += self._tracks_h(spec.get("tracks") or []) if arr == "timeline" else 0
        elif arr == "grid":
            body = self._grid_need(w)
        elif arr == "zoom" and n > 1 and any(p.get("model") and not p["items"] for p in ps[1:]):
            # a detail panel that holds a model is as tall as the model at this type size: the page grows for it
            t = max(self._embed_h(p, w - 2 * K.pad) or 0 for p in ps[1:] if p.get("model") and not p["items"])
            t += K.head * 1.9 + 2 * K.pad + 22 * K.k
            body = max(self._row_need(ps[0], w) + t, t / .64, self.H - 2 * K.m)
        elif arr == "zoom" and n > 1 and any(p.get("diagram") for p in ps[1:]):
            # a detail drawn as a diagram is as tall as its own shape asks at this width
            t = max(_free_need(self, p, w - 2 * K.pad) for p in ps[1:] if p.get("diagram"))
            t += (K.head * 1.9 if any(p["title"] for p in ps[1:]) else 0) + 2 * K.pad + 22 * K.k
            body = self._zoom_top(ps[0], w, None) + t
        else:
            return None
        head = 0
        w = self.W - 2 * K.m
        if kw_:
            body = max(body, len(self._sc_key_entries()) * K.sub * (1.45 if spec.get("compact") else 2.0) + K.pad)
        if spec.get("headline") and not self.ctx.hidden("headline"):
            head = len(_balanced(spec["headline"], w - 4 * K.pad, K.big, True)) * K.big * 1.22 + K.gap
        if self.strip:
            ell_ = spec.get("strip_style") == "ellipse"
            head += self._row_need(self.strip, w * (.8 if ell_ else 1)) * (1.12 if ell_ else 1) + K.gap
        tail = (self._takeaway_h(w) + K.gap) if spec.get("takeaway") and not self.ctx.hidden("takeaway") else 0
        if spec.get("under") and not self.ctx.hidden(spec["under"]["id"]):
            tail += (self._embed_h(spec["under"], w) or 40 * K.k) + K.gap - _f8_lift(self, spec["under"], w)
        tail += (K.sub * 2.6 + K.gap) if spec.get("legend") and spec.get("legend_place") not in (
            "inside", "right") else 0
        return 2 * K.m + head + body + tail

    # ------------------------------------------------------------------ colours
    def pcol(self, p):
        return self.ctx.color(p["id"], p.get("color"), p["_role"])

    def tint(self, col, t=.87):
        """A pale panel colour: the role colour, a little greyed, mixed toward the page until it is as light as
        Cell's panel tints (measured: #E8ECF7, #F2DFDC, #EFF3E3, #EEF0CD, #E7D1E2), however light or dark the
        colour started."""
        st = self.st
        if st.fill == "none":
            return st.bg
        base = S.mix(col, "#9A9A9A", .15)
        target = .80 + (t - .87) * 1.2
        if st.dark:
            return S.mix(base, st.bg, .78)
        lo, hi = 0.0, 1.0
        for _ in range(18):
            mid = (lo + hi) / 2
            if S.luminance(S.mix(base, st.bg, mid)) < target:
                lo = mid
            else:
                hi = mid
        out = S.mix(base, st.bg, hi)
        for _ in range(8):                 # no more colour than Cell's tints carry (channel spread <= 30 of 255)
            r, g, b = S.rgb(out)
            if max(r, g, b) - min(r, g, b) <= 30:
                break
            out = S.mix(out, st.bg, .25)
        return out

    def edge(self, col):
        st = self.st
        if st.fill == "none":
            return st.ink
        return S.mix(S.darker(self.tint(col), .28), self.tint(col), .2)

    def deep(self, col):
        """A colour dark enough for text on white and on its own tint."""
        st = self.st
        if st.fill == "none":
            return st.ink
        dark = S.luminance(st.bg) < .4          # on a dark page the text goes lighter, not darker
        step = S.lighter if dark else S.darker
        c = step(col, .25)
        for _ in range(6):
            if min(S.contrast(c, self.tint(col)), S.contrast(c, S.mix(st.rule, st.bg, .45))) >= 4.5:
                break
            c = step(c, .2)
        return c

    # ------------------------------------------------------------------ the page
    def draw(self):
        K, spec = self.K, self.spec
        for key in ("callout", "panels", "timeline", "table", "links", "items", "marks", "headline", "takeaway",
                    "legend"):
            self.doc.layer(key)
        x0, x1 = K.m, self.W - K.m
        y0, y1 = K.m, self.H - K.m
        if spec.get("headline") and not self.ctx.hidden("headline"):
            y0 = self._headline(x0, x1, y0) + K.gap
        strip = self.strip
        if strip:                         # the mechanism, across the full width above the arrangement
            ss = spec.get("strip_style") or "card"
            sh = self._row_need(strip, (x1 - x0) * (.8 if ss == "ellipse" else 1)) * (1.12 if ss == "ellipse" else 1)
            self._panel(strip, x0, y0, x1 - x0, sh, orient="row", header="inline", plain=ss == "none",
                        shape="ellipse" if ss == "ellipse" else None)
            y0 += sh + K.gap
        # the bottom strips, measured first, drawn last
        tail = []
        under = spec.get("under") if spec.get("under") and not self.ctx.hidden(spec["under"]["id"]) else None
        if under:                         # one map shared by all the panels, across the full width under them
            lift = _f8_lift(self, under, x1 - x0)   # (a map raised to stand close under the panels)
            tail.append(("under", (self._embed_h(under, x1 - x0) or 40 * K.k) - lift))
        if spec.get("takeaway") and not self.ctx.hidden("takeaway"):
            tail.append(("takeaway", self._takeaway_h(x1 - x0)))
        legend = self._legend_items()
        kw_ = self._sc_key_w()
        if legend and not self.ctx.hidden("legend") and spec.get("legend_place") not in ("inside", "right"):
            tail.append(("legend", self._legend_h(legend, x1 - x0)))
        yb = y1 - sum(h for _, h in tail) - K.gap * len(tail)
        arr = spec.get("arrangement") or "flow"
        if not self.panels:
            yb = y0
        else:
            getattr(self, "_" + arr, self._flow)(x0, y0, x1 - (kw_ + K.gap if kw_ else 0), yb)
            if kw_:                       # the key as a column at the right of the panels
                self._sc_key_column(x1 - kw_, y0, kw_, yb - y0)
            if (spec.get("panel_style") or "tint") == "rules":
                self._rules()
        y = yb + K.gap
        for name, h in tail:
            if name == "under":
                self._embed(under, x0, y - lift, x1 - x0, h + lift)
            elif name == "takeaway":
                self._takeaway(x0, x1, y, h)
            else:
                self._legend(legend, x0, x1, y, h)
            y += h + K.gap
        self.bottom = y - K.gap

    def _headline(self, x0, x1, y):
        K, st = self.K, self.st
        txt = self.ctx.label("headline", self.spec["headline"])
        col = self.ctx.color("headline", self.spec.get("headline_color"), "accent_2")
        if self.spec.get("headline_chain") and "label" not in self.ctx.o("headline"):
            return self._headline_chain(x0, x1, y)
        lines = _balanced(txt, x1 - x0 - 4 * K.pad, K.big, True)
        if self.spec.get("headline_align") or self.spec.get("headline_figure"):
            return _f8_headline(self, x0, x1, y, txt)      # ranged left or right, or with a drawing in the line
        if self.spec.get("headline_style") != "banner" or st.card != "tint":
            # a bold line of text, the commoner way in Cell (in Nature: a regular line)
            if st.card == "plain":
                lines = _balanced(txt, x1 - x0 - 4 * K.pad, K.big, False)
            under = self.spec.get("headline_style") == "underline"     # a regular line over a thin rule
            if under:
                lines = _balanced(txt, x1 - x0 - 4 * K.pad, K.big, False)
            h = len(lines) * K.big * 1.22
            body = self.doc.text((x0 + x1) / 2, y + h / 2, "\n".join(lines), size=K.big,
                                 weight="bold" if st.card != "plain" and not under else None,
                                 color=st.ink, eid="headline-text", lh=1.22)
            if under:
                body += _c8_underline(self, (x0 + x1) / 2, y + h, lines, x1 - x0)
                h += K.big * .2
            self.doc.add("headline", f'<g id="headline" class="sc-el sc-headline" data-kind="headline" '
                                     f'data-label="{esc(txt)}">{body}</g>')
            self.doc.box("headline", x0, y, x1 - x0, h, kind="headline", label=txt)
            return y + h
        h = len(lines) * K.big * 1.22 + 2 * K.pad * .8
        fill = self.tint(col, .8)
        edge = S.mix(col, st.bg, .35) if st.fill != "none" else st.ink
        body = (f'<rect x="{f(x0)}" y="{f(y)}" width="{f(x1 - x0)}" height="{f(h)}" rx="{f(K.r * .6)}" fill="{fill}" '
                f'stroke="{edge}" stroke-width="{f(K.line * .8)}"/>'
                + self.doc.text((x0 + x1) / 2, y + h / 2, "\n".join(lines), size=K.big, weight="bold",
                                color=self.deep(col) if st.fill != "none" else st.ink, eid="headline-text", lh=1.22))
        self.doc.add("headline", f'<g id="headline" class="sc-el sc-headline" data-kind="headline" '
                                 f'data-label="{esc(txt)}">{body}</g>')
        self.doc.box("headline", x0, y, x1 - x0, h, kind="headline", label=txt)
        return y + h

    def _headline_chain(self, x0, x1, y):
        """The headline as a causal chain across the top: terms in bold, an up or down mark before a term that
        changes, thin arrows between them (Cell PMC9596383). The type shrinks, then terms wrap, to fit one row."""
        K, st, doc = self.K, self.st, self.doc
        terms = self.spec["headline_chain"]
        n = len(terms)
        avail = x1 - x0 - 2 * K.pad
        best = None
        thin = self.spec.get("headline_marks") == "thin"      # plain thin up / down arrows, not block marks
        for size in [K.big * t for t in (1, .92, .84, .76, .7)] + [max(K.lab, K.big * .62)]:
            aw = max(10 * K.k, size * 1.5)                      # an arrow and its gaps
            mw = [(size * .5 if thin and t["mark"] in ("up", "down") else _mark_w(t["mark"], size * 1.05))
                  + size * .22 if t["mark"] else 0 for t in terms]
            room = avail - aw * (n - 1) - sum(mw)
            one = [measure(t["text"], size, True) for t in terms]
            if sum(one) <= room:
                best = (size, aw, mw, [[t["text"]] for t in terms], one)
                break
            # wrap the longest terms first: give each its share of the room, by length
            share = [room * o / sum(one) for o in one]
            wr = [wrap(t["text"], max(sh, size * 3), size, True) for t, sh in zip(terms, share)]
            ws = [max(measure(ln, size, True) for ln in w_) for w_ in wr]
            if max(len(w_) for w_ in wr) <= 2 and sum(ws) <= room:
                best = (size, aw, mw, wr, ws)
                break
        if best is None:                 # still too wide: three lines a term, then smaller type, never off the page
            wr = [wrap(t["text"], max([sh, size * 3] + [measure(w_, size, True) for w_ in t["text"].split()]),
                       size, True) for t, sh in zip(terms, share)]          # (no word of a term is cut)
            ws = [max(measure(ln, size, True) for ln in w_) for w_ in wr]
            over = (sum(ws) + sum(mw) + aw * (n - 1)) / max(avail, 1)
            if over > 1:
                size, aw = size / over, aw / over
                mw = [m_ / over for m_ in mw]
                ws = [w_ / over for w_ in ws]
            best = (size, aw, mw, wr, ws)
        size, aw, mw, lines, ws = best
        nl = max(len(l_) for l_ in lines)
        h = nl * size * 1.2
        cy = y + h / 2
        tot = sum(ws) + sum(mw) + aw * (n - 1)
        x = (x0 + x1) / 2 - tot / 2
        col = st.ink
        body = ""
        deep = 0.0                       # (how far a drawing under a term reaches below the row of words)
        for i, t in enumerate(terms):
            if t["mark"] and thin and t["mark"] in ("up", "down"):
                body += _c8_thin_mark(self, t["mark"], x + size * .25, cy, max(size * 1.5, h * .8), col)
                x += mw[i]
            elif t["mark"]:
                body += _mark_svg(doc, t["mark"], x, cy, size * 1.05, col, anchor="start")
                x += mw[i]
            body += doc.text(x + ws[i] / 2, cy, "\n".join(lines[i]), size=size, weight="bold", color=col,
                             eid=f"headline-term-{i + 1}", lh=1.2, italic=bool(t.get("italic")))
            if t.get("glyph"):           # a small drawing under the term it shows
                gh_ = size * 1.25
                body += _c8_term_glyph(self, t, i, x + ws[i] / 2, cy + len(lines[i]) * size * .6 + size * .3
                                       + gh_ / 2, ws[i], gh_)
                deep = max(deep, len(lines[i]) * size * .6 + size * .45 + gh_ - h / 2)
            x += ws[i]
            if i < n - 1:
                a, b = x + aw * .2, x + aw * .8
                body += (f'<path d="M{f(a)},{f(cy)} L{f(b)},{f(cy)}" {doc.line_paint(col, K.line * 1.3)} '
                         f'marker-end="{doc.marker("arrow", col)}"/>')
                x += aw
        txt = self.spec["headline"]
        doc.add("headline", f'<g id="headline" class="sc-el sc-headline sc-headline-chain" data-kind="headline" '
                            f'data-label="{esc(txt)}">{body}</g>')
        h += deep
        doc.box("headline", x0, y, x1 - x0, h, kind="headline", label=txt)
        return y + h

    # ------------------------------------------------------------------ arrangements
    def _bands(self, x0, y0, x1, y1):
        n = len(self.panels)
        K = self.K
        need = [self._row_need(p, x1 - x0) for p in self.panels]
        wash = self.spec.get("band_style") == "wash"
        gap = 0 if wash else K.gap       # (washes abut: one flat colour each, across the page, no outline)
        free = (y1 - y0) - gap * (n - 1)
        hs = _share(need, free)
        y = y0
        for p, h in zip(self.panels, hs):
            if wash:                     # (the first and the last run out to the page's edge when nothing is there)
                ya = 0 if p is self.panels[0] and y <= K.m + .5 else y
                yb = self.H if p is self.panels[-1] and y + h >= self.H - K.m - .5 else y + h
                self._sc_wash(p, ya, yb - ya)
            self._panel(p, x0, y, x1 - x0, h, orient="row", header="inline", plain=wash)
            y += h + gap
        self._links()

    def _compare(self, x0, y0, x1, y1):
        K = self.K
        rows = [r for r in self.spec.get("compare") or [] if r.get("label")]
        n = len(self.panels)
        table_h = 0
        if rows:
            table_h = K.lab * 2.3 * sum(_row_units(rows)) + K.pad
        cw = (x1 - x0 - K.gap * (n - 1)) / n
        ph = (y1 - y0) - (table_h + K.gap if rows else 0)
        most = max(len(p["items"]) for p in self.panels)
        ref = max(self.panels, key=lambda p: len(p["items"]))
        for p in self.panels:            # an item sits in the row of the same element on the fullest side
            if p is ref:
                continue
            free = list(range(most))
            slots_ = {}
            for it in p["items"]:
                j = next((i for i, r in enumerate(ref["items"]) if i in free and (r["glyph"] == it["glyph"]
                          or r["label"].lower() == it["label"].lower())), None)
                if j is not None:
                    slots_[it["id"]] = j
                    free.remove(j)
            for it in p["items"]:
                if it["id"] not in slots_:
                    slots_[it["id"]] = free.pop(0)
            p["_slots"] = slots_
        # (the choice is made on the page at scale 1, so size.scale enlarges a figure without re-arranging it)
        s_ = getattr(self.doc, "scale", 1) or 1
        ph1 = ph + table_h * (1 - 1 / s_) + K.head * 2.2 * (1 - 1 / s_)
        orient = "column" if most > 1 and ph1 / most > cw * .42 else "row"
        for i, p in enumerate(self.panels):     # one slot count for every side, so the rows line up across
            self._panel(p, x0 + i * (cw + K.gap), y0, cw, ph, orient=orient, header="bar", slots=most)
        # the centre column: up / down / equal between two panels' items in the same row
        if rows:
            self._table(rows, x0, y0 + ph + K.gap, x1, y1)
        self._links()

    def _flow(self, x0, y0, x1, y1):
        K = self.K
        n = len(self.panels)
        cols = n if n <= 3 else 2 if n == 4 else 3
        if self.spec.get("per_row"):
            cols = max(1, min(n, int(self.spec["per_row"])))
        nrows = math.ceil(n / cols)
        arrow = _c7_flow_gap(self)                # the gap a block arrow sits in (none: a plain gap)
        gw, gh = arrow if n > 1 else K.gap, arrow if nrows > 1 else K.gap
        cw = (x1 - x0 - gw * (cols - 1)) / cols
        rows_items = [self.panels[r * cols:(r + 1) * cols] for r in range(nrows)]
        need = [max(self._row_need(p, cw) for p in row) for row in rows_items]
        hs = _share(need, (y1 - y0) - gh * (nrows - 1))
        y = y0
        for r, row in enumerate(rows_items):
            for c, p in enumerate(row):
                x = x0 + c * (cw + gw)       # row by row, each read left to right (Cell PMC8598942: 1 2 / 3 4)
                # a tall narrow panel with three or more drawings reads down, not across
                tall = (hs[r] > cw * 1.3 and len(p["items"]) >= 3 and not p.get("model")
                        and not any(it.get("scene") for it in p["items"]))
                self._panel(p, x, y, cw, hs[r], orient="column" if tall else "row", header="inline")
            y += hs[r] + gh
        self._links()

    def _grid(self, x0, y0, x1, y1):
        """A table of drawings and scores: the panels are the columns, each with its title in a tinted bar, the
        rows are named at the left and parted by thin rules, and item i of a column sits in row i (Cell
        PMC8525514, Nature PMC7095142)."""
        K, st, doc = self.K, self.st, self.doc
        cols = self.panels
        names = list(self.spec.get("grid_rows") or [])
        nr = max([len(names)] + [len(p["items"]) for p in cols])
        names += [""] * (nr - len(names))
        nc = len(cols)
        rw = 0
        gx = self._sc_grid_extras()
        turned = gx["turned"]
        if any(names) and turned:        # row names turned to read upward: a narrow column at the left
            rw = max(len(n_.split("\n")) for n_ in names) * self._sc_row_size() * 1.25 + K.pad * .8
        elif any(names) and not gx["bare_rows"]:
            rw = min(max(measure(w_, K.lab, True) for n_ in names for w_ in (n_.split() or [""])) + 2 * K.pad,
                     (x1 - x0) * .26)
            rw = max(rw, min((x1 - x0) * .2, max(measure(n_, K.lab, True) for n_ in names) + 2 * K.pad))
        x0 += gx["side_w"]               # (an arrow down the left, with its word: "time")
        y1 -= gx["foot_h"]               # (each column's outcome under a block arrow)
        gap = K.gap * .5
        cw = (x1 - x0 - rw - gap * (nc - 1)) / nc
        hd = K.head * (self.spec.get("head_size") or 1)       # (the column heads' type: "head_size")
        heads = [wrap(self.ctx.label(p["id"], p["title"]), cw - K.pad, hd, True) if p["title"] else []
                 for p in cols]
        hh = max(len(h_) for h_ in heads) * hd * 1.2 + (K.pad * .9 if any(heads) else 0)
        ha = K.head * 1.7 if gx["head"] == "arrow" and any(heads) else 0     # a block arrow from each heading down
        ytop = y0 + hh + ha + (K.gap * .5 if hh and not ha else 0)
        # row heights: what the tallest cell of each row wants
        need = []
        for r in range(nr):
            cells = [p["items"][r] for p in cols if r < len(p["items"]) and not p["items"][r].get("empty")]
            lab = max([self._label_h(it, cw - 2 * K.pad) for it in cells] + [0])
            need.append(self._cell_need(cells, cw) + lab + K.pad)
        hs = _share(need, (y1 - ytop))
        out = []
        line = st.fill == "none"
        for c, p in enumerate(cols):
            x = x0 + rw + c * (cw + gap)
            col = self.pcol(p)
            self.rects[p["id"]] = (x, y0, cw, y1 - y0)
            body = ""
            bare = self.spec.get("panel_style") == "plain"      # nothing round anything: headings as plain words
            if heads[c] and gx["head"] in ("bar", "plain", "arrow", "graded"):
                # asked for: a flat grey bar with the heading in ink (or one graded from white to grey), or the
                # heading as plain bold words (with a block arrow down into the grid)
                if gx["head"] == "bar" and not line:
                    body += (f'<rect x="{f(x)}" y="{f(y0)}" width="{f(cw)}" height="{f(hh)}" '
                             f'fill="{S.mix(st.muted, st.bg, .62)}"/>')
                elif gx["head"] == "graded":
                    body += _c8_graded(self, x, y0, cw, hh, S.mix(st.muted, st.bg, .45), "right", cls="sc-head-bar")
                body += doc.text(x + cw / 2, y0 + hh / 2, "\n".join(heads[c]), size=hd, color=st.ink,
                                 weight="bold" if gx["head"] not in ("bar", "graded") or st.card == "tint" else None,
                                 eid=f"lbl-{p['id']}")
                if ha:
                    body += _sc_block_down(doc, x + cw / 2, y0 + hh - K.pad * .2, ytop + K.head * .2, K.head * .62,
                                           st.ink if line else S.mix(st.muted, st.bg, .25), f"{p['id']}-into")
            elif heads[c] and (st.card != "tint" or bare) and not line:
                # Nature and Science: a light grey bar (or no bar) with the heading in black
                if st.card == "outline" and not bare:
                    body += (f'<rect x="{f(x)}" y="{f(y0)}" width="{f(cw)}" height="{f(hh)}" '
                             f'fill="{S.mix(st.rule, st.bg, .35)}"/>')
                body += doc.text(x + cw / 2, y0 + hh / 2, "\n".join(heads[c]), size=hd, color=st.ink,
                                 weight="bold" if st.card == "outline" else None, eid=f"lbl-{p['id']}")
            elif heads[c]:
                body += (f'<rect x="{f(x)}" y="{f(y0)}" width="{f(cw)}" height="{f(hh)}" rx="{f(K.r * .6)}" '
                         f'fill="{st.bg if line else self.tint(col, .8)}" '
                         f'stroke="{st.ink if line else self.edge(col)}" '
                         f'stroke-width="{f(K.line * .6)}"/>'
                         + doc.text(x + cw / 2, y0 + hh / 2, "\n".join(heads[c]), size=hd, weight="bold",
                                    color=st.ink if line else self.deep(col), eid=f"lbl-{p['id']}"))
            doc.add("panels", f'<g id="{esc(p["id"])}" class="sc-el sc-panel sc-column" data-kind="panel" '
                              f'data-label="{esc(p["title"])}">{body}</g>')
            doc.box(p["id"], x, y0, cw, y1 - y0, kind="panel", label=p["title"])
        y = ytop
        rule = st.rule if not line else st.muted
        wash_t = .7 if st.card == "tint" else .8     # (on a tinted ground a wash must be deeper to show)
        graded = self.spec.get("wash") if not line else None
        self._c8_q = _c8_squeeze(self, cols, cw, hs, gap if graded else 0)
        for r in range(nr):
            h = hs[r]
            ya, yb = y + (gap / 2 if r and graded else 0), y + h - (gap / 2 if r < nr - 1 and graded else 0)
            rc = (self.spec.get("grid_row_colors") or [])[r:r + 1]
            if rc and rc[0] and not line:
                wc = S.resolve_color(rc[0], st, "highlight")       # (a colour given pale is the wash as it is)
                wc = wc if S.luminance(wc) > .45 and not st.dark else S.mix(wc, st.bg, wash_t)
                if graded:               # each cell a panel of its own: the colour gathers at one side
                    out += [_c8_graded(self, x0 + rw + c * (cw + gap), ya, cw, yb - ya, wc, graded, edge=True)
                            for c in range(nc)]
                else:
                    out.append(f'<rect class="sc-row-wash" x="{f(x0)}" y="{f(y)}" width="{f(x1 - x0)}" '
                               f'height="{f(h)}" fill="{wc}"/>')
            if r and self.spec.get("panel_style") != "plain" and not graded:
                out.append(f'<path d="M{f(x0)},{f(y)} L{f(x1)},{f(y)}" {doc.line_paint(rule, K.line * .6)}/>')
            if names[r] and turned:
                tx_ = x0 + rw / 2
                t_ = doc.text(tx_, y + h / 2, self.ctx.label(f"row-{r + 1}", names[r]),
                              size=self._sc_row_size(), color=st.ink, max_w=h - K.pad * .6,
                              eid=f"lbl-row-{r + 1}")
                doc.texts.pop()          # (measured as it lies: turned, it is as wide as its lines are tall)
                out.append(f'<g id="row-{r + 1}" class="sc-el sc-row-name" data-kind="row" '
                           f'transform="rotate(-90 {f(tx_)} {f(y + h / 2)})">{t_}</g>')
                doc.box(f"row-{r + 1}", x0, y, rw, h, kind="row", label=names[r])
            elif names[r] and not gx["bare_rows"]:
                lines = wrap(self.ctx.label(f"row-{r + 1}", names[r]), rw - K.pad, K.lab, True)
                out.append(doc.text(x0 + K.pad * .3, y + h / 2, "\n".join(lines), size=K.lab,
                                    weight="bold" if st.card != "plain" else None,
                                    anchor="start", eid=f"row-{r + 1}"))
            cells = [(c, p, p["items"][r]) for c, p in enumerate(cols) if r < len(p["items"])]
            live = [it for _, _, it in cells if not it.get("empty")]
            lab_h = max([self._label_h(it, cw - 2 * K.pad) for it in live] + [0])
            gh = max(8 * K.k, h - lab_h - K.pad)
            self.glyph_max = max(26 * K.k, min(.8 * min(cw, gh), 50 * K.k))
            if any((it.get("size") or 1) > 1 or (G.find(it["glyph"]) or G.GLYPHS["protein"]).name in DETAILED
                   for it in live if it.get("glyph")):
                self.glyph_max = max(26 * K.k, min(cw * .8, 50 * K.k))      # (its own share says how large)
            if any(it.get("scene") for it in live):
                self.glyph_max = max(self.glyph_max, min(cw, gh))
            for c, p, it in cells:
                if it.get("empty"):
                    continue
                x = x0 + rw + c * (cw + gap)
                if it.get("bleed"):      # (a drawing that fills its cell edge to edge is clipped by the cell)
                    it = dict(it, _c8_cell=(x, ya, cw, yb - ya))
                self._item(p, it, x + K.pad * .5, y + K.pad * .5, cw - K.pad, gh, lab_h)
            y += h
        doc.add("table", f'<g id="grid-rules" class="sc-el sc-grid" data-kind="grid">{"".join(out)}</g>')
        self._sc_grid_edges(gx, cols, x0, rw, cw, gap, ytop, y)
        self._links()

    def _cell_need(self, cells, cw):
        """The height the drawings of one grid row ask for: a scene wants its frame's shape at the column's
        width, a pictogram a small icon, a score a line of large type."""
        K = self.K
        if any(it.get("scene") for it in cells):
            return max(min((cw - K.pad) * .86, 150 * K.k) * _ratio(it["scene"])
                       for it in cells if it.get("scene")) / .92
        if any(it.get("glyph") for it in cells):
            # (an enlarged drawing, or one with small parts inside, asks for a taller row: it fills its cell)
            big = max((1 if it.get("bleed") else it.get("size") or 1)
                      * DETAILED.get((G.find(it["glyph"]) or G.GLYPHS["protein"]).name, 1)
                      for it in cells if it.get("glyph"))
            one = min(cw * .5, 44 * K.k) * min(big, 3) if big > 1 else min(cw * .5, 44 * K.k)
            if any(it.get("over") for it in cells):       # two drawings stacked in the cell
                one += max(min(cw * .36, 30 * K.k) * (it["over"].get("size") or 1) for it in cells if it.get("over"))
            if any(it.get("meter_style") == "inset" for it in cells):
                one = max(one, K.sub * 9.5)
            return max(one, _c8_bleed_need(self, cells, cw))
        return K.head * 2.2 + (K.sub * 1.2 if any(it.get("meter") is not None for it in cells) else 0)

    def _grid_need(self, w):
        """The height a grid asks for (used when the page takes its height from the content)."""
        K = self.K
        cols = self.panels
        names = list(self.spec.get("grid_rows") or [])
        nr = max([len(names)] + [len(p["items"]) for p in cols])
        gx = self._sc_grid_extras()
        w -= gx["side_w"]
        share = 1 if not any(names) or gx["bare_rows"] else .8
        if any(names) and gx["turned"]:
            share = 1 - (max(len(n_.split("\n")) for n_ in names) * self._sc_row_size() * 1.25 + K.pad * .8) / w
        cw = (w * share - K.gap * .5 * (len(cols) - 1)) / max(1, len(cols))
        body = K.head * (self.spec.get("head_size") or 1) * 1.2 + K.pad * .9 + K.gap * .5 + gx["foot_h"] + (
            K.head * 1.7 if gx["head"] == "arrow" else 0)
        for r in range(nr):
            cells = [p["items"][r] for p in cols if r < len(p["items"]) and not p["items"][r].get("empty")]
            lab = max([self._label_h(it, cw - 2 * K.pad) for it in cells] + [0])
            body += self._cell_need(cells, cw) + lab + K.pad * 1.6
        return body

    def _zoom(self, x0, y0, x1, y1):
        K = self.K
        z = self.spec.get("zoom") or {}
        ctxp = self.panels[0]
        rest = self.panels[1:]
        target = next((p for p in rest if p["id"] == z.get("to")), rest[0] if rest else None)
        top_h = self._zoom_top(ctxp, x1 - x0, y1 - y0)
        with _f7_spots(self, z) as spots:
            _f7_context(self, ctxp, z, x0, y0, x1 - x0, top_h)
        yb = y0 + top_h + 22 * K.k
        others = [p for p in rest if p is not target]
        if target:
            tw = (x1 - x0) if not others else (x1 - x0 - K.gap) * .64
            self._panel(target, x0, yb, tw, y1 - yb, orient="row", header="tab")
            if others:
                ox = x0 + tw + K.gap
                oh = (y1 - yb - K.gap * (len(others) - 1)) / len(others)
                for i, p in enumerate(others):
                    self._panel(p, ox, yb + i * (oh + K.gap), x1 - ox, oh, orient="column", header="tab")
            src = z.get("from")
            if src not in self.items:        # left out: the middle item of the context
                src = ctxp["items"][len(ctxp["items"]) // 2]["id"] if ctxp["items"] else None
            if src:
                self._callout(_c9_frame_on(self, ctxp, src, z, spots), self.rects[target["id"]], target)
        self._links()

    def _zoom_top(self, ctxp, w, free):
        """The height of the context row of a zoom: what it asks for, within a third to under a half of the room
        (free is None while the page's height is still being worked out)."""
        need = self._row_need(ctxp, w)
        if free is None:
            return need
        return min(max(need, free * .34), free * .45)

    def _timeline(self, x0, y0, x1, y1):
        K = self.K
        tl = self.spec.get("timeline") or {}
        tracks = [t for t in self.spec.get("tracks") or [] if not self.ctx.hidden(t["id"])]
        bar = bool(self.spec.get("timeline")) or not tracks
        bar_h = 15 * K.k if bar else 0
        lab_h = K.sub * 1.6 if (tl.get("start") or tl.get("end")) else 0
        th = self._tracks_h(tracks)
        yb = y1 - bar_h - lab_h - th
        n = len(self.panels)
        cw = (x1 - x0 - K.gap * (n - 1)) / n
        ph = yb - y0 - (12 * K.k if bar else 1.5 * K.k)      # (lanes stand directly under the captions)
        for i, p in enumerate(self.panels):
            orient = "column" if len(p["items"]) > 1 and ph / len(p["items"]) > cw * .5 else "row"
            self._panel(p, x0 + i * (cw + K.gap), y0, cw, ph, orient=orient, header="inline")
        if bar:
            self._bar(tl, x0, x1, yb, bar_h, [(x0 + i * (cw + K.gap) + cw / 2) for i in range(n)], y0 + ph)
        if tracks:
            self._tracks(tracks, x0, x1, y1 - th, {p["id"]: x0 + i * (cw + K.gap) + cw / 2
                                                    for i, p in enumerate(self.panels)})
        self._links()

    def _tracks_h(self, tracks):
        K = self.K
        return sum(K.lab * 1.7 + (K.sub * 1.35 if t["note"] else 0) for t in tracks) + (K.pad if tracks else 0)

    def _tracks(self, tracks, x0, x1, y0, centre):
        """Long coloured arrows in lanes under the panels: each from one panel's middle (or the left edge) to
        another's (or on past the last, with an arrowhead); one that branches leaves its parent's line at its
        own start and steps to its own lane. The name at the left, a note under the line."""
        K, st, doc = self.K, self.st, self.doc
        gut = max([measure(t["label"], K.lab) for t in tracks] + [0]) + (K.pad if any(t["label"] for t in tracks)
                                                                        else 0)
        sw = max(K.line * 2.6, 3.0 * K.k)     # about 1% of the width, as the journals draw lineage bands
        hd = sw * 2.5
        ys, y = {}, y0 + K.pad * .3
        for t in tracks:
            ys[t["id"]] = y + K.lab * .85
            y += K.lab * 1.7 + (K.sub * 1.35 if t["note"] else 0)
        for i, t in enumerate(tracks):
            col = self.ctx.color(t["id"], t.get("color"), ("accent_2", "accent", "protein", "enzyme", "rna",
                                                           "ligand")[i % 6])
            if st.fill == "none":
                col = st.ink
            ty = ys[t["id"]]
            xa = centre.get(t["from"], x0 + gut)
            xb = centre.get(t["to"], x1)
            open_end = t["to"] not in centre
            par = ys.get(t["branch"])
            pts = [(xa, ty), (xb - (hd * .7 if open_end else 0), ty)]
            if par is not None and abs(par - ty) > 1:
                dx = min(abs(par - ty) * 1.2, max(4 * K.k, (xb - xa) * .25))
                if t.get("rise_to") in centre and centre[t["rise_to"]] > xa + dx:
                    dx = min(centre[t["rise_to"]], xb - hd * 1.5) - xa      # a shallow slope to its own lane
                pts = [(xa, par), (xa + dx, ty)] + pts[1:]
            d = "M" + " L".join(f"{f(px)},{f(py)}" for px, py in pts)
            dash = f' stroke-dasharray="{f(sw * 1.6)} {f(sw * 1.2)}"' if t.get("dashed") else ""
            body = (f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{f(sw)}" stroke-linejoin="round" '
                    f'stroke-linecap="butt"{dash}/>')
            if open_end:
                body += (f'<path d="M{f(xb)},{f(ty)} L{f(xb - hd)},{f(ty - hd * .5)} '
                         f'L{f(xb - hd)},{f(ty + hd * .5)} Z" '
                         f'fill="{col}"/>')
            if t["label"]:
                body += doc.text(x0, ty, self.ctx.label(t["id"], t["label"]), size=K.lab, anchor="start",
                                 color=st.ink, eid=f"lbl-{t['id']}")
            if t["note"]:
                nx = (max(pts[-2][0], x0 + gut) + xb) / 2
                body += doc.text(nx, ty + sw / 2 + K.sub * .95, t["note"], size=K.sub, color=st.ink,
                                 eid=f"{t['id']}-note")
            doc.add("timeline", f'<g id="{esc(t["id"])}" class="sc-el sc-track" data-kind="track" '
                                f'data-label="{esc(t["label"])}">{body}</g>')
            doc.box(t["id"], min(p_[0] for p_ in pts), ty - sw, xb - min(p_[0] for p_ in pts), sw * 2,
                    kind="track", label=t["label"])

    def _hub(self, x0, y0, x1, y1):
        K, st = self.K, self.st
        core = self.panels[0]
        sats = [it for p in self.panels[1:] for it in p["items"][:1]] if len(self.panels) > 1 else core["items"][1:]
        centre = core["items"][0] if core["items"] else None
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        R = min(x1 - x0, y1 - y0) / 2
        n = max(1, len(sats))
        br = min(R * .2, math.pi * R * .68 / n * .7)
        if centre:
            g = G.find(centre["glyph"]) or G.GLYPHS["protein"]
            s = (R * .5) / max(g.w, g.h)
            self._glyph_item(core, centre, cx, cy, g.w * s, g.h * s, label_below=True)
        for i, it in enumerate(sats):
            a = -math.pi / 2 + 2 * math.pi * i / n
            bx, by = cx + math.cos(a) * R * .70, cy + math.sin(a) * R * .70
            p = next((q for q in self.panels if it in q["items"]), core)
            col = self.pcol(p)
            self.doc.add("panels", f'<circle cx="{f(bx)}" cy="{f(by)}" r="{f(br)}" fill="{self.tint(col, .8)}" '
                                   f'stroke="{S.mix(col, st.bg, .5) if st.fill != "none" else st.ink}" '
                                   f'stroke-width="{f(K.line * .6)}"/>')
            g = G.find(it["glyph"]) or G.GLYPHS["protein"]
            s = br * 1.2 / max(g.w, g.h)
            lbl = it["label"] or p["title"]
            self._glyph_item(p, dict(it, label=""), bx, by, g.w * s, g.h * s)
            if lbl:
                lines = wrap(self.ctx.label(it["id"] + "-lbl", lbl), br * 2.6, K.lab)
                ly = by + br + K.lab * .9 if by >= cy - 1 else by - br - K.lab * (len(lines) - .2) * 1.15
                self.doc.add("items", self.doc.text(bx, ly + (len(lines) - 1) * K.lab * .58, "\n".join(lines),
                                                    size=K.lab, eid=f"lbl-{it['id']}-hub"))
        self._links()

    # ------------------------------------------------------------------ a panel
    def _row_need(self, p, w):
        """The height a panel would like: header, the tallest item at a sensible size, its label."""
        K = self.K
        h = (K.head * 1.9 if p["title"] else K.pad) + (K.lab * 1.3 if p.get("subtitle") and p["title"] else 0)
        if p["items"] and all(not it.get("glyph") and (it.get("score") or it.get("mark")) and not it.get("words")
                              for it in p["items"]):
            # numbers alone: the row is as tall as the largest number, its caption and its second line
            slot = (w - 2 * K.pad) / len(p["items"])
            return (h + max(K.head * 1.35 * (it.get("size") or 1) * 1.2 for it in p["items"])
                    + max(self._label_h(it, slot) for it in p["items"]) + K.pad)
        tucked = _tucked(p)
        if tucked:                     # (drawn on a corner of the scene: no slot of its own, only its label's room)
            p = dict(p, items=[it for it in p["items"] if it not in tucked])
            h += max(self._label_h(it, w * .4) for it in tucked)
        n = max(1, len(p["items"]))
        slot = (w - 2 * K.pad) / n
        gl = min(slot * .62, 70 * K.k)
        labs = max([len(wrap(it["label"], slot - 4, K.lab)) for it in p["items"] if it["label"]] + [0])
        subs = max([len(wrap(it["sub"], slot - 4, K.sub)) for it in p["items"] if it["sub"]] + [0])
        big = max([it.get("size") or 1 for it in p["items"]] + [1])
        if big > 1:                    # the panel's subject, drawn larger: the row grows with it
            tot = sum((it.get("size") or 1) for it in p["items"]) or 1
            g_ = [G.find(it["glyph"]) or G.GLYPHS["protein"] for it in p["items"] if (it.get("size") or 1) == big]
            asp = max(g.h / g.w for g in g_) if g_ else 1
            gl = max(gl, min(gl * big, (w - 2 * K.pad) * big / tot * (.95 if n == 1 else .8) * asp, 150 * K.k))
        if self.spec.get("compact"):       # (a close-set page: the title nearer its drawing)
            h -= (K.head * .45 if p["title"] else 0)
        if p.get("model"):
            gl = max(gl, 90 * K.k) if not p["items"] else gl + (self._embed_h(p, w - 2 * K.pad) or 50 * K.k)
        if p.get("diagram"):
            gl = max(gl, _free_need(self, p, w - 2 * K.pad))
            if p["diagram"].get("h_mm") and not p["items"]:      # (its box is the height asked for, no more)
                return _f7_row(self, p, w)
            if _f8_auto(p["diagram"]["entities"]) and not p["items"]:
                return _f8_row(self, p, w)
        if any(it.get("chart") for it in p["items"]):
            gl = max(gl, min(62 * K.k, slot * .8))
        if any(it.get("callouts") for it in p["items"]):      # an element with its parts named is the panel's subject
            gl = max(gl, min(slot * .5, 110 * K.k))
        if any(it.get("scene") for it in p["items"]):
            # (a scene that is the panel's only drawing, with steps or placed members inside, is the figure; so is
            # one with only a key or a small mark beside it, and it takes the larger share of the row)
            ns = sum(1 for it in p["items"] if it.get("scene"))
            if ns < n:
                slot = (w - 2 * K.pad) * 2.2 / (2.2 * ns + (n - ns))
            lone = ns == 1 and all(it.get("scene") or it["glyph"] in ("gradient", "text", "")
                                   or (G.find(it["glyph"]) or G.GLYPHS["protein"]).name in SMALL
                                   for it in p["items"])
            gl = max(gl, max(min(slot * min(.99, .86 * max(1, it.get("size") or 1)), (1e4 if lone and (
                it["scene"].get("links") or it["scene"].get(
                "frame_glyph") or any(c.get("at") for c in it["scene"]["contents"])) else 300 if it["scene"].get(
                "links") else 220) * K.k)
                             * _ratio(it["scene"]) for it in p["items"] if it.get("scene")))
        return h + gl + labs * K.lab * 1.2 + subs * K.sub * 1.2 + 2 * K.pad + (K.sub * 2.4 if p.get("note") else 0)

    def _panel(self, p, x, y, w, h, orient="row", header="inline", plain=False, slots=None, shape=None):
        K, st, doc = self.K, self.st, self.doc
        x, y = self.ctx.at(p["id"], x, y)
        self.rects[p["id"]] = (x, y, w, h)
        col = self.pcol(p)
        line = st.fill == "none"
        one = self.spec.get("panel_color") if not line and shape is None else None
        ps = self.spec.get("panel_style") or {"outline": "outline", "plain": "plain"}.get(st.card, "tint")
        soft = st.card != "tint"           # Nature, Science: black titles, no coloured bars
        tw_ = "bold" if st.card != "plain" else None
        if ps in ("rules", "plain"):       # no boxes (rules: dashed rules between the panels, drawn by _rules)
            plain = True
        if p.get("_wash"):                 # on a flat wash: the title in ink
            soft = True
        if p.get("frame") == "rule":       # square, no card: under a heavy black rule along its top
            plain = True
            _c8_top_rule(self, p, x, y, w)
        if ps in ("rules", "plain") or soft:
            header = "center" if header in ("bar", "tab") else header
        fill = "none" if plain else self.tint(col)
        edge = "none" if plain else self.edge(col)
        if ps == "cards" and not plain and not line:     # grey cards, the title in the panel colour
            fill, edge = S.mix(st.rule, st.bg, .45), st.rule
        elif ps == "outline" and not plain:
            fill, edge = st.bg, (st.rule if soft else st.muted) if not line else st.ink
        title = self.ctx.label(p["id"], p["title"])
        out = []
        if one and not plain:            # every panel the same plain colour (Cell's grey panels), titles in ink
            fill = S.resolve_color(one, st, "neutral")
            edge = S.mix(S.darker(fill, .22), fill, .3)
            soft = True
            header = "center" if header in ("bar", "tab", "inline") else header
        if shape == "ellipse":           # the mechanism in an outlined ellipse, no card
            ec = st.ink if line else self.ctx.color(p["id"], p.get("color"), "accent")
            out.append(f'<ellipse cx="{f(x + w / 2)}" cy="{f(y + h / 2)}" rx="{f(w / 2)}" ry="{f(h / 2)}" '
                       f'fill="{st.bg}" stroke="{ec}" stroke-width="{f(K.line * 1.3)}"/>')
            plain, soft, header = True, True, "center"
        if not plain:
            out.append(f'<rect x="{f(x)}" y="{f(y)}" width="{f(w)}" height="{f(h)}" rx="{f(K.r)}" fill="{fill}" '
                       f'stroke="{edge}" stroke-width="{f(K.line * .7)}"/>')
        top = y + K.pad
        p.pop("_c7_head", None)
        if title:
            lines = wrap(title, w - 2 * K.pad - (K.head * (2.2 if one else 1.6) if p.get("step") else 0), K.head,
                         True)
            th = len(lines) * K.head * 1.2
            if header == "bar":
                bh = th + K.pad * 1.1
                bar = st.bg if line else S.mix(self.deep(col), "#4F4F4F", .25)
                out.append(f'<path d="{_top_round(x, y, w, bh, K.r)}" fill="{bar}" stroke="{edge if line else bar}" '
                           f'stroke-width="{f(K.line * .7)}"/>')
                out.append(doc.text(x + w / 2, y + bh / 2, "\n".join(lines), size=K.head, weight="bold",
                                    color=st.ink if line else _on_bar(bar, st), eid=f"lbl-{p['id']}"))
                top = y + bh + K.pad * .8
            elif header == "tab":
                tw = max(measure(t, K.head, True) for t in lines) + 2 * K.pad
                bh = th + K.pad * .7
                tx = x + w / 2 - tw / 2
                tab = st.bg if line else S.mix(self.deep(col), "#4F4F4F", .3)
                out.append(f'<rect x="{f(tx)}" y="{f(y - bh / 2)}" width="{f(tw)}" height="{f(bh)}" rx="{f(K.r * .5)}" '
                           f'fill="{tab}" stroke="{st.ink if line else tab}" stroke-width="{f(K.line * .6)}"/>')
                out.append(doc.text(x + w / 2, y, "\n".join(lines), size=K.head, weight="bold",
                                    color=st.ink if line else _on_bar(tab, st), eid=f"lbl-{p['id']}"))
                top = y + bh / 2 + K.pad * .7
            elif header == "center":
                sx_ = (K.head * .9 if p.get("step") and one else 0)      # (room for the circled number before it)
                out.append(doc.text(x + w / 2 + sx_, top, "\n".join(lines), size=K.head, weight=tw_, baseline="top",
                                    color=self.deep(col) if not (line or soft) else st.ink, eid=f"lbl-{p['id']}"))
                if sx_:
                    tw0 = measure(lines[0], K.head, tw_ == "bold")
                    out.append(self._step(x + w / 2 + sx_ - tw0 / 2 - K.head * 1.1, top + K.head * .55, p["step"],
                                          K.head * .66, outline=True))
                top += th + K.pad * .6
            else:
                tx = x + K.pad + (K.head * 1.6 if p.get("step") else 0)
                out.append(doc.text(tx, top, "\n".join(lines), size=K.head, weight=tw_, anchor="start",
                                    baseline="top", color=self.deep(col) if not (line or soft) else st.ink,
                                    eid=f"lbl-{p['id']}"))
                # (a title at the left: an enlarged drawing to its right may stand beside it, up to the top)
                p["_c7_head"] = (tx + max(measure(l_, K.head, tw_ == "bold") for l_ in lines) + K.pad, top)
                top += th + K.pad * .6
            if p.get("subtitle"):        # a second line under the title, in its own colour
                sub_, top = _c7_subtitle(self, p, x, w, top, header)
                out.append(sub_)
        if p.get("step") and not (one and title and not plain):
            out.append(self._step(x + K.pad + K.head * .6, y + K.pad + K.head * .55, p["step"], K.head * .72))
        doc.add("panels", f'<g id="{esc(p["id"])}" class="sc-el sc-panel" data-kind="panel" '
                          f'data-label="{esc(title)}">{"".join(out)}</g>')
        doc.box(p["id"], x, y, w, h, kind="panel", label=title)
        bot = y + h - K.pad
        if p.get("note"):
            lines = wrap(p["note"], w - 2 * K.pad, K.sub)
            doc.add("items", doc.text(x + w / 2, bot - (len(lines) - .5) * K.sub * 1.2, "\n".join(lines), size=K.sub,
                                      color=st.muted, eid=f"{p['id']}-note", italic=False))
            bot -= len(lines) * K.sub * 1.2 + K.pad * .4
        if shape == "ellipse":           # (the items keep inside the ellipse's middle)
            x, w, top, bot = x + w * .1, w * .8, top + h * .04, bot - h * .04
        if p.get("diagram"):
            self._diagram(p, x + K.pad, top, w - 2 * K.pad, bot - top)
            return
        if p.get("model"):
            if p["items"]:               # drawings above, the map (or model) they belong to under them
                fh = (bot - top) * (.36 if p["model"].get("kind") == "sequence" else .5)
                want = self._embed_h(p, w - 2 * K.pad)
                if want:
                    fh = min(want, (bot - top) * .6)
                self._items(p, x + K.pad, top, w - 2 * K.pad, bot - top - fh - K.pad * .4, orient, slots)
                self._embed(p, x + K.pad, bot - fh, w - 2 * K.pad, fh)
            else:
                self._embed(p, x + K.pad, top, w - 2 * K.pad, bot - top)
            return
        self._items(p, x + K.pad, top, w - 2 * K.pad, bot - top, orient, slots)

    def _items(self, p, x, y, w, h, orient, slots=None):
        """The items of a panel in a row (or a column), one slot each, the block of glyphs and labels centred in the
        room: a glyph no bigger than its share, and no bigger than an icon is drawn in Cell's abstracts."""
        K = self.K
        its = p["items"]
        if not its:
            return
        tucked = _tucked(p)
        if tucked:                      # a wedge or a key set on a corner of the scene, over the frame's edge
            its = [it for it in its if it not in tucked]
            for side in ("top", "bottom"):
                lh_ = max([self._label_h(it, w * .4) for it in tucked if side in it["corner"]] + [0])
                y, h = (y + lh_ if side == "top" else y), h - lh_
            p = dict(p, items=its)
        n = max(len(its), slots or 0)
        at = p.get("_slots") or {it["id"]: i for i, it in enumerate(its)}
        chain = p.get("arrows", "chain") != "none" and len(its) > 1
        mine = {it["id"] for it in its}
        linked = any(l_.get("from") in mine and l_.get("to") in mine and l_["from"] != l_["to"]
                     for l_ in self.spec.get("links") or [])

        def cap(a_, b_):   # icons grow with the room they have, between a small icon and a focal one
            alone = len(its) == 1 and not slots and not p.get("_slots") and self.spec.get("arrangement") == "flow"
            top = 92 if alone else 68 if len(its) == 1 else 64 if orient == "column" and len(its) <= 3 else 56
            return max(34 * K.k, min(.72 * min(a_, b_), top * K.k))
        if orient == "row":
            ag = (20 * K.k) if (chain or linked) else 4 * K.k          # room for an arrow between items
            if n >= 6:                 # (a long chain: shorter arrows, so that its drawings are not left tiny)
                ag = max(min(ag, 11 * K.k), min(ag, w / n * .3))
            ag = max(ag, self._sc_link_room(mine, w, n))               # (and for what is written on it)
            slot = (w - ag * (n - 1)) / n
            # a scene beside single drawings is the panel's subject: it takes the larger share of the row
            # (so does a complex of three or more named parts: its names need the width)
            long_ = [len(it.get("assembly") or ()) >= 3 for it in its]
            wide = (not slots and not p.get("_slots") and (any(it.get("size") and it.get("glyph")
                                                               for it in its) or (
                any(it.get("scene") for it in its) and not all(it.get("scene") for it in its))
                or (any(long_) and not all(long_))))
            def share(it):             # (an enlarged tall drawing needs more height, not as much more width)
                g_ = G.find(it["glyph"]) or G.GLYPHS["protein"]
                if not it.get("glyph"):
                    return 1
                return 1 + ((it.get("size") or 1) - 1) * (min(1.0, g_.w / g_.h) if (it.get("size") or 1) > 1 else 1)
            wts = [(2.2 if it.get("scene") else 1.8 if it.get("chart") else (
                1.9 if len(it.get("assembly") or ()) >= 4 else 1.5) if lg else 1) * share(it)
                   if wide else 1
                   for it, lg in zip(its, long_)]
            # (in a row with an enlarged drawing, an arrow that carries a caption is given the room for its words)
            ags = _c7_gaps(self, its, ag, w) if wide and len(its) == n else [ag] * max(0, n - 1)
            if wide and len(its) == n and any(a_ > ag for a_ in ags):
                ags = _c8_gaps(self, p, its, wts, ags, ag, w, h, y)
            unit = (w - sum(ags)) / (sum(wts) if wide else n)
            # a label beside a neighbour that has none (an arrow, a bare mark) may run over that neighbour's slot
            order = sorted(its, key=lambda q: at[q["id"]])
            for i, it in enumerate(order):
                it.pop("_lw", None)
                if wide or not (it["label"] or it["sub"]):
                    continue
                bare = [j for j in (i - 1, i + 1) if 0 <= j < len(order)
                        and not (order[j]["label"] or order[j]["sub"]) and abs(at[order[j]["id"]] - at[it["id"]]) == 1]
                if len(bare) == 2 or (bare and (i == 0 or i == len(order) - 1)):
                    it["_lw"] = slot + (slot + ag) * (.9 if len(bare) == 2 else 0)
            self.glyph_max = cap(slot, max(10 * K.k, h - max(self._label_h(it, unit * wt)
                                                             for it, wt in zip(its, wts))))
            # (an enlarged tall drawing takes the width its height asks for; the others share what it leaves)
            wd = _c7_widths(self, p, its, [unit * wt for wt in wts], h, y) if wide else [slot] * len(its)
            lab_h = max(self._label_h(it, w_) for it, w_ in zip(its, wd))
            lab_h = max(lab_h, _c8_caption_room(self, p, its, wd))
            room = max(10 * K.k, h - lab_h)
            self._tight(p, h - lab_h, its)
            self.glyph_max = cap(slot, room)
            need = max(self._gsize(it, w_ * .86, room * .92)[1] for it, w_ in zip(its, wd)) / .92
            gh = min(room, need + 6 * K.k)
            y_top = y
            y += (h - gh - lab_h) / 2
            xx = x
            for it, wt, w_ in zip(its, wts, wd):
                if wide:
                    # (a small drawing beside the large one keeps its label under itself, not at the row's foot)
                    it["_own"] = not it.get("scene") and wt < max(wts)
                    if (it.get("size") or 1) > 1 and not it.get("scene") and it.get("glyph"):
                        # the enlarged one may use the height its neighbours' longer labels left free
                        own = self._label_h(it, w_)
                        lift = _c7_lift(self, p, xx, y_top)       # (the band's height beside its title too)
                        hh = min(h + lift - own, max(gh, self._gsize(it, w_ * .86,
                                                                       (h + lift - own) * .92)[1] / .92))
                        self._item(p, it, xx, y_top - lift + (h + lift - hh - own) / 2, w_, hh, own)
                    else:
                        self._item(p, it, xx, y, w_, gh, lab_h)
                    xx += w_ + (ags[its.index(it)] if its.index(it) < len(ags) else 0)
                    continue
                cx = x + slot / 2 + at[it["id"]] * (slot + ag)
                self._item(p, it, cx - slot / 2, y, slot, gh, lab_h)
        else:
            ag = (14 * K.k) if (chain or linked) else 3 * K.k
            slot = (h - ag * (n - 1)) / n
            labs = {it["id"]: self._label_h(it, w) for it in its}
            lab_max = max(labs.values())
            self._tight(p, slot - lab_max, its)
            self.glyph_max = cap(w, slot - lab_max)
            gh = max(8 * K.k, min(slot - lab_max, max(self._gsize(it, w * .86, (slot - lab_max) * .92)[1]
                                                       for it in its) / .92 + 6 * K.k))
            step = min(slot, gh + lab_max) + ag
            y += (h - (step * n - ag)) / 2
            for it in its:
                self._item(p, it, x, y + at[it["id"]] * step, w, gh, labs[it["id"]])
        for it in tucked:
            self._tuck(p, it, next(q for q in its if q.get("scene")))
        if chain:
            given = {frozenset((l_["from"], l_["to"])) for l_ in self.spec.get("links") or []}
            for a, b in zip(its, its[1:]):
                if frozenset((a["id"], b["id"])) not in given:
                    self._arrow(a["id"], b["id"], {"type": "activates", "label": "", "id": f"{a['id']}-to-{b['id']}"})

    def _tuck(self, p, it, host):
        """An item drawn on a corner of the panel's scene: its outer edges on the scene's, so it laps over the
        frame's edge, its label on the outer side."""
        K = self.K
        b = self.items[host["id"]]
        g = G.find(it["glyph"]) or G.GLYPHS["protein"]
        gw, gh = self._gsize(dict(it, size=None), b["w"] * .34, b["h"] * .2)
        if g.name in WIDE or g.w > g.h * 2.5:
            gw, gh = b["w"] * .34, b["w"] * .34 * g.h / g.w
        left, top = "left" in it["corner"], "top" in it["corner"]
        cx = b["cx"] + (-1 if left else 1) * (b["w"] / 2 - gw / 2)
        cy = b["cy"] + (-1 if top else 1) * (b["h"] / 2 - gh / 2)
        if host["scene"]["frame"] in ("circle", "cell"):      # a round frame: far enough in to lap over its edge
            cy -= (-1 if top else 1) * b["h"] * .03
        self._glyph_item(p, it, cx, cy, gw, gh)
        cx, cy = self.ctx.at(it["id"], cx, cy)
        self.items[it["id"]] = {"cx": cx, "cy": cy, "w": gw, "h": gh, "panel": p["id"]}
        ty = cy - gh / 2 - 1.5 * K.k if top else cy + gh / 2 + 1.5 * K.k
        for key, size, eid in (("label", K.lab, "lbl-"), ("sub", K.sub, "sub-")):
            if not it[key]:
                continue
            lines = wrap(self.ctx.label(it["id"], it[key]) if key == "label" else it[key], b["w"] * .5, size)
            hh = len(lines) * size * 1.2
            self.doc.add("items", self.doc.text(cx, ty - hh if top else ty, "\n".join(lines), size=size,
                                                baseline="top", eid=f"{eid}{it['id']}"))
            ty += -hh if top else hh

    def _tight(self, p, room, its):
        """Type enlarged with size.scale can leave a drawing no room on a page of fixed size: the drawing is crushed
        under its own label. The page says so (doc.tight), and render then draws at the largest scale that fits."""
        K = self.K
        drawn = [it for it in its if it.get("glyph") not in (None, "", "text") or it.get("scene")]
        if not drawn:
            return
        floor = (3.4 if any(it.get("scene") for it in drawn) else
                 1.3 if all((G.find(it["glyph"]) or G.GLYPHS["protein"]).name in SMALL for it in drawn) else 2.6)
        if room < floor * K.lab:
            self.doc.tight = f'panel "{p.get("title") or p["id"]}"'

    def _gsize(self, it, box_w, box_h):
        """A glyph's drawn size: fitted to its box, and capped by AREA (the square root of w x h), so a long fish and
        a round cell look the same weight; small molecules and marks smaller still."""
        g = G.find(it["glyph"]) or G.GLYPHS["protein"]
        if it.get("scene"):
            # a scene takes the room it is given (alone in a panel it is the panel's whole drawing)
            r_ = _ratio(it["scene"])
            if it["scene"]["frame"] == "vessel" and r_ > .5:
                # (a vessel over a stroma with cells seated on it: as wide as its box, the room between
                # the two as tall as the box lets it be)
                r_ = max(.42, min(.62, box_h / max(box_w, 1)))
            w = min(box_w, box_h / r_)
            return w, w * r_
        if it.get("count", 1) > 1:
            return box_w, box_h
        if it.get("assembly"):
            return box_w * .96, min(box_h, 29 * self.K.k)
        if it.get("meter") is not None and not it.get("glyph"):
            return min(box_w * .86, 70 * self.K.k), min(box_h, 16 * self.K.k)
        if it.get("chart"):              # a small chart keeps a readable size whatever the icons beside it do
            big = it.get("size") or 1
            return min(box_w, 84 * self.K.k * big), min(box_h, 62 * self.K.k * big)
        if not it.get("glyph") and (it.get("score") or it.get("mark")) and not it.get("words"):
            sz = self.K.head * 1.35 * (it.get("size") or 1)       # a number set large: as tall as its type
            return min(box_w, measure(it.get("score") or "00", sz, True)), min(box_h, sz * 1.15)
        if it.get("words"):
            lines = wrap(it["words"], max(20 * self.K.k, box_w - 2 * self.K.pad), self.K.lab)
            return (max(measure(l_, self.K.lab) for l_ in lines) + 2 * self.K.pad,
                    len(lines) * self.K.lab * 1.2 + self.K.pad * 1.3)
        cap = .55 if g.name in SMALL else 1.7 if g.name in WIDE else 1.0
        big = (it.get("size") or 1) * DETAILED.get(g.name, 1)      # the panel's subject, drawn larger ("size": 2)
        s = min(box_w / g.w, box_h / g.h, self.glyph_max * big / math.sqrt(g.w * g.h)) * cap \
            * self.ctx.scale(it["id"])
        return g.w * s, g.h * s

    def _label_h(self, it, w):
        K = self.K
        h = 0
        w = it.get("_lw") or w
        if it["label"]:
            h += len(_c8_wrap(it["label"], w - 2, K.lab, bool(it.get("bold")))) * K.lab * 1.2 + 2 * K.k
        if it["sub"]:
            h += len(_c8_wrap(it["sub"], w - 2, K.sub, bool(it.get("sub_bold")))) * K.sub * 1.2
        if it.get("arrow"):
            h += 6 * K.k
        return h

    def _item(self, p, it, x, y, w, gh, lab_h):
        """An item in its slot: the glyph (or a row of pictograms) centred in the top part, the label under it."""
        K = self.K
        g = G.find(it["glyph"]) or G.GLYPHS["protein"]
        box_w, box_h = w * .86, gh * .92
        cx, cy = x + w / 2, y + gh / 2
        if (it.get("size") or 1) > 1 and it.get("glyph") and len(p["items"]) == 1 and not it.get("scene"):
            box_w, box_h = w * .97, gh * .97          # a panel's one subject, enlarged: the slot is its own
        elif (it.get("size") or 1) > 1 and it.get("scene"):
            k_ = min(.99, .86 * it["size"])           # a scene enlarged: up to the whole of its slot
            box_w, box_h = w * k_, gh * max(.92, k_)
        rec_it = it if it.get("receptors") and not it.get("scene") else None
        if it.get("receptors"):          # named receptors standing on a cell: handed to its drawing
            it = dict(it, pose=dict(it.get("pose") or {}, receptors=_c7_pose_receptors(it["receptors"])))
        if it.get("over") and it.get("glyph") and not it.get("scene"):
            # a second drawing over the first, in the same cell (a pool of molecules over the gene they act on)
            oh_ = min(gh * .46, max(gh * .3, 30 * K.k * (it["over"].get("size") or 1)))
            self._sc_over(p, it, cx, y + oh_ / 2, box_w, oh_ * .9)
            cy, box_h = y + oh_ + (gh - oh_) / 2, (gh - oh_) * .92
        if it.get("meter") is not None and it.get("glyph") and it.get("meter_style") == "inset":
            gw, gh_ = self._sc_inset(p, it, cx, cy, w, gh)
        elif it.get("assembly"):
            gw, gh_ = self._assembly(p, it, cx, cy, box_w, box_h)
        elif it.get("meter") is not None and it.get("glyph"):
            # a drawing with its gauge beside it, in one cell
            up = it.get("meter_style") == "vertical"
            gap = 4 * K.k
            mw = min(box_w * .3, 26 * K.k) if up else box_w * .42
            g1 = self._gsize(dict(it, meter=None), box_w - mw - gap, box_h)
            x_l = cx - (g1[0] + gap + mw) / 2
            self._glyph_item(p, dict(it, mark=None, step=None), x_l + g1[0] / 2, cy, *g1)
            m1 = self._meter(p, dict(it, id=it["id"] + "-meter", label=""), x_l + g1[0] + gap + mw / 2, cy,
                             mw / (.86 if not up else 1), min(box_h, max(g1[1], 30 * K.k)))
            gw, gh_ = g1[0] + gap + mw, max(g1[1], m1[1])
        elif it.get("meter") is not None:
            gw, gh_ = self._meter(p, it, cx, cy, box_w, box_h)
        elif it.get("words"):
            gw, gh_ = self._words(p, it, cx, cy, box_w, box_h)
        elif not it.get("glyph") and (it.get("score") or it.get("mark")):
            gw, gh_ = self._score(p, it, cx, cy, box_w, box_h)
        elif it.get("scene"):
            gw, gh_ = self._scene(p, it, cx, cy, box_w, box_h)
        elif it.get("count", 1) > 1:
            gw, gh_ = self._pictograms(p, it, g, cx, cy, box_w, box_h)
        elif it.get("chart"):
            gw, gh_ = self._chart(p, it, cx, cy, *self._gsize(it, box_w, box_h))
        elif it.get("plot"):
            gw, gh_ = self._plot(p, it, cx, cy, min(box_w, self.glyph_max * 1.5), min(box_h, self.glyph_max * 1.1))
        elif it.get("callouts"):
            # an element with its parts named: the labels stand at its sides, so it gives them the room they need
            calls_ = self._sc_call_sides(it["callouts"])
            lw, rw = callout_room(calls_, K.sub, box_w * .3)
            room_w = max(box_w * .34, box_w - lw - rw)
            cx += (lw - rw) / 2 if room_w + lw + rw <= box_w + .5 else 0
            s_ = min(room_w / g.w, box_h / g.h, self.glyph_max * 1.7 / math.sqrt(g.w * g.h)) * self.ctx.scale(it["id"])
            gw, gh_ = g.w * s_, g.h * s_
            self._glyph_item(p, it, cx, cy, gw, gh_)
            ox, oy = self.ctx.at(it["id"], cx, cy)
            avoid_ = _c7_receptor_words(self, rec_it, ox, oy, gw, gh_) if rec_it else ()
            rec_it = None
            # (more names on a side than the element is tall: the leaders fan out, the names stand further off)
            most = max(sum(1 for c_ in calls_ if (c_.get("side") or ("right" if c_["at"][0] >= .5 else "left")) == sd)
                       for sd in ("left", "right"))
            self.doc.add("items", callouts(self.doc, calls_, ox, oy, gw, gh_, it["id"], size=K.sub,
                                           w=K.line * .8, max_w=box_w * .3, glyph=g.name, pose=it.get("pose"),
                                           avoid=avoid_,
                                           spread=16 if most > 1 and most * K.sub * 1.5 > gh_ * .45 else 0))
        else:
            gw, gh_ = self._gsize(it, box_w, box_h)
            self._glyph_item(p, it, cx, cy, gw, gh_)
        if rec_it and it.get("glyph") and it.get("count", 1) <= 1:
            _c7_receptor_words(self, rec_it, *self.ctx.at(it["id"], cx, cy), gw, gh_)
        self.items[it["id"]] = {"cx": cx, "cy": cy, "w": gw, "h": gh_, "panel": p["id"]}
        ty = y + gh + 1.5 * K.k
        if it.pop("_own", False):
            ty = min(ty, cy + gh_ / 2 + 4 * K.k)
        doc = self.doc
        # where zoom lines fan out under a row of labels, the labels keep clear of them
        halo = self.st.bg if (self.spec.get("arrangement") == "zoom" and self.st.card != "tint") else None
        w = it.get("_lw") or w
        if it["label"]:
            lab = self.ctx.label(it["id"], it["label"])
            lines = _c8_wrap(lab, w - 2, K.lab, bool(it.get("bold")))
            name = doc.text(cx, ty, "\n".join(lines), size=K.lab, baseline="top", eid=f"lbl-{it['id']}",
                            weight="bold" if it.get("bold") else None, halo=halo, max_w=w - 2,
                            color=_c7_ink(self, it.get("label_color")))
            doc.add("items", _c8_runs(name, [(k_, f'fill="{_c7_ink(self, v_)}"') for k_, v_ in (
                it.get("label_colors") or {}).items() if _c7_ink(self, v_)]))
            ty += len(lines) * K.lab * 1.2 + 2 * K.k
        if it["sub"]:
            lines = _c8_wrap(it["sub"], w - 2, K.sub, bool(it.get("sub_bold")))
            doc.add("items", doc.text(cx, ty, "\n".join(lines), size=K.sub, baseline="top",
                                      color=_c7_ink(self, it.get("sub_color")) or (
                                          self.st.ink if self.st.card == "plain" else self.st.muted),
                                      weight="bold" if it.get("sub_bold") else None,
                                      eid=f"sub-{it['id']}", halo=halo))
            ty += len(lines) * K.sub * 1.2
        if it.get("arrow"):              # a long thin arrow under the caption, pointing right (an effect, a flow)
            ac = S.resolve_color(it.get("arrow_color"), self.st, "accent_2") if self.st.fill != "none" \
                else self.st.ink
            ay = ty + 3 * K.k
            doc.add("items", f'<g id="{esc(it["id"])}-arrow" class="sc-el sc-item-arrow" data-kind="arrow">'
                             f'<path d="M{f(cx - w * .46)},{f(ay)} L{f(cx + w * .46 - 2 * K.k)},{f(ay)}" '
                             f'{doc.line_paint(ac, K.line * 1.5)} marker-end="{doc.marker("arrow", ac)}"/></g>')

    def _assembly(self, p, it, cx, cy, bw, bh):
        """A complex as its named parts, drawn against one another: each a rounded body in its own colour with
        its name on it, alternately a little higher and lower so the whole reads as one docked assembly."""
        K, st, doc = self.K, self.st, self.doc
        cx, cy = self.ctx.at(it["id"], cx, cy)
        parts = it["assembly"]
        size = K.lab * .95
        h = max(size * 1.9, min(bh * .62, 24 * K.k))
        if any(_c8_shaped(q) for q in parts):        # parts with outlines of their own: taller, to show them
            h = max(size * 2.6, min(bh * .8, 31 * K.k))
        ws = [max(measure(q["label"], size, True) + size * 1.1, h * .95) for q in parts]
        k = min(1.0, bw * .96 / sum(ws))
        ws = _c8_part_widths(parts, ws, k, bw * .96, size, h)
        # one type size for the whole assembly: the largest at which every name stays inside its own part
        fit = min((w_ - size * .45) / max(measure(q["label"], 1, True), .01) for q, w_ in zip(parts, ws))
        if fit < K.lab * .6:             # names that could not be read: the page is too full for this scale
            doc.tight = f'the assembly "{it["label"] or it["id"]}"'
        size = max(K.lab * .6, min(size, fit))
        roles = ("accent_2", "highlight", "accent", "enzyme", "kinase", "tissue")
        line = st.fill == "none"
        x = cx - sum(ws) / 2
        body = ""
        for i, (q, w_) in enumerate(zip(parts, ws)):
            pid = f"{it['id']}-part{i + 1}"
            col = self.ctx.color(pid, q.get("color"), roles[i % len(roles)])
            hh = h * (1 if i % 2 == 0 else .8)
            yy = cy - hh / 2 + (h * .1 if i % 2 else -h * .04)
            rx = hh * (.5 if i % 2 else .28)
            lap = 0 if i == 0 else min(w_ * .12, 2.5 * K.k)     # each sits a little into the one before it
            if _c8_shaped(q):            # its own outline, docked into the part before it
                lap = 0 if i == 0 else _c8_dock(q, w_, h)
                yy, hh = cy + (h * .06 if i % 2 else -h * .03) - h / 2, h
                shape = _c8_part_shape(self, q, x - lap, yy + hh / 2, w_ + lap, hh, col)
                if i + 1 < len(parts) and _c8_shaped(parts[i + 1]):      # (its name on what shows of it)
                    own = lap
                    lap += _c8_dock(parts[i + 1], ws[i + 1], h)
                    lap = min(lap, w_ + 2 * own - measure(q["label"], size, True) - size * .5)
            else:
                shape = (f'<rect x="{f(x - lap)}" y="{f(yy)}" width="{f(w_ + lap)}" height="{f(hh)}" rx="{f(rx)}" '
                         f'{doc.paint(col, "linear", fill_alpha=1)}/>')
            body += (f'<g id="{esc(pid)}" class="sc-el sc-part" data-kind="part" data-label="{esc(q["label"])}">'
                     + shape + doc.text(x + (w_ - lap) / 2, yy + hh / 2, q["label"], size=size, weight="bold",
                                color=st.ink if line else S.text_on(col, st), eid=f"lbl-{pid}") + '</g>')
            x += w_
        doc.add("items", f'<g id="{esc(it["id"])}" class="sc-el sc-item sc-assembly" data-kind="item" '
                         f'data-label="{esc(it["label"])}">{body}</g>')
        doc.box(it["id"], cx - sum(ws) / 2, cy - h * .6, sum(ws), h * 1.2, kind="item", label=it["label"])
        return sum(ws), h * 1.2

    def _meter(self, p, it, cx, cy, bw, bh):
        """A level on a scale: a track from low to high that deepens along its length, a marker at the level, the
        two ends named in small type."""
        K, st, doc = self.K, self.st, self.doc
        cx, cy = self.ctx.at(it["id"], cx, cy)
        col = self.ctx.color(it["id"], it.get("color"), "inhibit")
        lo, hi = it.get("meter_ends") or ["Low", "High"]
        if it.get("meter_style") == "vertical":      # upright: low at the foot, high at the top, the marker beside
            es = K.sub * .92
            tw_ = max(2.6 * K.k, min(bw * .3, 5 * K.k))
            nh, nl = len(wrap(hi, bw * 1.6, es)), len(wrap(lo, bw * 1.6, es))     # (long end names wrap)
            hh = max(16 * K.k, min(bh - (nh + nl) * es * 1.3, 60 * K.k))
            line = st.fill == "none"
            y0 = cy - hh / 2 + (nh - nl) * es * .59
            n = 12
            body = ""
            for i in range(n):
                body += (f'<rect x="{f(cx - tw_ / 2)}" y="{f(y0 + i * hh / n)}" width="{f(tw_)}" '
                         f'height="{f(hh / n + .2)}" '
                         f'fill="{st.bg if line else S.mix(col, st.bg, .18 + .7 * i / (n - 1))}"/>')
            body += (f'<rect x="{f(cx - tw_ / 2)}" y="{f(y0)}" width="{f(tw_)}" height="{f(hh)}" fill="none" '
                     f'stroke="{st.ink if st.card != "tint" or line else S.darker(col, .2)}" '
                     f'stroke-width="{f(K.line * .6)}"/>')
            my = y0 + hh * (1 - max(.03, min(.97, it["meter"])))
            body += (f'<path d="M{f(cx + tw_ * .3)},{f(my)} L{f(cx + tw_ * 1.6)},{f(my - tw_ * .75)} '
                     f'L{f(cx + tw_ * 1.6)},{f(my + tw_ * .75)} Z" fill="{st.ink}"/>')
            body += doc.text(cx, y0 - es * .3 - nh * es * 1.18, hi, size=es, color=st.ink, eid=f"{it['id']}-high",
                             max_w=bw * 1.6, baseline="top")
            body += doc.text(cx, y0 + hh + es * .3, lo, size=es, color=st.ink, eid=f"{it['id']}-low",
                             max_w=bw * 1.6, baseline="top")
            doc.add("items", f'<g id="{esc(it["id"])}" class="sc-el sc-item sc-meter sc-meter-vertical" '
                             f'data-kind="item" data-label="{esc(it["label"])}">{body}</g>')
            doc.box(it["id"], cx - tw_ * 1.6, y0 - nh * es * 1.3, tw_ * 3.2, hh + (nh + nl) * es * 1.3, kind="item",
                    label=it["label"])
            return tw_ * 3.2, hh + (nh + nl) * es * 1.3
        w = min(bw * .86, 70 * K.k)
        th = max(2.6 * K.k, min(bh * .22, 5 * K.k))
        x0 = cx - w / 2
        line = st.fill == "none"
        y = cy - K.sub * .55
        n = 12
        body = ""
        for i in range(n):               # the scale deepens from pale to full in steps (flat fills, no gradient)
            body += (f'<rect x="{f(x0 + i * w / n)}" y="{f(y - th / 2)}" width="{f(w / n + .2)}" height="{f(th)}" '
                     f'fill="{st.bg if line else S.mix(col, st.bg, .88 - .7 * i / (n - 1))}"/>')
        body += (f'<rect x="{f(x0)}" y="{f(y - th / 2)}" width="{f(w)}" height="{f(th)}" fill="none" '
                 f'stroke="{st.ink if st.card != "tint" or line else S.darker(col, .2)}" '
                 f'stroke-width="{f(K.line * .6)}"/>')
        mx = x0 + w * max(.03, min(.97, it["meter"]))
        body += (f'<path d="M{f(mx)},{f(y + th * .2)} L{f(mx - th * .75)},{f(y - th * 1.35)} '
                 f'L{f(mx + th * .75)},{f(y - th * 1.35)} Z" fill="{st.ink}"/>')
        es = K.sub * .92                   # long end names wrap under their own half of the track
        nl = max(len(wrap(t_, w * .47, es)) for t_ in (lo, hi))
        body += doc.text(x0, y + th / 2 + K.sub * .3, lo, size=es, anchor="start", color=st.ink, baseline="top",
                         eid=f"{it['id']}-low", max_w=w * .47)
        body += doc.text(x0 + w, y + th / 2 + K.sub * .3, hi, size=es, anchor="end", color=st.ink, baseline="top",
                         eid=f"{it['id']}-high", max_w=w * .47)
        doc.add("items", f'<g id="{esc(it["id"])}" class="sc-el sc-item sc-meter" data-kind="item" '
                         f'data-label="{esc(it["label"])}">{body}</g>')
        h = th * 2.4 + K.sub * 1.5 + (nl - 1) * es * 1.18
        doc.box(it["id"], x0, y - th * 1.4, w, h, kind="item", label=it["label"])
        return w, h

    def _words(self, p, it, cx, cy, bw, bh):
        """Words where a drawing would be: in a keyline box (an outcome, a readout named, not drawn) or plain."""
        K, st, doc = self.K, self.st, self.doc
        cx, cy = self.ctx.at(it["id"], cx, cy)
        txt = self.ctx.label(it["id"], it["words"])
        lines = wrap(txt, max(20 * K.k, bw - 2 * K.pad), K.lab)
        w = max(measure(l_, K.lab) for l_ in lines) + (2 * K.pad if it.get("boxed") else 0)
        h = len(lines) * K.lab * 1.2 + (K.pad * 1.3 if it.get("boxed") else 0)
        body = ""
        if it.get("boxed"):
            line = st.fill == "none"
            col = self.ctx.color(it["id"], it.get("color"), "neutral") if it.get("color") else None
            fill = "none" if line else (S.mix(col, st.bg, .82) if col else
                                        st.bg if st.card != "tint" else S.mix(st.muted, st.bg, .86))
            body += (f'<rect x="{f(cx - w / 2)}" y="{f(cy - h / 2)}" width="{f(w)}" height="{f(h)}" '
                     f'rx="{f(K.r * .7)}" fill="{fill}" '
                     f'stroke="{st.ink if st.card != "tint" or line else S.mix(st.muted, st.bg, .3)}" '
                     f'stroke-width="{f(K.line * .7)}"/>')
        body += doc.text(cx, cy, "\n".join(lines), size=K.lab, color=st.ink, eid=f"lbl-{it['id']}")
        if it.get("step"):
            body += self._step(cx - w / 2 - K.head * .9, cy, it["step"], K.head * .66)
        if it.get("mark"):
            body += self._mark(it["mark"], cx + w / 2 + 2 * K.k, cy - h / 2, 10 * K.k, it.get("mark_color"))
        doc.add("items", f'<g id="{esc(it["id"])}" class="sc-el sc-item sc-words" data-kind="item" '
                         f'data-label="{esc(txt)}">{body}</g>')
        doc.box(it["id"], cx - w / 2, cy - h / 2, w, h, kind="item", label=txt)
        return w, h

    def _score(self, p, it, cx, cy, bw, bh):
        """A cell that holds a score and no drawing: "+++", "-", "42%" in bold, or an up / down / check / cross."""
        K, st, doc = self.K, self.st, self.doc
        cx, cy = self.ctx.at(it["id"], cx, cy)
        if it.get("score"):
            txt = self.ctx.label(it["id"] + "-score", it["score"])
            big = K.head * 1.35 * (it.get("size") or 1)
            size = min(big, bh * .95, big * (bw / max(1.0, measure(txt, big, True))))
            col = S.resolve_color(it.get("color"), st, "accent") if it.get("color") else st.ink
            body = doc.text(cx, cy, txt, size=size, weight="bold", color=col, eid=f"{it['id']}-score")
            w, h = measure(txt, size, True), size
        else:
            s = min(bh * .7, bw * .5, 18 * K.k)
            mk = it["mark"]
            role = MARKS.get(mk, ("", "accent"))[1]
            body = _mark_svg(doc, mk, cx, cy, s, S.resolve_color(it.get("mark_color") or it.get("color"), st, role))
            w, h = _mark_w(mk, s), s
        doc.add("items", f'<g id="{esc(it["id"])}" class="sc-el sc-item sc-score" data-kind="item" '
                         f'data-label="{esc(it.get("score") or it.get("mark") or "")}">{body}</g>')
        doc.box(it["id"], cx - w / 2, cy - h / 2, w, h, kind="item", label=it.get("score") or it.get("mark") or "")
        return w, h

    def _scene(self, p, it, cx, cy, bw, bh):
        """A small scene: a frame with kinds of cells scattered in it (the same places every time: the scatter is
        seeded by the item's id), a lining of cells along one side, and at most two zones with their own tints."""
        K, st, doc = self.K, self.st, self.doc
        sc = it["scene"]
        frame = sc["frame"]
        w, h = self._gsize(it, bw, bh)
        cx, cy = self.ctx.at(it["id"], cx, cy)
        zs = sc.get("zones") or []
        side = bool(zs) and sc.get("split") == "vertical"
        # an element as the frame, with two zones: the halves of the PANEL behind it carry the zones' colours and
        # names, and the element fills the panel
        halves = self._sc_halves(p, it, cx, cy, bw, bh) if frame == "glyph" and len(zs) == 2 else None
        if halves:
            cx, cy, w, h = halves["frame"]
        x0, y0 = cx - w / 2, cy - h / 2
        full = (x0, y0, w, h)
        top_h = K.head * 1.45 if side and not halves and any(z["label"] for z in zs) else 0
        bot_h = K.lab * 1.6 if side and not halves and any(z.get("result") for z in zs) else 0
        y0, h = y0 + top_h, h - top_h - bot_h
        cy = y0 + h / 2
        line = st.fill == "none"
        lw = K.line * .8
        out = []
        lin = sc.get("lining")
        lh = 0
        if lin:
            lg = G.find(lin["glyph"]) or G.GLYPHS["epithelial_cell"]
            lh = min(h * .3, (w / lin["count"]) * lg.h / lg.w)
        seats = bool(lin) and any(c.get("on") for c in sc["contents"])
        if seats and frame == "vessel":      # cells seated on the stroma, or crossing to it: the vessel stands clear
            lh = min(h * .2, lh)
        # a vessel's lining sits outside its wall (a stroma under the vessel); any other frame holds its lining
        fh = h - (lh * 1.25 if frame == "vessel" else 0)
        if seats and frame == "vessel":
            fh = min(h * .44, w * .16)        # (no taller than a fifth of its length, however tall the panel)
        fy0 = y0 + (lh * 1.25 if frame == "vessel" and lin and lin["side"] == "top" else 0)
        base = self.ctx.color(it["id"], it.get("color"), "cell")
        # a colour given as a hex is the fill itself; a role (or none) gives a pale tint of that role
        own = str(it.get("color") or "").startswith("#") and "color" not in self.ctx.o(it["id"])

        def wash(t):
            return base if own else S.mix(base, st.bg, t)
        fg = G.find(sc.get("frame_glyph") or "") if frame == "glyph" else None
        if frame == "glyph" and not fg:
            frame = "cell"                # (an element this engine does not draw yet: a plain cell)
        ell = frame in ("circle", "cell", "glyph")
        # the frame, and the room inside it
        if frame == "glyph":              # any element drawn at the frame's size: the contents keep inside its body
            out.append(G.draw(doc, fg.name, cx, cy, w, h, color=self.ctx.color(it["id"], it.get("color"), fg.role),
                              eid=f"{it['id']}-frame", cls="sc-el sc-glyph", params=sc.get("frame_pose")))
            room = (cx - w * .37, cy - h * .37, w * .74, h * .74)
        elif frame == "vessel":
            wall = S.resolve_color(it.get("color"), st, "accent") if it.get("color") else "#C9656C"
            t = max(1.3 * K.k, fh * .08)
            if not line:
                out.append(f'<rect x="{f(x0)}" y="{f(fy0 + t / 2)}" width="{f(w)}" height="{f(fh - t)}" '
                           f'fill="{S.mix(wall, st.bg, .86)}"/>')
            for yy in (fy0, fy0 + fh - t):
                out.append(f'<rect x="{f(x0)}" y="{f(yy)}" width="{f(w)}" height="{f(t)}" rx="{f(t / 2)}" '
                           f'fill="{st.bg if line else S.mix(wall, st.bg, .25)}" '
                           f'stroke="{st.ink if line else S.darker(wall, .1)}" stroke-width="{f(lw * .6)}"/>')
            room = (x0 + t, fy0 + t * 1.3, w - 2 * t, fh - t * 2.6)
        elif frame == "dish":
            r = min(K.r * 1.5, h * .2)
            rim = st.ink if st.card != "tint" or line else st.muted
            if not line:
                my = y0 + h * .22
                out.append(f'<path d="M{f(x0)},{f(my)} L{f(x0)},{f(y0 + h - r)} Q{f(x0)},{f(y0 + h)} {f(x0 + r)},'
                           f'{f(y0 + h)} L{f(x0 + w - r)},{f(y0 + h)} Q{f(x0 + w)},{f(y0 + h)} {f(x0 + w)},'
                           f'{f(y0 + h - r)} L{f(x0 + w)},{f(my)} Z" fill="{wash(.78)}"/>')
            out.append(f'<path d="M{f(x0)},{f(y0)} L{f(x0)},{f(y0 + h - r)} Q{f(x0)},{f(y0 + h)} {f(x0 + r)},'
                       f'{f(y0 + h)} L{f(x0 + w - r)},{f(y0 + h)} Q{f(x0 + w)},{f(y0 + h)} {f(x0 + w)},'
                       f'{f(y0 + h - r)} L{f(x0 + w)},{f(y0)}" fill="none" stroke="{rim}" '
                       f'stroke-width="{f(lw * 1.2)}" stroke-linecap="round"/>')
            room = (x0 + lw * 2, y0 + h * .26, w - lw * 4, h * .74 - lw * 2)
        elif frame == "room":             # a place: a white box with a grey keyline, its sign on the top edge
            ic = G.find(sc.get("icon") or "")
            ih = min(h * .3, 19 * K.k) if ic else 0    # (its sign: half as large again as a small icon)
            y0, h = y0 + ih * .5, h - ih * .5
            cy = y0 + h / 2
            edge = st.ink if line else S.mix(st.muted, st.bg, .25)
            out.append(f'<rect x="{f(x0)}" y="{f(y0)}" width="{f(w)}" height="{f(h)}" rx="{f(K.r * 1.6)}" '
                       f'fill="{"none" if line else st.bg}" stroke="{edge}" stroke-width="{f(lw * 1.2)}"/>')
            if ic:
                iw = ih * 1.25
                out.append(f'<rect x="{f(cx - iw / 2)}" y="{f(y0 - ih / 2)}" width="{f(iw)}" height="{f(ih)}" '
                           f'rx="{f(ih * .18)}" fill="{st.bg if line else S.mix(st.muted, st.bg, .78)}" '
                           f'stroke="{edge}" stroke-width="{f(lw * .8)}"/>')
                u_ = min(iw * .8 / ic.w, ih * .8 / ic.h)
                out.append(G.draw(doc, ic.name, cx, y0, ic.w * u_, ic.h * u_, color=st.ink,
                                  eid=f"{it['id']}-icon", cls="sc-el sc-glyph"))
            pad_ = K.pad * .6
            room = (x0 + pad_, y0 + ih * .5 + pad_ * .6, w - 2 * pad_, h - ih * .5 - pad_ * 1.4)
        elif ell:
            room = (x0, y0, w, h)
        else:
            room = (x0, y0, w, h)
        zones = sc.get("zones") or []
        holes = []
        horiz = sc.get("split") != "vertical"
        rx_, ry_ = w / 2, h / 2
        if frame == "glyph":
            rx_, ry_ = w * .37, h * .37
        if zones:
            for k_, z in enumerate(zones):
                if frame == "glyph":      # (the element keeps its own fill: the halves are named, not tinted)
                    break
                zc = S.resolve_color(z.get("color"), st, "cell") if z.get("color") else (
                    st.bg if k_ == 0 else S.mix(st.color("nucleus"), st.bg, .62))
                if side and not z.get("color"):       # two states of one cell: a cool half and a warm half
                    zc = S.mix(st.color(PANEL_ROLES[k_]), st.bg, .78)
                if line:
                    zc = "none"
                if ell and horiz:
                    d_ = f'M{f(x0)},{f(cy)} A{f(rx_)},{f(ry_)} 0 0 {1 - k_} {f(x0 + w)},{f(cy)} Z'
                elif ell:
                    d_ = f'M{f(cx)},{f(y0)} A{f(rx_)},{f(ry_)} 0 0 {k_} {f(cx)},{f(y0 + h)} Z'
                elif horiz:
                    d_ = (f'M{f(room[0])},{f(room[1] + k_ * room[3] / 2)} h{f(room[2])} v{f(room[3] / 2)} '
                          f'h{f(-room[2])} Z')
                else:
                    d_ = (f'M{f(room[0] + k_ * room[2] / 2)},{f(room[1])} h{f(room[2] / 2)} v{f(room[3])} '
                          f'h{f(-room[2] / 2)} Z')
                out.append(f'<path class="sc-zone" d="{d_}" fill="{zc}"/>')
        if frame == "tissue":
            fill = "none" if (line or zones) else wash(.8)
            edge = st.ink if (line or st.card == "plain") else S.mix(S.darker(base, .2), st.bg, .3)
            out.append(f'<rect x="{f(x0)}" y="{f(y0)}" width="{f(w)}" height="{f(h)}" rx="{f(K.r)}" fill="{fill}" '
                       f'stroke="{edge}" stroke-width="{f(lw)}"/>')
        elif ell and frame != "glyph":
            fill = "none" if (line or zones) else (wash(.78) if frame == "cell" or own else st.bg)
            edge = st.ink if (line or st.card != "tint" or frame == "circle") else S.darker(base, .25)
            out.append(f'<ellipse cx="{f(cx)}" cy="{f(cy)}" rx="{f(rx_)}" ry="{f(ry_)}" fill="{fill}" '
                       f'stroke="{edge}" stroke-width="{f(lw * (1.6 if frame == "cell" else 1))}"/>')
        if zones:
            if not ell:
                ax, ay, bx, by = ((room[0], cy, room[0] + room[2], cy) if horiz else
                                  (cx, room[1], cx, room[1] + room[3]))
                out.append(f'<path d="M{f(ax)},{f(ay)} L{f(bx)},{f(by)}" {doc.line_paint(st.rule, lw * .8)}/>')
            out.extend(halves["words"] if halves else [])
            for k_, z in enumerate(zones):
                if not z["label"] or halves:
                    continue
                tw = measure(z["label"], K.sub)
                if horiz:
                    tx = x0 + w - (w * .06 if ell else K.pad * .6)
                    ty = cy + (-1 if k_ == 0 else 1) * K.sub * .9
                    out.append(doc.text(tx, ty, z["label"], size=K.sub, anchor="end", color=st.ink,
                                        eid=f"{it['id']}-zone{k_ + 1}"))
                    holes.append((tx - tw, ty - K.sub * .6, tx, ty + K.sub * .6))
                else:                 # side by side: the state's name over its half, its outcome under it
                    tx = cx + (-1 if k_ == 0 else 1) * w * .25
                    zcol = st.ink if (line or st.card != "tint") else self.deep(
                        S.resolve_color(z.get("color"), st, PANEL_ROLES[k_]) if z.get("color")
                        else st.color(PANEL_ROLES[k_]))
                    out.append(doc.text(tx, y0 - top_h * .5, z["label"], size=K.head, color=zcol,
                                        weight="bold" if st.card != "plain" else None,
                                        eid=f"{it['id']}-zone{k_ + 1}"))
            for k_, z in enumerate(zones):
                if side and z.get("result") and not halves:
                    out.append(doc.text(cx + (-1 if k_ == 0 else 1) * w * .25, y0 + h + bot_h * .6, z["result"],
                                        size=K.lab, weight="bold", color=st.ink,
                                        eid=f"{it['id']}-result{k_ + 1}"))
        # the lining: a row of cells along the bottom (or the top), under a vessel or inside any other frame
        keep = None
        if lin:
            n = lin["count"]
            lx0, lw_ = (x0, w) if not ell else (x0 + w * .2, w * .6)
            cw_ = lw_ / n
            ch_ = min(lh, cw_ * lg.h / lg.w)
            ly = (y0 + ch_ / 2 + (K.k if frame != "vessel" else 0)) if lin["side"] == "top" else (
                y0 + h - ch_ / 2 - (K.k if frame != "vessel" else 0))
            lc = S.resolve_color(lin.get("color"), st, lg.role)
            for i in range(n):
                out.append(G.draw(doc, lg.name, lx0 + (i + .5) * cw_, ly, cw_ * .98, ch_, color=lc,
                                  eid=f"{it['id']}-lining-{i + 1}", cls="sc-el sc-glyph"))
            if frame != "vessel":
                keep = (ly - ch_ / 2 - K.k) if lin["side"] == "bottom" else (ly + ch_ / 2 + K.k)
            seat_y = (ly - ch_ / 2) if lin["side"] == "bottom" else (ly + ch_ / 2)
        seat_no = [0]
        if sc.get("name"):               # the frame's own name, written inside it at the left
            nm = self.ctx.label(f"{it['id']}-name", sc["name"])
            nx_, ny_ = room[0] + K.pad * .5 + (w * .1 if ell else 0), room[1] + (
                room[3] / 2 if frame == "vessel" else K.sub * 1.1)
            ncol = st.ink if (line or st.card != "tint") else (
                S.darker(wall, .12) if frame == "vessel" else self.deep(base))
            out.append(doc.text(nx_, ny_, nm, size=K.sub, anchor="start", color=ncol, eid=f"{it['id']}-name"))
            holes.append((nx_ - K.k, ny_ - K.sub * .7, nx_ + measure(nm, K.sub) + K.k, ny_ + K.sub * .7))
        # the regions cells may land in: one, or one per zone
        rooms = []
        for k_ in range(2 if zones else 1):
            x_, y_, w_, h_ = room
            if zones and horiz:
                y_, h_ = y_ + k_ * h_ / 2, h_ / 2
            elif zones:
                x_, w_ = x_ + k_ * w_ / 2, w_ / 2
            if keep is not None and lin["side"] == "bottom":
                h_ = min(y_ + h_, keep) - y_
            elif keep is not None:
                y_, h_ = max(y_, keep), y_ + h_ - max(y_, keep)
            rooms.append((x_, y_, w_, max(h_, 1)))
        rng = random.Random(zlib.crc32(str(it["id"]).encode()))

        def inside(px, py, m, hs=None):
            if any(a_ - m < px < b_ + m and c_ - m < py < d_ + m for a_, c_, b_, d_ in (holes if hs is None else hs)):
                return False             # a zone's name sits here
            if not ell:
                return True
            m += min(rx_, ry_) * .16     # (clear of a round frame's outline, not against it)
            return ((px - cx) / max(1e-6, rx_ - m)) ** 2 + ((py - cy) / max(1e-6, ry_ - m)) ** 2 <= 1
        drawn = []
        mids = [(ci, c) for ci, c in enumerate(sc["contents"]) if _zone(c) == 2]
        for j, (ci, c) in enumerate(mids):      # across the divide: at the middle, the others keep clear of it
            gg = _c8_long(G.find(c["glyph"]) or G.GLYPHS["round_cell"], c)
            s_ = min(h * .3, w * .22) * c["size"]
            u = s_ / math.sqrt(gg.w * gg.h)
            my = cy + (j - (len(mids) - 1) / 2) * s_ * 1.3
            mx_ = cx
            if c.get("at"):                  # (given its place: there, across the divide or beside it)
                mx_, my = x0 + c["at"][0][0] * w, y0 + c["at"][0][1] * h
            drawn.append((my, mx_, ci, s_))
            holes.append((mx_ - gg.w * u / 2, my - gg.h * u / 2, mx_ + gg.w * u / 2, my + gg.h * u / 2))
        fixed = []                           # members given a place: [x, y] in the frame, 0 to 1
        words_ = list(holes)                 # (the names and the middle members: no member may ever lie on them)
        for k_, (x_, y_, w_, h_) in enumerate(rooms):
            kinds = [c for c in sc["contents"] if _zone(c) == k_]
            n_all = sum(c["count"] for c in kinds)
            n = sum(max(0, c["count"] - len(c.get("at") or [])) for c in kinds if not (c.get("on") and seats))
            if not n_all:
                continue
            area = w_ * h_ * (.72 if ell else 1)
            airy = bool(sc.get("links")) or (not self.spec.get("legend") and any(c["label"] for c in kinds))
            # (a member drawn small takes a small share of the room, so the rest grow with their frame)
            n_eff = max(1.0, sum(c["count"] * min(1.0, c["size"]) ** 2 for c in kinds
                                 if not (c.get("on") and seats)))
            s_fix = min(math.sqrt(area * (.2 if airy else .34) / n_eff), h_ * (.4 if airy else .55), w_ * .3,
                        32 * K.k) * self.ctx.scale(it["id"])
            for ci, c in enumerate(sc["contents"]):
                if _zone(c) != k_:
                    continue
                for j, (ax_, ay_) in enumerate((c.get("at") or [])[:c["count"]]):
                    px, py = x0 + ax_ * w, y0 + ay_ * h
                    fixed.append((px, py, ci, s_fix, j + 1))
                    r_ = s_fix * c["size"] * (.6 if not c.get("emits") else 1.25)     # (and its cloud of dots)
                    holes.append((px - r_, py - r_, px + r_, py + r_))
                if c.get("on") and seats and k_ == 0:
                    # seated on the lining, or crossing the vessel's wall toward it (some already past it)
                    n_on = c["count"] - len((c.get("at") or [])[:c["count"]])
                    r_ = s_fix * c["size"] / 2
                    for j in range(n_on):
                        slot_ = self._sc_seat(seat_no, lin["count"])
                        seat_no[0] += 1
                        px = lx0 + (slot_ + .5) * cw_
                        if c["on"] == "lining" or frame != "vessel":
                            py = seat_y - r_ * .82 if lin["side"] == "bottom" else seat_y + r_ * .82
                        else:
                            wall_y = fy0 + fh - t / 2 if lin["side"] == "bottom" else fy0 + t / 2
                            py = wall_y if j % 2 == 0 else (wall_y + seat_y) / 2 + (
                                -r_ * .3 if lin["side"] == "bottom" else r_ * .3)
                            px += cw_ * .5
                        fixed.append((px, py, ci, s_fix, len(c.get("at") or []) + j + 1))
            if not n:
                continue
            which = [ci for ci, c in enumerate(sc["contents"]) if _zone(c) == k_ and not (c.get("on") and seats)
                     for _ in range(max(0, c["count"] - len(c.get("at") or [])))]
            if any(c.get("names") for c in kinds):
                # individuals with a letter each (people in a room): an even grid read row by row, kind after kind
                g0 = G.find(kinds[0]["glyph"]) or G.GLYPHS["round_cell"]
                asp = g0.w / g0.h
                if ell:
                    x_, y_, w_, h_ = x_ + w_ * .14, y_ + h_ * .14, w_ * .72, h_ * .72
                best = (0, 1)
                for cols in range(1, n + 1):
                    rows_ = -(-n // cols)
                    gh_ = min(h_ / (rows_ * 1.18), w_ / (cols * (asp + .62)))
                    if gh_ > best[0] + 1e-6:
                        best = (gh_, cols)
                gh_, cols = best
                gh_ = min(gh_, 30 * K.k, h_ * .8) * self.ctx.scale(it["id"])
                rows_ = -(-n // cols)
                cw_g, ch_g = gh_ * (asp + .62), gh_ * 1.18
                s = gh_ * math.sqrt(asp)
                for i, ci in enumerate(which):
                    r_, c_ = divmod(i, cols)
                    in_row = min(cols, n - r_ * cols)
                    px = x_ + w_ / 2 + (c_ - (in_row - 1) / 2) * cw_g - gh_ * .2
                    py = y_ + h_ / 2 + (r_ - (rows_ - 1) / 2) * ch_g
                    drawn.append((r_ * 1e6 + px, px, ci, s, py))
                continue
            # arrows between the kinds, or names under them, need air: smaller cells, set well apart
            s = s_fix
            pts = []
            for _ in range(14):
                d = s * (1.45 if airy else 1.2)
                pts = []
                r_ = 0
                yy = y_ + d * .56
                while yy <= y_ + h_ - d * .5:
                    xx = x_ + d * (.56 if r_ % 2 == 0 else 1.06)
                    while xx <= x_ + w_ - d * .5:
                        px, py = xx + rng.uniform(-.1, .1) * d, yy + rng.uniform(-.08, .08) * d
                        if inside(px, py, s * .56):
                            pts.append((px, py))
                        xx += d
                    yy += d * .92
                    r_ += 1
                if len(pts) >= n:
                    break
                s *= .9
            if len(pts) < n:             # the placed members hold the ground: the free places left between them
                pts, s = _c9_scatter(n, (x_, y_, w_, h_), lambda qx, qy, m_: inside(qx, qy, m_, words_),
                                     [(q[0], q[1], q[3] * sc["contents"][q[2]]["size"] * .4) for q in fixed],
                                     s_fix, rng)
            rng.shuffle(pts)
            if airy and len(pts) > n:    # the n places farthest from one another
                far = [min(pts, key=lambda q: abs(q[0] - (x_ + w_ / 2)) + abs(q[1] - (y_ + h_ / 2)))]
                while len(far) < n:
                    far.append(max((q for q in pts if q not in far),
                                   key=lambda q: min(math.hypot(q[0] - o[0], q[1] - o[1]) for o in far)))
                pts = far
            rng.shuffle(which)
            pts = pts[:n]
            lk = [(l_["a"], l_["b"]) for l_ in sc.get("links") or [] if l_["a"] != l_["b"]]
            if lk and len(pts) == len(which):
                # kinds joined by an arrow (or in contact) take neighbouring places: swap while it shortens them
                def span(asg):
                    tot = 0.0
                    for a_, b_ in lk:
                        pa = [pts[i] for i, c_ in enumerate(asg) if c_ == a_]
                        pb = [pts[i] for i, c_ in enumerate(asg) if c_ == b_]
                        if pa and pb:
                            tot += min(math.hypot(q[0] - o[0], q[1] - o[1]) for q in pa for o in pb)
                    return tot
                best_ = span(which)
                for _ in range(4):
                    moved = False
                    for i in range(len(which)):
                        for j in range(i + 1, len(which)):
                            if which[i] == which[j]:
                                continue
                            which[i], which[j] = which[j], which[i]
                            c_ = span(which)
                            if c_ < best_ - 1e-6:
                                best_, moved = c_, True
                            else:
                                which[i], which[j] = which[j], which[i]
                    if not moved:
                        break
            for (px, py), ci in zip(pts, which):
                drawn.append((py, px, ci, s))
        # every member: where it is, how big, which kind
        mem, seen, places = [], {}, {}
        placed = [(py, px, ci, s, None, True) for px, py, ci, s, _j in sorted(fixed, key=lambda q: (q[2], q[4]))]
        for py, px, ci, s, *at in placed + sorted(drawn):
            pinned = len(at) == 2
            py = at[0] if at and not pinned else py     # (a named one sorts by its place in the reading order)
            c = sc["contents"][ci]
            gg = _c8_long(G.find(c["glyph"]) or G.GLYPHS["round_cell"], c)
            u = s * c["size"] / math.sqrt(gg.w * gg.h) * _c7_body_gain(sc, ci, gg) * _c8_vary(c, seen.get(ci, 0))
            seen[ci] = seen.get(ci, 0) + 1
            eid = f"{it['id']}-{ci + 1}-{seen[ci]}"
            px, py = self.ctx.at(eid, px, py)
            r_m = max(gg.w, gg.h) * u / 2
            if ell and (c["size"] > 1.1 or pinned) and "dx" not in self.ctx.o(eid):
                # (one given its place keeps it: only its middle must lie in the frame, so it may lap the edge)
                ex_, ey_, in_ = (w * .47, h * .47, .25) if pinned else (rx_, ry_, .9)
                if pinned and (c.get("receptors") or (c.get("pose") or {}).get("receptors")):
                    # (one that carries receptors: their tips inside the outline, with air between)
                    ex_, ey_, in_ = rx_ - _c9_rim(K, lw), ry_ - _c9_rim(K, lw), 1.0
                for _ in range(14):      # a large one near the rim of a round frame: back inside
                    qx_, qy_ = max(1e-6, ex_ - r_m * in_), max(1e-6, ey_ - r_m * in_)
                    if ((px - cx) / qx_) ** 2 + ((py - cy) / qy_) ** 2 <= 1:
                        break
                    px, py = px + (cx - px) * .07, py + (cy - py) * .07
            mem.append({"x": px, "y": py, "ci": ci, "k": seen[ci], "gg": gg, "u": u, "eid": eid, "r": r_m,
                        "pinned": pinned})
        links = sc.get("links") or []
        for ln in links:                 # in contact: the nearer of the pair is drawn against the other
            if not ln.get("touching"):
                continue
            pr = sorted((math.hypot(a_["x"] - b_["x"], a_["y"] - b_["y"]), i, j) for i, a_ in enumerate(mem)
                        for j, b_ in enumerate(mem) if a_["ci"] == ln["a"] and b_["ci"] == ln["b"] and i != j)
            if not pr:
                continue
            na, nb = (sum(1 for m_ in mem if m_["ci"] == ln[k_]) for k_ in ("a", "b"))
            used, todo = set(), []
            for dist, i, j in pr:           # the nearest pair; each with its own when the two kinds match in number
                if i not in used and j not in used and (not todo or (na == nb and ln["a"] != ln["b"])):
                    used.update((i, j))
                    todo.append((dist, i, j))
            for dist, i, j in todo:
                a_, b_ = mem[i], mem[j]
                want = (min(a_["gg"].w, a_["gg"].h) * a_["u"] + min(b_["gg"].w, b_["gg"].h) * b_["u"]) / 2 * .96
                if ln.get("receptors"):     # the tips of the two receptors meet (a cell with one: radius 37 in 100)
                    want = sum(min(m_["gg"].w, m_["gg"].h) * m_["u"] * (.37 + (.12 * _sc_rec_size(r_) if r_ else .02))
                               for m_, r_ in zip((a_, b_), ln["receptors"]))
                if dist > want and dist > 1e-6:
                    ux, uy = (a_["x"] - b_["x"]) / dist, (a_["y"] - b_["y"]) / dist
                    free_a, free_b = ("dx" not in self.ctx.o(m_["eid"]) for m_ in (a_, b_))
                    # (the second is pulled to the first, also when both were given a place)
                    if free_b and (a_.get("pinned") or not b_.get("pinned")):
                        b_["x"], b_["y"] = b_["x"] + ux * (dist - want), b_["y"] + uy * (dist - want)
                    elif free_a:
                        a_["x"], a_["y"] = a_["x"] - ux * (dist - want), a_["y"] - uy * (dist - want)
            ln["_pair"] = (mem[todo[0][1]]["eid"], mem[todo[0][2]]["eid"])
            ln["_pairs"] = [(i, j) for _d, i, j in todo]
        for ln in links:                 # the receptor of each that meets the other's at the contact
            rc = ln.get("receptors")
            for i, j in (ln.get("_pairs") or []) if rc else []:
                a_, b_ = mem[i], mem[j]
                for m_, o_, r_ in ((a_, b_, rc[0]), (b_, a_, rc[1])):
                    if r_:
                        deg = _sc_angle(o_["x"] - m_["x"], o_["y"] - m_["y"])
                        m_.setdefault("recs", []).append(dict(r_, angle=round(deg, 1), size=_sc_rec_size(r_)))
        for m in mem:
            if m.get("recs"):
                c_ = sc["contents"][m["ci"]]
                own_ = c_.get("receptors") or (c_.get("pose") or {}).get("receptors") or []
                own_ = [dict(q) if isinstance(q, dict) else q for q in own_] if isinstance(own_, list) else []
                for r_ in m["recs"]:     # (one it already carries under that name is turned to the contact)
                    q = next((q for q in own_ if isinstance(q, dict)
                              and str(q.get("name", "")).lower() == r_["name"].lower()), None)
                    if q:
                        q["angle"] = r_["angle"]
                        q["size"] = r_["size"]
                        r_.update({k_: v_ for k_, v_ in q.items() if k_ in ("color", "shape")})
                    else:
                        own_.append(r_)
                m["pose"] = {"receptors": own_}
            elif sc["contents"][m["ci"]].get("receptors"):
                m["pose"] = {"receptors": sc["contents"][m["ci"]]["receptors"]}
        for m in mem:
            c, gg, u = sc["contents"][m["ci"]], m["gg"], m["u"]
            own_c = c["colors"][m["k"] - 1] if m["k"] <= len(c.get("colors") or []) else c.get("color")
            m["col"] = col = self.ctx.color(m["eid"], own_c, gg.role)
            pose = dict(c.get("pose") or {}, **(m.get("pose") or {}))
            if c.get("angle"):
                pose["rotate"] = c["angle"]
            out.append(_c8_flat(doc, c.get("flat"), lambda: G.draw(
                doc, gg.name, m["x"], m["y"], gg.w * u, gg.h * u, eid=m["eid"],
                cls="sc-el sc-glyph", color=col, params=pose or None)))
            if c.get("emits"):           # what the member secretes or sheds: small dots scattered round it
                em = c["emits"]
                ec = self.ctx.color(m["eid"] + "-emits", em.get("color"), "accent")
                seed = sum(ord(ch) for ch in m["eid"]) * .37
                rd = max(1.0 * K.k, min(m["r"] * .085, 2.2 * K.k))
                dots = []
                # a close cloud that follows the member's own outline (a rod's is long and low), not a wide ring
                ea, eb = gg.w * u / 2, gg.h * u / 2
                pad = max(rd * 3, min(ea, eb) * .45)
                spread_ = em.get("spread") or 1
                reach = pad * (.55 + 1.5 * spread_)
                for q in range(em["count"]):
                    ang = seed + q * 2.39996
                    # (how far out: scattered, not in step with the angle, so the dots make a cloud, not a ring)
                    out_ = pad * (.55 + 1.5 * spread_ * ((math.sin(q * 12.9898 + seed) * 43758.5453) % 1))
                    dx_, dy_ = _c8_turned(m["x"], m["y"], (ea + out_) * math.cos(ang), (eb + out_) * math.sin(ang),
                                          c.get("angle"))
                    dots.append(f'<circle cx="{f(dx_)}" cy="{f(dy_)}" '
                                f'r="{f(rd)}" fill="{ec if st.fill != "none" else st.bg}" '
                                f'stroke="{S.darker(ec, .3) if st.fill != "none" else st.ink}" '
                                f'stroke-width="{f(K.line * .45)}"/>')
                lab_ = ""
                if c.get("angle"):       # (a turned member: its cloud's reach to the sides, above and below)
                    ta_ = math.radians(c["angle"])
                    ea, eb = (math.hypot(ea * math.cos(ta_), eb * math.sin(ta_)),
                              math.hypot(ea * math.sin(ta_), eb * math.cos(ta_)))
                if em.get("label"):
                    ex_, ey_, ea_ = {"top": (m["x"], m["y"] - eb - reach - K.sub * .75, "middle"),
                                     "left": (m["x"] - ea - reach - K.k, m["y"], "end"),
                                     "right": (m["x"] + ea + reach + K.k, m["y"], "start")}.get(
                        em.get("side"), (m["x"], m["y"] + eb + reach + K.sub * .75, "middle"))
                    lab_ = doc.text(ex_, ey_, em["label"], size=K.sub, anchor=ea_,
                                    weight="bold" if em.get("bold") else None,
                                    color=st.ink, eid=f'lbl-{m["eid"]}-emits')
                dots.append(_c7_emit_arrows(self, sc, m, mem, em, ea + reach, eb + reach, ec))
                out.append(f'<g id="{esc(m["eid"])}-emits" class="sc-el sc-emits" data-kind="emits" '
                           f'data-label="{esc(em.get("label") or "")}">{"".join(dots)}{lab_}</g>')
                m["r"] = max(ea, eb) + reach          # labels and arrows keep clear of the cloud
            places.setdefault(m["ci"], []).append((m["x"], m["y"], m["r"]))
        # what a label must keep clear of: the members, the arrows, the labels already set
        taken, trail = list(holes), []

        def framed(bx):                  # the words stay inside the frame
            if frame == "none":
                return True
            if not ell:
                return (bx[0] >= full[0] + K.k and bx[2] <= full[0] + full[2] - K.k and bx[1] >= y0 + K.k * .5
                        and bx[3] <= y0 + h - K.k * .5)
            return all(((qx - cx) / (rx_ - K.k)) ** 2 + ((qy - cy) / (ry_ - K.k)) ** 2 <= 1
                       for qx in (bx[0], bx[2]) for qy in (bx[1], bx[3]))

        def clear(bx, skip=None, pad=0.0, own=None):
            x_a, y_a, x_b, y_b = bx
            if not framed(bx):
                return False
            for m_ in mem:
                if m_ is skip:
                    continue
                nx_, ny_ = max(x_a, min(m_["x"], x_b)), max(y_a, min(m_["y"], y_b))
                if math.hypot(nx_ - m_["x"], ny_ - m_["y"]) < m_["r"] * .82 + pad:
                    return False
            if any(x_a - 1 < qx < x_b + 1 and y_a - 1 < qy < y_b + 1 for o_, qx, qy in trail if o_ != own):
                return False
            return not any(x_a < t_[2] and t_[0] < x_b and y_a < t_[3] and t_[1] < y_b for t_ in taken)

        def cost(bx, skip=None):
            """How badly a label would sit here: what it covers of other labels, members and arrows, and far
            more when it leaves the frame. Used only when no place is clear."""
            x_a, y_a, x_b, y_b = bx
            c_ = 0.0 if framed(bx) else 1e4
            for t_ in taken:                 # (words on words are the worst: far dearer than words on a cell)
                c_ += 40 * max(0.0, min(x_b, t_[2]) - max(x_a, t_[0])) * max(0.0, min(y_b, t_[3]) - max(y_a, t_[1]))
            for m_ in mem:
                if m_ is not skip:
                    nx_, ny_ = max(x_a, min(m_["x"], x_b)), max(y_a, min(m_["y"], y_b))
                    c_ += max(0.0, m_["r"] * .82 - math.hypot(nx_ - m_["x"], ny_ - m_["y"])) * (y_b - y_a)
            return c_ + sum(K.sub for _o, qx, qy in trail if x_a < qx < x_b and y_a < qy < y_b)
        arrows = []
        for n_, ln in enumerate(links):
            # an arrow between two kinds inside: the nearest pair, a gentle curve, its label beside the middle
            if ln.get("touching"):       # no arrow; its label (a step number) beside the point of contact
                lab = self.ctx.label(f"{it['id']}-link{n_ + 1}", ln["label"])
                pr = [m_ for e_ in ln.get("_pair") or () for m_ in mem if m_["eid"] == e_]
                if lab and len(pr) == 2:
                    a_, b_ = pr
                    dist = math.hypot(a_["x"] - b_["x"], a_["y"] - b_["y"]) or 1
                    ux, uy = (b_["x"] - a_["x"]) / dist, (b_["y"] - a_["y"]) / dist
                    qx, qy = (a_["x"] + b_["x"]) / 2, (a_["y"] + b_["y"]) / 2
                    tw = measure(lab, K.sub)
                    ra, rb = (min(m_["gg"].w, m_["gg"].h) * m_["u"] / 2 for m_ in (a_, b_))
                    qx, qy = a_["x"] + ux * dist * ra / (ra + rb), a_["y"] + uy * dist * ra / (ra + rb)

                    def off_body(bx_, m_, r_):
                        nx_, ny_ = max(bx_[0], min(m_["x"], bx_[2])), max(bx_[1], min(m_["y"], bx_[3]))
                        return math.hypot(nx_ - m_["x"], ny_ - m_["y"]) >= r_ * .9
                    tried, found = [], None
                    step = K.sub * .35
                    for k_ in range(2, 16):         # outward from the contact, both sides, the nearest clear place
                        for s_ in (-1, 1):
                            lx, ly = qx - uy * step * k_ * s_, qy + ux * step * k_ * s_
                            bx = (lx - tw / 2, ly - K.sub * .6, lx + tw / 2, ly + K.sub * .6)
                            if not (off_body(bx, a_, ra) and off_body(bx, b_, rb)):
                                continue
                            tried.append((lx, ly, bx))
                            others = [m_ for m_ in mem if m_ is not a_ and m_ is not b_]
                            if (framed(bx) and all(off_body(bx, m_, m_["r"] * .8) for m_ in others)
                                    and not any(bx[0] < t_[2] and t_[0] < bx[2] and bx[1] < t_[3] and t_[1] < bx[3]
                                                for t_ in taken[len(holes):])):
                                found = (lx, ly, bx)
                                break
                        if found:
                            break
                    if not found:
                        found = min(tried, key=lambda q: cost(q[2])) if tried else (
                            qx, qy, (qx - tw / 2, qy - K.sub * .6, qx + tw / 2, qy + K.sub * .6))
                    lx, ly, bx = found
                    taken.append(bx)
                    lid = f"{it['id']}-link{n_ + 1}"
                    out.append(f'<g id="{esc(lid)}" class="sc-el sc-relation" data-kind="link">'
                               + doc.text(lx, ly, lab, size=K.sub, color=st.ink, eid=f"lbl-{lid}") + '</g>')
                continue
            pairs = [(math.hypot(a_[0] - b_[0], a_[1] - b_[1]), a_, b_) for a_ in places.get(ln["a"], [])
                     for b_ in places.get(ln["b"], []) if a_ is not b_]
            if not pairs:
                continue
            if ln.get("divides"):        # two short arrows from one point, one to each daughter
                seen_, body = [], ""
                marks_ = self._c8_marks = getattr(self, "_c8_marks", None) or []
                for dist, a_, b_ in _c9_pairs(pairs, ln["a"] == ln["b"]):
                    if any(a_ is q or b_ is q for q in seen_) or (seen_ and ln["a"] != ln["b"]):
                        continue
                    ux, uy = (b_[0] - a_[0]) / (dist or 1), (b_[1] - a_[1]) / (dist or 1)
                    mx = (a_[0] + ux * a_[2] + b_[0] - ux * b_[2]) / 2
                    my = (a_[1] + uy * a_[2] + b_[1] - uy * b_[2]) / 2
                    sz = max(6 * K.k, min(8.5 * K.k, (dist - a_[2] - b_[2]) * .42))
                    sg = 1 if (len(seen_) // 2) % 2 else -1
                    nx_, ny_ = -uy * sg, ux * sg
                    if dist - a_[2] - b_[2] < sz * 1.6:     # daughters side by side: the mark beside the gap
                        off_ = math.sqrt(max(0.0, (min(a_[2], b_[2]) + sz * 1.2) ** 2 - (dist / 2) ** 2)) + sz * .4
                        mx, my = mx + nx_ * off_, my + ny_ * off_
                    # (clear of the members and of the other marks: the other side of the gap, or further out)
                    mx, my, nx_, ny_ = _c9_mark_spot(mx, my, nx_, ny_, sz, [q for qs in places.values() for q in qs],
                                                     marks_)
                    marks_.append((mx, my))
                    seen_ += [a_, b_]
                    vx, vy = mx + nx_ * sz * .55, my + ny_ * sz * .55
                    for e_ in (-1, 1):
                        tx, ty = mx + ux * sz * e_ - nx_ * sz * .35, my + uy * sz * e_ - ny_ * sz * .35
                        body += _c7_open_arrow(doc, vx, vy, tx, ty, st.ink, K.line * .9, sz * .42)
                        trail.append((None, tx, ty))
                    trail.append((None, vx, vy))
                    taken.append((mx - sz, my - sz, mx + sz, my + sz))
                lid = f"{it['id']}-link{n_ + 1}"
                out.append(f'<g id="{esc(lid)}" class="sc-el sc-relation sc-divides" data-kind="link">{body}</g>')
                continue
            dist, (ax_, ay_, ar), (bx_, by_, br) = min(pairs, key=lambda q: q[0])
            if dist < ar + br + 2 * K.k:
                continue
            ux, uy = (bx_ - ax_) / dist, (by_ - ay_) / dist
            sx, sy = ax_ + ux * (ar + K.k), ay_ + uy * (ar + K.k)
            ex, ey = bx_ - ux * (br + 1.6 * K.k), by_ - uy * (br + 1.6 * K.k)
            if ln["head"] == "tbar":     # (its bar stands clear of what it stops)
                ex, ey = ex - ux * 1.6 * K.k, ey - uy * 1.6 * K.k
            bend = min(dist * .16, 9 * K.k) * (1 if n_ % 2 == 0 else -1)
            mx, my = (sx + ex) / 2 - uy * bend, (sy + ey) / 2 + ux * bend
            lid = f"{it['id']}-link{n_ + 1}"
            dash = f"{f(2.4 * K.k)} {f(1.8 * K.k)}" if ln["dashed"] else None
            body = (f'<path d="M{f(sx)},{f(sy)} Q{f(mx)},{f(my)} {f(ex)},{f(ey)}" '
                    f'{doc.line_paint(st.ink, K.line, dash=dash)} '
                    + (f'marker-end="{doc.marker(ln["head"], st.ink)}"/>' if ln["head"] != "tbar" else "/>"
                       + _c8_tbar(doc, K, ex, ey, ex - mx, ey - my, st.ink)))

            def on(t_, sx=sx, sy=sy, mx=mx, my=my, ex=ex, ey=ey):
                return ((1 - t_) ** 2 * sx + 2 * t_ * (1 - t_) * mx + t_ * t_ * ex,
                        (1 - t_) ** 2 * sy + 2 * t_ * (1 - t_) * my + t_ * t_ * ey)
            trail.extend((lid, *on(k_ / 10)) for k_ in range(11))
            arrows.append((lid, body, self.ctx.label(lid, ln["label"]), on, (-uy, ux), bend))
        for lid, body, lab, on, (nx_, ny_), bend in arrows:
            if lab:
                # beside the curve, on its outer side first, far enough that the words clear the line; the other
                # side, or a place nearer one end, when a cell or another label is in the way
                tw = measure(lab, K.sub)
                off = abs(nx_) * tw / 2 + abs(ny_) * K.sub * .6 + K.sub * .45
                sgn = math.copysign(1, bend)
                spot, tried = None, []
                for t_ in (.5, .38, .62, .28, .72, .2, .8):
                    for s_ in (sgn, -sgn):
                        qx, qy = on(t_)
                        lx, ly = qx + nx_ * off * s_, qy + ny_ * off * s_
                        bx = (lx - tw / 2, ly - K.sub * .6, lx + tw / 2, ly + K.sub * .6)
                        if clear(bx, pad=K.k, own=lid):
                            spot = (lx, ly, bx)
                            break
                        tried.append((lx, ly, bx))
                    if spot:
                        break
                if not spot:             # nowhere clear: where it covers least
                    spot = min(tried, key=lambda q: cost(q[2]))
                taken.append(spot[2])
                body += doc.text(spot[0], spot[1], lab, size=K.sub, color=st.ink,
                                 halo=st.bg if not line else None, eid=f"lbl-{lid}")
            out.append(f'<g id="{esc(lid)}" class="sc-el sc-relation" data-kind="link">{body}</g>')
        lg_ = self.spec.get("legend")
        in_key = {str(e.get("label") or "").lower() for e in lg_} if isinstance(lg_, list) else None
        # the names: once under the first of a kind when no legend names it, or under each, or not at all
        # (names given a side or a place are set first, so the free ones keep clear of them)
        for m in sorted(mem, key=lambda q: not (sc["contents"][q["ci"]].get("label_side")
                                                 or sc["contents"][q["ci"]].get("label_at"))):
            c, gg, u = sc["contents"][m["ci"]], m["gg"], m["u"]
            names = c.get("names") or []
            if m["k"] <= len(names):     # its letter, low at its right, in its own colour
                out.append(doc.text(m["x"] + gg.w * u / 2 + .6 * K.k, m["y"] + gg.h * u * .22, names[m["k"] - 1],
                                    size=max(K.sub, min(K.head, gg.h * u * .42)), weight="bold",
                                    color=S.darker(m["col"], .12) if not line else st.ink, anchor="start",
                                    eid=f"lbl-{m['eid']}"))
                continue
            mode = c.get("named") or ("none" if names else "once" if (
                not lg_ or (in_key is not None and c["label"].lower() not in in_key)) else "none")
            if not c["label"] or mode == "none" or (mode == "once" and m["k"] != 1):
                continue
            lab = self.ctx.label(f"lbl-{m['eid']}", c["label"])
            nsz = K.sub * (c.get("label_size") or 1)
            nb = bool(c.get("bold"))
            lns = lab.split("\n")
            tw = max(measure(l_, nsz, nb) for l_ in lns)
            th2 = len(lns) * nsz * .59 + nsz * .01          # half the block's height
            hw, hh = gg.w * u / 2, gg.h * u / 2
            spots = self._sc_name_spots(m["x"], m["y"], hw, hh, nsz, th2, c.get("label_side"))
            if c.get("label_side") == "inside":      # on its body: moved off a neighbour that lies over it
                spots += [(m["x"] + dx_ * hw * k_, m["y"] + dy_ * hh * k_, "middle") for k_ in (.2, .36)
                          for dx_, dy_ in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1))]
            if c.get("label_at"):        # set where the spec says, in the frame's own fractions
                spots = [(x0 + c["label_at"][0] * w, y0 + c["label_at"][1] * h, "middle")]
            pick, tried = None, []
            for tx, ty, anc in spots:
                x_a = tx - tw / 2 if anc == "middle" else tx - tw if anc == "end" else tx
                bx = (x_a, ty - th2, x_a + tw, ty + th2)
                if c.get("label_at") or clear(bx, skip=m) or (
                        c.get("label_side") == "inside" and _c7_uncovered(bx, m, mem, taken[len(holes):], False)):
                    pick = (tx, ty, anc, bx)
                    break
                tried.append((tx, ty, anc, bx))
            if not pick and c.get("label_side") == "inside":
                pick = tried[0]
            if not pick:
                pick = min(tried, key=lambda q: cost(q[3], m))
            taken.append(pick[3])
            out.append(doc.text(pick[0], pick[1], lab, size=nsz, color=st.ink, anchor=pick[2],
                                weight="bold" if nb else None, italic=bool(c.get("italic")),
                                eid=f"lbl-{m['eid']}"))
        # a part of a member named on a short leader (a receptor, a complex it carries)
        for m in mem:
            c = sc["contents"][m["ci"]]
            calls = c.get("callouts") or []
            for j, q in enumerate(calls):
                if m["k"] != min(j + 1, c["count"]):
                    continue
                tw = measure(q["label"], K.sub)
                pref = {"left": (180, 150, 210), "right": (0, -30, 30), "top": (-90, -60, -120),
                        "above": (-90, -60, -120), "bottom": (90, 60, 120), "below": (90, 60, 120),
                        "top left": (-135, -150, -120), "top right": (-45, -30, -60),
                        "bottom left": (135, 150, 120), "bottom right": (45, 30, 60)}.get(q["side"], ())
                best_, tried_c = None, []
                angs = tuple(pref) + tuple(a_ + (j * 50 if not pref else 0) for a_ in (
                    -40, -140, 40, 140, 0, 180, -90, 90, -65, -115, 65, 115, -20, 20, 160, -160))
                if pref:                 # a side asked for is kept: the same side further out, never another
                    angs = tuple(pref) + tuple(pref[0] + d_ for d_ in (-45, 45, -15, 15))
                for ang, far in [(a_, 1.0) for a_ in angs] + [(a_, 1.9) for a_ in angs] + (
                        [(a_, 2.8) for a_ in angs] if pref else []):
                    ca, sa = math.cos(math.radians(ang)), math.sin(math.radians(ang))
                    r0, r1 = m["r"] * .78, m["r"] + max(K.sub * .9, m["r"] * .45) * far
                    if q.get("leader") is False:      # a bare mark, "(1)": close beside the member, no leader
                        r1 = _c7_body_r(m) + K.sub * (.35 + .5 * (far - 1))
                    ex, ey = m["x"] + ca * r1, m["y"] + sa * r1
                    left = ca < -.3
                    mid_ = abs(ca) <= .3
                    tx = ex + (0 if mid_ else (-1.2 * K.k if left else 1.2 * K.k))
                    ty = ey + (0 if not mid_ else (K.sub * .7 if sa > 0 else -K.sub * .7))
                    bx = ((tx - tw / 2, ty - K.sub * .6, tx + tw / 2, ty + K.sub * .6) if mid_ else
                          (tx - tw, ty - K.sub * .6, tx, ty + K.sub * .6) if left else
                          (tx, ty - K.sub * .6, tx + tw, ty + K.sub * .6))
                    cand = (m["x"] + ca * r0, m["y"] + sa * r0, ex, ey, tx, ty,
                            "middle" if mid_ else ("end" if left else "start"), bx)
                    if clear(bx, skip=m, pad=K.k * .5) or (
                            q.get("leader") is False and framed(bx) and _c7_uncovered(bx, m, mem, taken[len(holes):])):
                        best_ = cand
                        break
                    tried_c.append(cand)
                else:
                    best_ = min(tried_c, key=lambda q: cost(q[7], m))
                x_a, y_a, x_b, y_b, tx, ty, anc, bx = best_
                rec = next((r_ for r_ in m.get("recs") or [] if r_["name"].lower() == q["label"].lower()), None)
                if rec:                  # a receptor at a contact, named: the leader starts on the receptor
                    rr_ = min(m["gg"].w, m["gg"].h) * m["u"] / 2
                    ox_, oy_ = _sc_unit(rec["angle"])
                    x_a, y_a = m["x"] + ox_ * rr_ * .93, m["y"] + oy_ * rr_ * .93
                taken.append(bx)
                trail.append((None, (x_a + x_b) / 2, (y_a + y_b) / 2))
                cid = f"{m['eid']}-callout{j + 1}"
                lead_ = "" if q.get("leader") is False else (
                    f'<path d="M{f(x_a)},{f(y_a)} L{f(x_b)},{f(y_b)}" {doc.line_paint(st.ink, K.line * .6)}/>')
                out.append(f'<g id="{esc(cid)}" class="sc-el sc-callout" data-kind="callout">' + lead_
                           + doc.text(tx, ty, self.ctx.label(cid, q["label"]), size=K.sub, color=st.ink, anchor=anc,
                                      eid=f"lbl-{cid}") + '</g>')
        bg_ = G.find(sc.get("badge") or "")
        if bg_:                          # a small sign on the frame's lower left corner (a device, a sensor)
            bs = max(9 * K.k, min(h * .22, 15 * K.k))
            bx_, by_ = x0 + bs * .1, y0 + h - bs * .1
            u_ = bs * .7 / max(bg_.w, bg_.h)
            out.append(f'<g id="{esc(it["id"])}-badge" class="sc-el sc-badge" data-kind="badge">'
                       f'<rect x="{f(bx_ - bs / 2)}" y="{f(by_ - bs / 2)}" width="{f(bs)}" height="{f(bs)}" '
                       f'rx="{f(bs * .18)}" fill="{st.bg if line else S.mix(st.muted, st.bg, .8)}" '
                       f'stroke="{st.ink if line else S.mix(st.muted, st.bg, .25)}" stroke-width="{f(lw * .8)}"/>'
                       + G.draw(doc, bg_.name, bx_, by_, bg_.w * u_, bg_.h * u_, color=st.ink, cls="sc-glyph")
                       + '</g>')
        doc.add("items", f'<g id="{esc(it["id"])}" class="sc-el sc-item sc-scene" data-kind="item" '
                         f'data-frame="{frame}" data-label="{esc(it["label"])}">{"".join(out)}</g>')
        doc.box(it["id"], *full, kind="item", label=it["label"], glyph="scene")
        return full[2], full[3]

    def _glyph_item(self, p, it, cx, cy, gw, gh, label_below=False):
        K, doc = self.K, self.doc
        g = G.find(it["glyph"]) or G.GLYPHS["protein"]
        col = self.ctx.color(it["id"], it.get("color"), g.role)
        cx, cy = self.ctx.at(it["id"], cx, cy)
        body = G.draw(doc, g.name, cx, cy, gw, gh, color=col, cls="sc-glyph", params=it.get("pose"))
        if it.get("mark"):
            body += self._mark(it["mark"], cx + gw / 2 + 1 * K.k, cy - gh / 2, min(14 * K.k, max(9 * K.k, gh * .4)),
                               it.get("mark_color"))
        if it.get("step"):
            body += self._step(cx - gw / 2 - 3 * K.k, cy - gh / 2 + 2 * K.k, it["step"], K.head * .66)
        doc.add("items", f'<g id="{esc(it["id"])}" class="sc-el sc-item" data-kind="item" data-glyph="{g.name}" '
                         f'data-label="{esc(it["label"])}">{body}</g>')
        doc.box(it["id"], cx - gw / 2, cy - gh / 2, gw, gh, kind="item", label=it["label"], glyph=g.name)
        if label_below and it["label"]:
            doc.add("items", doc.text(cx, cy + gh / 2 + K.lab, self.ctx.label(it["id"], it["label"]), size=K.lab,
                                      weight="bold", eid=f"lbl-{it['id']}"))
            self.items[it["id"]] = {"cx": cx, "cy": cy, "w": gw, "h": gh, "panel": p["id"]}

    def _pictograms(self, p, it, g, cx, cy, bw, bh):
        """count copies of the glyph in a grid; the first `highlight` of them in the accent (or, with
        highlight_style 'faded', pale): how many were affected, at a glance."""
        doc, st, K = self.doc, self.st, self.K
        n = min(int(it["count"]), 60)
        hi = min(int(it.get("highlight") or 0), n)
        fits = []
        for cols in range(1, n + 1):
            rows = math.ceil(n / cols)
            fits.append((min(bw / (cols * g.w * 1.25), bh / (rows * g.h * 1.18)), cols, rows))
        top = max(x[0] for x in fits)
        # full rows read as a count (5 + 5, not 4 + 4 + 2), when that costs little size
        even = [x for x in fits if n % x[1] == 0 and x[0] >= top * .8]
        s, cols, rows = max(even or fits, key=lambda x: x[0])
        s = min(s, 40 * K.k / max(g.w, g.h))
        cw_, ch_ = g.w * s * 1.25, g.h * s * 1.18
        base = self.ctx.color(it["id"], it.get("color"), g.role)
        accent = S.resolve_color(it.get("highlight_color"), st, "accent")
        faded = it.get("highlight_style") == "faded"
        x0 = cx - cols * cw_ / 2 + cw_ / 2
        y0 = cy - rows * ch_ / 2 + ch_ / 2
        out = []
        for i in range(n):
            r, c = divmod(i, cols)
            on = (n - 1 - i) < hi          # the last ones highlighted, so a row reads "most, then these"
            colr = (S.mix(base, st.bg, .7) if faded else accent) if on else base
            out.append(G.draw(doc, g.name, x0 + c * cw_, y0 + r * ch_, g.w * s, g.h * s, color=colr, cls="sc-glyph"))
        gw_, gh_ = cols * cw_, rows * ch_
        if it.get("mark"):               # a group can be marked and numbered like a single drawing
            out.append(self._mark(it["mark"], cx + gw_ / 2 + 1 * K.k, cy - gh_ / 2,
                                  min(14 * K.k, max(9 * K.k, gh_ * .4)), it.get("mark_color")))
        if it.get("step"):
            out.append(self._step(cx - gw_ / 2 - 3 * K.k, cy - gh_ / 2 + 2 * K.k, it["step"], K.head * .66))
        doc.add("items", f'<g id="{esc(it["id"])}" class="sc-el sc-item sc-pictogram" data-kind="item" '
                         f'data-glyph="{g.name}" data-count="{n}" data-highlight="{hi}" '
                         f'data-label="{esc(it["label"])}">{"".join(out)}</g>')
        doc.box(it["id"], cx - cols * cw_ / 2, cy - rows * ch_ / 2, cols * cw_, rows * ch_, kind="item",
                label=it["label"], glyph=g.name)
        return cols * cw_, rows * ch_

    def _plot(self, p, it, cx, cy, w, h):
        """A small chart from the item's own numbers: bars, a line per series or dots, on two bare axes, bars
        named under them. Cell's abstracts carry a data panel about as often as not (28 of 65)."""
        K, st, doc = self.K, self.st, self.doc
        series = it["values"]
        labels = it.get("labels") or []
        cols = it.get("colors") or []
        x0, y0 = cx - w / 2, cy - h / 2
        lab_h = K.sub * 1.3 if labels and it["plot"] == "bars" else 0
        ax_x, ax_y = x0 + 2 * K.k, y0 + h - lab_h
        top = y0 + 2 * K.k
        hi = max((v for s_ in series for v in s_), default=1) or 1
        lo = min(0.0, min((v for s_ in series for v in s_), default=0))
        span = (hi - lo) or 1

        def Y(v):
            return ax_y - (v - lo) / span * (ax_y - top)
        ink = st.muted if st.fill != "none" else st.ink
        out = [f'<path d="M{f(ax_x)},{f(top)} L{f(ax_x)},{f(ax_y)} L{f(x0 + w)},{f(ax_y)}" '
               f'{doc.line_paint(ink, K.line * .7)}/>']
        defaults = [st.color("accent_2"), st.color("accent"), st.color("enzyme"), st.color("ligand"),
                    st.color("kinase"), st.color("neutral")]

        def colr(i):
            return S.resolve_color(cols[i], st, "accent_2") if i < len(cols) else defaults[i % len(defaults)]
        if it["plot"] == "bars":
            vals = series[0]
            n = len(vals)
            slot = (x0 + w - ax_x - 2 * K.k) / max(n, 1)
            bw = slot * .62
            for i, v in enumerate(vals):
                bx = ax_x + 2 * K.k + slot * (i + .5)
                c = colr(i) if cols else (defaults[0] if i == 0 else defaults[1] if n == 2 else defaults[i % 6])
                out.append(f'<rect x="{f(bx - bw / 2)}" y="{f(min(Y(v), Y(0)))}" width="{f(bw)}" '
                           f'height="{f(abs(Y(0) - Y(v)))}" fill="{c if st.fill != "none" else st.bg}" '
                           f'stroke="{S.darker(c, .25) if st.fill != "none" else st.ink}" '
                           f'stroke-width="{f(K.line * .5)}"/>')
                if i < len(labels):
                    out.append(doc.text(bx, ax_y + K.sub * .75, labels[i], size=K.sub, color=st.ink,
                                        eid=f"{it['id']}-bar{i}"))
        else:
            for si, vals in enumerate(series):
                n = len(vals)
                xs = [ax_x + 3 * K.k + (x0 + w - ax_x - 5 * K.k) * (i / max(n - 1, 1)) for i in range(n)]
                c = colr(si)
                if it["plot"] == "line":
                    d = "M" + " L".join(f"{f(x_)},{f(Y(v))}" for x_, v in zip(xs, vals))
                    out.append(f'<path d="{d}" {doc.line_paint(c, K.line * 1.3)}/>')
                else:
                    out.extend(f'<circle cx="{f(x_)}" cy="{f(Y(v))}" r="{f(1.6 * K.k)}" fill="{c}"/>'
                               for x_, v in zip(xs, vals))
        doc.add("items", f'<g id="{esc(it["id"])}" class="sc-el sc-item sc-plot" data-kind="item" '
                         f'data-plot="{it["plot"]}" data-label="{esc(it["label"])}">{"".join(out)}</g>')
        doc.box(it["id"], x0, y0, w, h, kind="item", label=it["label"], glyph=it["glyph"])
        return w, h

    def _chart(self, p, it, cx, cy, w, h):
        """A tiny schematic chart, no data: two axes with their names, and a falling line, three bars, or a
        field that runs from one colour to another under a curve ("heat")."""
        K, st, doc = self.K, self.st, self.doc
        ch = it["chart"]
        cx, cy = self.ctx.at(it["id"], cx, cy)
        fs = K.sub * .9
        line = st.fill == "none"
        yl = wrap(ch["y"], h * .8, fs) if ch.get("y") else []       # long axis names wrap, they are not shrunk
        xl = wrap(ch["x"], w * .85, fs) if ch.get("x") else []
        tl = wrap(ch["title"], w, fs) if ch.get("title") else []
        if len(yl) * fs * 1.2 > w * .3 or len(xl) * fs * 1.2 > h * .3:     # no room for names: the plot alone
            yl, xl, tl = [], [], []
        ly, lx, lt = (len(q) * fs * 1.2 + (fs * .3 if q else 0) for q in (yl, xl, tl))
        x0, y0, x1, y1 = cx - w / 2 + ly, cy - h / 2 + lt, cx + w / 2, cy + h / 2 - lx
        pw, ph = x1 - x0, y1 - y0
        c1 = S.resolve_color(ch.get("color"), st, "accent")
        c2 = S.resolve_color(ch.get("color2"), st, "enzyme")
        out = []
        curve = (f'M{f(x0)},{f(y0 + ph * .22)} C{f(x0 + pw * .4)},{f(y0 + ph * .3)} {f(x0 + pw * .75)},'
                 f'{f(y0 + ph * .5)} {f(x1)},{f(y0 + ph * .78)}')
        if ch["type"] == "heat" and not line:
            n = 8
            for i in range(n):               # the field: one colour below the curve side, the other above
                t = i / (n - 1)
                out.append(f'<rect x="{f(x0)}" y="{f(y0 + ph * i / n)}" width="{f(pw)}" height="{f(ph / n + .3)}" '
                           f'fill="{S.mix(S.mix(c2, st.bg, .45), S.mix(c1, st.bg, .45), t)}"/>')
        if ch["type"] == "bars":
            for i, v in enumerate((.45, .8, .6)):
                bx = x0 + pw * (.14 + i * .3)
                out.append(f'<rect x="{f(bx)}" y="{f(y1 - ph * v)}" width="{f(pw * .2)}" height="{f(ph * v)}" '
                           f'fill="{st.bg if line else (c1 if i == 1 else S.mix(st.muted, st.bg, .4))}" '
                           f'stroke="{st.ink}" stroke-width="{f(K.line * .5)}"/>')
        else:
            out.append(f'<path d="{curve}" {doc.line_paint(st.ink if ch["type"] == "heat" else c1, K.line * 1.3)}/>')
        out.append(f'<path d="M{f(x0)},{f(y0)} L{f(x0)},{f(y1)} L{f(x1)},{f(y1)}" '
                   f'{doc.line_paint(st.ink, K.line * .7)}/>')
        if xl:
            out.append(doc.text((x0 + x1) / 2, y1 + fs * .3, "\n".join(xl), color=st.ink, eid=f"{it['id']}-x",
                                size=fs, baseline="top"))
        if yl:
            ty_ = doc.text(0, 0, "\n".join(yl), size=fs, color=st.ink, eid=None)
            out.append(f'<g transform="translate({f(x0 - ly / 2)} {f((y0 + y1) / 2)}) rotate(-90)">{ty_}</g>')
            doc.texts.pop()
        if tl:
            out.append(doc.text((x0 + x1) / 2, y0 - lt / 2, "\n".join(tl), color=st.ink, eid=f"{it['id']}-title",
                                size=fs))
        doc.add("items", f'<g id="{esc(it["id"])}" class="sc-el sc-item sc-chart" data-kind="item" '
                         f'data-chart="{ch["type"]}" data-label="{esc(it["label"])}">{"".join(out)}</g>')
        doc.box(it["id"], cx - w / 2, cy - h / 2, w, h, kind="item", label=it["label"], glyph="chart")
        return w, h

    def _mark(self, mark, x, y, s, color=None):
        st = self.st
        if mark in MARKS:
            return _mark_svg(self.doc, mark, x, y + s / 2, s, S.resolve_color(color, st, MARKS[mark][1]),
                             anchor="start")
        col = S.resolve_color(color, st, "accent") if color else self.deep(st.color("accent"))
        return self.doc.text(x, y + s * .5, str(mark), size=self.K.lab, weight="bold", anchor="start", color=col)

    def _step(self, x, y, n, r, outline=False):
        st = self.st
        if outline:                      # a thin circle and a plain number, in ink
            return (f'<g class="sc-step sc-step-outline" data-step="{esc(n)}"><circle cx="{f(x)}" cy="{f(y)}" '
                    f'r="{f(r)}" fill="{st.bg}" stroke="{st.ink}" stroke-width="{f(self.K.line * .8)}"/>'
                    + self.doc.text(x, y, str(n), size=r * 1.15, color=st.ink) + '</g>')
        col = st.color("accent") if st.fill != "none" else st.ink
        return (f'<g class="sc-step" data-step="{esc(n)}"><circle cx="{f(x)}" cy="{f(y)}" r="{f(r)}" '
                f'fill="{S.darker(col, .15)}"/>'
                + self.doc.text(x, y, str(n), size=r * 1.25, weight="bold", color="#FFFFFF") + '</g>')

    # ------------------------------------------------------------------ arrows
    def _arrow(self, a, b, l_):
        """A thin arrow between two items: straight when they share a row or a column, else one right angle."""
        K, st, doc = self.K, self.st, self.doc
        A, B = self.items.get(a), self.items.get(b)
        if not A or not B:
            return
        line, head, _ = RELATIONS.get(l_.get("type") or "activates", ("solid", "arrow", ""))
        col = st.color("inhibit") if head == "tbar" and st.key != "line" else st.color("activate")
        if l_.get("color"):
            col = S.resolve_color(l_["color"], st, "activate")
        dash = st.dash if line == "dashed" or l_.get("hypothesis") else None
        gap = 3 * K.k
        same_row = abs(A["cy"] - B["cy"]) < max(A["h"], B["h"]) * .35
        same_col = abs(A["cx"] - B["cx"]) < max(A["w"], B["w"]) * .35
        # a link the other way between the same two: each keeps to its own side
        twin = any(x.get("from") == b and x.get("to") == a for x in self.spec.get("links") or []) and a != b
        off = 4.5 * K.k if twin else 0
        if a == b:
            # on itself (autoregulation): a loop out of the item's right side and back in
            r_ = max(6 * K.k, min(min(A["w"], A["h"]) * .3, 12 * K.k))
            w = K.line * 1.15
            m = "" if head == "none" else f' marker-end="{doc.marker(head, col)}"'
            beside = any(o is not A and o["panel"] == A["panel"] and abs(o["cy"] - A["cy"]) < A["h"] * .5
                         for o in self.items.values())
            lab = self.ctx.label(l_["id"], l_.get("label") or "")
            if beside:                   # neighbours left and right: the loop goes over the top
                y_ = A["cy"] - A["h"] / 2 - gap
                body = (f'<path d="M{f(A["cx"] - r_)},{f(y_)} C{f(A["cx"] - r_ * 1.6)},{f(y_ - r_ * 2.4)} '
                        f'{f(A["cx"] + r_ * 1.6)},{f(y_ - r_ * 2.4)} {f(A["cx"] + r_)},{f(y_ - gap * .4)}" '
                        f'{doc.line_paint(col, w, dash)}{m}/>')
                if lab:
                    body += doc.text(A["cx"], y_ - r_ * 1.9 - K.sub * .8, lab, size=K.sub, color=st.muted,
                                     eid=f"lbl-{l_['id']}")
            else:
                x_ = A["cx"] + A["w"] / 2 + gap
                body = (f'<path d="M{f(x_)},{f(A["cy"] - r_)} C{f(x_ + r_ * 2.4)},{f(A["cy"] - r_ * 1.6)} '
                        f'{f(x_ + r_ * 2.4)},{f(A["cy"] + r_ * 1.6)} {f(x_ + gap * .4)},{f(A["cy"] + r_)}" '
                        f'{doc.line_paint(col, w, dash)}{m}/>')
                if lab:
                    body += doc.text(x_ + r_ * 1.9 + 2 * K.k, A["cy"], lab, size=K.sub, color=st.muted,
                                     anchor="start", eid=f"lbl-{l_['id']}")
            doc.add("links", f'<g id="{esc(l_["id"])}" class="sc-el sc-relation sc-loop" data-kind="link" '
                             f'data-type="{esc(l_.get("type") or "activates")}" data-from="{esc(a)}" '
                             f'data-to="{esc(b)}">{body}</g>')
            return
        if same_row and l_.get("misses"):
            return self._sc_miss(a, b, l_, A, B, col, dash)
        if same_row:
            sgn = 1 if B["cx"] > A["cx"] else -1
            yy = (A["cy"] + B["cy"]) / 2
            yy -= sgn * off
            pts = [(A["cx"] + sgn * (A["w"] / 2 + gap), yy), (B["cx"] - sgn * (B["w"] / 2 + gap * 1.3), yy)]
        elif same_col:
            sgn = 1 if B["cy"] > A["cy"] else -1
            xx = (A["cx"] + B["cx"]) / 2 + sgn * off
            ya = A["cy"] + sgn * (A["h"] / 2 + gap)
            yb = B["cy"] - sgn * (B["h"] / 2 + gap * 1.3)
            # under the item's label, when the target is below; and up to under the target's label, not into it
            if sgn > 0:
                ya = max(ya, self._label_bottom(a) + gap * .6)
            else:
                yb = max(yb, self._label_bottom(b) + gap * 1.2)
            pts = [(xx, ya), (xx, yb)]
        else:
            sx = 1 if B["cx"] > A["cx"] else -1
            pts = [(A["cx"] + sx * (A["w"] / 2 + gap), A["cy"]), (B["cx"], A["cy"]),
                   (B["cx"], B["cy"] + (-1 if B["cy"] > A["cy"] else 1) * (B["h"] / 2 + gap * 1.3))]
        if math.dist(pts[0], pts[-1]) < 4 * K.k:
            return
        w = K.line * 1.15
        m = "" if head == "none" else f' marker-end="{doc.marker(head, col)}"'
        body = f'<path d="{poly_path(pts, 3 * K.k)}" {doc.line_paint(col, w, dash)}{m}/>'
        mid = ((pts[0][0] + pts[-1][0]) / 2, (pts[0][1] + pts[-1][1]) / 2) if len(pts) == 2 else pts[1]
        lab = self.ctx.label(l_["id"], l_.get("label") or "")
        if lab:
            horiz = abs(pts[-1][1] - pts[0][1]) < 1
            if horiz and l_.get("pointers"):
                # what happens along the arrow is named UNDER it, in ink; over it stand the words that point
                # down onto the line
                span = abs(pts[-1][0] - pts[0][0])
                lines = wrap(lab, max(span + 8 * K.k, 44 * K.k), K.sub, True)
                body += doc.text(mid[0], mid[1] + (6.6 if l_.get("blocked") else 3) * K.k, "\n".join(lines),
                                 size=K.sub, color=st.ink, weight="bold", eid=f"lbl-{l_['id']}", baseline="top")
            elif horiz:
                span = abs(pts[-1][0] - pts[0][0])
                lines, cw_ = _c7_caption(self, lab, span, gap)
                under = twin and pts[-1][0] < pts[0][0]     # the returning one of a pair runs underneath
                ly = (mid[1] + 2.5 * K.k) if under else (mid[1] - K.sub * (len(lines) - .2) * 1.15 - 2 * K.k)
                if l_.get("blocked"):        # (clear of the no-entry sign on the line)
                    ly += (3.6 if under else -3.6) * K.k
                body += doc.text(mid[0], ly, "\n".join(lines), max_w=cw_, size=K.sub, baseline="top",
                                 color=st.ink if l_.get("bold") else st.muted,
                                 weight="bold" if l_.get("bold") else None, eid=f"lbl-{l_['id']}")
            else:
                left = twin and pts[-1][1] < pts[0][1]     # the upward one of a pair runs on the left
                body += doc.text(mid[0] + (-4 if left else 4) * K.k, mid[1], lab, size=K.sub, color=st.muted,
                                 anchor="end" if left else "start", eid=f"lbl-{l_['id']}")
        if l_.get("pointers") and len(pts) == 2 and abs(pts[-1][1] - pts[0][1]) < 1:
            body += self._sc_pointers(l_, pts[0][0], pts[-1][0], pts[0][1])
        if l_.get("blocked"):
            s = 11 * K.k
            body += G.draw(doc, "blocked", mid[0], mid[1], s, s, color=st.color("inhibit"), cls="sc-mark")
        if l_.get("step"):               # a numbered badge on the arrow (step 2 of the story happens here)
            body += self._step(mid[0], mid[1], l_["step"], K.head * .6)
        if l_.get("hypothesis"):
            body += G.draw(doc, "question", mid[0], mid[1] - 8 * K.k, 8 * K.k, 8 * K.k, color=st.color("accent"),
                           cls="sc-mark")
        doc.add("links", f'<g id="{esc(l_["id"])}" class="sc-el sc-relation" data-kind="link" '
                         f'data-type="{esc(l_.get("type") or "activates")}" data-from="{esc(a)}" data-to="{esc(b)}">'
                         f'{body}</g>')

    def _rules(self):
        """Dashed rules in the gaps between neighbouring panels (Cell PMC8971115, PMC9097488, PMC8810349)."""
        K, st, doc = self.K, self.st, self.doc
        rs = list(self.rects.values())
        out = []
        dash = f"{f(3 * K.k)} {f(2.5 * K.k)}"
        col = st.muted if st.fill == "none" else S.mix(st.muted, st.bg, .35)
        for i, (ax, ay, aw, ah) in enumerate(rs):
            for bx, by, bw, bh in rs[i + 1:]:
                lo, hi = max(ay, by), min(ay + ah, by + bh)
                if hi - lo > 10 and (0 <= bx - (ax + aw) <= 30 * K.k or 0 <= ax - (bx + bw) <= 30 * K.k):
                    gx = (ax + aw + bx) / 2 if bx > ax else (bx + bw + ax) / 2
                    out.append(f'<path d="M{f(gx)},{f(lo)} L{f(gx)},{f(hi)}" '
                               f'{doc.line_paint(col, K.line * .7, dash)}/>')
                lo, hi = max(ax, bx), min(ax + aw, bx + bw)
                if hi - lo > 10 and (0 <= by - (ay + ah) <= 30 * K.k or 0 <= ay - (by + bh) <= 30 * K.k):
                    gy = (ay + ah + by) / 2 if by > ay else (by + bh + ay) / 2
                    out.append(f'<path d="M{f(lo)},{f(gy)} L{f(hi)},{f(gy)}" '
                               f'{doc.line_paint(col, K.line * .7, dash)}/>')
        if out:
            doc.add("panels", f'<g id="rules" class="sc-el sc-rules" data-kind="rules">{"".join(out)}</g>')

    def _label_bottom(self, iid):
        b = self.doc.boxes.get(iid)
        top = (b["y"] + b["h"]) if b else self.items[iid]["cy"] + self.items[iid]["h"] / 2
        for (eid, _x, y, _w, h, _s) in self.doc.texts:
            if eid in (f"lbl-{iid}", f"sub-{iid}"):
                top = max(top, y + h)
        return top

    def _block(self, pa, pb, l_):
        """A broad block arrow in the gap between two panels."""
        K, st, doc = self.K, self.st, self.doc
        ax, ay, aw, ah = self.rects[pa]
        bx, by, bw, bh = self.rects[pb]
        col = S.resolve_color(l_.get("color"), st, "neutral") if l_.get("color") else (
            "#9B9B9B" if st.fill != "none" else st.ink)
        if st.dark:
            col = st.muted
        L = 13 * K.k
        T = 7 * K.k                      # half the shaft's thickness
        if by >= ay + ah - 1 and (bx + bw <= ax + 1 or bx >= ax + aw - 1):
            # the next row, and not straight below: a down arrow between the rows, half way between the two
            xx = (ax + aw / 2 + bx + bw / 2) / 2
            c = (ay + ah + by) / 2
            seg = (xx, c - L / 2, xx, c + L / 2)
            lab_at = (xx + T + 3 * K.k, c)
            bx, bw = ax, aw              # (the label sits beside it, as for any down arrow)
        elif bx >= ax + aw - 1:          # to the right
            gx0, gx1 = ax + aw, bx
            yy = (max(ay, by) + min(ay + ah, by + bh)) / 2
            c = (gx0 + gx1) / 2
            seg = (c - L / 2, yy, c + L / 2, yy)
            lab_at = (c, yy + T + 2 * K.k)
        elif bx + bw <= ax + 1:          # to the left
            gx0, gx1 = bx + bw, ax
            yy = (max(ay, by) + min(ay + ah, by + bh)) / 2
            c = (gx0 + gx1) / 2
            seg = (c + L / 2, yy, c - L / 2, yy)
            lab_at = (c, yy + T + 2 * K.k)
        else:                            # down (or up)
            down = by >= ay
            gy0, gy1 = (ay + ah, by) if down else (by + bh, ay)
            xx = (max(ax, bx) + min(ax + aw, bx + bw)) / 2
            c = (gy0 + gy1) / 2
            seg = (xx, c - L / 2, xx, c + L / 2) if down else (xx, c + L / 2, xx, c - L / 2)
            lab_at = (xx + T + 3 * K.k, c)
        d = _chevron(*seg, T)
        if st.card != "tint" and l_.get("style") != "block":
            # Nature, Science: a short black thin arrow, as between any two things in their figures
            (x1, y1, x2, y2), hd = seg, st.arrow_size * max(1.0, min(K.k, 1.3)) * 1.1
            ux, uy = (x2 - x1) / L, (y2 - y1) / L
            x1, y1, x2, y2 = x1 - ux * L * .2, y1 - uy * L * .2, x2 + ux * L * .2, y2 + uy * L * .2
            body = (f'<path d="M{f(x1)},{f(y1)} L{f(x2 - ux * hd * .8)},{f(y2 - uy * hd * .8)}" '
                    f'{doc.line_paint(st.ink, K.line)}/>'
                    f'<path d="M{f(x2)},{f(y2)} L{f(x2 - ux * hd - uy * hd * .38)},{f(y2 - uy * hd + ux * hd * .38)} '
                    f'L{f(x2 - ux * hd + uy * hd * .38)},{f(y2 - uy * hd - ux * hd * .38)} Z" fill="{st.ink}"/>')
        elif l_.get("style") == "hollow":      # white with a dark edge (Cell PMC8947944)
            body = f'<path d="{d}" fill="{st.bg}" stroke="{S.darker(col, .35)}" stroke-width="{f(K.line * .8)}"/>'
        else:
            body = f'<path d="{d}" fill="{col}"/>'
        if l_.get("step"):               # the badge stands beside the arrow: left of a down arrow, over a level one
            r_ = K.head * .62
            mx_, my_ = (seg[0] + seg[2]) / 2, (seg[1] + seg[3]) / 2
            level = abs(seg[1] - seg[3]) < 1
            body += self._step(mx_ if level else mx_ - T - r_ - 2 * K.k, my_ - T - r_ - 1.5 * K.k if level else my_,
                               l_["step"], r_)
        lab = self.ctx.label(l_["id"], l_.get("label") or "")
        if lab:
            body += doc.text(lab_at[0], lab_at[1], lab, size=K.sub, color=st.muted,
                             anchor="start" if not (bx >= ax + aw - 1 or bx + bw <= ax + 1) else "middle",
                             baseline="top" if (bx >= ax + aw - 1 or bx + bw <= ax + 1) else "middle",
                             eid=f"lbl-{l_['id']}")
        doc.add("links", f'<g id="{esc(l_["id"])}" class="sc-el sc-relation sc-block" data-kind="link" '
                         f'data-from="{esc(pa)}" data-to="{esc(pb)}">{body}</g>')

    def _links(self):
        links = list(self.spec.get("links") or [])
        for l_ in links:
            if self.ctx.hidden(l_["id"]):
                continue
            a, b = l_["from"], l_["to"]
            if l_.get("free"):               # between entities of two panels' diagrams
                _free_link(self, l_)
            elif a in self.rects and b in self.rects:
                self._block(a, b, l_)
            elif a in self.items and b in self.items:
                self._arrow(a, b, l_)

    # ------------------------------------------------------------------ zoom, timeline, table
    def _callout(self, src, rect, target):
        """Two lines from the enlarged part's edges to the detail panel's top corners, the space between tinted."""
        K, st, doc = self.K, self.st, self.doc
        x, y, w, h = rect
        col = self.pcol(target)
        sx0, sx1 = src["cx"] - src["w"] * .32, src["cx"] + src["w"] * .32
        sy = src["cy"] + src["h"] * .32
        ring = (f'<ellipse cx="{f(src["cx"])}" cy="{f(src["cy"])}" rx="{f(src["w"] * .42)}" ry="{f(src["h"] * .42)}" '
                f'fill="none" stroke="{S.mix(col, st.ink, .3) if st.fill != "none" else st.ink}" '
                f'stroke-width="{f(K.line * .8)}" stroke-dasharray="{f(3 * K.k)} {f(2 * K.k)}"/>')
        tx0, tx1 = x + K.r * 1.5, x + w - K.r * 1.5
        fill = self.tint(col, .93)
        edge = S.mix(col, st.bg, .45) if st.fill != "none" else st.ink
        if st.card != "tint":
            # Nature and Science: a small square on the part, two black hairlines to the corners of a thin frame
            sq = min(src["w"], src["h"]) * .3
            sx0, sx1, sy = src["cx"] - sq / 2, src["cx"] + sq / 2, src["cy"] + sq / 2
            lines = (f'<path d="M{f(sx0)},{f(sy)} L{f(x)},{f(y)} M{f(sx1)},{f(sy)} L{f(x + w)},{f(y)}" '
                     f'{doc.line_paint(st.ink, K.line * .7)}/>')
            body = (("" if src.get("over") else lines) +
                    f'<rect x="{f(x)}" y="{f(y)}" width="{f(w)}" height="{f(h)}" fill="none" stroke="{st.ink}" '
                    f'stroke-width="{f(K.line * .8)}"/>')
            doc.add("callout", f'<g id="zoom" class="sc-el sc-callout" data-kind="callout">{body}</g>')
            if src.get("over"):          # a frame on one member: its guide lines run over the drawing, from
                doc.add("marks", f'<g id="zoom-lines" class="sc-el sc-callout" data-kind="callout">'   # its corners
                                 f'{lines}</g>')
            # the square sits over the drawing it marks
            doc.add("marks", f'<rect id="zoom-from" class="sc-el sc-callout" data-kind="callout" x="{f(sx0)}" '
                             f'y="{f(src["cy"] - sq / 2)}" width="{f(sq)}" height="{f(sq)}" fill="none" '
                             f'stroke="{st.ink}" stroke-width="{f(K.line * .8)}"/>')
            return
        body = (f'<path d="M{f(sx0)},{f(sy)} L{f(tx0)},{f(y)} L{f(tx1)},{f(y)} L{f(sx1)},{f(sy)} Z" fill="{fill}" '
                f'stroke="none"/>'
                f'<path d="M{f(sx0)},{f(sy)} L{f(tx0)},{f(y)} M{f(sx1)},{f(sy)} L{f(tx1)},{f(y)}" '
                f'{doc.line_paint(edge, K.line * .7)}/>' + ring)
        doc.add("callout", f'<g id="zoom" class="sc-el sc-callout" data-kind="callout">{body}</g>')

    def _bar(self, tl, x0, x1, y, h, ticks, ptop):
        """The time arrow: a bar that darkens toward its head, its label inside, start and end named under it."""
        K, st, doc = self.K, self.st, self.doc
        col = S.resolve_color(tl.get("color"), st, "accent_2")
        gid = doc.uid("tl")
        lo = self.tint(col, .7)
        hi = S.darker(col, .1) if st.fill != "none" else st.ink
        doc.defs[gid] = (f'<linearGradient id="{gid}" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{lo}"/>'
                         f'<stop offset="1" stop-color="{hi}"/></linearGradient>')
        head = h * 1.0
        d = (f"M{f(x0)},{f(y + h * .2)} L{f(x1 - head)},{f(y + h * .2)} L{f(x1 - head)},{f(y - h * .05)} "
             f"L{f(x1)},{f(y + h / 2)} L{f(x1 - head)},{f(y + h * 1.05)} L{f(x1 - head)},{f(y + h * .8)} "
             f"L{f(x0)},{f(y + h * .8)} Z")
        flat = st.card != "tint"         # Nature, Science: one flat colour, no gradient
        if flat:
            doc.defs.pop(gid, None)
            hi = col if st.fill != "none" else st.ink
        body = f'<path d="{d}" fill="{"none" if st.fill == "none" else (hi if flat else f"url(#{gid})")}" ' \
               f'stroke="{st.ink if st.fill == "none" else "none"}" stroke-width="{f(K.line * .6)}"/>'
        for tx in ticks:
            body += (f'<path d="M{f(tx)},{f(ptop + 1.5 * K.k)} L{f(tx)},{f(y + h * .2)}" '
                     f'{doc.line_paint(st.muted, K.line * .6, f"{f(1.5 * K.k)} {f(1.5 * K.k)}")}/>'
                     f'<circle cx="{f(tx)}" cy="{f(y + h / 2)}" r="{f(h * .17)}" fill="{st.bg}" '
                     f'stroke="{hi}" stroke-width="{f(K.line * .6)}"/>')
        if tl.get("label"):
            lx = (ticks[0] + ticks[1]) / 2 if len(ticks) > 1 else (x0 + x1) / 2
            body += doc.text(lx, y + h / 2, tl["label"], size=K.sub, weight="bold",
                             color="#FFFFFF" if st.fill != "none" else st.ink, eid="timeline-label", halo=None)
        if tl.get("start"):
            body += doc.text(x0, y + h + K.sub * .9, tl["start"], size=K.sub, anchor="start", color=st.muted,
                             eid="timeline-start")
        if tl.get("end"):
            body += doc.text(x1, y + h + K.sub * .9, tl["end"], size=K.sub, anchor="end", color=self.deep(col),
                             eid="timeline-end", weight="bold")
        doc.add("timeline", f'<g id="timeline" class="sc-el sc-timeline" data-kind="timeline">{body}</g>')
        doc.box("timeline", x0, y, x1 - x0, h, kind="timeline", label=tl.get("label") or "")

    def _table(self, rows, x0, y0, x1, y1):
        """The outcomes under the two conditions: the measure in a pill in the middle, each side's value under its
        column, dashed rules between the rows."""
        K, st, doc = self.K, self.st, self.doc
        n = len(self.panels)
        units = _row_units(rows)
        unit = (y1 - y0) / sum(units)
        tops = [y0 + unit * sum(units[:i]) for i in range(len(rows))]
        cw = (x1 - x0 - K.gap * (n - 1)) / n
        word = self.spec.get("measure_style") == "word"     # no box, no pills: a base line under each row
        out = [f'<rect x="{f(x0)}" y="{f(y0)}" width="{f(x1 - x0)}" height="{f(y1 - y0)}" rx="{f(K.r)}" '
               f'fill="{st.bg}" stroke="{st.rule if st.fill != "none" else st.ink}" stroke-width="{f(K.line * .7)}"/>']
        if word:
            out = []
        dash = f"{f(3 * K.k)} {f(2 * K.k)}"
        for i, r in enumerate(rows):
            rh = unit * units[i]
            cy = tops[i] + rh / 2
            wcol = None
            if word:
                out.append(f'<path d="M{f(x0 + K.pad)},{f(tops[i] + rh - 3 * K.k)} L{f(x1 - K.pad)},'
                           f'{f(tops[i] + rh - 3 * K.k)}" {doc.line_paint(st.ink, K.line * .9)}/>')
            elif i:
                out.append(f'<path d="M{f(x0 + K.pad)},{f(tops[i])} L{f(x1 - K.pad)},{f(tops[i])}" '
                           f'{doc.line_paint(st.rule if st.fill != "none" else st.muted, K.line * .6, dash)}/>')
            vals = list(r.get("values") or [])
            nums = None
            try:                       # every value a number: drawn as bars (Cell PMC9097017)
                nums = max(float(v) for v in vals if v not in ("", None)) or 1.0
            except (TypeError, ValueError):
                nums = None
            for j in range(n):
                v = vals[j] if j < len(vals) else ""
                if v in ("", None):
                    continue
                cx = x0 + j * (cw + K.gap) + cw / 2
                if n == 2:     # the values sit toward the outer edges, the measure in the middle
                    cx = x0 + cw * (.5 if word else .28) if j == 0 else x1 - cw * (.5 if word else .28)
                v = str(v)
                cl = r.get("colors") if isinstance(r.get("colors"), list) else []
                rc = cl[j] if j < len(cl) else None
                if v in MARKS:
                    s = min(rh * .62, 16 * K.k)
                    out.append(_mark_svg(doc, v, cx, cy, s, S.resolve_color(rc, st, MARKS[v][1])))
                elif nums:                     # a number: a bar as tall as its share of the row's largest
                    bw_ = min(cw * .2, 20 * K.k)
                    bh_ = (rh - 6 * K.k) * max(0.0, float(v)) / nums
                    colr = S.resolve_color(rc, st, "accent_2") if rc else self.deep(self.pcol(self.panels[j]))
                    wcol = wcol or colr
                    out.append(f'<rect x="{f(cx - bw_ / 2)}" y="{f(cy + rh / 2 - 3 * K.k - bh_)}" width="{f(bw_)}" '
                               f'height="{f(bh_)}" fill="{colr if st.fill != "none" else st.bg}" '
                               f'stroke="{(st.ink if word else S.darker(colr, .2)) if st.fill != "none" else st.ink}" '
                               f'stroke-width="{f(K.line * (.8 if word else .5))}"/>')
                else:
                    out.append(doc.text(cx, cy, v, size=K.lab * 1.1, weight="bold", color=st.ink))
            lab = r["label"]
            lw = min(measure(lab, K.lab, True) + 2 * K.pad, (x1 - x0) * .44)
            lines = wrap(lab, lw - K.pad, K.lab, True)
            ph = min(rh - 3 * K.k, len(lines) * K.lab * 1.2 + K.pad * .7)
            if word:                   # the measure as a bold word in its bars' colour (the row's first colour)
                cl = r.get("colors") if isinstance(r.get("colors"), list) else []
                wc = S.resolve_color(r.get("color") or (cl[0] if cl else None), st, "accent_2") if (
                    r.get("color") or cl) else (wcol or st.ink)
                wc = st.ink if st.fill == "none" else wc if S.contrast(wc, st.bg) >= 3 else S.darker(wc, .35)
                out.append(doc.text((x0 + x1) / 2, cy, "\n".join(lines), size=K.lab * 1.12, weight="bold", color=wc,
                                    eid=f"compare-{i}-label"))
                continue
            out.append(f'<rect x="{f((x0 + x1) / 2 - lw / 2)}" y="{f(cy - ph / 2)}" width="{f(lw)}" height="{f(ph)}" '
                       f'rx="{f(ph / 2)}" fill="{st.bg}" stroke="{st.muted}" stroke-width="{f(K.line * .6)}"/>')
            out.append(doc.text((x0 + x1) / 2, cy, "\n".join(lines), size=K.lab, weight="bold",
                                eid=f"compare-{i}-label"))
        doc.add("table", f'<g id="compare" class="sc-el sc-compare" data-kind="compare">{"".join(out)}</g>')
        doc.box("compare", x0, y0, x1 - x0, y1 - y0, kind="compare", label="")

    # ------------------------------------------------------------------ a working model inside a panel
    def _embed_h(self, p, w):
        """The height the panel's embedded figure takes at this width (a trial layout, thrown away)."""
        from ..spec import normalize
        from . import concept, experiment, model, sequence
        import dataclasses
        kind = p["model"].get("kind") if p["model"].get("kind") in ("sequence", "experiment", "concept") else "model"
        M = {"sequence": sequence, "experiment": experiment, "concept": concept}.get(kind, model)
        K = self.K
        big = dataclasses.replace(self.st, font_size=K.lab * .95, small_size=K.sub * .95,
                                  title_size=K.head, line=K.line, stroke=max(self.st.stroke, .8) * K.k)
        try:
            sub, _ = normalize(dict(p["model"], kind=kind, style=self.spec.get("style")))
            sd = Doc(big, w, w * .6)
            M.layout(sd, sub, w)
            return sd.h
        except Exception:
            return None

    def _embed(self, p, x, y, w, h):
        """A model (membrane, receptors, nucleus ...) drawn by the model layout and fitted into the panel, its
        element ids prefixed with the panel's so they stay unique."""
        from ..spec import normalize
        from . import concept, experiment, model, sequence
        import dataclasses
        kind = p["model"].get("kind") if p["model"].get("kind") in ("sequence", "experiment", "concept") else "model"
        M = {"sequence": sequence, "experiment": experiment, "concept": concept}.get(kind, model)
        sub, _ = normalize(dict(p["model"], kind=kind, style=self.spec.get("style")))
        if kind == "model":
            sub["legend"] = False                   # the panel is small: the arrows explain themselves
        K = self.K
        big = dataclasses.replace(self.st, font_size=K.lab * .95, small_size=K.sub * .95,
                                  title_size=K.head, line=K.line, stroke=max(self.st.stroke, .8) * K.k)
        Wsub = w
        sd = Doc(big, Wsub, Wsub * .6)
        sd.defs = self.doc.defs
        sd._n = self.doc._n + 1000
        try:
            M.layout(sd, sub, Wsub)
        except Exception as e:      # a model that cannot be drawn: say so in the panel
            self.doc.add("items", self.doc.text(x + w / 2, y + h / 2, f"model: {e}", size=self.K.sub,
                                                color=self.st.color("inhibit")))
            return
        self.doc._n = sd._n
        s = min(w / Wsub, h / max(sd.h, 1))
        if kind != "model" and s < .8:       # a map keeps its type size: laid out again narrower, not shrunk
            Wsub = max(w * .5, w * s / .8)
            sd = Doc(big, Wsub, Wsub * .6)
            sd.defs = self.doc.defs
            sd._n = self.doc._n + 1
            M.layout(sd, sub, Wsub)
            self.doc._n = sd._n
            s = min(w / Wsub, h / max(sd.h, 1), 1.0)
        ox, oy = x + (w - Wsub * s) / 2, y + (h - sd.h * s) / 2
        pre = f"{p['id']}--"
        inner = "".join(svg for key, _lab, items in sd.layers for svg in items)
        inner = re.sub(r'(\sid=")', r"\1" + pre, inner)
        inner = re.sub(r'(\sdata-(?:from|to)=")', r"\1" + pre, inner)
        self.doc.add("items", f'<g id="{esc(p["id"])}-model" class="sc-el sc-embedded" data-kind="{kind}" '
                              f'transform="translate({f(ox)} {f(oy)}) scale({f(s)})">{inner}</g>')
        for (eid, tx, ty, tw, th, ts) in sd.texts:
            self.doc.texts.append((pre + eid if eid else "", ox + tx * s, oy + ty * s, tw * s, th * s, ts * s))
        for eid, b in sd.boxes.items():
            self.doc.box(pre + eid, ox + b["x"] * s, oy + b["y"] * s, b["w"] * s, b["h"] * s,
                         **{k: v for k, v in b.items() if k not in ("x", "y", "w", "h")})

    # ------------------------------------------------------------------ a free diagram inside a panel
    # ------------------------------------------------------------------ scenes, grids and bands: their helpers
    def _sc_halves(self, p, it, cx, cy, bw, bh):
        """A scene framed by an element and parted in two zones: the two halves of the panel behind it are washed
        in the zones' colours with a rule between them, each zone's name and result stand on its half at headline
        size, and the element is drawn as large as the panel lets it (stretched a little toward the panel's
        shape). Returns the frame's place and the words, or None when the scene shares its panel."""
        K, st, doc = self.K, self.st, self.doc
        sc = it["scene"]
        fg = G.find(sc.get("frame_glyph") or "")
        if not fg or it.get("size"):
            return None
        mine = [q for q in p["items"] if not q.get("corner") or q.get("scene")]
        px, py, pw, ph = self.rects.get(p["id"], (cx - bw / 2, cy - bh / 2, bw, bh))
        if len(mine) != 1 or p.get("model") or p.get("diagram"):
            return None
        sy0, sh = cy - bh / .92 / 2, bh / .92
        bare = not p.get("title") and not p.get("note")
        bx, bw_ = px, pw
        by, bh_ = (py, ph) if bare else (sy0, sh)
        if bh_ < 40 * K.k or bw_ < 60 * K.k:
            return None
        zs = sc["zones"]
        side = sc.get("split") == "vertical"
        line = st.fill == "none"
        size = K.big * (1.15 if st.card == "tint" else 1.0)
        weight = "bold" if st.card != "plain" else None
        r = K.r if (bare and st.card == "tint" and (self.spec.get("panel_style") or "tint") == "tint") else 0
        r = 0 if p.get("frame") == "rule" else r
        body = ""
        for k_, z in enumerate(zs):
            zc = S.resolve_color(z["color"], st, "cell") if z.get("color") else st.color(PANEL_ROLES[k_])
            if S.luminance(zc) < .6 or st.dark:        # (a colour given pale is the wash as it is)
                zc = S.mix(zc, st.bg, .78)
            if side:
                xa, xb = (bx, bx + bw_ / 2) if k_ == 0 else (bx + bw_ / 2, bx + bw_)
                d_ = (f'M{f(xa + r)},{f(by)} L{f(xb)},{f(by)} L{f(xb)},{f(by + bh_)} L{f(xa + r)},{f(by + bh_)} '
                      f'Q{f(xa)},{f(by + bh_)} {f(xa)},{f(by + bh_ - r)} L{f(xa)},{f(by + r)} '
                      f'Q{f(xa)},{f(by)} {f(xa + r)},{f(by)} Z') if k_ == 0 else (
                      f'M{f(xa)},{f(by)} L{f(xb - r)},{f(by)} Q{f(xb)},{f(by)} {f(xb)},{f(by + r)} '
                      f'L{f(xb)},{f(by + bh_ - r)} Q{f(xb)},{f(by + bh_)} {f(xb - r)},{f(by + bh_)} '
                      f'L{f(xa)},{f(by + bh_)} Z')
            else:
                ya, yb = (by, by + bh_ / 2) if k_ == 0 else (by + bh_ / 2, by + bh_)
                d_ = f'M{f(bx)},{f(ya)} L{f(bx + bw_)},{f(ya)} L{f(bx + bw_)},{f(yb)} L{f(bx)},{f(yb)} Z'
            if not line:
                body += f'<path class="sc-zone" d="{d_}" fill="{zc}"/>'
        ax, ay, ex, ey = ((bx + bw_ / 2, by, bx + bw_ / 2, by + bh_) if side else
                          (bx, by + bh_ / 2, bx + bw_, by + bh_ / 2))
        body += f'<path d="M{f(ax)},{f(ay)} L{f(ex)},{f(ey)}" {doc.line_paint(st.ink, K.line * 1.3)}/>'
        doc.add("panels", f'<g id="{esc(it["id"])}-zones" class="sc-el sc-zones" data-kind="zones">{body}</g>')
        words = []
        nh = size * 1.5 if any(z["label"] for z in zs) else 0
        rh = size * 1.5 if any(z.get("result") for z in zs) else 0
        for k_, z in enumerate(zs):
            for key, eid in (("label", "zone"), ("result", "result")):
                if not z.get(key):
                    continue
                if side:
                    tx, anc = bx + bw_ * (.25 if k_ == 0 else .75), "middle"
                    ty = by + K.pad * .4 + nh / 2 if key == "label" else by + bh_ - K.pad * .4 - rh / 2
                    room = bw_ / 2 - K.pad
                else:
                    ya = by + k_ * bh_ / 2
                    tx, anc = (bx + K.pad, "start") if key == "label" else (bx + bw_ - K.pad, "end")
                    ty = ya + K.pad * .4 + nh / 2 if key == "label" else ya + bh_ / 2 - K.pad * .4 - rh / 2
                    room = bw_ * .45
                words.append(doc.text(tx, ty, z[key], size=size, weight="bold" if key == "result" else weight,
                                      color=st.ink, anchor=anc, max_w=room, eid=f"{it['id']}-{eid}{k_ + 1}"))
        # the element: as large as the room between the names lets it, a little stretched toward that room's shape
        inx = K.pad * .5
        fy0, fy1 = by + (nh * .55 if side else 0) + K.pad * .3, by + bh_ - (rh * .55 if side else 0) - K.pad * .3
        fw_, fh_ = bw_ - 2 * inx, max(10 * K.k, fy1 - fy0)
        r0 = fg.h / fg.w
        ratio = max(r0 * .8, min(r0 * 1.35, fh_ / fw_))
        w = min(fw_, fh_ / ratio) * self.ctx.scale(it["id"])
        return {"frame": (bx + bw_ / 2, (fy0 + fy1) / 2, w, w * ratio), "words": words, "box": (bx, by, bw_, bh_)}

    def _sc_grid_extras(self):
        """What a grid may carry round its cells: how the column heads are set ("head_style": bar | plain |
        arrow), row names turned at the left ("row_labels": "turned") or left out ("none"), an arrow down the
        left with a word ("side_arrow": "time"), and each column's outcome under a block arrow."""
        K, spec = self.K, self.spec
        foot = any(p.get("outcome") for p in self.panels)
        return {"head": spec.get("head_style"), "turned": spec.get("row_labels") == "turned",
                "bare_rows": spec.get("row_labels") == "none",
                "side_w": K.sub * 2.1 if spec.get("side_arrow") and not self.ctx.hidden("side-arrow") else 0,
                "foot_h": K.head * 3.0 if foot else 0}

    def _sc_row_size(self):
        """The type size of row names turned at the left of a grid."""
        K = self.K
        return (K.head if self.st.card == "tint" else max(K.head, K.big * .95)) * (self.spec.get("row_size") or 1)

    def _sc_grid_edges(self, gx, cols, x0, rw, cw, gap, ytop, ybot):
        """Round the grid's cells: the arrow down the left, and the outcome of each column under a block arrow."""
        K, st, doc = self.K, self.st, self.doc
        line = st.fill == "none"
        grey = st.ink if line or st.card == "plain" else st.muted
        if gx["side_w"]:
            word = self.ctx.label("side-arrow", str(self.spec["side_arrow"]))
            ax = x0 - gx["side_w"] * .32
            ty_ = (ytop + ybot) / 2
            t_ = doc.text(ax - K.sub * .75, ty_, word, size=K.sub, color=grey, italic=True, eid="lbl-side-arrow")
            doc.texts.pop()
            doc.add("table", f'<g id="side-arrow" class="sc-el sc-side-arrow" data-kind="arrow">'
                             f'<path d="M{f(ax)},{f(ytop + K.k)} L{f(ax)},{f(ybot - 2.5 * K.k)}" '
                             f'{doc.line_paint(grey, K.line)} marker-end="{doc.marker("arrow", grey)}"/>'
                             f'<g transform="rotate(-90 {f(ax - K.sub * .75)} {f(ty_)})">{t_}</g></g>')
            doc.box("side-arrow", x0 - gx["side_w"], ytop, gx["side_w"], ybot - ytop, kind="arrow", label=word)
        if gx["foot_h"]:
            for c, p in enumerate(cols):
                if not p.get("outcome"):
                    continue
                cx = x0 + rw + c * (cw + gap) + cw / 2
                oid = f"{p['id']}-outcome"
                word = self.ctx.label(oid, p["outcome"])
                body = _sc_block_down(doc, cx, ybot - K.head * .35, ybot + K.head * 1.25, K.head * .55,
                                      st.ink if line else S.mix(st.muted, st.bg, .15), None)
                body += doc.text(cx, ybot + K.head * 2.1, word, size=K.head, weight="bold", color=grey,
                                 max_w=cw, eid=f"lbl-{oid}")
                doc.add("items", f'<g id="{esc(oid)}" class="sc-el sc-outcome" data-kind="outcome" '
                                 f'data-label="{esc(word)}">{body}</g>')
                doc.box(oid, cx - cw / 2, ybot, cw, gx["foot_h"], kind="outcome", label=word)

    def _sc_over(self, p, it, cx, cy, bw, bh):
        """The second drawing of a cell, set over the first."""
        ov = it["over"]
        g = G.find(ov["glyph"]) or G.GLYPHS["protein"]
        oid = f"{it['id']}-over"
        cx, cy = self.ctx.at(oid, cx, cy)
        u = min(bw / g.w, bh / g.h, 46 * self.K.k * (ov.get("size") or 1) / max(g.w, g.h)) * self.ctx.scale(oid)
        col = self.ctx.color(oid, ov.get("color"), g.role)
        self.doc.add("items", G.draw(self.doc, g.name, cx, cy, g.w * u, g.h * u, color=col, eid=oid,
                                     cls="sc-el sc-glyph sc-over", params=ov.get("pose") or None,
                                     label=ov.get("label") or None))
        self.doc.box(oid, cx - g.w * u / 2, cy - g.h * u / 2, g.w * u, g.h * u, kind="item",
                     label=ov.get("label") or "", glyph=g.name)
        self.items[oid] = {"cx": cx, "cy": cy, "w": g.w * u, "h": g.h * u, "panel": p["id"]}

    def _sc_inset(self, p, it, cx, cy, w, gh):
        """A drawing with its gauge standing ON it: the drawing takes the cell, and at its right a slim white box
        holds the scale (the high end named on top, the low end under it, a marker at the level, and a small
        arrow beside the marker from where the level was: "meter_from")."""
        K, st, doc = self.K, self.st, self.doc
        line = st.fill == "none"
        lo, hi = it.get("meter_ends") or ["Low", "High"]
        es = K.sub * .92
        mw = _c8_gauge_w(self, it, w)
        calls = it.get("callouts") or []
        # (what the drawing's parts are called stands on the drawing as plain words, as a tissue is annotated; the
        # words may run into the room between the drawing and the box)
        gap = 2.5 * K.k
        bh = gh * .96
        cell = it.get("_c8_cell")
        if cell:                         # the drawing fills its cell from edge to edge, clipped by it
            g1, x_l, lab_w, cy, bh = _c8_bleed_box(self, it, cell, mw, gap)
        else:
            g1 = self._gsize(dict(it, meter=None), max(10 * K.k, w * .96 - mw - gap), bh)
            # the drawing at the cell's left, the box at its right: the same in every cell of the grid, whatever
            # is written between them
            lab_w = max(0.0, min(w * .96, max(g1[0] * 1.9, w * .8)) - g1[0] - gap - mw)
            x_l = cx - (g1[0] + lab_w + gap + mw) / 2
        gx_ = x_l + g1[0] / 2
        n0 = len(doc.layer("items"))
        self._glyph_item(p, dict(it, mark=None, step=None), gx_, cy, *g1)
        ink = _c8_ink(doc.layer("items")[n0]) if any(c.get("part") for c in calls) else []
        if cell:
            _c8_clip(self, it, cell, n0)
        ox, oy = self.ctx.at(it["id"], gx_, cy)
        lane = (cell[0] if cell else cx - w / 2, (cell[1] if cell else cy - gh / 2) + K.k,
                x_l + g1[0] + lab_w + gap - 2 * K.k, (cell[1] + cell[3] if cell else cy + gh / 2) - K.k)
        put = []
        for j, c in enumerate(calls):
            px, py = ox + (c["at"][0] - .5) * g1[0], oy + (c["at"][1] - .5) * g1[1]
            cid = f"{it['id']}-part{j + 1}"
            words = wrap(c["label"], w * .22, K.sub)
            tw = max(measure(l_, K.sub) for l_ in words)      # (whole, between the cell's left and the box)
            px = max(lane[0] + tw / 2, min(px, lane[2] - tw / 2))
            clear = False
            if c.get("part"):            # a named part: its word stands beside it, in clear ground
                px, py, clear = _c8_word_spot(px, py, tw, len(words) * K.sub * 1.2, ink, put, lane, K.sub)
            put.append((px - tw / 2, py - len(words) * K.sub * .6, px + tw / 2, py + len(words) * K.sub * .6))
            doc.add("items", f'<g id="{esc(cid)}" class="sc-el sc-callout sc-callout-word" data-kind="callout" '
                             f'data-label="{esc(c["label"])}">'
                             + doc.text(px, py, "\n".join(words), size=K.sub, color=st.ink,
                                        halo=None if line or clear else st.bg, eid=f"lbl-{cid}") + '</g>')
        mid = it["id"] + "-meter"
        bx = x_l + g1[0] + lab_w + gap
        if cell:
            g1 = (min(g1[0], cell[2]), min(g1[1], cell[3]))
        bx, by = self.ctx.at(mid, bx, cy - bh / 2)
        hi_l, lo_l = wrap(hi, mw - es * .6, es), wrap(lo, mw - es * .6, es)
        ty0 = by + es * .5 + len(hi_l) * es * 1.18 + es * .5          # the scale runs between the two names
        ty1 = by + bh - es * .5 - len(lo_l) * es * 1.18 - es * .5
        if ty1 - ty0 < es * 2.5:
            doc.tight = f'the gauge of "{it["label"] or it["id"]}"'
        mx = bx + mw / 2 - (es * .5 if it.get("meter_from") is not None else 0)
        edge = st.ink if line else S.mix(st.muted, st.bg, .45)
        body = (f'<rect x="{f(bx)}" y="{f(by)}" width="{f(mw)}" height="{f(bh)}" fill="{st.bg}" '
                f'stroke="{edge}" stroke-width="{f(K.line * .7)}"/>')
        body += doc.text(bx + mw / 2, by + es * .5, "\n".join(hi_l), size=es, color=st.ink, baseline="top",
                         eid=f"{mid}-high")
        body += doc.text(bx + mw / 2, by + bh - es * .5 - len(lo_l) * es * 1.18, "\n".join(lo_l), size=es,
                         color=st.ink, baseline="top", eid=f"{mid}-low")
        tk = es * .55
        body += (f'<path d="M{f(mx)},{f(ty0)} L{f(mx)},{f(ty1)} M{f(mx - tk)},{f(ty0)} L{f(mx + tk)},{f(ty0)} '
                 f'M{f(mx - tk)},{f(ty1)} L{f(mx + tk)},{f(ty1)}" {doc.line_paint(st.ink, K.line * 1.7)}/>')

        def Y(v):
            return ty1 - (ty1 - ty0) * max(.04, min(.96, v))
        my = Y(it["meter"])
        kc = st.bg if line else S.resolve_color(it.get("meter_color") or "#F2E935", st, "highlight")
        body += (f'<rect class="sc-meter-marker" x="{f(mx - es * .46)}" y="{f(my - es * .7)}" width="{f(es * .92)}" '
                 f'height="{f(es * 1.4)}" fill="{kc}" stroke="{st.ink}" stroke-width="{f(K.line * 1.4)}"/>')
        if it.get("meter_from") is not None and abs(Y(it["meter_from"]) - my) > es * .9:
            ac = st.ink if line else S.resolve_color(it.get("meter_arrow_color"), st, "inhibit")
            ax = mx + es * 1.25
            body += (f'<path class="sc-meter-arrow" d="M{f(ax)},{f(Y(it["meter_from"]))} L{f(ax)},'
                     f'{f(my + (1.6 if my < Y(it["meter_from"]) else -1.6) * K.k)}" '
                     f'{doc.line_paint(ac, K.line * 1.8)} marker-end="{doc.marker("arrow", ac)}"/>')
        doc.add("items", f'<g id="{esc(mid)}" class="sc-el sc-item sc-meter sc-meter-inset" data-kind="item" '
                         f'data-label="{esc(it["label"])}">{body}</g>')
        doc.box(mid, bx, by, mw, bh, kind="item", label=it["label"])
        return g1[0] + lab_w + gap + mw, max(g1[1], bh)

    def _sc_wash(self, p, y, h):
        """A band as one flat wash of its colour across the whole page width, no outline (Cell PMC9097488)."""
        st = self.st
        p["_wash"] = True
        if st.fill == "none":
            return
        col = self.pcol(p)
        col = col if (S.luminance(col) > .6 and not st.dark) else self.tint(col)
        self.doc.add("panels", f'<rect id="{esc(p["id"])}-wash" class="sc-el sc-band-wash" data-kind="wash" x="0" '
                               f'y="{f(y)}" width="{f(self.W)}" height="{f(h)}" fill="{col}"/>')

    def _sc_link_room(self, mine, w, n):
        """The room an arrow between two neighbours of a row needs for what is written on it (its caption, and
        the words that point onto it)."""
        K = self.K
        need = 0.0
        for l_ in self.spec.get("links") or []:
            if l_.get("from") in mine and l_.get("to") in mine and (l_.get("pointers") or l_.get("misses")):
                words = sum(measure(q["text"], K.sub, True) + 5 * K.k for q in l_.get("pointers") or [])
                cap = max([measure(t_, K.sub, True) for t_ in (l_.get("label") or "").split("\n")] + [0]) * .9
                need = max(need, words + 8 * K.k, cap)
        return min(need, w * .26)

    def _sc_pointers(self, l_, xa, xb, y):
        """Words over an arrow, each with a small pointer down onto the line: an arrow (it drives the step) or a
        bar (it holds the step back)."""
        K, st, doc = self.K, self.st, self.doc
        ps = l_["pointers"]
        lo, hi = min(xa, xb), max(xa, xb)
        ws = [measure(q["text"], K.sub, True) for q in ps]
        step = max((hi - lo) / (len(ps) + 1), 0)
        xs = [lo + step * (i + 1) for i in range(len(ps))]
        for i in range(1, len(xs)):      # words side by side keep clear of one another
            xs[i] = max(xs[i], xs[i - 1] + (ws[i - 1] + ws[i]) / 2 + 3 * K.k)
        shift = (sum(xs) / len(xs)) - (lo + hi) / 2
        xs = [x - shift for x in xs]
        out = ""
        for i, (q, x) in enumerate(zip(ps, xs)):
            pid = f"{l_['id']}-pointer{i + 1}"
            col = st.ink
            y0, y1 = y - 11 * K.k, y - (2.6 if q["type"] == "arrow" else 2.2) * K.k
            out += (f'<g id="{esc(pid)}" class="sc-el sc-pointer" data-kind="pointer" data-type="{q["type"]}" '
                    f'data-label="{esc(q["text"])}">'
                    f'<path d="M{f(x)},{f(y0)} L{f(x)},{f(y1)}" {doc.line_paint(col, K.line * .9)} '
                    f'marker-end="{doc.marker("arrow" if q["type"] == "arrow" else "tbar", col)}"/>'
                    + doc.text(x, y0 - K.sub * .75, self.ctx.label(pid, q["text"]), size=K.sub, weight="bold",
                               color=col, eid=f"lbl-{pid}") + '</g>')
        return out

    def _sc_miss(self, a, b, l_, A, B, col, dash):
        """A link that does not arrive: an arc that rises from its source, passes over the item it should have
        met and comes down beyond it (with the no-entry sign on its top when it is blocked)."""
        K, st, doc = self.K, self.st, self.doc
        sgn = 1 if B["cx"] > A["cx"] else -1
        gap = 3 * K.k
        x0, y0 = B["cx"] - sgn * (B["w"] / 2 + gap * 2.2), B["cy"] - B["h"] * .12
        x1, y1 = B["cx"] + sgn * (B["w"] / 2 + gap * 2.2), B["cy"] - B["h"] * .12
        top = B["cy"] - B["h"] / 2 - 9 * K.k
        d_ = (f'M{f(x0)},{f(y0)} C{f(x0 + sgn * (x1 - x0) * .02)},{f(top - (y0 - top) * .25)} '
              f'{f(x1 - sgn * abs(x1 - x0) * .02)},{f(top - (y1 - top) * .25)} {f(x1)},{f(y1)}')
        body = (f'<path d="{d_}" {doc.line_paint(col, K.line * 1.15, dash)} '
                f'marker-end="{doc.marker("arrow", col)}"/>')
        ay = .25 * y0 + .75 * (top - (y0 - top) * .25)          # the arc's highest point
        if l_.get("blocked"):
            s_ = 11 * K.k
            body += G.draw(doc, "blocked", B["cx"], ay, s_, s_, color=st.color("inhibit"), cls="sc-mark")
        lab = self.ctx.label(l_["id"], l_.get("label") or "")
        if lab:
            body += doc.text(B["cx"], ay - (9 if l_.get("blocked") else 4) * K.k, lab, size=K.sub, color=st.muted,
                             eid=f"lbl-{l_['id']}")
        doc.add("links", f'<g id="{esc(l_["id"])}" class="sc-el sc-relation sc-miss" data-kind="link" '
                         f'data-type="{esc(l_.get("type") or "activates")}" data-from="{esc(a)}" data-to="{esc(b)}">'
                         f'{body}</g>')

    def _sc_seat(self, counter, n):
        """Which lining cell the next seated member takes: spread along the lining, not side by side."""
        order = sorted(range(n), key=lambda i: ((i * 7 + 3) % n if n % 7 else (i * 5 + 2) % n))
        return order[counter[0] % n]

    def _sc_call_sides(self, calls):
        """Call-outs shared between the two sides of their element: when one side would carry two or more names
        more than the other, the free ones nearest the middle cross over (a side the spec gives is kept)."""
        calls = [dict(c) for c in calls or []]

        def sd(c):
            return c.get("side") or ("right" if c["at"][0] >= .5 else "left")
        for _ in range(len(calls)):
            left = [c for c in calls if sd(c) == "left"]
            right = [c for c in calls if sd(c) == "right"]
            if abs(len(left) - len(right)) <= 1:
                break
            full, other = (left, "right") if len(left) > len(right) else (right, "left")
            free = [c for c in full if not c.get("side")]
            if not free:
                break
            min(free, key=lambda c: abs(c["at"][0] - .5))["side"] = other
        return calls

    def _sc_key_entries(self):
        """The key's entries as (glyph, label, colour, shape): a shape is a plain mark drawn here (a part of an
        element: wedge, bar, triangle, bead, zigzag, hairpin, line, dot, box)."""
        lg = self.spec.get("legend")
        items = self._legend_items()
        shapes = {e["label"]: e.get("shape") for e in lg if isinstance(e, dict)} if isinstance(lg, list) else {}
        return [(g_, l_, c_, shapes.get(l_)) for g_, l_, c_ in items]

    def _sc_key_pose(self, label):
        """The pose a key entry gives its drawing ("legend": [{glyph, label, pose}]), or None."""
        lg = self.spec.get("legend")
        return next((e.get("pose") for e in lg if isinstance(e, dict) and e.get("label") == label
                     and e.get("pose")), None) if isinstance(lg, list) else None

    def _sc_key_w(self):
        """The width of the key when it stands as a column at the right of the panels ("legend_place": "right")."""
        K = self.K
        if self.spec.get("legend_place") != "right" or self.ctx.hidden("legend"):
            return 0
        ents = self._sc_key_entries()
        if not ents:
            return 0
        return K.sub * 2.7 + max(measure(e[1], K.sub) for e in ents) + K.pad * .3

    def _sc_key_column(self, x, y, w, h):
        K, st, doc = self.K, self.st, self.doc
        ents = self._sc_key_entries()
        step = min(K.sub * 2.0, max(K.sub * 1.35, (h - K.pad) / max(1, len(ents))))
        out = []
        for i, (g, lab, c, shape) in enumerate(ents):
            cy = y + K.pad * .5 + (i + .5) * step
            gg = G.find(g) or G.GLYPHS["protein"]
            col = S.resolve_color(c, st, gg.role if not shape else "neutral")
            if shape:
                mark = _sc_shape(doc, shape, x + K.sub * 1.0, cy, min(K.sub * 1.5, step * .82), col, K.line)
            else:
                u = min(K.sub * 1.7, step * .86) / max(gg.w, gg.h)
                mark = G.draw(doc, gg.name, x + K.sub * 1.0, cy, gg.w * u, gg.h * u, color=col, cls="sc-glyph",
                              params=self._sc_key_pose(lab))
            out.append(f'<g id="legend-{i + 1}" class="sc-el sc-key-entry" data-kind="key-entry" '
                       f'data-label="{esc(lab)}">{mark}'
                       + doc.text(x + K.sub * 2.3, cy, lab, size=K.sub, anchor="start", color=st.ink,
                                  eid=f"lbl-legend-{i + 1}") + '</g>')
        doc.add("legend", f'<g id="legend" class="sc-el sc-key sc-key-column" data-kind="key">{"".join(out)}</g>')
        doc.box("legend", x, y, w, len(ents) * step + K.pad, kind="key", label="")

    def _sc_name_spots(self, mx, my, hw, hh, size, th2, side=None):
        """Where a scene member's name may stand, nearest first: under it, over it, at its sides and corners, then
        the same a little further out. With a side given, only places on that side (nearest first)."""
        K = self.K
        gap = 1.2 * K.k

        def ring(d):
            below, above = my + hh + th2 + size * .15 + d, my - hh - th2 - size * .1 - d
            return {"bottom": (mx, below, "middle"), "top": (mx, above, "middle"),
                    "right": (mx + hw + gap + d, my, "start"), "left": (mx - hw - gap - d, my, "end"),
                    "bottom right": (mx + hw * .8 + d * .7, below - size * .45, "start"),
                    "bottom left": (mx - hw * .8 - d * .7, below - size * .45, "end"),
                    "top right": (mx + hw * .8 + d * .7, above + size * .4, "start"),
                    "top left": (mx - hw * .8 - d * .7, above + size * .4, "end")}
        if side == "inside":             # on the member itself
            return [(mx, my, "middle")]
        if side:
            near = {"top": ("top", "top right", "top left"), "bottom": ("bottom", "bottom right", "bottom left"),
                    "left": ("left",), "right": ("right",)}.get(side, (side,))
            return [ring(d)[near[0]] for d in (0, size * .7, size * 1.4)] + [
                ring(d)[k_] for d in (0, size * .7) for k_ in near[1:]]
        order = ("bottom", "top", "right", "left", "bottom right", "bottom left", "top right", "top left")
        return [ring(d)[k_] for d in (0, size * .6) for k_ in order]

    def _diagram(self, p, x, y, w, h):
        """The free panel: entities placed by "at" (or placed here) round and inside tinted regions, relations
        between them, an axis arrow, a small summary network in one corner and the key in a grey box inside."""
        _free_draw(self, p, x, y, w, h)

    def _corner_xy(self, corner, x, y, w, h, bw, bh, pad):
        """The top left of a box bw x bh set at a corner (or the middle of a side) of the room x, y, w, h."""
        bx = x + pad if "left" in corner else x + w - bw - pad if "right" in corner else x + (w - bw) / 2
        by = y + pad if "top" in corner else y + h - bh - pad if "bottom" in corner else y + (h - bh) / 2
        return bx, by

    def _key_box(self, key, corner, x, y, w, h, kid, out):
        """The key as a grey box inside a panel: one entry a line, its mark and its name (Nature)."""
        K, st, doc = self.K, self.st, self.doc
        line = st.fill == "none"
        size = K.sub
        mw = size * 1.5
        tw_max = max(w * .12, min(w * .2, max(measure(e["label"], size) for e in key)))
        rows = [wrap(e["label"], tw_max, size) for e in key]
        tw = max(measure(ln, size) for r_ in rows for ln in r_)
        pad = size * .9
        hs = [max(len(r_) * size * 1.2, mw) + size * .55 for r_ in rows]
        bw, bh = pad * 2 + mw + size * .7 + tw, pad * 1.6 + sum(hs) - size * .55
        bx, by = self._corner_xy(corner, x, y, w, h, bw, bh, K.pad * .5)
        bx, by = self.ctx.at(kid, bx, by)
        body = (f'<rect x="{f(bx)}" y="{f(by)}" width="{f(bw)}" height="{f(bh)}" '
                f'fill="{"none" if line else S.mix(st.muted, st.bg, .72)}" '
                f'stroke="{st.ink if line else "none"}" stroke-width="{f(K.line * .6)}"/>')
        yy = by + pad * .8
        for e, r_, hh in zip(key, rows, hs):
            g = G.find(e["glyph"]) or G.GLYPHS["protein"]
            u = mw / max(g.w, g.h) * (.72 if e.get("highlight") else 1)
            cy = yy + (hh - size * .55) / 2
            if _f7_is_rod(g, e.get("pose")):       # a filament drawn as a rod: a rod in the key, not a hairline
                body += _f7_rod(st, bx + pad + mw / 2, cy, mw * 1.5, mw * .36,
                                S.resolve_color(e.get("color"), st, g.role), K.line)
                body += doc.text(bx + pad + mw + size * .7, cy, "\n".join(r_), size=size, anchor="start",
                                 color=st.ink)
                yy += hh
                continue
            if e.get("highlight"):
                body += (f'<circle cx="{f(bx + pad + mw / 2)}" cy="{f(cy)}" r="{f(mw * .5)}" '
                         f'fill="{"none" if line else "#FFF6A6"}" stroke="{st.ink if line else "#F2D43D"}" '
                         f'stroke-width="{f(K.line)}"/>')
            body += G.draw(doc, g.name, bx + pad + mw / 2, cy, g.w * u, g.h * u,
                           color=S.resolve_color(e.get("color"), st, g.role), cls="sc-glyph",
                           params=e.get("pose") or None)
            body += doc.text(bx + pad + mw + size * .7, cy, "\n".join(r_), size=size, anchor="start", color=st.ink)
            yy += hh
        out.append(f'<g id="{esc(kid)}" class="sc-el sc-key sc-key-inside" data-kind="key">{body}</g>')
        doc.box(kid, bx, by, bw, bh, kind="key", label="")
        return (bx, by, bx + bw, by + bh)

    def _mini_net(self, net, x, y, w, h, nid, out):
        """A summary network in a corner: two (or three) names in a row and labelled arcs between them. An arc to
        a later name runs over the top, one back runs underneath, one on a name itself is a hook at its outer
        side (what feeds the first, what leaves the last)."""
        K, st, doc = self.K, self.st, self.doc
        names = net["nodes"]
        n = len(names)
        size = K.head * 1.05
        fam, nwt = _f7_net_type(net)
        tws = [measure(nm, size, nwt == "bold") for nm in names]
        gap = max(24 * K.k, size * 2.6)
        hook = 15 * K.k
        ah = 10 * K.k                      # how far an arc stands off the names
        lab = size * 1.15
        any_back = any(a["a"] > a["b"] for a in net["arrows"])
        bw = sum(tws) + gap * (n - 1) + 2 * hook
        bh = size * 1.3 + ah + lab + ((ah + lab) if any_back else 0)
        k_ = min(1.0, w * .42 / bw)
        if k_ < 1:
            size, gap, hook, bw = size * k_, gap * k_, hook * k_, bw * k_
            tws = [t_ * k_ for t_ in tws]
        bx, by = self._corner_xy(net["corner"], x, y, w, h, bw, bh, K.pad * .6)
        bx, by = self.ctx.at(nid, bx, by)
        cy = by + lab + ah + size * .65
        xs, xx = [], bx + hook
        for t_ in tws:
            xs.append((xx, xx + t_))
            xx += t_ + gap
        col = S.mix(st.ink, st.bg, .35) if not st.fill == "none" else st.ink
        lw = K.line * 1.5
        body = ""
        for i, nm in enumerate(names):
            body += doc.text((xs[i][0] + xs[i][1]) / 2, cy, nm, size=size, weight=nwt, color=st.ink,
                             eid=f"{nid}-node{i + 1}", family=fam)
        top, bot = cy - size * .62, cy + size * .62
        for j, a in enumerate(net["arrows"]):
            i0, i1 = a["a"], a["b"]
            mk = f'marker-end="{doc.marker(a["head"], col)}"'
            if i0 == i1:
                if i0 == 0:                # into the first name from its upper left
                    sx, sy = xs[0][0] - hook * .15, top - ah * .55
                    d = (f'M{f(sx)},{f(sy)} C{f(sx - hook * .95)},{f(sy - ah * .5)} {f(sx - hook * .95)},'
                         f'{f(cy + ah * .25)} {f(xs[0][0] - 2 * K.k)},{f(cy)}')
                    lx, ly = sx - hook * .3, sy - lab * .75
                else:                      # out of the last name to its upper right
                    ex, ey = xs[i0][1] + hook * .95, top - ah * .1
                    sx = xs[i0][1] - min(tws[i0] * .15, hook * .4)
                    d = (f'M{f(sx)},{f(top)} C{f(sx + hook * .2)},{f(top - ah * 1.1)} '
                         f'{f(ex - hook * .35)},{f(top - ah * 1.1)} {f(ex)},{f(ey)}')
                    lx, ly = (sx + ex) / 2, top - ah * .85 - lab * .75
            else:
                fwd = i1 > i0
                xa = xs[i0][1] - tws[i0] * .3 if fwd else xs[i0][0] + tws[i0] * .3
                xb = xs[i1][0] + tws[i1] * .3 if fwd else xs[i1][1] - tws[i1] * .3
                ya = top if fwd else bot
                yc = ya - ah * 1.25 if fwd else ya + ah * 1.25
                d = (f'M{f(xa)},{f(ya)} C{f(xa + (xb - xa) * .2)},{f(yc)} {f(xb - (xb - xa) * .2)},{f(yc)} '
                     f'{f(xb)},{f(ya - 1.5 * K.k if fwd else ya + 1.5 * K.k)}')
                lx, ly = (xa + xb) / 2, (top - ah - lab * .55) if fwd else (bot + ah + lab * .55)
            body += f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{f(lw)}" stroke-linecap="round" {mk}/>'
            if a["label"]:
                body += doc.text(lx, ly, a["label"], size=size * .92, color=st.ink, eid=f"{nid}-arc{j + 1}")
        out.append(f'<g id="{esc(nid)}" class="sc-el sc-inset" data-kind="inset">{body}</g>')
        doc.box(nid, bx, by, bw, bh, kind="inset", label=" ".join(names))
        return (bx, by, bx + bw, by + bh)

    # ------------------------------------------------------------------ the bottom strips
    def _takeaway_h(self, w):
        K = self.K
        lines = _balanced(self.ctx.label("takeaway", self.spec["takeaway"]), w - 4 * K.pad, K.head, True)
        return len(lines) * K.head * 1.22 + 1.6 * K.pad

    def _takeaway(self, x0, x1, y, h):
        K, st, doc = self.K, self.st, self.doc
        txt = self.ctx.label("takeaway", self.spec["takeaway"])
        lines = _balanced(txt, x1 - x0 - 4 * K.pad, K.head, True)
        fill = "#E3E3E3" if st.fill != "none" and not st.dark else st.bg
        if st.dark:
            fill = st.rule
        if st.card != "tint":         # a line of text over a thin rule, no band
            body = (f'<path d="M{f(x0)},{f(y + K.line)} L{f(x1)},{f(y + K.line)}" '
                    f'{doc.line_paint(st.rule, K.line * .7)}/>'
                    + doc.text((x0 + x1) / 2, y + h / 2 + K.line, "\n".join(lines), size=K.head,
                               weight="bold" if st.card != "plain" else None, eid="takeaway-text", lh=1.22))
        else:
            body = (f'<rect x="{f(x0)}" y="{f(y)}" width="{f(x1 - x0)}" height="{f(h)}" rx="{f(K.r * .6)}" '
                    f'fill="{fill}" stroke="{st.ink if st.fill == "none" else "none"}" '
                    f'stroke-width="{f(K.line * .7)}"/>'
                    + doc.text((x0 + x1) / 2, y + h / 2, "\n".join(lines), size=K.head, weight="bold",
                               eid="takeaway-text", lh=1.22))
        doc.add("takeaway", f'<g id="takeaway" class="sc-el sc-takeaway" data-kind="takeaway" '
                            f'data-label="{esc(txt)}">{body}</g>')
        doc.box("takeaway", x0, y, x1 - x0, h, kind="takeaway", label=txt)

    def _legend_items(self, flags=False):
        out = self._legend_items3()
        if flags:                        # (with whether each entry is ringed, for a key drawn inside a panel)
            lg = self.spec.get("legend")
            hi = {e["label"] for e in lg if e.get("highlight")} if isinstance(lg, list) else set()
            return [(g_, l_, c_, l_ in hi) for g_, l_, c_ in out]
        return out

    def _legend_items3(self):
        lg = self.spec.get("legend")
        if not lg:
            return []
        if isinstance(lg, list):
            # an entry with no colour of its own takes the colour of the thing in the figure it names
            named = {}
            for p in ([self.strip] if self.strip else []) + self.panels:
                for it in p["items"]:
                    named.setdefault(it["label"].lower(), it.get("color"))
                    for c in (it.get("scene") or {}).get("contents", []):
                        named.setdefault(c["label"].lower(), c.get("color"))
                for e in ((p.get("model") or {}).get("entities") or []) + (
                        (p.get("diagram") or {}).get("entities") or []):
                    if isinstance(e, dict):
                        named.setdefault(str(e.get("label") or e.get("name") or "").lower(), e.get("color"))
            return [(e["glyph"], e["label"], e.get("color") or named.get(e["label"].lower()))
                    for e in lg if e.get("label")]
        seen, out = set(), []

        def take(glyph, label, color):
            key = (glyph, str(color or "").lower())      # one glyph in two colours is two kinds of thing
            if label and key not in seen and label not in [o[1] for o in out]:
                seen.add(key)
                out.append((glyph, label, color))
        for p in ([self.strip] if self.strip else []) + self.panels:
            for e in (p.get("diagram") or {}).get("entities") or []:
                if e["glyph"] not in ("text", "step") and not e.get("chart"):
                    take(e["glyph"], e["label"], e.get("color"))
            for it in p["items"]:
                if it.get("scene"):
                    for c in it["scene"]["contents"]:
                        take(c["glyph"], c["label"], c.get("color"))
                    if it["scene"].get("lining"):
                        take(it["scene"]["lining"]["glyph"], it["scene"]["lining"]["label"],
                             it["scene"]["lining"].get("color"))
                    continue
                if not it.get("glyph"):
                    continue
                take(it["glyph"], it.get("legend") or it["label"], it.get("color"))
        return out[:8]

    def _legend_h(self, items, w):
        K = self.K
        rows = self._legend_rows(items, w)
        return len(rows) * K.sub * 2.3 + K.pad * .8

    def _legend_rows(self, items, w):
        K = self.K
        rows, cur, cw = [], [], 0
        for g, lab, c in items:
            iw = K.sub * 2.4 + measure(lab, K.sub) + K.pad * 1.4
            if cur and cw + iw > w - 2 * K.pad:
                rows.append(cur)
                cur, cw = [], 0
            cur.append((g, lab, c, iw))
            cw += iw
        if cur:
            rows.append(cur)
        return rows

    def _legend(self, items, x0, x1, y, h):
        K, st, doc = self.K, self.st, self.doc
        out = [f'<rect x="{f(x0)}" y="{f(y)}" width="{f(x1 - x0)}" height="{f(h)}" rx="{f(min(h / 2, K.r * 1.5))}" '
               f'fill="{st.bg}" stroke="{st.rule if st.fill != "none" else st.ink}" stroke-width="{f(K.line * .7)}"/>']
        rows = self._legend_rows(items, x1 - x0)
        for ri, row in enumerate(rows):
            tot = sum(r[3] for r in row)
            cx = (x0 + x1) / 2 - tot / 2
            cy = y + K.pad * .4 + (ri + .5) * K.sub * 2.3
            for g, lab, c, iw in row:
                gg = G.find(g) or G.GLYPHS["protein"]
                s = K.sub * 1.9 / max(gg.w, gg.h)
                out.append(G.draw(doc, gg.name, cx + K.sub * 1.1, cy, gg.w * s, gg.h * s,
                                  color=S.resolve_color(c, st, gg.role), cls="sc-glyph",
                                  params=self._sc_key_pose(lab)))
                out.append(doc.text(cx + K.sub * 2.4, cy, lab, size=K.sub, anchor="start", color=st.ink))
                cx += iw
        doc.add("legend", f'<g id="legend" class="sc-el sc-key" data-kind="key">{"".join(out)}</g>')
        doc.box("legend", x0, y, x1 - x0, h, kind="key", label="")


def _sc_rec_size(r):
    """How large a receptor at a contact is drawn: its own size, or somewhat larger than one standing alone."""
    return r.get("size") or 1.35


def _sc_angle(dx, dy):
    """The direction (dx, dy) on the page as an element's pose takes angles: degrees, 0 to the right, clockwise
    (y runs down the page)."""
    return math.degrees(math.atan2(dy, dx)) % 360


def _sc_unit(deg):
    a = math.radians(deg)
    return math.cos(a), math.sin(a)


def _sc_block_down(doc, cx, ya, yb, hw, col, eid):
    """A short block arrow pointing down from ya to yb, hw its half width at the head."""
    hl = min((yb - ya) * .55, hw * 1.3)
    d_ = (f'M{f(cx - hw * .5)},{f(ya)} L{f(cx + hw * .5)},{f(ya)} L{f(cx + hw * .5)},{f(yb - hl)} '
          f'L{f(cx + hw)},{f(yb - hl)} L{f(cx)},{f(yb)} L{f(cx - hw)},{f(yb - hl)} L{f(cx - hw * .5)},{f(yb - hl)} Z')
    ida = f' id="{esc(eid)}" class="sc-el sc-block-arrow" data-kind="arrow"' if eid else ' class="sc-block-arrow"'
    return f'<path{ida} d="{d_}" fill="{col}"/>'


def _sc_shape(doc, shape, cx, cy, s, col, lw):
    """A plain mark for a key entry that names a part of an element, s pt across: wedge (a spike: wide at the
    top), bar, triangle, bead, zigzag (a strand), hairpin, line, dot, box."""
    st = doc.style
    line = st.fill == "none"
    fill = st.bg if line else col
    edge = st.ink if line else S.darker(col, .25)
    pen = f'fill="{fill}" stroke="{edge}" stroke-width="{f(lw * .6)}" stroke-linejoin="round"'
    wire = f'fill="none" stroke="{st.ink if line else col}" stroke-width="{f(lw * 1.1)}" stroke-linecap="round" ' \
           f'stroke-linejoin="round"'
    h = s / 2
    if shape == "wedge":
        return (f'<path d="M{f(cx - h * .8)},{f(cy - h)} Q{f(cx)},{f(cy - h * 1.3)} {f(cx + h * .8)},{f(cy - h)} '
                f'L{f(cx + h * .28)},{f(cy + h)} L{f(cx - h * .28)},{f(cy + h)} Z" {pen}/>')
    if shape == "bar":
        return (f'<rect x="{f(cx - h * .3)}" y="{f(cy - h)}" width="{f(h * .6)}" height="{f(s)}" '
                f'rx="{f(h * .15)}" {pen}/>')
    if shape == "triangle":
        return (f'<path d="M{f(cx)},{f(cy - h * .6)} L{f(cx + h * .6)},{f(cy + h * .5)} '
                f'L{f(cx - h * .6)},{f(cy + h * .5)} Z" {pen}/>')
    if shape == "bead":
        return (f'<rect x="{f(cx - h * .62)}" y="{f(cy - h * .9)}" width="{f(h * 1.24)}" height="{f(h * 1.8)}" '
                f'rx="{f(h * .5)}" {pen}/>')
    if shape == "dot":
        return f'<circle cx="{f(cx)}" cy="{f(cy)}" r="{f(h * .6)}" {pen}/>'
    if shape == "box":
        return f'<rect x="{f(cx - h * .8)}" y="{f(cy - h * .6)}" width="{f(h * 1.6)}" height="{f(h * 1.2)}" {pen}/>'
    if shape == "zigzag":
        n = 7
        pts = [(cx - h * 1.1 + i * h * 2.2 / n, cy + (h * .5 if i % 2 else -h * .5)) for i in range(n + 1)]
        return '<path d="M' + " L".join(f"{f(a)},{f(b)}" for a, b in pts) + f'" {wire}/>'
    if shape == "hairpin":
        return (f'<path d="M{f(cx - h * 1.1)},{f(cy + h * .8)} L{f(cx - h * .15)},{f(cy + h * .8)} '
                f'L{f(cx - h * .15)},{f(cy - h * .2)} C{f(cx - h * .6)},{f(cy - h * 1.2)} {f(cx + h * .6)},'
                f'{f(cy - h * 1.2)} {f(cx + h * .15)},{f(cy - h * .2)} L{f(cx + h * .15)},{f(cy + h * .8)} '
                f'L{f(cx + h * 1.1)},{f(cy + h * .8)}" {wire}/>')
    return f'<path d="M{f(cx - h * 1.1)},{f(cy)} L{f(cx + h * 1.1)},{f(cy)}" {wire}/>'


_SCENE_RATIO = {"vessel": .4, "dish": .5, "tissue": .6, "none": .6, "room": .7, "circle": 1.0, "cell": .78}


def _ratio(sc):
    """Height over width of a scene's frame (an element used as the frame keeps its own shape)."""
    if sc["frame"] == "glyph":
        g = G.find(sc.get("frame_glyph") or "")
        return max(.3, min(1.4, g.h / g.w)) if g else _SCENE_RATIO["cell"]
    if sc["frame"] == "vessel" and sc.get("lining") and any(c.get("on") for c in sc["contents"]):
        return .52                    # (cells seated on the stroma under the vessel need the room between)
    return _SCENE_RATIO[sc["frame"]]


# ---------------------------------------------------------------------- helpers
def _tucked(p):
    """The items of a panel that are set on a corner of its scene (they take no slot of their own)."""
    if not any(it.get("scene") for it in p["items"]):
        return []
    return [it for it in p["items"] if it.get("corner") and not it.get("scene")]


def _zone(c):
    """Which side of a divided scene a content is on: 0, 1, or 2 for across the divide."""
    z = c.get("zone")
    return {"first": 0, "second": 1, "center": 2}.get(z, z if z in (0, 1, 2) else 0)


def _row_units(rows):
    """Relative heights of the rows of a compare table: a row of bars is taller than a row of marks."""
    out = []
    for r in rows:
        vals = [v for v in (r.get("values") or []) if v not in ("", None)]
        try:
            [float(v) for v in vals]
            out.append(1.9 if vals else 1.0)
        except (TypeError, ValueError):
            out.append(1.0)
    return out


def _share(need, free):
    """Heights for rows that want `need`: in proportion, never less than 60% of what each asked."""
    tot = sum(need) or 1
    hs = [free * n_ / tot for n_ in need]
    return hs


def _mark_svg(doc, mark, x, cy, s, col, anchor="middle"):
    """An up / down / cross / check / no-entry mark s tall centred at (x, cy) (or starting at x); "up2" and
    "down2" are two arrows side by side, for a larger change (Cell PMC9042943)."""
    gname = MARKS[mark][0]
    g = G.find(gname)
    w, h = s * g.w / max(g.w, g.h), s * g.h / max(g.w, g.h)
    k = 2 if mark.endswith("2") else 1
    tot = w * k + w * .35 * (k - 1)
    x0 = x if anchor == "start" else x - tot / 2
    return "".join(G.draw(doc, gname, x0 + w / 2 + i * w * 1.35, cy, w, h, color=col, cls="sc-mark") for i in range(k))


def _mark_w(mark, s):
    """How wide _mark_svg draws a mark s tall."""
    g = G.find(MARKS[mark][0])
    w = s * g.w / max(g.w, g.h)
    return w * 2.35 if mark.endswith("2") else w


def _balanced(text, max_w, size, bold=False):
    """Wrapped lines of about equal length: no lone word on the last line of a headline."""
    lines = wrap(text, max_w, size, bold)
    if len(lines) < 2:
        return lines
    lo, hi = max_w * .4, max_w
    for _ in range(14):
        mid = (lo + hi) / 2
        if len(wrap(text, mid, size, bold)) > len(lines):
            lo = mid
        else:
            hi = mid
    return wrap(text, hi, size, bold)


def _top_round(x, y, w, h, r):
    return (f"M{f(x)},{f(y + h)} L{f(x)},{f(y + r)} Q{f(x)},{f(y)} {f(x + r)},{f(y)} L{f(x + w - r)},{f(y)} "
            f"Q{f(x + w)},{f(y)} {f(x + w)},{f(y + r)} L{f(x + w)},{f(y + h)} Z")


def _chevron(xa, ya, xb, yb, t):
    """A block arrow from (xa, ya) to (xb, yb): a shaft 2t thick and a head 2.3t wide."""
    dx, dy = xb - xa, yb - ya
    L = math.hypot(dx, dy) or 1
    ux, uy = dx / L, dy / L
    nx, ny = -uy, ux
    hl = min(L * .55, t * 1.6)
    bx, by = xb - ux * hl, yb - uy * hl
    pts = [(xa + nx * t * .62, ya + ny * t * .62), (bx + nx * t * .62, by + ny * t * .62),
           (bx + nx * t * 1.25, by + ny * t * 1.25), (xb, yb), (bx - nx * t * 1.25, by - ny * t * 1.25),
           (bx - nx * t * .62, by - ny * t * .62), (xa - nx * t * .62, ya - ny * t * .62)]
    return "M" + " L".join(f"{f(px)},{f(py)}" for px, py in pts) + " Z"


# ---------------------------------------------------------------------- the free panel (a diagram)
# One subject, small drawings and words set round it, each with its own short arrow, a curved arrow carrying a
# number: how the journals' abstracts and summary figures compose a panel. Everything here is drawn from the
# panel's "diagram"; sizes of drawings follow the panel's box, type follows the page (so size.scale enlarges the
# words and leaves the arrangement as it is).
def _free_type_size(K, v, default):
    if isinstance(v, (int, float)):
        return K.lab * v
    return {"headline": K.head, "small": K.sub, "label": K.lab}.get(v, default)


def _free_need(A, p, w):
    """The height a panel's diagram asks for at this width: its own shape, and a little more when the type is
    enlarged (the words need the room; the drawings stay as they are)."""
    if p["diagram"].get("h_mm"):           # a row height asked for: exactly that, at any type size
        return _f7_pt(A, p["diagram"]["h_mm"])
    if _f8_auto(p["diagram"]["entities"]):   # scenes and statistics set in their declared order: what they take
        return _f8_auto_need(A, p, w)
    s = getattr(A.doc, "scale", 1) or 1
    return w * p["diagram"]["aspect"] * (1 + .45 * (s - 1) if s > 1 else 1)


def _free_unit(A, w, h):
    """The size of a drawing of "size": 1, from the panel's box (not from the type: the same at any scale)."""
    kk = A.K.k / (getattr(A.doc, "scale", 1) or 1)
    return max(6.5 * kk, min(w * .045, h * .09, 13 * kk))


def _free_measure(A, e, base, w):
    """What an entity will take: its drawing's box (gw, gh after any turn), the words and their type."""
    K = A.K
    if e.get("block"):                      # a statistic with its heading, arrow, range and caption: one block
        return _f8_block_measure(A, e, w)
    size = _free_type_size(K, e.get("label_size"), K.lab)
    bold = bool(e.get("bold"))
    m = {"size": size, "bold": bold, "lines": [], "tw": 0.0, "th": 0.0}
    lab = A.ctx.label(e["id"], e["label"])
    if e["glyph"] == "step":
        r = K.head * .62 * e["size"]
        m.update(kind="step", gw=2 * r, gh=2 * r, r=r, text=lab)
        return m
    if lab:
        room = (e.get("width") or .96) * w if e["glyph"] == "text" else max(w * .3, size * 7)
        m["lines"] = wrap(lab, max(room, size * 3), size, bold)
        m["tw"] = max(measure(ln, size, bold) for ln in m["lines"])
        m["th"] = len(m["lines"]) * size * 1.2
    if e["glyph"] == "text":
        pad = size * .5 if e.get("box") else 0
        sr = K.head * .62 if e.get("step") else 0          # a numbered badge over the words' first letters
        _f8_unit_measure(e, m)             # (a statistic's unit sign is set small: the words are narrower)
        m.update(kind="text", gw=m["tw"] + 2 * pad, gh=m["th"] + 2 * pad + (sr * 2.3 if sr else 0), pad=pad, sr=sr)
        return m
    g = G.find(e["glyph"]) or G.GLYPHS["protein"]
    s_ = base * e["size"] * A.ctx.scale(e["id"]) * (1.05 if g.name in SMALL else 1.9) / math.sqrt(g.w * g.h)
    s_ = min(s_, w * .96 / g.w)
    gw, gh = g.w * s_, g.h * s_
    if e.get("chart"):                      # a small chart: a readable size, larger with "size"
        cw_ = min(w * .5, 84 * K.k / (getattr(A.doc, "scale", 1) or 1) * e["size"])
        m.update(kind="chart", gw=cw_, gh=cw_ * .74, lines=[], tw=0.0, th=0.0)
        _f9_chart_measure(A, e, m, w)      # (with tick values or a colour key: the plot and what stands round it)
        return m
    n = e.get("count") or 1
    names = e.get("names") or []
    ns = size * (e.get("name_size") or 1)       # (the letter beside each copy may be larger than the label)
    nw = max([measure(q, ns, True) for q in names] + [0])
    spots = [(0.0, 0.0)]
    if n > 1 and e.get("cluster"):          # a loose cluster: a seeded spiral, each copy nudged off its place
        rnd = random.Random(zlib.crc32(e["id"].encode()))
        pitch = max(gw, gh) * .98
        spots = []
        for i in range(n):
            rr, th_ = pitch * .58 * math.sqrt(i + .35), i * 2.39996 + rnd.uniform(-.25, .25)
            spots.append((rr * math.cos(th_) + rnd.uniform(-.1, .1) * pitch, rr * math.sin(th_) * .92))
    elif n > 1:                             # a row (two rows when many)
        cols = e.get("per_row") or (n if n <= 6 else math.ceil(n / 2))
        px_ = gw * 1.18 + (nw + ns * .3 - gw * .24 if names else 0)
        spots = [((i % cols - (min(cols, n) - 1) / 2) * px_, (i // cols - ((n - 1) // cols) / 2) * gh * 1.15)
                 for i in range(n)]
    if names:                               # (the names stand at the right of each copy: the row is centred)
        spots = [(px - (nw + ns * .12) / 2, py) for px, py in spots]
    x0, x1 = min(p[0] for p in spots) - gw / 2, max(p[0] for p in spots) + gw / 2 + (nw + ns * .12 if names else 0)
    y0, y1 = min(p[1] for p in spots) - gh / 2, max(p[1] for p in spots) + gh / 2
    spots = [(px - (x0 + x1) / 2, py - (y0 + y1) / 2) for px, py in spots]
    m["name_w"], m["name_size"] = nw, ns
    ang = e.get("angle") or 0
    ca, sa = abs(math.cos(math.radians(ang))), abs(math.sin(math.radians(ang)))
    ew, eh = x1 - x0, y1 - y0
    m.update(kind="glyph", g=g, one=(gw, gh), spots=spots, gw=ew * ca + eh * sa, gh=ew * sa + eh * ca)
    return m


def _free_place(ents, rels, M, w, h, pad, gap):
    """A place (in the box, from its top left) for every entity: where "at" says, else subjects first (the
    largest drawings, across the middle), then each of the rest beside what it is related to: what leads to a
    subject on one side, what follows from it on the other; what is related to nothing along the bottom.
    Boxes that still overlap are pushed apart."""
    pos = {e["id"]: [e["at"][0] * w, e["at"][1] * h] for e in ents if e.get("at")}
    todo = [e for e in ents if not e.get("at")]
    if not todo:
        return pos
    ext = {}
    for e in ents:                        # the room a drawing and the words under it take
        m = M[e["id"]]
        lab = m["kind"] == "glyph" and e.get("label_side") != "none"
        ext[e["id"]] = (max(m["gw"], m["tw"] if lab else 0) + 2 * pad, m["gh"] + (m["th"] if lab else 0) + 2 * pad)
    by_id = {r["id"]: r for r in rels}
    nb = {}
    for r in rels:
        a, b = r["from"], r["to"]
        while isinstance(b, str) and b in by_id:
            b = by_id[b]["to"]
        if isinstance(a, str) and isinstance(b, str) and a in ext and b in ext and a != b:
            nb.setdefault(a, []).append((b, 1))
            nb.setdefault(b, []).append((a, -1))
    if not nb and not pos:                # nothing is related to anything: a grid, in the order given
        n = len(todo)
        cols = max(1, min(n, round(math.sqrt(n * w / max(h, 1.0)))))
        rows = math.ceil(n / cols)
        for i, e in enumerate(todo):
            r_, c_ = divmod(i, cols)
            pos[e["id"]] = [(c_ + .5) / min(cols, n - r_ * cols) * w, (r_ + .5) / rows * h]
        return pos
    drawn = [e for e in todo if M[e["id"]]["kind"] == "glyph"]
    top = max([e["size"] for e in drawn] + [0])
    subj = [e for e in drawn if e["size"] >= max(2.0, top * .7)]
    if not subj and not pos:              # no subject: what most things are related to stands in the middle
        subj = [max(drawn or todo, key=lambda e: len(nb.get(e["id"], ())))]
    row = w >= h
    for i, e in enumerate(subj):
        t = (i + .5) / len(subj)
        pos[e["id"]] = [t * w, h / 2] if row else [w / 2, t * h]
    rest = [e for e in todo if e["id"] not in pos]
    groups, loose = {}, []
    for _ in range(len(rest) + 1):
        left = []
        for e in rest:
            hit = next(((o, d) for o, d in nb.get(e["id"], ()) if o in pos), None)
            if hit:
                groups.setdefault((hit[0], hit[1]), []).append(e)
                pos[e["id"]] = list(pos[hit[0]])         # (its anchor's place, until its ring is set below)
            else:
                left.append(e)
        if len(left) == len(rest):
            break
        rest = left
    loose = rest
    crowd = len(subj) > 1
    for (anchor, d), mem in groups.items():
        ax, ay = pos[anchor]
        aw, ah = ext[anchor]
        # d = 1: these lead to the anchor (they stand before it); -1: they follow from it
        mid = (180 if d == 1 else 0) if not (crowd and row) else (-90 if d == 1 else 90)
        if crowd and not row:
            mid = 180 if d == 1 else 0
        spread = min(150, 50 * (len(mem) - 1))
        for i, e in enumerate(mem):
            a_ = math.radians(mid + (i - (len(mem) - 1) / 2) * (spread / max(1, len(mem) - 1)))
            ew, eh = ext[e["id"]]
            pos[e["id"]] = [ax + (aw / 2 + ew / 2 + gap) * math.cos(a_), ay + (ah / 2 + eh / 2 + gap) * math.sin(a_)]
    for i, e in enumerate(loose):
        pos[e["id"]] = [(i + .5) / len(loose) * w, h - ext[e["id"]][1] / 2]
    free = [e["id"] for e in todo]

    def keep(i_):
        ew, eh = ext[i_]
        pos[i_][0] = max(min(ew / 2, w / 2), min(w - min(ew / 2, w / 2), pos[i_][0]))
        pos[i_][1] = max(min(eh / 2, h / 2), min(h - min(eh / 2, h / 2), pos[i_][1]))
    for _ in range(40):
        moved = False
        for a in free:
            keep(a)
            for b in pos:
                if a == b:
                    continue
                ox = (ext[a][0] + ext[b][0]) / 2 - abs(pos[a][0] - pos[b][0])
                oy = (ext[a][1] + ext[b][1]) / 2 - abs(pos[a][1] - pos[b][1])
                if ox <= 0 or oy <= 0:
                    continue
                share = .5 if b in free else 1.0
                if ox < oy:
                    sg = 1 if pos[a][0] >= pos[b][0] else -1
                    pos[a][0] += sg * ox * share
                else:
                    sg = 1 if pos[a][1] >= pos[b][1] else -1
                    pos[a][1] += sg * oy * share
                moved = True
            keep(a)
        if not moved:
            break
    if len(free) == len(ents) and len(ents) > 1:      # all placed here: opened out to use the panel's box
        x0 = min(pos[i_][0] - ext[i_][0] / 2 for i_ in free)
        x1 = max(pos[i_][0] + ext[i_][0] / 2 for i_ in free)
        y0 = min(pos[i_][1] - ext[i_][1] / 2 for i_ in free)
        y1 = max(pos[i_][1] + ext[i_][1] / 2 for i_ in free)
        mw, mh = max(ext[i_][0] for i_ in free), max(ext[i_][1] for i_ in free)
        fx = max(1.0, min(1.8, (w * .94 - mw) / max(1.0, x1 - x0 - mw)))
        fy = max(1.0, min(1.5, (h * .94 - mh) / max(1.0, y1 - y0 - mh)))
        for i_ in free:
            pos[i_][0] = w / 2 + (pos[i_][0] - (x0 + x1) / 2) * fx
            pos[i_][1] = h / 2 + (pos[i_][1] - (y0 + y1) / 2) * fy
            keep(i_)
    return pos


def _free_regions(A, dg, pid, x, y, w, h, out):
    """The regions behind a diagram: tinted discs, ellipses and rounded boxes, a half of the panel as a wash
    (with a rule on its inner edge), a keyline box with a pictogram on its edge (a room)."""
    K, st, doc = A.K, A.st, A.doc
    line = st.fill == "none"
    for i, reg in enumerate(dg.get("regions") or []):
        rid = reg.get("id") or f"{pid}-region" + (str(i + 1) if i else "")
        if A.ctx.hidden(rid):
            continue
        rx, ry = x + reg["at"][0] * w, y + reg["at"][1] * h
        fill = "none"
        if reg.get("fill") is not False and (reg.get("color") or not reg.get("line")) and not line:
            base = S.resolve_color(reg.get("color"), st, "cell_3")
            fill = base if str(reg.get("color") or "").startswith("#") else S.mix(base, st.bg, .7)
        lc = S.resolve_color(reg.get("line_color"), st, "neutral") if reg.get("line_color") else (
            st.ink if line else S.mix(st.ink, st.bg, .3))
        edge = 'stroke="none"'
        if reg.get("line") or line:
            edge = f'stroke="{lc}" stroke-width="{f(K.line * .8)}"' + (
                f' stroke-dasharray="{f(3 * K.k)} {f(2.2 * K.k)}"' if reg.get("line") == "dashed" else "")
        sh = reg["shape"]
        if sh == "page":                  # a keyline (and a ground) round the whole figure
            m_ = K.line * .6
            doc.add("callout", f'<rect id="{esc(rid)}" class="sc-el sc-region sc-page-frame" data-kind="region" '
                               f'data-shape="page" x="{f(m_)}" y="{f(m_)}" width="{f(A.W - 2 * m_)}" '
                               f'height="{f(A.H - 2 * m_)}" fill="{fill}" {edge}/>')
            continue
        if sh == "disc":
            r = min(reg["r"] * h, w * .5)
            shape = f'<circle cx="{f(rx)}" cy="{f(ry)}" r="{f(r)}" fill="{fill}" {edge}/>'
            rb = (rx - r, ry - r, 2 * r, 2 * r)
        elif sh in ("left", "right", "top", "bottom"):
            sp = reg.get("split") or .5
            rb = {"left": (x, y, w * sp, h), "right": (x + w * (1 - sp), y, w * sp, h),
                  "top": (x, y, w, h * sp), "bottom": (x, y + h * (1 - sp), w, h * sp)}[sh]
            shape = (f'<rect x="{f(rb[0])}" y="{f(rb[1])}" width="{f(rb[2])}" height="{f(rb[3])}" fill="{fill}" '
                     f'stroke="none"/>')
            if reg.get("line") or line:            # the rule between this half and the other
                x_ = rb[0] + rb[2] if sh == "left" else rb[0]
                y_ = rb[1] + rb[3] if sh == "top" else rb[1]
                d_ = (f"M{f(x_)},{f(rb[1])} L{f(x_)},{f(rb[1] + rb[3])}" if sh in ("left", "right") else
                      f"M{f(rb[0])},{f(y_)} L{f(rb[0] + rb[2])},{f(y_)}")
                shape += f'<path d="{d_}" fill="none" {edge}/>'
            rx, ry = rb[0] + rb[2] / 2, rb[1] + rb[3] / 2
        else:
            bw, bh = reg["size"][0] * w, reg["size"][1] * h
            rb = (rx - bw / 2, ry - bh / 2, bw, bh)
            if sh == "ellipse":
                shape = f'<ellipse cx="{f(rx)}" cy="{f(ry)}" rx="{f(bw / 2)}" ry="{f(bh / 2)}" fill="{fill}" {edge}/>'
            else:
                rr = min(min(bw, bh) * .28, 9 * K.k) if reg.get("line") else min(bw, bh) * .28
                shape = (f'<rect x="{f(rb[0])}" y="{f(rb[1])}" width="{f(bw)}" height="{f(bh)}" rx="{f(rr)}" '
                         f'fill="{fill}" {edge}/>')
        extra, top = "", rb[1]
        t_ = max(11 * K.k, K.lab * 1.9)
        for key, corner in (("icon", reg.get("icon_corner") or "top"), ("badge", "bottom left")):
            if not reg.get(key):
                continue
            g = G.find(reg[key]) or G.GLYPHS["house"]
            ix = rb[0] + t_ * .2 if "left" in corner else rb[0] + rb[2] - t_ * .2 if "right" in corner else rx
            iy = rb[1] + rb[3] - t_ * .2 if "bottom" in corner else rb[1]
            tile = key == "icon"               # (a badge is a sign in its own right: a chip, a tag)
            u = t_ * (.78 if tile else 1.0) / max(g.w, g.h)
            extra += (f'<g id="{esc(rid)}-{key}" class="sc-el sc-region-sign" data-kind="sign" '
                      f'data-glyph="{g.name}">' + (
                          f'<rect x="{f(ix - t_ / 2)}" y="{f(iy - t_ / 2)}" width="{f(t_)}" '
                          f'height="{f(t_)}" rx="{f(t_ * .18)}" '
                          f'fill="{st.bg if line else S.mix(st.muted, st.bg, .72)}" '
                          f'stroke="{lc}" stroke-width="{f(K.line * .6)}"/>' if tile else "")
                      + G.draw(doc, g.name, ix, iy, g.w * u, g.h * u, color=st.ink if tile else None,
                               cls="sc-glyph") + '</g>')
            doc.box(f"{rid}-{key}", ix - t_ / 2, iy - t_ / 2, t_, t_, kind="sign", label="")
            A._free_avoid.append((ix - t_ / 2, iy - t_ / 2, ix + t_ / 2, iy + t_ / 2))
            if "bottom" not in corner and "left" not in corner and "right" not in corner:
                top = rb[1] + t_ / 2
        if reg.get("label"):
            ls = _free_type_size(K, reg.get("label_size"), K.lab)
            extra += doc.text(rx, top + ls * .95, reg["label"], size=ls, color=st.ink, eid=f"lbl-{rid}",
                              max_w=rb[2] * .92)
            tw = min(measure(reg["label"], ls), rb[2] * .92)
            A._free_avoid.append((rx - tw / 2, top + ls * .3, rx + tw / 2, top + ls * 1.6))
        out.append(f'<g id="{esc(rid)}" class="sc-el sc-region" data-kind="region" data-shape="{sh}">'
                   f'{shape}{extra}</g>')
        doc.box(rid, *rb, kind="region", label=reg.get("label") or "")
        if reg.get("id"):
            A._free_regions[rid] = {"x": rb[0] + rb[2] / 2, "y": rb[1] + rb[3] / 2, "w": rb[2], "h": rb[3]}


def _free_axis(A, dg, pid, x, y, w, h, out):
    """An arrow along the bottom of the panel with its name set in the line ("x"), a rule up its left ("y").
    Returns the room the rule and its name take at the left."""
    K, st, doc = A.K, A.st, A.doc
    ax = dg.get("axis")
    if not ax or A.ctx.hidden(f"{pid}-axis"):
        return 0.0
    col, lw = st.ink, K.line * 1.15
    yb = y + h
    body = ""
    x0 = x
    if "y" in ax:                         # the rule up the left, its name (a day, a condition) at its head
        if ax["y"]:
            tw_ = measure(ax["y"], K.head, True)
            body += doc.text(x, y + K.head * .6, ax["y"], size=K.head, weight="bold", color=col, anchor="start",
                             eid=f"{pid}-axis-y")
            A._free_avoid.append((x, y, x + tw_, y + K.head * 1.3))
            x0 = x + tw_ + K.head * .5
        body += f'<path d="M{f(x0)},{f(y)} L{f(x0)},{f(yb)}" {doc.line_paint(col, lw)}/>'
    hd = st.arrow_size * max(1.0, min(K.k, 1.3)) * 1.25
    name = ax.get("x") or ""
    tw = measure(name, K.lab, True) + K.lab * .8 if name else 0
    mx = x + w / 2
    segs = [(x0, mx - tw / 2), (mx + tw / 2, x + w - hd * .7)] if name else [(x0, x + w - hd * .7)]
    for a_, b_ in segs:
        body += f'<path d="M{f(a_)},{f(yb)} L{f(b_)},{f(yb)}" {doc.line_paint(col, lw)}/>'
    body += (f'<path d="M{f(x + w)},{f(yb)} L{f(x + w - hd)},{f(yb - hd * .42)} L{f(x + w - hd)},{f(yb + hd * .42)} Z" '
             f'fill="{col}"/>')
    if name:
        body += doc.text(mx, yb, name, size=K.lab, weight="bold", color=col, eid=f"{pid}-axis-x")
    out.append(f'<g id="{esc(pid)}-axis" class="sc-el sc-axis" data-kind="axis">{body}</g>')
    doc.box(f"{pid}-axis", x, yb - K.lab * .6, w, K.lab * 1.2, kind="axis", label=name)
    A._free_avoid.append((x, yb - K.lab * .7, x + w, yb + K.lab * .7))
    return x0 - x + (2 * K.k if "y" in ax else 0)


def _free_label_spot(A, e, m, cx, cy, bw, bh, box, taken, chords):
    """Where an entity's words stand: the side asked for, an offset, or (asked for nothing) the first of below,
    above, right, left that is clear of the other drawings, of words already set and of the lines that will be
    drawn, inside the panel's box. Returns (x of the block's middle, y of its middle)."""
    K = A.K
    x, y, w, h = box
    tw, th = m["tw"], m["th"]
    gap = 1.6 * K.k
    spots = {"below": (cx, cy + bh / 2 + gap + th / 2), "above": (cx, cy - bh / 2 - gap - th / 2),
             "right": (cx + bw / 2 + gap * 1.4 + tw / 2, cy), "left": (cx - bw / 2 - gap * 1.4 - tw / 2, cy),
             "inside": (cx, cy)}
    side = e.get("label_side")
    if isinstance(side, list):
        return cx + side[0] * w, cy + side[1] * h
    if side in spots:
        return spots[side]

    def cost(name):
        lx, ly = spots[name]
        r = (lx - tw / 2, ly - th / 2, lx + tw / 2, ly + th / 2)
        c = sum(_overlap(r, q) for q in taken)
        c += 4 * tw * th * (max(0, x - r[0]) + max(0, r[2] - x - w) + max(0, y - r[1]) + max(0, r[3] - y - h)) \
            / max(1.0, min(tw, th))
        c += sum(tw * th * .5 for p_, q_ in chords if seg_rect(p_, q_, r))
        return c
    return spots[min(("below", "above", "right", "left"), key=cost)]


def _free_draw(A, p, x, y, w, h):
    """The panel's diagram in the box x, y, w, h."""
    K, st, doc, ctx = A.K, A.st, A.doc, A.ctx
    dg = p["diagram"]
    pid = p["id"]
    line = st.fill == "none"
    if not hasattr(A, "_free"):
        A._free, A._free_avoid = {}, []
    out = []
    n0 = len(A._free_avoid)
    A._free_regions = {}
    dx = _free_axis(A, dg, pid, x, y, w, h, out)     # (what is placed is placed inside the axes)
    x, w = x + dx, w - dx
    ents = [e for e in dg["entities"] if not ctx.hidden(e["id"])]
    auto = _f8_auto(ents)
    base = _free_unit(A, w, 1e9 if auto else h)
    M = {e["id"]: _free_measure(A, e, base, w) for e in ents}
    pos = (_f9_placed(ents, M, _f8_arrange(A, ents, M, x, w)[0], w, h) if auto else
           _free_place(ents, dg["relations"], M, w, h, 2.5 * K.k, 15 * K.k))
    pos = _f8_rows(A, dg, M, pos, w, h)
    centre, rects = _f7_centres(A, ents, M, pos, x, y, w, h)
    centre, rects = _f9_clear_charts(A, ents, M, centre, rects, x, y, w, h, dg["relations"])
    dg = _f7_fit_regions(dg, rects, x, y, w, h)      # (a region asked round some entities takes their place)
    _free_regions(A, dg, pid, x, y, w, h, out)
    key = dg.get("key") or ([{"glyph": g_, "label": l_, "color": c_, "highlight": h_}
                             for g_, l_, c_, h_ in A._legend_items(True)]
                            if A.spec.get("legend_place") == "inside" else [])
    corner_boxes = []
    posed = {}
    for e in dg["entities"]:               # a key's swatch is drawn as the entity is (a filament as a rod)
        if e.get("pose"):
            posed.setdefault(e["glyph"], e["pose"])
    key = [dict(k_, pose=k_.get("pose") or A._sc_key_pose(k_["label"]) or posed.get(k_["glyph"])) for k_ in key]
    if key and not ctx.hidden(f"{pid}-key"):
        corner = dg.get("key_corner") or A.spec.get("legend_corner") or "left"
        corner_boxes.append(A._key_box(key, corner, x, y, w, h, f"{pid}-key", out))
    boxes = {}
    chords = [(centre[r["from"]], centre[r["to"]]) for r in dg["relations"]
              if isinstance(r["from"], str) and isinstance(r["to"], str) and r["from"] in centre and r["to"] in centre]
    labels = list(corner_boxes) + A._free_avoid[n0:]
    lab_rects, late, own = [], [], {}
    for e in ents:
        eid, m = e["id"], M[e["id"]]
        cx, cy = centre[eid]
        col_given = e.get("color")
        if m["kind"] == "step":
            out.append(f'<g id="{esc(eid)}" class="sc-el sc-item sc-step-item" data-kind="item" '
                       f'data-label="{esc(m["text"])}">{A._step(cx, cy, m["text"], m["r"])}</g>')
            doc.box(eid, cx - m["r"], cy - m["r"], 2 * m["r"], 2 * m["r"], kind="item", label=m["text"])
            boxes[eid] = {"x": cx, "y": cy, "w": 2 * m["r"], "h": 2 * m["r"]}
            continue
        if m["kind"] == "chart" and m.get("plot"):
            _f9_chart(A, e, m, cx, cy)
            boxes[eid] = {"x": cx, "y": cy, "w": m["gw"], "h": m["gh"]}
            continue
        if m["kind"] == "chart":
            kw_ = _f8_chart_key(A, e, cx, cy, m["gw"], m["gh"])       # (its colour key at the right, if asked)
            A._chart(p, {"id": eid, "chart": dict(e["chart"], title="") if kw_ else e["chart"],
                         "label": e["label"]}, cx - kw_ / 2, cy, m["gw"] - kw_, m["gh"])
            boxes[eid] = {"x": cx, "y": cy, "w": m["gw"], "h": m["gh"]}
            continue
        if m["kind"] == "statblock":
            out.append(_f8_block_draw(A, e, m, cx, cy))
            boxes[eid] = {"x": cx, "y": cy, "w": m["gw"], "h": m["gh"]}
            lab_rects.append((eid, rects[eid]))
            continue
        tcol = S.resolve_color(e.get("label_color") or (col_given if m["kind"] == "text" else None), st, "accent") \
            if (e.get("label_color") or (col_given and m["kind"] == "text")) else st.ink
        wt = "bold" if m["bold"] else None
        if m["kind"] == "text":           # words alone, set where they are asked for
            gw, gh = m["gw"], m["gh"]
            ty = cy + (m["sr"] * 1.15 if m["sr"] else 0)
            body = ""
            if e.get("box"):
                bc = S.resolve_color(e["box_color"], st, "accent") if e.get("box_color") else (
                    tcol if col_given else st.ink if line else S.mix(st.ink, st.bg, .25))
                dash = f' stroke-dasharray="{f(3 * K.k)} {f(2.2 * K.k)}"' if e["box"] == "dashed" else ""
                body += (f'<rect x="{f(cx - gw / 2)}" y="{f(cy - gh / 2)}" width="{f(gw)}" height="{f(gh)}" '
                         f'rx="{f(m["size"] * .6 if e["box"] == "dashed" else 0)}" fill="{st.bg}" stroke="{bc}" '
                         f'stroke-width="{f(K.line * (.8 if e["box"] == "dashed" else 1.1))}"{dash}/>')
            al = e.get("align")
            tx, anc = (cx - m["tw"] / 2, "start") if al == "left" else (cx + m["tw"] / 2, "end") if al == "right" \
                else (cx, "middle")
            # (a statistic set large is display type: its id says so, and the type check leaves it out)
            if m.get("unit"):             # its unit sign small, on the number's baseline
                body += _f8_stat_text(doc, cx - m["tw"] / 2, ty, m["unit"], m["size"], tcol, f"lbl-{eid}-stat", wt)
            else:
                body += doc.text(tx, ty, "\n".join(m["lines"]), size=m["size"], color=tcol,
                                 eid=f"lbl-{eid}" + ("-stat" if e.get("stat") else ""), weight=wt,
                                 italic=bool(e.get("italic")), anchor=anc, lh=1.2)
            if m["sr"]:
                body += A._step(cx - m["tw"] / 2 + m["sr"], cy - gh / 2 + m["sr"], e["step"], m["sr"])
            # (words in a box are a flag: it is drawn over the lines, so a path can run through its place)
            (late if e.get("box") else out).append(
                f'<g id="{esc(eid)}" class="sc-el sc-item sc-words{" sc-flag" if e.get("box") else ""}" '
                f'data-kind="item" data-label="{esc(e["label"])}">{body}</g>')
            doc.box(eid, cx - gw / 2, cy - gh / 2, gw, gh, kind="item", label=e["label"])
            boxes[eid] = {"x": cx, "y": cy, "w": gw + 2 * K.k, "h": gh + 1 * K.k}
            lab_rects.append((eid, rects[eid]))
            continue
        g = m["g"]
        gw, gh = m["one"]
        bw_, bh_ = m["gw"], m["gh"]
        col = ctx.color(eid, col_given, g.role)
        body = ""
        if e.get("highlight"):            # a pale yellow ring: the state that matters
            body += (f'<circle cx="{f(cx)}" cy="{f(cy)}" r="{f(max(bw_, bh_) * .5 + 1.1 * K.k)}" '
                     f'fill="{"none" if line else "#FFF6A6"}" stroke="{st.ink if line else "#F2D43D"}" '
                     f'stroke-width="{f(K.line * 1.1)}"/>')
        cols = e.get("colors") or []
        art = "".join(G.draw(doc, g.name, cx + sx, cy + sy, gw, gh,
                             color=S.resolve_color(cols[i % len(cols)], st, g.role) if cols else col,
                             cls="sc-glyph", params=e.get("pose")) for i, (sx, sy) in enumerate(m["spots"]))
        ang = e.get("angle") or 0
        tf = (f"translate({f(2 * cx)} 0) scale(-1 1) " if e.get("flip") else "") + (
            f"rotate({f(ang)} {f(cx)} {f(cy)})" if ang else "")
        body += f'<g transform="{tf.strip()}">{art}</g>' if tf else art
        for (sx, sy), nm in zip(m["spots"], e.get("names") or []):      # each copy's own short name
            body += doc.text(cx + sx + gw / 2 + m["name_size"] * .12, cy + sy + gh * .26, nm, size=m["name_size"],
                             weight="bold", color=col, anchor="start")
        for mk in e.get("marks") or []:       # a filament's ends: "+" and "-"
            sg = -1 if mk["at"] == "start" else 1
            ux, uy = math.cos(math.radians(ang)) * sg, math.sin(math.radians(ang)) * sg
            ms = K.lab * (mk.get("size") or 1)
            body += doc.text(cx + ux * (gw / 2 + K.sub * .2 + ms * .5), cy + uy * (gw / 2 + K.sub * .2 + ms * .5),
                             mk["text"], size=ms, color=st.ink)
            if mk.get("size") and not any(c_.isalnum() for c_ in mk["text"]):
                doc.texts.pop()           # (a sign set at its own size is a mark, not type to be checked)
        if e.get("step"):
            sr = K.head * .62
            body += A._step(cx - bw_ / 2 - sr * .2, cy - bh_ / 2 + sr * .4, e["step"], sr)
        if m["lines"] and e.get("label_side") != "none":
            others = [r_ for k_, r_ in rects.items() if k_ != eid] + labels + [r_ for _i, r_ in lab_rects]
            lx, ly = _free_label_spot(A, e, m, cx, cy, bw_, bh_, (x, y, w, h), others,
                                      [c_ for c_ in chords if centre[eid] in c_])
            lx = max(x + m["tw"] / 2, min(x + w - m["tw"] / 2, lx)) if m["tw"] < w and not e.get("outside") else lx
            body += doc.text(lx, ly, "\n".join(m["lines"]), size=m["size"], color=tcol, eid=f"lbl-{eid}",
                             weight=wt, italic=bool(e.get("italic")), lh=1.2)
            lab_rects.append((eid, (lx - m["tw"] / 2, ly - m["th"] / 2, lx + m["tw"] / 2, ly + m["th"] / 2)))
            if not isinstance(e.get("label_side"), list):
                own[eid] = lab_rects[-1][1]
        extra = f' data-count="{e["count"]}"' if e.get("count") else ""
        out.append(f'<g id="{esc(eid)}" class="sc-el sc-item{" sc-cluster" if e.get("cluster") else ""}" '
                   f'data-kind="item" data-glyph="{g.name}"{extra} data-label="{esc(e["label"])}">{body}</g>')
        doc.box(eid, cx - bw_ / 2, cy - bh_ / 2, bw_, bh_, kind="item", label=e["label"], glyph=g.name)
        pad_ = 1.1 * K.k if e.get("highlight") else 0
        boxes[eid] = {"x": cx, "y": cy, "w": bw_ + 2 * pad_, "h": bh_ + 2 * pad_}
        if ang and not e.get("count") and max(gw, gh) > 2.2 * min(gw, gh):
            boxes[eid]["turn"] = (gw, gh, ang)       # a long drawing turned: lines end on it, not on its box
    net = dg.get("inset")
    if net and not ctx.hidden(f"{pid}-inset"):
        corner_boxes.append(A._mini_net(net, x, y, w, h, f"{pid}-inset", out))
    avoid = corner_boxes + [r_ for k_, r_ in rects.items() if M[k_]["kind"] != "text"] + [r_ for _i, r_ in lab_rects]
    A._free_avoid.extend(avoid)
    for eid, b in boxes.items():
        A._free[eid] = dict(b, panel=pid, box=(x, y, w, h), own=own.get(eid))
        A.items.setdefault(eid, {"cx": b["x"], "cy": b["y"], "w": b["w"], "h": b["h"], "panel": pid})
    if (getattr(doc, "scale", 1) or 1) > 1.001:       # enlarged words that run into each other: say so
        for i, (ia, ra) in enumerate(lab_rects):
            for ib, rb_ in lab_rects[i + 1:]:
                if min(ra[2], rb_[2]) - max(ra[0], rb_[0]) > 2 and min(ra[3], rb_[3]) - max(ra[1], rb_[1]) > 2:
                    doc.tight = f'the diagram of panel "{p.get("title") or pid}"'
    mids = {}
    labs = list(avoid)
    boxes.update(A._free_regions)
    px, py, pw, ph = A.rects.get(pid, (x, y, w, h))
    for r in dg["relations"]:
        if ctx.hidden(r["id"]):
            continue
        ends = []
        for key in ("from", "to"):
            v = r[key]
            if isinstance(v, list):
                ends.append({"x": x + v[0] * w, "y": y + v[1] * h, "w": 0, "h": 0})
            elif v in boxes:
                ends.append(boxes[v])
            elif v in mids:                 # onto another arrow: it ends on that arrow's middle
                ends.append({"x": mids[v][0], "y": mids[v][1], "w": 2 * K.k, "h": 2 * K.k})
            else:
                ends.append(v if isinstance(v, str) and v.startswith("@") else None)
        if None in ends or all(isinstance(q, str) for q in ends):
            continue
        for i_ in (0, 1):                   # an end on the panel's edge, level with the other end
            if isinstance(ends[i_], str):
                o = ends[1 - i_]
                ends[i_] = {"@left": {"x": px, "y": o["y"]}, "@right": {"x": px + pw, "y": o["y"]},
                            "@top": {"x": o["x"], "y": py}, "@bottom": {"x": o["x"], "y": py + ph}}[ends[i_]]
                ends[i_].update(w=0, h=0)
        for i_, key in enumerate(("from", "to")):       # a line that would cross its end's own words: it starts
            lr = own.get(r[key]) if isinstance(r[key], str) and not r.get("route") else None   # (or stops) there
            o = ends[1 - i_]
            if lr and seg_rect((ends[i_]["x"], ends[i_]["y"]), (o["x"], o["y"]), lr):
                b_ = ends[i_]
                u0, v0 = min(b_["x"] - b_["w"] / 2, lr[0]), min(b_["y"] - b_["h"] / 2, lr[1])
                u1, v1 = max(b_["x"] + b_["w"] / 2, lr[2]), max(b_["y"] + b_["h"] / 2, lr[3])
                ends[i_] = {"x": (u0 + u1) / 2, "y": (v0 + v1) / 2, "w": u1 - u0, "h": v1 - v0}
        geom = {}
        onto = [centre[q["from"]] for q in dg["relations"]
                if q["to"] == r["id"] and isinstance(q["from"], str) and q["from"] in centre]
        out.append(_free_rel(A, r, ends[0], ends[1], labs, geom, w, onto))
        mids[r["id"]] = geom.get("mid") or (ends[1]["x"], ends[1]["y"])
    doc.add("items", f'<g id="{esc(pid)}-diagram" class="sc-el sc-diagram" data-kind="diagram">'
                     f'{"".join(out + late)}</g>')


def _free_route(rt, a, b, pad):
    """The corners of a path that turns: "hv" leaves a across and arrives at b from above or below, "vh" leaves
    down or up and arrives from the side, "hvh" and "vhv" turn twice, half way."""
    sx = 1 if b["x"] >= a["x"] else -1
    sy = 1 if b["y"] >= a["y"] else -1
    if rt == "hv":
        return [(a["x"] + sx * (a["w"] / 2 + pad * .6), a["y"]), (b["x"], a["y"]),
                (b["x"], b["y"] - sy * (b["h"] / 2 + pad))]
    if rt == "vh":
        return [(a["x"], a["y"] + sy * (a["h"] / 2 + pad * .6)), (a["x"], b["y"]),
                (b["x"] - sx * (b["w"] / 2 + pad), b["y"])]
    if rt == "hvh":
        p0, p1 = (a["x"] + sx * (a["w"] / 2 + pad * .6), a["y"]), (b["x"] - sx * (b["w"] / 2 + pad), b["y"])
        return elbow(p0, p1, "h")
    p0, p1 = (a["x"], a["y"] + sy * (a["h"] / 2 + pad * .6)), (b["x"], b["y"] - sy * (b["h"] / 2 + pad))
    return elbow(p0, p1, "v")


def _free_rel(A, r, a, b, labs, geom, room, onto=None):
    """One drawn line of a diagram, from box a to box b ({x, y, w, h} centred): thin or heavy, bowed or with
    corners, a block arrow; on it a number in the style's circle, a red cross or a no-entry sign; its words at the
    label size beside it, clear of what is in labs (rects, to which the words' own box is added)."""
    import dataclasses
    K, st, doc = A.K, A.st, A.doc
    wt = r.get("weight") or 1
    lab = A.ctx.label(r["id"], r.get("label") or "")
    path = None
    a, b = _f8_onto(a, b), _f8_onto(b, a)
    doc.style = dataclasses.replace(st, line=K.line * wt, small_size=K.sub, font_size=K.lab,
                                    arrow_size=st.arrow_size * max(1.0, min(K.k, 1.3)) * (1 + .3 * (wt - 1)))
    try:
        if r.get("wedge"):                # a pale wedge that opens from a onto the whole of b (b is a's detail)
            down = abs(b["y"] - a["y"]) >= abs(b["x"] - a["x"])
            sg = (1 if b["y"] >= a["y"] else -1) if down else (1 if b["x"] >= a["x"] else -1)
            n_ = 1.6 * K.k
            if down:
                ya, yb = a["y"] + sg * a["h"] * .32, b["y"] - sg * (b["h"] / 2 + 1 * K.k)
                pts = [(a["x"] - n_, ya), (a["x"] + n_, ya), (b["x"] + b["w"] / 2, yb), (b["x"] - b["w"] / 2, yb)]
            else:
                xa, xb = a["x"] + sg * a["w"] * .32, b["x"] - sg * (b["w"] / 2 + 1 * K.k)
                pts = [(xa, a["y"] - n_), (xa, a["y"] + n_), (xb, b["y"] + b["h"] / 2), (xb, b["y"] - b["h"] / 2)]
            # (a short neck at a, then the sides sweep out to b's full width)
            c1 = (pts[1][0], pts[1][1] + (pts[2][1] - pts[1][1]) * .6) if down else (
                pts[1][0] + (pts[2][0] - pts[1][0]) * .6, pts[1][1])
            c2 = (pts[0][0], pts[0][1] + (pts[3][1] - pts[0][1]) * .6) if down else (
                pts[0][0] + (pts[3][0] - pts[0][0]) * .6, pts[0][1])
            d_ = (f"M{f(pts[0][0])},{f(pts[0][1])} L{f(pts[1][0])},{f(pts[1][1])} Q{f(c1[0])},{f(c1[1])} "
                  f"{f(pts[2][0])},{f(pts[2][1])} L{f(pts[3][0])},{f(pts[3][1])} Q{f(c2[0])},{f(c2[1])} "
                  f"{f(pts[0][0])},{f(pts[0][1])} Z")
            col = S.resolve_color(r["color"], st, "neutral") if r.get("color") else S.mix(st.muted, st.bg, .45)
            gid = f"wedge-{zlib.crc32((r['id'] + col).encode()) & 0xffffff:x}"
            x1, y1, x2, y2 = (0, 0, 0, 1) if (down and sg > 0) else (0, 1, 0, 0) if down else (0, 0, 1, 0) \
                if sg > 0 else (1, 0, 0, 0)
            doc.defs[gid] = (f'<linearGradient id="{gid}" x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}">'
                             f'<stop offset="0" stop-color="{col}"/><stop offset="1" stop-color="{col}" '
                             f'stop-opacity=".25"/></linearGradient>')
            fill = f"url(#{gid})" if st.fill != "none" else "none"
            svg = (f'<g id="{esc(r["id"])}" class="sc-el sc-relation sc-wedge" data-kind="relation" '
                   f'data-type="wedge" data-from="{esc(str(r["from"]))}" data-to="{esc(str(r["to"]))}">'
                   f'<path d="{d_}" fill="{fill}" '
                   f'stroke="{st.ink if st.fill == "none" else "none"}" stroke-width="{f(K.line * .6)}"/></g>')
            path = [((pts[0][0] + pts[1][0]) / 2 + ((pts[2][0] + pts[3][0]) / 2 - (pts[0][0] + pts[1][0]) / 2)
                     * i / 12, (pts[0][1] + pts[1][1]) / 2 + ((pts[2][1] + pts[3][1]) / 2
                                                              - (pts[0][1] + pts[1][1]) / 2) * i / 12)
                    for i in range(13)]
        elif r.get("block"):              # a heavy block arrow, straight
            p0 = clip_to_box(a["x"], a["y"], a["w"], a["h"], b["x"], b["y"], pad=2 * K.k)
            p1 = clip_to_box(b["x"], b["y"], b["w"], b["h"], a["x"], a["y"], pad=2 * K.k)
            col = S.resolve_color(r["color"], st, "neutral") if r.get("color") else (
                "#9B9B9B" if st.fill != "none" and not st.dark else st.muted if st.dark else st.ink)
            d_ = _chevron(p0[0], p0[1], p1[0], p1[1], 4.2 * K.k * wt)
            path = [(p0[0] + (p1[0] - p0[0]) * i / 12, p0[1] + (p1[1] - p0[1]) * i / 12) for i in range(13)]
            if r.get("bend"):             # bowed: a sweeping block arrow
                d_, path = _f7_block(p0, p1, r["bend"], 4.2 * K.k * wt, 40 * K.k)
            svg = (f'<g id="{esc(r["id"])}" class="sc-el sc-relation sc-block" data-kind="relation" '
                   f'data-type="block" data-from="{esc(str(r["from"]))}" data-to="{esc(str(r["to"]))}">'
                   f'<path d="{d_}" fill="{_f7_fade(doc, r, col, p0, p1)}"/></g>')
        else:
            pts = _free_route(r["route"], a, b, 2.5 * K.k) if r.get("route") else None
            rr = dict(r, **{"from": str(r["from"]), "to": str(r["to"])})
            if pts and sum(math.dist(p_, q_) for p_, q_ in zip(pts, pts[1:])) > 6 * K.k:
                # a path with corners: small rounded ones, or ("corner": "round") one sweeping quarter turn
                head = RELATIONS.get(r["type"], ("solid", "arrow", ""))[1]
                col = S.resolve_color(r["color"], st, "activate") if r.get("color") else (
                    st.color("inhibit") if head == "tbar" and st.key != "line" else st.color("activate"))
                mk = "" if head in ("none", "equil") else f' marker-end="{doc.marker(head, col)}"'
                d_ = poly_path(pts, 1e4 if r.get("corner") == "round" else 3 * K.k)
                svg = (f'<g id="{esc(r["id"])}" class="sc-el sc-relation sc-routed" data-kind="relation" '
                       f'data-type="{r["type"]}" data-from="{esc(rr["from"])}" data-to="{esc(rr["to"])}">'
                       f'<path d="{d_}" {doc.line_paint(col, K.line * wt, st.dash if r.get("dashed") else None)}'
                       f'{mk}/></g>')
                path = [poly_at(pts, i / 24)[0] for i in range(25)]
            else:
                svg = relation(doc, rr, a, b, RELATIONS, bend=r.get("bend"), eid=r["id"], label="", geom=geom)
                path = geom.get("path")
    finally:
        doc.style = st
    svg = _f8_head(doc, svg, r.get("head"))
    if not path or len(path) < 2:
        return svg

    def at(t):
        t = max(0.0, min(1.0, t)) * (len(path) - 1)
        i = min(int(t), len(path) - 2)
        u = t - i
        return (path[i][0] + (path[i + 1][0] - path[i][0]) * u, path[i][1] + (path[i + 1][1] - path[i][1]) * u)
    geom.setdefault("mid", at(.5))
    extra = ""
    t0 = r.get("at") or .5
    step, mark = r.get("step"), r.get("mark")
    tm, ts = (min(t0, .34), max(t0, .62)) if (step and mark) else (t0, t0)
    if mark:
        mx, my = at(tm)
        red = st.color("inhibit") if st.key != "line" else st.ink
        if mark == "cross":               # a red X on the line: this step does not happen
            s = 4.4 * K.k
            extra += (f'<path class="sc-mark sc-cross" d="M{f(mx - s)},{f(my - s)} L{f(mx + s)},{f(my + s)} '
                      f'M{f(mx + s)},{f(my - s)} L{f(mx - s)},{f(my + s)}" fill="none" stroke="{red}" '
                      f'stroke-width="{f(K.line * 2.4)}" stroke-linecap="round"/>')
        else:
            s = 11 * K.k if mark == "blocked" else 9 * K.k
            extra += G.draw(doc, mark, mx, my, s, s, color=red if mark == "blocked" else st.color("accent"),
                            cls="sc-mark")
        labs.append((mx - 5 * K.k, my - 5 * K.k, mx + 5 * K.k, my + 5 * K.k))
    rx, ry = at(ts)
    off = 2.5 * K.k + K.line * wt
    if step:
        sr = K.head * .6
        extra += A._step(rx, ry, step, sr)
        labs.append((rx - sr, ry - sr, rx + sr, ry + sr))
        off = sr + 2 * K.k
    if lab:
        size = _free_type_size(K, r.get("label_size"), K.lab)
        lines = wrap(lab, max(room * .34, size * 6), size)
        tw, th = max(measure(ln, size) for ln in lines), len(lines) * size * 1.2
        q0, q1 = at(ts - .04), at(ts + .04)
        L = math.dist(q0, q1) or 1
        nx, ny = -(q1[1] - q0[1]) / L, (q1[0] - q0[0]) / L
        px, py, pw, ph = (A._free.get(str(r["from"])) or {}).get("box") or (rx - 1e4, ry - 1e4, 2e4, 2e4)
        cands = []
        for t in ((ts,) if step else (ts, ts - .12, ts + .12)):
            cx_, cy_ = at(t)
            for sg in ((-1, 1) if (ny > .3 or (abs(ny) <= .3 and nx < 0)) else (1, -1)):    # above, or right, first
                d_ = off + abs(nx) * tw / 2 + abs(ny) * th / 2
                cands.append((cx_ + sg * nx * d_, cy_ + sg * ny * d_))
            if step:                      # beside the number, or under it
                cands += [(cx_ + off + tw / 2, cy_), (cx_ - off - tw / 2, cy_), (cx_, cy_ + off + th / 2),
                          (cx_, cy_ - off - th / 2)]
        want = {"above": (rx, ry - off - th / 2), "below": (rx, ry + off + th / 2),
                "left": (rx - off - tw / 2, ry), "right": (rx + off + tw / 2, ry)}.get(r.get("label_side"))

        def cost(c):
            q = (c[0] - tw / 2, c[1] - th / 2, c[0] + tw / 2, c[1] + th / 2)
            v = sum(_overlap(q, o) for o in labs)
            v += sum(tw * th / 6 for pt in path if q[0] - 1 <= pt[0] <= q[2] + 1 and q[1] - 1 <= pt[1] <= q[3] + 1)
            v += 4 * th * (max(0, px - q[0]) + max(0, q[2] - px - pw)) if not r.get("free") else 0
            v += sum(tw * th for c_ in onto or () if seg_rect(c_, geom["mid"], q))     # (a line that ends on this one)
            return v
        lx, ly = want or min(cands, key=cost)
        if not r.get("free") and tw < pw:
            lx = max(px + tw / 2, min(px + pw - tw / 2, lx))
        colr = S.resolve_color(r["color"], st, "activate") if r.get("color") and not r.get("block") else st.ink
        # (words beside the line are set from it: ranged left on its right, ranged right on its left)
        tx, anc = (lx - tw / 2, "start") if lx - tw / 2 >= rx else (lx + tw / 2, "end") if lx + tw / 2 <= rx \
            else (lx, "middle")
        extra += doc.text(tx, ly, "\n".join(lines), size=size, color=colr, eid=f"lbl-{r['id']}",
                          cls="sc-rel-label", lh=1.2, anchor=anc)
        labs.append((lx - tw / 2, ly - th / 2, lx + tw / 2, ly + th / 2))
    return svg[:-4] + extra + "</g>" if extra else svg


def _free_link(A, l_):
    """A drawn line from an entity of one panel's diagram to an entity (or an item) of another panel: the curved
    arrow from one subject to the next, with its number and its words."""
    def box(i_):
        if i_ in A._free:
            return A._free[i_]
        it = A.items.get(i_)
        return {"x": it["cx"], "y": it["cy"], "w": it["w"], "h": it["h"]} if it else _f7_head_box(A, i_)
    if not hasattr(A, "_free"):
        return False
    a, b = box(l_["from"]), box(l_["to"])
    if not a or not b:
        return False
    a, b = _f7_past_label(a, b), _f7_past_label(b, a)
    r = dict(l_, type=l_.get("type") or "activates", free=True)
    if l_.get("blocked") and not r.get("mark"):
        r["mark"] = "blocked"
    svg = _free_rel(A, r, a, b, A._free_avoid, {}, A.W * .8)
    A.doc.add("marks", svg.replace('class="sc-el sc-relation', 'class="sc-el sc-relation sc-free-link', 1))
    return True


# ---------------------------------------------------------------------- the free panel: round 7
def _f7_pt(A, mm):
    """Millimetres at print size as points on the drawn page (which size.scale draws smaller and enlarges)."""
    return mm * 72 / 25.4 / (getattr(A.doc, "scale", 1) or 1)


def _f7_row(A, p, w):
    """The row of a panel that holds only a diagram with a height of its own ("h_mm"): the diagram's box is
    that tall, the row adds the panel's pads (and its title)."""
    K = A.K
    th = len(wrap(p["title"], w - 2 * K.pad, K.head, True)) * K.head * 1.2 + K.pad * .6 if p["title"] else 0
    return th + _f7_pt(A, p["diagram"]["h_mm"]) + 2 * K.pad + (K.sub * 2.4 if p.get("note") else 0)


def _f7_centres(A, ents, M, pos, x, y, w, h):
    """Where every entity's drawing stands on the page: (centres, rects). An entity is kept inside the panel's
    width unless it says "outside"."""
    centre, rects = {}, {}
    for e in ents:                         # every drawing's place first: words are then set clear of all of them
        m = M[e["id"]]
        cx, cy = x + pos[e["id"]][0], y + pos[e["id"]][1]
        if e.get("align") and e.get("at") and m["kind"] == "text":    # ranged left: "at" is where the words begin
            cx += m["gw"] / 2 * (1 if e["align"] == "left" else -1)
        if m["gw"] < w and not e.get("outside") and not m.get("set"):
            cx = max(x + m["gw"] / 2, min(x + w - m["gw"] / 2, cx))
        if not e.get("at") and m["gh"] < h and not m.get("set"):
            cy = max(y + m["gh"] / 2, min(y + h - m["gh"] / 2, cy))
        cx, cy = A.ctx.at(e["id"], cx, cy)
        centre[e["id"]] = (cx, cy)
        rects[e["id"]] = (cx - m["gw"] / 2, cy - m["gh"] / 2, cx + m["gw"] / 2, cy + m["gh"] / 2)
    return centre, rects


def _f7_fit_regions(dg, rects, x, y, w, h):
    """The diagram with every region that names entities ("around") given the place and size that hold them:
    a box a pad larger than they are, an ellipse or a disc that passes outside their corners."""
    regs = dg.get("regions") or []
    if not any(r.get("around") for r in regs):
        return dg
    out = []
    for reg in regs:
        got = [rects[i] for i in reg.get("around") or [] if i in rects]
        if got and reg["shape"] in ("box", "ellipse", "disc"):
            pad = reg.get("pad") or 0
            px_, py_ = (pad[0] * w, pad[1] * h) if isinstance(pad, list) else (pad * min(w, h), pad * min(w, h))
            u0, v0 = min(r[0] for r in got) - px_, min(r[1] for r in got) - py_
            u1, v1 = max(r[2] for r in got) + px_, max(r[3] for r in got) + py_
            k = 1.2 if reg["shape"] == "ellipse" else 1.0
            reg = dict(reg, at=[((u0 + u1) / 2 - x) / w, ((v0 + v1) / 2 - y) / h],
                       size=[(u1 - u0) * k / w, (v1 - v0) * k / h], r=math.hypot(u1 - u0, v1 - v0) / 2 / h)
        out.append(reg)
    return dict(dg, regions=out)


def _f7_block(p0, p1, bend, t, cap):
    """A block arrow whose middle line is bowed (as a thin relation bows with "bend"): a shaft 2 x .62t thick
    that follows the curve and a head 2.5t wide. Returns (path, points along the middle line)."""
    (x0, y0), (x3, y3) = p0, p1
    dx, dy = x3 - x0, y3 - y0
    L = math.hypot(dx, dy) or 1
    off = bend * min(L * .32, cap)
    mx, my = (x0 + x3) / 2 - dy / L * off, (y0 + y3) / 2 + dx / L * off

    def pt(u):
        return ((1 - u) ** 2 * x0 + 2 * (1 - u) * u * mx + u * u * x3,
                (1 - u) ** 2 * y0 + 2 * (1 - u) * u * my + u * u * y3)

    def nrm(u):
        tx, ty = 2 * (1 - u) * (mx - x0) + 2 * u * (x3 - mx), 2 * (1 - u) * (my - y0) + 2 * u * (y3 - my)
        q = math.hypot(tx, ty) or 1
        return -ty / q, tx / q
    n = 24
    mid = [pt(i / n) for i in range(n + 1)]
    run = [0.0]
    for a, b in zip(mid, mid[1:]):
        run.append(run[-1] + math.dist(a, b))
    hl = min(run[-1] * .5, t * 1.6)
    uh = next((i / n for i in range(n, -1, -1) if run[-1] - run[i] >= hl), 0.0)      # where the head begins
    left, right = [], []
    m_ = max(2, round(n * uh))
    for i in range(m_ + 1):
        u = uh * i / m_
        (px, py), (nx, ny) = pt(u), nrm(u)
        left.append((px + nx * t * .62, py + ny * t * .62))
        right.append((px - nx * t * .62, py - ny * t * .62))
    (bx, by), (nx, ny) = pt(uh), nrm(uh)
    pts = left + [(bx + nx * t * 1.25, by + ny * t * 1.25), (x3, y3), (bx - nx * t * 1.25, by - ny * t * 1.25)] \
        + right[::-1]
    return "M" + " L".join(f"{f(px)},{f(py)}" for px, py in pts) + " Z", mid


def _f7_fade(doc, r, col, p0, p1):
    """The paint of a block arrow: its colour, or ("fade") a run from almost nothing at its tail to the colour."""
    if doc.style.fill == "none" or not r.get("fade"):
        return col
    gid = f"fade-{zlib.crc32((r['id'] + col).encode()) & 0xffffff:x}"
    doc.defs[gid] = (f'<linearGradient id="{gid}" gradientUnits="userSpaceOnUse" x1="{f(p0[0])}" y1="{f(p0[1])}" '
                     f'x2="{f(p1[0])}" y2="{f(p1[1])}"><stop offset="0" stop-color="{col}" stop-opacity=".08"/>'
                     f'<stop offset=".7" stop-color="{col}"/></linearGradient>')
    return f"url(#{gid})"


def _f7_head_box(A, pid):
    """The end of a link on a panel: its heading's words (a grid's column head), else the middle of its top."""
    if pid not in A.rects:
        return None
    x, y, w, h = A.rects[pid]
    t = next((t for t in reversed(A.doc.texts) if t[0] == f"lbl-{pid}"), None)
    if t:                                  # (the middle of the words' top: every arrow of a fan lands there)
        return {"x": t[1] + t[3] / 2, "y": t[2] - A.K.k, "w": 0, "h": 0}
    return {"x": x + w / 2, "y": y, "w": 0, "h": 0}


def _f7_past_label(a, b):
    """The box a link leaves from: the drawing, or the drawing with its own words when the line to b would run
    through them (the line then starts beyond the words)."""
    lr = a.get("own")
    if not lr or not seg_rect((a["x"], a["y"]), (b["x"], b["y"]), lr):
        return a
    u0, v0 = min(a["x"] - a["w"] / 2, lr[0]), min(a["y"] - a["h"] / 2, lr[1])
    u1, v1 = max(a["x"] + a["w"] / 2, lr[2]), max(a["y"] + a["h"] / 2, lr[3])
    return dict(a, x=(u0 + u1) / 2, y=(v0 + v1) / 2, w=u1 - u0, h=v1 - v0)


def _f7_is_rod(g, pose):
    """Whether a key entry is a long thin element posed as a solid rod (a filament)."""
    return g.w >= 3 * g.h and str((pose or {}).get("style") or "").lower().strip() in (
        "rod", "solid", "bar", "line", "stick")


def _f7_rod(st, cx, cy, w, h, col, lw):
    """A key's swatch for a rod: a short round-ended bar, thick enough to read as the rod in the panel."""
    paint = (f'fill="{st.bg}" stroke="{st.ink}" stroke-width="{f(lw * .7)}"' if st.fill == "none"
             else f'fill="{col}"')
    return (f'<rect class="sc-glyph sc-key-rod" x="{f(cx - w / 2)}" y="{f(cy - h / 2)}" width="{f(w)}" '
            f'height="{f(h)}" rx="{f(h / 2)}" {paint}/>')


def _f7_net_type(net):
    """The family and weight of the names of a summary network: ("font": "serif", "weight": "regular")."""
    fam = "Georgia, 'Times New Roman', Times, serif" if net.get("font") == "serif" else None
    return fam, None if net.get("weight") == "regular" else "bold"


class _f7_spots:
    """While the context of a zoom is drawn, notes where every member of its scenes is set (member id -> x, y),
    so that the zoom frame can be put on one of them."""

    def __init__(self, A, z):
        self.A, self.on, self.got = A, bool(z.get("on")), {}

    def __enter__(self):
        if self.on:
            at0, got = self.A.ctx.at, self.got

            def at(eid, x, y):
                got[eid] = at0(eid, x, y)
                return got[eid]
            self.A.ctx.at = at
        return self.got

    def __exit__(self, *exc):
        if self.on:
            del self.A.ctx.at
        return False


def _f7_context(A, ctxp, z, x, y, w, h):
    """The context row of a zoom. With "names": "above" each drawing's name stands over it, not under."""
    K = A.K
    if z.get("names") != "above" or not any(it["label"] for it in ctxp["items"]):
        A._panel(ctxp, x, y, w, h, orient="row", header="inline", plain=True)
        return
    slot = (w - 2 * K.pad) / max(1, len(ctxp["items"]))
    rows = {it["id"]: wrap(A.ctx.label(it["id"], it["label"]), slot - 4, K.lab) for it in ctxp["items"]}
    nh = max(len(r) for r in rows.values()) * K.lab * 1.2 + 2 * K.k
    bare = dict(ctxp, items=[dict(it, label="") for it in ctxp["items"]])
    A._panel(bare, x, y + nh, w, h - nh, orient="row", header="inline", plain=True)
    for it in ctxp["items"]:
        b = A.items.get(it["id"])
        if b and it["label"]:
            A.doc.add("items", A.doc.text(b["cx"], b["cy"] - b["h"] / 2 - 2.5 * K.k - len(rows[it["id"]]) * K.lab * .6,
                                          "\n".join(rows[it["id"]]), size=K.lab, eid=f"lbl-{it['id']}",
                                          weight="bold" if it.get("bold") else None, lh=1.2))


def _f7_frame_on(A, ctxp, src, z, spots):
    """What the zoom's frame is set on: the whole item, or ("on") one member of its scene: a small square of
    "size" (a share of the scene's smaller side) centred on that member."""
    box = A.items[src]
    it = next((q for q in ctxp["items"] if q["id"] == src), None)
    on = str(z.get("on") or "").strip().lower()
    if not on or not it or not it.get("scene"):
        return box
    name, _, k = on.partition(":")
    cs = it["scene"]["contents"]
    ci = next((i for i, c in enumerate(cs) if str(c.get("label") or "").lower() == name), None)
    if ci is None:
        ci = next((i for i, c in enumerate(cs) if c["glyph"] == name or (G.find(name) or 0) is G.find(c["glyph"])),
                  None)
    mine = {e: p for e, p in spots.items() if ci is not None and e.startswith(f"{src}-{ci + 1}-")}
    if not mine:
        return box
    eid = f"{src}-{ci + 1}-{k.strip()}"
    if eid not in mine:                    # no number: the one nearest the middle of the scene
        eid = min(mine, key=lambda e: math.dist(mine[e], (box["cx"], box["cy"])))
    side = min(box["w"], box["h"]) * (z.get("size") or .16)
    k_ = .3 if A.st.card != "tint" else .84
    return {"cx": mine[eid][0], "cy": mine[eid][1], "w": side / k_, "h": side / k_, "over": True}


# ---------------------------------------------------------------------- the free panel: round 8
_F8_UNIT = re.compile(r"^(.*\d)\s?(%|\u2030|\u00d7|\u00b0[CF]?)$")


def _f8_unit(label, e):
    """A statistic as (number, unit): "94.4%" -> ("94.4", "%"). The unit sign of a statistic is set at half the
    number's size on its baseline unless the entity says "unit": false."""
    m_ = _F8_UNIT.match(label) if e.get("stat") and e.get("unit") is not False and "\n" not in label else None
    return (m_.group(1), m_.group(2)) if m_ else (label, "")


def _f8_unit_w(num, unit, size, bold=False):
    return measure(num, size, bold) + (size * .05 + measure(unit, size * .5, True) if unit else 0)


def _f8_unit_measure(e, m):
    """A statistic that ends in a unit sign: the words' width with the sign at half size."""
    num, unit = _f8_unit(e["label"], e) if len(m["lines"]) == 1 else ("", "")
    if unit:
        m["unit"] = (num, unit)
        m["tw"] = _f8_unit_w(num, unit, m["size"], m["bold"])


def _f8_stat_text(doc, x, y, parts, size, col, eid, wt=None):
    """A number with its unit sign small beside it on the same baseline, from x (its left), y its middle."""
    num, unit = parts
    out = doc.text(x, y, num, size=size, color=col, anchor="start", eid=eid, weight=wt, lh=.86)
    if unit:                              # (in the same line of type, so that it follows the number whatever the font)
        out = out[:-len("</text>")] + (f'<tspan class="sc-stat-unit" dx="{f(size * .04)}" font-size="{f(size * .5)}" '
                                       f'font-weight="bold">{esc(unit)}</tspan></text>')
    return out


def _f8_block_measure(A, e, w):
    """A statistic block: a bold heading, a note, a long thin arrow with a broad head, then the number (or two
    or three side by side, parted by thin rules) with its range and caption under it."""
    K, b = A.K, e["block"]
    hs = K.sub
    vs = _free_type_size(K, e.get("label_size"), K.sub * 3.0)
    head = wrap(b["heading"], max(hs * 20, w * .3), hs, True) if b["heading"] else []
    note = [ln for part in b["note"].split("\n") for ln in wrap(part, max(hs * 22, w * .3), hs)] if b["note"] else []
    cols = []
    for s in b["stats"]:
        num, unit = _f8_unit(s["value"], dict(e, stat=True))
        vw = _f8_unit_w(num, unit, vs)
        cap = s["caption"].split("\n") if s["caption"] else []
        cols.append({"parts": (num, unit), "range": s["range"], "cap": cap,
                     "w": max([vw, measure(s["range"], hs)] + [measure(c, hs) for c in cap])})
    gap = hs * 3.2
    tw = max([measure(ln, hs, True) for ln in head] + [measure(ln, hs) for ln in note]
             + [sum(c["w"] for c in cols) + gap * (len(cols) - 1)])
    lh = hs * 1.28
    ah = hs * 2.3 if b["arrow"] else hs * .5
    rows = (len(head) + len(note)) * lh
    th = rows + ah + vs * 1.02 + (lh if any(c["range"] for c in cols) else 0) + max(len(c["cap"]) for c in cols) * lh
    return {"kind": "statblock", "size": vs, "bold": False, "lines": [], "tw": tw, "th": th, "gw": tw, "gh": th,
            "hs": hs, "lh": lh, "ah": ah, "head": head, "note": note, "cols": cols, "gap": gap, "arrow_len": tw,
            "arrow_y": rows + ah * .5,
            "words_w": max([measure(ln, hs, True) for ln in head] + [measure(ln, hs) for ln in note] + [0])}


def _f8_arrow(x0, y, x1, lw, hl, hw, col):
    """A long thin arrow to the right with a broad barbed head."""
    return (f'<g class="sc-stat-arrow"><path d="M{f(x0)},{f(y)} L{f(x1 - hl * .7)},{f(y)}" fill="none" '
            f'stroke="{col}" stroke-width="{f(lw)}"/><path d="M{f(x1)},{f(y)} L{f(x1 - hl)},{f(y - hw / 2)} '
            f'L{f(x1 - hl * .78)},{f(y)} L{f(x1 - hl)},{f(y + hw / 2)} Z" fill="{col}"/></g>')


def _f8_block_draw(A, e, m, cx, cy):
    K, st, doc = A.K, A.st, A.doc
    b, eid = e["block"], e["id"]
    x0, yy = cx - m["gw"] / 2, cy - m["gh"] / 2
    hs, lh, vs = m["hs"], m["lh"], m["size"]
    col = S.resolve_color(e.get("label_color") or e.get("color"), st, "accent") \
        if (e.get("label_color") or e.get("color")) else st.ink
    body = ""
    for key, lines, wt in (("heading", m["head"], "bold"), ("note", m["note"], None)):
        if lines:
            body += doc.text(x0, yy + len(lines) * lh / 2, "\n".join(lines), size=hs, weight=wt, anchor="start",
                             color=st.ink, eid=f"{eid}-{key}", lh=1.28)
            yy += len(lines) * lh
    if b["arrow"]:
        ac = S.resolve_color(b["arrow_color"], st, "neutral") if b.get("arrow_color") else (
            S.mix(st.ink, st.bg, .45) if st.fill != "none" else st.ink)
        body += _f8_arrow(x0, yy + m["ah"] * .5, x0 + m["arrow_len"], max(K.line * 1.5, .9 * K.k), hs * 2.0,
                          hs * 1.7, ac)
    yy += m["ah"]
    xx = x0
    low = yy + vs * 1.02 + (lh if any(c["range"] for c in m["cols"]) else 0) + max(
        len(c["cap"]) for c in m["cols"]) * lh
    for i, c in enumerate(m["cols"]):
        if i:                             # a thin rule between two numbers
            body += (f'<path d="M{f(xx - m["gap"] / 2)},{f(yy + vs * .12)} L{f(xx - m["gap"] / 2)},{f(low)}" '
                     f'{doc.line_paint(S.mix(st.ink, st.bg, .35) if st.fill != "none" else st.ink, K.line * .8)}/>')
        tag = f"lbl-{eid}-stat" + (f"-{i + 1}" if i else "")
        body += _f8_stat_text(doc, xx, yy + vs * .5, c["parts"], vs, col, tag)
        ry = yy + vs * 1.02
        if c["range"]:
            body += doc.text(xx, ry + lh / 2, c["range"], size=hs, color=col, anchor="start",
                             eid=f"{eid}-range" + (f"-{i + 1}" if i else ""))
            ry += lh
        if c["cap"]:
            body += doc.text(xx, ry + len(c["cap"]) * lh / 2, "\n".join(c["cap"]), size=hs, color=st.ink,
                             anchor="start", eid=f"{eid}-caption" + (f"-{i + 1}" if i else ""), lh=1.28)
        xx += c["w"] + m["gap"]
    doc.box(eid, x0, cy - m["gh"] / 2, max(m["gw"], m["arrow_len"] if b["arrow"] else 0), m["gh"], kind="item",
            label=e["label"])
    return (f'<g id="{esc(eid)}" class="sc-el sc-item sc-stat-block" data-kind="item" '
            f'data-label="{esc(e["label"])}">{body}</g>')


def _f8_auto(ents):
    """Whether a diagram is scenes and statistic blocks with no place given: it is then set in the declared
    order (a scene, the statistic it leads to, the next scene ...), no coordinates needed."""
    return bool(ents) and any(e.get("block") for e in ents) and all(      # (an entity with "at" keeps its place)
        e.get("block") or e.get("at") or _f9_scene(e) for e in ents)


def _f8_grow(m, k):
    """A measured drawing made k times as large."""
    m.update(one=(m["one"][0] * k, m["one"][1] * k), gw=m["gw"] * k, gh=m["gh"] * k,
             spots=[(a * k, b * k) for a, b in m["spots"]])


def _f8_arrange(A, ents, M, x, w):
    """Scenes and statistic blocks in their declared order: one row, the scenes as large as the width allows
    (a first or last scene runs out to the page's edge when the panel reaches it, and a scene may pass a little
    behind its neighbours), each block at the top with its arrow running onto the next scene; a much smaller
    last scene stands at the lower right under the block before it; blocks with no scene after them make a
    second row whose arrow runs under the scenes, from the first block's left.
    Returns (places of the middles, from the panel's left and top; the height all of it takes)."""
    K = A.K
    edge, lap = 1.5 * K.k, .09            # (lap: the share of a scene's box that may pass behind a neighbour)
    ents = [e for e in ents if e.get("block") or _f9_scene(e)]     # (placed words and charts stand apart)
    clear = K.sub * 1.75                  # between a scene's foot and a long arrow that passes under it
    scenes = [e for e in ents if not e.get("block")]
    last_scene = max([i for i, e in enumerate(ents) if not e.get("block")] + [-1])
    row1 = [e for i, e in enumerate(ents) if e.get("block") and i < last_scene]
    if not row1:
        row1 = [e for e in ents if e.get("block")]
    row2 = [e for e in ents if e.get("block") and e not in row1]
    big = max([e["size"] for e in scenes] + [0])
    tuck = scenes[-1] if (len(scenes) > 1 and scenes[-1]["size"] < big * .6 and row1
                          and ents.index(scenes[-1]) > ents.index(row1[-1])) else None
    main = [e for e in scenes if e is not tuck]
    seq = [e for e in ents if e in main or e in row1]
    left = -x + edge if x < A.W * .08 and seq and not seq[0].get("block") else 0.0
    right = (A.W - x) - edge if x + w > A.W * .92 and seq and not seq[-1].get("block") else w
    g0 = K.sub * 1.2
    bh = max([M[e["id"]]["gh"] for e in row1] + [0])
    if main:                              # the scenes share what the blocks leave, no taller than 2.5 blocks
        ends_ = sum(1 for e in (seq[0], seq[-1]) if not e.get("block"))    # (no lap over the page's edge)
        sw = sum(M[e["id"]]["gw"] for e in main) * (1 - 2 * lap) + (
            M[main[0]["id"]]["gw"] * lap * min(ends_, len(main) * 2))
        room = (right - left) - sum(M[e["id"]]["gw"] for e in row1) - g0 * (len(seq) - 1)
        k = max(.3, room / max(sw, 1.0))
        tall = max(M[e["id"]]["gh"] for e in main)
        k = min(k, (bh * 2.5 if bh else w * .5) / max(tall, 1.0))
        for e in scenes:
            _f8_grow(M[e["id"]], k)

    def laps(e):                          # the lap of a scene at its left and at its right
        return (0 if e.get("block") or e is seq[0] else lap, 0 if e.get("block") or e is seq[-1] else lap)

    def adv(e):
        return M[e["id"]]["gw"] * (1 - sum(laps(e)))
    sh = max([M[e["id"]]["gh"] for e in main] + [0])
    used = sum(adv(e) for e in seq) + g0 * (len(seq) - 1)
    slack = max(0.0, (right - left) - used) / max(1, len(row1))      # (what is over lengthens the arrows)
    pos, cur, ends = {}, left, {}
    top = sh * .05 if main else 0.0
    for i, e in enumerate(seq):
        m = M[e["id"]]
        m["set"] = True
        if e.get("block"):
            pos[e["id"]] = [cur + m["gw"] / 2, top + m["gh"] / 2]
            nxt = seq[i + 1] if i + 1 < len(seq) else None
            if nxt is not None and not nxt.get("block"):      # onto the next scene
                m["arrow_len"] = m["gw"] + slack + g0 + M[nxt["id"]]["gw"] * .12
            else:
                m["arrow_len"] = max(m["gw"] * .6, m["gw"] * .78 + slack)
            ends[e["id"]] = cur + m["arrow_len"]
            cur += m["gw"] + g0 + slack
        else:
            pos[e["id"]] = [cur + m["gw"] * (.5 - laps(e)[0]), sh / 2]
            cur += adv(e) + g0
    if tuck:
        m = M[tuck["id"]]
        m["set"] = True
        if row2:                          # a long arrow will pass under it: it gives a little (to .85) so that
            run = max(top + bh + K.sub * 1.6 + M[row2[0]["id"]]["arrow_y"], sh + clear)   # the arrow need not drop
            _f8_grow(m, max(.85, min(1.0, (run - clear - top - bh) / max(m["gh"], 1.0))))
        pos[tuck["id"]] = [right - m["gw"] / 2, max(sh * .97, top + bh + m["gh"]) - m["gh"] / 2]
    low = max([sh] + ([pos[tuck["id"]][1] + M[tuck["id"]]["gh"] / 2] if tuck else []))
    y2 = 0.0
    x2 = pos[row1[0]["id"]][0] - M[row1[0]["id"]]["gw"] / 2 if row1 and row2 else left
    if row2:                              # the second row: its arrow just under the scenes where its words fit
        m2 = M[row2[0]["id"]]             # between them, else the whole row under them
        after = [pos[e["id"]][0] - M[e["id"]]["gw"] * (.5 - lap) for e in main if pos[e["id"]][0] > x2]
        fits = len(row2) == 1 and (not after or x2 + m2["words_w"] <= min(after))
        # (every scene's foot stands clear above the arrow's line: the row drops, the arrow is not cut short)
        y2 = max(top + bh + K.sub * 1.6, low + (clear if fits else K.sub * .8) - (m2["arrow_y"] if fits else 0))
    for e in row2:
        m = M[e["id"]]
        m["set"] = True
        pos[e["id"]] = [x2 + m["gw"] / 2, y2 + m["gh"] / 2]
        if e is row2[-1] and ends:        # (the last arrow of the second row runs as far as the first row's,
            far = max(list(ends.values()) + ([pos[tuck["id"]][0]] if tuck else []))    # and on beneath a small
            m["arrow_len"] = max(m["gw"] * .6, far - x2)                                # last scene)
        x2 += m["gw"] + K.sub * 4
    need = max([low, top + bh] + [y2 + M[e["id"]]["gh"] for e in row2])
    return pos, need


def _f8_auto_need(A, p, w):
    """The height a diagram of scenes and statistics takes at this width."""
    ents = [e for e in p["diagram"]["entities"] if not A.ctx.hidden(e["id"])]
    if not _f8_auto(ents):
        return w * p["diagram"]["aspect"]
    base = _free_unit(A, w, 1e9)
    M = {e["id"]: _free_measure(A, e, base, w) for e in ents}
    return _f8_arrange(A, ents, M, (A.W - w) / 2, w)[1]


def _f8_row(A, p, w):
    """The row of a panel that holds only such a diagram: what it takes and the panel's pads (and title)."""
    K = A.K
    th = len(wrap(p["title"], w - 2 * K.pad, K.head, True)) * K.head * 1.2 + K.pad * .6 if p["title"] else 0
    return th + _f8_auto_need(A, p, w - 2 * K.pad) + 2 * K.pad + (K.sub * 2.4 if p.get("note") else 0)


def _f8_onto(box, other):
    """The end of a line on a long drawing that was turned (a rod at an angle): the point of the drawn shape
    nearest the other end, not the upright box round it (which stops the line short of the rod)."""
    if not isinstance(box, dict) or not box.get("turn") or not isinstance(other, dict):
        return box
    gw, gh, ang = box["turn"]
    c, s_ = math.cos(math.radians(ang)), math.sin(math.radians(ang))
    dx, dy = other["x"] - box["x"], other["y"] - box["y"]
    lx, ly = dx * c + dy * s_, -dx * s_ + dy * c
    if abs(lx) <= gw / 2 and abs(ly) <= gh / 2:
        return box
    lx, ly = max(-gw * .42, min(gw * .42, lx)), max(-gh / 2, min(gh / 2, ly))
    out = {k: v for k, v in box.items() if k != "turn"}
    out.update(x=box["x"] + lx * c - ly * s_, y=box["y"] + lx * s_ + ly * c, w=0, h=0)
    return out


def _f8_rows(A, dg, M, pos, w, h):
    """Entities set in a row ("rows": [{"y": 0.86, "of": [ids], "align"?, "x"? [0.05, 1]}]): one after another,
    each as wide as it is drawn, the room between them shared equally (no wider than a twelfth of the panel);
    the row starts at the panel's left ("align": "center" | "right" moves what is left over)."""
    if not dg.get("rows"):
        return pos
    pos = dict(pos)
    for row in dg["rows"]:
        ids = [i for i in row["of"] if i in M]
        if not ids:
            continue
        a, b = row.get("x") or (0.0, 1.0)
        _f9_row_fit(A, [M[i] for i in ids], (b - a) * w)      # (words give way before anything touches)
        used = sum(M[i]["gw"] for i in ids)
        gap = max(A.K.sub * .6, min(w / 12, ((b - a) * w - used) / max(1, len(ids) - 1)))
        over = (b - a) * w - used - gap * (len(ids) - 1)
        cur = a * w + {"center": over / 2, "right": over}.get(row.get("align"), 0.0)
        for i in ids:
            pos[i] = [cur + M[i]["gw"] / 2, row["y"] * h]
            M[i]["set"] = True
            cur += M[i]["gw"] + gap
    return pos


def _f8_chart_key(A, e, cx, cy, w, h):
    """A chart's colour key ("key": true): a narrow bar at its right that runs from one colour to the other,
    the chart's title over it. Returns the width it takes from the chart."""
    ch = e["chart"]
    if not ch.get("key"):
        return 0.0
    K, st, doc = A.K, A.st, A.doc
    fs = K.sub * .9
    tl = wrap(ch["title"], w * .3, fs) if ch.get("title") else []
    bw = fs * 1.1
    kw = max([bw] + [measure(ln, fs) for ln in tl]) + fs * .6
    cx, cy = A.ctx.at(e["id"], cx, cy)
    x0 = cx + w / 2 - kw + fs * .6
    y0 = cy - h / 2 + len(tl) * fs * 1.2 + (fs * .3 if tl else 0)
    y1 = cy + h / 2 - fs * 1.5
    c1 = S.resolve_color(ch.get("color"), st, "accent")
    c2 = S.resolve_color(ch.get("color2"), st, "enzyme")
    out, n = [], 8
    for i in range(n):
        fill = st.bg if st.fill == "none" else S.mix(S.mix(c1, st.bg, .45), S.mix(c2, st.bg, .45), i / (n - 1))
        out.append(f'<rect x="{f(x0)}" y="{f(y0 + (y1 - y0) * i / n)}" width="{f(bw)}" '
                   f'height="{f((y1 - y0) / n + .3)}" fill="{fill}"/>')
    out.append(f'<rect x="{f(x0)}" y="{f(y0)}" width="{f(bw)}" height="{f(y1 - y0)}" fill="none" '
               f'stroke="{st.ink}" stroke-width="{f(K.line * .5)}"/>')
    if tl:
        out.append(doc.text(x0, cy - h / 2 + len(tl) * fs * .6, "\n".join(tl), size=fs, color=st.ink,
                            anchor="start", eid=f"{e['id']}-title"))
    doc.add("items", f'<g id="{esc(e["id"])}-key" class="sc-el sc-chart-key" data-kind="chart-key">'
                     f'{"".join(out)}</g>')
    return kw


def _f8_headline(A, x0, x1, y, txt):
    """The headline ranged left (or right), and with a small drawing set in the line after one of its words
    ("headline_figure": {"glyph": "human", "after": "Subject", "color"?, "size"?})."""
    K, st, doc = A.K, A.st, A.doc
    bold = st.card != "plain"
    fig = A.spec.get("headline_figure")
    gg = G.find(fig["glyph"]) if fig else None
    gh = K.big * 1.9 * (fig.get("size") or 1) if gg else 0
    gw = gh * gg.w / gg.h if gg else 0
    gap = K.big * .28
    lines = _balanced(txt, x1 - x0 - 4 * K.pad - (gw + 2 * gap if gg else 0), K.big, bold)
    lh = max(K.big * 1.22, gh * 1.04 if gg and len(lines) == 1 else 0)
    h = (len(lines) - 1) * K.big * 1.22 + lh
    align = A.spec.get("headline_align") or "center"
    body, wt = "", ("bold" if bold else None)
    for i, ln in enumerate(lines):
        cy = y + (lh / 2 if i == 0 else lh + (i - .5) * K.big * 1.22)
        words = ln.split(" ")
        cut = None
        if gg and i == 0:                  # (the drawing stands in the first line, after its word or at the start)
            aft = str(fig.get("after") or "")
            cut = next((j + 1 for j, w_ in enumerate(words) if aft and w_.strip(".,;:") == aft), 0)
        parts = [ln] if cut is None else [" ".join(words[:cut]), " ".join(words[cut:])]
        tw = sum(measure(q, K.big, bold) for q in parts if q) + (gw + gap * (bool(parts[0]) + bool(parts[-1]))
                                                                 if cut is not None else 0)
        xx = x0 if align == "left" else x1 - tw if align == "right" else (x0 + x1 - tw) / 2
        for j, q in enumerate(parts):
            if cut is not None and j == 1:
                xx += gap if parts[0] else 0
                col = S.resolve_color(fig.get("color"), st, gg.role)
                body += G.draw(doc, gg.name, xx + gw / 2, cy, gw, gh, color=col, cls="sc-glyph sc-headline-figure",
                               params=fig.get("pose"))
                xx += gw + gap
            if q:
                body += doc.text(xx, cy, q, size=K.big, weight=wt, color=st.ink, anchor="start",
                                 eid="headline-text" + (f"-{i + 1}" if i else "") + ("-b" if j else ""))
                xx += measure(q, K.big, bold)
    doc.add("headline", f'<g id="headline" class="sc-el sc-headline" data-kind="headline" '
                        f'data-label="{esc(txt)}">{body}</g>')
    doc.box("headline", x0, y, x1 - x0, h, kind="headline", label=txt)
    return y + h


def _f8_lift(A, under, w):
    """How far the map under the panels is raised ("lift": true | mm): with true its bar stands a gap under the
    panels and what the map carries above the bar (a site's mark and name) stands over the band's lower edge."""
    v = under.get("lift")
    if not v:
        return 0.0
    from ..spec import normalize
    from . import sequence
    import dataclasses
    K = A.K
    try:                                  # (a trial layout, as the height is found)
        big = dataclasses.replace(A.st, font_size=K.lab * .95, small_size=K.sub * .95, title_size=K.head,
                                  line=K.line, stroke=max(A.st.stroke, .8) * K.k)
        sub, _ = normalize(dict(under["model"], kind="sequence", style=A.spec.get("style")))
        sd = Doc(big, w, w * .6)
        sequence.layout(sd, sub, w)
    except Exception:
        return 0.0
    if under["model"].get("kind") != "sequence":
        return 0.0
    if v is not True:
        return max(0.0, min(_f7_pt(A, v), sd.h * .8))
    bars = [b["y"] for b in sd.boxes.values() if b.get("kind") == "domain"]
    return max(0.0, min(bars) - K.gap * .4) if bars else 0.0


def _f8_head(doc, svg, k):
    """The arrowhead of a drawn relation made k times as large ("head": 2.5): a copy of its marker at that
    size, so that a thin line can carry a broad head."""
    if not k or abs(k - 1) < .01:
        return svg
    m_ = re.search(r'marker-end="url\(#([^)]+)\)"', svg)
    old = doc.defs.get(m_.group(1)) if m_ else None
    if not old:
        return svg
    new_id = f"{m_.group(1)}-h{round(k * 100)}"

    def big(q):
        return f'{q.group(1)}="{f(float(q.group(2)) * k)}"'
    doc.defs[new_id] = re.sub(r'(markerWidth|markerHeight)="([-\d.]+)"', big,
                              old.replace(f'id="{m_.group(1)}"', f'id="{new_id}"', 1))
    return svg.replace(m_.group(0), f'marker-end="url(#{new_id})"')


# ---------------------------------------------------------------------- the free panel: round 9
def _f9_scene(e):
    """A drawing (not words, a numbered circle or a chart): what a self-arranged diagram sets beside its
    statistics."""
    return e["glyph"] not in ("text", "step") and not e.get("chart") and not e.get("block")


def _f9_placed(ents, M, pos, w, h):
    """The places of a self-arranged diagram with those of the entities that carry "at": each of these stands
    where it says (at the size the arrangement gave it), the rest stay as they were arranged with it."""
    pos = dict(pos)
    for e in ents:
        if e.get("at"):
            pos[e["id"]] = [e["at"][0] * w, e["at"][1] * h]
            M[e["id"]].pop("set", None)
    return pos


def _f9_row_fit(A, ms, room):
    """A row that is fuller than its room: the words in it are set smaller (not under the journal's 5 pt, nor
    under seven tenths) until a clear gap is left between each member and the next."""
    K = A.K
    gap = K.sub * 1.1
    words = [m for m in ms if m["kind"] == "text"]
    need = sum(m["gw"] for m in ms) + gap * (len(ms) - 1)
    if need <= room or not words:
        return
    ww = sum(m["gw"] for m in words)
    floor = 5.05 / (getattr(A.doc, "scale", 1) or 1) if A.st.card != "tint" else 0
    k = max(.7, (room - (need - ww)) / max(ww, 1.0))
    for m in words:
        k_ = min(1.0, max(k, floor / max(m["size"], .1)))
        for key in ("size", "tw", "th", "gw", "gh", "pad", "sr"):
            if isinstance(m.get(key), (int, float)):
                m[key] = m[key] * k_


def _f9_tick_size(A):
    K = A.K
    floor = 5.05 / (getattr(A.doc, "scale", 1) or 1) if A.st.card != "tint" else 0
    return max(K.sub * .74, floor)


def _f9_chart_measure(A, e, m, w):
    """A chart with tick values or a colour key: the plot (about two thirds of a plain chart's width at the same
    "size") with, round it, the y name and its values at the left, the x values and the x name (one line)
    under it, and the key with its values and the title (two lines) at the right."""
    ch = e["chart"]
    tk = ch.get("ticks") or {}
    if not (tk or ch.get("key")):
        return
    K = A.K
    fs, ft = K.sub * .9, _f9_tick_size(A)
    pw = m["gw"] * .62
    ph = pw * .84
    yl = wrap(ch["y"], ph * 1.15, fs) if ch.get("y") else []
    left = len(yl) * fs * 1.08 + (fs * .2 if yl else 0) + (
        max(measure(str(t), ft) for t in tk["y"]) + ft * .55 if tk.get("y") else 0)
    bottom = (ft * 1.5 if tk.get("x") else 0) + (fs * 1.45 if ch.get("x") else 0)
    tl = (wrap(ch["title"], fs * 4.2, fs) if ch.get("key") else wrap(ch["title"], pw, fs)) if ch.get("title") else []
    right, top = 0.0, ft * .5
    if ch.get("key"):
        kt = max([measure(str(t), ft) for t in tk.get("key") or []] + [0])
        right = fs * .5 + max(fs * .8 + (ft * .35 + kt if kt else 0), max([measure(q, fs) for q in tl] + [0]))
    elif tl:
        top = len(tl) * fs * 1.2 + fs * .3
    m.update(gw=left + pw + right, gh=top + ph + bottom, plot=(left, top, pw, ph), ylines=yl, tlines=tl)


def _f9_scale(vals, i):
    """Where the i-th tick value stands along its axis, 0 to 1: by its number when all are numbers, else evenly."""
    try:
        nums = [float(str(v).replace("\u2212", "-")) for v in vals]
        lo, hi = min(nums), max(nums)
        return .06 + .88 * (nums[i] - lo) / (hi - lo) if hi > lo else .5
    except ValueError:
        return .06 + .88 * i / max(1, len(vals) - 1)


def _f9_chart(A, e, m, cx, cy):
    """The chart of _f9_chart_measure, drawn: a field between two colours (through white) under a falling
    curve, a line or three bars; tick marks with their values; the colour key."""
    K, st, doc = A.K, A.st, A.doc
    ch, eid = e["chart"], e["id"]
    tk = ch.get("ticks") or {}
    cx, cy = A.ctx.at(eid, cx, cy)
    fs, ft = K.sub * .9, _f9_tick_size(A)
    left, top, pw, ph = m["plot"]
    x0, y0 = cx - m["gw"] / 2 + left, cy - m["gh"] / 2 + top
    x1, y1 = x0 + pw, y0 + ph
    line = st.fill == "none"
    c1 = S.resolve_color(ch.get("color"), st, "accent")
    c2 = S.resolve_color(ch.get("color2"), st, "enzyme")

    def shade(t):                         # from the second colour through the page's white to the first
        a, b = S.mix(c2, st.bg, .3), S.mix(c1, st.bg, .3)
        return S.mix(a, st.bg, t * 2) if t < .5 else S.mix(st.bg, b, t * 2 - 1)
    out, n = [], 12
    curve = (f'M{f(x0)},{f(y0 + ph * .22)} C{f(x0 + pw * .4)},{f(y0 + ph * .3)} {f(x0 + pw * .75)},'
             f'{f(y0 + ph * .5)} {f(x1)},{f(y0 + ph * .78)}')
    if ch["type"] == "heat" and not line:
        out += [f'<rect x="{f(x0)}" y="{f(y0 + ph * i / n)}" width="{f(pw)}" height="{f(ph / n + .3)}" '
                f'fill="{shade(i / (n - 1))}"/>' for i in range(n)]
    if ch["type"] == "bars":
        for i, v in enumerate((.45, .8, .6)):
            fill = st.bg if line else (c1 if i == 1 else S.mix(st.muted, st.bg, .4))
            out.append(f'<rect x="{f(x0 + pw * (.14 + i * .3))}" y="{f(y1 - ph * v)}" width="{f(pw * .2)}" '
                       f'height="{f(ph * v)}" fill="{fill}" stroke="{st.ink}" stroke-width="{f(K.line * .5)}"/>')
    else:
        out.append(f'<path d="{curve}" {doc.line_paint(st.ink if ch["type"] == "heat" else c1, K.line * 1.3)}/>')
    out.append(f'<path d="M{f(x0)},{f(y0)} L{f(x0)},{f(y1)} L{f(x1)},{f(y1)}" {doc.line_paint(st.ink, K.line * .7)}/>')
    ticks, tl_ = "", ft * .32
    xs = tk.get("x") or []
    step = 2 if xs and sum(measure(str(t), ft) + ft * .4 for t in xs) > pw else 1     # (too many: every other one)
    for i, t in enumerate(xs):
        tx = x0 + pw * _f9_scale(xs, i)
        ticks += f'<path d="M{f(tx)},{f(y1)} L{f(tx)},{f(y1 + tl_)}" {doc.line_paint(st.ink, K.line * .6)}/>'
        if i % step == 0:
            ticks += doc.text(tx, y1 + tl_ + ft * .15, str(t), size=ft, color=st.ink, baseline="top", lh=1.0)
    ys = tk.get("y") or []
    for i, t in enumerate(ys):
        ty = y1 - ph * _f9_scale(ys, i)
        ticks += f'<path d="M{f(x0 - tl_)},{f(ty)} L{f(x0)},{f(ty)}" {doc.line_paint(st.ink, K.line * .6)}/>'
        ticks += doc.text(x0 - tl_ - ft * .2, ty, str(t), size=ft, color=st.ink, anchor="end", lh=1.0)
    if ticks:
        out.append(f'<g class="sc-chart-ticks">{ticks}</g>')
    if ch.get("x"):                       # the x name on one line, set smaller only if wider than the chart
        xs_ = min(fs, fs * m["gw"] / max(measure(ch["x"], fs), 1.0))
        mid = max(cx - m["gw"] / 2 + measure(ch["x"], xs_) / 2, min(cx + m["gw"] / 2 - measure(ch["x"], xs_) / 2,
                                                                  (x0 + x1) / 2))
        out.append(doc.text(mid, y1 + (ft * 1.5 if xs else 0) + fs * .25, ch["x"], color=st.ink, eid=f"{eid}-x",
                            size=xs_, baseline="top"))
    if m["ylines"]:
        ty_ = doc.text(0, 0, "\n".join(m["ylines"]), size=fs, color=st.ink, eid=None, lh=1.08)
        out.append(f'<g transform="translate({f(cx - m["gw"] / 2 + len(m["ylines"]) * fs * .54)} '
                   f'{f((y0 + y1) / 2)}) rotate(-90)">{ty_}</g>')
        doc.texts.pop()
    key = ""
    tl = m["tlines"]
    if ch.get("key"):
        kx = x1 + fs * .5
        ky0 = y0 + len(tl) * fs * 1.15 + (fs * .35 if tl else 0)
        bw = fs * .8
        for i in range(n):
            key += (f'<rect x="{f(kx)}" y="{f(ky0 + (y1 - ky0) * i / n)}" width="{f(bw)}" '
                    f'height="{f((y1 - ky0) / n + .3)}" fill="{st.bg if line else shade(1 - i / (n - 1))}"/>')
        key += (f'<rect x="{f(kx)}" y="{f(ky0)}" width="{f(bw)}" height="{f(y1 - ky0)}" fill="none" '
                f'stroke="{st.ink}" stroke-width="{f(K.line * .5)}"/>')
        ks = tk.get("key") or []
        kstep = 2 if ks and len(ks) * ft * 1.02 > (y1 - ky0) else 1
        for i, t in enumerate(ks):        # (in the order given, from the top)
            ty = ky0 + (y1 - ky0) * (.06 + .88 * i / max(1, len(ks) - 1))
            if i % kstep == 0:
                key += doc.text(kx + bw + ft * .35, ty, str(t), size=ft, color=st.ink, anchor="start", lh=1.0)
        if tl:
            key += doc.text(kx, y0 + len(tl) * fs * .575 - ft * .5, "\n".join(tl), size=fs, color=st.ink,
                            anchor="start", eid=f"{eid}-title", lh=1.15)
        key = f'<g id="{esc(eid)}-key" class="sc-el sc-chart-key" data-kind="chart-key">{key}</g>'
    elif tl:
        out.append(doc.text((x0 + x1) / 2, y0 - len(tl) * fs * .6 - fs * .3, "\n".join(tl), color=st.ink,
                            eid=f"{eid}-title", size=fs))
    doc.add("items", f'<g id="{esc(eid)}" class="sc-el sc-item sc-chart" data-kind="item" '
                     f'data-chart="{ch["type"]}" data-label="{esc(e["label"])}">{"".join(out)}{key}</g>')
    doc.box(eid, cx - m["gw"] / 2, cy - m["gh"] / 2, m["gw"], m["gh"], kind="item", label=e["label"], glyph="chart")


def _f9_clear_charts(A, ents, M, centre, rects, x, y, w, h, rels=()):
    """A chart with tick values or a key is large: where it would stand on another entity's words or drawing,
    or on a relation's line, it is moved the shortest way that clears them inside the panel; if there is no
    such way, the result says so."""
    gap, up = A.K.sub * .3, A.K.pad * .8      # (it may rise a little over the panel's top edge)

    def spot(v):
        if isinstance(v, list) and len(v) == 2:
            return x + v[0] * w, y + v[1] * h
        return centre.get(v) if isinstance(v, str) else None
    lines = []                            # the relations' lines, as thin boxes (a routed one: its two legs)
    for r_ in rels:
        p0, p1 = spot(r_.get("from")), spot(r_.get("to"))
        if p0 and p1:
            mid = (p1[0], p0[1]) if r_.get("route") == "hv" else (p0[0], p1[1]) if r_.get("route") == "vh" else None
            for a_, b_ in ([(p0, mid), (mid, p1)] if mid else [(p0, p1)] if p0[0] == p1[0] or p0[1] == p1[1] else []):
                lines.append((f'{r_["id"]}', (min(a_[0], b_[0]) - .5, min(a_[1], b_[1]) - .5,
                                              max(a_[0], b_[0]) + .5, max(a_[1], b_[1]) + .5),
                              (r_.get("from"), r_.get("to"))))
    for e in ents:
        m = M[e["id"]]
        if not m.get("plot") or A.ctx.o(e["id"]).get("dx") or A.ctx.o(e["id"]).get("dy"):
            continue
        r = rects[e["id"]]
        others = [(q["id"], rects[q["id"]]) for q in ents if q["id"] != e["id"]] + [
            (i, o) for i, o, ends_ in lines if e["id"] not in ends_]

        def hits(dx, dy):
            return [i for i, o in others if _overlap((r[0] + dx - gap, r[1] + dy - gap, r[2] + dx + gap,
                                                      r[3] + dy + gap), o) > 0]
        hit = hits(0, 0)
        if not hit:
            continue
        moves = []
        for i, o in others:
            if i in hit:
                moves += [(0, o[1] - gap - r[3]), (0, o[3] + gap - r[1]), (o[0] - gap - r[2], 0),
                          (o[2] + gap - r[0], 0)]
        ok = [mv for mv in moves if not hits(mv[0] * 1.01, mv[1] * 1.01) and r[0] + mv[0] >= x - .5
              and r[2] + mv[0] <= x + w + .5 and r[1] + mv[1] >= y - up and r[3] + mv[1] <= y + h + .5]
        if not ok:
            doc = A.doc
            said = f'the chart "{e["id"]}" stands on "{hit[0]}": give it a smaller size or another place'
            doc.notes = list(getattr(doc, "notes", []) or []) + ([said] if said not in (
                getattr(doc, "notes", []) or []) else [])
            continue
        dx, dy = min(ok, key=lambda mv: abs(mv[0]) + abs(mv[1]))
        dx, dy = dx * 1.01, dy * 1.01
        centre[e["id"]] = (centre[e["id"]][0] + dx, centre[e["id"]][1] + dy)
        rects[e["id"]] = (r[0] + dx, r[1] + dy, r[2] + dx, r[3] + dy)
    return centre, rects


# ---- round 7: scenes, items, bands, flows (helpers; one block)
def _c7_pose_receptors(recs):
    """The receptors as handed to the cell's drawing: one that carries a drug's NAME has both names written by
    the layout (its own beside its stem, the drug's beyond its tip), so the drawing writes none for it."""
    return [dict(r, label=False) if isinstance(r, dict) and r.get("drug_name") else r for r in recs]


def _c7_receptor_words(A, it, cx, cy, gw, gh):
    """The names round a cell's receptors that the layout writes or must keep clear of. A receptor with a
    "drug_name": the drug's name beyond the tip in bold ink (or on "drug_side" of the mark), the receptor's own
    name beside its stem in its colour. Returns the rects (x0, y0, x1, y1) of every receptor name, drawn here or
    by the cell itself, so that call-outs keep clear of them."""
    st, doc = A.st, A.doc
    raw = [r for r in it["receptors"] if isinstance(r, (dict, str))]
    recs = G._liv_receptors({"receptors": raw})
    sz = max(3.4, min(st.small_size, gw * .17))
    rects, out = [], []
    R = 37.0

    def xy(reach, dx, dy):
        return cx + reach * dx * gw / 100, cy + reach * dy * gh / 100

    def rect(x, y, anc, text):
        tw = measure(text, sz, True)
        x_a = x - tw / 2 if anc == "middle" else x - tw if anc == "end" else x
        return (x_a, y - sz * .62, x_a + tw, y + sz * .62)
    for n, (r, (name, col, a, shape, k, drug, lab)) in enumerate(zip(raw, recs)):
        dx, dy = _sc_unit(a)
        anc = "start" if dx > .3 else "end" if dx < -.3 else "middle"
        dn = r.get("drug_name") if isinstance(r, dict) else None
        tx, ty = xy(R + (17.5 if drug else 14) * k, dx, dy)
        tx, ty = tx + dx * 1.5, ty + dy * sz * .55
        if not dn:
            text = lab if isinstance(lab, str) and lab.strip() and lab.lower() not in ("true", "yes") else name
            if text and lab and str(lab).lower() not in ("false", "no", "0"):
                rects.append(rect(tx, ty, anc, str(text)[:24]))       # (written by the cell's own drawing)
            continue
        c = S.resolve_color(col, st, "receptor") if col else st.color("receptor")
        ink = S.darker(c, .15) if st.fill != "none" and S.luminance(c) < .75 else st.ink
        did = f"{it['id']}-drug{n + 1}"
        side = r.get("drug_side")
        if side:                         # beside the mark itself, on the side asked for
            mx, my = xy(R + 13.4 * k, dx, dy)
            off = 3.3 * k * gw / 100 + sz * .25
            tx, ty, d_anc = {"top": (mx, my - off - sz * .55, "middle"), "bottom": (mx, my + off + sz * .55, "middle"),
                             "left": (mx - off, my, "end"), "right": (mx + off, my, "start")}[side]
        else:
            d_anc = anc
        body = doc.text(tx, ty, A.ctx.label(did, dn), size=sz, weight="bold", color=st.ink, anchor=d_anc,
                        eid=f"lbl-{did}")
        rects.append(rect(tx, ty, d_anc, dn))
        show = r.get("label")
        if name and show and str(show).lower() not in ("false", "no", "0"):
            # the receptor's own name beside its stem: level with its middle, on the outer side
            text = show if isinstance(show, str) and show.lower() not in ("true", "yes") else name
            sx, sy = xy(R + 5.5 * k, dx, dy)
            half = 7.5 * k * gw / 100
            if abs(dy) < .3:             # a receptor lying level: its name over (or under) it
                rx, ry, r_anc = sx, sy - half - sz * .6, "middle"
            elif abs(dx) < .3:           # standing up or down: beside it, at the right
                rx, ry, r_anc = sx + half + sz * .3, sy, "start"
            else:
                rx, ry, r_anc = sx + (half + sz * .5) * (1 if dx > 0 else -1), sy + dy * sz * .2, anc
            if rect(rx, ry, r_anc, text)[1] < rects[-1][3] and rects[-1][1] < rect(rx, ry, r_anc, text)[3] and (
                    rect(rx, ry, r_anc, text)[0] < rects[-1][2] and rects[-1][0] < rect(rx, ry, r_anc, text)[2]):
                ry += (1 if dy < 0 else -1) * sz * 1.2        # (clear of the drug's name)
            body += doc.text(rx, ry, text, size=sz, weight="bold", color=ink, anchor=r_anc, eid=f"lbl-{did}-of")
            rects.append(rect(rx, ry, r_anc, text))
        out.append(f'<g id="{esc(did)}" class="sc-el sc-drug-name" data-kind="callout" '
                   f'data-label="{esc(dn)}">{body}</g>')
    if out:
        doc.add("items", "".join(out))
    return rects


def _c7_subtitle(A, p, x, w, top, header):
    """A panel's second line under its title ("MIGRATION ADVANTAGE"): at label size, regular weight, in its own
    colour, set as the title is set (centred or from the left). Returns (svg, the new top)."""
    K, st = A.K, A.st
    col = S.resolve_color(p.get("subtitle_color"), st, "accent") if p.get("subtitle_color") else st.muted
    if st.fill == "none":
        col = st.ink
    elif p.get("subtitle_color") and S.contrast(col, st.bg) < 3:
        col = A.deep(col)
    centred = header in ("center", "bar", "tab")
    y = top - K.pad * .45
    body = A.doc.text(x + w / 2 if centred else x + K.pad, y, p["subtitle"], size=K.lab, color=col,
                      anchor="middle" if centred else "start", baseline="top", eid=f"sub-{p['id']}",
                      max_w=w - 2 * K.pad)
    return body, y + K.lab * 1.2 + K.pad * .5


def _c7_flow_gap(A):
    """The gap between the panels of a flow: wide enough for a block arrow where one is drawn between two
    panels, the plain gap between panels where the flow has none ("links": "none")."""
    ids = {p["id"] for p in A.panels}
    if any(l_.get("from") in ids and l_.get("to") in ids for l_ in A.spec.get("links") or []):
        return A.K.flow
    return A.K.gap


def _c7_page_grows(spec, panels):
    """Whether a square page may grow taller for its content: for scenes that ask for more height than it has.
    An item only enlarged ("size") grows INTO its band (beside the band's title too): the page stays square."""
    return any(it.get("scene") for p in panels for it in p["items"])


def _c7_lift(A, p, xx, y_top):
    """How far above the items' row an enlarged drawing whose slot begins at xx may reach: up to the top of the
    panel's title line, when the title (set at the left) ends before the slot begins."""
    head = p.get("_c7_head")
    if not head or xx < head[0]:
        return 0.0
    return max(0.0, y_top - head[1])


def _c7_ink(A, color):
    """A label's own colour, dark enough to read on the page; None when none was asked for."""
    if not color:
        return None
    st = A.st
    if st.fill == "none":
        return st.ink
    c = S.resolve_color(color, st, "accent")
    for _ in range(6):
        if S.contrast(c, st.bg) >= 3:
            break
        c = S.darker(c, .15)
    return c


def _c7_caption(A, lab, span, gap):
    """The lines of a caption over a level arrow of length span, and the width they must keep to: as before
    where it has the room; where the arrow is short, wrapped to the room between the two drawings so that it
    does not run onto either."""
    K = A.K
    lines = wrap(lab, max(span + 30 * K.k, 50 * K.k), K.sub)
    room = span + 2.3 * gap - 1.5 * K.k
    if max(measure(l_, K.sub) for l_ in lines) <= room:
        return lines, None
    return wrap(lab, max(room, 14 * K.k), K.sub), max(room, 14 * K.k)


def _c7_widths(A, p, its, wd, h, y_top):
    """The slot widths of a row in which a drawing is enlarged: a tall enlarged drawing needs height, and only
    as much width as that height gives it, so it keeps that width and the other items share what it leaves
    (they keep their names on fewer lines); a wide one may take more, while the others keep three fifths."""
    K = A.K
    big = [i for i, it in enumerate(its) if (it.get("size") or 1) > 1 and it.get("glyph") and not it.get("scene")
           and it.get("count", 1) <= 1 and not it.get("callouts") and it.get("meter") is None
           and not it.get("chart") and not it.get("over")]
    rest = [i for i in range(len(its)) if i not in big]
    if not big or not rest:
        return wd
    head = p.get("_c7_head")
    lift = max(0.0, y_top - head[1]) if head else 0.0
    total = sum(wd)
    out = list(wd)
    for i in big:
        it = its[i]
        gw = A._gsize(it, 1e4, (h + lift - A._label_h(it, wd[i])) * .92)[0]
        lab = max([measure(w_, K.lab, bool(it.get("bold"))) for w_ in (it["label"] or "").split()] + [0])
        out[i] = max(gw / .86 + 2 * K.k, lab + 4 * K.k, 30 * K.k)
    left = total - sum(out[i] for i in big)
    floor = sum(wd[i] for i in rest) * .6
    need = {i: _c8_need(A, its[i]) for i in rest}
    if any(need[i] > wd[i] * max(.6, left / max(1e-6, sum(wd[j] for j in rest))) for i in rest):
        return _c8_widths(A, its, wd, out, big, rest, need, h + lift)
    if left < floor:                     # the enlarged ones give way before the others are crushed
        k_ = (total - floor) / max(1e-6, sum(out[i] for i in big))
        for i in big:
            out[i] *= k_
        left = floor
    k_ = left / max(1e-6, sum(wd[i] for i in rest))
    for i in rest:
        out[i] = wd[i] * k_
    return out


def _c7_gaps(A, its, ag, w):
    """The gap after each item of a row: the usual one, or as wide as the longest word of the caption on the
    arrow that runs in it (so a caption on a short arrow does not run onto the drawings at its ends)."""
    K = A.K
    out = [ag] * (len(its) - 1)
    for l_ in A.spec.get("links") or []:
        if not l_.get("label") or l_.get("pointers") or l_.get("misses"):
            continue
        for i, (a, b) in enumerate(zip(its, its[1:])):
            if {l_.get("from"), l_.get("to")} == {a["id"], b["id"]}:
                word = max(measure(t_, K.sub) for t_ in re.split(r"\s+", l_["label"]) if t_)
                out[i] = max(out[i], min(word + 3 * K.k, 48 * K.k, w * .2))
    return out


def _c7_body_gain(sc, ci, gg):
    """A round cell that carries receptors is drawn with a smaller body, to leave them their room: the member is
    drawn that much larger, so its body is as large as a plain cell's of the same size."""
    if gg.name not in ("disc", "round_cell", "t_cell", "b_cell"):
        return 1.0
    c = sc["contents"][ci]
    has = bool(c.get("receptors")) or bool((c.get("pose") or {}).get("receptors"))
    for ln in sc.get("links") or []:
        rc = ln.get("receptors") or ()
        has = has or (len(rc) == 2 and ((ln["a"] == ci and bool(rc[0])) or (ln["b"] == ci and bool(rc[1]))))
    return 1.32 if has else 1.0


def _c7_body_r(m):
    """The radius of a member's body as drawn (a round cell with receptors: its body, not its receptors' tips)."""
    return m["r"] * (.8 if m.get("pose", {}).get("receptors") else 1.0)


def _c7_open_arrow(doc, x0, y0, x1, y1, col, w, hd):
    """A thin line from (x0, y0) to (x1, y1) ending in an open head: two short strokes, not a filled triangle."""
    d = math.hypot(x1 - x0, y1 - y0) or 1
    ux, uy = (x1 - x0) / d, (y1 - y0) / d
    ax, ay = x1 - ux * hd - uy * hd * .55, y1 - uy * hd + ux * hd * .55
    bx, by = x1 - ux * hd + uy * hd * .55, y1 - uy * hd - ux * hd * .55
    return (f'<path d="M{f(x0)},{f(y0)} L{f(x1)},{f(y1)} M{f(ax)},{f(ay)} L{f(x1)},{f(y1)} L{f(bx)},{f(by)}" '
            f'{doc.line_paint(col, w)}/>')


_C7_ARMED = {"fdc", "dendritic_cell", "neuron", "astrocyte", "microglia", "osteocyte", "fibroblast"}


def _c7_uncovered(bx, own, mem, taken, body=True):
    """Whether words in the box bx lie on no other member's BODY (a cell with long arms: its middle half; one
    with receptors: without their tips, unless body is False) and on no label already set."""
    x_a, y_a, x_b, y_b = bx
    for m_ in mem:
        if m_ is own:
            continue
        r_ = (_c7_body_r(m_) if body else m_["r"]) * (.5 if m_["gg"].name in _C7_ARMED else .95)
        nx_, ny_ = max(x_a, min(m_["x"], x_b)), max(y_a, min(m_["y"], y_b))
        if math.hypot(nx_ - m_["x"], ny_ - m_["y"]) < r_:
            return False
    return not any(x_a < t_[2] and t_[0] < x_b and y_a < t_[3] and t_[1] < y_b for t_ in taken)


def _c7_emit_arrows(A, sc, m, mem, em, ra, rb, col):
    """Short dashed arrows from the edge of a member's cloud toward each member it acts on ("emits": {"to":
    ["label" or glyph, ...]}): what the cloud does to its neighbours, without a line across the scene."""
    K, st, doc = A.K, A.st, A.doc
    want = [str(t).lower() for t in em.get("to") or []]
    if not want:
        return ""
    col = col if st.fill != "none" else st.ink
    out = ""
    for o in mem:
        c = sc["contents"][o["ci"]]
        if o is m or not ({c["label"].lower(), c["glyph"], o["gg"].name} & set(want)):
            continue
        d = math.hypot(o["x"] - m["x"], o["y"] - m["y"]) or 1
        ux, uy = (o["x"] - m["x"]) / d, (o["y"] - m["y"]) / d
        r0 = 1 / math.sqrt((ux / max(ra, 1e-6)) ** 2 + (uy / max(rb, 1e-6)) ** 2) * .62
        ln = min(d - r0 - o["r"] * .75 - 2 * K.k, 16 * K.k)
        if ln < 4 * K.k:
            continue
        x0, y0 = m["x"] + ux * r0, m["y"] + uy * r0
        out += (f'<path d="M{f(x0)},{f(y0)} L{f(x0 + ux * ln)},{f(y0 + uy * ln)}" '
                f'{doc.line_paint(col, K.line * .9, dash=f"{f(1.6 * K.k)} {f(1.4 * K.k)}")} '
                f'marker-end="{doc.marker("arrow", col)}"/>')
    return out


# ---- round 8: scenes, grids, bands, flows, headlines (helpers; one block)
def _c8_graded(A, x, y, w, h, col, side, edge=False, cls="sc-row-wash"):
    """A rectangle washed with a colour that gathers at one side ("right" or "left") and fades to the page's
    ground at the other; edge: a thin outline in a deeper tone of the colour (the rectangle is a panel)."""
    st, doc = A.st, A.doc
    gid = "wash-" + side + "-" + re.sub(r"[^0-9A-Za-z]", "", col)
    if gid not in doc.defs:
        a, b = (0, 1) if side == "right" else (1, 0)
        doc.defs[gid] = (f'<linearGradient id="{gid}" x1="{a}" y1="0" x2="{b}" y2="0">'
                         f'<stop offset="0.06" stop-color="{st.bg}"/><stop offset="0.9" stop-color="{col}"/>'
                         f'</linearGradient>')
    rim = f' stroke="{S.mix(col, st.ink, .1)}" stroke-width="{f(A.K.line * .7)}"' if edge else ""
    return (f'<rect class="{cls}" x="{f(x)}" y="{f(y)}" width="{f(w)}" height="{f(h)}" '
            f'fill="url(#{gid})"{rim}/>')


def _c8_underline(A, cx, y, lines, room):
    """The thin rule under an underlined headline: a little wider than its last line."""
    K = A.K
    half = min(room / 2, max(measure(l_, K.big) for l_ in lines[-1:]) / 2 + K.big * .5)
    return (f'<path class="sc-headline-rule" d="M{f(cx - half)},{f(y + K.big * .06)} L{f(cx + half)},'
            f'{f(y + K.big * .06)}" {A.doc.line_paint(A.st.ink, K.line * .8)}/>')


def _c8_bleed_box(A, it, cell, mw, gap):
    """Where a drawing that fills its cell stands ("bleed": true), with a gauge box at the cell's right: flush
    at the cell's left, a little taller than the cell so that it runs off the top and the bottom ("size" makes it
    larger still, the cell no deeper), and up to a fifth narrower than its own shape where that keeps it clear
    of the gauge. Returns its size, its left, the room between it and the gauge, its middle and the gauge's
    height."""
    g = G.find(it["glyph"]) or G.GLYPHS["protein"]
    x, y, cw, ch = cell
    cut = it.get("crop") or {}
    show = 1 - cut.get("left", 0) - cut.get("right", 0)
    gh = ch * 1.03 * max(1.0, it.get("size") or 1) * A.ctx.scale(it["id"])
    nat = gh * g.w / g.h * show                  # what shows of it, at its own shape
    room = cw - mw - gap - ch * .05
    q = getattr(A, "_c8_q", None) or max(1 / 1.22, min(1.0, room / nat))
    gw = nat * q / show
    x_l = x - cut.get("left", 0) * gw
    return (gw, gh), x_l, x + room - x_l - gw, y + ch / 2, ch * .9


def _c8_gauge_w(A, it, w):
    """The width of the slim box that holds a gauge standing on its drawing, in a slot w wide."""
    es = A.K.sub * .92
    lo, hi = it.get("meter_ends") or ["Low", "High"]
    return max(es * 4.2, min(w * .3, max(measure(w_, es) for t_ in (lo, hi) for w_ in t_.split()) + es * 1.1))


def _c8_squeeze(A, cols, cw, hs, gap):
    """How much narrower than their own shape the drawings that fill the cells of a grid are drawn: one factor
    for the whole grid (the most any of them needs to keep clear of its gauge, a fifth at most), so that the same
    drawing is the same size in every cell."""
    K = A.K
    q = None
    for p in cols:
        for r, it in enumerate(p["items"][:len(hs)]):
            if not (it.get("bleed") and it.get("glyph") and it.get("meter_style") == "inset") or it.get("empty"):
                continue
            g = G.find(it["glyph"]) or G.GLYPHS["protein"]
            cut = it.get("crop") or {}
            ch = hs[r] - (gap / 2 if r else 0) - (gap / 2 if r < len(hs) - 1 else 0)
            nat = ch * 1.03 * max(1.0, it.get("size") or 1) * A.ctx.scale(it["id"]) * g.w / g.h \
                * (1 - cut.get("left", 0) - cut.get("right", 0))
            room = cw - _c8_gauge_w(A, it, cw - K.pad) - 2.5 * K.k - ch * .05
            q = min(q or 1.0, max(1 / 1.22, min(1.0, room / nat)))
    return q


def _c8_bleed_need(A, cells, cw):
    """The depth a grid row wants for drawings that fill their cells: each as tall as its own shape makes it at
    the width its cell leaves beside a gauge, the cell never deeper than wide."""
    K = A.K
    need = 0
    for it in cells:
        if it.get("bleed") and it.get("glyph"):
            g = G.find(it["glyph"]) or G.GLYPHS["protein"]
            cut = it.get("crop") or {}
            room = cw * (.7 if it.get("meter_style") == "inset" else 1) - K.pad
            need = max(need, room / (1 - cut.get("left", 0) - cut.get("right", 0)) * g.h / g.w)
    return min(need, cw)


def _c8_clip(A, it, cell, n0):
    """Everything drawn for an item since n0 is cut by its cell; the item's box is what shows of it."""
    doc = A.doc
    items = doc.layer("items")
    cid = "clip-" + re.sub(r"[^0-9A-Za-z_-]", "", str(it["id"]))
    x, y, w, h = cell
    if (it.get("crop") or {}).get("right"):      # (cut at its right too: what shows ends there)
        b0 = doc.boxes.get(it["id"]) or {"x": x, "w": w}
        w = min(w, b0["x"] + b0["w"] * (1 - it["crop"]["right"]) - x)
    doc.defs[cid] = f'<clipPath id="{cid}"><rect x="{f(x)}" y="{f(y)}" width="{f(w)}" height="{f(h)}"/></clipPath>'
    items[n0:] = [f'<g class="sc-bleed" clip-path="url(#{cid})">' + "".join(items[n0:]) + '</g>']
    b = doc.boxes.get(it["id"])
    if b:
        x1, y1 = min(b["x"] + b["w"], x + w), min(b["y"] + b["h"], y + h)
        b["x"], b["y"] = round(max(b["x"], x), 2), round(max(b["y"], y), 2)
        b["w"], b["h"] = round(x1 - b["x"], 2), round(y1 - b["y"], 2)


def _c8_ink(svg):
    """The boxes of the shapes of one drawing (paths, ellipses, circles, rectangles), read from its SVG: where
    its ink lies, near enough to find clear ground for a word beside one of its parts."""
    out = []
    num = r"-?\d+(?:\.\d+)?"
    for d in re.findall(r'<path[^>]*? d="([^"]+)"', svg):
        xs, ys, cur = [], [], (0.0, 0.0)
        for cmd, body in re.findall(r"([MLCSQTAHVmlcsqtahv])([^MLCSQTAHVZzmlcsqtahv]*)", d):
            v = [float(n_) for n_ in re.findall(num, body)]
            rel = cmd.islower()
            if cmd in "Hh":
                pts = [((cur[0] if rel else 0) + a, cur[1]) for a in v]
            elif cmd in "Vv":
                pts = [(cur[0], (cur[1] if rel else 0) + a) for a in v]
            else:
                if cmd in "Aa":          # an arc: its end point only
                    v = [a for i in range(0, len(v) - 6, 7) for a in v[i + 5:i + 7]]
                pts = [(a + (cur[0] if rel else 0), b + (cur[1] if rel else 0)) for a, b in zip(v[::2], v[1::2])]
            if pts:
                xs += [q[0] for q in pts]
                ys += [q[1] for q in pts]
                cur = pts[-1]
        if xs:
            out.append((min(xs), min(ys), max(xs), max(ys)))
    for tag in re.findall(r"<(?:ellipse|circle|rect)\b[^>]*>", svg):
        a = {k_: float(v_) for k_, v_ in re.findall(rf'(?<![\w-])(cx|cy|rx|ry|r|x|y|width|height)="({num})"', tag)}
        if "cx" in a:
            rx = ry = a.get("r", 0)
            if "rx" in a:                # (turned by a transform or not: as wide as its longer half-axis)
                rx, ry = (max(a["rx"], a.get("ry", 0)),) * 2 if "transform" in tag else (a["rx"], a.get("ry", 0))
            out.append((a["cx"] - rx, a.get("cy", 0) - ry, a["cx"] + rx, a.get("cy", 0) + ry))
        elif "width" in a:
            out.append((a.get("x", 0), a.get("y", 0), a.get("x", 0) + a["width"], a.get("y", 0) + a.get("height", 0)))
    return out


def _c8_word_spot(px, py, tw, th, ink, put, lane, size):
    """Where a word of tw x th stands beside the point (px, py) of a drawing: the nearest place inside the lane
    (x0, y0, x1, y1) that covers least of the drawing's ink and none of the words already put, looking first to
    the right and below. Returns its middle and whether the ground there is clear."""
    def cover(cx, cy, boxes, pad):
        a = (cx - tw / 2 - pad, cy - th / 2 - pad, cx + tw / 2 + pad, cy + th / 2 + pad)
        return sum(max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
                   for b in boxes)
    best = None
    step = max(size * .45, 1e-3)
    nx, ny = int(max(0, lane[2] - lane[0] - tw) / step) + 1, int(max(0, lane[3] - lane[1] - th) / step) + 1
    for i in range(nx):
        for j in range(ny):
            cx, cy = lane[0] + tw / 2 + i * step, lane[1] + th / 2 + j * step
            dx, dy = max(0.0, abs(cx - px) - tw / 2), max(0.0, abs(cy - py) - th / 2)
            c_ink = cover(cx, cy, ink, size * .15) / max(tw * th, 1e-6)
            score = c_ink * 8 + cover(cx, cy, put, size * .3) * 40 / max(tw * th, 1e-6) \
                + math.hypot(dx, dy) / size * .16 + (.05 if cx < px else 0) + (.03 if cy < py else 0)
            if best is None or score < best[0]:
                best = (score, cx, cy, c_ink < .02)
    if best is None:
        return px, py, False
    return best[1], best[2], best[3]


def _c8_wrap(text, w, size, bold=False):
    """A name in lines of about w: broken at its spaces (and after a hyphen or a slash), at a "\\n" always,
    never inside a word: where one word is wider than w the lines are as wide as that word."""
    words = [q for q in re.split(r"\s+|(?<=[-/_])", str(text)) if q]
    return wrap(text, max([w] + [measure(q, size, bold) for q in words]), size, bold)


def _c8_need(A, it):
    """The least width an item's slot must have for it to read: its longest word whole, and a complex with the
    names on its parts at nine tenths of their size or more."""
    K = A.K
    need = 0.0
    for key, size, bold in (("label", K.lab, it.get("bold")), ("sub", K.sub, it.get("sub_bold"))):
        words = [q for q in re.split(r"\s+|(?<=[-/_])", str(it.get(key) or "")) if q]
        need = max([need] + [measure(q, size, bool(bold)) + 4 * K.k for q in words])
    if it.get("assembly"):
        size = K.lab * .95 * .9          # (a part with an outline of its own: wide enough to show it)
        need = max(need, sum(max(measure(q["label"], size, True) + size * .5, 22.5 * K.k if _c8_shaped(q) else 0)
                             for q in it["assembly"]) / (.96 * .86))
    return need


def _c8_widths(A, its, wd, claim, big, rest, need, room_h):
    """The slot widths of a row with enlarged drawings where an item beside them would be crushed: every item
    keeps what it needs to read (_c8_need), an enlarged drawing claims no more than its size times what it is
    drawn at without one, and the enlarged ones share what the others leave (never less than their own names
    and their plain size ask for)."""
    K = A.K
    total = sum(wd)
    out = list(wd)
    low = {}
    for i in big:
        it = its[i]
        one = A._gsize(dict(it, size=None), wd[i] * .86, room_h * .92)[0]
        low[i] = max(_c8_need(A, it), one / .86 + 2 * K.k)
        claim[i] = max(low[i], min(claim[i], one * (it.get("size") or 1) / .86 + 2 * K.k))
    for i in rest:
        out[i] = max(wd[i] * .6, need[i])
    left = total - sum(out[i] for i in rest)
    want = sum(claim[i] for i in big)
    if want <= left:                     # room to spare: the others take it back, by their shares
        spare = left - want
        for i in big:
            out[i] = claim[i]
        k_ = sum(wd[i] for i in rest)
        for i in rest:
            out[i] = min(out[i] + spare * wd[i] / max(k_, 1e-6), max(out[i], wd[i] * 1.2))
        k_ = total / max(sum(out), 1e-6)
        return [v * (k_ if i in big else 1) for i, v in enumerate(out)] if k_ > 1 else [v * k_ for v in out]
    base = sum(low.values())
    if base <= left:                     # the enlarged give up part of what they gained
        t_ = (left - base) / max(want - base, 1e-6)
        for i in big:
            out[i] = low[i] + (claim[i] - low[i]) * t_
        return out
    for i in big:                        # over-full even so: every slot gives way alike
        out[i] = low[i]
    k_ = total / max(sum(out), 1e-6)
    return [v * k_ for v in out]


def _c8_gaps(A, p, its, wts, ags, ag, w, h, y):
    """The gaps of a row where an arrow carries a caption: the caption lengthens its own arrow first. An arrow
    runs from drawing to drawing, so it is longer than the gap between the two slots by what the drawings leave
    free inside them; only what the caption still lacks is added to the gap."""
    K = A.K
    unit = (w - ag * (len(its) - 1)) / max(sum(wts), 1e-6)
    wd = _c7_widths(A, p, its, [unit * wt for wt in wts], h, y)
    lab = max(A._label_h(it, w_) for it, w_ in zip(its, wd))

    def drawn(it, w_):
        if it.get("assembly"):
            return min(w_ * .86, _c8_need(A, dict(it, label="", sub="")) * .86 / .9)
        if it.get("glyph") and not it.get("scene") and it.get("count", 1) <= 1:
            return A._gsize(it, w_ * .86, max(10 * K.k, h - lab) * .92)[0]
        return w_ * .86
    free = [(w_ - drawn(it, w_)) / 2 for it, w_ in zip(its, wd)]
    return [a_ if a_ <= ag else max(ag, a_ - free[i] - free[i + 1]) for i, a_ in enumerate(ags)]


def _c8_part_shape(A, q, x, cy, w, h, col):
    """One part of a complex with an outline of its own (the element protein_part's "shape", or any element it
    names with "glyph" and "pose"), in the box it was given, turned by its "angle"."""
    pose = dict(q.get("pose") or {})
    if q.get("shape"):
        pose["shape"] = q["shape"]
    if q.get("angle"):
        pose["rotate"] = q["angle"]
    name = (G.find(q.get("glyph") or "") or G.GLYPHS["protein_part"]).name
    return G.draw(A.doc, name, x + w / 2, cy, w, h, color=col, cls="sc-glyph", params=pose)


def _c8_shaped(q):
    """Whether a part of a complex has an outline of its own: a "shape" of protein_part, or any element."""
    return bool(q.get("shape") or q.get("glyph"))


def _c8_vary(c, k):
    """The size of the k-th (from 0) individual of one scene member against the member's own: its entry in
    "sizes", or scattered by "vary" (0.3: up to three tenths larger or smaller), else 1."""
    sizes = c.get("sizes") or []
    if sizes:
        return sizes[k % len(sizes)]
    if c.get("vary"):
        return 1 + c["vary"] * (((math.sin(k * 12.9898 + 4.1) * 43758.5453) % 1) * 2 - 1)
    return 1.0


def _c8_runs(svg, runs):
    """Pieces of a drawn text given attributes of their own (a colour, italics): each piece, where it stands
    whole in one line, is wrapped in a tspan. runs: [(piece, 'fill="#..."')]."""
    runs = [(esc(k_), a_) for k_, a_ in runs if k_]
    if not runs:
        return svg

    def paint(m):
        s = m.group(1)
        for k_, a_ in sorted(runs, key=lambda r_: -len(r_[0])):
            s = re.sub(r"(?<![\w\x00])" + re.escape(k_) + r"(?![\w\x00])",
                       lambda n_: "\x00" + str(runs.index((k_, a_))) + "\x00", s)
        return ">" + re.sub("\x00(\\d+)\x00",
                            lambda n_: f'<tspan {runs[int(n_.group(1))][1]}>{runs[int(n_.group(1))][0]}</tspan>',
                            s) + "<"
    return re.sub(r">([^<>]+)<", paint, svg)


def _c8_dock(q, w, h):
    """How far a shaped part of a complex sits into the part before it: a fifth of its width, or its "dock"."""
    return min(w, h) * (q["dock"] if q.get("dock") is not None else .2)


def _c8_part_widths(parts, ws, k, room, size, h):
    """The widths of a complex's parts where they must share less room than they ask for: each takes what its
    name needs at the largest type all the names can keep, and the same small margin (so the longest name is
    not the one set smallest); a part with an outline of its own stays wide enough to show it. With no room
    even for that, all narrow alike."""
    if k >= 1:
        return ws
    m1 = [max(measure(q["label"], 1, True), .01) for q in parts]
    for step in range(11):
        sz = size * (1 - .04 * step)
        base = [max(m_ * sz + size * .45, h * .72 if _c8_shaped(q) else 0) for m_, q in zip(m1, parts)]
        if sum(base) <= room:
            return [b_ + (room - sum(base)) / len(parts) for b_ in base]
    return [w_ * k for w_ in ws]


def _c8_long(gg, c):
    """A member's element made longer ("length": 2 is twice as long for its height): the same element, drawn in
    a longer box of the same area, so a rod becomes a long thin rod."""
    if not c.get("length") or abs(c["length"] - 1) < .01:
        return gg
    import dataclasses
    return dataclasses.replace(gg, w=gg.w * c["length"])


def _c8_flat(doc, flat, draw):
    """A drawing as its plain body ("flat": true): one flat fill under its outline, no highlight, and none of
    its small parts (of its shapes only the largest is kept)."""
    if not flat:
        return draw()
    was = doc.flat
    doc.flat = True
    try:
        svg = draw()
    finally:
        doc.flat = was
    m = re.match(r"(<g[^>]*>)(.*)(</g>)$", svg, re.S)
    if not m or "<g" in m.group(2):
        return svg
    shapes = re.findall(r"<(?:path|rect|ellipse|circle)\b[^>]*/>", m.group(2))
    sized = [(b[2] - b[0]) * (b[3] - b[1]) for s_ in shapes for b in (_c8_ink(s_) or [(0, 0, 0, 0)])[:1]]
    if not shapes:
        return svg
    return m.group(1) + shapes[sized.index(max(sized))] + m.group(3)


def _c8_thin_mark(A, mark, x, cy, h, col):
    """A plain thin arrow straight up or down, h tall, at x: a change named in a headline."""
    K, doc = A.K, A.doc
    y0, y1 = (cy + h / 2, cy - h / 2 + 1.5 * K.k) if mark == "up" else (cy - h / 2, cy + h / 2 - 1.5 * K.k)
    return (f'<path class="sc-mark sc-mark-thin" d="M{f(x)},{f(y0)} L{f(x)},{f(y1)}" '
            f'{doc.line_paint(col, K.line * 1.5)} marker-end="{doc.marker("arrow", col)}"/>')


def _c8_term_glyph(A, t, i, cx, cy, room, gh):
    """The small drawing under a term of a headline chain: its element gh tall (longer with "length", plain with
    "flat"), no wider than the term."""
    doc, st = A.doc, A.st
    gg = _c8_long(G.find(t["glyph"]) or G.GLYPHS["protein"], t)
    k = min(gh / gg.h, room / gg.w)
    col = A.ctx.color(f"headline-drawing-{i + 1}", t.get("color"), gg.role)
    pose = dict(t.get("pose") or {})
    if t.get("angle"):
        pose["rotate"] = t["angle"]
    return _c8_flat(doc, t.get("flat"), lambda: G.draw(
        doc, gg.name, cx, cy, gg.w * k, gg.h * k, color=col if st.fill != "none" else st.ink,
        eid=f"headline-drawing-{i + 1}", cls="sc-glyph sc-headline-drawing", params=pose or None))


def _c8_top_rule(A, p, x, y, w):
    """The heavy black rule along the top of a panel framed by it ("frame": "rule")."""
    K, st, doc = A.K, A.st, A.doc
    lw = max(3 * K.k, K.line * 4.5)
    doc.add("items", f'<path id="{esc(p["id"])}-rule" class="sc-el sc-panel-rule" data-kind="rule" '
                     f'd="M{f(x)},{f(y)} L{f(x + w)},{f(y)}" stroke="{st.ink}" stroke-width="{f(lw)}"/>')


def _c8_turned(x, y, dx, dy, deg):
    """The point (dx, dy) from (x, y), turned about it by deg degrees (as a member's drawing is turned)."""
    if not deg:
        return x + dx, y + dy
    a = math.radians(deg)
    return x + dx * math.cos(a) - dy * math.sin(a), y + dx * math.sin(a) + dy * math.cos(a)


def _c8_mark_spot(mx, my, nx, ny, sz, members, marks):
    """Where the mark of one dividing pair stands: at (mx, my) if no member lies under it and no other mark
    within three of its sizes, else at the other side of the pair's gap, else further out along the gap; None
    when none of these is free. Returns the place and the side it opens to."""
    for k_ in (0, 1, 1.8, 2.6):
        for sg in ((1,) if not k_ else (1, -1)):
            qx, qy = mx + nx * sz * 1.5 * k_ * sg, my + ny * sz * 1.5 * k_ * sg
            if any(math.hypot(qx - q[0], qy - q[1]) < q[2] + sz * .8 for q in members):
                continue
            if any(math.hypot(qx - a, qy - b) < sz * 3.2 for a, b in marks):
                continue
            return qx, qy, nx * sg, ny * sg
    return None


def _c8_tbar(doc, K, x, y, dx, dy, col):
    """The bar that ends an inhibiting arrow inside a scene, across its end at a size that reads."""
    d = math.hypot(dx, dy) or 1
    px, py = -dy / d * max(3.4 * K.k, K.line * 4), dx / d * max(3.4 * K.k, K.line * 4)
    return (f'<path class="sc-tbar" d="M{f(x - px)},{f(y - py)} L{f(x + px)},{f(y + py)}" '
            f'{doc.line_paint(col, K.line * 1.7)}/>')


def _c8_caption_room(A, p, its, wd):
    """The room a panel's one scene leaves under itself when it has no caption but the like scenes of the other
    panels have one: theirs, so that the same scene is drawn at the same size in every panel."""
    if len(its) != 1 or not its[0].get("scene") or its[0]["label"] or its[0]["sub"]:
        return 0.0
    like = [q["items"][0] for q in A.panels if q.get("id") != p.get("id") and len(q["items"]) == 1
            and q["items"][0].get("scene") and q["items"][0]["scene"]["frame"] == its[0]["scene"]["frame"]]
    return max([A._label_h(q, wd[0]) for q in like] + [0.0])


# ---- round 9: scenes (helpers; one block)
def _c9_note(doc, text):
    """Say something about the drawing in the result's notes."""
    doc.notes = getattr(doc, "notes", None) or []
    if text not in doc.notes:
        doc.notes.append(text)


def _c9_rim(K, lw):
    """The air between a round frame's outline and the receptor tips of a member set near it."""
    return lw * 1.5 + 2.2 * K.k


def _c9_scatter(n, room, ok, placed, s, rng):
    """Places for n members of a scene when the members given their own places leave no room on the even grid:
    the free ground between those, each new one as far as can be from the placed ones (x, y, radius) and from
    one another. ok(x, y, margin) says whether a point lies in the frame and off its words. Returns exactly n
    places and the size the members are drawn at (smaller where the ground is tight)."""
    x_, y_, w_, h_ = room
    step = max(min(w_, h_) / 26, 1e-3)
    grid = [(x_ + i * step, y_ + j * step) for j in range(1, int(h_ / step) + 1)
            for i in range(1, int(w_ / step) + 1)]
    cand = []
    for _ in range(10):
        cand = [q for q in grid if ok(q[0], q[1], s * .56)]
        if len(cand) >= n * 4:
            break
        s *= .86
    if len(cand) < n:                        # (no frame to speak of: the middle of the room, whatever lies there)
        cand = [q for q in grid if abs(q[0] - x_ - w_ / 2) < w_ * .3 and abs(q[1] - y_ - h_ / 2) < h_ * .3] or [
            (x_ + w_ / 2, y_ + h_ / 2)]
        cand = (cand * n)[:max(n, len(cand))]
    cand = [(qx + rng.uniform(-.25, .25) * step, qy + rng.uniform(-.25, .25) * step) for qx, qy in cand]
    got = []
    for _ in range(n):
        def air(q):
            return min([math.hypot(q[0] - o[0], q[1] - o[1]) - o[2] - s * .5 for o in placed]
                       + [math.hypot(q[0] - o[0], q[1] - o[1]) - s for o in got] + [1e9])
        k_ = max(range(len(cand)), key=lambda i: air(cand[i]))
        got.append(cand.pop(k_))
    near = min([math.hypot(a[0] - b[0], a[1] - b[1]) for i, a in enumerate(got) for b in got[i + 1:]] + [1e9])
    return got, max(min(s, near / 1.15), s * .3)


def _c9_pairs(pairs, same):
    """The pairs of dividing members to mark, nearest first. Members of one kind are paired so that every one
    has its partner and the pairs are as short as can be taken together (not the nearest two first, which
    leaves the last two far apart); up to ten members, beyond that the nearest first."""
    pairs = sorted(pairs, key=lambda q: q[0])
    mem = []
    for _d, a_, b_ in pairs:
        for q in (a_, b_):
            if not any(q is o for o in mem):
                mem.append(q)
    if not same or len(mem) < 4 or len(mem) > 10:
        return pairs
    d = {}
    for dist, a_, b_ in pairs:
        i, j = (next(k for k, o in enumerate(mem) if o is q) for q in (a_, b_))
        d[(min(i, j), max(i, j))] = dist

    def best(left):
        if len(left) < 2:
            return 0.0, []
        i, rest = left[0], left[1:]
        opts = []
        for j in rest:
            c_, m_ = best([k for k in rest if k != j])
            opts.append((c_ + d.get((i, j), 1e6), [(i, j)] + m_))
        if len(left) % 2:                    # (an odd one out: the one whose leaving shortens the rest most)
            opts.append(best(rest))
        return min(opts, key=lambda q: q[0])
    return sorted(((d[k], mem[k[0]], mem[k[1]]) for k in best(list(range(len(mem))))[1] if k in d),
                  key=lambda q: q[0])


def _c9_mark_spot(mx, my, nx, ny, sz, members, marks):
    """Where the mark of one dividing pair stands (see _c8_mark_spot); every pair gets its mark: when no place
    by the gap is free, the place near it that lies least on the members and farthest from the other marks."""
    spot = _c8_mark_spot(mx, my, nx, ny, sz, members, marks)
    if spot:
        return spot

    def cost(q):
        on_ = sum(max(0.0, o[2] + sz * .8 - math.hypot(q[0] - o[0], q[1] - o[1])) for o in members)
        by_ = sum(max(0.0, sz * 3.2 - math.hypot(q[0] - a, q[1] - b)) for a, b in marks)
        return on_ * 3 + by_ * 2 + math.hypot(q[0] - mx, q[1] - my) * .12
    ring = [(mx, my)] + [(mx + math.cos(a * math.pi / 6) * sz * r_, my + math.sin(a * math.pi / 6) * sz * r_)
                         for r_ in (1.2, 2.4, 3.6) for a in range(12)]
    qx, qy = min(ring, key=cost)
    return qx, qy, nx, ny


def _c9_frame_on(A, ctxp, src, z, spots):
    """What the zoom's frame is set on (see _f7_frame_on), never an empty place: when "on" names a member that
    is not drawn (no such member in the scene, or no such number), the notes say so and the frame is set on a
    member that is drawn: the one nearest the middle of the scene."""
    box = _f7_frame_on(A, ctxp, src, z, spots)
    on = str(z.get("on") or "").strip()
    it = next((q for q in ctxp["items"] if q["id"] == src), None)
    if not on or not it:
        return box
    if not it.get("scene"):
        _c9_note(A.doc, f"zoom.on: '{on}' names a member of a scene, and '{src}' is not a scene: "
                        "the frame is set on the whole drawing")
        return box
    drawn = {e: q for e, q in spots.items() if e.startswith(f"{src}-") and re.fullmatch(r"\d+-\d+", e[len(src) + 1:])}
    mid = (A.items[src]["cx"], A.items[src]["cy"])

    def frame(eid):
        if box.get("over") and drawn[eid] == (box["cx"], box["cy"]):
            return box
        side = min(A.items[src]["w"], A.items[src]["h"]) * (z.get("size") or .16)
        k_ = .3 if A.st.card != "tint" else .84
        return {"cx": drawn[eid][0], "cy": drawn[eid][1], "w": side / k_, "h": side / k_, "over": True}

    def nearest(eids):
        return min(eids, key=lambda e: math.dist(drawn[e], mid))
    name, _, num = on.lower().partition(":")
    num, cs = num.strip(), it["scene"]["contents"]
    # (members that share the name, or the element, are counted on from one to the next: "disc:3" of 2 + 2)
    cis = [i for i, c in enumerate(cs) if str(c.get("label") or "").lower() == name] or [
        i for i, c in enumerate(cs) if c["glyph"] == name or (G.find(name) or 0) is G.find(c["glyph"])]
    mine = [e for i in cis for e in sorted((e for e in drawn if e.startswith(f"{src}-{i + 1}-")),
                                           key=lambda e: int(e.rsplit("-", 1)[1]))]
    if mine and not num:
        return box if box.get("over") else frame(nearest(mine))
    if mine and num.isdigit() and 1 <= int(num) <= len(mine):
        return frame(mine[int(num) - 1])
    if mine:
        _c9_note(A.doc, f"zoom.on: '{on}' is not drawn ('{src}' draws {len(mine)} of them): the frame is set on the "
                        "one nearest the middle")
        return box if box.get("over") else frame(nearest(mine))
    if not drawn:
        _c9_note(A.doc, f"zoom.on: '{on}' is not drawn ('{src}' has no members): the frame is set on the whole "
                        "drawing")
        return box
    _c9_note(A.doc, f"zoom.on: '{on}' is not drawn in '{src}': the frame is set on the member nearest the middle")
    return frame(nearest(drawn))
