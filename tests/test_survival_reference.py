"""Survival statistics against R's survival package on its bundled data (eval/PUBLIC-VALIDATION.md, section 6).

Data: tests/data/survival/{lung,veteran,aml}.csv, read with the `rdata` package from data/cancer.rda of the CRAN
source of survival 3.8-13 (LGPL >= 2; https://cran.r-project.org/src/contrib/survival_3.8-13.tar.gz). lung's status
is R's 1/2 coding (2 = dead).

Reference values are R's own printed output:
- tests/cancer.Rout.save in the package (survfit by ph.ecog: summary at times, and the medians);
- the package vignette inst/doc/survival.pdf ("The survival package", Therneau): survfit by sex + ph.ecog, coxph
  age + sex + wt.loss with cox.zph, cox.zph on veteran (identity and log time), survdiff on aml;
- the concordance vignette inst/doc/concordance.pdf (veteran Cox concordance, stratified);
- lung by sex (log-rank chi-square 10.3, Cox coefficient -0.531, HR 0.588, medians 270 and 426): R's printed output as
  reproduced in Zabor's "Survival analysis in R" tutorial and the task statement.
"""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import survival as sv
from benchanalyst.assays import survival_stats as ss

D = Path(__file__).parent / "data" / "survival"


@pytest.fixture(scope="module")
def lung():
    df = pd.read_csv(D / "lung.csv")
    df["event"] = (df["status"] == 2).astype(int)
    return df


@pytest.fixture(scope="module")
def veteran():
    df = pd.read_csv(D / "veteran.csv")
    df["celltype"] = pd.Categorical(df["celltype"], categories=["squamous", "smallcell", "adeno", "large"])
    return df


def test_lung_logrank_by_sex(lung):
    lr = ss.logrank(lung.time, lung.event, lung.sex)
    assert lr["chisq"] == pytest.approx(10.3, abs=0.05)            # R: Chisq= 10.3 on 1 degrees of freedom
    assert lr["df"] == 1 and lr["p"] == pytest.approx(0.00131, abs=5e-5)
    o = {r["group"]: (r["observed"], r["expected"]) for r in lr["groups"]}
    assert o["1.0"][0] == 112 and o["2.0"][0] == 53
    assert o["1.0"][1] == pytest.approx(91.6, abs=0.05) and o["2.0"][1] == pytest.approx(73.4, abs=0.05)


def test_lung_cox_sex(lung):
    X, names, _, _ = ss.design(lung, ["sex"])
    c = ss.cox(lung.time, lung.event, X, names)
    assert c["coef"][0] == pytest.approx(-0.531, abs=5e-4)          # R: coef -0.5310, exp(coef) 0.5880, se 0.1672
    assert c["hr"][0] == pytest.approx(0.588, abs=5e-4)
    assert c["se"][0] == pytest.approx(0.1672, abs=5e-5)
    assert c["p"][0] == pytest.approx(0.00149, abs=1e-5)


@pytest.mark.parametrize("sex,want", [(1, (270, 212, 310)), (2, (426, 348, 550))])
def test_lung_km_medians_by_sex(lung, sex, want):
    m = lung.sex == sex
    assert ss.km_quantile(ss.km(lung.time[m], lung.event[m])) == want


@pytest.mark.parametrize("ecog,want", [(1, (306, 268, 429)), (2, (199, 156, 288))])
def test_lung_km_medians_by_ecog_cancer_rout(lung, ecog, want):
    m = lung["ph.ecog"] == ecog
    assert ss.km_quantile(ss.km(lung.time[m], lung.event[m])) == want


# cancer.Rout.save: summary(survfit(Surv(time, status) ~ ph.ecog, lung), times=c(30*1:11, 365*1:3)), ph.ecog = 0 and 2
ECOG0 = [(30, 60, 3, .952, .0268, .9012, 1.000), (60, 58, 2, .921, .0341, .8562, .990), (90, 56, 2, .889, .0396, .8146, .970),
         (120, 56, 0, .889, .0396, .8146, .970), (150, 55, 1, .873, .0419, .7946, .959), (180, 52, 2, .841, .0461, .7553, .936),
         (210, 48, 2, .808, .0498, .7164, .912), (240, 45, 0, .808, .0498, .7164, .912), (270, 38, 2, .770, .0543, .6709, .884),
         (300, 33, 2, .727, .0591, .6203, .853), (330, 29, 2, .681, .0637, .5670, .818), (365, 22, 6, .535, .0728, .4100, .699),
         (730, 5, 11, .193, .0707, .0943, .396)]
ECOG2 = [(30, 46, 5, .9000, .0424, .82057, .987), (60, 43, 2, .8600, .0491, .76900, .962), (90, 40, 3, .8000, .0566, .69647, .919),
         (120, 34, 4, .7174, .0641, .60216, .855), (150, 31, 3, .6541, .0680, .53342, .802), (180, 26, 6, .5275, .0719, .40385, .689),
         (210, 21, 4, .4431, .0717, .32266, .608), (240, 17, 3, .3766, .0705, .26100, .543), (270, 17, 0, .3766, .0705, .26100, .543),
         (300, 13, 3, .3102, .0677, .20223, .476), (330, 11, 2, .2624, .0651, .16135, .427), (365, 9, 2, .2147, .0614, .12258, .376),
         (730, 1, 6, .0371, .0345, .00601, .229)]


@pytest.mark.parametrize("ecog,table", [(0, ECOG0), (2, ECOG2)])
def test_lung_km_summary_greenwood_cancer_rout(lung, ecog, table):
    m = lung["ph.ecog"] == ecog
    c = ss.km(lung.time[m], lung.event[m])
    rows = ss.km_at(c, lung.time[m], lung.event[m], [r[0] for r in table])
    for got, (t, nr, ne, s, se, lo, hi) in zip(rows, table):
        assert got["time"] == t and got["n_risk"] == nr and got["n_event"] == ne
        for k, want in (("surv", s), ("se", se), ("lower", lo), ("upper", hi)):
            digits = len(str(want).split(".")[1]) if "." in str(want) else 0
            assert abs(got[k] - want) <= 0.5 * 10 ** -digits + 1e-12, (t, k, got[k], want)


# vignette: survfit(Surv(time, status) ~ sex + ph.ecog, data=lung)
FIT2 = {(1, 0): (36, 28, 353, 303, 558), (1, 1): (71, 54, 239, 207, 363), (1, 2): (29, 28, 166, 105, 288),
        (1, 3): (1, 1, 118, None, None), (2, 0): (27, 9, 705, 350, None), (2, 1): (42, 28, 450, 345, 687),
        (2, 2): (21, 16, 239, 199, 444)}


def test_lung_km_medians_sex_ecog_vignette(lung):
    for (sex, ecog), (n, ev, med, lo, hi) in FIT2.items():
        sub = lung[(lung.sex == sex) & (lung["ph.ecog"] == ecog)]
        c = ss.km(sub.time, sub.event)
        got = ss.km_quantile(c)
        assert (c["n"], c["events"]) == (n, ev)
        assert got[0] == med
        assert (np.isnan(got[1]) if lo is None else got[1] == lo) and (np.isnan(got[2]) if hi is None else got[2] == hi)


def test_lung_cox_age_sex_wtloss_and_zph_vignette(lung):
    sub = lung.dropna(subset=["age", "sex", "wt.loss"])
    X, names, terms, _ = ss.design(sub, ["age", "sex", "wt.loss"])
    c = ss.cox(sub.time, sub.event, X, names)
    assert (c["n"], c["events"]) == (214, 152)
    np.testing.assert_allclose(c["coef"], [0.0200882, -0.5210319, 0.0007596], atol=5e-7)
    np.testing.assert_allclose(c["se"], [0.0096644, 0.1743541, 0.0061934], atol=5e-7)
    np.testing.assert_allclose(c["hr_low"], [1.0011, 0.4220, 0.9887], atol=5e-5)
    np.testing.assert_allclose(c["hr_high"], [1.0398, 0.8359, 1.0130], atol=5e-5)
    assert c["lrt"]["chisq"] == pytest.approx(14.67, abs=0.005)
    assert c["wald"]["chisq"] == pytest.approx(13.98, abs=0.005)
    assert c["score"]["chisq"] == pytest.approx(14.24, abs=0.005)
    assert c["concordance"] == pytest.approx(0.612, abs=5e-4)
    z = ss.zph(sub.time, sub.event, X, c["coef"], terms, transform="km")
    got = {k: v["chisq"] for k, v in z["terms"].items()}
    for k, want in {"age": 0.5077, "sex": 2.5489, "wt.loss": 0.0144}.items():
        assert got[k] == pytest.approx(want, abs=5e-5)
    assert z["global"]["chisq"] == pytest.approx(3.0051, abs=5e-5)


@pytest.mark.parametrize("transform,want", [
    ("identity", {"trt": (0.00493, 1e-5), "celltype": (18.41391, 1e-5), "karno": (6.05160, 1e-5), "GLOBAL": (20.87086, 1e-5)}),
    ("log", {"trt": (0.215, 5e-4), "celltype": (13.586, 5e-4), "karno": (10.079, 5e-4), "GLOBAL": (21.451, 5e-4)})])
def test_veteran_zph_vignette(veteran, transform, want):
    X, names, terms, _ = ss.design(veteran, ["trt", "celltype", "karno"], reference={"celltype": "squamous"})
    c = ss.cox(veteran.time, veteran.status, X, names)
    z = ss.zph(veteran.time, veteran.status, X, c["coef"], terms, transform=transform)
    assert z["terms"]["celltype"]["df"] == 3 and z["global"]["df"] == 5
    for k, (v, tol) in want.items():
        got = z["global"]["chisq"] if k == "GLOBAL" else z["terms"][k]["chisq"]
        assert got == pytest.approx(v, abs=tol), (k, got)


def test_veteran_concordance_vignette(veteran):
    v = veteran.copy()
    for covs, want in ((["karno", "age", "trt"], 0.7119), (["karno", "age", "trt", "celltype"], 0.7384),
                       (["karno", "age", "trt", "celltype", "prior"], 0.7359)):
        X, names, _, _ = ss.design(v, covs, reference={"celltype": "squamous"})
        assert ss.cox(v.time, v.status, X, names)["concordance"] == pytest.approx(want, abs=5e-5), covs
    X, names, _, _ = ss.design(v, ["karno", "age", "trt"])
    c = ss.cox(v.time, v.status, X, names, strata=v["celltype"].astype(str))
    assert c["concordance"] == pytest.approx(0.6986, abs=5e-5)


def test_aml_logrank_vignette():
    aml = pd.read_csv(D / "aml.csv")
    lr = ss.logrank(aml.time, aml.status, aml.x)
    assert lr["chisq"] == pytest.approx(3.4, abs=0.05)
    o = {r["group"]: r for r in lr["groups"]}
    assert o["Maintained"]["observed"] == 7 and o["Maintained"]["expected"] == pytest.approx(10.69, abs=0.005)
    assert o["Nonmaintained"]["expected"] == pytest.approx(7.31, abs=0.005)
    assert o["Maintained"]["oe2_e"] == pytest.approx(1.27, abs=0.005)
    assert o["Nonmaintained"]["oe2_e"] == pytest.approx(1.86, abs=0.005)


def test_stratified_logrank_observed_matches_r(lung):
    sub = lung.dropna(subset=["inst"])
    lr = ss.logrank(sub.time, sub.event, sub.sex, strata=sub.inst)
    assert [r["observed"] for r in lr["groups"]] == [111, 53]          # R doublecolon.Rout.save: rowSums(fit$obs)
    assert lr["stratified"]


def test_km_matches_statsmodels_and_risk_counts(lung):
    """Our own Greenwood (log) and numbers at risk agree with statsmodels' SurvfuncRight at every event time."""
    from statsmodels.duration.survfunc import SurvfuncRight
    c = ss.km(lung.time, lung.event)
    sf = SurvfuncRight(lung.time, lung.event)
    np.testing.assert_allclose(c["surv"], sf.surv_prob)
    ok = c["surv"] > 0
    np.testing.assert_allclose((c["surv"] * c["se_log"])[ok], np.asarray(sf.surv_prob_se)[ok], rtol=1e-10)
    for t, n in zip(c["times"], c["n_risk"]):
        assert n == (lung.time >= t).sum()


def test_session_reads_r_status_coding_and_reproduces_lung(tmp_path):
    """Through the session (as the tool runs it): lung's 1/2 status is read as R does, KM by sex and Cox on sex."""
    s = sv.SurvivalSession(ArtifactStore(tmp_path))
    s.load(_paths=[D / "lung.csv"])
    assert "2 = event" in s.info["coding"]["rule"]
    assert any(f.code == "survival.event_coding" for f in s.findings)
    km = s.km(group_by="sex")
    meds = {g["group"]: (g["median"], *g["median_ci"]) for g in km["groups"]}
    assert meds == {"1": (270, 212, 310), "2": (426, 348, 550)}
    assert km["logrank"]["chisq"] == pytest.approx(10.3, abs=0.05)
    cx = s.cox(covariates=["sex"])
    assert cx["terms"][0]["hr"] == pytest.approx(0.588, abs=5e-4)
    assert s.store.get("survival/survival/cox/sex/sex/hr").value == pytest.approx(0.5880, abs=5e-5)
