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
from .common import MARGIN, Ctx, block_arrow, bracket, bus, fit_glyph, hbracket, poly_path, step_badge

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


def _manner(st):
    """How a style draws the furniture of a design. The tinted styles use muted grey arrows, small grey detail
    and italic captions; the journals' manner (st.card "plain", and partly "outline") is black hairline arrows
    with small heads, captions and detail in black regular type, and names as plain text rather than pills."""
    plain, quiet = st.card == "plain", st.card != "tint"
    return {"plain": plain, "quiet": quiet, "arrow": st.ink if quiet else st.muted,
            "cap": st.ink if quiet else st.muted, "cap_italic": not quiet,
            "detail": st.ink if plain else st.muted, "detail_size": st.font_size if plain else st.small_size}


def _numbering(spec, st):
    """How the steps are numbered: the spec's "numbering" wins over the style's; "on" asks for the style's own
    form, or a small outlined circle where the style has none."""
    v = spec.get("numbering")
    if v == "on":
        return st.step_number if st.step_number != "none" else "circle"
    return v or st.step_number


def layout(doc, spec, W):
    ctx = Ctx(doc, spec)
    st = doc.style
    for key in ("rows", "connectors", "timeline", "events", "steps", "groups", "subjects", "readouts"):
        doc.layer(key)                            # drawing order: guides under bars, connectors under icons
    k = max(.85, min(1.5, W / 480))
    fs = st.font_size
    m = _manner(st)
    groups = [g for g in spec.get("groups", []) if not ctx.hidden(g["id"])]
    reads = [r for r in spec.get("readouts", []) if not ctx.hidden(r["id"])]
    subj = spec.get("subjects") if spec.get("subjects") and not ctx.hidden("subjects") else None
    top = MARGIN + (st.title_size * 2 if spec.get("show_title") and spec.get("title") else 0)
    gcol = _group_colors(st, groups)
    for g in groups:
        g["_color"] = ctx.color(g["id"], gcol[g["id"]])
    tl = spec.get("timeline")
    lanes = bool(tl and tl.get("lanes") and groups)
    pills = not m["quiet"]                        # group names in filled pills, or as plain text

    # column widths -------------------------------------------------------------------------------
    sbox = 34 * k
    if subj and not tl:                           # beside a workflow the subject is drawn at the steps' scale
        sbox = max(sbox, min(.11 * W, 9 * fs))
    sbox *= ctx.scale("subjects") if subj else 1
    subj_w = 0
    subj_max = 100 * k if tl else min(100 * k, max(.2 * W, 60))     # beside a workflow the label wraps sooner
    if subj:
        gw, _ = fit_glyph(subj["glyph"], sbox)
        lab = ctx.label("subjects", subj.get("label", ""))
        lab_w = max([measure(ln, fs) for ln in wrap(lab, subj_max, fs)] + [0])
        subj_w = max(gw, min(lab_w, subj_max), measure(subj.get("n", ""), st.small_size)) + 4
    pill_h = fs * 1.75
    gbold = not m["plain"]
    grp_w = 0
    if groups:
        grp_w = max(measure(ctx.label(g["id"], g["label"]), fs, gbold) for g in groups) + (14 if pills else 2)
        if not lanes:
            grp_w = max(grp_w, max([measure(g.get("detail", ""), m["detail_size"]) for g in groups] + [0]))
        grp_w = min(grp_w, W * .26)
    ib = 16 * k                                   # one icon size for every icon in the figure
    if not tl:                                    # what a workflow measures, nearer the scale of its steps
        ib = max(ib, min(.055 * W, 4 * fs))
    c_read = 10 * k if tl else max(10 * k, .075 * W)       # the run from the last step to what is measured
    timed = [r for r in reads if r.get("t")]
    listed = [r for r in reads if not r.get("t")]
    read_w = 0
    if reads:
        read_w = min(max(measure(ctx.label(r["id"], r["label"]), fs) for r in reads), 92 * k) + ib + 14
    c_split = 16 * k if subj and groups else (14 * k if subj else 0)
    if subj and not groups and not tl:
        c_split = max(c_split, .07 * W)           # the arrow from the subject into a workflow, as long as the others
    c_join = 14 * k if groups else 0
    x_subj = MARGIN
    x_grp = x_subj + subj_w + c_split
    x_main0 = x_grp + grp_w + c_join if groups else x_subj + subj_w + c_split
    x_main1 = W - MARGIN - (read_w + c_read if reads else 0)

    if tl:
        lead = 0                                  # in lanes, a group's detail is written at the start of its lane
        if lanes:
            lead = min(max([measure(g.get("detail", ""), st.small_size) for g in groups] + [0]) + 9 * k,
                       (x_main1 - x_main0) * .45)
        blk = _timeline(ctx, tl, groups, timed, x_main0, x_main1, top, k, ib, W, pills, lead)
    else:
        before, after = bool(subj or groups), bool(listed)
        align = "center" if before == after else ("left" if before else "right")
        blk = _steps(ctx, spec, x_main0, x_main1, top, k, W, align)
    y_mid, y_top, y_bot, rows = blk["mid"], blk["top"], blk["bottom"], blk["rows"]

    # groups: pills (or plain names) in their rows, or stacked around the axis ----------------------
    gpos = {}
    if groups:
        details = any(g.get("detail") for g in groups) and not lanes
        name_h = pill_h if pills else fs * 1.25
        rh = name_h + (m["detail_size"] * 1.25 if details else 0) + (6 if pills else 5)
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
            w = grp_w                             # one width: the names line up, and so do their connectors
            g["_w"] = w
            det = g.get("detail") if not lanes else ""
            if pills:
                fill = S.mix(col, st.bg, .78) if st.fill != "none" else st.bg
                edge = S.darker(col, .15) if st.fill != "none" else st.ink
                body = (f'<rect x="{f(gx)}" y="{f(gy - pill_h / 2)}" width="{f(w)}" height="{f(pill_h)}" '
                        f'rx="{f(pill_h / 2)}" fill="{fill}" stroke="{edge}" stroke-width="{f(max(st.stroke, .5))}"/>'
                        + doc.text(gx + w / 2, gy, lbl, eid=f"lbl-{g['id']}", weight="bold",
                                   color=S.text_on(fill, st)))
                if det:
                    body += doc.text(gx + w / 2, gy + pill_h / 2 + 1.5, det, size=st.small_size, color=st.muted,
                                     baseline="top")
                    y_bot = max(y_bot, gy + pill_h / 2 + 2 + st.small_size * 1.2)
                if g.get("n"):
                    body += doc.text(gx + w + 3, gy, g["n"], size=st.small_size, anchor="start", color=st.muted)
                half = pill_h / 2
            else:                                 # the journals' manner: the name as text, its detail under it
                ds = m["detail_size"]
                ny = gy - (ds * .62 if det else 0)
                name = lbl + (f"  {g['n']}" if g.get("n") else "")
                body = doc.text(gx + w, ny, name, eid=f"lbl-{g['id']}", anchor="end",
                                weight="bold" if gbold else None, color=st.ink)
                if det:
                    body += doc.text(gx + w, gy + fs * .62, det, size=ds, anchor="end", color=m["detail"])
                half = (fs * 1.25 + (ds * 1.25 if det else 0)) / 2
            doc.add("groups", f'<g id="{esc(g["id"])}" class="sc-el sc-group" data-kind="group" '
                              f'data-label="{esc(lbl)}">{body}</g>')
            doc.box(g["id"], gx, gy - half, w, 2 * half, kind="group", label=lbl)
            gpos[g["id"]] = gy
            y_top = min(y_top, gy - half - 2)
            y_bot = max(y_bot, gy + half + 2)

    # the subjects, split into the groups along a bracket ------------------------------------------
    if subj:
        gw, gh = fit_glyph(subj["glyph"], sbox)
        sy0 = (min(gpos.values()) + max(gpos.values())) / 2 if gpos else y_mid
        sx, sy = ctx.at("subjects", x_subj + subj_w / 2, sy0)
        body = G.draw(doc, subj["glyph"], sx, sy, gw, gh)
        ly = sy + gh / 2 + 3
        if subj.get("label"):
            lab = ctx.label("subjects", subj["label"])
            body += doc.text(sx, ly, lab, max_w=subj_max, eid="lbl-subjects", baseline="top")
            ly += fs * 1.18 * len(wrap(lab, subj_max, fs)) + 1
        if subj.get("n"):
            body += doc.text(sx, ly, subj["n"], size=m["detail_size"], color=m["detail"], baseline="top")
            ly += m["detail_size"] * 1.25
        doc.add("subjects", f'<g id="subjects" class="sc-el sc-subjects" data-kind="subjects" '
                            f'data-glyph="{subj["glyph"]}">{body}</g>')
        doc.box("subjects", sx - gw / 2, sy - gh / 2, gw, gh, kind="subjects", label=subj.get("label", ""))
        y_top = min(y_top, sy - gh / 2 - 3)
        y_bot = max(y_bot, ly + 3)
        tx = sx + gw / 2 + 3
        acol = m["arrow"]
        if len(gpos) > 1:
            spine = x_grp - c_split * .45
            dsts = [(x_grp - 1.5, gy) for gy in gpos.values()]
            doc.add("connectors", bus(doc, (tx, sy), dsts, spine, color=acol, w=st.line))
        elif gpos:
            gy = next(iter(gpos.values()))
            pts = [(tx, sy), (x_grp - c_split * .45, sy), (x_grp - c_split * .45, gy), (x_grp - 2, gy)]
            doc.add("connectors", f'<path d="{poly_path(pts)}" {doc.line_paint(acol, st.line)} '
                                  f'marker-end="{doc.marker("arrow", acol)}"/>')
        else:
            ex, ey = blk["entry"]
            if abs(ey - sy) > 1:                  # moved by hand, or a branching workflow: a right-angled run
                pts = [(tx, sy), ((tx + ex) / 2, sy), ((tx + ex) / 2, ey), (ex - 3, ey)]
            else:
                pts = [(tx, sy), (ex - 3, sy)]
            doc.add("connectors", f'<path d="{poly_path(pts)}" {doc.line_paint(acol, st.line)} '
                                  f'marker-end="{doc.marker("arrow", acol)}"/>')

    # the groups join the timeline (or the first step) along a bus; with rows, each row runs on --------
    if gpos:
        ex, ey = blk["entry"]
        if rows:
            parts = []
            for g in groups:
                gy = gpos[g["id"]]
                if not blk.get("lanes"):
                    parts.append(f'<path d="M{f(x_grp + g["_w"] + 2)},{f(gy)} L{f(blk["row_end"])},{f(gy)}" '
                                 f'{doc.line_paint(st.rule, st.line * .7, "1 2")}/>')
            doc.add("rows", "".join(parts))
        else:
            spine = x_main0 - c_join * .5
            srcs = [(x_grp + g["_w"] + 1.5, gpos[g["id"]]) for g in groups]
            if blk.get("axis"):
                doc.add("connectors", bus(doc, srcs, (ex, ey), spine, color=m["arrow"], w=st.line))
            else:
                doc.add("connectors", bus(doc, srcs, (ex - 3, ey), spine, color=m["arrow"], w=st.line, head="arrow"))

    # readouts: timed ones are the sampling rows (their names at the row's end), the rest a bracketed list ---
    if reads:
        rx = x_main1 + c_read
        cells = []
        for r in timed:
            cells.append((r, blk["sample_rows"][r["id"]]))
        if listed:
            gap = 4
            hs = [max(ib, fs * 1.5 * len(wrap(ctx.label(r["id"], r["label"]), read_w - ib - 8, fs))) + gap
                  for r in listed]
            total = sum(hs)
            cy = blk["read_mid"] - total / 2
            ys = []
            for r, h in zip(listed, hs):
                ys.append(cy + h / 2)
                cy += h
            if len(listed) > 1:
                doc.add("connectors", bracket(doc, rx - 4 * k, ys[0], ys[-1], tick=3 * k, color=m["arrow"], w=st.line))
            if blk.get("exit"):                   # a workflow's last step points at what is measured
                ex_, ey_ = blk["exit"]
                doc.add("connectors", f'<path d="M{f(ex_)},{f(ey_)} L{f(rx - 7 * k)},{f(ey_)}" '
                                      f'{doc.line_paint(m["arrow"], st.line)} '
                                      f'marker-end="{doc.marker("arrow", m["arrow"])}"/>')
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
                                 color=m["detail"])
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
def _scale(ts, x0, x1, pad0=None, pad1=None):
    """Times to x: linear, or in order (equal steps) when the gaps differ more than five-fold. Returns
    (sc, mode, breaks): breaks are the x of gaps drawn shorter than they are (an axis break goes there).
    pad0 and pad1 are the room kept before the first time and after the last (5 % of the axis each when not
    given)."""
    if len(ts) == 1:
        return (lambda t: (x0 + x1) / 2), "linear", []
    gaps = [b - a for a, b in zip(ts, ts[1:])]
    pad0 = (x1 - x0) * .05 if pad0 is None else pad0
    pad1 = (x1 - x0) * .05 if pad1 is None else pad1
    a0, span = x0 + pad0, x1 - x0 - pad0 - pad1
    if max(gaps) > 5 * min(gaps):
        idx = {t: i for i, t in enumerate(ts)}
        n = len(ts) - 1

        def sc(t):
            if t in idx:
                return a0 + span * idx[t] / n
            for a, b in zip(ts, ts[1:]):
                if a <= t <= b:
                    return sc(a) + (sc(b) - sc(a)) * (t - a) / (b - a)
            return x0 if t < ts[0] else x1
        med = sorted(gaps)[len(gaps) // 2]
        breaks = [(sc(a) + sc(b)) / 2 for a, b in zip(ts, ts[1:]) if b - a > 2.5 * med]
        return sc, "ordinal", breaks
    lo, hi = ts[0], ts[-1]
    return (lambda t: a0 + span * (t - lo) / (hi - lo)), "linear", []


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


def _lanes_x(items, gap=3.0):
    """Lanes by what is drawn: each item {l, r} (its bar or box and any label beside it) takes the first lane in
    which it touches nothing already there. Sets item["lane"]; returns the number of lanes."""
    lanes = []
    for it in items:
        li = next((i for i, row in enumerate(lanes)
                   if all(it["l"] >= o["r"] + gap or it["r"] <= o["l"] - gap for o in row)), None)
        if li is None:
            lanes.append([])
            li = len(lanes) - 1
        lanes[li].append(it)
        it["lane"] = li
    return len(lanes)


def _period_bar(ctx, e, a, b, y, col, lbl, k, x_limit, where=None, lines=None):
    """A period: a rounded bar from a to b centred on y, its label inside when it fits, else after it (before
    it when there is no room after). where: "in" | "after" | "before" when the caller has already chosen."""
    doc, st = ctx.doc, ctx.st
    h = st.font_size * 1.45 if not lines else len(lines) * st.small_size * 1.2 + 5
    fill = S.mix(col, st.bg, .62) if st.fill != "none" else st.bg
    edge = S.darker(col, .12) if st.fill != "none" else st.ink
    lbl = "\n".join(lines) if lines else lbl
    out = [f'<rect x="{f(a)}" y="{f(y - h / 2)}" width="{f(max(b - a, 2))}" height="{f(h)}" rx="{f(min(h / 2, 3 * k))}" '
           f'fill="{fill}" stroke="{edge}" stroke-width="{f(max(st.stroke, .5))}"/>']
    where = where or _period_label_at(st, a, b, lbl, x_limit)
    if where == "in":
        out.append(doc.text((a + b) / 2, y, lbl, size=st.small_size, color=S.text_on(fill, st),
                            eid=f"lbl-{e['id']}"))
        right = b
    elif where == "after":
        out.append(doc.text(b + 4, y, lbl, size=st.small_size, anchor="start", color=st.ink, eid=f"lbl-{e['id']}"))
        right = b + 4 + measure(lbl, st.small_size)
    else:
        out.append(doc.text(a - 4, y, lbl, size=st.small_size, anchor="end", color=st.ink, eid=f"lbl-{e['id']}"))
        right = b
    return "".join(out), right


def _period_label_at(st, a, b, lbl, x_limit):
    if measure(lbl, st.small_size) < b - a - 6:
        return "in"
    return "after" if b + 4 + measure(lbl, st.small_size) <= x_limit else "before"


BOX_ROLES = ("accent", "accent_2", "enzyme", "kinase", "ligand", "tf", "neutral")


def _timeline(ctx, tl, groups, timed, x0, x1, top, k, ib, W, pills=True, lead=0):
    doc, st = ctx.doc, ctx.st
    m = _manner(st)
    fs, small = st.font_size, st.small_size
    events = [e for e in tl["events"] if not ctx.hidden(e["id"])]
    ticks = tl.get("ticks") or []
    phases = [p for p in tl.get("phases") or [] if not ctx.hidden(p["id"])]
    boxed = bool(tl.get("boxes"))
    lanes_on = bool(tl.get("lanes")) and bool(groups)
    ts = sorted({e["t"] for e in events} | {e["t_end"] for e in events if e.get("t_end") is not None}
                | {t for r in timed for t in r["t"]} | {t["t"] for t in ticks}) or [0.0]
    unit, fmt = tl.get("unit", "day"), tl.get("label_format", "")
    named = {t["t"]: t["label"] for t in ticks if t.get("label")}
    tick_text = {t: named.get(t) or _tlabel(t, unit, fmt) for t in ts}
    span = x1 - x0                                # room for the first and the last time's label, and the arrowhead
    pad0 = max(span * .05, measure(tick_text[ts[0]], small) / 2 + 1) + lead
    pad1 = max(span * .05, measure(tick_text[ts[-1]], small) / 2 + 4 * k)
    sc, _mode, breaks = _scale(ts, x0, x1, pad0, pad1)
    x_end = x1
    page0, page1 = MARGIN, W - MARGIN             # no label may leave the page
    line_h = fs * 1.2
    y = top

    # a band of chevrons over the timeline: the phases of a protocol, each from its t to its t_end
    if phases:
        ph_h, d = fs * 1.9, fs * .62
        base = st.color("accent_2")
        parts = []
        for i, p in enumerate(phases):
            a, b = sc(p["t"]), sc(p["t_end"])
            last = i == len(phases) - 1
            br = b - (d if last else 1.2)
            tone = .62 - .5 * i / max(1, len(phases) - 1)
            col = S.resolve_color(p["color"], st, "accent_2") if p.get("color") else \
                (S.mix(base, st.bg, tone) if st.fill != "none" else st.bg)
            pts = [(a, y), (br, y), (br + d, y + ph_h / 2), (br, y + ph_h), (a, y + ph_h)]
            if i:
                pts.append((a + d, y + ph_h / 2))
            edge = f' stroke="{st.ink}" stroke-width="{f(max(st.stroke, .5))}"' if st.fill == "none" else ""
            lbl = ctx.label(p["id"], p["label"])
            body = f'<path d="M{" L".join(f"{f(px)},{f(py)}" for px, py in pts)} Z" fill="{col}"{edge}/>'
            if lbl:
                body += doc.text((a + (d if i else 0) + br + d * .5) / 2, y + ph_h / 2, lbl, size=small,
                                 weight="bold" if not m["plain"] else None, color=S.text_on(col, st),
                                 eid=f"lbl-{p['id']}")
            parts.append(f'<g id="{esc(p["id"])}" class="sc-el sc-phase" data-kind="phase" '
                         f'data-label="{esc(lbl)}">{body}</g>')
            doc.box(p["id"], a, y, b - a, ph_h, kind="phase", label=lbl)
        doc.add("timeline", "".join(parts))
        y += ph_h + 5

    points = [e for e in events if e["kind"] == "point" and not e.get("groups")]
    gen = [e for e in events if e["kind"] == "period" and not e.get("groups")]
    bar_h = fs * 1.45

    # what goes in lanes beside the axis: periods (under it unless told otherwise) and, when events are drawn
    # as boxes, the point events, alternately above and below
    above, below = [], []
    for e in gen:
        a, b = sc(e["t"]), sc(e["t_end"])
        lbl = ctx.label(e["id"], e["label"])
        where = _period_label_at(st, a, b, lbl, page1)
        lw = measure(lbl, small)
        lines = wrap(lbl, max(b - a - 6, 10), small) if boxed and where != "in" else []
        if 1 < len(lines) <= 3 and all(measure(ln, small) < b - a - 5 for ln in lines):
            where = "in"                           # with boxes, a label too long for its bar wraps inside it
        else:
            lines = []
        it = {"e": e, "kind": "bar", "a": a, "b": b, "where": where, "lbl": lbl, "lines": lines,
              "h": len(lines) * small * 1.2 + 5 if lines else bar_h,
              "l": a - (lw + 4 if where == "before" else 0), "r": b + (lw + 4 if where == "after" else 0)}
        (above if boxed and e.get("side") == "above" else below).append(it)
    if boxed:
        auto = 0
        for e in points:
            side = e.get("side")
            if side not in ("above", "below"):
                side = "above" if auto % 2 == 0 else "below"
                auto += 1
            lbl = ctx.label(e["id"], e["label"])
            lines = wrap(lbl, max(36 * k, min(58 * k, span * .16)), small) if lbl else []
            w = max([measure(ln, small) for ln in lines] + [ib if e.get("glyph") else 6]) + 8
            h = len(lines) * small * 1.2 + 5 if lines else 0
            tx = sc(e["t"])
            cx = min(max(tx, x0 - 3 + w / 2), page1 - w / 2)
            icon = (ib + 2) if e.get("glyph") else 0
            it = {"e": e, "kind": "box", "tx": tx, "cx": cx, "w": w, "bh": h, "h": h + icon, "lines": lines,
                  "lbl": lbl, "l": cx - w / 2, "r": cx + w / 2, "icon": icon}
            (above if side == "above" else below).append(it)
    for side in (above, below):
        side.sort(key=lambda it: (it["l"], it["r"]))
    n_above, n_below = _lanes_x(above), _lanes_x(below)
    h_above = [max(it["h"] for it in above if it["lane"] == i) + 4 for i in range(n_above)]
    h_below = [max(it["h"] for it in below if it["lane"] == i) + 4 for i in range(n_below)]

    # point events as arrows onto the axis (not boxes): their labels in levels over the icons
    merged = {}
    for e in ([] if boxed else points):
        merged.setdefault(e["t"], []).append(e)
    spots = sorted(merged.items())
    xs = [sc(t) for t, _ in spots]
    labs = []
    for i, (t, es) in enumerate(spots):
        room = min([abs(xs[i] - xs[j]) for j in (i - 1, i + 1) if 0 <= j < len(xs)] + [140 * k]) - 6
        room = max(44 * k, min(118 * k, room))
        lines = []
        for e in es:
            lines += wrap(ctx.label(e["id"], e["label"]), room, fs)
        w = max([measure(l, fs) for l in lines] + [0])
        lx = min(max(xs[i], page0 + w / 2), page1 - w / 2)      # a label over the last tick stays on the page
        labs.append({"x": xs[i], "lx": lx, "lines": lines, "w": w, "es": es, "t": t})
    placed = []
    for L in labs:                                # greedy levels: level 0 sits on the icons
        lv = 0
        while any(p["lv"] == lv and abs(p["lx"] - L["lx"]) < (p["w"] + L["w"]) / 2 + 5 for p in placed):
            lv += 1
        L["lv"] = lv
        placed.append(L)
    nlev = max([L["lv"] for L in labs] + [-1]) + 1
    lvl_h = max([len(L["lines"]) for L in labs] + [1]) * line_h + 3
    stem = 8 * k
    if boxed:
        y_ic_top = y
        y_axis = y + sum(h_above) + (stem if above else 4 * k)
    else:
        y_ic_top = y + nlev * lvl_h + 3
        y_axis = y_ic_top + ib + stem

    # the axis, its ticks and times, and its breaks
    parts = [f'<path d="M{f(x0)},{f(y_axis)} L{f(x_end)},{f(y_axis)}" {doc.line_paint(st.ink, st.line * 1.1)} '
             f'marker-end="{doc.marker("arrow", st.ink)}"/>']
    tick_labels = []
    for t in ts:
        tx = sc(t)
        up = 3 * k if boxed else 0                # with boxes on both sides the ticks cross the axis
        parts.append(f'<path d="M{f(tx)},{f(y_axis - up)} L{f(tx)},{f(y_axis + 3 * k)}" '
                     f'{doc.line_paint(st.ink, st.line)}/>')
        tick_labels.append((tx, tick_text[t]))
    # times under the ticks; when two would touch, the later one drops a line
    prev_r, row2 = -1e9, set()
    for i, (tx, s) in enumerate(tick_labels):
        w = measure(s, small)
        if tx - w / 2 < prev_r + 3:
            row2.add(i)
        else:
            prev_r = tx + w / 2
    tcol = st.ink if m["plain"] else st.muted
    for i, (tx, s) in enumerate(tick_labels):
        parts.append(doc.text(tx, y_axis + 3 * k + small * (1.0 if i not in row2 else 2.2), s, size=small, color=tcol))
    for bx in breaks:
        gap = 2.2 * k
        parts.append(f'<path d="M{f(bx - gap - 2 * k)},{f(y_axis + 3.5 * k)} L{f(bx - gap + 2 * k)},{f(y_axis - 3.5 * k)} '
                     f'M{f(bx + gap - 2 * k)},{f(y_axis + 3.5 * k)} L{f(bx + gap + 2 * k)},{f(y_axis - 3.5 * k)}" '
                     f'{doc.line_paint(st.ink, st.line)}/>'
                     f'<rect x="{f(bx - gap + .4)}" y="{f(y_axis - 1.5)}" width="{f(2 * gap - .8)}" height="3" fill="{st.bg}"/>')
    doc.add("timeline", f'<g id="timeline-axis" class="sc-el sc-axis" data-kind="axis">{"".join(parts)}</g>')
    doc.box("timeline-axis", x0, y_axis - 3, x_end - x0, 6, kind="axis")
    y_ticks = y_axis + 3 * k + small * (1.7 if not row2 else 2.9)      # the bottom of the times
    y = y_ticks + small * .3 + 3

    # point events: label, icons, arrow onto the axis
    for L in labs:
        x = L["x"]
        es = L["es"]
        eid = es[0]["id"]
        own = ctx.o(eid).get("color") or es[0].get("color")
        col = ctx.color(eid, es[0].get("color"), "accent") if own or not m["quiet"] else st.ink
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
            aw = st.line * (1.6 if not m["quiet"] or own else 1)
            out.append(f'<path d="M{f(x)},{f(y_ic_top + ib * .25)} L{f(x)},{f(y_axis - 1.2)}" '
                       f'{doc.line_paint(col, aw)} marker-end="{doc.marker("arrow", col)}"/>')
            stem_top = y_ic_top + ib * .25
        lb = y_ic_top - 3 - L["lv"] * lvl_h                 # the bottom of this label block
        n = len(L["lines"])
        ly = lb - n * line_h / 2
        lx, ly = ctx.at(f"lbl-{eid}", L["lx"], ly)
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

    # the lanes: boxes and bars above the axis (lane 0 next to it) and under the times
    def lane_y(it, up):
        hs = h_above if up else h_below
        off = sum(hs[:it["lane"]])
        if up:
            return y_axis - (stem if above else 0) - off - it["h"] / 2 - 2
        return y + off + it["h"] / 2
    n_box = 0
    for up, side in ((True, above), (False, below)):
        for it in side:
            e = it["e"]
            cy = lane_y(it, up)
            role = "accent"
            if boxed:                             # a tint of its own for every box and bar, unless it names one
                role = BOX_ROLES[n_box % len(BOX_ROLES)]
                n_box += 1
            col = ctx.color(e["id"], e.get("color"), role)
            lbl = it["lbl"]
            if it["kind"] == "bar":
                a, b = it["a"], it["b"]
                body, _ = _period_bar(ctx, e, a, b, cy, col, lbl, k, page1, where=it["where"], lines=it["lines"])
                g0 = y_ticks + 1 if not up else y_axis - 3.5 * k
                g1 = cy - it["h"] / 2 if not up else cy + it["h"] / 2
                if abs(g1 - g0) > 4:              # dotted guides from the axis to a bar that is not next to it
                    body = (f'<path d="M{f(a)},{f(g0)} L{f(a)},{f(g1)} M{f(b)},{f(g0)} L{f(b)},{f(g1)}" '
                            f'{doc.line_paint(st.rule, st.line * .8, "1 1.6")}/>') + body
                doc.add("events", f'<g id="{esc(e["id"])}" class="sc-el sc-event sc-period" data-kind="event" '
                                  f'data-label="{esc(lbl)}">{body}</g>')
                doc.box(e["id"], a, cy - fs * .75, b - a, fs * 1.5, kind="event", label=lbl)
                continue
            cx, w, bh = it["cx"], it["w"], it["bh"]
            by = cy + (it["icon"] / 2 if up else -it["icon"] / 2)        # the box sits on the axis side of its icon
            fill = S.mix(col, st.bg, .8) if st.fill != "none" else st.bg
            edge = S.darker(col, .1) if st.fill != "none" else st.ink
            out = []
            near = by + bh / 2 if up else by - bh / 2
            tip = y_axis - 3 * k - .5 if up else y_ticks + 1
            lxp = min(max(it["tx"], cx - w / 2 + 3), cx + w / 2 - 3)
            if abs(near - tip) > 1.5 and (up or it["lane"] or abs(lxp - it["tx"]) > 1):
                out.append(f'<path d="M{f(it["tx"])},{f(tip)} L{f(lxp)},{f(near)}" '
                           f'{doc.line_paint(st.ink if m["quiet"] else st.muted, st.line * .8)}/>')
            if bh:
                out.append(f'<rect x="{f(cx - w / 2)}" y="{f(by - bh / 2)}" width="{f(w)}" height="{f(bh)}" '
                           f'rx="{f(min(st.radius, 3 * k))}" fill="{fill}" stroke="{edge}" '
                           f'stroke-width="{f(max(st.stroke, .5))}"/>')
                out.append(doc.text(cx, by, "\n".join(it["lines"]), size=small, color=S.text_on(fill, st),
                                    eid=f"lbl-{e['id']}", lh=1.2))
            if e.get("glyph"):
                gw, gh = fit_glyph(e["glyph"], ib * ctx.scale(e["id"]))
                iy = by - bh / 2 - 1 - ib / 2 if up else by + bh / 2 + 1 + ib / 2
                out.append(G.draw(doc, e["glyph"], cx, iy, gw, gh))
            doc.add("events", f'<g id="{esc(e["id"])}" class="sc-el sc-event sc-event-box" data-kind="event" '
                              f'data-label="{esc(lbl)}">{"".join(out)}</g>')
            doc.box(e["id"], cx - w / 2, cy - it["h"] / 2, w, it["h"], kind="event", label=lbl)
    y += sum(h_below) + (1 if below else 0)

    # group rows: the group's periods (in lanes) and its own point events
    rows = {}
    gev = [e for e in events if e.get("groups")]
    if groups and (gev or lanes_on):
        detail = any(g.get("detail") for g in groups) and not lanes_on
        if pills:
            rh = max(fs * 2.3, 15) + (small * 1.1 if detail else 0)
        else:
            rh = max(fs * 2.3, 15, fs * 1.25 + (m["detail_size"] * 1.25 if detail else 0) + 5)
        dosed = any(e["kind"] != "period" and e["label"] and e.get("marker") != "none" for e in gev)
        drop = small * .5 if dosed else 0          # marks with a dose over them sit lower in a taller row
        rh += 2 * drop
        y += 2
        for gi, g in enumerate(groups):
            mine = [e for e in gev if g["id"] in e["groups"]]
            lane_g, n = _lanes([e for e in mine if e["kind"] == "period"])
            n = max(1, n)
            rows[g["id"]] = y + rh / 2 - (small * .55 if detail and pills else 0)
            col = g["_color"]
            if lanes_on:                           # the row as one long outlined lane on the axis
                lh_ = rh - 4 + (n - 1) * fs * 1.75
                body = (f'<rect x="{f(x0)}" y="{f(y + 2)}" width="{f(x_end - x0)}" height="{f(lh_)}" '
                        f'rx="{f(min(st.radius, 2.5 * k))}" fill="{st.bg}" stroke="{st.ink}" '
                        f'stroke-width="{f(st.line * 1.5)}"/>')
                if g.get("detail"):
                    det = g["detail"]
                    while det and measure(det, small) > lead - 7 * k and len(det) > 4:
                        det = det[:-2].rstrip() + "\u2026"
                    body += doc.text(x0 + 4 * k, rows[g["id"]], det, size=small, anchor="start",
                                     color=S.darker(col, .25) if st.fill != "none" else st.ink)
                doc.add("rows", f'<g id="{esc(g["id"])}-lane" class="sc-el sc-lane" data-kind="lane" '
                                f'data-group="{esc(g["id"])}">{body}</g>')
                doc.box(f'{g["id"]}-lane', x0, y + 2, x_end - x0, lh_, kind="lane")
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
                    body = _row_marker(ctx, e.get("marker") or "down", tx, gy + drop, k, mcol, lbl,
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
            "row_end": x_end, "sample_rows": sample_rows, "read_mid": y_axis, "lanes": lanes_on}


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
def _empty(x0, x1, top):
    return {"mid": top + 30, "top": top, "bottom": top + 60, "rows": {}, "entry": (x0, top + 30),
            "sample_rows": {}, "read_mid": top + 30, "row_end": x1}


class _Flow:
    """What a workflow's steps share: one icon size, one arrow length, one way of writing labels."""

    def __init__(self, ctx, spec, steps, k, W, shared=True):
        self.ctx, self.doc, self.st = ctx, ctx.doc, ctx.st
        st = self.st
        self.k, self.W = k, W
        self.m = _manner(st)
        self.fs = st.font_size
        self.bold = st.key in ("cell", "soft3d")
        self.block = (spec.get("arrows") or st.flow_arrow) == "block"
        self.num = _numbering(spec, st)
        self.bh = max(st.small_size * 2.1, 9 * k)          # a block arrow's height at the head
        caps = [ctx.label(s["id"] + "-arrow", s.get("arrow", "")) for s in steps]
        caps += [c for s in steps for c in (s.get("from_labels") or {}).values()]
        capw = max([measure(c, st.small_size) for c in caps] + [0])
        self.captions = any(caps)
        # an arrow and its clearances: 8-10 % of the figure's width, every arrow the same, and shorter when the
        # icons have to be small; a caption makes room for itself
        self.cap_room = self.bh * .9 + 12 if self.block else 12
        self.gap_min = max(18.0, capw + self.cap_room if shared else 0)     # shared: one length for every arrow
        self.gap = self.gap_at(1e9)
        self.gs_cap = min(.16 * W, 11 * self.fs)           # the icon: 12-18 % of the width when there is room
        self.gs_min = max(2.6 * self.fs, 18.0)
        self.ext = {}                                      # step id -> (left, top, right, bottom) with its label
        self.at = {}                                       # step id -> (cx, cy, left, right): where arrows meet it

    def gap_at(self, gs):
        return max(self.gap_min, min(.085 * self.W, .8 * gs))

    def need(self, s):
        """The width a step's words need: the longest word of its label and detail (they wrap, but never inside
        a word), within reason."""
        ws = [measure(w, self.fs, self.bold) for w in self.ctx.label(s["id"], s["label"]).split()]
        ws += [measure(w, self.m["detail_size"]) for w in str(s.get("detail") or "").split()]
        return min(max(ws + [0]), 12 * self.fs)

    def text_w(self, s, limit):
        """The width of a step drawn as words alone."""
        lbl = self.ctx.label(s["id"], s["label"])
        ws = [measure(ln, self.fs, self.bold) for ln in wrap(lbl, limit, self.fs, self.bold)] if lbl else []
        ws += [measure(ln, self.m["detail_size"]) for ln in wrap(s["detail"], limit, self.m["detail_size"])] \
            if s.get("detail") else []
        return max(ws + [0])

    def label_h(self, s, capw):
        lbl = self.ctx.label(s["id"], s["label"])
        ds = self.m["detail_size"]
        return ((len(wrap(lbl, capw, self.fs, self.bold)) * self.fs * 1.2 if lbl else 0) +
                (len(wrap(s["detail"], capw, ds)) * ds * 1.2 + 1 if s.get("detail") else 0))

    def number(self, n, x, y):
        st, doc = self.st, self.doc
        if self.num in ("circle", "badge"):
            return step_badge(doc, x - st.small_size * .4, y + st.small_size * .3, n, filled=self.num == "badge")
        if self.num == "none":
            return ""
        return doc.text(x, y + st.small_size * .5, str(n), size=st.small_size, anchor="end",
                        color=st.ink if self.m["quiet"] else st.muted, weight=None if self.m["plain"] else "bold")

    def draw(self, s, cx, cy, w, gs, icon_h, capw, n=None, mode="under"):
        """One step at (cx, cy) in a slot w wide. mode "under": the icon with its label under it (icon_h: the
        row's icon height, so the labels of a row start on one line); "text": words alone, centred; "beside":
        the words at the left of the slot and the icon at its right (an input, drawn small)."""
        ctx, doc, m, fs = self.ctx, self.doc, self.m, self.fs
        cx, cy = ctx.at(s["id"], cx, cy)
        lbl = ctx.label(s["id"], s["label"])
        ds = m["detail_size"]
        weight = "bold" if self.bold else None
        body, num = "", ""
        if mode == "under":
            gw, gh = fit_glyph(s["glyph"], gs * ctx.scale(s["id"]))
            body = G.draw(doc, s["glyph"], cx, cy, gw, gh)
            ly = cy + icon_h / 2 + 3
            if lbl:
                body += doc.text(cx, ly, lbl, max_w=capw, eid=f"lbl-{s['id']}", baseline="top", weight=weight)
                ly += len(wrap(lbl, capw, fs, self.bold)) * fs * 1.18 + 1
            if s.get("detail"):
                body += doc.text(cx, ly, s["detail"], size=ds, color=m["detail"], max_w=capw, baseline="top")
                ly += len(wrap(s["detail"], capw, ds)) * ds * 1.18
            if n is not None:
                num = self.number(n, cx - gw / 2 - 1, cy - gh / 2)
            tw = max(self.text_w(s, capw), gw)
            self.ext[s["id"]] = (cx - tw / 2, cy - max(gh, icon_h) / 2, cx + tw / 2, ly)
            self.at[s["id"]] = (cx, cy, cx - max(w, gw) / 2, cx + max(w, gw) / 2)
            doc.box(s["id"], cx - gw / 2, cy - gh / 2, gw, gh, kind="step", label=lbl)
        else:
            isz = gs if mode == "beside" and s.get("glyph") else 0
            lim = capw
            l1 = wrap(lbl, lim, fs, self.bold) if lbl else []
            l2 = wrap(s["detail"], lim, ds) if s.get("detail") else []
            th = len(l1) * fs * 1.2 + len(l2) * ds * 1.2
            tw = max([measure(ln, fs, self.bold) for ln in l1] + [measure(ln, ds) for ln in l2] + [0])
            left = cx - w / 2
            tx, anchor = (left, "start") if mode == "beside" else (cx, "middle")
            ty = cy - th / 2
            if l1:
                body += doc.text(tx, ty, "\n".join(l1), eid=f"lbl-{s['id']}", baseline="top", weight=weight,
                                 anchor=anchor, lh=1.2)
            if l2:
                body += doc.text(tx, ty + len(l1) * fs * 1.2, "\n".join(l2), size=ds, color=m["detail"],
                                 baseline="top", anchor=anchor, lh=1.2)
            if isz:
                gw, gh = fit_glyph(s["glyph"], isz * ctx.scale(s["id"]))
                body += G.draw(doc, s["glyph"], cx + w / 2 - isz / 2, cy, gw, gh)
            if n is not None and self.num != "none":
                num = self.number(n, (left if mode == "beside" else cx - tw / 2) - 2, ty - 1)
            h = max(th, isz)
            self.ext[s["id"]] = (left if mode == "beside" else cx - tw / 2, cy - h / 2,
                                 cx + w / 2 if mode == "beside" else cx + tw / 2, cy + h / 2)
            self.at[s["id"]] = (cx, cy, self.ext[s["id"]][0], self.ext[s["id"]][2])
            doc.box(s["id"], self.ext[s["id"]][0], cy - h / 2, self.ext[s["id"]][2] - self.ext[s["id"]][0], h,
                    kind="step", label=lbl)
        doc.add("steps", f'<g id="{esc(s["id"])}" class="sc-el sc-step" data-kind="step" data-glyph="{s["glyph"]}" '
                         f'data-label="{esc(lbl)}">{num}{body}</g>')

    def caption(self, x, y, text, eid, halo=False):
        st, m = self.st, self.m
        return self.doc.text(x, y, text, size=st.small_size, color=m["cap"], italic=m["cap_italic"], eid=eid,
                             halo=st.bg if halo else None)

    def arrow(self, sid, a, b, y, cap=""):
        """The arrow into step sid along one row, from x=a to x=b: a hairline with its caption over it, or a
        block arrow with the caption inside."""
        doc, st, m = self.doc, self.st, self.m
        if self.block:
            return (f'<g id="{esc(sid)}-arrow" class="sc-el sc-flow sc-block-arrow" data-kind="flow">'
                    + block_arrow(doc, a, b, y, self.bh, cap, eid=f"lbl-{sid}-arrow") + '</g>')
        out = (f'<path d="M{f(a)},{f(y)} L{f(b)},{f(y)}" {doc.line_paint(m["arrow"], st.line)} '
               f'marker-end="{doc.marker("arrow", m["arrow"])}"/>')
        if cap:
            out += self.caption((a + b) / 2, y - 3 - st.small_size * .4, cap, f"lbl-{sid}-arrow")
        return f'<g id="{esc(sid)}-arrow" class="sc-el sc-flow" data-kind="flow">{out}</g>'

    def brackets(self, spec):
        """Brackets that gather steps under one label: under or over a run of steps, or beside a stack of them.
        Returns (top, bottom) of what was drawn, or None."""
        doc, st, m, ctx = self.doc, self.st, self.m, self.ctx
        size = self.fs if m["plain"] else st.small_size
        lo = hi = None
        for b in spec.get("brackets") or []:
            if ctx.hidden(b["id"]):
                continue
            ex = [self.ext[i] for i in b["steps"] if i in self.ext]
            if not ex:
                continue
            lf, t = min(e[0] for e in ex), min(e[1] for e in ex)
            r, bt = max(e[2] for e in ex), max(e[3] for e in ex)
            lbl = ctx.label(b["id"], b["label"])
            tick = 3 * self.k
            side = b["side"]
            if side in ("below", "above"):
                lines = wrap(lbl, max(r - lf + self.gap, 60), size) if lbl else []
                th = len(lines) * size * 1.2
                if side == "below":
                    y = bt + 3 + tick
                    body = hbracket(doc, lf, r, y, below=True, tick=tick, color=m["arrow"], w=st.line)
                    y0, y1 = bt + 3, y + 2 + th
                    ty = y + 2
                else:
                    y = t - 3 - tick
                    body = hbracket(doc, lf, r, y, below=False, tick=tick, color=m["arrow"], w=st.line)
                    y0, y1 = y - 2 - th, t - 3
                    ty = y - 2 - th
                if lines:
                    body += doc.text((lf + r) / 2, ty, "\n".join(lines), size=size, color=m["cap"], baseline="top",
                                     eid=f"lbl-{b['id']}", lh=1.2)
                box = (lf, y0, r - lf, y1 - y0)
            else:
                left = side == "left"
                x = lf - 3 - tick if left else r + 3 + tick
                body = bracket(doc, x, t, bt, side="left" if left else "right", tick=tick, color=m["arrow"],
                               w=st.line)
                tw = measure(lbl, size)
                if lbl:
                    body += doc.text(x - 3 if left else x + 3, (t + bt) / 2, lbl, size=size, color=m["cap"],
                                     anchor="end" if left else "start", eid=f"lbl-{b['id']}")
                y0, y1 = t, bt
                box = (x - tw - 3 if left else x, t, tw + 3 + tick, bt - t)
            doc.add("connectors", f'<g id="{esc(b["id"])}" class="sc-el sc-bracket" data-kind="bracket" '
                                  f'data-label="{esc(lbl)}">{body}</g>')
            doc.box(b["id"], *box, kind="bracket", label=lbl)
            lo = y0 if lo is None else min(lo, y0)
            hi = y1 if hi is None else max(hi, y1)
        return None if lo is None else (lo, hi)

    def bracket_room(self, spec, ids):
        """The height brackets will need (over, under) a row holding these step ids."""
        size = self.fs if self.m["plain"] else self.st.small_size
        over = under = 0.0
        for b in spec.get("brackets") or []:
            if b["side"] in ("above", "below") and any(i in ids for i in b["steps"]):
                h = 3 + 3 * self.k + 2 + (size * 1.2 * (1 + len(b["label"]) // 40) if b["label"] else 0) + 2
                if b["side"] == "above":
                    over = max(over, h)
                else:
                    under = max(under, h)
        return over, under


def _steps(ctx, spec, x0, x1, top, k, W, align="center"):
    """A chain of steps: icons in a row, short equal arrows between them, labels under. A row that would make
    the icons too small, or cut a label's words, wraps into rows read left to right, top to bottom."""
    doc, st = ctx.doc, ctx.st
    steps = [s for s in spec.get("steps", []) if not ctx.hidden(s["id"])]
    if not steps:
        return _empty(x0, x1, top)
    if any("from" in s for s in steps):
        return _graph(ctx, spec, steps, x0, x1, top, k, W, align)
    F = _Flow(ctx, spec, steps, k, W)
    m = F.m
    A = x1 - x0

    def slots(row, gs):
        g = F.gap_at(gs)
        out = []
        for s in row:
            if not s["glyph"]:
                out.append(max(F.text_w(s, 12 * F.fs), 10.0))
                continue
            gw, _ = fit_glyph(s["glyph"], gs)
            out.append(max(gw, .5 * gs, F.need(s) - g + 10))
        return out

    def fit(row, wrapped):
        gs = F.gs_cap
        while gs >= F.gs_min:
            g = F.gap_at(gs)                           # a label may run (g - 10) / 2 past its slot at each end;
            room = A - (g - 10) - (g * .9 if wrapped else 0)          # a wrapped chain needs room to turn
            if sum(slots(row, gs)) + g * (len(row) - 1) <= room:
                return gs
            gs *= .95
        return None

    n = len(steps)
    best = None
    for nrows in range(1, n + 1):
        per = math.ceil(n / nrows)
        chunks = [steps[i:i + per] for i in range(0, n, per)]
        sizes = [fit(c, len(chunks) > 1) for c in chunks]
        if all(sizes) or per == 1:
            best = (chunks, min(z or F.gs_min for z in sizes))
            break
    chunks, gs = best
    g = F.gap = F.gap_at(gs)
    over = (g - 10) / 2
    y = top + (st.small_size * 1.4 if F.captions and not F.block else 2)
    row_bottom, nodes = [], []                         # nodes: (step, cx, cy, w, row, icon_h, capw)
    for r, row in enumerate(chunks):
        ws = slots(row, gs)
        gr = g
        total = sum(ws) + gr * (len(row) - 1)
        if len(chunks) > 1:
            xa = x0 + over + g * .45
        elif align == "left":
            xa = x0 + over * (0 if total + over <= A else 0)
        elif align == "right":
            xa = x1 - total
        else:
            xa = x0 + (A - total) / 2
        xa = max(x0, min(xa, x1 - total))
        b_over, b_under = F.bracket_room(spec, {s["id"] for s in row})
        y += b_over
        icon_h = max([fit_glyph(s["glyph"], gs * ctx.scale(s["id"]))[1] for s in row if s["glyph"]] + [0])
        icon_h = icon_h or F.fs * 2.4
        cy = y + icon_h / 2
        lab_h, x = 0, xa
        for s, w in zip(row, ws):
            capw = max(w + g - 10, 20)
            if s["glyph"]:
                lab_h = max(lab_h, F.label_h(s, capw))
            nodes.append((s, x + w / 2, cy, w, r, icon_h, capw))
            x += w + gr
        row_bottom.append(cy + icon_h / 2 + 3 + lab_h + b_under)
        y = row_bottom[-1] + 14 * k + (st.small_size * 1.3 if F.captions else 0)
    prev = None
    for i, (s, cx, cy, w, r, icon_h, capw) in enumerate(nodes):
        F.draw(s, cx, cy, w, gs, icon_h, capw, n=i + 1, mode="under" if s["glyph"] else "text")
        cx, cy, left, right = F.at[s["id"]]
        cap = ctx.label(s["id"] + "-arrow", s.get("arrow", ""))
        if prev is not None:
            px, py, pleft, pright, prow = prev
            pad = 4 if F.block else 3
            if r == prow:
                doc.add("connectors", F.arrow(s["id"], pright + pad, left - pad - (0 if F.block else 1.5), cy, cap))
            else:        # a carriage return: right, down under the captions, back left, down into the next row
                yr = row_bottom[prow] + 7 * k
                xr = min(pright + g * .45, W - MARGIN / 2)
                xl = max(left - g * .45, MARGIN / 2)
                pts = [(pright + 3, py), (xr, py), (xr, yr), (xl, yr), (xl, cy), (left - 4.5, cy)]
                out = (f'<path d="{poly_path(pts, 4 * k)}" {doc.line_paint(m["arrow"], st.line)} '
                       f'marker-end="{doc.marker("arrow", m["arrow"])}"/>')
                if cap:
                    out += F.caption((xl + xr) / 2, yr - 3 - st.small_size * .4, cap, f"lbl-{s['id']}-arrow")
                doc.add("connectors", f'<g id="{esc(s["id"])}-arrow" class="sc-el sc-flow sc-return" '
                                      f'data-kind="flow">{out}</g>')
        prev = (cx, cy, left, right, r)
    drawn = F.brackets(spec)
    bottom = max([row_bottom[-1] + 2] + ([drawn[1] + 2] if drawn else []))
    first, last = F.at[steps[0]["id"]], F.at[steps[-1]["id"]]
    return {"mid": first[1], "top": min([top] + ([drawn[0] - 2] if drawn else [])), "bottom": bottom, "rows": {},
            "entry": (first[2] - 2, first[1]), "axis": False, "sample_rows": {},
            "read_mid": last[1], "row_end": x1, "exit": (last[3] + 4, last[1])}


def _graph(ctx, spec, steps, x0, x1, top, k, W, align="center"):
    """Steps that converge or branch: every step sits in the column after the last of the steps it comes from;
    the inputs of one step are stacked beside it and their arrows meet on it, and the arms out of one step are
    stacked after it and each goes on along its own row."""
    doc, st = ctx.doc, ctx.st
    F = _Flow(ctx, spec, steps, k, W, shared=False)
    m, fs = F.m, F.fs
    by = {s["id"]: s for s in steps}
    src = {s["id"]: [u for u in s.get("from") or [] if u in by] for s in steps}
    layer = {}

    def lay(i, seen=()):
        if i not in layer:
            layer[i] = 1 + max([lay(u, seen + (i,)) for u in src[i] if u not in seen] + [-1])
        return layer[i]
    for s in steps:
        lay(s["id"])
    cols = [[s for s in steps if layer[s["id"]] == li] for li in range(max(layer.values()) + 1)]
    kids = {s["id"]: [c["id"] for c in steps if s["id"] in src[c["id"]]] for s in steps}
    A = x1 - x0
    # an input is its words with a small icon beside them; any other step is an icon over its label, or words alone
    mode = {s["id"]: ("beside" if s.get("source") else ("under" if s["glyph"] else "text")) for s in steps}
    stacked = max(len([s for s in c if mode[s["id"]] == "under"]) for c in cols)
    fans = [any(len(src[s["id"]]) > 1 or len(kids[u]) > 1 for s in col for u in src[s["id"]]) for col in cols]

    def cap_need(col):                             # the room the captions on the arrows into a column ask for
        caps = [c for s in col for c in [ctx.label(s["id"] + "-arrow", s.get("arrow", ""))] +
                list((s.get("from_labels") or {}).values())]
        w = max([measure(c, st.small_size) for c in caps] + [0])
        return w + F.cap_room + (10 if any(s.get("from_labels") for s in col) else 0) if w else 0
    needs = [cap_need(col) for col in cols]

    def gaps_at(gs):                               # arrows that fan get a little more run
        return [max(F.gap_at(gs) * (1.25 if fans[i] else 1), needs[i]) for i in range(1, len(cols))]

    def small_icon(gs):
        return max(2.4 * fs, min(.5 * gs, 4.5 * fs))

    def widths(gs):
        g = F.gap_at(gs)
        out = []
        for col in cols:
            ws = []
            for s in col:
                if mode[s["id"]] == "under":
                    ws.append(max(fit_glyph(s["glyph"], gs)[0], .5 * gs, F.need(s) - g + 10))
                else:
                    tw = F.text_w(s, 13 * fs)
                    ws.append(tw + (small_icon(gs) + 5 if any(mode[c["id"]] == "beside" for c in col) else 0))
            out.append(max(ws))
        return out
    cap = F.gs_cap if stacked < 3 else max(F.gs_min, min(F.gs_cap, .5 * W / stacked - 3 * fs))
    gs = cap
    while gs > F.gs_min and sum(widths(gs)) + sum(gaps_at(gs)) > A - (F.gap_at(gs) - 10):
        gs *= .95
    g = F.gap = F.gap_at(gs)
    gaps = gaps_at(gs)
    cw = widths(gs)
    total = sum(cw) + sum(gaps)
    xa = x0 if align == "left" else (x1 - total if align == "right" else x0 + (A - total) / 2)
    over0, over1 = [max([(F.text_w(s, max(cw[i] + g - 10, 20)) - cw[i]) / 2
                         for s in cols[i] if mode[s["id"]] == "under"] + [0])
                    for i in (0, -1)]              # how far the end columns' labels run past their icons
    xa = max(x0 + over0, min(xa, x1 - total - over1))
    colx, x = [], xa
    for i, w in enumerate(cw):
        colx.append(x + w / 2)
        x += w + (gaps[i] if i < len(gaps) else 0)
    icon_h = max([fit_glyph(s["glyph"], gs)[1] for s in steps if mode[s["id"]] == "under"] + [0]) or fs * 2.4
    up, down, capw = {}, {}, {}
    for li, col in enumerate(cols):
        for s in col:
            i = s["id"]
            if mode[i] == "under":
                capw[i] = max(cw[li] + g - 10, 20)
                up[i], down[i] = icon_h / 2, icon_h / 2 + 3 + F.label_h(s, capw[i])
            else:
                capw[i] = 13 * fs
                h = max(F.label_h(s, capw[i]), small_icon(gs) if mode[i] == "beside" else 0)
                up[i] = down[i] = h / 2
    vgap = max(5.0, fs * .9)
    ypos = {}
    for li, col in enumerate(cols):
        want = {}
        for s in col:
            i = s["id"]
            ps = [u for u in src[i] if u in ypos]
            if not ps:
                want[i] = 0.0
            elif len(ps) == 1 and len([c for c in kids[ps[0]] if layer[c] == li]) > 1:
                sibs = [c for c in kids[ps[0]] if layer[c] == li]
                pitch = max(up[c] + down[c] for c in sibs) + vgap
                want[i] = ypos[ps[0]] + (sibs.index(i) - (len(sibs) - 1) / 2) * pitch
            else:
                want[i] = sum(ypos[u] for u in ps) / len(ps)
        order = sorted(col, key=lambda s: want[s["id"]])       # stable: the spec's order where nothing decides
        pos, prev_b = {}, None
        for s in order:
            i = s["id"]
            yv = want[i] if prev_b is None else max(want[i], prev_b + vgap + up[i])
            pos[i] = yv
            prev_b = yv + down[i]
        shift = sum(want.values()) / len(col) - sum(pos.values()) / len(col)
        for i in pos:
            ypos[i] = pos[i] + shift
    b_over, _ = F.bracket_room(spec, set(by))
    y_min = min(ypos[i] - up[i] for i in ypos)
    off = top + b_over + (st.small_size * 1.4 if F.captions and not F.block else 2) - y_min
    number = 0
    for li, col in enumerate(cols):
        for s in col:
            i = s["id"]
            number += 0 if s.get("source") else 1
            F.draw(s, colx[li], ypos[i] + off, cw[li], small_icon(gs) if mode[i] == "beside" else gs, icon_h,
                   capw[i], n=None if s.get("source") else number, mode=mode[i])
    # the arrows -----------------------------------------------------------------------------------
    acol = m["arrow"]
    head = f' marker-end="{doc.marker("arrow", acol)}"'
    paint = doc.line_paint(acol, st.line)
    pad = 3.0
    for s in steps:
        i = s["id"]
        ins = sorted(src[i], key=lambda u: F.at[u][1])
        if not ins:
            continue
        cx, cy, left, right = F.at[i]
        cap_ = ctx.label(i + "-arrow", s.get("arrow", ""))
        labels = s.get("from_labels") or {}
        join = s.get("join") or (by[ins[0]].get("join") if len(ins) == 1 else None) or "fan"
        out = []
        if len(ins) == 1:
            u = ins[0]
            ux, uy, uleft, uright = F.at[u]
            cap_ = labels.get(u) or cap_
            sibs = kids[u]
            if abs(uy - cy) < 1:
                doc.add("connectors", F.arrow(i, uright + pad + (1 if F.block else 0), left - pad - 1.5, cy, cap_))
                continue
            if join == "bus" and len(sibs) > 1:      # the arms leave along a spine, at right angles
                spine = uright + (left - uright) * .45
                pts = [(uright + pad, uy), (spine, uy), (spine, cy), (left - pad - 1.5, cy)]
                out.append(f'<path d="{poly_path(pts, 2.5)}" {paint}{head}/>')
                mid = ((spine + left) / 2, cy)
            else:
                out.append(f'<path d="M{f(uright + pad)},{f(uy)} L{f(left - pad - 1.5)},{f(cy)}" {paint}{head}/>')
                mid = ((uright + left) / 2, (uy + cy) / 2)
            if cap_:
                out.append(F.caption(mid[0], mid[1] - 2 - st.small_size * .5, cap_, f"lbl-{i}-arrow", halo=True))
        elif join == "bracket":                    # a bracket gathers the inputs; one arrow goes on from it
            bx = max(F.at[u][3] for u in ins) + 3 + 3 * k
            y0, y1 = F.at[ins[0]][1], F.at[ins[-1]][1]
            out.append(bracket(doc, bx, y0, y1, side="right", tick=3 * k, color=acol, w=st.line))
            ym = cy if y0 - 1 <= cy <= y1 + 1 else (y0 + y1) / 2
            pts = [(bx, ym), (left - pad - 1.5, ym)] if abs(ym - cy) < 1 else \
                [(bx, ym), ((bx + left) / 2, ym), ((bx + left) / 2, cy), (left - pad - 1.5, cy)]
            out.append(f'<path d="{poly_path(pts, 2.5)}" {paint}{head}/>')
            if cap_:
                out.append(F.caption((bx + left - pad) / 2, cy - 3 - st.small_size * .4, cap_, f"lbl-{i}-arrow"))
        elif join == "bus":
            spine = left - (left - max(F.at[u][3] for u in ins)) * .4
            out.append(bus(doc, [(F.at[u][3] + pad, F.at[u][1]) for u in ins], (left - pad - 1.5, cy), spine,
                           color=acol, w=st.line, head="arrow"))
            if cap_:
                out.append(F.caption((spine + left) / 2, cy - 3 - st.small_size * .4, cap_, f"lbl-{i}-arrow"))
        else:                                       # arrows that converge on the step, spread a little where they land
            reach = min(up[i], gs * .32) if mode[i] == "under" else min(up[i], fs)
            sx = max(F.at[u][3] for u in ins) + pad    # the arrows start on one line
            tx = left - pad - 1.5
            turn = tx - min((tx - sx) * .3, gs * .5)
            for j, u in enumerate(ins):
                ux, uy, uleft, uright = F.at[u]
                ty = cy + (0 if len(ins) == 1 else (j / (len(ins) - 1) - .5) * 2 * reach)
                if labels:                         # captioned: each runs level under its caption, then turns in
                    d = poly_path([(uright + pad, uy), (turn, uy), (tx, ty)], 0)
                elif abs(uy - ty) > 2:             # an outer arrow bends, and comes in level like the middle one
                    d = f"M{f(sx)},{f(uy)} Q{f(sx + (tx - sx) * .38)},{f(ty)} {f(tx)},{f(ty)}"
                else:
                    d = f"M{f(sx)},{f(uy)} L{f(tx)},{f(ty)}"
                out.append(f'<path d="{d}" {paint}{head}/>')
                if labels.get(u):
                    out.append(F.caption((uright + pad + turn) / 2, uy - 3 - st.small_size * .4, labels[u],
                                         f"lbl-{i}-from-{u}"))
            if cap_:
                out.append(F.caption(left - pad - g * .3, cy - reach - 3 - st.small_size * .5, cap_,
                                     f"lbl-{i}-arrow", halo=True))
        doc.add("connectors", f'<g id="{esc(i)}-arrow" class="sc-el sc-flow sc-join-{join}" data-kind="flow">'
                              f'{"".join(out)}</g>')
    drawn = F.brackets(spec)
    y_top = min([F.ext[i][1] for i in F.ext] + ([drawn[0]] if drawn else []))
    y_bot = max([F.ext[i][3] for i in F.ext] + ([drawn[1]] if drawn else []))
    roots = [s for s in cols[0]]
    ends = [s for s in steps if not kids[s["id"]]]
    first = F.at[roots[len(roots) // 2]["id"]] if len(roots) % 2 else None
    ey = first[1] if first else sum(F.at[s["id"]][1] for s in roots) / len(roots)
    ex = min(F.at[s["id"]][2] for s in roots) - 2
    last = F.at[ends[-1]["id"]] if len(ends) == 1 else None
    ry = last[1] if last else sum(F.at[s["id"]][1] for s in ends) / max(1, len(ends))
    blk = {"mid": ey, "top": min(top, y_top - 2), "bottom": y_bot + 2, "rows": {}, "entry": (ex, ey),
           "axis": False, "sample_rows": {}, "read_mid": ry, "row_end": x1}
    if last:
        blk["exit"] = (last[3] + 4, last[1])
    return blk
