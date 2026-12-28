"""Working models: coloured and dashed relations, bare-text entities, a state series, a closed cell outline, rings
for cycles, a container round a flow, and the layout bugs these replaced."""

import math
import re

from benchanalyst.schematics import render, styles
from benchanalyst.schematics.spec import guide, normalize
from benchanalyst.schematics.svg import measure, wrap

STYLES = ("nature", "cell", "science")


def _centre(b):
    return b["x"] + b["w"] / 2, b["y"] + b["h"] / 2


def _clean(r):
    assert not r["problems"], r["problems"]
    assert not [c for c in r["checks"] if c["id"] in ("clipped", "overlap") and c["level"] != "ok"], r["checks"]


WNT = {"kind": "model", "layout": "flow",
       "entities": [{"id": "wnt", "label": "Wnt", "glyph": "ligand"},
                    {"id": "fzd", "label": "Frizzled", "glyph": "protein"},
                    {"id": "bcat", "label": "\u03b2-catenin", "glyph": "tf"}],
       "relations": [{"id": "r1", "from": "wnt", "to": "fzd", "type": "binds", "color": "#F7931E", "label": "binds"},
                     {"id": "r2", "from": "fzd", "to": "bcat", "type": "activates", "dashed": True}]}


def test_a_relation_takes_a_colour_and_a_dashed_line_that_is_not_a_proposal():
    s, _ = normalize(WNT)
    assert s["relations"][0]["color"] == "#F7931E"
    assert s["relations"][1]["dashed"] and not s["relations"][1]["hypothesis"]
    for st in STYLES:
        r = render(WNT, st)
        _clean(r)
        g1 = re.search(r'<g id="r1".*?</g>', r["svg"], re.S).group(0)
        assert 'stroke="#F7931E"' in g1 and 'fill="#F7931E"' in g1           # the line and its label
        g2 = re.search(r'<g id="r2".*?</g>', r["svg"], re.S).group(0)
        assert "stroke-dasharray" in g2 and "sc-glyph-question" not in g2
        assert 'id="seen-key"' not in r["svg"]                              # dashed is not "proposed"
    # a colour given by hand wins
    r = render(dict(WNT, overrides={"r2": {"color": "#1C75BC"}}), "nature")
    assert 'stroke="#1C75BC"' in re.search(r'<g id="r2".*?</g>', r["svg"], re.S).group(0)


def test_text_entities_label_colours_empty_labels_and_no_key():
    spec = {"kind": "model", "layout": "flow", "legend": False,
            "entities": [{"id": "glc", "label": "Glucose", "glyph": "text", "color": "#1C75BC"},
                         {"id": "pyr", "label": "Pyruvate", "glyph": "text"},
                         {"id": "enz", "label": "", "glyph": "enzyme"},
                         {"id": "out", "label": "Lactate", "glyph": "protein", "label_color": "#BE1E2D"}],
            "relations": [{"from": "glc", "to": "pyr", "type": "converts"},
                          {"from": "enz", "to": "pyr", "type": "catalyzes"},
                          {"from": "pyr", "to": "out", "type": "inhibits"}]}
    s, _ = normalize(spec)
    assert s["legend"] is False and s["entities"][2]["label"] == ""
    for st in STYLES:
        r = render(spec, st)
        _clean(r)
        svg = r["svg"]
        assert 'id="key"' not in svg                                        # two relation types, yet no key
        assert re.search(r'<text[^>]*id="lbl-glc"[^>]*fill="#1C75BC"', svg)     # a bare word in its colour
        assert "<rect" not in re.search(r'<g id="glc".*?</g>', svg, re.S).group(0)     # and no shape round it
        assert 'id="lbl-enz"' not in svg and ">enz<" not in svg                  # an empty label prints nothing
        assert re.search(r'<text[^>]*id="lbl-out"[^>]*fill="#BE1E2D"', svg)
        assert {"glc", "pyr", "enz", "out"} <= set(r["boxes"])                   # relations still attach to text


STATES = {"kind": "model", "layout": "states",
          "compartments": [{"type": "extracellular"}, {"type": "membrane"}, {"type": "cytoplasm"}],
          "entities": [{"id": "R", "label": "Frizzled", "glyph": "gpcr", "in": "membrane"},
                       {"id": "K", "label": "GSK3", "glyph": "kinase", "in": "cytoplasm"}],
          "relations": [{"from": "R", "to": "K", "type": "inhibits"}],
          "states": [
              {"title": "Resting", "remove": ["rel-R-K"], "result": {"text": "Reporter off", "color": "#1C75BC"}},
              {"title": "Wnt bound", "add": [{"id": "W", "label": "Wnt", "glyph": "ligand", "in": "extracellular"}],
               "relations": [{"from": "W", "to": "R", "type": "binds"}], "changes": {"R": {"highlight": True}},
               "result": {"text": "Reporter on", "color": "#BE1E2D"}},
              {"title": "Receptor lost", "changes": {"R": {"knockout": True}, "K": {"state": ["P"]}},
               "remove": [{"from": "R", "to": "K"}], "result": "Reporter off"}],
          "transitions": ["equilibrium", {"type": "arrow", "label": "knockout"}]}


def test_a_state_series_is_normalised():
    s, notes = normalize(dict(STATES, states=STATES["states"] + [{"title": "x", "changes": {"nobody": {}}}]))
    assert s["layout"] == "states" and s["scene"] == "cell" and s["compartment_labels"] == "first"
    assert [t["type"] for t in s["transitions"]] == ["reversible", "arrow", "arrow"]
    assert s["states"][0]["remove"] == ["rel-r-k"] == s["states"][2]["remove"]
    assert s["states"][1]["changes"] == {"r": {"highlight": True}}
    assert s["states"][2]["result"] == {"text": "Reporter off", "color": None}
    assert any("nobody" in n for n in notes)
    assert normalize({"kind": "model", "states": [{"title": "a"}, {"title": "b"}],
                      "entities": [{"id": "a", "glyph": "cell"}], "transitions": "none"})[0]["layout"] == "states"
    assert "states" in guide("model") and "transitions" in guide("model")


def test_a_state_series_draws_the_scene_once_per_state():
    for st in STYLES:
        r = render(STATES, st)
        _clean(r)
        svg, bx = r["svg"], r["boxes"]
        for sid in ("state1", "state2", "state3"):
            assert f'<g id="{sid}" class="sc-el sc-state"' in svg
            assert f'id="{sid}--r"' in svg and f'id="{sid}--k"' in svg         # every state has the base scene
        assert 'id="state2--w"' in svg and 'id="state1--w"' not in svg          # added in one state only
        assert 'id="state2--rel-r-k"' in svg and 'id="state1--rel-r-k"' not in svg and \
            'id="state3--rel-r-k"' not in svg                                    # a relation removed
        assert "sc-glyph-knockout" in re.search(r'<g id="state3--r".*?</g></g>', svg, re.S).group(0)
        # the receptor keeps its place in the scene from state to state
        dx = [bx[f"state{i}--r"]["x"] - bx[f"state{i}"]["x"] for i in (1, 2, 3)]
        dy = [bx[f"state{i}--r"]["y"] - bx[f"state{i}"]["y"] for i in (1, 2, 3)]
        assert max(dx) - min(dx) < .5 and max(dy) - min(dy) < .5
        assert bx["state1"]["x"] < bx["state2"]["x"] < bx["state3"]["x"]
        assert bx["state3"]["x"] + bx["state3"]["w"] <= r["w_pt"] + .5
        # headings, coloured results, transitions
        assert ">Resting</text>" in svg and re.search(r'id="result-state2"[^>]*fill="#BE1E2D"', svg)
        assert '<g id="transition1" class="sc-el sc-transition" data-kind="transition" data-type="reversible"' in svg
        assert ">knockout</text>" in svg
        assert bx["state1"]["x"] + bx["state1"]["w"] < bx["transition1"]["x"] < bx["state2"]["x"]
        # the compartments are named once, left of the first state
        assert svg.count(">Cytoplasm</text>") == 1
        assert 'id="key"' in svg                                                # one key for the series
    r = render(dict(STATES, compartment_labels="none", legend=False), "nature")
    assert ">Cytoplasm</text>" not in r["svg"] and 'id="key"' not in r["svg"]


def test_a_state_series_inside_a_graphical_abstract():
    spec = {"kind": "abstract", "arrangement": "bands", "panels": [
        {"id": "top", "title": "Three states", "model": {k: v for k, v in STATES.items() if k != "kind"}},
        {"id": "bot", "title": "Readout", "items": [{"glyph": "zebrafish", "label": "Embryo"}]}]}
    for st in ("cell", "nature"):
        r = render(spec, st)
        assert not r["problems"]
        assert 'id="top--state2--w"' in r["svg"] and 'id="top--transition1"' in r["svg"]
        assert "top--state1" in r["boxes"]


def test_a_flow_wider_than_the_page_is_fitted_not_clipped():
    spec = {"kind": "model", "layout": "flow", "routing": "curved", "size": {"preset": "onehalf"},
            "entities": [{"id": f"s{i}", "label": lab, "glyph": "replication_fork"} for i, lab in
                         enumerate(["Resting organoid", "", "Budding crypt", "Mature organoid", ""])],
            "relations": [{"from": f"s{i}", "to": f"s{(i + 1) % 5}", "type": "converts", "label": lab} for i, lab in
                          enumerate(["Wnt withdrawal", "Passage", "Differentiation", "Re-seeding", "Wnt restored"])]}
    for size in ("onehalf", "double", "single"):
        for st in STYLES:
            r = render(dict(spec, size={"preset": size}), st)
            assert not r["problems"]
            for i in range(5):
                b = r["boxes"][f"s{i}"]
                assert b["x"] >= 0 and b["x"] + b["w"] <= r["w_pt"] + .5, (size, st, i, b)


def test_crowded_membrane_rows_keep_their_labels_apart():
    names = ["Secretion system", "Amino-acid permease", "Sugar transporter", "Proton pump", "Sodium pump",
             "Cytochrome oxidase", "Phosphate carrier", "Glucose carrier"]
    spec = {"kind": "model", "layout": "cell", "compartments": ["extracellular", "membrane", "cytoplasm"],
            "entities": [{"id": f"m{i}", "label": n, "glyph": "transporter", "in": "membrane"}
                         for i, n in enumerate(names)] + [{"id": "atp", "label": "ATP", "glyph": "text",
                                                           "in": "cytoplasm"}],
            "relations": [{"from": "m3", "to": "atp", "type": "converts"}]}
    for st in STYLES:
        r = render(spec, st)
        _clean(r)


def test_a_flow_arrow_jogs_clear_of_the_name_under_its_source():
    outs = ["one", "two", "three", "four"]
    spec = {"kind": "model", "layout": "flow", "size": {"preset": "science_double"},
            "entities": [{"id": "a", "label": "A reporter with a long name", "glyph": "protein_complex"}] +
                        [{"id": o, "label": f"Readout {o}", "glyph": "box"} for o in outs],
            "relations": [{"id": f"a-{o}", "from": "a", "to": o, "type": "activates"} for o in outs]}
    for st in STYLES:
        r = render(spec, st)
        _clean(r)
        a = r["boxes"]["a"]
        size = styles.get(st).font_size
        lines = wrap(spec["entities"][0]["label"], max(60, a["w"] * 1.8), size)
        half = max(measure(ln, size) for ln in lines) / 2
        cx, top = a["x"] + a["w"] / 2, a["y"] + a["h"] + 2
        assert half > a["w"] / 2 + 5                            # the name is wider than the glyph
        low = 0
        for o in outs:
            d = re.search(rf'<g id="a-{o}".*?<path d="([^"]+)"', r["svg"], re.S).group(1)
            pts = [(float(x), float(y)) for x, y in re.findall(r"(-?[\d.]+),(-?[\d.]+)", d)]
            pts += [((p[0] + q[0]) / 2, (p[1] + q[1]) / 2) for p, q in zip(pts, pts[1:])]
            low = max(low, max(y for _, y in pts))
            assert not [p for p in pts if abs(p[0] - cx) < half and top < p[1] < top + len(lines) * size * 1.18]
        assert low > top + size                                 # an arrow does pass the height of the name


CLOSED = {"kind": "model", "layout": "closed",
          "compartments": [{"type": "cell", "label": "Symbiont", "envelope": "double"}, {"type": "membrane"},
                           {"id": "host", "type": "region", "label": "Host tissue", "beside": "right"}],
          "entities": [{"id": "sug", "label": "Sugars", "glyph": "text", "in": "host"},
                       {"id": "imp", "label": "Importer", "glyph": "transporter", "in": "membrane", "side": "right"},
                       {"id": "pump", "label": "Pump", "glyph": "channel", "in": "membrane", "side": "left"},
                       {"id": "sec", "label": "Secretion", "glyph": "channel", "in": "membrane", "side": "bottom"},
                       {"id": "glc", "label": "Glucose", "glyph": "text"},
                       {"id": "pyr", "label": "Pyruvate", "glyph": "text"},
                       {"id": "a", "label": "Citrate", "glyph": "text"},
                       {"id": "b", "label": "2-OG", "glyph": "text"},
                       {"id": "c", "label": "Succinate", "glyph": "text"},
                       {"id": "d", "label": "OAA", "glyph": "text"}],
          "relations": [{"from": "sug", "to": "imp", "type": "converts", "color": "#F7931E"},
                        {"from": "imp", "to": "glc", "type": "converts", "color": "#F7931E"},
                        {"from": "glc", "to": "pyr", "type": "converts"},
                        {"from": "pyr", "to": "a", "type": "converts"},
                        {"id": "ab", "from": "a", "to": "b", "type": "converts"},
                        {"id": "bc", "from": "b", "to": "c", "type": "converts"},
                        {"id": "cd", "from": "c", "to": "d", "type": "converts"},
                        {"id": "da", "from": "d", "to": "a", "type": "converts"}],
          "cycles": [{"members": ["a", "b", "c", "d"], "label": "Clock"}]}


def test_a_closed_cell_with_entities_on_its_border_and_a_region_beside_it():
    s, _ = normalize(dict(CLOSED, layout="outline"))
    assert s["layout"] == "closed" and s["compartments"][0]["envelope"] == "double"
    assert s["compartments"][2]["beside"] == "right" and s["entities"][1]["side"] == "right"
    for st in STYLES:
        r = render(CLOSED, st)
        _clean(r)
        svg, bx = r["svg"], r["boxes"]
        cell, host = bx["cell"], bx["host"]
        assert 'data-envelope="double"' in svg and svg.count("<rect", svg.index('<g id="cell"'),
                                                               svg.index("</g>", svg.index('<g id="cell"'))) == 2
        assert cell["w"] > .5 * r["w_pt"] and cell["h"] > .7 * r["h_pt"]     # the outline fills most of the figure
        assert host["x"] + host["w"] > cell["x"] + cell["w"] + 20            # the region lies beside it
        # on the walls they were given
        assert abs(_centre(bx["imp"])[0] - (cell["x"] + cell["w"])) < 8
        assert abs(_centre(bx["pump"])[0] - cell["x"]) < 8
        assert abs(_centre(bx["sec"])[1] - (cell["y"] + cell["h"])) < 8
        assert 'data-side="right"' in svg
        # free entities inside, the outside one outside
        for i in ("glc", "pyr", "a", "b", "c", "d"):
            x, y = _centre(bx[i])
            assert cell["x"] < x < cell["x"] + cell["w"] and cell["y"] < y < cell["y"] + cell["h"]
        assert _centre(bx["sug"])[0] > cell["x"] + cell["w"]
        assert ">Host tissue</text>" in svg
    # in the plain manner a membrane protein is a white shape with its name inside; given a colour, its glyph
    r = render(CLOSED, "nature")
    g = re.search(r'<g id="imp".*?</g>', r["svg"], re.S).group(0)
    assert 'fill="#FFFFFF"' in g and "sc-glyph-transporter" not in g and ">Importer</text>" in g
    tinted = dict(CLOSED, entities=[dict(e, color="#1C75BC") if e["id"] == "imp" else e for e in CLOSED["entities"]])
    assert "sc-glyph-transporter" in render(tinted, "nature")["svg"]
    assert "sc-glyph-transporter" in render(CLOSED, "cell")["svg"]


def test_a_cycle_is_a_ring_with_curved_steps_and_a_name_in_the_middle():
    flow = {"kind": "model", "layout": "flow", "entities": CLOSED["entities"][4:],
            "relations": CLOSED["relations"][2:], "cycles": CLOSED["cycles"]}
    for spec in (CLOSED, flow):
        for st in STYLES:
            r = render(spec, st)
            _clean(r)
            svg, bx = r["svg"], r["boxes"]
            cx, cy = _centre(bx["cycle-clock"])
            dist = [math.dist((cx, cy), _centre(bx[i])) for i in "abcd"]
            assert max(dist) - min(dist) < 1 and min(dist) > 15                # on one circle
            ang = [math.atan2(_centre(bx[i])[1] - cy, _centre(bx[i])[0] - cx) for i in "abcd"]
            turns = [(ang[(i + 1) % 4] - ang[i]) % (2 * math.pi) for i in range(4)]
            assert all(abs(t - math.pi / 2) < .05 for t in turns)               # in order, clockwise
            assert svg.count("sc-ring-step") == 4
            for rid in ("ab", "bc", "cd", "da"):
                assert re.search(rf'<g id="{rid}"[^>]*>\s*<path d="M[\d.,-]+ A', svg)   # an arc of the circle
            assert '<g id="cycle-clock" class="sc-el sc-cycle"' in svg and ">Clock</text>" in svg
            assert re.search(r'<g id="rel-pyr-a"', svg)                         # reached from outside the ring
    s, notes = normalize(dict(flow, cycles=[{"members": ["a", "b"]}]))
    assert "cycles" not in s and any("ring" in n for n in notes)


def test_a_flow_inside_a_cell_outline():
    spec = {"kind": "model", "layout": "flow", "container": {"label": "Bacterium", "glyph": "bacterium"},
            "entities": [{"id": "inducer", "label": "Inducer", "glyph": "ligand", "outside": True},
                         {"id": "rna", "label": "Reporter mRNA", "glyph": "rna"},
                         {"id": "nuc", "label": "Nuclease", "glyph": "enzyme"},
                         {"id": "frag", "label": "Fragments", "glyph": "box"}],
            "relations": [{"from": "inducer", "to": "rna", "type": "activates", "label": "induces"},
                          {"from": "nuc", "to": "rna", "type": "cleaves"},
                          {"from": "rna", "to": "frag", "type": "converts"}]}
    s, _ = normalize(spec)
    assert s["container"]["envelope"] == "double" and s["entities"][0]["outside"]
    for st in STYLES:
        r = render(spec, st)
        _clean(r)
        box = r["boxes"]["container"]
        assert 'class="sc-el sc-compartment sc-container"' in r["svg"] and ">Bacterium</text>" in r["svg"]
        for i in ("rna", "nuc", "frag"):
            b = r["boxes"][i]
            assert box["x"] < b["x"] and b["x"] + b["w"] < box["x"] + box["w"]
            assert box["y"] < b["y"] and b["y"] + b["h"] < box["y"] + box["h"]
        ph = r["boxes"]["inducer"]            # in a column with the nuclease: it sits over the outline
        assert ph["y"] + ph["h"] <= box["y"] + 1 and ph["y"] >= 0
        assert box["x"] + box["w"] <= r["w_pt"] and box["y"] + box["h"] <= r["h_pt"]
        alone = dict(spec, relations=spec["relations"][:1] + spec["relations"][2:] + [
            {"from": "rna", "to": "nuc", "type": "recruits"}])
        r = render(alone, st)               # alone in the first column: it stands beside the outline
        _clean(r)
        ph, box = r["boxes"]["inducer"], r["boxes"]["container"]
        assert ph["x"] + ph["w"] <= box["x"] + 1
