"""Round 6: the free panel of an abstract (a panel's "diagram") and drawn links between two panels' diagrams."""
import re
import xml.etree.ElementTree as ET

from benchanalyst.schematics.render import render


def _free(**over):
    """One subject, drawings and words round it, each with its own arrow."""
    dg = {"aspect": .7,
          "regions": [{"shape": "left", "color": "#E6E0F2", "line": True},
                      {"shape": "right", "color": "#F6DDE3"},
                      {"id": "tank", "shape": "box", "at": [.78, .7], "w": .3, "h": .36, "line": True,
                       "icon": "house", "label": "Tank"}],
          "axis": {"x": "Time"},
          "entities": [
              {"id": "fish", "glyph": "zebrafish", "size": 4, "at": [.45, .4], "label": "", "flip": True},
              {"id": "wnt", "glyph": "ligand", "count": 7, "cluster": True, "at": [.15, .2], "label": "Wnt",
               "label_side": [.02, .14], "label_size": "headline", "colors": ["#3C7FB5", "#C0392B"]},
              {"id": "note", "glyph": "text", "label": "Reporter\non", "step": 1, "at": [.06, .6], "align": "left",
               "weight": "bold", "italic": True, "color": "#C0392B"},
              {"id": "flag", "glyph": "text", "label": "Clock reset", "box": True, "box_color": "#C0392B",
               "at": [.3, .8]},
              {"id": "words", "glyph": "text", "label": "Fed at dawn\nLights off", "box": "dashed", "at": [.78, .74]},
              {"id": "n3", "glyph": "step", "label": "3", "at": [.9, .1]},
              {"id": "egg", "glyph": "embryo", "at": [.8, .25], "label": "Embryo", "label_side": "right"}],
          "relations": [
              {"id": "feed", "from": "wnt", "to": "fish", "bend": 1.2, "step": 2, "label": "Signal\narrives",
               "dashed": True},
              {"id": "stop", "from": "fish", "to": "egg", "type": "inhibits", "mark": "cross", "bend": -.8},
              {"id": "turn", "from": "fish", "to": "tank", "route": "vh", "color": "#3C7FB5", "weight": 2},
              {"id": "onto", "from": "note", "to": "feed"},
              {"id": "away", "from": "egg", "to": "@right"},
              {"id": "fat", "from": "flag", "to": "tank", "type": "block"},
              {"id": "open", "from": "n3", "to": "egg", "type": "wedge"}]}
    dg.update(over)
    return dg


def _one(dg=None, **top):
    return dict({"kind": "abstract", "arrangement": "flow", "size": {"preset": "single"},
                 "panels": [{"id": "p", "title": "", "diagram": dg or _free()}]}, **top)


def _inside(r, eid, host, pad=1.0):
    b, h = r["boxes"][eid], r["boxes"][host]
    return (h["x"] - pad <= b["x"] and b["x"] + b["w"] <= h["x"] + h["w"] + pad
            and h["y"] - pad <= b["y"] and b["y"] + b["h"] <= h["y"] + h["h"] + pad)


def test_a_figure_of_one_free_panel_draws_every_device_in_every_style():
    for style in ("conjecture", "nature", "cell", "science", "line", "soft3d", "dark"):
        r = render(_one(), style)
        assert not r["problems"], (style, r["problems"])
        svg = r["svg"]
        ET.fromstring(svg)
        for eid in ("fish", "wnt", "note", "flag", "words", "n3", "egg", "feed", "stop", "turn", "onto", "away",
                    "fat", "open", "p-region", "p-region2", "tank", "tank-icon", "p-axis", "p-diagram"):
            assert f'id="{eid}"' in svg, (style, eid)
        assert 'class="sc-el sc-item sc-cluster"' in svg and 'data-count="7"' in svg
        assert svg.count('data-shape="left"') == 1 and 'data-shape="right"' in svg and 'data-shape="box"' in svg
        assert "sc-cross" in svg and "sc-routed" in svg and "sc-block" in svg and "sc-wedge" in svg
        assert 'class="sc-el sc-item sc-words sc-flag"' in svg
        assert svg.count('class="sc-step"') >= 3            # on the words, on the line, alone
        assert "scale(-1 1)" in re.search(r'<g id="fish".*?</g>', svg, re.S).group(0)     # flipped
        for eid in ("fish", "wnt", "note", "flag", "words", "n3", "egg", "tank"):
            assert _inside(r, eid, "p"), (style, eid)
        b = r["boxes"]
        assert b["fish"]["w"] > 3 * b["egg"]["w"]            # the subject is the subject
        assert b["p-region"]["x"] + b["p-region"]["w"] <= b["p-region2"]["x"] + .5      # two halves, side by side
        assert b["note"]["x"] < b["fish"]["x"]               # words ranged left begin where "at" says


def test_a_saved_free_panel_is_read_and_drawn_the_same_again():
    for spec in (_one(), _two()):
        a = render(spec, "cell")
        b = render(a["spec"], "cell")
        assert b["spec"] == a["spec"]
        drawn = [re.sub(r"<metadata.*?</metadata>", "", q["svg"], flags=re.S) for q in (a, b)]
        assert drawn[0] == drawn[1]
    dg = render(_one(), "cell")["spec"]["panels"][0]["diagram"]
    ent = {e["id"]: e for e in dg["entities"]}
    assert ent["wnt"]["cluster"] and ent["wnt"]["count"] == 7 and ent["wnt"]["label_side"] == [.02, .14]
    assert ent["flag"]["box"] == "line" and ent["words"]["box"] == "dashed" and ent["n3"]["glyph"] == "step"
    assert ent["note"]["step"] == "1" and ent["note"]["italic"] and ent["note"]["bold"]
    rel = {q["id"]: q for q in dg["relations"]}
    assert rel["feed"]["step"] == "2" and rel["stop"]["mark"] == "cross" and rel["turn"]["route"] == "vh"
    assert rel["away"]["to"] == "@right" and rel["fat"]["block"] and rel["open"]["wedge"]
    assert rel["onto"]["to"] == "feed" and rel["turn"]["to"] == "tank"


def test_the_free_panel_keeps_its_arrangement_at_any_scale():
    for preset in ("single", "double"):
        ref = None
        for scale in (.8, 1.0, 1.3, 1.6):
            for style in ("nature", "cell"):
                r = render(_one(size={"preset": preset, "scale": scale}), style)
                assert not r["problems"], (preset, scale, style, r["problems"])
                for eid in ("fish", "wnt", "note", "flag", "words", "n3", "egg", "tank", "p-axis"):
                    b = r["boxes"][eid]
                    assert b["x"] >= -.5 and b["x"] + b["w"] <= r["w_pt"] + .5, (preset, scale, style, eid)
                    assert b["y"] >= -.5 and b["y"] + b["h"] <= r["h_pt"] + .5, (preset, scale, style, eid)
                if style == "nature":      # the drawings keep their share of the page: only the words grow
                    share = r["boxes"]["fish"]["w"] / r["w_pt"]
                    ref = ref or share
                    assert abs(share - ref) < .02, (preset, scale, share, ref)


def test_entities_with_no_place_are_placed_subjects_first_and_clear_of_each_other():
    dg = {"aspect": .6, "entities": [
        {"id": "organoid", "glyph": "organoid", "size": 3.5, "label": "Organoid"},
        {"id": "wnt", "glyph": "ligand", "label": "Wnt"},
        {"id": "drug", "glyph": "drug", "label": "Inhibitor"},
        {"id": "rep", "glyph": "gene", "label": "Reporter"},
        {"id": "out", "glyph": "text", "label": "Budding"},
        {"id": "aside", "glyph": "text", "label": "n = 12"}],
        "relations": [{"from": "wnt", "to": "organoid"}, {"from": "drug", "to": "organoid", "type": "inhibits"},
                      {"from": "organoid", "to": "rep"}, {"from": "organoid", "to": "out"}]}
    for style in ("nature", "cell", "science"):
        for preset, scale in (("single", 1.0), ("double", 1.0), ("single", 1.6), ("double", .8)):
            r = render(_one(dg, size={"preset": preset, "scale": scale}), style)
            assert not r["problems"], r["problems"]
            b = r["boxes"]
            ids = ("organoid", "wnt", "drug", "rep", "out", "aside")
            mid = b["organoid"]["x"] + b["organoid"]["w"] / 2
            assert abs(mid - (b["p"]["x"] + b["p"]["w"] / 2)) < b["p"]["w"] * .12      # the subject in the middle
            assert b["wnt"]["x"] < b["organoid"]["x"] and b["drug"]["x"] < b["organoid"]["x"]     # what leads to it
            assert b["rep"]["x"] > mid and b["out"]["x"] > mid                         # what follows from it
            for i, a_ in enumerate(ids):
                assert _inside(r, a_, "p", 2.0), (style, preset, scale, a_)
                for c_ in ids[i + 1:]:
                    ox = min(b[a_]["x"] + b[a_]["w"], b[c_]["x"] + b[c_]["w"]) - max(b[a_]["x"], b[c_]["x"])
                    oy = min(b[a_]["y"] + b[a_]["h"], b[c_]["y"] + b[c_]["h"]) - max(b[a_]["y"], b[c_]["y"])
                    assert ox <= 1 or oy <= 1, (style, preset, scale, a_, c_)
            checks = {c["id"]: c["level"] for c in r["checks"]}
            assert checks["overlap"] == "ok", (style, preset, scale)
    spec = render(_one(dg), "nature")["spec"]
    assert all(e["at"] is None for e in spec["panels"][0]["diagram"]["entities"])       # (nothing is written in)


def _two(arrangement="flow", **top):
    def side(k, colour):
        return {"id": f"s{k}", "title": f"Day {k}", "diagram": {"aspect": .8, "entities": [
            {"id": f"fish{k}", "glyph": "zebrafish", "size": 3, "at": [.5, .5], "label": "", "color": colour},
            {"id": f"w{k}", "glyph": "text", "label": "Clock gene on" if k == 1 else "Clock gene off",
             "at": [.5, .88]}]}}
    return dict({"kind": "abstract", "arrangement": arrangement, "size": {"preset": "double"},
                 "panels": [side(1, "#3C7FB5"), side(2, "#C0392B")],
                 "links": [{"id": "carry", "from": "fish1", "to": "fish2", "bend": -1.4, "step": 2,
                            "label": "Entrained"}]}, **top)


def test_a_curved_arrow_with_a_number_joins_the_subjects_of_two_panels():
    for arrangement in ("flow", "compare", "bands"):
        for style in ("cell", "nature", "science"):
            r = render(_two(arrangement), style)
            assert not r["problems"], (arrangement, style, r["problems"])
            svg = r["svg"]
            g = re.search(r'<g id="carry" class="sc-el sc-relation sc-free-link".*?</g></g>', svg, re.S)
            assert g, (arrangement, style)
            assert 'data-step="2"' in g.group(0) and "Entrained" in g.group(0)
            assert 'data-from="fish1"' in g.group(0) and 'data-to="fish2"' in g.group(0)
            assert " Q" in g.group(0) or " C" in g.group(0)          # curved
            assert len(r["spec"]["links"]) == 1 and r["spec"]["links"][0]["free"]
            for k in (1, 2):
                assert _inside(r, f"fish{k}", f"s{k}")


def test_a_free_panel_serves_as_the_detail_of_a_zoom_and_beside_a_table():
    zoom = {"kind": "abstract", "arrangement": "zoom", "size": {"preset": "double"},
            "panels": [{"id": "top", "title": "", "items": [{"id": "fish", "glyph": "zebrafish", "label": "Larva"}]},
                       {"id": "det", "title": "", "diagram": _free(aspect=.4)}],
            "zoom": {"from": "fish", "to": "det"}}
    table = dict(_two("compare"), compare=[{"label": "Reporter", "values": [1, 3]}])
    for spec, host in ((zoom, "det"), (table, "s1")):
        for style in ("nature", "cell"):
            r = render(spec, style)
            assert not r["problems"], r["problems"]
            assert f'id="{host}-diagram"' in r["svg"]


def test_what_a_diagram_cannot_read_is_left_out_with_a_note():
    dg = _free()
    dg["relations"].append({"from": "nobody", "to": "fish"})
    dg["entities"].append({"id": "odd", "glyph": "text", "label": "x", "label_size": "enormous", "at": [2, -1],
                           "label_side": "sideways"})
    r = render(_one(dg), "cell")
    assert not r["problems"]
    assert any("nobody" in n for n in r["notes"])
    odd = [e for e in r["spec"]["panels"][0]["diagram"]["entities"] if e["id"] == "odd"][0]
    assert odd["at"] == [1.0, 0.0] and odd["label_side"] is None and "label_size" not in odd


def test_rooms_joined_by_arrows_rows_of_named_people_a_chart_and_a_day_on_the_axis():
    dg = {"aspect": .3, "axis": {"x": "Time", "y": "Day 1"},
          "regions": [{"id": "lab", "shape": "box", "at": [.2, .45], "w": .3, "h": .7, "line": True,
                       "icon": "building", "badge": "chip", "label": "Lab"},
                      {"id": "tank", "shape": "box", "at": [.6, .45], "w": .3, "h": .7, "line": "dashed",
                       "label": "Tank"}],
          "entities": [{"id": "crew", "glyph": "human", "names": "A B C", "color": "#1FA9A4", "at": [.2, .55],
                        "label": ""},
                       {"id": "fish", "glyph": "zebrafish", "at": [.6, .55], "label": ""},
                       {"id": "curve", "chart": {"type": "heat", "x": "Dose", "y": "Reporter"}, "at": [.9, .4],
                        "label": ""}],
          "relations": [{"id": "walk", "from": "lab", "to": "tank", "bend": 0},
                        {"id": "sweep", "from": "tank", "to": "curve", "route": "vh", "corner": "round"},
                        {"id": "rule", "from": [.05, .95], "to": [.95, .95], "type": "line", "dashed": True}],
          "key": [{"glyph": "actin", "label": "Filament", "pose": {"style": "rod"}}], "key_corner": "bottom right"}
    for style in ("science", "nature", "cell"):
        r = render(_one(dg, size={"preset": "double"}), style)
        assert not r["problems"], r["problems"]
        svg, b = r["svg"], r["boxes"]
        for eid in ("lab", "tank", "lab-icon", "lab-badge", "crew", "fish", "curve", "walk", "sweep", "rule",
                    "p-axis", "p-axis-x", "p-axis-y", "p-key"):
            assert f'id="{eid}"' in svg, (style, eid)
        assert all(f">{n}</text>" in re.search(r'<g id="crew".*?</g></g>', svg, re.S).group(0) for n in "ABC")
        assert 'data-chart="heat"' in svg
        assert b["lab"]["x"] + b["lab"]["w"] < b["tank"]["x"]                  # two rooms, the arrow between
        assert b["lab"]["x"] > b["p"]["x"] + 10                                 # inside the axis, right of its name
        walk = re.search(r'<g id="walk".*?</g>', svg, re.S).group(0)
        xs = [float(v) for v in re.findall(r'[ML](-?[\d.]+),', walk)]
        assert b["lab"]["x"] + b["lab"]["w"] - 1 <= min(xs) and max(xs) <= b["tank"]["x"] + 1
    spec = render(_one(dg), "science")["spec"]
    assert render(spec, "science")["spec"] == spec
    d2 = spec["panels"][0]["diagram"]
    assert d2["regions"][0]["id"] == "lab" and d2["relations"][0]["to"] == "tank"
    assert d2["relations"][1]["corner"] == "round" and d2["relations"][2]["type"] == "associates"
    assert d2["key"][0]["pose"] == {"style": "rod"} and d2["axis"] == {"x": "Time", "y": "Day 1"}
    assert d2["entities"][0]["names"] == ["A", "B", "C"] and d2["entities"][0]["count"] == 3


def test_unplaced_entities_with_no_relations_make_a_grid_and_two_subjects_share_the_row():
    grid = {"aspect": .6, "entities": [{"id": f"e{i}", "glyph": g, "label": g.title()}
                                       for i, g in enumerate(("zebrafish", "embryo", "organoid", "gene"))]}
    r = render(_one(grid), "nature")
    b = r["boxes"]
    assert not r["problems"]
    assert b["e0"]["x"] < b["e1"]["x"] and abs(b["e0"]["y"] + b["e0"]["h"] / 2 - b["e1"]["y"] - b["e1"]["h"] / 2) < 2
    assert b["e3"]["y"] > b["e0"]["y"] + b["e0"]["h"]                   # the fourth starts a second row
    pair = {"aspect": .45, "entities": [
        {"id": "day", "glyph": "zebrafish", "label": "Day", "size": 3.5},
        {"id": "night", "glyph": "zebrafish", "label": "Night", "size": 3.5},
        {"id": "light", "glyph": "drug", "label": "Light"}, {"id": "sleep", "glyph": "text", "label": "Sleep"}],
        "relations": [{"from": "light", "to": "day"}, {"from": "night", "to": "sleep"},
                      {"id": "dusk", "from": "day", "to": "night", "step": 1, "label": "Dusk"}]}
    for style in ("nature", "cell"):
        r = render(_one(pair, size={"preset": "double"}), style)
        b = r["boxes"]
        assert not r["problems"]
        assert b["day"]["x"] + b["day"]["w"] < b["night"]["x"]              # two subjects side by side
        assert b["light"]["y"] + b["light"]["h"] <= b["day"]["y"] + 1       # what leads to one stands over it
        assert b["sleep"]["y"] >= b["night"]["y"] + b["night"]["h"] - 1     # what follows stands under it
        assert {c["id"]: c["level"] for c in r["checks"]}["overlap"] == "ok"
