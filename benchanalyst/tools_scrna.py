"""scRNA-seq tools for the agent. The session lives in ws.assays["scrna"].

Order: scrna_load -> scrna_qc_summary -> scrna_filter -> scrna_process ->
scrna_markers (with a suggested cell type per cluster) [-> scrna_subcluster for mixed clusters] ->
scrna_annotate -> scrna_pseudobulk_de / scrna_composition -> scrna_write_table. Every number in a result is
stored; the `ids` field of each result gives the artifact ID pattern to cite.
"""

import functools
import json
from pathlib import Path

import pandas as pd

from . import compute
from .artifacts import clean_id_part
from .assays.scrna import DE_METHODS, MARKERS_BUDGET, TABLES, ScrnaError, ScrnaSession
from .tools import ToolError, tool

COUNT_SUFFIXES = (".h5ad", ".h5", ".hdf5", ".loom")
# names a sheet may use for the column the tables call `sample` (one biological sample / donor per value)
SAMPLE_SYNONYMS = ("sample", "sample_id", "sample_name", "donor", "donor_id", "patient", "patient_id", "subject",
                   "subject_id", "individual", "replicate", "mouse", "animal")
LONG_PROPORTION_COLUMNS = {"cell_type", "pct_of_cells", "n_cells"}


def _safe(fn):
    """Turn unexpected library errors (scanpy, anndata) into tool errors the model can read,
    instead of ending the run."""
    @functools.wraps(fn)
    def wrap(ws, *a, **kw):
        try:
            return fn(ws, *a, **kw)
        except (ToolError, ScrnaError, compute.ComputeError, TypeError, KeyError):
            raise
        except Exception as e:   # noqa: BLE001
            raise ScrnaError(f"{fn.__name__} failed: {type(e).__name__}: {str(e)[:300]}") from e
    return wrap


def _sess(ws) -> ScrnaSession:
    s = ws.assays.get("scrna")
    if s is None:
        raise ToolError("call scrna_load first")
    return s


def _with_keys(ws, found):
    ws.findings.extend(found)
    return [f.to_dict() | {"key": ws.findings.key(f)} for f in found]


def _count_inputs(ws):
    names = []
    for f in ws.file_names():
        low = f.lower()
        if low.endswith(COUNT_SUFFIXES):
            names.append(f)
        elif low.endswith(("matrix.mtx", "matrix.mtx.gz")):
            d = str(Path(f).parent)
            names.append(d)
    return sorted(dict.fromkeys(names))


def _groups(ws, sess, group_key):
    """(groups dict or None, group_key or None): an obs column wins; otherwise a field of the
    conditions recorded for each sample (record_conditions)."""
    a = sess.current()
    if group_key in a.obs.columns:
        return None, group_key
    vals = {s: c[group_key] for s, c in ws.conditions.items() if group_key in c}
    if vals:
        return vals, None
    fields = sorted({k for c in ws.conditions.values() for k in c})
    raise ToolError(f"{group_key!r} is neither an obs column ({[c for c in a.obs.columns if c not in ('total_counts', 'n_genes', 'pct_mito', 'doublet_score', 'predicted_doublet')]}) "
                    f"nor a recorded condition field ({fields}); pass sample_sheet to scrna_load or call "
                    "record_conditions")


@tool("Load scRNA-seq data: .h5ad, 10x .h5, .loom or a 10x matrix directory (matrix.mtx.gz, features.tsv.gz, "
      "barcodes.tsv.gz). Default: every such file in the data directory. Several files are concatenated, one "
      "sample per file (named after the file) unless sample_key names the obs column that holds the sample; one "
      "file with a sample or donor column (sample, sample_id, donor_id, ...) is split by it without sample_key. "
      "sample_sheet: a CSV in the data directory with a sample column; its other columns (condition, donor, "
      "...) are attached to the cells of each sample. Returns cells, genes and cells per sample, whether the "
      "matrix holds raw integer counts, mitochondrial genes, the obs columns (with values) and findings.",
      {"files": {"type": "array", "items": {"type": "string"}},
       "sample_key": {"type": "string", "description": "obs column with the sample of each cell"},
       "sample_sheet": {"type": "string", "description": "CSV with a sample column and per-sample fields"}})
@_safe
def scrna_load(ws, files=None, sample_key=None, sample_sheet=None):
    names = files or _count_inputs(ws)
    if not names:
        raise ToolError(f"no scRNA-seq count files in the data directory; files are {ws.file_names()}")
    for n in names:
        ws.data_path(n)
    if sample_sheet:
        ws.data_path(sample_sheet)
    sess = ScrnaSession(ws.store)
    res = sess.load(names, ws.data_path, sample_key=sample_key, sample_sheet=sample_sheet, auto_sample_key=True)
    ws.assays["scrna"] = sess
    res["findings"] = _with_keys(ws, sess.load_findings)
    return res


@tool("Per-sample QC distributions (5/25/50/75/95th percentiles) of total counts, genes per cell and % "
      "mitochondrial reads, a doublet estimate (scrublet), and suggested thresholds (median +/- MAD rule) with "
      "the % of each sample's cells they would remove. Read it before choosing scrna_filter thresholds.",
      {"samples": {"type": "array", "items": {"type": "string"}},
       "doublets": {"type": "boolean", "description": "run scrublet (default true)"}})
@_safe
def scrna_qc_summary(ws, samples=None, doublets=True):
    sess = _sess(ws)
    res = sess.qc_summary(samples, bool(doublets))
    res["findings"] = _with_keys(ws, sess.qc_findings)
    return res


@tool("Remove low-quality cells and rarely detected genes. Thresholds are per cell: min_genes/max_genes "
      "(genes detected), min_counts/max_counts (total UMIs), max_pct_mito; remove_doublets drops scrublet calls; "
      "drop_samples removes whole samples (default: the samples excluded with exclude_samples). per_sample=true "
      "applies scrna_qc_summary's suggested thresholds per sample (MAD rule per sample, with the tissue's "
      "mitochondrial ceiling; a threshold given here overrides that criterion). Rerunning replaces the previous "
      "filter and clears clustering and annotation. Reports cells kept per sample, and a finding when the "
      "thresholds remove most of one population seen before QC.",
      {"min_genes": {"type": "number"}, "max_genes": {"type": "number"},
       "min_counts": {"type": "number"}, "max_counts": {"type": "number"},
       "max_pct_mito": {"type": "number"},
       "min_cells_per_gene": {"type": "integer", "description": "keep genes detected in at least this many cells (default 3)"},
       "remove_doublets": {"type": "boolean"},
       "drop_samples": {"type": "array", "items": {"type": "string"}},
       "per_sample": {"type": "boolean", "description": "per-sample suggested thresholds (after scrna_qc_summary)"}})
@_safe
def scrna_filter(ws, min_genes=None, max_genes=None, min_counts=None, max_counts=None, max_pct_mito=None,
                 min_cells_per_gene=3, remove_doublets=False, drop_samples=None, per_sample=False):
    sess = _sess(ws)
    if drop_samples is None:
        known = set(sess.sample_names())
        drop_samples = [s for s in ws.excluded if clean_id_part(s) in known]
    if isinstance(per_sample, str):
        per_sample = per_sample.strip().lower() in ("true", "1", "yes")
    res = sess.filter(min_genes, max_genes, min_counts, max_counts, max_pct_mito, min_cells_per_gene,
                      bool(remove_doublets), [clean_id_part(s) for s in drop_samples] or None,
                      per_sample=bool(per_sample))
    res["findings"] = _with_keys(ws, sess.filter_findings)
    return res


@tool("Normalize (counts per 10k, log1p), select highly variable genes, PCA, kNN graph and cluster (Leiden "
      "with igraph if installed, else Louvain). Higher resolution = more clusters. batch_key (an obs column, "
      "e.g. sample) applies ComBat before PCA when samples separate by batch. umap=true stores a UMAP figure. "
      "Returns clusters with sizes and cells per sample, and the PCA variance per component.",
      {"n_hvg": {"type": "integer", "description": "default 2000"},
       "n_pcs": {"type": "integer", "description": "default 30"},
       "resolution": {"type": "number", "description": "default 1.0"},
       "n_neighbors": {"type": "integer", "description": "default 15"},
       "batch_key": {"type": "string"}, "umap": {"type": "boolean"}})
@_safe
def scrna_process(ws, n_hvg=2000, n_pcs=30, resolution=1.0, n_neighbors=15, batch_key=None, umap=False):
    sess = _sess(ws)
    res = sess.process(int(n_hvg), int(n_pcs), float(resolution), int(n_neighbors), batch_key, bool(umap),
                       offload=_offload(ws, sess))
    res["findings"] = _with_keys(ws, sess._dominated("leiden"))
    return res


def _offload(ws, sess):
    """The lab's cluster for scrna_process (compute.py) when it is on and the data have at least
    compute.scrna_min_cells cells; None processes here (smaller data are done before a job would leave the queue)."""
    a = sess.adata
    if a is None or a.n_obs < int(compute.setting(ws.settings, "compute.scrna_min_cells")):
        return None
    return compute.offloader(ws)


@tool("Top marker genes of each cluster (Wilcoxon rank test, each cluster vs all other cells): gene, log2 fold "
      "change and % of cells expressing it inside vs outside the cluster, and a suggested cell type per cluster "
      "from a built-in reference of canonical markers of major cell types (with the % of cells expressing its "
      "top markers, and low-confidence and mixed clusters marked). Use them to name the clusters: "
      "scrna_annotate(accept_suggested=true) takes the suggestions.",
      {"groupby": {"type": "string", "description": "obs column, default leiden (the clusters)"},
       "n": {"type": "integer", "description": "genes per cluster, default 10"},
       "include_uninformative": {"type": "boolean", "description": "also list mitochondrial, ribosomal "
                                 "and MALAT1/NEAT1/XIST genes (left out by default)"},
       "tissue": {"type": "string", "description": "tissue of the cells (e.g. 'lung', 'retina'), to add that "
                  "tissue's own cell types to the reference; default: the obs 'tissue' column"}})
@_safe
def scrna_markers(ws, groupby="leiden", n=10, include_uninformative=False, tissue=None):
    return _sess(ws).markers(groupby, int(n), include_uninformative=bool(include_uninformative), tissue=tissue)


@tool("Split mixed clusters (scrna_markers lists them under mixed_clusters): re-cluster each one within its own "
      "cells (Leiden on their neighbour graph), so cluster c becomes c.0, c.1, ... Then returns the new clusters' "
      "markers and suggested cell types, as scrna_markers does; annotate after it.",
      {"clusters": {"type": "array", "items": {"type": "string"}},
       "resolution": {"type": "number", "description": "default 0.5"}},
      ["clusters"])
@_safe
def scrna_subcluster(ws, clusters, resolution=0.5):
    sess = _sess(ws)
    if isinstance(clusters, (str, int)):
        clusters = [c.strip() for c in str(clusters).strip("[]").replace("'", "").replace('"', "").split(",")
                    if c.strip()]
    res = sess.subcluster(clusters, float(resolution))
    head = {"subclustered": res["split"], "n_clusters": res["n_clusters"]}
    return {**head, **sess.markers("leiden", 10, budget=MARKERS_BUDGET - len(json.dumps(head)) - 50)}


@tool("Subtype panel scores per cluster (curated panels with sources: endothelial artery/vein/capillary/lymphatic, "
      "pericyte/vascular or visceral smooth muscle/fibroblast, T/NK/ILC and CD4/CD8, monocyte/macrophage/DC, "
      "B/plasma, glutamatergic/GABAergic neurons and developing progenitors, kidney nephron segments, airway and "
      "intestinal epithelium). For each cluster in a family: the top subtype scores with marker detection, the "
      "subtype the suggestion takes (or why none), the lineage presence and, for mixed clusters, the parts. "
      "scrna_markers' suggestions already use these subtypes; this shows the scores so you can choose.",
      {"clusters": {"type": "array", "items": {"type": "string"}, "description": "default: every cluster in a family"},
       "groupby": {"type": "string", "description": "default leiden"}})
@_safe
def scrna_subtypes(ws, clusters=None, groupby="leiden"):
    if isinstance(clusters, (str, int)):
        clusters = [c.strip() for c in str(clusters).strip("[]").replace("'", "").replace('"', "").split(",")
                    if c.strip()]
    return _sess(ws).subtype_report(clusters or None, groupby)


@tool("Copy-number signal per cluster (inferCNV-style), to tell malignant from normal cells in tumour samples: "
      "expression along each chromosome arm (GRCh38 gene positions) relative to normal reference cells (immune, "
      "endothelial, mural and fibroblast clusters, and cells from samples the metadata call normal), per cluster and "
      "sample. Returns per cluster the changed arms (e.g. +20q, -18q), the share of its cells with a clear change, the "
      "share from tumour samples and the call, and stores a heatmap. Clusters are called malignant only when the "
      "metadata say tumour; scrna_markers already suggests 'malignant cell' for them. reference: clusters to use as "
      "the normal reference instead of the automatic choice.",
      {"clusters": {"type": "array", "items": {"type": "string"}, "description": "default: every cluster"},
       "reference": {"type": "array", "items": {"type": "string"},
                     "description": "clusters of normal cells to compare with (default: automatic)"},
       "groupby": {"type": "string", "description": "default leiden"}})
@_safe
def scrna_cnv(ws, clusters=None, reference=None, groupby="leiden"):
    def _list(v):
        if isinstance(v, (str, int)):
            return [c.strip() for c in str(v).strip("[]").replace("'", "").replace('"', "").split(",") if c.strip()]
        return v
    return _sess(ws).cnv_report(_list(clusters) or None, _list(reference) or None, groupby)


@tool("CellTypist predictions as evidence beside the marker scores: a logistic-regression model trained on a "
      "reference atlas labels every cell; the vote per cluster is stored and shown in scrna_markers and "
      "scrna_annotate, and a finding says when it puts a cluster in another lineage than its label. It never "
      "overrides the markers. model='auto' picks one by tissue (heart, lung/airway, gut, liver, skin, developing "
      "or adult brain, hippocampus, endometrium, pancreas, fetal; otherwise the immune model, for immune cells "
      "only), or name one (e.g. Immune_All_Low, Adult_Human_Vascular, Human_Lung_Atlas). Models are local files; "
      "the result names the model, its version and the studies it was trained on.",
      {"model": {"type": "string", "description": "'auto' (default) or a CellTypist model name"},
       "majority_voting": {"type": "boolean", "description": "also store each cluster's majority label per cell "
                           "(default true)"}})
@_safe
def scrna_celltypist(ws, model="auto", majority_voting=True):
    if isinstance(majority_voting, str):
        majority_voting = majority_voting.strip().lower() in ("true", "1", "yes")
    return _sess(ws).run_celltypist(model or "auto", bool(majority_voting))


@tool("Name the clusters. accept_suggested=true takes the cell type scrna_markers suggested for each cluster "
      "(built-in marker reference, refined to subtypes by curated panels; mixed clusters are named part by part); "
      "add mapping {cluster: cell type} to change some of them. Or mapping alone "
      "(your reading of scrna_markers for every cluster; several clusters may share a name, which merges them; "
      "use 'unknown' when unsure), or marker_sets {cell type: [marker genes]} to score each cluster and assign the "
      "best type, or obs_column to use labels already in the file. A mapping must be written from scrna_markers "
      "of the current clustering (after re-clustering, run scrna_markers again); every label is checked against "
      "its lineage's markers (an immune name needs PTPRC, an epithelial, endothelial, mural or neuronal name its "
      "lineage's markers, a glutamatergic or GABAergic name must not contradict those markers: a blocking finding "
      "with the fix) and against the reference suggestion (and CellTypist's vote, if run). Reports per cluster the "
      "label, the suggestion and top markers, how many cell types the clusters make, and stores cell-type % per "
      "sample.",
      {"accept_suggested": {"type": "boolean", "description": "use the suggested cell types (mapping overrides "
                            "the clusters it names)"},
       "mapping": {"type": "object", "additionalProperties": {"type": "string"}},
       "marker_sets": {"type": "object", "additionalProperties": {"type": "array", "items": {"type": "string"}}},
       "obs_column": {"type": "string"},
       "groupby": {"type": "string", "description": "default leiden"},
       "tissue": {"type": "string", "description": "tissue of the cells, for the reference (default: obs 'tissue')"}})
@_safe
def scrna_annotate(ws, mapping=None, marker_sets=None, obs_column=None, groupby="leiden", accept_suggested=False,
                   tissue=None):
    sess = _sess(ws)
    if isinstance(accept_suggested, str):
        accept_suggested = accept_suggested.strip().lower() in ("true", "1", "yes")
    res = sess.annotate(mapping=mapping, marker_sets=marker_sets, groupby=groupby, obs_column=obs_column,
                        accept_suggested=bool(accept_suggested), tissue=tissue)
    res["findings"] = _with_keys(ws, sess.annot_findings)
    return res


@tool("Pseudobulk differential expression in one cell type between two groups of samples: counts are summed "
      "per sample (the replicate), genes filtered for expression, and tested with a limma-trend moderated t on "
      "log-CPM (default), a negative-binomial GLM (nb_glm) or Welch t, with BH FDR. log2FC > 0 means higher in "
      "group_b (group_a is the reference). group_key is an obs column (e.g. from the sample sheet) or a "
      "condition field from record_conditions. Needs >= 2 samples per group with >= min_cells cells; "
      "otherwise it refuses (cells are not replicates). Excluded samples are left out.",
      {"cell_type": {"type": "string", "description": "a name from scrna_annotate, or 'all'"},
       "group_key": {"type": "string"}, "group_a": {"type": "string", "description": "reference group"},
       "group_b": {"type": "string"},
       "sample_key": {"type": "string", "description": "obs column of the biological replicate, default sample"},
       "method": {"type": "string", "enum": list(DE_METHODS)},
       "min_cells": {"type": "integer", "description": "minimum cells of the type per sample, default 10"},
       "name": {"type": "string", "description": "contrast name for the artifact IDs, default <b>_vs_<a>"}},
      ["cell_type", "group_key", "group_a", "group_b"])
@_safe
def scrna_pseudobulk_de(ws, cell_type, group_key, group_a, group_b, sample_key="sample", method="moderated_t",
                        min_cells=10, name=None):
    sess = _sess(ws)
    groups, gk = _groups(ws, sess, group_key)
    res = sess.pseudobulk_de(cell_type, group_a, group_b, groups=groups, group_key=gk, sample_key=sample_key,
                             excluded=list(ws.excluded), method=method, min_cells=int(min_cells), name=name)
    res["findings"] = _with_keys(ws, [f for f in sess.test_findings
                                      if f.to_dict() in res.get("findings", [])])
    return res


@tool("Compare cell-type composition between two groups of samples: per-sample % of each cell type, Welch t on "
      "arcsine-sqrt proportions, BH FDR across cell types. Needs >= 2 samples per group. Excluded samples are "
      "left out.",
      {"group_key": {"type": "string"}, "group_a": {"type": "string", "description": "reference group"},
       "group_b": {"type": "string"},
       "sample_key": {"type": "string", "description": "default sample"},
       "name": {"type": "string"}},
      ["group_key", "group_a", "group_b"])
@_safe
def scrna_composition(ws, group_key, group_a, group_b, sample_key="sample", name=None):
    sess = _sess(ws)
    groups, gk = _groups(ws, sess, group_key)
    res = sess.composition(group_a, group_b, groups=groups, group_key=gk, sample_key=sample_key,
                           excluded=list(ws.excluded), name=name)
    res["findings"] = _with_keys(ws, [f for f in sess.test_findings
                                      if f.to_dict() in res.get("findings", [])])
    return res


@tool("Write a result table to a CSV in the output directory. what: cell_labels (cell_id,sample,cluster,"
      "cell_type), proportions (sample,cell_type,n_cells,pct_of_cells; format wide = one row per sample), de "
      "(a pseudobulk DE result; `result` picks it by cell type or contrast, default the latest), composition, "
      "markers, qc (per-cell QC metrics and pass/fail), clusters. Excluded samples get a note column.",
      {"filename": {"type": "string"}, "what": {"type": "string", "enum": list(TABLES)},
       "result": {"type": "string"}, "format": {"type": "string", "enum": ["long", "wide"]},
       "columns": {"type": "object", "additionalProperties": {"type": "string"},
                   "description": "pick and rename columns when the sheet names them: {output column: table "
                                  "column}, e.g. {\"donor_id\": \"sample\", \"cell_type\": \"cell_type\", "
                                  "\"pct_of_cells\": \"pct_of_cells\"}"}},
      ["filename", "what"])
@_safe
def scrna_write_table(ws, filename, what, result=None, format="long", columns=None):
    if isinstance(columns, str) and columns.strip()[:1] in "{[":
        columns = json.loads(columns)
    cmap = None
    if columns:
        cmap = {str(c): str(c) for c in columns} if isinstance(columns, list) else \
            {str(k): str(v) for k, v in columns.items()}
    notes = []
    if cmap and what == "proportions" and format == "wide" and set(cmap.values()) & LONG_PROPORTION_COLUMNS:
        # the columns asked for (cell_type, pct_of_cells, ...) exist only in the long table
        format = "long"
        notes.append("columns name long-table columns (one row per sample and cell type), so the long table was "
                     "written")
    df = _sess(ws).table(what, result, format)
    if ws.excluded and "sample" in df.columns:
        excl = {clean_id_part(s): r for s, r in ws.excluded.items()}
        df = df.copy()
        df["note"] = [("excluded: " + excl[s]) if s in excl else "" for s in df["sample"].astype(str)]
    if cmap:
        for k, v in list(cmap.items()):
            if v not in df.columns and "sample" in df.columns and v.strip().lower() in SAMPLE_SYNONYMS:
                cmap[k] = "sample"          # the table's sample column holds the donor / sample of each row
                notes.append(f"{k!r} written from the table's 'sample' column")
        unknown = sorted({v for v in cmap.values() if v not in df.columns})
        if unknown:
            raise ToolError(f"no column(s) {unknown} in the {what} table; its columns are {list(df.columns)}")
        out = pd.DataFrame({k: df[v].to_numpy() for k, v in cmap.items()})
        if "note" in df.columns and "note" not in cmap and (df["note"].astype(str) != "").any():
            out["note"] = df["note"].to_numpy()      # why a row is excluded stays visible
        df = out
    p = ws.out_path(filename)
    df.to_csv(p, index=False)
    ws.outputs.append(p.name)
    res = {"wrote": p.name, "rows": len(df), "columns": list(df.columns)}
    if notes:
        res["notes"] = notes
    return res


# the working board's changes (QC, clustering, labels) are replayed into new versions by its hook
from . import scrnaboard  # noqa: E402,F401
