"""Round 9: the free panel of an abstract: a scene's foot clear above a long statistic arrow, a placed entity
beside self-arranged ones, a chart with tick values and a ticked colour key that keeps clear of its neighbours,
rows whose words give way before they touch a figure."""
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


def _scenes(at=None, **top):
    scene = {"glyph": "vignette", "label": "", "size": 4}
    small = dict(scene, id="small", size=2, pose={"scene": "play", "backdrop": False})
    if at:
        small["at"] = at
    ents = [dict(scene, id="tank", pose={"scene": "park"}),
            {"id": "first", "stat": "94.4%", "range": "(93.2%\u201395.4%)", "heading": "Reporter on",
             "note": "Larvae that light up\nafter the pulse", "color": "#EE6C5A"},
            dict(scene, id="dish", pose={"scene": "home"}),
            {"id": "second", "stat": "72.1%", "range": "(36.6%\u201389.3%)", "heading": "Clock entrained",
             "note": "Organoids in phase with\nthe light cycle", "color": "#EE6C5A"},
            small,
            {"id": "both", "heading": "Wnt response", "note": "By dose, in every\norganoid line",
             "color": "#EE6C5A",
             "stats": [{"value": "26.0%", "range": "(14.0%\u201336.2%)", "caption": "One dose"},
                       {"value": "71.7%", "range": "(68.6%\u201374.6%)", "caption": "Two doses"}]}]
    s = {"kind": "abstract", "arrangement": "flow", "panel_style": "none", "legend": False, "compact": True,
         "size": {"preset": "double"},
         "panels": [{"id": "p", "title": "", "diagram": {"entities": ents, "relations": []}}]}
    s.update(top)
    return s


def _long_arrow(r):
    """The second row's arrow: (x0, y, x1) of its line."""
    d = re.search(r'class="sc-stat-arrow"><path d="M([-\d.]+),([-\d.]+) L([-\d.]+),', _group(r["svg"], "both"))
    return float(d.group(1)), float(d.group(2)), float(d.group(3))


@pytest.mark.parametrize("style", ("nature", "science"))
@pytest.mark.parametrize("scale", (.8, 1.0, 1.3, 1.6))
def test_every_scene_stands_clear_above_the_long_arrow(style, scale):
    r = render(_scenes(size={"preset": "double", "scale": scale}), style)
    assert not r["problems"]
    x0, ay, x1 = _long_arrow(r)
    b = r["boxes"]
    sub = b["first"]["h"] / 12                       # (about the small type's size)
    for k in ("tank", "dish", "small"):
        foot = b[k]["y"] + b[k]["h"]
        assert foot < ay - sub, k                    # a clear gap, more than the arrowhead's half width
    # the arrow is not cut short: it runs on beneath the small scene
    assert x1 > b["small"]["x"] + b["small"]["w"] * .1
    # and the small scene still stands under the last statistic of the first row
    assert b["small"]["y"] >= b["second"]["y"] + b["second"]["h"] - .5


def test_one_placed_entity_keeps_its_place_and_the_rest_arrange():
    r0 = render(_scenes(), "science")
    r1 = render(_scenes(at=[.9, .45]), "science")
    assert not r1["problems"]
    b0, b1 = r0["boxes"], r1["boxes"]
    for k in ("tank", "first", "dish", "second", "both"):        # the others stand where they stood
        assert abs(b0[k]["x"] - b1[k]["x"]) < .5 and abs(b0[k]["y"] - b1[k]["y"]) < .5, k
    assert abs(r1["h_pt"] - r0["h_pt"]) < 1                      # the page is no deeper
    p = b1["p"]
    mid = (b1["small"]["x"] + b1["small"]["w"] / 2, b1["small"]["y"] + b1["small"]["h"] / 2)
    assert abs(mid[1] - b0["small"]["y"] - b0["small"]["h"] / 2) > 2          # it moved
    assert p["x"] + p["w"] * .8 < mid[0] < p["x"] + p["w"]
    assert render(r1["spec"], "science")["spec"] == r1["spec"]
    # placed words beside the arrangement too
    s = _scenes()
    s["panels"][0]["diagram"]["entities"].append({"id": "tag", "glyph": "text", "label": "n = 40", "at": [.5, .96]})
    r2 = render(s, "science")
    assert not r2["problems"] and abs(r2["boxes"]["first"]["x"] - b0["first"]["x"]) < .5


def _chart(size=1.0, flag_at=(.45, .6), **ch):
    chart = dict({"type": "heat", "x": "% reporter cells", "y": "% organoids in phase", "title": "Growth rate",
                  "key": True, "ticks": {"x": [10, 30, 50, 70, 90], "y": [10, 30, 50, 70, 90],
                                         "key": [0.10, 0.05, 0, -0.05, -0.10, -0.15]}}, **ch)
    ents = [{"id": "fish", "glyph": "zebrafish", "label": "Larva", "at": [.15, .3]},
            {"id": "flag", "glyph": "text", "label": "Instant signal", "box": True, "at": list(flag_at)},
            {"id": "plot", "chart": chart, "at": [.82, .3], "size": size, "label": ""},
            {"id": "t1", "glyph": "text", "label": "Zebrafish larvae of the reporter line\n(kept in the dark)",
             "align": "left"},
            {"id": "f1", "glyph": "zebrafish", "names": "H I", "label": "", "size": .9},
            {"id": "t2", "glyph": "text", "label": "Organoids entrained for 14 days\nthen released", "align": "left"},
            {"id": "f2", "glyph": "organoid", "names": "B C D E F G", "label": "", "size": .9}]
    d = {"h_mm": 42, "entities": ents, "relations": [],
         "rows": [{"y": .88, "of": ["t1", "f1", "t2", "f2"]}]}
    return {"kind": "abstract", "arrangement": "bands", "panel_style": "none", "legend": False,
            "size": {"w_mm": 120}, "panels": [{"id": "p", "title": "", "diagram": d}]}


@pytest.mark.parametrize("style", STYLES)
def test_chart_with_tick_values_and_a_ticked_key(style):
    r = render(_chart(), style)
    assert not r["problems"]
    g = r["svg"][r["svg"].index('<g id="plot"'):]
    g = g[:g.index("</g></g>", g.index('id="plot-key"')) if 'id="plot-key"' in g else len(g)]
    assert 'class="sc-chart-ticks"' in g and 'id="plot-key" class="sc-el sc-chart-key"' in g
    for v in ("10", "30", "50", "70", "90"):
        assert f">{v}</text>" in g
    assert ">0.1</text>" in g and ">\u22120.1</text>" in g                  # the key's own values
    title = re.search(r'id="plot-title"[^>]*>(.*?)</text>', g).group(1)
    assert title.count("<tspan") == 2 and "Growth" in title and "rate" in title      # two lines
    xname = re.search(r'id="plot-x"[^>]*>(.*?)</text>', g).group(1)
    assert "<tspan" not in xname and "% reporter cells" in xname                      # one line
    # about twice the area of the plain chart at the same size
    plain = render(_chart(ticks=None, key=False), style)
    a1 = r["boxes"]["plot"]["w"] * r["boxes"]["plot"]["h"]
    a0 = plain["boxes"]["plot"]["w"] * plain["boxes"]["plot"]["h"]
    assert 1.15 < a1 / a0 < 2.8
    # in millimetres at the 120 mm page: the plot with its values and key about 30 x 19 (the original's plot
    # with its tick values is about 22 x 17)
    k = r["w_mm"] / r["w_pt"]
    if style != "cell":
        assert 26 < r["boxes"]["plot"]["w"] * k < 40 and 15 < r["boxes"]["plot"]["h"] * k < 24
    assert next(c for c in r["checks"] if c["id"] == "text_size")["level"] != "fail"
    assert render(r["spec"], style)["spec"] == r["spec"]


def test_chart_ticks_normalise():
    out, _ = SPEC.normalize(_chart())
    ch = next(e for e in out["panels"][0]["diagram"]["entities"] if e["id"] == "plot")["chart"]
    assert ch["ticks"]["x"] == ["10", "30", "50", "70", "90"] and ch["ticks"]["key"][-1] == "\u22120.15"
    assert ch["key"] is True
    bad, _ = SPEC.normalize(_chart(ticks={"x": "many", "y": [None, {}]}))
    ch = next(e for e in bad["panels"][0]["diagram"]["entities"] if e["id"] == "plot")["chart"]
    assert "ticks" not in ch
    alt, _ = SPEC.normalize(_chart(ticks=None, key={"ticks": [1, 0, -1]}))
    ch = next(e for e in alt["panels"][0]["diagram"]["entities"] if e["id"] == "plot")["chart"]
    assert ch["key"] is True and ch["ticks"] == {"key": ["1", "0", "\u22121"]}


def _hit(a, b):
    return min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"]) > .2 and \
        min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"]) > .2


@pytest.mark.parametrize("size", (1.0, 1.3))
def test_large_chart_keeps_clear_of_a_flag_or_says_so(size):
    # the flag stands where the chart would reach: the chart moves clear of it
    r = render(_chart(size=size, flag_at=(.66, .62)), "science")
    assert not r["problems"]
    if _hit(r["boxes"]["plot"], r["boxes"]["flag"]):
        assert any('"plot"' in n and '"flag"' in n for n in r["notes"])
    else:
        assert not any('"plot"' in n for n in r["notes"])
    # no way round (the panel is hardly taller than the chart, words at both sides): the result says so
    s = _chart(size=1.5, flag_at=(.82, .5))
    d = s["panels"][0]["diagram"]
    d.update(h_mm=24, rows=[])
    d["entities"] = [e for e in d["entities"] if e["id"] in ("plot", "flag")] + [
        {"id": "wide", "glyph": "text", "label": "A long line of words set right across the panel's middle",
         "at": [.5, .5]}]
    r = render(s, "science")
    assert (_hit(r["boxes"]["plot"], r["boxes"]["flag"]) or _hit(r["boxes"]["plot"], r["boxes"]["wide"])) \
        and any('"plot"' in n for n in r["notes"])


@pytest.mark.parametrize("style", STYLES)
@pytest.mark.parametrize("scale", (.8, 1.0, 1.3, 1.6))
def test_row_keeps_a_gap_between_words_and_figures(style, scale):
    s = _chart()
    s["size"]["scale"] = scale
    r = render(s, style)
    assert not r["problems"]
    b = r["boxes"]
    ids = ("t1", "f1", "t2", "f2")
    gaps = [b[k2]["x"] - (b[k1]["x"] + b[k1]["w"]) for k1, k2 in zip(ids, ids[1:])]
    assert min(gaps) > 1.0, gaps                                  # nothing abuts
    assert b["t1"]["x"] >= b["p"]["x"] - .5


def test_guide_names_the_round_9_fields():
    g = SPEC.guide("abstract")
    assert len(g) < 20000
    for word in ("ticks? {x: [10, 50, 90], y, key}", 'one given\n"at" keeps that place'):
        assert word in g, word
