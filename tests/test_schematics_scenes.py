"""Schematics: scenes inside an abstract's panels (cells scattered in a vessel, a tissue, a dish, a circle in two
zones), pictogram counts and a large statistic in a concept's stages, links on one item and paired links."""

import re

from benchanalyst.schematics import render
from benchanalyst.schematics import spec as P

SCENES = {"kind": "abstract", "arrangement": "flow", "legend": True, "panels": [
    {"title": "Before", "items": [{"scene": "vessel", "label": "Blood", "contents": [
        {"label": "Resident cell", "count": 2, "color": "#D2A030"}],
        "lining": {"glyph": "epithelial_cell", "count": 8, "label": "Stroma"}}]},
    {"title": "After", "items": [{"scene": "tissue", "label": "Niche", "contents": [
        {"label": "Resident cell", "count": 3, "color": "#D2A030"},
        {"label": "Graft cell", "count": 6, "color": "#4C9A52"}]}]},
    {"title": "Zones", "items": [{"scene": {"frame": "circle", "zones": ["Light", "Dark"]}, "label": "Follicle",
                                  "contents": [{"glyph": "b_cell", "count": 3, "zone": "Light"},
                                               {"glyph": "b_cell", "count": 5, "zone": "Dark"}]}]}]}


def _texts(svg):
    return re.findall(r"<text.*?</text>", svg, re.S)


def test_a_scene_scatters_its_cells_the_same_way_every_time():
    s, notes = P.normalize(SCENES)
    sc = s["panels"][0]["items"][0]["scene"]
    assert sc["frame"] == "vessel" and sc["contents"][0]["glyph"] == "round_cell" and sc["lining"]["count"] == 8
    assert [c["zone"] for c in s["panels"][2]["items"][0]["scene"]["contents"]] == ["first", "second"]
    for style in ("cell", "nature", "science", "line"):
        r = render(SCENES, style)
        assert not r["problems"]
        assert r["svg"] == render(SCENES, style)["svg"]              # seeded by the item's id: no random drift
        assert r["svg"].count("sc-scene") == 3
        iid = s["panels"][1]["items"][0]["id"]
        cells = re.findall(rf'<g id="{iid}-(\d)-(\d+)" class="sc-el sc-glyph', r["svg"])
        assert sorted(cells) == sorted([("1", str(i)) for i in range(1, 4)] + [("2", str(i)) for i in range(1, 7)])
        assert r["svg"].count('class="sc-zone"') == 2
    # one glyph in two colours is two entries in the key
    key = re.search(r'<g id="legend".*?</g>\s*</g>', render(SCENES, "cell")["svg"], re.S).group(0)
    assert ">Resident cell<" in key and ">Graft cell<" in key and ">Stroma<" in key
    # a cell of a scene can be moved by hand like any element
    moved = dict(SCENES, overrides={f"{iid}-2-1": {"dx": 7, "dy": -3}})
    assert render(moved, "cell")["svg"] != render(SCENES, "cell")["svg"]
    assert "scene" in P.guide()


def test_a_stage_can_count_people_and_state_a_number():
    spec = {"kind": "concept", "stages": [
        {"title": "Households", "pictogram": {"count": 10, "parts": [
            {"n": 2, "color": "#C0392B", "label": "Infected"}, {"n": 3, "color": "#F39C12", "label": "Exposed"}],
            "rest": "Neither"}, "caption": "Who met whom"},
        {"title": "Effect", "stat": {"value": "72%", "note": "95% CI 58-81"}, "caption": "fewer infections"},
        {"title": "Shorthand", "glyph": "mouse", "count": 6, "highlight": 2}]}
    s, _ = P.normalize(spec)
    assert s["stages"][0]["pictogram"]["count"] == 10 and len(s["stages"][0]["pictogram"]["parts"]) == 2
    assert s["stages"][1]["stat"] == {"value": "72%", "note": "95% CI 58-81", "color": None}
    assert s["stages"][2]["pictogram"]["glyph"] == "mouse" and s["stages"][2]["pictogram"]["parts"][0]["n"] == 2
    for style in ("science", "nature", "cell"):
        r = render(spec, style)
        assert not r["problems"]
        figs = re.findall(rf'<g id="{s["stages"][0]["id"]}-fig\d+"', r["svg"])
        assert len(figs) == 10
        assert r["svg"].upper().count("C0392B") >= 2 and ">72%<" in r["svg"] and ">Infected<" in r["svg"]
        big = re.search(r'<text[^>]*font-size="([\d.]+)"[^>]*>72%<', r["svg"])
        assert big and float(big.group(1)) > 12
    assert "pictogram" in P.guide() and "stat" in P.guide()


def test_a_link_on_itself_loops_and_a_pair_of_links_keeps_apart():
    spec = {"kind": "abstract", "arrangement": "compare", "panels": [
        {"title": "Closed", "arrows": "none", "items": [{"id": "p", "glyph": "promoter", "label": "Promoter"},
                                                        {"id": "t", "glyph": "tf", "label": "Factor"}]},
        {"title": "Open", "items": [{"id": "p2", "glyph": "promoter", "label": "Promoter"},
                                    {"id": "t2", "glyph": "tf", "label": "Factor"}]}],
        "links": [{"from": "p", "to": "t"}, {"from": "t", "to": "p", "type": "inhibits", "label": "feedback"},
                  {"from": "t", "to": "t", "type": "inhibits"}],
        "compare": [{"label": "Dose", "values": [1, 4]}, {"label": "Virus", "values": ["+++", "-"]}]}
    r = render(spec, "cell")
    assert not r["problems"]
    loop = re.search(r'<g id="link-t-t" class="sc-el sc-relation sc-loop".*?</g>', r["svg"], re.S).group(0)
    assert " C" in loop and "marker-end" in loop
    ys = [float(re.search(rf'<g id="{i}"[^>]*>\s*<path d="M[\d.]+,([\d.]+)', r["svg"]).group(1))
          for i in ("link-p-t", "link-t-p")]
    assert abs(ys[0] - ys[1]) > 3                                   # two lines, not one drawn twice
    bars = re.findall(r'<rect[^>]*height="([\d.]+)"[^>]*/>', re.search(r'<g id="compare".*?</g>', r["svg"],
                                                                       re.S).group(0))
    assert len(bars) >= 3                                           # the frame and two bars for the numbers


def test_tracks_run_in_lanes_under_the_panels_and_may_branch():
    spec = {"kind": "abstract", "size": {"preset": "double"},
            "panels": [{"id": "s1", "title": "Day 3", "items": [{"glyph": "embryo", "label": "Morula"}]},
                       {"id": "s2", "title": "Day 5", "items": [{"glyph": "blastocyst", "label": "Blastocyst"}]},
                       {"id": "s3", "title": "Day 7", "items": [{"glyph": "blastocyst", "label": "Hatched"}]}],
            "tracks": [{"label": "Outer", "color": "#1C75BC", "branch": "Inner", "from": "s1"},
                       {"label": "Inner", "color": "#FFDB0F", "note": "marker A^{+}"},
                       {"label": "Late", "color": "#EC008C", "branch": "Inner", "from": "s2", "to": "s3"}]}
    s, _ = P.normalize(spec)
    assert s["arrangement"] == "timeline"
    assert [t["branch"] for t in s["tracks"]] == ["track-inner", None, "track-inner"]
    assert P.normalize(s)[0]["tracks"] == s["tracks"]
    for style in ("nature", "cell", "line"):
        r = render(spec, style)
        assert not r["problems"]
        paths = {t["id"]: re.search(rf'<g id="{t["id"]}" class="sc-el sc-track".*?<path d="([^"]+)"', r["svg"],
                                    re.S).group(1) for t in s["tracks"]}
        assert paths["track-outer"].count("L") == 2 and paths["track-inner"].count("L") == 1
        y_inner = paths["track-inner"].split(",")[1].split(" ")[0]
        assert paths["track-outer"].startswith("M") and f",{y_inner} " in paths["track-outer"]   # leaves its parent
        heads = len(re.findall(r'class="sc-el sc-track"[^>]*>.*?</g>', r["svg"], re.S))
        assert heads == 3
    assert "tracks" in P.guide()


def test_a_strip_sits_above_the_arrangement_and_is_not_one_of_its_panels():
    spec = {"kind": "abstract", "arrangement": "grid", "rows": ["Early", "Late"],
            "strip": {"title": "Mechanism", "items": [{"glyph": "rnap", "label": "Polymerase"},
                                                      {"glyph": "proteasome", "label": "Proteasome"}]},
            "columns": [{"title": "Wild type", "items": [{"text": "+"}, {"text": "+++"}]},
                        {"title": "Mutant", "items": [{"text": "+"}, {"mark": "x"}]}]}
    s, _ = P.normalize(spec)
    assert s["strip"]["id"] == "mechanism" and [p["title"] for p in s["panels"]] == ["Wild type", "Mutant"]
    assert s["arrangement"] == "grid"
    s2, _ = P.normalize(s)
    assert s2["strip"] == s["strip"] and s2["panels"] == s["panels"]
    for style in ("cell", "science"):
        r = render(spec, style)
        assert not r["problems"]
        top = float(re.search(r'<g id="mechanism"[^>]*>\s*<rect x="[\d.]+" y="([\d.]+)"', r["svg"]).group(1)) \
            if style == "cell" else 0
        col = float(re.search(r'<g id="wild-type"[^>]*>\s*<rect x="[\d.]+" y="([\d.]+)"', r["svg"]).group(1))
        assert col > top + 20 and ">Polymerase<" in r["svg"]
    assert "strip" in P.guide()


def test_one_cell_in_two_states_side_by_side():
    spec = {"kind": "abstract", "panels": [{"title": "", "items": [{
        "scene": {"frame": "cell", "split": "vertical",
                  "zones": [{"label": "Wild type", "result": "SURVIVAL"}, {"label": "Mutant", "result": "DEATH"}]},
        "contents": [{"glyph": "bacterium", "zone": "center", "label": "Microbe"},
                     {"glyph": "mitochondrion", "count": 3, "zone": "left"},
                     {"glyph": "mitochondrion", "count": 2, "zone": "Mutant", "color": "#C9C9C9"}]}]}]}
    s, _ = P.normalize(spec)
    sc = s["panels"][0]["items"][0]["scene"]
    assert sc["split"] == "vertical" and [c["zone"] for c in sc["contents"]] == ["center", "first", "second"]
    assert [z["result"] for z in sc["zones"]] == ["SURVIVAL", "DEATH"]
    for style in ("cell", "nature"):
        r = render(spec, style)
        assert not r["problems"]
        svg = r["svg"]
        iid = s["panels"][0]["items"][0]["id"]
        assert svg.count('class="sc-zone"') == 2 and ">SURVIVAL<" in svg and ">Wild type<" in svg
        assert len(re.findall(rf'<g id="{iid}-1-1"', svg)) == 1       # the one across the divide
        ell = re.search(rf'<g id="{iid}".*?<ellipse cx="([\d.]+)" cy="[\d.]+" rx="([\d.]+)"', svg, re.S)
        assert float(ell.group(2)) > 60                               # alone in its panel, it is the drawing


def test_a_room_of_named_people_reads_in_order():
    spec = {"kind": "abstract", "arrangement": "bands", "size": {"preset": "double"},
            "panels": [{"title": "Day 1", "items": [
                {"id": "home", "scene": "room", "icon": "house", "label": "Home",
                 "contents": [{"glyph": "human", "color": "teal", "names": "A B"}]},
                {"id": "work", "scene": "room", "icon": "building", "label": "Work",
                 "contents": [{"glyph": "human", "color": "teal", "names": ["A", "C", "D", "E"]}]}]}]}
    norm, notes = P.normalize(spec)
    sc = norm["panels"][0]["items"][1]["scene"]
    assert sc["frame"] == "room" and sc["icon"] == "building"
    assert sc["contents"][0]["count"] == 4 and sc["contents"][0]["names"] == ["A", "C", "D", "E"]
    for style in ("science", "nature", "cell", "line"):
        svg = render(spec, style)["svg"]
        assert 'id="work-icon"' in svg and 'data-frame="room"' in svg
        got = [(float(x), n) for n, x in re.findall(r'id="lbl-work-1-(\d)"[^>]*? x="([-\d.]+)"', svg)]
        if not got:                  # (attribute order differs between writers: take any order)
            got = [(float(x), n) for x, n in re.findall(r' x="([-\d.]+)"[^>]*?id="lbl-work-1-(\d)"', svg)]
        assert len(got) == 4
        x = {n: v for v, n in got}                 # an even grid, read row by row
        assert x["1"] < x["2"] and x["3"] < x["4"] and abs(x["1"] - x["3"]) < .5 or x["1"] < x["2"] < x["3"] < x["4"]
    # the sign is optional, and thin arrows join panels in the journals that draw no block arrows
    flow = {"kind": "abstract", "arrangement": "flow", "size": {"preset": "double"},
            "panels": [{"title": "One", "items": [{"glyph": "mouse", "label": "Mouse"}]},
                       {"title": "Two", "items": [{"glyph": "tube", "label": "Sample"}]}]}
    assert "sc-block" in render(flow, "science")["svg"]
    assert _block_is_thin(render(flow, "science")["svg"]) and not _block_is_thin(render(flow, "cell")["svg"])


def _block_is_thin(svg):
    g = re.search(r'<g id="[^"]*" class="sc-el sc-relation sc-block".*?</g>', svg, re.S).group(0)
    return 'stroke-width' in g and g.count("<path") == 2


def test_arrows_between_the_kinds_inside_a_scene():
    spec = {"kind": "abstract", "size": {"preset": "single"}, "panels": [{"title": "", "items": [
        {"id": "gc", "scene": "circle", "zones": ["Light zone", "Dark zone"], "contents": [
            {"glyph": "dendritic_cell", "label": "Presenter", "zone": "Light zone"},
            {"glyph": "b_cell", "label": "B cell", "zone": "Light zone"},
            {"glyph": "b_cell", "label": "Dividing", "count": 4, "zone": "Dark zone"}],
         "links": [{"from": "Presenter", "to": "B cell", "label": "(1)"},
                   {"from": "B cell", "to": "Dividing", "label": "(2)", "dashed": True},
                   {"from": "B cell", "to": "nobody"}]}]}]}
    norm, notes = P.normalize(spec)
    sc = norm["panels"][0]["items"][0]["scene"]
    assert [(ln["a"], ln["b"], ln["dashed"]) for ln in sc["links"]] == [(0, 1, False), (1, 2, True)]
    assert any("nobody" in n for n in notes)
    svg = render(spec, "nature")["svg"]
    assert 'id="gc-link1"' in svg and 'id="gc-link2"' in svg and "stroke-dasharray" in svg
    assert svg.count(">Presenter<") == 1 and svg.count(">Dividing<") == 1       # each kind is named in place, once
    assert ">Presenter<" not in render({**spec, "legend": True}, "nature")["svg"].split('id="legend"')[0]


def test_parts_of_an_element_named_on_leader_lines():
    from benchanalyst.schematics import glyphs as G
    assert G.part_at("coronavirus", "Spike") and G.part_at("sars-cov-2", "rna") and G.part_at("cell", "golgi") is None
    spec = {"kind": "abstract", "size": {"preset": "double"}, "panels": [
        {"title": "Virion", "items": [{"id": "v", "glyph": "coronavirus", "label": "Enveloped virus",
                                       "callouts": {"spike": "Spike", "envelope": "Envelope", "rna": "Genome",
                                                    "tail": "Tail"}}]},
        {"title": "Cell", "items": [{"id": "c", "glyph": "cell", "callouts": [
            {"part": "nucleus", "label": "Nucleus"}, {"at": [0.2, 0.8], "label": "Granule", "side": "right"}]}]}]}
    norm, notes = P.normalize(spec)
    v, c = (p["items"][0]["callouts"] for p in norm["panels"])
    assert [k["part"] for k in v] == ["spike", "envelope", "rna"] and any("'tail'" in n for n in notes)
    assert c[1]["at"] == [0.2, 0.8] and c[1]["side"] == "right"
    for style in ("nature", "cell", "line"):
        r = render(spec, style)
        svg = r["svg"]
        assert svg.count('class="sc-el sc-callout"') == 5 and ">Genome<" in svg
        box = r["boxes"]["v"]
        # labels stand outside the element they name, and stay on the page
        xs = [float(x) for x in re.findall(r'id="lbl-v-part\\d"[^>]*? x="([-\\d.]+)"', svg)]
        if xs:
            assert all(x < box["x"] or x > box["x"] + box["w"] for x in xs)
    model = {"kind": "model", "layout": "flow", "entities": [
        {"id": "virus", "glyph": "coronavirus", "label": "Virus", "callouts": {"spike": "S"}},
        {"id": "ace2", "glyph": "receptor", "label": "Receptor"}],
        "relations": [{"from": "virus", "to": "ace2", "type": "binds"}]}
    assert 'id="virus-part1"' in render(model, "science")["svg"]


def test_scene_members_are_named_shaded_called_out_and_set_in_contact():
    spec = {"kind": "abstract", "size": {"preset": "single"}, "legend": False, "panels": [{"title": "", "items": [
        {"id": "niche", "scene": "circle", "label": "", "contents": [
            {"glyph": "disc", "label": "Stem cell", "count": 1, "color": "#3BB54A", "callouts": ["Receptor"]},
            {"glyph": "disc", "label": "Niche cell", "count": 1, "color": "#F6D9C2", "size": 1.4},
            {"glyph": "disc", "label": "D", "count": 4, "named": "each",
             "colors": ["#D9F0F6", "#9DD3E3", "#56B2CB", "#2E9BB8"]}],
         "links": [{"from": "Niche cell", "to": "Stem cell", "touching": True},
                   {"from": "Stem cell", "to": "D", "label": "(1)", "dashed": True}]}]}]}
    for style in ("nature", "cell"):
        r = render(spec, style)
        assert not r["problems"]
        svg = r["svg"]
        assert len(re.findall(r'id="lbl-niche-3-\d"', svg)) == 4          # "each": every member named
        assert 'id="niche-1-1-callout1"' in svg and "Receptor" in svg
        assert 'id="niche-link1"' not in svg and 'id="niche-link2"' in svg   # in contact: no arrow drawn
        for shade in ("#D9F0F6", "#2E9BB8"):
            assert shade in svg or shade.lower() in svg
        assert r["boxes"]["niche"]["w"] > 0


def test_grid_meter_words_assembly_and_row_wash():
    spec = {"kind": "abstract", "arrangement": "grid", "size": {"preset": "science_double"},
            "rows": [{"label": "Complex"}, {"label": "Signal", "color": "#EE9CA7"}, "Outcome"],
            "panels": [
                {"title": "Wild type", "items": [{"id": "c1", "assembly": ["Wnt", "Fzd", "LRP"]},
                                                 {"id": "m1", "meter": "low"}, {"id": "w1", "box": "Homeostasis"}]},
                {"title": "Mutant", "items": [{"id": "c2", "assembly": [{"label": "Wnt", "color": "#5BB7DB"},
                                                                        {"label": "Fzd*"}]},
                                              {"id": "m2", "meter": 0.9, "scale": ["None", "Severe"]},
                                              {"id": "w2", "glyph": "text", "label": "Overgrowth"}]}]}
    for style in ("science", "cell", "line"):
        r = render(spec, style)
        assert not r["problems"], r["problems"]
        svg = r["svg"]
        assert 'class="sc-el sc-item sc-meter"' in svg and "Severe" in svg
        assert 'id="c1-part3"' in svg and 'id="c2-part2"' in svg
        assert 'class="sc-el sc-item sc-words"' in svg and "Overgrowth" in svg
        assert ("sc-row-wash" in svg) == (style != "line")
    assert r["spec"]["panels"][0]["items"][1]["meter"] == .15


def test_scale_letter_track_slope_and_a_map_under_a_panels_items():
    base = {"kind": "model", "size": {"preset": "single"}, "entities": [
        {"id": "L", "glyph": "ligand", "label": "Wnt"}, {"id": "R", "glyph": "receptor", "label": "Frizzled"}],
        "relations": [{"from": "L", "to": "R", "type": "binds"}]}
    r1 = render(base, "nature")
    r2 = render({**base, "size": {"preset": "single", "scale": 1.5}, "letter": "a"}, "nature")
    assert r1["w_mm"] == r2["w_mm"] == 89                     # the page keeps its width
    assert abs(r2["w_pt"] * 1.5 - r1["w_pt"]) < .5            # the drawing is laid out narrower, then enlarged
    assert 'id="panel-letter"' in r2["svg"] and r2["spec"]["size"]["scale"] == 1.5
    r3 = render({**base, "size": {"preset": "single", "scale": 9}}, "nature")
    assert r3["spec"]["size"]["scale"] == 2 and any("scale" in n for n in r3["notes"])
    tl = {"kind": "abstract", "arrangement": "timeline", "size": {"preset": "double"}, "panels": [
        {"id": f"s{i}", "title": t, "items": [{"glyph": g, "label": t}]} for i, (t, g) in enumerate(
            (("Morula", "morula"), ("Early", "early_blastocyst"), ("Late", "late_blastocyst")), 1)],
        "tracks": [{"label": "Inner", "from": "s1"},
                   {"id": "outer", "label": "Outer", "branch": "Inner", "from": "s1", "rise_to": "s3"}]}
    r = render(tl, "nature")
    assert not r["problems"] and r["spec"]["tracks"][1]["rise_to"] == "s3"
    steep = render({**tl, "tracks": [tl["tracks"][0], {k: v for k, v in tl["tracks"][1].items() if k != "rise_to"}]},
                   "nature")
    d1 = re.search(r'id="outer"[^>]*>\s*<path d="M([\d.]+),([\d.]+) L([\d.]+),', r["svg"])
    d2 = re.search(r'id="outer"[^>]*>\s*<path d="M([\d.]+),([\d.]+) L([\d.]+),', steep["svg"])
    assert float(d1.group(3)) - float(d1.group(1)) > 3 * (float(d2.group(3)) - float(d2.group(1)))
    ab = {"kind": "abstract", "arrangement": "flow", "size": {"preset": "science_double"}, "panels": [
        {"id": "v", "title": "Reporter virus", "items": [{"id": "cap", "glyph": "aav", "label": "Capsid"}],
         "sequence": {"tracks": [{"type": "construct", "label": "", "parts": [
             {"type": "promoter", "label": "CAG"}, {"type": "cds", "label": "EGFP"}, {"type": "polyA"}]}]}}]}
    r = render(ab, "science")
    assert not r["problems"]
    assert 'data-kind="sequence"' in r["svg"] and "EGFP" in r["svg"] and "Capsid" in r["svg"]
    assert r["boxes"]["cap"]["y"] < min(b["y"] for k, b in r["boxes"].items() if k.startswith("v--"))


def test_new_elements_draw_in_every_style():
    from benchanalyst.schematics import glyphs as G
    from benchanalyst.schematics.svg import Doc
    names = ("mosquito", "egg_cylinder", "gastrula", "headfold_embryo", "aster", "actin_network", "mouse_lung",
             "mouse_gut", "mouse_tumour", "mouse_cns")
    for style in ("nature", "cell", "line"):
        d = Doc(style, 200, 100)
        for n in names:
            g = G.find(n)
            assert g and g.name == n
            assert len(G.draw(d, n, 50, 50, 40, 40 * g.h / g.w)) > 80
    assert G.find("aedes").name == "mosquito" and G.find("e7.5 embryo").name == "gastrula"
    assert G.find("mouse_brain").name == "mouse_brain"       # the organ keeps its name


def test_cycle_sizes_long_drawings_by_area_and_keeps_the_centre_clear():
    spec = {"kind": "concept", "arrangement": "cycle", "size": {"preset": "single"},
            "center": "A mobile element moves by cut and paste",
            "stages": [{"id": "a", "title": "In the genome", "glyph": "te_duplex"},
                       {"id": "b", "title": "At the fork", "glyph": "te_fork"},
                       {"id": "c", "title": "Cut out", "glyph": "te_excised"},
                       {"id": "d", "title": "New site", "glyph": "te_fork"}],
            "links": [{"from": "a", "to": "b", "label": "Replication"}, {"from": "b", "to": "c", "label": "Excision"},
                      {"from": "c", "to": "d", "label": "Search"}, {"from": "d", "to": "a", "label": "Integration"}]}
    r = render(spec, "nature")
    assert not r["problems"]
    bx = r["boxes"]
    assert bx["a"]["w"] > 40                                   # the strand is drawn long, not squeezed into a square
    top, bottom = bx["a"]["y"] + bx["a"]["h"], bx["c"]["y"]
    assert bottom - top > 3 * 7                                # room for the words in the middle
    assert not [c for c in r["checks"] if c["id"] == "overlap" and c["level"] != "ok"]


def test_scene_members_can_be_placed_and_labels_fall_back_to_the_least_covered_spot():
    """A composition that matters: each member where the spec puts it (0 to 1 in the frame); a placed member is
    not moved by a contact; the rest are scattered clear of the placed ones."""
    from benchanalyst.schematics.render import render
    spec = {"kind": "abstract", "style": "nature", "arrangement": "bands", "size": {"preset": "single"},
            "legend": False,
            "panels": [{"title": "", "items": [{"id": "gc", "scene": "circle", "zones": ["Light", "Dark"], "contents": [
                {"glyph": "disc", "label": "B cell", "zone": "Light", "at": [[.3, .3], [.6, .35]],
                 "callouts": ["BCR"]},
                {"glyph": "disc", "label": "T cell", "zone": "Light", "at": [.7, .3], "color": "green"},
                {"glyph": "disc", "label": "Dividing", "count": 4, "zone": "Dark", "at": [[.5, .7]]}],
                "links": [{"from": "B cell", "to": "T cell", "touching": True},
                          {"from": "B cell", "to": "Dividing", "label": "(1)", "dashed": True}]}]}]}
    out = render(spec)
    assert not out["problems"], out["problems"]
    c = out["spec"]["panels"][0]["items"][0]["scene"]["contents"]
    assert c[0]["count"] == 2 and c[0]["at"] == [[.3, .3], [.6, .35]] and c[1]["at"] == [[.7, .3]]
    svg = out["svg"]
    import re
    b = out["boxes"]["gc"]

    def centre(eid):
        g = re.search(r'<g id="%s"[^>]*>(.*?)</g>' % re.escape(eid), svg, re.S).group(1)
        m = re.search(r'c[xy]="([\d.]+)"[^>]*c[xy]="([\d.]+)"', g)
        return float(m.group(1)), float(m.group(2))
    x, y = centre("gc-1-1")
    assert abs((x - b["x"]) / b["w"] - .3) < .03 and abs((y - b["y"]) / b["h"] - .3) < .03
    x2, y2 = centre("gc-2-1")                 # in contact with a placed one, and placed itself: it stays
    assert abs((x2 - b["x"]) / b["w"] - .7) < .03
    assert svg.count('id="gc-3-') == 4        # one placed, three scattered
    # a lone scene with placed members is the figure: the frame takes most of the column
    assert b["w"] > out["w_pt"] * .55


def test_poses_reach_abstract_items_and_concept_stages_and_a_contact_carries_its_label():
    from benchanalyst.schematics.render import render
    ab = render({"kind": "abstract", "style": "nature", "arrangement": "flow", "legend": False,
                 "panels": [{"title": "", "items": [
                     {"id": "m", "glyph": "morula", "label": "B1", "pose": {"inner": "#F58220"}},
                     {"id": "b", "glyph": "late_blastocyst", "label": "B6",
                      "pose": {"epi": "#FFD400", "pre": "#EC008C"}},
                     {"id": "s", "scene": "circle", "contents": [
                         {"glyph": "disc", "label": "B cell", "at": [.4, .5]},
                         {"glyph": "disc", "label": "T cell", "at": [.6, .5], "color": "green"}],
                      "links": [{"from": "B cell", "to": "T cell", "touching": True, "label": "(2)"}]}]}]})
    assert not ab["problems"], ab["problems"]
    for hexc in ("#F58220", "#FFD400", "#EC008C"):
        assert hexc in ab["svg"] or hexc.lower() in ab["svg"]
    assert ">(2)<" in ab["svg"]
    cy = render({"kind": "concept", "arrangement": "cycle", "style": "nature", "stages": [
        {"id": "a", "title": "In the duplex", "glyph": "te_duplex", "pose": {"site": "TTGAT"}},
        {"id": "b", "title": "At the fork", "glyph": "te_fork", "pose": {"lower_copy": True, "cuts": True}},
        {"id": "c", "title": "Cut out", "glyph": "te_excised"}]})
    assert not cy["problems"] and ">TTGAT<" in cy["svg"]
    plain = render({"kind": "concept", "arrangement": "cycle", "style": "nature", "stages": [
        {"id": "a", "title": "In the duplex", "glyph": "te_duplex"},
        {"id": "b", "title": "At the fork", "glyph": "te_fork"},
        {"id": "c", "title": "Cut out", "glyph": "te_excised"}]})
    assert len(cy["svg"]) > len(plain["svg"]) and ">TTGAT<" not in plain["svg"]


def test_an_item_takes_a_size_a_grid_can_be_unframed_and_words_stay_whole():
    from benchanalyst.schematics.render import render
    from benchanalyst.schematics import svg as S

    def spec(size):
        big = {"id": "big", "glyph": "mouse_lung", "label": "Healthy lung"}
        if size:
            big["size"] = size
        return {"kind": "abstract", "style": "cell", "arrangement": "compare", "legend": False,
                "panels": [{"title": "Control", "items": [big, {"id": "mac", "glyph": "macrophage",
                                                               "label": "Resting"}]}]}
    one, two = render(spec(None)), render(spec(2.2))
    assert not two["problems"], two["problems"]
    assert two["boxes"]["big"]["w"] > one["boxes"]["big"]["w"] * 1.4          # the sized item is the larger drawing
    assert two["boxes"]["big"]["w"] > two["boxes"]["mac"]["w"] * 1.4

    def grid(ps):
        return render({"kind": "abstract", "style": "science", "arrangement": "grid", "legend": False,
                       "panel_style": ps,
                       "panels": [{"title": "Wild type", "items": [{"glyph": "zebrafish", "label": "Fin regrows"}]},
                                  {"title": "Mutant", "items": [{"glyph": "zebrafish", "label": "Fin does not"}]}]})
    framed, bare = grid("outline"), grid("none")
    assert not bare["problems"], bare["problems"]
    assert bare["svg"].count("<rect") < framed["svg"].count("<rect")           # no card around each panel
    assert ">Wild type<" in bare["svg"]

    # an ordinary word a little wider than its line is kept whole (the block is shrunk instead);
    # only a word far wider than the line is cut
    w = S.measure("chromatography", 8)
    assert S._pieces("chromatography", w * .85, 8, False) == ["chromatography"]
    assert len(S._pieces("chromatography", w * .5, 8, False)) > 1


def test_enlarged_type_never_rearranges_or_crushes_a_figure():
    from benchanalyst.schematics.render import render

    def compare(scale):
        side = [{"glyph": "gene", "label": ""}, {"glyph": "protein", "label": "Reporter", "sub": "autoregulated"},
                {"glyph": "virus", "label": ""}]
        return render({"kind": "abstract", "style": "cell", "arrangement": "compare",
                       "size": {"preset": "abstract", "scale": scale},
                       "panels": [{"id": "a", "title": "Closed loop", "items": [dict(i, id=f"a{n}") for n, i in
                                                                               enumerate(side)]},
                                  {"id": "b", "title": "Open loop", "items": [dict(i, id=f"b{n}") for n, i in
                                                                             enumerate(side)]}],
                       "compare": [{"label": "Reporter", "values": [1, 3]}, {"label": "Virus", "values": [3, 1]}]})

    def column(r):                         # the three items of a side stand one above the other
        b = r["boxes"]
        return abs(b["a0"]["x"] + b["a0"]["w"] / 2 - b["a2"]["x"] - b["a2"]["w"] / 2) < 3
    small, large, huge = compare(1.0), compare(1.2), compare(1.8)
    assert column(small) and column(large) and column(huge)
    # a scale the page cannot hold is stepped down to one it can, and the result says so
    assert huge["spec"]["size"]["scale"] < 1.8
    assert any(n.startswith("size.scale 1.8") for n in huge["notes"])
    assert not small["notes"]
    b = huge["boxes"]                      # the drawings are not crushed under their labels
    assert b["a1"]["h"] > 8
    # an item that is words alone is still words after a step down (the spec is read once, as given)
    words = {"kind": "abstract", "style": "cell", "arrangement": "compare",
             "size": {"preset": "abstract", "scale": 1.3},
             "panels": [{"id": p, "title": t, "arrows": "none", "items": [
                 {"id": p + "0", "glyph": "gene", "label": ""},
                 {"id": p + "1", "glyph": "tf", "label": "Autoregulated transactivator"},
                 {"id": p + "2", "glyph": "text", "label": "Cytotoxicity"}]}
                 for p, t in (("a", "Closed-loop negative feedback"), ("b", "Open loop"))],
             "compare": [{"label": n, "values": [1, 3]} for n in ("Reporter", "Apoptosis", "Virus")]}
    words["links"] = [{"from": "a0", "to": "a1"}, {"from": "a1", "to": "a0", "type": "inhibits"},
                      {"from": "a1", "to": "a2"}]
    r = render(words)
    assert r["spec"]["size"]["scale"] < 1.3
    plain = render({**words, "size": {"preset": "abstract"}})
    assert r["spec"]["panels"][1]["items"] == plain["spec"]["panels"][1]["items"]
    assert r["svg"].count("Cytotoxicity") == plain["svg"].count("Cytotoxicity")

    # a cycle in a narrow column grows taller (and its drawings smaller) until every arrow has room
    cyc = {"kind": "concept", "arrangement": "cycle", "style": "nature", "size": {"preset": "single", "scale": 1.25},
           "center": "A clock that keeps time through a feedback loop",
           "stages": [{"id": f"s{i}", "title": t, "glyph": "gene"} for i, t in enumerate(
               ["Transcription", "Translation", "Complex forms", "Enters the nucleus", "Represses its gene"])],
           "links": [{"from": f"s{i}", "to": f"s{(i + 1) % 5}", "label": "step"} for i in range(5)]}
    r = render(cyc)
    assert not r["problems"], r["problems"]
    bx = [r["boxes"][f"s{i}"] for i in range(5)]
    for i, a in enumerate(bx):
        for c in bx[i + 1:]:
            assert (a["x"] + a["w"] <= c["x"] or c["x"] + c["w"] <= a["x"]
                    or a["y"] + a["h"] <= c["y"] or c["y"] + c["h"] <= a["y"])
    assert not [c for c in r["checks"] if c["id"] == "overlap" and c["level"] != "ok"]


def test_badges_on_links_and_groups_and_a_map_shared_by_the_panels():
    from benchanalyst.schematics.render import render
    r = render({"kind": "abstract", "style": "science", "arrangement": "flow", "legend": False,
                "panel_style": "none",
                "panels": [{"id": "wt", "title": "Virus", "items": [
                    {"id": "grp", "glyph": "zebrafish", "count": 6, "label": "Clutch", "mark": "up", "step": 1},
                    {"id": "txt", "glyph": "text", "label": "Scored at 5 dpf", "step": 2}]},
                    {"id": "vlp", "title": "Particle", "items": [{"id": "p", "glyph": "virus", "label": ""}]}],
                "links": [{"from": "wt", "to": "vlp", "step": 3}, {"from": "grp", "to": "txt", "step": "a"}],
                "under": {"tracks": [{"type": "genome", "length": 3000, "domains": [
                    {"start": 100, "end": 2000, "label": "ORF1"}, {"start": 2100, "end": 2900, "label": "S"}]}]}})
    assert not r["problems"], r["problems"]
    svg = r["svg"]
    for n in ("1", "2", "3", "a"):
        assert f'data-step="{n}"' in svg
    assert 'id="under-model"' in svg and ">ORF1<" in svg
    u = [b for k, b in r["boxes"].items() if k.startswith("under--")]
    assert u and min(b["y"] for b in u) > max(r["boxes"]["wt"]["y"] + r["boxes"]["wt"]["h"] - 1,
                                              r["boxes"]["vlp"]["y"] + r["boxes"]["vlp"]["h"] - 1)
    assert max(b["x"] + b["w"] for b in u) - min(b["x"] for b in u) > r["w_pt"] * .6     # across both panels


def test_gene_states_show_which_genes_are_on_and_a_pale_row_colour_is_kept():
    from benchanalyst.schematics.render import render

    def grid(style):
        return render({"kind": "abstract", "style": style, "arrangement": "grid", "legend": False,
                       "rows": [{"label": "Shutdown", "color": "#BDD3EA"}, {"label": "Restart"}],
                       "panels": [{"title": "Wild type", "items": [
                           {"id": "a", "glyph": "gene_states", "label": "",
                            "pose": {"genes": ["off", "off"], "lesion": True}},
                           {"id": "b", "glyph": "gene on off", "label": "", "pose": {"genes": ["on", "on"]}}]}]})
    r = grid("cell")
    assert not r["problems"], r["problems"]
    assert r["spec"]["panels"][0]["items"][0]["pose"]["genes"] == ["off", "off"]      # a short list is a pose value
    assert r["spec"]["panels"][0]["items"][1]["glyph"] == "gene_states"
    a = re.search(r'<g id="a".*?</g>', r["svg"], re.S).group(0)
    b = re.search(r'<g id="b".*?</g>', r["svg"], re.S).group(0)
    assert a.count(">OFF<") == 2 and ">ON<" not in a and b.count(">ON<") == 2
    assert 'fill="#BDD3EA"' in r["svg"]                  # the pale colour asked for is the wash, not a paler one
    line = grid("line")
    assert not line["problems"] and "fill-opacity" not in re.search(r'<g id="a".*?</g>', line["svg"], re.S).group(0)
    import xml.dom.minidom
    xml.dom.minidom.parseString(line["svg"])


def test_a_scene_member_can_emit_dots_and_take_a_pose():
    from benchanalyst.schematics.render import render
    r = render({"kind": "abstract", "style": "cell", "arrangement": "flow", "legend": False,
                "panels": [{"title": "Niche", "items": [{"id": "sc", "scene": "tissue", "label": "", "contents": [
                    {"glyph": "macrophage", "label": "Macrophage", "at": [.35, .5],
                     "secretes": {"color": "#D0345E", "label": "Cytokine", "count": 10}},
                    {"glyph": "late_blastocyst", "label": "Embryo", "at": [.8, .4], "pose": {"epi": "#FFD400"}},
                    {"glyph": "bacterium", "label": "Bacteria", "count": 3}]}]}]})
    assert not r["problems"], r["problems"]
    g = re.search(r'<g id="sc-1-1-emits".*?</g>', r["svg"], re.S).group(0)
    assert g.count("<circle") == 10 and ">Cytokine<" in g
    assert "#FFD400" in r["svg"] or "#ffd400" in r["svg"]
    b = r["boxes"]["sc"]                    # every dot is inside the scene's frame
    for cx, cy in re.findall(r'cx="([\d.]+)" cy="([\d.]+)"', g):
        assert b["x"] <= float(cx) <= b["x"] + b["w"] and b["y"] <= float(cy) <= b["y"] + b["h"]


def test_emitted_dots_stay_close_to_their_member_and_follow_its_outline():
    from benchanalyst.schematics.render import render
    r = render({"kind": "abstract", "style": "cell", "arrangement": "flow", "legend": False,
                "panels": [{"title": "", "items": [{"id": "sc", "scene": "cell", "label": "", "contents": [
                    {"glyph": "bacterium", "label": "", "named": "none", "at": [.5, .5],
                     "emits": {"count": 20, "label": "Toxin"}}]}]}]})
    assert not r["problems"], r["problems"]
    g = re.search(r'<g id="sc-1-1-emits".*?</g>', r["svg"], re.S).group(0)
    dots = [(float(x), float(y)) for x, y in re.findall(r'cx="([\d.]+)" cy="([\d.]+)"', g)]
    assert len(dots) == 20
    xs, ys = [x for x, _ in dots], [y for _, y in dots]
    frame = r["boxes"]["sc"]
    # a rod's cloud is long and low, like the rod, and takes a small part of the cell, not a ring across it
    assert max(xs) - min(xs) > (max(ys) - min(ys)) * 1.25
    assert max(xs) - min(xs) < frame["w"] * .5 and max(ys) - min(ys) < frame["h"] * .5
    ty = float(re.search(r'<text[^>]* y="([\d.]+)"', g).group(1))
    assert 0 < ty - max(ys) < (max(ys) - min(ys)) * .5       # and its name is just under the cloud


def test_a_follicular_dendritic_cell_is_a_branched_cell_with_antigen_at_its_tips():
    from benchanalyst.schematics import glyphs as G
    from benchanalyst.schematics import styles as S
    from benchanalyst.schematics.svg import Doc
    import xml.etree.ElementTree as ET

    def drawn(style, **pose):
        doc = Doc(S.get(style), 100, 100)
        return G.draw(doc, "fdc", 50, 50, 60, 54, params=pose)
    six, four, bare = drawn("nature"), drawn("nature", arms=4), drawn("nature", antigen=False, nucleus=False)
    tip = S.get("nature").color("inhibit")
    assert six.count(f'fill="{tip}"') == 6 and four.count(f'fill="{tip}"') == 4 and tip not in bare
    assert bare.count("<ellipse") < six.count("<ellipse")
    for style in ("nature", "cell", "line", "dark"):
        ET.fromstring(f'<svg xmlns="http://www.w3.org/2000/svg">{drawn(style)}</svg>')


# ---------------------------------------------------------------------- round 5: diagrams, corners, plainer panels
_DIAGRAM = {"kind": "abstract", "arrangement": "zoom", "size": {"preset": "double"},
            "panels": [{"id": "top", "title": "", "arrows": "none", "items": [
                {"id": "c1", "scene": "cell", "label": "Resting", "contents": [{"glyph": "nucleus", "label": ""}]},
                {"id": "c2", "scene": "cell", "label": "Active", "contents": [
                    {"glyph": "disc", "count": 5, "size": .4, "label": ""},
                    {"glyph": "aster", "count": 3, "label": ""}]}]},
                {"id": "det", "title": "", "diagram": {
                    "region": {"shape": "disc", "at": [.5, .5], "r": .45, "color": "#CFE7DB"},
                    "entities": [{"id": "wnt", "glyph": "ligand", "label": "Wnt", "at": [.3, .25]},
                                 {"id": "fz", "glyph": "ligand", "label": "", "at": [.45, .5], "highlight": True},
                                 {"id": "fil", "glyph": "actin", "label": "", "at": [.58, .45], "angle": -70},
                                 {"id": "out", "glyph": "ligand", "label": "Monomer", "at": [.72, .8]},
                                 {"id": "note", "glyph": "text", "label": "Branching", "at": [.56, .12]}],
                    "relations": [{"from": "wnt", "to": "fz", "label": "I"},
                                  {"id": "leave", "from": "fil", "to": "out", "label": "II"},
                                  {"from": "wnt", "to": "leave", "type": "inhibits"}],
                    "inset": {"corner": "top right", "nodes": ["Wnt", "Actin"], "arrows": [
                        {"from": "Wnt", "to": "Wnt", "label": "I"}, {"from": "Wnt", "to": "Actin", "label": "II"},
                        {"from": "Actin", "to": "Wnt", "label": "III", "type": "inhibits"},
                        {"from": "Actin", "to": "Actin", "label": "IV"}]}}}],
            "zoom": {"from": "c2", "to": "det"},
            "legend": [{"glyph": "ligand", "label": "Wnt"},
                       {"glyph": "ligand", "label": "Wnt bound", "highlight": True},
                       {"glyph": "actin", "label": "Filament"}],
            "legend_place": "inside", "legend_corner": "left"}


def test_a_zoom_detail_can_be_a_disc_with_placed_entities_an_inset_network_and_the_key_inside():
    from benchanalyst.schematics.render import render
    for style in ("nature", "cell", "line"):
        r = render(_DIAGRAM, style)
        assert not r["problems"], r["problems"]
        b = r["boxes"]
        for eid in ("det-region", "det-key", "det-inset", "wnt", "fz", "fil", "out", "note", "leave"):
            assert f'id="{eid}"' in r["svg"], (style, eid)
        assert 'id="legend"' not in r["svg"]                 # the key is in the panel, not a row under it
        assert 'data-shape="disc"' in r["svg"] and "<circle" in re.search(
            r'<g id="det-region".*?</g>', r["svg"], re.S).group(0)
        panel = b["det"]
        for eid in ("det-key", "det-inset", "det-region", "wnt", "out"):      # all inside the detail's frame
            assert panel["x"] - .5 <= b[eid]["x"] and b[eid]["x"] + b[eid]["w"] <= panel["x"] + panel["w"] + .5, eid
            assert panel["y"] - .5 <= b[eid]["y"] and b[eid]["y"] + b[eid]["h"] <= panel["y"] + panel["h"] + .5, eid
        assert b["det-key"]["x"] < b["det-region"]["x"] < b["det-inset"]["x"]
        # entities sit where "at" says: wnt upper left of fz, which is inside the disc
        assert b["wnt"]["x"] < b["fz"]["x"] and b["wnt"]["y"] < b["fz"]["y"]
        reg = b["det-region"]
        assert reg["x"] < b["fz"]["x"] < reg["x"] + reg["w"]
    r = render(_DIAGRAM, "nature")
    assert render(r["spec"], "nature")["spec"] == r["spec"]              # read as itself
    for preset in ("single", "double"):
        for scale in (.8, 1.0, 1.3, 1.6):
            r = render(dict(_DIAGRAM, size={"preset": preset, "scale": scale}), "nature")
            assert not r["problems"], (preset, scale, r["problems"])
            assert r["boxes"]["det-inset"]["x"] + r["boxes"]["det-inset"]["w"] <= r["w_pt"]


def _scene_spec(**extra):
    return {"kind": "abstract", "arrangement": "bands", "legend": False, "size": {"preset": "single"},
            "panels": [{"title": "", "arrows": "none", "items": [
                dict({"id": "sc", "scene": "circle", "label": "", "contents": [
                    {"glyph": "disc", "label": "B cell", "at": [[.3, .4]], "color": "#6CC5DA"},
                    {"glyph": "disc", "label": "T cell", "at": [[.6, .3]], "color": "#39B14B"},
                    {"glyph": "disc", "label": "Daughter", "named": "none", "count": 4,
                     "at": [[.3, .75], [.48, .72], [.62, .8], [.45, .9]]}],
                    "links": [{"from": "B cell", "to": "T cell", "touching": True, "label": "(1)"},
                              {"from": "Daughter", "to": "Daughter", "type": "divides"}]}, **extra),
                {"id": "wedge", "glyph": "gradient", "label": "Affinity", "corner": "bottom right"}]}]}


def test_touching_holds_for_placed_members_and_a_wedge_sits_on_the_scenes_corner():
    from benchanalyst.schematics.render import render
    for style in ("nature", "science", "cell"):
        r = render(_scene_spec(), style)
        assert not r["problems"], r["problems"]
        svg = r["svg"]

        def centre(eid):
            g = re.search(rf'<g id="{eid}"[^>]*><circle cx="([\d.]+)" cy="([\d.]+)"', svg)
            return float(g.group(1)), float(g.group(2))
        sc = r["boxes"]["sc"]
        a, b = centre("sc-1-1"), centre("sc-2-1")
        dist = ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** .5
        # given places 0.3 of the frame apart, the second is drawn against the first
        assert dist < sc["w"] * .2, (style, dist, sc["w"])
        lab = re.search(r'<g id="sc-link1".*?<text[^>]* x="([\d.]+)" y="([\d.]+)"', svg, re.S)
        lx, ly = float(lab.group(1)), float(lab.group(2))
        mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        assert ((lx - mid[0]) ** 2 + (ly - mid[1]) ** 2) ** .5 < dist * .9       # the number beside the contact
        assert 'class="sc-el sc-relation sc-divides"' in svg and svg.count("sc-divides") == 1
        w = r["boxes"]["wedge"]              # on the corner: its right edge on the scene's, lapping its foot
        assert abs((w["x"] + w["w"]) - (sc["x"] + sc["w"])) < 1.5
        assert sc["y"] + sc["h"] * .8 < w["y"] and w["y"] + w["h"] <= sc["y"] + sc["h"] + 1
        assert w["w"] < sc["w"] * .45
    r = render(_scene_spec(), "nature")
    assert render(r["spec"], "nature")["spec"] == r["spec"]
    for preset in ("single", "double"):
        for scale in (.8, 1.0, 1.3, 1.6):
            r = render(dict(_scene_spec(), size={"preset": preset, "scale": scale}), "nature")
            assert not r["problems"], (preset, scale)


def test_a_scene_frame_can_be_any_element_and_carry_a_badge():
    from benchanalyst.schematics.render import render
    sp = _scene_spec(frame={"glyph": "macrophage", "pose": {}}, badge="chip")
    sp["panels"][0]["items"][0]["contents"] = [{"glyph": "bacterium", "count": 3, "label": "Rod"}]
    sp["panels"][0]["items"][0]["links"] = []
    for style in ("cell", "nature", "line"):
        r = render(sp, style)
        assert not r["problems"], r["problems"]
        assert 'id="sc-frame"' in r["svg"] and 'data-frame="glyph"' in r["svg"] and 'id="sc-badge"' in r["svg"]
        for k in (1, 2, 3):                  # the contents are drawn with it
            assert f'id="sc-1-{k}"' in r["svg"]
    out = render(sp, "cell")["spec"]
    assert out["panels"][0]["items"][0]["scene"]["frame_glyph"] == "macrophage"
    assert render(out, "cell")["spec"] == out
    # an element not drawn yet falls back to a plain cell, with a note
    sp2 = _scene_spec(frame={"glyph": "no_such_cell_xyz"})
    r = render(sp2, "cell")
    assert not r["problems"] and any("no_such_cell_xyz" in n for n in r["notes"])


def test_cells_plainer_manner_grey_panels_an_ellipse_strip_and_measures_as_words():
    from benchanalyst.schematics.render import render
    sp = {"kind": "abstract", "style": "cell", "arrangement": "compare", "panel_color": "grey",
          "strip_style": "ellipse", "measure_style": "word",
          "strip": {"title": "", "color": "#E8622C", "items": [{"glyph": "rnap", "label": "Polymerase"},
                                                               {"glyph": "proteasome", "label": "Proteasome"}]},
          "panels": [{"id": "a", "title": "Wild type", "step": 1, "items": [{"glyph": "zebrafish", "label": "Fish"}]},
                     {"id": "b", "title": "Mutant", "step": 2, "items": [{"glyph": "zebrafish", "label": "Fish"}]}],
          "compare": [{"label": "Reporter", "values": [1, 3], "colors": ["#5B2A86", "#5B2A86"]},
                      {"label": "Survival", "values": [3, 1], "colors": ["#C0392B", "#C0392B"]}]}
    r = render(sp)
    assert not r["problems"], r["problems"]
    svg = r["svg"]
    pa, pb = (re.search(rf'<g id="{i}" class="sc-el sc-panel".*?</g>', svg, re.S).group(0) for i in "ab")
    assert 'fill="#EDEDED"' in pa and 'fill="#EDEDED"' in pb          # one plain grey for every panel
    assert "sc-step-outline" in pa and "sc-step-outline" in pb         # a thin circled number before the title
    strip = re.search(r'<g id="strip" class="sc-el sc-panel".*?</g>', svg, re.S).group(0)
    assert "<ellipse" in strip and "<rect" not in strip and "#E8622C" in strip
    table = re.search(r'<g id="compare".*?</g>\s*(?=<g|</g>)', svg, re.S).group(0)
    assert 'rx=' not in table                                          # no pills, no box round the table
    lab = re.search(r'<text[^>]*id="compare-0-label"[^>]*>', svg).group(0)
    assert 'fill="#5B2A86"' in lab and 'font-weight="bold"' in lab
    assert render(r["spec"])["spec"] == r["spec"]
    assert r["spec"]["panel_color"] == "#EDEDED" and r["spec"]["strip_style"] == "ellipse"
    for style in ("nature", "line", "dark"):
        assert not render(sp, style)["problems"]
    for scale in (.8, 1.0, 1.3, 1.6):
        assert not render(dict(sp, size={"preset": "abstract", "scale": scale}))["problems"]


def test_numbers_set_large_close_up_carry_an_arrow_and_an_item_can_be_a_small_chart():
    from benchanalyst.schematics.render import render
    sp = {"kind": "abstract", "style": "science", "arrangement": "bands", "panel_style": "none", "legend": False,
          "size": {"preset": "science_double"},
          "panels": [{"title": "", "arrows": "none", "items": [
              {"id": "s1", "text": "86%", "size": 1.6, "label": "One dose", "sub": "(81-91)", "arrow": True},
              {"id": "s2", "text": "95%", "size": 1.6, "label": "Two doses", "sub": "(92-97)", "arrow": True}]},
              {"title": "", "arrows": "none", "items": [{"id": "s3", "text": "12%", "label": "No dose"}]},
              {"title": "", "arrows": "none", "items": [
                  {"glyph": "zebrafish", "label": "Fish"},
                  {"id": "ch", "chart": {"type": "heat", "x": "Dose", "y": "Titre", "title": "Growth"}, "label": ""}]}]}
    for style in ("science", "nature", "cell"):
        r = render(sp, style)
        assert not r["problems"], r["problems"]
        b = r["boxes"]
        assert 'id="s1-arrow"' in r["svg"] and 'data-chart="heat"' in r["svg"]
        assert abs(b["s1"]["y"] - b["s2"]["y"]) < .5                     # the numbers of a row on one line
        if style != "cell":
            # an unframed row of numbers is as tall as number, caption and second line: the next row follows close
            assert b["s3"]["y"] - (b["s1"]["y"] + b["s1"]["h"]) < b["s1"]["h"] * 4.2
        assert b["ch"]["w"] > 30 and b["ch"]["h"] > 22
    r = render(sp, "science")
    assert render(r["spec"], "science")["spec"] == r["spec"]
    for scale in (.8, 1.0, 1.3, 1.6):
        assert not render(dict(sp, size={"preset": "double", "scale": scale}), "science")["problems"]


def test_an_enlarged_item_in_a_band_grows_and_its_band_with_it():
    from benchanalyst.schematics.render import render

    def spec(size):
        plant = {"id": "p", "glyph": "flowering_plant", "label": "Adult"}
        if size:
            plant["size"] = size
        return {"kind": "abstract", "style": "cell", "arrangement": "bands", "panels": [
            {"title": "Wild type", "items": [{"glyph": "seedling", "label": "Seedling"},
                                             {"glyph": "protein", "label": "A long name for a factor here"}, plant]},
            {"title": "Mutant", "items": [{"glyph": "seedling", "label": "Seedling"}, {"glyph": "rosette",
                                                                                       "label": "Rosette"}]}]}
    a, b = render(spec(None)), render(spec(2))
    assert not a["problems"] and not b["problems"]
    assert not any("size.scale" in n for n in b["notes"])               # nothing is stepped down for it
    assert b["boxes"]["p"]["h"] > a["boxes"]["p"]["h"] * 1.5
    assert b["h_mm"] >= a["h_mm"]
    for scale in (.8, 1.0, 1.3, 1.6):
        r = render(dict(spec(2), size={"preset": "abstract", "scale": scale}))
        assert not r["problems"]
        p = r["boxes"]["p"]
        assert p["y"] > 0 and p["y"] + p["h"] < r["h_pt"]


# ---- elements drawn from life: posed receptors, animals cut open, tissue strips, ruffled cells
def _drawn(name, style="nature", color=None, **pose):
    from benchanalyst.schematics import glyphs as G
    from benchanalyst.schematics import styles as S
    from benchanalyst.schematics.svg import Doc
    doc = Doc(S.get(style), 200, 200)
    g = G.GLYPHS[name]
    return G.draw(doc, name, 100, 100, g.w * 2, g.h * 2, color=color, params=pose) + "".join(doc.defs.values())


LIFE_POSES = {
    "gpcr": [{"view": "bundle"}, {"view": "bundle", "loop": "wide"}, {"view": "bundle", "loop": "close"},
             {"view": "bundle", "loop": "left"}, {"view": "bundle", "loop": "wide", "ghosts": True},
             {"view": "bundle", "loop": "wide", "loop_color": "#2E66B5"},
             {"view": "bundle", "loop": "wide", "probes": True},
             {"view": "bundle", "loop": "wide", "probes": ["#2E9E7A", "#B5338A"]},
             {"view": "bundle", "ligand": True}, {"view": "bundle", "ligand": {"color": "#D9B36C"}},
             {"view": "bundle", "ligand": {"color": "#D9B36C", "label": "Agonist"}},
             {"view": "bundle", "ligand": {"color": "#D9B36C", "label": "Agonist", "side": "left"}},
             {"loop": "close", "probes": True}, {"loop": "close", "probes": ["#2E9E7A", "#B5338A"]},
             {"ligand": {"label": "Agonist"}}],
    "mouse": [{"organ": "lung"}, {"organ": "lung", "cutaway": True}, {"organ": "liver", "cutaway": True},
              {"organ": "gut", "cutaway": True}, {"organ": "brain", "cutaway": True},
              {"organ": "lung", "cutaway": True, "organ_color": "#5B8FD9"},
              {"organ": "lung", "cutaway": True, "arrows": True},
              {"organ": "lung", "cutaway": True, "arrows": True, "arrow_color": "#5B2D90"}],
    "rat": [{"organ": "lung"}, {"organ": "gut", "cutaway": True}, {"organ": "brain", "cutaway": True, "arrows": True}],
    "macrophage_ruffled": [{}, {"blebbing": "right"}, {"blebbing": "left"}, {"blebbing": "all"}, {"nucleus": False},
                           {"blebbing": "right", "nucleus": False}],
    "epithelium_section": [{}, {"senescent": 1}, {"senescent": 2}, {"infected": True}, {"signals": 4},
                           {"signals": 9}, {"cells": 8}, {"senescent": 1, "infected": True, "signals": 12},
                           {"colors": ["#D9C2F0", "#F2C48D"]}],
    "coronavirus": [{"shaded": True}, {"shaded": True, "detail": True}, {"shaded": True, "proteins": ["S", "M"]},
                    {"shaded": True, "empty": True}, {"shaded": True, "detail": True, "empty": True}],
    "eight_cell": [{"irregular": True}], "blastocyst": [{"irregular": True}],
    "morula": [{"irregular": True}, {"irregular": True, "inner": "#F26B21"}],
    "early_blastocyst": [{"irregular": True}, {"irregular": True, "inner": "#F26B21"}],
    "late_blastocyst": [{"irregular": True}, {"irregular": True, "epi": "#FFD92F"},
                        {"irregular": True, "epi": "#FFD92F", "pre": "#C2338F"}],
    "scfv": [{}, {"colors": ["#9BD3E0", "#C9E8EF"]}, {"stalk": False}],
    "receptor_y": [{}, {"tips": True}],
    "b_cell": [{"receptors": 6}, {"receptors": 4}, {"receptors": 6, "receptor_color": "#777777"}],
    "t_cell": [{"receptors": 5}], "disc": [{"receptors": 8}, {"receptors": 8, "receptor_color": "#777777"}],
    "te_excised": [{"site": "TTGAT"}, {"cuts": True}, {"site": "TTGAT", "cuts": True, "lower_copy": True}],
    "plant": [{"stage": "juvenile"}, {"stage": "rosette"}, {"stage": "flowering"}, {"stage": "bushy"}],
    "protein_lobed": [{}, {"lobes": 3}, {"cleft": True}, {"cut": True}, {"lobes": 3, "cleft": True, "cut": True},
                      {"lobes": 3, "colors": ["#C9C9C9", "#F08A70", "#7FB6D9"]}],
}


def test_every_element_drawn_from_life_is_valid_in_every_style_and_each_pose_key_changes_it():
    import xml.etree.ElementTree as ET
    for name, poses in LIFE_POSES.items():
        seen = {_drawn(name)}                        # the plain drawing; every pose must differ from it
        for pose in poses:
            for style in ("nature", "science", "cell", "line", "dark", "soft3d"):
                svg = _drawn(name, style, **pose)
                ET.fromstring(f'<svg xmlns="http://www.w3.org/2000/svg">{svg}</svg>')
                assert not re.search(r"\b[mlcqz]-?\d", svg.split("<defs")[0]) and "nan" not in svg, (name, pose)
            one = _drawn(name, **pose)
            assert (one not in seen) or pose == {}, (name, pose)      # each pose is a drawing of its own
            seen.add(one)


def test_an_element_with_no_pose_is_drawn_as_it_always_was():
    import hashlib
    # the geometry of the plain drawing (colours and line weights taken out), as it was before poses were added
    # the mouse and the rat were redrawn flat, in views (fauna.py); its new plain drawing is fixed here from then on.
    # The lymphocytes and the pre-implantation embryos were redrawn with the cell kit (a membrane band round the
    # cytoplasm, organelles and nucleoli when drawn large); their new plain drawings are fixed here from then on.
    was = {"gpcr": "a48909f3dc35", "mouse": "ce784d019264", "rat": "5ace385941c5", "disc": "b8527dd6a694",
           "t_cell": "d8ec5fc3229f", "b_cell": "10c2c345ea30", "coronavirus": "ba60866cb5ea",
           "eight_cell": "728cb9635b83", "morula": "11f14233ebd4", "early_blastocyst": "d5a3567281a2",
           "late_blastocyst": "98644b9f0470", "blastocyst": "77a8c9230131", "te_excised": "68dde6a5ec58",
           "plant": "16cfbbeb31ab"}
    # plant: drawn at this size it now takes its detailed version on purpose (soil, root hairs, leaf veins, a bud)
    from benchanalyst.schematics import glyphs as G
    from benchanalyst.schematics import styles as S
    from benchanalyst.schematics.svg import Doc
    for name, digest in was.items():
        doc = Doc(S.get("nature"), 200, 200)
        g = G.GLYPHS[name]
        svg = G.draw(doc, name, 100, 100, g.w * 2, g.h * 2)
        svg = re.sub(r'#[0-9A-Fa-f]{3,8}|stroke-width="[^"]*"|url\(#[^)]*\)|fill-opacity="[^"]*"', "", svg)
        assert hashlib.sha1(svg.encode()).hexdigest()[:12] == digest, name
        # a pose key the element does not know changes nothing
        assert _drawn(name) == _drawn(name, flavour="none")


def test_the_bundle_receptor_is_seven_overlapping_cylinders_taller_than_its_bilayer():
    bundle = _drawn("gpcr", view="bundle")
    rods = re.findall(r'<path d="(M[^"]*Q[^"]*)"', bundle)
    assert len(rods) == 7
    ys = [float(y) for d in rods for y in re.findall(r"[-\d.]+,([-\d.]+)", d)]
    h = 72                                               # the element was drawn 72 pt high; its bilayer is 30% of that
    assert max(ys) - min(ys) > 1.9 * .3 * h
    xs = sorted((min(float(x) for x in re.findall(r"([-\d.]+),[-\d.]+", d)),
                 max(float(x) for x in re.findall(r"([-\d.]+),[-\d.]+", d))) for d in rods)
    assert all(b[0] < a[1] for a, b in zip(xs, xs[1:]))  # each helix overlaps the next one along
    named = _drawn("gpcr", view="bundle", loop="close", probes=["#2E9E7A", "#B5338A"],
                   ligand={"color": "#D9B36C", "label": "Agonist"})
    assert ">Agonist</text>" in named and named.count('fill="#2E9E7A"') == 2 and named.count('fill="#B5338A"') == 2
    assert _drawn("gpcr", loop="close", probes=True) == _drawn("gpcr", loop="close", probes="yes")
    from benchanalyst.schematics import glyphs as G
    assert G.part_at("gpcr", "pocket") and G.part_at("gpcr", "loop tip") != G.part_at("gpcr", "loop tip",
                                                                                      {"loop": "close"})
    assert G.part_at("epithelium_section", "senescent cell") and G.part_at("macrophage_ruffled", "blebs")
    assert G.part_at("macrophage_ruffled", "blebs")[0] > .5 > G.part_at("macrophage_ruffled", "blebs",
                                                                         {"blebbing": "left"})[0]


def test_a_tissue_strip_counts_its_cells_and_a_blebbing_cell_is_dotted_on_that_side():
    red, tri = "#C9303A", "#B8323A"
    plain, sick = _drawn("epithelium_section"), _drawn("epithelium_section", senescent=2, signals=7, infected=True)
    assert red not in plain and sick.count(f'fill="{red}"') == 2 and sick.count(f'fill="{tri}"') == 7
    assert _drawn("epithelium_section", cells=8).count("<rect") == 8 and plain.count("<rect") == 6
    whole, half = _drawn("macrophage_ruffled"), _drawn("macrophage_ruffled", blebbing="right")
    assert "stroke-dasharray" not in whole and half.count("<circle") >= 8
    xs = [float(x) for x in re.findall(r'<circle cx="([\d.]+)"', half)]
    assert min(xs) > 100                                  # the free vesicles are all on the blebbing side
    assert _drawn("macrophage_ruffled", blebbing="left").count("<circle") == half.count("<circle")
    cut = _drawn("mouse", color="#8E9499", organ="lung", organ_color="#5B8FD9", cutaway=True, arrows=True)
    assert cut.count('fill="#5B8FD9"') == 1 and len(cut) > len(_drawn("mouse", color="#8E9499", organ="lung"))
    for n in (4, 6, 9):
        assert _drawn("disc", receptors=n).count("<path") == n


def test_the_new_elements_are_found_by_what_a_model_would_call_them_and_draw_in_a_figure():
    from benchanalyst.schematics import glyphs as G
    for said, name in (("ruffled macrophage", "macrophage_ruffled"), ("scFv", "scfv"), ("BCR", "receptor_y"),
                       ("epithelial barrier", "epithelium_section"), ("lobed protein", "protein_lobed")):
        assert G.find(said).name == name
    spec = {"kind": "abstract", "arrangement": "flow", "legend": False, "panels": [
        {"title": "Healthy", "items": [{"glyph": "epithelium_section", "label": "Barrier"},
                                       {"glyph": "mouse", "label": "Lung", "pose": {
                                           "organ": "lung", "cutaway": True, "organ_color": "#5B8FD9"}}]},
        {"title": "Aged", "items": [{"glyph": "epithelium_section", "label": "Barrier", "pose": {
            "senescent": 1, "signals": 6}}, {"glyph": "macrophage_ruffled", "label": "Macrophage", "pose": {
                "blebbing": "right"}}]}]}
    for style in ("cell", "nature", "science"):
        r = render(spec, style)
        assert not r["problems"], r["problems"]
        assert "sc-glyph-epithelium_section" in r["svg"] and "#5B8FD9" in r["svg"]
        again = render(r["spec"], style)
        assert again["spec"] == r["spec"]                 # a saved spec is read as itself, poses included


def test_a_grid_cell_holds_a_drawing_with_its_gauge_and_an_enlarged_drawing_fills_its_cell():
    from benchanalyst.schematics.render import render

    def spec(size=None, style_="vertical"):
        def cell(i, level):
            it = {"id": f"t{i}", "glyph": "epithelium", "label": "", "meter": level,
                  "scale": ["Low inflammation", "High inflammation"], "meter_style": style_}
            if size:
                it["size"] = size
            return it
        return {"kind": "abstract", "arrangement": "grid", "panel_style": "none", "legend": False,
                "size": {"preset": "science_double"},
                "rows": [{"label": "Young", "color": "#FBE3CC"}, {"label": "Aged", "color": "#F3CFCF"}],
                "columns": [{"title": "Resting", "items": [cell(1, .1), cell(2, .4)]},
                            {"title": "Wounded", "items": [cell(3, .6), cell(4, .95)]}]}
    for style in ("science", "nature", "cell", "line"):
        for ms in ("vertical", "horizontal"):
            r = render(spec(style_=ms), style)
            assert not r["problems"], (style, ms, r["problems"])
            b = r["boxes"]
            for i in (1, 2, 3, 4):           # the drawing at the left of its gauge, both in the cell
                g, m = b[f"t{i}"], b[f"t{i}-meter"]
                assert g["x"] + g["w"] <= m["x"] + 1.5, (style, ms, i)
            assert ("sc-meter-vertical" in r["svg"]) == (ms == "vertical")
    a, big = render(spec(), "science"), render(spec(2), "science")
    assert big["boxes"]["t1"]["h"] > a["boxes"]["t1"]["h"] * 1.4       # "size" is seen in a grid cell
    assert big["h_mm"] > a["h_mm"]                                      # and the row grows for it
    assert render(a["spec"], "science")["spec"] == a["spec"]
    assert a["spec"]["panels"][0]["items"][0]["meter_style"] == "vertical"
    for scale in (.8, 1.0, 1.3, 1.6):
        for preset in ("single", "double"):
            assert not render(dict(spec(1.5), size={"preset": preset, "scale": scale}), "science")["problems"]
