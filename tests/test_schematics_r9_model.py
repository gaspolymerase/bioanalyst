"""Working models, round 9: no arrow of a cartoon's row is a bare head or left out without a word, a branch above
the row has its name over its drawing, a ligand's name stands on free ground over a receptor drawn as a bundle, and
the headings of states stand on the panel letter's line."""

import copy
import math
import re

from benchanalyst.schematics import render
from benchanalyst.schematics import styles
from benchanalyst.schematics.layouts import model as M
from benchanalyst.schematics.spec import guide, normalize

STYLES = ("nature", "cell", "science")

BODY = {"glyph": "protein_part", "pose": {"shape": "body"}, "color": "#C9C9C9", "size": 1.7, "stretch": 1.25}
CORE = {"glyph": "protein_part", "pose": {"shape": "oval", "hook": True}, "color": "#F07F6A", "at": [0.2, -0.17]}
LID = {"glyph": "protein_part", "pose": {"shape": "saddle"}, "color": "#4F9DC6", "at": [0.03, -0.6]}

# a clock complex in a bacterium: it binds RNA, is cut, lets a factor go that sits on a gene's long locus
TOON = {
    "kind": "model", "layout": "cartoon", "legend": False, "shaded": True, "numbering": "circle",
    "container": {"label": "", "glyph": "bacterium"},
    "entities": [
        {"id": "rest", "label": "Clock complex", "complex": [BODY, dict(CORE, label="KaiC"), dict(LID, label="KaiB")]},
        {"id": "bound", "label": "RNA bound", "complex": [
            BODY, CORE, LID, {"glyph": "rna", "color": "#8A8A8A", "size": 0.7},
            {"glyph": "rna", "color": "#9A9A9A", "size": 0.32, "scatter": 3}]},
        {"id": "frag", "label": "RNA cut", "glyph": "rna", "size": 0.4, "count": 4, "step": 1, "branch": "up",
         "label_side": "right"},
        {"id": "cut", "label": "KaiB cut", "complex": [BODY, CORE, dict(LID, pose={"shape": "cap"})]},
        {"id": "sigma", "label": "Factor let go", "glyph": "protein_part", "pose": {"shape": "tricorn"},
         "color": "#A9D3E8", "size": 0.8, "branch": "up"},
        {"id": "pieces", "label": "", "released": True, "step": 3, "branch": "down", "complex": [
            {"glyph": "protein_part", "pose": {"shape": "shield"}, "color": "#4F9DC6", "label": "KaiB-C", "size": .7},
            {"glyph": "protein_part", "pose": {"shape": "cloud"}, "color": "#CFE3F1", "label": "KaiA"}]},
        {"id": "gene", "label": "per", "glyph": "gene", "locus": "long", "array": True},
        {"id": "on", "label": "", "glyph": "protein_part", "pose": {"shape": "tricorn"}, "color": "#A9D3E8",
         "size": 0.7, "with": ["gene"]},
        {"id": "expr", "label": "Gene expression, rhythm kept", "glyph": "text", "step": 2}],
    "relations": [
        {"id": "a1", "from": "rest", "to": "bound", "type": "converts"},
        {"id": "a2", "from": "bound", "to": "frag", "type": "converts"},
        {"id": "a3", "from": "bound", "to": "cut", "type": "converts"},
        {"id": "a4", "from": "cut", "to": "sigma", "type": "converts"},
        {"id": "a5", "from": "cut", "to": "pieces", "type": "converts", "hypothesis": True},
        {"id": "a6", "from": "sigma", "to": "gene", "type": "converts"},
        {"id": "a7", "from": "gene", "to": "expr", "type": "converts"}]}
ROW = ("a1", "a3")            # the arrows along the row's line
FORKS = ("a2", "a4", "a5")    # the arrows up and down to the branches


def _arrows(svg):
    """id -> length of each relation drawn as one straight arrow."""
    out = {}
    for m in re.finditer(r'<g id="(a\d)"[^>]*>\s*<path d="M([-\d.]+),([-\d.]+) L([-\d.]+),([-\d.]+)"', svg):
        x0, y0, x1, y1 = (float(v) for v in m.groups()[1:])
        out[m.group(1)] = math.hypot(x1 - x0, y1 - y0)
    return out


def test_no_arrow_of_a_cartoon_is_a_bare_head_or_left_out_without_a_word():
    for style in STYLES:
        st = styles.get(style) if hasattr(styles, "get") else None
        for size in ({"preset": "double"}, {"preset": "single"}, {"w_mm": 131}):
            for scale in (0.8, 1.0, 1.3, 1.6):
                r = render(dict(TOON, size=dict(size, scale=scale)), style)
                assert not r["problems"], (style, size, scale, r["problems"])
                got = _arrows(r["svg"])
                least = M._m9_arrow_min(type("C", (), {"st": st})) if st else 9.0
                for rid in ROW + FORKS:
                    said = any(f"'{TOON['relations'][int(rid[1]) - 1]['from']}'" in n and "arrow" in n
                               for n in r["notes"])
                    assert rid in got or said, (style, size, scale, rid, r["notes"])
                    if rid in got:        # (as long as the least, or the note says there was no room)
                        assert got[rid] >= least - 1.0 or said, (style, size, scale, rid, got[rid])
    # the full-size example that lost its arrow: every arrow is there, on one row, with nothing to say
    r = render(dict(TOON, size={"w_mm": 131, "scale": 0.85}), "science")
    assert set(ROW + FORKS) <= set(_arrows(r["svg"])) and not r["notes"], r["notes"]
    assert render(r["spec"], "science")["spec"] == r["spec"]


def test_a_wider_page_goes_to_the_arrows_too():
    narrow = _arrows(render(dict(TOON, size={"w_mm": 131, "scale": 0.85}), "science")["svg"])
    wide = _arrows(render(dict(TOON, size={"w_mm": 183, "scale": 0.85}), "science")["svg"])
    assert all(wide[i] >= narrow[i] - .5 for i in ROW), (narrow, wide)
    assert sum(wide[i] for i in ROW) > sum(narrow[i] for i in ROW) + 2, (narrow, wide)


def _cap_y(r, gid):
    m = re.search(rf'<text[^>]*id="cap-{gid}"[^>]*\sy="([-\d.]+)"', r["svg"]) \
        or re.search(rf'<text[^>]*\sy="([-\d.]+)"[^>]*id="cap-{gid}"', r["svg"])
    assert m, gid
    return float(m.group(1))


def test_a_branch_above_the_row_has_its_name_over_its_drawing():
    r = render(dict(TOON, size={"preset": "double"}), "science")
    box = r["boxes"]["sigma"]
    assert _cap_y(r, "sigma") < box["y"], (_cap_y(r, "sigma"), box)          # over the drawing
    assert r["boxes"]["sigma"]["y"] + box["h"] < r["boxes"]["pieces"]["y"]     # the branch stands over the product
    spec = copy.deepcopy(TOON)
    spec["entities"][4]["label_side"] = "below"
    r2 = render(dict(spec, size={"preset": "double"}), "science")
    assert _cap_y(r2, "sigma") > r2["boxes"]["sigma"]["y"] + r2["boxes"]["sigma"]["h"] - 1
    assert r2["spec"]["entities"][4]["label_side"] == "below"
    assert render(r2["spec"], "science")["spec"] == r2["spec"]
    spec["entities"][3]["name_side"] = "top"                # (an alias, on a group of the row)
    spec["entities"][0]["label_side"] = "inside"
    n, notes = normalize(spec)
    assert n["entities"][3]["label_side"] == "above" and "label_side" not in n["entities"][0]
    assert any("label_side" in x for x in notes), notes
    r3 = render(dict(spec, size={"preset": "double"}), "science")
    assert _cap_y(r3, "cut") < r3["boxes"]["cut"]["y"]


RECEPTOR = {
    "kind": "model", "layout": "states", "legend": False, "membrane": "short", "size": {"w_mm": 120},
    "compartments": [{"type": "extracellular", "label": ""}, {"type": "membrane", "label": ""},
                     {"type": "cytoplasm", "label": ""}],
    "entities": [{"id": "g", "label": "", "glyph": "gpcr", "in": "membrane", "color": "#E7E7E7", "size": 1.5,
                  "stretch": 1.5, "pose": {"loop": "wide", "view": "bundle", "heads": "pale", "ensemble": 7,
                                           "lid": True, "helix_width": 1.35}}],
    "states": [
        {"title": "Resting", "result": {"text": "Low signal", "color": "#1C75BC"}},
        {"title": "Primed", "result": {"text": "High signal", "color": "#BE1E2D"}, "changes": {"g": {"pose": {
            "loop": "close", "view": "bundle", "heads": "pale", "ensemble": 7, "lid": True, "helix_width": 1.35,
            "ligand": {"color": "#D9B44A", "label": "Wnt agonist"}}}}},
        {"title": "Bound", "result": {"text": "Low signal", "color": "#1C75BC"}, "changes": {"g": {"pose": {
            "loop": "left", "view": "bundle", "heads": "pale", "ensemble": 7, "lid": True, "helix_width": 1.35,
            "ligand": {"color": "#D9B44A"}, "binder": {"color": "#6D6E71", "label": "Nanobody or peptide"}}}}}],
    "transitions": "reversible"}


def test_a_ligands_name_stands_on_free_ground_over_a_bundle_left_of_its_lid():
    for style in STYLES:
        for preset in ("double", "single"):
            for scale in (0.8, 1.0, 1.3, 1.6):
                r = render(dict(RECEPTOR, size={"preset": preset, "scale": scale}), style)
                assert not r["problems"], (style, preset, scale, r["problems"])
                name, g = r["boxes"]["state2--g-ligand"], r["boxes"]["state2--g"]
                mid = g["x"] + g["w"] / 2
                assert name["x"] >= 0 and name["x"] + name["w"] <= mid, (style, preset, scale, name, g)   # left of
                assert name["y"] + name["h"] <= g["y"] + g["h"] * .2, (style, preset, scale, name, g)     # the lid
                assert name["y"] >= r["boxes"]["state2"]["y"], (style, preset, scale)       # under its heading
    r = render(RECEPTOR, "nature")
    assert render(r["spec"], "nature")["spec"] == r["spec"]
    # the ground is found among what the drawing carries: with no lid the name comes lower, and never over a rect
    n = {"x": 100.0, "y": 100.0, "k": 1.0, "e": RECEPTOR["entities"][0]}
    (cx, cy), l0, l1 = M._m9_ligand_spot(n, 40.0, 7.0)
    bare = dict(n, e=dict(n["e"], pose=dict(n["e"]["pose"], lid=False)))
    assert M._m9_ligand_spot(bare, 40.0, 7.0)[0][1] > cy
    assert l1[1] > l0[1] and math.dist(l0, l1) < 30           # a short leader, down to the ligand
    assert M._m9_ligand_spot(dict(n, e=dict(n["e"], pose={"loop": "wide"})), 40.0, 7.0) is None
    # "side": "right" still sets the name to the right
    spec = copy.deepcopy(RECEPTOR)
    spec["states"][1]["changes"]["g"]["pose"]["ligand"]["side"] = "right"
    r = render(spec, "nature")
    name, g = r["boxes"]["state2--g-ligand"], r["boxes"]["state2--g"]
    assert name["x"] > g["x"] + g["w"] / 2


def test_headings_of_states_stand_on_the_panel_letters_line():
    plain = render(RECEPTOR, "nature")
    lettered = render(dict(RECEPTOR, letter="c"), "nature")
    assert abs(lettered["h_pt"] - plain["h_pt"]) < .5, (lettered["h_pt"], plain["h_pt"])
    assert lettered["boxes"]["state1"]["y"] < lettered["boxes"]["panel-letter"]["h"]
    assert not [c for c in lettered["checks"] if c["id"] in ("clipped", "overlap") and c["level"] != "ok"]
    # the result's words come close under the drawing: a name that stands clear beside them does not send them down
    short = copy.deepcopy(RECEPTOR)
    short["states"][2]["changes"]["g"]["pose"]["binder"]["label"] = "Nb"

    def result_y(r):
        return float(re.search(r'<text[^>]*id="result-state1"[^>]*\sy="([-\d.]+)"', r["svg"]).group(1))
    r = render(short, "nature")
    name = r["boxes"]["state3--g-binder"]
    assert result_y(r) < result_y(plain) - 3, (result_y(r), result_y(plain))
    assert result_y(r) < name["y"] + name["h"] + 14 and r["h_pt"] >= name["y"] + name["h"]


def test_the_guide_says_the_round_nine_things_and_stays_short():
    g = guide("model")
    assert '"above"' in g and "shorter than" in g and "left of the lid" in g
    assert len(g) < 20000, len(g)
