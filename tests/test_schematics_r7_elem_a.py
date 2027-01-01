"""Schematics: drawn elements of round 7 (block A): a mitochondrion with cristae and a damaged one, a rodent as a
flat two-tone silhouette, cartoon viruses with faces, a dropper in one colour, plants in the fuller manner, a
proteasome with caps, a bound complex and debris, culture devices as shaded boxes, vessels drawn with volume."""

import re
from xml.dom import minidom

from benchanalyst.schematics import glyphs as G
from benchanalyst.schematics import render
from benchanalyst.schematics import naturals as N
from benchanalyst.schematics import styles as S
from benchanalyst.schematics.svg import Doc

STYLES = ("conjecture", "nature", "cell", "science", "line", "soft3d", "dark")
NEW = ("mitochondrion_cristae", "mitochondrion_damaged", "plant_juvenile", "plant_rosette", "plant_flowering",
       "plant_bushy", "proteasome_active", "dish_cells", "well_tapered", "shaker_3d", "ex_utero_device")
POSES = {
    "mitochondrion": [{"cristae": True}, {"damaged": True}, {"cristae": True, "angle": -55},
                      {"damaged": True, "angle": 40, "dots": "#C0392B"}, {"cristae": True, "bend": -12},
                      {"cristae": True, "folds": "#AA3322", "matrix": "#FFFFFF"}, {"damaged": True, "dots": False}],
    "mouse": [{"style": "flat"}, {"style": "flat", "facing": "left"}, {"style": "flat", "back": False},
              {"style": "flat", "organ": "lung", "cutaway": True, "organ_color": "#4F8FD6"},
              {"style": "flat", "organ": "lung", "cutaway": True, "arrows": True, "arrow_color": "#5B2D8E"},
              {"style": "flat", "organ": "brain"}, {"style": "flat", "back": "#553311"}],
    "rat": [{"style": "flat"}, {"style": "silhouette", "facing": "left", "organ": "gut"}],
    "virus_mix": [{"faces": True}, {"faces": True, "count": 6}, {"faces": True, "count": 2, "kinds": ["rod", "sun"]},
                  {"faces": True, "colors": ["#FF0000", "#00AA00"]}],
    "dropper": [{"color": "black"}, {"color": "#224488", "tilt": 0}, {"color": "black", "drop": False}],
    "plant": [{"stage": "juvenile", "detail": True}, {"stage": "rosette", "detail": True},
              {"stage": "flowering", "style": "rich"}, {"stage": "bushy", "detail": True}],
    "plant_rosette": [{"leaves": 6}],
    "proteasome": [{"caps": True}, {"caps": "#C0392B"}, {"caps": "top"}, {"caps": True, "bound": True},
                   {"caps": True, "debris": True}, {"caps": True, "bound": ["#FF0000", "#00AA00", "#0000FF"],
                                                    "debris": "#777777"}],
    "shaker": [{"view": "3d"}, {"view": "3d", "body": "#AA3322"}, {"view": "3d", "load": False}],
    "roller_culture": [{"view": "3d"}, {"view": "3d", "medium": "#88AAFF"}, {"view": "3d", "tubes": False}],
    "shake_flask": [{"shading": "soft"}, {"shading": "soft", "medium": "#88AAFF"}],
    "tube_round": [{"shading": "soft"}, {"shading": "soft", "level": .8}],
    "tube_beads": [{"shading": "soft"}],
    "dish_cells": [{"count": 24}, {"shape": "well"}, {"colors": ["#111111", "#999999"]}, {"medium": "#FFE9A8"}],
    "well_tapered": [{"count": 16}, {"colors": ["#AA3322"]}],
}


VESSELS = ("shake_flask", "tube_round", "tube_beads")


def _drawn(name, pose=None, color=None, style="cell", k=2.0):
    d = Doc(style, 400, 400)
    g = G.find(name)
    return G.draw(d, name, 200, 200, g.w * k, g.h * k, color=color, params=pose) + "".join(d.defs.values())


def _numbers(svg):
    return [float(v) for v in re.findall(r'\b(?:cx|cy|x|y)="(-?[\d.]+)"', svg)] + \
        [float(v) for d_ in re.findall(r' d="([^"]*)"', svg) for v in re.findall(r"-?\d+\.?\d*", d_)]


def _inside(name, svg, k):
    g = G.find(name)
    w, h = g.w * k, g.h * k
    m = max(2.0, .12 * max(w, h))
    pts = _numbers(svg.split("</g>")[0])
    return min(pts) >= 200 - max(w, h) / 2 - m and max(pts) <= 200 + max(w, h) / 2 + m


def test_the_new_elements_are_drawn_in_every_manner_and_stay_in_their_box():
    for name in NEW:
        g = G.find(name)
        assert g and g.name == name, name
        for style in STYLES:
            for k in (.5, 2.0):
                svg = _drawn(name, style=style, k=k)
                minidom.parseString(f'<svg xmlns="http://www.w3.org/2000/svg">{svg}</svg>')
                assert f"sc-glyph-{name}" in svg and "nan" not in svg.lower(), (name, style)
                assert not re.search(r' d="[^"]*[mlcqsthvza]', svg), (name, style)       # absolute commands only
                assert _inside(name, svg, k), (name, style, k)
        assert _drawn(name, color="#3366AA") != _drawn(name), name                       # it takes a colour


def test_every_pose_is_valid_in_every_manner_and_a_drawing_of_its_own():
    for name, poses in POSES.items():
        seen = {_drawn(name)}
        for pose in poses:
            if name == "mitochondrion" and pose == {"cristae": True}:
                continue                                # the cristae are the default drawing now
            for style in STYLES:
                for k in (.6, 2.0):
                    svg = _drawn(name, pose, style=style, k=k)
                    minidom.parseString(f'<svg xmlns="http://www.w3.org/2000/svg">{svg}</svg>')
                    assert "nan" not in svg.lower(), (name, pose, style)
                    assert not re.search(r' d="[^"]*[mlcqsthvza]', svg), (name, pose, style)
                    # (a vessel's liquid is a wide rect cut to the glass: its numbers say nothing here)
                    assert name in VESSELS or _inside(name, svg, k), (name, pose, style, k)
            one = _drawn(name, pose)
            assert one not in seen, (name, pose)
            seen.add(one)


def test_the_names_a_model_would_try_find_them():
    for words, name in (("mitochondrion with cristae", "mitochondrion_cristae"),
                        ("damaged mitochondrion", "mitochondrion_damaged"),
                        ("witches' broom", "plant_bushy"), ("witches broom", "plant_bushy"),
                        ("rosette on stalks", "plant_rosette"), ("juvenile plant", "plant_juvenile"),
                        ("plant in flower", "plant_flowering"), ("proteasome with substrate", "proteasome_active"),
                        ("static culture dish", "dish_cells"), ("pyramid well", "well_tapered"),
                        ("platform shaker", "shaker_3d"), ("ex utero device", "ex_utero_device"),
                        ("electronically controlled ex utero culture device", "ex_utero_device")):
        assert G.find(words) and G.find(words).name == name, words
    # the older names keep their elements
    assert G.find("mitochondria").name == "mitochondrion" and G.find("orbital shaker").name == "shaker"
    assert G.find("ex utero culture device").name == "roller_culture" and G.find("arabidopsis").name == "plant"


def test_a_pose_that_is_absent_or_switched_off_leaves_the_old_drawing():
    # the mitochondrion's default became its cristae: a pose saying so leaves it as it is
    for name, poses in (("mitochondrion", [{"cristae": True}, {"damaged": False}, {"angle": 0}]),
                        ("mouse", [{"style": "shaded"}]), ("virus_mix", [{"faces": False}]),
                        ("proteasome", [{"caps": False}, {"bound": False, "debris": False}]),
                        ("shaker", [{"view": "side"}]), ("roller_culture", [{"view": "front"}]),
                        ("shake_flask", [{"shading": "flat"}]), ("plant", [{"detail": True}, {"detail": False}])):
        for pose in poses:
            assert _drawn(name, pose) == _drawn(name), (name, pose)
    assert _drawn("plant", {"stage": "rosette", "detail": False}) == _drawn("plant", {"stage": "rosette"})
    assert _drawn("shake_flask", {"shading": "soft"}, style="line") == _drawn("shake_flask", style="line")


def test_cristae_are_an_inner_membrane_folded_from_both_sides_and_damage_is_dotted():
    plain, folded = _drawn("mitochondrion", {"cristae": False}), _drawn("mitochondrion", {"cristae": True})
    assert "<rect" in plain and "<rect" not in folded and folded == _drawn("mitochondrion")
    inner = re.findall(r' d="([^"]*)"', folded)[-1]
    assert inner.count("C") >= 13 and inner.count("Q") == 18         # nine folds, each with two rounded shoulders
    assert "#2B3990" in folded and "#2B3990" in _drawn("mitochondrion", {"cristae": True}, color="#CFC38F")
    assert "#AA3322" in _drawn("mitochondrion", {"cristae": True, "folds": "#AA3322"})
    assert _drawn("mitochondrion_cristae") == _drawn("mitochondrion", {"cristae": True}).replace(
        "sc-glyph-mitochondrion", "sc-glyph-mitochondrion_cristae").replace(
        'data-glyph="mitochondrion"', 'data-glyph="mitochondrion_cristae"')
    hurt = _drawn("mitochondrion", {"damaged": True})
    assert "stroke-dasharray" in hurt and hurt.count("<circle") == 90 and 'fill="#FFFFFF"' in hurt
    assert "stroke-dasharray" not in folded and "<circle" not in folded
    assert _drawn("mitochondrion", {"damaged": True, "dots": False}).count("<circle") == 0
    assert "#C0392B" in _drawn("mitochondrion", {"damaged": True, "dots": "#C0392B"})
    # turned inside its box: the long axis lies along the angle, the drawing stays inside
    turned = _drawn("mitochondrion", {"cristae": True, "angle": 90}, k=4.0)
    d = re.findall(r' d="([^"]*)"', turned)[0]
    xs = [float(a) for a, _ in re.findall(r"(-?\d+\.?\d*),(-?\d+\.?\d*)", d)]
    ys = [float(b) for _, b in re.findall(r"(-?\d+\.?\d*),(-?\d+\.?\d*)", d)]
    assert max(ys) - min(ys) > 1.8 * (max(xs) - min(xs)) and max(ys) - min(ys) <= 18 * 4 + .5


def test_the_parts_of_a_turned_mitochondrion_are_found_where_they_are_drawn():
    flat = {"cristae": True}
    assert G.part_at("mitochondrion", "cristae") == (.5, .5)                    # the old table without a pose
    fx, fy = G.part_at("mitochondrion", "outer membrane", flat)
    assert fx < .05 and abs(fy - .5) < .08
    assert G.part_at("mitochondrion", "inner membrane", flat)[0] > .9
    assert G.part_at("mitochondrion", "halo", flat) is None
    assert G.part_at("mitochondrion", "halo", {"damaged": True})[1] < .12
    assert G.part_at("mitochondrion_damaged", "cytochrome c")[1] < .12
    up = G.part_at("mitochondrion", "outer membrane", {"cristae": True, "angle": 90})
    assert abs(up[0] - .5) < .05 and up[1] < .1
    assert G.part_at("mitochondrion_cristae", "matrix") and G.part_at("mitochondrion_cristae", "nope") is None


def test_the_flat_rodent_is_two_tones_with_no_eye_and_no_pink():
    flat = _drawn("rat", {"style": "flat"})                    # the plain rat is drawn flat now (fauna.py)
    assert "Gradient" not in flat and "stroke=" not in flat
    fills = set(re.findall(r'fill="(#[0-9A-Fa-f]{6})"', flat))
    assert len(fills) == 3                                    # the body, the dark back, the far legs between them
    assert "<circle" not in flat                              # no eye, no nose
    one = _drawn("rat", {"style": "flat", "back": False})
    assert len(set(re.findall(r'fill="(#[0-9A-Fa-f]{6})"', one))) == 2
    own = _drawn("mouse", {"style": "flat"}, color="#8C8C8C")
    assert 'fill="#8C8C8C"' in own
    lung = _drawn("rat", {"style": "flat", "organ": "lung", "cutaway": True, "organ_color": "#4F8FD6",
                          "arrows": True, "arrow_color": "#5B2D8E"})
    assert 'fill="#4F8FD6"' in lung and lung.count('fill="#5B2D8E"') == 3
    # turned round: the mirror image, and its parts with it
    left = G.part_at("rat", "lung", {"style": "flat", "facing": "left"})
    right = G.part_at("rat", "lung", {"style": "flat"})
    assert abs(left[0] + right[0] - 1) < 1e-6 and left[1] == right[1]
    assert G.part_at("mouse", "back", {"style": "flat"})            # the flat silhouette names its dark back
    line = _drawn("mouse", {"style": "flat", "organ": "lung", "cutaway": True}, style="line")
    st = Doc("line", 10, 10).style
    assert set(re.findall(r'fill="(#[0-9A-Fa-f]{6})"', line)) <= {st.bg, st.ink}


def test_viruses_with_faces_have_eyes_brows_and_a_mouth_each():
    plain, faces = _drawn("virus_mix"), _drawn("virus_mix", {"faces": True})
    assert faces.count('fill="#1F1B1A"') == 10 and plain.count('fill="#1F1B1A"') == 0          # two pupils each
    assert faces.count('stroke="#1F1B1A"') >= 5 * 5
    assert _drawn("virus_mix", {"faces": True, "count": 3}).count('fill="#1F1B1A"') == 6
    assert _drawn("virus_mix", {"faces": True, "count": 6}).count('fill="#1F1B1A"') == 12
    for kind in ("star", "spiky", "sun", "rod", "tentacle"):
        fx, fy = G.part_at("virus_mix", kind, {"faces": True})
        assert 0 <= fx <= 1 and 0 <= fy <= 1
    assert G.part_at("virus_mix", "star", {"faces": True}) != G.part_at("virus_mix", "star")


def test_a_dropper_in_one_colour_is_that_colour_all_over():
    black = _drawn("dropper", {"color": "black"})
    fills = set(re.findall(r'fill="(#[0-9A-Fa-f]{6})"', black))
    dark = {c for c in fills if int(c[1:3], 16) < 0x60}
    assert len(dark) >= 1 and len(fills - dark) <= 1                     # one pale highlight at most
    assert black != _drawn("dropper")
    # on a dark page a black dropper is drawn in the page's ink, so that it can be seen
    st = Doc("dark", 10, 10).style
    assert st.ink in _drawn("dropper", {"color": "black"}, style="dark")


def test_plants_have_leaves_on_stalks_flowers_and_many_stems():
    assert _drawn("plant_juvenile").count("<path") == 4 * 3 + 2                  # four stalked leaves, a new pair
    ros = _drawn("plant_rosette")
    assert "#9A5A4C" in ros and ros.count("<path") >= 9 * 3                      # red-tinged stalks, nine leaves
    assert _drawn("plant_rosette", {"leaves": 6}).count("<path") < ros.count("<path")
    flo = _drawn("plant_flowering")
    assert flo.count('fill="#FFFFFF"') >= 8 * 4 and N.snap(S.soften("#E9C535")) in flo             # eight white flowers, yellow eyes
    bush = _drawn("plant_bushy")
    assert 'fill="#FFFFFF"' not in bush and bush.count("<path") > flo.count("<path")
    for stage, name in (("juvenile", "plant_juvenile"), ("rosette", "plant_rosette"), ("flowering", "plant_flowering"),
                        ("bushy", "plant_bushy")):
        assert _drawn("plant", {"stage": stage, "detail": True}) != _drawn("plant", {"stage": stage})
        assert G.part_at(name, "leaf")


def test_a_proteasome_has_caps_in_a_second_colour_a_bound_complex_and_debris():
    plain, caps = _drawn("proteasome"), _drawn("proteasome", {"caps": True})
    assert plain.count("<path") == 6 and caps.count("<path") == 4 + 2 * 3
    assert _drawn("proteasome", {"caps": "top"}).count("<path") == 4 + 3
    assert _drawn("proteasome", {"caps": "#C0392B"}) != caps
    work = _drawn("proteasome_active")
    assert work.count("<path") == 10 + 3 + 8                             # the complex of three, eight fragments
    assert G.part_at("proteasome_active", "debris")[0] > .7 and G.part_at("proteasome_active", "complex")[1] < .15
    assert G.part_at("proteasome", "debris", {"caps": True}) is None
    assert G.part_at("proteasome", "debris", {"caps": True, "debris": True})[0] > .7
    assert G.part_at("proteasome", "cap")


def test_the_devices_are_boxes_seen_at_an_angle_with_what_they_hold():
    sh = _drawn("shaker_3d")
    assert sh.count("<ellipse") == 18                                    # a plate of 18 wells on the platform
    assert sh != _drawn("shaker_3d", {"body": "#AA3322"}) and sh != _drawn("shaker_3d", color="#AA3322")
    assert _drawn("shaker", {"view": "3d"}).count("<ellipse") == 18
    assert _drawn("shaker_3d", {"load": False}).count("<ellipse") == 0
    dev = _drawn("ex_utero_device")
    assert dev.count("<circle") >= 6 + 3 and N.snap(S.soften("#E2B93B")) in dev            # six bottles on the wheel, the tubes
    assert N.snap(S.soften("#E2B93B")) not in _drawn("ex_utero_device", {"tubes": False})
    assert _drawn("roller_culture", {"view": "3d", "medium": "#88AAFF"}) != _drawn("roller_culture", {"view": "3d"})
    dish = _drawn("dish_cells")
    assert dish.count("<circle") == 12 * 2 and _drawn("dish_cells", {"count": 24}).count("<circle") == 48
    assert {N.snap(S.soften(c)) for c in ("#E0564F", "#4F8FD6", "#5DAA4A")} <= set(re.findall(r'fill="(#[0-9A-F]{6})"', dish))
    well = _drawn("dish_cells", {"shape": "well"})
    assert well.count("<path") == _drawn("well_tapered").count("<path") and "<ellipse" not in well
    for name, part in (("shaker_3d", "plate"), ("ex_utero_device", "gas module"), ("dish_cells", "cells"),
                       ("well_tapered", "cells")):
        assert G.part_at(name, part), (name, part)


FIGURE = {
    "kind": "abstract", "arrangement": "bands",
    "panels": [
        {"id": "a", "title": "Wild type", "items": [
            {"id": "a1", "glyph": "plant_juvenile", "label": "Seedling"},
            {"id": "a2", "glyph": "plant", "label": "Rosette", "pose": {"stage": "rosette", "detail": True}},
            {"id": "a3", "glyph": "plant_flowering", "label": "Flowering", "size": 1.6}]},
        {"id": "b", "title": "Clock mutant", "items": [
            {"id": "b1", "glyph": "mitochondrion", "label": "Healthy", "pose": {"cristae": True, "angle": -40}},
            {"id": "b2", "glyph": "mitochondrion", "label": "Damaged", "pose": {"damaged": True}},
            {"id": "b3", "glyph": "proteasome_active", "label": "Proteasome"},
            {"id": "b4", "glyph": "plant_bushy", "label": "Overbranched"}]},
        {"id": "c", "title": "Infection model", "items": [
            {"id": "c1", "glyph": "dropper", "label": "Dose", "pose": {"color": "black"}},
            {"id": "c2", "glyph": "mouse", "label": "Mouse", "pose": {"style": "flat", "facing": "left",
                                                                      "organ": "lung", "cutaway": True}},
            {"id": "c3", "glyph": "virus_mix", "label": "Viruses", "pose": {"faces": True}}]}],
    "links": [{"from": "a1", "to": "a2"}, {"from": "a2", "to": "a3"}, {"from": "b3", "to": "b4"}],
}
PLAN = {
    "kind": "experiment",
    "steps": [{"id": "s1", "label": "Organoids", "glyph": "dish_cells"},
              {"id": "s2", "label": "Aggregate", "glyph": "well_tapered"},
              {"id": "s3", "label": "Shake", "glyph": "shaker", "pose": {"view": "3d"}},
              {"id": "s4", "label": "Roller culture", "glyph": "ex_utero_device"},
              {"id": "s5", "label": "Express", "glyph": "shake_flask", "pose": {"shading": "soft"}},
              {"id": "s6", "label": "Bind", "glyph": "tube_round", "pose": {"shading": "soft"}}],
}


def test_the_elements_sit_in_figures_at_every_scale_and_a_saved_spec_is_read_again():
    for spec in (FIGURE, PLAN):
        for style in ("cell", "nature", "science", "line", "dark"):
            r = render(spec, style)
            assert not r["problems"], (spec["kind"], style, r["problems"])
            assert render(r["spec"], style)["spec"] == r["spec"]
        for preset in ("single", "double"):
            for scale in (.8, 1.0, 1.3, 1.6):
                r = render({**spec, "size": {"preset": preset, "scale": scale}}, "cell")
                assert not r["problems"], (spec["kind"], preset, scale, r["problems"])
    r = render(FIGURE, "cell")
    names = set(re.findall(r"sc-glyph-(\w+)", r["svg"]))
    assert {"plant_juvenile", "plant", "plant_flowering", "mitochondrion", "proteasome_active", "plant_bushy",
            "dropper", "mouse", "virus_mix"} <= names
    items = {i["id"]: i for p_ in r["spec"]["panels"] for i in p_["items"]}
    assert items["b1"]["pose"] == {"cristae": True, "angle": -40}
    assert items["c2"]["pose"] == {"style": "flat", "facing": "left", "organ": "lung", "cutaway": True}
    assert items["c3"]["pose"] == {"faces": True} and items["c1"]["pose"] == {"color": "black"}
    assert re.search(r'<g id="b2"', r["svg"]) and "stroke-dasharray" in r["svg"]
    assert 'fill="#1F1B1A"' in r["svg"]                                   # the viruses' pupils
    r = render(PLAN, "nature")
    assert {"dish_cells", "well_tapered", "shaker", "ex_utero_device", "shake_flask", "tube_round"} <= \
        set(re.findall(r"sc-glyph-(\w+)", r["svg"]))
    assert r["spec"]["steps"][2]["pose"] == {"view": "3d"}
