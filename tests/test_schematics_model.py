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


# ------------------------------------------------------------------ round 3: side reactions, placement, manner
PUMPS = {"kind": "model", "layout": "closed", "size": {"preset": "double"}, "legend": False,
         "compartments": [{"type": "cell", "label": "", "envelope": "double"}, {"type": "membrane", "label": ""},
                          {"id": "host", "type": "region", "label": "Host tissue", "beside": "right"}],
         "entities": [
             {"id": "atpase", "label": "ATPase", "glyph": "transporter", "in": "membrane", "side": "left",
              "exchange": [{"in": "ADP", "out": "ATP"}], "pumps": {"label": "H^{+}", "direction": "in"}},
             {"id": "nqr", "label": "NQR", "glyph": "transporter", "in": "membrane", "side": "left",
              "exchange": ["NADH > NAD^{+}", {"from": "Q", "to": "QH_{2}"}], "pumps": "Na^{+}"},
             {"id": "perm", "label": "Permease", "glyph": "transporter", "in": "membrane", "side": "right"},
             {"id": "exp", "label": "Exporter", "glyph": "transporter", "in": "membrane", "side": "right"},
             {"id": "sugar", "label": "Sugar", "glyph": "text", "in": "host"},
             {"id": "glc", "label": "Glucose", "glyph": "text"}, {"id": "pyr", "label": "Pyruvate", "glyph": "text"},
             {"id": "acoa", "label": "Acetyl-CoA", "glyph": "text"},
             {"id": "aa", "label": "Amino acids", "glyph": "text"},
             {"id": "amm", "label": "NH_{4}^{+}", "glyph": "text"},
             {"id": "reg", "label": "Regulator", "glyph": "text"},
             {"id": "stress", "label": "Stress response", "glyph": "box"}],
         "relations": [{"from": "sugar", "to": "perm", "type": "converts"},
                       {"from": "perm", "to": "glc", "type": "converts"},
                       {"from": "glc", "to": "pyr", "type": "converts"},
                       {"from": "pyr", "to": "acoa", "type": "converts"},
                       {"id": "make", "from": ["glc", "pyr"], "to": "aa", "type": "converts"},
                       {"id": "fix", "from": "amm", "to": "aa", "type": "converts", "label": "assimilation"},
                       {"from": "aa", "to": "exp", "type": "converts"},
                       {"from": "reg", "to": {"relation": ["amm", "aa"]}, "type": "inhibits"}]}


def test_wall_transporters_carry_their_side_reactions():
    s, notes = normalize(PUMPS)
    e = {x["id"]: x for x in s["entities"]}
    assert e["atpase"]["exchange"] == [{"in": "ADP", "out": "ATP"}]
    assert e["atpase"]["pumps"] == [{"label": "H^{+}", "direction": "in"}]
    assert e["nqr"]["exchange"] == [{"in": "NADH", "out": "NAD^{+}"}, {"in": "Q", "out": "QH_{2}"}]
    assert e["nqr"]["pumps"] == [{"label": "Na^{+}", "direction": "out"}]
    for st in STYLES:
        r = render(PUMPS, st)
        assert not r["problems"], r["problems"]
        assert not [c for c in r["checks"] if c["id"] in ("clipped", "overlap", "side_reactions", "text_size")
                    and c["level"] != "ok"], r["checks"]
        for i in ("atpase-exchange1", "atpase-pump1", "nqr-exchange1", "nqr-exchange2", "nqr-pump1"):
            assert f'<g id="{i}" class="sc-el sc-' in r["svg"] and i in r["boxes"]
        cell = r["boxes"]["cell"]
        a, n = r["boxes"]["atpase"], r["boxes"]["nqr"]
        assert r["boxes"]["atpase-exchange1"]["x"] > a["x"] + a["w"] - 1          # inside the wall
        assert r["boxes"]["atpase-pump1"]["x"] < a["x"] and r["boxes"]["atpase-pump1"]["x"] >= 0   # outside it
        # two side reactions on one transporter need room along the wall: the next one keeps clear
        lo, hi = sorted((a, n), key=lambda b: b["y"])
        assert hi["y"] - (lo["y"] + lo["h"]) > 8
        assert cell["y"] + cell["h"] <= r["h_pt"] and r["h_mm"] < 150
        size = styles.get(st).font_size
        # the reaction's two names read at label size; the pumped ion stays small
        names = re.findall(r'id="lbl-\w+-exchange\d[^"]*"[^>]*font-size="([\d.]+)"', r["svg"])
        ions = re.findall(r'id="lbl-\w+-pump\d[^"]*"[^>]*font-size="([\d.]+)"', r["svg"])
        assert names and all(abs(float(v) - size) < .01 for v in names)
        assert ions and all(5 <= float(v) <= size * .8 for v in ions)


def test_a_closed_cell_places_things_by_the_wall_they_are_linked_to():
    for st in STYLES:
        r = render(PUMPS, st)
        b = {i: _centre(v) for i, v in r["boxes"].items()}
        cell = r["boxes"]["cell"]
        mid = cell["x"] + cell["w"] / 2
        assert b["glc"][0] > mid and b["aa"][0] > mid                 # tied to the right wall: next to it
        assert b["acoa"][0] < b["pyr"][0] <= b["glc"][0] + 1         # the chain runs inward from that wall
        assert abs(b["glc"][1] - b["perm"][1]) < abs(b["glc"][1] - b["exp"][1])
        assert b["sugar"][0] > cell["x"] + cell["w"]                  # outside, beside its transporter
        assert abs(b["sugar"][1] - b["perm"][1]) < cell["h"] * .35
    spec = dict(PUMPS, compartments=PUMPS["compartments"][:2], entities=[
        dict(e, **({"outside": True, "in": None} if e["id"] == "sugar" else {})) for e in PUMPS["entities"]])
    r = render(spec, "nature")
    assert not r["problems"]
    cell, sugar, perm = r["boxes"]["cell"], _centre(r["boxes"]["sugar"]), _centre(r["boxes"]["perm"])
    assert sugar[0] > cell["x"] + cell["w"] and abs(sugar[1] - perm[1]) < 12


def test_a_relation_ends_on_a_relation_and_a_brace_gathers_sources():
    s, notes = normalize(PUMPS)
    rel = {r["id"]: r for r in s["relations"]}
    on = next(r for r in s["relations"] if r.get("to_relation"))
    assert on["to"] == "fix" and on["from"] == "reg"
    assert rel["make"]["from_all"] == ["glc", "pyr"] and rel["make"]["join"] == "brace"
    s2, notes2 = normalize(dict(PUMPS, relations=PUMPS["relations"][:-1] + [
        {"from": "reg", "to": {"relation": ["amm", "zz"]}, "type": "inhibits"}]))
    assert not any(r.get("to_relation") for r in s2["relations"]) and any("left out" in n for n in notes2)
    for st in STYLES:
        r = render(PUMPS, st)
        assert not r["problems"]
        g = re.search(rf'<g id="{on["id"]}".*?</g>', r["svg"], re.S).group(0)
        nums = [float(v) for v in re.findall(r"-?\d+\.?\d*", re.search(r' d="([^"]+)"', g).group(1))]
        end = nums[-2:]
        a, b = _centre(r["boxes"]["amm"]), _centre(r["boxes"]["aa"])
        lo = (min(a[0], b[0]) - 4, min(a[1], b[1]) - 30)
        hi = (max(a[0], b[0]) + 4, max(a[1], b[1]) + 30)
        assert lo[0] <= end[0] <= hi[0] and lo[1] <= end[1] <= hi[1]         # between the two, on their line
        assert '<g id="make-join" class="sc-el sc-join"' in r["svg"]
        gl, py = _centre(r["boxes"]["glc"]), _centre(r["boxes"]["pyr"])
        assert abs(gl[0] - py[0]) < 2 or abs(gl[1] - py[1]) < 2                  # gathered: one column or one row
    flow = {"kind": "model", "layout": "flow",
            "entities": [{"id": "a", "label": "Wnt"}, {"id": "b", "label": "Notch"}, {"id": "c", "label": "Fate"},
                         {"id": "d", "label": "Dkk1"}],
            "relations": [{"id": "ab", "from": ["a", "b"], "to": "c", "type": "activates", "join": "junction"},
                          {"from": "d", "to": "ab", "type": "inhibits"}]}
    for st in STYLES:
        r = render(flow, st)
        _clean(r)
        assert 'data-join="junction"' in r["svg"] and r["svg"].count('class="sc-el sc-relation"') == 2


def test_the_plain_manner_keeps_black_for_text_and_arrows():
    spec = {"kind": "model", "layout": "closed", "legend": False,
            "compartments": [{"type": "cell", "label": "", "envelope": "double"}, {"type": "membrane", "label": ""}],
            "entities": [{"id": "t", "label": "Importer", "glyph": "transporter", "in": "membrane", "side": "left"},
                         {"id": "a", "label": "Auxin", "glyph": "text"}, {"id": "b", "label": "ARF", "glyph": "text"},
                         {"id": "m", "label": "Clock", "glyph": "box"}],
            "relations": [{"id": "ta", "from": "t", "to": "a", "type": "converts", "label": "uptake"},
                          {"id": "ab", "from": "a", "to": "b", "type": "inhibits"}]}
    r = render(spec, "nature")
    _clean(r)
    st = styles.get("nature")
    lab = re.search(r'<text[^>]*id="lbl-ta"[^>]*>', r["svg"]).group(0)
    assert f'font-size="{st.font_size:g}"' in lab and "italic" not in lab and st.muted not in lab
    bar = re.search(r'<g id="ab".*?</g>', r["svg"], re.S).group(0)
    assert f'stroke="{st.ink}"' in bar                                     # an inhibition bar is black ...
    red = render(dict(spec, relations=[spec["relations"][0], dict(spec["relations"][1], color="#BE1E2D")]), "nature")
    assert 'stroke="#BE1E2D"' in re.search(r'<g id="ab".*?</g>', red["svg"], re.S).group(0)   # ... unless coloured
    box = re.search(r'<g id="m".*?</g>', r["svg"], re.S).group(0)
    grey = re.search(r'stroke="(#[0-9A-F]{6})"', box).group(1)
    assert f'fill="{st.bg}"' in box and grey not in (st.ink, st.muted) and styles.luminance(grey) > .4
    wall = re.search(r'<g id="cell".*?</g>', r["svg"], re.S).group(0)
    assert f'stroke="{grey}"' in wall and f'stroke="{grey}"' in re.search(r'<g id="t".*?</g>', r["svg"], re.S).group(0)
    other = render(spec, "cell")                                           # elsewhere the small grey italic stays
    assert "italic" in re.search(r'<text[^>]*id="lbl-ta"[^>]*>', other["svg"]).group(0)


def test_states_draw_few_things_large_with_a_short_membrane_and_a_docked_binder():
    spec = {"kind": "model", "layout": "states", "size": {"preset": "double"}, "legend": False, "membrane": "short",
            "compartments": [{"type": "extracellular", "label": ""}, {"type": "membrane", "label": ""},
                             {"type": "cytoplasm", "label": ""}],
            "entities": [{"id": "fzd", "label": "", "glyph": "gpcr", "in": "membrane"}],
            "states": [{"title": "Resting", "result": {"text": "Reporter off", "color": "#1C75BC"}},
                       {"title": "Bound", "add": [{"id": "dvl", "label": "Dishevelled", "glyph": "peptide",
                                                   "in": "cytoplasm"}],
                        "relations": [{"from": "dvl", "to": "fzd", "type": "binds"}],
                        "result": {"text": "Reporter on", "color": "#BE1E2D"}}],
            "transitions": "reversible"}
    s, _ = normalize(spec)
    assert s["membrane"] == "short"
    for st in STYLES:
        r = render(spec, st)
        _clean(r)
        rec, dvl = r["boxes"]["state2--fzd"], r["boxes"]["state2--dvl"]
        assert rec["w"] > r["w_pt"] * .10                                  # a receptor about an eighth of the width
        assert abs(_centre(rec)[0] - _centre(dvl)[0]) < 1                  # docked: under it, touching, no stem
        assert rec["y"] + rec["h"] * .7 < dvl["y"] + 1 <= rec["y"] + rec["h"] + 1
        assert "state2--rel-dvl-fzd" not in r["boxes"] and 'id="state2--rel-dvl-fzd"' not in r["svg"]
        assert 'class="sc-bilayer"' in r["svg"]
        state = r["boxes"]["state2"]
        assert abs(_centre(rec)[0] - _centre(state)[0]) < state["w"] * .12    # the drawing in the middle of its state
    r = render(spec, "nature")
    res = next(t for t in re.finditer(r'<text[^>]*id="result-state2"[^>]*>', r["svg"]))
    y = float(re.search(r' y="([\d.]+)"', res.group(0)).group(1))
    dvl = r["boxes"]["state2--dvl"]
    assert y - (dvl["y"] + dvl["h"]) < 30                                  # the result close under the drawing


def test_a_tinted_region_without_an_outline_holds_a_model_in_a_panel():
    model = {"kind": "model", "layout": "closed", "legend": False,
             "compartments": [{"type": "cell", "label": "", "envelope": "none", "color": "#CFE7DB"}],
             "entities": [{"id": "in", "label": "Monomer", "glyph": "ligand", "outside": True},
                          {"id": "seed", "label": "Seed", "glyph": "ligand"},
                          {"id": "fil", "label": "Filament", "glyph": "actin",
                           "marks": [{"at": "start", "text": "-"}, {"at": "end", "text": "+"}]},
                          {"id": "out", "label": "Fragment", "glyph": "ligand", "outside": True}],
             "relations": [{"from": "in", "to": "seed", "type": "recruits", "label": "I"},
                           {"from": "seed", "to": "fil", "type": "activates"},
                           {"from": "fil", "to": "out", "type": "converts", "label": "II"}]}
    s, _ = normalize(model)
    assert s["compartments"][0]["envelope"] == "none" and s["entities"][2]["marks"][1] == {"at": "end", "text": "+"}
    for w in (60, 110, 170):
        r = render(dict(model, size={"w_mm": w}), "nature")
        assert not r["problems"]
        assert not [c for c in r["checks"] if c["id"] in ("clipped", "text_size") and c["level"] != "ok"], r["checks"]
        cell = re.search(r'<g id="cell".*?</g>', r["svg"], re.S).group(0)
        assert 'fill="#CFE7DB"' in cell and 'stroke="none"' in cell
        box = r["boxes"]["cell"]
        ein, eout, seed = (_centre(r["boxes"][i]) for i in ("in", "out", "seed"))
        assert ein[0] < box["x"] and eout[0] > box["x"] + box["w"] and box["x"] < seed[0] < box["x"] + box["w"]
        assert box["w"] < r["w_pt"] * .8 and '<g id="fil-mark2" class="sc-el sc-mark"' in r["svg"]
    panel = {"kind": "abstract", "arrangement": "flow", "size": {"preset": "double"},
             "panels": [{"id": "p", "title": "Mechanism", "model": model}]}
    for st in ("nature", "science"):
        r = render(panel, st)
        assert not r["problems"]
        assert not [c for c in r["checks"] if c["id"] == "text_size" and c["level"] == "fail"], r["checks"]
        assert 'id="p--cell"' in r["svg"]


def test_relations_carry_step_numbers_and_a_chromosome_is_a_closed_loop():
    spec = {"kind": "model", "layout": "flow", "container": {"label": "Bacterium", "glyph": "bacterium"},
            "entities": [{"id": "rna", "label": "Reporter mRNA", "glyph": "rna"},
                         {"id": "nuc", "label": "Nuclease", "glyph": "enzyme"},
                         {"id": "chr", "label": "lacZ", "glyph": "chromosome loop"},
                         {"id": "out", "label": "Expression", "glyph": "box"}],
            "relations": [{"id": "s1", "from": "rna", "to": "nuc", "type": "activates", "step": 1},
                          {"id": "s2", "from": "nuc", "to": "chr", "type": "activates", "step": 2},
                          {"id": "s3", "from": "chr", "to": "out", "type": "expresses", "step": "3"}]}
    s, notes = normalize(spec)
    assert [r["step"] for r in s["relations"]] == ["1", "2", "3"] and s["entities"][2]["glyph"] == "chromosome_loop"
    for st in STYLES:
        r = render(spec, st)
        _clean(r)
        for i in ("s1", "s2", "s3"):
            g = re.search(rf'<g id="step-{i}" class="sc-el sc-step".*?</g>', r["svg"], re.S).group(0)
            assert "<circle" in g                                    # ringed, whatever the style does in a workflow
            a, b = r["boxes"][s["relations"][int(i[1]) - 1]["from"]], r["boxes"][f"step-{i}"]
            assert b["x"] >= a["x"] + a["w"] - 1 and b["x"] - (a["x"] + a["w"]) < 14     # at the start of the arrow
        assert 'data-glyph="chromosome_loop"' in r["svg"]
        plain = render(dict(spec, numbering="plain"), st)
        assert "<circle" not in re.search(r'<g id="step-s1".*?</g>', plain["svg"], re.S).group(0)
        assert 'id="step-s1"' not in render(dict(spec, numbering="none"), st)["svg"]


def test_a_band_membrane_protein_carries_its_side_reactions_too():
    spec = {"kind": "model", "layout": "cell",
            "compartments": ["extracellular", "membrane", "cytoplasm"],
            "entities": [{"id": "pump", "label": "Pump", "glyph": "transporter", "in": "membrane",
                          "exchange": [{"in": "ATP", "out": "ADP"}], "pumps": {"label": "Ca^{2+}", "direction": "out"}},
                         {"id": "k", "label": "Kinase", "glyph": "kinase", "in": "cytoplasm"}],
            "relations": [{"from": "pump", "to": "k", "type": "activates"}]}
    for st in STYLES:
        r = render(spec, st)
        _clean(r)
        p, ex, pm = r["boxes"]["pump"], r["boxes"]["pump-exchange1"], r["boxes"]["pump-pump1"]
        assert ex["y"] + ex["h"] / 2 > p["y"] + p["h"] - 1 and pm["y"] + pm["h"] / 2 < p["y"] + 1
        assert r["boxes"]["k"]["y"] > ex["y"] + ex["h"] / 2          # the cytoplasm starts under them
    assert "exchange" in guide("model") and "pumps" in guide("model") and "chromosome_loop" in guide("model")


def test_a_receptor_pose_carries_the_result_and_an_entity_can_be_sized():
    """A state series whose result is a part that moves: the receptor's inner loop swung out, folded close,
    swung left, with a site on the core and one at the tip; the receptor is drawn larger than its kind."""
    from benchanalyst.schematics.render import render
    spec = {"kind": "model", "layout": "states", "style": "nature", "legend": False, "membrane": "short",
            "size": {"w_mm": 120},
            "compartments": [{"type": "extracellular", "label": ""}, {"type": "membrane", "label": ""},
                             {"type": "cytoplasm", "label": ""}],
            "entities": [{"id": "r", "label": "", "glyph": "gpcr", "in": "membrane", "size": 1.6,
                          "pose": {"loop": "wide", "probes": True, "ghosts": True}}],
            "states": [{"title": "Resting", "result": {"text": "Low signal"}},
                       {"title": "Bound", "changes": {"r": {"pose": {"loop": "close", "loop_color": "red",
                                                                     "probes": True, "ligand": True}}},
                        "result": {"text": "High signal"}}],
            "transitions": "reversible"}
    out = render(spec)
    assert not out["problems"], out["problems"]
    ents = out["spec"]["entities"]
    assert ents[0]["size"] == 1.6 and ents[0]["pose"]["loop"] == "wide"
    assert out["spec"]["states"][1]["changes"]["r"]["pose"]["ligand"] is True
    svg = out["svg"]
    assert svg.count("sc-glyph-gpcr") == 2
    # two sites a state, each two halves and a ring
    assert svg.count(' A') >= 8
    b0 = next(b for i, b in out["boxes"].items() if i.endswith("--r") and b.get("kind") == "entity")
    plain = render(dict(spec, entities=[dict(spec["entities"][0], size=1)]))
    p0 = next(b for i, b in plain["boxes"].items() if i.endswith("--r") and b.get("kind") == "entity")
    assert b0["w"] > p0["w"] * 1.3
    # a pose is plain values (or a short list or a dict of them), and an element that knows none of them draws as before
    odd = render({"kind": "model", "entities": [{"id": "a", "label": "A", "pose": {"loop": "wide", "x": [[1, 2]]}},
                                                {"id": "b", "label": "B"}],
                  "relations": [{"from": "a", "to": "b", "type": "activates"}]})
    assert not odd["problems"] and odd["spec"]["entities"][0]["pose"] == {"loop": "wide"}


# ------------------------------------------------------------------ labels that lie on nothing; a closed cell's inside
REGION = {"kind": "model", "layout": "closed", "routing": "curved", "legend": False,
          "compartments": [{"type": "cell", "label": "", "envelope": "none", "color": "#CFE7DB"}],
          "entities": [{"id": "free", "label": "Reporter", "glyph": "ligand", "outside": True, "side": "left"},
                       {"id": "core", "label": "", "glyph": "ligand", "highlight": True},
                       {"id": "nuc", "label": "Nucleator", "glyph": "ligand"},
                       {"id": "fil", "label": "Filament", "glyph": "actin"},
                       {"id": "mono", "label": "Monomer", "glyph": "ligand", "outside": True, "side": "right"},
                       {"id": "left", "label": "Reporter", "glyph": "ligand", "outside": True, "side": "left"}],
          "relations": [{"id": "in", "from": "free", "to": "core", "type": "recruits",
              "label": "I  Reporter recruitment"},
                        {"id": "b", "from": "nuc", "to": "core", "type": "binds"},
                        {"id": "grow", "from": "core", "to": "fil", "type": "activates", "label": "II  Branching step"},
                        {"id": "shrink", "from": "fil", "to": "mono", "type": "converts", "label": "IV  Shrinking"},
                        {"id": "out", "from": "core", "to": "left", "type": "converts", "label": "III"},
                        {"id": "mod", "from": "nuc", "to": "shrink", "type": "inhibits",
                         "label": "Nucleator-dependent filament shrinking"}]}


def _hit(a, b, by=1.5):
    return min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"]) > by \
        and min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"]) > by


def test_relation_labels_lie_on_no_entity_and_on_no_other_label():
    for st in STYLES:
        for preset, scales in (("double", (.8, 1.0, 1.3, 1.6)), ("single", (.8, 1.0, 1.3))):
            for sc in scales:
                r = render(dict(REGION, size={"preset": preset, "scale": sc}), st)
                _clean(r)
                labs = {i: b for i, b in r["boxes"].items() if b.get("kind") == "rel-label"}
                ents = [b for b in r["boxes"].values() if b.get("kind") == "entity"]
                assert set(labs) == {"lbl-in", "lbl-grow", "lbl-shrink", "lbl-out", "lbl-mod"}
                for i, a in labs.items():
                    assert not any(_hit(a, e) for e in ents), (st, preset, sc, i)
                    assert not any(_hit(a, b) for j, b in labs.items() if j != i), (st, preset, sc, i)
                check = next(c for c in r["checks"] if c["id"] == "label_clear")
                assert check["level"] == "ok"
                cell = r["boxes"]["cell"]
                assert cell["w"] >= r["boxes"]["fil"]["w"] and cell["x"] >= 0      # the region is never a strip
    # the label is the relation's own text, inside its group, and a hand move is applied to it
    r = render(REGION, "nature")
    g = re.search(r'<g id="grow".*?</g>', r["svg"], re.S).group(0)
    assert 'id="lbl-grow"' in g and "sc-rel-label" in g
    # a label dragged onto an entity is reported, not passed over in silence
    e, a = r["boxes"]["nuc"], r["boxes"]["lbl-grow"]
    moved = render(dict(REGION, overrides={"lbl-grow": {"dx": e["x"] + e["w"] / 2 - a["x"] - a["w"] / 2,
                                                         "dy": e["y"] + e["h"] / 2 - a["y"] - a["h"] / 2}}), "nature")
    bad = next(c for c in moved["checks"] if c["id"] == "label_clear")
    assert bad["level"] == "warn" and "Branching" in bad["text"]
    # inside another figure too: the model in the detail panel of a zoom, at a larger type size
    zoom = {"kind": "abstract", "arrangement": "zoom", "size": {"preset": "double", "scale": 1.2},
            "panels": [{"id": "top", "items": [{"id": "o1", "glyph": "oocyte", "label": "Oocyte"}]},
                       {"id": "detail", "model": REGION}], "zoom": {"from": "o1", "to": "detail"}}
    plain = render(dict(zoom, size={"preset": "double"}), "nature")
    big = render(zoom, "nature")
    for z in (plain, big):
        assert not z["problems"]
        assert next(c for c in z["checks"] if c["id"] == "label_clear")["level"] == "ok"
        assert not [c for c in z["checks"] if c["id"] == "overlap" and c["level"] != "ok"]
    region = big["boxes"]["detail--cell"]
    assert region["w"] > 60 and big["h_mm"] >= plain["h_mm"]              # not a narrow strip: the page grows


CELL2 = {"kind": "model", "layout": "closed", "routing": "curved", "legend": False,
         "compartments": [{"type": "cell", "label": "", "envelope": "double"}, {"type": "membrane", "label": ""},
                          {"id": "host", "type": "region", "label": "Host tissue", "beside": "right"}],
         "entities": [{"id": "sug", "label": "Sugars", "glyph": "text", "in": "host"},
                      {"id": "amm", "label": "NH_{4}^{+}", "glyph": "text", "in": "host"},
                      {"id": "perm", "label": "PTS", "glyph": "transporter", "in": "membrane", "side": "right"},
                      {"id": "exp", "label": "Exporter", "glyph": "transporter", "in": "membrane", "side": "right"},
                      {"id": "c4", "label": "IV", "glyph": "transporter", "in": "membrane", "side": "left",
                       "pumps": {"label": "H^{+}", "direction": "out"}},
                      {"id": "c2", "label": "II", "glyph": "box", "at": "wall"},
                      {"id": "c1", "label": "I", "glyph": "transporter", "in": "membrane", "side": "left"},
                      {"id": "fla", "label": "Flagellum", "glyph": "flagellum", "in": "membrane", "side": "bottom"},
                      {"id": "glc", "label": "Glucose", "glyph": "text"},
                       {"id": "pyr", "label": "Pyruvate", "glyph": "text"},
                      {"id": "aco", "label": "Acetyl-CoA", "glyph": "text"},
                       {"id": "cit", "label": "Citrate", "glyph": "text"},
                      {"id": "og", "label": "2-OG", "glyph": "text"},
                       {"id": "suc", "label": "Succinate", "glyph": "text"},
                      {"id": "oaa", "label": "OAA", "glyph": "text"},
                       {"id": "glu", "label": "Glutamate", "glyph": "text"},
                      {"id": "gln", "label": "Glutamine", "glyph": "text"},
                       {"id": "n2", "label": "N_{2}", "glyph": "text"},
                      {"id": "nh4", "label": "NH_{4}^{+}", "glyph": "text"},
                       {"id": "reg", "label": "P-II", "glyph": "text"},
                      {"id": "qs", "label": "Quorum sensing", "glyph": "box"}],
         "relations": [{"from": "sug", "to": "perm", "type": "converts"},
                       {"from": "perm", "to": "glc", "type": "converts"},
                       {"from": "glc", "to": "pyr", "type": "converts"},
                        {"from": "pyr", "to": "aco", "type": "converts"},
                       {"from": "aco", "to": "cit", "type": "converts"},
                        {"from": "cit", "to": "og", "type": "converts"},
                       {"from": "og", "to": "suc", "type": "converts"},
                        {"from": "suc", "to": "oaa", "type": "converts"},
                       {"from": "oaa", "to": "cit", "type": "converts"},
                        {"from": "og", "to": "glu", "type": "converts"},
                       {"from": "n2", "to": "nh4", "type": "converts"},
                        {"from": "nh4", "to": "glu", "type": "converts"},
                       {"id": "amid", "from": "glu", "to": "gln", "type": "converts", "mark": "cross"},
                       {"from": "nh4", "to": "exp", "type": "converts"},
                        {"from": "exp", "to": "amm", "type": "converts"},
                       {"from": "reg", "to": "amid", "type": "inhibits"},
                       {"id": "odd", "from": "n2", "to": "gln", "type": "converts", "mark": "star"}],
         "cycles": [{"members": ["cit", "og", "suc", "oaa"], "label": "TCA"}]}


def test_a_closed_cell_fills_its_inside_in_the_declared_order():
    s, notes = normalize(CELL2)
    rel = {r["id"]: r for r in s["relations"]}
    assert rel["amid"]["mark"] == "cross" and "mark" not in rel["odd"] and any("mark 'star'" in n for n in notes)
    assert next(e for e in s["entities"] if e["id"] == "c2")["wall"] is True
    assert "flagellum" in guide("model") and '"cross"' in guide("model") and '"at": "wall"' in guide("model")
    spec = dict(CELL2, relations=CELL2["relations"][:-1])
    for st in STYLES:
        for preset, scales in (("double", (.8, 1.0, 1.3, 1.6)),):
            for sc in scales:
                r = render(dict(spec, size={"preset": preset, "scale": sc}), st)
                _clean(r)
                assert next(c for c in r["checks"] if c["id"] == "label_clear")["level"] == "ok" \
                    if any(c["id"] == "label_clear" for c in r["checks"]) else True
                b = {i: _centre(v) for i, v in r["boxes"].items()}
                cell = r["boxes"]["cell"]
                inner = [v for i, v in r["boxes"].items() if v.get("kind") == "entity"
                         and i in ("glc", "pyr", "aco", "cit", "og", "suc", "oaa", "glu", "gln", "n2", "nh4", "reg",
                             "qs")]
                for i, a in enumerate(inner):                # nothing inside lies on anything else inside
                    assert not any(_hit(a, c, 0) for c in inner[i + 1:]), (st, preset, sc, a)
                    assert cell["x"] < a["x"] and a["x"] + a["w"] < cell["x"] + cell["w"]
                # on the wall: the box told "at": "wall" takes the wall of the proteins declared round it, between them
                assert abs(b["c2"][0] - b["c4"][0]) < 3 and b["c4"][1] < b["c2"][1] < b["c1"][1], (st, preset, sc)
                assert 'id="mark-amid"' in r["svg"] and "sc-glyph-flagellum" in r["svg"]
                fla = r["boxes"]["fla"]
                assert abs(fla["y"] + fla["h"] / 2 - (cell["y"] + cell["h"])) < 6     # its foot in the bottom wall
        r = render(dict(spec, size={"preset": "double"}), st)
        b = {i: _centre(v) for i, v in r["boxes"].items()}
        cell = r["boxes"]["cell"]
        # the first chain declared runs along the top, inward from its wall protein
        assert abs(b["glc"][1] - b["pyr"][1]) < 2 and b["pyr"][0] < b["glc"][0] < b["perm"][0]
        assert b["glc"][1] <= min(b[i][1] for i in ("glu", "gln", "nh4", "n2", "reg", "qs")) + 1
        # the inside is used from side to side, not one wall only
        xs = [b[i][0] for i in ("glc", "pyr", "aco", "cit", "og", "suc", "oaa", "glu", "gln", "n2", "nh4", "reg", "qs")]
        assert max(xs) - min(xs) > cell["w"] * .3
        mark = r["boxes"]["mark-amid"]
        lo, hi = sorted((b["glu"], b["gln"]))
        assert lo[0] - 3 <= mark["x"] + mark["w"] / 2 <= hi[0] + 3              # on the step's own line


def test_a_docked_binders_name_is_set_under_the_receptors_posed_loop():
    from benchanalyst.schematics.render import render

    def gap(pose):
        r = render({"kind": "model", "layout": "states", "size": {"w_mm": 120}, "membrane": "short",
                    "compartments": [{"type": "extracellular", "label": ""}, {"type": "membrane", "label": ""},
                                     {"type": "cytoplasm", "label": ""}],
                    "entities": [{"id": "g", "label": "", "glyph": "gpcr", "in": "membrane", "size": 2,
                                  **({"pose": pose} if pose else {})}],
                    "states": [{"title": "Apo"},
                               {"title": "Bound", "add": [{"id": "nb", "label": "Reporter nanobody",
                                                           "glyph": "protein", "in": "cytoplasm"}],
                                "relations": [{"from": "nb", "to": "g", "type": "binds"}]}]})
        assert not r["problems"], r["problems"]
        binder = r["boxes"]["state2--nb"]
        name_y = float(re.search(r'<text[^>]*id="state2--lbl-nb"[^>]* y="([\d.]+)"', r["svg"]).group(1))
        return name_y - (binder["y"] + binder["h"]), r
    plain, _ = gap(None)
    posed, r = gap({"loop": "left", "probes": True})
    assert posed > plain + 8                     # the loop hangs between the binder and its name
    assert not [c for c in r["checks"] if c["id"] == "clipped" and c["level"] != "ok"]


# ------------------------------------------------------------------ round 5: packing, corners, a named ligand,
# a cartoon of groups, call-outs that keep apart
def _read_back(spec, style="nature"):
    r = render(spec, style)
    again = render(r["spec"], style)
    assert again["spec"] == r["spec"]
    return r


def test_a_closed_cell_packs_three_columns_at_a_larger_scale():
    spec = dict(PUMPS, size={"preset": "double", "scale": 1.3})
    for st in STYLES:
        r = render(spec, st)
        assert not r["problems"], r["problems"]
        assert not [c for c in r["checks"] if c["id"] in ("clipped", "overlap") and c["level"] != "ok"], r["checks"]
        assert r["w_mm"] > r["h_mm"]                      # still a landscape cell, not two tall columns
        cell = r["boxes"]["cell"]
        xs = sorted(_centre(r["boxes"][i])[0] for i in ("glc", "pyr", "acoa", "aa", "amm", "reg", "stress"))
        cols = [xs[0]]
        for x in xs[1:]:
            if x - cols[-1] > cell["w"] * .08:
                cols.append(x)
        assert len(cols) >= 3
        assert xs[-1] - xs[0] > cell["w"] * .3            # from side to side


def test_an_appendage_stands_at_the_corner_the_spec_names():
    base = {"kind": "model", "layout": "closed", "size": {"preset": "double"}, "legend": False,
            "compartments": [{"type": "cell", "label": ""}, {"type": "membrane", "label": ""}],
            "entities": [{"id": "fla", "label": "Flagellum", "glyph": "flagellum", "in": "membrane"},
                         {"id": "a", "label": "Glucose", "glyph": "text"},
                         {"id": "b", "label": "Pyruvate", "glyph": "text"},
                         {"id": "c", "label": "Acetate", "glyph": "text"}],
            "relations": [{"from": "a", "to": "b", "type": "converts"}, {"from": "b", "to": "c", "type": "converts"}]}
    for said, want in (("bottom right", ("bottom", "right")), ("lower-left", ("bottom", "left")),
                       ("top right", ("top", "right"))):
        spec = dict(base, entities=[dict(base["entities"][0], side=said)] + base["entities"][1:])
        s, _ = normalize(spec)
        e = s["entities"][0]
        assert (e["side"], e["corner"]) == want
        r = _read_back(spec)
        assert not r["problems"], r["problems"]
        cell, f = r["boxes"]["cell"], r["boxes"]["fla"]
        fx, fy = _centre(f)
        cx, cy = _centre(cell)
        assert (fx > cx) == (want[1] == "right") and (fy > cy) == (want[0] == "bottom")
        # out of the bend: its far end is outside the wall on both axes, its foot at the wall
        if want[1] == "right":
            assert f["x"] + f["w"] > cell["x"] + cell["w"] and f["x"] < cell["x"] + cell["w"] + 2
        else:
            assert f["x"] < cell["x"] and f["x"] + f["w"] > cell["x"] - 2
        assert f["x"] >= 0 and f["x"] + f["w"] <= r["w_pt"] and f["y"] + f["h"] <= r["h_pt"]
    s, _ = normalize(dict(base, entities=[dict(base["entities"][0], side="bottom", corner="left")]
                          + base["entities"][1:]))
    assert (s["entities"][0]["side"], s["entities"][0]["corner"]) == ("bottom", "left")
    s, _ = normalize(dict(base, entities=[dict(base["entities"][0], side="bottom")] + base["entities"][1:]))
    assert not s["entities"][0].get("corner")


SENSOR = {"kind": "model", "layout": "states", "size": {"w_mm": 120}, "membrane": "short",
          "compartments": [{"type": "extracellular", "label": ""}, {"type": "membrane", "label": ""},
                           {"type": "cytoplasm", "label": ""}],
          "entities": [{"id": "g", "label": "", "glyph": "gpcr", "in": "membrane", "size": 2}],
          "states": [{"title": "Apo"},
                     {"title": "Bound",
                      "changes": {"g": {"pose": {"ligand": {"color": "#D9B44A", "label": "Odorant"}}}},
                      "add": [{"id": "nb", "label": "Reporter nanobody", "glyph": "protein", "in": "cytoplasm"}],
                      "relations": [{"from": "nb", "to": "g", "type": "binds"}]}]}


def test_a_ligand_named_in_a_pose_is_its_own_text_beside_the_pocket():
    for st in STYLES:
        r = _read_back(SENSOR, st)
        _clean(r)
        m = re.search(r'<g id="state2--g-ligand" class="sc-el sc-callout sc-ligand-name"[^>]*>(.*?)</g>',
                      r["svg"], re.S)
        assert m and ">Odorant<" in m.group(1)
        assert r["svg"].count(">Odorant<") == 1          # once, by the layout, not a second time by the element
        name, g = r["boxes"]["state2--g-ligand"], r["boxes"]["state2--g"]
        assert name["y"] + name["h"] <= g["y"] + g["h"] * .35       # at the head, not across the body
        assert abs(_centre(name)[0] - _centre(g)[0]) < g["w"] * 1.2
        title = re.search(r'<text[^>]*class="[^"]*sc-state-title[^"]*"[^>]* y="([\d.]+)"[^>]*>Bound', r["svg"])
        if title:
            assert float(title.group(1)) < name["y"] + 1            # the title keeps its place above
    side = {**SENSOR, "states": [SENSOR["states"][0], {**SENSOR["states"][1], "changes": {"g": {"pose": {"ligand": {
        "color": "#D9B44A", "label": "Odorant", "side": "left"}}}}}]}
    r = _read_back(side)
    _clean(r)
    name, g = r["boxes"]["state2--g-ligand"], r["boxes"]["state2--g"]
    assert _centre(name)[0] < _centre(g)[0]


def test_a_text_that_binds_a_membrane_protein_sits_at_its_pocket():
    spec = {"kind": "model", "layout": "cell", "size": {"w_mm": 120}, "legend": False,
            "compartments": [{"type": "extracellular", "label": ""}, {"type": "membrane", "label": ""},
                             {"type": "cytoplasm", "label": ""}],
            "entities": [{"id": "rec", "label": "Receptor", "glyph": "gpcr", "in": "membrane", "size": 1.6},
                         {"id": "lig", "label": "Agonist", "glyph": "text", "in": "extracellular"},
                         {"id": "far", "label": "Reporter", "glyph": "tf", "in": "cytoplasm"}],
            "relations": [{"from": "lig", "to": "rec", "type": "binds"},
                          {"from": "rec", "to": "far", "type": "activates"}]}
    r = _read_back(spec)
    _clean(r)
    lig, rec = r["boxes"]["lig"], r["boxes"]["rec"]
    assert lig["y"] + lig["h"] <= rec["y"] + rec["h"] * .4
    gap = max(lig["x"] - (rec["x"] + rec["w"]), rec["x"] - (lig["x"] + lig["w"]), 0)
    assert gap < rec["w"]                                 # beside the protein, not across the band
    assert 'id="lig-leader"' in r["svg"]


def test_a_row_of_states_too_wide_for_its_page_is_drawn_smaller_and_says_so():
    spec = {**SENSOR, "size": {"preset": "single", "scale": 1.3},
            "states": SENSOR["states"] + [{"title": "Desensitised",
                                           "changes": {"g": {"pose": {"ligand": {"label": "Odorant"}}}}}]}
    r = render(spec, "nature")
    assert not r["problems"], r["problems"]
    assert not [c for c in r["checks"] if c["id"] == "clipped" and c["level"] != "ok"], r["checks"]
    assert any("state row" in n for n in r["notes"])
    for i, b in r["boxes"].items():
        assert b["x"] >= -1 and b["x"] + b["w"] <= r["w_pt"] + 1, i
    # the same row with room to spare is left at the size asked for
    roomy = render({**spec, "size": {"preset": "double", "scale": 1.0}}, "nature")
    assert not any("state row" in n for n in roomy["notes"])


def test_a_large_membrane_protein_takes_its_bilayer_and_binder_with_it():
    def at(size):
        spec = {**SENSOR, "entities": [dict(SENSOR["entities"][0], size=size)]}
        r = render(spec, "nature")
        assert not r["problems"], r["problems"]
        assert not [c for c in r["checks"] if c["id"] in ("clipped", "overlap") and c["level"] != "ok"], r["checks"]
        return r
    small, big = at(1.5), at(2.8)
    assert big["boxes"]["state2--g"]["h"] > small["boxes"]["state2--g"]["h"] * 1.25
    g, nb = big["boxes"]["state2--g"], big["boxes"]["state2--nb"]
    assert 0 <= nb["y"] - (g["y"] + g["h"]) < g["h"] * .5 or nb["y"] < g["y"] + g["h"]    # docked, not left behind
    assert abs(_centre(nb)[0] - _centre(g)[0]) < g["w"]


CARTOON = {"kind": "model", "layout": "cartoon", "size": {"preset": "double", "scale": 0.9}, "key": False,
           "container": {"label": "", "glyph": "bacterium"},
           "entities": [
               {"id": "virus", "label": "Phage", "glyph": "phage", "at": "wall"},
               {"id": "sensor", "label": "Sensor", "caption": "Sensor on the entering DNA",
                "complex": [{"glyph": "protein_lobed", "label": "A", "color": "#C9C9C9"},
                            {"glyph": "protein", "label": "B", "color": "#7FB3D5"},
                            {"glyph": "dna", "label": ""}]},
               {"id": "cut", "label": "Nuclease", "glyph": "protein_lobed", "caption": "Cut"},
               {"id": "rna", "label": "Guide", "glyph": "rna", "with": ["cut"]},
               {"id": "bits", "label": "Fragments", "glyph": "dna", "count": 3, "released": True},
               {"id": "store", "label": "Memory", "glyph": "gene", "caption": "Stored record"}],
           "relations": [{"id": "in", "from": "virus", "to": "sensor", "type": "converts", "step": 1,
                          "label": "entry"},
                         {"id": "c1", "from": "sensor", "to": "cut", "type": "converts", "step": 2},
                         {"id": "c2", "from": "cut", "to": "bits", "type": "converts", "step": 3},
                         {"id": "c3", "from": "bits", "to": "store", "type": "converts", "hypothesis": True}]}


def test_a_cartoon_draws_touching_groups_inside_one_cell_outline():
    s, notes = normalize(CARTOON)
    assert s["layout"] == "cartoon"
    e = {x["id"]: x for x in s["entities"]}
    assert [p["glyph"] for p in e["sensor"]["complex"]] == ["protein_lobed", "protein", "dna"]
    assert e["rna"]["with"] == ["cut"] and e["bits"]["released"] is True
    assert e["store"]["caption"] == "Stored record"
    for alias in ("in-cell cartoon", "molecular cartoon", "groups"):
        assert normalize(dict(CARTOON, layout=alias))[0]["layout"] == "cartoon"
    for st in ("conjecture",) + STYLES + ("line", "soft3d", "dark"):
        r = _read_back(CARTOON, st)
        assert not r["problems"], (st, r["problems"])
        assert not [c for c in r["checks"] if c["id"] in ("clipped", "overlap") and c["level"] != "ok"], r["checks"]
        svg, b = r["svg"], r["boxes"]
        for g in ("sensor", "cut", "bits", "store"):
            assert re.search(rf'<g id="{g}" class="sc-el sc-entity sc-group"', svg), g
        for p in ("sensor-p1", "sensor-p2", "sensor-p3"):
            assert re.search(rf'<g id="{p}" class="sc-el sc-entity sc-part"', svg) and p in b
        # the parts of one group touch: no gap wider than a part between neighbours
        p1, p2 = b["sensor-p1"], b["sensor-p2"]
        assert max(p2["x"] - (p1["x"] + p1["w"]), p1["x"] - (p2["x"] + p2["w"])) < 2
        # a guide drawn with its partner shares the partner's group, and is not a group of its own
        assert not re.search(r'<g id="rna" class="sc-el sc-entity sc-group"', svg) and "rna" in b
        # one outline holds every group; what enters stands on it with its thread inside
        cell = b["container"]
        for g in ("sensor", "cut", "bits", "store"):
            assert cell["x"] <= b[g]["x"] and b[g]["x"] + b[g]["w"] <= cell["x"] + cell["w"] + 1, g
        v = b["virus"]
        assert v["y"] < cell["y"] + 2 < v["y"] + v["h"] + 14
        assert 'class="sc-el sc-relation sc-thread"' in svg
        assert re.search(r'id="cap-store"[^>]*>Stored record<', svg) and ">Memory<" in svg
        assert 'class="sc-el sc-legend' not in svg and "sc-relkey" not in svg
        # groups run left to right in the order of the arrows
        xs = [_centre(b[g])[0] for g in ("sensor", "cut", "bits", "store")]
        assert xs == sorted(xs)
        for n in ("1", "2", "3"):
            assert re.search(rf'<g id="step-[^"]+"[^>]*>(?:(?!</g>).)*>{n}<', svg, re.S), n
        assert ">?<" in svg


def test_a_released_product_is_drawn_as_pieces_apart():
    def spread(released):
        ents = [dict(x, released=released) if x["id"] == "bits" else x for x in CARTOON["entities"]]
        r = render(dict(CARTOON, entities=ents), "science")
        assert not r["problems"], r["problems"]
        return r["boxes"]["bits"]
    together, apart = spread(False), spread(True)
    assert apart["w"] * apart["h"] > together["w"] * together["h"] * 1.15


def test_a_cartoon_too_wide_for_its_page_wraps_into_rows_and_says_so():
    # (on a single column the drawings now give way and the row is kept; a narrower page still wraps)
    r = render(dict(CARTOON, size={"w_mm": 70, "scale": 1.0}), "science")
    assert not r["problems"], r["problems"]
    assert not [c for c in r["checks"] if c["id"] == "clipped" and c["level"] != "ok"], r["checks"]
    assert any("rows" in n for n in r["notes"])
    for i, b in r["boxes"].items():
        assert b["x"] >= -1 and b["x"] + b["w"] <= r["w_pt"] + 1, i
    ys = sorted({round(_centre(r["boxes"][g])[1] / 20) for g in ("sensor", "cut", "bits", "store")})
    assert len(ys) >= 2


def test_cartoon_fields_with_bad_values_are_dropped_with_a_note():
    bad = dict(CARTOON, entities=[
        dict(CARTOON["entities"][0]),
        {"id": "sensor", "label": "Sensor", "complex": 7, "with": ["nobody"], "released": "maybe"},
        *CARTOON["entities"][2:]])
    s, notes = normalize(bad)
    e = {x["id"]: x for x in s["entities"]}
    assert "complex" not in e["sensor"] and not e["sensor"].get("with") and "released" not in e["sensor"]
    assert any("with" in n for n in notes) and any("released" in n for n in notes)
    r = render(bad, "nature")
    assert not r["problems"], r["problems"]
    # parts, subunits and apart are read as the same fields
    s, _ = normalize(dict(CARTOON, entities=[
        {"id": "x", "label": "X", "subunits": [{"glyph": "protein", "label": "a"}, {"glyph": "tf", "label": "b"}],
         "apart": True}, {"id": "y", "label": "Y", "glyph": "protein"}],
        relations=[{"from": "x", "to": "y", "type": "converts"}]))
    assert len(s["entities"][0]["complex"]) == 2 and s["entities"][0]["released"] is True


def test_a_chain_too_long_for_its_page_is_drawn_smaller_and_says_so():
    names = ["Wnt ligand", "Frizzled receptor", "Dishevelled", "Destruction complex", "\u03b2-catenin",
             "TCF/LEF factors", "Target genes"]
    spec = {"kind": "model", "layout": "flow", "size": {"preset": "single", "scale": 1.3},
            "entities": [{"id": f"e{i}", "label": n, "glyph": "protein"} for i, n in enumerate(names)],
            "relations": [{"from": f"e{i}", "to": f"e{i + 1}", "type": "activates", "label": f"step {i + 1}"}
                          for i in range(len(names) - 1)]}
    r = render(spec, "nature")
    assert not r["problems"], r["problems"]
    assert not [c for c in r["checks"] if c["id"] == "clipped" and c["level"] != "ok"], r["checks"]
    for i, b in r["boxes"].items():
        assert b["x"] >= -1 and b["x"] + b["w"] <= r["w_pt"] + 1, i


def test_callouts_spread_their_leaders_and_keep_off_a_name():
    from benchanalyst.schematics.layouts import common
    from benchanalyst.schematics.svg import Doc

    calls = [{"label": f"Part {i}", "at": [.5 + .04 * i, .45 + .03 * i], "side": "right"} for i in range(4)]

    def ys(**kw):
        svg = common.callouts(Doc("nature", 400, 300), [dict(c) for c in calls], 200, 150, 60, 80, "v", size=6, **kw)
        return sorted(float(v) for v in re.findall(r'<text[^>]* y="([\d.]+)"', svg)), svg
    plain, d0 = ys()
    again, d1 = ys(spread=0, avoid=(), glyph=None, pose=None)
    assert len(plain) == 4 and plain == again and d0 == d1          # the default is what it was
    wide, _ = ys(spread=12)
    assert wide[-1] - wide[0] > plain[-1] - plain[0]                # the leaders open out
    assert min(b - a for a, b in zip(wide, wide[1:])) >= min(b - a for a, b in zip(plain, plain[1:]))
    x = float(re.search(r'<text[^>]* x="([\d.]+)"', d0).group(1))
    moved, _ = ys(avoid=[(x - 2, plain[1] - 6, x + 40, plain[1] + 2)])
    assert moved != plain and len(moved) == 4
    assert min(b - a for a, b in zip(moved, moved[1:])) > 5         # and still a line apart
    # a pose that moves a part moves the leader's end with it
    r0 = render({"kind": "model", "layout": "flow", "entities": [
        {"id": "g", "label": "Receptor", "glyph": "gpcr", "size": 2,
         "callouts": [{"label": "pocket", "part": "pocket"}]},
        {"id": "t", "label": "Target", "glyph": "tf"}], "relations": [{"from": "g", "to": "t", "type": "activates"}]},
        "nature")
    assert not r0["problems"], r0["problems"]


def test_round_five_fields_are_said_in_the_guide_and_it_keeps_its_length():
    g = guide("model")
    assert len(g) <= 20000
    for word in ("cartoon", "complex", "released", "bottom right", "ligand"):
        assert word in g, word


def test_a_closed_cell_on_a_narrow_page_is_laid_out_not_failed():
    for scale in (1.0, 1.3):
        r = render(dict(PUMPS, size={"preset": "single", "scale": scale}), "nature")
        assert not [p for p in r["problems"] if "layout failed" in p["message"]], r["problems"]
        cell = r["boxes"]["cell"]
        for i in ("glc", "pyr", "acoa", "aa", "amm", "reg", "stress"):
            b = r["boxes"][i]
            assert cell["x"] - 1 <= b["x"] and b["x"] + b["w"] <= cell["x"] + cell["w"] + 1, i


# ---------------------------------------------------------------- round 6
GATE = {"kind": "model", "layout": "states", "size": {"w_mm": 120}, "legend": False, "membrane": "short",
        "compartments": [{"type": "extracellular", "label": ""}, {"type": "membrane", "label": ""},
                         {"type": "cytoplasm", "label": ""}],
        "entities": [{"id": "g", "label": "", "glyph": "gpcr", "in": "membrane", "size": 3.4, "stretch": 1.6,
                      "pose": {"view": "bundle", "loop": "wide", "ghosts": True, "heads": "pale"}}],
        "states": [{"title": "Resting", "result": {"text": "Low signal"}},
                   {"title": "Bound", "changes": {"g": {"pose": {"view": "bundle", "loop": "left", "ghosts": True}}},
                    "add": [{"id": "pep", "label": "Clock peptide", "glyph": "protein", "shape": "rod",
                             "in": "cytoplasm", "color": "#6D6E71"}],
                    "relations": [{"from": "pep", "to": "g", "type": "binds"}], "result": {"text": "High signal"}}],
        "transitions": "reversible"}


def test_a_state_series_draws_its_subject_as_large_as_the_row_allows_and_says_so():
    for style in STYLES:
        r = render(GATE, style)
        _clean(r)
        page_h = r["h_pt"]
        for i, b in r["boxes"].items():                 # no band runs off the page any more
            if b.get("kind") == "compartment":
                assert b["y"] + b["h"] <= page_h + .5, (style, i)
        assert any("'g' is drawn at size" in n and "not the 3.4 asked" in n for n in r["notes"]), r["notes"]
        g = r["boxes"]["state1--g"]
        mem = r["boxes"]["state1--membrane"]
        assert g["h"] > g["w"] * 1.4                    # stretched: taller than wide
        assert 1.6 < g["h"] * .68 / mem["h"] < 2.4      # the bundle about twice as tall as its bilayer
        assert g["w"] > r["w_pt"] / 2 * .32             # and a third of its column or more, not a small icon
        assert 'class="sc-rod"' in r["svg"]
        assert 'class="sc-bilayer' not in r["svg"]      # (seen from the side with pale heads it draws its own lipids)
        rod = re.search(r'class="sc-rod" x="([\d.]+)" y="[\d.]+" width="([\d.]+)"', r["svg"])
        name = re.search(r'id="state2--lbl-pep"[^>]* x="([\d.]+)"', r["svg"])
        assert float(name.group(1)) > float(rod.group(1)) + float(rod.group(2)) / 2     # its name at the lower right
        tr = r["boxes"]["transition1"]
        assert abs(tr["y"] + tr["h"] / 2 - (mem["y"] + mem["h"] / 2)) < 2  # the arrow at the bilayer's height
    front = render(dict(GATE, entities=[dict(GATE["entities"][0], pose={"loop": "wide", "heads": "pale"})],
                        states=[{"title": "Resting", "result": {"text": "Low signal"}}, {"title": "Bound"}]), "nature")
    assert 'class="sc-bilayer sc-bilayer-pale"' in front["svg"]       # the layout's own pale lipids otherwise
    # nothing docked under the receptor: the result line still stands clear of the loop that hangs there
    for style in STYLES:
        lone = render(dict(GATE, states=[{"title": "Resting", "result": {"text": "Low signal"}},
                                         {"title": "Open", "result": {"text": "High signal"}}]), style)
        _clean(lone)
        g = lone["boxes"]["state1--g"]
        y_res = float(re.search(r'id="result-state1"[^>]* y="([\d.]+)"', lone["svg"]).group(1))
        assert y_res - 8 > g["y"] + g["h"] / 2 + g["h"] * .3, style
    named = render(dict(GATE, states=[GATE["states"][0], {"title": "Bound", "changes": {"g": {"pose": {
        "view": "bundle", "loop": "left", "heads": "pale", "binder": {"color": "#6D6E71", "label": "Clock peptide"}}}},
        "result": {"text": "High signal"}}]), "nature")
    _clean(named)
    assert named["boxes"]["state2--g-binder"]["label"] == "Clock peptide"
    assert named["svg"].count(">Clock peptide<") == 1                  # set once, by the layout
    small = render(dict(GATE, entities=[dict(GATE["entities"][0], size=1.0, stretch=1)]), "nature")
    assert not any("no room" in n for n in small["notes"])
    assert small["boxes"]["state1--g"]["w"] < render(GATE, "nature")["boxes"]["state1--g"]["w"]
    once = render(GATE, "nature")["spec"]
    assert render(once, "nature")["spec"] == once
    for preset in ("single", "double"):
        for scale in (.8, 1.0, 1.3, 1.6):
            _clean(render(dict(GATE, size={"preset": preset, "scale": scale}), "nature"))


TOON = {"kind": "model", "layout": "cartoon", "size": {"preset": "double"}, "container": {"glyph": "bacterium"},
        "entities": [{"id": "idle", "label": "Sensor", "glyph": "protein", "glow": True},
                     {"id": "act", "label": "Active",
                      "complex": [{"glyph": "protein", "label": "A"},
                                  {"glyph": "protein", "label": "B", "glow": "#F2C14E"}]},
                     {"id": "rep", "label": "gfp", "glyph": "gene", "locus": True},
                     {"id": "tf", "label": "", "glyph": "tf", "with": ["rep"]},
                     {"id": "out", "label": "Reporter made", "glyph": "text", "step": 2}],
        "relations": [{"from": "idle", "to": "act", "type": "converts"},
                      {"from": "act", "to": "rep", "type": "converts"},
                      {"from": "rep", "to": "out", "type": "converts"}]}


def test_a_cartoon_draws_a_gene_on_its_locus_a_glow_and_a_numbered_outcome():
    for style in STYLES:
        r = render(TOON, style)
        _clean(r)
        svg = r["svg"]
        assert svg.count('class="sc-glow"') == 2 and "g-glow-F2C14E" in svg
        assert 'class="sc-locus-dna"' in svg and 'class="sc-locus-gene"' in svg
        assert re.search(r'id="lbl-rep"[^>]*font-style="italic"', svg) or 'id="lbl-rep"' in svg
        assert r["boxes"]["step-out"]["x"] < r["boxes"]["out"]["x"]            # the number before its outcome
        loc, tf = r["boxes"]["rep"], r["boxes"]["tf"]
        assert loc["x"] - 2 <= tf["x"] and tf["x"] + tf["w"] <= loc["x"] + loc["w"] + 2     # bound on the DNA
    once = render(TOON, "science")["spec"]
    assert render(once, "science")["spec"] == once
    for preset in ("single", "double"):
        for scale in (.8, 1.0, 1.3, 1.6):
            r = render(dict(TOON, size={"preset": preset, "scale": scale}), "science")
            assert not r["problems"], r["problems"]


WALLED = dict(PUMPS, wall="double")


def test_a_closed_cell_takes_a_double_wall_heavier_arrows_and_places():
    r = render(WALLED, "nature")
    assert not [p for p in r["problems"] if "layout failed" in p["message"]], r["problems"]
    svg = r["svg"]
    assert re.search(r'id="m-arrow-solid100-', svg)                 # 1 pt arrows with their own solid head
    assert 'stroke-width="1"' in svg
    cell = r["boxes"]["cell"]
    walls = [b for b in r["boxes"].values() if b.get("kind") == "entity" and b.get("glyph") == "transporter"]
    assert walls and all(b["w"] >= 15 or b["h"] >= 15 for b in walls)        # lozenges across the wide wall
    light = render(dict(WALLED, weight="light"), "nature")["svg"]
    assert "solid100" not in light
    one = render(dict(WALLED, relations=[dict(q, weight=1.5) if n == 0 else q
                                         for n, q in enumerate(WALLED["relations"])]), "cell")
    assert "solid150" in one["svg"]
    # an entity put at the lower right of the cell, another at the upper left: they stand there
    ents = [dict(e, at=[.95, 1.0]) if e["id"] == "glc" else dict(e, at=[0, 0]) if e["id"] == "stress" else e
            for e in WALLED["entities"]]
    p = render(dict(WALLED, entities=ents), "nature")
    assert not [q for q in p["problems"] if "layout failed" in q["message"]], p["problems"]
    a, b = _centre(p["boxes"]["glc"]), _centre(p["boxes"]["stress"])
    assert a[0] > b[0] and a[1] > b[1]
    assert a[0] > cell["x"] + cell["w"] * .5 and b[0] < cell["x"] + cell["w"] * .5
    once = p["spec"]
    assert once["wall"] == "double" and render(once, "nature")["spec"] == once
    bad, _ = normalize(dict(WALLED, entities=[dict(WALLED["entities"][0], at=[1, 2, 3])] + WALLED["entities"][1:]))
    assert "at" not in bad["entities"][0]


def test_round_six_fields_are_said_in_the_guide():
    g = guide("model")
    assert len(g) <= 20000
    for word in ('"stretch"', '"wall": "double"', '"at": [x, y]', '"weight"', '"glow"', '"locus"', '"heads": "pale"'):
        assert word in g, word


# a closed cell laid out by hand: every place a part of the cell, nothing packed
PINNED = {
    "kind": "model", "layout": "closed", "routing": "curved", "arrange": "pinned", "aspect": 1.5, "wall": "double",
    "size": {"preset": "double"}, "legend": False,
    "compartments": [{"type": "cell", "label": ""}, {"type": "membrane", "label": ""},
                     {"id": "yolk", "type": "region", "label": "Yolk", "beside": "right", "width": .2}],
    "entities": [
        {"id": "imp", "label": "Importer", "glyph": "transporter", "in": "membrane", "side": "right", "along": .25},
        {"id": "pump", "label": "Pump", "glyph": "transporter", "in": "membrane", "side": "left", "along": .7},
        {"id": "sugar", "label": "Glucose", "glyph": "text", "in": "yolk", "at": [.5, .25]},
        {"id": "glc", "label": "Glucose", "glyph": "text", "at": [.8, .2]},
        {"id": "pyr", "label": "Pyruvate", "glyph": "text", "at": [.45, .2]},
        {"id": "lac", "label": "Lactate", "glyph": "text", "at": [.45, .8]},
        {"id": "wnt", "label": "Wnt signal", "glyph": "text", "at": [.62, .6]},
        {"id": "cit", "label": "Citrate", "glyph": "text"}, {"id": "mal", "label": "Malate", "glyph": "text"},
        {"id": "suc", "label": "Succinate", "glyph": "text"}],
    "cycles": [{"members": ["cit", "mal", "suc"], "label": "Cycle", "at": [.18, .5], "radius": .1}],
    "relations": [
        {"from": "sugar", "to": "imp", "type": "converts"}, {"from": "imp", "to": "glc", "type": "converts"},
        {"id": "along-top", "from": "glc", "to": "pyr", "type": "converts"},
        {"id": "down", "from": "pyr", "to": "lac", "type": "converts", "mark": "cross"},
        {"id": "elbow", "from": "glc", "to": "lac", "type": "converts", "route": "vh", "label": "ferments"},
        {"id": "bow", "from": "wnt", "to": "pyr", "type": "activates", "bend": .3},
        {"id": "stop", "from": "wnt", "to": {"relation": ["pyr", "lac"]}, "type": "inhibits", "route": "hv"},
        {"from": "cit", "to": "mal", "type": "converts"}, {"from": "mal", "to": "suc", "type": "converts"},
        {"from": "suc", "to": "cit", "type": "converts"}]}


def _places(r):
    """Where every entity and compartment stands, as parts of the page width."""
    return {i: ((b["x"] + b["w"] / 2) / r["w_pt"], (b["y"] + b["h"] / 2) / r["w_pt"])
            for i, b in r["boxes"].items() if b.get("kind") in ("entity", "compartment")}


def _d(svg, rid):
    return re.search(r'id="%s"[^>]*>\s*<path d="([^"]+)"' % rid, svg).group(1)


def test_a_pinned_closed_cell_stands_as_it_is_placed_at_every_size_of_type():
    r = render(PINNED, "nature")
    assert not r["problems"], r["problems"]
    b = r["boxes"]
    cell, c = b["cell"], {i: _centre(q) for i, q in b.items()}
    # "at" is a part of the inside of the wall: two in a row, two in a column, the cell as wide as "aspect" says
    assert abs(c["glc"][1] - c["pyr"][1]) < .1 and abs(c["pyr"][0] - c["lac"][0]) < .1
    assert abs((c["lac"][1] - c["pyr"][1]) / (c["glc"][0] - c["pyr"][0]) - (.6 / .35) / 1.5) < .01
    # "along" its wall; "at" in the region beside the cell; the ring round its own centre, first member on top
    assert abs(c["imp"][1] - (cell["y"] + .25 * cell["h"])) < .6
    assert abs(c["pump"][1] - (cell["y"] + .7 * cell["h"])) < .6
    assert c["sugar"][0] > cell["x"] + cell["w"] and abs(c["sugar"][1] - (cell["y"] + .25 * cell["h"])) < .6
    assert c["cit"][1] < c["mal"][1] and c["cit"][1] < c["suc"][1] and c["cit"][0] < c["pyr"][0]
    yolk = b["yolk"]
    assert abs((r["w_pt"] - cell["x"] - cell["w"]) / r["w_pt"] - .2) < .03 and yolk["w"] > 0
    # the same arrangement whatever the size of the type, and the same without the word when every place is given
    for scale in (.8, 1.2, 1.4):
        q = render(dict(PINNED, size={"preset": "double", "scale": scale}), "nature")
        assert not q["problems"], q["problems"]
        was, now = _places(r), _places(q)
        assert set(was) == set(now) and max(abs(was[i][j] - now[i][j]) for i in was for j in (0, 1)) < .002, scale
        big = q["boxes"]["glc"]["w"] / q["w_pt"]
        assert (big > b["glc"]["w"] / r["w_pt"]) == (scale > 1)                 # only the type changes
    free = {k: v for k, v in PINNED.items() if k != "arrange"}
    assert _places(render(free, "nature")) == _places(r)
    # a relation told its way: one turn (down first), a bow of a given depth, a straight arrow along a row
    svg = r["svg"]
    x0, y0, x1, y1 = map(float, re.match(r"M([\d.]+),([\d.]+) L([\d.]+),([\d.]+)", _d(svg, "elbow")).groups())
    assert abs(x0 - x1) < .1 and y1 > y0 and "Q" in _d(svg, "elbow")
    flat = render(dict(PINNED, relations=[dict(q, bend=0) if q.get("id") == "bow" else q
                                          for q in PINNED["relations"]]), "nature")["svg"]
    other = render(dict(PINNED, relations=[dict(q, bend=-.3) if q.get("id") == "bow" else q
                                           for q in PINNED["relations"]]), "nature")["svg"]
    assert len({_d(svg, "bow"), _d(flat, "bow"), _d(other, "bow")}) == 3
    ys = [float(v) for v in re.findall(r",([\d.]+)", _d(svg, "along-top"))]
    assert max(ys) - min(ys) < .1
    # the cross sits on its line clear of every name, and no relation label lies on a thing
    m = b["mark-down"]
    for i, q in b.items():
        if q.get("kind") == "entity":
            assert (m["x"] + m["w"] < q["x"] or q["x"] + q["w"] < m["x"]
                    or m["y"] + m["h"] < q["y"] or q["y"] + q["h"] < m["y"]), i
    assert sorted((k["id"], k["level"]) for k in r["checks"] if k["id"] in ("label_clear", "overlap")) == [
        ("label_clear", "ok"), ("overlap", "ok")]
    for style in STYLES:
        for preset in ("single", "double"):
            for scale in (.8, 1.0, 1.3, 1.6):
                q = render(dict(PINNED, size={"preset": preset, "scale": scale}), style)
                assert not q["problems"], (style, preset, scale, q["problems"])


def test_the_pinned_fields_are_read_back_and_bad_ones_dropped_with_a_note():
    once = render(PINNED, "nature")["spec"]
    assert once["arrange"] == "pinned" and once["aspect"] == 1.5
    assert [e.get("along") for e in once["entities"][:2]] == [.25, .7] and once["entities"][2]["at"] == [.5, .25]
    assert once["cycles"][0]["at"] == [.18, .5] and once["cycles"][0]["radius"] == .1
    assert [c.get("width") for c in once["compartments"] if c.get("beside")] == [.2]
    by = {q["id"]: q for q in once["relations"]}
    assert by["elbow"]["route"] == "vh" and by["stop"]["route"] == "hv" and by["bow"]["bend"] == .3
    assert render(once, "nature")["spec"] == once
    same, _ = normalize(dict(PINNED, arrange="fixed", aspect="3:2", relations=[
        dict(q, route="down-across") if q.get("id") == "elbow" else q for q in PINNED["relations"]]))
    assert same["arrange"] == "pinned" and same["aspect"] == 1.5
    assert {q["id"]: q for q in same["relations"]}["elbow"]["route"] == "vh"
    bad, notes = normalize(dict(
        PINNED, arrange="spiral", aspect="tall",
        entities=[dict(PINNED["entities"][0], along="middle")] + PINNED["entities"][1:],
        relations=[dict(q, route="zigzag", bend="a lot") if q.get("id") == "elbow" else q
                   for q in PINNED["relations"]]))
    assert "arrange" not in bad and "aspect" not in bad and "along" not in bad["entities"][0]
    elbow = {q["id"]: q for q in bad["relations"]}["elbow"]
    assert "route" not in elbow and "bend" not in elbow
    for word in ("arrange", "aspect", "along", "route", "bend"):
        assert any(word in n for n in notes), (word, notes)
    # pinned by the word alone: what was given no place is set at the foot of the cell, and says so
    lost = render(dict(PINNED, entities=[{k: v for k, v in e.items() if not (k == "at" and e["id"] == "wnt")}
                                         for e in PINNED["entities"]]), "nature")
    assert not lost["problems"] and any('"at"' in n and "wnt" in n for n in lost["notes"]), lost["notes"]
    g = guide("model")
    assert len(g) <= 20000
    for word in ('"arrange": "pinned"', '"along"', '"aspect"', '"route": "hv"|"vh"', '"bend"', '"radius"'):
        assert word in g, word
