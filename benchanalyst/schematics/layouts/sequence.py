"""Gene, protein and construct maps: tracks stacked top to bottom (or side by side in a row), each with its name.

Drawn as the journals draw them (docs/SCHEMATICS-DESIGN-STUDY.md, the sequence section): flat fills, no shading;
every label centred in its box on both axes, and a box at least as wide as its label, else the label is set
smaller and then goes outside on a leader; one height for every part in a row; small numbers on the boundaries.

    construct  SBOL Visual parts on the DNA baseline, left to right; box parts (coding sequences, regions) sized
               to their label, the label centred in the body; the other parts' labels on one line above
    fusion     an expression construct as abutting boxes (tag | protease site | protein | ...), each as wide as its
               name, coloured by kind: the way methods figures show what was cloned
    gene       exons as boxes (coding tall, UTR short) on a plain intron line, the strand shown by the TSS arrow;
               exon numbers in the boxes when asked; loxP and FRT as triangles on the line; a scale bar or a ruler
    protein    the chain from 1 to its length as butted flat segments (or spaced rounded boxes), the numbers of
               their boundaries over or under the bar; hatched for disordered regions
    genome     the same bar on a nucleotide scale (ORFs on a genome), with a ruler
    residues   the sequence in blocks of ten with positions, highlighted stretches shaded and named
    drawing    one drawn element with its name (an RNA fold under the locus that encodes it)

Shared by the map tracks: sites as call-outs (a marker on the bar, the label on a leader, fanned so that no two
labels touch, above or below), brackets over a run of segments, insertions (a caret and the cassette) and deletions
(a dashed gap), a ruler, and a zoom (two hairlines from a region of one track to the ends of the next).

The manner follows the style's card token: "plain" (Nature) butts square segments with no outline, regular type,
white on a dark fill and black on a pale one, black hairline arrows; "outline" (Science) the same with a thin ink
keyline; "tint" (Cell and the house style) keeps the darker outline and bold names.
"""

import math
import re

from .. import glyphs as G
from .. import styles as S
from ..svg import esc, f, measure
from .common import MARGIN, Ctx, hbracket, pack_1d

DOMAIN_ROLES = ("accent_2", "accent", "enzyme", "kinase", "ligand", "tf", "receptor", "mitochondrion", "pathogen")
BOX_PARTS = ("cds", "engineered_region", "utr", "operator")
FP = {"gfp": "gfp", "egfp": "gfp", "mneongreen": "gfp", "venus": "yfp", "yfp": "yfp", "mcherry": "mcherry",
      "mscarlet": "mcherry", "tdtomato": "tdtomato", "rfp": "rfp", "cfp": "cfp", "bfp": "bfp", "mturquoise": "cfp"}
MIN_FS = 5.0                             # the smallest type a label is shrunk to before it moves outside its box


def _fp_color(label, st):
    low = re.sub(r"[^a-z]", "", label.lower())
    for k_, v in FP.items():
        if k_ in low:
            return S.resolve_color(v, st)
    return None


def _journal(st):
    """True in the styles that draw maps as Nature and Science do (no card, or a keyline card)."""
    return st.card in ("plain", "outline") and st.fill != "none"


def _name_weight(st):
    return None if st.card in ("plain", "outline") else "bold"


def _on(fill, st):
    """The colour of a name on a fill: by luminance in the journals' manner (white on saturated, ink on pale)."""
    if st.fill == "none":
        return st.ink
    if _journal(st):
        return "#FFFFFF" if S.luminance(fill) < .5 else st.ink
    return S.text_on(fill, st)


def _outline(ctx, t):
    """The keyline asked for round the boxes of a track ("ink": a dark hairline round every one; "none": no
    line), by the track or by the figure; None: as the style draws them."""
    return t.get("outline") or ctx.spec.get("outline")


def _keyline(st, outline, fill):
    """The stroke of a box under an outline option: (colour, width)."""
    if outline == "none":
        return fill, .25
    if outline == "tone":                # a darker tone of the box's own fill
        return S.darker(fill, .3), max(.4, st.stroke * .8)
    return st.ink, max(.5, st.stroke * .8)


def _butted(ctx, t):
    return (t.get("segments") or ctx.spec.get("segments") or "butted") != "spaced"


def _floor(size):
    """The smallest size a label of this size is shrunk to: about 0.72 of it, never under MIN_FS."""
    return min(size, max(MIN_FS, size * .72))


def _fit(lbl, w, size, bold, pad=3.0):
    """The size at which lbl fits in w (down to the floor), or None when it does not fit even then."""
    s, lo = size, _floor(size)
    while s >= lo - .01:
        if measure(lbl, s, bold) <= w - pad:
            return s
        s = lo if lo < s < lo + .5 else s - .5
    return None


def _fit_in(lbl, w, h, size, bold, pad=3.0):
    """How a name goes into a segment w wide and h tall: (size, turned). Level at its size or smaller (down to
    the floor, there with less air at its sides); else turned to read upward when the bar is tall enough to hold
    it; None when neither fits and the name must go outside."""
    s = _fit(lbl, w, size, bold, pad)
    if s:
        return s, False
    lo = _floor(size)
    if measure(lbl, lo, bold) <= w - min(pad, 1.6):
        return lo, False
    s = size
    while s >= lo - .01:
        if measure(lbl, s, bold) <= h - 2 and s * 1.08 <= w - .6:
            return s, True
        s = lo if lo < s < lo + .5 else s - .5
    return None


def layout(doc, spec, W):
    ctx = Ctx(doc, spec)
    st = doc.style
    doc.flat = True                      # maps are flat: shading on a box reads as noise
    fs = st.font_size
    ctx.geo = {}                         # track id -> where its bar is (for zoom lines between tracks)
    ctx.said = {}                        # track id -> what the layout could not do as asked (a note on its box)
    ctx.band = {}                        # track id -> (where what stands over its bar starts, how deep that is)
    ctx.below = {}                       # track id -> [(x0, x1, bottom)] of what stands under its bar
    tracks = [t for t in spec["tracks"] if not ctx.hidden(t["id"])]
    k = max(.9, min(1.4, W / 480))
    nw = None if st.card == "plain" else "bold"          # Nature sets track names in regular weight
    rows = []
    for t in tracks:
        if rows and t.get("row") is not None and rows[-1][0].get("row") == t.get("row"):
            rows[-1].append(t)
        else:
            rows.append([t])
    compact = bool(spec.get("compact"))
    # the names of the tracks: in a column at the left; over the tracks when asked, and in a narrow figure
    # (under about 70 mm a column of names would take a quarter of the width from the maps)
    above_all = spec.get("labels") == "above" or (spec.get("labels") != "left" and (compact or W < 200))
    # a track's name is never larger than the names in its segments
    ls = min(fs, st.small_size + .5) if any(t["type"] in ("protein", "genome", "gene") for t in tracks) else fs
    ctx.vgap = (7 if compact else 12) * k

    def at_right(t, row):                # "name_side": "right": the name after the bar's right end
        return t.get("name_side") == "right" and len(row) == 1 and t["type"] != "drawing" \
            and not t.get("vertical") and bool(t.get("label"))

    def in_column(t, row):
        return not above_all and len(row) == 1 and t["type"] != "drawing" and not t.get("vertical") \
            and not at_right(t, row)

    lab_w = max([measure(ctx.label(t["id"], t["label"]), ls, nw == "bold")
                 for row in rows for t in row if t.get("label") and in_column(t, row)] + [0])
    if lab_w + 10 > W * .24 and W < 300 and spec.get("labels") != "left":
        above_all, lab_w = True, 0       # a name that would be broken over lines in a one-column figure
    lab_w = min(lab_w + 10, W * .24) if lab_w else 0
    y = MARGIN + (st.title_size * 2 if spec.get("show_title") and spec.get("title") else 0)
    shared = {}
    if spec.get("same_scale"):
        for t in tracks:
            if t["type"] in ("gene", "protein", "genome") and not t.get("zoom_of") and not t.get("full_width"):
                shared[t["type"]] = max(shared.get(t["type"], 0), t.get("length") or 0)
    # tracks drawn to one scale keep one right-hand margin: the room the longest tail (pale letters after a
    # bar's end) needs beyond the free end of its own bar
    ctx.pad_r = {}
    for t in tracks:
        if t.get("tail") and shared.get(t["type"]) and not t.get("zoom_of") and not t.get("full_width"):
            free = (W - 2 * MARGIN - lab_w - 12) * (1 - (t.get("length") or 0) / shared[t["type"]])
            need = measure(ctx.label(f"{t['id']}-tail", t["tail"]), st.small_size + .5) + 3 - free
            ctx.pad_r[t["type"]] = max(ctx.pad_r.get(t["type"], 0), need)
    fns = {"construct": _construct, "fusion": _fusion, "gene": _gene, "protein": _protein, "genome": _protein,
           "residues": _residues, "drawing": _drawing}
    gx = (10 if compact else 18) * k
    fns = {ty: (lambda ctx_, t_, *a, _f=fn: (_vertical if t_.get("vertical") else _f)(ctx_, t_, *a))
           for ty, fn in fns.items()}
    # one size for the site labels of the whole figure: where a close fan of call-outs had to be set smaller, the
    # labels of the other tracks follow it (found by drawing every track once for what it reports)
    ctx.site_fs, ctx.site_seen = None, st.small_size
    if any(t.get("sites") for t in tracks):
        for row in rows:
            wts = [max(.2, float(t.get("width") or 1)) for t in row]
            free = W - 2 * MARGIN - 4 - gx * (len(row) - 1)
            cl = MARGIN
            for t, wt in zip(row, wts):
                cw = free * wt / sum(wts)
                if t.get("sites"):
                    sh = shared.get(t["type"]) if not t.get("zoom_of") and not t.get("full_width") else None
                    _dry(ctx, fns[t["type"]], ctx, t, cl + (lab_w if in_column(t, row) else 0), cl + cw, 0, k, sh)
                cl += cw + gx
        if ctx.site_seen < st.small_size - .01:
            ctx.site_fs = ctx.site_seen
    for row in rows:
        n = len(row)
        letter = next((t for t in row if t.get("letter") and not ctx.hidden(f"letter-{t['id']}")), None)
        near = min([t["gap"] for t in row if t.get("gap")] + [1])    # "gap": set closer under (or further from)
        far = max([t["gap"] for t in row if t.get("gap")] + [1])     # the row over it
        gapf = near if near < 1 else far
        if gapf != 1 and y > MARGIN + 1:
            y += ctx.vgap * (gapf - 1)
        if letter:                       # a second panel starts here: its letter at the top left, as the figure's
            size = max(st.title_size, fs * 1.15)
            lw_, lh_ = size * .75 * len(letter["letter"]) + 3, size * 1.25
            top_ = y + ctx.vgap * .4 - MARGIN * .5 if y > MARGIN + 1 else 0
            lid = f"letter-{letter['id']}"
            lx, ly = ctx.at(lid, 2, top_ + size * .95)
            doc.moved.add(lid)
            doc.add("labels", f'<g id="{esc(lid)}" class="sc-el sc-letter" data-kind="letter">'
                    + doc.text(lx, ly, letter["letter"], size=size, anchor="start", weight="bold",
                               baseline="alphabetic", eid=f"{lid}-text") + "</g>")
            doc.box(lid, lx, ly - size * .95, lw_, lh_, kind="letter", label=letter["letter"])
            y = top_ + lh_
        shared_head = {}
        wts = [max(.2, float(t.get("width") or 1)) for t in row]
        free = W - 2 * MARGIN - 4 - gx * (n - 1)
        plans, cl = [], MARGIN
        for t, wt in zip(row, wts):
            cw = free * wt / sum(wts)
            col = in_column(t, row)
            lbl = ctx.label(t["id"], t["label"])
            cx0, cx1 = cl + (lab_w if col else 0), cl + cw
            rt = at_right(t, row) and bool(lbl)
            if rt:                       # room for the name after the bar (never more than two fifths of the row)
                cx1 -= min(measure(lbl, ls, nw == "bold") + _Q8_NAME_GAP * k, cw * .4)
            head = ls * 1.7 if lbl and not col and not rt and t["type"] != "drawing" else 0
            zg = 14 * k * gapf if t.get("zoom_of") and t["zoom_of"]["track"] in ctx.geo else 0
            sh = shared.get(t["type"]) if not t.get("zoom_of") and not t.get("full_width") else None
            _, _h, mid0 = _dry(ctx, fns[t["type"]], ctx, t, cx0, cx1, 0, k, sh)
            band = ctx.band.get(t["id"])
            share = 0                    # a name over the track stands in the band over the bar when it is free there
            if head and n == 1 and band and not zg and band[1] > 2 and \
                    cx0 + measure(lbl, ls, nw == "bold") + 6 <= band[0]:
                share = min(head, band[1])
                shared_head[t["id"]] = band[1] - head
            plans.append((t, col, lbl, cx0, cx1, head + zg - share, mid0, sh, head))
            cl += cw + gx
        y_keep = None
        t0 = row[0]
        z0 = t0.get("zoom_of")
        if n == 1 and t0.get("under") in ctx.geo and y > MARGIN + 1:
            y_keep = y                                       # a second row of the track over it: set close under
            y = ctx.geo[t0["under"]]["y1"] + 2.5 * k
        elif n == 1 and z0 and z0["track"] in ctx.geo and t0["type"] == "fusion" and not t0.get("vertical") \
                and not letter:
            # a zoomed row narrower than its column rises beside what stands under the bar it enlarges, when
            # nothing there is in its way or in the way of its two lines
            gs_ = ctx.geo[z0["track"]]
            g_ = _dry_geo(ctx, t0["id"], fns[t0["type"]], ctx, t0, plans[0][3], plans[0][4], 0, k, plans[0][7])
            if g_:
                za, zb = _zoom_span(gs_, z0)
                # ... and it may step a little sideways for that (still under its region): a row is placed by
                # the free ground beside a neighbouring name, not by the name's row
                dx_, clear = _q8_free_ground(ctx.below.get(z0["track"], []), za, zb, g_["xa"], g_["xb"],
                                             gs_["bot"], plans[0][3] + 2, plans[0][4] - 2)
                y_alt = max(gs_["bot"] + 7 * k, clear + 3) + plans[0][8] - plans[0][5]
                if y_alt < y - 1:
                    y_keep, y = y, y_alt
                    ctx.risen = getattr(ctx, "risen", set()) | {t0["id"]}
                    if dx_:
                        ctx.slide = {**getattr(ctx, "slide", {}), t0["id"]: dx_}
        heads = max(p[8] for p in plans)                     # the names over the tracks of a row: one line
        line = max(heads + p[5] - p[8] + p[6] for p in plans)   # and their bars share a centre line
        bottom = y
        for t, col, lbl, cx0, cx1, lead, mid0, sh, head in plans:
            ty = y + (line - mid0 if n > 1 else lead)
            nt0, had = len(doc.texts), set(doc.boxes)
            body, h, mid = fns[t["type"]](ctx, t, cx0, cx1, ty, k, sh)
            g_ = ctx.geo.get(t["id"])
            if g_:                       # what this track set under its bar (labels, brackets, a ruler)
                ctx.below[t["id"]] = [(tx_[1], tx_[1] + tx_[3], tx_[2] + tx_[4]) for tx_ in doc.texts[nt0:]
                                      if tx_[2] + tx_[4] > g_["bot"] + 1] + \
                    [(b_["x"], b_["x"] + b_["w"], b_["y"] + b_["h"]) for i_, b_ in doc.boxes.items()
                     if i_ not in had and b_.get("kind") in ("site", "region", "site-group", "ruler")
                     and b_["y"] + b_["h"] > g_["bot"] + 1]
            if lbl and col:
                lx, ly = ctx.at(f"lbl-{t['id']}", cx0 - 8, mid)
                body = doc.text(lx, ly, lbl, anchor="end", weight=nw, max_w=lab_w - 6, eid=f"lbl-{t['id']}",
                                size=ls, italic=t["type"] == "gene", cls="sc-label sc-movable") + body
            elif lbl and at_right(t, row):
                body = _q8_name_right(ctx, t, lbl, g_, doc.texts[nt0:], cx1, mid, ls, nw, k) + body
            elif lbl and head:
                zin = 4 if t.get("zoom_of") and t["id"] in ctx.geo and ctx.geo[t["id"]]["xa"] < cx0 + 8 else 0
                ny_ = y if n > 1 else ty - head
                if t["id"] in shared_head:                   # beside what stands over the bar, just over the bar
                    ny_ = ty + shared_head[t["id"]]
                elif t["id"] in ctx.geo:
                    ctx.geo[t["id"]]["head"] = ny_ - 1
                lx, ly = ctx.at(f"lbl-{t['id']}", cx0 + zin, ny_ + ls * .6)
                body = doc.text(lx, ly, lbl, anchor="start", weight=nw, eid=f"lbl-{t['id']}", size=ls,
                                italic=t["type"] == "gene", cls="sc-label sc-movable") + body
            o = ctx.o(t["id"])
            doc.moved.add(t["id"])
            moved = o.get("dx") or o.get("dy")
            tr = f' transform="translate({f(o.get("dx", 0))} {f(o.get("dy", 0))})"' if moved else ""
            said = "; ".join(dict.fromkeys(ctx.said.get(t["id"]) or []))
            if said:
                tr += f' data-note="{esc(said)}"'
            doc.add("tracks", f'<g id="{esc(t["id"])}" class="sc-el sc-track" data-kind="track" '
                              f'data-type="{t["type"]}" data-label="{esc(lbl)}"{tr}>{body}</g>')
            doc.box(t["id"], cx0, ty, cx1 - cx0, h, kind="track", label=lbl, **({"note": said} if said else {}))
            bottom = max(bottom, ty + h)
        y = max(bottom + ctx.vgap, y_keep or 0)
    for t in tracks:                     # zoom: two hairlines from a region of one track to the ends of another
        z = t.get("zoom_of")
        gs, gt = (ctx.geo.get(z["track"]), ctx.geo.get(t["id"])) if z else (None, None)
        if not gs or not gt or gt["top"] <= gs["bot"] + 4:
            continue
        a, b = _zoom_span(gs, z)
        for ha, hb in gs.get("hung") or ():          # a zoom line starts beside an arrow hung under the line
            a = ha - 1.5 if ha - 1 <= a <= hb + 1 else a
            b = hb + 1.5 if ha - 1 <= b <= hb + 1 else b
        drop = gs["y1"] if gs["y1"] > gs["bot"] + 2 and t["id"] not in getattr(ctx, "risen", ()) else gs["bot"]
        yt = gt.get("y0", gt["top"]) - 1
        via = f" L{{0}},{f(gt['head'])}" if gt.get("head") is not None and gt["head"] < yt - 2 else ""
        d = " ".join(f"M{f(x)},{f(gs['bot'] + .5)} L{f(x)},{f(drop + .5)}{via.format(f(xt))} L{f(xt)},{f(yt)}"
                     for x, xt in ((a, gt["xa"]), (b, gt["xb"])))
        hair = max(.4, st.line * .7)
        doc.add("tracks", f'<g id="zoom-{esc(t["id"])}" class="sc-el sc-zoom" data-kind="zoom" '
                          f'data-from="{esc(z["track"])}"><path d="{d}" '
                          f'{doc.line_paint(st.ink if st.fill == "none" else st.muted, hair)}/></g>')
        doc.box(f"zoom-{t['id']}", min(a, gt["xa"]), gs["bot"], max(b, gt["xb"]) - min(a, gt["xa"]),
                gt["top"] - gs["bot"], kind="zoom")
    doc.h = y - ctx.vgap + MARGIN


def _zoom_span(gs, z):
    """The x-extent on the source track that a zoom opens from: a numeric span, a run of parts, or all of it."""
    if z.get("start") is not None and z.get("end") is not None and gs.get("sx"):
        a, b = gs["sx"](z["start"]), gs["sx"](z["end"])
        return max(gs["xa"], min(a, b)), min(gs["xb"], max(a, b))
    parts = gs.get("parts") or {}
    if z.get("from") in parts or z.get("to") in parts:
        pa = parts.get(z.get("from")) or parts.get(z.get("to"))
        pb = parts.get(z.get("to")) or pa
        return min(pa[0], pb[0]), max(pa[1], pb[1])
    return gs["xa"], gs["xb"]


# ------------------------------------------------------------------ helpers
def _dry(ctx, fn, *a, **kw):
    """Call a drawing function for what it reports only: what it records (texts, boxes, geometry) is dropped."""
    doc = ctx.doc
    nt, boxes, geo, moved = len(doc.texts), dict(doc.boxes), dict(getattr(ctx, "geo", {})), set(doc.moved)
    said = {k_: list(v) for k_, v in getattr(ctx, "said", {}).items()}
    r = fn(*a, **kw)
    ctx.said = said
    del doc.texts[nt:]
    doc.boxes = boxes
    doc.moved = moved
    ctx.geo = geo
    return r


def _dry_geo(ctx, tid, fn, *a):
    """Where a track would be drawn (its geometry record), nothing recorded."""
    doc = ctx.doc
    nt, boxes, geo, moved = len(doc.texts), dict(doc.boxes), dict(ctx.geo), set(doc.moved)
    said = {k_: list(v) for k_, v in ctx.said.items()}
    fn(*a)
    got = ctx.geo.get(tid) if ctx.geo.get(tid) is not geo.get(tid) else None
    ctx.said = said
    del doc.texts[nt:]
    doc.boxes, doc.moved, ctx.geo = boxes, moved, geo
    return got


def _measure(doc, fn, ctx, *a, **kw):
    """The height a helper reports (its second result), nothing recorded."""
    return _dry(ctx, fn, ctx, *a, **kw)[1]


def _rtext(doc, x, y, s, angle, size, color=None, anchor="start", cls="sc-label", eid=None, weight=None):
    """Text turned by angle (-90: reading upward; -45: rising to the right) about (x, y), where it starts
    (anchor "start") or ends ("end"); centred across its own line on that point."""
    w = measure(s, size, weight == "bold")
    svg = doc.text(x, y, s, size=size, color=color, anchor=anchor, cls=cls, eid=eid, weight=weight)
    svg = svg.replace("<text ", f'<text transform="rotate({f(angle)} {f(x)} {f(y)})" ', 1)
    tid = doc.texts[-1][0]
    if abs(angle) == 90 and anchor == "middle":
        doc.texts[-1] = (tid, x - size * .5, y - w / 2, size, w, size)
    elif abs(angle) == 90:
        up = (anchor == "start") == (angle < 0)
        doc.texts[-1] = (tid, x - size * .5, y - w if up else y, size, w, size)
    else:                                # an angled word: what can touch a neighbour is where it starts
        sgn = 1 if anchor == "start" else -1
        doc.texts[-1] = (tid, x - size * .4 + (0 if sgn > 0 else -size * .5), y - size * (.9 if sgn > 0 else 0),
                         size * .9, size * .9, size)
    return svg


def _stagger(items, gap=4):
    """items: [(cx, w)] -> a level for each (0, 1, 2 ...) so that labels on one level do not touch."""
    levels, placed = [], []
    for cx, w in items:
        lv = 0
        while any(p[0] == lv and abs(p[1] - cx) < (p[2] + w) / 2 + gap for p in placed):
            lv += 1
        placed.append((lv, cx, w))
        levels.append(lv)
    return levels


def _num_levels(vals, sx, size, last, drop=False):
    """Level boundary numbers on at most two lines: the line (0 next to the bar, 1 beyond) of each, such that no
    two on a line touch; None when two lines do not hold them (drop: the ones with no place get None instead, the
    two ends always kept). The first is set from its boundary rightward, the last leftward, the others centred."""
    right = [-1e9, -1e9]
    out = []
    x_end = sx(last) - measure(str(last), size) - 2          # where the last number starts
    for i, v in enumerate(vals):
        w, x = measure(str(v), size), sx(v)
        a = x if i == 0 else x - w if v == last else x - w / 2
        lv = 0 if a >= right[0] + 2 else 1 if a >= right[1] + 2 else None
        if drop and v == last:
            lv = 0
        elif drop and i and (lv is None or (lv == 0 and a + w > x_end)):
            lv = 1 if a >= right[1] + 2 else None
        elif lv is None or (lv and (i == 0 or v == last)):     # the ends stay on the first line
            return None
        if lv is not None:
            right[lv] = a + w
        out.append(lv)
    return out


def _s7_one_line(vals, sx, nstr, sizes, last):
    """Boundary numbers kept on ONE level line: each over its boundary, the ones that would touch moved apart by
    no more than two fifths of their width (a quarter at the full size), then the type set a little smaller; the
    first stays at its boundary and the last ends at its own. Returns (size, {value: centre x}) or None when no
    size holds them (the caller then lifts some to a second line)."""
    for step, sz in enumerate(sizes):
        ws = [measure(nstr(v), sz) for v in vals]
        want = [sx(v) + w / 2 if i == 0 else sx(v) - w / 2 if v == last else sx(v)
                for i, (v, w) in enumerate(zip(vals, ws))]
        gap = max(2.0, sz * .42)
        if sum(ws) + gap * (len(ws) - 1) > want[-1] + ws[-1] / 2 - (want[0] - ws[0] / 2) + .01:
            continue
        got = _spread(want, ws, gap, want[0] - ws[0] / 2, want[-1] + ws[-1] / 2)
        lim = .25 if step == 0 and len(sizes) > 1 else .4
        if all(abs(g_ - w_) <= max(1.0, w * lim) for g_, w_, w in zip(got, want, ws)):
            return sz, dict(zip(vals, got))
    return None


def _s7_pack_names(ax, ws, half, lo, hi, fs):
    """Names set outside a close run of narrow segments, as a journal sets them: as many as fit on ONE line right
    over the bar, each over (or a little beside) its own segment and close to its neighbours, and only the fewest
    lifted to a second line, each on a short stem that passes between two names of the first.

    ax: the segments' middles (ascending); ws: the names' widths; half: the segments' half widths.
    Returns (x of each name, its line 0|1, the x of its stem) or None when two lines do not hold them."""
    n = len(ax)
    gap, slot = max(.9, fs * .15), 1.6

    ws = [w + (fs * .36 if w > fs * 1.7 else 0) for w in ws]     # (a longer name keeps a little air either side)

    def lay(up):
        pos = _spread(list(ax), [slot if i in up else ws[i] for i in range(n)], gap, lo, hi)
        # how far past its allowance each stands: a name stays at least half over its segment, a stem on it
        over = [abs(pos[i] - ax[i]) - (max(half[i], 1.0) if i in up else max((ws[i] + half[i]) * .5, 2.0))
                for i in range(n)]
        return pos, sum(o for o in over if o > 0)

    up = set()
    pos, bad = lay(up)
    while bad > 0:
        tries = [(lay(up | {i})[1], -abs(pos[i] - ax[i]), i) for i in range(n) if i not in up]
        if not tries or len(up) >= n // 2:
            return None
        up.add(min(tries)[2])
        pos, bad = lay(up)
    lifted = sorted(up)
    xs, lv = list(pos), [1 if i in up else 0 for i in range(n)]
    if lifted:
        top = _spread([pos[i] for i in lifted], [ws[i] for i in lifted], gap + 1, lo, hi)
        for i, x in zip(lifted, top):
            if abs(x - pos[i]) > max(ws[i] / 2 - 1, .5):       # its stem would not reach it from underneath
                return None
            xs[i] = x
    return xs, lv, list(pos)


def _box(doc, x, y, w, h, col, r=0.0, dash=None, pale=0.0, outline=None):
    """A flat box: the colour (paler by pale), a thin darker outline; outline only in the line style. outline
    "ink" | "none": a dark keyline, or none, whatever the style."""
    st = doc.style
    sw = max(.4, st.stroke * .8)
    if st.fill == "none":
        fill, edge = st.bg, st.ink
    else:
        fill = S.mix(col, st.bg, pale) if pale else col
        edge = S.darker(col, .32)
        if outline and not dash:
            edge, sw = _keyline(st, outline, fill)
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return (f'<rect x="{f(x)}" y="{f(y)}" width="{f(max(w, .8))}" height="{f(h)}" rx="{f(r)}" fill="{fill}" '
            f'stroke="{edge}" stroke-width="{f(sw)}"{d}/>'), fill


def _seg(doc, x, y, w, h, col, pale=0.0, dash=None, outline=None):
    """A square segment in the style's manner: no outline (plain), an ink keyline (outline), a darker one (tint);
    outline "ink" | "none" asks for the keyline, or for none, in any style."""
    st = doc.style
    if not _journal(st):
        return _box(doc, x, y, w, h, col, dash=dash, pale=pale, outline=outline)
    fill = S.mix(col, st.bg, pale) if pale else col
    if dash:
        edge, sw = st.ink, max(.4, st.stroke * .8)
    elif outline:
        edge, sw = _keyline(st, outline, fill)
    elif st.card == "plain":
        edge, sw = fill, .25             # the fill's own colour: neighbours meet with no line between them
    else:
        edge, sw = st.ink, max(.35, st.stroke * .8)
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return (f'<rect x="{f(x)}" y="{f(y)}" width="{f(max(w, .8))}" height="{f(h)}" fill="{fill}" '
            f'stroke="{edge}" stroke-width="{f(sw)}"{d}/>'), fill


SITE_ROLE = {"mutation": "inhibit", "ptm": "accent", "binding": "accent_2", "cleavage": "inhibit", "guide": "rna",
             "primer": "accent_2", "snp": "accent", "deletion": "inhibit", "insertion": "accent", "label": "neutral"}


def _star(cx, cy, r):
    pts = []
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        rr = r if i % 2 == 0 else r * .45
        pts.append(f"{f(cx + rr * math.cos(a))},{f(cy + rr * math.sin(a))}")
    return "M" + " L".join(pts) + " Z"


def _spread(desired, widths, gap, lo, hi):
    """Centres for labels of these widths, in the order of their desired centres (ascending), each as near its
    own as the others allow: touching labels move as one block centred on what its members want; a label with
    room stays where it is. Within [lo, hi] when they fit, squeezed evenly when they do not."""
    n = len(desired)
    if sum(widths) + gap * (n - 1) > hi - lo:
        return pack_1d(desired, widths, gap, lo, hi)
    blocks = []                                      # [first, last, width, left]
    for i in range(n):
        blocks.append([i, i, widths[i], desired[i] - widths[i] / 2])
        while True:
            b = blocks[-1]
            b[3] = min(max(b[3], lo), hi - b[2])
            if len(blocks) < 2 or blocks[-2][3] + blocks[-2][2] + gap <= b[3]:
                break
            a = blocks[-2]
            w = a[2] + gap + b[2]
            off, want = 0.0, 0.0                     # the left edge at which the members are nearest their sites
            for j in range(a[0], b[1] + 1):
                want += desired[j] - (off + widths[j] / 2)
                off += widths[j] + gap
            blocks[-2:] = [[a[0], b[1], w, want / (b[1] - a[0] + 1)]]
    pos = [0.0] * n
    for first, last, _w, left in blocks:
        x = left
        for j in range(first, last + 1):
            pos[j] = x + widths[j] / 2
            x += widths[j] + gap
    return pos


def _sites_of(t):
    """A track's sites; with "weight": "bold" on the track every one of them takes a bold label."""
    sites = t.get("sites") or []
    return [{**s_, "key": True} for s_ in sites] if t.get("weight") == "bold" else sites


def _site_items(ctx, sites, sx, side, default="above"):
    """The sites of one side as call-out items [{s, xa, xb}], positions through sx."""
    out = []
    for s in sites or []:
        if ctx.hidden(s["id"]) or s["kind"] in ("loxp", "frt") or (s.get("side") or default) != side:
            continue
        a = sx(s["at"])
        b = sx(s["end"]) if s.get("end") is not None else a
        out.append({"s": s, "xa": min(a, b), "xb": max(a, b)})
    return out


def _part_items(ctx, sites, spans, side, default="above"):
    """The sites of a construct or fusion track: each sits on a part (spans: part id -> (left, right))."""
    out = []
    for s in sites or []:
        if ctx.hidden(s["id"]) or (s.get("side") or default) != side or s.get("on") not in spans:
            continue
        a, b = spans[s["on"]]
        if s.get("to") in spans:
            b = spans[s["to"]][1]
            out.append({"s": s, "xa": a, "xb": b})
        else:
            x = a + (b - a) * (s["frac"] if s.get("frac") is not None else .5)
            out.append({"s": s, "xa": x, "xb": x})
    return out


def _callouts(ctx, items, edge, side, k, lo, hi, skip=0.0, blocked=(), bar=None, outline=None, size=None,
              straight=False):
    """Sites as call-outs on one side of a bar whose edge is at y = edge. Each site is a marker on the bar (tick,
    lollipop, triangle, star; an arrow for a guide, a half-arrow for a primer, a badge for a modification,
    scissors for a cleavage, a caret for an insertion) and a label on a leader. The labels are spread along the
    bar, as near their sites as they fit, on one line (two or more, staggered, when one line cannot hold them),
    and the leaders fan out to them. skip: a band next to the bar that holds something else (the boundary
    numbers): markers start beyond it, their stems crossing it where no number is in the way (blocked: the
    x-extents of what is there). Sites that share a "group" get one bracket and name beyond their labels.
    bar: the bar's height (a box marker's "w" and "h" are in bar heights); outline: the track's keyline option,
    followed by the box markers; size: the labels' size relative to the usual one. straight: every label stays
    over its own site, on a second or third line where neighbours would touch (no fan); a site that asks for it
    ("straight") does the same when all of a side's labels do.
    Returns (svg, height from the edge)."""
    doc, st = ctx.doc, ctx.st
    if not items:
        return "", 0
    d = -1 if side == "above" else 1
    jn = _journal(st)
    hair = max(.4, st.line * .7)
    lead = st.ink if jn else st.muted
    items = sorted(items, key=lambda it: (it["xa"] + it["xb"]) / 2)

    def Y(u):
        return edge + d * u

    mh_of = {"tick": 5, "lollipop": 9, "triangle": 6, "star": 9.5, "none": 0, "ptm": 10, "cleavage": 10,
             "guide": 7, "primer": 7, "caret": 6, "cassette": 0, "span": 4, "box": 6, "arrow": 6.5}
    info = []
    for it in items:
        s = it["s"]
        kind = s["kind"]
        mk = s.get("marker")
        if mk == "dot":
            mk = "lollipop"
        if not mk:
            mk = {"mutation": "tick" if jn else "triangle", "ptm": "ptm", "cleavage": "cleavage", "guide": "guide",
                  "primer": "primer", "deletion": "none", "domain-label": "none"}.get(kind, "lollipop")
            if kind == "insertion":
                mk = "cassette" if s.get("cassette") else ("span" if it["xb"] - it["xa"] > 1 else "caret")
        lbl = ctx.label(s["id"], s["label"])
        if kind == "deletion" and not lbl:
            lbl = "\u0394"
        info.append({"s": s, "ax": (it["xa"] + it["xb"]) / 2, "xa": it["xa"], "xb": it["xb"], "mk": mk,
                     "mh": mh_of.get(mk, 5) * k, "lbl": lbl, "kind": kind})
        if mk == "box" and s.get("h") and bar:               # a box of a given height: four fifths of it stand
            info[-1]["mh"] = s["h"] * bar * (.8 if not skip else 1)     # over the edge, the rest is in the bar
        if _q8_wide(info[-1], bar, k):                       # a box over a span of the bar: it stands on the edge
            info[-1].update(wide=True, mh=(s.get("h") or _Q8_WIDE_H) * bar)
    tip = skip + max(i_["mh"] for i_ in info)
    # the labels (and cassettes): sizes, then places along the bar
    lab = [i_ for i_ in info if i_["lbl"] or i_["mk"] == "cassette"]
    gap = 4.0
    fs = min(st.small_size, getattr(ctx, "site_fs", None) or st.small_size)
    if size:
        fs = max(MIN_FS, fs * size)
    short = [measure(i_["lbl"], fs) for i_ in lab if i_["lbl"]]
    if short and max(short) <= fs * 1.5 and all(i_["mk"] != "cassette" for i_ in lab):
        gap = max(1.2, max(short) * .3)                      # one-letter names stay over their marks
    nrow = 1
    gap2 = gap + 3.5                                         # room for a leader to pass between two labels
    vert = False                                             # labels turned to read upward, side by side
    span = max(hi - lo, 1)
    fs_lo = min(fs, max(MIN_FS, st.small_size - 1.5))
    two = False                                              # two staggered lines asked for (a dense fan)
    while lab:
        lh = fs * 1.2
        for i_ in lab:
            i_["bold"] = bool(i_["s"].get("key"))
            i_["nl"] = max(1, i_["lbl"].count("\n") + 1)          # a name may be written on two lines
            z_ = i_["s"].get("size") or 1                         # one site's name set smaller or larger
            i_["z"] = z_ = max(z_, min(1.0, MIN_FS / fs)) if z_ < 1 else z_
            i_["lw"] = max(measure(ln_, fs * z_, i_["bold"]) for ln_ in i_["lbl"].split("\n")) if i_["lbl"] else 0
            i_["cw"], i_["ch"], i_["cparts"] = 0, 0, []
            if i_["mk"] == "cassette":
                for c in i_["s"]["cassette"]:
                    w = max(9 * k, measure(c["label"], fs) + 6)
                    i_["cparts"].append((c, w))
                i_["cw"], i_["ch"] = sum(w for _, w in i_["cparts"]), fs * 1.9
            i_["w"] = max(i_["lw"], i_["cw"])
            i_["h"] = i_["ch"] + (lh * z_ * i_["nl"] if i_["lbl"] else 0) + (1 if i_["ch"] and i_["lbl"] else 0)
            if i_["s"].get("boxed") and i_["lbl"]:               # a name in an outlined box: room for its frame
                i_["w"], i_["h"] = i_["w"] + 2 * _Q8_BOX[0] * fs * z_, i_["h"] + 2 * _Q8_BOX[1]
            if vert:
                i_["w"], i_["h"] = fs, measure(i_["lbl"].replace("\n", " "), fs, i_["bold"]) + 1
        if vert:
            break
        # one line when it holds them; two staggered lines (set smaller if need be); and when two lines of the
        # smallest type cannot hold them, the labels are turned: more than two lines only tangle the leaders
        nrow = max(2 if two else 1, math.ceil(sum(i_["w"] + gap for i_ in lab) / span))
        if nrow == 1:
            # one line holds them: kept unless a close run of sites would send its labels far along the bar on
            # long diagonals; then they stand on two staggered lines, nearer their sites
            pos = _spread([i_["ax"] for i_ in lab], [i_["w"] for i_ in lab], gap, lo, hi)
            wmax = max(i_["w"] for i_ in lab)
            if len(lab) < 4 or max(abs(p_ - i_["ax"]) for i_, p_ in zip(lab, pos)) <= wmax * 1.3 + 6 * k or \
                    any(i_["mk"] == "cassette" for i_ in lab):
                break
            two = True
        nrow = 2
        if len(lab) * (max(i_["w"] for i_ in lab) + gap2) / 2 <= span + .5:
            # held on two lines: a fan still far wider than its sites is set smaller before it is pushed out
            wmax = max(i_["w"] for i_ in lab)
            pitch = (wmax + gap2) / 2
            pos = _spread([i_["ax"] for i_ in lab], [pitch] * len(lab), 0, lo + wmax / 2 - pitch / 2,
                          hi - wmax / 2 + pitch / 2)
            if fs <= fs_lo + .01 or max(abs(p_ - i_["ax"]) for i_, p_ in zip(lab, pos)) <= wmax * 2.2 or \
                    any(i_["mk"] == "cassette" for i_ in lab):
                break
            fs = max(fs_lo, fs - .5)
            continue
        if fs > fs_lo + .01:
            fs = max(fs_lo, fs - .5)
            continue
        if any(i_["mk"] == "cassette" for i_ in lab):
            nrow = math.ceil(len(lab) * (max(i_["w"] for i_ in lab) + gap2) / span)
            break
        vert, nrow = True, 1
        fs = st.small_size
        while fs > MIN_FS and len(lab) * (fs + 1) > span:
            fs = max(MIN_FS, fs - .5)
    placed = False
    if lab and (straight or all(i_["s"].get("straight") for i_ in lab)) and \
            all(i_["mk"] != "cassette" for i_ in lab):
        fs1 = min(st.small_size, getattr(ctx, "site_fs", None) or st.small_size) * (size or 1)
        fs1 = max(MIN_FS, fs1)
        ws = [max(measure(ln_, fs1 * i_["z"], bool(i_["s"].get("key"))) for ln_ in i_["lbl"].split("\n"))
              + (2 * _Q8_BOX[0] * fs1 * i_["z"] if i_["s"].get("boxed") else 0) for i_ in lab]
        xs = [min(max(i_["ax"], lo + w_ / 2), hi - w_ / 2) for i_, w_ in zip(lab, ws)]
        lv_ = _stagger(list(zip(xs, ws)), gap=max(1.2, fs1 * .22))
        # a stem rises from its site where the label is over it (a label held in at the page edge is not centred)
        stems = [min(max(i_["ax"], x_ - w_ / 2 + 1.5), x_ + w_ / 2 - 1.5) if w_ > 3 else x_
                 for i_, x_, w_ in zip(lab, xs, ws)]
        if max(lv_) and len(lab) >= 4 and all(i_["kind"] == "domain-label" and "hw" in i_["s"]
                                              and "\n" not in i_["lbl"] for i_ in lab):
            # the names of a close run of a chain's segments: one tight line over the bar, the fewest lifted
            packed = _s7_pack_names([i_["ax"] for i_ in lab], ws, [i_["s"].get("hw") or 0 for i_ in lab], lo, hi,
                                    fs1)
            if packed and sum(packed[1]) < sum(1 for l_ in lv_ if l_):
                xs, lv_, stems = packed
                for i_, l_ in zip(lab, lv_):
                    i_["quiet"] = not l_                     # a name on the first line stands there with no tick
                stems = [min(max(i_["ax"], x_ - w_ / 2 + 1.5), x_ + w_ / 2 - 1.5) if not l_ and w_ > 3 else s_
                         for i_, x_, w_, l_, s_ in zip(lab, xs, ws, lv_, stems)]
        idx = range(len(lab))
        for a_ in idx:                                       # a label a hair in the way of a stem steps aside
            for b_ in idx:
                lack = ws[b_] / 2 + .3 - abs(stems[a_] - xs[b_])
                if lv_[b_] < lv_[a_] and 0 < lack <= 2:
                    d_ = -lack if xs[b_] < stems[a_] else lack
                    if all(abs(xs[b_] + d_ - xs[c_]) >= (ws[b_] + ws[c_]) / 2 + .8 for c_ in idx
                           if c_ != b_ and lv_[c_] == lv_[b_]):
                        xs[b_] += d_
        clear = all(abs(stems[a_] - xs[b_]) >= ws[b_] / 2 + .2 for a_ in idx for b_ in idx
                    if lv_[b_] < lv_[a_])                    # no stem runs through a label on a nearer line
        if max(lv_) <= 2 and clear:
            placed, vert, fs, lh, nrow = True, False, fs1, fs1 * 1.2, max(lv_) + 1
            for i_, w_, x_, l_ in zip(lab, ws, xs, lv_):
                i_["bold"] = bool(i_["s"].get("key"))
                i_["nl"] = max(1, i_["lbl"].count("\n") + 1)
                i_["lw"] = i_["w"] = w_
                i_["cw"], i_["ch"], i_["cparts"] = 0, 0, []
                i_["h"] = lh * i_["z"] * i_["nl"] + (2 * _Q8_BOX[1] if i_["s"].get("boxed") else 0)
                i_["x"], i_["row"] = x_, l_
            for i_, sx_ in zip(lab, stems):
                i_["stem"] = sx_
    if lab and not vert and any(i_["kind"] != "domain-label" for i_ in lab):
        ctx.site_seen = min(getattr(ctx, "site_seen", fs), fs)
    if placed:
        pass
    elif lab and nrow == 1:
        pos = _spread([i_["ax"] for i_ in lab], [i_["w"] for i_ in lab], 1 if vert else gap, lo, hi)
        for i_, p in zip(lab, pos):
            i_["x"], i_["row"] = p, 0
    elif lab:
        wmax = max(i_["w"] for i_ in lab)
        pitch = (wmax + gap2) / nrow                         # neighbours sit on different lines, part of a label apart
        pos = _spread([i_["ax"] for i_ in lab], [pitch] * len(lab), 0, lo + wmax / 2 - pitch / 2,
                      hi - wmax / 2 + pitch / 2)
        prev = None
        for i_, p in zip(lab, pos):                          # a label clear of the one before starts a new run
            far = prev is None or p - prev["x"] >= (prev["w"] + i_["w"]) / 2 + gap
            i_["x"], i_["row"] = p, 0 if far else (prev["row"] + 1) % nrow
            prev = i_
    dxm = max([abs(i_["x"] - i_["ax"]) for i_ in lab] + [0])
    tight = placed and any(i_.get("quiet") for i_ in lab)    # a packed line of names: no fan, lines close
    fan = 0 if dxm < 1 or tight else min(20 * k, max(5 * k, dxm * .45))
    on_box = bool(lab) and not fan and nrow == 1 and all(i_["mk"] == "box" for i_ in lab)
    near = tip + (-.4 if on_box else 1.5) + fan + (1 if fan else 0)    # a letter stands close on its box
    if skip and not fan and any(i_["kind"] == "domain-label" and any(a - 1.5 <= i_["ax"] <= b + 1.5 for a, b in blocked)
                                for i_ in lab):
        near += 4.5 * k                  # a name set beyond the numbers keeps a short leader that points at its segment
    step = max([i_["h"] for i_ in lab] + [0]) + 2
    if tight:
        step = fs + .4
    rise = _q8_stack(lab, near, step) if placed and not tight else {}
    out = []
    u_end = tip + 1
    for i_ in info:
        s, ax, mk, kind = i_["s"], i_["ax"], i_["mk"], i_["kind"]
        col = ctx.color(s["id"], s.get("color"), SITE_ROLE.get(kind, "neutral"))
        if jn and not s.get("color") and kind in ("mutation", "label", "domain-label", "deletion"):
            col = st.ink
        mcol = col if st.fill != "none" else st.ink
        parts = []
        u0 = skip
        if skip and not any(a - 1.5 <= ax <= b + 1.5 for a, b in blocked):
            u0 = 0                                             # the stem may cross the band of numbers here
        m1 = skip + i_["mh"]                                   # the marker's far end
        stem_col = mcol if mk == "tick" else lead
        if mk == "tick":
            parts.append(f'<path d="M{f(ax)},{f(Y(u0))} L{f(ax)},{f(Y(m1))}" '
                         f'{doc.line_paint(mcol, max(.5, st.line))}/>')
        elif mk == "lollipop":
            r = 2.2 * k
            parts.append(f'<path d="M{f(ax)},{f(Y(u0))} L{f(ax)},{f(Y(m1 - 2 * r))}" {doc.line_paint(lead, hair)}/>')
            parts.append(f'<circle cx="{f(ax)}" cy="{f(Y(m1 - r))}" r="{f(r)}" '
                         f'fill="{mcol if st.fill != "none" else st.bg}" '
                         f'stroke="{S.darker(col, .3) if st.fill != "none" else st.ink}" '
                         f'stroke-width="{f(max(.3, st.stroke * .6))}"/>')
        elif mk == "triangle":
            if u0 < skip:
                parts.append(f'<path d="M{f(ax)},{f(Y(0))} L{f(ax)},{f(Y(skip))}" {doc.line_paint(lead, hair)}/>')
            hw = i_["mh"] * .5
            parts.append(f'<path d="M{f(ax)},{f(Y(skip + .8))} L{f(ax - hw)},{f(Y(m1))} L{f(ax + hw)},{f(Y(m1))} Z" '
                         f'fill="{mcol}"/>')
        elif mk == "star":
            r = 3.4 * k
            parts.append(f'<path d="M{f(ax)},{f(Y(u0))} L{f(ax)},{f(Y(m1 - 2 * r + 1))}" '
                         f'{doc.line_paint(lead, hair)}/>')
            parts.append(f'<path d="{_star(ax, Y(m1 - r), r)}" fill="{mcol}"/>')
        elif mk == "box":                                      # a small coloured box standing on the bar's edge
            near_ = min([abs(o_["ax"] - ax) for o_ in info if o_ is not i_ and o_["mk"] == "box"] + [1e9])
            bw_, in_ = max(1.4, min(4.4 * k, near_ - .9)), i_["mh"] * .3      # close boxes are drawn narrower
            if s.get("h") and bar:
                in_ = s["h"] * bar * .2
            if s.get("w") and bar:
                bw_ = max(1.0, min(s["w"] * bar, near_ - .3))
            if i_.get("wide"):                                 # as wide as its span, standing on the bar's edge
                bw_, in_ = i_["xb"] - i_["xa"], 0
            ya_, yb_ = Y(skip - (in_ if not skip else 0)), Y(m1)
            if u0 < skip:
                parts.append(f'<path d="M{f(ax)},{f(Y(0))} L{f(ax)},{f(Y(skip))}" {doc.line_paint(lead, hair)}/>')
            edge_ = st.ink if st.fill == "none" or st.card == "outline" else mcol if st.card == "plain" else \
                S.darker(col, .32)
            if outline and st.fill != "none":
                edge_ = _keyline(st, outline, mcol)[0]
            parts.append(f'<rect class="sc-site-box" x="{f(ax - bw_ / 2)}" y="{f(min(ya_, yb_))}" width="{f(bw_)}" '
                         f'height="{f(abs(yb_ - ya_))}" rx="{f(min(.7 * k, bw_ * .16))}" '
                         f'fill="{mcol if st.fill != "none" else st.bg}" '
                         f'stroke="{edge_}" stroke-width="{f(max(.3, st.stroke * .7))}"/>')
        elif mk == "arrow":                                    # a small bent arrow: where transcription starts
            dd, hs_ = (-1 if s.get("strand") == "-" else 1), 1.7 * k
            yy = Y(m1 - hs_)
            parts.append(f'<path d="M{f(ax)},{f(Y(u0))} L{f(ax)},{f(yy)} L{f(ax + dd * 5 * k)},{f(yy)}" '
                         f'{doc.line_paint(mcol, max(.6, st.line))}/>'
                         f'<path d="M{f(ax + dd * 5 * k)},{f(yy - hs_)} L{f(ax + dd * (5 * k + 2 * hs_))},{f(yy)} '
                         f'L{f(ax + dd * 5 * k)},{f(yy + hs_)} Z" fill="{mcol}"/>')
        elif mk == "ptm":
            low = i_["lbl"].lower()
            sym = "ubiquitin" if "ub" in low else "acetyl" if low.startswith(("ac", "k")) and "ac" in low else \
                "methyl" if "me" in low else "glyco" if "glyc" in low else "phospho"
            g = 6.6 * k
            parts.append(f'<path d="M{f(ax)},{f(Y(u0))} L{f(ax)},{f(Y(m1 - g))}" {doc.line_paint(lead, hair)}/>')
            parts.append(G.draw(doc, sym, ax, Y(m1 - g / 2), g, g, cls="sc-glyph"))
        elif mk == "cleavage":
            parts.append(f'<path d="M{f(ax)},{f(Y(u0))} L{f(ax)},{f(Y(m1 - 7 * k))}" '
                         f'{doc.line_paint(mcol, hair, "1.2 1.2")}/>')
            parts.append(G.draw(doc, "scissors", ax, Y(m1 - 3.6 * k), 9 * k, 7.5 * k, cls="sc-glyph"))
        elif mk in ("guide", "primer"):
            a, b = i_["xa"], i_["xb"]
            if b - a < 1:
                a, b = ax - 6 * k, ax + 6 * k
            if s.get("strand") == "-":
                a, b = b, a
            yy = Y(m1 - 1.5)
            parts.append(f'<path d="M{f(ax)},{f(Y(u0))} L{f(ax)},{f(Y(m1 - 3))}" {doc.line_paint(st.rule, hair)}/>')
            if mk == "guide":
                parts.append(f'<path d="M{f(a)},{f(yy)} L{f(b)},{f(yy)}" {doc.line_paint(mcol, max(1.2, st.line * 2))} '
                             f'marker-end="{doc.marker("arrow", mcol)}"/>')
            else:
                dd = 1 if b > a else -1
                parts.append(f'<path d="M{f(a)},{f(yy)} L{f(b)},{f(yy)} L{f(b - dd * 3.5 * k)},{f(yy - 3 * k)}" '
                             f'{doc.line_paint(mcol, max(.9, st.line * 1.5))}/>')
        elif mk == "caret":
            hw = i_["mh"] * .5
            parts.append(f'<path d="M{f(ax)},{f(Y(skip + .8))} L{f(ax - hw)},{f(Y(m1))} L{f(ax + hw)},{f(Y(m1))} Z" '
                         f'fill="{mcol}"/>')
        elif mk == "span":
            xa, xb = i_["xa"], i_["xb"]
            parts.append(f'<path d="M{f(xa)},{f(Y(m1 - 2.5 * k))} L{f(xa)},{f(Y(m1))} L{f(xb)},{f(Y(m1))} '
                         f'L{f(xb)},{f(Y(m1 - 2.5 * k))}" {doc.line_paint(mcol, max(.8, st.line * 1.3))}/>')
        bx0, bx1, u1 = ax - 3, ax + 3, m1
        if i_.get("wide"):
            bx0, bx1 = min(bx0, i_["xa"]), max(bx1, i_["xb"])
        if i_ in lab:
            x, row = i_["x"], i_["row"]
            un = rise.get(id(i_), near + row * step)           # the near edge of this label
            if placed and not row:                             # on the first line: right over its own mark
                un = m1 + (1.5 if mk != "none" else .6) if not skip or mk != "none" else near
            if mk == "cassette":                               # a caret opening to the inserted cassette
                hw = i_["cw"] / 2
                parts.append(f'<path d="M{f(x - hw)},{f(Y(un))} L{f(ax)},{f(Y(.6))} L{f(x + hw)},{f(Y(un))}" '
                             f'{doc.line_paint(lead, hair)}/>')
                cx = x - i_["cw"] / 2
                ytop = min(Y(un), Y(un + i_["ch"]))
                for j, (c, w) in enumerate(i_["cparts"]):
                    cc = S.resolve_color(c.get("color"), st, DOMAIN_ROLES[j % len(DOMAIN_ROLES)])
                    cc = _fp_color(c["label"], st) or cc if not c.get("color") else cc
                    rect, fill = _seg(doc, cx, ytop, w, i_["ch"], cc)
                    parts.append(rect + doc.text(cx + w / 2, ytop + i_["ch"] / 2, c["label"], size=fs,
                                                 color=_on(fill, st)))
                    cx += w
            else:
                start = m1 + (.8 if mk != "none" else 0)
                if mk == "box" and abs(x - ax) < 1 and not row:
                    start = 1e9                                # the letter stands on its box: no leader
                if mk == "none" and kind == "domain-label":
                    start = u0
                pts = [(ax, start)]
                if placed:                                     # straight up to its label, on whatever line
                    xs_ = i_.get("stem", x)
                    if abs(xs_ - ax) >= .5 and not i_.get("quiet"):
                        pts += [(ax, tip + .5), (xs_, tip + 2.5)]
                    if row or mk != "none":
                        pts.append((xs_, un - (0 if s.get("boxed") else 1)))
                elif abs(x - ax) >= 1 or row:
                    pts += [(ax, tip + 1), (x, tip + 1 + fan)]
                if not placed and un - 1 > pts[-1][1] + .3 and (
                        mk != "none" or kind == "domain-label" or len(pts) > 1):
                    pts.append((x, un - 1))
                if len(pts) > 2 or (len(pts) == 2 and abs(pts[1][1] - pts[0][1]) > 2.5):
                    parts.append('<path d="M' + " L".join(f"{f(px)},{f(Y(pu))}" for px, pu in pts) + '" '
                                 + doc.line_paint(stem_col if mk == "tick" else lead, hair) + "/>")
            tcol = S.darker(col, .1) if s.get("color") and kind == "mutation" else st.ink
            if i_["lbl"] and vert:
                lx, ly = ctx.at(f"lbl-{s['id']}", x, Y(un + .5))
                parts.append(_rtext(doc, lx, ly, i_["lbl"].replace("\n", " "), -90, fs, tcol,
                                    "start" if d < 0 else "end",
                                    cls="sc-label sc-movable", eid=f"lbl-{s['id']}",
                                    weight="bold" if i_["bold"] else None))
            elif i_["lbl"]:
                ty = Y(un + i_["ch"] + (1 if i_["ch"] else 0) + lh * i_["z"] * i_["nl"] / 2)
                if s.get("boxed"):                             # the name in an outlined box (a boxed call-out)
                    ty = Y(un + i_["h"] / 2)
                    parts.append(f'<rect class="sc-site-frame" x="{f(x - i_["w"] / 2)}" '
                                 f'y="{f(min(Y(un), Y(un + i_["h"])))}" width="{f(i_["w"])}" height="{f(i_["h"])}" '
                                 f'fill="{st.bg}" stroke="{st.ink}" stroke-width="{f(max(.4, st.stroke * .8))}"/>')
                lx, ly = ctx.at(f"lbl-{s['id']}", x, ty)
                parts.append(doc.text(lx, ly, i_["lbl"], size=fs * i_["z"], eid=f"lbl-{s['id']}",
                                      cls="sc-label sc-movable",
                                      color=tcol, weight="bold" if i_["bold"] else None))
            bx0, bx1, u1 = min(bx0, x - i_["w"] / 2), max(bx1, x + i_["w"] / 2), un + i_["h"]
        i_["ext"] = (bx0, bx1, u1)
        u_end = max(u_end, u1)
        if kind == "domain-label":
            out.append("".join(parts))
            continue
        out.append(f'<g id="{esc(s["id"])}" class="sc-el sc-site" data-kind="site" data-type="{kind}" '
                   f'data-side="{side}" data-marker="{mk}" data-label="{esc(i_["lbl"])}">{"".join(parts)}</g>')
        doc.box(s["id"], bx0, min(Y(0), Y(u1)), bx1 - bx0, u1, kind="site", label=i_["lbl"])
    # groups of sites: one bracket and one name beyond their labels
    groups = {}
    for i_ in info:
        if i_["s"].get("group"):
            groups.setdefault(i_["s"]["group"], []).append(i_)
    if groups:
        gs_ = st.small_size
        spans = [(g, min(m["ext"][0] for m in ms), max(m["ext"][1] for m in ms)) for g, ms in groups.items()]
        base = max(m["ext"][2] for ms in groups.values() for m in ms) + 2.5
        lv = _stagger([((a + b) / 2, max(b - a, measure(g, gs_))) for g, a, b in spans], gap=3)
        gstep = gs_ * 1.25 + 5 * k
        for (g, a, b), level in zip(spans, lv):
            u = base + level * gstep + 2.5 * k
            gid = f"{groups[g][0]['s']['id']}-group"
            body = hbracket(doc, a, b, Y(u), below=side == "below", tick=2.5 * k, color=lead if jn else None)
            body += doc.text((a + b) / 2, Y(u + 1.5 + gs_ * .6), g, size=gs_, color=st.ink, eid=f"lbl-{gid}")
            out.append(f'<g id="{esc(gid)}" class="sc-el sc-site-group" data-kind="site-group" '
                       f'data-label="{esc(g)}">{body}</g>')
            doc.box(gid, a, min(Y(u), Y(u + gs_ * 1.3)), b - a, gs_ * 1.3, kind="site-group", label=g)
            u_end = max(u_end, u + 1.5 + gs_ * 1.2)
    return "".join(out), u_end + (0 if tight else 1.5)       # a packed line of names keeps what is over it close


def _gap(doc, a, b, mid, h):
    """A deleted span: the bar is opened from a to b and a dashed line runs through the gap."""
    st = doc.style
    y0, y1 = mid - h / 2, mid + h / 2
    return (f'<rect x="{f(a)}" y="{f(y0 - 1)}" width="{f(max(b - a, 1))}" height="{f(h + 2)}" fill="{st.bg}"/>'
            f'<path d="M{f(a)},{f(y0)} L{f(a)},{f(y1)} M{f(b)},{f(y0)} L{f(b)},{f(y1)}" '
            f'{doc.line_paint(st.ink, max(.4, st.line * .7))}/>'
            f'<path class="sc-gap" d="M{f(a)},{f(mid)} L{f(b)},{f(mid)}" '
            f'{doc.line_paint(st.ink, max(.5, st.line * .9), st.dash)}/>')


def _on_line(ctx, sites, sx, y_line, k):
    """loxP and FRT sites as triangles on the line (pointing along their strand), labels under them."""
    doc, st = ctx.doc, ctx.st
    out = []
    for s in sites:
        if s["kind"] not in ("loxp", "frt") or ctx.hidden(s["id"]):
            continue
        x = sx(s["at"])
        h = 6 * k
        d = -1 if s.get("strand") == "-" else 1
        col = ctx.color(s["id"], s.get("color"), "highlight" if s["kind"] == "loxp" else "accent")
        fill = col if st.fill != "none" else st.bg
        lbl = ctx.label(s["id"], s["label"] or ("loxP" if s["kind"] == "loxp" else "FRT"))
        out.append(f'<g id="{esc(s["id"])}" class="sc-el sc-site" data-kind="site" data-type="{s["kind"]}" data-label="{esc(lbl)}">'
                   f'<path d="M{f(x - d * h * .45)},{f(y_line - h / 2)} L{f(x + d * h * .55)},{f(y_line)} '
                   f'L{f(x - d * h * .45)},{f(y_line + h / 2)} Z" fill="{fill}" stroke="{S.darker(col, .35) if st.fill != "none" else st.ink}" '
                   f'stroke-width="{f(max(.4, st.stroke * .8))}"/>'
                   + doc.text(x, y_line + h / 2 + 1.5, lbl, size=st.small_size - .5, color=st.muted, baseline="top")
                   + "</g>")
        doc.box(s["id"], x - h / 2, y_line - h / 2, h, h, kind="site", label=lbl)
    return "".join(out)


def _regions(ctx, regions, span, y, below, k, edge=None):
    """Brackets over named spans, the label centred beyond the bracket. regions: the ones of this side; span(r)
    gives a region's x-extent (None: left out). A region may ask for a dotted or dashed line ("line") and for
    legs that run all the way to the bar ("drop", to edge: the bar's near edge); the name of a dropped bracket is
    set in its line, the line opened round it. Returns (svg, height)."""
    doc, st = ctx.doc, ctx.st
    regions = [(r, span(r)) for r in regions or [] if not ctx.hidden(r["id"])]
    # a bracket stops a little short of its span, so that neighbours over adjoining runs stay on one line
    regions = [(r, (sp[0] + 1.5, sp[1] - 1.5) if sp[1] - sp[0] > 8 and not r.get("drop") else sp)
               for r, sp in regions if sp]
    if not regions:
        return "", 0
    jn = _journal(st)
    fs0 = st.small_size
    sizes = [fs0 * (r.get("size") or 1) for r, _sp in regions]       # a bracket's name may be set larger
    fmax = max(sizes)
    items = [((a + b) / 2, max(b - a, measure(ctx.label(r["id"], r["label"]), fs_)))
             for (r, (a, b)), fs_ in zip(regions, sizes)]
    levels = _stagger(items, gap=1.5)
    step = fmax * 1.25 + 5 * k
    inline = [bool(r.get("drop")) and edge is not None and
              b - a > measure(ctx.label(r["id"], r["label"]), fs_) + 12 for (r, (a, b)), fs_ in zip(regions, sizes)]
    out = []
    for (r, (a, b)), (cx, _), lv, inl, fs in zip(regions, items, levels, inline, sizes):
        lbl = ctx.label(r["id"], r["label"])
        # a name in the line stands half its height over what is under the bracket, no further
        off = lv * step + (max(1.0, fs * .5 - 2.5) if inl else 3 * k)
        yy = y + (off if below else -off)
        col = st.ink if jn else st.muted
        dotted = r.get("line") == "dotted"
        lw_ = max(.5, st.line * .8) * (1.9 if dotted else 1)
        dash = {"dotted": f"{f(lw_)} {f(lw_ * 1.3)}", "dashed": st.dash}.get(r.get("line"))
        lw = measure(lbl, fs)
        if inl:                                      # legs to the bar, the name in the line
            hole = (lw / 2 + max(2.5, fs * (.9 if dotted else .45))) if lbl else 0
            d_ = (f"M{f(a)},{f(edge)} L{f(a)},{f(yy)} L{f(cx - hole)},{f(yy)} "
                  f"M{f(cx + hole)},{f(yy)} L{f(b)},{f(yy)} L{f(b)},{f(edge)}")
            body = f'<path class="sc-bracket" d="{d_}" {doc.line_paint(col, lw_, dash)}/>'
            ty = yy
        elif dash:
            tk = (3.5 if jn else 2.5) * k * (1 if below else -1)
            body = (f'<path class="sc-bracket" d="M{f(a)},{f(yy - tk)} L{f(a)},{f(yy)} L{f(b)},{f(yy)} '
                    f'L{f(b)},{f(yy - tk)}" {doc.line_paint(col, lw_, dash)}/>')
            ty = yy + fs * .8 + 1 if below else yy - fs * .8 - 1
        else:
            body = hbracket(doc, a, b, yy, below=below, tick=(3.5 if jn else 2.5) * k, color=st.ink if jn else None)
            ty = yy + fs * .8 + 1 if below else yy - fs * .8 - 1
        cx = min(max(cx, MARGIN + lw / 2), doc.w - MARGIN - lw / 2)
        body += doc.text(cx, ty, lbl, size=fs, color=st.ink, eid=f"lbl-{r['id']}")
        out.append(f'<g id="{esc(r["id"])}" class="sc-el sc-region" data-kind="region" '
                   f'data-side="{"below" if below else "above"}" data-label="{esc(lbl)}"'
                   + (f' data-line="{r["line"]}"' if r.get("line") else "") + f'>{body}</g>')
        doc.box(r["id"], a, min(yy, ty) - 3, b - a, 8, kind="region", label=lbl)
    if all(inline):
        return "".join(out), max(levels) * step + max(1.0, fmax * .5 - 2.5) + fmax * .6 + 1
    return "".join(out), (max(levels) + 1) * step + 2


def _side(regions, side, default):
    return [r for r in regions or [] if (r.get("side") or default) == side]


def _scale_bar(ctx, L, unit, x0, x1, y):
    """A scale bar of a round length about a fifth of the track. Returns svg."""
    doc, st = ctx.doc, ctx.st
    target = L / 5
    mag = 10 ** math.floor(math.log10(max(target, 1)))
    nice = min((1, 2, 5, 10), key=lambda m: abs(m * mag - target)) * mag
    w = (x1 - x0) * nice / L
    if unit == "bp" and nice >= 1000:
        txt = f"{nice / 1000:g} kb"
    else:
        txt = f"{nice:g} {unit}"
    return (f'<g id="scale-bar" class="sc-scalebar"><path d="M{f(x1 - w)},{f(y)} L{f(x1)},{f(y)}" '
            f'{doc.line_paint(st.ink, st.line * 1.3)}/>'
            + doc.text(x1 - w / 2, y + st.small_size * 1.05, txt, size=st.small_size, color=st.muted) + "</g>")


def _ruler(ctx, t, sx, v0, v1, y, k):
    """A ruler along a track: an axis at y from v0 to v1 with ticks at round values and their numbers beyond
    (above or below by the ruler's side), the unit after the last number. Returns (svg, height)."""
    doc, st = ctx.doc, ctx.st
    ru = t.get("ruler")
    if not ru:
        return "", 0
    d = -1 if ru.get("side") == "above" else 1
    unit = ru.get("unit") or t.get("unit") or ""
    div = {"kb": 1e3, "mb": 1e6}.get(unit.lower(), 1) if (t.get("unit") or "bp").lower() in ("bp", "nt") else 1
    span = max(v1 - v0, 1)
    step = ru.get("step")
    if not step or step <= 0 or span / step > 40:
        raw = span / 6
        mag = 10 ** math.floor(math.log10(max(raw, 1e-9)))
        step = min((1, 2, 2.5, 5, 10), key=lambda m: abs(m * mag - raw)) * mag
    vals = [v0]
    v = math.floor(v0 / step) * step + step
    while v <= v1 + step * 1e-6:
        if v - v0 > step * .35:
            vals.append(v)
        v += step
    fs = st.small_size
    tick = 2.5 * k
    col = st.ink if _journal(st) else st.muted
    hair = max(.4, st.line * .8)

    def fmt(val):
        x = val / div
        return str(int(round(x))) if abs(x - round(x)) < 1e-6 else f"{x:g}"

    out = [f'<path d="M{f(sx(v0))},{f(y)} L{f(sx(v1))},{f(y)}" {doc.line_paint(col, hair)}/>']
    labels = []
    for i, val in enumerate(vals):
        out.append(f'<path d="M{f(sx(val))},{f(y)} L{f(sx(val))},{f(y + d * tick)}" {doc.line_paint(col, hair)}/>')
        txt = fmt(val) + (f" {unit}" if i == len(vals) - 1 and unit else "")
        labels.append((sx(val), txt, measure(txt, fs)))
    last_r = -1e9
    keep = []
    labels = [(min(x, doc.w - MARGIN - w / 2), txt, w) for x, txt, w in labels]
    for i, (x, txt, w) in enumerate(labels):
        if i == len(labels) - 1:
            while keep and keep[-1][0] + keep[-1][2] / 2 + 2.5 > x - w / 2 and len(keep) > 1:
                keep.pop()
            keep.append((x, txt, w))
        elif x - w / 2 > last_r + 2.5:
            keep.append((x, txt, w))
            last_r = x + w / 2
    for x, txt, w in keep:
        x = min(x, doc.w - MARGIN - w / 2)
        out.append(doc.text(x, y + d * (tick + 1.5 + fs * .5), txt, size=fs, color=col))
    rid = f"{t['id']}-ruler"
    doc.box(rid, sx(v0), min(y, y + d * (tick + fs * 1.3)), sx(v1) - sx(v0), tick + fs * 1.3, kind="ruler")
    return (f'<g id="{esc(rid)}" class="sc-el sc-ruler" data-kind="ruler" data-unit="{esc(unit)}">{"".join(out)}</g>',
            tick + fs * 1.3 + 4)


def _ruler_h(ctx, t, side, k):
    ru = t.get("ruler")
    return 2.5 * k + ctx.st.small_size * 1.3 + 4 if ru and ru.get("side") == side else 0


# ------------------------------------------------------------------ construct
def _plain_part(doc, ptype, c, top, gw, gh, col, rev, outline=None):
    """A construct part in the journals' manner: coding sequences as flat arrows, regions and repeats as flat
    blocks, the promoter as a black bent hairline arrow, the terminator as a black T. Returns (svg, fill) or
    None for a part that keeps its SBOL drawing."""
    st = doc.style
    b0 = top + gh * G.BOX[0] / 100
    bh = gh * (G.BOX[1] - G.BOX[0]) / 100
    base = top + gh * G.BASE / 100
    x = c - gw / 2
    edge = f'stroke="{col}" stroke-width=".25"' if st.card == "plain" else \
        f'stroke="{st.ink}" stroke-width="{f(max(.35, st.stroke * .8))}"'
    if outline:
        edge = 'stroke="{}" stroke-width="{}"'.format(_keyline(st, outline, col)[0], f(_keyline(st, outline, col)[1]))
    if ptype == "cds":
        hd = G.cds_head(gw, gh)
        pts = [(x, b0), (x + gw - hd, b0), (x + gw, b0 + bh / 2), (x + gw - hd, b0 + bh), (x, b0 + bh)]
        if rev:
            pts = [(2 * c - px, py) for px, py in pts]
        return (f'<path d="M{" L".join(f"{f(px)},{f(py)}" for px, py in pts)} Z" fill="{col}" {edge} '
                f'stroke-linejoin="round"/>'), col
    if ptype in ("engineered_region", "operator", "utr", "itr"):
        hh = bh * (.62 if ptype == "utr" else 1)
        w = gw * (.76 if ptype == "operator" else 1)
        fill = S.mix(col, st.bg, .45) if ptype == "itr" else col
        if st.card == "plain" and not outline or outline == "none":
            edge = f'stroke="{fill}" stroke-width=".25"'
        return (f'<rect x="{f(c - w / 2)}" y="{f(base - hh / 2)}" width="{f(w)}" height="{f(hh)}" fill="{fill}" '
                f'{edge}/>'), fill
    lw = max(.6, st.line)
    d = -1 if rev else 1
    if ptype == "promoter":                      # a bent arrow about as high as the gene boxes, not higher
        xs, xe, yt, hs = c - d * gw * .3, c + d * gw * .2, base - bh * .5 - gh * .02, gh * .075
        return (f'<path d="M{f(xs)},{f(base)} L{f(xs)},{f(yt)} L{f(xe)},{f(yt)}" {doc.line_paint(st.ink, lw)}/>'
                f'<path d="M{f(xe)},{f(yt - hs)} L{f(xe + d * hs * 2)},{f(yt)} L{f(xe)},{f(yt + hs)} Z" '
                f'fill="{st.ink}"/>'), None
    if ptype == "terminator":
        yt = top + gh * .2
        return (f'<path d="M{f(c)},{f(base)} L{f(c)},{f(yt)} M{f(c - gw * .28)},{f(yt)} L{f(c + gw * .28)},{f(yt)}" '
                f'{doc.line_paint(st.ink, lw)}/>'), None
    return None


def _repeat_array(ctx, p, c, gw, base, body_h, ty, b1, k, x_end=None):
    """A repeat-spacer array: as many diamonds (the repeats) as asked on a thick black line, each named over it,
    the spacers as small coloured boxes between them. Returns svg."""
    doc, st = ctx.doc, ctx.st
    n = p["repeats"]
    pitch = gw / n
    hh = body_h * .38
    hw = min(pitch * .3, hh * .85)
    ink = st.fill == "none"
    out = [f'<path class="sc-array-line" d="M{f(c - gw / 2)},{f(base)} L{f(max(c + gw / 2, x_end or 0))},{f(base)}" '
           f'{doc.line_paint(st.ink, max(2.0, st.line * 4))}/>']
    cols = p.get("colors") or []
    pal = [st.color(r) for r in ("accent_2", "pathogen", "kinase", "accent", "enzyme", "tf")]
    name = p.get("repeat_label") or ctx.label(p["id"], p["label"]) or "DR"
    dark = st.color("gene")
    fs, small = st.font_size, st.small_size
    # each repeat takes its own name over it: at the label size, else smaller; when even the smallest would touch
    # its neighbour the array is named once, over a bracket that spans it
    ns = fs
    while ns > _floor(fs) + .01 and pitch < measure(name, ns) + ns * .45:
        ns = max(_floor(fs), ns - .5)
    each = pitch >= measure(name, ns) + ns * .45
    sp_on = p.get("spacers", True) and n > 1
    sp_names = [ctx.label(f"{p['id']}-spacer{i + 1}", v) for i, v in enumerate(p.get("spacer_labels") or [])]
    sp_names = sp_names[:n - 1] if sp_on else []
    sp_each = bool(sp_names) and all(pitch >= measure(v, small) + small * .45 for v in sp_names)
    y_sp = b1 + 2 + small * .6
    for i in range(n):
        x = c - gw / 2 + pitch * (i + .5)
        if i < n - 1 and p.get("spacers", True) and not ink:
            sw_ = max(2.0, pitch - 2 * hw - 3)
            out.append(f'<rect class="sc-spacer" x="{f(x + pitch / 2 - sw_ / 2)}" y="{f(base - hh * .62)}" '
                       f'width="{f(sw_)}" height="{f(hh * 1.24)}" fill="{pal[i % len(pal)]}"/>')
        col = S.resolve_color(cols[i % len(cols)], st) if cols else dark
        out.append(f'<path class="sc-repeat" d="M{f(x - hw)},{f(base)} L{f(x)},{f(base - hh)} L{f(x + hw)},{f(base)} '
                   f'L{f(x)},{f(base + hh)} Z" fill="{st.bg if ink else col}" stroke="{st.ink if ink else col}" '
                   f'stroke-width="{f(max(.4, st.stroke * .8))}"/>')
        if each:
            out.append(doc.text(x, ty + (fs - ns) * .45, name, size=ns, eid=f"lbl-{p['id']}-{i + 1}"))
        if sp_each and i < len(sp_names) and sp_names[i]:
            out.append(doc.text(x + pitch / 2, y_sp, sp_names[i], size=small, cls="sc-label sc-spacer-name",
                                eid=f"lbl-{p['id']}-spacer{i + 1}"))
    lead = st.ink if _journal(st) or ink else st.muted
    if not each:                                                 # squeezed: named once, over a bracket
        yb_ = max(ty + fs * .55 + .5, base - hh - 1.5 - 2.2 * k)
        out.append('<g class="sc-array-bracket">'
                   + hbracket(doc, c - gw / 2 + pitch / 2 - hw, c + gw / 2 - pitch / 2 + hw, yb_, below=False,
                              tick=2.2 * k, color=lead) + "</g>")
        out.append(doc.text(c, ty, name, eid=f"lbl-{p['id']}-1"))
    if sp_names and not sp_each:                                 # the spacers likewise, under the array
        uniq = list(dict.fromkeys(v for v in sp_names if v))
        one = uniq[0] if len(uniq) == 1 else f"{uniq[0]}\u2013{uniq[-1]}"
        out.append('<g class="sc-array-bracket">'
                   + hbracket(doc, c - gw / 2 + pitch * .5 + hw, c + gw / 2 - pitch * .5 - hw, base + hh + 2,
                              below=True, tick=2.2 * k, color=lead) + "</g>")
        y_sp = max(y_sp, base + hh + 3.5 + small * .6)
        out.append(doc.text(c, y_sp, one, size=small, cls="sc-label sc-spacer-name", eid=f"lbl-{p['id']}-spacer1"))
    if p.get("repeat_label") and p["label"]:
        lbl = ctx.label(p["id"], p["label"])
        out.append(doc.text(c, (y_sp + small * 1.25) if sp_names else b1 + 2 + small * .6, lbl, size=small,
                            eid=f"lbl-{p['id']}"))
    return "".join(out)


def _construct(ctx, t, x0, x1, y, k, _shared=None):
    doc, st = ctx.doc, ctx.st
    fs = st.font_size
    jn = _journal(st)
    bold = _name_weight(st) == "bold"
    every = [p for p in t["parts"] if not ctx.hidden(p["id"])]
    # a promoter hung under the line takes no place of its own: it stands under the part it drives
    hung = [p for p in every if p["type"] == "promoter" and p.get("side") == "below"]
    parts = [p for p in every if p not in hung]
    if not parts:
        parts, hung = every, []
    if not parts:
        return "", 20, y + 10
    boxy = BOX_PARTS + (("itr",) if jn else ())
    gh = 30 * k * (t.get("height") or 1)             # every part one height
    body_h = gh * (G.BOX[1] - G.BOX[0]) / 100
    pad = 5 * k
    widths, gws = [], []
    for p in parts:
        g = G.find(p["type"])
        lbl = ctx.label(p["id"], p["label"])
        lw = measure(lbl, fs, bold) if lbl else 0
        rel = p.get("rel") or 1                      # a short gene (an RNA gene beside protein genes), a long one
        if p.get("repeats"):
            rl = p.get("repeat_label") or lbl or "DR"
            w = p["repeats"] * max(17 * k, measure(rl, fs) + fs * .9,
                                   max([measure(v, st.small_size) + 3 for v in p.get("spacer_labels") or []] + [0])) \
                * max(1, rel)                        # "length": the repeats spread further apart
        elif p["type"] == "cds":
            w = max(40 * k * rel, (lw + 2 * pad + body_h * .62) * (rel if rel > 1 else 1)) if rel >= 1 else \
                max(14 * k, 40 * k * rel)
        elif p["type"] == "engineered_region" or (p["type"] == "itr" and jn):
            w = max((20 if p["type"] != "itr" else 11) * k, lw + (2 * pad if p["type"] != "itr" else 5 * k))
        elif p["type"] == "utr":
            w = max(14 * k, min(lw + 2 * pad, 40 * k)) if lbl else 14 * k
        else:
            w = g.w * k * 1.15
        gws.append(w)
        if p.get("repeats"):
            pass
        elif lbl and p["type"] not in ("cds", "engineered_region") and not (p["type"] == "itr" and jn):
            w = max(w, measure(lbl, fs) + 6 * k)     # the slot holds the label, so labels stay on one line
        widths.append(w)
    avail = x1 - x0 - 8
    if t.get("scale") == "bp" and all(p.get("bp") for p in parts):
        tot = sum(p["bp"] for p in parts)
        widths = [max(w * .5, avail * p["bp"] / tot) for w, p in zip(widths, parts)]
        gws = [min(g_, w) if p["type"] not in boxy else w for g_, w, p in zip(gws, widths, parts)]
    gws = [w if p["type"] in BOX_PARTS else g_ for g_, w, p in zip(gws, widths, parts)]
    gap = 2.5 * k
    total = sum(widths) + gap * (len(parts) - 1)
    if total > avail:
        s_ = avail / total
        # a repeat array keeps the room its names need at the label size; the other parts give way a little more
        keep = [min(w, p["repeats"] * (measure(p.get("repeat_label") or ctx.label(p["id"], p["label"]) or "DR", fs)
                                       + fs * .55)) if p.get("repeats") else 0 for p, w in zip(parts, widths)]
        soft = sum(widths) - sum(keep)
        s2 = (avail - gap * s_ * (len(parts) - 1) - sum(keep)) / soft if soft > 0 else 0
        if sum(keep) and s2 >= s_ * .7:       # (every gene by one factor: a long gene stays as long as asked)
            widths = [k_ + (w - k_) * s2 for w, k_ in zip(widths, keep)]
        else:
            widths = [w * s_ for w in widths]
        gws = [min(g_, w) for g_, w in zip(gws, widths)]
        gap *= s_
        total = avail
    centers, cx = [], x0 + 4
    for i, (p, w) in enumerate(zip(parts, widths)):
        if i and p.get("over"):          # drawn over the part before it, by that share of that part's width
            lap = gap + gws[i - 1] * p["over"] + (widths[i - 1] - gws[i - 1]) / 2 + (w - gws[i]) / 2
            cx -= lap
            total -= lap
        centers.append(cx + w / 2)
        cx += w + gap
    spans = {p["id"]: (c - gw / 2, c + gw / 2) for p, c, gw in zip(parts, centers, gws)}
    hang = []                                         # (part, the x of its stem, its direction)
    h_hs, h_run = 2.2 * k, body_h * .7
    h_drop = body_h * .5 + h_hs + 1.4 * k             # from the line down to the arrow, clear of the boxes
    for p in hung:
        i = every.index(p)
        before = next((q for q in reversed(every[:i]) if q not in hung), None)
        after = next((q for q in every[i + 1:] if q not in hung), None)
        rev_ = p.get("strand") == "-"
        tgt = (before or after) if rev_ else (after or before)
        d_ = -1 if rev_ else 1
        xs_ = spans[tgt["id"]][1] + gap * .5 if rev_ else spans[tgt["id"]][0] - gap * .5
        xs_ = min(max(xs_, x0 + 1 + (h_run + 2 * h_hs if rev_ else 0)), x0 + 7 + total - (0 if rev_ else h_run))
        hang.append((p, xs_, d_))
        spans[p["id"]] = (min(xs_, xs_ + d_ * (h_run + 2 * h_hs)), max(xs_, xs_ + d_ * (h_run + 2 * h_hs)))
    # where each name goes: in its box (set smaller when it must be), else on the line above; in the journals'
    # manner a box's name that does not fit goes underneath on a leader
    place = []
    for p, c, w, gw in zip(parts, centers, widths, gws):
        lbl = ctx.label(p["id"], p["label"])
        if p.get("repeats"):
            place.append(("repeats", fs))
            continue
        if not lbl:
            place.append(None)
            continue
        if p["type"] in ("cds", "engineered_region") or (jn and p["type"] in ("utr", "itr")):
            room = gw - (G.cds_head(gw, gh) if p["type"] == "cds" else 0)
            size = _fit(lbl, room, fs, bold, pad=min(2 * pad * .6, 3 + room * .08))
            if not size and jn and p["type"] == "cds" and \
                    measure(lbl, _floor(fs), bold) <= gw - G.cds_head(gw, gh) * .5 - 1:
                size = _floor(fs)        # a short gene beside a long one: its name at the floor, close to its ends
            if size and (p["type"] != "utr" or size == fs):
                place.append(("in", size))
                continue
            if jn and p["type"] != "utr":
                place.append(("below", st.small_size))
                continue
        place.append(("above", fs))
    above = [(c, gw - 2 if pl[0] == "repeats" else measure(ctx.label(p["id"], p["label"]), fs))
             for p, c, pl, gw in zip(parts, centers, place, gws) if pl and pl[0] in ("above", "repeats")]
    below = [(c, measure(ctx.label(p["id"], p["label"]), st.small_size)) for p, c, pl in zip(parts, centers, place)
             if pl and pl[0] == "below"]
    lv = _stagger(above, gap=5)
    lvb = _stagger(below, gap=4)
    nlev = (max(lv) + 1) if lv else 0
    nlevb = (max(lvb) + 1) if lvb else 0
    lab_h = fs * 1.3
    lab_hb = st.small_size * 1.3
    band_a = nlev * lab_h + (1 if nlev else 0) + gh * G.BOX[0] / 100
    band_b = nlevb * lab_hb + (3 if nlevb else 0)
    for p in parts:                                   # what is written under a repeat array: spacer names, its own
        if p.get("repeats"):
            rows_ = (1 if p.get("spacer_labels") and p.get("spacers", True) else 0) + \
                (1 if p.get("repeat_label") and p["label"] else 0)
            band_b = max(band_b, rows_ * lab_hb + (5 if rows_ else 0))
    if hang:                                          # the hung arrows and their names, under the boxes
        named = any(ctx.label(p["id"], p["label"]) for p, _x, _d in hang)
        band_b = max(band_b, h_drop - body_h * .5 + h_hs + 1 + (lab_hb if named else 0))
    blocked_a = [(c - w / 2, c + w / 2) for c, w in above] + \
                [spans[p["id"]] for p in parts if p["type"] not in boxy]
    blocked_b = [(c - w / 2, c + w / 2) for c, w in below] + [spans[p["id"]] for p, _x, _d in hang]
    sites = _sites_of(t)
    it_a, it_b = _part_items(ctx, sites, spans, "above"), _part_items(ctx, sites, spans, "below")
    regs = t.get("regions") or []

    def rspan(r):
        if r.get("from") not in spans:
            return None
        return spans[r["from"]][0], spans.get(r.get("to"), spans[r["from"]])[1]

    lo, hi = x0, x1
    ca = max(_measure(doc, _callouts, ctx, it_a, 0, "above", k, lo, hi, band_a, blocked_a), band_a)
    ra = _measure(doc, _regions, ctx, _side(regs, "above", "above"), rspan, 0, False, k, 0)
    b0 = y + ra + ca                                  # the top of the boxes
    top = b0 - gh * G.BOX[0] / 100
    base = top + gh * G.BASE / 100
    b1 = b0 + body_h
    # the DNA line, broken where a box part sits on it (so it never runs through a label, whatever the fill)
    half = {"operator": .38}                              # the operator's box is narrower than its slot
    cuts = sorted((c - gw * half.get(p["type"], .5) + .3, c + gw * half.get(p["type"], .5) - .3)
                  for p, c, gw in zip(parts, centers, gws) if p["type"] in boxy)
    segs, cur = [], x0
    for a_, b_ in cuts:
        if a_ > cur:
            segs.append(f"M{f(cur)},{f(base)} L{f(a_)},{f(base)}")
        cur = max(cur, b_)
    if x0 + 8 + total > cur:
        segs.append(f"M{f(cur)},{f(base)} L{f(x0 + 8 + total)},{f(base)}")
    out = [f'<path class="sc-dna" d="{" ".join(segs)}" {doc.line_paint(st.ink, max(.6, st.line))}/>']
    li, lib = iter(lv), iter(lvb)
    for p, c, w, pl, gw in zip(parts, centers, widths, place, gws):
        g = G.find(p["type"])
        col = ctx.color(p["id"], p.get("color") or (_fp_color(p["label"], st) and p["label"]), g.role)
        if p.get("color") is None and p["type"] == "cds":
            col = _fp_color(p["label"], st) or col
        lbl = ctx.label(p["id"], p["label"])
        rev = p.get("strand") == "-"
        drawn = _plain_part(doc, p["type"], c, top, gw, gh, col, rev, _outline(ctx, t)) if jn else None
        if p.get("repeats"):
            body, fill = _repeat_array(ctx, p, c, gw, base, body_h, b0 - gh * G.BOX[0] / 100 - 2 - fs * .45
                                       - next(li) * lab_h, b1, k,
                                       x_end=x0 + 8 + total if p is parts[-1] else None), None
        elif drawn:
            body, fill = drawn
        else:
            body = G.draw(doc, p["type"], c, top + gh / 2, gw, gh, color=col, cls="sc-glyph", params=p.get("pose"))
            if rev:
                body = f'<g transform="translate({f(2 * c)} 0) scale(-1 1)">{body}</g>'
            fill = col if p["type"] == "cds" else (S.mix(col, st.bg, .55) if p["type"] == "engineered_region" else col)
        if pl and pl[0] == "in":
            tx = c
            if p["type"] == "cds":           # centred on the body, not on the body plus its head
                hd = G.cds_head(gw, gh)
                tx = c - hd / 2 if not rev else c + hd / 2
            body += doc.text(tx, base, lbl, color=_on(fill, st), eid=f"lbl-{p['id']}", size=pl[1],
                             weight=_name_weight(st))
        elif pl and pl[0] == "repeats":
            pass
        elif pl and pl[0] == "above":
            level = next(li)
            ty = b0 - gh * G.BOX[0] / 100 - 2 - level * lab_h - fs * .45
            lx, ly = ctx.at(f"lbl-{p['id']}", c, ty)
            body += doc.text(lx, ly, lbl, eid=f"lbl-{p['id']}", cls="sc-label sc-movable")
            if level:
                body += (f'<path d="M{f(c)},{f(ty + fs * .55)} L{f(c)},{f(top + 1)}" '
                         f'{doc.line_paint(st.rule, max(.35, st.line * .6))}/>')
        elif pl:
            level = next(lib)
            ty = b1 + 3 + level * lab_hb + st.small_size * .5
            lx, ly = ctx.at(f"lbl-{p['id']}", c, ty)
            body += (f'<path d="M{f(c)},{f(b1 + .5)} L{f(c)},{f(ty - st.small_size * .55)}" '
                     f'{doc.line_paint(st.ink, max(.35, st.line * .6))}/>')
            body += doc.text(lx, ly, lbl, size=st.small_size, eid=f"lbl-{p['id']}", cls="sc-label sc-movable")
        out.append(f'<g id="{esc(p["id"])}" class="sc-el sc-part" data-kind="part" data-glyph="{p["type"]}" '
                   f'data-label="{esc(lbl)}">{body}</g>')
        doc.box(p["id"], c - gw / 2, top, gw, gh, kind="part", label=lbl, glyph=p["type"])
    for p, xs_, d_ in hang:                           # a bent arrow under the line, pointing along its strand
        lbl = ctx.label(p["id"], p["label"])
        col = ctx.color(p["id"], p.get("color"), "accent")
        yt_ = base + h_drop
        xe_ = xs_ + d_ * h_run
        plain = jn or st.fill == "none"                # black hairline in the journals' manner, else the part's colour
        pc, pw_ = (st.ink, max(.6, st.line)) if plain else (col, max(.7, st.line * 1.3))
        head_ = f"M{f(xe_)},{f(yt_ - h_hs)} L{f(xe_ + d_ * h_hs * 2)},{f(yt_)} L{f(xe_)},{f(yt_ + h_hs)} Z"
        body = (f'<path d="M{f(xs_)},{f(base)} L{f(xs_)},{f(yt_)} L{f(xe_)},{f(yt_)}" {doc.line_paint(pc, pw_)}/>'
                f'<path d="{head_}" fill="{pc}"/>')
        if lbl:
            lx, ly = ctx.at(f"lbl-{p['id']}", (xs_ + xe_) / 2, yt_ + h_hs + 1 + st.small_size * .55)
            body += doc.text(lx, ly, lbl, size=st.small_size, eid=f"lbl-{p['id']}", cls="sc-label sc-movable")
        out.append(f'<g id="{esc(p["id"])}" class="sc-el sc-part sc-part-below" data-kind="part" '
                   f'data-glyph="promoter" data-side="below" data-label="{esc(lbl)}">{body}</g>')
        a_, b_ = spans[p["id"]]
        doc.box(p["id"], a_, base, b_ - a_, h_drop + h_hs, kind="part", label=lbl, glyph="promoter")
    svg_a, _ = _callouts(ctx, it_a, b0, "above", k, lo, hi, band_a, blocked_a)
    out.append(svg_a)
    out.append(_regions(ctx, _side(regs, "above", "above"), rspan, b0 - ca - 1, False, k, b0)[0])
    yb = max(b1, top + gh * .86)
    svg_b, cb = _callouts(ctx, it_b, b1, "below", k, lo, hi, band_b, blocked_b)
    out.append(svg_b)
    yb = max(yb, b1 + max(cb, band_b))
    svg_r, rb = _regions(ctx, _side(regs, "below", "above"), rspan, yb + 1, True, k, b1)
    out.append(svg_r)
    yb += rb
    ctx.geo[t["id"]] = {"top": b0, "bot": b1, "y1": yb if yb > top + gh * .9 else b1, "xa": x0 + 4,
                        "xb": x0 + 4 + total, "parts": spans, "hung": [spans[p["id"]] for p, _x, _d in hang]}
    if t.get("circular"):                             # the ends closed into a ring under the map, named on it
        name = ctx.label(f"{t['id']}-backbone", t.get("backbone") or "")
        yr = yb + (6 if name else 4) * k
        xl, xr, r = x0 - 5, x0 + 8 + total + 5, 4 * k
        out.append(f'<path class="sc-ring" d="M{f(x0)},{f(base)} L{f(xl + r)},{f(base)} '
                   f'Q{f(xl)},{f(base)} {f(xl)},{f(base + r)} '
                   f'L{f(xl)},{f(yr - r)} Q{f(xl)},{f(yr)} {f(xl + r)},{f(yr)} L{f(xr - r)},{f(yr)} '
                   f'Q{f(xr)},{f(yr)} {f(xr)},{f(yr - r)} L{f(xr)},{f(base + r)} '
                   f'Q{f(xr)},{f(base)} {f(xr - r)},{f(base)} '
                   f'L{f(x0 + 8 + total)},{f(base)}" '
                   + (doc.line_paint(st.ink, max(.6, st.line)) if jn else doc.line_paint(st.muted, st.line * .8, "2 2"))
                   + "/>")
        if name:
            out.append(doc.text((xl + xr) / 2, yr, name, size=st.small_size, halo=st.bg, eid=f"lbl-{t['id']}-backbone"))
        yb = yr + (st.small_size * .7 if name else 2)
    return "".join(out), yb - y, base


# ------------------------------------------------------------------ fusion: abutting boxes
FUSION_ROLE = {"tag": "accent_2", "site": "enzyme", "protease": "enzyme", "linker": "neutral", "signal": "neutral",
               "protein": "protein", "fp": "accent", "domain": "kinase", "reporter": "accent", "other": "neutral"}
FUSION_PALE = {"tag": .62, "site": .62, "protease": .62, "linker": .78, "signal": .55, "protein": .2, "fp": .15,
               "domain": .35, "reporter": .15, "other": .6}


def _fusion(ctx, t, x0, x1, y, k, _shared=None):
    doc, st = ctx.doc, ctx.st
    fs = st.font_size
    jn = _journal(st)
    parts = [p for p in t["parts"] if not ctx.hidden(p["id"])]
    if not parts:
        return "", 20, y + 10
    h = fs * 2.2 * (t.get("height") or 1)
    pad = 5 * k

    def heavy(p):
        return not jn and (p.get("kind") or "protein") in ("protein", "fp", "reporter", "domain")

    widths = []
    for p in parts:
        lbl = ctx.label(p["id"], p["label"])
        w = measure(lbl, fs, heavy(p) or not jn) + 2 * pad if lbl else 8 * k
        if p.get("kind") == "linker" and not lbl:
            w = 6 * k
        # "w": the box's width in bar heights (a sliver named outside); else at least a small box
        widths.append(max(1.2, p["w"] * h) if p.get("w") else max(w, 12 * k))
    if t.get("scale") == "aa" and all(p.get("aa") for p in parts):
        tot = sum(p["aa"] for p in parts)
        avail = x1 - x0 - 4
        widths = [avail * p["aa"] / tot for p in parts]
    total = sum(widths)
    if total > x1 - x0 - 4:
        s_ = (x1 - x0 - 4) / total
        widths = [w * s_ for w in widths]
        total = x1 - x0 - 4
    # where the row starts: at the left; a zoom narrower than its column stands under the region it enlarges;
    # a second row ("under") starts where the row over it does
    start = x0 + 2
    z_ = t.get("zoom_of")
    over_g = ctx.geo.get(t.get("under")) if t.get("under") else None
    if over_g:
        start = min(max(over_g["xa"], x0 + 2), max(x0 + 2, x1 - 2 - total))
    elif z_ and ctx.geo.get(z_["track"]) and t.get("place") != "left":
        za, zb = _zoom_span(ctx.geo[z_["track"]], z_)
        start = min(max((za + zb) / 2 - total / 2 + getattr(ctx, "slide", {}).get(t["id"], 0), x0 + 2),
                    max(x0 + 2, x1 - 2 - total))
    spans, cx = {}, start
    for p, w in zip(parts, widths):
        spans[p["id"]] = (cx, cx + w)
        cx += w
    sites = _sites_of(t)
    regs = t.get("regions") or []
    it_a, it_b = _part_items(ctx, sites, spans, "above"), _part_items(ctx, sites, spans, "below")
    sizes = []
    for p, w in zip(parts, widths):                   # a name that does not fit is set smaller, then goes below
        lbl = ctx.label(p["id"], p["label"])
        out_ = p.get("label_side") in ("above", "below")             # or outside where the part asks for it
        sizes.append(_fit(lbl, w, fs, heavy(p), pad=2.5) if lbl and not out_ else None)
        if lbl and sizes[-1] is None:
            a, b = spans[p["id"]]
            (it_a if p.get("label_side") == "above" else it_b).append(
                {"s": {"id": p["id"], "kind": "domain-label", "label": lbl, "key": bool(p.get("bold")),
                       "straight": out_},
                 "xa": (a + b) / 2, "xb": (a + b) / 2})

    def rspan(r):
        if r.get("from") not in spans:
            return None
        return spans[r["from"]][0], spans.get(r.get("to"), spans[r["from"]])[1]

    lo, hi = x0, x1
    site_kw = {"bar": h, "outline": _outline(ctx, t), "size": t.get("site_size"),
               "straight": t.get("site_labels") == "straight"}
    ca = _measure(doc, _callouts, ctx, it_a, 0, "above", k, lo, hi, **site_kw)
    ra = _measure(doc, _regions, ctx, _side(regs, "above", "below"), rspan, 0, False, k, 0)
    top = y + ra + ca
    mid = top + h / 2
    out = []
    for p, w, size in zip(parts, widths, sizes):
        kind = p.get("kind") or "protein"
        lbl = ctx.label(p["id"], p["label"])
        fpc = _fp_color(lbl, st)
        col = ctx.color(p["id"], p.get("color"), FUSION_ROLE.get(kind, "protein"))
        pale = FUSION_PALE.get(kind, .2)
        if fpc and not p.get("color"):
            col, pale = fpc, .1
        if jn and p.get("color"):
            pale = 0
        cx = spans[p["id"]][0]
        rect, fill = _seg(doc, cx, top, w, h, col, pale=pale, outline=_outline(ctx, t))
        body = rect
        if lbl and size:
            body += doc.text(cx + w / 2, mid, lbl, color=_on(fill, st), size=size,
                             weight="bold" if heavy(p) else None, eid=f"lbl-{p['id']}")
        out.append(f'<g id="{esc(p["id"])}" class="sc-el sc-part" data-kind="part" data-type="{kind}" '
                   f'data-label="{esc(lbl)}">{body}</g>')
        doc.box(p["id"], cx, top, w, h, kind="part", label=lbl)
    out.append(_callouts(ctx, it_a, top, "above", k, lo, hi, **site_kw)[0])
    out.append(_regions(ctx, _side(regs, "above", "below"), rspan, top - ca - 1, False, k, top)[0])
    svg_b, cb = _callouts(ctx, it_b, top + h, "below", k, lo, hi, **site_kw)
    out.append(svg_b)
    svg_r, rb = _regions(ctx, _side(regs, "below", "below"), rspan, top + h + cb + 2, True, k, top + h)
    out.append(svg_r)
    yb = top + h + cb + rb
    ctx.geo[t["id"]] = {"top": top, "bot": top + h, "y1": yb, "xa": start, "xb": start + sum(widths),
                        "parts": spans}
    return "".join(out), yb - y, mid


def _vertical(ctx, t, x0, x1, y, k, _shared=None):
    """A fusion stood on end, as a receptor is drawn through a membrane: the parts stacked top to bottom on the
    chain, pale with an outline in a darker tone, each named at its right; two dashed lines across where the
    membrane is; brackets (regions) at the left."""
    doc, st = ctx.doc, ctx.st
    fs = st.font_size
    ink = st.fill == "none"
    parts = [p for p in t["parts"] if not ctx.hidden(p["id"])]
    if not parts:
        return "", 20, y + 10
    pw, unit, gap = 8 * k, fs * 2.1, 3.5 * k
    mem = t.get("membrane") or {}
    scaled = t.get("scale") == "aa" and all(p.get("aa") for p in parts)
    tot = sum(p["aa"] for p in parts) if scaled else 0
    hs = []
    for p in parts:
        bare = (p.get("kind") == "linker")                       # a linker is the chain itself, a little longer
        h = unit * len(parts) * p["aa"] / tot if scaled else unit * (1.5 if p.get("shape") == "pair" else 1)
        hs.append(max(5 * k, h) if not bare else max(7 * k, h * .5))
    colw = 2 * pw + 2 * k if any(p.get("shape") == "pair" for p in parts) else pw
    names = [ctx.label(p["id"], p["label"]) for p in parts]
    lab_w = max([measure(n, fs) for n in names] + [0])
    regs = [r for r in t.get("regions") or [] if not ctx.hidden(r["id"]) and r.get("from")]
    rs = st.small_size
    rw = max([measure(ctx.label(r["id"], r["label"]), rs) for r in regs] + [0])
    tick = 3 * k
    turned = bool(regs) and rw + tick + 5 + colw + 5 + lab_w > x1 - x0      # no room: the bracket names read upward
    left = (tick + 4 + (rs * 1.1 if turned else rw + 2)) if regs else 3
    ns = fs                                                      # the names set smaller where the panel is narrow
    while ns > max(MIN_FS, st.small_size - 1) and left + colw + 6 + lab_w > x1 - x0:
        ns = max(MIN_FS, st.small_size - 1, ns - .5)
        lab_w = max([measure(n, ns) for n in names] + [0])
    cx = x0 + left + colw / 2 + 1
    tops, yy = {}, y + 3 * k                                     # room over the first part for a pair's loop
    between = mem.get("between")
    for p, h in zip(parts, hs):
        tops[p["id"]] = (yy, yy + h)
        yy += h + gap
        if between and between[0] == p["id"]:
            yy += 7 * k
    bottom = yy - gap
    edge_w = max(.8, st.line * 1.4)
    out = [f'<path class="sc-chain" d="M{f(cx)},{f(tops[parts[0]["id"]][0] + 2)} L{f(cx)},{f(bottom - 2)}" '
           f'{doc.line_paint(st.ink, max(.6, st.line * 1.2))}/>']
    for p, name in zip(parts, names):
        ya, yb = tops[p["id"]]
        kind = p.get("kind") or "protein"
        col = ctx.color(p["id"], p.get("color"), FUSION_ROLE.get(kind, "protein"))
        col = _fp_color(name, st) or col if not p.get("color") else col
        fill = st.bg if ink else S.mix(col, st.bg, .8)
        edge = st.ink if ink else (S.darker(col, .12) if S.luminance(col) > .6 else col)
        paint = f'fill="{fill}" stroke="{edge}" stroke-width="{f(edge_w)}"'
        body = ""
        if p.get("shape") == "pair":                             # two lobes side by side, joined over the top
            xl, xr = cx - pw / 2 - k, cx + pw / 2 + k
            body += (f'<rect x="{f(cx - 1)}" y="{f(ya - 3 * k)}" width="2" height="{f(yb - ya + 3 * k + 1)}" '
                     f'fill="{st.bg}"/>'
                     f'<path d="M{f(xl)},{f(ya + 2)} C{f(xl)},{f(ya - 4.5 * k)} {f(xr)},{f(ya - 4.5 * k)} '
                     f'{f(xr)},{f(ya + 2)} '
                     f'M{f(xl)},{f(yb - 1)} L{f(cx)},{f(yb + gap)} L{f(xr)},{f(yb - 1)}" '
                     f'{doc.line_paint(st.ink, max(.6, st.line * 1.2))}/>')
            for x in (xl, xr):
                body += (f'<rect x="{f(x - pw * .42)}" y="{f(ya)}" width="{f(pw * .84)}" height="{f(yb - ya)}" '
                         f'rx="{f(pw * .4)}" {paint}/>')
        elif kind != "linker":
            body += (f'<rect x="{f(cx - pw / 2)}" y="{f(ya)}" width="{f(pw)}" height="{f(yb - ya)}" '
                     f'rx="{f(min(pw * .32, (yb - ya) / 2))}" {paint}/>')
        w_here = colw if p.get("shape") == "pair" else (pw if kind != "linker" else 2)
        if name:
            lx, ly = ctx.at(f"lbl-{p['id']}", cx + w_here / 2 + 4, (ya + yb) / 2)
            body += doc.text(lx, ly, name, anchor="start", size=ns, eid=f"lbl-{p['id']}",
                             cls="sc-label sc-movable")
        out.append(f'<g id="{esc(p["id"])}" class="sc-el sc-part" data-kind="part" data-type="{kind}" '
                   f'data-label="{esc(name)}">{body}</g>')
        doc.box(p["id"], cx - w_here / 2, ya, w_here, yb - ya, kind="part", label=name)
    xr_end = cx + colw / 2 + 4 + lab_w + 3
    xl_end = cx - colw / 2 - (4 + tick + 1 if regs else 7 * k)
    lines = None
    if mem.get("at") in tops:                                    # the membrane: two dashed lines across the chain
        lines = (tops[mem["at"]][0] - gap * .5, tops[mem["at"]][1] + gap * .5)
    elif between and between[0] in tops and between[1] in tops:
        lines = (tops[between[0]][1] + gap * .5, tops[between[1]][0] - gap * .5)
    if lines:
        mid_ = f"{t['id']}-membrane"
        body = "".join(f'<path d="M{f(xl_end)},{f(v)} L{f(xr_end)},{f(v)}" '
                       f'{doc.line_paint(st.ink, max(.5, st.line), st.dash or "2 1.5")}/>' for v in lines)
        ml = ctx.label(mid_, mem.get("label") or "")
        mcol = st.ink if _journal(st) else st.muted
        if ml and xr_end + 3 + measure(ml, rs) <= x1 + 4:        # beside the lines; else between them, if open
            body += doc.text(xr_end + 3, (lines[0] + lines[1]) / 2, ml, size=rs, anchor="start", color=mcol,
                             eid=f"lbl-{mid_}")
        elif ml and between and lines[1] - lines[0] >= rs * 1.1:
            body += doc.text(xr_end, (lines[0] + lines[1]) / 2, ml, size=rs, anchor="end", color=mcol,
                             eid=f"lbl-{mid_}")
        out.append(f'<g id="{esc(mid_)}" class="sc-el sc-membrane" data-kind="membrane" '
                   f'data-label="{esc(ml)}">{body}</g>')
        doc.box(mid_, xl_end, lines[0], xr_end - xl_end, lines[1] - lines[0], kind="membrane", label=ml)
    bx = cx - colw / 2 - 4
    for r in regs:
        if r["from"] not in tops:
            continue
        ya, yb = tops[r["from"]][0] + 1, tops.get(r.get("to"), tops[r["from"]])[1] - 1
        lbl = ctx.label(r["id"], r["label"])
        body = (f'<path d="M{f(bx)},{f(ya)} L{f(bx - tick)},{f(ya)} L{f(bx - tick)},{f(yb)} L{f(bx)},{f(yb)}" '
                f'{doc.line_paint(st.ink if _journal(st) else st.muted, max(.5, st.line * .8))}/>')
        if turned:
            body += _rtext(doc, bx - tick - 2 - rs * .5, (ya + yb) / 2, lbl, -90, rs, st.ink, "middle",
                           eid=f"lbl-{r['id']}")
        else:
            body += doc.text(bx - tick - 3, (ya + yb) / 2, lbl, size=rs, anchor="end", color=st.ink,
                             eid=f"lbl-{r['id']}")
        out.append(f'<g id="{esc(r["id"])}" class="sc-el sc-region" data-kind="region" data-side="left" '
                   f'data-label="{esc(lbl)}">{body}</g>')
        doc.box(r["id"], bx - tick, ya, tick, yb - ya, kind="region", label=lbl)
    h = bottom + 2 - y
    ctx.geo[t["id"]] = {"top": y, "bot": y + h, "y1": y + h, "xa": xl_end, "xb": xr_end, "parts": {}}
    return "".join(out), h, y + h / 2


# ------------------------------------------------------------------ gene
def _gene(ctx, t, x0, x1, y, k, shared=None):
    doc, st = ctx.doc, ctx.st
    jn = _journal(st)
    L = shared or t["length"] or 1
    end = t["length"] or L
    pad = 4
    sx = lambda v: x0 + pad + (x1 - x0 - 2 * pad) * v / L
    eh = 13 * k * (t.get("height") or 1)
    sites = _sites_of(t)
    regs = t.get("regions") or []
    it_a, it_b = _site_items(ctx, sites, sx, "above"), _site_items(ctx, sites, sx, "below")
    rev = t.get("strand") == "-"
    tss_on = t.get("tss", True)
    tss = sx(0) if not rev else sx(end)
    d = -1 if rev else 1
    tss_h = 9 * k if tss_on else 0
    tss_box = [(min(tss, tss + d * 13 * k) - 2, max(tss, tss + d * 13 * k) + 2)] if tss_on else []
    lo, hi = x0, x1
    ca = max(_measure(doc, _callouts, ctx, it_a, 0, "above", k, lo, hi, tss_h + 2 if it_a else 0, tss_box), tss_h + 2)
    ra = _measure(doc, _regions, ctx, _side(regs, "above", "below"), sx_span(sx), 0, False, k, 0)
    ru_a = _ruler_h(ctx, t, "above", k)
    mid = y + ru_a + ra + ca + eh / 2 + 2
    top, bot = mid - eh / 2, mid + eh / 2
    out = [f'<path d="M{f(sx(0))},{f(mid)} L{f(sx(end))},{f(mid)}" {doc.line_paint(st.ink, max(.6, st.line * .9))}/>']
    exs = t.get("exons", [])
    ecol = ctx.color(f"{t['id']}-exons", t.get("color"), "accent_2")
    numbered = t.get("numbered")
    butted = _butted(ctx, t)
    coding_i = 0
    under = False
    for i, e in enumerate(exs):
        h = eh if e["kind"] == "coding" else eh * .55
        a, b = sx(e["start"]), sx(e["end"])
        eid = e.get("id") or f"{t['id']}-exon{i + 1}"
        col = ctx.color(eid, e.get("color"), "accent_2") if e.get("color") else ecol
        dash = st.dash if e.get("style") == "deleted" else None
        if butted and jn:
            rect, fill = _seg(doc, a, mid - h / 2, b - a, h, col, dash=dash, pale=.85 if dash else 0,
                              outline=_outline(ctx, t))
        else:
            rect, fill = _box(doc, a, mid - h / 2, b - a, h, col, r=0 if butted else min(1.0, h / 5), dash=dash,
                              pale=.85 if dash else 0, outline=_outline(ctx, t))
        body = rect
        if e["kind"] == "coding":
            coding_i += 1
        lbl = e.get("label") or (str(coding_i) if numbered and e["kind"] == "coding" else "")
        if lbl:
            if measure(lbl, st.small_size, not jn) < b - a - 2:
                body += doc.text((a + b) / 2, mid, lbl, size=st.small_size, weight=_name_weight(st),
                                 color=_on(fill, st))
            else:
                under = True
                body += doc.text((a + b) / 2, mid + h / 2 + 1, lbl, size=st.small_size - .5,
                                 color=st.ink if jn else st.muted, baseline="top")
        out.append(f'<g id="{esc(eid)}" class="sc-el sc-exon" data-kind="exon" data-label="{esc(lbl)}">{body}</g>')
        doc.box(eid, a, mid - h / 2, b - a, h, kind="exon", label=lbl)
    for s in sites:                                   # a deleted span: a dashed gap in the map
        if s["kind"] == "deletion" and s.get("end") is not None and not ctx.hidden(s["id"]):
            out.append(_gap(doc, sx(s["at"]), sx(s["end"]), mid, eh))
    out.append(_on_line(ctx, sites, sx, mid, k))
    out.append(_callouts(ctx, it_a, top, "above", k, lo, hi, tss_h + 2 if it_a else 0, tss_box)[0])
    if tss_on:                                        # the TSS: a bent arrow up from the start of the gene
        out.append(f'<path d="M{f(tss)},{f(top - .5)} L{f(tss)},{f(top - tss_h)} '
                   f'L{f(tss + d * 9 * k)},{f(top - tss_h)}" {doc.line_paint(st.ink, max(.7, st.line * 1.1))} '
                   f'marker-end="{doc.marker("arrow", st.ink)}"/>')
    out.append(_regions(ctx, _side(regs, "above", "below"), sx_span(sx), top - ca - 1, False, k, top)[0])
    out.append(_ruler(ctx, t, sx, 0, end, top - ca - ra - 3, k)[0] if ru_a else "")
    band = st.small_size * 1.3 if under or any(s["kind"] in ("loxp", "frt") for s in sites) else 0
    svg_b, cb = _callouts(ctx, it_b, bot, "below", k, lo, hi, band, [(-1e9, 1e9)] if band else ())
    out.append(svg_b)
    yb = bot + max(cb, band)
    reg_svg, rh = _regions(ctx, _side(regs, "below", "below"), sx_span(sx), yb + 2, True, k, bot)
    out.append(reg_svg)
    yb += rh
    ru = t.get("ruler")
    if ru and ru.get("side") != "above":
        svg, rh2 = _ruler(ctx, t, sx, 0, end, yb + 4 * k, k)
        out.append(svg)
        yb += 4 * k + rh2 - 4
    elif t.get("scale_bar", True) and not ru:
        out.append(_scale_bar(ctx, L, t.get("unit", "bp"), x0 + pad, x1 - pad, yb + 6 * k))
        yb += 6 * k + st.small_size * 1.6
    ctx.geo[t["id"]] = {"top": top, "bot": bot, "y1": yb + 2 if yb > bot + 1 else bot, "xa": sx(0), "xb": sx(end),
                        "sx": sx}
    return "".join(out), yb + 2 - y, mid


def sx_span(sx):
    """A region's x-extent from its start and end on a numeric scale."""
    return lambda r: (sx(r["start"]), sx(r["end"])) if r.get("start") is not None and r.get("end") is not None else None


# ------------------------------------------------------------------ protein, genome
SIGNAL = re.compile(r"^(sp|ss|signal( peptide| sequence)?|leader)$", re.I)


def _protein(ctx, t, x0, x1, y, k, shared=None):
    """A chain as a bar of segments on a residue (protein) or nucleotide (genome) scale."""
    doc, st = ctx.doc, ctx.st
    n_txt = len(doc.texts)
    jn = _journal(st)
    butted = _butted(ctx, t)
    compact = bool(t.get("compact"))
    fs = st.small_size + .5
    small = st.small_size - (0 if jn else .5)
    v0 = 0 if t["type"] == "genome" else 1
    end = t["length"] or 1
    L = shared or end
    termini = bool(t.get("termini")) and not compact
    stub = 2.6 * k if termini and t.get("termini") == "stub" else 0     # a short heavy line from the letter to the bar
    tail = "" if compact else ctx.label(f"{t['id']}-tail", t.get("tail") or "")
    pl = 4 + (measure("N", fs) + 3 + stub if termini else 0)
    pr = 4 + (measure("C", fs) + 3 + stub if termini else 0) + \
        (getattr(ctx, "pad_r", {}).get(t["type"], 0) if shared else measure(tail, fs) + 3 if tail else 0)
    doms = sorted([d for d in t.get("domains", []) if not ctx.hidden(d["id"])], key=lambda d: d["start"])
    # not to scale: where the domains carry a relative width ("w"), the bar is divided by those, and a position
    # between two boundaries is set in proportion between them (what has no width keeps the mean scale)
    knots = None
    if any(d.get("w") for d in doms) and not shared:
        given = [(d["end"] - d["start"], d["w"]) for d in doms if d.get("w")]
        per = sum(w_ for _, w_ in given) / max(sum(n_ for n_, _ in given), 1e-9)
        knots, cur, acc = [(v0, 0.0)], v0, 0.0
        for d in doms:
            a_ = max(cur, d["start"])
            if a_ > cur:
                acc += (a_ - cur) * per
                knots.append((a_, acc))
            if d["end"] > a_:
                acc += d.get("w") or (d["end"] - a_) * per
                cur = d["end"]
                knots.append((cur, acc))
        if end > cur:
            knots.append((end, acc + (end - cur) * per))

    def sx(v):
        if knots:
            v = min(max(v, knots[0][0]), knots[-1][0])
            for (va, wa), (vb, wb) in zip(knots, knots[1:]):
                if v <= vb:
                    u = wa + (wb - wa) * (v - va) / max(vb - va, 1e-9)
                    return x0 + pl + (x1 - x0 - pl - pr) * u / max(knots[-1][1], 1e-9)
        return x0 + pl + (x1 - x0 - pl - pr) * (v - v0) / max(L - v0, 1)

    def nstr(v):
        """A boundary number as it is printed ("thousands": 1,368)."""
        return f"{int(v):,}".replace(",", t["thousands"]) if t.get("thousands") else str(v)

    dh = (8 if compact else 14) * k * (t.get("height") or 1)
    ext = [[sx(d["start"]), sx(d["end"])] for d in doms]
    stag = dh if t.get("stagger") and len(doms) > 1 else 0          # every second segment a level lower
    if butted and not stag:                           # neighbours share an edge: no slivers, no overlaps
        for a, b in zip(ext, ext[1:]):
            if b[0] < a[1]:
                b[0] = min(a[1], b[1] - .8)
            elif b[0] - a[1] < 2.2:
                a[1] = b[0] = (a[1] + b[0]) / 2
    bold = _name_weight(st) == "bold"
    # a segment a little too narrow for its one- or two-letter name is widened to hold it at the smallest size
    # (as the journals draw such a segment: not to scale), the room taken from wide neighbours or from the chain
    for i, (d, e) in enumerate(zip(doms, ext)):
        lbl_ = ctx.label(d["id"], d["label"]).strip()
        if compact or not 0 < len(lbl_) <= 2 or t.get("names") in ("above", "below"):
            continue
        need = measure(lbl_, _floor(fs), bold) + 1.8
        lack = need - (e[1] - e[0])
        if not 0 < lack <= need * .7:
            continue
        for side_, j in ((0, i - 1), (1, i + 1)):
            nb_ = ext[j] if 0 <= j < len(ext) else None
            if side_ == 0:
                free = e[0] - (nb_[1] if nb_ else sx(v0))
            else:
                free = (nb_[0] if nb_ else sx(end)) - e[1]
            take = lack / 2 if side_ == 0 else need - (e[1] - e[0])
            if nb_ and free < .1 and nb_[1] - nb_[0] > need * 3 and butted:     # a wide neighbour gives way
                nb_[1 - side_] += -take if side_ == 0 else take
            else:
                take = min(take, max(0, free - (0 if butted else 1)))
            e[side_] += -take if side_ == 0 else take
    sites = _sites_of(t)
    regs = t.get("regions") or []
    it_a = [] if compact else _site_items(ctx, sites, sx, "above")
    it_b = [] if compact else _site_items(ctx, sites, sx, "below")
    # boundary numbers over the bar when nothing else is there. Where they would touch they are turned (reading
    # upward, as the journals set them on a narrow map) so that none is dropped; "number_angle" 0 keeps them
    # level and drops those that touch (the ends always stay)
    npos = t.get("numbers", True)
    if compact or npos is False:
        npos = None
    elif npos not in ("above", "below"):
        npos = "above" if butted and not it_a else "below"
    nums, nxs, rot = [], [], t.get("number_angle")
    nlev, lost = [], []                               # the line each level number stands on; numbers left out
    ncx = {}                                          # level numbers moved a little apart: where each is centred
    if npos:
        cand = sorted({v0, int(end)} | {int(v) for d in doms for v in (d["start"], d["end"])})
        if t.get("number_ends"):         # only the two ends, each set from its end of the bar inward
            cand, rot = [v0, int(end)], 0
        pair_of = {}                     # "both": where two segments meet, the last residue of one and the first
        if t.get("number_pairs"):        # of the next, set as a close pair (a shared number n reads n-1 | n)
            for da, db in zip(doms, doms[1:]):
                e_, s_ = int(da["end"]), int(db["start"])
                if s_ == e_ and e_ - 1 > int(da["start"]):
                    pair_of[e_ - 1] = e_
                elif s_ == e_ + 1:
                    pair_of[e_] = s_
            cand = sorted(set(cand) | set(pair_of))
            if rot is None:
                rot = 90
        if t.get("number_ends"):
            pair_of = {}
        if len(cand) > 2 and v0 not in {int(d["start"]) for d in doms} and \
                sx(cand[1]) - sx(v0) < measure(nstr(v0), small) + measure(nstr(cand[1]), small) / 2 + 2.5:
            cand = cand[1:]              # the chain's first residue gives way to a boundary right beside it
        last_r = -1e9
        for v in cand:
            w = measure(nstr(v), small)
            x = sx(v)
            if x - w / 2 < last_r + 2.5 and v not in (cand[0], int(end)):
                continue
            if v == int(end) and nums and sx(nums[-1]) + measure(nstr(nums[-1]), small) / 2 + 2.5 > x - w:
                if nums[-1] != cand[0]:
                    nums.pop()
            nums.append(v)
            last_r = x + w / 2
        if rot == 0 and len(nums) < len(cand):
            # asked level and one line does not hold them: two lines, then smaller type on two lines; what even
            # that cannot hold is left out and named in the track's note, never dropped in silence
            sizes_ = [small] + [s_ for s_ in (small - .5, small - 1, small - 1.5) if s_ >= _floor(small) - .01]
            one = _s7_one_line(cand, sx, nstr, sizes_[:3], int(end))
            if one:                      # they hold on one line, a little apart or a little smaller: none lifted
                small, ncx = one
                nums, nlev = list(cand), [0] * len(cand)
            for sz in () if one else sizes_:
                lv = _num_levels(cand, sx, sz, int(end))
                if lv:
                    nums, nlev, small = list(cand), lv, sz
                    break
            else:
                small = sizes_[-1] if not one else small
            if not one and len(nums) < len(cand):
                lv = _num_levels(cand, sx, small, int(end), drop=True)
                nums = [v for v, l_ in zip(cand, lv) if l_ is not None]
                nlev = [l_ for l_ in lv if l_ is not None]
                gone = [v for v, l_ in zip(cand, lv) if l_ is None]
                ctx.said.setdefault(t["id"], []).append(
                    "number_angle 0: no room for the boundary number" + ("s " if len(gone) > 1 else " ")
                    + ", ".join(str(v) for v in gone) + ", not drawn (number_angle 90 keeps every number)")
        if rot is None:
            rot = 90 if len(nums) < len(cand) else 0
        if rot:
            pitch = small * (.92 if rot == 90 else 1.15)
            starts = {int(d["start"]) for d in doms} | {int(d["end"]) for d in doms} | set(pair_of)
            nums = [v for v in cand if v in starts or v == int(end) or
                    (v == v0 and all(abs(sx(o) - sx(v)) >= pitch for o in cand if o != v))]
            while len(nums) > 2 and len(nums) * pitch > sx(end) - sx(v0) + pitch:    # more than the bar holds
                gaps = [(sx(nums[i + 1]) - sx(nums[i - 1]), i) for i in range(1, len(nums) - 1)]
                lost.append(nums.pop(min(gaps)[1]))
            if lost and pair_of:
                doc.tight = "the map"    # enlarged type left the number pairs no room: render steps the scale down
            if lost:
                ctx.said.setdefault(t["id"], []).append(
                    "no room for the boundary number" + ("s " if len(lost) > 1 else " ")
                    + ", ".join(str(v) for v in sorted(lost)) + ": not drawn")
            nxs = _spread([sx(v) for v in nums], [pitch] * len(nums), 0, sx(v0) - pitch / 2, sx(end) + pitch / 2)
            if pair_of and rot == 90:    # a pair stands as two close lines on its boundary, clear of the next pair
                grp = []
                for v in nums:
                    if grp and pair_of.get(grp[-1][-1]) == v:
                        grp[-1].append(v)
                    else:
                        grp.append([v])
                air = small * .3
                if sum(len(g_) for g_ in grp) * pitch + air * (len(grp) - 1) <= sx(end) - sx(v0) + 2 * pitch:
                    mids = [sum(sx(v) for v in g_) / len(g_) if len(g_) == 1 else
                            (sx(g_[0]) + sx(g_[1])) / 2 for g_ in grp]
                    gx_ = _spread(mids, [pitch * len(g_) for g_ in grp], air, sx(v0) - pitch, sx(end) + pitch)
                    nxs = [c_ + (j - (len(g_) - 1) / 2) * pitch for g_, c_ in zip(grp, gx_) for j in range(len(g_))]
    wmax = max([measure(nstr(v), small) for v in nums] + [0])
    nlev = nlev if nlev and not rot else [0] * len(nums)
    num_h = 0 if not nums else small * 1.2 * (max(nlev) + 1) + 2 if not rot else \
        wmax * (1 if rot == 90 else .72) + small * .4 + 2.5
    nbox = []
    for i, v in enumerate(nums):
        w = measure(nstr(v), small)
        if rot == 90:
            nbox.append((nxs[i] - small * .5, nxs[i] + small * .5))
        elif rot:
            nbox.append((nxs[i] - small * .4, nxs[i] + w * .72) if npos == "above" else
                        (nxs[i] - w * .72, nxs[i] + small * .4))
        elif v in ncx:
            nbox.append((ncx[v] - w / 2, ncx[v] + w / 2))
        else:
            nbox.append((sx(v), sx(v) + w) if v == nums[0] else (sx(v) - w, sx(v)) if v == int(end) else
                        (sx(v) - w / 2, sx(v) + w / 2))
    sk_a, sk_b = (num_h if npos == "above" else 0), (num_h if npos == "below" else 0)
    # a name that does not fit its segment is set smaller (down to the smallest type), then named outside on a
    # leader: on the side the numbers are not, when nothing else is there; else beyond the numbers
    sizes = []
    outside = it_a if npos == "below" and not it_a and t.get("names") != "below" else it_b
    if t.get("names") == "above" or (t.get("names_outside") == "above" and t.get("names") != "below"):
        outside = it_a
    elif t.get("names_outside") == "below":
        outside = it_b
    for d, (xa, xb) in zip(doms, ext):
        lbl = ctx.label(d["id"], d["label"])
        seg_h = dh * (.55 if d.get("kind") == "linker" else .76 if d.get("style") == "hatched" else 1) * \
            (d.get("h") or 1)
        out_ = d.get("label_side") in ("above", "below")             # a name asked outside its segment
        size = None if compact or not lbl or out_ or t.get("names") in ("above", "below") else \
            _fit_in(lbl, xb - xa, seg_h, fs, bold, pad=3 if butted else 5)
        if size is None and lbl and t.get("names_inside") and not compact and not out_:
            s_, lo = fs, max(MIN_FS * .88, fs * .6)      # kept in its segment: smaller still, and up to its edges
            while s_ >= lo - .01 and measure(lbl, s_, bold) > xb - xa - .2:
                s_ -= .25
            size = (s_, False) if s_ >= lo - .01 else None
        sizes.append(size)
        if lbl and size is None and not compact:
            (it_a if d.get("label_side") == "above" else it_b if out_ else outside).append(
                {"s": {"id": d["id"], "kind": "domain-label", "label": lbl, "straight": out_, "hw": (xb - xa) / 2},
                 "xa": (xa + xb) / 2, "xb": (xa + xb) / 2})
    # a segment may be taller than the bar or shifted ("h", "dy"): what stands out over and under the bar
    over_ = max([((d.get("h") or 1) / 2 - (d.get("dy") or 0) - .5) * dh for d in doms] + [0])
    under_ = max([((d.get("h") or 1) / 2 + (d.get("dy") or 0) - .5) * dh for d in doms] + [0])
    site_kw = {"bar": dh, "outline": _outline(ctx, t), "size": t.get("site_size"),
               "straight": t.get("site_labels") == "straight"}
    lo, hi = x0, x1
    if over_ and not sk_a:
        sk_a, nbox_a = over_, [(xa - 1, xb + 1) for d, (xa, xb) in zip(doms, ext)
                               if (d.get("h") or 1) / 2 - (d.get("dy") or 0) > .5]
    else:
        nbox_a = nbox
    ca = max(_measure(doc, _callouts, ctx, it_a, 0, "above", k, lo, hi, sk_a, nbox_a, **site_kw), sk_a)
    ra = _measure(doc, _regions, ctx, _side(regs, "above", "above"), sx_span(sx), 0, False, k, 0)
    ru_a = _ruler_h(ctx, t, "above", k)
    top = y + ru_a + ra + ca + (1 if ca or ra else 0)
    mid, bot = top + dh / 2, top + dh + stag + under_
    out = []
    # the chain between the segments: a hairline (journals) or a pale bar; rounded only in the spaced manner
    linker = t.get("linker") or ("line" if butted or st.fill == "none" else "bar")
    if stag:
        pass                             # overlapping pieces on two levels: no chain line through them
    elif butted and linker == "line":
        out.append(f'<path class="sc-chain" d="M{f(sx(v0))},{f(mid)} L{f(sx(end))},{f(mid)}" '
                   f'{doc.line_paint(st.ink, max(.5, st.line))}/>')
    else:
        bar_h = dh * .34
        nc = S.mix(st.color("neutral"), st.bg, .5) if st.fill != "none" else st.bg
        ne = st.ink if st.fill == "none" else (nc if jn else S.darker(st.color("neutral"), .15))
        out.append(f'<rect class="sc-chain" x="{f(sx(v0))}" y="{f(mid - bar_h / 2)}" width="{f(sx(end) - sx(v0))}" '
                   f'height="{f(bar_h)}" rx="{f(0 if butted else bar_h / 2)}" fill="{nc}" stroke="{ne}" '
                   f'stroke-width="{f(max(.3, st.stroke * .6))}"/>')
    mid0 = mid
    for i, (d, (xa, xb), size) in enumerate(zip(doms, ext, sizes)):
        mid = mid0 + (stag if i % 2 else 0) + (d.get("dy") or 0) * dh
        col = ctx.color(d["id"], d.get("color"), DOMAIN_ROLES[i % len(DOMAIN_ROLES)])
        lbl = ctx.label(d["id"], d["label"])
        kind = d.get("kind") or ("signal" if SIGNAL.match(lbl.strip()) else "")
        pale = 0
        hh = dh
        if kind in ("signal", "linker") and not d.get("color") and not ctx.o(d["id"]).get("color"):
            col, pale = st.color("neutral"), .55 if kind == "signal" else .7     # a pale grey segment
        if kind == "linker":
            hh = dh * .55
        hh *= d.get("h") or 1
        if d.get("style") == "hatched":
            pid = f"hatch-{col.lstrip('#')}"
            if pid not in doc.defs:
                doc.defs[pid] = (f'<pattern id="{pid}" width="3" height="3" patternUnits="userSpaceOnUse" '
                                 f'patternTransform="rotate(45)"><rect width="3" height="3" fill="{S.mix(col, st.bg, .72)}"/>'
                                 f'<path d="M0,0 L0,3" stroke="{S.mix(col, st.bg, .25)}" stroke-width=".9"/></pattern>')
            body = (f'<rect x="{f(xa)}" y="{f(mid - dh * .38)}" width="{f(xb - xa)}" height="{f(dh * .76)}" '
                    f'fill="url(#{pid})" stroke="{S.darker(col, .2)}" stroke-width="{f(max(.4, st.stroke * .7))}"/>')
            fill = S.mix(col, st.bg, .82)
        elif butted:
            body, fill = _seg(doc, xa, mid - hh / 2, xb - xa, hh, col, pale=pale, outline=_outline(ctx, t))
        else:
            body, fill = _box(doc, xa, mid - hh / 2, xb - xa, hh, col, r=min(2.2 * k, dh / 4), pale=pale,
                              outline=_outline(ctx, t))
        if lbl and size:
            hatched = d.get("style") == "hatched"
            tcol = (st.ink if hatched else _on(fill, st)) if st.fill != "none" else st.ink
            glow = None                  # "name_color": every name dark with a pale glow, or one colour
            if t.get("name_color") and st.fill != "none" and not hatched:
                tcol = "#FFFFFF" if t["name_color"] == "white" else st.ink
                glow = "#FFFFFF" if t["name_color"] == "halo" else None
            if size[1]:                  # too narrow for the name set level: it reads upward inside the segment
                body += _rtext(doc, (xa + xb) / 2, mid, lbl, -90, size[0], tcol, "middle", cls="sc-label sc-turned",
                               eid=f"lbl-{d['id']}", weight=_name_weight(st))
            else:
                txt = doc.text((xa + xb) / 2, mid, lbl, size=size[0], weight=_name_weight(st),
                               eid=f"lbl-{d['id']}", color=tcol, halo=fill if hatched else glow)
                if glow:                 # a thin glow, as the journals set it (the halo's default is heavier)
                    txt = txt.replace(f'stroke-width="{f(size[0] * .3)}"', f'stroke-width="{f(size[0] * .2)}"', 1)
                body += txt
        out.append(f'<g id="{esc(d["id"])}" class="sc-el sc-domain" data-kind="domain" data-label="{esc(lbl)}">{body}</g>')
        doc.box(d["id"], xa, mid - hh / 2, xb - xa, hh, kind="domain", label=lbl)
    mid = mid0
    if stag:                             # a site over a lower piece, or under an upper one: its stem reaches it
        for its, lv_, ya_, yb_ in ((it_a, 1, top, top + stag), (it_b, 0, top + dh, bot)):
            for it in its:
                xm = (it["xa"] + it["xb"]) / 2
                on = [j % 2 for j, (xa, xb) in enumerate(ext) if xa - .5 <= xm <= xb + .5]
                if on and all(l_ == lv_ for l_ in on) and it["s"].get("kind") != "domain-label":
                    out.append(f'<path class="sc-site-reach" d="M{f(xm)},{f(ya_)} L{f(xm)},{f(yb_)}" '
                               f'{doc.line_paint(st.ink if jn else st.muted, max(.4, st.line * .7))}/>')
    for s in sites:                                   # a deleted span: a dashed gap in the bar
        if s["kind"] == "deletion" and s.get("end") is not None and not ctx.hidden(s["id"]) and not compact:
            out.append(_gap(doc, sx(s["at"]), sx(s["end"]), mid, dh))
    ncol = st.ink if jn else st.muted
    if t.get("numbers_color"):
        nc_ = str(t["numbers_color"]).lower()
        ncol = st.ink if nc_ in ("ink", "black", "text", "dark") else st.muted if nc_ in ("muted", "grey", "gray") \
            else S.resolve_color(t["numbers_color"], st)
    for i, v in enumerate(nums):
        if rot:
            out.append(_rtext(doc, nxs[i], top - 1.5 if npos == "above" else bot + 1.5, nstr(v), -rot, small, ncol,
                              "start" if npos == "above" else "end", cls="sc-label sc-num"))
            continue
        anchor = "start" if v == nums[0] else ("end" if v == int(end) else "middle")
        off = 1.5 + small * .5 + nlev[i] * small * 1.2
        ny = top - off if npos == "above" else bot + off
        if nlev[i] and not any(a - .8 <= sx(v) <= b + .8 for j, (a, b) in enumerate(nbox) if not nlev[j]):
            y_a, y_b = (top - .5, ny + small * .55) if npos == "above" else (bot + .5, ny - small * .55)
            out.append(f'<path class="sc-num-lead" d="M{f(sx(v))},{f(y_a)} L{f(sx(v))},{f(y_b)}" '
                       f'{doc.line_paint(ncol, max(.3, st.line * .5))}/>')
        if v in ncx:
            anchor = "middle"
        out.append(doc.text(ncx.get(v, sx(v)), ny, nstr(v), size=small, color=ncol, anchor=anchor,
                            cls="sc-label sc-num"))
    if termini:
        out.append(doc.text(sx(v0) - 3 - stub, mid, "N", size=fs, anchor="end", eid=f"lbl-{t['id']}-n"))
        out.append(doc.text(sx(end) + 3 + stub, mid, "C", size=fs, anchor="start", eid=f"lbl-{t['id']}-c"))
        if stub:
            out.append(f'<path class="sc-termini" d="M{f(sx(v0) - stub - 1)},{f(mid)} L{f(sx(v0))},{f(mid)} '
                       f'M{f(sx(end))},{f(mid)} L{f(sx(end) + stub + 1)},{f(mid)}" '
                       f'{doc.line_paint(st.ink, max(1.0, st.line * 2))}/>')
    if tail:                             # pale letters after the end of the bar (a poly(A) tail)
        out.append(doc.text(sx(end) + 2.5 + (measure("C", fs) + 3 + stub if termini else 0), mid, tail, size=fs,
                            anchor="start", color=S.mix(st.muted, st.bg, .35), eid=f"lbl-{t['id']}-tail",
                            cls="sc-label sc-tail"))
    out.append(_callouts(ctx, it_a, top, "above", k, lo, hi, sk_a, nbox_a, **site_kw)[0])
    out.append(_regions(ctx, _side(regs, "above", "above"), sx_span(sx), top - ca - 1, False, k, top)[0])
    out.append(_ruler(ctx, t, sx, v0, end, top - ca - ra - 3, k)[0] if ru_a else "")
    svg_b, cb = _callouts(ctx, it_b, bot, "below", k, lo, hi, sk_b, nbox, **site_kw)
    out.append(svg_b)
    yb = bot + max(cb, sk_b)
    svg_r, rb = _regions(ctx, _side(regs, "below", "above"), sx_span(sx), yb + 1, True, k, bot)
    out.append(svg_r)
    yb += rb
    ru = t.get("ruler")
    if ru and ru.get("side") != "above":
        svg, rh = _ruler(ctx, t, sx, v0, end, yb + 4 * k, k)
        out.append(svg)
        yb += 4 * k + rh - 4
    ctx.geo[t["id"]] = {"top": top, "bot": bot, "y1": yb if yb > bot + 1 else bot, "xa": sx(v0), "xb": sx(end),
                        "sx": sx, "y0": top - ca - ra - ru_a if not ra and not ru_a else top}
    # what stands over the bar, and where it starts: a track name set over the track may share that band
    over = [tx_[1] for tx_ in doc.texts[n_txt:] if tx_[2] < top - 1] + [it["xa"] - 5 for it in it_a] + \
        [sx(r["start"]) - 2 for r in _side(regs, "above", "above") if not ctx.hidden(r["id"])] + \
        ([x0] if ru_a else [])
    if getattr(ctx, "band", None) is not None:
        ctx.band[t["id"]] = (min(over) if over else x1, top - y)
    return "".join(out), yb + 1 - y, mid


# ------------------------------------------------------------------ drawing: one element with its name
def _drawing(ctx, t, x0, x1, y, k, _shared=None):
    """A drawn element (an RNA fold, a duplex) as a track: under the region it enlarges when it is a zoom,
    else at the left; its name beside it."""
    doc, st = ctx.doc, ctx.st
    g = G.find(t.get("glyph") or "stem_loop") or G.find("stem_loop")
    sc = ctx.scale(t["id"]) * k * 1.6 * (t.get("size") or 1)
    w, h = g.w * sc, g.h * sc
    lbl = ctx.label(t["id"], t["label"])
    lw = measure(lbl, st.font_size) + 6 if lbl else 0
    under = lw + w > x1 - x0                     # a narrow column: the name goes under the drawing
    if under:
        lw = 0
    z = t.get("zoom_of")
    gs = ctx.geo.get(z["track"]) if z else None
    place = t.get("place") if gs else None       # set to one side of its region, or under it; the name beside it
    if gs:
        a, b = _zoom_span(gs, z)
        cx = b - w / 2 if place == "right" else a + lw + w / 2 if place == "left" else (a + b) / 2 + lw / 2
    else:
        cx = x0 + lw + w / 2 + 4
    cx = min(max(cx, x0 + lw + w / 2), max(x1 - w / 2, x0 + lw + w / 2))
    col = ctx.color(t["id"], t.get("color"), g.role)
    body = G.draw(doc, g.name, cx, y + h / 2, w, h, color=col if t.get("color") or ctx.o(t["id"]).get("color")
                  else None, cls="sc-glyph", params=t.get("pose"))
    hh = h
    if lbl and under:
        from ..svg import wrap
        nl = len(wrap(lbl, x1 - x0, st.font_size))
        tx = min(max(cx, x0 + min(measure(lbl, st.font_size), x1 - x0) / 2),
                 x1 - min(measure(lbl, st.font_size), x1 - x0) / 2)
        lx, ly = ctx.at(f"lbl-{t['id']}", tx, y + h + 2 + st.font_size * .6 * nl)
        body += doc.text(lx, ly, lbl, max_w=x1 - x0, eid=f"lbl-{t['id']}", cls="sc-label sc-movable")
        hh = h + 2 + st.font_size * 1.2 * nl
    elif lbl:
        lx, ly = ctx.at(f"lbl-{t['id']}", cx - w / 2 - 5, y + h / 2)
        body += doc.text(lx, ly, lbl, anchor="end", eid=f"lbl-{t['id']}", cls="sc-label sc-movable")
    # the two lines of a placed drawing open to the name and the drawing together
    ctx.geo[t["id"]] = {"top": y, "bot": y + h, "y1": y + h, "xa": cx - w / 2 - (lw if place else 0),
                        "xb": cx + w / 2}
    return body, hh, y + h / 2


# ------------------------------------------------------------------ residues
def _residues(ctx, t, x0, x1, y, k, _shared=None):
    doc, st = ctx.doc, ctx.st
    seq = t["sequence"]
    size = st.small_size + 1
    cw = size * .62
    block = 10
    bw = cw * block + cw * 1.2
    per_line = max(1, int((x1 - x0) // bw)) * block
    lines = [seq[i:i + per_line] for i in range(0, len(seq), per_line)]
    named = any(h.get("label") for h in t.get("highlights", []))
    lh = size * (3.5 if named else 2.6)
    mono = "Menlo, 'SF Mono', Consolas, 'Courier New', monospace"
    out = []
    start = t.get("start", 1)
    hl = t.get("highlights", [])
    pal = [st.color(r) for r in DOMAIN_ROLES]
    for li, line in enumerate(lines):
        ly = y + size * (2.3 if named else 1.4) + li * lh
        for j in range(len(line)):
            pos = start + li * per_line + j
            x = x0 + (j // block) * bw + (j % block) * cw
            for hi, h in enumerate(hl):
                if h["start"] <= pos <= h["end"]:
                    col = S.resolve_color(h.get("color"), st) if h.get("color") else pal[hi % len(pal)]
                    out.append(f'<rect x="{f(x - .3)}" y="{f(ly - size * .95)}" width="{f(cw + .6)}" height="{f(size * 1.25)}" '
                               f'fill="{S.mix(col, st.bg, .6)}"/>')
                    if pos == h["start"] and h.get("label"):
                        out.append(doc.text(x, ly - size * 1.3, h["label"], size=st.small_size, anchor="start",
                                            color=S.darker(col, .2)))
        for b in range(0, len(line), block):
            x = x0 + (b // block) * bw
            out.append(f'<text x="{f(x)}" y="{f(ly)}" font-family="{mono}" font-size="{f(size)}" fill="{st.ink}" '
                       f'textLength="{f(cw * len(line[b:b + block]))}">{esc(line[b:b + block])}</text>')
            out.append(doc.text(x, ly + size * .95, str(start + li * per_line + b), size=max(5, st.small_size - 1),
                                anchor="start", color=st.muted))
    h = len(lines) * lh + size * .6 - (size * .9 if named else 0)
    return "".join(out), h, y + h / 2


# ------------------------------------------------------------------ round 8: free ground, stacked rows, boxed names
_Q8_BOX = (.42, 1.5)       # a boxed name's frame: room each side (in type sizes) and over and under it (pt)


def _q8_free_ground(blockers, za, zb, xa, xb, bot, lo, hi):
    """Where a zoomed row can stand close under the bar it enlarges: the least sideways step (the row still
    under its region [za, zb], inside [lo, hi]) for which what stands under that bar (blockers: [(x0, x1,
    bottom)]: names, brackets, a ruler) is least in its way. Returns (step, the lowest bottom in its way)."""
    def clear(dx):
        l_, r_ = min(za, xa + dx) - 1.5, max(zb, xb + dx) + 1.5
        return max([b_ for a_, e_, b_ in blockers if e_ > l_ and a_ < r_] + [bot])

    slack = max(0.0, ((xb - xa) - (zb - za)) / 2)
    steps = [0.0]
    for a_, e_, _b in blockers:
        steps += [a_ - 3.2 - xb, e_ + 3.2 - xa]
    steps = [d for d in steps if abs(d) <= slack + .01 and xa + d >= lo - .01 and xb + d <= hi + .01] or [0.0]
    best = min(steps, key=lambda d: (round(clear(d), 1), abs(d)))
    return best, clear(best)


def _q8_stack(lab, near, step):
    """Labels set straight over their sites on more than one line: how far from the bar each line's labels
    start, by what really stands between them and the bar (a two-line name over a one-line name starts right
    beyond that one, not a whole deepest label away). {id(label): distance}; a label with nothing under it
    keeps its line's usual distance."""
    out = {}
    for i_ in sorted(lab, key=lambda v: v["row"]):
        if not i_["row"]:
            out[id(i_)] = near
            continue
        under = [out[id(j_)] + j_["h"] + 2 for j_ in lab if j_["row"] < i_["row"] and id(j_) in out
                 and abs(j_["x"] - i_["x"]) < (j_["w"] + i_["w"]) / 2 + 2]
        out[id(i_)] = max(under) if under else near + i_["row"] * step
    return {k_: v for k_, v in out.items() if v != near}


_Q8_WIDE_H = .85           # a box over a span of the bar: its height in bar heights when none is given
_Q8_NAME_GAP = 9.0         # a track's name after its bar: the room between the bar's end and the name (pt)


def _q8_wide(item, bar, k):
    """True for a box site that covers a span of the bar ("at" and "end"): it is drawn as wide as the span and
    stands on the bar's edge (an element lying over a junction of two segments), not as a small marker."""
    return bool(bar) and item["mk"] == "box" and item["xb"] - item["xa"] > 4.4 * k


def _q8_name_right(ctx, t, lbl, geo, texts, x_end, mid, size, weight, k):
    """A track's name set after the right end of its bar, level with the bar: past the bar's end line and
    past anything the track wrote there (a tail, a C terminus). texts: what the track has written."""
    doc = ctx.doc
    x = (geo["xb"] if geo else x_end) + _Q8_NAME_GAP * k * .55
    if geo:
        for tx_ in texts:                                    # what already stands level with the bar at its end
            if tx_[1] + tx_[3] > geo["xb"] + .5 and tx_[2] < geo["bot"] and tx_[2] + tx_[4] > geo["top"]:
                x = max(x, tx_[1] + tx_[3] + 3)
    cy = (geo["top"] + geo["bot"]) / 2 if geo else mid
    lx, ly = ctx.at(f"lbl-{t['id']}", x, cy)
    return doc.text(lx, ly, lbl, anchor="start", weight=weight, eid=f"lbl-{t['id']}", size=size,
                    italic=t["type"] == "gene", cls="sc-label sc-movable")
