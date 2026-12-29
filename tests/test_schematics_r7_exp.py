"""Schematics, experiment designs: headings in one row along the top beside a column of inputs, inputs that
share an arrow, a rising series of stage drawings under an axis, a bracket over the arrows' words, a drawing as
a small cluster, sizes that reach the drawings of a stage's row, boxes that wrap to stand clear, dark block
arrows with the time over them, and upright dose marks of two kinds that interlock."""

import copy
import re
import xml.etree.ElementTree as ET

import pytest

from benchanalyst.schematics import spec as P
from benchanalyst.schematics.render import render

STYLES = ("nature", "cell", "science")

SORT = {"kind": "experiment", "size": {"preset": "double"}, "headings": "bar",
        "sources": [{"label": "Fin clip", "detail": "(n = 12)", "glyph": "zebrafish", "gather": "up"},
                    {"label": "Larva", "detail": "(n = 40)", "gather": "up"},
                    {"label": "Organoid", "detail": "(n = 8)", "glyph": "organoid"},
                    {"label": "Culture", "detail": "(n = 6)", "glyph": "dish", "gather": "low"},
                    {"label": "Frozen stock", "detail": "(n = 3)", "gather": "low"}],
        "steps": [{"id": "sort", "label": "Sorting", "glyph": "sorter_side", "detail": "4 subsets",
                   "outputs": ["GFP+", "GFP-"], "size": 1.3},
                  {"id": "grow", "label": "Expansion", "glyph": "plate_tilted", "detail": "96 single-cell clones"},
                  {"id": "seq", "label": "Sequencing", "glyph": "helix_reads", "detail": "30x per clone"}]}

SERIES = {"kind": "experiment", "size": {"preset": "double"}, "numbering": "none", "compact": True,
          "steps": [{"id": "esc", "label": "Stem cells", "glyph": "dish", "branches": [
              [{"id": "a", "label": "Reporter line", "glyph": "none"},
               {"id": "ca", "label": "", "glyph": "round_cell", "color": "red", "arrow": "Wnt, 2 days", "count": 3}],
              [{"id": "b", "label": "Control line", "glyph": "none"},
               {"id": "cb", "label": "", "glyph": "round_cell", "color": "blue", "arrow": "medium", "count": 3}]]}],
          "brackets": [{"id": "pre", "steps": ["ca", "cb"], "label": "Pre-treatment", "detail": "1 to 14 days",
                        "side": "above", "span": "arrows"}],
          "timeline": {"unit": "day", "axis": {"style": "chevrons"}, "align": "middle", "share": 0.7,
                       "events": [{"t": 0, "t_end": 2, "label": "Static culture", "side": "above", "glyph": "well",
                                   "size": 2.4},
                                  {"t": 0, "label": "", "glyph": "morula", "side": "below", "size": 1.2},
                                  {"t": 1, "label": "E5.0", "glyph": "egg_cylinder", "side": "below", "size": 2.0},
                                  {"t": 2, "label": "E6.5", "glyph": "egg_cylinder", "side": "below", "size": 2.6},
                                  {"t": 3, "label": "E7.5", "glyph": "gastrula", "side": "below", "size": 3.0},
                                  {"t": 4, "label": "E8.0", "glyph": "headfold_embryo", "side": "below",
                                   "size": 2.2, "tall": 1.4},
                                  {"t": 5, "label": "E8.5", "glyph": "headfold_embryo", "side": "below",
                                   "size": 4.6, "tall": 1.4}]}}

DOSES = {"kind": "experiment", "size": {"preset": "double"},
         "groups": [{"id": "g1", "label": "Group 1", "detail": "Drug A (n=5)"},
                    {"id": "g2", "label": "Group 2", "detail": "Drug B (n=5)"},
                    {"id": "g3", "label": "Group 3", "detail": "A + B (n=5)"}],
         "timeline": {"unit": "week", "label_format": "{t}", "lanes": True, "lane_style": "thin", "pack": True,
                      "marks": "tall", "ticks": [11, 12],
                      "events": [{"t": 0, "label": "Infection"}, {"t": 10, "label": "Treatment"},
                                 {"t": 20, "label": "Stop"}]
                      + [{"id": f"a{t}", "t": t, "groups": ["g1", "g3"], "marker": "up", "inside": d, "label": ""}
                         for t, d in ((10, "25"), (11, "50"), (12, "75"), (13, "100"))]
                      + [{"id": f"b{t}", "t": t, "groups": ["g2", "g3"], "marker": "down", "label": "",
                          "color": "#555555"} for t in (11, 12)]}}


def _ok(r):
    assert not r["problems"], r["problems"]


def _g(svg, eid):
    """The whole group with that id (with the groups inside it), as text."""
    root = ET.fromstring(svg)
    el = next(e for e in root.iter() if e.get("id") == eid)
    return re.sub(r"</?ns0:", lambda m: m.group(0).replace("ns0:", ""), ET.tostring(el, encoding="unicode"))


def test_heading_bars_run_in_one_row_along_the_top_beside_the_sources():
    for style in STYLES:
        r = render(SORT, style)
        _ok(r)
        bars = [float(y) for y in re.findall(r'class="sc-heading-bar" x="[\d.]+" y="([\d.]+)"', r["svg"])]
        assert len(bars) == 3 and max(bars) - min(bars) < .01
        b = r["boxes"]
        first = min(v["y"] for k, v in b.items() if k in ("fin-clip", "larva", "organoid", "culture", "frozen-stock"))
        assert bars[0] <= first + .5                       # level with the top of the column of sources
        assert bars[0] < b["sort"]["y"] - 20               # and well over the drawing, not on it
    each = render(dict(SORT, heading_row="step"), "nature")
    _ok(each)
    ys = [float(y) for y in re.findall(r'class="sc-heading-bar" x="[\d.]+" y="([\d.]+)"', each["svg"])]
    top = [float(y) for y in re.findall(r'class="sc-heading-bar" x="[\d.]+" y="([\d.]+)"',
                                        render(SORT, "nature")["svg"])]
    assert min(ys) > min(top) + 10                          # "step": each over its own drawing, as before
    assert P.normalize(dict(SORT, headings_at="top"))[0]["heading_row"] == "top"
    assert P.normalize(dict(SORT, heading_row="diagonal"))[1]


def test_sources_with_one_gather_word_share_one_arrow():
    r = render(SORT, "nature")
    _ok(r)
    assert _g(r["svg"], "sort-arrow").count("marker-end") == 3          # upper pair, the middle one, lower pair
    loose = copy.deepcopy(SORT)
    for s in loose["sources"]:
        s.pop("gather", None)
    assert _g(render(loose, "nature")["svg"], "sort-arrow").count("marker-end") == 5
    s, notes = P.normalize(SORT)
    assert [x.get("gather") for x in s["steps"][:5]] == ["up", "up", None, "low", "low"] and not notes
    assert P.normalize(dict(SORT, steps=[dict(SORT["steps"][0], gather="x")] + SORT["steps"][1:]))[1]


def test_a_detail_keeps_one_line_and_outlet_names_are_set_at_the_label_size():
    r = render(SORT, "nature")
    _ok(r)
    grow = _g(r["svg"], "grow")
    assert "96 single-cell clones" in grow                 # not broken over two lines beside short neighbours
    out = re.search(r'<text class="sc-label sc-outlet"[^>]*font-size="([\d.]+)"', r["svg"]).group(1)
    lab = re.search(r'<text[^>]*id="lbl-fin-clip"[^>]*font-size="([\d.]+)"', r["svg"]).group(1)
    assert float(out) == float(lab)
    sm = render(dict(SORT, arrow_labels="small"), "nature")
    assert float(re.search(r'sc-outlet"[^>]*font-size="([\d.]+)"', sm["svg"]).group(1)) < float(lab)
    big = render(SORT, "nature")["boxes"]["sort"]
    plain = render(dict(SORT, steps=[dict(SORT["steps"][0], size=1)] + SORT["steps"][1:]), "nature")["boxes"]["sort"]
    assert big["w"] > plain["w"] * 1.1                     # a step's drawing larger where asked


def test_a_rising_series_of_stages_stands_taller_than_a_day_is_wide():
    s, notes = P.normalize(SERIES)
    ev = {e["label"]: e for e in s["timeline"]["events"]}
    assert ev["E8.5"]["size"] == 4.6 and ev["E8.5"]["tall"] == 1.4 and s["timeline"]["align"] == "middle"
    assert not notes
    assert P.normalize({"kind": "experiment", "timeline": {"events": [{"t": 0, "glyph": "embryo", "size": 9}]}})[1]
    for style in STYLES:
        r = render(SERIES, style)
        _ok(r)
        b = r["boxes"]
        series = [b[i] for i in ("e5-0", "e6-5", "e7-5", "e8-0", "e8-5")]
        day = series[1]["x"] + series[1]["w"] / 2 - (series[0]["x"] + series[0]["w"] / 2)
        assert series[-1]["h"] > 1.15 * day                # taller than a day is wide
        assert series[-1]["h"] > series[-2]["h"] > series[0]["h"]       # and the series rises
        for p, q in zip(series, series[1:]):
            assert p["x"] + p["w"] <= q["x"] + .6          # neighbours never overlap
        mids = [x["y"] + x["h"] / 2 for x in series]
        assert max(mids) - min(mids) < 1                   # centred on one line
        assert series[-1]["x"] + series[-1]["w"] <= r["w_pt"]
        assert b["static-culture"]["h"] > day              # the device over the axis as a larger drawing
    hung = copy.deepcopy(SERIES)
    hung["timeline"].pop("align")
    hb = render(hung, "cell")["boxes"]
    assert abs(hb["e5-0"]["y"] - hb["e8-5"]["y"]) < 1       # left out: hung from the axis, as before


def test_a_bracket_stands_over_the_arrows_words_with_a_second_line_inside():
    for style in STYLES:
        r = render(SERIES, style)
        _ok(r)
        b = r["boxes"]
        pre = b["pre"]
        assert pre["x"] + pre["w"] <= b["ca"]["x"] + 1      # over the arrows, not over the cells
        assert b["a"]["x"] + b["a"]["w"] < pre["x"] + pre["w"] / 2 < b["ca"]["x"]
        assert 'id="lbl-pre-detail"' in r["svg"] and "1 to 14 days" in _g(r["svg"], "pre")
    s, notes = P.normalize(SERIES)
    assert s["brackets"][0]["span"] == "arrows" and s["brackets"][0]["detail"] == "1 to 14 days" and not notes
    assert P.normalize(dict(SERIES, brackets=[dict(SERIES["brackets"][0], span="sideways")]))[1]
    over = copy.deepcopy(SERIES)
    over["brackets"][0].pop("span")
    ob = render(over, "cell")["boxes"]
    assert ob["pre"]["x"] + ob["pre"]["w"] > ob["ca"]["x"] + 1          # left out: over the steps, as before


def test_a_step_is_drawn_as_a_small_cluster():
    r = render(SERIES, "cell")
    _ok(r)
    assert _g(r["svg"], "ca").count("sc-glyph-round_cell") >= 3
    one = copy.deepcopy(SERIES)
    one["steps"][0]["branches"][0][1].pop("count")
    assert P.normalize(SERIES)[0]["steps"][2]["count"] == 3
    assert "count" not in P.normalize(one)[0]["steps"][2]


STAGE = {"kind": "experiment", "size": {"preset": "double"}, "numbering": "circle", "steps": [
    {"id": "fit", "label": "Fit the clock model", "chain": [
        {"id": "data", "label": "Traces\n(120)", "glyph": "none", "shape": "circle"},
        {"id": "net", "glyph": "neural_net", "detail": "(trained)"},
        {"id": "cmp", "glyph": "scatter_pair", "label": "Compare:", "label_side": "above", "size": 2.0,
         "pose": {"x": "Measured", "y": "Predicted"}}]},
    {"id": "use", "label": "Predict the period", "glyph": "line_plot"}]}


def test_size_and_pose_reach_the_drawing_of_a_small_step_in_a_stage():
    for style in STYLES:
        r = render(STAGE, style)
        _ok(r)
        small = render({**STAGE, "steps": [{**STAGE["steps"][0], "chain": [
            dict(c, size=1) if c["id"] == "cmp" else c for c in STAGE["steps"][0]["chain"]]}, STAGE["steps"][1]]},
            style)
        assert r["boxes"]["cmp"]["w"] > 1.7 * small["boxes"]["cmp"]["w"]
        assert r["boxes"]["cmp"]["h"] > 1.7 * small["boxes"]["cmp"]["h"]
        assert r["h_pt"] > small["h_pt"]                    # the stage's row is as tall as its largest drawing
        assert "Measured" in _g(r["svg"], "cmp") or "Measured" in r["svg"]
    assert P.normalize(STAGE)[0]["steps"][0]["chain"][2]["size"] == 2.0


BOXES = {"kind": "experiment", "size": {"preset": "double"},
         "timeline": {"unit": "day", "boxes": True, "ticks": [7, 14, 21],
                      "events": [{"t": -14, "label": "Genotype confirmed", "side": "below"},
                                 {"t": -11, "label": "Tank transfer and feeding", "side": "below"},
                                 {"t": -8, "label": "Fin clip", "side": "below"},
                                 {"t": 0, "label": "Heat shock", "side": "above"},
                                 {"t": 0, "t_end": 28, "label": "Imaging every day", "side": "below"}]}}


def test_boxes_that_would_butt_wrap_their_words_and_stand_clear():
    for style in STYLES:
        r = render(BOXES, style)
        _ok(r)
        b = r["boxes"]
        row = [b[i] for i in ("genotype-confirmed", "tank-transfer-and-feeding", "fin-clip")]
        for p, q in zip(row, row[1:]):
            assert q["x"] - (p["x"] + p["w"]) >= 2          # clear of each other, without a line break by hand
        assert _g(r["svg"], "tank-transfer-and-feeding").count("<tspan") >= 2      # its own words wrapped


FLOW = {"kind": "experiment", "size": {"preset": "double"}, "arrows": "block", "arrow_tone": "dark",
        "arrow_label_side": "above", "arrow_labels": "label",
        "steps": [{"id": "inf", "label": "Infect the culture", "glyph": "none"},
                  {"id": "drug", "label": "Add the library", "glyph": "well_plate", "arrow": "1 hour"},
                  {"id": "img", "label": "Stain and image", "glyph": "micrograph_pair", "arrow": "4 days",
                   "size": 1.8}]}


def test_block_arrows_are_dark_with_the_time_over_them():
    s, notes = P.normalize(FLOW)
    assert (s["arrow_tone"], s["arrow_label_side"]) == ("dark", "above") and not notes
    assert P.normalize(dict(FLOW, arrow_tone="rainbow"))[1] and P.normalize(dict(FLOW, arrow_label_side="left"))[1]
    for style in STYLES:
        r = render(FLOW, style)
        _ok(r)
        g = _g(r["svg"], "drug-arrow")
        assert "sc-block-arrow" in g
        d = re.search(r'<path d="M([^"]+)Z"', g).group(1)
        ys = [float(v) for v in d.replace("L", " ").replace(",", " ").split()][1::2]
        ty = float(re.search(r'<text[^>]*id="lbl-drug-arrow"[^>]* y="([\d.]+)"', g).group(1))
        assert ty < min(ys)                                 # the words stand over the arrow
        size = float(re.search(r'<text[^>]*id="lbl-drug-arrow"[^>]*font-size="([\d.]+)"', g).group(1))
        lab = float(re.search(r'<text[^>]*id="lbl-inf"[^>]*font-size="([\d.]+)"', r["svg"]).group(1))
        assert size == lab                                  # at the label size
        pale = _g(render({k: v for k, v in FLOW.items() if k not in ("arrow_tone", "arrow_label_side")}, style)["svg"],
                  "drug-arrow")
        fill = re.search(r'fill="(#[0-9A-Fa-f]{6})"', g).group(1)
        fill0 = re.search(r'fill="(#[0-9A-Fa-f]{6})"', pale).group(1)
        assert sum(int(fill[i:i + 2], 16) for i in (1, 3, 5)) < sum(int(fill0[i:i + 2], 16) for i in (1, 3, 5))


def _mark_xs(svg, eid):
    """The x of the apex (the point that is not on the base) of a triangle mark."""
    d = re.search(r'<path d="M([^"]+) Z"', _g(svg, eid)).group(1)
    pts = [tuple(float(v) for v in p.split(",")) for p in d.replace("L", " ").split()]
    return sum(x for x, _ in pts) / 3, max(x for x, _ in pts) - min(x for x, _ in pts), \
        max(y for _, y in pts) - min(y for _, y in pts)


def test_upright_dose_marks_of_two_kinds_interlock_and_line_up_across_lanes():
    assert P.normalize(DOSES)[0]["timeline"]["marks"] == "tall"
    assert P.normalize(dict(DOSES, timeline=dict(DOSES["timeline"], marks="zigzag")))[1]
    for style in STYLES:
        r = render(DOSES, style)
        _ok(r)
        up11, w, h = _mark_xs(r["svg"], "a11-g3")
        up12 = _mark_xs(r["svg"], "a12-g3")[0]
        dn11 = _mark_xs(r["svg"], "b11-g3")[0]
        assert .8 < w / h < 1.25                             # upright: about as wide as tall
        assert abs(dn11 - (up11 + up12) / 2) < .6            # the second kind stands in the gap after its tick
        assert abs(_mark_xs(r["svg"], "b11-g2")[0] - dn11) < .01          # and keeps that place in every lane
        assert up12 - up11 >= w                              # the marks of one kind never overlap
    wide = render(dict(DOSES, timeline={k: v for k, v in DOSES["timeline"].items() if k != "marks"}), "science")
    _ok(wide)
    _, w0, h0 = _mark_xs(wide["svg"], "a11-g1")
    assert w0 / h0 > 1.25                                    # left out: the wide marks, as before


@pytest.mark.parametrize("spec", [SORT, SERIES, STAGE, BOXES, FLOW, DOSES])
def test_the_new_fields_are_safe_at_any_scale_and_read_back_as_themselves(spec):
    r0 = render(spec, "nature")
    again = render(r0["spec"], "nature")
    assert again["spec"] == r0["spec"] and again["svg"] == r0["svg"]
    for preset in ("single", "double"):
        for scale in (.8, 1.0, 1.3, 1.6):
            for style in ("nature", "cell", "science"):
                r = render(dict(copy.deepcopy(spec), size={"preset": preset, "scale": scale}), style)
                assert not r["problems"], (preset, scale, style, r["problems"])


def test_the_guide_says_how_to_ask_for_them():
    g = P.guide("experiment")
    for word in ('"heading_row"', '"gather"', '"tall"', '"align": "middle"', '"span": "arrows"', '"count": 3',
                 '"arrow_tone"', '"arrow_label_side"', '"marks": "tall"', "0.5-5"):
        assert word in g, word
    assert len(g) < 16000
