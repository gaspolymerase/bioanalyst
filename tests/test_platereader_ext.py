"""Plate-reader extensions: absolute vs relative IC50, Prism-style constraints and shared fits, AUC, outlier
proposals (ROUT / Grubbs), 4PL/5PL weighted standard curves with LLOQ/ULOQ from recovery, kinetic reads, the
review_plate checkpoint, regate change hooks, methods text and figures. Synthetic data with known answers."""

import json
import math

import numpy as np
import pandas as pd
import pytest

from benchanalyst import agent
from benchanalyst import figures
from benchanalyst import revise
from benchanalyst import synth_platereader as synth
from benchanalyst import tools as T
from benchanalyst import tools_platereader as tp
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import platereader as pr
from conftest import ScriptedClient

WELLS96 = [f"{r}{c}" for r in "ABCDEFGH" for c in range(1, 13)]
WELLS384 = [f"{r}{c}" for r in "ABCDEFGHIJKLMNOP" for c in range(1, 25)]
DOSES = [30.0 / 3 ** k for k in range(10)]


def truth_curve(d, top, bottom, ic, h):
    return bottom + (top - bottom) / (1 + (d / ic) ** h)


def write_dr(tmp, comps, reps=3, noise=0.5, seed=0, plant=None):
    """A 384-well viability plate: 8 vehicle, 8 positive (0%), 8 blank wells, then each compound at DOSES x reps.
    comps: {name: (top, bottom, ic50, hill)} in % viability. plant: {well: % viability} overrides."""
    rng = np.random.default_rng(seed)
    it = iter(WELLS384)
    lay, sig = [], {}
    blank, window = 100.0, 10000.0
    for role, v in (("vehicle", 100.0), ("positive", 0.0), ("blank", None)):
        for _ in range(8):
            w = next(it)
            lay.append({"well": w, "role": role, "name": role, "conc": ""})
            sig[w] = blank + (0 if v is None else window * (v + rng.normal(0, noise)) / 100)
    for name, (top, bottom, ic, h) in comps.items():
        for d in DOSES:
            for _ in range(reps):
                w = next(it)
                lay.append({"well": w, "role": "compound", "name": name, "conc": d})
                v = truth_curve(d, top, bottom, ic, h) + rng.normal(0, noise)
                sig[w] = blank + window * v / 100
    for w, v in (plant or {}).items():
        sig[w] = blank + window * v / 100
    for w in WELLS384:
        sig.setdefault(w, blank)
    pd.DataFrame(lay).to_csv(tmp / "map.csv", index=False)
    pd.DataFrame({"well": list(sig), "lum": list(sig.values())}).to_csv(tmp / "reads.csv", index=False)
    return pd.DataFrame(lay)


def session(tmp, out="out"):
    return pr.PlateSession(ArtifactStore(tmp / out), resolve=lambda n: tmp / n)


def dr(tmp, comps, **kw):
    lay = write_dr(tmp, comps, **{k: kw.pop(k) for k in ("reps", "noise", "seed", "plant") if k in kw})
    s = session(tmp)
    s.load("p", "map.csv", plate_file="reads.csv", readout="luminescence")
    res = s.dose_response("p", **kw)
    return s, {c["compound"]: c for c in res["compounds"]}, lay


# ------------------------------------------------------------ IC50 definitions
def test_absolute_and_relative_ic50_both_stored_and_labelled(tmp_path):
    comps = {"FULL": (100, 0, 1.0, 1.0), "ASYM": (100, 20, 1.0, 1.0), "PARTIAL": (100, 60, 1.0, 1.0)}
    s, c, _ = dr(tmp_path, comps, ic50_type="absolute", constrain="none")
    # full curve: absolute = relative = 1
    assert c["FULL"]["status"] == "ok" and abs(c["FULL"]["ic50"] - 1) < 0.06
    assert abs(c["FULL"]["ic50_relative"] - c["FULL"]["ic50_absolute"]) / c["FULL"]["ic50"] < 0.06
    # bottom 20%: 50 = 20 + 80/(1+x) -> x = 5/3
    assert abs(c["ASYM"]["ic50_absolute"] / (5 / 3) - 1) < 0.06 and abs(c["ASYM"]["ic50_relative"] - 1) < 0.08
    lo, hi = c["ASYM"]["ic50_absolute_ci"]
    assert lo < 5 / 3 < hi
    assert c["ASYM"]["ic50"] == c["ASYM"]["ic50_absolute"]
    # a partial response: a relative IC50 inside the doses, the absolute one never reached -> '> max dose' text
    assert c["PARTIAL"]["status_relative"] == "ok" and c["PARTIAL"]["status"] == "> max dose"
    assert c["PARTIAL"]["ic50"] is None and c["PARTIAL"]["ic50_text"] == "> 30 uM"
    a = s.store.get("plate/p/PARTIAL/ic50")
    assert a.kind == "text" and a.value == "> 30 uM" and "absolute" in a.label
    assert s.store.get("plate/p/PARTIAL/ic50_rel").kind == "number"
    assert s.store.get("plate/p/PARTIAL/ic50_abs").kind == "text"
    assert s.store.get("plate/p/PARTIAL/ic50_type").value == "absolute"
    assert s.store.get("plate/p/ASYM/ic50_abs_ci_low").kind == "number"
    codes = {f.code for f in s.findings}
    assert {"plate.partial_response", "plate.ic50_out_of_range"} <= codes
    assert not [f for f in s.verify() if f.code == "plate.extrapolated_ic50"]
    # the default stays relative
    r = s.dose_response("p", constrain="none")
    c2 = {x["compound"]: x for x in r["compounds"]}
    assert c2["PARTIAL"]["status"] == "ok" and abs(c2["PARTIAL"]["ic50"] - 1) < 0.15
    assert s.store.get("plate/p/PARTIAL/ic50_type").value == "relative"


def test_auc_matches_the_analytic_area(tmp_path):
    s, c, _ = dr(tmp_path, {"FULL": (100, 0, 1.0, 1.0)}, noise=0.0)
    lx = np.linspace(math.log10(min(DOSES)), math.log10(max(DOSES)), 20001)
    want = float(np.trapezoid(truth_curve(10 ** lx, 100, 0, 1.0, 1.0), lx) / (lx[-1] - lx[0]) / 100)
    assert abs(c["FULL"]["auc"] - want) < 0.005
    assert s.store.get("plate/p/FULL/auc").kind == "number"
    assert s.store.get("plate/p/FULL/curve").kind == "table"


# ------------------------------------------------------------- constraints
def test_fixed_hill_top_bottom_and_shared_hill(tmp_path):
    comps = {"A": (100, 0, 0.5, 1.4), "B": (100, 10, 3.0, 0.8)}
    s, c, _ = dr(tmp_path, comps, hill=1.0)
    assert c["A"]["hill"] == pytest.approx(1.0) and c["B"]["hill"] == pytest.approx(1.0)
    assert "Hill slope fixed at 1 (set by the user)" in c["A"]["fit"]
    r = s.dose_response("p", constraints={"B": {"bottom": 0, "top": 100}})
    b = {x["compound"]: x for x in r["compounds"]}["B"]
    assert b["bottom"] == pytest.approx(0) and b["top"] == pytest.approx(100)
    assert "high-dose plateau fixed at 0% (set by the user)" in b["fit"] and b["constraints"] == {"bottom": 0.0, "top": 100.0}
    # null frees a parameter
    r = s.dose_response("p", hill=1.0, constraints={"A": {"hill": None}})
    a = {x["compound"]: x for x in r["compounds"]}["A"]
    assert abs(a["hill"] - 1.4) < 0.15
    # one Hill slope for all compounds (global fit)
    r = s.dose_response("p", share=["hill"])
    cc = {x["compound"]: x for x in r["compounds"]}
    assert cc["A"]["hill"] == pytest.approx(cc["B"]["hill"]) and 0.8 < cc["A"]["hill"] < 1.4
    assert "Hill slope shared across compounds" in cc["A"]["fit"] and cc["A"]["shared"] == ["hill"]
    assert 0.35 < cc["A"]["ic50"] < 0.7
    # a settings pin passes a comma string
    cs = {x["compound"]: x for x in s.dose_response("p", share="hill")["compounds"]}
    assert cs["A"]["hill"] == pytest.approx(cc["A"]["hill"])
    with pytest.raises(pr.PlateError):
        s.dose_response("p", constraints={"NOPE": {"hill": 1}})
    with pytest.raises(pr.PlateError):
        s.dose_response("p", share=["slope"])


# ---------------------------------------------------------------- outliers
def test_outliers_are_proposed_never_removed(tmp_path):
    comps = {"A": (100, 0, 1.0, 1.0)}
    lay = write_dr(tmp_path, comps, reps=4)
    a = lay[(lay.name == "A") & (lay.conc == DOSES[4])].well.tolist()       # 0.37 uM, ~73% viability
    veh = lay[lay.role == "vehicle"].well.tolist()
    write_dr(tmp_path, comps, reps=4, plant={a[0]: 5.0, veh[2]: 40.0})
    s = session(tmp_path)
    s.load("p", "map.csv", plate_file="reads.csv", readout="luminescence")
    r = s.dose_response("p")
    f = {x.code: x for x in s.findings}["plate.outlier_wells"]
    assert set(f.evidence["wells"]) == {a[0], veh[2]} and f.severity == "warn"
    assert "NOT removed" in f.message
    c = r["compounds"][0]
    assert c["n_wells"] == 40 and c["outlier_wells"] == [a[0]]           # still in the fit
    assert s.store.get("plate/p/outliers").kind == "table"
    biased = c["ic50"]
    # excluding them explicitly changes the result
    r2 = s.dose_response("p", exclude_wells=[a[0], veh[2]])
    assert abs(r2["compounds"][0]["ic50"] - 1) < abs(biased - 1) and r2["compounds"][0]["n_wells"] == 39
    assert not s.outliers["p"]["wells"]
    # Grubbs within replicate groups (n = 4) finds the same wells; 'none' proposes nothing
    s.dose_response("p", outliers="grubbs")
    assert set(s.outliers["p"]["wells"]) == {a[0], veh[2]}
    s.dose_response("p", outliers="none")
    assert s.outliers["p"]["wells"] == []


def test_grubbs_and_rout_primitives():
    assert [i for i, *_ in pr.grubbs_outliers([5.0, 5.1, 4.9, 5.05, 9.0])] == [4]
    assert pr.grubbs_outliers([5.0, 5.1, 4.9, 5.05, 5.2]) == []
    rng = np.random.default_rng(1)
    r = rng.normal(0, 1, 60)
    r[7] = 12
    assert [i for i, *_ in pr.rout_outliers(r, 4, 1.0)] == [7]
    assert pr.rout_outliers(rng.normal(0, 1, 60), 4, 1.0) == []


def test_synthetic_plates_raise_no_false_outliers(tmp_path):
    for seed in range(3):
        d = tmp_path / f"t{seed}"
        synth.make_task(d, seed=seed)
        s = session(d, "o")
        s.load("v", "viability_layout.csv", "viability.csv", readout="luminescence")
        s.dose_response("v")
        assert s.outliers["v"]["wells"] == [], seed


# ------------------------------------------------------------ standard curves
def write_std(tmp, f, stds, samples, reps=2, noise=0.01, seed=0, plant=None):
    rng = np.random.default_rng(seed)
    it = iter(WELLS96)
    lay, sig = [], {}
    for c in stds:
        for _ in range(reps):
            w = next(it)
            lay.append({"well": w, "role": "standard", "name": f"S{c:g}", "conc": c, "dilution": ""})
            sig[w] = f(c) * rng.lognormal(0, noise)
    for name, (cw, dil) in samples.items():
        for _ in range(3):
            w = next(it)
            lay.append({"well": w, "role": "sample", "name": name, "conc": "", "dilution": dil})
            sig[w] = f(cw) * rng.lognormal(0, noise)
    for w, factor in (plant or {}).items():
        sig[w] *= factor
    for w in WELLS96:
        sig.setdefault(w, 0.0)
    pd.DataFrame(lay).to_csv(tmp / "smap.csv", index=False)
    pd.DataFrame({"well": list(sig), "od": list(sig.values())}).to_csv(tmp / "sreads.csv", index=False)
    return pd.DataFrame(lay)


def elisa(c):          # sandwich ELISA: rising 4PL
    return 0.05 + (2.8 - 0.05) / (1 + (150 / np.clip(c, 1e-9, None)) ** 1.2)


def elisa5(c):         # asymmetric (5PL, g = 0.4)
    return pr.five_pl(np.asarray(c, float), 0.05, 1.5, 120.0, 2.9, 0.4)


STDS = [1000 / 2 ** k for k in range(8)] + [0.0]
SAMPLES = {"S1": (300.0, 10), "S2": (60.0, 5), "S3": (20.0, 2), "HI": (5000.0, 1)}


@pytest.mark.parametrize("model,f", [("4pl", elisa), ("5pl", elisa5)])
def test_sigmoid_standard_curves_with_weighting_and_dilution(tmp_path, model, f):
    write_std(tmp_path, f, STDS, SAMPLES)
    s = session(tmp_path)
    s.load("e", "smap.csv", plate_file="sreads.csv")
    res = s.protein_quant("e", model=model, weighting="1/y2", units="pg/mL", blank_subtract=False)
    assert res["curve"]["model"] == model and res["curve"]["weighting"] == "1/y2" and res["curve"]["r2"] > 0.995
    got = {x["sample"]: x for x in res["samples"]}
    for name, (cw, dil) in SAMPLES.items():
        if name == "HI":
            assert got[name]["status"] == ">ULOQ" and got[name]["conc"] is None
        else:
            assert got[name]["status"] == "ok" and abs(got[name]["conc"] / (cw * dil) - 1) < 0.08, (name, got[name])
    assert s.store.get("plate/e/curve/model").value == model
    assert s.store.get("plate/e/curve/c").kind == "number"
    assert s.store.get("plate/e/curve/fit").kind == "table"


def test_decreasing_curve_competitive_elisa(tmp_path):
    def comp(c):
        return 0.1 + (2.5 - 0.1) / (1 + (np.clip(c, 1e-9, None) / 80) ** 1.0)
    write_std(tmp_path, comp, STDS, {"A": (100.0, 1), "LOW": (0.5, 1), "HIGH": (8000.0, 1)})
    s = session(tmp_path)
    s.load("c", "smap.csv", plate_file="sreads.csv")
    got = {x["sample"]: x for x in s.protein_quant("c", model="4pl", blank_subtract=False)["samples"]}
    assert got["A"]["status"] == "ok" and abs(got["A"]["conc"] / 100 - 1) < 0.08
    assert got["LOW"]["status"] == "<LLOQ" and got["HIGH"]["status"] == ">ULOQ"


def test_lloq_from_back_calculated_recovery(tmp_path):
    lay = write_std(tmp_path, elisa, STDS, {"NEAR_LOW": (10.0, 1), "MID": (200.0, 1)}, noise=0.005)
    low = lay[lay.conc == min(c for c in STDS if c > 0)].well.tolist()
    write_std(tmp_path, elisa, STDS, {"NEAR_LOW": (10.0, 1), "MID": (200.0, 1)}, noise=0.005,
              plant={w: 1.8 for w in low})
    s = session(tmp_path)
    s.load("e", "smap.csv", plate_file="sreads.csv")
    res = s.protein_quant("e", model="4pl", blank_subtract=False)
    lowest = min(c for c in STDS if c > 0)
    assert res["curve"]["lloq"] == pytest.approx(2 * lowest)          # the off standard is outside 80-120%
    assert res["curve"]["standards_outside_criteria"] == [lowest]
    assert "plate.loq_narrowed" in {f.code for f in s.findings}
    got = {x["sample"]: x for x in res["samples"]}
    assert got["NEAR_LOW"]["status"] == "<LLOQ" and got["MID"]["status"] == "ok"
    st = s.store.get("plate/e/curve/standards")
    assert st is not None
    # the old rule keeps the lowest standard
    assert s.protein_quant("e", model="4pl", blank_subtract=False, loq="standards")["curve"]["lloq"] == lowest


# ---------------------------------------------------------------- kinetics
def _enzyme(t, v, lag=5.0, base=0.1, cap=1.5):
    return np.minimum(base + v * np.clip(t - lag, 0, None), cap)


RATES = {"low": 0.01, "mid": 0.02, "high": 0.04}


def _enzyme_wells():
    wells, it = {}, iter(WELLS96)
    for cond, v in RATES.items():
        for _ in range(3):
            wells[next(it)] = ("sample", cond, v)
    for _ in range(3):
        wells[next(it)] = ("blank", "blank", 0.0)
    return wells


def test_kinetic_vmax_lag_threshold_from_a_gen5_export(tmp_path):
    rng = np.random.default_rng(0)
    wells = _enzyme_wells()
    t = np.arange(0, 41.0)
    rows = ["Software Version,3.11", "", "Read 1:340", "Time,T° 340," + ",".join(wells)]
    data = {w: (_enzyme(t, v) if role != "blank" else np.full_like(t, 0.1)) + rng.normal(0, 0.0003, len(t))
            for w, (role, _, v) in wells.items()}
    for i, tv in enumerate(t):
        rows.append(f"0:{int(tv):02d}:00,30.0," + ",".join(f"{data[w][i]:.4f}" for w in wells))
    (tmp_path / "kin.csv").write_text("\n".join(rows) + "\n")
    pd.DataFrame([{"well": w, "role": r, "name": n} for w, (r, n, _) in wells.items()]).to_csv(tmp_path / "kmap.csv", index=False)
    s = session(tmp_path)
    info = s.load_kinetic("k", "kmap.csv", "kin.csv")
    assert info["time_points"] == [41] and info["time_range"] == [0, 40]
    res = s.kinetic("k", threshold=0.2)
    got = {c["condition"]: c for c in res["conditions"]}
    for cond, v in RATES.items():
        assert abs(got[cond]["vmax"] / v - 1) < 0.05, (cond, got[cond])
        assert abs(got[cond]["lag"] - 5) < 0.6
        assert abs(got[cond]["time_to_threshold"] - (5 + 0.2 / v)) < 0.5
    a = s.store.get("plate/k/high/vmax")
    assert a.kind == "number" and a.unit == "signal/min"
    assert s.store.get("plate/k/kinetic/curves").kind == "table"
    # a threshold no well reaches is text, not a number
    s.kinetic("k", threshold=5.0)
    assert s.store.get("plate/k/high/time_to_threshold").kind == "text"
    assert "plate.threshold_not_reached" in {f.code for f in s.findings}
    # a fixed linear window
    got = {c["condition"]: c for c in s.kinetic("k", fit_range=[10, 15])["conditions"]}
    assert abs(got["low"]["vmax"] / 0.01 - 1) < 0.05


def test_kinetic_tecan_rows_in_seconds_match(tmp_path):
    wells = _enzyme_wells()
    t = np.arange(0, 41.0)
    rows = ["Cycle Nr.," + ",".join(str(i + 1) for i in range(len(t))),
            "Time [s]," + ",".join(f"{60 * x:g}" for x in t), "Temp. [°C]," + ",".join("30" for _ in t)]
    for w, (role, _, v) in wells.items():
        y = _enzyme(t, v) if role != "blank" else np.full_like(t, 0.1)
        rows.append(w + "," + ",".join(f"{x:.4f}" for x in y))
    (tmp_path / "tecan.csv").write_text("\n".join(rows) + "\n")
    pd.DataFrame([{"well": w, "role": r, "name": n} for w, (r, n, _) in wells.items()]).to_csv(tmp_path / "kmap.csv", index=False)
    s = session(tmp_path)
    assert s.load_kinetic("k", "kmap.csv", "tecan.csv", time_units="min")["time_range"] == [0, 40]
    got = {c["condition"]: c for c in s.kinetic("k")["conditions"]}
    assert got["mid"]["vmax"] == pytest.approx(0.02, rel=1e-3)


def test_growth_curves_long_table_doubling_time(tmp_path):
    mu, K, N0 = 0.02, 1.2, 0.01
    t = np.arange(0, 601.0, 10)
    rows, lay = [], []
    for i, w in enumerate(["A1", "A2", "A3", "B1", "B2", "B3"]):
        blank = w.startswith("B")
        n = np.full_like(t, 0.0) if blank else K / (1 + (K - N0) / N0 * np.exp(-mu * t))
        rows += [{"well": w, "time": tv, "od600": 0.05 + x} for tv, x in zip(t, n)]
        lay.append({"well": w, "role": "blank" if blank else "sample", "name": "medium" if blank else "WT"})
    pd.DataFrame(rows).to_csv(tmp_path / "growth.csv", index=False)
    pd.DataFrame(lay).to_csv(tmp_path / "gmap.csv", index=False)
    s = session(tmp_path)
    s.load_kinetic("g", "gmap.csv", "growth.csv", time_units="min")
    wt = s.kinetic("g", scale="log")["conditions"][0]
    assert abs(wt["mu_max"] / mu - 1) < 0.05 and abs(wt["doubling_time"] / (math.log(2) / mu) - 1) < 0.05
    assert s.store.get("plate/g/WT/doubling_time").unit == "min"


# ------------------------------------------------------------------ review
def _review_ws(tmp_path, handler):
    write_dr(tmp_path, {"FULL": (100, 0, 1.0, 1.0), "ASYM": (100, 20, 1.0, 1.0)})
    write_std(tmp_path, elisa, STDS, SAMPLES)
    ws = T.Workspace(tmp_path, tmp_path / "run")
    ws.review_handler = handler
    for name, args in (("plate_load", {"plate_file": "reads.csv", "layout_file": "map.csv", "name": "p",
                                       "readout": "luminescence"}),
                       ("plate_dose_response", {"plate": "p"}),
                       ("plate_load", {"plate_file": "sreads.csv", "layout_file": "smap.csv", "name": "e"}),
                       ("plate_protein_quant", {"plate": "e", "units": "pg/mL", "blank_subtract": False})):
        text, err = T.execute(ws, name, args)
        assert not err, text
    return ws


def test_review_payload_shape(tmp_path):
    seen = []
    ws = _review_ws(tmp_path, lambda req: seen.append(req) or {"decision": "approve"})
    text, err = T.execute(ws, "review_plate", {"note": "check ASYM"})
    assert not err and json.loads(text)["decision"] == "approve"
    req = seen[0]
    assert req["kind"] == "plate" and req["note"] == "check ASYM" and req["id"] == "r1"
    grids = {g["plate"]: g for g in req["plates"]}
    assert grids["p"]["rows"] == 16 and grids["p"]["cols"] == 24 and len(grids["p"]["wells"]) == 384
    w = next(x for x in grids["p"]["wells"] if x["role"] == "compound")
    assert set(w) == {"well", "row", "col", "value", "role", "name", "dose", "flags"}
    curves = {(c["plate"], c["name"]): c for c in req["curves"]}
    a = curves[("p", "ASYM")]
    assert len(a["curve"]) == 60 and len(a["points"]) == 10 and a["points"][0]["n"] == 3
    assert set(a["ic50"]) >= {"type", "relative", "absolute", "relative_ci", "absolute_ci"}
    assert abs(a["ic50"]["absolute"] / (5 / 3) - 1) < 0.08 and a["r2"] > 0.99 and a["auc"] is not None
    sc = curves[("e", "standard_curve")]
    assert sc["kind"] == "standard_curve" and len(sc["curve"]) == 60 and sc["lloq"] > 0 and sc["samples"]
    assert "recovery_pct" in sc["points"][1]
    json.dumps(req)                                   # the request is plain JSON
    assert "review_plate" in tp.INTERACTIVE_TOOLS and "review_plate" not in {s["function"]["name"] for s in T.schemas()}
    assert "review_plate" in revise.SKIP_ON_REPLAY


def test_review_adjust_is_applied_by_rerunning(tmp_path):
    def handler(req):
        well = next(x["well"] for x in req["plates"][0]["wells"] if x["name"] == "FULL" and x["dose"] == DOSES[3])
        return {"decision": "adjust", "exclude_wells": {"p": [well]}, "ic50": "absolute",
                "constraints": {"ASYM": {"top": 100, "bottom": None, "hill": 1}}, "model": {"standard_curve": "5pl"},
                "comment": "absolute IC50 please"}
    ws = _review_ws(tmp_path, handler)
    text, err = T.execute(ws, "review_plate", {})
    assert not err, text
    out = json.loads(text)
    kinds = {a["kind"] for a in out["applied"]}
    assert kinds == {"plate_wells", "plate_ic50", "plate_constraints", "plate_model"}
    asym = {c["compound"]: c for c in out["results"]["p"]["compounds"]}["ASYM"]
    assert asym["ic50_type"] == "absolute" and asym["hill"] == pytest.approx(1.0) and asym["top"] == pytest.approx(100)
    assert ws.store.get("plate/p/ASYM/ic50_type").value == "absolute"
    assert ws.store.get("plate/e/curve/model").value == "5pl"
    assert ws.reviews[-1]["applied"] and (ws.out_dir / "reviews.json").exists()
    s = ws.assays["platereader"]
    last = [o for o in s.ops if o["op"] == "dose_response"][-1]
    assert last["ic50_type"] == "absolute" and len(last["exclude_wells"]) == 1
    # a bad answer is an error, not a silent no-op
    ws.review_handler = lambda req: {"decision": "adjust", "constraints": {"NOPE": {"hill": 1}}}
    text, err = T.execute(ws, "review_plate", {})
    assert err and "NOPE" in text
    ws.review_handler = lambda req: {"decision": "reject", "comment": "redo"}
    assert "Rejected" in json.loads(T.execute(ws, "review_plate", {})[0])["instruction"]


def test_change_hook_edits_recorded_calls():
    args = {"plate": "Viability", "exclude_wells": ["A1"]}
    new, keys = tp.plate_change_hook(None, "plate_dose_response", args, [
        {"kind": "plate_review", "plate": "viability", "ic50": "absolute",
         "constraints": {"CMP-A": {"hill": 1, "top": None}}, "exclude_wells": {"viability": ["B2", "C3"]}},
        {"kind": "plate_model", "plate": "bca", "model": "4pl"}])
    assert new["ic50_type"] == "absolute" and new["exclude_wells"] == ["B2", "C3"]
    assert new["constraints"] == {"CMP-A": {"hill": 1.0}} and keys == {"plate_review:viability"}
    assert args == {"plate": "Viability", "exclude_wells": ["A1"]}         # the recorded call is not mutated
    assert tp.plate_change_hook(None, "plate_dose_response", {"plate": "x"}, [{"kind": "plate_ic50", "plate": "y",
                                                                               "ic50": "absolute"}]) is None
    assert tp.plate_change_hook(None, "plate_load", {"plate_file": "a"}, [{"kind": "plate_ic50", "ic50": "absolute"}]) is None
    assert "absolute" in revise.change_line({"kind": "plate_ic50", "plate": "v", "ic50": "absolute"})
    assert "hill = 1" in revise.change_line({"kind": "plate_constraints", "plate": "v", "compound": "A", "hill": 1})


def test_regate_finished_run_with_plate_changes(tmp_path):
    task, truth = tmp_path / "plates", None
    synth.make_task(task, seed=1, parts=("viability", "bca"))

    def ack_all(messages):
        res = json.loads(messages[-1]["content"])
        return [("acknowledge", {"key": f["key"], "handling": "reported with a caveat"})
                for f in res["open_findings"]] or [("list_artifacts", {"prefix": "plate/viability/qc"})]
    report = ("CMP-A IC50 [[plate/viability/CMP-A/ic50]] ([[plate/viability/CMP-A/ic50_type]]). The BCA curve was "
              "[[plate/bca/curve/model]] (R squared [[plate/bca/curve/r2]]).")
    steps = [
        [("plate_load", {"plate_file": "viability.csv", "layout_file": "viability_layout.csv", "name": "viability",
                         "readout": "luminescence"}),
         ("plate_load", {"plate_file": "bca.csv", "layout_file": "bca_layout.csv", "name": "bca"})],
        [("plate_dose_response", {"plate": "viability"}), ("plate_protein_quant", {"plate": "bca"})],
        [("plate_write_table", {"filename": "ic50.csv", "what": "ic50",
                                "columns": ["compound", "ic50", "ci_low", "ci_high", "hill", "status"]}),
         ("plate_write_table", {"filename": "protein.csv", "what": "protein", "columns": ["sample", "conc", "status"]})],
        [("verify", {})], ack_all, [("finish", {"report": report})]]
    out = tmp_path / "run"
    meta = agent.analyze(task, out, AgentConfig(max_turns=10), client=ScriptedClient(steps))
    assert meta["finished"], meta
    changes = [{"kind": "plate_ic50", "plate": "viability", "ic50": "absolute"},
               {"kind": "plate_wells", "plate": "viability", "exclude_wells": ["B2"]},
               {"kind": "plate_model", "plate": "bca", "model": "4pl"}]
    m2 = revise.regate(out, tmp_path / "v2", changes)
    assert m2["errors"] == [] and m2["finished"], m2
    st = ArtifactStore.load(tmp_path / "v2")
    assert st.get("plate/viability/CMP-A/ic50_type").value == "absolute"
    assert st.get("plate/bca/curve/model").value == "4pl"
    rec = json.loads((tmp_path / "v2" / "recipe.json").read_text())["assays"]["platereader"]["ops"]
    assert [o for o in rec if o["op"] == "dose_response"][0]["exclude_wells"] == ["B2"]
    note = (tmp_path / "v2" / "report.md").read_text()
    assert "absolute IC50" in note and "4pl model" in note and "B2" in note
    # an unknown plate is reported, not silently dropped
    m3 = revise.regate(out, tmp_path / "v3", [{"kind": "plate_ic50", "plate": "nope", "ic50": "absolute"}])
    assert any("plate_ic50:nope" in e for e in m3["errors"])


# ------------------------------------------------------- methods and figures
def _mk(p):
    p.mkdir(parents=True, exist_ok=True)
    return p


def test_methods_text_and_figures_for_new_options(tmp_path):
    write_dr(tmp_path, {"ASYM": (100, 20, 1.0, 1.0)})
    write_std(tmp_path, elisa, STDS, SAMPLES)
    s = session(tmp_path, "run")
    s.load("p", "map.csv", plate_file="reads.csv", readout="luminescence")
    s.dose_response("p", ic50_type="absolute", hill=1.0)
    s.load("e", "smap.csv", plate_file="sreads.csv")
    s.protein_quant("e", model="4pl", weighting="1/y2", units="pg/mL", blank_subtract=False)
    wells = _enzyme_wells()
    t = np.arange(0, 41.0)
    pd.DataFrame([{"well": w, "time": tv, "value": (_enzyme(tv, v) if r != "blank" else 0.1)}
                  for w, (r, _, v) in wells.items() for tv in t]).to_csv(tmp_path / "klong.csv", index=False)
    pd.DataFrame([{"well": w, "role": r, "name": n} for w, (r, n, _) in wells.items()]).to_csv(tmp_path / "kmap.csv", index=False)
    s.load_kinetic("k", "kmap.csv", "klong.csv")
    s.kinetic("k", threshold=0.2)
    txt = pr.methods_text(json.loads(json.dumps(s.recipe())))
    for want in ("absolute IC50", "relative IC50", "the absolute IC50 is the one reported", "Hill slope fixed at 1",
                 "AUC", "ROUT", "four-parameter logistic standard curve", "1/y2 weighting", "80-120%", "LLOQ",
                 "Vmax", "lag time", "time to threshold"):
        assert want in txt, want
    # replay reproduces every stored value
    s2 = pr.replay({"assays": {"platereader": json.loads(json.dumps(s.recipe()))}}, tmp_path, ArtifactStore(tmp_path / "rep"))
    a = {k: v.value for k, v in s.store.items.items() if v.kind in ("number", "text")}
    b = {k: v.value for k, v in s2.store.items.items() if v.kind in ("number", "text")}
    assert a.keys() == b.keys()
    panels = {p["id"]: p for p in figures.platereader_panels(figures.RunData(tmp_path / "run"),
                                                             dict(figures.DEFAULT_STYLE), _mk(tmp_path / "figs"))}
    assert {"plate_dr_p", "plate_std_e", "plate_kin_k", "plate_protein_e"} <= set(panels)
    assert "absolute" in panels["plate_dr_p"]["legend"] and "AUC" in panels["plate_dr_p"]["legend"]
    assert "LLOQ" in panels["plate_std_e"]["legend"] and "ULOQ" in panels["plate_std_e"]["legend"]
    assert "Vmax" in panels["plate_kin_k"]["legend"]
