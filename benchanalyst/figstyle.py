"""The figure system's rules as data: journal presets, palettes, the "Show data as" forms, the editor's details, the
legend template and the publication-baseline helpers (beeswarm, exact P, sentence case). REDESIGN §3.5 and
docs/redesign/RESEARCH-FIGURES-UX.md §1, §3, §5.

Nothing here reads or changes a stored number: figures.py draws from the store, this module only says how.

    JOURNALS / preset(key) / default_preset(run_dir)     journal presets, with what is unverified
    PALETTES / palette_colors(key) / palette_info()      categorical presets (Okabe-Ito first), continuous maps
    form_options(...) / auto_form(...)                   which "Show data as" forms a panel's data supports, and why not
    DETAILS / clean_details(d) / details_for(ed, pid)    point size, error bars, axis range ... (figure_edits.json)
    beeswarm(...)                                        point offsets without overlap (deterministic)
    fmt_p(p) / sentence(text) / letter_text(i, preset)
    group_legend(...)                                    the research §1.2 legend from stored values
    preset_checks(...)                                   the figure check rows a journal preset adds
"""

import json
import math
import re
from pathlib import Path

# ------------------------------------------------------------------ figure formats (research §1.1)
# A format is a set of size rules (widths, text sizes, panel letters, thinnest line) taken from one journal's author
# guide; it is not a house style (journals publish figures of every look), so the format is named by what it does and
# the journal only says where the numbers come from. Keys stay the journals' (saved figures and settings use them).
# Every value comes from the research table. verified: False marks rows the research read from an indexed copy
# ("snippet") or marked "confirm"; the editor shows them as unverified. None: the journal does not say (the app
# then uses its own default, and says so).
JOURNALS = {
    "nature": {
        "name": "Compact", "rules_from": "Nature",
        "keywords": ["5–7 pt text", "lowercase a b c", "89 / 183 mm"], "widths": {"single": 89.0, "onehalf": 120.0, "double": 183.0}, "onehalf_range": [120.0, 136.0],
        "max_height_mm": 170.0, "max_height_note": "page 247 mm; figure ≤ 170 mm to leave room for the legend",
        "font": ["Arial", "Helvetica"], "text": {"min": 5.0, "default": 7.0, "max": 7.0},
        "letter": {"size": 8.0, "weight": "bold", "case": "lower", "wrap": ""}, "line_min": 0.25,
        "verified": True, "unverified": [], "source": "Nature final-submission page and research figure guide (read)"},
    "cell": {
        "name": "Standard", "rules_from": "Cell Press",
        "keywords": ["6–8 pt text", "capital A B C", "85 / 174 mm"], "widths": {"single": 85.0, "onehalf": 114.0, "double": 174.0},
        "max_height_mm": None, "max_height_note": "must fit an 8.5 × 11 in page (mm value: confirm)",
        "font": ["Arial"], "text": {"min": 6.0, "default": 7.0, "max": 8.0},
        "letter": {"size": None, "weight": "bold", "case": "upper", "wrap": ""}, "line_min": 0.5,
        "verified": False, "unverified": ["widths", "text sizes", "line minimum", "maximum height", "letter size"],
        "source": "cell.com figure guidelines (indexed copy, snippet)"},
    "science": {
        "name": "Narrow column", "rules_from": "Science",
        "keywords": ["57 mm single column", "5–9 pt text", "capital A B C"], "widths": {"single": 57.0, "onehalf": 121.0, "double": 184.0},
        "max_height_mm": None, "max_height_note": "confirm",
        "font": ["Helvetica", "Myriad"], "text": {"min": 5.0, "default": 7.0, "max": 9.0},
        "letter": {"size": 9.0, "size_range": [9.0, 10.0], "weight": "bold", "case": "upper", "wrap": ""},
        "line_min": 0.28, "verified": False,
        "unverified": ["widths", "maximum height", "text sizes", "letter size", "line minimum"],
        "source": "Science initial-manuscript instructions and 2022 figure guide (indexed copy, snippet)"},
    "sciadv": {
        "name": "Myriad sans", "rules_from": "Science Advances",
        "keywords": ["Myriad font", "8 pt text", "9 pt capital letters"], "widths": {"single": 90.0, "onehalf": 144.0, "double": 184.0},
        "onehalf_note": "≤ 14.4 cm for any width between 1 and 2 columns",
        "max_height_mm": 199.0, "max_height_note": "page 22.75 cm; 19.9 cm recommended so the legend fits",
        "font": ["Myriad", "Arial"], "text": {"min": 6.0, "default": 8.0, "max": 8.0},
        "letter": {"size": 9.0, "weight": "bold", "case": "upper", "wrap": ""}, "line_min": 0.28,
        "verified": True, "unverified": [], "source": "Science Advances guide to preparing figures, 2026 (read)"},
    "plos": {
        "name": "Large type", "rules_from": "PLOS",
        "keywords": ["8–12 pt text", "(A) letters", "132 / 190 mm"], "widths": {"single": 132.0, "onehalf": None, "double": 190.0},
        "max_height_mm": 222.0, "max_height_note": "22.23 cm (2625 px)",
        "font": ["Arial"], "text": {"min": 8.0, "default": 8.0, "max": 12.0},
        "letter": {"size": None, "weight": None, "case": "upper", "wrap": "()"}, "line_min": None,
        "line_min_note": "not specified (the app keeps 0.5 pt)",
        "verified": True, "unverified": [], "source": "PLOS ONE figures page (read)"},
    "poster": {
        "name": "Poster", "rules_from": None,
        "keywords": ["12–24 pt text", "read from 1.5 m", "120 / 240 mm"], "widths": {"single": 120.0, "onehalf": 180.0, "double": 240.0},
        "max_height_mm": None, "max_height_note": "a poster column; no journal limit",
        "font": ["Arial", "Helvetica"], "text": {"min": 12.0, "default": 16.0, "max": 24.0},
        "letter": {"size": 24.0, "weight": "bold", "case": "upper", "wrap": ""}, "line_min": 0.5,
        "verified": None, "unverified": [], "app_preset": True,
        "source": "the app's poster preset (no journal rule): read from about 1.5 m"},
}
JOURNAL_ORDER = ["nature", "cell", "science", "sciadv", "plos", "poster"]
DEFAULT_PRESET = "cell"
APP_LETTER_PT = 8.0             # research §3.1 baseline: panel letter 8 pt bold (used when a journal gives no size)
APP_LINE_MIN = 0.5              # the app's own thinnest line (figures.MIN_LW)
COLUMN_KEYS = ("single", "onehalf", "double")


def preset(key):
    """A figure format (Standard, from Cell Press's rules, when the key is unknown or empty), with its key."""
    k = key if key in JOURNALS else DEFAULT_PRESET
    return {"key": k, **JOURNALS[k]}


def lab_settings(run_dir):
    """The lab's settings (settings.py) for a run kept at <home>/runs/<id>: <home>/settings.json, or {}."""
    try:
        vals = json.loads((Path(run_dir).resolve().parent.parent / "settings.json").read_text())
        return vals if isinstance(vals, dict) else {}
    except (OSError, json.JSONDecodeError, ValueError):
        return {}


def default_preset(run_dir=None, settings=None):
    """The lab's default preset: settings figures.journal (the lab's settings.json next to the runs), else Cell
    Press."""
    vals = settings if settings is not None else (lab_settings(run_dir) if run_dir is not None else {})
    k = (vals or {}).get("figures.journal")
    return k if k in JOURNALS else DEFAULT_PRESET


def text_limits(p):
    t = p["text"]
    return float(t["min"]), float(t["default"]), float(t["max"])


def letter_size(p):
    return float(p["letter"].get("size") or APP_LETTER_PT)


def line_min(p):
    return float(p.get("line_min") or APP_LINE_MIN)


def column_width(p, col):
    """The page width of a column setting (single / onehalf / double); a preset without that column falls back to the
    nearest it has."""
    w = p["widths"]
    if w.get(col):
        return float(w[col])
    for alt in ({"onehalf": ("double", "single")}.get(col) or ("double", "single")):
        if w.get(alt):
            return float(w[alt])
    return 174.0


def letter_text(i, p, own=None):
    """Panel letter number i (0-based) in the preset's case and wrapping: Nature 'a', Cell 'A', PLOS '(A)'."""
    base = own if own else (chr(ord("A") + i) if i < 26 else str(i + 1))
    if not own:
        base = base.lower() if p["letter"].get("case") == "lower" else base.upper()
    wrap = p["letter"].get("wrap") or ""
    if wrap == "()" and not (base.startswith("(") and base.endswith(")")):
        base = f"({base})"
    return base


def preset_public(key):
    """What the editor shows of a preset: its values, column widths and which rows are unverified."""
    p = preset(key)
    lo, de, hi = text_limits(p)
    return {"key": p["key"], "name": p["name"], "rules_from": p.get("rules_from"), "keywords": p.get("keywords", []),
            "widths": p["widths"], "max_height_mm": p["max_height_mm"],
            "max_height_note": p.get("max_height_note", ""), "font": p["font"], "text": p["text"],
            "letter": {**p["letter"], "size_used": letter_size(p)}, "line_min": p["line_min"],
            "line_min_used": line_min(p), "verified": p["verified"], "unverified": p.get("unverified", []),
            "source": p["source"], "app_preset": bool(p.get("app_preset")),
            "note": ("Unverified: " + ", ".join(p["unverified"]) + f" come from an indexed copy of {p.get('rules_from')}'s "
                     "author guide; check them by hand before submission.") if p["verified"] is False else
                    ("The app's own sizes, not a journal's rules." if p.get("app_preset") else ""),
            "rules_note": (f"Sizes from {p['rules_from']}'s author guide; any look can use them." if p.get("rules_from")
                           else "The app's own sizes for a poster."),
            "text_min": lo, "text_default": de, "text_max": hi}


def presets_public():
    return [preset_public(k) for k in JOURNAL_ORDER]


# ------------------------------------------------------------------ palettes (research §3.3)
# Categorical presets in series order, in groups the editor lists them under: "few" (two groups or a handful, built
# in OKLCH with a harmony rule: complementary, shades of one hue, triadic, split-complementary), "categorical" (the
# published sets scientists expect: Okabe-Ito, Paul Tol's), "examples" (read off the user's example figures). Every
# categorical palette is checked with the dataviz validator's rules (palettes.check: lightness band, chroma floor,
# colour-vision separation of neighbours and of any two colours, the normal-vision floor, contrast on white) and
# carries a label for each check it does not pass (palette_info). The 2026-12-05 review: Tol bright and vibrant lost
# their grey (Tol keeps it for missing data, not a series), Tol vibrant and muted were re-ordered so neighbours stay
# apart for everyone (the normal-vision floor), Tol muted keeps 8 of its 9 colours (rose and teal merged for
# deuteranopes once all nine are used), greyscale alternates dark and light, the repaired "Greens, teal edges" pairs
# its teal with a blue of the same chroma instead of a pure #0000FF, and the histogram stack's reference grey is
# darker so it does not merge with its green. "built": a palette the app built (not a paper's), so "match an example
# figure" never snaps a pasted figure to it.
PALETTES = {
    # two groups or a few: harmonious sets in OKLCH (lightness 0.44-0.77, chroma 0.10-0.16, hue by the rule named)
    "navy_saffron": {"name": "Navy and saffron", "colors": ["#265496", "#E49921"], "kind": "categorical",
                     "group": "few", "built": True, "harmony": "complementary (blue 258°, amber 72°)", "max_groups": 2,
                     "note": "Two groups: a dark navy and a saffron of balanced chroma, far apart in lightness, so "
                             "they stay distinct in greyscale and for colour-blind readers."},
    "grey_accent": {"name": "Grey + one accent", "colors": ["#8C8C8C", "#D55E00", "#4D4D4D", "#BDBDBD", "#262626",
                                                           "#E0E0E0"],
                    "kind": "categorical", "group": "few", "harmony": "neutral greys and one accent",
                    "intended": ["chroma", "band"],
                    "note": "Controls in grey, the group that matters in one accent."},
    "tol_high_contrast": {"name": "Tol high-contrast", "colors": ["#004488", "#DDAA33", "#BB5566"],
                          "kind": "categorical", "group": "few", "harmony": "published set (Tol)", "max_groups": 3,
                          "note": "Three groups; also survives greyscale printing."},
    "blue_steps": {"name": "Blue steps", "colors": ["#6BBEF2", "#3A84CA", "#2151A1"], "kind": "categorical",
                   "group": "few", "built": True, "harmony": "shades of one hue (238-262°, lightness 0.77 to 0.44)", "max_groups": 3,
                   "ordered": True,
                   "note": "Ordered groups (vehicle, low, high dose): one hue from light to dark, so the order reads "
                           "in the colour."},
    "paired_blue_orange": {"name": "Paired blue and orange", "colors": ["#1E589C", "#6FB2E9", "#C55F12", "#E5A059"],
                           "kind": "categorical", "group": "few", "built": True,
                           "harmony": "complementary pairs (a dark and a light of each)", "max_groups": 4,
                           "note": "Two factors (genotype × treatment): one hue per genotype, dark and light for "
                                   "the treatment."},
    "triad": {"name": "Blue, rose, green", "colors": ["#255EA2", "#D96A7E", "#89C06A"], "kind": "categorical",
              "group": "few", "built": True, "harmony": "triadic (255°, 10°, 135°), lightness stepped", "max_groups": 3,
              "note": "Three groups on a triad of hues; the lightness steps keep rose and green apart for "
                      "colour-blind readers."},
    "split_blue": {"name": "Blue, coral, olive", "colors": ["#255EA2", "#DD6D45", "#C4B345"], "kind": "categorical",
                   "group": "few", "built": True, "harmony": "split-complementary (255°, 40°, 100°)", "max_groups": 3,
                   "note": "Three groups: a blue and the two hues beside its complement."},
    # the published sets
    "colorblind": {"name": "Okabe–Ito", "colors": ["#000000", "#E69F00", "#56B4E9", "#009E73", "#0072B2", "#D55E00",
                                                  "#CC79A7", "#F0E442"],
                   "kind": "categorical", "group": "categorical", "harmony": "published set (Wong 2011)",
                   "intended": ["chroma", "band"],
                   "note": "Nature's accessible palette (Wong 2011). Black first; yellow last: weak on white."},
    "tol_bright": {"name": "Tol bright", "colors": ["#4477AA", "#EE6677", "#228833", "#CCBB44", "#66CCEE", "#AA3377"],
                   "kind": "categorical", "group": "categorical", "harmony": "published set (Tol)",
                   "note": "Colour-blind safe, 6 colours (Tol's grey is for missing data, not a series)."},
    "tol_vibrant": {"name": "Tol vibrant", "colors": ["#EE7733", "#0077BB", "#EE3377", "#33BBEE", "#CC3311", "#009988"],
                    "kind": "categorical", "group": "categorical", "harmony": "published set (Tol), re-ordered",
                    "note": "Colour-blind safe, saturated; magenta and red no longer sit side by side."},
    "muted": {"name": "Tol muted", "colors": ["#CC6677", "#332288", "#999933", "#882255", "#88CCEE", "#117733",
                                              "#DDCC77", "#AA4499"],
              "kind": "categorical", "group": "categorical", "bad": "#DDDDDD", "harmony": "published set (Tol), re-ordered",
              "note": "Eight of Tol's nine muted colours, ordered so neighbours stay apart (his teal merged with the "
                      "rose for deuteranopes)."},
    "grayscale": {"name": "Greyscale", "colors": ["#000000", "#9A9A9A", "#5E5E5E", "#C8C8C8", "#2E2E2E", "#B4B4B4",
                                                  "#7C7C7C", "#DCDCDC"],
                  "kind": "categorical", "group": "categorical", "harmony": "greys, dark and light alternating",
                  "intended": ["chroma", "band"], "note": "For black-and-white printing."},
    "npg": {"name": "NPG-inspired (ggsci)", "colors": ["#E64B35", "#4DBBD5", "#00A087", "#3C5488", "#F39B7F", "#8491B4",
                                                   "#91D1C2", "#DC0000", "#7E6148"],
            "kind": "categorical", "group": "categorical", "harmony": "ggsci's NPG set",
            "note": "Not colour-blind safe: with its nine colours, red and brown merge for protanopes and its two reds "
                    "look alike to anyone. The figure check flags it."},
    # from the user's example figures (style-examples/, never copied into the app): hex values sampled from the
    # crops with k-means in CIELAB (figmatch's colour helpers) and pixel probes. "colors" are the series colours
    # (labels, points, lines); "fills" fill violins, boxes and bars when the shape fill is a tint; "edges" outline
    # them (else the series colour); "marks" colour points and pair lines (else the series colour).
    "ex_grey_blue": {"name": "Grey vs blue", "colors": ["#000000", "#4E80BC"], "fills": ["#D4D4D4", "#8BABD3"],
                     "kind": "categorical", "group": "examples", "from_examples": True, "max_groups": 2,
                     "intended": ["chroma", "band"],
                     "note": "From your example figures (violins with open circles): control black on light grey, "
                             "treatment blue on light blue."},
    "ex_greens_violin": {"name": "Greens, teal edges", "colors": ["#077E97", "#3448A4"],
                         "fills": ["#64CB9D", "#64CB9D"], "edges": ["#077E97", "#077E97"], "kind": "categorical",
                         "group": "examples", "from_examples": True, "max_groups": 2,
                         "note": "From your example figures: green violins with teal edges; the second group's open "
                                 "circles in an indigo of the teal's weight (the example's pure blue was repaired)."},
    "ex_greens_bar": {"name": "Dark vs light green", "colors": ["#078195", "#22B573"],
                      "fills": ["#05BE78", "#B0E1B7"], "marks": ["#006837", "#006837"], "kind": "categorical",
                      "group": "examples", "from_examples": True, "max_groups": 2,
                      "note": "From your example figures (bars with paired lines): a solid dark green bar and a "
                              "light green bar, points and pair lines in dark green."},
    "ex_hist": {"name": "Histogram stack", "colors": ["#7A7A7A", "#22B573", "#006837", "#F05A24"],
                "fills": ["#F5F5F5", "#B0E1B7", "#A7E1C7", "#FBD4A5"], "kind": "categorical", "group": "examples",
                "from_examples": True, "intended": ["chroma"],
                "note": "From your example figures (stacked flow histograms): grey reference, green fills, an orange "
                        "highlighted population; the reference line is a darker grey than the example's so it does "
                        "not merge with the green."},
    # from the chart study of Cell, Nature and Science figures (docs/SCHEMATICS-DESIGN-STUDY.md, "Statistical
    # charts"): the best-drawn charts set a grey or black control against one accent, and tie the accent to the
    # biology (a reporter's green, a drug's red). OKLCH lightness 0.45-0.75 for the accents.
    "journal": {"name": "Grey control, soft accents", "colors": ["#8C8C8C", "#B54C3D", "#5596DC", "#D6AE52",
                                                                 "#7C58A3", "#5AC0AB", "#813450"],
                "kind": "categorical", "group": "journal", "journal_study": True, "default": True,
                "intended": ["chroma", "band"], "harmony": "OKLCH: a mid grey, then brick red 30°, blue 252°, ochre "
                                                           "86°, violet 305°, teal 178°, wine 0°",
                "note": "The default, as the best journal charts draw data: the control (the first group) in a mid "
                        "grey, the condition that matters in a brick red, the next in blue, then ochre, violet, teal "
                        "and wine, at lightness steps that keep any two apart for colour-blind readers. No "
                        "black block and no neon: the reds and blues sit at the chroma the kept schematics use."},
    "j_grey_red": {"name": "Grey control, red accent", "colors": ["#8C8C8C", "#C4302B", "#3D6DB0", "#4A4A4A"],
                   "kind": "categorical", "group": "journal", "journal_study": True, "intended": ["chroma", "band"],
                   "note": "The commonest manner of the best journal charts: the control in grey, the condition "
                           "that matters in red, a second condition in blue, a further control in dark grey."},
    "j_black_magenta": {"name": "Black before, magenta after", "colors": ["#262626", "#C13584", "#8C8C8C"],
                        "kind": "categorical", "group": "journal", "journal_study": True,
                        "intended": ["chroma", "band"], "max_groups": 3,
                        "note": "Before and after (or baseline and treatment): black against magenta, grey for a "
                                "reference, as a time course or paired chart in the journals draws it."},
    "j_grey_green": {"name": "Grey control, reporter green", "colors": ["#8C8C8C", "#2E9A4E", "#16592B"],
                     "kind": "categorical", "group": "journal", "journal_study": True, "intended": ["chroma"],
                     "max_groups": 3,
                     "note": "A GFP or reporter readout: the chart takes the micrograph's green, the control grey."},
    "j_blue_red": {"name": "Light blue vehicle, red drug", "colors": ["#7FB0DA", "#C4302B", "#2B5C9A"],
                   "kind": "categorical", "group": "journal", "journal_study": True, "max_groups": 3,
                   "note": "Vehicle in a light blue, the drug in red, a second dose in a deep blue: a treatment "
                           "study held in one pairing across every panel."},
    # continuous data only: sequential maps (densities, heat maps of a magnitude) ...
    "viridis": {"name": "viridis", "kind": "continuous", "group": "sequential", "cmap": "viridis", "cvd_safe": True,
                "colors": ["#440154", "#3B528B", "#21918C", "#5EC962", "#FDE725"], "note": "Continuous data only."},
    "cividis": {"name": "cividis", "kind": "continuous", "group": "sequential", "cmap": "cividis", "cvd_safe": True,
                "colors": ["#00224E", "#35456C", "#666970", "#948E77", "#C8B866", "#FEE838"],
                "note": "Continuous, tuned for red–green colour blindness."},
    "white_red": {"name": "White → red", "kind": "continuous", "group": "sequential", "cmap": "ba_white_red",
                  "cvd_safe": True, "colors": ["#FFF6F1", "#FFCDBB", "#FF9F84", "#FD7459", "#D7312B", "#8B0F15"],
                  "from_examples": True,
                  "note": "From your example figures (feature plots): one hue, light to dark; starts just off white so "
                          "the lowest values stay visible on white."},
    # ... and diverging maps (two hues and a near-white middle) for data with a midpoint: z-scores, log2 fold change
    "rdbu": {"name": "Blue–red", "kind": "diverging", "group": "diverging", "cmap": "RdBu_r", "cvd_safe": True,
             "colors": ["#2166AC", "#67A9CF", "#D1E5F0", "#F7F7F7", "#FDDBC7", "#EF8A62", "#B2182B"],
             "note": "ColorBrewer RdBu: blue below the midpoint, red above, near-white at it."},
    "puor": {"name": "Purple–orange", "kind": "diverging", "group": "diverging", "cmap": "PuOr_r", "cvd_safe": True,
             "colors": ["#542788", "#998EC3", "#D8DAEB", "#F7F7F7", "#FEE0B6", "#F1A340", "#B35806"],
             "note": "ColorBrewer PuOr: safe for every common colour-vision deficiency."},
    "prgn": {"name": "Purple–green", "kind": "diverging", "group": "diverging", "cmap": "PRGn", "cvd_safe": True,
             "colors": ["#762A83", "#AF8DC3", "#E7D4E8", "#F7F7F7", "#D9F0D3", "#7FBF7B", "#1B7837"],
             "note": "ColorBrewer PRGn: purple below the midpoint, green above."},
}


def _theme_palettes():
    """One categorical palette per schematic colour theme (schematics/themes.py), so a chart and the schematic
    beside it agree: the theme's grey for the control, then its subject, reference, third and fourth hues, each at
    the lightness that keeps any two apart for colour-blind readers, with a pale tint of each as the fill of a
    tinted bar, box or violin."""
    from .schematics import styles as SS
    from .schematics import themes as TH
    out = {}
    for k, t in TH.THEMES.items():
        nh, nc = t.get("neutral", (250, 0.012))
        cols = TH.chart_colors(k)
        fills = [SS.from_oklch(0.92, min(0.02, nc), nh)] + [SS.tone(c, 0, L=.87, chroma=.45) for c in cols[1:]]
        out["theme_" + k] = {"name": "Theme: " + t["name"], "colors": cols, "fills": fills, "kind": "categorical",
                             "group": "themes", "theme": k, "intended": ["chroma"],
                             "note": f"The colours of the schematic theme “{t['name']}”, so the chart and its "
                                     "schematic agree: the control in the theme's grey, then the subject, the "
                                     "reference and two more of its hues."}
    return out


PALETTES.update(_theme_palettes())
CATEGORICAL = ["navy_saffron", "grey_accent", "tol_high_contrast", "blue_steps", "paired_blue_orange", "triad",
               "split_blue", "colorblind", "tol_bright", "tol_vibrant", "muted", "grayscale", "npg",
               "journal", "j_grey_red", "j_black_magenta", "j_grey_green", "j_blue_red",
               "ex_grey_blue", "ex_greens_violin", "ex_greens_bar", "ex_hist"] + \
    [k for k in PALETTES if k.startswith("theme_")]
CONTINUOUS = ["viridis", "cividis", "white_red"]
DIVERGING = ["rdbu", "puor", "prgn"]
PALETTE_GROUPS = [("few", "2–4 groups"), ("categorical", "Categorical"), ("journal", "As the journals draw it"),
                  ("themes", "Schematic themes"), ("examples", "Your examples"), ("sequential", "Sequential"),
                  ("diverging", "Diverging")]
# keys earlier versions saved in style.json
LEGACY = {"default": "colorblind", "okabe_ito": "colorblind", "okabe-ito": "colorblind", "greyscale": "grayscale",
          "tol_muted": "muted", "tol-bright": "tol_bright"}


def palette_key(name, kind="categorical"):
    k = LEGACY.get(name, name)
    if k in PALETTES and PALETTES[k]["kind"] == kind:
        return k
    return {"categorical": "journal", "diverging": "rdbu"}.get(kind, "viridis")


def palette_colors(name):
    """The series colours of a categorical preset (Okabe-Ito when unknown)."""
    return list(PALETTES[palette_key(name)]["colors"])


def palette_checks(key):
    """What the dataviz validator's rules say about a categorical palette (palettes.check): the checks on
    neighbouring colours (bars, boxes, stacked segments) and on any two of its colours (crossing curves, embeddings),
    the labels it carries for each check it does not pass, a sentence, and how many of its first colours any two of
    which stay apart."""
    from . import palettes as PL
    cols = PALETTES[key]["colors"]
    adj = PL.check(cols)
    anyp = PL.check(cols, pairs="all")
    labels = PL.labels(adj, PALETTES[key].get("intended") or ())
    if anyp["cvd"]["state"] == "fail" and PL.LABEL_WORDS["cvd"] not in labels:
        labels.insert(0, PL.LABEL_WORDS["cvd"])
    n_any = 1
    for n in range(2, len(cols) + 1):
        r = PL.check(cols[:n], pairs="all")
        if r["cvd"]["state"] == "fail" or not r["normal"]["ok"]:
            break
        n_any = n
    text = PL.summary(adj)
    if anyp["cvd"]["state"] == "fail":
        w = anyp["cvd"]["worst"]
        text += f" With all {len(cols)} colours, {w['a']} and {w['b']} merge with {w['vision']} (ΔE {w['de']:g})."
    return {"adjacent": adj, "any": {"cvd": anyp["cvd"], "normal": anyp["normal"]}, "labels": labels,
            "cvd_safe": adj["cvd"]["state"] != "fail" and anyp["cvd"]["state"] != "fail",
            "any_pairs_ok": n_any, "text": text}


_CHECKS = {}


def palette_info():
    """Every palette the editor lists, with its group and, for categorical ones, its checks and labels."""
    out = []
    for k in CATEGORICAL + CONTINUOUS + DIVERGING:
        p = {"key": k, **PALETTES[k]}
        if p["kind"] == "categorical":
            if k not in _CHECKS:
                _CHECKS[k] = palette_checks(k)
            c = _CHECKS[k]
            p.update(cvd_safe=c["cvd_safe"], labels=c["labels"], check_text=c["text"], any_pairs_ok=c["any_pairs_ok"])
        out.append(p)
    return out


def palette_safe(key):
    """Colour-blind safe by the validator's rules (a categorical palette), or as published (a continuous map)."""
    k = LEGACY.get(key, key)
    p = PALETTES.get(k) or {}
    if p.get("kind") != "categorical":
        return p.get("cvd_safe", True)
    if k not in _CHECKS:
        _CHECKS[k] = palette_checks(k)
    return _CHECKS[k]["cvd_safe"]


for _k in CATEGORICAL:                 # each categorical palette's flag is what the checks say, never typed by hand
    PALETTES[_k]["cvd_safe"] = palette_safe(_k)


def tint(hexc, k=0.45):
    """A colour mixed with white: k of the colour (a light fill under an edge of the colour itself)."""
    h = str(hexc).lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return "#{:02X}{:02X}{:02X}".format(*(int(round(c * k + 255 * (1 - k))) for c in (r, g, b)))


def palette_roles(name, colors=None):
    """[{color, fill, edge, mark}] per series slot of a categorical palette: fill, edge and mark from the palette
    where it gives them (the example palettes), else from the series colour (a tint for the fill). colors: the
    series colours drawn (palette_colors with the editor's changes); a slot whose colour was changed takes its
    roles from the new colour."""
    info = PALETTES[palette_key(name)]
    base = list(info["colors"])
    cols = list(colors) if colors else base
    out = []
    for i, c in enumerate(cols):
        own = c.upper() == base[i % len(base)].upper()

        def role(k, i=i, own=own):
            v = info.get(k)
            return v[i % len(v)] if (v and own) else None
        out.append({"color": c, "fill": role("fills") or tint(c), "edge": role("edges") or c,
                    "mark": role("marks") or c})
    return out


# ------------------------------------------------------------------ "Show data as" (research §5.2)
FORMS = {
    "dots": {"label": "Dots + mean ± SD", "hint": "every point, mean and error bar drawn over them"},
    "box": {"label": "Box + dots", "hint": "median, interquartile range, whiskers to 1.5 × IQR"},
    "violin": {"label": "Violin + dots", "hint": "the distribution's shape; best from n ≥ 20 per group (with fewer, "
                                                 "the dots carry the data)"},
    "bar": {"label": "Bar + dots", "hint": "mean as a bar, every point on top; never a bar alone"},
    "superplot": {"label": "SuperPlot", "hint": "cells coloured by replicate, replicate means on top"},
    # chart types of a group comparison beyond the classic forms (the Format section's "Chart type")
    "strip": {"label": "Dots only", "hint": "every point as a beeswarm, no summary drawn over it"},
    "estimation": {"label": "Estimation plot", "hint": "both groups' points and, on a floating axis, the stored "
                                                       "difference with its 95% CI"},
    "histogram": {"label": "Histogram per group", "hint": "how the values are spread in each group, on shared bins"},
    "ecdf": {"label": "Cumulative (ECDF)", "hint": "the fraction of each group at or below every value"},
}
FORM_ORDER = ["dots", "box", "violin", "bar", "superplot"]       # the classic forms (the lab's "Show data as" setting)
GROUP_CHARTS = ["bar", "box", "violin", "dots", "strip", "estimation", "histogram", "ecdf", "superplot"]
VIOLIN_MIN_N = 20               # the research's advice: below this a violin's shape rests on few points (a warning)
VIOLIN_HARD_MIN = 3             # below this no shape can be drawn at all (refused)
BOX_MIN_N = 3
AUTO_DOTS_BELOW = 20
HIST_MIN_N = 15                 # a histogram of fewer values per group shows bins, not a distribution
ECDF_MIN_N = 8                  # an ECDF of fewer values is a handful of steps: the dots say more


def violin_note(ns):
    """The figure check's warning for a violin chosen with fewer than VIOLIN_MIN_N points per group, else ''."""
    ns = [int(n) for n in ns or [] if n]
    if not ns or min(ns) >= VIOLIN_MIN_N:
        return ""
    lo, hi = min(ns), max(ns)
    n = f"n = {lo}" if lo == hi else f"n = {lo}–{hi}"
    return f"violin with {n} per group: the shape is drawn from few points; the dots show the data"


def form_options(ns, nonneg=True, nested=False, log_axis=False, kind="results", grouped=True, is_fc=False,
                 diff=None):
    """[{key, label, ok, why, warn}] for a panel: ns = points per group (or per sample when not grouped). A violin
    below VIOLIN_MIN_N per group is allowed with a warning (the examples labs publish use violins at n = 3-20);
    only below VIOLIN_HARD_MIN is it refused. is_fc: qPCR fold changes on a log2 axis (bars then start at 1, no
    change). diff: why no estimation plot can be drawn ('' when a stored difference with its 95% CI exists for
    exactly two groups; None when nobody asked, i.e. no test was looked up)."""
    out = []
    small = min(ns) if ns else 0
    ngroups = len(ns) if grouped else 0
    for k in GROUP_CHARTS:
        why = ""
        if kind != "results":
            why = "this panel's form is fixed (it is not a comparison of groups)"
        elif k in ("box", "violin", "estimation", "histogram", "ecdf") and not grouped:
            why = (f"a {FORMS[k]['label'].lower()} summarises groups: no groups are recorded (one value per sample)"
                   if k != "estimation" else "an estimation plot compares two groups: no groups are recorded")
        elif k == "violin" and small < VIOLIN_HARD_MIN:
            why = f"a violin needs n ≥ {VIOLIN_HARD_MIN} per group (smallest group: n = {small})"
        elif k == "box" and small < BOX_MIN_N:
            why = f"a box needs n ≥ {BOX_MIN_N} per group (smallest group: n = {small})"
        elif k == "bar" and not nonneg:
            why = "bars need a true zero: some values are negative"
        elif k == "bar" and log_axis and not is_fc:
            why = "bars need a linear axis from 0: this panel uses a log axis"
        elif k == "superplot" and not nested:
            why = "a SuperPlot needs nested data (cells within replicates): no per-cell values are stored for this panel"
        elif k in ("histogram", "ecdf") and is_fc:
            why = "fold changes are ratios on a log2 axis: compare them as dots or as bars from 1"
        elif k == "histogram" and small < HIST_MIN_N:
            why = (f"a histogram needs at least {HIST_MIN_N} values per group (smallest group: n = {small}); the "
                   "dots show every value")
        elif k == "ecdf" and small < ECDF_MIN_N:
            why = f"an ECDF needs at least {ECDF_MIN_N} values per group to show a shape (smallest group: n = {small})"
        elif k == "estimation":
            if is_fc:
                why = ("the stored difference is on ΔCt, not on fold change: an estimation plot would mix the two "
                       "scales")
            elif ngroups != 2:
                why = (f"an estimation plot shows one stored difference between two groups; this panel has {ngroups} "
                       "groups (the pairwise tests are the brackets)")
            elif diff is None or diff:
                why = diff or "no difference with a 95% CI is stored for this value (run the group test)"
        warn = violin_note(ns) if (k == "violin" and not why and grouped) else ""
        hint = FORMS[k]["hint"]
        if k == "bar" and is_fc and log_axis:
            hint = "each group's fold change as a bar from 1 (no change) on the log2 axis, every point on top"
        out.append({"key": k, "label": FORMS[k]["label"], "hint": hint, "ok": not why, "why": why, "warn": warn,
                    "short": short_reason(why)})
    return out


def short_reason(why):
    """The reason in a few words, for a line beside the chart type's name: 'a box needs n ≥ 3 per group (smallest
    group: n = 1)' -> 'Needs n ≥ 3 per group (smallest group: n = 1)'; what follows a semicolon is advice, kept in
    the full reason."""
    if not why:
        return ""
    s = why.split("; ")[0]
    s = re.sub(r"^(?:a|an) [A-Za-z +()-]+? needs ", "needs ", s)
    return s[:1].upper() + s[1:]


def auto_form(ns, grouped=True):
    """The default form: dots + mean ± SD for n < 20, a box above; one bar per sample when nothing is grouped."""
    if not grouped:
        return "bar"
    return "dots" if (max(ns) if ns else 0) < AUTO_DOTS_BELOW else "box"


# ------------------------------------------------------------------ details (stored in figure_edits.json)
DETAILS = {
    "point_size": {"type": "number", "min": 1.5, "max": 8.0, "default": 3.5, "unit": "pt", "label": "Point size"},
    "point_edge": {"type": "choice", "choices": ["white", "dark", "none"], "default": "white", "label": "Point edge"},
    "point_alpha": {"type": "number", "min": 0.15, "max": 1.0, "default": 1.0, "label": "Point opacity"},
    "jitter": {"type": "number", "min": 0.0, "max": 0.45, "default": 0.3, "label": "Spread (fraction of the column)"},
    "error": {"type": "choice", "choices": ["sd", "sem", "ci95"], "default": "sd", "label": "Error bars"},
    "mean_lw": {"type": "number", "min": 0.5, "max": 2.0, "default": 0.9, "unit": "pt", "label": "Mean line"},
    "bar_alpha": {"type": "number", "min": 0.0, "max": 1.0, "default": 0.35, "label": "Bar fill"},
    "y_zero": {"type": "choice", "choices": ["auto", "zero", "data"], "default": "auto", "label": "Axis start"},
    "y_min": {"type": "number", "min": -1e12, "max": 1e12, "default": None, "label": "Axis minimum"},
    "y_max": {"type": "number", "min": -1e12, "max": 1e12, "default": None, "label": "Axis maximum"},
    "ticks": {"type": "integer", "min": 2, "max": 10, "default": None, "label": "Ticks"},
    "log2": {"type": "choice", "choices": ["auto", "on", "off"], "default": "auto", "label": "log₂ axis (fold change)"},
    "label_colors": {"type": "choice", "choices": ["black", "match"], "default": "black", "label": "Group labels"},
    "brackets": {"type": "choice", "choices": ["all", "significant", "none"], "default": "all",
                 "label": "Significance brackets"},
    "p_format": {"type": "choice", "choices": ["p", "stars"], "default": "p", "label": "P values as"},
    "show_ns": {"type": "bool", "default": False, "label": "Show “ns”"},
    "spines": {"type": "choice", "choices": ["open", "box"], "default": "open", "label": "Axis lines"},
    "grid": {"type": "choice", "choices": ["none", "y"], "default": "none", "label": "Gridlines"},
    "aspect": {"type": "number", "min": 0.4, "max": 1.2, "default": None, "label": "Height ÷ width"},
    # the looks of the example figures (built-in styles); every default keeps the drawing as it was. "section":
    # the inspector section that renders the control from this schema (figschema.js), "names": the choices' words.
    "point_fill": {"type": "choice", "choices": ["solid", "open"], "default": "solid", "label": "Point fill",
                   "section": "points", "names": {"solid": "Solid", "open": "Open circles"}},
    "shape_fill": {"type": "choice", "choices": ["translucent", "tint", "white"], "default": "translucent",
                   "label": "Violin, box, bar fill", "section": "points",
                   "names": {"translucent": "See-through", "tint": "Tint + edge", "white": "White + edge"}},
    "violin_lines": {"type": "choice", "choices": ["none", "median", "quartiles"], "default": "none",
                     "label": "Lines in violins", "section": "points",
                     "names": {"none": "None", "median": "Median", "quartiles": "Median + quartiles"}},
    "pairs": {"type": "choice", "choices": ["auto", "lines"], "default": "auto", "label": "Paired samples",
              "section": "points", "names": {"auto": "From the test", "lines": "Join by subject"}},
    "pair_color": {"type": "choice", "choices": ["grey", "group"], "default": "grey", "label": "Pair lines",
                   "section": "points", "names": {"grey": "Grey", "group": "Group colour"}},
    "hist_layout": {"type": "choice", "choices": ["overlay", "stacked"], "default": "overlay", "label": "Histograms",
                    "section": "points", "names": {"overlay": "Overlaid", "stacked": "Stacked rows"}},
    "hist_highlight": {"type": "choice", "choices": ["none", "last"], "default": "none",
                       "label": "Highlighted row", "section": "points", "names": {"none": "None", "last": "Last row"}},
    "summary": {"type": "choice", "choices": ["mean_error", "none"], "default": "mean_error",
                "label": "Mean and error bar", "section": "errors", "names": {"mean_error": "Shown", "none": "Hidden"}},
    "ns_text": {"type": "choice", "choices": ["ns", "n.s."], "default": "ns", "label": "Not significant as",
                "section": "errors", "names": {"ns": "ns", "n.s.": "n.s."}},
    "bracket_ends": {"type": "choice", "choices": ["down", "none"], "default": "down", "label": "Bracket ends",
                     "section": "errors", "names": {"down": "Ticks down", "none": "Plain line"}},
    # volcano plots (bulk RNA-seq / proteomics, figures_omics.py): how many of the top hits are named
    "volcano_labels": {"type": "choice", "choices": ["10", "20", "0"], "default": "10", "label": "Named hits",
                       "section": "points", "names": {"10": "Top 10", "20": "Top 20", "0": "None"}},
}
# survival / tumour growth panels (figures_survival.py) (begin)
DETAILS.update({
    "growth_animals": {"type": "choice", "choices": ["mean", "animals", "both"], "default": "mean",
                       "label": "Tumour growth", "section": "points",
                       "names": {"mean": "Group mean ± SEM", "animals": "Each animal", "both": "Both"}},
    "km_ci": {"type": "choice", "choices": ["band", "none"], "default": "band", "label": "Survival CI",
              "section": "errors", "names": {"band": "Shaded 95% CI", "none": "Hidden"}},
    "km_risk": {"type": "choice", "choices": ["table", "none"], "default": "table", "label": "Numbers at risk",
                "section": "errors", "names": {"table": "Table under the axis", "none": "Hidden"}},
})
# survival / tumour growth panels (end)
SCOPE_ALL = "*"


def clean_details(d, what="details"):
    """A checked copy of a details dict ({key: value}); raises ValueError on an unknown key or a bad value."""
    out = {}
    for k, v in (d or {}).items():
        spec = DETAILS.get(k)
        if spec is None:
            raise ValueError(f"{what}: unknown setting {k!r}")
        if v is None:
            continue
        t = spec["type"]
        if t in ("number", "integer"):
            try:
                x = float(v)
            except (TypeError, ValueError):
                raise ValueError(f"{spec['label']} must be a number") from None
            if not math.isfinite(x) or x < spec["min"] - 1e-9 or x > spec["max"] + 1e-9:
                raise ValueError(f"{spec['label']}: {x:g} is outside {spec['min']:g}–{spec['max']:g}")
            out[k] = int(round(x)) if t == "integer" else round(x, 4)
        elif t == "choice":
            if str(v) not in spec["choices"]:
                raise ValueError(f"{spec['label']}: choose one of {', '.join(spec['choices'])}")
            out[k] = str(v)
        elif t == "bool":
            out[k] = bool(v)
    if out.get("y_min") is not None and out.get("y_max") is not None and out["y_min"] >= out["y_max"]:
        raise ValueError("the axis minimum must be below its maximum")
    return out


def details_for(edits, pid, base=None):
    """The details in force for a panel: defaults, then base (the saved style's error bars, brackets...), then the
    figure's (*), then the panel's own."""
    d = {k: s["default"] for k, s in DETAILS.items()}
    d.update({k: v for k, v in (base or {}).items() if k in DETAILS and v is not None})
    det = (edits or {}).get("details") or {}
    d.update({k: v for k, v in (det.get(SCOPE_ALL) or {}).items() if v is not None})
    d.update({k: v for k, v in (det.get(pid) or {}).items() if v is not None})
    return d


def show_as_for(edits, pid):
    sa = (edits or {}).get("show_as") or {}
    return sa.get(pid) or sa.get(SCOPE_ALL) or "auto"


# ------------------------------------------------------------------ baseline helpers (research §3.1)
def fmt_p(p, stars=False):
    """Exact P (two significant digits): 'P = 0.0028', 'P = 0.61'; 'P < 0.0001' below; stars on request."""
    if p is None or not isinstance(p, (int, float)) or not math.isfinite(p):
        return "n/a"
    if stars:
        return "****" if p < 1e-4 else "***" if p < 1e-3 else "**" if p < 0.01 else "*" if p < 0.05 else "ns"
    if p < 1e-4:
        return "P < 0.0001"
    if p >= 0.995:
        return "P > 0.99"
    s = f"{p:.2g}"
    if "e" in s:
        s = f"{p:.6f}".rstrip("0")
    return f"P = {s}"


STAR_KEY = "* P < 0.05, ** P < 0.01, *** P < 0.001, **** P < 0.0001"

_KEEP_CASE = re.compile(r"^(?:[a-z]+[A-Z0-9]|[a-z]?[A-Z]{2,}|[a-z]{1,2}\d|log|mRNA|gMFI|pH|n$)")


def sentence(text):
    """Sentence case for an axis title: 'dose (µM)' -> 'Dose (µM)'. Words that carry case (pAKT, mRNA, gMFI, log2,
    units) and mathtext stay as they are."""
    s = str(text or "")
    if not s or "$" in s:
        return s
    m = re.match(r"^([a-z][A-Za-z0-9]*)", s)
    if not m:
        return s
    w = m.group(1)
    if _KEEP_CASE.match(w) or not w.isalpha() or not w.islower():
        return s
    return w[0].upper() + s[1:]


def beeswarm(ys_pt, d_pt, max_half_pt):
    """x offsets (pt) so that points of diameter d_pt at heights ys_pt (pt) do not overlap: each point, from the
    lowest, goes to the free position nearest the centre. Squeezed to max_half_pt if the swarm is wider."""
    ys = [float(y) for y in ys_pt]
    n = len(ys)
    if n == 0:
        return []
    order = sorted(range(n), key=lambda i: (ys[i], i))
    xs = [0.0] * n
    placed = []
    d = float(d_pt) * 1.04
    for i in order:
        y = ys[i]
        near = [(xs[j], ys[j]) for j in placed if abs(ys[j] - y) < d]
        cands = [0.0]
        for xj, yj in near:
            dx = math.sqrt(max(d * d - (y - yj) ** 2, 0.0))
            cands += [xj + dx, xj - dx]
        best = None
        for c in sorted(cands, key=lambda c: (abs(c), c)):
            if all((c - xj) ** 2 + (y - yj) ** 2 >= d * d - 1e-6 for xj, yj in near):
                best = c
                break
        xs[i] = best if best is not None else 0.0
        placed.append(i)
    wid = max(abs(x) for x in xs)
    if wid > max_half_pt > 0:
        k = max_half_pt / wid
        xs = [x * k for x in xs]
    return xs


# ------------------------------------------------------------------ legends (research §1.2)
UNIT_WORDS = [("mice", r"\bmice\b|\bmouse\b"), ("rats", r"\brats?\b"), ("donors", r"\bdonors?\b"),
              ("patients", r"\bpatients?\b"), ("animals", r"\banimals?\b"), ("wells", r"\bwells?\b"),
              ("cultures", r"\bcultures?\b"), ("lanes", r"\blanes?\b")]


def sample_unit(sheet_text, vid=None):
    """What one sample is, for 'n = 3 mice': from the value (blot lanes, plate wells) or the experiment sheet."""
    if vid and str(vid).startswith("wb/"):
        return "lanes"
    low = str(sheet_text or "").lower()
    for word, pat in UNIT_WORDS:
        if re.search(pat, low):
            return word
    return "samples"


def two_sided(test_name):
    t = str(test_name or "").lower()
    if "anova" in t or "mixed model" in t:
        return test_name
    if "t-test" in t or "t test" in t:
        return f"two-sided {test_name}"
    return test_name


def group_legend(title, unit_noun, ns, form, error, test=None, extra="", ref_series=None, nested=None, summary=True,
                 violin_lines="none", open_points=False):
    """'CD4 (% of live). Dots, individual mice (n = 3 WT, 3 KO); line, mean; error bars, SD. Two-sided Welch t-test,
    P = 0.0028.' ns: [(group, n)]; test: {name, p, diff, lo, hi, pairs: [(b, a, p)], adjusted} from the store.
    summary: the mean line and error bar are drawn; violin_lines: none / median / quartiles inside the violins."""
    err = {"sd": "SD", "sem": "SEM", "ci95": "95% CI"}.get(error, error)
    nlist = ", ".join(f"{k} {g}" for g, k in ns)
    if form == "superplot" and nested:
        body = (f"Small dots, individual {nested['unit']} coloured by {nested['rep_word']}; large dots, "
                f"{nested['rep_word']} means (n = {nlist} {nested['rep_word']}s); line, mean of the "
                f"{nested['rep_word']} means; error bars, {err} of the means")
    else:
        inner = {"median": "; dashed line, median", "quartiles": "; dashed line, median; dotted lines, quartiles"}
        what = {"dots": "line, mean" if summary else "", "box": "boxes, median and interquartile range; whiskers, 1.5 × IQR",
                "violin": "violins, kernel density estimate" + inner.get(violin_lines, "") + ("; line, mean" if summary
                                                                                            else ""),
                "bar": "bars, mean"}.get(form, "line, mean" if summary else "")
        body = f"{'Open circles' if open_points else 'Dots'}, individual {unit_noun} (n = {nlist})" + (f"; {what}" if what
                                                                                                    else "")
        if form != "box" and summary:
            body += f"; error bars, {err}"
    out = f"{title}. {body}."
    if extra:
        out += f" {extra}"
    if test:
        out += f" {two_sided(test['name'])[:1].upper() + two_sided(test['name'])[1:]}, {fmt_p(test.get('p'))}"
        if test.get("diff") is not None and test.get("lo") is not None:
            out += f" (difference {test['diff']:.3g}, 95% CI {test['lo']:.3g} to {test['hi']:.3g})"
        out += "."
        if test.get("pairs"):
            out += (" Brackets: " + "; ".join(f"{b} vs {a}, {fmt_p(p)}" for b, a, p in test["pairs"])
                    + (" (Tukey-adjusted)" if test.get("adjusted") else "") + ".")
    return out


# ------------------------------------------------------------------ what the figure check adds for a preset
def preset_checks(p, page, font_sizes, stroke_widths, letters, palette, panels_meta=()):
    """Rows {ok, text, key} for: text above the journal's maximum or below its minimum, lines thinner than its
    minimum, letter case, page height, unverified values, a palette not tested for colour blindness, and the
    flow / blot / image rules a panel reports about itself."""
    out = []
    lo, de, hi = text_limits(p)
    name = f"the {p['name']} format"
    body = [s for s in font_sizes if s > 0]
    if body:
        small, big = min(body), max(body)
        if small < lo - 0.05:
            out.append({"ok": False, "key": "text", "text": f"Text at {small:g} pt is under {name}'s {lo:g} pt minimum"})
        elif big > hi + 0.05:
            out.append({"ok": False, "key": "text", "text": f"Text at {big:g} pt is over {name}'s {hi:g} pt maximum"})
        else:
            out.append({"ok": True, "key": "text", "text": f"Text {small:g}–{big:g} pt, within {name}'s {lo:g}–{hi:g} pt"})
    lm = line_min(p)
    thin = [w for w in stroke_widths if 0 < w < lm - 1e-6]
    out.append({"ok": not thin, "key": "lines", "text": f"Every line at least {lm:g} pt" + (
        "" if p.get("line_min") else " (the journal does not say; the app's minimum)") if not thin else
        f"A line at {min(thin):g} pt is thinner than {name}'s {lm:g} pt minimum"})
    case = p["letter"].get("case")
    bad = [x for x in letters if x and ((case == "lower" and re.sub(r"[()]", "", x).isupper())
                                        or (case == "upper" and re.sub(r"[()]", "", x).islower()))]
    out.append({"ok": not bad, "key": "letters", "text": f"Panel letters {case}case, {letter_size(p):g} pt "
                f"{p['letter'].get('weight') or 'bold'}" if not bad else
                f"Panel letter {bad[0]} should be {case}case for {name}"})
    mh = p.get("max_height_mm")
    if mh:
        ok = page["height_mm"] <= mh + 0.05
        out.append({"ok": ok, "key": "height", "text": f"Page {page['height_mm']:g} mm tall, within {name}'s {mh:g} mm"
                    if ok else f"Page {page['height_mm']:g} mm tall: over {name}'s {mh:g} mm maximum"})
    if p.get("verified") is False:
        out.append({"ok": False, "key": "unverified", "warn": True,
                    "text": f"Some of {name}'s values are unverified ({', '.join(p.get('unverified') or [])}): "
                            f"check them against {p.get('rules_from')}'s author guide by hand"})
    info = PALETTES.get(palette_key(palette)) or {}
    if not palette_safe(palette_key(palette)):
        out.append({"ok": False, "key": "palette", "text": f"{info['name']} is not colour-blind safe: {info['note']}"})
    for m in panels_meta:
        for row in (m.get("checks") or []):
            out.append({"ok": bool(row.get("ok")), "key": row.get("key", "panel"),
                        "text": f"Panel {m.get('letter') or ''}: {row['text']}".replace("Panel : ", ""),
                        **({"warn": True} if row.get("warn") else {})})
    return out


# ------------------------------------------------------------------ built-in styles (the user's example figures)
# Each is a look read off the user's own example figures (style-examples/: a published paper's figures, never
# copied into the app); only these tokens and the sampled hex values (PALETTES "ex_*", "white_red") are kept. Named
# by what they look like, not by the paper. Applying one writes ordinary figure edits (figedits.py): the palette,
# "Show data as" and details; stored numbers never change, and the figure format's limits still win.
PROVENANCE = "from your example figures"
JOURNAL_PROVENANCE = "from the chart study of Cell, Nature and Science figures"
BUILTIN_STYLES = [
    {"slug": "builtin-violin-open-grey-blue", "name": "Violin, open dots · grey vs blue",
     "keywords": ["violin", "open circles", "grey vs blue", "median + quartiles", "stars, n.s."],
     "examples": ["r_B", "r_C", "r_D", "i_B", "i_F"], "chart_type": "violin", "palette": "ex_grey_blue",
     "show_as": "violin",
     "details": {"point_fill": "open", "shape_fill": "tint", "violin_lines": "quartiles", "summary": "none",
                 "point_size": 4.0, "p_format": "stars", "show_ns": True, "ns_text": "n.s.", "bracket_ends": "none",
                 "brackets": "all"},
     "what": "Control in black on a light grey violin, treatment in blue on a light blue violin; open circles (white "
             "fill, group-coloured edge); dashed median and dotted quartiles inside each violin; stars with n.s. over "
             "plain bracket lines."},
    {"slug": "builtin-violin-greens", "name": "Violin · greens",
     "keywords": ["violin", "green fill", "teal edges", "open circles", "stars, n.s."], "examples": ["r_E"],
     "chart_type": "violin", "palette": "ex_greens_violin", "show_as": "violin",
     "details": {"point_fill": "open", "shape_fill": "tint", "violin_lines": "quartiles", "summary": "none",
                 "point_size": 4.0, "p_format": "stars", "show_ns": True, "ns_text": "n.s.", "bracket_ends": "none",
                 "brackets": "all"},
     "what": "Green violins with teal edges and open circles; the second group's circles in the example's blue."},
    {"slug": "builtin-bars-paired-greens", "name": "Bars + paired lines · greens",
     "keywords": ["bar", "paired lines", "dark vs light green", "open circles", "star"],
     "examples": ["r_F", "r_G"], "chart_type": "bar", "palette": "ex_greens_bar", "show_as": "bar",
     "details": {"shape_fill": "tint", "point_fill": "open", "pairs": "lines", "pair_color": "group",
                 "summary": "none", "point_size": 4.0, "p_format": "stars", "show_ns": True, "ns_text": "n.s.",
                 "bracket_ends": "none", "brackets": "all"},
     "what": "A solid dark green bar and a light green bar (the mean), each subject's points joined by a dark green "
             "line, open circles, stars over a plain bracket line. Needs a subject or pair column to join points."},
    {"slug": "builtin-hist-stack", "name": "Stacked histograms · filled",
     "keywords": ["histogram", "stacked rows", "grey reference", "green fills", "orange highlight"],
     "examples": ["r_G_histograms"], "chart_type": "histogram", "palette": "ex_hist", "show_as": None,
     "details": {"hist_layout": "stacked", "hist_highlight": "last"},
     "what": "For flow histogram overlays: one offset row per group, a grey line for the reference (the first "
             "group), green fills, an orange fill for the highlighted (last) row, each row's label at its left."},
    {"slug": "builtin-feature-white-red", "name": "Feature plot · white to red",
     "keywords": ["white → red map", "italic gene names"], "examples": ["i_E"],
     "chart_type": "feature", "palette": None, "continuous": "white_red", "show_as": None, "details": {},
     "what": "For expression on an embedding: a white-to-red colour map (gene names are already drawn in italics). "
             "The map colours this analysis's density plots and marker dot plot."},
]


# the manners the best-drawn charts of the three journals share (docs/SCHEMATICS-DESIGN-STUDY.md, "Statistical
# charts"): an open frame with outward ticks (the drawing's own), a grey control against one accent, the points
# shown, exact P over plain brackets in Nature and Science, stars over ticked brackets in Cell
BUILTIN_STYLES += [
    {"slug": "builtin-journal-dots-grey-red", "name": "Dots, grey control · one accent",
     "keywords": ["dots", "grey control", "red accent", "mean ± error", "exact P", "plain brackets"],
     "examples": [], "provenance": JOURNAL_PROVENANCE, "chart_type": "dots", "palette": "j_grey_red",
     "show_as": "dots",
     "details": {"point_fill": "solid", "point_size": 3.5, "summary": "mean_error", "p_format": "p",
                 "brackets": "significant", "bracket_ends": "none", "show_ns": False},
     "what": "As most of the best Nature and Science charts: every sample a solid dot, the control in grey and the "
             "condition in red, the mean and its error bar in black, exact P over plain brackets for the "
             "comparisons that pass."},
    {"slug": "builtin-journal-bars-solid", "name": "Solid bars + open dots",
     "keywords": ["bar", "solid fill", "open circles", "stars", "ticked brackets"], "examples": [],
     "provenance": JOURNAL_PROVENANCE, "chart_type": "bar", "palette": "j_grey_red", "show_as": "bar",
     "details": {"bar_alpha": 1.0, "shape_fill": "translucent", "point_fill": "open", "point_size": 3.2,
                 "summary": "mean_error", "p_format": "stars", "brackets": "significant", "bracket_ends": "down",
                 "show_ns": False},
     "what": "As the Cell charts draw a bar: a solid bar from zero, every sample an open circle on it, a capped "
             "error bar, stars over brackets with their ends turned down."},
    {"slug": "builtin-journal-box-white", "name": "Box on white · dots",
     "keywords": ["box", "white fill", "coloured edges", "dots", "exact P"], "examples": [],
     "provenance": JOURNAL_PROVENANCE, "chart_type": "box", "palette": "j_blue_red", "show_as": "box",
     "details": {"shape_fill": "white", "point_fill": "solid", "point_size": 2.8, "p_format": "p",
                 "brackets": "significant", "bracket_ends": "none", "show_ns": False},
     "what": "A box plot as the journals' cleanest ones: white boxes edged in the group's colour, the samples as "
             "small dots over them, exact P over plain brackets."},
]


def builtin_styles():
    """The built-in styles as the lab styles list shows them, each marked built-in with its provenance."""
    return [{"slug": s["slug"], "name": s["name"], "builtin": True, "provenance": s.get("provenance", PROVENANCE),
             "keywords": s["keywords"], "examples": s["examples"], "what": s["what"], "palette": s.get("palette"),
             "continuous": s.get("continuous"), "chart_type": s["chart_type"], "created": None,
             "swatches": _swatches(s)} for s in BUILTIN_STYLES]


def _swatches(s):
    p = PALETTES.get(s.get("palette") or s.get("continuous") or "") or {}
    return list(p.get("fills") or [])[:2] + list(p.get("colors") or [])[:4] if p.get("fills") else list(p.get("colors") or [])[:6]


def builtin_style(slug):
    return next((s for s in BUILTIN_STYLES if s["slug"] == slug), None)


def apply_style(style, edits, preset_key=None, panels=()):
    """The figure edits a built-in style asks for, and notes on what it changed and what the format kept: its
    palette (the editor's per-group colours cleared so the palette shows), "Show data as" for every panel, its
    details for every panel and its continuous map. panels: panels.json's panels (to say where a style has nothing
    to restyle)."""
    from . import figedits as FE
    ed = FE.normalize(edits)
    notes = []
    if style.get("palette"):
        ed["palette"] = style["palette"]
        ed["colors"] = {}
        mx = PALETTES[style["palette"]].get("max_groups")
        notes.append(f"palette {PALETTES[style['palette']]['name']} ({style.get('provenance', PROVENANCE)})"
                     + (f"; made for {mx} groups, so colours repeat after that" if mx else ""))
    if style.get("continuous"):
        ed["continuous"] = style["continuous"]
        notes.append(f"continuous colour map {PALETTES[style['continuous']]['name']}")
    if style.get("show_as"):
        ed["show_as"] = {SCOPE_ALL: style["show_as"]}
    owned = {k for s in BUILTIN_STYLES for k in s["details"]}        # a style replaces another style's look
    det = {k: v for k, v in ((ed.get("details") or {}).get(SCOPE_ALL) or {}).items() if k not in owned}
    det.update(style.get("details") or {})
    ed["details"] = {**(ed.get("details") or {}), SCOPE_ALL: det}
    p = preset(preset_key)
    if style["slug"].startswith("builtin-violin") or style["slug"].startswith("builtin-bars"):
        if p["letter"].get("case") == "lower":
            notes.append(f"the examples use uppercase bold panel letters; the {p['name']} format asks for lowercase "
                         "(the format wins)")
    kinds = {(x.get("meta") or {}).get("kind") or x.get("kind") for x in panels or ()}
    ids = {x.get("id") for x in panels or ()}
    if style["chart_type"] == "histogram" and panels and "flow_histogram" not in ids:
        notes.append("no histogram panel in this analysis: the palette applies to the other panels")
    if style["chart_type"] == "feature" and panels:
        notes.append("this analysis stores no per-gene values on its UMAP, so no feature plot is drawn; the map "
                     "colours its density plots and marker dot plot" if ("scrna_dotplot" in ids or "flow_representatives"
                                                                         in ids) else
                     "no panel here uses a continuous colour map (feature plots need per-gene values on a UMAP)")
    if style.get("show_as") and panels and "results" not in kinds:
        notes.append("no group panels here to show as " + FORMS[style["show_as"]]["label"].lower())
    ed["match"] = {"style": style["slug"], "style_name": style["name"], "palette": style.get("palette"),
                   "chart_type": style["chart_type"], "scope": SCOPE_ALL, "notes": notes[:6]}
    return ed, notes
