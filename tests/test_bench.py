"""The analysis bench (Analysis stage): the step registry, dry runs that give the same numbers as the version Apply
makes, the scientist's words turned into checked suggestions, and the routes."""

import inspect
import json
import math
import shutil
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "desktop" / "dev"))      # the demo scripts: the same finished analyses the app shows

from benchanalyst import bench, bench_suggest, revise  # noqa: E402
from benchanalyst import step_meta as sm  # noqa: E402
from benchanalyst import tools as T  # noqa: E402
from benchanalyst.agent import AgentConfig  # noqa: E402
from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.web import create_app  # noqa: E402


# ------------------------------------------------------------------ the registry
def test_every_tool_has_a_registry_entry_or_a_deliberate_fallback():
    cov = sm.coverage()
    assert set(cov) == set(T.TOOLS)
    deliberate = set()                  # tools left to the schema fallback on purpose (none today)
    assert {op for op, v in cov.items() if v == "fallback"} == deliberate
    # bookkeeping is hidden, analysis steps are named in words (no tool names, no underscores)
    for op in ("read_file", "verify", "finish", "acknowledge", "review_gates", "review_calcium", "flow_tree"):
        assert cov[op] == "hidden"
    for op, m in sm.REGISTRY.items():
        if m.kind == "hidden":
            continue
        assert "_" not in m.name.replace("{", " ").split("}")[-1], (op, m.name)
        assert m.name[0].isupper(), (op, m.name)


def test_registry_parameters_match_the_tools():
    special = {("flow_gate", "rules"), ("flow_gate_2d", "polygon")}
    for op, entry in sm.REGISTRY.items():
        props = T.TOOLS[op]["schema"]["function"]["parameters"].get("properties") or {}
        sig = inspect.signature(T.TOOLS[op]["fn"]).parameters
        m = sm.meta_for(op)
        for p in m.params:
            assert p.key in props or p.key in sig or (op, p.key) in special, (op, p.key)
            assert p.type in ("number", "integer", "choice", "boolean", "text", "list", "object", "polygon",
                              "threshold"), (op, p.key, p.type)
            assert p.name and p.name[0].isupper() and "_" not in p.name, (op, p.key, p.name)
            if p.min is not None and p.max is not None:
                assert p.min < p.max, (op, p.key)
            d = p.default
            if p.adjustable and isinstance(d, (int, float)) and not isinstance(d, bool) and p.min is not None:
                assert p.min <= d <= (p.max if p.max is not None else math.inf), (op, p.key, d)
            if p.type == "choice":
                assert p.choices, (op, p.key)
            if p.adjustable and p.type in ("number", "integer"):
                assert p.does, (op, p.key)


def test_unknown_tools_fall_back_from_their_schema(monkeypatch):
    @T.tool("Count the widgets", {"k": {"type": "integer"}, "mode": {"type": "string", "enum": ["a", "b"]}})
    def widget_count(ws, k=3, mode="a"):
        return {}
    try:
        m = sm.meta_for("widget_count")
        assert m.fallback and m.name == "Count" or m.name.startswith("Count")
        assert {p.key: p.type for p in m.params} == {"k": "integer", "mode": "choice"}
        assert m.param("mode").default == "a" and m.param("mode").adjustable
    finally:
        T.TOOLS.pop("widget_count", None)
        sm._COMPLETED.pop("widget_count", None)


def test_summary_templates_fill_from_stored_results():
    from types import SimpleNamespace as N
    items = {"calcium/m1/rois_detected": N(kind="number", value=12.0, unit=""),
             "calcium/m2/rois_detected": N(kind="number", value=7.0, unit=""),
             "calcium/m1/rois_flagged_not_cells": N(kind="number", value=3.0, unit=""),
             "calcium/m2/rois_flagged_not_cells": N(kind="number", value=0.0, unit="")}
    t = sm.REGISTRY["calcium_detect_rois"].summary
    assert sm.fill(t, items, {}) == "19 cells, 3 flagged as not cell-like"
    assert sm.fill(t, {}, {}) == ""                              # nothing stored: no line rather than a broken one
    assert sm.fill("{res:samples|len} samples, {res:samples.*.events|sum} events", {},
                   {}, {"samples": [{"events": 10}, {"events": 5}]}) == "2 samples, 15 events"
    assert sm.fill("Gate {arg:name}[, cut {arg:cut}]", {}, {"name": "T"}) == "Gate T"
    assert sm.plain_name(sm.meta_for("calcium_summarize"), {}) == "Summarise per sample"
    assert sm.plain_name(sm.meta_for("flow_gate"), {"name": "CD4+"}) == "Gate CD4+"


# ------------------------------------------------------------------ finished analyses (the demo's scripts)
def _finished(home, data_dir, title, steps):
    import demo_assays
    rid, meta = demo_assays._finished(home, data_dir, title, steps)
    assert meta.get("finished"), meta.get("reason")
    return home / "runs" / rid


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    """One finished analysis per assay the tests dry-run, made once for the module."""
    base = tmp_path_factory.mktemp("bench")
    home, data = base / "home", base / "data"
    (home / "runs").mkdir(parents=True)
    import demo_calcium
    import demo_gel
    import demo_multiplex
    import demo_survival
    from demo_server import ELISA_SHEET, comp_steps, elisa_steps

    from benchanalyst.synth_elisa import make_plate
    from benchanalyst.synth_flow_comp import make_comp_dataset
    from benchanalyst.synth_multiplex import make_plate as make_mplex
    from benchanalyst.synth_scrna import make_dataset
    out = {}
    make_comp_dataset(data / "comp", seed=4)
    out["flow"] = _finished(home, data / "comp", "Blood CD4, compensated", comp_steps())
    make_plate(data / "elisa", seed=7, plant=("bad_replicate",), dilution=2)
    (data / "elisa" / "task.md").unlink(missing_ok=True)
    (data / "elisa" / "experiment.md").write_text(ELISA_SHEET)
    out["elisa"] = _finished(home, data / "elisa", "IL-6", elisa_steps())
    demo_calcium.make_data(data / "calcium")
    out["calcium"] = _finished(home, data / "calcium", demo_calcium.TITLE, demo_calcium.steps())
    import demo_assays
    make_dataset(data / "scrna", seed=6, n_cells=300)
    out["scrna"] = _finished(home, data / "scrna", "PBMC scRNA", demo_assays.scrna_steps())
    demo_survival.scripts(data)
    out["survival"] = _finished(home, data / "mc38-efficacy", demo_survival.TITLE_FINISHED,
                                demo_survival._steps(demo_survival._REMOVED[demo_survival.FINISHED_KEY]))
    t = demo_gel.make_data(data / "gel", seed=1)
    out["gel"] = _finished(home, data / "gel", "Genotyping gel", demo_gel.steps(t))
    make_mplex(data / "mplex", seed=1, fmt="xponent", plate="Plate1")
    out["multiplex"] = _finished(home, data / "mplex", demo_multiplex.TITLE, demo_multiplex._finished_steps("Plate1_xponent"))
    yield {"home": home, **out}
    bench.forget()


def _step(doc, op):
    return next(s for s in doc["steps"] if s["op"] == op)


def test_steps_are_named_in_bench_words(runs):
    doc = bench.steps(runs["calcium"])
    names = [s["name"] for s in doc["steps"]]
    assert names[:5] == ["Load the movies", "Correct motion", "Find the cells", "Measure the traces", "Detect events"]
    rois = _step(doc, "calcium_detect_rois")
    assert "cells" in rois["summary"] and rois["figures"] and rois["params"]
    ev = _step(doc, "calcium_events")
    p = next(x for x in ev["params"] if x["key"] == "threshold_mad")
    assert p["name"] == "Event threshold" and p["unit"] == "robust SD" and p["value"] == 3.0 and p["adjustable"]
    assert p["min"] == 1 and p["max"] == 10 and p["does"]
    assert not any(s["op"] in ("read_file", "verify", "finish", "acknowledge") for s in doc["steps"])
    assert doc["steps"][-1]["op"] == "output"              # tables are written once, at the end


def test_a_repeated_step_shows_once_with_what_differed(runs):
    doc = bench.steps(runs["flow"])
    tr = [s for s in doc["steps"] if s["op"] == "flow_set_transform"]
    assert len(tr) == 1 and tr[0]["ran"] == 2
    assert tr[0]["ran_words"] == "ran twice: FITC-A, then PE-A"
    cof = next(p for p in tr[0]["params"] if p["key"] == "cofactor")
    assert cof["adjustable"] and cof["value"] == 150           # the same in both runs: one value changes both
    gate = _step(doc, "flow_gate")
    assert gate["population"] == "CD4" and gate["params"][0]["key"] == "cut:CD4" and gate["params"][0]["value"] == 2.8


PREVIEW_CASES = [
    ("flow", "flow_gate", {"cut:CD4": 4.0}),
    ("elisa", "elisa_analyze", {"dilution": 4}),
    ("calcium", "calcium_events", {"threshold_mad": 2.0}),
    ("scrna", "scrna_process", {"resolution": 2.0}),
    ("survival", "tumour_tgi", {"day": 10}),
    ("gel", "gel_genotype", {"tolerance_pct": 3}),
    ("multiplex", "multiplex_analyze", {"model": "5pl"}),
]


@pytest.mark.parametrize("assay,op,params", PREVIEW_CASES, ids=[c[0] for c in PREVIEW_CASES])
def test_dry_run_gives_the_numbers_of_the_version_apply_makes(runs, tmp_path, assay, op, params):
    rd = runs[assay]
    doc = bench.steps(rd)
    st = _step(doc, op)
    files_before = sorted(p.name for p in rd.iterdir())
    pv = bench.preview(rd, st["id"], params)
    assert sorted(p.name for p in rd.iterdir()) == files_before          # nothing written to the run
    assert pv["errors"] == [] and not pv["cached"]
    assert pv["key_numbers"] or pv["cited"] or pv["tests"]
    again = bench.preview(rd, st["id"], params)
    assert again["cached"] and again["key_numbers"] == pv["key_numbers"]
    changes = bench.changes_for(rd, st["id"], params)
    out = tmp_path / "v2"
    meta = revise.regate(rd, out, changes, allow_env_change=True)
    assert meta["finished"], meta["reason"]
    after = ArtifactStore.load(out).items
    checked = 0
    for k in pv["key_numbers"]:
        for row in k["rows"]:
            a = after.get(row["id"])
            want = a.value if a is not None and a.kind == "number" else (a.value if a is not None else None)
            if isinstance(want, float) and math.isnan(want):
                want = None
            assert row["after"] == want, (row["id"], row["after"], want)
            checked += 1
    for c in pv["cited"] + pv["tests"]:
        a = after.get(c["id"])
        if a is not None and a.kind == "number":
            v = None if math.isnan(a.value) else a.value
            assert c["after"] == v, (c["id"], c["after"], v)
            checked += 1
    assert checked
    assert any(r["changed"] for r in pv["cited"] + pv["tests"]) or any(
        x["before"] != x["after"] for k in pv["key_numbers"] for x in k["rows"])


def test_a_second_change_of_a_step_resumes_from_its_saved_state(runs, tmp_path):
    rd = runs["calcium"]
    st = _step(bench.steps(rd), "calcium_events")
    bench.preview(rd, st["id"], {"threshold_mad": 2.5})             # saves the state before the step
    t0 = time.time()
    pv = bench.preview(rd, st["id"], {"threshold_mad": 6.0})
    assert pv["resumed_at"] == st["indices"][0] and pv["resumed_step"] == "Detect events"
    meta = revise.regate(rd, tmp_path / "v", bench.changes_for(rd, st["id"], {"threshold_mad": 6.0}),
                         allow_env_change=True)
    after = ArtifactStore.load(tmp_path / "v").items
    for k in pv["key_numbers"]:
        for row in k["rows"]:
            assert row["after"] == after[row["id"]].value
    assert meta["finished"]
    assert time.time() - t0 < 120


def test_changes_are_checked_against_the_registry(runs):
    rd = runs["calcium"]
    st = _step(bench.steps(rd), "calcium_events")
    with pytest.raises(bench.BenchError, match="between 1 and 10"):
        bench.changes_for(rd, st["id"], {"threshold_mad": 50})
    with pytest.raises(bench.BenchError, match="no parameter"):
        bench.changes_for(rd, st["id"], {"bogus": 1})
    with pytest.raises(bench.BenchError, match="nothing changed"):
        bench.changes_for(rd, st["id"], {"threshold_mad": 3.0})
    ch = bench.changes_for(rd, st["id"], {"threshold_mad": "4"})
    assert ch[0]["calls"] == {str(st["indices"][0]): {"threshold_mad": 4.0}}
    assert "Event threshold 3 → 4 robust SD" in ch[0]["text"].replace("event threshold", "Event threshold")


# ------------------------------------------------------------------ suggestions
def test_model_suggestions_are_validated_and_bad_ones_dropped(runs):
    rd = runs["calcium"]
    doc = bench.steps(rd)
    ev, rois = _step(doc, "calcium_events"), _step(doc, "calcium_detect_rois")
    reply = json.dumps({"suggestions": [
        {"step": ev["id"], "changes": {"threshold_mad": 40}, "reason": "way too high"},               # out of range
        {"step": "s99", "changes": {"threshold_mad": 4}, "reason": "no such step"},
        {"step": rois["id"], "changes": {"images": ["x"]}, "reason": "not adjustable"},
        {"step": ev["id"], "changes": {"threshold_mad": 4.5, "min_duration_s": 0.3}, "reason": "fewer noise events"}],
        "answer": "Raise the event threshold."})
    seen = {}

    def ask(prompt):
        seen["prompt"] = prompt
        return "Here you go:\n```json\n" + reply + "\n```"
    out = bench_suggest.suggest(rd, "the events look too many", ev["id"], ask)
    assert out["via"] == "model" and len(out["suggestions"]) == 1
    s = out["suggestions"][0]
    assert s["step"] == ev["id"] and s["changes"] == {"threshold_mad": 4.5, "min_duration_s": 0.3}
    assert s["words"]["threshold_mad"] == "Event threshold: 3 → 4.5 robust SD"
    reasons = " | ".join(d["reason"] for d in out["dropped"])
    assert "between 1 and 10" in reasons and "no step" in reasons and "cannot be changed" in reasons
    # the model was given the steps with ranges and descriptions, and the scientist's words
    assert "Event threshold" in seen["prompt"] and '"max": 10' in seen["prompt"]
    assert "the events look too many" in seen["prompt"] and "threshold_mad" in seen["prompt"]


def test_without_a_model_the_registry_goals_suggest(runs):
    rd = runs["calcium"]
    out = bench_suggest.suggest(rd, "the events look too many", None, None)
    s = out["suggestions"][0]
    assert s["name"] == "Detect events" and s["changes"]["threshold_mad"] > 3 and s["reason"]
    assert not out["apply"]
    assert bench_suggest.suggest(rd, "fewer false events, change it for me", None, None)["apply"]
    broken = bench_suggest.suggest(rd, "the events look too many", None, lambda p: "I cannot help")
    assert broken["via"] == "rules" and broken["suggestions"] and broken["note"]
    nothing = bench_suggest.suggest(rd, "the weather is nice", None, None)
    assert nothing["suggestions"] == [] and nothing["answer"]


# ------------------------------------------------------------------ routes
def test_bench_routes_preview_suggest_and_apply(runs):
    home = runs["home"]
    app = create_app(home, AgentConfig(max_turns=20))
    app.state.bench_assistant = "rules"
    c = TestClient(app)
    jid = runs["calcium"].name
    d = c.get(f"/api/runs/{jid}/bench")
    assert d.status_code == 200, d.text
    ev = next(s for s in d.json()["steps"] if s["op"] == "calcium_events")
    r = c.post(f"/api/runs/{jid}/bench/preview", json={"step": ev["id"], "params": {"threshold_mad": 7}, "wait_s": 0})
    assert r.status_code == 200, r.text
    body = r.json()
    for _ in range(600):
        if "pending" not in body:
            break
        assert set(body["progress"]) == {"done", "total", "step"}
        time.sleep(0.1)
        body = c.get(f"/api/runs/{jid}/bench/preview/{body['pending']}").json()
    assert "figures" in body, body
    assert body["figures"] and body["key_numbers"][0]["label"] == "events"
    fig = next(f for f in body["figures"] if f["after"])
    assert c.get(f"/api/runs/{jid}/bench/files/{fig['after']}").status_code == 200
    assert c.get(f"/api/runs/{jid}/bench/files/../../etc/passwd").status_code == 404
    bad = c.post(f"/api/runs/{jid}/bench/preview", json={"step": ev["id"], "params": {"threshold_mad": 99}})
    assert bad.status_code == 409 and "between 1 and 10" in bad.json()["detail"]
    s = c.post(f"/api/runs/{jid}/bench/suggest", json={"text": "the events look too many", "step": ev["id"]}).json()
    assert s["suggestions"][0]["step"] == ev["id"] and "preview" in s and s["note"]
    a = c.post(f"/api/runs/{jid}/bench/apply", json={"step": ev["id"], "params": {"threshold_mad": 7},
                                                     "allow_env_change": True})
    assert a.status_code == 200, a.text
    nid = a.json()["id"]
    for _ in range(600):
        st = c.get(f"/api/runs/{nid}").json()
        if st["status"] in ("finished", "error", "stopped"):
            break
        time.sleep(0.2)
    assert st["status"] == "finished" and st["parent"] == jid
    meta = json.loads((home / "runs" / nid / "meta.json").read_text())
    assert meta["mode"] == "regate" and meta["changes"][0]["kind"] == "bench_args" and not meta["errors"]
    assert "Detect events: event threshold 3 → 7 robust SD" in (home / "runs" / nid / "report.md").read_text()
    # the new version's own steps show the new value, and can be adjusted again
    ev2 = next(s for s in c.get(f"/api/runs/{nid}/bench").json()["steps"] if s["op"] == "calcium_events")
    assert next(p for p in ev2["params"] if p["key"] == "threshold_mad")["value"] == 7
    shutil.rmtree(home / "runs" / nid, ignore_errors=True)
