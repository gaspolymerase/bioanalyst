"""scRNA marker gates in shallow PBMC data (PROTOCOL.md 2026-12-31; developed on the development sets pbmc_hao,
pbmc_covid and pbmc_chip thinned to a median of 405 UMI per cell): CD8A and CD8B are then rarely both detected, so the
CD8 gate leaves most CD8 T cells undecided, and T cells inside an NK cluster kept the NK name. A cell the T-vs-NK gate
calls T that stays undecided between CD4 and CD8 is now 'T': it leaves an NK cluster as a T part, and stays in a T
cluster. Synthetic data only."""

import numpy as np

from benchanalyst.assays import scrna_subtypes as st

from test_round3_scrna import _session


def _drop(s, pop, who, genes, frac, seed=1):
    """Zero these genes in a share of one population's cells (detection lost at low depth)."""
    a = s.proc
    rng = np.random.default_rng(seed)
    X = a.X.tolil()
    cells = np.nonzero((pop.reindex(a.obs_names) == who).values)[0]
    pick = rng.choice(cells, int(frac * len(cells)), replace=False)
    for g in genes:
        j = list(a.var_names).index(g)
        for i in pick:
            X[i, j] = 0.0
    a.X = X.tocsr()
    s._ref_cache, s._mixed_cache = {}, {}


def test_undecided_t_cells_leave_an_nk_cluster_as_a_t_part(tmp_path, monkeypatch):
    s, pop = _session(tmp_path, {"CD8T": 150, "NK": 200, "B": 100, "mono": 100},
                      {"CD8T": "0", "NK": "0", "B": "1", "mono": "2"})
    _drop(s, pop, "CD8T", ["CD8B"], 0.9)        # one CD8 gene left in most CD8 T cells: the CD8 gate is undecided
    nk = "natural killer cell"
    g = s._gate_split("0", nk)
    cd8 = g[pop.reindex(g.index) == "CD8T"]
    assert (cd8 == "T").mean() >= 0.6 and (cd8 == "NK").mean() <= 0.05
    assert (g[pop.reindex(g.index) == "NK"] == "T").mean() <= 0.05
    grp = s.proc.obs["leiden"].astype(str)
    gp = s._gate_parts("0", nk, grp, "leiden", {"blood"})
    assert gp is not None
    lab = gp["cells"]
    t_cells = lab[pop.reindex(lab.index) == "CD8T"]
    assert (t_cells.map(st.lineage_of) == "T cell").mean() >= 0.8
    assert (lab[pop.reindex(lab.index) == "NK"] == nk).mean() >= 0.95
    # without the 'T' gate (evaluation switch) the CD8 T cells stay in the NK cluster, as before
    monkeypatch.setenv("BA_SCRNA_ABLATE", "no_gate_t")
    s._mixed_cache = {}
    old = s._gate_parts("0", nk, grp, "leiden", {"blood"})
    assert old is None or (old["cells"][pop.reindex(old["cells"].index) == "CD8T"] == nk).mean() >= 0.5


def test_undecided_t_cells_stay_in_a_t_cluster(tmp_path):
    s, pop = _session(tmp_path, {"CD4T": 300, "B": 100, "mono": 100}, {"CD4T": "0", "B": "1", "mono": "2"})
    _drop(s, pop, "CD4T", ["CD4", "CD40LG"], 0.9)
    name = "CD4-positive, alpha-beta T cell"
    g = s._gate_split("0", name)
    assert (g == "T").mean() >= 0.5
    grp = s.proc.obs["leiden"].astype(str)
    assert s._gate_parts("0", name, grp, "leiden", {"blood"}) is None
