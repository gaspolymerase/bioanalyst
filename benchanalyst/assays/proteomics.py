"""Proteomics from search-engine results: protein-group tables from MaxQuant, DIA-NN, FragPipe and Spectronaut (the
search itself stays with the engine), filtered, log-transformed, normalized, characterized for missing values,
optionally imputed (with a sensitivity check), and tested with the shared moderated linear models (omics_de.py).

Every operation is recorded in `ops` (replay without the model) and every number stored (prot/...).

Readers (recognized by content, omics_detect.py)
------------------------------------------------
- MaxQuant proteinGroups.txt: LFQ intensity (MaxLFQ, default when present), Intensity, iBAQ, or TMT "Reporter
  intensity corrected <channel> <plex>"; flags Reverse / Potential contaminant / Only identified by site; peptide
  counts (Razor + unique peptides). Zeros are missing values.
- DIA-NN: report.pg_matrix.tsv (MaxLFQ), report.tsv and report.parquet (long; precursors at Q.Value <= 0.01 and
  PG.Q.Value <= 0.01, PG.MaxLFQ per run and protein group; peptides = distinct stripped sequences).
- FragPipe combined_protein.tsv: "<sample> MaxLFQ Intensity" when present, else "<sample> Intensity".
- Spectronaut protein reports: long (R.FileName / R.Condition + R.Replicate, PG.ProteinGroups, PG.Quantity) or wide
  ("[1] <run>.PG.Quantity"); "Filtered" and NaN are missing.
- A generic proteins x samples matrix.

Processing choices (stated in the results and the methods text)
---------------------------------------------------------------
- Filtering: contaminants (CON__, Cont_, contam_, "Potential contaminant"), decoys (REV__, rev_, "Reverse"),
  "only identified by site"; at least `min_valid` values in at least one group (default 2; or in every group, or in
  total); protein groups with one peptide flagged or removed (a setting).
- log2 transform (skipped, with a finding, when the values are already on a log scale).
- Normalization 'auto': none when the engine already normalized (MaxLFQ: MaxQuant LFQ intensity, DIA-NN, FragPipe
  MaxLFQ; Spectronaut's default cross-run normalization), else median centring. Median centring of MaxLFQ values is
  allowed but reported as normalizing twice.
- Missing values: missingness against intensity (Spearman rho of a protein's missing fraction and its mean observed
  log2 intensity; strongly negative = missing not at random, i.e. below detection) and per group.
- Imputation is an explicit choice: none (default; proteins are tested on their observed values, with per-protein
  residual df), down-shifted normal (Perseus: per sample, mean - 1.8 SD, width 0.3 SD of its observed values, fixed
  seed) or kNN (k = 5 proteins). With imputation, DE is rerun without it and hits that depend on imputed values are
  flagged.
- TMT: a reference channel (pool/ref/bridge, or the one named) -> log2 ratio to it within each plex; several plexes
  without one -> each protein centred within its plex (then the overall mean added back).
- DE: limma-trend (moderated t with the prior variance following the mean intensity), BH FDR, log2 FC with 95% CI.
"""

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
from .bulkrna import (_batched, _r, _read_text_table, _sig, review_payload, run_genesets, sample_table,
                      store_design)
from .omics_detect import sniff_format

FORMATS = ("maxquant", "diann_pg_matrix", "diann_report", "fragpipe", "spectronaut", "matrix")
IMPUTE = ("none", "downshift", "knn")
NORMALIZE = ("auto", "median", "quantile", "none")
CONTAMINANT_PCT = 10.0       # contaminant share of a sample's intensity above this: a finding
KERATIN_PCT = 5.0            # keratins alone
FEW_IDS = 0.7                # a sample with fewer than 0.7 x the median identifications
MISS_GROUP_PP = 10.0         # groups differing by more than 10 percentage points in missing values (and p < 0.05)
TABLES = ("de", "proteins", "intensities", "qc", "missingness", "gsea", "ora")
CONTAM = re.compile(r"(?:^|;)(?:CON__|Cont_|contam_|CONT_)", re.I)
DECOY = re.compile(r"(?:^|;)(?:REV__|rev_|DECOY_|decoy_)")
# skin and dust keratins (the usual contamination); simple-epithelial keratins (KRT8, KRT18, KRT19...) are real cell
# proteins of many lysates and are not counted
KERATIN = re.compile(r"^(KRT1|KRT2|KRT5|KRT9|KRT10|KRT14|KRT16)$", re.I)
KERATIN_ENTRY = r"(?:K2C1|K22E|K2C5|K1C9|K1C10|K1C14|K1C16)_HUMAN"
PROTEASE = r"(?:TRYP_PIG|TRY1_BOVIN|TRY2_BOVIN|TRYP_BOVIN|LYSC_LYSEN|(?:CON__|Cont_)P0076[01])"  # trypsin, Lys-C
REFERENCE = re.compile(r"(^|[_\- ])(ref|reference|pool|pooled|bridge|norm|ir)([_\- ]|\d|$)", re.I)

DATA_QUALITY.update({
    "proteomics.contaminants_high": ("contaminant", "keratin", "contamination"),
    "proteomics.few_identifications": ("identification", "identified", "fewer proteins", "few proteins", "ids"),
    "proteomics.missing_by_group": ("missing", "missingness", "confounded"),
    "proteomics.already_log": ("log", "transformed", "log-transformed", "log2"),
    "proteomics.normalized_twice": ("normaliz", "normalis", "twice", "maxlfq"),
    "proteomics.technical_replicates_possible": ("technical", "replicate", "repeat", "run", "injection"),
})


class ProtError(ValueError):
    pass


def _run_name(col):
    s = Path(str(col).replace("\\", "/")).name
    s = re.sub(r"\.(raw|d|mzml|mzxml|wiff2?|dia|htrms)$", "", s, flags=re.I)
    return s


def _missing(df):
    v = df.apply(pd.to_numeric, errors="coerce")
    return v.where(v > 0)


def _flag(series):
    return series.fillna("").astype(str).str.strip().eq("+")


# ====================================================================== readers
def read_protein_table(path, fmt=None, quantity=None):
    """-> {"intensities": proteins x samples (NaN = missing), "annot": per protein, "format", "quantity",
    "engine_normalized", "plex": {sample: plex} (TMT), "channels": {sample: channel}}."""
    p = Path(path)
    info = sniff_format(p) or {}
    fmt = fmt or info.get("format")
    if fmt not in FORMATS:
        raise ProtError(f"{p.name} is not a recognized protein table ({info.get('why') or 'unknown format'})")
    out = {"format": fmt, "file": p.name, "plex": {}, "channels": {}, "engine_normalized": False}
    if fmt == "maxquant":
        df = pd.read_csv(p, sep="\t", low_memory=False)
        ids = df["Majority protein IDs"] if "Majority protein IDs" in df else df["Protein IDs"]
        prefixes = [("LFQ intensity ", "LFQ intensity", True), ("Reporter intensity corrected ", "Reporter intensity "
                    "corrected", False), ("Intensity ", "Intensity", False), ("iBAQ ", "iBAQ", False)]
        if quantity:
            prefixes = [x for x in prefixes if x[1].lower() == str(quantity).lower()] or prefixes
        cols, qname, norm = [], None, False
        for pre, nm, nrm in prefixes:
            cols = [c for c in df.columns if c.startswith(pre) and not c.startswith(pre + "count")
                    and not c.startswith("Intensity L") and not c.startswith("Intensity H")]
            if cols:
                qname, norm = nm, nrm
                break
        if not cols:
            raise ProtError(f"{p.name}: no LFQ intensity / Intensity / iBAQ / Reporter intensity columns")
        X = _missing(df[cols])
        if qname == "Reporter intensity corrected":
            samples = []
            for c in cols:
                rest = c[len("Reporter intensity corrected "):].strip()
                m = re.match(r"^(\d+)\s*(.*)$", rest)
                ch, plex = (m.group(1), m.group(2).strip() or "plex1") if m else (rest, "plex1")
                nm = f"{plex}_{ch}" if m and m.group(2).strip() else f"ch{ch}"
                samples.append(nm)
                out["plex"][nm], out["channels"][nm] = plex, ch
            X.columns = samples
        else:
            X.columns = [c[len(qname) + 1:].strip() for c in cols]
        gene = df["Gene names"].astype(str) if "Gene names" in df else ids.astype(str).str.split(";").str[0]
        cont = _flag(df["Potential contaminant"]) if "Potential contaminant" in df else (
            _flag(df["Contaminant"]) if "Contaminant" in df else ids.astype(str).str.contains(CONTAM))
        ann = pd.DataFrame({"protein_ids": ids.astype(str), "gene": gene.replace("nan", ""),
                            # the group's every protein, as the table's Protein IDs column (sheets ask for it by name)
                            "all_protein_ids": (df["Protein IDs"] if "Protein IDs" in df else ids).astype(str),
                            "description": df["Protein names"].astype(str) if "Protein names" in df else "",
                            "peptides": pd.to_numeric(df.get("Razor + unique peptides", df.get("Peptides")),
                                                      errors="coerce"),
                            "contaminant": cont | ids.astype(str).str.contains(CONTAM),
                            "decoy": (_flag(df["Reverse"]) if "Reverse" in df else False) |
                            ids.astype(str).str.contains(DECOY),
                            "only_by_site": _flag(df["Only identified by site"]) if "Only identified by site" in df
                            else False,
                            "names": df["Fasta headers"].astype(str) if "Fasta headers" in df else "",
                            "organism": df["Species"].astype(str) if "Species" in df else ""})
        out.update(quantity=qname, engine_normalized=norm)
    elif fmt == "diann_pg_matrix":
        df = pd.read_csv(p, sep="\t")
        meta = [c for c in ("Protein.Group", "Protein.Ids", "Protein.Names", "Genes", "First.Protein.Description",
                            "N.Sequences", "N.Proteotypic.Sequences") if c in df.columns]
        cols = [c for c in df.columns if c not in meta]
        X = _missing(df[cols])
        X.columns = [_run_name(c) for c in cols]
        pg = df["Protein.Group"].astype(str)
        ann = pd.DataFrame({"protein_ids": pg, "gene": df.get("Genes", pg).astype(str).replace("nan", ""),
                            "description": df.get("First.Protein.Description", "").astype(str) if
                            "First.Protein.Description" in df else "",
                            "peptides": pd.to_numeric(df["N.Sequences"], errors="coerce") if "N.Sequences" in df
                            else np.nan,
                            "contaminant": pg.str.contains(CONTAM), "decoy": pg.str.contains(DECOY),
                            "only_by_site": False,
                            "names": df["Protein.Names"].astype(str) if "Protein.Names" in df else ""})
        out.update(quantity="MaxLFQ (DIA-NN)", engine_normalized=True)
    elif fmt == "diann_report":
        want = ["Run", "Protein.Group", "Protein.Ids", "Genes", "PG.MaxLFQ", "PG.Normalised", "PG.Quantity", "Q.Value",
                "PG.Q.Value", "Stripped.Sequence", "Decoy", "Protein.Names"]
        if p.suffix.lower() == ".parquet":
            import pyarrow.parquet as pq
            have = pq.read_schema(p).names
            df = pq.read_table(p, columns=[c for c in want if c in have]).to_pandas()
        else:
            hdr = pd.read_csv(p, sep="\t", nrows=0).columns
            df = pd.read_csv(p, sep="\t", usecols=[c for c in want if c in hdr], low_memory=False)
        n0 = len(df)
        for q in ("Q.Value", "PG.Q.Value"):
            if q in df:
                df = df[df[q] <= 0.01]
        if "Decoy" in df:
            df = df[df["Decoy"].fillna(0).astype(float) == 0]
        qcol = next((c for c in ("PG.MaxLFQ", "PG.Normalised", "PG.Quantity") if c in df), None)
        if qcol is None:
            raise ProtError(f"{p.name}: no PG.MaxLFQ / PG.Normalised / PG.Quantity column")
        df["run"] = df["Run"].astype(str).map(_run_name)
        X = df.pivot_table(index="Protein.Group", columns="run", values=qcol, aggfunc="first")
        X = X.where(X > 0)
        X.index = X.index.astype(str)
        X.columns.name = None
        first = df.drop_duplicates("Protein.Group").set_index("Protein.Group").reindex(X.index)
        pep = df.groupby("Protein.Group")["Stripped.Sequence"].nunique().reindex(X.index) if "Stripped.Sequence" in df \
            else pd.Series(np.nan, index=X.index)
        pg = pd.Series(X.index, index=X.index)
        ann = pd.DataFrame({"protein_ids": pg, "gene": first["Genes"].astype(str).replace("nan", "") if "Genes" in first
                            else "", "description": first["Protein.Names"].astype(str) if "Protein.Names" in first
                            else "", "peptides": pep, "contaminant": pg.str.contains(CONTAM),
                            "decoy": pg.str.contains(DECOY), "only_by_site": False}, index=X.index)
        X = X.reset_index(drop=True)
        ann = ann.reset_index(drop=True)
        out.update(quantity=qcol, engine_normalized=qcol in ("PG.MaxLFQ", "PG.Normalised"),
                   precursor_filter={"rows": n0, "kept": len(df)})
    elif fmt == "fragpipe":
        df = pd.read_csv(p, sep="\t", low_memory=False)
        lfq = [c for c in df.columns if c.endswith(" MaxLFQ Intensity") and not c.endswith(("Unique MaxLFQ Intensity",
                                                                                           "Total MaxLFQ Intensity"))]
        raw = [c for c in df.columns if c.endswith(" Intensity") and not re.search(
            r"(MaxLFQ|Unique|Total|Razor) Intensity$", c)]
        use_lfq = bool(lfq) and str(quantity or "maxlfq").lower() != "intensity"
        cols = lfq if use_lfq else raw
        if not cols:
            raise ProtError(f"{p.name}: no '<sample> Intensity' or '<sample> MaxLFQ Intensity' columns")
        X = _missing(df[cols])
        X.columns = [c.rsplit(" MaxLFQ Intensity", 1)[0] if use_lfq else c.rsplit(" Intensity", 1)[0] for c in cols]
        prot = df["Protein"].astype(str)
        ann = pd.DataFrame({"protein_ids": df["Protein ID"].astype(str), "gene": df.get("Gene", "").astype(str).replace(
            "nan", "") if "Gene" in df else "", "description": df.get("Description", "").astype(str) if "Description"
            in df else "", "peptides": pd.to_numeric(df.get("Combined Total Peptides", df.get("Total Peptides")),
                                                     errors="coerce"),
            "contaminant": prot.str.contains(CONTAM), "decoy": prot.str.contains(DECOY), "only_by_site": False,
            "organism": df["Organism"].astype(str) if "Organism" in df else ""})
        out.update(quantity="MaxLFQ Intensity" if use_lfq else "Intensity", engine_normalized=use_lfq)
    elif fmt == "spectronaut":
        df = _read_text_table(p, low_memory=False)
        idc = next((c for c in ("PG.ProteinGroups", "PG.ProteinAccessions", "PG.ProteinGroup") if c in df.columns), None)
        if idc is None:
            raise ProtError(f"{p.name}: no PG.ProteinGroups / PG.ProteinAccessions column")
        if "PG.Quantity" in df.columns:                                   # long
            if "R.FileName" in df.columns:
                df["run"] = df["R.FileName"].astype(str).map(_run_name)
            elif {"R.Condition", "R.Replicate"} <= set(df.columns):
                df["run"] = df["R.Condition"].astype(str) + "_" + df["R.Replicate"].astype(str)
            else:
                raise ProtError(f"{p.name}: long report without R.FileName or R.Condition/R.Replicate")
            df["q"] = pd.to_numeric(df["PG.Quantity"], errors="coerce")
            X = df.pivot_table(index=idc, columns="run", values="q", aggfunc="first")
            X.columns.name = None
            meta = df.drop_duplicates(idc).set_index(idc).reindex(X.index)
            ids = pd.Series(X.index.astype(str), index=X.index)
            gene = meta["PG.Genes"].astype(str) if "PG.Genes" in meta else pd.Series("", index=X.index)
            X = X.where(X > 0).reset_index(drop=True)
            ids, gene = ids.reset_index(drop=True), gene.reset_index(drop=True)
        else:                                                              # wide
            cols = [c for c in df.columns if c.endswith("PG.Quantity")]
            X = _missing(df[cols])
            X.columns = [_run_name(re.sub(r"^\[\d+\]\s*", "", c).rsplit(".PG.Quantity", 1)[0]) for c in cols]
            ids = df[idc].astype(str)
            gene = df["PG.Genes"].astype(str) if "PG.Genes" in df else pd.Series("", index=df.index)
        ann = pd.DataFrame({"protein_ids": ids, "gene": gene.replace("nan", ""), "description": "",
                            "peptides": np.nan, "contaminant": ids.str.contains(CONTAM), "decoy": ids.str.contains(DECOY),
                            "only_by_site": False})
        out.update(quantity="PG.Quantity (Spectronaut)", engine_normalized=True)
    else:                                                                  # generic matrix
        df = _read_text_table(p) if p.suffix.lower() not in (".xlsx", ".xls") else pd.read_excel(p)
        df = df.set_index(df.columns[0])
        num = df.apply(pd.to_numeric, errors="coerce")
        samples = [c for c in df.columns if num[c].notna().mean() > 0.5 or (df[c].astype(str).str.lower().isin(
            ["nan", "na", ""]) | num[c].notna()).all()]
        X = num[samples].where(num[samples] != 0).reset_index(drop=True)
        ids = pd.Series(df.index.astype(str))
        gcol = next((c for c in df.columns if str(c).lower() in ("gene", "genes", "gene names", "gene_name", "symbol")),
                    None)
        ann = pd.DataFrame({"protein_ids": ids, "gene": df[gcol].astype(str).to_numpy() if gcol else "",
                            "description": "", "peptides": np.nan, "contaminant": ids.str.contains(CONTAM),
                            "decoy": ids.str.contains(DECOY), "only_by_site": False})
        out.update(quantity="matrix values", engine_normalized=False)
    X = X.reset_index(drop=True)
    ann = ann.reset_index(drop=True)
    ann["genes"] = ann["gene"].fillna("").astype(str).replace("nan", "")      # every gene name of the group
    ann["gene"] = ann["gene"].fillna("").astype(str).str.split(";").str[0]
    ann["label"] = [g if g else str(i).split(";")[0] for g, i in zip(ann["gene"], ann["protein_ids"])]
    if "all_protein_ids" not in ann:
        ann["all_protein_ids"] = ann["protein_ids"]
    text = [" ".join(str(x) for x in row if isinstance(x, str)) for row in zip(
        ann["protein_ids"], ann["description"], ann.get("names", pd.Series("", index=ann.index)))]
    ann["species"] = [_species(t, o) for t, o in zip(text, ann.get("organism", pd.Series("", index=ann.index)))]
    out.update(intensities=X, annot=ann)
    return out


def _species(ids, organism=""):
    """The species of a protein group from UniProt entry names (_HUMAN, _YEAST, _ECOLI, _MOUSE) or the organism;
    'mixed' when the group holds proteins of several species (excluded from per-species benchmarks)."""
    s = str(ids).upper()
    found = {name for tag, name in (("_HUMAN", "human"), ("_YEAS", "yeast"), ("_ECOL", "ecoli"), ("_MOUSE", "mouse"))
             if tag in s}
    if len(found) == 1:
        return found.pop()
    if len(found) > 1:
        return "mixed"
    o = str(organism or "").lower()
    if ";" in o and len({x.strip() for x in o.split(";") if x.strip()}) > 1:
        return "mixed"
    if "sapiens" in o:
        return "human"
    if "cerevisiae" in o:
        return "yeast"
    if "coli" in o:
        return "ecoli"
    if "musculus" in o:
        return "mouse"
    return ""


# ====================================================================== session
class ProtSession:
    def __init__(self, store: ArtifactStore):
        self.store = store
        self.ops: list[dict] = []
        self.raw: pd.DataFrame | None = None        # proteins x samples, raw scale (NaN missing)
        self.annot: pd.DataFrame | None = None
        self.fmt = None
        self.quantity = None
        self.engine_normalized = False
        self.plex: dict = {}
        self.channels: dict = {}
        self.sheet = None
        self.keep = None                            # mask after filter
        self.log2: pd.DataFrame | None = None       # after transform + normalization (+ TMT handling), NaN missing
        self.imputed: pd.DataFrame | None = None    # log2 with imputed values (or None: no imputation)
        self.impute_info = {"method": "none"}
        self.process_info = None
        self.miss_info = None
        self.qc_info = None
        self.de_runs: dict = {}
        self.gs_runs: dict = {}
        self.load_findings: list = []
        self.filter_findings: list = []
        self.process_findings: list = []
        self.qc_findings: list = []
        self.test_findings: list = []

    def _record(self, op, **kw):
        self.ops.append({"op": op, **{k: v for k, v in kw.items() if v is not None}})

    def recipe(self):
        return {"ops": self.ops}

    def sample_names(self):
        return [] if self.raw is None else list(self.raw.columns)

    def _need(self):
        if self.raw is None:
            raise ProtError("call prot_load first")
        return self.raw

    def _add_test_finding(self, f):
        self.test_findings = [x for x in self.test_findings if not (x.code == f.code and x.samples == f.samples)] + [f]

    def _sample_info(self, conditions=None):
        return sample_table(self.sheet, conditions)

    # -------------------------------------------------------------- load
    def load(self, file, resolve, quantity=None, sample_map=None, sample_sheet=None, replicate_of=None,
             technical=None):
        """replicate_of: a sheet column (or {run: sample}) naming each run's biological sample: technical runs are
        averaged on the log2 scale per biological sample (omics_reps.py); technical is what the recipe recorded."""
        self._record("load", file=file, quantity=quantity, sample_map=sample_map, sample_sheet=sample_sheet,
                     replicate_of=replicate_of or None)
        r = read_protein_table(resolve(file), quantity=quantity)
        X, ann = r["intensities"], r["annot"]
        if sample_map:
            X = X.rename(columns={k: str(v) for k, v in sample_map.items()})
            r["plex"] = {sample_map.get(k, k): v for k, v in r["plex"].items()}
            r["channels"] = {sample_map.get(k, k): v for k, v in r["channels"].items()}
        X.columns = [str(c) for c in X.columns]
        if X.columns.duplicated().any():
            raise ProtError(f"duplicate sample names {sorted(set(X.columns[X.columns.duplicated()]))}; give sample_map")
        self.raw, self.annot, self.fmt, self.quantity = X, ann, r["format"], r["quantity"]
        self.engine_normalized, self.plex, self.channels = r["engine_normalized"], r["plex"], r["channels"]
        if sample_sheet:
            sh = _read_text_table(resolve(sample_sheet), dtype=str)
            key = next((c for c in sh.columns if str(c).lower() in ("sample", "sample_id", "run", "name", "file",
                                                                  "channel")), sh.columns[0])
            self.sheet = sh.set_index(key)
            self.sheet.index = self.sheet.index.astype(str)
        F, tech = [], None
        if replicate_of:                         # technical runs averaged per biological sample (log2 scale)
            X, tech = self._collapse_technical(X, r, replicate_of)
            self.raw = X
        else:
            from .omics_reps import hint_message, technical_hint
            hint = technical_hint(list(X.columns), self.sheet)
            if hint:
                F.append(Finding("proteomics.technical_replicates_possible", "warn", hint_message(hint, "prot_load"),
                                 sorted({x for g in hint["groups"].values() for x in g})[:40], hint))
        samples = list(X.columns)
        real = ~(ann["contaminant"] | ann["decoy"])
        ids = X[real.to_numpy()].notna().sum(axis=0)
        tot = X.sum(0, skipna=True)
        # the digestion enzyme's own peptides (trypsin, Lys-C autolysis) are on contaminant lists but say nothing about
        # the sample's cleanliness: reported apart
        text = ann["protein_ids"].astype(str) + " " + ann.get("names", pd.Series("", index=ann.index)).fillna("").astype(str)
        protease = text.str.contains(PROTEASE, regex=True, na=False) & ann["contaminant"].astype(bool)
        cont_pct = 100 * X[(ann["contaminant"].astype(bool) & ~protease).to_numpy()].sum(0, skipna=True) / \
            tot.replace(0, np.nan)
        prot_pct = 100 * X[protease.to_numpy()].sum(0, skipna=True) / tot.replace(0, np.nan)
        ker = ann["gene"].str.split(";").str[0].str.upper().str.replace(r"^CON__", "", regex=True).str.match(KERATIN) \
            | ann["protein_ids"].astype(str).str.contains(KERATIN_ENTRY, regex=True, na=False) \
            | ann.get("names", pd.Series("", index=ann.index)).fillna("").astype(str).str.contains(
                KERATIN_ENTRY, regex=True, na=False)
        ker = ker.fillna(False).astype(bool)
        ker_pct = 100 * X[ker.to_numpy()].sum(0, skipna=True) / tot.replace(0, np.nan)
        med_ids = float(np.median(ids)) if len(ids) else 0
        few = [s for s in samples if ids[s] < FEW_IDS * med_ids]
        for s in few:
            F.append(Finding("proteomics.few_identifications", "warn",
                             f"{s} has {int(ids[s])} quantified protein groups against a median of {int(med_ids)} "
                             f"(< {FEW_IDS:g} x): a failed injection, less material or a chromatography problem. Its "
                             "missing values are technical, not biological; check the run before testing, and consider "
                             "excluding it.", [s], {"n_ids": int(ids[s]), "median": med_ids}))
        hi_c = [s for s in samples if cont_pct[s] > CONTAMINANT_PCT]
        hi_k = [s for s in samples if ker_pct[s] > KERATIN_PCT]
        for s in sorted(set(hi_c) | set(hi_k)):
            F.append(Finding("proteomics.contaminants_high", "warn",
                             f"{s}: contaminants are {cont_pct[s]:.1f}% of the intensity (keratins {ker_pct[s]:.1f}%; "
                             f"limits {CONTAMINANT_PCT:g}% / {KERATIN_PCT:g}%): skin/dust keratin or another "
                             "contamination in the sample prep. Contaminants are filtered out, but the sample's real "
                             "proteins were measured with less depth; check the prep.", [s],
                             {"contaminant_pct": _r(cont_pct[s], 2), "keratin_pct": _r(ker_pct[s], 2)}))
        hi_p = [s for s in samples if prot_pct[s] > CONTAMINANT_PCT]
        if hi_p:
            F.append(Finding("proteomics.protease_high", "info",
                             f"The digestion enzyme (trypsin/Lys-C autolysis peptides) is {float(np.nanmedian(prot_pct)):.1f}% "
                             f"of the intensity (median; up to {float(np.nanmax(prot_pct)):.1f}%): a high enzyme-to-protein "
                             "ratio or little sample. Filtered out with the contaminants.", hi_p,
                             {"protease_pct": {x: _r(prot_pct[x], 2) for x in hi_p}}))
        vals = X.to_numpy(float)
        finite = vals[np.isfinite(vals)]
        log_like = finite.size > 0 and float(np.nanmax(finite)) < 50
        if log_like:
            F.append(Finding("proteomics.already_log", "warn",
                             f"The intensities look already log-transformed (largest value {float(np.nanmax(finite)):.3g}; "
                             "raw intensities run to 1e6-1e11). They will not be log-transformed again; if the table "
                             "was also normalized, say so (do not normalize twice).", [],
                             {"max": _r(float(np.nanmax(finite)), 3)}))
        if r["plex"]:
            plexes = sorted(set(r["plex"].values()))
            refs = [s for s in samples if REFERENCE.search(s)]
            if len(plexes) > 1 and not refs:
                F.append(Finding("proteomics.tmt_no_reference", "info",
                                 f"{len(plexes)} TMT plexes and no reference channel named: proteins are centred within "
                                 "each plex before comparing (a pooled reference channel in every plex is the better "
                                 "design).", [], {"plexes": plexes}))
        self.load_findings = F
        prov = {"tool": "prot_load", "file": r["file"], "format": r["format"], "quantity": r["quantity"]}
        with _batched(self.store):
            self.store.number("prot/load/n_protein_groups", len(X), "", "protein groups in the table", prov)
            self.store.number("prot/load/n_contaminants", int(ann["contaminant"].sum()), "", "contaminant groups", prov)
            self.store.number("prot/load/n_decoys", int(ann["decoy"].sum()), "", "decoy (reverse) groups", prov)
            self.store.number("prot/load/n_samples", len(samples), "", "samples", prov)
            for s in samples:
                c = clean_id_part(s)
                self.store.number(f"prot/{c}/n_ids", float(ids[s]), "", f"protein groups quantified in {s}", prov)
                self.store.number(f"prot/{c}/contaminant_pct", float(np.nan_to_num(cont_pct[s])), "%",
                                  f"contaminant share of {s}'s intensity", prov)
            self.store.text("prot/load/format", r["format"], "protein table format", prov)
            if tech:
                self.store.number("prot/load/n_runs", tech["runs"], "", "runs before technical replicates were "
                                  "averaged", prov)
                for b, runs in tech["groups"].items():
                    self.store.number(f"prot/{clean_id_part(b)}/n_runs", len(runs), "",
                                      f"technical runs averaged into {b}", prov)
        return {**({"technical_replicates": tech} if tech else {}), "format": r["format"], "quantity": r["quantity"], "engine_normalized": r["engine_normalized"],
                "protein_groups": len(X), "samples": samples, "contaminants": int(ann["contaminant"].sum()),
                "decoys": int(ann["decoy"].sum()), "only_by_site": int(ann["only_by_site"].sum()),
                "single_peptide_groups": int((ann["peptides"] == 1).sum()) if ann["peptides"].notna().any() else None,
                "ids_per_sample": {s: int(ids[s]) for s in samples},
                "contaminant_pct": {s: _r(cont_pct[s], 2) for s in samples},
                "tmt": ({"plexes": sorted(set(r["plex"].values())), "reference_like": [s for s in samples
                                                                                      if REFERENCE.search(s)]}
                        if r["plex"] else None),
                "species": ann["species"].value_counts().to_dict() if (ann["species"] != "").any() else None,
                "ids": {"n_ids": "prot/<sample>/n_ids", "contaminant_pct": "prot/<sample>/contaminant_pct"},
                "findings": [f.to_dict() for f in F]}

    def _collapse_technical(self, X, r, replicate_of):
        """Mean of the observed log2 intensities of each biological sample's runs (kept on the raw scale as 2^mean so
        prot_process's log2 gives that mean; values already on a log scale are averaged as they are)."""
        from .omics_reps import ReplicateError, collapse_sheet, groups_of, replicate_map
        try:
            m = replicate_map(list(X.columns), self.sheet, replicate_of)
        except ReplicateError as e:
            raise ProtError(str(e)) from None
        grp = groups_of(m)
        if self.plex:
            for b, runs in grp.items():
                if len({self.plex.get(x) for x in runs}) > 1:
                    raise ProtError(f"the runs of {b} ({', '.join(runs)}) are in different TMT plexes; average "
                                    "them only within a plex")
        vals = X.to_numpy(float)
        finite = vals[np.isfinite(vals)]
        already_log = finite.size > 0 and float(np.nanmax(finite)) < 50
        with np.errstate(divide="ignore", invalid="ignore"):
            L = X if already_log else np.log2(X.where(X > 0))
            means = pd.DataFrame({b: L[runs].mean(axis=1, skipna=True) for b, runs in grp.items()}, index=X.index)
        out = means if already_log else np.exp2(means)
        self.plex = {b: self.plex.get(runs[0]) for b, runs in grp.items()} if self.plex else self.plex
        self.channels = {b: self.channels.get(runs[0]) for b, runs in grp.items()} if self.channels else self.channels
        col = replicate_of if isinstance(replicate_of, str) else None
        left_out = []
        if self.sheet is not None:
            hit = next((c for c in self.sheet.columns if str(c).strip().lower() == str(col or "").strip().lower()),
                       None)
            self.sheet, left_out = collapse_sheet(self.sheet, m, hit)
        ids_run = X.notna().sum(axis=0)
        tech = {"runs": len(m), "samples": len(grp), "combined": "mean of the observed log2 intensities per "
                "biological sample", "from": f"sample sheet column {col}" if col else "replicate_of mapping",
                "groups": {b: list(rs) for b, rs in grp.items()},
                "ids_per_run": {x: int(ids_run[x]) for x in m}, "run_level_columns_left_out": left_out}
        self.ops[-1]["technical"] = {"runs": len(m), "samples": len(grp), "from": tech["from"],
                                     "max_runs": max(len(v) for v in grp.values())}
        return out, tech

    def fill_genes(self, file, resolve):
        """Gene names for the groups the loaded table gives none for, from another protein table of the same search
        (e.g. the DIA-NN pg_matrix's Genes column), matched by protein group ID (then by its first protein ID).
        Fills gene, genes and label (which fell back to the first ID); returns how many groups were filled."""
        if self.annot is None:
            raise ProtError("call prot_load first")
        r = read_protein_table(resolve(file))
        src = r["annot"]
        have = src["genes"].astype(str) != ""
        if not have.any():
            raise ProtError(f"{Path(str(file)).name} has no gene names either")
        by_group = dict(zip(src.loc[have, "protein_ids"].astype(str), src.loc[have, "genes"].astype(str)))
        by_first = {}
        for ids, g in zip(src.loc[have, "protein_ids"].astype(str), src.loc[have, "genes"].astype(str)):
            by_first.setdefault(ids.split(";")[0], g)
        a = self.annot
        empty = a["genes"].astype(str) == ""
        filled = 0
        for i in a.index[empty]:
            pid = str(a.at[i, "protein_ids"])
            g = by_group.get(pid) or by_first.get(pid.split(";")[0])
            if g:
                a.at[i, "genes"], a.at[i, "gene"], a.at[i, "label"] = g, g.split(";")[0], g.split(";")[0]
                filled += 1
        self._record("fill_genes", file=file)
        info = {"file": Path(str(file)).name, "filled": filled, "without_gene_before": int(empty.sum()),
                "groups": len(a)}
        self.load_findings = [f for f in self.load_findings if f.code != "proteomics.genes_from_other_table"] + [
            Finding("proteomics.genes_from_other_table", "info",
                    f"The protein table gives no gene name for {int(empty.sum())} of {len(a)} groups; {filled} were "
                    f"taken from {info['file']} by protein group ID (labels and the genes column use them).", [],
                    info)]
        return info

    # -------------------------------------------------------------- filter
    def filter(self, contaminants=True, decoys=True, only_by_site=True, min_valid=2, min_valid_mode="any_group",
               single_peptide="flag", group_field=None, conditions=None, excluded=()):
        X = self._need()
        if min_valid_mode not in ("any_group", "all_groups", "total"):
            raise ProtError("min_valid_mode is any_group, all_groups or total")
        if single_peptide not in ("flag", "filter"):
            raise ProtError("single_peptide is flag or filter")
        self._record("filter", contaminants=contaminants, decoys=decoys, only_by_site=only_by_site, min_valid=min_valid,
                     min_valid_mode=min_valid_mode, single_peptide=single_peptide, group_field=group_field,
                     conditions=conditions if group_field else None, excluded=list(excluded or ()))
        ann = self.annot
        use = [s for s in X.columns if s not in set(excluded or ())]
        keep = pd.Series(True, index=X.index)
        steps = {}
        for flag, col in ((contaminants, "contaminant"), (decoys, "decoy"), (only_by_site, "only_by_site")):
            if flag:
                hit = ann[col].astype(bool) & keep
                steps[col] = int(hit.sum())
                keep &= ~ann[col].astype(bool)
        valid = X[use].notna()
        if group_field:
            info = self._sample_info(conditions)
            if group_field not in info.columns:
                raise ProtError(f"no field {group_field!r} in the sample information; fields: {list(info.columns)}")
            groups = {s: info.at[s, group_field] for s in use if s in info.index and isinstance(info.at[s, group_field], str)}
            per = pd.DataFrame({g: valid[[s for s in groups if groups[s] == g]].sum(axis=1)
                                for g in sorted(set(groups.values()))})
            ok = (per >= min_valid).any(axis=1) if min_valid_mode == "any_group" else (
                (per >= min_valid).all(axis=1) if min_valid_mode == "all_groups" else valid.sum(axis=1) >= min_valid)
        else:
            ok = valid.sum(axis=1) >= min_valid
            min_valid_mode = "total"
        steps["too_few_values"] = int((keep & ~ok).sum())
        keep &= ok
        single = (ann["peptides"] == 1) & keep
        F = []
        if ann["peptides"].notna().any() and single.sum():
            if single_peptide == "filter":
                keep &= ~single
                steps["single_peptide"] = int(single.sum())
            F.append(Finding("proteomics.single_peptide", "info",
                             f"{int(single.sum())} protein groups rest on one peptide; "
                             + ("they were removed (setting: filter)." if single_peptide == "filter" else
                                "they are kept and marked in the table (single_peptide = True); hits among them deserve "
                                "a second look."), [], {"n": int(single.sum()), "mode": single_peptide}))
        self.keep = keep
        self.filter_findings = F
        prov = {"tool": "prot_filter"}
        with _batched(self.store):
            self.store.number("prot/filter/n_kept", int(keep.sum()), "", "protein groups kept", prov)
            for k, v in steps.items():
                self.store.number(f"prot/filter/removed_{k}", v, "", f"protein groups removed: {k}", prov)
        return {"kept": int(keep.sum()), "of": len(keep), "removed": steps,
                "rule": f">= {min_valid} valid values " + {"any_group": "in at least one group", "all_groups":
                                                            "in every group", "total": "in total"}[min_valid_mode],
                "single_peptide_groups": int(single.sum()), "findings": [f.to_dict() for f in F],
                "ids": {"kept": "prot/filter/n_kept"}}

    # -------------------------------------------------------------- transform, normalize, TMT
    def process(self, normalization="auto", log_transform=True, reference_channel=None, excluded=()):
        X = self._need()
        if normalization not in NORMALIZE:
            raise ProtError(f"normalization is one of {NORMALIZE}")
        self._record("process", normalization=normalization, log_transform=log_transform,
                     reference_channel=reference_channel, excluded=list(excluded or ()))
        keep = self.keep if self.keep is not None else pd.Series(True, index=X.index)
        use = [s for s in X.columns if s not in set(excluded or ())]
        Y = X.loc[keep.to_numpy(), use].astype(float)
        finite = Y.to_numpy()[np.isfinite(Y.to_numpy())]
        already = finite.size > 0 and float(np.nanmax(finite)) < 50
        F, notes = [], []
        if already:
            notes.append("values already on a log scale: not transformed")
        elif log_transform:
            Y = np.log2(Y)
            notes.append("log2 transformed")
        tmt = None
        if self.plex:
            plex = {s: self.plex.get(s, "plex1") for s in use}
            if reference_channel not in (None, "", []):
                rc = [str(x) for x in (reference_channel if isinstance(reference_channel, list) else [reference_channel])]
                refs = [s for s in use if s in rc or str(self.channels.get(s)) in rc]
            else:
                refs = [s for s in use if REFERENCE.search(s)]
            if refs:
                for pl in sorted(set(plex.values())):
                    members = [s for s in use if plex[s] == pl]
                    ref = next((r for r in refs if plex[r] == pl), None)
                    if ref is None:
                        continue
                    Y[members] = Y[members].sub(Y[ref], axis=0)
                Y = Y.drop(columns=[r for r in refs if r in Y.columns])
                tmt = f"log2 ratio to the reference channel within each plex ({', '.join(refs)}); reference dropped"
            elif len(set(plex.values())) > 1:
                gm = Y.mean(axis=1)
                for pl in sorted(set(plex.values())):
                    members = [s for s in use if plex[s] == pl]
                    Y[members] = Y[members].sub(Y[members].mean(axis=1), axis=0).add(gm, axis=0)
                tmt = "each protein centred within its plex, overall mean added back (no reference channel)"
            if tmt:
                notes.append(tmt)
        meth = normalization
        if normalization == "auto":
            meth = "none" if self.engine_normalized or tmt and "ratio" in tmt else "median"
        if meth == "median":
            med = Y.median(axis=0)
            Y = Y.sub(med, axis=1).add(float(med.mean()))
            notes.append("median-centred per sample")
            if self.engine_normalized:
                F.append(Finding("proteomics.normalized_twice", "warn",
                                 f"The values ({self.quantity}) were already normalized by the search engine and were "
                                 "median-centred again: normalizing twice. With MaxLFQ it usually changes little; say "
                                 "so in the report, or use normalization='auto'/'none'.", [], {"quantity": self.quantity}))
        elif meth == "quantile":
            from . import omics_de as ode
            Y = pd.DataFrame(ode.normalize_quantiles(Y.to_numpy(dtype=float)), index=Y.index, columns=Y.columns)
            notes.append("quantile-normalized (limma normalizeQuantiles)")
        else:
            notes.append("not normalized" + (" (the engine already normalized: " + str(self.quantity) + ")"
                                             if self.engine_normalized else ""))
        self.log2 = Y
        self.imputed = None
        self.impute_info = {"method": "none"}
        self.process_findings = F
        self.process_info = {"normalization": meth, "notes": notes, "tmt": tmt, "already_log": already}
        prov = {"tool": "prot_process", "normalization": meth}
        tab = Y.copy()
        tab.insert(0, "protein", self.annot.loc[Y.index, "protein_ids"].to_numpy())
        tab.insert(1, "label", self.annot.loc[Y.index, "label"].to_numpy())
        with _batched(self.store):
            med = Y.median(axis=0)
            for s in Y.columns:
                self.store.number(f"prot/{clean_id_part(s)}/median_log2", float(med[s]), "log2",
                                  f"median log2 intensity of {s} after processing", prov)
            self.store.table("prot/expr/log2", tab, "log2 intensities after filtering and normalization (missing empty)",
                             prov)
        return {"steps": notes, "normalization": meth, "proteins": len(Y), "samples": list(Y.columns),
                "median_log2": {s: _r(med[s], 3) for s in Y.columns}, "findings": [f.to_dict() for f in F],
                "ids": {"median": "prot/<sample>/median_log2", "table": "prot/expr/log2"}}

    def _need_log(self):
        if self.log2 is None:
            raise ProtError("call prot_process first (log transform and normalization)")
        return self.log2

    # -------------------------------------------------------------- QC and missingness
    def qc(self, conditions=None, excluded=()):
        Y = self._need_log()
        self._record("qc", conditions=conditions, excluded=list(excluded or ()))
        samples = list(Y.columns)
        n = len(samples)
        comp = Y.dropna()
        F = []
        if len(comp) >= 10 and n > 1:
            Z = comp.to_numpy(float)
            R = np.corrcoef(Z.T)
            med = np.array([np.median(np.delete(R[i], i)) for i in range(n)])
            mad = stats.median_abs_deviation(med, scale="normal") if n > 2 else 0
            z = (med - np.median(med)) / mad if mad > 0 else np.zeros(n)
            Xp = Z.T - Z.T.mean(axis=0)
            U, S, _ = np.linalg.svd(Xp, full_matrices=False)
            pcs = U * S
            var_pct = 100 * S ** 2 / max(float((S ** 2).sum()), 1e-12)
        else:
            R, med, z = np.eye(n), np.ones(n), np.zeros(n)
            pcs, var_pct = np.zeros((n, 2)), np.zeros(2)
        outl = [samples[i] for i in range(n) if n >= 4 and z[i] < -3 and med[i] < 0.99]
        for s in outl:
            i = samples.index(s)
            F.append(Finding("proteomics.outlier_sample", "warn",
                             f"{s} correlates less with the other samples (median r {med[i]:.3f}, robust z {z[i]:.1f}) "
                             "on the proteins quantified everywhere. Check the run before testing.", [s],
                             {"median_correlation": _r(med[i], 4), "z": _r(z[i], 2)}))
        for i in range(n):
            for j in range(i + 1, n):
                if R[i, j] >= 0.9999:
                    F.append(Finding("proteomics.duplicate_samples", "warn",
                                     f"{samples[i]} and {samples[j]} are almost identical (r = {R[i, j]:.5f}): the same "
                                     "run exported twice?", [samples[i], samples[j]], {"r": _r(R[i, j], 6)}))
        miss_pct = 100 * Y.isna().mean(axis=0)
        self.qc_findings = F
        self.qc_info = {"outliers": outl, "pc_pct": var_pct[:3].tolist()}
        pca = pd.DataFrame({"sample": samples, "PC1": pcs[:, 0], "PC2": pcs[:, 1] if pcs.shape[1] > 1 else 0.0})
        ids = self.raw.loc[Y.index, samples].notna().sum(axis=0) if set(samples) <= set(self.raw.columns) else Y.notna().sum(axis=0)
        tab = pd.DataFrame({"sample": samples, "n_ids": [int(ids.get(s, Y[s].notna().sum())) for s in samples],
                            "missing_pct": miss_pct.to_numpy(), "median_correlation": med, "correlation_z": z,
                            "outlier": [s in outl for s in samples]})
        prov = {"tool": "prot_qc"}
        with _batched(self.store):
            for k in range(min(2, len(var_pct))):
                self.store.number(f"prot/qc/pc{k + 1}_pct", float(var_pct[k]), "%", f"variance explained by PC{k + 1}",
                                  prov)
            for s in samples:
                self.store.number(f"prot/{clean_id_part(s)}/missing_pct", float(miss_pct[s]), "%",
                                  f"missing values in {s} (kept proteins)", prov)
            self.store.number("prot/qc/n_complete", len(comp), "", "proteins quantified in every sample", prov)
            self.store.table("prot/qc/pca", pca, "PCA of log2 intensities (proteins without missing values)", prov)
            self.store.table("prot/qc/correlation", pd.DataFrame(R, index=samples, columns=samples).rename_axis(
                "sample").reset_index(), "sample-sample Pearson correlation (complete proteins)", prov)
            self.store.table("prot/qc/samples", tab, "per-sample QC", prov)
        return {"complete_proteins": len(comp), "pca_variance_pct": [_r(x, 2) for x in var_pct[:2]],
                "samples": tab.round(4).to_dict("records")[:60], "outliers": outl,
                "findings": [f.to_dict() for f in F],
                "ids": {"pca": "prot/qc/pca", "missing": "prot/<sample>/missing_pct", "pc_pct": "prot/qc/pc1_pct"}}

    def missingness(self, group_field=None, conditions=None, excluded=()):
        Y = self._need_log()
        self._record("missingness", group_field=group_field, conditions=conditions if group_field else None,
                     excluded=list(excluded or ()))
        use = [s for s in Y.columns if s not in set(excluded or ())]
        Yu = Y[use]
        frac = Yu.isna().mean(axis=1)
        mean_obs = Yu.mean(axis=1)
        part = (frac > 0) & (frac < 1)
        rho, pval = (stats.spearmanr(mean_obs[part | (frac == 0)], frac[part | (frac == 0)])
                     if (part | (frac == 0)).sum() > 10 else (np.nan, np.nan))
        bins = pd.qcut(mean_obs.rank(method="first"), 4, labels=["Q1 (lowest)", "Q2", "Q3", "Q4 (highest)"]) \
            if mean_obs.notna().sum() >= 8 else None
        by_q = (100 * frac.groupby(bins, observed=False).mean()).round(2).to_dict() if bins is not None else {}
        kind = ("MNAR-like (missing values concentrate at low intensity: below the detection limit)"
                if np.isfinite(rho) and rho < -0.3 else
                "MAR-like (missingness does not follow intensity much)" if np.isfinite(rho) else "not assessed")
        F, per_group = [], None
        if group_field:
            info = self._sample_info(conditions)
            if group_field in info.columns:
                grp = {s: info.at[s, group_field] for s in use if s in info.index and isinstance(info.at[s, group_field], str)}
                mp = 100 * Yu.isna().mean(axis=0)
                per_group = {g: _r(float(np.mean([mp[s] for s in grp if grp[s] == g])), 2) for g in sorted(set(grp.values()))}
                gv = [[mp[s] for s in grp if grp[s] == g] for g in sorted(set(grp.values()))]
                if len(gv) >= 2 and all(len(v) >= 2 for v in gv):
                    p = stats.kruskal(*gv).pvalue if len(gv) > 2 else stats.ttest_ind(gv[0], gv[1], equal_var=False).pvalue
                    spread = max(per_group.values()) - min(per_group.values())
                    if spread > MISS_GROUP_PP and p < 0.05:
                        F.append(Finding("proteomics.missing_by_group", "warn",
                                         f"Missing values differ between the {group_field} groups ("
                                         + ", ".join(f"{g}: {v}%" for g, v in per_group.items())
                                         + f"; p = {p:.2g}): missingness is confounded with the comparison. Imputed or "
                                         "dropped values then differ by group and can create or hide differences; "
                                         "look for a technical cause (fewer identifications, a batch), and treat "
                                         "proteins missing in one group with care.", [], {"by_group": per_group,
                                                                                          "p": _r(p, 4)}))
                        self._add_test_finding(F[-1])
        self.miss_info = {"spearman_rho": _r(rho, 3), "kind": kind, "by_intensity_quartile": by_q,
                          "by_group": per_group, "missing_pct": _r(100 * float(Yu.isna().mean().mean()), 2)}
        tab = pd.DataFrame({"protein": self.annot.loc[Y.index, "label"].to_numpy(), "mean_log2": mean_obs.to_numpy(),
                            "missing_fraction": frac.to_numpy()})
        prov = {"tool": "prot_missingness"}
        with _batched(self.store):
            self.store.number("prot/missing/spearman_rho", float(np.nan_to_num(rho, nan=np.nan)), "",
                              "Spearman rho of missing fraction vs mean intensity", prov)
            self.store.number("prot/missing/pct", 100 * float(Yu.isna().mean().mean()), "%", "missing values overall",
                              prov)
            self.store.table("prot/missing/by_protein", tab, "missing fraction and mean log2 intensity per protein", prov)
        return {**self.miss_info, "findings": [f.to_dict() for f in F],
                "advice": ("down-shifted normal imputation models values below detection (MNAR); kNN suits MAR; or "
                           "no imputation (proteins tested on their observed values)"),
                "ids": {"rho": "prot/missing/spearman_rho", "pct": "prot/missing/pct"}}

    # -------------------------------------------------------------- imputation
    def impute(self, method="none", shift=1.8, width=0.3, k=5, seed=0):
        Y = self._need_log()
        if method not in IMPUTE:
            raise ProtError(f"method is one of {IMPUTE}")
        self._record("impute", method=method, shift=shift, width=width, k=k, seed=seed)
        if method == "none":
            self.imputed, self.impute_info = None, {"method": "none"}
            return {"method": "none", "note": "proteins are tested on their observed values (no imputation)"}
        miss = Y.isna()
        if method == "downshift":
            rng = np.random.default_rng(seed)
            Z = Y.copy()
            for s in Y.columns:
                obs = Y[s].dropna()
                mu, sd = float(obs.mean()), float(obs.std(ddof=1))
                m = miss[s].to_numpy()
                Z.loc[m, s] = rng.normal(mu - shift * sd, width * sd, int(m.sum()))
            how = f"down-shifted normal per sample (mean - {shift:g} SD, width {width:g} SD; seed {seed})"
        else:
            from sklearn.impute import KNNImputer
            ok = Y.notna().sum(axis=1) >= 1
            Z = Y.copy()
            Z.loc[ok] = KNNImputer(n_neighbors=int(k)).fit_transform(Y.loc[ok].to_numpy())
            how = f"kNN (k = {int(k)} most similar proteins)"
        self.imputed = Z
        self.impute_info = {"method": method, "how": how, "n_imputed": int(miss.to_numpy().sum()),
                            "pct_imputed": _r(100 * float(miss.to_numpy().mean()), 2)}
        self.store.number("prot/impute/n_imputed", int(miss.to_numpy().sum()), "", "values imputed",
                          {"tool": "prot_impute", "method": method})
        return {**self.impute_info, "ids": {"n_imputed": "prot/impute/n_imputed"},
                "note": "prot_de reruns the test without imputation and flags hits that depend on imputed values"}

    # -------------------------------------------------------------- DE
    def de(self, group_field, contrasts=None, covariates=None, block=None, levels=None, conditions=None, excluded=(),
           fdr=0.05, trend=True, min_obs=2, n_top=20, name=None):
        Y0 = self._need_log()
        self._record("de", group_field=group_field, contrasts=contrasts, covariates=covariates, block=block,
                     levels=levels, conditions=conditions, excluded=list(excluded or ()), fdr=fdr, trend=trend,
                     min_obs=min_obs, n_top=n_top, name=name)
        info = self._sample_info(conditions)
        excl = set(excluded or ())
        avail = [s for s in Y0.columns if s not in excl and s in info.index]
        if not avail:
            raise ProtError(f"no sample has conditions recorded; call record_conditions (samples {list(Y0.columns)[:12]})")
        design = ode.build_design(info.loc[avail], group_field, levels=levels, covariates=covariates or (), block=block)
        prov0 = {"tool": "prot_de", "design": design.describe(), "imputation": self.impute_info["method"]}
        store_design(self.store, "prot", design, info)
        from .omics_design import design_risks, design_terms
        F_design = []
        if design.estimable:
            for rk in design_risks(design, info.loc[avail]):
                f = Finding(f"proteomics.{rk['kind']}", rk["severity"], rk["message"], [rk["field"]], rk["evidence"])
                self._add_test_finding(f)
                F_design.append(f)
        if not design.estimable:
            msg = "; ".join(p["message"] for p in design.problems if p["kind"] in ("not_estimable", "no_residual_df"))
            f = Finding("proteomics.design_not_estimable", "block",
                        f"Differential abundance was not tested: {msg}. A confounded batch cannot be corrected; report "
                        "the comparison as not testable.", [], {"design": design.to_dict()})
            self._add_test_finding(f)
            self.store.text("prot/de/status", "not tested: design not estimable", "DE status", prov0)
            return {"tested": False, "design": design.to_dict(), "reason": f.message, "findings": [f.to_dict()]}
        pairs = ode.parse_contrasts(contrasts, design.levels)
        samples = design.samples
        n_per = pd.Series(design.groups).value_counts().to_dict()
        Yobs = Y0[samples]
        Yimp = self.imputed[samples] if self.imputed is not None else None
        labels = self.annot.loc[Yobs.index, "label"].to_numpy()
        feats = self.annot.loc[Yobs.index, "protein_ids"].to_numpy()
        D = design.X
        F, out = [], []
        todo = []
        for b, a in pairs:
            key = clean_id_part(name if name and len(pairs) == 1 else f"{b}_vs_{a}")
            small = {g: n_per.get(g, 0) for g in (b, a) if n_per.get(g, 0) < ode.MIN_REPLICATES}
            if small:
                f = Finding("proteomics.too_few_replicates", "block",
                            f"{b} vs {a} was not tested: {', '.join(f'{g} has {k}' for g, k in small.items())} "
                            f"sample(s); a test needs at least {ode.MIN_REPLICATES} biological replicates per group.",
                            [key], {"n_per_group": {b: n_per.get(b, 0), a: n_per.get(a, 0)}})
                self._add_test_finding(f)
                F.append(f)
                self.de_runs[key] = {"tested": False, "b": b, "a": a, "reason": f.message}
                self.store.text(f"prot/de/{key}/status", "not tested: fewer than 3 replicates per group", "DE status",
                                prov0)
                out.append({"contrast": f"{b} vs {a}", "tested": False, "reason": f.message})
                continue
            c = design.contrast(b, a)
            vif = ode.variance_inflation(design, c)
            if vif >= ode.NEAR_CONFOUNDED_VIF and (design.covariates or design.block):
                f = Finding("proteomics.batch_nearly_confounded", "warn",
                            f"In {b} vs {a}, the covariates are nearly confounded with {group_field}: standard errors "
                            f"inflated {math.sqrt(vif):.1f}-fold.", [key], {"variance_inflation": _r(vif, 3)})
                self._add_test_finding(f)
                F.append(f)
            todo.append((b, a, key, c))

        def run(Y):
            M = Y.to_numpy(float).copy()
            # a protein needs min_obs observed values in each compared group, else its contrast is not testable
            fit = ode.lm_fit(M, D)
            eb = ode.ebayes(fit, trend=trend)
            return fit, eb
        main_Y = Yimp if Yimp is not None else Yobs
        fit, eb = run(main_Y)
        fit0, eb0 = run(Yobs) if Yimp is not None else (fit, eb)
        for b, a, key, c in todo:
            sb = [s for s in samples if design.groups[s] == b]
            sa = [s for s in samples if design.groups[s] == a]
            nb_obs, na_obs = Yobs[sb].notna().sum(axis=1).to_numpy(), Yobs[sa].notna().sum(axis=1).to_numpy()
            res = ode.contrast_table(fit, eb, c)
            enough = (nb_obs >= min_obs) & (na_obs >= min_obs) if Yimp is None else np.ones(len(res), bool)
            res.loc[~enough, ["log2fc", "se", "ci_low", "ci_high", "t", "p"]] = np.nan
            res["fdr"] = ode.bh(res["p"].to_numpy())
            res.insert(0, "feature", feats)
            res.insert(1, "protein_ids", self.annot.loc[Yobs.index, "all_protein_ids"].to_numpy()
                       if "all_protein_ids" in self.annot else feats)
            res.insert(2, "label", labels)
            res[f"n_obs_{b}"], res[f"n_obs_{a}"] = nb_obs, na_obs
            pep = self.annot.loc[Yobs.index, "peptides"].to_numpy()
            res["single_peptide"] = pep == 1
            if "species" in self.annot and (self.annot["species"] != "").any():
                res["species"] = self.annot.loc[Yobs.index, "species"].to_numpy()
            if "genes" in self.annot:      # every gene name of the group (label keeps the first, else the first ID)
                res["genes"] = self.annot.loc[Yobs.index, "genes"].to_numpy()
            dependent = []
            if Yimp is not None:
                r0 = ode.contrast_table(fit0, eb0, c)
                ok0 = (nb_obs >= min_obs) & (na_obs >= min_obs)
                r0.loc[~ok0, ["p"]] = np.nan
                fdr0 = ode.bh(r0["p"].to_numpy())
                imp_frac = (Yobs[sb + sa].isna().sum(axis=1) / len(sb + sa)).to_numpy()
                res["imputed_fraction"] = imp_frac
                res["fdr_without_imputation"] = fdr0
                res["log2fc_without_imputation"] = r0["log2fc"].to_numpy()
                sig_i = res["fdr"].to_numpy() < fdr
                dep = sig_i & ~(np.nan_to_num(fdr0, nan=1.0) < fdr)
                res["depends_on_imputation"] = dep
                dependent = list(res.loc[dep, "label"])
                if dep.sum():
                    f = Finding("proteomics.imputation_driven_hits", "warn",
                                f"{int(dep.sum())} of {int(sig_i.sum())} proteins called at FDR < {fdr} in {b} vs {a} "
                                f"are significant only with imputed values ({', '.join(map(str, dependent[:8]))}"
                                f"{' ...' if len(dependent) > 8 else ''}): without imputation they are not (or cannot "
                                "be tested: too few observed values). Report them separately, as presence/absence "
                                "differences at best.", [key], {"n": int(dep.sum()), "proteins": dependent[:30],
                                                                "method": self.impute_info["method"]})
                    self._add_test_finding(f)
                    F.append(f)
            res = res.sort_values("p", na_position="last").reset_index(drop=True)
            sig = res[res["fdr"] < fdr]
            n_up, n_down = int((sig["log2fc"] > 0).sum()), int((sig["log2fc"] < 0).sum())
            base = f"prot/de/{key}"
            prov = {**prov0, "contrast": f"{b} vs {a}"}
            top = res.head(int(n_top))
            with _batched(self.store):
                self.store.number(f"{base}/n_tested", int(res["p"].notna().sum()), "", "proteins tested", prov)
                self.store.number(f"{base}/n_sig", len(sig), "", f"proteins with FDR < {fdr}", prov)
                self.store.number(f"{base}/fdr_threshold", fdr, "", "FDR at which proteins are called", prov)
                self.store.number(f"{base}/n_up", n_up, "", f"proteins up in {b}", prov)
                self.store.number(f"{base}/n_down", n_down, "", f"proteins down in {b}", prov)
                if Yimp is not None:
                    self.store.number(f"{base}/n_imputation_dependent", len(dependent), "",
                                      "hits significant only with imputed values", prov)
                for r in top.itertuples():
                    gid = f"{base}/{clean_id_part(r.label)}"
                    self.store.number(gid + "/log2fc", r.log2fc, "", f"log2FC of {r.label}, {b} over {a}", prov)
                    self.store.number(gid + "/ci_low", r.ci_low, "", f"95% CI low of {r.label}", prov)
                    self.store.number(gid + "/ci_high", r.ci_high, "", f"95% CI high of {r.label}", prov)
                    self.store.number(gid + "/p", r.p, "", f"p-value of {r.label}", prov)
                    self.store.number(gid + "/fdr", r.fdr, "", f"BH FDR of {r.label}", prov)
                self.store.text(f"{base}/status", "tested", "DE status", prov)
                self.store.table(f"{base}/table", res, f"differential abundance, {b} vs {a}", prov)
            self.de_runs[key] = {"tested": True, "b": b, "a": a, "table": res, "n_sig": len(sig), "fdr": fdr,
                                 "samples": samples, "design": design.to_dict(), "groups": design.groups,
                                 "method": "limma-trend" if trend else "limma"}
            out.append({"contrast": f"{b} vs {a} (log2FC > 0 = higher in {b})", "tested": True, "key": key,
                        "n_tested": int(res["p"].notna().sum()), "n_sig_fdr": len(sig), "n_up": n_up,
                        "n_down": n_down, "imputation_dependent": len(dependent) if Yimp is not None else None,
                        "top_proteins": [{"protein": r.label, "log2fc": _r(r.log2fc, 3),
                                          "ci": [_r(r.ci_low, 3), _r(r.ci_high, 3)], "p": _sig(r.p), "fdr": _sig(r.fdr)}
                                         for r in top.head(12).itertuples()],
                        "ids": {"protein": f"{base}/<protein>/log2fc|ci_low|ci_high|p|fdr",
                                "counts": f"{base}/n_sig|n_up|n_down|n_tested", "table": f"{base}/table"}})
        return {"tested": bool(todo), "method": ("limma-trend moderated t on log2 intensities" if trend else
                                                 "limma moderated t on log2 intensities")
                + (f", imputation {self.impute_info['how']} (sensitivity rerun without it)" if Yimp is not None else
                   f", no imputation (a protein needs >= {min_obs} observed values per compared group)") + ", BH FDR",
                "design": design.describe(), "samples_per_group": n_per, "prior_df": _r(eb.df_prior, 3),
                "contrasts": out, "findings": [f.to_dict() for f in F + F_design],
                **({"design_terms": design_terms(design)} if design.block or design.covariates else {}),
                **({"design_notes": [p["message"] for p in design.problems]} if design.problems else {})}

    # -------------------------------------------------------------- gene sets (by gene name)
    def genesets(self, gmt, de=None, method="gsea", fdr=0.05, direction=None, min_size=15, max_size=500, n_perm=1000,
                 seed=0, resolve=None):
        self._record("genesets", gmt=gmt, de=de, method=method, fdr=fdr, direction=direction, min_size=min_size,
                     max_size=max_size, n_perm=n_perm, seed=seed)
        run = self._de_run(de)
        sets = gs.read_gmt(resolve(gmt))
        res = run["table"].copy()
        res = res[res["label"].astype(str) != ""]
        rate, _ = gs.match_rate(res["label"].astype(str), sets)
        return run_genesets(self.store, "prot", run["key"], res.assign(_name=res["label"].astype(str)), sets, gmt,
                            method, fdr, direction, min_size, max_size, n_perm, seed, rate, self.gs_runs,
                            self._add_test_finding)

    def lookup(self, proteins, de=None, name=None):
        """Named proteins in the DE results (omics_lookup.py): the stored row, or why there is none (removed by
        prot_filter, too few observed values, not found). Stores prot/de/<result>/<protein>/... and prot/lookup/<name>."""
        from .omics_lookup import prot_rows, store_lookup
        try:
            df = prot_rows(self, proteins, de=de)
        except ValueError as e:
            raise ProtError(str(e)) from None
        self._record("lookup", proteins=list(proteins) if isinstance(proteins, (list, tuple)) else proteins, de=de,
                     name=name)
        return store_lookup(self.store, "prot", df, name, "prot_lookup", _batched)

    def _de_run(self, de):
        tested = {k: r for k, r in self.de_runs.items() if r.get("tested")}
        if not tested:
            raise ProtError("no tested result; run prot_de first")
        if de is None:
            k = list(tested)[-1]
        else:
            want = clean_id_part(de).lower()
            hits = [k for k in tested if k.lower() == want]
            if not hits:
                raise ProtError(f"no DE result {de!r}; results: {list(tested)}")
            k = hits[-1]
        return {**tested[k], "key": k}

    # -------------------------------------------------------------- tables / verify / review
    def table(self, what, de=None):
        if what not in TABLES:
            raise ProtError(f"what is one of {TABLES}")
        if what == "de":
            return self._de_run(de)["table"]
        if what == "proteins":
            a = self.annot.copy()
            a["kept"] = self.keep.to_numpy() if self.keep is not None else True
            return a
        if what == "intensities":
            Y = self.imputed if self.imputed is not None else self._need_log()
            t = Y.copy()
            t.insert(0, "protein", self.annot.loc[Y.index, "protein_ids"].to_numpy())
            t.insert(1, "label", self.annot.loc[Y.index, "label"].to_numpy())
            return t
        for what_, aid in (("qc", "prot/qc/samples"), ("missingness", "prot/missing/by_protein")):
            if what == what_:
                a = self.store.get(aid)
                if a is None:
                    raise ProtError(f"call prot_{'qc' if what == 'qc' else 'missingness'} first")
                return pd.read_csv(self.store.run_dir / a.path)
        runs = [v for v in self.gs_runs.values() if v["method"] == what]
        if not runs:
            raise ProtError(f"no {what.upper()} result; run prot_genesets first")
        return runs[-1]["table"]

    def all_findings(self):
        return (list(self.load_findings) + list(self.filter_findings) + list(self.process_findings)
                + list(self.qc_findings) + list(self.test_findings))

    def verify(self, ws=None):
        out = self.all_findings()
        excl = set((getattr(ws, "excluded", None) or {}).keys())
        if excl:
            for k, r in self.de_runs.items():
                bad = sorted(set(r.get("samples") or []) & excl)
                if bad:
                    out.append(Finding("proteomics.excluded_sample_used", "warn",
                                       f"The result {k} includes excluded sample(s) {', '.join(bad)}; run prot_de again.",
                                       bad, {"result": k}))
        if self.raw is not None and self.keep is None:
            out.append(Finding("proteomics.not_filtered", "warn", "prot_filter was not run: contaminants and decoys are "
                               "still in the results.", [], {}))
        return out

    def review_payload(self):
        qc = None
        a = self.store.get("prot/qc/samples")
        if a is not None:
            qc = pd.read_csv(self.store.run_dir / a.path)
        pca = None
        a = self.store.get("prot/qc/pca")
        if a is not None:
            pca = pd.read_csv(self.store.run_dir / a.path)
        p = review_payload("proteomics", self, qc, pca)
        p["imputation"] = self.impute_info.get("method")
        p["normalization"] = (self.process_info or {}).get("normalization")
        return p


# ====================================================================== benchmark helper (LFQbench-style)
def species_ratios(table, expected, fdr=0.05, min_abs_lfc=None):
    """For a mixed-proteome benchmark: per species the median and IQR of the measured log2 FC against the expected
    one, and the share called at FDR < fdr (and |log2 FC| > min_abs_lfc when given; on the constant species: the
    false-positive rate)."""
    out = {}
    for sp, exp in expected.items():
        t = table[(table["species"] == sp) & table["log2fc"].notna()]
        if not len(t):
            continue
        called = t["fdr"] < fdr
        if min_abs_lfc:
            called &= t["log2fc"].abs() > min_abs_lfc
        out[sp] = {"n": len(t), "expected_log2fc": exp, "median_log2fc": _r(float(t["log2fc"].median()), 4),
                   "iqr": [_r(float(t["log2fc"].quantile(0.25)), 4), _r(float(t["log2fc"].quantile(0.75)), 4)],
                   "median_abs_error": _r(float((t["log2fc"] - exp).abs().median()), 4),
                   "called_pct": _r(100 * float(called.mean()), 3)}
    return out


# ====================================================================== methods and replay
def methods_text(recipe):
    ops = (recipe or {}).get("ops", [])
    s = []
    ld = next((o for o in ops if o["op"] == "load"), None)
    if ld:
        s.append(f"Protein-group quantities were read from {ld.get('file')}" + (f" ({ld['quantity']})" if
                                                                              ld.get("quantity") else "") + ".")
        tq = ld.get("technical")
        if tq:
            s.append(f"Technical replicates ({tq['runs']} runs of {tq['samples']} biological samples, from the "
                     f"{tq['from']}) were averaged per biological sample (mean of the observed log2 intensities) "
                     "before analysis; the biological sample is the unit of replication.")
    fl = next((o for o in reversed(ops) if o["op"] == "filter"), None)
    if fl:
        rm = [w for w, k in (("contaminants", "contaminants"), ("decoys", "decoys"),
                             ("protein groups only identified by site", "only_by_site")) if fl.get(k, True)]
        mode = {"any_group": "in at least one group", "all_groups": "in every group", "total": "in total"}[
            fl.get("min_valid_mode", "any_group") if fl.get("group_field") else "total"]
        s.append(f"{', '.join(rm).capitalize()} were removed and protein groups with at least {fl.get('min_valid', 2)} "
                 f"valid values {mode} were kept"
                 + ("; groups identified by one peptide were removed" if fl.get("single_peptide") == "filter" else
                    "; groups identified by one peptide were kept and flagged") + ".")
    pr = next((o for o in reversed(ops) if o["op"] == "process"), None)
    if pr:
        norm = pr.get("normalization", "auto")
        s.append("Intensities were log2-transformed and "
                 + ({"median": "median-centred per sample", "none": "not further normalized",
                     "quantile": "quantile-normalized across samples (limma normalizeQuantiles; missing values kept)",
                     "auto": "normalized by median centring unless the search engine had already normalized them "
                             "(MaxLFQ), in which case they were left as they were"}[norm])
                 + (f"; TMT channels were expressed relative to the reference channel {pr['reference_channel']}"
                    if pr.get("reference_channel") else "") + ".")
    mi = next((o for o in reversed(ops) if o["op"] == "missingness"), None)
    if mi:
        s.append("Missing values were characterized by the Spearman correlation of each protein's missing fraction "
                 "with its mean intensity (missing not at random when strongly negative)"
                 + (f" and compared between {mi['group_field']} groups" if mi.get("group_field") else "") + ".")
    im = next((o for o in reversed(ops) if o["op"] == "impute"), None)
    if im and im.get("method", "none") != "none":
        s.append(("Missing values were imputed from a down-shifted normal distribution per sample (Perseus-style; "
                  f"shift {im.get('shift', 1.8)} SD, width {im.get('width', 0.3)} SD, seed {im.get('seed', 0)})"
                  if im["method"] == "downshift" else f"Missing values were imputed by k-nearest neighbours "
                  f"(k = {im.get('k', 5)})")
                 + "; the test was repeated without imputation and hits significant only with imputed values were "
                 "flagged.")
    elif any(o["op"] == "de" for o in ops):
        s.append("Missing values were not imputed: each protein was tested on its observed values (at least "
                 f"{next((o.get('min_obs', 2) for o in ops if o['op'] == 'de'), 2)} per compared group).")
    for o in ops:
        if o["op"] == "de":
            cov = list(o.get("covariates") or []) + ([o["block"]] if o.get("block") else [])
            s.append(f"Differential abundance was tested with limma{'-trend' if o.get('trend', True) else ''} "
                     f"(Ritchie et al. 2015; moderated t, Smyth 2004) with design ~ 0 + {o.get('group_field')}"
                     + (f" + {' + '.join(cov)}" if cov else "")
                     + f"; p-values were BH-adjusted and proteins at FDR < {o.get('fdr', 0.05)} called significant; "
                     "log2 fold changes are given with 95% confidence intervals."
                     + (f" {o['block']} was a blocking factor (an additive fixed effect, samples compared within "
                        f"each {o['block']})." if o.get("block") else ""))
    if any(o["op"] == "lookup" for o in ops):
        s.append("Named proteins were read from the stored DE tables (matched by UniProt accession, gene name or "
                 "HGNC alias); proteins without a test result are reported with the reason (filter, too few "
                 "observed values).")
    for o in ops:
        if o["op"] == "genesets":
            s.append(f"Gene-set analysis ({'pre-ranked GSEA' if o.get('method', 'gsea') == 'gsea' else 'ORA'}) used "
                     f"{Path(str(o.get('gmt'))).name} and gene names.")
    return " ".join(s)


def find_protein_files(data_dir):
    from ..datafiles import data_files
    return [p for p in data_files(data_dir) if (sniff_format(p) or {}).get("assay") == "proteomics"]


def replay(recipe, data_dir, store: ArtifactStore) -> ProtSession:
    if isinstance(recipe, (str, Path)):
        recipe = json.loads(Path(recipe).read_text())
    if "assays" in recipe:
        recipe = recipe["assays"]["proteomics"]
    root = Path(data_dir)

    def resolve(n):
        return root / n
    s = ProtSession(store)
    for op in recipe["ops"]:
        kw = {k: v for k, v in op.items() if k != "op"}
        if op["op"] in ("load", "genesets", "fill_genes"):
            getattr(s, op["op"])(resolve=resolve, **kw)
        else:
            getattr(s, op["op"])(**kw)
    return s
