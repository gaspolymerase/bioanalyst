"""Several datasets (populations, cohorts, experiments) in one survival session: survival_load dataset=..., the other
steps' dataset= (the only one, a name, a list or 'all'), artifact IDs with the dataset's name (today's IDs for a single
unnamed dataset), the recipe and its replay, the review card and Adjust, figures, finding cards, the methods text, and
the duplicate-id finding that points to separate datasets when ids repeat across files."""

import json
import math

import numpy as np
import pandas as pd
import pytest

from benchanalyst import tools as T
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import survival as sv

POPS = {"cps10": (60, 0.6), "cps1": (90, 0.7), "everyone": (120, 0.75)}


def _pop_table(n, hr, seed):
    """One row per patient, P0001.. in every file (ids do not link files); times in months."""
    rng = np.random.default_rng(seed)
    arm = np.where(np.arange(n) % 2 == 0, "standard care", "pembrolizumab + standard care")
    lam = math.log(2) / 30.0 * np.where(arm == "standard care", 1.0, hr)
    t = rng.exponential(1 / lam)
    c = rng.uniform(20, 70, n)
    return pd.DataFrame({"patient": [f"P{i + 1:04d}" for i in range(n)], "arm": arm,
                         "efs_months": np.round(np.minimum(t, c), 3), "efs_event": (t <= c).astype(int)})


@pytest.fixture
def pops(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    for i, (pop, (n, hr)) in enumerate(POPS.items()):
        _pop_table(n, hr, 10 + i).to_csv(d / f"efs_{pop}.csv", index=False)
    return d


def _nums(store, prefix=("survival/", "tumour/")):
    return {k: v.value for k, v in store.items.items() if v.kind == "number" and k.startswith(prefix)}


def _same(a, b):
    return all((a[k] == b[k]) or (isinstance(a[k], float) and math.isnan(a[k]) and math.isnan(b[k])) for k in a)


# ------------------------------------------------------------------ the session API
def test_named_datasets_side_by_side_match_separate_sessions(pops, tmp_path):
    store = ArtifactStore(tmp_path / "multi")
    s = sv.SurvivalSession(store)
    for pop in POPS:
        res = s.load(_paths=[pops / f"efs_{pop}.csv"], dataset=pop)
        assert res["dataset"] == pop and "survival/" + pop + "/" in res["artifact_ids"]
    assert s.dataset_names() == list(POPS)
    with pytest.raises(sv.SurvivalError, match="3 datasets are loaded .*cps10, cps1, everyone.*dataset='all'"):
        s.km(times=[36])
    km = s.km(times=[36], dataset="all")
    assert list(km["datasets"]) == list(POPS)
    assert km["datasets"]["cps1"]["artifact_prefix"] == "survival/cps1/survival/"
    cox = s.cox(covariates=["group"], dataset=["cps10", "everyone"])
    assert list(cox["datasets"]) == ["cps10", "everyone"]
    s.cox(covariates=["group"], dataset="efs_cps1.csv")          # a dataset by its file name
    # each dataset's numbers are those of a session that loaded only its file (today's IDs there)
    for pop in POPS:
        one = sv.SurvivalSession(ArtifactStore(tmp_path / pop))
        one.load(_paths=[pops / f"efs_{pop}.csv"])
        one.km(times=[36])
        one.cox(covariates=["group"])
        ref = _nums(one.store)
        assert "survival/survival/standard_care/median" in ref
        got = {k: v for k, v in _nums(s.store).items() if k.startswith((f"survival/{pop}/", f"tumour/{pop}/"))}
        assert {k.replace(f"/{pop}/", "/", 1): v for k, v in got.items()} .keys() == ref.keys()
        assert _same(ref, {k.replace(f"/{pop}/", "/", 1): v for k, v in got.items()})
    med = s.table("medians", dataset="all")
    assert list(med.columns[:3]) == ["dataset", "endpoint", "group"] and len(med) == 6
    assert {"surv_t36", "surv_t36_ci_low", "surv_t36_ci_high"} <= set(med.columns)
    row = med[(med["dataset"] == "cps10") & (med["group"] == "standard care")].iloc[0]
    assert row["surv_t36"] == store.get("survival/cps10/survival/standard_care/surv/t36").value
    tests = s.table("tests", dataset="all")
    assert list(tests["dataset"]) == list(POPS)
    r = tests.iloc[1]
    assert r["logrank_p"] == store.get("survival/cps1/survival/logrank/p").value
    assert r["hr"] == pytest.approx(store.get("survival/cps1/survival/cox/group/group_pembrolizumab_+_standard_care/hr")
                                    .value)
    assert r["ph_global_p"] == store.get("survival/cps1/survival/cox/group/zph/global/p").value
    assert len(s.table("medians", dataset="cps1")) == 2
    with pytest.raises(sv.SurvivalError, match="no dataset 'cps5'"):
        s.km(dataset="cps5")
    with pytest.raises(sv.SurvivalError, match="reserved"):
        s.load(_paths=[pops / "efs_everyone.csv"], dataset="all")
    # replay of the recipe gives every number again
    rep = sv.replay(s.recipe(), sorted(pops.glob("*.csv")), ArtifactStore(tmp_path / "rep"))
    a, b = _nums(s.store), _nums(rep.store)
    assert a.keys() == b.keys() and _same(a, b)
    assert all(o.get("dataset") in POPS for o in s.ops)
    txt, _ = sv.methods_text(s.recipe())
    assert "3 datasets were analysed separately" in txt and "cps10 (efs_cps10.csv)" in txt
    assert txt.count("Events were read") == 1                # the same coding in every dataset, said once


def test_a_single_unnamed_dataset_keeps_todays_ids_and_recipe(pops, tmp_path):
    s = sv.SurvivalSession(ArtifactStore(tmp_path / "r"))
    desc = s.load(_paths=[pops / "efs_cps10.csv"])
    assert "dataset" not in desc and "datasets" not in desc
    s.km(times=[36])
    s.cox()
    ids = set(_nums(s.store))
    assert "survival/survival/standard_care/median" in ids and "survival/survival/logrank/p" in ids
    assert not any(i.startswith(("survival/efs", "survival/cps")) for i in ids)
    assert not any("dataset" in o for o in s.ops)
    assert list(s.table("medians").columns[:2]) == ["endpoint", "group"]


def test_unnamed_loads_add_datasets_and_a_reload_replaces_one(pops, tmp_path):
    store = ArtifactStore(tmp_path / "r")
    s = sv.SurvivalSession(store)
    s.load(_paths=[pops / "efs_cps10.csv"])                  # the unnamed dataset: today's IDs
    s.km()
    s.load(_paths=[pops / "efs_cps1.csv"])                   # another file: a new dataset named after it
    assert [(k, st["prefix"]) for k, st in s.datasets.items()] == [("efs_cps10", None), ("efs_cps1", "efs_cps1")]
    assert store.get("survival/survival/standard_care/median") is not None    # the first dataset's results stay
    s.km(dataset="efs_cps1")
    assert store.get("survival/efs_cps1/survival/standard_care/median") is not None
    n_ops = len(s.ops)
    s.load(_paths=[pops / "efs_cps10.csv"], invert_event=True)   # the same file again: replaces that dataset
    assert s.dataset_names() == ["efs_cps10", "efs_cps1"] and len(s.ops) == n_ops - 1
    assert [o["op"] for o in s.ops if (o.get("dataset") or o["_resolved"]["dataset"]) == "efs_cps10"] == ["load"]
    s.km(dataset="efs_cps10")
    rstore = ArtifactStore(tmp_path / "rep")
    rep = sv.replay(s.recipe(), sorted(pops.glob("*.csv")), rstore)
    assert [(k, st["prefix"]) for k, st in rep.datasets.items()] == [("efs_cps1", "efs_cps1"), ("efs_cps10", None)]
    for k in ("survival/survival/standard_care/median", "survival/efs_cps1/survival/standard_care/median"):
        assert rstore.get(k).value == store.get(k).value


def test_ids_repeated_across_files_say_to_load_separate_datasets(pops, tmp_path):
    s = sv.SurvivalSession(ArtifactStore(tmp_path / "r"))
    s.load(_paths=sorted(pops.glob("*.csv")))
    f = next(f for f in s.findings if f.code == "survival.duplicate_id")
    assert "come from different files" in f.message and "dataset=<name>" in f.message
    assert f.evidence["load_as_datasets"] and set(f.evidence["files"]) == {p.name for p in pops.glob("*.csv")}
    # one file with a repeated id: no such advice
    d2 = tmp_path / "one"
    d2.mkdir()
    t = _pop_table(20, 0.7, 1)
    pd.concat([t, t.iloc[[2]]]).to_csv(d2 / "efs.csv", index=False)
    s2 = sv.SurvivalSession(ArtifactStore(tmp_path / "r2"))
    s2.load(_paths=[d2 / "efs.csv"])
    f2 = next(f for f in s2.findings if f.code == "survival.duplicate_id")
    assert "different files" not in f2.message and "files" not in f2.evidence


def test_findings_of_named_datasets_stay_apart(pops, tmp_path):
    d = tmp_path / "bad"
    d.mkdir()
    t = _pop_table(20, 0.7, 2)
    pd.concat([t, t.iloc[[2]]]).to_csv(d / "a.csv", index=False)
    pd.concat([t, t.iloc[[2]]]).to_csv(d / "b.csv", index=False)
    s = sv.SurvivalSession(ArtifactStore(tmp_path / "r"))
    s.load(_paths=[d / "a.csv"], dataset="first")
    s.load(_paths=[d / "b.csv"], dataset="second")
    dup = [f for f in s.all_findings() if f.code == "survival.duplicate_id"]
    assert len(dup) == 2 and {f.evidence["dataset"] for f in dup} == {"first", "second"}
    assert dup[0].message.startswith("first: ") and "dataset:first" in dup[0].samples
    from benchanalyst.findings import FindingLog
    assert len({FindingLog.key(f) for f in dup}) == 2
    assert s.verify() == s.all_findings()
    # a finding's suggested re-run (harness: re-run instead of acknowledging) re-loads its own dataset
    from benchanalyst.findings import Finding
    s.use("second")
    s._add(Finding("survival.censoring_backwards", "warn", "inverted?", [], {"rerun_args": {"invert_event": True},
                                                                             "rerun_tool": "survival_load"}))
    f = next(f for f in s.all_findings() if f.code == "survival.censoring_backwards")
    assert f.evidence["rerun_args"] == {"invert_event": True, "dataset": "second"}


# ------------------------------------------------------------------ the tools
def _ws(pops, tmp_path):
    ws = T.Workspace(pops, tmp_path / "run")
    ws.sheet_text = "EFS in three populations of a randomized phase 3 trial (patients)."
    return ws


def _call(ws, name, args):
    txt, err = T.execute(ws, name, args)
    assert not err, (name, txt)
    return json.loads(txt)


def test_tools_write_every_population_figures_cards_and_methods(pops, tmp_path):
    from benchanalyst import figures, finding_cards
    from benchanalyst.methods import methods_markdown
    ws = _ws(pops, tmp_path)
    for pop in POPS:
        res = _call(ws, "survival_load", {"files": [f"efs_{pop}.csv"], "dataset": pop})
    assert "pass dataset=<name>" in res["next"]
    txt, err = T.execute(ws, "survival_km", {"times": [36]})
    assert err and "dataset='all'" in txt
    _call(ws, "survival_km", {"times": [36], "dataset": "all"})
    _call(ws, "survival_cox", {"covariates": ["group"], "reference": "standard care", "dataset": "all"})
    out = _call(ws, "survival_write_table", {
        "filename": "efs_summary.csv", "what": "medians", "dataset": "all",
        "columns": [{"population": "dataset", "arm": "group", "median_months": "median",
                     "efs_36m_pct": "surv_t36|mul:100|round:1"}, "n", "events"]})
    assert out["rows"] == 6
    summ = pd.read_csv(tmp_path / "run" / "efs_summary.csv")
    assert list(summ.columns) == ["population", "arm", "median_months", "efs_36m_pct", "n", "events"]
    assert set(summ["population"]) == set(POPS)
    _call(ws, "survival_write_table", {"filename": "efs_tests.csv", "what": "tests", "dataset": "all",
                                       "columns": [{"population": "dataset"}, "hr", "hr_ci_low", "hr_ci_high",
                                                   "logrank_p", {"ph_test_p": "ph_global_p"}]})
    tests = pd.read_csv(tmp_path / "run" / "efs_tests.csv")
    assert list(tests["population"]) == list(POPS) and tests["hr"].between(0.2, 1.5).all()
    ws.save_state()
    meta = figures.build(tmp_path / "run")
    ids = {p["id"] for p in meta["panels"]}
    assert {f"survival_km_{p}_survival" for p in POPS} | {f"survival_forest_{p}_survival_group" for p in POPS} <= ids
    km = next(p for p in meta["panels"] if p["id"] == "survival_km_cps1_survival")
    assert km["title"] == "Survival (cps1)" and "survival/cps1/survival/<group>/median" in km["legend"]
    cards = finding_cards.build(tmp_path / "run", meta)
    by = {c["id"]: c for c in cards["findings"]}
    for pop in POPS:
        c = by[f"survival/{pop}/survival"]
        assert c["figure"]["panel"] == f"survival_km_{pop}_survival" and c["kind"] == "comparison"
        assert f"({pop})" in "".join(p.get("t", "") for p in c["sentence"])
    md = methods_markdown(tmp_path / "run")
    assert "3 datasets were analysed separately" in md
    # reproduce: the recorded steps replayed on the data give the same numbers
    rep = sv.replay(ws.assays["survival"].recipe(), pops, ArtifactStore(tmp_path / "rep"))
    a, b = _nums(ws.store), _nums(rep.store)
    assert len(a) > 60 and _same(a, b) and a.keys() == b.keys()
    # the figure's copy-as-table reads the dataset's stored curve
    from benchanalyst.figcopy import panel_table
    _, rows, what = panel_table(tmp_path / "run", "survival_km_cps1_survival", meta)
    assert "survival/cps1/survival/curve" in what and len(rows) > 2


def test_tool_reset_and_unnamed_second_file(pops, tmp_path):
    ws = _ws(pops, tmp_path)
    _call(ws, "survival_load", {"files": ["efs_cps10.csv"]})
    _call(ws, "survival_km", {})
    res = _call(ws, "survival_load", {"files": ["efs_cps1.csv"]})
    assert res["datasets"] == ["efs_cps10", "efs_cps1"] and res["dataset"] == "efs_cps1"
    txt, err = T.execute(ws, "tumour_growth", {})
    assert err and "2 datasets are loaded" in txt
    res = _call(ws, "survival_load", {"files": ["efs_cps1.csv"], "reset": True})
    assert "datasets" not in res and ws.assays["survival"].dataset_names() == ["efs_cps1"]
    assert _call(ws, "survival_km", {})["artifact_prefix"] == "survival/survival/"


def test_review_each_dataset_and_adjust_one(tmp_path):
    from benchanalyst import tools_survival as TS
    d = tmp_path / "d"
    d.mkdir()
    good = _pop_table(40, 0.6, 3)
    good.to_csv(d / "good.csv", index=False)
    bad = good.copy()
    bad["efs_event"] = 1 - bad["efs_event"]
    bad.to_csv(d / "bad.csv", index=False)
    ws = T.Workspace(d, tmp_path / "run")
    seen = []

    def handler(req):
        seen.append(req)
        return {"decision": "adjust", "invert_event": True} if req.get("dataset") == "b" else {"decision": "approve"}
    ws.review_handler = handler
    _call(ws, "survival_load", {"files": ["good.csv"], "dataset": "g"})
    _call(ws, "survival_load", {"files": ["bad.csv"], "dataset": "b"})
    _call(ws, "survival_km", {"dataset": "all"})
    res = _call(ws, "review_survival", {})                      # several datasets: each one in turn
    assert [r["dataset"] for r in seen] == ["g", "b"] and seen[0]["title"].endswith("(g)")
    assert res["datasets"]["b"]["applied"] == {"invert_event": True} and res["datasets"]["g"]["decision"] == "approve"
    s = ws.assays["survival"]
    ev = {n: int(st["animals"]["event"].sum()) for n, st in s.datasets.items()}
    assert ev["b"] == ev["g"] == int(good["efs_event"].sum())
    # the km steps of both datasets were re-run: b's median is now g's
    assert ws.store.get("survival/b/survival/standard_care/median").value == \
        ws.store.get("survival/g/survival/standard_care/median").value
    load_b = next(o for o in s.ops if o["op"] == "load" and o.get("dataset") == "b")
    load_g = next(o for o in s.ops if o["op"] == "load" and o.get("dataset") == "g")
    assert load_b["invert_event"] and not load_g.get("invert_event")
    ch = ws.reviews[-1]["applied"]
    assert ch == [{"kind": "survival_review", "invert_event": True, "target": "b", "files": ["bad.csv"]}]
    # Adjust (regate) puts the change into b's survival_load only
    assert TS.survival_change_hook(ws, "survival_load", {"files": ["good.csv"], "dataset": "g"}, ch) is None
    new, keys = TS.survival_change_hook(ws, "survival_load", {"files": ["bad.csv"], "dataset": "b"}, ch)
    assert new["invert_event"] is True and keys == {"survival_review:b"}
    assert TS.survival_change_hook(ws, "survival_load", {"files": ["bad.csv"]}, ch) is not None
    # one dataset named: just that one
    seen.clear()
    _call(ws, "review_survival", {"dataset": "g"})
    assert [r["dataset"] for r in seen] == ["g"]


def test_adjust_on_a_finished_two_dataset_run_changes_one_dataset(tmp_path):
    from benchanalyst import agent, revise
    from benchanalyst.agent import AgentConfig
    from conftest import ScriptedClient
    d = tmp_path / "data"
    d.mkdir()
    for i, p in enumerate(("cps10", "cps1")):
        _pop_table(60, 0.6, i).to_csv(d / f"efs_{p}.csv", index=False)
    report = ("## EFS\n\nMedian EFS with standard care was [[survival/cps10/survival/standard_care/median]] months in "
              "cps10 and [[survival/cps1/survival/standard_care/median]] months in cps1.\n")
    steps = [[("survival_load", {"files": ["efs_cps10.csv"], "dataset": "cps10"})],
             [("survival_load", {"files": ["efs_cps1.csv"], "dataset": "cps1"})],
             [("survival_km", {"dataset": "all"})], [("finish", {"report": report})]]
    run = tmp_path / "run"
    meta = agent.analyze(d, run, AgentConfig(max_turns=10), client=ScriptedClient(steps))
    assert meta["finished"] and meta["tool_errors"] == 0, meta
    got = revise.review_data_for_run(run, tmp_path / "adj")
    assert [(r["kind"], r.get("dataset"), r.get("files")) for r in got["reviews"]] == [
        ("survival", "cps10", ["efs_cps10.csv"]), ("survival", "cps1", ["efs_cps1.csv"])], got["errors"]
    # the card's answer names its dataset (review_survival.js echoes it): only cps1 is re-read inverted
    ch = revise.changes_from_review("survival", {"invert_event": True, "dataset": "cps1", "files": ["efs_cps1.csv"]})
    assert ch == [{"kind": "survival_review", "invert_event": True, "target": "cps1", "files": ["efs_cps1.csv"]}]
    m2 = revise.regate(run, tmp_path / "v2", ch)
    assert m2["finished"], m2
    num = {}
    for v in ("run", "v2"):
        num[v] = {x["id"]: x["value"] for x in json.loads(((tmp_path / v) / "artifacts.json").read_text())
                  if x["kind"] == "number"}
    n_sc = {p: int((_pop_table(60, 0.6, i)["arm"] == "standard care").sum()) for i, p in enumerate(("cps10", "cps1"))}
    e = "survival/{}/survival/standard_care/events"
    assert num["v2"][e.format("cps10")] == num["run"][e.format("cps10")]
    assert num["v2"][e.format("cps1")] == n_sc["cps1"] - num["run"][e.format("cps1")]
