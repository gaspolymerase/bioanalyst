"""Proteomics from search-engine results: readers (MaxQuant, DIA-NN matrix/report/parquet, FragPipe, Spectronaut,
a matrix), filtering, normalization choices, missingness, imputation with its sensitivity check, TMT, each planted
finding, the LFQbench-style species check, replay, detection and a scripted-model agent run end to end."""

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from benchanalyst import agent
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import proteomics
from benchanalyst.assays.omics_detect import sniff_format
from benchanalyst.synth_proteomics import make_proteins
from conftest import ScriptedClient

ROOT = Path(__file__).resolve().parents[1]


def _session(d, file, tmp, **kw):
    s = proteomics.ProtSession(ArtifactStore(tmp))
    r = s.load(file, resolve=lambda n: Path(d) / n, **kw)
    return s, r


def _codes(r):
    return {f["code"] for f in r["findings"]}


def _pipeline(s, impute="none", **de):
    s.filter(group_field="condition")
    s.process()
    s.qc()
    s.missingness(group_field="condition")
    s.impute(impute)
    return s.de("condition", **de)


@pytest.mark.parametrize("fmt,quantity,normalized", [("maxquant", "LFQ intensity", True),
                                                     ("diann", "MaxLFQ (DIA-NN)", True),
                                                     ("diann_report", "PG.MaxLFQ", True),
                                                     ("fragpipe", "MaxLFQ Intensity", True),
                                                     ("spectronaut", "PG.Quantity (Spectronaut)", True),
                                                     ("matrix", "matrix values", False)])
def test_every_format_reads_the_same_intensities(fmt, quantity, normalized, tmp_path):
    tr = make_proteins(tmp_path / "d", fmt=fmt, seed=1)
    assert sniff_format(tmp_path / "d" / tr["files"][0])["assay"] == "proteomics"
    s, r = _session(tmp_path / "d", tr["files"][0], tmp_path / "run", sample_sheet="samples.csv")
    assert r["quantity"] == quantity and r["engine_normalized"] is normalized
    assert r["samples"] == tr["samples"]
    lab = s.annot.set_index("protein_ids")
    raw = s.raw.copy()
    raw.index = s.annot["protein_ids"]
    acc = tr["de_proteins"][0]
    assert acc in raw.index and np.isfinite(raw.loc[acc]).sum() >= 3
    if fmt not in ("diann_report", "spectronaut", "matrix"):   # long reports carry no contaminant rows' flags
        assert lab["contaminant"].sum() == 6 and lab["decoy"].sum() == 12
    res = _pipeline(s)
    c = res["contrasts"][0]
    t = s.de_runs[c["key"]]["table"]
    sig = set(t.loc[t["fdr"] < 0.05, "feature"])
    de = set(tr["de_proteins"])
    assert len(sig & de) / len(de) > 0.6 and len(sig - de) / max(len(sig), 1) < 0.1, fmt


def test_diann_parquet_report(tmp_path):
    tr = make_proteins(tmp_path, fmt="diann_report", seed=2)
    rep = pd.read_csv(tmp_path / "report.tsv", sep="\t")
    rep.to_parquet(tmp_path / "report.parquet")
    (tmp_path / "report.tsv").unlink()
    assert sniff_format(tmp_path / "report.parquet")["format"] == "diann_report"
    s, r = _session(tmp_path, "report.parquet", tmp_path / "run")
    assert r["format"] == "diann_report" and r["samples"] == tr["samples"]
    assert s.annot["peptides"].max() == 3          # distinct stripped sequences per protein group


def test_diann_matrix_without_protein_ids_and_windows_paths(tmp_path):
    tr = make_proteins(tmp_path, fmt="diann", seed=2)
    m = pd.read_csv(tmp_path / "report.pg_matrix.tsv", sep="\t").drop(columns=["Protein.Ids"])
    m.to_csv(tmp_path / "report.pg_matrix.tsv", sep="\t", index=False)
    assert sniff_format(tmp_path / "report.pg_matrix.tsv")["format"] == "diann_pg_matrix"
    s, r = _session(tmp_path, "report.pg_matrix.tsv", tmp_path / "run")
    assert r["samples"] == tr["samples"] and r["engine_normalized"]       # D:\\runs\\<sample>.raw -> <sample>


def test_filtering_contaminants_decoys_site_min_valid_single_peptide(tmp_path):
    tr = make_proteins(tmp_path, fmt="maxquant", plant=("single_peptides",), seed=3)
    s, r = _session(tmp_path, "proteinGroups.txt", tmp_path / "run", sample_sheet="samples.csv")
    f = s.filter(group_field="condition")
    assert f["removed"]["contaminant"] == 6 and f["removed"]["decoy"] == 12 and f["removed"]["only_by_site"] > 0
    assert f["single_peptide_groups"] > 50 and "proteomics.single_peptide" in _codes(f)
    kept = s.keep.sum()
    f2 = s.filter(group_field="condition", single_peptide="filter", min_valid=3, min_valid_mode="all_groups")
    assert s.keep.sum() < kept and "single_peptide" in f2["removed"]
    assert not s.annot.loc[s.keep, "contaminant"].any()


def test_normalization_choice_and_already_log(tmp_path):
    tr = make_proteins(tmp_path / "a", fmt="maxquant", seed=4)
    s, _ = _session(tmp_path / "a", "proteinGroups.txt", tmp_path / "r1", sample_sheet="samples.csv")
    s.filter(group_field="condition")
    p = s.process()
    assert p["normalization"] == "none" and "already normalized" in p["steps"][-1]
    p = s.process(normalization="median")
    assert "proteomics.normalized_twice" in _codes(p)
    s, _ = _session(tmp_path / "a", "proteinGroups.txt", tmp_path / "r2", quantity="Intensity")
    assert s.quantity == "Intensity" and not s.engine_normalized
    s.filter()
    assert s.process()["normalization"] == "median"
    tr = make_proteins(tmp_path / "l", fmt="matrix", plant=("log",), seed=4)
    s, r = _session(tmp_path / "l", "proteins.csv", tmp_path / "r3")
    assert "proteomics.already_log" in _codes(r)
    s.filter()
    p = s.process()
    assert p["steps"][0].startswith("values already on a log scale")
    assert 15 < float(np.nanmedian(s.log2.to_numpy())) < 35


def test_missingness_is_characterized_and_group_confounding_found(tmp_path):
    tr = make_proteins(tmp_path / "a", fmt="maxquant", seed=5)
    s, _ = _session(tmp_path / "a", "proteinGroups.txt", tmp_path / "r1", sample_sheet="samples.csv")
    s.filter(group_field="condition")
    s.process()
    m = s.missingness(group_field="condition")
    assert m["spearman_rho"] < -0.3 and m["kind"].startswith("MNAR")
    assert m["by_intensity_quartile"]["Q1 (lowest)"] > m["by_intensity_quartile"]["Q4 (highest)"]
    assert "proteomics.missing_by_group" not in _codes(m)
    tr = make_proteins(tmp_path / "b", fmt="maxquant", plant=("missing_by_group",), seed=5)
    s, _ = _session(tmp_path / "b", "proteinGroups.txt", tmp_path / "r2", sample_sheet="samples.csv")
    s.filter(group_field="condition", min_valid_mode="total", min_valid=1)
    s.process()
    m = s.missingness(group_field="condition")
    assert "proteomics.missing_by_group" in _codes(m)


def test_imputation_choices_and_hits_driven_by_imputed_values(tmp_path):
    tr = make_proteins(tmp_path, fmt="maxquant", plant=("imputation_hits",), seed=6)
    s, _ = _session(tmp_path, "proteinGroups.txt", tmp_path / "run", sample_sheet="samples.csv")
    r0 = _pipeline(s)                                          # no imputation: the planted proteins are not testable
    t0 = s.de_runs["treated_vs_control"]["table"].set_index("feature")
    kept = [h for h in tr["imputation_hits"] if h in t0.index]      # a few lose too many values to the filter
    assert len(kept) >= 15 and t0.loc[kept, "p"].isna().all()
    r = _pipeline(s, impute="downshift")
    t = s.de_runs["treated_vs_control"]["table"].set_index("feature")
    hits = t.loc[kept]
    called = hits[hits["fdr"] < 0.05]
    assert len(called) >= 10 and called["depends_on_imputation"].all()
    f = next(f for f in r["findings"] if f["code"] == "proteomics.imputation_driven_hits")
    assert f["evidence"]["n"] >= len(called)
    assert s.store.get("prot/de/treated_vs_control/n_imputation_dependent").value >= len(called)
    s.impute("knn")
    assert s.imputed.notna().all().all() and s.impute_info["method"] == "knn"
    r = s.de("condition")
    assert r["contrasts"][0]["imputation_dependent"] is not None
    assert r0["contrasts"][0]["imputation_dependent"] is None


def test_load_findings_contaminants_few_ids(tmp_path):
    tr = make_proteins(tmp_path, fmt="maxquant", plant=("contaminant_heavy", "few_ids"), seed=7)
    s, r = _session(tmp_path, "proteinGroups.txt", tmp_path / "run")
    by = {f["code"]: f["samples"] for f in r["findings"]}
    assert by["proteomics.contaminants_high"] == [tr["samples"][1]]
    assert by["proteomics.few_identifications"] == [tr["samples"][0]]
    clean = make_proteins(tmp_path / "c", fmt="maxquant", seed=7)
    _, r = _session(tmp_path / "c", "proteinGroups.txt", tmp_path / "rc")
    assert not [f for f in r["findings"] if f["severity"] != "info"]


def test_design_rules_confounded_batch_and_replicates(tmp_path):
    tr = make_proteins(tmp_path / "b", fmt="maxquant", plant=("confounded_batch",), seed=8)
    s, _ = _session(tmp_path / "b", "proteinGroups.txt", tmp_path / "r1", sample_sheet="samples.csv")
    r = _pipeline(s, covariates=["batch"])
    assert not r["tested"] and r["findings"][0]["code"] == "proteomics.design_not_estimable"
    tr = make_proteins(tmp_path / "t", fmt="maxquant", plant=("two_reps",), seed=8)
    s, _ = _session(tmp_path / "t", "proteinGroups.txt", tmp_path / "r2", sample_sheet="samples.csv")
    r = _pipeline(s)
    assert not r["tested"] and r["findings"][0]["code"] == "proteomics.too_few_replicates"


def test_tmt_reference_channel_within_plex(tmp_path):
    tr = make_proteins(tmp_path, fmt="maxquant", plant=("tmt",), seed=9)
    s, r = _session(tmp_path, "proteinGroups.txt", tmp_path / "run", sample_sheet="samples.csv")
    assert r["quantity"] == "Reporter intensity corrected" and r["tmt"]["plexes"] == ["TMT1", "TMT2"]
    s.filter(group_field="condition")
    p = s.process(reference_channel=5)
    assert "ratio to the reference channel" in p["tmt"] if "tmt" in p else "ratio" in " ".join(p["steps"])
    assert set(tr["tmt_reference"]).isdisjoint(s.log2.columns)
    res = s.de("condition")
    t = s.de_runs[res["contrasts"][0]["key"]]["table"]
    de = set(tr["de_proteins"])
    sig = set(t.loc[t["fdr"] < 0.05, "feature"])
    assert len(sig & de) / len(de) > 0.5


def test_species_ratios_on_a_mixed_proteome_benchmark(tmp_path):
    sp = {"human": (0.6, 0.0), "yeast": (0.25, 1.0), "ecoli": (0.15, -2.0)}
    tr = make_proteins(tmp_path, fmt="diann", seed=10, species=sp, n_proteins=2000, groups=("A", "B"))
    s, _ = _session(tmp_path, "report.pg_matrix.tsv", tmp_path / "run", sample_sheet="samples.csv")
    s.filter(group_field="condition")
    s.process()
    s.de("condition", contrasts="B - A")
    t = s.de_runs["B_vs_A"]["table"]
    out = proteomics.species_ratios(t, {k: v[1] for k, v in sp.items()})
    assert abs(out["yeast"]["median_log2fc"] - 1.0) < 0.15 and abs(out["ecoli"]["median_log2fc"] + 2.0) < 0.15
    assert out["human"]["called_pct"] < 5 and out["yeast"]["called_pct"] > 80


def test_replay_reproduces_numbers(tmp_path):
    tr = make_proteins(tmp_path / "d", fmt="maxquant", plant=("imputation_hits",), seed=11)
    s, _ = _session(tmp_path / "d", "proteinGroups.txt", tmp_path / "run", sample_sheet="samples.csv")
    _pipeline(s, impute="downshift")
    r = proteomics.replay(s.recipe(), tmp_path / "d", ArtifactStore(tmp_path / "rep"))
    a = {k: v.value for k, v in s.store.items.items() if v.kind == "number"}
    b = {k: v.value for k, v in r.store.items.items() if v.kind == "number"}
    assert a and set(a) == set(b) and all(a[k] == b[k] or (np.isnan(a[k]) and np.isnan(b[k])) for k in a)


def test_detection_and_prompt_note(tmp_path):
    from benchanalyst import start_sheet
    from benchanalyst.detect import detect_folder
    for fmt in ("maxquant", "diann", "fragpipe", "spectronaut", "matrix"):
        d = tmp_path / fmt
        make_proteins(d, fmt=fmt, seed=12)
        r = detect_folder(d)
        assert r["assay"] == "proteomics", (fmt, r["evidence"], [f.get("why") for f in r["files"]])
        g = start_sheet.guess_groups(r, d, (d / "experiment.md").read_text())
        assert g and {x["name"] for x in g["groups"]} == {"control", "treated"}
        assert "proteins change in abundance" in start_sheet.suggestions(r, g)[0]
    assert agent.omics_kind(tmp_path / "maxquant") == "proteomics"
    assert "prot_load" in agent.omics_note("proteomics")
    assert agent.omics_hidden("bulk_load", "proteomics") and not agent.omics_hidden("prot_de", "proteomics")


def test_review_card_and_adjust_on_a_finished_run(tmp_path):
    from benchanalyst import revise
    from benchanalyst import tools as T
    d = tmp_path / "data"
    tr = make_proteins(d, fmt="maxquant", plant=("few_ids",), seed=14, n_per_group=4)
    ws = T.Workspace(d, tmp_path / "out")
    for name, args in (("prot_load", {}), ("prot_filter", {"group_field": "condition"}), ("prot_process", {}),
                       ("prot_qc", {}), ("prot_de", {"group_field": "condition"})):
        txt, err = T.execute(ws, name, args)
        assert not err, txt
    seen = []
    bad = tr["samples"][0]
    ws.review_handler = lambda req: (seen.append(req), {"decision": "adjust", "exclude": [bad], "covariates": ["batch"]})[1]
    txt, err = T.execute(ws, "review_omics", {})
    assert not err, txt
    req = seen[0]
    assert req["assay"] == "proteomics" and req["normalization"] == "none" and len(req["samples"]) == 8
    assert "n_ids" in req["samples"][0] and req["fields"] == ["batch", "condition"]
    run = ws.assays["proteomics"].de_runs["treated_vs_control"]
    assert bad not in run["samples"] and "batch" in run["design"]["covariates"]
    ch = revise.changes_from_review("omics", {"assay": "proteomics", "exclude": [bad]})
    assert ch == [{"kind": "omics_design", "key": "omics_design:proteomics", "assay": "proteomics", "exclude": [bad]}]


def _ack(messages):
    try:
        res = json.loads(messages[-1]["content"])
        keys = [f["key"] for f in res.get("open_findings", [])] or [f["key"] for f in res.get("remaining", [])]
    except (json.JSONDecodeError, AttributeError):
        keys = []
    return [("acknowledge", {"key": k, "handling": "reported in the data-quality section"}) for k in keys] \
        or [("list_artifacts", {"prefix": "prot/de"})]


def test_agent_run_end_to_end_with_methods_figures_and_reproduce(tmp_path):
    from benchanalyst import figures
    from benchanalyst.methods import methods_markdown
    d = tmp_path / "data"
    tr = make_proteins(d, fmt="maxquant", plant=("contaminant_heavy", "imputation_hits"), seed=13)
    s1 = tr["samples"][1]
    report = ("## Result\n\n[[prot/de/treated_vs_control/n_sig]] proteins differ at FDR 0.05; "
              "[[prot/de/treated_vs_control/n_imputation_dependent]] of them only with imputed values.\n\n"
              f"## Data quality\n\n{s1} has a high keratin contaminant share; contaminants were filtered out.\n")
    steps = [
        [("read_file", {"name": "experiment.md"})],
        [("prot_load", {})], [("prot_filter", {"group_field": "condition"})], [("prot_process", {})],
        [("prot_qc", {})], [("prot_missingness", {"group_field": "condition"})],
        [("prot_impute", {"method": "downshift"})],
        [("prot_de", {"group_field": "condition"})],
        [("prot_write_table", {"filename": "proteins_de.csv", "what": "de"})],
        [("verify", {})], _ack, _ack,
        [("finish", {"report": report})],
    ]
    run = tmp_path / "run"
    client = ScriptedClient(steps)
    meta = agent.analyze(d, run, AgentConfig(max_turns=24), client=client)
    assert meta["finished"] and meta["tool_errors"] == 0, meta
    assert "The data folder holds proteomics search-engine output" in client.seen[0][0]["content"]
    txt = methods_markdown(run)
    assert "Proteomics" in txt and "down-shifted normal" in txt and "Tyanova" in txt and "MaxLFQ" in txt
    ids = {p["id"] for p in figures.build(run)["panels"]}
    assert {"prot_pca", "prot_correlation", "prot_volcano_treated_vs_control", "prot_heatmap_treated_vs_control",
            "prot_genes_treated_vs_control"} <= ids
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    p = subprocess.run([sys.executable, str(run / "reproduce.py"), str(d), str(tmp_path / "rep")],
                       capture_output=True, text=True, env=env)
    assert p.returncode == 0, p.stderr
    a = {x["id"]: x["value"] for x in json.loads((run / "artifacts.json").read_text())
         if x["kind"] == "number" and x["id"].startswith("prot/")}
    b = {x["id"]: x["value"] for x in json.loads((tmp_path / "rep" / "artifacts.json").read_text())
         if x["kind"] == "number" and x["id"].startswith("prot/")}
    assert a and a == b
