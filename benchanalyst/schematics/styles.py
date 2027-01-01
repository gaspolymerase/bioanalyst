"""Schematic styles: every colour, line weight, corner, font and arrowhead a schematic uses, as data.

A style is a set of tokens. The glyphs (glyphs.py) and the layouts never name a colour or a width; they ask the style
for a role ("receptor", "nucleus", "activate") or a token ("stroke", "radius"). Changing the style redraws the same
figure in another look, which is what makes one spec usable for a talk, a paper and a poster.

    STYLES                       the built-in styles, in the order the picker shows them
    get(key | dict) -> Style     a style by key, or a user style (a dict of tokens over a base)
    public() -> [ {key, name, use, tokens} ]

Roles (the palette keys every style fills): protein, receptor, ligand, kinase, enzyme, tf, antibody, gene, dna, rna,
small_molecule, drug, lipid, cell, cell_2, cell_3, nucleus, organelle, mitochondrion, membrane, pathogen, organism,
tissue, equipment, liquid, accent, accent_2, activate, inhibit, neutral, highlight.

Roles of an argument (what a thing is in the claim, not what molecule it is): subject (the new thing the figure is
about), reference (the known thing it is compared with), control, third (one more thing worth marking). A palette
that does not name them gets accent, accent_2, neutral and highlight.

Sources: the journal styles follow what the journals' own figure guides ask (sans-serif 5-7 pt, lines at least
0.25-0.5 pt, colour-blind-safe colours, no shadows in data figures). "Conjecture" is measured from the 270 figures of
Anthropic's Claude Conjectures catalog (docs/SCHEMATICS-DESIGN-STUDY.md): four hues on white (orange for the subject,
blue for the reference, warm greys for context and controls, yellow for a third thing), flat fills, one dark-grey
outline, Inter throughout, and nothing bold but a panel letter. Its sizes are the figures' own at half scale (their
15-unit labels are 7.5 pt here). Every style draws a proposed thing the way those figures do: a dashed, heavier
outline round a pale fill (Doc.paint with doc.proposed set).
"""

import math
from dataclasses import dataclass, field
from functools import lru_cache

ROLES = ("protein", "receptor", "ligand", "kinase", "enzyme", "tf", "antibody", "gene", "dna", "rna",
         "small_molecule", "drug", "lipid", "cell", "cell_2", "cell_3", "nucleus", "organelle", "mitochondrion",
         "membrane", "pathogen", "organism", "tissue", "equipment", "liquid", "accent", "accent_2", "activate",
         "inhibit", "neutral", "highlight")
ARGUMENT_ROLES = {"subject": "accent", "reference": "accent_2", "control": "neutral", "third": "highlight"}

SANS = "Helvetica Neue, Helvetica, Arial, sans-serif"


@dataclass
class Style:
    key: str
    name: str
    use: str
    bg: str = "#FFFFFF"
    ink: str = "#1A1A1A"                 # text, outlines
    muted: str = "#6B6B6B"               # secondary text, axes, leader lines
    rule: str = "#D9D9D9"                # hairlines, compartment fills' edges
    font: str = SANS
    title_font: str = SANS
    font_width: float = 1.0              # how wide the font runs next to Helvetica (Inter: 1.07)
    font_size: float = 7.0               # pt: the label size (journals: 5-7 pt at print size)
    title_size: float = 9.0
    small_size: float = 6.0
    label_weight: str = "normal"
    title_weight: str = "bold"
    case: str = "sentence"               # sentence | upper | as_is (labels only; gene and protein names never change)
    stroke: float = 0.75                 # pt: glyph outlines
    line: float = 0.75                   # pt: arrows, connectors
    radius: float = 3.0                  # pt: box corners
    fill: str = "tint"                   # flat | tint | cel (two flat tones) | gradient | none (outline only)
    tint: float = 0.0                    # 0-1: mix the role colour with the background (tint mode)
    outline: str = "darker"              # darker (the fill, darker) | tone (its own hue, darker) | ink | none
    edge: str = ""                       # with outline "ink": the outline colour, when it is not the ink
    shadow: bool = False
    highlight: bool = False              # a soft specular highlight on round glyphs (3-D looks)
    arrow_head: str = "filled"           # filled | open | chevron
    arrow_size: float = 4.0              # pt
    curve: float = 0.35                  # 0 straight .. 1 very curved relation arrows
    flow_arrow: str = "line"             # line | block: how the steps of a workflow are joined (a block arrow is a
                                         # fat grey arrow that carries the step's caption, e.g. "4 days")
    step_number: str = "plain"           # plain | circle | badge | none: how the steps of a workflow are numbered
                                         # (circle: a ringed number; badge: white on a filled disc)
    ground: str = ""                     # the page of a graphical abstract, when it is tinted and not the background
    panel_case: str = "lower"            # lower | upper: panel letters (a, b, c or A, B, C)
    card: str = "tint"                   # tint | outline | plain: what holds a stage or a panel (a tinted box
    #                                      with a coloured header; a white box with a thin grey keyline; nothing)
    dash: str = "3 2"                    # proposed things: hypothesised steps, predicted parts
    proposed_tint: float = 0.72          # a proposed shape's fill: its colour mixed this far toward the background
    proposed_stroke: float = 1.5         # and its dashed outline, this many times the usual weight
    compartment_fill: float = 0.08       # how strongly compartments are tinted
    bold_steps: bool = False             # workflow step names in bold (the graphical-abstract manner)
    palette: dict = field(default_factory=dict)
    soft: bool = True                    # colour names and elements' own colours drawn soft (False: "classic")

    @property
    def dark(self):
        """A dark ground (light drawings on it): decided by the ground's colour, not by the style's name."""
        return luminance(self.bg) < 0.2

    def color(self, role, default=None):
        c = self.palette.get(role) or self.palette.get(ARGUMENT_ROLES.get(role, ""))
        return c or self.palette.get(default or "neutral") or self.ink

    def tokens(self):
        return {k: getattr(self, k) for k in self.__dataclass_fields__ if k not in ("key", "name", "use")}


# ------------------------------------------------------------------ the palettes
_OKABE = {"orange": "#E69F00", "sky": "#56B4E9", "green": "#009E73", "yellow": "#F0E442", "blue": "#0072B2",
          "vermillion": "#D55E00", "purple": "#CC79A7"}

_NATURE = {   # Nature: a few saturated hues on small things, pale tints on large ones, light grey for context
    "protein": "#27AAE1", "receptor": "#1C75BC", "ligand": "#F7931E", "kinase": "#8E5BA8", "enzyme": "#00A99D",
    "tf": "#BE1E2D", "antibody": "#8A8A8A", "gene": "#3A3A3A", "dna": "#1C75BC", "rna": "#EC008C",
    "small_molecule": "#F7931E", "drug": "#BE1E2D", "lipid": "#E8D5B0", "cell": "#E1F3FF", "cell_2": "#FFE7C9",
    "cell_3": "#DDEFD3", "nucleus": "#CFD5ED", "organelle": "#CFE7DB", "mitochondrion": "#F9C9A0",
    "membrane": "#D9D9D9", "pathogen": "#8DC63F", "organism": "#B1B1B1", "tissue": "#F3CFCF",
    "equipment": "#E7E7E7", "liquid": "#BFE3F5", "accent": "#BE1E2D", "accent_2": "#1C75BC", "activate": "#111111",
    "inhibit": "#BE1E2D", "neutral": "#B1B1B1", "highlight": "#FFDB0F",
    "subject": "#BE1E2D", "reference": "#1C75BC", "control": "#D5D5D5", "third": "#F7931E"}

_CONJECTURE = {   # measured on the Claude Conjectures figures: orange, blue, warm greys, yellow, and their pale tints
    "protein": "#557795", "receptor": "#37556E", "ligand": "#E08057", "kinase": "#3F4A9A", "enzyme": "#5F8A3A",
    "tf": "#E08057", "antibody": "#87867F", "gene": "#4D4C48", "dna": "#557795", "rna": "#E08057",
    "small_molecule": "#F0D174", "drug": "#E08057", "lipid": "#F0D174", "cell": "#F0EEE6", "cell_2": "#FADFCE",
    "cell_3": "#CBD9E5", "nucleus": "#DEDCD1", "organelle": "#F8F0C9", "mitochondrion": "#FADFCE",
    "membrane": "#D1CFC5", "pathogen": "#5F8A3A", "organism": "#87867F", "tissue": "#FADFCE",
    "equipment": "#D1CFC5", "liquid": "#CBD9E5", "accent": "#E08057", "accent_2": "#557795", "activate": "#4D4C48",
    "inhibit": "#7B3C20", "neutral": "#87867F", "highlight": "#F0D174",
    "subject": "#E08057", "reference": "#557795", "control": "#DEDCD1", "third": "#F0D174"}

_CELL = {   # Cell, the main journal: 50 papers' graphical abstracts and model figures (the blue family leads; brick,
    # purple, gold and olive carry the conditions; grey is structural)
    "protein": "#537ABC", "receptor": "#393987", "ligand": "#CE8D37", "kinase": "#7B32AA", "enzyme": "#397B6F",
    "tf": "#9E3432", "antibody": "#5E6E8F", "gene": "#2B2B2B", "dna": "#A5825A", "rna": "#579549",
    "small_molecule": "#E0B565", "drug": "#C461D7", "lipid": "#F1E7C8", "cell": "#C3D1EF", "cell_2": "#E0BCB7",
    "cell_3": "#CFDDB5", "nucleus": "#BDB6DC", "organelle": "#E3D6A8", "mitochondrion": "#D1A56D",
    "membrane": "#BEBEBE", "pathogen": "#BB5B58", "organism": "#A3A3A3", "tissue": "#E0BCB7",
    "equipment": "#B8BEC8", "liquid": "#C3D1EF", "accent": "#9E3432", "accent_2": "#393987", "activate": "#1A1A1A",
    "inhibit": "#9E3432", "neutral": "#A3A3A3", "highlight": "#E8C24F",
    "subject": "#9E3432", "reference": "#393987", "control": "#C9CCD3", "third": "#CE8D37"}

_SCIENCE = {   # Science: pale fills, grey for context, one saturated colour for the thing the figure is about
    "protein": "#96C8D2", "receptor": "#8A96C6", "ligand": "#F0C08A", "kinase": "#B3A0C4", "enzyme": "#A9D69E",
    "tf": "#ECB48B", "antibody": "#8A8A8A", "gene": "#4D4D4D", "dna": "#424E96", "rna": "#C5181D",
    "small_molecule": "#E2AB26", "drug": "#EA7E2A", "lipid": "#F6DEBA", "cell": "#D2EAAE", "cell_2": "#C6D2EA",
    "cell_3": "#EABABA", "nucleus": "#B4BCD8", "organelle": "#D2DEEA", "mitochondrion": "#F1D0C1",
    "membrane": "#CFCFCF", "pathogen": "#F0C08A", "organism": "#B5B5B5", "tissue": "#F6C6C6",
    "equipment": "#D6D6D6", "liquid": "#C6E2F3", "accent": "#EA7E2A", "accent_2": "#424E96", "activate": "#1A1A1A",
    "inhibit": "#C5181D", "neutral": "#BABABA", "highlight": "#F2D43D",
    "subject": "#EA7E2A", "reference": "#424E96", "control": "#CFCFCF", "third": "#E2AB26"}

_FLAT = {   # hue ramps in OKLCH at the lightness tiers good figures use: pale L .93, light .865, mid .775, deep .60
    # (docs/SCHEMATICS-DESIGN-STUDY.md, "Colour"). Cells and compartments light, organelles mid, molecules deep.
    "protein": "#4683C5", "receptor": "#7974C5", "ligand": "#D98941", "kinase": "#916CB9", "enzyme": "#009690",
    "tf": "#BD6251", "antibody": "#7A8189", "gene": "#494E53", "dna": "#DCAA82", "rna": "#439458",
    "small_molecule": "#CDB27A", "drug": "#B26191", "lipid": "#F3E8D3", "cell": "#B9D6F6", "cell_2": "#F5C6BC",
    "cell_3": "#BADDC0", "nucleus": "#C2A9DF", "organelle": "#E3D1AA", "mitochondrion": "#DCAA82",
    "membrane": "#B1B6BC", "pathogen": "#BD605F", "organism": "#B1B6BC", "tissue": "#F3C4CE",
    "equipment": "#CFD3D7", "liquid": "#AEDAF0", "accent": "#BD605F", "accent_2": "#4683C5", "activate": "#33363A",
    "inhibit": "#BD605F", "neutral": "#B1B6BC", "highlight": "#CDB27A",
    "subject": "#BD605F", "reference": "#4683C5", "control": "#CFD3D7", "third": "#CDB27A"}

_LINE = {k: "#1A1A1A" for k in ROLES}
_LINE.update({"accent": "#D55E00", "inhibit": "#D55E00", "highlight": "#D55E00", "neutral": "#8A8A8A",
              "subject": "#D55E00", "reference": "#1A1A1A", "control": "#C4C4C4", "third": "#8A8A8A"})

_DARK = {
    "protein": "#7FB8F0", "receptor": "#5B9BE0", "ligand": "#FFC15E", "kinase": "#B39DF2", "enzyme": "#5ED1B8",
    "tf": "#FF8A6B", "antibody": "#B8C1CC", "gene": "#E8E8E8", "dna": "#7FB8F0", "rna": "#FF8A6B",
    "small_molecule": "#FFC15E", "drug": "#FF8A6B", "lipid": "#E9C77B", "cell": "#2F4C6E", "cell_2": "#6E4A2F",
    "cell_3": "#2F6E4A", "nucleus": "#4E3F74", "organelle": "#3F6E4E", "mitochondrion": "#8A4636",
    "membrane": "#C9A253", "pathogen": "#8BD86A", "organism": "#8C96A3", "tissue": "#7A4A55",
    "equipment": "#6F7F90", "liquid": "#4F86B8", "accent": "#FF8A6B", "accent_2": "#7FB8F0", "activate": "#E8E8E8",
    "inhibit": "#FF6B6B", "neutral": "#8C96A3", "highlight": "#FFD166",
    "subject": "#FF8A6B", "reference": "#7FB8F0", "control": "#5A6470", "third": "#FFC15E"}

STYLES = {
    "conjecture": Style(
        "conjecture", "Conjecture", "Flat fills in four hues on white, one dark-grey outline, nothing bold: a claim "
        "and its evidence",
        bg="#FFFFFF", ink="#1F1E1D", muted="#5E5D59", rule="#D1CFC5", edge="#4D4C48",
        font="Inter, Helvetica Neue, Arial, sans-serif", title_font="Inter, Helvetica Neue, Arial, sans-serif",
        font_width=1.07, font_size=7.5, title_size=9.5, small_size=7, title_weight="normal", stroke=0.5, line=0.5,
        radius=1.5,
        fill="flat", outline="ink", arrow_head="filled", arrow_size=3.6, curve=0.3, dash="2 1.5",
        compartment_fill=0.0, palette=_CONJECTURE),
    "nature": Style(
        "nature", "Nature", "Flat colour, one black hairline for outlines and arrows, plain 7 pt labels, colour "
        "rationed to a few hues: a panel in a two-column paper",
        ink="#111111", muted="#6B6B6B", rule="#D5D5D5", font_size=7, title_size=8, small_size=6, stroke=0.45,
        line=0.5, radius=2, fill="flat", outline="ink", arrow_head="filled", arrow_size=3.2, curve=0.3,
        compartment_fill=0.5, card="plain", step_number="none", title_weight="normal", palette=_NATURE),
    "cell": Style(
        "cell", "Cell", "Two flat tones (a shadow band) on a pale tinted page, bold headings, numbered badges: "
        "Cell's graphical abstracts and models",
        ink="#1A1A1A", muted="#5F6670", rule="#C4C8D0", font_size=8, title_size=10, small_size=6.8, stroke=0.6,
        line=0.9, radius=5, fill="cel", outline="darker", highlight=False, arrow_head="filled", arrow_size=4.6,
        curve=0.35, step_number="badge", panel_case="upper", ground="#EDF3F9", compartment_fill=0.12,
        bold_steps=True, palette=_CELL),
    "science": Style(
        "science", "Science", "Pale flat fills with thin outlines, grey block arrows, one strong colour: a compact "
        "panel beside the data",
        ink="#111111", muted="#666666", rule="#D9D9D9", font_size=6.5, title_size=7.5, small_size=5.8, stroke=0.45,
        line=0.55, radius=2, fill="flat", outline="darker", arrow_head="filled", arrow_size=3.2, curve=0.2,
        flow_arrow="line", step_number="none", panel_case="upper", compartment_fill=0.06, card="outline",
        palette=_SCIENCE),
    "flat": Style(
        "flat", "Flat", "Flat colour in clean hue ramps, each outline its fill's own hue made darker, no gloss: "
        "models and graphical abstracts in the manner of the best-drawn journal figures",
        ink="#23262A", muted="#62676D", rule="#D3D7DC", font_size=7.5, title_size=9.5, small_size=6.5, stroke=0.6,
        line=0.75, radius=4, fill="flat", outline="tone", highlight=False, arrow_head="filled", arrow_size=4.0,
        curve=0.35, step_number="badge", panel_case="upper", compartment_fill=0.1, palette=_FLAT),
    "line": Style(
        "line", "Line art", "Black outlines without fills and one accent colour: print, methods figures, patents",
        stroke=0.6, line=0.6, radius=2, fill="none", outline="ink", arrow_head="filled", arrow_size=3.4, curve=0.25,
        compartment_fill=0.0, palette=_LINE),
    "soft3d": Style(
        "soft3d", "Soft 3-D", "Volumes in two flat tones, no outline, like a commercial icon set: posters and talks",
        bg="#FFFFFF", font_size=8, title_size=10, stroke=0.0, line=1.0, radius=6, fill="cel", outline="none",
        shadow=False, highlight=False, arrow_head="chevron", arrow_size=5, curve=0.45, compartment_fill=0.14,
        bold_steps=True, palette=_CELL),
    "dark": Style(
        "dark", "Dark", "Soft colours in two flat tones on a near-black ground: talks",
        bg="#0E1116", ink="#ECEFF3", muted="#9AA4B0", rule="#2A313B", font_size=8, title_size=10, stroke=0.6,
        line=0.9, radius=5, fill="cel", outline="darker", highlight=False, arrow_head="filled", arrow_size=4.5,
        curve=0.4, compartment_fill=0.16, palette=_DARK),
}

DEFAULT = "conjecture"


def get(style=None):
    """A Style: a key of STYLES, a Style, or a user style dict {"base": key, "name", "theme", ..tokens, "palette"}."""
    if isinstance(style, Style):
        return style
    if not style:
        return STYLES[DEFAULT]
    if isinstance(style, str):
        return STYLES.get(style) or STYLES[DEFAULT]
    base = STYLES.get(style.get("base") or DEFAULT) or STYLES[DEFAULT]
    tok = base.tokens()
    if str(style.get("theme") or "").lower() in CLASSIC_NAMES:      # the style's own saturated colours, as measured
        tok["palette"] = dict(CLASSIC.get(base.key, base.palette))
        tok["soft"] = False
    elif style.get("theme"):             # a colour theme (themes.py) over the base's palette, then the user's own
        from . import themes
        tok["palette"] = {**base.palette, **themes.palette(style["theme"], dark=base.dark)}
    for k, v in style.items():
        if k == "palette" and isinstance(v, dict):
            tok["palette"] = {**tok["palette"], **{r: c for r, c in v.items() if _is_hex(c)}}
        elif k in tok and v is not None and type(v) in (str, int, float, bool):
            tok[k] = type(tok[k])(v) if isinstance(tok[k], (int, float)) and not isinstance(tok[k], bool) else v
    return Style(style.get("key") or "custom", style.get("name") or "Custom", style.get("use") or "", **tok)


def public():
    return [{"key": s.key, "name": s.name, "use": s.use, "tokens": s.tokens()} for s in STYLES.values()]


# ------------------------------------------------------------------ colour arithmetic
def _is_hex(c):
    return isinstance(c, str) and len(c) == 7 and c[0] == "#" and all(ch in "0123456789abcdefABCDEF" for ch in c[1:])


def rgb(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def hexc(r, g, b):
    return "#%02X%02X%02X" % tuple(max(0, min(255, round(v))) for v in (r, g, b))


def mix(a, b, t):
    """a mixed toward b by t (0: a, 1: b)."""
    ra, rb = rgb(a), rgb(b)
    return hexc(*(x + (y - x) * t for x, y in zip(ra, rb)))


# OKLCH: lightness, chroma and hue as the eye sees them, so a darker or paler tone keeps its hue
def _lin(v):
    v /= 255
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def _gam(v):
    v = 12.92 * v if v <= 0.0031308 else 1.055 * max(v, 0) ** (1 / 2.4) - 0.055
    return max(0.0, min(1.0, v)) * 255


def to_oklch(c):
    r, g, b = (_lin(v) for v in rgb(c))
    l_ = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m_ = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s_ = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    L = 0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_
    a = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
    bb = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
    return L, math.hypot(a, bb), math.degrees(math.atan2(bb, a)) % 360


def from_oklch(L, C, h):
    """The nearest displayable colour: chroma is reduced until it fits, so the hue and lightness hold."""
    for _ in range(24):
        a, b = C * math.cos(math.radians(h)), C * math.sin(math.radians(h))
        l_ = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
        m_ = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
        s_ = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3
        r = 4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_
        g = -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_
        bl = -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_
        if all(-0.001 <= v <= 1.001 for v in (r, g, bl)):
            break
        C *= 0.9
    return hexc(_gam(r), _gam(g), _gam(bl))


def tone(c, dL=0.0, chroma=1.0, L=None):
    """The same hue at another lightness (dL, or an absolute L) and chroma (a factor)."""
    l0, c0, h = to_oklch(c)
    return from_oklch(max(0.0, min(1.0, l0 + dL if L is None else L)), c0 * chroma, h)


def edge_tone(c):
    """The outline of a flat shape: the fill's own hue, darker and a little richer (never mixed with black)."""
    l0, c0, h = to_oklch(c)
    return from_oklch(max(0.18, l0 - 0.24), min(0.2, c0 * 1.15 + 0.012), h)


def darker(c, t=0.35):
    return mix(c, "#000000", t)


def lighter(c, t=0.35):
    return mix(c, "#FFFFFF", t)


def luminance(c):
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(v) for v in rgb(c))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def text_on(fill, style):
    """Ink or the background colour, whichever reads better on this fill."""
    return style.ink if contrast(style.ink, fill) >= contrast(style.bg, fill) else style.bg


REPORTERS = ("gfp", "egfp", "mcherry", "rfp", "tdtomato", "yfp", "cfp", "bfp")
NAMED = {"red": "#D55E00", "orange": "#E69F00", "yellow": "#F0E442", "green": "#009E73", "teal": "#3E9C8C",
         "blue": "#0072B2", "sky": "#56B4E9", "purple": "#7B5EA7", "pink": "#CC79A7", "grey": "#8A8A8A",
         "gray": "#8A8A8A", "black": "#1A1A1A", "white": "#FFFFFF", "brown": "#8C6D46", "gfp": "#3DAA4A",
         "egfp": "#3DAA4A", "mcherry": "#D7263D", "rfp": "#D7263D", "tdtomato": "#E4572E", "yfp": "#E8C547",
         "cfp": "#3FA7D6", "bfp": "#3F5BD6", "clay": "#D97757", "sage": "#788C5D", "olive": "#8A8B4A"}


def resolve_color(c, style, role="neutral"):
    """A colour from a spec: '#hex', a name ('green', 'GFP'), a role ('receptor') or None (the role's)."""
    if not c:
        return style.color(role)
    if _is_hex(c):
        return c.upper()
    k = str(c).strip().lower()
    if k in style.palette:
        return style.palette[k]
    if k in NAMED:                       # a name asks for a hue, so it is drawn soft; a reporter is its own colour
        return soften(NAMED[k], style.dark) if style.soft and k not in REPORTERS else NAMED[k]
    if len(k) == 4 and k[0] == "#":
        return ("#" + "".join(ch * 2 for ch in k[1:])).upper()
    from . import naturals               # a natural colour by name: "blood", "flesh light", "leaf deep"
    nat = naturals.lookup(k)
    if nat:
        return nat
    return style.color(role)


# ------------------------------------------------------------------ soft by default
# The figures the user kept ran at a median top chroma of 0.118; the ten turned down at 0.147, darker, with more
# hues. So each style's colours are drawn soft by default: a colour above SOFT_KEEP (the deepest tones of the soft
# palettes, Conjectures' orange, Cell's brick, sit just under it) keeps its hue and takes SOFT_C, and
# a loud one (above 0.15) also the lightness tier nearest its own (the tiers good figures use, themes.py). Colours already soft, near-black ink and
# a dark style's lightness are left. {"theme": "classic"} draws a style in its measured colours.
SOFT_C = 0.125
SOFT_KEEP = 0.142                        # at or under this a colour is left: the measured deep tones of soft palettes
SOFT_TIERS = (0.60, 0.775, 0.865, 0.93)
CLASSIC_NAMES = ("classic", "vivid", "original", "journal")


SOFT_PURE = 0.88                         # above this share of the most chroma its hue can show, a colour is pure
SOFT_SHARE = 0.78                        # and is brought back to this share


def _shows(L, C, h):
    a, b = C * math.cos(math.radians(h)), C * math.sin(math.radians(h))
    l_ = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3
    return all(-0.001 <= v <= 1.001 for v in (4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_,
                                              -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_,
                                              -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_))


def max_chroma(L, h):
    """The most chroma a screen can show at this lightness and hue (a teal or a yellow runs out long before a red)."""
    lo, hi = 0.0, 0.4
    for _ in range(22):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if _shows(L, mid, h) else (lo, mid)
    return lo


def purity(color):
    """How far toward the edge of what a screen can show a colour sits, 0 (grey) to 1 (as pure as its hue gets)."""
    L, C, h = to_oklch(color)
    return C / max(max_chroma(L, h), 1e-6)


@lru_cache(maxsize=4096)
def soften(color, dark=False, cmax=SOFT_C):
    """A colour drawn soft: one above SOFT_KEEP, or one at the edge of its hue's gamut (a teal at chroma 0.116 is as
    pure as a teal gets), keeps its hue and drops to SOFT_C or SOFT_SHARE of its gamut, whichever is less; a loud one
    also takes the lightness tier nearest its own."""
    if not _is_hex(color):
        return color
    L, C, h = to_oklch(color)
    pure = C > 0.08 and C / max(max_chroma(L, h), 1e-6) > SOFT_PURE
    if C <= max(cmax, SOFT_KEEP) and not pure:
        return color
    if not dark and L > 0.42 and C > 0.15:   # a loud colour moves to its tier; one just over keeps its lightness
        L = min(SOFT_TIERS, key=lambda t: abs(t - L))
        if 65 <= h <= 115 and L < 0.8:   # a yellow keeps its colour only when light
            L += 0.12 if L < 0.7 else 0.06
    return from_oklch(L, min(cmax, SOFT_SHARE * max_chroma(L, h)), h)


def soft_palette(pal, dark=False):
    return {r: soften(c, dark) for r, c in pal.items()}


# Soft palettes tuned by eye after the rule: roles the rule leaves too heavy or muddy in a style's soft look.
# Cell's navy (#393987, L .39) weighed on embryos and membrane proteins beside soft fills: it is lifted to a muted
# indigo at L .52, and its red partner (#9E3432) to L .54 so the pair stays balanced. Dark's second cell colour, a
# brown (#6E4A2F) that turned tumours and tissue muddy on the near-black ground, becomes a rose terracotta, and
# its cell and nucleus (L .41) rise a step to L .47 so a cell reads on the ground instead of sinking into it.
SOFT_TUNE = {
    "cell": {r: "#5564A2" for r in ("receptor", "accent_2", "reference")}
            | {r: "#AB4D48" for r in ("tf", "accent", "inhibit", "subject")},
    "dark": {"cell_2": "#8B5148", "cell": "#3E5D81", "nucleus": "#61538B"},
}

CLASSIC = {k: dict(st.palette) for k, st in STYLES.items()}
for _st in STYLES.values():
    _st.palette = {**soft_palette(_st.palette, _st.dark), **SOFT_TUNE.get(_st.key, {})}
