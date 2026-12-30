"""Schematics, experiment designs: a one-row workflow that starts at the panel letter's line with its labels
close under the drawings, a shallow time axis (names on hooked arrows, the times over the axis, small ticks, heavy
lanes whose words are never cut, dose marks at a size of the spec's own), a stage that repeats its arms' first
steps in a compact block, numbers on pale discs, a part of a heading in bold, drawings that give way before a row
leaves the page, devices and late stages wider than their day where there is room, and boxes whose words break
evenly."""

import copy
import re
import xml.etree.ElementTree as ET

from benchanalyst.schematics import spec as P
from benchanalyst.schematics.layouts import experiment as E
from benchanalyst.schematics.render import render

STYLES = ("nature", "cell", "science")

ROW = {"kind": "experiment", "letter": "A", "size": {"preset": "double"}, "arrows": "block", "headings": "plain",
       "steps": [{"id": "seed", "label": "Seed organoids\nin matrix", "glyph": "none"},
                 {"id": "treat", "label": "Treat with\nWnt agonist", "glyph": "drug_bundle", "arrow": "1 hour",
                  "label_side": "above"},
                 {"id": "image", "label": "Stain and image", "glyph": "micrograph_pair", "arrow": "4 days",
                  "size": 3.2, "label_side": "below", "pose": {"labels": ["mock", "Wnt"], "labels_side": "left"}}]}

DOSES = {"kind": "experiment", "letter": "A", "size": {"preset": "double"},
         "timelines": [{
             "title": "Study 1", "unit": "week", "label_format": "{t}", "axis_label": "Study week", "lanes": True,
             "lane_style": "bold", "pack": True, "marks": "tall", "event_style": "hook", "times": "above",
             "minor_ticks": [{"t": 10, "t_end": 13.7, "per": 7}], "ticks": [11, 12],
             "groups": [{"id": "g1", "label": "Group 1", "detail": "Drug A 25-100 µg/kg (n=5)"},
                        {"id": "g2", "label": "Group 2",
                         "detail": "Drug A 25-100 µg/kg + a second and a third antibody 10 mg/kg each (n=8)"}],
             "events": [{"id": "inf", "t": 0, "label": "Infection"}, {"id": "art", "t": 3, "label": "Therapy"},
                        {"id": "trt", "t": 10, "label": "Treatment"}, {"id": "stop", "t": 20, "label": "Therapy stop"}]
             + [{"id": f"a{t}", "t": t, "groups": ["g1", "g2"], "marker": "up", "inside": d, "label": ""}
                for t, d in ((10, "25"), (11, "50"), (12, "75"), (13, "100"))]}, {
             "title": "Study 2", "unit": "week", "label_format": "{t}", "axis_label": "Study week", "lanes": True,
             "lane_style": "bold", "event_style": "hook", "times": "above",
             "groups": [{"id": "h1", "label": "Group 1", "detail": "Vehicle (n=8)"}],
             "events": [{"id": "inf2", "t": 0, "label": "Infection"}, {"id": "stop2", "t": 18, "label": "Therapy stop"},
                        {"id": "v9", "t": 9, "groups": ["h1"], "marker": "up", "label": ""}]}]}

STAGES = {"kind": "experiment", "letter": "A", "size": {"preset": "double"}, "numbering": "tint",
          "number_color": "#7C83C8", "heading_style": "bold italic",
          "steps": [{"id": "split", "label": "Divide the fish", "repeat_heads": True,
                     "chain": [{"label": "All\n(240)", "glyph": "none", "shape": "circle", "size": 1.2}],
                     "branches": [[{"id": "fit", "label": "Fit the clock model",
                                    "chain": [{"label": "Fit\n(200)", "glyph": "none", "shape": "circle"},
                                              {"id": "net", "glyph": "neural_net", "detail": "(untrained)",
                                               "size": 1.5},
                                              {"glyph": "scatter_pair", "label": "Compare:", "label_side": "above",
                                               "size": 2.2}]}],
                                  [{"id": "check", "label": "Check on held-out fish",
                                    "chain": [{"label": "Held out\n(40)", "glyph": "none", "shape": "circle"},
                                              {"glyph": "scatter_pair", "label": "Compare:", "label_side": "above",
                                               "size": 2.2}]}]]},
                    {"id": "use", "label": "Use the model to predict phase and period for new lines",
                     "weight": "regular", "emphasis": "phase and period", "arrow": False,
                     "chain": [{"glyph": "neural_net", "size": 1.5},
                               {"label": "Predicted\n(900)", "glyph": "none", "shape": "circle"}]}]}

SERIES = {"kind": "experiment", "size": {"preset": "double"}, "numbering": "none",
          "timeline": {"unit": "day", "axis": {"style": "chevrons"}, "align": "middle",
                       "events": [{"id": "static", "t": 0, "t_end": 3, "label": "Static culture", "side": "above",
                                   "glyph": "well", "size": 2.0},
                                  {"id": "shake", "t": 4, "t_end": 5, "label": "Shaker", "side": "above",
                                   "glyph": "shaker_3d", "size": 3.0},
                                  {"id": "roll", "t": 5, "t_end": 8, "label": "Roller culture", "side": "above",
                                   "glyph": "well", "size": 2.0}]
                       + [{"id": f"d{t}", "t": t, "label": f"E{t}.5", "glyph": g, "side": "below", "size": z}
                          for t, g, z in ((0, "morula", 1.2), (1, "morula", 1.2), (2, "morula", 1.4),
                                          (3, "egg_cylinder", 1.6), (4, "egg_cylinder", 1.8),
                                          (5, "egg_cylinder", 2.0), (6, "gastrula", 2.0))]
                       + [{"id": "d7", "t": 7, "label": "E7.5", "glyph": "headfold_embryo", "side": "below",
                           "size": 2.2, "tall": 1.4},
                          {"id": "d8", "t": 8, "label": "E8.5", "glyph": "headfold_embryo", "side": "below",
                           "size": 4.4, "tall": 1.4}]}}

BOXES = {"kind": "experiment", "size": {"preset": "double"},
         "timeline": {"unit": "day", "boxes": True,
                      "events": [{"t": 0, "label": "Clock reporter fish"}, {"t": 7, "label": "First light pulse"},
                                 {"t": 14, "label": "Optional second Wnt A injection"},
                                 {"t": 21, "label": "Imaging\nover two days"}]}}


def _ok(r):
    assert not r["problems"], r["problems"]


def _g(svg, eid):
    """The whole group with that id (with the groups inside it), as text."""
    root = ET.fromstring(svg)
    el = next(e for e in root.iter() if e.get("id") == eid)
    return re.sub(r"</?ns0:", lambda m: m.group(0).replace("ns0:", ""), ET.tostring(el, encoding="unicode"))


def _text_y(svg, eid):
    return float(re.search(rf'<text[^>]*id="{eid}"[^>]*\by="([\d.]+)"', svg).group(1))


def test_a_one_row_workflow_starts_at_the_letters_line_and_is_no_deeper_than_its_content():
    for style in STYLES:
        r = render(ROW, style)
        _ok(r)
        b = r["boxes"]
        letter = b["panel-letter"]
        assert b["image"]["y"] < letter["y"] + letter["h"] + 1      # no empty band under the panel letter
        bottom = max(v["y"] + v["h"] for v in b.values())
        assert r["h_pt"] < bottom + 22                             # the page ends just under the last label
        assert b["image"]["h"] > 2.5 * b["treat"]["h"]             # the tiles large against the row
    alone = copy.deepcopy(ROW)
    alone["steps"][1].pop("label_side")                            # every label over its drawing: the room is kept
    r2 = render(alone, "science")
    _ok(r2)
    assert r2["boxes"]["image"]["y"] > render(ROW, "science")["boxes"]["image"]["y"] - .01


def test_a_label_under_a_posed_drawing_stands_close_under_what_is_drawn():
    for style in STYLES:
        r = render(ROW, style)
        b = r["boxes"]["image"]
        rects = [(float(y), float(h)) for y, h in re.findall(
            r'<rect x="[\d.]+" y="([\d.]+)" width="[\d.]+" height="([\d.]+)"', _g(r["svg"], "image"))]
        ink = max(y + h for y, h in rects)                         # the bottom of the lower tile
        assert abs(ink - (b["y"] + b["h"])) < 1.5                  # the step's box is what is drawn
        assert _text_y(r["svg"], "lbl-image") - ink < 12           # and its name stands close under it
    assert E._x8_ink_y('<rect x="1" y="4" width="5" height="6"/><circle cx="3" cy="20" r="2"/>') == (4.0, 22.0)
    assert E._x8_ink_y('<g transform="rotate(4)"><rect x="1" y="4" width="5" height="6"/></g>') is None


def test_a_steps_size_reaches_four_and_gives_way_before_the_row_leaves_the_page():
    s, notes = P.normalize(dict(ROW, steps=[dict(ROW["steps"][2], size=9)]))
    assert s["steps"][0]["size"] == 4.0
    wide = copy.deepcopy(ROW)
    wide["size"] = {"preset": "single"}
    wide["steps"][1]["size"] = 3.0
    wide["steps"][2]["size"] = 4.0
    for style in STYLES:
        r = render(wide, style)
        _ok(r)
        assert all(v["x"] >= 0 and v["x"] + v["w"] <= r["w_pt"] + .5 for v in r["boxes"].values())
        assert not any("rows" in n for n in r["notes"])            # the row is kept: the large drawings gave way
    big = copy.deepcopy(STAGES)
    for st_ in (big["steps"][0]["branches"][0][0], big["steps"][0]["branches"][1][0]):
        st_["chain"][-1]["size"] = 4.0
        st_["chain"][0]["size"] = 2.5
    r = render(big, "science")
    _ok(r)
    assert all(v["x"] + v["w"] <= r["w_pt"] + .5 for v in r["boxes"].values())


def test_event_names_stand_on_hooked_arrows_and_the_times_over_the_axis():
    plain = copy.deepcopy(DOSES)
    for key in ("event_style", "times", "minor_ticks"):
        plain["timelines"][0].pop(key)
    for style in STYLES:
        r = render(DOSES, style)
        _ok(r)
        svg, b = r["svg"], r["boxes"]
        assert svg.count("sc-event-hook") == 6 and svg.count('class="sc-hook"') == 6
        assert 'font-weight="bold"' in _g(svg, "inf")              # the names in bold
        axis = b["study-1-axis"]
        mid = axis["y"] + axis["h"] / 2
        times = [float(y) for y in re.findall(r'<text class="sc-label" x="[\d.]+" y="([\d.]+)"',
                                              _g(svg, "study-1-axis"))]
        assert times and max(times) < mid                           # every time is written over the axis
        lane = b["g1-lane"]
        assert lane["y"] - mid < 10                                 # the lanes close under the axis
        assert abs(b["study-1-title"]["y"] - b["inf"]["y"]) < 6     # the title on the names' line
        assert b["study-1-title"]["x"] > b["panel-letter"]["x"] + b["panel-letter"]["w"]   # after the letter
        assert b["inf"]["x"] + b["inf"]["w"] <= b["art"]["x"] + .5  # names do not run into the next hook
        assert b["stop"]["x"] + b["stop"]["w"] <= r["w_pt"]
        assert 'class="sc-minor-ticks"' in svg
        deep = render(plain, style)
        assert r["h_pt"] < deep["h_pt"] - 18                        # a shallower header than arrows from above
    s, notes = P.normalize(DOSES)
    tl = s["timelines"][0]
    assert tl["event_style"] == "hook" and tl["times"] == "above" and not notes
    assert tl["minor_ticks"] == [{"t": 10.0, "t_end": 13.7, "step": round(1 / 7, 5)}]
    bad = copy.deepcopy(DOSES)
    bad["timelines"][0].update(event_style="zigzag", times="sideways", minor_ticks=[{"t": 5}])
    assert len(P.normalize(bad)[1]) == 3
    alias = copy.deepcopy(plain)
    alias["timelines"][0].update(events_as="hooks", tick_side="top", minor={"from": 10, "to": 12, "step": .5})
    a = P.normalize(alias)[0]["timelines"][0]
    assert a["event_style"] == "hook" and a["times"] == "above" and a["minor_ticks"][0]["step"] == .5


def test_a_long_event_name_stands_a_line_higher_than_the_hook_it_would_reach():
    close = copy.deepcopy(DOSES)
    close["timelines"][0]["events"][0]["label"] = "Infection of every fish in the tank at once"
    r = render(close, "science")
    _ok(r)
    b = r["boxes"]
    assert b["inf"]["y"] < b["art"]["y"] - 4
    assert b["inf"]["x"] + b["inf"]["w"] > b["art"]["x"]


def test_heavy_lanes_hold_all_their_words_and_marks_follow_the_specs_size():
    thin = copy.deepcopy(DOSES)
    thin["timelines"][0]["lane_style"] = "thin"
    for style in STYLES:
        r = render(DOSES, style)
        lane = _g(r["svg"], "g2-lane")
        words = " ".join(re.findall(r">([^<>]+)<", lane))
        assert "…" not in lane and "(n=8)" in words and "third antibody" in words     # wrapped or shrunk, never cut
        assert 'font-weight="bold"' in lane
        sw = float(re.search(r'<rect[^>]*stroke-width="([\d.]+)"', lane).group(1))
        sw_thin = float(re.search(r'<rect[^>]*stroke-width="([\d.]+)"',
                                  _g(render(thin, style)["svg"], "g2-lane")).group(1))
        assert sw > 1.8 * sw_thin
        box = r["boxes"]["g2-lane"]
        ys = [float(y) for y in re.findall(r'<text[^>]*sc-lane-detail[^>]*\by="([\d.]+)"', lane)]
        assert all(box["y"] < y < box["y"] + box["h"] for y in ys)
    small = copy.deepcopy(DOSES)
    small["timelines"][0]["mark_size"] = 0.7
    a, c = render(DOSES, "science"), render(small, "science")
    _ok(c)
    assert c["boxes"]["g1-lane"]["h"] < a["boxes"]["g1-lane"]["h"] * .82      # smaller marks, lower rows
    assert c["h_pt"] < a["h_pt"]
    tl = P.normalize(small)[0]["timelines"][0]
    assert tl["mark_size"] == .7 and tl["lane_style"] == "bold"
    odd = copy.deepcopy(DOSES)
    odd["timelines"][0]["mark_size"] = 7
    s, notes = P.normalize(odd)
    assert s["timelines"][0]["mark_size"] == 1.6 and notes


def test_a_stage_repeats_the_first_step_of_each_arm_in_a_compact_block():
    loose = copy.deepcopy(STAGES)
    loose["steps"][0].pop("repeat_heads")
    for style in STYLES:
        r = render(STAGES, style)
        _ok(r)
        svg, b = r["svg"], r["boxes"]
        copies = [k for k in b if k.endswith("-copy")]
        assert len(copies) == 2 and svg.count("sc-repeat") == 2
        for arm in ("fit", "check"):
            head = b[f"{arm}-1"]
            twin = b[f"{arm}-1-copy"]
            assert abs(twin["y"] - head["y"]) < .5 and twin["x"] + twin["w"] < head["x"]   # level with its arm
            arrow = _g(svg, f"{arm}-arrow")
            assert "sc-join-fan" in arrow and arrow.count("<path") == 1
            end = float(re.search(r"L([\d.]+),", arrow).group(1))
            assert end < twin["x"]                                  # the arrow ends at the copy, not at the arm
        assert abs(b["split"]["y"] - b["fit"]["y"]) < 1.5           # the block's heading level with the first arm's
        assert all(v["x"] + v["w"] <= r["w_pt"] + .5 for v in b.values())
        assert not [k for k in render(loose, style)["boxes"] if k.endswith("-copy")]
    s, notes = P.normalize(STAGES)
    assert s["steps"][0]["repeat_heads"] is True and not notes
    assert render(render(STAGES, "science")["spec"], "science")["svg"] == render(STAGES, "science")["svg"]
    lone = copy.deepcopy(STAGES)
    lone["steps"][0]["branches"] = lone["steps"][0]["branches"][:1]           # one arm: nothing to repeat
    r = render(lone, "science")
    _ok(r)
    assert not [k for k in r["boxes"] if k.endswith("-copy")]


def test_numbers_on_pale_discs_and_a_part_of_a_heading_in_bold():
    r = render(STAGES, "science")
    svg = r["svg"]
    discs = re.findall(r'<circle class="sc-number-tint"[^>]*fill="(#[0-9A-Fa-f]{6})"', svg)
    assert len(discs) == 4 and len(set(discs)) == 1
    red, green, blue = (int(discs[0][i:i + 2], 16) for i in (1, 3, 5))
    assert min(red, green, blue) > 150 and blue > red            # a pale tint of the colour given
    other = render(dict(STAGES, number_color="#2E8B57"), "science")["svg"]
    assert re.findall(r'<circle class="sc-number-tint"[^>]*fill="(#[0-9A-Fa-f]{6})"', other)[0] != discs[0]
    assert "sc-number-tint" not in render(dict(STAGES, numbering="circle"), "science")["svg"]
    head = _g(svg, "use")
    bold = re.findall(r'<tspan class="sc-emphasis" font-weight="bold">([^<]+)</tspan>', head)
    assert " ".join(bold).split() == ["phase", "and", "period"]
    assert not re.search(r'<text[^>]*id="lbl-use"[^>]*font-weight="bold"', head)       # the rest regular
    s, notes = P.normalize(STAGES)
    assert s["numbering"] == "tint" and s["number_color"] == "#7C83C8" and s["steps"][-1]["emphasis"]
    wrong = copy.deepcopy(STAGES)
    wrong["steps"][1]["emphasis"] = "amplitude"
    s, notes = P.normalize(wrong)
    assert "emphasis" not in s["steps"][-1] and notes
    assert P.normalize(dict(STAGES, numbering="pale"))[0]["numbering"] == "tint"
    line = render(STAGES, "line")
    _ok(line)
    assert "sc-number-tint" not in line["svg"]                    # a style without fills keeps the outlined circle


def test_a_small_steps_words_stand_close_under_its_own_drawing_and_a_tall_one_rises_beside_the_heading():
    for style in STYLES:
        r = render(STAGES, style)
        b = r["boxes"]
        net = b["net"]
        detail = [float(y) for y in re.findall(
            r'<text class="sc-label" x="[\d.]+" y="([\d.]+)"[^>]*>(?:<tspan[^>]*>)?\(untrained', _g(r["svg"], "net"))]
        assert detail and detail[0] - (net["y"] + net["h"]) < 10    # under the net, not under the row's tallest
        scatter = b["fit-3"]
        assert scatter["h"] > 1.3 * net["h"]
        assert _text_y(r["svg"], "lbl-fit") > scatter["y"] - 12     # the heading is no higher than the tall drawing


def test_a_device_is_wider_than_its_bracket_and_a_late_stage_wider_than_its_day_where_there_is_room():
    for style in STYLES:
        r = render(SERIES, style)
        _ok(r)
        b = r["boxes"]
        day = (b["d8"]["x"] + b["d8"]["w"] / 2 - b["d0"]["x"] - b["d0"]["w"] / 2) / 8
        assert b["shake"]["w"] > 1.15 * day                         # over one day, wider than its bracket
        assert b["shake"]["x"] + b["shake"]["w"] <= b["roll"]["x"] + .5 and b["static"]["x"] + b["static"]["w"] <= \
            b["shake"]["x"] + .5                                    # and clear of its neighbours' drawings and names
        assert b["d8"]["w"] > 1.1 * day and b["d8"]["w"] > 1.4 * b["d7"]["w"]      # the last stage keeps its lead
        for p, q in zip(range(8), range(1, 9)):
            assert b[f"d{p}"]["x"] + b[f"d{p}"]["w"] <= b[f"d{q}"]["x"] + .6
        assert b["d8"]["x"] + b["d8"]["w"] <= r["w_pt"]
        for t in range(9):                                          # each stays near its own day
            assert abs(b[f"d{t}"]["x"] + b[f"d{t}"]["w"] / 2 - (b["d0"]["x"] + b["d0"]["w"] / 2 + t * day)) < .36 * day
    tight = copy.deepcopy(SERIES)
    tight["timeline"]["events"][1].update(t=3, t_end=4)             # a neighbour right beside it: it gives way
    r = render(tight, "cell")
    _ok(r)
    b = r["boxes"]
    assert b["static"]["x"] + b["static"]["w"] <= b["shake"]["x"] + .5 <= b["roll"]["x"]


def test_a_boxs_words_break_evenly_and_never_before_a_short_word():
    lim = E.measure("Optional second Wnt", 6) + 1
    assert E._x8_wrap("Optional second Wnt A injection", lim, 6) == ["Optional second", "Wnt A injection"]
    assert E.wrap("Optional second Wnt A injection", lim, 6) == ["Optional second Wnt", "A injection"]
    assert E._x8_wrap("Imaging\nover two days", 400, 6) == ["Imaging", "over two days"]
    assert E._x8_wrap("One line", 400, 6) == ["One line"]
    for style in STYLES:
        r = render(BOXES, style)
        _ok(r)
        for eid in [k for k, v in r["boxes"].items() if v["kind"] == "event"]:
            lines = re.findall(r"<tspan[^>]*>([^<]+)</tspan>", _g(r["svg"], eid))
            assert not [ln for ln in lines[1:] if len(ln.split()[0]) <= 2], lines
        two = re.findall(r"<tspan[^>]*>([^<]+)</tspan>", _g(r["svg"], next(
            k for k, v in r["boxes"].items() if v.get("label", "").startswith("Imaging"))))
        assert two == ["Imaging", "over two days"]                  # the spec's own line break is kept


def test_round_eight_specs_read_as_themselves_at_every_size():
    for spec in (ROW, DOSES, STAGES, SERIES, BOXES):
        for style in STYLES:
            first = render(spec, style)
            again = render(first["spec"], style)
            assert again["spec"] == first["spec"] and again["svg"] == first["svg"]
        for preset in ("single", "double"):
            for scale in (.8, 1.0, 1.3, 1.6):
                r = render(dict(copy.deepcopy(spec), size={"preset": preset, "scale": scale}), "science")
                assert not r["problems"], (preset, scale, r["problems"])


def test_the_guide_names_the_new_fields_and_stays_short():
    g = P.guide("experiment")
    assert len(g) < 20000
    for word in ('"event_style": "hook"', '"times": "above"', '"minor_ticks"', '"mark_size"', '"repeat_heads"',
                 '"emphasis"', '"tint"', '"number_color"', '"thin"|"bold"|"rule"', "0.5-4"):
        assert word in g, word
