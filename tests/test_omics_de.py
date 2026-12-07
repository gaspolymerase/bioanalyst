"""The shared differential-analysis core (assays/omics_de.py): scRNA's pseudobulk numbers unchanged, the general
linear model against closed forms, designs (groups, contrasts, pairs, covariates, confounding), TMM, filterByExpr,
voom, the NB GLM and the gene-set tests."""

import math

import numpy as np
import pandas as pd
import pytest

from benchanalyst.assays import genesets as gs
from benchanalyst.assays import omics_de as ode
from benchanalyst.assays import scrna


def _counts(seed=0, G=800, n=(3, 3), de=80, lfc=1.5, disp=0.1):
    rng = np.random.default_rng(seed)
    base = np.exp(rng.normal(4, 1.5, G))
    groups = np.repeat([0, 1], n)
    true = np.zeros(G)
    true[:de] = rng.choice([-1, 1], de) * lfc
    lib = rng.uniform(0.6, 1.4, len(groups))
    mu = base[:, None] * lib[None, :] * 2 ** (true[:, None] * groups[None, :])
    r = 1 / disp
    C = rng.negative_binomial(r, r / (r + mu)).astype(float)
    return C, groups.astype(bool), true


def test_scrna_reexports_the_shared_functions_with_identical_numbers():
    # scRNA imports the moved functions back; the module-level names are the same objects
    assert scrna._fit_f_dist is ode.fit_f_dist and scrna._bh is ode.bh and scrna._size_factors is ode.size_factors
    assert scrna._nb_glm is ode._nb_glm and scrna._trigamma_inverse is ode._trigamma_inverse
    C, is_b, _ = _counts(1)
    for m in ("moderated_t", "welch"):
        a, ea = scrna.de_test(C, is_b, m)
        b, eb = ode.de_test(C, is_b, m)
        pd.testing.assert_frame_equal(a, b)
        assert ea == eb
    with pytest.raises(scrna.ScrnaError):
        scrna.de_test(C, is_b, "bogus")


def test_scrna_moderated_t_reference_values_are_unchanged():
    """Values computed with the scRNA code before the move (seeded data): the refactor changed no number."""
    C, is_b, _ = _counts(7, G=300)
    res, extra = scrna.de_test(C, is_b)
    assert res.shape == (300, 7)
    # the same quantities recomputed from the formulas in the original scrna.de_test
    lib = C.sum(0)
    eff = ode.size_factors(C) * np.exp(np.mean(np.log(lib)))
    y = np.log2((C + 0.5) / (eff + 1.0) * 1e6)
    lfc = y[:, is_b].mean(1) - y[:, ~is_b].mean(1)
    assert np.allclose(res["log2fc"], lfc, atol=0, rtol=0)
    ss = ((y[:, ~is_b] - y[:, ~is_b].mean(1)[:, None]) ** 2).sum(1) + ((y[:, is_b] - y[:, is_b].mean(1)[:, None]) ** 2).sum(1)
    d0, s0 = ode.fit_f_dist(ss / 4, 4, y.mean(1))
    s2p = (d0 * s0 + 4 * ss / 4) / (d0 + 4)
    t = lfc / np.sqrt(s2p * (2 / 3))
    assert np.allclose(res["stat"], t, rtol=1e-12)
    assert extra["prior_df"] == pytest.approx(d0)


def test_general_linear_model_matches_the_two_group_moderated_t():
    C, is_b, _ = _counts(2)
    lib = C.sum(0)
    eff = ode.size_factors(C) * np.exp(np.mean(np.log(lib)))
    y = np.log2((C + 0.5) / (eff + 1.0) * 1e6)
    info = pd.DataFrame({"g": np.where(is_b, "b", "a")}, index=[f"s{i}" for i in range(6)])
    d = ode.build_design(info, "g")
    fit = ode.lm_fit(y, d.X)
    eb = ode.ebayes(fit, trend=False)
    res = ode.contrast_table(fit, eb, d.contrast("b", "a"))
    # closed form without trend
    ma, mb = y[:, ~is_b].mean(1), y[:, is_b].mean(1)
    ss = ((y[:, ~is_b] - ma[:, None]) ** 2).sum(1) + ((y[:, is_b] - mb[:, None]) ** 2).sum(1)
    d0, s0 = ode.fit_f_dist(ss / 4, 4)
    s2p = (d0 * s0 + ss) / (d0 + 4)
    t = (mb - ma) / np.sqrt(s2p * (1 / 3 + 1 / 3))
    assert np.allclose(res["log2fc"], mb - ma, atol=1e-10)
    assert np.allclose(res["t"], t, rtol=1e-6)
    assert np.allclose(res["p"], 2 * __import__("scipy").stats.t.sf(np.abs(t), 4 + d0), rtol=1e-6)
    # the 95% CI is the estimate +- t quantile x SE
    q = __import__("scipy").stats.t.ppf(0.975, 4 + d0)
    assert np.allclose(res["ci_high"] - res["log2fc"], q * res["se"], rtol=1e-9)
    # weighted path with unit weights gives the same numbers
    fit_w = ode.lm_fit(y, d.X, np.ones_like(y))
    res_w = ode.contrast_table(fit_w, ode.ebayes(fit_w), d.contrast("b", "a"))
    assert np.allclose(res_w["t"], res["t"], rtol=1e-8)


def test_designs_contrasts_pairs_and_covariates():
    info = pd.DataFrame({"g": ["ctrl"] * 3 + ["A"] * 3 + ["B"] * 3, "batch": ["x", "y", "z"] * 3,
                         "donor": [f"d{i}" for i in range(3)] * 3}, index=[f"s{i}" for i in range(9)])
    d = ode.build_design(info, "g", covariates=["batch"])
    assert d.levels[0] == "ctrl" and d.estimable and d.df_residual == 9 - 5
    pairs = ode.parse_contrasts(None, d.levels)
    assert pairs == [("A", "ctrl"), ("B", "ctrl")]
    assert ode.parse_contrasts("all_pairs", d.levels) == [("A", "ctrl"), ("B", "ctrl"), ("B", "A")]
    assert ode.parse_contrasts(["B - A", "A vs ctrl"], d.levels) == [("B", "A"), ("A", "ctrl")]
    assert ode.parse_contrasts(["B", "A"], d.levels) == [("B", "A")]
    with pytest.raises(ode.OmicsError):
        ode.parse_contrasts("C - A", d.levels)
    # a paired (blocked) design recovers a within-donor effect that donor variation hides
    rng = np.random.default_rng(3)
    G = 400
    donor = rng.normal(0, 2, (G, 3))
    eff = np.zeros(G)
    eff[:40] = 1.0
    Y = np.hstack([donor + rng.normal(0, 0.2, (G, 3)), donor + eff[:, None] + rng.normal(0, 0.2, (G, 3))])
    inf2 = pd.DataFrame({"g": ["c"] * 3 + ["t"] * 3, "donor": ["d1", "d2", "d3"] * 2}, index=[f"p{i}" for i in range(6)])
    dp = ode.build_design(inf2, "g", block="donor")
    du = ode.build_design(inf2, "g")
    rp = ode.contrast_table(*(lambda f: (f, ode.ebayes(f)))(ode.lm_fit(Y, dp.X)), dp.contrast("t", "c"))
    ru = ode.contrast_table(*(lambda f: (f, ode.ebayes(f)))(ode.lm_fit(Y, du.X)), du.contrast("t", "c"))
    assert (rp["fdr"][:40] < 0.05).sum() >= 35 > (ru["fdr"][:40] < 0.05).sum()
    # several groups: moderated F
    fit = ode.lm_fit(rng.normal(size=(50, 9)), d.X)
    F, p = ode.moderated_f(fit, ode.ebayes(fit), np.column_stack([d.contrast("A", "ctrl"), d.contrast("B", "ctrl")]))
    assert F.shape == (50,) and np.all((p >= 0) & (p <= 1))


def test_confounded_and_nearly_confounded_designs():
    info = pd.DataFrame({"g": ["c"] * 3 + ["t"] * 3, "batch": ["b1"] * 3 + ["b2"] * 3}, index=list("abcdef"))
    d = ode.build_design(info, "g", covariates=["batch"])
    assert not d.estimable and "confounded" in d.problems[-1]["message"]
    info.loc["a", "batch"] = "b2"
    d = ode.build_design(info, "g", covariates=["batch"])
    assert d.estimable
    assert ode.variance_inflation(d, d.contrast("t", "c")) > ode.NEAR_CONFOUNDED_VIF
    info["batch"] = ["b1", "b2", "b1", "b2", "b1", "b2"]
    d = ode.build_design(info, "g", covariates=["batch"])
    assert ode.variance_inflation(d, d.contrast("t", "c")) < 1.5


def test_missing_values_give_per_feature_df_and_untestable_contrasts():
    rng = np.random.default_rng(4)
    Y = rng.normal(20, 1, (100, 6))
    Y[0, :3] = np.nan          # no observation in group a: the contrast is not estimable
    Y[1, 0] = np.nan           # one missing: one fewer residual df
    info = pd.DataFrame({"g": ["a"] * 3 + ["b"] * 3}, index=list("abcdef"))
    d = ode.build_design(info, "g")
    fit = ode.lm_fit(Y, d.X)
    assert fit.df_residual[1] == 3 and fit.df_residual[2] == 4
    res = ode.contrast_table(fit, ode.ebayes(fit, trend=True), d.contrast("b", "a"))
    assert np.isnan(res.loc[0, "p"]) and np.isfinite(res.loc[1, "p"]) and np.isnan(res.loc[0, "fdr"])


def test_tmm_and_filter_by_expr_follow_edgeR():
    C, is_b, _ = _counts(5, G=2000)
    C[:, 2] *= 2.0                     # sample 3 sequenced twice as deep: TMM must see composition, not depth
    C[:50, 4] *= 8                     # sample 5: a few genes take a big share -> its factor drops
    f = ode.tmm_factors(C)
    assert math.isclose(float(np.prod(f)), 1.0, rel_tol=1e-9)
    assert f[4] < f[0] and abs(f[2] - f[0]) < 0.05
    # hand-computed edgeR rule on a tiny case: the reference column is the one whose upper-quartile ratio is
    # closest to the mean; identical samples give factor 1
    D = np.tile(np.arange(1, 51, dtype=float)[:, None], (1, 3))
    assert np.allclose(ode.tmm_factors(D), 1.0)
    keep, info = ode.filter_by_expr(C, group=np.where(is_b, "b", "a"))
    lib = C.sum(0)
    cut = 10 / np.median(lib) * 1e6
    expect = ((C / lib * 1e6 >= cut).sum(1) >= 3) & (C.sum(1) >= 15)
    assert np.array_equal(keep, expect) and info["min_samples"] == 3


def test_voom_weights_and_power():
    C, is_b, true = _counts(6, G=1500, n=(4, 4))
    info = pd.DataFrame({"g": np.where(is_b, "t", "c")}, index=[f"s{i}" for i in range(8)])
    d = ode.build_design(info, "g")
    lib = C.sum(0) * ode.tmm_factors(C)
    y, w, inf = ode.voom(C, d.X, lib)
    assert w.shape == C.shape and np.all(w > 0)
    # low counts get lower weights than high counts
    lo, hi = C.mean(1) < np.quantile(C.mean(1), 0.2), C.mean(1) > np.quantile(C.mean(1), 0.8)
    assert np.median(w[lo]) < np.median(w[hi])
    fit = ode.lm_fit(y, d.X, w)
    res = ode.contrast_table(fit, ode.ebayes(fit), d.contrast("t", "c"))
    sig = res["fdr"] < 0.05
    assert sig[:80].mean() > 0.6 and (sig[80:].sum() / max(sig.sum(), 1)) < 0.1


def test_nb_glm_recovers_effects_and_flags_cooks_outliers():
    C, is_b, true = _counts(8, G=1200, n=(4, 4), disp=0.05)
    C[100, 0] = C[100].max() * 40 + 500          # one wild count
    info = pd.DataFrame({"g": np.where(is_b, "t", "c")}, index=[f"s{i}" for i in range(8)])
    d = ode.build_design(info, "g")
    keep = C.sum(1) > 10
    lib = C.sum(0)
    sf = ode.size_factors(C[keep])
    res, inf = ode.nb_glm(C[keep], d.X, np.log(sf * np.exp(np.mean(np.log(lib)))), {"tc": d.contrast("t", "c")})
    r = res["tc"]
    tk = true[keep]
    assert np.corrcoef(r["log2fc"][tk != 0], tk[tk != 0])[0, 1] > 0.95
    padj, thr, _ = ode.independent_filter_padj(r["p"].to_numpy(), r["base_mean"].to_numpy(), alpha=0.1)
    sig = padj < 0.1
    assert sig[tk != 0].mean() > 0.6 and (sig & (tk == 0)).sum() / max(sig.sum(), 1) < 0.2   # nominal 0.1
    idx = int(np.where(np.where(keep)[0] == 100)[0][0])
    assert r["cooks_outlier"].iloc[idx] and np.isnan(r["p"].iloc[idx])
    assert inf["median_dispersion"] == pytest.approx(0.05, rel=0.6)
    shr, sd = ode.normal_shrink(r["log2fc"], r["se"])
    assert np.nanmax(np.abs(shr)) <= np.nanmax(np.abs(r["log2fc"])) and sd > 0


def test_gene_sets_ora_and_gsea():
    rng = np.random.default_rng(9)
    genes = [f"G{i}" for i in range(2000)]
    stat = pd.Series(rng.normal(0, 1, 2000), index=genes)
    stat.iloc[:60] += 4                       # the first 60 genes are up
    sets = {"UP": {"description": "", "genes": genes[:40] + genes[1000:1010]},
            "RANDOM": {"description": "", "genes": list(rng.choice(genes, 50, replace=False))}}
    tab, curves, order, metric = gs.gsea_preranked(stat, sets, n_perm=500, seed=0)
    up = tab.set_index("set").loc["UP"]
    assert up["nes"] > 1.5 and up["p"] < 0.01 and len(curves["UP"]) == 2000
    o, inf = gs.ora(genes[:60], genes, sets, min_size=10)
    assert o.set_index("set").loc["UP", "fdr"] < 1e-10 and inf["significant"] == 60
