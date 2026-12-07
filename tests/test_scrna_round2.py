"""scRNA changes from the round-2 diagnosis (eval/SCRNA-DIAGNOSIS-3.md): lineage vetoes on detection (not z-scores),
glutamatergic vs GABAergic as different types, subtype refinement by curated panels (with mixed clusters named part by
part when suggestions are accepted), CellTypist as evidence, and tissue-aware QC (per-sample MAD thresholds, tissue
mitochondrial ceilings, a finding when QC removes most of one population)."""

import json
import pickle

import anndata as ad
import numpy as np
import pandas as pd
import pytest

import benchanalyst.tools_scrna  # noqa: F401  (registers the scrna_* tools)
from benchanalyst import tools as T
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import scrna_celltypist as ctm
from benchanalyst.assays import scrna_subtypes as st
from benchanalyst.assays.scrna import CELL_TYPE, ScrnaError, ScrnaSession, _same_type, replay

# ------------------------------------------------------------------ a small vascular + immune dataset
POPS = {
    "artery": (["PECAM1", "CDH5", "VWF", "CLDN5", "EMCN"], ["GJA5", "HEY1", "SEMA3G", "FBLN5", "EFNB2", "DLL4"]),
    "vein": (["PECAM1", "CDH5", "VWF", "CLDN5", "EMCN"], ["ACKR1", "SELP", "NR2F2", "CCL14", "CPE", "SELE"]),
    "capillary": (["PECAM1", "CDH5", "VWF", "CLDN5", "EMCN"], ["CA4", "RGCC", "CD36", "FABP4", "BTNL9", "GPIHBP1"]),
    "smc": (["PDGFRB", "ACTA2", "TAGLN", "MYL9"], ["MYH11", "CNN1", "LMOD1", "MYOCD", "PLN", "RERGL", "DES"]),
    "pericyte": (["PDGFRB", "MYL9", "NOTCH3"], ["RGS5", "KCNJ8", "ABCC9", "HIGD1B", "NDUFA4L2", "COX4I2"]),
    "tcell": (["PTPRC", "CORO1A", "LCP1", "CD52"], ["CD3D", "CD3E", "CD3G", "CD2", "TRAC", "CD247", "IL7R", "CD8A"]),
}
MITO = ["MT-ND1", "MT-CO1", "MT-CO2", "MT-ATP6", "MT-CYB"]


def vascular_h5ad(path, n=180, seed=3, tissue="kidney", donors=3, high_mito_pop=None):
    rng = np.random.default_rng(seed)
    genes = sorted({g for a, b in POPS.values() for g in a + b}) + MITO + [f"FILL{i}" for i in range(400)]
    gi = {g: i for i, g in enumerate(genes)}
    base = rng.lognormal(-6.5, 1.0, len(genes))        # other populations' markers: detected in a few % of cells
    base[[gi[g] for a, b in POPS.values() for g in a + b]] = np.exp(-8.0)
    X, obs = [], []
    for p, (lin, sub) in POPS.items():
        rate = np.tile(base, (n, 1))
        rate[:, [gi[g] for g in lin]] = 2.5
        rate[:, [gi[g] for g in sub]] = 3.0
        mfrac = 0.35 if p == high_mito_pop else 0.03
        rate[:, [gi[g] for g in MITO]] = 0
        rate = rate / rate.sum(1, keepdims=True) * (1 - mfrac)
        rate[:, [gi[g] for g in MITO]] = mfrac / len(MITO)
        lib = rng.lognormal(np.log(3000), 0.3, n)
        X.append(rng.poisson(rate * lib[:, None]).astype(np.float32))
        for i in range(n):
            obs.append({"pop": p, "donor_id": f"d{i % donors}", "tissue": tissue})
    a = ad.AnnData(X=np.vstack(X), obs=pd.DataFrame(obs, index=[f"c{i}" for i in range(len(obs))]),
                   var=pd.DataFrame(index=genes))
    a.write_h5ad(path)
    return a


@pytest.fixture(scope="module")
def vasc(tmp_path_factory):
    root = tmp_path_factory.mktemp("r2")
    data = root / "task"
    data.mkdir()
    truth = vascular_h5ad(data / "v.h5ad", tissue="intercostal muscle")
    s = ScrnaSession(ArtifactStore(root / "run"))
    s.load(["v.h5ad"], lambda n: data / n, auto_sample_key=True)
    s.process(n_hvg=300, n_pcs=15, resolution=0.6)
    s.markers(n=5)
    return data, truth, s


# ------------------------------------------------------------------ words and vetoes
def test_lineage_words():
    assert st.lineage_of("Forebrain glutamatergic neuron") == "glutamatergic"
    assert st.lineage_of("Interneuron") == "GABAergic"
    assert st.lineage_of("classical monocyte") == "myeloid"
    assert st.lineage_of("Mast cells") == "mast cell"                  # not a T cell
    assert st.lineage_of("plasmacytoid dendritic cell") == "pDC"
    assert st.lineage_of("endothelial cell of lymphatic vessel") == "endothelial"
    assert st.lineage_of("kidney proximal tubule epithelial cell") == "epithelial"
    assert st.lineage_of("fibroblast") is None                         # not vetoed: mural cells share collagens
    assert not _same_type("glutamatergic neuron", "GABAergic neuron")  # round 2: organoid runs swapped them unremarked
    assert _same_type("Interneuron", "GABAergic neuron")


def _row(**det):
    genes = st.panel_genes()
    P = pd.DataFrame({g: [det.get(g, 0.0)] for g in genes}, index=["c"])
    return st.lineage_presence(P).loc["c"]


def test_vetoes_need_the_lineage_markers():
    # round 2 muscle: a skeletal-muscle cluster with a little ambient S100A8/9 was suggested 'classical monocyte'
    muscle = _row(ACTA2=0.6, DES=0.75, TAGLN=0.5, S100A8=0.2, S100A9=0.3, LYZ=0.1, PTPRC=0.02)
    v = st.veto("classical monocyte", muscle)
    assert v and "PTPRC" in v["reason"]
    assert st.veto("smooth muscle cell", muscle) is None
    # plasma cells carry little CD45: their own markers decide
    assert st.veto("plasma cell", _row(JCHAIN=0.9, MZB1=0.8, PTPRC=0.05)) is None
    assert st.veto("T cell", _row(PTPRC=0.8, CD3D=0.02, CD3E=0.01, MS4A1=0.9, CD79A=0.9))["lineage"] == "T cell"
    # lymphatic endothelium (round 2: z-scores against a mostly endothelial dataset ruled it out) keeps its name
    lymph = _row(CLDN5=0.86, PECAM1=0.5, CDH5=0.6, PROX1=0.8, CCL21=0.7, MMRN1=0.67, DCN=0.38)
    assert st.veto("endothelial cell of lymphatic vessel", lymph) is None
    assert st.veto("epithelial cell", lymph)["lineage"] == "epithelial"
    # glutamatergic vs GABAergic (round 2 forebrain organoid: GABAergic clusters named glutamatergic)
    gaba = _row(SNAP25=0.8, STMN2=0.9, GAD1=0.7, GAD2=0.6, DLX5=0.5, SLC17A6=0.05, NEUROD6=0.03)
    assert st.veto("Forebrain glutamatergic neuron", gaba)["other"] == "GABAergic"
    assert st.veto("GABAergic neuron", gaba) is None and st.veto("neuron", gaba) is None


def test_subtype_scores_pick_clear_subtypes_only():
    fam = st.panels()["families"]["endothelial"]
    P = pd.DataFrame(0.05, index=["a", "v", "c", "x"], columns=sorted(st.panel_genes()))
    P.loc["a", ["GJA5", "HEY1", "SEMA3G", "FBLN5"]] = 0.7
    P.loc["v", ["ACKR1", "SELP", "NR2F2", "CCL14"]] = 0.8
    P.loc["c", ["CA4", "RGCC", "CD36", "FABP4"]] = 0.75
    P.loc["x", ["GJA5", "HEY1", "ACKR1", "SELP"]] = 0.3          # half artery, half vein: no clear subtype
    S = st.subtype_scores(P, list(P.index), fam)
    assert st.pick_subtype(S.loc["a"])[0] == "endothelial cell of artery"
    assert st.pick_subtype(S.loc["v"])[0] == "vein endothelial cell"
    assert st.pick_subtype(S.loc["c"])[0] == "capillary endothelial cell"
    assert st.pick_subtype(S.loc["x"]) is None
    assert "glomerular capillary endothelial cell" not in S.columns          # kidney-only subtype, tissue unknown
    assert "glomerular capillary endothelial cell" in st.subtype_scores(P, list(P.index), fam, {"kidney"}).columns


def test_refinement_does_not_split_a_population_into_a_name_and_one_subtype(tmp_path):
    s = ScrnaSession(ArtifactStore(tmp_path))
    P = pd.DataFrame(0.02, index=["a", "b", "e1", "e2"], columns=sorted(st.panel_genes()))
    P.loc[["a", "b"], ["ACTA2", "TAGLN", "MYL9", "PDGFRB"]] = 0.9
    P.loc["a", ["ACTG2", "SYNPO2", "HAND2", "DES", "CNN1", "MYH11"]] = 0.9      # clearly visceral; b no subtype
    P.loc[["e1", "e2"], ["CDH5", "VWF", "CLDN5", "EMCN"]] = 0.9
    P.loc["e1", ["GJA5", "HEY1", "SEMA3G", "FBLN5"]] = 0.8
    P.loc["e2", ["ACKR1", "SELP", "NR2F2", "CCL14"]] = 0.8
    sug = {"a": {"label": "smooth muscle cell"}, "b": {"label": "smooth muscle cell"},
           "e1": {"label": "endothelial cell"}, "e2": {"label": "endothelial cell"}}
    s._refine(sug, P, st.lineage_presence(P), set(), None)
    # round-1 lung: one smooth-muscle population came out as 'visceral smooth muscle cell' and 'smooth muscle cell'
    assert sug["a"]["label"] == sug["b"]["label"] == "smooth muscle cell"
    assert sug["a"].get("reverted_from") == "visceral smooth muscle cell"
    assert (sug["e1"]["label"], sug["e2"]["label"]) == ("endothelial cell of artery", "vein endothelial cell")


def test_markers_result_fits_with_long_suggestion_notes():
    """Round-1 lung, scripted: 58 clusters with subtype notes made scrna_subcluster's result 12,025 characters, over the
    12,000 tool limit."""
    groups = [str(i) for i in range(60)]
    res = {"groupby": "leiden", "format": "gene (log2FC vs rest, % cells expressing in group vs rest)",
           "markers": {g: [f"GENE{j} (log2FC 3.21, 95% vs 12%)" for j in range(10)] for g in groups},
           "suggested": {g: "capillary endothelial cell (CA4 81%, RGCC 77%, CD36 70%); subtype of endothelial cell by its "
                            "panel (next vein endothelial cell, margin 0.21); CellTypist: Capillary 88%" for g in groups},
           "suggested_mapping": {g: "capillary endothelial cell" for g in groups}, "suggestion_rule": "rule"}
    out = ScrnaSession._fit_markers(res, 10, "scrna/markers/leiden")
    assert len(json.dumps(out)) <= 9000
    assert all(v.startswith("capillary endothelial cell") for v in out["suggested"].values())


# ------------------------------------------------------------------ in the session
def test_accepted_suggestions_name_subtypes_and_replay(vasc, tmp_path):
    data, truth, s = vasc
    res = s.annotate(accept_suggested=True)
    lab = pd.Series(s.proc.obs[CELL_TYPE].astype(str).values, index=s.proc.obs_names)
    by = pd.crosstab(truth.obs.loc[lab.index, "pop"], lab)
    major = by.idxmax(axis=1).to_dict()
    assert major["artery"] == "endothelial cell of artery"
    assert major["vein"] == "vein endothelial cell"
    assert major["capillary"] == "capillary endothelial cell"
    assert major["pericyte"] == "pericyte"
    assert "T cell" in major["tcell"]
    assert not [f for f in s.annot_findings if f.code == "scrna.label_contradicts_markers"]
    rep = s.subtype_report()
    assert any(c.get("family") == "endothelial" for c in rep["clusters"].values())
    r = replay(s.recipe(), data, ArtifactStore(tmp_path / "rep"))
    assert (r.table("cell_labels")["cell_type"].values == s.table("cell_labels")["cell_type"].values).all()
    assert res["n_cell_types"] >= 5


def test_wrong_lineage_label_is_blocked_with_a_fix(vasc):
    _, truth, s = vasc
    sug = s._suggestions()[0]
    endo = next(c for c, v in sug.items() if "endothelial" in v["label"])
    s.annotate(mapping={c: ("classical monocyte" if c == endo else v["label"]) for c, v in sug.items()})
    blk = [f for f in s.annot_findings if f.code == "scrna.label_contradicts_markers"]
    assert blk and blk[0].severity == "block" and blk[0].evidence["clusters"] == [endo]
    assert "PTPRC" in blk[0].message and "rename it" in blk[0].message
    assert blk[0].evidence["fix"][endo] == sug[endo]["label"]


def test_tissue_mito_ceiling_per_sample_filter_and_population_finding(tmp_path):
    data = tmp_path / "task"
    data.mkdir()
    vascular_h5ad(data / "k.h5ad", n=150, tissue="kidney", high_mito_pop="capillary")
    s = ScrnaSession(ArtifactStore(tmp_path / "run"))
    s.load(["k.h5ad"], lambda n: data / n, auto_sample_key=True)
    q = s.qc_summary(doublets=False, plot=False)
    assert q["suggested_thresholds"]["max_pct_mito"] >= 50            # kidney: tubule-like high-mito cells stay
    assert set(s.qc_suggested_per_sample) == {"d0", "d1", "d2"}
    s.filter(max_pct_mito=10)                                          # a fixed cutoff removes the high-mito type
    hit = [f for f in s.filter_findings if f.code == "scrna.qc_removes_cluster"]
    assert hit and "max_pct_mito" in hit[0].message
    s.filter(per_sample=True)
    assert not [f for f in s.filter_findings if f.code == "scrna.qc_removes_cluster"]
    n = s.adata.n_obs
    r = replay(s.recipe(), data, ArtifactStore(tmp_path / "rep"))
    assert r.adata.n_obs == n                                          # per-sample thresholds are in the recipe
    # outside the four tissues the pooled 5% floor applies as before
    s2 = ScrnaSession(ArtifactStore(tmp_path / "run2"))
    vascular_h5ad(data / "l.h5ad", n=60, tissue="lung")
    s2.load(["l.h5ad"], lambda n: data / n, auto_sample_key=True)
    assert s2.qc_summary(doublets=False, plot=False)["suggested_thresholds"]["max_pct_mito"] < 20


# ------------------------------------------------------------------ CellTypist
def _fake_model(folder, genes):
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    rng = np.random.default_rng(0)
    endo = [g for g in genes if g in ("PECAM1", "CDH5", "VWF", "CLDN5", "EMCN")]
    tcell = [g for g in genes if g in ("PTPRC", "CD3D", "CD3E", "CD2")]
    feats = endo + tcell
    Xtr = np.vstack([np.hstack([rng.normal(2, 0.3, (50, len(endo))), rng.normal(0, 0.3, (50, len(tcell)))]),
                     np.hstack([rng.normal(0, 0.3, (50, len(endo))), rng.normal(2, 0.3, (50, len(tcell)))])])
    y = np.array(["Endothelial cells"] * 50 + ["T cells"] * 50)
    sc = StandardScaler().fit(Xtr)
    clf = LogisticRegression(max_iter=500).fit(sc.transform(Xtr), y)
    clf.features = np.array(feats)
    (folder / "Test_Model.pkl").write_bytes(pickle.dumps({"Model": clf, "Scaler_": sc,
                                                           "description": {"version": "v0", "date": "2026"}}))


def test_celltypist_is_evidence_with_provenance(vasc, tmp_path, monkeypatch):
    data, _, s = vasc
    reg = json.loads(ctm.REGISTRY_FILE.read_text())
    reg["models"]["Test_Model"] = {"version": "v0", "date": "2026-01-01", "source": "test", "scope": "all",
                                   "licence": "test", "training_sources": [{"study": "Nobody 2026", "doi": "10/x"}]}
    monkeypatch.setattr(ctm, "registry", lambda: reg)
    monkeypatch.setenv(ctm.ENV_DIR, str(tmp_path))
    ws = T.Workspace(data, tmp_path / "out")
    ws.assays["scrna"] = s
    text, err = T.execute(ws, "scrna_celltypist", {"model": "Test_Model"})
    assert err and "download_models" in text                       # no model file: no download, the command instead
    _fake_model(tmp_path, list(map(str, s.proc.var_names)))
    text, err = T.execute(ws, "scrna_celltypist", {"model": "Test_Model"})
    assert not err, text
    res = json.loads(text)
    assert "Nobody 2026" in res["trained_on"] and res["votes"]
    assert s.store.get("scrna/celltypist/model").provenance["training_sources"].startswith("Nobody 2026")
    sug = s._suggestions()[0]
    t_cl = next(c for c, v in sug.items() if "T cell" in v["label"])
    s.annotate(mapping={c: ("endothelial cell" if c == t_cl else v["label"]) for c, v in sug.items()})
    codes = {f.code for f in s.annot_findings}
    assert "scrna.celltypist_disagrees" in codes and "scrna.label_contradicts_markers" in codes
    assert any(o["op"] == "run_celltypist" and o["model"] == "Test_Model" for o in s.ops)
    with pytest.raises(ScrnaError, match="unknown CellTypist model"):
        s.run_celltypist("No_Such_Model")
