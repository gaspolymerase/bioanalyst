"""The natural colour table: the colours things have of themselves (flesh, blood, a vein, fat, bone, a leaf, fur, an
insect's chitin, glass), one soft family each, at a few fixed lightness tiers.

Elements carry their own natural colours (a mouse's pink ears, a liver's red-brown, a fly's tan) through Pen.nat.
Written one by one, about 130 hexes had drifted into near-duplicates: six pinks a hair apart, four bloods, three
ivories. Pen.nat now snaps a natural colour to the nearest entry of this table when one is close (within SNAP in
OKLab), so the same flesh is the same pink in every element and a figure's naturals agree with each other. A colour
far from every entry (a deliberate accent) is left as it is, softened as before.

A spec may name an entry as a colour: "blood", "flesh light", "leaf deep", "fur dark" (a bare family name is its
mid tier, or the deep one for blood, vein, leaf and melanin; "blood mid" asks for the mid tier itself).

    table()               {name: hex}
    nearest(hex)          (name, hex, distance)
    snap(hex)             the table's colour if one is within SNAP, else the hex
"""

from __future__ import annotations

import math
from functools import lru_cache

from . import styles as S

# family: (OKLCH hue, the family's chroma at its mid tier)
FAMILIES = {
    "flesh": (30, 0.080),        # skin, ears, paws, a snout, pink tissue
    "blood": (28, 0.125),        # arteries, blood, muscle red
    "vein": (248, 0.110),        # veins, deoxygenated blood
    "fat": (90, 0.090),          # fat, yolk, lipid
    "bone": (86, 0.035),         # bone, cartilage, ivory, tendon
    "bile": (128, 0.105),        # gallbladder, bile, a pale yellow-green
    "leaf": (142, 0.125),        # leaves, chlorophyll
    "fur": (66, 0.055),          # brown fur, wood, bark
    "chitin": (75, 0.100),       # an insect's tan, amber
    "soil": (72, 0.060),         # soil, sand, dry straw
    "glass": (240, 0.020),       # glass, water, a cornea
    "steel": (252, 0.012),       # steel, plastic, instrument grey
    "lilac": (300, 0.090),       # stained nuclei, lamina, pale violet tissue
    "melanin": (60, 0.050),      # dark pigment, brown-black hair, a dark eye
}
TIERS = {"pale": 0.93, "light": 0.865, "": 0.78, "mid": 0.78, "deep": 0.62, "dark": 0.48}
DIM = {"pale": 0.45, "light": 0.7, "": 1.0, "mid": 1.0, "deep": 1.0, "dark": 0.8}
SNAP = 0.04
MAIN = {"blood": "deep", "vein": "deep", "leaf": "deep", "melanin": "deep"}   # the tier a bare name means


def _entry(family, tier):
    h, c = FAMILIES[family]
    L = TIERS[tier]
    if family == "melanin":
        L = {"pale": .80, "light": .70, "": .58, "mid": .58, "deep": .45, "dark": .34}[tier]
    c = min(c * DIM[tier], S.max_chroma(L, h) * S.SOFT_SHARE)
    return S.from_oklch(L, c, h)


@lru_cache(maxsize=1)
def table():
    out = {}
    for fam in FAMILIES:
        for tier in ("pale", "light", "", "deep", "dark"):
            out[(fam + " " + tier).strip()] = _entry(fam, tier)
    return out


def _lab(hexc):
    L, C, h = S.to_oklch(hexc)
    return L, C * math.cos(math.radians(h)), C * math.sin(math.radians(h))


@lru_cache(maxsize=1024)
def nearest(hexc):
    a = _lab(hexc)
    best = min(((math.dist(a, _lab(v)), k, v) for k, v in table().items()))
    return best[1], best[2], best[0]


@lru_cache(maxsize=1024)
def snap(hexc):
    name, v, d = nearest(hexc.upper())
    return v if d <= SNAP else hexc


def lookup(name):
    """A table colour by name ("blood", "flesh light", "flesh-light", "fur_dark"), or None."""
    k = " ".join(str(name).strip().lower().replace("-", " ").replace("_", " ").split())
    if k.endswith(" mid"):
        return table().get(k[:-4].strip())
    if k in MAIN:
        k = f"{k} {MAIN[k]}"
    return table().get(k)
