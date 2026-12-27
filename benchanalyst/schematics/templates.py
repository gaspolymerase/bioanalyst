"""Starter schematics: one or more per kind, each a complete spec to open, restyle and edit. They double as the
examples a model sees (spec.EXAMPLES) and as the test set of the layouts."""

from .spec import EXAMPLES

TEMPLATES = [
    {"id": "exp-invivo", "kind": "experiment", "name": "In vivo treatment study",
     "use": "Mice, groups, injections and a treatment window on a timeline, readouts at the end",
     "spec": EXAMPLES["experiment"]},
    {"id": "exp-diet", "kind": "experiment", "name": "Diet and inhibitor, by group",
     "use": "Treatments that differ between groups drawn as bars in each group's row",
     "spec": {"kind": "experiment", "subjects": {"glyph": "mouse", "label": "Apoe-/- mice", "n": "n = 12 per group"},
              "groups": [{"id": "chow", "label": "Chow"}, {"id": "wd", "label": "Western diet"},
                         {"id": "wdx", "label": "Western diet + inhibitor"}],
              "timeline": {"unit": "week", "events": [
                  {"t": 0, "label": "Diet start"}, {"t": 0, "t_end": 12, "label": "Western diet", "groups": ["wd", "wdx"]},
                  {"t": 4, "t_end": 12, "label": "Inhibitor in water", "groups": ["wdx"]},
                  {"t": 6, "label": "Blood draw", "glyph": "syringe"},
                  {"t": 12, "label": "Aortas harvested", "glyph": "scissors"}]},
              "readouts": [{"label": "Plaque area", "glyph": "microscope"}, {"label": "Plasma lipids", "glyph": "bar_chart"}]}},
    {"id": "exp-screen", "kind": "experiment", "name": "Pooled CRISPR screen",
     "use": "An in vitro workflow as numbered steps, left to right",
     "spec": {"kind": "experiment", "subjects": {"glyph": "cell", "label": "A549 cells"},
              "steps": [{"label": "Lentiviral sgRNA library", "glyph": "virus", "detail": "MOI 0.3"},
                        {"label": "Puromycin selection", "glyph": "dish", "detail": "7 days"},
                        {"label": "Drug or vehicle", "glyph": "flask", "detail": "14 days"},
                        {"label": "Genomic DNA", "glyph": "tube"}, {"label": "PCR of sgRNAs", "glyph": "gel"},
                        {"label": "Sequencing", "glyph": "sequencer"}],
              "readouts": [{"label": "Guide enrichment", "glyph": "scatter_plot"}, {"label": "Hit genes", "glyph": "bar_chart"}]}},
    {"id": "exp-patients", "kind": "experiment", "name": "Patient cohort to single-cell atlas",
     "use": "Donors, sampling and an omics pipeline",
     "spec": {"kind": "experiment", "subjects": {"glyph": "human", "label": "Patients with IBD", "n": "n = 24"},
              "groups": [{"label": "Healthy"}, {"label": "Crohn's disease"}, {"label": "Ulcerative colitis"}],
              "steps": [{"label": "Colon biopsy", "glyph": "intestine"}, {"label": "Dissociation", "glyph": "tube"},
                        {"label": "10x scRNA-seq", "glyph": "sequencer"}],
              "readouts": [{"label": "Cell atlas", "glyph": "umap"}, {"label": "Composition", "glyph": "bar_chart"}]}},
    {"id": "seq-aav", "kind": "sequence", "name": "Construct and protein domains",
     "use": "An AAV cassette in SBOL Visual, and a protein's domains with mutations and modifications",
     "spec": EXAMPLES["sequence"]},
    {"id": "seq-knockin", "kind": "sequence", "name": "CRISPR knock-in",
     "use": "A gene's exons with guides, the donor and the targeted sequence",
     "spec": {"kind": "sequence", "tracks": [
         {"type": "gene", "label": "Tp53", "length": 12000, "strand": "+",
          "exons": [[0, 250, "utr"], [250, 420], [2100, 2300], [3800, 4100], [5200, 5350], [7000, 7400], [9100, 9300],
                    [11000, 11400], [11400, 12000, "utr"]],
          "sites": [{"at": 3950, "label": "sgRNA-1", "kind": "guide"}, {"at": 7200, "label": "sgRNA-2", "kind": "guide"},
                    {"at": 2200, "label": "F primer", "kind": "primer"}]},
         {"type": "construct", "label": "Donor", "parts": [
             {"type": "recombination_site", "label": "loxP"}, {"type": "promoter", "label": "PGK"},
             {"type": "cds", "label": "PuroR", "color": "orange"}, {"type": "polyA"},
             {"type": "recombination_site", "label": "loxP"}, {"type": "cds", "label": "mScarlet", "color": "red"}]},
         {"type": "residues", "label": "Exon 5",
          "sequence": "TACTCCCCTGCCCTCAACAAGATGTTTTGCCAACTGGCCAAGACCTGCCCTGTGCAGCTGTGGGTTGATTCCACACCCCCGCCCGGCACCCGCG",
          "start": 12, "highlights": [{"start": 40, "end": 59, "label": "sgRNA-1"}, {"start": 60, "end": 62, "label": "PAM"}]}]}},
    {"id": "seq-circuit", "kind": "sequence", "name": "Genetic circuit",
     "use": "An inducible expression circuit with an operator and a repressor",
     "spec": {"kind": "sequence", "tracks": [
         {"type": "construct", "label": "Sensor", "parts": [
             {"type": "promoter", "label": "pConst"}, {"type": "rbs"}, {"type": "cds", "label": "TetR", "color": "purple"},
             {"type": "terminator"}]},
         {"type": "construct", "label": "Reporter", "parts": [
             {"type": "promoter", "label": "pTet"}, {"type": "operator", "label": "tetO"}, {"type": "rbs"},
             {"type": "cds", "label": "GFP", "color": "green"}, {"type": "terminator"}]}]}},
    {"id": "model-il6", "kind": "model", "name": "Signalling pathway in a cell",
     "use": "Ligand, receptor, kinase, transcription factor and target gene across the compartments",
     "spec": EXAMPLES["model"]},
    {"id": "model-mtor", "kind": "model", "name": "Nutrient sensing and autophagy",
     "use": "Lysosome and nucleus as compartments, an inhibition and a proposed feedback",
     "spec": {"kind": "model", "layout": "cell",
              "compartments": [{"type": "extracellular"}, {"type": "membrane"}, {"type": "cytoplasm"},
                               {"type": "lysosome", "label": "Lysosome surface"}, {"type": "nucleus"}],
              "entities": [
                  {"id": "AA", "label": "Amino acids", "glyph": "small_molecule", "in": "extracellular"},
                  {"id": "SLC", "label": "SLC38A9", "glyph": "transporter", "in": "membrane"},
                  {"id": "RAG", "label": "Rag GTPases", "glyph": "protein_complex", "in": "lysosome"},
                  {"id": "MTOR", "label": "mTORC1", "glyph": "kinase", "in": "lysosome", "highlight": True},
                  {"id": "ULK", "label": "ULK1", "glyph": "kinase", "in": "cytoplasm"},
                  {"id": "TFEB", "label": "TFEB", "glyph": "tf", "in": "cytoplasm", "state": ["P"]},
                  {"id": "AUTO", "label": "Autophagy", "glyph": "autophagosome", "in": "cytoplasm"},
                  {"id": "CLEAR", "label": "CLEAR genes", "glyph": "dna", "in": "nucleus"}],
              "relations": [
                  {"from": "AA", "to": "SLC", "type": "binds"}, {"from": "SLC", "to": "RAG", "type": "activates"},
                  {"from": "RAG", "to": "MTOR", "type": "recruits"}, {"from": "MTOR", "to": "ULK", "type": "inhibits"},
                  {"from": "MTOR", "to": "TFEB", "type": "phosphorylates"}, {"from": "ULK", "to": "AUTO", "type": "activates"},
                  {"from": "TFEB", "to": "CLEAR", "type": "translocates"},
                  {"from": "CLEAR", "to": "AUTO", "type": "activates", "hypothesis": True, "label": "proposed"}]}},
    {"id": "model-cells", "kind": "model", "name": "Cell-cell communication",
     "use": "A conceptual model between cell types as a flow",
     "spec": {"kind": "model", "layout": "flow",
              "compartments": [{"id": "tumour", "type": "region", "label": "Tumour"}, {"id": "immune", "type": "region", "label": "Immune"}],
              "entities": [
                  {"id": "tc", "label": "Tumour cell", "glyph": "cancer_cell", "in": "tumour"},
                  {"id": "pdl1", "label": "PD-L1", "glyph": "protein", "in": "tumour"},
                  {"id": "t", "label": "CD8 T cell", "glyph": "t_cell", "in": "immune"},
                  {"id": "ab", "label": "Anti-PD-1", "glyph": "antibody"},
                  {"id": "kill", "label": "Killing", "glyph": "box", "color": "accent"}],
              "relations": [
                  {"from": "tc", "to": "pdl1", "type": "expresses"}, {"from": "pdl1", "to": "t", "type": "inhibits"},
                  {"from": "ab", "to": "t", "type": "activates", "label": "releases brake"},
                  {"from": "t", "to": "kill", "type": "activates"}]}},
    {"id": "concept-conjecture", "kind": "concept", "name": "Conjecture",
     "use": "A claim as stage cards, what is shown and what is proposed framed apart, with the take-home line",
     "spec": dict(EXAMPLES["concept"], style="conjecture")},
    {"id": "concept-abstract", "kind": "concept", "name": "Graphical abstract",
     "use": "Model system, intervention, readout and finding as four cards with a conclusion",
     "spec": {"kind": "concept", "title": "Graphical abstract", "style": "cell",
              "stages": [
                  {"title": "Model", "glyph": "mouse", "caption": "Aged mice"},
                  {"title": "Intervention", "glyph": "drug", "caption": "Daily oral compound, 4 weeks"},
                  {"title": "Readouts", "glyphs": ["umap", "line_plot"], "caption": "scRNA-seq of muscle, grip strength"},
                  {"title": "Finding", "glyph": "stem_cell", "caption": "Satellite cells re-enter the cycle"}],
              "links": [{"from": "Model", "to": "Intervention"}, {"from": "Intervention", "to": "Readouts", "label": "4 wk"},
                        {"from": "Readouts", "to": "Finding"}],
              "conclusion": "The compound restores muscle stem-cell function in aged mice"}},
    {"id": "concept-study", "kind": "concept", "name": "Study overview",
     "use": "Cohort into two arms of analysis that meet in one result, in two phases",
     "spec": {"kind": "concept", "title": "Study overview", "style": "nature",
              "stages": [
                  {"id": "c", "title": "Cohort", "glyph": "human", "caption": "1,200 donors", "items": ["Blood", "Biopsy"]},
                  {"id": "g", "title": "Genomics", "glyph": "dna", "caption": "Whole-genome sequencing"},
                  {"id": "s", "title": "Single cell", "glyph": "umap", "caption": "scRNA-seq of biopsies"},
                  {"id": "i", "title": "Integration", "glyph": "computer", "caption": "eQTL mapping by cell type"},
                  {"id": "v", "title": "Validation", "glyph": "well_plate", "caption": "CRISPR screen in organoids"}],
              "links": [{"from": "c", "to": "g"}, {"from": "c", "to": "s"}, {"from": "g", "to": "i"},
                        {"from": "s", "to": "i"}, {"from": "i", "to": "v", "label": "top hits"}],
              "phases": [{"title": "Discovery", "stages": ["c", "g", "s", "i"]}, {"title": "Validation", "stages": ["v"]}]}},
]


def get(tid):
    return next((t for t in TEMPLATES if t["id"] == tid), None)


def public():
    return [{k: t[k] for k in ("id", "kind", "name", "use")} for t in TEMPLATES]
