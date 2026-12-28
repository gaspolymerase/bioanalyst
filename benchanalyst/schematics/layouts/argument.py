"""A claim and its evidence: the figure of a Claude Conjectures page, as one argument in three steps.

Drawn as those figures draw it (docs/SCHEMATICS-DESIGN-STUDY.md, the Claude Conjectures section, measured on all 270):

    a   the claim as a picture. The known case comes first and the new case sits beside it, drawn with the same
        shapes in the same order, so the eye finds the one difference. What was seen is solid; what is proposed
        is dashed and pale; a key at the top right says so.
    b, c ...   one piece of evidence each, as a small bar chart: bars sideways with a full phrase for a name, the
        sample size and "control" in grey under the name, one axis with its unit, the value written beside a bar
        too short to see, what chance would give as a dashed bar.

Each panel's title is a sentence: the claim (with "may") over panel a, a plain finding over each chart. Colour is a
role in the argument, not a kind of molecule: the subject, the reference it is compared with, the control, and one
third thing. Type has one job per size (panel letter, panel title, case heading, label, note), and only the
panel letter is bold.

    claim     {title, stages [names of the steps the cases share], arrange "columns" | "rows",
               cases [{id, title, icon, role, note, frame, result, items [item | None]}]}  or  {title, figure}
    item      {id, glyph | "box", label, note, proposed, absent, unknown, mark, via, role, color, count}
    evidence  [{id, title, axis, max, bars [{id, label, n, note, value, segments, role, expected, range, text,
               glyph}]}]
    key       {seen, proposed} | False
"""

import math

from .. import glyphs as G
from .. import styles as S
from ..svg import esc, f, measure, wrap
from .abstract import MARKS, _mark_svg
from .common import Ctx, embed, seen_key

LETTERS = "abcdefgh"


class _K:
    """Type and spacing. The type is the style's own, in the ratios the Conjectures figures keep (their 21 / 19 /
    17 / 15 / 14 units are 1.4 / 1.27 / 1.13 / 1 / 0.93 of the label size); spacing follows the page width
    (141 mm, their 800 units at half scale, is g = 1)."""

    def __init__(self, st, W):
        self.g = g = max(.8, min(1.35, W / 400.0))
        self.lab = st.font_size
        self.note = max(min(st.small_size, st.font_size * .94), st.font_size * .86)
        self.head = st.font_size * 1.13
        self.title = st.font_size * 1.27
        self.letter = st.font_size * 1.4
        self.m = 10 * g                 # page margin
        self.line = st.line
        self.glyph = 1.25 * g           # how much larger than its catalogue size a glyph is drawn
        self.gmax = 34 * g              # and its greatest height
        self.bar = 11.5 * g             # the height of a bar


def layout(doc, spec, W):
    ctx = Ctx(doc, spec)
    A = _Argument(ctx, _K(doc.style, W), spec, W)
    A.draw()
    doc.h = A.bottom + A.K.m


class _Argument:
    def __init__(self, ctx, K, spec, W):
        self.ctx, self.K, self.spec, self.W = ctx, K, spec, W
        self.doc, self.st = ctx.doc, ctx.st
        self.claim = spec.get("claim") or {}
        self.cases = [c for c in self.claim.get("cases", []) if not ctx.hidden(c["id"])]
        self.evidence = [e for e in spec.get("evidence", []) if not ctx.hidden(e["id"])]
        self.edge = self.st.edge or self.st.ink
        self.bottom = 0

    # ------------------------------------------------------------------ the page
    def draw(self):
        K, doc, W = self.K, self.doc, self.W
        for key in ("frames", "rules", "arrows", "claim", "evidence", "labels", "key"):
            doc.layer(key)
        x0, x1 = K.m, W - K.m
        y = K.m
        key_w = 0
        key = self.spec.get("key")
        if key and self._any_proposed() and not self.ctx.hidden("seen-key"):
            svg, key_w = seen_key(doc, x1, y + K.letter * .5, K.note, (key["seen"], key["proposed"]))
            doc.add("key", svg)
            key_w += 10 * K.g
        y = self._panel_title(LETTERS[0], self.claim.get("title") or "", x0, y, x1 - x0 - key_w, "claim-title")
        y += 7 * K.g
        if self.claim.get("figure"):
            y += embed(doc, self.claim["figure"], x0, y, x1 - x0, "claim", layer="claim")
        elif self.cases:
            y = self._rows(x0, x1, y) if self.claim.get("arrange") == "rows" else self._columns(x0, x1, y)
        if self.evidence:
            y = self._evidence(x0, x1, y + 14 * K.g)
        self.bottom = y

    def _any_proposed(self):
        for c in self.cases:
            if c.get("frame") or any(it and (it["proposed"] or it["unknown"]) for it in c["items"]):
                return True
        if any(b["expected"] for e in self.evidence for b in e["bars"]):
            return True
        return bool(self.claim.get("figure")) and '"hypothesis": true' in _dump(self.claim["figure"])

    def _panel_title(self, letter, title, x, y, max_w, eid):
        """A bold panel letter and, beside it, the panel's title as a sentence. Returns the y under them."""
        K, doc = self.K, self.doc
        base = y + K.letter * .78
        letter = letter.upper() if doc.style.panel_case == "upper" else letter.lower()
        doc.add("labels", doc.text(x, base, letter, size=K.letter, weight="bold", anchor="start",
                                   baseline="alphabetic", cls="sc-label sc-panel-letter", eid=f"{eid}-letter"))
        tx = x + K.letter * 1.15
        title = self.ctx.label(eid, title)
        lines = wrap(title, max(40, max_w - K.letter * 1.15), K.title) if title else []
        if lines:
            doc.add("labels", f'<g id="{esc(eid)}" class="sc-el sc-panel-title" data-kind="title">'
                    + doc.text(tx, base, "\n".join(lines), size=K.title, anchor="start", baseline="alphabetic",
                               eid=f"{eid}-text", lh=1.2) + '</g>')
            doc.box(eid, tx, y, max(measure(ln, K.title) for ln in lines), len(lines) * K.title * 1.2,
                    kind="title", label=title)
        return y + max(K.letter, len(lines) * K.title * 1.2)

    # ------------------------------------------------------------------ colours
    def col(self, case, it):
        return self.ctx.color(it["id"], it.get("color"), it.get("role") or case["role"])

    def flat(self, color, dashed=False):
        """A data mark's paint: flat in every style (a bar is a number, not an object), outlined in the style's
        one outline colour; dashed and pale when it stands for what chance would give."""
        st, doc = self.st, self.doc
        if dashed:
            fill = doc.proposed_fill(color) if st.fill != "none" else "none"
            return (f'fill="{fill}" stroke="{doc.proposed_edge(color)}" '
                    f'stroke-width="{f(max(st.stroke, .5) * st.proposed_stroke)}" stroke-dasharray="{st.dash}"')
        if st.outline == "none" or st.stroke <= 0:
            return f'fill="{color}"'
        stroke = self.edge if (st.outline == "ink" or st.fill == "none") else S.darker(color, .38)
        return f'fill="{color}" stroke="{stroke}" stroke-width="{f(max(st.stroke, .5))}"'

    # ------------------------------------------------------------------ items
    def _measure(self, it, box_w):
        """How an item will be drawn in a cell box_w wide: its glyph size, its label lines and its height."""
        K = self.K
        lab = self.ctx.label(it["id"], it["label"])
        if it["glyph"] == "box":
            lines = wrap(lab, box_w * .86 - 8 * K.g, K.lab) if lab else [""]
            gw = min(box_w * .9, max(measure(ln, K.lab) for ln in lines) + 11 * K.g)
            gw = max(gw, 22 * K.g)
            gh = len(lines) * K.lab * 1.18 + 6.5 * K.g
            below = []
        else:
            g = G.find(it["glyph"]) or G.GLYPHS["protein"]
            s = max(K.glyph, 15 * K.g / max(g.w, g.h))      # a small thing (an ion, a metabolite) is still seen
            s = min(s, box_w * .72 / (g.w * (1 + .7 * (it["count"] - 1))), K.gmax / g.h)
            s *= self.ctx.scale(it["id"])
            gw, gh = g.w * s, g.h * s
            lines = []
            below = wrap(lab, box_w - 4, K.lab) if lab else []
        notes = wrap(it["note"], box_w - 4, K.note) if it["note"] else []
        text_h = len(below) * K.lab * 1.18 + len(notes) * K.note * 1.18
        return {"gw": gw, "gh": gh, "lines": lines, "below": below, "notes": notes, "lab": lab,
                "h": gh + (2.5 * K.g + text_h if text_h else 0), "span": gw * (1 + .7 * (it["count"] - 1))}

    def _item(self, case, it, m, cx, cy):
        """One item, its glyph (or box) centred at (cx, cy), its label and note under it. Returns its rectangle
        (left, top, right, bottom of the glyph; the bottom of its text)."""
        K, doc, st = self.K, self.doc, self.st
        cx, cy = self.ctx.at(it["id"], cx, cy)
        col = self.col(case, it)
        gw, gh = m["gw"], m["gh"]
        prop = it["proposed"]
        body = []
        left, right = cx - m["span"] / 2, cx + m["span"] / 2
        if it["absent"] or it["unknown"]:
            # looked for and not found: an empty box with a cross. Should be there but unknown: a dashed outline
            # with a question mark (Conjectures 273, 42)
            w_, h_ = max(gw, 20 * K.g), min(max(gh, 13 * K.g), 20 * K.g)
            left, right = cx - w_ / 2, cx + w_ / 2
            if it["unknown"]:
                body.append(f'<rect x="{f(left)}" y="{f(cy - h_ / 2)}" width="{f(w_)}" height="{f(h_)}" '
                            f'rx="{f(h_ / 2)}" fill="none" stroke="{st.muted}" '
                            f'stroke-width="{f(max(st.stroke, .5) * st.proposed_stroke)}" '
                            f'stroke-dasharray="{st.dash}"/>')
                body.append(doc.text(cx, cy, "?", size=K.head, color=st.muted))
            else:
                body.append(f'<rect x="{f(left)}" y="{f(cy - h_ / 2)}" width="{f(w_)}" height="{f(h_)}" '
                            f'rx="{f(min(st.radius, 3))}" fill="{st.bg}" stroke="{self.edge}" '
                            f'stroke-width="{f(max(st.stroke, .5))}"/>')
                r = h_ * .27
                xc = st.color("subject")
                body.append(f'<path d="M{f(cx - r)},{f(cy - r)} L{f(cx + r)},{f(cy + r)} M{f(cx + r)},{f(cy - r)} '
                            f'L{f(cx - r)},{f(cy + r)}" {doc.line_paint(xc, max(st.line * 2.4, 1.1))}/>')
            gh = h_
        elif it["glyph"] == "box":
            was = doc.proposed
            doc.proposed = prop
            paint = doc.paint(col, "linear")
            doc.proposed = was
            body.append(f'<rect x="{f(cx - gw / 2)}" y="{f(cy - gh / 2)}" width="{f(gw)}" height="{f(gh)}" '
                        f'rx="{f(min(max(st.radius, 1.5) * 1.6, gh / 2))}" {paint}/>')
            fill = doc.proposed_fill(col) if prop else col
            ink = st.ink if (st.fill == "none" or prop and st.key != "dark") else S.text_on(
                S.mix(col, st.bg, max(st.tint, .35)) if st.fill == "tint" else fill, st)
            if st.fill != "none" and prop and st.key == "dark":
                ink = st.ink
            body.append(doc.text(cx, cy, "\n".join(m["lines"]), size=K.lab, color=ink, italic=it["italic"],
                                 eid=f"lbl-{it['id']}"))
        else:
            for i in range(it["count"]):
                ox = (i - (it["count"] - 1) / 2) * gw * .7
                body.append(G.draw(doc, it["glyph"], cx + ox, cy, gw, gh, color=col, cls="sc-glyph", proposed=prop))
        if it["mark"] in MARKS:
            s_ = max(7 * K.g, min(11 * K.g, gh * .5))
            body.append(_mark_svg(doc, it["mark"], right + 4 * K.g, cy - gh / 2 + s_ * .3, s_,
                                  st.color(MARKS[it["mark"]][1]), anchor="start"))
        cls = "sc-el sc-item" + (" sc-proposed" if prop or it["unknown"] else "")
        doc.add("claim", f'<g id="{esc(it["id"])}" class="{cls}" data-kind="item" data-glyph="{esc(it["glyph"])}" '
                         f'data-label="{esc(m["lab"])}">{"".join(body)}</g>')
        doc.box(it["id"], left, cy - gh / 2, right - left, gh, kind="item", label=m["lab"], glyph=it["glyph"])
        ty = cy + gh / 2 + 2.5 * K.g
        if m["below"]:
            doc.add("labels", doc.text(cx, ty, "\n".join(m["below"]), size=K.lab, baseline="top", italic=it["italic"],
                                       eid=f"lbl-{it['id']}"))
            ty += len(m["below"]) * K.lab * 1.18
        if m["notes"]:
            doc.add("labels", doc.text(cx, ty, "\n".join(m["notes"]), size=K.note, baseline="top", color=st.muted,
                                       eid=f"note-{it['id']}"))
            ty += len(m["notes"]) * K.note * 1.18
        text_bottom = ty if (m["below"] or m["notes"]) else cy + gh / 2
        return {"l": left, "r": right, "t": cy - gh / 2, "b": cy + gh / 2, "tb": text_bottom, "cx": cx, "cy": cy}

    def _arrow(self, case, p0, p1, to_item, vertical):
        """A thin arrow from one item to the next: solid when the step was seen, dashed in the proposal's colour
        when the item it leads to is proposed; the words on it small and lower-case beside it."""
        K, doc, st = self.K, self.doc, self.st
        prop = to_item["proposed"] or to_item["unknown"]
        if prop:
            col = doc.proposed_edge(self.col(case, to_item))
            paint = doc.line_paint(col, st.line * st.proposed_stroke, st.dash)
        else:
            col = st.color("activate")
            paint = doc.line_paint(col, st.line)
        (xa, ya), (xb, yb) = p0, p1
        if math.hypot(xb - xa, yb - ya) < 5 * K.g:
            return
        aid = f"arrow-{to_item['id']}"
        body = (f'<path d="M{f(xa)},{f(ya)} L{f(xb)},{f(yb)}" {paint} '
                f'marker-end="{doc.marker("arrow", col)}"/>')
        if to_item["via"]:
            if vertical:
                body += doc.text(xa + 3.5 * K.g, (ya + yb) / 2, to_item["via"], size=K.note, anchor="start",
                                 color=st.muted, eid=f"{aid}-label")
            else:
                body += doc.text((xa + xb) / 2, ya - K.note * .75, to_item["via"], size=K.note, color=st.muted,
                                 eid=f"{aid}-label", max_w=max(30, abs(xb - xa) + 14 * K.g))
        doc.add("arrows", f'<g id="{esc(aid)}" class="sc-el sc-arrow{" sc-proposed" if prop else ""}" '
                          f'data-kind="arrow">{body}</g>')

    def _case_head(self, c, cx, y, max_w, align="middle"):
        """A case's heading: its icon (the organism or cell it is about, in the case's colour) and its title.
        Drawn centred on cx, or from cx rightwards with align 'start'. Returns the height used."""
        K, doc, st = self.K, self.doc, self.st
        title = self.ctx.label(c["id"], c["title"])
        iw = ih = 0
        if c["icon"]:
            g = G.find(c["icon"]) or G.GLYPHS["cell"]
            s = min(16 * K.g / g.h, 30 * K.g / g.w)
            iw, ih = g.w * s, g.h * s
        gap = 4 * K.g if iw and title else 0
        lines = wrap(title, max(30, max_w - iw - gap), K.head) if title else []
        tw = max((measure(ln, K.head) for ln in lines), default=0)
        th = len(lines) * K.head * 1.18
        h = max(ih, th)
        x = cx - (iw + gap + tw) / 2 if align == "middle" else cx
        body = []
        if iw:
            body.append(G.draw(doc, c["icon"], x + iw / 2, y + h / 2, iw, ih, color=st.color(c["role"]),
                               cls="sc-glyph"))
        if lines:
            body.append(doc.text(x + iw + gap, y + h / 2, "\n".join(lines), size=K.head, anchor="start",
                                 eid=f"lbl-{c['id']}"))
        note_h = 0
        if c.get("note"):
            nl = wrap(c["note"], max_w, K.note)
            body.append(doc.text(cx if align == "middle" else x, y + h + 1.5 * K.g, "\n".join(nl), size=K.note,
                                 baseline="top", color=st.muted, anchor=align, eid=f"note-{c['id']}"))
            note_h = 1.5 * K.g + len(nl) * K.note * 1.18
        doc.add("claim", f'<g id="{esc(c["id"])}" class="sc-el sc-case" data-kind="case" data-role="{c["role"]}" '
                         f'data-label="{esc(title)}">{"".join(body)}</g>')
        doc.box(c["id"], x, y, iw + gap + tw, h, kind="case", label=title)
        return h + note_h

    def _frame(self, c, x, y, w, h):
        """A dashed, pale box round what a case proposes as one thing, its name on its bottom edge."""
        K, doc, st = self.K, self.doc, self.st
        col = st.color(c["role"])
        fill = doc.proposed_fill(col) if st.fill != "none" else "none"
        fid = f"{c['id']}-frame"
        body = (f'<rect x="{f(x)}" y="{f(y)}" width="{f(w)}" height="{f(h)}" rx="{f(max(st.radius * 2, 3))}" '
                f'fill="{fill}" stroke="{doc.proposed_edge(col)}" '
                f'stroke-width="{f(max(st.stroke, .5) * st.proposed_stroke)}" stroke-dasharray="{st.dash}"/>')
        body += doc.text(x + w / 2, y + h - K.lab * .85, c["frame"], size=K.lab, eid=f"{fid}-label")
        doc.add("frames", f'<g id="{esc(fid)}" class="sc-el sc-frame sc-proposed" data-kind="frame">{body}</g>')
        doc.box(fid, x, y, w, h, kind="frame", label=c["frame"])

    # ------------------------------------------------------------------ cases side by side
    def _columns(self, x0, x1, y):
        """Cases as columns, the stages they share as rows named once at the left edge; thin rules between the
        cases; each case's steps joined top to bottom (Conjectures 42, 22)."""
        K, doc, st = self.K, self.doc, self.st
        cases, stages = self.cases, self.claim.get("stages") or []
        n = len(cases)
        rows = max([len(stages)] + [len(c["items"]) for c in cases])
        gut = 0
        if stages:
            gut = min((x1 - x0) * .2, max(measure(s_, K.lab) for s_ in stages) + 9 * K.g)
        cw = (x1 - x0 - gut) / n
        top = y
        hh = max(self._case_head(c, x0 + gut + cw * (i + .5), y, cw - 10 * K.g) for i, c in enumerate(cases))
        y += hh + 8 * K.g
        placed = [[None] * rows for _ in cases]
        for r in range(rows):
            ms = [(self._measure(c["items"][r], cw - 12 * K.g) if r < len(c["items"]) and c["items"][r]
                   and not self.ctx.hidden(c["items"][r]["id"]) else None) for c in cases]
            if not any(ms):
                continue
            gmax = max(m["gh"] for m in ms if m)
            row_h = max(m["h"] + (gmax - m["gh"]) / 2 for m in ms if m)
            cy = y + gmax / 2
            if r < len(stages) and stages[r]:
                doc.add("labels", doc.text(x0, cy, "\n".join(wrap(stages[r], gut - 4 * K.g, K.lab)), size=K.lab,
                                           anchor="start", color=st.muted, eid=f"stage-{r + 1}"))
            for i, (c, m) in enumerate(zip(cases, ms)):
                if m:
                    placed[i][r] = self._item(c, c["items"][r], m, x0 + gut + cw * (i + .5), cy)
            y += row_h + (15 * K.g if r < rows - 1 else 0)
        for i, c in enumerate(cases):
            self._chain(c, placed[i], vertical=True)
        res = [c for c in cases if c["result"]]
        if res:
            y += 6 * K.g
            lines = {c["id"]: wrap(self.ctx.label(f"{c['id']}-result", c["result"]), cw - 10 * K.g, K.lab)
                     for c in res}
            for i, c in enumerate(cases):
                if c["result"]:
                    doc.add("labels", doc.text(x0 + gut + cw * (i + .5), y, "\n".join(lines[c["id"]]), size=K.lab,
                                               baseline="top", eid=f"{c['id']}-result"))
            y += max(len(v) for v in lines.values()) * K.lab * 1.18
        for i, c in enumerate(cases):
            if c.get("frame"):
                ps = [p for p in placed[i] if p]
                if ps:
                    ft = min(p["t"] for p in ps) - 5 * K.g
                    fb = max(p["tb"] for p in ps) + K.lab * 1.9
                    self._frame(c, x0 + gut + cw * i + 5 * K.g, ft, cw - 10 * K.g, fb - ft)
                    y = max(y, fb)
        for i in range(1, n):
            xr = x0 + gut + cw * i
            doc.add("rules", f'<path class="sc-rule" d="M{f(xr)},{f(top)} L{f(xr)},{f(y)}" '
                             f'{doc.line_paint(st.rule, max(st.line, .5))}/>')
        return y

    # ------------------------------------------------------------------ cases stacked
    def _rows(self, x0, x1, y):
        """Cases as bands, each named at its left with its icon, the stages they share as columns named once
        along the top; each case's steps joined left to right (Conjectures 273, 152)."""
        K, doc, st = self.K, self.doc, self.st
        cases, stages = self.cases, self.claim.get("stages") or []
        cols = max([len(stages)] + [len(c["items"]) for c in cases])
        lw = min((x1 - x0) * .26, max(max((measure(w_, K.head) for w_ in c["title"].split()), default=0)
                                      for c in cases) + 34 * K.g)
        lw = max(lw, 44 * K.g)
        res = [c for c in cases if c["result"]]
        rw = min((x1 - x0) * .2, max(measure(c["result"], K.lab) for c in res) + 8 * K.g) if res else 0
        cw = (x1 - x0 - lw - rw) / max(cols, 1)
        if any(stages):
            for j, s_ in enumerate(stages):
                if s_:
                    doc.add("labels", doc.text(x0 + lw + cw * (j + .5), y + K.lab * .5, s_, size=K.lab,
                                               color=st.muted, eid=f"stage-{j + 1}"))
            y += K.lab * 1.2 + 6 * K.g
        for c in cases:
            ms = [(self._measure(it, cw - 14 * K.g) if it and not self.ctx.hidden(it["id"]) else None)
                  for it in c["items"]] + [None] * (cols - len(c["items"]))
            pad = 7 * K.g if c.get("frame") else 0
            top = y
            y += pad
            gmax = max([m["gh"] for m in ms if m] or [14 * K.g])
            cy = y + max(gmax, self._case_head_left(c, x0, 0, lw - 8 * K.g, measure_only=True)) / 2
            head_h = self._case_head_left(c, x0, cy, lw - 8 * K.g)
            placed = [None] * cols
            for j, m in enumerate(ms):
                if m:
                    placed[j] = self._item(c, c["items"][j], m, x0 + lw + cw * (j + .5), cy)
            self._chain(c, placed, vertical=False)
            row_bottom = max([p["tb"] for p in placed if p] + [cy + gmax / 2])
            if c["result"]:
                doc.add("labels", doc.text(x1 - rw + 6 * K.g, cy, "\n".join(
                    wrap(self.ctx.label(f"{c['id']}-result", c["result"]), rw - 6 * K.g, K.lab)), size=K.lab,
                    anchor="start", eid=f"{c['id']}-result"))
            if c.get("frame"):
                ps = [p for p in placed if p]
                fb = row_bottom + K.lab * 1.9
                if ps:
                    fl = min(p["l"] for p in ps) - 10 * K.g
                    fr = max(p["r"] for p in ps) + 10 * K.g
                    self._frame(c, fl, top, fr - fl, fb - top)
                row_bottom = fb
            y = max(row_bottom, cy + head_h / 2) + 12 * K.g
        return y - 12 * K.g

    def _case_head_left(self, c, x, cy, max_w, measure_only=False):
        """A band's name at its left edge: the icon over the title, both from the margin."""
        K, doc, st = self.K, self.doc, self.st
        title = self.ctx.label(c["id"], c["title"])
        lines = wrap(title, max_w, K.head) if title else []
        th = len(lines) * K.head * 1.18
        iw = ih = 0
        if c["icon"]:
            g = G.find(c["icon"]) or G.GLYPHS["cell"]
            s = min(18 * K.g / g.h, min(max_w, 38 * K.g) / g.w)
            iw, ih = g.w * s, g.h * s
        h = ih + (2 * K.g if ih and th else 0) + th
        y = cy - h / 2
        if measure_only:
            return h + (1 * K.g + len(wrap(c["note"], max_w, K.note)) * K.note * 1.18 if c.get("note") else 0)
        body = []
        if iw:
            body.append(G.draw(doc, c["icon"], x + iw / 2, y + ih / 2, iw, ih, color=st.color(c["role"]),
                               cls="sc-glyph"))
        if lines:
            body.append(doc.text(x, y + h - th, "\n".join(lines), size=K.head, anchor="start", baseline="top",
                                 eid=f"lbl-{c['id']}"))
        if c.get("note"):
            nl = wrap(c["note"], max_w, K.note)
            body.append(doc.text(x, y + h + 1 * K.g, "\n".join(nl), size=K.note, anchor="start", baseline="top",
                                 color=st.muted, eid=f"note-{c['id']}"))
            h += 1 * K.g + len(nl) * K.note * 1.18
        doc.add("claim", f'<g id="{esc(c["id"])}" class="sc-el sc-case" data-kind="case" data-role="{c["role"]}" '
                         f'data-label="{esc(title)}">{"".join(body)}</g>')
        doc.box(c["id"], x, y, max(iw, max((measure(ln, K.head) for ln in lines), default=0)), h, kind="case",
                label=title)
        return h

    def _chain(self, c, placed, vertical):
        """Arrows joining a case's items in order, skipping the stages it has nothing at."""
        if c["arrows"] == "none":
            return
        K = self.K
        items = [(c["items"][j], p) for j, p in enumerate(placed) if p]
        for (ia, a), (ib, b) in zip(items, items[1:]):
            if vertical:
                self._arrow(c, (a["cx"], a["tb"] + 2 * K.g), (b["cx"], b["t"] - 2.5 * K.g), ib, True)
            else:
                self._arrow(c, (a["r"] + 3 * K.g, a["cy"]), (b["l"] - 3.5 * K.g, b["cy"]), ib, False)

    # ------------------------------------------------------------------ evidence
    def _evidence(self, x0, x1, y):
        """The evidence panels side by side: a letter and a plain finding over each, then its chart."""
        K = self.K
        n = len(self.evidence)
        gap = 16 * K.g
        pw = (x1 - x0 - gap * (n - 1)) / n
        bottoms = []
        tops = []
        for i, e in enumerate(self.evidence):
            tops.append(self._panel_title(LETTERS[(i + 1) % len(LETTERS)], e["title"], x0 + i * (pw + gap), y, pw,
                                          f"{e['id']}-title"))
        ty = max(tops) + 6 * K.g
        for i, e in enumerate(self.evidence):
            bottoms.append(self._chart(e, x0 + i * (pw + gap), ty, pw))
        return max(bottoms)

    def _chart(self, e, x, y, w):
        """Bars sideways: each bar's name a full phrase at its left with the sample size and 'control' in grey
        under it; the bar in its role's colour; one axis with a few ticks and its unit under it."""
        K, doc, st, ctx = self.K, self.doc, self.st, self.ctx
        bars = [b for b in e["bars"] if not ctx.hidden(b["id"])]
        if not bars:
            return y
        icon = 11 * K.g if any(b["glyph"] for b in bars) else 0
        lab_max = w * .46 - icon
        rows = []
        for b in bars:
            lines = wrap(ctx.label(b["id"], b["label"]), lab_max, K.lab) if b["label"] else []
            sub = ", ".join(x_ for x_ in (b["note"], b["n"]) if x_)
            if sub and measure(sub, K.note) > lab_max:      # too long for one line: the note, then the sample size
                subs = [ln for x_ in (b["note"], b["n"]) if x_ for ln in wrap(x_, lab_max, K.note)]
            else:
                subs = [sub] if sub else []
            tw = max([measure(ln, K.lab) for ln in lines] + [measure(ln, K.note) for ln in subs] + [0])
            rows.append({"b": b, "lines": lines, "subs": subs, "tw": tw,
                         "h": len(lines) * K.lab * 1.14 + len(subs) * K.note * 1.14})
        lw = max(r["tw"] for r in rows) + icon + (3 * K.g if icon else 0) + 5 * K.g
        row_h = max(K.bar + 6 * K.g, max(r["h"] for r in rows) + 4.5 * K.g)
        hi_v = max(max(b["value"], (b["range"] or [0, 0])[1]) for b in bars)
        lo_v = min(0.0, min(min(b["value"], (b["range"] or [0, 0])[0]) for b in bars))
        lo, hi, ticks = _axis(lo_v, max(hi_v, e["max"] or 0) if e["max"] else hi_v, fixed_hi=e["max"])
        ax0 = x + lw
        ax1 = x + w - 3 * K.g
        # the words beside a bar must stay inside the panel: shorten the axis until they do
        texts = {}
        for b in bars:
            end = max(b["value"], (b["range"] or [0, 0])[1])
            t = b["text"]
            if not t and (end - lo) / (hi - lo) < .012:
                t = _fmt(b["value"])            # a bar too short to see has its value written beside it
            if t:
                texts[b["id"]] = (t, end)
                fr = (end - lo) / (hi - lo)
                need = measure(t, K.note) + 4.5 * K.g
                if fr > .02:
                    ax1 = min(ax1, ax0 + (x + w - need - ax0) / fr)
        ax1 = max(ax1, ax0 + 30 * K.g)

        def X(v):
            return ax0 + (v - lo) / (hi - lo) * (ax1 - ax0)
        top = y
        out_axis = []
        cy = y + row_h / 2
        for r in rows:
            b = r["b"]
            col = ctx.color(b["id"], b.get("color"), b["role"])
            body = []
            xa, xb = sorted((X(0), X(b["value"])))
            by = cy - K.bar / 2
            if b["segments"]:
                v0 = 0.0
                for sg in b["segments"]:
                    c2 = S.resolve_color(sg.get("color"), st, sg["role"])
                    sa, sb = X(v0), X(v0 + sg["value"])
                    body.append(f'<rect x="{f(sa)}" y="{f(by)}" width="{f(max(sb - sa, 0))}" height="{f(K.bar)}" '
                                f'{self.flat(c2)}/>')
                    v0 += sg["value"]
            else:
                body.append(f'<rect x="{f(xa)}" y="{f(by)}" width="{f(max(xb - xa, 0))}" height="{f(K.bar)}" '
                            f'{self.flat(col, dashed=b["expected"])}/>')
            if b["range"]:
                ra, rb = X(b["range"][0]), X(b["range"][1])
                cap = K.bar * .22
                body.append(f'<path d="M{f(ra)},{f(cy)} L{f(rb)},{f(cy)} M{f(ra)},{f(cy - cap)} L{f(ra)},{f(cy + cap)} '
                            f'M{f(rb)},{f(cy - cap)} L{f(rb)},{f(cy + cap)}" {doc.line_paint(self.edge, st.line)}/>')
            if b["id"] in texts:
                t, end = texts[b["id"]]
                body.append(doc.text(X(end) + 3 * K.g, cy, t, size=K.note, anchor="start", color=st.muted,
                                     eid=f"{b['id']}-value"))
            cls = "sc-el sc-bar" + (" sc-proposed" if b["expected"] else "")
            doc.add("evidence", f'<g id="{esc(b["id"])}" class="{cls}" data-kind="bar" data-role="{b["role"]}" '
                                f'data-value="{f(b["value"])}" data-label="{esc(b["label"])}">{"".join(body)}</g>')
            doc.box(b["id"], xa, by, max(xb - xa, 2), K.bar, kind="bar", label=b["label"])
            # the name, right-aligned against the axis
            ty = cy - r["h"] / 2
            lx = ax0 - 5 * K.g
            if r["lines"]:
                doc.add("labels", doc.text(lx, ty, "\n".join(r["lines"]), size=K.lab, anchor="end", baseline="top",
                                           lh=1.14, italic=b["italic"], eid=f"lbl-{b['id']}"))
                ty += len(r["lines"]) * K.lab * 1.14
            if r["subs"]:
                doc.add("labels", doc.text(lx, ty, "\n".join(r["subs"]), size=K.note, anchor="end", baseline="top",
                                           lh=1.14, color=st.muted, eid=f"sub-{b['id']}"))
            if b["glyph"]:
                g = G.find(b["glyph"]) or G.GLYPHS["protein"]
                s = min(icon / g.w, icon / g.h)
                doc.add("evidence", G.draw(doc, g.name, ax0 - lw + icon / 2, cy, g.w * s, g.h * s,
                                           color=col, cls="sc-glyph", proposed=b["expected"]))
            cy += row_h
        bottom = top + row_h * len(rows)
        ax_col = self.edge
        out_axis.append(f'<path d="M{f(X(0))},{f(top)} L{f(X(0))},{f(bottom)} M{f(ax0)},{f(bottom)} '
                        f'L{f(ax1)},{f(bottom)}" {doc.line_paint(ax_col, st.line)}/>')
        tick = 2.6 * K.g
        for v in ticks:
            out_axis.append(f'<path d="M{f(X(v))},{f(bottom)} L{f(X(v))},{f(bottom + tick)}" '
                            f'{doc.line_paint(ax_col, st.line)}/>')
            out_axis.append(doc.text(X(v), bottom + tick + 1.5 * K.g, _fmt(v), size=K.note, baseline="top",
                                     color=st.muted))
        yb = bottom + tick + 1.5 * K.g + K.note * 1.15
        doc.add("evidence", f'<g id="{esc(e["id"])}" class="sc-el sc-chart" data-kind="chart">'
                            f'{"".join(out_axis)}</g>')
        doc.box(e["id"], ax0, top, ax1 - ax0, bottom - top, kind="chart", label=e["title"])
        if e["axis"]:
            axis = ctx.label(f"{e['id']}-axis", e["axis"])
            lines = wrap(axis, w * .72, K.lab)
            mid = min(max((ax0 + ax1) / 2, x + max(measure(ln, K.lab) for ln in lines) / 2),
                      x + w - max(measure(ln, K.lab) for ln in lines) / 2)
            doc.add("labels", doc.text(mid, yb + 2 * K.g, "\n".join(lines), size=K.lab, baseline="top",
                                       eid=f"{e['id']}-axis"))
            yb += 2 * K.g + len(lines) * K.lab * 1.18
        return yb


# ------------------------------------------------------------------ numbers
def _axis(lo, hi, fixed_hi=None):
    """A round axis for [lo, hi]: (lo, hi, ticks) with three to six ticks on 1, 2, 2.5 or 5 times a power of ten."""
    if hi <= lo:
        hi = lo + 1
    span = hi - lo
    raw = span / 4
    mag = 10 ** math.floor(math.log10(raw))
    step = next(s_ * mag for s_ in (1, 2, 2.5, 5, 10) if s_ * mag >= raw * .999)
    a = math.floor(lo / step + 1e-9) * step
    b = fixed_hi if fixed_hi else math.ceil(hi / step - 1e-9) * step
    ticks = []
    v = a
    while v <= b + step * 1e-6:
        ticks.append(round(v, 10))
        v += step
    return a, b, ticks


def _fmt(v):
    """A number as a figure writes it: 1,270 and 0.2, never 1270.0."""
    if abs(v - round(v)) < 1e-9:
        return f"{int(round(v)):,}"
    s_ = f"{v:,.2f}".rstrip("0").rstrip(".")
    return s_


def _dump(o):
    import json
    return json.dumps(o).lower()
