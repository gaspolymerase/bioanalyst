"""The random-intercept Tobit model for censored values in paired and repeated designs (stats_tobit_re.py), checked
against R's censReg and against the exact tests it reduces to without censoring, and its use through compare_groups.

Reference: censReg's tests/censRegPanelTest.R with its saved output (censReg on CRAN, tests/censRegPanelTest.RData.save
and .Rout.save): 15 firms x 4 years simulated in R (set.seed(123)); the data, nData, are read from the saved
workspace (tests/data/stats_reference/censreg_panel.csv). censReg(y ~ x1 + x2, data = pData) (left-censored at 0,
random intercept per firm, 8-point Gauss-Hermite quadrature): coefficients (-0.36562313, 1.680004, 2.24054376),
log sigma_mu -0.12954703, log sigma_nu -0.01240809, log-likelihood -73.19882302, standard errors (0.474457239,
0.209222302, 0.673888627, 0.258070377, 0.129689791). With left = 0 and right = 3 (yBoth): coefficients
(-0.235535702, 1.8933052, 1.97232581, 0.00177691472, 0.0528868689), log-likelihood -64.31272479, standard errors
(0.548605264, 0.301139705, 0.81911326, 0.277793559, 0.163015022).
"""

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy import integrate
from scipy import stats as sps

from benchanalyst import stats, stats_audit
from benchanalyst import tools as T
from benchanalyst.stats_tobit_re import TOBIT_RE_TEST, compare_tobit_re, tobit_re_fit

D = Path(__file__).parent / "data" / "stats_reference"


@pytest.fixture(scope="module")
def panel():
    d = pd.read_csv(D / "censreg_panel.csv")
    return d, np.c_[np.ones(len(d)), d.x1, d.x2]


def test_matches_censreg_left_censored(panel):
    d, X = panel
    y = d.y.to_numpy(float)
    f = tobit_re_fit(y, np.where(y <= 0, -1, 0), X, list(d.id), n_quad=8, adaptive=False)
    ref = [-0.36562313, 1.680004, 2.24054376, -0.12954703, -0.01240809]
    assert f["par"] == pytest.approx(ref, abs=2e-6)
    assert f["loglik"] == pytest.approx(-73.19882302, abs=1e-6)
    assert np.sqrt(np.diag(f["cov"])) == pytest.approx([0.474457239, 0.209222302, 0.673888627, 0.258070377,
                                                        0.129689791], rel=1e-4)
    assert f["converged"]


def test_matches_censreg_left_and_right_censored(panel):
    d, X = panel
    y = np.minimum(d.y.to_numpy(float), 3)
    st = np.where(y <= 0, -1, np.where(y >= 3, 1, 0))
    f = tobit_re_fit(y, st, X, list(d.id), n_quad=8, adaptive=False)
    assert f["par"] == pytest.approx([-0.235535702, 1.8933052, 1.97232581, 0.00177691472, 0.0528868689], abs=2e-6)
    assert f["loglik"] == pytest.approx(-64.31272479, abs=1e-6)
    assert np.sqrt(np.diag(f["cov"])) == pytest.approx([0.548605264, 0.301139705, 0.81911326, 0.277793559,
                                                        0.163015022], rel=1e-4)


def _exact_loglik(par, y, st, X, sid):
    """The log-likelihood by adaptive numerical integration (scipy quad), for checking the quadrature."""
    k = X.shape[1]
    b, su, se = par[:k], math.exp(par[k]), math.exp(par[k + 1])
    tot = 0.0
    for s in np.unique(sid):
        m = sid == s

        def f(u):
            z = (y[m] - X[m] @ b - u) / se
            ll = np.where(st[m] < 0, sps.norm.logcdf(z), np.where(st[m] > 0, sps.norm.logsf(z),
                                                                     sps.norm.logpdf(z) - math.log(se)))
            return math.exp(ll.sum()) * sps.norm.pdf(u, 0, su)
        v, _ = integrate.quad(f, -12 * su - 5, 12 * su + 5, limit=400, epsabs=1e-15)
        tot += math.log(v)
    return tot


def test_adaptive_quadrature_is_accurate(panel):
    d, X = panel
    y = d.y.to_numpy(float)
    st = np.where(y <= 0, -1, 0)
    sid = d.id.to_numpy()
    f = tobit_re_fit(y, st, X, list(sid))
    assert f["adaptive"] and f["loglik"] == pytest.approx(_exact_loglik(f["par"], y, st, X, sid), abs=1e-5)
    # a hard case: small within-subject noise, several subjects with both values censored (plain quadrature fails)
    rng = np.random.default_rng(1)
    lloq = float(sps.norm.ppf(0.3) * math.sqrt(2))
    for _ in range(5):
        u, e = rng.normal(0, 1, 6), rng.normal(0, 1, (6, 2))
    y2 = (u[:, None] + e).ravel()
    st2 = np.where(y2 < lloq, -1, 0)
    y2 = np.where(st2 < 0, lloq, y2)
    X2 = np.c_[np.ones(12), np.tile([0, 1], 6)]
    sid2 = np.repeat(np.arange(6), 2)
    f2 = tobit_re_fit(y2, st2, X2, list(sid2))
    assert f2["loglik"] == pytest.approx(_exact_loglik(f2["par"], y2, st2, X2, sid2), abs=1e-5)


def _data(n=7, levels=("A", "B"), seed=3, lloq=None, sd_u=2.0, shift=0.3):
    rng = np.random.default_rng(seed)
    u = rng.normal(0, sd_u, n)
    vals, cens, groups, subj = {}, {}, {}, {}
    for i in range(n):
        for j, g in enumerate(levels):
            k = f"{g}{i}"
            v = float(u[i] + shift * j + rng.normal())
            groups[k], subj[k] = g, f"s{i}"
            if lloq is not None and v < lloq:
                cens[k] = {"side": "below", "limit": lloq}
            else:
                vals[k] = v
    return vals, cens, groups, subj


def test_without_censoring_it_is_the_paired_t_test_and_the_rm_anova():
    from statsmodels.stats.anova import AnovaRM
    for seed in (3, 4, 5):
        vals, _, groups, subj = _data(seed=seed)
        res, _ = compare_tobit_re(vals, {}, groups, subj, "paired", ["A", "B"])
        ref, _ = stats.compare(vals, groups, "paired", subj, ["A", "B"])
        assert res["p"] == pytest.approx(ref["p"], abs=1e-5)
        assert res["effect"]["difference"] == pytest.approx(ref["effect"]["difference"], abs=1e-6)
        assert res["effect"]["ci_low"] == pytest.approx(ref["effect"]["ci_low"], abs=1e-4)
        assert res["df2"] == ref["n_pairs"] - 1
        vals, _, groups, subj = _data(seed=seed, levels=("A", "B", "C"))
        res, _ = compare_tobit_re(vals, {}, groups, subj, "repeated", ["A", "B", "C"])
        df = pd.DataFrame({"y": list(vals.values()), "g": [groups[k] for k in vals], "s": [subj[k] for k in vals]})
        a = AnovaRM(df, "y", "s", within=["g"]).fit().anova_table
        assert res["statistic"] == pytest.approx(a["F Value"].iloc[0], rel=1e-4)
        assert res["p"] == pytest.approx(a["Pr > F"].iloc[0], rel=1e-4) and len(res["pairwise"]) == 3


def test_boundary_subject_variance_is_the_independent_tobit():
    """Every subject has the same mean (y_B = 1 - y_A): the between-subject variance is estimated as zero and the
    model is the independent Tobit model."""
    rng = np.random.default_rng(8)
    vals, cens, groups, subj = {}, {}, {}, {}
    for i, d in enumerate(rng.normal(0, 1, 10)):
        for g, v in (("A", float(d)), ("B", float(1.0 - d))):
            k = f"{g}{i}"
            groups[k], subj[k] = g, f"s{i}"
            if v < -0.5:
                cens[k] = {"side": "below", "limit": -0.5}
            else:
                vals[k] = v
    assert cens
    res, found = compare_tobit_re(vals, cens, groups, subj, "paired", ["A", "B"])
    assert res["censored_model"]["sigma_subject"] == 0.0
    assert any(f.code == "stats.tobit_no_subject_variance" for f in found)
    keys = list(groups)
    y = np.array([vals.get(k, -0.5) for k in keys])
    X = np.c_[np.ones(len(keys)), [1.0 if k[0] == "B" else 0.0 for k in keys]]
    ind = stats.tobit_fit(y, np.array([-1 if k in cens else 0 for k in keys]), X)
    assert res["effect"]["difference"] == pytest.approx(ind["coef"][1], rel=1e-6)
    assert res["tested"] and 0 <= res["p"] <= 1


def test_refusals():
    vals, cens, groups, subj = _data(lloq=-1.0)
    with pytest.raises(stats.StatsError, match="subject"):
        compare_tobit_re(vals, cens, groups, {k: v for k, v in subj.items() if k != "A0"}, "paired", ["A", "B"])
    allc = {k: {"side": "below", "limit": 10.0} for k in groups if k.startswith("A")}
    with pytest.raises(stats.StatsError, match="every sample"):
        compare_tobit_re({k: v for k, v in vals.items() if k.startswith("B")}, allc, groups, subj, "paired",
                         ["A", "B"])
    with pytest.raises(stats.StatsError, match="no estimate|LLOQ or ULOQ"):
        compare_tobit_re(vals, {"A0": {"side": "below", "limit": None}}, groups, subj, "paired", ["A", "B"])
    res, found = compare_tobit_re(*_data(n=2, lloq=-1.0)[:3], _data(n=2)[3], "paired", ["A", "B"])
    assert not res["tested"] and found[0].code == "stats.too_few_replicates"


# ------------------------------------------------------------------ through compare_groups
def _ws(tmp_path, n=8, seed=5):
    rng = np.random.default_rng(seed)
    d = tmp_path / "data"
    d.mkdir(parents=True, exist_ok=True)
    ws = T.Workspace(d, tmp_path / "out")
    conds = {}
    for i in range(n):
        base = rng.normal(1.0, 0.6)
        for g, eff in (("pre", 0.0), ("post", 0.8)):
            s = f"{g}{i}"
            conds[s] = {"time": g, "mouse": f"m{i}"}
            v = float(math.exp(base + eff + rng.normal(0, 0.3)))
            if v < 2.5:
                ws.store.text(f"e/plate/{s}/status", "<LLOQ", "status", {"tool": "synthetic", "lloq": 2.5})
            else:
                ws.store.number(f"e/plate/{s}/conc", v, "pg/mL", f"conc of {s}", {"tool": "synthetic"})
    text, err = T.execute(ws, "record_conditions", {"conditions": conds})
    assert not err, text
    return ws


def test_compare_groups_paired_tobit(tmp_path):
    ws = _ws(tmp_path)
    args = {"name": "pt", "value_id": "e/plate/{sample}/conc", "group_field": "time", "design": "paired",
            "subject_field": "mouse", "order": ["pre", "post"], "transform": "log", "censored": "tobit"}
    text, err = T.execute(ws, "compare_groups", args)
    assert not err, text
    res = json.loads(text)
    st = ws.store
    assert res["test"] == TOBIT_RE_TEST and res["censored"]["method"] == "tobit"
    n_below = sum(1 for a in st.items.values() if a.id.endswith("/status"))
    assert n_below >= 2
    # the same model by hand
    keys = sorted(ws.conditions)
    vals = {k: st.get(f"e/plate/{k}/conc").value for k in keys if st.get(f"e/plate/{k}/conc")}
    y = np.array([math.log(vals[k]) if k in vals else math.log(2.5) for k in keys])
    status = np.array([0 if k in vals else -1 for k in keys])
    X = np.c_[np.ones(len(keys)), [1.0 if k.startswith("post") else 0.0 for k in keys]]
    subj = [ws.conditions[k]["mouse"] for k in keys]
    f1, f0 = tobit_re_fit(y, status, X, subj), tobit_re_fit(y, status, X[:, :1], subj)
    lr = 2 * (f1["loglik"] - f0["loglik"])
    m = len(keys) - 8
    F = math.expm1(lr / m) * (m - 1)
    assert st.get("stats/pt/p").value == pytest.approx(sps.f.sf(F, 1, m - 1), rel=1e-4)
    assert st.get("stats/pt/difference").value == pytest.approx(f1["coef"][1], rel=1e-4)
    assert st.get("stats/pt/ratio").value == pytest.approx(math.exp(f1["coef"][1]), rel=1e-4)
    assert st.get("stats/pt/censored/sigma_subject").value == pytest.approx(f1["sigma_u"], rel=1e-3)
    assert st.get("stats/pt/sensitivity/rank_p") is not None              # the Wilcoxon check next to it
    e = [x for x in stats_audit.tests(ws) if x["name"] == "pt"][-1]
    assert e["censored"]["method"] == "tobit" and e["design"] == "paired"


def test_compare_groups_repeated_tobit_and_rank_refusal(tmp_path):
    ws = _ws(tmp_path)
    text, err = T.execute(ws, "compare_groups", {"name": "rt", "value_id": "e/plate/{sample}/conc",
                                                 "group_field": "time", "design": "repeated",
                                                 "subject_field": "mouse", "order": ["pre", "post"],
                                                 "transform": "log", "censored": "tobit"})
    assert not err, text
    assert json.loads(text)["test"] == TOBIT_RE_TEST
    text, err = T.execute(ws, "compare_groups", {"name": "rk", "value_id": "e/plate/{sample}/conc",
                                                 "group_field": "time", "design": "paired_rank",
                                                 "subject_field": "mouse", "order": ["pre", "post"],
                                                 "censored": "tobit"})
    assert err and "rank-based" in text
    text, err = T.execute(ws, "compare_groups", {"name": "kt", "value_id": "e/plate/{sample}/conc",
                                                 "group_field": "time", "design": "repeated",
                                                 "subject_field": "mouse", "order": ["pre", "post"],
                                                 "censored": "tobit", "df_method": "kenward_roger"})
    assert err and "df_method" in text
