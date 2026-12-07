"""Plate-reader assays: readers, dose-response, protein, reporter, QC flags, replay and a scripted agent run."""

import json
import math

import numpy as np
import pandas as pd
import pytest

from benchanalyst import agent
from benchanalyst import synth_platereader as synth
from benchanalyst import tools as T
from benchanalyst import tools_platereader  # noqa: F401  (registers the plate_* tools)
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import platereader as pr
from conftest import ScriptedClient

LUC_READS = {"firefly": "luciferase.csv#1", "renilla": "luciferase.csv#2"}


def _task(tmp_path, plant=(), seed=0, parts=("viability", "bca", "luciferase")):
    d = tmp_path / "plates"
    truth = synth.make_task(d, seed=seed, plant=plant, parts=parts)
    return d, truth


def _session(d, tmp_path):
    return pr.PlateSession(ArtifactStore(tmp_path / "out"), resolve=lambda n: d / n)


def _viability(d, tmp_path, **kw):
    s = _session(d, tmp_path)
    s.load("viability", "viability_layout.csv", "viability.csv", readout="luminescence")
    res = s.dose_response("viability", **kw)
    return s, {c["compound"]: c for c in res["compounds"]}


def _codes(s):
    return {f.code: f for f in s.findings}


# ----------------------------------------------------------------- readers
def test_reads_384_grid_long_table_blocks_and_label_maps(tmp_path):
    rows = pr.ROWS
    lines = ["Reader,X", "Read,Fluorescence", "", "," + ",".join(str(c) for c in range(1, 25))]
    for i, r in enumerate(rows):
        lines.append(r + "," + ",".join("OVRFLW" if (r, c) == ("P", 24) else str(100 * i + c) for c in range(1, 25)))
    (tmp_path / "p384.csv").write_text("\n".join(lines) + "\n")
    v = pr.read_plate(tmp_path / "p384.csv")
    assert len(v) == 384 and v["A1"] == 1 and v["P23"] == 1523 and v["P24"] == float("inf")
    assert pr.plate_format(v) == 384 and pr.is_outer("P5", 384) and not pr.is_outer("O5", 384)
    # long table with two reads; #2 is the second value column
    pd.DataFrame({"Well": [f"{r}{c:02d}" for r in "ABCDEFGH" for c in range(1, 13)],
                  "Firefly": np.arange(96.0), "Renilla": np.arange(96.0) * 2}).to_csv(tmp_path / "long.csv", index=False)
    assert pr.read_plate(tmp_path / "long.csv")["B1"] == 12
    assert pr.read_plate(tmp_path / "long.csv", block=2)["B1"] == 24
    # a label grid: roles from the labels, compound@conc
    grid = ["," + ",".join(str(c) for c in range(1, 13))]
    for r in "ABCDEFGH":
        grid.append(r + ",BLANK,DMSO,POS,STD3,CMP-A@0.3,L01," + ",".join([""] * 6))
    (tmp_path / "map.csv").write_text("\n".join(grid) + "\n")
    lay = pr.read_layout(tmp_path / "map.csv")
    assert [lay[f"A{c}"].role for c in range(1, 7)] == ["blank", "vehicle", "positive", "standard", "compound", "sample"]
    assert lay["A5"].name == "CMP-A" and lay["A5"].conc == 0.3 and "A7" not in lay


def test_1536_well_plate_long_table_and_grid(tmp_path):
    """GDSC screening plates (public GDSC2 raw data) are 1536-well: rows A-Z then AA-AF, 48 columns."""
    labels = pr.ROW_LABELS
    assert len(labels) == 32 and labels[26] == "AA" and labels[-1] == "AF"
    wells = [f"{r}{c}" for r in labels for c in range(1, 49)]
    pd.DataFrame({"well": wells, "lum": np.arange(1536.0)}).to_csv(tmp_path / "p1536.csv", index=False)
    v = pr.read_plate(tmp_path / "p1536.csv")
    assert len(v) == 1536 and v["A1"] == 0 and v["B1"] == 48 and v["AF48"] == 1535
    assert pr.plate_format(v) == 1536 and pr.plate_format(["A1", "Q2"]) == 1536
    assert pr.is_outer("AF3", 1536) and pr.is_outer("C48", 1536) and not pr.is_outer("P24", 1536)
    grid = ["," + ",".join(str(c) for c in range(1, 49))]
    grid += [r + "," + ",".join(str(i * 48 + c - 1) for c in range(1, 49)) for i, r in enumerate(labels)]
    (tmp_path / "g1536.csv").write_text("\n".join(grid) + "\n")
    assert pr.read_plate(tmp_path / "g1536.csv") == v
    # a dose-response on a 1536-well layout (blank, DMSO, one compound) runs end to end
    lay = [{"well": f"AA{c}", "role": "blank", "name": "", "conc": ""} for c in range(2, 8)]
    lay += [{"well": f"AB{c}", "role": "vehicle", "name": "DMSO", "conc": ""} for c in range(2, 8)]
    conc = [10.0 / 3 ** k for k in range(7)]
    lay += [{"well": f"{r}{40 + k}", "role": "compound", "name": "D1", "conc": c}
            for r in ("C", "D") for k, c in enumerate(conc)]
    pd.DataFrame(lay).to_csv(tmp_path / "map1536.csv", index=False)
    sig = {w: 100.0 for w in wells}
    sig.update({f"AA{c}": 10.0 for c in range(2, 8)})
    sig.update({f"{r}{40 + k}": 10 + 90 / (1 + c / 0.5) for r in ("C", "D") for k, c in enumerate(conc)})
    pd.DataFrame({"well": list(sig), "lum": list(sig.values())}).to_csv(tmp_path / "r1536.csv", index=False)
    s = pr.PlateSession(ArtifactStore(tmp_path / "out"), resolve=lambda n: tmp_path / n)
    assert s.load("p", "map1536.csv", plate_file="r1536.csv", readout="luminescence")["format"] == 1536
    c = s.dose_response("p")["compounds"][0]
    assert c["status"] == "ok" and abs(c["ic50"] / 0.5 - 1) < 0.05


def test_single_well_titrations_noise_and_steps_get_no_ic50_number(tmp_path):
    """GDSC2 public raw plates (one well per dose): an inactive drug whose wells scatter around 100%
    with one low well used to get an 'IC50' from a step-shaped fit (Hill at its bound, R^2 0.1-0.4)."""
    conc = [10.0 / 3 ** k for k in range(7)]
    lay = [{"well": f"A{c}", "role": "blank", "name": "", "conc": ""} for c in range(1, 7)]
    lay += [{"well": f"B{c}", "role": "vehicle", "name": "DMSO", "conc": ""} for c in range(1, 13)]
    noise = [104, 97, 99, 68, 103, 96, 101]              # inactive: scatter, one low well mid-range
    step = [3, 4, 5, 97, 99, 101, 100]                    # all-or-nothing between 1.11 and 0.37 uM
    lay += [{"well": f"C{k + 1}", "role": "compound", "name": "inactive", "conc": c} for k, c in enumerate(conc)]
    lay += [{"well": f"D{k + 1}", "role": "compound", "name": "steep", "conc": c} for k, c in enumerate(conc)]
    pd.DataFrame(lay).to_csv(tmp_path / "map.csv", index=False)
    sig = {f"{r}{c}": 100.0 for r in "ABCDEFGH" for c in range(1, 13)}
    sig.update({f"A{c}": 0.0 for c in range(1, 7)})
    sig.update({f"C{k + 1}": v for k, v in enumerate(noise)})
    sig.update({f"D{k + 1}": v for k, v in enumerate(step)})
    pd.DataFrame({"well": list(sig), "lum": list(sig.values())}).to_csv(tmp_path / "reads.csv", index=False)
    s = pr.PlateSession(ArtifactStore(tmp_path / "out"), resolve=lambda n: tmp_path / n)
    s.load("p", "map.csv", plate_file="reads.csv", readout="luminescence")
    comps = {c["compound"]: c for c in s.dose_response("p")["compounds"]}
    assert comps["inactive"]["status"] in ("no curve", "> max dose") and comps["inactive"].get("ic50") is None
    assert comps["steep"]["status"] == "step" and comps["steep"].get("ic50") is None
    assert comps["steep"]["ic50_text"] == f"between {conc[3]:g} and {conc[2]:g} uM"
    assert "plate.ic50_not_determined" in {f.code for f in s.findings}


# ----------------------------------------------------------- dose-response
def test_ic50s_recovered_with_ci_and_artifacts(tmp_path):
    d, truth = _task(tmp_path, parts=("viability",))
    s, comps = _viability(d, tmp_path)
    for name, t in truth["viability"]["ic50"].items():
        c = comps[name]
        assert c["status"] == "ok"
        assert 0.75 < c["ic50"] / t["ic50"] < 1.33, (name, c["ic50"], t["ic50"])
        assert c["ci_low"] < c["ic50"] < c["ci_high"]
        assert abs(c["hill"] - t["hill"]) / t["hill"] < 0.35 and c["r2"] > 0.95
        a = s.store.get(f"plate/viability/{name}/ic50")
        assert a.kind == "number" and a.unit == "uM"
        assert s.store.get(f"plate/viability/{name}/ic50_ci_low").kind == "number"
    assert s.store.get("plate/viability/qc/zprime").value > 0.5
    assert not {"plate.incomplete_curve", "plate.edge_effect", "plate.low_zprime", "plate.saturated_wells"} & set(_codes(s))


def test_ic50_outside_tested_doses_is_never_a_number(tmp_path):
    d, truth = _task(tmp_path, plant=("incomplete_curve",), parts=("viability",))
    assert truth["viability"]["ic50"]["CMP-C"]["expected_status"] == "> max dose"
    s, comps = _viability(d, tmp_path)
    c = comps["CMP-C"]
    assert c["status"] == "> max dose" and c["ic50"] is None and c["ic50_text"] == "> 10 uM"
    a = s.store.get("plate/viability/CMP-C/ic50")
    assert a.kind == "text" and a.value == "> 10 uM"
    assert s.store.get("plate/viability/CMP-C/ic50_ci_low") is None
    f = _codes(s)
    assert "CMP-C" in f["plate.incomplete_curve"].samples and "CMP-C" in f["plate.ic50_out_of_range"].samples
    assert not [x for x in s.verify() if x.code == "plate.extrapolated_ic50"]
    # a potent compound tested only above its IC50: '< min dose'
    low = [w for w, i in s.plates["viability"].layout.items() if i.name == "CMP-A" and i.conc < 0.1]
    r = s.dose_response("viability", compounds=["CMP-A"], exclude_wells=low)
    a = r["compounds"][0]
    assert a["status"] == "< min dose" and a["ic50"] is None and a["ic50_text"].startswith("< ")
    assert s.store.get("plate/viability/CMP-A/ic50").kind == "text"


# ------------------------------------------------------------------ protein
def test_protein_concentrations_range_and_dilution(tmp_path):
    d, truth = _task(tmp_path, parts=("bca",))
    s = _session(d, tmp_path)
    s.load("bca", "bca_layout.csv", "bca.csv")
    res = s.protein_quant("bca")
    assert res["curve"]["model"] == "quadratic" and res["curve"]["r2"] > 0.99 and "F-test" in res["curve"]["why"]
    assert res["blank"]["from"] == "zero standard"
    got = {r["sample"]: r for r in res["samples"]}
    for t in truth["protein"]:
        g = got[t["sample"]]
        assert g["status"] == t["expected_status"], t
        assert g["dilution"] == t["dilution"]
        if g["status"] == "ok":
            assert abs(g["conc"] - t["true_conc"]) / t["true_conc"] < 0.08, t
            assert s.store.get(f"plate/bca/{t['sample']}/conc").unit == "ug/mL"
        else:
            assert g["conc"] is None and s.store.get(f"plate/bca/{t['sample']}/conc") is None
    assert "plate.samples_out_of_range" in _codes(s)
    assert s.store.get("plate/bca/curve/model").value == "quadratic"


def test_protein_linear_curve_chosen_when_straight(tmp_path, monkeypatch):
    monkeypatch.setattr(synth, "bca_od", lambda x: 0.1 + 0.0009 * x)
    d, truth = _task(tmp_path, parts=("bca",), seed=3)
    s = _session(d, tmp_path)
    s.load("bca", "bca_layout.csv", "bca.csv")
    res = s.protein_quant("bca")
    assert res["curve"]["model"] == "linear"
    ok = [r for r in res["samples"] if r["status"] == "ok"]
    tr = {t["sample"]: t["true_conc"] for t in truth["protein"]}
    assert max(abs(r["conc"] - tr[r["sample"]]) / tr[r["sample"]] for r in ok) < 0.08


# ----------------------------------------------------------------- reporter
def test_dual_luciferase_fold_over_vehicle(tmp_path):
    d, truth = _task(tmp_path, parts=("luciferase",))
    s = _session(d, tmp_path)
    s.load("luc", "luciferase_layout.csv", reads=LUC_READS, readout="luminescence")
    res = s.reporter("luc", read="firefly", normalizer="renilla")
    got = {c["condition"]: c for c in res["conditions"]}
    assert res["control"] == "vehicle" and got["vehicle"]["fold"] == pytest.approx(1.0)
    for cond, fold in truth["reporter_fold"].items():
        assert abs(got[cond]["fold"] - fold) / fold < 0.15, (cond, got[cond]["fold"], fold)
        assert got[cond]["fold_ci_low"] < got[cond]["fold"] < got[cond]["fold_ci_high"]
    assert s.store.get("plate/luc/TNF_10ng/fold").kind == "number"
    assert s.store.get("plate/luc/TNF_10ng+inhibitor/fold") is not None
    assert not [f for f in s.findings if f.severity != "info"]


# ---------------------------------------------------------- planted problems
@pytest.mark.parametrize("plant,code", [("edge_effect", "plate.edge_effect"),
                                        ("saturated_wells", "plate.saturated_wells"),
                                        ("incomplete_curve", "plate.incomplete_curve"),
                                        ("bad_zprime", "plate.low_zprime")])
def test_each_planted_problem_is_flagged(tmp_path, plant, code):
    d, truth = _task(tmp_path, plant=(plant,), parts=("viability",))
    s, comps = _viability(d, tmp_path)
    f = _codes(s)
    assert code in f and f[code].severity in ("warn", "block"), sorted(f)
    if plant == "saturated_wells":
        assert f[code].evidence["wells"]["signal"] == truth["viability"]["saturated_wells"]
        # the overflowing wells are left out, so the IC50s still hold
        for name, t in truth["viability"]["ic50"].items():
            assert 0.75 < comps[name]["ic50"] / t["ic50"] < 1.33
    if plant == "bad_zprime":
        assert s.store.get("plate/viability/qc/zprime").value < 0.5
    if plant == "edge_effect":
        assert s.store.get("plate/viability/qc/edge_outer_vs_inner_pct").value < -10


def test_high_blank_flagged(tmp_path):
    d, _ = _task(tmp_path, parts=("viability",))
    lay = pd.read_csv(d / "viability_layout.csv")
    vals = pr.read_plate(d / "viability.csv")
    veh = np.mean([vals[w] for w in lay.loc[lay.role == "vehicle", "well"]])
    for w in lay.loc[lay.role == "blank", "well"]:
        vals[w] = veh / 2
    (d / "viability.csv").write_text("\n".join(synth._grid(vals)) + "\n")
    s, _ = _viability(d, tmp_path)
    assert "plate.high_blank" in _codes(s)


# ----------------------------------------------------- replay and methods text
def test_replay_and_methods_text(tmp_path):
    d, _ = _task(tmp_path)
    s = _session(d, tmp_path)
    s.load("viability", "viability_layout.csv", "viability.csv", readout="luminescence")
    s.dose_response("viability", units="uM")
    s.load("bca", "bca_layout.csv", "bca.csv")
    s.protein_quant("bca", dilutions={"L01": 10})
    s.load("luc", "luciferase_layout.csv", reads=LUC_READS, readout="luminescence")
    s.reporter("luc", "firefly", "renilla")
    rec = json.loads(json.dumps(s.recipe()))
    s2 = pr.replay({"assays": {"platereader": rec}}, d, ArtifactStore(tmp_path / "rep"))
    a = {k: v.value for k, v in s.store.items.items() if v.kind in ("number", "text")}
    b = {k: v.value for k, v in s2.store.items.items() if v.kind in ("number", "text")}
    assert a.keys() == b.keys()
    for k in a:
        assert a[k] == b[k] or (isinstance(a[k], float) and math.isnan(a[k]) and math.isnan(b[k])), k
    txt = pr.methods_text(rec)
    for want in ("four-parameter logistic", "uM", "quadratic model was used", "Z'-factor", "renilla",
                 "luminescence", "not extrapolated", "10-fold", "vehicle"):
        assert want in txt, want


# ------------------------------------------------------- scripted agent run
def test_scripted_platereader_run_and_replay(tmp_path):
    task, truth = _task(tmp_path, plant=("incomplete_curve",), seed=1)

    def ack_all(messages):
        res = json.loads(messages[-1]["content"])
        return [("acknowledge", {"key": f["key"], "handling": "reported with a caveat"})
                for f in res["open_findings"]] or [("list_artifacts", {"prefix": "plate/viability/qc"})]

    report = ("Viability was normalized to vehicle and positive control and fitted with a 4PL per compound. "
              "CMP-A IC50 [[plate/viability/CMP-A/ic50]] (confidence interval [[plate/viability/CMP-A/ic50_ci_low]] "
              "to [[plate/viability/CMP-A/ic50_ci_high]]); CMP-C IC50 [[plate/viability/CMP-C/ic50]], outside the "
              "tested doses. Z' was [[plate/viability/qc/zprime]]. The BCA curve was [[plate/bca/curve/model]] "
              "(R squared [[plate/bca/curve/r2]]); L01 [[plate/bca/L01/status]]. TNF_10ng gave "
              "[[plate/luc/TNF_10ng/fold]]-fold over vehicle.")
    steps = [
        [("read_file", {"name": "task.md"})],
        [("plate_load", {"plate_file": "viability.csv", "layout_file": "viability_layout.csv", "name": "viability",
                         "readout": "luminescence"}),
         ("plate_load", {"plate_file": "bca.csv", "layout_file": "bca_layout.csv", "name": "bca"}),
         ("plate_load", {"reads": LUC_READS, "layout_file": "luciferase_layout.csv", "name": "luc",
                         "readout": "luminescence"})],
        [("plate_qc", {"plate": "viability"}),
         ("plate_dose_response", {"plate": "viability"}),
         ("plate_protein_quant", {"plate": "bca"}),
         ("plate_reporter", {"plate": "luc", "read": "firefly", "normalizer": "renilla"})],
        [("plate_write_table", {"filename": "ic50.csv", "what": "ic50",
                                "columns": ["compound", "ic50", "ci_low", "ci_high", "hill", "status"]}),
         ("plate_write_table", {"filename": "protein.csv", "what": "protein", "columns": ["sample", "conc", "status"]}),
         ("plate_write_table", {"filename": "reporter.csv", "what": "reporter",
                                "columns": ["condition", {"fold": "fold_change"}]})],
        [("verify", {})],
        ack_all,
        [("finish", {"report": report})],
    ]
    out = tmp_path / "run"
    meta = agent.analyze(task, out, AgentConfig(max_turns=12), client=ScriptedClient(steps))
    assert meta["finished"], meta
    ic = pd.read_csv(out / "ic50.csv").set_index("compound")
    assert list(ic.columns) == ["ic50", "ci_low", "ci_high", "hill", "status"]
    assert ic.loc["CMP-C", "status"] == "> max dose" and pd.isna(ic.loc["CMP-C", "ic50"])
    t = truth["viability"]["ic50"]
    for c in ("CMP-A", "CMP-B"):
        assert 0.75 < ic.loc[c, "ic50"] / t[c]["ic50"] < 1.33
    prot = pd.read_csv(out / "protein.csv").merge(pd.DataFrame(truth["protein"]), on="sample")
    assert (prot.status == prot.expected_status).all()
    ok = prot[prot.status == "ok"]
    assert ((ok.conc - ok.true_conc).abs() / ok.true_conc).max() < 0.08
    rep_tab = pd.read_csv(out / "reporter.csv").set_index("condition")
    assert abs(rep_tab.loc["TNF_10ng", "fold"] - 8.0) < 1.2
    rep = (out / "report.md").read_text()
    assert "> 10 uM" in rep and "[[" not in rep and "plate.incomplete_curve" in rep and "quadratic" in rep
    # the recorded steps replay without the model to the same numbers
    recipe = json.loads((out / "recipe.json").read_text())
    assert [o["op"] for o in recipe["assays"]["platereader"]["ops"]][:3] == ["load", "load", "load"]
    pr.replay(out / "recipe.json", task, ArtifactStore(tmp_path / "rep"))
    a = {x["id"]: x["value"] for x in json.loads((out / "artifacts.json").read_text())
         if x["kind"] in ("number", "text") and x["id"].startswith("plate/")}
    b = {x["id"]: x["value"] for x in json.loads((tmp_path / "rep" / "artifacts.json").read_text())
         if x["kind"] in ("number", "text")}
    assert a == b
    assert "plate_dose_response" in {s["function"]["name"] for s in T.schemas()}
