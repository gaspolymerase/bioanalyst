"""The mouse in its views and the scenes built from it."""
import re

import pytest

from benchanalyst.schematics import fauna as F
from benchanalyst.schematics import glyphs as G
from benchanalyst.schematics import styles as S
from benchanalyst.schematics.svg import Doc

SCENES = ("mouse_head_fixed", "stereotaxic_frame", "mouse_injection", "running_wheel", "open_field", "water_maze",
          "rotarod", "tail_suspension")


def _draw(name, style="flat", **pose):
    doc = Doc(S.get(style), 300, 300)
    g = G.GLYPHS[name]
    return G.draw(doc, name, 150, 150, g.w * 3, g.h * 3, params=pose or None)


@pytest.mark.parametrize("view", list(F.MOUSE_VIEWS))
def test_every_view_draws_flat_in_every_style(view):
    for st in S.STYLES:
        svg = _draw("mouse", st, view=view)
        assert "<path" in svg and "Gradient" not in svg, (view, st)


def test_views_are_different_drawings_and_aliases_find_them():
    seen = {_draw("mouse", view=v) for v in F.MOUSE_VIEWS}
    assert len(seen) == len(F.MOUSE_VIEWS)
    assert F.mouse_view({"view": "dorsal"}) == "top" and F.mouse_view({"view": "Belly-up"}) == "supine"
    assert F.mouse_view({"view": "nonsense"}) == "side" and F.mouse_view(None) == "side"


def test_each_part_takes_its_own_colour():
    plain = _draw("mouse")
    own = _draw("mouse", colors={"fur": "#123456", "tail": "#00AA00", "ear": "#AA0000"})
    assert "#123456" not in plain and 'fill="#123456"' in own
    assert 'stroke="#00AA00"' in own and 'fill="#AA0000"' in own
    # the outline is a darker tone of the part's own colour, never black mixed in
    assert f'stroke="{S.edge_tone("#123456")}"' in own


def test_a_view_keeps_its_proportions_in_any_box():
    doc = Doc(S.get("flat"), 400, 400)
    tall = G.draw(doc, "mouse", 200, 200, 200, 40, params={"view": "rear"})
    xs = [float(x) for x in re.findall(r"M([\d.]+),", tall)]
    assert max(xs) - min(xs) < 40                  # an upright mouse in a wide box stays narrow


def test_parts_follow_the_view_and_the_facing():
    side, top = G.part_at("mouse", "head"), G.part_at("mouse", "head", {"view": "top"})
    assert side[0] > .6 and top[0] > .6
    left = G.part_at("mouse", "head", {"facing": "left"})
    assert abs(left[0] + side[0] - 1) < 1e-6
    assert G.part_at("mouse", "abdomen", {"view": "supine"})
    assert G.part_at("mouse", "lung") == (.47, .5)  # what older figures point at is still there


@pytest.mark.parametrize("name", SCENES)
def test_scenes_draw_in_every_style_and_recolour_the_mouse(name):
    for st in S.STYLES:
        assert "<path" in _draw(name, st)
    assert 'fill="#3A3B40"' in _draw(name, colors={"fur": "#3A3B40"})
    assert G.PARTS[name] and G.find(G.GLYPHS[name].aliases[0]).name == name


def test_scene_options_change_the_drawing():
    assert _draw("mouse_head_fixed") != _draw("mouse_head_fixed", under="wheel")
    assert _draw("mouse_head_fixed") != _draw("mouse_head_fixed", objective=True)
    tools = {_draw("stereotaxic_frame", tool=t) for t in ("syringe", "fiber", "electrode", "drill", "cannula")}
    assert len(tools) == 5
    routes = {_draw("mouse_injection", route=r) for r in ("ip", "sc", "iv", "oral", "im", "ro", "in")}
    assert len(routes) == 7
    # drawn large, the scene is the 3D mouse (toonart) and its syringe holds the dose as a stroke; the flat
    # drawing (an icon, or "detail": "simple") fills the barrel with it
    assert "#FF00FF" in _draw("mouse_injection", liquid="#FF00FF").upper()
    assert 'fill="#FF00FF"' in _draw("mouse_injection", liquid="#FF00FF", detail="simple")
    assert _draw("open_field") != _draw("open_field", track=False)


def test_every_injection_route_drawn_large_is_its_3d_scene():
    from benchanalyst.schematics import toon
    if not toon.available():
        pytest.skip("no toon libraries")
    for r in ("ip", "sc", "iv", "oral", "im", "ro", "in"):
        big = _draw("mouse_injection", route=r)
        assert "data-part=" in big and 'data-part="body"' in big, r       # the 3D mouse, not the flat one
        assert big != _draw("mouse_injection", route=r, detail="simple"), r
    assert "#3A6E5B" in _draw("mouse_injection", route="in", colors={"pipette": "#3A6E5B"}).upper()


def test_a_hanging_mouse_draws_its_own_tail_into_the_tape():
    plain, tailless = _draw("mouse"), _draw("mouse", tail=False)
    assert tailless != plain and len(tailless) < len(plain)
    # the flat drawing (drawn large, the scene is the 3D mouse hung from its bar; see test_schematics_toonart)
    hanging = _draw("tail_suspension", colors={"tail": "#00AA00"}, detail="simple")
    assert 'transform="rotate(90' in hanging                    # the mouse head down
    assert hanging.count('stroke="#00AA00"') == 1               # one tail, drawn by the scene up to the tape


def test_the_rat_is_the_mouse_drawn_longer_with_smaller_ears():
    for v in F.RAT_VIEWS:
        assert _draw("rat", view=v) != _draw("mouse", view=v)
    assert F.RAT_VIEWS["side"][0] > F.MOUSE_VIEWS["side"][0]
    assert 'fill="#FFFFFF"' in _draw("rat", colors={"fur": "#FFFFFF"})
    assert G.part_at("rat", "head", {"view": "top"})[0] > .6
