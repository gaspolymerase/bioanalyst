import numpy as np
import pytest

from benchanalyst import stats


def test_two_group_welch_and_ci():
    rng = np.random.default_rng(0)
    v = {f"a{i}": x for i, x in enumerate(rng.normal(10, 1, 6))}
    v.update({f"b{i}": x for i, x in enumerate(rng.normal(13, 1, 6))})
    g = {k: k[0] for k in v}
    r, f = stats.compare(v, g, "two_group", order=["a", "b"])
    assert r["tested"] and r["p"] < 0.01 and f == []
    e = r["effect"]
    assert e["ci_low"] < e["difference"] < e["ci_high"] and 1.5 < e["difference"] < 4.5


def test_too_few_replicates_blocks():
    r, f = stats.compare({"a1": 1, "a2": 2, "b1": 3}, {"a1": "a", "a2": "a", "b1": "b"}, "two_group")
    assert not r["tested"] and f[0].code == "stats.too_few_replicates" and f[0].severity == "block"


def test_multi_group_and_paired_and_repeated():
    rng = np.random.default_rng(1)
    v, g, subj = {}, {}, {}
    for grp, mu in [("ctl", 0), ("lo", 1), ("hi", 3)]:
        for i in range(5):
            k = f"{grp}{i}"
            v[k], g[k], subj[k] = rng.normal(mu, 0.5), grp, f"m{i}"
    r, _ = stats.compare(v, g, "multi_group", order=["ctl", "lo", "hi"])
    assert r["p"] < 1e-4 and len(r["pairwise"]) == 3
    hi = [p for p in r["pairwise"] if p["contrast"] == "hi - ctl"][0]
    assert hi["ci_low"] < 3 < hi["ci_high"] or abs(hi["difference"] - 3) < 1
    pv = {k: x for k, x in v.items() if g[k] in ("ctl", "hi")}
    r, _ = stats.compare(pv, g, "paired", subj, order=["ctl", "hi"])
    assert r["n_pairs"] == 5 and r["effect"]["difference"] > 2
    rv, rg, rs = {}, {}, {}
    for m in range(4):
        base = rng.normal(0, 1)
        for rep in range(3):
            for grp, mu in [("wt", 0), ("ko", 2)]:
                k = f"{grp}_m{m}_{rep}_{grp}"
                rv[k], rg[k], rs[k] = base + mu + rng.normal(0, 0.3), grp, f"{grp}{m}"
    r, f = stats.compare(rv, rg, "repeated", rs, order=["wt", "ko"])
    assert r["tested"], f
    (term,) = r["effect"]
    assert 1 < r["effect"][term]["coef"] < 3.5


def test_bad_design():
    with pytest.raises(stats.StatsError):
        stats.compare({"a": 1}, {"a": "x"}, "anova")
