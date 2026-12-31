"""Colour themes: a palette for every role, made from four hues and a rule for how light each role is.

A style says how a figure is drawn (lines, corners, fills, type). A theme says only which colours it uses, so any
theme goes with any style: {"style": "flat", "theme": "sage"} in a spec, or S.get({"base": "nature", "theme":
"violet"}). A palette given beside a theme still wins for the roles it names.

The rule comes from the palettes of the schematics kept after screening (docs/SCHEMATICS-DESIGN-STUDY.md, "Colour"):
three or four hues on a quiet grey of their own temperature, each hue used at a few fixed lightness tiers, never a
new hue for a new thing.

    pale   L .93  large grounds: tissue, liquid, lipid
    light  L .865 cells and compartments
    mid    L .775 organelles, small molecules, a lighter second molecule
    deep   L .60  molecules and the things a figure is about (yellow hues sit higher: a deep yellow reads as olive)
    ink    L .30  text-like marks: genes, activation arrows

The hues are named by their job, not their colour: "subject" (the new thing), "reference" (what it is compared
with), "third" (one more thing worth marking), "fourth" (a kinase, a nucleus, a drug) and the neutral (structure,
controls, context). Each theme below is the hues of one family of kept figures, read from their measured palettes.

    THEMES                          name -> {name, use, hues..}
    palette(theme, dark=False)      a full palette for a theme key or a dict of hues
    public()                        [{key, name, use, swatch}] for a picker
"""

from . import styles as S

# a theme: subject, reference, third, fourth hues (OKLCH degrees), the neutral's hue and chroma, how vivid the
# colours run (a factor on every tier's chroma; "<job>_vivid" for one hue), which hues the three cells take, and
# "roles": {role: job} where a role takes another hue than the rule gives it
THEMES = {
    "coral": {"name": "Coral and blue", "use": "The commonest family: a warm coral subject against a cool blue "
              "reference, sand and lilac for the rest",
              "subject": 26, "reference": 250, "third": 82, "fourth": 300, "neutral": (250, 0.012), "vivid": 1.0},
    "sage": {"name": "Sage", "use": "Greens and straw with a terracotta subject: plants, microbiomes, metabolism",
             "subject": 32, "reference": 145, "third": 98, "fourth": 62, "neutral": (110, 0.012), "vivid": 0.9,
             "cells": ("reference", "third", "fourth")},
    "violet": {"name": "Violet and orange", "use": "A purple subject with mint and orange beside it: immunology, "
               "signalling", "subject": 292, "reference": 160, "third": 48, "fourth": 335,
               "neutral": (285, 0.014), "vivid": 1.1, "cells": ("subject", "reference", "third")},
    "teal": {"name": "Teal and rose", "use": "Teal grounds, a rose subject, gold for a third thing",
             "subject": 8, "reference": 185, "third": 78, "fourth": 305, "neutral": (200, 0.012), "vivid": 1.0},
    "sun": {"name": "Sunlit", "use": "Pale yellow and green grounds with a deep blue subject: bright, for talks",
            "subject": 262, "reference": 145, "third": 85, "fourth": 335, "neutral": (85, 0.01), "vivid": 1.05,
            "cells": ("third", "reference", "subject")},
    "bloom": {"name": "Bloom", "use": "Leaf green against a pink subject, violet beside them: plants, development",
              "subject": 350, "reference": 140, "third": 85, "fourth": 300, "neutral": (130, 0.01), "vivid": 0.95,
              "cells": ("reference", "subject", "third")},
    "mist": {"name": "Mist", "use": "Blue-grey almost everywhere and one warm accent: the quietest, for dense "
             "figures", "subject": 32, "reference": 262, "third": 75, "fourth": 290, "neutral": (262, 0.025),
             "vivid": 0.55, "subject_vivid": 1.0, "cells": ("reference", "fourth", "third"),
             "roles": {"tissue": "reference", "mitochondrion": "third"}},
    "earth": {"name": "Earth", "use": "Clay and slate, low chroma: a printed-page look",
              "subject": 30, "reference": 268, "third": 70, "fourth": 160, "neutral": (60, 0.012), "vivid": 0.6},
}

# a chart in a theme (figstyle's theme palettes): the control's grey and the four hues each at its own lightness,
# so any two stay apart for colour-blind readers too (checked by palettes.check); chosen per theme by that check
CHART_L = {"coral": [0.8, 0.58, 0.62, 0.76, 0.4],
           "sage": [0.8, 0.66, 0.5, 0.76, 0.4],
           "violet": [0.8, 0.5, 0.5, 0.76, 0.4],
           "teal": [0.8, 0.5, 0.62, 0.76, 0.4],
           "sun": [0.7, 0.5, 0.5, 0.82, 0.4],
           "bloom": [0.7, 0.58, 0.5, 0.82, 0.4],
           "mist": [0.8, 0.5, 0.62, 0.76, 0.4],
           "earth": [0.7, 0.58, 0.5, 0.82, 0.4]}
_CHART_C = (0.15, 0.13, 0.13, 0.11)


def chart_colors(theme):
    """The theme's colours for a chart's groups: its grey (the control), then subject, reference, third, fourth."""
    th = THEMES[theme]
    nh, nc = th.get("neutral", (250, 0.012))
    Ls = CHART_L.get(theme, [0.8, 0.58, 0.62, 0.76, 0.4])
    out = [S.from_oklch(Ls[0], min(0.03, nc * 2), nh)]
    for job, L, C in zip(("subject", "reference", "third", "fourth"), Ls[1:], _CHART_C):
        out.append(S.from_oklch(L, C * float(th.get(job + "_vivid", th.get("vivid", 1.0))), th[job]))
    return out


# lightness and chroma of each tier, on a light page and on a dark one (where grounds are dark and marks light)
_TIERS = {"pale": (0.93, 0.035), "light": (0.865, 0.062), "mid": (0.775, 0.095), "deep": (0.60, 0.13),
          "ink": (0.30, 0.03)}
_DARK = {"pale": (0.30, 0.035), "light": (0.36, 0.06), "mid": (0.58, 0.09), "deep": (0.78, 0.13),
         "ink": (0.92, 0.01)}

# role -> (hue job, tier)
_ROLES = {
    "subject": ("subject", "deep"), "accent": ("subject", "deep"), "inhibit": ("subject", "deep"),
    "tf": ("subject", "deep"), "pathogen": ("subject", "deep"),
    "reference": ("reference", "deep"), "accent_2": ("reference", "deep"), "protein": ("reference", "deep"),
    "receptor": ("reference", "deep-"), "dna": ("reference", "mid"),
    "third": ("third", "mid"), "highlight": ("third", "mid"), "small_molecule": ("third", "mid"),
    "ligand": ("third", "deep"), "rna": ("third", "deep"),
    "kinase": ("fourth", "deep"), "drug": ("fourth", "deep"), "enzyme": ("fourth", "mid"),
    "nucleus": ("fourth", "light+"),
    "organelle": ("third", "light"), "mitochondrion": ("subject", "light+"), "lipid": ("third", "pale"),
    "tissue": ("subject", "pale"), "liquid": ("reference", "pale"),
    "gene": ("neutral", "ink"), "activate": ("neutral", "ink"), "antibody": ("neutral", "deep"),
    "membrane": ("neutral", "mid"), "organism": ("neutral", "mid"), "neutral": ("neutral", "mid"),
    "equipment": ("neutral", "light"), "control": ("neutral", "light"),
}


_JOBS = ("subject", "reference", "third", "fourth", "neutral")


def _tier(name, dark):
    t = _DARK if dark else _TIERS
    if name.endswith("+"):               # a step deeper than the tier (a nucleus inside a light cell)
        L, C = t[name[:-1]]
        return L + (0.05 if dark else -0.04), C * 1.25
    if name.endswith("-"):               # a step darker than deep (a receptor beside a protein of its hue)
        L, C = t[name[:-1]]
        return L + (0.06 if dark else -0.08), C
    return t[name]


# the most chroma any theme colour takes: the median of the most saturated colour in the 150 figures the user kept
# (0.118) and a little over; the ten they turned down ran at 0.147, darker, with more hues
C_MAX = S.SOFT_C                          # the same cap the styles are softened to (styles.soften)


def _yellow(h):
    return 65 <= h % 360 <= 115


def palette(theme, dark=False):
    """Every role's colour for a theme (a key of THEMES, or a dict with the same hue keys)."""
    th = THEMES.get(theme) if isinstance(theme, str) else theme
    if not isinstance(th, dict):
        return {}
    vivid = float(th.get("vivid", 1.0))
    nh, nc = th.get("neutral", (250, 0.012))

    def colour(job, tier):
        L, C = _tier(tier, dark)
        if job == "neutral":
            if tier == "deep":
                L = 0.66 if dark else 0.56
            return S.from_oklch(L, nc * (1.6 if tier == "ink" else 1.0), nh)
        h = float(th.get(job, 0))
        C = C * float(th.get(job + "_vivid", vivid)) / vivid
        if _yellow(h) and not dark and tier.startswith(("deep", "mid")):
            L = L + (0.12 if tier.startswith("deep") else 0.06)   # a yellow keeps its colour only when light
        return S.from_oklch(L, min(C * vivid, C_MAX), h)

    jobs = th.get("roles") or {}
    out = {role: colour(jobs.get(role, job) if jobs.get(role) in _JOBS else job, tier)
           for role, (job, tier) in _ROLES.items()}
    cells = th.get("cells", ("reference", "subject", "third"))
    for role, job in zip(("cell", "cell_2", "cell_3"), cells):
        out[role] = colour(job if job in _JOBS else "reference", "light")
    return out


def public():
    out = []
    for k, t in THEMES.items():
        pal = palette(k)
        out.append({"key": k, "name": t["name"], "use": t["use"], "palette": pal,
                    "swatch": [pal[r] for r in ("subject", "reference", "third", "kinase", "cell", "neutral")]})
    return out
