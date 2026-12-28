"""Fixes from the recent-paper evaluation (group invivo-flow): mixed-model convergence, survival inputs (time aliases,
units, patients, control arms), in vivo synergy (Bliss / HSA), and flow gates (control-tube cut-off, density gate,
auto gates that skip tubes without a valley, fixed-flow on a transformed scale)."""

import json  # noqa: F401
import warnings

import numpy as np
import pandas as pd
import pytest

from benchanalyst import stats
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays.survival import SurvivalSession, control_of, map_columns, time_unit_of


# ------------------------------------------------------------------ 1. mixed-model convergence
def _slope_data(seed=0, groups=("Ctrl", "A", "B", "A_B"), rates=(0.08, 0.05, 0.05, 0.02), n=6, sd_slope=0.01,
                sd_noise=0.05, days=range(0, 29, 3)):
    """log volume = log 100 + rate_animal * day + noise; animals' rates vary (sd_slope) around the group's."""
    rng = np.random.default_rng(seed)
    rows = []
    for g, r in zip(groups, rates):
        for i in range(n):
            ra = r + rng.normal(0, sd_slope)
            b = rng.normal(0, 0.1)
            for d in days:
                rows.append({"animal": f"{g}-{i}", "group": g, "day": d,
                             "volume": float(np.exp(np.log(100) + b + ra * d + rng.normal(0, sd_noise)))})
    return pd.DataFrame(rows)


def _lmm_df(d, control="Ctrl"):
    levels = [control] + sorted(set(d["group"]) - {control})
    return pd.DataFrame({"logv": np.log(d["volume"]), "day": d["day"].astype(float),
                         "group": pd.Categorical(d["group"], categories=levels), "animal": d["animal"]})


@pytest.fixture
def retry_warnings(monkeypatch):
    """Make every MixedLM fit warn as statsmodels does when its first optimiser fails and the L-BFGS retry converges;
    set .converged on the result to what the test asks for."""
    from statsmodels.regression.mixed_linear_model import MixedLM
    from statsmodels.tools.sm_exceptions import ConvergenceWarning
    orig = MixedLM.fit
    state = {"converged": True}

    def fit(self, *a, **kw):
        warnings.warn("Maximum Likelihood optimization failed to converge. Check mle_retvals", ConvergenceWarning)
        warnings.warn("Retrying MixedLM optimization with lbfgs", ConvergenceWarning)
        res = orig(self, *a, **kw)
        res.converged = state["converged"]
        return res
    monkeypatch.setattr(MixedLM, "fit", fit)
    return state


def test_mixed_model_retry_that_converges_is_a_note(retry_warnings):
    d = _slope_data()
    r = stats.mixed_model(_lmm_df(d), "logv ~ group * day", "animal", "~day")
    assert r["converged"] is True
    assert r["random"] == "intercept + day" and r["re_formula"] == "~day"
    assert r["warnings"] == []
    assert any("retried" in n for n in r["notes"])
    names = r["cov_fe"]["names"]
    assert "group[T.A_B]:day" in names and np.asarray(r["cov_fe"]["matrix"]).shape == (len(names), len(names))


def test_mixed_model_not_converged_flag_is_a_failure(retry_warnings):
    retry_warnings["converged"] = False
    r = stats.mixed_model(_lmm_df(_slope_data()), "logv ~ group * day", "animal", "~day")
    assert r["converged"] is False
    assert any("converge" in w.lower() for w in r["warnings"])


def _session(d, tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    p = tmp_path / "tumours.csv"
    d.to_csv(p, index=False)
    s = SurvivalSession(ArtifactStore(tmp_path / "store"))
    s.load(_paths=[p], volume_formula="given")
    return s


def test_tumour_mixed_model_keeps_random_slope_after_retry(retry_warnings, tmp_path):
    s = _session(_slope_data(), tmp_path)
    out = s.mixed_model()
    assert out["random_structure"] == "slope"
    assert "random intercept + day" in out["formula"]
    assert "random_fallback" not in out and "warning" not in out
    assert not any(f.code == "tumour.mixed_random_fallback" for f in s.findings)
    assert s.store.get("tumour/mixed/random_structure").value == "intercept + day"


def test_tumour_mixed_model_fallback_is_warned(monkeypatch, tmp_path):
    s = _session(_slope_data(), tmp_path)
    orig = stats.mixed_model

    def no_slope(df, formula, group_col, re_formula=None):
        if re_formula:
            raise stats.StatsError("the mixed model could not be fitted: singular matrix")
        return orig(df, formula, group_col, re_formula)
    monkeypatch.setattr(stats, "mixed_model", no_slope)
    out = s.mixed_model()
    assert out["random_structure"] == "intercept"
    assert "random slope" in out["warning"]
    f = next(f for f in s.findings if f.code == "tumour.mixed_random_fallback")
    assert f.severity == "warn"


# ------------------------------------------------------------------ 2. survival inputs
def test_clinical_time_aliases_and_control_arms():
    m = map_columns(pd.DataFrame(columns=["patient", "arm", "age_years", "efs_months", "efs_event"]))
    assert m["time"] == "efs_months" and m["event"] == "efs_event" and m["animal"] == "patient"
    assert map_columns(pd.DataFrame(columns=["id", "group", "PFS", "PFS_status"]))["time"] == "PFS"
    assert map_columns(pd.DataFrame(columns=["id", "group", "os_time", "os_status"]))["time"] == "os_time"
    assert time_unit_of("efs_months") == "months" and time_unit_of("time_wk") == "weeks"
    assert time_unit_of("os_days") == "days" and time_unit_of("os_time") is None
    assert control_of(["pembrolizumab + standard care", "standard care"]) == "standard care"
    assert control_of(["Drug", "SOC"]) == "SOC"
    assert control_of(["A + chemotherapy", "Chemotherapy"]) == "Chemotherapy"
    assert control_of(["Drug + chemo", "Placebo + chemo"]) == "Placebo + chemo"
    assert control_of(["Standard of care alone", "X"]) == "Standard of care alone"
    assert control_of(["pembrolizumab + chemotherapy", "nivolumab"]) is None


def _clinical(tmp_path, cols=("patient", "arm", "efs_months", "efs_event"), arms=("drug + standard of care",
                                                                                 "standard of care")):
    rng = np.random.default_rng(1)
    rows = []
    for k, arm in enumerate(arms):
        for i in range(40):
            t = rng.exponential(30 if k == 0 else 18)
            rows.append([f"P{k}{i:03d}", arm, round(min(t, 48.0), 2), int(t < 48)])
    p = tmp_path / "efs.csv"
    pd.DataFrame(rows, columns=list(cols)).to_csv(p, index=False)
    return p


def test_clinical_table_loads_in_months_and_patients(tmp_path):
    s = SurvivalSession(ArtifactStore(tmp_path / "store"))
    desc = s.load(_paths=[_clinical(tmp_path)])
    assert desc["time_unit"] == "months" and desc["subjects"] == "patients"
    km = s.km(times=[24])
    assert km["time_unit"] == "months"
    med = s.store.get("survival/survival/standard_of_care/median")
    assert med.unit == "months"
    assert s.store.get("survival/survival/standard_of_care/n").unit == "patients"
    cx = s.cox()
    assert cx["reference"] == {"group": "standard of care"}
    assert not any(f.code == "survival.arrive_missing" for f in s.findings)


def test_time_unit_from_the_sheet_and_given(tmp_path):
    p = _clinical(tmp_path, cols=("id", "arm", "pfs", "pfs_status"))
    s = SurvivalSession(ArtifactStore(tmp_path / "s1"))
    d = s.load(_paths=[p], _sheet="PFS is given in weeks from randomisation.")
    assert d["time_unit"] == "weeks" and d["units_from"]["time_unit"] == "sheet"
    s2 = SurvivalSession(ArtifactStore(tmp_path / "s2"))
    assert s2.load(_paths=[p], time_unit="years", subjects="subjects")["time_unit"] == "years"
    assert s2.info["subjects"] == "subjects"


def test_animal_survival_stays_days_and_animals(tmp_path):
    p = tmp_path / "surv.csv"
    pd.DataFrame({"mouse": [f"m{i}" for i in range(12)], "group": ["vehicle"] * 6 + ["drug"] * 6,
                  "day": [20, 22, 25, 30, 31, 40, 35, 41, 50, 60, 60, 60],
                  "dead": [1, 1, 1, 1, 1, 0, 1, 1, 1, 0, 0, 0]}).to_csv(p, index=False)
    s = SurvivalSession(ArtifactStore(tmp_path / "store"))
    d = s.load(_paths=[p])
    assert d["time_unit"] == "days" and d["subjects"] == "animals"
    s.km()
    assert s.store.get("survival/survival/vehicle/median").unit == "days"


# ------------------------------------------------------------------ 3. in vivo synergy (Bliss / HSA)
def test_synergy_detects_bliss_synergy_and_additivity(tmp_path):
    # control 0.08/day, A and B 0.05/day each: Bliss expects 0.05 + 0.05 - 0.08 = 0.02/day for A_B
    syn = _session(_slope_data(seed=3, rates=(0.08, 0.05, 0.05, -0.03), sd_slope=0.004), tmp_path / "syn")
    out = syn.synergy(model="both")
    c = out["combinations"][0]
    assert (c["combination"], c["drug_a"], c["drug_b"]) == ("A_B", "A", "B")
    last = c["last_day"]
    assert last["bliss"]["combination_index"] < 0.3 and last["bliss"]["p"] < 0.001
    assert last["bliss"]["call"] == "synergy"
    assert abs(last["bliss"]["rate_diff"] - (-0.05)) < 0.01      # observed -0.03 vs expected 0.02
    assert abs(last["hsa"]["rate_diff"] - (-0.08)) < 0.01        # observed -0.03 vs best single agent 0.05
    tab = syn.table("synergy")
    assert set(tab["model"]) == {"bliss", "hsa"} and tab["day"].max() == 27
    add = _session(_slope_data(seed=4, rates=(0.08, 0.05, 0.05, 0.02), sd_slope=0.004), tmp_path / "add")
    last = add.synergy(model="bliss", days=[27])["combinations"][0]["last_day"]
    lo, hi = last["bliss"]["ci"]
    assert lo < 1 < hi and last["bliss"]["p"] > 0.05


def test_synergy_named_combinations_and_errors(tmp_path):
    d = _slope_data(groups=("vehicle", "X", "Y", "combo"), rates=(0.08, 0.05, 0.05, 0.02))
    s = _session(d, tmp_path)
    with pytest.raises(Exception, match="no combination group"):
        s.synergy()
    out = s.synergy(combinations={"combo": ["X", "Y"]}, model="hsa", days=[27])
    assert out["combinations"][0]["drug_a"] == "X" and out["models"] == ["hsa"]


# ------------------------------------------------------------------ 4. flow gates
from benchanalyst.assays.flow import FlowError, FlowSession, density_gate, replay  # noqa: E402

CH = ["FSC-A", "FSC-H", "SSC-H", "SSC-W", "DAPI-A", "APC-A"]


def _write_fcs(path, cols):
    import flowio
    x = np.column_stack([cols[c] for c in CH]).astype(np.float32)
    with open(path, "wb") as fh:
        flowio.create_fcs(fh, x.flatten().tolist(), channel_names=CH, opt_channel_names=["", "", "", "", "DAPI", "APC"])


def _tube(rng, n=4000, pos=0.0, dead=0.1, dapi=True, apc=True, outliers=0.1):
    """Cells with a tight SSC-H/SSC-W cluster plus diffuse outliers; DAPI bright on dead cells; APC bright on pos."""
    k_out = int(outliers * n)
    fsc = rng.normal(80000, 8000, n)
    ssch = np.r_[rng.normal(40000, 2500, n - k_out), rng.uniform(5000, 120000, k_out)]
    sscw = np.r_[rng.normal(60000, 2500, n - k_out), rng.uniform(20000, 150000, k_out)]
    is_dead = rng.random(n) < dead
    dap = rng.normal(100, 40, n) + (np.where(is_dead, rng.lognormal(np.log(20000), 0.4, n), 0) if dapi else 0)
    is_pos = rng.random(n) < pos
    ap = rng.normal(100, 30, n) + (np.where(is_pos, rng.normal(4000, 600, n), 0) if apc else 0)
    return {"FSC-A": fsc, "FSC-H": fsc * 0.9 + rng.normal(0, 1500, n), "SSC-H": ssch, "SSC-W": sscw,
            "DAPI-A": dap, "APC-A": ap}, {"outlier": np.r_[np.zeros(n - k_out, bool), np.ones(k_out, bool)],
                                          "dead": is_dead, "pos": is_pos}


@pytest.fixture
def flow_dir(tmp_path):
    rng = np.random.default_rng(7)
    d = tmp_path / "fcs"
    d.mkdir()
    truth = {}
    for name, kw in {"stained_a": {"pos": 0.3}, "stained_b": {"pos": 0.6}, "fmo_apc": {"apc": False},
                     "unstained": {"apc": False, "dapi": False}}.items():
        cols, truth[name] = _tube(rng, **kw)
        _write_fcs(d / f"{name}.fcs", cols)
    return d, truth


def _fs(d, tmp_path):
    fs = FlowSession(ArtifactStore(tmp_path / "store"))
    fs.load(sorted(d.glob("*.fcs")))
    return fs


def test_control_tube_cutoff_mean_k_sd_and_percentile(flow_dir, tmp_path):
    d, truth = flow_dir
    fs = _fs(d, tmp_path)
    fs.gate("live", "root", [{"channel": "DAPI-A", "op": "<", "threshold": 250}])
    rep = fs.gate("apc_pos", "live", [{"channel": "APC", "op": ">", "threshold": "control", "control": "fmo", "k": 3}])
    v = fs._values("fmo_apc", fs.channel_index("APC-A"), "live")
    cut = float(np.mean(v) + 3 * np.std(v))
    c = rep["control_cut"][0]
    assert c["control"] == "fmo_apc" and c["population"] == "live" and c["rule"] == "mean + 3 SD"
    assert abs(c["value"] - cut) < 1e-6
    for s in ("stained_a", "stained_b"):     # one cut-off applied to every sample
        assert rep["samples"][s]["thresholds"]["APC-A"] == round(cut, 2)
    assert abs(rep["samples"]["stained_a"]["pct_of_parent"] - 30) < 3
    assert abs(rep["samples"]["stained_b"]["pct_of_parent"] - 60) < 3
    assert rep["samples"]["fmo_apc"]["pct_of_parent"] < 1
    assert fs.store.get("flow/gate/apc_pos/APC-A/control_cut").value == pytest.approx(cut)
    rep2 = fs.gate("apc_p995", "live", [{"channel": "APC-A", "op": ">",
                                         "threshold": {"control": "fmo_apc", "percentile": 99.5}}])
    assert rep2["control_cut"][0]["value"] == pytest.approx(float(np.percentile(v, 99.5)))
    # replay recomputes the cut-off from the control
    again = replay(fs.recipe(), sorted(d.glob("*.fcs")), ArtifactStore(tmp_path / "replay"))
    assert again.gates["apc_pos"]["thresholds"]["stained_a"]["APC-A"] == round(cut, 2)
    with pytest.raises(FlowError, match="no single sample"):
        fs.gate("bad", "live", [{"channel": "APC-A", "op": ">", "threshold": "control", "control": "nope"}])


def test_density_gate_keeps_the_densest_fraction(flow_dir, tmp_path):
    d, truth = flow_dir
    fs = _fs(d, tmp_path)
    rep = fs.gate_2d("singlets", "root", "SSC-H", "SSC-W", density=0.9)
    assert rep["shape"] == "density" and rep["density"]["bins"] == 1024
    for s, t in truth.items():
        m = fs.pops[s]["singlets"]
        assert abs(m.mean() - 0.9) < 0.02
        assert (~t["outlier"][m]).mean() > 0.97          # what it keeps is the dense cluster
        assert (m[~t["outlier"]]).mean() > 0.97          # and it keeps nearly all of it
        assert len(fs.gates["singlets"]["polygons"][s]) >= 8
    assert "density on SSC-H vs SSC-W" in fs.tree()
    again = replay(fs.recipe(), sorted(d.glob("*.fcs")), ArtifactStore(tmp_path / "replay"))
    assert all((again.pops[s]["singlets"] == fs.pops[s]["singlets"]).all() for s in fs.samples)
    with pytest.raises(FlowError, match="fraction"):
        fs.gate_2d("bad", "root", "SSC-H", "SSC-W", density=1.5e3)


def test_density_gate_function_matches_flowcal_rule():
    rng = np.random.default_rng(0)
    x = np.r_[rng.normal(0, 1, 9000), rng.uniform(-10, 10, 1000)]
    y = np.r_[rng.normal(0, 1, 9000), rng.uniform(-10, 10, 1000)]
    m, outline, info = density_gate(x, y, 0.65, bins=256, sigma=4, xscale="linear", yscale="linear")
    assert 0.65 <= m.mean() < 0.67              # the smallest set of densest bins holding 65% of the events
    assert np.hypot(x[m], y[m]).max() < 2.5 and outline


def test_auto_gate_skips_tubes_without_a_valley(flow_dir, tmp_path):
    d, truth = flow_dir
    fs = _fs(d, tmp_path)
    fs.set_transform("DAPI-A", "asinh", 150)
    rep = fs.gate("live", "root", [{"channel": "DAPI-A", "op": "<", "threshold": "auto"}])
    assert list(rep["skipped_samples"]) == ["unstained"] and "unstained" in rep["skipped_note"]
    assert "live" not in fs.pops["unstained"] and "live" in fs.pops["stained_a"]
    assert abs(rep["samples"]["stained_a"]["pct_of_parent"] - 90) < 3
    nxt = fs.gate("apc_pos", "live", [{"channel": "APC-A", "op": ">", "threshold": 150}])
    assert nxt["parent_not_defined_in"] == ["unstained"]
    assert fs.metric("pct", "apc_pos", "live")["skipped_samples"] == ["unstained"]
    with pytest.raises(FlowError, match="no density valley"):
        fs.gate("live2", "root", [{"channel": "DAPI-A", "op": "<", "threshold": "auto"}], if_no_valley="error")
    with pytest.raises(FlowError, match="no density valley"):     # no tube with a valley: no gate
        fs.gate("live3", "root", [{"channel": "DAPI-A", "op": "<", "threshold": "auto"}], samples=["unstained"])


def test_flow_tools_expose_control_density_and_skip(flow_dir, tmp_path):
    from benchanalyst import tools as T
    g = T.TOOLS["flow_gate"]["schema"]["function"]
    g2 = T.TOOLS["flow_gate_2d"]["schema"]["function"]
    assert "if_no_valley" in g["parameters"]["properties"] and "control" in g["description"]
    assert "density" in g2["parameters"]["properties"] and "density" in g2["description"]

    class WS:
        ablate = set()
        flow = None
    ws = WS()
    d, _ = flow_dir
    ws.flow = _fs(d, tmp_path)
    T.flow_gate_2d(ws, "singlets", "root", "SSC-H", "SSC-W", density="0.9")
    rep = T.flow_gate(ws, "pos", "singlets", [{"channel": "APC-A", "op": ">", "threshold": "control",
                                               "control": "fmo_apc", "k": 3}])
    assert rep["control_cut"][0]["control"] == "fmo_apc"


def test_survival_write_table_uses_select_columns(tmp_path):
    from benchanalyst import tools_survival as TS
    from benchanalyst.tools import ToolError
    s = SurvivalSession(ArtifactStore(tmp_path / "store"))
    s.load(_paths=[_clinical(tmp_path)])
    s.km()

    class WS:
        assays = {"survival": s}
        outputs = []

        def out_path(self, name):
            return tmp_path / name
    ws = WS()
    r = TS.survival_write_table(ws, "med.csv", "medians", columns=[{"arm": "group"}, "MEDIAN|round:1", "n"])
    assert r["columns"] == ["arm", "MEDIAN", "n"]
    df = pd.read_csv(tmp_path / "med.csv")
    assert (df["MEDIAN"] == df["MEDIAN"].round(1)).all()
    r = TS.survival_write_table(ws, "med2.csv", "medians", columns={"arm": "group"})   # the old {out: field} form
    assert r["columns"] == ["arm"]
    with pytest.raises(ToolError, match="unknown fields"):
        TS.survival_write_table(ws, "bad.csv", "medians", columns=["nope"])
