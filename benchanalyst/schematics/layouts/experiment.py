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

import dataclasses
import itertools
import math
import re

from .. import glyphs as G
from .. import styles as S
from ..svg import Doc, esc, f, measure, wrap
from .common import MARGIN, Ctx, block_arrow, bracket, bus, fit_glyph, hbracket, pack_1d, poly_path, step_badge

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
            "detail": st.ink if quiet else st.muted, "detail_size": st.font_size if plain else st.small_size}


def _numbering(spec, st):
    """How the steps are numbered: the spec's "numbering" wins over the style's; "on" asks for the style's own
    form, or a small outlined circle where the style has none."""
    v = spec.get("numbering")
    if v == "on":
        return st.step_number if st.step_number != "none" else "circle"
    return v or st.step_number


def _line_style(st):
    """The line-art style with this style's page, ink and type: what "icons": "line" draws the icons in."""
    if st.key not in _LINE_STYLES:
        base = S.get("line")
        _LINE_STYLES[st.key] = dataclasses.replace(
            base, bg=st.bg, ink=st.ink, muted=st.muted, rule=st.rule, font=st.font, font_width=st.font_width,
            font_size=st.font_size, small_size=st.small_size, stroke=max(.5, min(st.line, .8)))
    return _LINE_STYLES[st.key]


_LINE_STYLES = {}


def _icon(ctx, name, x, y, w, h, color=None, pose=None):
    """An element drawn in the figure's manner: the style's own, or ("icons": "line") as black line art, the
    way an apparatus is drawn. pose: how the element is drawn this time (handed to its drawing)."""
    doc = ctx.doc
    pose = dict(pose) if pose else None
    if ctx.spec.get("icons") != "line" or doc.style.fill == "none":
        return G.draw(doc, name, x, y, w, h, color=color, params=pose)
    was = doc.style
    doc.style = _line_style(was)
    try:                                          # in ink throughout: an element's natural colours are left out
        return _line_art(G.draw(doc, name, x, y, w, h, color=doc.style.ink, params=pose), doc.style)
    finally:
        doc.style = was


_PAINT = re.compile(r'\b(fill|stroke)="(#[0-9A-Fa-f]{6}|#[0-9A-Fa-f]{3}|url\([^)]*\))"')


def _line_art(svg, st):
    """Hold the line manner in an element that paints with colours of its own (a red vessel, a green leaf, a
    shaded fill): every coloured stroke becomes ink, every coloured fill the page (a light one) or a pale grey."""
    pale = S.mix(st.ink, st.bg, .86)

    def one(mt):
        attr, v = mt.group(1), mt.group(2)
        if v.startswith("url"):
            return f'{attr}="{st.bg if attr == "fill" else st.ink}"'
        hx = v[1:] if len(v) == 7 else "".join(c * 2 for c in v[1:])
        r, g, b = (int(hx[i:i + 2], 16) for i in (0, 2, 4))
        if max(r, g, b) - min(r, g, b) <= 24:      # a grey, black or white: the line manner's own
            return mt.group(0)
        if attr == "stroke":
            return f'stroke="{st.ink}"'
        return f'fill="{st.bg if .3 * r + .59 * g + .11 * b > 190 else pale}"'
    return _PAINT.sub(one, svg)


def _n_italic(svg, text):
    """A count, "(n = 38)" or "n = 10 per group": its n is set in italic, as the journals set it."""
    if not re.match(r"\s*\(?\s*n\s*=", str(text)):
        return svg
    return re.sub(r"(>\(?)n(?=[\s=<])", r'\1<tspan font-style="italic">n</tspan>', svg, count=1)


def _own(ctx, it):
    """The colour an item gives its drawing: its own "color" (or one set by hand), None for the element's own."""
    c = ctx.o(it["id"]).get("color") or it.get("color")
    return S.resolve_color(c, ctx.st, "neutral") if c else None


def _heading(doc, spec, W):
    """The title of the figure, when it is shown ("show_title"): a heading at the label size at the top left,
    on the panel letter's line and after it. Returns the height it takes.

    render.py writes a shown title after the layout; a layout that has a better place for it says so in
    doc.title_at (x, y, text, size, weight), and render sets it there."""
    st = doc.style
    title = str(spec.get("title") or "")
    if not (spec.get("show_title") and title) or doc.boxes or doc.texts:     # not for a figure inside another
        return 0.0
    hidden = ((spec.get("overrides") or {}).get("panel-letter") or {}).get("hidden")
    L = "" if hidden else str(spec.get("letter") or "")
    lsize = max(st.title_size, st.font_size * 1.15)
    x = lsize * .75 * len(L) + 3 + 2 + st.font_size * .6 if L else MARGIN
    y = lsize * .95 if L else MARGIN + st.font_size * .9
    size, weight = st.font_size, None if st.card == "plain" else "bold"
    if spec.get("title_weight"):                  # the spec's own: regular or bold
        weight = "bold" if spec["title_weight"] == "bold" else None
    lines = wrap(title, W - x - MARGIN, size, weight == "bold")
    tw = max([measure(ln, size, weight == "bold") for ln in lines] + [0])
    if spec.get("title_align") == "center":       # centred on the page, or ending at its right edge
        x = max(x, (W - tw) / 2)
    elif spec.get("title_align") == "right":
        x = max(x, W - MARGIN - tw * 1.05)         # (the title is set from its start: a little room for the font)
    doc.title_at = (x, y, "\n".join(lines), size, weight)
    return max(y + (len(lines) - 1) * size * 1.18 + size * .5 - MARGIN, lsize * 1.25 + 1 - MARGIN if L else 0)


def _mark(doc):
    """What has been drawn so far, for _shift."""
    return {key: len(items) for key, _, items in doc.layers}, set(doc.boxes), len(doc.texts)


def _shift(doc, mark, dx, dy, until=None):
    """Move everything drawn since mark (and before the mark until, when given) by (dx, dy): its svg, its boxes
    and its measured texts."""
    if abs(dx) < .01 and abs(dy) < .01:
        return
    counts, had, n_text = mark
    counts1, had1, n_text1 = until or ({}, None, len(doc.texts))
    for key, _, items in doc.layers:
        n, n1 = counts.get(key, 0), counts1.get(key, len(items)) if until else len(items)
        if n1 > n:
            items[n:n1] = [f'<g transform="translate({f(dx)} {f(dy)})">{"".join(items[n:n1])}</g>']
            for c in (counts1,) if until else ():  # the later mark still points after what was moved
                c[key] = n + 1
    for i, b in doc.boxes.items():
        if i not in had and (had1 is None or i in had1):
            b["x"], b["y"] = round(b["x"] + dx, 2), round(b["y"] + dy, 2)
    doc.texts[n_text:n_text1] = [(t[0], t[1] + dx, t[2] + dy) + tuple(t[3:]) for t in doc.texts[n_text:n_text1]]


def _flow_cols(steps):
    """How many columns a workflow takes: its steps in a chain, or the longest path through its arms."""
    if not any("from" in s for s in steps):
        return len(steps)
    by = {s["id"]: s for s in steps}
    depth = {}

    def d(i, seen=()):
        if i not in depth:
            depth[i] = 1 + max([d(u, seen + (i,)) for u in by[i].get("from") or [] if u in by and u not in seen] + [0])
        return depth[i]
    return max(d(i) for i in by)


def _chain_metrics(ctx, subj, k):
    """A subject drawn as a chain of parts: (part width, the width of the names, the whole width)."""
    fs = ctx.st.font_size
    pw = max(1.5 * fs, 9 * k) * ctx.scale("subjects")
    lw = max([measure(ctx.label(p["id"], p["label"]), fs) for p in subj["parts"]] + [0])
    wide = pw * .55 if any(p.get("shape") == "pair" or p.get("glyph") for p in subj["parts"]) else 0
    return pw, lw, pw * 1.5 + wide + 4 + lw + 2


def _chain(ctx, subj, x_left, cy, height, k):
    """The parts of a subject stacked top to bottom (a receptor's domains): pale boxes outlined in a darker tone
    of their colour and joined by a line, each named at its right; the part marked "membrane" sits between two
    dashed lines. Returns (svg, top, bottom, the x and y its arrow leaves from)."""
    doc, st = ctx.doc, ctx.st
    fs = st.font_size
    parts = [p for p in subj["parts"] if not ctx.hidden(p["id"])]
    n = max(1, len(parts))
    pw, lw, width = _chain_metrics(ctx, subj, k)
    ph = max(1.5 * fs, min(3.4 * fs, height / (n + .4 * (n - 1))))
    lg = .4 * ph
    total = n * ph + (n - 1) * lg
    wide = pw * .55 if any(p.get("shape") == "pair" or p.get("glyph") for p in subj["parts"]) else 0
    sx = x_left + pw * .75 + wide                  # (a part drawn as a pair stands out to the left of the line)
    y = cy - total / 2
    sw = max(st.line * 1.5, .8)
    out = [f'<path d="M{f(sx)},{f(y + ph / 2)} L{f(sx)},{f(y + total - ph / 2)}" {doc.line_paint(st.ink, sw)}/>']
    for i, p in enumerate(parts):
        col = ctx.color(p["id"], p.get("color"), BOX_ROLES[i % len(BOX_ROLES)])
        fill = S.mix(col, st.bg, .82) if st.fill != "none" else st.bg
        edge = S.darker(col, .1) if st.fill != "none" else st.ink
        psw = sw
        if p.get("fill") is False:                # outline only: the page inside, the colour as given outside
            fill, edge, psw = st.bg, (col if st.fill != "none" else st.ink), sw * 1.35
        lbl = ctx.label(p["id"], p["label"])
        body = ""
        if p.get("membrane"):                     # the membrane: two dashed lines across the whole subject
            for my in (y - lg * .3, y + ph + lg * .3):
                body += (f'<path d="M{f(x_left)},{f(my)} L{f(x_left + width)},{f(my)}" '
                         f'{doc.line_paint(st.ink, st.line, "2.4 1.8")}/>')
        paint = f'fill="{fill}" stroke="{edge}" stroke-width="{f(psw)}"'
        if p.get("glyph"):                        # an element in the part's place, on the line
            gw, gh = fit_glyph(p["glyph"], ph)
            if gw > pw * 2:
                gw, gh = pw * 2, gh * pw * 2 / gw
            body += _icon(ctx, p["glyph"], sx, y + ph / 2, gw, gh, color=col if p.get("color") else None,
                          pose=p.get("pose"))
        elif p.get("shape") == "pair":            # two lobes side by side, joined over the top by a looped linker
            lw_, gp = pw * .62, pw * .3
            xl = sx - lw_ - gp                    # the left lobe's centre; the right one stands on the line
            top = y + ph * .12
            body += (f'<path class="sc-linker" d="M{f(xl)},{f(top + 1)} C{f(xl)},{f(y - ph * .3)} '
                     f'{f(sx)},{f(y - ph * .3)} {f(sx)},{f(top + 1)}" {doc.line_paint(st.ink, sw * 1.2)}/>')
            for lx in (xl, sx):
                body += (f'<rect x="{f(lx - lw_ / 2)}" y="{f(top)}" width="{f(lw_)}" height="{f(y + ph - top)}" '
                         f'rx="{f(lw_ * .46)}" {paint}/>')
        elif p.get("shape") == "oval":
            body += f'<ellipse cx="{f(sx)}" cy="{f(y + ph / 2)}" rx="{f(pw / 2)}" ry="{f(ph / 2)}" {paint}/>'
        else:
            body += (f'<rect x="{f(sx - pw / 2)}" y="{f(y)}" width="{f(pw)}" height="{f(ph)}" '
                     f'rx="{f(min(pw, ph) * .32)}" {paint}/>')
        if lbl:
            body += doc.text(sx + pw / 2 + 4, y + ph / 2, lbl, anchor="start", eid=f"lbl-{p['id']}")
        cls = "sc-el sc-part" + (" sc-membrane" if p.get("membrane") else "")
        out.append(f'<g id="{esc(p["id"])}" class="{cls}" data-kind="part" data-label="{esc(lbl)}">{body}</g>')
        doc.box(p["id"], sx - pw / 2, y, pw, ph, kind="part", label=lbl)
        y += ph + lg
    return "".join(out), cy - total / 2, cy + total / 2, sx


def _arrow_path(doc, pts, col, w, head=True, r=2.5):
    m = f' marker-end="{doc.marker("arrow", col)}"' if head else ""
    return f'<path d="{poly_path(pts, r)}" {doc.line_paint(col, w)}{m}/>'


def _join(doc, srcs, dsts, spine, col, w):
    """What comes out of one part of the figure goes into the next: one arrow, or a bus at right angles when
    there are several ends on either side."""
    if len(srcs) == 1 and len(dsts) == 1:
        (ax, ay), (bx, by_) = srcs[0], dsts[0]
        pts = [(ax, ay), (bx - 3, by_)] if abs(ay - by_) < 1 else [(ax, ay), (spine, ay), (spine, by_), (bx - 3, by_)]
        return _arrow_path(doc, pts, col, w)
    if len(srcs) == 1:
        return bus(doc, srcs[0], [(x - 3, y) for x, y in dsts], spine, color=col, w=w, head="arrow")
    if len(dsts) == 1:
        return bus(doc, list(srcs), (dsts[0][0] - 3, dsts[0][1]), spine, color=col, w=w, head="arrow")
    ym = sum(y for _, y in dsts) / len(dsts)
    s1 = max(x for x, _ in srcs) + (spine - max(x for x, _ in srcs)) * .5
    return (bus(doc, list(srcs), (spine, ym), s1, color=col, w=w)
            + bus(doc, (spine, ym), [(x - 3, y) for x, y in dsts], spine, color=col, w=w, head="arrow"))


def _type_floor(doc):
    """No type under 5 pt in print: at a size.scale under 1 the label and small sizes are raised to what prints
    at 5 pt (the figure grows a little taller instead)."""
    k = getattr(doc, "scale", 1) or 1
    st, lo = doc.style, 5.05 / k
    if k < 1 and not doc.boxes and not doc.texts and min(st.font_size, st.small_size) < lo:
        doc.style = dataclasses.replace(st, font_size=max(st.font_size, lo), small_size=max(st.small_size, lo))


def layout(doc, spec, W):
    _type_floor(doc)
    if spec.get("arrangement") == "apparatus" and spec.get("chambers"):
        return _apparatus(doc, spec, W)
    ctx = Ctx(doc, spec)
    for it in (spec.get("steps") or []) + (spec.get("readouts") or []):
        if it.get("size"):                        # a step or a readout drawn larger than the others (an image tile)
            ctx.sizes[it["id"]] = it["size"]
        for c in it.get("chain") or []:           # and so is a small step in a stage's row
            if c.get("size") and c.get("glyph"):
                ctx.sizes[c["id"]] = c["size"]
    st = doc.style
    for key in ("rows", "connectors", "timeline", "events", "steps", "groups", "subjects", "readouts"):
        doc.layer(key)                            # drawing order: guides under bars, connectors under icons
    k = max(.85, min(1.5, W / 480))
    fs = st.font_size
    m = _manner(st)
    # the parts of the figure: a workflow (steps), one or several timelines, or a workflow that feeds timelines
    tls = spec.get("timelines") or ([spec["timeline"]] if spec.get("timeline") else [])
    flow_steps = [s for s in spec.get("steps") or [] if not ctx.hidden(s["id"])]
    feed = bool(tls and flow_steps)
    shared = [g for g in spec.get("groups", []) if not ctx.hidden(g["id"])]
    tgroups = [[g for g in tl["groups"] if not ctx.hidden(g["id"])] if "groups" in tl else shared for tl in tls] \
        or [shared]
    groups = []
    for gs_ in tgroups:
        gcol = _group_colors(st, gs_)
        for g in gs_:
            if not any(g is o for o in groups):
                g["_color"] = ctx.color(g["id"], gcol[g["id"]])
                groups.append(g)
    reads = [r for r in spec.get("readouts", []) if not ctx.hidden(r["id"])]
    subj = spec.get("subjects") if spec.get("subjects") and not ctx.hidden("subjects") else None
    chain = bool(subj and subj.get("parts"))
    top = MARGIN + _heading(doc, spec, W)
    lsize = max(st.title_size, fs * 1.15)         # a part's own panel letter, set as the figure's is
    letters = []                                  # (id, letter, x, y of its top): drawn last
    if any(tl.get("letter") for tl in tls):       # the letters stand on one line at the top, clear of the drawing
        top = max(top, lsize * 1.25 + 1)
    lanes_of = [bool(tl.get("lanes") and gs_) for tl, gs_ in zip(tls, tgroups)] or [False]
    pills = not m["quiet"]                        # group names in filled pills, or as plain text

    # column widths -------------------------------------------------------------------------------
    sbox = 34 * k
    if subj and (feed or not tls):                # beside a workflow the subject is drawn at the steps' scale
        sbox = max(sbox, min(.11 * W, 9 * fs))
    sbox *= ctx.scale("subjects") if subj else 1
    subj_w = 0
    subj_max = 100 * k if tls and not feed else min(100 * k, max(.2 * W, 60))   # beside a workflow it wraps sooner
    if chain:
        subj_w = _chain_metrics(ctx, subj, k)[2]
        subj_max = max(subj_w, 60 * k)
    elif subj:
        gw, _ = fit_glyph(subj["glyph"], sbox)
        lab = ctx.label("subjects", subj.get("label", ""))
        lab_w = max([measure(ln, fs) for ln in wrap(lab, subj_max, fs)] + [0])
        subj_w = max(gw, min(lab_w, subj_max), measure(subj.get("n", ""), st.small_size)) + 4
    pill_h = fs * 1.75
    gbold = not m["plain"]
    grp_w = 0
    if groups:
        grp_w = max(measure(ctx.label(g["id"], g["label"]), fs, gbold) for g in groups) + (14 if pills else 2)
        det = [g.get("detail", "") for gs_, ln in zip(tgroups, lanes_of) if not ln for g in gs_]
        grp_w = max(grp_w, max([measure(d_, m["detail_size"]) for d_ in det] + [0]))
        grp_w = min(grp_w, W * .26)
    axl_w = max([measure(tl.get("axis_label", ""), st.small_size, gbold) for tl in tls] + [0])
    ib = 16 * k                                   # one icon size for every icon in the figure
    n_ic = sum(1 for tl in tls for e in tl.get("events", []) if e.get("glyph"))
    if tls and 0 < n_ic <= 6 and not spec.get("compact"):
        # a few icons on a wide axis: drawn at 4-5 % of the width (the size the journals' timelines use), not lost
        # as specks in a strip of air
        ib = max(ib, min(.045 * W, 3.6 * fs))
    if not tls:                                   # what a workflow measures, nearer the scale of its steps
        ib = max(ib, min(.055 * W, 4 * fs))
    c_read = 10 * k if tls else max(10 * k, .075 * W)       # the run from the last step to what is measured
    timed = [[r for r in reads if r.get("t") and int(r.get("timeline") or 1) - 1 == i] for i in range(len(tls))]
    listed = [r for r in reads if not r.get("t")]
    read_w = 0
    if reads:
        read_w = min(max(measure(ctx.label(r["id"], r["label"]), fs) for r in reads), 92 * k) + 14 \
            + max(fit_glyph(r["glyph"], ib * max(1.0, ctx.scale(r["id"])))[0] if ctx.scale(r["id"]) > 1 else ib
                  for r in reads)
    at = ""                                       # a workflow that feeds a timeline: beside it when both have room
    if feed:
        at = spec.get("workflow_at") or ("left" if _flow_cols(flow_steps) <= 3 and W >= 400 else "above")
        if at == "above" and not spec.get("workflow_at") and _flow_cols(flow_steps) <= 3 \
                and W * (getattr(doc, "scale", 1) or 1) >= 400:
            doc.tight = "the workflow beside its timeline"     # enlarged type alone must not change the arrangement
    c_split = 16 * k if subj and groups else (14 * k if subj else 0)
    if subj and (feed or (not groups and not tls)):
        c_split = max(c_split, .07 * W)           # the arrow from the subject into a workflow, as long as the others
    c_join = 14 * k if groups else 0
    x_subj = MARGIN
    x_wf0 = x_subj + subj_w + c_split
    x_main1 = W - MARGIN - (read_w + c_read if reads else 0)
    x_wf1, c_feed = x_main1, max(16 * k, .05 * W)
    wf, wf_marks = None, None
    if at == "left":                              # subject, workflow, groups, timeline: one row
        room = x_main1 - x_wf0 - grp_w - c_join - c_feed
        x_wf1 = x_wf0 + room * min(.5, .12 + .11 * _flow_cols(flow_steps))
        if tls[0].get("share"):                   # the spec gives the timeline its share of the width
            x_wf1 = x_wf0 + room * (1 - tls[0]["share"])
        m0 = _mark(doc)                           # drawn now, and moved level with the axis once that is known
        wf = _steps(ctx, spec, x_wf0, x_wf1, top, k, W, "left")
        wf_marks = (m0, _mark(doc))
        x_wf1 = max(wf["right"], max(x_ for x_, _ in wf["exits"]) - 4)
        x_grp = min(x_wf1 + c_feed, x_main1 - grp_w - c_join - .25 * room)
    elif at == "above":                           # the workflow across the top, the timeline under it
        x_wf1 = W - MARGIN - 10 * k
        x_grp = MARGIN + 12 * k
    else:
        x_grp = x_wf0
    x_main0 = x_grp + grp_w + c_join if groups else x_grp
    if axl_w and x_main0 - 5 - axl_w < MARGIN:
        x_main0 = MARGIN + axl_w + 5
    y_top = y_bot = top
    gpos, blks = {}, []

    def draw_groups(gs_, blk, in_lanes):
        """The names of one block's groups: pills (or plain names) in their rows, or stacked around the axis."""
        nonlocal y_top, y_bot
        y_mid, rows = blk["mid"], blk["rows"]
        details = any(g.get("detail") for g in gs_) and not in_lanes
        name_h = pill_h if pills else fs * 1.25
        rh = name_h + (m["detail_size"] * 1.25 if details else 0) + (6 if pills else 5)
        y0 = y_mid - rh * (len(gs_) - 1) / 2
        lo = hi = None
        for i, g in enumerate(gs_):
            gx, gy = ctx.at(g["id"], x_grp, rows.get(g["id"], y_mid) if rows else y0 + i * rh)
            col = g["_color"]
            lbl = ctx.label(g["id"], g["label"])
            w = grp_w                             # one width: the names line up, and so do their connectors
            g["_w"] = w
            det = g.get("detail") if not in_lanes else ""
            bot = 0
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
                    bot = gy + pill_h / 2 + 2 + st.small_size * 1.2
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
            lo = gy - half - 2 if lo is None else min(lo, gy - half - 2)
            hi = max(hi or 0, gy + half + 2, bot)
        # the groups join the timeline (or the first step) along a bus; with rows, each row runs on
        if gs_ and rows:
            parts = [f'<path d="M{f(x_grp + g["_w"] + 2)},{f(gpos[g["id"]])} L{f(blk["row_end"])},{f(gpos[g["id"]])}" '
                     f'{doc.line_paint(st.rule, st.line * .7, "1 2")}/>' for g in gs_ if not blk.get("lanes")]
            doc.add("rows", "".join(parts))
        elif gs_:
            ex, ey = blk["entry"]
            spine = x_main0 - c_join * .5
            srcs = [(x_grp + g["_w"] + 1.5, gpos[g["id"]]) for g in gs_]
            if blk.get("axis"):
                doc.add("connectors", bus(doc, srcs, (ex, ey), spine, color=m["arrow"], w=st.line))
            else:
                doc.add("connectors", bus(doc, srcs, (ex - 3, ey), spine, color=m["arrow"], w=st.line, head="arrow"))
        return lo, hi

    y = top
    if at == "above":
        wf = _steps(ctx, spec, x_wf0, x_wf1, y, k, W, "left" if subj else "center")
        y_top, y_bot = min(y_top, wf["top"]), max(y_bot, wf["bottom"])
        if subj:                                  # the subject's name hangs under its icon, beside the first step
            n_ln = len(wrap(ctx.label("subjects", subj.get("label", "")), subj_max, fs)) + (1 if subj.get("n") else 0)
            wf["bottom"] = max(wf["bottom"], wf["entry"][1] + sbox / 2 + 3 + n_ln * fs * 1.2)
        y = wf["bottom"] + max(16 * k, fs * 2.6)
    for i, tl in enumerate(tls):
        gs_ = tgroups[i]
        lid = f'{tl.get("id") or "timeline"}-letter'
        beside = i == 0 and at != "above" and (subj or wf)     # the first timeline, right of a subject or workflow
        if tl.get("letter") and not ctx.hidden(lid):
            lw_ = lsize * .75 * len(tl["letter"]) + 3
            if beside:                            # at the top of the page, where its part begins
                letters.append((lid, tl["letter"], x_grp - lw_ - 2 if groups else x_main0 - lw_ - 4, None))
                y = max(y, lsize * 1.25 + 1)
            else:                                 # a part under another: the letter at the left on a line of its own
                letters.append((lid, tl["letter"], 2, y))
                y += lsize * 1.25 if not tl.get("title") else max(0, lsize * 1.25 - fs * 1.7)
        if tl.get("title"):                       # each timeline of several under its own title
            tid = f'{tl.get("id") or "timeline"}-title'
            lbl = ctx.label(tid, tl["title"])
            tx_, ty_ = min(x_grp, x_main0 - axl_w - 5 if axl_w else x_grp), y + fs * .6
            corner = i == 0 and y < lsize * 1.25 and _x8_letter_w(spec, lsize) > 0
            if corner:                            # the figure's letter is in the corner: the title after it,
                tx_ = max(tx_, _x8_letter_w(spec, lsize) + 2.5)                 # on the letter's own line
                ty_ = lsize * .95 - fs * .35
            # names on hooks start at the axis: a title that fits before the axis stands on their line
            inline = _x8_hooked(tl, tl["events"]) and tx_ + measure(lbl, fs, True) + 4 <= x_main0
            if inline and corner:                 # and that line is the letter's: the block starts in the top margin
                y = min(y, _x9_letter_line(tl, lsize, st.small_size))
                top = min(top, y)
            tx_, ty_ = ctx.at(tid, tx_, ty_)
            if letters and letters[-1][0] == lid and letters[-1][3] is not None:      # after its letter, on its line
                tx_, ty_ = ctx.at(tid, max(tx_, 2 + lw_ + 3), letters[-1][3] + lsize * .95 - fs * .35)
            if inline:
                y -= fs * 1.7 - max(0.0, ty_ + fs * .6 - y - st.small_size * 1.3)
            doc.add("timeline", f'<g id="{esc(tid)}" class="sc-el sc-timeline-title" data-kind="title" '
                                f'data-label="{esc(lbl)}">'
                                + doc.text(tx_, ty_, lbl, anchor="start", weight="bold", eid=f"lbl-{tid}") + '</g>')
            doc.box(tid, tx_, ty_ - fs * .6, measure(lbl, fs, True), fs * 1.2, kind="title", label=lbl)
            y += fs * 1.7
        mark, y_block = _mark(doc), y
        lead = 0                                  # in lanes, a group's detail is written at the start of its lane:
        if lanes_of[i]:                           # one width for every timeline, so that their marks line up
            lead = min(max([measure(g.get("detail", ""), st.small_size, tls[j_].get("lane_style") == "bold")
                            for j_, gs2 in enumerate(tgroups) if lanes_of[j_] for g in gs2] + [0]) + 9 * k,
                       (x_main1 - x_main0) * .45)
        z_ = float(tl.get("label_size") or 1)      # a timeline's words one size larger: its small type is
        if abs(z_ - 1) > .01:                      # raised for as long as it is drawn
            ctx.st = doc.style = dataclasses.replace(st, small_size=st.small_size * z_)
            lead *= z_
        try:
            blk = _timeline(ctx, tl, gs_, timed[i], x_main0, x_main1, y, k, ib, W, pills, lead)
        finally:
            ctx.st = doc.style = st
        lo, hi = draw_groups(gs_, blk, lanes_of[i])
        if lo is not None and lo < y_block and (i or tl.get("title")):      # names round the axis stay in their block
            _shift(doc, mark, 0, y_block - lo)
            for key in ("mid", "top", "bottom", "read_mid"):
                blk[key] += y_block - lo
            blk["entry"] = (blk["entry"][0], blk["entry"][1] + y_block - lo)
            blk["rows"] = {g_: v + y_block - lo for g_, v in blk["rows"].items()}
            blk["sample_rows"] = {r_: v + y_block - lo for r_, v in blk["sample_rows"].items()}
            for g in gs_:
                gpos[g["id"]] += y_block - lo
            lo, hi = y_block, hi + y_block - lo
        blks.append(blk)
        y_top = min([y_top, blk["top"]] + ([lo] if lo is not None else []))
        y_bot = max(y_bot, blk["bottom"], hi or 0)
        y = y_bot + fs * (1.5 if i + 1 < len(tls) and tls[i + 1].get("title") and _x8_hooked(
            tls[i + 1], tls[i + 1]["events"]) else 2.2)
    if not tls:
        before, after = bool(subj or groups), bool(listed)
        align = "center" if before == after else ("left" if before else "right")
        blk = _steps(ctx, spec, x_main0, x_main1, top, k, W, align)
        lo, hi = draw_groups(tgroups[0], blk, False)
        blks.append(blk)
        y_top = min([y_top, blk["top"]] + ([lo] if lo is not None else []))
        y_bot = max(y_bot, blk["bottom"], hi or 0)
    y_mid = (blks[0]["mid"] + blks[-1]["mid"]) / 2
    # where the timelines (or the first step) are entered: the groups' names, or the start of each axis
    targets = [(x_grp - 1.5, gy) for gy in gpos.values()] if gpos else [b["entry"] for b in blks]
    t_mid = (min(y_ for _, y_ in targets) + max(y_ for _, y_ in targets)) / 2
    acol = m["arrow"]
    if at == "left":                              # the workflow beside the timeline, its output level with the axis
        ends = wf["exits"]
        dy = t_mid - (min(y_ for _, y_ in ends) + max(y_ for _, y_ in ends)) / 2
        _shift(doc, wf_marks[0], 0, dy, until=wf_marks[1])
        for key in ("mid", "top", "bottom", "read_mid"):
            wf[key] += dy
        wf["entry"] = (wf["entry"][0], wf["entry"][1] + dy)
        wf["exits"] = ends = [(x_, y_ + dy) for x_, y_ in ends]
        y_top, y_bot = min(y_top, wf["top"]), max(y_bot, wf["bottom"])
        x_e = max(x_ for x_, _ in ends)
        spine = x_e + (min(x_ for x_, _ in targets) - x_e) * .5
        doc.add("connectors", f'<g id="workflow-out" class="sc-el sc-flow sc-feed" data-kind="flow">'
                              f'{_join(doc, [(x_e, y_) for _, y_ in ends], targets, spine, acol, st.line)}</g>')
    elif at == "above":                           # down the left side and into the axis (or the groups)
        ends = wf["exits"]
        ex_, ey_ = max(x_ for x_, _ in ends), sum(y_ for _, y_ in ends) / len(ends)
        out = ""
        if len(ends) > 1:
            out += bus(doc, list(ends), (ex_ + 5 * k, ey_), ex_ + 2.5 * k, color=acol, w=st.line)
            ex_ += 5 * k
        xr, xl = min(ex_ + 5 * k, W - MARGIN / 2), min(x_ for x_, _ in targets) - 7 * k
        yg = wf["bottom"] + max(16 * k, fs * 2.6) * .45
        far = max(y_ for _, y_ in targets)
        for j, (tx_, ty_) in enumerate(sorted(targets, key=lambda p: -p[1])):
            pts = [(ex_, ey_), (xr, ey_), (xr, yg), (xl, yg), (xl, far), (tx_ - 3, far)] if not j else \
                [(xl, ty_), (tx_ - 3, ty_)]
            out += _arrow_path(doc, pts, acol, st.line)
        doc.add("connectors", f'<g id="workflow-out" class="sc-el sc-flow sc-feed" data-kind="flow">{out}</g>')

    # the subjects: an icon (or a chain of named parts), split into the groups along a bracket -------
    if subj:
        first = wf if wf else blks[0]
        sy0 = first["entry"][1] if wf or not gpos else (min(gpos.values()) + max(gpos.values())) / 2
        if not wf and not gpos and len(blks) > 1:
            sy0 = t_mid
        sx, sy = ctx.at("subjects", x_subj + subj_w / 2, sy0)
        s_out = sy
        if chain:                                 # as tall as the figure allows, centred on it
            sx, sy = ctx.at("subjects", x_subj + subj_w / 2, (y_top + y_bot) / 2)
            body, c_top, c_bot, _ = _chain(ctx, subj, sx - subj_w / 2, sy, .9 * (y_bot - y_top), k)
            gw, gh = subj_w, c_bot - c_top
            bx_, tx = sx - subj_w / 2, sx + subj_w / 2 + 2
            s_out = max(c_top, min(c_bot, sy0))
        else:
            gw, gh = fit_glyph(subj["glyph"], sbox)
            body = _icon(ctx, subj["glyph"], sx, sy, gw, gh, color=_own(ctx, dict(subj, id="subjects")),
                         pose=subj.get("pose"))
            bx_, tx = sx - gw / 2, sx + gw / 2 + 3
        ly = sy + gh / 2 + 3
        if subj.get("label"):
            lab = ctx.label("subjects", subj["label"])
            body += doc.text(sx, ly, lab, max_w=subj_max, eid="lbl-subjects", baseline="top",
                             weight="bold" if chain and gbold else None)
            ly += fs * 1.18 * len(wrap(lab, subj_max, fs)) + 1
        if subj.get("n"):
            body += _n_italic(doc.text(sx, ly, subj["n"], size=m["detail_size"], color=m["detail"], baseline="top"),
                              subj["n"])
            ly += m["detail_size"] * 1.25
        doc.add("subjects", f'<g id="subjects" class="sc-el sc-subjects{" sc-chain" if chain else ""}" '
                            f'data-kind="subjects" data-glyph="{"" if chain else subj["glyph"]}">{body}</g>')
        doc.box("subjects", bx_, sy - gh / 2, gw, gh, kind="subjects", label=subj.get("label", ""))
        y_top = min(y_top, sy - gh / 2 - 3)
        y_bot = max(y_bot, ly + 3)
        if subj.get("arrow") is False:           # a part of its own (the construct beside the protocol): no arrow
            pass
        elif wf or (not gpos and len(blks) == 1):
            ex, ey = first["entry"]
            if abs(ey - s_out) > 1:               # moved by hand, or a branching workflow: a right-angled run
                pts = [(tx, s_out), ((tx + ex) / 2, s_out), ((tx + ex) / 2, ey), (ex - 3, ey)]
            else:
                pts = [(tx, s_out), (ex - 3, s_out)]
            doc.add("connectors", f'<path d="{poly_path(pts)}" {doc.line_paint(acol, st.line)} '
                                  f'marker-end="{doc.marker("arrow", acol)}"/>')
        elif len(targets) > 1:
            spine = x_grp - c_split * .45
            dsts = [(x_ - (0 if gpos else 1.5), y_) for x_, y_ in targets]
            doc.add("connectors", bus(doc, (tx, s_out), dsts, spine, color=acol, w=st.line))
        else:
            gy = targets[0][1]
            pts = [(tx, s_out), (x_grp - c_split * .45, s_out), (x_grp - c_split * .45, gy), (x_grp - 2, gy)]
            doc.add("connectors", f'<path d="{poly_path(pts)}" {doc.line_paint(acol, st.line)} '
                                  f'marker-end="{doc.marker("arrow", acol)}"/>')

    # readouts: timed ones are the sampling rows (their names at the row's end), the rest a bracketed list ---
    if reads:
        rx = x_main1 + c_read
        cells = []
        for i, rs in enumerate(timed):
            for r in rs:
                cells.append((r, blks[i]["sample_rows"][r["id"]]))
        if listed:
            gap = 4
            hs = [max(fit_glyph(r["glyph"], ib * ctx.scale(r["id"]))[1] if ctx.scale(r["id"]) > 1 else ib,
                      fs * 1.5 * len(wrap(ctx.label(r["id"], r["label"]), read_w - ib - 8, fs))) + gap
                  for r in listed]
            total = sum(hs)
            cy = (blks[0]["read_mid"] + blks[-1]["read_mid"]) / 2 - total / 2
            ys = []
            for r, h in zip(listed, hs):
                ys.append(cy + h / 2)
                cy += h
            if len(listed) > 1:
                doc.add("connectors", bracket(doc, rx - 4 * k, ys[0], ys[-1], tick=3 * k, color=m["arrow"], w=st.line))
            if blks[0].get("exit") and not tls:   # a workflow's last step points at what is measured
                ex_, ey_ = blks[0]["exit"]
                doc.add("connectors", f'<path d="M{f(ex_)},{f(ey_)} L{f(rx - 7 * k)},{f(ey_)}" '
                                      f'{doc.line_paint(m["arrow"], st.line)} '
                                      f'marker-end="{doc.marker("arrow", m["arrow"])}"/>')
            for r, y in zip(listed, ys):
                cells.append((r, y))
            y_top = min(y_top, ys[0] - hs[0] / 2)
            y_bot = max(y_bot, ys[-1] + hs[-1] / 2)
        for r, y in cells:
            lbl = ctx.label(r["id"], r["label"])
            gw, gh = fit_glyph(r["glyph"], ib * ctx.scale(r["id"]))
            iw = max(ib, gw)                      # a readout drawn large ("size") keeps its words clear of it
            px, py = ctx.at(r["id"], rx + iw / 2, y)
            body = _icon(ctx, r["glyph"], px, py, gw, gh, color=_own(ctx, r), pose=r.get("pose"))
            ds = m["detail_size"]
            body += doc.text(px + iw / 2 + 4, py - (ds * .58 if r.get("detail") else 0), lbl, anchor="start",
                             max_w=read_w - iw - 8, eid=f"lbl-{r['id']}")
            if r.get("detail"):
                body += _n_italic(doc.text(px + iw / 2 + 4, py + fs * .2 + ds * .58, r["detail"], size=ds,
                                           anchor="start", color=m["detail"]), r["detail"])
            doc.add("readouts", f'<g id="{esc(r["id"])}" class="sc-el sc-readout" data-kind="readout" '
                                f'data-glyph="{r["glyph"]}" data-label="{esc(lbl)}">{body}</g>')
            doc.box(r["id"], px - ib / 2, py - ib / 2, read_w, ib, kind="readout", label=lbl)
    del y_mid
    doc.h = y_bot + MARGIN
    shift = 0.0
    if y_top < top:     # something rose above the top margin: move everything down
        shift = top - y_top
        for key, _, items in doc.layers:
            items[:] = [f'<g transform="translate(0 {f(shift)})">{"".join(items)}</g>'] if items else items
        for b in doc.boxes.values():
            b["y"] = round(b["y"] + shift, 2)
        doc.texts = [(t[0], t[1], t[2] + shift, *t[3:]) for t in doc.texts]
        doc.h += shift
    for lid, L, lx, ly in letters:                # the parts' own letters: bold, at the top left of their part
        lx, ly = ctx.at(lid, lx, 0 if ly is None else ly + shift)
        body = doc.text(lx, ly + lsize * .95, L, size=lsize, anchor="start", weight="bold", baseline="alphabetic",
                        eid=f"{lid}-text")
        doc.add("labels", f'<g id="{esc(lid)}" class="sc-el sc-letter" data-kind="letter">{body}</g>')
        doc.box(lid, lx, ly, lsize * .75 * len(L) + 3, lsize * 1.25, kind="letter", label=L)


# ------------------------------------------------------------------ the timeline
def _scale(ts, x0, x1, pad0=None, pad1=None, wts=None):
    """Times to x: linear, or in order (equal steps) when the gaps differ more than five-fold. Returns
    (sc, mode, breaks): breaks are the x of gaps drawn shorter than they are (an axis break goes there).
    pad0 and pad1 are the room kept before the first time and after the last (5 % of the axis each when not
    given). wts: {(a, b): the step from a to b as a share of an ordinary step} for the times drawn in order (a
    series of doses stands close together)."""
    if len(ts) == 1:
        return (lambda t: (x0 + x1) / 2), "linear", []
    gaps = [b - a for a, b in zip(ts, ts[1:])]
    pad0 = (x1 - x0) * .05 if pad0 is None else pad0
    pad1 = (x1 - x0) * .05 if pad1 is None else pad1
    a0, span = x0 + pad0, x1 - x0 - pad0 - pad1
    if max(gaps) > 5 * min(gaps):
        idx, n = {ts[0]: 0.0}, 0.0
        for a, b in zip(ts, ts[1:]):
            n += (wts or {}).get((a, b), 1.0)
            idx[b] = n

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


BOX_NAMED = {"pink": "#E8799A", "rose": "#E8799A", "red": "#D9434E", "magenta": "#C9408F", "lilac": "#A98BD0"}


def _box_paint(st, col, own=False):
    """A timeline box: a pale fill, outlined in a darker tone of it at one and a half times the axis weight.
    own: the box gave its colour as a hex value (or a name the styles do not keep): the outline is that colour
    as given; a pale one is the fill as given, outlined in a darker tone of it."""
    if st.fill == "none":
        return st.bg, st.ink, st.line * 1.1 * 1.5
    if own and S.luminance(col) > .6:
        return col, S.darker(col, .38), st.line * 1.1 * 1.5
    if own:
        return S.mix(col, st.bg, .8), col, st.line * 1.1 * 1.5
    return S.mix(col, st.bg, .8), S.darker(S.mix(col, st.bg, .12), .12), st.line * 1.1 * 1.5


def _period_bar(ctx, e, a, b, y, col, lbl, k, x_limit, where=None, lines=None, boxed=False, h=None, own=False):
    """A period: a rounded bar from a to b centred on y, its label inside when it fits, else after it (before
    it when there is no room after). where: "in" | "after" | "before" when the caller has already chosen.
    boxed: drawn as the boxes of a boxed timeline are."""
    doc, st = ctx.doc, ctx.st
    h = h or (st.font_size * 1.45 if not lines else len(lines) * st.small_size * 1.2 + 5)
    fill = S.mix(col, st.bg, .62) if st.fill != "none" else st.bg
    edge = S.darker(col, .12) if st.fill != "none" else st.ink
    sw, rx = max(st.stroke, .5), min(h / 2, 3 * k)
    if boxed:
        (fill, edge, sw), rx = _box_paint(st, col, own), min(st.radius, 3 * k)
    lbl = "\n".join(lines) if lines else lbl
    out = [f'<rect x="{f(a)}" y="{f(y - h / 2)}" width="{f(max(b - a, 2))}" height="{f(h)}" rx="{f(rx)}" '
           f'fill="{fill}" stroke="{edge}" stroke-width="{f(sw)}"/>']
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


def _box_rows(items, lo, hi, rewrap, gap=1.0):
    """Rows for the boxes on one side of an axis. A period (kind "bar") keeps its place from its start tick to
    its end tick; a point event's box is centred on its tick and gives way sideways only as far as it must, so
    neighbours sit butted in ONE row. A second row is used only where two overlap in time (or where the words
    cannot be set narrow enough to fit). Sets lane, cx, l, r on the items; returns the number of rows."""
    def clash(p, q):
        if p["kind"] == "box" and q["kind"] == "box":
            return p["t0"] == q["t0"]
        if p["kind"] == "bar" and q["kind"] == "bar":          # a bar: its period, plus any label beside it
            return p["l"] < q["r"] - .5 and q["l"] < p["r"] - .5
        bar, box = (p, q) if p["kind"] == "bar" else (q, p)
        return bar["l"] - 1 <= box["tx"] <= bar["r"] + 1

    rows, base, todo = [], 0, sorted(items, key=lambda it: (it["t0"], it["t1"]))
    while todo:
        rows = []
        for it in todo:
            li = next((i for i, row in enumerate(rows) if not any(clash(it, o) for o in row)), None)
            if li is None:
                rows.append([])
                li = len(rows) - 1
            rows[li].append(it)
            it["lane"] = base + li
        over = []
        for row in rows:
            bars = sorted([o for o in row if o["kind"] == "bar"], key=lambda o: o["l"])
            edges = [lo] + [x for o in bars for x in (o["l"], o["r"])] + [hi]
            for s0, s1 in zip(edges[::2], edges[1::2]):
                pts = [o for o in row if o["kind"] == "box" and s0 <= o["tx"] <= s1]
                while pts and sum(o["w"] + gap for o in pts) - gap > s1 - s0:
                    wide = max(pts, key=lambda o: o["w"])
                    if rewrap(wide, (wide.get("bw", wide["w"]) - 8) * .85):
                        continue
                    if wide.get("_alone") or (len(pts) == 1 and not bars):
                        break                      # nothing more can be done: it stays where it is
                    wide["_alone"] = True          # cannot be set narrower: it goes to a further row
                    over.append(pts.pop(pts.index(wide)))
                gap_ = _e7_clear_boxes(pts, rewrap, gap, s1 - s0)
                cs = pack_1d([o["tx"] for o in pts], [o["w"] for o in pts], gap_, s0, s1)
                for o, c in zip(pts, cs):
                    o["cx"], o["l"], o["r"] = c, c - o["w"] / 2, c + o["w"] / 2
        base += len(rows)
        todo = sorted(over, key=lambda it: it["t0"])
    return base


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
    page0, page1 = MARGIN, W - MARGIN             # no label may leave the page
    # names at the axis on small hooked arrows ("event_style": "hook"), the times over the axis ("times": "above")
    chev_ = (tl.get("axis") or {}).get("style") == "chevrons" and len(ts) > 1
    hk_evs = [e for e in events if e["kind"] == "point" and not e.get("groups") and e.get("side") != "below"]
    hooked = _x8_hooked(tl, events) and len(ts) > 1
    times_up = tl.get("times") == "above" and not boxed and not chev_ and (hooked or not hk_evs)
    if tl.get("times") == "above" and not times_up:
        _note(doc, 'timeline: "times": "above" needs "event_style": "hook" (or no event over the axis); '
                   "the times are written under the axis")
    pad1_plain = pad1
    if hooked and hk_evs and hk_evs[-1]["t"] == ts[-1]:       # the last name hangs past the end of the axis
        last = " / ".join(ctx.label(e["id"], e["label"]) for e in hk_evs if e["t"] == ts[-1])
        pad1 = max(pad1, min(span * .3, measure(last, small, True) + 6.5 * k + 2 - (page1 - x1)))
    box_lim = max(36 * k, min(58 * k, span * .16))             # where a box's words wrap
    ibx = max(ib, .045 * W) if boxed else ib      # an icon over a box: 3-5 % of the figure's width
    box_hi = page1 if x1 > page1 - 6 * k else x1 + 2 * k       # beside a column of readouts, boxes stop at the axis
    if boxed:                                     # a box centred on the first or the last tick needs room there
        for t_, first in ((ts[0], True), (ts[-1], False)):
            hw = max([max([measure(ln, small) for ln in _x8_wrap(ctx.label(e["id"], e["label"]), box_lim, small)] + [0])
                      for e in events if e["kind"] == "point" and not e.get("groups") and e["t"] == t_] + [0]) / 2 + 5
            if first:
                pad0 = max(pad0, min(hw - 2, span * .14) + lead)
            else:
                pad1 = max(pad1, min(hw - (box_hi - x1) + 1, span * .14))
    # a series of marks in the groups' rows (weekly doses) stands close together, as the journals draw it: the
    # steps between its times are short, and the long gaps around it take the rest of the axis
    mz = float(tl.get("mark_size") or 1)          # the marks in the groups' rows at a size of the spec's own
    wts, mk = None, _mark_size(ctx, events, tl.get("marks") == "tall", mz)
    g_at = {e["t"] for e in events if e.get("groups") and e["kind"] == "point"}
    named = {e["t"] for e in events if e["kind"] == "point" and not e.get("groups") and (e["label"] or e["glyph"])}
    pairs = list(zip(ts, ts[1:]))
    if len(ts) > 3:
        gmin = min(b - a for a, b in pairs)
        close = [(a, b) for a, b in pairs if a in g_at and b in g_at and b - a <= 1.5 * gmin
                 and not (a in named and b in named)]
        many = max([len([e for e in events if e.get("groups") and e["kind"] == "point" and e["t"] == t
                         and g["id"] in e["groups"]]) for t in g_at for g in groups] + [1])
        need = max([measure(tick_text[t], small) + 3 for g_ in close for t in g_]
                   + [(mk["base"] if mk else 6.2 * k * mz) * (1 + .3 * (many - 1)) + 1.5])
        if tl.get("pack") and len(close) >= 3 and len(close) < len(pairs):
            # packed: the marks of the series stand edge to edge (a step is one mark wide, or one tick label)
            need = max([measure(tick_text[t], small) + 2 for g_ in close for t in g_]
                       + [(mk["base"] if mk else 6.2 * k * mz) * (1 + .3 * (many - 1)) + .3])
            rest = span - pad0 - pad1 - need * len(close)
            w_ = need * (len(pairs) - len(close)) / rest if rest > need else 1.0
            wts = {g_: max(.03, min(1.0, w_)) for g_ in close}
        elif len(close) >= 3 and len(close) < len(pairs):
            for w_ in (.3, .4, .5, .62, .76, .9):
                if (span - pad0 - pad1) * w_ / (len(pairs) - len(close) + w_ * len(close)) >= need:
                    wts = {g_: w_ for g_ in close}
                    break
    sc, _mode, breaks = _scale(ts, x0, x1, pad0, pad1, wts)
    if lead and len(ts) > 2:
        # only the times at which a group has something drawn must clear the words at the start of the lanes:
        # earlier times (an infection, a start of treatment for all) spread over those words
        tg = min([e["t"] for e in events if e.get("groups")] + [ts[-1]])
        j = ts.index(tg) if tg in ts else 0
        sc0, mode0, breaks0 = _scale(ts, x0, x1, pad0 - lead, pad1, wts)
        if j and mode0 == "ordinal" and sc0(tg) < x0 + lead + (mk["base"] / 2 if mk else 0):
            a_pre, a_post = x0 + pad0 - lead, x0 + lead + 5 * k + (mk["base"] / 2 if mk else 0)
            post = ts[j:]
            cum = [0.0]
            for a, b in zip(post, post[1:]):
                cum.append(cum[-1] + (wts or {}).get((a, b), 1.0))
            xs_ = {t: a_pre + (x0 + lead - 6 * k - a_pre) * i / j for i, t in enumerate(ts[:j])}
            xs_.update({t: a_post + (x1 - pad1 - a_post) * c_ / max(cum[-1], 1e-6) for t, c_ in zip(post, cum)})
            n_c = len([1 for p_ in zip(post, post[1:]) if p_ in (wts or {})])
            if tl.get("pack") and wts and 0 < n_c < len(post) - 1:      # packed: a step of the series is one mark
                other = (x1 - pad1 - a_post - need * n_c) / (len(post) - 1 - n_c)
                if other > need:
                    xp = a_post
                    for a, b in zip(post, post[1:]):
                        xp += need if (a, b) in wts else other
                        xs_[b] = xp

            def sc(t, xs_=xs_):
                if t in xs_:
                    return xs_[t]
                for a, b in zip(ts, ts[1:]):
                    if a <= t <= b:
                        return xs_[a] + (xs_[b] - xs_[a]) * (t - a) / (b - a)
                return x0 if t < ts[0] else x1
            gaps = [b - a for a, b in zip(ts, ts[1:])]
            med = sorted(gaps)[len(gaps) // 2]
            breaks = [(sc(a) + sc(b)) / 2 for a, b in zip(ts, ts[1:]) if b - a > 2.5 * med]
        elif sc0(tg) >= x0 + lead:
            sc, breaks = sc0, breaks0
    if tl.get("axis_share") and not chev_:         # times the spec sets at a share of the axis
        sc, breaks = _x9_pinned(ts, sc, breaks, tl["axis_share"], x0, x1, set(wts or ()))
    if len(ts) > 3 and close and min(sc(b) - sc(a) for a, b in close) < need - 1:
        doc.tight = "a timeline's group rows"      # (render then steps an enlarged figure down)
        if getattr(doc, "scale", 1) <= 1.001:
            _note(doc, "timeline: the marks of a series stand closer than they are wide on this page; a wider "
                       "size.preset, a lower size.scale or shorter lane details give them room")
    marks = tl.get("breaks")
    if marks is False:
        breaks = []
    for bt in marks or []:                        # a break asked for: after the tick at (or just before) that time
        a_ = max([t for t in ts if t <= bt], default=None)
        b_ = min([t for t in ts if t > (bt if a_ is None else a_)], default=None)
        if a_ is not None and b_ is not None:
            bx = (sc(a_) + sc(b_)) / 2
            if all(abs(bx - x) > 2 for x in breaks):
                breaks.append(bx)
    x_end = x1
    if hooked and pad1 > pad1_plain:              # the axis (and the lanes) end just after the last time
        x_end = min(x1, sc(ts[-1]) + pad1_plain)
    axis_id = f'{tl["id"]}-axis' if tl.get("id") else "timeline-axis"
    line_h = fs * 1.2
    y = top
    # the axis as a row of chevrons, one for each time with its name inside ("axis": {"style": "chevrons"}): a
    # time is then a cell of the row, and a phase runs from the start of its first cell to the start of its end's
    chev = (tl.get("axis") or {}).get("style") == "chevrons" and len(ts) > 1
    ch_h = max(small * 1.9, fs * 1.6) if chev else 0.0
    ax_up = ch_h / 2                               # how far the axis reaches over and under its centre line
    cells = [x0] + [(sc(a) + sc(b)) / 2 for a, b in zip(ts, ts[1:])] + [x_end]

    def edge(t):
        """Where a phase starts or ends: the tick, or (chevrons) the start of that time's cell."""
        if not chev:
            return sc(t)
        if t >= ts[-1]:
            return x_end
        return cells[max(0, len([1 for t_ in ts if t_ <= t]) - 1)] if t >= ts[0] else x0

    points = [e for e in events if e["kind"] == "point" and not e.get("groups")]
    gen = [e for e in events if e["kind"] == "period" and not e.get("groups")]
    bar_h = fs * 1.45

    grown = [e["id"] for e in events if e["kind"] == "point" and e.get("glyph") and not e.get("groups")]
    grow = float(tl.get("grow") or 0)

    def esize(e):
        """How large an event's icon is drawn: its own "size" times any hand scaling; in a timeline that grows
        ("grow"), the icons rise from 1 at the first to that size at the last."""
        own = e.get("size")
        if not own and grow and e["id"] in grown and len(grown) > 1:
            own = 1 + (grow - 1) * grown.index(e["id"]) / (len(grown) - 1)
        return float(own or 1) * ctx.scale(e["id"])

    # what goes in lanes beside the axis: periods (under it unless told otherwise) and, when events are drawn
    # as boxes, the point events, alternately above and below
    above, below = [], []
    for e in gen:
        a, b = edge(e["t"]), edge(e["t_end"])      # (on an axis of chevrons: from cell to cell)
        lbl = ctx.label(e["id"], e["label"])
        if e.get("glyph") and not boxed:           # a device over its span: icon, name, and a bracket on the span
            want = fit_glyph(e["glyph"], ib * 1.5 * esize(e))
            lines = wrap(lbl, max(b - a, 70 * k), small) if lbl else []
            it = {"e": e, "kind": "device", "a": a, "b": b, "lbl": lbl, "lines": lines, "want": want,
                  "fit": max(b - a - 2, ib),
                  "lw": max([measure(ln, small, not m["plain"]) for ln in lines] + [0]),
                  "t0": e["t"], "t1": e["t_end"]}
            (below if e.get("side") == "below" else above).append(it)
            continue
        where = _period_label_at(st, a, b, lbl, page1)
        lw = measure(lbl, small)
        lim_ = max([b - a - 6, 10] + [measure(w_, small) + .5 for w_ in lbl.split()])    # (no word is cut)
        lines = _x8_wrap(lbl, lim_, small) if boxed and where != "in" else []
        if 1 < len(lines) <= 5 and all(measure(ln, small) < b - a - 5 for ln in lines):
            where = "in"                           # with boxes, a label too long for its bar wraps inside it
        elif lines and len(lines) <= 5 and max(measure(ln, small) for ln in lines) + 7 <= (b - a) * 2.2:
            grow = (max(measure(ln, small) for ln in lines) + 7 - (b - a)) / 2
            a, b, where = a - grow, b + grow, "in"     # a word a little wider than the bar: the box reaches out
        else:
            lines = []
        it = {"e": e, "kind": "bar", "a": a, "b": b, "where": where, "lbl": lbl, "lines": lines,
              "h": len(lines) * small * 1.2 + 5 if lines else bar_h, "t0": e["t"], "t1": e["t_end"],
              "l": a - (lw + 4 if where == "before" else 0), "r": b + (lw + 4 if where == "after" else 0)}
        (above if e.get("side") == "above" else below).append(it)

    for side in (above, below):                   # a device may be wider than its period where there is room
        _x8_devices([it for it in side if it["kind"] == "device"], page0, page1, small, k,
                    lone=all(it["kind"] == "device" for it in side))

    def rewrap(it, lim):
        """Set a box's words within lim; False when a word is longer than that."""
        if any(measure(w_, small) > lim for w_ in it["lbl"].split()) and it.get("lines"):
            return False
        it["lines"] = _x8_wrap(it["lbl"], lim, small) if it["lbl"] else []
        gw, gh = fit_glyph(it["e"]["glyph"], it["isz"]) if it["e"].get("glyph") else (0, 0)
        it["w"] = max([measure(ln, small) for ln in it["lines"]] + [6 if not gw else 0]) + 8 if it["lines"] else gw
        it["bh"] = len(it["lines"]) * small * 1.2 + 5 if it["lines"] else 0
        it["bw"] = it["w"]                        # the box alone
        if it.get("beside") and it["lines"]:      # its drawing beside the box: one thing, as wide as both
            it["w"] += gw + 2
            it["icon"] = max(0.0, gh - it["bh"])
        it["h"] = it["bh"] + it["icon"]
        return True
    if boxed:
        auto = 0
        for e in points:
            side = e.get("side")
            if side not in ("above", "below"):
                side = "above" if auto % 2 == 0 else "below"
                auto += 1
            tx = sc(e["t"])
            isz = ibx * esize(e)
            it = {"e": e, "kind": "box", "tx": tx, "cx": tx, "lbl": ctx.label(e["id"], e["label"]), "isz": isz,
                  "icon": (isz + 2) if e.get("glyph") else 0, "t0": e["t"], "t1": e["t"],
                  "beside": e.get("icon_side") if e.get("glyph") and e.get("label") else None}
            rewrap(it, box_lim)
            it["l"], it["r"] = tx - it["w"] / 2, tx + it["w"] / 2
            (above if side == "above" else below).append(it)
        n_above, n_below = _box_rows(above, x0 - 3, box_hi, rewrap), _box_rows(below, x0 - 3, box_hi, rewrap)
        for side in (above, below):               # one height for the boxes and bars that share a row
            for li in {it["lane"] for it in side}:
                row = [it for it in side if it["lane"] == li]
                bh = max([it["bh"] for it in row if it["kind"] == "box"]
                         + [it["h"] for it in row if it["kind"] == "bar"])
                for it in row:
                    if it["kind"] == "bar":
                        it["h"] = bh
                    elif it["bh"] and it.get("beside"):
                        it["bh"] = bh
                        it["icon"] = max(0.0, fit_glyph(it["e"]["glyph"], it["isz"])[1] - bh)
                        it["h"] = bh + it["icon"]
                    elif it["bh"]:
                        it["h"], it["bh"] = it["h"] + bh - it["bh"], bh
    else:
        for side in (above, below):
            side.sort(key=lambda it: (it["l"], it["r"]))
        n_above, n_below = _lanes_x(above), _lanes_x(below)
    h_above = [max(it["h"] for it in above if it["lane"] == i) + 4 for i in range(n_above)]
    h_below = [max(it["h"] for it in below if it["lane"] == i) + 4 for i in range(n_below)]
    above_base = 0.0                              # the bottom of the lanes over the axis
    if not boxed:                                 # periods asked above: at the top, over the phases and the events
        y += sum(h_above)
        above_base = y

    # a band of chevrons over the timeline: the phases of a protocol, each from its t to its t_end. A label
    # too long for its chevron is set smaller (to FLOOR of its size); when that is not enough it goes over the
    # chevron, or under it when the place over it is taken: it is never clipped
    ph_tone = {}                                  # phase id -> its colour (the chevrons of an axis take it)
    for i, p in enumerate(phases):
        tone = .62 - .5 * i / max(1, len(phases) - 1)
        ph_tone[p["id"]] = S.resolve_color(p["color"], st, "accent_2") if p.get("color") else \
            (S.mix(st.color("accent_2"), st.bg, tone) if st.fill != "none" else st.bg)
    if phases and tl.get("phase_style") == "rule":
        # the phases as names over a thin rule with a tick where one ends and the next begins
        y += small * 1.45
        parts, tk = [], 2.6 * k
        for i, p in enumerate(phases):
            a, b = edge(p["t"]), edge(p["t_end"])
            lbl = ctx.label(p["id"], p["label"])
            col = S.darker(ph_tone[p["id"]], .25) if st.fill != "none" and not m["plain"] else st.ink
            body = (f'<path d="M{f(a)},{f(y + tk)} L{f(a)},{f(y)} L{f(b)},{f(y)} L{f(b)},{f(y + tk)}" '
                    f'{doc.line_paint(col, max(st.line, .6))}/>')
            if lbl:
                lw = measure(lbl, small, not m["plain"])
                size = small * max(FLOOR, min(1.0, (b - a - 2) / max(lw, 1)))
                body += doc.text((a + b) / 2, y - small * .7, lbl, size=size, weight=None if m["plain"] else "bold",
                                 color=col, eid=f"lbl-{p['id']}")
            parts.append(f'<g id="{esc(p["id"])}" class="sc-el sc-phase sc-phase-rule" data-kind="phase" '
                         f'data-label="{esc(lbl)}" data-label-at="over">{body}</g>')
            doc.box(p["id"], a, y - small * 1.4, b - a, small * 1.4 + tk, kind="phase", label=lbl)
        doc.add("timeline", "".join(parts))
        y += tk + 2
    elif phases:
        ph_h, d = fs * 1.9, fs * .62
        base = st.color("accent_2")
        geo, taken = [], {"over": [], "under": []}
        for i, p in enumerate(phases):
            a, b = edge(p["t"]), edge(p["t_end"])
            br = b - (d if i == len(phases) - 1 else 1.2)
            lbl = ctx.label(p["id"], p["label"])
            bold = not m["plain"]
            x_in, room = (a + (d if i else 0) + br + d * .5) / 2, br + d * .5 - a - (d if i else 0) - 3
            lw = measure(lbl, small, bold)
            where, size, lx = "in", small, x_in
            if lbl and lw > room:
                if lw * max(FLOOR, min(1.0, 5.05 / (small * getattr(doc, "scale", 1)))) <= room:
                    size = small * room / lw
                else:
                    lx = min(max((a + b) / 2, page0 + lw / 2), page1 - lw / 2)
                    where = next((w_ for w_ in ("over", "under")
                                  if all(abs(lx - x_) >= (lw + w2) / 2 + 3 for x_, w2 in taken[w_])), "over")
                    taken[where].append((lx, lw))
            geo.append((p, a, b, br, lbl, where, size, lx, bold))
        if taken["over"]:
            y += small * 1.35
        parts = []
        for i, (p, a, b, br, lbl, where, size, lx, bold) in enumerate(geo):
            tone = .62 - .5 * i / max(1, len(phases) - 1)
            col = S.resolve_color(p["color"], st, "accent_2") if p.get("color") else \
                (S.mix(base, st.bg, tone) if st.fill != "none" else st.bg)
            pts = [(a, y), (br, y), (br + d, y + ph_h / 2), (br, y + ph_h), (a, y + ph_h)]
            if i:
                pts.append((a + d, y + ph_h / 2))
            edge = f' stroke="{st.ink}" stroke-width="{f(max(st.stroke, .5))}"' if st.fill == "none" else ""
            body = f'<path d="M{" L".join(f"{f(px)},{f(py)}" for px, py in pts)} Z" fill="{col}"{edge}/>'
            if lbl:
                ly = y + ph_h / 2 if where == "in" else (y - small * .7 if where == "over" else y + ph_h + small * .75)
                body += doc.text(lx, ly, lbl, size=size, weight="bold" if bold else None,
                                 color=S.text_on(col, st) if where == "in" else st.ink, eid=f"lbl-{p['id']}")
            parts.append(f'<g id="{esc(p["id"])}" class="sc-el sc-phase" data-kind="phase" '
                         f'data-label="{esc(lbl)}" data-label-at="{where}">{body}</g>')
            doc.box(p["id"], a, y, b - a, ph_h, kind="phase", label=lbl)
        doc.add("timeline", "".join(parts))
        y += ph_h + 5 + (small * 1.3 if taken["under"] else 0)

    # point events as arrows onto the axis (not boxes): their icons next to the axis (over it, or under the times
    # for an event asked "below"), their labels beyond the icons, in levels where they would touch
    def stack(evs, nudge=False):
        merged = {}
        for e in evs:
            merged.setdefault(e["t"], []).append(e)
        spots = sorted(merged.items())
        xs = [sc(t) for t, _ in spots]

        def labels_at(whole):
            res = []
            for i, (t, es) in enumerate(spots):
                room = min([abs(xs[i] - xs[j]) for j in (i - 1, i + 1) if 0 <= j < len(xs)] + [140 * k]) - 6
                room = 1e6 if whole else max(44 * k, min(118 * k, room))
                lines = []
                for e in es:
                    if ctx.label(e["id"], e["label"]):
                        lines += wrap(ctx.label(e["id"], e["label"]), room, fs)
                w = max([measure(l, fs) for l in lines] + [0])
                lx = min(max(xs[i], page0 + w / 2), page1 - w / 2)  # a label over the last tick stays on the page
                res.append({"x": xs[i], "lx": lx, "lines": lines, "w": w, "es": es, "t": t})
            return res
        # every label on one line when they then stand clear of each other in one row; else wrapped to their ticks
        labs = labels_at(True)
        if any(abs(p["lx"] - q["lx"]) < (p["w"] + q["w"]) / 2 + 5 for p, q in zip(labs, labs[1:])) \
                or any(abs(L["lx"] - L["x"]) > L["w"] * .35 for L in labs):
            labs = labels_at(False)
        placed = []
        for L in labs:                            # greedy levels: level 0 sits on the icons
            lv = 0
            while L["lines"] and any(p["lv"] == lv and abs(p["lx"] - L["lx"]) < (p["w"] + L["w"]) / 2 + 3
                                     for p in placed):
                lv += 1
            L["lv"] = lv
            if L["lines"]:
                placed.append(L)
        # the icons: each at its own size ("size"), all made smaller together when neighbours would touch
        for L in labs:
            L["icons"] = [(e,) + _e7_tall(fit_glyph(e["glyph"], ib * esize(e)), e) for e in L["es"] if e.get("glyph")]
            L["iw"] = sum(w for _, w, _ in L["icons"]) + 2 * max(0, len(L["icons"]) - 1)
        for L in labs:                            # only the neighbours that would touch give way, each in proportion:
            L["q"] = 1.0                          # the others keep the size asked for; the row is as tall as they are
            L["ix"] = L["x"]
        if nudge:                                 # (drawings hung under the times first step a little apart)
            _e7_nudge(labs, page0, page1)
        for p, n in zip(labs, labs[1:]) if not nudge else ():
            if p["iw"] + n["iw"] > 0:
                q = 2 * (abs(p["ix"] - n["ix"]) - 1.5) / (p["iw"] * p["q"] + n["iw"] * n["q"])
                if q < 1:
                    p["q"], n["q"] = max(p["q"] * q, .3), max(n["q"] * q, .3)
        for L in labs:
            L["icons"] = [(g, w * L["q"], h * L["q"]) for g, w, h in L["icons"]]
            L["iw"], L["ih"] = L["iw"] * L["q"], max([h for _, _, h in L["icons"]] + [0])
        row_h = max([L["ih"] for L in labs] + [0])
        nlev = max([L["lv"] for L in labs if L["lines"]] + [-1]) + 1
        lvl_h = max([len(L["lines"]) for L in labs] + [1]) * line_h + 3
        for L in labs:                            # a label sits on its own icon when no taller neighbour is in its way
            L["tuck"] = L["lv"] == 0 and all(o is L or o["ih"] <= L["ih"] + .5
                                             or abs(o["ix"] - L["lx"]) >= (o["iw"] + L["w"]) / 2 + 2 for o in labs)
        return labs, row_h, nlev, lvl_h
    ups = [e for e in points if e.get("side") != "below"] if not boxed else []
    dns = [e for e in points if e.get("side") == "below"] if not boxed else []
    hooks = _x8_hook_plan(ctx, ups, sc, small, k, page1) if hooked else []
    if hooked:
        ups = []
    labs, row_up, nlev, lvl_h = stack(ups)
    labs_dn, row_dn, nlev_dn, lvl_dn = stack(dns, nudge=True)
    mid_row = tl.get("align") == "middle"         # drawings under the times centred on one line (a rising series)
    # with no icon over any event the labels sit close over the axis: a short arrow, not an icon's height of air
    ib_e = max(row_up, ib if row_up else ib * .45)
    stem = 8 * k
    tk_up = 2.4 * k if times_up else 0.0           # (times over the axis: the ticks cross it)
    t_rows = (2 if _x8_second_row(ts, sc, tick_text, small) else 1) if times_up else 0
    t_room = tk_up + t_rows * small * 1.22         # the room the times take over the axis
    hk_lvl = small * 1.3
    if boxed:
        y_ic_top = y
        y_axis = y + sum(h_above) + (stem if above else 4 * k) + ax_up
        above_base = y_axis - stem - ax_up
    elif hooked or times_up:                      # names on hooks, and the times, close over the axis
        y_ic_top = y
        n_hk = max([L["lv"] for L in hooks] + [-1]) + 1
        y_axis = y + n_hk * hk_lvl + (2.2 * k if n_hk and not times_up else 0) + t_room + (2 if not n_hk else 0)
    elif not ups and (dns or y > top + 1):        # nothing comes onto the axis from above
        y_ic_top = y
        y_axis = y + max(4 * k if y > top + 1 else 2, small * 1.7 + 3 * k if tl.get("axis_label") else 0)
        if chev:
            y_axis = y + (1.5 if y > top + 1 else 2) + ax_up
    else:
        y_ic_top = y + nlev * lvl_h + 3
        y_axis = y_ic_top + ib_e + stem + ax_up

    # the axis, its ticks and times, and its breaks
    heavy = 2.4 if (tl.get("axis") or {}).get("weight") == "bold" else 1.0
    if heavy > 1:                                 # a heavy axis: its head is a filled triangle of its own
        hd = 3.2 * st.line * heavy + 2
        parts = [f'<path d="M{f(x0)},{f(y_axis)} L{f(x_end - hd * .8)},{f(y_axis)}" '
                 f'{doc.line_paint(st.ink, st.line * 1.1 * heavy)}/>'
                 f'<path d="M{f(x_end)},{f(y_axis)} L{f(x_end - hd * 1.5)},{f(y_axis - hd * .62)} '
                 f'L{f(x_end - hd * 1.5)},{f(y_axis + hd * .62)} Z" fill="{st.ink}"/>']
    else:
        parts = [f'<path d="M{f(x0)},{f(y_axis)} L{f(x_end)},{f(y_axis)}" {doc.line_paint(st.ink, st.line * 1.1)} '
                 f'marker-end="{doc.marker("arrow", st.ink)}"/>']
    tick_labels = []
    if chev:                                      # a chevron for each time, its name inside, tinted as its phase is
        parts, d = [], ch_h * .3
        for i, t in enumerate(ts):
            a, b = cells[i] + (.6 if i else 0), cells[i + 1] - .6
            ph = next((p for p in phases if p["t"] <= t < p["t_end"]), None) or \
                next((p for p in phases[::-1] if p["t"] <= t <= p["t_end"]), None)
            col = ph_tone[ph["id"]] if ph else (S.mix(st.color("accent_2"), st.bg, .62 - .5 * i / (len(ts) - 1))
                                                if st.fill != "none" else st.bg)
            pts = [(a, y_axis - ax_up), (b - d, y_axis - ax_up), (b, y_axis), (b - d, y_axis + ax_up),
                   (a, y_axis + ax_up)] + ([(a + d, y_axis)] if i else [])
            edge_ = f' stroke="{st.ink}" stroke-width="{f(max(st.stroke, .5))}"' if st.fill == "none" else ""
            parts.append(f'<path class="sc-chevron" d="M{" L".join(f"{f(px)},{f(py)}" for px, py in pts)} Z" '
                         f'fill="{col}"{edge_}/>')
            lw, room = measure(tick_text[t], small, not m["plain"]), b - a - d * (2 if i else 1) - 2
            parts.append(doc.text((a + b) / 2 + (d * .25 if i else -d * .25), y_axis, tick_text[t],
                                  size=small * max(.6, min(1.0, room / max(lw, 1))),
                                  weight=None if m["plain"] else "bold", color=S.text_on(col, st)))
        breaks = []
    tk_dn = tk_up or 3 * k
    for t in ts if not chev else []:
        tx = sc(t)
        up = 3 * k if boxed else tk_up            # with boxes on both sides the ticks cross the axis
        parts.append(f'<path d="M{f(tx)},{f(y_axis - up)} L{f(tx)},{f(y_axis + tk_dn)}" '
                     f'{doc.line_paint(st.ink, st.line * (1.7 if heavy > 1 else 1))}/>')
        tick_labels.append((tx, tick_text[t]))
    if tl.get("minor_ticks") and not chev:        # small ticks through a span of the axis
        parts.append(_x8_minor_ticks(doc, tl["minor_ticks"], ts, sc, breaks, y_axis, k, x_end))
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
        ty_ = y_axis - tk_up - small * (.7 if i not in row2 else 1.92) if times_up else \
            y_axis + 3 * k + small * (1.0 if i not in row2 else 2.2)
        parts.append(doc.text(tx, ty_, s, size=small, color=tcol))
    for bx in breaks:
        gap = 2.2 * k
        parts.append(f'<path d="M{f(bx - gap - 2 * k)},{f(y_axis + 3.5 * k)} L{f(bx - gap + 2 * k)},{f(y_axis - 3.5 * k)} '
                     f'M{f(bx + gap - 2 * k)},{f(y_axis + 3.5 * k)} L{f(bx + gap + 2 * k)},{f(y_axis - 3.5 * k)}" '
                     f'{doc.line_paint(st.ink, st.line)}/>'
                     f'<rect x="{f(bx - gap + .4)}" y="{f(y_axis - 1.5)}" width="{f(2 * gap - .8)}" height="3" fill="{st.bg}"/>')
    if tl.get("axis_label"):                      # what the axis counts, at its start (in the groups' column)
        al = ctx.label(axis_id + "-label", tl["axis_label"])
        if groups and not (lanes_on or any(e.get("groups") for e in events)):
            parts.append(doc.text(x_end, y_axis - 3 * k - small * .8, al, size=small, anchor="end", color=tcol,
                                  eid=f"lbl-{axis_id}"))
        else:
            parts.append(doc.text(x0 - 5, y_axis - (tk_up + small * .7 if times_up else 0), al, size=small,
                                  anchor="end", color=st.ink, weight="bold" if not m["plain"] else None,
                                  eid=f"lbl-{axis_id}"))
    doc.add("timeline", f'<g id="{esc(axis_id)}" class="sc-el sc-axis{" sc-axis-chevrons" if chev else ""}" '
                        f'data-kind="axis">{"".join(parts)}</g>')
    doc.box(axis_id, x0, y_axis - max(3, ax_up), x_end - x0, max(6, 2 * ax_up), kind="axis")
    y_ticks = y_axis + 3 * k + small * (1.7 if not row2 else 2.9)      # the bottom of the times
    if chev:
        y_ticks = y_axis + ax_up + 1
    y = y_ticks + small * .3 + 3
    if times_up:                                  # nothing is written under the axis: what follows stands close
        y_ticks = y_axis + tk_dn + .5
        y = y_ticks - (1.5 if lanes_on else -1)
    if hooks:
        _x8_hooks(ctx, hooks, y_axis - t_room - (2.2 * k if not times_up else .8), hk_lvl, small, k,
                  y_axis - t_room - (0 if times_up else 1.2))

    # point events: label, icons, arrow onto the axis (s = -1: over the axis; s = 1: under the times)
    def draw_points(labs, s, near, row_h, lvl_h):
        """near: the y of the icon row's edge next to the axis; row_h: the height of the tallest icon."""
        far = near + s * row_h
        for L in labs:
            x = L["x"]
            es = L["es"]
            eid = es[0]["id"]
            own = ctx.o(eid).get("color") or es[0].get("color")
            col = ctx.color(eid, es[0].get("color"), "accent") if own or not m["quiet"] else st.ink
            out, lift = [], 0.0
            if L["icons"]:
                cx = L["ix"] - L["iw"] / 2
                lift = s * (row_h - L["ih"]) / 2 if mid_row and s > 0 else 0.0
                for g, w, h in L["icons"]:
                    out.append(_icon(ctx, g["glyph"], cx + w / 2, near + lift + s * h / 2, w, h, color=_own(ctx, g),
                                     pose=g.get("pose")))
                    cx += w + 2
                if s < 0:
                    out.append(f'<path d="M{f(x)},{f(near + 1.5)} L{f(x)},{f(y_axis - 1.2 - ax_up)}" '
                               f'{doc.line_paint(st.ink, st.line)} marker-end="{doc.marker("arrow", st.ink)}"/>')
                tip = near + lift + s * L["ih"]   # the far edge of this spot's own icons
            else:
                aw = st.line * (1.6 if not m["quiet"] or own else 1)
                a0 = near + s * row_h * .75
                a1 = y_axis - 1.2 - ax_up if s < 0 else near + .5
                out.append(f'<path d="M{f(x)},{f(a0)} L{f(x)},{f(a1)}" '
                           f'{doc.line_paint(col, aw)} marker-end="{doc.marker("arrow", col)}"/>')
                tip = a0
            lbl = " / ".join(ctx.label(e["id"], e["label"]) for e in es)
            if L["lines"]:
                edge = (tip if L["tuck"] and L["icons"] else far) + s * (3 + L["lv"] * lvl_h)   # its near edge
                n = len(L["lines"])
                lx, ly = ctx.at(f"lbl-{eid}", L["lx"], edge + s * n * line_h / 2)
                out.append(doc.text(lx, ly, "\n".join(L["lines"]), eid=f"lbl-{eid}", cls="sc-label sc-movable"))
                if L["lv"]:
                    out.append(f'<path d="M{f(x)},{f(edge - s)} L{f(x)},{f(tip + s * 1.5)}" '
                               f'{doc.line_paint(st.rule, st.line * .7)}/>')
            ids = " ".join(e["id"] for e in es[1:])
            extra = f' data-also="{esc(ids)}"' if ids else ""
            cls = "sc-el sc-event" + (" sc-event-below" if s > 0 else "")
            doc.add("events", f'<g id="{esc(eid)}" class="{cls}" data-kind="event" data-label="{esc(lbl)}"{extra}>'
                              f'{"".join(out)}</g>')
            bw = max(L["iw"], ib)
            doc.box(eid, L["ix"] - bw / 2, min(near + lift, tip), bw,
                    max(abs(tip - near - lift), ib * .45) + (stem if s < 0 else 0), kind="event", label=lbl)
    draw_points(labs, -1, y_ic_top + ib_e, ib_e, lvl_h)
    dn_zone = 0.0
    if dns:
        row = max(row_dn, ib * .45)
        draw_points(labs_dn, 1, y, row, lvl_dn)
        dn_zone = row + 3 + nlev_dn * lvl_dn + 2
        y += dn_zone

    # the lanes: boxes and bars above the axis (lane 0 next to it) and under the times
    def lane_y(it, up):
        hs = h_above if up else h_below
        off = sum(hs[:it["lane"]])
        if up:
            return above_base - off - it["h"] / 2 - 2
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
            given = str(ctx.o(e["id"]).get("color") or e.get("color") or "").strip().lower()
            own = boxed and (given.startswith("#") or given in BOX_NAMED)
            if own and given in BOX_NAMED:
                col = BOX_NAMED[given]
            lbl = it["lbl"]
            if it["kind"] == "device":            # icon, name, bracket: the bracket on the axis side
                a, b, h, n = it["a"], it["b"], it["h"], len(it["lines"])
                tick = 3 * k
                if up:
                    yl = cy + h / 2 - 2 - tick     # the bracket's line, its ticks towards the axis
                    ty = yl - 3 - n * small * 1.2
                    iy = ty - 2 - it["gh"] / 2
                else:
                    yl = cy - h / 2 + 2 + tick
                    iy = yl + 2 + it["gh"] / 2
                    ty = iy + it["gh"] / 2 + 2
                acol = st.ink if m["quiet"] else st.muted
                body = hbracket(doc, a + 2, b - 2, yl, below=not up, tick=tick, color=acol, w=st.line)
                body += _icon(ctx, e["glyph"], it["cx"], iy, it["gw"], it["gh"], color=_own(ctx, e),
                              pose=e.get("pose"))
                if n:
                    body += doc.text(it["cx"], ty, "\n".join(it["lines"]), size=small, baseline="top", lh=1.2,
                                     weight="bold" if not m["plain"] else None, eid=f"lbl-{e['id']}")
                doc.add("events", f'<g id="{esc(e["id"])}" class="sc-el sc-event sc-period sc-device" '
                                  f'data-kind="event" data-glyph="{e["glyph"]}" data-label="{esc(lbl)}">{body}</g>')
                bl, br = it.get("bl", it["l"]), it.get("br", it["r"])
                trim = tick + 3 if "bl" in it else 0           # (its drawing and name: the bracket may run under
                doc.box(e["id"], bl, cy - h / 2 + (0 if up else trim), br - bl, h - trim, kind="event", label=lbl)
                continue                                       # a wider neighbour)
            if it["kind"] == "bar":
                a, b = it["a"], it["b"]
                body, _ = _period_bar(ctx, e, a, b, cy, col, lbl, k, page1, where=it["where"], lines=it["lines"],
                                      boxed=boxed, h=it["h"] if boxed else None, own=own)
                g0 = y_ticks + 1 if not up else y_axis - 3.5 * k - ax_up
                g1 = cy - it["h"] / 2 if not up else cy + it["h"] / 2
                clear = boxed or (not up and not dn_zone)              # nothing drawn between the bar and the axis
                if abs(g1 - g0) > 4 and clear:    # dotted guides from the axis to a bar that is not next to it
                    body = (f'<path d="M{f(a)},{f(g0)} L{f(a)},{f(g1)} M{f(b)},{f(g0)} L{f(b)},{f(g1)}" '
                            f'{doc.line_paint(st.rule, st.line * .8, "1 1.6")}/>') + body
                doc.add("events", f'<g id="{esc(e["id"])}" class="sc-el sc-event sc-period" data-kind="event" '
                                  f'data-label="{esc(lbl)}">{body}</g>')
                if boxed:
                    doc.box(e["id"], a, cy - it["h"] / 2, b - a, it["h"], kind="event", label=lbl)
                else:
                    doc.box(e["id"], a, cy - fs * .75, b - a, fs * 1.5, kind="event", label=lbl)
                continue
            cx, w, bh = it["cx"], it["w"], it["bh"]
            by = cy + (it["icon"] / 2 if up else -it["icon"] / 2)        # the box sits on the axis side of its icon
            fill, edge, sw = _box_paint(st, col, own)
            out = []
            icx = cx
            if it.get("beside"):                  # the drawing beside its box, standing on the box's axis side
                gw, gh = fit_glyph(e["glyph"], it["isz"])
                left = it["beside"] == "left"
                icx = cx - w / 2 + gw / 2 if left else cx + w / 2 - gw / 2
                w = it["bw"]
                cx = cx + (gw + 2) / 2 if left else cx - (gw + 2) / 2
            near = by + bh / 2 if up else by - bh / 2
            tip = y_axis - 3 * k - .5 - ax_up if up else y_ticks + 1
            lxp = min(max(it["tx"], cx - w / 2 + 3), cx + w / 2 - 3)
            if abs(near - tip) > 1.5 and (up or it["lane"] or abs(lxp - it["tx"]) > 1):
                out.append(f'<path d="M{f(it["tx"])},{f(tip)} L{f(lxp)},{f(near)}" '
                           f'{doc.line_paint(st.ink if m["quiet"] else st.muted, st.line * .8)}/>')
            if bh:
                out.append(f'<rect x="{f(cx - w / 2)}" y="{f(by - bh / 2)}" width="{f(w)}" height="{f(bh)}" '
                           f'rx="{f(min(st.radius, 3 * k))}" fill="{fill}" stroke="{edge}" '
                           f'stroke-width="{f(sw)}"/>')
                out.append(doc.text(cx, by, "\n".join(it["lines"]), size=small, color=S.text_on(fill, st),
                                    eid=f"lbl-{e['id']}", lh=1.2))
            if e.get("glyph") and it.get("beside"):
                iy = by + bh / 2 - gh / 2 if up else by - bh / 2 + gh / 2
                out.append(_icon(ctx, e["glyph"], icx, iy, gw, gh, color=_own(ctx, e), pose=e.get("pose")))
            elif e.get("glyph"):
                gw, gh = fit_glyph(e["glyph"], it["isz"])
                iy = by - bh / 2 - 1 - it["isz"] / 2 if up else by + bh / 2 + 1 + it["isz"] / 2
                out.append(_icon(ctx, e["glyph"], cx, iy, gw, gh, color=_own(ctx, e), pose=e.get("pose")))
            doc.add("events", f'<g id="{esc(e["id"])}" class="sc-el sc-event sc-event-box" data-kind="event" '
                              f'data-label="{esc(lbl)}">{"".join(out)}</g>')
            doc.box(e["id"], it["cx"] - it["w"] / 2, cy - it["h"] / 2, it["w"], it["h"], kind="event", label=lbl)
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
        dosed = any(e["kind"] != "period" and e["label"] and e.get("marker") != "none" and not e.get("inside")
                    for e in gev)
        drop = small * .5 if dosed else 0          # marks with a dose over them sit lower in a taller row
        rh += 2 * drop
        if mk:                                     # marks that hold their dose: the row is as tall as they need
            rh = max(rh, mk["h"] + 6.5 + 2 * drop)
        lstyle = tl.get("lane_style") if lanes_on else None
        if lstyle:                                 # thin lanes: rows only as tall as their marks and their words
            rh = max((mk["h"] if mk else 6.2 * k * mz) + 4.0, fs * 1.55) + 2 * drop
        y += 2
        half = _e7_half_steps(gev, groups, sc, ts) if tl.get("pack") or tl.get("marks") == "tall" else {}
        for gi, g in enumerate(groups):
            mine = [e for e in gev if g["id"] in e["groups"]]
            lane_g, n = _lanes([e for e in mine if e["kind"] == "period"])
            n = max(1, n)
            rows[g["id"]] = y + rh / 2 - (small * .55 if detail and pills else 0)
            col = g["_color"]
            more = 0.0                             # (a lane whose words take two lines is that much taller)
            if lanes_on:                           # the row as one long outlined lane on the axis
                lh_ = rh - (2.0 if lstyle else 4) + (n - 1) * fs * 1.75
                det = None
                if g.get("detail"):               # the lane's words: set smaller, then on more lines, never cut
                    first = min([sc(e["t"]) + dx_ for e in mine if e["kind"] != "period"
                                 for dx_ in (half.get(e["id"], 0),)] + [x_end]) - (mk["base"] / 2 if mk else 3 * k)
                    det, dsz = _x9_lane_words(g["detail"], max(lead - 7 * k, first - x0 - 5.5 * k), small,
                                              lstyle == "bold", getattr(doc, "scale", 1))
                    more = max(0.0, (det.count("\n") + 1) * dsz * 1.12 + 2.5 - lh_)
                    lh_ += more
                    rows[g["id"]] += more / 2
                if lstyle == "rule":               # a rule under the row, no box
                    body = (f'<path d="M{f(x0)},{f(y + 2 + lh_)} L{f(x_end)},{f(y + 2 + lh_)}" '
                            f'{doc.line_paint(st.ink, st.line)}/>')
                else:
                    body = (f'<rect x="{f(x0)}" y="{f(y + 2)}" width="{f(x_end - x0)}" height="{f(lh_)}" '
                            f'rx="{f(min(st.radius, 2.5 * k))}" fill="{st.bg}" stroke="{st.ink}" '
                            f'stroke-width="{f(st.line * {"thin": 1, "bold": 2.1}.get(lstyle, 1.5))}"/>')
                if det:
                    body += doc.text(x0 + 4 * k, y + 2 + lh_ / 2, det, size=dsz, anchor="start", lh=1.12,
                                     weight="bold" if lstyle == "bold" else None, cls="sc-label sc-lane-detail",
                                     color=S.darker(col, .25) if st.fill != "none" else st.ink)
                doc.add("rows", f'<g id="{esc(g["id"])}-lane" class="sc-el sc-lane" data-kind="lane" '
                                f'data-group="{esc(g["id"])}">{body}</g>')
                doc.box(f'{g["id"]}-lane', x0, y + 2, x_end - x0, lh_, kind="lane")
            pts = [e for e in mine if e["kind"] != "period"]
            dx = {}                                # events that fall on one tick in one row stand side by side
            for e in pts:
                same = [q for q in pts if abs(sc(q["t"]) - sc(e["t"])) < 1 and q["id"] not in half]
                if e["id"] in half:                # a second kind of mark: in the gap after its tick, in every row
                    dx[e["id"]] = half[e["id"]]
                elif len(same) > 1:
                    dx[e["id"]] = (same.index(e) - (len(same) - 1) / 2) * (mk["base"] * .6 if mk else 7.5 * k * mz)
            for e in mine:
                lbl = ctx.label(e["id"], e["label"])
                gy = rows[g["id"]] + lane_g.get(e["id"], 0) * fs * 1.75
                if e["kind"] == "period":
                    body, _ = _period_bar(ctx, e, sc(e["t"]), sc(e["t_end"]), gy, col, lbl, k, x_end)
                else:
                    tx = sc(e["t"]) + dx.get(e["id"], 0)
                    mcol = S.resolve_color(e["color"], st, "accent") if e.get("color") else S.darker(col, .1)
                    body = _row_marker(ctx, e.get("marker") or "down", tx, gy + drop, k * mz, mcol, lbl,
                                       crowded=e["id"] in dx, inside=e.get("inside") or "", big=mk)
                doc.add("events", f'<g id="{esc(e["id"])}-{esc(g["id"])}" class="sc-el sc-event" data-kind="event" '
                                  f'data-label="{esc(lbl)}" data-group="{esc(g["id"])}">{body}</g>')
            y += rh + (n - 1) * fs * 1.75 + more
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


def _mark_size(ctx, events, tall=False, z=1.0):
    """When a mark in a group's row holds words ("inside": its dose), every mark of that timeline is drawn large
    enough for the longest of them: {"h", "base", "size"} (None when no mark holds any). tall: upright marks,
    about as wide as they are tall, the words at their foot (a row of them reads as separate doses)."""
    st = ctx.st
    words = [str(e["inside"]) for e in events if e.get("groups") and e.get("inside")]
    if not words:
        return None
    size = max(st.small_size * .86, 5.05 / (getattr(ctx.doc, "scale", 1) or 1)) * z     # ("mark_size": the spec's own)
    h = size * (2.5 if tall else 2.05)
    tw = max(measure(w_, size, True) for w_ in words)
    return {"h": h, "base": max(h * 1.05, tw * .92 / ((h - size * .98) / h)), "size": size}


def _row_marker(ctx, kind, tx, gy, k, col, lbl, crowded=False, inside="", big=None):
    """One event in a group's row: a small filled mark on the row with its label. A short label (a dose, "x2")
    sits over the mark; a longer one beside it. inside: words set inside the mark, in white (big: the size of
    the marks that hold words, from _mark_size)."""
    doc, st = ctx.doc, ctx.st
    r = 3.1 * k
    edge = f'stroke="{S.darker(col, .3)}" stroke-width="{f(max(.3, st.stroke * .6))}" stroke-linejoin="round"'
    if big and kind != "none":
        h, b, ts_ = big["h"], big["base"] / 2, big["size"]
        ty = gy
        if kind == "up":
            mark = f'<path d="M{f(tx - b)},{f(gy + h / 2)} L{f(tx + b)},{f(gy + h / 2)} L{f(tx)},{f(gy - h / 2)} Z" '
            ty = gy + h / 2 - ts_ * .52
        elif kind == "dot":
            mark = f'<ellipse cx="{f(tx)}" cy="{f(gy)}" rx="{f(b * .8)}" ry="{f(h / 2)}" '
        elif kind == "diamond":
            mark = (f'<path d="M{f(tx - b * 1.1)},{f(gy)} L{f(tx)},{f(gy - h / 2)} L{f(tx + b * 1.1)},{f(gy)} '
                    f'L{f(tx)},{f(gy + h / 2)} Z" ')
        else:
            mark = f'<path d="M{f(tx - b)},{f(gy - h / 2)} L{f(tx + b)},{f(gy - h / 2)} L{f(tx)},{f(gy + h / 2)} Z" '
            ty = gy - h / 2 + ts_ * .52
        mark += f'fill="{col}" {edge}/>'
        if inside:
            mark += doc.text(tx, ty, inside, size=ts_, weight="bold", color=S.text_on(col, st))
        if lbl and not inside:
            mark += doc.text(tx, gy - h / 2 - st.small_size * .55, lbl[:6], size=st.small_size * .92, color=st.ink)
        return mark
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
            "sample_rows": {}, "read_mid": top + 30, "row_end": x1, "exits": [(x0, top + 30)], "right": x0}


class _Flow:
    """What a workflow's steps share: one icon size, one arrow length, one way of writing labels."""

    def __init__(self, ctx, spec, steps, k, W, shared=True):
        self.ctx, self.doc, self.st = ctx, ctx.doc, ctx.st
        st = self.st
        self.k, self.W = k, W
        self.m = _manner(st)
        self.fs = st.font_size
        self.bold = st.bold_steps
        self.block = (spec.get("arrows") or st.flow_arrow) == "block"
        self.num = _numbering(spec, st)
        self.num_color = spec.get("number_color")          # the disc of a "tint" number: a pale tint of this
        self.zq = 1.0                                      # how much of a drawing's own "size" over 1 is kept
        self.bh = max(st.small_size * 2.1, 9 * k)          # a block arrow's height at the head
        self.ds, self.cs, self.q = self.m["detail_size"], st.small_size, 1.0      # detail and caption type
        # the words on an arrow: small, or at the label size ("arrow_labels": "label"; the plain manner's own)
        big = spec.get("arrow_labels") == "label" or (self.m["plain"] and spec.get("arrow_labels") != "small")
        self.tone = spec.get("arrow_tone") or ""           # block arrows: "dark" (solid dark grey, a slim shaft)
        self.cap_over = self.block and spec.get("arrow_label_side") == "above"     # their words over them
        self.cap0 = self.caps = st.font_size if big and (not self.block or self.cap_over) else st.small_size
        self.hstyle = spec.get("heading_style") or ""      # how a stage's heading is set: "bold italic" ...
        self.compact = bool(spec.get("compact"))           # compact arms: names and captions on two or three lines
        caps = [ctx.label(s["id"] + "-arrow", s.get("arrow", "")) for s in steps]
        caps += [c for s in steps for c in (s.get("from_labels") or {}).values()]
        capw = self.capw0 = max([self.cap_w(c) for c in caps] + [0])
        self.shared = shared
        self.run = .5 if self.compact else .8              # an arrow's length as a share of the icon size
        self.captions = any(caps)
        # an arrow and its clearances: 8-10 % of the figure's width, every arrow the same, and shorter when the
        # icons have to be small; a caption makes room for itself
        self.cap_room = self.bh * .9 + 12 if self.block else (7 if self.compact else 12)
        self.gap_min = max(13.0 if self.compact else 18.0, capw + self.cap_room if shared else 0)
        # (shared: one length for every arrow)
        self.gap = self.gap_at(1e9)
        self.gs_cap = min(.16 * W, 11 * self.fs)           # the icon: 12-18 % of the width when there is room
        self.gs_min = max(2.6 * self.fs, 18.0)
        self.head = spec.get("headings") or "caption"     # where a step's label goes: under its icon, or over it
        self.ext = {}                                      # step id -> (left, top, right, bottom) with its label
        self.at = {}                                       # step id -> (cx, cy, left, right): where arrows meet it
        self.core = {}                                     # step id -> (left, right) of its icon (or its words)
        self.arr = {}                                      # step id -> (left, top, right, bottom) of the arrow into it
        self._normal = (self.cap_room, self.gap_min, self.gs_min, self.bh)

    def tighten(self, q):
        """Draw the row tighter so that a short chain stays in one row: shorter arrows (a caption then sits over
        its arrow) and smaller icons, and type at q of its size (q from 1 down to FLOOR). None: back to normal."""
        st = self.st
        self.cap_room, self.gap_min, self.gs_min, self.bh = self._normal
        self.q, self.run = q or 1.0, .8 if q is None and not self.compact else .5
        self.fs, self.ds, self.cs = st.font_size * self.q, self.m["detail_size"] * self.q, st.small_size * self.q
        self.caps = self.cap0 * self.q
        if q is not None:
            self.bh *= self.q
            self.cap_room = 6
            self.gap_min = max(self.bh * 1.5 if self.block else 13.0, self.capw0 * q + 6 if self.shared else 0)
            self.gs_min = max(2.0 * self.fs, 12.0)

    def gap_at(self, gs):
        return max(self.gap_min, min(.085 * self.W, self.run * gs))

    def over(self, s):
        """Whether a step's label is written over its drawing (a heading) or under it: its own "label_side", or
        the figure's "headings"."""
        if not s.get("glyph"):                     # words alone are the step itself
            return False
        if s.get("label_side") in ("above", "below"):
            return s["label_side"] == "above"
        return self.head != "caption"

    def zf(self, z):
        """A drawing's own size as it is drawn: what it asks over 1 gives way (zq) when its row is too long."""
        return 1 + (z - 1) * self.zq if z > 1 else z

    def b(self, s):
        """Whether a step's label is bold: its own "weight", or the style's."""
        return s.get("weight") == "bold" or (self.bold and s.get("weight") != "regular")

    def size(self, s, gs):
        """(w, h) of a step's drawing in a box gs across: its element at the step's own size, or its several
        drawings ("glyphs") side by side, each with its small name under it."""
        z = gs * self.zf(self.ctx.scale(s["id"]))
        if not s.get("glyphs"):
            w, h = fit_glyph(s["glyph"], z)
            t, b = _x8_blank(self.ctx, s, w, h)    # (a posed drawing that leaves part of its box empty)
            return w, h - t - b
        parts = self.parts(s, gs)
        named = any(d.get("label") for d in s["glyphs"])
        return (sum(w for _, w, _ in parts) + .12 * z * (len(parts) - 1),
                max(h for _, _, h in parts) + (self.cs * 1.25 + 1 if named else 0))

    def parts(self, s, gs):
        """[(drawing, w, h)] of a step's several drawings."""
        z = gs * self.zf(self.ctx.scale(s["id"]))
        return [(d,) + fit_glyph(d["glyph"], z * float(d.get("size") or 1)) for d in s["glyphs"]]

    def ring(self, s, tw, th):
        """(w, h) of the outline round a step of words alone ("shape": circle, box or pill), (0, 0) without."""
        sh, z = s.get("shape"), self.zf(float(s.get("size") or 1) * self.ctx.scale(s["id"]))
        if not sh or s.get("glyph"):
            return 0.0, 0.0
        if sh == "circle":
            snug = s["id"] in getattr(self, "snug", ())      # (the circles of a block of repeated heads)
            d = max(math.hypot(tw, th) + self.fs * (.15 if snug else .5), (2.8 if snug else 3.2) * self.fs) * z
            return d, d
        return (tw + self.fs * 1.5) * z, (th + self.fs * .9) * z

    def need(self, s):
        """The width a step's words need: the longest word of its label and detail (they wrap, but never inside
        a word), within reason."""
        lbl = self.ctx.label(s["id"], s["label"])
        ws = [measure(w, self.fs, self.b(s)) for w in lbl.split()]
        ws += [measure(w, self.ds) for w in str(s.get("detail") or "").split()]
        return min(max(ws + [0]), 13 * self.fs if self.head != "caption" else 12 * self.fs)

    def head_widths(self, cols, lo, hi):
        """The width each heading (or caption) may use: cols is [(key, x centre, its width on one line, the
        width of its longest word)] from left to right. It takes the free width up to its neighbours' before it
        wraps: its share of the way to a neighbour at least (the longer word gets the larger share), and all
        the room a shorter neighbour leaves."""
        out, gap = {}, max(5.0, self.fs * .8)
        for i, (key, cx, _, need) in enumerate(cols):
            half = []
            for j, edge in ((i - 1, lo), (i + 1, hi)):
                if 0 <= j < len(cols):
                    d = abs(cols[j][1] - cx)
                    half.append(max((d - gap) / 2 + (need - cols[j][3]) / 4, d - cols[j][2] / 2 - gap))
                else:
                    half.append(abs(edge - cx))
            out[key] = max(2 * min(half), 20.0)
        return out

    def head_fit(self, cols, lo, hi):
        """The width each heading of a row may use: cols is [(key, x centre, its words or "")] from left to
        right. The row takes as few lines as it can: a heading may run over the gaps to its neighbours and over
        a column that has no heading, as far as the next heading (or lo and hi); where the room is short the
        neighbours give way too, each wrapping no more than it must. None when the row has no room for its
        headings on four lines (the caller then shares the width out as it did)."""
        gap = max(5.0, self.fs * .8)

        def w_for(text, n):
            words = text.split()
            word = max(measure(w_, self.fs, self.bold) for w_ in words)       # never narrower than a word
            cands = sorted({measure(" ".join(words[i:j]), self.fs, self.bold)
                            for i in range(len(words)) for j in range(i + 1, len(words) + 1)})
            return next((c + .5 for c in cands if c >= word - .01 and len(wrap(text, c + .3, self.fs, self.bold)) <= n),
                        (cands[-1] + .5) if cands else 0.0)
        live = [(k_, cx, t) for k_, cx, t in cols if t]
        ws = []

        def fits(i, w):
            left = live[i][1] - w / 2 >= (live[i - 1][1] + ws[i - 1] / 2 + gap if i else lo) - .1
            right = live[i][1] + w / 2 <= (live[i + 1][1] - ws[i + 1] / 2 - gap if i + 1 < len(live) else hi) + .1
            return left and right
        for n in range(1, 6):
            ws = [w_for(t, n) for _, _, t in live]
            if all(fits(i, ws[i]) for i in range(len(live))):
                break
            if n == 5:
                return None
        for i, (_, _, t) in enumerate(live):       # and each on fewer lines where its neighbours leave it room
            for n2 in range(1, n):
                if fits(i, w_for(t, n2)):
                    ws[i] = w_for(t, n2)
                    break
        out = {k_: 20.0 for k_, _, _ in cols}
        out.update({k_: max(w, 20.0) for (k_, _, _), w in zip(live, ws)})
        return out

    def words(self):
        """Where a step drawn as words alone wraps: 12 times the type size, less on a narrow page (and in a
        compact workflow, where a name of three words stands on two lines)."""
        return min(12 * self.fs, max(.2 * self.W, 5 * self.fs), 6.5 * self.fs if self.compact else 1e9)

    def cap_lines(self, text):
        """The lines of the words on an arrow: one, or (compact) wrapped at seven times their size."""
        if not text:
            return []
        return wrap(text, 7 * self.caps, self.caps) if self.compact else str(text).split("\n")

    def cap_w(self, text):
        return max([measure(ln, self.caps) for ln in self.cap_lines(text)] + [0])

    def cap_h(self, text):
        return len(self.cap_lines(text)) * self.caps * 1.18

    def line_w(self, s, head=False):
        """(the width of a step's words on one line, the width of its longest word): its heading alone, or what
        is written under its icon."""
        lbl = self.ctx.label(s["id"], s["label"])
        det = str(s.get("detail") or "")
        mine = self.over(s) if head else not self.over(s)       # the label is part of what is asked for
        one = [max(measure(ln, self.fs, self.b(s)) for ln in lbl.split("\n"))] if mine and lbl else []
        one += [measure(det, self.ds)] if not head else []
        ws = [measure(w, self.fs, self.b(s)) for w in lbl.split()] if mine else []
        ws += [measure(w, self.ds) for w in det.split()] if not head else []
        return max(one + [0]), max(ws + [0])

    def text_w(self, s, limit):
        """The width of a step drawn as words alone."""
        lbl = self.ctx.label(s["id"], s["label"])
        ws = [measure(ln, self.fs, self.b(s)) for ln in wrap(lbl, limit, self.fs, self.b(s))] if lbl else []
        ws += [measure(ln, self.ds) for ln in wrap(s["detail"], limit, self.ds)] if s.get("detail") else []
        if s.get("shape") and not s.get("glyph"):  # words in an outline: as wide as the outline
            return max(ws + [0, self.ring(s, max(ws + [0]), self.words_h(s, limit))[0]])
        return max(ws + [0])

    def words_h(self, s, limit):
        """The height of a step's words set within limit (its label and its detail)."""
        lbl = self.ctx.label(s["id"], s["label"])
        return ((len(wrap(lbl, limit, self.fs, self.b(s))) * self.fs * 1.2 if lbl else 0)
                + (len(wrap(s["detail"], limit, self.ds)) * self.ds * 1.2 if s.get("detail") else 0))

    def label_h(self, s, capw):
        """The height of what is written under a step's icon."""
        lbl = self.ctx.label(s["id"], s["label"]) if not self.over(s) else ""
        ds = self.ds
        h = ((len(wrap(lbl, capw, self.fs, self.b(s))) * self.fs * 1.2 if lbl else 0) +
             (len(wrap(s["detail"], capw, ds)) * ds * 1.2 + 1 if s.get("detail") else 0))
        if s.get("shape") and not s.get("glyph"):
            tw = max([measure(ln, self.fs, self.b(s)) for ln in wrap(lbl, capw, self.fs, self.b(s))] + [0])
            h = max(h, self.ring(s, tw, h)[1])
        return h

    def head_h(self, steps, capw):
        """The height of the headings over a row of steps (0 when labels go under the icons): one height for
        the row, so the bars line up. capw: {step id: width} or one width."""
        n = max([len(wrap(self.ctx.label(s["id"], s["label"]), (capw[s["id"]] if isinstance(capw, dict) else capw)
                          - (6 if self.head == "bar" else 0), self.fs, self.b(s)))
                 for s in steps if s["glyph"] and s["label"] and self.over(s)] + [0])
        return n * self.fs * 1.2 + (self.fs * .75 if self.head == "bar" else 0) if n else 0.0

    def tail(self, s):
        """The room the names at a step's outlets take at its right."""
        outs = s.get("outputs") or []
        return max([measure(o, self.out_size()) for o in outs] + [0]) + 5 if outs and s["glyph"] else 0.0

    def out_size(self):
        """The type of the names at a drawing's outlets: as the words on arrows are set (the label size in the
        plain manner, or with "arrow_labels": "label"), small otherwise."""
        return max(self.caps, self.cs)

    def icon(self, s, cx, cy, gw, gh, gs=None):
        own = self.ctx.o(s["id"]).get("color") or s.get("color")
        g = G.find(s["glyph"])
        col = self.ctx.color(s["id"], s.get("color"), g.role if g else "neutral") if own else None
        if s.get("count", 1) > 1 and not s.get("glyphs"):      # a small cluster of the drawing (three cells)
            return _e7_cluster(self.ctx, s, cx, cy, gw, gh, col)
        if not s.get("glyphs") or gs is None:
            bh = gw * g.h / g.w if g else gh       # its whole box, when it was measured without its empty bands
            t, b = _x8_blank(self.ctx, s, gw, bh) if gs is not None and not s.get("glyphs") else (0.0, 0.0)
            if (t or b) and abs(bh - t - b - gh) < .6:
                return _icon(self.ctx, s["glyph"], cx, cy - (t - b) / 2, gw, bh, color=col, pose=s.get("pose"))
            return _icon(self.ctx, s["glyph"], cx, cy, gw, gh, color=col, pose=s.get("pose"))
        # several drawings in one step: side by side on one centre line, each in its own colour and pose
        parts = self.parts(s, gs)
        named = any(d.get("label") for d in s["glyphs"])
        ih = gh - (self.cs * 1.25 + 1 if named else 0)
        x, y0, out = cx - gw / 2, cy - gh / 2, ""
        for j, (d, w, h) in enumerate(parts):
            dc = S.resolve_color(d["color"], self.st, "neutral") if d.get("color") else None
            body = _icon(self.ctx, d["glyph"], x + w / 2, y0 + ih / 2, w, h, color=dc, pose=d.get("pose"))
            if d.get("label"):
                body += self.doc.text(x + w / 2, y0 + ih + 1, d["label"], size=self.cs, baseline="top",
                                      color=self.m["cap"], eid=f"lbl-{s['id']}-g{j + 1}")
            out += (f'<g id="{esc(s["id"])}-g{j + 1}" class="sc-el sc-step-drawing" data-kind="drawing" '
                    f'data-glyph="{d["glyph"]}">{body}</g>')
            self.doc.box(f'{s["id"]}-g{j + 1}', x, y0 + (ih - h) / 2, w, h, kind="drawing", label=d.get("label", ""))
            x += w + .12 * gs * self.zf(self.ctx.scale(s["id"]))
        return out

    def number(self, n, x, y):
        st, doc = self.st, self.doc
        if self.num == "tint":
            return _x8_badge(doc, x - st.small_size * .4, y + st.small_size * .3, n, self.num_color)
        if self.num in ("circle", "badge"):
            return step_badge(doc, x - st.small_size * .4, y + st.small_size * .3, n, filled=self.num == "badge")
        if self.num == "none":
            return ""
        return doc.text(x, y + st.small_size * .5, str(n), size=st.small_size, anchor="end",
                        color=st.ink if self.m["quiet"] else st.muted, weight=None if self.m["plain"] else "bold")

    def n_of(self, s, auto):
        """The number a step carries: its own ("number": "2a", or false for none), or its place in the order."""
        if s.get("number") is False:
            return None
        return s.get("number") or auto

    # ---- a stage: a step that holds a row of small steps ("chain") under one heading and one number
    def stage(self, s, gs):
        """The measures of a stage drawn with icons gs across: its small steps' slots and the gap between them,
        its heading's lines, its width, and how far it reaches over and under the line its arrows run on."""
        ctx, fs = self.ctx, self.fs
        zs = max(self.gs_min * .8, gs * .8)
        gap = max(14.0, .42 * zs)
        items = [c for c in s["chain"] if not ctx.hidden(c["id"])]
        ws, capw, gaps = [], {}, []
        for j, c in enumerate(items):
            g_, w_, capw[c["id"]] = _x9_slot(self, c, j, zs, gap)
            gaps.append(g_)
            ws.append(w_)
        ws, gaps = _x9_columns(self, s, items, ws, gaps, zs, gap)
        for c, w_ in zip(items, ws):
            if c.get("blank"):
                capw[c["id"]] = w_
        row_w = sum(ws) + sum(gaps)
        style = str(s.get("heading_style") or self.hstyle or ("" if self.m["plain"] else "bold"))
        bold = "bold" in style if "weight" not in s else s["weight"] == "bold"
        ital = "italic" in style or bool(s.get("italic"))
        lbl = ctx.label(s["id"], s["label"])
        num = self.n_of(s, 1) is not None and self.num != "none"
        nw = self.st.small_size * 1.9 if num else 0.0
        bold = bold or bool(s.get("emphasis"))     # (measured as bold: a part of it is)
        lines = wrap(lbl, max(row_w, 12 * fs) - nw, fs, bold) if lbl else []
        hw = nw + max([measure(ln, fs, bold) for ln in lines] + [0])
        hh = max(len(lines) * fs * 1.2, self.st.small_size * 1.5 if num else 0)
        ih = max([self.size(c, zs)[1] for c in items if c["glyph"]]
                 + [self.label_h(c, capw[c["id"]]) for c in items if not c["glyph"] and not c.get("blank")]
                 + [fs * 2.4])
        sub_h = self.head_h(items, capw)
        up = _x8_stage_up(self, items, ws, gaps, capw, zs, ih, sub_h, hw, hh)
        # (the words stand close under their own drawing: a short one's words are beside a taller neighbour)
        down = max([ih / 2] + [self.size(c, zs)[1] / 2 + 2 + self.label_h(c, capw[c["id"]]) + 1
                               for c in items if c["glyph"]])
        return {"items": items, "ws": ws, "gaps": gaps, "capw": capw, "zs": zs, "row_w": row_w, "lines": lines,
                "hw": hw,
                "w": max(row_w, hw), "hh": hh, "ih": ih, "sub_h": sub_h, "up": up, "down": down,
                "bold": bold and not s.get("emphasis"), "italic": ital, "nw": nw}

    def draw_stage(self, s, cx, cy, gs, n=None, head_y=None):
        """A stage at (cx, cy): its heading (the number before it) over a row of small steps joined by thin
        arrows. The arrows into and out of the stage meet the row's ends on the line y = cy."""
        ctx, doc, st, fs = self.ctx, self.doc, self.st, self.fs
        M = self.stage(s, gs)
        cx, cy = ctx.at(s["id"], cx, cy)
        left = cx - M["w"] / 2
        x, prev = left, None
        for c, w, g_ in zip(M["items"], M["ws"], M["gaps"]):
            x += g_
            if c.get("blank"):                     # an empty place: the arrow to the next small step runs through
                x += w
                continue
            self.draw(c, x + w / 2, cy, w, M["zs"], M["ih"], M["capw"][c["id"]], n=None,
                      mode="under" if c["glyph"] else "text", head_h=M["sub_h"], head_w=M["capw"][c["id"]],
                      cls="sc-el sc-step sc-substep", close=True)
            if prev is not None and c.get("linked") is not False:
                a, b = self.at[prev][3] + 2.5, self.at[c["id"]][2] - 4
                cap = ctx.label(c["id"] + "-arrow", c.get("arrow", ""))
                out = (f'<path d="M{f(a)},{f(cy)} L{f(b)},{f(cy)}" {doc.line_paint(self.m["arrow"], st.line)} '
                       f'marker-end="{doc.marker("arrow", self.m["arrow"])}"/>')
                if cap:
                    out += self.caption((a + b) / 2, cy - 3 - self.caps * .4, cap, f"lbl-{c['id']}-arrow")
                doc.add("connectors", f'<g id="{esc(c["id"])}-arrow" class="sc-el sc-flow sc-subflow" '
                                      f'data-kind="flow">{out}</g>')
            prev = c["id"]
            x += w
        ids = [c["id"] for c in M["items"] if not c.get("blank")]
        r0 = min([self.at[i][2] for i in ids] + [left])
        r1 = max([self.at[i][3] for i in ids] + [left + M["row_w"]])
        top = min([self.ext[i][1] for i in ids] + [cy - M["ih"] / 2])
        bot = max([self.ext[i][3] for i in ids] + [cy + M["ih"] / 2])
        lbl = ctx.label(s["id"], s["label"])
        # the heading stands on the small steps under it: a taller one further along the row rises beside it
        body, hy = "", min([self.ext[i][1] for i in ids if self.ext[i][0] < left + M["hw"] + 3] or [top]) - 5 - M["hh"]
        if head_y is not None:                     # (its heading stands at the top of its block)
            hy = head_y
        if n is not None and M["nw"]:
            r = st.small_size * .72
            if self.num == "tint":
                body += _x8_badge(doc, left + r + .5, hy + M["hh"] / 2 if len(M["lines"]) < 2 else hy + fs * .6, n,
                                  self.num_color)
            elif self.num in ("circle", "badge"):
                body += step_badge(doc, left + r + .5, hy + M["hh"] / 2 if len(M["lines"]) < 2 else hy + fs * .6, n,
                                   filled=self.num == "badge")
            else:
                body += doc.text(left, hy + fs * .6, str(n), size=fs, anchor="start", weight="bold")
        if M["lines"]:
            body += _x8_emphasis(
                doc.text(left + M["nw"], hy + (M["hh"] - len(M["lines"]) * fs * 1.2) / 2, "\n".join(M["lines"]),
                         size=fs, anchor="start", baseline="top", lh=1.2, weight="bold" if M["bold"] else None,
                         italic=M["italic"], eid=f"lbl-{s['id']}"), M["lines"], s.get("emphasis"))
        doc.add("steps", f'<g id="{esc(s["id"])}" class="sc-el sc-step sc-stage" data-kind="step" data-glyph="" '
                         f'data-label="{esc(lbl)}">{body}</g>')
        y_up = min(hy, top) if M["hh"] else top
        self.core[s["id"]] = (r0, r1)
        self.ext[s["id"]] = (min(left, r0), y_up, max(left + M["w"], r1), bot)
        self.at[s["id"]] = (cx, cy, r0, r1)
        doc.box(s["id"], left, y_up, M["w"], max(M["hh"], 4.0), kind="step", label=lbl)

    def draw(self, s, cx, cy, w, gs, icon_h, capw, n=None, mode="under", head_h=0.0, head_w=None, cls="sc-el sc-step",
             head_y=None, close=False):
        """One step at (cx, cy) in a slot w wide. mode "under": the icon with its label under it (icon_h: the
        row's icon height, so the labels of a row start on one line); "text": words alone, centred; "beside":
        the words at the left of the slot and the icon at its right (an input, drawn small). head_h: the height
        of the row's headings when labels go over the icons (on a pale grey bar, or plain). head_y: the top of
        the heading when the headings of the figure stand in one row along its top ("heading_row": "top")."""
        ctx, doc, m, fs = self.ctx, self.doc, self.m, self.fs
        cx, cy = ctx.at(s["id"], cx, cy)
        lbl = ctx.label(s["id"], s["label"])
        ds = self.ds
        bold, ital = self.b(s), bool(s.get("italic"))
        weight = "bold" if bold else None
        body, num = "", ""
        hw = head_w or capw                        # a heading's width: the free width up to its neighbours'
        if mode == "under":
            gw, gh = self.size(s, gs)
            body = self.icon(s, cx, cy, gw, gh, gs)
            ly = cy + icon_h / 2 + 3
            if close:                              # in a stage's row: the words close under their own drawing
                ly = cy + gh / 2 + 2
            y_up = cy - (gh if close else max(gh, icon_h)) / 2
            if lbl and head_h and self.over(s):    # the label as a heading over the icon
                hy = cy - icon_h / 2 - 4 - head_h
                if head_y is not None:             # one row of headings along the top of the figure
                    hy = head_y
                elif self.head != "bar" and s.get("label_side") == "above":      # asked for this step: the words
                    head_h = len(wrap(lbl, hw, fs, bold)) * fs * 1.2            # stand on its own drawing
                    hy = cy - gh / 2 - 3 - head_h
                if self.head == "bar":             # (the bar keeps its column's width whatever the caption uses,
                    lw_ = max(measure(ln, fs, bold) for ln in wrap(lbl, hw - 6, fs, bold))     # and holds its words)
                    hw = max(hw, lw_ * max(.72, min(1.0, hw / max(lw_, 1))) + 5)
                    body = (f'<rect class="sc-heading-bar" x="{f(cx - hw / 2)}" y="{f(hy)}" width="{f(hw)}" '
                            f'height="{f(head_h)}" fill="{"#D5D5D5" if self.st.fill != "none" else self.st.bg}"'
                            + (f' stroke="{self.st.ink}" stroke-width="{f(self.st.line)}"' if self.st.fill == "none"
                               else "") + '/>') + body
                hcol = "#1A1A1A" if self.head == "bar" and self.st.fill != "none" else self.st.ink
                hl = wrap(lbl, hw - (6 if self.head == "bar" else 0), fs, bold)
                body += _x8_emphasis(doc.text(cx, hy + head_h / 2, "\n".join(hl), color=hcol, size=fs, max_w=hw,
                                              eid=f"lbl-{s['id']}", weight=weight, lh=1.2, italic=ital),
                                     hl, s.get("emphasis"))
                y_up = hy
            elif lbl:
                body += _x8_emphasis(doc.text(cx, ly, lbl, size=fs, max_w=capw, eid=f"lbl-{s['id']}",
                                              baseline="top", weight=weight, italic=ital),
                                     wrap(lbl, capw, fs, bold), s.get("emphasis"))
                ly += len(wrap(lbl, capw, fs, bold)) * fs * 1.18 + 1
            if s.get("detail"):
                body += _n_italic(doc.text(cx, ly, s["detail"], size=ds, color=m["detail"], max_w=capw,
                                           baseline="top"), s["detail"])
                ly += len(wrap(s["detail"], capw, ds)) * ds * 1.18
            if n is not None:
                num = self.number(n, cx - gw / 2 - 1, cy - gh / 2)
            tail = self.tail(s)
            outs = s.get("outputs") or [] if tail else []
            osz = self.out_size()
            for j, o in enumerate(outs):           # the names of what leaves the icon, at its outlets
                oy = cy + ((j / (len(outs) - 1) - .5) * min(max(gh * .78, osz * 2.6), len(outs) * osz * 2.4)
                           if len(outs) > 1 else gh * .3)
                if abs(oy - cy) < osz * .75:       # the arrow to the next step leaves at mid-height
                    oy = cy + osz * .85
                body += doc.text(cx + gw / 2 + 2, oy, o, size=osz, anchor="start", color=m["cap"],
                                 eid=f"lbl-{s['id']}-out{j + 1}", cls="sc-label sc-outlet")
            tw = max(self.text_w(s, capw), gw, hw if head_h and self.head == "bar" else 0)
            if head_h and lbl and self.head != "bar" and self.over(s):
                tw = max([tw] + [measure(ln, fs, bold) for ln in wrap(lbl, hw, fs, bold)])
            self.core[s["id"]] = (cx - gw / 2, cx + gw / 2)
            self.ext[s["id"]] = (cx - tw / 2, y_up, max(cx + tw / 2, cx + gw / 2 + tail), ly)
            self.at[s["id"]] = (cx, cy, cx - max(w, gw) / 2, max(cx + max(w, gw) / 2, cx + gw / 2 + tail))
            doc.box(s["id"], cx - gw / 2, cy - gh / 2, gw, gh, kind="step", label=lbl)
        else:
            isz = gs if mode == "beside" and s.get("glyph") else 0
            lim = capw
            l1 = wrap(lbl, lim, fs, bold) if lbl else []
            l2 = wrap(s["detail"], lim, ds) if s.get("detail") else []
            th = len(l1) * fs * 1.2 + len(l2) * ds * 1.2
            tw = max([measure(ln, fs, bold) for ln in l1] + [measure(ln, ds) for ln in l2] + [0])
            left = cx - w / 2
            tx, anchor = (left, "start") if mode == "beside" else (cx, "middle")
            ty = cy - th / 2
            rw, rh = self.ring(s, tw, th) if mode == "text" else (0.0, 0.0)
            if rw:                                 # the words inside an outline: a circle, a box or a pill
                sw_ = max(self.st.line, .6)
                own = ctx.o(s["id"]).get("color") or s.get("color")
                edge = ctx.color(s["id"], s.get("color"), "neutral") if own else self.st.ink
                rx_ = rh / 2 if s["shape"] != "box" else 0
                body += (f'<rect class="sc-outline" x="{f(cx - rw / 2)}" y="{f(cy - rh / 2)}" width="{f(rw)}" '
                         f'height="{f(rh)}" rx="{f(rx_)}" fill="{self.st.bg}" stroke="{edge}" '
                         f'stroke-width="{f(sw_)}"/>')
            if l1:
                body += _x8_emphasis(doc.text(tx, ty, "\n".join(l1), size=fs, eid=f"lbl-{s['id']}", baseline="top",
                                              weight=weight, anchor=anchor, lh=1.2, italic=ital),
                                     l1, s.get("emphasis"))
            if l2:
                body += _n_italic(doc.text(tx, ty + len(l1) * fs * 1.2, "\n".join(l2), size=ds, color=m["detail"],
                                           baseline="top", anchor=anchor, lh=1.2), s["detail"])
            if isz:                                # (a source drawn larger keeps clear of its words)
                gw, gh = fit_glyph(s["glyph"], isz * ctx.scale(s["id"]))
                body += self.icon(s, cx + w / 2 - max(isz, gw) / 2, cy, gw, gh)
                isz = max(isz, gh)
            if n is not None and self.num != "none":
                num = self.number(n, (left if mode == "beside" else cx - max(tw, rw) / 2) - 2,
                                  min(ty, cy - rh / 2) - 1)
            h = max(th, isz, rh)
            tw = max(tw, rw)
            self.ext[s["id"]] = (left if mode == "beside" else cx - tw / 2, cy - h / 2,
                                 cx + w / 2 if mode == "beside" else cx + tw / 2, cy + h / 2)
            self.at[s["id"]] = (cx, cy, self.ext[s["id"]][0], self.ext[s["id"]][2])
            self.core[s["id"]] = (self.ext[s["id"]][0], self.ext[s["id"]][2])
            doc.box(s["id"], self.ext[s["id"]][0], cy - h / 2, self.ext[s["id"]][2] - self.ext[s["id"]][0], h,
                    kind="step", label=lbl)
        doc.add("steps", f'<g id="{esc(s["id"])}" class="{cls}" data-kind="step" data-glyph="{s["glyph"]}" '
                         f'data-label="{esc(lbl)}">{num}{body}</g>')

    def caption(self, x, y, text, eid, halo=False):
        st, m = self.st, self.m
        lines = self.cap_lines(text)               # (over its arrow: more lines stand higher)
        return self.doc.text(x, y - (len(lines) - 1) * self.caps * 1.18 / 2, "\n".join(lines), size=self.caps,
                             color=m["cap"], italic=m["cap_italic"], eid=eid, halo=st.bg if halo else None)

    def arrow(self, sid, a, b, y, cap=""):
        """The arrow into step sid along one row, from x=a to x=b: a hairline with its caption over it, or a
        block arrow with the caption inside."""
        doc, st, m = self.doc, self.st, self.m
        self.arr[sid] = (a, y - (self.cap_h(cap) + 4 if cap else 2), b, y + 2)
        if self.block and (self.tone or self.cap_over):
            return (f'<g id="{esc(sid)}-arrow" class="sc-el sc-flow sc-block-arrow" data-kind="flow">'
                    + _e7_block_arrow(doc, a, b, y, self.bh, cap, f"lbl-{sid}-arrow", self.caps if self.cap_over
                                      else self.cs, self.tone, self.cap_over) + '</g>')
        if self.block:
            return (f'<g id="{esc(sid)}-arrow" class="sc-el sc-flow sc-block-arrow" data-kind="flow">'
                    + block_arrow(doc, a, b, y, self.bh, cap, eid=f"lbl-{sid}-arrow", size=self.cs) + '</g>')
        out = (f'<path d="M{f(a)},{f(y)} L{f(b)},{f(y)}" {doc.line_paint(m["arrow"], st.line)} '
               f'marker-end="{doc.marker("arrow", m["arrow"])}"/>')
        if cap:
            out += self.caption((a + b) / 2, y - 3 - self.caps * .4, cap, f"lbl-{sid}-arrow")
        return f'<g id="{esc(sid)}-arrow" class="sc-el sc-flow" data-kind="flow">{out}</g>'

    def brackets(self, spec):
        """Brackets that gather steps under one label: under or over a run of steps (from the first icon to the
        last, not out to their words), or beside a stack of them. Two on one side over the same steps are nested:
        the narrower one next to the steps, the wider one outside it. Returns (top, bottom) of what was drawn,
        or None."""
        doc, st, m, ctx = self.doc, self.st, self.m, self.ctx
        size = self.fs if m["plain"] else self.cs
        lo = hi = None
        todo = []
        for b in spec.get("brackets") or []:
            ids_ = [i for i in b["steps"] if i in self.ext]
            if ctx.hidden(b["id"]) or not ids_:
                continue
            ex = [self.ext[i] for i in ids_]
            arrs = [self.arr[i] for i in ids_ if i in self.arr] if b.get("span") == "arrows" else []
            if arrs and b["side"] in ("below", "above"):       # over the arrows into its steps and their words
                todo.append((b, min(a_[0] for a_ in arrs), min(a_[1] for a_ in arrs), max(a_[2] for a_ in arrs),
                             max(a_[3] for a_ in arrs)))
                continue
            if b["side"] in ("below", "above"):
                lf, r = min(self.core[i][0] for i in ids_), max(self.core[i][1] for i in ids_)
                if len(ids_) == 1:                 # over one step: as wide as the step with its words, not a tick
                    lf, r = min(lf, ex[0][0]), max(r, ex[0][2])
                if r - lf < 14:
                    lf, r = (lf + r) / 2 - 7, (lf + r) / 2 + 7
            else:
                lf, r = min(e[0] for e in ex), max(e[2] for e in ex)
            todo.append((b, lf, min(e[1] for e in ex), r, max(e[3] for e in ex)))
        todo.sort(key=lambda t_: t_[3] - t_[1])
        done = []                                  # (side, left, right, top, bottom) of the brackets drawn
        for b, lf, t, r, bt in todo:
            lbl = ctx.label(b["id"], b["label"])
            tick = 3 * self.k
            side = b["side"]
            if side in ("below", "above"):
                lines = wrap(lbl, max(r - lf + self.gap, 60), size) if lbl else []
                th = len(lines) * size * 1.2
                tw = max([measure(ln, size) for ln in lines] + [0])
                det = wrap(b["detail"], max(r - lf + self.gap, 60), size) if b.get("detail") else []
                dh = len(det) * size * 1.2 + 1 if det else 0.0      # a second line inside the bracket
                tw = max([tw] + [measure(ln, size) + 9 for ln in det])
                if tw > r - lf and det:            # (the bracket is as wide as the words inside it)
                    lf, r = (lf + r - tw) / 2, (lf + r + tw) / 2
                bl, brt = min(lf, (lf + r - tw) / 2), max(r, (lf + r + tw) / 2)
                for sd, l2, r2, t2, b2 in done:    # outside a bracket already over these steps
                    if sd == side and l2 < brt + 2 and bl < r2 + 2:
                        t, bt = min(t, t2 - 1), max(bt, b2 + 1)
                if b.get("line") is False:         # no line: the words alone, a heading for the group
                    tick = -2.0
                if side == "below":
                    y = bt + 3 + (max(tick, dh) if dh else tick)
                    body = hbracket(doc, lf, r, y, below=True, tick=tick, color=m["arrow"], w=st.line)
                    y0, y1 = bt + 3, y + 2 + th
                    ty, dy = y + 2, y - dh
                else:
                    y = t - 3 - (max(tick, dh) if dh else tick)
                    body = hbracket(doc, lf, r, y, below=False, tick=tick, color=m["arrow"], w=st.line)
                    y0, y1 = y - 2 - th, t - 3
                    ty, dy = y - 2 - th, y + 1.5
                if b.get("line") is False:
                    body = ""
                if det:
                    body += doc.text((lf + r) / 2, dy, "\n".join(det), size=size, color=m["cap"], baseline="top",
                                     eid=f"lbl-{b['id']}-detail", lh=1.2)
                if lines:
                    body += doc.text((lf + r) / 2, ty, "\n".join(lines), size=size, color=m["cap"], baseline="top",
                                     eid=f"lbl-{b['id']}", lh=1.2)
                box = (lf, y0, r - lf, y1 - y0)
                done.append((side, bl, brt, y0, y1))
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

    def right(self, spec):
        """The right edge of everything drawn: steps with their words, and brackets."""
        bs = [self.doc.boxes[b["id"]] for b in spec.get("brackets") or [] if b["id"] in self.doc.boxes]
        return max([e[2] for e in self.ext.values()] + [b["x"] + b["w"] for b in bs])

    def bracket_room(self, spec, col):
        """The height brackets will need (over, under) a row of steps. col: {step id: its place in the row};
        brackets on one side whose runs of steps overlap are nested, and their heights add up."""
        size = self.fs if self.m["plain"] else self.cs
        room, placed = {"above": 0.0, "below": 0.0}, []
        bs = [(b, [col[i] for i in b["steps"] if i in col]) for b in spec.get("brackets") or []
              if b["side"] in room]
        for b, at in sorted([x for x in bs if x[1]], key=lambda x: max(x[1]) - min(x[1])):
            h = 3 + 3 * self.k + 2 + (size * 1.2 * (1 + len(b["label"]) // 40) if b["label"] else 0) + 2
            h += size * 1.2 if b.get("detail") else 0
            base = max([d for sd, a2, z2, d in placed if sd == b["side"] and a2 <= max(at) and min(at) <= z2] + [0])
            placed.append((b["side"], min(at), max(at), base + h))
            room[b["side"]] = max(room[b["side"]], base + h)
        return room["above"], room["below"]


SHORT_CHAIN = 7        # a chain of up to this many steps is kept in one row while its type can be read
FLOOR = .72            # how small the type of a tight row may be set, as a share of the label size


def _note(doc, text):
    """Say something about the drawing in the result's notes (render collects doc.notes)."""
    doc.notes = getattr(doc, "notes", None) or []
    if text not in doc.notes:
        doc.notes.append(text)


def _steps(ctx, spec, x0, x1, top, k, W, align="center"):
    """A chain of steps: icons in a row, short equal arrows between them, labels under. A short chain (up to
    SHORT_CHAIN steps) stays in one row at any size: when the row is too long its arrows are shortened and its
    icons made smaller, and then its type is set smaller, down to FLOOR of the label size. Only a chain that
    does not fit even so (or a longer one) wraps into rows read left to right, top to bottom, and a note says
    how to avoid it."""
    doc, st = ctx.doc, ctx.st
    steps = [s for s in spec.get("steps", []) if not ctx.hidden(s["id"])]
    if not steps:
        return _empty(x0, x1, top)
    if any("from" in s for s in steps):
        return _graph(ctx, spec, steps, x0, x1, top, k, W, align)
    if any(s.get("chain") for s in steps):         # a stage (a row of small steps in one step) is laid out as a graph
        steps = [dict(s, **{"from": [steps[i - 1]["id"]] if i else []}) for i, s in enumerate(steps)]
        return _graph(ctx, spec, steps, x0, x1, top, k, W, align)
    F = _Flow(ctx, spec, steps, k, W)
    m = F.m
    A = x1 - x0

    def tails(row):
        return sum(F.tail(s) for s in row)

    def icons_only(row):
        """A row of icons with their words under (or over) them: spaced by the icons, not by the words."""
        return len(row) > 1 and all(s["glyph"] for s in row) and F.head != "bar" and not tails(row)

    def slots(row, gs):
        """(the width of each step's slot, the gap between slots, the room its words need past the row's ends).
        In a row of icons the slots are the icons and every arrow has one length: where two neighbours' longest
        words need more room between them, all the arrows are that much longer, so the spacing stays even
        whatever one step says. Otherwise a step's slot is as wide as its words."""
        g = F.gap_at(gs)
        if icons_only(row):
            ws = [max(F.size(s, gs)[0], .5 * gs) for s in row]
            nd = [F.need(s) for s in row]
            g = max([g] + [(nd[i] + nd[i + 1] - ws[i] - ws[i + 1]) / 2 + 6 for i in range(len(row) - 1)])
            return ws, g, [max(0.0, (nd[i] - ws[i]) / 2 - (g - 10) / 2) for i in (0, -1)]
        out = []
        for s in row:
            if not s["glyph"]:
                out.append(max(F.text_w(s, F.words()), 10.0))
                continue
            gw, _ = F.size(s, gs)
            out.append(max(gw, .5 * gs, F.need(s) - g + 10))
        return out, g, [0.0, 0.0]

    def fit(row, wrapped):
        gs = F.gs_cap
        while gs >= F.gs_min:
            ws, g, ends = slots(row, gs)               # a label may run (g - 10) / 2 past its slot at each end;
            room = A - (g - 10) - (g * .9 if wrapped else 0)          # a wrapped chain needs room to turn
            if sum(ws) + g * (len(row) - 1) + tails(row) + sum(ends) <= room:
                return gs
            gs *= .95
        return None

    n = len(steps)
    best = None
    one = fit(steps, False)
    if one is None and any(ctx.scale(s["id"]) > 1 for s in steps):      # drawings asked larger give way first
        for F.zq in (.8, .6, .4, .2, 0.0):
            one = fit(steps, False)
            if one is not None:
                break
        else:
            F.zq = 1.0 if n > SHORT_CHAIN else 0.0
    if one is None and n <= SHORT_CHAIN:           # a short chain: drawn tighter before it is wrapped
        q_min = max(FLOOR, min(1.0, 5.05 / (F.cs * getattr(doc, "scale", 1))))      # and never under 5 pt in print
        for q in (1.0, .93, .86, .79, FLOOR):
            F.tighten(max(q, q_min))
            one = fit(steps, False)
            if one is not None:
                break
        else:
            F.tighten(None)
    for nrows in range(1, n + 1):
        per = math.ceil(n / nrows)
        chunks = [steps[i:i + per] for i in range(0, n, per)]
        sizes = [one] if nrows == 1 else [fit(c, len(chunks) > 1) for c in chunks]
        if all(sizes) or per == 1:
            best = (chunks, min(z or F.gs_min for z in sizes))
            break
    chunks, gs = best
    if len(chunks) > 1:
        _note(ctx.doc, f"steps: {n} steps do not fit in one row on this page and are drawn in {len(chunks)} rows; "
                    "a lower size.scale, a wider size.preset or shorter labels keeps a chain in one row")
    g = F.gap = max(slots(c, gs)[1] for c in chunks)          # one arrow length for every row
    over = (g - 10) / 2
    y = top + (st.small_size * 1.4 if F.captions and not F.block else 2)
    row_bottom, nodes = [], []                         # nodes: (step, cx, cy, w, row, icon_h, capw, head_h)
    for r, row in enumerate(chunks):
        ws, gr, ends = slots(row, gs)
        even = icons_only(row)
        total = sum(ws) + gr * (len(row) - 1) + tails(row)
        if len(chunks) > 1:
            xa = x0 + over + g * .45
        elif align == "left":
            xa = x0 + over * (0 if total + over <= A else 0)
        elif align == "right":
            xa = x1 - total
        else:
            xa = x0 + (A - total) / 2
        xa = max(x0 + ends[0], min(xa, x1 - total - ends[1]))
        b_over, b_under = F.bracket_room(spec, {s["id"]: j for j, s in enumerate(row)})
        y += b_over
        icon_h = max([F.size(s, gs)[1] for s in row if s["glyph"]] + [0])
        icon_h = icon_h or F.fs * 2.4
        hw, x, cxs = {s["id"]: max(w + g - 10, 20) for s, w in zip(row, ws)}, xa, {}
        for s, w in zip(row, ws):
            cxs[s["id"]] = x + w / 2
            x += w + gr + F.tail(s)
        edges = xa - over - ends[0], x - gr - F.tail(row[-1]) + over + ends[1]
        if F.head != "bar" and any(s["glyph"] and F.over(s) for s in row):
            # a heading uses the free width up to its neighbours' headings
            hw.update(F.head_fit([(s["id"], cxs[s["id"]], ctx.label(s["id"], s["label"])
                                   if s["glyph"] and F.over(s) else "")
                                  for s in row], min(x0, edges[0]), max(x1, edges[1]))
                      or F.head_widths([(s["id"], cxs[s["id"]]) + (F.line_w(s, True) if s["glyph"] else (w, w))
                                        for s, w in zip(row, ws)], *edges))
        cw_ = {s["id"]: max(w + g - 10, 20) for s, w in zip(row, ws)}
        if even and not tails(row):                # and so does what is written under an icon
            cw_ = F.head_widths([(s["id"], cxs[s["id"]]) + F.line_w(s) for s in row], *edges)
        head_h = F.head_h(row, hw)
        y += _x8_head_room(F, row, gs, icon_h, head_h, hw)
        cy = y + icon_h / 2
        lab_h = 0
        for s, w in zip(row, ws):
            capw = cw_[s["id"]]
            if s["glyph"]:
                lab_h = max(lab_h, F.label_h(s, capw))
            nodes.append((s, cxs[s["id"]], cy, w, r, icon_h, capw, head_h, hw[s["id"]]))
        row_bottom.append(cy + icon_h / 2 + 3 + lab_h + b_under)
        y = row_bottom[-1] + 14 * k + (st.small_size * 1.3 if F.captions else 0)
    prev = None
    for i, (s, cx, cy, w, r, icon_h, capw, head_h, head_w) in enumerate(nodes):
        F.draw(s, cx, cy, w, gs, icon_h, capw, n=F.n_of(s, i + 1), mode="under" if s["glyph"] else "text",
               head_h=head_h, head_w=head_w)
        cx, cy, left, right = F.at[s["id"]]
        cap = ctx.label(s["id"] + "-arrow", s.get("arrow", ""))
        if prev is not None and s.get("linked") is not False:
            px, py, pleft, pright, prow = prev
            pad = 4 if F.block else 3
            if r == prow:
                doc.add("connectors", F.arrow(s["id"], pright + pad, left - pad - (0 if F.block else 1.5), cy, cap))
            else:        # a carriage return: right, down under the captions, back left, down into the next row
                yr = row_bottom[prow] + 7 * k + (st.small_size * 1.2 if cap else 0)
                xr = min(pright + g * .45, W - MARGIN / 2)
                xl = max(left - g * .45, MARGIN / 2)
                pts = [(pright + 3, py), (xr, py), (xr, yr), (xl, yr), (xl, cy), (left - 4.5, cy)]
                out = (f'<path d="{poly_path(pts, 4 * k)}" {doc.line_paint(m["arrow"], st.line)} '
                       f'marker-end="{doc.marker("arrow", m["arrow"])}"/>')
                if cap:
                    out += F.caption((xl + xr) / 2, yr - 3 - st.small_size * .4, cap, f"lbl-{s['id']}-arrow",
                                     halo=True)
                doc.add("connectors", f'<g id="{esc(s["id"])}-arrow" class="sc-el sc-flow sc-return" '
                                      f'data-kind="flow">{out}</g>')
        prev = (cx, cy, left, right, r)
    drawn = F.brackets(spec)
    bottom = max([row_bottom[-1] + 2] + ([drawn[1] + 2] if drawn else []))
    first, last = F.at[steps[0]["id"]], F.at[steps[-1]["id"]]
    return {"mid": first[1], "top": min([top] + ([drawn[0] - 2] if drawn else [])), "bottom": bottom, "rows": {},
            "entry": (first[2] - 2, first[1]), "axis": False, "sample_rows": {},
            "read_mid": last[1], "row_end": x1, "exit": (last[3] + 4, last[1]),
            "exits": [(last[3] + 4, last[1])], "right": F.right(spec)}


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
    mode = {s["id"]: ("chain" if s.get("chain") else
                      "beside" if s.get("source") and not (s["glyph"] and s.get("label_side")) else
                      ("under" if s["glyph"] else "text")) for s in steps}
    stacked = max(len([s for s in c if mode[s["id"]] == "under"]) for c in cols)
    fans = [any(len(src[s["id"]]) > 1 or len(kids[u]) > 1 for s in col for u in src[s["id"]]) for col in cols]
    rep_ = _x8_repeat_heads(ctx, cols, src, kids, mode)        # {a stage: the arms whose first small step it repeats}
    rep_kids = {k_ for ks_ in rep_.values() for k_ in ks_}
    F.peers = {s["id"]: [o for o in col if o is not s and mode[o["id"]] == "chain"]
               for col in cols for s in col if mode[s["id"]] == "chain"}
    F.snug = _x9_snug(ctx, rep_, by)

    def cap_need(col):                             # the room the captions on the arrows into a column ask for
        caps = [c for s in col for c in [ctx.label(s["id"] + "-arrow", s.get("arrow", ""))] +
                list((s.get("from_labels") or {}).values())]
        w = max([F.cap_w(c) for c in caps] + [0])
        if w and F.caps > st.small_size:           # at the label size the arrow is longer than its words
            w = w * 1.25 + (5 + 3 * k if any(s.get("join") == "bracket" for s in col) else 0)
        return w + F.cap_room + (10 if any(s.get("from_labels") for s in col) else 0) if w else 0
    needs = [cap_need(col) for col in cols]

    tails = [max(F.tail(s) for s in col) for col in cols]      # names at the outlets of a column's icons

    def gaps_at(gs):                               # arrows that fan get a little more run
        return [max(F.gap_at(gs) * .5, 10.0) if all(s["id"] in rep_kids for s in cols[i]) else
                max(F.gap_at(gs) * (1.25 if fans[i] else 1), needs[i]) + tails[i - 1] for i in range(1, len(cols))]

    def small_icon(gs):
        return max(2.4 * fs, min(.5 * gs, 4.5 * fs))

    def gz(s, gs):                                 # the box a step's drawing is fitted in: an input's is small
        return small_icon(gs) if s.get("source") else gs

    def widths(gs):
        g = F.gap_at(gs)
        out = []
        for col in cols:
            ws = []
            for s in col:
                if mode[s["id"]] == "chain":
                    ws.append(max([F.stage(s, gs)["w"]] + ([sum(_x8_repeat_w(F, s, rep_, by, gs))]
                                                           if s["id"] in rep_ else [])))
                elif mode[s["id"]] == "under":
                    ws.append(max(F.size(s, gz(s, gs))[0], .5 * gz(s, gs), F.need(s) - g + 10))
                else:
                    tw = F.text_w(s, F.words())
                    iw = max([max(small_icon(gs), fit_glyph(c["glyph"], small_icon(gs) * ctx.scale(c["id"]))[0])
                              for c in col if mode[c["id"]] == "beside" and c["glyph"]] + [0])
                    ws.append(tw + (max(iw, small_icon(gs)) + 5 if any(mode[c["id"]] == "beside" for c in col) else 0))
                    # (an input drawn larger keeps clear of its words)
            out.append(max(ws))
        return out
    cap = F.gs_cap if stacked < 3 else max(F.gs_min, min(F.gs_cap, .5 * W / stacked - 3 * fs))
    gs = cap
    while gs > F.gs_min and sum(widths(gs)) + sum(gaps_at(gs)) > A - (F.gap_at(gs) - 10):
        gs *= .95
    if any(ctx.scale(c["id"]) > 1 or float(c.get("size") or 1) > 1
           for s in steps for c in [s] + (s.get("chain") or [])):
        while F.zq > 0 and sum(widths(gs)) + sum(gaps_at(gs)) > A - (F.gap_at(gs) - 10):
            F.zq = max(0.0, F.zq - .1)             # drawings asked larger give way before the row leaves the page
    g = F.gap = F.gap_at(gs)
    gaps = gaps_at(gs)
    cw = widths(gs)
    icon_col = [all(mode[s["id"]] == "under" for s in col) for col in cols]
    wu = max([w for w, ic in zip(cw, icon_col) if ic] + [0])           # even spacing when there is room
    ev = [wu if ic else w for w, ic in zip(cw, icon_col)]
    if sum(ev) + sum(gaps) <= A - (g - 10):
        cw = ev
    total = sum(cw) + sum(gaps)
    if total > A + 1 and x0 + total > W - MARGIN:  # the arms do not fit the page even with the smallest icons
        doc.tight = "the branching workflow"       # (render then steps an enlarged figure down, and says so)
        if (getattr(doc, "scale", 1) or 1) <= 1.001:
            _note(doc, "steps: the branching workflow is wider than this page; a wider size.preset, shorter labels "
                       "or fewer steps in an arm keep it on the page")
    xa = x0 if align == "left" else (x1 - total if align == "right" else x0 + (A - total) / 2)
    over0, over1 = [max([(F.text_w(s, max(cw[i] + g - 10, 20)) - cw[i]) / 2
                         for s in cols[i] if mode[s["id"]] == "under"] + [0])
                    for i in (0, -1)]              # how far the end columns' labels run past their icons
    xa = max(x0 + over0, min(xa, x1 - total - over1 - tails[-1]))
    colx, x = [], xa
    for i, w in enumerate(cw):
        colx.append(x + w / 2)
        x += w + (gaps[i] if i < len(gaps) else 0)
    icon_h = max([F.size(s, gs)[1] for s in steps if mode[s["id"]] == "under" and not s.get("source")]
                 + [0]) or fs * 2.4
    # an input drawn over or under its name keeps its own height; the other icons share the row's
    ih = {s["id"]: F.size(s, gz(s, gs))[1] if s.get("source") and mode[s["id"]] == "under" else icon_h for s in steps}
    stages = {s["id"]: F.stage(s, gs) for s in steps if mode[s["id"]] == "chain"}
    up, down, capw = {}, {}, {}
    for li, col in enumerate(cols):
        for s in col:
            if mode[s["id"]] == "under":
                capw[s["id"]] = max(cw[li] + g - 10, 20)
    hw = dict(capw)
    if not spec.get("brackets"):                   # (a bracket's words stand in the room beside a caption)
        _e7_caption_widths(F, cols, colx, cw, g, mode, capw)
    hrow = _e7_heading_row(spec, F, cols, mode)    # the headings as one row along the top of the figure
    if F.head != "bar" and any(mode[s["id"]] == "under" and F.over(s) for s in steps):
        # a heading uses the free width up to its neighbours' headings
        longest = [max([ctx.label(s["id"], s["label"]) for s in col if mode[s["id"]] == "under" and F.over(s)] + [""],
                       key=lambda t_: measure(t_, fs, F.bold)) for col in cols]
        nat = [measure(longest[li], fs, F.bold) if icon_col[li] else cw[li] for li in range(len(cols))]
        edges = colx[0] - cw[0] / 2 - (g - 10) / 2, colx[-1] + cw[-1] / 2 + (g - 10) / 2
        hcol = F.head_fit([(li, colx[li], longest[li]) for li in range(len(cols))], min(x0, edges[0]),
                          max(x1, edges[1])) or F.head_widths([(li, colx[li], nat[li], 0) for li in range(len(cols))],
                                                              *edges)
        hw = {s["id"]: hcol[li] for li, col in enumerate(cols) for s in col}
    head_h = F.head_h([s for s in steps if mode[s["id"]] == "under"], hw)
    for li, col in enumerate(cols):
        for s in col:
            i = s["id"]
            if mode[i] == "chain":
                capw[i] = stages[i]["w"]
                up[i], down[i] = stages[i]["up"], stages[i]["down"]
                if i in rep_ and stages[i]["hh"]:  # (its heading stands at the top of its block, not on its row)
                    up[i] -= stages[i]["hh"] + 5
            elif mode[i] == "under":
                own_h = len(wrap(ctx.label(i, s["label"]), hw.get(i, capw[i]), fs, F.b(s))) * fs * 1.2 \
                    if s.get("label_side") == "above" and F.head != "bar" else head_h
                up[i] = ih[i] / 2 + (own_h + 4 if head_h and s["label"] and F.over(s) else 0)
                if i in hrow:                      # its heading stands in the row at the top, not on its drawing
                    up[i] = ih[i] / 2
                down[i] = ih[i] / 2 + 3 + F.label_h(s, capw[i])
            else:
                capw[i] = F.words()
                h = max(F.label_h(s, capw[i]), fit_glyph(s["glyph"], small_icon(gs) * max(1.0, ctx.scale(i)))[1]
                        if mode[i] == "beside" and s["glyph"] else 0)
                up[i] = down[i] = h / 2
    if F.compact:                                  # words on several lines over an arrow need the room over its row
        for s in steps:
            cap = ctx.label(s["id"] + "-arrow", s.get("arrow", ""))
            if cap and len(src[s["id"]]) == 1:
                up[s["id"]] = max(up[s["id"]], F.cap_h(cap) + 4)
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
                if i in rep_kids:                 # the rows of a compact block: as close as the next heading allows
                    pitch = max(down[a_] + up[b_] for a_, b_ in zip(sibs, sibs[1:])) + vgap * .5
                want[i] = ypos[ps[0]] + (sibs.index(i) - (len(sibs) - 1) / 2) * pitch
            else:
                want[i] = sum(ypos[u] for u in ps) / len(ps)
        order = sorted(col, key=lambda s: want[s["id"]])       # stable: the spec's order where nothing decides
        pos, prev_b = {}, None
        for s in order:
            i = s["id"]
            yv = want[i] if prev_b is None else max(want[i], prev_b + vgap * (.5 if i in rep_kids else 1) + up[i])
            pos[i] = yv
            prev_b = yv + down[i]
        shift = sum(want.values()) / len(col) - sum(pos.values()) / len(col)
        for i in pos:
            ypos[i] = pos[i] + shift
    for li in range(len(cols) - 2, -1, -1):        # back through the columns: an arm runs level along its row
        col = sorted(cols[li], key=lambda s: ypos[s["id"]])
        want = {}
        for s in col:
            ks = kids[s["id"]]
            want[s["id"]] = ypos[ks[0]] if len(ks) == 1 and len(src[ks[0]]) == 1 else ypos[s["id"]]
        prev_b = None
        for s in col:
            i = s["id"]
            ypos[i] = want[i] if prev_b is None else max(want[i], prev_b + vgap * (.5 if i in rep_kids else 1) + up[i])
            prev_b = ypos[i] + down[i]
    b_over, _ = F.bracket_room(spec, dict(layer))
    y_min = min(ypos[i] - up[i] for i in ypos)
    if hrow:                                       # the row of headings: level with the top of the tallest column
        y_min = min([y_min] + [ypos[i] - ih[i] / 2 - 4 - head_h for i in hrow])
    b_over = _x9_over_room(spec, b_over, {i: ypos[i] - up[i] for i in ypos}, y_min)
    # (words on the arrows stand over the line of a row: under the top of a figure whose drawings rise over it)
    c_over = max(2.0, st.small_size * 1.4 - (min(ypos.values()) - y_min)) if F.captions and not F.block else 2
    off = top + b_over + c_over - y_min
    number, late = 0, []
    for li, col in enumerate(cols):
        for s in col:
            i = s["id"]
            number += 0 if s.get("source") or s.get("number") is not None else 1
            if i in rep_:                          # (drawn after its arms: its heading stands level with theirs)
                late.append((s, li, F.n_of(s, number)))
                continue
            if mode[i] == "chain":                 # a stage stands at the left of its column: the rows line up
                F.draw_stage(s, colx[li] - cw[li] / 2 + stages[i]["w"] / 2, ypos[i] + off, gs, n=F.n_of(s, number))
                continue
            F.draw(s, colx[li], ypos[i] + off, cw[li], gz(s, gs), ih[i],
                   capw[i], n=None if s.get("source") else F.n_of(s, number), mode=mode[i], head_h=head_h,
                   head_w=hw.get(i), head_y=y_min + off if i in hrow else None)
    for s, li, n_ in late:
        _x8_repeat_draw(F, s, rep_, by, stages, colx[li] - cw[li] / 2, ypos[s["id"]] + off, gs, n_)
    # the arrows -----------------------------------------------------------------------------------
    acol = m["arrow"]
    head = f' marker-end="{doc.marker("arrow", acol)}"'
    paint = doc.line_paint(acol, st.line)
    pad = 3.0
    for s in steps:
        i = s["id"]
        ins = sorted(src[i], key=lambda u: F.at[u][1])
        if not ins or s.get("linked") is False or i in rep_kids:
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
            shared = _e7_gathered(ins, by) if not labels else [[u] for u in ins]
            for j, us in enumerate(shared):        # (inputs that share an arrow: it starts between them)
                u = us[0]
                ux, uy, uleft, uright = F.at[u]
                uy = sum(F.at[v][1] for v in us) / len(us)
                ty = cy + (0 if len(shared) == 1 else (j / (len(shared) - 1) - .5) * 2 * reach)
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
           "axis": False, "sample_rows": {}, "read_mid": ry, "row_end": x1,
           "exits": [(F.at[e["id"]][3] + 4, F.at[e["id"]][1]) for e in ends], "right": F.right(spec)}
    if last:
        blk["exit"] = (last[3] + 4, last[1])
    return blk


# ------------------------------------------------------------------ helpers added in round 7
def _e7_heading_row(spec, F, cols, mode):
    """The steps whose headings stand in ONE ROW along the top of the figure, level with the top of the tallest
    column (the first input), instead of each over its own drawing: asked for ("heading_row": "top"), or the
    way grey heading bars are set beside a column of inputs. Only for a single line of steps: every column
    holds at most one headed step. Returns the set of their ids."""
    want = spec.get("heading_row")
    heads = [[s for s in col if mode[s["id"]] == "under" and not s.get("source") and s["label"] and F.over(s)]
             for col in cols]
    auto = F.head == "bar" and any(s.get("source") for col in cols for s in col)
    if want == "step" or not (want == "top" or auto) or F.head == "caption":
        return set()
    if any(len(h) > 1 for h in heads) or not any(heads):
        return set()
    if any(s.get("label_side") for h in heads for s in h):
        return set()
    return {s["id"] for h in heads for s in h}


def _e7_caption_widths(F, cols, colx, cw, g, mode, capw):
    """In a single line of steps (one drawing in each column) what is written under a drawing uses the free
    width up to its neighbours' words, as in a plain chain: a detail of three words stays on one line where a
    short neighbour leaves it the room. Widens capw in place."""
    run = []
    for li, col in enumerate(cols + [[]]):
        if len(col) == 1 and mode[col[0]["id"]] == "under" and not col[0].get("source"):
            run.append(li)
            continue
        if len(run) > 1:
            lo = colx[run[0]] - cw[run[0]] / 2 - (g - 10) / 2
            hi = colx[run[-1]] + cw[run[-1]] / 2 + (g - 10) / 2
            got = F.head_widths([(cols[i][0]["id"], colx[i]) + F.line_w(cols[i][0]) for i in run], lo, hi)
            for i in run:
                sid = cols[i][0]["id"]
                capw[sid] = max(capw[sid], got[sid])
        run = []


def _e7_nudge(labs, lo, hi):
    """Drawings hung under the times of an axis (a series of stages that grows): where two neighbours would
    touch, they step aside, each by up to .3 of the way to its next tick, a run of them together where the
    earlier ones leave room; what still touches is then drawn smaller, every drawing of the run in proportion,
    so a late stage asked larger stays the larger. Sets L["ix"] and L["q"], and moves the label with its drawing."""
    _x8_series(labs, lo, hi)
    for L in labs:
        if abs(L["ix"] - L["x"]) > .2:
            L["lx"] = min(max(L["lx"] + L["ix"] - L["x"], lo + L["w"] / 2), hi - L["w"] / 2)


def _e7_half_steps(gev, groups, sc, ts):
    """A series of marks of two kinds in the groups' rows (a dose as an up triangle, a second agent as a down
    triangle at the same times): the second kind stands half a step after its tick, in the gap between two
    marks of the first, so that the two interlock and neither covers the other; it keeps that place in every
    row it is drawn in, and so the rows line up. Returns {event id: its shift in x}."""
    pts = [e for e in gev if e["kind"] != "period" and e.get("marker") != "none"]
    out = {}
    for e in pts:
        kind = e.get("marker") or "down"
        first = [q for q in pts if q is not e and abs(q["t"] - e["t"]) < 1e-9 and (q.get("marker") or "down") != kind
                 and set(q["groups"]) & set(e["groups"]) and pts.index(q) < pts.index(e)]
        if not first or kind not in ("up", "down") or first[0]["id"] in out:
            continue
        mine = sorted({q["t"] for q in pts if set(q["groups"]) & set(first[0]["groups"])
                       and (q.get("marker") or "down") == (first[0].get("marker") or "down")})
        i = mine.index(e["t"]) if e["t"] in mine else -1
        if i < 0 or len(mine) < 2:
            continue
        a, b = (mine[i], mine[i + 1]) if i + 1 < len(mine) else (mine[i - 1], mine[i])
        out[e["id"]] = abs(sc(b) - sc(a)) / 2
    return out


def _e7_block_arrow(doc, x0, x1, cy, h, label, eid, size, tone="", over=False):
    """A block arrow from x0 to x1 centred on cy. tone "dark": solid dark grey with a slim shaft and a broad
    head (the journals' own arrow between the steps of a protocol); "" or "pale": the pale grey one. over: its
    words stand over it in ink (a time: "1 hour") instead of inside it."""
    st = doc.style
    dark = tone == "dark"
    if st.fill == "none":
        col, edge = st.bg, st.ink
    elif dark:
        col, edge = S.mix(st.ink, st.bg, .42), S.mix(st.ink, st.bg, .12)
    else:
        col = S.mix(st.color("neutral"), st.bg, .35)
        edge = S.darker(col, .28)
    hh = h * (.4 if dark else .5)                  # half the head
    t = h * (.15 if dark else .31)                 # half the shaft
    hl = min((x1 - x0) * .45, h * (.5 if dark else .62))
    bx = x1 - hl
    pts = [(x0, cy - t), (bx, cy - t), (bx, cy - hh), (x1, cy), (bx, cy + hh), (bx, cy + t), (x0, cy + t)]
    out = (f'<path d="M{" L".join(f"{f(x)},{f(y)}" for x, y in pts)} Z" fill="{col}" stroke="{edge}" '
           f'stroke-width="{f(max(.3, st.stroke * .7))}" stroke-linejoin="round"/>')
    if label:
        lines = str(label).split("\n")
        if not over and not dark and measure(label, size) <= (bx - x0) - 3 and size * 1.05 <= 2 * t:
            out += doc.text((x0 + bx) / 2 + 1, cy, label, size=size, color=S.text_on(col, st), eid=eid)
        else:
            out += doc.text((x0 + x1) / 2, cy - hh - 1.5 - size * (.5 + .59 * (len(lines) - 1)), "\n".join(lines),
                            size=size, color=st.ink if over else st.muted, eid=eid)
    return out


def _e7_clear_boxes(pts, rewrap, gap, room):
    """Boxes of one row that would butt together when each is centred on its tick: the wider of two neighbours
    sets its words on more lines (as narrow as its longest word allows) until they stand clear of each other.
    Returns the gap to pack the row with: a clear one when the row has the room, else the butted one."""
    clear = max(gap, 2.4)
    pts = sorted(pts, key=lambda o: o["tx"])
    for _ in range(4 * len(pts)):
        tight = [(p, q) for p, q in zip(pts, pts[1:]) if (p["w"] + q["w"]) / 2 + clear > q["tx"] - p["tx"]]
        moved = False
        for p, q in tight:
            for o in sorted((p, q), key=lambda o: -o["w"]):
                if o.get("_narrow") or len(o["lbl"].split()) < 2 or len(o.get("lines") or []) >= 3:
                    continue
                w0 = o["w"]
                if not rewrap(o, (o.get("bw", o["w"]) - 8) * .8) or o["w"] >= w0 - .2:
                    o["_narrow"] = True            # cannot be set narrower
                    continue
                moved = True
                break
            if moved:
                break
        if not moved:
            break
    return clear if sum(o["w"] for o in pts) + clear * (len(pts) - 1) <= room else gap


def _e7_tall(wh, e):
    """An event's drawing made taller than its element is ("tall": 1.3): an upright stage of a series whose
    width is held by its day."""
    return wh[0], wh[1] * float(e.get("tall") or 1)


def _e7_cluster(ctx, s, cx, cy, gw, gh, col):
    """A step's drawing as a small cluster ("count": 3): that many of it, each smaller, set close round the
    step's centre and touching, the way a few cells of one kind are drawn."""
    n = max(2, min(7, int(s.get("count") or 2)))
    q = {2: .6, 3: .54, 4: .48}.get(n, .42)
    rx, ry = gw * (1 - q) / 2 * .82, gh * (1 - q) / 2 * .82
    out = ""
    for j in range(n):
        a = math.radians(-150 + 360 * j / n) if n != 2 else math.radians(180 * j + 200)
        out += _icon(ctx, s["glyph"], cx + rx * math.cos(a), cy + ry * math.sin(a), gw * q, gh * q, color=col,
                     pose=s.get("pose"))
    return out


def _e7_gathered(ins, by):
    """Inputs that share one arrow into their step ("gather": the same word on each): [[ids], ...] in the order
    drawn; an input that names none has an arrow of its own."""
    out, last = [], None
    for u in ins:
        key = by[u].get("gather")
        if key and key == last:
            out[-1].append(u)
        else:
            out.append([u])
        last = key
    return out


# ------------------------------------------------------------------ an apparatus drawn as a plan
def _scatter(n, w, h, s, seed):
    """n places ((x, y), tilt in degrees) inside a w x h box for things s across: spread out, never in rows, and
    the same every time the figure is drawn."""
    state = [(seed * 2654435761 + 12345) & 0x7FFFFFFF]

    def rnd():
        state[0] = (1103515245 * state[0] + 12345) & 0x7FFFFFFF
        return state[0] / 0x7FFFFFFF
    pad = s * .62
    pts = []
    for _ in range(n):
        best, bd = None, -1.0
        for _c in range(16):
            p = (pad + rnd() * max(.1, w - 2 * pad), pad + rnd() * max(.1, h - 2 * pad))
            d = min([math.dist(p, q) for q, _ in pts] + [1e9])
            if d > bd:
                best, bd = p, d
        pts.append((best, (rnd() - .5) * 80))
    return pts


def _apparatus(doc, spec, W):
    """An apparatus as a plan seen from above or from the side: chambers (outlined boxes, sized relative to each
    other) joined left to right by channels (double-walled tubes that open into the chambers, so the whole reads
    as ONE outline), with what each chamber holds scattered inside it, open ends with an arrow and words, and
    dimension arrows under the plan. A chamber with several chambers after it forks into parallel arms; a
    channel between chambers that touch is a doorway."""
    ctx = Ctx(doc, spec)
    st = doc.style
    for key in ("rows", "connectors", "steps"):
        doc.layer(key)
    fs = st.font_size
    k = max(.85, min(1.5, W / 480))
    top = MARGIN + _heading(doc, spec, W)
    chs = [c for c in spec.get("chambers") or [] if not ctx.hidden(c["id"])]
    by = {c["id"]: c for c in chs}
    chans = [dict(c, **{"from": [i for i in c["from"] if i in by], "to": [i for i in c["to"] if i in by]})
             for c in spec.get("channels") or [] if not ctx.hidden(c["id"])]
    src = {i: [] for i in by}
    kids = {i: [] for i in by}
    for c in chans:
        for a in c["from"]:
            for b in c["to"]:
                if a != b and b not in kids[a]:
                    kids[a].append(b)
                    src[b].append(a)
    layer = {}

    def lay(i, seen=()):
        if i not in layer:
            layer[i] = 1 + max([lay(u, seen + (i,)) for u in src[i] if u not in seen] + [-1])
        return layer[i]
    for c in chs:
        lay(c["id"])
    n_l = max(layer.values()) + 1
    cols = [[c for c in chs if layer[c["id"]] == li] for li in range(n_l)]
    links = [(a, b, c) for c in chans for a in c["from"] for b in c["to"] if layer[a] < layer[b]]
    ports = [c for c in chans if bool(c["from"]) != bool(c["to"])]

    def side_of(c):
        ends = c["to"] or c["from"]
        if c.get("side") in ("above", "below") and len(ends) == 1:
            return c["side"]
        if c.get("side") in ("left", "right"):
            return c["side"]
        return "left" if c["to"] else "right"
    # the page: the chambers and channels in relative units, the words at the open ends in points
    colw = [max(c["w"] for c in col) for col in cols]
    gaps = [max([c.get("length", .45) for a, b, c in links if layer[a] == li and layer[b] == li + 1] + [0])
            for li in range(n_l - 1)]
    lab_max = min(.22 * W, 10 * fs)
    room = {"left": 0.0, "right": 0.0}
    for c in ports:
        sd = side_of(c)
        if sd in room:
            lines = wrap(ctx.label(c["id"], c["label"]), lab_max, fs) if c["label"] else []
            c["_lines"] = lines
            arrow = 0 if c.get("arrow") == "none" else max(8.0, 1.2 * fs)
            room[sd] = max(room[sd], max([measure(ln, fs) for ln in lines] + [0]) + arrow + 6)

    def stub_len(c, U):                            # how far an open end stands out from its chamber (or chambers)
        return max(8.0, c.get("length", .45) * U) * (1.8 if len(c["to"] or c["from"]) > 1 else 1)
    rel = sum(colw) + sum(gaps)
    A = W - 2 * MARGIN - room["left"] - room["right"]
    need = [max([measure(ctx.label(c["id"], c["label"]), st.small_size) + 6 for a, b, c in links
                 if layer[a] == li and layer[b] == li + 1 and c["label"] and c.get("length", .45) > 0] + [0])
            for li in range(n_l - 1)]              # a channel is at least as long as the words on it
    extra, U = [0.0] * (n_l - 1), 30 * k
    for _ in range(4):
        stub = {sd: max([stub_len(c, U) for c in ports if side_of(c) == sd] + [0]) for sd in ("left", "right")}
        U = max(8.0, min((A - sum(extra) - stub["left"] - stub["right"]) / max(rel, .1), 30 * k))
        extra = [max(0.0, need[li] - gaps[li] * U) for li in range(n_l - 1)]
    stub = {sd: max([stub_len(c, U) for c in ports if side_of(c) == sd] + [0]) for sd in ("left", "right")}
    wall = max(st.line * 1.25, .7)
    x = MARGIN + room["left"] + stub["left"] + max(
        0.0, (A - rel * U - sum(extra) - stub["left"] - stub["right"]) / 2)
    colx = []
    for li in range(n_l):
        colx.append(x)                             # chambers that touch share one wall
        x += colw[li] * U
        if li < n_l - 1:
            x += gaps[li] * U + extra[li] - (0 if gaps[li] else wall)
    Hh = {c["id"]: c["h"] * U for c in chs}
    vgap = max(.5 * U, fs * 1.4 + 4)
    ypos = {}
    for li, col in enumerate(cols):
        want = {}
        for c in col:
            i = c["id"]
            ps = [u for u in src[i] if u in ypos]
            sibs = [x_ for x_ in kids[ps[0]] if layer[x_] == li] if len(ps) == 1 else []
            if not ps:
                want[i] = 0.0
            elif len(sibs) > 1:
                pitch = max(Hh[s_] for s_ in sibs) + vgap
                want[i] = ypos[ps[0]] + (sibs.index(i) - (len(sibs) - 1) / 2) * pitch
            else:
                want[i] = sum(ypos[u] for u in ps) / len(ps)
        placed, prev_b = {}, None
        for c in sorted(col, key=lambda c_: want[c_["id"]]):
            i = c["id"]
            placed[i] = want[i] if prev_b is None else max(want[i], prev_b + vgap + Hh[i] / 2)
            prev_b = placed[i] + Hh[i] / 2
        sh = sum(want.values()) / len(col) - sum(placed.values()) / len(col)
        ypos.update({i: v + sh for i, v in placed.items()})
    for li in range(n_l - 2, -1, -1):              # an arm runs level along its row
        prev_b = None
        for c in sorted(cols[li], key=lambda c_: ypos[c_["id"]]):
            i = c["id"]
            ks = kids[i]
            want = ypos[ks[0]] if len(ks) == 1 and len(src[ks[0]]) == 1 else ypos[i]
            ypos[i] = want if prev_b is None else max(want, prev_b + vgap + Hh[i] / 2)
            prev_b = ypos[i] + Hh[i] / 2
    box = {c["id"]: [colx[layer[c["id"]]], ypos[c["id"]] - Hh[c["id"]] / 2, c["w"] * U, Hh[c["id"]]] for c in chs}
    y_mid = (min(b[1] for b in box.values()) + max(b[1] + b[3] for b in box.values())) / 2
    # the names: over a chamber in the upper half of the plan, under one in the lower half, clear of each other
    lh = fs * 1.2
    labels, taken = {}, [tuple(b) + (i,) for i, b in box.items()]

    def hit(r, own):
        return any(o[4] != own and r[0] < o[0] + o[2] + 3 and o[0] < r[0] + r[2] + 3
                   and r[1] < o[1] + o[3] - .5 and o[1] < r[1] + r[3] - .5 for o in taken)
    for c in ports:                                # an open end over or under the plan, with its arrow and words
        if side_of(c) in ("above", "below"):
            c["_lines"] = wrap(ctx.label(c["id"], c["label"]), lab_max, fs) if c["label"] else []
            b_ = box[(c["to"] or c["from"])[0]]
            w_ = max([measure(ln, fs) for ln in c["_lines"]] + [.3 * U, 8.0])
            h_ = max(8.0, c.get("length", .45) * U) + (0 if c.get("arrow") == "none" else max(8.0, 1.2 * fs)) + 5 \
                + len(c["_lines"]) * lh
            taken.append((b_[0] + b_[2] / 2 - w_ / 2, b_[1] - h_ if side_of(c) == "above" else b_[1] + b_[3],
                          w_, h_, c["id"]))
        else:                                      # at the side: the words beyond the open end
            ends = c["to"] or c["from"]
            w_ = max([measure(ln, fs) for ln in c["_lines"]] + [0])
            py = sum(box[i][1] + box[i][3] / 2 for i in ends) / len(ends)
            far = stub_len(c, U) + (0 if c.get("arrow") == "none" else max(8.0, 1.2 * fs)) + 5
            x_ = min(box[i][0] for i in ends) - far - w_ if side_of(c) == "left" else \
                max(box[i][0] + box[i][2] for i in ends) + far
            taken.append((x_, py - len(c["_lines"]) * lh / 2, w_, len(c["_lines"]) * lh, c["id"]))
    for a, b, c in links:                          # the words on a channel: over it, half way along
        lbl = ctx.label(c["id"], c["label"])
        x0, x1 = box[a][0] + box[a][2], box[b][0]
        if lbl and len(c["from"]) * len(c["to"]) == 1 and x1 - x0 >= 1.5:
            w_, yb = measure(lbl, st.small_size), box[b][1] + box[b][3] / 2
            taken.append(((x0 + x1 - w_) / 2, yb - min(.11 * U, box[b][3] / 2) - 2 - st.small_size * 1.25, w_,
                          st.small_size * 1.25, c["id"]))
    for c in chs:
        i = c["id"]
        lbl = ctx.label(i, c["label"])
        if not lbl:
            continue
        bx, by_, bw, bh = box[i]
        alone = len(cols[layer[i]]) == 1
        first = c.get("label_side") or ("above" if alone or by_ + bh / 2 <= y_mid + .5 else "below")
        order = [first] + [s_ for s_ in ("above", "below", "right", "left") if s_ != first]
        got = None
        for sd in order if first != "inside" else ["inside"]:
            lim = max(bw + .6 * U, 5 * fs) if sd in ("above", "below") else (bw - 4 if sd == "inside" else lab_max)
            lines = wrap(lbl, lim, fs)
            tw_ = max(measure(ln, fs) for ln in lines)
            th = len(lines) * lh
            if sd in ("above", "below", "inside"):
                cx = min(max(bx + bw / 2, MARGIN + tw_ / 2), W - MARGIN - tw_ / 2)
                ty = by_ - 2.5 - th if sd == "above" else (by_ + bh + 2.5 if sd == "below" else by_ + (bh - th) / 2)
                r = (cx - tw_ / 2, ty, tw_, th)
                cand = (cx, ty, "middle", lines, r)
            else:
                tx = bx + bw + 3 if sd == "right" else bx - 3
                r = (tx if sd == "right" else tx - tw_, by_ + (bh - th) / 2, tw_, th)
                cand = (tx, r[1], "start" if sd == "right" else "end", lines, r)
            if got is None:
                got = cand
            tries = [cand]
            if sd in ("above", "below"):           # beside a neighbour's name: its start, or its end, on the chamber's
                tries += [(x_ + tw_ / 2, ty, "middle", lines, (x_, ty, tw_, th))
                          for x_ in (bx, bx + bw - tw_, bx + bw / 2, bx + bw / 2 - tw_)]
            ok = next((t_ for t_ in tries if t_[4][0] >= MARGIN - .5 and t_[4][0] + t_[4][2] <= W - MARGIN + .5
                       and not hit(t_[4], i)), None)
            if sd == "inside" or ok:
                got = ok or cand
                break
        else:                                      # no free place for this name: the plan is too small for its type
            doc.tight = "the apparatus plan"
        labels[i] = got
        taken.append(tuple(got[4]) + (i,))
    door = {}
    for a, b, c in links:                          # a doorway: named over the plan, or under it
        lbl = ctx.label(c["id"], c["label"])
        x0, x1 = box[a][0] + box[a][2], box[b][0]
        if lbl and len(c["from"]) * len(c["to"]) == 1 and x1 - x0 < 1.5:
            w_ = measure(lbl, st.small_size)
            r = [((x0 + x1 - w_) / 2, y_, w_, st.small_size * 1.3)
                 for y_ in (min(box[a][1], box[b][1]) - 2.5 - st.small_size * 1.3,
                            max(box[a][1] + box[a][3], box[b][1] + box[b][3]) + 2.5)]
            door[c["id"]] = r[0] if not hit(r[0], c["id"]) else r[1]
            taken.append(tuple(door[c["id"]]) + (c["id"],))
    lo = min(t_[1] for t_ in taken)
    dy = top - lo
    for i in box:
        box[i][0], box[i][1] = ctx.at(i, box[i][0], box[i][1] + dy)
        o = ctx.o(i)
        if i in labels:
            cx, ty, anc, lines, r = labels[i]
            labels[i] = (cx + float(o.get("dx") or 0), ty + dy + float(o.get("dy") or 0), anc, lines, r)
    ink, bg = st.ink, st.bg
    outline, hi = [], 0.0

    def tube(pts, tw):
        """The two passes of a tube along pts: the walls (in ink, under everything), and its inside (in the
        page's colour, a little longer at both ends so that it opens into what it meets)."""
        d = "M" + " L".join(f"{f(px)},{f(py)}" for px, py in pts)
        outline.append(f'<path d="{d}" fill="none" stroke="{ink}" stroke-width="{f(tw)}" stroke-linejoin="miter"/>')
        e = wall + .4
        (ax, ay), (bx_, by2) = pts[0], pts[1]
        n0 = math.hypot(bx_ - ax, by2 - ay) or 1
        (cx_, cy_), (dx_, dy_) = pts[-2], pts[-1]
        n1 = math.hypot(dx_ - cx_, dy_ - cy_) or 1
        q = [(ax - (bx_ - ax) / n0 * e, ay - (by2 - ay) / n0 * e)] + list(pts[1:-1]) + \
            [(dx_ + (dx_ - cx_) / n1 * e, dy_ + (dy_ - cy_) / n1 * e)]
        d = "M" + " L".join(f"{f(px)},{f(py)}" for px, py in q)
        return f'<path d="{d}" fill="none" stroke="{bg}" stroke-width="{f(tw - 2 * wall)}" stroke-linejoin="miter"/>'
    if U < 11:
        doc.tight = "the apparatus plan"

    def tw_of(c, ends):
        lim = min(box[i][3] for i in ends) - 2 * wall - 1
        return max(2 * wall + 1.5, min(c.get("w", .22) * U, lim))

    def clampy(i, y, tw):
        b = box[i]
        return min(max(y, b[1] + tw / 2 + wall), b[1] + b[3] - tw / 2 - wall)
    acol = st.ink                                  # a plan is line art: its arrows are ink in every style
    spine = {}                                     # one fork for the arms that leave (or reach) one chamber
    held = {}                                      # things of one kind are one size in the whole plan
    for c in chs:
        for has in [c.get("contains")] * bool(c.get("contains")) + list(c.get("contains_more") or []):
            if has["count"] > 1:
                iw, ih = box[c["id"]][2] - 2 * wall - 2, box[c["id"]][3] - 2 * wall - 2
                s_ = max(3.2, min(math.sqrt(.16 * iw * ih / has["count"]), min(iw, ih) * .5))
                held[has["glyph"]] = min(held.get(has["glyph"], s_), s_)
    for a, b, c in links:
        A_, B_ = box[a], box[b]
        tw = tw_of(c, (a, b))
        ya, yb = A_[1] + A_[3] / 2, B_[1] + B_[3] / 2
        x0, x1 = A_[0] + A_[2], B_[0]
        body = ""
        lbl = ctx.label(c["id"], c["label"])
        if x1 - x0 < 1.5:                          # chambers that touch: a doorway in the wall between them
            yd = clampy(a, clampy(b, (ya + yb) / 2, tw), tw)
            body = (f'<rect x="{f(x1 - .4)}" y="{f(yd - tw / 2 + wall)}" width="{f(x0 - x1 + .8)}" '
                    f'height="{f(tw - 2 * wall)}" fill="{bg}"/>')
            if c["id"] in door:
                r = door[c["id"]]
                body += doc.text(r[0] + r[2] / 2, r[1] + dy, lbl, size=st.small_size, baseline="top",
                                 eid=f"lbl-{c['id']}")
                hi = max(hi, r[1] + dy + r[3])
                lbl = ""
            mid = ((x0 + x1) / 2, yd)
        else:
            if abs(clampy(a, yb, tw) - yb) < .5:   # straight out of the larger chamber's wall
                pts = [(x0, yb), (x1, yb)]
            elif abs(clampy(b, ya, tw) - ya) < .5:
                pts = [(x0, ya), (x1, ya)]
            else:                                  # a fork: along a spine at right angles
                key_ = ("out", a) if len(kids[a]) > 1 or len(src[b]) == 1 else ("in", b)
                xm = spine.setdefault(key_, x0 + (x1 - x0) * (.4 if key_[0] == "out" else .6))
                pts = [(x0, clampy(a, ya, tw)), (xm, clampy(a, ya, tw)), (xm, clampy(b, yb, tw)),
                       (x1, clampy(b, yb, tw))]
            body = tube(pts, tw)
            mid = ((pts[-2][0] + pts[-1][0]) / 2, pts[-1][1])
        if lbl and len(c["from"]) * len(c["to"]) == 1:
            body += doc.text(mid[0], mid[1] - tw / 2 - 2 - st.small_size * .5, lbl, size=st.small_size,
                             eid=f"lbl-{c['id']}")
        lbl = ctx.label(c["id"], c["label"])
        cid = c["id"] if len(c["from"]) * len(c["to"]) == 1 else f'{c["id"]}-{a}-{b}'
        doc.add("connectors", f'<g id="{esc(cid)}" class="sc-el sc-channel" data-kind="channel" '
                              f'data-label="{esc(lbl)}">{body}</g>')
    for c in ports:                                # open ends: a stub (a fork to several chambers), arrow, words
        ends = c["to"] or c["from"]
        sd = side_of(c)
        tw = tw_of(c, ends)
        ln = max(8.0, c.get("length", .45) * U) if sd in ("above", "below") else stub_len(c, U)
        lines = c.get("_lines") or []
        al = 0.0 if c.get("arrow") == "none" else max(8.0, 1.2 * fs)
        inward = (c.get("arrow") or ("in" if c["to"] else "out")) == "in"
        body = ""
        if sd in ("left", "right"):
            s = -1 if sd == "left" else 1
            edge = [box[i][0] + (box[i][2] if s > 0 else 0) for i in ends]
            cys = [box[i][1] + box[i][3] / 2 for i in ends]
            py = sum(cys) / len(cys)
            if len(ends) == 1:
                px = edge[0] + s * ln
                body += tube([(px, py), (edge[0], py)], tw)
            else:
                far = max(edge) if s > 0 else min(edge)
                xm, px = far + s * ln * .5, far + s * ln
                for e_, cy_ in zip(edge, cys):
                    body += tube([(px, py), (xm, py), (xm, cy_), (e_, cy_)], tw)
            p0, p1 = (px + s * (al + 2), py), (px + s * 2.5, py)
            tx, ty, anc = px + s * (al + 5), py, "start" if s > 0 else "end"
            hi = max(hi, py + len(lines) * lh / 2)
        else:
            s = -1 if sd == "above" else 1
            b_ = box[ends[0]]
            px, edge_y = b_[0] + b_[2] / 2, b_[1] + (b_[3] if s > 0 else 0)
            py = edge_y + s * ln
            body += tube([(px, py), (px, edge_y)], tw)
            p0, p1 = (px, py + s * (al + 2)), (px, py + s * 2.5)
            tx, ty, anc = px, py + s * (al + 4 + len(lines) * lh / 2), "middle"
            hi = max(hi, ty + len(lines) * lh / 2)
        if al:
            a0, a1 = (p0, p1) if inward else (p1, p0)
            body += (f'<path d="M{f(a0[0])},{f(a0[1])} L{f(a1[0])},{f(a1[1])}" {doc.line_paint(acol, st.line)} '
                     f'marker-end="{doc.marker("arrow", acol)}"/>')
        lbl = ctx.label(c["id"], c["label"])
        if lines:
            body += doc.text(tx, ty, "\n".join(lines), anchor=anc, eid=f"lbl-{c['id']}", lh=1.2)
        doc.add("connectors", f'<g id="{esc(c["id"])}" class="sc-el sc-channel sc-port" data-kind="channel" '
                              f'data-label="{esc(lbl)}">{body}</g>')
        doc.box(c["id"], min(px, tx) - 1, py - tw / 2, abs(tx - px) + 2, tw, kind="channel", label=lbl)
    for n_, c in enumerate(chs):                   # the chambers: outline, inside, what they hold, their names
        i = c["id"]
        bx, by_, bw, bh = box[i]
        rx = min(bw, bh) / 2 if c.get("shape") == "round" else 0
        outline.append(f'<rect x="{f(bx)}" y="{f(by_)}" width="{f(bw)}" height="{f(bh)}" rx="{f(rx)}" fill="{ink}"/>')
        fill = S.mix(ctx.color(i, c.get("color")), bg, .84) if c.get("color") or ctx.o(i).get("color") else bg
        body = (f'<rect x="{f(bx + wall)}" y="{f(by_ + wall)}" width="{f(bw - 2 * wall)}" '
                f'height="{f(bh - 2 * wall)}" rx="{f(max(0, rx - wall))}" fill="{fill}"/>')
        has = c.get("contains")
        for hn, has in enumerate([has] * bool(has) + list(c.get("contains_more") or [])):
            n = int(has.get("count") or 1)
            hcol = S.resolve_color(has["color"], st, "neutral") if has.get("color") else None
            iw, ih = bw - 2 * wall - 2, bh - 2 * wall - 2
            z = float(has.get("size") or 1)        # its own size: a factor on what the plan would draw
            if n == 1 and (has["glyph"] not in held or has.get("at")):
                gw, gh = fit_glyph(has["glyph"], min(iw, ih) * .82 * ctx.scale(i) * z)
                q = min(1.0, (iw - 1) / gw, (ih - 1) / gh)       # never larger than its chamber
                gw, gh = gw * q, gh * q
                px = {"left": bx + wall + 1.5 + gw / 2, "right": bx + bw - wall - 1.5 - gw / 2}.get(
                    has.get("at"), bx + bw / 2)
                py = {"top": by_ + wall + 1.5 + gh / 2, "bottom": by_ + bh - wall - 1.5 - gh / 2}.get(
                    has.get("at"), by_ + bh / 2)
                one = _icon(ctx, has["glyph"], px, py, gw, gh, color=hcol, pose=has.get("pose"))
                body += f'<g class="sc-held" data-glyph="{has["glyph"]}">{one}</g>' if hn else one
            else:                                  # small things: drawn at a size they are clear at, then reduced
                s = held[has["glyph"]] * ctx.scale(i)
                if z != 1:                         # larger, as far as they stay clear of each other in this chamber
                    s = max(s, min(s * z, math.sqrt(.5 * iw * ih / n), min(iw, ih) * .85))
                big = max(s, 12.0)
                gw, gh = fit_glyph(has["glyph"], big)
                for (px, py), tilt in _scatter(n, iw, ih, s, n_ + 1 + 7 * hn):
                    one = _icon(ctx, has["glyph"], 0, 0, gw, gh, color=hcol,
                                pose=dict(has.get("pose") or {}, rotate=round(tilt, 1)))
                    body += (f'<g transform="translate({f(bx + wall + 1 + px)} {f(by_ + wall + 1 + py)}) '
                             f'scale({f(s / big)})">{one}</g>')
        lbl = ctx.label(i, c["label"])
        if i in labels:
            cx, ty, anc, lines, _r = labels[i]
            body += doc.text(cx, ty, "\n".join(lines), anchor=anc, baseline="top", eid=f"lbl-{i}", lh=1.2)
            hi = max(hi, ty + len(lines) * lh)
        hi = max(hi, by_ + bh)
        doc.add("steps", f'<g id="{esc(i)}" class="sc-el sc-chamber" data-kind="chamber" '
                         f'data-glyph="{has["glyph"] if has else ""}" data-label="{esc(lbl)}">{body}</g>')
        doc.box(i, bx, by_, bw, bh, kind="chamber", label=lbl)
    doc.add("rows", f'<g id="apparatus-outline" class="sc-outline">{"".join(outline)}</g>')
    # dimension arrows under the plan: the narrower span next to it
    spans = [s_ for s_ in spec.get("spans") or [] if not ctx.hidden(s_["id"]) and s_["from"] in box
             and s_["to"] in box]
    row_h = fs * 1.25 + 8
    under = [(b[0], b[0] + b[2], b[1] + b[3]) for b in box.values()]
    under += [(v[4][0], v[4][0] + v[4][2], v[1] + v[4][3]) for v in labels.values()]
    under += [(r[0], r[0] + r[2], r[1] + dy + r[3]) for r in door.values()]
    for s_ in sorted(spans, key=lambda s_: abs(box[s_["to"]][0] + box[s_["to"]][2] - box[s_["from"]][0])):
        a, b = box[s_["from"]], box[s_["to"]]
        x0, x1 = min(a[0], b[0]), max(a[0] + a[2], b[0] + b[2])
        lbl = ctx.label(s_["id"], s_["label"])
        lw_ = measure(lbl, fs)
        cx = min(max((x0 + x1) / 2, MARGIN + lw_ / 2), W - MARGIN - lw_ / 2)
        l_, r_ = min(x0, cx - lw_ / 2), max(x1, cx + lw_ / 2)
        base = max([q[2] for q in under if l_ < q[1] + 2 and q[0] < r_ + 2] + [0])
        under.append((l_, r_, base + row_h))
        sx, sy = ctx.at(s_["id"], 0, base + 6)
        mk = doc.marker("arrow", acol)
        body = (f'<path d="M{f(x0 + sx + 1)},{f(sy)} L{f(x1 + sx - 1)},{f(sy)}" {doc.line_paint(acol, st.line)} '
                f'marker-start="{mk}" marker-end="{mk}"/>')
        if lbl:
            body += doc.text(cx + sx, sy + 3, lbl, baseline="top", eid=f"lbl-{s_['id']}")
        doc.add("connectors", f'<g id="{esc(s_["id"])}" class="sc-el sc-span" data-kind="span" '
                              f'data-label="{esc(lbl)}">{body}</g>')
        doc.box(s_["id"], x0 + sx, sy - 3, x1 - x0, row_h, kind="span", label=lbl)
        hi = max(hi, sy + 3 + (fs * 1.2 if lbl else 0))
    doc.h = hi + MARGIN


# ------------------------------------------------------------------ helpers added in round 8
_X8_BLANK = {}
_X8_NUM = re.compile(r"-?\d*\.?\d+(?:e-?\d+)?")


def _x8_ink_y(svg):
    """(top, bottom) of what an element's svg draws, read from its shapes (rect, circle, ellipse, line, path,
    polygon) and the lines of its words; clipped content is left out. None when a shape is moved by a transform,
    or nothing is found: the caller then trusts the element's box."""
    svg = re.sub(r"<(defs|clipPath)\b.*?</\1>", "", svg, flags=re.S)
    svg = re.sub(r'<g clip-path="[^"]*">.*?</g>', "", svg, flags=re.S)
    ys = _x9_word_ys(svg)
    svg = re.sub(r"<text\b.*?</text>", "", svg, flags=re.S)
    if "transform=" in svg:
        return None

    def attr(tag, name):
        m = re.search(rf'\b{name}="(-?[\d.]+)"', tag)
        return float(m.group(1)) if m else 0.0
    for tag in re.findall(r"<(?:rect|circle|ellipse|line|path|polygon|polyline)\b[^>]*>", svg):
        kind = tag[1:tag.index(" ")] if " " in tag else ""
        if kind == "rect":
            ys += [attr(tag, "y"), attr(tag, "y") + attr(tag, "height")]
        elif kind == "circle":
            ys += [attr(tag, "cy") - attr(tag, "r"), attr(tag, "cy") + attr(tag, "r")]
        elif kind == "ellipse":
            ys += [attr(tag, "cy") - attr(tag, "ry"), attr(tag, "cy") + attr(tag, "ry")]
        elif kind == "line":
            ys += [attr(tag, "y1"), attr(tag, "y2")]
        elif kind in ("polygon", "polyline"):
            m = re.search(r'\bpoints="([^"]*)"', tag)
            ys += [float(v) for v in _X8_NUM.findall(m.group(1))[1::2]] if m else []
        else:
            m = re.search(r'\bd="([^"]*)"', tag)
            for cmd, body in re.findall(r"([MLCQSTHVAZ])([^MLCQSTHVAZ]*)", m.group(1) if m else ""):
                v = [float(x) for x in _X8_NUM.findall(body)]
                if cmd == "V":
                    ys += v
                elif cmd == "A":
                    ys += v[6::7]
                elif cmd not in ("H", "Z"):
                    ys += v[1::2]
            if m and re.search(r"[a-z]", m.group(1)):
                return None                        # relative commands: not read
    return (min(ys), max(ys)) if ys else None


def _x8_blank(ctx, s, w, h):
    """How much of a step's drawing box stays empty over and under what is drawn, (top, bottom), for an element
    whose pose changes its lay-out (two image tiles with their words at the side fill the width, not the
    height). (0, 0) for an element that fills its box, or without a pose. The row is then measured by what is
    drawn: no empty band over the row, and a label under the drawing stands close under it."""
    if not s.get("pose") or not s.get("glyph") or s.get("count") or h <= 0:
        return 0.0, 0.0
    key = (s["glyph"], repr(sorted(s["pose"].items(), key=str)), ctx.st.key, round(ctx.st.font_size, 2),
           round(w, 2), round(h, 2), ctx.spec.get("icons"))
    if key not in _X8_BLANK:
        if len(_X8_BLANK) > 4000:
            _X8_BLANK.clear()
        scratch = Doc(ctx.st, 4 * w + 40, 4 * h + 40)
        cy = 2 * h + 20
        try:
            ink = _x8_ink_y(G.draw(scratch, s["glyph"], 2 * w + 20, cy, w, h, params=dict(s["pose"])))
        except Exception:                          # (a drawing that cannot be measured keeps its box)
            ink = None
        t, b = (max(0.0, ink[0] - (cy - h / 2)), max(0.0, cy + h / 2 - ink[1])) if ink else (0.0, 0.0)
        _X8_BLANK[key] = (t, b) if t + b > .06 * h and t + b < .8 * h else (0.0, 0.0)
    return _X8_BLANK[key]


def _x8_head_room(F, row, gs, icon_h, head_h, hw):
    """The room a row of steps needs over its tallest drawing for the labels written over the drawings. A label
    asked over its own step ("label_side": "above") stands on that drawing, so over a shorter drawing it may need
    no room at all: the row then starts at the top of the panel, with no empty band under the panel letter."""
    if not head_h:
        return 0.0
    need = [0.0]
    for s in row:
        if not (s["glyph"] and s["label"] and F.over(s)):
            continue
        if F.head != "bar" and s.get("label_side") == "above":
            own = len(wrap(F.ctx.label(s["id"], s["label"]), hw[s["id"]], F.fs, F.b(s))) * F.fs * 1.2
            need.append(F.size(s, gs)[1] / 2 + 3 + own + 1 - icon_h / 2)
        else:
            need.append(head_h + 4)
    return max(need)


def _x8_second_row(ts, sc, tick_text, size):
    """Whether two times of an axis would touch on one line (the later one then takes a second line)."""
    prev_r = -1e9
    for t in ts:
        w = measure(tick_text[t], size)
        if sc(t) - w / 2 < prev_r + 3:
            return True
        prev_r = sc(t) + w / 2
    return False


def _x8_hook_plan(ctx, evs, sc, size, k, page1):
    """Where the names of events stand when each is written at the axis after a small hooked arrow: one entry
    for each time, {"x", "es", "lbl", "w", "lv", "dir"}. A name that would reach the next hook stands a line
    higher (its riser is longer), so no riser crosses a name; a name that would leave the page is written
    before its hook, which then turns left."""
    merged = {}
    for e in evs:
        if ctx.label(e["id"], e["label"]):
            merged.setdefault(e["t"], []).append(e)
    out = []
    run = 4.2 * k + 1.5                            # the hook and the gap before the name
    for t, es in sorted(merged.items()):
        lbl = " / ".join(ctx.label(e["id"], e["label"]).replace("\n", " ") for e in es)
        w = measure(lbl, size, True)
        x = sc(t)
        d = 1 if x + run + w <= page1 else -1
        out.append({"x": x, "es": es, "lbl": lbl, "w": w, "lv": 0, "dir": d,
                    "l": x if d > 0 else x - run - w, "r": x + run + w if d > 0 else x})
    for i in range(len(out) - 2, -1, -1):          # from the right: a name over the hooks it reaches
        over = [q["lv"] for q in out[i + 1:] if q["l"] < out[i]["r"] + 2.5]
        out[i]["lv"] = 1 + max(over) if over else 0
    return out


def _x8_hooks(ctx, plan, y0, lvl_h, size, k, y_base):
    """Draw the names of a hook plan: a short riser from y_base (the axis, or the top of the times over it), a
    hook to the right with a small head, the name in bold after it. y0: the middle of the lowest line of names."""
    doc, st = ctx.doc, ctx.st
    run, hd = 4.2 * k, 1.9 * k
    for L in plan:
        e, x, d = L["es"][0], L["x"], L["dir"]
        own = ctx.o(e["id"]).get("color") or e.get("color")
        col = ctx.color(e["id"], e.get("color"), "accent") if own else st.ink
        ym = y0 - L["lv"] * lvl_h - size * .5
        xe = x + d * run
        body = (f'<path class="sc-hook" d="M{f(x)},{f(y_base)} L{f(x)},{f(ym)} L{f(xe - d * hd * .8)},{f(ym)}" '
                f'{doc.line_paint(col, max(st.line * 1.25, .6))}/>'
                f'<path d="M{f(xe)},{f(ym)} L{f(xe - d * hd)},{f(ym - hd * .55)} '
                f'L{f(xe - d * hd)},{f(ym + hd * .55)} Z" '
                f'fill="{col}"/>')
        lx, ly = ctx.at(f"lbl-{e['id']}", xe + d * 1.5, ym)
        body += doc.text(lx, ly, L["lbl"], size=size, weight="bold", anchor="start" if d > 0 else "end",
                         color=col, eid=f"lbl-{e['id']}", cls="sc-label sc-movable")
        ids = " ".join(q["id"] for q in L["es"][1:])
        doc.add("events", f'<g id="{esc(e["id"])}" class="sc-el sc-event sc-event-hook" data-kind="event" '
                          f'data-label="{esc(L["lbl"])}"' + (f' data-also="{esc(ids)}"' if ids else "")
                          + f'>{body}</g>')
        doc.box(e["id"], L["l"], ym - size * .6, L["r"] - L["l"], max(y_base - ym + size * .6, size * 1.2),
                kind="event", label=L["lbl"])


def _x8_minor_ticks(doc, spans, ts, sc, breaks, y_axis, k, x_end):
    """Small ticks through spans of the axis ("minor_ticks": [{"t", "t_end", "step"}]). Past the last time of a
    run of even steps (before a break of the axis) they keep that run's pitch and stop short of the break."""
    st = doc.style
    out, seen = [], set()
    for sp in spans:
        t, step = sp["t"], sp["step"]
        n = 0
        while t <= sp["t_end"] + 1e-6 and n < 400:
            n += 1
            lo = max([a for a in ts if a <= t + 1e-9], default=None)
            hi = min([b for b in ts if b > t + 1e-9], default=None)
            x = None
            if lo is not None and abs(t - lo) < 1e-6:
                x = None                           # (a time of the axis has its own tick)
            elif lo is not None and hi is not None:
                brk = [b for b in breaks if sc(lo) < b < sc(hi)]
                if not brk:
                    x = sc(lo) + (sc(hi) - sc(lo)) * (t - lo) / (hi - lo)
                else:                              # over a break: at the pitch of the step before
                    prev = max([a for a in ts if a < lo], default=None)
                    if prev is not None:
                        x = sc(lo) + (sc(lo) - sc(prev)) * (t - lo) / (lo - prev)
                        x = x if x < min(brk) - 4.5 * k else None
            if x is not None and x < x_end - 1 and round(x, 1) not in seen:
                seen.add(round(x, 1))
                out.append(f"M{f(x)},{f(y_axis - 1.5 * k)} L{f(x)},{f(y_axis + 1.5 * k)}")
            t += step
    return (f'<path class="sc-minor-ticks" d="{" ".join(out)}" {doc.line_paint(st.ink, st.line * .7)}/>'
            if out else "")


def _x8_hooked(tl, events):
    """Whether a timeline's events are written at the axis on hooked arrows: asked for ("event_style": "hook"),
    events not boxes, the axis a line, and no event over the axis has a drawing."""
    return (tl.get("event_style") == "hook" and not tl.get("boxes")
            and (tl.get("axis") or {}).get("style") != "chevrons"
            and not any(e.get("glyph") for e in events
                        if e["kind"] == "point" and not e.get("groups") and e.get("side") != "below"))


def _x8_letter_w(spec, lsize):
    """The width the figure's panel letter takes in the top left corner (0 without a letter, or when hidden)."""
    L = str(spec.get("letter") or "")
    if not L or ((spec.get("overrides") or {}).get("panel-letter") or {}).get("hidden"):
        return 0.0
    return lsize * .75 * len(L) + 3 + 2


def _x8_badge(doc, x, y, n, color=None):
    """A step's number in white on a filled disc in a tint of the accent (or of the colour given)
    ("numbering": "tint"). In a style without fills: the outlined circle."""
    st = doc.style
    if st.fill == "none":
        return step_badge(doc, x, y, n)
    base = S.resolve_color(color, st, "accent") if color else st.color("accent")
    r = st.small_size * .8
    return (f'<circle class="sc-number-tint" cx="{f(x)}" cy="{f(y)}" r="{f(r)}" fill="{S.mix(base, st.bg, .45)}"/>'
            + doc.text(x, y, str(n), size=r * 1.3, weight="bold", color=st.bg, cls="sc-number-text"))


def _x8_emphasis(svg, lines, phrase):
    """A part of a label in bold ("emphasis": words of the label): the text element with those words in a bold
    span, on every line they fall on. Unchanged when the words are not in the label."""
    ph = str(phrase or "").split()
    words = [w for ln in lines for w in ln.split()]
    at = next((i for i in range(len(words) - len(ph) + 1) if words[i:i + len(ph)] == ph), None) if ph else None
    if at is None:
        return svg
    i = 0
    for ln in lines:
        ws = ln.split()
        on = [at <= i + j < at + len(ph) for j in range(len(ws))]
        i += len(ws)
        out, j = [], 0
        while j < len(ws):
            e = j
            while e < len(ws) and on[e] == on[j]:
                e += 1
            seg = esc(" ".join(ws[j:e]))
            out.append(f'<tspan class="sc-emphasis" font-weight="bold">{seg}</tspan>' if on[j] else seg)
            j = e
        if any(on) and f">{esc(ln)}<" in svg:
            svg = svg.replace(f">{esc(ln)}<", f'>{" ".join(out)}<', 1)
    return svg


def _x8_repeat_heads(ctx, cols, src, kids, mode):
    """The stages whose arms repeat their first small step ("repeat_heads": true): {stage id: [arm ids]}. The
    stage is then a compact block of its own: its row, short arrows that fan out, and a copy of each arm's first
    small step (words in an outline) at the end of its arrow, level with that arm's row; the arms start again
    with their own first step, and no long arrow crosses from the stage to them. Only where the stage stands
    alone in its column, every arm is a stage that comes from it alone, and each begins with words (no drawing)."""
    out = {}
    for li, col in enumerate(cols[:-1]):
        if len(col) != 1 or not col[0].get("repeat_heads") or mode[col[0]["id"]] != "chain":
            continue
        p, nxt = col[0]["id"], cols[li + 1]
        arms = [s for s in nxt if src[s["id"]] == [p]]
        heads = [[c for c in s.get("chain") or [] if not ctx.hidden(c["id"])] for s in arms]
        if len(arms) >= 2 and len(arms) == len(nxt) == len(kids[p]) and all(
                mode[s["id"]] == "chain" and h and not h[0]["glyph"] and s.get("linked") is not False
                for s, h in zip(arms, heads)):
            out[p] = [s["id"] for s in arms]
    return out


def _x8_repeat_w(F, s, rep_, by, gs):
    """(the width of the stage's row, the run of its fan of arrows, the width of the widest copy)."""
    M = F.stage(s, gs)
    arms = [F.stage(by[k_], gs) for k_ in rep_[s["id"]]]
    half = (len(arms) - 1) / 2 * max(K["up"] + K["down"] for K in arms)      # how far the outer arrows climb
    return M["row_w"], max(F.gap_at(gs) * .75, 14.0, half * .5), max(K["ws"][0] for K in arms)


def _x8_repeat_draw(F, s, rep_, by, stages, left, cy, gs, n):
    """Draw a stage that repeats its arms' first steps: the stage (its heading level with its arms' headings),
    the copies at the level of their arms, and the arrows that fan out to them."""
    ctx, doc, st = F.ctx, F.doc, F.st
    arms = rep_[s["id"]]
    M = stages[s["id"]]
    row_w, fan, cw_ = _x8_repeat_w(F, s, rep_, by, gs)
    F.draw_stage(s, left + M["w"] / 2, cy, gs, n=n, head_y=min(F.ext[k_][1] for k_ in arms) if M["hh"] else None)
    x0 = F.at[s["id"]][3]
    paint, head = doc.line_paint(F.m["arrow"], st.line), f' marker-end="{doc.marker("arrow", F.m["arrow"])}"'
    for k_ in arms:
        K = stages[k_]
        c = K["items"][0]
        twin = dict(c, id=c["id"] + "-copy", label=ctx.label(c["id"], c["label"]))
        F.draw(twin, left + row_w + fan + cw_ / 2, F.at[k_][1], K["ws"][0], K["zs"], K["ih"], K["capw"][c["id"]],
               mode="text", cls="sc-el sc-step sc-substep sc-repeat")
        tx, ty = F.at[twin["id"]][2] - 4.5, F.at[twin["id"]][1]
        doc.add("connectors", f'<g id="{esc(k_)}-arrow" class="sc-el sc-flow sc-join-fan" data-kind="flow">'
                              f'<path d="M{f(x0 + 3)},{f(F.at[s["id"]][1])} L{f(tx)},{f(ty)}" {paint}{head}/></g>')
    ys = [F.ext[c_["id"] + "-copy"] for k_ in arms for c_ in stages[k_]["items"][:1]]
    x_, y_, r_, b_ = F.ext[s["id"]]
    F.ext[s["id"]] = (x_, min([y_] + [e[1] for e in ys]), max([r_] + [e[2] for e in ys]),
                      max([b_] + [e[3] for e in ys]))


def _x8_stage_up(F, items, ws, gaps, capw, zs, ih, sub_h, hw, hh):
    """How far a stage reaches over the line of its row. Its heading stands on the small steps under it (those
    that begin within the heading's width); a taller small step further along the row rises beside the heading,
    so a row with one tall drawing at its end is no deeper than that drawing."""
    fs = F.fs
    x, under, rest = 0.0, [0.0], [0.0]
    for c, w, g_ in zip(items, ws, gaps):
        x += g_
        if c.get("blank"):
            x += w
            continue
        if c["glyph"]:
            gh = F.size(c, zs)[1]
            h = gh / 2
            if sub_h and c["label"] and F.over(c):
                own = len(wrap(F.ctx.label(c["id"], c["label"]), capw[c["id"]], fs, F.b(c))) * fs * 1.2
                h = gh / 2 + 3 + own if F.head != "bar" and c.get("label_side") == "above" else ih / 2 + 4 + sub_h
        else:
            h = max(F.label_h(c, capw[c["id"]]), F.words_h(c, capw[c["id"]])) / 2
        # (words alone are centred in their slot: they begin at its middle less half their width)
        start = x if c["glyph"] else x + (w - F.text_w(c, capw[c["id"]])) / 2
        (under if start - max(0.0, (F.size(c, zs)[0] - w) / 2 if c["glyph"] else 0) < hw + 3 else rest).append(h)
        x += w
    return max(max(under) + (hh + 5 if hh else 0), max(rest))


def _x8_series(labs, lo, hi, give=.3, gap=1.5):
    """Place a row of drawings at their ticks (L["x"], width L["iw"] * L["q"]) so that no two touch and none
    leaves lo..hi: each may stand up to `give` of a step from its tick, and a run of neighbours moves together
    into the room the others leave. Only when a run still does not fit are its drawings made smaller, all of
    the run by one factor. Sets L["ix"] and L["q"]."""
    n = len(labs)
    step = [min([abs(labs[i]["x"] - labs[j]["x"]) for j in (i - 1, i + 1) if 0 <= j < n] + [1e6]) for i in range(n)]
    step = [0.0 if s_ >= 1e6 else s_ for s_ in step]

    def w(i):
        return labs[i]["iw"] * labs[i]["q"]

    def sep(i):                                    # between drawing i - 1 and drawing i
        return (w(i - 1) + w(i)) / 2 + gap if w(i - 1) and w(i) else 0.0

    def bounds(i):
        a = max(labs[i]["x"] - give * step[i], lo + w(i) / 2)
        b = min(labs[i]["x"] + give * step[i], hi - w(i) / 2)
        return a, b
    for _ in range(400):
        pos, start, bad = [], 0, None
        for i in range(n):
            a, b = bounds(i)
            if a > b + .01 and w(i):               # too wide for the page at its own tick
                bad = (i, i)
                break
            x = a if not i else max(a, pos[-1] + sep(i))
            if not i or x <= a + 1e-6:
                start = i                          # (a new run begins where a drawing stands free of the one before)
            if x > b + .01:
                bad = (start, i)
                break
            pos.append(x)
        if bad is None:
            break
        run = [j for j in range(bad[0], bad[1] + 1) if labs[j]["iw"] and labs[j]["q"] > .3]
        if not run:
            break
        for j in run:
            labs[j]["q"] = max(.3, labs[j]["q"] * .97)
    if len(pos) < n:                               # (nothing more gives way: each at its tick)
        for L in labs:
            L["ix"] = L["x"]
        return
    top = [0.0] * n                                # the rightmost place of each that leaves room for those after it
    for i in range(n - 1, -1, -1):
        top[i] = bounds(i)[1] if i == n - 1 else min(bounds(i)[1], top[i + 1] - sep(i + 1))
    for i, L in enumerate(labs):                   # as near its tick as its neighbours allow
        low = pos[i] if not i else max(pos[i], labs[i - 1]["ix"] + sep(i))
        L["ix"] = min(max(L["x"], low), max(top[i], low))


def _x8_devices(devs, page0, page1, small, k, lone=True, gap=3.0):
    """The sizes and places of the devices drawn over their periods. Each is drawn at the size asked and may be
    wider than its bracket; where two neighbours would then touch, they are made smaller, but not under the
    width of their own bracket. Sets gw, gh, cx, h, l and r of each (l, r: what it takes of its lane; when
    only devices stand on this side of the axis, that is its bracket, and "bl", "br" are its drawing and name)."""
    devs.sort(key=lambda it: (it["a"] + it["b"]) / 2)

    def place():
        for it in devs:
            wid = max(it["gw"], it["lw"])
            it["cx"] = min(max((it["a"] + it["b"]) / 2, page0 + wid / 2), page1 - wid / 2)
            it["l"], it["r"] = min(it["a"] + 2, it["cx"] - wid / 2), max(it["b"] - 2, it["cx"] + wid / 2)
            it["h"] = it["gh"] + 2 + len(it["lines"]) * small * 1.2 + 3 + 3 * k + 2
    for it in devs:
        it["gw"], it["gh"] = it["want"]
        if it["gw"] > page1 - page0:
            it["gw"], it["gh"] = page1 - page0, it["gh"] * (page1 - page0) / it["gw"]
    for _ in range(80):
        place()
        again = False
        for p, n in zip(devs, devs[1:]):
            if p["cx"] + max(p["gw"], p["lw"]) / 2 + gap > n["cx"] - max(n["gw"], n["lw"]) / 2:
                for d in (p, n):
                    if d["gw"] > max(d["fit"], d["lw"]) + .05:      # (a drawing no wider than its words gains nothing)
                        q = max(.95, max(d["fit"], d["lw"]) / d["gw"])
                        d["gw"], d["gh"], again = d["gw"] * q, d["gh"] * q, True
        if not again:
            break
    place()
    wide = any(it["l"] < it["a"] + 1.9 or it["r"] > it["b"] - 1.9 for it in devs)
    if lone and wide and len(devs) > 1:           # brackets side by side share a lane: a drawing wider than its own
        for it in devs:                           # stands over the end of its neighbour's bracket, clear of its name
            wid = max(it["gw"], it["lw"])
            it["bl"], it["br"] = it["cx"] - wid / 2, it["cx"] + wid / 2
            it["l"], it["r"] = it["a"] + 2, max(it["b"] - 2, it["a"] + 3)


def _x8_wrap(text, lim, size, bold=False):
    """The words of a box on lines of at most lim, as few as the plain wrap needs, but broken where the lines
    come out most alike in length, and never just before a word of one or two letters (a short word stays
    with the word before it). A line break given in the text ("\n") is kept."""
    out = []
    for para in str(text).split("\n"):
        first = wrap(para, lim, size, bold)
        words, n = para.split(), len(first)
        if n < 2 or len(words) > 12 or " ".join(first).split() != words:      # (a long word cut in pieces: as it is)
            out += first
            continue
        best = None
        for cuts in itertools.combinations(range(1, len(words)), n - 1):
            lines = [" ".join(words[a:b]) for a, b in zip((0,) + cuts, cuts + (len(words),))]
            ws = [measure(ln, size, bold) for ln in lines]
            if max(ws) > lim + .01:
                continue
            cost = max(ws) - min(ws) + sum(lim for c in cuts if len(words[c]) <= 2)
            if best is None or cost < best[0] - 1e-6:
                best = (cost, lines)
        out += best[1] if best else first
    return out


# ------------------------------------------------------------------ helpers added in round 9
def _x9_lane_words(text, room, size, bold, page_scale=1.0):
    """The words at the start of a lane, never cut and never under 5 pt in print: on one line; else set a
    little smaller (to the print floor, or FLOOR of their size); else on as many lines as they need at that
    size (the lane is then made as tall as its words). -> (text, size)."""
    w = measure(text, size, bold)
    if w <= room or room <= 0:
        return text, size
    low = max(FLOOR, min(1.0, 5.05 / (size * max(page_scale, .01))))
    if w * low <= room:
        return text, size * room / w
    for q in (1.0, low):                           # two lines at the full size, before more lines at the floor
        lines = wrap(text, room / q, size, bold)
        if len(lines) <= 2 or q == low:
            return "\n".join(lines), size * q
    return text, size


def _x9_letter_line(tl, lsize, small):
    """Where a timeline with names on hooks starts so that those names (and its title) stand on the panel
    letter's line: in the top margin, but low enough for the axis's own name (at the left, on the line of the
    times) to stay clear of the letter's corner."""
    y = lsize * .95 - small * 1.15 + .8            # the names' baseline on the letter's
    if tl.get("axis_label") and tl.get("times") == "above":
        y = max(y, lsize * 1.25 + .3 - small * 1.37)
    return max(y, 1.0)


def _x9_pinned(ts, sc, breaks, pins, x0, x1, rigid=(), floor=6.0):
    """An axis with some of its times set at a share of its length ("axis_share": [{"t": 64, "at": 0.6}]: the
    tick of week 64 stands at six tenths of the axis). The first and the last time stay; between two fixed
    times the steps of a packed series (rigid) keep their length and the other steps share what is left, none
    under `floor`. A share that leaves too little room is moved as far as the room allows. -> (the new scale,
    the break marks moved with their gaps)."""
    old = {t: sc(t) for t in ts}
    idx = {t: i for i, t in enumerate(ts)}
    pairs = list(zip(ts, ts[1:]))
    want = {p["t"]: x0 + p["at"] * (x1 - x0) for p in pins if p["t"] in idx and ts[0] < p["t"] < ts[-1]}
    if not want:
        return sc, breaks

    def least(i, j):                               # the least length of the stretch from ts[i] to ts[j]
        return sum(old[b] - old[a] if (a, b) in rigid else min(floor, old[b] - old[a]) for a, b in pairs[i:j])
    new = {ts[0]: old[ts[0]], ts[-1]: old[ts[-1]]}
    knots = [ts[0]] + sorted(want) + [ts[-1]]
    for a, b in zip(knots, knots[1:]):
        if b != ts[-1]:
            new[b] = max(new[a] + least(idx[a], idx[b]), min(want[b], new[ts[-1]] - least(idx[b], len(ts) - 1)))
        seg = pairs[idx[a]:idx[b]]
        held = sum(old[q] - old[p] for p, q in seg if (p, q) in rigid)
        free = sum(old[q] - old[p] for p, q in seg if (p, q) not in rigid)
        span = new[b] - new[a]
        fr, ff = (1.0, (span - held) / free) if free > 0 and span > held else (span / max(held + free, 1e-6),) * 2
        x = new[a]
        for p, q in seg[:-1]:
            x += (old[q] - old[p]) * (fr if (p, q) in rigid else ff)
            new[q] = x

    def scale(t):
        if t in new:
            return new[t]
        for a, b in pairs:
            if a <= t <= b:
                return new[a] + (new[b] - new[a]) * (t - a) / (b - a)
        return x0 if t < ts[0] else x1
    moved = []
    for bx in breaks:
        gap = next(((a, b) for a, b in pairs if old[a] < bx < old[b]), None)
        moved.append((new[gap[0]] + new[gap[1]]) / 2 if gap else bx)
    return scale, moved


def _x9_slot(F, c, j, zs, gap):
    """One small step of a stage: (the gap before it, the width of its slot, the width its words may use)."""
    cap = F.ctx.label(c["id"] + "-arrow", c.get("arrow", ""))
    g_ = (max(gap, measure(cap, F.caps) + 10) if j else 0.0)
    if c.get("blank"):
        return g_, .5 * zs, .5 * zs
    if c["glyph"]:
        gw = F.size(c, zs)[0]
        capw = max(gw + gap - 6, F.need(c))
        return g_, max(gw, .5 * zs, F.text_w(c, capw) - gap + 6), capw
    capw = F.words() * .8
    return g_, max(F.text_w(c, capw), 10.0), capw


def _x9_columns(F, s, items, ws, gaps, zs, gap):
    """Stages one over the other of which one leaves a place empty ({"blank": true} in its chain) stand in
    columns: each slot as wide as the widest at its place, so the small step after the empty place stands
    under the same step of the row above, and a long arrow runs to it through the empty place."""
    peers = [[c for c in o.get("chain") or [] if not F.ctx.hidden(c["id"])] for o in getattr(F, "peers", {}).get(
        s["id"], [])]
    if not any(c.get("blank") for row in [items] + peers for c in row):
        return ws, gaps
    ws, gaps = list(ws), list(gaps)
    for j, c in enumerate(items):
        got = [] if c.get("blank") else [ws[j]]
        for row in peers:
            if j < len(row):
                g_, w_, _ = _x9_slot(F, row[j], j, zs, gap)
                gaps[j] = max(gaps[j], g_)
                got += [] if row[j].get("blank") else [w_]
        ws[j] = max(got) if got else ws[j]
    return ws, gaps


def _x9_snug(ctx, rep_, by):
    """The ids of the words in circles of a block of repeated heads (the stage's own, the arms' first small
    steps and their copies): drawn a little smaller, close round their words, so the block stays shallow."""
    out = set()
    for p, arms in rep_.items():
        for i in [p] + list(arms):
            for c in by[i].get("chain") or []:
                if not c["glyph"] and c.get("shape") == "circle" and not c.get("size"):
                    out |= {c["id"], c["id"] + "-copy"}
    return out


def _x9_word_ys(svg):
    """The tops and bottoms of the lines of words in a drawing's svg (an axis word under a small chart belongs
    to the drawing: the room it stands in is not an empty band)."""
    ys = []
    for tag in re.findall(r"<text\b[^>]*>", svg):
        m, z = re.search(r'\by="(-?[\d.]+)"', tag), re.search(r'\bfont-size="([\d.]+)"', tag)
        if m and z and "transform=" not in tag:
            ys += [float(m.group(1)) - float(z.group(1)) * .8, float(m.group(1)) + float(z.group(1)) * .25]
    return ys


def _x9_over_room(spec, room, tops, y_min):
    """The room the brackets over a figure's steps need over its top. A bracket over steps that stand lower
    than the top of the figure (two inputs beside a row with headings) uses the room over its own steps: no
    blank band is left over the whole figure for it."""
    spare = [min(tops[i] for i in b["steps"] if i in tops) - y_min for b in spec.get("brackets") or []
             if b.get("side") == "above" and any(i in tops for i in b["steps"])]
    return max(0.0, room - min(spare)) if spare and room else room
