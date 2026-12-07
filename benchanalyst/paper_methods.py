"""Read a paper's methods for the parameters an analysis needs, and its text for the numbers it reports.

Rule-based on purpose: every value comes with the sentence it was read from, so the scientist checks it against the
paper before anything runs (the reproduction page shows each quote beside its value). Nothing here guesses a value
the paper does not state; a parameter the paper leaves out stays at BenchAnalyst's default and is listed as such.

    scrna_parameters(sections) -> [{key, value, setting, quote, section, how}]      (the analysis parameters)
    scrna_methods(sections) -> [{what, value, quote, section, supported, note}]      (tools named: integration, ...)
    claims(sections) -> [{what, value, quote, section}]                              (numbers the paper reports)

`sections` is connectors.literature.parse_jats(...)["sections"] (or any [{title, kind, text}]).
"""

import re

NUM = r"(\d{1,3}(?:[,  ]\d{3})+|\d+(?:\.\d+)?)"
REMOVE = re.compile(r"\b(remov|exclud|discard|filter(?:ed)? out|filtered|eliminat|drop|omit|reject)", re.I)
KEEP = re.compile(r"\b(retain|kept|keep|includ|select|pass|only cells|considered|required|requiring|with at least)", re.I)
SC_WORDS = re.compile(r"single[- ](cell|nucle)|scRNA|snRNA|10x|Chromium|Seurat|Scanpy|Cell ?Ranger|UMI|barcode|droplet", re.I)


def _n(s):
    return float(re.sub(r"[,  ]", "", s))


def _int_or_float(v):
    return int(v) if float(v).is_integer() else float(v)


def sentences(text):
    """Sentences, keeping decimals, 'e.g.' and 'vs.' together."""
    t = re.sub(r"\s+", " ", text or "")
    t = re.sub(r"\b(e\.g|i\.e|vs|approx|ca|Fig|Figs|Ref|Supplementary Fig|Extended Data Fig|et al)\.", lambda m: m.group(0).replace(".", "․"), t)
    parts = re.split(r"(?<=[.;!?])\s+(?=[A-Z(\[])", t)
    return [p.replace("․", ".").strip() for p in parts if p.strip()]


RNA_TITLE = re.compile(r"sc ?RNA|sn ?RNA|single[- ](cell|nucle\w*)[^/]*RNA|RNA[- ]seq|transcriptom|single[- ]cell (data|analysis)", re.I)
OTHER_TITLE = re.compile(r"ATAC|spatial|Visium|Slide-seq|MERFISH|mouse|murine|\bmice\b|zebrafish|\brat\b|organoid|CITE|ADT|"
                         r"TCR|BCR|V\(D\)J|imaging|histolog|immunostain|smFISH|in situ|proteom|methylat|bulk", re.I)


SUB_TITLE = re.compile(r"sub-?cluster|subset|re-?cluster|integration of|cell[- ]type[- ]specific", re.I)


def _scrna_sections(sections):
    """The methods paragraphs about the single-cell RNA analysis: sections naming scRNA/snRNA first; sections about
    another analysis in the same paper (snATAC, spatial, a mouse experiment, ...) are left out when others remain."""
    meth = [s for s in sections if s.get("kind") == "methods"]
    sc = [s for s in meth if SC_WORDS.search(s.get("title", "") + " " + s.get("text", "")[:4000])]
    pool = sc or meth or [s for s in sections if s.get("kind") in ("other", "results")]
    other = [s for s in pool if OTHER_TITLE.search(s.get("title", "")) or SUB_TITLE.search(s.get("title", ""))]
    keep = [s for s in pool if s not in other] or pool
    return sorted(keep, key=lambda s: 0 if RNA_TITLE.search(s.get("title", "")) else 1)


def _side(sent, match_start):
    """'remove' or 'keep': what the sentence does with the cells the number describes."""
    before = sent[max(0, match_start - 160):match_start]
    r, k = list(REMOVE.finditer(before)), list(KEEP.finditer(before))
    if r and (not k or r[-1].start() > k[-1].start()):
        return "remove"
    if k:
        return "keep"
    return "remove" if REMOVE.search(sent) else ("keep" if KEEP.search(sent) else None)


# "75 genes per 100 UMIs" is a ratio, not a count per cell
GENES = r"(?:detected |expressed |unique |distinct )?(?:genes|features)\b(?!\s*per\s*\d)"
COUNTS = r"(?:UMIs?|unique molecular identifiers|UMI counts|total counts|counts|transcripts|molecules|reads)\b(?!\s*per\s*\d)"
LESS = r"(?:fewer than|less than|lower than|below|under|<|≤|<=)"
MORE = r"(?:more than|greater than|higher than|above|over|exceeding|in excess of|>|≥|>=)"
ATLEAST = r"(?:at least|a minimum of|minimum of|≥|>=)"


def _bounds(sent, unit, lo_key, hi_key, found):
    """min/max of genes or counts per cell from one sentence (remove/keep phrasing, between, Seurat/scanpy code)."""
    for m in re.finditer(rf"between {NUM} and {NUM} {unit}", sent, re.I):
        found.append((lo_key, _n(m.group(1)), "between")); found.append((hi_key, _n(m.group(2)), "between"))
    for m in re.finditer(rf"{LESS}\s*{NUM}\s*{unit}", sent, re.I):
        side = _side(sent, m.start())
        found.append((lo_key if side != "keep" else hi_key, _n(m.group(1)), f"{side or 'removed'} below"))
    for m in re.finditer(rf"{MORE}\s*{NUM}\s*{unit}", sent, re.I):
        side = _side(sent, m.start())
        found.append((hi_key if side != "keep" else lo_key, _n(m.group(1)), f"{side or 'removed'} above"))
    for m in re.finditer(rf"{ATLEAST}\s*{NUM}\s*{unit}", sent, re.I):
        found.append((lo_key, _n(m.group(1)), "at least"))
    for m in re.finditer(rf"{NUM}\s*{unit}\s*(?:or (?:fewer|less)|or below)", sent, re.I):
        found.append((lo_key, _n(m.group(1)) + 1, "or fewer"))


def _code_bounds(sent, found):
    for name, lo, hi in (("nFeature_RNA", "min_genes", "max_genes"), ("nCount_RNA", "min_counts", "max_counts"),
                         ("n_genes_by_counts", "min_genes", "max_genes"), ("n_genes", "min_genes", "max_genes"),
                         ("total_counts", "min_counts", "max_counts")):
        for m in re.finditer(rf"{name}\s*(>=?|<=?|≥|≤)\s*{NUM}", sent):
            found.append((lo if m.group(1) in (">", ">=", "≥") else hi, _n(m.group(2)), "code"))
    for key in ("min_genes", "max_genes", "min_counts", "max_counts"):
        for m in re.finditer(rf"\b{key}\s*=\s*{NUM}", sent):
            found.append((key, _n(m.group(1)), "code"))
    for m in re.finditer(rf"(?:percent\.mt|percent\.mito|pct_counts_mt|pct_counts_mito|percent_mito|mt_frac)\s*(<=?|≤)\s*{NUM}", sent):
        v = _n(m.group(2))
        found.append(("max_pct_mito", v * 100 if v < 1 and "frac" in m.group(0) else v, "code"))


def _mito(sent, found):
    if not re.search(r"mitochondri|\bmt\b|MT-", sent, re.I):
        return
    pats = [rf"{NUM}\s?%\s*(?:of (?:the )?(?:total )?)?(?:reads|counts|UMIs|transcripts|expression|genes)?[^.;%]{{0,60}}?mitochondri",
            rf"mitochondri\w*[^.;%]{{0,60}}?{MORE}\s*{NUM}\s?%",
            rf"mitochondri\w*[^.;%]{{0,60}}?(?:of|than|exceeding|above|over|>)\s*{NUM}\s?%",
            rf"mitochondri\w*[^.;%]{{0,40}}?{LESS}\s*{NUM}\s?%"]
    for i, p in enumerate(pats):
        for m in re.finditer(p, sent, re.I):
            v = _n(m.group(1))
            if 0 < v <= 100:
                found.append(("max_pct_mito", v, "mito"))
        if any(k == "max_pct_mito" for k, _, _ in found):
            return


def _scalar(sent, found):
    for m in re.finditer(rf"{NUM}\s+(?:most\s+)?(?:highly[- ])?variabl[ey]\w*\s+(?:expressed\s+)?(?:genes|features)", sent, re.I):
        found.append(("n_hvg", _n(m.group(1)), "text"))
    for m in re.finditer(rf"(?:n_top_genes|nfeatures|nFeatures|n\.features)\s*=\s*{NUM}", sent):
        found.append(("n_hvg", _n(m.group(1)), "code"))
    for m in re.finditer(rf"(?:first|top|leading)\s+{NUM}\s+(?:principal components|PCs|PCA components|principal component|dimensions|components)", sent, re.I):
        found.append(("n_pcs", _n(m.group(1)), "text"))
    for m in re.finditer(rf"\b{NUM}\s+(?:principal components|PCs)\b", sent, re.I):
        found.append(("n_pcs", _n(m.group(1)), "text"))
    for m in re.finditer(rf"(?:dims\s*=\s*1:|n_pcs\s*=\s*|npcs\s*=\s*|n_comps\s*=\s*){NUM}", sent):
        found.append(("n_pcs", _n(m.group(1)), "code"))
    for m in re.finditer(rf"resolution\s*(?:parameter\s*)?(?:of|=|:|was set to|set to|at|was)?\s*{NUM}", sent, re.I):
        v = _n(m.group(1))
        if 0 < v <= 10:
            found.append(("resolution", v, "text"))
    for m in re.finditer(rf"(?:{NUM}\s+(?:nearest\s+)?neighbou?rs|(?:n_neighbors|k\.param|k)\s*=\s*{NUM})", sent, re.I):
        v = _n(m.group(1) or m.group(2))
        if 2 <= v <= 200 and re.search(r"neighbo|graph|kNN|SNN|n_neighbors|k\.param", sent, re.I):
            found.append(("n_neighbors", v, "text"))


SETTING = {"min_genes": "scrna.min_genes", "max_genes": "scrna.max_genes", "max_pct_mito": "scrna.max_pct_mito",
           "n_hvg": "scrna.n_hvg", "n_pcs": "scrna.n_pcs", "resolution": "scrna.resolution",
           "n_neighbors": "scrna.n_neighbors", "remove_doublets": "scrna.remove_doublets",
           "min_counts": None, "max_counts": None}
LABEL = {"min_genes": "Minimum genes per cell", "max_genes": "Maximum genes per cell",
         "min_counts": "Minimum counts (UMIs) per cell", "max_counts": "Maximum counts (UMIs) per cell",
         "max_pct_mito": "Maximum mitochondrial %", "n_hvg": "Highly variable genes", "n_pcs": "Principal components",
         "resolution": "Clustering resolution", "n_neighbors": "Neighbours", "remove_doublets": "Remove doublets"}


def scrna_parameters(sections):
    """The scRNA analysis parameters stated in the methods, first statement wins; later different values are kept as
    `others` (a paper often clusters again within a lineage at another resolution)."""
    out = {}
    for sec in _scrna_sections(sections):
        for sent in sentences(sec.get("text")):
            found = []
            _bounds(sent, GENES, "min_genes", "max_genes", found)
            _bounds(sent, COUNTS, "min_counts", "max_counts", found)
            _code_bounds(sent, found)
            _mito(sent, found)
            _scalar(sent, found)
            for key, v, how in found:
                v = _int_or_float(v)
                if key in ("min_genes", "max_genes", "min_counts", "max_counts", "n_hvg", "n_pcs", "n_neighbors"):
                    v = int(round(v))
                if key in out:
                    if v != out[key]["value"] and v not in out[key]["others"]:
                        out[key]["others"].append(v)
                    continue
                out[key] = {"key": key, "label": LABEL[key], "value": v, "setting": SETTING.get(key), "quote": sent[:600],
                            "section": sec.get("title"), "how": how, "others": []}
    doublet = next((m for m in scrna_methods(sections) if m["what"] == "doublet detection"), None)
    if doublet and "remove_doublets" not in out:
        out["remove_doublets"] = {"key": "remove_doublets", "label": LABEL["remove_doublets"], "value": True,
                                  "setting": SETTING["remove_doublets"], "quote": doublet["quote"],
                                  "section": doublet["section"], "how": "tool named", "others": []}
    return list(out.values())


METHODS = [
    ("normalization", r"\bSCTransform\b|\bsctransform\b", "SCTransform", False,
     "BenchAnalyst normalizes to 10,000 counts per cell and log1p (Seurat LogNormalize / scanpy default)"),
    ("normalization", r"LogNormalize|normali[sz]ed to (?:a total of )?10,?000|scale\.factor\s*=\s*10000|normalize_total", "log-normalization (10,000)", True, ""),
    ("normalization", r"\bscran\b", "scran pooling size factors", False, "BenchAnalyst uses log-normalization to 10,000 counts"),
    ("integration", r"\bHarmony\b", "Harmony", False, "BenchAnalyst offers ComBat on a batch column (scrna.batch_key)"),
    ("integration", r"\bscVI\b|\bscANVI\b", "scVI", False, "BenchAnalyst offers ComBat on a batch column"),
    ("integration", r"\bBBKNN\b", "BBKNN", False, "BenchAnalyst offers ComBat on a batch column"),
    ("integration", r"\bComBat\b", "ComBat", True, ""),
    ("integration", r"anchor|IntegrateData|FindIntegrationAnchors|\bCCA\b|\bRPCA\b", "Seurat anchor integration (CCA/RPCA)", False,
     "BenchAnalyst offers ComBat on a batch column"),
    ("integration", r"fastMNN|\bMNN\b", "MNN correction", False, "BenchAnalyst offers ComBat on a batch column"),
    ("integration", r"Scanorama|LIGER", "Scanorama/LIGER", False, "BenchAnalyst offers ComBat on a batch column"),
    ("clustering", r"\bLeiden\b", "Leiden", True, ""),
    ("clustering", r"\bLouvain\b|FindClusters", "Louvain", False, "BenchAnalyst clusters with Leiden (igraph); a Louvain resolution is not on the same scale"),
    ("doublet detection", r"\bScrublet\b", "Scrublet", True, ""),
    ("doublet detection", r"DoubletFinder|scDblFinder|DoubletDetection|\bsolo\b", "DoubletFinder / scDblFinder", False,
     "BenchAnalyst detects doublets with Scrublet"),
    ("doublet detection", r"doublets? (?:were |was )?(?:removed|excluded|detected|identified|estimated)|doublet[- ]?(?:removal|detection|score)",
     "doublet removal", True, ""),
    ("ambient RNA", r"SoupX|CellBender|DecontX", "ambient RNA removal", False, "not in BenchAnalyst: counts are used as given"),
    ("differential expression", r"pseudo-?bulk|DESeq2|edgeR|limma", "pseudobulk / DESeq2 / edgeR / limma", True,
     "BenchAnalyst: pseudobulk (limma-trend, NB GLM or Welch) with samples as replicates"),
    ("differential expression", r"\bMAST\b", "MAST (per cell)", False, "cells are not replicates in BenchAnalyst: pseudobulk instead"),
    ("differential expression", r"Wilcoxon|FindAllMarkers|FindMarkers|rank_genes_groups", "Wilcoxon markers", True, ""),
    ("annotation", r"CellTypist", "CellTypist", True, ""),
    ("annotation", r"SingleR|Azimuth|scmap|label transfer|TransferData", "reference label transfer", False,
     "BenchAnalyst annotates with its marker reference or CellTypist"),
    ("software", r"Seurat(?: \(?v(?:ersion)?\s?[\d.]+\)?)?", "Seurat", None, ""),
    ("software", r"Scanpy(?: \(?v(?:ersion)?\s?[\d.]+\)?)?", "Scanpy", None, ""),
    ("software", r"Cell ?Ranger(?: \(?v(?:ersion)?\s?[\d.]+\)?)?", "Cell Ranger", None, ""),
]


def scrna_methods(sections):
    """Tools and methods the paper names (once each), with whether BenchAnalyst does the same."""
    out, seen = [], set()
    for sec in _scrna_sections(sections):
        for sent in sentences(sec.get("text")):
            for what, pat, name, supported, note in METHODS:
                m = re.search(pat, sent)
                if m and (what, name) not in seen:
                    seen.add((what, name))
                    out.append({"what": what, "value": m.group(0) if what == "software" else name, "quote": sent[:600],
                                "section": sec.get("title"), "supported": supported, "note": note})
    return out


CLAIM_PATS = [
    ("cells", rf"(?:total of |a total of |obtained |profiled |sequenced |captured |recovered |retained |yielding |resulting in |comprising |of )?{NUM}\s+(?:high[- ]quality\s+)?(?:single[- ])?(?:cells|nuclei|transcriptomes|single-cell transcriptomes|cell profiles)\b"),
    ("clusters", rf"\b{NUM}\s+(?:distinct\s+|major\s+|transcriptionally distinct\s+|unique\s+|main\s+)?(?:clusters|cell clusters)\b"),
    ("cell types", rf"\b{NUM}\s+(?:distinct\s+|major\s+|main\s+|broad\s+|transcriptionally distinct\s+)?(?:cell types|cell populations|cell lineages|cell states|cell subtypes|subtypes|populations)\b"),
    ("donors", rf"\b{NUM}\s+(?:healthy\s+)?(?:donors|individuals|patients|participants|subjects)\b"),
]
WORD_NUMS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
             "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "twenty": 20}


def claims(sections, kinds=("abstract", "results", "other", "methods")):
    """Counts the paper states (cells, clusters, cell types, donors), each with its sentence; after-QC cell counts are
    marked (`after_qc`)."""
    out, seen = [], set()
    for sec in sections:
        if sec.get("kind") not in kinds:
            continue
        text = re.sub(r"\b(" + "|".join(WORD_NUMS) + r")\b", lambda m: str(WORD_NUMS[m.group(1).lower()]),
                      sec.get("text") or "", flags=re.I)
        for sent in sentences(text):
            for what, pat in CLAIM_PATS:
                for m in re.finditer(pat, sent, re.I):
                    v = _int_or_float(_n(m.group(1)))
                    if what == "cells" and v < 100:
                        continue
                    key = (what, v)
                    if key in seen:
                        continue
                    seen.add(key)
                    out.append({"what": what, "value": v, "quote": sent[:500], "section": sec.get("title"),
                                "after_qc": bool(what == "cells" and re.search(r"after (?:quality control|QC|filtering)|passed|passing|retained|high[- ]quality|remaining", sent, re.I))})
    return out
