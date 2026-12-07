"""The workflow editor (workflows.apply_edit / Workflows.edit, web_workflows.py) and "save this setup as a workflow"
(web_setup.py): each edit checked on the server (steps moved, reworded, left out, with a step a replay needs kept and
the reason said; parameter defaults within their kinds and ranges; the default question; sheet columns; the figure
page replaced or removed), every save a history entry that can be restored, duplicate and delete, a step-less setup
whose first run offers to fill its steps, guided runs and replays that follow the edits, and old files still loading."""

import json
import shutil
import time

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from benchanalyst import keep
from benchanalyst import workflows as W
from benchanalyst.agent import AgentConfig
from benchanalyst.web import create_app
from conftest import ScriptedClient
from test_agent import _steps
from test_phase2 import REPORT, _wait, finished  # noqa: F401 - the finished-analysis fixture


@pytest.fixture
def saved(finished):  # noqa: F811
    """A flow analysis saved as the workflow "Blood T cells"."""
    c = finished.c
    wf = c.post("/api/workflows", json={"run": finished.jid, "name": "Blood T cells"}).json()
    finished.slug = wf["slug"]
    finished.wf = wf
    return finished


def _idx(wf, word):
    return next(i for i, s in enumerate(wf["steps"]) if word in s)


def _put(c, slug, **changes):
    return c.put(f"/api/workflows/{slug}", json={"changes": changes})


# ------------------------------------------------------------------ steps
def test_steps_are_tied_to_the_recipe_and_old_files_still_load(tmp_path):
    d = tmp_path / "home" / "workflows"
    d.mkdir(parents=True)
    rec = {"flow": {"ops": [{"op": "declare_panel", "panel": {"FL3-H": "PI"}},
                            {"op": "gate", "name": "dead", "parent": "root",
                             "rules": [{"channel": "PI", "op": ">", "threshold": 300}]}]}}
    steps = ["Declare the panel: FL3-H = PI", "Gate dead inside root: PI > 300"]
    (d / "v1.json").write_text(json.dumps({"version": 1, "name": "One", "slug": "v1", "assays": ["flow"],
                                           "steps": steps, "recipe": rec, "parameters": [], "created": 1.0}))
    (d / "v2.json").write_text(json.dumps({"version": 2, "name": "Two", "slug": "v2", "assays": ["flow"],
                                           "steps": ["a typed step"], "recipe": rec, "parameters": [],
                                           "figure_page": None, "sheet_columns": ["genotype"], "updates": [],
                                           "created": 2.0}))
    ws = W.Workflows(tmp_path / "home")
    one, two = ws.get("v1"), ws.get("v2")
    assert one["version"] == 1 and one["question"] is None and one["skip_ops"] == [] and not one["steps_pending"]
    assert one["step_refs"] == [{"flow": 0, "op": "declare_panel"}, {"flow": 1, "op": "gate", "name": "dead"}]
    assert two["version"] == 2 and two["step_refs"] == [None] and two["sheet_columns"] == ["genotype"]
    rows = {r["slug"]: r for r in ws.list()}
    assert rows["v1"]["n_steps"] == 2 and rows["v2"]["question"] is None and rows["v1"]["last_update"] is None
    # an edit saves them in the current shape, and both still read back
    wf, backup, what = ws.edit("v1", {"question": "How many cells are dead?"})
    assert wf["version"] == 2 and backup.exists() and what == ["Default question: “How many cells are dead?”"]
    assert ws.get("v1")["question"] == "How many cells are dead?"
    assert W.step_info(ws.get("v1"))[1] == {"replay": True, "op": "gate", "removable": True, "why": ""}


def test_reorder_reword_and_leave_out_steps_with_the_replay_refusal(saved):
    c, slug, wf = saved.c, saved.slug, saved.wf
    n = len(wf["steps"])
    dead, live, metric = _idx(wf, "Gate dead"), _idx(wf, "Define live"), _idx(wf, "Metric")
    info = c.get(f"/api/workflows/{slug}").json()["step_info"]
    assert info[dead]["replay"] and not info[dead]["removable"] and "“Define live” uses dead" in info[dead]["why"]
    assert info[metric]["removable"]
    # leaving out the dead-cell gate is refused: the live population needs it; nothing is saved
    keep_ = [{"from": i} for i in range(n) if i != dead]
    r = _put(c, slug, steps=keep_)
    assert r.status_code == 400
    err = r.json()["errors"]
    assert err[0]["field"] == "steps" and err[0]["index"] == dead and "“Define live” uses dead" in err[0]["message"]
    assert "kept" in err[0]["message"] and c.get(f"/api/workflows/{slug}").json()["steps"] == wf["steps"]
    pv = c.post(f"/api/workflows/{slug}/preview", json={"changes": {"steps": keep_}}).json()
    assert not pv["ok"] and pv["errors"][0]["index"] == dead
    # live and everything that uses it, left out together, still refused for live (the T and B gates remain)
    r = _put(c, slug, steps=[{"from": i} for i in range(n) if i not in (dead, live)])
    assert r.status_code == 400 and [e["index"] for e in r.json()["errors"]] == [live]
    # the metric can go (nothing uses it); a reworded step and two steps swapped, in one save
    order = [i for i in range(n) if i != metric]
    t, b = _idx(wf, "Gate T"), _idx(wf, "Gate B")
    it, ib = order.index(t), order.index(b)
    order[it], order[ib] = b, t
    items = [{"from": i, "text": "Gate dead cells on PI (the right-hand peak)" if i == dead else wf["steps"][i]}
             for i in order]
    r = _put(c, slug, steps=items).json()
    new = r["workflow"]
    assert len(new["steps"]) == n - 1 and not any("Metric" in s for s in new["steps"])
    assert new["steps"][dead] == "Gate dead cells on PI (the right-hand peak)"
    assert new["steps"].index(wf["steps"][b]) < new["steps"].index(wf["steps"][t])
    assert any(w.startswith("Step left out: “Metric") for w in r["what"]) and any("reordered" in w for w in r["what"])
    assert any(w.startswith(f"Step {dead + 1} reworded") for w in r["what"])
    assert new["skip_ops"] == [{"flow": wf["step_refs"][metric]["flow"]}]
    ops = W.flow_ops(W.Workflows(saved.home).get(slug))
    assert not any(o["op"] == "metric" for o in ops)
    assert [o["name"] for o in ops if o["op"] == "gate"] == ["dead", "T", "B"]
    # steps only move, reword or go: a new or repeated one, or an empty text, is refused
    assert _put(c, slug, steps=[{"from": 0}, {"from": 0}]).status_code == 400
    assert _put(c, slug, steps=[{"from": 99}]).status_code == 400
    assert _put(c, slug, steps=[{"from": 0, "text": "  "}]).json()["errors"][0]["message"].startswith("step 1 needs")
    assert _put(c, slug, steps=[]).json()["errors"][0]["message"] == "a workflow keeps at least one step"


def test_parameters_settings_name_and_question_are_checked(saved):
    c, slug, wf = saved.c, saved.slug, saved.wf
    key = next(p["key"] for p in wf["parameters"] if p["key"].startswith("gate:T:"))
    for bad in ("abc", 1e12, "nan", "inf", True, None):
        r = _put(c, slug, parameters={key: bad})
        assert r.status_code == 400 and r.json()["errors"][0]["key"] == key, bad
    p = next(x for x in wf["parameters"] if x["key"] == key)
    with pytest.raises(W.WorkflowError, match="outside"):
        W.parameter_value(p, float("nan"))
    assert _put(c, slug, parameters={"gate:nope:X": 1}).json()["errors"][0]["field"] == "parameters"
    r = _put(c, slug, parameters={key: "450"}).json()
    assert next(p for p in r["workflow"]["parameters"] if p["key"] == key)["value"] == 450.0
    assert r["what"][0].startswith("Gate T, CD3 > threshold: ") and r["what"][0].endswith("→ 450")
    assert "Gate T, CD3 > threshold: a number, or auto" in _put(c, slug, parameters={key: "x"}).text
    assert next(p for p in _put(c, slug, parameters={key: "auto"}).json()["workflow"]["parameters"]
                if p["key"] == key)["value"] == "auto"
    # pinned settings against the schema: type, range, choices; None unpins
    assert _put(c, slug, settings={"flow.transform_cofactor": -3}).status_code == 400
    assert _put(c, slug, settings={"no.such": 1}).json()["errors"][0]["message"] == "unknown setting 'no.such'"
    r = _put(c, slug, settings={"flow.transform_cofactor": 120}).json()
    assert r["workflow"]["settings"]["flow.transform_cofactor"] == 120.0
    assert "flow.transform_cofactor" in r["workflow"]["settings_info"]
    r = _put(c, slug, settings={"flow.transform_cofactor": None}).json()
    assert "flow.transform_cofactor" not in r["workflow"]["settings"] and r["what"][0].endswith("no longer pinned")
    # name: required, unique; description; question: at most 300 characters, cleared with an empty one
    c.post("/api/workflows", json={"run": saved.jid, "name": "Other one"})
    assert _put(c, slug, name="  ").json()["errors"][0]["field"] == "name"
    assert "exists" in _put(c, slug, name="other ONE").json()["errors"][0]["message"]
    assert _put(c, slug, question="x" * 301).json()["errors"][0]["field"] == "question"
    r = _put(c, slug, name="Blood T cells (PI, CD3)", description="dead on PI, T on CD3",
             question="Do T cells differ between WT and KO?").json()
    assert r["workflow"]["name"] == "Blood T cells (PI, CD3)" and r["workflow"]["slug"] == slug
    assert r["workflow"]["question"] == "Do T cells differ between WT and KO?" and len(r["what"]) == 3
    assert _put(c, slug, question="").json()["what"] == ["Default question removed"]
    # nothing changed: nothing written, no history entry
    before = len(c.get(f"/api/workflows/{slug}").json()["updates"])
    assert _put(c, slug, name="Blood T cells (PI, CD3)").json()["what"] == []
    assert len(c.get(f"/api/workflows/{slug}").json()["updates"]) == before


def test_setting_parameters_follow_the_schema():
    wf = {"name": "scRNA", "slug": "s", "steps": ["scrna filter"], "recipe": {}, "assays": ["scrna"],
          "parameters": [{"key": "scrna.min_genes", "assay": "scrna", "label": "filter min_genes", "value": 200,
                          "kind": "setting"},
                         {"key": "scrna.remove_doublets", "assay": "scrna", "label": "filter remove_doublets",
                          "value": True, "kind": "setting"}]}
    with pytest.raises(W.EditRefused) as e:
        W.apply_edit(wf, {"parameters": {"scrna.min_genes": "many", "scrna.remove_doublets": "maybe"}})
    assert [x["key"] for x in e.value.errors] == ["scrna.min_genes", "scrna.remove_doublets"]
    with pytest.raises(W.EditRefused):
        W.apply_edit(wf, {"parameters": {"scrna.min_genes": -5}})          # below the setting's minimum
    with pytest.raises(W.EditRefused):
        W.apply_edit(wf, {"parameters": {"scrna.min_genes": ""}})          # a default needs a value
    new, what = W.apply_edit(wf, {"parameters": {"scrna.min_genes": "300", "scrna.remove_doublets": "false"}})
    assert [p["value"] for p in new["parameters"]] == [300, False] and len(what) == 2
    s, text = W.guided(new)
    assert s["scrna.min_genes"] == 300 and s["scrna.remove_doublets"] is False


def test_sheet_columns_and_template(saved):
    c, slug = saved.c, saved.slug
    r = _put(c, slug, sheet_columns=[{"name": "genotype", "from": None}, {"name": "sex", "from": None}]).json()
    assert r["workflow"]["sheet_columns"] == ["genotype", "sex"]
    assert "Sample columns (one value per sample, in Labeling): genotype, sex." in r["workflow"]["sheet_template"]
    r = _put(c, slug, sheet_columns=[{"name": "strain", "from": "genotype"}]).json()
    assert r["workflow"]["sheet_columns"] == ["strain"]
    assert r["what"] == ["Sheet column “genotype” renamed “strain”", "Sheet column “sex” removed"]
    assert r["workflow"]["sheet_template"].count("Sample columns") == 1
    for bad in ([{"name": "a,b"}], [{"name": "x"}, {"name": "X"}], [{"name": ""}], [{"name": "y", "from": "nope"}]):
        assert _put(c, slug, sheet_columns=bad).json()["errors"][0]["field"] == "sheet_columns", bad
    r = _put(c, slug, sheet_template="# Blood T cells\n\nThree mice, one FCS file each.\n",
             sheet_columns=[{"name": "strain", "from": "strain"}, {"name": "cage", "from": None}]).json()
    t = r["workflow"]["sheet_template"]
    assert t.startswith("# Blood T cells") and t.rstrip().endswith("strain, cage.")
    assert "Sheet template text edited" in r["what"] and "Sheet column “cage” added" in r["what"]
    r = _put(c, slug, sheet_columns=[]).json()
    assert r["workflow"]["sheet_columns"] == [] and "Sample columns" not in r["workflow"]["sheet_template"]


# ------------------------------------------------------------------ history, duplicate, delete
def test_every_save_is_a_history_entry_that_can_be_restored(saved):
    c, slug = saved.c, saved.slug
    key = next(p["key"] for p in saved.wf["parameters"] if p["key"].startswith("gate:T:"))
    first = _put(c, slug, name="Renamed once", parameters={key: 450}).json()
    e1 = first["entry"]
    assert e1["parts"] == ["edit"] and e1["backup"] and e1["who"] and len(e1["what"]) == 2
    second = _put(c, slug, question="Which mouse has the most T cells?").json()
    h = second["workflow"]["history"]
    assert [x["id"] for x in h[:2]] == [second["entry"]["id"], e1["id"]] and all(x["restorable"] for x in h[:2])
    # restore the first edit: name and threshold back, the later question gone with it; the restore is an entry
    r = c.post(f"/api/workflows/{slug}/restore", json={"id": e1["id"]}).json()
    wf = r["workflow"]
    assert wf["name"] == "Blood T cells" and wf["question"] is None
    assert next(p for p in wf["parameters"] if p["key"] == key)["value"] != 450
    assert r["entry"]["parts"] == ["restore"] and r["entry"]["restored"] == e1["id"]
    assert r["entry"]["what"] == ["Restored to before: Renamed “Blood T cells” → “Renamed once” (and 1 more change)"]
    assert [x["id"] for x in wf["history"][:3]] == [r["entry"]["id"], second["entry"]["id"], e1["id"]]
    # and the restore itself can be undone
    undo = c.post(f"/api/workflows/{slug}/restore", json={"id": r["entry"]["id"]}).json()
    again = undo["workflow"]
    assert again["name"] == "Renamed once" and again["question"] == "Which mouse has the most T cells?"
    assert undo["entry"]["what"][0].startswith("Undid the restore made at ")
    assert c.post(f"/api/workflows/{slug}/restore", json={"id": "nope"}).status_code == 400
    # updates from an analysis and sheet columns are restorable entries too
    s = c.post("/api/keep/workflow", json={"run": saved.jid, "mode": "sheet", "slug": slug, "add": ["cage"]}).json()
    last = s["workflow"]["updates"][-1]
    assert last["backup"] and last["what"] == ["Sheet column “cage” added"]
    back = c.post(f"/api/workflows/{slug}/restore", json={"id": last["id"]}).json()["workflow"]
    assert "cage" not in back["sheet_columns"]


def test_duplicate_and_delete(saved):
    c, slug = saved.c, saved.slug
    _put(c, slug, question="Do T cells differ?")
    d = c.post(f"/api/workflows/{slug}/duplicate", json={}).json()["workflow"]
    assert d["name"] == "Blood T cells (copy)" and d["slug"] == "blood-t-cells-copy" and not d["shared"]
    assert d["question"] == "Do T cells differ?" and d["steps"] == saved.wf["steps"]
    assert [x["parts"] for x in d["history"]] == [["duplicate"]] and d["source"]["duplicated_from"] == slug
    d2 = c.post(f"/api/workflows/{slug}/duplicate", json={}).json()["workflow"]
    assert d2["name"] == "Blood T cells (copy) 2"
    assert c.post(f"/api/workflows/{slug}/duplicate", json={"name": "Blood T cells (copy)"}).status_code == 400
    named = c.post(f"/api/workflows/{slug}/duplicate", json={"name": "Spleen T cells"}).json()["workflow"]
    assert named["slug"] == "spleen-t-cells"
    _put(c, d["slug"], name="Copy, edited")                     # the copy changes on its own
    assert c.get(f"/api/workflows/{slug}").json()["name"] == "Blood T cells"
    assert c.delete(f"/api/workflows/{d['slug']}").json() == {"ok": True, "deleted": True}
    assert c.get(f"/api/workflows/{d['slug']}").status_code == 404
    assert c.delete(f"/api/workflows/{d['slug']}").json()["deleted"] is False
    assert (saved.home / "workflows" / ".versions").is_dir()           # a copy of the deleted file is kept
    names = [w["name"] for w in c.get("/api/workflows").json()["workflows"]]
    assert "Copy, edited" not in names and "Blood T cells" in names


def test_share_to_a_library_folder(saved, tmp_path):
    c, slug = saved.c, saved.slug
    root = tmp_path / "share"
    root.mkdir()
    c.post("/api/library/roots", json={"path": str(root)})
    rid = c.get("/api/library").json()["roots"][0]["id"]
    r = c.post(f"/api/workflows/{slug}/share", json={"root": rid}).json()
    assert r["workflow"]["shared"] and (root / "BenchAnalyst" / "workflows" / f"{slug}.json").exists()
    assert not (saved.home / "workflows" / f"{slug}.json").exists()
    assert c.post(f"/api/workflows/{slug}/share", json={"root": rid}).status_code == 400
    # a shared workflow is edited where it is
    assert _put(c, slug, question="Shared question?").json()["workflow"]["shared"]
    on_disk = json.loads((root / "BenchAnalyst" / "workflows" / f"{slug}.json").read_text())
    assert on_disk["question"] == "Shared question?"


# ------------------------------------------------------------------ the figure page
def test_figure_page_replaced_from_an_analysis_and_removed(saved):
    c, slug, jid, home = saved.c, saved.slug, saved.jid, saved.home
    assert c.get(f"/api/workflows/{slug}").json()["figure_page"] is None
    src = c.get(f"/api/workflows/{slug}/figure-sources").json()
    row = next(r for r in src["runs"] if r["run"] == jid)
    assert src["assays"] == ["flow"] and not row["has_page"] and row["current"]
    assert c.put(f"/api/workflows/{slug}/figure-page", json={"run": jid}).status_code == 400    # not edited yet
    ed = c.get(f"/api/runs/{jid}/figure-editor").json()["edits"]
    c.put(f"/api/runs/{jid}/figure-edits", json={"edits": {**ed, "palette": "muted", "preset": "nature"},
                                                 "summary": "styled"})
    row = next(r for r in c.get(f"/api/workflows/{slug}/figure-sources").json()["runs"] if r["run"] == jid)
    assert row["has_page"] and "Tol muted" in row["summary"]
    wf = c.put(f"/api/workflows/{slug}/figure-page", json={"run": jid}).json()["workflow"]
    assert "Tol muted" in wf["figure_page"]["summary"] and "Compact format" in wf["figure_page"]["summary"]
    assert wf["history"][0]["parts"] == ["figure_page"] and wf["history"][0]["run"] == jid
    # an analysis of another assay is not offered and is refused
    other = home / "runs" / "20990101-000000-beef"
    other.mkdir(parents=True)
    (other / "report.md").write_text("# ELISA\n")
    (other / "recipe.json").write_text(json.dumps({"plates": {"p1": {"dilution": 2}}}))
    (other / "job.json").write_text(json.dumps({"title": "IL-6 ELISA"}))
    assert other.name not in [r["run"] for r in c.get(f"/api/workflows/{slug}/figure-sources").json()["runs"]]
    r = c.put(f"/api/workflows/{slug}/figure-page", json={"run": other.name})
    assert r.status_code == 400 and "same assay" in r.json()["detail"]
    # removed; removing again says there is none; the removal is restorable
    wf = c.delete(f"/api/workflows/{slug}/figure-page").json()["workflow"]
    assert wf["figure_page"] is None and wf["history"][0]["what"][0].startswith("Figure page removed")
    assert c.delete(f"/api/workflows/{slug}/figure-page").status_code == 400
    back = c.post(f"/api/workflows/{slug}/restore", json={"id": wf["history"][0]["id"]}).json()["workflow"]
    assert "Tol muted" in back["figure_page"]["summary"]


# ------------------------------------------------------------------ guided runs and replays follow the edits
def test_guided_text_reflects_the_edits(saved):
    c, slug, wf = saved.c, saved.slug, saved.wf
    n = len(wf["steps"])
    metric, t, b = _idx(wf, "Metric"), _idx(wf, "Gate T"), _idx(wf, "Gate B")
    key = next(p["key"] for p in wf["parameters"] if p["key"].startswith("gate:T:"))
    order = [i for i in range(n) if i != metric]
    it, ib = order.index(t), order.index(b)
    order[it], order[ib] = b, t
    _put(c, slug, steps=[{"from": i, "text": ("Gate T cells on CD3 inside live" if i == t else wf["steps"][i])}
                         for i in order],
         parameters={key: 455}, question="Which sample has the most T cells?")
    edited = W.Workflows(saved.home).get(slug)
    settings, text = W.guided(edited)
    lines = [ln for ln in text.splitlines() if ln[:2].rstrip(".").isdigit()]
    assert len(lines) == n - 1 and not any("Metric" in ln for ln in lines)
    assert text.index(wf["steps"][b]) < text.index("Gate T cells on CD3 inside live")
    assert f"{next(p['label'] for p in wf['parameters'] if p['key'] == key)}: start from 455" in text
    assert 'The scientist\'s question for this analysis: "Which sample has the most T cells?"' in text
    assert "Answer it first" in text
    # a run's own question wins over the default
    assert "Is s2 an outlier?" in W.guided(edited, question="Is s2 an outlier?")[1]


def test_replay_uses_the_edited_threshold(saved, flow_dir, tmp_path):
    c, slug, wf = saved.c, saved.slug, saved.wf
    key = next(p["key"] for p in wf["parameters"] if p["key"].startswith("gate:T:"))
    base = W.replay_flow(W.Workflows(saved.home).get(slug), flow_dir.path, tmp_path / "a")
    assert base["finished"]
    before = pd.read_csv(tmp_path / "a" / "metrics.csv").set_index("sample")["pct_t_of_live"]
    assert (before > 20).all()
    _put(c, slug, parameters={key: 790})              # near the top of CD3: only the brightest events are T cells
    meta = W.replay_flow(W.Workflows(saved.home).get(slug), flow_dir.path, tmp_path / "b")
    assert meta["reason"] == "finished" and not meta["errors"]
    after = pd.read_csv(tmp_path / "b" / "metrics.csv").set_index("sample")["pct_t_of_live"]
    assert (after < before - 10).all(), (before, after)
    rec = json.loads((tmp_path / "b" / "recipe.json").read_text())
    t_gate = next(o for o in rec["flow"]["ops"] if o["op"] == "gate" and o["name"] == "T")
    assert t_gate["rules"][0]["threshold"] == 790.0
    assert "T: CD3 > 790" in (tmp_path / "b" / "report.md").read_text()
    # a step left out in the editor is left out of the replay too
    metric = _idx(wf, "Metric")
    _put(c, slug, steps=[{"from": i} for i in range(len(wf["steps"])) if i != metric])
    meta = W.replay_flow(W.Workflows(saved.home).get(slug), flow_dir.path, tmp_path / "c")
    assert not meta["errors"] and not (tmp_path / "c" / "metrics.csv").exists()


# ------------------------------------------------------------------ "save this setup" from the start sheet
def test_save_this_setup_then_fill_its_steps_from_the_first_run(flow_dir, tmp_path):
    client = ScriptedClient(_steps(REPORT))
    home = tmp_path / "home"
    c = TestClient(create_app(home, AgentConfig(max_turns=30), client_factory=lambda: client))
    c.put("/api/settings", json={"values": {"flow.transform_cofactor": 140, "scrna.min_genes": 250}})
    det = c.post("/api/setup/stage", json={"paths": [str(flow_dir.path)]}).json()
    assert det["assay"] == "flow"
    q = det["suggestions"][0]
    r = c.post(f"/api/setup/{det['token']}/save-workflow", json={"name": "Blood T cells setup", "question": q,
                                                                 "pin_settings": True})
    assert r.status_code == 200, r.text
    wf = r.json()["workflow"]
    assert wf["steps"] == [] and wf["steps_pending"] and wf["assays"] == ["flow"] and wf["question"] == q
    assert wf["settings"] == {"flow.transform_cofactor": 140.0}                # this assay's lab settings only
    assert "summary.csv" in wf["sheet_template"] and wf["recipe"] == {}
    assert "steps come from the first analysis run with it" in wf["updates"][0]["what"][0]
    assert c.post(f"/api/setup/{det['token']}/save-workflow",
                  json={"name": "Blood T cells setup"}).status_code == 400          # the name is taken
    row = next(w for w in c.get(f"/api/setup/{det['token']}").json()["workflows"] if w["slug"] == wf["slug"])
    assert row["steps_pending"] and row["question"] == q and row["n_steps"] == 0 and row["matches"]
    # the editor: no steps to move yet; replay is not offered until it has steps
    view = c.get(f"/api/workflows/{wf['slug']}").json()
    assert view["steps"] == [] and not view["replay"]
    assert _put(c, wf["slug"], steps=[{"from": 0}]).status_code == 400
    # a run from it: the agent is told to plan from the sheet, with the question first; the header knows both
    s2 = c.post(f"/api/setup/{det['token']}/start", json={"workflow": wf["slug"], "checkpoints": False}).json()
    assert s2["question"] == q
    st = _wait(c, s2["id"])
    assert st["status"] == "finished"
    focus = st["focus"]
    assert focus["question"] == q and focus["workflow"] == "Blood T cells setup" and focus["steps_pending"]
    assert focus["workflow_slug"] == wf["slug"]
    system = client.seen[0][0]["content"]
    assert "has no steps yet" in system and q in system and "Answer it first" in system
    # the keep card offers to save this analysis's steps into the workflow
    card = c.post("/api/keep/offer", json={"change": {"kind": "workflow_steps", "slug": wf["slug"]},
                                          "run": s2["id"]}).json()
    assert card["options"][0]["label"] == "Not now"
    opt = card["options"][1]
    assert opt["label"] == "Save this analysis's steps into workflow “Blood T cells setup”"
    assert opt["parts"] == ["steps"]
    k = c.post("/api/keep/workflow", json={"run": s2["id"], "mode": "update", "slug": wf["slug"],
                                           "parts": opt["parts"]}).json()
    filled = k["workflow"]
    assert filled["steps"] and not filled["steps_pending"] and filled["question"] == q
    assert any("Gate T" in s for s in filled["steps"]) and filled["updates"][-1]["what"][0].startswith("Steps filled")
    assert len(filled["step_refs"]) == len(filled["steps"])
    assert c.post("/api/keep/offer", json={"change": {"kind": "workflow_steps", "slug": wf["slug"]},
                                          "run": s2["id"]}).status_code == 400      # it has its steps now
    # Undo in the keep card puts the step-less workflow back
    c.post(f"/api/keep/log/{k['entry']['id']}/undo")
    assert c.get(f"/api/workflows/{wf['slug']}").json()["steps_pending"]


def test_setup_lends_a_workflows_question_and_figure_page_and_reads_sample_sheets(saved, flow_dir, tmp_path):
    c = saved.c
    _put(c, saved.slug, question="Do T cells differ between the groups?")
    d = tmp_path / "with-sheet"
    shutil.copytree(flow_dir.path, d)
    (d / "samples.csv").write_text("sample,genotype,sex\ns1,WT,F\ns2,KO,F\ns3,KO,M\n")
    det = c.post("/api/setup/stage", json={"paths": [str(d)]}).json()
    assert det["sheet_columns"] == ["genotype", "sex"]
    wf = c.post(f"/api/setup/{det['token']}/save-workflow", json={"name": "From the sheet",
                                                                  "workflow": saved.slug}).json()["workflow"]
    assert wf["sheet_columns"] == ["genotype", "sex"] and "genotype, sex." in wf["sheet_template"]
    assert wf["question"] == "Do T cells differ between the groups?" and wf["source"]["based_on"]["slug"] == saved.slug
    assert wf["steps"] == [] and wf["settings"] == {}                          # no settings pinned unless chosen
    assert c.get(f"/api/setup/{det['token']}").status_code == 200              # still staged: it can be started


def test_a_workflow_question_reaches_a_run_from_the_start_sheet(saved, flow_dir):
    c, slug = saved.c, saved.slug
    _put(c, slug, question="Which mouse has the most T cells?")
    det = c.post("/api/setup/stage", json={"paths": [str(flow_dir.path)]}).json()
    chip = next(w for w in det["workflows"] if w["slug"] == slug)
    assert chip["question"] == "Which mouse has the most T cells?" and chip["n_steps"] > 0
    r = c.post(f"/api/setup/{det['token']}/start", json={"workflow": slug, "checkpoints": False}).json()
    assert r["question"] == "Which mouse has the most T cells?" and r["workflow"] == "Blood T cells"
    st = _wait(c, r["id"])
    assert st["focus"]["question"] == "Which mouse has the most T cells?" and not st["focus"]["steps_pending"]
    seen = saved.client.seen[-1][0]["content"]
    assert "Which mouse has the most T cells?" in seen and "Blood T cells" in seen


def test_keep_offer_for_steps_needs_a_step_less_workflow():
    wfs = [{"slug": "a", "name": "A", "assays": ["elisa"], "steps_pending": True},
           {"slug": "b", "name": "B", "assays": ["elisa"], "steps_pending": False}]
    card = keep.offer({"kind": "workflow_steps", "slug": "a"}, {}, wfs, ["elisa"])
    assert [o.get("mode") for o in card["options"]] == [None, "update"] and card["options"][1]["slug"] == "a"
    with pytest.raises(ValueError, match="has its steps already"):
        keep.offer({"kind": "workflow_steps", "slug": "b"}, {}, wfs, ["elisa"])
    with pytest.raises(ValueError, match="no longer exists"):
        keep.offer({"kind": "workflow_steps", "slug": "zz"}, {}, wfs, ["elisa"])


def test_history_survives_many_saves(tmp_path):
    ws = W.Workflows(tmp_path / "home")
    ws.dir.mkdir(parents=True)
    (ws.dir / "w.json").write_text(json.dumps({"version": 2, "name": "W", "slug": "w", "steps": ["a"], "recipe": {},
                                               "parameters": [], "created": time.time()}))
    for i in range(W.MAX_UPDATES + 5):
        ws.edit("w", {"question": f"Question {i}?"})
    h = ws.get("w")["updates"]
    assert len(h) == W.MAX_UPDATES and h[-1]["what"] == [f"Default question: “Question {W.MAX_UPDATES + 4}?”"]
