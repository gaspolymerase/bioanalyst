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
        body = (f'<rect x="{f(x_0)}" y="{f(y_0)}" width="{f(x_1 - x_0)}" height="{f(y_1 - y_0)}" rx="{f(st.radius * 2)}" '
                f'fill="{S.mix(col, st.bg, .94) if st.fill != "none" else "none"}" stroke="{edge}" '
                f'stroke-width="{f(max(.5, st.stroke))}" stroke-dasharray="3 2"/>')
        if lbl:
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
        return p["y"] + min(p["h"] / 2, head_h + (ib / 2 + 4 if sid[i]["glyphs"] else 0) + 2)

    def paint(l_):
        line, head, _ = RELATIONS.get(l_["type"], ("solid", "arrow", ""))
        col = st.color("inhibit") if head == "tbar" and st.key != "line" else st.color("activate")
        if l_.get("color"):
            col = S.resolve_color(l_["color"], st, "activate")
        dash = st.dash if (line == "dashed" or l_["hypothesis"]) else None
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
        if lab:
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
        body = (f'<path d="M{f(W / 2 - 9 * k)},{f(y + 3)} L{f(W / 2 + 9 * k)},{f(y + 3)} L{f(W / 2)},{f(cy - 2)} Z" '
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
    if title:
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
            out.append(G.draw(doc, g, gx + gw / 2, cy + ib / 2, gw, gh, color=gc, cls="sc-glyph", proposed=hyp))
            gx += gw + 6
        cy += ib + 4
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
