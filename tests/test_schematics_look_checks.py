"""What drawing a model-written spec showed to go wrong: a compartment's name on a membrane protein, a line through
a name, two states squeezed into one column. The checks find them, and the layouts avoid them."""

from benchanalyst.schematics import lint as L
from benchanalyst.schematics import naturals as N
from benchanalyst.schematics import spec as P
from benchanalyst.schematics.render import render
from benchanalyst.schematics.svg import Doc

SIGNAL = {"kind": "model", "title": "A receptor signals to the nucleus", "style": "nature", "size": {"preset": "single"},
          "compartments": [{"type": "extracellular"}, {"type": "membrane"}, {"type": "cytoplasm"}, {"type": "nucleus"}],
          "entities": [{"id": "gf", "label": "Growth factor", "glyph": "ligand", "in": "extracellular"},
                       {"id": "rtk", "label": "RTK", "glyph": "receptor_dimer", "in": "membrane"},
                       {"id": "ad", "label": "Adaptor", "glyph": "protein", "in": "cytoplasm"},
                       {"id": "ka", "label": "Kinase A", "glyph": "kinase", "in": "cytoplasm"},
                       {"id": "tf", "label": "TF", "glyph": "tf", "in": "nucleus"}],
          "relations": [{"from": "gf", "to": "rtk", "type": "binds"}, {"from": "rtk", "to": "ad", "type": "activates"},
                        {"from": "ad", "to": "ka", "type": "activates"},
                        {"from": "ka", "to": "tf", "type": "translocates"}]}


def _box(b):
    return b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"]


def test_a_compartments_name_keeps_off_the_proteins_in_it():
    r = render(SIGNAL)
    assert not [c for c in r["checks"] if c["id"] == "name_clear" and c["level"] != "ok"]
    rtk = _box(r["boxes"]["rtk"])
    assert "Plasma membrane" in r["svg"]
    # the membrane's name is not drawn across the receptor's box
    import re
    m = re.search(r'id="lbl-membrane"[^>]*x="([\d.]+)" y="([\d.]+)"|<text x="([\d.]+)" y="([\d.]+)"[^>]*id="lbl-membrane"',
                  r["svg"])
    assert m
    x = float(m.group(1) or m.group(3))
    assert x > rtk[2] or x + 40 < rtk[0]


def test_the_checks_find_a_name_on_an_element_and_a_line_through_a_name():
    doc = Doc("nature", 200, 100)
    doc.box("a", 50, 40, 20, 20, kind="entity", label="A")
    doc.texts += [("lbl-zone", 45, 45, 40, 8, 6), ("lbl-b", 120, 40, 30, 8, 7)]
    doc.rel_paths = [("rel-a-c", [(100.0 + i, 44.0) for i in range(0, 80, 2)])]
    got = {c["id"]: c for c in L.check(doc, {"kind": "model", "entities": []}, 70, 35)}
    assert got["name_clear"]["level"] == "warn" and "zone on A" in got["name_clear"]["text"]
    assert got["line_clear"]["level"] == "warn" and "through b" in got["line_clear"]["text"]


def test_states_side_by_side_take_the_width_they_need():
    spec = dict(SIGNAL, layout="states", states=[{"title": "Off"}, {"title": "On", "remove": ["gf"]}])
    out, notes = P.normalize(spec)
    assert out["size"]["preset"] == "onehalf" and any("2 states" in n for n in notes)
    out, _ = P.normalize(dict(spec, size={"preset": "double"}))
    assert out["size"]["preset"] == "double"
    out, _ = P.normalize(dict(spec, size={"w_mm": 80}))
    assert out["size"].get("w_mm") == 80


def test_every_style_is_drawn_soft_unless_classic_is_asked():
    from benchanalyst.schematics import styles as S
    for key, st in S.STYLES.items():
        for role, c in st.palette.items():
            if S._is_hex(c) and not (st.dark and role in ("bg",)):
                assert S.to_oklch(c)[1] <= S.SOFT_KEEP + 0.002, (key, role, c)
    assert S.CLASSIC["nature"]["subject"] == "#BE1E2D"
    assert S.get({"base": "nature", "theme": "classic"}).palette["subject"] == "#BE1E2D"
    spec = {"kind": "model", "title": "Two", "style": "nature",
            "entities": [{"id": "a", "label": "Factor", "glyph": "tf"},
                         {"id": "b", "label": "Other", "glyph": "protein", "color": "#C5181D"}],
            "relations": [{"id": "r", "from": "a", "to": "b", "type": "activates"}]}
    from benchanalyst.schematics.spec import normalize
    assert normalize(dict(spec, theme="vivid"))[0]["theme"] == "classic"
    soft = render(spec)["svg"].upper()
    loud = render(dict(spec, theme="classic"))["svg"].upper()
    assert "#C5181D" in soft                          # a colour the spec names itself is kept
    import re

    def top(svg):                                     # the most saturated colour besides the one the spec named
        return max(S.to_oklch(c)[1] for c in set(re.findall(r"#[0-9A-F]{6}", svg)) - {"#C5181D"})
    assert top(loud) > top(soft) + 0.04               # the factor's red: soft unless classic is asked
    assert not [c for c in render(dict(spec, entities=spec["entities"][:1], relations=[]))["checks"]
                if c["id"] == "neon" and c["level"] != "ok"]


def test_a_pure_teal_a_colour_name_and_an_elements_own_colour_are_drawn_soft():
    from benchanalyst.schematics import styles as S
    assert S.purity("#00A99D") > S.SOFT_PURE                       # chroma 0.116, but as pure as a teal gets
    assert S.STYLES["nature"].palette["enzyme"] != "#00A99D"
    assert S.purity(S.STYLES["nature"].palette["enzyme"]) < S.SOFT_PURE
    st, loud = S.STYLES["nature"], S.get({"base": "nature", "theme": "classic"})
    assert S.resolve_color("green", st) != "#009E73" and S.resolve_color("green", loud) == "#009E73"
    assert S.resolve_color("gfp", st) == S.NAMED["gfp"]           # a reporter keeps its colour
    fly = render({"kind": "abstract", "title": "Fly", "style": "nature", "size": {"preset": "abstract"},
                  "panels": [{"id": "a", "title": "A", "items": [{"id": "f", "glyph": "fly", "label": "Fly"}]}]})
    assert "#C93A2E" not in fly["svg"].upper() and N.snap(S.soften("#C93A2E")) in fly["svg"].upper()   # soft, then the natural table
