"""Schematics, round 7: scenes, flows and bands of a graphical abstract. A drug named on a receptor; a flow with
no block arrows; a coloured line under a panel's title; a drawing that grows into its band while the page stays
square; coloured bold names; a caption on a short arrow; receptor-bearing members as large as plain cells; a bare
step mark beside its cell; open division marks; a scene that fills its slot; a cloud with short arrows toward
its targets; a member across the divide at its own place; a close-set page; lanes directly under the captions."""

import re

from benchanalyst.schematics import render
from benchanalyst.schematics import spec as P
from benchanalyst.schematics.svg import measure

STYLES = ("cell", "nature", "science")


def _tag(svg, eid):
    m = re.search(rf'<\w+ [^>]*\bid="{re.escape(eid)}"[^>]*>', svg)
    assert m, eid
    return m.group(0)


def _group(svg, eid):
    """The whole <g id=...> ... of a flat group (up to the first closing tag of a g that follows it)."""
    i = svg.index(_tag(svg, eid))
    return svg[i:svg.index("</g>", i)]


def _again(spec, style="cell"):
    r = render(spec, style)
    assert render(r["spec"], style)["spec"] == r["spec"]          # a saved spec reads as itself
    return r


CELLS = {"kind": "abstract", "arrangement": "flow", "size": {"preset": "abstract"}, "links": "none", "panels": [
    {"id": "a", "title": "Before", "step": 1, "items": [{"glyph": "zebrafish", "label": "Larva"}]},
    {"id": "b", "title": "After", "step": 2, "items": [{"glyph": "zebrafish", "label": "Adult"}]},
    {"id": "d1", "title": "Treated cell", "subtitle": "SIGNAL BLOCKED", "subtitle_color": "#3E8E4A", "items": [
        {"id": "cell", "glyph": "round_cell", "label": "Wnt receptor held shut", "size": 1.2, "receptors": [
            {"name": "FZD", "color": "#D2372F", "angle": "top left", "shape": "coil", "label": True,
             "drug": "Blocker-1"},
            {"name": "LRP", "color": "#3A8FD0", "angle": "top right", "shape": "y", "label": True},
            {"name": "ROR", "color": "#F0A030", "angle": "bottom right", "shape": "pair", "label": True,
             "drug": {"name": "Blocker-2", "color": "#333333"}}]}]}]}


def test_a_drug_is_named_on_its_receptor_and_a_flow_may_have_no_block_arrows():
    for style in STYLES:
        r = _again(CELLS, style)
        assert not r["problems"], (style, r["problems"])
        svg = r["svg"]
        recs = r["spec"]["panels"][2]["items"][0]["receptors"]
        assert recs[0]["drug"] is True and recs[0]["drug_name"] == "Blocker-1"
        assert recs[2]["drug"] == "#333333" and recs[2]["drug_name"] == "Blocker-2"
        for n, name in ((1, "Blocker-1"), (3, "Blocker-2")):
            assert f">{name}<" in _group(svg, f"cell-drug{n}")
            assert "sc-drug-name" in _tag(svg, f"cell-drug{n}")
        # the receptor's own name stands beside its stem, apart from the drug's name beyond the tip
        assert ">FZD<" in svg and ">ROR<" in svg and ">LRP<" in svg
        (dx, dy), (nx, ny) = (tuple(float(v) for v in re.search(r' x="([-\d.]+)" y="([-\d.]+)"',
                                                              _tag(svg, k)).groups())
                              for k in ("lbl-cell-drug1", "lbl-cell-drug1-of"))
        assert abs(dy - ny) > 5 or abs(dx - nx) > 20, (dx, dy, nx, ny)
        assert not [c for c in r["checks"] if c["id"] == "overlap" and c["level"] != "ok"]
        assert "sc-block" not in svg                         # no block arrow between the numbered panels
        assert r["spec"]["links"] == [] and r["spec"].get("arrows") == "none"
        assert ">SIGNAL BLOCKED<" in svg and _tag(svg, "sub-d1")
    with_arrows = render(dict(CELLS, links=None), "cell")
    assert with_arrows["svg"].count("sc-block") == 2
    empty = _again(dict(CELLS, links=[]), "cell")            # an empty list is "none" too, and stays so
    assert "sc-block" not in empty["svg"]
    # without arrows the panels stand closer
    assert empty["boxes"]["b"]["x"] - (empty["boxes"]["a"]["x"] + empty["boxes"]["a"]["w"]) < \
        with_arrows["boxes"]["b"]["x"] - (with_arrows["boxes"]["a"]["x"] + with_arrows["boxes"]["a"]["w"])


def _bands(size):
    return {"kind": "abstract", "arrangement": "bands", "band_style": "wash", "size": {"preset": "abstract"},
            "panels": [
                {"id": "wt", "title": "Wild type", "arrows": "none", "items": [
                    {"id": "w1", "glyph": "plant", "label": "", "pose": {"stage": "juvenile"}},
                    {"id": "w2", "glyph": "plant", "label": "", "size": size, "pose": {"stage": "flowering"}}]},
                {"id": "mut", "title": "Clock mutant", "arrows": "none", "items": [
                    {"id": "m1", "glyph": "protein", "label": "Clock factor", "bold": True,
                     "label_color": "#C2188B"},
                    {"id": "m2", "glyph": "proteasome", "label": "Proteasome", "weight": "bold"},
                    {"id": "m3", "glyph": "plant", "label": "Late flowering", "size": size,
                     "pose": {"stage": "bushy"}}]}],
            "links": [{"from": "w1", "to": "w2", "label": "Flowering"},
                      {"from": "m1", "to": "m2", "label": "Ubiquitin\n-independent"},
                      {"from": "m2", "to": "m3", "blocked": True, "label": "held"}]}


def test_an_enlarged_drawing_grows_into_its_band_and_the_page_stays_square():
    small, big = _again(_bands(1.5)), _again(_bands(2.6))
    for r in (small, big):
        assert not r["problems"], r["problems"]
        assert abs(r["h_mm"] - r["w_mm"]) < .5                 # the page is not grown for it
    band, plant = big["boxes"]["wt"], big["boxes"]["w2"]
    assert plant["h"] > small["boxes"]["w2"]["h"] * 1.25
    assert plant["h"] > band["h"] * .72                        # it stands beside the title, up the whole band
    assert plant["y"] >= band["y"] and plant["y"] + plant["h"] <= band["y"] + band["h"]
    assert plant["y"] < band["y"] + band["h"] * .2
    svg = big["svg"]
    lab = _tag(svg, "lbl-m1")
    assert 'font-weight="bold"' in lab and 'fill="#C2188B"' in lab
    assert 'font-weight="bold"' in _tag(svg, "lbl-m2")
    # the caption on the short arrow keeps between the two drawings it joins
    a, b = big["boxes"]["m1"], big["boxes"]["m2"]
    cap = _tag(svg, "lbl-link-m1-m2")
    x, size = float(re.search(r' x="([-\d.]+)"', cap).group(1)), float(re.search(r'font-size="([\d.]+)"', cap).group(1))
    half = measure("-independent", size) / 2
    assert x - half >= a["x"] + a["w"] - 1 and x + half <= b["x"] + 1
    assert not [c for c in big["checks"] if c["id"] == "overlap" and c["level"] != "ok"]
    for scale in (.8, 1.0, 1.3, 1.6):
        for preset in ("single", "double", "abstract"):
            r = render(dict(_bands(2.4), size={"preset": preset, "scale": scale}), "cell")
            assert not r["problems"], (preset, scale, r["problems"])
            p = r["boxes"]["m3"]
            assert p["y"] > 0 and p["y"] + p["h"] < r["h_pt"] and p["x"] + p["w"] < r["w_pt"]


FOLLICLE = {"kind": "abstract", "arrangement": "bands", "size": {"preset": "single", "scale": 1.2},
            "legend": False, "panels": [{"title": "", "arrows": "none", "items": [{
                "id": "gc", "scene": "circle", "zones": ["Light", "Dark"], "label": "", "contents": [
                    {"glyph": "fdc", "label": "Stroma", "count": 1, "zone": "Light", "size": 3.2,
                     "at": [[0.16, 0.42]], "label_side": "inside", "pose": {"nucleus": False}},
                    {"glyph": "disc", "label": "Reader", "count": 1, "zone": "Light", "named": "none",
                     "at": [[0.3, 0.42]], "callouts": [{"label": "(1)", "side": "top right"}],
                     "receptors": [{"name": "R1", "angle": 150}, {"name": "r2", "angle": 60}]},
                    {"glyph": "disc", "label": "Plain", "count": 1, "zone": "Light", "color": "#39B14B",
                     "at": [[0.68, 0.3]], "label_side": "top"},
                    {"glyph": "disc", "label": "D", "count": 4, "zone": "Dark", "italic": True,
                     "at": [[0.66, 0.62], [0.48, 0.68], [0.34, 0.74], [0.56, 0.86]], "label_side": "right"}],
                "links": [{"from": "Stroma", "to": "Reader", "touching": True, "receptors": ["F", "R1"]},
                          {"from": "D", "to": "D", "type": "divides"}]}]}]}


def test_receptor_bearing_cells_are_as_large_as_plain_ones_and_a_step_mark_stands_bare():
    for style in ("nature", "science"):
        r = _again(FOLLICLE, style)
        assert not r["problems"], (style, r["problems"])
        svg = r["svg"]
        # the member with receptors is drawn larger than the plain disc of the same size: its body is as large
        body = float(re.search(r'<circle [^>]* r="([\d.]+)"', _group(svg, "gc-2-1")).group(1))
        plain = float(re.search(r' r="([\d.]+)"', _group(svg, "gc-3-1")).group(1))
        assert abs(body - plain) < plain * .12, (body, plain)      # (without the gain: three quarters of it)
        mark = _group(svg, "gc-2-1-callout1")
        assert ">(1)<" in mark and "<path" not in mark        # beside its cell, no leader
        assert r["spec"]["panels"][0]["items"][0]["scene"]["contents"][1]["callouts"][0]["leader"] is False
        div = _group(svg, "gc-link2")
        assert "sc-divides" in div and "marker-end" not in div and div.count("<path") >= 2    # open heads
    plain = render(FOLLICLE, "nature")
    filled = FOLLICLE["panels"][0]["items"][0]
    big = render(dict(FOLLICLE, panels=[dict(FOLLICLE["panels"][0], items=[dict(filled, size=1.15)])]), "nature")
    assert not big["problems"]
    assert big["boxes"]["gc"]["w"] > plain["boxes"]["gc"]["w"] * 1.1          # the scene fills its slot
    assert big["boxes"]["gc"]["x"] >= 0 and big["boxes"]["gc"]["x"] + big["boxes"]["gc"]["w"] <= big["w_pt"]
    for scale in (.8, 1.0, 1.3, 1.6):
        for preset in ("single", "double"):
            r = render(dict(FOLLICLE, size={"preset": preset, "scale": scale}), "nature")
            assert not r["problems"], (preset, scale, r["problems"])


CLOUD = {"kind": "abstract", "size": {"preset": "abstract"}, "legend": False, "panels": [{"title": "", "items": [{
    "id": "host", "label": "",
    "scene": {"frame": {"glyph": "macrophage_ruffled", "pose": {"nucleus": False}}, "split": "vertical",
              "zones": [{"label": "Fed", "color": "#C9C9F5"}, {"label": "Starved", "color": "#F9C9C9"}]},
    "contents": [
        {"glyph": "bacterium", "zone": "center", "label": "", "angle": 40, "at": [[0.5, 0.6]],
         "emits": {"color": "#E8202A", "count": 40, "label": "Toxin", "spread": 1.3, "side": "bottom",
                   "bold": True, "to": ["mitochondrion"]}},
        {"glyph": "mitochondrion", "count": 2, "zone": "left", "label": "", "at": [[0.2, 0.4], [0.24, 0.74]]},
        {"glyph": "mitochondrion", "count": 1, "zone": "right", "label": "", "at": [[0.78, 0.45]]}]}]}]}


def test_a_cloud_points_at_its_targets_and_a_member_across_the_divide_keeps_its_place():
    for style in ("cell", "science"):
        r = _again(CLOUD, style)
        assert not r["problems"], (style, r["problems"])
        svg = r["svg"]
        cloud = _group(svg, "host-1-1-emits")
        assert cloud.count("<circle") == 40
        assert cloud.count("marker-end") == 3 and cloud.count("stroke-dasharray") == 3    # one toward each
        em = r["spec"]["panels"][0]["items"][0]["scene"]["contents"][0]["emits"]
        assert em["to"] == ["mitochondrion"] and em["side"] == "bottom" and em["spread"] == 1.3
        assert 'font-weight="bold"' in _tag(svg, "lbl-host-1-1-emits")
    # the dots are scattered in depth, not on one ring
    rs = [(float(a), float(b)) for a, b in re.findall(r'<circle cx="([-\d.]+)" cy="([-\d.]+)"', cloud)]
    cx, cy = sum(x for x, _ in rs) / len(rs), sum(y for _, y in rs) / len(rs)
    d = sorted(((x - cx) ** 2 + (y - cy) ** 2) ** .5 for x, y in rs)
    assert d[-4] > d[3] * 1.5
    moved = render({**CLOUD, "panels": [{"title": "", "items": [dict(
        CLOUD["panels"][0]["items"][0], contents=[dict(CLOUD["panels"][0]["items"][0]["contents"][0],
                                                       at=[[0.5, 0.3]])] + CLOUD["panels"][0]["items"][0][
            "contents"][1:])]}]}, "cell")
    y0 = float(re.search(r'cy="([-\d.]+)"', _group(r["svg"], "host-1-1-emits")).group(1))
    y1 = float(re.search(r'cy="([-\d.]+)"', _group(moved["svg"], "host-1-1-emits")).group(1))
    assert not moved["problems"] and y1 < y0 - 20            # "at" moves the one that sits across the divide


LANES = {"kind": "abstract", "arrangement": "timeline", "size": {"preset": "double"}, "panels": [
    {"id": f"s{i}", "title": f"Stage {i}", "items": [{"id": f"e{i}", "glyph": "late_blastocyst",
                                                       "label": "Marker high"}]} for i in range(1, 5)],
    "tracks": [{"label": "Outer", "color": "#1C75BC"}, {"label": "Inner", "color": "#FFDB0F"}]}


def test_a_close_set_page_is_shorter_and_lanes_stand_under_the_captions():
    for style in ("nature", "science"):
        loose, close = _again(LANES, style), _again(dict(LANES, compact=True), style)
        assert not loose["problems"] and not close["problems"]
        assert close["spec"]["compact"] is True and "compact" not in loose["spec"]
        assert close["h_mm"] < loose["h_mm"] - 2
        for r in (loose, close):                            # the first lane begins close under the panels
            panel = r["boxes"]["s1"]
            lane = min(v["y"] for k, v in r["boxes"].items() if k.startswith("track"))
            assert lane - (panel["y"] + panel["h"]) < 12, (style, lane - panel["y"] - panel["h"])
    for scale in (.8, 1.0, 1.3, 1.6):
        for preset in ("single", "double"):
            r = render(dict(LANES, compact=True, size={"preset": preset, "scale": scale}), "nature")
            assert not r["problems"], (preset, scale, r["problems"])


def test_the_new_fields_hold_at_every_scale_and_the_guide_names_them():
    for spec_ in (CELLS, CLOUD):
        for style in ("cell", "science"):
            for preset in ("single", "double"):
                for scale in (.8, 1.0, 1.3, 1.6):
                    r = render(dict(spec_, size={"preset": preset, "scale": scale}), style)
                    assert not r["problems"], (style, preset, scale, r["problems"])
    g = P.guide("abstract")
    assert len(g) < 16000
    for word in ('"subtitle"', "label_color", '"links": "none"', '"compact"', "spread?", "drug?"):
        assert word in g, word
