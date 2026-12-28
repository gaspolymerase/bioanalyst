"""Working models: compartments as bands (outside to inside: extracellular, the membrane, the cytoplasm, organelles,
the nucleus) with each entity in its band, or a plain left-to-right chain ("flow") for conceptual models.

Placement is deterministic: entities are ranked along the relations (longest path from the sources, cycles broken
where found), then within each band ordered and spaced so that related entities line up (barycentre sweeps), which
gives the vertical signalling column readers expect: ligand over receptor over kinase over transcription factor over
gene. Relations are curves from edge to edge; hypothesised ones are dashed and carry a question mark; a key of the
relation types used is set under the figure.
"""

import math

from .. import glyphs as G
from .. import styles as S
from ..spec import COMPARTMENTS, RELATIONS
from ..svg import esc, f, measure, wrap
from .common import (
    MARGIN,
    Ctx,
    badge_row,
    clip_to_box,
    elbow,
    ends_clear_of_labels,
    glyph_size,
    is_gene_label,
    legend,
    ortho_route,
    pack_1d,
    rel_key_items,
    relation,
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
    ctx = Ctx(doc, spec)
    if spec.get("layout") == "flow" or not spec.get("compartments") and not any(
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


def _node_size(ctx, e, k, box_w=None):
    st = ctx.st
    s = ctx.scale(e["id"])
    if e["glyph"] in TEXT_GLYPHS:
        lines = wrap(ctx.label(e["id"], e["label"]), box_w or 80 * k, st.font_size)
        w = max(measure(l, st.font_size) for l in lines) + 12
        return w * s, (len(lines) * st.font_size * 1.2 + 9) * s
    w, h = glyph_size(e["glyph"], k * s)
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
    if e["glyph"] in TEXT_GLYPHS:
        fill = S.mix(color, st.bg, .78) if e.get("color") or st.fill != "none" else st.bg
        stroke = S.darker(color, .3) if e["glyph"] == "box" else "none"
        sw = max(st.stroke, .5)
        dash = ""
        if e.get("hypothesis"):      # proposed, not seen: a dashed, heavier outline round a paler fill
            dash = f' stroke-dasharray="{st.dash}"'
            stroke, sw = doc.proposed_edge(color), sw * st.proposed_stroke
            fill = S.mix(color, st.bg, max(.78, st.proposed_tint)) if st.fill != "none" else st.bg
        if e["glyph"] == "box":
            parts.append(f'<rect x="{f(x - w / 2)}" y="{f(y - h / 2)}" width="{f(w)}" height="{f(h)}" '
                         f'rx="{f(min(st.radius * 1.5, h / 2))}" fill="{fill}" stroke="{stroke}" '
                         f'stroke-width="{f(sw)}"{dash}/>')
        parts.append(doc.text(x, y, lbl, max_w=n.get("bw") or (w - 10), eid=f"lbl-{eid}", weight=st.label_weight))
        label_pos = None
    else:
        gw, gh = glyph_size(e["glyph"], n["k"])
        if e["glyph"] in ("dna", "gene"):
            gw *= 1.2
        cnt = e.get("count", 1)
        for i in range(cnt):
            ox = (i - (cnt - 1) / 2) * gw * .45
            parts.append(G.draw(doc, e["glyph"], x + ox, y, gw, gh, proposed=bool(e.get("hypothesis")),
                                color=color if i % 2 == 0 else S.darker(color, .12)))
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
                       weight=st.label_weight, max_w=max(60, w * 1.8) if label_pos == "below" else 70,
                       cls="sc-label sc-movable")
    ida = esc(eid)
    return (f'<g id="{ida}" class="sc-el sc-entity" data-kind="entity" data-glyph="{e["glyph"]}" '
            f'data-label="{esc(lbl)}">{"".join(parts)}</g>{lab}')


def _label_xy(n, pos, st):
    if pos == "right":
        ring = 6 if n["e"].get("highlight") else 0       # clear of the highlight ring
        return n["x"] + n["w"] / 2 + 3 + ring, n.get("label_y", n["y"])
    return n["x"], n["y"] + n["h"] / 2 + 2 + (3 if n["e"].get("highlight") else 0)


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
    lines = wrap(lbl, 70 if pos == "right" else max(60, n["w"] * 1.8), st.font_size, bold)
    tw = max(measure(t, st.font_size, bold) for t in lines)
    th = len(lines) * st.font_size * 1.18
    if pos == "right":
        return lx, ly - th / 2, lx + tw, ly + th / 2
    return lx - tw / 2, ly, lx + tw / 2, ly + th


def _label_h(ctx, e, w, pos="below"):
    if e["glyph"] in TEXT_GLYPHS or not e["label"]:
        return 0
    lines = wrap(ctx.label(e["id"], e["label"]), 70 if pos == "right" else max(60, w * 1.8), ctx.st.font_size)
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
    k = _k(W)
    ents = [e for e in spec["entities"] if not ctx.hidden(e["id"])]
    rels = [r for r in spec["relations"] if not ctx.hidden(r["id"])]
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
    x0, x1 = MARGIN + 34 * k, W - MARGIN - 8
    maxr = max(rank.values(), default=0) or 1
    xs = {i: x0 + (x1 - x0) * (.12 + .76 * rank[i] / maxr) for i in nodes}
    nb = _neighbors(rels)
    gap = 10 * k

    # rows within a band when its entities do not fit side by side
    rows_of = {}
    for c in comps:
        mem = [i for i in nodes if nodes[i]["band"] == c["id"]]
        need = sum(nodes[i]["lw"] + gap for i in mem)
        nrows = 1 if c["type"] == "membrane" else max(1, math.ceil(need / max(1, (x1 - x0) * .92)))
        mem.sort(key=lambda i: (rank[i], i))
        rows_of[c["id"]] = [[i for j, i in enumerate(mem) if j % nrows == r] for r in range(nrows)]
    for _ in range(10):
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

    # labels beside the glyph, unless a relation leaves toward a neighbour on that side: then below it
    side = {}
    for i in nodes:
        right = [j for j in nb.get(i, []) if j in nodes and nodes[j]["band"] == nodes[i]["band"] and xs[j] > xs[i]]
        side[i] = "below" if right and cid[nodes[i]["band"]]["type"] != "membrane" else "right"
        nodes[i]["side"] = side[i]

    # vertical: band by band
    T = 12 * k                                     # bilayer thickness
    mem_over = max([nodes[i]["h"] / 2 - T / 2 for i in nodes if cid[nodes[i]["band"]]["type"] == "membrane"] + [0])
    y = MARGIN + (st.title_size * 2 if spec.get("show_title") and spec.get("title") else 0)
    bands = {}
    for c in comps:
        rows = rows_of[c["id"]]
        top = y
        if c["type"] == "membrane":
            bands[c["id"]] = (y, y + T)
            for i in rows[0]:
                nodes[i]["y"] = y + T / 2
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
            y += 14
        if c["type"] == "extracellular" and has_mem:
            y += max(0, mem_over - 4)
        y += 8 if inset else 2
        bands[c["id"]] = (top, y)
        if inset:
            y += 6
    H = y + MARGIN

    for i in nodes:
        nodes[i]["x"], nodes[i]["y"] = ctx.at(i, xs[i], nodes[i]["y"])
        if "label_y" in nodes[i]:
            nodes[i]["label_y"] += ctx.o(i).get("dy", 0) or 0

    # draw the compartments
    cell_top = next((bands[c["id"]][0] for c in comps if c["type"] == "membrane"), None)
    cyto = [c for c in comps if c["type"] in ("cytoplasm", "cell", "region")]
    lab_x = MARGIN + 3
    for c in comps:
        t, b = bands[c["id"]]
        role = COMPARTMENTS[c["type"]][1]
        colr = S.resolve_color(c.get("color"), st, role)
        cl = ctx.label(c["id"], c.get("label") or "")
        lab_size = st.small_size
        parts = []
        if c["type"] == "membrane":
            parts.append(G.draw(doc, "membrane", W / 2, (t + b) / 2, W - 2 * MARGIN, T,
                                color=colr if c.get("color") else None))
            if cl:
                parts.append(doc.text(lab_x, t - 3, cl, size=lab_size, anchor="start", color=st.muted,
                                      eid=f"lbl-{c['id']}", cls="sc-label sc-comp-label"))
        elif c["type"] == "extracellular":
            if cl:
                parts.append(doc.text(lab_x, t + lab_size + 1, cl, size=lab_size, anchor="start", color=st.muted,
                                      eid=f"lbl-{c['id']}", cls="sc-label sc-comp-label"))
        elif c in cyto:
            bottom = H - MARGIN
            a = st.compartment_fill
            if a > 0:
                parts.append(f'<rect x="{f(MARGIN)}" y="{f(t)}" width="{f(W - 2 * MARGIN)}" height="{f(bottom - t)}" '
                             f'fill="{S.mix(st.bg, colr, a)}"/>')
            if cl and not (has_mem and c["type"] == "cytoplasm" and cell_top is None):
                parts.append(doc.text(lab_x, t + (mem_over + 6 if has_mem else 0) + lab_size + 1, cl,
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
        doc.box(c["id"], MARGIN, t, W - 2 * MARGIN, b - t, kind="compartment", label=cl)

    _draw_relations(ctx, rels, nodes, back)
    for i, n in nodes.items():
        n["x0"] = n["x"]
        e = n["e"]
        doc.add("entities", _draw_entity(ctx, e, n, n["side"]))
        doc.box(i, n["x"] - n["w"] / 2, n["y"] - n["h"] / 2, n["w"], n["h"], kind="entity", label=e["label"],
                glyph=e["glyph"])
    H = _key(ctx, rels, H, W)
    doc.h = H


def _route_box(ctx, n):
    """The box a connector must leave from: the glyph, with its label when the label sits under it."""
    box = {"x": n["x"], "y": n["y"], "w": n["w"] + (8 if n["e"].get("highlight") else 0),
           "h": n["h"] + (8 if n["e"].get("highlight") else 0)}
    q = _label_rect(ctx, n, n.get("side"))
    if q and n.get("side") == "below":
        top, bot = box["y"] - box["h"] / 2, q[3] + 1
        box["y"], box["h"] = (top + bot) / 2, bot - top
    return box


def _draw_relations(ctx, rels, nodes, back):
    doc = ctx.doc
    curved = ctx.spec.get("routing") == "curved"
    drawn = []
    # the straight ones first: they have the fewest choices
    rels = sorted(rels, key=lambda r: (r["from"] in nodes and r["to"] in nodes and
                                       abs(nodes[r["from"]]["x"] - nodes[r["to"]]["x"]) > 4 and
                                       abs(nodes[r["from"]]["y"] - nodes[r["to"]]["y"]) > 4))
    for r in rels:
        if r["from"] not in nodes or r["to"] not in nodes:
            continue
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
        lbl = ctx.label(r["id"], r.get("label", ""))
        if not curved:
            pts = ortho_route(_route_box(ctx, a), _route_box(ctx, b), avoid, head_pad=2.5 if head != "none" else 1.5,
                              prefer="v" if a["band"] != b["band"] else "h", lines=drawn)
            drawn.extend(zip(pts, pts[1:]))
            doc.add("relations", relation(doc, r, a, b, RELATIONS, eid=r["id"], route=("poly", pts), avoid=avoid,
                                          label=lbl))
            continue
        bend = ctx.st.curve * (1.6 if (r["from"], r["to"]) in back else 1)
        if abs(a["x"] - b["x"]) < 6:
            bend *= .25
        p0 = clip_to_box(a["x"], a["y"], a["w"], a["h"], b["x"], b["y"])
        p1 = clip_to_box(b["x"], b["y"], b["w"], b["h"], a["x"], a["y"], pad=2.5 if head != "none" else 1.5)
        ends = ends_clear_of_labels(p0, p1, ra, rb)
        doc.add("relations", relation(doc, r, a, b, RELATIONS, bend=bend, eid=r["id"], ends=ends, avoid=avoid,
                                      label=lbl))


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
    k = _k(W)
    ents = [e for e in spec["entities"] if not ctx.hidden(e["id"])]
    rels = [r for r in spec["relations"] if not ctx.hidden(r["id"])]
    rank, back = _ranks(ents, rels)
    down = spec.get("direction") == "down"
    curved = spec.get("routing") == "curved"
    R = max(rank.values(), default=0) + 1
    box_w = 96 * k
    for _ in range(6):       # shrink text boxes and glyphs until the columns fit the page
        nodes = {}
        for e in ents:
            w, h = _node_size(ctx, e, k, box_w)
            lh = _label_h(ctx, e, w)
            nodes[e["id"]] = {"w": w, "h": h, "k": k * ctx.scale(e["id"]), "e": e, "lh": lh, "bw": box_w,
                              "lw": max(w, min(measure(ctx.label(e["id"], e["label"]), st.font_size), max(60, w * 1.8)))}
        if down:
            break
        need = sum(max([nodes[i]["lw"] for i in nodes if rank[i] == r] or [0]) for r in range(R)) + R * 16 * k
        if need <= W - 2 * MARGIN:
            break
        box_w *= .8
        k *= .9
    by_rank = [[i for i in nodes if rank[i] == r] for r in range(R)]
    nb = _neighbors(rels)
    top = MARGIN + (st.title_size * 2 if spec.get("show_title") and spec.get("title") else 0)
    # the main axis: columns (right) or rows (down)
    if not down:
        colw = [max(nodes[i]["lw"] for i in col) if col else 0 for col in by_rank]
        total = sum(colw)
        # a gap holds the label of each forward relation across it (from rank r to r + 1)
        need_gap = [18 * k] * max(R - 1, 0)
        for rr in rels:
            a_, b_ = rr["from"], rr["to"]
            if a_ in rank and b_ in rank and rank[b_] == rank[a_] + 1 and (a_, b_) not in back:
                lab = ctx.label(rr["id"], rr.get("label", ""))
                if lab:
                    edge = (nodes[a_]["lw"] - nodes[a_]["w"]) / 2 + (nodes[b_]["lw"] - nodes[b_]["w"]) / 2
                    need_gap[rank[a_]] = max(need_gap[rank[a_]], measure(lab, st.small_size) + 14 - edge)
        spare = W - 2 * MARGIN - total - sum(need_gap)
        extra = max(0, spare) / max(R, 1)
        main, cur = {}, MARGIN + extra / 2
        for r, col in enumerate(by_rank):
            for i in col:
                main[i] = cur + colw[r] / 2
            cur += colw[r] + (need_gap[r] if r < R - 1 else 0) + extra
        size = {i: nodes[i]["h"] + nodes[i]["lh"] for i in nodes}
    else:
        rowh = [max(nodes[i]["h"] + nodes[i]["lh"] for i in row) if row else 0 for row in by_rank]
        main, cur = {}, top + 4
        for r, row in enumerate(by_rank):
            for i in row:
                main[i] = cur + rowh[r] / 2
            cur += rowh[r] + 22 * k
        size = {i: nodes[i]["lw"] for i in nodes}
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
    for i, n in nodes.items():
        if down:
            x, y = cross[i], main[i] - n["lh"] / 2
        else:       # glyph centres on one line when their columns line up, whatever the height of each label
            x, y = main[i], cross[i] - lh_max / 2
        n["x"], n["y"] = ctx.at(i, x, y)
    # feedback (a relation back along the flow): a loop out above or below the row, clear of what lies between
    loops = {}
    if not down:
        def top_(n):
            return n["y"] - n["h"] / 2 - (5 if n["e"].get("state") else 0)

        def bot_(n):
            return n["y"] + n["h"] / 2 + n["lh"]
        for r in rels:
            if r["from"] not in nodes or r["to"] not in nodes:
                continue
            fwd = (r["from"], r["to"]) not in back and rank[r["to"]] > rank[r["from"]]
            if fwd:
                continue
            a, b = nodes[r["from"]], nodes[r["to"]]
            xl, xr = sorted((a["x"], b["x"]))
            between = [n for i, n in nodes.items() if i not in (r["from"], r["to"]) and xl - n["w"] / 2 < n["x"] < xr + n["w"] / 2]
            row = (a["y"] + b["y"]) / 2
            above_block = [n for n in between if n["y"] < row - 4]
            below_block = [n for n in between if n["y"] > row + 4]
            side = "above" if len(above_block) < len(below_block) else "below"
            if side == "below":
                p0 = (a["x"], bot_(a) + 1)
                p1 = (b["x"], bot_(b) + 3)
                floor = max([bot_(n) for n in between] + [p0[1], p1[1]])
                depth = (floor + 12 * k - max(p0[1], p1[1])) / .75
            else:
                p0 = (a["x"], top_(a) - 1)
                p1 = (b["x"], top_(b) - 3)
                ceil = min([top_(n) for n in between] + [p0[1], p1[1]])
                depth = -(min(p0[1], p1[1]) - ceil + 12 * k) / .75
            loops[r["id"]] = [p0, p1, depth]
        low = min([min(p0[1], p1[1]) + .75 * d for p0, p1, d in loops.values()] + [top])
        if low < top:                     # loops over the row: move everything down to make room
            dy = top - low + (st.small_size + 4)
            for n in nodes.values():
                n["y"] += dy
            for lp in loops.values():
                lp[0] = (lp[0][0], lp[0][1] + dy)
                lp[1] = (lp[1][0], lp[1][1] + dy)
    ymax = max((n["y"] + n["h"] / 2 + n["lh"] for n in nodes.values()), default=top + 40)
    ymax = max([ymax] + [max(p0[1], p1[1]) + .75 * d + st.small_size + 6 for p0, p1, d in loops.values() if d > 0])
    H = ymax + MARGIN + 4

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

    for r in rels:
        if r["from"] not in nodes or r["to"] not in nodes:
            continue
        a, b = nodes[r["from"]], nodes[r["to"]]
        fwd = (r["from"], r["to"]) not in back and rank[r["to"]] > rank[r["from"]]
        avoid = []
        for j, n in nodes.items():
            lab = (n["x"] - n["lw"] / 2, n["y"] + n["h"] / 2 + 1, n["x"] + n["lw"] / 2, n["y"] + n["h"] / 2 + n["lh"])
            if n["lh"]:
                avoid.append(lab)
            if j not in (r["from"], r["to"]):
                avoid.append((n["x"] - n["w"] / 2, n["y"] - n["h"] / 2, n["x"] + n["w"] / 2, n["y"] + n["h"] / 2))
        head = RELATIONS.get(r["type"], ("solid", "arrow", ""))[1]
        hp = 3 if head != "none" else 1.5
        if fwd and not down:
            p0, p1 = (a["x"] + a["w"] / 2 + 2, a["y"]), (b["x"] - b["w"] / 2 - hp, b["y"])
            lo, hi = max(a["y"], b["y"]) - min(a["h"], b["h"]) / 2 + 2, min(a["y"], b["y"]) + min(a["h"], b["h"]) / 2 - 2
            if lo <= hi:      # their glyphs overlap in height: one straight line, no jog
                yy = min(max((a["y"] + b["y"]) / 2, lo), hi)
                p0, p1 = (p0[0], yy), (p1[0], yy)
            route = ("poly", elbow(p0, p1, "h")) if not curved else (p0, p1, (1, 0), (1, 0))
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
        doc.add("relations", relation(doc, r, a, b, RELATIONS, eid=r["id"], route=route, avoid=avoid,
                                      bend=st.curve * (2.2 if route is None else .6),
                                      label=ctx.label(r["id"], r.get("label", ""))))
    for i, n in nodes.items():
        doc.add("entities", _draw_entity(ctx, n["e"], n, "below"))
        doc.box(i, n["x"] - n["w"] / 2, n["y"] - n["h"] / 2, n["w"], n["h"], kind="entity", label=n["e"]["label"],
                glyph=n["e"]["glyph"])
    doc.h = _key(ctx, rels, H, W)
