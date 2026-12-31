"""Toon-rendered elements in a figure: a structure from a PDB file, and the 3D mouse in its poses and views."""

import gzip
import re

import pytest
from test_schematics_toon import _pdb

from benchanalyst.schematics import glyphs as G
from benchanalyst.schematics import toon as T
from benchanalyst.schematics import toonart as TA
from benchanalyst.schematics.render import render

pytestmark = pytest.mark.skipif(not T.available(), reason="toon rendering needs scipy and scikit-image")


def _abstract(items):
    return {"kind": "abstract", "title": "Toon elements", "style": "cell", "size": {"preset": "abstract"},
            "panels": [{"id": "a", "title": "Panel", "items": items, "arrows": "chain"}]}


@pytest.fixture
def pdb_file(tmp_path):
    p = tmp_path / "toy.pdb.gz"
    with gzip.open(p, "wt") as f:
        f.write(_pdb())
    return p


@pytest.fixture
def offline(monkeypatch, tmp_path):
    monkeypatch.setitem(TA.FETCH, "allowed", False)
    monkeypatch.setenv("BENCHANALYST_STRUCTURES", str(tmp_path / "cache"))


def test_a_structure_element_draws_the_file_it_names(pdb_file, offline):
    r = render(_abstract([{"id": "s", "glyph": "structure", "label": "Toy complex",
                           "pose": {"pdb": str(pdb_file), "by": "chain", "colors": {"B": "#C25D56"}}}]))
    assert not r["problems"], r["problems"]
    g = re.search(r'<g id="s"[^>]*data-glyph="structure".*?</g>\s*</g>', r["svg"], re.DOTALL)
    assert g, "the structure element is in the figure"
    parts = set(re.findall(r'data-part="([^"]+)"', r["svg"]))
    assert {"A", "B", "ligand"} <= parts
    assert "#C25D56" in r["svg"]                         # the colour given for chain B
    assert not any("structure" in n for n in r["notes"])


def test_a_structure_that_cannot_be_found_is_drawn_flat_with_a_note(offline):
    r = render(_abstract([{"id": "s", "glyph": "structure", "label": "Unknown", "pose": {"pdb": "9ZZZ"}}]))
    assert not r["problems"]
    assert any("9ZZZ" in n and "generic protein" in n for n in r["notes"])
    assert "data-part=" not in r["svg"]


def test_a_cached_pdb_id_is_used_without_fetching(pdb_file, offline, tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "1ABC.pdb.gz").write_bytes(pdb_file.read_bytes())
    assert TA.structure_path("1abc") == cache / "1ABC.pdb.gz"
    assert TA.structure_path("not an id") is None


def test_mouse_3d_draws_every_pose_and_view():
    for pose in TA.POSES:
        for view in ("side", "3/4", "top", "front"):
            r = render(_abstract([{"id": "m", "glyph": "mouse_3d", "label": "Mouse",
                                   "pose": {"pose": pose, "view": view}}]))
            assert not r["problems"], (pose, view, r["problems"])
            drawn = set(re.findall(r'data-part="([^"]+)"', r["svg"]))
            assert "body" in drawn, (pose, view)


def test_mouse_3d_takes_its_fur_colour():
    r = render(_abstract([{"id": "m", "glyph": "mouse3d", "label": "Black mouse",
                           "pose": {"pose": "walk", "view": "side", "fur": "#3B3633"}}]))
    assert "#3B3633" in r["svg"].upper()


def test_both_elements_are_in_the_catalogue():
    names = {g["name"]: g for g in G.catalog()}
    assert "structure" in names and "mouse_3d" in names
    assert G.find("pdb").name == "structure" and G.find("mouse_toon").name == "mouse_3d"


def test_mouse_3d_in_each_arena_and_with_a_fibre():
    for place in ("open_field", "cage", "plus_maze", "epm"):
        r = render(_abstract([{"id": "m", "glyph": "mouse_3d", "label": "Test",
                               "pose": {"pose": "walk", "scene": place, "implant": "fiber"}}]))
        assert not r["problems"], (place, r["problems"])
        svg = r["svg"]
        assert 'data-tone="prop"' in svg, place           # the arena's floor and walls
        assert 'data-part="implant"' in svg and 'data-tone="stroke"' in svg   # the implant, and the cord above it


def test_whiskers_are_hidden_when_the_head_is_turned_away():
    parts, strokes = TA.mouse_rig()
    seen = T.draw_body(parts, TA.MOUSE_COLORS, yaw=-90, pitch=8, size=300, strokes=strokes)     # from the front
    hid = T.draw_body(parts, TA.MOUSE_COLORS, yaw=90, pitch=8, size=300, strokes=strokes)      # from behind
    assert seen.count('data-tone="stroke"') > hid.count('data-tone="stroke"')
    assert len(strokes) == 6


def test_a_large_structure_is_drawn_finer_and_lit(pdb_file, offline, monkeypatch):
    from benchanalyst.schematics import styles as S
    seen = []
    real = T.draw_structure
    monkeypatch.setattr(T, "draw_structure", lambda *a, **k: seen.append((k["detail"], k["shade"])) or real(*a, **k))
    TA._structure_body.cache_clear()
    doc = type("Doc", (), {"style": S.get("cell")})()
    for side in (60, 200):                               # an icon in a workflow; the subject of a figure
        TA._structure(G.Pen(doc, 0, 0, side, side, "#3A84CA", {"pdb": str(pdb_file)}))
    assert seen == [("residues", "occlusion"), ("atoms", "lit")]


def test_a_rod_a_pool_and_a_wheel_each_set_their_own_pose():
    for place, want in (("rotarod", "rod"), ("water_maze", "water"), ("head_fixed", "holder")):
        r = render(_abstract([{"id": "m", "glyph": "mouse_3d", "label": "Test", "pose": {"scene": place}}]))
        assert not r["problems"], (place, r["problems"])
        svg = r["svg"]
        assert 'data-tone="prop"' in svg, place
        drawn = set(re.findall(r'data-part="([^"]+)"', svg))
        if place == "water_maze":                      # swimming: the water is part of the body, the paws under it
            assert "water" in drawn and "paw" not in drawn
        if place == "head_fixed":                      # a head plate on the skull and its bar held from the side
            assert "implant" in drawn and 'data-tone="stroke"' in svg


def test_a_mouse_on_a_rod_stands_on_its_curve():
    r = TA.PERCH["rotarod"]
    parts, _ = TA.mouse_rig(**TA.POSES["grip"], perch=r, tail_floor=-1e3)
    axis = (TA.PERCH_X, -r)
    feet = [p for p in parts if p.part == "paw" and p.kind == T.CONE]
    assert len(feet) == 2
    for p in feet:
        for x, y, _ in (p.a, p.b):
            assert abs(((x - axis[0]) ** 2 + (y - axis[1]) ** 2) ** 0.5 - r) < 2.5   # on the rod, not above it
    tail = [p for p in parts if p.part == "tail"]
    assert min(p.b[1] for p in tail) < -r                                            # the tail hangs below the rod


def test_a_rat_is_the_mouse_rig_with_a_rats_build():
    m, _ = TA.mouse_rig()
    r, _ = TA.mouse_rig(build="rat")
    length = [max(p.a[0] for p in q if p.part == "nose") - min(p.a[0] for p in q if p.part == "body") for q in (m, r)]
    ear = [next(p.b for p in q if p.part == "ear") for q in (m, r)]
    assert length[1] > length[0] * 1.1 and ear[1][1] < ear[0][1]          # longer, with smaller ears
    out = render(_abstract([{"id": "r", "glyph": "rat_3d", "label": "Rat", "pose": {"pose": "rear"}}]))
    assert not out["problems"]
    assert TA.RAT_COLORS["eye"].upper() in out["svg"].upper()                # an albino's red eye


def test_a_pattern_painted_on_a_surface_becomes_its_own_part():
    ball = [T.Part(T.ELL, "body", (0, 0, 0), (20, 20, 20))]
    svg = T.draw_body(ball, {"body": "#DDDDDD", "cap": "#3355AA"}, size=200, pitch=20,
                      patterns=[("body", "cap", lambda xyz: xyz[:, 1] > 8)])
    assert 'data-part="cap"' in svg and "#3355AA" in svg.upper()
    plain = T.draw_body(ball, {"body": "#DDDDDD"}, size=200, pitch=20)
    assert 'data-part="cap"' not in plain


def test_zebrafish_3d_in_each_pose_and_view_wears_its_stripes():
    for pose in TA.FISH_POSES:
        for view in ("side", "3/4", "top"):
            r = render(_abstract([{"id": "z", "glyph": "zebrafish_3d", "label": "Zebrafish",
                                   "pose": {"pose": pose, "view": view}}]))
            assert not r["problems"], (pose, view, r["problems"])
            drawn = set(re.findall(r'data-part="([^"]+)"', r["svg"]))
            assert {"body", "fin"} <= drawn, (pose, view)
            if view != "top":
                assert "stripe" in drawn, (pose, view)
    assert G.find("zebrafish_3d").name == "zebrafish_3d"
    t = render(_abstract([{"id": "z", "glyph": "zebrafish_3d", "label": "Fish", "pose": {"scene": "tank"}}]))
    assert 'data-tone="prop"' in t["svg"] and not t["problems"]
