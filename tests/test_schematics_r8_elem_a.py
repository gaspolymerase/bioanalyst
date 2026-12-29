"""Schematics: drawn elements of round 8 (block A): a filament network that fills its cell and asters of so many
arms, a stretched layer with soft uneven patches, a plain lobed cloud, a long flat rod, pointed ruffles, a white
flagellar body, the two tall embryo stages after the gastrula, a hunched flat rodent, three docked protein parts."""

import math
import re
from xml.dom import minidom

from benchanalyst.schematics import glyphs as G
from benchanalyst.schematics import render
from benchanalyst.schematics.svg import Doc

STYLES = ("conjecture", "nature", "cell", "science", "line", "soft3d", "dark")
NEW = ("embryo_upright", "embryo_turned", "rat_hunched", "part_cup", "part_wedge", "part_lobe")
POSES = {
    "actin_network": [{"fill": True}, {"fill": True, "filaments": 12}, {"fill": True, "seed": 4},
                      {"fill": True, "aspect": 1.3}, {"style": "sweeping", "filaments": 5}],
    "aster": [{"arms": 5}, {"arms": 3}, {"arms": 8}, {"arms": 5, "seed": 2}],
    "late_blastocyst": [{"layer": "patchy"}, {"layer": "patchy", "seed": 3}, {"layer": "patchy", "tall": 1.2}],
    "apoptotic_cell": [{"style": "plain"}],
    "bacterium": [{"style": "flat"}, {"style": "flat", "length": 5}, {"length": 9}],
    "macrophage_ruffled": [{"ruffles": "pointed"}, {"ruffles": "pointed", "blebbing": "right"}],
    "flagellum": [{"body": "white"}, {"body": "white", "edge": "#335577"}],
    "headfold_embryo": [{"form": "upright"}, {"form": "turned"},
                        {"form": "turned", "colors": ["#F4B183", "#9DC3E6", "#548235", "#7030A0"]}],
    "mouse": [{"style": "flat", "posture": "hunched"},
              {"style": "flat", "posture": "hunched", "organ": "lung", "organ_color": "#4F8FD6"},
              {"style": "flat", "posture": "hunched", "organ": "lung", "arrows": True},
              {"style": "flat", "posture": "hunched", "organ": "lung", "arrows": True, "arrow_color": "#C0392B"},
              {"style": "flat", "posture": "hunched", "facing": "left", "organ": "brain"}],
    "rat_hunched": [{"organ": "lung"}, {"organ": "gut", "arrows": True}, {"facing": "left"}, {"back": False}],
    "part_cup": [{"notch": "round"}, {"side": "left"}],
    "part_wedge": [{"notch": False}, {"side": "right"}],
    "part_lobe": [{"stalk": False}, {"side": "left"}],
    "embryo_upright": [{"colors": ["#F4B183", "#9DC3E6", "#548235", "#7030A0"]}],
}
# (drawn to the edge of their box, a line's width over it)
EDGE = ("actin_network", "aster", "late_blastocyst")


def _drawn(name, pose=None, color=None, style="cell", k=2.0, tall=1.0):
    d = Doc(style, 400, 400)
    g = G.find(name)
    return G.draw(d, name, 200, 200, g.w * k, g.h * k * tall, color=color, params=pose) + "".join(d.defs.values())


def _numbers(svg):
    return [float(v) for v in re.findall(r'\b(?:cx|cy|x|y)="(-?[\d.]+)"', svg)] + \
        [float(v) for d_ in re.findall(r' d="([^"]*)"', svg) for v in re.findall(r"-?\d+\.?\d*", d_)]


def _inside(name, svg, k):
    g = G.find(name)
    w, h = g.w * k, g.h * k
    m = max(2.0, .12 * max(w, h))
    pts = _numbers(svg.split("</g>")[0])
    return min(pts) >= 200 - max(w, h) / 2 - m and max(pts) <= 200 + max(w, h) / 2 + m


def _pairs(d):
    return [(float(a), float(b)) for a, b in re.findall(r"(-?\d+\.?\d*),(-?\d+\.?\d*)", d)]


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


def test_every_pose_is_valid_in_every_manner_and_a_drawing_of_its_own():
    for name, poses in POSES.items():
        seen = {_drawn(name)}
        for pose in poses:
            for style in STYLES:
                for k in (.6, 2.0):
                    svg = _drawn(name, pose, style=style, k=k)
                    minidom.parseString(f'<svg xmlns="http://www.w3.org/2000/svg">{svg}</svg>')
                    assert "nan" not in svg.lower(), (name, pose, style)
                    assert not re.search(r' d="[^"]*[mlcqsthvza]', svg), (name, pose, style)
                    assert _inside(name, svg, k), (name, pose, style, k)
            one = _drawn(name, pose)
            assert one not in seen, (name, pose)
            seen.add(one)


def test_the_names_a_model_would_try_find_them():
    for words, name in (("upright head-fold embryo", "embryo_upright"), ("e8.5 embryo", "embryo_turned"),
                        ("turning embryo", "embryo_turned"), ("hunched rat", "rat_hunched"),
                        ("hunched mouse", "rat_hunched"), ("docking cup", "part_cup"),
                        ("wedge-shaped subunit", "part_wedge"), ("lobe on a stalk", "part_lobe")):
        assert G.find(words) and G.find(words).name == name, words
    # the older names keep their elements
    assert G.find("e8.0 embryo").name == "headfold_embryo" and G.find("rat").name == "rat"
    assert G.find("flagellum").name == "flagellum" and G.find("bacterium").name == "bacterium"


def test_a_pose_that_is_absent_or_switched_off_leaves_the_old_drawing():
    for name, poses in (("actin_network", [{"fill": False}, {"filaments": 9}, {"seed": 3}]),
                        ("aster", [{"arms": True}, {"arms": 0}, {"arms": 40}, {"seed": 2}]),
                        ("apoptotic_cell", [{"style": "shaded"}]), ("bacterium", [{"style": "shaded"}]),
                        ("macrophage_ruffled", [{"ruffles": "round"}]), ("flagellum", [{"body": "shaded"}]),
                        ("headfold_embryo", [{"form": "curled"}]),
                        ("mouse", [{"posture": "hunched"}, {"posture": "level"}]),
                        ("late_blastocyst", [{"seed": 3}])):
        for pose in poses:
            assert _drawn(name, pose) == _drawn(name), (name, pose)
    assert _drawn("actin_network", {"dense": True, "fill": False}) == _drawn("actin_network", {"dense": True})
    assert _drawn("mouse", {"style": "flat", "posture": "level"}) == _drawn("mouse", {"style": "flat"})
    assert _drawn("headfold_embryo", {"palette": "soft", "form": ""}) == _drawn("headfold_embryo", {"palette": "soft"})


def test_a_network_fills_its_oval_to_the_outline_with_long_filaments():
    g = G.find("actin_network")
    k = 4.0
    w, h = g.w * k, g.h * k
    for pose in ({"fill": True}, {"fill": True, "seed": 7}, {"fill": True, "filaments": 14}):
        svg = _drawn("actin_network", pose, color="#C9278D", k=k)
        paths = re.findall(r' d="([^"]*)"', svg)
        assert len(paths) == 1 and 'stroke="#C9278D"' in svg and 'fill="none"' in svg
        pts = _pairs(paths[0])
        # nothing leaves the oval of the box
        assert all(((x - 200) / (w / 2)) ** 2 + ((y - 200) / (h / 2)) ** 2 <= 1.02 for x, y in pts)
        # and it reaches the outline all the way round: an end near the edge in every sixth of the turn
        rim = {int((math.degrees(math.atan2((y - 200) / h, (x - 200) / w)) % 360) // 60) for x, y in pts
               if ((x - 200) / (w / 2)) ** 2 + ((y - 200) / (h / 2)) ** 2 > .8}
        assert rim == set(range(6)), (pose, rim)
        # long filaments: five arms from each branch point, on average longer than a fifth of the oval's width
        # (those cut short at the outline counted), the longest more than a third of it
        strokes = [_pairs(s_) for s_ in paths[0].split("M")[1:]]
        n = 5 * pose.get("filaments", 8)
        long_ = sorted((math.dist(s_[0], s_[-1]) for s_ in strokes), reverse=True)[:n]
        assert len(strokes) > n and sum(long_) / n > .2 * w and long_[0] > .33 * w
    few, many = (_drawn("actin_network", {"fill": True, "filaments": n}).count("Q") for n in (4, 12))
    assert many > 2 * few
    # a rounder cell than the box: the oval keeps the width and is lower
    svg = _drawn("actin_network", {"fill": True, "aspect": 2.0}, k=k)
    ys = [y for _, y in _pairs(re.findall(r' d="([^"]*)"', svg)[0])]
    assert max(ys) - min(ys) <= w / 2.0 + .5 < h


def test_an_aster_has_as_many_long_arms_as_asked_and_a_seed_turns_it():
    g = G.find("aster")
    for n in (3, 5, 7):
        svg = _drawn("aster", {"arms": n}, k=3.0)
        d = re.findall(r' d="([^"]*)"', svg)[0]
        arms = [s_ for s_ in d.split("M")[1:] if s_.startswith("300.0,300.0") or _pairs(s_)[0] == (200.0, 200.0)]
        assert len(arms) == n, (n, len(arms))
        reach = [math.dist((200, 200), _pairs(s_)[-1]) for s_ in arms]
        assert min(reach) > .4 * g.w * 3.0                              # out to the edge of the box
        assert svg.count("<circle") == 2                               # the centre and one bead
    assert _drawn("aster", {"arms": 5, "seed": 1}) != _drawn("aster", {"arms": 5, "seed": 2})
    assert _drawn("aster", {"arms": 5, "seed": 0}) == _drawn("aster", {"arms": 5})


def test_a_patchy_layer_is_soft_uneven_stretches_on_a_wall_of_its_own_colour():
    blue = "#2A8AC9"
    svg = _drawn("late_blastocyst", {"layer": "patchy"}, color=blue, style="nature")
    ink = Doc("nature", 10, 10).style.ink
    assert f'stroke="{blue}"' in svg                                    # the wall: the layer's colour, not ink
    lenses = re.findall(rf'<path d="([^"]*)" fill="{blue}" fill-opacity="0.78"/>', svg)
    assert len(lenses) >= 10
    wall = re.findall(rf'<path d="[^"]*" fill="none" stroke="{blue}"', svg)
    assert len(wall) == 1 and not re.search(rf'<path d="[^"]*" fill="none" stroke="{ink}"', svg)
    # uneven: the stretches differ in length by more than half
    spans = sorted(math.dist(_pairs(d)[0], _pairs(d)[-2]) for d in lenses)
    assert spans[-1] > 1.5 * spans[0]
    other = _drawn("late_blastocyst", {"layer": "patchy", "seed": 3}, color=blue, style="nature")
    assert other != svg and "fill-opacity" in other
    # a pale layer: its wall is drawn darker than its fill so that it is seen
    pale = _drawn("late_blastocyst", {"layer": "patchy"}, color="#CFE6F7", style="nature")
    assert 'stroke="#CFE6F7"' not in pale
    # outlines only: ink, no tone
    line = _drawn("late_blastocyst", {"layer": "patchy"}, color=blue, style="line")
    assert blue not in line and 'fill-opacity="0.78"' not in line


def test_a_plain_dying_cell_is_one_cloud_and_a_flat_rod_is_one_capsule():
    cloud = _drawn("apoptotic_cell", {"style": "plain"}, color="#B4B4B4")
    assert len(re.findall(r"<path ", cloud)) == 1 and "<circle" not in cloud and "<ellipse" not in cloud
    assert len(re.findall(r"<path |<circle |<ellipse ", _drawn("apoptotic_cell"))) > 3
    rod = _drawn("bacterium", {"style": "flat"}, color="#E8202A")
    assert rod.count("<rect") == 1 and "<path" not in rod and "Gradient" not in rod and 'fill="#E8202A"' in rod
    assert "<path" in _drawn("bacterium", color="#E8202A")

    def size(svg):
        m = re.search(r'<rect x="[^"]*" y="[^"]*" width="([\d.]+)" height="([\d.]+)" rx="([\d.]+)"', svg)
        return [float(v) for v in m.groups()]
    w, h, rx = size(_drawn("bacterium", {"style": "flat", "length": 6}))
    assert 5.5 < (w + 1) / (h + 1) < 6.5 and abs(rx - h / 2) < .01          # a capsule six times as long as wide
    w2, h2, _ = size(_drawn("bacterium", {"length": 3}))
    assert abs(w2 - w) < .01 and h2 > 1.8 * h                               # the same length, twice as thick
    w3, h3, _ = size(_drawn("bacterium", {"length": 400}))
    assert (w3 + 1) / (h3 + 1) < 12.6                                       # no thinner than one in twelve


def test_pointed_ruffles_are_narrow_tips_and_leave_a_blebbing_side_alone():
    def d_of(svg):
        return max(re.findall(r' d="([^"]*)"', svg), key=len)
    plain, sharp = _drawn("macrophage_ruffled"), _drawn("macrophage_ruffled", {"ruffles": "pointed"})
    assert plain != sharp and d_of(plain) != d_of(sharp)
    for word in ("spiky", "sharp", "points"):
        assert _drawn("macrophage_ruffled", {"ruffles": word}) == sharp
    both = _drawn("macrophage_ruffled", {"ruffles": "pointed", "blebbing": "right"})
    assert both != sharp and both != _drawn("macrophage_ruffled", {"blebbing": "right"})
    assert both.count("<circle") == _drawn("macrophage_ruffled", {"blebbing": "right"}).count("<circle") > 0


def test_a_white_flagellar_body_is_an_egg_and_a_wavy_double_line():
    svg = _drawn("flagellum", {"body": "white"}, style="nature", k=4.0)
    assert svg.count("<ellipse") == 1 and re.search(r'<ellipse [^>]*fill="#FFFFFF"', svg)
    waves = re.findall(r'<path d="([^"]*)" fill="none" stroke="(#\w+)" stroke-width="([\d.]+)"', svg)
    assert len(waves) == 2 and waves[0][0] == waves[1][0] and waves[1][1] == "#FFFFFF"
    assert float(waves[0][2]) > float(waves[1][2]) and waves[0][0].count("C") == 3
    cy = float(re.search(r'<ellipse cx="[\d.]+" cy="([\d.]+)"', svg).group(1))
    assert min(y for _, y in _pairs(waves[0][0])) < cy - 40                  # the filament stands well off the body
    assert "#335577" in _drawn("flagellum", {"body": "white", "edge": "#335577"})
    assert _drawn("flagellum", {"style": "plain"}) == _drawn("flagellum", {"body": "white"})
    assert G.part_at("flagellum", "filament")[1] < G.part_at("flagellum", "body")[1]


def test_the_two_tall_stages_differ_and_follow_a_taller_box():
    up, turned = _drawn("embryo_upright"), _drawn("embryo_turned")
    assert G.find("embryo_upright").h > 1.4 * G.find("embryo_upright").w
    assert G.find("embryo_turned").w > G.find("embryo_upright").w and G.find("embryo_turned").h > 34
    for svg in (up, turned):
        for col in ("#F29CA8", "#8DBDE6", "#3FA650", "#8A56A5"):          # cone, embryo, outline, allantois
            assert col in svg, col
        assert svg.count("<ellipse") >= 1 and svg.count("<circle") >= 5      # the sac, the knobs of the cone
    # the later stage: more knobs on a broader cone, and a row of five somites
    knobs = [len(re.findall(r'<circle [^>]*fill="#F29CA8"', svg)) for svg in (up, turned)]
    assert knobs == [5, 8]
    assert turned.count("<ellipse") >= up.count("<ellipse") + 5
    # the pose on the older element draws the same things
    same = _drawn("headfold_embryo", {"form": "upright"}, k=2.0)
    assert same.count("<circle") == up.count("<circle") and same != _drawn("headfold_embryo", {"palette": "soft"})
    assert _drawn("headfold_embryo", {"stage": "E8.5"}) == _drawn("headfold_embryo", {"form": "turned"})
    # a taller box (an event's "tall"): the drawing is taller at the same width, up to a limit

    def box(svg):
        m = re.search(r'<ellipse cx="[\d.]+" cy="[\d.]+" rx="([\d.]+)" ry="([\d.]+)"', svg)
        return float(m.group(1)), float(m.group(2))
    (rx, ry), (rx2, ry2) = box(up), box(_drawn("embryo_upright", tall=1.25))
    assert abs(rx2 - rx) < .01 and 1.2 < ry2 / ry < 1.3
    rx3, ry3 = box(_drawn("embryo_upright", tall=2.0))
    assert ry3 / rx3 < 1.45 * ry / rx
    for name in ("embryo_upright", "embryo_turned"):
        for part in ("cone", "amnion", "allantois", "embryo", "head", "yolk sac"):
            x, y = G.part_at(name, part)
            assert 0 <= x <= 1 and 0 <= y <= 1
    assert G.part_at("embryo_turned", "somites") and G.part_at("embryo_upright", "somites") is None


def test_a_hunched_rodent_is_flat_its_organ_fills_the_trunk_and_arrows_enter_at_the_nose():
    svg = _drawn("rat_hunched", {"organ": "lung", "organ_color": "#4F8FD6"}, color="#8C8C8C", k=4.0)
    assert "Gradient" not in svg and 'fill="#8C8C8C"' in svg and 'fill="#4F8FD6"' in svg
    organ = re.search(r'<path d="([^"]*)" fill="#4F8FD6"', svg).group(1)
    body = max(re.findall(r' d="([^"]*)"', svg), key=len)

    def spread(d, i):
        vals = [p_[i] for p_ in _pairs(d)]
        return max(vals) - min(vals)
    assert spread(organ, 0) > .36 * spread(body, 0) and spread(organ, 1) > .5 * spread(body, 1)
    # the same on the flat mouse and rat, by the pose
    for name in ("mouse", "rat"):
        posed = _drawn(name, {"style": "flat", "posture": "hunched", "organ": "lung"})
        assert posed != _drawn(name, {"style": "flat", "organ": "lung"}) and "Gradient" not in posed
    # arrows: three, in a colour of their own, all starting at the nose and ending inside the organ
    lung = {"organ": "lung", "organ_color": "#4F8FD6"}
    arrows = _drawn("rat_hunched", {**lung, "arrows": True}, k=4.0)
    assert "#5B2D91" in arrows and "#5B2D91" not in _drawn("rat_hunched", lung, k=4.0)
    shafts = re.findall(r'<path d="(M[^"]*)" fill="none" stroke="#5B2D91"', arrows)
    assert len(shafts) == 3 and arrows.count('fill="#5B2D91"') == 3
    starts, ends = [_pairs(s_)[0] for s_ in shafts], [_pairs(s_)[-1] for s_ in shafts]
    assert max(math.dist(a, starts[0]) for a in starts) < 8
    ox = [p_[0] for p_ in _pairs(re.search(r'<path d="([^"]*)" fill="#4F8FD6"', arrows).group(1))]
    oy = [p_[1] for p_ in _pairs(re.search(r'<path d="([^"]*)" fill="#4F8FD6"', arrows).group(1))]
    assert all(min(ox) < x < max(ox) and min(oy) < y < max(oy) for x, y in ends)
    assert all(x > max(ox) for x, _ in starts)                            # from the nose, in front of the trunk
    assert "#C0392B" in _drawn("rat_hunched", {"organ": "lung", "arrows": True, "arrow_color": "#C0392B"})
    # facing left mirrors it, and its parts with it
    nose_r, nose_l = G.part_at("rat_hunched", "nose"), G.part_at("rat_hunched", "nose", {"facing": "left"})
    assert nose_r[0] > .9 and nose_l[0] < .1 and nose_r[1] == nose_l[1]
    assert G.part_at("mouse", "lung", {"style": "flat", "posture": "hunched"}) != \
        G.part_at("mouse", "lung", {"style": "flat"})
    assert _drawn("rat_hunched", {"facing": "left"}) != _drawn("rat_hunched")


def test_the_docked_parts_have_a_bay_a_point_and_a_stalk():
    def xs(svg):
        d = max(re.findall(r' d="([^"]*)"', svg), key=len)
        return _pairs(d)
    k = 4.0
    cup, g = xs(_drawn("part_cup", k=k)), G.find("part_cup")
    left, top = 200 - g.w * k / 2, 200 - g.h * k / 2
    # a pointed bay in the right side: the outline comes back to about two thirds of the width at mid height
    apex = [p_ for p_ in cup if abs(p_[1] - 200) < 1 and .55 < (p_[0] - left) / (g.w * k) < .75]
    assert apex and G.part_at("part_cup", "notch")[0] > .6
    assert _drawn("part_cup", {"notch": "round"}, k=k) != _drawn("part_cup", k=k)
    mirrored = xs(_drawn("part_cup", {"side": "left"}, k=k))
    assert any(abs(p_[1] - 200) < 1 and .25 < (p_[0] - left) / (g.w * k) < .45 for p_ in mirrored)
    wedge, gw = xs(_drawn("part_wedge", k=k)), G.find("part_wedge")
    wl = 200 - gw.w * k / 2
    tip = min(wedge)
    assert (tip[0] - wl) / (gw.w * k) < .08 and abs(tip[1] - 200) < 3            # its point, on the left
    assert gw.h < g.h and gw.w < g.w                                             # it sits inside the cup's bay
    assert len(xs(_drawn("part_wedge", {"notch": False}, k=k))) < len(wedge)
    lobe = _drawn("part_lobe", k=k)
    assert len(re.findall(r"<path ", lobe)) > len(re.findall(r"<path ", _drawn("part_lobe", {"stalk": False}, k=k)))
    assert G.part_at("part_lobe", "stalk")[1] > G.part_at("part_lobe", "lobe")[1]
    assert top < 200 and all(G.part_at(n, "nope") is None for n in ("part_cup", "part_wedge", "part_lobe"))
    for name in ("part_cup", "part_wedge", "part_lobe"):
        assert "#3C8FD0" in _drawn(name, color="#3C8FD0", style="science") or \
            "Gradient" in _drawn(name, color="#3C8FD0", style="science")


FIGURE = {
    "kind": "abstract", "arrangement": "bands",
    "panels": [
        {"id": "a", "title": "Zebrafish oocyte", "items": [
            {"id": "a1", "glyph": "aster", "label": "Asters", "pose": {"arms": 5}, "color": "#C9278D"},
            {"id": "a2", "glyph": "actin_network", "label": "Network", "pose": {"fill": True}, "color": "#C9278D",
             "size": 1.6},
            {"id": "a3", "glyph": "apoptotic_cell", "label": "Lost", "pose": {"style": "plain"}}]},
        {"id": "b", "title": "Wnt reporter line", "items": [
            {"id": "b1", "glyph": "late_blastocyst", "label": "Stretched", "pose": {"layer": "patchy", "seed": 2},
             "color": "#2A8AC9"},
            {"id": "b2", "glyph": "embryo_upright", "label": "Head fold", "size": 1.4},
            {"id": "b3", "glyph": "headfold_embryo", "label": "Turning", "pose": {"form": "turned"}, "size": 1.6}]},
        {"id": "c", "title": "Infection model", "items": [
            {"id": "c1", "glyph": "bacterium", "label": "Rod", "pose": {"style": "flat", "length": 5},
             "color": "#E8202A"},
            {"id": "c2", "glyph": "macrophage_ruffled", "label": "Macrophage", "pose": {"ruffles": "pointed"}},
            {"id": "c3", "glyph": "rat_hunched", "label": "Rat", "pose": {"organ": "lung", "arrows": True,
                                                                         "facing": "left"}},
            {"id": "c4", "glyph": "flagellum", "label": "Motor", "pose": {"body": "white"}}]},
        {"id": "d", "title": "Clock complex", "items": [
            {"id": "d1", "glyph": "part_cup", "label": "Cup", "color": "#5BB7DB"},
            {"id": "d2", "glyph": "part_wedge", "label": "Wedge", "color": "#E9A3C9"},
            {"id": "d3", "glyph": "part_lobe", "label": "Lobe", "color": "#E8792B"}]}],
    "links": [{"from": "a1", "to": "a2"}, {"from": "b1", "to": "b2"}, {"from": "b2", "to": "b3"}],
}
COURSE = {
    "kind": "timeline",
    "timeline": {"unit": "day", "start": 0, "end": 3, "events": [
        {"t": 0, "label": "E6.5", "glyph": "egg_cylinder", "side": "below", "size": 2.0, "pose": {"palette": "soft"}},
        {"t": 1, "label": "E7.5", "glyph": "gastrula", "side": "below", "size": 2.2, "pose": {"palette": "soft"}},
        {"t": 2, "label": "E8.0", "glyph": "embryo_upright", "side": "below", "size": 2.2, "tall": 1.2},
        {"t": 3, "label": "E8.5", "glyph": "embryo_turned", "side": "below", "size": 2.4, "tall": 1.3}]},
}


def test_the_elements_sit_in_figures_at_every_scale_and_a_saved_spec_is_read_again():
    for spec in (FIGURE, COURSE):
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
    assert {"aster", "actin_network", "apoptotic_cell", "late_blastocyst", "embryo_upright", "headfold_embryo",
            "bacterium", "macrophage_ruffled", "rat_hunched", "flagellum", "part_cup", "part_wedge",
            "part_lobe"} <= names
    items = {i["id"]: i for p_ in r["spec"]["panels"] for i in p_["items"]}
    assert items["a2"]["pose"] == {"fill": True} and items["a1"]["pose"] == {"arms": 5}
    assert items["b1"]["pose"] == {"layer": "patchy", "seed": 2} and items["b3"]["pose"] == {"form": "turned"}
    assert items["c1"]["pose"] == {"style": "flat", "length": 5}
    assert items["c3"]["pose"] == {"organ": "lung", "arrows": True, "facing": "left"}
    assert "#5B2D91" in r["svg"] and 'fill-opacity="0.78"' in r["svg"]
    r = render(COURSE, "cell")
    assert {"egg_cylinder", "gastrula", "embryo_upright", "embryo_turned"} <= \
        set(re.findall(r"sc-glyph-(\w+)", r["svg"]))
    ev = r["spec"]["timeline"]["events"]
    assert ev[2]["tall"] == 1.2 and ev[3]["tall"] == 1.3
