"""Schematics, round 6: scenes, grids and bands of a graphical abstract. A scene framed by an element whose zones
tint the panel's halves; member names given a side, a place, a weight; call-out sides obeyed; receptors turned to
a contact; members seated on a lining or crossing a vessel's wall; a gauge standing on its drawing; grid heads,
turned row names, outcomes and a side arrow; two drawings in one cell; bands as washes; words pointing onto a
link; a link that misses; the key as a column of part shapes; the square page kept."""

import math
import re

from benchanalyst.schematics import glyphs as G
from benchanalyst.schematics import render
from benchanalyst.schematics import spec as P

STYLES = ("cell", "nature", "science")

HALVES = {"kind": "abstract", "size": {"preset": "abstract"}, "legend": False, "panels": [{"title": "", "items": [{
    "id": "cellscene", "label": "",
    "scene": {"frame": {"glyph": "macrophage_ruffled", "pose": {"blebbing": "right", "nucleus": False}},
              "split": "vertical",
              "zones": [{"label": "Fed", "color": "#C9C9F5", "result": "GROWTH"},
                        {"label": "Starved", "color": "#F9C9C9", "result": "ARREST"}]},
    "contents": [
        {"glyph": "bacterium", "zone": "center", "label": "", "angle": 35, "color": "#E8202A"},
        {"glyph": "mitochondrion", "count": 2, "zone": "left", "label": "Respiration\nhigh", "bold": True,
         "label_size": 1.3, "label_at": [0.36, 0.2], "at": [[0.22, 0.4], [0.3, 0.72]]},
        {"glyph": "mitochondrion", "count": 2, "zone": "right", "label": "Clock", "italic": True,
         "label_side": "bottom", "at": [[0.72, 0.4], [0.66, 0.72]]}]}]}]}


def _xy(svg, eid):
    """x, y of the first line of the text with this id."""
    t = re.search(r' x="([-\d.]+)" y="([-\d.]+)"', _tag(svg, eid))
    return float(t.group(1)), float(t.group(2))


def _tag(svg, eid):
    """The opening tag of the element with this id."""
    m = re.search(rf'<\w+ [^>]*\bid="{re.escape(eid)}"[^>]*>', svg)
    assert m, eid
    return m.group(0)


def _again(spec, style="cell"):
    r = render(spec, style)
    assert render(r["spec"], style)["spec"] == r["spec"]          # a saved spec reads as itself
    return r


def _drawn(spec, style):
    """Every element drawn, by its id (or by its name when it has none): {id: (x, y, w, h, pose)}, its middle,
    its size, how it was posed."""
    out, real = {}, G.draw

    def spy(doc, name, x, y, w=None, h=None, **kw):
        out[kw.get("eid") or name] = (x, y, w, h, kw.get("params") or {})
        return real(doc, name, x, y, w, h, **kw)
    G.draw = spy
    try:
        render(spec, style)
    finally:
        G.draw = real
    return out


def test_an_element_frame_with_two_zones_tints_the_halves_of_its_panel():
    s, notes = P.normalize(HALVES)
    c = s["panels"][0]["items"][0]["scene"]["contents"]
    assert c[1]["label_at"] == [0.36, 0.2] and c[1]["bold"] and c[1]["label_size"] == 1.3
    assert c[2]["label_side"] == "bottom" and c[2]["italic"] and c[0]["angle"] == 35
    for style in STYLES + ("line", "dark"):
        r = _again(HALVES, style)
        assert not r["problems"]
        svg = r["svg"]
        assert 'id="cellscene-zones"' in svg and 'id="cellscene-zone1"' in svg and 'id="cellscene-result2"' in svg
        zones = re.search(r'<g id="cellscene-zones".*?</g>', svg, re.S).group(0)
        assert zones.count('class="sc-zone"') == (0 if style == "line" else 2)
        panel = r["boxes"][s["panels"][0]["id"]]
        assert r["boxes"]["cellscene"]["w"] > panel["w"] * .8      # the element fills the panel
        # the names stand on their own halves, the results under them
        (x1, y1), (x2, _) = _xy(svg, "cellscene-zone1"), _xy(svg, "cellscene-zone2")
        mid = panel["x"] + panel["w"] / 2
        assert x1 < mid < x2 and _xy(svg, "cellscene-result1")[1] > y1 + panel["h"] * .6
    svg = render(HALVES, "cell")["svg"]
    assert 'font-style="italic"' in _tag(svg, "lbl-cellscene-3-1")
    assert 'font-weight="bold"' in _tag(svg, "lbl-cellscene-2-1")
    assert "rotate(35" in _tag(svg, "cellscene-1-1")
    # a bad side is dropped with a note
    bad = {"kind": "abstract", "panels": [{"title": "A", "items": [{"scene": "tissue", "label": "", "contents": [
        {"label": "Organoid", "label_side": "sideways"}]}]}]}
    s2, notes2 = P.normalize(bad)
    assert "label_side" not in s2["panels"][0]["items"][0]["scene"]["contents"][0]
    assert any("label_side" in n for n in notes2)


CONTACT = {"kind": "abstract", "size": {"preset": "single"}, "arrangement": "bands", "legend": False, "panels": [{
    "title": "", "arrows": "none", "items": [
        {"id": "gc", "scene": "circle", "zones": ["Light", "Dark"], "label": "", "contents": [
            {"glyph": "disc", "label": "Reporter cell", "zone": "Light", "at": [[0.4, 0.3]], "label_side": "left",
             "callouts": [{"label": "Notch", "side": "bottom"}]},
            {"glyph": "disc", "label": "Helper", "zone": "Light", "color": "#39B14B", "at": [[0.62, 0.25]],
             "label_side": "top right", "callouts": [{"label": "Delta", "side": "right"}]},
            {"glyph": "fdc", "label": "Niche cell", "zone": "Light", "size": 3.2, "at": [[0.16, 0.36]],
             "label_side": "inside"},
            {"glyph": "disc", "label": "D", "italic": True, "count": 3, "zone": "Dark"}],
         "links": [{"from": "Reporter cell", "to": "Helper", "touching": True, "label": "(1)",
                    "receptors": ["Notch", {"name": "Delta", "color": "#2255AA"}]}]},
        {"id": "aff", "glyph": "gradient", "label": "Signal", "corner": "bottom right"}]}]}


def test_member_names_take_a_side_call_outs_keep_theirs_and_receptors_meet_at_a_contact():
    s, _ = P.normalize(CONTACT)
    sc = s["panels"][0]["items"][0]["scene"]
    assert sc["links"][0]["receptors"] == [{"name": "Notch"}, {"name": "Delta", "color": "#2255AA"}]
    assert sc["contents"][2]["size"] == 3.2 and sc["contents"][2]["label_side"] == "inside"
    for style in STYLES:
        r = _again(CONTACT, style)
        assert not r["problems"]
        svg = r["svg"]
        at = _drawn(CONTACT, style)
        (ax, ay, _, _, pa), (bx, by, _, _, pb) = at["gc-1-1"], at["gc-2-1"]
        # each of the two in contact carries its receptor, and the two face one another along the line between
        ra, rb = pa["receptors"], pb["receptors"]
        assert [q["name"] for q in ra] == ["Notch"] and [q["name"] for q in rb] == ["Delta"]
        assert rb[0]["color"] == "#2255AA"
        assert abs((ra[0]["angle"] - rb[0]["angle"]) % 360 - 180) < .2
        assert abs(ra[0]["angle"] - math.degrees(math.atan2(by - ay, bx - ax)) % 360) < .2
        # the name on the side asked for: left of its cell, and up and right of the other
        assert _xy(svg, "lbl-gc-1-1")[0] < ax
        nx, ny = _xy(svg, "lbl-gc-2-1")
        assert nx > bx and ny < by
        # the call-out below stays below, the one at the right stays right
        assert _xy(svg, "lbl-gc-1-1-callout1")[1] > ay
        assert _xy(svg, "lbl-gc-2-1-callout1")[0] > bx
        # the name of the large cell stands on it; the last name is in italic
        fx, fy = _xy(svg, "lbl-gc-3-1")
        assert abs(fx - at["gc-3-1"][0]) < 1 and abs(fy - at["gc-3-1"][1]) < 8
        assert 'font-style="italic"' in _tag(svg, "lbl-gc-4-1")
        # the corner wedge laps over the round frame's edge: it stands inside the scene's box
        w, g = r["boxes"]["aff"], r["boxes"]["gc"]
        assert w["y"] + w["h"] < g["y"] + g["h"] - 1


SEATS = {"kind": "abstract", "arrangement": "flow", "per_row": 2, "legend": False, "panels": [
    {"title": "Steady state", "items": [{"id": "v1", "scene": {"frame": "vessel", "name": "Blood"}, "label": "Stroma",
                                         "contents": [{"label": "Free cell", "count": 2, "color": "#D2A030"},
                                                      {"label": "Resident", "count": 5, "on": "lining"}],
                                         "lining": {"glyph": "epithelial_cell", "count": 8}}]},
    {"title": "Leaving", "items": [{"id": "v2", "scene": "vessel", "label": "", "contents": [
        {"label": "Free cell", "count": 3, "color": "#D2A030"},
        {"label": "Leaving cell", "count": 2, "on": "wall", "color": "#9AA0A6"},
        {"label": "Resident", "count": 2, "on": "lining"}],
        "lining": {"glyph": "epithelial_cell", "count": 8}}]}]}


def test_members_sit_on_the_lining_cross_the_wall_and_the_vessel_is_named_inside():
    s, _ = P.normalize(SEATS)
    assert s["panels"][0]["items"][0]["scene"]["name"] == "Blood"
    assert [c.get("on") for c in s["panels"][1]["items"][0]["scene"]["contents"]] == [None, "wall", "lining"]
    for style in STYLES:
        r = _again(SEATS, style)
        assert not r["problems"]
        assert 'id="v1-name"' in r["svg"]
        at = _drawn(SEATS, style)
        # seated: under the free ones, their feet on the lining's top; all five in one row, on five different cells
        lin_top = at["v1-lining-1"][1] - at["v1-lining-1"][3] / 2
        seated = [at[f"v1-2-{i}"] for i in range(1, 6)]
        assert all(abs(q[1] + q[3] / 2 - lin_top) < q[3] * .3 for q in seated)
        assert len({round(q[0]) for q in seated}) == 5 and at["v1-1-1"][1] < seated[0][1]
        # crossing: between the free ones and the seated
        assert at["v2-1-1"][1] < at["v2-2-1"][1] < at["v2-2-2"][1] < at["v2-3-1"][1] < at["v2-lining-1"][1]


GRID = {"kind": "abstract", "arrangement": "grid", "legend": False, "head_style": "arrow", "row_labels": "turned",
        "side_arrow": "time", "rows": [{"label": "Shutdown", "color": "#BDD3EA"},
                                       {"label": "Restart", "color": "#A9C7E6"}],
        "columns": [
            {"title": "Wild type", "outcome": "survival", "items": [
                {"id": "a1", "glyph": "gene_states", "pose": {"genes": ["off", "off"]},
                 "over": {"glyph": "pool_box", "pose": {"count": 2}}},
                {"id": "a2", "glyph": "gene_states", "pose": {"genes": ["on", "on"]},
                 "over": {"glyph": "pool_box", "size": 1.2, "pose": {"count": 10}}}]},
            {"title": "Mutant", "outcome": "death", "items": [
                {"id": "b1", "glyph": "gene_states", "pose": {"genes": ["on", "off"]}, "over": "pool_box"},
                {"id": "b2", "glyph": "gene_states", "pose": {"genes": ["off", "off"]}, "over": {"glyph": "cell"}}]}]}


def test_a_grid_takes_arrow_heads_turned_row_names_outcomes_a_side_arrow_and_two_drawings_a_cell():
    s, notes = P.normalize(GRID)
    assert not notes
    assert s["head_style"] == "arrow" and s["row_labels"] == "turned" and s["side_arrow"] == "time"
    assert s["panels"][0]["outcome"] == "survival" and s["panels"][1]["items"][0]["over"]["glyph"] == "pool_box"
    assert s["panels"][0]["items"][1]["over"]["pose"] == {"count": 10}
    for style in STYLES + ("line",):
        r = _again(GRID, style)
        assert not r["problems"]
        svg, bx = r["svg"], r["boxes"]
        pid = s["panels"][0]["id"]
        assert f'id="{pid}-into"' in svg and f'id="{pid}-outcome"' in svg and 'id="side-arrow"' in svg
        assert re.search(r'<g id="row-1"[^>]*transform="rotate\(-90', svg)
        # the second drawing stands over the first, in the middle of the same column
        assert bx["a1-over"]["y"] + bx["a1-over"]["h"] <= bx["a1"]["y"] + 1
        assert abs((bx["a1-over"]["x"] + bx["a1-over"]["w"] / 2) - (bx["a1"]["x"] + bx["a1"]["w"] / 2)) < 1
        assert bx["a2-over"]["w"] > bx["a1-over"]["w"]
        # the outcome under the last row, the side arrow left of the row names
        assert bx[f"{pid}-outcome"]["y"] >= bx["a2"]["y"] + bx["a2"]["h"] - 1
        assert bx["side-arrow"]["x"] + bx["side-arrow"]["w"] <= bx["row-1"]["x"] + .5
    bars = dict(GRID, head_style="bar", row_labels="none")
    svg = _again(bars, "cell")["svg"]
    assert 'id="row-1"' not in svg and "-into" not in svg


INSET = {"kind": "abstract", "arrangement": "grid", "size": {"preset": "double"}, "legend": False,
         "head_style": "bar", "row_labels": "turned",
         "rows": [{"label": "Young", "color": "#FBE3CC"}, {"label": "Old", "color": "#F3CFCF"}],
         "columns": [
             {"title": "Resting", "items": [
                 {"id": "h0", "glyph": "epithelium_section", "meter": 0.1, "meter_style": "inset",
                  "scale": ["Low signal", "High signal"]},
                 {"id": "o0", "glyph": "epithelium_section", "meter": 0.3, "meter_from": 0.1, "meter_style": "inset",
                  "scale": ["Low signal", "High signal"], "callouts": [{"at": [0.9, 0.8], "label": "Old cell"}]}]},
             {"title": "Challenged", "items": [
                 {"id": "h1", "glyph": "epithelium_section", "meter": 0.55, "meter_from": "low",
                  "meter_arrow_color": "#3B5BA9", "meter_style": "inset", "scale": ["Low signal", "High signal"]},
                 {"id": "o1", "glyph": "epithelium_section", "meter": 0.95, "meter_from": 0.3,
                  "meter_style": "inset", "scale": ["Low signal", "High signal"]}]}]}


def test_a_gauge_stands_on_its_drawing_as_a_boxed_scale_with_an_arrow_beside_the_marker():
    s, _ = P.normalize(INSET)
    it = s["panels"][1]["items"][0]
    assert it["meter_style"] == "inset" and it["meter_from"] == .15 and it["meter_arrow_color"] == "#3B5BA9"
    for style in STYLES:
        for scale in (0.8, 1.0, 1.3, 1.6):
            for preset in ("single", "double"):
                r = render(dict(INSET, size={"preset": preset, "scale": scale}), style)
                assert not r["problems"], (style, scale, preset, r["problems"])
        r = _again(INSET, style)
        svg, bx = r["svg"], r["boxes"]
        assert svg.count("sc-meter-inset") == 4 and svg.count("sc-meter-arrow") == 3
        assert 'id="o0-part1"' in svg and "sc-callout-word" in svg
        # every drawing the same size, each box right of its drawing, inside its column
        assert len({round(bx[i]["w"], 1) for i in ("h0", "o0", "h1", "o1")}) == 1
        for i in ("h0", "o0", "h1", "o1"):
            assert bx[i + "-meter"]["x"] >= bx[i]["x"] + bx[i]["w"] - .5
        col = bx[s["panels"][0]["id"]]
        assert bx["h0-meter"]["x"] + bx["h0-meter"]["w"] <= col["x"] + col["w"] + .5
        # the higher the level, the higher its marker stands in its box
        ym = [float(v) for v in re.findall(r'class="sc-meter-marker" x="[-\d.]+" y="([-\d.]+)"', svg)]
        rel = {i: y - bx[i + "-meter"]["y"] for y, i in zip(ym, ("h0", "h1", "o0", "o1"))}     # drawn row by row
        assert rel["h0"] > rel["o0"] > rel["h1"] > rel["o1"]


BANDS = {"kind": "abstract", "arrangement": "bands", "band_style": "wash", "legend": False, "panels": [
    {"id": "wt", "title": "Wild type", "color": "#FBF1F1", "arrows": "none", "items": [
        {"id": "w1", "glyph": "plant", "label": "", "pose": {"stage": "juvenile"}},
        {"id": "w2", "glyph": "plant", "label": "", "pose": {"stage": "rosette"}},
        {"id": "w3", "glyph": "plant", "label": "", "pose": {"stage": "flowering"}}]},
    {"id": "mut", "title": "Resistant", "color": "#EAF4FB", "arrows": "none", "items": [
        {"id": "m1", "glyph": "protein", "label": "Effector"},
        {"id": "m2", "glyph": "proteasome", "label": ""},
        {"id": "m3", "glyph": "plant", "label": "", "pose": {"stage": "flowering"}}]}],
    "links": [{"from": "w1", "to": "w2", "label": "Phase change", "pointers": [{"text": "Wnt", "type": "arrow"}]},
              {"from": "w2", "to": "w3", "label": "Flowering",
               "pointers": [{"text": "Wnt"}, {"text": "Clock", "type": "bar"}]},
              {"id": "miss", "from": "m1", "to": "m2", "misses": True, "blocked": True},
              {"from": "m2", "to": "m3"}]}


def test_bands_as_flat_washes_words_pointing_onto_a_link_and_a_link_that_misses():
    s, _ = P.normalize(BANDS)
    assert s["band_style"] == "wash"
    assert s["links"][1]["pointers"] == [{"text": "Wnt", "type": "arrow"}, {"text": "Clock", "type": "bar"}]
    assert s["links"][2]["misses"] is True
    for style in STYLES + ("line",):
        r = _again(BANDS, style)
        assert not r["problems"]
        svg, bx = r["svg"], r["boxes"]
        assert svg.count("sc-band-wash") == (0 if style == "line" else 2)
        if style != "line":             # across the whole page, one under the other, no card round them
            ws = re.findall(r'class="sc-el sc-band-wash" data-kind="wash" x="0" y="([-\d.]+)" width="([-\d.]+)" '
                            r'height="([-\d.]+)"', svg)
            assert len(ws) == 2 and abs(float(ws[0][0]) + float(ws[0][2]) - float(ws[1][0])) < .5
            assert not re.search(r'<g id="wt"[^>]*><rect', svg)
        lid = s["links"][1]["id"]
        assert f'id="{lid}-pointer1"' in svg and 'data-type="bar"' in svg
        # the words stand over the line, the caption under it, between the two drawings
        line_y = bx["w2"]["y"] + bx["w2"]["h"] / 2
        assert _xy(svg, f"lbl-{lid}-pointer2")[1] < line_y < _xy(svg, f"lbl-{lid}")[1]
        (x1, _), (x2, _) = _xy(svg, f"lbl-{lid}-pointer1"), _xy(svg, f"lbl-{lid}-pointer2")
        assert bx["w2"]["x"] + bx["w2"]["w"] < x1 < x2 < bx["w3"]["x"]
        # the arc starts before the item it misses and ends beyond it, rising over its top
        d = re.search(r'<g id="miss" class="sc-el sc-relation sc-miss".*?<path d="M([-\d.]+),([-\d.]+) C([^"]+)"', svg,
                      re.S)
        nums = [float(v) for v in re.findall(r"-?[\d.]+", d.group(3))]
        b = bx["m2"]
        assert float(d.group(1)) < b["x"] and nums[-2] > b["x"] + b["w"] and min(nums[1], nums[3]) < b["y"]


KEY = {"kind": "abstract", "arrangement": "flow", "size": {"preset": "double"}, "panel_style": "none",
       "links": [], "legend_place": "right",
       "legend": [{"shape": "wedge", "label": "Spike", "color": "#D9B36C"}, {"shape": "bar", "label": "Channel"},
                  {"shape": "zigzag", "label": "Genome", "color": "#A9A9A9"},
                  {"shape": "hairpin", "label": "Reporter"},
                  {"glyph": "actin", "label": "Filament", "pose": {"style": "rod"}}],
       "panels": [{"title": "Virus", "items": [{"id": "v", "glyph": "coronavirus", "label": "", "callouts": {
           "S": "Spike", "M": "Matrix", "E": "Envelope", "N": "Capsid", "RNA": "Genome"}}]},
           {"title": "Particle", "items": [{"id": "p", "glyph": "coronavirus", "label": ""}]}]}


def test_the_key_stands_as_a_column_of_part_shapes_and_call_outs_share_both_sides():
    s, _ = P.normalize(KEY)
    assert s["legend_place"] == "right" and [e.get("shape") for e in s["legend"]] == [
        "wedge", "bar", "zigzag", "hairpin", None]
    assert s["legend"][4]["pose"] == {"style": "rod"}
    for style in STYLES:
        r = _again(KEY, style)
        assert not r["problems"]
        svg, bx = r["svg"], r["boxes"]
        assert "sc-key-column" in svg and svg.count("sc-key-entry") == 5
        # right of both panels, the entries one under another
        pb = bx[s["panels"][1]["id"]]
        assert bx["legend"]["x"] >= pb["x"] + pb["w"] - .5
        ys = [_xy(svg, f"lbl-legend-{i}")[1] for i in range(1, 6)]
        assert ys == sorted(ys) and len({round(_xy(svg, f"lbl-legend-{i}")[0], 1) for i in range(1, 6)}) == 1
        # five call-outs: three on one side, two on the other
        ends = [re.search(r'text-anchor="(\w+)"', _tag(svg, f"lbl-v-part{i}")).group(1) for i in range(1, 6)]
        assert sorted((ends.count("start"), ends.count("end"))) == [2, 3]
    # a key entry is drawn in the pose it gives (also in the strip under the panels)
    under = dict(KEY)
    under.pop("legend_place")
    for sp in (KEY, under):
        poses, real = [], G.draw

        def spy(doc, name, *a, **kw):
            poses.append((name, kw.get("params")))
            return real(doc, name, *a, **kw)
        G.draw = spy
        try:
            render(sp, "nature")
        finally:
            G.draw = real
        assert ("actin", {"style": "rod"}) in poses


def test_a_call_out_names_a_receptor_the_item_carries():
    sp = {"kind": "abstract", "arrangement": "flow", "panels": [{"title": "Stem cell", "items": [{
        "id": "c", "glyph": "round_cell", "label": "", "size": 1.5,
        "receptors": [{"name": "Kit", "color": "#3A8FD0", "angle": -40, "shape": "y", "drug": True},
                      {"name": "Itga4", "color": "#F0A030", "angle": 140, "shape": "pair"}],
        "callouts": {"Kit": "Inhibitor"}}]}]}
    s, notes = P.normalize(sp)
    it = s["panels"][0]["items"][0]
    assert not notes and it["receptors"][0]["drug"] is True and it["callouts"][0]["label"] == "Inhibitor"
    assert it["callouts"][0]["at"][0] > .5 and it["callouts"][0]["at"][1] < .5       # up and right: where Kit stands
    for style in STYLES:
        r = _again(sp, style)
        assert not r["problems"] and "#3A8FD0" in r["svg"] and 'id="c-part1"' in r["svg"]
        assert _drawn(sp, style)["round_cell"][4]["receptors"][1]["shape"] == "pair"


def test_the_square_page_is_kept_before_it_grows_and_an_enlarged_subject_follows_its_size():
    # four scenes and two details on a square: margins and gaps give way, the page stays square
    square = dict(SEATS, size={"preset": "abstract"}, headline="A page that stays square")
    square["panels"] = SEATS["panels"] + [
        {"title": "Later", "items": [dict(SEATS["panels"][1]["items"][0], id="v3")]},
        {"title": "After", "items": [dict(SEATS["panels"][0]["items"][0], id="v4")]},
        {"title": "Detail", "items": [{"glyph": "round_cell", "label": "One cell of the first kind", "size": 1.4}]},
        {"title": "Detail", "items": [{"glyph": "round_cell", "label": "One cell of the second kind", "size": 1.4}]}]
    for scale in (0.8, 1.0):
        r = _again(dict(square, size={"preset": "abstract", "scale": scale}), "cell")
        assert not r["problems"] and abs(r["h_mm"] - r["w_mm"]) < .5, (scale, r["h_mm"])
    for scale in (1.3, 1.6):            # far too much for the square: it may grow, but no further than before
        r = render(dict(square, size={"preset": "abstract", "scale": scale}), "cell")
        assert not r["problems"] and r["h_mm"] <= r["w_mm"] * 1.18 + .5
    # one subject a panel over lanes: a larger size is a larger drawing, until the column is full
    lanes = {"kind": "abstract", "arrangement": "timeline", "size": {"preset": "double"}, "panels": [
        {"id": f"s{i}", "title": f"Stage {i}", "items": [{"id": f"e{i}", "glyph": "late_blastocyst", "label": "Embryo",
                                                           "size": 1.0}]} for i in range(1, 5)],
        "tracks": [{"label": "Outer", "color": "#1C75BC"}, {"label": "Inner", "color": "#FFDB0F"}]}
    widths = []
    for size in (1.0, 1.25, 1.5):
        sp = dict(lanes, panels=[dict(p, items=[dict(p["items"][0], size=size)]) for p in lanes["panels"]])
        r = render(sp, "nature")
        assert not r["problems"]
        widths.append(r["boxes"]["e3"]["w"])
    assert widths[1] > widths[0] * 1.15 and widths[2] > widths[1] * 1.12
    assert widths[2] > r["boxes"]["s3"]["w"] * .7


def test_the_new_arrangements_hold_at_every_scale():
    for spec_ in (HALVES, CONTACT, SEATS, GRID, BANDS, KEY):
        for style in ("cell", "science"):
            for preset in ("single", "double"):
                for scale in (0.8, 1.0, 1.3, 1.6):
                    r = render(dict(spec_, size={"preset": preset, "scale": scale}), style)
                    assert not r["problems"], (spec_.get("arrangement"), style, preset, scale, r["problems"])


def test_the_guide_says_how_to_ask_for_them():
    g = P.guide("abstract")
    for word in ("label_side", "label_at", '"on"? lining|wall', "receptors", '"over"?', '"inset"', "meter_from",
                 "head_style", "row_labels", "side_arrow", '"outcome"?', "band_style", "pointers", "misses",
                 '"legend_place"? "right"', '"name"?'):
        assert word in g, word
    assert len(g) < 18000


def test_a_long_chain_keeps_its_drawings_and_a_room_shows_its_sign():
    # seven steps in the strip over a grid: the arrows shorten, the drawings stay wider than the arrows are long
    strip = dict(GRID, strip={"title": "", "items": [
        {"id": f"k{i}", "glyph": g, "label": ""} for i, g in enumerate(
            ("pool_box", "protein", "uv_bolt", "protein", "proteasome", "protein", "pool_box"))]})
    for style in STYLES:
        r = _again(strip, style)
        assert not r["problems"]
        bx = r["boxes"]
        gap = bx["k1"]["x"] - (bx["k0"]["x"] + bx["k0"]["w"])
        assert bx["k0"]["w"] > gap * .9 and bx["k0"]["w"] > r["w_pt"] * .045
    # a place with its sign on the top edge: the sign half as large again as a small icon, not a speck
    room = {"kind": "abstract", "arrangement": "flow", "panels": [{"title": "At the bench", "items": [{
        "id": "r1", "label": "", "scene": {"frame": "room", "icon": "clock_face"},
        "contents": [{"glyph": "round_cell", "label": "Organoid", "count": 3}]}]}]}
    for style in STYLES:
        r = _again(room, style)
        assert not r["problems"] and 'id="r1-icon"' in r["svg"]
        got = _drawn(room, style)["r1-icon"]
        assert got[3] > r["w_pt"] * .035
