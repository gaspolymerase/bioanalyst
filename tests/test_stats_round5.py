"""Censored (Tobit) group comparisons and Satterthwaite degrees of freedom for mixed models, checked against published
R output, plus their use through compare_groups, the statistics checks and the model-free replay.

Reference data (tests/data/stats_reference/):
- affairs.csv: the Affairs data of AER (Fair 1978), via the Rdatasets CSV mirror. Reference: the saved R output of
  AER's tests/Ch-Microeconometrics.Rout.save (Kleiber and Zeileis, Applied Econometrics with R, 2008), chunks
  tobit1 (left-censored at 0) and tobit2 (right = 4), printed to 4 decimals.
- sleepstudy.csv (lme4, Belenky et al. 2003), ham.csv (lmerTest), cake.csv (lme4). References: lmerTest's own saved
  fits, inst/testdata/legacy_fits.RData (summary of lmer(Reaction ~ Days + (Days|Subject), sleepstudy) and of
  lmer(Informed.liking ~ Product + Information + Gender + (1|Product:Consumer), ham), read with the `rdata` package),
  and the validated denominator df in lmerTest's tests/test_anova.R for lmer(angle ~ recipe * temp +
  (1|recipe:replicate), cake): 254.0157612 for recipe (2 numerator df), 222 for temp and recipe:temp.
"""

import json
import math
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import statsmodels.formula.api as smf
from scipy import stats as sps

from benchanalyst import stats, stats_audit
from benchanalyst import tools as T

D = Path(__file__).parent / "data" / "stats_reference"


def _ws(tmp_path):
    d = tmp_path / "data"
    d.mkdir(parents=True, exist_ok=True)
    return T.Workspace(d, tmp_path / "out")


def _run(ws, tool, **args):
    text, err = T.execute(ws, tool, args)
    assert not err, text
    return json.loads(text)


def _fails(ws, tool, **args):
    text, err = T.execute(ws, tool, args)
    assert err, text
    return text


# ------------------------------------------------------------------ Tobit: against AER::tobit
@pytest.fixture(scope="module")
def affairs():
    d = pd.read_csv(D / "affairs.csv")
    X = np.column_stack([np.ones(len(d)),
                         d[["age", "yearsmarried", "religiousness", "occupation", "rating"]].to_numpy(float)])
    return d.affairs.to_numpy(float), X


def test_tobit_fit_matches_aer_left_censored(affairs):
    y, X = affairs
    f = stats.tobit_fit(y, np.where(y <= 0, -1, 0), X)
    # AER: tobit(affairs ~ age + yearsmarried + religiousness + occupation + rating, data = Affairs)
    assert f["converged"]
    np.testing.assert_allclose(f["coef"], [8.1742, -0.1793, 0.5541, -1.6862, 0.3261, -2.2850], atol=6e-5)
    np.testing.assert_allclose(f["se"], [2.7414, 0.0791, 0.1345, 0.4038, 0.2544, 0.4078], atol=6e-5)
    assert f["log_sigma"] == pytest.approx(2.1099, abs=6e-5) and f["log_sigma_se"] == pytest.approx(0.0671, abs=6e-5)
    assert f["sigma"] == pytest.approx(8.25, abs=0.006) and round(f["loglik"]) == -706


def test_tobit_fit_matches_aer_left_and_right_censored(affairs):
    y, X = affairs
    f = stats.tobit_fit(np.minimum(y, 4), np.where(y <= 0, -1, np.where(y >= 4, 1, 0)), X)
    # AER: update(aff_tob, right = 4): 451 left-censored, 70 measured, 80 right-censored
    np.testing.assert_allclose(f["coef"], [7.9010, -0.1776, 0.5323, -1.6163, 0.3242, -2.2070], atol=6e-5)
    np.testing.assert_allclose(f["se"], [2.8039, 0.0799, 0.1412, 0.4244, 0.2539, 0.4498], atol=6e-5)
    assert f["log_sigma"] == pytest.approx(2.0723, abs=6e-5) and f["log_sigma_se"] == pytest.approx(0.1104, abs=6e-5)
    assert round(f["loglik"]) == -500


def test_tobit_without_censoring_is_the_anova_and_the_t_interval():
    a, b, c = [1.0, 2.0, 1.5, 2.5, 1.8], [3.0, 2.6, 3.9, 3.1, 2.2], [2.0, 2.1, 2.9, 2.4, 1.1]
    vals = {f"a{i}": v for i, v in enumerate(a)} | {f"b{i}": v for i, v in enumerate(b)} | \
        {f"c{i}": v for i, v in enumerate(c)}
    groups = {k: k[0] for k in vals}
    r, _ = stats.compare_tobit(vals, {}, groups, "multi_group", ["a", "b", "c"])
    assert r["p"] == pytest.approx(sps.f_oneway(a, b, c).pvalue, rel=1e-6)
    two = {k: v for k, v in vals.items() if k[0] != "c"}
    r, _ = stats.compare_tobit(two, {}, groups, "two_group", ["a", "b"])
    assert r["p"] == pytest.approx(sps.ttest_ind(b, a).pvalue, rel=1e-6)          # pooled t = F with 1 df
    se = math.sqrt((4 * np.var(a, ddof=1) + 4 * np.var(b, ddof=1)) / 8 * (2 / 5))
    q = sps.t.ppf(0.975, 8)
    assert r["effect"]["ci_low"] == pytest.approx(1.2 - q * se, rel=1e-6)
    assert r["effect"]["ci_high"] == pytest.approx(1.2 + q * se, rel=1e-6)
    assert r["p_chisq"] < r["p"]                        # the large-sample chi-square p is the smaller one


# ------------------------------------------------------------------ Tobit through compare_groups
def _censored_ws(tmp_path, n_cens_a=2, n=8, seed=4):
    """Two groups on a log-normal scale; the lowest control samples are stored as <LLOQ with the LLOQ (x dilution)
    on the status artifact, as the plate tools store them."""
    rng = np.random.default_rng(seed)
    ws = _ws(tmp_path)
    conds = {}
    for g, mu in (("a", 1.0), ("b", 2.0)):
        for i in range(n):
            s = f"{g}{i}"
            conds[s] = {"group": g}
            if g == "a" and i < n_cens_a:
                ws.store.text(f"e/plate/{s}/status", "<LLOQ", "status", {"tool": "synthetic", "lloq": 2.0})
            else:
                v = float(np.exp(mu + rng.normal(0, 0.4)))
                v = max(v, 2.2) if g == "a" else v
                ws.store.number(f"e/plate/{s}/conc", v, "pg/mL", f"conc of {s}", {"tool": "synthetic"})
    _run(ws, "record_conditions", conditions=conds)
    return ws


def test_compare_groups_tobit_on_the_log_scale(tmp_path):
    ws = _censored_ws(tmp_path)
    res = _run(ws, "compare_groups", name="t", value_id="e/plate/{sample}/conc", group_field="group",
               design="two_group", order=["a", "b"], transform="log", censored="tobit")
    st = ws.store
    assert res["test"] == stats.TOBIT_TEST and res["censored"]["method"] == "tobit"
    # the same model by hand: log values, the two <LLOQ samples left-censored at log(2)
    vals = {k: st.get(f"e/plate/{k}/conc").value for k in ws.conditions if st.get(f"e/plate/{k}/conc")}
    keys = sorted(ws.conditions)
    y = np.array([math.log(vals[k]) if k in vals else math.log(2.0) for k in keys])
    status = np.array([0 if k in vals else -1 for k in keys])
    X = np.c_[np.ones(len(keys)), [1.0 if k[0] == "b" else 0.0 for k in keys]]
    f1, f0 = stats.tobit_fit(y, status, X), stats.tobit_fit(y, status, X[:, :1])
    lr = 2 * (f1["loglik"] - f0["loglik"])
    F = math.expm1(lr / 16) * 14
    assert st.get("stats/t/p").value == pytest.approx(sps.f.sf(F, 1, 14), rel=1e-6)
    assert st.get("stats/t/censored/p_chisq").value == pytest.approx(sps.chi2.sf(lr, 1), rel=1e-6)
    assert st.get("stats/t/difference").value == pytest.approx(f1["coef"][1], rel=1e-6)
    assert st.get("stats/t/ratio").value == pytest.approx(math.exp(f1["coef"][1]), rel=1e-6)
    assert st.get("stats/t/ratio_ci_low").value < st.get("stats/t/ratio").value < st.get("stats/t/ratio_ci_high").value
    assert st.get("stats/t/censored/a/n_below").value == 2
    assert st.get("stats/t/censored/lr_statistic").value == pytest.approx(lr, rel=1e-6)
    assert st.get("stats/t/sensitivity/rank_p") is not None            # the rank-based check next to it
    assert "Tobit model estimate" in st.get("stats/t/geometric_mean/a").label
    assert st.get("stats/t/mean/a") is None                            # no plain mean with censored values
    assert any(f.code == "stats.censored_values" for f in ws.findings.items)
    e = [x for x in stats_audit.tests(ws) if x["name"] == "t"][-1]
    assert e["censored"]["method"] == "tobit" and e["values"]["a0"] == 2.0      # the limit, as the model used it


def test_tobit_multi_group_pairwise_and_refusals(tmp_path):
    ws = _censored_ws(tmp_path)
    for i in range(6):
        ws.store.number(f"e/plate/c{i}/conc", 4.0 + i, "pg/mL", "conc", {"tool": "synthetic"})
    _run(ws, "record_conditions", conditions={f"c{i}": {"group": "c"} for i in range(6)})
    res = _run(ws, "compare_groups", name="m", value_id="e/plate/{sample}/conc", group_field="group",
               design="multi_group", order=["a", "b", "c"], transform="log", censored="tobit")
    assert res["df"] == 2 and len(res["pairwise"]) == 3
    st = ws.store
    assert st.get("stats/m/pairwise/b_vs_a/p_adj") is not None and st.get("stats/m/pairwise/b_vs_a/ratio") is not None
    msg = _fails(ws, "compare_groups", name="r", value_id="e/plate/{sample}/conc", group_field="group",
                 design="two_group_rank", order=["a", "b"], censored="tobit")
    assert "two_group or multi_group" in msg
    ws.store.text("e/plate/b0/status", ">ULOQ", "status")              # no limit stored anywhere
    st.items.pop("e/plate/b0/conc", None)
    msg = _fails(ws, "compare_groups", name="nl", value_id="e/plate/{sample}/conc", group_field="group",
                 design="two_group", order=["a", "b"], censored="tobit")
    assert "b0" in msg and "LLOQ or ULOQ" in msg


def test_tobit_refuses_a_group_with_every_value_censored_and_warns_when_thin(tmp_path):
    ws = _censored_ws(tmp_path, n_cens_a=8)
    msg = _fails(ws, "compare_groups", name="all", value_id="e/plate/{sample}/conc", group_field="group",
                 design="two_group", order=["a", "b"], censored="tobit")
    assert "every sample of ['a']" in msg and "rank" in msg
    ws2 = _censored_ws(tmp_path / "w2", n_cens_a=5)
    _run(ws2, "compare_groups", name="thin", value_id="e/plate/{sample}/conc", group_field="group",
         design="two_group", order=["a", "b"], transform="log", censored="tobit")
    f = next(f for f in ws2.findings.items if f.code == "stats.tobit_small_n")
    assert f.severity == "warn" and "a: 3" in f.message and "5 of 8" in f.message


def test_tobit_is_another_test_for_the_switching_check(tmp_path):
    ws = _censored_ws(tmp_path)
    for mode in ("half_lloq", "tobit"):
        _run(ws, "compare_groups", name=f"s_{mode}", value_id="e/plate/{sample}/conc", group_field="group",
             design="two_group", order=["a", "b"], transform="log", censored=mode)
    found = stats_audit.audit(ws)
    assert any(f.code == "stats.test_switching" for f in found)


# ------------------------------------------------------------------ Satterthwaite: against lmerTest
def _fit(formula, df, groups, re_formula=None):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return smf.mixedlm(formula, df, groups=groups, re_formula=re_formula).fit(reml=True)


def test_satterthwaite_matches_lmertest_sleepstudy_random_slope():
    d = pd.read_csv(D / "sleepstudy.csv")
    t = stats.t_reference(_fit("Reaction ~ Days", d, d["Subject"], "~Days"), "~Days")
    # lmerTest summary: df 17.00002 and 17.0000010; Days t 6.771, p 3.2638e-06
    for k, ref in (("Intercept", 17.00001574), ("Days", 17.00000100)):
        assert t["terms"][k]["df"] == pytest.approx(ref, rel=1e-3) and t["terms"][k]["df_method"] == "Satterthwaite"
    assert t["terms"]["Days"]["p"] == pytest.approx(3.263788e-06, rel=1e-3)
    assert t["df_method"] == "Satterthwaite" and "Satterthwaite" in t["inference"]


def test_satterthwaite_matches_lmertest_ham():
    d = pd.read_csv(D / "ham.csv")
    grp = d.Product.astype(str) + ":" + d.Consumer.astype(str)
    fit = _fit("Q('Informed.liking') ~ C(Product) + C(Information) + C(Gender)", d, grp)
    t = stats.t_reference(fit)["terms"]
    ref = {"Intercept": (343.6883234, 0.0), "C(Product)[T.2]": (318.9998587, 0.03288952),
           "C(Product)[T.3]": (318.9998587, 0.3878978), "C(Product)[T.4]": (318.9998587, 0.7212343),
           "C(Information)[T.2]": (322.9998777, 0.04996999), "C(Gender)[T.2]": (318.9998587, 0.2936600)}
    for k, (df, p) in ref.items():
        assert t[k]["df"] == pytest.approx(df, rel=1e-3), k     # between-within would give 319 for the intercept
        if p:
            assert t[k]["p"] == pytest.approx(p, rel=1e-3), k


def test_satterthwaite_f_test_df_matches_lmertest_cake():
    d = pd.read_csv(D / "cake.csv")
    grp = d.recipe + ":" + d.replicate.astype(str)
    fit = _fit("angle ~ recipe * temp", d, grp)
    names = list(fit.fe_params.index)
    L = np.zeros((2, len(names)))
    L[0, names.index("recipe[T.B]")] = L[1, names.index("recipe[T.C]")] = 1
    Li = np.zeros((2, len(names)))
    Li[0, names.index("recipe[T.B]:temp")] = Li[1, names.index("recipe[T.C]:temp")] = 1
    df_recipe, df_inter, df_temp = stats.satterthwaite(fit, [L, Li, np.eye(len(names))[names.index("temp")]])
    assert df_recipe == pytest.approx(254.0157612, rel=1e-4)        # between-within would give 42
    assert df_inter == pytest.approx(222, rel=1e-4) and df_temp == pytest.approx(222, rel=1e-4)


def test_t_reference_falls_back_to_between_within(monkeypatch):
    rng = np.random.default_rng(2)
    rows = [{"y": g + rng.normal(0, 0.5) + b, "g": g, "s": f"{g}{i}"}
            for g in (0, 1) for i in range(5) for b in [rng.normal(0, 1)] for _ in range(3)]
    df = pd.DataFrame(rows)

    def boom(*a, **k):
        raise stats.StatsError("the REML Hessian is not positive definite")
    monkeypatch.setattr(stats, "_satterthwaite_parts", boom)
    t = stats.t_reference(_fit("y ~ g", df, df["s"]))
    assert t["terms"]["g"]["df"] == 10 - 2 and t["terms"]["g"]["df_method"] == "between-within"
    assert t["df_method"] == "between-within" and "could not be computed" in t["inference"]
    assert t["df_parts"] is None


def test_contrast_df_from_a_mixed_model_result():
    d = pd.read_csv(D / "sleepstudy.csv")
    m = stats.mixed_model(d, "Reaction ~ Days", "Subject", "~Days")
    assert m["df_method"] == "Satterthwaite"
    assert stats.contrast_df(m, [0, 1]) == pytest.approx(m["terms"]["Days"]["df"], rel=1e-9)
    assert stats.contrast_df({"df_parts": None}, [0, 1]) is None
    json.dumps(m)                                       # the result stays plain data


def test_repeated_compare_groups_stores_satterthwaite_df_and_replays(tmp_path):
    """compare_groups design='repeated' stores the Satterthwaite df under the same IDs, and the model-free replay
    reproduces every stored statistic (no mismatch)."""
    from benchanalyst import trace
    from benchanalyst.synth_elisa import make_plate
    from test_anchor_replay import _replay_and_compare
    data = tmp_path / "data"
    make_plate(data, seed=3, dilution=2)
    ws = T.Workspace(data, tmp_path / "run")
    trace.write_input_manifest(ws.data_dir, ws.out_dir)
    _run(ws, "elisa_analyze", plate_file="plate.csv", layout_file="layout.csv", standards_file="standards.csv",
         dilution=2, name="plate")
    samples = sorted({r["sample"] for r in ws.plates["plate"].result["samples"]})
    # two samples per animal, each animal in one group
    conds = {s: {"group": "A" if i < len(samples) // 2 else "B", "animal": f"m{i // 2}"}
             for i, s in enumerate(samples)}
    _run(ws, "record_conditions", conditions=conds)
    res = _run(ws, "compare_groups", name="rep", value_id="elisa/plate/{sample}/od_mean", group_field="group",
               design="repeated", subject_field="animal", order=["A", "B"])
    term = next(k for k in res["effect"])
    assert res["df_method"] in ("Satterthwaite", "between-within")
    st = ws.store
    dfa = next(a for a in st.items.values() if a.id.startswith("stats/rep/") and a.id.endswith("/df"))
    assert dfa.value == pytest.approx(res["effect"][term]["df"])
    status, details = _replay_and_compare(ws, tmp_path)
    ids = {k: v for k, v in status.items() if k.startswith("stats/rep/")}
    assert ids and not [k for k, v in ids.items() if v == "mismatch"], details
    assert any(v == "match" for v in ids.values())
