"""Colour maths for the figure palettes: OKLab / OKLCH, the colour-vision simulation and the palette checks.

The checks are a port of the dataviz skill's validator (validate_palette.js), with its thresholds, so a palette is
judged the same way in the app, in the tests and on the command line:

    lightness band   OKLCH L within 0.43-0.77 (on a light surface): too dark or too light a mark stops reading
    chroma floor     OKLCH C >= 0.10: below it a hue reads as grey
    CVD separation   Euclidean OKLab distance x100 between neighbouring colours under protanopia and deuteranopia
                     (Machado, Oliveira & Fernandes 2009, severity 1.0): >= 8 passes, 6-8 is a floor that needs
                     labels, < 6 fails (not colour-blind safe)
    normal vision    the same distance without simulation: >= 15, or neighbours are hard to tell apart for anyone
    contrast         WCAG ratio of each colour against the paper: >= 3:1, else the mark needs a label

Figures print on white, so the surface is #FFFFFF in both of the app's themes. Neighbouring pairs are what touch in
bars, boxes and lines (the validator's default); scatter-like panels (an embedding coloured by type) use every pair.

    oklch(hex) / from_oklch(L, C, h)      conversions (out-of-gamut colours are brought in by lowering chroma)
    check(colors, pairs="adjacent")       the five checks, as data
    labels(result)                        the short labels a palette carries for each check it does not pass
    harmony_suggestions(hex, palette)     tints, shades and related hues of a colour (the colour picker)
"""

import math

BAND = (0.43, 0.77)            # OKLCH L on a light surface
CHROMA_FLOOR = 0.10
CVD_TARGET, CVD_FLOOR = 8.0, 6.0
NORMAL_FLOOR = 15.0
CONTRAST_MIN = 3.0
PAPER = "#FFFFFF"

MACHADO = {
    "protan": ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216), (-0.003882, -0.048116, 1.051998)),
    "deutan": ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413), (-0.011820, 0.042940, 0.968881)),
    "tritan": ((1.255528, -0.076749, -0.178779), (-0.078411, 0.930809, 0.147602), (0.004733, 0.691367, 0.303900)),
}
VISION_WORDS = {"protan": "protanopia", "deutan": "deuteranopia", "tritan": "tritanopia", None: "normal vision"}


def _srgb(h):
    h = str(h).strip().lstrip("#")
    return [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]


def _to_lin(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _from_lin(c):
    c = min(max(c, 0.0), 1.0)
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def lin(h):
    return [_to_lin(c) for c in _srgb(h)]


def _oklab_lin(rgb):
    r, g, b = rgb
    l_ = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m_ = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s_ = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    return (0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
            1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
            0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_)


def oklab(h):
    return _oklab_lin([max(0.0, c) for c in lin(h)])


def oklch(h):
    """(L 0-1, C, hue in degrees)."""
    L, a, b = oklab(h)
    return L, math.hypot(a, b), math.degrees(math.atan2(b, a)) % 360


def _lin_from_oklab(L, a, b):
    l_ = L + 0.3963377774 * a + 0.2158037573 * b
    m_ = L - 0.1055613458 * a - 0.0638541728 * b
    s_ = L - 0.0894841775 * a - 1.2914855480 * b
    l, m, s = l_ ** 3, m_ ** 3, s_ ** 3
    return (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
            -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
            -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)


def from_oklch(L, C, h):
    """The sRGB hex of an OKLCH colour; outside the gamut, chroma is lowered until it fits (hue and lightness kept)."""
    L = min(max(float(L), 0.0), 1.0)
    c = max(float(C), 0.0)
    for _ in range(60):
        a, b = c * math.cos(math.radians(h)), c * math.sin(math.radians(h))
        rgb = _lin_from_oklab(L, a, b)
        if all(-1e-4 <= x <= 1 + 1e-4 for x in rgb):
            break
        c *= 0.95
    return "#{:02X}{:02X}{:02X}".format(*(int(round(_from_lin(x) * 255)) for x in rgb))


def _sim(h, kind):
    r = lin(h)
    if not kind:
        return r
    M = MACHADO[kind]
    return [min(max(sum(M[i][j] * r[j] for j in range(3)), 0.0), 1.0) for i in range(3)]


def delta_e(h1, h2, kind=None):
    """Euclidean OKLab distance x100 (the validator's ΔE), under a simulated vision or none."""
    a, b = _oklab_lin(_sim(h1, kind)), _oklab_lin(_sim(h2, kind))
    return 100 * math.dist(a, b)


def _lum(h):
    r, g, b = lin(h)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b=PAPER):
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def check(colors, pairs="adjacent", surface=PAPER):
    """The validator's checks on a categorical palette, as data:
    {band: {ok, off: [[hex, L]]}, chroma: {ok, grey: [[hex, C]]}, cvd: {state, worst: {a, b, vision, de}, tritan},
     normal: {ok, worst}, contrast: {ok, pale: [[hex, ratio]]}, pairs, ok}. ok: no hard failure (the validator's exit 0)."""
    cols = [c.upper() for c in colors]
    n = len(cols)
    off = [[c, round(oklch(c)[0], 3)] for c in cols if not BAND[0] <= oklch(c)[0] <= BAND[1]]
    grey = [[c, round(oklch(c)[1], 3)] for c in cols if oklch(c)[1] < CHROMA_FLOOR]
    plist = ([(i, j) for i in range(n) for j in range(i + 1, n)] if pairs == "all"
             else [(i, i + 1) for i in range(n - 1)])
    worst = None
    for kind in ("protan", "deutan"):
        for i, j in plist:
            d = delta_e(cols[i], cols[j], kind)
            if worst is None or d < worst["de"]:
                worst = {"a": cols[i], "b": cols[j], "vision": VISION_WORDS[kind], "de": round(d, 1)}
    tri = min((delta_e(cols[i], cols[j], "tritan") for i, j in plist), default=99.0)
    wd = worst["de"] if worst else 99.0
    state = "pass" if wd >= CVD_TARGET else "floor" if wd >= CVD_FLOOR else "fail"
    nworst = None
    for i, j in plist:
        d = delta_e(cols[i], cols[j])
        if nworst is None or d < nworst["de"]:
            nworst = {"a": cols[i], "b": cols[j], "vision": "normal vision", "de": round(d, 1)}
    nd = nworst["de"] if nworst else 99.0
    pale = [[c, round(contrast(c, surface), 2)] for c in cols if contrast(c, surface) < CONTRAST_MIN]
    out = {"band": {"ok": not off, "off": off}, "chroma": {"ok": not grey, "grey": grey},
           "cvd": {"state": state, "worst": worst, "tritan": round(tri, 1)},
           "normal": {"ok": nd >= NORMAL_FLOOR, "worst": nworst}, "contrast": {"ok": not pale, "pale": pale},
           "pairs": pairs}
    out["ok"] = out["band"]["ok"] and out["chroma"]["ok"] and state != "fail" and out["normal"]["ok"]
    return out


# the label a palette carries for each hard check it does not pass (the validator's FAILs; the editor shows the
# first as a badge). Contrast under 3:1 and colour-vision separation in the 6-8 band are the validator's WARNs: they
# ask for labels next to the marks, which every figure here has (group names under the columns, legends), so they
# appear in the palette's sentence, not as a label.
LABEL_WORDS = {
    "cvd": "not colour-blind safe",
    "normal": "neighbours look alike",
    "grey": "greys by design",
    "low_chroma": "low-chroma colours",
    "black": "includes black",
    "dark": "very dark colours",
    "light": "pale colours",
}


def labels(result, intended=()):
    """[label] for each hard check a palette does not pass, most important first. intended: checks failed on
    purpose (a greyscale palette's greys); they still get a label, worded as a choice, so nothing is hidden."""
    out = []
    if result["cvd"]["state"] == "fail":
        out.append(LABEL_WORDS["cvd"])
    if not result["normal"]["ok"]:
        out.append(LABEL_WORDS["normal"])
    greys = [c for c, ch in result["chroma"]["grey"] if oklch(c)[0] >= 0.2]
    if greys:
        out.append(LABEL_WORDS["grey"] if "chroma" in intended or all(oklch(c)[1] < 0.02 for c in greys)
                   else LABEL_WORDS["low_chroma"])
    off = result["band"]["off"]
    if any(L < 0.2 for _, L in off) or any(oklch(c)[0] < 0.2 for c, _ in result["chroma"]["grey"]):
        out.append(LABEL_WORDS["black"])
    if any(0.2 <= L < BAND[0] for _, L in off):
        out.append(LABEL_WORDS["dark"])
    if any(L > BAND[1] for _, L in off):
        out.append(LABEL_WORDS["light"])
    return out


def failed_checks(result):
    """The validator's hard FAILs for a result: band, chroma, cvd, normal."""
    return [k for k, bad in (("band", not result["band"]["ok"]), ("chroma", not result["chroma"]["ok"]),
                             ("cvd", result["cvd"]["state"] == "fail"), ("normal", not result["normal"]["ok"])) if bad]


def summary(result):
    """One sentence on what the checks found, with the worst pair."""
    w = result["cvd"]["worst"]
    bits = []
    if w is None:
        bits.append("One colour")
    elif result["cvd"]["state"] == "pass":
        bits.append(f"Neighbouring colours stay apart with protanopia and deuteranopia (closest ΔE {w['de']:g})")
    elif result["cvd"]["state"] == "floor":
        bits.append(f"{w['a']} and {w['b']} come close with {w['vision']} (ΔE {w['de']:g}, 8 wanted): label the groups")
    else:
        bits.append(f"Not colour-blind safe: {w['a']} and {w['b']} merge with {w['vision']} (ΔE {w['de']:g})")
    nw = result["normal"]["worst"]
    if nw and not result["normal"]["ok"]:
        bits.append(f"{nw['a']} and {nw['b']} look alike to anyone (ΔE {nw['de']:g}, 15 wanted)")
    grey = [c for c, ch in result["chroma"]["grey"] if ch < 0.02]
    low = [c for c, ch in result["chroma"]["grey"] if ch >= 0.02]
    if grey:
        bits.append("greys: " + ", ".join(grey))
    if low:
        bits.append("low chroma (reads greyish): " + ", ".join(low))
    if result["band"]["off"]:
        bits.append("outside the lightness band 0.43-0.77: " + ", ".join(c for c, _ in result["band"]["off"]))
    if result["contrast"]["pale"]:
        bits.append("under 3:1 on white, so labelled in the figure: "
                    + ", ".join(f"{c} ({r:g}:1)" for c, r in result["contrast"]["pale"]))
    return "; ".join(bits) + "."


def harmony_suggestions(hexc, palette=()):
    """Colours that sit well with hexc, built in OKLCH: its tints and shades (same hue and chroma balance), its
    analogous hues (±30°) and its complement (180°) at the same lightness and chroma, and the tints and shades of
    the palette's other colours. [{group, colors: [hex]}]."""
    L, C, h = oklch(hexc)
    C = max(C, 0.0)
    steps = [0.32, 0.42, 0.52, 0.62, 0.72, 0.82, 0.90]
    shades = [from_oklch(x, C * (1 - abs(x - L) * 0.6), h) for x in steps]
    related = [from_oklch(L, C, (h + d) % 360) for d in (-30, 30, 150, 180, 210)]
    pal = []
    for p in palette or ():
        if p.upper() == str(hexc).upper():
            continue
        pl, pc, ph = oklch(p)
        pal += [from_oklch(min(0.9, pl + 0.15), pc * 0.75, ph), p.upper(), from_oklch(max(0.3, pl - 0.15), pc, ph)]
    dedupe = lambda xs: list(dict.fromkeys(x.upper() for x in xs))   # noqa: E731
    return [{"group": "Tints and shades", "colors": dedupe(shades)},
            {"group": "Analogous and complementary", "colors": dedupe(related)},
            {"group": "From the palette", "colors": dedupe(pal)[:12]}]
