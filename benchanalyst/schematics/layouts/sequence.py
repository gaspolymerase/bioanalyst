"""Gene, protein and construct maps: tracks stacked top to bottom, each with its name in a left column.

    construct  SBOL Visual parts on a DNA baseline, left to right; widths from the glyphs (or to scale in bp);
               labels above, staggered when they would touch; a coding sequence carries its name inside when it fits
    gene       exons as boxes (coding tall, UTR short) on an intron line with strand chevrons; sites as lollipops;
               a scale bar
    protein    the chain as a thin bar from 1 to its length, domains as rounded boxes (hatched for disordered
               regions), sites as lollipops (mutations filled, modifications as badges), 1 and the length at the ends
    residues   the sequence in blocks of ten with positions, highlighted stretches shaded and named
"""

import math

from .. import glyphs as G
from .. import styles as S
from ..svg import esc, f, measure
from .common import MARGIN, Ctx

DOMAIN_ROLES = ("accent_2", "accent", "enzyme", "kinase", "ligand", "tf", "receptor", "mitochondrion", "pathogen")


def layout(doc, spec, W):
    ctx = Ctx(doc, spec)
    st = doc.style
    fs = st.font_size
    tracks = [t for t in spec["tracks"] if not ctx.hidden(t["id"])]
    lab_w = max([measure(ctx.label(t["id"], t["label"]), fs, True) for t in tracks if t.get("label")] + [0])
    lab_w = min(lab_w + 10, W * .22) if lab_w else 0
    x0 = MARGIN + lab_w
    x1 = W - MARGIN - 4
    y = MARGIN + (st.title_size * 2 if spec.get("show_title") and spec.get("title") else 0)
    k = max(.9, min(1.4, W / 480))
    for t in tracks:
        fn = {"construct": _construct, "gene": _gene, "protein": _protein, "residues": _residues}[t["type"]]
        body, h, mid = fn(ctx, t, x0, x1, y, k)
        lbl = ctx.label(t["id"], t["label"])
        if lbl:
            lx, ly = ctx.at(f"lbl-{t['id']}", x0 - 8, mid)
            body = doc.text(lx, ly, lbl, anchor="end", weight="bold", max_w=lab_w - 6, eid=f"lbl-{t['id']}",
                            italic=t["type"] == "gene", cls="sc-label sc-movable") + body
        o = ctx.o(t["id"])
        doc.moved.add(t["id"])
        tr = f' transform="translate({f(o.get("dx", 0))} {f(o.get("dy", 0))})"' if o.get("dx") or o.get("dy") else ""
        doc.add("tracks", f'<g id="{esc(t["id"])}" class="sc-el sc-track" data-kind="track" data-type="{t["type"]}" '
                          f'data-label="{esc(lbl)}"{tr}>{body}</g>')
        doc.box(t["id"], x0, y, x1 - x0, h, kind="track", label=lbl)
        y += h + 10 * k
    doc.h = y - 10 * k + MARGIN


# ------------------------------------------------------------------ helpers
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


def _lollipops(ctx, sites, sx, y_top, k, kind_default="label", above=True):
    """Sites as stems with heads and labels above y_top. Returns (svg, height used)."""
    doc, st = ctx.doc, ctx.st
    fs = st.small_size
    sites = sorted([s for s in sites if not ctx.hidden(s["id"])], key=lambda s: s["at"])
    if not sites:
        return "", 0
    items = [(sx(s["at"]), measure(ctx.label(s["id"], s["label"]), fs) + 2) for s in sites]
    levels = _stagger(items)
    nlev = max(levels) + 1
    stem0 = 9 * k
    step = fs * 1.5
    out = []
    for s, (cx, w), lv in zip(sites, items, levels):
        lbl = ctx.label(s["id"], s["label"])
        h = stem0 + lv * step
        head_y = y_top - h
        col = ctx.color(s["id"], s.get("color"), {"mutation": "accent", "ptm": "accent", "binding": "accent_2",
                                                  "cleavage": "inhibit", "guide": "rna", "primer": "accent_2",
                                                  "snp": "accent", "deletion": "inhibit"}.get(s["kind"], "neutral"))
        parts = [f'<path d="M{f(cx)},{f(y_top)} L{f(cx)},{f(head_y)}" {doc.line_paint(st.muted, max(.4, st.line * .7))}/>']
        r = 2.6 * k
        if s["kind"] == "ptm":
            sym = "phospho"
            low = lbl.lower()
            if "ub" in low or low.startswith("k") and "ub" in low:
                sym = "ubiquitin"
            elif "ac" in low:
                sym = "acetyl"
            elif "me" in low:
                sym = "methyl"
            parts.append(G.draw(doc, sym, cx, head_y - r, r * 2.6, r * 2.6))
            ty = head_y - r * 2.6 - 2
        elif s["kind"] == "cleavage":
            parts.append(G.draw(doc, "scissors", cx, head_y - r, r * 3, r * 2.5))
            ty = head_y - r * 2.6 - 2
        elif s["kind"] == "guide":
            parts.append(f'<path d="M{f(cx - 6 * k)},{f(head_y)} L{f(cx + 4 * k)},{f(head_y)}" '
                         f'{doc.line_paint(col, st.line * 1.8)} marker-end="{doc.marker("arrow", col)}"/>')
            ty = head_y - 4
        elif s["kind"] in ("deletion", "insertion") and s.get("end"):
            a, b = sx(s["at"]), sx(s["end"])
            parts.append(f'<path d="M{f(a)},{f(head_y)} L{f(b)},{f(head_y)}" {doc.line_paint(col, st.line * 2)}/>')
            cx = (a + b) / 2
            ty = head_y - 4
        else:
            parts.append(f'<circle cx="{f(cx)}" cy="{f(head_y - r)}" r="{f(r)}" fill="{col}" '
                         f'stroke="{S.darker(col, .3)}" stroke-width="{f(max(.3, st.stroke * .6))}"/>')
            ty = head_y - r * 2 - 2
        parts.append(doc.text(cx, ty - fs * .45, lbl, size=fs, eid=f"lbl-{s['id']}", cls="sc-label sc-movable",
                              color=st.ink))
        out.append(f'<g id="{esc(s["id"])}" class="sc-el sc-site" data-kind="site" data-type="{s["kind"]}" '
                   f'data-label="{esc(lbl)}">{"".join(parts)}</g>')
        doc.box(s["id"], cx - 4, head_y - 8, 8, h + 8, kind="site", label=lbl)
    return "".join(out), stem0 + (nlev - 1) * step + 3 * k + fs * 1.6 + 6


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
            f'{doc.line_paint(st.ink, st.line * 1.4)}/>'
            + doc.text(x1 - w / 2, y + st.small_size * 1.1, txt, size=st.small_size, color=st.muted) + "</g>")


# ------------------------------------------------------------------ construct
def _construct(ctx, t, x0, x1, y, k):
    doc, st = ctx.doc, ctx.st
    fs = st.font_size
    parts = [p for p in t["parts"] if not ctx.hidden(p["id"])]
    if not parts:
        return "", 20, y + 10
    gh = 24 * k
    widths = []
    for p in parts:
        g = G.find(p["type"])
        w = g.w * k
        lbl = ctx.label(p["id"], p["label"])
        if p["type"] in ("cds", "engineered_region"):
            w = max(42 * k, measure(lbl, fs) + 16)
        widths.append(w)
    if t.get("scale") == "bp" and all(p.get("bp") for p in parts):
        tot = sum(p["bp"] for p in parts)
        avail = x1 - x0 - 8
        widths = [max(w * .6, avail * p["bp"] / tot) for w, p in zip(widths, parts)]
    gap = 3 * k
    total = sum(widths) + gap * (len(parts) - 1)
    avail = x1 - x0 - 8
    if total > avail:
        s_ = avail / total
        widths = [w * s_ for w in widths]
        gap *= s_
        total = avail
    cx = x0 + 4
    # labels above: stagger
    centers = []
    for w in widths:
        centers.append(cx + w / 2)
        cx += w + gap
    above = []
    for p, c, w in zip(parts, centers, widths):
        lbl = ctx.label(p["id"], p["label"])
        inside = p["type"] in ("cds", "engineered_region") and measure(lbl, fs) < w - 12
        above.append(None if inside or not lbl else (c, measure(lbl, fs)))
    lv = _stagger([a for a in above if a])
    nlev = (max(lv) + 1) if lv else 0
    top = y + nlev * fs * 1.3 + (2 if nlev else 0)
    base = top + gh * .70             # the DNA baseline sits at 70% of a part's height
    out = [f'<path d="M{f(x0)},{f(base)} L{f(x0 + 8 + total)},{f(base)}" {doc.line_paint(st.ink, max(.6, st.line))}/>']
    if t.get("circular"):
        out.append(f'<path d="M{f(x0)},{f(base)} C{f(x0 - 8)},{f(base)} {f(x0 - 8)},{f(base + 12)} {f(x0 + 10)},{f(base + 12)} '
                   f'L{f(x0 + total - 2)},{f(base + 12)} C{f(x0 + total + 16)},{f(base + 12)} {f(x0 + total + 16)},{f(base)} '
                   f'{f(x0 + 8 + total)},{f(base)}" {doc.line_paint(st.muted, st.line * .8, "2 2")}/>')
    li = iter(lv)
    for p, c, w, a in zip(parts, centers, widths, above):
        g = G.find(p["type"])
        col = ctx.color(p["id"], p.get("color"), g.role)
        lbl = ctx.label(p["id"], p["label"])
        body = G.draw(doc, p["type"], c, top + gh / 2, w, gh, color=col)
        if p.get("strand") == "-":
            body = f'<g transform="translate({f(2 * c)} 0) scale(-1 1)">{body}</g>'
        if a is None and lbl:
            txt = S.text_on(col, st) if st.fill != "none" else st.ink
            body += doc.text(c - (3 if p.get("strand") != "-" else -3), top + gh * .7, lbl,
                             color=txt, eid=f"lbl-{p['id']}", weight="bold" if st.key == "cell" else None)
        elif a is not None:
            level = next(li)
            ty = top - 3 - level * fs * 1.3 - fs * .2
            lx, ly = ctx.at(f"lbl-{p['id']}", c, ty)
            body += doc.text(lx, ly, lbl, eid=f"lbl-{p['id']}", cls="sc-label sc-movable")
            if level:
                body += (f'<path d="M{f(c)},{f(ty + fs * .5)} L{f(c)},{f(top + 2)}" '
                         f'{doc.line_paint(st.rule, max(.35, st.line * .6))}/>')
        out.append(f'<g id="{esc(p["id"])}" class="sc-el sc-part" data-kind="part" data-glyph="{p["type"]}" '
                   f'data-label="{esc(lbl)}">{body}</g>')
        doc.box(p["id"], c - w / 2, top, w, gh, kind="part", label=lbl, glyph=p["type"])
    h = top + gh + (14 if t.get("circular") else 4) - y
    return "".join(out), h, base


# ------------------------------------------------------------------ gene
def _gene(ctx, t, x0, x1, y, k):
    doc, st = ctx.doc, ctx.st
    L = t["length"] or 1
    pad = 4
    sx = lambda v: x0 + pad + (x1 - x0 - 2 * pad) * v / L  # noqa: E731
    sites_svg, sh = _lollipops(ctx, t.get("sites", []), sx, 0, k)
    eh = 12 * k
    mid = y + sh + eh / 2 + 2
    # re-draw the sites at the right height
    sites_svg, _ = _lollipops(ctx, t.get("sites", []), sx, mid - eh / 2, k)
    col = ctx.color(t["id"], None, "gene")
    out = [f'<path d="M{f(sx(0))},{f(mid)} L{f(sx(L))},{f(mid)}" {doc.line_paint(st.ink, max(.6, st.line))}/>']
    # strand chevrons along the introns
    exs = t.get("exons", [])
    gaps = []
    prev = 0
    for e in exs:
        if e["start"] > prev:
            gaps.append((prev, e["start"]))
        prev = max(prev, e["end"])
    if prev < L:
        gaps.append((prev, L))
    ch = 2.4 * k
    for a, b in gaps:
        n = int((sx(b) - sx(a)) // (14 * k))
        for i in range(n):
            cx = sx(a) + (sx(b) - sx(a)) * (i + .5) / n
            d = 1 if t.get("strand") != "-" else -1
            out.append(f'<path d="M{f(cx - ch * d)},{f(mid - ch)} L{f(cx + ch * d)},{f(mid)} L{f(cx - ch * d)},{f(mid + ch)}" '
                       f'{doc.line_paint(st.muted, max(.4, st.line * .7))}/>')
    ecol = ctx.color(f"{t['id']}-exons", None, "accent_2")
    for i, e in enumerate(exs):
        h = eh if e["kind"] == "coding" else eh * .55
        a, b = sx(e["start"]), sx(e["end"])
        out.append(f'<rect id="{esc(t["id"])}-exon{i + 1}" class="sc-el sc-exon" data-kind="exon" x="{f(a)}" '
                   f'y="{f(mid - h / 2)}" width="{f(max(b - a, 1.2))}" height="{f(h)}" rx="{f(min(1.2, h / 4))}" '
                   f'{doc.paint(ecol, "linear")}/>')
    del col
    out.append(sites_svg)
    out.append(_scale_bar(ctx, L, t.get("unit", "bp"), x0 + pad, x1 - pad, mid + eh / 2 + 7 * k))
    tss = sx(0) if t.get("strand") != "-" else sx(L)
    d = 1 if t.get("strand") != "-" else -1
    out.append(f'<path d="M{f(tss)},{f(mid - eh / 2 - 1)} L{f(tss)},{f(mid - eh / 2 - 7 * k)} L{f(tss + d * 9 * k)},{f(mid - eh / 2 - 7 * k)}" '
               f'{doc.line_paint(st.ink, st.line)} marker-end="{doc.marker("arrow", st.ink)}"/>')
    h = (mid + eh / 2 + 7 * k + st.small_size * 2) - y
    return "".join(out), h, mid


# ------------------------------------------------------------------ protein
def _protein(ctx, t, x0, x1, y, k):
    doc, st = ctx.doc, ctx.st
    fs = st.font_size
    L = t["length"] or 1
    pad = 4
    sx = lambda v: x0 + pad + (x1 - x0 - 2 * pad) * (v - 1) / max(L - 1, 1)  # noqa: E731
    dh = 13 * k
    doms = [d for d in t.get("domains", []) if not ctx.hidden(d["id"])]
    above = []
    for d in doms:
        lbl = ctx.label(d["id"], d["label"])
        w = sx(d["end"]) - sx(d["start"])
        above.append(None if measure(lbl, st.small_size + .5) < w - 4 else (sx((d["start"] + d["end"]) / 2), measure(lbl, st.small_size)))
    _, sh = _lollipops(ctx, t.get("sites", []), sx, 0, k)
    mid = y + max(sh, 4) + dh / 2 + 2
    sites_svg, _ = _lollipops(ctx, t.get("sites", []), sx, mid - dh / 2, k)
    out = [f'<rect x="{f(sx(1))}" y="{f(mid - 2.2 * k)}" width="{f(sx(L) - sx(1))}" height="{f(4.4 * k)}" '
           f'rx="{f(2.2 * k)}" fill="{S.mix(st.color("neutral"), st.bg, .45) if st.fill != "none" else st.bg}" '
           f'stroke="{S.darker(st.color("neutral"), .25) if st.fill != "none" else st.ink}" stroke-width="{f(max(.3, st.stroke * .7))}"/>']
    below_items = [a for a in above if a]
    lv = iter(_stagger(below_items))
    for i, (d, a) in enumerate(zip(doms, above)):
        col = ctx.color(d["id"], d.get("color"), DOMAIN_ROLES[i % len(DOMAIN_ROLES)])
        xa, xb = sx(d["start"]), sx(d["end"])
        lbl = ctx.label(d["id"], d["label"])
        if d.get("style") == "hatched":
            pid = f"hatch-{col.lstrip('#')}"
            if pid not in doc.defs:
                doc.defs[pid] = (f'<pattern id="{pid}" width="3" height="3" patternUnits="userSpaceOnUse" '
                                 f'patternTransform="rotate(45)"><rect width="3" height="3" fill="{S.mix(col, st.bg, .7)}"/>'
                                 f'<path d="M0,0 L0,3" stroke="{col}" stroke-width="1"/></pattern>')
            body = (f'<rect x="{f(xa)}" y="{f(mid - dh * .35)}" width="{f(xb - xa)}" height="{f(dh * .7)}" '
                    f'fill="url(#{pid})" stroke="{S.darker(col, .2)}" stroke-width="{f(max(.3, st.stroke * .6))}"/>')
        else:
            body = (f'<rect x="{f(xa)}" y="{f(mid - dh / 2)}" width="{f(xb - xa)}" height="{f(dh)}" '
                    f'rx="{f(min(st.radius, dh / 3))}" {doc.paint(col, "linear")}/>')
        if a is None and d.get("style") == "hatched":     # over the hatching: ink with a halo of the pale fill
            body += doc.text((xa + xb) / 2, mid, lbl, size=st.small_size + .5, color=st.ink, eid=f"lbl-{d['id']}",
                             halo=S.mix(col, st.bg, .82), weight="bold" if st.key in ("cell", "soft3d") else None)
        elif a is None:
            txt = S.text_on(col, st) if st.fill != "none" else st.ink
            body += doc.text((xa + xb) / 2, mid, lbl, size=st.small_size + .5, color=txt, eid=f"lbl-{d['id']}",
                             weight="bold" if st.key in ("cell", "soft3d") else None)
        else:
            level = next(lv)
            ty = mid + dh / 2 + 3 + level * st.small_size * 1.3
            body += doc.text(a[0], ty, lbl, size=st.small_size, eid=f"lbl-{d['id']}", baseline="top", color=st.ink)
        out.append(f'<g id="{esc(d["id"])}" class="sc-el sc-domain" data-kind="domain" data-label="{esc(lbl)}">{body}</g>')
        doc.box(d["id"], xa, mid - dh / 2, xb - xa, dh, kind="domain", label=lbl)
    nlev_b = (max(_stagger(below_items)) + 1) if below_items else 0
    out.append(sites_svg)
    yb = mid + dh / 2 + 2 + nlev_b * st.small_size * 1.3
    out.append(doc.text(sx(1), yb + st.small_size * .6, "1", size=st.small_size, color=st.muted, anchor="start"))
    out.append(doc.text(sx(L), yb + st.small_size * .6, f"{int(L)}", size=st.small_size, color=st.muted, anchor="end"))
    del fs
    return "".join(out), yb + st.small_size * 1.6 - y, mid


# ------------------------------------------------------------------ residues
def _residues(ctx, t, x0, x1, y, k):
    doc, st = ctx.doc, ctx.st
    seq = t["sequence"]
    size = st.small_size + 1
    cw = size * .62
    block = 10
    bw = cw * block + cw * 1.2
    per_line = max(1, int((x1 - x0) // bw)) * block
    lines = [seq[i:i + per_line] for i in range(0, len(seq), per_line)]
    lh = size * 2.6
    mono = "Menlo, 'SF Mono', Consolas, 'Courier New', monospace"
    out = []
    start = t.get("start", 1)
    hl = t.get("highlights", [])
    pal = [st.color(r) for r in DOMAIN_ROLES]
    for li, line in enumerate(lines):
        ly = y + size * 1.4 + li * lh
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
            out.append(doc.text(x, ly + size * .95, str(start + li * per_line + b), size=st.small_size - 1,
                                anchor="start", color=st.muted))
    h = len(lines) * lh + size * .6
    return "".join(out), h, y + h / 2
