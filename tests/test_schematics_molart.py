"""Proteins redrawn flat: their shapes, poses and part colours."""
import pytest

from benchanalyst.schematics import glyphs as G
from benchanalyst.schematics import styles as S
from benchanalyst.schematics.svg import Doc

NAMES = ("kinase", "tf", "enzyme", "receptor_y", "antibody")


def _draw(name, style="flat", **pose):
    doc = Doc(S.get(style), 300, 300)
    g = G.GLYPHS[name]
    return G.draw(doc, name, 150, 150, g.w * 3, g.h * 3, params=pose or None)


@pytest.mark.parametrize("name", NAMES)
def test_flat_in_every_style(name):
    for st in S.STYLES:
        svg = _draw(name, st)
        assert "<path" in svg and "Gradient" not in svg, (name, st)


def test_poses_add_what_they_name():
    assert _draw("kinase") != _draw("kinase", atp=True)
    assert _draw("tf") != _draw("tf", dimer=True)
    assert _draw("enzyme") != _draw("enzyme", substrate=True)
    assert _draw("receptor_y") != _draw("receptor_y", tips=True)


def test_parts_take_their_own_colours():
    assert 'fill="#123456"' in _draw("antibody", colors={"light chain": "#123456"})
    assert 'fill="#654321"' in _draw("kinase", colors={"n-lobe": "#654321"})
    assert 'fill="#112233"' in _draw("tf", dimer=True, colors={"right": "#112233"})
    assert G.part_at("kinase", "cleft") and G.part_at("enzyme", "active site") and G.part_at("antibody", "fab")


def test_no_gloss_where_the_style_draws_no_highlights():
    flat = _draw("rnap")
    cel = _draw("rnap", "cell")                          # no style draws gloss now: cell's volume is two flat tones
    assert 'fill="#FFFFFF" fill-opacity' not in flat and 'fill="#FFFFFF" fill-opacity' not in cel
    assert "url(#cel-" in cel and "url(#" not in flat
