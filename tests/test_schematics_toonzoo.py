"""More 3D toon elements (toonzoo.py): a zebrafish larva, a fly, a worm, an organoid and a cell cut open; and the
cuts (carved parts) the renderer gained for them."""

import re
import xml.etree.ElementTree as ET

import numpy as np
import pytest

from benchanalyst.schematics import glyphs as G
from benchanalyst.schematics import spec
from benchanalyst.schematics import styles as S
from benchanalyst.schematics import toon as T
from benchanalyst.schematics import toonzoo as Z
from benchanalyst.schematics.render import render
from benchanalyst.schematics.svg import Doc

NAMES = ("zebrafish_larva_3d", "fly_3d", "worm_3d", "organoid_3d", "cell_cutaway_3d")
needs_libs = pytest.mark.skipif(not T.available(), reason="toon rendering needs scipy and scikit-image")


def _abstract(items, style="cell"):
    return {"kind": "abstract", "title": "Toon elements", "style": style, "size": {"preset": "abstract"},
            "panels": [{"id": "a", "title": "Panel", "items": items, "arrows": "chain"}]}


def _draw(name, pose=None, size=90, style="flat"):
    g = G.GLYPHS[name]
    k = size / max(g.w, g.h)
    d = Doc(style, 240, 240)
    return G.draw(d, name, 120, 120, g.w * k, g.h * k, params=pose or {})


def _parts(svg):
    return set(re.findall(r'data-part="([^"]+)"', svg))


@needs_libs
@pytest.mark.parametrize("name,poses", [
    ("zebrafish_larva_3d", [{"view": v} for v in ("side", "top", "3/4")] + [{"pose": "bend", "dpf": 3},
                                                                              {"scene": "dish"}]),
    ("fly_3d", [{"view": v} for v in ("side", "top", "3/4", "front")] + [{"pose": "fly"}]),
    ("worm_3d", [{"view": v} for v in ("side", "top", "3/4")] + [{"pose": "coil"}, {"pose": "straight"}]),
    ("organoid_3d", [{}, {"cut": True}, {"pose": "spheroid"}, {"pose": "spheroid", "cut": True},
                     {"view": "top", "cut": "quarter"}]),
    ("cell_cutaway_3d", [{}, {"cut": "octant"}, {"view": "side"}, {"view": "top"}]),
])
def test_each_element_draws_every_view_as_valid_vector_parts(name, poses):
    for pose in poses:
        svg = _draw(name, pose, size=120)
        ET.fromstring(f'<svg xmlns="http://www.w3.org/2000/svg">{svg}</svg>')      # well-formed
        assert "<image" not in svg and "Gradient" not in svg, (name, pose)       # traced flat shapes only
        assert len(_parts(svg)) >= 2, (name, pose, _parts(svg))


@needs_libs
def test_what_each_element_shows():
    assert {"body", "yolk", "eye", "fin", "melanophore", "bladder"} <= _parts(_draw("zebrafish_larva_3d", size=140))
    assert "bladder" not in _parts(_draw("zebrafish_larva_3d", {"dpf": 3}, size=140))   # not inflated yet
    assert {"thorax", "abdomen", "band", "eye", "wing", "vein", "leg"} <= _parts(_draw("fly_3d", size=140))
    assert 'data-tone="stroke"' in _draw("fly_3d")                                    # bristles
    assert {"body", "pharynx", "gut", "eggs"} <= _parts(_draw("worm_3d", size=140))
    whole, cut = _draw("organoid_3d", size=120), _draw("organoid_3d", {"cut": True}, size=120)
    assert "lumen" not in _parts(whole) and {"lumen", "cytoplasm", "nucleus"} <= _parts(cut)
    assert "granules" in _parts(whole) and "junction" in _parts(whole)
    assert "core" in _parts(_draw("organoid_3d", {"pose": "spheroid", "cut": True}, size=120))
    cell = _parts(_draw("cell_cutaway_3d", size=130))
    assert {"membrane", "cytoplasm", "nucleus", "nucleolus", "mitochondria", "cristae", "er", "golgi",
            "vesicles"} <= cell


@needs_libs
def test_small_is_plainer_than_large():
    for name in NAMES:
        small, big = _parts(_draw(name, size=24)), _parts(_draw(name, size=140))
        assert small <= big | {"notochord"}, name
    assert "er" not in _parts(_draw("cell_cutaway_3d", size=24))


@needs_libs
@pytest.mark.parametrize("name,part", [("zebrafish_larva_3d", "yolk"), ("fly_3d", "eye"), ("worm_3d", "pharynx"),
                                       ("organoid_3d", "epithelium"), ("cell_cutaway_3d", "mitochondria")])
def test_a_part_takes_its_own_colour(name, part):
    assert part in G.parts(name)
    svg = _draw(name, {"colors": {part: "#4F7A3A"}}, size=110)
    assert re.search(rf'data-part="{part}" d="[^"]*" fill="#4F7A3A"', svg), (name, part)


def test_own_colours_are_soft():
    for pal in (Z.LARVA_COLORS, Z.FLY_COLORS, Z.WORM_COLORS):
        for k, c in pal.items():
            assert S.to_oklch(c)[1] <= S.SOFT_KEEP + 1e-6, (k, c)


def test_without_the_libraries_each_is_drawn_flat_with_a_note(monkeypatch):
    monkeypatch.setattr(T, "available", lambda: False)
    for name in NAMES:
        r = render(_abstract([{"id": "x", "glyph": name, "label": "Test"}]))
        assert not r["problems"], (name, r["problems"])
        assert "data-part=" not in r["svg"], name
        assert any("toon" in n for n in r["notes"]), name


def test_found_by_alias_and_in_the_catalogue_but_not_in_the_guides():
    for alias, name in (("larva_3d", "zebrafish_larva_3d"), ("drosophila_3d", "fly_3d"), ("c_elegans_3d", "worm_3d"),
                        ("spheroid_3d", "organoid_3d"), ("cell_cutaway", "cell_cutaway_3d")):
        assert G.find(alias).name == name
    cat = {e["name"]: e for e in G.catalog()}
    assert all(n in cat and cat[n]["parts"] for n in NAMES)
    assert G.find("larva").name == "zebrafish_larva" and G.find("fly").name == "fly"      # the flat ones keep theirs
    for kind in ("abstract", "experiment", "model"):
        text = spec.guide(kind)
        assert len(text) < 20000 and not any(n in text for n in NAMES), kind


@needs_libs
def test_in_a_figure():
    r = render(_abstract([{"id": "f", "glyph": "fly_3d", "label": "Fly"},
                          {"id": "c", "glyph": "cell_cutaway_3d", "label": "Cell", "pose": {"cut": "octant"}}]))
    assert not r["problems"], r["problems"]
    assert 'data-glyph="fly_3d"' in r["svg"] and 'data-glyph="cell_cutaway_3d"' in r["svg"]


# ------------------------------------------------------------------ the renderer's cuts


def test_a_carved_part_removes_its_region_and_owns_the_face_it_leaves():
    ball = [T.Part(T.ELL, "shell", (0, 0, 0), (10, 10, 10), k=1.0)]
    cut = ball + [T.half("inside", (0, 0, 0), (0, 0, 1), (1, 0, 0))]       # the quarter toward the viewer, right
    d, _ = T.field(cut, np.array([[5.0, 0, 5.0], [-5.0, 0, 5.0], [0, 0, -5.0]]))
    assert d[0] > 0 and d[1] < 0 and d[2] < 0                            # carved out; kept; kept
    _, near = T.field(cut, np.array([[4.0, 0, 0.01]]))                  # on a cut face
    assert near[0] == "inside"
    if T.available():
        buf = T.render_body(cut, size=120)
        assert "inside" in [buf.parts[i] for i in np.unique(buf.part[buf.part >= 0])]


def test_a_hollow_ball_cut_open_shows_its_cavity():
    parts = [T.Part(T.ELL, "wall", (0, 0, 0), (10, 10, 10), k=1.0),
             T.Part(T.ELL, "lumen", (0, 0, 0), (7, 7, 7), k=0.5, sub=True)]
    d, _ = T.field(parts, np.array([[0.0, 0, 0], [8.5, 0, 0]]))
    assert d[0] > 0 and d[1] < 0                                         # hollow in the middle, solid in the wall
    if T.available():
        parts.append(T.half("cut", (0, 0, 0), (0, 0, 1)))
        buf = T.render_body(parts, size=120)
        shown = {buf.parts[i] for i in np.unique(buf.part[buf.part >= 0])}
        assert {"lumen", "cut"} <= shown


@needs_libs
def test_a_tidy_pattern_leaves_no_specks():
    parts = [T.Part(T.ELL, "body", (0, 0, 0), (20, 8, 8), k=1.0)]
    buf = T.render_body(parts, size=200)
    T.paint(buf, [("body", "dot", lambda q: np.linalg.norm(q - [0, 0, 8], axis=1) < 0.3)], tidy=True)
    assert "dot" not in buf.parts or not (buf.part == buf.parts.index("dot")).any()
