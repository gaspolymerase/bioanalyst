"""Experimental designs, read left to right: who (the subjects), split into groups, what happens when (a timeline
with point events and periods, or a chain of steps), and what is measured (the readouts).

Drawn as the journals draw them (docs/SCHEMATICS-DESIGN-STUDY.md, the experiment section):

    connectors   straight or at right angles: the subjects split into their groups along a bracket, the groups
                 join the timeline (or the first step) along a bus; never a fan of S-curves
    the axis     one horizontal axis; a tick and its time under it for every time named; long gaps broken (//) when
                 the times are drawn in order rather than to scale
    events       a point event comes down onto the axis from above: its label, its icon (all icons one size) and a
                 short arrow; events at the same time share one place
    periods      bars parallel to the axis, under it, each in the first free lane, the label inside when it fits;
                 a period given to some groups runs in those groups' rows
    sampling     a readout given times ("t": [0, 7, 14]) is a row of dots under the axis, a sampling matrix
    readouts     a column at the right gathered by a square bracket, icons one size, labels beside them
    steps        a workflow as icons in a row with captions under, straight arrows between them; a long chain
                 returns to the next row along a right-angled carriage return
"""

import math

from .. import glyphs as G
from .. import styles as S
from ..svg import esc, f, measure, wrap
from .common import MARGIN, Ctx, block_arrow, bracket, bus, fit_glyph, poly_path, step_badge

UNIT = {"day": "Day", "days": "Day", "d": "Day", "week": "Week", "weeks": "Week", "wk": "Week", "hour": "h",
        "hours": "h", "h": "h", "min": "min", "minute": "min", "minutes": "min", "month": "Month", "months": "Month",
        "s": "s", "sec": "s", "year": "Year"}

GROUP_ROLES = ("neutral", "accent", "accent_2", "enzyme", "kinase", "ligand", "tf")


def _tlabel(t, unit, fmt=""):
    tt = int(t) if float(t).is_integer() else t
    if fmt:
        try:
            return fmt.format(t=tt)
        except (KeyError, ValueError, IndexError):
            pass
    u = UNIT.get(unit.lower(), unit)
    if u in ("h", "min", "s"):
        return f"{tt} {u}"
    return f"{u} {tt}"


def _group_colors(st, groups):
    """A colour per group: the first (usually the control) grey, then the accents; a group's own colour wins."""
    out = {}
    for i, g in enumerate(groups):
        out[g["id"]] = S.resolve_color(g.get("color"), st, GROUP_ROLES[i % len(GROUP_ROLES)]) if g.get("color") \
            else st.color(GROUP_ROLES[i % len(GROUP_ROLES)])
    return out


def layout(doc, spec, W):
    ctx = Ctx(doc, spec)
    st = doc.style
    for key in ("rows", "connectors", "timeline", "events", "steps", "groups", "subjects", "readouts"):
        doc.layer(key)                            # drawing order: guides under bars, connectors under icons
    k = max(.85, min(1.5, W / 480))
    fs = st.font_size
    groups = [g for g in spec.get("groups", []) if not ctx.hidden(g["id"])]
    reads = [r for r in spec.get("readouts", []) if not ctx.hidden(r["id"])]
    subj = spec.get("subjects") if spec.get("subjects") and not ctx.hidden("subjects") else None
    top = MARGIN + (st.title_size * 2 if spec.get("show_title") and spec.get("title") else 0)
    gcol = _group_colors(st, groups)
    for g in groups:
        g["_color"] = ctx.color(g["id"], gcol[g["id"]])

    # column widths -------------------------------------------------------------------------------
    sbox = 34 * k * (ctx.scale("subjects") if subj else 1)
    subj_w = 0
    if subj:
        gw, _ = fit_glyph(subj["glyph"], sbox)
        lab = ctx.label("subjects", subj.get("label", ""))
        lab_w = max([measure(l, fs) for l in wrap(lab, 100 * k, fs)] + [0])
        subj_w = max(gw, min(lab_w, 100 * k), measure(subj.get("n", ""), st.small_size)) + 4
    pill_h = fs * 1.75
    grp_w = 0
    if groups:
        grp_w = max(measure(ctx.label(g["id"], g["label"]), fs, True) for g in groups) + 14
        grp_w = max(grp_w, max([measure(g.get("detail", ""), st.small_size) for g in groups] + [0]))
        grp_w = min(grp_w, W * .26)
    ib = 16 * k                                   # one icon size for every icon in the figure
    timed = [r for r in reads if r.get("t")]
    listed = [r for r in reads if not r.get("t")]
    read_w = 0
    if reads:
        read_w = min(max(measure(ctx.label(r["id"], r["label"]), fs) for r in reads), 92 * k) + ib + 14
    c_split = 16 * k if subj and groups else (14 * k if subj else 0)
    c_join = 14 * k if groups else 0
    x_subj = MARGIN
    x_grp = x_subj + subj_w + c_split
    x_main0 = x_grp + grp_w + c_join if groups else x_subj + subj_w + c_split
    x_main1 = W - MARGIN - (read_w + 10 * k if reads else 0)

    if spec.get("timeline"):
        blk = _timeline(ctx, spec["timeline"], groups, timed, x_main0, x_main1, top, k, ib)
    else:
        blk = _steps(ctx, spec.get("steps", []), x_main0, x_main1, top, k, ib)
    y_mid, y_top, y_bot, rows = blk["mid"], blk["top"], blk["bottom"], blk["rows"]

    # groups: pills in their rows, or stacked around the axis --------------------------------------
    gpos = {}
    if groups:
        rh = pill_h + (st.small_size * 1.25 if any(g.get("detail") for g in groups) else 0) + 6
        if rows:
            for g in groups:
                gpos[g["id"]] = rows.get(g["id"], y_mid)
        else:
            y0 = y_mid - rh * (len(groups) - 1) / 2
            for i, g in enumerate(groups):
                gpos[g["id"]] = y0 + i * rh
        for g in groups:
            gx, gy = ctx.at(g["id"], x_grp, gpos[g["id"]])
            col = g["_color"]
            lbl = ctx.label(g["id"], g["label"])
            w = grp_w                             # one width: the pills line up, and so do their connectors
            g["_w"] = w
            fill = S.mix(col, st.bg, .78) if st.fill != "none" else st.bg
            body = (f'<rect x="{f(gx)}" y="{f(gy - pill_h / 2)}" width="{f(w)}" height="{f(pill_h)}" '
                    f'rx="{f(pill_h / 2)}" fill="{fill}" stroke="{S.darker(col, .15) if st.fill != "none" else st.ink}" '
                    f'stroke-width="{f(max(st.stroke, .5))}"/>'
                    + doc.text(gx + w / 2, gy, lbl, eid=f"lbl-{g['id']}", weight="bold",
                               color=S.text_on(fill, st)))
            if g.get("detail"):
                body += doc.text(gx + w / 2, gy + pill_h / 2 + 1.5, g["detail"], size=st.small_size, color=st.muted,
                                 baseline="top")
                y_bot = max(y_bot, gy + pill_h / 2 + 2 + st.small_size * 1.2)
            if g.get("n"):
                body += doc.text(gx + w + 3, gy, g["n"], size=st.small_size, anchor="start", color=st.muted)
            doc.add("groups", f'<g id="{esc(g["id"])}" class="sc-el sc-group" data-kind="group" '
                              f'data-label="{esc(lbl)}">{body}</g>')
            doc.box(g["id"], gx, gy - pill_h / 2, w, pill_h, kind="group", label=lbl)
            gpos[g["id"]] = gy
            y_top = min(y_top, gy - pill_h / 2 - 2)
            y_bot = max(y_bot, gy + pill_h / 2 + 2)

    # the subjects, split into the groups along a bracket ------------------------------------------
    if subj:
        gw, gh = fit_glyph(subj["glyph"], sbox)
        sy0 = (min(gpos.values()) + max(gpos.values())) / 2 if gpos else y_mid
        sx, sy = ctx.at("subjects", x_subj + subj_w / 2, sy0)
        body = G.draw(doc, subj["glyph"], sx, sy, gw, gh)
        ly = sy + gh / 2 + 3
        if subj.get("label"):
            lab = ctx.label("subjects", subj["label"])
            body += doc.text(sx, ly, lab, max_w=100 * k, eid="lbl-subjects", baseline="top")
            ly += fs * 1.18 * len(wrap(lab, 100 * k, fs)) + 1
        if subj.get("n"):
            body += doc.text(sx, ly, subj["n"], size=st.small_size, color=st.muted, baseline="top")
            ly += st.small_size * 1.25
        doc.add("subjects", f'<g id="subjects" class="sc-el sc-subjects" data-kind="subjects" '
                            f'data-glyph="{subj["glyph"]}">{body}</g>')
        doc.box("subjects", sx - gw / 2, sy - gh / 2, gw, gh, kind="subjects", label=subj.get("label", ""))
        y_top = min(y_top, sy - gh / 2 - 3)
        y_bot = max(y_bot, ly + 3)
        tx = sx + gw / 2 + 3
        if len(gpos) > 1:
            spine = x_grp - c_split * .45
            dsts = [(x_grp - 1.5, gy) for gy in gpos.values()]
            doc.add("connectors", bus(doc, (tx, sy), dsts, spine, color=st.muted, w=st.line))
        elif gpos:
            gy = next(iter(gpos.values()))
            doc.add("connectors", f'<path d="{poly_path([(tx, sy), (x_grp - c_split * .45, sy), (x_grp - c_split * .45, gy), (x_grp - 2, gy)])}" '
                                  f'{doc.line_paint(st.muted, st.line)} marker-end="{doc.marker("arrow", st.muted)}"/>')
        else:
            doc.add("connectors", f'<path d="M{f(tx)},{f(sy)} L{f(blk["entry"][0] - 3)},{f(sy)}" '
                                  f'{doc.line_paint(st.muted, st.line)} marker-end="{doc.marker("arrow", st.muted)}"/>')

    # the groups join the timeline (or the first step) along a bus; with rows, each row runs on --------
    if gpos:
        ex, ey = blk["entry"]
        if rows:
            parts = []
            for g in groups:
                gy = gpos[g["id"]]
                parts.append(f'<path d="M{f(x_grp + g["_w"] + 2)},{f(gy)} L{f(blk["row_end"])},{f(gy)}" '
                             f'{doc.line_paint(st.rule, st.line * .7, "1 2")}/>')
            doc.add("rows", "".join(parts))
        else:
            spine = x_main0 - c_join * .5
            srcs = [(x_grp + g["_w"] + 1.5, gpos[g["id"]]) for g in groups]
            if blk.get("axis"):
                doc.add("connectors", bus(doc, srcs, (ex, ey), spine, color=st.muted, w=st.line))
            else:
                doc.add("connectors", bus(doc, srcs, (ex - 3, ey), spine, color=st.muted, w=st.line, head="arrow"))

    # readouts: timed ones are the sampling rows (their names at the row's end), the rest a bracketed list ---
    if reads:
        rx = x_main1 + 10 * k
        cells = []
        for r in timed:
            cells.append((r, blk["sample_rows"][r["id"]]))
        if listed:
            gap = 4
            hs = [max(ib, fs * 1.5 * len(wrap(ctx.label(r["id"], r["label"]), read_w - ib - 8, fs))) + gap for r in listed]
            total = sum(hs)
            cy = blk["read_mid"] - total / 2
            ys = []
            for r, h in zip(listed, hs):
                ys.append(cy + h / 2)
                cy += h
            if len(listed) > 1:
                doc.add("connectors", bracket(doc, rx - 4 * k, ys[0], ys[-1], tick=3 * k, color=st.muted, w=st.line))
            if blk.get("exit"):                   # a workflow's last step points at what is measured
                ex_, ey_ = blk["exit"]
                doc.add("connectors", f'<path d="M{f(ex_)},{f(ey_)} L{f(rx - 7 * k)},{f(ey_)}" '
                                      f'{doc.line_paint(st.muted, st.line)} marker-end="{doc.marker("arrow", st.muted)}"/>')
            for r, y in zip(listed, ys):
                cells.append((r, y))
            y_top = min(y_top, ys[0] - hs[0] / 2)
            y_bot = max(y_bot, ys[-1] + hs[-1] / 2)
        for r, y in cells:
            px, py = ctx.at(r["id"], rx + ib / 2, y)
            lbl = ctx.label(r["id"], r["label"])
            gw, gh = fit_glyph(r["glyph"], ib * ctx.scale(r["id"]))
            body = G.draw(doc, r["glyph"], px, py, gw, gh)
            body += doc.text(px + ib / 2 + 4, py - (fs * .5 if r.get("detail") else 0), lbl, anchor="start",
                             max_w=read_w - ib - 8, eid=f"lbl-{r['id']}")
            if r.get("detail"):
                body += doc.text(px + ib / 2 + 4, py + fs * .75, r["detail"], size=st.small_size, anchor="start",
                                 color=st.muted)
            doc.add("readouts", f'<g id="{esc(r["id"])}" class="sc-el sc-readout" data-kind="readout" '
                                f'data-glyph="{r["glyph"]}" data-label="{esc(lbl)}">{body}</g>')
            doc.box(r["id"], px - ib / 2, py - ib / 2, read_w, ib, kind="readout", label=lbl)
    doc.h = y_bot + MARGIN
    if y_top < top:     # something rose above the top margin: move everything down
        shift = top - y_top
        for key, _, items in doc.layers:
            items[:] = [f'<g transform="translate(0 {f(shift)})">{"".join(items)}</g>'] if items else items
        for b in doc.boxes.values():
            b["y"] = round(b["y"] + shift, 2)
        doc.h += shift


# ------------------------------------------------------------------ the timeline
def _scale(ts, x0, x1):
    """Times to x: linear, or in order (equal steps) when the gaps differ more than five-fold. Returns
    (sc, mode, breaks): breaks are the x of gaps drawn shorter than they are (an axis break goes there)."""
    if len(ts) == 1:
        return (lambda t: (x0 + x1) / 2), "linear", []
    gaps = [b - a for a, b in zip(ts, ts[1:])]
    pad = (x1 - x0) * .05
    if max(gaps) > 5 * min(gaps):
        idx = {t: i for i, t in enumerate(ts)}
        n = len(ts) - 1

        def sc(t):
            if t in idx:
                return x0 + pad + (x1 - x0 - 2 * pad) * idx[t] / n
            for a, b in zip(ts, ts[1:]):
                if a <= t <= b:
                    return sc(a) + (sc(b) - sc(a)) * (t - a) / (b - a)
            return x0
        med = sorted(gaps)[len(gaps) // 2]
        breaks = [(sc(a) + sc(b)) / 2 for a, b in zip(ts, ts[1:]) if b - a > 2.5 * med]
        return sc, "ordinal", breaks
    lo, hi = ts[0], ts[-1]
    return (lambda t: x0 + pad + (x1 - x0 - 2 * pad) * (t - lo) / (hi - lo)), "linear", []


def _lanes(periods):
    """Greedy lanes: a period goes in the first lane free at its start. Returns ({id: lane}, n)."""
    ends, lane = [], {}
    for e in sorted(periods, key=lambda e: (e["t"], e["t_end"])):
        li = next((i for i, end in enumerate(ends) if end <= e["t"]), None)
        if li is None:
            ends.append(e["t_end"])
            li = len(ends) - 1
        else:
            ends[li] = e["t_end"]
        lane[e["id"]] = li
    return lane, len(ends)


def _period_bar(ctx, e, a, b, y, col, lbl, k, x_limit):
    """A period: a rounded bar from a to b centred on y, its label inside when it fits, else after it."""
    doc, st = ctx.doc, ctx.st
    h = st.font_size * 1.45
    fill = S.mix(col, st.bg, .62) if st.fill != "none" else st.bg
    edge = S.darker(col, .12) if st.fill != "none" else st.ink
    out = [f'<rect x="{f(a)}" y="{f(y - h / 2)}" width="{f(max(b - a, 2))}" height="{f(h)}" rx="{f(min(h / 2, 3 * k))}" '
           f'fill="{fill}" stroke="{edge}" stroke-width="{f(max(st.stroke, .5))}"/>']
    if measure(lbl, st.small_size) < b - a - 6:
        out.append(doc.text((a + b) / 2, y, lbl, size=st.small_size, color=S.text_on(fill, st),
                            eid=f"lbl-{e['id']}"))
        right = b
    elif b + 4 + measure(lbl, st.small_size) <= x_limit:
        out.append(doc.text(b + 4, y, lbl, size=st.small_size, anchor="start", color=st.ink, eid=f"lbl-{e['id']}"))
        right = b + 4 + measure(lbl, st.small_size)
    else:
        out.append(doc.text(a - 4, y, lbl, size=st.small_size, anchor="end", color=st.ink, eid=f"lbl-{e['id']}"))
        right = b
    return "".join(out), right


def _timeline(ctx, tl, groups, timed, x0, x1, top, k, ib):
    doc, st = ctx.doc, ctx.st
    fs = st.font_size
    events = [e for e in tl["events"] if not ctx.hidden(e["id"])]
    ts = sorted({e["t"] for e in events} | {e["t_end"] for e in events if e.get("t_end") is not None}
                | {t for r in timed for t in r["t"]})
    sc, _mode, breaks = _scale(ts, x0, x1)
    unit, fmt = tl.get("unit", "day"), tl.get("label_format", "")

    # point events on the axis (not given to groups), merged by time
    points = [e for e in events if e["kind"] == "point" and not e.get("groups")]
    merged = {}
    for e in points:
        merged.setdefault(e["t"], []).append(e)
    spots = sorted(merged.items())
    xs = [sc(t) for t, _ in spots]
    line_h = fs * 1.2
    labs = []
    for i, (t, es) in enumerate(spots):
        room = min([abs(xs[i] - xs[j]) for j in (i - 1, i + 1) if 0 <= j < len(xs)] + [140 * k]) - 6
        room = max(44 * k, min(118 * k, room))
        lines = []
        for e in es:
            lines += wrap(ctx.label(e["id"], e["label"]), room, fs)
        w = max([measure(l, fs) for l in lines] + [0])
        labs.append({"x": xs[i], "lines": lines, "w": w, "es": es, "t": t})
    placed = []
    for L in labs:                                # greedy levels: level 0 sits on the icons
        lv = 0
        while any(p["lv"] == lv and abs(p["x"] - L["x"]) < (p["w"] + L["w"]) / 2 + 5 for p in placed):
            lv += 1
        L["lv"] = lv
        placed.append(L)
    nlev = max([L["lv"] for L in labs] + [-1]) + 1
    lvl_h = max([len(L["lines"]) for L in labs] + [1]) * line_h + 3
    y_ic_top = top + nlev * lvl_h + 3
    stem = 8 * k
    y_axis = y_ic_top + ib + stem
    x_end = x1

    # the axis, its ticks and times, and its breaks
    parts = [f'<path d="M{f(x0)},{f(y_axis)} L{f(x_end)},{f(y_axis)}" {doc.line_paint(st.ink, st.line * 1.1)} '
             f'marker-end="{doc.marker("arrow", st.ink)}"/>']
    tick_labels = []
    for t in ts:
        tx = sc(t)
        parts.append(f'<path d="M{f(tx)},{f(y_axis)} L{f(tx)},{f(y_axis + 3 * k)}" {doc.line_paint(st.ink, st.line)}/>')
        tick_labels.append((tx, _tlabel(t, unit, fmt)))
    # times under the ticks; when two would touch, the later one drops a line
    prev_r, row2 = -1e9, set()
    for i, (tx, s) in enumerate(tick_labels):
        w = measure(s, st.small_size)
        if tx - w / 2 < prev_r + 3:
            row2.add(i)
        else:
            prev_r = tx + w / 2
    for i, (tx, s) in enumerate(tick_labels):
        parts.append(doc.text(tx, y_axis + 3 * k + st.small_size * (1.0 if i not in row2 else 2.2), s,
                              size=st.small_size, color=st.muted))
    for bx in breaks:
        gap = 2.2 * k
        parts.append(f'<path d="M{f(bx - gap - 2 * k)},{f(y_axis + 3.5 * k)} L{f(bx - gap + 2 * k)},{f(y_axis - 3.5 * k)} '
                     f'M{f(bx + gap - 2 * k)},{f(y_axis + 3.5 * k)} L{f(bx + gap + 2 * k)},{f(y_axis - 3.5 * k)}" '
                     f'{doc.line_paint(st.ink, st.line)}/>'
                     f'<rect x="{f(bx - gap + .4)}" y="{f(y_axis - 1.5)}" width="{f(2 * gap - .8)}" height="3" fill="{st.bg}"/>')
    doc.add("timeline", f'<g id="timeline-axis" class="sc-el sc-axis" data-kind="axis">{"".join(parts)}</g>')
    doc.box("timeline-axis", x0, y_axis - 3, x_end - x0, 6, kind="axis")
    y = y_axis + 3 * k + st.small_size * (2.0 if not row2 else 3.2) + 3

    # point events: label, icons, arrow onto the axis
    for L in labs:
        x = L["x"]
        es = L["es"]
        eid = es[0]["id"]
        col = ctx.color(eid, es[0].get("color"), "accent")
        out = []
        icons = [e["glyph"] for e in es if e.get("glyph")]
        if icons:
            sizes = [fit_glyph(g, ib * ctx.scale(e["id"])) for g, e in zip(icons, [e for e in es if e.get("glyph")])]
            tot = sum(w for w, _ in sizes) + 2 * (len(sizes) - 1)
            cx = x - tot / 2
            for g, (w, h) in zip(icons, sizes):
                out.append(G.draw(doc, g, cx + w / 2, y_ic_top + ib / 2, w, h))
                cx += w + 2
            out.append(f'<path d="M{f(x)},{f(y_ic_top + ib + 1.5)} L{f(x)},{f(y_axis - 1.2)}" '
                       f'{doc.line_paint(st.ink, st.line)} marker-end="{doc.marker("arrow", st.ink)}"/>')
            stem_top = y_ic_top
        else:
            out.append(f'<path d="M{f(x)},{f(y_ic_top + ib * .25)} L{f(x)},{f(y_axis - 1.2)}" '
                       f'{doc.line_paint(col, st.line * 1.6)} marker-end="{doc.marker("arrow", col)}"/>')
            stem_top = y_ic_top + ib * .25
        lb = y_ic_top - 3 - L["lv"] * lvl_h                 # the bottom of this label block
        n = len(L["lines"])
        ly = lb - n * line_h / 2
        lx, ly = ctx.at(f"lbl-{eid}", x, ly)
        out.append(doc.text(lx, ly, "\n".join(L["lines"]), eid=f"lbl-{eid}", cls="sc-label sc-movable"))
        if L["lv"]:
            out.append(f'<path d="M{f(x)},{f(lb + 1)} L{f(x)},{f(stem_top - 1.5)}" '
                       f'{doc.line_paint(st.rule, st.line * .7)}/>')
        lbl = " / ".join(ctx.label(e["id"], e["label"]) for e in es)
        ids = " ".join(e["id"] for e in es[1:])
        extra = f' data-also="{esc(ids)}"' if ids else ""
        doc.add("events", f'<g id="{esc(eid)}" class="sc-el sc-event" data-kind="event" data-label="{esc(lbl)}"{extra}>'
                          f'{"".join(out)}</g>')
        doc.box(eid, x - ib / 2, y_ic_top, ib, ib + stem, kind="event", label=lbl)

    # periods on the axis's own lanes, under the times
    gen = [e for e in events if e["kind"] == "period" and not e.get("groups")]
    lane, nl = _lanes(gen)
    lane_h = fs * 1.95
    for e in gen:
        a, b = sc(e["t"]), sc(e["t_end"])
        yy = y + lane[e["id"]] * lane_h + lane_h / 2
        col = ctx.color(e["id"], e.get("color"), "accent")
        lbl = ctx.label(e["id"], e["label"])
        body, _ = _period_bar(ctx, e, a, b, yy, col, lbl, k, x_end)
        top_bar = yy - fs * 1.45 / 2
        body = (f'<path d="M{f(a)},{f(y_axis + 3.5 * k)} L{f(a)},{f(top_bar)} M{f(b)},{f(y_axis + 3.5 * k)} '
                f'L{f(b)},{f(top_bar)}" {doc.line_paint(st.rule, st.line * .8, "1 1.6")}/>') + body
        doc.add("events", f'<g id="{esc(e["id"])}" class="sc-el sc-event sc-period" data-kind="event" '
                          f'data-label="{esc(lbl)}">{body}</g>')
        doc.box(e["id"], a, yy - fs * .75, b - a, fs * 1.5, kind="event", label=lbl)
    y += nl * lane_h + (3 if nl else 0)

    # group rows: the group's periods (in lanes) and its own point events
    rows = {}
    gev = [e for e in events if e.get("groups")]
    if groups and gev:
        detail = any(g.get("detail") for g in groups)
        rh = max(fs * 2.3, 15) + (st.small_size * 1.1 if detail else 0)
        y += 2
        for gi, g in enumerate(groups):
            mine = [e for e in gev if g["id"] in e["groups"]]
            lane_g, n = _lanes([e for e in mine if e["kind"] == "period"])
            n = max(1, n)
            rows[g["id"]] = y + rh / 2 - (st.small_size * .55 if detail else 0)
            col = g["_color"]
            pts = [e for e in mine if e["kind"] != "period"]
            dx = {}                                # events that fall on one tick in one row stand side by side
            for e in pts:
                same = [q for q in pts if abs(sc(q["t"]) - sc(e["t"])) < 1]
                if len(same) > 1:
                    dx[e["id"]] = (same.index(e) - (len(same) - 1) / 2) * 7.5 * k
            for e in mine:
                lbl = ctx.label(e["id"], e["label"])
                gy = rows[g["id"]] + lane_g.get(e["id"], 0) * fs * 1.75
                if e["kind"] == "period":
                    body, _ = _period_bar(ctx, e, sc(e["t"]), sc(e["t_end"]), gy, col, lbl, k, x_end)
                else:
                    tx = sc(e["t"]) + dx.get(e["id"], 0)
                    mcol = S.resolve_color(e["color"], st, "accent") if e.get("color") else S.darker(col, .1)
                    body = _row_marker(ctx, e.get("marker") or "down", tx, gy, k, mcol, lbl,
                                       crowded=e["id"] in dx)
                doc.add("events", f'<g id="{esc(e["id"])}-{esc(g["id"])}" class="sc-el sc-event" data-kind="event" '
                                  f'data-label="{esc(lbl)}" data-group="{esc(g["id"])}">{body}</g>')
            y += rh + (n - 1) * fs * 1.75
    # sampling rows: a dot at every time a readout is taken
    sample_rows = {}
    if timed:
        y += 3
        rh = fs * 1.8
        for r in timed:
            ry = y + rh / 2
            sample_rows[r["id"]] = ry
            col = ctx.color(r["id"], r.get("color"), "accent_2")
            body = [f'<path d="M{f(x0)},{f(ry)} L{f(x_end)},{f(ry)}" {doc.line_paint(st.rule, st.line * .7, "1 2")}/>']
            for t in r["t"]:
                body.append(f'<circle cx="{f(sc(t))}" cy="{f(ry)}" r="{f(2.3 * k)}" fill="{col}" '
                            f'stroke="{S.darker(col, .25)}" stroke-width="{f(max(.3, st.stroke * .6))}"/>')
            doc.add("rows", f'<g id="{esc(r["id"])}-row" class="sc-el sc-sampling" data-kind="sampling">{"".join(body)}</g>')
            y += rh
    return {"mid": y_axis, "top": top, "bottom": y, "rows": rows, "entry": (x0, y_axis), "axis": True,
            "row_end": x_end, "sample_rows": sample_rows, "read_mid": y_axis}


def _row_marker(ctx, kind, tx, gy, k, col, lbl, crowded=False):
    """One event in a group's row: a small filled mark on the row with its label. A short label (a dose, "x2")
    sits over the mark; a longer one beside it."""
    doc, st = ctx.doc, ctx.st
    r = 3.1 * k
    edge = f'stroke="{S.darker(col, .3)}" stroke-width="{f(max(.3, st.stroke * .6))}" stroke-linejoin="round"'
    if kind == "up":
        mark = (f'<path d="M{f(tx - r)},{f(gy + r * .8)} L{f(tx + r)},{f(gy + r * .8)} L{f(tx)},{f(gy - r)} Z" '
                f'fill="{col}" {edge}/>')
    elif kind == "dot":
        mark = f'<circle cx="{f(tx)}" cy="{f(gy)}" r="{f(r * .8)}" fill="{col}" {edge}/>'
    elif kind == "diamond":
        mark = (f'<path d="M{f(tx - r)},{f(gy)} L{f(tx)},{f(gy - r)} L{f(tx + r)},{f(gy)} L{f(tx)},{f(gy + r)} Z" '
                f'fill="{col}" {edge}/>')
    elif kind == "none":
        mark = ""
    else:
        mark = (f'<path d="M{f(tx - r)},{f(gy - r * .8)} L{f(tx + r)},{f(gy - r * .8)} L{f(tx)},{f(gy + r)} Z" '
                f'fill="{col}" {edge}/>')
    if not lbl:
        return mark
    short = len(lbl) <= 4
    if kind == "none":
        return mark + doc.text(tx, gy, lbl, size=st.small_size, color=st.ink)
    if short or crowded:
        return mark + doc.text(tx, gy - r - st.small_size * .55, lbl if short else lbl[:6], size=st.small_size * .92,
                               color=st.ink)
    return mark + doc.text(tx + r + 1.5 * k, gy, lbl, size=st.small_size, anchor="start", color=st.ink)


# ------------------------------------------------------------------ steps (a workflow)
def _steps(ctx, steps, x0, x1, top, k, ib):
    doc, st = ctx.doc, ctx.st
    fs = st.font_size
    steps = [s for s in steps if not ctx.hidden(s["id"])]
    if not steps:
        return {"mid": top + 30, "top": top, "bottom": top + 60, "rows": {}, "entry": (x0, top + 30),
                "sample_rows": {}, "read_mid": top + 30, "row_end": x1}
    gs = 28 * k                                        # the icon box: every step's icon the same size
    bold = st.key in ("cell", "soft3d")
    arrows = [ctx.label(s["id"] + "-arrow", s.get("arrow", "")) for s in steps]
    block = st.flow_arrow == "block"
    bh = max(st.small_size * 2.1, 9 * k)               # a block arrow's height at the head
    min_col = max(gs + 22 * k, 54 * k, max(measure(a, st.small_size) + 14 for a in arrows) + gs * .6)
    if block:
        min_col = max(min_col, gs + 26 * k, max(measure(a, st.small_size) for a in arrows) + bh * .9 + gs + 12 * k)
    blen = max([measure(a, st.small_size) + bh * .9 + 4 for a in arrows if a] + [20 * k])
    per_row = max(1, min(len(steps), int((x1 - x0) // min_col)))
    nrows = math.ceil(len(steps) / per_row)
    per_row = math.ceil(len(steps) / nrows)            # balance the rows
    colw = (x1 - x0) / per_row
    capw = colw - 10
    y = top + (st.small_size * 1.4 if any(arrows) and not block else 2)
    centers, row_bottom = {}, []
    for r in range(nrows):
        row = steps[r * per_row:(r + 1) * per_row]
        lab_h = max(len(wrap(ctx.label(s["id"], s["label"]), capw, fs, bold)) * fs * 1.2 +
                    (len(wrap(s["detail"], capw, st.small_size)) * st.small_size * 1.2 + 1 if s.get("detail") else 0)
                    for s in row)
        cy = y + gs / 2
        for j, s in enumerate(row):
            centers[s["id"]] = (x0 + colw * (j + .5), cy)
        row_bottom.append(cy + gs / 2 + 3 + lab_h)
        y = row_bottom[-1] + 16 * k + (st.small_size * 1.3 if any(arrows) else 0)
    prev = None
    for i, s in enumerate(steps):
        cx, cy = ctx.at(s["id"], *centers[s["id"]])
        gw, gh = fit_glyph(s["glyph"], gs * ctx.scale(s["id"]))
        lbl = ctx.label(s["id"], s["label"])
        body = G.draw(doc, s["glyph"], cx, cy, gw, gh)
        ly = cy + gs / 2 + 3
        body += doc.text(cx, ly, lbl, max_w=capw, eid=f"lbl-{s['id']}", baseline="top",
                         weight="bold" if bold else None)
        nl = len(wrap(lbl, capw, fs, bold))
        if s.get("detail"):
            body += doc.text(cx, ly + nl * fs * 1.18 + 1, s["detail"], size=st.small_size, color=st.muted,
                             max_w=capw, baseline="top")
        if st.step_number in ("circle", "badge"):
            num = step_badge(doc, cx - gs / 2 - 1, cy - gs / 2 + st.small_size * .3, i + 1,
                             filled=st.step_number == "badge")
        elif st.step_number == "none":
            num = ""
        else:
            num = doc.text(cx - gs / 2 - 1, cy - gs / 2 + st.small_size * .5, str(i + 1), size=st.small_size,
                           color=st.muted, anchor="end", weight="bold")
        doc.add("steps", f'<g id="{esc(s["id"])}" class="sc-el sc-step" data-kind="step" data-glyph="{s["glyph"]}" '
                         f'data-label="{esc(lbl)}">{num}{body}</g>')
        doc.box(s["id"], cx - gs / 2, cy - gs / 2, gs, gs, kind="step", label=lbl)
        if prev is not None:
            px, py, pw, prow = prev
            row = i // per_row
            col = st.muted
            m = f' marker-end="{doc.marker("arrow", col)}"'
            if row == prow and block:
                a, b = px + pw / 2 + 5, cx - gw / 2 - 5
                if b - a > blen:                        # every block arrow the same length, centred in its gap
                    a, b = (a + b) / 2 - blen / 2, (a + b) / 2 + blen / 2
                doc.add("connectors", f'<g id="{esc(s["id"])}-arrow" class="sc-el sc-flow sc-block-arrow" '
                                      f'data-kind="flow">'
                                      + block_arrow(doc, a, b, cy, bh, arrows[i], eid=f"lbl-{s['id']}-arrow") + '</g>')
                prev = (cx, cy, gw, i // per_row)
                continue
            if row == prow:
                a, b = px + pw / 2 + 4, cx - gw / 2 - 5
                doc.add("connectors", f'<path d="M{f(a)},{f(cy)} L{f(b)},{f(cy)}" {doc.line_paint(col, st.line)}{m}/>')
                mid = ((a + b) / 2, cy - 3)
            else:        # a carriage return: right, down under the captions, back left, down into the next row
                yr = row_bottom[prow] + 7 * k
                xr = min(px + colw / 2 - 2, x1 + 2)
                xl = max(x0 - 2, cx - colw / 2 + 2)
                pts = [(px + pw / 2 + 4, py), (xr, py), (xr, yr), (xl, yr), (xl, cy), (cx - gw / 2 - 5, cy)]
                doc.add("connectors", f'<path d="{poly_path(pts, 4 * k)}" {doc.line_paint(col, st.line)}{m}/>')
                mid = ((xl + cx - gw / 2) / 2, cy - 3)
            if arrows[i]:
                doc.add("connectors", doc.text(mid[0], mid[1] - st.small_size * .4, arrows[i], size=st.small_size,
                                               color=st.muted, italic=True, eid=f"lbl-{s['id']}-arrow"))
        prev = (cx, cy, gw, i // per_row)
    first, last = centers[steps[0]["id"]], centers[steps[-1]["id"]]
    fw, _ = fit_glyph(steps[0]["glyph"], gs)
    lw, _ = fit_glyph(steps[-1]["glyph"], gs)
    return {"mid": first[1], "top": top, "bottom": row_bottom[-1] + 2, "rows": {},
            "entry": (first[0] - fw / 2 - 2, first[1]), "axis": False, "sample_rows": {},
            "read_mid": last[1], "row_end": x1, "exit": (last[0] + lw / 2 + 4, last[1])}
