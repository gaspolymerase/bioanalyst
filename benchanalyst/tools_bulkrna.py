"""Agent tools for bulk RNA-seq count tables (registered with the shared @tool registry).

The session lives in ws.assays["bulkrna"]; every number a tool returns is stored as an artifact (bulk/...) that the
report cites. Sample groups come from record_conditions and/or a sample sheet given to bulk_load.
"""

import json

from .assays.bulkrna import DE_METHODS, NORM_METHODS, TABLES, BulkError, BulkSession, find_count_files
from .assays.omics_detect import sniff_format
from .tablecols import ColumnError, select_columns
from .tools import ToolError, tool

MAX_SAMPLES_SHOWN = 40


def _sess(ws) -> BulkSession:
    s = ws.assays.get("bulkrna")
    if s is None:
        raise ToolError("call bulk_load first")
    return s


def _run(ws, fn, *a, **kw):
    """Run a session op; push the findings it raised to the workspace and return them with their keys."""
    s = _sess(ws)
    before = {(f.code, tuple(f.samples), f.message) for f in s.all_findings()}
    try:
        res = fn(*a, **kw)
    except BulkError as e:
        raise ToolError(str(e)) from None
    new = [f for f in s.all_findings() if (f.code, tuple(f.samples), f.message) not in before]
    ws.findings.extend(new)
    if isinstance(res, dict):
        res["findings"] = [f.to_dict() | {"key": ws.findings.key(f)} for f in new]
    return res


def _support(ws, role):
    """Data files of a support kind ('annotation', 'tx2gene', 'genesets') or sample sheets in the folder."""
    out = []
    for name in ws.file_names():
        p = ws.data_dir / name
        try:
            r = sniff_format(p) or {}
        except Exception:  # noqa: BLE001
            r = {}
        if role == "sheet":
            if p.suffix.lower() in (".csv", ".tsv", ".txt") and not r.get("assay") and not r.get("role"):
                head = p.read_text(errors="replace").splitlines()[:1]
                low = head[0].lower() if head else ""
                if any(w in low for w in ("sample", "bam", "library")) and \
                        any(w in low for w in ("condition", "group", "treatment", "genotype", "sex", "strain")):
                    out.append(name)
        elif r.get("role") == role or (role == "tx2gene" and r.get("role") == "annotation"):
            out.append(name)
    return out


@tool("Load bulk RNA-seq count tables (all count files in the data folder if none are named), recognized by content: "
      "featureCounts .txt, STAR ReadsPerGene.out.tab (strand column chosen by a stated rule: the larger strand column "
      ">= 90% of reads -> that column, <= 60% -> unstranded column 2, else column 2 with a finding), Salmon quant.sf "
      "and kallisto abundance.tsv/.h5 (estimated counts NumReads/est_counts, never TPM, summed to genes with tx2gene: a "
      "GTF, GFF3 or two-column file; found in the folder when there is one), RSEM .genes.results, nf-core/rnaseq "
      "merged tables (gene_counts, not gene_tpm), or a genes x samples matrix. sample_sheet: a CSV with a sample "
      "column and condition/batch/sex columns (found automatically when there is one). Checks: values that are not "
      "counts (TPM/CPM column sums ~1e6, log-scaled, negative; non-integer values), Excel-mangled gene names "
      "(SEPT2 -> 2-Sep), mixed identifier types and version suffixes, tx2gene mismatches, ambiguous strandedness; "
      "files with largely different gene sets (two genomes) become separate count batches, not zero-filled; a batch "
      "is named from a sample-sheet column that differs between batches (strain), else from the part of the file "
      "names that differs (counttable_fnn23 -> fnn23); batch_names={file or automatic name: name} sets them (e.g. "
      "{\"counttable_fnn23.txt\": \"FNN23\"}); the names are the count_batch field of every table. "
      "replicate_of: the sheet column naming each run's biological sample (or {run: sample}) when runs, lanes or "
      "libraries are technical repeats: their counts are summed per biological sample (DESeq2 collapseReplicates), "
      "which is then the sample; never group runs by their order. "
      "Stores bulk/<sample>/library_size and detected_genes, bulk/batch/<batch>/files.",
      {"files": {"type": "array", "items": {"type": "string"}},
       "tx2gene": {"type": "string", "description": "GTF/GFF3/two-column file for Salmon/kallisto"},
       "sample_sheet": {"type": "string"},
       "sample_map": {"type": "object", "additionalProperties": {"type": "string"},
                      "description": "{column or file sample name: sample}"},
       "organism": {"type": "string", "enum": ["human", "mouse", "other"]},
       "batch_names": {"type": "object", "additionalProperties": {"type": "string"},
                       "description": "{count file, its stem or the automatic batch name: batch name (strain)}"},
       "replicate_of": {"description": "sample-sheet column naming each run's biological sample, or {run: sample}: "
                                       "technical runs are summed per biological sample"}})
def bulk_load(ws, files=None, tx2gene=None, sample_sheet=None, sample_map=None, organism=None, batch_names=None,
              replicate_of=None):
    if files:
        names = [str(f) for f in files]
        for n in names:
            ws.data_path(n)
    else:
        names = [str(p.relative_to(ws.data_dir)) for p in find_count_files(ws.data_dir)]
        if not names:
            raise ToolError("no count table in the data folder (featureCounts, STAR ReadsPerGene, Salmon quant.sf, "
                            "kallisto abundance, RSEM genes.results, nf-core merged table, genes x samples matrix)")
        kinds = {(sniff_format(ws.data_dir / n) or {}).get("format") for n in names}
        if len(kinds) > 1:             # e.g. a merged nf-core table and per-sample files: prefer the merged table
            for pref in ("nfcore", "featurecounts", "matrix"):
                if pref in kinds:
                    names = [n for n in names if (sniff_format(ws.data_dir / n) or {}).get("format") == pref][:1]
                    break
    fmts = {(sniff_format(ws.data_dir / n) or {}).get("format") for n in names}
    if tx2gene is None and fmts & {"salmon", "kallisto_tsv", "kallisto_h5"}:
        cands = _support(ws, "tx2gene")
        if len(cands) == 1:
            tx2gene = cands[0]
    if sample_sheet is None:
        sh = _support(ws, "sheet")
        if len(sh) == 1:
            sample_sheet = sh[0]
    s = BulkSession(ws.store)
    ws.assays["bulkrna"] = s
    res = _run(ws, s.load, names, ws.data_path, tx2gene=tx2gene, sample_map=sample_map,
               organism=None if organism == "other" else organism, sample_sheet=sample_sheet,
               batch_names=batch_names if isinstance(batch_names, dict) else None,
               replicate_of=replicate_of if isinstance(replicate_of, (str, dict)) and replicate_of else None)
    if tx2gene:
        res["tx2gene"] = tx2gene
    if sample_sheet:
        res["sample_sheet_file"] = sample_sheet
    for k in ("library_size", "detected_genes"):
        if isinstance(res.get(k), dict) and len(res[k]) > MAX_SAMPLES_SHOWN:
            res[k] = dict(list(res[k].items())[:MAX_SAMPLES_SHOWN])
            res["note"] = "per-sample values trimmed; all are stored (bulk/<sample>/...)"
    return res


@tool("Sample QC of the counts: library sizes, detected genes, PCA of log-CPM (top 500 variable genes, % variance per "
      "PC), the sample-sample correlation matrix, outliers (median correlation to the others with robust z < -3, or "
      "far out on the PCA), duplicated libraries (r >= 0.9995 or identical counts), low libraries (< 1 million reads "
      "or < 0.2 x the median) and, for human/mouse with sex in the sheet or conditions, XIST vs chrY genes (RPS4Y1, "
      "DDX3Y, KDM5D, UTY, EIF1AY) against the stated sex. Stores bulk/qc/pca, bulk/qc/correlation, bulk/qc/samples.")
def bulk_qc(ws):
    s = _sess(ws)
    return _run(ws, s.qc, conditions=ws.conditions or None, excluded=list(ws.excluded))


@tool("Filter low-count genes with edgeR's filterByExpr rule: CPM >= min_count reads at the median library size in at "
      "least the smallest group's number of samples (give group_field), and >= min_total_count reads in total. "
      "Stores bulk/filter/n_kept.",
      {"group_field": {"type": "string", "description": "condition field defining the groups, e.g. condition"},
       "min_count": {"type": "number"}, "min_total_count": {"type": "number"}})
def bulk_filter(ws, group_field=None, min_count=10, min_total_count=15):
    s = _sess(ws)
    return _run(ws, s.filter, group_field=group_field, conditions=ws.conditions or None, min_count=min_count,
                min_total_count=min_total_count, excluded=list(ws.excluded))


@tool("Normalize library sizes: 'tmm' (edgeR TMM, default) or 'median_ratio' (DESeq2 size factors). Stores "
      "bulk/norm/<sample>/factor and the log2 CPM table bulk/expr/logcpm (heatmaps, per-gene plots).",
      {"method": {"type": "string", "enum": list(NORM_METHODS)}})
def bulk_normalize(ws, method="tmm"):
    s = _sess(ws)
    return _run(ws, s.normalize, method=method, excluded=list(ws.excluded))


@tool("Differential expression with a design from the recorded conditions / sample sheet: group_field is the main "
      "factor (two or more groups); contrasts like 'treated - control' or ['KO vs WT', 'DKO vs WT'] (default: every "
      "group against the reference, a control-like group or the one named by reference; 'all_pairs' for every pair); "
      "block and covariates are additive fixed effects (not limma duplicateCorrelation): block (the pairing unit: "
      "donor, mouse, passage, plate) is always a factor, samples compared within each level (paired design); a "
      "covariate with more than two numbers is ONE straight-line slope (age, RIN), else a factor; so give a pairing "
      "or batch written as numbers (passage 3, 4, 5) as block, not as a covariate (findings flag it). method: leave it "
      "out unless the lab or the sheet names one; then it is 'edger_ql' when a group has 4 or fewer samples, else "
      "'voom'. 'edger_ql' is edgeR's quasi-likelihood F-test (estimateDisp, glmQLFit/glmQLFTest robust; matches "
      "edgeR's tables; log2FC with prior count 0.125, so a group of zeros gives a finite value), 'nb_glm' the DESeq2-"
      "style NB GLM (Wald test, Cook's outliers, independent filtering), 'voom' limma-voom (any design), 'trend' "
      "limma-trend on log-CPM (libraries within 3-fold). Groups with fewer than 3 samples are not tested; a confounded "
      "design (batch = condition) is refused; a QC outlier's influence is checked by leaving it out. Count files of "
      "different genomes (bulkrna.disjoint_gene_sets) are tested per count batch (results <batch>__<b>_vs_<a>; batch "
      "picks one). Stores per contrast bulk/de/<b>_vs_<a>/n_sig|n_up|n_down|n_tested, top genes' log2fc, ci_low, "
      "ci_high, p, fdr, and the table.",
      {"group_field": {"type": "string"},
       "contrasts": {"description": "'B - A', 'B vs A', a list of them, or 'all_pairs'"},
       "covariates": {"type": "array", "items": {"type": "string"}},
       "block": {"type": "string", "description": "pairing/subject field (paired or blocked design)"},
       "method": {"type": "string", "enum": list(DE_METHODS)},
       "reference": {"type": "string", "description": "the reference group (first level)"},
       "fdr": {"type": "number"}, "lfc_shrink": {"type": "boolean"},
       "name": {"type": "string", "description": "result name for a single contrast"},
       "batch": {"type": "string", "description": "only this count batch (when the files are separate genomes)"}},
      ["group_field"])
def bulk_de(ws, group_field, contrasts=None, covariates=None, block=None, method=None, reference=None, fdr=0.05,
            lfc_shrink=False, name=None, batch=None):
    s = _sess(ws)
    return _run(ws, s.de, group_field=group_field, contrasts=contrasts, covariates=covariates, block=block,
                method=method, levels=[reference] if reference else None, conditions=ws.conditions or None,
                excluded=list(ws.excluded), fdr=fdr, lfc_shrink=lfc_shrink, name=name, batch=batch)


@tool("Gene-set analysis of a DE result against a GMT file in the data folder (no collections are bundled: MSigDB, "
      "GO or Reactome GMTs are downloaded by the lab under their licences): method 'gsea' (pre-ranked GSEA on the "
      "moderated t, 1000 gene-set permutations, NES, BH FDR) or 'ora' (hypergeometric over-representation of the "
      "genes at FDR < fdr, optionally only 'up' or 'down', against the genes tested). Matches the GMT to symbols or "
      "IDs, whichever fits; a poor match is a finding. Stores bulk/gsea|ora/<contrast>/<set>/... and running-score "
      "tables for the GSEA plot.",
      {"gmt": {"type": "string"}, "de": {"type": "string", "description": "DE result name (default: the last)"},
       "method": {"type": "string", "enum": ["gsea", "ora"]}, "direction": {"type": "string", "enum": ["up", "down"]},
       "fdr": {"type": "number"}, "min_size": {"type": "integer"}, "max_size": {"type": "integer"}}, ["gmt"])
def bulk_genesets(ws, gmt, de=None, method="gsea", direction=None, fdr=0.05, min_size=15, max_size=500):
    s = _sess(ws)
    ws.data_path(gmt)
    return _run(ws, s.genesets, gmt, de=de, method=method, fdr=fdr, direction=direction, min_size=min_size,
                max_size=max_size, resolve=ws.data_path)


COLUMNS_DOC = ('columns: the output columns in order, each a table column ("log2fc"; case-insensitive), '
               '{"sheet_name": "column"} to rename, or a reshape: "col|first" / |last / |count (items of a list like '
               '"A3;A4"), "col|round:N", |mul:X / |div:X (rescale), |map:a=b;c=d (relabel), {"col": "const:X"} '
               '(the same value in every row).')
COLUMNS_SCHEMA = {"type": "array", "items": {"anyOf": [{"type": "string"}, {"type": "object"}]},
                  "description": 'table columns, or {"output": "column"} objects; "col|first", "col|round:N", '
                                 '{"col": "const:X"}'}
# names a sheet often uses for the DE table's columns
BULK_ALIASES = {"gene": "feature", "gene_id": "feature", "geneid": "feature", "pvalue": "p", "p_value": "p",
                "pval": "p", "padj": "fdr", "adj_p": "fdr", "qvalue": "fdr", "logfc": "log2fc",
                "log2foldchange": "log2fc"}


@tool("Write a bulk RNA-seq table to a CSV: what='de' (one row per gene: feature (the gene ID), symbol, log2fc, se, "
      "ci_low, ci_high, t, p, fdr, ave_expr; give de for a contrast, or de='all' for every tested contrast stacked with "
      "a contrast column, and a count_batch column when the count files were separate batches), 'summary' (one row "
      "per tested contrast and count batch: genes_tested, up, down = genes with FDR <= fdr and |log2FC| > min_lfc; "
      "stored as bulk/de/<key>/summary/...), 'counts', 'filtered_counts', 'logcpm', 'qc', 'gsea', 'ora'. "
      + COLUMNS_DOC,
      {"filename": {"type": "string"}, "what": {"type": "string", "enum": list(TABLES)},
       "de": {"type": "string"}, "columns": COLUMNS_SCHEMA,
       "fdr": {"type": "number", "description": "summary: FDR at most this (default: bulk_de's fdr)"},
       "min_lfc": {"type": "number", "description": "summary: |log2FC| above this (default 0)"}},
      ["filename", "what"])
def bulk_write_table(ws, filename, what, de=None, columns=None, fdr=None, min_lfc=None):
    s = _sess(ws)
    try:
        df = s.table(what, de, fdr=fdr, min_lfc=min_lfc)
    except BulkError as e:
        raise ToolError(str(e)) from None
    return write_df(ws, df, filename, what, columns, aliases=BULK_ALIASES)


def column_spec(columns):
    """The columns argument as tablecols takes it: a list of names / {out: field} dicts (a dict alone, a JSON string
    or a comma-separated string are accepted too)."""
    if isinstance(columns, str):
        t = columns.strip()
        if t[:1] in "{[":
            try:
                columns = json.loads(t)
            except ValueError:
                raise ToolError(f"columns is not valid JSON: {t[:80]}") from None
        else:
            columns = [c.strip() for c in t.split(",") if c.strip()]
    if isinstance(columns, dict):
        return [columns]
    return list(columns or [])


def write_df(ws, df, filename, what, columns=None, aliases=None):
    try:
        df = select_columns(df, list(df.columns), column_spec(columns), aliases=aliases, what=f"the {what} table")
    except ColumnError as e:
        raise ToolError(str(e)) from None
    p = ws.out_path(filename)
    df.to_csv(p, index=False)
    ws.outputs.append(p.name)
    head = df.head(8)
    return {"wrote": p.name, "rows": len(df), "columns": list(df.columns),
            "rows_preview": head.where(head.notna(), None).to_dict("records")}


@tool("The stored DE result of named genes, by symbol, Ensembl ID or alias (HGNC, human; other species by symbol in "
      "any letter case), for every tested contrast (or de): log2fc, ci_low, ci_high, p, fdr, ave_expr, mean_cpm, and "
      "status tested / filtered (removed by the expression filter: CPM above the cut-off in n of the needed samples, "
      "total reads) / not tested / not measured / not found, with the reason. Use it instead of a custom step to "
      "read one gene. filename writes the rows to a CSV (columns as in bulk_write_table). Stores "
      "bulk/de/<result>/<gene>/log2fc|ci_low|ci_high|p|fdr|ave_expr|status and the table bulk/lookup/<name>.",
      {"genes": {"type": "array", "items": {"type": "string"}, "description": "symbols, Ensembl IDs or aliases"},
       "de": {"type": "string", "description": "one DE result (default: every tested contrast)"},
       "filename": {"type": "string"}, "columns": COLUMNS_SCHEMA,
       "name": {"type": "string", "description": "name of the stored lookup table"}}, ["genes"])
def bulk_lookup(ws, genes, de=None, filename=None, columns=None, name=None):
    s = _sess(ws)
    res = _run(ws, s.lookup, genes, de=de, name=name)
    tab = res.pop("_table", None)
    if filename and tab is not None:
        res["written"] = write_df(ws, tab, filename, "lookup", columns, aliases=BULK_ALIASES)
    return res
