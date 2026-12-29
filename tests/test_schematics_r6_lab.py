"""Schematics: lab ware, read-outs and nucleic-acid drawings in the manner of workflow figures (a cut piece of
bone, a sorter from the side, a tilted plate, a gel with a ladder, a long column, flat bag and syringe, an open
RNA fold, a hooked duplex, shaped hairpins on a mobile element, a confluent image tile, a drug bundle, the
polymerase as an oval, a bolt, a pool box, the helix as a ribbon)."""

import json
import re
import xml.etree.ElementTree as ET

from benchanalyst.schematics import glyphs as G
from benchanalyst.schematics import styles as S
from benchanalyst.schematics.render import render
from benchanalyst.schematics.svg import Doc

STYLES = ("nature", "cell", "science", "line", "dark", "soft3d", "conjecture")


def _drawn(name, sk="nature", color=None, k=2.0, /, **pose):
    doc = Doc(S.get(sk), 400, 400)
    g = G.GLYPHS[name]
    return G.draw(doc, name, 200, 200, g.w * k, g.h * k, color=color, params=pose) + "".join(doc.defs.values())


POSES = {
    "bone_cut": [{"view": "shaft"}, {"view": "shaft", "needle": True}, {"view": "shaft", "marrow": "#E8A33A"}],
    "bone_shaft": [{}, {"needle": True}],
    "sorter": [{"view": "side"}, {"view": "side", "colors": ["#3D9BE0", "#3DAA4A"]}],
    "sorter_side": [{}, {"colors": ["orange", "purple"]}],
    "plate_3d": [{"tilt": True}, {"colors": ["blue", "green", "red"]}, {"tilt": True, "colors": ["blue", "red"]}],
    "well_plate": [{"tilt": True}, {"tilt": True, "colors": ["blue", "green"]}],
    "plate_tilted": [{}, {"colors": ["#5B9BD5"]}],
    "dna": [{"upright": True}, {"style": "ribbon"}, {"style": "ribbon", "turns": 5}, {"turns": 4},
            {"style": "ribbon", "wavy": False}, {"style": "ribbon", "upright": True}],
    "dna_upright": [{}, {"turns": 3}], "dna_ribbon": [{}, {"turns": 2}],
    "reads": [{"helix": True}, {"helix": "#2E86D4"}, {"thin": True}],
    "helix_reads": [{}, {"helix": "purple"}],
    "gel": [{"ladder": True}, {"ladder": True, "bands": [.2, .7]}, {"bands": [[.3], [.3, .6]]},
            {"ladder": False, "bands": [.5]}],
    "column": [{"tall": True}, {"tall": True, "tip": "#C0392B"}, {"tip": "#C0392B"}, {"tall": True, "band": "green"}],
    "column_tall": [{}, {"cap": "#C0392B", "resin": "pink"}],
    "infusion_bag": [{"style": "flat"}, {"style": "flat", "liquid": "#E9D5A8"}],
    "syringe": [{"style": "flat"}, {"tilt": True}, {"tilt": True, "liquid": "#9BD3E0"}],
    "syringe_tilted": [{}, {"liquid": "#9BD3E0"}],
    "rna_fold": [{"open": True}, {"open": True, "arms": 2}, {"open": True, "arms": 4}, {"open": True, "lead": False}],
    "rna_duplex": [{"style": "hook"}, {"style": "hook", "guide": "#3F5BD6"}, {"style": "hook", "lead": False}],
    "te_duplex": [{"site": "TTGAT"}],
    "te_fork": [{"primers": True}, {"hairpins": "kinked"}, {"primers": True, "cuts": True, "lower_copy": True},
                {"site": "TTGAT", "primers": True}],
    "te_excised": [{"site": "TTGAT"}, {"primers": True}, {"site": "TTGAT", "primers": True, "cuts": True},
                   {"site": "TTGAT", "lower_copy": True, "hairpins": "kinked"}],
    "micrograph": [{"style": "confluent"}, {"style": "confluent", "colors": ["red", "green", "green"]},
                   {"style": "confluent", "label": "GFP"}, {"label": "GFP", "labels_side": "left"},
                   {"style": "confluent", "label": "GFP", "labels_side": "left", "bar": False}],
    "micrograph_pair": [{"style": "confluent"}, {"labels": ["mock", "treated"], "labels_side": "left"},
                        {"style": "confluent", "labels": ["mock", "treated"], "labels_side": "left"}],
    "drug_bundle": [{}, {"count": 4}, {"count": 8}, {"colors": ["#3F5BD6", "#E8C547"]}],
    "rnap": [{"style": "oval"}, {"style": "oval", "transcript": False}, {"style": "oval", "label": "Pol II"},
             {"ub": 3}, {"ub": 5, "label": "Pol II"}, {"broken": True}, {"broken": True, "ub": 1}],
    "uv_bolt": [{}], "pool_box": [{}, {"count": 2}, {"count": 12}, {"count": 1}],
}


def test_every_new_lab_drawing_is_sound_in_every_style_and_each_pose_is_its_own():
    for name, poses in POSES.items():
        assert G.find(name) is not None and G.find(name).name == name, name
        seen = {_drawn(name)} if {} not in poses else set()
        for pose in poses:
            for style in STYLES:
                for colour in (None, "#7A3E9D"):
                    svg = _drawn(name, style, colour, **pose)
                    ET.fromstring(f'<svg xmlns="http://www.w3.org/2000/svg">{svg}</svg>')
                    assert not re.search(r'\bd="[^"]*[mlcqsthvz]', svg), (name, pose, style)    # absolute paths
                    assert "nan" not in svg and "inf" not in svg.replace("infusion", ""), (name, pose, style)
            one = _drawn(name, **pose)
            assert one not in seen, (name, pose)
            seen.add(one)
            assert one == _drawn(name, **pose), (name, pose)          # a fixed drawing, the same every time


def test_bad_pose_values_change_nothing_and_break_nothing():
    bad = {"view": 7, "tilt": "no", "colors": 4, "bands": "two", "ladder": None, "tall": 0, "tip": 3, "style": 9,
           "upright": "false", "turns": "many", "open": False, "arms": "three", "primers": 0, "hairpins": 2,
           "labels_side": 5, "count": "lots", "ub": "x", "broken": "", "transcript": None, "helix": False,
           "thin": 0, "needle": "off"}
    for name in POSES:
        for style in ("nature", "line"):
            svg = _drawn(name, style, **bad)
            ET.fromstring(f'<svg xmlns="http://www.w3.org/2000/svg">{svg}</svg>')
    # where none of the new keys is asked for, these are drawn as they always were
    for name in ("bone_cut", "sorter", "plate_3d", "well_plate", "dna", "reads", "column", "infusion_bag", "syringe",
                 "rna_fold", "rna_duplex", "te_fork", "te_excised", "micrograph", "micrograph_pair", "rnap"):
        assert _drawn(name) == _drawn(name, flavour="none"), name
        assert _drawn(name) == _drawn(name, tilt=False, tall=False, upright=False, open=False, primers=False), name
    assert _drawn("gel", ladder=False, bands="x") != _drawn("gel")       # asked for by key: the plain slab manner


def _count(svg, tag):
    return len(re.findall(f"<{tag}\\b", svg))


def test_what_the_poses_draw():
    # a gel: seven thin ladder bands and one heavy band for each height asked for
    gel = _drawn("gel", ladder=True, bands=[.3, .52])
    assert _count(gel, "rect") == 1 + 7 + 2
    assert _count(_drawn("gel", ladder=False, bands=[[.3], [.3, .6], [.6]]), "rect") == 1 + 4
    # a pool box holds as many polymerases as it is asked to, between 1 and 12
    for n, want in ((2, 2), (10, 10), (40, 12), (0, 1)):
        assert _count(_drawn("pool_box", count=n), "ellipse") == want, n
    # the polymerase: its name inside, a chain of as many ubiquitins as asked, cracks when broken
    pol = _drawn("rnap", style="oval", label="Pol II", ub=3)
    assert ">Pol II<" in pol and _count(pol, "circle") == 3 and _count(pol, "ellipse") == 1
    assert ">Pol II<" not in _drawn("rnap", broken=True, label="Pol II")
    assert 'stroke-linejoin="miter"' in _drawn("rnap", broken=True)
    # a sorter from the side keeps its two populations' colours; a tilted plate is turned, with wells in blocks
    side = _drawn("sorter", view="side", colors=["#3D9BE0", "#3DAA4A"])
    assert side.count("#3D9BE0") == 8 and side.count("#3DAA4A") == 8
    plate = _drawn("plate_3d", tilt=True, colors=["#5B9BD5", "#3DAA4A", "#F0908A"])
    assert 'transform="rotate(-10' in plate and _count(plate, "ellipse") == 60
    assert all(plate.count(f'fill="{c}"') >= 12 for c in ("#5B9BD5", "#3DAA4A", "#F0908A"))
    # the helix standing is the lying one turned; the ribbon has rungs and outlined strands
    assert 'transform="rotate(-90' in _drawn("dna", upright=True)
    assert _count(_drawn("dna", style="ribbon"), "path") > 30
    assert "#E0393E" in _drawn("reads", helix="#E0393E") and 'rotate(-90' in _drawn("helix_reads")
    # the open fold is one line with no rungs; the hooked duplex is two strands and a lead
    assert _count(_drawn("rna_fold", open=True), "path") == 2
    assert _count(_drawn("rna_fold", open=True, lead=False), "path") == 1
    assert _count(_drawn("rna_duplex", style="hook"), "path") == 3
    # a mobile element: the site's name stays left of the loop, primers add two short arrows
    ex = _drawn("te_excised", "nature", None, 4, site="TTGAT")
    x = float(re.search(r'<text x="([\d.]+)"', ex).group(1))
    size = float(re.search(r'font-size="([\d.]+)"', ex).group(1))
    g = G.GLYPHS["te_excised"]
    left = 200 - g.w * 4 / 2
    loop_left = left + 79 / 200 * g.w * 4
    assert x + 5 * size * .62 / 2 < loop_left, (x, size, loop_left)
    assert ">TTGAT<" in ex and _drawn("te_fork", primers=True) != _drawn("te_fork", hairpins="kinked")
    long_name = _drawn("te_excised", site="TTGATCCAGGTA")
    assert float(re.search(r'font-size="([\d.]+)"', long_name).group(1)) < size
    # the line style writes each attribute once (a duplicate fill made the whole figure unreadable)
    ET.fromstring(f'<svg xmlns="http://www.w3.org/2000/svg">{_drawn("te_duplex", "line", site="TTGAT")}</svg>')


def test_a_confluent_tile_is_dense_and_words_may_stand_outside_at_the_left():
    sparse = _drawn("micrograph_pair", labels=["mock", "treated"])
    lawn = _drawn("micrograph_pair", style="confluent", labels=["mock", "treated"], labels_side="left")
    assert _count(lawn, "circle") > 3 * _count(sparse, "circle")
    assert lawn.count("<clipPath") == 2 and lawn.count("rotate(-90") == 2 and ">treated<" in lawn
    # uneven brightness: many different opacities, and the cells stay inside the element's box
    assert len(set(re.findall(r'fill-opacity="([\d.]+)"', lawn))) > 20
    g = G.GLYPHS["micrograph_pair"]
    xs = [float(v) for v in re.findall(r'<rect x="([\d.]+)"', lawn)]
    assert min(xs) >= 200 - g.w and max(xs) <= 200 + g.w
    # a word inside the tile where no side is asked for
    inside = _drawn("micrograph", style="confluent", label="GFP")
    assert ">GFP<" in inside and "rotate(-90" not in inside
    assert _drawn("micrograph", "line", style="confluent").count("<circle") == 49


def test_parts_of_the_new_elements_can_be_pointed_at():
    for name, part in (("bone_shaft", "marrow"), ("sorter_side", "nozzle"), ("gel", "ladder"), ("column_tall", "tip"),
                       ("infusion_bag", "drip chamber"), ("drug_bundle", "band"), ("rnap", "ubiquitin"),
                       ("pool_box", "polymerase"), ("helix_reads", "reads"), ("te_excised", "loop")):
        at = G.part_at(name, part)
        assert at and 0 <= at[0] <= 1 and 0 <= at[1] <= 1, (name, part)


FLOW = {"kind": "experiment", "size": {"preset": "double"}, "headings": "bar",
        "sources": [{"label": "Marrow", "detail": "(n = 12)", "glyph": "bone_shaft", "pose": {"needle": True}},
                    {"label": "Blood", "detail": "(n = 30)", "glyph": "blood_cells"}],
        "steps": [{"label": "Flow sorting", "glyph": "sorter_side", "outputs": ["Stem cells", "B cells"]},
                  {"label": "Clonal expansion", "glyph": "plate_tilted"},
                  {"label": "Treat with many drugs", "glyph": "drug_bundle"},
                  {"label": "Purify", "glyph": "column", "pose": {"tall": True, "tip": "#C0392B"}},
                  {"label": "Gel", "glyph": "gel", "pose": {"ladder": True, "bands": [0.3, 0.52]}},
                  {"label": "Sequencing", "glyph": "helix_reads"}],
        "readouts": [{"label": "Stain and image", "glyph": "micrograph_pair",
                      "pose": {"style": "confluent", "labels": ["mock", "treated"], "labels_side": "left"}}]}


def test_the_new_elements_in_figures_and_a_saved_spec_reads_as_itself():
    for style in ("nature", "science", "cell"):
        r = render(FLOW, style)
        assert not r["problems"], (style, r["problems"])
        for name in ("bone_shaft", "sorter_side", "plate_tilted", "drug_bundle", "column", "gel", "helix_reads",
                     "micrograph_pair"):
            assert f'data-glyph="{name}"' in r["svg"], (style, name)
        assert ">treated<" in r["svg"]
    r = render(FLOW, "nature")
    again = render(json.loads(json.dumps(r["spec"])), "nature")
    assert again["spec"] == r["spec"]
    for preset in ("single", "double"):
        for scale in (.8, 1.0, 1.3, 1.6):
            rr = render(dict(FLOW, size={"preset": preset, "scale": scale}), "nature")
            assert not rr["problems"], (preset, scale, rr["problems"])
    cycle = {"kind": "concept", "arrangement": "cycle", "size": {"preset": "single"},
             "stages": [{"id": "a", "title": "At rest", "glyph": "te_duplex", "pose": {"site": "TTGAT"}},
                        {"id": "b", "title": "Folded", "glyph": "te_fork", "pose": {"primers": True, "cuts": True}},
                        {"id": "c", "title": "Cut out", "glyph": "te_excised",
                         "pose": {"site": "TTGAT", "primers": True, "lower_copy": True}}],
             "links": [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}, {"from": "c", "to": "a"}]}
    ga = {"kind": "abstract", "style": "cell", "arrangement": "flow",
          "panels": [{"title": "Clock reporter", "items": [
              {"label": "Pool", "glyph": "pool_box", "pose": {"count": 10}},
              {"label": "Polymerase", "glyph": "rnap", "pose": {"style": "oval", "label": "Pol II", "ub": 3}},
              {"label": "UV", "glyph": "uv_bolt"},
              {"label": "Broken", "glyph": "rnap", "pose": {"broken": True}}]}, {"title": "Nucleic acids", "items": [
              {"label": "Genome", "glyph": "dna", "pose": {"style": "ribbon"}},
              {"label": "Guide", "glyph": "rna_duplex", "pose": {"style": "hook"}},
              {"label": "Fold", "glyph": "rna_fold", "pose": {"open": True, "arms": 3}}]}]}
    for spec in (cycle, ga):
        for style in ("nature", "cell", "science"):
            r = render(spec, style)
            assert not r["problems"], (spec["kind"], style, r["problems"])
            assert render(json.loads(json.dumps(r["spec"])), style)["spec"] == r["spec"]
        for scale in (.8, 1.3, 1.6):
            assert not render(dict(spec, size={"preset": "single", "scale": scale}))["problems"], scale
    assert ">Pol II<" in render(ga)["svg"] and ">TTGAT<" in render(cycle)["svg"]
