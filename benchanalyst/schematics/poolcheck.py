"""One drawing language for the element pool, checked element by element.

The language (docs/SCHEMATICS.md, "The element pool"): every shape takes its fill and outline from the style
(Doc.paint), so a style's flat, cel or outline manner reaches every element; no element brings its own gradient,
gloss or black line; colours an element carries itself go through the soft rule (Pen.nat); a general element
declares parts that take their own colour; and an element drawn large (Pen.rich) has more to it than an icon.

    audit(names=None)      {name: [issue, ...]} for the offered elements (or the names given)
    summary(report)        {issue: count}

Issues:
    own_gradient   a gradient the style did not ask for (drawn in a flat style)
    gloss          a white highlight patch in a style that draws none
    black_line     a near-black outline in a style whose outlines are tones of the fill
    loud           a fill above the soft rule (a hex written into the element, not passed through Pen.nat)
    busy           more than BUSY distinct fills at icon size
    bare           no more than BARE shapes when drawn large (it wants a detailed version)
    no_parts       a general element with no part that takes its own colour
    hairline       a line under HAIR pt at icon size (lost in print)
"""

from __future__ import annotations

import re

from . import glyphs as G
from . import styles as S
from .svg import Doc

BUSY, BARE, HAIR = 9, 4, 0.18
EXEMPT = frozenset({"gradient"})          # an element whose subject is a gradient
ICON, LARGE = 24.0, 80.0
GENERAL = ("cells", "immune", "organelles", "microbes", "organisms", "organs", "molecules", "membrane", "lab",
           "nucleic")
_FILL = re.compile(r'fill="(#[0-9A-Fa-f]{6})"')
_STROKE = re.compile(r'stroke="(#[0-9A-Fa-f]{6})"')
_SW = re.compile(r'stroke-width="([0-9.]+)"')
_SHAPES = re.compile(r"<(?:path|circle|ellipse|rect|polygon|polyline|line)\b")


def _draw(name, style, size, params=None):
    g = G.GLYPHS[name]
    doc = Doc(style, 240, 240)
    k = size / max(g.w, g.h)
    out = G.draw(doc, name, 120, 120, g.w * k, g.h * k, params=params)
    return out if isinstance(out, str) else "", doc


def offered():
    return [g.name for g in G.GLYPHS.values()
            if g.extra.get("tier", "core") != "extra" and not g.extra.get("parent")]


def check(name):
    """The issues of one element."""
    g = G.GLYPHS[name]
    issues = set()
    if g.extra.get("parts") is None and g.category in GENERAL and not G.parts(name):
        issues.add("no_parts")
    if g.draw.__module__.endswith(("toonart", "toonzoo")) or name in EXEMPT:   # 3D (toon.py), or a drawn gradient
        return sorted(issues)
    for style in ("flat", "nature", "cell"):
        st = S.get(style)
        svg, doc = _draw(name, style, ICON)
        big, bdoc = _draw(name, style, LARGE)
        defs = "".join(str(v) for v in {**doc.defs, **bdoc.defs}.values())
        if st.fill == "flat" and re.search(r"<(?:linear|radial)Gradient", defs):
            issues.add("own_gradient")
        if not st.highlight and re.search(r'fill="#FFFFFF"[^>]*fill-opacity="0\.[1-6]', svg + big):
            issues.add("gloss")
        if st.outline in ("tone", "darker"):
            for c in set(_STROKE.findall(svg + big)):
                if S.to_oklch(c)[0] < 0.2 and c.upper() != st.ink.upper():
                    issues.add("black_line")
        for c in set(_FILL.findall(svg + big)):
            L, C, h = S.to_oklch(c)
            if C > S.SOFT_KEEP + 0.01 or (C > 0.09 and S.purity(c) > S.SOFT_PURE + 0.03):
                if c.upper() not in {S.NAMED[r].upper() for r in S.REPORTERS}:
                    issues.add("loud")
        if style == "flat":
            if len(set(_FILL.findall(svg))) > BUSY:
                issues.add("busy")
            if len(_SHAPES.findall(big)) <= BARE and g.category in GENERAL:
                issues.add("bare")
            if any(0 < float(w) < HAIR for w in _SW.findall(svg)):
                issues.add("hairline")
    return sorted(issues)


def audit(names=None):
    out = {}
    for n in names or offered():
        try:
            out[n] = check(n)
        except Exception as e:           # noqa: BLE001  an element that cannot be drawn is an issue in itself
            out[n] = [f"error: {e}"[:80]]
    return out


def summary(report):
    count = {}
    for issues in report.values():
        for i in issues:
            count[i] = count.get(i, 0) + 1
    return dict(sorted(count.items(), key=lambda t: -t[1]))
