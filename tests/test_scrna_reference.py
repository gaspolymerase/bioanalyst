"""The built-in marker reference: suggested cell types per cluster, accepting them, splitting mixed clusters, and
the label checks (from the eval-v1.1/v1.2 scRNA runs, where a weak model mislabeled clusters whose Wilcoxon markers
did not name their type)."""

import json

import numpy as np
import pandas as pd
import pytest
from sklearn.metrics import adjusted_rand_score

import benchanalyst.tools_scrna  # noqa: F401  (registers the scrna_* tools)
from benchanalyst import tools as T
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays.scrna import (CELL_TYPE, MARKERS_BUDGET, ScrnaError, ScrnaSession, canonical_type, replay)
from benchanalyst.assays.scrna_reference import (REFERENCE, family_parents, reference_for, score_groups,
                                                 tissue_tags)
from benchanalyst.synth_scrna import make_dataset, truth_dir

SYNTH_AS = {"T cell": "T", "CD4-positive, alpha-beta T cell": "T", "CD8-positive, alpha-beta T cell": "T",
            "B cell": "B", "natural killer cell": "NK", "classical monocyte": "mono",
            "conventional dendritic cell": "DC", "platelet": "platelet"}


@pytest.fixture(scope="module")
def processed(tmp_path_factory):
    root = tmp_path_factory.mktemp("ref")
    data = root / "task"
    info = make_dataset(data, seed=11, n_cells=300)
    s = ScrnaSession(ArtifactStore(root / "run"))
    s.load(info["files"], lambda n: data / n, sample_key=None, sample_sheet="samples.csv")
    s.process(n_hvg=500, n_pcs=20, resolution=0.5)
    return data, info, s, root


def test_canonical_words_match_whole_words():
    assert canonical_type("Mast cells") == "mast cell"            # was read as "t cell" (BAL run: false block)
    assert canonical_type("CD8+ T cells") == "T cell"
    assert canonical_type("Intraepithelial lymphocytes") is None   # not an epithelial cell
    assert canonical_type("hematopoietic precursor cell") is None  # not an OPC
    assert canonical_type("Oligodendrocyte precursor cell") == "OPC"
    assert canonical_type("Committed oligodendrocyte precursor") == "OPC"
    assert canonical_type("Lymphatic endothelial cell") == "endothelial"
    assert canonical_type("plasmacytoid dendritic cell") == "pDC"       # JCHAIN/MZB1+, but not a plasma cell
    assert canonical_type("conventional dendritic cell") == "myeloid"


def test_tissue_tags_and_reference_subsets():
    assert tissue_tags("cortex of kidney; renal medulla") == {"kidney"}     # 'cortex' alone is not brain
    assert tissue_tags("hippocampal formation") == {"brain"}
    assert tissue_tags("dental pulp") == set()
    broad = reference_for(set())
    assert "fibroblast" in broad and "T cell" in broad
    assert not any(REFERENCE[t].get("tissues") for t in broad)          # unknown tissue: cross-tissue types only
    brain = reference_for({"brain"})
    assert {"oligodendrocyte", "microglial cell", "glutamatergic neuron"} <= set(brain)
    assert "hepatocyte" not in brain and "Mueller cell" not in brain
    assert "basal cell" not in reference_for({"skin"}) and "keratinocyte" in reference_for({"skin"})
    par = family_parents(reference_for({"pancreas"}))
    assert par["CD4-positive, alpha-beta T cell"] == "T cell" and par["pancreatic acinar cell"] == "epithelial cell"
    for name, e in REFERENCE.items():                                    # every entry is usable
        assert len(e["markers"]) >= 3, name
        assert e.get("parent") in (None, *REFERENCE), name


def test_score_groups_picks_types_and_subtypes():
    """Three groups: CD8 T cells, B cells, and a group expressing the generic epithelial and acinar genes."""
    genes = ["CD3D", "CD3E", "CD3G", "CD2", "CD8A", "CD8B", "MS4A1", "CD79A", "CD79B", "CD19", "EPCAM", "KRT8",
             "KRT18", "PRSS1", "CPA1", "CELA3A", "CTRB1"] + [f"G{i}" for i in range(20)]
    rng = np.random.default_rng(0)
    n = 60
    X = rng.poisson(0.05, (3 * n, len(genes))).astype(float)
    col = {g: i for i, g in enumerate(genes)}
    for g in ["CD3D", "CD3E", "CD3G", "CD2", "CD8A", "CD8B"]:
        X[:n, col[g]] += rng.poisson(3, n)
    for g in ["MS4A1", "CD79A", "CD79B", "CD19"]:
        X[n:2 * n, col[g]] += rng.poisson(3, n)
    for g in ["EPCAM", "KRT8", "KRT18", "PRSS1", "CPA1", "CELA3A", "CTRB1"]:
        X[2 * n:, col[g]] += rng.poisson(3, n)
    groups = np.repeat(["a", "b", "c"], n)
    r = score_groups(np.log1p(X), genes, groups, reference_for({"pancreas"}))
    sug = r["suggested"]
    assert sug["a"]["label"] == "CD8-positive, alpha-beta T cell"       # child chosen over 'T cell'
    assert sug["b"]["label"] == "B cell"
    assert sug["c"]["label"] == "pancreatic acinar cell"                # over the generic 'epithelial cell'
    assert not sug["b"]["low_confidence"] and sug["b"]["margin"] > 0.2
    assert sug["a"]["markers"][0][1] > 0.8                              # % of cells with the top marker
    # without the tissue, the acinar type is not offered
    r2 = score_groups(np.log1p(X), genes, groups, reference_for(set()))
    assert r2["suggested"]["c"]["label"] == "epithelial cell"



def test_fetal_lung_tip_progenitors_are_not_called_type_ii():
    """Round 3's lung tip organoid (development since 2026-12-05): tip progenitors carry SFTPC like type II cells but
    not the mature type II genes. Under epithelial cell -> type II pneumocyte -> lung tip progenitor cell the
    suggestion goes down two levels; mature type II cells stay type II."""
    epi = ["EPCAM", "KRT8", "KRT18", "CDH1"]
    tip = ["SOX9", "ETV5", "TESC", "ID2", "SOX11"]
    mature = ["PGC", "SFTPA1", "SFTPA2", "CEACAM6", "HOPX", "LAMP3", "SFTPB", "NAPSA", "SLC34A2", "ABCA3"]
    genes = epi + ["SFTPC"] + tip + mature + [f"G{i}" for i in range(20)]
    rng = np.random.default_rng(1)
    n = 60
    X = rng.poisson(0.05, (2 * n, len(genes))).astype(float)
    col = {g: i for i, g in enumerate(genes)}
    for g in epi + ["SFTPC"]:
        X[:, col[g]] += rng.poisson(4, 2 * n)
    for g in tip:
        X[:n, col[g]] += rng.poisson(2, n)
    for g in mature:
        X[n:, col[g]] += rng.poisson(4, n)
    groups = np.repeat(["tip", "at2"], n)
    sug = score_groups(np.log1p(X), genes, groups, reference_for({"lung"}))["suggested"]
    assert sug["tip"]["label"] == "lung tip progenitor cell"
    assert sug["at2"]["label"] == "type II pneumocyte"
    # outside the lung the type is not offered
    assert "lung tip progenitor cell" not in reference_for(set())

def test_markers_suggest_and_annotate_accepts(processed):
    data, info, s, root = processed
    res = s.markers(n=5)
    assert set(res["suggested_mapping"]) == set(res["markers"])
    assert all("%" in v for v in res["suggested"].values())
    assert "accept_suggested" in res["suggestion_rule"]
    assert s.store.get("scrna/reference/version") is not None
    c0 = sorted(res["suggested_mapping"])[0]
    assert s.store.get(f"scrna/reference/leiden/{c0}/label").value == res["suggested_mapping"][c0]
    assert len(json.dumps(res)) <= MARKERS_BUDGET
    out = s.annotate(accept_suggested=True)
    truth = pd.read_csv(truth_dir(data) / "cells.csv").set_index("cell_id")
    lab = s.table("cell_labels").set_index("cell_id")
    assert adjusted_rand_score(truth.loc[lab.index, "cell_type"], lab["cell_type"]) > 0.8
    assert out["n_cell_types"] <= out["n_groups"] and out["source"].startswith("suggestions")
    assert set(SYNTH_AS.get(t, t) for t in out["cell_types"]) <= set(SYNTH_AS.values())
    assert not [f for f in s.annot_findings if f.code in ("scrna.label_contradicts_markers",
                                                          "scrna.label_differs_from_reference")]
    # the recorded op holds the full mapping, so a replay gives the same labels whatever the reference
    op = [o for o in s.ops if o["op"] == "annotate"][-1]
    assert op["accept_suggested"] and set(op["mapping"]) == set(res["markers"])
    assert op["own"] == []          # no cluster named by the caller: a replay splits the same clusters
    # a mapping changes some clusters; a label the reference disagrees with is a warning naming the suggestion
    b = next(c for c, t in res["suggested_mapping"].items() if t == "B cell")
    s.annotate(accept_suggested=True, mapping={b: "neuron"})
    assert [o for o in s.ops if o["op"] == "annotate"][-1]["own"] == [b]
    assert s.annotation["clusters"][[r["cluster"] for r in s.annotation["clusters"]].index(b)]["label"] == "neuron"
    warn = [f for f in s.annot_findings if f.code == "scrna.label_differs_from_reference"]
    assert warn and warn[0].severity == "warn" and warn[0].evidence["clusters"] == [b] and "B cell" in warn[0].message
    with pytest.raises(ScrnaError, match="do not exist now"):
        s.annotate(accept_suggested=True, mapping={"99": "T cell"})


def test_accept_suggested_needs_current_markers(tmp_path):
    data = tmp_path / "task"
    info = make_dataset(data, seed=12, n_cells=200)
    s = ScrnaSession(ArtifactStore(tmp_path / "run"))
    s.load(info["files"], lambda n: data / n, sample_sheet="samples.csv")
    s.process(n_hvg=500, n_pcs=20, resolution=0.5)
    with pytest.raises(ScrnaError, match="run scrna_markers"):
        s.annotate(accept_suggested=True)


def test_mixed_cluster_is_flagged_and_split(tmp_path):
    """A cluster holding two cell types (as under-clustering leaves them; here the B-cell and NK clusters are joined)
    is listed as mixed by scrna_markers; scrna_subcluster splits it and the suggestions on the new clusters
    recover the types."""
    data = tmp_path / "task"
    info = make_dataset(data, seed=13, n_cells=300)
    ws = T.Workspace(data, tmp_path / "run")

    def call(name, **args):
        text, err = T.execute(ws, name, args)
        assert not err, text
        return json.loads(text)
    call("scrna_load", sample_sheet="samples.csv")
    call("scrna_process", n_hvg=500, n_pcs=20, resolution=0.5)
    s = ws.assays["scrna"]
    first = call("scrna_markers", n=5)
    assert not first.get("mixed_clusters")
    b = next(c for c, t in first["suggested_mapping"].items() if t == "B cell")
    nk = next(c for c, t in first["suggested_mapping"].items() if t == "natural killer cell")
    lab = s.proc.obs["leiden"].astype(str).replace({nk: b})
    s.proc.obs["leiden"] = pd.Categorical(lab, categories=sorted(set(lab), key=int))
    s._ref_cache = {}
    n0 = s.proc.obs["leiden"].nunique()
    mk = call("scrna_markers", n=5)
    assert list(mk.get("mixed_clusters", {})) == [b], mk.get("suggested")
    assert "B cell" in mk["mixed_clusters"][b] and "natural killer cell" in mk["mixed_clusters"][b]
    assert f"scrna_subcluster(clusters=['{b}'])" in mk["suggestion_rule"]
    sub = call("scrna_subcluster", clusters=[b])
    assert sub["n_clusters"] > n0 and all(k.startswith(f"{b}.") for k in sub["subclustered"][b])
    assert set(sub["suggested_mapping"]) == set(s.proc.obs["leiden"].astype(str))
    parts = {sub["suggested_mapping"][k] for k in sub["subclustered"][b]}
    assert {"B cell", "natural killer cell"} <= parts
    call("scrna_annotate", accept_suggested=True)
    truth = pd.read_csv(truth_dir(data) / "cells.csv").set_index("cell_id")
    lab = s.table("cell_labels").set_index("cell_id")
    assert adjusted_rand_score(truth.loc[lab.index, "cell_type"], lab["cell_type"]) > 0.8
    from benchanalyst.methods import scrna_text
    txt = scrna_text(s.recipe(), [], {})
    assert "re-clustered within their own cells" in txt and "built-in reference of canonical markers" in txt
    with pytest.raises(ScrnaError, match="no cluster"):
        s.subcluster(["nope"])


def test_subcluster_clears_markers_and_replays(processed, tmp_path):
    data, info, s, root = processed
    s.markers(n=5)
    big = s.proc.obs["leiden"].astype(str).value_counts().index[0]
    s.subcluster([big], resolution=1.0)
    assert any(c.startswith(f"{big}.") for c in s.proc.obs["leiden"].astype(str).unique())
    with pytest.raises(ScrnaError, match="run scrna_markers"):
        s.annotate(accept_suggested=True)
    s.markers(n=5)
    s.annotate(accept_suggested=True)
    r = replay(json.loads(json.dumps(s.recipe())), data, ArtifactStore(tmp_path / "rep"))
    assert (r.proc.obs["leiden"].astype(str).values == s.proc.obs["leiden"].astype(str).values).all()
    assert (r.proc.obs[CELL_TYPE].astype(str).values == s.proc.obs[CELL_TYPE].astype(str).values).all()


def test_agent_run_with_suggestions_end_to_end(tmp_path):
    """The calls a model makes with the new tools, through the agent loop: markers with suggestions, a subcluster,
    annotate(accept_suggested=true), outputs, finish; no tool errors, and the exported reproduce.py replays the
    run (subcluster and the recorded mapping included) to the same stored numbers."""
    import subprocess
    import sys

    from benchanalyst import agent
    from benchanalyst.agent import AgentConfig
    from conftest import ScriptedClient
    data = tmp_path / "pbmc"
    make_dataset(data, seed=16, n_cells=250)

    def filt(messages):
        th = json.loads(messages[-1]["content"])["suggested_thresholds"]
        return [("scrna_filter", {k: v for k, v in th.items() if v is not None})]

    def split(messages):
        res = json.loads(messages[-1]["content"])
        assert res["suggested"] and "accept_suggested" in res["suggestion_rule"]
        mixed = sorted(res.get("mixed_clusters") or {}) or [max(res["markers"], key=lambda c: len(c))]
        return [("scrna_subcluster", {"clusters": mixed})]

    def ack_all(messages):
        res = json.loads(messages[-1]["content"])
        return [("acknowledge", {"key": f["key"], "handling": "noted"}) for f in res["open_findings"]] \
            or [("list_artifacts", {"prefix": "scrna/reference"})]

    report = ("Of [[scrna/load/n_cells]] cells, [[scrna/qc/n_cells_after_filter]] passed QC; clusters were named "
              "from the built-in marker reference.")
    steps = [
        [("read_file", {"name": "task.md"})],
        [("scrna_load", {"sample_sheet": "samples.csv"})],
        [("scrna_qc_summary", {"doublets": False})],
        filt,
        [("scrna_process", {"n_hvg": 500, "n_pcs": 20, "resolution": 0.5})],
        [("scrna_markers", {"n": 5})],
        split,
        [("scrna_annotate", {"accept_suggested": True})],
        [("scrna_pseudobulk_de", {"cell_type": "classical monocyte", "group_key": "condition", "group_a": "control",
                                  "group_b": "treated"})],
        [("scrna_write_table", {"filename": "cell_labels.csv", "what": "cell_labels"}),
         ("scrna_write_table", {"filename": "proportions.csv", "what": "proportions"}),
         ("scrna_write_table", {"filename": "de_monocyte.csv", "what": "de"}),
         ("scrna_write_table", {"filename": "suggested.csv", "what": "reference"})],
        [("verify", {})],
        ack_all,
        [("finish", {"report": report})],
    ]
    out = tmp_path / "run"
    client = ScriptedClient(steps)
    meta = agent.analyze(data, out, AgentConfig(max_turns=20), client=client)
    assert meta["finished"] and meta["tool_errors"] == 0, meta
    for m in client.seen[-1]:
        if m["role"] == "tool":
            assert "[truncated" not in m["content"]
    labels = pd.read_csv(out / "cell_labels.csv")
    truth = pd.read_csv(truth_dir(data) / "cells.csv").set_index("cell_id")
    kept = labels[labels["cell_type"] != "removed"]
    assert adjusted_rand_score(truth.loc[kept["cell_id"], "cell_type"], kept["cell_type"]) > 0.8
    assert {"group", "suggested", "score"} <= set(pd.read_csv(out / "suggested.csv").columns)
    ops = [o["op"] for o in json.loads((out / "recipe.json").read_text())["assays"]["scrna"]["ops"]]
    assert ops.index("subcluster") < ops.index("annotate") < ops.index("pseudobulk_de")
    p = subprocess.run([sys.executable, str(out / "reproduce.py"), str(data), str(tmp_path / "rep")],
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    a = {x["id"]: x["value"] for x in json.loads((out / "artifacts.json").read_text())
         if x["kind"] == "number" and x["id"].startswith("scrna/")}
    b = {x["id"]: x["value"] for x in json.loads((tmp_path / "rep" / "artifacts.json").read_text())
         if x["kind"] == "number" and x["id"].startswith("scrna/")}
    assert a and a == b


def test_doublets_skip_small_samples(tmp_path):
    """kidney_immune: 13 donors, one with fewer cells than scrublet's principal components, and scanpy's per-batch
    scrublet failed for every sample. Now the samples large enough are scored and the small one is named."""
    import anndata as ad
    data = tmp_path / "single"
    make_dataset(data, seed=14, n_samples_per_group=2, n_cells=250, layout="single")
    a = ad.read_h5ad(data / "cells.h5ad")
    keep = (a.obs["sample"] != "s4").values | (np.cumsum(a.obs["sample"] == "s4") <= 12)
    a[keep].copy().write_h5ad(data / "cells.h5ad")
    s = ScrnaSession(ArtifactStore(tmp_path / "run"))
    s.load(["cells.h5ad"], lambda n: data / n)
    q = s.qc_summary(doublets=True, plot=False)
    assert not q["doublets"].startswith("skipped"), q["doublets"]
    assert "s4" in q["doublets"]
    obs = s.loaded.obs
    assert obs.loc[obs["sample"] != "s4", "doublet_score"].notna().all()
    assert obs.loc[obs["sample"] == "s4", "doublet_score"].isna().all()
    s.filter(remove_doublets=True)           # usable with the partial calls


def test_qc_result_with_many_samples_stays_inside_the_budget(tmp_path):
    """bal_lung has 36 donors: the per-sample QC quantiles alone came to ~12,000 characters, the tool-result limit,
    so the suggested thresholds after them could be cut off."""
    data = tmp_path / "many"
    info = make_dataset(data, seed=15, n_samples_per_group=18, n_cells=40, n_genes=300)
    s = ScrnaSession(ArtifactStore(tmp_path / "run"))
    s.load(info["files"], lambda n: data / n)
    q = s.qc_summary(doublets=False, plot=False)
    assert len(s.sample_names()) == 36
    assert len(json.dumps(q, default=str)) < MARKERS_BUDGET + 1000
    assert q["suggested_thresholds"]["min_genes"] is not None and "samples_note" in q
    assert s.store.get(f"scrna/qc/{s.sample_names()[0]}/n_genes/p95") is not None    # all quantiles stored
    p = s.process(n_hvg=300, n_pcs=15, resolution=3.0)
    assert len(json.dumps(p, default=str)) < MARKERS_BUDGET + 1000 and p["n_clusters"] >= 2


def test_annotate_result_stays_inside_the_budget(processed):
    """Many clusters and samples: the annotate result shortens its rows and proportions instead of being cut."""
    data, info, s, root = processed
    s.process(n_hvg=500, n_pcs=20, resolution=4.0)
    s.markers(n=10)
    res = s.annotate(accept_suggested=True)
    assert len(json.dumps(res, default=str)) < 12000
    assert res["n_groups"] == s.proc.obs["leiden"].nunique()
