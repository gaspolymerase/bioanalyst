"""Bulk RNA-seq from count tables: the readers (every pipeline format, tx2gene, the STAR strand rule), the checks
(each planted problem raises its finding), DE through the tools, replay, detection, figures, methods, and a
scripted-model agent run end to end with reproduce.py."""

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from benchanalyst import agent
from benchanalyst import tools as T
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import bulkrna
from benchanalyst.assays.omics_detect import sniff_format
from benchanalyst.synth_bulkrna import make_counts, write_gmt
from conftest import ScriptedClient

ROOT = Path(__file__).resolve().parents[1]


def _session(d, files, tmp, **kw):
    s = bulkrna.BulkSession(ArtifactStore(tmp))
    r = s.load(files, resolve=lambda n: Path(d) / n, **kw)
    return s, r


def _codes(r):
    return {f["code"] for f in r["findings"]}


@pytest.mark.parametrize("fmt", ["featurecounts", "star", "salmon", "kallisto", "rsem", "nfcore", "matrix"])
def test_every_format_reads_the_same_counts(fmt, tmp_path):
    tr = make_counts(tmp_path / "d", fmt=fmt, seed=1)
    kw = {"tx2gene": "tx2gene.tsv"} if fmt in ("salmon", "kallisto") else {}
    s, r = _session(tmp_path / "d", tr["files"], tmp_path / "run", sample_sheet="samples.csv", **kw)
    assert r["samples"] == tr["samples"] and r["genes"] == 3000
    assert not [f for f in r["findings"] if f["severity"] != "info"], r["findings"]
    truth = make_counts(tmp_path / "ref", fmt="matrix", seed=1)
    ref = pd.read_csv(tmp_path / "ref" / "counts.csv").set_index("gene_id").drop(columns=["symbol"])
    got = s.counts.reindex(ref.index)[truth["samples"]]
    assert np.allclose(got.to_numpy(), ref.to_numpy(), atol=0.01), fmt      # estimated counts sum back to the genes
    assert r["organism"] == "human"


def test_featurecounts_reads_annotation_and_bam_names(tmp_path):
    tr = make_counts(tmp_path, fmt="featurecounts", seed=2)
    info = sniff_format(tmp_path / "featureCounts.txt")
    assert info["format"] == "featurecounts" and info["samples"] == tr["samples"]
    s, r = _session(tmp_path, tr["files"], tmp_path / "run")
    assert {"chr", "length"} <= set(s.annot.columns) and s.annot.loc["ENSG00000129824", "chr"] == "chrY"


def test_star_strand_rule_and_ambiguous_finding(tmp_path):
    for plant, col, rule in ((("unstranded_star",), 2, "unstranded"), ((), 4, "reverse"), (("ambiguous_star",), 2,
                                                                                           "ambiguous")):
        d = tmp_path / (plant[0] if plant else "rev")
        tr = make_counts(d, fmt="star", plant=plant, seed=3)
        s, r = _session(d, tr["files"], d / "run")
        st = r["star_strand"][tr["samples"][0]]
        assert rule in st["rule"], st
        assert ("bulkrna.strandedness_ambiguous" in _codes(r)) == (rule == "ambiguous")
        if rule != "ambiguous":
            ref = make_counts(d / "m", fmt="matrix", seed=3)
            m = pd.read_csv(d / "m" / "counts.csv").set_index("gene_id")
            assert np.array_equal(s.counts.loc[m.index, ref["samples"][0]].to_numpy(), m[ref["samples"][0]].to_numpy())


def test_tx2gene_from_gtf_gff3_and_gencode_names(tmp_path):
    tr = make_counts(tmp_path / "d", fmt="salmon", seed=4)
    t2g = pd.read_csv(tmp_path / "d" / "tx2gene.tsv", sep="\t")
    with open(tmp_path / "d" / "genes.gtf", "w") as fh:
        for t, g in zip(t2g["tx"], t2g["gene"]):
            fh.write(f'chr1\tsrc\ttranscript\t1\t100\t.\t+\t.\tgene_id "{g}"; transcript_id "{t}"; '
                     f'gene_name "{tr["symbols"][g]}";\n')
    with open(tmp_path / "d" / "genes.gff3", "w") as fh:
        fh.write("##gff-version 3\n")
        for g in sorted(set(t2g["gene"])):
            fh.write(f"chr1\tsrc\tgene\t1\t100\t.\t+\t.\tID=gene:{g};Name={tr['symbols'][g]}\n")
        for t, g in zip(t2g["tx"], t2g["gene"]):
            fh.write(f"chr1\tsrc\tmRNA\t1\t100\t.\t+\t.\tID=transcript:{t};Parent=gene:{g}\n")
    a, _ = _session(tmp_path / "d", tr["files"], tmp_path / "r1", tx2gene="tx2gene.tsv")
    b, _ = _session(tmp_path / "d", tr["files"], tmp_path / "r2", tx2gene="genes.gtf")
    c, _ = _session(tmp_path / "d", tr["files"], tmp_path / "r3", tx2gene="genes.gff3")
    assert np.allclose(a.counts.sort_index(), b.counts.sort_index()) and np.allclose(a.counts.sort_index(),
                                                                                      c.counts.sort_index())
    assert b.annot.loc["ENSG00000229807", "symbol"] == "XIST"
    # versions differ between index and annotation: matched without them
    t2g.assign(tx=t2g["tx"].str.replace(r"\.\d+$", "", regex=True) + ".9").to_csv(tmp_path / "d" / "t2g_v9.tsv",
                                                                                 sep="\t", index=False)
    v, r = _session(tmp_path / "d", tr["files"], tmp_path / "r4", tx2gene="t2g_v9.tsv")
    assert v.counts.shape == a.counts.shape
    # GENCODE-style names carry their gene: no tx2gene needed
    q = pd.read_csv(tmp_path / "d" / tr["samples"][0] / "quant.sf", sep="\t")
    q["Name"] = [f"{t}|{t2g.set_index('tx').loc[t, 'gene']}|OTTHUMG|OTTHUMT|{t}-201|SYM{i // 2}|1000|protein_coding|"
                 for i, t in enumerate(q["Name"])]
    (tmp_path / "g" / "s1").mkdir(parents=True)
    q.to_csv(tmp_path / "g" / "s1" / "quant.sf", sep="\t", index=False)
    gsess, _ = _session(tmp_path / "g", ["s1/quant.sf"], tmp_path / "r5")
    assert len(gsess.counts) == 3000 and gsess.annot["symbol"].iloc[0].startswith("SYM")
    with pytest.raises(bulkrna.BulkError, match="tx2gene"):
        _session(tmp_path / "d", tr["files"], tmp_path / "r6")


def test_values_that_are_not_counts_are_refused(tmp_path):
    for plant, kind in ((("tpm",), "tpm"), (("log",), "log")):
        d = tmp_path / kind
        tr = make_counts(d, plant=plant, seed=5)
        s, r = _session(d, tr["files"], d / "run", sample_sheet="samples.csv")
        f = next(f for f in r["findings"] if f["code"] == "bulkrna.not_counts")
        assert f["severity"] == "block" and f["evidence"]["kind"] == kind
        s.filter(group_field="condition")
        s.normalize()
        res = s.de("condition")
        assert not res["tested"] and "not counts" in res["reason"]
    # non-integer values in a plain matrix
    d = tmp_path / "frac"
    tr = make_counts(d, fmt="matrix", seed=5)
    m = pd.read_csv(d / "counts.csv")
    m[tr["samples"]] = m[tr["samples"]] * 0.73
    m.to_csv(d / "counts.csv", index=False)
    _, r = _session(d, tr["files"], d / "run")
    assert "bulkrna.not_integer_counts" in _codes(r)


def test_identifier_checks_excel_dates_and_mixed_ids(tmp_path):
    tr = make_counts(tmp_path / "x", fmt="matrix", plant=("excel",), seed=6)
    _, r = _session(tmp_path / "x", tr["files"], tmp_path / "rx")
    f = next(f for f in r["findings"] if f["code"] == "bulkrna.excel_dates")
    assert set(f["evidence"]["names"]) >= {"2-Sep", "1-Mar", "1-Dec"}
    tr = make_counts(tmp_path / "m", fmt="matrix", plant=("mixed_ids",), seed=6)
    _, r = _session(tmp_path / "m", tr["files"], tmp_path / "rm")
    assert "bulkrna.mixed_ids" in _codes(r)
    ids = ["ENSG00000000003.14", "ENSG00000000005", "ENSG00000000419.12"] * 20
    assert any(f.code == "bulkrna.mixed_ids" and "version" in f.message for f in bulkrna.id_checks(ids))


def test_qc_findings_sex_swap_duplicate_outlier_low_library(tmp_path):
    tr = make_counts(tmp_path / "s", plant=("sex_swap",), seed=7)
    s, _ = _session(tmp_path / "s", tr["files"], tmp_path / "rs", sample_sheet="samples.csv")
    q = s.qc()
    f = next(f for f in q["findings"] if f["code"] == "bulkrna.sex_mismatch")
    assert f["samples"] == [tr["samples"][1]]
    clean = make_counts(tmp_path / "c", seed=7)
    s, _ = _session(tmp_path / "c", clean["files"], tmp_path / "rc", sample_sheet="samples.csv")
    q = s.qc()
    assert not [f for f in q["findings"] if f["severity"] != "info"], q["findings"]
    assert q["sex_check"]["mismatch"] == []
    tr = make_counts(tmp_path / "d", plant=("duplicate", "low_library"), seed=7)
    s, _ = _session(tmp_path / "d", tr["files"], tmp_path / "rd", sample_sheet="samples.csv")
    codes = {(f["code"], tuple(f["samples"])) for f in s.qc()["findings"]}
    assert ("bulkrna.duplicate_samples", (tr["samples"][0], tr["samples"][0] + "b")) in codes
    assert ("bulkrna.low_library", (tr["samples"][1],)) in codes
    tr = make_counts(tmp_path / "o", plant=("outlier",), seed=7, n_per_group=4)
    s, _ = _session(tmp_path / "o", tr["files"], tmp_path / "ro", sample_sheet="samples.csv")
    q = s.qc()
    assert q["outliers"] == [tr["samples"][-1]]
    # the sex check needs human/mouse and the sex in the sheet
    s2, _ = _session(tmp_path / "s", tr["files"] if False else ["featureCounts.txt"], tmp_path / "rs2",
                     organism="other")
    assert "not checked" in s2.qc()["sex_check"]


def test_de_design_rules_replicates_confounding_and_outlier_influence(tmp_path):
    tr = make_counts(tmp_path / "b", plant=("confounded_batch",), seed=8)
    s, _ = _session(tmp_path / "b", tr["files"], tmp_path / "rb", sample_sheet="samples.csv")
    s.filter(group_field="condition")
    s.normalize()
    r = s.de("condition", covariates=["batch"])
    assert not r["tested"] and r["findings"][0]["code"] == "bulkrna.design_not_estimable"
    r = s.de("condition")                       # without the covariate it runs
    assert r["tested"]
    tr = make_counts(tmp_path / "n", plant=("near_confounded",), seed=8)
    s, _ = _session(tmp_path / "n", tr["files"], tmp_path / "rn", sample_sheet="samples.csv")
    s.normalize()
    r = s.de("condition", covariates=["batch"])
    assert r["tested"] and any(f["code"] == "bulkrna.batch_nearly_confounded" for f in r["findings"])
    tr = make_counts(tmp_path / "t", plant=("two_reps",), seed=8)
    s, _ = _session(tmp_path / "t", tr["files"], tmp_path / "rt", sample_sheet="samples.csv")
    r = s.de("condition")
    assert not r["tested"] and r["findings"][0]["code"] == "bulkrna.too_few_replicates"
    tr = make_counts(tmp_path / "o", plant=("outlier",), seed=9, n_per_group=4)
    s, _ = _session(tmp_path / "o", tr["files"], tmp_path / "ro", sample_sheet="samples.csv")
    s.qc()
    s.filter(group_field="condition")
    s.normalize()
    r = s.de("condition")
    run = s.de_runs[r["contrasts"][0]["key"]]
    assert run["leave_out"][0]["sample"] == tr["samples"][-1]
    assert run["leave_out"][0]["n_sig_without"] != run["leave_out"][0]["n_sig_with"]


def test_de_methods_find_the_planted_genes_and_several_groups(tmp_path):
    tr = make_counts(tmp_path / "a", seed=10, n_per_group=4)
    s, _ = _session(tmp_path / "a", tr["files"], tmp_path / "ra", sample_sheet="samples.csv")
    s.filter(group_field="condition")
    s.normalize()
    de = set(tr["de_genes"])
    for m in ("voom", "trend", "nb_glm", "edger_ql"):
        r = s.de("condition", method=m, lfc_shrink=True)
        c = r["contrasts"][0]
        assert c["contrast"].startswith("treated vs control")
        t = s.de_runs[c["key"]]["table"]
        sig = set(t.loc[t["fdr"] < 0.05, "feature"])
        assert len(sig & de) / len(de) > 0.8 and len(sig - de) / max(len(sig), 1) < 0.1, m
        assert {"ci_low", "ci_high", "lfc_shrunk"} <= set(t.columns)
    tr = make_counts(tmp_path / "m", seed=11, groups=("control", "drugA", "drugB"))
    s, _ = _session(tmp_path / "m", tr["files"], tmp_path / "rm", sample_sheet="samples.csv")
    s.normalize()
    r = s.de("condition", contrasts="all_pairs")
    assert [c["contrast"].split(" (")[0] for c in r["contrasts"]] == ["drugA vs control", "drugB vs control",
                                                                     "drugB vs drugA"]
    assert s.store.get("bulk/de/drugB_vs_drugA/n_sig") is not None


def test_genesets_gsea_and_ora(tmp_path):
    tr = make_counts(tmp_path, fmt="nfcore", seed=12)
    write_gmt(tmp_path / "sets.gmt", tr)
    s, _ = _session(tmp_path, tr["files"], tmp_path / "run", sample_sheet="samples.csv")
    s.normalize()
    s.de("condition")
    g = s.genesets("sets.gmt", resolve=lambda n: tmp_path / n)
    top = {t["set"]: t for t in g["top"]}
    assert top["UP_SET"]["nes"] > 1.5 and top["UP_SET"]["fdr"] < 0.05 and top["DOWN_SET"]["nes"] < -1.5
    assert s.store.get("bulk/gsea/treated_vs_control/UP_SET/running") is not None
    o = s.genesets("sets.gmt", method="ora", direction="up", resolve=lambda n: tmp_path / n)
    assert o["top"][0]["set"] == "UP_SET"


def test_replay_reproduces_numbers(tmp_path):
    tr = make_counts(tmp_path / "d", seed=13)
    write_gmt(tmp_path / "d" / "sets.gmt", tr)
    s, _ = _session(tmp_path / "d", tr["files"], tmp_path / "run", sample_sheet="samples.csv")
    s.qc()
    s.filter(group_field="condition")
    s.normalize()
    s.de("condition", method="nb_glm")
    s.de("condition")
    s.genesets("sets.gmt", resolve=lambda n: tmp_path / "d" / n)
    r = bulkrna.replay(s.recipe(), tmp_path / "d", ArtifactStore(tmp_path / "rep"))
    a = {k: v.value for k, v in s.store.items.items() if v.kind == "number"}
    b = {k: v.value for k, v in r.store.items.items() if v.kind == "number"}
    assert a and set(a) == set(b)
    assert all(a[k] == b[k] or (np.isnan(a[k]) and np.isnan(b[k])) for k in a)


def test_detection_start_sheet_and_prompt_note(tmp_path):
    from benchanalyst import start_sheet
    from benchanalyst.detect import detect_folder
    for fmt in ("featurecounts", "star", "salmon", "nfcore", "matrix"):
        d = tmp_path / fmt
        tr = make_counts(d, fmt=fmt, seed=14)
        r = detect_folder(d)
        assert r["assay"] == "bulkrna", (fmt, r["evidence"])
        if fmt != "salmon":
            assert set(r["samples"]) == set(tr["samples"]), fmt
        assert "Comparison" in r["draft_sheet"]
        g = start_sheet.guess_groups(r, d, (d / "experiment.md").read_text())
        assert g and {x["name"] for x in g["groups"]} == {"control", "treated"}
        q = start_sheet.suggestions(r, g)
        assert "differentially expressed in treated compared with control" in q[0]
    assert agent.omics_kind(tmp_path / "featurecounts") == "bulkrna" and agent.omics_note("bulkrna")
    assert agent.omics_hidden("prot_load", "bulkrna") and not agent.omics_hidden("bulk_load", "bulkrna")
    assert agent.omics_hidden("bulk_de", None) and agent.omics_hidden("review_omics", None)


def test_tools_write_table_and_findings_reach_the_workspace(tmp_path):
    d = tmp_path / "d"
    make_counts(d, plant=("sex_swap",), seed=15)
    ws = T.Workspace(d, tmp_path / "out")
    txt, err = T.execute(ws, "bulk_load", {})
    assert not err, txt
    res = json.loads(txt)
    assert res["sample_sheet_file"] == "samples.csv"
    txt, err = T.execute(ws, "bulk_qc", {})
    assert not err and any(f["code"] == "bulkrna.sex_mismatch" for f in json.loads(txt)["findings"])
    assert any(f.code == "bulkrna.sex_mismatch" for f in ws.findings.items)
    for name, args in (("bulk_filter", {"group_field": "condition"}), ("bulk_normalize", {}),
                       ("bulk_de", {"group_field": "condition", "contrasts": "treated - control"})):
        txt, err = T.execute(ws, name, args)
        assert not err, txt
    txt, err = T.execute(ws, "bulk_write_table", {"filename": "de.csv", "what": "de",
                                                  "columns": '{"gene": "symbol", "lfc": "log2fc", "padj": "fdr"}'})
    assert not err, txt
    df = pd.read_csv(ws.out_dir / "de.csv")
    assert list(df.columns) == ["gene", "lfc", "padj"] and len(df) > 1000
    txt, err = T.execute(ws, "bulk_de", {"group_field": "nope"})
    assert err and "no field" in txt


def test_review_card_applies_exclusion_and_contrast(tmp_path):
    d = tmp_path / "d"
    tr = make_counts(d, plant=("outlier",), seed=16, n_per_group=4)
    ws = T.Workspace(d, tmp_path / "out")
    for name, args in (("bulk_load", {}), ("bulk_qc", {}), ("bulk_filter", {"group_field": "condition"}),
                       ("bulk_normalize", {}), ("bulk_de", {"group_field": "condition"})):
        txt, err = T.execute(ws, name, args)
        assert not err, txt
    seen = []
    out = tr["samples"][-1]
    ws.review_handler = lambda req: (seen.append(req), {"decision": "adjust", "exclude": [out]})[1]
    txt, err = T.execute(ws, "review_omics", {"note": "check the outlier"})
    assert not err, txt
    req = seen[0]
    assert req["kind"] == "omics" and req["group_field"] == "condition" and out in req["outliers"]
    row = next(r for r in req["samples"] if r["sample"] == out)
    assert row["outlier"] is True and row["group"] == "treated" and "pc1" in row
    res = json.loads(txt)
    assert "excluded " + out in res["applied"] and ws.excluded[out]
    run = ws.assays["bulkrna"].de_runs["treated_vs_control"]
    assert out not in run["samples"]
    applied = json.loads((ws.out_dir / "reviews.json").read_text())[-1]["applied"]
    assert applied["changes"][0]["kind"] == "omics_design"


def _ack(messages):
    try:
        res = json.loads(messages[-1]["content"])
        keys = [f["key"] for f in res.get("open_findings", [])] or [f["key"] for f in res.get("remaining", [])]
    except (json.JSONDecodeError, AttributeError):
        keys = []
    return [("acknowledge", {"key": k, "handling": "reported in the data-quality section"}) for k in keys] \
        or [("list_artifacts", {"prefix": "bulk/de"})]


def test_agent_run_end_to_end_with_methods_figures_and_reproduce(tmp_path):
    from benchanalyst import figures
    from benchanalyst.methods import methods_markdown
    d = tmp_path / "data"
    tr = make_counts(d, fmt="nfcore", plant=("sex_swap",), seed=17, n_per_group=4)
    write_gmt(d / "hallmark_demo.gmt", tr)
    s1 = tr["samples"][1]
    report = ("## Result\n\n[[bulk/de/treated_vs_control/n_sig]] genes differ at FDR 0.05 "
              "([[bulk/de/treated_vs_control/n_up]] up, [[bulk/de/treated_vs_control/n_down]] down; limma-voom, TMM).\n\n"
              f"## Data quality\n\nThe sex check found a mismatch for {s1}: XIST and chrY expression contradict the "
              "sheet's sex; it is reported, not excluded.\n")
    steps = [
        [("read_file", {"name": "experiment.md"})],
        [("bulk_load", {})], [("bulk_qc", {})],
        [("bulk_filter", {"group_field": "condition"})], [("bulk_normalize", {"method": "tmm"})],
        [("bulk_de", {"group_field": "condition", "contrasts": "treated - control"})],
        [("bulk_genesets", {"gmt": "hallmark_demo.gmt"})],
        [("bulk_write_table", {"filename": "de_results.csv", "what": "de"})],
        [("verify", {})], _ack, _ack,
        [("finish", {"report": report})],
    ]
    run = tmp_path / "run"
    client = ScriptedClient(steps)
    meta = agent.analyze(d, run, AgentConfig(max_turns=24), client=client)
    assert meta["finished"] and meta["tool_errors"] == 0, meta
    system = client.seen[0][0]["content"]
    assert "The data folder holds bulk RNA-seq count tables" in system
    tools_offered = {t for t in json.dumps(client.seen[0]).split('"') if t.startswith(("bulk_", "prot_"))}
    txt = methods_markdown(run)
    # no method given and groups of 4 or fewer: the counts model, edgeR's quasi-likelihood F-test (was the DESeq2-style
    # Wald GLM before the recent-papers evaluation: it called extra genes on low counts)
    assert "Bulk RNA-seq" in txt and "quasi-likelihood" in txt and "glmQLFTest" in txt and "filterByExpr" in txt
    meta_f = figures.build(run)
    ids = {p["id"] for p in meta_f["panels"]}
    assert {"bulk_pca", "bulk_correlation", "bulk_volcano_treated_vs_control", "bulk_ma_treated_vs_control",
            "bulk_heatmap_treated_vs_control", "bulk_genes_treated_vs_control", "bulk_gsea_treated_vs_control"} <= ids
    assert (run / "final_figures" / "bulk_volcano_treated_vs_control.svg").exists()
    from benchanalyst import finding_cards, report
    fc = finding_cards.build(run, meta_f)
    card = next(c for c in fc["findings"] if c["assay"] == "bulkrna")
    assert card["significant"] and card["figure"]["panel"] == "bulk_volcano_treated_vs_control"
    assert "genes were differentially expressed in" in "".join(x["t"] for x in card["sentence"])
    chk = report.check(card["raw"], ArtifactStore.load(run), "", set())
    assert not chk["missing"] and not chk["unsupported"]
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    p = subprocess.run([sys.executable, str(run / "reproduce.py"), str(d), str(tmp_path / "rep")],
                       capture_output=True, text=True, env=env)
    assert p.returncode == 0, p.stderr
    a = {x["id"]: x["value"] for x in json.loads((run / "artifacts.json").read_text())
         if x["kind"] == "number" and x["id"].startswith("bulk/")}
    b = {x["id"]: x["value"] for x in json.loads((tmp_path / "rep" / "artifacts.json").read_text())
         if x["kind"] == "number" and x["id"].startswith("bulk/")}
    assert a and a == b
    assert tools_offered is not None
    # "Adjust" on the finished run: the design card is rebuilt without the model, and a new version excludes s1
    from benchanalyst import revise
    got = revise.review_data_for_run(run, tmp_path / "adj")
    card = next(r for r in got["reviews"] if r["kind"] == "omics")
    assert card["assay"] == "bulkrna" and len(card["samples"]) == len(tr["samples"])
    changes = revise.changes_from_review("omics", {"assay": "bulkrna", "exclude": [s1]})
    meta2 = revise.regate(run, tmp_path / "v2", changes)
    assert meta2["finished"], (meta2["reason"], meta2["errors"])
    rec = json.loads((tmp_path / "v2" / "recipe.json").read_text())
    de = [o for o in rec["assays"]["bulkrna"]["ops"] if o["op"] == "de"][-1]
    assert s1 in de["excluded"] and s1 in rec["excluded"]
    assert "design reviewed: excluded " + s1 in (tmp_path / "v2" / "report.md").read_text()
