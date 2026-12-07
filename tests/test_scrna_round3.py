"""scRNA changes for v1.8 (eval/SCRNA-DIAGNOSIS-4.md): subtype scores above the ambient floor, a subtype panel's clear
support counts as support (no '(low confidence)' twin of one population), developing-kidney and striated-muscle
reference types, and the note when per-sample QC thresholds are overridden."""

import numpy as np
import pandas as pd

from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import scrna_subtypes as st
from benchanalyst.assays.scrna import ScrnaSession, _panel_confirms
from benchanalyst.assays.scrna_reference import reference_for, score_groups


def test_ambient_floor_removes_transcripts_detected_everywhere():
    """Round-2 airway: SCGB1A1 / SCGB3A1 in 98-100% of every cluster made basal cells score as club cells."""
    fam = st.panels()["families"]["airway_epithelium"]
    genes = sorted(st.panel_genes())
    P = pd.DataFrame(0.02, index=["basal", "club", "cil", "fib"], columns=genes)
    P[["SCGB1A1", "SCGB3A1"]] = 0.99                       # ambient: detected everywhere
    P.loc["club", ["SCGB1A1", "SCGB3A1"]] = 1.0
    P.loc["club", ["CYP2F1", "MSMB", "BPIFA1"]] = 0.6
    P.loc["basal", ["KRT5", "TP63", "KRT15", "S100A2"]] = 0.7
    P.loc["cil", ["FOXJ1", "TPPP3", "CAPS", "RSPH1"]] = 0.8
    corrected = st.ambient_corrected(P)
    assert corrected["SCGB1A1"].max() <= 1.0 and corrected.loc["basal", "SCGB1A1"] == 0.0
    S = st.subtype_scores(P, ["basal", "club", "cil"], fam, {"lung"})
    assert st.pick_subtype(S.loc["basal"])[0] == "respiratory basal cell"
    assert st.pick_subtype(S.loc["club"])[0] == "club cell"
    assert st.pick_subtype(S.loc["cil"])[0] == "multiciliated columnar cell of tracheobronchial tree"


def test_panel_support_counts_as_support():
    v = {"label": "radial glial cell", "subtype_scores": {"radial glial cell": 0.6, "astrocyte": 0.22},
         "family_lineage_ok": True}
    assert _panel_confirms(v)
    assert not _panel_confirms({**v, "family_lineage_ok": False})     # lineage absent (round-2 airway fibroblasts)
    assert not _panel_confirms({**v, "subtype_scores": {"radial glial cell": 0.32, "astrocyte": 0.29}})
    assert not _panel_confirms({**v, "label": "astrocyte"})


def test_developing_kidney_types_only_for_fetal_tissue():
    assert "nephron progenitor cell" in reference_for({"kidney", "developing"})
    assert "nephron progenitor cell" not in reference_for({"kidney"})
    assert "ureteric bud cell" not in reference_for({"developing"})          # kidney only
    assert st.is_developing("14th week post-fertilization stage") and not st.is_developing("65-year-old stage")


def test_striated_muscle_types():
    assert "cardiac muscle cell" in reference_for({"heart"}) and "fast muscle cell" not in reference_for({"heart"})
    ref = reference_for(set())
    assert {"skeletal muscle fiber", "fast muscle cell", "slow muscle cell"} <= set(ref)
    genes = ["ACTA1", "CKM", "MB", "TTN", "NEB", "MYLPF", "TCAP", "DES", "MYH2", "MYH1", "ACTN3", "TNNT3", "TNNI2",
             "TNNC2", "MYH7", "TNNT1", "TNNI1", "TNNC1", "MYL3", "MYL2", "PTPRC", "COL1A1", "DCN", "LUM"]
    gi = {g: i for i, g in enumerate(genes)}
    rng = np.random.default_rng(0)
    X = rng.poisson(0.05, size=(300, len(genes))).astype(float)
    grp = np.repeat(["fast", "slow", "fib"], 100)
    for g in ["ACTA1", "CKM", "MB", "TTN", "NEB", "TCAP"]:
        X[:200, gi[g]] += rng.poisson(4, 200)
    for g in ["MYH2", "MYH1", "ACTN3", "TNNT3", "TNNI2", "TNNC2", "MYLPF"]:
        X[:100, gi[g]] += rng.poisson(4, 100)
    for g in ["MYH7", "TNNT1", "TNNI1", "TNNC1", "MYL3", "MYL2"]:
        X[100:200, gi[g]] += rng.poisson(4, 100)
    for g in ["COL1A1", "DCN", "LUM"]:
        X[200:, gi[g]] += rng.poisson(4, 100)
    res = score_groups(np.log1p(X), genes, grp, ref)
    assert res["suggested"]["fast"]["label"] == "fast muscle cell"
    assert res["suggested"]["slow"]["label"] == "slow muscle cell"


def test_a_family_split_into_subtypes_names_its_other_groups_by_their_clear_best(tmp_path):
    """Round 1 skin: suprabasal keratinocyte clusters were named, basal ones (basal score just under 0.30 but far ahead)
    stayed 'keratinocyte', and the one-population rule then reverted the split."""
    s = ScrnaSession(ArtifactStore(tmp_path))
    P = pd.DataFrame(0.02, index=["supra", "basal", "x"], columns=sorted(st.panel_genes()))
    P.loc[:, ["KRT5", "KRT14", "EPCAM", "KRT8"]] = 0.9
    P.loc["supra", ["KRT1", "KRT10", "KRTDAP", "DMKN", "SBSN"]] = 0.95
    P.loc["basal", ["KRT15", "COL17A1", "TP63"]] = 0.45
    P.loc["x", ["KRT1", "KRT15"]] = 0.3                     # no clear best: stays broad
    sug = {g: {"label": "keratinocyte"} for g in P.index}
    s._refine(sug, P, st.lineage_presence(P), {"skin"}, None)
    assert sug["supra"]["label"] == "suprabasal keratinocyte"
    assert sug["basal"]["label"] == "basal keratinocyte" and sug["basal"].get("consolidated")


def test_an_ambiguous_endothelial_subtype_is_not_merged_into_a_clear_one(tmp_path):
    """Round-2 muscle: a LYVE1+ ACKR1+ venous-like cluster (vein 0.54 vs lymphatic 0.52) took the 'lymphatic' name of a
    clearly lymphatic cluster."""
    s = ScrnaSession(ArtifactStore(tmp_path))
    P = pd.DataFrame(0.02, index=["lymph", "x", "vein", "cap"], columns=sorted(st.panel_genes()))
    P.loc[:, ["CDH5", "VWF", "CLDN5", "EMCN"]] = 0.9
    P.loc["lymph", ["PROX1", "CCL21", "MMRN1", "TFF3"]] = 0.85
    P.loc["x", ["PROX1", "TFF3", "LYVE1", "ACKR1", "SELP", "NR2F2", "CCL14"]] = 0.6
    P.loc["vein", ["ACKR1", "SELP", "NR2F2", "CCL14"]] = 0.85
    P.loc["cap", ["CA4", "RGCC", "CD36", "FABP4"]] = 0.85
    lab = "endothelial cell of lymphatic vessel"
    sug = {"lymph": {"label": lab}, "x": {"label": lab}, "vein": {"label": "endothelial cell"},
           "cap": {"label": "endothelial cell"}}
    s._refine(sug, P, st.lineage_presence(P), set(), None)
    assert sug["lymph"]["label"] == lab
    assert sug["x"]["label"] == "endothelial cell" and sug["x"].get("ambiguous")
    assert sug["vein"]["label"] == "vein endothelial cell"
    # the suggestion text works for generic names without a subtype margin (a KeyError here once dropped every
    # suggestion from scrna_markers' result)
    for v in sug.values():
        v.setdefault("markers", [("CDH5", 0.9)])
        v.setdefault("low_confidence", False)
        assert s._suggestion_text(v).startswith(v["label"])
    assert "cannot tell" in s._suggestion_text(sug["x"])
    assert "does not confirm" in s._suggestion_text({"label": "endothelial cell", "markers": [], "low_confidence": False,
                                                       "refined_from": lab, "unconfirmed": True})


def test_only_lineage_mixes_are_listed_for_splitting(tmp_path, monkeypatch):
    """v1.7 muscle r1: 12 scrna_subcluster and 22 scrna_process calls chasing mixed lists (subtype mixes and parts of
    split clusters), then the 80-turn limit."""
    from tests.test_scrna_round2 import vascular_h5ad
    data = tmp_path / "task"
    data.mkdir()
    vascular_h5ad(data / "v.h5ad", tissue="intercostal muscle")
    s = ScrnaSession(ArtifactStore(tmp_path / "run"))
    s.load(["v.h5ad"], lambda n: data / n, auto_sample_key=True)
    s.process(n_hvg=300, n_pcs=15, resolution=0.6)
    s.markers(n=5)
    fake = {"0": {"capillary endothelial cell": 60, "vein endothelial cell": 50},
            "1": {"T cell": 60, "pericyte": 50},
            "2.1": {"T cell": 40, "pericyte": 30}}
    monkeypatch.setattr(s, "_mixed", lambda groupby="leiden": fake)
    out = s._markers_suggestions("leiden")
    assert list(out["mixed_clusters"]) == ["1"]
    assert set(out["named_part_by_part"]) == {"0", "2.1"}
    assert "scrna_subcluster(clusters=['1'])" in out["suggestion_rule"]


def test_endothelial_subtypes_need_a_clearly_expressed_panel(tmp_path):
    """Round-2 heart: blood endothelium split into artery / capillary at panel scores <= 0.40, where the author (and
    v1.6) kept one endothelial cell; muscle, colorectum and kidney reach 0.54-0.84."""
    s = ScrnaSession(ArtifactStore(tmp_path))

    def run(level):
        P = pd.DataFrame(0.02, index=["a", "c", "l"], columns=sorted(st.panel_genes()))
        P.loc[:, ["CDH5", "VWF", "CLDN5", "EMCN"]] = 0.9
        P.loc["a", ["GJA5", "HEY1", "SEMA3G", "FBLN5"]] = level
        P.loc["c", ["CA4", "RGCC", "CD36", "FABP4"]] = level
        P.loc["l", ["PROX1", "CCL21", "MMRN1", "TFF3"]] = 0.85
        sug = {"a": {"label": "endothelial cell"}, "c": {"label": "endothelial cell"},
               "l": {"label": "endothelial cell of lymphatic vessel"}}
        s._refine(sug, P, st.lineage_presence(P), set(), None)
        return {g: v["label"] for g, v in sug.items()}

    strong = run(0.8)
    assert strong["a"] == "endothelial cell of artery" and strong["c"] == "capillary endothelial cell"
    weak = run(0.42)
    assert weak["a"] == weak["c"] == "endothelial cell"
    assert weak["l"] == "endothelial cell of lymphatic vessel"        # a reference type keeps its name


def test_brain_types():
    ref = reference_for({"brain"})
    assert "cerebellar granule cell" in ref and "choroid plexus epithelial cell" in ref
    assert "cerebellar granule cell" not in reference_for({"lung"})


def test_population_removed_by_max_counts_gets_a_count_suggestion(tmp_path):
    """v1.7 retina r2: ganglion cells removed by max_counts, the model changed the mito cutoff five times."""
    import anndata as ad
    rng = np.random.default_rng(2)
    genes = [f"G{i}" for i in range(400)] + ["MT-ND1", "MT-CO1"]
    blocks, obs = [], []
    for k, lib in ((0, 2000), (1, 2000), (2, 20000)):
        rate = np.full(len(genes), 1.0)
        rate[k * 50:(k + 1) * 50] = 30.0
        rate = rate / rate.sum()
        n = 150
        libs = rng.lognormal(np.log(lib), 0.2, n)
        blocks.append(rng.poisson(rate[None, :] * libs[:, None]).astype(np.float32))
        obs += [{"donor_id": f"d{i % 2}"} for i in range(n)]
    a = ad.AnnData(X=np.vstack(blocks), obs=pd.DataFrame(obs, index=[f"c{i}" for i in range(len(obs))]),
                   var=pd.DataFrame(index=genes))
    a.write_h5ad(tmp_path / "x.h5ad")
    s = ScrnaSession(ArtifactStore(tmp_path / "run"))
    s.load(["x.h5ad"], lambda n: tmp_path / n, auto_sample_key=True)
    s.filter(max_counts=8000)
    f = [x for x in s.filter_findings if x.code == "scrna.qc_removes_cluster"]
    assert f and "consider max_counts=" in f[0].message


def test_per_sample_thresholds_overridden_are_reported(tmp_path):
    import anndata as ad
    rng = np.random.default_rng(1)
    X = rng.poisson(1.0, size=(400, 300)).astype(np.float32)
    genes = [f"G{i}" for i in range(295)] + ["MT-ND1", "MT-CO1", "MT-CO2", "MT-ATP6", "MT-CYB"]
    obs = pd.DataFrame({"donor_id": [f"d{i % 2}" for i in range(400)]}, index=[f"c{i}" for i in range(400)])
    ad.AnnData(X=X, obs=obs, var=pd.DataFrame(index=genes)).write_h5ad(tmp_path / "x.h5ad")
    s = ScrnaSession(ArtifactStore(tmp_path / "run"))
    s.load(["x.h5ad"], lambda n: tmp_path / n, auto_sample_key=True)
    s.qc_summary(doublets=False, plot=False)
    res = s.filter(max_pct_mito=20, per_sample=True)
    assert "max_pct_mito" in res["per_sample_overridden"]
    assert "per_sample_overridden" not in s.filter(per_sample=True)
