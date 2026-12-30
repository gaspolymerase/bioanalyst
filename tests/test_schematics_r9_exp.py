"""Schematics, experiment designs: a shallow dosing chart (lanes as tall as their marks and words need, the study's
title and the hooked names on the panel letter's line, a time of the axis set at a share of its length), a compact
block of repeated heads (white numbers on tinted discs, an empty place in an arm's row with a long arrow through it,
a small chart measured with its axis words), and a row fed by two bracketed inputs that starts at the letter's
line."""

import copy
import re

from benchanalyst.schematics import spec as P
from benchanalyst.schematics.layouts import experiment as E
from benchanalyst.schematics.render import render

DOSES = {"kind": "experiment", "letter": "A", "size": {"preset": "double", "scale": .8},
         "timelines": [{
             "title": "Study 1", "unit": "week", "label_format": "{t}", "axis_label": "Study week", "lanes": True,
             "lane_style": "bold", "pack": True, "event_style": "hook", "times": "above",
             "groups": [{"id": "g1", "label": "Group 1", "detail": "Wnt agonist 25-100 µg/kg (n=5)"},
                        {"id": "g2", "label": "Group 2",
                         "detail": "Wnt agonist 25-100 µg/kg + a second and a third antibody at 10 mg/kg each, "
                                   "every week for a month (n=8)"}],
             "events": [{"id": "inf", "t": 0, "label": "Injection"}, {"id": "art", "t": 3, "label": "Therapy"},
                        {"id": "trt", "t": 10, "label": "Treatment"}, {"id": "stop", "t": 20, "label": "Therapy stop"}]
             + [{"id": f"a{t}", "t": t, "groups": ["g1", "g2"], "marker": "up", "inside": d, "label": ""}
                for t, d in ((10, "25"), (11, "50"), (12, "75"), (13, "100"))]}, {
             "title": "Study 2", "unit": "week", "label_format": "{t}", "axis_label": "Study week", "lanes": True,
             "lane_style": "bold", "event_style": "hook", "times": "above",
             "groups": [{"id": "h1", "label": "Group 1", "detail": "Vehicle (n=8)"}],
             "events": [{"id": "inf2", "t": 0, "label": "Injection"}, {"id": "stop2", "t": 18, "label": "Therapy stop"},
                        {"id": "v9", "t": 9, "groups": ["h1"], "marker": "up", "label": ""}]}]}

STAGES = {"kind": "experiment", "letter": "A", "size": {"preset": "double"}, "numbering": "tint",
          "number_color": "#7C83C8", "heading_style": "bold italic",
          "steps": [{"id": "split", "label": "Divide the fish", "repeat_heads": True,
                     "chain": [{"label": "All\n(240)", "glyph": "none", "shape": "circle", "size": 1.2}],
                     "branches": [[{"id": "fit", "label": "Fit the clock model",
                                    "chain": [{"label": "Fit\n(200)", "glyph": "none", "shape": "circle"},
                                              {"id": "raw", "glyph": "neural_net", "detail": "(untrained)",
                                               "size": 1.5},
                                              {"id": "net", "glyph": "neural_net", "detail": "(trained)",
                                               "size": 1.5},
                                              {"id": "cmp1", "glyph": "scatter_pair", "label": "Compare:",
                                               "label_side": "above", "size": 1.6,
                                               "pose": {"x": "Measured", "y": "Predicted"}}]}],
                                  [{"id": "check", "label": "Check on held-out fish",
                                    "chain": [{"id": "held", "label": "Held out\n(40)", "glyph": "none",
                                               "shape": "circle"},
                                              {"blank": True},
                                              {"id": "net2", "glyph": "neural_net", "size": 1.5},
                                              {"id": "cmp2", "glyph": "scatter_pair", "label": "Compare:",
                                               "label_side": "above", "size": 1.6,
                                               "pose": {"x": "Measured", "y": "Predicted"}}]}]]}]}

FEED = {"kind": "experiment", "letter": "a", "size": {"preset": "double"}, "headings": "plain",
        "sources": [{"id": "p1", "label": "Reporter", "glyph": "plasmid", "label_side": "below"},
                    {"id": "p2", "label": "Driver", "glyph": "plasmid", "label_side": "below"}],
        "steps": [{"id": "cells", "label": "", "glyph": "flask", "join": "bracket", "arrow": "Organoids"},
                  {"id": "bind", "label": "Bind to\nbeads", "glyph": "tube"},
                  {"id": "gel", "label": "Run a gel", "glyph": "gel"}],
        "brackets": [{"steps": ["p1", "p2"], "label": "Cotransfection", "side": "above", "line": False}]}


def _boxes(spec, style="science"):
    r = render(copy.deepcopy(spec), style)
    assert r["problems"] == [], r["problems"]
    return r, r["boxes"]


def _mark(svg, eid):
    """(left, right, top, bottom) of a dose mark drawn in a group's lane."""
    d = re.search(rf'<g id="{eid}"[^>]*><path d="M([\d.]+),([\d.]+) L([\d.]+),[\d.]+ L[\d.]+,([\d.]+) Z"', svg)
    x0, y0, x1, y1 = (float(v) for v in d.groups())
    return x0, x1, min(y0, y1), max(y0, y1)


def _sizes(svg):
    return [float(z) for z in re.findall(r'<text\b[^>]*font-size="([\d.]+)"', svg)]


def test_a_dosing_chart_is_shallow_and_its_type_stays_readable():
    r, b = _boxes(DOSES)
    scale = DOSES["size"]["scale"]
    assert min(_sizes(r["svg"])) * scale >= 5.0                   # nothing under 5 pt in print
    w, h = [float(v) for v in re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', r["svg"]).groups()]
    assert h / w < .36                                            # seven rows on two axes
    lane, mark = b["g1-lane"], _mark(r["svg"], "a10-g1")
    assert lane["h"] < mark[3] - mark[2] + 4                      # a lane barely taller than its marks
    assert mark[1] - mark[0] > mark[3] - mark[2]                  # a mark with a number: wider than tall
    long_lane = b["g2-lane"]                                      # the long name: on two lines, in a taller lane
    assert long_lane["h"] > lane["h"] + 1
    assert "…" not in r["svg"]
    assert b["g2-lane"]["y"] - (lane["y"] + lane["h"]) < 3        # little air between the lanes


def test_the_title_and_the_hooked_names_stand_on_the_letters_line():
    r, b = _boxes(DOSES)
    letter, title, name = b["panel-letter"], b["study-1-title"], b["inf"]
    mid = letter["y"] + letter["h"] / 2
    assert abs(title["y"] + title["h"] / 2 - mid) < 3             # beside the letter, not under it
    assert title["x"] > letter["x"] + letter["w"]
    assert abs(name["y"] - title["y"]) < 2.5
    plain = copy.deepcopy(DOSES)                                  # with no letter the block starts at the margin
    del plain["letter"]
    _, b0 = _boxes(plain)
    assert b0["study-1-title"]["y"] >= 5


def test_a_time_of_the_axis_set_at_a_share_of_its_length():
    _, a = _boxes(DOSES)
    spec = copy.deepcopy(DOSES)
    spec["timelines"][0]["axis_share"] = [{"t": 10, "at": .6}]
    plain = render(copy.deepcopy(DOSES), "science")["svg"]
    r, b = _boxes(spec)
    axis = b["study-1-axis"]
    m10 = _mark(r["svg"], "a10-g1")
    x10 = (m10[0] + m10[1]) / 2
    assert abs((x10 - axis["x"]) / axis["w"] - .6) < .04
    assert x10 > sum(_mark(plain, "a10-g1")[:2]) / 2 + 10         # (further right than the axis sets it itself)
    assert _mark(r["svg"], "a13-g1")[1] <= axis["x"] + axis["w"] + 1
    step = [_mark(r["svg"], f"a{t}-g1")[0] for t in (10, 11, 12, 13)]         # the packed series keeps its steps
    was = [_mark(plain, f"a{t}-g1")[0] for t in (10, 11, 12, 13)]
    assert all(abs((q - p) - (v - u)) < .5 for p, q, u, v in zip(step, step[1:], was, was[1:]))
    assert b["g2-lane"]["h"] < a["g2-lane"]["h"] - 1              # the long name now has its room on one line
    assert r["spec"]["timelines"][0]["axis_share"] == [{"t": 10.0, "at": .6}]
    again = copy.deepcopy(DOSES)                                  # the same, said on a break
    again["timelines"][0]["breaks"] = [{"after": 3, "start": .6}]
    s, notes = P.normalize(again)
    assert s["timelines"][0]["axis_share"] == [{"t": 10.0, "at": .6}] and 3.0 in s["timelines"][0]["breaks"]
    bad = copy.deepcopy(DOSES)
    bad["timelines"][0]["axis_share"] = [{"t": 99, "at": .5}, {"t": 10, "at": 2}, {"t": 11, "at": .7},
                                         {"t": 12, "at": .4}]
    s, notes = P.normalize(bad)
    assert s["timelines"][0]["axis_share"] == [{"t": 11.0, "at": .7}]
    assert sum("axis_share" in n for n in notes) >= 3
    hard = copy.deepcopy(DOSES)                                   # a share that leaves the series no room gives way
    hard["timelines"][0]["axis_share"] = [{"t": 10, "at": .95}]
    hr, hb = _boxes(hard)
    assert _mark(hr["svg"], "a13-g1")[1] <= hb["study-1-axis"]["x"] + hb["study-1-axis"]["w"] + 1


def test_pinned_scale_keeps_the_ends_and_the_rigid_steps():
    ts = [0, 5, 10, 11, 12, 20]
    old = dict(zip(ts, (0, 30, 60, 70, 80, 100)))
    sc, br = E._x9_pinned(ts, lambda t: old[t], [45.0], [{"t": 10, "at": .7}], 0, 100, {(10, 11), (11, 12)})
    assert [round(sc(t), 2) for t in ts] == [0, 35, 70, 80, 90, 100]
    assert br == [52.5] and round(sc(2.5), 2) == 17.5
    same, br2 = E._x9_pinned(ts, lambda t: old[t], [], [{"t": 0, "at": .5}], 0, 100)
    assert same(5) == 30 and br2 == []


def test_an_empty_place_in_an_arms_row_and_white_numbers():
    r, b = _boxes(STAGES)
    svg = r["svg"]
    assert abs(b["net2"]["x"] - b["net"]["x"]) < .6               # the trained net under the one above
    assert abs(b["cmp2"]["x"] - b["cmp1"]["x"]) < .6
    arrow = re.search(r'<g id="net2-arrow"[^>]*><path d="M([\d.]+),[\d.]+ L([\d.]+),', svg)
    x0, x1 = float(arrow.group(1)), float(arrow.group(2))
    assert x0 < b["raw"]["x"] and x1 > b["raw"]["x"] + b["raw"]["w"]          # one long arrow through the place
    chain = next(s for s in r["spec"]["steps"] if s["id"] == "check")["chain"]
    assert chain[1]["id"] not in b                                # nothing is drawn at the empty place
    assert chain[1].get("blank") is True and chain[1]["label"] == ""
    discs = re.findall(r'<circle class="sc-number-tint"[^>]*fill="(#[0-9A-Fa-f]{6})"', svg)
    assert len(discs) == 3
    nums = re.findall(r'<text class="sc-number-text"[^>]*fill="(#[0-9A-Fa-f]{6})"', svg)
    assert len(nums) == 3 and all(c.upper() == "#FFFFFF" for c in nums)
    red, green, blue = (int(discs[0][i:i + 2], 16) for i in (1, 3, 5))
    assert max(red, green) < 215 and blue > red                   # a tint deep enough to carry a white number
    ys = sorted(float(y) for y in re.findall(r'<text x="[\d.]+" y="([\d.]+)"[^>]*>Measured', svg))
    assert len(ys) == 2                                           # the chart's box holds its axis words
    assert all(y <= b[k]["y"] + b[k]["h"] + .5 for y, k in zip(ys, ("cmp1", "cmp2")))
    assert b["check"]["y"] >= b["cmp1"]["y"] + b["cmp1"]["h"]      # the next row starts under the first chart


def test_the_circles_of_a_block_of_repeated_heads_are_snug():
    _, b = _boxes(STAGES)
    loose = copy.deepcopy(STAGES)
    del loose["steps"][0]["repeat_heads"]
    _, c = _boxes(loose)
    assert b["held"]["w"] < c["held"]["w"] - 1
    assert abs(b["held-copy"]["w"] - b["held"]["w"]) < .1


def test_a_row_fed_by_bracketed_inputs_starts_at_the_letters_line():
    for style in ("nature", "cell", "science"):
        r, b = _boxes(FEED, style)
        tops = min(float(y) for y in re.findall(r'<text class="sc-label[^"]*"[^>]* y="([\d.]+)"', r["svg"]))
        letter = b["panel-letter"]
        assert tops < letter["y"] + letter["h"] + 9, style        # no blank band under the letter
        assert b["bracket1"]["y"] >= 5 and b["bracket1"]["y"] + b["bracket1"]["h"] <= b["p1"]["y"] + 1
    assert E._x9_over_room({"brackets": [{"steps": ["a"], "side": "above"}]}, 12.0, {"a": 30.0, "b": 0.0}, 0.0) == 0
    assert E._x9_over_room({"brackets": [{"steps": ["b"], "side": "above"}]}, 12.0, {"a": 30.0, "b": 0.0}, 0.0) == 12
    assert E._x9_over_room({"brackets": [{"steps": ["a"], "side": "below"}]}, 12.0, {"a": 30.0}, 0.0) == 12


def test_specs_read_as_themselves_and_hold_at_every_size():
    for spec, style in ((DOSES, "science"), (STAGES, "science"), (FEED, "nature")):
        spec = copy.deepcopy(spec)
        if spec is not None and spec.get("timelines"):
            spec["timelines"][0]["axis_share"] = [{"t": 10, "at": .6}]
        first = render(copy.deepcopy(spec), style)
        again = render(copy.deepcopy(first["spec"]), style)
        assert again["spec"] == first["spec"] and again["svg"] == first["svg"]
        for preset in ("single", "double"):
            for scale in (.8, 1.0, 1.3, 1.6):
                q = copy.deepcopy(spec)
                q["size"] = {"preset": preset, "scale": scale}
                for st in (style, "conjecture", "line"):
                    out = render(q, st)
                    assert out["problems"] == [], (preset, scale, st, out["problems"])
    assert len(P.guide("experiment")) < 20000
