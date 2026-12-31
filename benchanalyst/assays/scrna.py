"""scRNA-seq: load counts, QC, filter, cluster, find markers, annotate, and test
differential expression and composition between conditions on pseudobulk.

The agent decides the thresholds, the resolution and the cell-type names;
this module computes every number, stores it in the artifact store, and
returns compact summaries a text-only model can judge (quantiles, sizes,
scores and margins, not plots). Every operation is recorded in `ops`, so
`replay(recipe, data_dir, store)` reruns the analysis without the model.

Statistical choices
-------------------
- Replicates are samples, never cells. DE and composition tests sum or count
  cells per sample (pseudobulk) and need >= 2 samples per group; otherwise a
  `block` finding says the test is not possible and no p-values are stored.
- DE default `moderated_t`: log-CPM of the pseudobulk (DESeq-style
  median-of-ratios normalization, prior count 0.5), a two-group linear model
  per gene, and limma-trend empirical-Bayes variance moderation (Smyth 2004)
  with BH FDR. Moderation borrows variance information across genes, which
  is what makes 2-4 replicates per group usable; plain Welch t at n=3 has ~2
  degrees of freedom and almost no power. `nb_glm` fits a negative-binomial
  GLM per gene (statsmodels, size-factor offset, dispersion shrunk toward
  the across-gene median) with a Wald test; `welch` is plain Welch t on
  log-CPM. Genes are first filtered like edgeR::filterByExpr.
- Composition: per-sample cell-type proportions, Welch t on arcsine-sqrt
  proportions (the propeller transform) per cell type, BH across cell types.
- Clustering: Leiden (igraph) when igraph is installed; otherwise Louvain
  from networkx on the same kNN graph (scanpy's Leiden needs igraph or
  leidenalg). The method used is reported.
- Annotation from marker sets: per gene z-score of log-normalized
  expression across cells, a cell's score for a type is the mean z of the
  type's markers, a cluster's score the mean over its cells. Confidence is
  the margin between the best and second-best type; purity is the share of
  the cluster's cells whose own best type agrees.

scanpy is imported lazily so loading the package stays fast.
"""

import hashlib
import json
import math
import re
import warnings
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import sparse, stats

from ..artifacts import ArtifactStore, clean_id_part
from ..findings import Finding
from ..environment import record_backend
from . import scrna_cnv as cnv
from . import scrna_subtypes as subtypes
from .scrna_reference import (CYCLING, LOW_SCORE, REFERENCE, REFERENCE_VERSION, reference_for, score_groups,
                              tissue_tags, unsupported)

MITO_PREFIXES = ("MT-", "mt-", "Mt-")
FEW_CELLS = 200               # load: warn when a sample has fewer cells
MIN_CELLS_AFTER_FILTER = 50   # filter: warn when a sample ends with fewer
MAX_LOSS_FRAC = 0.5           # filter: warn when a sample loses more than this
DOMINATED_FRAC = 0.8          # a cluster with >= this share from one sample is suspicious
MIN_CLUSTER_CELLS = 30
DOUBLET_MIN_CELLS = 100       # scrublet needs enough cells per sample to simulate doublets
# % mitochondrial reads below which cells of these tissues are not removed for mito: tubule epithelium, hepatocytes,
# cardiomyocytes and myofibres carry many mitochondria, and a fixed 5-10% cutoff removes healthy cells of those types
# (Osorio & Cai 2021, Bioinformatics 37:963, tissue-specific mito proportions; round-2 kidney runs removed 33-38% of the
# cells at 15%, most of them loop of Henle, distal tubule and intercalated cells)
TISSUE_MITO_CEILING = {"kidney": 50.0, "liver": 50.0, "heart": 30.0, "muscle": 30.0}
QC_SAMPLE_MIN_CELLS = 100     # per-sample MAD thresholds need this many cells (else the pooled ones)
QC_CLUSTER_MIN_CELLS = 50     # QC check per pre-QC cluster: clusters this large ...
QC_CLUSTER_LOSS = 0.5         # ... losing more than this share are reported
LOW_MARGIN = 0.3              # annotation: best minus second-best type score (z units)
MIN_TYPE_SCORE = 0.2          # annotation: best score below this = no marker set fits
MIXED_PURITY = 0.6
MIN_REPLICATES = 2
MIN_PB_CELLS = 10
SAMPLE = "sample"
CLUSTER = "leiden"
CELL_TYPE = "ba_cell_type"    # internal; files often carry their own cell_type column (CELLxGENE)
QUANTILES = (0.05, 0.25, 0.5, 0.75, 0.95)
DE_METHODS = ("moderated_t", "nb_glm", "welch")
TABLES = ("cell_labels", "proportions", "de", "composition", "markers", "qc", "clusters", "reference")
TISSUE_COLUMNS = ("tissue", "tissue_general", "organ", "tissue_type")
MARKERS_BUDGET = 9000         # characters of the scrna_markers result (tool results are cut at 12,000)
SPLIT_MIN_CELLS = 40          # mixed-cluster check: clusters this large are re-clustered within themselves
SPLIT_RESOLUTION = 0.5
SPLIT_MIN_PART = 20           # a part of a mixed cluster has at least this many cells
SPLIT_MIN_FRAC = 0.15         # and this share of the cluster
SPLIT_LINEAGE_FRAC = 0.05     # (a part of another lineage than the cluster's type: this share)
SPLIT_MIN_SCORE = 0.3         # and scores at least this for its own type
SPLIT_SIBLING_GAP = 0.2       # two subtypes of one type (CD4 / CD8 T cell) split only with this clear a margin
SPLIT_SUB_GAP = 0.12         # two subtypes of one panel family (scrna_panels.json) split only with this clear a margin
FAMILY_STRONG = 0.5          # endothelial subtypes are named only when some group's panel scores at least this
COMPLEMENT_LEAD = 0.16       # refinement: a group left broad in a family split into subtypes takes its own best subtype
                             # (>= SUB_CONFIRM) when it leads the next by this (twice the naming margin)
OWN_SUPPORT = 0.4            # a reference type scoring this for a cluster is not vetoed for lacking generic lineage genes
OWN_SUPPORT_TISSUE = 0.25    # the same for epithelial, endothelial, mural and neural types (generic panels miss nuclei);
                             # above the reference's low-confidence score (0.2)
GENERIC_TYPES = ("epithelial cell", "neuron", "T cell")    # reference types that stand for several specific ones
LOW_CONFIDENCE_TAG = "(low confidence)"    # suffix of a suggestion kept apart from the supported clusters of its type
STAGE_COLUMNS = ("development_stage", "age", "stage")
# Marker gates for cells that one clustering puts together although their lineage genes differ (PBMC development sets,
# PROTOCOL.md 2026-12-28): naive CD4 and CD8 T cells, effector-memory CD8 T and NK cells. Per cell, on detection: T vs
# NK by the share of each panel detected (a lead of GATE_LEAD), then among T cells CD8 (CD8A and CD8B both detected:
# NK cells carry CD8A, and ambient CD8A/CD8B reads reach CD4 T cells singly) vs CD4 (CD4 or CD40LG, and not CD8).
# Hao et al. 2021 (Cell 184:3573) and Yang et al. 2019 (NK: KLRF1, NCAM1, FCER1G, SH2D1B).
GATE_T = ("CD3D", "CD3E", "CD3G", "TRAC")
GATE_NK = ("KLRF1", "NCAM1", "FCER1G", "SH2D1B")
GATE_CD8 = ("CD8A", "CD8B")
GATE_CD4 = ("CD4", "CD40LG")
GATE_LEAD = 0.25
GATE_NEIGHBOUR_DECIDED = 0.5     # an undecided cell takes its neighbours' majority when half of them were decided
GATE_TYPES = {"T": "T cell", "NK": "natural killer cell", "CD4": "CD4-positive, alpha-beta T cell",
              "CD8": "CD8-positive, alpha-beta T cell"}
# A cluster whose own markers rule out every type they support (e.g. B and T cells, or low-quality cells of both, in one
# cluster) is not named by the best remaining type when that type's markers are absent (score below the reference's
# low-confidence score, scrna_reference.LOW_SCORE) and its lineage is not seen: with two or more lineages present it is
# a mixed cluster named by them, otherwise an unresolved cluster (recent-papers RA PBMC run: two B/T clusters became
# 'platelet (low confidence)').
MIXED_PREFIX = "mixed cluster"
UNRESOLVED_LABEL = "unresolved cluster (no type's markers)"
MIXED_LINEAGES = {"T cell": "T", "NK cell": "NK", "B cell": "B", "plasma cell": "plasma", "myeloid": "myeloid",
                  "pDC": "pDC", "mast cell": "mast", "epithelial": "epithelial", "endothelial": "endothelial",
                  "mural": "mural", "fibroblast": "fibroblast", "neuron": "neuronal"}


UNINFORMATIVE_GENES = r"^(MT-|mt-|RPL|RPS|Rpl|Rps|MALAT1$|Malat1$|NEAT1$|Neat1$|XIST$|Xist$)"

# Canonical marker genes of broad cell types, to check labels an agent gives (scrna_annotate mapping). Conservative on
# purpose: a label is only questioned when its own markers are not up and another type's clearly are.
CANONICAL = {
    "neuron": ["SNAP25", "RBFOX3", "SYT1", "STMN2"],
    "myeloid": ["CSF1R", "C1QA", "AIF1", "TYROBP", "CX3CR1", "P2RY12", "CD68", "LYZ"],
    "oligodendrocyte": ["MBP", "PLP1", "MOBP", "MOG", "ST18"],
    "OPC": ["PDGFRA", "VCAN", "CSPG4"],
    "astrocyte": ["GFAP", "AQP4", "SLC1A3", "ALDH1L1", "GJA1"],
    "ependymal": ["FOXJ1", "CAPS", "TPPP3"],
    "endothelial": ["CLDN5", "FLT1", "PECAM1", "VWF"],
    "mural": ["PDGFRB", "RGS5", "ACTA2", "MYH11"],
    "T cell": ["CD3E", "CD3D", "CD2", "TRAC"],
    "NK cell": ["NKG7", "GNLY", "KLRD1"],
    "B cell": ["MS4A1", "CD79A", "CD19"],
    "plasma cell": ["JCHAIN", "MZB1"],
    "fibroblast": ["COL1A1", "COL1A2", "DCN", "LUM"],
    "epithelial": ["EPCAM", "KRT8", "KRT18", "KRT19", "KRT5", "KRT14"],
    "erythroid": ["HBB", "HBA1", "HBA2"],
    "mast cell": ["TPSAB1", "CPA3", "KIT"],
    "pDC": ["LILRA4", "CLEC4C", "IL3RA", "PTCRA"],
}
CNS_CANONICAL = ("neuron", "oligodendrocyte", "OPC", "astrocyte", "ependymal")   # only evidence in brain/retina data
# label words -> canonical type (first match wins, so specific words come first)
CANONICAL_WORDS = [
    (("oligodendrocyte precursor", "opc", "progenitor of oligo", "polydendrocyte"), "OPC"),
    (("oligodendro",), "oligodendrocyte"),
    (("astrocyte", "astro"), "astrocyte"), (("ependym",), "ependymal"),
    (("plasmacytoid", "pdc"), "pDC"),     # before 'dendritic' and 'plasma': pDCs carry JCHAIN and MZB1
    (("microglia", "macrophage", "monocyte", "myeloid", "kupffer", "dendritic"), "myeloid"),
    (("neuron", "interneuron", "glutamatergic", "gabaergic", "excitatory", "inhibitory", "pyramidal", "granule cell"), "neuron"),
    (("endotheli",), "endothelial"), (("pericyte", "smooth muscle", "mural"), "mural"),
    (("nk cell", "natural killer"), "NK cell"), (("t cell", "cd4", "cd8", "treg", "t-cell"), "T cell"),
    (("plasma",), "plasma cell"), (("b cell", "b-cell"), "B cell"), (("fibroblast",), "fibroblast"),
    (("epitheli", "keratinocyte", "basal cell", "acinar", "ductal"), "epithelial"),
    (("erythro", "red blood"), "erythroid"), (("mast",), "mast cell"),
]
CONTRADICT_GAP = 0.5      # z units the best canonical type must beat the label's own type by
CONTRADICT_MIN = 0.5      # and its own score
LABEL_OWN_MAX = 0.25      # the label's own markers are not up (below this)


def canonical_type(label):
    """Broad type a label names. Words match at the start of a word ("mast cells" is not a "t cell", an
    "intraepithelial lymphocyte" is not epithelial)."""
    low = str(label).lower()
    for words, t in CANONICAL_WORDS:
        if any(re.search(r"(?<![a-z0-9])" + re.escape(w), low) for w in words):
            return t
    return None


class ScrnaError(ValueError):
    """A request the module cannot carry out; the message says why and what to do."""


def _sparse_array_getnnz():
    """From 8192 cells scanpy (1.11.5) finds neighbors with pynndescent, whose distance matrix is a
    scipy csr_array, and calls .getnnz(axis=1) on it; scipy 1.17's sparse arrays no longer have
    getnnz (eval-v1 crashed on four of the five held-out scRNA sets). Give them the method back,
    counting stored entries as getnnz did. Same neighbors, same algorithm."""
    import scipy.sparse as sp

    def getnnz(self, axis=None):
        if axis is None:
            return int(self.nnz)
        m = self.tocsr()
        if axis in (1, -1):
            return np.diff(m.indptr)
        if axis in (0, -2):
            return np.bincount(m.indices, minlength=m.shape[1])
        raise ValueError("axis out of bounds")

    for cls in (sp.csr_array, sp.csc_array, sp.coo_array):
        if not hasattr(cls, "getnnz"):
            cls.getnnz = getnnz


def _sc():
    import scanpy as sc
    sc.settings.verbosity = 0
    _sparse_array_getnnz()
    return sc


@contextmanager
def _quiet():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with np.errstate(all="ignore"):
            yield


@contextmanager
def batched(store: ArtifactStore):
    """Write many artifacts with one save of artifacts.json at the end (the store
    otherwise rewrites the whole index on every put)."""
    save = store.save
    store.save = lambda: None
    try:
        yield
    finally:
        del store.save
        save()


def _r(v, k=4):
    if v is None:
        return None
    v = float(v)
    return round(v, k) if math.isfinite(v) else None


def _qs(v):
    v = np.asarray(v, float)
    if not len(v):
        return {f"p{int(q * 100)}": None for q in QUANTILES}
    return {f"p{int(q * 100)}": float(np.quantile(v, q)) for q in QUANTILES}


def _mad(v):
    v = np.asarray(v, float)
    return float(np.median(np.abs(v - np.median(v)))) if len(v) else 0.0


# ------------------------------------------------------------------ reading
def read_any(path):
    """Read .h5ad, 10x .h5, .loom or a 10x matrix directory into AnnData."""
    import anndata as ad
    p = Path(path)
    with _quiet():
        if p.is_dir() or p.name in ("matrix.mtx", "matrix.mtx.gz"):
            d = p if p.is_dir() else p.parent
            if not any((d / f).exists() for f in ("matrix.mtx", "matrix.mtx.gz")):
                raise ScrnaError(f"{p.name}: a directory without matrix.mtx(.gz); a 10x matrix directory "
                                 "holds matrix.mtx.gz, features.tsv.gz and barcodes.tsv.gz")
            return _sc().read_10x_mtx(d, var_names="gene_symbols", make_unique=True, cache=False)
        suf = p.suffix.lower()
        if suf == ".h5ad":
            return ad.read_h5ad(p)
        if suf in (".h5", ".hdf5"):
            try:
                return _sc().read_10x_h5(p)
            except Exception as e:   # not a 10x CellRanger file
                raise ScrnaError(f"{p.name} is not a readable 10x .h5 file ({type(e).__name__}: {e})")
        if suf == ".loom":
            return _sc().read_loom(p)
    raise ScrnaError(f"{p.name}: unsupported format; use .h5ad, 10x .h5, .loom or a 10x matrix directory")


def _integer_info(M):
    vals = M.data if sparse.issparse(M) else np.asarray(M).ravel()
    vals = np.asarray(vals, float)
    if len(vals) > 200_000:
        vals = vals[np.linspace(0, len(vals) - 1, 200_000).astype(int)]
    nz = vals[vals != 0]
    if not len(nz):
        return {"is_counts": False, "frac_integer": None, "min": 0.0, "max": 0.0, "all_zero": True}
    frac = float(np.mean(np.abs(nz - np.round(nz)) < 1e-6))
    return {"is_counts": bool(frac > 0.999 and nz.min() >= 0), "frac_integer": frac,
            "min": float(nz.min()), "max": float(nz.max()), "all_zero": False}


def _pick_counts(a):
    """(matrix, var DataFrame, source, info): X when it holds counts, else a counts
    layer, else raw.X; when nothing holds counts, X with is_counts False."""
    cands = [("X", a.X, a.var)]
    for k in ("counts", "raw_counts", "count", "umi", "UMI"):
        if k in a.layers:
            cands.append((f"layers['{k}']", a.layers[k], a.var))
    if a.raw is not None:
        cands.append(("raw.X", a.raw.X, a.raw.var))
    first = None
    for src, M, var in cands:
        info = _integer_info(M)
        if first is None:
            first = (M, var, src, info)
        if info["is_counts"]:
            return M, var, src, info
    return first


SYMBOL_COLUMNS = ("feature_name", "gene_symbols", "gene_symbol", "symbol", "gene_name", "gene_names", "name")


def _gene_symbols(var, main_var=None):
    """Gene names to use: var_names, unless they are Ensembl IDs and a symbol column exists
    (CELLxGENE stores symbols in var.feature_name), possibly only in the main var table."""
    idx = var.index.astype(str)
    if np.mean([g.startswith(("ENSG", "ENSMUSG", "ENS")) for g in idx[:500]]) < 0.5:
        return list(idx), "var_names"
    for tab in (var, main_var):
        if tab is None:
            continue
        for c in SYMBOL_COLUMNS:
            if c in tab.columns:
                m = tab[c].astype(str)
                m.index = tab.index.astype(str)
                names = [m.get(g, g) if m.get(g, "") not in ("", "nan") else g for g in idx]
                return names, f"var['{c}']"
    return list(idx), "var_names (Ensembl IDs; no symbol column found)"


SAMPLE_COLUMNS = ("sample", "sample_id", "donor_id", "donor", "patient_id", "patient", "individual", "subject_id",
                  "subject")


def _sample_column(obs):
    """The obs column naming each cell's sample or donor in a one-file dataset (CELLxGENE files carry donor_id), or
    None: the first of SAMPLE_COLUMNS (any case) with at least 2 values and on average at least 10 cells per value.
    Without it every cell is one sample, and proportions per donor need a reload and a second pass."""
    low = {str(c).lower(): c for c in obs.columns}
    n = len(obs)
    for name in SAMPLE_COLUMNS:
        c = low.get(name)
        if c is None:
            continue
        k = obs[c].astype(str).nunique()
        if k >= 2 and n / k >= 10:
            return c
    return None


def _fingerprint(X):
    """Hash of a count matrix that ignores cell order: per-gene totals and sorted per-cell totals."""
    g = np.asarray(X.sum(0)).ravel()
    c = np.sort(np.asarray(X.sum(1)).ravel())
    h = hashlib.sha256()
    h.update(np.round(g, 3).astype(np.float64).tobytes())
    h.update(np.round(c, 3).astype(np.float64).tobytes())
    h.update(str(X.shape).encode())
    return h.hexdigest()


# ------------------------------------------------------------------ statistics
# The pseudobulk tests live in omics_de.py (shared with bulk RNA-seq and proteomics); they were moved there unchanged
# and are imported back under their old names, so every scRNA number is the same.
from .omics_de import _nb_glm, _trigamma_inverse  # noqa: E402,F401
from .omics_de import bh as _bh  # noqa: E402
from .omics_de import de_test as _shared_de_test  # noqa: E402
from .omics_de import fit_f_dist as _fit_f_dist  # noqa: E402,F401
from .omics_de import size_factors as _size_factors  # noqa: E402,F401


def de_test(C, is_b, method="moderated_t"):
    """Test genes x samples pseudobulk counts C between groups (is_b True = group b).
    Returns a DataFrame with log2fc (b over a), ave_logcpm, stat, p, fdr. (omics_de.de_test.)"""
    if method not in DE_METHODS:
        raise ScrnaError(f"unknown DE method {method!r}; use one of {DE_METHODS}")
    return _shared_de_test(C, is_b, method)


# ------------------------------------------------------------------ session
class ScrnaSession:
    def __init__(self, store: ArtifactStore):
        self.store = store
        self.ops: list[dict] = []
        self.loaded = None            # AnnData of all loaded cells, raw counts in X, QC metrics in obs
        self.adata = None             # after filter (counts in X)
        self.proc = None              # after process: log-normalized X, counts layer, clusters
        self.files: list[str] = []
        self.sources: dict = {}
        self.counts_ok = True
        self.load_findings: list[Finding] = []
        self.qc_findings: list[Finding] = []
        self.filter_info = None
        self.filter_findings: list[Finding] = []
        self.process_info = None
        self.markers_df: dict[str, pd.DataFrame] = {}
        self.annotation = None
        self.annot_findings: list[Finding] = []
        self.de_runs: dict[str, dict] = {}
        self.comp_runs: dict[str, dict] = {}
        self.test_findings: list[Finding] = []
        self.qc_suggested = None
        self.tissue = None            # tissue text for the marker reference (obs 'tissue' column, or given)
        self.stage = None             # development stage text (obs development_stage), for developing-tissue subtypes
        self.celltypist = None        # scrna_celltypist: model info and per-cell predictions (evidence, never labels)
        self.qc_suggested_per_sample = None
        self._qcc = None              # quick pre-QC clustering (QC check per population)
        self._ref_cache: dict = {}
        self._mixed_cache: dict = {}
        self.reference_table = None
        self.process_history: list[dict] = []   # per scrna_process: batch_key and the clusters one sample dominates
        self.split_parents: dict = {}            # cluster -> suggestion it had when scrna_subcluster split it
        self.annot_history: list[str] = []       # label signatures of scrna_annotate calls on this clustering
        self._cnv_cache: dict = {}               # copy-number calls per clustering (scrna_cnv)

    def _record(self, op, **kw):
        self.ops.append({"op": op, **kw})

    def recipe(self):
        return {"version": 1, "ops": self.ops}

    def sample_names(self):
        if self.loaded is None:
            return []
        return list(self.loaded.obs[SAMPLE].cat.categories)

    def current(self):
        for a in (self.proc, self.adata, self.loaded):
            if a is not None:
                return a
        raise ScrnaError("no data loaded; call scrna_load first")

    def _samples(self, samples=None):
        known = self.sample_names()
        if not samples:
            return known
        bad = [s for s in samples if s not in known]
        if bad:
            raise ScrnaError(f"unknown samples {bad}; samples are {known}")
        return list(samples)

    # ---------------------------------------------------------------- load
    def load(self, files, resolve, sample_key=None, sample_sheet=None, auto_sample_key=False, sample_key_from=None):
        """files: names; resolve(name) -> Path. Several files are concatenated; each is a
        sample named after the file unless sample_key names an obs column. With auto_sample_key (the agent's
        scrna_load), one file and no sample_key, a donor/sample column of the file's obs is used (SAMPLE_COLUMNS);
        the recorded op then names that column, so a replay does not depend on the detection. sample_key_from is
        recorded for information only."""
        import anndata as ad
        if not files:
            raise ScrnaError("no files given")
        self.__init__(self.store)
        parts, nonc, file_samples = [], [], {}
        gene_sets = []
        for name in files:
            a = read_any(resolve(name))
            if auto_sample_key and not sample_key and len(files) == 1:
                sample_key = _sample_column(a.obs)
                sample_key_from = "auto" if sample_key else None
            M, var, src, info = _pick_counts(a)
            if info["all_zero"]:
                raise ScrnaError(f"{name}: the count matrix is empty (all zeros)")
            X = sparse.csr_matrix(M, dtype=np.float32)
            gnames, gsrc = _gene_symbols(var, a.var)
            self.sources.setdefault("_gene_names", {})[name] = gsrc
            b = ad.AnnData(X=X, obs=a.obs.copy(), var=pd.DataFrame(index=pd.Index(gnames, dtype=str)))
            b.var_names_make_unique()
            for col in (CLUSTER, CELL_TYPE):      # keep the file's own columns out of the way
                if col in b.obs.columns:
                    b.obs = b.obs.rename(columns={col: f"{col}_original"})
            if sample_key:
                if sample_key not in a.obs.columns:
                    raise ScrnaError(f"{name} has no obs column {sample_key!r}; columns: {list(a.obs.columns)}")
                b.obs[SAMPLE] = a.obs[sample_key].astype(str).values
            elif len(files) == 1 and SAMPLE in a.obs.columns:
                b.obs[SAMPLE] = a.obs[SAMPLE].astype(str).values
            else:
                stem = Path(name).name
                for suf in (".gz", ".h5ad", ".h5", ".hdf5", ".loom"):
                    stem = stem[: -len(suf)] if stem.lower().endswith(suf) else stem
                b.obs[SAMPLE] = clean_id_part(stem if stem not in ("", ".") else "sample1")
            b.obs[SAMPLE] = b.obs[SAMPLE].map(clean_id_part)
            self.sources[name] = {"counts_from": src, **{k: _r(v) for k, v in info.items() if k != "all_zero"},
                                  "is_counts": info["is_counts"]}
            if not info["is_counts"]:
                nonc.append(name)
            gene_sets.append(set(b.var_names))
            file_samples[name] = sorted(set(b.obs[SAMPLE].astype(str)))
            parts.append(b)
        self.files = list(files)
        self.counts_ok = not nonc
        gene_names = self.sources.pop("_gene_names", {})
        with _quiet():
            a = ad.concat(parts, join="inner", merge=None) if len(parts) > 1 else parts[0]
        inter = set.intersection(*gene_sets)
        union = set.union(*gene_sets)
        if not len(inter):
            raise ScrnaError("the files share no gene names; check that they come from the same reference")
        cell_ids_prefixed = False
        if not a.obs_names.is_unique:
            a.obs_names = [f"{s}_{b}" for s, b in zip(a.obs[SAMPLE], a.obs_names)]
            cell_ids_prefixed = True
            if not a.obs_names.is_unique:
                a.obs_names_make_unique()
        a.obs[SAMPLE] = pd.Categorical(a.obs[SAMPLE].astype(str),
                                       categories=sorted(set(a.obs[SAMPLE].astype(str)), key=_natural))
        sheet_info = None
        if sample_sheet:
            sheet_info = self._attach_sheet(a, resolve(sample_sheet), sample_sheet)
        # QC metrics on counts
        X = a.X.tocsr()
        tot = np.asarray(X.sum(1)).ravel()
        ng = np.asarray((X > 0).sum(1)).ravel()
        mito = np.array([str(g).startswith(MITO_PREFIXES) for g in a.var_names])
        mt = np.asarray(X[:, mito].sum(1)).ravel() if mito.any() else np.zeros(a.n_obs)
        a.obs["total_counts"] = tot
        a.obs["n_genes"] = ng
        a.obs["pct_mito"] = np.where(tot > 0, 100 * mt / np.maximum(tot, 1e-12), 0.0)
        a.var["mito"] = mito
        self.loaded = a
        tcol = next((c for c in TISSUE_COLUMNS if c in a.obs.columns), None)
        if tcol is not None:
            vals = a.obs[tcol].astype(str).value_counts()
            self.tissue = "; ".join(str(v) for v in vals.index[:8])
        scol = next((c for c in STAGE_COLUMNS if c in a.obs.columns), None)
        if scol is not None:
            self.stage = "; ".join(str(v) for v in a.obs[scol].astype(str).value_counts().index[:8])
        self._record("load", files=list(files), sample_key=sample_key, sample_sheet=sample_sheet,
                     **({"sample_key_from": sample_key_from} if sample_key_from else {}))

        # findings
        F = self.load_findings
        samples = self.sample_names()
        if nonc:
            F.append(Finding(
                "scrna.not_raw_counts", "block",
                f"{', '.join(nonc)}: the matrix holds non-integer values "
                f"({self.sources[nonc[0]]['frac_integer']:.0%} of non-zero entries are integers, max "
                f"{self.sources[nonc[0]]['max']:.3g}); it looks normalized or log-transformed and no raw-count "
                "layer (layers['counts'] or raw.X) was found. QC on counts, doublet scoring and pseudobulk DE "
                "need raw UMI counts: get the raw matrix (e.g. CellRanger filtered_feature_bc_matrix) before "
                "reporting DE.",
                sorted({s for n in nonc for s in file_samples[n]}),
                {"files": nonc, "sources": {n: self.sources[n] for n in nonc}}))
        fps = {}
        for s in samples:
            m = (a.obs[SAMPLE] == s).values
            fps.setdefault(_fingerprint(X[m]), []).append(s)
        for group in fps.values():
            if len(group) > 1:
                F.append(Finding(
                    "scrna.duplicate_sample", "block",
                    f"Samples {_j(group)} have identical count matrices (same per-gene and per-cell totals): one "
                    "file was copied under another name, so they are one biological sample, not replicates. "
                    "Exclude the copies (keep at most one, and only if you know which sample it really is).",
                    group, {"cells": int(((a.obs[SAMPLE] == group[0]).sum()))}))
        if not mito.any():
            F.append(Finding("scrna.no_mito_genes", "warn",
                             "No mitochondrial genes (names starting MT- or mt-) were found, so % mito cannot "
                             "be used to remove dying cells. Gene names may be Ensembl IDs (map them to symbols) "
                             "or mito genes were removed upstream; say so in the report.",
                             [], {"example_genes": list(map(str, a.var_names[:5]))}))
        n_by = a.obs[SAMPLE].value_counts()
        few = [s for s in samples if n_by.get(s, 0) < FEW_CELLS]
        if few:
            F.append(Finding("scrna.few_cells", "warn",
                             f"{_j(few)}: fewer than {FEW_CELLS} cells; proportions and pseudobulk for "
                             "rare cell types in these samples rest on very few cells.",
                             few, {"n_cells": {s: int(n_by.get(s, 0)) for s in few}}))
        if len(union) > len(inter):
            F.append(Finding("scrna.gene_sets_differ", "warn",
                             f"The files measure different genes: {len(union) - len(inter)} of {len(union)} "
                             "genes are missing from some file and were dropped (inner join). Check that all "
                             "samples were aligned to the same reference.",
                             [], {"n_shared": len(inter), "n_union": len(union)}))
        if len(samples) == 1:
            F.append(Finding("scrna.single_sample", "info",
                             "All cells come from one sample: no between-sample comparison is possible. If "
                             "the file holds several samples, pass sample_key (an obs column).",
                             samples, {}))

        with batched(self.store):
            prov = {"tool": "scrna_load", "files": list(files)}
            self.store.number("scrna/load/n_cells", a.n_obs, "", "cells loaded", prov)
            self.store.number("scrna/load/n_genes", a.n_vars, "", "genes loaded", prov)
            self.store.number("scrna/load/n_samples", len(samples), "", "samples loaded", prov)
            self.store.number("scrna/load/n_mito_genes", int(mito.sum()), "", "mitochondrial genes", prov)
            for s in samples:
                self.store.number(f"scrna/qc/{s}/n_cells_loaded", int(n_by.get(s, 0)), "cells",
                                  f"cells loaded for {s}", prov)
            self._samples_table(a)
        return {"n_cells": a.n_obs, "n_genes": a.n_vars,
                "samples": {s: int(n_by.get(s, 0)) for s in samples},
                **({"samples_from": f"obs column {sample_key!r} (found in the file: each value is one sample; pass "
                                    "sample_key to use another column)"} if sample_key_from == "auto" else {}),
                "counts": {"raw_counts": self.counts_ok, "per_file": self.sources},
                "mito_genes": {"n": int(mito.sum()), "examples": list(map(str, a.var_names[mito][:5]))},
                "gene_names_from": sorted(set(gene_names.values())),
                "cell_ids_prefixed_with_sample": cell_ids_prefixed,
                "obs_columns": self._obs_summary(a),
                "sample_sheet": sheet_info,
                "ids": {"n_cells": "scrna/load/n_cells", "per_sample": "scrna/qc/<sample>/n_cells_loaded"},
                "findings": [f.to_dict() for f in self.load_findings]}

    def _samples_table(self, a, max_levels=50):
        """The per-sample columns of the cells' metadata (condition, disease, sex, ...: one value per sample), stored
        as scrna/samples, so a later step can compare samples by them (added_steps.py, the figures)."""
        try:
            smp = a.obs[SAMPLE].astype(str)
            cols = {}
            for c in a.obs.columns:
                if c == SAMPLE or c in ("total_counts", "n_genes", "pct_mito", "doublet_score", "predicted_doublet"):
                    continue
                v = a.obs[c]
                if pd.api.types.is_float_dtype(v) or v.nunique(dropna=True) > max_levels:
                    continue
                per = v.astype(str).groupby(smp.values, observed=True).nunique()
                if (per <= 1).all():
                    cols[c] = v.astype(str).groupby(smp.values, observed=True).first()
            if cols:
                df = pd.DataFrame(cols)
                df.insert(0, "sample", df.index.astype(str))
                self.store.table("scrna/samples", df.reset_index(drop=True),
                                 "each sample's metadata (columns of the cells with one value per sample)")
        except Exception:  # noqa: BLE001 - a convenience table; never stops loading
            pass

    def _attach_sheet(self, a, path, name):
        sh = pd.read_csv(path, dtype=str)
        sh.columns = [c.strip() for c in sh.columns]
        key = next((c for c in sh.columns if c.lower() in ("sample", "sample_id", "sample_name", "id")),
                   sh.columns[0])
        sh[key] = sh[key].map(clean_id_part)
        sh = sh.drop_duplicates(key).set_index(key)
        samples = self.sample_names_of(a)
        out = {"file": name, "columns": [c for c in sh.columns],
               "not_in_data": sorted(set(sh.index) - set(samples)),
               "missing_from_sheet": sorted(set(samples) - set(sh.index))}
        for c in sh.columns:
            if c in (SAMPLE, CLUSTER, CELL_TYPE):
                continue
            a.obs[c] = pd.Categorical(a.obs[SAMPLE].astype(str).map(sh[c]).fillna("NA").astype(str))
        return out

    @staticmethod
    def sample_names_of(a):
        return sorted(map(str, a.obs[SAMPLE].unique()))

    @staticmethod
    def _obs_summary(a):
        out = {}
        for c in a.obs.columns:
            if c in ("total_counts", "n_genes", "pct_mito"):
                continue
            col = a.obs[c]
            nun = int(col.nunique())
            d = {"n_unique": nun}
            if c != SAMPLE:
                per = col.astype(str).groupby(a.obs[SAMPLE].astype(str), observed=True).nunique()
                d["sample_level"] = bool((per <= 1).all())
            if nun <= 12:
                d["values"] = {str(k): int(v) for k, v in col.astype(str).value_counts().items()}
            elif pd.api.types.is_numeric_dtype(col):
                d["range"] = [_r(col.min()), _r(col.max())]
            out[c] = d
            if len(out) >= 40:
                out["..."] = {"more_columns": len(a.obs.columns) - 40}
                break
        return out

    def _need_loaded(self):
        if self.loaded is None:
            raise ScrnaError("call scrna_load first")
        return self.loaded

    # ---------------------------------------------------------------- QC
    def qc_summary(self, samples=None, doublets=True, plot=True):
        a = self._need_loaded()
        samples = self._samples(samples)
        self._record("qc_summary", samples=samples, doublets=doublets, plot=plot)
        obs = a.obs
        doublet_note = None
        if doublets:
            doublet_note = self._doublets()
        rows, per = [], {}
        with batched(self.store):
            for s in samples:
                o = obs[obs[SAMPLE] == s]
                d = {"n_cells": len(o)}
                for m in ("total_counts", "n_genes", "pct_mito"):
                    q = _qs(o[m])
                    d[m] = {k: _r(v, 2) for k, v in q.items()}
                    for k, v in q.items():
                        self.store.number(f"scrna/qc/{s}/{m}/{k}", v, "%" if m == "pct_mito" else "",
                                          f"{m} {k} in {s}", {"tool": "scrna_qc_summary"})
                if "doublet_score" in obs and obs.loc[o.index, "doublet_score"].notna().any():
                    pct = 100 * float(obs.loc[o.index, "predicted_doublet"].astype(bool).mean())
                    d["predicted_doublets_pct"] = _r(pct, 2)
                    self.store.number(f"scrna/qc/{s}/doublet_pct", pct, "%",
                                      f"predicted doublets in {s} (scrublet)", {"tool": "scrna_qc_summary"})
                per[s] = d
                rows.append({"sample": s, "n_cells": len(o),
                             **{f"{m}_{k}": v for m in ("total_counts", "n_genes", "pct_mito")
                                for k, v in d[m].items()}, "doublet_pct": d.get("predicted_doublets_pct")})
            sug = self._suggest(obs)
            self.qc_suggested = sug
            for k, v in sug.items():
                if v is not None:
                    self.store.number(f"scrna/qc/suggested/{k}", v, "%" if "mito" in k else "",
                                      f"suggested {k} (MAD rule)", {"tool": "scrna_qc_summary"})
            would = {}
            for s in samples:
                o = obs[obs[SAMPLE] == s]
                rem = self._fail_mask(o, sug)
                would[s] = _r(100 * rem.mean(), 1) if len(o) else None
                if len(o):
                    self.store.number(f"scrna/qc/{s}/pct_removed_by_suggested", 100 * rem.mean(), "%",
                                      f"% of {s} cells the suggested thresholds would remove",
                                      {"tool": "scrna_qc_summary"})
            self.store.table("scrna/qc/summary", pd.DataFrame(rows), "per-sample QC quantiles")
            self._qc_cells_table(obs, samples)
            if self.qc_suggested_per_sample:
                self.store.table("scrna/qc/suggested_per_sample", pd.DataFrame(
                    [{"sample": s, **{k: _r(v, 2) for k, v in th.items()}}
                     for s, th in self.qc_suggested_per_sample.items()]), "suggested thresholds per sample (MAD rule)")
        if plot:
            self._qc_figure(obs, samples)
        # samples whose quality stands out
        F = []
        try:          # populations the suggested thresholds would remove most of (e.g. high-mito tubule cells)
            crit_s = self._crit_masks(obs, sug)
            fail_s = np.zeros(len(obs), bool)
            for m_ in crit_s.values():
                fail_s |= m_
            f_ = self._qc_cluster_finding(self._qc_cluster_loss(fail_s, crit_s), "The suggested thresholds would remove")
            if f_ is not None:
                F.append(f_)
        except Exception:  # noqa: BLE001 - the check never stops QC
            pass
        med = {s: per[s]["pct_mito"]["p50"] for s in samples if per[s]["n_cells"]}
        if len(med) >= 3:
            ref = float(np.median(list(med.values())))
            hi = [s for s, m in med.items() if m is not None and m > max(3 * ref, ref + 10)]
            if hi:
                F.append(Finding("scrna.high_mito_sample", "warn",
                                 f"{_j(hi)}: median % mitochondrial reads "
                                 f"{', '.join(f'{med[s]:.1f}%' for s in hi)} against {ref:.1f}% for the typical "
                                 "sample. These cells look damaged or dying (a failed library); thresholds that "
                                 "fit the other samples remove most of them. Consider excluding the sample.",
                                 hi, {"median_pct_mito": {s: med[s] for s in hi}, "typical": ref}))
        ngm = {s: per[s]["n_genes"]["p50"] for s in samples if per[s]["n_cells"]}
        if len(ngm) >= 3:
            ref = float(np.median(list(ngm.values())))
            lo = [s for s, m in ngm.items() if m is not None and m < 0.5 * ref]
            if lo:
                F.append(Finding("scrna.low_complexity_sample", "warn",
                                 f"{_j(lo)}: median genes per cell is under half the typical sample's ({ref:.0f}); "
                                 "low library complexity.", lo, {"median_n_genes": {s: ngm[s] for s in lo}}))
        self.qc_findings = F
        ceil, ctag = self._mito_ceiling()
        res = {"samples": per, "suggested_thresholds": {k: _r(v, 2) for k, v in sug.items()},
               "suggestion_rule": "pooled over cells: genes and counts outside median +/- 5 MAD on log scale; "
                                  "% mito above median + 3 MAD (at least 5%"
                                  + (f", and at least {ceil:.0f}% for {ctag} tissue, whose tubule/parenchymal cells carry "
                                     "many mitochondria" if ceil else "")
                                  + "). The same rule per sample (scrna_filter(per_sample=true) applies it) fits samples "
                                    "of different depth. Adjust to the tissue (5-10% mito for PBMC, 20-30% for muscle "
                                    "and heart, up to 50% for kidney and liver).",
               "pct_cells_removed_by_suggested": would,
               "doublets": doublet_note,
               "ids": {"quantiles": "scrna/qc/<sample>/<metric>/<p5|p25|p50|p75|p95>",
                       "suggested": "scrna/qc/suggested/<name>"},
               "findings": [f.to_dict() for f in F]}
        if len(json.dumps(res, default=str)) > MARKERS_BUDGET:
            # many samples: medians per sample (all quantiles stored), so the result is not cut at the tool limit
            res["samples"] = {s: {"n_cells": d["n_cells"], **{f"{m}_p50": d[m]["p50"] for m in
                                                              ("total_counts", "n_genes", "pct_mito")},
                                  **({"doublets_pct": d["predicted_doublets_pct"]} if "predicted_doublets_pct" in d
                                     else {})} for s, d in per.items()}
            res["samples_note"] = "per-sample medians shown to fit; 5/25/75/95th percentiles stored (ids)"
        return res

    def _mito_ceiling(self):
        """(ceiling, tissue tag) of TISSUE_MITO_CEILING for the session's tissue, or (None, None)."""
        if "no_tissue_qc" in _ablate():
            return None, None
        hits = [(TISSUE_MITO_CEILING[t], t) for t in tissue_tags(self.tissue) if t in TISSUE_MITO_CEILING]
        return max(hits) if hits else (None, None)

    def _suggest(self, obs):
        """Suggested thresholds, pooled over cells (the returned dict) and per sample (self.qc_suggested_per_sample,
        for samples with >= QC_SAMPLE_MIN_CELLS cells): genes and counts outside median +/- 5 MAD on log scale, % mito
        above median + 3 MAD (at least 5%, and at least the tissue's ceiling for kidney, liver, heart and muscle)."""
        has_mt = bool(self.loaded.var["mito"].any())
        ceil, _ = self._mito_ceiling()

        def one(o):
            lg, lc = np.log1p(o["n_genes"].values), np.log1p(o["total_counts"].values)
            mt = o["pct_mito"].values

            def lo(v):
                return float(np.floor(np.expm1(np.median(v) - 5 * _mad(v))))

            def hi(v):
                return float(np.ceil(np.expm1(np.median(v) + 5 * _mad(v))))
            m = None
            if has_mt:
                m = max(float(np.median(mt) + 3 * _mad(mt)), 5.0)
                if ceil is not None:
                    m = max(m, ceil)
            return {"min_genes": max(lo(lg), 0.0), "max_genes": hi(lg),
                    "min_counts": max(lo(lc), 0.0), "max_counts": hi(lc), "max_pct_mito": m}
        pooled = one(obs)
        per = {}
        for s in obs[SAMPLE].astype(str).unique():
            o = obs[obs[SAMPLE].astype(str) == s]
            per[s] = one(o) if len(o) >= QC_SAMPLE_MIN_CELLS else dict(pooled)
        self.qc_suggested_per_sample = per
        return pooled

    def _qc_clusters(self):
        """A quick clustering of all loaded cells before QC (log1p CP10k, 2,000 HVG, 20 PCs, Leiden 0.5), with the top
        genes of each cluster: to see whether QC thresholds remove most of one population. Cached; None without raw
        counts or with few cells."""
        if getattr(self, "_qcc", None) is not None:
            return self._qcc
        a = self.loaded
        if a is None or not self.counts_ok or a.n_obs < 200:
            return None
        import anndata as ad
        sc = _sc()
        b = ad.AnnData(X=sparse.csr_matrix(a.X, dtype=np.float32).copy(), obs=pd.DataFrame(index=a.obs_names))
        b.var_names = a.var_names
        with _quiet():
            sc.pp.normalize_total(b, target_sum=1e4)
            sc.pp.log1p(b)
            sc.pp.highly_variable_genes(b, n_top_genes=int(min(2000, b.n_vars)), flavor="seurat")
            hv = b[:, b.var["highly_variable"].values].copy()
            sc.pp.scale(hv, max_value=10)
            sc.pp.pca(hv, n_comps=int(max(2, min(20, hv.n_vars - 1, hv.n_obs - 1))), random_state=0,
                      svd_solver="arpack")
            b.obsm["X_pca"] = hv.obsm["X_pca"]
            sc.pp.neighbors(b, n_neighbors=15, use_rep="X_pca", random_state=0)
            lab, _ = _cluster(b, 0.5, 0)
        lab = pd.Series(np.asarray(lab).astype(str), index=a.obs_names)
        X = b.X
        tops = {}
        mean_all = np.asarray(X.mean(0)).ravel()
        keep = ~pd.Index(map(str, b.var_names)).str.match(UNINFORMATIVE_GENES)
        for c in sorted(lab.unique(), key=_natural):
            m = (lab == c).values
            d = np.asarray(X[m].mean(0)).ravel() - mean_all
            d[~keep] = -np.inf
            tops[c] = [str(b.var_names[i]) for i in np.argsort(-d)[:4]]
        self._qcc = {"labels": lab, "tops": tops}
        return self._qcc

    def _qc_cluster_loss(self, fail, crit=None):
        """Pre-QC clusters (>= QC_CLUSTER_MIN_CELLS cells) that lose more than QC_CLUSTER_LOSS of their cells to a
        removal mask (aligned with self.loaded), with the criterion that removed most of them."""
        qcc = self._qc_clusters()
        if qcc is None:
            return []
        lab = qcc["labels"].values
        o = self.loaded.obs
        out = []
        for c in sorted(set(lab), key=_natural):
            m = lab == c
            n = int(m.sum())
            if n < QC_CLUSTER_MIN_CELLS:
                continue
            loss = float(fail[m].mean())
            if loss <= QC_CLUSTER_LOSS:
                continue
            by = {k: int((v & m).sum()) for k, v in (crit or {}).items()}
            main = max(by, key=by.get) if by and max(by.values()) > 0 else None
            out.append({"cluster": c, "n_cells": n, "pct_removed": round(100 * loss, 1), "top_genes": qcc["tops"][c],
                        "removed_mostly_by": main,
                        "median_pct_mito": round(float(np.median(o["pct_mito"].values[m])), 1),
                        "p90_pct_mito": round(float(np.quantile(o["pct_mito"].values[m], 0.9)), 1),
                        "p90_counts": int(np.quantile(o["total_counts"].values[m], 0.9)),
                        "p90_genes": int(np.quantile(o["n_genes"].values[m], 0.9))})
        return out

    def _qc_cluster_finding(self, hits, what):
        if not hits:
            return None
        ceil, tag = self._mito_ceiling()
        mito = [h for h in hits if h["removed_mostly_by"] == "max_pct_mito"]
        adv = ""
        if mito:
            want = max(h["p90_pct_mito"] for h in mito)
            adv = (f" The mitochondrial cutoff removed most of them (median % mito "
                   f"{', '.join(str(h['median_pct_mito']) for h in mito)}): a population with high mitochondrial content "
                   "is usually a cell type (tubule epithelium, hepatocytes, cardiomyocytes, myofibres), not dying cells"
                   + (f"; for {tag} cells up to {ceil:.0f}% is expected" if ceil else "")
                   + f". Consider max_pct_mito={max(want, ceil or 0):.0f}, or scrna_filter(per_sample=true).")
        # an upper count or gene limit: large cells (neurons, cardiomyocytes, hepatocytes) have many UMIs, not doublets
        # (v1.7 retina r2 changed the mito cutoff five times for ganglion cells removed by max_counts)
        for key, col in (("max_counts", "p90_counts"), ("max_genes", "p90_genes")):
            big = [h for h in hits if h["removed_mostly_by"] == key]
            if big:
                adv += (f" {key} removed most of pre-QC cluster(s) {', '.join(h['cluster'] for h in big)}: large cell "
                        f"types have many {'UMIs' if key == 'max_counts' else 'genes'}; their 90th percentile is "
                        f"{max(h[col] for h in big)}, so consider {key}={int(1.1 * max(h[col] for h in big))} (doublets "
                        "are removed by remove_doublets).")
        return Finding("scrna.qc_removes_cluster", "warn",
                       f"{what} most of {len(hits)} population(s) seen before QC: " + "; ".join(
                           f"pre-QC cluster {h['cluster']} ({h['n_cells']} cells; top genes "
                           f"{', '.join(h['top_genes'][:3])}): {h['pct_removed']}% removed"
                           + (f", mostly by {h['removed_mostly_by']}" if h["removed_mostly_by"] else "")
                           for h in hits) + "." + adv
                       + " Removed cells are missing from every proportion; keep them unless their markers show damage.",
                       [], {"clusters": hits})

    @staticmethod
    def _crit_masks(o, th):
        out = {}
        for k, col, op in (("min_genes", "n_genes", np.less), ("max_genes", "n_genes", np.greater),
                           ("min_counts", "total_counts", np.less), ("max_counts", "total_counts", np.greater),
                           ("max_pct_mito", "pct_mito", np.greater)):
            if th.get(k) is not None:
                out[k] = op(o[col].values, float(th[k]))
        return out

    @staticmethod
    def _fail_mask(o, th):
        m = np.zeros(len(o), bool)
        if th.get("min_genes") is not None:
            m |= o["n_genes"].values < th["min_genes"]
        if th.get("max_genes") is not None:
            m |= o["n_genes"].values > th["max_genes"]
        if th.get("min_counts") is not None:
            m |= o["total_counts"].values < th["min_counts"]
        if th.get("max_counts") is not None:
            m |= o["total_counts"].values > th["max_counts"]
        if th.get("max_pct_mito") is not None:
            m |= o["pct_mito"].values > th["max_pct_mito"]
        return m

    def _doublets(self):
        a = self.loaded
        if not self.counts_ok:
            return "skipped: scrublet needs raw counts"
        sc = _sc()
        import anndata as ad
        b = ad.AnnData(X=sparse.csr_matrix(a.X), obs=pd.DataFrame({SAMPLE: a.obs[SAMPLE].astype(str).values},
                                                                   index=a.obs_names))
        b.var_names = a.var_names
        try:
            with _quiet():
                sc.pp.scrublet(b, batch_key=SAMPLE, random_state=0)
        except Exception as e:
            # scanpy scores all samples in one call, and one small sample (fewer cells than principal components)
            # fails them all: score each sample that is large enough on its own
            skipped = self._doublets_per_sample(b, sc)
            if skipped is None:
                return f"skipped: scrublet failed offline ({type(e).__name__}: {str(e)[:120]})"
            a.obs["doublet_score"] = b.obs["doublet_score"].values
            a.obs["predicted_doublet"] = b.obs["predicted_doublet"].fillna(False).astype(bool).values
            return ("scanpy.pp.scrublet per sample (simulated doublets, expected rate 5%)"
                    + (f"; {len(skipped)} sample(s) not scored (fewer than {DOUBLET_MIN_CELLS} cells or scrublet "
                       f"failed): {_j(skipped[:8])}{' ...' if len(skipped) > 8 else ''}" if skipped else "")
                    + "; pass remove_doublets=true to scrna_filter to drop predicted doublets")
        a.obs["doublet_score"] = b.obs["doublet_score"].values
        a.obs["predicted_doublet"] = b.obs["predicted_doublet"].fillna(False).astype(bool).values
        return ("scanpy.pp.scrublet per sample (simulated doublets, expected rate 5%); "
                "pass remove_doublets=true to scrna_filter to drop predicted doublets")

    @staticmethod
    def _doublets_per_sample(b, sc):
        """Scrublet on each sample with >= DOUBLET_MIN_CELLS cells; the others get no call. Returns the samples not
        scored, or None when none could be scored."""
        score = pd.Series(np.nan, index=b.obs_names)
        pred = pd.Series(False, index=b.obs_names)
        skipped, done = [], 0
        for smp in sorted(b.obs[SAMPLE].unique(), key=_natural):
            m = (b.obs[SAMPLE] == smp).values
            if m.sum() < DOUBLET_MIN_CELLS:
                skipped.append(smp)
                continue
            sub = b[m].copy()
            try:
                with _quiet():
                    sc.pp.scrublet(sub, random_state=0, n_prin_comps=int(min(30, sub.n_obs - 1)))
            except Exception:  # noqa: BLE001
                skipped.append(smp)
                continue
            score.loc[sub.obs_names] = sub.obs["doublet_score"].values
            pred.loc[sub.obs_names] = sub.obs["predicted_doublet"].fillna(False).astype(bool).values
            done += 1
        if not done:
            return None
        b.obs["doublet_score"] = score.values
        b.obs["predicted_doublet"] = pred.values
        return skipped

    def _qc_cells_table(self, obs, samples, max_cells=20000):
        """Per-cell QC metrics (a seeded sample of at most max_cells cells) for the QC violins of the final figures
        (figures_scrna.py): sample, total UMIs, genes and % mitochondrial reads per cell."""
        o = obs[obs[SAMPLE].astype(str).isin([str(s) for s in samples])]
        idx = np.arange(len(o))
        if len(o) > max_cells:
            idx = np.sort(np.random.default_rng(0).choice(len(o), max_cells, replace=False))
        df = pd.DataFrame({"sample": o[SAMPLE].astype(str).values[idx],
                           "total_counts": np.round(o["total_counts"].to_numpy(float)[idx], 1),
                           "n_genes": o["n_genes"].to_numpy(float)[idx],
                           "pct_mito": np.round(o["pct_mito"].to_numpy(float)[idx], 3)})
        self.store.table("scrna/qc/cells", df, f"QC metrics of {len(idx):,} of {len(o):,} cells (for the QC figure)")

    def _qc_figure(self, obs, samples):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, axs = plt.subplots(1, 3, figsize=(11, 3))
        for ax, m in zip(axs, ("total_counts", "n_genes", "pct_mito")):
            ax.boxplot([obs.loc[obs[SAMPLE] == s, m].values for s in samples], showfliers=False)
            ax.set_xticks(range(1, len(samples) + 1), samples, rotation=90, fontsize=7)
            ax.set_title(m, fontsize=9)
        self.store.figure("scrna/fig/qc", fig, "QC metrics per sample")
        plt.close(fig)

    # ---------------------------------------------------------------- filter
    def filter(self, min_genes=None, max_genes=None, min_counts=None, max_counts=None, max_pct_mito=None,
               min_cells_per_gene=3, remove_doublets=False, drop_samples=None, per_sample=False,
               per_sample_thresholds=None):
        """per_sample: apply scrna_qc_summary's per-sample suggested thresholds (a threshold given here overrides that
        criterion for every sample). The recorded op holds the per-sample values, so a replay applies the same ones."""
        a = self._need_loaded()
        drop = self._samples(drop_samples) if drop_samples else []
        if per_sample and per_sample_thresholds is None:
            if not self.qc_suggested_per_sample:
                raise ScrnaError("per_sample needs scrna_qc_summary first (it computes the per-sample thresholds)")
            per_sample_thresholds = {s: {k: _r(v, 4) for k, v in th.items()}
                                     for s, th in self.qc_suggested_per_sample.items()}
        given = dict(min_genes=min_genes, max_genes=max_genes, min_counts=min_counts, max_counts=max_counts,
                     max_pct_mito=max_pct_mito)
        self._record("filter", **given, min_cells_per_gene=min_cells_per_gene,
                     remove_doublets=remove_doublets, drop_samples=drop,
                     **({"per_sample_thresholds": per_sample_thresholds} if per_sample_thresholds else {}))
        o = a.obs
        if given["max_pct_mito"] is not None and not a.var["mito"].any():
            raise ScrnaError("max_pct_mito given but the data has no mitochondrial genes")
        if per_sample_thresholds:
            smp = o[SAMPLE].astype(str).values
            th_cell = {}
            for k in given:
                if given[k] is not None:
                    th_cell[k] = np.full(len(o), float(given[k]))
                else:
                    vals = np.array([(per_sample_thresholds.get(s) or {}).get(k) for s in smp], dtype=object)
                    if any(v is not None for v in vals):
                        th_cell[k] = np.array([np.nan if v is None else float(v) for v in vals])
            crit = {}
            for k, col, op in (("min_genes", "n_genes", np.less), ("max_genes", "n_genes", np.greater),
                               ("min_counts", "total_counts", np.less), ("max_counts", "total_counts", np.greater),
                               ("max_pct_mito", "pct_mito", np.greater)):
                if k in th_cell:
                    t = th_cell[k]
                    crit[k] = np.where(np.isnan(t), False, op(o[col].values, np.nan_to_num(t)))
        else:
            crit = self._crit_masks(o, given)
        if remove_doublets:
            if "predicted_doublet" not in o:
                raise ScrnaError("no doublet calls; run scrna_qc_summary with doublets=true first")
            crit["doublet"] = o["predicted_doublet"].values.astype(bool)
        dropped = o[SAMPLE].isin(drop).values
        fail = np.zeros(a.n_obs, bool)
        for m in crit.values():
            fail |= m
        keep = ~fail & ~dropped
        if not keep.any():
            raise ScrnaError("these thresholds remove every cell; loosen them (see scrna_qc_summary)")
        b = a[keep].copy()
        ncell = np.asarray((b.X > 0).sum(0)).ravel()
        gkeep = ncell >= int(min_cells_per_gene or 0)
        b = b[:, gkeep].copy()
        b.obs[SAMPLE] = b.obs[SAMPLE].cat.remove_unused_categories()
        per, F = {}, []
        lost, few = [], []
        with batched(self.store):
            for s in self.sample_names():
                m = (o[SAMPLE] == s).values
                n0, n1 = int(m.sum()), int((keep & m).sum())
                d = {"before": n0, "after": n1, "pct_kept": _r(100 * n1 / n0, 1) if n0 else None,
                     "removed_by": {k: int((v & m).sum()) for k, v in crit.items()}}
                if s in drop:
                    d["dropped"] = True
                per[s] = d
                prov = {"tool": "scrna_filter"}
                self.store.number(f"scrna/qc/{s}/n_cells_after_filter", n1, "", f"cells kept in {s}", prov)
                if n0:
                    self.store.number(f"scrna/qc/{s}/pct_cells_kept", 100 * n1 / n0, "%",
                                      f"% of {s} cells kept by QC", prov)
                if s in drop:
                    continue
                if n0 and (n0 - n1) / n0 > MAX_LOSS_FRAC:
                    lost.append(s)
                if n1 < MIN_CELLS_AFTER_FILTER:
                    few.append(s)
            self.store.number("scrna/qc/n_cells_after_filter", b.n_obs, "", "cells kept by QC",
                              {"tool": "scrna_filter"})
            self.store.number("scrna/qc/n_genes_after_filter", b.n_vars, "", "genes kept",
                              {"tool": "scrna_filter"})
        if lost:
            kept_txt = ", ".join(f"{s}: {per[s]['pct_kept']}% kept" for s in lost)
            F.append(Finding("scrna.filter_removed_most_cells", "warn",
                             f"QC removed more than {MAX_LOSS_FRAC:.0%} of the cells of {_j(lost)} "
                             f"({kept_txt}). Either the "
                             "sample failed (exclude it) or the thresholds do not fit it; do not report its "
                             "composition as if nothing happened.",
                             lost, {s: per[s] for s in lost}))
        if few:
            F.append(Finding("scrna.too_few_cells_after_filter", "warn",
                             f"{_j(few)} keep fewer than {MIN_CELLS_AFTER_FILTER} cells after QC; their proportions "
                             "and pseudobulk profiles are unreliable.", few,
                             {"after": {s: per[s]["after"] for s in few}}))
        try:          # populations these thresholds removed most of (e.g. high-mito tubule cells at a fixed cutoff)
            f_ = self._qc_cluster_finding(self._qc_cluster_loss(fail & ~dropped, crit), "These thresholds removed")
            if f_ is not None:
                F.append(f_)
        except Exception:  # noqa: BLE001 - the check never stops QC
            pass
        self.adata = b
        self.filter_info = {"thresholds": {k: v for k, v in dict(
            min_genes=min_genes, max_genes=max_genes, min_counts=min_counts, max_counts=max_counts,
            max_pct_mito=max_pct_mito, remove_doublets=remove_doublets).items() if v not in (None, False)},
            "per_sample": per, "dropped": drop,
            **({"per_sample_thresholds": per_sample_thresholds} if per_sample_thresholds else {})}
        self.filter_findings = F
        self._reset_downstream()
        over = [k for k, v in given.items() if v is not None] if per_sample_thresholds else []
        return {"n_cells": b.n_obs, "n_genes": b.n_vars, "genes_removed": int((~gkeep).sum()),
                **({"thresholds": "per sample (scrna_qc_summary's suggestions; stored in "
                                  "scrna/qc/suggested_per_sample)"} if per_sample_thresholds else {}),
                # v1.7 meninges r3: per_sample=true together with the pooled thresholds, which replaced the per-sample
                # ones for every criterion given
                **({"per_sample_overridden": f"{', '.join(over)} given explicitly: the same value was used for every "
                                             "sample for those criteria (leave them out to use the per-sample values)"}
                   if over else {}),
                "per_sample": per,
                "ids": {"per_sample": "scrna/qc/<sample>/n_cells_after_filter",
                        "pct": "scrna/qc/<sample>/pct_cells_kept"},
                "findings": [f.to_dict() for f in F]}

    def _reset_downstream(self):
        self._ref_cache, self._mixed_cache = {}, {}
        self.celltypist = None
        self.proc = None
        self.process_info = None
        self.markers_df = {}
        self.annotation = None
        self.annot_findings = []
        self.annot_history = []
        self.split_parents = {}
        self.de_runs = {}
        self.comp_runs = {}
        self.test_findings = []

    # ---------------------------------------------------------------- process
    def process(self, n_hvg=2000, n_pcs=30, resolution=1.0, n_neighbors=15, batch_key=None, umap=False,
                seed=0):
        sc = _sc()
        base = self.adata if self.adata is not None else self._need_loaded()
        self._record("process", n_hvg=n_hvg, n_pcs=n_pcs, resolution=resolution, n_neighbors=n_neighbors,
                     batch_key=batch_key, umap=umap, seed=seed)
        if batch_key and batch_key not in base.obs.columns:
            raise ScrnaError(f"batch_key {batch_key!r} is not an obs column; columns: {list(base.obs.columns)}")
        a = base.copy()
        notes = []
        with _quiet():
            a.layers["counts"] = a.X.copy()
            if self.counts_ok:
                sc.pp.normalize_total(a, target_sum=1e4)
                sc.pp.log1p(a)
            else:
                notes.append("X is not raw counts; used as given (assumed already log-normalized)")
            n_hvg = int(min(n_hvg, a.n_vars))
            try:
                sc.pp.highly_variable_genes(a, n_top_genes=n_hvg, flavor="seurat", batch_key=batch_key)
            except Exception as e:
                raise ScrnaError(f"highly variable gene selection failed ({e}); try fewer n_hvg or no batch_key")
            hv = a[:, a.var["highly_variable"].values].copy()
            if batch_key:
                sc.pp.combat(hv, key=batch_key)
                hv.X = np.array(hv.X, dtype=np.float64, copy=True)   # combat can leave X read-only; scale is in place
                notes.append(f"ComBat correction on {batch_key} before PCA (clustering only; DE uses raw counts)")
            sc.pp.scale(hv, max_value=10)
            k = int(max(2, min(n_pcs, hv.n_vars - 1, hv.n_obs - 1)))
            sc.pp.pca(hv, n_comps=k, random_state=seed, svd_solver="arpack")
            a.obsm["X_pca"] = hv.obsm["X_pca"]
            vr = hv.uns["pca"]["variance_ratio"]
            sc.pp.neighbors(a, n_neighbors=int(n_neighbors), use_rep="X_pca", random_state=seed)
            labels, method = _cluster(a, float(resolution), seed)
            record_backend(self.store, "scrna.clustering", method)   # Leiden or the Louvain fallback: environment.json
        a.obs[CLUSTER] = pd.Categorical(labels, categories=sorted(set(labels), key=int))
        if umap:
            with _quiet():
                sc.tl.umap(a, random_state=seed)
        self.proc = a
        self.markers_df, self.annotation, self.annot_findings = {}, None, []
        self.annot_history = []
        self.split_parents = {}
        self.de_runs, self.comp_runs, self.test_findings = {}, {}, []
        self._ref_cache, self._mixed_cache = {}, {}
        clusters = self._cluster_table(CLUSTER)
        with batched(self.store):
            prov = {"tool": "scrna_process", "resolution": resolution, "n_pcs": k, "method": method}
            self.store.number("scrna/clusters/n_clusters", len(clusters), "", "clusters found", prov)
            self.store.number("scrna/process/n_hvg", n_hvg, "", "highly variable genes", prov)
            self.store.number("scrna/process/n_pcs", k, "", "principal components used", prov)
            self.store.number("scrna/process/pca_variance_pct", 100 * float(np.sum(vr)), "%",
                              "variance explained by the PCs used", prov)
            for r in clusters:
                c = r["cluster"]
                self.store.number(f"scrna/clusters/{c}/n_cells", r["n_cells"], "", f"cells in cluster {c}", prov)
                self.store.number(f"scrna/clusters/{c}/pct_of_cells", r["pct_of_cells"], "%",
                                  f"% of cells in cluster {c}", prov)
                self.store.number(f"scrna/clusters/{c}/top_sample_pct", r["top_sample_pct"], "%",
                                  f"share of cluster {c} from its largest sample ({r['top_sample']})", prov)
            self.store.table("scrna/clusters/by_sample", self._by_sample_df(CLUSTER), "cells per cluster and sample")
        if umap:
            self._umap_figure(a)
        self.process_info = {"n_hvg": n_hvg, "n_pcs": k, "resolution": resolution, "n_neighbors": n_neighbors,
                             "batch_key": batch_key, "clustering": method}
        self.process_history.append({"batch_key": batch_key, "resolution": resolution, "n_clusters": len(clusters),
                                     "dominated": [r["cluster"] for r in self._dominated_hits(CLUSTER)]})
        dom = self._dominated(CLUSTER)
        res = {**self.process_info, "n_cells": a.n_obs, "n_clusters": len(clusters),
               "pca_variance_ratio_first10": [_r(v, 4) for v in vr[:10]],
               "clusters": clusters, "notes": notes,
               "next": "scrna_markers: top genes and a suggested cell type per cluster (built-in marker reference). "
                       "Clusters given the same cell type are merged, so more clusters than cell types is fine.",
               "ids": {"cluster": "scrna/clusters/<c>/n_cells|pct_of_cells|top_sample_pct"},
               "findings": [f.to_dict() for f in dom]}
        if len(json.dumps(res, default=str)) > MARKERS_BUDGET:
            # many samples: cells per cluster and sample stay in the stored table, not in the result
            res["clusters"] = [{k: v for k, v in r.items() if k != "by_sample"} for r in clusters]
            res["ids"]["by_sample"] = "scrna/clusters/by_sample"
        return res

    def _need_proc(self):
        if self.proc is None:
            raise ScrnaError("call scrna_process first (normalize, PCA, neighbors, clustering)")
        return self.proc

    def _cluster_table(self, key):
        a = self.proc
        ct = pd.crosstab(a.obs[key], a.obs[SAMPLE])
        n = len(a.obs)
        rows = []
        for c in ct.index:
            row = ct.loc[c]
            tot = int(row.sum())
            top = row.idxmax()
            rows.append({"cluster": str(c), "n_cells": tot, "pct_of_cells": 100 * tot / n,
                         "top_sample": str(top), "top_sample_pct": 100 * float(row.max()) / tot if tot else 0.0,
                         "by_sample": {str(s): int(v) for s, v in row.items() if v}})
        for r in rows:
            r["pct_of_cells"] = _r(r["pct_of_cells"], 2)
            r["top_sample_pct"] = _r(r["top_sample_pct"], 1)
        return rows

    def _by_sample_df(self, key):
        ct = pd.crosstab(self.proc.obs[key], self.proc.obs[SAMPLE])
        ct.index = ct.index.astype(str)
        return ct.reset_index().rename(columns={key: "cluster"})

    def _dominated_hits(self, key):
        a = self.proc
        if a is None or a.obs[SAMPLE].nunique() < 2:
            return []
        share = a.obs[SAMPLE].value_counts(normalize=True)
        hits = []
        for r in self._cluster_table(key):
            exp = float(share.get(r["top_sample"], 0))
            if r["n_cells"] >= MIN_CLUSTER_CELLS and r["top_sample_pct"] / 100 >= max(DOMINATED_FRAC, 2 * exp):
                hits.append(r)
        return hits

    def _dominated(self, key):
        """Clusters made mostly of one sample when samples are otherwise mixed: a batch effect
        or a sample-specific artifact (dying cells, doublets), unless biology explains it. The message says what
        earlier clusterings showed: in the round-1 runs the model re-ran scrna_process up to 35 times, switching
        batch_key on and off, while such clusters (donor-specific cells) stayed."""
        hits = self._dominated_hits(key)
        if not hits:
            return []
        smp = sorted({r["top_sample"] for r in hits})
        seen = [h for h in self.process_history if h["dominated"]]
        with_b = sum(1 for h in seen if h["batch_key"])
        without_b = len(seen) - with_b
        if with_b and without_b:
            advice = (f"Clusters like these came out of {len(seen)} clusterings, with and without batch_key: another "
                      "scrna_process will not remove them. Name them from their markers (they are cells found in one "
                      "sample, or a donor-specific state) and acknowledge this finding with that reason.")
        elif with_b:
            advice = ("They remain with batch correction (ComBat, batch_key): they are cells found mostly in one sample "
                      "(a donor-specific state or uneven sampling) or that sample's artifact. Check its QC, then name "
                      "them from their markers and acknowledge this finding; re-clustering again will not remove them.")
        else:
            advice = ("Check the sample's QC; batch_key in scrna_process (once) shows whether batch correction removes "
                      "them. If they remain, name them from their markers and acknowledge this finding rather than "
                      "re-clustering again.")
        return [Finding("scrna.cluster_dominated_by_sample", "warn",
                        "Cluster(s) " + ", ".join(f"{r['cluster']} ({r['top_sample_pct']}% from {r['top_sample']}, "
                                                  f"{r['n_cells']} cells)" for r in hits)
                        + " come mostly from one sample. That is a batch effect or a sample-specific artifact "
                          "(damaged cells, doublets) unless a cell state really exists in that sample only. " + advice,
                        smp, {"clusters": {r["cluster"]: {"top_sample": r["top_sample"],
                                                          "top_sample_pct": r["top_sample_pct"]} for r in hits},
                              "clusterings_with_such_clusters": {"with_batch_key": with_b,
                                                                 "without_batch_key": without_b}})]

    def _figure_data(self, a, rows, tops, max_cells=20000, per_type=3, max_genes=36, groupby=CLUSTER):
        """Data for the final figures, stored as tables: a UMAP of the labeled cells (computed here, seeded, when
        the analysis did not ask for one) and a marker dot plot (each cell type's top cluster markers: mean
        expression and % of cells expressing)."""
        import scanpy as sc
        if "X_umap" not in a.obsm:
            sc.tl.umap(a, random_state=0)
        um = a.obsm["X_umap"]
        idx = np.arange(a.n_obs)
        if a.n_obs > max_cells:
            idx = np.sort(np.random.default_rng(0).choice(a.n_obs, max_cells, replace=False))
        df = pd.DataFrame({"cell_id": a.obs_names[idx].astype(str), "umap1": np.round(um[idx, 0], 3),
                           "umap2": np.round(um[idx, 1], 3), "cell_type": a.obs[CELL_TYPE].astype(str).values[idx]})
        if groupby in a.obs.columns:          # the clusters and samples, for the UMAP by cluster / by sample panels
            df["cluster"] = a.obs[groupby].astype(str).values[idx]
        if SAMPLE in a.obs.columns:
            df["sample"] = a.obs[SAMPLE].astype(str).values[idx]
        self.store.table("scrna/annotation/umap", df, f"UMAP coordinates of {len(idx):,} of {a.n_obs:,} cells "
                         "with their cell type (for the final figure)")
        genes = []
        for r in sorted(rows, key=lambda r: -r["n_cells"]):
            for g in (tops.get(r["cluster"]) or [])[:per_type]:
                if g not in genes and g in a.var_names:
                    genes.append(g)
        genes = genes[:max_genes]
        if not genes:
            return
        X = a[:, genes].X
        X = X.toarray() if sparse.issparse(X) else np.asarray(X)
        ct = a.obs[CELL_TYPE].astype(str).values
        recs = []
        for c in sorted(set(ct)):
            m = ct == c
            for j, g in enumerate(genes):
                recs.append({"cell_type": c, "gene": g, "mean_expr": round(float(X[m, j].mean()), 4),
                             "pct_expr": round(100 * float((X[m, j] > 0).mean()), 2), "n_cells": int(m.sum())})
        self.store.table("scrna/annotation/dotplot", pd.DataFrame(recs),
                         "mean expression and % of cells expressing each cell type's top markers (final figure)")

    def _umap_figure(self, a):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        um = a.obsm["X_umap"]
        fig, axs = plt.subplots(1, 2, figsize=(10, 4.5))
        for ax, key in zip(axs, (CLUSTER, SAMPLE)):
            cats = a.obs[key].astype("category")
            for i, c in enumerate(cats.cat.categories):
                m = (cats == c).values
                ax.scatter(um[m, 0], um[m, 1], s=2, label=str(c), color=plt.cm.tab20(i % 20))
            ax.set_title(key)
            ax.set_xticks([])
            ax.set_yticks([])
            ax.legend(markerscale=4, fontsize=6, loc="best")
        self.store.figure("scrna/fig/umap", fig, "UMAP by cluster and sample")
        plt.close(fig)

    # ---------------------------------------------------------------- marker reference
    def _reference(self, groupby=CLUSTER, groups=None):
        """Scores of each group (default: the clusters) against the built-in marker reference (scrna_reference.py)
        for the session's tissue, with a suggested cell type per group. Cached per clustering."""
        a = self._need_proc()
        grp = a.obs[groupby].astype(str).values if groups is None else np.asarray(groups).astype(str)
        key = (groupby, self.tissue, hashlib.sha1(grp.astype("U").tobytes()).hexdigest())
        if key in self._ref_cache:
            return self._ref_cache[key]
        tags = tissue_tags(self.tissue)
        if subtypes.is_developing(self.stage):
            tags = tags | {"developing"}      # developing-tissue reference types (fetal stage words)
        ref = reference_for(tags)
        res = score_groups(a.X, list(map(str, a.var_names)), grp, ref)
        cyc = [g for g in CYCLING if g in a.var_names]
        if len(cyc) >= 3:
            Xc = a[:, cyc].X
            det = np.asarray((Xc > 0).mean(1)).ravel() if sparse.issparse(Xc) else (np.asarray(Xc) > 0).mean(1)
            frac = pd.Series(det).groupby(grp).mean()
            for g, v in res["suggested"].items():
                v["cycling"] = bool(frac.get(g, 0) >= 0.3)
        # a suggestion never fails the label check scrna_annotate applies: when the cluster's markers rule it out (the
        # lineage vetoes, scrna_subtypes.veto; the z-score check of canonical markers for names without a lineage
        # panel), the best-scoring type they do not rule out is suggested instead
        canon = self._canonical_scores(pd.Series(grp, index=a.obs_names))
        Pd, _ = subtypes.detection_table(a.X, list(map(str, a.var_names)), grp, subtypes.panel_genes())
        pres = subtypes.lineage_presence(Pd)
        res["presence"], res["panel_detection"], res["canon"] = pres, Pd, canon
        S = res["scores"]
        pres_a = None
        for g, v in res["suggested"].items():
            if not self._label_check(v["label"], g, canon, pres, S):
                continue
            for t in S.loc[g].sort_values(ascending=False).index:
                if not self._label_check(t, g, canon, pres, S):
                    if float(S.loc[g, t]) < LOW_SCORE and "no_mixed" not in _ablate():
                        if pres_a is None:
                            pres_a = subtypes.lineage_presence(subtypes.ambient_corrected(Pd))
                        lins = _mixed_lineages(pres_a.loc[g]) if g in pres_a.index else []
                        if subtypes.lineage_of(t) not in [x for x, _ in lins]:
                            v.update(label=_mixed_label(lins) if len(lins) >= 2 else UNRESOLVED_LABEL,
                                     score=float(S.loc[g, t]), low_confidence=True,
                                     mixed=True, mixed_lineages=[x for x, _ in lins],
                                     mixed_presence=[round(p, 2) for _, p in lins],
                                     markers=[], checked=f"{v['label']} was ruled out by the cluster's lineage "
                                     f"markers, and the best type they allow ({t}, {float(S.loc[g, t]):.2f}) lacks "
                                     "its own markers")
                            break
                    ev = res["evidence"].loc[g, res["sets"][t]].sort_values(ascending=False)
                    v.update(label=t, score=float(res["scores"].loc[g, t]), low_confidence=True,
                             markers=[(m, float(res["detection"].loc[g, m])) for m in ev.index[:3]],
                             checked=f"{v['label']} was ruled out by the cluster's lineage markers")
                    break
        if "no_refine" not in _ablate():
            self._refine(res["suggested"], Pd, pres, tags, canon, S)
        # tumour samples: clusters with a clear copy-number signal are suggested as malignant cells (scrna_cnv; only
        # for the clustering itself, not for the trial splits of the mixed-cluster check)
        if groups is None and "no_cnv" not in _ablate():
            cn = self._cnv_calls(groupby, grp, pres)
            if cn is not None:
                res["cnv"] = cn
                for g, v in res["suggested"].items():
                    if g in cn["calls"].index and cn["calls"].loc[g, "call"] == "malignant":
                        c = cn["calls"].loc[g]
                        v.update(cnv_from=v["label"], label=cnv.MALIGNANT_LABEL, malignant=True, low_confidence=False,
                                 cnv_text=f"copy-number change in {c['clear_pct']:.0f}% of its tested cells "
                                          f"({c['arms']}), {c['tumour_pct']:.0f}% of cells from tumour samples")
        res["tissue"] = self.tissue
        res["tissue_tags"] = sorted(tags)
        res["n_types"] = len(res["scores"].columns)
        if len(self._ref_cache) > 8:
            self._ref_cache = {}
        self._ref_cache[key] = res
        return res

    def _tumour_flags(self):
        """(per-cell bool for the processed cells or None, metadata columns naming a cancer)."""
        a = self._need_proc()
        return cnv.tumour_cells(a.obs)

    def _cnv_calls(self, groupby, grp, pres, reference=None, force=False):
        """Copy-number calls per group (scrna_cnv module docstring), cached per clustering. Without tumour metadata,
        None (no malignant call is made), unless force (the scrna_cnv tool, which reports the scores anyway).
        reference: groups to use as the normal reference instead of the automatic choice."""
        a = self._need_proc()
        tum, cols = self._tumour_flags()
        known = tum is not None and bool(np.any(tum))
        if not known and not force:
            return None
        key = (id(a), a.n_obs, groupby, hashlib.sha1(np.asarray(grp).astype("U").tobytes()).hexdigest(),
               tuple(sorted(map(str, reference))) if reference else None, known)
        if key in self._cnv_cache:
            return self._cnv_cache[key]
        grp = np.asarray(grp).astype(str)
        ref, cand, gtum = cnv.reference_and_candidates(grp, pres, tum if known else None)
        if reference:
            want = {str(r) for r in reference}
            ref = np.array([g if g in want else None for g in grp], dtype=object)
            cand = {g for g in cand if g not in want}
        if not cand and not force:      # only immune, vascular and stromal clusters: nothing to call (saves the work)
            out = {"error": "no cluster outside the reference lineages", "calls": pd.DataFrame(columns=["call"]),
                   "tumour_columns": cols, "tumour_known": known}
            self._cnv_cache[key] = out
            return out
        try:
            st_ = cnv.part_stats(a.X, list(map(str, a.var_names)), grp, a.obs[SAMPLE].astype(str).values, ref)
        except ValueError as e:
            out = {"error": str(e), "calls": pd.DataFrame(columns=["call"]), "tumour_columns": cols,
                   "tumour_known": known}
            self._cnv_cache[key] = out
            return out
        calls = cnv.calls(st_, grp, cand, gtum, tumour_known=known)
        out = {"calls": calls, "stats": st_, "ref_groups": ref, "tumour_columns": cols, "tumour_known": known}
        if len(self._cnv_cache) > 4:
            self._cnv_cache = {}
        self._cnv_cache[key] = out
        return out

    def _label_check(self, label, g, canon, pres, scores=None):
        """Why the markers of group g rule out this name (dict: lineage, reason, genes), or None. Names of a lineage
        with a panel get the lineage veto (scrna_subtypes.veto: the lineage's markers must be detected in the cluster);
        other names (OPC, astrocyte, erythroid, fibroblast, ...) the round-1 z-score check of canonical markers. The
        z-scores depend on the dataset's composition, so they no longer decide where a lineage panel does: in round 2's
        muscle set (mostly endothelium and smooth muscle, no immune cells) a little ambient S100A8/9 made myeloid
        z-scores the highest in a skeletal-muscle cluster and fibroblast ones in lymphatic endothelium, and the suggestions
        became classical monocyte and fibroblast."""
        if is_mixed_label(label):
            return None            # names no lineage of its own (MIXED_PREFIX)
        lin = subtypes.lineage_of(label)
        spec = subtypes.panels()["lineages"].get(lin) if lin else None
        if spec is not None and not spec.get("no_veto") and pres is not None and g in pres.index \
                and "no_veto" not in _ablate():
            v = subtypes.veto(label, pres.loc[g])
            # a name whose own reference markers are clearly up keeps it when only the generic lineage panel is
            # missing (hepatocyte nuclei detect ALB and APOA1 but few keratin transcripts); a glutamatergic vs
            # GABAergic contradiction always counts
            own_min = OWN_SUPPORT if spec.get("parent") == "immune" or lin == "immune" else OWN_SUPPORT_TISSUE
            supported = scores is not None and label in scores.columns and g in scores.index and \
                float(scores.loc[g, label]) >= own_min
            if v is not None and (v.get("other") or not supported):
                return v
            # the z-score check still counts where the name's own lineage markers are not clearly expressed, absolutely
            # or next to another lineage's (a T cluster named 'B cell' with background B-cell reads); where they are
            # (lymphatic endothelium in a mostly endothelial dataset), composition-dependent z-scores do not overrule
            row = pres.loc[g]
            own = float(row[lin]) if lin in row.index else 0.0
            other = [float(row[c]) for c in row.index if not str(c).startswith("gate:")
                     and c not in (lin, spec.get("parent"))]
            clear = own >= subtypes.PRESENT_STRONG and own > subtypes.PRESENT_RATIO * max(other or [0.0])
            if v is not None or supported or clear or canon is None or g not in canon.index or \
                    not _contradicted(label, canon.loc[g]):
                return None
        if canon is not None and g in canon.index and _contradicted(label, canon.loc[g]):
            cs = canon.loc[g].round(2)
            own = canonical_type(label)
            best = cs.idxmax()
            return {"lineage": own, "reason": f"its {own} markers are not up (z {cs[own]:+.2f}) while {best} markers "
                    f"({', '.join(CANONICAL[best][:4])}) are (z {cs[best]:+.2f})", "genes": CANONICAL[best][:4]}
        return None

    def _refine(self, sug, Pd, pres, tags, canon, scores=None):
        """Subtype refinement of the suggestions (scrna_subtypes, panels in scrna_panels.json): every suggestion that is
        a panel family's broad name or one of its subtypes is scored against the family's subtype panels, over all the
        groups suggested into that family, and named by the clear best subtype (not when the family's lineage markers
        are absent, nor when the subtype would be ruled out). The scores are kept on each suggestion."""
        dev = subtypes.is_developing(self.stage, Pd)
        fams = subtypes.panels()["families"]
        pres_a = subtypes.lineage_presence(subtypes.ambient_corrected(Pd))
        members = {}
        for g, v in sug.items():
            k, _ = subtypes.family_of(v["label"], tags)
            if k is not None:
                members.setdefault(k, []).append(g)
        for k, gs in members.items():
            f = fams[k]
            S = subtypes.subtype_scores(Pd, gs, f, tags, dev)
            if S.empty or not len(S.columns):
                continue
            lin = f.get("lineage")
            gate = f"gate:{subtypes.panels()['lineages']['immune']['gate']}"
            ok = []
            for g in gs:
                v = sug[g]
                row = S.loc[g].sort_values(ascending=False)
                v["family"] = k
                v["subtype_scores"] = {t: round(float(x), 3) for t, x in row.head(3).items()}
                if f.get("require_lineage", True) and lin in pres.columns and g in pres.index:
                    if pres.loc[g, lin] < subtypes.PRESENT_MIN or \
                            (lin == "immune" and gate in pres.columns and pres.loc[g, gate] < subtypes.PRESENT_MIN):
                        continue
                ok.append(g)
                # the family's lineage markers are present above the ambient floor too (a panel's support then counts
                # as support; round-2 airway: ambient keratins gave a fibroblast cluster 76% 'epithelial' presence)
                if lin in pres_a.columns and g in pres_a.index and pres_a.loc[g, lin] >= subtypes.PRESENT_MIN:
                    v["family_lineage_ok"] = True
                pk = subtypes.pick_subtype(row)
                if pk is None:
                    # a reference subtype its own panel does not confirm falls back to the family's generic name
                    if f.get("generic") and v["label"] in f["subtypes"] and \
                            float(S.loc[g].get(v["label"], 0.0)) < subtypes.SUB_CONFIRM:
                        v.update(refined_from=v["label"], label=f["generic"], unconfirmed=True)
                    continue
                v["sub_margin"] = pk[2]
                if pk[0] == v["label"] or self._label_check(pk[0], g, canon, pres, scores):
                    continue
                v.update(refined_from=v["label"], label=pk[0], sub_score=pk[1], sub_next=pk[3],
                         markers=subtypes.subtype_markers(Pd, g, f, pk[0]))
            # an ambiguous subtype name is not merged into a clear one: a group named a subtype by the broad reference
            # whose panel cannot tell that subtype from another (within the naming margin) takes the family's generic
            # name when other groups carry that subtype clearly (round-2 muscle: a LYVE1+ ACKR1+ PLVAP+ venous-like
            # cluster, vein 0.54 vs lymphatic 0.52, took the 'lymphatic' name of a clearly lymphatic cluster)
            if f.get("generic") and "no_ambiguous" not in _ablate():
                clear = {sug[g]["label"] for g in ok if sug[g]["label"] in f["subtypes"] and "sub_margin" in sug[g]}
                for g in ok:
                    v = sug[g]
                    if v["label"] in clear and "sub_margin" not in v and not v.get("refined_from") and \
                            v["label"] in list(S.loc[g].sort_values(ascending=False).index[:2]):
                        v.update(refined_from=v["label"], label=f["generic"], ambiguous=True)
            # one population, one name: a group left at a broad name whose best subtype is one this family's other
            # groups were named takes that name (in round 2's muscle set, smooth-muscle clusters otherwise split into
            # 'smooth muscle cell' and 'vascular associated smooth muscle cell')
            used = {sug[g]["label"] for g in ok if sug[g]["label"] in f["subtypes"]}
            for g in ok:
                v = sug[g]
                if v["label"] in f["subtypes"] or v.get("ambiguous"):
                    continue
                row = S.loc[g].sort_values(ascending=False)
                best = row.index[0]
                lead = float(row.iloc[0] - (row.iloc[1] if len(row) > 1 else 0.0))
                # ... or, once the family is split into subtypes, its own best subtype when that clearly leads (round 1's
                # skin: suprabasal keratinocyte clusters were named, basal ones scored 0.21-0.29 for 'basal' with a lead
                # of 0.2-0.4 and stayed 'keratinocyte', and the rule below then reverted the whole split)
                complement = bool(used) and lead >= COMPLEMENT_LEAD and "no_complement" not in _ablate()
                if (best in used or complement) and float(row.iloc[0]) >= subtypes.SUB_CONFIRM and \
                        not self._label_check(best, g, canon, pres, scores):
                    v.update(refined_from=v.get("refined_from") or v["label"], label=best, sub_score=float(row.iloc[0]),
                             sub_margin=lead, sub_next=row.index[1] if len(row) > 1 else None, consolidated=True,
                             markers=subtypes.subtype_markers(Pd, g, f, best))
            # ... and a broad name is not split into itself and one subtype: when the groups refined from a broad name
            # all took the same subtype while other groups keep the broad name, they keep it too (round-1 lung:
            # 'visceral smooth muscle cell' beside 'smooth muscle cell' for one smooth-muscle population)
            broad = {sug[g]["label"] for g in ok if sug[g]["label"] not in f["subtypes"] and not sug[g].get("ambiguous")}
            for P in broad:
                kids = [g for g in ok if sug[g].get("refined_from") == P and sug[g]["label"] in f["subtypes"]]
                if kids and len({sug[g]["label"] for g in kids}) == 1:
                    for g in kids:
                        sug[g].update(label=P, reverted_from=sug[g]["label"], refined_from=None, consolidated=None)
            # split only when the data support it: endothelial subtype names from the panels need at least one group
            # whose subtype panel is clearly expressed (>= FAMILY_STRONG); where every panel score is weak, the groups
            # keep the generic name (reference types such as lymphatic endothelium keep theirs). Round-2 heart: blood
            # endothelium split into artery / capillary / broad at panel scores <= 0.40 (one cluster 'artery' at 0.27
            # vs capillary 0.24), where v1.6's single 'endothelial cell' matched the author; the sets whose authors
            # name the subtypes (muscle, colorectum, kidney) reach 0.54-0.84.
            if f.get("generic") and "no_family_strength" not in _ablate():
                panel_only = [t for t in S.columns if t not in REFERENCE]
                sizes = Pd.attrs.get("n") or {}
                big = [g for g in ok if sizes.get(g, subtypes.AMBIENT_MIN_CELLS) >= subtypes.AMBIENT_MIN_CELLS]
                top = float(S.loc[big, panel_only].max().max()) if big and panel_only else 0.0
                if top < FAMILY_STRONG:
                    for g in ok:
                        v = sug[g]
                        if v["label"] in panel_only:
                            v.update(refined_from=v.get("refined_from") or v["label"], label=f["generic"],
                                     weak_family=True)
        self._refine_level2(sug, Pd, pres, tags, canon, scores, dev)
        return sug

    def _refine_level2(self, sug, Pd, pres, tags, canon, scores, dev):
        """Second refinement level (scrna_panels.json families with level 2, blood and lymphoid tissue only): a group
        named a level-2 family's parent (CD4 T, CD8 T, NK, conventional DC, B cell) takes the clear best subset
        (naive / central memory / effector memory, CD56bright / CD56dim, cDC1 / cDC2, naive / memory B), scored over
        all the groups with that parent by scrna_subtypes.pick_subtype's rule; otherwise the level-1 name stays."""
        members = {}
        for g, v in sug.items():
            k, f = subtypes.family_of(v["label"], tags, dev, level=2)
            if k is not None and v["label"] in f["parents"]:
                members.setdefault(k, []).append(g)
        fams = subtypes.panels()["families"]
        for k, gs in members.items():
            f = fams[k]
            S = subtypes.subtype_scores(Pd, gs, f, tags, dev)
            if S.empty or not len(S.columns):
                continue
            for g in gs:
                v = sug[g]
                row = S.loc[g].sort_values(ascending=False)
                v["subset_family"] = k
                v["subset_scores"] = {t: round(float(x), 3) for t, x in row.head(3).items()}
                pk = subtypes.pick_subtype(row)
                if pk is None or pk[0] == v["label"] or self._label_check(pk[0], g, canon, pres, scores):
                    continue
                v.update(subset_of=v["label"], refined_from=v.get("refined_from") or v["label"], label=pk[0],
                         subset_score=pk[1], subset_margin=pk[2], subset_next=pk[3],
                         markers=subtypes.subtype_markers(Pd, g, f, pk[0]))

    def _split(self, cluster, resolution=SPLIT_RESOLUTION, seed=0, groupby=CLUSTER):
        """Leiden on the kNN graph of one cluster's own cells (its PCA coordinates). Returns sub-labels or None."""
        import anndata as ad
        sc = _sc()
        a = self.proc
        m = (a.obs[groupby].astype(str) == str(cluster)).values
        n = int(m.sum())
        if n < 10:
            return None
        b = ad.AnnData(obs=pd.DataFrame(index=a.obs_names[m]), obsm={"X_pca": np.asarray(a.obsm["X_pca"])[m]})
        with _quiet():
            sc.pp.neighbors(b, n_neighbors=int(min(15, n - 1)), use_rep="X_pca", random_state=seed)
            lab, _ = _cluster(b, float(resolution), seed)
        return pd.Series(np.asarray(lab).astype(str), index=a.obs_names[m])

    def _gate_split(self, cluster, own, groupby=CLUSTER):
        """Per-cell marker gates of a T or NK cluster (GATE_* constants): a Series over the cluster's cells of 'NK',
        'CD4', 'CD8' or None (undecided). T vs NK by the share of each panel a cell detects (a lead of GATE_LEAD),
        then, among T cells, CD8 when CD8A and CD8B are both detected and CD4/CD40LG not, CD4 when CD4 or CD40LG is
        detected and neither CD8A nor CD8B. An undecided cell
        takes the majority of its decided neighbours in the cluster (kNN graph) when at least GATE_NEIGHBOUR_DECIDED
        of its neighbour weight is decided (a T cell only from CD4/CD8 neighbours). A T cell that stays undecided
        between CD4 and CD8 is 'T': in shallow data (about 400 UMI per cell) CD8A and CD8B are rarely both detected,
        and CD8 T cells inside an NK cluster were kept NK (PROTOCOL.md 2026-12-31). None when the cluster is not T or
        NK, or a gate's genes are missing."""
        a = self.proc
        if subtypes.lineage_of(own) not in ("T cell", "NK cell"):
            return None
        m = (a.obs[groupby].astype(str) == str(cluster)).values
        if int(m.sum()) < 10:
            return None
        upper = {}
        for gname in a.var_names:
            upper.setdefault(str(gname).upper(), gname)
        idx = np.nonzero(m)[0]

        def det(genes):
            gs = [upper[g] for g in genes if g in upper]
            if not gs:
                return None
            X = a[idx, gs].X
            X = X.toarray() if sparse.issparse(X) else np.asarray(X)
            return (X > 0).astype(float)
        t, k, c8, c4 = det(GATE_T), det(GATE_NK), det(GATE_CD8), det(GATE_CD4)
        if t is None or k is None or c8 is None or c4 is None:
            return None
        ts, ks = t.mean(1), k.mean(1)
        is_t, is_nk = ts - ks >= GATE_LEAD, ks - ts >= GATE_LEAD
        d8, any8, d4 = c8.min(1) > 0, c8.max(1) > 0, c4.max(1) > 0
        keys = np.array(["NK", "CD4", "CD8"])
        lab = np.full(len(idx), -1)
        lab[is_nk] = 0
        lab[is_t & d4 & ~any8] = 1
        lab[is_t & d8 & ~d4] = 2
        if "connectivities" in a.obsp:
            W = sparse.csr_matrix(a.obsp["connectivities"])[idx][:, idx]
            tot = np.asarray(W.sum(1)).ravel()
            one = np.zeros((len(idx), 3))
            one[lab >= 0, lab[lab >= 0]] = 1.0
            V = np.asarray(W @ one)
            dec = V.sum(1) / np.maximum(tot, 1e-12)
            und = (lab < 0) & (dec >= GATE_NEIGHBOUR_DECIDED)
            Vt = V.copy()
            Vt[is_t, 0] = -1.0                # a T cell is not made NK by its neighbours
            best = Vt.argmax(1)
            ok = und & (Vt[np.arange(len(idx)), best] > 0)
            lab = np.where(ok, best, lab)
        if "no_gate_t" not in _ablate():
            lab = np.where((lab < 0) & is_t, 3, lab)
        keys = np.array(["NK", "CD4", "CD8", "T"])
        out = np.where(lab >= 0, keys[np.clip(lab, 0, 3)], None)
        return pd.Series(out, index=a.obs_names[idx], dtype=object)

    def _level1(self, label, tags):
        """The level-1 name of a level-2 subset (naive CD4 T -> CD4 T, regulatory T -> CD4 T, MAIT -> CD8 T), in any
        tissue (the level-2 families are used for naming in blood and lymphoid organs only)."""
        _, f = subtypes.family_of(label, set(tags or ()) | {"blood", "lymphoid"}, level=2)
        if f is not None and label in f["subtypes"] and label not in f["parents"]:
            return f["parents"][0]
        return label

    def _gate_parts(self, c, own, grp, groupby, tags, base=None):
        """A T or NK cluster in which the marker gates (_gate_split) find cells of another of CD4 T, CD8 T and NK than
        their current name, as many as the mixed-cluster rule asks of a part (SPLIT_MIN_PART cells and SPLIT_MIN_FRAC
        of the cluster): {"parts", "cells", "gated"} as _mixed_detail gives. base: each cell's current name (the parts
        of a re-clustering of one family; default the cluster's name), which a cell keeps unless the gates say
        otherwise; the gated cells are named by their own reference suggestion when that is the gate's type or one of
        its subsets, else by the gate's type. None when no gated part is large enough."""
        gs = self._gate_split(c, own, groupby)
        if gs is None:
            return None
        base = pd.Series(own, index=gs.index, dtype=object) if base is None else \
            base.reindex(gs.index).fillna(own).astype(object)

        def keep(label):
            b = self._level1(label, tags)
            k = next((x for x, t in GATE_TYPES.items() if t == b), None)
            # a T type outside CD4 / CD8 (gamma-delta T cells, mostly CD4- CD8-, some CD8+) is split from NK cells only
            # a T cell the gates leave undecided between CD4 and CD8 ('T') stays in any T-cell group
            return {k} | ({"CD4", "CD8"} if k is None and subtypes.lineage_of(b) == "T cell" else set()) | \
                ({"T"} if subtypes.lineage_of(b) == "T cell" else set())
        ks = {lab: keep(lab) for lab in base.unique()}
        over = pd.Series([x if x is not None and x not in ks[b] else None for x, b in zip(gs.values, base.values)],
                         index=gs.index, dtype=object)
        floor = max(SPLIT_MIN_PART, SPLIT_MIN_FRAC * len(gs))
        vc = over.dropna().value_counts()
        big = [x for x, v in vc.items() if v >= floor]
        over = over.where(over.isin(big), None)
        moved = over.notna()
        if not moved.any():
            return None
        g2 = grp.copy()
        g2.loc[over.index[moved]] = c + "/" + over[moved].astype(str).values
        r2 = self._reference(groupby, groups=g2.values)
        names = {}
        for x in big:
            want = GATE_TYPES[x]
            s2 = r2["suggested"].get(f"{c}/{x}")
            lab = s2["label"] if s2 is not None else want
            same = self._level1(lab, tags) == self._level1(want, tags) or \
                (x == "T" and subtypes.lineage_of(lab) == "T cell")    # T cells of an NK cluster: the part's T type
            names[x] = lab if same else want
        cells = base.copy()
        cells[moved] = over[moved].map(names)
        if cells.nunique() < 2:
            return None
        parts = cells.value_counts()
        return {"parts": {str(t): int(v) for t, v in parts.items()}, "cells": cells, "gated": True}

    def _mixed(self, groupby=CLUSTER):
        """Clusters whose cells fall into distinct reference types when re-clustered within the cluster: each part
        has >= SPLIT_MIN_PART cells and SPLIT_MIN_FRAC of the cluster and scores >= SPLIT_MIN_SCORE for its type;
        a type and its parent count as one, and two subtypes of one type only with a clear margin. Returns
        {cluster: {type: n_cells}}."""
        return {c: m["parts"] for c, m in self._mixed_detail(groupby).items()}

    def _mixed_detail(self, groupby=CLUSTER):
        """_mixed with, per mixed cluster, the label of each of its cells (its part's type; parts below the size floor
        keep the cluster's type): {cluster: {"parts": {type: n}, "cells": Series}}. Two subtypes of one panel family
        (capillary vs venous endothelium) count as different only with a clear subtype margin. Cached per clustering."""
        a = self._need_proc()
        grp = a.obs[groupby].astype(str)
        key = (groupby, self.tissue, hashlib.sha1(grp.values.astype("U").tobytes()).hexdigest())
        if key in self._mixed_cache:
            return self._mixed_cache[key]
        base = self._reference(groupby)
        sug, par = base["suggested"], base["parents"]
        tags = set(base.get("tissue_tags") or ())

        def panel_family(t):
            return subtypes.family_of(t, tags)[0]
        out = {}
        for c, info in sug.items():
            n = int((grp == c).sum())
            if n < SPLIT_MIN_CELLS or info.get("malignant"):
                continue        # malignant clusters (copy-number calls) are not split into normal subtypes
            leiden = self._split_parts(c, info, n, grp, groupby, sug, par, tags)
            # T and NK cells that one cluster holds although their lineage genes differ (naive CD4 and CD8 T cells;
            # effector-memory CD8 T, CD4 CTL and NK cells) are split by those genes cell by cell (_gate_parts): a
            # re-clustering on the shared PCA does not separate them. A re-clustering that finds another lineage
            # (a cluster to split) is kept; one that finds subtypes of one family (CD4 T and Treg) is the base the
            # gates correct.
            fams = {panel_family(t) for t in leiden["parts"]} if leiden is not None else set()
            if (leiden is None or (len(fams) == 1 and None not in fams)) and "no_gate" not in _ablate():
                gp = self._gate_parts(c, info["label"], grp, groupby, tags,
                                      base=leiden["cells"] if leiden is not None else None)
                if gp is not None:
                    leiden = gp
            if leiden is not None:
                out[c] = leiden
        if len(self._mixed_cache) > 4:
            self._mixed_cache = {}
        self._mixed_cache[key] = out
        return out

    def _split_parts(self, c, info, n, grp, groupby, sug, par, tags):
        """_mixed_detail's re-clustering of one cluster: {"parts", "cells"} when it holds at least two reference
        types as large as the mixed-cluster rule asks, else None."""
        fam = lambda t: par.get(t, t)  # noqa: E731

        def panel_family(t):
            return subtypes.family_of(t, tags)[0]
        sub = self._split(c, groupby=groupby)
        if sub is None or sub.nunique() < 2:
            return None
        g2 = grp.copy()
        g2.loc[sub.index] = c + "/" + sub.values
        r2 = self._reference(groupby, groups=g2.values)
        own = info["label"]
        parts, part_label = {}, {}
        for k, nk in sub.value_counts().items():
            s2 = r2["suggested"][f"{c}/{k}"]
            lab = s2["label"] if s2["score"] >= SPLIT_MIN_SCORE else own
            # a part whose own markers rule out the cluster's type is not that type, even when its own best type
            # scores low (a T-cell part of a dendritic-cell cluster in the PBMC development sets): it counts as
            # its own suggestion
            if lab == own and s2["label"] != own and "no_part_veto" not in _ablate() and \
                    not is_mixed_label(s2["label"]) and \
                    subtypes.lineage_of(s2["label"]) != subtypes.lineage_of(own) and \
                    self._label_check(own, f"{c}/{k}", r2.get("canon"), r2.get("presence"), r2.get("scores")):
                lab = s2["label"]
            pf = panel_family(lab)
            if lab != own and pf is not None and pf == panel_family(own) and \
                    (lab not in REFERENCE or own not in REFERENCE):
                # subtypes of one panel family: a split needs a clear subtype margin
                if s2.get("refined_from") is None or (s2.get("sub_margin") or 0) < SPLIT_SUB_GAP:
                    lab = own
            elif fam(lab) == fam(own) and lab != own:
                sibs = [x for x in r2["kids"].get(fam(lab), []) if x != lab]
                clear = lab in r2["spec"] and sibs and \
                    r2["spec"][lab][f"{c}/{k}"] - max(r2["spec"][x][f"{c}/{k}"] for x in sibs) >= SPLIT_SIBLING_GAP
                if not clear:
                    lab = own
            parts[lab] = parts.get(lab, 0) + int(nk)
            part_label[k] = lab
        floor = max(SPLIT_MIN_PART, SPLIT_MIN_FRAC * n)
        fl = {t: floor for t in parts}
        if "no_lineage_floor" not in _ablate():
            # a part of another lineage needs a smaller share of a large cluster (recent-papers RA PBMC run: 830
            # dendritic cells stayed inside a CD4 T cluster)
            own_lin = subtypes.lineage_of(own)
            for t in parts:
                if t != own and not is_mixed_label(t) and subtypes.lineage_of(t) != own_lin:
                    fl[t] = max(SPLIT_MIN_PART, SPLIT_LINEAGE_FRAC * n)
        big = {t: v for t, v in parts.items() if v >= fl[t]}
        if len(big) >= 2:
            small = {t for t, v in parts.items() if v < fl[t]}
            cells = sub.map(lambda k: own if part_label[k] in small else part_label[k])
            return {"parts": dict(sorted(parts.items(), key=lambda kv: -kv[1])), "cells": cells}
        return None

    def subcluster(self, clusters, resolution=SPLIT_RESOLUTION, seed=0):
        """Re-cluster the given clusters within their own cells (Leiden on their kNN graph); cluster c becomes
        c.0, c.1, ... Markers and annotation of the old clustering are cleared."""
        a = self._need_proc()
        if isinstance(clusters, (str, int)):
            clusters = [clusters]
        clusters = [str(c) for c in clusters]
        have = set(a.obs[CLUSTER].astype(str))
        bad = [c for c in clusters if c not in have]
        if bad:
            raise ScrnaError(f"no cluster(s) {bad}; clusters are {sorted(have, key=_natural)}")
        self._record("subcluster", clusters=clusters, resolution=resolution, seed=seed)
        try:      # the type each cluster had before the split, for its parts whose own markers name none
            before = self._reference(CLUSTER)["suggested"]
            for c in clusters:
                if c in before:
                    self.split_parents[c] = {k: before[c].get(k) for k in ("label", "score", "next", "margin",
                                                                           "refined_from")}
        except Exception:  # noqa: BLE001 - without it, parts keep their own suggestions
            pass
        lab = a.obs[CLUSTER].astype(str).copy()
        split = {}
        for c in clusters:
            sub = self._split(c, resolution, seed)
            if sub is None or sub.nunique() < 2:
                split[c] = {c: int((lab == c).sum())}
                continue
            lab.loc[sub.index] = c + "." + sub.values
            split[c] = {f"{c}.{k}": int(v) for k, v in sorted(sub.value_counts().items(), key=lambda kv: _natural(kv[0]))}
        a.obs[CLUSTER] = pd.Categorical(lab.values, categories=sorted(set(lab), key=_natural))
        self.markers_df, self.annotation, self.annot_findings = {}, None, []
        self.annot_history = []
        self.de_runs, self.comp_runs, self.test_findings = {}, {}, []
        self._ref_cache, self._mixed_cache = {}, {}
        clusters_tab = self._cluster_table(CLUSTER)
        with batched(self.store):
            prov = {"tool": "scrna_subcluster", "resolution": resolution}
            self.store.number("scrna/clusters/n_clusters", len(clusters_tab), "", "clusters found", prov)
            for r in clusters_tab:
                c = r["cluster"]
                self.store.number(f"scrna/clusters/{c}/n_cells", r["n_cells"], "", f"cells in cluster {c}", prov)
                self.store.number(f"scrna/clusters/{c}/pct_of_cells", r["pct_of_cells"], "%",
                                  f"% of cells in cluster {c}", prov)
            self.store.table("scrna/clusters/by_sample", self._by_sample_df(CLUSTER), "cells per cluster and sample")
        return {"split": split, "n_clusters": len(clusters_tab), "resolution": resolution,
                "ids": {"cluster": "scrna/clusters/<c>/n_cells|pct_of_cells"}}

    def _split_ancestor(self, cluster):
        """(ancestor cluster, its suggestion) for a part of a split cluster: the nearest cluster it was split from
        (c.1.0 -> c.1 -> c) whose suggestion the markers supported; None otherwise."""
        parts = str(cluster).split(".")
        for depth in range(len(parts) - 1, 0, -1):
            anc = ".".join(parts[:depth])
            v = self.split_parents.get(anc)
            if v is not None and v.get("label") is not None and not unsupported(v):
                return anc, v
        return None

    def _suggestions(self, groupby=CLUSTER):
        """The reference suggestion per group, with unsupported ones (scrna_reference.unsupported) resolved so that
        accepting them does not merge cells the markers cannot type into a real type:
        - a part of a split cluster keeps the type of the cluster it was split from (a split needs markers to back
          it: in round 1, fibroblast parts with ambient immunoglobulin or IL1R1 reads were named plasma cell or
          innate lymphoid cell);
        - otherwise, when a supported cluster has the same suggested type, the unsupported one is kept apart as
          '<type> (low confidence)' (round 1: 2,000 fetal nephron-progenitor cells scored 0.08 for fibroblast and were
          merged with the real fibroblasts; hepatic stellate cells scored as hepatocyte through ambient RNA);
        - otherwise it takes the best reference type of the broad type its canonical markers clearly show
          (_canonical_fallback), or else '<type> (low confidence)': never its plain name.
        A suggestion scoring below its next type is flagged low confidence (below_next).
        Returns (suggestions, reference result)."""
        ref = self._reference(groupby)
        sug = {g: dict(v) for g, v in ref["suggested"].items()}
        if groupby != CLUSTER:
            return sug, ref
        # a suggestion its subtype panel clearly confirms counts as supported (round-2 forebrain organoid: radial glia
        # clusters with a clear radial-glia panel score but a low broad-reference score were kept apart as a
        # '(low confidence)' twin of the same population)
        unsup = {g for g, v in sug.items() if unsupported(v) and not v.get("malignant") and not v.get("mixed")
                 and not (_panel_confirms(v) and "no_panel_support" not in _ablate())}
        inherited = set()
        for g in sorted(unsup, key=_natural):
            anc = self._split_ancestor(g)
            # not a type the part's own markers rule out (round-2 retina: a part with PTPRC in 13% of its cells
            # inherited 'macrophage', and scrna_annotate then blocked the accepted suggestion)
            if anc is not None and not self._label_check(anc[1]["label"], g, ref.get("canon"), ref.get("presence"),
                                                         ref.get("scores")):
                sug[g].update(label=anc[1]["label"], own_label=sug[g]["label"], from_parent=anc[0])
                inherited.add(g)
        supported = {v["label"] for g, v in sug.items() if g not in unsup or g in inherited}
        for g in sorted(unsup - inherited, key=_natural):
            if sug[g]["label"] in supported:
                sug[g].update(kept_apart=sug[g]["label"], label=f"{sug[g]['label']} {LOW_CONFIDENCE_TAG}")
                continue
            # alone, an unsupported suggestion is never accepted under its plain name: it takes the best reference type
            # of the broad type its canonical markers clearly show, or else the low-confidence tag (recent-papers RA
            # PBMC set: B-cell clusters were suggested 'skeletal muscle fiber' at a low score and accepted as such)
            fb = self._canonical_fallback(g, sug[g]["label"], ref)
            if fb is not None:
                sug[g].update(unsupported_from=sug[g]["label"], label=fb[0], canonical_type=fb[1], low_confidence=True)
            else:
                sug[g].update(unsupported_alone=sug[g]["label"], label=f"{sug[g]['label']} {LOW_CONFIDENCE_TAG}",
                              low_confidence=True)
        # a suggestion scoring below the next type of another group (after a lineage-check fallback or a refinement)
        # is flagged: the reference itself prefers the other type
        for v in sug.values():
            if v.get("next_score") is not None and v.get("score") is not None and v["score"] < v["next_score"]:
                v.update(below_next=True, low_confidence=True)
        return sug, ref

    def _canonical_fallback(self, g, label, ref):
        """(reference type, canonical type) for group g when its canonical markers clearly show a broad type other than
        the label's (best z >= CONTRADICT_MIN, CONTRADICT_GAP above the label's own type, which is not up): the
        best-scoring reference type of that broad type that the label check does not rule out. None otherwise."""
        canon, S = ref.get("canon"), ref.get("scores")
        if canon is None or S is None or g not in canon.index or g not in S.index:
            return None
        cs = canon.loc[g].round(2)
        best = cs.idxmax()
        own = canonical_type(label)
        if best == own or cs[best] < CONTRADICT_MIN:
            return None
        if own is not None and own in cs.index and (cs[best] - cs[own] < CONTRADICT_GAP or cs[own] >= LABEL_OWN_MAX):
            return None
        for t in S.loc[g].sort_values(ascending=False).index:
            if canonical_type(t) == best and not self._label_check(t, g, canon, ref.get("presence"), S):
                return t, best
        return None

    def _suggestion_text(self, v):
        txt = f"{v['label']} ({', '.join(f'{g} {100 * p:.0f}%' for g, p in v['markers'])})"
        if v.get("mixed"):
            pres = ", ".join(f"{x} {100 * p:.0f}%" for x, p in zip(v.get("mixed_lineages") or [],
                                                                   v.get("mixed_presence") or []))
            return (f"{v['label']}: {v.get('checked', '')}; lineages detected: {pres or 'none'} (share of cells "
                    "detecting their two best markers): possible doublets or low-quality cells. Split it with "
                    "scrna_subcluster, or name it from its top markers if they show one type")
        if v.get("cycling"):
            txt += "; cycling"
        if v.get("from_parent") is not None:
            txt += (f"; its own markers name no type (best {v['own_label']} {v['score']:.2f}), so it keeps the type "
                    f"of cluster {v['from_parent']} it was split from")
        elif v.get("kept_apart"):
            txt += (f"; its markers do not support {v['kept_apart']} (score {v['score']:.2f}, next {v['next']}): kept "
                    f"apart from the {v['kept_apart']} clusters; name it from its top markers if they show a type")
        elif v.get("unsupported_from"):
            txt += (f"; its markers do not support {v['unsupported_from']} (score {v['score']:.2f}) and its canonical "
                    f"{v['canonical_type']} markers are clearly up, so the best {v['canonical_type']} type")
        elif v.get("unsupported_alone"):
            txt += (f"; its markers do not support {v['unsupported_alone']} (score {v['score']:.2f}, next {v['next']}): "
                    "name it from its top markers if they show a type")
        elif v["low_confidence"]:
            txt += f"; low confidence, next {v['next']}"
        if v.get("below_next"):
            txt += f"; scores below the next type ({v['next']} {v['next_score']:.2f})"
        if v.get("ambiguous"):
            txt += (f"; the reference said {v['refined_from']}, but its panel cannot tell that from the next subtype "
                    "while other clusters carry it clearly, so the generic name")
        elif v.get("unconfirmed"):
            txt += f"; the reference said {v['refined_from']}, which its panel does not confirm, so the generic name"
        elif v.get("weak_family"):
            txt += (f"; best subtype {v['refined_from']}, but no cluster's subtype panel is clearly expressed in these "
                    "data, so the generic name")
        elif v.get("refined_from") and v.get("sub_margin") is not None:
            txt += f"; subtype of {v['refined_from']} by its panel (next {v.get('sub_next')}, margin {v['sub_margin']:.2f})"
        if v.get("subset_of"):
            txt += f"; subset of {v['subset_of']} by its panel (next {v.get('subset_next')}, margin {v['subset_margin']:.2f})"
        if v.get("malignant"):
            txt += f"; tumour sample: {v['cnv_text']} (markers alone: {v['cnv_from']}; see scrna_cnv)"
        if v.get("celltypist"):
            txt += f"; CellTypist: {v['celltypist']}"
        if v["label"] in GENERIC_TYPES:
            txt += "; broad type: name the specific type if the markers show one"
        return txt

    def _store_reference(self, ref, groupby, sug=None):
        base = f"scrna/reference/{clean_id_part(groupby)}"
        rows = []
        with batched(self.store):
            prov = {"tool": "scrna_markers", "reference": REFERENCE_VERSION, "tissue": self.tissue}
            self.store.text("scrna/reference/version", REFERENCE_VERSION, "built-in marker reference version", prov)
            for g, v in (sug if sug is not None else ref["suggested"]).items():
                gid = f"{base}/{clean_id_part(g)}"
                self.store.text(gid + "/label", v["label"], f"suggested cell type of {groupby} {g}", prov)
                self.store.number(gid + "/score", v["score"], "", f"reference score of {v['label']} in {groupby} {g}",
                                  prov)
                rows.append({"group": g, "suggested": v["label"], "score": round(v["score"], 4),
                             "next": v["next"], "next_score": None if v["next_score"] is None else round(v["next_score"], 4),
                             "markers": "; ".join(f"{m} {100 * p:.0f}%" for m, p in v["markers"]),
                             "low_confidence": v["low_confidence"], "cycling": v.get("cycling", False),
                             "note": (f"split from {v['from_parent']} (own best: {v['own_label']})"
                                      if v.get("from_parent") is not None else
                                      f"malignant: {v['cnv_text']} (markers: {v['cnv_from']})" if v.get("malignant") else
                                      f"kept apart from supported {v['kept_apart']}" if v.get("kept_apart") else ""),
                             "refined_from": v.get("refined_from") or "",
                             "subtype_scores": "; ".join(f"{t} {s:.2f}" for t, s in
                                                         (v.get("subtype_scores") or {}).items())})
            self.store.table(base, pd.DataFrame(rows), f"suggested cell type per {groupby} (built-in marker reference)")
        self.reference_table = pd.DataFrame(rows)
        return base

    # ---------------------------------------------------------------- markers
    def markers(self, groupby=CLUSTER, n=10, method="wilcoxon", include_uninformative=False, budget=MARKERS_BUDGET,
                tissue=None):
        sc = _sc()
        a = self._need_proc()
        if groupby not in a.obs.columns:
            raise ScrnaError(f"no obs column {groupby!r}; columns: {list(a.obs.columns)}")
        if tissue:
            self.tissue = str(tissue)
            self._ref_cache, self._mixed_cache = {}, {}
        self._record("markers", groupby=groupby, n=n, method=method,
                     include_uninformative=include_uninformative, **({"tissue": tissue} if tissue else {}))
        sizes = a.obs[groupby].astype(str).value_counts()
        ok = [g for g in sizes.index if sizes[g] >= 3]
        if len(ok) < 2:
            raise ScrnaError(f"{groupby} needs at least 2 groups with >= 3 cells")
        b = a[a.obs[groupby].astype(str).isin(ok)].copy()
        b.obs[groupby] = pd.Categorical(b.obs[groupby].astype(str))
        with _quiet():
            sc.tl.rank_genes_groups(b, groupby, method=method, pts=True, use_raw=False, key_added="rgg")
            df = sc.get.rank_genes_groups_df(b, group=None, key="rgg")
        if "group" not in df:
            df.insert(0, "group", ok[0])
        df = df.rename(columns={"names": "gene", "logfoldchanges": "log2fc", "pvals_adj": "padj",
                                "pct_nz_group": "pct_in", "pct_nz_reference": "pct_out"})
        df["pct_in"] *= 100
        df["pct_out"] *= 100
        keep = df["log2fc"] > 0
        if not include_uninformative:
            # mitochondrial, ribosomal-protein and nuclear-lncRNA genes rank high in damaged or
            # high-depth clusters but say nothing about cell type; they are left out of the list
            keep &= ~df["gene"].astype(str).str.match(UNINFORMATIVE_GENES)
        top = (df[keep].sort_values(["group", "scores"], ascending=[True, False])
               .groupby("group", observed=True).head(int(n)))
        self.markers_df[groupby] = df
        out = {}
        base = f"scrna/markers/{clean_id_part(groupby)}"
        with batched(self.store):
            for g, sub in top.groupby("group", observed=True):
                out[str(g)] = [f"{r.gene} (log2FC {r.log2fc:.2f}, {r.pct_in:.0f}% vs {r.pct_out:.0f}%)"
                               for r in sub.itertuples()]
                for r in sub.itertuples():
                    gid = f"{base}/{clean_id_part(g)}/{clean_id_part(r.gene)}"
                    self.store.number(gid + "/log2fc", r.log2fc, "", f"log2FC of {r.gene} in {groupby} {g}",
                                      {"tool": "scrna_markers"})
                    self.store.number(gid + "/pct_in", r.pct_in, "%", f"% of {groupby} {g} cells expressing {r.gene}",
                                      {"tool": "scrna_markers"})
            self.store.table(base, top[["group", "gene", "log2fc", "pct_in", "pct_out", "padj", "scores"]],
                             f"top markers per {groupby}")
        res = {"groupby": groupby, "method": f"{method} rank test, each group vs all other cells",
               "format": "gene (log2FC vs rest, % cells expressing in group vs rest)",
               "markers": {g: out[g] for g in sorted(out, key=_natural)},
               "skipped_groups": [g for g in sizes.index if g not in ok],
               "ids": {"marker": f"{base}/<group>/<gene>/log2fc|pct_in", "table": base}}
        try:
            extra = self._markers_suggestions(groupby)
            res["ids"].update(extra.pop("ids"))
            res.update(extra)
        except Exception as e:  # noqa: BLE001 - the suggestion never stops the marker table
            res["suggested_note"] = f"no reference suggestion ({type(e).__name__}: {str(e)[:120]})"
        return self._fit_markers(res, int(n), base, budget)

    @staticmethod
    def _fit_markers(res, n, table, budget=MARKERS_BUDGET):
        """Keep a markers result inside the tool-result budget (all genes stay stored in `table`): fewer genes per
        group, then no separate suggested_mapping (each suggestion starts with its type), then a shorter gene
        format."""
        def size():
            return len(json.dumps(res, default=str))
        full = dict(res["markers"])
        k = n
        if size() > budget and isinstance(res.get("named_part_by_part"), dict):
            res["named_part_by_part"] = sorted(res["named_part_by_part"], key=_natural)   # ids only; parts are stored
        while size() > budget and k > 5:
            k -= 1
            res["markers"] = {g: v[:k] for g, v in full.items()}
        if size() > budget and "suggested_mapping" in res:
            res.pop("suggested_mapping")
            res["suggestion_rule"] = res.get("suggestion_rule", "") + " (suggested_mapping left out to fit; each " \
                                                                      "suggestion starts with its cell type)"
        while size() > budget and k > 3:
            k -= 1
            res["markers"] = {g: v[:k] for g, v in full.items()}
        if size() > budget:
            res["markers"] = {g: [re.sub(r" \(log2FC [-0-9.]+, ", " (", x) for x in v] for g, v in res["markers"].items()}
            res["format"] = "gene (% cells expressing in group vs rest)"
        # many clusters with long suggestion notes (subtype margins, CellTypist votes): shorter notes, then the type
        # alone, so the result is never cut at the tool limit (all of it stays in the stored reference table)
        if size() > budget and isinstance(res.get("suggested"), dict):
            res["suggested"] = {g: re.sub(r"; (subtype of [^;]*|CellTypist: [^;]*|broad type: [^;]*)", "", t)
                                for g, t in res["suggested"].items()}
            res["suggestion_rule"] = res.get("suggestion_rule", "") + " (notes shortened to fit)"
        if size() > budget and isinstance(res.get("suggested"), dict):
            res["suggested"] = {g: t.split(" (")[0] + ("; low confidence" if "low confidence" in t else "")
                                for g, t in res["suggested"].items()}
        while size() > budget and k > 2:
            k -= 1
            res["markers"] = {g: v[:k] for g, v in res["markers"].items()}
        if k < n:
            res["format"] = res["format"] + f"; top {k} per group shown to fit, all {n} in table {table}"
        return res

    def _markers_suggestions(self, groupby):
        sug, ref = self._suggestions(groupby)
        for g, e in self._celltypist_votes(self.proc.obs[groupby]).items():
            if g in sug:
                sug[g]["celltypist"] = e["text"]
        rid = self._store_reference(ref, groupby, sug)
        out = {"suggested": {g: self._suggestion_text(v) for g, v in sug.items()},
               "suggested_mapping": {g: v["label"] for g, v in sug.items()}}
        n_types = len(set(out["suggested_mapping"].values()))
        how = (f"Suggested cell type per {groupby}: the best of {ref['n_types']} reference types (built-in canonical "
               f"markers, version {REFERENCE_VERSION}; tissue: {ref['tissue'] or 'unknown, so cross-tissue types only'}"
               f"), with the % of cells expressing its top markers. Together they make {n_types} cell types from "
               f"{len(sug)} {groupby} groups (groups with one type are merged when labeled alike). Accept with "
               "scrna_annotate(accept_suggested=true), changing only labels the markers above contradict "
               "(mapping={group: name} overrides those groups).")
        if groupby == CLUSTER:
            mixed = self._mixed(groupby)
            # only clusters that mix lineages, and were not split before, are to be split: subtype mixes of one family
            # are named part by part on accept, and splitting parts again fragments the clustering (v1.7 muscle r1: 12
            # scrna_subcluster and 22 scrna_process calls chasing mixed lists, then the 80-turn limit)
            tags = tissue_tags(self.tissue)
            split, subtype_mix = {}, {}
            for c, parts in mixed.items():
                fams = {subtypes.family_of(t, tags)[0] for t in parts}
                one_family = len(fams) == 1 and None not in fams and "split_all" not in _ablate()
                if one_family or ("." in str(c) and "no_split_guard" not in _ablate()):
                    subtype_mix[c] = parts
                else:
                    split[c] = parts
            fmt = lambda d: {c: ", ".join(f"{t} {v}" for t, v in p.items()) for c, p in d.items()}  # noqa: E731
            if split:
                out["mixed_clusters"] = fmt(split)
                how += (" Mixed clusters hold cells of different lineages: split them first with "
                        f"scrna_subcluster(clusters={sorted(split, key=_natural)}).")
            if subtype_mix:
                out["named_part_by_part"] = fmt(subtype_mix)
                how += (" Clusters under named_part_by_part mix subtypes of one family (e.g. capillary and venous "
                        "endothelium), or are parts of a cluster split already: scrna_annotate(accept_suggested=true) "
                        "names their parts itself; do not split them again.")
        if ref["tissue"] is None:
            how += " Pass tissue (e.g. tissue='lung') to add that tissue's own cell types."
        out["suggestion_rule"] = how
        out["ids"] = {"suggested": f"{rid}/<group>/label|score", "suggested_table": rid}
        return out

    def _canonical_scores(self, grp):
        """Mean z-scored expression of each canonical type's markers per group (types with >= 2 genes present).
        Central-nervous-system types count only for brain or retina data, or when the tissue is unknown: outside
        the CNS their genes mark other cells (PDGFRA and VCAN of the OPC set are fibroblast and monocyte genes), and
        in round 1 'OPC' contradicted every fibroblast part of a colorectal stroma clustering, so the suggestions
        became plasma cell and innate lymphoid cell."""
        a = self.proc
        upper = {}
        for gname in a.var_names:
            upper.setdefault(str(gname).upper(), gname)
        tags = tissue_tags(self.tissue)
        skip = set(CNS_CANONICAL) if tags and not tags & {"brain", "retina"} else set()
        sets = {t: [upper[g] for g in gs if g in upper] for t, gs in CANONICAL.items() if t not in skip}
        sets = {t: v for t, v in sets.items() if len(v) >= 2}
        if not sets:
            return None
        genes = sorted({g for v in sets.values() for g in v})
        X = a[:, genes].X
        X = X.toarray() if sparse.issparse(X) else np.asarray(X)
        sd = X.std(0)
        Z = (X - X.mean(0)) / np.where(sd > 0, sd, 1)
        col = {g: i for i, g in enumerate(genes)}
        cell = pd.DataFrame({t: Z[:, [col[g] for g in v]].mean(1) for t, v in sets.items()}, index=a.obs_names)
        return cell.groupby(grp.values).mean()

    # ---------------------------------------------------------------- subtypes (explicit tool)
    def subtype_report(self, clusters=None, groupby=CLUSTER):
        """Subtype panel scores of each cluster in a panel family (scrna_subtypes): its family, the top subtype scores
        with the best markers' detection, the subtype the refinement names (or why none), the lineage presence and,
        for mixed clusters, the parts' types and sizes. The scores are the tool's; the names are the caller's choice."""
        a = self._need_proc()
        self._record("subtype_report", clusters=list(clusters) if clusters else None, groupby=groupby)
        ref = self._reference(groupby)
        sug, Pd, pres = ref["suggested"], ref["panel_detection"], ref["presence"]
        have = sorted(sug, key=_natural)
        if clusters:
            clusters = [str(c) for c in clusters]
            bad = [c for c in clusters if c not in sug]
            if bad:
                raise ScrnaError(f"no {groupby} {bad}; groups are {have}")
        mixed = self._mixed_detail(groupby) if groupby == CLUSTER else {}
        fams = subtypes.panels()["families"]
        rows, out = [], {}
        for g in (clusters or have):
            v = sug[g]
            k = v.get("family")
            if k is None and not clusters:
                continue
            e = {"suggested": v["label"]}
            if v.get("refined_from"):
                e["refined_from"] = v["refined_from"]
            if k is not None:
                e["family"] = k
                e["subtype_scores"] = v.get("subtype_scores")
                best = next(iter(v.get("subtype_scores") or {}), None)
                if best in fams[k]["subtypes"]:
                    e["best_markers"] = ", ".join(f"{m} {100 * p:.0f}%" for m, p in
                                                  subtypes.subtype_markers(Pd, g, fams[k], best))
                if not v.get("refined_from") and v["label"] not in fams[k]["subtypes"]:
                    e["why_not_refined"] = (f"no subtype scores >= {subtypes.SUB_MIN} with a lead of "
                                            f"{subtypes.SUB_MARGIN}")
            lb, lv = subtypes.best_lineage(pres.loc[g]) if g in pres.index else (None, 0.0)
            e["lineage"] = f"{lb} {100 * lv:.0f}%" if lb else None
            if g in mixed:
                e["mixed_parts"] = mixed[g]["parts"]
            out[g] = e
            rows.append({"group": g, "suggested": v["label"], "refined_from": v.get("refined_from") or "",
                         "family": k or "", "subtype_scores": "; ".join(f"{t} {s:.2f}" for t, s in
                                                                        (v.get("subtype_scores") or {}).items()),
                         "mixed_parts": json.dumps(mixed[g]["parts"]) if g in mixed else ""})
        base = f"scrna/subtypes/{clean_id_part(groupby)}"
        self.store.table(base, pd.DataFrame(rows), "subtype panel scores per group (scrna_panels.json)",
                         {"tool": "scrna_subtypes", "panels": subtypes.panels_version()})
        return {"groupby": groupby, "panels_version": subtypes.panels_version(), "clusters": out,
                "rule": (f"subtype score: mean over its {subtypes.SUB_TOP} best markers of (half the share of cells "
                         "detecting the marker + half its detection above the family's median cluster) minus half the "
                         f"detection of its negative markers; a subtype is named at >= {subtypes.SUB_MIN} with a lead of "
                         f"{subtypes.SUB_MARGIN}. scrna_annotate(accept_suggested=true) takes the refined suggestions "
                         "and splits mixed clusters by their parts; a mapping names clusters your way."),
                "ids": {"table": base}}

    # ---------------------------------------------------------------- copy-number signal (explicit tool)
    def cnv_report(self, clusters=None, reference=None, groupby=CLUSTER):
        """Copy-number (inferCNV-style) signal per cluster (scrna_cnv): the normal reference used, per cluster the share
        of its tested cells in parts with a clear arm-level change, the changed arms, the share of cells from tumour
        samples and the call; a heatmap of windowed relative expression along the genome. Malignant calls need tumour
        metadata; the names stay the caller's choice."""
        a = self._need_proc()
        if groupby not in a.obs.columns:
            raise ScrnaError(f"no obs column {groupby!r}; columns: {list(a.obs.columns)}")
        grp = a.obs[groupby].astype(str).values
        have = sorted(set(grp), key=_natural)
        if reference:
            reference = [str(r) for r in ([reference] if isinstance(reference, (str, int)) else reference)]
            bad = [r for r in reference if r not in have]
            if bad:
                raise ScrnaError(f"reference names {groupby} {bad} that do not exist; groups are {have}")
        if clusters:
            clusters = [str(c) for c in ([clusters] if isinstance(clusters, (str, int)) else clusters)]
            bad = [c for c in clusters if c not in have]
            if bad:
                raise ScrnaError(f"no {groupby} {bad}; groups are {have}")
        self._record("cnv_report", clusters=clusters or None, reference=reference or None, groupby=groupby)
        ref = self._reference(groupby)
        cn = self._cnv_calls(groupby, grp, ref["presence"], reference=reference, force=True)
        if cn.get("error"):
            raise ScrnaError(f"no copy-number profile: {cn['error']}")
        calls, st_ = cn["calls"], cn["stats"]
        sug = ref["suggested"]
        show = clusters or have
        base = f"scrna/cnv/{clean_id_part(groupby)}"
        prov = {"tool": "scrna_cnv", "positions": cnv.POSITIONS_SOURCE, "threshold": round(st_["threshold"], 4),
                "reference": st_["ref"]["groups"]}
        tab = calls.reset_index()
        tab["suggested"] = [sug.get(g, {}).get("label") for g in tab["group"]]
        with batched(self.store):
            self.store.table(base, tab, "copy-number signal per group (arm-level changes per sample part)", prov)
            self.store.number(f"{base}/threshold", st_["threshold"], "log", "arm shift counted as a change", prov)
            for g, r in calls.iterrows():
                gid = f"{base}/{clean_id_part(g)}"
                self.store.number(gid + "/clear_pct", r["clear_pct"], "%",
                                  f"% of tested cells of {groupby} {g} in parts with a clear copy-number change", prov)
                self.store.number(gid + "/max_arm_shift", r["max_arm_shift"], "log",
                                  f"largest arm-level expression shift in {groupby} {g}", prov)
                self.store.text(gid + "/call", r["call"], f"copy-number call of {groupby} {g}", prov)
        try:
            self._cnv_figure(grp, cn, calls)
            fig = "scrna/fig/cnv"
        except Exception:  # noqa: BLE001 - the figure never stops the report
            fig = None
        rows = {}
        for g in show:
            if g not in calls.index:
                continue
            r = calls.loc[g]
            e = {"call": r["call"], "cells": int(r["n_cells"]), "tumour_pct": float(r["tumour_pct"])}
            if r["tested_cells"]:
                e["clear_pct"] = float(r["clear_pct"])
                e["max_arm_shift"] = float(r["max_arm_shift"])
                if r["arms"]:
                    e["changed_arms"] = r["arms"]
            e["suggested"] = sug.get(g, {}).get("label")
            rows[g] = e
        mal = [g for g in have if g in calls.index and calls.loc[g, "call"] == "malignant"]
        if len(json.dumps(rows, default=str)) > MARKERS_BUDGET - 2500:
            # many clusters: reference and untested clusters as one line each (all rows stay in the stored table)
            rows = {g: (e if e["call"] not in ("reference (normal)",) and not e["call"].startswith("not tested")
                        else f"{e['call']} ({e['cells']} cells)") for g, e in rows.items()}
        return {"groupby": groupby, "tumour_metadata": cn["tumour_columns"] or None,
                "reference": {"groups": st_["ref"]["groups"], "n_cells": st_["ref"]["n_cells"],
                              "how": ("given" if reference else "immune, endothelial, mural and fibroblast clusters, "
                                      "and cells from samples the metadata call normal")},
                "genes_used": st_["n_genes"], "arm_threshold": round(st_["threshold"], 4),
                "clusters": rows, "malignant": mal,
                "rule": (f"per cluster and sample (>= {cnv.PART_MIN} cells): median expression shift of each chromosome "
                         "arm on commonly expressed genes against every normal reference group (the shift closest to "
                         f"zero when all agree in sign); an arm changes at >= {st_['threshold']:.3f}; a part has a clear "
                         f"signal with >= {cnv.PART_EVENTS} changed arms (or one at twice the threshold); a cluster is "
                         f"called malignant when such parts hold >= {100 * cnv.CLUSTER_SHARE:.0f}% of its tested cells "
                         f"and >= {100 * cnv.TUMOUR_SHARE:.0f}% of its cells come from samples the metadata call "
                         "tumour. scrna_markers already suggests 'malignant cell' for those clusters."),
                **({"note": "no metadata column names a cancer: scores shown, nothing is called malignant"}
                   if not cn["tumour_known"] else {}),
                "figure": fig, "ids": {"table": base, "call": f"{base}/<group>/call",
                                       "clear_pct": f"{base}/<group>/clear_pct"}}

    def _cnv_figure(self, grp, cn, calls, per_group=150, max_cells=6000, seed=0):
        """Heatmap of windowed relative expression (cells grouped by cluster; malignant calls marked)."""
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        a = self.proc
        rng = np.random.default_rng(seed)
        order = sorted(set(grp), key=lambda g: (calls.loc[g, "call"] != "malignant" if g in calls.index else True,
                                                _natural(g)))
        cells, bounds = [], []
        for g in order:
            idx = np.flatnonzero(grp == g)
            if len(idx) > per_group:
                idx = np.sort(rng.choice(idx, per_group, replace=False))
            cells.extend(idx.tolist())
            bounds.append((g, len(cells)))
        cells = np.asarray(cells[:max_cells])
        win, P = cnv.profile(a.X, list(map(str, a.var_names)), cn["ref_groups"], cells)
        fig, ax = plt.subplots(figsize=(11, 6))
        ax.imshow(P, aspect="auto", cmap="RdBu_r", vmin=-0.3, vmax=0.3, interpolation="nearest")
        ch = win["chrom"].to_numpy()
        for i in np.flatnonzero(ch[1:] != ch[:-1]):
            ax.axvline(i + 0.5, color="k", lw=0.3)
        ticks = [np.flatnonzero(ch == c).mean() for c in pd.unique(ch)]
        ax.set_xticks(ticks)
        ax.set_xticklabels(pd.unique(ch), fontsize=6)
        prev = 0
        yt, yl = [], []
        for g, end in bounds:
            end = min(end, len(cells))
            ax.axhline(end - 0.5, color="k", lw=0.2)
            yt.append((prev + end) / 2)
            mal = g in calls.index and calls.loc[g, "call"] == "malignant"
            yl.append(f"{g}{' *' if mal else ''}")
            prev = end
        ax.set_yticks(yt)
        ax.set_yticklabels(yl, fontsize=5)
        ax.set_xlabel("chromosome (genes in genomic order)")
        ax.set_ylabel("cluster (* malignant call)")
        self.store.figure("scrna/fig/cnv", fig, "Copy-number heatmap: expression relative to normal reference cells, "
                                                 "smoothed along each chromosome")
        plt.close(fig)

    # ---------------------------------------------------------------- CellTypist (evidence)
    def run_celltypist(self, model="auto", majority_voting=True):
        """CellTypist predictions per cell and a vote per cluster (scrna_celltypist): evidence shown beside the marker
        scores, never the labels."""
        from . import scrna_celltypist as ct
        a = self._need_proc()
        if not self.counts_ok:
            raise ScrnaError("CellTypist needs log1p counts per 10k from raw counts; the matrix is not raw counts")
        tags = tissue_tags(self.tissue)
        why = "given"
        if str(model or "auto").lower() == "auto":
            Pd = self._reference(CLUSTER)["panel_detection"] if CLUSTER in a.obs.columns else None
            model, why = ct.choose(tags, subtypes.is_developing(self.stage, Pd), self.tissue)
        try:
            clf, scaler, info = ct.load(model)
        except ct.CelltypistError as e:
            raise ScrnaError(str(e)) from e
        record_backend(self.store, "celltypist.model", {"model": f"{info['model']}.pkl", "version": info.get("version"),
                                                        "source": info.get("source"), "path": info["file"]})
        self._record("run_celltypist", model=info["model"], majority_voting=bool(majority_voting))
        labels, conf, n_feat = ct.predict(clf, scaler, a.X, list(map(str, a.var_names)))
        cells = pd.DataFrame({"predicted": labels, "conf": conf}, index=a.obs_names.astype(str))
        grp = a.obs[CLUSTER].astype(str).values
        if majority_voting:
            maj = {g: v["label"] for g, v in ct.votes(labels, grp).items()}
            cells["majority_voting"] = [maj[g] for g in grp]
        self.celltypist = {**{k: info.get(k) for k in ("model", "version", "date", "source", "details", "scope",
                                                        "licence", "sha256", "training_sources")},
                           "why": why, "n_features_used": n_feat, "n_features": info["n_features"], "cells": cells}
        res_votes = self._celltypist_votes(pd.Series(grp, index=a.obs_names), all_groups=True)
        base = "scrna/celltypist"
        prov = {"tool": "scrna_celltypist", "model": info["model"], "version": info.get("version"),
                "sha256": info["sha256"], "training_sources": ct.training_note(info)}
        with batched(self.store):
            self.store.text(base + "/model", f"{info['model']} {info.get('version')} ({info.get('date')})",
                            "CellTypist model", prov)
            tab = cells.reset_index().rename(columns={"index": "cell_id"})
            self.store.table(base + "/cells", tab, "CellTypist label and confidence per cell", prov)
            vrows = [{"cluster": g, "label": v["label"], "pct": round(100 * v["frac"], 1), "second": v["second"],
                      "second_pct": round(100 * v["second_frac"], 1), "in_scope": v["in_scope"]}
                     for g, v in res_votes.items()]
            self.store.table(base + "/clusters", pd.DataFrame(vrows), "CellTypist vote per cluster", prov)
            for g, v in res_votes.items():
                self.store.number(f"{base}/{clean_id_part(g)}/top_pct", 100 * v["frac"], "%",
                                  f"% of cluster {g} cells CellTypist labels {v['label']}", prov)
        disagree = {}
        try:      # clusters where CellTypist's lineage is not the marker suggestion's
            sug = self._suggestions(CLUSTER)[0]
            for g, v in res_votes.items():
                if not v["in_scope"] or g not in sug:
                    continue
                l1, l2 = subtypes.lineage_of(v["label"]), subtypes.lineage_of(sug[g]["label"])
                if l1 and l2 and l1 != l2 and "neuron" not in (l1, l2):
                    disagree[g] = f"markers: {sug[g]['label']}; CellTypist: {v['label']} {100 * v['frac']:.0f}%"
        except Exception:  # noqa: BLE001
            disagree = {}
        return {"model": info["model"], "version": info.get("version"), "date": info.get("date"), "chosen": why,
                **({"disagree_with_markers": disagree} if disagree else {}),
                "scope": info.get("scope"), "source": info.get("source"), "licence": info.get("licence"),
                "trained_on": ct.training_note(info),
                "genes_used": f"{n_feat} of the model's {info['n_features']}",
                "votes": {g: (f"{v['label']} {100 * v['frac']:.0f}%" + (f", {v['second']} {100 * v['second_frac']:.0f}%"
                                                                      if v["second"] else "")
                              + ("" if v["in_scope"] else " (outside the model's scope)"))
                          for g, v in sorted(res_votes.items(), key=lambda kv: _natural(kv[0]))},
                "note": "CellTypist is evidence beside the marker scores: scrna_markers and scrna_annotate show its vote "
                        "per cluster, and a finding says when it puts a cluster in another lineage than its label. It "
                        "never overrides the markers. If the data come from one of the studies it was trained on, its "
                        "votes are not independent evidence.",
                "ids": {"model": base + "/model", "cells": base + "/cells", "clusters": base + "/clusters",
                        "vote": base + "/<cluster>/top_pct"}}

    def _celltypist_votes(self, grp, all_groups=False):
        """{group: {label, frac, second, second_frac, in_scope, text}} of the CellTypist predictions within each group of
        grp (a Series indexed by cell, or values in proc order). Groups outside the model's scope (immune or vascular
        models: groups without that lineage) are left out unless all_groups."""
        if not self.celltypist:
            return {}
        from . import scrna_celltypist as ct
        a = self.proc
        cells = self.celltypist["cells"]
        g = pd.Series(np.asarray(grp).astype(str), index=a.obs_names.astype(str))
        lab = cells["predicted"].reindex(g.index)
        ok = lab.notna().values
        v = ct.votes(lab.values[ok], g.values[ok], cells["conf"].reindex(g.index).values[ok])
        scope = self.celltypist.get("scope") or "all"
        pres = None
        if scope != "all":
            try:
                Pd, _ = subtypes.detection_table(a.X, list(map(str, a.var_names)), g.values, subtypes.panel_genes())
                pres = subtypes.lineage_presence(Pd)
            except Exception:  # noqa: BLE001
                pres = None
        out = {}
        for k, e in v.items():
            ins = True
            if pres is not None and k in pres.index:
                row = pres.loc[k]
                if scope == "immune":
                    gate = f"gate:{subtypes.panels()['lineages']['immune']['gate']}"
                    ins = bool(row.get(gate, 0) >= subtypes.PRESENT_MIN or row.get("plasma cell", 0) >= 0.5)
                elif scope == "vascular":
                    ins = bool(max(row.get("endothelial", 0), row.get("mural", 0)) >= subtypes.PRESENT_MIN)
            e["in_scope"] = ins
            e["text"] = f"{e['label']} {100 * e['frac']:.0f}%"
            if ins or all_groups:
                out[k] = e
        return out

    # ---------------------------------------------------------------- annotate
    def annotate(self, mapping=None, marker_sets=None, groupby=CLUSTER, obs_column=None,
                 min_margin=LOW_MARGIN, min_score=MIN_TYPE_SCORE, accept_suggested=False, tissue=None, own=None):
        a = self._need_proc()
        if tissue:
            self.tissue = str(tissue)
            self._ref_cache, self._mixed_cache = {}, {}
        if not (mapping or marker_sets or obs_column or accept_suggested):
            raise ScrnaError("give accept_suggested=true (the cell types scrna_markers suggests), mapping ({cluster: "
                             "cell type}), marker_sets ({cell type: [genes]}) or obs_column (existing labels)")
        if groupby not in a.obs.columns:
            raise ScrnaError(f"no obs column {groupby!r}; columns: {list(a.obs.columns)}")
        grp = a.obs[groupby].astype(str)
        groups = sorted(grp.unique(), key=_natural)
        given = {str(k): str(v) for k, v in (mapping or {}).items()} if isinstance(mapping, dict) else {}
        own_keys = set(given) if own is None else {str(k) for k in own}   # clusters the caller named (replay: own)
        sug = None
        if (accept_suggested or mapping) and not obs_column:
            try:
                sug = self._suggestions(groupby)[0]
            except Exception:  # noqa: BLE001 - without a suggestion the agent's labels stand on their own
                sug = None
        if accept_suggested:
            if sug is None:
                raise ScrnaError(f"no reference suggestion for {groupby}; give mapping or marker_sets")
            extra = [k for k in given if k not in groups]
            if extra:
                raise ScrnaError(f"mapping names {groupby} {sorted(extra, key=_natural)} that do not exist now "
                                 f"(the current clustering has {len(groups)}: {groups}). Run scrna_markers on the "
                                 "current clusters and map those.")
            mapping = {g: sug[g]["label"] for g in groups} | given
        # accepted suggestions of clusters that mix subtypes of one panel family (capillary and venous endothelium,
        # pericytes and smooth muscle) are taken part by part: each cell gets its part's subtype. Clusters mixing
        # lineages stay whole: splitting them stays the caller's choice (scrna_markers lists them for
        # scrna_subcluster), as before.
        split_cells = {}
        if accept_suggested and groupby == CLUSTER and "no_split" not in _ablate():
            try:
                tags = tissue_tags(self.tissue)
                for c, m in self._mixed_detail(groupby).items():
                    if c not in groups or c in own_keys:
                        continue
                    fams = {subtypes.family_of(t, tags)[0] for t in m["cells"].unique()}
                    # parts of a cluster split already are named part by part too (scrna_markers no longer asks to
                    # split them again)
                    if "split_all" in _ablate() or (len(fams) == 1 and None not in fams) or \
                            ("." in str(c) and "no_split_guard" not in _ablate()):
                        split_cells[c] = m["cells"]
            except Exception:  # noqa: BLE001 - without it the clusters keep one type each
                split_cells = {}
        scores = None
        missing_genes = {}
        if marker_sets:
            upper = {}
            for g in a.var_names:
                upper.setdefault(str(g).upper(), g)
            sets = {}
            for t, gs in marker_sets.items():
                if isinstance(gs, str):
                    gs = [x.strip() for x in gs.replace(";", ",").split(",") if x.strip()]
                found = [upper[str(g).upper()] for g in gs if str(g).upper() in upper]
                miss = [g for g in gs if str(g).upper() not in upper]
                if miss:
                    missing_genes[t] = miss
                if found:
                    sets[str(t)] = list(dict.fromkeys(found))
            if len(sets) < 1:
                raise ScrnaError(f"none of the marker genes are in the data (missing: {missing_genes}); "
                                 f"gene names look like {list(map(str, a.var_names[:5]))}")
            genes = sorted({g for v in sets.values() for g in v})
            X = a[:, genes].X
            X = X.toarray() if sparse.issparse(X) else np.asarray(X)
            sd = X.std(0)
            Z = (X - X.mean(0)) / np.where(sd > 0, sd, 1)
            col = {g: i for i, g in enumerate(genes)}
            cell = pd.DataFrame({t: Z[:, [col[g] for g in v]].mean(1) for t, v in sets.items()}, index=a.obs_names)
            scores = cell.groupby(grp.values).mean()
            cell_best = cell.idxmax(1).values
        if mapping:
            mapping = {str(k): str(v) for k, v in mapping.items()}
            miss = [g for g in groups if g not in mapping]
            if miss:
                raise ScrnaError(f"mapping misses {groupby} {miss}; map every group (use 'unknown' for "
                                 "ones you cannot identify)")
            extra = [k for k in mapping if k not in groups]
            if extra:
                raise ScrnaError(f"mapping names {groupby} {sorted(extra, key=_natural)} that do not exist now "
                                 f"(the current clustering has {len(groups)}: {groups}); it was probably written for "
                                 "an earlier clustering. Run scrna_markers on the current clusters and map those.")
            if groupby == CLUSTER and groupby not in self.markers_df:
                raise ScrnaError("the clusters changed since markers were computed (or markers were never "
                                 "computed): run scrna_markers on the current clustering first and label the "
                                 "clusters from those markers.")
        if obs_column and obs_column not in a.obs.columns:
            raise ScrnaError(f"no obs column {obs_column!r}; columns: {list(a.obs.columns)}")
        # recorded once the request is valid, so a refused call never enters the recipe (replay would fail on it)
        # the recipe keeps the full mapping (the same labels on replay whatever the reference) and, with
        # accept_suggested, which clusters the caller named itself (own): only the others are taken part by part,
        # so without own a replay would treat every cluster as named and name split clusters whole
        self._record("annotate", mapping=mapping, marker_sets=marker_sets, groupby=groupby,
                     own=sorted(own_keys, key=_natural) if accept_suggested else None,
                     obs_column=obs_column, min_margin=min_margin, min_score=min_score,
                     accept_suggested=bool(accept_suggested), tissue=tissue)
        canon = self._canonical_scores(grp) if mapping else None
        pres = ref_scores = None
        if mapping and "no_veto" not in _ablate():
            try:
                _ref = self._reference(groupby)
                pres, ref_scores = _ref["presence"], _ref["scores"]
            except Exception:  # noqa: BLE001 - without panel genes the z-score check alone applies
                pres = ref_scores = None
        ctv = self._celltypist_votes(grp) if mapping else {}
        cnc = None          # copy-number calls (tumour samples only)
        if mapping and "no_cnv" not in _ablate():
            try:
                cn_ = self._reference(groupby).get("cnv")
                cnc = cn_["calls"] if cn_ and not cn_.get("error") else None
            except Exception:  # noqa: BLE001 - without them the labels are checked as before
                cnc = None
        tops = {}
        mdf = self.markers_df.get(groupby)
        if mdf is not None:
            keep = (mdf["log2fc"] > 0) & ~mdf["gene"].astype(str).str.match(UNINFORMATIVE_GENES)
            for gname, sub in mdf[keep].sort_values(["group", "scores"], ascending=[True, False]).groupby("group", observed=True):
                tops[str(gname)] = [str(x) for x in sub["gene"].head(8)]
        rows = []
        for g in groups:
            m = (grp == g).values
            r = {"cluster": g, "n_cells": int(m.sum())}
            if g in tops:
                r["top_markers"] = tops[g]
            if scores is not None:
                s = scores.loc[g].sort_values(ascending=False)
                top, second = s.index[0], (s.index[1] if len(s) > 1 else None)
                r.update({"best_type": top, "best_score": float(s.iloc[0]),
                          "second_type": second, "second_score": float(s.iloc[1]) if second else None,
                          "margin": float(s.iloc[0] - s.iloc[1]) if second else None,
                          "purity_pct": 100 * float(np.mean(cell_best[m] == top))})
            if mapping:
                r["label"] = mapping[g]
                if sug is not None and g in sug:
                    r["suggested"] = sug[g]["label"]
                    r["suggested_score"] = round(sug[g]["score"], 3)
                if canon is not None and g in canon.index:
                    cs = canon.loc[g].sort_values(ascending=False)
                    r["canonical_best"] = str(cs.index[0])
                    r["canonical_best_score"] = round(float(cs.iloc[0]), 2)
                    own = canonical_type(mapping[g])
                    if own is not None and own in cs.index:
                        r["canonical_label_type"] = own
                        r["canonical_label_score"] = round(float(cs[own]), 2)
                if str(mapping[g]).lower() != "unknown":
                    chk = self._label_check(mapping[g], g, canon, pres, ref_scores)
                    if chk is not None:
                        r["veto"] = chk["reason"]
                        if pres is not None and g in pres.index:
                            lb, lv = subtypes.best_lineage(pres.loc[g])
                            if lb is not None and lv >= subtypes.PRESENT_MIN and lb != chk["lineage"]:
                                r["markers_show"] = f"{lb} ({100 * lv:.0f}% of cells detect its two best markers)"
                if g in ctv:
                    r["celltypist"] = ctv[g]["text"]
                    l1, l2 = subtypes.lineage_of(ctv[g]["label"]), subtypes.lineage_of(mapping[g])
                    if l1 and l2 and l1 != l2 and not ({l1, l2} <= {"neuron", "glutamatergic", "GABAergic"}
                                                       and "neuron" in (l1, l2)) and \
                            str(mapping[g]).lower() != "unknown":
                        r["celltypist_disagrees"] = True
                if cnc is not None and g in cnc.index and cnc.loc[g, "tested_cells"]:
                    c_ = cnc.loc[g]
                    r["cnv"] = c_["call"] + (f" ({c_['arms']})" if c_["arms"] else "")
                    lab_ = str(mapping[g])
                    if c_["call"] == "malignant" and lab_.lower() != "unknown" and not cnv.names_malignant(lab_):
                        r["cnv_flag"] = "malignant_named_normal"
                    elif c_["call"] == "no clear copy-number change" and cnv.names_malignant(lab_):
                        r["cnv_flag"] = "malignant_without_cnv"
                if g in split_cells:
                    parts = split_cells[g].value_counts()
                    r["label"] = str(parts.index[0])
                    r["split"] = {str(k): int(v) for k, v in parts.items()}
            elif obs_column:
                pass
            else:
                r["label"] = r["best_type"] if r["best_score"] >= min_score else "unknown"
            rows.append(r)
        if obs_column:
            if obs_column not in a.obs.columns:
                raise ScrnaError(f"no obs column {obs_column!r}; columns: {list(a.obs.columns)}")
            labels = a.obs[obs_column].astype(str).values
            for r in rows:
                vc = pd.Series(labels[(grp == r["cluster"]).values]).value_counts(normalize=True)
                r["label"] = f"{vc.index[0]} ({100 * vc.iloc[0]:.0f}% of cluster)"
            source = f"existing labels in obs column {obs_column}"
        else:
            # one name per population: labels that differ only in case, punctuation or plural ("T cells", "T cell")
            # are written as the first one given
            first = {}
            for r in rows:
                for nm in [r["label"], *r.get("split", {})]:
                    first.setdefault(_norm_label(nm), str(nm))
            for r in rows:
                r["label"] = first[_norm_label(r["label"])]
                if "split" in r:
                    r["split"] = {first[_norm_label(k)]: v for k, v in r["split"].items()}
            lab = dict((r["cluster"], r["label"]) for r in rows)
            cell_lab = pd.Series(grp.map({g: mapping[g] for g in groups} if mapping else lab).values,
                                 index=a.obs_names, dtype=object)
            cell_lab = cell_lab.map(lambda x: first.get(_norm_label(x), x))
            for c, cells in split_cells.items():
                cell_lab.loc[cells.index] = [first.get(_norm_label(x), x) for x in cells.values]
            labels = cell_lab.values
            source = ((f"suggestions of the built-in marker reference ({REFERENCE_VERSION})"
                       + (f", {len(given)} changed by the agent" if given else "")) if accept_suggested else
                      "mapping from the agent" if mapping else "marker-set scores")
        a.obs[CELL_TYPE] = pd.Categorical(labels)
        # confidence
        low, mixed, disagree = [], [], []
        for r in rows:
            r.setdefault("flags", [])
            if scores is None:
                continue
            if r["best_score"] < min_score or (r["margin"] is not None and r["margin"] < min_margin):
                r["flags"].append("low_confidence")
                low.append(r)
            if r["purity_pct"] < 100 * MIXED_PURITY:
                r["flags"].append("mixed")
                mixed.append(r)
            if mapping and str(r["label"]).lower() != str(r["best_type"]).lower() and r["label"] != "unknown":
                r["flags"].append("label_differs_from_best_marker_set")
                disagree.append(r)
        F = []
        differ = []
        if sug is not None and mapping:
            for r in rows:
                s_ = sug.get(r["cluster"])
                if s_ is None or str(r["label"]).lower() == "unknown" or (accept_suggested and r["cluster"] not in given):
                    continue
                if not _same_type(r["label"], s_["label"]):
                    r.setdefault("flags", []).append("label_differs_from_suggestion")
                    differ.append((r, s_))
        if differ:
            F.append(Finding("scrna.label_differs_from_reference", "warn",
                             "Label(s) differ from the cell type the built-in marker reference suggests: " + "; ".join(
                                 f"cluster {r['cluster']} ({r['n_cells']} cells) is '{r['label']}', the reference "
                                 f"suggests {self._suggestion_text(s_)}" for r, s_ in differ)
                             + ". Keep a label only when the cluster's markers support it; otherwise use the suggestion "
                               "(scrna_annotate(accept_suggested=true) with mapping for the clusters you keep).",
                             [], {"clusters": [r["cluster"] for r, _ in differ]}))
        contra = [r for r in rows if r.get("veto")]
        for r in contra:
            r.setdefault("flags", []).append("label_contradicts_canonical_markers")
        if contra:
            def fix(r):
                s_ = (sug or {}).get(r["cluster"])
                alt = s_["label"] if s_ is not None and not _same_type(s_["label"], mapping[r["cluster"]]) else None
                return (f"; rename it: mapping {{'{r['cluster']}': '{alt}'}} (the reference suggestion)" if alt else
                        "; rename it from its top markers, or 'unknown'")
            F.append(Finding("scrna.label_contradicts_markers", "block",
                             "Label(s) contradict the cluster's lineage markers: " + "; ".join(
                                 f"cluster {r['cluster']} ({r['n_cells']} cells) is labeled '{mapping[r['cluster']]}' but "
                                 f"{r['veto']}" + (f"; its markers show {r['markers_show']}" if r.get("markers_show")
                                                   else "") + fix(r) for r in contra)
                             + ". Relabel those clusters (scrna_annotate with the mapping above), or explain why the "
                               "label holds.",
                             [], {"clusters": [r["cluster"] for r in contra],
                                  "fix": {r["cluster"]: (sug or {}).get(r["cluster"], {}).get("label") for r in contra}}))
        mal = [r for r in rows if r.get("cnv_flag") == "malignant_named_normal"]
        if mal:
            F.append(Finding("scrna.malignant_named_normal", "warn",
                             "Cluster(s) from tumour samples are named as normal cell types although their cells carry "
                             "a clear copy-number change (arm-level gains and losses, scrna_cnv): " + "; ".join(
                                 f"{r['cluster']} ({r['n_cells']} cells) '{mapping[r['cluster']]}': {r['cnv']}"
                                 for r in mal)
                             + ". Malignant cells keep markers of their tissue of origin, so normal names (stem, "
                               "transit-amplifying, enterocyte ...) spread them over normal types. Name them "
                               f"'{cnv.MALIGNANT_LABEL}' (mapping {{"
                             + ", ".join(f"'{r['cluster']}': '{cnv.MALIGNANT_LABEL}'" for r in mal)
                             + "}), or explain why the copy-number change does not mean malignant cells.",
                             [], {"clusters": [r["cluster"] for r in mal],
                                  "fix": {r["cluster"]: cnv.MALIGNANT_LABEL for r in mal}}))
        nocnv = [r for r in rows if r.get("cnv_flag") == "malignant_without_cnv"]
        if nocnv:
            F.append(Finding("scrna.malignant_without_cnv", "warn",
                             "Cluster(s) named malignant show no clear copy-number change (scrna_cnv): "
                             + ", ".join(f"{r['cluster']} ('{mapping[r['cluster']]}', {r['n_cells']} cells)"
                                         for r in nocnv)
                             + ". Normal epithelial cells of tumour samples look like this; name them from their "
                               "markers unless other evidence shows they are malignant.",
                             [], {"clusters": [r["cluster"] for r in nocnv]}))
        ct_dis = [r for r in rows if r.get("celltypist_disagrees")]
        if ct_dis:
            F.append(Finding("scrna.celltypist_disagrees", "warn",
                             f"CellTypist ({(self.celltypist or {}).get('model')}) puts cluster(s) in another lineage "
                             "than their label: " + "; ".join(
                                 f"{r['cluster']} ({r['n_cells']} cells) '{mapping[r['cluster']]}' vs CellTypist "
                                 f"{r['celltypist']}" for r in ct_dis)
                             + ". Check those clusters' markers; CellTypist is evidence, and does not override what the "
                               "markers show (a model trained on other tissue can be wrong here).",
                             [], {"clusters": [r["cluster"] for r in ct_dis]}))
        if low:
            txt = ", ".join(f"{r['cluster']} ({r['label']}: best {r['best_type']} {r['best_score']:.2f}, "
                            f"next {r['second_type']} {_r(r['second_score'], 2)})" for r in low)
            F.append(Finding("scrna.low_confidence_annotation", "warn",
                             "Cluster(s) " + txt
                             + f" have no clear marker identity (best score < {min_score} or margin < "
                               f"{min_margin}). Check their markers (scrna_markers); they may be doublets, a type "
                               "missing from the marker sets, or need a higher resolution.",
                             [], {"clusters": [r["cluster"] for r in low]}))
        if mixed:
            F.append(Finding("scrna.mixed_cluster", "warn",
                             "Cluster(s) " + ", ".join(f"{r['cluster']} ({r['purity_pct']:.0f}% of cells score "
                                                       f"highest for {r['best_type']})" for r in mixed)
                             + " mix cells of different identities; a higher resolution may split them.",
                             [], {"clusters": [r["cluster"] for r in mixed]}))
        if disagree:
            F.append(Finding("scrna.annotation_disagrees_with_markers", "warn",
                             "The given labels differ from the best-scoring marker set for cluster(s) "
                             + ", ".join(f"{r['cluster']} (label {r['label']}, markers say {r['best_type']})"
                                         for r in disagree) + ".", [], {}))
        if missing_genes:
            F.append(Finding("scrna.marker_genes_missing", "info",
                             f"Marker genes not in the data: {missing_genes}.", [], {"missing": missing_genes}))
        self.annot_findings = F
        self.annotation = {"source": source, "groupby": groupby, "clusters": rows,
                           "marker_sets": marker_sets, "mapping": mapping}
        try:
            self._figure_data(a, rows, tops, groupby=groupby)
        except Exception:  # noqa: BLE001 - figure data never stops an analysis
            pass
        self.de_runs, self.comp_runs, self.test_findings = {}, {}, []
        prop = self._proportions()
        # a re-annotation replaces the cell types: the totals and per-sample shares of types no longer named go (a
        # renamed cluster otherwise kept counting as a type: "13 cell types" where the annotation had 12)
        now = {clean_id_part(t) for t in a.obs[CELL_TYPE].astype(str).unique()}
        samples_now = {clean_id_part(s) for s in prop["sample"].astype(str).unique()}
        for k in list(self.store.items):
            parts = k.split("/")
            if (len(parts) == 4 and parts[0] == "scrna" and parts[3] in ("n_cells", "pct_of_cells")
                    and parts[2] not in now and (parts[1] == "cell_types" or parts[1] in samples_now)):
                self.store.items.pop(k, None)
        with batched(self.store):
            prov = {"tool": "scrna_annotate", "source": source}
            for r in rows:
                c = clean_id_part(r["cluster"])
                self.store.text(f"scrna/annotation/{c}/label", str(r["label"]), f"cell type of cluster {c}", prov)
                if scores is not None:
                    self.store.number(f"scrna/annotation/{c}/margin", r["margin"], "",
                                      f"marker score margin of cluster {c}", prov)
                    self.store.number(f"scrna/annotation/{c}/best_score", r["best_score"], "",
                                      f"best marker score of cluster {c}", prov)
            for rr in prop.itertuples():
                sid = f"scrna/{clean_id_part(rr.sample)}/{clean_id_part(rr.cell_type)}"
                self.store.number(sid + "/pct_of_cells", rr.pct_of_cells, "%",
                                  f"% of {rr.sample} cells that are {rr.cell_type}", prov)
                self.store.number(sid + "/n_cells", rr.n_cells, "", f"{rr.cell_type} cells in {rr.sample}", prov)
            ctn = a.obs[CELL_TYPE].value_counts()
            for t, v in ctn.items():
                self.store.number(f"scrna/cell_types/{clean_id_part(t)}/n_cells", int(v), "cells",
                                  f"{t} cells (all samples)", prov)
                self.store.number(f"scrna/cell_types/{clean_id_part(t)}/pct_of_cells", 100 * v / a.n_obs, "%",
                                  f"% of all cells that are {t}", prov)
            self.store.table("scrna/annotation/clusters", pd.DataFrame(
                [{k: (json.dumps(v) if isinstance(v, dict) else v) for k, v in r.items() if k != "flags"}
                 | {"flags": ";".join(r["flags"])} for r in rows]),
                "cluster annotation with marker scores")
            self.store.table("scrna/annotation/proportions", prop, "cell-type proportions per sample")
        out_rows = [{k: (_r(v, 3) if isinstance(v, float) else v) for k, v in r.items()} for r in rows]
        by_label = {}
        for r in rows:
            by_label.setdefault(str(r["label"]), []).append(r["cluster"])
        merged = {t: cs for t, cs in by_label.items() if len(cs) > 1}
        res = {"source": source, "n_groups": len(groups), "n_cell_types": int(len(ctn)),
               "merged_same_label": merged, "clusters": out_rows,
               **({"split_clusters": {c: {str(k): int(v) for k, v in cells.value_counts().items()}
                                      for c, cells in split_cells.items()},
                   "split_note": "clusters mixing subtypes of one family taken part by part (the parts' subtypes, as "
                                 "scrna_markers listed under mixed_clusters); a mapping entry for a cluster keeps it "
                                 "whole"} if split_cells else {}),
               "cell_types": {str(t): int(v) for t, v in ctn.items()},
               "proportions_pct": {s: {t: _r(v, 2) for t, v in d.items()} for s, d in
                                   prop.pivot(index="sample", columns="cell_type", values="pct_of_cells")
                                   .to_dict("index").items()},
               "score": None if scores is None else
               "mean z-score of marker genes (per gene across cells), averaged over the cluster's cells; "
               f"margin = best - second best; low confidence if best < {min_score} or margin < {min_margin}",
               "missing_marker_genes": missing_genes,
               "ids": {"proportion": "scrna/<sample>/<cell_type>/pct_of_cells",
                       "count": "scrna/<sample>/<cell_type>/n_cells",
                       "label": "scrna/annotation/<cluster>/label"},
               "findings": [f.to_dict() for f in F]}
        # the same labels on the same clustering as an earlier call: say so (round 1: runs re-annotated with an
        # unchanged mapping up to 29 times, or switched one cluster between two names, until the turn limit)
        sig = hashlib.sha1(json.dumps([[r["cluster"], str(r["label"])] for r in rows]).encode()).hexdigest()
        if sig in self.annot_history:
            res["repeat"] = (f"these are the same labels as scrna_annotate call {self.annot_history.index(sig) + 1} of "
                             f"{len(self.annot_history)} on this clustering: the outputs do not change. If the labels "
                             "are final, write the tables and finish.")
        self.annot_history.append(sig)
        # stay inside the tool-result budget (results are cut at 12,000 characters): shorter cluster rows first,
        # then the per-sample proportions (all stored) give way to the overall ones
        def size():
            return len(json.dumps(res, default=str))
        if size() > MARKERS_BUDGET:
            drop = ("canonical_best", "canonical_best_score", "canonical_label_type", "canonical_label_score",
                    "second_type", "second_score", "suggested_score")
            res["clusters"] = [{k: (v[:3] if k == "top_markers" else v) for k, v in r.items() if k not in drop}
                               for r in out_rows]
        if size() > MARKERS_BUDGET:
            res["proportions_pct"] = {"all samples": {str(t): _r(100 * v / a.n_obs, 2) for t, v in ctn.items()},
                                      "note": f"per-sample % of {prop['sample'].nunique()} samples stored: see ids"}
        if size() > MARKERS_BUDGET:          # one line per cluster; the full rows are in the stored table
            res["clusters"] = [f"{r['cluster']} ({r['n_cells']} cells): {r['label']}"
                               + (f" [suggested {r['suggested']}]" if r.get("suggested") not in (None, r["label"]) else "")
                               + (f" [{', '.join(r['flags'])}]" if r.get("flags") else "") for r in rows]
            res["clusters_table"] = "scrna/annotation/clusters"
        return res

    def _need_annot(self):
        a = self._need_proc()
        if CELL_TYPE not in a.obs.columns or self.annotation is None:
            raise ScrnaError("call scrna_annotate first")
        return a

    def _proportions(self):
        a = self.proc
        ct = pd.crosstab(a.obs[SAMPLE].astype(str), a.obs[CELL_TYPE].astype(str))
        pct = 100 * ct.div(ct.sum(1), axis=0)
        long = ct.stack().rename("n_cells").reset_index()
        long.columns = ["sample", "cell_type", "n_cells"]
        long["pct_of_cells"] = [pct.loc[s, t] for s, t in zip(long["sample"], long["cell_type"])]
        return long

    # ---------------------------------------------------------------- groups
    def _units(self, a, unit_key, group_key, groups, excluded):
        """Per cell: unit (replicate) and group. Returns (unit array, group array, notes)."""
        if unit_key in ("cell", "", "cell_id", "barcode", "obs_names"):
            unit = np.asarray(a.obs_names.astype(str))
        elif unit_key not in a.obs.columns:
            raise ScrnaError(f"sample_key {unit_key!r} is not an obs column; columns: {list(a.obs.columns)}")
        else:
            unit = a.obs[unit_key].astype(str).values
        if group_key is not None:
            if group_key not in a.obs.columns:
                raise ScrnaError(f"group_key {group_key!r} is not an obs column")
            grp = a.obs[group_key].astype(str).values
        else:   # sample -> group (from the recorded conditions)
            grp = a.obs[SAMPLE].astype(str).map({clean_id_part(k): str(v) for k, v in groups.items()}).values
        grp = np.array([g if isinstance(g, str) else None for g in grp], dtype=object)
        per = pd.DataFrame({"u": unit, "g": grp}).dropna().groupby("u")["g"].nunique()
        if (per > 1).any():   # the group varies within a unit: split units by group
            unit = np.array([f"{u}|{g}" for u, g in zip(unit, grp)], dtype=object)
        samples = a.obs[SAMPLE].astype(str).values
        excl = set(map(clean_id_part, excluded or ()))
        keep = np.array([g is not None for g in grp]) & ~np.isin(samples, list(excl))
        return unit, grp, keep

    def _replicate_check(self, unit, keep, a):
        n_units = len(set(unit[keep]))
        cells_per = pd.Series(unit[keep]).value_counts()
        return bool(n_units > 0.5 * keep.sum() or (len(cells_per) and cells_per.median() < 2))

    # ---------------------------------------------------------------- DE
    def pseudobulk_de(self, cell_type, group_a, group_b, groups=None, group_key=None, sample_key=SAMPLE,
                      excluded=(), method="moderated_t", min_cells=MIN_PB_CELLS, n_top=20, name=None, fdr=0.05):
        a = self._need_annot() if str(cell_type).lower() != "all" else self._need_proc()
        if method not in DE_METHODS:
            raise ScrnaError(f"unknown method {method!r}; use one of {DE_METHODS}")
        if groups is None and group_key is None:
            raise ScrnaError("give the sample groups (group_key)")
        self._record("pseudobulk_de", cell_type=cell_type, group_a=group_a, group_b=group_b, groups=groups,
                     group_key=group_key, sample_key=sample_key, excluded=list(excluded or ()), method=method,
                     min_cells=min_cells, n_top=n_top, name=name, fdr=fdr)
        if str(cell_type).lower() == "all":
            ct_mask = np.ones(a.n_obs, bool)
            ct_name = "all"
        else:
            labels = a.obs[CELL_TYPE].astype(str)
            hit = [t for t in labels.unique() if t.lower() == str(cell_type).lower()]
            if not hit:
                raise ScrnaError(f"no cell type {cell_type!r}; cell types are {sorted(labels.unique())}")
            ct_name = hit[0]
            ct_mask = (labels == ct_name).values
        contrast = clean_id_part(name or f"{group_b}_vs_{group_a}")
        key = f"{contrast}/{clean_id_part(ct_name)}"
        base = f"scrna/de/{key}"
        unit, grp, keep = self._units(a, sample_key, group_key, groups or {}, excluded)
        tag = f"{clean_id_part(ct_name)}:{contrast}"
        prov = {"tool": "scrna_pseudobulk_de", "cell_type": ct_name, "contrast": f"{group_b} vs {group_a}",
                "sample_key": sample_key, "method": method}
        run = {"cell_type": ct_name, "contrast": contrast, "group_a": group_a, "group_b": group_b,
               "sample_key": sample_key, "method": method, "tested": False}
        self.de_runs[key] = run
        if not self.counts_ok:
            f = Finding("scrna.de_on_normalized_data", "block",
                        f"Pseudobulk DE for {ct_name} was not run: the matrix is not raw counts, and sums of "
                        "normalized values are not counts. Provide raw counts.", [tag], {})
            self._add_test_finding(f)
            self.store.text(base + "/status", "not tested: not raw counts", "DE status", prov)
            return {"tested": False, "reason": f.message, "findings": [f.to_dict()]}
        if self._replicate_check(unit, keep, a):
            f = Finding("scrna.cells_as_replicates", "block",
                        f"DE for {ct_name} ({group_b} vs {group_a}) was asked with {sample_key!r} as the replicate, "
                        "which has about one cell per unit: cells are not independent replicates, and a per-cell "
                        "test reports sample-to-sample variation as a treatment effect. Use the biological "
                        "sample as sample_key (pseudobulk).", [tag], {"sample_key": sample_key})
            self._add_test_finding(f)
            run["cells_as_replicates"] = True
            self.store.text(base + "/status", "not tested: cells as replicates", "DE status", prov)
            return {"tested": False, "reason": f.message, "findings": [f.to_dict()]}
        sel = keep & ct_mask
        ga, gb = str(group_a), str(group_b)
        known = sorted({g for g in grp[keep] if g is not None})
        for g in (ga, gb):
            if g not in known:
                raise ScrnaError(f"group {g!r} not found; groups are {known}")
        sel &= np.isin(grp.astype(str), [ga, gb])
        units = pd.Series(unit[sel]).value_counts()
        dropped = {u: int(n) for u, n in units.items() if n < min_cells}
        use = [u for u in units.index if units[u] >= min_cells]
        ugroup = pd.Series(grp[sel], index=unit[sel]).groupby(level=0).first()
        ua = sorted(u for u in use if ugroup[u] == ga)
        ub = sorted(u for u in use if ugroup[u] == gb)
        run.update({"units_a": ua, "units_b": ub, "dropped_units": dropped,
                    "cells_per_unit": {u: int(units[u]) for u in use}})
        F = []
        with batched(self.store):
            self.store.number(base + "/n_samples_a", len(ua), "", f"{ga} samples with >= {min_cells} {ct_name} cells", prov)
            self.store.number(base + "/n_samples_b", len(ub), "", f"{gb} samples with >= {min_cells} {ct_name} cells", prov)
        if len(ua) < MIN_REPLICATES or len(ub) < MIN_REPLICATES:
            f = Finding("scrna.de_not_possible", "block",
                        f"DE for {ct_name}, {gb} vs {ga}, is not possible: it needs at least {MIN_REPLICATES} "
                        f"biological samples per group with >= {min_cells} cells, and there are {len(ua)} ({ga}) "
                        f"and {len(ub)} ({gb}). Cells from one sample are not replicates, so no p-values can be "
                        "given; report the comparison as not testable (or descriptive only).",
                        [tag], {"units_a": ua, "units_b": ub, "dropped_units": dropped})
            self._add_test_finding(f)
            self.store.text(base + "/status", "not tested: too few samples per group", "DE status", prov)
            return {"tested": False, "cell_type": ct_name, "samples_a": ua, "samples_b": ub,
                    "dropped_samples_too_few_cells": dropped, "reason": f.message, "findings": [f.to_dict()]}
        order = ua + ub
        cnt = a.layers["counts"] if "counts" in a.layers else a.X
        cnt = sparse.csr_matrix(cnt)
        uidx = {u: i for i, u in enumerate(order)}
        rows = np.array([uidx.get(u, -1) for u in unit])
        m = sel & (rows >= 0)
        ind = sparse.csr_matrix((np.ones(m.sum()), (rows[m], np.where(m)[0])), shape=(len(order), a.n_obs))
        C = np.asarray((ind @ cnt).todense()).T          # genes x units
        lib = C.sum(0)
        is_b = np.array([u in ub for u in order])
        n_small = min(len(ua), len(ub))
        min_cpm = 10 / np.median(lib) * 1e6
        cpm = C / lib * 1e6
        gkeep = ((cpm >= min_cpm).sum(1) >= n_small) & (C.sum(1) >= 15)
        if gkeep.sum() < 2:
            raise ScrnaError(f"fewer than 2 genes pass the expression filter in {ct_name}")
        genes = np.asarray(a.var_names)[gkeep]
        with _quiet():
            res, extra = de_test(C[gkeep], is_b, method)
        res.insert(0, "gene", genes)
        res = res.sort_values("p", na_position="last").reset_index(drop=True)
        sig = res[res["fdr"] < fdr]
        n_up, n_down = int((sig["log2fc"] > 0).sum()), int((sig["log2fc"] < 0).sum())
        if n_small == 2:
            F.append(Finding("scrna.de_low_replication", "info",
                             f"DE for {ct_name} rests on 2 samples in a group: power is low and estimates of "
                             "variability are rough; non-significant genes are not evidence of no change.",
                             [tag], {"units_a": ua, "units_b": ub}))
        if dropped:
            F.append(Finding("scrna.de_samples_dropped", "info",
                             f"Samples {_j(sorted(dropped))} had fewer than {min_cells} {ct_name} cells and were left "
                             "out of the pseudobulk DE.", [tag], {"dropped": dropped}))
        for f in F:
            self._add_test_finding(f)
        top = res.head(int(n_top))
        with batched(self.store):
            self.store.number(base + "/n_genes_tested", len(res), "", "genes tested", prov)
            self.store.number(base + "/n_sig", len(sig), "", f"genes with FDR < {fdr}", prov)
            self.store.number(base + "/n_up", n_up, "", f"genes up in {gb} (FDR < {fdr})", prov)
            self.store.number(base + "/n_down", n_down, "", f"genes down in {gb} (FDR < {fdr})", prov)
            for u in order:
                self.store.number(f"{base}/cells/{clean_id_part(u)}", run["cells_per_unit"][u], "cells",
                                  f"{ct_name} cells in {u}", prov)
            for r in top.itertuples():
                gid = f"{base}/{clean_id_part(r.gene)}"
                self.store.number(gid + "/log2fc", r.log2fc, "", f"log2FC of {r.gene}, {gb} over {ga}", prov)
                self.store.number(gid + "/p", r.p, "", f"p-value of {r.gene}", prov)
                self.store.number(gid + "/fdr", r.fdr, "", f"BH FDR of {r.gene}", prov)
            self.store.text(base + "/status", "tested", "DE status", prov)
            self.store.table(base + "/table", res, f"pseudobulk DE in {ct_name}, {gb} vs {ga}")
        run.update({"tested": True, "n_tested": len(res), "n_sig": len(sig), "table": res})
        return {"tested": True, "cell_type": ct_name, "contrast": f"{gb} vs {ga} (log2FC > 0 = higher in {gb})",
                "method": {"moderated_t": "pseudobulk log-CPM, limma-trend moderated t, BH FDR",
                           "nb_glm": "pseudobulk negative-binomial GLM (statsmodels), Wald test, BH FDR",
                           "welch": "pseudobulk log-CPM, Welch t, BH FDR"}[method], **extra,
                "samples_a": {u: run["cells_per_unit"][u] for u in ua},
                "samples_b": {u: run["cells_per_unit"][u] for u in ub},
                "dropped_samples_too_few_cells": dropped,
                "n_genes_tested": len(res), "n_sig_fdr": len(sig), "n_up": n_up, "n_down": n_down,
                "top_genes": [{"gene": r.gene, "log2fc": _r(r.log2fc, 3), "p": _sig(r.p), "fdr": _sig(r.fdr),
                               "ave_logcpm": _r(r.ave_logcpm, 2)} for r in top.itertuples()],
                "ids": {"gene": f"{base}/<gene>/log2fc|p|fdr", "counts": f"{base}/n_sig|n_up|n_down|n_genes_tested",
                        "table": f"{base}/table"},
                "findings": [f.to_dict() for f in F]}

    def _add_test_finding(self, f):
        self.test_findings = [x for x in self.test_findings
                              if not (x.code == f.code and x.samples == f.samples)] + [f]

    # ---------------------------------------------------------------- composition
    def composition(self, group_a, group_b, groups=None, group_key=None, sample_key=SAMPLE, excluded=(),
                    name=None, fdr=0.05):
        a = self._need_annot()
        if groups is None and group_key is None:
            raise ScrnaError("give the sample groups (group_key)")
        self._record("composition", group_a=group_a, group_b=group_b, groups=groups, group_key=group_key,
                     sample_key=sample_key, excluded=list(excluded or ()), name=name, fdr=fdr)
        contrast = clean_id_part(name or f"{group_b}_vs_{group_a}")
        base = f"scrna/composition/{contrast}"
        unit, grp, keep = self._units(a, sample_key, group_key, groups or {}, excluded)
        tag = f"composition:{contrast}"
        prov = {"tool": "scrna_composition", "contrast": f"{group_b} vs {group_a}", "sample_key": sample_key}
        if self._replicate_check(unit, keep, a):
            f = Finding("scrna.cells_as_replicates", "block",
                        f"Composition test asked with {sample_key!r} as the replicate (about one cell per unit); "
                        "proportions are per biological sample.", [tag], {})
            self._add_test_finding(f)
            return {"tested": False, "reason": f.message, "findings": [f.to_dict()]}
        ga, gb = str(group_a), str(group_b)
        known = sorted({g for g in grp[keep] if g is not None})
        for g in (ga, gb):
            if g not in known:
                raise ScrnaError(f"group {g!r} not found; groups are {known}")
        sel = keep & np.isin(grp.astype(str), [ga, gb])
        ct = pd.crosstab(unit[sel], a.obs[CELL_TYPE].astype(str).values[sel])
        ug = pd.Series(grp[sel], index=unit[sel]).groupby(level=0).first()
        prop = ct.div(ct.sum(1), axis=0)
        ua = sorted(u for u in prop.index if ug[u] == ga)
        ub = sorted(u for u in prop.index if ug[u] == gb)
        run = {"units_a": ua, "units_b": ub, "tested": False}
        self.comp_runs[contrast] = run
        if len(ua) < MIN_REPLICATES or len(ub) < MIN_REPLICATES:
            f = Finding("scrna.composition_not_possible", "block",
                        f"Composition {gb} vs {ga} cannot be tested: {len(ua)} and {len(ub)} samples per group "
                        f"(need >= {MIN_REPLICATES}); proportions of cells pooled across one sample's cells are "
                        "not replicated. Report per-sample proportions descriptively only.",
                        [tag], {"units_a": ua, "units_b": ub})
            self._add_test_finding(f)
            return {"tested": False, "samples_a": ua, "samples_b": ub, "reason": f.message,
                    "findings": [f.to_dict()]}
        rows = []
        for t in prop.columns:
            pa, pb = prop.loc[ua, t].values, prop.loc[ub, t].values
            ta, tb = np.arcsin(np.sqrt(pa)), np.arcsin(np.sqrt(pb))
            with _quiet():
                p = stats.ttest_ind(tb, ta, equal_var=False).pvalue
            rows.append({"cell_type": t, "mean_pct_a": 100 * pa.mean(), "mean_pct_b": 100 * pb.mean(),
                         "diff_pct_points": 100 * (pb.mean() - pa.mean()),
                         "log2_ratio": float(np.log2((pb.mean() + 1e-4) / (pa.mean() + 1e-4))),
                         "p": float(p) if np.isfinite(p) else np.nan})
        res = pd.DataFrame(rows)
        res["fdr"] = _bh(res["p"].values)
        res = res.sort_values("p", na_position="last").reset_index(drop=True)
        with batched(self.store):
            for r in res.itertuples():
                tid = f"{base}/{clean_id_part(r.cell_type)}"
                self.store.number(f"{tid}/mean_pct/{clean_id_part(ga)}", r.mean_pct_a, "%",
                                  f"mean % {r.cell_type} in {ga} samples", prov)
                self.store.number(f"{tid}/mean_pct/{clean_id_part(gb)}", r.mean_pct_b, "%",
                                  f"mean % {r.cell_type} in {gb} samples", prov)
                self.store.number(f"{tid}/diff_pct_points", r.diff_pct_points, "",
                                  f"difference in % {r.cell_type}, {gb} minus {ga} (percentage points)", prov)
                self.store.number(f"{tid}/p", r.p, "", f"p-value, {r.cell_type} proportion", prov)
                self.store.number(f"{tid}/fdr", r.fdr, "", f"BH FDR, {r.cell_type} proportion", prov)
            self.store.number(f"{base}/n_samples_a", len(ua), "", f"{ga} samples", prov)
            self.store.number(f"{base}/n_samples_b", len(ub), "", f"{gb} samples", prov)
            self.store.table(f"{base}/table", res, f"cell-type composition, {gb} vs {ga}")
            self.store.table(f"{base}/samples", pd.DataFrame({"sample": ua + ub, "group": [ga] * len(ua) + [gb] * len(ub)}),
                             f"samples of each group in the composition test, {gb} vs {ga}")
        run.update({"tested": True, "table": res})
        F = []
        if min(len(ua), len(ub)) == 2:
            F.append(Finding("scrna.composition_low_replication", "info",
                             "Composition test with 2 samples in a group: low power.", [tag], {}))
        for f in F:
            self._add_test_finding(f)
        return {"tested": True, "contrast": f"{gb} vs {ga}", "samples_a": ua, "samples_b": ub,
                "method": "per-sample proportions; Welch t on arcsine-sqrt proportions per cell type; BH FDR",
                "results": [{"cell_type": r.cell_type, f"mean_pct_{ga}": _r(r.mean_pct_a, 2),
                             f"mean_pct_{gb}": _r(r.mean_pct_b, 2), "diff_pct_points": _r(r.diff_pct_points, 2),
                             "p": _sig(r.p), "fdr": _sig(r.fdr)} for r in res.itertuples()],
                "ids": {"cell_type": f"{base}/<cell_type>/mean_pct/<group>|diff_pct_points|p|fdr"},
                "findings": [f.to_dict() for f in F]}

    # ---------------------------------------------------------------- tables
    def table(self, what, de=None, fmt="long"):
        if what not in TABLES:
            raise ScrnaError(f"unknown table {what!r}; choose from {TABLES}")
        if what == "cell_labels":
            # every loaded cell: cells removed by QC filtering are listed as `removed`, so the table
            # covers the whole input, as an output table of per-cell labels is expected to
            a = self._need_annot()
            kept = pd.DataFrame({"cell_id": a.obs_names.astype(str), "sample": a.obs[SAMPLE].astype(str).values,
                                 "cluster": a.obs[self.annotation["groupby"]].astype(str).values,
                                 "cell_type": a.obs[CELL_TYPE].astype(str).values})
            if self.loaded is None:
                return kept
            gone = ~self.loaded.obs_names.astype(str).isin(set(kept.cell_id))
            removed = pd.DataFrame({"cell_id": self.loaded.obs_names[gone].astype(str),
                                    "sample": self.loaded.obs[SAMPLE][gone].astype(str).values,
                                    "cluster": "removed", "cell_type": "removed"})
            return pd.concat([kept, removed], ignore_index=True)
        if what == "proportions":
            self._need_annot()
            p = self._proportions()
            if fmt == "wide":
                return p.pivot(index="sample", columns="cell_type", values="pct_of_cells").reset_index()
            return p
        if what == "reference":
            if self.reference_table is None:
                raise ScrnaError("call scrna_markers first (it scores the clusters against the marker reference)")
            return self.reference_table
        if what == "clusters":
            self._need_proc()
            if self.annotation:
                return pd.DataFrame([{k: v for k, v in r.items() if k != "flags"} for r in self.annotation["clusters"]])
            return self._by_sample_df(CLUSTER)
        if what == "markers":
            if not self.markers_df:
                raise ScrnaError("call scrna_markers first")
            return next(reversed(self.markers_df.values()))
        if what == "qc":
            a = self._need_loaded()
            kept = set(self.adata.obs_names) if self.adata is not None else set(a.obs_names)
            df = a.obs[[SAMPLE, "total_counts", "n_genes", "pct_mito"]].copy()
            df.insert(0, "cell_id", a.obs_names.astype(str))
            df["passed_qc"] = [c in kept for c in a.obs_names]
            return df
        runs = self.de_runs if what == "de" else self.comp_runs
        tested = {k: r for k, r in runs.items() if r.get("tested")}
        if not tested:
            raise ScrnaError(f"no tested {what} result; run scrna_pseudobulk_de / scrna_composition first")
        if de is None:
            k = list(tested)[-1]
        else:
            want = clean_id_part(de).lower()
            cands = [k for k in tested if k.lower() == str(de).lower() or want in k.lower().split("/")]
            if not cands:
                raise ScrnaError(f"no result {de!r}; results: {list(tested)}")
            k = cands[-1]
        return tested[k]["table"]

    # ---------------------------------------------------------------- verify
    def verify(self, ws=None) -> list:
        out = list(self.load_findings) + list(self.qc_findings) + list(self.filter_findings)
        if self.proc is not None:
            if self.filter_info is None and self.counts_ok:
                out.append(Finding("scrna.no_qc_filter", "warn",
                                   "Cells were clustered without QC filtering (scrna_filter was not run): empty "
                                   "droplets, dying cells and doublets are in every result.", [], {}))
            out += self._dominated(CLUSTER)
        out += list(self.annot_findings) + list(self.test_findings)
        excl = set(map(clean_id_part, (getattr(ws, "excluded", None) or {}).keys()))
        if excl:
            for k, r in list(self.de_runs.items()) + list(self.comp_runs.items()):
                used = {u.split("|")[0] for u in r.get("units_a", []) + r.get("units_b", [])}
                bad = sorted(used & excl)
                if bad:
                    out.append(Finding("scrna.excluded_sample_used", "warn",
                                       f"The result {k} includes excluded sample(s) {_j(bad)}; rerun it after the "
                                       "exclusion (the tools leave excluded samples out).", bad, {"result": k}))
            if self.proc is not None and self.filter_info is not None:
                inproc = set(map(str, self.proc.obs[SAMPLE].unique())) & excl
                if inproc:
                    out.append(Finding("scrna.excluded_sample_clustered", "info",
                                       f"Excluded sample(s) {_j(sorted(inproc))} are still in the clustering; "
                                       "scrna_filter(drop_samples=...) removes them.", sorted(inproc), {}))
        return out


def _cluster(a, resolution, seed):
    """Leiden (igraph) if available, else networkx Louvain on the same kNN graph."""
    sc = _sc()
    try:
        import igraph  # noqa: F401
        sc.tl.leiden(a, resolution=resolution, random_state=seed, flavor="igraph", n_iterations=2,
                     directed=False, key_added="_leiden")
        lab = a.obs.pop("_leiden").astype(str).values
        return lab, "leiden (igraph)"
    except ImportError:
        pass
    import networkx as nx
    G = nx.from_scipy_sparse_array(a.obsp["connectivities"])
    comms = nx.community.louvain_communities(G, weight="weight", resolution=resolution, seed=seed)
    comms = sorted(comms, key=lambda c: (-len(c), min(c)))
    lab = np.empty(a.n_obs, dtype=object)
    for i, c in enumerate(comms):
        lab[list(c)] = str(i)
    return lab.astype(str), "louvain (networkx; igraph/leidenalg not installed)"


def _natural(s):
    return [(0, int(t), "") if t.isdigit() else (1, 0, t) for t in re.split(r"(\d+)", str(s)) if t]


def _norm_label(x):
    words = re.sub(r"[^a-z0-9+ ]", " ", str(x).lower().replace("-", " ")).split()
    return " ".join(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in words)


def _mixed_lineages(row):
    """[(lineage, presence)] of the lineages (MIXED_LINEAGES) present in one row of lineage_presence (>= PRESENT_MIN),
    most present first."""
    out = [(lin, float(row[lin])) for lin in MIXED_LINEAGES if lin in row.index and row[lin] >= subtypes.PRESENT_MIN]
    return sorted(out, key=lambda kv: -kv[1])


def _mixed_label(lins):
    """'mixed cluster (B + T markers)' for the two most present lineages."""
    return f"{MIXED_PREFIX} ({' + '.join(MIXED_LINEAGES[x] for x, _ in lins[:2])} markers)"


def is_mixed_label(label):
    """A mixed or unresolved cluster's name (no lineage of its own)."""
    low = str(label).lower()
    return low.startswith(MIXED_PREFIX) or low == UNRESOLVED_LABEL


def _contradicted(label, canon_scores):
    """The scrna_annotate check: the label's own broad type is not up while another broad type clearly is."""
    own = canonical_type(label)
    if own is None or own not in canon_scores.index:
        return False
    canon_scores = canon_scores.round(2)            # as scrna_annotate reports and checks them
    best = canon_scores.idxmax()
    return bool(best != own and canon_scores[best] >= CONTRADICT_MIN
                and canon_scores[best] - canon_scores[own] >= CONTRADICT_GAP and canon_scores[own] < LABEL_OWN_MAX)


def _panel_confirms(v):
    """The suggestion's own subtype panel scores clearly best for it (scrna_subtypes.pick_subtype's rule)."""
    sc = v.get("subtype_scores") or {}
    if not sc or next(iter(sc)) != v.get("label") or not v.get("family_lineage_ok"):
        return False        # (round-2 airway: a fibroblast cluster with ambient club-cell transcripts is not confirmed)
    vals = list(sc.values())
    return vals[0] >= subtypes.SUB_MIN and vals[0] - (vals[1] if len(vals) > 1 else 0.0) >= subtypes.SUB_MARGIN


def _same_type(label, suggested):
    """True when an agent's label names the suggested type, or the same broad type (canonical words)."""
    if _norm_label(label) == _norm_label(suggested):
        return True
    # glutamatergic and GABAergic neurons are different types (round 2's organoid runs swapped them unremarked)
    na, nb = subtypes.neuron_class(label), subtypes.neuron_class(suggested)
    if na and nb and na != nb:
        return False
    a, b = canonical_type(label), canonical_type(suggested)
    return a is not None and a == b


def _ablate():
    """Evaluation switches (environment BA_SCRNA_ABLATE, comma-separated): no_refine, no_split, split_all (also name
    the parts of clusters mixing lineages on accept_suggested), no_veto, no_tissue_qc; v1.8 (eval/SCRNA-DIAGNOSIS-4.md):
    no_cnv, no_ambient, no_panel_support, no_complement, no_ambiguous, no_new_types; 2026-12-28: no_gate (marker
    gates of T/NK clusters); 2026-12-31: no_gate_t (no 'T' gate for T cells undecided between CD4 and CD8). Used only
    to measure each change on its own; empty in normal use."""
    import os
    return set(x.strip() for x in os.environ.get("BA_SCRNA_ABLATE", "").split(",") if x.strip())


def _j(xs):
    return ", ".join(map(str, xs))


def _sig(v):
    if v is None or not np.isfinite(v):
        return None
    return float(f"{v:.3g}")


def replay(recipe, data_paths, store: ArtifactStore) -> ScrnaSession:
    """Re-run a recorded scRNA analysis without the model. recipe: the session recipe, a
    recipe.json path or dict (its assays.scrna part is used); data_paths: the data
    directory or {file name: path}."""
    if isinstance(recipe, (str, Path)):
        recipe = json.loads(Path(recipe).read_text())
    if "assays" in recipe:
        recipe = recipe["assays"]["scrna"]
    if isinstance(data_paths, dict):
        paths = {k: Path(v) for k, v in data_paths.items()}

        def resolve(n):
            if n not in paths:
                raise ScrnaError(f"no path given for {n}")
            return paths[n]
    else:
        root = Path(data_paths)

        def resolve(n):
            return root / n
    s = ScrnaSession(store)
    for op in recipe["ops"]:
        kw = {k: v for k, v in op.items() if k != "op"}
        if op["op"] == "load":
            s.load(resolve=resolve, **kw)
        else:
            getattr(s, op["op"])(**kw)
    return s
