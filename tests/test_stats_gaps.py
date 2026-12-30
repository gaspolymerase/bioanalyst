"""The statistics gaps closed in compare_groups and the assay tests: log/logit transforms with back-transformed ratios,
values outside the quantifiable range (censored), correction across multiplex analytes, a small-sample t reference
for mixed models, and per-sample checks for qPCR group tests. Synthetic values only."""

import json
import math

import numpy as np
import pytest
from scipy import stats as sps

from benchanalyst import stats, stats_audit
from benchanalyst import tools as T


def _ws(tmp_path):
    d = tmp_path / "data"
    d.mkdir(exist_ok=True)
    return T.Workspace(d, tmp_path / "out")


def _run(ws, tool, **args):
    text, err = T.execute(ws, tool, args)
    assert not err, text
    return json.loads(text)


def _fails(ws, tool, **args):
    text, err = T.execute(ws, tool, args)
    assert err, text
    return text


def _groups(ws, vals, prefix="m/x"):
    for s, v in vals.items():
        ws.store.number(f"{prefix}/{s}/conc", v, "pg/mL", f"conc of {s}", {"tool": "synthetic"})
    _run(ws, "record_conditions", conditions={s: {"group": s[0]} for s in vals})


A = [10.0, 14.0, 9.0, 12.0, 11.0]
B = [31.0, 45.0, 28.0, 39.0, 52.0]


# ------------------------------------------------------------------ 1. transforms
def test_log_transform_reports_ratios_with_cis(tmp_path):
    ws = _ws(tmp_path)
    vals = {f"a{i}": v for i, v in enumerate(A)} | {f"b{i}": v for i, v in enumerate(B)}
    _groups(ws, vals)
    res = _run(ws, "compare_groups", name="c", value_id="m/x/{sample}/conc", group_field="group",
               design="two_group", order=["a", "b"], transform="log")
    la, lb = np.log(A), np.log(B)
    t = sps.ttest_ind(lb, la, equal_var=False)
    st = ws.store
    assert st.get("stats/c/p").value == pytest.approx(t.pvalue)
    ratio = math.exp(lb.mean() - la.mean())
    assert st.get("stats/c/ratio").value == pytest.approx(ratio)
    assert st.get("stats/c/ratio_ci_low").value < ratio < st.get("stats/c/ratio_ci_high").value
    assert st.get("stats/c/ratio_ci_low").value == pytest.approx(math.exp(st.get("stats/c/ci_low").value))
    assert st.get("stats/c/geometric_mean/b").value == pytest.approx(math.exp(lb.mean()))
    assert st.get("stats/c/mean/b").value == pytest.approx(np.mean(B))         # the plain mean keeps its ID
    assert "log scale" in st.get("stats/c/transform").value
    # log2: the same test, ratios in base 2 come back identical
    res2 = _run(ws, "compare_groups", name="c2", value_id="m/x/{sample}/conc", group_field="group",
                design="two_group", order=["a", "b"], transform="log2")
    assert st.get("stats/c2/p").value == pytest.approx(t.pvalue) and st.get("stats/c2/ratio").value == pytest.approx(ratio)


def test_log_refuses_zero_and_logit_detects_scale(tmp_path):
    ws = _ws(tmp_path)
    _groups(ws, {"a0": 0.0, "a1": 2.0, "a2": 3.0, "b0": 4.0, "b1": 5.0, "b2": 6.0})
    msg = _fails(ws, "compare_groups", name="z", value_id="m/x/{sample}/conc", group_field="group",
                 design="two_group", transform="log")
    assert "above 0" in msg and "a0" in msg
    tv, info = stats.transform_values({"s1": 12.0, "s2": 50.0, "s3": 88.0}, "logit")
    assert info["scale"] == "percent" and tv["s2"] == pytest.approx(0.0) and "percentages" in info["sentence"]
    tv, info = stats.transform_values({"s1": 0.2, "s2": 0.5}, "logit")
    assert info["scale"] == "fraction" and "fractions" in info["sentence"]
    with pytest.raises(stats.StatsError, match="undefined at 0"):
        stats.transform_values({"s1": 0.0, "s2": 0.5}, "logit")
    r, _ = stats.compare({"a0": 0.1, "a1": 0.15, "a2": 0.12, "b0": 0.3, "b1": 0.35, "b2": 0.4},
                         {k: k[0] for k in ("a0", "a1", "a2", "b0", "b1", "b2")}, "two_group", transform="logit",
                         order=["a", "b"])
    assert r["transform"]["effect"] == "odds ratio" and r["effect"]["ratio"] > 1


def test_bounded_scale_accepts_a_transformed_test(tmp_path):
    ws = _ws(tmp_path)
    vals = {f"a{i}": v for i, v in enumerate([1.0, 1.1, 0.9, 1.05])} | \
           {f"b{i}": v for i, v in enumerate([2.1, 3.5, 1.8, 2.9])}
    for s, v in vals.items():
        ws.store.number(f"m/fold_change/{s}", v, "", f"fold change of {s}", {"tool": "synthetic"})
    _run(ws, "record_conditions", conditions={s: {"group": s[0]} for s in vals})
    _run(ws, "compare_groups", name="raw", value_id="m/fold_change/{sample}", group_field="group", design="two_group")
    found = stats_audit.audit(ws)
    assert any(f.code == "stats.bounded_scale" and "raw" in f.samples for f in found)
    _run(ws, "compare_groups", name="logged", value_id="m/fold_change/{sample}", group_field="group",
         design="two_group", transform="log")
    found = stats_audit.audit(ws)
    assert not any(f.code == "stats.bounded_scale" and "logged" in f.samples for f in found)


# ------------------------------------------------------------------ 2. values outside the quantifiable range
def _censored_ws(tmp_path, with_limit=True):
    ws = _ws(tmp_path)
    ws.store.number("e/plate/lloq", 2.0, "pg/mL", "LLOQ in the well", {"tool": "synthetic"})
    vals = {"a0": 5.0, "a1": 6.0, "a2": 4.5, "a3": 5.5, "b0": 15.0, "b1": 19.0, "b2": 12.0, "b3": 17.0}
    for s, v in vals.items():
        ws.store.number(f"e/plate/{s}/conc", v, "pg/mL", f"conc of {s}", {"tool": "synthetic"})
        ws.store.text(f"e/plate/{s}/status", "ok", "status")
    for s in ("a4", "a5"):          # two control samples below the range (LLOQ 2 x dilution 2 = 4)
        prov = {"tool": "synthetic", "dilution": 2.0} | ({"lloq": 4.0} if with_limit else {})
        ws.store.text(f"e/plate/{s}/status", "<LLOQ", "status", prov)
    ws.store.text("e/plate/b4/status", ">ULOQ", "status", {"tool": "synthetic", "uloq": 40.0})
    _run(ws, "record_conditions", conditions={s: {"group": s[0]} for s in list(vals) + ["a4", "a5", "b4"]})
    return ws


def test_censored_default_is_rank_with_ties_at_the_extremes(tmp_path):
    ws = _censored_ws(tmp_path)
    res = _run(ws, "compare_groups", name="c", value_id="e/plate/{sample}/conc", group_field="group",
               design="two_group", order=["a", "b"])
    assert res["test"] == "Mann-Whitney U test" and res["censored"]["method"] == "rank"
    assert res["n"] == {"a": 6, "b": 5}
    # the censored values sit below / above every measured one: identical to ranking them by hand
    a = [5.0, 6.0, 4.5, 5.5, 0.1, 0.1]
    b = [15.0, 19.0, 12.0, 17.0, 99.0]
    st = ws.store
    assert st.get("stats/c/p").value == pytest.approx(sps.mannwhitneyu(b, a, alternative="two-sided").pvalue)
    assert st.get("stats/c/censored/a/n_below").value == 2 and st.get("stats/c/censored/b/n_above").value == 1
    assert st.get("stats/c/mean/a") is None                  # a mean with substituted values is not an estimate
    assert any(f.code == "stats.censored_values" for f in ws.findings.items)


def test_censored_exclude_warns_and_half_lloq_has_sensitivity(tmp_path):
    ws = _censored_ws(tmp_path)
    _run(ws, "compare_groups", name="ex", value_id="e/plate/{sample}/conc", group_field="group",
         design="two_group", order=["a", "b"], censored="exclude")
    f = next(f for f in ws.findings.items if f.code == "stats.censored_excluded")
    assert f.severity == "warn" and f.evidence["per_group"] == {"a": {"below": 2, "above": 0},
                                                                "b": {"below": 0, "above": 1}}
    assert "a: 2 below" in f.message
    res = _run(ws, "compare_groups", name="h", value_id="e/plate/{sample}/conc", group_field="group",
               design="two_group", order=["a", "b"], censored="half_lloq")
    a = [5.0, 6.0, 4.5, 5.5, 2.0, 2.0]
    b = [15.0, 19.0, 12.0, 17.0, 40.0]
    assert res["test"] == "Welch t-test"
    st = ws.store
    assert st.get("stats/h/p").value == pytest.approx(sps.ttest_ind(b, a, equal_var=False).pvalue)
    assert st.get("stats/h/mean/a").value == pytest.approx(np.mean(a))
    p0 = sps.ttest_ind(b, [5.0, 6.0, 4.5, 5.5, 0.0, 0.0], equal_var=False).pvalue
    assert st.get("stats/h/censored/p_at_zero").value == pytest.approx(p0)
    assert st.get("stats/h/censored/p_at_lloq").value == pytest.approx(
        sps.ttest_ind(b, [5.0, 6.0, 4.5, 5.5, 4.0, 4.0], equal_var=False).pvalue)
    # the test log carries the substituted values, so re-checks reproduce the stored test
    e = [x for x in stats_audit.tests(ws) if x["name"] == "h"][-1]
    assert e["values"]["a4"] == 2.0 and e["censored"]["method"] == "half_lloq"


def test_censored_limit_from_the_stored_lloq_and_errors(tmp_path):
    ws = _censored_ws(tmp_path, with_limit=False)
    from benchanalyst.tools_study import censored_side
    assert censored_side(ws, "e/plate/a4/conc") == {"side": "below", "limit": 4.0}   # LLOQ 2 x dilution 2
    assert censored_side(ws, "e/plate/a0/conc") is None
    ws.store.text("e/plate/b4/status", ">ULOQ", "status")                             # no limit anywhere
    msg = _fails(ws, "compare_groups", name="h", value_id="e/plate/{sample}/conc", group_field="group",
                 design="two_group", censored="half_lloq")
    assert "b4" in msg and "rank" in msg
    msg = _fails(ws, "compare_groups", name="r", value_id="e/plate/{sample}/conc", group_field="group",
                 design="repeated", subject_field="group", censored="rank")
    assert "repeated" in msg


# ------------------------------------------------------------------ 3. multiplex: correction across analytes
def test_multiplex_corrects_across_analytes(tmp_path):
    from benchanalyst.synth_multiplex import ANALYTES, make_plate
    d = tmp_path / "d"
    t = make_plate(d, seed=1, fmt="xponent")
    ws = T.Workspace(d, tmp_path / "run")
    ws.sheet_text = (d / "experiment.md").read_text()
    _run(ws, "multiplex_load", analytes=list(ANALYTES))
    _run(ws, "multiplex_analyze")
    _run(ws, "record_conditions", conditions={s: {"group": v["group"]} for s, v in t["samples"].items()})
    res = _run(ws, "multiplex_compare_groups", group_field="group", design="two_group", order=["control", "LPS"],
               transform="log10")
    tested = res["tested"]
    assert len(tested) >= 2 and "Benjamini-Hochberg" in res["correction"]
    adj = stats.p_adjust([ws.store.get(r["ids"]["p"]).value for r in tested], "bh")
    for r, pa in zip(tested, adj):
        assert ws.store.get(r["ids"]["p_adj"]).value == pytest.approx(pa)
        assert ws.store.get(r["ids"]["p"].rsplit("/", 1)[0] + "/ratio") is not None
    fam, _, _ = stats_audit._family(ws)
    assert not any(e["p_id"] in {r["ids"]["p"] for r in tested} for e in fam)     # a corrected family
    res = _run(ws, "multiplex_compare_groups", group_field="group", design="two_group_rank",
               order=["control", "LPS"], correction="holm")
    assert "Holm" in res["correction"] and all(r["test"] == "Mann-Whitney U test" for r in res["tested"])


# ------------------------------------------------------------------ 4. mixed models: t reference
def _repeated(n_subj=4, seed=1):
    rng = np.random.default_rng(seed)
    vals, groups, subj = {}, {}, {}
    for g, shift in (("a", 0.0), ("b", 1.0)):
        for i in range(n_subj):
            b = rng.normal(0, 0.5)
            for k in range(3):
                s = f"{g}{i}_{k}"
                vals[s], groups[s], subj[s] = shift + b + rng.normal(0, 0.3), g, f"{g}{i}"
    return vals, groups, subj


def test_repeated_uses_a_small_sample_t_reference():
    vals, groups, subj = _repeated()
    r, _ = stats.compare(vals, groups, "repeated", subj, order=["a", "b"])
    e = r["effect"]["group[T.b]"]
    # balanced, random intercept: Satterthwaite gives the between-subject df (8 subjects - intercept - group)
    assert e["df"] == pytest.approx(8 - 2, abs=1e-3) and e["df_method"] == "Satterthwaite"
    assert e["p"] == pytest.approx(2 * sps.t.sf(abs(e["coef"] / e["se"]), e["df"]))
    assert e["p"] > e["p_z"] and (e["ci_high"] - e["ci_low"]) > (e["ci_high_z"] - e["ci_low_z"])
    assert r["p_z"] == pytest.approx(e["p_z"]) and "Satterthwaite" in r["inference"]
    assert r["df_method"] == "Satterthwaite"


def test_mixed_model_terms_and_tumour_ids(tmp_path):
    from test_recent_invivo_flow import _lmm_df, _session, _slope_data
    d = _slope_data()
    m = stats.mixed_model(_lmm_df(d), "logv ~ group * day", "animal", "~day")
    n_animals = d["animal"].nunique()
    t = m["terms"]
    assert m["df_between"] == n_animals - 4 and "p_z" in t["day"]   # intercept + 3 group terms vary between animals
    for k in ("group[T.A]", "group[T.A]:day"):         # Satterthwaite, or the between-subject df as the fallback
        assert t[k]["df_method"] in ("Satterthwaite", "between-within")
        if t[k]["df_method"] == "between-within":
            assert t[k]["df"] == n_animals - 4
        assert 1 <= t[k]["df"] <= m["n_obs"]
    s = _session(d, tmp_path)
    out = s.mixed_model()
    st = s.store
    p, pz = st.get("tumour/mixed/A/p").value, st.get("tumour/mixed/A/p_z").value
    assert p >= pz and "t reference" in st.get("tumour/mixed/A/p").label
    assert out["groups"][0]["df"] == pytest.approx(t["group[T.A]:day"]["df"]) and st.get("tumour/mixed/inference")


# ------------------------------------------------------------------ 5. per-sample checks for qPCR group tests
def test_qpcr_group_test_carries_per_sample_values(tmp_path):
    from benchanalyst.assays import qpcr
    from benchanalyst.synth_qpcr import make_run
    ws = _ws(tmp_path)
    task = tmp_path / "run_data"
    info = make_run(task, seed=3)
    s = qpcr.QpcrSession(ws.store)
    s.load(["results.csv"], lambda n: task / n)
    s.standard_curve()
    s.relative_expression(["GAPDH", "ACTB"], groups=info["samples"], control_group="vehicle")
    stats_audit.note_tests(ws)
    e = next(x for x in stats_audit.tests(ws) if x["p_id"] == "qpcr/IL6/group/LPS/p")
    assert e["values"] and set(e["groups"].values()) == {"vehicle", "LPS"}
    assert e["sample_value_id"] == "qpcr/IL6/{sample}/dct" and e["design"] == "two_group"
    # an outlier planted in the stored values reaches the assumption checks through the log
    vals = dict(e["values"])
    lps = [k for k, g in e["groups"].items() if g == "LPS"]
    if len(lps) >= 4:
        e["values"][lps[0]] = vals[lps[0]] + 50
    found = stats_audit.audit(ws)
    assert any("qpcr/IL6/group/LPS/p" in f.samples for f in found)                # small_n or assumptions
    assert not any(f.code == "stats.bounded_scale" for f in found)                 # dCt is already a log scale
