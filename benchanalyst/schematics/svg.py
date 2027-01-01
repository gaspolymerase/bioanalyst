"""The SVG writer the schematics share: text metrics, wrapping, paints (flat, tint, gradient, outline), arrowheads
and the layered, editable document.

Units are points (1/72 in): a 7 pt label is font-size 7, a 0.5 pt line is stroke-width 0.5, and the document's width
is written in millimetres so it prints at its journal size. Every element is a <g> with a stable id and data-*
attributes (its kind, glyph, role and label), its text is real <text> (editable in Illustrator, Inkscape, Affinity,
Figma and PowerPoint after "Convert to shape"), and the layers are Inkscape layers, which Illustrator also reads as
layers. The spec that made the figure is kept in <metadata>, so an exported SVG opens again as an editable schematic.
"""

import importlib.util
import contextvars
import json
import math
import os
import re
from xml.sax.saxutils import escape

from . import styles as S

PT_PER_MM = 72 / 25.4


def esc(s):
    return escape(str(s), {'"': "&quot;"})


def f(v):
    """A number for SVG: short, no trailing zeros."""
    if isinstance(v, str):
        return v
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


# ------------------------------------------------------------------ text metrics (Helvetica's, from matplotlib's AFM)
_WIDTHS = {}


def _load_afm(name):
    try:
        spec = importlib.util.find_spec("matplotlib")
        base = list(spec.submodule_search_locations)[0]
        path = os.path.join(base, "mpl-data", "fonts", "afm", name)
        out = {}
        with open(path, encoding="latin-1") as fh:
            for line in fh:
                if line.startswith("C "):
                    m = re.match(r"C (-?\d+) ; WX (\d+)", line)
                    if m and int(m.group(1)) >= 0:
                        out[chr(int(m.group(1)))] = int(m.group(2)) / 1000
        return out or _kept(name)
    except Exception:   # no matplotlib: the widths kept below
        return _kept(name)


def _kept(name):
    low, high = _HELV_BOLD if name.startswith("phvb") else _HELV
    out = {chr(32 + i): v / 1000 for i, v in enumerate(low)}
    out.update({chr(k): v / 1000 for k, v in high.items()})
    return out


# The same widths, kept here (1/1000 em; codes 32 to 126 in order, then the codes above them as the metrics file
# numbers them), so that a figure is laid out the same where matplotlib is not installed.
_HELV = ((
    278, 278, 355, 556, 556, 889, 667, 222, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556,
    556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278,
    500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469,
    556, 222, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500,
    278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584), {
    161: 333, 162: 556, 163: 556, 164: 167, 165: 556, 166: 556, 167: 556, 168: 556, 169: 191, 170: 333, 171:
    556, 172: 333, 173: 333, 174: 500, 175: 500, 177: 556, 178: 556, 179: 556, 180: 278, 182: 537, 183: 350,
    184: 222, 185: 333, 186: 333, 187: 556, 188: 1000, 189: 1000, 191: 611, 193: 333, 194: 333, 195: 333, 196:
    333, 197: 333, 198: 333, 199: 333, 200: 333, 202: 333, 203: 333, 205: 333, 206: 333, 207: 333, 208: 1000,
    225: 1000, 227: 370, 232: 556, 233: 778, 234: 1000, 235: 365, 241: 889, 245: 278, 248: 222, 249: 611, 250:
    944, 251: 611})
_HELV_BOLD = ((
    278, 333, 474, 556, 556, 889, 722, 278, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556,
    556, 556, 556, 556, 556, 333, 333, 584, 584, 584, 611, 975, 722, 722, 722, 722, 667, 611, 778, 722, 278,
    556, 722, 611, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584,
    556, 278, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611, 611, 611, 389, 556,
    333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584), {
    161: 333, 162: 556, 163: 556, 164: 167, 165: 556, 166: 556, 167: 556, 168: 556, 169: 238, 170: 500, 171:
    556, 172: 333, 173: 333, 174: 611, 175: 611, 177: 556, 178: 556, 179: 556, 180: 278, 182: 556, 183: 350,
    184: 278, 185: 500, 186: 500, 187: 556, 188: 1000, 189: 1000, 191: 611, 193: 333, 194: 333, 195: 333, 196:
    333, 197: 333, 198: 333, 199: 333, 200: 333, 202: 333, 203: 333, 205: 333, 206: 333, 207: 333, 208: 1000,
    225: 1000, 227: 370, 232: 611, 233: 778, 234: 1000, 235: 365, 241: 889, 245: 278, 248: 278, 249: 611, 250:
    944, 251: 611})


def char_widths(bold=False):
    k = "b" if bold else "r"
    if k not in _WIDTHS:
        _WIDTHS[k] = _load_afm("phvb8a.afm" if bold else "phvr8a.afm")
    return _WIDTHS[k]


_FONT_WIDTH = contextvars.ContextVar("schematic_font_width", default=1.0)


SCRIPT = re.compile(r"([\^_])\{([^{}]*)\}")      # "NH_{4}^{+}": a subscript and a superscript
SCRIPT_SIZE = 0.68


def plain(text):
    """The text without its sub- and superscript marks."""
    return SCRIPT.sub(r"\2", str(text))


def measure(text, size, bold=False):
    """The width in pt of one line of text at this size: Helvetica metrics, times the width of the style's font
    relative to Helvetica (Style.font_width; Inter runs about 7% wider), which a Doc sets when it is made.
    Sub- and superscripts ("T_{FH}", "Ca^{2+}") count at their smaller size."""
    w = char_widths(bold)
    avg = 0.61 if bold else 0.56
    text = str(text)
    if "{" in text and SCRIPT.search(text):
        tot, pos = 0.0, 0
        for m in SCRIPT.finditer(text):
            tot += measure(text[pos:m.start()], size, bold) + measure(m.group(2), size * SCRIPT_SIZE, bold)
            pos = m.end()
        return tot + measure(text[pos:], size, bold)
    return sum(w.get(ch, avg if ord(ch) < 0x2E80 else 1.0) for ch in text) * size * _FONT_WIDTH.get()


def _scripts(line, size):
    """A line as SVG: its sub- and superscripts as smaller, shifted tspans, the baseline restored after each."""
    if "{" not in line or not SCRIPT.search(line):
        return esc(line)
    out, pos = [], 0
    for m in SCRIPT.finditer(line):
        out.append(esc(line[pos:m.start()]))
        dy = -size * .36 if m.group(1) == "^" else size * .2
        out.append(f'<tspan dy="{f(dy)}" font-size="{f(size * SCRIPT_SIZE)}">{esc(m.group(2))}</tspan>'
                   f'<tspan dy="{f(-dy)}">\u200b</tspan>')
        pos = m.end()
    out.append(esc(line[pos:]))
    return "".join(out)


_SUFFIX = ("genesis", "graphy", "fection", "scopy", "metry", "lysis", "plasm", "cytes", "cyte", "blast", "somes",
           "some", "ation", "ition", "tion", "sion", "ment", "ling", "ning", "ting", "ring", "ness", "logy", "ical",
           "ase", "ing")
_PREFIX = ("trans", "organo", "chromato", "micro", "macro", "immuno", "electro", "phospho", "inter", "intra", "multi",
           "poly", "neuro", "cardio", "hepato", "hetero", "homo", "hyper", "hypo", "super", "under", "over", "anti",
           "auto", "endo", "exo", "cyto", "bio", "sub", "pre", "post", "non", "co", "de", "re")


def _hyphen_at(word, fits):
    """Where to hyphenate a long ordinary word, among the places that fit: before a common ending, after a common
    prefix, between two consonants after a vowel, before a consonant-vowel pair; the latest such place."""
    low = word.lower()
    v = "aeiouy"
    for group in ([len(word) - len(x) for x in _SUFFIX if low.rstrip(".,;:)").endswith(x)],
                  [len(x) for x in _PREFIX if low.startswith(x)],
                  [i for i in fits if low[i - 2] in v and low[i - 1] not in v and low[i] not in v],
                  [i for i in fits if low[i - 1] in v and low[i] not in v and low[i + 1] in v]):
        ok = [i for i in group if i in fits]
        if ok:
            return max(ok)
    return max(fits)


def _pieces(word, max_w, size, bold):
    """A word too long for a line, cut after its hyphens, slashes or underscores (pLV-EF1a-mScarlet-…); failing
    that an ordinary long word is hyphenated, and anything else is left whole."""
    if measure(word, size, bold) <= max_w:
        return [word]
    parts = [p for p in re.split(r"(?<=[-/_])", word) if p]
    out, cur = [], ""
    for p in parts:
        if cur and measure(cur + p, size, bold) > max_w:
            out.append(cur)
            cur = p
        else:
            cur += p
    out.append(cur)
    fixed = []
    for p in out:
        # a piece still too long: a long ordinary word takes a hyphen (organo-genesis); a name, a symbol or a
        # number (mTORC1, OXPHOS, IS605) is never cut, and runs past the line instead
        # (figure labels are not hyphenated in the journals: a word up to a third too long stays whole, and the
        # text that holds it is set a little smaller; only a word that could never fit is cut)
        while measure(p, size, bold) > max_w * 1.35 and len(p) >= 10 and re.fullmatch(r"[A-Za-z]?[a-z]+[.,;:)]?", p):
            fits = [i for i in range(4, len(p) - 3) if measure(p[:i] + "-", size, bold) <= max_w]
            if not fits:
                break
            i = _hyphen_at(p, fits)
            fixed.append(p[:i] + "-")
            p = p[i:]
        fixed.append(p)
    return fixed


def wrap(text, max_w, size, bold=False):
    """Lines of at most max_w pt, broken at spaces (an explicit newline always breaks); a single word longer than a
    line is cut after its hyphens or slashes."""
    out = []
    for para in str(text).split("\n"):
        words, line = [], ""
        for w in para.split(" "):
            words.extend(_pieces(w, max_w, size, bold))
        for w in words:
            t = (line + " " + w).strip()
            if line and measure(t, size, bold) > max_w:
                out.append(line)
                line = w
            else:
                line = t
        out.append(line)
    return out


def text_block(lines, size, lh=1.18):
    return max((measure(l, size) for l in lines), default=0), size * lh * len(lines)


# ------------------------------------------------------------------ the document
class Doc:
    """An SVG document under construction: defs (gradients, markers, filters) shared by every element, layers in
    drawing order, and the boxes of every placed element (for the editor's hit-testing and the checks)."""

    def __init__(self, style, w, h):
        self.style = S.get(style)
        _FONT_WIDTH.set(self.style.font_width)
        self.w, self.h = float(w), float(h)
        self.defs = {}
        self.layers = []                     # [(id, label, [svg strings])]
        self._layer = {}
        self.boxes = {}                      # element id -> {x, y, w, h, kind, label}
        self.texts = []                      # (id, x, y, w, h, size) for overlap and size checks
        self.moved = set()                   # ids whose hand moves the layout applied itself
        self.flat = False                    # True: gradients drawn as flat colour (maps, where shading reads as noise)
        self.proposed = False                # True: shapes are drawn as proposed (a dashed outline round a pale fill)
        self._n = 0

    # layers ---------------------------------------------------------------
    def layer(self, key, label=None):
        if key not in self._layer:
            self._layer[key] = []
            self.layers.append((key, label or key.title(), self._layer[key]))
        return self._layer[key]

    def add(self, layer, svg):
        self.layer(layer).append(svg)

    def uid(self, prefix="u"):
        self._n += 1
        return f"{prefix}{self._n}"

    def box(self, eid, x, y, w, h, **kw):
        self.boxes[eid] = {"x": round(x, 2), "y": round(y, 2), "w": round(w, 2), "h": round(h, 2), **kw}

    # paints ---------------------------------------------------------------
    def gradient(self, color, kind="radial"):
        st = self.style
        key = f"g-{kind}-{color.lstrip('#')}"
        if key not in self.defs:
            hi, lo = S.lighter(color, 0.45), S.darker(color, 0.12)
            if kind == "radial":
                self.defs[key] = (f'<radialGradient id="{key}" cx="0.38" cy="0.32" r="0.75">'
                                  f'<stop offset="0" stop-color="{hi}"/><stop offset="0.55" stop-color="{color}"/>'
                                  f'<stop offset="1" stop-color="{lo}"/></radialGradient>')
            else:
                self.defs[key] = (f'<linearGradient id="{key}" x1="0" y1="0" x2="0" y2="1">'
                                  f'<stop offset="0" stop-color="{hi}"/><stop offset="1" stop-color="{lo}"/>'
                                  f'</linearGradient>')
        del st
        return f"url(#{key})"

    def cel(self, color):
        """Two flat tones with a hard edge between them: the colour, and a shadow band of its own hue across the
        lower right (the light from the upper left), as the toon elements are shaded. Flat, never glossy."""
        key = f"cel-{color.lstrip('#').upper()}"
        if key not in self.defs:
            lo = S.tone(color, -0.055 if S.luminance(self.style.bg) > 0.4 else -0.045, chroma=1.05)
            self.defs[key] = (f'<linearGradient id="{key}" x1="0.15" y1="0" x2="0.85" y2="1">'
                              f'<stop offset="0" stop-color="{color}"/><stop offset="0.62" stop-color="{color}"/>'
                              f'<stop offset="0.62" stop-color="{lo}"/><stop offset="1" stop-color="{lo}"/>'
                              f'</linearGradient>')
        return f"url(#{key})"

    def shadow_filter(self):
        if "f-shadow" not in self.defs:
            self.defs["f-shadow"] = ('<filter id="f-shadow" x="-30%" y="-30%" width="160%" height="170%">'
                                     '<feGaussianBlur in="SourceAlpha" stdDeviation="1.6"/>'
                                     '<feOffset dy="1.4" result="b"/><feComponentTransfer><feFuncA type="linear" '
                                     'slope="0.28"/></feComponentTransfer><feMerge><feMergeNode/>'
                                     '<feMergeNode in="SourceGraphic"/></feMerge></filter>')
        return "url(#f-shadow)"

    def blur_filter(self, sd):
        key = f"f-blur-{f(sd).replace('.', '_')}"
        if key not in self.defs:
            self.defs[key] = (f'<filter id="{key}" x="-50%" y="-50%" width="200%" height="200%">'
                              f'<feGaussianBlur stdDeviation="{f(sd)}"/></filter>')
        return f"url(#{key})"

    def paint(self, color, kind="radial", stroke_scale=1.0, fill_alpha=None):
        """fill/stroke attributes for a shape of this colour in the style's fill mode. While doc.proposed is set
        the shape is drawn as proposed instead, in every style: a pale flat fill and a dashed, heavier outline."""
        st = self.style
        mode = st.fill
        if self.proposed:
            return self._proposed_paint(color, stroke_scale, fill_alpha)
        if mode in ("gradient", "cel") and self.flat:
            mode = "flat"
        if mode == "none":
            fill = "none" if fill_alpha is None else st.bg
        elif mode == "gradient":
            fill = self.gradient(color, kind)
        elif mode == "cel":
            fill = self.cel(color)
        elif mode == "tint":
            fill = S.mix(color, st.bg, max(st.tint, 0.35))
        else:
            fill = color
        if st.outline == "none" or st.stroke <= 0:
            stroke, sw = "none", 0
        elif st.outline == "ink" or mode == "none":
            stroke, sw = (color if mode == "none" and st.key != "line" else (st.edge or st.ink)), st.stroke
        elif st.outline == "tone":
            stroke, sw = S.edge_tone(color), st.stroke
        else:
            stroke, sw = S.darker(color, 0.38), st.stroke
        a = f'fill="{fill}"'
        if fill_alpha is not None and fill != "none":
            a += f' fill-opacity="{f(fill_alpha)}"'
        if stroke != "none":
            a += f' stroke="{stroke}" stroke-width="{f(sw * stroke_scale)}" stroke-linejoin="round"'
        return a

    def proposed_edge(self, color):
        """The colour of a proposed shape's dashed outline: its own colour, darkened on a light ground."""
        st = self.style
        if st.fill == "none" and st.outline == "ink":
            return st.ink
        return S.darker(color, 0.42) if S.luminance(st.bg) > 0.4 else S.lighter(color, 0.15)

    def proposed_fill(self, color):
        return S.mix(color, self.style.bg, self.style.proposed_tint)

    def _proposed_paint(self, color, stroke_scale=1.0, fill_alpha=None):
        st = self.style
        if st.fill == "none":
            fill = "none" if fill_alpha is None else st.bg
        else:
            fill = self.proposed_fill(color)
        sw = max(st.stroke, 0.5) * st.proposed_stroke * min(stroke_scale, 1.0)
        a = f'fill="{fill}"'
        if fill_alpha is not None and fill != "none" and fill_alpha < 1:
            a += f' fill-opacity="{f(fill_alpha)}"'
        return a + (f' stroke="{self.proposed_edge(color)}" stroke-width="{f(sw)}" stroke-linejoin="round" '
                    f'stroke-dasharray="{st.dash}"')

    def line_paint(self, color=None, w=None, dash=None):
        st = self.style
        a = f'fill="none" stroke="{color or st.ink}" stroke-width="{f(w if w is not None else st.line)}" ' \
            f'stroke-linecap="round" stroke-linejoin="round"'
        if dash:
            a += f' stroke-dasharray="{dash}"'
        return a

    # text -----------------------------------------------------------------
    def text(self, x, y, s, size=None, anchor="middle", weight=None, color=None, eid=None, family=None,
             italic=False, max_w=None, baseline="middle", cls="sc-label", lh=1.18, halo=None):
        """Text at (x, y): y is the block's middle (baseline='middle') or its first baseline ('alphabetic')."""
        st = self.style
        size = size or st.font_size
        lines = wrap(s, max_w, size, weight == "bold") if max_w else str(s).split("\n")
        if max_w and lines:             # a word a little too long for the line: the block set smaller, not cut
            widest = max(measure(ln, size, weight == "bold") for ln in lines)
            if widest > max_w + .5:
                size *= max(.72, max_w / widest)
        n = len(lines)
        step = size * lh
        if baseline == "middle":
            y0 = y - (n - 1) * step / 2 + size * 0.35
        elif baseline == "top":         # y is the top of the block
            y0 = y + size * 0.82
        else:
            y0 = y
        attrs = (f'font-family="{esc(family or st.font)}" font-size="{f(size)}" fill="{color or st.ink}" '
                 f'text-anchor="{anchor}"')
        if weight and weight != "normal":
            attrs += f' font-weight="{weight}"'
        if italic:
            attrs += ' font-style="italic"'
        if halo:                        # a soft outline behind the letters, for text over a pattern or a line
            attrs += (f' stroke="{halo}" stroke-width="{f(size * .3)}" stroke-linejoin="round" '
                      f'paint-order="stroke"')
        idattr = f' id="{esc(eid)}"' if eid else ""
        if n == 1:
            body = _scripts(lines[0], size)
        else:
            body = "".join(f'<tspan x="{f(x)}" dy="{f(0 if i == 0 else step)}">{_scripts(l, size)}</tspan>'
                           for i, l in enumerate(lines))
        w = max(measure(l, size, weight == "bold") for l in lines) if lines else 0
        x0 = x - w / 2 if anchor == "middle" else (x - w if anchor == "end" else x)
        self.texts.append((eid or "", x0, y0 - size * 0.8, w, step * n, size))
        return f'<text class="{cls}"{idattr} x="{f(x)}" y="{f(y0)}" {attrs}>{body}</text>'

    # arrows ---------------------------------------------------------------
    def marker(self, kind, color):
        """An arrowhead marker: arrow (the style's head), tbar (inhibition), dot (binding), circle (catalysis)."""
        st = self.style
        key = f"m-{kind}-{st.arrow_head}-{color.lstrip('#')}"
        if key in self.defs:
            return f"url(#{key})"
        s = st.arrow_size
        if kind == "tbar":
            body = f'<path d="M0,{f(-s * .8)} L0,{f(s * .8)}" stroke="{color}" stroke-width="{f(st.line * 1.6)}" ' \
                   f'stroke-linecap="round"/>'
            vb = (-s, -s, 2 * s, 2 * s)
            ref = 0
        elif kind == "dot":
            body = f'<circle cx="0" cy="0" r="{f(s * .38)}" fill="{color}"/>'
            vb, ref = (-s, -s, 2 * s, 2 * s), 0
        elif kind == "circle":
            body = f'<circle cx="0" cy="0" r="{f(s * .42)}" fill="{st.bg}" stroke="{color}" ' \
                   f'stroke-width="{f(st.line)}"/>'
            vb, ref = (-s, -s, 2 * s, 2 * s), s * .42
        elif st.arrow_head == "open":
            body = f'<path d="M{f(-s)},{f(-s * .55)} L0,0 L{f(-s)},{f(s * .55)}" fill="none" stroke="{color}" ' \
                   f'stroke-width="{f(st.line)}" stroke-linecap="round" stroke-linejoin="round"/>'
            vb, ref = (-s * 1.2, -s, s * 1.4, 2 * s), 0
        elif st.arrow_head == "chevron":
            body = f'<path d="M{f(-s)},{f(-s * .6)} L0,0 L{f(-s)},{f(s * .6)} L{f(-s * .62)},0 Z" fill="{color}"/>'
            vb, ref = (-s * 1.2, -s, s * 1.4, 2 * s), 0
        else:
            body = f'<path d="M{f(-s)},{f(-s * .48)} L0,0 L{f(-s)},{f(s * .48)} Z" fill="{color}"/>'
            vb, ref = (-s * 1.2, -s, s * 1.4, 2 * s), 0
        self.defs[key] = (f'<marker id="{key}" viewBox="{" ".join(f(v) for v in vb)}" refX="{f(ref)}" refY="0" '
                          f'markerWidth="{f(vb[2])}" markerHeight="{f(vb[3])}" markerUnits="userSpaceOnUse" '
                          f'orient="auto-start-reverse">{body}</marker>')
        return f"url(#{key})"

    # the document ------------------------------------------------------------
    def render(self, spec=None, title=None, w_mm=None):
        st = self.style
        w_mm = w_mm or self.w / PT_PER_MM
        h_mm = w_mm * self.h / self.w
        meta = ""
        if spec is not None:
            meta = (f'<metadata id="bioanalyst-schematic"><![CDATA[{json.dumps(spec, ensure_ascii=False)}]]>'
                    f'</metadata>')
        defs = f"<defs>{''.join(self.defs.values())}</defs>" if self.defs else ""
        layers = "".join(
            f'<g id="layer-{esc(k)}" inkscape:groupmode="layer" inkscape:label="{esc(lbl)}">{"".join(items)}</g>'
            for k, lbl, items in self.layers if items)
        t = f"<title>{esc(title)}</title>" if title else ""
        return (f'<svg xmlns="http://www.w3.org/2000/svg" '
                f'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
                f'width="{f(w_mm)}mm" height="{f(h_mm)}mm" viewBox="0 0 {f(self.w)} {f(self.h)}" '
                f'class="sc-doc" data-style="{esc(st.key)}">{t}{meta}{defs}'
                f'<rect id="background" x="0" y="0" width="{f(self.w)}" height="{f(self.h)}" fill="{st.bg}"/>'
                f'{layers}</svg>')


def spec_from_svg(text):
    """The spec kept in an exported schematic's <metadata>, or None."""
    m = re.search(r'<metadata id="bioanalyst-schematic"><!\[CDATA\[(.*?)\]\]></metadata>', text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except ValueError:
        return None


# ------------------------------------------------------------------ path helpers
def curve_path(p0, p1, bend=0.3, start_dir=None, end_dir=None):
    """A smooth cubic from p0 to p1. With directions (unit vectors) the curve leaves and arrives along them."""
    (x0, y0), (x1, y1) = p0, p1
    d = math.hypot(x1 - x0, y1 - y0) or 1
    k = d * max(bend, 0.0001) * 0.9
    if start_dir is None:
        start_dir = ((x1 - x0) / d, (y1 - y0) / d)
    if end_dir is None:
        end_dir = ((x1 - x0) / d, (y1 - y0) / d)
    c1 = (x0 + start_dir[0] * k, y0 + start_dir[1] * k)
    c2 = (x1 - end_dir[0] * k, y1 - end_dir[1] * k)
    return f"M{f(x0)},{f(y0)} C{f(c1[0])},{f(c1[1])} {f(c2[0])},{f(c2[1])} {f(x1)},{f(y1)}"


def rounded_rect(x, y, w, h, r):
    r = max(0, min(r, w / 2, h / 2))
    return f'x="{f(x)}" y="{f(y)}" width="{f(w)}" height="{f(h)}" rx="{f(r)}"'
