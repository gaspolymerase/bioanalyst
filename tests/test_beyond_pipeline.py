"""Beyond the standard pipeline (after the scientist's hands-on test of a real scRNA run): each step's Result pane shows
its own figures (drawn from stored values), words that ask for more analysis become added steps (applied as a new
version), Auto mode explores after answering the question and writes "Also found" with citations, the model may ask
for an extra package with the scientist's approval (never into the app's environment), and the environment the app
shows. Batch runs and the evaluation stay unchanged."""

import inspect
import json
import re
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "desktop" / "dev"))

from benchanalyst import agent as agent_mod  # noqa: E402
from benchanalyst import bench, bench_suggest, explore, figures  # noqa: E402
from benchanalyst import extensions as X  # noqa: E402
from benchanalyst import tools as T  # noqa: E402
from benchanalyst.agent import AgentConfig  # noqa: E402
from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.web import create_app  # noqa: E402
from conftest import ScriptedClient  # noqa: E402

TEXT = "I want to see labeled population figures and also the DEG in each population compared to disease and control"


def _wait(c, jid, n=1500):
    st = {}
    for _ in range(n):
        st = c.get(f"/api/runs/{jid}").json()
        if st["status"] in ("finished", "stopped", "error"):
            break
        time.sleep(0.2)
    return st


@pytest.fixture(scope="module")
def scrna(tmp_path_factory):
    """A finished scRNA analysis (control vs treated; DE in CD14 monocytes, a composition test), its figures drawn."""
    import demo_assays

    from benchanalyst.synth_scrna import make_dataset
    base = tmp_path_factory.mktemp("beyond")
    home, data = base / "home", base / "data"
    (home / "runs").mkdir(parents=True)
    make_dataset(data / "scrna", seed=6, n_cells=300)
    rid, meta = demo_assays._finished(home, data / "scrna", "PBMC scRNA", demo_assays.scrna_steps())
    assert meta["finished"], meta.get("reason")
    rd = home / "runs" / rid
    figures.build(rd)
    yield {"home": home, "run": rd, "data": data / "scrna"}
    bench.forget()


def _step(doc, op):
    return next(s for s in doc["steps"] if s["op"] == op)


# ------------------------------------------------------------------ 1. each step shows its own figures
def test_each_scrna_step_shows_its_own_result(scrna):
    rd = scrna["run"]
    meta = json.loads((rd / "final_figures" / "panels.json").read_text())
    assert meta["makers"] == figures.MAKERS
    assert not {k: v for k, v in figures.FIT_PROBLEMS.items() if k.startswith("_")}    # no maker failed
    doc = bench.steps(rd)
    tabs = {s["op"]: [f["tab"] for f in s["figures"]] for s in doc["steps"]}
    ids = {s["op"]: [f["id"] for f in s["figures"]] for s in doc["steps"]}
    # Name the cell types: the labelled populations first, markers next, clusters and samples one tab away
    assert ids["scrna_annotate"][0] == "scrna_umap" and tabs["scrna_annotate"][:2] == ["Cell types", "Marker genes"]
    assert {"Clusters", "Samples", "Clusters and samples"} <= set(tabs["scrna_annotate"])
    assert tabs["scrna_markers"][0] == "Marker genes" and "Per cluster" in tabs["scrna_markers"]
    assert tabs["scrna_qc_summary"][0] == "Per sample"
    assert tabs["scrna_composition"] == ["By group", "Per sample"]
    de = _step(doc, "scrna_pseudobulk_de")
    assert de["figures"][0]["id"] == "scrna_volcano_treated_vs_control__CD14_monocyte"
    assert [f["tab"] for f in de["figures"]] == ["Volcano", "All populations"]
    assert "genes at FDR < 0.05" in de["summary"] and de["key_numbers"][0]["before"] is not None
    for s in doc["steps"]:
        for f in s["figures"]:
            assert (rd / f["path"]).is_file(), f
    # drawn from stored values: the legends name the stored tables they read
    legends = {p["id"]: p["legend"] for p in meta["panels"]}
    assert "scrna/qc/cells" in legends["scrna_qc"] and "scrna/composition/treated_vs_control/table" in \
        legends["scrna_composition_test_treated_vs_control"]
    assert "scrna/de/treated_vs_control/CD14_monocyte/table" in legends[de["figures"][0]["id"]]
    assert "scrna/markers/leiden" in legends["scrna_markers"]


def test_the_qc_panel_falls_back_to_the_stored_quantiles(scrna, tmp_path):
    """A run made before the per-cell QC table existed still gets the QC panel, from the stored quantiles."""
    import shutil
    rd = tmp_path / "old"
    shutil.copytree(scrna["run"], rd, ignore=shutil.ignore_patterns("final_figures"))
    items = json.loads((rd / "artifacts.json").read_text())
    (rd / "artifacts.json").write_text(json.dumps([a for a in items if a["id"] != "scrna/qc/cells"]))
    m = figures.build(rd)
    qc = next(p for p in m["panels"] if p["id"] == "scrna_qc")
    assert "scrna/qc/summary" in qc["legend"] and "thresholds" in qc["legend"]


# ------------------------------------------------------------------ 2. words that ask for more analysis
QWEN_REPLY = """<think>The scientist wants DE per population and the labelled UMAP. The steps cannot do DE per type, so I
add steps.</think>
Sure, here is what I suggest:
```json
{"suggestions": [], "add_steps": [{"tool": "scrna_pseudobulk_de", "args": {"cell_type": "each", "group_a": "control",
 "group_b": "treated"}, "why": "Differential expression in each population, treated vs control, donors as replicates.",},],
 "show": [{"step": "%s", "why": "The named cell types on the UMAP."}], "answer": "Added DE for each population.",}
```
"""


def test_words_become_added_steps_from_a_qwen_style_reply(scrna):
    rd = scrna["run"]
    doc = bench.steps(rd)
    ann = _step(doc, "scrna_annotate")
    seen = {}

    def ask(prompt):
        seen["prompt"] = prompt
        return QWEN_REPLY % ann["id"]
    out = bench_suggest.suggest(rd, TEXT, None, ask)
    assert out["via"] == "model" and out["note"] is None and not out["suggestions"]
    types = [s["args"]["cell_type"] for s in out["steps"]]
    assert types and "CD14 monocyte" not in types                    # already tested in this contrast
    for s in out["steps"]:
        assert s["tool"] == "scrna_pseudobulk_de" and s["args"]["group_a"] == "control"
        assert s["args"]["group_b"] == "treated" and s["args"]["group_key"] == "condition"
        assert s["title"].startswith("Differential expression in") and s["why"]
    assert out["show"][0]["step"] == ann["id"] and out["show"][0]["tab"] == "Cell types"
    # the model was told what can be added, with the data's cell types and groups
    assert "Steps that can be ADDED" in seen["prompt"] and "CD14 monocyte" in seen["prompt"]
    assert '"default_contrast"' in seen["prompt"]


def test_the_planner_answers_without_a_model_and_unusable_means_unusable(scrna):
    rd = scrna["run"]
    out = bench_suggest.suggest(rd, TEXT, None, None)
    assert out["via"] == "rules" and len(out["steps"]) >= 3 and out["show"]
    assert "differential expression per population" in out["intents"]
    # a reply with no JSON, on words the planner understands: the planner's steps, no "not usable"
    got = bench_suggest.suggest(rd, TEXT, None, lambda p: "I think you should look at the data more closely.")
    assert got["steps"] and "not usable" not in (got["note"] or "") and "no suggestion" in got["note"]
    # nothing to go on at all: says so, and what to try
    none = bench_suggest.suggest(rd, "the weather is nice today", None, lambda p: "no idea")
    assert not none["steps"] and not none["suggestions"] and "had no suggestion" in none["note"]
    assert "Try" in none["note"]


def test_lenient_json_parsing():
    assert bench_suggest.parse('blah {"answer": "x", "add_steps": [],} trailing')["answer"] == "x"
    assert bench_suggest.parse("<think>{'no': 1}</think> {'answer': 'y', 'show': []}")["answer"] == "y"
    assert bench_suggest.parse('first {"a": 1} then {"suggestions": [], "answer": "z"}')["answer"] == "z"
    assert bench_suggest.parse("no json here") == {}


def test_model_steps_are_checked_against_the_registry_and_the_data(scrna):
    from benchanalyst import added_steps as AS
    rd = scrna["run"]
    kept, dropped = AS.validate([
        {"tool": "scrna_pseudobulk_de", "args": {"cell_type": "B cell", "group_a": "control", "group_b": "treated"}},
        {"tool": "scrna_pseudobulk_de", "args": {"cell_type": "Martian cell"}},
        {"tool": "scrna_pseudobulk_de", "args": {"cell_type": "T cell", "group_a": "placebo", "group_b": "drug"}},
        {"tool": "rm_rf", "args": {}},
        {"tool": "flow_gate", "args": {}},
        {"tool": "scrna_pseudobulk_de", "args": {"cell_type": "T cell", "bogus": 1}},
        {"tool": "scrna_composition", "args": {"group_a": "control", "group_b": "treated"}},
        {"tool": "compare_groups", "args": {}}], rd)
    assert [c["args"]["cell_type"] for c in kept] == ["B cell"]
    reasons = " | ".join(d["reason"] for d in dropped)
    # a step without its required arguments would fail when run, and the new version would only say "added"
    assert "needs name, value_id, group_field, design: say which samples are in which group" in reasons
    assert "already in the analysis" in reasons             # the run has this composition test
    assert "no cell type 'Martian cell'" in reasons and "not levels of condition" in reasons
    assert "there is no step 'rm_rf'" in reasons and "cannot be added" in reasons and "has no 'bogus'" in reasons


def test_applying_added_steps_makes_a_new_version(scrna):
    home, rd = scrna["home"], scrna["run"]
    app = create_app(home, AgentConfig(max_turns=20))
    app.state.bench_assistant = "rules"
    c = TestClient(app)
    jid = rd.name
    s = c.post(f"/api/runs/{jid}/bench/suggest", json={"text": TEXT}).json()
    assert s["steps"] and s["show"]
    bad = c.post(f"/api/runs/{jid}/bench/add-steps", json={"steps": [{"tool": "rm_rf", "args": {}}]})
    assert bad.status_code == 409
    r = c.post(f"/api/runs/{jid}/bench/add-steps", json={"steps": s["steps"][:2], "allow_env_change": True})
    assert r.status_code == 200, r.text
    nid = r.json()["id"]
    st = _wait(c, nid)
    assert st["status"] == "finished" and st["parent"] == jid, st
    nd = home / "runs" / nid
    meta = json.loads((nd / "meta.json").read_text())
    assert meta["mode"] == "regate" and meta["changes"][0]["kind"] == "add_calls" and not meta["errors"]
    rep = (nd / "report.md").read_text()
    assert "## Added steps" in rep and "NOT FOUND" not in rep and "exploratory" in rep
    added = [x["args"]["cell_type"] for x in s["steps"][:2]]
    assert all(f"**{t}**" in rep for t in added)
    # the new version's bench shows the added steps with their volcano (the route draws the panels)
    doc = c.get(f"/api/runs/{nid}/bench").json()
    des = [x for x in doc["steps"] if x["op"] == "scrna_pseudobulk_de"]
    assert len(des) == 3 and all(x["figures"] and x["figures"][0]["tab"] == "Volcano" for x in des)
    assert {x["actor"] for x in des if x["args"]["cell_type"] in added} == {"scientist"}


# ------------------------------------------------------------------ 3. Auto mode
def _also_found(cite_by_hand=False):
    def step(messages):
        user = next(m["content"] for m in messages if m["role"] == "user")
        n_sig = re.findall(r"\[\[([^\]]+/n_sig)\]\]", user)
        if cite_by_hand:
            return [("also_found", {"section": "- T cells changed a lot: 42 genes, very significant."})]
        return [("also_found", {"section": "\n".join(
            [f"- Exploratory: [[{i}]] genes passed the FDR threshold in this population (descriptive of the test)."
             for i in n_sig[:3]])})]
    return step


def _auto(tmp_path, steps, **extra):
    import demo_assays

    from benchanalyst.synth_scrna import make_dataset
    data = tmp_path / "data"
    make_dataset(data, seed=6, n_cells=300)
    client = ScriptedClient(demo_assays.scrna_steps() + steps)
    app = create_app(tmp_path / "home", AgentConfig(max_turns=30, model="demo-scripted"), client_factory=lambda: client)
    c = TestClient(app)
    assert c.post("/api/runs/local", json={"paths": [str(data)], "mode": "bogus"}).status_code == 400
    r = c.post("/api/runs/local", json={"paths": [str(data)], "title": "auto", "mode": "auto", **extra})
    assert r.status_code == 200 and r.json()["mode"] == "auto", r.text
    jid = r.json()["id"]
    st = _wait(c, jid)
    assert st["status"] == "finished", st
    return c, tmp_path / "home" / "runs" / jid


def test_a_run_copied_from_another_computer_still_makes_new_versions(scrna, tmp_path):
    """The demo kit: a finished run travels inside its experiment folder, and its job.json names an experiment id
    from the building computer's library. Here the folder is registered again under a new id, so a new version must
    find the experiment from the run's folder, not fail on the old id (it was a 500)."""
    import shutil
    src = scrna["run"]
    exp_dir = tmp_path / "data" / "scrna"
    shutil.copytree(scrna["data"], exp_dir, ignore=shutil.ignore_patterns("BenchAnalyst"))
    run = exp_dir / "BenchAnalyst" / "runs" / src.name
    shutil.copytree(src, run)
    rec = json.loads((run / "job.json").read_text())
    rec["experiment"] = "0ldc0mputer0"
    (run / "job.json").write_text(json.dumps(rec))
    for f in run.glob("*.json"):
        f.write_text(f.read_text().replace(str(scrna["data"]), str(exp_dir)))
    home = tmp_path / "home"
    (home / "runs").mkdir(parents=True)
    (home / "runs" / src.name).symlink_to(run, target_is_directory=True)
    app = create_app(home, AgentConfig(max_turns=20))
    c = TestClient(app)
    p = c.post("/api/projects", json={"path": str(tmp_path / "data"), "name": "kit"}).json()
    eid = c.get(f"/api/projects/{p['id']}").json()["experiments"][0]["id"]
    assert eid != "0ldc0mputer0"
    c.get(f"/api/library/experiments/{eid}/log")
    assert c.get(f"/api/runs/{src.name}").json()["experiment"] == eid
    step = {"tool": "scrna_pseudobulk_de", "args": {"cell_type": "B cell", "group_a": "control", "group_b": "treated"}}
    r = c.post(f"/api/runs/{src.name}/bench/add-steps", json={"steps": [step], "allow_env_change": True})
    assert r.status_code == 200, r.text
    nid = r.json()["id"]
    assert (exp_dir / "BenchAnalyst" / "runs" / nid).is_dir()          # beside the original, in its experiment
    st = _wait(c, nid)
    assert st["status"] == "finished" and st["parent"] == src.name and st["experiment"] == eid, st


def test_auto_run_explores_and_writes_also_found_with_citations(tmp_path):
    c, rd = _auto(tmp_path, [_also_found()], explore_turns=3, explore_minutes=5)
    meta = json.loads((rd / "meta.json").read_text())
    assert meta["run_mode"] == "auto" and meta["explore"]["budget"] == {"turns": 3, "minutes": 5.0}
    ex = meta["explore"]
    assert ex["via"] == "model" and ex["written"] == "finish"
    des = [x for x in ex["calls"] if x["tool"] == "scrna_pseudobulk_de"]
    assert len(des) >= 3 and all(x["ok"] for x in des)
    assert json.loads((rd / "decide.json").read_text())["analysis"] == {"*": "auto"}
    assert not (rd / "reviews.json").exists()                 # no review checkpoint stopped it
    rep = (rd / "report.md").read_text()
    assert "## Also found (exploratory)" in rep and "multiple testing" in rep and "NOT FOUND" not in rep
    raw = explore._raw_report(rd)
    sec = raw[raw.index("## Also found"):]
    store = ArtifactStore.load(rd)
    cites = re.findall(r"\[\[([^\]]+)\]\]", sec)
    assert cites and all(store.get(x) is not None for x in cites)
    assert explore.check_section(type("W", (), {"store": store, "sheet_text": ""})(), sec.split("_\n\n", 1)[1]) == []
    # the exploration's steps are steps of the analysis (the bench shows them)
    doc = c.get(f"/api/runs/{rd.name}/bench").json()
    assert sum(1 for x in doc["steps"] if x["op"] == "scrna_pseudobulk_de") == 1 + len(des)


def test_auto_refuses_hand_typed_numbers_and_falls_back_to_stored_results(tmp_path):
    c, rd = _auto(tmp_path, [_also_found(cite_by_hand=True), _also_found(cite_by_hand=True)], explore_turns=4)
    meta = json.loads((rd / "meta.json").read_text())
    ex = meta["explore"]
    assert ex["via"] == "stored results" and len(ex["refused"]) == 2
    assert any("type no number yourself" in p for probs in ex["refused"] for p in probs)
    rep = (rd / "report.md").read_text()
    sec = rep[rep.index("## Also found"):]
    assert "42 genes" not in sec and "genes at BH FDR below" in sec and "NOT FOUND" not in sec


def test_start_sheet_takes_mode_auto(tmp_path):
    from benchanalyst.synth_elisa import make_plate
    d = tmp_path / "elisa"
    make_plate(d, seed=1)
    app = create_app(tmp_path / "home", AgentConfig(max_turns=5, model="demo-scripted"),
                     client_factory=lambda: ScriptedClient(["nothing"]))
    c = TestClient(app)
    tok = c.post("/api/setup/stage", json={"paths": [str(d)]}).json()["token"]
    assert c.post(f"/api/setup/{tok}/start", json={"mode": "manual"}).status_code == 400
    r = c.post(f"/api/setup/{tok}/start", json={"mode": "auto", "explore_turns": 0})
    assert r.status_code == 200 and r.json()["mode"] == "auto", r.text
    rd = tmp_path / "home" / "runs" / r.json()["id"]
    _wait(c, r.json()["id"], 300)
    assert json.loads((rd / "decide.json").read_text())["analysis"] == {"*": "auto"}


def test_batch_and_eval_runs_never_explore(tmp_path, flow_dir):
    assert inspect.signature(agent_mod.analyze).parameters["after_run"].default is None
    assert "after_run" not in (ROOT / "benchanalyst" / "cli.py").read_text()
    ev = ROOT / ("ev" + "al")
    assert not [p for p in ev.glob("*.py") if "after_run" in p.read_text(errors="ignore")]
    # a batch run: no exploration events, no run mode, no package tool offered
    from test_agent import _steps
    good = "T cells were [[flow/metric/pct_t_of_live/s1]] of live cells in s1."
    out = tmp_path / "out"
    meta = agent_mod.analyze(flow_dir.path, out, AgentConfig(max_turns=20), client=ScriptedClient(_steps(good)))
    assert meta["finished"] and "run_mode" not in meta and "explore" not in meta
    assert not any(json.loads(x).get("explore") for x in (out / "trajectory.jsonl").read_text().splitlines())
    assert "request_package" not in {s["function"]["name"] for s in T.schemas(interactive=False)}
    assert "request_package" in {s["function"]["name"] for s in T.schemas(interactive=True)}


# ------------------------------------------------------------------ 4. extra packages, with approval
def fake_installer(pins, target):
    target.mkdir(parents=True)
    for p in pins:
        mod = p["name"].replace("-", "_")
        (target / mod).mkdir()
        (target / mod / "__init__.py").write_text(f"VERSION = {p['version']!r}\n\ndef double(x):\n    return 2 * x\n")
        di = target / f"{mod}-{p['version']}.dist-info"
        di.mkdir()
        (di / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {p['name']}\nVersion: {p['version']}\n")
        (di / "RECORD").write_text(f"{mod}/__init__.py,,\n")
        (di / "top_level.txt").write_text(mod + "\n")


def _pkg_ws(tmp_path, answers, installer=fake_installer):
    data = tmp_path / "data"
    data.mkdir(parents=True)
    (data / "values.csv").write_text("sample,x\na,1\nb,2\n")
    ws = T.Workspace(data, tmp_path / "out")
    ws.settings = {"agent.custom_steps": "on"}
    ws.interactive = True
    seen = []

    def review(req):
        seen.append(req)
        return answers.pop(0)
    ws.review_handler = review
    ws.extensions_home = tmp_path / "home"
    ws.extensions_installer = installer
    ws.pypi_fetch = lambda url: json.dumps({"info": {"summary": "A tiny helper", "license_expression": "MIT",
                                                     "requires_python": ">=3.9"},
                                            "urls": [{"filename": "x.whl", "digests": {"sha256": "ab" * 32}}]}).encode()
    return ws, seen


def test_request_package_card_decline_then_approve(tmp_path):
    ws, seen = _pkg_ws(tmp_path, [{"decision": "reject", "comment": "not now"}, {"decision": "approve"}])
    text, err = T.execute(ws, "request_package", {"name": "tinypkg", "version": "1.0.0", "reason": "for a fit"})
    assert not err and json.loads(text)["approved"] is False
    card = seen[0]
    assert card["kind"] == "package" and card["name"] == "tinypkg" and card["version"] == "1.0.0"
    assert card["license"] == "MIT" and card["pypi"] == "https://pypi.org/project/tinypkg/1.0.0/"
    assert card["reason"] == "for a fit" and "extensions environment" in card["help"]
    text, err = T.execute(ws, "request_package", {"name": "tinypkg", "version": "1.0.0", "reason": "again"})
    assert err and "declined" in text                       # not asked again
    for bad in ({"name": "https://evil.example/x.tar.gz", "version": "1"}, {"name": "ok", "version": ">=1.0"},
                {"name": "pkg[extra]", "version": "1.0"}):
        text, err = T.execute(ws, "request_package", {**bad, "reason": "r"})
        assert err, bad
    text, err = T.execute(ws, "request_package", {"name": "other-pkg", "version": "2.1", "reason": "a model"})
    got = json.loads(text)
    assert not err and got["approved"] and got["import"] == ["other_pkg"]
    sets = list((tmp_path / "home" / "environments" / "extensions").glob("*/extensions.json"))
    assert len(sets) == 1
    doc = json.loads(sets[0].read_text())
    assert doc["pins"] == [{"name": "other-pkg", "version": "2.1"}] and doc["dists"][0]["sha256"]
    assert doc["approved"][0]["license"] == "MIT"
    # custom steps import it; the app's own process does not have it
    text, err = T.execute(ws, "custom_step", {"name": "uses_ext", "purpose": "double a value with the extension",
                                              "code": "import other_pkg\nresults['doubled'] = other_pkg.double(21)"})
    assert not err, text
    assert ws.store.get("custom/uses_ext/doubled").value == 42
    with pytest.raises(ImportError):
        __import__("other_pkg")
    # recorded: environment.json, the custom step's recipe, the methods and reproduce.py
    ws.save_state()
    from benchanalyst import environment as env_mod
    from benchanalyst import methods as methods_mod
    env_mod.write_run_record(ws)
    rec = json.loads((ws.out_dir / "environment.json").read_text())
    assert rec["extensions"]["approved"][0]["name"] == "other-pkg" and rec["extensions"]["dists"][0]["version"] == "2.1"
    recipe = json.loads((ws.out_dir / "recipe.json").read_text())
    assert recipe["custom_steps"][0]["extensions"]["approved"][0]["version"] == "2.1"
    assert "other-pkg 2.1 (MIT" in methods_mod.custom_text(recipe["custom_steps"])
    T.export_reproduction(ws)
    script = (ws.out_dir / "reproduce.py").read_text()
    assert "EXTENSIONS = [{'name': 'other-pkg', 'version': '2.1'}]" in script
    compile(script, "reproduce.py", "exec")


def test_request_package_is_refused_without_someone_to_approve(tmp_path):
    ws, _ = _pkg_ws(tmp_path, [])
    ws.review_handler = None                                 # a batch run, the evaluation, or Auto mode
    text, err = T.execute(ws, "request_package", {"name": "tinypkg", "version": "1.0.0", "reason": "r"})
    assert err and "interactive analysis" in text
    assert not (tmp_path / "home" / "environments").exists()
    ws2, _ = _pkg_ws(tmp_path / "b", [{"decision": "approve"}])
    ws2.settings["agent.extra_packages"] = "off"
    text, err = T.execute(ws2, "request_package", {"name": "tinypkg", "version": "1.0.0", "reason": "r"})
    assert err and "turned off" in text


def test_a_replay_re_adds_only_what_the_source_had_approved(tmp_path):
    ws, _ = _pkg_ws(tmp_path, [{"decision": "approve"}])
    T.execute(ws, "request_package", {"name": "tinypkg", "version": "1.0.0", "reason": "r"})
    from benchanalyst import environment as env_mod
    env_mod.write_run_record(ws)
    replay = T.Workspace(ws.data_dir, tmp_path / "replay")
    replay.replay_src = ws.out_dir
    replay.extensions_home = tmp_path / "home"
    replay.extensions_installer = fake_installer
    text, err = T.execute(replay, "request_package", {"name": "tinypkg", "version": "1.0.0", "reason": "r"})
    assert not err and json.loads(text)["replayed"]
    text, err = T.execute(replay, "request_package", {"name": "tinypkg", "version": "9.9.9", "reason": "r"})
    assert err                                               # another version was never approved


def test_extensions_install_with_uv_from_the_local_cache(tmp_path, monkeypatch):
    """The real installer, offline from uv's cache (decorator 5.3.2, pure Python, not in the app's environment); skipped
    when the cache does not hold it. Never installs into the app's own environment."""
    monkeypatch.setenv("BENCHANALYST_UV_OFFLINE", "1")
    try:
        got = X.ensure([{"name": "decorator", "version": "5.3.2"}], home=tmp_path / "home")
    except X.ExtensionError as e:
        pytest.skip(f"decorator 5.3.2 is not in uv's cache here: {str(e)[:120]}")
    assert any(Path(got["site"], n).exists() for n in ("decorator", "decorator.py")) and got["dists"][0]["version"] == "5.3.2"
    assert "decorator" in got["modules"]
    venv_site = [p for p in sys.path if p.endswith("site-packages")]
    assert not any(Path(p, n).exists() for p in venv_site for n in ("decorator", "decorator.py"))
    again = X.ensure([{"name": "decorator", "version": "5.3.2"}], home=tmp_path / "home")
    assert again["dir"] == got["dir"]                        # the same set is the same folder


# ------------------------------------------------------------------ 5. the environment the app shows
def test_environment_endpoints(tmp_path):
    home = tmp_path / "home"
    app = create_app(home, AgentConfig(max_turns=5))
    c = TestClient(app)
    X.ensure([{"name": "tinypkg", "version": "1.0.0"}], home=home, installer=fake_installer,
             approved=[{"name": "tinypkg", "version": "1.0.0", "license": "MIT"}])
    e = c.get("/api/environment").json()
    assert e["python_version"] == ".".join(map(str, sys.version_info[:3]))
    assert e["benchanalyst_version"] and "lock_sha256" in e
    names = {p["name"] for p in e["key_packages"]}
    assert {"numpy", "pandas", "scipy", "scanpy"} <= names and e["packages"]["numpy"]
    assert e["extensions"][0]["packages"][0] == {"name": "tinypkg", "version": "1.0.0",
                                                 "sha256": e["extensions"][0]["packages"][0]["sha256"]}
    assert e["extensions"][0]["approved"][0]["license"] == "MIT"
    assert "sync_command" in e                                # the Settings panel's fields stay
    # a run's variant, from its environment.json
    rd = home / "runs" / "20261205-000000-abcd"
    rd.mkdir(parents=True)
    rec = {"python": {"version": "3.13.7"}, "benchanalyst": {"version": "0.1.0", "commit": "abc123"},
           "lock": {"sha256": "f" * 64}, "installed": {"numpy": "2.5.5", "scanpy": "1.13.0"},
           "extensions": {"set_sha256": "e" * 64, "approved": [{"name": "tinypkg", "version": "1.0.0"}],
                          "dists": [{"name": "tinypkg", "version": "1.0.0", "sha256": "d" * 64}]}}
    (rd / "environment.json").write_text(json.dumps(rec))
    (rd / "job.json").write_text(json.dumps({"id": rd.name, "title": "x", "status": "finished"}))
    r = c.get(f"/api/runs/{rd.name}/environment").json()
    assert r["python_version"] == "3.13.7" and r["commit"] == "abc123" and r["lock_sha256"] == "f" * 64
    assert r["key_packages"] == [{"name": "scanpy", "version": "1.13.0"}, {"name": "numpy", "version": "2.5.5"}]
    assert r["extensions"][0]["packages"][0]["version"] == "1.0.0" and r["recorded"]
