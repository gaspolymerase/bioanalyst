"""Second manners of the living elements: rods and plain discs, thin-layered blastocysts, a soft palette for the
post-implantation stages, named receptors on cells, animals turned round, subunits of their own shapes."""

import re
import xml.etree.ElementTree as ET

from benchanalyst.schematics import glyphs as G
from benchanalyst.schematics import render
from benchanalyst.schematics import styles as S
from benchanalyst.schematics.svg import Doc

STYLES = ("nature", "cell", "science", "line", "dark", "soft3d")


def _drawn(name, sk="nature", k_=2.0, **pose):
    doc = Doc(S.get(sk), 240, 240)
    g = G.GLYPHS[name]
    body = G.draw(doc, name, 120, 120, g.w * k_, g.h * k_, params=pose or None)
    return body + "<defs>" + "".join(doc.defs.values()) + "</defs>"


RECEPTORS = [{"name": "KIT", "color": "#3A8FD0", "angle": 40, "shape": "y"},
             {"name": "CXCR4", "color": "#D8433B", "angle": -140, "shape": "coil", "drug": True},
             {"name": "ITGA4", "color": "#F0A030", "angle": "top right", "shape": "rod"}]

POSES = {
    "actin": [{"style": "rod"}],
    "nucleus": [{"plain": True}],
    "aster": [{"curved": True}],
    "actin_network": [{"dense": True}],
    "late_blastocyst": [{"layer": "thin"}, {"zona": "shaded"}, {"layer": "thin", "zona": "shaded", "irregular": True},
                        {"layer": "thin", "epi": "#FFDB0F", "pre": "#EC008C"}],
    "blastocyst": [{"layer": "thin"}, {"zona": "shaded"}, {"layer": "thin", "zona": False}],
    "morula": [{"zona": "shaded"}, {"zona": "shaded", "irregular": True}],
    "two_cell": [{"zona": "shaded"}],
    "egg_cylinder": [{"palette": "soft"}],
    "gastrula": [{"palette": "soft"}],
    "headfold_embryo": [{"palette": "soft"}, {"palette": "soft", "colors": ["#E8A0B0", "#7FB0E0"]}],
    "scfv": [{"pair": True}, {"pair": True, "fill": False}, {"pair": True, "stalk": False}],
    "gpcr": [{"view": "bundle", "heads": "pale"}, {"view": "bundle", "binder": {"color": "#6D6E71", "label": "Nb"}},
             {"view": "bundle", "loop": "left", "heads": "pale", "binder": True}],
    "coronavirus": [{"shaded": True, "detail": True}, {"shaded": True, "detail": True, "empty": True},
                    {"shaded": True, "proteins": "S,M"}],
    "b_cell": [{"receptors": RECEPTORS}, {"receptors": ["BCR"]}],
    "t_cell": [{"receptors": RECEPTORS[:1]}],
    "round_cell": [{"receptors": RECEPTORS}, {"receptors": RECEPTORS, "receptor_labels": True}],
    "disc": [{"receptors": RECEPTORS[:2]}],
    "fdc": [{"uneven": True}, {"uneven": True, "arms": 4}],
    "mouse": [{"facing": "left"}, {"back": "dark"}, {"facing": "left", "back": "dark", "organ": "lung",
                                                       "cutaway": True}],
    "rat": [{"facing": "left"}, {"back": "dark"}],
    "protein_lobed": [{"shape": "crescent"}, {"shape": "bean"}, {"shape": "wedge"}, {"shape": "blob"},
                      {"shape": "trefoil"}, {"glow": "#8CC4E8"}, {"shape": "bean", "cut": True}],
    "epithelium_section": [{"invaders": 1}, {"invaders": 5, "senescent": 1}],
    "mosquito": [{"simple": True}],
    "fly": [{"simple": True}],
}


def test_every_new_pose_is_valid_svg_in_every_style_and_a_drawing_of_its_own():
    for name, poses in POSES.items():
        seen = {_drawn(name)}
        for pose in poses:
            for style in STYLES:
                svg = _drawn(name, style, **pose)
                ET.fromstring(f'<svg xmlns="http://www.w3.org/2000/svg">{svg}</svg>')
                assert not re.search(r"\b[mlcqz]-?\d", svg.split("<defs")[0]) and "nan" not in svg, (name, pose)
            one = _drawn(name, **pose)
            assert one not in seen, (name, pose)
            seen.add(one)


def test_a_rod_and_a_plain_nucleus_are_one_shape_each():
    rod = _drawn("actin", style="rod")
    assert rod.count("<path") == 1 and "<circle" not in rod
    plain = _drawn("nucleus", plain=True)
    assert plain.count("<ellipse") == 1
    # the full nucleus (redrawn with its envelope band, chromatin, pores and nucleolus) is many shapes, the plain
    # one still one
    full = _drawn("nucleus")
    assert full.count("<path") >= 2 and full.count("<ellipse") > 3
    assert _drawn("aster", curved=True).count(" Q") >= 6           # its rays bend


def test_a_dense_mesh_stays_inside_the_oval_of_its_box():
    g = G.GLYPHS["actin_network"]
    doc = Doc(S.get("nature"), 400, 400)
    w, h = g.w * 4, g.h * 4
    svg = G.draw(doc, "actin_network", 200, 200, w, h, params={"dense": True})
    pts = [(float(a), float(b)) for a, b in re.findall(r"(-?\d+\.?\d*),(-?\d+\.?\d*)", svg.split('d="')[1])]
    assert len(pts) > 200
    assert all(((x - 200) / (w / 2)) ** 2 + ((y - 200) / (h / 2)) ** 2 <= 1.02 for x, y in pts)


def test_the_thin_outer_layer_is_one_band_not_a_ring_of_cells():
    ring = _drawn("late_blastocyst")
    thin = _drawn("late_blastocyst", layer="thin")
    assert ring.count("<ellipse") >= 18 and thin.count("<ellipse") == 0
    shaded = _drawn("late_blastocyst", layer="thin", zona="shaded")
    assert "g-zona-" in shaded and "radialGradient" in shaded
    assert "g-zona-" in _drawn("eight_cell", zona="shaded") and "g-zona-" not in _drawn("eight_cell")
    assert "radialGradient" not in _drawn("late_blastocyst", "line", layer="thin", zona="shaded").split("<defs>")[1]


def test_the_soft_palette_gives_pink_blue_and_a_green_outline():
    for name in ("egg_cylinder", "gastrula", "headfold_embryo"):
        svg = _drawn(name, "cell", palette="soft")
        for hexa in ("#F29CA8", "#8DBDE6", "#3FA650"):
            assert hexa in svg, (name, hexa)
        assert _drawn(name, "line", palette="soft") == _drawn(name, "line")       # outlines keep their drawing
    own = _drawn("egg_cylinder", palette="soft", colors=["#FF0000", "#0000FF", "#00AA00"])
    assert "#FF0000" in own and "#00AA00" in own


def test_named_receptors_stand_at_their_angles_and_part_at_finds_them():
    pose = {"receptors": RECEPTORS}
    for name in ("b_cell", "t_cell", "round_cell", "disc"):
        fx, fy = G.part_at(name, "KIT", pose)
        assert abs(fx - (.5 + .455 * 0.7660)) < .005 and abs(fy - (.5 + .455 * 0.6428)) < .005     # 40 degrees
        assert G.part_at(name, "kit", pose) == (fx, fy)
        assert G.part_at(name, "CXCR4", pose)[0] < .5 and G.part_at(name, "ITGA4", pose)[1] < .5
        assert G.part_at(name, "KIT") is None and G.part_at(name, "NOPE", pose) is None
        svg = _drawn(name, **pose)
        assert "#3A8FD0" in svg and "#D8433B" in svg and "#F0A030" in svg
    # two cells side by side: a receptor at 0 on the left one and at 180 on the right one meet on the line between
    a = G.part_at("b_cell", "x", {"receptors": [{"name": "x", "angle": 0}]})
    b = G.part_at("t_cell", "x", {"receptors": [{"name": "x", "angle": 180}]})
    assert a[1] == b[1] == .5 and abs(a[0] + b[0] - 1) < 1e-6
    assert _drawn("round_cell", receptors=RECEPTORS, receptor_labels=True).count("<text") == 3
    assert _drawn("b_cell", receptors=6) != _drawn("b_cell", receptors=RECEPTORS)      # a count still works
    # the same receptors written as strings, or as a dict by name (the forms a spec's pose keeps)
    words = ["KIT, #3A8FD0, 40, y", "CXCR4, #D8433B, -140, coil, drug", "ITGA4, #F0A030, top right, rod"]
    named = {"KIT": "#3A8FD0, 40, y", "CXCR4": "#D8433B, -140, coil, drug", "ITGA4": "#F0A030, top right, rod"}
    assert _drawn("round_cell", receptors=words) == _drawn("round_cell", receptors=RECEPTORS)
    assert _drawn("round_cell", receptors=named) == _drawn("round_cell", receptors=RECEPTORS)
    assert G.part_at("round_cell", "KIT", {"receptors": words}) == G.part_at("round_cell", "KIT", pose)


def test_parts_a_pose_adds_are_found_and_the_old_ones_kept():
    assert G.part_at("gpcr", "binder") and G.part_at("gpcr", "pocket")
    assert G.part_at("gpcr", "loop tip", {"loop": "close"}) != G.part_at("gpcr", "loop tip")
    left = [G.part_at("coronavirus", k)[0] for k in ("s left", "m left", "e left", "n left")]
    right = [G.part_at("coronavirus", k)[0] for k in ("s right", "m right", "e right", "n right")]
    assert max(left) < .5 < min(right)
    assert G.part_at("coronavirus", "spike") and G.part_at("coronavirus", "rna")
    assert G.part_at("epithelium_section", "invader") and G.part_at("epithelium_section", "senescent")
    assert G.part_at("epithelium_section", "signals")
    assert G.part_at("epithelium_section", "invader", {"cells": 4}) != G.part_at("epithelium_section", "invader")
    head = G.part_at("mouse", "head")
    assert G.part_at("mouse", "head", {"facing": "left"}) == (round(1 - head[0], 3), head[1])
    assert G.part_at("rat", "tail", {"facing": "left"})[0] > .5 > G.part_at("rat", "tail")[0]
    assert G.part_at("bone_cut", "marrow")                              # the lab parts are still there


def test_an_animal_facing_left_is_the_mirror_image():
    def xs(svg):
        return [float(v) for v in re.findall(r'cx="(-?\d+\.?\d*)"', svg)]
    right, left = xs(_drawn("mouse")), xs(_drawn("mouse", facing="left"))
    assert len(right) == len(left) and all(abs(a + b - 240) < .11 for a, b in zip(right, left))
    assert _drawn("rat", back="dark").count("<path") == _drawn("rat").count("<path") + 1


def test_the_bundle_draws_its_own_pale_bilayer_and_a_binder_with_its_name():
    plain = _drawn("gpcr", view="bundle")
    pale = _drawn("gpcr", view="bundle", heads="pale")
    assert pale.count("<circle") == plain.count("<circle") + 8           # two lipids each side, two leaflets
    heads = re.findall(r"<circle[^>]*/>", pale)[:8]
    assert all("stroke" not in c for c in heads)
    named = _drawn("gpcr", view="bundle", binder={"color": "#6D6E71", "label": "Nb6 or\nG_{s} peptide"})
    assert named.count("<text") == 2 and "baseline-shift" in named and "#6D6E71" in named
    assert _drawn("gpcr", heads="pale") == _drawn("gpcr")                # (the row view has no bilayer of its own)


def test_a_shaded_detailed_particle_has_flat_shapes_and_no_ink_lines():
    svg = _drawn("coronavirus", "science", shaded=True, detail=True)
    assert f'fill="{_pale_ball("science")}"' in svg and "Gradient" not in svg
    for hexa in ("#D9B36C", "#B49AD6"):
        assert re.search(rf'<path d="[^"]*" fill="{hexa}"/>', svg), hexa
    assert svg.count('rx="') == 5                                        # five N lumps
    assert _drawn("coronavirus", "science", shaded=True, detail=True, empty=True).count('rx="') == 3
    assert _drawn("coronavirus", shaded=True) != svg


def test_subunits_have_shapes_of_their_own_and_a_glow_is_a_halo_behind():
    shapes = {_drawn("protein_lobed", shape=s_) for s_ in ("crescent", "bean", "wedge", "blob", "trefoil")}
    assert len(shapes) == 5
    assert all(s_.split("<defs>")[0].count("<path") <= 2 for s_ in shapes)
    glow = _drawn("protein_lobed", "science", shape="wedge", glow="#8CC4E8")
    assert glow.index("sc-glow") < glow.index("<path") and 'stop-opacity="0"' in glow
    assert "sc-glow" not in _drawn("protein_lobed", "line", glow=True)


def test_invaders_are_counted_and_insects_are_silhouettes_when_small():
    def rods(n):
        return _drawn("epithelium_section", invaders=n).count('fill="#F28A2E"')
    assert rods(1) == 2 and rods(3) == 4 and rods(6) == 7                # (one more arrives from outside)
    assert _drawn("epithelium_section", infected=True) == _drawn("epithelium_section", invaders=3)
    for name in ("mosquito", "fly"):
        small, large = _drawn(name, k_=.3), _drawn(name, k_=2)
        assert small.count("<") < large.count("<") * .7, name
        # drawn large an insect now also takes its detailed version (veins, bristles, bands), so the full drawing
        # forced at a small size is compared with the large one drawn without that detail
        assert _drawn(name, k_=.3, simple=False).count("<") == _drawn(name, k_=2, detail="plain").count("<")
        assert _drawn(name, simple=True).count("<") == small.count("<")


def test_the_new_poses_draw_in_figures_and_a_saved_spec_reads_the_same():
    stages = {"kind": "abstract", "arrangement": "timeline", "panels": [
        {"id": "a", "title": "E4.5", "items": [{"glyph": "late_blastocyst", "label": "Blastocyst",
                                                "pose": {"layer": "thin", "zona": "shaded"}}]},
        {"id": "b", "title": "E6.5", "items": [{"glyph": "egg_cylinder", "label": "Egg cylinder",
                                                "pose": {"palette": "soft"}}]},
        {"id": "c", "title": "E7.5", "items": [{"glyph": "gastrula", "label": "Gastrula",
                                                "pose": {"palette": "soft"}}]}]}
    cells = {"kind": "abstract", "arrangement": "flow", "panels": [
        {"title": "Resting", "items": [{"glyph": "round_cell", "label": "Stem cell",
                                        "pose": {"receptors": ["KIT, #3A8FD0, 40, y", "CXCR4, #D8433B, -140, coil"],
                                                 "receptor_labels": True}}]},
        {"title": "Infected", "items": [{"glyph": "coronavirus", "label": "", "pose": {"shaded": True, "detail": True},
                                         "callouts": {"s right": "S", "m left": "M", "e right": "E", "n left": "N"}}]},
        {"title": "Model", "items": [{"glyph": "mouse", "label": "Mouse", "pose": {"facing": "left", "back": "dark"}},
                                     {"glyph": "protein_lobed", "label": "Wnt", "pose": {"shape": "crescent",
                                                                                         "glow": True}}]}]}
    for sp in (stages, cells):
        for style in ("nature", "cell", "science", "line"):
            for scale in (.8, 1.0, 1.6):
                r = render(dict(sp, size={"preset": "double", "scale": scale}), style)
                assert not r["problems"], (style, scale, r["problems"])
                ET.fromstring(r["svg"])
        r = render(sp, "nature")
        assert render(r["spec"], "nature")["spec"] == r["spec"]
    r = render(cells, "science")
    assert "#3A8FD0" in r["svg"] and ">KIT<" in r["svg"] and ">CXCR4<" in r["svg"]      # the receptors are drawn
    assert "sc-glow" in r["svg"] and "#3FA650" in render(stages, "cell")["svg"]
    assert 'data-glyph="coronavirus"' in r["svg"] and f'fill="{_pale_ball("science")}"' in r["svg"]
    sides = re.findall(r'class="sc-[^"]*callout[^"]*"', r["svg"])
    assert len(sides) >= 4


def _pale_ball(style):
    """The flat pale fill of a soft virion's ball (it was a radial gradient, g-virion-; the pool draws no
    gradients of its own, so the ball is one pale tone, or the style's cel band)."""
    st = S.get(style)
    return S.mix(S.mix(st.ink, st.bg, .62), st.bg, .9)
