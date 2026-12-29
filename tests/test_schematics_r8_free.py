"""Round 8: the free panel of an abstract: statistics with their unit sign small, scenes and statistics set in
their declared order, a relation's larger arrowhead, a line that ends on a turned rod, rows that space themselves,
a chart's colour key, a drawing in the headline, the map under the panels raised close to them."""
import re

import pytest

from benchanalyst.schematics import spec as SPEC
from benchanalyst.schematics.render import render

STYLES = ("cell", "nature", "science")


def _group(svg, eid):
    m = re.search(rf'<g id="{re.escape(eid)}"[^>]*>', svg)
    assert m, eid
    nxt = re.search(r'<(g|rect|path) id="[^"]*" class="sc-el', svg[m.end():])
    return svg[m.start():m.end() + (nxt.start() if nxt else len(svg))]


def _scenes(**top):
    """Two scenes and what was measured between them, no coordinates."""
    scene = {"glyph": "vignette", "label": "", "size": 4}
    ents = [dict(scene, id="tank", pose={"scene": "park"}),
            {"id": "first", "stat": "94.4%", "range": "(93.2%\u201395.4%)", "heading": "Reporter on",
             "note": "Larvae that light up\nafter the pulse", "color": "#EE6C5A"},
            dict(scene, id="dish", pose={"scene": "home"}),
            {"id": "second", "stat": "72.1%", "range": "(36.6%\u201389.3%)", "heading": "Clock entrained",
             "note": "Organoids in phase", "color": "#EE6C5A"},
            dict(scene, id="small", size=2, pose={"scene": "play", "backdrop": False}),
            {"id": "both", "heading": "Wnt response", "note": "By dose", "color": "#EE6C5A",
             "stats": [{"value": "26.0%", "range": "(14.0%\u201336.2%)", "caption": "One dose"},
                       {"value": "71.7%", "range": "(68.6%\u201374.6%)", "caption": "Two doses"}]}]
    s = {"kind": "abstract", "arrangement": "flow", "panel_style": "none", "legend": False,
         "size": {"preset": "double"},
         "panels": [{"id": "p", "title": "", "diagram": {"entities": ents, "relations": []}}]}
    s.update(top)
    return s


@pytest.mark.parametrize("style", STYLES)
def test_statistics_and_scenes_place_themselves(style):
    r = render(_scenes(), style)
    assert not r["problems"]
    b = r["boxes"]
    # the declared order, left to right; the second row starts under the first statistic
    assert b["tank"]["x"] < b["first"]["x"] < b["dish"]["x"] < b["second"]["x"]
    assert abs(b["both"]["x"] - b["first"]["x"]) < 1 and b["both"]["y"] > b["first"]["y"] + b["first"]["h"]
    # the small last scene stands under the last statistic of the first row, at the right
    assert b["small"]["y"] > b["second"]["y"] and b["small"]["x"] + b["small"]["w"] > b["second"]["x"]
    # nothing leaves the page, and the first scene runs out toward its left edge
    for k in ("tank", "first", "dish", "second", "small", "both"):
        assert b[k]["x"] >= -.5 and b[k]["x"] + b[k]["w"] <= r["w_pt"] + .5, k
        assert b[k]["y"] >= 0 and b[k]["y"] + b[k]["h"] <= r["h_pt"] + .5, k
    assert b["tank"]["x"] < r["w_pt"] * .03
    # the scenes are large: each at least a fifth of the page's width
    assert b["tank"]["w"] > r["w_pt"] * .2 and b["dish"]["w"] > r["w_pt"] * .2
    # shallow: a strip, not a square (Cell's page keeps its own shape)
    assert style == "cell" or r["h_pt"] < r["w_pt"] * .55


def test_statistic_block_markup_and_small_unit():
    r = render(_scenes(), "science")
    g = _group(r["svg"], "first")
    assert 'class="sc-el sc-item sc-stat-block"' in g and 'class="sc-stat-arrow"' in g
    assert 'id="lbl-first-stat"' in g and 'id="first-heading"' in g and 'id="first-range"' in g
    num = re.search(r'<text class="sc-label" id="lbl-first-stat"[^>]*font-size="([\d.]+)"[^>]*>94\.4<tspan '
                    r'class="sc-stat-unit"[^>]*font-size="([\d.]+)"[^>]*>%</tspan>', g)
    assert num and abs(float(num.group(2)) / float(num.group(1)) - .5) < .02
    both = _group(r["svg"], "both")
    assert 'id="lbl-both-stat"' in both and 'id="lbl-both-stat-2"' in both and 'id="both-caption-2"' in both
    # display type: the type check does not count it
    assert next(c for c in r["checks"] if c["id"] == "text_size")["level"] == "ok"
    assert next(c for c in r["checks"] if c["id"] == "overlap")["level"] == "ok"


def test_statistic_normalises_and_reads_as_itself():
    out, _ = SPEC.normalize(_scenes())
    e = {q["id"]: q for q in out["panels"][0]["diagram"]["entities"]}
    assert e["first"]["glyph"] == "text" and e["first"]["stat"] is True and e["first"]["label"] == "94.4%"
    assert e["first"]["block"]["heading"] == "Reporter on" and e["first"]["block"]["arrow"] is True
    assert [s["value"] for s in e["both"]["block"]["stats"]] == ["26.0%", "71.7%"]
    r = render(_scenes(), "science")
    r2 = render(r["spec"], "science")
    assert r2["spec"] == r["spec"] and r2["boxes"] == r["boxes"]
    # a statistic that is only words stays words; "unit": false keeps the sign at full size
    s = _scenes()
    s["panels"][0]["diagram"]["entities"] = [
        {"id": "n", "glyph": "text", "label": "38%", "stat": True, "at": [.3, .5]},
        {"id": "m", "glyph": "text", "label": "38%", "stat": True, "unit": False, "at": [.7, .5]}]
    r = render(s, "science")
    assert not r["problems"]
    assert "sc-stat-unit" in _group(r["svg"], "n") and "sc-stat-unit" not in _group(r["svg"], "m")
    assert render(r["spec"], "science")["spec"] == r["spec"]


@pytest.mark.parametrize("preset", ("single", "double"))
@pytest.mark.parametrize("scale", (.8, 1.0, 1.3, 1.6))
def test_scenes_and_statistics_at_every_scale(preset, scale):
    r = render(_scenes(size={"preset": preset, "scale": scale}), "science")
    assert not r["problems"]
    b = r["boxes"]
    for k in ("first", "second", "both"):
        assert b[k]["x"] >= 0 and b[k]["x"] + b[k]["w"] <= r["w_pt"] + .5, k
    assert b["both"]["y"] + b["both"]["h"] <= r["h_pt"] + .5


def _pair(**rel):
    d = {"aspect": .4, "entities": [
        {"id": "a", "glyph": "ligand", "at": [.15, .3], "label": "Wnt"},
        {"id": "rod", "glyph": "actin", "at": [.7, .55], "angle": -70, "size": 1.6, "label": "",
         "pose": {"style": "rod"}}],
        "relations": [dict({"id": "r", "from": "a", "to": "rod", "bend": 0}, **rel)]}
    return {"kind": "abstract", "arrangement": "flow", "legend": False,
            "panels": [{"id": "p", "title": "Binding", "diagram": d}]}


@pytest.mark.parametrize("style", STYLES)
def test_relation_head_size(style):
    r0, r1 = render(_pair(), style), render(_pair(head=2.5), style)
    assert not r1["problems"]
    m0 = re.search(r'marker-end="url\(#([^)]+)\)"', _group(r0["svg"], "r")).group(1)
    m1 = re.search(r'marker-end="url\(#([^)]+)\)"', _group(r1["svg"], "r")).group(1)
    assert m1 == m0 + "-h250"

    def width(svg, mid):
        return float(re.search(rf'<marker id="{re.escape(mid)}"[^>]*markerWidth="([\d.]+)"', svg).group(1))
    assert abs(width(r1["svg"], m1) / width(r0["svg"], m0) - 2.5) < .02
    out, _ = SPEC.normalize(_pair(head=2.5))
    assert out["panels"][0]["diagram"]["relations"][0]["head"] == 2.5
    assert "head" not in SPEC.normalize(_pair(head="big"))[0]["panels"][0]["diagram"]["relations"][0]
    assert render(r1["spec"], style)["spec"] == r1["spec"]


def test_relation_ends_on_a_turned_rod():
    r = render(_pair(), "nature")
    assert not r["problems"]
    d = re.search(r'<path d="M([-\d.]+),([-\d.]+)[^"]*?([-\d.]+),([-\d.]+)"', _group(r["svg"], "r"))
    ex, ey = float(d.group(3)), float(d.group(4))
    b = r["boxes"]["rod"]
    cx, cy = b["x"] + b["w"] / 2, b["y"] + b["h"] / 2
    # the rod runs steeply through the middle of its upright box: the line ends within a few points of the
    # rod's axis, well inside the box (not on the box's left edge)
    import math
    ux, uy = math.cos(math.radians(-70)), math.sin(math.radians(-70))
    off = abs((ex - cx) * -uy + (ey - cy) * ux)
    assert off < b["w"] * .25 and ex > b["x"] + b["w"] * .2


def _rows():
    ents = [{"id": "t1", "glyph": "text", "label": "Zebrafish larvae\n(reporter line)", "align": "left"},
            {"id": "f1", "glyph": "zebrafish", "label": "", "size": .9},
            {"id": "t2", "glyph": "text", "label": "Organoids\nfor 14 days", "align": "left"},
            {"id": "f2", "glyph": "organoid", "names": "B C D", "label": "", "size": .8},
            {"id": "plot", "chart": {"type": "heat", "x": "Dose", "y": "Response", "title": "Growth rate",
                                     "key": True}, "at": [.8, .3], "size": 1.1, "label": ""}]
    d = {"h_mm": 34, "entities": ents, "relations": [],
         "rows": [{"y": .8, "of": ["t1", "f1", "t2", "f2"], "x": [.04, 1]}]}
    return {"kind": "abstract", "arrangement": "bands", "panel_style": "none", "legend": False,
            "headline": "Reporter A lights up in the clock mutant", "headline_align": "left",
            "headline_figure": {"glyph": "zebrafish", "after": "Reporter", "color": "#1FA9A4"},
            "panels": [{"id": "p", "title": "", "diagram": d}]}


@pytest.mark.parametrize("style", STYLES)
def test_rows_space_themselves_and_chart_key(style):
    r = render(_rows(), style)
    assert not r["problems"]
    b = r["boxes"]
    xs = [(b[k]["x"], b[k]["x"] + b[k]["w"]) for k in ("t1", "f1", "t2", "f2")]
    assert all(a[1] <= c[0] + .5 for a, c in zip(xs, xs[1:]))          # in order, none on another
    mids = [b[k]["y"] + b[k]["h"] / 2 for k in ("t1", "f1", "t2", "f2")]
    assert max(mids) - min(mids) < 1                                      # one height
    assert xs[0][0] >= b["p"]["x"] and xs[-1][1] <= b["p"]["x"] + b["p"]["w"] + .5
    assert 'id="plot-key" class="sc-el sc-chart-key"' in r["svg"] and 'id="plot-title"' in r["svg"]
    assert render(r["spec"], style)["spec"] == r["spec"]


@pytest.mark.parametrize("style", STYLES)
def test_headline_left_with_a_drawing_in_the_line(style):
    r = render(_rows(), style)
    g = _group(r["svg"], "headline")
    assert "sc-headline-figure" in g and 'id="headline-text"' in g and 'id="headline-text-b"' in g
    first = re.search(r'<text class="sc-label" id="headline-text" x="([\d.]+)"[^>]*text-anchor="start"', g)
    second = re.search(r'<text class="sc-label" id="headline-text-b" x="([\d.]+)"', g)
    assert first and second and float(second.group(1)) > float(first.group(1))
    assert float(first.group(1)) < r["w_pt"] * .1                        # ranged left
    out, _ = SPEC.normalize(_rows())
    assert out["headline_align"] == "left" and out["headline_figure"]["glyph"] == "zebrafish"
    bad, _ = SPEC.normalize(dict(_rows(), headline_align="diagonal", headline_figure={"glyph": "no such thing"}))
    assert "headline_align" not in bad and "headline_figure" not in bad


def _under(**u):
    seq = dict({"tracks": [{"type": "genome", "label": "Locus", "length": 3000, "ruler": False,
                            "domains": [{"start": 100, "end": 1800, "label": "per1"},
                                        {"start": 1900, "end": 2800, "label": "GFP"}],
                            "sites": [{"at": 1850, "label": "T20"}]}]}, **u)
    d = {"h_mm": 16, "entities": [
        {"id": "a", "glyph": "organoid", "label": "Control", "label_side": "above", "at": [.2, .55], "size": 4},
        {"id": "b", "glyph": "organoid", "label": "Reporter", "label_side": "above", "at": [.5, .55], "size": 4}],
        "relations": []}
    return {"kind": "abstract", "arrangement": "flow", "panel_style": "none", "legend": False, "compact": True,
            "size": {"preset": "double"}, "panels": [{"id": "p", "title": "", "diagram": d}], "sequence": seq}


@pytest.mark.parametrize("style", ("nature", "science"))
def test_map_under_the_panels_lifted(style):
    r0, r1 = render(_under(), style), render(_under(lift=True), style)
    assert not r1["problems"]
    bar0, bar1 = r0["boxes"]["under--locus-per1"], r1["boxes"]["under--locus-per1"]
    band = r1["boxes"]["p"]
    assert bar1["y"] < bar0["y"] - 2 and r1["h_pt"] < r0["h_pt"] - 2       # nearer the band, a shallower page
    assert bar1["y"] >= band["y"] + band["h"] - .5                         # the bar itself stays under the band
    site = r1["boxes"]["under--locus-t20"]
    assert site["y"] < band["y"] + band["h"] + 6                           # what stands over the bar reaches the band
    out, _ = SPEC.normalize(_under(lift=True))
    assert out["under"]["lift"] is True
    assert SPEC.normalize(_under(lift=4))[0]["under"]["lift"] == 4.0
    assert "lift" not in SPEC.normalize(_under(lift="no"))[0]["under"]
    assert render(r1["spec"], style)["spec"] == r1["spec"]


def test_guide_names_the_new_fields():
    g = SPEC.guide("abstract")
    assert len(g) < 20000
    for word in ('stat: "94.4%"', "stats:", '"unit": false', "head? 2.5", '"rows"?', "key? true", "lift? true",
                 '"headline_align"?', '"headline_figure"?'):
        assert word in g, word
