"""scRNA annotation on PBMC (eval/RECENT-PAPERS-EVAL.md 'Next plan' item 7; PROTOCOL.md 2026-12-28; developed on the
PBMC development sets of eval/scrna_scripted.py): marker gates split T and NK cells that one cluster holds (naive CD4
and CD8 T cells, effector-memory CD8 T and NK cells); a part of a split cluster whose markers rule out the cluster's
type counts as its own type; a cluster whose markers rule out every type they support is called a mixed cluster, not
the best remaining type without markers (two B/T clusters were 'platelet (low confidence)'). Synthetic data only."""

import numpy as np
import pandas as pd
import pytest

import anndata as ad

from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import scrna_subtypes as st
from benchanalyst.assays.scrna import MIXED_PREFIX, ScrnaSession, is_mixed_label

T = ["CD3D", "CD3E", "CD3G", "TRAC", "CD2", "CD247", "LCK", "CD6", "IL7R", "LTB"]
POPS = {
    "CD4T": T + ["CD4", "CD40LG", "MAL", "CCR7"],
    "CD8T": T + ["CD8A", "CD8B", "CCL5", "GZMK"],
    "NK": ["GNLY", "NKG7", "KLRD1", "KLRF1", "PRF1", "NCAM1", "FCGR3A", "FCER1G", "SH2D1B", "CD247"],
    "B": ["MS4A1", "CD79A", "CD79B", "CD19", "BANK1", "CD22", "PAX5", "FCRL1", "CD74", "HLA-DRA"],
    "mono": ["CD14", "LYZ", "S100A8", "S100A9", "VCAN", "FCN1", "S100A12", "TYROBP", "FCER1G", "CSF1R", "AIF1"],
    "pDC": ["LILRA4", "CLEC4C", "IL3RA", "PTCRA", "SERPINF1", "SCT", "PLD4", "IRF7", "GZMB", "TCF4"],
    "plt": ["PPBP", "PF4", "GP9", "ITGA2B", "TUBB1", "GP1BB"],
}
IMM = ["PTPRC", "CORO1A", "LCP1", "CD53", "LAPTM5", "ARHGDIB", "CD52"]
MITO = ["MT-CO1", "MT-ND1", "MT-CO2"]


def pbmc_h5ad(path, sizes, seed=0, lib=None, strength=None):
    """Synthetic PBMC counts: each population expresses its markers (and the immune panel, not platelets) over a
    background of filler genes; three donors; tissue 'blood'. lib: {population: library size}; strength:
    {population: factor on its marker expression}."""
    rng = np.random.default_rng(seed)
    genes = sorted({g for v in POPS.values() for g in v} | set(IMM)) + MITO + [f"FILL{i}" for i in range(400)]
    gi = {g: i for i, g in enumerate(genes)}
    base = rng.lognormal(-6.5, 1.0, len(genes))
    base[[gi[g] for v in POPS.values() for g in v]] = np.exp(-8.5)
    X, obs = [], []
    for p, n in sizes.items():
        r = base.copy()
        r[[gi[g] for g in POPS[p]]] = 3.0 * (strength or {}).get(p, 1.0)
        if p != "plt":
            r[[gi[g] for g in IMM]] = 2.0
        r[[gi[g] for g in MITO]] = 0
        r = r / r.sum() * 0.97
        r[[gi[g] for g in MITO]] = 0.01
        size = rng.lognormal(np.log((lib or {}).get(p, 3000)), 0.3, n)
        X.append(rng.poisson(r[None, :] * size[:, None]).astype(np.float32))
        obs += [{"pop": p, "donor_id": f"d{i % 3}", "tissue": "blood"} for i in range(n)]
    a = ad.AnnData(X=np.vstack(X), obs=pd.DataFrame(obs, index=[f"c{i}" for i in range(len(obs))]),
                   var=pd.DataFrame(index=genes))
    a.write_h5ad(path)
    return a


def _session(tmp_path, sizes, groups, seed=0, lib=None, strength=None):
    """A processed session whose clusters are set by hand: groups maps each population to a cluster id."""
    data = tmp_path / "task"
    data.mkdir()
    truth = pbmc_h5ad(data / "p.h5ad", sizes, seed=seed, lib=lib, strength=strength)
    s = ScrnaSession(ArtifactStore(tmp_path / "run"))
    s.load(["p.h5ad"], lambda n: data / n, auto_sample_key=True)
    s.process(n_hvg=300, n_pcs=15, resolution=0.8)
    pop = truth.obs["pop"].reindex(s.proc.obs_names).astype(str)
    s.proc.obs["leiden"] = pd.Categorical(pop.map(groups))
    s._ref_cache, s._mixed_cache = {}, {}
    return s, pop


@pytest.fixture(scope="module")
def tnk(tmp_path_factory):
    """CD4 T, CD8 T and NK cells in one cluster ('0') next to B cells and monocytes."""
    sizes = {"CD4T": 160, "CD8T": 110, "NK": 80, "B": 120, "mono": 150}
    return _session(tmp_path_factory.mktemp("tnk"), sizes, {"CD4T": "0", "CD8T": "0", "NK": "0", "B": "1", "mono": "2"})


def test_marker_gates_split_cd4_cd8_and_nk_cells_of_one_cluster(tnk):
    s, pop = tnk
    g = s._gate_split("0", "CD4-positive, alpha-beta T cell")
    tab = pd.crosstab(g.fillna("-"), pop.reindex(g.index))
    assert tab.loc["NK", "NK"] >= 0.8 * 80 and tab.loc["CD8", "CD8T"] >= 0.8 * 110
    assert tab.loc["CD4", "CD4T"] >= 0.8 * 160
    wrong = sum(int(tab.loc[k, p]) for k, p in [("NK", "CD4T"), ("NK", "CD8T"), ("CD8", "CD4T"), ("CD4", "CD8T"),
                                                 ("CD8", "NK"), ("CD4", "NK")] if k in tab.index)
    assert wrong <= 0.03 * len(g)
    assert s._gate_split("1", "B cell") is None              # B cells are not gated


def test_gated_cluster_is_named_part_by_part(tnk):
    s, pop = tnk
    m = s._mixed_detail()
    assert "0" in m
    lineage = {lab: st.lineage_of(lab) for lab in m["0"]["parts"]}
    assert sorted(set(lineage.values())) == ["NK cell", "T cell"]
    cells = m["0"]["cells"]
    nk = cells[cells.map(lambda x: st.lineage_of(x) == "NK cell")]
    assert (pop.reindex(nk.index) == "NK").mean() >= 0.95
    cd8 = cells[cells.str.contains("CD8")]
    assert (pop.reindex(cd8.index) == "CD8T").mean() >= 0.95
    s.markers(n=5)
    ann = s.annotate(accept_suggested=True)
    row = next(r for r in ann["clusters"] if r["cluster"] == "0")
    assert len(row["split"]) >= 3                            # one cluster, three named parts
    assert "0" not in (s.markers(n=5).get("mixed_clusters") or {})    # one family: not sent to scrna_subcluster


def test_gates_correct_the_parts_of_a_reclustering(tnk):
    """PBMC development sets: a re-clustering split a CD8 T / CD4 CTL / NK cluster into parts of one family, each part
    mixing CD4 and CD8 T cells; the gates move each cell whose genes say otherwise."""
    s, pop = tnk
    grp = s.proc.obs["leiden"].astype(str)
    cells = grp.index[grp == "0"]
    base = pd.Series("CD8-positive, alpha-beta T cell", index=cells)
    gp = s._gate_parts("0", "CD8-positive, alpha-beta T cell", grp, "leiden", {"blood"}, base=base)
    assert gp is not None and gp["gated"]
    lab = gp["cells"]
    assert (lab[pop.reindex(cells) == "CD4T"].map(st.lineage_of) == "T cell").all()
    assert (lab[pop.reindex(cells) == "CD4T"].str.contains("CD4")).mean() >= 0.8
    assert (lab[pop.reindex(cells) == "NK"].map(st.lineage_of) == "NK cell").mean() >= 0.8
    assert (lab[pop.reindex(cells) == "CD8T"] == "CD8-positive, alpha-beta T cell").mean() >= 0.95


def test_a_pure_t_cluster_is_not_split_by_ambient_cd8_reads(tmp_path):
    """CD8A/CD8B reads singly in CD4 T cells (ambient) do not make a CD8 part: the CD8 gate needs both genes."""
    s, pop = _session(tmp_path, {"CD4T": 300, "B": 100, "mono": 100}, {"CD4T": "0", "B": "1", "mono": "2"})
    a = s.proc
    rng = np.random.default_rng(1)
    X = a.X.tolil()
    ci, cb = list(a.var_names).index("CD8A"), list(a.var_names).index("CD8B")
    t_cells = np.nonzero((a.obs["leiden"].astype(str) == "0").values)[0]
    for i in rng.choice(t_cells, 60, replace=False):     # 20% of the CD4 T cells carry one CD8 read
        X[i, ci if rng.random() < 0.5 else cb] = 1.0
    a.X = X.tocsr()
    grp = a.obs["leiden"].astype(str)
    assert s._gate_parts("0", "CD4-positive, alpha-beta T cell", grp, "leiden", {"blood"}) is None


def test_mixed_cluster_is_not_named_by_a_type_without_markers(tmp_path, monkeypatch):
    """Recent-papers RA PBMC run: two clusters of B and T cells, whose markers ruled out B and T names, were suggested
    the best remaining type, 'platelet (low confidence)'."""
    s, pop = _session(tmp_path, {"B": 120, "CD4T": 120, "mono": 150, "plt": 60},
                      {"B": "0", "CD4T": "0", "mono": "1", "plt": "2"})
    real = s._label_check

    def check(label, g, canon, pres, scores=None):
        if g == "0" and st.lineage_of(label) in ("B cell", "T cell", "NK cell", "ILC", "immune", "plasma cell"):
            return {"lineage": st.lineage_of(label), "reason": "test", "genes": []}
        return real(label, g, canon, pres, scores)
    monkeypatch.setattr(s, "_label_check", check)
    v = s._reference()["suggested"]["0"]
    assert is_mixed_label(v["label"]) and v["label"].startswith(MIXED_PREFIX)
    assert {"B cell", "T cell"} <= set(v["mixed_lineages"]) and "platelet" not in v["label"]
    sug, _ = s._suggestions()
    assert sug["0"]["label"] == v["label"]                   # not '... (low confidence)' nor a canonical fallback
    assert "possible doublets" in s._suggestion_text(sug["0"])
    assert sug["2"]["label"] == "platelet"                   # real platelets keep their name
    assert real(v["label"], "0", None, None) is None         # a mixed name is never vetoed


def test_a_low_scoring_part_that_rules_out_the_cluster_type_counts(tmp_path):
    """PBMC development set: a pDC cluster also held low-depth T cells (best type below the split score); the part was
    counted as pDC, so the cluster was not listed for splitting."""
    s, pop = _session(tmp_path, {"pDC": 100, "CD4T": 60, "B": 100, "mono": 120, "CD8T": 150},
                      {"pDC": "0", "CD4T": "0", "B": "1", "mono": "2", "CD8T": "3"}, lib={"CD4T": 1500},
                      strength={"CD4T": 0.001})
    mixed = s._mixed()
    assert "0" in mixed and len(mixed["0"]) == 2
    assert any(st.lineage_of(t) == "pDC" for t in mixed["0"]) and any(st.lineage_of(t) == "T cell" for t in mixed["0"])


def test_a_cluster_without_any_type_markers_is_unresolved_not_platelet(tmp_path, monkeypatch):
    """Cells whose lineage markers are barely detected (immune genes only), with their types ruled out, were given the
    best remaining type: a platelet name at a score near 0."""
    s, pop = _session(tmp_path, {"CD4T": 60, "B": 100, "mono": 120, "CD8T": 150, "plt": 60},
                      {"CD4T": "0", "B": "1", "mono": "2", "CD8T": "3", "plt": "4"}, lib={"CD4T": 1500},
                      strength={"CD4T": 0.0005})
    real = s._label_check

    def check(label, g, canon, pres, scores=None):
        if g == "0" and st.lineage_of(label) is not None:
            return {"lineage": st.lineage_of(label), "reason": "test", "genes": []}
        return real(label, g, canon, pres, scores)
    monkeypatch.setattr(s, "_label_check", check)
    sug, _ = s._suggestions()
    assert is_mixed_label(sug["0"]["label"]) and "platelet" not in sug["0"]["label"]
    assert sug["4"]["label"] == "platelet"


def test_a_small_part_of_another_lineage_is_split_off_a_large_cluster(tmp_path):
    """Recent-papers RA PBMC run: dendritic cells stayed inside a large CD4 T cluster. A part of another lineage needs
    5% of the cluster (SPLIT_LINEAGE_FRAC), not the 15% two subtypes of one lineage need."""
    s, pop = _session(tmp_path, {"CD4T": 450, "pDC": 45, "B": 100, "mono": 120},
                      {"CD4T": "0", "pDC": "0", "B": "1", "mono": "2"})
    mixed = s._mixed()
    assert "0" in mixed and any(st.lineage_of(t) == "pDC" for t in mixed["0"])
    assert "0" in (s.markers(n=5).get("mixed_clusters") or {})        # a lineage mix: listed for scrna_subcluster
