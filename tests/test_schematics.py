"""Schematics (docs/SCHEMATICS.md): the spec a model writes and its repair, every template drawn in every style, the
editable SVG (ids, layers, the spec carried inside it), hand moves kept across restyles, the journal checks, imported
icons made safe, the store's undo, drafting with a model that needs a second try, and the web endpoints."""

import io
import json
import math
import re
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from benchanalyst.agent import AgentConfig
from benchanalyst.schematics import assets as A
from benchanalyst.schematics import draft as D
from benchanalyst.schematics import example as X
from benchanalyst.schematics import glyphs as G
from benchanalyst.schematics import render, store
from benchanalyst.schematics import spec as P
from benchanalyst.schematics import styles as S
from benchanalyst.schematics import templates as T
from benchanalyst.schematics.svg import spec_from_svg


# ------------------------------------------------------------------ the spec
def test_normalize_repairs_what_models_write():
    raw = """<think>let me plan</think>
```json
{"type": "pathway", "title": "IL-6", "style": "BioRender-like",
 "nodes": [{"id": "il6", "name": "IL-6", "type": "ligand", "location": "outside"},
           {"id": "r", "name": "gp130", "type": "receptor", "location": "plasma membrane"},
           {"id": "g", "name": "Socs3", "type": "gene", "location": "nucleus"},],
 "edges": [{"source": "il6", "target": "r", "type": "binding"},
           {"source": "r", "target": "g", "type": "induces"}],
}
```"""
    spec, notes = P.normalize(P.parse_json(raw))
    assert spec["kind"] == "model"
    assert spec["style"] == "soft3d"
    assert {e["id"] for e in spec["entities"]} == {"il6", "r", "g"}
    rels = {(r["from"], r["to"]): r["type"] for r in spec["relations"]}
    assert rels[("il6", "r")] == "binds"
    assert ("r", "g") in rels
    assert P.validate(spec) == []
    assert notes                                 # it says what it changed


def test_unknown_glyph_goes_to_the_nearest_and_says_so():
    spec, notes = P.normalize({"kind": "model", "entities": [{"label": "ERK", "glyph": "kinse"}]})
    assert spec["entities"][0]["glyph"] == "kinase"
    assert any("kinse" in n for n in notes)


EMPTY_MODEL = {"kind": "model", "title": "Nothing yet", "entities": []}


def test_validate_names_the_path_and_the_fix():
    spec, _ = P.normalize(EMPTY_MODEL)
    probs = P.validate(spec)
    assert probs and all({"path", "message", "fix"} <= set(p) for p in probs)
    assert probs[0]["path"] == "entities" and '"entities"' in probs[0]["fix"]


def test_relations_to_nothing_are_left_out_with_a_note():
    spec, notes = P.normalize({"kind": "model", "entities": [{"id": "a", "label": "A"}],
                               "relations": [{"from": "a", "to": "zz", "type": "activates"}]})
    assert spec["relations"] == [] and any("zz" in n for n in notes)


def test_guide_is_short_and_lists_the_vocabulary():
    g = P.guide()
    assert len(g) < 66000                        # all six kinds: about 16,000 tokens (a draft is given one kind)
    for kind in P.KINDS:                         # what a draft is given once the kind is known: about 2,500 tokens
        assert len(P.guide(kind)) < 20000        # about 5,000 tokens, so a small local model keeps room to answer
    for word in ("experiment", "sequence", "model", "concept", "activates", "promoter"):
        assert word in g


def test_lab_style_keys_survive_normalize():
    spec, _ = P.normalize({"kind": "model", "style": "lab-our-look", "entities": [{"label": "A"}]})
    assert spec["style"] == "lab-our-look"


# ------------------------------------------------------------------ drawing
@pytest.mark.parametrize("tid", [t["id"] for t in T.public()])
def test_every_template_draws_cleanly(tid):
    r = render(T.get(tid)["spec"])
    assert r["problems"] == []
    assert r["svg"].startswith("<?xml") or r["svg"].startswith("<svg")
    assert r["w_mm"] > 0
    assert r["h_mm"] <= 247                      # a figure fits under a journal's 247 mm


@pytest.mark.parametrize("style", list(S.STYLES))
def test_every_style_draws_every_kind(style):
    for kind, ex in P.EXAMPLES.items():
        r = render(ex, style)
        assert r["problems"] == [], (kind, r["problems"])
        assert r["style"] == style


def test_svg_is_editable_and_carries_its_spec():
    spec = T.get("model-il6")["spec"]
    r = render(spec)
    svg = r["svg"]
    assert 'inkscape:groupmode="layer"' in svg
    assert "<text" in svg                          # real text, not outlines
    ids = set(re.findall(r'<g id="([^"]+)" class="sc-el', svg))
    assert {e["id"] for e in r["spec"]["entities"]} <= ids
    back = spec_from_svg(svg)
    assert back["entities"] == r["spec"]["entities"]
    assert back["relations"] == r["spec"]["relations"]


def test_hand_moves_and_labels_survive_a_restyle():
    spec = dict(T.get("model-il6")["spec"])
    first = render(spec)["spec"]
    eid = first["entities"][0]["id"]
    first["overrides"] = {eid: {"dx": 12, "dy": -4, "label": "Interleukin-6"}}
    a = render(first, "conjecture")
    b = render(first, "dark")
    for r in (a, b):
        assert "Interleukin-6" in r["svg"]
        assert r["spec"]["overrides"][eid]["dx"] == 12


def test_overrides_a_layout_does_not_read_still_move_the_element():
    spec = render(T.get("seq-aav")["spec"])["spec"]
    target = next(iter(render(spec)["boxes"]))
    spec["overrides"] = {target: {"dx": 30}}
    assert render(spec)["boxes"][target]["x"] != render({**spec, "overrides": {}})["boxes"][target]["x"]


def test_a_broken_spec_is_a_problem_not_a_crash():
    r = render(EMPTY_MODEL)
    assert r["svg"]
    assert r["problems"]


def test_glyph_library_covers_the_kinds_and_sbol():
    names = set(G.GLYPHS)
    assert len(names) >= 100
    for n in ("promoter", "cds", "rbs", "terminator", "operator", "origin", "receptor", "mouse", "well_plate", "dna"):
        assert n in names
    assert G.nearest("transcription factor") == "tf"


# ------------------------------------------------------------------ journal checks
def test_checks_pass_on_a_template_and_catch_small_text():
    ok = render(T.get("model-il6")["spec"])
    assert all(c["level"] != "fail" for c in ok["checks"])
    small = render(T.get("model-il6")["spec"], {"base": "conjecture", "font_size": 3.5})
    assert any(c["level"] == "fail" and "pt" in c["text"] for c in small["checks"])


def test_colour_blind_check_flags_red_against_green():
    spec, _ = P.normalize({"kind": "model", "entities": [{"label": "A", "color": "#D62728"},
                                                          {"label": "B", "color": "#2CA02C"}]})
    r = render(spec)
    assert any("deuteranop" in c["text"].lower() and c["level"] != "ok" for c in r["checks"])


# ------------------------------------------------------------------ the example image (engine A) and vision (held)
def _figure_png(bg=(14, 18, 24), colours=((90, 140, 220), (240, 160, 60), (200, 80, 80))):
    from PIL import Image
    a = np.zeros((300, 480, 3), np.uint8)
    a[:] = bg
    for i, c in enumerate(colours):
        a[100:180, 40 + i * 140:140 + i * 140] = c
    b = io.BytesIO()
    Image.fromarray(a).save(b, "PNG")
    return b.getvalue()


def test_example_card_reads_a_dark_figure_and_holds_vision():
    card = X.analyze(_figure_png())
    assert card["style"]["base"] == "dark"
    assert card["vision"]["status"] == "held"
    st = X.style_from_card(card, "Our dark")
    assert st["key"] == "lab-our-dark"
    bg = st["bg"]
    for hexv in st["palette"].values():          # every role colour stands off the page
        assert S.contrast(hexv, bg) >= 1.7
    render(T.get("model-il6")["spec"], st)       # a measured style draws


# ------------------------------------------------------------------ imported icons
EVIL = """<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 10 10">
<script>alert(1)</script><circle cx="5" cy="5" r="4" onclick="steal()" fill="red"/>
<image xlink:href="https://evil.example/x.png"/><foreignObject><div>x</div></foreignObject></svg>"""


def test_imports_are_sanitized_and_credited(tmp_path):
    clean, _viewbox = A.sanitize(EVIL)
    for bad in ("<script", "onclick", "evil.example", "foreignObject"):
        assert bad not in clean
    assert "<circle" in clean
    A.import_svg(tmp_path, EVIL, "My cell", "My cell", "CC-BY-4.0", author="A. Person", url="https://example.org")
    names = [e["name"] for e in A.entries(tmp_path)]
    assert names == ["x_my_cell"]
    spec, _ = P.normalize({"kind": "model", "entities": [{"label": "Cell", "glyph": "x_my_cell"}]})
    assert any("A. Person" in a for a in A.attributions(spec, tmp_path))


def test_import_refuses_an_unknown_licence(tmp_path):
    with pytest.raises(ValueError):
        A.import_svg(tmp_path, EVIL, "x", "x", "all rights reserved")


# ------------------------------------------------------------------ the store
def test_store_saves_and_undoes(tmp_path):
    slug = store.create(tmp_path, T.get("exp-invivo")["spec"])
    s = store.get(tmp_path, slug)["spec"]
    store.save(tmp_path, slug, {**s, "title": "Changed"})
    assert store.get(tmp_path, slug)["spec"]["title"] == "Changed"
    store.undo(tmp_path, slug)
    assert store.get(tmp_path, slug)["spec"]["title"] == s["title"]
    assert [x["slug"] for x in store.list_all(tmp_path)] == [slug]
    store.delete(tmp_path, slug)
    assert store.list_all(tmp_path) == []


# ------------------------------------------------------------------ drafting with any model
class FakeModel:
    """Replies in turn; records what it was sent."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.sent = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.sent.append(kw["messages"])
        text = self.replies.pop(0)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])


BAD = '{"kind": "model", "entities": []}'
GOOD = ('Sure! {"kind": "model", "entities": [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}], '
        '"relations": [{"from": "a", "to": "b", "type": "activates"}]}')


def test_draft_retries_with_the_problems_listed():
    m = FakeModel([BAD, GOOD])
    out = D.draft(m, "any", "A activates B")
    assert out["problems"] == [] and out["attempts"] == 2
    assert "problems" in m.sent[1][-1]["content"]
    assert m.sent[0][0]["role"] == "system"


def test_draft_keeps_the_best_try_when_none_is_clean():
    m = FakeModel([BAD, "not json at all"])
    out = D.draft(m, "any", "A activates B")
    assert out["spec"]["kind"] == "model" and out["problems"] and out["attempts"] == 1


# ------------------------------------------------------------------ web
@pytest.fixture
def web(tmp_path):
    from benchanalyst.web import create_app
    holder = {"client": None}
    app = create_app(tmp_path / "home", AgentConfig(), client_factory=lambda: holder["client"])
    return TestClient(app), holder


def test_web_flow(web):
    c, _ = web
    sysr = c.get("/api/schematics/system").json()
    assert len(sysr["glyphs"]) >= 100 and sysr["vision"] is False
    assert c.get("/api/schematics/template-spec/model-il6").json()["spec"]["kind"] == "model"
    assert c.get("/api/schematics/template-spec/nope").status_code == 404
    slug = c.post("/api/schematics", json={"template": "model-il6"}).json()["slug"]
    rec = c.get(f"/api/schematics/{slug}").json()
    c.put(f"/api/schematics/{slug}", json={"spec": {**rec["spec"], "style": "dark"}})
    assert c.get(f"/api/schematics/{slug}").json()["spec"]["style"] == "dark"
    c.post(f"/api/schematics/{slug}/undo")
    assert c.get(f"/api/schematics/{slug}").json()["spec"]["style"] != "dark"
    ex = c.get(f"/api/schematics/{slug}/export.svg")
    assert ex.status_code == 200 and "attachment" in ex.headers["content-disposition"]
    back = c.post("/api/schematics/open-svg", json={"svg": ex.text})
    assert back.status_code == 200 and back.json()["spec"]["entities"] == rec["spec"]["entities"]
    assert c.post("/api/schematics/open-svg", json={"svg": "<svg/>"}).status_code == 400
    r = c.post("/api/schematics/render", json={"spec": rec["spec"]}).json()
    assert r["svg"] and "checks" in r
    assert c.get("/api/schematics/glyph/kinase.svg").status_code == 200


def test_web_example_lab_style_and_held_vision(web):
    c, _ = web
    card = c.post("/api/schematics/example", content=_figure_png(), headers={"content-type": "image/png"}).json()
    assert card["vision"]["status"] == "held"
    v = c.post("/api/schematics/example/vision", content=_figure_png(), headers={"content-type": "image/png"})
    assert v.status_code == 409
    st = c.post("/api/schematics/styles", json={"card": card, "name": "Ours"}).json()
    assert st["key"].startswith("lab-")
    spec = {**T.get("model-il6")["spec"], "style": st["key"]}
    r = c.post("/api/schematics/render", json={"spec": spec}).json()
    assert r["spec"]["style"] == st["key"] and not r["problems"]
    slug = c.post("/api/schematics", json={"spec": spec}).json()["slug"]
    svg = c.get(f"/api/schematics/{slug}/export.svg").text
    assert isinstance(spec_from_svg(svg)["style"], dict)    # the lab style travels inside the file


def test_web_draft_uses_the_model_and_says_when_there_is_none(web, monkeypatch):
    c, holder = web
    holder["client"] = FakeModel([GOOD])
    r = c.post("/api/schematics/draft", json={"description": "A activates B"}).json()
    assert r["spec"]["relations"][0]["type"] == "activates"
    holder["client"] = None
    from benchanalyst import web_schematics
    r = c.post("/api/schematics/draft", json={"description": "x"})
    assert r.status_code in (409, 502, 503)


def test_web_vision_reads_an_example_once_switched_on(web, monkeypatch):
    c, holder = web
    monkeypatch.setenv("BIOANALYST_SCHEMATIC_VISION", "1")
    holder["client"] = m = FakeModel([GOOD])
    r = c.post("/api/schematics/example/vision", content=_figure_png(), headers={"content-type": "image/png"}).json()
    assert [e["id"] for e in r["spec"]["entities"]] == ["a", "b"] and r["problems"] == []
    parts = m.sent[0][1]["content"]
    assert any(p.get("type") == "image_url" and p["image_url"]["url"].startswith("data:image/") for p in parts)


# ------------------------------------------------------------------ found by drawing new examples
def test_a_long_hyphenated_name_wraps_instead_of_running_off():
    from benchanalyst.schematics.svg import measure, wrap
    lines = wrap("pLV-EF1a-mScarlet-P2A-H2B-GFP", 90, 7, True)
    assert len(lines) > 1 and "".join(lines) == "pLV-EF1a-mScarlet-P2A-H2B-GFP"
    assert all(measure(t, 7, True) <= 90 for t in lines)


def test_feedback_in_a_flow_loops_around_the_row():
    spec = {"kind": "model", "layout": "flow", "entities": [
        {"id": "a", "label": "CLOCK", "glyph": "tf"}, {"id": "b", "label": "Per", "glyph": "dna"},
        {"id": "c", "label": "PER-CRY", "glyph": "protein_complex"}],
        "relations": [{"from": "a", "to": "b", "type": "expresses"}, {"from": "b", "to": "c", "type": "converts"},
                      {"from": "c", "to": "a", "type": "inhibits"}]}
    r = render(spec)
    back = re.search(r'<g id="([^"]+)" class="sc-el sc-relation"[^>]*data-from="c"[^>]*>\s*<path d="([^"]+)"', r["svg"])
    assert back, "the feedback relation is drawn"
    ys = [float(y) for y in re.findall(r"[ML][\d.]+,([\d.]+)", back.group(2))]
    assert max(ys) - ys[0] > 10                      # it leaves the row, not straight back through b
    assert " C" not in back.group(2)                 # at right angles, as the journals draw it


def test_arrows_stop_at_labels():
    from benchanalyst.schematics.layouts.common import ends_clear_of_labels, seg_rect
    p0, p1 = (0, 100), (0, 0)
    label = (-20, 10, 20, 20)                        # the target's label, under its glyph
    q0, q1 = ends_clear_of_labels(p0, p1, None, label)
    assert q1[1] > 20 and seg_rect(q0, q1, label) is None


# ------------------------------------------------------------------ the design study's rules
def _rel_paths(svg):
    return re.findall(r'class="sc-el sc-relation"[^>]*>\s*<path d="([^"]+)"', svg)


def test_models_route_at_right_angles_unless_asked_for_curves():
    spec = T.get("model-mtor")["spec"]
    paths = _rel_paths(render(spec)["svg"])
    assert paths and not any(" C" in d for d in paths)
    for d in paths:                                  # every run is horizontal or vertical (corners rounded by a few pt)
        pts = [tuple(map(float, m)) for m in re.findall(r"[ML]([\d.]+),([\d.]+)", d)]
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            assert min(abs(x1 - x0), abs(y1 - y0)) < 8.5 or math.dist((x0, y0), (x1, y1)) < 9
    curved = render(dict(spec, routing="curved"))["svg"]
    assert any(" C" in d or " Q" in d for d in _rel_paths(curved))


def test_ortho_route_goes_round_what_is_in_the_way():
    from benchanalyst.schematics.layouts.common import _poly_cost, ortho_route
    a, b = {"x": 0, "y": 0, "w": 20, "h": 20}, {"x": 100, "y": 100, "w": 20, "h": 20}
    block = (40, -20, 60, 120)                       # a wall between them, open nowhere: crossing is unavoidable
    pts = ortho_route(a, b)
    assert all(abs(p[0] - q[0]) < 1e-6 or abs(p[1] - q[1]) < 1e-6 for p, q in zip(pts, pts[1:]))
    side = (-15, 40, 15, 60)                          # something right under a: the route leaves sideways instead
    pts = ortho_route(a, b, [side])
    assert _poly_cost(pts, [side]) == 0
    assert _poly_cost(ortho_route(a, b, [block]), [block]) > 0


def test_a_dna_entity_that_is_expressed_is_drawn_as_a_gene():
    r = render(P.EXAMPLES["model"])
    assert 'data-glyph="gene"' in r["svg"]


def test_construct_labels_are_centred_in_their_boxes():
    spec = {"kind": "sequence", "tracks": [{"type": "construct", "parts": [
        {"type": "promoter", "label": "CAG"}, {"type": "cds", "label": "mScarlet"}, {"type": "terminator"}]}]}
    r = render(spec)
    box = r["boxes"]["track1-cds"] if "track1-cds" in r["boxes"] else next(
        v for v in r["boxes"].values() if v.get("glyph") == "cds")
    lbl = re.search(r'<text class="sc-label" id="lbl-[^"]*cds[^"]*" x="([\d.]+)" y="([\d.]+)"', r["svg"])
    assert lbl
    x, y = float(lbl.group(1)), float(lbl.group(2))
    from benchanalyst.schematics.glyphs import BASE, BOX, cds_head
    body_mid = box["x"] + (box["w"] - cds_head(box["w"], box["h"])) / 2
    assert abs(x - body_mid) < 1                      # centred on the body, not on the body plus its head
    size = S.get(None).font_size
    mid = box["y"] + box["h"] * BASE / 100
    assert abs((y - size * .35) - mid) < .6           # and on the DNA line, which runs through the box's middle
    assert abs(mid - (box["y"] + box["h"] * (BOX[0] + BOX[1]) / 200)) < .01
    assert "<radialGradient" not in r["svg"] and "<linearGradient" not in r["svg"]    # maps are flat


def test_fusion_track_abuts_boxes_as_wide_as_their_names():
    spec = {"kind": "sequence", "tracks": [{"type": "expression construct", "parts": [
        "His6", "TEV", {"label": "Cas9", "kind": "protein"}, "mCherry"]}]}
    clean, _ = P.normalize(spec)
    t = clean["tracks"][0]
    assert t["type"] == "fusion"
    assert [p["kind"] for p in t["parts"]] == ["tag", "site", "protein", "fp"]
    r = render(spec)
    rects = [(float(a), float(b)) for a, b in re.findall(
        r'class="sc-el sc-part"[^>]*><rect x="([\d.]+)" y="[\d.]+" width="([\d.]+)"', r["svg"])]
    assert len(rects) == 4
    for (x0, w0), (x1, _) in zip(rects, rects[1:]):
        assert abs(x0 + w0 - x1) < .05               # no gaps between the boxes


def test_gene_track_numbers_exons_and_draws_lox_sites_and_regions():
    spec = {"kind": "sequence", "tracks": [{"type": "gene", "label": "Lgr5", "length": 9000, "numbered": True,
        "exons": [[0, 400, "utr"], [400, 900], {"start": 2500, "end": 2800, "style": "deleted"}, [7200, 9000]],
        "sites": [{"at": 1600, "kind": "loxP"}, {"at": 3600, "kind": "lox"}, {"at": 650, "label": "R212*",
                   "kind": "mutation"}],
        "regions": [{"start": 1600, "end": 3600, "label": "floxed"}]}]}
    clean, _ = P.normalize(spec)
    t = clean["tracks"][0]
    assert [s_["kind"] for s_ in t["sites"]][:2] == ["loxp", "loxp"]
    assert t["exons"][2]["style"] == "deleted" and t["regions"][0]["label"] == "floxed"
    r = render(spec)
    assert r["problems"] == []
    assert r["svg"].count('data-type="loxp"') == 2
    assert 'class="sc-el sc-region"' in r["svg"] and ">floxed<" in r["svg"]
    assert re.search(r'stroke-dasharray', re.search(r'id="lgr5-exon3".*?</g>', r["svg"], re.DOTALL).group(0))
    assert ">2<" in r["svg"] and ">3<" in r["svg"]  # coding exons numbered in their boxes


def test_concept_from_titles_alone_is_a_chain_with_cards():
    spec, _notes = P.normalize({"type": "graphical abstract", "stages": [
        {"title": "Model", "glyph": "mouse"}, {"title": "Treatment", "glyph": "drug"},
        {"title": "Finding", "glyph": "stem_cell", "caption": "Cells re-enter the cycle"}],
        "conclusion": "It works"})
    assert spec["kind"] == "concept" and P.validate(spec) == []
    assert [(l_["from"], l_["to"]) for l_ in spec["links"]] == [("model", "treatment"), ("treatment", "finding")]
    r = render(spec)
    assert r["svg"].count('class="sc-el sc-stage"') == 3
    assert 'id="conclusion"' in r["svg"]
    assert not any(" C" in d for d in re.findall(r'class="sc-el sc-relation"[^>]*>\s*<path d="([^"]+)"', r["svg"]))


def test_concept_links_by_title_and_phases_frame_their_stages():
    spec = T.get("concept-study")["spec"]
    clean, _ = P.normalize(spec)
    assert len(clean["links"]) == 5 and len(clean["phases"]) == 2
    r = render(spec)
    assert r["problems"] == [] and r["svg"].count('class="sc-el sc-phase"') == 2
    disc = r["boxes"][clean["phases"][0]["id"]]
    for sid in clean["phases"][0]["stages"]:
        b = r["boxes"][sid]
        assert disc["x"] <= b["x"] and b["x"] + b["w"] <= disc["x"] + disc["w"]
    tpl = {"kind": "concept", "stages": ["A", "B"], "links": [{"from": "A", "to": "Z"}]}
    clean, notes = P.normalize(tpl)
    assert clean["links"] == [] and any("not a stage" in n for n in notes)


def test_covers_are_gone():
    assert "cover" not in P.KINDS and not any(k.startswith("cover") for k in P.SIZES)
    assert not any(t["kind"] == "cover" for t in T.TEMPLATES)
    spec, _ = P.normalize({"kind": "cover", "hero": {"glyph": "cell"}})
    assert spec["kind"] in P.KINDS


# ------------------------------------------------------------------ graphical abstracts (Cell's first-page model)
def _ga(**kw):
    base = {"kind": "graphical abstract", "panels": [
        {"title": "Control", "items": [{"glyph": "mouse", "label": "Mice"}, {"glyph": "clock", "label": "Rhythm"}]},
        {"title": "Treated", "items": [{"glyph": "clock", "label": "Rhythm", "mark": "decreased"}]}]}
    base.update(kw)
    return base


def test_a_graphical_abstract_is_its_own_kind_on_a_square_page():
    spec, notes = P.normalize(_ga())
    assert spec["kind"] == "abstract" and spec["size"]["preset"] == "abstract"
    assert spec["arrangement"] == "compare"                  # two panels: side by side
    assert spec["panels"][1]["items"][0]["mark"] == "down"   # "decreased" is a mark
    r = render(spec)
    assert r["problems"] == [] and abs(r["w_mm"] - r["h_mm"]) < 0.5
    assert {c["id"]: c["level"] for c in r["checks"]}["square"] == "ok"
    assert {c["id"]: c["level"] for c in r["checks"]}["text_size"] == "ok"   # abstract-size type is not "too big"
    assert P.normalize({"panels": [{"title": "A"}]})[0]["kind"] == "abstract"


def test_the_arrangement_is_chosen_from_the_content():
    chain3 = [{"title": t, "items": ["mouse", "cell"]} for t in ("A", "B", "C")]
    assert P.normalize({"kind": "abstract", "panels": chain3})[0]["arrangement"] == "bands"
    tl = {"kind": "abstract", "panels": chain3, "timeline": {"start": "d0"}}
    assert P.normalize(tl)[0]["arrangement"] == "timeline"
    z = {"kind": "abstract", "panels": chain3, "zoom": {"from": "A", "to": "B"}}
    assert P.normalize(z)[0]["arrangement"] == "zoom"
    assert P.normalize({"kind": "abstract", "panels": chain3[:1] * 1 + [{"title": "X", "items": ["cell"]}] * 2})[0][
        "arrangement"] == "flow"
    sbs = {"kind": "abstract", "arrangement": "side by side", "panels": chain3}
    assert P.normalize(sbs)[0]["arrangement"] == "compare"


def test_every_arrangement_draws_inside_its_square_in_every_style():
    for t in [t for t in T.TEMPLATES if t["kind"] == "abstract"]:
        for st in S.STYLES:
            r = render(t["spec"], st)
            assert r["problems"] == [], (t["id"], st)
            assert abs(r["h_mm"] - r["w_mm"]) < 0.5, (t["id"], st, r["h_mm"])
            for eid, b in r["boxes"].items():
                assert b["x"] >= -0.5 and b["x"] + b["w"] <= r["w_pt"] + 0.5, (t["id"], eid)
                assert b["y"] >= -0.5 and b["y"] + b["h"] <= r["h_pt"] + 0.5, (t["id"], eid)
            assert not [c for c in r["checks"] if c["id"] == "overlap" and c["level"] != "ok"], (t["id"], st)


def test_compared_items_line_up_by_element():
    r = render(_ga())
    b = r["boxes"]
    # the treated side has no mice: its clock sits in the row of the control's clock, not at the top
    assert abs((b["rhythm-2"]["y"] + b["rhythm-2"]["h"] / 2) - (b["rhythm"]["y"] + b["rhythm"]["h"] / 2)) < 4


def test_outcome_table_marks_and_text_values():
    r = render(_ga(compare=[{"label": "Amplitude", "values": ["up", "lower"]},
                            {"label": "Feeding", "values": ["+++", "+"]}]))
    svg = r["svg"]
    assert 'id="compare"' in svg and ">Amplitude<" in svg and ">+++<" in svg
    assert svg.count("sc-glyph-up") >= 1 and svg.count("sc-glyph-down") >= 2   # the item's mark and the table's


def test_flow_panels_get_block_arrows_that_survive_a_second_normalize():
    t = T.get("ga-flow")["spec"]
    a, _ = P.normalize(t)
    b, _ = P.normalize(a)
    assert a == b and len(a["links"]) == len(a["panels"]) - 1
    svg = render(b)["svg"]
    assert svg.count("sc-block") == len(a["panels"]) - 1
    assert 'data-count="10" data-highlight="3"' in svg        # ten patients, three in colour
    assert svg.count('class="sc-step"') == 4


def test_a_blocked_step_carries_a_no_entry_sign_instead_of_a_second_arrow():
    spec = T.get("ga-bands")["spec"]
    svg = render(spec)["svg"]
    assert svg.count("sc-glyph-blocked") == 1
    assert 'data-from="no-blastema" data-to="stump-only"' in svg
    assert svg.count('id="no-blastema-to-stump-only"') == 0     # the chain does not draw it again


def test_a_panel_can_hold_a_whole_working_model():
    r = render(T.get("ga-zoom")["spec"])
    svg = r["svg"]
    assert 'class="sc-el sc-embedded"' in svg and 'id="callout"' not in svg and 'id="zoom"' in svg
    assert "detail--fzd" in r["boxes"] and 'id="detail--fzd"' in svg      # prefixed, so ids stay unique
    ids = re.findall(r'\sid="([^"]+)"', svg)
    assert len(ids) == len(set(ids))
    assert {c["id"]: c["level"] for c in r["checks"]}["text_size"] == "ok"   # the model is set at abstract size


def test_items_from_bare_strings_find_their_element():
    spec, _ = P.normalize({"kind": "abstract", "panels": [{"title": "A", "items": ["mouse: Germ-free mice", "Neurons",
                                                                              "well_plate"]}]})
    its = spec["panels"][0]["items"]
    assert [i["glyph"] for i in its] == ["mouse", "neuron", "well_plate"]
    assert its[0]["label"] == "Germ-free mice"


def test_the_guide_teaches_graphical_abstracts():
    g = P.guide("abstract")
    assert '"panels"' in g and "arrangement" in g and '"kind":"abstract"' in g


def test_a_headline_list_becomes_a_causal_chain_with_marks():
    s = json.loads(json.dumps(T.get("ga-compare")["spec"]))
    s["headline"] = ["Gut microbe", "up clock gene output", "\u2193 weight gain"]
    a, _ = P.normalize(s)
    assert [t["mark"] for t in a["headline_chain"]] == [None, "up", "down"]
    assert a["headline"] == "Gut microbe \u2192 \u2191 clock gene output \u2192 \u2193 weight gain"
    b, _ = P.normalize(a)
    assert a == b                                           # stable on a second pass
    r = render(a, "cell")
    svg = r["svg"]
    assert "sc-headline-chain" in svg and 'id="headline-term-3"' in svg
    head = svg[svg.index('id="headline"'):]
    head = head[:head.index("</g></g>") if "</g></g>" in head else len(head)]
    assert "sc-glyph-up" in head and "sc-glyph-down" in head     # the marks sit in the headline itself
    assert not r["problems"]
    assert all(c["level"] == "ok" for c in r["checks"] if c["id"] in ("text_size", "overlap"))


ANIMALS = ("mouse", "rat", "rabbit", "pig", "monkey", "zebrafish", "zebrafish_larva", "frog", "fly", "worm",
           "embryo", "human", "human_female")


def test_every_animal_draws_inside_its_box_in_every_style():
    from benchanalyst.schematics.svg import Doc
    for style in S.STYLES:
        for name in ANIMALS + ("cage",):
            g = G.find(name)
            assert g is not None, name
            doc = Doc(S.get(style), 200, 200)
            svg = G.draw(doc, name, 100, 100)
            assert "NaN" not in svg and "nan" not in svg
            xs, ys = [], []
            for d in re.findall(r' d="([^"]+)"', svg):
                nums = [float(n) for n in re.findall(r"-?\d+\.?\d*", d)]
                xs += nums[0::2]
                ys += nums[1::2]
            # every path point stays within the placed box, give or take a whisker's width
            assert min(xs) >= 100 - g.w / 2 - 1.5 and max(xs) <= 100 + g.w / 2 + 1.5, (style, name)
            assert min(ys) >= 100 - g.h / 2 - 1.5 and max(ys) <= 100 + g.h / 2 + 1.5, (style, name)


def test_an_animal_keeps_its_natural_colours_until_it_is_given_its_own():
    from benchanalyst.schematics.svg import Doc
    st = S.get("cell")
    blue = st.color("accent_2").lower()
    doc = Doc(st, 100, 100)
    natural = G.draw(doc, "zebrafish", 50, 50).lower()
    as_role = G.draw(doc, "zebrafish", 50, 50, color=st.color("organism")).lower()   # what a layout passes
    assert blue in natural and blue in as_role                    # the blue stripes
    red = G.draw(doc, "zebrafish", 50, 50, color="#C4573A").lower()
    assert blue not in red and "#c4573a" in red or "c4573a" in red
    brown = G.draw(doc, "mouse", 50, 50, color="#8A6A4E").lower()
    assert "8a6a4e" in brown                                      # a brown mouse, still with pink ears
    assert P.normalize({"kind": "abstract", "panels": [{"items": ["macaque", "Xenopus", "larva"]}]}
                       )[0]["panels"][0]["items"][0]["glyph"] == "monkey"


# ------------------------------------------------------------------ a claim and its evidence
ARG = ("arg-compare", "arg-lineages", "arg-model")


def test_a_claim_and_its_evidence_draws_in_every_style():
    for tid in ARG:
        for style in S.STYLES:
            r = render(T.get(tid)["spec"], style)
            svg = r["svg"]
            assert r["problems"] == [] and r["notes"] == [], (tid, style, r["problems"], r["notes"])
            assert "NaN" not in svg and "Layout failed" not in svg
            # panel a over panels b and c, each with a letter (the only bold text) and a sentence for a title
            letters = re.findall(r'class="sc-label sc-panel-letter"[^>]*>([a-hA-H])<', svg)
            upper = S.get(style).panel_case == "upper"          # Cell and Science letter their panels A, B, C
            assert letters == (["A", "B", "C"] if upper else ["a", "b", "c"]), (tid, style, letters)
            assert 'id="claim-title"' in svg and 'id="ev1-title"' in svg and 'id="ev2-title"' in svg
            assert 'id="seen-key"' in svg                       # the seen / proposed key
            assert r["boxes"]["ev1"]["y"] > r["boxes"]["claim-title"]["y"]
            bars = [b for b in r["boxes"].values() if b["kind"] == "bar"]
            assert len(bars) >= 4 and all(b["w"] > 0 for b in bars)
            assert not [c for c in r["checks"] if c["level"] == "fail"], (tid, style, r["checks"])


def test_what_is_proposed_is_dashed_and_pale_in_every_style():
    from benchanalyst.schematics.svg import Doc
    for style in S.STYLES:
        st = S.get(style)
        doc = Doc(st, 100, 100)
        seen = G.draw(doc, "protein", 50, 50, color=st.color("subject"))
        prop = G.draw(doc, "protein", 50, 50, color=st.color("subject"), proposed=True)
        assert "stroke-dasharray" not in seen
        assert f'stroke-dasharray="{st.dash}"' in prop and "sc-proposed" in prop
        assert "url(#" not in prop                               # flat, even where the style shades
        assert doc.proposed is False                             # the mode ends with the glyph
    r = render(T.get("arg-compare")["spec"])
    item = re.search(r'<g id="colonized-mice-metabolite-m"[^>]*>.*?</g>', r["svg"], re.S).group(0)
    assert "sc-proposed" in item and "stroke-dasharray" in item
    seen_item = re.search(r'<g id="colonized-mice-commensal"[^>]*>.*?</g>', r["svg"], re.S).group(0)
    assert "stroke-dasharray" not in seen_item
    arrow = re.search(r'<g id="arrow-colonized-mice-metabolite-m"[^>]*>.*?</g>', r["svg"], re.S).group(0)
    assert "stroke-dasharray" in arrow and "may secrete" in arrow
    # the bar that stands for chance is dashed too
    chance = re.search(r'<g id="ev2-by-chance"[^>]*>.*?</g>', r["svg"], re.S).group(0)
    assert "stroke-dasharray" in chance


def test_argument_spec_is_repaired_and_roles_are_colours():
    sp, notes = P.normalize({"claim": "A may do B", "cases": [
        {"title": "Usual", "items": ["gene: lacZ", None, {"label": "Protein X", "glyph": "box"}]},
        {"title": "New", "items": [{"glyph": "gene", "absent": True}, {"glyph": "nosuchthing", "label": "RNA"},
                                   {"label": "?", "unknown": True}]}],
        "evidence": [{"title": "Reads carry it", "axis": "Reads (%)", "bars": [
            {"label": "With", "n": 6773, "value": 96}, {"label": "Shuffled", "value": 3},
            {"label": "Expected", "value": 5}, {"label": "broken"}]}]})
    assert sp["kind"] == "argument" and sp["claim"]["title"] == "A may do B"
    c0, c1 = sp["claim"]["cases"]
    assert (c0["role"], c1["role"]) == ("reference", "subject")   # the known case first, the new one after
    assert c0["items"][1] is None and c0["items"][2]["glyph"] == "box"
    assert c1["items"][0]["absent"] and c1["items"][2]["unknown"]
    assert any("nosuchthing" in n for n in notes) and any("no value" in n for n in notes)
    b = sp["evidence"][0]["bars"]
    assert [x["role"] for x in b] == ["subject", "control", "control"] and b[2]["expected"] and not b[1]["expected"]
    assert b[0]["n"] == "n = 6,773"
    assert P.normalize(sp)[0] == sp                               # idempotent
    assert P.validate(sp) == []
    assert any(p["path"] == "evidence" for p in P.validate(P.normalize({"kind": "argument", "claim": "X"})[0]))
    for style in S.STYLES:
        st = S.get(style)
        cols = {st.color(r) for r in ("subject", "reference", "control", "third")}
        assert len(cols) == 4, style                              # four roles, four colours, in every style
    r = render(sp)
    assert r["problems"] == []
    subj = S.get("conjecture").color("subject")
    assert re.search(r'<g id="ev1-with"[^>]*>\s*<rect[^>]*fill="' + subj, r["svg"])


def test_argument_checks_keep_the_doubt_in_the_claim():
    base = json.loads(json.dumps(T.get("arg-compare")["spec"]))
    ids = lambda r: {c["id"].rsplit("_ev", 1)[0]: c["level"] for c in r["checks"]}     # noqa: E731
    assert ids(render(base))["claim_hedge"] == "ok"
    flat = json.loads(json.dumps(base))
    flat["claim"]["title"] = "A gut commensal sets the phase of the intestinal clock"
    assert ids(render(flat))["claim_hedge"] == "warn"            # drawn as proposed, stated as fact
    hedged = json.loads(json.dumps(base))
    hedged["evidence"][0]["title"] = "Colonized mice may keep a stronger rhythm"
    assert ids(render(hedged))["evidence_title"] == "warn"       # evidence is stated flat
    bare = json.loads(json.dumps(base))
    bare["evidence"][0]["bars"] = [{"label": "Colonized", "value": 3.4}]
    got = ids(render(bare))
    assert got["evidence_control"] == "warn" and got["evidence_n"] == "warn"
    solid = json.loads(json.dumps(base))
    for it in solid["claim"]["cases"][1]["items"]:
        it.pop("proposed", None)
    solid["evidence"][1]["bars"].pop()
    r = render(solid)
    assert ids(r)["claim_proposed"] == "warn" and 'id="seen-key"' not in r["svg"]


def test_models_and_concepts_key_what_they_propose():
    il6 = json.loads(json.dumps(T.get("model-il6")["spec"]))
    r = render(il6)
    assert 'id="seen-key"' in r["svg"] and "hypothesised" not in r["svg"]
    il6["entities"][2]["hypothesis"] = True
    r2 = render(il6, "cell")
    ent = re.search(r'<g id="jak"[^>]*>.*?</g>', r2["svg"], re.S).group(0)
    assert "stroke-dasharray" in ent                              # a proposed entity is drawn proposed
    il6["key"] = False
    assert 'id="seen-key"' not in render(il6)["svg"]
    plain = json.loads(json.dumps(T.get("model-mtor")["spec"]))
    for rel in plain["relations"]:
        rel.pop("hypothesis", None)
    assert 'id="seen-key"' not in render(plain)["svg"]            # nothing proposed, no key
    assert 'id="seen-key"' in render(T.get("concept-conjecture")["spec"])["svg"]


def test_the_conjecture_style_is_the_measured_one():
    st = S.get("conjecture")
    assert (st.color("subject"), st.color("reference")) == ("#E08057", "#557795")
    assert st.bg == "#FFFFFF" and st.ink == "#1F1E1D" and st.muted == "#5E5D59" and st.edge == "#4D4C48"
    assert st.fill == "flat" and st.title_weight == "normal" and "Inter" in st.title_font
    assert st.dash == "2 1.5" and st.proposed_stroke == 1.5      # the figures' 4 3 at 1.5, at half scale
    svg = render(T.get("arg-compare")["spec"])["svg"]
    assert len(re.findall(r'font-weight="bold"', svg)) == 3       # nothing bold but the three panel letters
    assert "Gradient" not in svg and "filter=" not in svg


def test_the_three_journal_styles_differ_where_the_journals_do():
    cell, nature, science = S.get("cell"), S.get("nature"), S.get("science")
    assert cell.ground and not nature.ground and not science.ground        # only Cell's abstracts sit on a tint
    assert (cell.panel_case, nature.panel_case, science.panel_case) == ("upper", "lower", "upper")
    assert science.flow_arrow == "line" and nature.flow_arrow == "line"    # block arrows on request, in any style
    assert nature.outline == "ink" and abs(nature.stroke - nature.line) < .1  # one hairline for outline and arrow
    assert (cell.step_number, science.step_number, nature.step_number) == ("badge", "none", "none")
    ga = render(T.get("ga-compare")["spec"], "cell")["svg"]
    assert 'id="ground"' in ga and 'id="ground"' not in render(T.get("ga-compare")["spec"], "nature")["svg"]
    wf = {"kind": "experiment", "steps": [{"label": "Infect", "glyph": "dish", "arrow": "1 hour"},
                                          {"label": "Treat", "glyph": "well_plate", "arrow": "4 days"},
                                          {"label": "Read", "glyph": "microscope"}]}
    assert "sc-block-arrow" not in render(wf, "science")["svg"] and "sc-block-arrow" not in render(wf, "nature")["svg"]
    assert "sc-block-arrow" in render({**wf, "arrows": "block"}, "science")["svg"]


def test_a_reversible_step_is_two_half_arrows():
    spec = {"kind": "model", "layout": "flow", "entities": [{"id": "a", "label": "Closed", "glyph": "protein"},
                                                            {"id": "b", "label": "Open", "glyph": "protein"}],
            "relations": [{"from": "a", "to": "b", "type": "reversible"}]}
    for routing in ("orthogonal", "curved"):
        spec["routing"] = routing
        r = render(spec, "nature")
        rel = re.search(r'<g id="rel-a-b".*?</g>', r["svg"], re.S).group(0)
        assert rel.count("<path") == 4 and "marker-end" not in rel   # two lines and two half heads, no full head
        assert not r["problems"]
    assert "reversible" in P.guide()


def test_events_in_group_rows_carry_marks_and_doses():
    spec = {"kind": "experiment", "subjects": {"glyph": "mouse", "label": "Mice"},
            "groups": [{"id": "a", "label": "Drug", "detail": "n = 5"}, {"id": "b", "label": "Vehicle"}],
            "timeline": {"unit": "week", "events": [
                {"t": 0, "label": "Infection"},
                {"t": 1, "label": "25", "groups": ["a"], "marker": "up"},
                {"t": 1, "label": "", "groups": ["a"], "marker": "down", "color": "grey"},
                {"t": 2, "label": "50", "groups": ["a", "b"], "marker": "diamond"}]}}
    s, notes = P.normalize(spec)
    assert [e.get("marker") for e in s["timeline"]["events"]] == [None, "up", "down", "diamond"]
    r = render(spec, "science")
    assert not r["problems"]
    marks = re.findall(r'<g id="[^"]+-a" class="sc-el sc-event"[^>]*>(.*?)</g>', r["svg"], re.S)
    assert len(marks) == 3
    xs = [float(re.search(r'd="M([\d.]+),', m).group(1)) for m in marks[:2]]
    assert abs(xs[0] - xs[1]) > 4                                   # two events on one tick stand side by side


def test_a_grid_abstract_is_a_table_of_drawings_and_scores():
    spec = {"kind": "abstract", "arrangement": "grid", "rows": ["Animal", "Virus in lung", "Transmission"],
            "columns": [{"title": "Mouse", "items": [{"glyph": "mouse"}, {"text": "+"}, {"mark": "x"}]},
                        {"title": "Hamster", "items": [{"glyph": "rat"}, {"text": "+++"}, None]}]}
    s, notes = P.normalize(spec)
    assert s["arrangement"] == "grid" and s["grid_rows"] == ["Animal", "Virus in lung", "Transmission"]
    assert [bool(it.get("empty")) for it in s["panels"][1]["items"]] == [False, False, True]
    assert s["panels"][0]["items"][2]["mark"] == "x" and s["panels"][0]["items"][1]["score"] == "+"
    s2, _ = P.normalize(s)
    assert s2["grid_rows"] == s["grid_rows"] and s2["panels"] == s["panels"]
    for style in ("cell", "nature", "line"):
        r = render(spec, style)
        assert not r["problems"] and r["svg"].count("sc-score") == 3 and 'id="grid-rules"' in r["svg"]
        assert ">+++<" in r["svg"] and ">Virus in lung<" in r["svg"]
    assert P.normalize({"kind": "abstract", "arrangement": "grid", "panels": [{"title": "A"}, {"title": "B"}]})[0][
        "arrangement"] == "flow"                                    # no rows named: panels in order, as before


def test_sub_and_superscripts_are_real_tspans_and_measure_as_small_type():
    from benchanalyst.schematics import svg as V
    assert V.plain("T_{FH} cell, Ca^{2+}") == "TFH cell, Ca2+"
    assert V.measure("T_{FH}", 8) < V.measure("TFH", 8)
    spec = {"kind": "model", "compartments": [{"id": "c", "kind": "cytoplasm"}],
            "entities": [{"id": "a", "label": "T_{FH} cell", "glyph": "t_cell", "in": "c"},
                         {"id": "b", "label": "Ca^{2+}", "glyph": "ion", "in": "c"}],
            "relations": [{"from": "a", "to": "b", "type": "activates"}]}
    r = render(spec, "nature")
    assert re.search(r'>T<tspan dy="[\d.]+" font-size="[\d.]+">FH</tspan>', r["svg"])      # lowered, smaller
    assert re.search(r'>Ca<tspan dy="-[\d.]+" font-size="[\d.]+">2\+</tspan>', r["svg"])   # raised
    assert not [t for t in re.findall(r"<text.*?</text>", r["svg"], re.S) if "_{" in t or "^{" in t]


def test_wrapping_never_cuts_a_name_and_hyphenates_long_words_at_a_syllable():
    from benchanalyst.schematics import svg as V
    lines = V.wrap("Homogenization", V.measure("Homogenization", 7) * .7, 7)
    assert len(lines) == 2 and lines[0].endswith("-") and len(lines[0]) > 4 and len(lines[1]) > 3
    assert V.wrap("CRISPR-Cas9", 6, 7) in (["CRISPR-", "Cas9"], ["CRISPR-Cas9"])
    assert V.wrap("SMARCA4", 4, 7) == ["SMARCA4"]                   # a symbol is never broken
    for word in ("organogenesis", "chromatography"):
        a, b = V.wrap(word, V.measure(word, 7) * .7, 7)
        assert a.endswith("-") and (a[:-1] + b) == word and a[-2] in "aeiouy"


def test_a_cycle_concept_is_a_ring_with_a_closing_link():
    spec = {"kind": "concept", "arrangement": "ring", "center": "Germinal centre cycle",
            "stages": [{"label": "Antigen capture", "glyph": "b_cell"}, {"label": "T cell help", "glyph": "t_cell"},
                       {"label": "Proliferation", "glyph": "cell"}, {"label": "Mutation", "glyph": "dna"}]}
    s, _ = P.normalize(spec)
    assert s["arrangement"] == "cycle" and len(s["links"]) == 4
    assert (s["links"][-1]["from"], s["links"][-1]["to"]) == (s["stages"][-1]["id"], s["stages"][0]["id"])
    for style in ("nature", "cell", "conjecture"):
        r = render(spec, style)
        assert not r["problems"]
        assert len(re.findall(r'class="sc-el sc-relation"[^>]*>\s*<path d="M[-\d.]+,[-\d.]+ A', r["svg"])) == 4
        assert ">Germinal centre cycle<" in r["svg"]
    assert "cycle" in P.guide()


def test_a_dashed_link_is_not_called_proposed():
    spec = {"kind": "concept", "stages": [{"id": "a", "label": "One"}, {"id": "b", "label": "Two"}],
            "links": [{"from": "a", "to": "b", "dashed": True}]}
    s, _ = P.normalize(spec)
    assert s["links"][0]["dashed"] and not s["links"][0].get("hypothesis")
    r = render(spec, "nature")
    assert "stroke-dasharray" in r["svg"]
    assert not [t for t in re.findall(r"<text.*?</text>", r["svg"], re.S) if "roposed" in t]


def test_cards_are_tinted_outlined_or_plain_by_style():
    assert (S.get("cell").card, S.get("science").card, S.get("nature").card) == ("tint", "outline", "plain")
    spec = {"kind": "abstract", "arrangement": "flow", "per_row": 2, "size": {"preset": "single"},
            "headline": "Four steps to a result",
            "panels": [{"title": t, "items": [{"glyph": g, "label": t}]}
                       for t, g in (("Sample", "mouse"), ("Sort", "facs"), ("Sequence", "sequencer"),
                                    ("Read out", "heatmap"))],
            "takeaway": "A plain line under a rule"}
    s, _ = P.normalize(spec)
    assert s["per_row"] == 2
    out = {name: render(spec, name) for name in ("cell", "science", "nature")}
    for r in out.values():
        assert not r["problems"]
    def panel(svg, i):
        m = re.search(rf'<g id="{s["panels"][i]["id"]}"[^>]*transform="translate\(([\d.]+)[ ,]([\d.]+)\)', svg)
        return (float(m.group(1)), float(m.group(2))) if m else None
    # row-major reading order: the third panel starts the second row at the left, under the first
    for name in ("science", "nature"):
        size = re.search(r'<svg[^>]*width="([\d.]+)mm" height="([\d.]+)mm"', out[name]["svg"])
        assert abs(float(size.group(1)) - 89) < .5 and float(size.group(2)) < 100   # height follows the content
    assert out["nature"]["svg"].count("sc-panel-bar") == 0


def test_a_saved_spec_is_read_and_drawn_the_same_again():
    """What render gives back is what the editor saves: read a second time it is the same spec and drawing."""
    import json
    import re

    from benchanalyst.schematics import templates as T
    from benchanalyst.schematics.render import render

    long_name = "Automated test request and self isolation for seven days"
    specs = [t["spec"] for t in T.TEMPLATES] + [
        # a divided scene with links, a words item, a meter, row colours, a declined arrow, a long id
        {"kind": "abstract", "arrangement": "grid", "rows": [{"label": "Young", "color": "#FBE3CC"}, "Old"],
         "columns": [{"title": "Tissue", "items": [
             {"scene": {"frame": "circle", "zones": ["Light", "Dark"], "contents": [
                 {"glyph": "b_cell", "label": "B cell", "zone": "Dark"},
                 {"glyph": "t_cell", "label": "T cell", "zone": 2},
                 {"glyph": "macrophage", "label": "Mac", "zone": "center"}],
                 "links": [{"from": "B cell", "to": "T cell", "type": "inhibits", "label": "(1)"}]}},
             {"meter": .3, "scale": ["Small", "Large"]}]},
             {"title": "Readout", "items": [{"glyph": "text", "label": "Cytotoxicity"}, {"box": "In a box"}]}]},
        {"kind": "abstract", "arrangement": "flow", "arrows": "none", "panel_style": "none",
         "panels": [{"title": "One", "items": [{"glyph": "virus", "label": long_name}]},
                    {"title": "Two", "items": [{"glyph": "gene", "label": "Reporter"}]}],
         "under": {"tracks": [{"type": "genome", "length": 3000, "ruler": False,
                               "domains": [{"start": 100, "end": 900, "label": "orf1"}]}]}},
        # several sources into one arrow; an entity on the wall
        {"kind": "model", "compartments": [{"id": "c", "label": "Cell", "closed": True}],
         "entities": [{"id": "a", "label": "A", "in": "c"}, {"id": "b", "label": "B", "in": "c"},
                      {"id": "t", "label": "T", "in": "c", "at": "wall"}, {"id": "p", "label": "P", "in": "c"}],
         "relations": [{"from": ["a", "b"], "to": "p", "join": "junction"}, {"from": "t", "to": "a"}]},
        # steps of words alone, sources, words on the arrows in
        {"kind": "experiment", "steps": [
            {"id": "s1", "label": "Filtered air", "glyph": "none"},
            {"id": "s2", "label": "Embryos", "glyph": "zebrafish"},
            {"id": "s3", "label": "Sort", "glyph": "facs",
             "from": [{"id": "s1", "label": "2 h"}, {"id": "s2", "label": "5 dpf"}]},
            {"id": "s4", "label": "Sequence", "sources": ["Kidney", "Gut"]}]},
        {"kind": "sequence", "tracks": [{"type": "genome", "length": 5000, "ruler": False,
                                         "domains": [{"start": 1, "end": 2000, "label": "geneA"}]},
                                        {"type": "protein", "length": 400, "ruler": True,
                                         "domains": [{"start": 10, "end": 200, "label": "Kinase"}]}]},
    ]

    def drawing(svg):
        return re.sub(r"<metadata.*?</metadata>", "", svg, flags=re.S)
    for sp in specs:
        first = render(sp)
        saved = json.loads(json.dumps(first["spec"]))         # (as the store keeps it)
        second = render(saved)
        assert second["spec"] == first["spec"], sp.get("kind")
        assert drawing(second["svg"]) == drawing(first["svg"]), sp.get("kind")
        assert not [p for p in first["problems"] if "layout failed" in p["message"]]
    # ... and the working notes a layout keeps do not reach the spec that is given back
    assert '"_' not in json.dumps(render(specs[len(T.TEMPLATES)])["spec"])


def test_a_cycle_of_long_drawings_keeps_them_large_by_leaning_its_stages_to_the_sides():
    from benchanalyst.schematics.render import render
    names = ["Element in the genome", "Replication fork", "Excised circle", "Donor joint", "Acceptor joint"]
    glyphs = ["te_duplex", "te_fork", "te_fork", "te_excised", "te_excised"]
    r = render({"kind": "concept", "arrangement": "cycle", "style": "nature", "size": {"preset": "single"},
                "center": "Peel and paste transposition",
                "stages": [{"id": f"s{i}", "title": t, "glyph": g} for i, (t, g) in enumerate(zip(names, glyphs))],
                "links": [{"from": f"s{i}", "to": f"s{(i + 1) % 5}", "label": "step"} for i in range(5)]})
    assert not r["problems"] and not r["notes"], (r["problems"], r["notes"])
    b = r["boxes"]
    # the two at the foot stand apart, each drawing about a quarter of the page wide, and the ring is not lanky
    assert b["s3"]["x"] >= b["s2"]["x"] + b["s2"]["w"] - 1 or b["s2"]["x"] >= b["s3"]["x"] + b["s3"]["w"] - 1
    assert r["h_mm"] < r["w_mm"] * 1.05
    assert min(b[f"s{i}"]["w"] for i in range(5)) > r["w_pt"] * .22


# ------------------------------------------------------------------ lab elements with poses
def _drawn(name, pose=None, color=None, style="nature"):
    from benchanalyst.schematics.svg import Doc
    d = Doc(style, 200, 200)
    g = G.find(name)
    return G.draw(d, name, 100, 100, g.w * 2, g.h * 2, color=color, params=pose) + "".join(d.defs.values())


LAB_ELEMENTS = ("shake_flask", "tube_round", "tube_beads", "well", "shaker", "roller_culture", "bluetooth_chip",
                "bone_cut", "blood_cells", "micrograph", "micrograph_pair", "scatter_pair", "plasmid_ring",
                "rna_duplex")


def test_the_lab_elements_are_drawn_in_every_manner():
    from xml.dom import minidom
    for name in LAB_ELEMENTS:
        g = G.find(name)
        assert g and g.name == name, name
        for style in ("nature", "science", "cell", "line", "dark", "soft3d"):
            svg = _drawn(name, style=style)
            minidom.parseString(f'<svg xmlns="http://www.w3.org/2000/svg">{svg}</svg>')
            assert f"sc-glyph-{name}" in svg and not re.search(r"\b[mlcqa]-?\d", svg), (name, style)
            assert "nan" not in svg.lower()
        # line art holds no colour of its own (but a plasmid's one arc keeps its colour there, as it did)
        line = _drawn(name, style="line") if name != "plasmid_ring" else ""
        for hexc in re.findall(r'(?:fill|stroke)="(#[0-9A-Fa-f]{6})"', line):
            r, g_, b = (int(hexc[i:i + 2], 16) for i in (1, 3, 5))
            assert max(r, g_, b) - min(r, g_, b) <= 24, (name, hexc)
    # the names a model would try find them
    for alias, name in (("capped flask", "shake_flask"), ("affinity beads", "tube_beads"), ("orbital shaker", "shaker"),
                        ("roller culture", "roller_culture"), ("bluetooth", "bluetooth_chip"),
                        ("cut bone", "bone_cut"), ("peripheral blood", "blood_cells"),
                        ("fluorescence image", "micrograph"), ("predicted vs measured", "scatter_pair"),
                        ("plain plasmid", "plasmid_ring"), ("rna duplex", "rna_duplex"), ("microwell", "well")):
        assert G.find(alias).name == name, alias
    assert G.part_at("bone_cut", "marrow") and G.part_at("shake_flask", "cap") and G.part_at("column", "resin")
    assert G.part_at("blood_cells", "white cell") and G.part_at("rna_duplex", "hairpin")


def test_each_pose_key_of_a_lab_element_changes_its_drawing():
    poses = {
        "flask": [{"cap": True}, {"cap": "#39B54A"}, {"medium": "#F29CA6"}, {"tilt": True}],
        "shake_flask": [{"cap": False}, {"cap": "blue"}, {"medium": "#F0E442"}, {"tilt": True}],
        "plasmid": [{"arc": "#C97B2D"}, {"arrow": False}, {"arc_span": 60}, {"arc_span": 220}],
        "plasmid_ring": [{"arc": "#39B54A"}, {"arrow": True}, {"arc_span": 150}],
        "tube_round": [{"liquid": "#D7263D"}, {"liquid": False}, {"level": .8}, {"beads": True}, {"beads": "orange"}],
        "tube_beads": [{"beads": "orange"}, {"liquid": "sky", "level": .7}],
        "column": [{"resin": "pink"}, {"cap": "#C0392B"}, {"band": False}, {"band": "green"}],
        "well": [{"shape": "round"}, {"shape": "v"}, {"medium": "#F6C6CC"}, {"cells": True}, {"cells": "#D7263D"}],
        "shaker": [{"load": "flasks"}, {"medium": "pink"}],
        "roller_culture": [{"medium": "#56B4E9"}],
        "bone_cut": [{"marrow": "#E8A33A"}],
        "blood_cells": [{"count": 14}, {"count": 4}, {"white": 0}, {"white": 4}],
        "micrograph": [{"colors": ["red"]}, {"colors": ["green", "green", "red"]}, {"density": .2}, {"label": "mock"},
                       {"bar": False}],
        "micrograph_pair": [{"top": "yellow"}, {"bottom": ["blue"]}, {"labels": ["mock", "infected"]}, {"density": .3}],
        "scatter_pair": [{"x": "Measured"}, {"y": "Predicted"}, {"x": "Measured", "y": "Predicted"}, {"trend": False}],
        "rna_fold": [{"stems": 2}, {"stems": 4}, {"lead": False}, {"lead": "#3FA7D6"}],
        "rna_duplex": [{"hairpin": "up"}, {"guide": "#3F5BD6"}, {"lead": False}, {"lead": "#3FA7D6"}],
    }
    for name, tries in poses.items():
        seen = {_drawn(name, style="cell")}
        for pose in tries:
            svg = _drawn(name, pose, style="cell")
            assert svg not in seen, (name, pose)
            seen.add(svg)
        # a pose it does not know, and bad values, change nothing and break nothing
        assert _drawn(name, {"nonsense": 3}) == _drawn(name)
        for bad in ({"level": "high", "count": "many", "white": None, "stems": "seven", "arc_span": "wide",
                     "density": "dense", "colors": 4, "labels": "a", "shape": 7, "load": 2},):
            assert _drawn(name, bad, style="line")
    # an element given a colour of its own puts it where it matters: the liquid, the stain, the arc
    assert "#5BC0EB" in _drawn("tube_round", color="#5BC0EB") and "#D7263D" in _drawn("micrograph", color="#D7263D")
    assert "#C97B2D" in _drawn("plasmid_ring", color="#C97B2D")
    # the plain ring has no arrowhead: its arc is the only coloured mark
    assert _drawn("plasmid_ring", color="#C97B2D").count("#C97B2D") == 1
    # a leaning flask keeps its medium level: the liquid is cut to the turned outline, not turned with it
    lean = _drawn("shake_flask", {"tilt": True})
    assert "<clipPath" in lean and re.search(r"<clipPath[^>]*><path[^>]*transform=\"rotate", lean)
    assert not re.search(r"<rect[^>]*transform=", lean)
    # the specks of an image tile are a fixed scatter
    assert _drawn("micrograph") == _drawn("micrograph")


def test_elements_that_took_poses_are_drawn_as_before_without_one():
    import hashlib

    def geometry(name, style, params=None):
        from benchanalyst.schematics.svg import Doc
        d = Doc(style, 200, 200)
        g = G.find(name)
        geo = re.findall(r' (?:d|cx|cy|r|rx|ry|x|y|width|height)="[^"]*"',
                         G.draw(d, name, 100, 100, g.w * 2, g.h * 2, params=params))
        return hashlib.sha1("".join(geo).encode()).hexdigest()[:12]
    # plasmid: redrawn on purpose (organart.py, a thick ring with its parts as arcs); the same in every style still.
    # Drawn large (Pen.rich, as here at 52 pt) it also carries a vector's promoter, resistance gene and origin, so
    # its plain ring is held with "detail": "simple"
    # flask: drawn at this size (80 pt wide) it now takes its detailed version on purpose (the vented cap, the
    # writing panel, the medium's surface); the outline-only style leaves out the flat lighter patches, so it has
    # a geometry of its own there
    was = {"flask": "1378beb513d3", "plasmid": "0db40e858ba7", "rna_fold": "ed48952bdd39", "column": "fc05a0312524"}
    line_was = {"flask": "40968b5a4006"}
    for name, h in was.items():
        for style in ("nature", "cell", "line"):
            got = geometry(name, style, {"detail": "simple"} if name == "plasmid" else None)
            assert got == (line_was.get(name, h) if style == "line" else h), (name, style)


def test_lab_elements_in_figures_and_a_saved_spec_with_poses():
    from benchanalyst.schematics.render import render
    flow = {"kind": "experiment", "style": "nature", "size": {"preset": "double"},
            "sources": [{"id": "p1", "label": "Reporter", "glyph": "plasmid_ring", "color": "#C97B2D"},
                        {"id": "p2", "label": "Wnt3a", "glyph": "plasmid_ring", "color": "#39B54A"}],
            "steps": [{"label": "Suspension culture", "glyph": "shake_flask"},
                      {"label": "Lysate", "glyph": "tube_round", "color": "#5BC0EB"},
                      {"label": "Affinity beads", "glyph": "tube_beads"},
                      {"label": "Shaking", "glyph": "shaker"}, {"label": "Rolling", "glyph": "roller_culture"},
                      {"label": "Stain and image", "glyph": "micrograph_pair"}],
            "readouts": [{"label": "Predicted against measured", "glyph": "scatter_pair"}]}
    for style in ("nature", "science", "cell"):
        r = render(flow, style)
        assert not r["problems"], (style, r["problems"])
        for name in ("plasmid_ring", "shake_flask", "tube_round", "tube_beads", "shaker", "roller_culture",
                     "micrograph_pair", "scatter_pair"):
            assert f'data-glyph="{name}"' in r["svg"], (style, name)
    # where an element takes a pose (an abstract item, a model entity, a concept stage) the pose reaches the drawing
    ga = {"kind": "abstract", "style": "science", "arrangement": "flow",
          "panels": [{"title": "Zebrafish organoids", "items": [
              {"label": "Culture", "glyph": "shake_flask", "pose": {"tilt": True, "cap": "blue"}},
              {"label": "Marrow", "glyph": "bone_cut", "pose": {"marrow": "#E8A33A"}},
              {"label": "Blood", "glyph": "blood_cells", "pose": {"count": 12, "white": 3}},
              {"label": "Reporter", "glyph": "micrograph", "pose": {"colors": ["green", "red"], "label": "GFP"}},
              {"label": "Fit", "glyph": "scatter_pair", "pose": {"x": "Measured", "y": "Predicted"}}]}]}
    r = render(ga)
    assert not r["problems"], r["problems"]
    assert ">Measured<" in r["svg"] and ">GFP<" in r["svg"] and "<clipPath" in r["svg"]
    again = render(json.loads(json.dumps(r["spec"])))
    assert again["spec"] == r["spec"]
    strip = lambda s: re.sub(r"<metadata.*?</metadata>", "", s, flags=re.S)       # noqa: E731
    assert strip(again["svg"]) == strip(r["svg"])
    for scale in (.8, 1.3, 1.6):
        assert not render(dict(ga, size={"preset": "single", "scale": scale}))["problems"], scale


def test_text_is_measured_the_same_where_matplotlib_is_not_installed(monkeypatch):
    from benchanalyst.schematics import svg
    with_file = {b: dict(svg.char_widths(b)) for b in (False, True)}
    assert with_file[False]["W"] == .944 and with_file[True]["a"] == .556
    monkeypatch.setattr(svg, "_WIDTHS", {})
    monkeypatch.setattr(svg.importlib.util, "find_spec", lambda name: None)
    assert {b: svg.char_widths(b) for b in (False, True)} == with_file
    assert abs(svg.measure("Inflammation / Rheostat", 8) - 84.48) < .01


def test_draft_sends_back_what_the_drawing_shows_once(monkeypatch):
    seen = []

    def looks(spec):
        seen.append(spec)
        return [{"path": "drawing", "message": "1 label lies on an element", "fix": "shorten it"}] if len(seen) == 1 else []
    monkeypatch.setattr(D, "looks", looks)
    m = FakeModel([GOOD, GOOD])
    out = D.draft(m, "any", "A activates B")
    assert out["problems"] == [] and out["attempts"] == 2 and len(seen) == 2
    assert "lies on an element" in m.sent[1][-1]["content"]
    # a drawing that stays imperfect is reported once, then kept with a note, not retried for ever
    monkeypatch.setattr(D, "looks", lambda spec: [{"path": "drawing", "message": "overlap", "fix": "shorten"}])
    m = FakeModel([GOOD, GOOD, GOOD])
    out = D.draft(m, "any", "A activates B")
    assert out["attempts"] == 1 and out["problems"] == [] and any("overlap" in n for n in out["notes"])
    assert len(m.sent) == 2
