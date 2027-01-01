"""Cells with processes drawn as one silhouette, and role parts recoloured by pose."""
import re

import pytest

from benchanalyst.schematics import glyphs as G
from benchanalyst.schematics import styles as S
from benchanalyst.schematics.svg import Doc

CELLS = ("neuron", "astrocyte", "microglia", "oligodendrocyte", "dendritic_cell")


def _draw(name, style="flat", **pose):
    doc = Doc(S.get(style), 300, 300)
    g = G.GLYPHS[name]
    return G.draw(doc, name, 150, 150, g.w * 3, g.h * 3, params=pose or None)


@pytest.mark.parametrize("name", CELLS)
def test_cells_draw_flat_in_every_style(name):
    for st in S.STYLES:
        svg = _draw(name, st)
        assert "<path" in svg and "Gradient" not in svg, (name, st)


@pytest.mark.parametrize("name", CELLS)
def test_body_and_branches_are_outlined_once_at_the_outer_edge(name):
    svg = _draw(name)
    # the silhouette is drawn in the membrane's colour (a deeper tone of the role's colour, as every cell's
    # membrane band is); the cytoplasm is drawn inside it afterwards, in a colour of its own
    body = S.tone(S.get("flat").color(G.GLYPHS[name].role), -.045)
    # every branch is drawn twice: wide in the outline colour, then narrower in the body colour on top
    wide = re.findall(rf'stroke="{S.edge_tone(body)}" stroke-width="([\d.]+)" stroke-linecap', svg)
    thin = re.findall(rf'stroke="{body}" stroke-width="([\d.]+)" stroke-linecap', svg)
    assert wide and len(wide) == len(thin)
    assert all(float(a) > float(b) for a, b in zip(wide, thin))


def test_poses_change_the_cells():
    assert _draw("neuron") != _draw("neuron", myelin=True)
    assert _draw("astrocyte") != _draw("astrocyte", vessel=True)
    assert _draw("microglia") != _draw("microglia", state="amoeboid")
    assert len(_draw("neuron", boutons=False)) < len(_draw("neuron"))


def test_a_role_part_of_any_element_takes_its_own_colour():
    for name in ("neuron", "cell", "t_cell", "macrophage"):
        assert 'fill="#123456"' in _draw(name, colors={"nucleus": "#123456"}), name
    assert 'fill="#654321"' in _draw("oligodendrocyte", colors={"myelin": "#654321"})


def test_parts_name_what_a_label_points_at():
    assert G.part_at("neuron", "axon") and G.part_at("astrocyte", "end-foot") and G.part_at("oligodendrocyte", "myelin")


def _scope():
    from benchanalyst.schematics import poolcheck as P
    # (the gap and 3D elements show some parts only with a pose; their own test files cover them)
    return [n for n in P.offered() if G.GLYPHS[n].category in ("cells", "immune", "organelles", "membrane")
            and not G.GLYPHS[n].draw.__module__.endswith(("gapart", "toonzoo", "toonart"))]


def test_every_part_of_a_cell_organelle_or_membrane_protein_takes_its_own_colour():
    for name in _scope():
        g = G.GLYPHS[name]
        assert G.parts(name), name
        for part in G.parts(name):
            seen = False
            for size in (24, 90):
                k = size / max(g.w, g.h)
                svg = G.draw(Doc(S.get("flat"), 200, 200), name, 100, 100, g.w * k, g.h * k,
                             params={"colors": {part: "#13579B"}})
                seen = seen or "#13579B" in svg.upper()
            assert seen, (name, part)


def test_a_cell_drawn_large_shows_its_organelles_and_stays_a_few_shapes_small():
    for name in ("cell", "t_cell", "macrophage", "plasma_cell", "neutrophil", "hepatocyte"):
        g = G.GLYPHS[name]
        small = G.draw(Doc(S.get("flat"), 200, 200), name, 100, 100, g.w * 24 / max(g.w, g.h), g.h * 24 / max(g.w, g.h))
        big = G.draw(Doc(S.get("flat"), 300, 300), name, 150, 150, g.w * 90 / max(g.w, g.h), g.h * 90 / max(g.w, g.h))
        assert len(set(re.findall(r'fill="(#[0-9A-F]{6})"', small))) <= 9, name
        assert big.count("<") > 1.5 * small.count("<"), name
    # the membrane band: the body in the membrane's colour, the cytoplasm inside it in its own
    svg = _draw("cell", colors={"membrane": "#224466", "cytoplasm": "#DDEEFF"})
    assert svg.index("#224466") < svg.index("#DDEEFF")
