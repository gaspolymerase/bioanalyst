"""Experimental designs, read left to right: who (the subjects), split into groups, what happens when (a timeline
with point events and periods, or a chain of steps), and what is measured (the readouts).

The timeline is linear in time unless its gaps differ more than five-fold, then ordinal (equal steps, the times as
labels), as journals draw long schedules. A period that names groups is drawn as a bar in those groups' rows; one
that does not is a bar on the axis. Labels above the axis are staggered over up to three levels so they never collide.
"""

import math

from .. import glyphs as G
from .. import styles as S
from ..svg import esc, f, measure, wrap
from .common import MARGIN, Ctx, glyph_size

UNIT = {"day": "Day", "days": "Day", "d": "Day", "week": "Week", "weeks": "Week", "wk": "Week", "hour": "h",
        "hours": "h", "h": "h", "min": "min", "minute": "min", "minutes": "min", "month": "Month", "months": "Month",
        "s": "s", "sec": "s", "year": "Year"}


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


def layout(doc, spec, W):
    ctx = Ctx(doc, spec)
    st = doc.style
    k = max(.85, min(1.5, W / 480))
    fs = st.font_size
    groups = [g for g in spec.get("groups", []) if not ctx.hidden(g["id"])]
    reads = [r for r in spec.get("readouts", []) if not ctx.hidden(r["id"])]
    subj = spec.get("subjects")
    top = MARGIN + (st.title_size * 2 if spec.get("show_title") and spec.get("title") else 0)
    x = MARGIN

    # column widths
    subj_w = 0
    if subj and not ctx.hidden("subjects"):
        gw, gh = glyph_size(subj["glyph"], k * 1.1 * ctx.scale("subjects"))
        lab_w = max([measure(l, fs) for l in wrap(subj.get("label", ""), 80 * k, fs)] + [0])
        subj_w = max(gw, min(lab_w, 80 * k)) + 10
    grp_w = 0
    if groups:
        grp_w = max(measure(ctx.label(g["id"], g["label"]), fs) for g in groups) + 18
        grp_w = min(grp_w, W * .28)
    read_w = 0
    if reads:
        read_w = max(measure(ctx.label(r["id"], r["label"]), fs) for r in reads)
        read_w = min(read_w, 90 * k) + 26 * k + 12
    connector = 16 * k

    x_subj = x
    x_grp = x_subj + subj_w + (connector if subj_w else 0)
    x_main0 = x_grp + grp_w + (connector if grp_w else 0)
    x_main1 = W - MARGIN - (read_w + connector if reads else 0)

    if spec.get("timeline"):
        blk = _timeline(ctx, spec["timeline"], groups, x_main0, x_main1, top, k)
    else:
        blk = _steps(ctx, spec.get("steps", []), x_main0, x_main1, top, k)
    y_mid, y_top, y_bot, rows = blk["mid"], blk["top"], blk["bottom"], blk["rows"]

    # groups: coloured labels, one per row (the timeline's group rows, else stacked around the middle)
    gpos = {}
    if groups:
        if rows:
            for g in groups:
                gpos[g["id"]] = rows.get(g["id"], y_mid)
        else:
            rh = max(fs * 2.2, 14)
            y0 = y_mid - rh * (len(groups) - 1) / 2
            for i, g in enumerate(groups):
                gpos[g["id"]] = y0 + i * rh
            y_top = min(y_top, y0 - rh / 2)
            y_bot = max(y_bot, y0 + rh * len(groups))
        pal = [st.color(r) for r in ("accent_2", "accent", "enzyme", "kinase", "ligand", "tf")]
        for i, g in enumerate(groups):
            gx, gy = ctx.at(g["id"], x_grp, gpos[g["id"]])
            col = ctx.color(g["id"], g.get("color") or pal[i % len(pal)], "accent")
            g["_color"] = col
            lbl = ctx.label(g["id"], g["label"])
            w = min(measure(lbl, fs) + 12, grp_w - 4)
            h = fs * 1.7
            fill = S.mix(col, st.bg, .82) if st.fill != "none" else st.bg
            body = (f'<rect x="{f(gx)}" y="{f(gy - h / 2)}" width="{f(w)}" height="{f(h)}" rx="{f(h / 2)}" '
                    f'fill="{fill}" stroke="{col}" stroke-width="{f(max(st.stroke, .6))}"/>'
                    + doc.text(gx + 6, gy, lbl, anchor="start", eid=f"lbl-{g['id']}", weight="bold" if st.key != "conjecture" else None))
            if g.get("detail"):
                body += doc.text(gx + 6, gy + h * .95, g["detail"], size=st.small_size, anchor="start", color=st.muted)
            if g.get("n"):
                body += doc.text(gx + w + 3, gy, g["n"], size=st.small_size, anchor="start", color=st.muted)
            doc.add("groups", f'<g id="{esc(g["id"])}" class="sc-el sc-group" data-kind="group" '
                              f'data-label="{esc(lbl)}">{body}</g>')
            doc.box(g["id"], gx, gy - h / 2, w, h, kind="group", label=lbl)
            gpos[g["id"]] = gy

    # subjects, with a fan of lines into the groups
    if subj_w:
        gw, gh = glyph_size(subj["glyph"], k * 1.1 * ctx.scale("subjects"))
        sy = (min(gpos.values()) + max(gpos.values())) / 2 if gpos else y_mid
        sx, sy = ctx.at("subjects", x_subj + subj_w / 2, sy - fs)
        body = G.draw(doc, subj["glyph"], sx, sy, gw, gh)
        ly = sy + gh / 2 + 3
        if subj.get("label"):
            body += doc.text(sx, ly, ctx.label("subjects", subj["label"]), max_w=subj_w + 6, eid="lbl-subjects",
                             baseline="top")
            ly += fs * 1.18 * len(wrap(subj["label"], subj_w + 6, fs)) + 1
        if subj.get("n"):
            body += doc.text(sx, ly, subj["n"], size=st.small_size, color=st.muted, baseline="top")
            ly += st.small_size * 1.2
        doc.add("subjects", f'<g id="subjects" class="sc-el sc-subjects" data-kind="subjects" '
                            f'data-glyph="{subj["glyph"]}">{body}</g>')
        doc.box("subjects", sx - gw / 2, sy - gh / 2, gw, gh, kind="subjects", label=subj.get("label", ""))
        y_top = min(y_top, sy - gh / 2 - 4)
        y_bot = max(y_bot, ly + 4)
        tx = sx + max(gw, 10) / 2 + 3
        if gpos:
            parts = []
            for gid, gy in gpos.items():
                parts.append(f'<path d="M{f(tx)},{f(sy)} C{f(tx + connector * .6)},{f(sy)} '
                             f'{f(x_grp - connector * .6)},{f(gy)} {f(x_grp - 2)},{f(gy)}" '
                             f'{doc.line_paint(st.muted, st.line * .9)}/>')
            doc.add("connectors", "".join(parts))
        else:
            doc.add("connectors", f'<path d="M{f(tx)},{f(sy)} L{f(x_main0 - 4)},{f(y_mid)}" '
                                  f'{doc.line_paint(st.muted, st.line)} marker-end="{doc.marker("arrow", st.muted)}"/>')
    if gpos:
        parts = []
        for g in groups:
            gy = gpos[g["id"]]
            gx0 = x_grp + min(measure(ctx.label(g["id"], g["label"]), fs) + 12, grp_w - 4) + 2
            if rows:   # each group's row runs on under the timeline
                parts.append(f'<path d="M{f(gx0)},{f(gy)} L{f(x_main0 - 3)},{f(gy)}" '
                             f'{doc.line_paint(st.rule, st.line * .7, "1 2")}/>')
            else:      # the groups join the timeline (or the first step)
                parts.append(f'<path d="M{f(gx0)},{f(gy)} C{f(gx0 + connector * .7)},{f(gy)} '
                             f'{f(x_main0 - connector * .7)},{f(y_mid)} {f(x_main0 - 2)},{f(y_mid)}" '
                             f'{doc.line_paint(st.muted, st.line * .9)}/>')
        doc.add("connectors", "".join(parts))

    # readouts, bracketed at the right
    if reads:
        rx = x_main1 + connector
        gk = k * .9
        sizes = [glyph_size(r["glyph"], gk) for r in reads]
        rh = [max(h, fs * 2.4) + 6 for _, h in sizes]
        total = sum(rh)
        ry = y_mid - total / 2
        y_top = min(y_top, ry - 2)
        y_bot = max(y_bot, ry + total + 2)
        doc.add("connectors", f'<path d="M{f(x_main1 + 2)},{f(y_mid)} L{f(rx - 6)},{f(y_mid)}" '
                              f'{doc.line_paint(st.muted, st.line)} marker-end="{doc.marker("arrow", st.muted)}"/>'
                              f'<path d="M{f(rx - 2)},{f(ry + 4)} Q{f(rx - 5)},{f(ry + 4)} {f(rx - 5)},{f(ry + 10)} '
                              f'L{f(rx - 5)},{f(ry + total - 10)} Q{f(rx - 5)},{f(ry + total - 4)} {f(rx - 2)},{f(ry + total - 4)}" '
                              f'{doc.line_paint(st.muted, st.line * .8)}/>')
        cy = ry
        gcol = 26 * k
        for r, (gw, gh), h in zip(reads, sizes, rh):
            px, py = ctx.at(r["id"], rx + gcol / 2, cy + h / 2)
            lbl = ctx.label(r["id"], r["label"])
            body = G.draw(doc, r["glyph"], px, py, min(gw, gcol), gh * min(1, gcol / gw))
            body += doc.text(px + gcol / 2 + 3, py - (fs * .5 if r.get("detail") else 0), lbl, anchor="start",
                             max_w=read_w - gcol - 8, eid=f"lbl-{r['id']}")
            if r.get("detail"):
                body += doc.text(px + gcol / 2 + 3, py + fs * .8, r["detail"], size=st.small_size, anchor="start",
                                 color=st.muted)
            doc.add("readouts", f'<g id="{esc(r["id"])}" class="sc-el sc-readout" data-kind="readout" '
                                f'data-glyph="{r["glyph"]}" data-label="{esc(lbl)}">{body}</g>')
            doc.box(r["id"], px - gcol / 2, py - h / 2, read_w, h, kind="readout", label=lbl)
            cy += h
    doc.h = y_bot + MARGIN
    if y_top < top:     # something rose above the top margin: move everything down
        shift = top - y_top
        for key, _, items in doc.layers:
            items[:] = [f'<g transform="translate(0 {f(shift)})">{"".join(items)}</g>'] if items else items
        for b in doc.boxes.values():
            b["y"] = round(b["y"] + shift, 2)
        doc.h += shift


# ------------------------------------------------------------------ the timeline
def _scale(events, x0, x1):
    ts = sorted({e["t"] for e in events} | {e.get("t_end") for e in events if e.get("t_end") is not None})
    if len(ts) == 1:
        return (lambda t: (x0 + x1) / 2), ts, "linear"
    gaps = [b - a for a, b in zip(ts, ts[1:])]
    pad = (x1 - x0) * .06
    if max(gaps) > 5 * min(gaps):
        idx = {t: i for i, t in enumerate(ts)}
        n = len(ts) - 1

        def sc(t):
            if t in idx:
                return x0 + pad + (x1 - x0 - 2 * pad) * idx[t] / n
            # between two known times: interpolate
            for a, b in zip(ts, ts[1:]):
                if a <= t <= b:
                    return sc(a) + (sc(b) - sc(a)) * (t - a) / (b - a)
            return x0
        return sc, ts, "ordinal"
    lo, hi = ts[0], ts[-1]
    return (lambda t: x0 + pad + (x1 - x0 - 2 * pad) * (t - lo) / (hi - lo)), ts, "linear"


def _timeline(ctx, tl, groups, x0, x1, top, k):
    doc, st = ctx.doc, ctx.st
    fs = st.font_size
    events = [e for e in tl["events"] if not ctx.hidden(e["id"])]
    sc, ts, mode = _scale(events, x0, x1)
    icon = 16 * k
    # stagger the labels above the axis: greedy levels
    above = [e for e in events if not (e["kind"] == "period" and e.get("groups"))]
    levels, placed = {}, []
    for e in sorted(above, key=lambda e: sc(e["t"])):
        cx = (sc(e["t"]) + sc(e["t_end"])) / 2 if e["kind"] == "period" else sc(e["t"])
        lbl = ctx.label(e["id"], e["label"])
        lines = wrap(lbl, 70 * k, fs)
        w = max(measure(l, fs) for l in lines) if lines else 0
        lv = 0
        while any(p[0] == lv and abs(p[1] - cx) < (p[2] + w) / 2 + 4 for p in placed):
            lv += 1
        placed.append((lv, cx, w))
        levels[e["id"]] = (lv, lines, cx)
    nlev = max([lv for lv, *_ in levels.values()] + [-1]) + 1
    line_h = fs * 1.2
    lvl_h = max([len(v[1]) for v in levels.values()] + [1]) * line_h + 2
    has_icons = any(e.get("glyph") for e in above)
    y_axis = top + nlev * lvl_h + (icon + 6 if has_icons else 8) + 4
    # the axis
    parts = [f'<path d="M{f(x0)},{f(y_axis)} L{f(x1)},{f(y_axis)}" {doc.line_paint(st.ink, st.line * 1.2)} '
             f'marker-end="{doc.marker("arrow", st.ink)}"/>']
    if mode == "ordinal":
        parts.append(doc.text(x1, y_axis + fs * 2.2, "not to scale", size=st.small_size, anchor="end", color=st.muted))
    for t in ts:
        tx = sc(t)
        parts.append(f'<path d="M{f(tx)},{f(y_axis - 2.5)} L{f(tx)},{f(y_axis + 2.5)}" {doc.line_paint(st.ink, st.line)}/>')
        parts.append(doc.text(tx, y_axis + fs * 1.1, _tlabel(t, tl.get("unit", "day"), tl.get("label_format", "")),
                              size=st.small_size, color=st.muted))
    doc.add("timeline", f'<g id="timeline-axis" class="sc-el sc-axis" data-kind="axis">{"".join(parts)}</g>')
    doc.box("timeline-axis", x0, y_axis - 3, x1 - x0, 6, kind="axis")
    # group rows below the axis
    rows = {}
    group_events = [e for e in events if e.get("groups")]
    y = y_axis + fs * 2.6
    lane = {}
    if groups and group_events:
        rh = max(fs * 2.2, 14)
        for g in groups:
            mine = sorted([e for e in group_events if g["id"] in e["groups"] and e["kind"] == "period"],
                          key=lambda e: e["t"])
            ends = []
            for e in mine:      # greedy lanes: a period goes in the first lane free at its start
                li = next((i for i, end in enumerate(ends) if end <= e["t"]), None)
                if li is None:
                    ends.append(e["t_end"])
                    li = len(ends) - 1
                else:
                    ends[li] = e["t_end"]
                lane[(g["id"], e["id"])] = li
            n = max(1, len(ends))
            rows[g["id"]] = y + rh / 2
            lane[g["id"]] = n
            y += rh + (n - 1) * fs * 1.7
    bottom = y if rows else y_axis + fs * 2.4
    pal = {g["id"]: g for g in groups}
    gcols = [st.color(r) for r in ("accent_2", "accent", "enzyme", "kinase", "ligand", "tf")]
    for e in events:
        lbl = ctx.label(e["id"], e["label"])
        col = ctx.color(e["id"], e.get("color"), "accent")
        out = []
        if e.get("groups"):
            for gid in e["groups"]:
                if gid not in rows:
                    continue
                gi = list(pal).index(gid)
                gcol = S.resolve_color(pal[gid].get("color") or gcols[gi % len(gcols)], st)
                gy = rows[gid] + lane.get((gid, e["id"]), 0) * fs * 1.7
                if e["kind"] == "period":
                    a, b = sc(e["t"]), sc(e["t_end"])
                    h = fs * 1.5
                    out.append(f'<rect x="{f(a)}" y="{f(gy - h / 2)}" width="{f(b - a)}" height="{f(h)}" rx="{f(h / 2)}" '
                               f'fill="{S.mix(gcol, st.bg, .55) if st.fill != "none" else st.bg}" stroke="{gcol}" '
                               f'stroke-width="{f(max(st.stroke, .5))}"/>')
                    if measure(lbl, st.small_size) < b - a - 6:
                        out.append(doc.text((a + b) / 2, gy, lbl, size=st.small_size,
                                            color=S.text_on(S.mix(gcol, st.bg, .55), st)))
                    else:
                        out.append(doc.text(b + 3, gy, lbl, size=st.small_size, anchor="start", color=st.muted))
                else:
                    tx = sc(e["t"])
                    out.append(f'<path d="M{f(tx - 3.5)},{f(gy - 4)} L{f(tx + 3.5)},{f(gy - 4)} L{f(tx)},{f(gy + 2)} Z" '
                               f'fill="{gcol}"/>')
                    out.append(doc.text(tx + 5, gy - 1, lbl, size=st.small_size, anchor="start", color=st.muted))
        else:
            lv, lines, cx = levels[e["id"]]
            ytxt = top + lv * lvl_h + (len(lines) - 1) * line_h / 2 + line_h / 2
            if e["kind"] == "period":
                a, b = sc(e["t"]), sc(e["t_end"])
                h = 5 * k
                out.append(f'<rect x="{f(a)}" y="{f(y_axis - h / 2)}" width="{f(b - a)}" height="{f(h)}" rx="{f(h / 2)}" '
                           f'fill="{col}" fill-opacity=".85"/>')
                stem_y = y_axis - h / 2
                out.append(f'<path d="M{f(a)},{f(y_axis - h)} L{f(a)},{f(ytxt + line_h * len(lines) / 2)} M{f(b)},{f(y_axis - h)} '
                           f'L{f(b)},{f(ytxt + line_h * len(lines) / 2)}" {doc.line_paint(col, st.line * .6, "1.5 1.5")}/>')
                del stem_y
            else:
                tx = sc(e["t"])
                if e.get("glyph"):
                    gw, gh = glyph_size(e["glyph"], 1)
                    s_ = icon / max(gw, gh)
                    out.append(G.draw(doc, e["glyph"], tx, y_axis - icon / 2 - 5, gw * s_, gh * s_))
                    stem_top = ytxt + line_h * len(lines) / 2
                    stem_bot = y_axis - icon - 5
                else:
                    out.append(f'<path d="M{f(tx - 3.5)},{f(y_axis - 8)} L{f(tx + 3.5)},{f(y_axis - 8)} L{f(tx)},{f(y_axis - 2)} Z" '
                               f'fill="{col}"/>')
                    stem_top = ytxt + line_h * len(lines) / 2
                    stem_bot = y_axis - 9
                if stem_bot - stem_top > 3:
                    out.append(f'<path d="M{f(tx)},{f(stem_top + 1)} L{f(tx)},{f(stem_bot)}" '
                               f'{doc.line_paint(st.rule, st.line * .7)}/>')
            lx, ly = ctx.at(f"lbl-{e['id']}", cx, ytxt)
            out.append(doc.text(lx, ly, "\n".join(lines), eid=f"lbl-{e['id']}", cls="sc-label sc-movable"))
        doc.add("events", f'<g id="{esc(e["id"])}" class="sc-el sc-event" data-kind="event" '
                          f'data-label="{esc(lbl)}">{"".join(out)}</g>')
        x_ = sc(e["t"])
        doc.box(e["id"], x_ - 6, y_axis - icon - 6, (sc(e["t_end"]) - x_ if e["kind"] == "period" else 0) + 12, icon + 8,
                kind="event", label=lbl)
    return {"mid": y_axis, "top": top, "bottom": bottom, "rows": rows}


# ------------------------------------------------------------------ steps (a workflow)
def _steps(ctx, steps, x0, x1, top, k):
    doc, st = ctx.doc, ctx.st
    fs = st.font_size
    steps = [s for s in steps if not ctx.hidden(s["id"])]
    if not steps:
        return {"mid": top + 30, "top": top, "bottom": top + 60, "rows": {}}
    min_col = 46 * k
    per_row = max(1, min(len(steps), int((x1 - x0) // min_col)))
    nrows = math.ceil(len(steps) / per_row)
    colw = (x1 - x0) / per_row
    gs = 30 * k
    y = top + 4
    row_tops = []
    centers = {}
    for r in range(nrows):
        row = steps[r * per_row:(r + 1) * per_row]
        lab_h = max(len(wrap(ctx.label(s["id"], s["label"]), colw - 8, fs, st.key == "cell")) * fs * 1.2 +
                    (len(wrap(s["detail"], colw - 8, st.small_size)) * st.small_size * 1.2 if s.get("detail") else 0)
                    for s in row)
        cy = y + gs / 2
        row_tops.append(y)
        for j, s in enumerate(row):
            centers[s["id"]] = (x0 + colw * (j + .5), cy)
        y += gs + lab_h + 18
    prev = None
    for i, s in enumerate(steps):
        cx, cy = ctx.at(s["id"], *centers[s["id"]])
        gw, gh = glyph_size(s["glyph"], 1)
        sc = gs / max(gw, gh) * ctx.scale(s["id"])
        lbl = ctx.label(s["id"], s["label"])
        body = G.draw(doc, s["glyph"], cx, cy, gw * sc, gh * sc)
        ly = cy + gs / 2 + 3
        body += doc.text(cx, ly, lbl, max_w=colw - 8, eid=f"lbl-{s['id']}", baseline="top",
                         weight="bold" if st.key == "cell" else None)
        nl = len(wrap(lbl, colw - 8, fs, st.key == "cell"))
        if s.get("detail"):
            body += doc.text(cx, ly + nl * fs * 1.18 + 1, s["detail"], size=st.small_size,
                             color=st.muted, max_w=colw - 8, baseline="top")
        num = doc.text(cx - gs / 2 - 2, cy - gs / 2 + 2, str(i + 1), size=st.small_size, color=st.muted, anchor="end")
        doc.add("steps", f'<g id="{esc(s["id"])}" class="sc-el sc-step" data-kind="step" data-glyph="{s["glyph"]}" '
                         f'data-label="{esc(lbl)}">{num}{body}</g>')
        doc.box(s["id"], cx - gs / 2, cy - gs / 2, gs, gs, kind="step", label=lbl)
        if prev is not None:
            px, py = prev
            if abs(py - cy) < 1:
                d = f"M{f(px + gs / 2 + 4)},{f(cy)} L{f(cx - gs / 2 - 6)},{f(cy)}"
            else:   # wrap to the next row: down the right side, back along under the row
                ymid = (py + cy) / 2 + gs * .1
                d = (f"M{f(px)},{f(py + gs / 2 + fs * 2.6)} C{f(px)},{f(ymid)} {f(cx)},{f(ymid)} "
                     f"{f(cx)},{f(cy - gs / 2 - 5)}")
            doc.add("connectors", f'<path d="{d}" {doc.line_paint(st.muted, st.line)} '
                                  f'marker-end="{doc.marker("arrow", st.muted)}"/>')
        prev = (cx, cy)
    mid = (centers[steps[0]["id"]][1] + centers[steps[-1]["id"]][1]) / 2
    return {"mid": mid, "top": top, "bottom": y - 10, "rows": {}}
