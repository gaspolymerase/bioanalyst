"""Spec -> SVG: normalize the spec, pick the style and the page width, run the kind's layout, add the free elements
(extras, notes), then check the result against the journals' rules (lint.py).

    render(spec, style=None, *, check=True) -> {"svg", "spec", "notes", "problems", "checks", "boxes",
                                                "w_mm", "h_mm", "style"}
"""

import copy
from . import glyphs as G
from . import styles as S
from .spec import SIZES, normalize, validate
from .svg import PT_PER_MM, Doc, esc


def _width_mm(spec):
    size = spec.get("size") or {}
    if size.get("w_mm"):
        return float(size["w_mm"]), size.get("h_mm")
    p = SIZES.get(size.get("preset") or "") or SIZES["double"]
    return float(p["w_mm"]), p.get("h_mm")


def _scale(spec):
    """size.scale: type and elements drawn that much larger on the same page (the page is laid out narrower and
    the drawing enlarged to the width asked for)."""
    try:
        return max(.6, min(2.0, float((spec.get("size") or {}).get("scale") or 1)))
    except (TypeError, ValueError):
        return 1.0


def _themed(style, theme):
    """The style with the spec's colour theme over it (a theme recolours; it never changes how things are drawn)."""
    if not theme:
        return style
    if isinstance(style, dict):
        return style if style.get("theme") else {**style, "theme": theme}
    if isinstance(style, S.Style):
        return style
    key = style if style in S.STYLES else S.DEFAULT
    return {"base": key, "key": key, "name": S.STYLES[key].name, "theme": theme}


def render(spec, style=None, *, check=True, _asked=None):
    clean, notes = normalize(spec)
    st = S.get(_themed(style or clean.get("style"), clean.get("theme")))
    w_mm, h_mm = _width_mm(clean)
    k = _scale(clean)
    U = PT_PER_MM / k                    # layout units per printed mm
    W = w_mm * U
    H0 = (h_mm or w_mm * .6) * U
    doc = Doc(st, W, H0)
    doc.scale = k
    problems = validate(clean)
    final = clean
    clean = copy.deepcopy(clean)         # a layout may keep working notes on its copy; the spec given back has none
    if k != 1:                           # the layouts read the page size from the spec: give them the narrower page
        sz = dict(clean.get("size") or {})
        sz.update({kk: sz[kk] / k for kk in ("w_mm", "h_mm") if sz.get(kk)})
        clean = {**clean, "size": sz}
    kind = clean["kind"]
    try:
        if kind == "model":
            from .layouts import model as L
        elif kind == "experiment":
            from .layouts import experiment as L
        elif kind == "sequence":
            from .layouts import sequence as L
        elif kind == "abstract":
            from .layouts import abstract as L
        elif kind == "argument":
            from .layouts import argument as L
        else:
            from .layouts import concept as L
        L.layout(doc, clean, W)
    except Exception as e:   # a layout bug must not take the editor down: say so on the page
        problems.append({"path": kind, "message": f"the layout failed: {type(e).__name__}: {e}",
                         "fix": "simplify the spec, or report this"})
        doc.add("error", doc.text(W / 2, H0 / 2, f"Layout failed: {e}", color=st.color("inhibit")))
    _seen_key(doc, clean, W)
    if h_mm:
        doc.h = max(doc.h, h_mm * U) if clean.get("size", {}).get("h_mm") else doc.h
    if clean.get("show_title") and clean.get("title"):
        at = getattr(doc, "title_at", None)      # a layout may have kept a place for it (beside the panel letter)
        if at:
            ttl = doc.text(at[0], at[1], at[2], size=at[3], anchor="start", weight=at[4], family=st.font,
                           baseline="alphabetic", eid="title-text")
        else:
            ttl = doc.text(8, 6 + st.title_size, clean["title"], size=st.title_size, anchor="start",
                           weight=st.title_weight, family=st.title_font, baseline="alphabetic", eid="title-text")
        doc.add("title", f'<g id="title" class="sc-el sc-title" data-kind="title">{ttl}</g>')
    _free(doc, clean, U)
    _letter(doc, clean)
    clean = final
    out_h_mm = doc.h / U
    # what a layout had to leave out or change says so in the result (a number with no room, a chain that wrapped)
    for said in [b["note"] for b in doc.boxes.values() if b.get("note")] + list(getattr(doc, "notes", []) or []):
        if said and said not in notes:
            notes.append(said)
    svg = _apply_moves(doc.render(spec=clean, title=clean.get("title") or None, w_mm=w_mm), clean, doc)
    res = {"svg": svg, "spec": clean, "notes": notes, "problems": problems, "boxes": doc.boxes,
           "w_mm": round(w_mm, 2), "h_mm": round(out_h_mm, 2), "style": st.key, "w_pt": round(W, 2),
           "h_pt": round(doc.h, 2)}
    tight = getattr(doc, "tight", None)
    if tight and k > 1.001:              # enlarged type that leaves a drawing no room: the largest scale that fits
        k2 = max(1.0, round(k * .94, 2))
        # (from the spec as it was given: a normalised spec is not always read the same a second time)
        again = dict(spec) if isinstance(spec, dict) else dict(final)
        again["size"] = {**(again.get("size") if isinstance(again.get("size"), dict) else {}), "scale": k2}
        again.pop("scale", None)
        res = render(again, style, check=check, _asked=_asked or k)
        if not _asked:
            res["notes"] = res["notes"] + [
                f"size.scale {round(k, 2)} leaves no room for the drawings in {tight}: drawn at "
                f"{(res['spec'].get('size') or {}).get('scale', 1)} (a larger page, shorter "
                f"labels or fewer items in the panel make room for larger type)"]
        return res
    if check:
        from . import lint
        res["checks"] = lint.check(doc, clean, w_mm, out_h_mm)
    return res


def _seen_key(doc, spec, W):
    """Under a model or a concept that proposes something: the key that tells what was seen (solid) from what is
    proposed (dashed), as every Claude Conjectures figure carries it. A claim-and-evidence figure draws its own;
    "key": false leaves it out."""
    from .layouts.common import MARGIN, seen_key
    from .lint import _has_proposed
    if spec["kind"] not in ("model", "concept") or spec.get("key") is False or "seen-key" in doc.boxes:
        return
    if (spec.get("overrides") or {}).get("seen-key", {}).get("hidden") or not _has_proposed(spec):
        return
    st = doc.style
    o = (spec.get("overrides") or {}).get("seen-key") or {}
    y = doc.h + st.small_size * .2
    svg, _w = seen_key(doc, W - MARGIN - 2 + float(o.get("dx") or 0), y + float(o.get("dy") or 0), st.small_size)
    doc.moved.add("seen-key")
    doc.add("key", svg)
    doc.h = y + st.small_size * 1.4


def _apply_moves(svg, spec, doc):
    """Hand moves of elements whose layout does not place them by id (a domain, an exon, a compartment ...):
    a translate on the element itself, so any element can be dragged."""
    import re
    for eid, o in (spec.get("overrides") or {}).items():
        if eid in doc.moved or not (o.get("dx") or o.get("dy")):
            continue
        if any(e["id"] == eid for e in spec.get("extras") or []) or any(n["id"] == eid for n in spec.get("notes") or []):
            continue
        dx, dy = float(o.get("dx") or 0), float(o.get("dy") or 0)
        pat = re.compile(r'<(g|text|rect|path|ellipse|circle)\b([^>]*?)\sid="' + re.escape(eid) + r'"')
        m = pat.search(svg)
        if not m:
            continue
        tag = m.group(0)
        if "transform=" in tag:
            continue
        svg = svg[:m.end()] + f' transform="translate({dx:.2f} {dy:.2f})"' + svg[m.end():]
        if eid in doc.boxes:
            doc.boxes[eid]["x"] = round(doc.boxes[eid]["x"] + dx, 2)
            doc.boxes[eid]["y"] = round(doc.boxes[eid]["y"] + dy, 2)
    return svg


def _letter(doc, spec):
    """The panel letter of a multi-panel figure ("letter": "a"), bold at the top left as the journals set it. When
    something already sits in that corner the drawing moves down to make room."""
    L = spec.get("letter")
    if not L or (spec.get("overrides") or {}).get("panel-letter", {}).get("hidden"):
        return
    st = doc.style
    size = max(st.title_size, st.font_size * 1.15)
    w, h = size * .75 * len(L) + 3, size * 1.25
    busy = any(t[1] < w + 2 and t[2] < h for t in doc.texts if t[3] > 0) or any(
        b["x"] < w + 2 and b["y"] < h and b["w"] < doc.w * .9 for b in doc.boxes.values())
    if busy:
        for _key, _lbl, items in doc.layers:
            if items:
                items[:] = [f'<g transform="translate(0 {h:.2f})">{"".join(items)}</g>']
        for b in doc.boxes.values():
            b["y"] = round(b["y"] + h, 2)
        doc.texts = [(t[0], t[1], t[2] + h, *t[3:]) for t in doc.texts]
        doc.h += h
    t = doc.text(2, size * .95, L, size=size, anchor="start", weight="bold", baseline="alphabetic",
                 eid="panel-letter-text")
    doc.add("labels", f'<g id="panel-letter" class="sc-el sc-letter" data-kind="letter">{t}</g>')
    doc.box("panel-letter", 2, 0, w, h, kind="letter", label=L)


def _free(doc, spec, U=PT_PER_MM):
    """Extras (free glyphs) and notes (free text), placed in mm from the top left, over everything else."""
    PT_PER_MM = U
    st = doc.style
    ov = spec.get("overrides") or {}
    for e in spec.get("extras") or []:
        o = ov.get(e["id"]) or {}
        if o.get("hidden"):
            continue
        g = G.find(o.get("glyph") or e["glyph"]) or G.GLYPHS["protein"]
        k = float(o.get("scale") or 1)
        w = (e["w"] * PT_PER_MM if e.get("w") else g.w * 1.2) * k
        h = w * g.h / g.w
        x = e["x"] * PT_PER_MM + float(o.get("dx") or 0)
        y = e["y"] * PT_PER_MM + float(o.get("dy") or 0)
        col = S.resolve_color(o.get("color") or e.get("color"), st, g.role)
        lbl = o.get("label", e.get("label") or "")
        body = G.draw(doc, g.name, x, y, w, h, color=col, params={"rotate": e.get("rotate")} if e.get("rotate") else None)
        if lbl:
            body += doc.text(x, y + h / 2 + st.font_size, lbl, eid=f"lbl-{e['id']}")
        doc.add("extras", f'<g id="{esc(e["id"])}" class="sc-el sc-extra" data-kind="extra" data-glyph="{g.name}" '
                          f'data-label="{esc(lbl)}">{body}</g>')
        doc.box(e["id"], x - w / 2, y - h / 2, w, h, kind="extra", label=lbl, glyph=g.name)
    for n in spec.get("notes") or []:
        o = ov.get(n["id"]) or {}
        if o.get("hidden"):
            continue
        x = n["x"] * PT_PER_MM + float(o.get("dx") or 0)
        y = n["y"] * PT_PER_MM + float(o.get("dy") or 0)
        size = float(o.get("size") or n.get("size") or st.font_size)
        col = S.resolve_color(o.get("color") or n.get("color"), st, "neutral") if (o.get("color") or n.get("color")) else st.ink
        t = doc.text(x, y, o.get("label", n["text"]), size=size, anchor="start", color=col, weight=n.get("weight"),
                     baseline="alphabetic", eid=f"{n['id']}-text")
        doc.add("notes", f'<g id="{esc(n["id"])}" class="sc-el sc-note" data-kind="note">{t}</g>')
        doc.box(n["id"], x, y - size, max(20, len(n["text"]) * size * .5), size * 1.3, kind="note", label=n["text"])
