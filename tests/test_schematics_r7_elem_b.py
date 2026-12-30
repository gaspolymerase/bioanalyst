"""Schematics: drawn elements with a second manner (a columnar tissue strip with leaf-shaped cells behind it, a
network as nodes and edges, a scatter of a few large points, a faint zona and an outer layer in patches, an embryo
taller than wide, plain antigen dots, fuller scenes of people)."""

import re
from xml.dom import minidom

from benchanalyst.schematics import glyphs as G
from benchanalyst.schematics import render
from benchanalyst.schematics.svg import Doc

STYLES = ("conjecture", "nature", "cell", "science", "line", "soft3d", "dark")
POSED = (
    ("epithelium_section", {"style": "columnar"}),
    ("epithelium_section", {"style": "columnar", "senescent": 1, "infected": True, "signals": 14, "invaders": 3}),
    ("epithelium_section", {"style": "columnar", "senescent": 3, "cells": 4, "invaders": 6}),
    ("epithelium_section", {"style": "columnar", "senescent": 2, "cells": 10}),
    ("neural_net", {"trained": False}), ("neural_net", {"trained": True}),
    ("neural_net", {"layers": [4, 5, 3, 2], "trained": True}), ("neural_net", {"layers": "2-1"}),
    ("scatter_pair", {"points": 6}), ("scatter_pair", {"points": 30, "x": "Measured", "y": "Predicted"}),
    ("zygote", {"zona": "faint"}), ("morula", {"zona": "faint", "irregular": True}),
    ("early_blastocyst", {"zona": "faint", "irregular": True}), ("blastocyst", {"zona": "faint"}),
    ("blastocyst", {"layer": "patchy", "zona": "faint", "irregular": True}),
    ("late_blastocyst", {"layer": "patchy"}), ("late_blastocyst", {"layer": "patchy", "tall": True, "zona": "faint"}),
    ("late_blastocyst", {"layer": "thin", "tall": 1.3, "irregular": True}),
    ("fdc", {"dots": "plain"}), ("fdc", {"dots": "plain", "uneven": True, "arms": 8}),
    ("vignette", {"scene": "park", "detail": "rich"}), ("vignette", {"scene": "home", "detail": "rich"}),
    ("vignette", {"scene": "home", "detail": "rich", "people": 3, "backdrop": False}),
    ("vignette", {"scene": "play", "detail": "rich"}),
    ("vignette", {"scene": "play", "detail": "rich", "backdrop": False}),
    ("vignette", {"scene": "street", "detail": "rich"}),
)


def _drawn(name, pose=None, color=None, style="science", k=2.0):
    d = Doc(style, 400, 400)
    g = G.find(name)
    return G.draw(d, name, 200, 200, g.w * k, g.h * k, color=color, params=pose) + "".join(d.defs.values())


def _numbers(svg):
    return [float(v) for v in re.findall(r'\b(?:cx|cy|x|y)="(-?[\d.]+)"', svg)] + \
        [float(v) for d_ in re.findall(r' d="([^"]*)"', svg) for v in re.findall(r"-?\d+\.?\d*", d_)]


def _circles(svg):
    return [(float(x), float(y), float(r), rest) for x, y, r, rest in
            re.findall(r'<circle cx="([\d.]+)" cy="([\d.]+)" r="([\d.]+)"([^>]*)/>', svg)]


def test_every_new_pose_is_drawn_in_every_manner_and_stays_in_its_box():
    for name, pose in POSED:
        g = G.find(name)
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
    # the words of a new pose that mean "not this" draw the plain element
    for name, off in (("epithelium_section", {"style": "plain"}), ("scatter_pair", {"points": False}),
                      ("fdc", {"dots": "ringed"}), ("vignette", {"detail": "plain"}),
                      ("late_blastocyst", {"tall": False}), ("vignette", {"scene": "home", "detail": False})):
        base = {k: v for k, v in off.items() if k == "scene"}
        assert _drawn(name, off) == _drawn(name, base), (name, off)
    assert _drawn("late_blastocyst", {"layer": "thin", "tall": 1}) == _drawn("late_blastocyst", {"layer": "thin"})


def test_a_columnar_strip_has_tall_cells_leaf_cells_behind_and_the_senescent_cell_among_them():
    plain = _drawn("epithelium_section", {"cells": 6})
    col = _drawn("epithelium_section", {"cells": 6, "style": "columnar"})
    assert col != plain and col.count("<rect") >= 6
    # the cells behind are drawn as closed curves (leaf shapes), not as discs turned at an angle
    assert plain.count("<ellipse") - col.count("<ellipse") >= 5 and col.count("<path") >= 9
    sen = _drawn("epithelium_section", {"style": "columnar", "senescent": 1})
    assert "#C9303A" in sen and "#C9303A" not in col
    # the invaders: an arriving one, one lying between two epithelial cells, the others further in
    inv = _drawn("epithelium_section", {"style": "columnar", "invaders": 3})
    assert inv.count('fill="#F28A2E"') == 4 and col.count('fill="#F28A2E"') == 0
    assert _drawn("epithelium_section", {"style": "columnar", "infected": True}).count('fill="#F28A2E"') == 4
    # the four states of one tissue line up: the epithelium is drawn the same in each
    rect = re.compile(r'<rect x="([\d.]+)" y="([\d.]+)"')
    assert rect.findall(col)[:6] == rect.findall(sen)[:6] == rect.findall(inv)[:6]
    # its parts are found where this manner draws them, and the plain strip keeps its own
    q = {"style": "columnar", "cells": 6, "senescent": 1, "invaders": 3}
    fx, fy = G.part_at("epithelium_section", "invader", q)
    # on a gap between two cells: one gap higher where a senescent cell lies below, so the rods end above it
    assert .2 < fx < .32 and abs(fy - (2 + 1 * 106 / 6) / 110) < .01
    fy0 = G.part_at("epithelium_section", "invader", {"style": "columnar", "cells": 6, "invaders": 3})[1]
    assert abs(fy0 - (2 + 2 * 106 / 6) / 110) < .01
    # the arriving rod stands no higher for that: a cell that cuts the strip at its top would cut the rod
    rod = re.compile(r'<ellipse cx="[\d.]+" cy="([\d.]+)"[^>]*rotate\(58')
    assert rod.findall(_drawn("epithelium_section", q)) == rod.findall(inv) != []
    # what a senescent cell gives off lies beside and above it, so that its name has clear ground below them
    g = G.find("epithelium_section")
    many = _drawn("epithelium_section", dict(q, signals=14))
    ys = [float(v) for v in re.findall(r'<path d="M[\d.]+,([\d.]+) L[^"]*Z" fill="#B8323A"', many)]
    assert len(ys) == 14 and max(ys) < 200 + g.h * 2 * (.86 - .5)
    assert G.part_at("epithelium_section", "pamps", q)[0] > .6
    assert G.part_at("epithelium_section", "senescent", q) == (.57, .65)
    assert G.part_at("epithelium_section", "signals", q)[0] > .8
    assert G.part_at("epithelium_section", "pamps", {"cells": 6, "invaders": 3}) == (.62, .609)
    # colours can be named, as in the plain strip
    own = _drawn("epithelium_section", {"style": "columnar", "senescent": 1,
                                        "colors": ["#DDEEBB", "#99BBDD", "#AA2255"]})
    assert "#DDEEBB" in own and "#99BBDD" in own and "#AA2255" in own and "#C9303A" not in own


def test_a_network_is_nodes_joined_by_lines_and_training_colours_it():
    icon = _drawn("neural_net")
    idle = _drawn("neural_net", {"trained": False})
    lit = _drawn("neural_net", {"trained": True})
    assert idle != icon and len(_circles(idle)) == 7 and len(_circles(lit)) == 7
    fills = [re.search(r'fill="(#\w+)"', rest).group(1) for *_, rest in _circles(lit)]
    assert fills == ["#E5282C"] * 3 + ["#F5A31B"] * 3 + ["#1E9B57"]
    assert {re.search(r'fill="(#\w+)"', rest).group(1) for *_, rest in _circles(idle)} == {"#C6CDE6"}
    # every node of a layer is joined to every node of the next: 3 x 3 + 3 x 1 lines
    assert len(re.findall(r"M[\d.]+,[\d.]+ L[\d.]+,[\d.]+", lit)) == 12
    # it reads small: at 16 pt wide a node is still more than a point across, and nodes do not touch
    small = _circles(_drawn("neural_net", {"trained": True}, k=16 / 34))
    assert all(r * 2 > 1.5 for _, _, r, _ in small)
    assert all((ax - bx) ** 2 + (ay - by) ** 2 > (ar + br) ** 2 for i, (ax, ay, ar, _) in enumerate(small)
               for bx, by, br, _ in small[i + 1:])
    big = _circles(_drawn("neural_net", {"layers": [4, 5, 3, 2], "trained": True}))
    assert len(big) == 14
    assert len(_circles(_drawn("neural_net", {"layers": "3-3-1"}))) == 7
    assert len(_circles(_drawn("neural_net", {"layers": "nonsense"}))) == 7
    mine = _drawn("neural_net", {"trained": True, "colors": ["#112233", "#445566", "#778899"]})
    assert "#112233" in mine and "#778899" in mine and "#E5282C" not in mine
    # outlines only: an untrained network is hollow, a trained one has filled nodes
    ink = Doc("line", 10, 10).style.ink
    assert f'fill="{ink}"' not in _drawn("neural_net", {"trained": False}, style="line")
    assert f'fill="{ink}"' in _drawn("neural_net", {"trained": True}, style="line")
    assert G.part_at("neural_net", "output") == (.88, .5)


def test_a_scatter_of_few_points_has_larger_points():
    full = _circles(_drawn("scatter_pair"))
    few = _circles(_drawn("scatter_pair", {"points": 6}))
    many = _circles(_drawn("scatter_pair", {"points": 30}))
    assert len(full) == 14 and len(few) == 6 and len(many) == 30
    assert few[0][2] > full[0][2] * 1.4 and many[0][2] < few[0][2]
    xs = [x for x, *_ in few]
    assert xs == sorted(xs)                                    # along the diagonal, left to right
    ys = [y for _, y, *_ in few]
    assert ys[0] > ys[-1]


def test_a_faint_zona_is_two_hairlines_and_a_patchy_layer_is_patches_on_a_thin_wall():
    st = Doc("nature", 10, 10).style
    shaded = _drawn("early_blastocyst", {"zona": "shaded", "irregular": True}, style="nature")
    faint = _drawn("early_blastocyst", {"zona": "faint", "irregular": True}, style="nature")
    assert "g-zona" in shaded and "g-zona" not in faint and "Gradient" not in faint
    # no ink in it: its two lines are a pale grey, thinner than an outline
    ring = re.findall(r'<path d="[^"]*" fill="(#\w+)" stroke="(#\w+)" stroke-width="([\d.]+)"/>', faint)[:2]
    assert len(ring) == 2 and all(s != st.ink and float(w) < st.stroke for _, s, w in ring)
    for name in ("zygote", "morula", "blastocyst", "late_blastocyst"):
        assert "g-zona" not in _drawn(name, {"zona": "faint"}, style="nature")
        assert _drawn(name, {"zona": "faint"}) != _drawn(name, {"zona": "shaded"})
    thin = _drawn("late_blastocyst", {"layer": "thin"}, color="#2A8AC9")
    patchy = _drawn("late_blastocyst", {"layer": "patchy"}, color="#2A8AC9")
    assert patchy != thin
    assert patchy.count('fill="#2A8AC9"') >= 10 and thin.count('fill="#2A8AC9"') == 1
    # taller than wide: the same height, a narrower drawing
    def span(svg, i):
        pts = re.findall(r"(-?[\d.]+),(-?[\d.]+)", " ".join(re.findall(r' d="([^"]*)"', svg)))
        vals = [float(p[i]) for p in pts]
        return max(vals) - min(vals)
    tall = _drawn("late_blastocyst", {"layer": "patchy", "tall": True}, color="#2A8AC9")
    assert abs(span(tall, 1) - span(patchy, 1)) < .5 and .85 < span(tall, 0) / span(patchy, 0) < .95
    taller = _drawn("late_blastocyst", {"layer": "patchy", "tall": 1.3}, color="#2A8AC9")
    assert span(taller, 0) < span(tall, 0)
    assert G.part_at("late_blastocyst", "trophectoderm") and G.part_at("late_blastocyst", "epiblast")


def test_plain_antigen_dots_are_small_and_carry_no_ring():
    st = Doc("nature", 10, 10).style
    red = st.color("inhibit")
    ringed = [c for c in _circles(_drawn("fdc", style="nature")) if f'fill="{red}"' in c[3]]
    plain = [c for c in _circles(_drawn("fdc", {"dots": "plain"}, style="nature")) if f'fill="{red}"' in c[3]]
    assert len(ringed) == len(plain) == 6
    assert all("stroke" in c[3] for c in ringed) and not any("stroke" in c[3] for c in plain)
    assert plain[0][2] < ringed[0][2] * .8
    assert [c[:2] for c in plain] == [c[:2] for c in ringed]           # at the same tips
    bare = _circles(_drawn("fdc", {"dots": "plain", "antigen": False}, style="nature"))
    assert not [c for c in bare if f'fill="{red}"' in c[3]]
    assert G.part_at("fdc", "antigen") == (.6, .08)


def test_the_fuller_scenes_keep_the_pose_keys_and_hold_more():
    for scene in ("park", "home", "play"):
        plain = _drawn("vignette", {"scene": scene})
        rich = _drawn("vignette", {"scene": scene, "detail": "rich"})
        assert rich != plain
        assert _drawn("vignette", {"scene": scene, "detail": "full"}) == rich
    assert _drawn("vignette", {"scene": "household", "detail": "rich"}) == \
        _drawn("vignette", {"scene": "home", "detail": "rich"})
    # a scene with no fuller drawing is the plain one
    assert _drawn("vignette", {"scene": "street", "detail": "rich"}) == _drawn("vignette", {"scene": "street"})
    # the figures' colour, the ground and the accent are those the pose names; a few tones of the one colour
    home = _drawn("vignette", {"scene": "home", "detail": "rich", "color": "#3E4095", "ground": "#DDE4F6",
                               "accent": "#F0705A"})
    fills = set(re.findall(r'(?:fill|stroke)="(#[0-9A-Fa-f]{6})"', home))
    assert {"#3E4095", "#DDE4F6", "#F0705A"} <= fills and len(fills) <= 12
    # "people" and "backdrop" work as before
    two = _drawn("vignette", {"scene": "home", "detail": "rich"})
    three = _drawn("vignette", {"scene": "home", "detail": "rich", "people": 3})
    assert len(three) > len(two)
    play = {"scene": "play", "detail": "rich", "ground": "#DDE4F6", "color": "#3E4095"}
    assert _drawn("vignette", play).count("<path") == _drawn("vignette", {**play, "backdrop": False}).count("<path") + 1
    park = _drawn("vignette", {"scene": "park", "detail": "rich", "accent": "#F0705A"})
    assert park.count("#F0705A") >= 2                              # the balloon and the dog


TISSUE = {"kind": "abstract", "style": "science", "arrangement": "grid", "headline": "A barrier under load",
          "legend": False, "rows": [{"label": "Young"}, {"label": "Old"}],
          "columns": [
              {"title": "At rest", "items": [
                  {"id": "y0", "glyph": "epithelium_section", "label": "", "pose": {"cells": 6, "style": "columnar"}},
                  {"id": "o0", "glyph": "epithelium_section", "label": "",
                   "pose": {"cells": 6, "style": "columnar", "senescent": 1},
                   "callouts": [{"part": "senescent", "label": "Senescent cell"}]}]},
              {"title": "Challenged", "items": [
                  {"id": "y1", "glyph": "epithelium_section", "label": "",
                   "pose": {"cells": 6, "style": "columnar", "invaders": 3, "signals": 5},
                   "callouts": [{"part": "pamps", "label": "Microbe"}]},
                  {"id": "o1", "glyph": "epithelium_section", "label": "",
                   "pose": {"cells": 6, "style": "columnar", "senescent": 1, "invaders": 3, "signals": 14},
                   "callouts": [{"part": "signals", "label": "Signals"}]}]}]}

STAGES = {"kind": "abstract", "arrangement": "bands", "panels": [
    {"title": "From ball to blastocyst", "items": [
        {"glyph": "morula", "label": "Morula", "pose": {"zona": "faint", "irregular": True}},
        {"glyph": "early_blastocyst", "label": "Early", "pose": {"zona": "faint", "irregular": True}},
        {"glyph": "late_blastocyst", "label": "Expanded", "color": "#2A8AC9",
         "pose": {"layer": "patchy", "tall": 1.12, "zona": "faint", "irregular": True}},
        {"glyph": "fdc", "label": "Stromal cell", "pose": {"dots": "plain", "uneven": True}}]},
    {"title": "A model learns the reporter", "items": [
        {"glyph": "neural_net", "label": "untrained", "pose": {"trained": False}},
        {"glyph": "neural_net", "label": "trained", "pose": {"trained": True, "layers": [3, 3, 1]}},
        {"glyph": "scatter_pair", "label": "Compare", "pose": {"points": 7}}]},
    {"title": "Where the animals were kept", "items": [
        {"glyph": "vignette", "label": "", "size": 2, "pose": {"scene": "home", "detail": "rich"}},
        {"glyph": "vignette", "label": "", "size": 2, "pose": {"scene": "park", "detail": "rich", "color": "#3E4095"}},
        {"glyph": "vignette", "label": "", "size": 1.5,
         "pose": {"scene": "play", "detail": "rich", "backdrop": False}}]}]}


def test_the_new_poses_sit_in_figures_at_every_scale_and_a_saved_spec_is_read_again():
    for spec in (TISSUE, STAGES):
        for style in ("science", "cell", "nature", "line", "dark"):
            r = render(spec, style)
            assert not r["problems"], (spec["kind"], style, r["problems"])
            assert render(r["spec"], style)["spec"] == r["spec"]
        for preset in ("single", "double"):
            for scale in (.8, 1.0, 1.3, 1.6):
                r = render({**spec, "size": {"preset": preset, "scale": scale}}, "science")
                assert not r["problems"], (spec["kind"], preset, scale, r["problems"])
    r = render(TISSUE, "science")
    assert r["svg"].count("sc-glyph-epithelium_section") == 4
    items = [it for c in r["spec"]["panels"] for it in c["items"]]
    assert all(it["pose"].get("style") == "columnar" for it in items)
    assert items[1]["callouts"][0]["at"] == [.57, .65]
    assert items[2]["callouts"][0]["at"][0] > .6                  # the innermost rod, where this manner draws it
    r = render(STAGES, "nature")
    poses = [it.get("pose") for p_ in r["spec"]["panels"] for it in p_["items"]]
    assert {"layer": "patchy", "tall": 1.12, "zona": "faint", "irregular": True} in poses
    assert {"trained": False} in poses and {"dots": "plain", "uneven": True} in poses
    assert {"scene": "home", "detail": "rich"} in poses
