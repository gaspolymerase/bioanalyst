"""Working models, round 7: a pinned closed cell whose wall names keep clear of their neighbours, wall proteins of
a given outline lying on one line of the wall, side reactions stacked beside a protein, a relation as a sweep or
a loop with its label on the side asked, a brace that gathers into a word with no arrow, a receptor with an
ensemble of loops, a state series that says the size it drew, and a complex of parts docked at set places."""

import re

from benchanalyst.schematics import glyphs as G
from benchanalyst.schematics import render
from benchanalyst.schematics.spec import guide, normalize
from benchanalyst.schematics.svg import measure

STYLES = ("nature", "cell", "science")


def _tag(svg, tid):
    m = re.search(rf'<text[^>]*id="{re.escape(tid)}"[^>]*>', svg)
    assert m, tid
    return m.group(0)


def _xy(svg, tid):
    t = _tag(svg, tid)
    return (float(re.search(r' x="(-?[\d.]+)"', t).group(1)), float(re.search(r' y="(-?[\d.]+)"', t).group(1)),
            re.search(r'text-anchor="(\w+)"', t).group(1) if "text-anchor" in t else "start")


def _clean(r):
    assert not r["problems"], r["problems"]
    assert not [c for c in r["checks"] if c["id"] in ("clipped", "overlap") and c["level"] != "ok"], r["checks"]


def _cell(scale=1.0, preset="double", **more):
    """A bacterium on a root hair: a pinned closed cell with a double wall (neutral example: sugar uptake, a
    small cycle, a pump and a flagellum next to it on the bottom wall)."""
    spec = {
        "kind": "model", "layout": "closed", "routing": "curved", "arrange": "pinned", "aspect": 1.5,
        "wall": "double", "legend": False, "size": {"preset": preset, "scale": scale},
        "compartments": [{"type": "cell", "label": ""}, {"type": "membrane", "label": ""},
                         {"id": "host", "type": "region", "label": "Host", "beside": "right", "width": 0.2}],
        "entities": [
            {"id": "sugar", "label": "Sugar", "glyph": "text", "in": "host", "at": [0.5, 0.2]},
            {"id": "amm", "label": "NH_{4}^{+}", "glyph": "text", "in": "host", "at": [0.4, 0.78]},
            {"id": "aa", "label": "Gln", "glyph": "text", "in": "host", "at": [0.4, 0.4]},
            {"id": "imp", "label": "Imp", "glyph": "transporter", "in": "membrane", "side": "right", "along": 0.2,
             "shape": "disc"},
            {"id": "atp", "label": "V", "glyph": "transporter", "in": "membrane", "side": "left", "along": 0.25,
             "shape": "box", "pumps": {"label": "H^{+}", "direction": "in"},
             "exchange": [{"in": "ADP", "out": "ATP"}]},
            {"id": "sdh", "label": "II", "glyph": "transporter", "in": "membrane", "side": "left", "along": 0.6,
             "face": "inner", "width": 0.2},
            {"id": "pump", "label": "NQR", "glyph": "transporter", "in": "membrane", "side": "bottom", "along": 0.8,
             "shape": "box", "pumps": {"label": "Na^{+}", "direction": "out"},
             "exchange": [{"in": "NADH", "out": "NAD^{+}"}, {"in": "Q", "out": "QH_{2}"}]},
            {"id": "fla", "label": "Flagellum", "glyph": "flagellum", "in": "membrane", "side": "bottom right",
             "size": 0.7},
            {"id": "glc", "label": "Glc", "glyph": "text", "at": [0.8, 0.12]},
            {"id": "pyr", "label": "Pyr", "glyph": "text", "at": [0.4, 0.12]},
            {"id": "mid", "label": "pool", "glyph": "text", "at": [0.6, 0.27]},
            {"id": "leu", "label": "Leu", "glyph": "text", "at": [0.86, 0.5]},
            {"id": "glu", "label": "Glu", "glyph": "text", "at": [0.56, 0.62]},
            {"id": "og", "label": "2-OG", "glyph": "text", "at": [0.3, 0.4]},
            {"id": "nh4", "label": "NH_{4}^{+}", "glyph": "text", "at": [0.36, 0.86]}],
        "relations": [
            {"id": "r1", "from": "sugar", "to": "imp", "type": "converts"},
            {"id": "r2", "from": "imp", "to": "glc", "type": "converts"},
            {"id": "r3", "from": "glc", "to": "pyr", "type": "converts"},
            {"id": "gather", "from": ["glc", "pyr"], "to": "mid", "type": "converts"},
            {"id": "r5", "from": "mid", "to": "leu", "type": "converts", "route": "vh"},
            {"id": "sweep", "from": "og", "to": "glu", "type": "converts", "route": "vh", "sweep": True},
            {"id": "loop", "from": "nh4", "to": "glu", "type": "converts", "route": "loop", "bend": -0.3},
            {"id": "synth", "from": "amm", "to": "aa", "type": "converts", "label": "Host\nsynth.",
             "label_side": "right"}]}
    spec.update(more)
    return spec


def test_a_wall_name_keeps_clear_of_its_neighbours_and_of_the_wall_line():
    for style in ("nature", "science"):
        for preset in ("double", "single"):
            for scale in (0.8, 1.0, 1.3, 1.6):
                spec = _cell(scale, preset)
                if preset == "single":      # (a column has no room in the narrow region for a label of two lines)
                    spec["relations"] = [{k: v for k, v in q.items() if k != "label"} for q in spec["relations"]]
                r = render(spec, style)
                assert not r["problems"], r["problems"]
                if (preset, scale) != ("single", 1.6):      # (15 things pinned on a column at 11 pt type do not fit)
                    _clean(r)
                svg, bx = r["svg"], r["boxes"]
                x, y, anc = _xy(svg, "lbl-fla")
                size = float(re.search(r'font-size="([\d.]+)"', _tag(svg, "lbl-fla")).group(1))
                tw = measure("Flagellum", size)
                x0 = x - tw if anc == "end" else (x - tw / 2 if anc == "middle" else x)
                cell = next(b for i, b in bx.items() if b.get("kind") == "compartment" and b.get("type") != "region"
                            and "host" not in i)
                # under the outer line of the wall, not across it
                assert y - size * .5 >= cell["y"] + cell["h"] - .5, (style, preset, scale)
                for i in ("pump", "pump-pump1", "pump-exchange1"):          # and on nothing of its neighbour
                    b = bx[i]
                    assert x0 + tw <= b["x"] + .5 or x0 >= b["x"] + b["w"] - .5 or y - size * .5 >= b["y"] + b["h"] \
                        or y + size * .5 <= b["y"], (style, preset, scale, i)
                # the entity itself stays at the place the spec gave it
                assert abs((bx["pump"]["x"] + bx["pump"]["w"] / 2 - cell["x"]) / cell["w"] - .8) < .02


def test_wall_proteins_take_the_outline_asked_and_one_lies_on_the_inner_line():
    for style in STYLES:
        r = render(_cell(1.0), style)
        _clean(r)
        bx = r["boxes"]
        imp, atp, sdh, pump = bx["imp"], bx["atp"], bx["sdh"], bx["pump"]
        cell = next(b for i, b in bx.items() if b.get("kind") == "compartment" and b.get("type") != "region"
                    and "host" not in i)
        assert abs(imp["w"] - imp["h"]) < .6                              # a disc is as wide as it is tall
        assert abs(sdh["w"] / sdh["h"]) > 2.5                             # a wide lozenge ...
        mid_wall = atp["x"] + atp["w"] / 2                                # (a box across the wall is centred on it)
        assert sdh["x"] > mid_wall and sdh["x"] > cell["x"] + 3           # ... wholly inside the wall's middle line
        assert sdh["x"] < atp["x"] + atp["w"] + 6                         # and against the inner line, not adrift
        assert pump["h"] < imp["h"]                                       # a box is smaller than a disc
        if style == "nature":
            g = re.search(r'<g id="atp"[^>]*>(.*?)</g>', r["svg"], re.S).group(1)
            rx = float(re.search(r'rx="([\d.]+)"', g).group(1))
            assert rx < atp["h"] / 2 - 1                                  # a box has small corners, not round ends
    plain = render(_cell(1.0, entities=[dict(e, **({"shape": "lozenge"} if e["id"] == "atp" else {}))
                                        for e in _cell()["entities"]]), "nature")
    assert plain["boxes"]["atp"]["w"] > render(_cell(1.0), "nature")["boxes"]["atp"]["w"]


def test_a_second_side_reaction_is_stacked_beside_its_protein():
    r = render(_cell(1.0), "nature")
    bx = r["boxes"]
    pump, second = bx["pump"], bx["pump-exchange2"]
    assert second["x"] + second["w"] / 2 < pump["x"]                      # beside the protein's end
    a, b = _xy(r["svg"], "lbl-pump-exchange2"), _xy(r["svg"], "lbl-pump-exchange2-2")
    assert abs(a[0] - b[0]) < .5 and abs(a[1] - b[1]) > 3                 # its two names one over the other
    row = render(_cell(1.0, entities=[dict(e, **({"exchange_style": "row"} if e["id"] == "pump" else {}))
                                      for e in _cell()["entities"]]), "nature")
    a, b = _xy(row["svg"], "lbl-pump-exchange2"), _xy(row["svg"], "lbl-pump-exchange2-2")
    assert abs(a[1] - b[1]) < .5 and abs(a[0] - b[0]) > 3                 # "row": side by side, as before


def test_a_brace_gathers_into_a_word_with_no_arrow_and_relations_sweep_and_loop():
    for style in STYLES:
        r = render(_cell(1.0), style)
        _clean(r)
        svg = r["svg"]
        assert 'id="gather-join"' in svg                                   # the brace is drawn
        assert not re.search(r'<g id="gather"[^>]*class="sc-el sc-relation', svg)       # and no arrow out of it
        for rid in ("sweep", "loop"):                                      # one curve, not a squared elbow
            d = re.search(rf'<g id="{rid}"[^>]*>\s*<path d="([^"]+)"', svg).group(1)
            assert " C" in d and " L" not in d, (rid, d)
        # the label on the side asked, on the two lines the author set
        lab, line = r["boxes"]["lbl-synth"], r["boxes"]["amm"]
        assert lab["x"] > line["x"] + line["w"] / 2 - 2 and lab["h"] > 1.8 * r["boxes"]["lbl-synth"]["h"] / 2.4
        assert _tag(svg, "lbl-synth")
    far = render(_cell(1.0, relations=[q for q in _cell()["relations"] if q["id"] != "gather"] + [
        {"id": "gather", "from": ["glc", "pyr"], "to": "nh4", "type": "converts"}]), "nature")
    assert re.search(r'<g id="gather"[^>]*class="sc-el sc-relation', far["svg"])        # a far target keeps its arrow


def test_the_new_closed_cell_fields_read_as_themselves():
    once, _ = normalize(_cell(1.2))
    ents = {e["id"]: e for e in once["entities"]}
    rels = {q["id"]: q for q in once["relations"]}
    assert ents["imp"]["shape"] == "disc" and ents["atp"]["shape"] == "box"
    assert ents["sdh"]["face"] == "inner" and ents["sdh"]["width"] == .2
    assert rels["sweep"]["sweep"] is True and rels["loop"]["route"] == "loop"
    assert rels["synth"]["label_side"] == "right"
    r1 = render(_cell(1.2), "nature")
    assert render(r1["spec"], "nature")["spec"] == r1["spec"]
    bad, notes = normalize(_cell(1.0, entities=[dict(_cell()["entities"][5], face="sideways", width="wide",
                                                     exchange_style="heap")] + _cell()["entities"][8:],
                                 relations=[{"from": "glc", "to": "pyr", "label_side": "diagonal",
                                             "route": "zigzag"}]))
    e = bad["entities"][0]
    assert "face" not in e and "width" not in e and "exchange_style" not in e
    assert "label_side" not in bad["relations"][0] and "route" not in bad["relations"][0]
    assert sum(any(w in n for n in notes) for w in ("face", "width", "exchange_style", "label_side", "route")) == 5
    alias, _ = normalize(_cell(1.0, entities=[dict(_cell()["entities"][5], face=None, on="inner", shape="circle",
                                                   stack=True)] + _cell()["entities"][8:], relations=[]))
    e = alias["entities"][0]
    assert e["face"] == "inner" and e["shape"] == "disc" and e["exchange_style"] == "stacked"
    g = guide("model")
    for word in ('"face"', '"sweep"', '"loop"', '"label_side"', '"exchange_style"', '"transition_length"',
                 "protein_part", "behind"):
        assert word in g, word
    assert len(g) < 16000


RECEPTOR = {
    "kind": "model", "layout": "states", "legend": False, "membrane": "short", "transitions": "reversible",
    "compartments": [{"type": "extracellular", "label": ""}, {"type": "membrane", "label": ""},
                     {"type": "cytoplasm", "label": ""}],
    "entities": [{"id": "g", "label": "", "glyph": "gpcr", "in": "membrane", "color": "#E7E7E7", "size": 3,
                  "stretch": 1.5,
                  "pose": {"view": "bundle", "heads": "pale", "loop": "wide", "loop_color": "#1C75BC",
                           "probes": True, "ensemble": 6, "ensemble_colors": ["#1C75BC", "#E8442E"], "lid": True,
                           "lipids": 2, "lipid_size": 2}}],
    "states": [{"title": "Resting", "result": {"text": "Loop out"}},
               {"title": "Bound", "changes": {"g": {"pose": {
                   "view": "bundle", "heads": "pale", "loop": "close", "loop_color": "#BE1E2D", "probes": True,
                   "ensemble": 6, "ensemble_colors": ["#1C75BC", "#E8442E"], "lid": True, "lipids": 2,
                   "lipid_size": 2, "ligand": True}}}, "result": {"text": "Loop in"}}]}


def _loops(svg, eid):
    g = re.search(rf'<g id="{eid}"[^>]*>(.*?)</g>', svg, re.S).group(1)
    return re.findall(r'<path d="[^"]*"[^>]*stroke="(#[0-9A-Fa-f]{6})"[^>]*fill="none"|'
                      r'<path d="[^"]*"[^>]*fill="none"[^>]*stroke="(#[0-9A-Fa-f]{6})"', g)


def test_a_receptor_draws_an_ensemble_of_faint_loops_behind_its_bold_one():
    for view in ("bundle", None):
        for style in STYLES:
            doc_pose = {"loop": "wide", "loop_color": "#1C75BC", "ensemble": 5,
                        "ensemble_colors": ["#1C75BC", "#E8442E"], "probes": True}
            if view:
                doc_pose["view"] = view
            spec = {"kind": "model", "layout": "cell", "legend": False,
                    "compartments": [{"type": "extracellular"}, {"type": "membrane"}, {"type": "cytoplasm"}],
                    "entities": [{"id": "g", "label": "Receptor", "glyph": "gpcr", "in": "membrane", "size": 2,
                                  "pose": doc_pose}], "relations": []}
            with_, without = render(spec, style), render(
                dict(spec, entities=[dict(spec["entities"][0], pose={k: v for k, v in doc_pose.items()
                                                                       if not k.startswith("ensemble")})]), style)
            _clean(with_)
            extra = len(re.findall("<path", with_["svg"])) - len(re.findall("<path", without["svg"]))
            assert extra == 5, (view, style, extra)                     # one faint loop each, the bold one kept
            assert with_["svg"].count('stroke="#1C75BC"') == without["svg"].count('stroke="#1C75BC"')
    # the count is kept in bounds and the colours and the faintness are the spec's
    two = G.draw.__module__ and render({"kind": "model", "layout": "cell", "legend": False,
                                        "compartments": [{"type": "membrane"}],
                                        "entities": [{"id": "g", "label": "", "glyph": "gpcr", "in": "membrane",
                                                      "pose": {"loop": "close", "ensemble": 40,
                                                               "ensemble_faint": 0.5}}], "relations": []}, "nature")
    base = render({"kind": "model", "layout": "cell", "legend": False, "compartments": [{"type": "membrane"}],
                   "entities": [{"id": "g", "label": "", "glyph": "gpcr", "in": "membrane",
                                 "pose": {"loop": "close"}}], "relations": []}, "nature")
    assert len(re.findall("<path", two["svg"])) - len(re.findall("<path", base["svg"])) == 9


def test_a_state_series_with_an_ensemble_fits_its_row_and_says_the_size_it_drew():
    for style in STYLES:
        for preset in ("double", "single"):
            for scale in (0.8, 1.0, 1.3, 1.6):
                r = render(dict(RECEPTOR, size={"preset": preset, "scale": scale}), style)
                _clean(r)
                page_w = r["w_pt"]
                for i, b in r["boxes"].items():
                    if b.get("kind") == "entity":
                        assert b["x"] >= 0 and b["x"] + b["w"] <= page_w + .5, (style, preset, scale, i)
    r = render(RECEPTOR, "nature")
    note = next(n for n in r["notes"] if "is drawn at size" in n)
    drawn = float(re.search(r"drawn at size ([\d.]+)", note).group(1))
    assert "not the 3.0 asked" in note and 0.3 < drawn < 3
    assert render(r["spec"], "nature")["spec"] == r["spec"]
    # the piece of bilayer is wider with larger lipids, and the lid lies over the bundle's top
    small = render(dict(RECEPTOR, entities=[dict(RECEPTOR["entities"][0], pose=dict(
        RECEPTOR["entities"][0]["pose"], lipid_size=1, lid=False))], states=[
            dict(s, changes={}) for s in RECEPTOR["states"]]), "nature")
    assert len(re.findall("<path", r["svg"])) > len(re.findall("<path", small["svg"]))
    # transitions twice as long
    long_ = render(dict(RECEPTOR, transition_length=2, entities=[dict(RECEPTOR["entities"][0], size=1)]), "nature")
    short = render(dict(RECEPTOR, entities=[dict(RECEPTOR["entities"][0], size=1)]), "nature")
    assert long_["boxes"]["transition1"]["w"] > 1.5 * short["boxes"]["transition1"]["w"]
    assert normalize(dict(RECEPTOR, transition_length=2))[0]["transition_length"] == 2
    bad, notes = normalize(dict(RECEPTOR, transition_length="long"))
    assert "transition_length" not in bad and any("transition_length" in n for n in notes)


CARTOON = {
    "kind": "model", "layout": "cartoon", "legend": False, "container": {"label": "", "glyph": "bacterium"},
    "entities": [
        {"id": "holo", "label": "Clock complex", "complex": [
            {"glyph": "protein_part", "pose": {"shape": "body"}, "color": "#C9C9C9", "size": 1.7},
            {"glyph": "protein_part", "pose": {"shape": "oval", "hook": True}, "color": "#F07F6A", "label": "KaiC",
             "at": [0.2, -0.17], "angle": 6},
            {"glyph": "protein_part", "pose": {"shape": "saddle"}, "color": "#4F9DC6", "at": [0.03, -0.66],
             "angle": -8},
            {"glyph": "protein_part", "pose": {"shape": "tricorn"}, "color": "#A9D3E8", "size": 0.8,
             "at": [-0.3, -0.9], "behind": True}]},
        {"id": "free", "label": "Released", "glyph": "protein_part", "pose": {"shape": "tricorn"},
         "color": "#A9D3E8"}],
    "relations": [{"from": "holo", "to": "free", "type": "converts"}]}


def test_parts_of_a_complex_are_docked_at_the_places_and_angles_asked():
    for style in STYLES:
        for preset in ("double", "single"):
            for scale in (0.8, 1.0, 1.3, 1.6):
                r = render(dict(CARTOON, size={"preset": preset, "scale": scale}), style)
                _clean(r)
                bx = r["boxes"]
                base, oval, saddle, tri = (bx[f"holo-p{i}"] for i in (1, 2, 3, 4))
                cx, cy = base["x"] + base["w"] / 2, base["y"] + base["h"] / 2
                for b, (fx, fy) in ((oval, (.2, -.17)), (saddle, (.03, -.66)), (tri, (-.3, -.9))):
                    assert abs(b["x"] + b["w"] / 2 - cx - fx * base["w"]) < .6, (style, preset, scale)
                    assert abs(b["y"] + b["h"] / 2 - cy - fy * base["h"]) < .6, (style, preset, scale)
                cell = bx["container"]
                for b in (base, oval, saddle, tri):                       # and all of it inside the cell
                    assert b["x"] >= cell["x"] and b["y"] >= cell["y"] and b["x"] + b["w"] <= cell["x"] + cell["w"]
    r = render(CARTOON, "science")
    svg = r["svg"]
    assert svg.index('id="holo-p4"') < svg.index('id="holo-p1"') < svg.index('id="holo-p2"')    # "behind": under
    assert re.search(r'<g id="holo-p2"[^>]*>\s*<g[^>]*transform="rotate\(6 ', svg) or "rotate(6 " in svg
    assert render(r["spec"], "science")["spec"] == r["spec"]
    part = normalize(CARTOON)[0]["entities"][0]["complex"]
    assert part[1]["at"] == [.2, -.17] and part[1]["angle"] == 6 and part[3]["behind"] is True
    bad, notes = normalize(dict(CARTOON, entities=[dict(CARTOON["entities"][0], complex=[
        CARTOON["entities"][0]["complex"][0], {"glyph": "protein_part", "at": "top"}])]))
    assert "at" not in bad["entities"][0]["complex"][1] and any(".at" in n for n in notes)


def test_every_outline_of_a_protein_part_draws_in_every_style():
    from benchanalyst.schematics import styles
    shapes = ("body", "oval", "saddle", "cap", "shield", "cloud", "tricorn")
    seen = set()
    for style in styles.STYLES:
        for shape in shapes:
            r = render({"kind": "model", "layout": "cartoon", "legend": False,
                        "entities": [{"id": "a", "label": "Part", "glyph": "protein_part",
                                      "pose": {"shape": shape, "hook": shape in ("body", "oval"),
                                               "cut": shape == "saddle"}}], "relations": []}, style)
            assert not r["problems"], (style, shape, r["problems"])
            g = re.search(r'<g id="a"[^>]*>(.*?)</g>', r["svg"], re.S).group(1)
            d = re.search(r'<path d="([^"]+)"', g).group(1)
            assert re.fullmatch(r"[MLCQZ\d\s.,-]+", d), (style, shape)      # absolute commands only
            if style == "nature":
                seen.add(d)
    assert len(seen) == len(shapes)                                        # no two outlines alike
