"""Phase 2 of the redesign: versions and undo, history, the Labeling and Plan checkpoints, the stored-results rule for
charts made from chat, the statistics choice, and provider detection (REDESIGN §3-4)."""

import hashlib
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from benchanalyst import edits, figspec, providers, stats
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.web import create_app
from conftest import ScriptedClient
from test_agent import PANEL, _steps

REPORT = ("T cells were [[flow/metric/pct_t_of_live/s1]], [[flow/metric/pct_t_of_live/s2]] and "
          "[[flow/metric/pct_t_of_live/s3]] of live cells.")


def _wait(c, jid, until=("finished", "stopped", "error"), field="status", t=60):
    t0 = time.time()
    while time.time() - t0 < t:
        st = c.get(f"/api/runs/{jid}").json()
        if st[field] in until if field == "status" else st[field]:
            return st
        time.sleep(0.05)
    return st


def _wait_edit(c, key, t=60):
    t0 = time.time()
    while time.time() - t0 < t:
        s = c.get(f"/api/analyses/{key}/edit").json()
        if s["current"] is None and s["last"] is not None and not s["queue"]:
            return s["last"]
        if s["current"] and s["current"]["status"] == "waiting":
            return s["current"]
        time.sleep(0.05)
    raise AssertionError(f"edit did not finish: {s}")


def _tree_digest(p):
    """Every file of a run folder with its content hash (to show a folder was not rewritten). final_figures/ is left
    out: the Figures stage draws it there on request, as before the redesign."""
    return {str(f.relative_to(p)): hashlib.sha1(f.read_bytes()).hexdigest() for f in sorted(Path(p).rglob("*"))
            if f.is_file() and not str(f.relative_to(p)).startswith("final_figures")}


@pytest.fixture
def finished(flow_dir, tmp_path):
    client = ScriptedClient(_steps(REPORT))
    app = create_app(tmp_path / "home", AgentConfig(max_turns=30), client_factory=lambda: client)
    c = TestClient(app)
    jid = c.post("/api/runs/local", json={"paths": [str(flow_dir.path)], "title": "Blood T cells"}).json()["id"]
    st = _wait(c, jid)
    assert st["status"] == "finished", (st["meta"], [x for x in st["steps"] if x["error"]])
    key = c.get(f"/api/runs/{jid}/analysis").json()["key"]
    return SimpleNamespace(c=c, jid=jid, key=key, client=client, home=tmp_path / "home")


# ------------------------------------------------------------------ the test chosen from the labels
def test_choose_design_from_labels():
    two = {f"a{i}": {"group": "WT"} for i in range(3)} | {f"b{i}": {"group": "KO"} for i in range(3)}
    r = stats.choose_design(two)
    assert r["design"] == "two_group" and "Welch" in r["sentence"] and r["test"] == "Welch's t-test"
    three = two | {f"c{i}": {"group": "HET"} for i in range(3)}
    assert stats.choose_design(three)["design"] == "multi_group"
    paired = {f"pre{i}": {"group": "pre", "pair": f"m{i}"} for i in range(3)} | \
        {f"post{i}": {"group": "post", "pair": f"m{i}"} for i in range(3)}
    assert stats.choose_design(paired)["design"] == "paired"
    # controls and technical replicates are not compared; nothing labeled -> no test
    ctl = two | {"u": {"group": "unstained", "control": "unstained"}, "t": {"group": "HET", "replicate": "technical"}}
    assert stats.choose_design(ctl)["groups"] == ["KO", "WT"]
    assert stats.choose_design({"a": {"group": ""}})["design"] is None
    o = stats.choose_design(two, override="multi_group")
    assert o["design"] == "multi_group" and o["overridden"] and "You chose" in o["sentence"]
    assert "fewer than 3" in stats.choose_design({"a": {"group": "x"}, "b": {"group": "y"}})["sentence"]


# ------------------------------------------------------------------ the stored-results rule (§4.5)
def test_figure_specs_reference_stored_results_only(finished):
    rd = finished.home / "runs" / finished.jid
    store = ArtifactStore.load(rd)
    ok = {"id": "c", "chart": "bar", "series": [{"label": "T", "key": "flow/metric/pct_t_of_live/{sample}"}]}
    assert figspec.validate({"panels": [ok]}, store)
    missing = {"id": "c", "chart": "pie", "series": [{"label": "T-", "key": "flow/metric/pct_tneg_of_live/{sample}"}],
               "samples": ["s1", "s2", "s3"]}
    with pytest.raises(figspec.NotStored) as e:
        figspec.validate({"panels": [missing]}, store)
    assert "flow/metric/pct_tneg_of_live/s1" in e.value.missing
    # numbers typed into a spec are refused outright, whatever they are
    for bad in ({**ok, "values": {"s1": 30}}, {**ok, "series": [{"label": "T", "key": "flow/metric/pct_t_of_live/{sample}",
                                                                "value": 3}]}):
        with pytest.raises(figspec.BadSpec):
            figspec.validate({"panels": [bad]}, store)
    out = figspec.render_panel(ok, rd, finished.home / "panels")
    assert (finished.home / "panels" / out["files"]["svg"]).exists() and "flow/metric/pct_t_of_live" in out["legend"]
    # the request for a number that is not stored becomes an Analysis step proposal, not a chart
    ctx = {"run_dir": rd, "catalog": figspec.catalog(rd), "recipe": json.loads((rd / "recipe.json").read_text()),
           "store": store, "excluded": set(), "figure": {}, "shown_letters": ["a", "b"]}
    plan = edits.interpret("Make a pie chart of T vs T- per sample", ctx)
    assert plan["kind"] == "propose_step" and plan["proposal"]["calls"][1]["tool"] == "flow_metric"
    assert plan["panel"]["letter"] == "c"
    plan = edits.interpret("Make a bar chart of T cells per sample", ctx)
    assert plan["kind"] == "figure_panel" and plan["panel"]["series"][0]["key"] == "flow/metric/pct_t_of_live/{sample}"
    assert plan["suggest"]["label"] == "Show dots + mean"           # n < 10: dots + mean suggested, bar still drawn
    ctx["figure"] = {"panels": [plan["panel"]]}
    again = edits.interpret("Make panel c a stacked bar", ctx)
    assert again["kind"] == "panel_chart" and again["chart"] == "stacked"
    style = edits.interpret("Use the Nature style with SEM error bars", ctx)
    assert style["kind"] == "figure_style" and style["style"]["error"] == "sem" and style["style"]["width_mm"] == 89
    thr = edits.interpret("Set the T cut to 600", ctx)
    assert thr["kind"] == "threshold" and thr["changes"] == [{"gate": "T", "channel": "CD3", "threshold": 600.0}]


def test_classify_question_or_change():
    assert edits.classify("Why is there no p-value?") == "question"
    assert edits.classify("What was the T-cell cut in s2") == "question"
    assert edits.classify("Make a pie chart of CD4+ vs CD4- per sample") == "change"
    assert edits.classify("Use the Nature style for the figures") == "change"
    assert edits.classify("grayscale colours please") == "change"


# ------------------------------------------------------------------ versions, undo, history (§4.4)
def test_change_request_makes_version_undo_restore_history(finished):
    c, key, jid = finished.c, finished.key, finished.jid
    run = finished.home / "runs" / jid
    v = c.get(f"/api/analyses/{key}/versions").json()
    assert [x["n"] for x in v["versions"]] == [1] and v["current"] == 1 and v["run"] == jid
    assert not v["can_undo"]
    before = _tree_digest(run)
    r = c.post(f"/api/analyses/{key}/turns", json={"text": "Use grayscale colours", "stage": "results"}).json()
    assert r["queued"] == 0
    last = _wait_edit(c, key)
    assert last["status"] == "done" and last["kind"] == "figure_style", last
    assert [s["state"] for s in last["steps"]] == ["done"] * 4
    v = c.get(f"/api/analyses/{key}/versions").json()
    assert v["current"] == 2 and v["can_undo"] and v["versions"][1]["parent"] == 1
    full = c.get(f"/api/analyses/{key}/versions/2").json()
    assert full["figure"]["style"]["palette"] == "grayscale" and full["run"] == jid
    assert c.get(f"/api/analyses/{key}/figure").json()["style"]["palette"] == "grayscale"
    h = c.get(f"/api/analyses/{key}/history").json()["turns"]
    assert h[-1]["words"] == "Use grayscale colours" and h[-1]["kind"] == "change" and h[-1]["version"] == 2
    assert h[-1]["changes"][0]["label"] == "Figures · style"
    # undo moves the pointer back; nothing is deleted; restore moves it forward again
    assert c.post(f"/api/analyses/{key}/undo").json() == {"current": 1, "run": jid}
    assert c.get(f"/api/analyses/{key}/figure").json()["version"] == 1
    d = Path(c.get(f"/api/analyses/{key}/versions").json()["folder"])
    assert (d / "versions" / "2" / "figure.json").exists()
    assert c.post(f"/api/analyses/{key}/restore", json={"n": 2}).json()["current"] == 2
    kinds = [t["kind"] for t in c.get(f"/api/analyses/{key}/history").json()["turns"]]
    assert kinds[-2:] == ["undo", "restore"]
    # the run folder was not rewritten by any of it (final_figures is drawn on request, as before)
    assert _tree_digest(run) == before
    with pytest.raises(Exception):
        c.post(f"/api/analyses/{key}/undo")
        c.post(f"/api/analyses/{key}/undo")
        c.post(f"/api/analyses/{key}/undo").raise_for_status()


def test_question_is_answer_only(finished):
    c, key = finished.c, finished.key
    exp = c.get(f"/api/runs/{finished.jid}").json()["meta"]["kb_experiment"]
    finished.client.steps += [[("kb_search", {"entity": "CD3", "experiment": exp})],
                              [("answer", {"text": f"s1 had [[kb:{exp}/flow/metric/pct_t_of_live/s1]] T cells."})]]
    c.post(f"/api/analyses/{key}/turns", json={"text": "Why is s1 lower than s3?", "stage": "results"})
    last = _wait_edit(c, key)
    assert last["kind"] == "question" and last["result"]["answer_html"] and last["result"]["version"] is None
    v = c.get(f"/api/analyses/{key}/versions").json()
    assert len(v["versions"]) == 1
    t = c.get(f"/api/analyses/{key}/history").json()["turns"][-1]
    assert t["kind"] == "question" and t["changes"] == []


def test_threshold_edit_is_a_new_version_without_the_model(finished):
    c, key, jid = finished.c, finished.key, finished.jid
    before = _tree_digest(finished.home / "runs" / jid)
    n_model = finished.client.n
    c.post(f"/api/analyses/{key}/turns", json={"text": "Set the T cut to 600", "stage": "analysis"})
    last = _wait_edit(c, key)
    assert last["status"] == "done" and last["kind"] == "threshold", last
    v = c.get(f"/api/analyses/{key}/versions").json()
    new = v["run"]
    assert new != jid and v["current"] == 2 and finished.client.n == n_model      # no model call
    st = c.get(f"/api/runs/{new}").json()
    assert st["meta"]["changes"][0]["threshold"] == 600 and st["parent"] == jid
    assert _tree_digest(finished.home / "runs" / jid) == before
    # undo goes back to the first run; the new run folder stays
    assert c.post(f"/api/analyses/{key}/undo").json()["run"] == jid
    assert (finished.home / "runs" / new / "report.md").exists()


def test_chart_of_missing_numbers_proposes_a_step_then_draws(finished):
    c, key = finished.c, finished.key
    c.post(f"/api/analyses/{key}/turns", json={"text": "Make a pie chart of T vs T- per sample", "stage": "results"})
    cur = _wait_edit(c, key)
    assert cur["status"] == "waiting" and cur["proposal"]["calls"], cur
    assert len(c.get(f"/api/analyses/{key}/versions").json()["versions"]) == 1      # nothing drawn yet
    c.post(f"/api/analyses/{key}/edit/confirm", json={"accept": True})
    last = _wait_edit(c, key)
    assert last["status"] == "done", last
    v = c.get(f"/api/analyses/{key}/versions").json()
    new_run = v["run"]
    store = ArtifactStore.load(finished.home / "runs" / new_run)
    assert store.get("flow/metric/pct_tneg_of_live/s1") is not None
    fig = c.get(f"/api/analyses/{key}/figure").json()
    assert fig["panels"][0]["letter"] == "c" and fig["panels"][0]["chart"] == "pie"
    assert c.get(fig["panels"][0]["url"]).status_code == 200
    spec = c.get(f"/api/analyses/{key}/versions/{v['current']}").json()["figure"]
    assert all("key" in s and "value" not in s for s in spec["panels"][0]["series"])
    t = c.get(f"/api/analyses/{key}/history").json()["turns"][-1]
    assert t["suggest"]["label"] == "Make it a stacked bar"
    # declining a proposal changes nothing
    c.post(f"/api/analyses/{key}/turns", json={"text": "Make a pie chart of B vs B- per sample", "stage": "results"})
    cur = _wait_edit(c, key)
    if cur["status"] == "waiting":
        n = len(c.get(f"/api/analyses/{key}/versions").json()["versions"])
        c.post(f"/api/analyses/{key}/edit/confirm", json={"accept": False})
        assert _wait_edit(c, key)["result"]["version"] is None
        assert len(c.get(f"/api/analyses/{key}/versions").json()["versions"]) == n


def test_labels_edit_rerun_records_groups_and_runs_the_test(finished):
    c, key, jid = finished.c, finished.key, finished.jid
    lab = c.get(f"/api/runs/{jid}/labels").json()
    assert set(lab["labels"]) == {"s1", "s2", "s3"} and lab["statistics"]["design"] is None
    labels = {"s1": {"group": "WT"}, "s2": {"group": "KO"}, "s3": {"group": "KO"}}
    r = c.put(f"/api/analyses/{key}/labels", json={"labels": labels}).json()
    assert r["statistics"]["design"] == "two_group"
    v = c.get(f"/api/analyses/{key}/versions/{r['version']}").json()
    assert v["stale"] == ["analysis", "results", "figures"] and v["labels"]["s2"]["group"] == "KO"
    r = c.put(f"/api/analyses/{key}/labels", json={"labels": labels, "rerun": True}).json()
    last = _wait_edit(c, key)
    assert last["status"] == "done", last
    new = c.get(f"/api/analyses/{key}/versions").json()["run"]
    rec = json.loads((finished.home / "runs" / new / "recipe.json").read_text())
    assert rec["conditions"]["s2"]["group"] == "KO"
    res = c.get(f"/api/runs/{new}/results").json()
    assert res["cards"] and res["cards"][1]["color"] == res["cards"][2]["color"] != res["cards"][0]["color"]
    st = ArtifactStore.load(finished.home / "runs" / new)
    assert st.get("stats/pct_t_of_live/test") is not None               # the chosen test ran (n < 3: not tested)


# ------------------------------------------------------------------ the checkpoints of an interactive run
def _checkpoint_steps(report):
    labels = {"s1": {"group": "WT"}, "s2": {"group": "KO"}, "s3": {"group": "KO"}}
    plan = [{"tool": "flow_gate", "args": {"name": "dead", "parent": "root",
                                           "rules": [{"channel": "PI", "op": ">", "threshold": "auto"}]},
             "title": "Dead cells", "param": "PI > auto"},
            {"tool": "flow_combine", "args": {"name": "live", "include": ["root"], "exclude": ["dead"]},
             "title": "Live cells", "param": "all − dead"},
            {"tool": "flow_gate", "args": {"name": "T", "parent": "live",
                                           "rules": [{"channel": "CD3", "op": ">", "threshold": 400}]},
             "title": "T cells", "param": "CD3 > 400"},
            {"tool": "flow_metric", "args": {"name": "pct_t_of_live", "numerator": "T", "denominator": "live"},
             "title": "% of live", "param": "T / live"}]
    return [
        [("read_file", {"name": "task.md"})],
        [("flow_load", {}), ("flow_declare_panel", {"panel": PANEL})],
        [("flow_gate", {"name": "dead", "parent": "root", "rules": [{"channel": "PI", "op": ">", "threshold": "auto"}]})],
        [("propose_labels", {"samples": labels, "note": "Groups from the sheet"})],
        [("flow_metric", {"name": "x", "numerator": "root", "denominator": "root"})],
        [("flow_channel_summary", {"channel": "CD3"})],
        [("propose_plan", {"steps": plan})],
        [("flow_gate", plan[0]["args"])], [("flow_combine", plan[1]["args"])],
        [("flow_gate", {"name": "T", "parent": "live", "rules": [{"channel": "CD3", "op": ">", "threshold": 400}]})],
        [("flow_metric", plan[3]["args"])],
        [("compare_groups", {"name": "t", "value_id": "flow/metric/pct_t_of_live/{sample}", "group_field": "genotype",
                             "design": "multi_group"})],
        [("write_metrics_csv", {"filename": "summary.csv", "columns": {"pct_t_of_live": "pct_t_of_live"}})],
        [("verify", {})],
        lambda m: [("acknowledge", {"key": f["key"], "handling": "reported per sample"})
                   for f in json.loads(m[-1]["content"]).get("open_findings", [])] or [("flow_tree", {})],
        [("finish", {"report": report})],
    ]


def test_labeling_and_plan_checkpoints(flow_dir, tmp_path):
    client = ScriptedClient(_checkpoint_steps(REPORT))
    app = create_app(tmp_path / "home", AgentConfig(max_turns=30), client_factory=lambda: client)
    c = TestClient(app)
    jid = c.post("/api/runs/local", json={"paths": [str(flow_dir.path)], "title": "checkpoints",
                                          "checkpoints": True}).json()["id"]
    st = _wait(c, jid, until=None, field="review")
    assert st["review"]["kind"] == "labels_sheet" and st["review"]["samples"]["s2"]["group"] == "KO"
    assert st["review"]["choice"]["design"] == "two_group"
    assert c.get(f"/api/runs/{jid}/labels").json()["waiting"]
    # the scientist changes s1's group; nothing was computed before the labels
    traj = (tmp_path / "home" / "runs" / jid / "trajectory.jsonl").read_text()
    assert "Labeling checkpoint first" in traj
    labels = {"s1": {"group": "KO"}, "s2": {"group": "WT"}, "s3": {"group": "WT"}}
    c.post(f"/api/runs/{jid}/review", json={"decision": "adjust", "labels": labels})
    t0 = time.time()
    while time.time() - t0 < 30:
        st = c.get(f"/api/runs/{jid}").json()
        if (st["review"] or {}).get("kind") == "plan":
            break
        time.sleep(0.05)
    assert st["review"]["kind"] == "plan" and len(st["review"]["steps"]) == 4
    traj = (tmp_path / "home" / "runs" / jid / "trajectory.jsonl").read_text()
    assert "Plan checkpoint first" in traj                    # flow_metric refused while planning
    steps = st["review"]["steps"]
    steps[2]["args"]["rules"][0]["threshold"] = 520.0          # the CD3 cut edited in place
    steps[2]["param"] = "CD3 > 520"
    c.post(f"/api/runs/{jid}/review", json={"decision": "adjust", "steps": steps, "statistics": {"design": "two_group"}})
    st = _wait(c, jid)
    assert st["status"] == "finished", (st["meta"], [x for x in st["steps"] if x["error"]])
    out = tmp_path / "home" / "runs" / jid
    rec = json.loads((out / "recipe.json").read_text())
    t_gate = next(o for o in rec["flow"]["ops"] if o.get("name") == "T")
    assert t_gate["rules"][0]["threshold"] == 520.0             # the confirmed parameter, not the agent's 400
    assert rec["conditions"]["s1"]["group"] == "KO"
    assert json.loads((out / "labels.json").read_text())["samples"]["s1"]["group"] == "KO"
    plan = json.loads((out / "plan.json").read_text())
    assert plan["statistics"]["design"] == "two_group"
    test = ArtifactStore.load(out).get("stats/t/test")
    assert test is not None and test.provenance["design"] == "two_group"   # the confirmed test, not multi_group
    # a new version without the model applies the confirmed labels and plan again
    key = c.get(f"/api/runs/{jid}/analysis").json()["key"]
    c.post(f"/api/analyses/{key}/turns", json={"text": "Set the T cut to 610", "stage": "analysis"})
    assert _wait_edit(c, key)["status"] == "done"
    new = c.get(f"/api/analyses/{key}/versions").json()["run"]
    rec2 = json.loads((tmp_path / "home" / "runs" / new / "recipe.json").read_text())
    assert rec2["conditions"]["s1"]["group"] == "KO"
    assert next(o for o in rec2["flow"]["ops"] if o.get("name") == "T")["rules"][0]["threshold"] == 610


def test_batch_runs_have_no_checkpoints(flow_dir, tmp_path):
    from benchanalyst import tools as T
    names = {s["function"]["name"] for s in T.schemas(interactive=False)}
    assert not names & {"propose_labels", "propose_plan"}
    names = {s["function"]["name"] for s in T.schemas(interactive=True)}
    assert not names & {"propose_labels", "propose_plan"}
    names = {s["function"]["name"] for s in T.schemas(interactive=True, checkpoints=True)}
    assert {"propose_labels", "propose_plan"} <= names


# ------------------------------------------------------------------ providers (§4.2)
def test_provider_detection_with_mocked_clis(monkeypatch):
    calls = []

    def which(name):
        return {"claude": "/usr/local/bin/claude", "codex": "/usr/local/bin/codex"}.get(name)

    def run(cmd, **kw):
        calls.append(cmd)
        if cmd[1:] == ["auth", "status", "--json"]:
            return SimpleNamespace(returncode=0, stdout=json.dumps({"loggedIn": True, "authMethod": "claude.ai"}), stderr="")
        if cmd[1:] == ["login", "status"]:
            return SimpleNamespace(returncode=1, stdout="Not logged in", stderr="")
        raise AssertionError(cmd)
    monkeypatch.setattr(providers.shutil, "which", which)
    monkeypatch.setattr(providers.subprocess, "run", run)
    cfg = AgentConfig(base_url="http://127.0.0.1:31800/v1", model="qwen")
    got = {p["id"]: p for p in providers.detect(cfg)}
    assert got["local"]["status"] == "ready" and got["local"]["port"] == 31800 and not got["local"]["leaves_computer"]
    assert got["claude"]["status"] == "ready" and got["claude"]["leaves_computer"]
    assert got["codex"]["status"] == "signed_out" and got["codex"]["can_sign_in"]
    assert "leaves this computer" in got["codex"]["note"]
    monkeypatch.setattr(providers.shutil, "which", lambda name: None)
    got = {p["id"]: p for p in providers.detect(AgentConfig(base_url="http://127.0.0.1:30000/v1"))}
    assert got["claude"]["status"] == got["codex"]["status"] == "unreachable"
    assert got["local"]["status"] == "unreachable" and "Refused" in got["local"]["detail"]   # port 30000


def test_providers_api_and_no_keys(monkeypatch, tmp_path):
    monkeypatch.setattr(providers.shutil, "which", lambda name: None)
    c = TestClient(create_app(tmp_path / "home", AgentConfig()))
    d = c.get("/api/providers").json()
    assert d["current"] == "local" and [p["id"] for p in d["providers"]] == ["local", "claude", "codex"]
    assert "key" not in json.dumps(d).lower().replace("keys", "")
    assert c.put("/api/config", json={"provider": "claude"}).json()["provider"] == "claude"
    assert c.put("/api/config", json={"provider": "gpt"}).status_code == 400
    assert c.post("/api/providers/codex/sign-in").status_code == 400          # not installed here


def test_cli_client_speaks_the_tool_envelope():
    seen = []

    def runner(prompt):
        seen.append(prompt)
        return 'Sure.\n```json\n{"content": "loading", "tool_calls": [{"name": "flow_load", "arguments": {}}]}\n```'
    cl = providers.CLIChatClient("claude", runner=runner)
    r = cl.chat.completions.create(model="x", messages=[{"role": "user", "content": "go"}],
                                   tools=[{"function": {"name": "flow_load", "description": "load",
                                                        "parameters": {"properties": {}}}}])
    m = r.choices[0].message
    assert m.content == "loading" and m.tool_calls[0].function.name == "flow_load"
    assert "flow_load" in seen[0] and "[user] go" in seen[0]


def test_a_plan_step_applies_only_to_its_own_table_call():
    """Two write-table steps in a confirmed plan (cell_labels.csv, proportions.csv) are different steps: matching on
    the tool alone made the first rewrite every later table call into cell_labels.csv (a real scRNA run looped 48
    times trying to write proportions.csv)."""
    from benchanalyst.tools_checkpoints import apply_plan
    plan = {"steps": [
        {"id": "w1", "tool": "scrna_write_table", "title": "Write cell_labels.csv", "param": "cell_id, cell_type",
         "args": {"filename": "cell_labels.csv", "what": "labels", "columns": ["cell_id", "cell_type"]}},
        {"id": "w2", "tool": "scrna_write_table", "title": "Write proportions.csv", "param": "donor_id, cell_type",
         "args": {"filename": "proportions.csv", "what": "proportions",
                  "columns": {"donor_id": "sample", "cell_type": "cell_type", "pct_of_cells": "pct_of_cells"}}}]}
    args, note = apply_plan(plan, "scrna_write_table", {"filename": "proportions.csv", "what": "proportions"})
    assert args["filename"] == "proportions.csv" and args["what"] == "proportions" and "donor_id" in args["columns"]
    args, _ = apply_plan(plan, "scrna_write_table", {"filename": "cell_labels.csv", "what": "labels"})
    assert args["filename"] == "cell_labels.csv" and args["columns"] == ["cell_id", "cell_type"]
    args, note = apply_plan(plan, "scrna_write_table", {"filename": "markers.csv", "what": "markers"})
    assert args == {"filename": "markers.csv", "what": "markers"} and note is None


def test_unknown_arguments_name_the_ones_the_tool_takes(tmp_path):
    from benchanalyst import tools as T
    ws = T.Workspace(tmp_path, tmp_path / "out")
    out, err = T.execute(ws, "scrna_write_table", {"filename": "p.csv", "what": "proportions", "sample_key": "donor"})
    assert err and "takes only: filename, what, result, format, columns" in out
