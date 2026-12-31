"""Agent tools for proteomics search-engine outputs (registered with the shared @tool registry).

The session lives in ws.assays["proteomics"]; every number is stored as an artifact (prot/...).
"""

from .assays.proteomics import IMPUTE, NORMALIZE, TABLES, ProtError, ProtSession, find_protein_files
from .tools import ToolError, tool
from .tools_bulkrna import COLUMNS_DOC, COLUMNS_SCHEMA, _support, write_df


def _sess(ws) -> ProtSession:
    s = ws.assays.get("proteomics")
    if s is None:
        raise ToolError("call prot_load first")
    return s


def _run(ws, fn, *a, **kw):
    s = _sess(ws)
    before = {(f.code, tuple(f.samples), f.message) for f in s.all_findings()}
    try:
        res = fn(*a, **kw)
    except ProtError as e:
        raise ToolError(str(e)) from None
    new = [f for f in s.all_findings() if (f.code, tuple(f.samples), f.message) not in before]
    ws.findings.extend(new)
    if isinstance(res, dict):
        res["findings"] = [f.to_dict() | {"key": ws.findings.key(f)} for f in new]
    return res


@tool("Load a protein-group table from a search engine (the one in the data folder if not named), recognized by "
      "content: MaxQuant proteinGroups.txt (quantity: 'LFQ intensity' (default when present), 'Intensity', 'iBAQ' or "
      "TMT 'Reporter intensity corrected'), DIA-NN report.pg_matrix.tsv / report.tsv / report.parquet (precursors at "
      "q <= 0.01, PG.MaxLFQ), FragPipe combined_protein.tsv (MaxLFQ Intensity, else Intensity), Spectronaut protein "
      "reports (long or wide PG.Quantity), or a proteins x samples matrix. Zeros/'Filtered' are missing values. "
      "Reports identifications per sample, contaminant and keratin share, decoys, single-peptide groups, TMT plexes. "
      "Findings: a sample with far fewer identifications, high contaminant/keratin share, values already "
      "log-transformed. sample_sheet: CSV with sample and condition/batch columns (found when there is one). "
      "genes_from: another protein table of the same search (e.g. the DIA-NN pg_matrix) whose gene names fill the "
      "groups this table gives none for; used automatically when the table has no gene names at all and the folder "
      "holds such a table. replicate_of: the sheet column naming each run's biological sample (or {run: sample}) "
      "when runs are technical repeats (injections): they are averaged per biological sample (mean of the observed "
      "log2 intensities), which is then the sample; never group runs into cultures by their order.",
      {"file": {"type": "string"}, "quantity": {"type": "string"},
       "sample_sheet": {"type": "string"},
       "sample_map": {"type": "object", "additionalProperties": {"type": "string"}},
       "genes_from": {"type": "string", "description": "a protein table in the data folder with a Genes column"},
       "replicate_of": {"description": "sample-sheet column naming each run's biological sample, or {run: sample}: "
                                       "technical runs are averaged per biological sample"}})
def prot_load(ws, file=None, quantity=None, sample_sheet=None, sample_map=None, genes_from=None, replicate_of=None):
    if file:
        ws.data_path(file)
    else:
        cands = [str(p.relative_to(ws.data_dir)) for p in find_protein_files(ws.data_dir)]
        if not cands:
            raise ToolError("no protein table in the data folder (MaxQuant proteinGroups.txt, DIA-NN report / "
                            "pg_matrix, FragPipe combined_protein.tsv, Spectronaut report, proteins x samples matrix)")
        pref = [c for c in cands if c.endswith(("pg_matrix.tsv", "proteinGroups.txt", "combined_protein.tsv"))]
        file = (pref or cands)[0]
    if sample_sheet is None:
        sh = _support(ws, "sheet")
        if len(sh) == 1:
            sample_sheet = sh[0]
    s = ProtSession(ws.store)
    ws.assays["proteomics"] = s
    res = _run(ws, s.load, file, ws.data_path, quantity=quantity, sample_map=sample_map, sample_sheet=sample_sheet,
               replicate_of=replicate_of if isinstance(replicate_of, (str, dict)) and replicate_of else None)
    res["file"] = file
    if genes_from:
        ws.data_path(genes_from)
        res["genes_from"] = _run(ws, s.fill_genes, genes_from, ws.data_path)
    elif s.annot is not None and (s.annot["genes"].astype(str) == "").all():
        # no gene names at all: take them from another protein table of the folder that has them (a pg_matrix first)
        others = [str(p.relative_to(ws.data_dir)) for p in find_protein_files(ws.data_dir)
                  if str(p.relative_to(ws.data_dir)) != str(file)]
        for o in sorted(others, key=lambda x: not x.endswith("pg_matrix.tsv")):
            try:
                res["genes_from"] = _run(ws, s.fill_genes, o, ws.data_path)
                break
            except (ToolError, ProtError, ValueError, KeyError, OSError):
                continue
    if sample_sheet:
        res["sample_sheet_file"] = sample_sheet
    return res


@tool("Filter protein groups: remove contaminants (CON__/Cont_/contam_, 'Potential contaminant'), decoys (REV__, "
      "'Reverse') and 'only identified by site'; keep groups with >= min_valid values in at least one group "
      "(min_valid_mode 'any_group', default; 'all_groups'; 'total'); single_peptide 'flag' (default: kept, marked) or "
      "'filter' (removed). Give group_field for the per-group rule.",
      {"group_field": {"type": "string"}, "min_valid": {"type": "integer"},
       "min_valid_mode": {"type": "string", "enum": ["any_group", "all_groups", "total"]},
       "single_peptide": {"type": "string", "enum": ["flag", "filter"]},
       "contaminants": {"type": "boolean"}, "decoys": {"type": "boolean"}, "only_by_site": {"type": "boolean"}})
def prot_filter(ws, group_field=None, min_valid=2, min_valid_mode="any_group", single_peptide="flag", contaminants=True,
                decoys=True, only_by_site=True):
    s = _sess(ws)
    return _run(ws, s.filter, contaminants=contaminants, decoys=decoys, only_by_site=only_by_site,
                min_valid=min_valid, min_valid_mode=min_valid_mode, single_peptide=single_peptide,
                group_field=group_field, conditions=ws.conditions or None, excluded=list(ws.excluded))


@tool("log2-transform and normalize the kept protein groups. normalization 'auto' (default): none when the engine "
      "already normalized (MaxLFQ: MaxQuant LFQ intensity, DIA-NN, FragPipe MaxLFQ; Spectronaut), else median "
      "centring; 'median', 'quantile' (limma normalizeQuantiles) or 'none' to choose (median on MaxLFQ values is reported as normalizing twice). Values "
      "already on a log scale are not transformed again. TMT: with a reference channel (pool/ref/bridge names, or "
      "reference_channel = a channel number or sample names) each channel becomes a log2 ratio to its plex's "
      "reference; several plexes without one are centred within plex. Stores prot/expr/log2.",
      {"normalization": {"type": "string", "enum": list(NORMALIZE)},
       "reference_channel": {"description": "TMT reference: channel number (every plex) or sample names"}})
def prot_process(ws, normalization="auto", reference_channel=None):
    s = _sess(ws)
    return _run(ws, s.process, normalization=normalization, reference_channel=reference_channel,
                excluded=list(ws.excluded))


@tool("Sample QC after processing: quantified groups and % missing per sample, PCA and correlations on the proteins "
      "quantified in every sample, outliers (robust z of the median correlation < -3), near-identical samples. "
      "Stores prot/qc/pca, prot/qc/correlation, prot/qc/samples.")
def prot_qc(ws):
    s = _sess(ws)
    return _run(ws, s.qc, conditions=ws.conditions or None, excluded=list(ws.excluded))


@tool("Characterize missing values: Spearman rho of each protein's missing fraction against its mean intensity "
      "(strongly negative = missing not at random, below detection: MNAR), missing % by intensity quartile and, with "
      "group_field, by group (missingness confounded with group is a finding). Use it before choosing imputation.",
      {"group_field": {"type": "string"}})
def prot_missingness(ws, group_field=None):
    s = _sess(ws)
    return _run(ws, s.missingness, group_field=group_field, conditions=ws.conditions or None,
                excluded=list(ws.excluded))


@tool("Choose the imputation of missing values explicitly: 'none' (default: each protein tested on its observed "
      "values, >= 2 per group), 'downshift' (Perseus: per sample a normal at mean - 1.8 SD, width 0.3 SD; for MNAR) "
      "or 'knn' (k nearest proteins; for MAR). With imputation, prot_de reruns the test without it and flags hits "
      "that depend on imputed values.",
      {"method": {"type": "string", "enum": list(IMPUTE)}, "shift": {"type": "number"}, "width": {"type": "number"},
       "k": {"type": "integer"}}, ["method"])
def prot_impute(ws, method, shift=1.8, width=0.3, k=5):
    s = _sess(ws)
    return _run(ws, s.impute, method=method, shift=shift, width=width, k=k)


@tool("Differential abundance with the shared moderated linear models (limma-trend on log2 intensities): group_field "
      "is the main factor; contrasts 'B - A' / 'B vs A' / a list / 'all_pairs' (default: each group against the "
      "reference, control-like or named by reference); block and covariates are additive fixed effects (not limma "
      "duplicateCorrelation): block (the pairing unit: donor, mouse, passage, culture) is always a factor, samples "
      "compared within each level; a covariate with more than two numbers is one straight-line slope, so a pairing "
      "or batch written as numbers goes in block. Groups with fewer than 3 samples are not tested; a confounded design is refused. Without imputation a "
      "protein needs >= min_obs observed values in each compared group; the table has n_obs_<group> per protein and "
      "each top protein its n_obs [b, a]. Stores prot/de/<b>_vs_<a>/n_sig|n_up|n_down|"
      "n_tested (n_imputation_dependent), top proteins' log2fc, ci_low, ci_high, p, fdr, and the table.",
      {"group_field": {"type": "string"},
       "contrasts": {"description": "'B - A', 'B vs A', a list, or 'all_pairs'"},
       "covariates": {"type": "array", "items": {"type": "string"}}, "block": {"type": "string"},
       "reference": {"type": "string"}, "fdr": {"type": "number"}, "min_obs": {"type": "integer"},
       "name": {"type": "string"}}, ["group_field"])
def prot_de(ws, group_field, contrasts=None, covariates=None, block=None, reference=None, fdr=0.05, min_obs=2,
            name=None):
    s = _sess(ws)
    res = _run(ws, s.de, group_field=group_field, contrasts=contrasts, covariates=covariates, block=block,
               levels=[reference] if reference else None, conditions=ws.conditions or None,
               excluded=list(ws.excluded), fdr=fdr, min_obs=min_obs, name=name)
    return with_observations(s, res, min_obs)


def with_observations(s, res, min_obs):
    """Each top protein's observed values per group ([b, a]), and how many proteins were tested (and called) with
    fewer than 3 observed values in a group: a fold change from 2 values is fragile."""
    for c in res.get("contrasts", []) if isinstance(res, dict) else []:
        run = s.de_runs.get(c.get("key")) if c.get("tested") else None
        if not run:
            continue
        t = run["table"]
        cb, ca = f"n_obs_{run['b']}", f"n_obs_{run['a']}"
        if cb not in t.columns or ca not in t.columns:
            continue
        obs = t.set_index("label")[[cb, ca]]
        obs = obs[~obs.index.duplicated()]
        for p in c.get("top_proteins", []):
            if p.get("protein") in obs.index:
                p["n_obs"] = [int(obs.at[p["protein"], cb]), int(obs.at[p["protein"], ca])]
        few = t["p"].notna() & (t[[cb, ca]].min(axis=1) < 3)
        c["tested_with_under_3_values"] = int(few.sum())
        c["called_with_under_3_values"] = int((few & (t["fdr"] < run.get("fdr", 0.05))).sum())
        c["ids"] = {**c.get("ids", {}), "observations": f"table columns {cb}, {ca}"}
    return res


@tool("Gene-set analysis of a proteomics DE result by gene name against a GMT in the data folder: 'gsea' "
      "(pre-ranked on the moderated t) or 'ora' (hypergeometric, proteins at FDR < fdr). Stores "
      "prot/gsea|ora/<contrast>/<set>/...",
      {"gmt": {"type": "string"}, "de": {"type": "string"}, "method": {"type": "string", "enum": ["gsea", "ora"]},
       "direction": {"type": "string", "enum": ["up", "down"]}, "fdr": {"type": "number"},
       "min_size": {"type": "integer"}, "max_size": {"type": "integer"}}, ["gmt"])
def prot_genesets(ws, gmt, de=None, method="gsea", direction=None, fdr=0.05, min_size=10, max_size=500):
    s = _sess(ws)
    ws.data_path(gmt)
    return _run(ws, s.genesets, gmt, de=de, method=method, fdr=fdr, direction=direction, min_size=min_size,
                max_size=max_size, resolve=ws.data_path)


# names a sheet often uses for the DE table's columns
PROT_ALIASES = {"protein": "feature", "protein_id": "feature", "gene": "label", "gene_name": "label", "pvalue": "p",
                "p_value": "p", "padj": "fdr", "adj_p": "fdr", "qvalue": "fdr", "logfc": "log2fc"}


@tool("Write a proteomics table to a CSV: what='de' (one row per protein group: feature (its majority protein IDs), "
      "protein_ids (the table's Protein IDs: every protein of the group; the column to give when a sheet asks for the "
      "protein IDs), label (the gene name, else the first ID: for reading, not an identifier), log2fc, se, ci_low, ci_high, t, p, fdr, "
      "n_obs_<group> (observed values in each group), single_peptide, genes (every gene name of the group), imputation "
      "columns when imputed; tested_only=true keeps the tested groups only), 'proteins' (annotation and kept "
      "flag), 'intensities' (log2, imputed when imputation was chosen), 'qc', 'missingness', 'gsea', 'ora'. "
      + COLUMNS_DOC,
      {"filename": {"type": "string"}, "what": {"type": "string", "enum": list(TABLES)}, "de": {"type": "string"},
       "columns": COLUMNS_SCHEMA,
       "tested_only": {"type": "boolean", "description": "what='de': only the protein groups that were tested (a p "
                       "value; groups with too few observed values left out); default false (every group, untested "
                       "ones with empty statistics)"}}, ["filename", "what"])
def prot_write_table(ws, filename, what, de=None, columns=None, tested_only=False):
    s = _sess(ws)
    try:
        df = s.table(what, de)
    except ProtError as e:
        raise ToolError(str(e)) from None
    if isinstance(tested_only, str):
        tested_only = tested_only.strip().lower() in ("true", "yes", "1")
    if tested_only:
        if what != "de":
            raise ToolError("tested_only applies to what='de'")
        df = df[df["p"].notna()].reset_index(drop=True)
    return write_df(ws, df, filename, what, columns, aliases=PROT_ALIASES)


@tool("The stored DE result of named proteins, by gene name, UniProt accession (isoforms match their entry), entry "
      "name or alias (HGNC), for every tested contrast (or de): log2fc, ci_low, ci_high, p, fdr, ave_expr, observed "
      "values per group, and status tested / not tested (too few observed values per group) / filtered (removed by "
      "prot_filter: contaminant, decoy, only by site, too few valid values, single peptide) / not found, with the "
      "reason. Use it instead of a custom step to read one protein. filename writes the rows to a CSV. Stores "
      "prot/de/<result>/<protein>/log2fc|ci_low|ci_high|p|fdr|ave_expr|status and the table prot/lookup/<name>.",
      {"proteins": {"type": "array", "items": {"type": "string"},
                    "description": "gene names, UniProt accessions or aliases"},
       "de": {"type": "string", "description": "one DE result (default: every tested contrast)"},
       "filename": {"type": "string"}, "columns": COLUMNS_SCHEMA,
       "name": {"type": "string", "description": "name of the stored lookup table"}}, ["proteins"])
def prot_lookup(ws, proteins, de=None, filename=None, columns=None, name=None):
    s = _sess(ws)
    res = _run(ws, s.lookup, proteins, de=de, name=name)
    tab = res.pop("_table", None)
    if filename and tab is not None:
        res["written"] = write_df(ws, tab, filename, "lookup", columns, aliases=PROT_ALIASES)
    return res
