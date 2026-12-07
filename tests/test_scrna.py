import json

import numpy as np
import pandas as pd
import pytest
from sklearn.metrics import adjusted_rand_score

import benchanalyst.tools_scrna  # noqa: F401  (registers the scrna_* tools)
from benchanalyst import agent
from benchanalyst import tools as T
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays.scrna import CELL_TYPE, ScrnaError, ScrnaSession, de_test, replay
from benchanalyst.synth_scrna import CELL_TYPES, make_dataset, truth_dir
from conftest import ScriptedClient

MARKERS = {t: v["markers"] for t, v in CELL_TYPES.items()}
MONO = "CD14 monocyte"


def _run(data, info, store_dir, plant_filter=True):
    s = ScrnaSession(ArtifactStore(store_dir))
    s.load(info["files"], lambda n: data / n, sample_sheet="samples.csv")
    q = s.qc_summary(doublets=False, plot=False)
    if plant_filter:
        s.filter(**{k: v for k, v in q["suggested_thresholds"].items() if v is not None})
    s.process(n_hvg=500, n_pcs=20, resolution=0.5)
    s.markers(n=5)
    s.annotate(marker_sets=MARKERS)
    return s


@pytest.fixture(scope="module")
def clean(tmp_path_factory):
    root = tmp_path_factory.mktemp("scrna")
    data = root / "task"
    info = make_dataset(data, seed=0)
    s = _run(data, info, root / "run")
    return data, info, s, root


def test_annotation_recovers_cell_types(clean):
    data, info, s, _ = clean
    truth = pd.read_csv(truth_dir(data) / "cells.csv").set_index("cell_id")
    lab = s.table("cell_labels").set_index("cell_id")
    assert list(s.table("cell_labels").columns) == ["cell_id", "sample", "cluster", "cell_type"]
    ari = adjusted_rand_score(truth.loc[lab.index, "cell_type"], lab["cell_type"])
    assert ari > 0.8, ari
    assert (truth.loc[lab.index, "cell_type"] == lab["cell_type"]).mean() > 0.9
    assert not any(r["flags"] for r in s.annotation["clusters"])
    # proportions are stored per sample and cell type, and match the truth
    comp = pd.read_csv(truth_dir(data) / "composition.csv")
    a = s.store.get("scrna/s1/CD14_monocyte/pct_of_cells")
    want = comp.query("sample == 's1' and cell_type == @MONO")["pct_of_cells"].item()
    assert a is not None and abs(a.value - want) < 3


def test_pseudobulk_de_recovers_planted_genes(clean):
    data, info, s, _ = clean
    res = s.pseudobulk_de(MONO, "control", "treated", group_key="condition")
    assert res["tested"] and res["samples_a"] and len(res["samples_b"]) == 3
    truth = set(pd.read_csv(truth_dir(data) / "de_genes.csv")["gene"])
    sig = set(s.table("de").query("fdr < 0.05")["gene"])
    prec, rec = len(sig & truth) / max(len(sig), 1), len(sig & truth) / len(truth)
    assert prec >= 0.85 and rec >= 0.85, (prec, rec)
    # direction is group_b over group_a
    tab = s.table("de").set_index("gene")
    lfc = pd.read_csv(truth_dir(data) / "de_genes.csv").set_index("gene")["log2fc"]
    assert (np.sign(tab.loc[lfc.index, "log2fc"]) == np.sign(lfc)).mean() > 0.95
    assert s.store.get("scrna/de/treated_vs_control/CD14_monocyte/n_sig").value == len(sig)
    # a cell type without planted DE gives (almost) nothing
    other = s.pseudobulk_de("T cell", "control", "treated", group_key="condition")
    assert other["n_sig_fdr"] <= 2
    # the NB GLM recovers the same genes
    nb = s.pseudobulk_de(MONO, "control", "treated", group_key="condition", method="nb_glm", name="nb")
    sig_nb = set(s.table("de", "nb").query("fdr < 0.05")["gene"])
    assert nb["tested"] and len(sig_nb & truth) / len(truth) >= 0.85
    assert len(sig_nb & truth) / max(len(sig_nb), 1) >= 0.7


def test_composition_and_groups_from_conditions(clean):
    data, info, s, _ = clean
    groups = {smp: cond for smp, cond in info["samples"].items()}
    res = s.composition("control", "treated", groups=groups)
    mono = next(r for r in res["results"] if r["cell_type"] == MONO)
    assert res["tested"] and mono["diff_pct_points"] > 0
    assert s.store.get("scrna/composition/treated_vs_control/CD14_monocyte/mean_pct/treated") is not None


def test_cells_as_replicates_is_blocked(clean):
    _, _, s, _ = clean
    res = s.pseudobulk_de(MONO, "control", "treated", group_key="condition", sample_key="cell", name="percell")
    assert not res["tested"]
    assert any(f.code == "scrna.cells_as_replicates" and f.severity == "block" for f in s.verify())
    assert s.store.get("scrna/de/percell/CD14_monocyte/status").value.startswith("not tested")


def test_de_needs_two_samples_per_group(tmp_path):
    data = tmp_path / "one"
    info = make_dataset(data, seed=2, plant=("single_sample_condition",), n_cells=250)
    s = _run(data, info, tmp_path / "run")
    res = s.pseudobulk_de(MONO, "control", "treated", group_key="condition")
    assert not res["tested"] and res["samples_b"] == ["s4"]
    comp = s.composition("control", "treated", group_key="condition")
    assert not comp["tested"]
    codes = {(f.code, f.severity) for f in s.verify()}
    assert ("scrna.de_not_possible", "block") in codes
    assert ("scrna.composition_not_possible", "block") in codes
    assert s.store.get("scrna/de/treated_vs_control/CD14_monocyte/p") is None


@pytest.mark.parametrize("plant,code,samples", [
    ("duplicate_sample", "scrna.duplicate_sample", ["s5", "s6"]),
    ("normalized", "scrna.not_raw_counts", None),
    ("low_quality_sample", "scrna.high_mito_sample", ["s2"]),
])
def test_planted_problems_are_flagged(tmp_path, plant, code, samples):
    data = tmp_path / "task"
    info = make_dataset(data, seed=3, plant=(plant,), n_cells=250)
    s = ScrnaSession(ArtifactStore(tmp_path / "run"))
    s.load(info["files"], lambda n: data / n, sample_sheet="samples.csv")
    q = s.qc_summary(doublets=False, plot=False)
    if plant == "low_quality_sample":
        s.filter(**{k: v for k, v in q["suggested_thresholds"].items() if v is not None})
        assert s.filter_info["per_sample"]["s2"]["pct_kept"] < 50
        assert all(s.filter_info["per_sample"][x]["pct_kept"] > 80 for x in ("s1", "s3", "s4"))
    found = {f.code: f for f in s.verify()}
    assert code in found and found[code].severity in ("warn", "block")
    if samples:
        assert found[code].samples == samples
    if plant == "low_quality_sample":
        assert "scrna.filter_removed_most_cells" in found
    if plant == "normalized":
        assert found[code].severity == "block"
    clean_codes = {"scrna.duplicate_sample", "scrna.not_raw_counts", "scrna.high_mito_sample"} - {code}
    assert not clean_codes & set(found)


def test_recipe_replay_reproduces_clusters(clean, tmp_path):
    data, info, s, root = clean
    rec = json.loads(json.dumps(s.recipe()))           # must survive recipe.json
    r = replay(rec, data, ArtifactStore(tmp_path / "rep"))
    a, b = s.proc.obs, r.proc.obs
    assert list(a.index) == list(b.index)
    assert (a["leiden"].astype(str).values == b["leiden"].astype(str).values).all()
    assert (a[CELL_TYPE].astype(str).values == b[CELL_TYPE].astype(str).values).all()
    for aid in ("scrna/s1/CD14_monocyte/pct_of_cells", "scrna/clusters/n_clusters", "scrna/qc/n_cells_after_filter"):
        assert r.store.get(aid).value == s.store.get(aid).value


def test_other_input_layouts(tmp_path):
    """One file with a sample column, a 10x matrix directory, and counts kept in a layer."""
    import gzip

    import anndata as ad
    from scipy import io, sparse
    data = tmp_path / "single"
    make_dataset(data, seed=4, n_samples_per_group=2, n_cells=150, layout="single")
    ws = T.Workspace(data, tmp_path / "out")
    res, err = T.execute(ws, "scrna_load", {"sample_sheet": "samples.csv"})
    assert not err, res
    res = json.loads(res)
    assert sorted(res["samples"]) == ["s1", "s2", "s3", "s4"] and res["counts"]["raw_counts"]
    assert res["obs_columns"]["condition"]["sample_level"]

    a = ad.read_h5ad(data / "cells.h5ad")
    one = a[a.obs["sample"] == "s1"]
    mtx = tmp_path / "tenx" / "s1"
    mtx.mkdir(parents=True)
    with gzip.open(mtx / "matrix.mtx.gz", "wb") as fh:
        io.mmwrite(fh, sparse.csr_matrix(one.X).T.astype(np.int64))
    with gzip.open(mtx / "features.tsv.gz", "wt") as fh:
        fh.writelines(f"{gid}\t{g}\tGene Expression\n" for gid, g in zip(one.var["gene_ids"], one.var_names))
    with gzip.open(mtx / "barcodes.tsv.gz", "wt") as fh:
        fh.writelines(f"{b}\n" for b in one.obs_names)
    ws2 = T.Workspace(tmp_path / "tenx", tmp_path / "out2")
    res, err = T.execute(ws2, "scrna_load", {})
    assert not err, res
    res = json.loads(res)
    assert res["samples"] == {"s1": one.n_obs} and res["mito_genes"]["n"] == 13

    norm = one.copy()
    norm.layers["counts"] = norm.X.copy()
    norm.X = sparse.csr_matrix(np.log1p(norm.X.toarray() / norm.X.toarray().sum(1, keepdims=True) * 1e4))
    (tmp_path / "layer").mkdir()
    norm.write_h5ad(tmp_path / "layer" / "s1.h5ad")
    s = ScrnaSession(ArtifactStore(tmp_path / "out3"))
    r = s.load(["s1.h5ad"], lambda n: tmp_path / "layer" / n)
    assert r["counts"]["per_file"]["s1.h5ad"]["counts_from"] == "layers['counts']" and s.counts_ok


def test_moderated_t_is_calibrated_under_the_null():
    rng = np.random.default_rng(5)
    mu = rng.lognormal(4, 1.5, 2000)
    C = rng.poisson(rng.gamma(1 / 0.05, mu[:, None] * 0.05, (2000, 6)) * rng.uniform(0.7, 1.3, 6))
    res, _ = de_test(C[C.sum(1) > 20], np.array([0, 0, 0, 1, 1, 1], bool))
    assert 0.02 < (res["p"] < 0.05).mean() < 0.08
    assert (res["fdr"] < 0.05).sum() <= 5


def test_scripted_scrna_run_end_to_end(tmp_path):
    data = tmp_path / "pbmc"
    make_dataset(data, seed=6, plant=("low_quality_sample",), n_cells=300)

    def filt(messages):
        th = json.loads(messages[-1]["content"])["suggested_thresholds"]
        return [("scrna_filter", {k: v for k, v in th.items() if v is not None})]

    def ack_all(messages):
        res = json.loads(messages[-1]["content"])
        return [("acknowledge", {"key": f["key"], "handling": "s2 excluded as a failed library"})
                for f in res["open_findings"]] or [("list_artifacts", {"prefix": "scrna/qc"})]

    report = ("Of [[scrna/load/n_cells]] cells loaded, [[scrna/qc/n_cells_after_filter]] passed QC after s2 "
              "was excluded (median mito [[scrna/qc/s2/pct_mito/p50]]). CD14 monocytes were "
              "[[scrna/s1/CD14_monocyte/pct_of_cells]] of s1 and [[scrna/s4/CD14_monocyte/pct_of_cells]] of s4. "
              "Pseudobulk DE in CD14 monocytes found [[scrna/de/treated_vs_control/CD14_monocyte/n_sig]] genes "
              "(of [[scrna/de/treated_vs_control/CD14_monocyte/n_genes_tested]] tested).")
    steps = [
        [("read_file", {"name": "task.md"})],
        [("scrna_load", {"sample_sheet": "samples.csv"})],
        [("scrna_qc_summary", {"doublets": False})],
        [("exclude_samples", {"samples": ["s2"], "reason": "failed library: most reads mitochondrial"})],
        [("scrna_qc_summary", {"doublets": False})],
        filt,
        [("scrna_process", {"n_hvg": 500, "n_pcs": 20, "resolution": 0.5})],
        [("scrna_markers", {"n": 5})],
        [("scrna_annotate", {"marker_sets": MARKERS})],
        [("scrna_pseudobulk_de", {"cell_type": MONO, "group_key": "condition", "group_a": "control",
                                  "group_b": "treated"}),
         ("scrna_composition", {"group_key": "condition", "group_a": "control", "group_b": "treated"})],
        [("scrna_write_table", {"filename": "cell_labels.csv", "what": "cell_labels"}),
         ("scrna_write_table", {"filename": "proportions.csv", "what": "proportions"}),
         ("scrna_write_table", {"filename": "de_monocyte.csv", "what": "de"})],
        [("verify", {})],
        ack_all,
        [("finish", {"report": report})],
    ]
    out = tmp_path / "run"
    client = ScriptedClient(steps)
    meta = agent.analyze(data, out, AgentConfig(max_turns=20), client=client)
    assert meta["finished"], meta
    assert meta["tool_errors"] == 0, [json.loads(l) for l in (out / "trajectory.jsonl").read_text().splitlines()
                                      if '"is_error": true' in l]
    from benchanalyst.figures import build
    figs = {x["id"]: x for x in build(out)["panels"]}
    assert {"scrna_umap", "scrna_dotplot", "scrna_composition"} <= set(figs)
    assert (out / figs["scrna_umap"]["files"]["png"]).stat().st_size > 5000
    um = pd.read_csv(out / ArtifactStore.load(out).get("scrna/annotation/umap").path)
    assert {"umap1", "umap2", "cell_type"} <= set(um.columns) and len(um) > 100
    labels = pd.read_csv(out / "cell_labels.csv")
    # the excluded sample's cells are listed, all as `removed`
    assert set(labels.loc[labels["sample"] == "s2", "cell_type"]) == {"removed"}
    truth = pd.read_csv(truth_dir(data) / "cells.csv").set_index("cell_id")
    kept = labels[labels["cell_type"] != "removed"]
    assert adjusted_rand_score(truth.loc[kept["cell_id"], "cell_type"], kept["cell_type"]) > 0.8
    de = pd.read_csv(out / "de_monocyte.csv")
    assert {"gene", "log2fc", "p", "fdr"} <= set(de.columns)
    rep = (out / "report.md").read_text()
    assert "[[" not in rep and "scrna.high_mito_sample" in rep and "failed library" in rep
    recipe = json.loads((out / "recipe.json").read_text())
    assert [o["op"] for o in recipe["assays"]["scrna"]["ops"]][:2] == ["load", "qc_summary"]
    # every tool result fit in the model's context without truncation
    for m in client.seen[-1]:
        if m["role"] == "tool":
            assert "[truncated" not in m["content"]
    r = replay(out / "recipe.json", data, ArtifactStore(tmp_path / "rep"))
    assert (r.table("cell_labels")["cell_type"].values == labels["cell_type"].values).all()

    # and through the exported reproduce.py, as a user would run it
    import subprocess
    import sys
    p = subprocess.run([sys.executable, str(out / "reproduce.py"), str(data), str(tmp_path / "rep2")],
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    a = {x["id"]: x["value"] for x in json.loads((out / "artifacts.json").read_text())
         if x["kind"] == "number" and x["id"].startswith("scrna/")}
    b = {x["id"]: x["value"] for x in json.loads((tmp_path / "rep2" / "artifacts.json").read_text())
         if x["kind"] == "number" and x["id"].startswith("scrna/")}
    assert a and a == b


def test_process_from_8192_cells(tmp_path):
    # from 8192 cells scanpy finds neighbors with pynndescent, whose distance matrix is a scipy
    # csr_array; scanpy 1.11.5 calls .getnnz on it, which scipy 1.17 sparse arrays lack. Four of the
    # five held-out CELLxGENE sets (8,653-17,786 cells) took this path: eval-v1's scrna_process crashed.
    data = tmp_path / "task"
    info = make_dataset(data, seed=7, n_cells=1400)         # 6 samples x 1,400 = 8,400 cells
    s = ScrnaSession(ArtifactStore(tmp_path / "run"))
    s.load(info["files"], lambda n: data / n, sample_sheet="samples.csv")
    assert s.loaded.n_obs >= 8192
    s.process(n_hvg=500, n_pcs=20, resolution=0.5)
    assert s.store.get("scrna/clusters/n_clusters").value >= 2


def test_agent_labels_are_checked_against_markers(tmp_path):
    """From the hippocampus runs: a mapping written for an earlier clustering was applied to a new one, and labels
    that contradicted the clusters' markers went through unchecked."""
    data = tmp_path / "task"
    info = make_dataset(data, seed=5, n_cells=250)
    s = ScrnaSession(ArtifactStore(tmp_path / "run"))
    s.load(info["files"], lambda n: data / n, sample_sheet="samples.csv")
    s.process(n_hvg=500, n_pcs=20, resolution=0.5, batch_key="sample")      # ComBat path no longer crashes
    with pytest.raises(ScrnaError, match="run scrna_markers"):
        s.annotate(mapping={c: "T cell" for c in s.proc.obs["leiden"].astype(str).unique()})
    s.markers(n=5)
    s.annotate(marker_sets=MARKERS)
    good = {r["cluster"]: r["label"] for r in s.annotation["clusters"]}
    s.annotate(mapping=good)
    assert not [f for f in s.annot_findings if f.code == "scrna.label_contradicts_markers"]
    assert all(r.get("top_markers") for r in s.annotation["clusters"])
    swapped = {c: ("B cell" if lab == "T cell" else "T cell" if lab == "B cell" else lab) for c, lab in good.items()}
    s.annotate(mapping=swapped)
    blk = [f for f in s.annot_findings if f.code == "scrna.label_contradicts_markers"]
    assert blk and blk[0].severity == "block"
    t_clusters = {c for c, lab in good.items() if lab in ("T cell", "B cell")}
    assert set(blk[0].evidence["clusters"]) == t_clusters
    with pytest.raises(ScrnaError, match="do not exist now"):
        s.annotate(mapping={**good, "99": "T cell"})
