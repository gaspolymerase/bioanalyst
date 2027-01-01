"""The pool pruned and its gaps filled: merged elements still answer to their old names, and the new elements
(nuclear envelope, clathrin pit, alveolus, the epithelium's forms, junctions, synapse) draw in every style, take
their parts' colours and are drawn in more detail when large."""

import re
import xml.etree.ElementTree as ET

from benchanalyst.schematics import glyphs as G
from benchanalyst.schematics import poolcheck as P
from benchanalyst.schematics import spec
from benchanalyst.schematics import styles as S
from benchanalyst.schematics import tiers as T
from benchanalyst.schematics.svg import Doc

NEW = ("nuclear_envelope", "clathrin_pit", "alveolus", "epithelium", "junction", "synapse")
FORMS = ("coated_vesicle", "tight_junction", "gap_junction", "adherens_junction", "desmosome", "squamous_epithelium", "cuboidal_epithelium",
         "columnar_epithelium", "pseudostratified_epithelium", "stratified_epithelium", "transitional_epithelium")


def _svg(name, style="flat", size=90.0, pose=None):
    g = G.GLYPHS[name]
    k = size / max(g.w, g.h)
    return G.draw(Doc(style, 240, 240), name, 120, 120, g.w * k, g.h * k, params=pose or {})


def _valid(svg):
    ET.fromstring(f'<svg xmlns="http://www.w3.org/2000/svg">{svg}</svg>')
    return svg


# ------------------------------------------------------------------ merges
def test_merged_elements_still_answer_to_their_names_and_draw():
    for name in list(T.FORM) + ["receptor_y", "virion_part", "lipid_particle", "dish_cells", "shake_flask",
                                "early_blastocyst", "late_blastocyst", "seedling"]:
        assert G.find(name) is not None and G.find(name).name == name, name
        assert "<" in _valid(_svg(name)), name


def test_a_form_is_not_offered_but_knows_its_parent():
    cat = {g["name"]: g for g in G.catalog()}
    offered = set(P.offered())
    guide = spec.guide("abstract")
    for name, parent in T.FORM.items():
        assert cat[name]["tier"] == "extra" and cat[name]["parent"] == parent, name
        assert name not in offered
        assert f" {name}," not in guide and f" {name}\n" not in guide, name
    for name in ("receptor_y", "virion_part", "lipid_particle", "dish_cells", "shake_flask", "early_blastocyst"):
        assert cat[name]["tier"] == "variant" and cat[name]["parent"] == T.VARIANT[name], name
        assert name not in offered
    # the head-fold embryo draws the upright and turned embryos, so they are its variants
    assert cat["embryo_upright"]["parent"] == "headfold_embryo" == cat["embryo_turned"]["parent"]


def test_a_form_draws_as_its_parent_with_the_pose():
    # each of these is the parent with a pose the guide names: the same drawing
    for name, parent, pose in (("plant_rosette", "plant", {"stage": "rosette", "detail": True}),
                               ("mitochondrion_cristae", "mitochondrion", {"cristae": True}),
                               ("dna_upright", "dna", {"upright": True}),
                               ("sorter_side", "sorter", {"view": "side"})):
        g = G.GLYPHS[name]
        a = G.draw(Doc("flat", 200, 200), name, 100, 100, g.w * 2, g.h * 2)
        b = G.draw(Doc("flat", 200, 200), parent, 100, 100, g.w * 2, g.h * 2, params=pose)
        strip = re.compile(r"<g[^>]*>")
        assert strip.sub("", a) == strip.sub("", b), name


def test_a_parent_draws_its_variants_by_a_pose():
    for parent, pose, variant in (("receptor", {"form": "y"}, "receptor_y"),
                                  ("coronavirus", {"form": "part"}, "virion_part"),
                                  ("lnp", {"form": "lipoplex"}, "lipid_particle"),
                                  ("dish", {"form": "cells"}, "dish_cells"),
                                  ("erlenmeyer", {"form": "capped"}, "shake_flask"),
                                  ("blastocyst", {"stage": "late"}, "late_blastocyst"),
                                  ("plant", {"form": "seedling"}, "seedling")):
        plain, posed = _svg(parent), _svg(parent, pose=pose)
        assert plain != posed, parent
        own = _svg(variant)
        # the variant's own shapes, set in the parent's box: as many of each kind
        for tag in ("<path", "<circle", "<ellipse"):
            assert posed.count(tag) == own.count(tag), (parent, tag)
    # a value that names no variant leaves the parent as it was
    assert _svg("plant", pose={"form": "tree"}) == _svg("plant")
    assert _svg("plant", pose={"stage": "seedling"}) != _svg("plant", pose={"form": "seedling"})


# ------------------------------------------------------------------ the new elements
def test_new_elements_draw_in_every_style_small_and_large():
    for name in NEW + FORMS:
        for st in S.STYLES:
            for size in (24, 90):
                svg = _valid(_svg(name, st, size))
                assert re.search(r"<(path|circle|ellipse|rect)", svg), (name, st, size)
        assert "Gradient" not in _svg(name, "flat"), name


def test_new_elements_are_clean_in_the_pool_audit():
    report = P.audit(list(NEW))
    assert all(not v for v in report.values()), report
    assert set(NEW) - {"epithelium"} <= set(P.offered())


def test_rich_differs_from_the_icon():
    for name in NEW:
        small = _svg(name, size=80, pose={"detail": "simple"})
        rich = _svg(name, size=80, pose={"detail": "rich"})
        assert small != rich, name
        assert len(rich) > len(small), name                 # more is drawn: filaments, lattice, organelles


def test_parts_recolour():
    cases = {
        "nuclear_envelope": ({"cargo": True}, ("outer", "inner", "lumen", "pore", "lamina", "cargo", "carrier")),
        "clathrin_pit": ({"stage": "budding"}, ("membrane", "coat", "cargo", "dynamin")),
        "alveolus": ({}, ("wall", "air", "capillary", "type1", "type2", "macrophage")),
        "junction": ({"type": "tight"}, ("membrane", "protein", "cytoplasm", "adaptor")),
        "synapse": ({}, ("presynaptic", "postsynaptic", "vesicles", "transmitter", "receptor", "mitochondria",
                         "density")),
    }
    for name, (pose, parts) in cases.items():
        assert set(parts) <= set(G.parts(name)), name
        for part in parts:
            svg = _svg(name, size=120, pose={**pose, "colors": {part: "#336699"}})
            assert "#336699" in svg, (name, part)
    for form, parts in (("columnar", ("cell", "nucleus", "basement", "microvilli", "mucus")),
                        ("pseudostratified", ("cilia",)), ("transitional", ("apical",))):
        for part in parts:
            svg = _svg("epithelium", size=120, pose={"form": form, "colors": {part: "#336699"}})
            assert "#336699" in svg, (form, part)
    assert "#336699" in _svg("junction", size=120, pose={"type": "gap", "colors": {"cargo": "#336699"}})


def test_stages_types_and_forms_each_draw_their_own():
    pits = {s: _svg("clathrin_pit", pose={"stage": s}) for s in ("pit", "budding", "vesicle")}
    assert len(set(pits.values())) == 3
    assert re.sub(r"<g[^>]*>", "", _svg("coated_vesicle")) == re.sub(r"<g[^>]*>", "", pits["vesicle"])
    assert _svg("junction", pose={"type": "tight"}) != _svg("junction", pose={"type": "gap"})
    forms = {f: _svg("epithelium", pose={"form": f}) for f in
             ("squamous", "cuboidal", "columnar", "pseudostratified", "stratified", "transitional")}
    assert len(set(forms.values())) == 6
    # the words a figure maker writes reach the form
    assert _svg("epithelium", pose={"form": "simple columnar epithelium"}) == forms["columnar"]
    assert _svg("epithelium", pose={"form": "urothelium"}) == forms["transitional"]
    two, five = _svg("nuclear_envelope", pose={"pores": 2}), _svg("nuclear_envelope", pose={"pores": 5})
    assert five.count("<path") > two.count("<path")
    assert _svg("synapse", pose={"release": False}) != _svg("synapse")


def test_the_epithelium_keeps_its_drawing_when_no_form_is_given():
    # five tall cells, each with its nucleus, as it has always been drawn at icon size
    svg = _svg("epithelium", size=24)
    assert svg.count("<path") == 5 and svg.count("<ellipse") == 5
    assert "villus" in G.GLYPHS and G.find("villus").name == "villus"


def test_names_a_model_would_try_reach_the_new_elements():
    for alias, name in (("nuclear pore", "nuclear_envelope"), ("NPC", "nuclear_envelope"),
                        ("nuclear envelope", "nuclear_envelope"), ("coated pit", "clathrin_pit"),
                        ("endocytosis", "clathrin_pit"), ("clathrin-coated vesicle", "coated_vesicle"),
                        ("alveoli", "alveolus"), ("air sac", "alveolus"),
                        ("simple columnar epithelium", "columnar_epithelium"),
                        ("stratified squamous epithelium", "stratified_epithelium"),
                        ("urothelium", "transitional_epithelium"), ("tight junction", "tight_junction"),
                        ("gap junction", "gap_junction"), ("chemical synapse", "synapse"),
                        ("synaptic cleft", "synapse")):
        assert G.nearest(alias) == name, (alias, G.nearest(alias))
    assert G.find("nucleus").name == "nucleus"


def test_the_anchoring_junctions_adherens_and_desmosome():
    kinds = ("tight", "gap", "adherens", "desmosome")
    drawn = {k: _valid(_svg("junction", pose={"type": k})) for k in kinds}
    assert len(set(drawn.values())) == 4                                   # each type its own drawing
    for k in ("adherens", "desmosome"):
        for style in S.STYLES:
            for size in (24, 90):
                svg = _valid(_svg("junction", style, size, {"type": k}))
                assert "nan" not in svg.lower(), (k, style, size)
        assert _svg("junction", size=90, pose={"type": k}) != _svg("junction", size=24, pose={"type": k})
    # the parts of each: the desmosome's plaque and keratin, the adherens junction's catenins and actin
    for k, part in (("desmosome", "plaque"), ("desmosome", "filament"), ("adherens", "adaptor"),
                    ("adherens", "filament"), ("adherens", "protein")):
        assert "#13579B" in _svg("junction", pose={"type": k, "colors": {part: "#13579B"}}).upper(), (k, part)
    # found by the names a model would try, drawn as the junction with that type
    for words, name in (("adherens junction", "adherens_junction"), ("zonula adherens", "adherens_junction"),
                        ("desmosome", "desmosome"), ("macula adherens", "desmosome"), ("cadherin", "adherens_junction")):
        assert G.find(words).name == name, words
    def body(svg):                                                          # (the wrapper names the element)
        return svg.split(">", 1)[1]
    assert body(_svg("desmosome")) == body(_svg("junction", pose={"type": "desmosome"}))
    assert T.FORM["adherens_junction"] == "junction" and T.FORM["desmosome"] == "junction"
