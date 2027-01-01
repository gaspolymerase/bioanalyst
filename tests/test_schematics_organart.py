"""Organs and organelles redrawn flat: liver, intestine, rough ER, heart."""

import re

from benchanalyst.schematics import glyphs as G
from benchanalyst.schematics import styles as S
from benchanalyst.schematics.svg import Doc


def _svg(name, style="flat", pose=None):
    d = Doc(style, 200, 160)
    return G.draw(d, name, 100, 80, 160, 120, params=pose or {})


def test_each_draws_in_every_style_without_gradients_in_flat():
    for n in ("liver", "intestine", "er", "heart"):
        for st in S.STYLES:
            assert "<path" in _svg(n, st), (n, st)
        assert "Gradient" not in _svg(n, "flat"), n


def test_parts_are_named():
    for n, parts in (("liver", {"gallbladder"}), ("intestine", {"colon", "small"}), ("er", {"ribosome"}),
                     ("heart", {"aorta", "vena cava"})):
        assert parts <= set(G.PARTS[n]), n
        assert all(0 <= x <= 1 and 0 <= y <= 1 for x, y in G.PARTS[n].values()), n


def test_smooth_er_has_no_ribosomes_and_ribosomes_recolour():
    rough, smooth = _svg("er"), _svg("er", pose={"smooth": True})
    assert rough.count("<circle") > 40 and smooth.count("<circle") == 0
    blue = _svg("er", pose={"colors": {"ribosome": "#4B5A8A"}})
    assert "#4B5A8A".lower() in blue.lower()


def test_parts_recolour():
    assert "#7fa6d6" in _svg("liver", pose={"colors": {"gallbladder": "#7FA6D6"}}).lower()
    assert "#336699" in _svg("intestine", pose={"colors": {"colon": "#336699"}}).lower()
    assert "#224488" in _svg("heart", pose={"colors": {"vein": "#224488"}}).lower()


def test_outlines_are_the_fills_own_hue_in_flat():
    svg = _svg("liver")
    fills = {c.lower() for c in re.findall(r'fill="(#[0-9A-Fa-f]{6})"', svg)}
    strokes = {c.lower() for c in re.findall(r'stroke="(#[0-9A-Fa-f]{6})"', svg)}
    assert strokes and not (strokes & {"#000000", "#1a1a1a"})
    assert {S.edge_tone(c).lower() for c in fills} & strokes


def test_person_rbc_plasmid_redrawn():
    for n in ("human", "human_female", "rbc", "plasmid"):
        for st in S.STYLES:
            assert re.search(r"<(path|circle|ellipse)", _svg(n, st)), (n, st)
    assert "#aa3366" in _svg("human_female", pose={"colors": {"hair": "#AA3366"}}).lower()
    # (drawn large a plain plasmid carries a vector's usual parts of itself, so the count is made on the icon)
    plain, more = _svg("plasmid", pose={"detail": "simple"}), _svg("plasmid", pose={"parts": True, "detail": "simple"})
    assert more.count("<path") >= plain.count("<path") + 2          # each further part is one more arc
    own = Doc("flat", 200, 160)
    assert "#c96a2b" in G.draw(own, "plasmid", 100, 80, 120, 120, color="#C96A2B").lower()
