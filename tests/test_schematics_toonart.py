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


# ------------------------------------------------------------------ procedures: the mouse handled, and its props

PROC_MARK = {"stereotaxic": {"cone"}, "tail_vein": {"frame", "tail"},
             "ip_injection": {"glove", "sleeve", "belly"}, "gavage": {"glove", "belly"},
             "tail_suspension": {"tape", "belly"}, "running_wheel": {"body", "tail"},
             "sc_injection": {"glove", "cuff"}, "im_injection": {"glove", "sleeve", "belly"},
             "retro_orbital": {"eye", "ear"}, "intranasal": {"glove", "liquid"}}


@pytest.mark.parametrize("scene", TA.PROCEDURES)
def test_each_procedure_draws_its_props_in_every_view(scene):
    for view in ("side", "3/4", "top"):
        r = render(_abstract([{"id": "m", "glyph": "mouse_3d", "label": "Mouse",
                               "pose": {"scene": scene, "view": view}}]))
        assert not r["problems"], (scene, view, r["problems"])
        drawn = set(re.findall(r'data-part="([^"]+)"', r["svg"]))
        assert "body" in drawn, (scene, view)
        if view != "top":
            assert PROC_MARK[scene] <= drawn, (scene, view, drawn)
        if scene == "stereotaxic" and view == "3/4":         # the target marked on the skull, seen from above
            assert "target" in drawn
        assert 'data-tone="stroke"' in r["svg"] or 'data-tone="prop"' in r["svg"], (scene, view)


@pytest.mark.parametrize("scene,part", [("stereotaxic", "frame"), ("ip_injection", "glove"), ("gavage", "glove"),
                                        ("tail_vein", "frame"), ("tail_suspension", "tape"),
                                        ("running_wheel", "wheel"), ("sc_injection", "glove"),
                                        ("im_injection", "glove"), ("retro_orbital", "pad"),
                                        ("intranasal", "pipette")])
def test_a_procedures_parts_take_their_own_colour(scene, part):
    doc = type("Doc", (), {"style": __import__("benchanalyst.schematics.styles", fromlist=["get"]).get("cell")})()
    pen = G.Pen(doc, 0, 0, 120, 80, "#DCD7CF", {"scene": scene, "colors": {part: "#3A6E5B", "liquid": "#7A4F9A"}})
    TA._mouse3d(pen)
    svg = "".join(pen.out).upper()
    assert "#3A6E5B" in svg, (scene, part)
    if scene in ("stereotaxic", "ip_injection", "gavage", "tail_vein", "sc_injection", "im_injection",
                 "retro_orbital", "intranasal"):
        assert "#7A4F9A" in svg                            # the syringe's dose
    assert part in G.parts("mouse_3d")


def test_the_route_aliases_find_their_scenes():
    for alias, scene in (("sc", "sc_injection"), ("subcutaneous", "sc_injection"), ("im", "im_injection"),
                         ("intramuscular", "im_injection"), ("ro", "retro_orbital"), ("retro-orbital", "retro_orbital"),
                         ("in", "intranasal"), ("intranasal", "intranasal")):
        from benchanalyst.schematics.svg import Doc
        doc = Doc("cell", 300, 300)
        a = G.draw(doc, "mouse_3d", 150, 150, 200, 120, params={"scene": alias})
        assert a == G.draw(doc, "mouse_3d", 150, 150, 200, 120, params={"scene": scene}), alias


def strokes_of(scene):
    parts, strokes, _ = TA.posed(TA.PROC_POSE[scene])
    TA.procedure(scene, parts, strokes, *TA.PROC_VIEW[scene], dict(TA.PROC_COLORS, floor="#EEEEEE", body="#CCCCCC"))
    return strokes


def _needle(scene):
    """Where the syringe's needle tip is, from the stroke the kit drew for it (the first needle-thin rod)."""
    import numpy as np
    parts, strokes, _ = TA.posed(TA.PROC_POSE[scene])
    yaw, pitch = TA.PROC_VIEW[scene]
    TA.procedure(scene, parts, strokes, yaw, pitch, dict(TA.PROC_COLORS, floor="#EEEEEE", body="#CCCCCC"))
    tip = next(np.asarray(s[0][0], float) for s in strokes if abs(s[2] - 0.8) < 1e-9)
    return parts, TA.anchors(parts), tip


def test_each_route_puts_the_needle_where_it_belongs():
    import numpy as np
    parts, a, tip = _needle("sc_injection")               # under the skin of the back, over the shoulders
    assert (tip - a["chest"]) @ a["body_up"] > 5 and np.linalg.norm(tip - a["chest"]) < 20
    parts, a, tip = _needle("im_injection")               # in the thigh: nearer a hip than the belly's middle
    hips = [np.asarray(p.a, float) for p in parts if p.part == "body" and p.kind == T.CONE and abs(p.r1 - 8.5) < 1e-6]
    assert min(np.linalg.norm(tip - h) for h in hips) < 12
    parts, a, tip = _needle("retro_orbital")              # at the eye, on its nose side
    eyes = [np.asarray(p.a, float) for p in parts if p.part == "eye"]
    e = min(eyes, key=lambda q: np.linalg.norm(q - tip))   # the tip just behind the eyeball, the needle in from
    hub = next(np.asarray(s[0][-1], float) for s in strokes_of("retro_orbital") if abs(s[2] - 0.8) < 1e-9)
    assert np.linalg.norm(tip - e) < 5 and (hub - e) @ a["fwd"] > 5    # the nose side
    parts, strokes, _ = TA.posed("upright")               # a drop at the nostrils, the pipette's tip just above it
    TA.procedure("intranasal", parts, strokes, *TA.PROC_VIEW["intranasal"], dict(TA.PROC_COLORS))
    a = TA.anchors(parts)
    drop = next(np.asarray(p.a, float) for p in parts if p.part == "liquid")
    assert np.linalg.norm(drop - a["nose"]) < 4


def test_surface_reads_a_body_with_nothing_carved():
    parts, _, _ = TA.posed("walk")
    a = TA.anchors(parts)
    for _ in range(3):                                    # the same answer each time: no stray memory read
        hit = TA.surface(parts, a["chest"] + 40 * a["body_up"], -a["body_up"])
        assert hit is not None and 5 < (hit - a["chest"]) @ a["body_up"] < 15


def test_a_procedure_sets_its_own_pose_and_a_pose_given_wins():
    parts, _, frame = TA.posed("hang")
    a = TA.anchors(parts)
    assert frame is not None and a["nose"][1] < a["tail_base"][1] - 40     # head down, hung by the tail
    up = TA.anchors(TA.posed("upright")[0])
    assert up["nose"][1] > up["rump"][1] + 30                              # held upright, nose up
    held = TA.anchors(TA.posed("held")[0])
    assert held["nose"][1] < held["rump"][1]                               # head tilted down
    assert held["belly"][2] > held["rump"][2]                              # belly toward the viewer
    prone = TA.anchors(TA.posed("prone")[0])
    assert prone["rump"][1] < TA.anchors(TA.posed("walk")[0])["rump"][1]  # lying low on its belly
    a = render(_abstract([{"id": "m", "glyph": "mouse_3d", "label": "M", "pose": {"scene": "tail_suspension"}}]))
    b = render(_abstract([{"id": "m", "glyph": "mouse_3d", "label": "M",
                           "pose": {"scene": "tail_suspension", "pose": "walk"}}]))
    assert a["svg"] != b["svg"] and not b["problems"]


def test_turning_a_body_keeps_its_shape():
    parts, strokes = TA.mouse_rig()
    M = TA._rotm(30, -90, -90)                       # through the straight-down pitch, where yaw and roll fold
    for p in parts:
        if p.kind == T.ELL:
            back = T._rot_xyz(*TA._euler(M @ T._rot_xyz(*p.rot)))
            assert abs(back - M @ T._rot_xyz(*p.rot)).max() < 1e-6
    q = list(parts)
    TA.turn(q, list(strokes), M, pivot=(0, 0, 0), to=(0, 0, 0))
    import numpy as np
    d0 = np.linalg.norm(np.subtract(parts[0].a, parts[2].a))
    d1 = np.linalg.norm(np.subtract(q[0].a, q[2].a))
    assert abs(d0 - d1) < 1e-6


def test_the_needle_of_a_stereotaxic_syringe_meets_the_skull():
    parts, _, _ = TA.posed("prone")
    a = TA.anchors(parts)
    hc, up = a["head"], a["up"]
    assert 8.0 < (a["skull"] - hc) @ up < 11.5                  # on the skull's surface, not inside or above it
    assert TA.surface(parts, hc + 50 * up + 100 * a["fwd"], -up) is None     # a ray that misses the body


@pytest.mark.parametrize("tool", TA.TOOLS)
def test_each_stereotaxic_tool_is_its_own_drawing(tool):
    r = render(_abstract([{"id": "m", "glyph": "mouse_3d", "label": "M",
                           "pose": {"scene": "stereotax", "tool": tool}}]))
    assert not r["problems"]
    other = "syringe" if tool != "syringe" else "fiber"
    s = render(_abstract([{"id": "m", "glyph": "mouse_3d", "label": "M",
                           "pose": {"scene": "stereotaxic", "tool": other}}]))
    assert r["svg"] != s["svg"]


def test_head_fixed_stands_on_a_ball_or_a_belt_with_an_objective_over_it():
    seen = set()
    for under in ("wheel", "ball", "treadmill"):
        r = render(_abstract([{"id": "m", "glyph": "mouse_3d", "label": "M",
                               "pose": {"scene": "head_fixed", "under": under, "objective": under == "ball"}}]))
        assert not r["problems"], under
        seen.add(r["svg"])
    assert len(seen) == 3
    plain = render(_abstract([{"id": "m", "glyph": "mouse_3d", "label": "M",
                               "pose": {"scene": "head_fixed", "spout": False}}]))
    spout = render(_abstract([{"id": "m", "glyph": "mouse_3d", "label": "M", "pose": {"scene": "head_fixed"}}]))
    assert plain["svg"].count('data-tone="stroke"') < spout["svg"].count('data-tone="stroke"')


def test_an_arena_can_show_the_track_and_a_novel_object():
    a = render(_abstract([{"id": "m", "glyph": "mouse_3d", "label": "M", "pose": {"scene": "open_field"}}]))
    b = render(_abstract([{"id": "m", "glyph": "mouse_3d", "label": "M",
                           "pose": {"scene": "open_field", "track": True, "object": True}}]))
    assert 'data-part="object"' in b["svg"] and 'data-part="object"' not in a["svg"]
    assert b["svg"].count('data-tone="stroke"') > a["svg"].count('data-tone="stroke"')


SCENE_ELEMENTS = {"mouse_head_fixed": {}, "stereotaxic_frame": {"tool": "fiber"}, "mouse_injection": {"route": "iv"},
                  "running_wheel": {}, "open_field": {}, "water_maze": {}, "rotarod": {}, "tail_suspension": {}}


@pytest.mark.parametrize("name", SCENE_ELEMENTS)
def test_the_flat_scene_elements_are_drawn_in_3d_when_large_and_flat_as_icons(name):
    from benchanalyst.schematics import styles as S
    from benchanalyst.schematics.svg import Doc
    g = G.GLYPHS[name]

    def draw(k, **pose):
        return G.draw(Doc(S.get("cell"), 300, 300), name, 150, 150, g.w * k, g.h * k,
                      params={**SCENE_ELEMENTS[name], **pose})
    assert 'data-part="body"' in draw(2.5)                       # large: the 3D mouse in its scene
    assert "data-part=" not in draw(0.5)                          # an icon: the flat drawing
    assert "data-part=" not in draw(2.5, detail="simple")
    assert "data-part=" not in draw(2.5, **{"3d": False})
    assert "#3A3B40" in draw(2.5, colors={"fur": "#3A3B40"}).upper()     # the flat part names reach the 3D mouse


def test_without_the_toon_libraries_procedures_and_scene_elements_draw_flat(monkeypatch):
    monkeypatch.setattr(T, "available", lambda: False)
    r = render(_abstract([{"id": "m", "glyph": "mouse_3d", "label": "M", "pose": {"scene": "ip_injection"}},
                          {"id": "s", "glyph": "stereotaxic_frame", "label": "Surgery"}]))
    assert not r["problems"]
    assert "data-part=" not in r["svg"]
    assert any("scikit-image" in n for n in r["notes"])


@pytest.mark.parametrize("scene,prop", [("open_field", "floor"), ("tail_vein", "floor"), ("ip_injection", "glove"),
                                        ("stereotaxic", "frame"), ("cage", "bedding"), ("water_maze", "water")])
def test_on_a_dark_ground_the_props_step_back(scene, prop):
    from benchanalyst.schematics.svg import Doc
    light = TA.SCENE_COLORS.get(prop) or TA.PROC_COLORS[prop]
    dark = G.draw(Doc("dark", 300, 300), "mouse_3d", 150, 150, 200, 120, params={"scene": scene}).upper()
    day = G.draw(Doc("cell", 300, 300), "mouse_3d", 150, 150, 200, 120, params={"scene": scene}).upper()
    assert TA.DARK_PROPS[prop] in dark and light not in dark, scene
    assert light in day and TA.DARK_PROPS[prop] not in day, scene
    own = G.draw(Doc("dark", 300, 300), "mouse_3d", 150, 150, 200, 120,
                 params={"scene": scene, "colors": {prop: "#3A6E5B"}}).upper()
    assert "#3A6E5B" in own                                 # a colour given still wins


def test_dark_props_sit_between_the_page_and_the_animal():
    from benchanalyst.schematics import styles as S
    page = S.to_oklch(S.get("dark").bg)[0]
    fur = S.to_oklch(TA.MOUSE_COLORS["body"])[0]
    for k in ("floor", "wall", "bedding", "maze", "frame", "sleeve", "pad", "water", "dish"):
        L = S.to_oklch(TA.DARK_PROPS[k])[0]
        assert page + 0.08 < L < fur - 0.3, k                # a thing on the page, well below the mouse
    for k in ("syringe", "glove", "liquid", "pipette"):      # the hand and the tool still read
        assert S.to_oklch(TA.DARK_PROPS[k])[0] > 0.55, k


def test_the_tank_and_the_dish_step_back_on_a_dark_ground():
    from benchanalyst.schematics import toonzoo  # noqa: F401  (registers the larva)
    from benchanalyst.schematics.svg import Doc
    tank = G.draw(Doc("dark", 300, 300), "zebrafish_3d", 150, 150, 200, 120, params={"scene": "tank"}).upper()
    assert TA.DARK_PROPS["floor"] in tank and TA.FISH_COLORS["floor"] not in tank
    dish = G.draw(Doc("dark", 300, 300), "zebrafish_larva_3d", 150, 150, 200, 80, params={"scene": "dish"}).upper()
    assert TA.DARK_PROPS["dish"] in dish
