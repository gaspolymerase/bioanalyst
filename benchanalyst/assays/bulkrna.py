"""Bulk RNA-seq from count tables: read the counts the alignment/quantification pipeline produced (alignment stays on
the server), check that they are counts, QC the samples, filter, normalize, test differential expression through the
shared core (omics_de.py) and run gene-set analysis against GMT files the user supplies.

Every operation is recorded in `ops`, so `replay(recipe, data_dir, store)` reruns it without the model, and every
number is stored as an artifact (bulk/...).

Readers (recognized by content, omics_detect.py)
------------------------------------------------
featureCounts .txt (comment line and annotation columns Chr/Start/End/Strand/Length are read; samples are the BAM
names), STAR ReadsPerGene.out.tab (strand column chosen by the rule below), Salmon quant.sf (NumReads) and kallisto
abundance.tsv / .h5 (est_counts) summed to genes with a tx2gene table (a GTF, a GFF3 or a two-column file; GENCODE
"ENST|ENSG|...|symbol|" names need none), RSEM *.genes.results (expected_count), nf-core/rnaseq merged gene tables, and
a generic genes x samples matrix. TPM is never used as counts: a TPM table is refused for the counts model.

STAR strand rule: over the gene rows, the share of reads in the larger of column 3 (forward, htseq-count -s yes) and
column 4 (reverse, -s reverse). >= 0.9: stranded, that column; <= 0.6: unstranded, column 2; in between: column 2 and
a finding (bulkrna.strandedness_ambiguous), since neither rule fits.

Statistics
----------
- Filtering: edgeR's filterByExpr (min count 10 at the median library size in at least the smallest group's number of
  samples, at least 15 reads in total).
- Normalization: TMM (edgeR, default) or median-of-ratios (DESeq2).
- DE default: chosen by group size. With 4 or fewer samples in a group, edgeR's quasi-likelihood F-test
  (`edger_ql`: estimateDisp + glmQLFit + glmQLFTest, robust, as edgeR 3.x / legacy; it reproduces edgeR's F, p and
  logFC on the Cosi et al. 2025 tables to 3-4 digits). With few replicates the QL F-test accounts for the
  uncertainty of the dispersion estimates and keeps the FDR, where the NB Wald test is liberal (Lund et al. 2012;
  Chen, Lun & Smyth 2016); before 0.2.3 the default here was the NB Wald GLM (`nb_glm`, still available). Otherwise
  limma-voom. voom's precision weights model the mean-variance relationship of counts and differing
  library sizes, so log-CPM can go through the linear model; with moderated variances it controls the FDR with 3-4
  replicates per group, handles any design (several groups, pairs, covariates such as batch) with the shared linear
  model core, and is fast (Law et al. 2014). Options: limma-trend on log-CPM (prior count 3; fine when library sizes
  differ less than 3-fold) and the negative-binomial GLM (the counts model: DESeq2-style dispersion shrinkage, Wald
  tests, Cook's distances, independent filtering of the adjusted p-values; it reproduces DESeq2's dispersion
  estimates and calls, on pasilla within about 1% of DESeq2 1.52's genes at FDR 0.1). BH FDR; log2 fold changes with
  95% CIs; optional normal-prior LFC shrinkage (omics_de.normal_shrink). A gene with a compared group of zeros gets
  edgeR's prior-count log2FC (prior.count 0.125, predFC) instead of the unbounded MLE (+-15-17), flagged zero_group.
- Count files with different gene sets (two genomes, two annotations: overlap < 50% of the smaller set) are separate
  batches (bulkrna.disjoint_gene_sets): a gene absent from a file is NaN there, not 0, and filter / normalize / DE
  run within each batch (DE results <batch>__<contrast>).
- Gene sets: ORA (hypergeometric) and pre-ranked GSEA (moderated t / Wald statistic) on GMT files (genesets.py).
"""

import gzip
import json
import math
import re
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

from ..artifacts import ArtifactStore, clean_id_part
from ..findings import DATA_QUALITY, Finding
from . import genesets as gs
from . import omics_de as ode
from .omics_detect import ENSEMBL_GENE, featurecounts_sample, sniff_format

QUANT_FORMATS = ("featurecounts", "star", "salmon", "kallisto_tsv", "kallisto_h5", "rsem", "rsem_isoforms", "nfcore",
                 "matrix")
INTEGER_FORMATS = ("featurecounts", "star")          # counts by construction; estimated counts may be fractional
DE_METHODS = ("voom", "trend", "nb_glm", "edger_ql")
# with no method given: edgeR QL (the counts model) when the smallest group has this many samples or fewer, else voom
AUTO_NB_MAX_GROUP = 4
NORM_METHODS = ("tmm", "median_ratio")
STRAND_STRANDED = 0.9
STRAND_UNSTRANDED = 0.6
LOW_LIBRARY = 1_000_000          # reads assigned to genes: below this a library is shallow for DE
LOW_LIBRARY_REL = 0.2            # or below this fraction of the median library
DUPLICATE_R = 0.9995             # Pearson r of log-CPM at or above this: the same library twice
OUTLIER_Z = 3.0                  # robust z of a sample's median correlation to the others (below -3: outlier)
OUTLIER_GAP = 0.02               # ... and at least 0.02 below the typical sample's (tiny spreads make z unstable)
TPM_SUM_TOL = 0.02               # column sums within 2% of 1e6 in every sample: TPM/CPM, not counts
LOO_CHANGE = 0.5                 # removing an outlier changes the significant genes by more than half: it drives them
MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec"
EXCEL_DATE = re.compile(rf"^(\d{{1,2}}-({MONTHS})|({MONTHS})-\d{{1,2}}|\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}}/\d{{1,2}}/\d{{2,4}})"
                        r"(\.\d+)?$", re.I)
EXCEL_ORIGINAL = {"sep": "SEPT/SEPTIN", "mar": "MARCH/MARCHF", "dec": "DEC1", "apr": "APR", "feb": "FEB",
                  "oct": "OCT", "nov": "NOV"}
SEX_GENES = {   # symbol -> Ensembl gene ID (GRCh38 / GRCm39)
    "human": {"XIST": "ENSG00000229807", "RPS4Y1": "ENSG00000129824", "DDX3Y": "ENSG00000067048",
              "KDM5D": "ENSG00000012817", "UTY": "ENSG00000183878", "EIF1AY": "ENSG00000198692"},
    "mouse": {"Xist": "ENSMUSG00000086503", "Ddx3y": "ENSMUSG00000069045", "Kdm5d": "ENSMUSG00000056673",
              "Uty": "ENSMUSG00000068457", "Eif2s3y": "ENSMUSG00000069049"},
}
SEX_SCORE = 2.0                  # log2(XIST CPM + 1) - log2(chrY CPM + 1): > 2 female, < -2 male, else unclear
TABLES = ("de", "counts", "logcpm", "qc", "gsea", "ora", "filtered_counts", "summary")

DATA_QUALITY.update({
    "bulkrna.not_counts": ("tpm", "cpm", "not counts", "not raw counts", "normalized", "normalised", "log",
                           "column sum", "transformed"),
    "bulkrna.not_integer_counts": ("integer", "fraction", "not raw counts", "decimal", "estimated"),
    "bulkrna.sex_mismatch": ("sex", "xist", "chry", "chromosome y", "rps4y1", "mismatch", "swap"),
    "bulkrna.duplicate_samples": ("duplicate", "identical", "same library", "correlation", "copy"),
    "bulkrna.excel_dates": ("excel", "date", "sept", "march", "mangled", "converted"),
    "bulkrna.low_library": ("library", "depth", "reads", "shallow", "low count"),
    "bulkrna.mixed_ids": ("identifier", "ensembl", "symbol", "version", "mixed"),
    "bulkrna.outlier_sample": ("outlier", "correlation", "pca", "differs"),
    "bulkrna.technical_replicates_possible": ("technical", "replicate", "repeat", "run", "lane", "library"),
})


class BulkError(ValueError):
    pass


def _r(v, k=4):
    if v is None:
        return None
    v = float(v)
    return round(v, k) if math.isfinite(v) else None


def _sig(v):
    return None if v is None or not np.isfinite(v) else float(f"{v:.3g}")


def _batched(store):
    from .scrna import batched
    return batched(store)


def _read_text_table(p, **kw):
    opener = gzip.open if str(p).endswith(".gz") else open
    with opener(p, "rt", errors="replace") as fh:
        first = fh.readline()
        while first.startswith("#"):
            first = fh.readline()
    sep = "\t" if "\t" in first else ","
    return pd.read_csv(p, sep=sep, comment=kw.pop("comment", None), **kw)


# ====================================================================== tx2gene
def read_tx2gene(path):
    """{transcript: (gene, symbol)} from a GTF, a GFF3 or a 2-3 column table (transcript, gene[, symbol])."""
    p = Path(path)
    info = sniff_format(p) or {}
    fmt = info.get("format")
    out = {}
    opener = gzip.open if p.name.endswith(".gz") else open
    if fmt == "gtf":
        with opener(p, "rt", errors="replace") as fh:
            for line in fh:
                if line.startswith("#"):
                    continue
                f = line.rstrip("\n").split("\t")
                if len(f) < 9 or 'transcript_id "' not in f[8]:
                    continue
                a = dict(re.findall(r'(\S+) "([^"]*)"', f[8]))
                t, g = a.get("transcript_id"), a.get("gene_id")
                if t and g and t not in out:
                    out[t] = (g, a.get("gene_name") or a.get("gene_symbol") or g)
    elif fmt == "gff3":
        genes, tx = {}, {}
        with opener(p, "rt", errors="replace") as fh:
            for line in fh:
                if line.startswith("#"):
                    continue
                f = line.rstrip("\n").split("\t")
                if len(f) < 9:
                    continue
                a = dict(kv.split("=", 1) for kv in f[8].split(";") if "=" in kv)
                if f[2] in ("gene", "ncRNA_gene", "pseudogene"):
                    gid = a.get("ID", "")
                    genes[gid] = (a.get("gene_id") or gid.split(":", 1)[-1], a.get("Name") or a.get("gene_name"))
                elif "Parent" in a and "ID" in a and f[2] not in ("exon", "CDS", "five_prime_UTR", "three_prime_UTR",
                                                                 "start_codon", "stop_codon"):
                    tx[a["ID"]] = (a.get("transcript_id") or a["ID"].split(":", 1)[-1], a["Parent"].split(",")[0])
        for _tid, (tname, parent) in tx.items():
            gid, sym = genes.get(parent, (parent.split(":", 1)[-1], None))
            out[tname] = (gid, sym or gid)
    else:
        df = _read_text_table(p, header=None, dtype=str)
        if df.shape[1] < 2:
            raise BulkError(f"{p.name}: a tx2gene table has 2 or 3 columns (transcript, gene[, symbol])")
        if str(df.iloc[0, 0]).lower() in ("tx", "txid", "transcript", "transcript_id", "target_id", "tx_id", "txname"):
            df = df.iloc[1:]
        for row in df.itertuples(index=False):
            t, g = str(row[0]), str(row[1])
            out[t] = (g, str(row[2]) if len(row) > 2 and isinstance(row[2], str) else g)
    if not out:
        raise BulkError(f"{p.name}: no transcript-to-gene pairs found")
    return out


def _strip_version(x):
    return re.sub(r"\.\d+$", "", str(x))


def aggregate_transcripts(tx_counts, tx2gene):
    """Sum transcript estimated counts per gene. tx_counts: DataFrame transcripts x samples. GENCODE-style names
    (ENST...|ENSG...|...|symbol|...) carry their gene. Returns (genes x samples, annotation, info)."""
    names = list(tx_counts.index)
    if tx2gene is None and names and all("|" in str(n) for n in names[:50]):
        genes, syms = [], []
        for n in names:
            f = str(n).split("|")
            genes.append(f[1] if len(f) > 1 else f[0])
            syms.append(f[5] if len(f) > 5 and f[5] else (f[1] if len(f) > 1 else f[0]))
        g = pd.Series(genes, index=names)
        sym = dict(zip(genes, syms))
        how = "GENCODE transcript names (gene in the name)"
    elif tx2gene is None:
        raise BulkError("transcript-level estimates (Salmon/kallisto) need a tx2gene table: give tx2gene= a GTF, a "
                        "GFF3 or a two-column file (transcript, gene) for the same annotation")
    else:
        m = {k: v for k, v in tx2gene.items()}
        hit = sum(n in m for n in names)
        if hit < 0.5 * len(names):            # versions differ between the index and the annotation: match without
            mv = {_strip_version(k): v for k, v in tx2gene.items()}
            g = pd.Series([mv.get(_strip_version(n), (None, None))[0] for n in names], index=names)
            sym = {v[0]: v[1] for v in mv.values()}
            how = "tx2gene (matched without version suffixes)"
        else:
            g = pd.Series([m.get(n, (None, None))[0] for n in names], index=names)
            sym = {v[0]: v[1] for v in m.values()}
            how = "tx2gene"
    unmapped = int(g.isna().sum())
    agg = tx_counts[g.notna()].groupby(g[g.notna()].values).sum()
    ann = pd.DataFrame({"symbol": [sym.get(x, x) for x in agg.index]}, index=agg.index)
    return agg, ann, {"transcripts": len(names), "unmapped": unmapped, "genes": len(agg), "how": how}


# ====================================================================== count readers
def _star_columns(df):
    """STAR ReadsPerGene: the column for this library by the strand rule. Returns (counts, info)."""
    genes = df[~df[0].astype(str).str.startswith("N_")]
    s2, s3, s4 = (float(genes[k].sum()) for k in (1, 2, 3))
    frac = max(s3, s4) / (s3 + s4) if (s3 + s4) > 0 else 0.5
    if frac >= STRAND_STRANDED:
        col, kind = (2, "stranded, forward (column 3)") if s3 > s4 else (3, "stranded, reverse (column 4)")
    elif frac <= STRAND_UNSTRANDED:
        col, kind = 1, "unstranded (column 2)"
    else:
        col, kind = 1, "ambiguous: column 2 (unstranded) used"
    stat = {r[0]: [int(r[1]), int(r[2]), int(r[3])] for r in df[df[0].astype(str).str.startswith("N_")].itertuples(
        index=False)}
    return genes.set_index(0)[col].astype(float), {"strand_fraction": round(frac, 4), "column": col + 1, "rule": kind,
                                                    "sums": [s2, s3, s4], "N_rows": stat}


def read_quant_file(path, fmt=None, tx2gene=None):
    """One file -> {"counts": genes x samples, "annot": DataFrame, "format", "quantity", "info": {...}}."""
    p = Path(path)
    info = sniff_format(p) or {}
    fmt = fmt or info.get("format")
    if fmt not in QUANT_FORMATS:
        raise BulkError(f"{p.name} is not a recognized count table ({info.get('why') or 'unknown format'})")
    out = {"format": fmt, "quantity": "counts", "info": {}, "annot": None, "file": p.name}
    if fmt == "featurecounts":
        df = _read_text_table(p, comment="#")
        ann_cols = ["Chr", "Start", "End", "Strand", "Length"]
        df = df.set_index("Geneid")
        samples = [c for c in df.columns if c not in ann_cols]
        C = df[samples].astype(float)
        C.columns = [featurecounts_sample(c) for c in samples]
        ann = pd.DataFrame(index=df.index)
        ann["chr"] = df["Chr"].astype(str).str.split(";").str[0]
        ann["length"] = df["Length"]
        out.update(counts=C, annot=ann)
    elif fmt == "star":
        df = pd.read_csv(p, sep="\t", header=None)
        col, st = _star_columns(df)
        out.update(counts=col.to_frame(info.get("sample") or p.stem), info={"star": st})
    elif fmt in ("salmon", "kallisto_tsv", "kallisto_h5", "rsem_isoforms"):
        sample = info.get("sample") or p.stem
        if fmt == "salmon":
            df = pd.read_csv(p, sep="\t")
            tx = df.set_index("Name")["NumReads"].astype(float)
        elif fmt == "kallisto_tsv":
            df = pd.read_csv(p, sep="\t")
            tx = df.set_index("target_id")["est_counts"].astype(float)
        elif fmt == "kallisto_h5":
            import h5py
            with h5py.File(p, "r") as f:
                ids = [x.decode() if isinstance(x, bytes) else str(x) for x in f["aux/ids"][:]]
                tx = pd.Series(np.asarray(f["est_counts"][:], float), index=ids)
        else:
            df = pd.read_csv(p, sep="\t")
            tx = df.set_index("transcript_id")["expected_count"].astype(float)
            tx2gene = tx2gene or {t: (g, g) for t, g in zip(df["transcript_id"], df["gene_id"])}
        agg, ann, ag = aggregate_transcripts(tx.to_frame(sample), tx2gene)
        out.update(counts=agg, annot=ann, quantity="estimated", info={"aggregation": ag})
    elif fmt == "rsem":
        df = pd.read_csv(p, sep="\t").set_index("gene_id")
        out.update(counts=df[["expected_count"]].astype(float).rename(columns={"expected_count": info.get("sample")
                                                                               or p.stem}),
                   quantity="estimated", annot=pd.DataFrame({"length": df["length"]}, index=df.index))
    elif fmt == "nfcore":
        df = _read_text_table(p)
        idc = df.columns[0]
        df = df.set_index(idc)
        second = df.columns[0]
        ann = pd.DataFrame(index=df.index)
        if str(second).lower() == "gene_name":
            ann["symbol"] = df[second].astype(str)
        C = df.drop(columns=[second]).apply(pd.to_numeric, errors="coerce").fillna(0.0)
        q = info.get("quantity") or "counts"
        out.update(counts=C, annot=ann, quantity={"counts": "estimated", "length_scaled": "estimated"}.get(q, q))
    elif fmt == "matrix":
        df = _read_text_table(p) if p.suffix.lower() not in (".xlsx", ".xls") else pd.read_excel(p)
        df = df.set_index(df.columns[0])
        num = df.apply(pd.to_numeric, errors="coerce")
        samples = [c for c in df.columns if num[c].notna().mean() > 0.95]
        ann = df[[c for c in df.columns if c not in samples]].copy()
        sym_col = next((c for c in ann.columns if str(c).lower() in ("symbol", "gene_name", "gene_symbol", "name",
                                                                     "genename", "gene")), None)
        ann = pd.DataFrame({"symbol": ann[sym_col].astype(str)}, index=df.index) if sym_col else \
            pd.DataFrame(index=df.index)
        out.update(counts=num[samples].fillna(0.0), annot=ann)
    out["counts"].index = out["counts"].index.astype(str)
    return out


# ====================================================================== checks on the numbers and the identifiers
def value_checks(C, fmt, quantity, samples):
    """Findings for values that are not counts: TPM/CPM (columns sum to ~1e6), log-scaled, non-integer."""
    F = []
    X = C.to_numpy(float)
    sums = X.sum(axis=0)
    nz = X[X != 0]
    frac_nonint = float(np.mean(np.abs(nz - np.round(nz)) > 1e-6)) if nz.size else 0.0
    ev = {"column_sums": dict(zip(samples, [_r(s, 1) for s in sums])), "non_integer_fraction": _r(frac_nonint, 4),
          "max": _r(float(np.nanmax(X)) if X.size else None, 3), "format": fmt}
    tpm_like = len(sums) > 0 and bool(np.all(np.abs(sums / 1e6 - 1) < TPM_SUM_TOL))
    log_like = X.size > 0 and float(np.nanmax(X)) <= 50 and (float(np.nanmin(X)) < 0 or frac_nonint > 0.5)
    if quantity == "tpm" or tpm_like:
        F.append(Finding("bulkrna.not_counts", "block",
                         "The values are not counts: every sample's column sums to about 1,000,000, as TPM or CPM do"
                         + (" (the file is a TPM table)" if quantity == "tpm" else "")
                         + ". TPM/CPM lose the library size and the count variance the models need; give the raw "
                         "(or estimated) counts: NumReads from Salmon, est_counts from kallisto, the gene_counts table "
                         "from nf-core, featureCounts or STAR counts.", [], ev | {"kind": "tpm"}))
    elif log_like:
        F.append(Finding("bulkrna.not_counts", "block",
                         "The values look already log-transformed (the largest is "
                         f"{ev['max']}, with negative or mostly fractional values): counts are non-negative integers "
                         "spanning several orders of magnitude. Give the raw counts.", [], ev | {"kind": "log"}))
    elif frac_nonint > 0.05 and fmt not in ("salmon", "kallisto_tsv", "kallisto_h5", "rsem", "rsem_isoforms") \
            and quantity != "estimated":
        F.append(Finding("bulkrna.not_integer_counts", "warn",
                         f"{100 * frac_nonint:.0f}% of the non-zero values are not whole numbers"
                         + (", which featureCounts/STAR counts always are" if fmt in INTEGER_FORMATS else "")
                         + ". Estimated counts (Salmon, RSEM) are fractional and fine; normalized or scaled values are "
                         "not counts. Check what the table holds; the NB GLM rounds them.", [], ev | {"kind": "fraction"}))
    if np.any(X < 0):
        F.append(Finding("bulkrna.not_counts", "block", "The table holds negative values; counts cannot be negative.",
                         [], ev | {"kind": "negative"}))
    return F, ev


def id_type(x):
    x = str(x)
    if ENSEMBL_GENE.match(x) or re.match(r"^ENS[A-Z]*G\d", x):
        return "ensembl_versioned" if re.search(r"\.\d+(_PAR_Y)?$", x) else "ensembl"
    if re.match(r"^(FBgn|WBGene)\d+", x):
        return "model_org"
    if re.match(r"^(NM|NR|XM|XR)_\d+", x):
        return "refseq"
    if re.fullmatch(r"\d+", x):
        return "entrez"
    return "symbol"


def id_checks(ids, symbols=None):
    """Excel-mangled gene names and mixed identifier types."""
    F = []
    names = list(ids) + ([s for s in symbols if isinstance(s, str)] if symbols is not None else [])
    mangled = sorted({n for n in names if EXCEL_DATE.match(str(n).strip())})
    if mangled:
        months = {m.group(0).lower() for n in mangled for m in [re.search(MONTHS, n, re.I)] if m}
        orig = sorted({EXCEL_ORIGINAL.get(mo, mo.upper()) for mo in months})
        F.append(Finding("bulkrna.excel_dates", "warn",
                         f"{len(mangled)} gene name(s) look like dates made by Excel ({', '.join(mangled[:8])}"
                         f"{' ...' if len(mangled) > 8 else ''}): gene symbols such as {', '.join(orig) or 'SEPT2, MARCH1'}"
                         " were converted on opening the table in a spreadsheet. Those genes cannot be matched to "
                         "annotations or gene sets under these names; re-export the table without Excel (or import the "
                         "column as text) or map them back from Ensembl IDs.", [], {"names": mangled[:50],
                                                                                   "n": len(mangled)}))
    types = pd.Series([id_type(i) for i in ids]).value_counts()
    ens = int(types.get("ensembl", 0)) + int(types.get("ensembl_versioned", 0))
    merged = types.copy()
    if ens:
        merged = merged.drop([k for k in ("ensembl", "ensembl_versioned") if k in merged])
        merged["ensembl"] = ens
    n = len(ids)
    if n and merged.max() / n < 0.98 and merged.sort_values(ascending=False).iloc[1] / n > 0.01 \
            if len(merged) > 1 else False:
        F.append(Finding("bulkrna.mixed_ids", "warn",
                         "The gene identifiers are of mixed types (" + ", ".join(f"{k}: {v}" for k, v in
                                                                                merged.items())
                         + "): rows named by Ensembl ID and by symbol (or another system) can be the same gene twice and "
                         "do not match one annotation. Use one identifier type.", [], {"types": merged.to_dict()}))
    if types.get("ensembl", 0) and types.get("ensembl_versioned", 0):
        F.append(Finding("bulkrna.mixed_ids", "warn",
                         f"Some Ensembl IDs carry version suffixes ({int(types['ensembl_versioned'])}) and others do not "
                         f"({int(types['ensembl'])}): tables built from different annotation releases were combined, or "
                         "rows will not match an annotation consistently.", [], {"types": types.to_dict()}))
    stripped = pd.Series([_strip_version(i) for i in ids])
    dups = int(stripped.duplicated().sum())
    if dups and ens:
        F.append(Finding("bulkrna.duplicate_ids", "info",
                         f"{dups} Ensembl ID(s) occur twice once versions are removed (e.g. PAR_Y copies); they are "
                         "kept as separate rows.", [], {"n": dups}))
    return F


def guess_organism(ids, symbols=None):
    ids = [str(i) for i in ids]
    if sum(i.startswith("ENSMUSG") for i in ids) > 0.3 * len(ids):
        return "mouse"
    if sum(re.match(r"^ENSG\d", i) is not None for i in ids) > 0.3 * len(ids):
        return "human"
    names = list(symbols) if symbols is not None else ids
    names = [str(s) for s in names if isinstance(s, str)]
    if "XIST" in names or "RPS4Y1" in names:
        return "human"
    if "Xist" in names or "Ddx3y" in names:
        return "mouse"
    return None


def _norm_sex(v):
    s = str(v or "").strip().lower()
    return "female" if s in ("f", "female", "woman", "fem", "xx") else ("male" if s in ("m", "male", "man", "xy")
                                                                         else None)


def sample_table(sheet, conditions=None):
    """sample -> fields: a sample sheet's rows, then the recorded conditions (they win)."""
    rows = {}
    if sheet is not None:
        for smp, r in sheet.iterrows():
            rows[str(smp)] = {str(k): v for k, v in r.items() if isinstance(v, str) and v.strip()}
    for smp, c in (conditions or {}).items():
        rows.setdefault(str(smp), {}).update({str(k): str(v) for k, v in (c or {}).items()})
    return pd.DataFrame.from_dict(rows, orient="index") if rows else pd.DataFrame()


DISJOINT_OVERLAP = 0.5           # files whose gene sets overlap less than this (overlap coefficient) are batches


def gene_set_batches(gene_sets, min_overlap=DISJOINT_OVERLAP):
    """Group files (index lists) whose gene sets overlap: |A & B| / min(|A|, |B|) >= min_overlap links two files;
    linked files form one batch. One batch for files of one genome; one per genome otherwise."""
    n = len(gene_sets)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i in range(n):
        for j in range(i + 1, n):
            a, b = gene_sets[i], gene_sets[j]
            if a and b and len(a & b) / min(len(a), len(b)) >= min_overlap:
                parent[find(i)] = find(j)
    out = {}
    for i in range(n):
        out.setdefault(find(i), []).append(i)
    return sorted(out.values(), key=lambda g: g[0])


def _differing_parts(stems):
    """The part of each name that differs from the others, cut at separators: [counttable_fnn23, counttable_fnv] ->
    [fnn23, fnv]; None when that leaves an empty or repeated name."""
    if len(stems) < 2:
        return None
    tok = [re.split(r"[_\-.]+", x) for x in stems]
    lo, hi = 0, 0
    while all(len(t) > lo + 1 for t in tok) and len({t[lo] for t in tok}) == 1:
        lo += 1
    while all(len(t) > lo + hi + 1 for t in tok) and len({t[-1 - hi] for t in tok}) == 1:
        hi += 1
    out = [clean_id_part("_".join(t[lo:len(t) - hi])) for t in tok]
    return out if all(out) and len(set(out)) == len(out) and (lo or hi) else None


def _match_sheet(sheet, samples):
    """The sheet indexed by the count table's sample names where its keys name them another way (a BAM path or
    file name: ID_1.fq.gz.bam -> ID_1.fq.gz; another letter case); rows that match nothing keep their key."""
    have = set(samples)
    if not len(sheet) or set(sheet.index) <= have:
        return sheet
    by = {}
    for smp in samples:
        for k in (smp.lower(), featurecounts_sample(smp).lower()):
            by.setdefault(k, set()).add(smp)
    ren = {}
    for k in sheet.index:
        if k in have:
            continue
        hits = by.get(featurecounts_sample(k).lower()) or by.get(str(k).lower()) or set()
        if len(hits) == 1:
            ren[k] = next(iter(hits))
    if not ren or len(set(ren.values())) < len(ren):
        return sheet
    out = sheet.rename(index=ren)
    return out[~out.index.duplicated()]


# ====================================================================== session
class BulkSession:
    def __init__(self, store: ArtifactStore):
        self.store = store
        self.ops: list[dict] = []
        self.counts: pd.DataFrame | None = None     # genes x samples (raw / estimated counts, as read)
        self.annot = pd.DataFrame()
        self.formats: list[str] = []
        self.quantity = "counts"
        self.files: list[str] = []
        self.organism = None
        self.sheet: pd.DataFrame | None = None       # a sample sheet given at load (sample -> fields)
        self.keep = None                             # filterByExpr mask over self.counts' genes
        self.keep_by_batch: dict[str, pd.Series] = {}  # ... per count batch (genes absent from a batch: False)
        self.batches: dict[str, str] = {}            # sample -> count batch, when the files' gene sets differ
        self.filter_info = None
        self.norm = None                             # {"method", "factors", "lib", "eff_lib"}
        self.qc_info = None
        self.de_runs: dict[str, dict] = {}
        self.gs_runs: dict[str, dict] = {}
        self.load_findings: list[Finding] = []
        self.qc_findings: list[Finding] = []
        self.test_findings: list[Finding] = []
        self.blocked = False

    # -------------------------------------------------------------- bookkeeping
    def _record(self, op, **kw):
        self.ops.append({"op": op, **{k: v for k, v in kw.items() if v is not None}})

    def recipe(self):
        return {"ops": self.ops}

    def sample_names(self):
        return [] if self.counts is None else list(self.counts.columns)

    def _need(self):
        if self.counts is None:
            raise BulkError("call bulk_load first")
        return self.counts

    def symbol(self, g):
        if "symbol" in self.annot.columns and g in self.annot.index:
            s = self.annot.at[g, "symbol"]
            if isinstance(s, str) and s and s.lower() != "nan":
                return s
        return str(g)

    # -------------------------------------------------------------- count batches (disjoint gene sets)
    def batch_groups(self):
        """{batch: [samples]} when the count files were separate batches, else {}."""
        out = {}
        for smp, b in self.batches.items():
            out.setdefault(b, []).append(smp)
        return out if len(out) > 1 else {}

    def _batch_names(self, groups, parts, batch_of, samples):
        """({batch index: name}, where the names came from): a sample-sheet value shared within each batch and different
        between them (strain, genome), else the part of the first files' names that differs between batches
        (counttable_fnn23 / counttable_fnv -> fnn23 / fnv), else the whole file name."""
        if self.sheet is not None:
            for col in self.sheet.columns:
                vals = {}
                for smp in samples:
                    if smp in self.sheet.index and isinstance(self.sheet.at[smp, col], str):
                        vals.setdefault(batch_of[smp], set()).add(self.sheet.at[smp, col])
                if len(vals) == len(groups) and all(len(v) == 1 for v in vals.values()):
                    names = {k: clean_id_part(next(iter(v))) for k, v in vals.items()}
                    if len(set(names.values())) == len(groups):
                        return names, f"sample sheet column {col}"
        stems = {k: clean_id_part(Path(parts[g[0]]["file"]).name.split(".")[0]) for k, g in enumerate(groups)}
        short = _differing_parts(list(stems.values()))
        if short:
            return dict(zip(stems, short)), "the differing part of the file names"
        return ({k: v if list(stems.values()).count(v) == 1 else f"{v}_{k + 1}" for k, v in stems.items()},
                "the file names")

    def _rename_batches(self, names, groups, parts, batch_names):
        """Apply batch_names {file name, file stem or automatic name: name} to the automatic names."""
        want = {str(k).strip().lower(): str(v).strip() for k, v in (batch_names or {}).items() if str(v).strip()}
        if not want:
            return names
        out, used = dict(names), set()
        for k, g in enumerate(groups):
            keys = {names[k].lower()}
            for i in g:
                f = Path(parts[i]["file"]).name
                keys |= {f.lower(), f.split(".")[0].lower(), clean_id_part(f.split(".")[0]).lower()}
            hit = [x for x in want if x in keys or clean_id_part(x).lower() in keys]
            if hit:
                out[k] = clean_id_part(want[hit[0]])
                used.update(hit)
        bad = sorted(set(want) - used)
        if bad:
            raise BulkError(f"batch_names keys {bad} name no count batch; batches: "
                            + "; ".join(f"{names[k]} ({', '.join(parts[i]['file'] for i in g)})"
                                        for k, g in enumerate(groups)))
        if len(set(out.values())) < len(out):
            raise BulkError(f"batch_names give two batches the same name: {out}")
        return out

    def _disjoint_finding(self, groups, parts, names):
        sets = [set().union(*[set(parts[i]["counts"].index) for i in g]) for g in groups]
        shared = len(set.intersection(*sets))
        desc = "; ".join(f"{names[k]}: {', '.join(parts[i]['file'] for i in g)} ({len(sets[k])} genes)"
                         for k, g in enumerate(groups))
        return Finding("bulkrna.disjoint_gene_sets", "warn",
                       f"The count files measure largely different genes ({desc}; {shared} gene IDs in common): "
                       "they come from different genomes or annotations. They were kept as separate batches "
                       "(count_batch): a gene missing from a file is not measured there (not a zero), and filtering, "
                       "normalization and DE run within each batch. Comparing samples across batches is not "
                       "meaningful.", [], {"batches": {names[k]: [parts[i]["file"] for i in g]
                                                       for k, g in enumerate(groups)},
                                           "genes": {names[k]: len(sets[k]) for k in range(len(groups))},
                                           "shared_genes": shared})

    def _add_test_finding(self, f):
        self.test_findings = [x for x in self.test_findings if not (x.code == f.code and x.samples == f.samples)] + [f]

    # -------------------------------------------------------------- load
    def load(self, files, resolve, tx2gene=None, sample_map=None, organism=None, sample_sheet=None, batch_names=None,
             count_batches=None, batch_names_from=None, replicate_of=None, technical=None):
        """Read count files (one table with all samples, or one file per sample) into one genes x samples table.
        batch_names: {file, file stem or automatic batch name: name} for count batches (files of different genomes);
        replicate_of: a sheet column (or {run: sample}) naming each run's biological sample: technical runs/libraries
        are summed per biological sample (omics_reps.py); count_batches / batch_names_from / technical are what the
        recipe recorded (for the methods text; ignored on replay)."""
        self._record("load", files=list(files), tx2gene=tx2gene, sample_map=sample_map, organism=organism,
                     sample_sheet=sample_sheet, batch_names=dict(batch_names) if batch_names else None,
                     replicate_of=replicate_of or None)
        t2g = read_tx2gene(resolve(tx2gene)) if tx2gene else None
        parts, F, strand = [], [], {}
        for name in files:
            p = resolve(name)
            r = read_quant_file(p, tx2gene=t2g)
            parts.append(r)
            if r["info"].get("star"):
                st = r["info"]["star"]
                for smp in r["counts"].columns:
                    strand[smp] = st
            ag = r["info"].get("aggregation")
            if ag and ag["unmapped"] > 0.05 * ag["transcripts"]:
                F.append(Finding("bulkrna.tx2gene_unmatched", "warn",
                                 f"{ag['unmapped']} of {ag['transcripts']} transcripts in {r['file']} have no gene in the "
                                 "tx2gene table and were left out: the annotation does not match the index the "
                                 "quantification used.", [], {"file": r["file"], **ag}))
        fmts = sorted({r["format"] for r in parts})
        if len(fmts) > 1:
            raise BulkError(f"the files are of different kinds ({fmts}); load one kind at a time")
        groups = gene_set_batches([set(r["counts"].index) for r in parts])
        # files of one batch share a gene set: a gene missing from one of them has no reads there (0); between
        # batches (different genomes or annotations) a missing gene was not measured and stays NaN
        blocks = [pd.concat([parts[i]["counts"] for i in g], axis=1, join="outer").fillna(0.0) for g in groups]
        C = pd.concat(blocks, axis=1, join="outer") if len(blocks) > 1 else blocks[0]
        if C.columns.duplicated().any():
            dup = sorted(set(C.columns[C.columns.duplicated()]))
            raise BulkError(f"sample name(s) {dup} occur in more than one file; give sample_map")
        batch_of = {}
        for k, blk in enumerate(blocks):
            for c in blk.columns:
                batch_of[c] = k
        if sample_map:
            C = C.rename(columns={k: str(v) for k, v in sample_map.items()})
            batch_of = {str(sample_map.get(k, k)): v for k, v in batch_of.items()}
        C.columns = [str(c) for c in C.columns]
        batch_of = {str(k): v for k, v in batch_of.items()}
        ann = pd.DataFrame(index=C.index)
        for r in parts:
            if r["annot"] is not None and len(r["annot"].columns):
                for col in r["annot"].columns:
                    if col not in ann.columns:
                        ann[col] = r["annot"][col].reindex(C.index)
        self.counts, self.annot, self.formats, self.files = C, ann, fmts, [r["file"] for r in parts]
        self.quantity = parts[0]["quantity"] if parts else "counts"
        if parts[0]["format"] == "nfcore" and parts[0]["quantity"] == "tpm":
            self.quantity = "tpm"
        syms = list(ann["symbol"]) if "symbol" in ann.columns else None
        self.organism = (organism or guess_organism(C.index, syms) or "").lower() or None
        if sample_sheet:
            sh = _read_text_table(resolve(sample_sheet), dtype=str)
            key = next((c for c in sh.columns if str(c).lower() in ("sample", "sample_id", "sample_name", "name", "id",
                                                                  "library", "run")), sh.columns[0])
            self.sheet = sh.set_index(key)
            self.sheet.index = self.sheet.index.astype(str)
            self.sheet = _match_sheet(self.sheet, list(C.columns))
        tech = None
        if replicate_of:                         # technical runs/libraries summed per biological sample
            C, batch_of, tech = self._collapse_technical(C, batch_of, replicate_of)
            self.counts = C
        self.batches = {}
        if len(groups) > 1:
            names, src = self._batch_names(groups, parts, batch_of, list(C.columns))
            if batch_names:
                names, src = self._rename_batches(names, groups, parts, batch_names), "batch_names"
            self.batches = {smp: names[batch_of[smp]] for smp in C.columns}
            self.ops[-1]["count_batches"] = {names[k]: [parts[i]["file"] for i in g] for k, g in enumerate(groups)}
            self.ops[-1]["batch_names_from"] = src
            F.append(self._disjoint_finding(groups, parts, names))
        if not replicate_of:
            from .omics_reps import hint_message, technical_hint
            hint = technical_hint(list(C.columns), self.sheet)
            if hint:
                F.append(Finding("bulkrna.technical_replicates_possible", "warn", hint_message(hint, "bulk_load"),
                                 sorted({x for g in hint["groups"].values() for x in g})[:40], hint))
        vf, ev = value_checks(C.fillna(0.0), fmts[0], self.quantity, list(C.columns))
        F += vf
        self.blocked = any(f.code == "bulkrna.not_counts" for f in vf)
        F += id_checks(list(C.index), syms)
        if strand:
            amb = sorted(s for s, st in strand.items() if st["rule"].startswith("ambiguous"))
            rules = {st["rule"] for st in strand.values()}
            if amb:
                F.append(Finding("bulkrna.strandedness_ambiguous", "warn",
                                 f"STAR's strand columns do not say clearly whether {', '.join(amb)} were sequenced "
                                 f"stranded: the larger strand column holds {', '.join(str(strand[s]['strand_fraction']) for s in amb)} "
                                 f"of the reads (stranded >= {STRAND_STRANDED}, unstranded <= {STRAND_UNSTRANDED}). "
                                 "Column 2 (unstranded) was used; the library prep sheet says which is right.",
                                 amb, {s: strand[s] for s in amb}))
            if len(rules) > 1:
                F.append(Finding("bulkrna.strandedness_differs", "warn",
                                 "STAR libraries differ in strandedness (" + "; ".join(
                                     f"{s}: {st['rule']}" for s, st in strand.items()) + "): samples prepared with "
                                 "different kits are not directly comparable.", sorted(strand), {"rules": sorted(rules)}))
        self.load_findings = F
        lib = C.sum(axis=0)
        det = (C > 0).sum(axis=0)
        prov = {"tool": "bulk_load", "files": self.files, "format": fmts[0]}
        with _batched(self.store):
            self.store.number("bulk/load/n_genes", len(C), "", "genes (rows) in the count table", prov)
            self.store.number("bulk/load/n_samples", C.shape[1], "", "samples", prov)
            for s in C.columns:
                self.store.number(f"bulk/{clean_id_part(s)}/library_size", float(lib[s]), "reads",
                                  f"reads assigned to genes in {s}", prov)
                self.store.number(f"bulk/{clean_id_part(s)}/detected_genes", float(det[s]), "",
                                  f"genes with at least one read in {s}", prov)
            self.store.text("bulk/load/format", fmts[0], "count table format", prov)
            for b, fs in (self.ops[-1].get("count_batches") or {}).items() if self.batches else ():
                bp = {**prov, "batch_names_from": self.ops[-1].get("batch_names_from")}
                self.store.text(f"bulk/batch/{clean_id_part(b)}/files", ", ".join(fs),
                                f"count files of count batch {b} (named from {bp['batch_names_from']})", bp)
                self.store.number(f"bulk/batch/{clean_id_part(b)}/n_samples",
                                  sum(1 for v in self.batches.values() if v == b), "",
                                  f"samples in count batch {b}", bp)
        res = {"format": fmts[0], "quantity": self.quantity, "files": self.files, "genes": len(C),
               "samples": list(C.columns), "organism": self.organism,
               "library_size": {s: int(round(lib[s])) for s in C.columns},
               "detected_genes": {s: int(det[s]) for s in C.columns}, "values": ev,
               "annotation_columns": list(ann.columns),
               "ids": {"library_size": "bulk/<sample>/library_size", "detected": "bulk/<sample>/detected_genes"},
               "findings": [f.to_dict() for f in F]}
        if self.batches:
            res["count_batches"] = {b: smp for b, smp in self.batch_groups().items()}
            res["count_batch_files"] = self.ops[-1].get("count_batches")
            res["batch_names_from"] = self.ops[-1].get("batch_names_from")
            res["instruction"] = ("The count files measure different gene sets (separate genomes or annotations): "
                                  "they are separate batches (field count_batch). Filtering, normalization and bulk_de "
                                  "run within each batch; never compare samples across batches.")
        if strand:
            res["star_strand"] = {s: {"rule": st["rule"], "strand_fraction": st["strand_fraction"]}
                                  for s, st in strand.items()}
        if tech:
            res["technical_replicates"] = tech
            with _batched(self.store):
                self.store.number("bulk/load/n_runs", tech["runs"], "", "runs/libraries before technical replicates "
                                  "were summed", prov)
                for b, runs in tech["groups"].items():
                    self.store.number(f"bulk/{clean_id_part(b)}/n_runs", len(runs), "",
                                      f"technical runs/libraries summed into {b}", prov)
        if self.sheet is not None:
            res["sample_sheet"] = {"columns": list(self.sheet.columns), "samples": list(self.sheet.index)[:50],
                                   "not_in_counts": sorted(set(self.sheet.index) - set(C.columns))[:20]}
        if self.blocked:
            res["instruction"] = ("These values are not counts: no differential expression will be run on them. "
                                  "Ask for the raw count table.")
        return res

    def _collapse_technical(self, C, batch_of, replicate_of):
        """Sum the counts of technical runs per biological sample (DESeq2 collapseReplicates / edgeR sumTechReps);
        the sheet keeps the fields the runs of each sample agree on."""
        from .omics_reps import ReplicateError, collapse_sheet, groups_of, replicate_map
        try:
            m = replicate_map(list(C.columns), self.sheet, replicate_of)
        except ReplicateError as e:
            raise BulkError(str(e)) from None
        grp = groups_of(m)
        for b, runs in grp.items():
            if len({batch_of.get(r) for r in runs}) > 1:
                raise BulkError(f"the runs of {b} ({', '.join(runs)}) are in different count batches (gene sets); "
                                "technical runs of one sample come from one genome")
        out = pd.DataFrame({b: C[runs].sum(axis=1, min_count=1) for b, runs in grp.items()}, index=C.index)
        col = replicate_of if isinstance(replicate_of, str) else None
        left_out = []
        if self.sheet is not None:
            hit = next((c for c in self.sheet.columns if str(c).strip().lower() == str(col or "").strip().lower()),
                       None)
            self.sheet, left_out = collapse_sheet(self.sheet, m, hit)
        tech = {"runs": len(m), "samples": len(grp), "combined": "counts summed per biological sample",
                "from": f"sample sheet column {col}" if col else "replicate_of mapping",
                "groups": {b: r for b, r in grp.items()}, "run_level_columns_left_out": left_out}
        self.ops[-1]["technical"] = {"runs": len(m), "samples": len(grp), "from": tech["from"],
                                     "max_runs": max(len(r) for r in grp.values())}
        return out, {b: batch_of.get(runs[0]) for b, runs in grp.items()}, tech

    # -------------------------------------------------------------- QC
    def _expressed(self, C):
        cpm = C / C.sum(axis=0) * 1e6
        return (cpm >= 1).sum(axis=1) >= min(2, C.shape[1])

    def _qc_core(self, C):
        """Per-sample QC statistics of one gene set (all samples, or one count batch)."""
        lib = C.sum(axis=0)
        expr = self._expressed(C)
        Ce = C[expr]
        lc = ode.log_cpm(Ce.to_numpy(float), lib.to_numpy(float))
        samples = list(C.columns)
        n = len(samples)
        R = np.corrcoef(lc.T) if n > 1 else np.ones((1, 1))
        med = np.array([np.median(np.delete(R[i], i)) if n > 1 else 1.0 for i in range(n)])
        mad = stats.median_abs_deviation(med, scale="normal") if n > 2 else 0.0
        z = (med - np.median(med)) / mad if mad > 0 else np.zeros(n)
        gap = np.median(med) - med     # how much lower than the typical sample's median correlation
        outliers = [samples[i] for i in range(n) if n >= 4 and z[i] < -OUTLIER_Z and gap[i] >= OUTLIER_GAP]
        # PCA on the 500 most variable genes
        v = lc.var(axis=1)
        top = np.argsort(v)[::-1][:min(500, len(v))]
        Xp = lc[top].T - lc[top].T.mean(axis=0)
        U, S, Vt = np.linalg.svd(Xp, full_matrices=False) if n > 1 else (np.zeros((1, 1)), np.zeros(1), None)
        pcs = U * S
        var_pct = 100 * S ** 2 / max(float((S ** 2).sum()), 1e-12)
        dist = np.sqrt((pcs[:, :min(3, len(S))] ** 2).sum(axis=1))
        dmad = stats.median_abs_deviation(dist, scale="normal") if n > 2 else 0
        dz = (dist - np.median(dist)) / dmad if dmad > 0 else np.zeros(n)
        for i in range(n):
            if n >= 5 and dz[i] > 4 and dist[i] > 2 * np.median(dist) and samples[i] not in outliers \
                    and gap[i] >= OUTLIER_GAP / 2:
                outliers.append(samples[i])
        dups = []
        for i in range(n):
            for j in range(i + 1, n):
                same = bool(np.array_equal(C.iloc[:, i].to_numpy(), C.iloc[:, j].to_numpy()))
                if same or R[i, j] >= DUPLICATE_R:
                    dups.append((samples[i], samples[j], float(R[i, j]), same))
        return {"samples": samples, "R": R, "med": med, "z": z, "gap": gap, "outliers": outliers, "pcs": pcs,
                "var_pct": var_pct, "dz": dz, "dups": dups, "n_expressed": int(expr.sum())}

    def qc(self, conditions=None, excluded=()):
        """Library sizes, detected genes, PCA of log-CPM (top 500 variable genes), sample correlations, outliers,
        duplicates, low libraries and the sex check."""
        C = self._need()
        self._record("qc", conditions=conditions, excluded=list(excluded or ()))
        info_tab = self._sample_info(conditions)
        F = []
        bg = self.batch_groups()
        parts = [self._qc_core(C[smp].dropna(axis=0, how="any")) for smp in bg.values()] if bg else [self._qc_core(C)]
        samples = [x for q in parts for x in q["samples"]]
        C = C[samples]
        n = len(samples)
        lib, det = C.sum(axis=0), (C > 0).sum(axis=0)
        med = np.concatenate([q["med"] for q in parts])
        z = np.concatenate([q["z"] for q in parts])
        gap = np.concatenate([q["gap"] for q in parts])
        dz = np.concatenate([q["dz"] for q in parts])
        outliers = [x for q in parts for x in q["outliers"]]
        dups = [d for q in parts for d in q["dups"]]
        var_pct = parts[0]["var_pct"]
        pcs = np.vstack([np.pad(q["pcs"][:, :3], ((0, 0), (0, max(0, 3 - q["pcs"][:, :3].shape[1]))),
                                constant_values=np.nan) for q in parts])
        corr = pd.DataFrame(np.nan, index=samples, columns=samples)
        for q in parts:
            corr.loc[q["samples"], q["samples"]] = q["R"]
        expr_n = int(sum(q["n_expressed"] for q in parts))
        pca = pd.DataFrame({"sample": samples})
        for k in range(min(3, pcs.shape[1])):
            pca[f"PC{k + 1}"] = pcs[:, k]
        if bg:
            pca["count_batch"] = [self.batches[x] for x in samples]
        for a, b, r, same in dups:
            F.append(Finding("bulkrna.duplicate_samples", "block" if same else "warn",
                             f"{a} and {b} are {'identical (the same counts in every gene)' if same else f'almost identical (log-CPM correlation r = {r:.5f})'}"
                             ": the same library (or file) counted twice, not two biological replicates. Keep one "
                             "(and find out which sample the other was) before testing.", [a, b],
                             {"r": _r(r, 6), "identical": same}))
        lows = [s for s in samples if lib[s] < LOW_LIBRARY or lib[s] < LOW_LIBRARY_REL * float(np.median(lib))]
        for s in lows:
            F.append(Finding("bulkrna.low_library", "warn",
                             f"{s} has {int(lib[s]):,} reads assigned to genes (median {int(np.median(lib)):,}): "
                             f"{'below 1 million, shallow for DE' if lib[s] < LOW_LIBRARY else 'under a fifth of the median'}"
                             "; its low-count genes are noisy and it weighs less in voom/NB models. Check the run's "
                             "alignment and assignment rates.", [s], {"library_size": int(lib[s]),
                                                                       "median": int(np.median(lib))}))
        for s in outliers:
            i = samples.index(s)
            F.append(Finding("bulkrna.outlier_sample", "warn",
                             f"{s} differs from the other samples: median correlation {med[i]:.3f} to them (robust z "
                             f"{z[i]:.1f}) and/or far from the rest on the PCA (z {dz[i]:.1f}). Check its QC (degradation, "
                             "contamination, a swap); the DE step reports whether it drives the result.", [s],
                             {"median_correlation": _r(med[i], 4), "z": _r(z[i], 2), "pca_z": _r(dz[i], 2)}))
        sex = self._sex_check(C, info_tab)
        F += sex["findings"]
        self.qc_findings = F
        self.qc_info = {"outliers": outliers, "duplicates": [(a, b) for a, b, _, _ in dups], "pc_pct": var_pct[:3].tolist(),
                        "median_corr": dict(zip(samples, med.tolist())), "sex": sex.get("calls", {})}
        tab = pd.DataFrame({"sample": samples, "library_size": lib.to_numpy(), "detected_genes": det.to_numpy(),
                            "median_correlation": med, "correlation_z": z, "pca_distance_z": dz,
                            "outlier": [s in outliers for s in samples]})
        if sex.get("calls"):
            tab["sex_inferred"] = [sex["calls"].get(s, {}).get("inferred") for s in samples]
            tab["sex_sheet"] = [sex["calls"].get(s, {}).get("sheet") for s in samples]
            tab["xist_cpm"] = [sex["calls"].get(s, {}).get("xist_cpm") for s in samples]
            tab["chry_cpm"] = [sex["calls"].get(s, {}).get("chry_cpm") for s in samples]
        prov = {"tool": "bulk_qc"}
        with _batched(self.store):
            for k in range(min(3, len(var_pct))):
                self.store.number(f"bulk/qc/pc{k + 1}_pct", float(var_pct[k]), "%", f"variance explained by PC{k + 1}",
                                  prov)
            for i, s in enumerate(samples):
                self.store.number(f"bulk/{clean_id_part(s)}/median_correlation", float(med[i]), "",
                                  f"median correlation of {s} to the other samples (log-CPM)", prov)
            self.store.number("bulk/qc/n_expressed_genes", expr_n, "", "genes with CPM >= 1 in >= 2 samples"
                              + (" (summed over the count batches)" if bg else ""), prov)
            self.store.number("bulk/qc/n_outliers", len(outliers), "", "outlier samples", prov)
            self.store.table("bulk/qc/pca", pca, "PCA of log-CPM (top 500 variable genes)", prov)
            self.store.table("bulk/qc/correlation", corr.rename_axis("sample").reset_index(),
                             "sample-sample Pearson correlation of log-CPM", prov)
            self.store.table("bulk/qc/samples", tab, "per-sample QC", prov)
        return {"samples": [{"sample": s, "library_size": int(lib[s]), "detected_genes": int(det[s]),
                             "median_correlation": _r(med[i], 4), "outlier": s in outliers,
                             **({"sex": sex["calls"].get(s)} if sex.get("calls") else {})}
                            for i, s in enumerate(samples)][:60],
                "pca_variance_pct": [_r(x, 2) for x in var_pct[:3]],
                "pca": [{"sample": s, "PC1": _r(pcs[i, 0], 2), "PC2": _r(pcs[i, 1], 2) if pcs.shape[1] > 1 else None}
                        for i, s in enumerate(samples)][:60],
                "outliers": outliers, "duplicates": [{"a": a, "b": b, "r": _r(r, 6)} for a, b, r, _ in dups],
                "sex_check": sex.get("summary"),
                "ids": {"pca": "bulk/qc/pca", "pc_pct": "bulk/qc/pc1_pct|pc2_pct", "correlation": "bulk/qc/correlation",
                        "median_correlation": "bulk/<sample>/median_correlation"},
                "findings": [f.to_dict() for f in F]}

    def _sample_info(self, conditions=None):
        return sample_table(self.sheet, conditions)

    def _sex_check(self, C, info):
        org = self.organism
        if org not in SEX_GENES:
            return {"summary": "not checked (organism not human or mouse)", "findings": []}
        sexcol = next((c for c in info.columns if str(c).lower() in ("sex", "gender")), None) if len(info) else None
        if sexcol is None:
            return {"summary": "not checked (the sheet gives no sex)", "findings": []}
        genes = SEX_GENES[org]
        xist_name = "XIST" if org == "human" else "Xist"
        sym = self.annot["symbol"] if "symbol" in self.annot.columns else pd.Series(dtype=str)

        def rows_of(name):
            ens = genes[name]
            hit = [g for g in C.index if g == name or _strip_version(g) == ens
                   or (len(sym) and isinstance(sym.get(g), str) and sym.get(g) == name)]
            return hit
        xr = rows_of(xist_name)
        yr = [g for nm in genes if nm != xist_name for g in rows_of(nm)]
        if not xr and not yr:
            return {"summary": "not checked (XIST and chrY genes are not in the table)",
                    "findings": [Finding("bulkrna.sex_genes_missing", "info",
                                         "The sex check could not run: XIST and the chrY genes are not in the table.",
                                         [], {})]}
        lib = C.sum(axis=0)
        xc = (C.loc[xr].sum(axis=0) / lib * 1e6) if xr else pd.Series(0.0, index=C.columns)
        yc = (C.loc[yr].sum(axis=0) / lib * 1e6) if yr else pd.Series(0.0, index=C.columns)
        calls, bad = {}, []
        for s in C.columns:
            score = math.log2(xc[s] + 1) - math.log2(yc[s] + 1)
            inferred = "female" if score > SEX_SCORE else ("male" if score < -SEX_SCORE else "unclear")
            sheet = _norm_sex(info.at[s, sexcol]) if s in info.index else None
            calls[s] = {"inferred": inferred, "sheet": sheet, "xist_cpm": _r(xc[s], 2), "chry_cpm": _r(yc[s], 2),
                        "score": _r(score, 2)}
            if sheet and inferred != "unclear" and inferred != sheet:
                bad.append(s)
        F = []
        if bad:
            F.append(Finding("bulkrna.sex_mismatch", "warn",
                             "The expression of XIST and chrY genes (" + ", ".join(nm for nm in genes) + ") contradicts "
                             "the sex the sheet gives for " + ", ".join(f"{s} (sheet {calls[s]['sheet']}, expression "
                                                                        f"{calls[s]['inferred']})" for s in bad)
                             + ": a sample swap or a mislabelled sheet. Resolve it before testing; a swapped sample "
                             "is in the wrong group.", bad, {s: calls[s] for s in bad}))
        unclear = [s for s, c in calls.items() if c["inferred"] == "unclear" and c["sheet"]]
        return {"summary": {"genes_found": {"xist": xr, "chrY": yr}, "mismatch": bad, "unclear": unclear},
                "calls": calls, "findings": F}

    # -------------------------------------------------------------- filter / normalize
    def filter(self, group_field=None, conditions=None, min_count=10, min_total_count=15, excluded=()):
        C = self._need()
        self._record("filter", group_field=group_field, conditions=conditions if group_field else None,
                     min_count=min_count, min_total_count=min_total_count, excluded=list(excluded or ()))
        use = [s for s in C.columns if s not in set(excluded or ())]
        group = None
        if group_field:
            info = self._sample_info(conditions)
            if group_field not in info.columns:
                raise BulkError(f"no field {group_field!r} in the sample information; fields: {list(info.columns)}")
            use = [s for s in use if s in info.index and isinstance(info.at[s, group_field], str)]
            group = [info.at[s, group_field] for s in use]
        bg = self.batch_groups()
        self.keep_by_batch = {}
        per_batch = {}
        if bg:                                   # each count batch filtered on its own samples and genes
            keep = np.zeros(len(C), bool)
            gpos = dict(zip(use, group)) if group is not None else None
            for b, smp in bg.items():
                ub = [x for x in use if x in set(smp)]
                if not ub:
                    continue
                present = C[ub].notna().all(axis=1).to_numpy()
                kb, fib = ode.filter_by_expr(C.loc[present, ub].to_numpy(float),
                                             group=[gpos[x] for x in ub] if gpos else None, min_count=min_count,
                                             min_total_count=min_total_count)
                mask = np.zeros(len(C), bool)
                mask[np.where(present)[0][kb]] = True
                self.keep_by_batch[b] = pd.Series(mask, index=C.index)
                keep |= mask
                per_batch[b] = fib
            fi = next(iter(per_batch.values()))
        else:
            keep, fi = ode.filter_by_expr(C[use].to_numpy(float), group=group, min_count=min_count,
                                          min_total_count=min_total_count)
        self.keep = pd.Series(keep, index=C.index)
        self.filter_info = {**fi, "group_field": group_field, "samples": use}
        prov = {"tool": "bulk_filter", "rule": "filterByExpr"}
        with _batched(self.store):
            self.store.number("bulk/filter/n_kept", int(keep.sum()), "", "genes kept by filterByExpr", prov)
            self.store.number("bulk/filter/n_genes", len(keep), "", "genes before filtering", prov)
            self.store.number("bulk/filter/cpm_cutoff", fi["cpm_cutoff"], "CPM", "CPM cut-off", prov)
            for b, fib in per_batch.items():
                self.store.number(f"bulk/filter/{clean_id_part(b)}/n_kept", fib["kept"], "",
                                  f"genes kept by filterByExpr in count batch {b}", prov)
                self.store.number(f"bulk/filter/{clean_id_part(b)}/n_genes", fib["of"], "",
                                  f"genes measured in count batch {b}", prov)
        res = {"kept": int(keep.sum()), "of": len(keep), "cpm_cutoff": _r(fi["cpm_cutoff"], 3),
               "min_samples": _r(fi["min_samples"], 2), "rule": f"CPM >= {fi['cpm_cutoff']:.3g} (= {min_count} reads at "
               f"the median library size) in >= {fi['min_samples']:g} samples and >= {min_total_count} reads in total "
               "(edgeR filterByExpr)", "ids": {"kept": "bulk/filter/n_kept"}}
        if per_batch:
            res["by_count_batch"] = {b: {"kept": f["kept"], "of": f["of"], "cpm_cutoff": _r(f["cpm_cutoff"], 3),
                                         "min_samples": _r(f["min_samples"], 2)} for b, f in per_batch.items()}
            res["ids"]["kept_by_batch"] = "bulk/filter/<batch>/n_kept"
        return res

    def _kept_genes(self, batch, samples, unfiltered="all"):
        """Genes to model for these samples: kept by the filter (in this count batch) and measured in all of them;
        without a filter all genes ('all') or those with CPM >= 1 in >= 2 samples ('expressed')."""
        C = self.counts
        if batch is not None and batch in self.keep_by_batch:
            kp = self.keep_by_batch[batch]
        elif self.keep is not None:
            kp = self.keep
        elif unfiltered == "expressed":
            kp = self._expressed(C[samples])
        else:
            kp = pd.Series(True, index=C.index)
        present = C[samples].notna().all(axis=1)
        return C.index[(kp & present).to_numpy()]

    def normalize(self, method="tmm", excluded=()):
        C = self._need()
        if method not in NORM_METHODS:
            raise BulkError(f"method is one of {NORM_METHODS}")
        self._record("normalize", method=method, excluded=list(excluded or ()))
        use = [s for s in C.columns if s not in set(excluded or ())]
        bg = self.batch_groups()
        chunks = []                                  # (samples, genes) normalized together: each count batch
        for b, smp in (bg.items() if bg else [(None, use)]):
            ub = [x for x in use if x in set(smp)]
            if not ub:
                continue
            kp = self._kept_genes(b, ub)
            chunks.append((ub, kp))
        f_all, lib_all, eff_all, blocks = {}, {}, {}, []
        for ub, kp in chunks:
            X = C.loc[kp, ub].to_numpy(float)
            lib = X.sum(axis=0)
            if method == "tmm":
                f = ode.tmm_factors(X)
                eff = lib * f
            else:
                sf = ode.size_factors(np.round(X))
                f = sf * np.exp(np.mean(np.log(lib))) / lib
                eff = sf * np.exp(np.mean(np.log(lib)))
            f_all.update(zip(ub, f))
            lib_all.update(zip(ub, lib))
            eff_all.update(zip(ub, eff))
            blocks.append(pd.DataFrame(ode.log_cpm(X, eff), index=kp, columns=ub))
        use = [x for ub, _ in chunks for x in ub]
        f = np.array([f_all[x] for x in use])
        self.norm = {"method": method, "samples": use, "factors": f_all, "lib": lib_all, "eff_lib": eff_all}
        expr = pd.concat(blocks, axis=1) if len(blocks) > 1 else blocks[0]
        Ck = expr
        expr.insert(0, "symbol", [self.symbol(g) for g in expr.index])
        prov = {"tool": "bulk_normalize", "method": method}
        with _batched(self.store):
            for s, v in zip(use, f):
                self.store.number(f"bulk/norm/{clean_id_part(s)}/factor", float(v), "",
                                  f"{'TMM normalization factor' if method == 'tmm' else 'size factor / library size'} of {s}",
                                  prov)
            self.store.table("bulk/expr/logcpm", expr.rename_axis("gene").reset_index(),
                             "log2 CPM (normalized; prior count 0.5) of the filtered genes", prov)
        return {"method": {"tmm": "TMM (edgeR, trimmed mean of M values)",
                           "median_ratio": "median of ratios (DESeq2 size factors)"}[method],
                "factors": {s: _r(v, 4) for s, v in zip(use, f)}, "genes": len(Ck),
                "ids": {"factor": "bulk/norm/<sample>/factor", "logcpm": "bulk/expr/logcpm"}}

    # -------------------------------------------------------------- DE
    def de(self, group_field, contrasts=None, covariates=None, block=None, method=None, levels=None,
           conditions=None, excluded=(), fdr=0.05, lfc_shrink=False, n_top=20, name=None, batch=None,
           count_batches=None):
        """method None: edger_ql when the smallest group has AUTO_NB_MAX_GROUP samples or fewer, else voom (the
        chosen method is what the recipe records). With count batches (files of different genomes) each batch is
        tested on its own (results <batch>__<b>_vs_<a>); batch picks one."""
        C = self._need()
        if method is not None and method not in DE_METHODS:
            raise BulkError(f"method is one of {DE_METHODS}")
        self._record("de", group_field=group_field, contrasts=contrasts, covariates=covariates, block=block,
                     method=method, levels=levels, conditions=conditions, excluded=list(excluded or ()), fdr=fdr,
                     lfc_shrink=lfc_shrink or None, n_top=n_top, name=name, batch=batch)
        kw = dict(group_field=group_field, contrasts=contrasts, covariates=covariates, block=block, levels=levels,
                  conditions=conditions, fdr=fdr, lfc_shrink=lfc_shrink, n_top=n_top, name=name)
        bg = self.batch_groups()
        if not bg:
            if batch not in (None, ""):
                raise BulkError("the count files are one batch (one gene set); leave batch out")
            return self._de_one(method=method, excluded=excluded, **kw)
        self.ops[-1]["count_batches"] = list(bg)      # for the methods text (replay ignores it)
        if batch not in (None, ""):
            want = {clean_id_part(b).lower(): b for b in bg}
            if clean_id_part(batch).lower() not in want:
                raise BulkError(f"no count batch {batch!r}; batches: {list(bg)}")
            todo = [want[clean_id_part(batch).lower()]]
        else:
            todo = list(bg)
        excl0 = set(excluded or ())
        if method is None:                       # one method for every batch, from the smallest group in any
            info = self._sample_info(conditions)
            sizes = []
            for b in todo:
                smp = [x for x in bg[b] if x not in excl0 and x in info.index and group_field in info.columns
                       and isinstance(info.at[x, group_field], str)]
                sizes += list(pd.Series([info.at[x, group_field] for x in smp]).value_counts().values)
            method = "edger_ql" if sizes and min(sizes) <= AUTO_NB_MAX_GROUP else "voom"
            self.ops[-1]["method"] = method
        out, F, skipped = [], [], {}
        res_b = {}
        for b in todo:
            excl = excl0 | {x for x in C.columns if self.batches.get(x) != b}
            try:
                r = self._de_one(method=method, excluded=sorted(excl), batch=b, **kw)
            except (BulkError, ode.OmicsError) as e:
                skipped[b] = str(e)
                continue
            res_b[b] = r
            for c in r.get("contrasts", []):
                out.append({"count_batch": b, **c})
            F += r.get("findings", [])
        if not res_b:
            raise BulkError("no count batch could be tested: " + "; ".join(f"{b}: {m}" for b, m in skipped.items()))
        first = next(iter(res_b.values()))
        res = {"tested": any(r.get("tested") for r in res_b.values()), "method": first.get("method"),
               "count_batches": {b: {"samples_per_group": r.get("samples_per_group"),
                                     "genes_in_model": r.get("genes_in_model"), "design": r.get("design"),
                                     **({"prior_df": r["prior_df"]} if "prior_df" in r else {})}
                                 for b, r in res_b.items()},
               "note": "The count files are separate batches (different gene sets): each was tested on its own; "
                       "results are named <batch>__<contrast>.",
               "contrasts": out, "findings": F}
        if skipped:
            res["not_tested_batches"] = skipped
        return res

    def _de_one(self, group_field, contrasts=None, covariates=None, block=None, method=None, levels=None,
                conditions=None, excluded=(), fdr=0.05, lfc_shrink=False, n_top=20, name=None, batch=None):
        C = self._need()
        if self.blocked:
            f = Finding("bulkrna.de_not_run", "block", "Differential expression was not run: the values are not counts "
                        "(bulkrna.not_counts).", [], {})
            self._add_test_finding(f)
            self.store.text("bulk/de/status", "not tested: not counts", "DE status", {"tool": "bulk_de"})
            return {"tested": False, "reason": f.message, "findings": [f.to_dict()]}
        info = self._sample_info(conditions)
        excl = set(excluded or ())
        avail = [s for s in C.columns if s not in excl and s in info.index]
        if not avail:
            raise BulkError(f"no sample has conditions recorded; call record_conditions (samples {list(C.columns)[:12]})")
        tab = info.loc[avail]
        design = ode.build_design(tab, group_field, levels=levels, covariates=covariates or (), block=block)
        pairs = ode.parse_contrasts(contrasts, design.levels)
        samples = design.samples
        n_per = pd.Series(design.groups).value_counts().to_dict()
        method_auto = method is None
        if method_auto:
            method = "edger_ql" if n_per and min(n_per.values()) <= AUTO_NB_MAX_GROUP else "voom"
            self.ops[-1]["method"] = method
        prov0 = {"tool": "bulk_de", "method": method, "design": design.describe()}
        if batch is not None:
            prov0["count_batch"] = batch
        store_design(self.store, "bulk", design, info)
        F, out_contrasts = [], []
        F_design = []
        if not design.estimable:
            msg = "; ".join(p["message"] for p in design.problems if p["kind"] in ("not_estimable", "no_residual_df"))
            f = Finding("bulkrna.design_not_estimable", "block",
                        f"Differential expression was not run: {msg}. A confounded batch cannot be corrected by any "
                        "model; report the comparison as not testable, or drop the covariate and say the batch effect "
                        "is mixed into the result.", [], {"design": design.to_dict()})
            self._add_test_finding(f)
            self.store.text("bulk/de/status", "not tested: design not estimable", "DE status", prov0)
            return {"tested": False, "design": design.to_dict(), "reason": f.message, "findings": [f.to_dict()]}
        from .omics_design import design_risks, design_terms
        F_design = []
        for rk in design_risks(design, tab):
            f = Finding(f"bulkrna.{rk['kind']}", rk["severity"], rk["message"], [rk["field"]], rk["evidence"])
            self._add_test_finding(f)
            F_design.append(f)
        # counts of the tested samples, filtered genes
        if batch is None:
            keep_genes = self.keep[self.keep].index if self.keep is not None else C.index[self._expressed(C)]
        else:
            keep_genes = self._kept_genes(batch, samples, unfiltered="expressed")
        Ck = C.loc[keep_genes, samples]
        X = Ck.to_numpy(float)
        lib = X.sum(axis=0)
        nm = (self.norm or {}).get("method", "tmm")
        if nm == "median_ratio":
            sf = ode.size_factors(np.round(X))
            eff = sf * np.exp(np.mean(np.log(lib)))
        else:
            eff = lib * ode.tmm_factors(X)
        genes = list(Ck.index)
        D = design.X
        cvecs = {f"{b}_vs_{a}": design.contrast(b, a) for b, a in pairs}
        tested_pairs = []
        for (b, a), (cname, c) in zip(pairs, cvecs.items()):
            small = {g: n_per.get(g, 0) for g in (b, a) if n_per.get(g, 0) < ode.MIN_REPLICATES}
            key = clean_id_part(name if name and len(pairs) == 1 else cname)
            if batch is not None:
                key = clean_id_part(f"{batch}__{key}")
            if small:
                f = Finding("bulkrna.too_few_replicates", "block",
                            f"{b} vs {a} was not tested: {', '.join(f'{g} has {k}' for g, k in small.items())} "
                            f"sample(s); a test needs at least {ode.MIN_REPLICATES} biological replicates per group. "
                            "Report fold changes descriptively, without p-values.", [key],
                            {"n_per_group": {b: n_per.get(b, 0), a: n_per.get(a, 0)}})
                self._add_test_finding(f)
                F.append(f)
                self.store.text(f"bulk/de/{key}/status", "not tested: fewer than 3 replicates per group", "DE status",
                                prov0)
                self.de_runs[key] = {"tested": False, "b": b, "a": a, "reason": f.message}
                out_contrasts.append({"contrast": f"{b} vs {a}", "tested": False, "reason": f.message})
                continue
            vif = ode.variance_inflation(design, c)
            if vif >= ode.NEAR_CONFOUNDED_VIF and (design.covariates or design.block):
                f = Finding("bulkrna.batch_nearly_confounded", "warn",
                            f"In {b} vs {a}, {', '.join(design.covariates + ([design.block] if design.block else []))} "
                            f"is nearly confounded with {group_field}: adjusting for it inflates the standard errors "
                            f"{math.sqrt(vif):.1f}-fold (variance x{vif:.1f}). The comparison rests on the few samples "
                            "that break the confounding; say so in the report.", [key], {"variance_inflation": _r(vif, 3)})
                self._add_test_finding(f)
                F.append(f)
            tested_pairs.append((b, a, key, c))
        results = {}
        if tested_pairs:
            results, extra = self._fit(X, eff, D, {k: c for _, _, k, c in tested_pairs}, method, genes)
        for b, a, key, c in tested_pairs:
            res = results[key]
            res.insert(1, "symbol", [self.symbol(g) for g in res["feature"]])
            if lfc_shrink:
                res["lfc_shrunk"], prior_sd = ode.normal_shrink(res["log2fc"], res["se"])
            res = res.sort_values("p", na_position="last").reset_index(drop=True)
            sig = res[res["fdr"] < fdr]
            n_up, n_down = int((sig["log2fc"] > 0).sum()), int((sig["log2fc"] < 0).sum())
            base = f"bulk/de/{key}"
            prov = {**prov0, "contrast": f"{b} vs {a}"}
            top = res.head(int(n_top))
            with _batched(self.store):
                self.store.number(f"{base}/n_tested", int(res["p"].notna().sum()), "", "genes tested", prov)
                self.store.number(f"{base}/n_sig", len(sig), "", f"genes with FDR < {fdr}", prov)
                self.store.number(f"{base}/fdr_threshold", fdr, "", "FDR at which genes are called", prov)
                self.store.number(f"{base}/n_up", n_up, "", f"genes up in {b} (FDR < {fdr})", prov)
                self.store.number(f"{base}/n_down", n_down, "", f"genes down in {b} (FDR < {fdr})", prov)
                self.store.number(f"{base}/n_samples_{clean_id_part(b)}", n_per.get(b, 0), "", f"{b} samples", prov)
                self.store.number(f"{base}/n_samples_{clean_id_part(a)}", n_per.get(a, 0), "", f"{a} samples", prov)
                for r in top.itertuples():
                    gid = f"{base}/{clean_id_part(r.symbol)}"
                    self.store.number(gid + "/log2fc", r.log2fc, "", f"log2FC of {r.symbol}, {b} over {a}", prov)
                    self.store.number(gid + "/ci_low", r.ci_low, "", f"95% CI low of the log2FC of {r.symbol}", prov)
                    self.store.number(gid + "/ci_high", r.ci_high, "", f"95% CI high of the log2FC of {r.symbol}", prov)
                    self.store.number(gid + "/p", r.p, "", f"p-value of {r.symbol}", prov)
                    self.store.number(gid + "/fdr", r.fdr, "", f"BH FDR of {r.symbol}", prov)
                self.store.text(f"{base}/status", "tested", "DE status", prov)
                self.store.table(f"{base}/table", res, f"differential expression, {b} vs {a} ({method})", prov)
            run = {"tested": True, "b": b, "a": a, "method": method, "table": res, "n_sig": len(sig), "fdr": fdr,
                   "samples": samples, "design": design.to_dict(), "groups": design.groups, "batch": batch}
            self.de_runs[key] = run
            loo = self._outlier_influence(key, run, X, eff, design, c, method, genes, fdr)
            F += loo
            out_contrasts.append({
                "contrast": f"{b} vs {a} (log2FC > 0 = higher in {b})", "tested": True, "key": key,
                "n_tested": int(res["p"].notna().sum()), "n_sig_fdr": len(sig), "n_up": n_up, "n_down": n_down,
                "top_genes": [{"gene": r.symbol, "log2fc": _r(r.log2fc, 3), "ci": [_r(r.ci_low, 3), _r(r.ci_high, 3)],
                               "p": _sig(r.p), "fdr": _sig(r.fdr)} for r in top.head(12).itertuples()],
                "ids": {"gene": f"{base}/<gene>/log2fc|ci_low|ci_high|p|fdr",
                        "counts": f"{base}/n_sig|n_up|n_down|n_tested", "table": f"{base}/table"}})
        desc = {"voom": "limma-voom: log-CPM with precision weights from the mean-variance trend, linear model, "
                        "empirical-Bayes moderated t, BH FDR",
                "trend": "limma-trend: log-CPM (prior count 3), linear model, moderated t with an intensity trend in "
                         "the prior variance, BH FDR",
                "nb_glm": "negative-binomial GLM (DESeq2-style dispersion shrinkage), Wald test, Cook's outliers, "
                          "independent filtering, BH FDR",
                "edger_ql": "edgeR quasi-likelihood: NB GLM at the trended dispersion, QL dispersions squeezed by "
                            "robust empirical Bayes, QL F-test, BH FDR; log2FC with prior count 0.125"}[method]
        F = F + F_design
        res = {"tested": bool(tested_pairs), "method": desc, "design": design.describe(),
               "normalization": "TMM" if nm != "median_ratio" else "median of ratios", "genes_in_model": len(genes),
               "samples_per_group": n_per, "contrasts": out_contrasts, "findings": [f.to_dict() for f in F]}
        if design.block or design.covariates:
            res["design_terms"] = design_terms(design)
        if tested_pairs:
            res.update({k: v for k, v in extra.items() if k in ("prior_df", "dispersion_trend", "median_dispersion",
                                                                "common_dispersion")})
        if design.problems:
            res["design_notes"] = [p["message"] for p in design.problems]
        return res

    def _fit(self, X, eff, D, cvecs, method, genes):
        extra = {}
        if method == "voom":
            y, w, _ = ode.voom(X, D, eff)
            fit = ode.lm_fit(y, D, w)
            eb = ode.ebayes(fit, trend=False)
            extra["prior_df"] = _r(eb.df_prior, 3)
            out = {k: ode.contrast_table(fit, eb, c, genes) for k, c in cvecs.items()}
        elif method == "trend":
            prior = 3 * eff / eff.mean()
            y = np.log2((X + prior) / (eff + 2 * prior) * 1e6)
            fit = ode.lm_fit(y, D)
            eb = ode.ebayes(fit, trend=True)
            extra["prior_df"] = _r(eb.df_prior, 3)
            out = {k: ode.contrast_table(fit, eb, c, genes) for k, c in cvecs.items()}
        elif method == "edger_ql":
            tabs, info = ode.edger_ql(np.round(X), D, eff, cvecs)
            extra.update({k: (_r(v, 4) if isinstance(v, float) else v) for k, v in info.items()})
            out = {}
            for k, t in tabs.items():
                t.insert(0, "feature", genes)
                out[k] = t
        else:
            Xr = np.round(X)
            tabs, info = ode.nb_glm(Xr, D, np.log(eff), cvecs)
            extra.update(info)
            out = {}
            for k, t in tabs.items():
                padj, thr, theta = ode.independent_filter_padj(t["p"].to_numpy(), t["base_mean"].to_numpy(), alpha=0.1)
                t = t.rename(columns={"stat": "t"})
                t["fdr"] = padj
                t["ave_expr"] = np.log2(t["base_mean"] + 0.5)
                # a compared group of zeros: the MLE runs off to +-15-17; report edgeR's prior-count log2FC instead
                zg = ode.zero_group_mask(Xr, D, cvecs[k])
                t["zero_group"] = zg
                if zg.any():
                    coef2, _ = ode.pred_fc(Xr[zg], D, eff, t["dispersion"].to_numpy()[zg])
                    t.loc[zg, "log2fc"] = coef2 @ np.asarray(cvecs[k], float)
                    t.loc[zg, ["ci_low", "ci_high"]] = np.nan
                t.insert(0, "feature", genes)
                out[k] = t
                extra["independent_filter_threshold"] = _r(thr, 3)
        return out, extra

    def _outlier_influence(self, key, run, X, eff, design, c, method, genes, fdr):
        """For QC outliers in this comparison: the DE without each; a finding when the significant genes change a lot."""
        outl = [s for s in (self.qc_info or {}).get("outliers", []) if s in design.samples]
        F = []
        for s in outl[:2]:
            keep = [i for i, x in enumerate(design.samples) if x != s]
            g = design.groups[s]
            if sum(1 for x in design.samples if design.groups[x] == g and x != s) < ode.MIN_REPLICATES - 1:
                continue
            D2 = design.X[keep]
            cols = np.linalg.matrix_rank(D2) == D2.shape[1]
            if not cols:
                continue
            res2 = self._fit(X[:, keep], eff[keep], D2, {"x": c}, method, genes)[0]["x"]
            a = set(run["table"].loc[run["table"]["fdr"] < fdr, "feature"])
            b = set(res2.loc[res2["fdr"] < fdr, "feature"])
            jac = len(a & b) / max(len(a | b), 1)
            change = abs(len(a) - len(b)) / max(len(a), 1)
            ev = {"sample": s, "n_sig_with": len(a), "n_sig_without": len(b), "jaccard": _r(jac, 3)}
            run.setdefault("leave_out", []).append(ev)
            self.store.number(f"bulk/de/{key}/without_{clean_id_part(s)}/n_sig", len(b), "",
                              f"genes with FDR < {fdr} without {s}", {"tool": "bulk_de", "leave_out": s})
            if (len(a | b) >= 10 and jac < 1 - LOO_CHANGE) or (change > LOO_CHANGE and abs(len(a) - len(b)) >= 20):
                F.append(Finding("bulkrna.outlier_drives_result", "warn",
                                 f"The outlier sample {s} drives {key}: {len(a)} genes at FDR < {fdr} with it, {len(b)} "
                                 f"without it (overlap {100 * jac:.0f}%). Decide whether {s} stays (a QC failure is a "
                                 "reason to exclude; being an outlier alone is not), and report the choice.", [s],
                                 ev | {"contrast": key}))
                self._add_test_finding(F[-1])
        return F

    # -------------------------------------------------------------- gene sets
    def genesets(self, gmt, de=None, method="gsea", fdr=0.05, direction=None, min_size=15, max_size=500, n_perm=1000,
                 seed=0, resolve=None):
        self._record("genesets", gmt=gmt, de=de, method=method, fdr=fdr, direction=direction, min_size=min_size,
                     max_size=max_size, n_perm=n_perm, seed=seed)
        run = self._de_run(de)
        sets = gs.read_gmt(resolve(gmt))
        res = run["table"]
        ids = res["feature"].astype(str).tolist()
        syms = res["symbol"].astype(str).tolist()
        r_id, _ = gs.match_rate(ids, sets)
        r_sym, _ = gs.match_rate(syms, sets)
        names = syms if r_sym >= r_id else ids
        rate = max(r_id, r_sym)
        key = clean_id_part(f"{run['key']}") if "key" in run else clean_id_part(de or "de")
        return run_genesets(self.store, "bulk", key, res.assign(_name=names), sets, gmt, method, fdr, direction,
                            min_size, max_size, n_perm, seed, rate, self.gs_runs, self._add_test_finding)

    def lookup(self, genes, de=None, name=None):
        """Named genes in the DE results (omics_lookup.py): the stored row, or why there is none (filtered by
        expression, not measured, not found). Stores bulk/de/<result>/<gene>/... and the table bulk/lookup/<name>."""
        from .omics_lookup import bulk_rows, store_lookup
        try:
            df = bulk_rows(self, genes, de=de)
        except ValueError as e:
            raise BulkError(str(e)) from None
        self._record("lookup", genes=list(genes) if isinstance(genes, (list, tuple)) else genes, de=de, name=name)
        return store_lookup(self.store, "bulk", df, name, "bulk_lookup", _batched)

    def _de_run(self, de):
        tested = {k: r for k, r in self.de_runs.items() if r.get("tested")}
        if not tested:
            raise BulkError("no tested DE result; run bulk_de first")
        if de is None:
            k = list(tested)[-1]
        else:
            want = clean_id_part(de).lower()
            hits = [k for k in tested if k.lower() == want or k.lower() == str(de).lower().replace(" ", "_")]
            if not hits:
                raise BulkError(f"no DE result {de!r}; results: {list(tested)}")
            k = hits[-1]
        return {**tested[k], "key": k}

    # -------------------------------------------------------------- tables
    def summary(self, fdr=None, min_lfc=None):
        """One row per tested contrast (and count batch): genes_tested (genes with a p-value), up and down = genes
        with FDR <= fdr (default: the DE call's FDR) and |log2FC| > min_lfc (default 0), counted from the stored DE
        tables and stored as bulk/de/<key>/summary/{genes_tested,up,down}."""
        tested = [(k, r) for k, r in self.de_runs.items() if r.get("tested")]
        if not tested:
            raise BulkError("no tested DE result; run bulk_de first")
        lfc = float(min_lfc or 0.0)
        if lfc < 0 or (fdr is not None and not 0 < float(fdr) <= 1):
            raise BulkError("fdr is in (0, 1] and min_lfc >= 0")
        self.ops = [o for o in self.ops if o["op"] != "summary"]      # the cut-offs of the last summary (methods)
        self._record("summary", fdr=None if fdr is None else float(fdr), min_lfc=lfc)
        rows = []
        with _batched(self.store):
            for k, r in tested:
                t = r["table"]
                f = float(fdr) if fdr is not None else float(r.get("fdr", 0.05))
                q = pd.to_numeric(t["fdr"], errors="coerce")
                lf = pd.to_numeric(t["log2fc"], errors="coerce")
                sig = (q <= f) & (lf.abs() > lfc)
                row = {"contrast": f"{r['b']}_vs_{r['a']}",
                       "genes_tested": int(pd.to_numeric(t["p"], errors="coerce").notna().sum()),
                       "up": int((sig & (lf > 0)).sum()), "down": int((sig & (lf < 0)).sum()),
                       "fdr_max": f, "min_abs_log2fc": lfc}
                if r.get("batch") is not None:
                    row = {"count_batch": r["batch"], **row}
                rows.append(row)
                base = f"bulk/de/{k}/summary"
                prov = {"tool": "bulk_write_table", "table": f"bulk/de/{k}/table", "fdr_max": f, "min_abs_log2fc": lfc}
                cut = f"FDR <= {f:g}" + (f" and |log2FC| > {lfc:g}" if lfc else "")
                self.store.number(f"{base}/genes_tested", row["genes_tested"], "", "genes with a p-value", prov)
                self.store.number(f"{base}/up", row["up"], "", f"genes up in {r['b']} ({cut})", prov)
                self.store.number(f"{base}/down", row["down"], "", f"genes down in {r['b']} ({cut})", prov)
        return pd.DataFrame(rows)

    def table(self, what, de=None, fdr=None, min_lfc=None):
        if what not in TABLES:
            raise BulkError(f"what is one of {TABLES}")
        if what == "summary":
            return self.summary(fdr=fdr, min_lfc=min_lfc)
        if what == "de":
            if str(de or "").strip().lower() == "all":
                tested = [(k, r) for k, r in self.de_runs.items() if r.get("tested")]
                if not tested:
                    raise BulkError("no tested DE result; run bulk_de first")
                out = []
                for k, r in tested:
                    t = r["table"].copy()
                    t.insert(0, "contrast", f"{r['b']}_vs_{r['a']}")
                    if r.get("batch") is not None:
                        t.insert(0, "count_batch", r["batch"])
                    out.append(t)
                return pd.concat(out, ignore_index=True)
            return self._de_run(de)["table"]
        if what == "counts":
            return self._need().rename_axis("gene").reset_index()
        if what == "filtered_counts":
            C = self._need()
            kp = self.keep[self.keep].index if self.keep is not None else C.index
            return C.loc[kp].rename_axis("gene").reset_index()
        if what == "logcpm":
            a = self.store.get("bulk/expr/logcpm")
            if a is None:
                raise BulkError("call bulk_normalize first")
            return pd.read_csv(self.store.run_dir / a.path)
        if what == "qc":
            a = self.store.get("bulk/qc/samples")
            if a is None:
                raise BulkError("call bulk_qc first")
            return pd.read_csv(self.store.run_dir / a.path)
        runs = {k: v for k, v in self.gs_runs.items() if v["method"] == ("gsea" if what == "gsea" else "ora")}
        if not runs:
            raise BulkError(f"no {what.upper()} result; run bulk_genesets first")
        return list(runs.values())[-1]["table"]

    # -------------------------------------------------------------- verify
    def all_findings(self):
        return list(self.load_findings) + list(self.qc_findings) + list(self.test_findings)

    def verify(self, ws=None):
        out = self.all_findings()
        excl = set((getattr(ws, "excluded", None) or {}).keys())
        if excl:
            for k, r in self.de_runs.items():
                bad = sorted(set(r.get("samples") or []) & excl)
                if bad:
                    out.append(Finding("bulkrna.excluded_sample_used", "warn",
                                       f"The DE result {k} includes excluded sample(s) {', '.join(bad)}; run bulk_de "
                                       "again after the exclusion.", bad, {"result": k}))
        if self.counts is not None and self.qc_info is None:
            out.append(Finding("bulkrna.no_qc", "info", "bulk_qc was not run: outliers, duplicates, library sizes and "
                               "the sex check were not looked at.", [], {}))
        return out

    # -------------------------------------------------------------- review payload
    def review_payload(self):
        qc = None
        a = self.store.get("bulk/qc/samples")
        if a is not None:
            qc = pd.read_csv(self.store.run_dir / a.path)
        pca = None
        a = self.store.get("bulk/qc/pca")
        if a is not None:
            pca = pd.read_csv(self.store.run_dir / a.path)
        return review_payload("bulkrna", self, qc, pca)


# ====================================================================== shared helpers for both omics assays
def store_design(store, prefix, design, info):
    """The samples of the last design with their group and covariates (figures colour by it)."""
    rows = []
    for smp in design.samples:
        r = {"sample": smp, "group": design.groups[smp]}
        for c in design.covariates + ([design.block] if design.block else []):
            r[c] = info.at[smp, c] if smp in info.index and c in info.columns else None
        rows.append(r)
    store.table(f"{prefix}/design", pd.DataFrame(rows), f"design: {design.describe()}",
                {"factor": design.factor, "levels": design.levels})


def run_genesets(store, prefix, key, res, sets, gmt, method, fdr, direction, min_size, max_size, n_perm, seed, rate,
                 runs, add_finding):
    """ORA or pre-ranked GSEA of one DE table (column _name holds the identifiers matched to the GMT). Stores
    <prefix>/gsea|ora/<key>/... and returns the summary."""
    F = []
    if rate < 0.2:
        f = Finding(f"{'bulkrna' if prefix == 'bulk' else 'proteomics'}.genesets_ids_unmatched", "warn",
                    f"Only {100 * rate:.0f}% of the gene sets' genes match the identifiers of the table: the GMT uses "
                    "another identifier type or species (MSigDB human collections use human symbols). Results "
                    "cover only the matched genes.", [key], {"match_rate": _r(rate, 3)})
        add_finding(f)
        F.append(f)
    prov = {"tool": f"{prefix}_genesets", "gmt": Path(str(gmt)).name, "method": method}
    gname = Path(str(gmt)).stem
    if method == "ora":
        sig = res.loc[res["fdr"] < fdr]
        if direction == "up":
            sig = sig[sig["log2fc"] > 0]
        elif direction == "down":
            sig = sig[sig["log2fc"] < 0]
        tab, inf = gs.ora(sig["_name"], res.loc[res["p"].notna(), "_name"], sets, min_size=min_size, max_size=max_size)
        base = f"{prefix}/ora/{key}"
        with _batched(store):
            for r in tab.head(20).itertuples():
                sid = f"{base}/{clean_id_part(r.set)}"
                store.number(f"{sid}/p", r.p, "", f"ORA p of {r.set}", prov)
                store.number(f"{sid}/fdr", r.fdr, "", f"ORA BH FDR of {r.set}", prov)
                store.number(f"{sid}/overlap", r.overlap, "", f"significant genes in {r.set}", prov)
                store.number(f"{sid}/fold_enrichment", r.fold_enrichment, "", f"fold enrichment of {r.set}", prov)
            store.number(f"{base}/n_sets_sig", int((tab["fdr"] < 0.05).sum()), "", "gene sets with FDR < 0.05", prov)
            store.number(f"{base}/n_sets_tested", len(tab), "", "gene sets tested", prov)
            store.table(f"{base}/table", tab, f"over-representation ({gname})", prov)
        runs[f"ora/{key}"] = {"method": "ora", "table": tab, "gmt": gname}
        return {"method": "over-representation (hypergeometric, BH FDR over sets)", "gmt": gname,
                "significant_genes": inf["significant"], "universe": inf["universe"], "sets_tested": len(tab),
                "match_rate": _r(rate, 3),
                "top": [{"set": r.set, "overlap": int(r.overlap), "size": int(r.size), "p": _sig(r.p), "fdr": _sig(r.fdr)}
                        for r in tab.head(10).itertuples()],
                "ids": {"set": f"{base}/<set>/p|fdr|overlap|fold_enrichment", "table": f"{base}/table"},
                "findings": [f.to_dict() for f in F]}
    stat_col = "t" if "t" in res.columns else "stat"
    ranks = pd.Series(res[stat_col].to_numpy(), index=res["_name"].to_numpy())
    tab, curves, order, metric = gs.gsea_preranked(ranks, sets, n_perm=n_perm, seed=seed, min_size=min_size,
                                                   max_size=max_size)
    base = f"{prefix}/gsea/{key}"
    with _batched(store):
        for r in tab.head(20).itertuples():
            sid = f"{base}/{clean_id_part(r.set)}"
            store.number(f"{sid}/nes", r.nes, "", f"GSEA NES of {r.set}", prov)
            store.number(f"{sid}/es", r.es, "", f"GSEA ES of {r.set}", prov)
            store.number(f"{sid}/p", r.p, "", f"GSEA nominal p of {r.set}", prov)
            store.number(f"{sid}/fdr", r.fdr, "", f"GSEA BH FDR of {r.set}", prov)
        for r in tab.head(4).itertuples():
            ct, hits = gs.curve_table(curves[r.set], order, metric, sets[r.set]["genes"])
            ct["hit"] = False
            hit_df = pd.DataFrame({"position": hits, "running_es": np.nan, "metric": np.nan, "hit": True})
            store.table(f"{base}/{clean_id_part(r.set)}/running", pd.concat([ct, hit_df], ignore_index=True),
                        f"GSEA running score of {r.set} ({len(order)} ranked genes)", {**prov, "set": r.set,
                                                                                       "n_genes": len(order)})
        store.number(f"{base}/n_sets_sig", int((tab["fdr"] < 0.05).sum()), "", "gene sets with FDR < 0.05", prov)
        store.number(f"{base}/n_sets_tested", len(tab), "", "gene sets tested", prov)
        store.table(f"{base}/table", tab, f"pre-ranked GSEA ({gname})", prov)
    runs[f"gsea/{key}"] = {"method": "gsea", "table": tab, "gmt": gname}
    return {"method": f"pre-ranked GSEA on the {'moderated t' if stat_col == 't' else 'Wald statistic'} "
                      f"({n_perm} gene-set permutations, seed {seed}; BH FDR over sets)", "gmt": gname,
            "ranked_genes": len(order), "sets_tested": len(tab), "match_rate": _r(rate, 3),
            "top": [{"set": r.set, "size": int(r.size), "nes": _r(r.nes, 3), "p": _sig(r.p), "fdr": _sig(r.fdr),
                     "leading_edge": gs.leading(r.leading_edge, 8)} for r in tab.head(10).itertuples()],
            "ids": {"set": f"{base}/<set>/nes|es|p|fdr", "table": f"{base}/table",
                    "running": f"{base}/<set>/running"},
            "findings": [f.to_dict() for f in F]}


def review_payload(assay, sess, qc, pca):
    """What the scientist checks: the design (samples, groups, covariates), the contrasts, the outliers with their QC,
    the PCA and the DE summary."""
    runs = [(k, r) for k, r in sess.de_runs.items()]
    last = next((r for _, r in reversed(runs) if r.get("tested")), None)
    de_op = next((o for o in reversed(sess.ops) if o["op"] == "de"), None) or {}
    info = sess._sample_info(de_op.get("conditions"))
    samples = list(sess.sample_names())
    gf = de_op.get("group_field")
    covs = list(de_op.get("covariates") or []) + ([de_op["block"]] if de_op.get("block") else [])
    rows = []
    for s in samples:
        row = {"sample": s, "group": (info.at[s, gf] if gf and s in info.index and gf in info.columns else None),
               "fields": {c: info.at[s, c] for c in covs if s in info.index and c in info.columns},
               "excluded": s in set(de_op.get("excluded") or [])}
        if qc is not None and "sample" in qc.columns and s in set(qc["sample"].astype(str)):
            q = qc[qc["sample"].astype(str) == s].iloc[0]
            for col in ("library_size", "detected_genes", "n_ids", "median_correlation", "outlier", "sex_inferred",
                        "sex_sheet", "missing_pct"):
                if col in qc.columns:
                    v = q[col]
                    row[col] = (bool(v) if col == "outlier" else (None if pd.isna(v) else
                                                                  (float(v) if isinstance(v, (int, float, np.number))
                                                                   else str(v))))
        if pca is not None and "sample" in pca.columns and s in set(pca["sample"].astype(str)):
            pr = pca[pca["sample"].astype(str) == s].iloc[0]
            row["pc1"], row["pc2"] = float(pr.get("PC1", np.nan)), float(pr.get("PC2", np.nan)) if "PC2" in pca else None
        rows.append(row)
    levels = sorted({r["group"] for r in rows if r["group"]})
    contrasts = [{"b": r["b"], "a": r["a"], "key": k, "tested": r.get("tested", False), "n_sig": r.get("n_sig"),
                  "reason": r.get("reason")} for k, r in runs]
    fields = sorted({c for c in info.columns}) if len(info) else []
    pct = None
    for pid in (f"{'bulk' if assay == 'bulkrna' else 'prot'}/qc/pc1_pct", f"{'bulk' if assay == 'bulkrna' else 'prot'}/qc/pc2_pct"):
        a = sess.store.get(pid)
        pct = (pct or []) + [a.value if a is not None else None]
    return {"assay": assay, "group_field": gf, "levels": levels, "covariates": covs, "fields": fields,
            "samples": rows, "contrasts": contrasts, "method": de_op.get("method"), "pc_pct": pct,
            "outliers": list((getattr(sess, "qc_info", None) or {}).get("outliers", [])),
            "fdr": (last or {}).get("fdr"), "leave_out": (last or {}).get("leave_out", [])}


# ====================================================================== methods and replay
def methods_text(recipe):
    ops = (recipe or {}).get("ops", [])
    s = []
    ld = next((o for o in ops if o["op"] == "load"), None)
    if ld:
        files = ld.get("files") or []
        s.append(f"Gene-level counts were read from {len(files)} file(s) ({', '.join(files[:4])}"
                 f"{' ...' if len(files) > 4 else ''})"
                 + (f"; transcript estimated counts were summed per gene with {ld['tx2gene']}" if ld.get("tx2gene") else "")
                 + ". TPM values were not used as counts.")
        tq = ld.get("technical")
        if tq:
            s.append(f"Technical replicates ({tq['runs']} runs/libraries of {tq['samples']} biological samples, "
                     f"from the {tq['from']}) were summed per biological sample before analysis (as DESeq2 "
                     "collapseReplicates / edgeR sumTechReps); the biological sample is the unit of replication.")
    qc = next((o for o in ops if o["op"] == "qc"), None)
    if qc:
        s.append("Samples were checked for library size (flagged below 1 million reads or a fifth of the median), "
                 "detected genes, outliers (median log-CPM correlation to the other samples, robust z < -3, and "
                 "distance on the first principal components), duplicated libraries (log-CPM correlation >= 0.9995) "
                 "and, where the sheet gave sex, agreement with XIST and chrY gene expression.")
    fl = next((o for o in reversed(ops) if o["op"] == "filter"), None)
    if fl:
        s.append(f"Genes were filtered with edgeR's filterByExpr rule (at least {fl.get('min_count', 10)} reads at the "
                 f"median library size in the smallest group's number of samples and {fl.get('min_total_count', 15)} "
                 "in total).")
    nm = next((o for o in reversed(ops) if o["op"] == "normalize"), None)
    if nm:
        s.append("Libraries were normalized by " + ("TMM (Robinson & Oshlack 2010)" if nm.get("method", "tmm") == "tmm"
                                                    else "the median-of-ratios method (Love et al. 2014)") + ".")
    if any(o["op"] == "de" and o.get("count_batches") for o in ops):
        cb = (ld or {}).get("count_batches") or {}
        names = ("; ".join(f"{b}: {', '.join(fs)}" for b, fs in cb.items())
                 + {"batch_names": ", names as given", None: ""}.get(ld.get("batch_names_from"),
                                                                    f", named from {ld.get('batch_names_from')}")
                 if cb else "")
        s.append("The count files measured different gene sets (different genomes or annotations) and were treated "
                 "as separate batches" + (f" ({names})" if names else "") + ": filtering, normalization and "
                 "differential expression ran within each batch.")
    for o in ops:
        if o["op"] != "de":
            continue
        meth = o.get("method", "voom")
        cov = list(o.get("covariates") or []) + ([o["block"]] if o.get("block") else [])
        design = f"~ 0 + {o.get('group_field')}" + (f" + {' + '.join(cov)}" if cov else "")
        con = o.get("contrasts")
        s.append({"voom": "Differential expression was tested with limma-voom (Law et al. 2014): log2 counts per "
                          "million with precision weights from the mean-variance trend, a linear model per gene",
                  "trend": "Differential expression was tested with limma-trend: log2 CPM (prior count 3), a linear "
                           "model per gene",
                  "nb_glm": "Differential expression was tested with a negative-binomial GLM per gene (dispersions "
                            "estimated by Cox-Reid adjusted profile likelihood and shrunk toward a parametric trend "
                            "in the mean, as in DESeq2), with Wald tests, Cook's-distance outlier flags and "
                            "independent filtering",
                  "edger_ql": "Differential expression was tested with edgeR's quasi-likelihood pipeline (Lun, Chen & "
                              "Smyth 2016; estimateDisp, glmQLFit and glmQLFTest, robust): a negative-binomial GLM "
                              "per gene at the abundance-trended dispersion, quasi-likelihood dispersions squeezed "
                              "toward an abundance trend by robust empirical Bayes, and quasi-likelihood F-tests; "
                              "log2 fold changes with edgeR's prior count of 0.125"}[meth]
                 + f" with design {design}"
                 + (f" and contrasts {con if isinstance(con, str) else ', '.join(map(str, con))}" if con else
                    " and each group against the reference")
                 + (", empirical-Bayes moderated t-statistics (Smyth 2004)" if meth in ("voom", "trend") else "")
                 + (f" in count batch {o['batch']}" if o.get("batch") else
                    (f" within each count batch ({', '.join(o['count_batches'])})" if o.get("count_batches") else ""))
                 + f"; p-values were adjusted by Benjamini-Hochberg and genes with FDR < {o.get('fdr', 0.05)} were "
                 "called differentially expressed. Log2 fold changes are given with 95% confidence intervals"
                 + ("; shrunken log2 fold changes (normal prior) are given alongside" if o.get("lfc_shrink") else "")
                 + "." + (f" {o['block']} was a blocking factor (an additive fixed effect, samples compared "
                          f"within each {o['block']})." if o.get("block") else "")
                 + (f" Samples excluded: {', '.join(o['excluded'])}." if o.get("excluded") else ""))
    if any(o["op"] == "lookup" for o in ops):
        s.append("Named genes were read from the stored DE tables (matched by gene ID, symbol or HGNC alias); genes "
                 "without a test result are reported with the reason (expression filter, not measured).")
    sm = next((o for o in ops if o["op"] == "summary"), None)
    if sm:
        s.append("Genes were counted as up or down at FDR <= " + (f"{sm['fdr']:g}" if sm.get("fdr") is not None else
                                                                 "the threshold above")
                 + (f" and |log2 fold change| > {sm['min_lfc']:g}" if sm.get("min_lfc") else "") + ".")
    for o in ops:
        if o["op"] == "genesets":
            if o.get("method", "gsea") == "gsea":
                s.append(f"Gene-set enrichment was tested by pre-ranked GSEA (Subramanian et al. 2005; weighted "
                         f"running sum, {o.get('n_perm', 1000)} gene-set permutations, sets of {o.get('min_size', 15)}"
                         f"-{o.get('max_size', 500)} genes) against {Path(str(o.get('gmt'))).name}, BH-adjusted.")
            else:
                s.append(f"Over-representation of the differentially expressed genes in the sets of "
                         f"{Path(str(o.get('gmt'))).name} was tested with the hypergeometric test against the genes "
                         "tested, BH-adjusted.")
    return " ".join(s)


def find_count_files(data_dir):
    """The count files in a folder (recognized by content)."""
    from ..datafiles import data_files
    out = []
    for p in data_files(data_dir):
        r = sniff_format(p)
        if r and r.get("assay") == "bulkrna":
            out.append(p)
    return out


def replay(recipe, data_dir, store: ArtifactStore) -> BulkSession:
    if isinstance(recipe, (str, Path)):
        recipe = json.loads(Path(recipe).read_text())
    if "assays" in recipe:
        recipe = recipe["assays"]["bulkrna"]
    root = Path(data_dir)

    def resolve(n):
        return root / n
    s = BulkSession(store)
    for op in recipe["ops"]:
        kw = {k: v for k, v in op.items() if k != "op"}
        if op["op"] == "load":
            s.load(resolve=resolve, **kw)
        elif op["op"] == "genesets":
            s.genesets(resolve=resolve, **kw)
        else:
            getattr(s, op["op"])(**kw)
    return s
