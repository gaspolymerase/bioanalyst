"""Statistics checks: rank designs and sensitivity results, the session test log, the stats_audit findings and the
report's statistics lint. Synthetic values only."""

import json

import numpy as np
import pytest

from benchanalyst import stats, stats_audit
from benchanalyst import tools as T
from benchanalyst.findings import Finding


def _ws(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    return T.Workspace(d, tmp_path / "out")


def _values(ws, name, vals, unit=""):
    for s, v in vals.items():
        ws.store.number(f"m/{name}/{s}", v, unit, f"{name} of {s}", {"tool": "synthetic"})


def _run(ws, tool, **args):
    text, err = T.execute(ws, tool, args)
    assert not err, text
    return json.loads(text) if text.startswith("{") else text


def _codes(ws, code):
    T.verifier.verify(ws)
    return [f for f in ws.findings.items if f.code == code]


def _two_groups(ws, a, b, name="x", extra=None):
    vals = {f"a{i}": v for i, v in enumerate(a)} | {f"b{i}": v for i, v in enumerate(b)}
    _values(ws, name, vals)
    conds = {s: {"group": s[0], **((extra or {}).get(s, {}))} for s in vals}
    _run(ws, "record_conditions", conditions=conds)
    return vals


# ------------------------------------------------------------------ rank designs and sensitivity results
def test_rank_designs():
    rng = np.random.default_rng(3)
    v = {f"a{i}": x for i, x in enumerate(rng.normal(0, 1, 7))} | {f"b{i}": x for i, x in enumerate(rng.normal(3, 1, 7))}
    g = {k: k[0] for k in v}
    r, f = stats.compare(v, g, "two_group_rank", order=["a", "b"])
    assert r["test"] == "Mann-Whitney U test" and r["p"] < 0.01 and f == []
    e = r["effect"]
    assert e["ci_low"] < e["difference"] < e["ci_high"] and e["estimate"] == "Hodges-Lehmann shift"
    assert e["rank_biserial"] > 0.8
    subj = {k: k[1:] for k in v}
    r, _ = stats.compare(v, g, "paired_rank", subj, order=["a", "b"])
    assert r["test"] == "Wilcoxon signed-rank test" and r["n_pairs"] == 7 and r["p"] == pytest.approx(2 / 2 ** 7)
    v3 = v | {f"c{i}": x for i, x in enumerate(rng.normal(1.5, 1, 7))}
    g3 = {k: k[0] for k in v3}
    r, _ = stats.compare(v3, g3, "multi_group_rank", order=["a", "b", "c"])
    assert r["p"] < 0.001 and len(r["pairwise"]) == 3
    assert all(p["p_adj"] >= p["p"] for p in r["pairwise"])


def test_rank_limits_at_three_per_group():
    r, _ = stats.compare({"a1": 1, "a2": 2, "a3": 3, "b1": 4, "b2": 5, "b3": 6},
                         {"a1": "a", "a2": "a", "a3": "a", "b1": "b", "b2": "b", "b3": "b"}, "two_group_rank")
    assert r["p"] == pytest.approx(0.1) and r["min_attainable_p"] == pytest.approx(0.1)
    assert r["effect"]["ci_low"] is None          # no 95% interval exists at 3 vs 3


def test_hodges_lehmann_interval_covers():
    rng = np.random.default_rng(0)
    hit = sum(lo <= 1 <= hi for lo, hi in
              (stats.hodges_lehmann(rng.normal(0, 1, 6), rng.normal(1, 1, 7))[1:] for _ in range(300)))
    assert 0.92 < hit / 300 < 0.99


def test_p_adjust():
    assert stats.p_adjust([0.01, 0.04, 0.03, 0.2], "holm") == pytest.approx([0.04, 0.09, 0.09, 0.2])
    assert stats.p_adjust([0.01, 0.04, 0.03, 0.2], "bh") == pytest.approx([0.04, 0.16 / 3, 0.16 / 3, 0.2])


def test_parametric_results_keep_their_ids_and_add_a_sensitivity(tmp_path):
    ws = _ws(tmp_path)
    _two_groups(ws, [1.0, 1.2, 0.9, 1.1, 1.3, 1.0], [2.0, 2.2, 1.9, 2.4, 2.1, 2.3])
    out = _run(ws, "compare_groups", name="t", value_id="m/x/{sample}", group_field="group", design="two_group")
    assert out["test"] == "Welch t-test"
    for k in ("p", "difference", "ci_low", "ci_high", "hedges_g", "test", "mean/a", "n/b", "normality_p/a"):
        assert ws.store.get(f"stats/t/{k}") is not None, k
    assert ws.store.get("stats/t/sensitivity/rank_p").value < 0.01
    assert ws.store.get("stats/t/sensitivity/permutation_p").value < 0.01
    assert ws.store.get("stats/t/sensitivity/rank_test").value == "Mann-Whitney U test"
    out = _run(ws, "compare_groups", name="r", value_id="m/x/{sample}", group_field="group", design="two_group_rank")
    assert ws.store.get("stats/r/median/a") is not None and ws.store.get("stats/r/rank_biserial").value == 1.0


# ------------------------------------------------------------------ the test log
def test_test_log_records_compare_groups_and_assay_p_values(tmp_path):
    ws = _ws(tmp_path)
    _two_groups(ws, [1, 2, 3, 2], [3, 4, 5, 4])
    _run(ws, "compare_groups", name="t", value_id="m/x/{sample}", group_field="group", design="two_group")
    ws.store.number("qpcr/IL6/group/KO/p", 0.03, "", "p-value, KO vs WT", {"tool": "qpcr_analyze", "design": "two_group"})
    ws.store.number("bulkrna/de/KO/GeneA/p", 0.001, "", "p-value of GeneA", {"tool": "bulkrna_de"})
    ws.store.number("bulkrna/de/KO/GeneA/fdr", 0.01, "", "BH FDR of GeneA", {"tool": "bulkrna_de"})
    stats_audit.note_tests(ws, "qpcr_analyze")
    log = stats_audit.tests(ws)
    assert [e["p_id"] for e in log] == ["stats/t/p", "qpcr/IL6/group/KO/p"]
    assert log[0]["samples"] == ["a0", "a1", "a2", "a3", "b0", "b1", "b2", "b3"] and log[0]["excluded_at_test"] == []
    assert log[1]["tool"] == "qpcr_analyze" and log[1]["family"]
    assert json.loads((ws.out_dir / "stats_tests.json").read_text())[1]["p"] == 0.03


# ------------------------------------------------------------------ findings
def test_multiple_comparisons_stores_adjusted_p(tmp_path):
    ws = _ws(tmp_path)
    _two_groups(ws, [1, 2, 3, 2, 1.5], [3, 4, 5, 4, 3.5])
    _values(ws, "y", {"a0": 1, "a1": 2, "a2": 3, "a3": 2, "a4": 1.5, "b0": 1.2, "b1": 2.1, "b2": 2.9, "b3": 2.2,
                      "b4": 1.7})
    ws.store.number("bulkrna/de/KO/GeneA/p", 0.001, "", "p-value of GeneA", {"tool": "bulkrna_de"})
    ws.store.number("bulkrna/de/KO/GeneA/fdr", 0.01, "", "BH FDR of GeneA", {"tool": "bulkrna_de"})
    _run(ws, "compare_groups", name="first", value_id="m/x/{sample}", group_field="group", design="two_group")
    assert not _codes(ws, "stats.multiple_comparisons")      # one test, and the DE table carries its own FDR
    _run(ws, "compare_groups", name="second", value_id="m/y/{sample}", group_field="group", design="two_group")
    (f,) = _codes(ws, "stats.multiple_comparisons")
    assert f.severity == "info" and "Holm" in f.message and f.samples == ["first", "second"]
    p1, p2 = ws.store.get("stats/first/p").value, ws.store.get("stats/second/p").value
    assert p1 < p2
    assert ws.store.get("stats/session/first/p_holm").value == pytest.approx(2 * p1)
    assert ws.store.get("stats/session/second/p_holm").value == pytest.approx(max(2 * p1, p2))
    assert ws.store.get("stats/session/first/p_bh").value == pytest.approx(min(2 * p1, p2))


def test_test_switching_lists_every_result(tmp_path):
    ws = _ws(tmp_path)
    _two_groups(ws, [1, 2, 3, 2, 1.5, 2.5], [2, 3.5, 4, 3, 2.5, 6])
    for d in ("two_group", "two_group_rank"):
        _run(ws, "compare_groups", name=d, value_id="m/x/{sample}", group_field="group", design=d)
    (f,) = _codes(ws, "stats.test_switching")
    assert "Welch t-test" in f.message and "Mann-Whitney U test" in f.message and f.samples == ["m/x/{sample}"]
    assert len(f.evidence["results"]) == 2


def test_exclusion_after_test(tmp_path):
    ws = _ws(tmp_path)
    _two_groups(ws, [1, 2, 3, 2, 9], [3, 4, 5, 4, 3.5])
    _run(ws, "compare_groups", name="t", value_id="m/x/{sample}", group_field="group", design="two_group")
    _run(ws, "exclude_samples", samples=["a4"], reason="looks off")
    (f,) = _codes(ws, "stats.exclusion_after_test")
    assert f.severity == "warn" and "not re-run" in f.message
    _run(ws, "compare_groups", name="t", value_id="m/x/{sample}", group_field="group", design="two_group")
    (f,) = _codes(ws, "stats.exclusion_after_test")
    assert "without it" in f.message and f.samples == ["a4"]
    assert not _codes(ws, "stats.test_switching")    # the re-run after an exclusion is not a switch
    ws.findings.add(Finding("elisa.high_cv", "warn", "a4: replicate CV 40%", ["a4"]))
    (f,) = _codes(ws, "stats.exclusion_after_test")
    assert f.severity == "info"


def test_pseudoreplication_from_subject_field_and_cell_ids(tmp_path):
    ws = _ws(tmp_path)
    vals = {}
    conds = {}
    for g, mu in (("wt", 1.0), ("ko", 2.0)):
        for m in range(2):
            for c in range(3):
                s = f"{g}_m{m}_cell{c}"
                vals[s] = mu + 0.1 * c + 0.05 * m
                conds[s] = {"group": g, "mouse": f"{g}{m}"}
    _values(ws, "x", vals)
    _run(ws, "record_conditions", conditions=conds)
    _run(ws, "compare_groups", name="t", value_id="m/x/{sample}", group_field="group", design="two_group")
    (f,) = _codes(ws, "stats.pseudoreplication")
    assert f.severity == "block" and "mouse" in f.message and "per-cell" not in f.message.split(";")[0]
    assert f.evidence["independent_units"] == {"ko": 2, "wt": 2}


def test_technical_replicates_flagged(tmp_path):
    ws = _ws(tmp_path)
    extra = {s: {"replicate": "technical" if s.endswith("3") else "biological"} for s in
             [f"{g}{i}" for g in "ab" for i in range(4)]}
    _two_groups(ws, [1, 2, 3, 2], [3, 4, 5, 4], extra=extra)
    _run(ws, "compare_groups", name="t", value_id="m/x/{sample}", group_field="group", design="two_group")
    (f,) = _codes(ws, "stats.pseudoreplication")
    assert f.severity == "warn" and "technical" in f.message


def test_independent_samples_are_not_pseudoreplicates(tmp_path):
    ws = _ws(tmp_path)
    extra = {f"{g}{i}": {"mouse": f"{g}{i}"} for g in "ab" for i in range(4)}
    _two_groups(ws, [1, 2, 3, 2], [3, 4, 5, 4], extra=extra)
    _run(ws, "compare_groups", name="t", value_id="m/x/{sample}", group_field="group", design="two_group")
    assert not _codes(ws, "stats.pseudoreplication")


def test_three_per_group_is_untestable_info_not_a_warning(tmp_path):
    # 3 vs 3: no rank or permutation test can reach p < 0.05, so their "disagreement" is not evidence against the
    # t-test; it is an info note that the p-value rests on normality
    ws = _ws(tmp_path)
    _two_groups(ws, [1.0, 1.1, 1.2], [2.0, 2.1, 2.2])
    _run(ws, "compare_groups", name="t", value_id="m/x/{sample}", group_field="group", design="two_group")
    assert ws.store.get("stats/t/p").value < 0.05
    assert not _codes(ws, "stats.assumption_sensitive")
    (f,) = _codes(ws, "stats.assumption_untestable")
    assert f.severity == "info" and "cannot give p below 0.1" in f.message
    (s,) = _codes(ws, "stats.small_n")
    assert s.severity == "info"


def test_outlier_that_decides_the_result(tmp_path):
    ws = _ws(tmp_path)
    _two_groups(ws, [1.0, 1.1, 0.9, 1.0, 1.05, 0.95, 1.02, 0.98],
                [1.3, 1.4, 1.2, 1.35, 1.25, 1.3, 1.32, 9.0])
    _run(ws, "compare_groups", name="t", value_id="m/x/{sample}", group_field="group", design="two_group")
    assert ws.store.get("stats/t/p").value >= 0.05
    (f,) = _codes(ws, "stats.assumption_sensitive")
    assert "b7 is more than 3 MADs" in f.message and "Mann-Whitney" in f.message


def test_bounded_scale(tmp_path):
    ws = _ws(tmp_path)
    vals = {f"a{i}": v for i, v in enumerate([1.0, 2.0, 1.5, 0.8])} | {f"b{i}": v for i, v in enumerate([3, 4, 2.5, 3.2])}
    _values(ws, "pct_live", vals, unit="%")
    _run(ws, "record_conditions", conditions={s: {"group": s[0]} for s in vals})
    _run(ws, "compare_groups", name="t", value_id="m/pct_live/{sample}", group_field="group", design="two_group")
    (f,) = _codes(ws, "stats.bounded_scale")
    assert f.severity == "info" and "logit" in f.message
    for s, v in vals.items():
        ws.store.number(f"qpcr/IL6/sample/{s}/fold_change", v, "fold", "fold change", {"tool": "qpcr_analyze"})
    _run(ws, "compare_groups", name="q", value_id="qpcr/IL6/sample/{sample}/fold_change", group_field="group",
         design="two_group")
    fs = {f.samples[0]: f for f in _codes(ws, "stats.bounded_scale")}
    assert fs["q"].severity == "warn" and "dCt" in fs["q"].message


def test_findings_that_no_longer_hold_are_removed(tmp_path):
    ws = _ws(tmp_path)
    _two_groups(ws, [1, 2, 3, 2, 9], [3, 4, 5, 4, 3.5])
    _run(ws, "compare_groups", name="t", value_id="m/x/{sample}", group_field="group", design="two_group")
    _run(ws, "exclude_samples", samples=["a4"], reason="looks off")
    assert _codes(ws, "stats.exclusion_after_test")
    ws.excluded.pop("a4")
    assert not _codes(ws, "stats.exclusion_after_test")


# ------------------------------------------------------------------ the report lint
def _tested_ws(tmp_path, a=(1, 2, 3, 2), b=(3, 4, 5, 4)):
    ws = _ws(tmp_path)
    _two_groups(ws, list(a), list(b))
    _run(ws, "compare_groups", name="t", value_id="m/x/{sample}", group_field="group", design="two_group")
    return ws


def test_lint_significance_needs_a_cited_test(tmp_path):
    ws = _tested_ws(tmp_path)
    bad = stats_audit.lint_report("Group b was significantly higher than group a.", ws)
    assert [h["rule"] for h in bad["hard"]] == ["significance_without_test"]
    ok = stats_audit.lint_report("Group b was significantly higher than group a vs. controls (Welch t-test, "
                                 "p = [[stats/t/p]]).", ws)
    assert ok["hard"] == []
    nearby = stats_audit.lint_report("Group b was significantly higher. The Welch t-test gave p = [[stats/t/p]].", ws)
    assert nearby["hard"] == []
    assert stats_audit.lint_report("P < 0.05 was considered significant.", ws)["hard"] == []
    assert stats_audit.lint_report("With n = 2 no test was run, so nothing is called significant.", ws)["hard"] == []


def test_lint_p_zero_and_notes(tmp_path):
    ws = _tested_ws(tmp_path)
    r = stats_audit.lint_report("The difference was clear (p = 0.000, Welch t-test).", ws)
    assert [h["rule"] for h in r["hard"]] == ["p_zero"]
    assert stats_audit.lint_report("Welch t-test, p < 0.001.", ws)["hard"] == []
    r = stats_audit.lint_report("There was a trend toward significance (p = [[stats/t/p]]).", ws)
    assert "test_not_named" in [n["rule"] for n in r["notes"]] and "trend_language" in [n["rule"] for n in r["notes"]]
    r = stats_audit.lint_report("Values were higher in b than in a.", ws)
    assert [n["rule"] for n in r["notes"]] == ["difference_without_test"] and r["hard"] == []


def test_lint_no_difference_with_small_n(tmp_path):
    ws = _tested_ws(tmp_path, a=(1, 2, 3, 2), b=(1.5, 2.5, 2, 3))
    assert ws.store.get("stats/t/p").value >= 0.05
    r = stats_audit.lint_report("There was no difference between groups (Welch t-test, p = [[stats/t/p]]).", ws)
    assert "no_difference_small_n" in [n["rule"] for n in r["notes"]]


def test_finish_refuses_once_then_lists_the_notes(tmp_path):
    ws = _tested_ws(tmp_path)
    T.verifier.verify(ws)
    acks = [{"key": f["key"], "handling": "reported with its caveat"} for f in T.verifier.readiness(ws)["open_findings"]]
    report = "# Result\n\nGroup b was significantly higher than group a.\n"
    text, err = T.execute(ws, "finish", {"report": report, "acknowledge": acks})
    assert err and "significance" in text
    text, err = T.execute(ws, "finish", {"report": report, "acknowledge": acks})
    assert not err, text
    body = (ws.out_dir / "report.md").read_text()
    assert "## Statistics notes" in body and "stats_tests.json" in body


def test_reporting_two_uncorrected_tests_escalates_and_refuses_once(tmp_path):
    ws = _ws(tmp_path)
    _two_groups(ws, [1, 2, 3, 2, 1.5, 2.2], [3, 4, 5, 4, 3.5, 4.1])
    _values(ws, "y", {f"a{i}": v for i, v in enumerate([1, 2, 3, 2, 1.5, 2.2])}
            | {f"b{i}": v for i, v in enumerate([2.5, 3.5, 4.5, 3.6, 3.0, 3.9])})
    for nm, v in (("first", "x"), ("second", "y")):
        _run(ws, "compare_groups", name=nm, value_id=f"m/{v}/{{sample}}", group_field="group", design="two_group")
    T.verifier.verify(ws)
    acks = [{"key": f["key"], "handling": "noted"} for f in T.verifier.readiness(ws)["open_findings"]]
    one = "# R\n\nx: Welch t-test p = [[stats/first/p]].\n"
    assert stats_audit.finish_check(ws, one)[0] is None           # one test presented: nothing to correct
    two = one + "y: Welch t-test p = [[stats/second/p]].\n"
    text, err = T.execute(ws, "finish", {"report": two, "acknowledge": acks})
    assert err and "stats.multiple_comparisons:first,second" in text and "p_holm" in text
    (f,) = [f for f in ws.findings.items if f.code == "stats.multiple_comparisons"]
    assert f.severity == "warn"
    T.verifier.verify(ws)                                           # stays a warn at the next verify
    assert [f.severity for f in ws.findings.items if f.code == "stats.multiple_comparisons"] == ["warn"]
    fixed = two + "Holm-adjusted: [[stats/session/first/p_holm]] and [[stats/session/second/p_holm]].\n"
    text, err = T.execute(ws, "finish", {"report": fixed, "acknowledge": acks + [
        {"key": "stats.multiple_comparisons:first,second", "handling": "Holm-adjusted p reported"}]})
    assert not err, text
