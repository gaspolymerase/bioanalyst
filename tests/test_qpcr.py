import json

import numpy as np
import pandas as pd
import pytest

from benchanalyst import agent
from benchanalyst import tools_qpcr  # noqa: F401  registers the qpcr tools (tools.py imports it once integrated)
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import qpcr
from benchanalyst.synth_qpcr import make_run, truth_path
from conftest import ScriptedClient

REFS = ["GAPDH", "ACTB"]


def _session(tmp_path, plant=(), seed=3, curve=True, **kw):
    task = tmp_path / "run_data"
    info = make_run(task, seed=seed, plant=plant)
    s = qpcr.QpcrSession(ArtifactStore(tmp_path / "out"))
    s.load(["results.csv"], lambda n: task / n)
    if curve:
        s.standard_curve()
    s.relative_expression(REFS, groups=info["samples"], control_group="vehicle", **kw)
    return s, task, info


def _codes(s):
    return {f.code: f for f in s.findings}


def test_fold_changes_recovered(tmp_path):
    s, task, _ = _session(tmp_path)
    assert s.expr_params["method"] == "livak"
    m = s.expr.merge(pd.read_csv(truth_path(task)), on=["sample", "target"])
    err = (m.fold_change / m.true_fold_change - 1).abs()
    assert err.median() < 0.06 and err.max() < 0.2, m
    # group fold changes and CIs cover the truth; control group is 1 by construction
    st = s.store
    assert abs(st.get("qpcr/IL6/group/LPS/fold_change").value / 8 - 1) < 0.1
    assert abs(st.get("qpcr/TNF/group/LPS/fold_change").value / 0.5 - 1) < 0.1
    assert st.get("qpcr/IL6/group/vehicle/fold_change").value == pytest.approx(1.0)
    for t, fc in (("IL6", 8), ("TNF", 0.5)):
        assert st.get(f"qpcr/{t}/group/LPS/fc_ci_low").value < fc < st.get(f"qpcr/{t}/group/LPS/fc_ci_high").value
        assert st.get(f"qpcr/{t}/group/LPS/p").value < 0.01
    for t in ("GAPDH", "ACTB", "IL6", "TNF"):
        assert 95 < st.get(f"qpcr/{t}/efficiency").value < 105
    assert st.get("qpcr/IL6/C01/ct_mean").unit == "Ct"
    # no problems planted, none raised above info
    assert not [f for f in s.findings if f.severity != "info"], s.findings


@pytest.mark.parametrize("plant,code,severity", [
    ("ntc_contamination", "qpcr.ntc_contamination", "block"),
    ("high_replicate_sd", "qpcr.high_replicate_sd", "warn"),
    ("unstable_reference", "qpcr.unstable_reference", "warn"),
    ("low_efficiency", "qpcr.efficiency_out_of_range", "warn"),
    ("outlier_well", "qpcr.replicate_outlier", "warn"),
])
def test_planted_problems_raise_findings(tmp_path, plant, code, severity):
    s, task, info = _session(tmp_path, plant=(plant,))
    found = _codes(s)
    assert code in found and found[code].severity == severity, sorted(found)
    others = {c for c, f in found.items() if f.severity != "info" and c != code}
    assert not others, others
    if plant == "ntc_contamination":
        assert found[code].samples == ["IL6"]
    if plant == "high_replicate_sd":
        assert found[code].samples == [info["high_sd_sample"]] and found[code].evidence["target"] == "TNF"
        assert not s.dropped     # spread, not one outlier: nothing removed
        assert found[code].evidence["proposed_well"]          # ... but the furthest replicate is named
    if plant == "unstable_reference":
        assert found[code].samples == ["GAPDH"]
    if plant == "outlier_well":
        # proposed, never removed on its own
        assert not s.dropped
        d = s.proposed[0]
        assert d["sample"] == info["outlier_sample"] and d["target"] == "IL6" and d["ct"] - d["others_mean"] > 2
        assert d["clear"] and found[code].evidence["well"] == d["well"] and "Proposed for exclusion" in found[code].message
        r = s.reps.set_index(["sample", "target"]).loc[(info["outlier_sample"], "IL6")]
        assert r.n_used == 3 and r.ct_sd > qpcr.REP_SD_WARN and r.proposed_outlier == d["well"]
        # excluded only when the scientist says so
        s2 = qpcr.QpcrSession(ArtifactStore(tmp_path / "out2"))
        s2.load(["results.csv"], lambda n: task / n, exclude_wells={d["well"]: "pipetting error"})
        r2 = s2.reps.set_index(["sample", "target"]).loc[(info["outlier_sample"], "IL6")]
        assert r2.n_used == 2 and r2.ct_sd < qpcr.REP_SD_WARN
        assert s2.dropped == [{"well": d["well"], "sample": d["sample"], "target": "IL6", "ct": round(d["ct"], 3),
                               "reason": "pipetting error"}]
        assert "qpcr.replicate_outlier" not in _codes(s2) and "qpcr.wells_excluded" in _codes(s2)
        assert "pipetting error" in qpcr.methods_text(s2.recipe())
        with pytest.raises(qpcr.QpcrError, match="not on the plate"):
            qpcr.QpcrSession(ArtifactStore(tmp_path / "out3")).load(["results.csv"], lambda n: task / n,
                                                                    exclude_wells=["Z99"])


def test_pfaffl_vs_livak_switch(tmp_path):
    s, task, info = _session(tmp_path, plant=("low_efficiency",))
    assert s.expr_params["method"] == "pfaffl"
    assert 75 < s.store.get("qpcr/IL6/efficiency").value < 85
    truth = pd.read_csv(truth_path(task))
    m = s.expr.merge(truth, on=["sample", "target"])
    il6 = m[m.target == "IL6"]
    assert ((il6.fold_change / il6.true_fold_change - 1).abs()).max() < 0.2
    pf = s.store.get("qpcr/IL6/group/LPS/fold_change").value
    # forcing Livak on an 80%-efficient assay overstates the 8-fold change (8^(1/log2 1.8) ~ 11.6)
    s.relative_expression(REFS, groups=info["samples"], control_group="vehicle", method="livak")
    lv = s.store.get("qpcr/IL6/group/LPS/fold_change").value
    assert abs(pf / 8 - 1) < 0.1 and lv > 10
    # given efficiencies override the curve; within 90-110% that means Livak again
    s.relative_expression(REFS, groups=info["samples"], control_group="vehicle", efficiencies={"IL6": 100})
    assert s.expr_params["method"] == "livak"
    # without any curve, efficiencies are unknown: Livak
    s2, _, _ = _session(tmp_path / "b", plant=("low_efficiency",), curve=False)
    assert s2.expr_params["method"] == "livak"


def test_undetermined_biorad_and_plate_map(tmp_path):
    rng = np.random.default_rng(0)
    rows = []
    wells = iter(f"{r}{c:02d}" for r in "ABCDEFGH" for c in range(1, 13))
    for s, shift in (("ctl1", 0), ("ctl2", 0.2), ("ctl3", -0.1), ("kd1", 2), ("kd2", 2.1), ("kd3", 1.8)):
        for tgt, base in (("Hprt", 22.0), ("Gene", 25.0)):
            for k in range(3):
                ct = base + (shift if tgt == "Gene" else 0) + rng.normal(0, 0.05)
                cq = "NaN" if (s == "kd3" and tgt == "Gene" and k == 0) else f"{ct:.2f}"
                rows.append((next(wells), "SYBR", tgt, "Unkn", s, cq))
    for tgt in ("Hprt", "Gene"):
        rows.append((next(wells), "SYBR", tgt, "NTC", "", ""))
    rows.append((next(wells), "SYBR", "Gene", "Unkn", "", "36.10"))      # a well with no sample: left out
    lines = ["Well,Fluor,Target,Content,Sample,Cq"] + [",".join(r) for r in rows]
    (tmp_path / "cfx.csv").write_text("\n".join(lines) + "\n")
    df = qpcr.read_export(tmp_path / "cfx.csv")
    assert set(df.task) == {"unknown", "ntc"} and df.well.iloc[0] == "A1"
    assert (~df[df.task == "ntc"].detected).all()
    s = qpcr.QpcrSession(ArtifactStore(tmp_path / "o"))
    s.load(["cfx.csv"], lambda n: tmp_path / n)
    r = s.reps.set_index(["sample", "target"]).loc[("kd3", "Gene")]
    assert r.n_wells == 3 and r.n_detected == 2 and np.isfinite(r.ct_mean)
    assert "qpcr.inconsistent_detection" in _codes(s) and "qpcr.unnamed_wells" in _codes(s)
    assert "qpcr.ntc_contamination" not in _codes(s)
    res = s.relative_expression(["Hprt"], control_samples=["ctl1", "ctl2", "ctl3"])
    assert res["groups"] == [] and res["method"] == "livak"
    fc = s.expr.set_index("sample").fold_change
    assert 0.2 < fc["kd1"] < 0.3 and abs(np.log2(fc[["ctl1", "ctl2", "ctl3"]]).mean()) < 1e-9

    # ABI-style export without sample names + a plate map; Undetermined everywhere in one sample
    abi = ["[Sample Setup]", "", "Well,Sample Name,Detector,Ct"]
    pm = ["Well,Sample Name,Task"]
    for i, (s_, det, ct) in enumerate([("a", "Ref", 20.0), ("a", "Ref", 20.1), ("a", "X", 24), ("a", "X", 24.1),
                                       ("b", "Ref", 20.0), ("b", "Ref", 20.0), ("b", "X", "Undetermined"),
                                       ("b", "X", "Undetermined"), ("w", "X", 33.0), ("w", "X", 33.2)]):
        w = f"{'ABCDEFGH'[i // 12]}{i % 12 + 1}"
        abi.append(f"{w},,{det},{ct}")
        pm.append(f"{w},{'water' if s_ == 'w' else s_},")
    (tmp_path / "abi.txt").write_text("\n".join(abi) + "\n")
    (tmp_path / "map.csv").write_text("\n".join(pm) + "\n")
    s = qpcr.QpcrSession(ArtifactStore(tmp_path / "o2"))
    s.load(["abi.txt"], lambda n: tmp_path / n, plate_map="map.csv")
    assert s.sample_names() == ["a", "b"]
    assert "qpcr.not_detected" in _codes(s)
    f = _codes(s)["qpcr.ntc_contamination"]           # water at Ct 33 < 35
    assert f.severity == "block" and f.samples == ["X"]
    s.relative_expression(["Ref"], control_samples=["a"])
    assert s.expr.set_index("sample").loc["b", "status"] == "not detected"
    assert np.isnan(s.store.get("qpcr/X/b/fold_change").value)


def test_parse_ct_and_efficiency_units():
    for v in ("Undetermined", "", "NaN", "No Ct", "N/A", None, "-"):
        assert np.isnan(qpcr.parse_ct(v))
    assert qpcr.parse_ct(" 23.5 ") == 23.5
    assert qpcr.efficiency_pct(95) == 95 and qpcr.efficiency_pct(0.95) == pytest.approx(95)
    assert qpcr.efficiency_pct(1.95) == pytest.approx(95)
    c = qpcr.fit_standard_curve([100, 10, 1, 0.1], [20, 23.32, 26.64, 29.96])
    assert c["efficiency_pct"] == pytest.approx(100, abs=0.5) and c["r2"] > 0.999


def test_near_detection_limit_caveat(tmp_path):
    lines = ["Well Position,Sample Name,Target Name,Task,CT"]
    i = 0
    for s, ct_x in (("c1", 30), ("c2", 30.2), ("c3", 29.9), ("t1", 36.2), ("t2", 36.0), ("t3", 36.4)):
        for tgt, ct in (("REF", 20.0), ("X", ct_x)):
            for k in range(2):
                lines.append(f"{'ABCDEFGH'[i // 12]}{i % 12 + 1},{s},{tgt},UNKNOWN,{ct + 0.02 * k:.2f}")
                i += 1
    (tmp_path / "e.csv").write_text("\n".join(lines) + "\n")
    s = qpcr.QpcrSession(ArtifactStore(tmp_path / "o"))
    s.load(["e.csv"], lambda n: tmp_path / n)
    assert set(_codes(s)["qpcr.near_detection_limit"].samples) == {"t1", "t2", "t3"}
    groups = {x: ("ctl" if x.startswith("c") else "trt") for x in s.sample_names()}
    res = s.relative_expression(["REF"], groups=groups, control_group="ctl")
    assert {c["sample"] for c in res["caveats"]} == {"t1", "t2", "t3"}
    assert s.store.get("qpcr/X/t1/status").value == "near detection limit"


def test_methods_text_and_replay(tmp_path):
    s, task, info = _session(tmp_path, plant=("low_efficiency",))
    rec = json.loads(json.dumps(s.recipe()))
    txt = qpcr.methods_text({"assays": {"qpcr": rec}})
    assert "Pfaffl" in txt and "GAPDH and ACTB" in txt and "vehicle" in txt and "Welch" in txt
    assert "results.csv" in txt and "0.3 Ct" in txt
    rep = qpcr.replay(rec, task, ArtifactStore(tmp_path / "rep"))
    a = {k: v.value for k, v in s.store.items.items() if v.kind == "number"}
    b = {k: v.value for k, v in rep.store.items.items() if v.kind == "number"}
    assert a.keys() == b.keys() and all(np.isclose(a[k], b[k], equal_nan=True) for k in a)
    assert qpcr.methods_text({"version": 1, "ops": []}) == ""


def test_scripted_qpcr_run_and_replay(tmp_path):
    task = tmp_path / "plate"
    info = make_run(task, seed=11, plant=("high_replicate_sd",))
    conditions = {s: {"treatment": g} for s, g in info["samples"].items()}

    def ack_all(messages):
        res = json.loads(messages[-1]["content"])
        return [("acknowledge", {"key": f["key"], "handling": "reported with a caveat"})
                for f in res["open_findings"]] or [("list_artifacts", {"prefix": "qpcr/IL6/group"})]

    steps = [
        [("read_file", {"name": "task.md"})],
        [("qpcr_load", {})],
        [("qpcr_standard_curve", {})],
        [("record_conditions", {"conditions": conditions})],
        [("qpcr_relative_expression", {"reference_genes": ["GAPDH", "ACTB"], "control_group": "vehicle"})],
        [("qpcr_write_table", {"filename": "fold_changes.csv", "what": "fold_changes"})],
        [("verify", {})],
        ack_all,
        [("finish", {"report": "IL6 efficiency [[qpcr/IL6/efficiency]]. LPS raised IL6 "
                               "[[qpcr/IL6/group/LPS/fold_change]]-fold (95% CI [[qpcr/IL6/group/LPS/fc_ci_low]] to "
                               "[[qpcr/IL6/group/LPS/fc_ci_high]], p = [[qpcr/IL6/group/LPS/p]]) and changed TNF "
                               "[[qpcr/TNF/group/LPS/fold_change]]-fold. T01 IL6: [[qpcr/IL6/T01/fold_change]]."})],
    ]
    out = tmp_path / "run"
    meta = agent.analyze(task, out, AgentConfig(max_turns=14), client=ScriptedClient(steps))
    assert meta["finished"], meta
    got = pd.read_csv(out / "fold_changes.csv").merge(pd.read_csv(truth_path(task)), on=["sample", "target"])
    assert {"sample", "target", "fold_change"} <= set(got.columns) and len(got) == 16
    assert ((got.fold_change / got.true_fold_change - 1).abs()).median() < 0.1
    rep_md = (out / "report.md").read_text()
    assert "qpcr.high_replicate_sd" in rep_md and "[[" not in rep_md
    recipe = json.loads((out / "recipe.json").read_text())
    assert recipe["assays"]["qpcr"]["ops"][-1]["op"] == "relative_expression"
    rep = qpcr.replay(out / "recipe.json", task, ArtifactStore(tmp_path / "rep"))
    a = {x["id"]: x["value"] for x in json.loads((out / "artifacts.json").read_text())
         if x["kind"] == "number" and x["id"].startswith("qpcr/")}
    b = {k: v.value for k, v in rep.store.items.items() if v.kind == "number"}
    assert a.keys() == set(b) and all(np.isclose(b[k], a[k] if a[k] is not None else np.nan, equal_nan=True)
                                      for k in a)
    assert "Livak" in qpcr.methods_text(recipe)
