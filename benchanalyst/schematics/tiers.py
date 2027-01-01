"""Which elements are offered first.

The pool keeps every element it ever had, so old figures still draw, but not every element is offered: clip-art that
good figures do not use (buildings, phones, road signs) is kept out of the model guide and the picker ("extra"), and
an element that is a version of another (a mouse with its liver shown, a plate drawn tilted) is listed as a variant
of it. An element its parent already draws with a pose the guide names (a mitochondrion with {"cristae": true}) is a
form of the parent: it still draws by its name, but only the parent is offered. A parent in POSED also draws its
variants by a pose ({"form": "capped"} on erlenmeyer draws shake_flask in its box). glyphs imports this module at the
end and records the tier in each element's extra.

Merged here (and why):
    plant_juvenile, plant_rosette, plant_flowering, plant_bushy   plant {"stage": ..., "detail": true}, the same drawing
    rosette, flowering_plant                                      plant {"stage": "rosette" | "flowering"}, the same
    mitochondrion_cristae, mitochondrion_damaged                  mitochondrion {"cristae" | "damaged": true}, the same
    dna_upright, dna_ribbon                                       dna {"upright": true} | {"style": "ribbon"}, the same
    proteasome_active                                             proteasome {"caps", "bound", "debris"}, the same
    tube_beads                                                    tube_round {"beads": true, "liquid": false}, the same
    sorter_side, bone_shaft                                       sorter {"view": "side"}, bone_cut {"view": "shaft"}
    receptor_y          a receptor (a small Y); receptor {"form": "y"}
    virion_part         a part of the enveloped virus drawn for a key; coronavirus {"form": "part"}
    lipid_particle      a lipid particle carrying nucleic acid; lnp {"form": "lipoplex"}
    dish_cells          a culture dish with cells; dish {"form": "cells"}
    shake_flask         an Erlenmeyer flask with a cap; erlenmeyer {"form": "capped"}
    early_blastocyst, late_blastocyst   a blastocyst at a stage; blastocyst {"stage": "early" | "late"}
    seedling            plant {"form": "seedling"}
    embryo_upright, embryo_turned       drawn by headfold_embryo {"form": "upright" | "turned"}: its variants, not
                                        the curled mid-gestation embryo's
"""

import re

from . import glyphs as G

# drawable, but not offered: not the manner of a good figure
EXTRA = frozenset({
    "bluetooth_chip", "bolt", "building", "camera", "computer", "contact_map", "drug_bundle", "ex_utero_device",
    "family", "helix_reads", "hospital", "house", "light", "neural_net", "phone", "pictogram", "pool_box",
    "radar_chart", "roller_culture", "sign_bluetooth", "sign_home", "sign_train", "sign_work", "skyline", "speaker",
    "stop_sign", "train", "uv_bolt", "vignette",
})

# a form of another element, the same drawing as the parent with a pose the guide names: found by name, not offered
# (gapart adds its own forms: the epithelium's forms, the two junctions, the coated vesicle)
FORM = {
    "plant_juvenile": "plant", "plant_rosette": "plant", "plant_flowering": "plant", "plant_bushy": "plant",
    "rosette": "plant", "flowering_plant": "plant", "mitochondrion_cristae": "mitochondrion",
    "mitochondrion_damaged": "mitochondrion", "dna_upright": "dna", "dna_ribbon": "dna",
    "proteasome_active": "proteasome", "tube_beads": "tube_round", "sorter_side": "sorter", "bone_shaft": "bone_cut",
    "squamous_epithelium": "epithelium", "cuboidal_epithelium": "epithelium", "columnar_epithelium": "epithelium",
    "pseudostratified_epithelium": "epithelium", "stratified_epithelium": "epithelium",
    "transitional_epithelium": "epithelium", "tight_junction": "junction", "gap_junction": "junction",
    "adherens_junction": "junction", "desmosome": "junction",
    "coated_vesicle": "clathrin_pit",
}

# a version of another element: offered after its parent
VARIANT = {
    "adult": "human", "bone_cut": "bone", "bone_marrow": "bone", "bone_shaft": "bone", "brain_slice": "brain",
    "cell_blob": "cell", "child": "human", "chromosome_loop": "chromosome", "clock_face": "clock",
    "column_tall": "column", "culture_tube": "tube", "disc": "cell", "dna_ribbon": "dna", "dna_upright": "dna",
    "embryo_turned": "headfold_embryo", "embryo_upright": "headfold_embryo", "epithelium_section": "epithelium",
    "flowering_plant": "plant", "human_female": "human", "macrophage_ruffled": "macrophage",
    "micrograph_pair": "micrograph", "mitochondrion_cristae": "mitochondrion",
    "mitochondrion_damaged": "mitochondrion", "mouse_brain": "brain", "mouse_cns": "mouse", "mouse_gut": "mouse",
    "mouse_heart": "mouse", "mouse_liver": "mouse", "mouse_lung": "mouse", "mouse_spleen": "mouse",
    "mouse_tumour": "mouse", "part_cup": "protein", "part_lobe": "protein", "part_wedge": "protein",
    "person_flat": "human", "plant_bushy": "plant", "plant_flowering": "plant", "plant_juvenile": "plant",
    "plant_rosette": "plant", "plasmid_ring": "plasmid", "plate_3d": "well_plate", "plate_tilted": "well_plate",
    "proteasome_active": "proteasome", "protein_lobed": "protein", "protein_part": "protein", "rat_hunched": "rat",
    "receptor_dimer": "receptor", "rna_duplex_hairpin": "rna_duplex", "rosette": "plant", "round_cell": "cell",
    "scatter_pair": "scatter_plot", "seedling": "plant", "shaker_3d": "shaker", "sorter_side": "sorter",
    "stimulus": "bolt", "syringe_tilted": "syringe", "te_excised": "te_duplex", "te_excised_wide": "te_excised",
    "te_fork": "te_duplex", "te_fork_wide": "te_fork", "tube_beads": "tube", "tube_round": "tube",
    "virus_mix": "virus", "well_tapered": "well", "zebrafish_larva": "zebrafish",
    "receptor_y": "receptor", "virion_part": "coronavirus", "lipid_particle": "lnp", "dish_cells": "dish",
    "shake_flask": "erlenmeyer", "early_blastocyst": "blastocyst", "late_blastocyst": "blastocyst",
}
for _n in FORM:
    VARIANT.pop(_n, None)

# a parent that draws a variant by a pose: parent -> (pose keys, {value: variant})
POSED = {
    "receptor": (("form",), {"y": "receptor_y", "small": "receptor_y", "smally": "receptor_y"}),
    "coronavirus": (("form",), {"part": "virion_part", "key": "virion_part", "mark": "virion_part"}),
    "lnp": (("form",), {"lipoplex": "lipid_particle", "complex": "lipid_particle", "cluster": "lipid_particle"}),
    "dish": (("form",), {"cells": "dish_cells", "withcells": "dish_cells", "angled": "dish_cells"}),
    "erlenmeyer": (("form",), {"capped": "shake_flask", "cap": "shake_flask", "shake": "shake_flask"}),
    "blastocyst": (("stage", "form"), {"early": "early_blastocyst", "cavitating": "early_blastocyst",
                                       "late": "late_blastocyst", "expanded": "late_blastocyst",
                                       "hatching": "late_blastocyst"}),
    "plant": (("form",), {"seedling": "seedling", "sprout": "seedling"}),
}


def tier(name):
    """"core", "variant" or "extra" (a form of its parent is not offered either)."""
    return "extra" if name in EXTRA or name in FORM else "variant" if name in VARIANT else "core"


def _key(v):
    return re.sub(r"[^a-z0-9]", "", str(v or "").lower())


def _posed(parent, keys, table):
    """The parent's drawing, or, when the pose names one of its variants, that variant set whole in its box."""
    def run(p):
        for k in keys:
            name = table.get(_key(p.p.get(k)))
            if name:
                g = G.GLYPHS[name]
                q = G._inset(p, g.w, g.h)
                q.p = {a: b for a, b in p.p.items() if a != k}
                return g.draw(q)
        return parent(p)
    return run


for _n, (_keys, _table) in POSED.items():
    G.GLYPHS[_n].draw = _posed(G.GLYPHS[_n].draw, _keys, _table)

for _n, _g in G.GLYPHS.items():
    _g.extra["tier"] = tier(_n)
    if _n in VARIANT or _n in FORM:
        _g.extra["parent"] = VARIANT.get(_n) or FORM[_n]
