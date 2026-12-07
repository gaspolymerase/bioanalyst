"""Survival and in vivo tumour growth: computation against known truth, the planted problems each check must catch,
the agent tools, detection, figures, finding cards, the review card (and Adjust on a finished analysis), and a
scripted-model analysis whose reproduce.py gives the same numbers. Reference agreement with R: test_survival_reference."""

import json
import math
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from benchanalyst import agent
from benchanalyst import tools as T
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import survival as sv
from benchanalyst.synth_survival import make_study, make_survival_table
from conftest import ScriptedClient

ROOT = Path(__file__).resolve().parents[1]


def session(d, run, **kw):
    s = sv.SurvivalSession(ArtifactStore(run))
    sheet = (d / "experiment.md").read_text() if (d / "experiment.md").exists() else ""
    s.load(_paths=sv.find_tables(d), _sheet=sheet, **kw)
    return s


def codes(s):
    return {f.code for f in s.findings}


def find(s, code):
    return next(f for f in s.findings if f.code == code)


@pytest.fixture(scope="module")
def clean(tmp_path_factory):
    d = tmp_path_factory.mktemp("clean")
    truth = make_study(d, seed=3)
    return d, truth


# ------------------------------------------------------------------ computation
def test_volume_formulas_and_longer_diameter(tmp_path):
    rows = [{"animal": "a1", "group": "g", "day": dd, "length": 10, "width": 6} for dd in (0, 3, 7)] + \
           [{"animal": "a2", "group": "g", "day": dd, "length": 6, "width": 10} for dd in (0, 3, 7)]
    pd.DataFrame(rows).to_csv(tmp_path / "m.csv", index=False)
    s = sv.SurvivalSession(ArtifactStore(tmp_path / "r"))
    s.load(_paths=[tmp_path / "m.csv"])
    assert set(s.long["volume"]) == {180.0}                               # 10 x 6^2 / 2, width > length swapped
    assert "tumour.width_gt_length" in codes(s)
    s.load(_paths=[tmp_path / "m.csv"], volume_formula="pi6_lw2")
    assert s.long["volume"].iloc[0] == pytest.approx(math.pi / 6 * 360)


def test_growth_rates_tgi_and_mixed_model_recover_truth(tmp_path):
    """Noise-free exponential growth: per-animal rates exact, TGI by hand, mixed-model rate difference exact."""
    rows = []
    rates = {"vehicle": 0.10, "drug": 0.05}
    for g, r in rates.items():
        for k in range(4):
            v0 = 100 + 10 * k
            for dd in (0, 4, 7, 11, 14):
                v = v0 * math.exp(r * dd)
                w = (2 * v / 1.5) ** (1 / 3)
                rows.append({"animal": f"{g}{k}", "group": g, "day": dd, "length_mm": 1.5 * w, "width_mm": w})
    pd.DataFrame(rows).to_csv(tmp_path / "m.csv", index=False)
    s = sv.SurvivalSession(ArtifactStore(tmp_path / "r"))
    s.load(_paths=[tmp_path / "m.csv"])
    g = s.growth()
    assert g["growth_rates"]["per_group"]["vehicle"]["mean"] == pytest.approx(0.10, abs=1e-6)
    assert g["growth_rates"]["per_group"]["drug"]["mean"] == pytest.approx(0.05, abs=1e-6)
    assert s.store.get("tumour/animal/drug0/doubling_time").value == pytest.approx(math.log(2) / 0.05, rel=1e-6)
    assert "tumour.dropout_bias" not in codes(s) and "tumour.unequal_baseline" not in codes(s)
    t = s.tgi(day=14)
    v0 = np.array([100, 110, 120, 130.0])
    c14, t14 = v0 * math.exp(1.4), v0 * math.exp(0.7)
    want = 100 * (1 - (t14.mean() - v0.mean()) / (c14.mean() - v0.mean()))
    assert t["groups"][0]["tgi_pct"] == pytest.approx(want, abs=0.01)
    assert t["reported_view"] == "available"
    assert s.store.get("tumour/tgi/day14/drug/t_over_c_available").value == pytest.approx(100 * t14.mean() / c14.mean())
    r = s.tgi(day=14, method="ratio")
    assert r["groups"][0]["tgi_pct"] == pytest.approx(100 * (1 - t14.mean() / c14.mean()), abs=0.01)
    m = s.mixed_model()
    assert m["groups"][0]["rate_diff"] == pytest.approx(-0.05, abs=1e-4)
    assert m["control"] == "vehicle"


def test_time_to_threshold_endpoint(clean, tmp_path):
    d, _ = clean
    s = session(d, tmp_path)
    res = s.threshold(threshold_mm3=1000)
    M = pd.read_csv(d / "measurements.csv")
    M["v"] = np.maximum(M.length_mm, M.width_mm) * np.minimum(M.length_mm, M.width_mm) ** 2 / 2
    reached = M[M.v >= 1000].groupby("animal")["day"].min()
    assert res["events"] == len(reached)
    ep = s.endpoints["threshold_1000"].set_index("animal")
    for a, day in reached.items():
        assert ep.loc[a, "time"] == day and ep.loc[a, "event"] == 1
    km = s.km(endpoint="threshold_1000")
    assert km["logrank"]["p"] < 0.05


# ------------------------------------------------------------------ planted problems
def test_clean_short_study_raises_no_data_problem(tmp_path):
    d = tmp_path / "d"
    make_study(d, seed=5, study_end=14)
    s = session(d, tmp_path / "r")
    s.km()
    s.growth()
    bad = {"survival.censoring_backwards", "tumour.dropout_bias", "tumour.unequal_baseline", "survival.duplicate_id",
           "survival.measurement_after_death", "tumour.weight_loss"}
    assert not (codes(s) & bad), codes(s)


def test_backwards_censoring_found_and_inverted(tmp_path):
    d = tmp_path / "d"
    truth = make_study(d, seed=3, plant=("backwards_censoring",))
    s = session(d, tmp_path / "r")
    f = find(s, "survival.censoring_backwards")
    assert f.evidence["rerun_args"] == {"invert_event": True} and f.evidence["rerun_tool"] == "survival_load"
    assert f.evidence["reason_conflicts"]
    s2 = session(d, tmp_path / "r2", invert_event=True)
    assert "survival.censoring_backwards" not in codes(s2)
    ev = s2.animals.groupby("group")["event"].sum().to_dict()
    assert ev == truth["events"]


def test_backwards_censoring_on_a_survival_table_by_timing(tmp_path):
    d = tmp_path / "d"
    S = pd.DataFrame({"animal": [f"a{i}" for i in range(12)], "group": ["c"] * 6 + ["t"] * 6,
                      "time": [60, 60, 60, 60, 12, 20, 60, 60, 60, 30, 25, 18],
                      "event": [1, 1, 1, 1, 0, 0, 1, 1, 1, 0, 0, 0]})
    d.mkdir()
    S.to_csv(d / "survival.csv", index=False)
    s = session(d, tmp_path / "r")
    assert "survival.censoring_backwards" in codes(s)


def test_humane_endpoint_dropouts_flagged_with_both_views(clean, tmp_path):
    d, truth = clean
    s = session(d, tmp_path)
    g = s.growth()
    f = find(s, "tumour.dropout_bias")
    veh = set(s.animals.loc[s.animals.group == "vehicle", "animal"])
    last = max(day for a, day in truth["removed"].items() if a in veh and day is not None)
    # removed while others of the group were still measured (the last one removed leaves no survivors to bias)
    early = {a for a, day in truth["removed"].items() if a in veh and day is not None and day < last}
    assert early and early <= set(f.samples)
    v = next(x for x in g["groups"] if x["group"] == "vehicle")["mean_volume_last_day"]
    assert v["available_n"] < 8 and v["available"] != v["locf"]
    summ = s.table("growth")
    assert set(summ["view"]) == {"available", "locf"} and (summ["n"] <= summ["n_total"]).all()
    late = s.tgi(day=28)
    assert late["reported_view"] == "locf" and "carries their last volume forward" in late["note"]
    row = late["groups"][0]
    assert row["available"]["tgi_pct"] != row["locf"]["tgi_pct"]


def test_unequal_start_duplicate_after_death_weight_loss(tmp_path):
    d = tmp_path / "d"
    truth = make_study(d, seed=3, plant=("unequal_start", "duplicate_id", "after_death", "weight_loss"))
    s = session(d, tmp_path / "r")
    s.growth()
    c = codes(s)
    assert {"tumour.unequal_baseline", "survival.duplicate_id", "survival.measurement_after_death",
            "tumour.weight_loss"} <= c
    assert truth["duplicate_id"] in find(s, "survival.duplicate_id").samples
    assert truth["after_death"] in find(s, "survival.measurement_after_death").samples
    w = find(s, "tumour.weight_loss")
    assert len(w.samples) == 1 and w.evidence["animals"][w.samples[0]]["nadir_pct"] < -20
    b = find(s, "tumour.unequal_baseline")
    assert b.evidence["ratio"] > 1.3


def test_few_animals_and_short_followup(tmp_path):
    d = tmp_path / "d"
    make_study(d, seed=3, plant=("few_animals", "followup"))
    s = session(d, tmp_path / "r")
    s.km()
    c = codes(s)
    assert {"survival.too_few_animals", "survival.followup_differs", "survival.too_few_events"} <= c
    assert find(s, "survival.followup_differs").samples == ["drug_B"]
    cx = s.cox()
    nb = next(t for t in cx["terms"] if t["term"] == "group=drug_B")
    assert nb["hr"] is None and "no events" in nb["not_estimable"]
    assert s.store.get("survival/survival/cox/group/group_drug_B/status").value.startswith("not estimable")


def test_reference_group_without_events_is_refused(tmp_path):
    d = tmp_path / "d"
    d.mkdir()
    pd.DataFrame({"animal": [f"a{i}" for i in range(10)], "group": ["control"] * 5 + ["drug"] * 5,
                  "time": [30] * 5 + [5, 8, 12, 20, 30], "event": [0] * 5 + [1, 1, 1, 1, 0]}).to_csv(d / "s.csv",
                                                                                                    index=False)
    s = session(d, tmp_path / "r")
    with pytest.raises(sv.SurvivalError, match="reference level 'control'"):
        s.cox()


def test_proportional_hazards_violation(tmp_path):
    d = tmp_path / "np"
    make_survival_table(d, seed=1, plant=("nonph",), n_per_group=30)
    s = session(d, tmp_path / "r")
    s.cox()
    assert "survival.ph_violated" in codes(s)
    d2 = tmp_path / "ph"
    make_survival_table(d2, seed=7, n_per_group=30)
    s2 = session(d2, tmp_path / "r2")
    s2.cox()
    assert "survival.ph_violated" not in codes(s2)


@pytest.mark.parametrize("plant", ["r_coding", "status_words"])
def test_other_event_codings(tmp_path, plant):
    d = tmp_path / "d"
    truth = make_study(d, seed=3, plant=(plant,))
    s = session(d, tmp_path / "r")
    assert s.animals.groupby("group")["event"].sum().to_dict() == truth["events"]


def test_arrive_items_missing(clean, tmp_path):
    d, _ = clean
    s = session(d, tmp_path)
    miss = find(s, "survival.arrive_missing").evidence["missing"]
    assert "blinding" in miss and any(m.startswith("sample size") for m in miss)
    assert not any(m.startswith("randomisation") for m in miss)
    assert not any(m.startswith("experimental animals") for m in miss)       # mice, C57BL/6, female, weeks


def test_reasons_decide_the_endpoint(clean, tmp_path):
    """The scientist's endpoint definition: a reason listed as censoring overrides the status column."""
    d, truth = clean
    s = session(d, tmp_path, censor_reasons=["humane endpoint: tumour volume"])
    assert s.animals["event"].sum() == 0
    assert s.info["coding"]["overridden_by_reason"] == sum(truth["events"].values())


def test_replay_reproduces_numbers(clean, tmp_path):
    d, _ = clean
    s = session(d, tmp_path / "a")
    s.km(times=[20, 30])
    s.cox()
    s.growth()
    s.tgi(day=14)
    s.mixed_model()
    s.threshold(threshold_mm3=1000)
    s.km(endpoint="threshold_1000")
    r = sv.replay(s.recipe(), d, ArtifactStore(tmp_path / "b"))
    a = {k: v.value for k, v in s.store.items.items() if v.kind == "number"}
    b = {k: v.value for k, v in r.store.items.items() if v.kind == "number"}
    assert len(a) > 200 and set(a) == set(b)
    assert all(a[k] == b[k] or (math.isnan(a[k]) and math.isnan(b[k])) for k in a)


def test_methods_text(clean, tmp_path):
    d, _ = clean
    s = session(d, tmp_path)
    s.km()
    s.cox()
    s.growth()
    s.tgi(day=14)
    s.mixed_model()
    txt, refs = sv.methods_text(s.recipe())
    for want in ("Kaplan-Meier", "Greenwood", "log-rank", "Efron", "Schoenfeld", "L × W² / 2", "carried forward",
                 "TGI = 100", "mixed model", "Body weight"):
        assert want in txt, want
    assert {"kaplan_meier", "logrank", "cox", "zph", "arrive"} <= set(refs)


# ------------------------------------------------------------------ detection, prompt, settings
def test_detection_start_sheet_and_prompt_note(clean, tmp_path):
    from benchanalyst.detect import detect_folder
    from benchanalyst.start_sheet import guess_groups, suggestions
    d, _ = clean
    det = detect_folder(d)
    assert det["assay"] == "survival" and det["confidence"] == "high" and len(det["samples"]) == 24
    assert "Humane endpoint" in det["draft_sheet"] and "L × W² / 2" in det["draft_sheet"]
    g = guess_groups(det, d, "")
    assert g["groups"][0]["name"] == "vehicle" and len(g["groups"]) == 3
    q = suggestions(det, g)
    assert q[0] == "Does drug_A prolong survival compared with vehicle?" and len(q) == 4
    lung = tmp_path / "lung"
    lung.mkdir()
    (lung / "lung.csv").write_text((ROOT / "tests/data/survival/lung.csv").read_text())
    assert detect_folder(lung)["assay"] == "survival"
    assert agent.survival_note(d) and agent.survival_note(lung)
    # a sample sheet (animal and group only) and a plate long table are not survival tables
    other = tmp_path / "other"
    other.mkdir()
    pd.DataFrame({"animal": ["m1", "m2"], "group": ["a", "b"]}).to_csv(other / "samples.csv", index=False)
    pd.DataFrame({"well": ["A1", "A2"], "time": [0, 1], "od": [0.1, 0.2]}).to_csv(other / "plate.csv", index=False)
    assert sv.table_hint(["animal", "group"]) is None and sv.table_hint(["well", "time", "status"]) is None
    assert not agent.survival_note(other)


def test_settings_pin_the_volume_formula(clean, tmp_path):
    from benchanalyst.settings_layout import layout
    d, _ = clean
    ws = T.Workspace(d, tmp_path)
    ws.settings = {"survival.volume_formula": "pi6_lw2", "survival.weight_loss_limit_pct": 5}
    txt, err = T.execute(ws, "survival_load", {})
    assert not err and "user_settings" in txt
    s = ws.assays["survival"]
    assert s.info["formula"] == "pi6_lw2" and s.info["weight_limit"] == 5
    rows = layout()["rows"]
    assert rows["survival.volume_formula"]["group"] == "Survival and tumour growth"


# ------------------------------------------------------------------ tools, findings, figures, cards
def test_tools_rerun_resolves_backwards_coding_and_conditions(tmp_path):
    d = tmp_path / "d"
    make_study(d, seed=3, plant=("backwards_censoring",))
    ws = T.Workspace(d, tmp_path / "run")
    txt, err = T.execute(ws, "survival_load", {})
    assert not err and "re-run survival_load" in json.loads(txt)["harness_action"]
    assert ws.conditions["M01"] == {"group": "vehicle", "subject": "M01"}
    key = "survival.censoring_backwards:"
    assert key in [ws.findings.key(f) for f in ws.findings.items]
    txt, err = T.execute(ws, "survival_load", {"invert_event": True})
    assert not err and "resolved by this call" in txt
    assert key not in [ws.findings.key(f) for f in ws.findings.items]
    txt, err = T.execute(ws, "survival_km", {})
    assert not err and json.loads(txt)["logrank"]["p"] < 0.001


def test_tools_tables_figures_and_cards(clean, tmp_path):
    from benchanalyst import figures, finding_cards
    d, _ = clean
    ws = T.Workspace(d, tmp_path)
    ws.sheet_text = (d / "experiment.md").read_text()
    for name, args in [("survival_load", {}), ("survival_km", {}), ("survival_cox", {}), ("tumour_growth", {}),
                       ("tumour_tgi", {"day": 14}), ("tumour_mixed_model", {}),
                       ("tumour_time_to_threshold", {"threshold_mm3": 1000}),
                       ("compare_groups", {"name": "rate", "value_id": "tumour/animal/{sample}/growth_rate",
                                           "group_field": "group", "design": "multi_group"}),
                       ("survival_write_table", {"filename": "medians.csv", "what": "medians",
                                                 "columns": {"group": "group", "median_days": "median"}}),
                       ("survival_write_table", {"filename": "tgi.csv", "what": "tgi"})]:
        txt, err = T.execute(ws, name, args)
        assert not err, (name, txt)
    m = pd.read_csv(tmp_path / "medians.csv")
    assert list(m.columns) == ["group", "median_days"] and len(m) == 6
    ws.save_state()
    meta = figures.build(tmp_path)
    ids = {p["id"] for p in meta["panels"]}
    assert {"survival_km_survival", "survival_km_threshold_1000", "survival_forest_survival_group", "tumour_growth",
            "tumour_waterfall"} <= ids
    for p in meta["panels"]:
        if p["id"].startswith(("survival_", "tumour_")):
            assert (tmp_path / p["files"]["svg"]).exists() and not p.get("overflow_pt"), p["id"]
    km = next(p for p in meta["panels"] if p["id"] == "survival_km_survival")
    assert "numbers at risk" in km["legend"] and km["meta"]["kind"] == "km"
    assert next(p for p in meta["panels"] if p["id"] == "tumour_growth")["meta"]["kind"] == "growth"
    # the per-animal view (an inspector detail) redraws without error
    meta2 = figures.build(tmp_path, edits={"details": {"tumour_growth": {"growth_animals": "both"},
                                                       "survival_km_survival": {"km_risk": "none", "km_ci": "none"}}})
    assert "each animal" in next(p for p in meta2["panels"] if p["id"] == "tumour_growth")["legend"]
    cards = finding_cards.build(tmp_path, meta)
    by = {c["id"]: c for c in cards["findings"]}
    surv = by["survival/survival"]
    assert surv["kind"] == "comparison" and surv["significant"] and surv["figure"]["panel"] == "survival_km_survival"
    assert "not reached" in "".join(p["t"] for p in surv["sentence"]) or surv["sentence"]
    from benchanalyst import report as report_mod
    assert not report_mod.check(surv["raw"], ws.store, "", set())["unsupported"]
    assert by["tumour/tgi/day14"]["kind"] == "comparison"
    assert any(c["id"].startswith("stats/rate") or c["value_id"] == "tumour/animal/{sample}/growth_rate"
               for c in cards["findings"])


def test_review_card_applies_the_scientists_coding(tmp_path):
    d = tmp_path / "d"
    truth = make_study(d, seed=3, plant=("backwards_censoring",))
    ws = T.Workspace(d, tmp_path / "run")
    seen = []

    def handler(req):
        seen.append(req)
        return {"decision": "adjust", "invert_event": True}
    ws.review_handler = handler
    T.execute(ws, "survival_load", {})
    txt, err = T.execute(ws, "review_survival", {"note": "Status looks inverted."})
    assert not err, txt
    req = seen[0]
    assert req["kind"] == "survival" and req["coding"]["column"] == "status" and req["groups"]
    assert any(f["code"] == "survival.censoring_backwards" for f in req["flags"])
    assert any(r["suggested"] == "event" and r["coded_censored"] for r in req["reasons"])
    res = json.loads(txt)
    assert res["applied"] == {"invert_event": True}
    s = ws.assays["survival"]
    assert s.animals.groupby("group")["event"].sum().to_dict() == truth["events"]
    assert "survival.censoring_backwards" not in {f.code for f in ws.findings.items}
    rv = json.loads((tmp_path / "run" / "reviews.json").read_text())
    assert rv[-1]["applied"] == [{"kind": "survival_review", "invert_event": True}]
    assert any(o["op"] == "review" for o in s.ops) and next(o for o in s.ops if o["op"] == "load")["invert_event"]
    assert "survival" in [k for _, k, _, _ in T.REVIEW_FOR]


# ------------------------------------------------------------------ a scripted-model analysis, reproduce.py, Adjust
def _ack(messages, key="open_findings"):
    try:
        res = json.loads(messages[-1]["content"])
    except (json.JSONDecodeError, AttributeError):
        res = {}
    items = res.get(key) or res.get("remaining") or []
    return [("acknowledge", {"key": f["key"], "handling": "reported with a caveat in the report"}) for f in items] \
        or [("list_artifacts", {"prefix": "survival/survival/"})]


def test_agent_run_methods_reproduce_and_adjust(tmp_path):
    from benchanalyst import revise
    from benchanalyst.methods import methods_markdown
    d = tmp_path / "data"
    truth = make_study(d, seed=3)
    gone = ", ".join(sorted(a for a, day in truth["removed"].items() if day is not None))
    report = (
        "## Survival\n\nMedian survival was [[survival/survival/vehicle/median]] days with vehicle and "
        "[[survival/survival/drug_A/median]] days with drug A (log-rank p = [[survival/survival/logrank/p]]). Drug B "
        "against vehicle: HR [[survival/survival/cox/group/group_drug_B/hr]] (CI "
        "[[survival/survival/cox/group/group_drug_B/hr_ci_low]] to [[survival/survival/cox/group/group_drug_B/hr_ci_high]]).\n\n"
        "## Tumour growth\n\nTGI on day 14: drug B [[tumour/tgi/day14/drug_B/tgi]]% (all animals measured that day).\n\n"
        f"## Data quality\n\nAnimals were removed at the humane endpoint ({gone}), so late group means are over "
        "the remaining animals; late comparisons use growth rates and the mixed model instead.\n")
    steps = [
        [("read_file", {"name": "experiment.md"})],
        [("survival_load", {})],
        [("survival_km", {})], [("survival_cox", {})],
        [("tumour_growth", {})], [("tumour_tgi", {"day": 14})], [("tumour_mixed_model", {})],
        [("survival_write_table", {"filename": "medians.csv", "what": "medians"})],
        [("survival_write_table", {"filename": "tgi.csv", "what": "tgi"})],
        [("verify", {})], _ack, lambda m: _ack(m, "remaining"),
        [("finish", {"report": report})],
    ]
    run = tmp_path / "run"
    client = ScriptedClient(steps)
    meta = agent.analyze(d, run, AgentConfig(max_turns=25), client=client)
    assert meta["finished"] and meta["tool_errors"] == 0, meta
    system = client.seen[0][0]["content"]
    assert "survival_load first" in system and "The data folder holds in vivo tables" in system
    assert not (meta.get("report") or {}).get("data_quality_not_in_report"), meta.get("report")
    txt = methods_markdown(run)
    assert "**Survival and tumour growth.**" in txt and "Kaplan EL, Meier P" in txt and "ARRIVE" in txt
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    p = subprocess.run([sys.executable, str(run / "reproduce.py"), str(d), str(tmp_path / "rep")],
                       capture_output=True, text=True, env=env)
    assert p.returncode == 0, p.stderr
    pick = ("survival/", "tumour/")
    a = {x["id"]: x["value"] for x in json.loads((run / "artifacts.json").read_text())
         if x["kind"] == "number" and x["id"].startswith(pick)}
    b = {x["id"]: x["value"] for x in json.loads((tmp_path / "rep" / "artifacts.json").read_text())
         if x["kind"] == "number" and x["id"].startswith(pick)}
    assert len(a) > 150 and a == b
    # Adjust on the finished analysis: the survival card is offered, and a new volume formula is applied without the model
    got = revise.review_data_for_run(run, tmp_path / "adj")
    assert any(r["kind"] == "survival" for r in got["reviews"]), got["errors"]
    changes = revise.changes_from_review("survival", {"volume_formula": "pi6_lw2"})
    assert changes == [{"kind": "survival_review", "volume_formula": "pi6_lw2"}]
    m2 = revise.regate(run, tmp_path / "v2", changes)
    assert m2["finished"], m2
    old = json.loads((run / "artifacts.json").read_text())
    new = json.loads((tmp_path / "v2" / "artifacts.json").read_text())
    v_old = next(x["value"] for x in old if x["id"] == "tumour/group/drug_B/volume_last_locf")
    v_new = next(x["value"] for x in new if x["id"] == "tumour/group/drug_B/volume_last_locf")
    assert v_new / v_old == pytest.approx(math.pi / 3, rel=1e-9)
