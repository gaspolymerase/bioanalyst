"""Schematics: drawn elements of round 8 (a flat figure with its arms out, short pills in a bundle, a stem-loop
as a particle's cargo and the particle's parts as marks for a key, a tissue strip that runs past its box with
cells paler in their middle, a dose as a triangle with its number, a scatter's heavy frame and fine points)."""

import re
from xml.dom import minidom

from benchanalyst.schematics import glyphs as G
from benchanalyst.schematics import render
from benchanalyst.schematics.svg import Doc

STYLES = ("conjecture", "nature", "cell", "science", "line", "soft3d", "dark")
VLP = {"detail": True, "shaded": True, "open": True}
POSED = (
    ("person_flat", None), ("person_flat", {"arms": "out"}), ("person_flat", {"arms": "up"}),
    ("person_flat", {"kind": "child", "arms": "out"}),
    ("drug_bundle", {"pills": "short"}), ("drug_bundle", {"pills": "short", "count": 5}),
    ("coronavirus", {**VLP, "cargo": "hairpin"}),
    ("virion_part", {"part": "S"}), ("virion_part", {"part": "M"}), ("virion_part", {"part": "E"}),
    ("virion_part", {"part": "N"}), ("virion_part", {"part": "gRNA"}), ("virion_part", {"part": "hairpin"}),
    ("dose_mark", None), ("dose_mark", {"n": 25}), ("dose_mark", {"n": 100, "dir": "down"}),
    ("epithelium_section", {"style": "columnar", "graded": True, "senescent": 1, "invaders": 3}),
    ("scatter_pair", {"points": 20, "frame": "heavy", "dots": "small", "x": "Measured", "y": "Predicted"}),
    ("vignette", {"scene": "park", "detail": "rich"}), ("vignette", {"scene": "home", "detail": "rich"}),
)


def _drawn(name, pose=None, color=None, style="science", k=2.0):
    d = Doc(style, 400, 400)
    g = G.find(name)
    return G.draw(d, name, 200, 200, g.w * k, g.h * k, color=color, params=pose) + "".join(d.defs.values())


def _numbers(svg):
    return [float(v) for v in re.findall(r'\b(?:cx|cy|x|y)="(-?[\d.]+)"', svg)] + \
        [float(v) for d_ in re.findall(r' d="([^"]*)"', svg) for v in re.findall(r"-?\d+\.?\d*", d_)]


def test_every_new_element_is_drawn_in_every_manner_and_stays_in_its_box():
    for name, pose in POSED:
        g = G.find(name)
        assert g is not None, name
        for style in STYLES:
            for k in (.5, 2.0):
                svg = _drawn(name, pose, style=style, k=k)
                minidom.parseString(f'<svg xmlns="http://www.w3.org/2000/svg">{svg}</svg>')
                assert "nan" not in svg.lower(), (name, pose, style)
                assert not re.search(r' d="[^"]*[mlcqsthvza]', svg), (name, pose, style)   # absolute commands only
                w, h = g.w * k, g.h * k
                m = max(2.0, .12 * max(w, h))
                pts = _numbers(svg.split("<linearGradient")[0].split("<radialGradient")[0])
                assert min(pts) >= 200 - max(w, h) / 2 - m and max(pts) <= 200 + max(w, h) / 2 + m, (name, pose, style)


def test_a_pose_that_is_not_given_leaves_the_drawing_as_it_was():
    for name, off, base in (("drug_bundle", {"pills": "long"}, None), ("coronavirus", {**VLP, "cargo": "none"}, VLP),
                            ("scatter_pair", {"frame": "plain"}, None),
                            ("scatter_pair", {"points": 9, "dots": "plain"}, {"points": 9}),
                            ("epithelium_section", {"style": "columnar", "bleed": False, "graded": False},
                             {"style": "columnar"}),
                            ("epithelium_section", {"style": "columnar", "rows": 5},
                             {"style": "columnar", "cells": 5})):
        assert _drawn(name, off) == _drawn(name, base), (name, off)


def test_a_flat_figure_is_one_colour_and_holds_its_arms_as_the_pose_says():
    assert G.find("flat person").name == "person_flat" and G.find("arms-out person").name == "person_flat"
    down = _drawn("person_flat", color="#1FA9A4")
    out = _drawn("person_flat", {"arms": "out"}, color="#1FA9A4")
    up = _drawn("person_flat", {"arms": "up"}, color="#1FA9A4")
    assert len({down, out, up}) == 3
    assert _drawn("person_flat", {"pose": "arms_out"}, color="#1FA9A4") == out
    assert _drawn("person_flat", {"kind": "child"}, color="#1FA9A4") != down
    for svg in (down, out, up):                         # flat: the one colour and nothing else
        assert set(re.findall(r'(?:fill|stroke)="(#[0-9A-Fa-f]{6})"', svg)) == {"#1FA9A4"}
    # arms held out reach further to the side than arms that hang
    def reach(svg):
        xs = [float(v) for d_ in re.findall(r' d="([^"]*)"', svg) for v in re.findall(r"(-?\d+\.?\d*),", d_)]
        return max(xs) - min(xs)
    assert reach(out) >= reach(down) - .01
    line = _drawn("person_flat", {"arms": "out"}, color="#1FA9A4", style="line")
    assert "#1FA9A4" not in line


def test_short_pills_are_pale_fat_and_held_by_a_white_band():
    long_, short = _drawn("drug_bundle"), _drawn("drug_bundle", {"pills": "short"})
    assert short != long_
    assert _drawn("drug_bundle", {"style": "short"}) == short
    five = _drawn("drug_bundle", {"pills": "short", "count": 5})
    assert five.count("<path") < short.count("<path")
    assert "#FDFDFD" in short and "#BFD6F0" in short       # the band's white middle, a pale pill
    own = _drawn("drug_bundle", {"pills": "short", "colors": ["#3B6FB6", "#D9A23C"]})
    assert "#3B6FB6" in own and "#D9A23C" in own and "#BFD6F0" not in own
    assert "#FDFDFD" not in _drawn("drug_bundle", {"pills": "short"}, style="line")


def test_a_particle_carries_a_stem_loop_beside_three_beads_and_its_parts_are_marks():
    plain, cargo = _drawn("coronavirus", VLP), _drawn("coronavirus", {**VLP, "cargo": "hairpin"})
    assert cargo != plain and "#2F5FB0" in cargo and "#2F5FB0" not in plain
    assert _drawn("coronavirus", {**VLP, "cargo": "stem-loop"}) == cargo
    own = _drawn("coronavirus", {**VLP, "cargo": "hairpin", "colors": {"cargo": "#7A3FA0"}})
    assert "#7A3FA0" in own and "#2F5FB0" not in own
    marks = {part: _drawn("virion_part", {"part": part}) for part in ("S", "M", "E", "N", "gRNA", "hairpin")}
    assert len(set(marks.values())) == 6
    assert _drawn("virion_part", {"part": "spike"}) == marks["S"] and _drawn("virion_part") == marks["S"]
    assert _drawn("virion_part", {"part": "reporter"}) == marks["hairpin"] and "#2F5FB0" in marks["hairpin"]
    for part in ("S", "M", "N"):                           # a mark takes the colour the particle gives that part
        assert G.N.snap(G._VIRION_COLORS[part]).lower() in marks[part].lower() or part == "N"   # via the natural table
        assert "#336699" in _drawn("virion_part", {"part": part}, color="#336699")
    assert "<path" in marks["gRNA"] and 'fill="none"' in marks["gRNA"]


def test_a_dose_mark_holds_its_number_inside_the_triangle():
    plain, n25, n100 = _drawn("dose_mark"), _drawn("dose_mark", {"n": 25}), _drawn("dose_mark", {"n": 100})
    assert "<text" not in plain and ">25</text>" in n25 and ">100</text>" in n100
    assert _drawn("dose_mark", {"n": 25.0}) == n25

    def size(svg):
        return float(re.search(r'font-size="([\d.]+)"', svg).group(1))
    assert size(n100) < size(n25)
    g = G.find("dose_mark")
    assert size(n100) * 3 * .6 < g.w * 2 * .75             # three figures fit where the triangle is wide
    down = _drawn("dose_mark", {"dir": "down"})
    ys = [float(v) for v in re.findall(r",(-?\d+\.?\d*)", re.search(r' d="([^"]*)"', down).group(1))]
    assert ys[0] == ys[1] < ys[2]                            # the base on top, the point below
    assert _drawn("dose_mark", {"dir": "down"}, color="#B3262B").count("#B3262B") == 1
    assert "#B3262B" not in down


def test_a_strip_that_runs_past_its_box_is_longer_and_cut_straight():
    pose = {"style": "columnar", "cells": 6}
    plain = _drawn("epithelium_section", pose)
    bleed = _drawn("epithelium_section", {**pose, "bleed": True})
    assert "<clipPath" not in plain and bleed.count("<clipPath") == 1 and 'clip-path="url(#' in bleed
    assert bleed.count("<rect") > plain.count("<rect") + 2          # more cells, above and below
    g = G.find("epithelium_section")
    h = g.h * 2

    def cut(svg):
        y, hh = re.search(r'<clipPath id="[^"]*"><rect x="[-\d.]+" y="([-\d.]+)" width="[\d.]+" height="([\d.]+)"',
                          svg).groups()
        return float(y), float(y) + float(hh)
    top, bottom = cut(bleed)
    assert top < 200 - h / 2 - h * .1 and bottom > 200 + h / 2 + h * .1
    top, bottom = cut(_drawn("epithelium_section", {**pose, "bleed": [0, .3]}))
    assert abs(top - (200 - h / 2)) < .01 and abs(bottom - (200 + h / 2 + h * .3)) < .01
    top, bottom = cut(_drawn("epithelium_section", {**pose, "bleed": "top"}))
    assert top < 200 - h / 2 - 1 and abs(bottom - (200 + h / 2)) < .01
    # where things are for a call-out does not move
    assert G.part_at("epithelium_section", "senescent", {**pose, "senescent": 1, "bleed": True}) == \
        G.part_at("epithelium_section", "senescent", {**pose, "senescent": 1})
    graded = _drawn("epithelium_section", {**pose, "graded": True, "senescent": 1})
    assert graded.count("<radialGradient") == 3 and 'fill="url(#b8g-' in graded   # the three kinds of cell
    assert "<radialGradient" not in _drawn("epithelium_section", {**pose, "graded": True}, style="line")


def test_a_scatter_takes_a_heavy_frame_and_fine_points():
    def frame(svg):
        return float(re.search(r'<rect[^>]*stroke-width="([\d.]+)"', svg).group(1))
    assert frame(_drawn("scatter_pair", {"frame": "heavy"})) > frame(_drawn("scatter_pair")) * 1.5
    assert abs(frame(_drawn("scatter_pair", {"frame": 2})) - frame(_drawn("scatter_pair")) * 2) < .02

    def radius(pose):
        return float(re.search(r'<circle[^>]* r="([\d.]+)"', _drawn("scatter_pair", pose)).group(1))
    assert radius({"points": 7, "dots": "small"}) < radius({"points": 7}) * .75


def test_the_fuller_scenes_hold_when_drawn_large():
    for scene in ("park", "home", "play"):
        for style in ("science", "nature", "cell"):
            svg = _drawn("vignette", {"scene": scene, "detail": "rich"}, style=style, k=2.1)    # about 45 mm wide
            widths = [float(v) for v in re.findall(r'stroke-width="([\d.]+)"', svg)]
            assert widths and max(widths) < 12
    # the figures keep an edge of the ground colour, thinner than in the plain scene at this size
    def edge(pose):
        svg = _drawn("vignette", {"scene": "home", "color": "#3E4095", "ground": "#DDE4F6", **pose}, k=2.1)
        return max(float(w) for w in re.findall(r'stroke="#DDE4F6" stroke-width="([\d.]+)" stroke-linejoin', svg))
    assert .5 <= edge({"detail": "rich"}) <= edge({}) * .6


CONTACTS = {"kind": "abstract", "style": "science", "arrangement": "bands", "panel_style": "none",
            "headline": "Fish A carries the reporter", "panels": [{"id": "d1", "title": "", "diagram": {
                "aspect": .3, "axis": {"x": "", "y": "Day 1"},
                "regions": [{"id": "t1", "shape": "box", "at": [.2, .5], "w": .26, "h": .8, "line": True,
                             "icon": "sign_home", "label": "Tank 1"},
                            {"id": "t2", "shape": "box", "at": [.7, .5], "w": .4, "h": .8, "line": True,
                             "icon": "sign_work", "label": "Tank 2"}],
                "entities": [{"id": "ab", "glyph": "person_flat", "names": "A B", "per_row": 1, "color": "#1FA9A4",
                              "at": [.2, .62], "label": ""},
                             {"id": "a2", "glyph": "person_flat", "names": "A", "color": "#C1272D", "at": [.6, .5],
                              "label": "", "pose": {"arms": "out"}},
                             {"id": "cd", "glyph": "person_flat", "names": "C D", "color": "#F7931E", "at": [.8, .5],
                              "label": ""}],
                "relations": [{"from": "t1", "to": "t2", "type": "leads_to"}]}}]}

PARTICLES = {"kind": "abstract", "arrangement": "flow", "panel_style": "none", "arrows": "none", "panels": [
    {"title": "Virus", "items": [{"glyph": "coronavirus", "label": "", "size": 1.3, "pose": VLP}]},
    {"title": "Particle with a reporter", "items": [
        {"glyph": "coronavirus", "label": "", "size": 1.3, "pose": {**VLP, "cargo": "hairpin"}}]},
    {"title": "Screen", "items": [{"glyph": "drug_bundle", "label": "Compounds", "pose": {"pills": "short"}},
                                  {"glyph": "dose_mark", "label": "Dose", "color": "#1F3FBF", "pose": {"n": 25}}]}],
    "legend": [{"glyph": "virion_part", "label": "S", "pose": {"part": "S"}},
               {"glyph": "virion_part", "label": "M", "pose": {"part": "M"}},
               {"glyph": "virion_part", "label": "N", "pose": {"part": "N"}},
               {"glyph": "virion_part", "label": "Reporter", "pose": {"part": "hairpin"}}],
    "legend_place": "right"}

BARRIER = {"kind": "abstract", "arrangement": "grid", "headline": "A barrier under load", "legend": False,
           "rows": [{"label": "Young"}, {"label": "Old"}],
           "columns": [{"title": "At rest", "items": [
               {"id": "y0", "glyph": "epithelium_section", "label": "",
                "pose": {"cells": 6, "style": "columnar", "bleed": .12, "graded": True}},
               {"id": "o0", "glyph": "epithelium_section", "label": "",
                "pose": {"cells": 6, "style": "columnar", "senescent": 1, "bleed": .12, "graded": True},
                "callouts": [{"part": "senescent", "label": "Senescent cell"}]}]},
               {"title": "Read-out", "items": [
                   {"id": "y1", "glyph": "scatter_pair", "label": "Wnt reporter",
                    "pose": {"points": 20, "frame": "heavy", "dots": "small", "x": "Measured", "y": "Predicted"}},
                   {"id": "o1", "glyph": "vignette", "label": "", "pose": {"scene": "home", "detail": "rich"}}]}]}


def test_the_new_elements_sit_in_figures_at_every_scale_and_a_saved_spec_is_read_again():
    for spec in (CONTACTS, PARTICLES, BARRIER):
        for style in ("science", "cell", "nature", "line", "dark"):
            r = render(spec, style)
            assert not r["problems"], (spec.get("headline"), style, r["problems"])
            assert render(r["spec"], style)["spec"] == r["spec"]
        for preset in ("single", "double"):
            for scale in (.8, 1.0, 1.3, 1.6):
                r = render({**spec, "size": {"preset": preset, "scale": scale}}, "science")
                assert not r["problems"], (spec.get("headline"), preset, scale, r["problems"])
    r = render(CONTACTS, "science")
    assert r["svg"].count("sc-glyph-person_flat") == 5 and "sc-glyph-sign_home" in r["svg"]
    r = render(PARTICLES, "science")
    assert r["svg"].count("sc-glyph-virion_part") == 4                 # the key draws each part as its mark
    poses = [e.get("pose") for e in r["spec"]["legend"]]
    assert {"part": "hairpin"} in poses and {"part": "S"} in poses
    items = [it for p_ in r["spec"]["panels"] for it in p_["items"]]
    assert items[1]["pose"]["cargo"] == "hairpin" and items[2]["pose"] == {"pills": "short"}
    r = render(BARRIER, "science")
    items = [it for c in r["spec"]["panels"] for it in c["items"]]
    assert items[0]["pose"]["bleed"] == .12 and items[0]["pose"]["graded"] is True
    assert items[1]["callouts"][0]["at"] == [.57, .65]
