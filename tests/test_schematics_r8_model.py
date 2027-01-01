"""Working models, round 8: parts of a drawn complex with soft shading, a cartoon whose named parts and branches
do not widen its row, a plain "?" on a proposed step, a long locus loop with an array on it, loose scraps round a
complex, a step number on its name's line, a receptor whose cloud of strands takes no room in the row, a relation
that merges into another without a head, and a told bend that meets its target head on."""

import math
import re

from benchanalyst.schematics import render
from benchanalyst.schematics import styles
from benchanalyst.schematics.layouts import model as M
from benchanalyst.schematics.spec import guide, normalize

STYLES = ("nature", "cell", "science")


def _clean(r):
    assert not r["problems"], r["problems"]
    assert not [c for c in r["checks"] if c["id"] in ("clipped", "overlap") and c["level"] != "ok"], r["checks"]


def _group(svg, eid):
    m = re.search(rf'<g id="{re.escape(eid)}"[^>]*>(.*?)</g>', svg, re.S)
    assert m, eid
    return m.group(1)


BODY = {"glyph": "protein_part", "pose": {"shape": "body"}, "color": "#C9C9C9", "size": 1.5, "stretch": 1.25}
CORE = {"glyph": "protein_part", "pose": {"shape": "oval", "hook": True}, "color": "#F07F6A", "at": [0.2, -0.17]}
LID = {"glyph": "protein_part", "pose": {"shape": "saddle"}, "color": "#4F9DC6", "at": [0.03, -0.6]}

# a clock complex in a bacterium: it binds RNA, cuts it, lets a factor go that sits on a gene's long locus
TOON = {
    "kind": "model", "layout": "cartoon", "legend": False, "shaded": True, "numbering": "circle",
    "container": {"label": "", "glyph": "bacterium"},
    "entities": [
        {"id": "rest", "label": "Clock complex", "complex": [BODY, dict(CORE, label="KaiC"), dict(LID, label="KaiB")]},
        {"id": "bound", "label": "RNA bound", "complex": [
            BODY, CORE, LID, {"glyph": "rna", "color": "#9A9A9A", "size": 0.32, "scatter": 3}]},
        {"id": "frag", "label": "RNA cut", "glyph": "rna", "size": 0.4, "count": 3, "step": 1, "branch": "up",
         "label_side": "right"},
        {"id": "sigma", "label": "Factor let go", "glyph": "protein_part", "pose": {"shape": "tricorn"},
         "color": "#A9D3E8", "size": 0.8, "branch": "up"},
        {"id": "pieces", "label": "", "released": True, "step": 3, "branch": "down", "complex": [
            {"glyph": "protein_part", "pose": {"shape": "shield"}, "color": "#4F9DC6", "label": "KaiB-C", "size": .7},
            {"glyph": "protein_part", "pose": {"shape": "cloud"}, "color": "#CFE3F1", "label": "KaiA"}]},
        {"id": "gene", "label": "per", "glyph": "gene", "locus": "long", "array": True},
        {"id": "on", "label": "", "glyph": "protein_part", "pose": {"shape": "tricorn"}, "color": "#A9D3E8",
         "size": 0.7, "with": ["gene"]},
        {"id": "expr", "label": "Gene expression", "glyph": "text", "step": 2}],
    "relations": [
        {"from": "rest", "to": "bound", "type": "converts"},
        {"from": "bound", "to": "frag", "type": "converts"},
        {"from": "bound", "to": "sigma", "type": "converts"},
        {"id": "maybe", "from": "bound", "to": "pieces", "type": "converts", "hypothesis": True},
        {"from": "sigma", "to": "gene", "type": "converts"},
        {"from": "gene", "to": "expr", "type": "converts"}]}


def test_a_protein_part_takes_soft_shading_where_the_style_shades_or_the_spec_says():
    def one(style, **pose):
        r = render({"kind": "model", "layout": "cartoon", "legend": False,
                    "entities": [{"id": "a", "label": "Part", "glyph": "protein_part",
                                  "pose": dict({"shape": "body"}, **pose)}], "relations": []}, style)
        assert not r["problems"], (style, r["problems"])
        return r["svg"]
    for style in styles.STYLES:
        shades = one(style).count("sc-part-shade")
        want = 0                                          # no style shades a part by itself now (cel fills do it)
        assert shades == want, (style, shades)
        asked = one(style, shaded=True).count("sc-part-shade")
        assert asked == (0 if style == "line" else 2), (style, asked)
        assert one(style, shaded=False).count("sc-part-shade") == 0
    svg = one("science", shaded=True)
    assert "<clipPath" in svg and "feGaussianBlur" in svg            # kept inside the outline, soft edges
    for d in re.findall(r'class="sc-part-shade" d="([^"]+)"', svg):
        assert re.fullmatch(r"[MLCQZ\d\s.,-]+", d)                   # absolute commands only
    # the figure's "shaded" reaches every part that does not say itself
    r = render(TOON, "science")
    assert r["svg"].count("sc-part-shade") >= 2 * 8
    off = render(dict(TOON, shaded=False), "cell")
    assert off["svg"].count("sc-part-shade") == 0


def test_a_cartoon_keeps_its_row_whatever_is_named_beside_its_parts():
    for style in STYLES:
        for preset, scales in (("double", (0.8, 1.0, 1.3, 1.6)), ("single", (0.8, 1.0))):
            for scale in scales:
                r = render(dict(TOON, size={"preset": preset, "scale": scale}), style)
                assert not r["problems"], (style, preset, scale, r["problems"])
                cell = r["boxes"]["container"]
                for i, b in r["boxes"].items():
                    if b.get("kind") in ("entity", "part"):
                        assert b["x"] >= cell["x"] - .5 and b["x"] + b["w"] <= cell["x"] + cell["w"] + .5, (
                            style, preset, scale, i)
    named = render(TOON, "science")
    bare = render(dict(TOON, entities=[dict(TOON["entities"][0], complex=[BODY, CORE, LID])]
                       + TOON["entities"][1:]), "science")
    assert not [n for n in named["notes"] + bare["notes"] if "rows" in n]
    a, b = named["boxes"], bare["boxes"]
    # about the same size of drawing (the row's arrows keep a least length now, so names at their height count)
    assert abs(a["rest-p1"]["w"] - b["rest-p1"]["w"]) < b["rest-p1"]["w"] * .12
    assert abs((a["bound"]["x"] - a["rest"]["x"]) - (b["bound"]["x"] - b["rest"]["x"])) < 12
    # the cell is no deeper than what stands in it: the complex takes a third of its height or more
    assert a["rest"]["h"] > a["container"]["h"] * .33
    assert render(named["spec"], "science")["spec"] == named["spec"]


def test_a_proposed_step_is_marked_with_a_plain_question_mark_in_the_plain_styles():
    for style in styles.STYLES:
        r = render(TOON, style)
        plain = styles.STYLES[style].card in ("plain", "outline")
        assert ('id="q-maybe"' in r["svg"]) == plain, style
        assert ("q-maybe" in r["boxes"]) == plain, style
        if plain:
            assert ">?</text>" in _group(r["svg"], "q-maybe") or "?" in _group(r["svg"], "q-maybe")
    assert 'id="q-maybe"' not in render(dict(TOON, proposed_mark="badge"), "science")["svg"]
    assert 'id="q-maybe"' in render(dict(TOON, proposed_mark="plain"), "cell")["svg"]
    none = render(dict(TOON, proposed_mark="none"), "science")
    assert 'id="q-maybe"' not in none["svg"] and "stroke-dasharray" in _group(none["svg"], "maybe")
    assert normalize(dict(TOON, question_mark="text"))[0]["proposed_mark"] == "plain"
    bad, notes = normalize(dict(TOON, proposed_mark="loud"))
    assert "proposed_mark" not in bad and any("proposed_mark" in n for n in notes)


def test_a_long_locus_carries_its_gene_an_array_and_what_it_leads_to():
    r = render(TOON, "science")
    _clean(r)
    bx = r["boxes"]
    short = render(dict(TOON, entities=[dict(e, locus=True) if e["id"] == "gene" else e
                                        for e in TOON["entities"]]), "science")
    assert bx["gene"]["w"] > 1.5 * short["boxes"]["gene"]["w"]
    assert "sc-locus-array" in r["svg"] and "gene-array" in bx and "sc-locus-gene" in r["svg"]
    assert "sc-locus-array" not in render(dict(TOON, entities=[
        {k: v for k, v in e.items() if k != "array"} for e in TOON["entities"]]), "science")["svg"]
    # the outcome is written in the open corner of the loop: inside its box, in its upper half, no arrow to it
    assert bx["gene"]["x"] + bx["gene"]["w"] * .6 < bx["expr"]["x"] < bx["gene"]["x"] + bx["gene"]["w"]
    assert bx["expr"]["y"] + bx["expr"]["h"] < bx["gene"]["y"] + bx["gene"]["h"] * .6
    assert short["boxes"]["expr"]["x"] >= short["boxes"]["gene"]["x"] + short["boxes"]["gene"]["w"]
    named = normalize(dict(TOON, entities=[dict(e, array="repeats") if e["id"] == "gene" else e
                                           for e in TOON["entities"]]))[0]
    assert next(e for e in named["entities"] if e["id"] == "gene")["array"] == "repeats"
    assert "repeats" in render(named, "science")["svg"]


def test_scraps_lie_round_a_complex_and_a_step_number_stands_on_its_names_line():
    r = render(TOON, "science")
    svg, bx = r["svg"], r["boxes"]
    assert '<g id="bound-p4" class="sc-el sc-entity sc-part sc-scraps"' in svg
    assert bx["bound-p4"]["kind"] == "scraps"
    bare = render(dict(TOON, entities=[dict(e, complex=e["complex"][:3]) if e["id"] == "bound" else e
                                       for e in TOON["entities"]]), "science")
    assert abs(bx["bound"]["w"] - bare["boxes"]["bound"]["w"]) < .01      # the scraps take no room in the row
    assert len(re.findall("<path", svg)) - len(re.findall("<path", bare["svg"])) == 3      # one strand each
    # the drawing, its number, its name on one line
    step, cap = bx["step-frag"], re.search(r'<text[^>]*id="cap-frag"[^>]*>', svg).group(0)
    cap_x, cap_y = (float(re.search(rf' {a}="(-?[\d.]+)"', cap).group(1)) for a in "xy")
    assert bx["frag"]["x"] + bx["frag"]["w"] <= step["x"] + .5 and step["x"] + step["w"] <= cap_x + .5
    assert abs(step["y"] + step["h"] / 2 - (bx["frag"]["y"] + bx["frag"]["h"] / 2)) < 1
    assert abs(cap_y - (step["y"] + step["h"] / 2)) < st_size(r) * 1.2
    # a named outcome under its drawing: the number before the name, on the name's line
    # (a branch "up" has its name over it by default: "below" is said)
    under = render(dict(TOON, entities=[dict(e, label_side="below") if e.get("label_side") else e
                                        for e in TOON["entities"]]), "science")
    s2 = under["boxes"]["step-frag"]
    assert s2["y"] + s2["h"] / 2 > under["boxes"]["frag"]["y"] + under["boxes"]["frag"]["h"]


def st_size(r):
    return styles.get(r["spec"].get("style") or "science").font_size


def test_branches_stand_above_and_below_the_line_of_their_row():
    for style in STYLES:
        bx = render(TOON, style)["boxes"]
        mid = bx["bound"]["y"] + bx["bound"]["h"] / 2
        # (a branch "up" has its name over it, so its drawing is the part of it nearest the row's line)
        assert bx["sigma"]["y"] < mid < bx["pieces"]["y"] + bx["pieces"]["h"] / 2, style
        assert bx["sigma"]["y"] + bx["sigma"]["h"] < bx["pieces"]["y"], style
        assert bx["frag"]["y"] + bx["frag"]["h"] < bx["bound"]["y"] + bx["bound"]["h"] / 2, style
    spec = normalize(TOON)[0]
    ents = {e["id"]: e for e in spec["entities"]}
    assert ents["sigma"]["branch"] == "up" and ents["pieces"]["branch"] == "down"
    assert ents["frag"]["label_side"] == "right" and ents["gene"]["locus"] == "long" and ents["gene"]["array"] is True
    assert ents["bound"]["complex"][3]["scatter"] == 3 and ents["rest"]["complex"][0]["stretch"] == 1.25
    assert spec["shaded"] is True
    plain = {k: v for k, v in BODY.items() if k != "stretch"}
    al = normalize(dict({k: v for k, v in TOON.items() if k != "shaded"}, shading="soft", entities=[
        dict({k: v for k, v in TOON["entities"][3].items() if k != "branch"}, lane="above"),
        dict({k: v for k, v in TOON["entities"][5].items() if k != "array"}, locus="plasmid", spacer_array=True),
        {"id": "c", "label": "C", "complex": [dict(plain, tall=1.4), {"glyph": "rna", "loose": 2}]}], relations=[]))[0]
    assert al["shaded"] is True and al["entities"][0]["branch"] == "up" and al["entities"][1]["locus"] == "long"
    assert al["entities"][1]["array"] is True and al["entities"][2]["complex"][0]["stretch"] == 1.4
    assert al["entities"][2]["complex"][1]["scatter"] == 2
    bad, notes = normalize(dict(TOON, shaded="maybe", entities=[
        dict(TOON["entities"][3], branch="sideways", label_side="left", array=7),
        {"id": "c", "label": "C", "complex": [dict(BODY, stretch="tall"), {"glyph": "rna", "scatter": "many"}]}],
        relations=[]))
    assert "shaded" not in bad and "branch" not in bad["entities"][0] and "label_side" not in bad["entities"][0]
    assert "stretch" not in bad["entities"][1]["complex"][0] and "scatter" not in bad["entities"][1]["complex"][1]
    for word in ("shaded", "branch", "label_side", "array", "stretch", "scatter"):
        assert any(word in n for n in notes), (word, notes)


RECEPTOR = {
    "kind": "model", "layout": "states", "legend": False, "membrane": "short", "size": {"w_mm": 120},
    "compartments": [{"type": "extracellular", "label": ""}, {"type": "membrane", "label": ""},
                     {"type": "cytoplasm", "label": ""}],
    "entities": [{"id": "g", "label": "", "glyph": "gpcr", "in": "membrane", "color": "#E7E7E7", "size": 1.5,
                  "stretch": 1.5, "pose": {"loop": "wide", "loop_color": "#1C75BC", "view": "bundle",
                                           "heads": "pale", "ensemble": 7, "lid": True, "helix_width": 1.35}}],
    "states": [{"title": "Resting", "result": {"text": "Low signal", "color": "#1C75BC"}},
               {"title": "Primed", "changes": {"g": {"pose": {
                   "loop": "close", "loop_color": "#BE1E2D", "view": "bundle", "heads": "pale", "ensemble": 7,
                   "lid": True, "helix_width": 1.35}}}, "result": {"text": "High signal", "color": "#BE1E2D"}},
               {"title": "Bound", "changes": {"g": {"pose": {
                   "loop": "left", "loop_color": "#1C75BC", "view": "bundle", "heads": "pale", "ensemble": 7,
                   "lid": True, "helix_width": 1.35, "binder": {"color": "#6D6E71", "label": "Nanobody or peptide"}}}},
                "result": {"text": "Low signal", "color": "#1C75BC"}}],
    "transitions": "reversible"}


def _without(spec, *keys):
    def strip(pose):
        return {k: v for k, v in pose.items() if k not in keys}
    return dict(spec, entities=[dict(spec["entities"][0], pose=strip(spec["entities"][0]["pose"]))],
                states=[dict(s, changes={i: dict(c, pose=strip(c["pose"]))
                                         for i, c in (s.get("changes") or {}).items()}) for s in spec["states"]])


def test_a_receptors_cloud_of_strands_takes_no_room_in_the_row():
    for style in STYLES:
        for preset in ("double", "single"):
            for scale in (0.8, 1.0, 1.3, 1.6):
                r = render(dict(RECEPTOR, size={"preset": preset, "scale": scale}), style)
                _clean(r)
                for i, b in r["boxes"].items():
                    if b.get("kind") == "entity":
                        assert b["x"] >= 0 and b["x"] + b["w"] <= r["w_pt"] + .5, (style, preset, scale, i)
    r = render(RECEPTOR, "nature")
    bare = render(_without(RECEPTOR, "ensemble"), "nature")
    key = next(i for i in r["boxes"] if i.endswith("--g"))
    assert r["boxes"][key]["w"] >= bare["boxes"][key]["w"] * .97       # as large with its cloud as without
    assert r["boxes"][key]["h"] > .38 * r["h_pt"]                      # near half the panel's height
    # the strands: one faint path each, no two alike, the same at every drawing
    extra = len(re.findall("<path", r["svg"])) - len(re.findall("<path", bare["svg"]))
    assert extra == 3 * 7
    assert render(RECEPTOR, "nature")["svg"] == r["svg"]
    state = re.search(r'<g id="[^"]*--g"[^>]*>(.*?)</g>', r["svg"], re.S).group(1)
    faint = [d for d in re.findall(r'<path d="(M[^"]+)" fill="none"', state) if d.count("C") == 8]
    assert len(faint) >= 7 and len({len(d) // 4 for d in faint} | {d[:40] for d in faint}) > 7
    # fatter cylinders are wider paths; the heading stands close over the drawing, the result close under it
    assert render(_without(RECEPTOR, "helix_width"), "nature")["svg"] != r["svg"]
    s1 = next(b for b in r["boxes"].values() if b.get("kind") == "state")
    top = min(b["y"] for b in r["boxes"].values() if b.get("kind") == "entity")
    assert top - s1["y"] < 3.2 * styles.get("nature").font_size
    assert render(r["spec"], "nature")["spec"] == r["spec"]
    # the binder's name: two lines, at the lower right of its receptor
    name = next(b for i, b in r["boxes"].items() if i.endswith("g-binder"))
    g3 = [b for i, b in r["boxes"].items() if i.endswith("--g")][-1]
    assert name["h"] > 1.9 * styles.get("nature").font_size
    assert name["x"] > g3["x"] + g3["w"] / 2 and name["y"] > g3["y"] + g3["h"] / 2


CELL = {"kind": "model", "layout": "cell", "legend": False, "routing": "curved",
        "compartments": [{"type": "cytoplasm", "label": ""}],
        "entities": [{"id": "a", "label": "Glucose", "glyph": "text"},
                     {"id": "b", "label": "Pyruvate", "glyph": "text"},
                     {"id": "n", "label": "Ammonium", "glyph": "text"}],
        "relations": [{"id": "ab", "from": "a", "to": "b", "type": "converts"},
                      {"id": "nab", "from": "n", "to": {"relation": ["a", "b"]}, "type": "converts"}]}


def test_a_flow_that_ends_on_another_merges_without_a_head_of_its_own():
    for style in STYLES:
        r = render(CELL, style)
        assert not r["problems"], r["problems"]
        assert "marker-end" in _group(r["svg"], "ab") and "marker-end" not in _group(r["svg"], "nab"), style
    keep = dict(CELL, relations=[CELL["relations"][0], dict(CELL["relations"][1], head=True)])
    assert "marker-end" in _group(render(keep, "nature")["svg"], "nab")
    act = dict(CELL, relations=[CELL["relations"][0], dict(CELL["relations"][1], type="activates")])
    assert "marker-end" in _group(render(act, "nature")["svg"], "nab")       # what acts on a step keeps its head
    off = dict(CELL, relations=[dict(CELL["relations"][0], head=False)])
    r = render(off, "nature")
    assert "marker-end" not in _group(r["svg"], "ab")
    assert r["spec"]["relations"][0]["head"] is False and render(r["spec"], "nature")["spec"] == r["spec"]
    assert normalize(dict(CELL, relations=[dict(CELL["relations"][0], arrowhead="none")]))[0]["relations"][0][
        "head"] is False
    bad, notes = normalize(dict(CELL, relations=[dict(CELL["relations"][0], head="big")]))
    assert "head" not in bad["relations"][0] and any("head" in n for n in notes)


def test_a_told_bend_meets_a_wide_target_on_the_middle_of_a_side_heading_into_it():
    a = {"x": 100.0, "y": 100.0, "w": 30.0, "h": 16.0}
    for bend in (-.9, -.3, -.12, .2, .6):
        for b in ({"x": 160.0, "y": 80.0, "w": 60.0, "h": 16.0}, {"x": 104.0, "y": 130.0, "w": 34.0, "h": 16.0},
                  {"x": 30.0, "y": 100.0, "w": 80.0, "h": 16.0}):
            kw = M._m8_bow(a, b, bend, 2.5)
            if "ends" in kw:              # (the bow's far point lies over a box: the plain clipped bow)
                assert abs(bend) < .3 and b["x"] < 110
                continue
            p0, p1, d0, d1 = kw["route"]
            on_side = abs(abs(p1[0] - b["x"]) - b["w"] / 2 - 2.5) < .01 and abs(p1[1] - b["y"]) < .01
            on_end = abs(abs(p1[1] - b["y"]) - b["h"] / 2 - 2.5) < .01 and abs(p1[0] - b["x"]) < .01
            assert on_side or on_end, (bend, b)
            into = (b["x"] - p1[0]) * d1[0] + (b["y"] - p1[1]) * d1[1]
            assert into > 0, (bend, b)                                    # the head points into the target
            assert abs(math.hypot(*d0) - 1) < 1e-6 and abs(math.hypot(*d1) - 1) < 1e-6
    assert "ends" in M._m8_bow(a, {"x": 160.0, "y": 80.0, "w": 60.0, "h": 16.0}, 0.0, 2.5)     # straight: as before
    # a told loop is made less deep until it keeps clear of the names it passes
    deep = M._m8_loops({"route": "loop", "bend": -.4}, a, {"x": 160.0, "y": 60.0, "w": 0, "h": 0}, 2.5, 9)
    assert len(deep) == 5 and deep[0]["bend"] > deep[-1]["bend"]
    spec = dict(CELL, relations=[dict(CELL["relations"][0], bend=-.3)])
    for style in STYLES:
        for preset in ("double", "single"):
            for scale in (0.8, 1.0, 1.3, 1.6):
                r = render(dict(spec, size={"preset": preset, "scale": scale}), style)
                _clean(r)


def test_the_guide_says_the_new_fields_and_stays_short():
    g = guide("model")
    for word in ('"shaded"', '"proposed_mark"', '"locus": "long"', '"array"', '"branch"', '"label_side"',
                 '"stretch": 1.3', '"scatter"', '"head"', '"helix_width"'):
        assert word in g, word
    assert len(g) < 20000
