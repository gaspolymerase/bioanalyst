"""Assay statistics gaps: restricted mean survival time (hand-computed truth), the genotype / Mendelian ratio test,
and the unit of replication in western blot summaries."""

import json
import math

import pandas as pd
import pytest
from scipy.stats import binomtest, chisquare

from benchanalyst import ratio_test as rt
from benchanalyst import tools as T
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import survival as sv
from benchanalyst.assays import survival_stats as ss
from benchanalyst.assays.westernblot import WesternBlotSession, methods_text
from benchanalyst.synth_survival import make_survival_table


def _x(ws, name, args):
    """Run a tool as the agent does; the result as a dict ({"error": text} when refused)."""
    txt, err = T.execute(ws, name, args)
    return {"error": txt} if err else json.loads(txt)


# ------------------------------------------------------------------ RMST
# Group A: times 2, 4, 4+, 6, 8+ (+ censored); tau = 8. KM: 0.8 from 2, 0.6 from 4, 0.3 from 6.
# RMST = 2*1 + 2*0.8 + 2*0.6 + 2*0.3 = 5.4. Areas after each event time: 3.4, 1.8, 0.6; Greenwood weights
# d/(n(n-d)) = 1/20, 1/12, 1/2 -> var = 3.4^2/20 + 1.8^2/12 + 0.6^2/2 = 0.578 + 0.27 + 0.18 = 1.028.
# Group B: times 1, 3, 5, 7+, 9+; KM 0.8, 0.6, 0.4; RMST(8) = 1 + 1.6 + 1.2 + 1.2 = 5.0;
# var = 4.0^2/20 + 2.4^2/12 + 1.2^2/6 = 0.8 + 0.48 + 0.24 = 1.52.
A = ([2, 4, 4, 6, 8], [1, 1, 0, 1, 0])
B = ([1, 3, 5, 7, 9], [1, 1, 1, 0, 0])


def test_rmst_matches_the_hand_computed_example():
    a = ss.rmst(*A, tau=8)
    assert a["rmst"] == pytest.approx(5.4)
    assert a["var"] == pytest.approx(1.028)
    assert a["ci_low"] == pytest.approx(5.4 - 1.959964 * math.sqrt(1.028), rel=1e-5)
    b = ss.rmst(*B, tau=8)
    assert b["rmst"] == pytest.approx(5.0) and b["var"] == pytest.approx(1.52)
    c = ss.rmst_contrast(a, b)
    se = math.sqrt(1.028 + 1.52)
    assert c["diff"] == pytest.approx(-0.4)
    assert c["diff_ci_high"] == pytest.approx(-0.4 + 1.959964 * se, rel=1e-5)
    assert c["p"] == pytest.approx(2 * (1 - 0.5 * (1 + math.erf(0.4 / se / math.sqrt(2)))), rel=1e-6)
    assert c["ratio"] == pytest.approx(5.0 / 5.4)
    se_r = math.sqrt(1.028 / 5.4 ** 2 + 1.52 / 5.0 ** 2)
    assert c["ratio_ci_low"] == pytest.approx(5.0 / 5.4 * math.exp(-1.959964 * se_r), rel=1e-5)
    # a shorter horizon: tau = 3 cuts the curve at 3 (A: 2*1 + 1*0.8 = 2.8)
    assert ss.rmst(*A, tau=3)["rmst"] == pytest.approx(2.8)
    # no events: the area is tau and the SE 0
    z = ss.rmst([5, 6, 7], [0, 0, 0], tau=5)
    assert z["rmst"] == pytest.approx(5.0) and z["se"] == 0


def _two_group_table(tmp_path):
    rows = [{"animal": f"a{i}", "group": "control", "time": t, "status": e} for i, (t, e) in enumerate(zip(*A))]
    rows += [{"animal": f"b{i}", "group": "treated", "time": t, "status": e} for i, (t, e) in enumerate(zip(*B))]
    pd.DataFrame(rows).to_csv(tmp_path / "survival.csv", index=False)
    return tmp_path / "survival.csv"


def test_rmst_session_stores_ids_table_writer_and_replay(tmp_path):
    p = _two_group_table(tmp_path)
    s = sv.SurvivalSession(ArtifactStore(tmp_path / "run"))
    s.load(_paths=[p])
    res = s.rmst()
    # default tau: the smallest of the groups' largest follow-up times (8 for control, 9 for treated)
    assert res["tau"] == 8 and res["reference"] == "control"
    g = s.store.get
    assert g("survival/survival/rmst/tau").value == 8
    assert g("survival/survival/rmst/control/rmst").value == pytest.approx(5.4)
    assert g("survival/survival/rmst/treated/se").value == pytest.approx(math.sqrt(1.52))
    assert g("survival/survival/rmst/treated_vs_control/diff").value == pytest.approx(-0.4)
    assert g("survival/survival/rmst/treated_vs_control/p").value > 0.5
    assert g("survival/survival/rmst/treated_vs_control/ratio").value == pytest.approx(5 / 5.4)
    t = s.table("rmst")
    assert list(t["group"]) == ["control", "treated"] and t["diff"].isna().tolist() == [True, False]
    # a tau past a group's follow-up (control ends censored at 8) is refused
    with pytest.raises(sv.SurvivalError, match="past the follow-up"):
        s.rmst(tau=9)
    s.rmst(tau=6)
    assert g("survival/survival/rmst/control/rmst").value == pytest.approx(2 + 1.6 + 1.2)
    # replay from the recipe gives the same numbers; the methods text names the method and its source
    st2 = ArtifactStore(tmp_path / "replay")
    sv.replay(s.recipe(), [p], st2)
    assert st2.get("survival/survival/rmst/control/rmst").value == pytest.approx(4.8)
    text, refs = sv.methods_text(s.recipe())
    assert "Restricted mean survival time" in text and "rmst" in refs
    assert "Royston" in sv.REFERENCES["rmst"]


def test_rmst_tool_three_groups_holm_and_write_table(tmp_path):
    d = tmp_path / "data"
    make_survival_table(d, seed=4, n_per_group=15, groups=("control", "low", "high"))
    ws = T.Workspace(d, tmp_path / "out")
    _x(ws, "survival_load", {"files": ["survival.csv"]})
    r = _x(ws, "survival_rmst", {"reference": "control"})
    assert "error" not in r, r
    assert len(r["contrasts"]) == 2 and all("p_holm" in c for c in r["contrasts"])
    assert ws.store.get("survival/survival/rmst/high_vs_control/p_holm") is not None
    w = _x(ws, "survival_write_table", {"filename": "rmst.csv", "what": "rmst"})
    assert "error" not in w, w
    df = pd.read_csv(tmp_path / "out" / "rmst.csv")
    assert {"rmst", "ci_low", "diff", "ratio", "p_holm", "tau"} <= set(df.columns)


# ------------------------------------------------------------------ ratio test
def test_exact_test_matches_the_binomial_and_chisq_matches_scipy():
    for x, n, p in [(3, 10, 0.75), (9, 12, 0.5), (1, 20, 0.25)]:
        pv, how = rt.exact_multinomial_p([x, n - x], [p, 1 - p])
        assert pv == pytest.approx(binomtest(x, n, p).pvalue, rel=1e-9) and how == "exact binomial"
    r = rt.ratio_test({"WT": 30, "Het": 50, "KO": 10}, "1:2:1")
    assert r["method"] == "chisq" and r["df"] == 2
    assert r["p"] == pytest.approx(chisquare([30, 50, 10], [22.5, 45, 22.5]).pvalue)
    ko = r["rows"][2]
    assert ko["expected"] == 22.5 and ko["adj_residual"] < -1.96
    lo, hi = rt.wilson(10, 90)
    assert lo < 10 / 90 < hi
    assert ko["simul_ci_low"] <= ko["ci_low"] and ko["simul_ci_high"] >= ko["ci_high"]   # simultaneous is wider


def test_small_counts_use_the_exact_multinomial_test():
    # 8 pups 3:5:0 against 1:2:1: expected 2, 4, 2 -> exact; p by brute force over all 45 tables
    r = rt.ratio_test({"WT": 3, "Het": 5, "KO": 0}, {"WT": 1, "Het": 2, "KO": 1})
    assert r["method"] == "exact" and r["small_expected"] == ["WT", "Het", "KO"]
    from math import factorial
    def pr(a, b, c):
        return factorial(8) / (factorial(a) * factorial(b) * factorial(c)) * .25 ** a * .5 ** b * .25 ** c
    obs = pr(3, 5, 0)
    want = sum(pr(a, b, 8 - a - b) for a in range(9) for b in range(9 - a) if pr(a, b, 8 - a - b) <= obs * (1 + 1e-7))
    assert r["p"] == pytest.approx(want)
    with pytest.raises(rt.RatioError):
        rt.ratio_test({"WT": 3, "Het": 5}, "1:2:1")


def test_ratio_tool_refuses_typed_counts_and_reads_a_table(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    geno = ["+/+"] * 9 + ["+/-"] * 21 + ["-/-"] * 2
    pd.DataFrame({"pup": range(1, len(geno) + 1), "genotype": geno}).to_csv(d / "pups.csv", index=False)
    ws = T.Workspace(d, tmp_path / "out")
    ws.sheet_text = "Het x het cross; 32 pups genotyped at P10."
    r = _x(ws, "ratio_test", {"name": "pups", "counts": {"WT": 9, "Het": 21, "KO": 2}, "expected": "1:2:1"})
    assert "error" in r and "typed" in r["error"]
    r = _x(ws, "ratio_test", {"name": "pups", "expected": {"WT": 1, "Het": 2, "KO": 1},
                                     "counts": {"file": "pups.csv", "column": "genotype",
                                                "map": {"+/+": "WT", "+/-": "Het", "-/-": "KO"}}})
    assert "error" not in r, r
    assert r["n"] == 32 and r["p"] < 0.05 and "KO" in r["note"]
    assert ws.store.get("stats/ratio/pups/cat/KO/observed").value == 2
    assert ws.store.get("stats/ratio/pups/p").provenance["tool"] == "ratio_test"
    # stored counts cited as [[id]] are accepted; a missing category (no -/- pups) must still be listed
    ws.store.number("study/ko_count", 0, "", "KO pups", {"tool": "test"})
    ws.store.number("study/wt_count", 9, "", "WT pups", {"tool": "test"})
    ws.store.number("study/het_count", 21, "", "Het pups", {"tool": "test"})
    r = _x(ws, "ratio_test", {"name": "stored", "expected": "1:2:1",
                                     "counts": {"WT": "[[study/wt_count]]", "Het": "[[study/het_count]]",
                                                "KO": "[[study/ko_count]]"}})
    assert "error" not in r and r["n"] == 30
    # a number the sheet writes is accepted as a typed count
    r = _x(ws, "ratio_test", {"name": "sheet", "expected": "1:1", "counts": {"m": 32, "f": "[[study/het_count]]"}})
    assert "error" not in r, r


# ------------------------------------------------------------------ western blot unit of replication
class _Blot:
    def __init__(self, labels):
        self.labels = dict(enumerate(labels, 1))
        self.excluded = {}


def _wb(tmp_path, blots):
    """A session with normalized lanes {blot: [(label, value), ...]} (no images needed for summarize)."""
    s = WesternBlotSession(ArtifactStore(tmp_path / "run"))
    for bl, lanes in blots.items():
        s.blots[bl] = _Blot([lab for lab, _ in lanes])
        s.norm[(bl, "pakt")] = {"loading": (bl, "gapdh"), "control_lanes": [1], "total_protein": False,
                                "lanes": {k: {"lane": k, "label": lab, "normalized": v, "ratio": v,
                                              "status": "ok"} for k, (lab, v) in enumerate(lanes, 1)}}
    return s


def test_wb_replicate_map_averages_technical_lanes_and_blots(tmp_path):
    # two blots re-run the same three lysates per group (m1..m6); one lane of m2 is loaded twice on blot1
    b1 = [("WT1", 1.0), ("WT2", 1.2), ("WT2", 1.4), ("WT3", 0.8), ("KO1", 2.0), ("KO2", 2.2), ("KO3", 2.6)]
    b2 = [("WT1", 1.1), ("WT2", 1.0), ("WT3", 0.9), ("KO1", 2.1), ("KO2", 2.4), ("KO3", 2.5)]
    s = _wb(tmp_path, {"blot1": b1, "blot2": b2})
    old = {r["label"]: r for r in s.summarize("pakt")["samples"]}
    assert old["WT2"]["n_blots"] == 2                        # today's behaviour and IDs kept
    assert s.store.get("wb/sample/WT2/pakt/n_blots").value == 2
    # the conditions give each label one animal: the blots are technical -> warn
    conds = {f"{g}{i}": {"genotype": g, "subject": f"m{i}{g}"} for g in ("WT", "KO") for i in (1, 2, 3)}
    f = s.check_replicate_unit(conds)
    assert f and f[0].code == "wb.blots_as_replicates" and f[0].severity == "warn"
    # group labels with an explicit map: lanes then blots of one animal are averaged, n counts animals
    gl = {"blot1": [(lab[:-1], v) for lab, v in b1], "blot2": [(lab[:-1], v) for lab, v in b2]}
    s2 = _wb(tmp_path / "b", gl)
    reps = {f"blot{b}/lane{k}": lab for b, lanes in ((1, b1), (2, b2)) for k, (lab, _) in enumerate(lanes, 1)}
    res = s2.summarize("pakt", replicates=reps)
    summ = {r["label"]: r for r in res["samples"]}
    assert summ["WT"]["n_bio"] == 3 and summ["WT"]["n_blots"] == 2
    wt2 = ((1.2 + 1.4) / 2 + 1.0) / 2
    assert s2.store.get("wb/bio/WT2/pakt/normalized").value == pytest.approx(wt2)
    want = (1.05 + wt2 + 0.85) / 3
    assert summ["WT"]["normalized_mean"] == pytest.approx(want)
    assert s2.store.get("wb/sample/WT/pakt/normalized").value == pytest.approx(want)
    assert s2.store.get("wb/sample/WT/pakt/n_bio").value == 3
    assert not s2.check_replicate_unit(conds)
    assert "biological replicate" in methods_text(s2.recipe())


def test_wb_lane_level_test_with_repeated_samples_is_flagged(tmp_path):
    s = _wb(tmp_path, {"blot1": [("ctrl", 1.0), ("A", 1.3), ("A", 1.4), ("A", 1.2), ("B", 2.0), ("B", 2.1),
                                 ("B", 1.9)]})
    tests = [{"name": "lanes", "value_id": "wb/blot1/{sample}/pakt/normalized",
              "samples": ["lane2", "lane3", "lane4", "lane5", "lane6", "lane7"]}]
    f = s.check_replicate_unit({}, tests)
    assert f and "lanes" in f[0].message and set(f[0].samples) == {"A", "B"}


def test_wb_summarize_tool_takes_the_replicate_from_the_conditions(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    ws = T.Workspace(d, tmp_path / "out")
    s = _wb(tmp_path, {"blot1": [("WT-a", 1.0), ("WT-b", 1.2), ("WT-c", 0.9)],
                       "blot2": [("WT-a", 1.1), ("WT-b", 1.0), ("WT-c", 1.0)]})
    s.store = ws.store
    ws.assays["westernblot"] = s
    ws.conditions = {lab: {"genotype": "WT", "mouse": lab[-1]} for lab in ("WT-a", "WT-b", "WT-c")}
    r = _x(ws, "wb_summarize", {"target": "pakt"})
    assert any(f["code"] == "wb.blots_as_replicates" for f in r["findings"]), r
    r = _x(ws, "wb_summarize", {"target": "pakt", "replicate": "mouse"})
    assert "error" not in r, r
    assert [x["n_bio"] for x in r["samples"]] == [1, 1, 1]
    assert not any(f.code == "wb.blots_as_replicates" for f in ws.findings.items)
    assert _x(ws, "wb_summarize", {"replicate": "litter"})["error"]
