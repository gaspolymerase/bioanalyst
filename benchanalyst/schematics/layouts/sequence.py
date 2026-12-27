"""Gene, protein and construct maps: tracks stacked top to bottom, each with its name in a left column.

Drawn as the journals draw them (docs/SCHEMATICS-DESIGN-STUDY.md, the sequence section): flat fills with a thin
darker outline, no shading; every label centred in its box on both axes, and a box at least as wide as its label,
else the label goes outside with a leader; one height for every part in a row; small numbers centred on the
boundaries they name.

    construct  SBOL Visual parts on the DNA baseline, left to right; box parts (coding sequences, regions) sized
               to their label, the label centred in the body; the other parts' labels on one line above
    fusion     an expression construct as abutting boxes (tag | protease site | protein | ...), each as wide as its
               name, coloured by kind: the way methods figures show what was cloned
    gene       exons as boxes (coding tall, UTR short) on a plain intron line, the strand shown by the TSS arrow;
               exon numbers in the boxes when asked; guides, primers, mutations and deletions as marks above;
               loxP and FRT as triangles on the line; regions bracketed below; a scale bar
    protein    the chain as a thin bar from 1 to its length, domains as boxes (hatched for disordered regions),
               the numbers of their boundaries under the bar, regions bracketed above, sites as marks above
    residues   the sequence in blocks of ten with positions, highlighted stretches shaded and named
"""

import math
import re

from .. import glyphs as G
from .. import styles as S
from ..svg import esc, f, measure
from .common import MARGIN, Ctx, hbracket

DOMAIN_ROLES = ("accent_2", "accent", "enzyme", "kinase", "ligand", "tf", "receptor", "mitochondrion", "pathogen")
BOX_PARTS = ("cds", "engineered_region", "utr", "operator")
FP = {"gfp": "gfp", "egfp": "gfp", "mneongreen": "gfp", "venus": "yfp", "yfp": "yfp", "mcherry": "mcherry",
      "mscarlet": "mcherry", "tdtomato": "tdtomato", "rfp": "rfp", "cfp": "cfp", "bfp": "bfp", "mturquoise": "cfp"}


def _fp_color(label, st):
    low = re.sub(r"[^a-z]", "", label.lower())
    for k_, v in FP.items():
        if k_ in low:
            return S.resolve_color(v, st)
    return None


def layout(doc, spec, W):
    ctx = Ctx(doc, spec)
    st = doc.style
    doc.flat = True                      # maps are flat: shading on a box reads as noise
    fs = st.font_size
    tracks = [t for t in spec["tracks"] if not ctx.hidden(t["id"])]
    lab_w = max([measure(ctx.label(t["id"], t["label"]), fs, True) for t in tracks if t.get("label")] + [0])
    lab_w = min(lab_w + 10, W * .24) if lab_w else 0
    x0 = MARGIN + lab_w
    x1 = W - MARGIN - 4
    y = MARGIN + (st.title_size * 2 if spec.get("show_title") and spec.get("title") else 0)
    k = max(.9, min(1.4, W / 480))
    shared = {}
    if spec.get("same_scale"):
        for t in tracks:
            if t["type"] in ("gene", "protein"):
                shared[t["type"]] = max(shared.get(t["type"], 0), t.get("length") or 0)
    for t in tracks:
        fn = {"construct": _construct, "fusion": _fusion, "gene": _gene, "protein": _protein,
              "residues": _residues}[t["type"]]
        body, h, mid = fn(ctx, t, x0, x1, y, k, shared.get(t["type"]))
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
        y += h + 12 * k
    doc.h = y - 12 * k + MARGIN


# ------------------------------------------------------------------ helpers
def _measure(doc, fn, *a):
    """Call a drawing helper only for the height it reports: what it records (texts, boxes) is dropped."""
    nt, boxes = len(doc.texts), dict(doc.boxes)
    r = fn(*a)
    del doc.texts[nt:]
    doc.boxes = boxes
    return r[1]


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


def _box(doc, x, y, w, h, col, r=0.0, dash=None, pale=0.0):
    """A flat box: the colour (paler by pale), a thin darker outline; outline only in the line style."""
    st = doc.style
    if st.fill == "none":
        fill, edge = st.bg, st.ink
    else:
        fill = S.mix(col, st.bg, pale) if pale else col
        edge = S.darker(col, .32)
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return (f'<rect x="{f(x)}" y="{f(y)}" width="{f(max(w, .8))}" height="{f(h)}" rx="{f(r)}" fill="{fill}" '
            f'stroke="{edge}" stroke-width="{f(max(.4, st.stroke * .8))}"{d}/>'), fill


SITE_ROLE = {"mutation": "inhibit", "ptm": "accent", "binding": "accent_2", "cleavage": "inhibit", "guide": "rna",
             "primer": "accent_2", "snp": "accent", "deletion": "inhibit", "insertion": "accent", "label": "neutral"}


def _marks(ctx, sites, sx, y_line, k):
    """Sites over a track: a stem up from y_line to a mark and the label above it, staggered so labels never touch.
    guide: an arrow; primer: a half-arrow; mutation: a down-pointing triangle; ptm: a modification badge;
    cleavage: scissors; deletion/insertion with an end: a bar over the span; snp, binding, label: a dot.
    loxP and FRT sites are not here: they sit on the line (_on_line). Returns (svg, height above y_line)."""
    doc, st = ctx.doc, ctx.st
    fs = st.small_size
    sites = sorted([s for s in sites if not ctx.hidden(s["id"]) and s["kind"] not in ("loxp", "frt")],
                   key=lambda s: s["at"])
    if not sites:
        return "", 0
    items = []
    for s in sites:
        cx = (sx(s["at"]) + sx(s["end"])) / 2 if s.get("end") and s["kind"] in ("deletion", "insertion", "guide", "primer") \
            else sx(s["at"])
        items.append((cx, measure(ctx.label(s["id"], s["label"]), fs) + 2))
    levels = _stagger(items)
    nlev = max(levels) + 1
    stem0, step = 7 * k, fs * 1.45
    mark = 6 * k
    out = []
    for s, (cx, w), lv in zip(sites, items, levels):
        lbl = ctx.label(s["id"], s["label"])
        col = ctx.color(s["id"], s.get("color"), SITE_ROLE.get(s["kind"], "neutral"))
        top = y_line - stem0 - lv * step              # where the mark sits
        parts = []
        kind = s["kind"]
        if kind in ("guide", "primer"):
            a = sx(s["at"])
            b = sx(s["end"]) if s.get("end") else a + 12 * k
            if s.get("strand") == "-":
                a, b = b, a
            parts.append(f'<path d="M{f(cx)},{f(y_line - 1)} L{f(cx)},{f(top + 2)}" '
                         f'{doc.line_paint(st.rule, max(.4, st.line * .6))}/>')
            if kind == "guide":
                parts.append(f'<path d="M{f(a)},{f(top)} L{f(b)},{f(top)}" {doc.line_paint(col, max(1.2, st.line * 2))} '
                             f'marker-end="{doc.marker("arrow", col)}"/>')
            else:
                d = 1 if b > a else -1
                parts.append(f'<path d="M{f(a)},{f(top)} L{f(b)},{f(top)} L{f(b - d * 3.5 * k)},{f(top - 3 * k)}" '
                             f'{doc.line_paint(col, max(.9, st.line * 1.5))}/>')
            ty = top - 3 * k
        elif kind == "mutation":
            parts.append(f'<path d="M{f(cx)},{f(y_line - 1)} L{f(cx)},{f(top + mark * .6)}" '
                         f'{doc.line_paint(st.muted, max(.4, st.line * .7))}/>')
            parts.append(f'<path d="M{f(cx - mark * .5)},{f(top - mark * .2)} L{f(cx + mark * .5)},{f(top - mark * .2)} '
                         f'L{f(cx)},{f(top + mark * .6)} Z" fill="{col}"/>')
            ty = top - mark * .2
        elif kind == "ptm":
            parts.append(f'<path d="M{f(cx)},{f(y_line - 1)} L{f(cx)},{f(top)}" {doc.line_paint(st.muted, max(.4, st.line * .7))}/>')
            low = lbl.lower()
            sym = "ubiquitin" if "ub" in low else "acetyl" if low.startswith(("ac", "k")) and "ac" in low else \
                "methyl" if "me" in low else "glyco" if "glyc" in low else "phospho"
            parts.append(G.draw(doc, sym, cx, top - mark * .45, mark * 1.15, mark * 1.15, cls="sc-glyph"))
            ty = top - mark
        elif kind == "cleavage":
            parts.append(G.draw(doc, "scissors", cx, top - mark * .3, mark * 1.6, mark * 1.3, cls="sc-glyph"))
            parts.append(f'<path d="M{f(cx)},{f(y_line - 1)} L{f(cx)},{f(top + mark * .5)}" '
                         f'{doc.line_paint(col, max(.4, st.line * .7), "1.2 1.2")}/>')
            ty = top - mark
        elif kind in ("deletion", "insertion") and s.get("end"):
            a, b = sx(s["at"]), sx(s["end"])
            parts.append(f'<path d="M{f(a)},{f(top + 2.5 * k)} L{f(a)},{f(top)} L{f(b)},{f(top)} L{f(b)},{f(top + 2.5 * k)}" '
                         f'{doc.line_paint(col, max(.8, st.line * 1.3))}/>')
            ty = top - 1
        elif kind == "insertion":
            parts.append(f'<path d="M{f(cx - mark * .5)},{f(y_line - mark - 1)} L{f(cx + mark * .5)},{f(y_line - mark - 1)} '
                         f'L{f(cx)},{f(y_line - 1)} Z" fill="{col}"/>')
            ty = min(top, y_line - mark - 2)
        else:
            r = 2.3 * k
            parts.append(f'<path d="M{f(cx)},{f(y_line - 1)} L{f(cx)},{f(top)}" {doc.line_paint(st.muted, max(.4, st.line * .7))}/>')
            parts.append(f'<circle cx="{f(cx)}" cy="{f(top - r)}" r="{f(r)}" fill="{col}" '
                         f'stroke="{S.darker(col, .3)}" stroke-width="{f(max(.3, st.stroke * .6))}"/>')
            ty = top - 2 * r
        weight = "bold" if s.get("key") else None
        parts.append(doc.text(cx, ty - fs * .7, lbl, size=fs, eid=f"lbl-{s['id']}", cls="sc-label sc-movable",
                              color=st.ink if kind not in ("mutation",) else S.darker(col, .1), weight=weight))
        out.append(f'<g id="{esc(s["id"])}" class="sc-el sc-site" data-kind="site" data-type="{kind}" '
                   f'data-label="{esc(lbl)}">{"".join(parts)}</g>')
        doc.box(s["id"], cx - 4, top - mark, 8, y_line - top + mark, kind="site", label=lbl)
    return "".join(out), stem0 + (nlev - 1) * step + mark + fs * 1.5 + 2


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


def _regions(ctx, regions, sx, y, below, k):
    """Brackets over named spans, the label centred beyond the bracket. Returns (svg, height)."""
    doc, st = ctx.doc, ctx.st
    regions = [r for r in regions or [] if not ctx.hidden(r["id"])]
    if not regions:
        return "", 0
    items = [((sx(r["start"]) + sx(r["end"])) / 2, max(sx(r["end"]) - sx(r["start"]), measure(ctx.label(r["id"], r["label"]), st.small_size))) for r in regions]
    levels = _stagger(items, gap=3)
    step = st.small_size * 1.25 + 5 * k
    out = []
    for r, (cx, _), lv in zip(regions, items, levels):
        a, b = sx(r["start"]), sx(r["end"])
        lbl = ctx.label(r["id"], r["label"])
        yy = y + (lv * step + 3 * k if below else -(lv * step + 3 * k))
        body = hbracket(doc, a, b, yy, below=below, tick=2.5 * k)
        ty = yy + st.small_size * .8 + 1 if below else yy - st.small_size * .8 - 1
        body += doc.text(cx, ty, lbl, size=st.small_size, color=st.ink, eid=f"lbl-{r['id']}")
        out.append(f'<g id="{esc(r["id"])}" class="sc-el sc-region" data-kind="region" data-label="{esc(lbl)}">{body}</g>')
        doc.box(r["id"], a, min(yy, ty) - 3, b - a, 8, kind="region", label=lbl)
    return "".join(out), (max(levels) + 1) * step + 2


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


# ------------------------------------------------------------------ construct
def _construct(ctx, t, x0, x1, y, k, _shared=None):
    doc, st = ctx.doc, ctx.st
    fs = st.font_size
    parts = [p for p in t["parts"] if not ctx.hidden(p["id"])]
    if not parts:
        return "", 20, y + 10
    gh = 30 * k                                       # every part one height
    body_h = gh * (G.BOX[1] - G.BOX[0]) / 100
    pad = 5 * k
    widths, inside, gws = [], [], []
    for p in parts:
        g = G.find(p["type"])
        lbl = ctx.label(p["id"], p["label"])
        lw = measure(lbl, fs, True) if lbl else 0
        if p["type"] == "cds":
            w = max(40 * k, lw + 2 * pad + body_h * .62)
            fits = bool(lbl)
        elif p["type"] == "engineered_region":
            w = max(20 * k, lw + 2 * pad)
            fits = bool(lbl)
        elif p["type"] == "utr":
            w = max(14 * k, min(lw + 2 * pad, 40 * k)) if lbl else 14 * k
            fits = False
        else:
            w = g.w * k * 1.15
            fits = False
        gws.append(w)
        if not fits and lbl and p["type"] not in ("cds", "engineered_region"):
            w = max(w, measure(lbl, fs) + 6 * k)     # the slot holds the label, so labels stay on one line
        widths.append(w)
        inside.append(fits)
    if t.get("scale") == "bp" and all(p.get("bp") for p in parts):
        tot = sum(p["bp"] for p in parts)
        avail = x1 - x0 - 8
        widths = [max(w * .5, avail * p["bp"] / tot) for w, p in zip(widths, parts)]
        gws = [min(g_, w) if p["type"] not in BOX_PARTS else w for g_, w, p in zip(gws, widths, parts)]
    gws = [w if p["type"] in BOX_PARTS else g_ for g_, w, p in zip(gws, widths, parts)]
    gap = 2.5 * k
    total = sum(widths) + gap * (len(parts) - 1)
    avail = x1 - x0 - 8
    if total > avail:
        s_ = avail / total
        widths = [w * s_ for w in widths]
        gws = [min(g_, w) for g_, w in zip(gws, widths)]
        gap *= s_
        total = avail
    centers, cx = [], x0 + 4
    for w in widths:
        centers.append(cx + w / 2)
        cx += w + gap
    # labels outside the parts: one line above, a second only where two would touch
    above = []
    for p, c, w, ins in zip(parts, centers, widths, inside):
        lbl = ctx.label(p["id"], p["label"])
        if ins and measure(lbl, fs, True) > w - (body_h * .62 if p["type"] == "cds" else 0) - 2 * pad * .6:
            ins = False
        above.append(None if ins or not lbl else (c, measure(lbl, fs)))
    lv = _stagger([a for a in above if a], gap=5)
    nlev = (max(lv) + 1) if lv else 0
    lab_h = fs * 1.3
    top = y + nlev * lab_h + (1 if nlev else 0)
    base = top + gh * G.BASE / 100
    # the DNA line, broken where a box part sits on it (so it never runs through a label, whatever the fill)
    half = {"operator": .38}                              # the operator's box is narrower than its slot
    cuts = sorted((c - gw * half.get(p["type"], .5) + .3, c + gw * half.get(p["type"], .5) - .3)
                  for p, c, gw in zip(parts, centers, gws) if p["type"] in BOX_PARTS)
    segs, cur = [], x0
    for a_, b_ in cuts:
        if a_ > cur:
            segs.append(f"M{f(cur)},{f(base)} L{f(a_)},{f(base)}")
        cur = max(cur, b_)
    if x0 + 8 + total > cur:
        segs.append(f"M{f(cur)},{f(base)} L{f(x0 + 8 + total)},{f(base)}")
    out = [f'<path class="sc-dna" d="{" ".join(segs)}" {doc.line_paint(st.ink, max(.6, st.line))}/>']
    if t.get("circular"):
        yb = top + gh + 3 * k
        out.append(f'<path d="M{f(x0)},{f(base)} C{f(x0 - 7)},{f(base)} {f(x0 - 7)},{f(yb)} {f(x0 + 6)},{f(yb)} '
                   f'L{f(x0 + total + 2)},{f(yb)} C{f(x0 + total + 15)},{f(yb)} {f(x0 + total + 15)},{f(base)} '
                   f'{f(x0 + 8 + total)},{f(base)}" {doc.line_paint(st.muted, st.line * .8, "2 2")}/>')
    li = iter(lv)
    for p, c, w, a, gw in zip(parts, centers, widths, above, gws):
        g = G.find(p["type"])
        col = ctx.color(p["id"], p.get("color") or (_fp_color(p["label"], st) and p["label"]), g.role)
        if p.get("color") is None and p["type"] == "cds":
            col = _fp_color(p["label"], st) or col
        lbl = ctx.label(p["id"], p["label"])
        body = G.draw(doc, p["type"], c, top + gh / 2, gw, gh, color=col, cls="sc-glyph")
        rev = p.get("strand") == "-"
        if rev:
            body = f'<g transform="translate({f(2 * c)} 0) scale(-1 1)">{body}</g>'
        if a is None and lbl:
            fill = col if p["type"] == "cds" else (S.mix(col, st.bg, .55) if p["type"] == "engineered_region" else col)
            txt = S.text_on(fill, st) if st.fill != "none" else st.ink
            tx = c
            if p["type"] == "cds":           # centred on the body, not on the body plus its head
                hd = G.cds_head(w, gh)
                tx = c - hd / 2 if not rev else c + hd / 2
            body += doc.text(tx, base, lbl, color=txt, eid=f"lbl-{p['id']}", weight="bold")
        elif a is not None:
            level = next(li)
            ty = top - 2 - level * lab_h - fs * .45
            lx, ly = ctx.at(f"lbl-{p['id']}", c, ty)
            body += doc.text(lx, ly, lbl, eid=f"lbl-{p['id']}", cls="sc-label sc-movable")
            if level:
                body += (f'<path d="M{f(c)},{f(ty + fs * .55)} L{f(c)},{f(top + 1)}" '
                         f'{doc.line_paint(st.rule, max(.35, st.line * .6))}/>')
        out.append(f'<g id="{esc(p["id"])}" class="sc-el sc-part" data-kind="part" data-glyph="{p["type"]}" '
                   f'data-label="{esc(lbl)}">{body}</g>')
        doc.box(p["id"], c - gw / 2, top, gw, gh, kind="part", label=lbl, glyph=p["type"])
    h = top + gh + (6 * k if t.get("circular") else 0) - y
    return "".join(out), h, base


# ------------------------------------------------------------------ fusion: abutting boxes
FUSION_ROLE = {"tag": "accent_2", "site": "enzyme", "protease": "enzyme", "linker": "neutral", "signal": "ligand",
               "protein": "protein", "fp": "accent", "domain": "kinase", "reporter": "accent", "other": "neutral"}
FUSION_PALE = {"tag": .62, "site": .62, "protease": .62, "linker": .78, "signal": .6, "protein": .2, "fp": .15,
               "domain": .35, "reporter": .15, "other": .6}


def _fusion(ctx, t, x0, x1, y, k, _shared=None):
    doc, st = ctx.doc, ctx.st
    fs = st.font_size
    parts = [p for p in t["parts"] if not ctx.hidden(p["id"])]
    if not parts:
        return "", 20, y + 10
    h = fs * 2.2
    pad = 5 * k
    widths = []
    for p in parts:
        lbl = ctx.label(p["id"], p["label"])
        w = measure(lbl, fs, True) + 2 * pad if lbl else 8 * k
        if p.get("kind") == "linker" and not lbl:
            w = 6 * k
        widths.append(max(w, 12 * k))
    if t.get("scale") == "aa" and all(p.get("aa") for p in parts):
        tot = sum(p["aa"] for p in parts)
        avail = x1 - x0 - 4
        widths = [max(w * .9, avail * p["aa"] / tot) for w, p in zip(widths, parts)]
    total = sum(widths)
    if total > x1 - x0 - 4:
        s_ = (x1 - x0 - 4) / total
        widths = [w * s_ for w in widths]
    out = []
    cx = x0 + 2
    mid = y + h / 2
    for p, w in zip(parts, widths):
        kind = p.get("kind") or "protein"
        lbl = ctx.label(p["id"], p["label"])
        fpc = _fp_color(lbl, st)
        col = ctx.color(p["id"], p.get("color"), FUSION_ROLE.get(kind, "protein"))
        pale = FUSION_PALE.get(kind, .2)
        if fpc and not p.get("color"):
            col, pale = fpc, .1
        rect, fill = _box(doc, cx, y, w, h, col, pale=pale)
        body = rect
        if lbl:
            body += doc.text(cx + w / 2, mid, lbl, color=S.text_on(fill, st) if st.fill != "none" else st.ink,
                             weight="bold" if kind in ("protein", "fp", "reporter", "domain") else None,
                             eid=f"lbl-{p['id']}")
        out.append(f'<g id="{esc(p["id"])}" class="sc-el sc-part" data-kind="part" data-type="{kind}" '
                   f'data-label="{esc(lbl)}">{body}</g>')
        doc.box(p["id"], cx, y, w, h, kind="part", label=lbl)
        cx += w
    return "".join(out), h, mid


# ------------------------------------------------------------------ gene
def _gene(ctx, t, x0, x1, y, k, shared=None):
    doc, st = ctx.doc, ctx.st
    L = shared or t["length"] or 1
    pad = 4
    sx = lambda v: x0 + pad + (x1 - x0 - 2 * pad) * v / L
    eh = 13 * k
    sh = _measure(doc, _marks, ctx, t.get("sites", []), sx, 0, k)
    tss_h = 9 * k
    mid = y + max(sh, tss_h + 2) + eh / 2 + 2
    sites_svg, _ = _marks(ctx, t.get("sites", []), sx, mid - eh / 2, k)
    rev = t.get("strand") == "-"
    out = [f'<path d="M{f(sx(0))},{f(mid)} L{f(sx(t["length"] or L))},{f(mid)}" '
           f'{doc.line_paint(st.ink, max(.6, st.line * .9))}/>']
    exs = t.get("exons", [])
    ecol = ctx.color(f"{t['id']}-exons", t.get("color"), "accent_2")
    numbered = t.get("numbered")
    coding_i = 0
    for i, e in enumerate(exs):
        h = eh if e["kind"] == "coding" else eh * .55
        a, b = sx(e["start"]), sx(e["end"])
        eid = e.get("id") or f"{t['id']}-exon{i + 1}"
        col = ctx.color(eid, e.get("color"), "accent_2") if e.get("color") else ecol
        dash = st.dash if e.get("style") == "deleted" else None
        rect, fill = _box(doc, a, mid - h / 2, b - a, h, col, r=min(1.0, h / 5), dash=dash,
                          pale=.85 if dash else 0)
        body = rect
        if e["kind"] == "coding":
            coding_i += 1
        lbl = e.get("label") or (str(coding_i) if numbered and e["kind"] == "coding" else "")
        if lbl:
            if measure(lbl, st.small_size, True) < b - a - 2:
                body += doc.text((a + b) / 2, mid, lbl, size=st.small_size, weight="bold",
                                 color=S.text_on(fill, st) if st.fill != "none" else st.ink)
            else:
                body += doc.text((a + b) / 2, mid + h / 2 + 1, lbl, size=st.small_size - .5, color=st.muted,
                                 baseline="top")
        out.append(f'<g id="{esc(eid)}" class="sc-el sc-exon" data-kind="exon" data-label="{esc(lbl)}">{body}</g>')
        doc.box(eid, a, mid - h / 2, b - a, h, kind="exon", label=lbl)
    out.append(_on_line(ctx, t.get("sites", []), sx, mid, k))
    out.append(sites_svg)
    # the TSS: a bent arrow up from the start of the gene
    tss = sx(0) if not rev else sx(t["length"] or L)
    d = -1 if rev else 1
    out.append(f'<path d="M{f(tss)},{f(mid - eh / 2 - .5)} L{f(tss)},{f(mid - eh / 2 - tss_h)} '
               f'L{f(tss + d * 9 * k)},{f(mid - eh / 2 - tss_h)}" {doc.line_paint(st.ink, max(.7, st.line * 1.1))} '
               f'marker-end="{doc.marker("arrow", st.ink)}"/>')
    yb = mid + eh / 2 + (st.small_size * 1.3 if numbered or any(s["kind"] in ("loxp", "frt") for s in t.get("sites", [])) else 0)
    reg_svg, rh = _regions(ctx, t.get("regions"), sx, yb + 2, True, k)
    out.append(reg_svg)
    yb += rh
    if t.get("scale_bar", True):
        out.append(_scale_bar(ctx, L, t.get("unit", "bp"), x0 + pad, x1 - pad, yb + 6 * k))
        yb += 6 * k + st.small_size * 1.6
    return "".join(out), yb + 2 - y, mid


# ------------------------------------------------------------------ protein
def _protein(ctx, t, x0, x1, y, k, shared=None):
    doc, st = ctx.doc, ctx.st
    fs = st.small_size + .5
    L = shared or t["length"] or 1
    pad = 4
    sx = lambda v: x0 + pad + (x1 - x0 - 2 * pad) * (v - 1) / max(L - 1, 1)
    dh = 14 * k
    doms = [d for d in t.get("domains", []) if not ctx.hidden(d["id"])]
    reg_up = t.get("regions") or []
    sh = _measure(doc, _marks, ctx, t.get("sites", []), sx, 0, k)
    rh = _measure(doc, _regions, ctx, reg_up, sx, 0, False, k)
    mid = y + rh + max(sh, 3) + dh / 2 + 2
    sites_svg, _ = _marks(ctx, t.get("sites", []), sx, mid - dh / 2, k)
    reg_svg, _ = _regions(ctx, reg_up, sx, mid - dh / 2 - max(sh, 3) - 1, False, k)
    end = t["length"] or L
    bar_h = dh * .34
    nc = S.mix(st.color("neutral"), st.bg, .5) if st.fill != "none" else st.bg
    out = [reg_svg,
           f'<rect x="{f(sx(1))}" y="{f(mid - bar_h / 2)}" width="{f(sx(end) - sx(1))}" height="{f(bar_h)}" '
           f'rx="{f(bar_h / 2)}" fill="{nc}" stroke="{S.darker(st.color("neutral"), .15) if st.fill != "none" else st.ink}" '
           f'stroke-width="{f(max(.3, st.stroke * .6))}"/>']
    below = []
    for d in doms:
        lbl = ctx.label(d["id"], d["label"])
        w = sx(d["end"]) - sx(d["start"])
        fits = measure(lbl, fs, True) < w - 5
        below.append(None if fits or not lbl else ((sx(d["start"]) + sx(d["end"])) / 2, measure(lbl, st.small_size)))
    # boundary numbers under the bar, dropped where two would touch (the ends always stay)
    nums = []
    if t.get("numbers", True):
        cand = sorted({1, int(end)} | {int(v) for d in doms for v in (d["start"], d["end"])})
        last_r = -1e9
        keep = []
        for i, v in enumerate(cand):
            w = measure(str(v), st.small_size - .5)
            x = sx(v)
            if x - w / 2 < last_r + 2.5 and v not in (1, int(end)):
                continue
            if v == int(end) and keep and sx(keep[-1]) + measure(str(keep[-1]), st.small_size - .5) / 2 + 2.5 > x - w / 2:
                keep.pop()
            keep.append(v)
            last_r = x + w / 2
        nums = keep
    y_num = mid + dh / 2 + 1.5
    for v in nums:
        anchor = "start" if v == 1 else ("end" if v == int(end) else "middle")
        out.append(doc.text(sx(v), y_num, str(v), size=st.small_size - .5, color=st.muted, baseline="top", anchor=anchor))
    y_lab = y_num + (st.small_size * 1.2 if nums else 0) + 1
    items = [b for b in below if b]
    lv = iter(_stagger(items))
    for i, (d, b) in enumerate(zip(doms, below)):
        col = ctx.color(d["id"], d.get("color"), DOMAIN_ROLES[i % len(DOMAIN_ROLES)])
        xa, xb = sx(d["start"]), sx(d["end"])
        lbl = ctx.label(d["id"], d["label"])
        if d.get("style") == "hatched":
            pid = f"hatch-{col.lstrip('#')}"
            if pid not in doc.defs:
                doc.defs[pid] = (f'<pattern id="{pid}" width="3" height="3" patternUnits="userSpaceOnUse" '
                                 f'patternTransform="rotate(45)"><rect width="3" height="3" fill="{S.mix(col, st.bg, .72)}"/>'
                                 f'<path d="M0,0 L0,3" stroke="{S.mix(col, st.bg, .25)}" stroke-width=".9"/></pattern>')
            body = (f'<rect x="{f(xa)}" y="{f(mid - dh * .38)}" width="{f(xb - xa)}" height="{f(dh * .76)}" '
                    f'fill="url(#{pid})" stroke="{S.darker(col, .2)}" stroke-width="{f(max(.4, st.stroke * .7))}"/>')
            fill = S.mix(col, st.bg, .82)
        else:
            body, fill = _box(doc, xa, mid - dh / 2, xb - xa, dh, col, r=min(2.2 * k, dh / 4))
        if b is None and lbl:
            body += doc.text((xa + xb) / 2, mid, lbl, size=fs, weight="bold", eid=f"lbl-{d['id']}",
                             color=(st.ink if d.get("style") == "hatched" else S.text_on(fill, st)) if st.fill != "none" else st.ink,
                             halo=fill if d.get("style") == "hatched" else None)
        elif b is not None:
            level = next(lv)
            ty = y_lab + level * st.small_size * 1.3
            body += (f'<path d="M{f(b[0])},{f(mid + dh / 2)} L{f(b[0])},{f(ty)}" '
                     f'{doc.line_paint(st.rule, max(.35, st.line * .6))}/>' if nums else "")
            body += doc.text(b[0], ty, lbl, size=st.small_size, eid=f"lbl-{d['id']}", baseline="top", color=st.ink)
        out.append(f'<g id="{esc(d["id"])}" class="sc-el sc-domain" data-kind="domain" data-label="{esc(lbl)}">{body}</g>')
        doc.box(d["id"], xa, mid - dh / 2, xb - xa, dh, kind="domain", label=lbl)
    nlev_b = (max(_stagger(items)) + 1) if items else 0
    out.append(sites_svg)
    yb = y_lab + nlev_b * st.small_size * 1.3
    return "".join(out), yb + 1 - y, mid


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
