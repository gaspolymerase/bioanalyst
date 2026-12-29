"""Concept figures: a claim, a graphical abstract or a study overview as stages left to right, each a card with a
coloured header, an icon and a caption, joined by straight or right-angled arrows that carry their label in a
small box.

Drawn as the corpus draws them (docs/SCHEMATICS-DESIGN-STUDY.md, the concept section): tinted cards with header
tabs (Cell Genom PMC11602711 and siblings), an icon row with captions and boxed step labels on the connectors
(Nature PMC11602711), a split as a spine with branches (a bus) rather than a fan of curves, stage bands as dashed
frames with a header tab (Nat Commun PMC11701134), a hypothesised step dashed with a question mark, and the
conclusion in one band under the chain.

    stages      [{id, title, glyph | glyphs, caption, items, color, hypothesis}]
    links       [{from, to, label, type, hypothesis}], a plain chain in stage order when left out
    phases      [{title, stages: [ids], color}]: a dashed frame round consecutive columns, its title in a tab
    conclusion  the take-home line
"""

import math
import re

from .. import glyphs as G
from .. import styles as S
from ..spec import RELATIONS
from ..svg import esc, f, measure, wrap
from .common import MARGIN, Ctx, fit_glyph, ortho_route, poly_path

STAGE_ROLES = ("accent_2", "accent", "kinase", "enzyme", "ligand", "tf", "receptor", "mitochondrion")


def _ranks(stages, links):
    ids = [s["id"] for s in stages]
    out = {i: [] for i in ids}
    for l_ in links:
        if l_["from"] in out and l_["to"] in out and l_["from"] != l_["to"]:
            out[l_["from"]].append(l_["to"])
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


def layout(doc, spec, W):
    ctx = Ctx(doc, spec)
    st = doc.style
    k = max(.85, min(1.5, W / 480))
    if spec.get("arrangement") == "cycle" and len([s for s in spec["stages"] if not ctx.hidden(s["id"])]) >= 2:
        return _cycle(ctx, spec, W, k)
    stages = [s for s in spec["stages"] if not ctx.hidden(s["id"])]
    sid = {s["id"]: s for s in stages}
    links = [l_ for l_ in spec["links"] if l_["from"] in sid and l_["to"] in sid and not ctx.hidden(l_["id"])]
    rank, _back = _ranks(stages, links)
    R = max(rank.values(), default=0) + 1
    cols = [[s["id"] for s in stages if rank[s["id"]] == r] for r in range(R)]
    y0 = MARGIN + (st.title_size * 2 if spec.get("show_title") and spec.get("title") else 0)
    phases = [p for p in spec.get("phases", []) if any(i in sid for i in p["stages"])]
    if phases:
        y0 += st.small_size * 1.9 + 6                     # room for the phase tabs

    # the room between columns holds the widest label on a link across it
    gap_need = [22 * k] * max(R - 1, 0)
    for l_ in links:
        a, b = rank[l_["from"]], rank[l_["to"]]
        lab = ctx.label(l_["id"], l_["label"])
        if b == a + 1 and lab:
            gap_need[a] = max(gap_need[a], min(measure(lab, st.small_size), 80 * k) + 30 * k)
    # how many columns fit in a row: cards no narrower than 64k; past that the chain wraps
    inset = 7 * k if phases else 0                       # the phase frames stay inside the page
    avail = W - 2 * MARGIN - 2 * inset
    per_row = R
    while per_row > 1:
        gaps = sum(sorted(gap_need, reverse=True)[:per_row - 1])
        if (avail - gaps) / per_row >= 64 * k:
            break
        per_row -= 1
    rows = [list(range(r, min(R, r + per_row))) for r in range(0, R, per_row)]
    gaps_row = max(sum(gap_need[c] for c in row[:-1]) for row in rows) if R > 1 else 0
    cw = min(150 * k, (avail - gaps_row) / per_row)
    pad = 6 * k
    head_fs = st.font_size
    ib = 30 * k                                            # one icon size for every card

    head_h = max([len(wrap(ctx.label(s["id"], s["title"]), cw - 2 * pad, head_fs, True)) * head_fs * 1.2 + 8
                  for s in stages if s["title"]] + [0])

    def card_h(s):
        h = head_h if s["title"] else 0
        if s["glyphs"]:
            h += ib + 8
        if s.get("pictogram"):
            h += _picto_fit(s["pictogram"], cw - 2 * pad, ib, st)[4] + 4
        if s.get("stat"):
            h += _stat_h(s["stat"], st)
        if s["caption"]:
            h += len(wrap(s["caption"], cw - 2 * pad, st.small_size)) * st.small_size * 1.25 + 4
        for it in s["items"]:
            h += len(wrap(it, cw - 2 * pad - 8, st.small_size)) * st.small_size * 1.25 + 1
        return h + pad + (4 if s["items"] else 0)

    heights = {s["id"]: card_h(s) for s in stages}
    if all(len(c) == 1 for c in cols):                    # a chain: every card one height
        hm = max(heights.values(), default=0)
        heights = {i: hm for i in heights}
    vgap = 12 * k
    # a link back along the chain runs under its row: room for one lane per such link, and its label
    backs = [l_ for l_ in links if rank[l_["to"]] <= rank[l_["from"]]]
    back_room = (len(backs) * (st.small_size * 1.6 + 8 * k) + 4 * k) if backs else 0
    # place: each row's columns left to right, stages of a column stacked and centred on the row's middle
    pos = {}
    y = y0
    row_of = {}
    for ri, row in enumerate(rows):
        col_h = [sum(heights[i] for i in cols[c]) + vgap * (len(cols[c]) - 1) for c in row]
        rh = max(col_h)
        used = cw * len(row) + sum(gap_need[c] for c in row[:-1])
        x = MARGIN + inset + ((avail - used) / 2 if len(rows) == 1 else (avail - (cw * per_row + gaps_row)) / 2)
        for c, ch in zip(row, col_h):
            yy = y + (rh - ch) / 2
            for i in cols[c]:
                pos[i] = {"x": x, "y": yy, "w": cw, "h": heights[i]}
                yy += heights[i] + vgap
                row_of[i] = ri
            x += cw + (gap_need[c] if c < R - 1 else 0)
        row_backs = [l_ for l_ in backs if row_of.get(l_["from"]) == ri and row_of.get(l_["to"]) == ri]
        y += rh + (len(row_backs) * (st.small_size * 1.6 + 8 * k) + 4 * k if row_backs else 0)
        y += 34 * k if ri < len(rows) - 1 else 0
    bottom = y + (6 * k if phases else 0)
    del back_room
    for i, p in pos.items():
        p["x"], p["y"] = ctx.at(i, p["x"], p["y"])
    doc.moved.update(pos)

    # phases: a dashed frame round their cards, the title in a tab on its top edge
    for pi, ph in enumerate(phases):
        mem = [pos[i] for i in ph["stages"] if i in pos]
        if not mem:
            continue
        col = ctx.color(ph["id"], ph.get("color"), "neutral")
        x_0 = min(p["x"] for p in mem) - 5 * k
        x_1 = max(p["x"] + p["w"] for p in mem) + 5 * k
        y_0 = min(p["y"] for p in mem) - 6 * k
        y_1 = max(p["y"] + p["h"] for p in mem) + 5 * k
        edge = S.mix(col, st.bg, .25) if st.fill != "none" else st.muted
        lbl = ctx.label(ph["id"], ph["title"])
        tw = measure(lbl, st.small_size, True) + 12
        th = st.small_size * 1.6
        bare = st.card != "tint"
        body = (f'<rect x="{f(x_0)}" y="{f(y_0)}" width="{f(x_1 - x_0)}" height="{f(y_1 - y_0)}" rx="{f(st.radius * 2)}" '
                f'fill="{S.mix(col, st.bg, .94) if st.fill != "none" and not bare else "none"}" '
                f'stroke="{edge if not bare else st.muted}" '
                f'stroke-width="{f(max(.5, st.stroke))}" stroke-dasharray="3 2"/>')
        if lbl and bare:       # the phase named in plain type over a gap in its frame
            body += (f'<rect x="{f(x_0 + 6)}" y="{f(y_0 - th / 2)}" width="{f(tw)}" height="{f(th)}" fill="{st.bg}"/>'
                     + doc.text(x_0 + 6 + tw / 2, y_0, lbl, size=st.small_size,
                                weight="bold" if st.card == "outline" else None, color=st.ink,
                                eid=f"lbl-{ph['id']}"))
        elif lbl:
            body += (f'<rect x="{f(x_0 + 6)}" y="{f(y_0 - th / 2)}" width="{f(tw)}" height="{f(th)}" rx="{f(th / 2)}" '
                     f'fill="{edge if st.fill != "none" else st.bg}" stroke="{edge}" stroke-width="{f(max(.4, st.stroke * .8))}"/>'
                     + doc.text(x_0 + 6 + tw / 2, y_0, lbl, size=st.small_size, weight="bold",
                                color=S.text_on(edge, st) if st.fill != "none" else st.ink, eid=f"lbl-{ph['id']}"))
        doc.add("phases", f'<g id="{esc(ph["id"])}" class="sc-el sc-phase" data-kind="phase" data-label="{esc(lbl)}">{body}</g>')
        doc.box(ph["id"], x_0, y_0, x_1 - x_0, y_1 - y_0, kind="phase", label=lbl)

    # links
    doc.layer("links")
    out_of, into = {}, {}
    for l_ in links:
        out_of.setdefault(l_["from"], []).append(l_)
        into.setdefault(l_["to"], []).append(l_)
    done = set()
    drawn = []
    avoid = [(p["x"], p["y"], p["x"] + p["w"], p["y"] + p["h"]) for p in pos.values()]

    def lane_x(a, b):
        """The middle of the gap after a's column."""
        return pos[a]["x"] + cw + (pos[b]["x"] - pos[a]["x"] - cw) / 2 if pos[b]["x"] > pos[a]["x"] + cw else None

    def mid_y(i):
        p = pos[i]
        drawn = sid[i]["glyphs"] or sid[i].get("pictogram") or sid[i].get("stat")
        return p["y"] + min(p["h"] / 2, head_h + (ib / 2 + 4 if drawn else 0) + 2)

    def paint(l_):
        line, head, _ = RELATIONS.get(l_["type"], ("solid", "arrow", ""))
        col = st.color("inhibit") if head == "tbar" and st.key != "line" else st.color("activate")
        if l_.get("color"):
            col = S.resolve_color(l_["color"], st, "activate")
        dash = st.dash if (line == "dashed" or l_["hypothesis"] or l_.get("dashed")) else None
        return col, head, dash

    def draw(l_, pts, lab_at=None):
        col, head, dash = paint(l_)
        m = "" if head == "none" else f' marker-end="{doc.marker(head, col)}"'
        body = f'<path d="{poly_path(pts, max(2.5, st.radius))}" {doc.line_paint(col, st.line * 1.15, dash)}{m}/>'
        lab = ctx.label(l_["id"], l_["label"])
        if lab_at is None:              # the middle of the longest horizontal run (else of the longest run)
            segs = list(zip(pts, pts[1:]))
            horiz = [sg for sg in segs if abs(sg[1][1] - sg[0][1]) < .5] or segs
            p_, q = max(horiz, key=lambda sg: abs(sg[1][0] - sg[0][0]) + abs(sg[1][1] - sg[0][1]))
            lab_at = ((p_[0] + q[0]) / 2, (p_[1] + q[1]) / 2)
        if l_["hypothesis"]:
            body += G.draw(doc, "question", lab_at[0], lab_at[1] + (0 if not lab else -st.small_size * 1.25), 8, 8,
                           color=st.color("accent"), cls="sc-glyph")
        if lab and st.card != "tint":     # a bare label over the line (Nature, Science: no pill)
            lines = wrap(lab, 80 * k, st.small_size)
            th = len(lines) * st.small_size * 1.2
            body += doc.text(lab_at[0], lab_at[1] - th / 2 - 2.5, "\n".join(lines), size=st.small_size,
                             color=st.ink, eid=f"lbl-{l_['id']}", halo=st.bg)
        elif lab:
            lines = wrap(lab, 80 * k, st.small_size)
            tw = max(measure(t, st.small_size) for t in lines) + 8
            th = len(lines) * st.small_size * 1.2 + 4
            body += (f'<rect x="{f(lab_at[0] - tw / 2)}" y="{f(lab_at[1] - th / 2)}" width="{f(tw)}" height="{f(th)}" '
                     f'rx="{f(min(3, th / 2))}" fill="{st.bg}" stroke="{S.mix(col, st.bg, .45)}" '
                     f'stroke-width="{f(max(.4, st.stroke * .8))}"/>'
                     + doc.text(lab_at[0], lab_at[1], "\n".join(lines), size=st.small_size, color=st.ink,
                                eid=f"lbl-{l_['id']}"))
        doc.add("links", f'<g id="{esc(l_["id"])}" class="sc-el sc-relation" data-kind="link" data-type="{l_["type"]}" '
                         f'data-from="{esc(l_["from"])}" data-to="{esc(l_["to"])}">{body}</g>')
        drawn.extend(zip(pts, pts[1:]))

    hp = 3.0
    # one stage into several in the next column (or several into one): a spine with branches
    for a, ls in out_of.items():
        nxt = [l_ for l_ in ls if rank[l_["to"]] == rank[a] + 1 and row_of[l_["to"]] == row_of[a] and l_["to"] in pos]
        if len(nxt) < 2:
            continue
        sx = pos[a]["x"] + cw + 9 * k              # the spine close to the source: the branches hold the labels
        y_a = mid_y(a)
        x_a = pos[a]["x"] + cw + 1.5
        for l_ in nxt:
            yb = mid_y(l_["to"])
            pts = [(x_a, y_a), (sx, y_a), (sx, yb), (pos[l_["to"]]["x"] - hp, yb)]
            lab_x = (sx + pos[l_["to"]]["x"] - hp) / 2
            draw(l_, pts, (lab_x, yb) if ctx.label(l_["id"], l_["label"]) else None)
            done.add(l_["id"])
    for b, ls in into.items():
        prv = [l_ for l_ in ls if l_["id"] not in done and rank[l_["from"]] == rank[b] - 1
               and row_of[l_["from"]] == row_of[b]]
        if len(prv) < 2:
            continue
        sx = lane_x(prv[0]["from"], b) or pos[b]["x"] - 10
        y_b = mid_y(b)
        for j, l_ in enumerate(prv):
            ya = mid_y(l_["from"])
            last = j == len(prv) - 1
            pts = [(pos[l_["from"]]["x"] + cw + 1.5, ya), (sx, ya), (sx, y_b)]
            if last:
                pts.append((pos[b]["x"] - hp, y_b))
            col, _head, dash = paint(l_)
            if not last:      # the other branches join the spine without a head
                doc.add("links", f'<g id="{esc(l_["id"])}" class="sc-el sc-relation" data-kind="link" '
                                 f'data-from="{esc(l_["from"])}" data-to="{esc(b)}">'
                                 f'<path d="{poly_path(pts, max(2.5, st.radius))}" {doc.line_paint(col, st.line * 1.15, dash)}/></g>')
                drawn.extend(zip(pts, pts[1:]))
            else:
                draw(l_, pts)
            done.add(l_["id"])
    # the rest: straight across when the rows line up, a carriage return between wrapped rows, else right angles
    for l_ in links:
        if l_["id"] in done:
            continue
        a, b = pos[l_["from"]], pos[l_["to"]]
        ya, yb = mid_y(l_["from"]), mid_y(l_["to"])
        if row_of[l_["from"]] == row_of[l_["to"]] and b["x"] > a["x"] + cw:
            lo, hi = max(a["y"], b["y"]) + head_h + 4, min(a["y"] + a["h"], b["y"] + b["h"]) - 6
            if abs(ya - yb) < 1 or lo <= hi:      # the cards share a height band: one straight line
                yy = ya if lo <= ya <= hi else yb if lo <= yb <= hi else (lo + hi) / 2
                if abs(ya - yb) < 1:
                    yy = ya
                pts = [(a["x"] + cw + 1.5, yy), (b["x"] - hp, yy)]
            else:             # the turn close to the target, so the first run is long enough for the label
                m = b["x"] - 9 * k
                pts = [(a["x"] + cw + 1.5, ya), (m, ya), (m, yb), (b["x"] - hp, yb)]
        elif rank[l_["to"]] <= rank[l_["from"]] and row_of[l_["to"]] == row_of[l_["from"]]:
            ri = row_of[l_["from"]]
            row_bot = max(p["y"] + p["h"] for i, p in pos.items() if row_of[i] == ri)
            j = [x for x in backs if row_of[x["from"]] == ri and row_of[x["to"]] == ri].index(l_)
            lane = row_bot + (j + .5) * (st.small_size * 1.6 + 8 * k) + 4 * k
            xa, xb = a["x"] + cw / 2 + 6 * k, b["x"] + cw / 2 - 6 * k
            pts = [(xa, a["y"] + a["h"] + 1.5), (xa, lane), (xb, lane), (xb, b["y"] + b["h"] + hp)]
        elif row_of[l_["to"]] == row_of[l_["from"]] + 1 and rank[l_["to"]] == rank[l_["from"]] + 1:
            row_bot = max(p["y"] + p["h"] for i, p in pos.items() if row_of[i] == row_of[l_["from"]])
            row_top = min(p["y"] for i, p in pos.items() if row_of[i] == row_of[l_["to"]])
            lane = (row_bot + row_top) / 2
            xr = a["x"] + cw + 7 * k
            pts = [(a["x"] + cw + 1.5, ya), (xr, ya), (xr, lane), (b["x"] - 7 * k, lane), (b["x"] - 7 * k, yb),
                   (b["x"] - hp, yb)]
        else:
            box = lambda p: {"x": p["x"] + p["w"] / 2, "y": p["y"] + p["h"] / 2, "w": p["w"], "h": p["h"]}
            av = [q for q in avoid if q != (a["x"], a["y"], a["x"] + a["w"], a["y"] + a["h"])
                  and q != (b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"])]
            pts = ortho_route(box(a), box(b), av, head_pad=hp, lines=drawn)
        draw(l_, pts)

    # the cards over the links
    for ci, s in enumerate(stages):
        p = pos[s["id"]]
        _card(ctx, s, p, rank[s["id"]], head_h, ib, pad)

    # the conclusion: one band under everything, a chevron from the chain into it
    y = bottom
    if spec.get("conclusion") and not ctx.hidden("conclusion"):
        txt = ctx.label("conclusion", spec["conclusion"])
        col = ctx.color("conclusion", spec.get("conclusion_color"), "accent")
        lines = wrap(txt, avail - 30, st.font_size, True)
        bh = len(lines) * st.font_size * 1.25 + 12
        cy = y + 16 * k
        x_0, x_1 = MARGIN + 2, W - MARGIN - 2
        fill = S.mix(col, st.bg, .82) if st.fill != "none" else st.bg
        if st.card != "tint":     # one centred line under a thin rule: no band, no chevron
            cy = y + 8 * k
            body = (f'<path d="M{f(x_0)},{f(cy)} L{f(x_1)},{f(cy)}" {doc.line_paint(st.rule, max(.4, st.stroke))}/>'
                    + doc.text(W / 2, cy + bh / 2, "\n".join(lines), color=st.ink,
                               weight="bold" if st.card == "outline" else None, eid="lbl-conclusion"))
        else:
            body = (f'<path d="M{f(W / 2 - 9 * k)},{f(y + 3)} L{f(W / 2 + 9 * k)},{f(y + 3)} '
                    f'L{f(W / 2)},{f(cy - 2)} Z" '
                    f'fill="{S.mix(col, st.bg, .35) if st.fill != "none" else st.muted}"/>'
                    f'<rect x="{f(x_0)}" y="{f(cy)}" width="{f(x_1 - x_0)}" height="{f(bh)}" rx="{f(min(bh / 2, 8))}" '
                    f'fill="{fill}" stroke="{S.mix(col, st.bg, .3) if st.fill != "none" else st.ink}" '
                    f'stroke-width="{f(max(.5, st.stroke))}"/>'
                    + doc.text(W / 2, cy + bh / 2, "\n".join(lines), weight="bold", color=st.ink if st.fill == "none"
                               else S.darker(col, .45) if S.contrast(S.darker(col, .45), fill) >= 4.5 else st.ink,
                               eid="lbl-conclusion"))
        doc.add("conclusion", f'<g id="conclusion" class="sc-el sc-conclusion" data-kind="conclusion" '
                              f'data-label="{esc(txt)}">{body}</g>')
        doc.box("conclusion", x_0, cy, x_1 - x_0, bh, kind="conclusion", label=txt)
        y = cy + bh
    doc.h = y + MARGIN


def _card(ctx, s, p, rank, head_h, ib, pad):
    """A stage card: a header tab in the stage's colour with its title, the icon(s), a caption and items."""
    doc, st = ctx.doc, ctx.st
    col = ctx.color(s["id"], s.get("color"), STAGE_ROLES[rank % len(STAGE_ROLES)])
    x, y, w, h = p["x"], p["y"], p["w"], p["h"]
    r = max(st.radius * 1.4, 3)
    hyp = bool(s.get("hypothesis"))
    dash = f' stroke-dasharray="{st.dash}"' if hyp else ""
    line = st.fill == "none"
    body_fill = st.bg if line else S.mix(col, st.bg, .9)
    edge = st.ink if line else S.mix(col, st.bg, .35)
    sw = max(.5, st.stroke)
    if hyp:                 # proposed, not seen: a dashed, heavier outline (the card is pale already)
        edge, sw = doc.proposed_edge(col), sw * st.proposed_stroke
    out = [f'<rect x="{f(x)}" y="{f(y)}" width="{f(w)}" height="{f(h)}" rx="{f(r)}" fill="{body_fill}" '
           f'stroke="{edge}" stroke-width="{f(sw)}"{dash}/>']
    cy = y
    title = ctx.label(s["id"], s["title"])
    if st.card != "tint" and not line:
        # Science: a white box with one thin grey keyline and a bold black title. Nature: nothing round the stage,
        # the title in regular type over the drawing.
        out = []
        if st.card == "outline" or hyp:
            out = [f'<rect x="{f(x)}" y="{f(y)}" width="{f(w)}" height="{f(h)}" rx="{f(r)}" fill="{st.bg}" '
                   f'stroke="{doc.proposed_edge(col) if hyp else st.rule}" stroke-width="{f(sw)}"{dash}/>']
        if title:
            out.append(doc.text(x + w / 2, y + head_h / 2, title, weight="bold" if st.card == "outline" else None,
                                max_w=w - 2 * pad, color=st.ink, eid=f"lbl-{s['id']}"))
            cy += head_h
    elif title:
        hf = st.bg if line else (doc.proposed_fill(col) if hyp else col)
        out.append(f'<path d="M{f(x)},{f(y + head_h)} L{f(x)},{f(y + r)} Q{f(x)},{f(y)} {f(x + r)},{f(y)} '
                   f'L{f(x + w - r)},{f(y)} Q{f(x + w)},{f(y)} {f(x + w)},{f(y + r)} L{f(x + w)},{f(y + head_h)} Z" '
                   f'fill="{hf}" stroke="{edge}" stroke-width="{f(sw)}"{dash}/>')
        out.append(doc.text(x + w / 2, y + head_h / 2, title, weight="bold", max_w=w - 2 * pad,
                            color=st.ink if line else S.text_on(hf, st), eid=f"lbl-{s['id']}"))
        cy += head_h
    if s["glyphs"]:
        cy += 4
        n = len(s["glyphs"])
        sizes = [fit_glyph(g, ib if n == 1 else ib * .82) for g in s["glyphs"]]
        tot = sum(w_ for w_, _ in sizes) + 6 * (n - 1)
        gx = x + w / 2 - tot / 2
        for g, (gw, gh) in zip(s["glyphs"], sizes):
            gc = ctx.color(f"{s['id']}-{g}", None, (G.find(g) or G.GLYPHS["protein"]).role)
            out.append(G.draw(doc, g, gx + gw / 2, cy + ib / 2, gw, gh, color=gc, cls="sc-glyph", proposed=hyp,
                              params=s.get("pose")))
            gx += gw + 6
        cy += ib + 4
    if s.get("pictogram"):
        pic = s["pictogram"]
        gg = G.find(pic["glyph"]) or G.GLYPHS["human"]
        ph, pw, per, rows, tot = _picto_fit(pic, w - 2 * pad, ib, st)
        base = S.resolve_color(pic.get("color"), st, "neutral") if pic.get("color") else (
            st.ink if line else S.mix(st.color("neutral"), st.bg, .25))
        cols_ = []
        for q in pic["parts"]:
            cols_ += [S.resolve_color(q.get("color"), st, "accent")] * q["n"]
        cols_ += [base] * (pic["count"] - len(cols_))
        cy += 3
        for i_, c_ in enumerate(cols_[:pic["count"]]):
            r_, k_ = divmod(i_, per)
            n_row = min(per, pic["count"] - r_ * per)
            px = x + w / 2 - n_row * pw * 1.12 / 2 + (k_ + .5) * pw * 1.12
            out.append(G.draw(doc, gg.name, px, cy + r_ * ph * 1.1 + ph / 2, pw, ph, color=c_, cls="sc-glyph",
                              eid=f"{s['id']}-fig{i_ + 1}"))
        cy += rows * ph * 1.1 + 2
        keys = [(q["label"], S.resolve_color(q.get("color"), st, "accent")) for q in pic["parts"] if q["label"]]
        if pic.get("rest"):
            keys.append((pic["rest"], base))
        for lab, c_ in keys:
            tw = measure(lab, st.small_size) + st.small_size * 1.1
            out.append(f'<circle cx="{f(x + w / 2 - tw / 2 + st.small_size * .35)}" '
                       f'cy="{f(cy + st.small_size * .62)}" r="{f(st.small_size * .34)}" fill="{c_}"/>')
            out.append(doc.text(x + w / 2 - tw / 2 + st.small_size * 1.1, cy, lab, size=st.small_size, color=st.ink,
                                baseline="top", anchor="start"))
            cy += st.small_size * 1.25
        cy += 2
    if s.get("stat"):
        sv = s["stat"]
        size = _stat_size(sv, st, w - 2 * pad)
        sc_ = S.resolve_color(sv.get("color"), st, "accent") if sv.get("color") else (
            st.ink if (line or st.card != "tint") else S.darker(col, .25))
        out.append(doc.text(x + w / 2, cy + 2, sv["value"], size=size, weight="bold", color=sc_, baseline="top",
                            eid=f"{s['id']}-stat"))
        cy += size * 1.12 + 2
        if sv.get("note"):
            out.append(doc.text(x + w / 2, cy, sv["note"], size=st.small_size, color=st.muted, baseline="top",
                                eid=f"{s['id']}-stat-note"))
            cy += st.small_size * 1.3
        cy += 2
    if s["caption"]:
        lines = wrap(s["caption"], w - 2 * pad, st.small_size)
        out.append(doc.text(x + w / 2, cy + 2, "\n".join(lines), size=st.small_size, color=st.ink, baseline="top",
                            lh=1.25))
        cy += len(lines) * st.small_size * 1.25 + 4
    for it in s["items"]:
        lines = wrap(it, w - 2 * pad - 8, st.small_size)
        dot = st.muted if line else S.darker(col, .1)
        out.append(f'<circle cx="{f(x + pad + 2)}" cy="{f(cy + 2 + st.small_size * .55)}" r="{f(1.3)}" fill="{dot}"/>')
        out.append(doc.text(x + pad + 7, cy + 2, "\n".join(lines), size=st.small_size, color=st.ink, baseline="top",
                            anchor="start", lh=1.25))
        cy += len(lines) * st.small_size * 1.25 + 1
    doc.add("stages", f'<g id="{esc(s["id"])}" class="sc-el sc-stage" data-kind="stage" data-label="{esc(title)}">'
                      f'{"".join(out)}</g>')
    doc.box(s["id"], x, y, w, h, kind="stage", label=title)


def _picto_fit(pic, w, ib, st):
    """A block of count small figures in the width w: (figure height, width, per row, rows, total height with its
    key): as large as fits in at most three rows."""
    gg = G.find(pic["glyph"]) or G.GLYPHS["human"]
    n = pic["count"]
    ph = ib * .62
    while True:
        pw = ph * gg.w / gg.h
        per = max(1, int(w / (pw * 1.12)))
        rows = -(-n // per)
        if rows <= 3 or ph <= ib * .26:
            break
        ph *= .9
    if rows > 1:                           # full rows where that is possible: 5 + 5, not 7 + 3
        per = -(-n // rows)
    keys = len([q for q in pic["parts"] if q["label"]]) + (1 if pic.get("rest") else 0)
    return ph, pw, per, rows, rows * ph * 1.1 + 5 + keys * st.small_size * 1.25 + 2


def _stat_size(sv, st, w):
    size = st.title_size * 2.1
    return min(size, size * w / max(1.0, measure(sv["value"], size, True)))


def _stat_h(sv, st):
    return st.title_size * 2.1 * 1.12 + 6 + (st.small_size * 1.3 if sv.get("note") else 0)


# ------------------------------------------------------------------ a cycle

# ------------------------------------------------------------------ the clear ground inside a drawing
_EL = re.compile(r'<(/?)(g|path|rect|circle|ellipse|text|line)\b([^>]*)>')
_AT = re.compile(r'([\w:-]+)="([^"]*)"')
_PC = re.compile(r'([MLCQSTHVZ])([^MLCQSTHVZ]*)')
_FL = re.compile(r'-?\d*\.?\d+(?:e-?\d+)?')


def _ink_points(markup, step):
    """Points along everything a drawing's markup draws (lines, boxes, discs, words), about `step` apart; None
    when it holds something this cannot follow (a turned or scaled group, an arc)."""
    pts, shift = [], [(0.0, 0.0)]

    def seg(a, b):
        n_ = max(1, int(math.hypot(b[0] - a[0], b[1] - a[1]) / step))
        pts.extend((a[0] + (b[0] - a[0]) * i / n_, a[1] + (b[1] - a[1]) * i / n_) for i in range(n_ + 1))

    def block(x, y, w, h):
        for j in range(int(h / step) + 1):
            seg((x, y + min(h, j * step)), (x + w, y + min(h, j * step)))
    for close, tag, body in _EL.findall(markup):
        at = dict(_AT.findall(body))
        ox, oy = shift[-1]
        if tag == "g":
            if close:
                if len(shift) > 1:
                    shift.pop()
                continue
            tr = at.get("transform", "")
            m = re.fullmatch(r'\s*translate\(\s*(-?[\d.]+)[\s,]*(-?[\d.]+)?\s*\)\s*', tr)
            if tr and not m:
                return None
            if not body.rstrip().endswith("/"):
                shift.append((ox + float(m.group(1)), oy + float(m.group(2) or 0)) if m else (ox, oy))
            continue
        if close:
            continue
        if at.get("transform") or re.search(r'[a-zA]', re.sub(r'[MLCQSTHVZ]', "", at.get("d", ""))):
            return None
        num = lambda k_: float(at.get(k_) or 0)                                  # noqa: E731
        if tag == "path":
            cur = start = None
            for cmd, args in _PC.findall(at.get("d", "")):
                v = [float(n_) for n_ in _FL.findall(args)]
                if cmd == "Z":
                    if cur and start:
                        seg(cur, start)
                    cur = start
                    continue
                if cmd in "HV":
                    for n_ in v:
                        nxt = (n_ + ox, cur[1]) if cmd == "H" else (cur[0], n_ + oy)
                        seg(cur, nxt)
                        cur = nxt
                    continue
                q = [(v[i] + ox, v[i + 1] + oy) for i in range(0, len(v) - 1, 2)]
                per = {"M": 1, "L": 1, "T": 1, "Q": 2, "S": 2, "C": 3}[cmd]
                for i in range(0, len(q) - per + 1, per):
                    grp = q[i:i + per]
                    if cmd == "M" and i == 0:
                        cur = start = grp[0]
                    elif per == 3:           # a curve, walked along itself
                        a, (b, c, d) = cur, grp
                        last = a
                        for j in range(1, 13):
                            t = j / 12
                            u = 1 - t
                            pt = tuple(u ** 3 * a[e] + 3 * u * u * t * b[e] + 3 * u * t * t * c[e] + t ** 3 * d[e]
                                       for e in (0, 1))
                            seg(last, pt)
                            last = pt
                        cur = d
                    else:                    # a straight piece, or a shallow curve taken through its handle
                        for pt in grp:
                            seg(cur, pt)
                            cur = pt
        elif tag == "rect":
            block(num("x") + ox, num("y") + oy, num("width"), num("height"))
        elif tag in ("circle", "ellipse"):
            rx_, ry_ = (num("r"), num("r")) if tag == "circle" else (num("rx"), num("ry"))
            block(num("cx") + ox - rx_, num("cy") + oy - ry_, 2 * rx_, 2 * ry_)
        elif tag == "line":
            seg((num("x1") + ox, num("y1") + oy), (num("x2") + ox, num("y2") + oy))
        elif tag == "text":
            sz = num("font-size") or 6
            block(num("x") + ox - sz * 4, num("y") + oy - sz, sz * 8, sz * 1.2)
    return pts


def _clear_spot(markup, x0, y0, w, h, need_w, need_h):
    """Where a name need_w x need_h can stand inside a drawing (drawn in the box x0, y0, w, h) with none of its
    lines through it: the middle of the roomiest clear ground that has the drawing both over and under it.
    None when the drawing has no such ground at this size."""
    c = max(.4, need_h / 8)
    pts = _ink_points(markup, c * .5)
    if pts is None or need_w > w or need_h > h:
        return None
    nx, ny = int(w / c) + 1, int(h / c) + 1
    ink = [[0] * (nx + 1) for _ in range(ny + 1)]
    for px, py in pts:
        i, j = int((px - x0) / c), int((py - y0) / c)
        if 0 <= i < nx and 0 <= j < ny:
            ink[j][i] = 1
    acc = [[0] * (nx + 1) for _ in range(ny + 1)]        # sums over the rows and columns before each cell
    for j in range(ny):
        row = 0
        for i in range(nx):
            row += ink[j][i]
            acc[j + 1][i + 1] = acc[j][i + 1] + row

    def count(i0, j0, i1, j1):
        i0, j0, i1, j1 = max(0, i0), max(0, j0), min(nx, i1), min(ny, j1)
        return acc[j1][i1] - acc[j0][i1] - acc[j1][i0] + acc[j0][i0] if i1 > i0 and j1 > j0 else 0
    cw, ch = int(math.ceil(need_w / c)), int(math.ceil(need_h / c))
    best = None
    for j in range(0, ny - ch + 1):
        for i in range(0, nx - cw + 1):
            if count(i, j, i + cw, j + ch):
                continue
            over = sum(1 for e in range(i, i + cw, 2) if count(e, 0, e + 2, j))
            under = sum(1 for e in range(i, i + cw, 2) if count(e, j + ch, e + 2, ny))
            if min(over, under) * 2 < cw * .7:           # open above or below: beside the drawing, not inside it
                continue
            room = []                                    # the clear rows over and under, columns left and right
            for di, dj in ((0, -1), (0, 1), (-1, 0), (1, 0)):
                r_ = 0
                while r_ < ch and not count(i + di * (r_ + 1), j + dj * (r_ + 1),
                                            i + cw + di * (r_ + 1), j + ch + dj * (r_ + 1)) \
                        and 0 <= i + di * (r_ + 1) <= nx - cw and 0 <= j + dj * (r_ + 1) <= ny - ch:
                    r_ += 1
                room.append(r_)
            key = (-min(room[:2]), -min(room[2:]), abs(room[0] - room[1]), abs(i + cw / 2 - nx / 2))
            if best is None or key < best[0]:
                best = (key, i, j)
    if best is None:
        return None
    return x0 + (best[1] + cw / 2) * c, y0 + (best[2] + ch / 2) * c


def _s7_arc(a, b, bulge=.14):
    """A circular arc from a to b that bows to the left of the way it runs (outwards, on a round read clockwise):
    its centre, radius, the two angles (growing clockwise), its middle point and the unit normal outwards."""
    (xa, ya), (xb, yb) = a, b
    c = max(math.hypot(xb - xa, yb - ya), 1e-6)
    sag = max(c * bulge, 1.2)
    r = (c * c / 4 + sag * sag) / (2 * sag)
    nx, ny = (yb - ya) / c, -(xb - xa) / c
    cx, cy = (xa + xb) / 2 - nx * (r - sag), (ya + yb) / 2 - ny * (r - sag)
    a0, a1 = math.atan2(ya - cy, xa - cx), math.atan2(yb - cy, xb - cx)
    while a1 < a0:
        a1 += 2 * math.pi
    return {"a": a, "b": b, "c": (cx, cy), "r": r, "a0": a0, "a1": a1, "n": (nx, ny), "sag": sag,
            "mid": ((xa + xb) / 2 + nx * sag, (ya + yb) / 2 + ny * sag), "len": r * (a1 - a0)}


def _s7_head(xb, yb, bx, by, hl, col):
    """A solid arrowhead with its tip at (xb, yb), lying along the line from (bx, by)."""
    ux, uy = xb - bx, yb - by
    un = max(math.hypot(ux, uy), 1e-6)
    ux, uy, hw = ux / un, uy / un, hl * .42
    return (f'<path class="sc-arrowhead" d="M{f(xb)},{f(yb)} L{f(xb - ux * hl - uy * hw)},{f(yb - uy * hl + ux * hw)} '
            f'L{f(xb - ux * hl + uy * hw)},{f(yb - uy * hl - ux * hw)} Z" fill="{col}"/>')


def _s7_box(blocks, labs, avail, k, lmin, centre, fs):
    """A cycle laid on a rectangle (as a hand-set cycle of five is: one stage on top, two columns under it): the
    first stage top centre, the next ones down the right column, the last ones up the left, an even count's
    middle one bottom centre. Every arc is a bow of one manner, outwards, and no shorter than `lmin`: from the
    side of (or from under) the top stage down to a column, straight down or up between two rows, and under the
    lower pair. Each arc's words stand outside it; the words in the middle stand between the two middle rows.

    blocks: the stages with their sizes (x and y are set here, round (0, top)); labs: {i: (lines, size)} for the
    arc from stage i to the next; centre: (text, asked width or None). Returns {"arcs": {i: arc with "lab":
    (x, y, anchor, lines) or None}, "centre": (y, lines)}, or None where the page is too narrow for the blocks."""
    n = len(blocks)
    m = (n - 1) // 2
    if m < 1:
        return None
    right, left = list(range(1, 1 + m)), [n - 1 - r for r in range(m)]
    foot = blocks[m + 1] if n % 2 == 0 else None
    top = blocks[0]
    wcol = max(blocks[i]["w"] for i in right + left)
    if 2 * wcol + 12 * k > avail or max(top["w"], foot["w"] if foot else 0) > avail:
        return None
    inner = min(avail - 2 * wcol, max(wcol * .9, top["w"] * .8, 60 * k))
    xr = inner / 2 + wcol / 2

    def size(i, join=False):
        ls, z = labs.get(i) or ([], fs)
        if join and len(ls) > 1 and measure(" ".join(ls), z) <= min(78 * k, avail * .6):
            ls = [" ".join(ls)]                          # over or under the round there is room for one line
        return ls, z, max([measure(t, z) for t in ls] + [0]), len(ls) * z * 1.2

    def beside(arc, lh, sg, up):
        """Where an arc's words stand beside a corner arc: level with its middle, just outside the part of the
        bow that runs past them (so that the words follow a long arc and do not stand off at its end)."""
        (x0, y0), (x1, y1_) = arc["a"], arc["b"]
        lo, hi = min(y0, y1_), max(y0, y1_)
        cy_ = min(arc["mid"][1], hi - 3 - lh / 2) if up else max(arc["mid"][1], lo + 3 + lh / 2)
        xs = []
        for q_ in range(25):
            t = arc["a0"] + (arc["a1"] - arc["a0"]) * q_ / 24
            px, py = arc["c"][0] + arc["r"] * math.cos(t), arc["c"][1] + arc["r"] * math.sin(t)
            if (py <= cy_ + lh / 2 + 2) if up else (py >= cy_ - lh / 2 - 2):
                xs.append(px * sg)
        return sg * (max(xs + [min(abs(x0), abs(x1))]) + 5), cy_

    def corner(blk, lw, lh):
        """An arc between a middle stage and the near end of a column: it leaves just under the stage's corner
        (further in when the column stands close) and lands on the column. Returns the two x and the drop from
        the stage's edge to the column's (room for the arc's least length, and for its words beside it)."""
        ex = max(min(xr - wcol * .15, avail / 2 - lw - 8), xr - wcol / 2 + 6)
        sx = max(min(blk["w"] / 2 + 2, ex - lmin * .62), 4)
        dx = ex - sx
        drop = max(math.sqrt(max(lmin * lmin - dx * dx, 0)), .45 * dx, lmin * .5) + 7
        if lh and ex + 5 < blk["w"] / 2 + 4:             # the words stand under the stage, not beside it
            drop = max(drop, lh + 5)
        return sx, ex, drop

    arcs = {}
    # the top stage and the two arcs beside it (one drop for both, so the round stays level)
    sx, ex, drop = corner(top, max(size(0)[2], size(n - 1)[2]), max(size(0)[3], size(n - 1)[3]))
    sy = top["h"] + 3
    y1 = top["h"] + drop
    top["x"], top["y"] = 0, top["h"] / 2
    arcs[0] = _s7_arc((sx, sy), (ex, y1 - 4))
    arcs[n - 1] = _s7_arc((-ex, y1 - 4), (-sx, sy))
    for i, sg in ((0, 1), (n - 1, -1)):
        ls, z, lw, lh = size(i)
        if ls:
            arcs[i]["lab"] = (*beside(arcs[i], lh, sg, True), "start" if sg > 0 else "end", ls, lw, lh)
    # the arcs of one round look alike: none between two rows a stub beside the one on top or the one underneath
    under_ = 0 if foot else 2 * xr - blocks[right[-1]]["w"] / 2 - blocks[left[-1]]["w"] / 2 + 12
    reach = max(arcs[0]["len"] * .4, under_ * .3) + 8
    # the rows: a gap holds an arrow of the least length, its words beside it, and (the middle gap) the centre
    rh = [max(blocks[right[r]]["h"], blocks[left[r]]["h"]) for r in range(m)]
    gaps, xa = [], []
    for r in range(m - 1):
        (_, _, lw_a, lh_a), (_, _, lw_b, lh_b) = size(right[r]), size(left[r + 1])
        gaps.append(max(lmin + 8, lh_a + 4, lh_b + 4, reach))
        xa.append(max(min(xr, avail / 2 - max(lw_a, lw_b) - 11), xr - wcol / 2 + 6))
    c_txt, c_ask = centre
    c_lines = []
    if c_txt:
        longest = max(measure(w_, fs) for w_ in c_txt.split()) + 2
        g = m // 2 - 1 if m % 2 == 0 else None           # the middle gap (an even count of rows), else a row
        for cw in ([c_ask] if c_ask else []) + sorted({inner + wcol * .9, inner + wcol * .5, inner - 8.0, longest},
                                                      reverse=True):
            ls = wrap(c_txt, max(cw, longest), fs)
            hw, hh = max(measure(t, fs) for t in ls) / 2, len(ls) * fs * 1.25 / 2
            if hw <= inner / 2 - 3:                      # between the two columns
                c_lines = ls
                break
            if g is not None and hw <= xa[g] - 11:       # in the gap between two rows, clear of its arrows
                c_lines = ls
                gaps[g] = max(gaps[g], 2 * hh + 7)
                break
        else:
            return None
    ys = [y1]
    for r in range(m - 1):
        ys.append(ys[-1] + rh[r] + gaps[r])
    for r in range(m):
        for i, sg in ((right[r], 1), (left[r], -1)):
            blocks[i]["x"], blocks[i]["y"] = sg * xr, ys[r] + rh[r] / 2
    for r in range(m - 1):
        ya, yb = ys[r] + rh[r] + 4, ys[r + 1] - 4
        arcs[right[r]] = _s7_arc((xa[r], ya), (xa[r], yb), .09)
        arcs[left[r + 1]] = _s7_arc((-xa[r], yb), (-xa[r], ya), .09)
        for i, sg in ((right[r], 1), (left[r + 1], -1)):
            ls, z, lw, lh = size(i)
            if ls:
                arcs[i]["lab"] = (sg * (xa[r] + arcs[i]["sag"] + 5), (ya + yb) / 2, "start" if sg > 0 else "end",
                                  ls, lw, lh)
    yb = ys[-1] + rh[-1]
    if m % 2 == 0:
        c_y = ys[m // 2] - gaps[m // 2 - 1] / 2
    else:
        c_y = ys[m // 2] + rh[m // 2] / 2
    a, b = blocks[right[-1]], blocks[left[-1]]
    if foot is None:                                     # under the lower pair, from one to the other
        gapx = 2 * xr - a["w"] / 2 - b["w"] / 2
        ins = max(6.0, (lmin * 1.3 - gapx) / 2)
        arcs[right[-1]] = _s7_arc((xr - a["w"] / 2 + ins, yb + 4), (-xr + b["w"] / 2 - ins, yb + 4))
        ls, z, lw, lh = size(right[-1], True)
        if ls:
            mx, my = arcs[right[-1]]["mid"]
            arcs[right[-1]]["lab"] = (mx, my + 3 + lh / 2, "middle", ls, lw, lh)
    else:                                                # the two arcs beside the bottom stage, as beside the top
        sx, ex, drop = corner(foot, max(size(right[-1])[2], size(m + 1)[2]), max(size(right[-1])[3], size(m + 1)[3]))
        y0, ft = yb + 4, yb + drop
        sy = ft - 3
        foot["x"], foot["y"] = 0, ft + foot["h"] / 2
        arcs[right[-1]] = _s7_arc((ex, y0), (sx, sy))
        arcs[m + 1] = _s7_arc((-sx, sy), (-ex, y0))
        for i, sg in ((right[-1], 1), (m + 1, -1)):
            ls, z, lw, lh = size(i)
            if ls:
                arcs[i]["lab"] = (*beside(arcs[i], lh, sg, False), "start" if sg > 0 else "end", ls, lw, lh)
    return {"arcs": arcs, "centre": (c_y, c_lines)}


def _cycle(ctx, spec, W, k):
    """The stages on a ring, read clockwise from the top, joined by arcs of one weight that follow the ring, each
    link's label outside its arc, and a line of text in the middle (Nature PMC8612924: a transposition cycle).
    Nothing is boxed: a stage is its drawing with its title and caption under it.

    "ring": "box" lays the round on a rectangle instead (the first stage top centre, two columns under it): what
    five or more long drawings get unless "ring": "round" is asked, because wide drawings on a ring leave the
    arcs at its sides as stubs. There every arc is a bow of one manner and of a least length (_s7_box)."""
    doc, st = ctx.doc, ctx.st
    for key in ("links", "stages", "conclusion"):
        doc.layer(key)
    stages = [s for s in spec["stages"] if not ctx.hidden(s["id"])]
    sid = {s["id"]: i for i, s in enumerate(stages)}
    links = [l_ for l_ in spec["links"] if l_["from"] in sid and l_["to"] in sid and not ctx.hidden(l_["id"])]
    n = len(stages)
    avail = W - 2 * MARGIN
    ib = min(40 * k, avail * .16)
    bold = "bold" if st.card != "plain" else None
    # Nature sets a figure's second lines (arrow labels, captions) at the label size
    small = st.font_size * .96 if st.card == "plain" else st.small_size
    tw_max = min(110 * k, avail * .3)

    # a name set inside a drawing needs clear ground there: the long drawings may then be a little larger
    cap = avail * (.38 if any(s.get("label_side") == "inside" and s["title"] for s in stages) else .3)
    lanky = 1.2 if cap < avail * .33 else 1.5            # (names inside want the larger drawings: a taller ring)
    spots = {}

    def spot(s, sizes):
        """Where a stage's name stands inside its drawing, from the drawing's middle (None: no clear ground)."""
        gw, gh = sizes[0]
        name = ctx.label(s["id"], s["title"])
        key = (s["id"], round(gw, 1), round(gh, 1), name)
        if key not in spots:
            nt, defs, n_ = len(doc.texts), dict(doc.defs), doc._n
            mk = G.draw(doc, s["glyphs"][0], 0, 0, gw, gh, params=s.get("pose"))
            del doc.texts[nt:]
            doc.defs, doc._n = defs, n_
            spots[key] = _clear_spot(mk, -gw / 2, -gh / 2, gw, gh,
                                     measure(name, st.font_size, bool(bold)) + st.font_size * .2, st.font_size * .95)
        return spots[key]

    def build(q, all_in=True):
        """The stages as blocks (drawing, title, caption), the drawings and the wrap width scaled by q."""
        blocks = []
        for s in stages:
            sizes = []
            for g in s["glyphs"]:
                gg = G.find(g) or G.GLYPHS["protein"]
                box = (ib if len(s["glyphs"]) == 1 else ib * .8) * q
                if gg.w > gg.h * 1.6:        # a long drawing (a strand, a fork) is sized by area, not by its length
                    box = min(box * math.sqrt(gg.w / gg.h), cap)
                sizes.append(fit_glyph(g, box))
            gw = sum(w_ for w_, _ in sizes) + 5 * max(0, len(sizes) - 1)
            gh = max([h_ for _, h_ in sizes] + [0])
            tw = tw_max * min(q, 1)
            # the name set on the drawing itself, in clear ground between its lines (else under it)
            inside = spot(s, sizes) if all_in and s.get("label_side") == "inside" and len(sizes) == 1 \
                and s["title"] else None
            if inside or (sizes and gw > tw * .8):           # a name under a long drawing runs a little wider than it
                tw = max(tw, gw if inside else min(gw * 1.5, avail * .5))
            tl = wrap(ctx.label(s["id"], s["title"]), tw, st.font_size, bool(bold)) if s["title"] else []
            cl = wrap(s["caption"], tw, small) if s["caption"] else []
            w = max([gw] + [measure(t, st.font_size, bool(bold)) for t in tl] + [measure(t, small) for t in cl])
            tl_h = 0 if inside else len(tl) * st.font_size * 1.2
            h = gh + (3 if gh and ((tl and not inside) or cl) else 0) + tl_h + len(cl) * small * 1.25
            blocks.append({"s": s, "sizes": sizes, "gw": gw, "gh": gh, "tl": tl, "cl": cl, "inside": inside,
                           "w": max(w, 12), "h": max(h, 12)})
        if all_in and any(b["s"].get("label_side") == "inside" and b["tl"] and not b["inside"] for b in blocks):
            return build(q, False)       # one name finds no clear ground: every name under its drawing, alike
        return blocks
    blocks = build(1.0)
    labs, lsz = {}, {}
    for l_ in links:
        lab = ctx.label(l_["id"], l_["label"])
        lsz[l_["id"]] = small * (l_.get("label_size") or spec.get("label_size") or 1)    # an arc label set larger
        # in a narrow column an arc's label is set on two lines, so that the ring (and its drawings) can be wider
        lab_room = min(78 * k, max(avail * .2, max([measure(w_, lsz[l_["id"]]) for w_ in lab.split()] + [0]) + 2))
        labs[l_["id"]] = wrap(lab, lab_room, lsz[l_["id"]]) if lab else []
    lab_w = max([measure(t, lsz[i_]) for i_, ls in labs.items() for t in ls] + [0])

    def radii():
        side = max(max(b["w"] for b in blocks) / 2, lab_w * .75 + 6) + 4
        rx_ = max(40 * k, min(avail / 2 - side, 150 * k))
        return rx_, rx_ * (.74 if n > 2 else .5)
    rx, ry = radii()
    c_lines = []
    c_at = [0.0]                         # how far under the ring's middle its words stand
    c_txt = ctx.label("center", spec["center"]) if spec.get("center") and not ctx.hidden("center") else ""
    ang = [-math.pi / 2 + 2 * math.pi * i / n for i in range(n)]

    def at(t):
        return rx * math.cos(t), ry * math.sin(t)

    def clear(i, t, step):
        """Walk along the ring from stage i until the point is outside its block."""
        b = blocks[i]
        for _ in range(170):
            x, y = at(t)
            if abs(x - b["x"]) > b["w"] / 2 + 5 or abs(y - b["y"]) > b["h"] / 2 + 5:
                return t
            t += step
        return t

    def centre_fit():
        """The words in the middle on as few lines as stand clear of every stage; None when no wrap does."""
        if not c_txt:
            return []
        inner = max(50 * k, 2 * rx - max(b["w"] for b in blocks) - 14)
        longest = max(measure(w_, st.font_size) for w_ in c_txt.split())
        asked = [min(avail * spec["center_width"], 2 * rx - 30)] if spec.get("center_width") else []
        for cw in asked + sorted({rx * 1.6, rx * 1.25, inner, rx * .9, max(longest + 2, rx * .6)}, reverse=True):
            ls = wrap(c_txt, max(cw, longest + 2), st.font_size)
            hw = max(measure(t, st.font_size) for t in ls) / 2 + 4
            hh = len(ls) * st.font_size * 1.25 / 2 + 3
            for dy_ in (0, .1, -.1, .2, -.2, .3):            # in the middle, or a little off it between two rows
                if all(abs(b["x"]) - b["w"] / 2 >= hw or abs(b["y"] - dy_ * ry) - b["h"] / 2 >= hh
                       for b in blocks):
                    c_at[0] = dy_ * ry
                    return ls
        return None

    def ring_ok():
        """Neighbours stand apart with room for an arrow between them."""
        for i in range(n if n > 2 else 1):
            j = (i + 1) % n
            a_, b_ = blocks[i], blocks[j]
            if (abs(a_["x"] - b_["x"]) < (a_["w"] + b_["w"]) / 2 + 4
                    and abs(a_["y"] - b_["y"]) < (a_["h"] + b_["h"]) / 2 + 4):
                return False
            t0 = clear(i, ang[i], math.radians(1.5))
            t1 = clear(j, ang[j] if ang[j] > ang[i] else ang[j] + 2 * math.pi, -math.radians(1.5))
            if t1 <= t0 or math.dist(at(t0), at(t1)) < 15:
                return False
        return True
    # the ring is as tall as its stages, its arrows and the words in the middle need: a narrow column (or large
    # type) makes it taller; and where two neighbours at one height still meet, the drawings are made smaller
    # ... but first the stages move along the ring, away from the foot and towards its two sides (a squarer
    # round, as a hand-set cycle of five is: two columns under the top stage), which costs no drawing its size
    # ... and before either, long drawings (a strand, a fork) are tried larger: on the page they are a quarter
    # to a third of the width
    even = list(ang)
    done = False
    long_ = any((G.find(g) or G.GLYPHS["protein"]).w > (G.find(g) or G.GLYPHS["protein"]).h * 1.6
                for s in stages for g in s["glyphs"])
    aw = st.line * (2.1 if st.card == "plain" else 1.5) * (spec.get("arrow_weight") or 1)
    head_l = max(st.arrow_size * 1.25, aw * 4.4)
    box = None
    if n >= 3 and (spec.get("ring") or ("box" if n >= 5 and long_ else "round")) == "box":
        pair_lab = {}
        for l_ in links:                 # the words of the arc between two neighbours (either way round)
            i, j = sid[l_["from"]], sid[l_["to"]]
            if labs[l_["id"]] and ((j - i) % n == 1 or (i - j) % n == 1):
                pair_lab.setdefault(i if (j - i) % n == 1 else j, (labs[l_["id"]], lsz[l_["id"]]))
        for q in ((1.75,) if long_ and lanky > 1.2 else ()) + ((1.5, 1.25) if long_ else ()) + \
                (1.0, .86, .74, .64):
            blocks[:] = build(q)
            if q > 1.5 and not any(b["inside"] for b in blocks):
                continue
            box = _s7_box(blocks, pair_lab, avail, k, max(22.0, head_l * 4), (c_txt, avail * spec["center_width"]
                          if spec.get("center_width") else None), st.font_size)
            if box:
                if q < .7:
                    doc.tight = "the cycle"
                c_at[0], c_lines = box["centre"]
                rx = avail / 2
                done = True
                break
    for q in () if box else ((1.75,) if long_ and lanky > 1.2 else ()) + ((1.5, 1.25) if long_ else ()) + \
            (1.0, .86, .74, .64, .55):
        blocks[:] = build(q)
        named_in = any(b["inside"] for b in blocks)
        if q > 1.5 and not named_in:
            continue
        rx, ry0 = radii()
        for lean in ((0, 9, 15, 21) if n >= 3 and n != 4 else (0,)):
            ang[:] = [t + math.radians(lean) * math.sin(2 * (t + math.pi / 2)) for t in even]
            ry = ry0
            for _ in range(26):
                for b, t in zip(blocks, ang):
                    b["x"], b["y"] = at(t)
                c_lines = centre_fit()
                done = c_lines is not None and ring_ok()
                if done or ry > rx * (1.9 if q <= 1 else lanky):    # (larger drawings, but not a lanky ring)
                    break
                ry *= 1.06
            if done:
                break
        if done:
            if q < .7:                   # it holds, but only with drawings far too small for enlarged type:
                doc.tight = "the cycle"  # render steps the scale down to the largest that keeps them
            break
    else:                                # nothing fits: the plain ring (render steps an enlarged scale down)
        if not box:
            doc.tight = "the cycle"
            blocks[:] = build(1.0)
            rx, ry = radii()
            ang[:] = even
            for b, t in zip(blocks, ang):
                b["x"], b["y"] = at(t)
            c_lines = centre_fit()
    if c_lines is None:
        c_lines = wrap(c_txt, max(50 * k, rx * 1.25), st.font_size)
    out_links, rects = [], []
    nt0 = len(doc.texts)
    for l_ in links:
        i, j = sid[l_["from"]], sid[l_["to"]]
        line, head, _ = RELATIONS.get(l_["type"], ("solid", "arrow", ""))
        col = st.color("inhibit") if head == "tbar" and st.key != "line" else st.color("activate")
        if l_.get("color"):
            col = S.resolve_color(l_["color"], st, "activate")
        dash = st.dash if (line == "dashed" or l_["hypothesis"] or l_.get("dashed")) else None
        m = "" if head in ("none", "equil") else f' marker-end="{doc.marker(head, col)}"'
        fwd = (j - i) % n == 1
        back = (i - j) % n == 1 and not fwd
        tip = ""
        arc = box["arcs"].get(i if fwd else j) if box and (fwd or back) else None
        if arc:                        # on the rectangle: a bow between two set points
            d = 1 if fwd else -1
            (acx, acy), ar = arc["c"], arc["r"]
            t0, t1 = (arc["a0"], arc["a1"]) if fwd else (arc["a1"], arc["a0"])
            (xa, ya), (xb, yb) = (arc["a"], arc["b"]) if fwd else (arc["b"], arc["a"])
            if st.card == "plain" and head == "arrow":
                tb = t1 - d * head_l * .9 / ar
                if (tb - t0) * d > 0:
                    bx_, by_, m = acx + ar * math.cos(tb), acy + ar * math.sin(tb), ""
                    tip, (xb, yb) = _s7_head(xb, yb, bx_, by_, head_l, col), (bx_, by_)
            path = f"M{f(xa)},{f(ya)} A{f(ar)},{f(ar)} 0 0 {1 if d > 0 else 0} {f(xb)},{f(yb)}"
            tm = 0.0
            rects.append((min(xa, xb, arc["mid"][0]), min(ya, yb, arc["mid"][1]),
                          max(xa, xb, arc["mid"][0]), max(ya, yb, arc["mid"][1])))
        elif fwd or back:
            d = 1 if fwd else -1
            t0 = clear(i, ang[i], d * math.radians(1.5))
            t1 = ang[j] if (ang[j] - ang[i]) * d > 0 else ang[j] + d * 2 * math.pi
            t1 = clear(j, t1, -d * math.radians(1.5)) - d * math.radians(2.2 / max(rx, 1) * 57.3)
            (xa, ya), (xb, yb) = at(t0), at(t1)
            if st.card == "plain" and head == "arrow":       # a solid head in proportion to the heavier line
                hl = max(st.arrow_size * 1.25, aw * 4.4)
                tb = t1 - d * hl * .9 / max(math.hypot(rx * math.sin(t1), ry * math.cos(t1)), 1)
                if (tb - t0) * d > 0:
                    (bx_, by_), m = at(tb), ""
                    ux, uy = xb - bx_, yb - by_
                    un_ = max(math.hypot(ux, uy), 1e-6)
                    ux, uy = ux / un_, uy / un_
                    hw_ = hl * .42
                    tip = (f'<path class="sc-arrowhead" d="M{f(xb)},{f(yb)} '
                           f'L{f(xb - ux * hl - uy * hw_)},{f(yb - uy * hl + ux * hw_)} '
                           f'L{f(xb - ux * hl + uy * hw_)},{f(yb - uy * hl - ux * hw_)} Z" fill="{col}"/>')
                    xb, yb = bx_, by_
            big = 1 if abs(t1 - t0) > math.pi else 0
            path = f"M{f(xa)},{f(ya)} A{f(rx)},{f(ry)} 0 {big} {1 if d > 0 else 0} {f(xb)},{f(yb)}"
            tm = (t0 + t1) / 2
        else:                          # a chord across the ring
            a_, b_ = blocks[i], blocks[j]
            from .common import clip_to_box
            xa, ya = clip_to_box(a_["x"], a_["y"], a_["w"], a_["h"], b_["x"], b_["y"], pad=3)
            xb, yb = clip_to_box(b_["x"], b_["y"], b_["w"], b_["h"], a_["x"], a_["y"], pad=5)
            path = f"M{f(xa)},{f(ya)} L{f(xb)},{f(yb)}"
            tm = None
        # in the plain manner the arcs are drawn at about a point, with solid heads
        body = f'<path d="{path}" {doc.line_paint(col, aw, dash)}{m}/>' + tip
        ls = labs[l_["id"]]
        small_all, small = small, lsz[l_["id"]]
        if ls:
            lw = max(measure(t, small) for t in ls)
            lh = len(ls) * small * 1.2
            if tm is None:
                lx, ly, anc = (xa + xb) / 2, (ya + yb) / 2 - lh / 2 - 3, "middle"
            elif arc:
                lx, ly, anc, ls, lw, lh = arc.get("lab") or (*arc["mid"], "middle", ls, lw, lh)
                if l_["hypothesis"]:   # clear of the question mark on the arc
                    lx += 4 if anc == "start" else -4 if anc == "end" else 0
                    ly += 4 if anc == "middle" else 0
                room = avail / 2 - abs(lx) if anc != "middle" else lw
                if lw > room > 0:      # no room left beside the arc for its words: set a little smaller
                    small *= max(.72, room / lw)
                    lw, lh = lw * small / lsz[l_["id"]], lh * small / lsz[l_["id"]]
            else:
                c, sn = math.cos(tm), math.sin(tm)
                off = 6
                lx, ly = (rx + off) * c, (ry + off) * sn
                anc = "start" if c > .25 else "end" if c < -.25 else "middle"
                if anc == "middle" and len(ls) > 1 and measure(" ".join(ls), small) <= min(78 * k, avail * .6):
                    ls = [" ".join(ls)]              # over or under the ring there is room for one line
                    lw, lh = measure(ls[0], small), small * 1.2
                ly += (lh / 2) * sn if anc != "middle" else (lh / 2 + 1) * (1 if sn > 0 else -1)
                # outside the ring there is no room (the label would leave the page): inside it, when it stands
                # clear of every stage and of the words in the middle
                x_out = lx + (lw if anc == "start" else -lw if anc == "end" else 0)
                if anc != "middle" and abs(x_out) > avail / 2 + .5:
                    ix, iy = (rx - off) * c, (ry - off) * sn - (lh / 2) * sn
                    ir = (ix - lw if c > 0 else ix, iy - lh / 2, ix if c > 0 else ix + lw, iy + lh / 2)
                    hw_c = max([measure(t, st.font_size) for t in c_lines] + [0]) / 2 + 3 if c_txt else 0
                    hh_c = len(c_lines) * st.font_size * 1.25 / 2 + 2 if c_txt else 0
                    hit = [b for b in blocks if ir[0] < b["x"] + b["w"] / 2 + 2 and ir[2] > b["x"] - b["w"] / 2 - 2
                           and ir[1] < b["y"] + b["h"] / 2 + 1 and ir[3] > b["y"] - b["h"] / 2 - 1]
                    if not hit and not (ir[0] < hw_c and ir[2] > -hw_c and ir[1] - c_at[0] < hh_c
                                        and ir[3] - c_at[0] > -hh_c):
                        lx, ly, anc = ix, iy, "end" if c > 0 else "start"
            x0_ = lx - (lw if anc == "end" else lw / 2 if anc == "middle" else 0)
            rects.append((x0_, ly - lh / 2, x0_ + lw, ly + lh / 2))
            body += doc.text(lx, ly, "\n".join(ls), size=small, anchor=anc, color=st.ink,
                             eid=f"lbl-{l_['id']}")
        small = small_all
        if l_["hypothesis"] and tm is not None:
            qx, qy = arc["mid"] if arc else at(tm)
            body += G.draw(doc, "question", qx, qy, 8, 8, color=st.color("accent"), cls="sc-glyph")
        out_links.append((l_, body))
    # everything was placed round (0, 0): move it onto the page
    xs0 = [b["x"] - b["w"] / 2 for b in blocks] + [r_[0] for r_ in rects]
    xs1 = [b["x"] + b["w"] / 2 for b in blocks] + [r_[2] for r_ in rects]
    ys0 = [b["y"] - b["h"] / 2 for b in blocks] + [r_[1] for r_ in rects]
    ys1 = [b["y"] + b["h"] / 2 for b in blocks] + [r_[3] for r_ in rects]
    top = MARGIN + (st.title_size * 2 if spec.get("show_title") and spec.get("title") else 0)
    ox = W / 2 - (min(xs0) + max(xs1)) / 2
    oy = top - min(ys0)
    # (the arcs' words were set round (0, 0) too: the checks read them where they stand on the page)
    doc.texts[nt0:] = [type(t)((t[0], t[1] + ox, t[2] + oy, *t[3:])) for t in doc.texts[nt0:]]
    for l_, body in out_links:
        doc.add("links", f'<g id="{esc(l_["id"])}" class="sc-el sc-relation" data-kind="link" data-type="{l_["type"]}" '
                         f'data-from="{esc(l_["from"])}" data-to="{esc(l_["to"])}" '
                         f'transform="translate({f(ox)} {f(oy)})">{body}</g>')
    for i, b in enumerate(blocks):
        s = b["s"]
        cx, cy = ctx.at(s["id"], b["x"] + ox, b["y"] + oy)
        col = ctx.color(s["id"], s.get("color"), STAGE_ROLES[i % len(STAGE_ROLES)])
        y = cy - b["h"] / 2
        parts = []
        gx = cx - b["gw"] / 2
        for g, (gw, gh) in zip(s["glyphs"], b["sizes"]):
            gc = ctx.color(f"{s['id']}-{g}", s.get("color"), (G.find(g) or G.GLYPHS["protein"]).role)
            parts.append(G.draw(doc, g, gx + gw / 2, y + b["gh"] / 2, gw, gh, color=gc, cls="sc-glyph",
                                proposed=bool(s.get("hypothesis")), params=s.get("pose")))
            gx += gw + 5
        y += b["gh"] + (3 if b["gh"] and ((b["tl"] and not b["inside"]) or b["cl"]) else 0)
        tcol = st.ink if st.card != "tint" else S.darker(col, .35)
        if s.get("label_color"):         # the name in grey (or a colour), as a journal sets a name beside a drawing
            lc_ = str(s["label_color"]).lower()
            tcol = st.muted if lc_ in ("grey", "gray", "muted") else st.ink if lc_ in ("ink", "black", "dark") \
                else S.resolve_color(s["label_color"], st)
        if b["tl"] and b["inside"]:      # on the drawing: in the clear ground between its lines
            parts.append(doc.text(cx + b["inside"][0], cy - b["h"] / 2 + b["gh"] / 2 + b["inside"][1],
                                  "\n".join(b["tl"]), weight=bold, lh=1.2, color=tcol, eid=f"lbl-{s['id']}"))
        elif b["tl"]:
            parts.append(doc.text(cx, y, "\n".join(b["tl"]), weight=bold, baseline="top", lh=1.2,
                                  color=tcol, eid=f"lbl-{s['id']}"))
            y += len(b["tl"]) * st.font_size * 1.2
        if b["cl"]:
            parts.append(doc.text(cx, y, "\n".join(b["cl"]), size=small, baseline="top", lh=1.25,
                                  color=st.ink if st.card == "plain" else st.muted))
        title = ctx.label(s["id"], s["title"])
        doc.add("stages", f'<g id="{esc(s["id"])}" class="sc-el sc-stage" data-kind="stage" '
                          f'data-label="{esc(title)}">{"".join(parts)}</g>')
        doc.box(s["id"], cx - b["w"] / 2, cy - b["h"] / 2, b["w"], b["h"], kind="stage", label=title)
    if spec.get("center") and not ctx.hidden("center"):
        txt = ctx.label("center", spec["center"])
        lines = c_lines or wrap(txt, rx * 1.25, st.font_size)
        doc.add("stages", f'<g id="center" class="sc-el sc-center" data-kind="center" data-label="{esc(txt)}">'
                + doc.text(ox, oy + c_at[0], "\n".join(lines), eid="lbl-center", lh=1.25) + "</g>")
    y = oy + max(ys1)
    if spec.get("conclusion") and not ctx.hidden("conclusion"):
        txt = ctx.label("conclusion", spec["conclusion"])
        lines = wrap(txt, avail - 30, st.font_size, bool(bold))
        y += 10 * k
        body = doc.text(W / 2, y, "\n".join(lines), weight=bold, baseline="top", eid="lbl-conclusion", lh=1.25)
        doc.add("conclusion", f'<g id="conclusion" class="sc-el sc-conclusion" data-kind="conclusion" '
                              f'data-label="{esc(txt)}">{body}</g>')
        y += len(lines) * st.font_size * 1.25
    doc.h = y + MARGIN
