"""Which elements are offered first.

The pool keeps every element it ever had, so old figures still draw, but not every element is offered: clip-art that
good figures do not use (buildings, phones, road signs) is kept out of the model guide and the picker ("extra"), and
an element that is a version of another (a mouse with its liver shown, a plate drawn tilted) is listed as a variant
of it. glyphs imports this module at the end and records the tier in each element's extra.
"""

from . import glyphs as G

# drawable, but not offered: not the manner of a good figure
EXTRA = frozenset({
    "bluetooth_chip", "bolt", "building", "camera", "computer", "contact_map", "drug_bundle", "ex_utero_device",
    "family", "helix_reads", "hospital", "house", "light", "neural_net", "phone", "pictogram", "pool_box",
    "radar_chart", "roller_culture", "sign_bluetooth", "sign_home", "sign_train", "sign_work", "skyline", "speaker",
    "stop_sign", "train", "uv_bolt", "vignette",
})

# a version of another element: offered after its parent
VARIANT = {
    "adult": "human", "bone_cut": "bone", "bone_marrow": "bone", "bone_shaft": "bone", "brain_slice": "brain",
    "cell_blob": "cell", "child": "human", "chromosome_loop": "chromosome", "clock_face": "clock",
    "column_tall": "column", "culture_tube": "tube", "disc": "cell", "dna_ribbon": "dna", "dna_upright": "dna",
    "embryo_turned": "embryo", "embryo_upright": "embryo", "epithelium_section": "epithelium",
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
}


def tier(name):
    """"core", "variant" or "extra"."""
    return "extra" if name in EXTRA else "variant" if name in VARIANT else "core"


for _n, _g in G.GLYPHS.items():
    _g.extra["tier"] = tier(_n)
    if _n in VARIANT:
        _g.extra["parent"] = VARIANT[_n]
