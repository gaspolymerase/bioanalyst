"""Kenward-Roger adjusted covariance and degrees of freedom for mixed models (stats_kr.py), checked against published
pbkrtest and emmeans output, and the df_method option of compare_groups (design repeated).

Reference data (tests/data/stats_reference/) and output:
- shoes.csv (MASS::shoes). pbkrtest's vignette "01 - Introduction to 'pbkrtest'" (pbkrtest 0.5.5, inst/doc/
  a01-pbkrtest.html): lmer(wear ~ material + (1|boy)) on the balanced data, KRmodcomp F 11.215 on 1 and 9.000 df,
  p 0.008539; with rows 1 and 12 removed, F 5.9893, ddf 7.021904, p 0.04418; SATmodcomp ddf 7.010863.
- oats.csv (nlme::Oats). emmeans vignette "sophisticated" (inst/doc/sophisticated.html): lmer(yield ~ Variety +
  factor(nitro) + (1|Block/Variety), subset = -c(1,2,3,5,8,13,21,34,55)), Kenward-Roger EMMs, pairwise and
  polynomial contrasts (3 significant digits printed).
- chickweight.csv (datasets::ChickWeight). Same vignette: lmer(sqrt(weight) ~ Time*Diet + (1+Time|Chick)), the
  Kenward-Roger df of the EMMs at Time 5, 10, 15, 20 per diet.
- sleepstudy.csv: pbkrtest's vcovAdj help page states that the adjusted and unadjusted covariances are identical
  for lmer(Reaction ~ Days + (Days|Subject)); lmerTest gives 17 df.
"""

import json
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import statsmodels.formula.api as smf

from benchanalyst import stats, stats_audit, stats_kr
from benchanalyst import tools as T

D = Path(__file__).parent / "data" / "stats_reference"


def _fit(formula, df, groups, re_formula=None, vc=None):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return smf.mixedlm(formula, df, groups=groups, re_formula=re_formula, vc_formula=vc).fit(reml=True)


def _shoes():
    sh = pd.read_csv(D / "shoes.csv")
    return pd.DataFrame({"wear": np.r_[sh.A, sh.B], "boy": list(range(10)) * 2, "material": ["A"] * 10 + ["B"] * 10})


def test_kr_matches_pbkrtest_shoes():
    bal = _shoes()
    r = stats_kr.kr_test(stats_kr.kr_parts(_fit("wear ~ material", bal, bal["boy"])), [0, 1])
    assert r["ddf"] == pytest.approx(9.0, rel=1e-6) and r["F"] == pytest.approx(11.215, abs=5e-4)
    assert r["p"] == pytest.approx(0.008539, abs=5e-7) and r["F_scaling"] == pytest.approx(1.0)
    imb = bal.drop(index=[0, 11])
    fit = _fit("wear ~ material", imb, imb["boy"])
    r = stats_kr.kr_test(stats_kr.kr_parts(fit), [0, 1])
    assert r["ddf"] == pytest.approx(7.021904, abs=5e-7)
    assert r["F"] == pytest.approx(5.9893, abs=5e-5) and r["p"] == pytest.approx(0.04418, abs=5e-6)
    assert r["se"] > r["se_unadjusted"]                           # the adjustment widens the standard error
    assert stats.satterthwaite(fit)[1] == pytest.approx(7.010863, rel=2e-5)      # pbkrtest's SATmodcomp


def _oats():
    d = pd.read_csv(D / "oats.csv").rename(columns={"yield": "y"})
    d = d.drop(index=[i - 1 for i in (1, 2, 3, 5, 8, 13, 21, 34, 55)])
    fit = _fit("y ~ Variety + C(nitro)", d, d["Block"], "1", {"Variety": "0 + C(Variety)"})
    return fit, list(fit.fe_params.index)


def test_kr_matches_emmeans_oats_nested_random_effects():
    fit, names = _oats()
    P = stats_kr.kr_parts(fit)
    lev = [None, "C(nitro)[T.0.2]", "C(nitro)[T.0.4]", "C(nitro)[T.0.6]"]
    # nitro EMMs (averaged over Variety): emmean, SE (KR), df (KR), SE without the adjustment (emmeans satterthwaite)
    ref = [(78.9, 7.29, 7.78, 7.28), (97.0, 7.14, 7.19, 7.13), (114.2, 7.14, 7.19, 7.13), (124.1, 7.07, 6.95, 7.07)]
    for lv, (em, se, df, se0) in zip(lev, ref):
        L = np.zeros(len(names))
        L[0], L[1], L[2] = 1, 1 / 3, 1 / 3
        if lv:
            L[names.index(lv)] = 1
        r = stats_kr.kr_test(P, L)
        assert round(r["estimate"][0], 1) == em and round(r["se"], 2) == se and round(r["ddf"], 2) == df
        assert round(r["se_unadjusted"], 2) == se0
    # Variety pairwise contrasts: estimate, SE, df
    idx = {"GR": None, "Marv": 1, "Vic": 2}
    for (a, b), (est, se, df) in {("GR", "Marv"): (-3.23, 6.55, 9.56), ("GR", "Vic"): (8.31, 6.71, 9.80),
                                  ("Marv", "Vic"): (11.54, 6.67, 9.80)}.items():
        L = np.zeros(len(names))
        if idx[a]:
            L[idx[a]] += 1
        if idx[b]:
            L[idx[b]] -= 1
        r = stats_kr.kr_test(P, L)
        assert round(r["estimate"][0], 2) == est and round(r["se"], 2) == se and round(r["ddf"], 2) == df
    # polynomial contrasts of the nitro EMMs: SE and df. The cubic df is 42.75 here and printed as 42.8 by emmeans:
    # lme4 stops its REML optimiser earlier (its variance estimates differ from the exact optimum in the 4th digit,
    # see the ChickWeight test), which moves this df in the 3rd digit.
    for w, (est, se, df) in (((-3, -1, 1, 3), (152.69, 15.6, 43.2)), ((1, -1, -1, 1), (-8.27, 6.95, 44.2)),
                             ((-1, 3, -3, 1), (-6.32, 15.2, 42.8))):
        L = np.zeros(len(names))
        for wi, lv in zip(w, lev):
            if lv:
                L[names.index(lv)] += wi
        r = stats_kr.kr_test(P, L)
        assert round(r["estimate"][0], 2) == est and float(f"{r['se']:.3g}") == se
        assert r["ddf"] == pytest.approx(df, abs=0.06)


def test_kr_matches_emmeans_chickweight_random_slope():
    d = pd.read_csv(D / "chickweight.csv")
    d["sw"] = np.sqrt(d.weight)
    d["Diet"] = d.Diet.astype(str)
    fit = _fit("sw ~ Time * Diet", d, d["Chick"], "~Time")
    P = stats_kr.kr_parts(fit)
    # lme4's variance estimates as emmeans prints them (Var(E), Var(C), Cov(C, S), Var(S)), to 3 significant digits
    th = dict(zip(P["labels"], P["theta"]))
    assert float(f"{th['residual']:.3g}") == 0.187 and float(f"{th['re[0,0]']:.3g}") == 0.159
    assert float(f"{th['re[1,0]']:.3g}") == -0.0398 and float(f"{th['re[1,1]']:.3g}") == 0.0151
    names = list(fit.fe_params.index)
    ref = {"1": (45.5, 45.8, 46.1, 46.2), "2": (45.0, 44.9, 44.9, 44.9), "3": (45.0, 44.9, 44.9, 44.9),
           "4": (45.0, 45.0, 45.0, 45.0)}
    for diet, dfs in ref.items():
        for t, df in zip((5, 10, 15, 20), dfs):
            L = np.zeros(len(names))
            L[0], L[names.index("Time")] = 1, t
            if diet != "1":
                L[names.index(f"Diet[T.{diet}]")], L[names.index(f"Time:Diet[T.{diet}]")] = 1, t
            assert round(stats_kr.kr_test(P, L)["ddf"], 1) == df, (diet, t)


def test_kr_equals_unadjusted_on_balanced_sleepstudy():
    d = pd.read_csv(D / "sleepstudy.csv")
    t = stats.t_reference(_fit("Reaction ~ Days", d, d["Subject"], "~Days"), "~Days", df_method="kenward_roger")
    for k in ("Intercept", "Days"):
        v = t["terms"][k]
        assert v["df_method"] == "Kenward-Roger" and v["df"] == pytest.approx(17.0, rel=1e-6)
        assert v["se"] == pytest.approx(v["se_unadjusted"], rel=1e-6)
    assert t["df_method"] == "Kenward-Roger" and "Kenward-Roger" in t["inference"]
    assert t["terms"]["Days"]["p"] == pytest.approx(3.263788e-06, rel=1e-3)        # lmerTest's value
    json.dumps(t)


def test_t_reference_options_and_fallback(monkeypatch):
    imb = _shoes().drop(index=[0, 11])
    fit = _fit("wear ~ material", imb, imb["boy"])
    kr = stats.t_reference(fit, df_method="kenward_roger")["terms"]["material[T.B]"]
    sat = stats.t_reference(fit)["terms"]["material[T.B]"]
    bw = stats.t_reference(fit, df_method="between_within")
    assert kr["df"] == pytest.approx(7.021904, abs=1e-6) and sat["df_method"] == "Satterthwaite"
    assert kr["se"] > kr["se_unadjusted"] and kr["df"] > sat["df"]
    assert bw["df_method"] == "between-within" and "asked for" in bw["inference"]
    assert bw["terms"]["material[T.B]"]["df"] == 18 - 10 - 1          # observations - subjects - within terms
    with pytest.raises(stats.StatsError):
        stats.t_reference(fit, df_method="containment")

    def boom(*a, **k):
        raise stats.StatsError("Kenward-Roger: a variance is estimated on its boundary")
    monkeypatch.setattr(stats_kr, "kr_parts", boom)
    t = stats.t_reference(fit, df_method="kenward_roger")
    assert t["df_method"] == "Satterthwaite" and "could not be computed" in t["inference"]


def test_mixed_model_kenward_roger_contrasts():
    d = pd.read_csv(D / "chickweight.csv")
    d["sw"] = np.sqrt(d.weight)
    d["Diet"] = d.Diet.astype(str)
    m = stats.mixed_model(d, "sw ~ Time * Diet", "Chick", "~Time", df_method="kenward_roger")
    assert m["df_method"] == "Kenward-Roger" and m.get("kr_parts")
    names = m["cov_fe"]["names"]
    L = np.zeros(len(names))
    L[0], L[names.index("Time")] = 1, 5
    assert round(stats.contrast_df(m, L), 1) == 45.5
    json.dumps(m)


# ------------------------------------------------------------------ through compare_groups
def _repeated_ws(tmp_path):
    """Shoes data with two observations missing, as per-sample values with a subject (boy) per sample."""
    d = tmp_path / "data"
    d.mkdir(parents=True, exist_ok=True)
    ws = T.Workspace(d, tmp_path / "out")
    conds = {}
    for _, r in _shoes().drop(index=[0, 11]).iterrows():
        s = f"{r.material}_{r.boy}"
        ws.store.number(f"wear/{s}/value", float(r.wear), "", f"wear of {s}", {"tool": "synthetic"})
        conds[s] = {"material": r.material, "boy": f"boy{r.boy}"}
    text, err = T.execute(ws, "record_conditions", {"conditions": conds})
    assert not err, text
    return ws


def test_compare_groups_repeated_kenward_roger(tmp_path):
    ws = _repeated_ws(tmp_path)
    text, err = T.execute(ws, "compare_groups", {"name": "kr", "value_id": "wear/{sample}/value",
                                                 "group_field": "material", "design": "repeated",
                                                 "subject_field": "boy", "order": ["A", "B"],
                                                 "df_method": "kenward_roger"})
    assert not err, text
    res = json.loads(text)
    term = next(iter(res["effect"]))
    assert res["df_method"] == "Kenward-Roger"
    assert res["effect"][term]["df"] == pytest.approx(7.021904, abs=1e-5)
    assert res["effect"][term]["p"] == pytest.approx(0.04418, abs=5e-5)          # pbkrtest's KR p
    st = ws.store
    dfa = next(a for a in st.items.values() if a.id.startswith("stats/kr/") and a.id.endswith("/df"))
    assert dfa.value == pytest.approx(7.021904, abs=1e-5)
    assert "Kenward-Roger" in st.get("stats/kr/inference").value
    assert st.get("stats/kr/p").provenance.get("df_method") == "kenward_roger"
    # the same value with Satterthwaite is another test: flagged as switching
    text, err = T.execute(ws, "compare_groups", {"name": "sat", "value_id": "wear/{sample}/value",
                                                 "group_field": "material", "design": "repeated",
                                                 "subject_field": "boy", "order": ["A", "B"]})
    assert not err, text
    f = [f for f in stats_audit.audit(ws) if f.code == "stats.test_switching"]
    assert f and "kenward-roger df" in f[0].message
    # df_method on another design is refused
    text, err = T.execute(ws, "compare_groups", {"name": "x", "value_id": "wear/{sample}/value",
                                                 "group_field": "material", "design": "paired",
                                                 "subject_field": "boy", "order": ["A", "B"],
                                                 "df_method": "kenward_roger"})
    assert err and "repeated" in text


def test_compare_groups_kenward_roger_replays(tmp_path):
    """compare_groups with df_method='kenward_roger' on real tool output replays without a mismatch."""
    from test_anchor_replay import _replay_and_compare

    from benchanalyst import trace
    from benchanalyst.synth_elisa import make_plate
    data = tmp_path / "data"
    make_plate(data, seed=3, dilution=2)
    ws = T.Workspace(data, tmp_path / "run")
    trace.write_input_manifest(ws.data_dir, ws.out_dir)
    for tool, args in (("elisa_analyze", {"plate_file": "plate.csv", "layout_file": "layout.csv",
                                          "standards_file": "standards.csv", "dilution": 2, "name": "plate"}),):
        text, err = T.execute(ws, tool, args)
        assert not err, text
    samples = sorted({r["sample"] for r in ws.plates["plate"].result["samples"]})
    conds = {s: {"group": "A" if i % 2 == 0 else "B", "animal": f"m{i // 2}"} for i, s in enumerate(samples)}
    text, err = T.execute(ws, "record_conditions", {"conditions": conds})
    assert not err, text
    text, err = T.execute(ws, "compare_groups", {"name": "rep", "value_id": "elisa/plate/{sample}/od_mean",
                                                 "group_field": "group", "design": "repeated",
                                                 "subject_field": "animal", "order": ["A", "B"],
                                                 "df_method": "kenward_roger"})
    assert not err, text
    status, details = _replay_and_compare(ws, tmp_path)
    ids = {k: v for k, v in status.items() if k.startswith("stats/rep/")}
    assert ids and not [k for k, v in ids.items() if v == "mismatch"], details
