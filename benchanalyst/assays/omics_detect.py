"""Which omics file is this: bulk RNA-seq count tables and proteomics search-engine outputs, recognized by content
(the first lines, the column names), never by the file name alone.

    sniff_format(path) -> {"assay": "bulkrna" | "proteomics" | None, "format": ..., "why": ..., ...} or None
    folder_omics(folder) -> "bulkrna" | "proteomics" | None

Bulk RNA-seq formats: featureCounts (`# Program:featureCounts`, Geneid Chr Start End Strand Length ...), STAR
ReadsPerGene.out.tab (N_unmapped / N_multimapping / N_noFeature / N_ambiguous, then 3 count columns), Salmon quant.sf
(Name Length EffectiveLength TPM NumReads), kallisto abundance.tsv (target_id length eff_length est_counts tpm) and
abundance.h5, RSEM *.genes.results / *.isoforms.results, nf-core/rnaseq merged tables (gene_id gene_name samples...),
a generic genes x samples matrix. Support files: GTF/GFF3 and two-column tx2gene tables, featureCounts .summary, GMT
gene sets (assay None: they are not samples).

Proteomics formats: MaxQuant proteinGroups.txt, DIA-NN report.pg_matrix.tsv / report.tsv / report.parquet, FragPipe
combined_protein.tsv, Spectronaut protein reports (long or wide), a generic proteins x samples matrix.
"""

import re
from pathlib import Path

UNIPROT = re.compile(r"^(?:sp\||tr\|)?([OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9](?:[A-Z][A-Z0-9]{2}[0-9]){1,2})(?:-\d+)?"
                     r"(?:\|.*)?$")
ENSEMBL_GENE = re.compile(r"^ENS[A-Z]*G\d{6,}(?:\.\d+)?(?:_PAR_Y)?$")
TEXT_SUFFIXES = {".txt", ".tsv", ".csv", ".tab", ".sf", ".results", ".gtf", ".gff", ".gff3", ".gmt", ".counts"}


def _head(p, n=6):
    try:
        import gzip
        op = gzip.open if str(p).endswith(".gz") else open
        with op(p, "rt", errors="replace") as fh:
            out = []
            for _ in range(n):
                line = fh.readline()
                if not line:
                    break
                out.append(line.rstrip("\r\n"))
            return out
    except (OSError, UnicodeDecodeError):
        return []


def _split(line):
    if "\t" in line:
        return [c.strip().strip('"') for c in line.split("\t")]
    if "," in line:
        return [c.strip().strip('"') for c in line.split(",")]
    return line.split()


def _isnum(s):
    try:
        float(s)
        return True
    except (TypeError, ValueError):
        return s.strip().lower() in ("nan", "na", "", "filtered")


def featurecounts_sample(col):
    """A featureCounts column (a BAM path) as a sample name: the file name without .bam and STAR's suffixes."""
    s = Path(str(col)).name
    for suf in (".bam", ".sam", ".cram"):
        if s.lower().endswith(suf):
            s = s[: -len(suf)]
    s = re.sub(r"(Aligned\.sortedByCoord\.out|Aligned\.out|\.sorted|\.markdup|\.dedup|_sorted|\.Aligned)$", "", s)
    return s.rstrip("._") or str(col)


def _parquet_columns(p):
    try:
        import pyarrow.parquet as pq
        return list(pq.read_schema(p).names)
    except Exception:  # noqa: BLE001
        return []


def _h5_kallisto(p):
    try:
        import h5py
        with h5py.File(p, "r") as f:
            return "est_counts" in f and "aux" in f
    except Exception:  # noqa: BLE001
        return False


def sniff_format(p):
    p = Path(p)
    name = p.name.lower()
    suf = p.suffix.lower()
    if suf == ".h5":
        if _h5_kallisto(p):
            return {"assay": "bulkrna", "format": "kallisto_h5", "why": "kallisto abundance.h5 (estimated counts)",
                    "sample": _sample_from_path(p)}
        return None
    if suf == ".parquet":
        cols = _parquet_columns(p)
        if {"Run", "Protein.Group"} <= set(cols):
            return {"assay": "proteomics", "format": "diann_report", "why": "DIA-NN report (parquet)"}
        return None
    if suf == ".gmt":
        return {"assay": None, "format": "gmt", "why": "gene sets (GMT)", "role": "genesets"}
    if suf not in TEXT_SUFFIXES and not name.endswith((".txt.gz", ".tsv.gz", ".gtf.gz", ".gff3.gz")):
        return None
    lines = _head(p, 8)
    if not lines:
        return None
    first = lines[0]
    if suf in (".gtf", ".gff", ".gff3") or name.endswith((".gtf.gz", ".gff3.gz")) or first.startswith("##gff-version"):
        return {"assay": None, "format": "gff3" if ("gff3" in name or first.startswith("##gff-version 3")) else "gtf",
                "why": "gene annotation (GTF/GFF) for transcript-to-gene aggregation", "role": "annotation"}
    body = [ln for ln in lines if ln and not ln.startswith("#")]
    if first.startswith("# Program:featureCounts") or (body and _split(body[0])[:6] == ["Geneid", "Chr", "Start", "End",
                                                                                         "Strand", "Length"]):
        hdr = _split(body[0]) if body else []
        return {"assay": "bulkrna", "format": "featurecounts", "why": "featureCounts gene counts",
                "samples": [featurecounts_sample(c) for c in hdr[6:]]}
    if body and _split(body[0])[:1] == ["Status"] and len(body) > 1 and _split(body[1])[0] == "Assigned":
        return {"assay": None, "format": "featurecounts_summary", "why": "featureCounts assignment summary",
                "role": "summary"}
    if len(lines) >= 4 and [ln.split("\t")[0] for ln in lines[:4]] == ["N_unmapped", "N_multimapping", "N_noFeature",
                                                                        "N_ambiguous"]:
        return {"assay": "bulkrna", "format": "star", "why": "STAR ReadsPerGene.out.tab (gene counts, 3 strand columns)",
                "sample": _sample_from_path(p)}
    hdr = _split(body[0]) if body else []
    low = [h.lower() for h in hdr]
    if hdr[:5] == ["Name", "Length", "EffectiveLength", "TPM", "NumReads"]:
        return {"assay": "bulkrna", "format": "salmon", "why": "Salmon quant.sf (transcript estimated counts)",
                "sample": _sample_from_path(p)}
    if low[:5] == ["target_id", "length", "eff_length", "est_counts", "tpm"]:
        return {"assay": "bulkrna", "format": "kallisto_tsv", "why": "kallisto abundance.tsv (transcript estimated counts)",
                "sample": _sample_from_path(p)}
    if low[:2] == ["gene_id", "transcript_id(s)"] and "expected_count" in low:
        return {"assay": "bulkrna", "format": "rsem", "why": "RSEM gene results (expected counts)",
                "sample": _sample_from_path(p)}
    if low[:2] == ["transcript_id", "gene_id"] and "expected_count" in low:
        return {"assay": "bulkrna", "format": "rsem_isoforms", "why": "RSEM isoform results (expected counts)",
                "sample": _sample_from_path(p)}
    # proteomics
    if "Majority protein IDs" in hdr or ("Protein IDs" in hdr and any(h.startswith(("LFQ intensity", "Intensity", "iBAQ",
                                                                                   "Reporter intensity")) for h in hdr)):
        return {"assay": "proteomics", "format": "maxquant", "why": "MaxQuant proteinGroups table"}
    if hdr[:1] == ["Protein.Group"] and "Run" not in hdr and ({"Protein.Ids", "Protein.Names", "Genes"} & set(hdr)):
        return {"assay": "proteomics", "format": "diann_pg_matrix", "why": "DIA-NN protein-group matrix"}
    if {"Run", "Protein.Group"} <= set(hdr):
        return {"assay": "proteomics", "format": "diann_report", "why": "DIA-NN report (long)"}
    if "Protein ID" in hdr and ("Combined Spectral Count" in hdr or any(h.endswith(("MaxLFQ Intensity", " Intensity"))
                                                                       for h in hdr)) and "Protein" in hdr:
        return {"assay": "proteomics", "format": "fragpipe", "why": "FragPipe combined_protein table"}
    if any(h.startswith("PG.") for h in hdr) and (any(h.endswith("PG.Quantity") for h in hdr) or "PG.Quantity" in hdr):
        return {"assay": "proteomics", "format": "spectronaut", "why": "Spectronaut protein report"}
    # nf-core/rnaseq merged tables
    if low[:2] in (["gene_id", "gene_name"], ["gene_id", "transcript_id(s)"], ["gene_id", "transcript_id"]) and \
            len(hdr) > 2 and len(body) > 1 and all(_isnum(c) for c in _split(body[1])[2:]):
        kind = "tpm" if "tpm" in name else ("length_scaled" if "scaled" in name else "counts")
        return {"assay": "bulkrna", "format": "nfcore", "why": f"nf-core/rnaseq merged gene table ({kind})",
                "quantity": kind, "samples": hdr[2:]}
    # two-column transcript-to-gene table
    if 2 <= len(hdr) <= 4 and len(body) > 2 and all(not _isnum(c) for c in _split(body[1])[:2]) and (
            low[0] in ("tx", "txid", "transcript", "transcript_id", "target_id", "tx_id", "txname")
            or re.match(r"^(ENS[A-Z]*T\d|NM_|NR_|XM_|XR_)", _split(body[1])[0])):
        return {"assay": None, "format": "tx2gene", "why": "transcript-to-gene table", "role": "tx2gene"}
    # a generic features x samples matrix: an ID column, then numbers
    if len(body) >= 3 and len(hdr) >= 3:
        rows = [_split(ln) for ln in body[1:]]
        num_cols = [j for j in range(1, len(hdr)) if all(j < len(r) and _isnum(r[j]) for r in rows)]
        ids = [r[0] for r in rows if r]
        if len(num_cols) >= 2 and ids and not all(_isnum(i) for i in ids):
            if sum(bool(UNIPROT.match(i.split(";")[0])) for i in ids) >= len(ids) / 2:
                return {"assay": "proteomics", "format": "matrix", "why": "proteins x samples matrix (UniProt IDs)",
                        "samples": [hdr[j] for j in num_cols]}
            if p.suffix.lower() in (".csv", ".tsv", ".txt", ".counts") and _looks_like_genes(ids):
                return {"assay": "bulkrna", "format": "matrix", "why": "genes x samples matrix",
                        "samples": [hdr[j] for j in num_cols]}
    return None


def _looks_like_genes(ids):
    """Gene identifiers: Ensembl/FlyBase/WormBase IDs or symbol-like names (not well names, not sample names)."""
    gene_like = 0
    for i in ids:
        if ENSEMBL_GENE.match(i) or re.match(r"^(FBgn|WBGene|ENS[A-Z]*G|NM_|NR_|LOC\d)", i) or \
                re.match(r"^[A-Za-z][A-Za-z0-9\-\.]{1,15}$", i) and not re.match(r"^[A-P]\d{1,2}$", i):
            gene_like += 1
    return gene_like >= 0.8 * len(ids)


def _sample_from_path(p):
    """A per-sample quantification file's sample: its name before the tool's suffix, or its folder for fixed names
    (salmon/<sample>/quant.sf, kallisto/<sample>/abundance.tsv)."""
    p = Path(p)
    n = p.name
    for suf in ("ReadsPerGene.out.tab", ".genes.results", ".isoforms.results", "_quant.sf", ".quant.sf",
                "_abundance.tsv", ".abundance.tsv", "_abundance.h5", ".abundance.h5"):
        if n.endswith(suf) and len(n) > len(suf):
            return n[: -len(suf)].rstrip("._")
    if n in ("quant.sf", "abundance.tsv", "abundance.h5", "ReadsPerGene.out.tab"):
        return p.parent.name
    return p.stem


def folder_omics(folder, max_files=400):
    """'bulkrna' or 'proteomics' when the folder's data files are of that kind, else None (for the agent's prompt)."""
    from ..datafiles import data_files
    votes = {}
    for p in data_files(folder)[:max_files]:
        try:
            r = sniff_format(p)
        except Exception:  # noqa: BLE001
            r = None
        if r and r.get("assay"):
            votes[r["assay"]] = votes.get(r["assay"], 0) + 1
    return max(votes, key=votes.get) if votes else None
