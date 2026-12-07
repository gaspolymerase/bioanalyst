"""Matching names to standard IDs so results from different assays line up.

Flow panels say "Ly65/Mac1 PE", an IHC sheet says "CD11b", scRNA says
"Itgam": all three are the gene ITGAM. Cell types map to Cell Ontology (CL)
IDs, brain regions to UBERON. The built-in table covers common immunology
and neuroscience markers; a lab adds its own entries in
<kb dir>/synonyms.yaml (same shape as ENTRIES: id, label, type, synonyms).

Unmatched names are kept as free-text entities (type "unmatched") so nothing
is lost, and the knowledge base reports them.
"""

import re
from pathlib import Path

FLUOROCHROMES = {"fitc", "pe", "apc", "percp", "cy5", "cy55", "cy7", "pecy7", "apccy7", "pacificblue",
                 "bv421", "bv510", "bv605", "bv650", "bv711", "bv786", "af488", "af647", "af594",
                 "alexa488", "alexa647", "alexafluor488", "alexafluor647", "pi", "dapi", "buv395", "buv737",
                 "percpcy55", "pedazzle594", "efluor450", "v450", "v500", "h", "a", "w"}

# (id, label, type, synonyms)
ENTRIES = [
    # genes / proteins (HGNC symbol as id; mouse symbols match case-insensitively)
    ("PTPRC", "CD45 (PTPRC)", "gene", ["CD45", "Ly5", "LCA"]),
    ("PTPRC:Ly5.1", "CD45.1 (Ly5.1, donor allele in B6.SJL transplants)", "gene_allele", ["CD45.1", "Ly5.1"]),
    ("PTPRC:Ly5.2", "CD45.2 (Ly5.2)", "gene_allele", ["CD45.2", "Ly5.2"]),
    ("ITGAM", "CD11b / Mac-1 (ITGAM)", "gene", ["CD11b", "Mac1", "Mac-1", "Ly65/Mac1", "Ly65", "ITGAM"]),
    ("CD3E", "CD3 (CD3E)", "gene", ["CD3", "CD3e"]),
    ("CD4", "CD4", "gene", ["CD4"]),
    ("CD8A", "CD8 (CD8A)", "gene", ["CD8", "CD8a"]),
    ("CD19", "CD19", "gene", ["CD19"]),
    ("MS4A1", "CD20 (MS4A1)", "gene", ["CD20"]),
    ("CD14", "CD14", "gene", ["CD14"]),
    ("FCGR3A", "CD16 (FCGR3A)", "gene", ["CD16", "Fcgr3"]),
    ("NCAM1", "CD56 (NCAM1)", "gene", ["CD56"]),
    ("ITGAX", "CD11c (ITGAX)", "gene", ["CD11c"]),
    ("ADGRE1", "F4/80 (ADGRE1)", "gene", ["F4/80", "Emr1"]),
    ("LY6G", "Ly6G", "gene", ["Ly-6G", "Gr1", "Gr-1"]),
    ("LY6C1", "Ly6C", "gene", ["Ly-6C"]),
    ("KIT", "c-Kit / CD117 (KIT)", "gene", ["c-Kit", "CD117"]),
    ("LY6A", "Sca-1 (LY6A)", "gene", ["Sca1", "Sca-1"]),
    ("FOXP3", "FOXP3", "gene", ["Foxp3"]),
    ("IL2RA", "CD25 (IL2RA)", "gene", ["CD25"]),
    ("MKI67", "Ki-67 (MKI67)", "gene", ["Ki67", "Ki-67"]),
    ("IL6", "IL-6", "gene", ["IL-6", "interleukin 6"]),
    ("TNF", "TNF-alpha", "gene", ["TNF-a", "TNF-alpha", "TNFa", "TNF-α"]),
    ("IFNG", "IFN-gamma", "gene", ["IFN-g", "IFNg", "IFN-gamma", "IFN-γ"]),
    ("IL1B", "IL-1beta", "gene", ["IL-1b", "IL1b", "IL-1beta", "IL-1β"]),
    ("IL10", "IL-10", "gene", ["IL-10"]),
    ("CXCL8", "IL-8 (CXCL8)", "gene", ["IL-8", "IL8"]),
    ("RBFOX3", "NeuN (RBFOX3)", "gene", ["NeuN"]),
    ("AIF1", "IBA1 (AIF1)", "gene", ["Iba1", "Iba-1"]),
    ("GFAP", "GFAP", "gene", ["GFAP"]),
    ("OLIG2", "OLIG2", "gene", ["Olig2"]),
    ("MBP", "MBP", "gene", ["MBP"]),
    ("TMEM119", "TMEM119", "gene", ["TMEM119"]),
    ("APP:abeta", "amyloid beta (APP)", "gene_product", ["Abeta", "Aβ", "A-beta", "amyloid beta", "6E10", "4G8"]),
    ("MAPT:phospho", "phospho-tau (MAPT)", "gene_product", ["pTau", "p-tau", "phospho-tau", "AT8"]),
    ("MAPT", "tau (MAPT)", "gene", ["tau"]),
    ("SNCA", "alpha-synuclein (SNCA)", "gene", ["alpha-synuclein", "α-synuclein"]),
    ("ACTB", "beta-actin (ACTB)", "gene", ["beta-actin", "β-actin", "actin"]),
    ("GAPDH", "GAPDH", "gene", ["GAPDH"]),
    ("TUBB", "beta-tubulin", "gene", ["tubulin", "beta-tubulin"]),
    # cell types (Cell Ontology)
    ("CL:0000738", "leukocyte", "cell_type", ["leukocytes", "white blood cell", "CD45+ cells"]),
    ("CL:0000084", "T cell", "cell_type", ["T cells", "T lymphocyte", "CD3+ T cell"]),
    ("CL:0000624", "CD4-positive T cell", "cell_type", ["CD4 T cell", "CD4+ T cells", "helper T cell"]),
    ("CL:0000625", "CD8-positive T cell", "cell_type", ["CD8 T cell", "CD8+ T cells", "cytotoxic T cell"]),
    ("CL:0000815", "regulatory T cell", "cell_type", ["Treg", "Tregs"]),
    ("CL:0000236", "B cell", "cell_type", ["B cells", "B lymphocyte"]),
    ("CL:0000623", "natural killer cell", "cell_type", ["NK cell", "NK cells"]),
    ("CL:0000576", "monocyte", "cell_type", ["monocytes"]),
    ("CL:0000235", "macrophage", "cell_type", ["macrophages"]),
    ("CL:0000775", "neutrophil", "cell_type", ["neutrophils", "granulocyte"]),
    ("CL:0000451", "dendritic cell", "cell_type", ["DC", "dendritic cells"]),
    ("CL:0000763", "myeloid cell", "cell_type", ["myeloid", "myeloid cells", "Mac1+ cells"]),
    ("CL:0000037", "hematopoietic stem cell", "cell_type", ["HSC", "HSCs"]),
    ("CL:0000540", "neuron", "cell_type", ["neurons"]),
    ("CL:0000679", "glutamatergic neuron", "cell_type", ["excitatory neuron", "excitatory neurons"]),
    ("CL:0000617", "GABAergic neuron", "cell_type", ["inhibitory neuron", "inhibitory neurons", "interneuron"]),
    ("CL:0000127", "astrocyte", "cell_type", ["astrocytes"]),
    ("CL:0000129", "microglial cell", "cell_type", ["microglia"]),
    ("CL:0000128", "oligodendrocyte", "cell_type", ["oligodendrocytes", "oligo"]),
    ("CL:0002453", "oligodendrocyte precursor cell", "cell_type", ["OPC", "OPCs"]),
    ("CL:0000115", "endothelial cell", "cell_type", ["endothelial", "endothelial cells"]),
    ("CL:0000669", "pericyte", "cell_type", ["pericytes"]),
    ("CL:0000057", "fibroblast", "cell_type", ["fibroblasts"]),
    ("CL:0000066", "epithelial cell", "cell_type", ["epithelial cells"]),
    # brain regions (UBERON)
    ("UBERON:0000955", "brain", "region", ["whole brain"]),
    ("UBERON:0000956", "cerebral cortex", "region", ["cortex", "neocortex"]),
    ("UBERON:0002771", "middle temporal gyrus", "region", ["MTG"]),
    ("UBERON:0000451", "prefrontal cortex", "region", ["PFC"]),
    ("UBERON:0002421", "hippocampus", "region", ["hippocampal formation", "HPC"]),
    ("UBERON:0002435", "striatum", "region", ["caudate putamen", "CPu"]),
    ("UBERON:0001897", "thalamus", "region", ["thalamus"]),
    ("UBERON:0002037", "cerebellum", "region", ["cerebellum"]),
    ("UBERON:0002264", "olfactory bulb", "region", ["OB"]),
    ("UBERON:0002298", "brainstem", "region", ["brain stem"]),
    ("UBERON:0002240", "spinal cord", "region", ["spinal cord"]),
    # tissues
    ("UBERON:0002371", "bone marrow", "tissue", ["BM", "marrow"]),
    ("UBERON:0002106", "spleen", "tissue", ["spleen"]),
    ("UBERON:0000178", "blood", "tissue", ["peripheral blood", "PBMC", "whole blood"]),
    ("UBERON:0001977", "serum", "tissue", ["serum"]),
    ("UBERON:0001969", "plasma", "tissue", ["blood plasma"]),
]


def norm_key(s: str) -> str:
    """Lowercase alphanumerics; Greek letters spelled out; '+'/'-' kept off."""
    s = str(s).replace("α", "a").replace("β", "b").replace("γ", "g").replace("Aβ", "abeta")
    return re.sub(r"[^a-z0-9]", "", s.lower())


class Ontology:
    def __init__(self, extra_path: Path | None = None):
        self.by_key: dict[str, tuple] = {}
        self.entries = {}
        rows = list(ENTRIES)
        if extra_path and Path(extra_path).exists():
            import yaml
            for e in yaml.safe_load(Path(extra_path).read_text()) or []:
                rows.append((e["id"], e.get("label", e["id"]), e.get("type", "gene"), e.get("synonyms", [])))
        for eid, label, typ, syns in rows:
            self.entries[eid] = {"id": eid, "label": label, "type": typ}
            for s in [eid.split(":")[0] if typ == "gene" else eid, label, *syns]:
                self.by_key.setdefault(norm_key(s), (eid, label, typ))
            if typ == "gene":
                self.by_key[norm_key(eid)] = (eid, label, typ)

    def match(self, name: str):
        """Return {id, label, type} for a name, stripping fluorochromes and +/- signs; None if unknown."""
        if not name:
            return None
        raw = str(name).strip()
        cands = [raw, re.sub(r"[+\-]+$", "", raw)]
        words = re.split(r"[\s_]+", raw)
        kept = [w for w in words if norm_key(w) not in FLUOROCHROMES]
        if kept and kept != words:
            cands.append(" ".join(kept))
        for c in cands:
            hit = self.by_key.get(norm_key(c))
            if hit:
                return {"id": hit[0], "label": hit[1], "type": hit[2]}
        # mouse gene symbols are capitalized versions of human ones (Itgam ~ ITGAM)
        up = raw.upper()
        if up in self.entries:
            e = self.entries[up]
            return dict(e)
        return None

    def match_all(self, text: str):
        """Every known entity mentioned in a free-text string (population or metric names)."""
        out, seen = [], set()
        tokens = re.split(r"[\s,;()]+|(?<=[a-z0-9])_(?=[a-z])", str(text))
        for t in tokens:
            t = t.strip()
            if not t:
                continue
            for piece in {t, re.sub(r"(pos|neg|\+|-)$", "", t, flags=re.I)}:
                m = self.match(piece)
                if m and m["id"] not in seen:
                    seen.add(m["id"])
                    out.append(m)
        return out
