"""Checks a rendered schematic against what journals ask of figures (and what makes schematics readable).

Each check is {"id", "level": "ok" | "warn" | "fail", "text"}. The numbers come from the journals' figure guides:
text 5-7 pt at print size (Nature, Cell Press: at least 5-6 pt; Science: 5-7 pt), lines at least 0.25 pt, no more
than ~6 colours in a schematic, colour pairs that stay apart for deuteranopes, figure height within a page
(Nature: 247 mm), labels that do not collide.

    check(doc, spec, w_mm, h_mm) -> [check]
"""

import math

from . import styles as S

MIN_PT, MAX_PT = 5.0, 9.0
MIN_LINE = 0.25
MAX_H_MM = 247


def _lab(hexc):
    def lin(v):
        v /= 255
        return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4
    r, g, b = (lin(v) for v in S.rgb(hexc))
    X = (.4124 * r + .3576 * g + .1805 * b) / .95047
    Y = .2126 * r + .7152 * g + .0722 * b
    Z = (.0193 * r + .1192 * g + .9505 * b) / 1.08883

    def fx(t):
        return t ** (1 / 3) if t > .008856 else 7.787 * t + 16 / 116
    return 116 * fx(Y) - 16, 500 * (fx(X) - fx(Y)), 200 * (fx(Y) - fx(Z))


def _de(a, b):
    return math.dist(_lab(a), _lab(b))


def deutan(hexc):
    """The colour as a deuteranope sees it (Machado 2009, severity 1)."""
    def lin(v):
        v /= 255
        return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4

    def gam(v):
        v = max(0, min(1, v))
        return 255 * (12.92 * v if v <= .0031308 else 1.055 * v ** (1 / 2.4) - .055)
    r, g, b = (lin(v) for v in S.rgb(hexc))
    m = ((.367322, .860646, -.227968), (.280085, .672501, .047413), (-.011820, .042940, .968881))
    return S.hexc(*(gam(m[i][0] * r + m[i][1] * g + m[i][2] * b) for i in range(3)))


def _overlaps(texts):
    hits = []
    for i in range(len(texts)):
        a = texts[i]
        for j in range(i + 1, len(texts)):
            b = texts[j]
            ox = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
            oy = min(a[2] + a[4], b[2] + b[4]) - max(a[2], b[2])
            if ox > 1.5 and oy > 1.5:
                hits.append((a[0], b[0]))
    return hits


def check(doc, spec, w_mm, h_mm):
    st = doc.style
    out = []
    sizes = [t[5] for t in doc.texts]
    if sizes and spec.get("kind") == "abstract":
        # a graphical abstract is read on a screen at a few centimetres: Cell's are set far larger than a figure
        # (labels about a fortieth of the width, headers a thirtieth: 8-14 pt on the 140 mm square)
        lo, hi = min(sizes), max(sizes)
        k = w_mm / 140
        out.append({"id": "text_size", "level": "fail" if lo < 5 * k else ("warn" if lo < 6.5 * k else "ok"),
                    "text": f"Text {lo:.1f}-{hi:.1f} pt on a {w_mm:g} mm abstract (Cell's run about 8-14 pt; "
                            f"under 6.5 pt is hard to read at abstract size)"})
    elif sizes:
        lo, hi = min(sizes), max(sizes)
        out.append({"id": "text_size", "level": "fail" if lo < MIN_PT else ("warn" if hi > MAX_PT + 3 else "ok"),
                    "text": f"Text {lo:g}-{hi:g} pt at print size (journals ask for 5-7 pt; 5 pt at least)"})
    lw = [st.line, st.stroke] if st.stroke > 0 else [st.line]
    out.append({"id": "line_weight", "level": "fail" if min(lw) < MIN_LINE else "ok",
                "text": f"Thinnest line {min(lw):g} pt (at least {MIN_LINE} pt prints)"})
    if h_mm > MAX_H_MM:
        out.append({"id": "height", "level": "warn",
                    "text": f"{h_mm:.0f} mm tall: more than a journal page ({MAX_H_MM} mm); split it into panels"})
    used = _used_colors(spec, st)
    if len(used) > 7:
        out.append({"id": "colors", "level": "warn",
                    "text": f"{len(used)} colours: schematics read best with 4-6; let colour mean something"})
    else:
        out.append({"id": "colors", "level": "ok", "text": f"{len(used)} colours"})
    clash = []
    u = sorted(used)
    for i in range(len(u)):
        for j in range(i + 1, len(u)):
            if _de(u[i], u[j]) > 20 and _de(deutan(u[i]), deutan(u[j])) < 8:
                clash.append((u[i], u[j]))
    out.append({"id": "colorblind", "level": "warn" if clash else "ok",
                "text": ("Colour pairs a deuteranope cannot tell apart: " +
                         ", ".join(f"{a}/{b}" for a, b in clash[:3])) if clash else
                "Colours stay distinct for deuteranopes"})
    c = S.contrast(st.ink, st.bg)
    out.append({"id": "contrast", "level": "ok" if c >= 4.5 else "fail", "text": f"Text contrast {c:.1f}:1 (4.5:1 needed)"})
    hits = _overlaps(doc.texts)
    out.append({"id": "overlap", "level": "warn" if hits else "ok",
                "text": (f"{len(hits)} label overlap{'s' if len(hits) > 1 else ''}: drag a label or shorten it") if hits
                else "No labels overlap"})
    if spec["kind"] == "model":
        n = len(spec.get("entities", []))
        if n > 18:
            out.append({"id": "density", "level": "warn", "text": f"{n} entities: a working model reads best with 5-15"})
        if any(r.get("hypothesis") for r in spec.get("relations", [])):
            out.append({"id": "hypothesis", "level": "ok", "text": "Hypothesised steps are dashed and keyed"})
    if spec["kind"] == "concept":
        n = len(spec.get("stages", []))
        if n > 7:
            out.append({"id": "density", "level": "warn", "text": f"{n} stages: a concept reads best with 3-6"})
    if spec["kind"] == "abstract":
        sq = abs(h_mm - w_mm) / w_mm
        out.append({"id": "square", "level": "ok" if sq < .03 or (spec.get("size") or {}).get("h_mm") else "warn",
                    "text": "Square, as Cell's graphical abstracts are" if sq < .03 else
                    f"{w_mm:.0f} x {h_mm:.0f} mm: the content does not fit the square; drop items or shorten labels"})
        n = len(spec.get("panels", []))
        if n > (9 if spec.get("arrangement") == "hub" else 5):
            out.append({"id": "density", "level": "warn", "text": f"{n} panels: a graphical abstract reads best with 2-4"})
    return out


def _used_colors(spec, st):
    from . import glyphs as G
    cols = set()
    if spec["kind"] == "model":
        for e in spec.get("entities", []):
            g = G.find(e["glyph"])
            cols.add(S.resolve_color(e.get("color"), st, g.role if g else "neutral"))
    elif spec["kind"] == "sequence":
        for t in spec.get("tracks", []):
            for p in t.get("parts", []):
                g = G.find(p.get("type") or "")
                cols.add(S.resolve_color(p.get("color"), st, g.role if g else "neutral"))
            for d in t.get("domains", []):
                if d.get("color"):
                    cols.add(S.resolve_color(d["color"], st))
    elif spec["kind"] == "experiment":
        for g in spec.get("groups", []):
            if g.get("color"):
                cols.add(S.resolve_color(g["color"], st))
    return {c for c in cols if c != st.ink}
