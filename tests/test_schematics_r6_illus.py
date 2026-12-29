"""Schematics: small editorial illustrations as elements (a scene of people in a place on a soft backdrop, flat
figures, place signs, a hand in a sleeve, viruses of several kinds, a stop sign, a dropper, lipid particles) and
the props they are built from (a tree, a skyline, a ball, a clock face, a bolt)."""

import re
from xml.dom import minidom

from benchanalyst.schematics import glyphs as G
from benchanalyst.schematics import render
from benchanalyst.schematics.svg import Doc

STYLES = ("conjecture", "nature", "cell", "science", "line", "soft3d", "dark")
NEW = ("vignette", "adult", "child", "family", "tree", "skyline", "ball", "clock_face", "bolt", "pictogram",
       "sign_home", "sign_train", "sign_work", "sign_bluetooth", "hand", "virus_mix", "stop_sign", "dropper",
       "lipid_particle")


def _drawn(name, pose=None, color=None, style="science", k=2.0):
    d = Doc(style, 400, 400)
    g = G.find(name)
    return G.draw(d, name, 200, 200, g.w * k, g.h * k, color=color, params=pose) + "".join(d.defs.values())


def _fills(svg):
    return set(re.findall(r'fill="(#[0-9A-Fa-f]{6})"', svg))


def _numbers(svg):
    return [float(v) for v in re.findall(r'\b(?:cx|cy|x|y)="(-?[\d.]+)"', svg)] + \
        [float(v) for d_ in re.findall(r' d="([^"]*)"', svg) for v in re.findall(r"-?\d+\.?\d*", d_)]


def test_the_illustrations_are_drawn_in_every_manner_and_stay_in_their_box():
    for name in NEW:
        g = G.find(name)
        assert g and g.name == name, name
        for style in STYLES:
            for k in (.5, 2.0):
                svg = _drawn(name, style=style, k=k)
                minidom.parseString(f'<svg xmlns="http://www.w3.org/2000/svg">{svg}</svg>')
                assert f"sc-glyph-{name}" in svg and "nan" not in svg.lower(), (name, style)
                assert not re.search(r' d="[^"]*[mlcqsthvza]', svg), (name, style)       # absolute commands only
                # nothing is drawn outside the element's box (with the room an outline or a round end takes)
                w, h = g.w * k, g.h * k
                m = max(2.0, .12 * max(w, h))
                pts = _numbers(svg.split("</g>")[0])
                assert min(pts) >= 200 - max(w, h) / 2 - m and max(pts) <= 200 + max(w, h) / 2 + m, (name, style, k)
        # line art carries no fill but the page's, and no colour but the accent
        st = Doc("line", 10, 10).style
        line = _drawn(name, style="line")
        assert _fills(line) <= {st.bg, st.ink, st.muted, st.rule, st.color("accent")}, (name, _fills(line))


def test_the_names_a_model_would_try_find_them():
    for alias, name in (("park scene", "vignette"), ("editorial illustration", "vignette"),
                        ("family at home", "vignette"), ("silhouette", "adult"), ("kids", "child"),
                        ("parents and children", "family"), ("people", "family"), ("virus mix", "virus_mix"),
                        ("respiratory virus mix", "virus_mix"), ("stop sign", "stop_sign"),
                        ("eye dropper", "dropper"), ("lipid complex", "lipid_particle"), ("forearm", "hand"),
                        ("sleeve", "hand"), ("sign in a square", "pictogram"), ("home sign", "sign_home"),
                        ("factory sign", "sign_work"), ("clock face", "clock_face"), ("city skyline", "skyline"),
                        ("lightning bolt", "bolt"), ("beach ball", "ball")):
        assert G.find(alias).name == name, alias
    # names that were taken keep their elements
    for alias, name in (("home", "house"), ("stop", "terminator"), ("person", "human"), ("lightning", "stimulus"),
                        ("time", "clock"), ("bluetooth", "bluetooth_chip"), ("work", "building")):
        assert G.find(alias).name == name, alias
    # and what a model called several of one thing, or a thing with a similar name, still goes where it went
    for word, name in (("viruses", "virus"), ("kidneys", "kidney"), ("liposomes", "lnp"), ("place", "building"),
                       ("complex", "protein_complex"), ("vesicles", "vesicle"), ("buildings", "building"),
                       ("senescence", "epithelium_section"), ("workplace", "building"), ("adult fish", "zebrafish")):
        assert G.nearest(word) == name, (word, G.nearest(word))
    assert G.part_at("hand", "sleeve") and G.part_at("hand", "fingers") and G.part_at("dropper", "drop")
    assert G.part_at("vignette", "figures") and G.part_at("lipid_particle", "strand")


def test_a_scene_is_a_pale_backdrop_paler_props_and_dark_figures_in_few_colours():
    scenes = {s: _drawn("vignette", {"scene": s}) for s in ("park", "home", "play", "street")}
    assert len(set(scenes.values())) == 4
    assert _drawn("vignette") == scenes["park"] and _drawn("vignette", {"scene": "household"}) == scenes["home"]
    assert _drawn("vignette", {"scene": "no such place"}) == scenes["park"]
    for s, svg in scenes.items():
        assert len(_fills(svg)) <= 12, (s, len(_fills(svg)))      # one colour in ten steps at most, white, an accent
        assert "url(" not in svg and "Gradient" not in svg
    pose = {"scene": "park", "color": "#3E4095", "ground": "#DDE4F6", "accent": "#F0705A"}
    svg = _drawn("vignette", pose)
    assert svg.count('fill="#3E4095"') >= 8 and 'fill="#F0705A"' in svg
    first = re.search(r'<path d="[^"]*" fill="(#[0-9A-F]{6})"', svg).group(1)
    assert first == "#DDE4F6"                                           # the backdrop is the first thing drawn
    assert 'fill="#DDE4F6"' not in _drawn("vignette", {**pose, "backdrop": False}).split("<circle")[0]
    # the figures: one head each, in the figures' colour; "people" says how many
    heads = [len(re.findall(r'<circle [^>]*fill="#3E4095"', _drawn("vignette", {**pose, "people": n})))
             for n in (0, 1, 2, 3, 4)]
    assert heads == [0, 1, 2, 3, 4]
    assert len(re.findall(r'<circle [^>]*fill="#3E4095"', _drawn("vignette", {**pose, "people": 9}))) == 4
    two = _drawn("vignette", {**pose, "scene": "home"})
    assert len(re.findall(r'<circle [^>]*fill="#3E4095"', two)) == 2             # two at home unless more are asked for
    mixed = _drawn("vignette", {**pose, "colors": ["#AA3322", "#3E4095"]})
    assert 'fill="#AA3322"' in mixed


def test_a_fourth_scene_is_one_more_entry():
    G._ILL_SCENES["garden"] = {
        "size": (120, 90), "blob": "M10,80 C0,40 30,6 60,8 C92,6 120,40 110,80 Z",
        "props": [("tree", 24, 78, 50, .5, {"shape": "pine"}), ("bench", 92, 80, 12, .3),
                  ([("P", "M8,76 L112,76 L112,82 L8,82 Z")], 0, 0, 0, .8), ("ball", 70, 82, 9, 0, {"front": True})],
        "people": [("adult", 50, 80, 44, "stand"), ("child", 66, 80, 26, "wave")]}
    try:
        svg = _drawn("vignette", {"scene": "garden", "color": "#224488"})
        minidom.parseString(f'<svg xmlns="http://www.w3.org/2000/svg">{svg}</svg>')
        assert len(re.findall(r'<circle [^>]*fill="#224488"', svg)) == 2 and svg != _drawn("vignette")
    finally:
        del G._ILL_SCENES["garden"]
    assert set(G._ILL_PROPS) >= {"tree", "skyline", "sofa", "lamp", "shelf", "clock", "ball", "bench", "person"}


def test_figures_stand_alone_and_in_groups():
    one, three = _drawn("adult"), _drawn("adult", {"count": 3})
    assert one.count("<circle") == 1 + 1 and three.count("<circle") == 3 * 2       # a head and its halo each
    assert _drawn("child") != one and _drawn("adult", {"pose": "wave"}) != one
    assert _drawn("adult", {"pose": "walk"}) != _drawn("adult", {"pose": "sit"})
    cols = _drawn("adult", {"count": 2, "colors": ["#117733", "#882255"]})
    assert 'fill="#117733"' in cols and 'fill="#882255"' in cols
    assert 'fill="#117733"' in _drawn("adult", color="#117733")
    fam = _drawn("family")
    assert fam.count("<circle") == 4 * 2
    assert _drawn("family", {"count": 3}).count("<circle") == 3 * 2
    assert _drawn("family", {"count": 3, "adults": 1}) != _drawn("family", {"count": 3})
    assert _drawn("family", {"count": 99}).count("<circle") == 6 * 2
    # outlines only: the figures are hollow, in ink
    line = _drawn("family", style="line")
    assert 'fill="#FFFFFF"' in line and "#424E96" not in line


def test_each_pose_key_of_the_single_elements_changes_the_drawing():
    for name, poses in (
            ("virus_mix", [{"count": 3}, {"count": 6}, {"colors": ["#D7263D", "#3FA7D6"]}, {"kinds": ["rod", "sun"]}]),
            ("dropper", [{"tilt": 0}, {"tilt": -40}, {"drop": False}, {"liquid": "#222222"}, {"bulb": "#AA3322"},
                         {"drop": "#D7263D"}]),
            ("lipid_particle", [{"count": 2}, {"strands": 0}, {"colors": ["#224488", "#AA3322"]}]),
            ("hand", [{"sleeve": "#5B6B8C"}, {"sleeve": False}, {"flip": True}, {"skin": "#8D5524"}]),
            ("pictogram", [{"sign": "train"}, {"sign": "work"}, {"sign": "bluetooth"}, {"sign": "clinic"},
                           {"frame": False}, {"ink": "#AA3322"}]),
            ("stop_sign", [{"text": "HALT"}, {"text": False}]),
            ("clock_face", [{"time": "3:00"}, {"time": "6:30"}]),
            ("tree", [{"shape": "round"}, {"shape": "bare"}, {"shape": "pine"}]),
            ("skyline", [{"count": 3}, {"count": 8}])):
        seen = {_drawn(name, style="cell")}
        for pose in poses:
            svg = _drawn(name, pose, style="cell")
            minidom.parseString(f'<svg xmlns="http://www.w3.org/2000/svg">{svg}</svg>')
            assert svg not in seen, (name, pose)
            seen.add(svg)
    assert _drawn("virus_mix", {"count": 5}) == _drawn("virus_mix")
    assert len(re.findall(r"<circle", _drawn("lipid_particle", {"count": 3, "strands": 0}, k=.3))) == 3
    assert "<rect" in _drawn("pictogram") and "<rect" not in _drawn("pictogram", {"frame": False})
    assert "<rect" not in _drawn("sign_home") and "<rect" in _drawn("sign_home", {"frame": True})
    assert _drawn("pictogram", {"sign": "factory"}) == _drawn("pictogram", {"sign": "work"})
    assert ">STOP<" in _drawn("stop_sign") and ">HALT<" in _drawn("stop_sign", {"text": "HALT"})
    assert 'fill="#5B6B8C"' in _drawn("hand", {"sleeve": "#5B6B8C"}, style="nature")
    # a sign drawn alone takes the colour it is given (a room's sign is handed the ink)
    assert 'fill="#101010"' in _drawn("sign_train", color="#101010")


STATS = {"kind": "abstract", "arrangement": "bands", "panel_style": "none", "legend": False,
         "size": {"preset": "science_double"},
         "panels": [{"title": "", "arrows": "none", "items": [
             {"glyph": "vignette", "label": "", "size": 2, "pose": {"scene": "park", "color": "#3E4095"}},
             {"text": "86%", "label": "Hatched", "sub": "(81%-90%)", "size": 1.6, "arrow": True},
             {"glyph": "vignette", "label": "", "size": 2, "pose": {"scene": "home", "people": 2}},
             {"text": "41%", "label": "Reared at home", "size": 1.6, "arrow": True},
             {"glyph": "vignette", "label": "", "size": 1.5, "pose": {"scene": "play", "backdrop": False}}]},
             {"title": "Who was counted", "items": [
                 {"glyph": "family", "label": "Households", "pose": {"count": 4}},
                 {"glyph": "adult", "label": "Keeper", "pose": {"pose": "wave"}},
                 {"glyph": "virus_mix", "label": "Pathogens", "pose": {"count": 4}},
                 {"glyph": "stop_sign", "label": "Barrier"},
                 {"glyph": "dropper", "label": "Dose", "pose": {"tilt": 30}}]},
             {"title": "What was given", "items": [
                 {"glyph": "lipid_particle", "label": "Carrier"}, {"glyph": "hand", "label": "Host"},
                 {"glyph": "tree", "label": "Outdoors"}, {"glyph": "clock_face", "label": "Daily"}]}]}

PLACES = {"kind": "abstract", "arrangement": "bands", "panels": [{"title": "Day 1", "items": [
    {"scene": "room", "label": "Home", "icon": "sign_home", "badge": "sign_bluetooth",
     "contents": [{"glyph": "human", "names": "A B"}]},
    {"scene": "room", "label": "Train", "icon": "sign_train", "contents": [{"glyph": "human", "names": "A C"}]},
    {"scene": "room", "label": "Work", "icon": "sign_work", "contents": [{"glyph": "human", "names": "A D E"}]},
    {"glyph": "pictogram", "label": "Clinic", "pose": {"sign": "clinic"}}]}]}

PLAN = {"kind": "experiment", "title": "Choice assay", "arrangement": "apparatus", "chambers": [
    {"id": "tank", "label": "Home tank", "w": 3.2, "h": 2.2, "contains": {"glyph": "zebrafish_larva", "count": 12}},
    {"id": "cue", "label": "Cue", "w": 1.2, "h": 0.8, "contains": {"glyph": "hand", "pose": {"sleeve": "#8A8A8A"}}}],
    "channels": [{"from": "tank", "to": "cue"}]}


def test_the_illustrations_sit_in_figures_at_every_scale_and_a_saved_spec_is_read_again():
    for spec in (STATS, PLACES, PLAN):
        for style in ("science", "cell", "nature", "line"):
            r = render(spec, style)
            assert not r["problems"], (spec["kind"], style, r["problems"])
            assert render(r["spec"], style)["spec"] == r["spec"]
        for preset in ("single", "double"):
            for scale in (.8, 1.0, 1.3, 1.6):
                r = render({**spec, "size": {"preset": preset, "scale": scale}}, "science")
                assert not r["problems"], (spec["kind"], preset, scale, r["problems"])
    r = render(STATS, "science")
    assert r["svg"].count("sc-glyph-vignette") == 3 and "sc-glyph-family" in r["svg"]
    items = r["spec"]["panels"][0]["items"]
    assert items[0]["pose"] == {"scene": "park", "color": "#3E4095"}
    assert items[4]["pose"] == {"scene": "play", "backdrop": False}
    assert re.search(rf'<g id="{items[0]["id"]}"', r["svg"])
    r = render(PLACES, "science")
    assert {"sc-glyph-sign_home", "sc-glyph-sign_train", "sc-glyph-sign_work", "sc-glyph-sign_bluetooth",
            "sc-glyph-pictogram"} <= set(re.findall(r"sc-glyph-\w+", r["svg"]))
    r = render(PLAN, "cell")
    assert "sc-glyph-hand" in r["svg"] and r["spec"]["chambers"][1]["contains"]["pose"] == {"sleeve": "#8A8A8A"}
