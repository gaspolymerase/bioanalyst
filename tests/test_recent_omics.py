"""Fixes from the recent-papers evaluation (eval/RECENT-PAPERS-EVAL.md), omics group: count files of two genomes kept as
separate batches (B5), edgeR's quasi-likelihood F-test and prior-count log2FC for groups of zeros (C14), blood tissue
tags, unsupported suggestions and PBMC subset panels for scRNA (C10), per-group observations and quantile
normalisation for proteomics, and the shared column choice of the omics table writers. Small synthetic data only."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from benchanalyst import tools as T
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import bulkrna
from benchanalyst.assays import omics_de as ode


# ------------------------------------------------------------------ synthetic counts
def _nb_counts(rng, n_genes, groups, n_per, de_idx=(), lfc=2.0, disp=0.05, depth=None, disp_sd=0.0):
    mean = np.exp(rng.normal(4.5, 1.5, n_genes))
    disp = disp * np.exp(rng.normal(0, disp_sd, n_genes))
    cols, labels = [], []
    for gi, g in enumerate(groups):
        for r in range(n_per):
            m = mean.copy()
            if gi == 1 and len(de_idx):
                m[list(de_idx)] *= 2.0 ** lfc
            m *= (depth or 1.0) * rng.uniform(0.8, 1.25)
            cols.append(rng.negative_binomial(1 / disp, 1 / (1 + disp * m)))
            labels.append(g)
    return np.column_stack(cols), labels


def _write_fc(path, genes, X, samples):
    rows = pd.DataFrame({"Geneid": genes, "Chr": "chr1", "Start": 1, "End": 900, "Strand": "+", "Length": 900})
    for j, s in enumerate(samples):
        rows[f"/bam/{s}.bam"] = X[:, j]
    with open(path, "w") as fh:
        fh.write('# Program:featureCounts v2.0.3; Command:"featureCounts" "-a" "x.gtf"\n')
        rows.to_csv(fh, sep="\t", index=False)


def _two_genomes(d, same_genes=False, seed=3):
    rng = np.random.default_rng(seed)
    d.mkdir(parents=True, exist_ok=True)
    sheet = []
    for strain, prefix in (("A", "GA_"), ("B", "GA_" if same_genes else "GB_")):
        n = 400 if strain == "A" else 360
        genes = [f"{prefix}{i:04d}" for i in range(n)]
        X, lab = _nb_counts(rng, n, ("control", "treated"), 3, de_idx=range(20), lfc=2.5,
                            depth=1.0 if strain == "A" else 3.0)
        samples = [f"{strain}_{g}_{i % 3 + 1}" for i, g in enumerate(lab)]
        _write_fc(d / f"counts_{strain.lower()}.txt", genes, X, samples)
        sheet += [{"sample": s, "strain": strain, "condition": g} for s, g in zip(samples, lab)]
    pd.DataFrame(sheet).to_csv(d / "samples.csv", index=False)


def _session(d, tmp, files=("counts_a.txt", "counts_b.txt")):
    s = bulkrna.BulkSession(ArtifactStore(tmp))
    r = s.load(list(files), resolve=lambda n: Path(d) / n, sample_sheet="samples.csv", organism="other")
    return s, r


# ------------------------------------------------------------------ B5: count files of two genomes
def test_count_files_of_two_genomes_are_separate_batches(tmp_path):
    _two_genomes(tmp_path / "d")
    s, r = _session(tmp_path / "d", tmp_path / "r")
    codes = [f["code"] for f in r["findings"]]
    assert "bulkrna.disjoint_gene_sets" in codes
    assert set(r["count_batches"]) == {"A", "B"}                       # named by the sheet's strain column
    assert all(s.batches[x] == x[0] for x in s.sample_names())
    # a gene of genome B was not measured in A's samples: NaN, never a zero
    assert s.counts.loc["GB_0001", [x for x in s.sample_names() if x.startswith("A_")]].isna().all()
    assert s.counts.loc["GA_0001", [x for x in s.sample_names() if x.startswith("A_")]].notna().all()
    q = s.qc()
    assert q["outliers"] == []
    f = s.filter(group_field="condition")
    assert set(f["by_count_batch"]) == {"A", "B"}
    assert not s.keep_by_batch["A"][[g for g in s.counts.index if g.startswith("GB_")]].any()
    s.normalize()
    res = s.de("condition", contrasts="treated - control")
    keys = {c["key"] for c in res["contrasts"]}
    assert keys == {"A__treated_vs_control", "B__treated_vs_control"}
    ta = s.de_runs["A__treated_vs_control"]["table"]
    assert ta["feature"].str.startswith("GA_").all()                   # within the batch: only its own genes
    assert set(s.de_runs["A__treated_vs_control"]["samples"]) == {x for x in s.sample_names() if x.startswith("A_")}
    sig = set(ta.loc[ta["fdr"] < 0.05, "feature"])
    assert len(sig & {f"GA_{i:04d}" for i in range(20)}) >= 15
    allt = s.table("de", "all")
    assert {"count_batch", "contrast"} <= set(allt.columns) and set(allt["count_batch"]) == {"A", "B"}
    one = s.de("condition", contrasts="treated - control", batch="B")
    assert [c["key"] for c in one["contrasts"]] == ["B__treated_vs_control"]
    assert "separate batches" in bulkrna.methods_text(s.recipe())
    # replay reproduces the per-batch results
    s2 = bulkrna.replay(s.recipe(), tmp_path / "d", ArtifactStore(tmp_path / "rep"))
    t2 = s2.de_runs["A__treated_vs_control"]["table"]
    assert np.allclose(t2["p"].to_numpy(), ta["p"].to_numpy(), equal_nan=True)


def test_count_files_of_one_genome_stay_one_table(tmp_path):
    _two_genomes(tmp_path / "d", same_genes=True)
    s, r = _session(tmp_path / "d", tmp_path / "r")
    assert "bulkrna.disjoint_gene_sets" not in [f["code"] for f in r["findings"]]
    assert s.batches == {} and not s.counts.isna().any().any()
    # (same gene IDs, different lengths: the 40 genes only in A's file are zeros in B's samples, as before)
    assert (s.counts.loc["GA_0399", [x for x in s.sample_names() if x.startswith("B_")]] == 0).all()


def test_gene_set_batches_rule():
    a, b = set(range(100)), set(range(1000, 1100))
    assert bulkrna.gene_set_batches([a, b]) == [[0], [1]]
    assert bulkrna.gene_set_batches([a, set(range(10, 60))]) == [[0, 1]]          # a subset: one genome
    assert bulkrna.gene_set_batches([a, b, set(range(50))]) == [[0, 2], [1]]


# ------------------------------------------------------------------ C14: edgeR quasi-likelihood
def _design(labels, levels):
    return np.array([[g == lv for lv in levels] for g in labels], float)


def test_edger_ql_finds_planted_genes_and_controls_false_calls():
    rng = np.random.default_rng(7)
    X, lab = _nb_counts(rng, 1500, ("control", "treated"), 3, de_idx=range(60), lfc=2.0, disp=0.08, disp_sd=0.7)
    D = _design(lab, ["control", "treated"])
    lib = X.sum(0) * ode.tmm_factors(X)
    tabs, info = ode.edger_ql(X, D, lib, {"t": np.array([-1.0, 1.0])})
    t = tabs["t"]
    sig = set(np.where(t["fdr"] < 0.05)[0])
    assert len(sig & set(range(60))) >= 30 and len(sig - set(range(60))) <= 3
    assert 1 < info["prior_df"] < 1e6 and 0.04 < info["common_dispersion"] < 0.16
    # F-test consistency: p = P(F(1, df_total) > F), raised to the Poisson-variance LR p-value where QL < Poisson
    from scipy import stats
    ok = t["p"].notna()
    pf = stats.f.sf(t.loc[ok, "F"], 1, t.loc[ok, "df"])
    assert np.all(t.loc[ok, "p"] >= pf * (1 - 1e-9)) and np.mean(np.isclose(t.loc[ok, "p"], pf, rtol=1e-6)) > 0.9
    # without a real effect few genes are called
    X0, lab0 = _nb_counts(rng, 1500, ("control", "treated"), 3, disp=0.08)
    t0 = ode.edger_ql(X0, _design(lab0, ["control", "treated"]), X0.sum(0), {"t": np.array([-1.0, 1.0])})[0]["t"]
    assert (t0["fdr"] < 0.05).sum() <= 2


def test_group_of_zeros_gets_a_prior_count_log2fc_not_15():
    rng = np.random.default_rng(11)
    X, lab = _nb_counts(rng, 800, ("control", "treated"), 3, disp=0.05)
    X[0, :3] = 0                       # absent in control, ~40 reads in treated
    X[0, 3:] = [35, 41, 47]
    D = _design(lab, ["control", "treated"])
    lib = X.sum(0).astype(float)
    c = np.array([-1.0, 1.0])
    t = ode.edger_ql(X, D, lib, {"t": c})[0]["t"]
    assert t.at[0, "zero_group"] and 5 < t.at[0, "log2fc"] < 10 and np.isfinite(t.at[0, "p"])
    assert t.at[0, "fdr"] < 0.05
    # predFC by hand: log2 of (mean + prior) ratio with the prior count scaled by library size
    pc = 0.125 * lib / lib.mean()
    by_hand = np.log2(((X[0, 3:] + pc[3:]) / (lib[3:] + 2 * pc[3:])).mean()
                      / ((X[0, :3] + pc[:3]) / (lib[:3] + 2 * pc[:3])).mean())
    assert abs(t.at[0, "log2fc"] - by_hand) < 0.15
    # the NB Wald GLM through the session reports the same kind of value, flagged
    tabs, _ = ode.nb_glm(X, D, np.log(lib), {"t": c})
    assert abs(tabs["t"].at[0, "log2fc"]) > 12                        # the unbounded MLE the module used to report


def test_bulk_de_auto_picks_edger_ql_for_small_groups_and_reports_zero_groups(tmp_path):
    rng = np.random.default_rng(5)
    d = tmp_path / "d"
    d.mkdir()
    X, lab = _nb_counts(rng, 600, ("control", "treated"), 3, de_idx=range(30), lfc=2.0)
    X[1, :3] = 0
    X[1, 3:] = [60, 55, 70]
    samples = [f"{g}_{i % 3 + 1}" for i, g in enumerate(lab)]
    _write_fc(d / "counts.txt", [f"G{i:04d}" for i in range(600)], X, samples)
    pd.DataFrame({"sample": samples, "condition": lab}).to_csv(d / "samples.csv", index=False)
    s = bulkrna.BulkSession(ArtifactStore(tmp_path / "r"))
    s.load(["counts.txt"], resolve=lambda n: d / n, sample_sheet="samples.csv", organism="other")
    s.filter(group_field="condition")
    s.normalize()
    r = s.de("condition", contrasts="treated - control")
    assert s.ops[-1]["method"] == "edger_ql" and "quasi-likelihood" in r["method"]
    t = s.de_runs["treated_vs_control"]["table"]
    g1 = t.set_index("feature").loc["G0001"]
    assert g1["zero_group"] and 5 < g1["log2fc"] < 10 and g1["fdr"] < 0.05
    r2 = s.de("condition", contrasts="treated - control", method="nb_glm", name="wald")
    g1 = s.de_runs["wald"]["table"].set_index("feature").loc["G0001"]
    assert g1["zero_group"] and 5 < g1["log2fc"] < 10 and np.isnan(g1["ci_low"])
    assert r2["tested"]
    assert "glmQLFTest" in bulkrna.methods_text(s.recipe())


# ------------------------------------------------------------------ writers: shared column choice
def test_bulk_write_table_takes_sheet_names_aliases_and_reshapes(tmp_path):
    _two_genomes(tmp_path / "d")
    ws = T.Workspace(tmp_path / "d", tmp_path / "out")
    for name, args in (("bulk_load", {"files": ["counts_a.txt", "counts_b.txt"]}),
                       ("bulk_filter", {"group_field": "condition"}), ("bulk_normalize", {}),
                       ("bulk_de", {"group_field": "condition", "contrasts": "treated - control"})):
        txt, err = T.execute(ws, name, args)
        assert not err, txt
    txt, err = T.execute(ws, "bulk_write_table", {
        "filename": "de.csv", "what": "de", "de": "all",
        "columns": [{"strain": "count_batch"}, "contrast", "gene", {"log2fc": "log2fc|round:3"}, "pvalue", "FDR"]})
    assert not err, txt
    df = pd.read_csv(tmp_path / "out" / "de.csv")
    assert list(df.columns) == ["strain", "contrast", "gene", "log2fc", "pvalue", "FDR"]
    assert set(df["strain"]) == {"A", "B"} and df["gene"].str.match(r"G[AB]_").all()
    txt, err = T.execute(ws, "bulk_write_table", {"filename": "x.csv", "what": "de", "columns": ["nope"]})
    assert err and "unknown fields" in txt and "feature" in txt


# ------------------------------------------------------------------ proteomics: observations per group, quantiles
def test_normalize_quantiles_matches_the_textbook_example_and_keeps_missing():
    A = np.array([[5, 4, 3], [2, 1, 4], [3, 4, 6], [4, 2, 8]], float)
    Q = ode.normalize_quantiles(A)
    want = np.array([[5.6667, 5.1667, 2.0], [2.0, 2.0, 3.0], [3.0, 5.1667, 4.6667], [4.6667, 3.0, 5.6667]])
    assert np.allclose(Q, want, atol=1e-3)                     # ties share the mean of their quantiles (limma)
    B = A.copy()
    B[0, 2] = np.nan
    QB = ode.normalize_quantiles(B)
    assert np.isnan(QB[0, 2]) and np.isfinite(np.delete(QB.ravel(), 2)).all()
    assert np.isclose(QB[:, 0].sum(), QB[:, 1].sum())          # same distribution (ties averaged keep the sum)


def test_prot_de_reports_observed_values_per_group(tmp_path):
    from benchanalyst.synth_proteomics import make_proteins
    tr = make_proteins(tmp_path / "d", fmt="diann", seed=4)
    ws = T.Workspace(tmp_path / "d", tmp_path / "out")
    for name, args in (("prot_load", {}), ("prot_filter", {"group_field": "condition"}), ("prot_process", {}),
                       ("prot_impute", {"method": "none"})):
        txt, err = T.execute(ws, name, args)
        assert not err, txt
    txt, err = T.execute(ws, "prot_de", {"group_field": "condition"})
    assert not err, txt
    c = json.loads(txt)["contrasts"][0]
    assert all(len(p["n_obs"]) == 2 and min(p["n_obs"]) >= 2 for p in c["top_proteins"])
    assert c["tested_with_under_3_values"] >= 0 and "n_obs_" in c["ids"]["observations"]
    txt, err = T.execute(ws, "prot_write_table", {"filename": "de.csv", "what": "de",
                                                  "columns": ["gene", "log2fc|round:2", "n_obs_treated",
                                                              "n_obs_control", {"padj": "fdr"}]})
    assert not err, txt
    df = pd.read_csv(tmp_path / "out" / "de.csv")
    assert list(df.columns) == ["gene", "log2fc", "n_obs_treated", "n_obs_control", "padj"]
    assert tr is not None


# ------------------------------------------------------------------ scRNA: blood tissue, unsupported names, PBMC subsets
def test_blood_tissue_tags_keep_solid_tissue_types_out_of_the_reference():
    from benchanalyst.assays.scrna_reference import REFERENCE, reference_for, tissue_tags
    for text in ("blood", "peripheral blood mononuclear cell", "PBMC", "venous blood; buffy coat"):
        assert "blood" in tissue_tags(text), text
    assert "blood" not in tissue_tags("blood vessel; aorta")
    assert "lymphoid" in tissue_tags("bone marrow") and "lymphoid" in tissue_tags("spleen")
    ref = reference_for(tissue_tags("peripheral blood mononuclear cell"))
    groups = {REFERENCE[t]["group"] for t in ref}
    assert {"lymphoid", "myeloid"} <= groups and "muscle" not in groups and "epithelial" not in groups
    assert not any("muscle" in t for t in ref)
    # a blood sample beside a solid tissue keeps the solid tissue's types
    both = reference_for(tissue_tags("spleen; lung"))
    assert any(REFERENCE[t]["group"] == "epithelial" for t in both)


def _sug(label, score, nxt, next_score):
    return {"label": label, "score": score, "next": nxt, "next_score": next_score, "margin": score - next_score,
            "markers": [("G1", 0.5)], "low_confidence": score < 0.2}


def test_an_unsupported_suggestion_alone_is_never_accepted_under_its_plain_name(tmp_path, monkeypatch):
    from benchanalyst.assays.scrna import LOW_CONFIDENCE_TAG, ScrnaSession
    s = ScrnaSession(ArtifactStore(tmp_path / "run"))
    fake = {"0": _sug("skeletal muscle fiber", 0.1, "B cell", 0.09),       # canonical B-cell markers clearly up
            "1": _sug("mature dendritic cell", 0.1, "T cell", 0.05),       # nothing clear: tagged
            "2": _sug("CD4-positive, alpha-beta T cell", 0.5, "CD8-positive, alpha-beta T cell", 0.55),
            "3": _sug("B cell", 0.6, "T cell", 0.2)}
    canon = pd.DataFrame({"B cell": [1.6, 0.0, 0.0, 1.5], "T cell": [0.0, 0.2, 1.0, 0.0], "myeloid": 0.0},
                         index=list(fake))
    scores = pd.DataFrame({"skeletal muscle fiber": [0.1, 0, 0, 0], "B cell": [0.08, 0, 0, 0.6],
                           "mature dendritic cell": [0, 0.1, 0, 0], "T cell": [0, 0.05, 0.5, 0.2]}, index=list(fake))
    monkeypatch.setattr(s, "_reference", lambda groupby="leiden", groups=None:
                        {"suggested": fake, "canon": canon, "scores": scores, "presence": None})
    sug, _ = s._suggestions()
    assert sug["0"]["label"] == "B cell" and sug["0"]["unsupported_from"] == "skeletal muscle fiber"
    assert "canonical B cell markers" in s._suggestion_text(sug["0"])
    assert sug["1"]["label"] == f"mature dendritic cell {LOW_CONFIDENCE_TAG}" and sug["1"]["low_confidence"]
    assert sug["2"]["label"] == "CD4-positive, alpha-beta T cell" and sug["2"]["below_next"]
    assert "scores below the next type" in s._suggestion_text(sug["2"])
    assert sug["3"]["label"] == "B cell" and not sug["3"].get("below_next")


def test_subset_families_are_level_two_and_blood_only():
    from benchanalyst.assays import scrna_subtypes as st
    assert st.family_of("CD4-positive, alpha-beta T cell", {"blood"}, level=2)[0] == "cd4_t_subsets"
    assert st.family_of("natural killer cell", {"lymphoid"}, level=2)[0] == "nk_subsets"
    assert st.family_of("CD4-positive, alpha-beta T cell", {"lung"}, level=2)[0] is None
    # at level 1 a subset counts as its parent's family (mixed-cluster rules: naive and memory B are one family)
    assert st.family_of("naive B cell", {"blood"})[0] == st.family_of("B cell", {"blood"})[0] == "bcell"
    assert st.family_of("CD4-positive, alpha-beta T cell", {"blood"})[0] == "lymphoid"
    fams = st.panels()["families"]
    assert "CCR7" in fams["cd4_t_subsets"]["subtypes"]["naive thymus-derived CD4-positive, alpha-beta T cell"]["markers"]
    assert "FCGR3A" in fams["nk_subsets"]["subtypes"]["CD16-positive, CD56-dim natural killer cell, human"]["markers"]


def _subset_detection(groups):
    """Detection table (groups x panel genes): each group detects its subset's markers in 80% of cells, the other
    subsets' markers of its family in 5%."""
    from benchanalyst.assays import scrna_subtypes as st
    fams = st.panels()["families"]
    genes = sorted(st.panel_genes())
    P = pd.DataFrame(0.05, index=list(groups), columns=genes)
    for g, (fam, sub) in groups.items():
        for m in fams[fam]["subtypes"][sub]["markers"]:
            P.loc[g, m] = 0.8
    P.attrs["n"] = {g: 100 for g in groups}
    return P


def test_pbmc_subsets_are_named_in_blood_data_only(tmp_path):
    from benchanalyst.assays.scrna import ScrnaSession
    want = {"0": ("cd4_t_subsets", "naive thymus-derived CD4-positive, alpha-beta T cell"),
            "1": ("cd4_t_subsets", "effector memory CD4-positive, alpha-beta T cell"),
            "2": ("cd8_t_subsets", "mucosal invariant T cell"),
            "3": ("cd8_t_subsets", "naive thymus-derived CD8-positive, alpha-beta T cell"),
            "4": ("nk_subsets", "CD16-negative, CD56-bright natural killer cell, human"),
            "5": ("nk_subsets", "CD16-positive, CD56-dim natural killer cell, human"),
            "6": ("b_subsets", "naive B cell"), "7": ("b_subsets", "memory B cell"),
            "8": ("dc_subsets", "CD1c-positive myeloid dendritic cell"),
            "9": ("dc_subsets", "CD141-positive myeloid dendritic cell")}
    parent = {"cd4_t_subsets": "CD4-positive, alpha-beta T cell", "cd8_t_subsets": "CD8-positive, alpha-beta T cell",
              "nk_subsets": "natural killer cell", "b_subsets": "B cell", "dc_subsets": "conventional dendritic cell"}
    P = _subset_detection(want)
    s = ScrnaSession(ArtifactStore(tmp_path / "run"))
    for tags, named in (({"blood"}, True), ({"lung"}, False)):
        sug = {g: {"label": parent[f], "score": 0.6, "next": None, "next_score": None, "margin": None,
                   "markers": [], "low_confidence": False} for g, (f, _) in want.items()}
        s._refine_level2(sug, P, None, tags, None, None, False)
        for g, (f, sub) in want.items():
            assert sug[g]["label"] == (sub if named else parent[f]), (tags, g)
        if named:
            assert sug["0"]["subset_of"] == "CD4-positive, alpha-beta T cell"
            assert "subset of CD4-positive" in s._suggestion_text(sug["0"])
