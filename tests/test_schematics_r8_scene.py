"""Schematics, round 8: scenes, grids, bands, flows and headlines of a graphical abstract. A grid drawing that
fills its cell and is clipped by it, on a graded wash, under graded heads and an underlined title; words set in
clear ground beside the parts they name; names that never break inside a word; a caption that lengthens its own
arrow; a complex whose parts have outlines of their own and a name in several colours; a long flat member across
a divide; a drawing and italics in a headline chain; a square panel under a heavy rule; division marks kept
apart; a bar that reads at the end of an inhibiting arrow; like scenes drawn alike with or without a caption."""

import copy
import re

from benchanalyst.schematics import render
from benchanalyst.schematics.layouts import abstract as A

STYLES = ("cell", "nature", "science")


def _tag(svg, eid):
    m = re.search(rf'<\w+ [^>]*\bid="{re.escape(eid)}"[^>]*>', svg)
    assert m, eid
    return m.group(0)


def _again(spec, style="cell"):
    r = render(spec, style)
    assert not r["problems"], r["problems"]
    assert render(r["spec"], style)["spec"] == r["spec"]          # a saved spec reads as itself
    return r


def _cell(i, **more):
    return dict({"id": i, "glyph": "epithelium_section", "label": "", "pose": {"cells": 5, "style": "columnar"},
                 "meter": .3, "scale": ["Low signal", "High signal"], "meter_style": "inset", "bleed": True}, **more)


GRID = {"kind": "abstract", "arrangement": "grid", "size": {"preset": "double"},
        "headline": "Wnt sets the lining's response", "headline_style": "underlined", "legend": False,
        "rows": [{"label": "Young", "color": "#FBE3CC"}, {"label": "Old", "color": "#F3CFCF"}],
        "columns": [{"title": "Resting", "items": [_cell("y0", crop={"left": .14}), _cell("o0", crop=.14)]},
                    {"title": "Wounded", "items": [
                        _cell("y1", pose={"cells": 5, "style": "columnar", "signals": 5, "invaders": 3,
                                          "infected": True}, callouts={"signals": "Wnt", "pamps": "Debris"}),
                        _cell("o1", meter=.9, meter_from=.3, fit="fill")]}],
        "wash": "left to right", "head_style": "gradient", "row_labels": "turned", "head_size": 1.2,
        "row_label_size": 1.2}


def test_a_grid_drawing_fills_its_cell_on_a_graded_wash():
    for style in STYLES:
        r = _again(GRID, style)
        sp, svg = r["spec"], r["svg"]
        assert sp["wash"] == "right" and sp["head_style"] == "graded" and sp["headline_style"] == "underline"
        assert sp["head_size"] == 1.2 and sp["row_size"] == 1.2
        its = [it for p in sp["panels"] for it in p["items"]]
        assert all(it["bleed"] is True for it in its) and its[0]["crop"] == {"left": .14}
        # each filling drawing is clipped by its own cell, and its box is what shows of it
        for it in its:
            assert f'<clipPath id="clip-{it["id"]}">' in svg and f'clip-path="url(#clip-{it["id"]})"' in svg
        assert svg.count('class="sc-bleed"') == 4
        box, col = r["boxes"]["y1"], r["boxes"][sp["panels"][1]["id"]]
        assert col["x"] - .1 <= box["x"] and box["x"] + box["w"] <= col["x"] + col["w"] + .1
        # the row colour graded in every cell, the heads graded, the title over a rule
        assert svg.count('class="sc-row-wash"') == 4 and 'id="wash-right-FBE3CC"' in svg
        assert svg.count('class="sc-head-bar"') == 2 and 'class="sc-headline-rule"' in svg
        assert 'font-weight="bold"' not in _tag(svg, "headline-text")
        # the words of named parts stand beside them, between the drawing's left and the gauge box
        gauge = r["boxes"]["y1-meter"]
        for cid in ("y1-part1", "y1-part2"):
            x = float(re.search(r' x="([-\d.]+)"', _tag(svg, "lbl-" + cid)).group(1))
            assert col["x"] < x < gauge["x"]
    flat = render(dict(GRID, wash=None, head_style="bar"), "science")
    assert "wash-right" not in flat["svg"] and flat["svg"].count('class="sc-row-wash"') == 2
    assert any("wash" in n for n in render(dict(GRID, wash="diagonal"), "science")["notes"])


def test_size_enlarges_a_filling_drawing_and_keeps_the_page():
    big = copy.deepcopy(GRID)
    for col in big["columns"]:
        for it in col["items"]:
            it["size"] = 1.5
    a, b = render(GRID, "science"), render(big, "science")
    assert not b["problems"] and abs(a["h_mm"] - b["h_mm"]) < .01
    nuclei = [len(re.findall("<ellipse", r_["svg"])) for r_ in (a, b)]
    assert nuclei[0] == nuclei[1]            # the same drawing, larger behind the same window
    assert b["boxes"]["y1"]["h"] <= a["boxes"]["y1"]["h"] + .1
    for preset in ("single", "double"):
        for scale in (.8, 1.0, 1.3, 1.6):
            r = render(dict(GRID, size={"preset": preset, "scale": scale}), "science")
            assert not r["problems"], (preset, scale, r["problems"])


BAND = {"kind": "abstract", "arrangement": "bands", "size": {"preset": "abstract"}, "band_style": "wash",
        "compact": True, "panels": [{"id": "p", "title": "Clock mutant larvae", "arrows": "none", "items": [
            {"id": "e", "glyph": "protein", "label": "Photoreceptor\nprecursor signal", "bold": True},
            {"id": "c", "assembly": [{"label": "PER", "color": "#5BB7DB", "shape": "body"},
                                     {"label": "CRY1", "color": "#E9A3C9", "shape": "shield", "dock": .4},
                                     {"label": "CK1", "color": "#F2A33A", "shape": "nosuch"},
                                     {"label": "BMAL", "color": "#E8792B", "glyph": "disc", "angle": 20}],
             "label": "PER/CRY - CK1 - BMAL", "bold": True, "sub": "repressor complex",
             "label_colors": {"PER/CRY": "#2F8FC0", "CK1": "#C2188B", "nothing": "#000000"}},
            {"id": "t", "glyph": "proteasome", "label": "Proteasome", "bold": True, "size": 1.3},
            {"id": "f", "glyph": "plant_rosette", "label": "Larval food", "size": 1.6, "bold": True}]}],
        "links": [{"from": "e", "to": "c"},
                  {"from": "c", "to": "t", "label": "Light-independent", "weight": "bold"},
                  {"from": "t", "to": "f"}]}


def test_names_stay_whole_and_a_caption_lengthens_its_own_arrow():
    for style in STYLES:
        r = _again(BAND, style)
        svg = r["svg"]
        name = svg[svg.index(_tag(svg, "lbl-e")):]
        name = name[:name.index("</text>")]
        lines = re.findall(r">([^<>]+)<", name)
        assert lines[0] == "Photoreceptor" and "".join(lines).replace(" ", "") == "Photoreceptorprecursorsignal"
        assert not any(ln.endswith("-") for ln in lines)
        # the names on the parts of the complex are still read (the caption did not take their room)
        part = _tag(svg, "lbl-c-part2")
        own = float(re.search(r'font-size="([\d.]+)"', _tag(svg, "lbl-c")).group(1))
        assert float(re.search(r'font-size="([\d.]+)"', part).group(1)) >= own * .84, style
        cap = _tag(svg, "lbl-" + next(l_["id"] for l_ in r["spec"]["links"] if l_["label"]))
        assert 'font-weight="bold"' in cap
        assert next(l_ for l_ in r["spec"]["links"] if l_["label"])["bold"] is True
    assert A._c8_wrap("Photoreceptor cells", 20, 8, True) == ["Photoreceptor", "cells"]
    assert A._c8_wrap("one\ntwo three", 400, 8) == ["one", "two three"]


def test_a_complex_of_shaped_parts_and_a_name_in_several_colours():
    r = _again(BAND, "cell")
    it = r["spec"]["panels"][0]["items"][1]
    parts = it["assembly"]
    assert parts[0]["shape"] == "body" and parts[1] == {"label": "CRY1", "color": "#E9A3C9", "shape": "shield",
                                                         "dock": .4}
    assert "shape" not in parts[2] and parts[3]["glyph"] == "disc" and parts[3]["angle"] == 20
    assert any("nosuch" in n for n in r["notes"]) and any("nothing" in n for n in r["notes"])
    assert it["label_colors"] == {"PER/CRY": "#2F8FC0", "CK1": "#C2188B"}
    svg = r["svg"]
    assert svg.count("sc-glyph-protein_part") == 2 and "sc-glyph-disc" in svg
    name = svg[svg.index(_tag(svg, "lbl-c")):]
    name = name[:name.index("</text>")]
    assert len(re.findall(r'<tspan fill="#[0-9A-Fa-f]{6}">(?:PER/CRY|CK1)</tspan>', name)) == 2
    line = render(BAND, "line")
    assert not line["problems"]


SPLIT = {"kind": "abstract", "size": {"preset": "abstract"}, "legend": False, "headline_marks": "thin",
         "headline": [{"text": "Gut microbe", "italic": True, "glyph": "bacterium", "color": "#E8202A",
                       "flat": True, "length": 1.6}, "up Wnt signalling", "down crypt loss"],
         "panels": [{"id": "p", "title": "", "frame": "rule", "items": [{
             "id": "sc", "label": "", "color": "#CFCFCF",
             "scene": {"frame": {"glyph": "round_cell"}, "split": "vertical",
                       "zones": [{"label": "Wild type", "color": "#C9C9F5", "result": "REPAIR"},
                                 {"label": "Mutant", "color": "#F9C9C9", "result": "LOSS"}]},
             "contents": [
                 {"glyph": "bacterium", "zone": "center", "label": "", "named": "none", "color": "#E8202A",
                  "angle": 40, "length": 2, "flat": True,
                  "emits": {"color": "#E8202A", "count": 20, "label": "toxin", "side": "bottom"}},
                 {"glyph": "mitochondrion", "count": 2, "zone": "left", "label": "", "named": "none"},
                 {"glyph": "disc", "count": 4, "zone": "right", "label": "", "named": "none",
                  "sizes": [1.3, .6], "color": "#4E7D6B"}]}]}]}


def test_a_long_flat_member_a_headline_drawing_and_a_ruled_panel():
    for style in STYLES:
        r = _again(SPLIT, style)
        sp, svg = r["spec"], r["svg"]
        rod = sp["panels"][0]["items"][0]["scene"]["contents"][0]
        assert rod["length"] == 2 and rod["flat"] is True
        assert sp["panels"][0]["items"][0]["scene"]["contents"][2]["sizes"] == [1.3, .6]
        body = svg[svg.index(_tag(svg, "sc-1-1")):]
        body = body[:body.index("</g>")]
        assert len(re.findall(r"<(?:rect|path|ellipse|circle)\b", body)) == 1 and "<rect" in body
        w, h = (float(re.search(rf' {k}="([\d.]+)"', body).group(1)) for k in ("width", "height"))
        assert w / h > 3.5                   # (the stock rod is about 1.1 : 1 a unit: twice as long, and thin)
        term = sp["headline_chain"][0]
        assert term["italic"] is True and term["glyph"] == "bacterium" and term["length"] == 1.6
        assert sp["headline_marks"] == "thin" and svg.count("sc-mark-thin") == 2
        assert 'font-style="italic"' in _tag(svg, "headline-term-1")
        assert 'font-style="italic"' not in _tag(svg, "headline-term-2")
        assert "sc-headline-drawing" in _tag(svg, "headline-drawing-1")
        assert sp["panels"][0]["frame"] == "rule" and "sc-panel-rule" in _tag(svg, "p-rule")
        assert r["boxes"]["headline"]["y"] + r["boxes"]["headline"]["h"] <= r["boxes"]["p"]["y"] + .5
    discs = set(re.findall(r'sc-glyph-disc"[^>]*><circle [^>]*r="([\d.]+)"', render(SPLIT, "cell")["svg"]))
    assert len(discs) == 2                   # two sizes within the one member
    assert A._c8_vary({"vary": .3}, 0) != A._c8_vary({"vary": .3}, 1) and A._c8_vary({}, 3) == 1.0


GERM = {"kind": "abstract", "size": {"preset": "single"}, "legend": False, "panels": [{"title": "", "items": [{
    "id": "gc", "scene": "circle", "zones": ["Outer", "Inner"], "label": "", "contents": [
        {"glyph": "disc", "label": "Stem cell", "count": 1, "zone": "Outer", "at": [[.35, .3]]},
        {"glyph": "apoptotic_cell", "label": "Death", "count": 1, "zone": "Outer", "at": [[.65, .25]]},
        {"glyph": "disc", "label": "D", "count": 6, "zone": "Inner", "pose": {"receptors": 5}, "named": "once",
         "at": [[.68, .61], [.5, .68], [.31, .72], [.63, .78], [.42, .84], [.54, .93]]}],
    "links": [{"from": "Stem cell", "to": "Death", "type": "inhibits", "dashed": True},
              {"from": "D", "to": "D", "type": "divides"}]}]}]}


def test_division_marks_keep_apart_and_a_bar_that_reads():
    for style in ("nature", "cell"):
        r = _again(GERM, style)
        svg = r["svg"]
        assert svg.count('class="sc-tbar"') == 1
        marks = svg[svg.index('sc-divides'):]
        marks = marks[:marks.index("</g>")]
        starts = {m for m in re.findall(r'<path d="M([-\d.]+,[-\d.]+) ', marks)}
        pts = [tuple(map(float, s.split(","))) for s in starts]
        assert len(pts) >= 2
        gaps = [((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** .5 for i, a in enumerate(pts) for b in pts[i + 1:]]
        assert min(gaps) > 12                # no two marks in one place
    members = [(50, 50, 10)]
    assert A._c8_mark_spot(80, 50, 0, 1, 6, members, []) == (80, 50, 0, 1)
    spot = A._c8_mark_spot(80, 50, 0, 1, 6, members, [(82, 52)])
    assert spot and ((spot[0] - 82) ** 2 + (spot[1] - 52) ** 2) ** .5 >= 6 * 3.2
    assert A._c8_mark_spot(50, 50, 0, 0, 6, members, []) is None


def _vessel(i, label):
    return {"id": "p" + i, "title": "Stage " + i, "items": [{
        "id": "v" + i, "label": label, "scene": {"frame": "vessel", "lining": {"glyph": "epithelial_cell",
                                                                               "count": 8}},
        "contents": [{"glyph": "disc", "count": 3, "label": "", "named": "none"}]}]}


def test_like_scenes_are_drawn_alike_with_or_without_a_caption():
    spec = {"kind": "abstract", "arrangement": "flow", "size": {"preset": "abstract"}, "links": "none",
            "legend": False, "per_row": 2, "panels": [_vessel("1", "Marrow at rest"), _vessel("2", "")]}
    r = _again(spec, "cell")
    a, b = r["boxes"]["v1"], r["boxes"]["v2"]
    assert abs(a["h"] - b["h"]) < .1 and abs(a["y"] - b["y"]) < .1 and abs(a["w"] - b["w"]) < .1


def test_ink_boxes_and_words_in_clear_ground():
    ink = A._c8_ink('<g><rect x="10" y="20" width="30" height="40" rx="3" stroke-width="0.6"/>'
                    '<ellipse cx="100" cy="50" rx="10" ry="5"/><path d="M0,0 L5,5 C6,7 8,9 10,12 Z"/></g>')
    assert (10.0, 20.0, 40.0, 60.0) in ink and (90.0, 45.0, 110.0, 55.0) in ink and (0.0, 0.0, 10.0, 12.0) in ink
    x, y, clear = A._c8_word_spot(25, 40, 20, 8, ink, [], (0, 0, 80, 100), 7)
    assert clear and not (10 < x + 10 and x - 10 < 40 and 20 < y + 4 and y - 4 < 60)
    x2, y2, _ = A._c8_word_spot(25, 40, 20, 8, ink, [(x - 10, y - 4, x + 10, y + 4)], (0, 0, 80, 100), 7)
    assert (x2, y2) != (x, y)
    runs = A._c8_runs('<text x="1">Wnt and Wnt5 <tspan x="1">no Wnt</tspan></text>', [("Wnt", 'fill="#123456"')])
    assert runs.count('<tspan fill="#123456">Wnt</tspan>') == 2 and "Wnt5 " in runs
