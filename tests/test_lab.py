"""The lab-facing layer: settings, review checkpoints, the data library, the experiment log, methods,
workflows, the output check, and their web API."""

import json
import os
import shutil
import time

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from benchanalyst import agent
from benchanalyst import settings as sett
from benchanalyst import tools as T
from benchanalyst.agent import AgentConfig
from benchanalyst.explog import ExperimentLog
from benchanalyst.library import Library, describe_folder
from benchanalyst.methods import methods_markdown
from benchanalyst.outputs_check import check, required_outputs
from benchanalyst.web import create_app
from benchanalyst.workflows import Workflows, flow_ops, replay_flow
from conftest import ScriptedClient

PANEL = {"FL1-H": "CD3 FITC", "FL2-H": "CD19 PE", "FL3-H": "PI"}


def _gating(review=True, t_name="T"):
    """A scripted flow analysis; with review, it stops at review_gates and then uses `t_name`."""
    steps = [
        [("flow_load", {}), ("flow_declare_panel", {"panel": PANEL})],
        [("flow_gate", {"name": "dead", "parent": "root", "rules": [{"channel": "PI", "op": ">", "threshold": "auto"}]})],
        [("flow_combine", {"name": "live", "include": ["root"], "exclude": ["dead"]})],
        [("flow_gate", {"name": "T", "parent": "live", "rules": [{"channel": "CD3", "op": ">", "threshold": "auto"}]})],
    ]
    if review:
        steps.append([("review_gates", {"note": "check the CD3 cut"})])
    steps += [
        [("flow_metric", {"name": "pct_t_of_live", "numerator": t_name, "denominator": "live"})],
        [("write_metrics_csv", {"filename": "summary.csv", "columns": {"pct_t_of_live": "pct_t_of_live"}})],
        [("verify", {})],
        lambda m: [("acknowledge", {"key": f["key"], "handling": "noted"})
                   for f in json.loads(m[-1]["content"]).get("open_findings", [])] or [("flow_tree", {})],
        [("finish", {"report": "T cells: [[flow/metric/pct_t_of_live/s1]], [[flow/metric/pct_t_of_live/s2]] and "
                               "[[flow/metric/pct_t_of_live/s3]] of live cells."})],
    ]
    return steps


# ---------------------------------------------------------------- settings
def test_settings_check_and_pin(flow_dir, tmp_path):
    with pytest.raises(sett.SettingError):
        sett.coerce("scrna.max_pct_mito", 150)
    with pytest.raises(sett.SettingError):
        sett.coerce("ihc.segment_method", "magic")
    with pytest.raises(sett.SettingError):
        sett.coerce("no.such", 1)
    assert sett.coerce("scrna.remove_doublets", "yes") is True and sett.coerce("scrna.n_hvg", "3000") == 3000
    assert sett.merge({"scrna.n_hvg": 2000}, {"scrna.n_hvg": 3000}) == {"scrna.n_hvg": 3000}
    ws = T.Workspace(flow_dir.path, tmp_path / "run")
    ws.settings = {"flow.transform_cofactor": 5.0}
    T.execute(ws, "flow_load", {})
    text, err = T.execute(ws, "flow_set_transform", {"channel": "FL1-H", "kind": "asinh", "cofactor": 150})
    assert not err and "user_settings" in text and ws.flow.transforms["FL1-H"]["cofactor"] == 5.0
    assert "Arcsinh cofactor" in sett.prompt_section(ws.settings)
    eff = {s["key"]: s for s in sett.effective({"scrna.n_hvg": 3000})}
    assert eff["scrna.n_hvg"]["pinned"] and eff["scrna.n_hvg"]["value"] == 3000 and not eff["scrna.n_pcs"]["pinned"]


# ------------------------------------------------------------ output check
def test_required_outputs_parse_and_check(tmp_path):
    sheet = ("Files: `plate.csv` is the export.\n\n1. Write `predictions.csv` with columns\n   "
             "`subject,event_index,population`.\n2. Report the values in `summary.csv` with columns `layer,density`.")
    req = required_outputs(sheet, ["plate.csv"])
    assert req == {"predictions.csv": ["subject", "event_index", "population"], "summary.csv": ["layer", "density"]}
    (tmp_path / "summary.csv").write_text("sample,density\nA,1\n")
    probs = {p["file"]: p for p in check(sheet, tmp_path)}
    assert probs["predictions.csv"]["problem"] == "not written" and probs["summary.csv"]["missing_columns"] == ["layer"]


def test_required_outputs_skip_file_name_patterns():
    # The dual-luciferase sheet (eval/public_agent_suite.py): `_reads.csv` there is part of the input files' names,
    # and was read as a required output, so the run could not finish (eval/QWEN4-MATRIX-NOTES.md, item 4).
    sheet = ("Each `*_reads.csv` gives the raw luminescence per well, `*_map.csv` the construct in each well.\n\n"
             "Write `readthrough.csv` with columns `plate,construct,readthrough_pct` (one row per construct pair and "
             "plate; plate = the file prefix without `luc_` and `_reads.csv`, e.g. `figure_1a_rep_1`), and save "
             "`<plate>_ratios.csv` for each plate.")
    inputs = ["luc_figure_1a_rep_1_reads.csv", "luc_figure_1a_rep_1_map.csv"]
    assert required_outputs(sheet, inputs) == {"readthrough.csv": ["plate", "construct", "readthrough_pct"]}


# --------------------------------------------------------- review checkpoints
def test_review_gates_adjust_and_rename(flow_dir, tmp_path):
    seen = []

    def reviewer(req):
        seen.append(req)
        assert req["kind"] == "gates" and {"dead", "T"} <= {g["name"] for g in req["gates"]}
        assert all(os.path.exists(tmp_path / "run" / f) for g in req["gates"] for f in g["figures"])
        return {"decision": "adjust", "changes": [{"gate": "T", "channel": "FL1-H", "threshold": 600}],
                "renames": {"T": "T_cells"}, "comment": "cut higher"}
    events = []
    meta = agent.analyze(flow_dir.path, tmp_path / "run", AgentConfig(max_turns=20, interactive=True),
                         client=ScriptedClient(_gating(t_name="T_cells")), review_handler=reviewer,
                         event_log=lambda k, **f: events.append((k, f)))
    assert meta["finished"], meta
    rec = json.loads((tmp_path / "run" / "recipe.json").read_text())["flow"]["ops"]
    t_gate = [o for o in rec if o["op"] == "gate" and o["name"] == "T_cells"]
    assert t_gate and t_gate[-1]["rules"][0]["threshold"] == 600
    rep = (tmp_path / "run" / "report.md").read_text()
    assert "Reviewed by the scientist" in rep and "T -> T_cells" in rep and "cut higher" in rep
    assert events and events[0][0] == "review" and events[0][1]["decision"] == "adjust"
    # the higher cut gives fewer T cells than the truth of the generator's split
    s = pd.read_csv(tmp_path / "run" / "summary.csv").set_index("subject")
    lab = flow_dir.truth["s2"]
    assert s.loc["s2", "pct_t_of_live"] < 100 * (lab[lab != "dead"] == "T").mean() + 1
    assert "reviewed by the investigator" in methods_markdown(tmp_path / "run")


def test_review_tools_hidden_in_batch():
    names = {s["function"]["name"] for s in T.schemas()}
    assert "review_gates" not in names and "review_labels" not in names
    assert "review_gates" in {s["function"]["name"] for s in T.schemas(interactive=True)}


# -------------------------------------------------------- library and log
def test_library_scan_and_where_results_go(flow_dir, tmp_path):
    root = tmp_path / "share"
    shutil.copytree(flow_dir.path, root / "2026-11 blood" / "flow")
    (root / "2026-11 blood" / "notes").mkdir()
    (root / "2026-11 blood" / "notes" / "todo.txt").write_text("x")
    (root / "ro").mkdir()
    (root / "ro" / "a.fcs").write_bytes((flow_dir.path / "s1.fcs").read_bytes())
    assert describe_folder(root / "2026-11 blood" / "notes") is None
    lib = Library(tmp_path / "home")
    r = lib.add_root(str(root))
    with pytest.raises(ValueError):
        lib.add_root(str(root / "ro"))           # inside a root already in the library
    res = lib.scan()
    exps = {e["relpath"]: e for e in lib.experiments()}
    assert res["experiments"] == 2 and set(exps) == {"2026-11 blood/flow", "ro"}
    e = exps["2026-11 blood/flow"]
    assert e["assays"] == ["flow"] and e["files_by_assay"]["flow"] == 3 and e["sheet"] == "task.md"
    assert lib.ba_dir(e["id"]) == root / "2026-11 blood" / "flow" / "BenchAnalyst"
    lib.scan()                                    # the BenchAnalyst folder is not an experiment
    assert len(lib.experiments()) == 2
    if os.geteuid() != 0:                         # a read-only experiment folder: results go to home
        os.chmod(root / "ro", 0o555)
        try:
            ro = exps["ro"]["id"]
            assert lib.ba_dir(ro) == tmp_path / "home" / "experiments" / ro
        finally:
            os.chmod(root / "ro", 0o755)
    lg = lib.log(e["id"])
    lg.add("note", text="stained on Monday")
    assert "stained on Monday" in lg.md.read_text() and lg.events()[0]["kind"] == "note"
    lib.remove_root(r["id"])
    assert lib.experiments() == [] and (root / "2026-11 blood" / "flow" / "s1.fcs").exists()


def test_log_is_append_only(tmp_path):
    lg = ExperimentLog(tmp_path / "BA", "blood")
    lg.add("run_started", run="r1", title="first", model="m", version="0.1")
    lg.add("review", run="r1", title="Check the gating", decision="adjust",
           changes=[{"gate": "T", "channel": "CD3", "threshold": 600}])
    lines = (tmp_path / "BA" / "log.jsonl").read_text().splitlines()
    assert len(lines) == 2
    md = lg.md.read_text()
    assert "Analysis started" in md and "**adjust**" in md and "T on CD3 -> 600" in md


# ---------------------------------------------------------- workflows
def test_workflow_save_and_replay(flow_dir, tmp_path):
    meta = agent.analyze(flow_dir.path, tmp_path / "run", AgentConfig(max_turns=20),
                         client=ScriptedClient(_gating(review=False)))
    assert meta["finished"]
    W = Workflows(tmp_path / "home")
    wf = W.save_from_run(tmp_path / "run", "T cells in blood", "PI then CD3")
    assert wf["assays"] == ["flow"] and any(p["key"].startswith("gate:T:") for p in wf["parameters"])
    assert W.list()[0]["slug"] == "t-cells-in-blood" and W.get("t-cells-in-blood")["steps"]
    ops = flow_ops(wf, {"gate:T:FL1-H (CD3 FITC)": "auto"})
    assert [o for o in ops if o["op"] == "gate" and o["name"] == "T"][0]["rules"][0]["threshold"] == "auto"
    m = replay_flow(wf, flow_dir.path, tmp_path / "replayed")
    assert m["finished"] and not m["errors"] and m["model"] is None
    a = pd.read_csv(tmp_path / "run" / "summary.csv").set_index("subject")["pct_t_of_live"]
    b = pd.read_csv(tmp_path / "replayed" / "metrics.csv").set_index("sample")["pct_t_of_live"]
    assert (abs(a - b) < 1.0).all()
    assert (tmp_path / "replayed" / "METHODS.md").exists() and "applied without the model" in \
        (tmp_path / "replayed" / "report.md").read_text()


# --------------------------------------------------------------- web API
def _wait(c, jid, on_review=None, timeout=20):
    t0 = time.time()
    while time.time() - t0 < timeout:
        st = c.get(f"/api/runs/{jid}").json()
        if st.get("review") and on_review:
            assert c.post(f"/api/runs/{jid}/review", json=on_review(st["review"])).json()["ok"]
        if st["status"] in ("finished", "stopped", "error"):
            return st
        time.sleep(0.05)
    raise AssertionError(f"run {jid} did not finish: {st}")


def test_web_library_review_methods_workflow(flow_dir, tmp_path):
    root = tmp_path / "share"
    shutil.copytree(flow_dir.path, root / "exp1")
    client = ScriptedClient(_gating())
    app = create_app(tmp_path / "home", AgentConfig(max_turns=20), client_factory=lambda: client)
    c = TestClient(app)
    assert c.post("/api/library/roots", json={"path": "relative/path"}).status_code == 400
    lib = c.post("/api/library/roots", json={"path": str(root), "label": "lab share"}).json()
    assert lib["roots"][0]["n_experiments"] == 1
    exp = c.get("/api/library/experiments").json()["experiments"][0]
    eid = exp["id"]
    assert c.post(f"/api/library/experiments/{eid}/notes", json={"text": "new antibody lot"}).status_code == 200
    bad = c.put(f"/api/library/experiments/{eid}/settings", json={"values": {"scrna.n_pcs": 1}})
    assert bad.status_code == 400
    ok = c.put(f"/api/library/experiments/{eid}/settings", json={"values": {"flow.review_gates": True}}).json()
    assert ok["values"] == {"flow.review_gates": True}
    jid = c.post(f"/api/library/experiments/{eid}/runs", json={"title": "first pass"}).json()["id"]
    st = _wait(c, jid, on_review=lambda req: {"decision": "approve", "comment": "looks right"})
    assert st["status"] == "finished", st
    assert st["experiment"] == eid and st["reviews"][0]["response"]["decision"] == "approve"
    assert (root / "exp1" / "BenchAnalyst" / "runs" / jid / "report.md").exists()
    det = c.get(f"/api/library/experiments/{eid}").json()
    kinds = [e["kind"] for e in det["log"]]
    assert kinds[:2] == ["note", "settings"] and "run_started" in kinds and "review" in kinds and "run_finished" in kinds
    assert det["runs"][0]["id"] == jid and any(f["name"] == "s1.fcs" for f in det["files"])
    m = c.get(f"/api/runs/{jid}/methods").json()
    assert "Flow cytometry" in m["markdown"] and "approved by the investigator" in m["markdown"]
    wf = c.post("/api/workflows", json={"run": jid, "name": "Blood T cells"}).json()
    assert wf["slug"] == "blood-t-cells" and c.get("/api/workflows").json()["workflows"][0]["name"] == "Blood T cells"
    rid = c.post(f"/api/library/experiments/{eid}/runs",
                 json={"workflow": "blood-t-cells", "mode": "replay"}).json()["id"]
    st2 = _wait(c, rid)
    assert st2["status"] == "finished" and "metrics.csv" in st2["outputs"]
    log = c.get(f"/api/library/experiments/{eid}/log").json()
    assert "workflow_saved" in [e["kind"] for e in log["events"]] and "Saved as workflow" in log["markdown"]
    s = c.get("/api/settings", params={"experiment": eid}).json()
    assert any(x["key"] == "flow.review_gates" and x["pinned"] for x in s["settings"])


# ------------------------------------------------- final figures, new versions
def test_final_figures_from_a_run(flow_dir, tmp_path):
    from benchanalyst.figures import build
    steps = _gating(review=False)
    steps.insert(4, [("record_conditions", {"conditions": {"s1": {"genotype": "WT"}, "s2": {"genotype": "WT"},
                                                          "s3": {"genotype": "KO"}}})])
    meta = agent.analyze(flow_dir.path, tmp_path / "run", AgentConfig(max_turns=20), client=ScriptedClient(steps))
    assert meta["finished"]
    m = build(tmp_path / "run")
    ids = [p["id"] for p in m["panels"]]
    assert "flow_gating" in ids and "flow_pct_t_of_live" in ids and m["group_field"] == "genotype"
    p = next(p for p in m["panels"] if p["id"] == "flow_pct_t_of_live")
    assert "(n = 2 WT, 1 KO)" in p["legend"] and "error bars, SD" in p["legend"]    # research §1.2 legend template
    for ext in ("svg", "pdf", "png"):
        assert (tmp_path / "run" / p["files"][ext]).stat().st_size > 1000
    m2 = build(tmp_path / "run", {"palette": "grayscale", "group_order": ["KO", "WT"], "exclude_panels": ["flow_gating"],
                                  "labels": {"flow_pct_t_of_live": {"title": "T cells", "ylabel": "% of live"}}})
    assert m2["shown"][0] == "flow_pct_t_of_live" and "flow_gating" not in m2["shown"]
    assert "T cells" in (tmp_path / "run" / "final_figures" / "LEGENDS.md").read_text()
    with pytest.raises(ValueError):
        build(tmp_path / "run", {"palette": "neon"})


def test_regate_makes_a_new_version_without_the_model(flow_dir, tmp_path):
    from benchanalyst.revise import gate_summary_for_run, regate, revise_instructions
    meta = agent.analyze(flow_dir.path, tmp_path / "run", AgentConfig(max_turns=20),
                         client=ScriptedClient(_gating(review=False)))
    assert meta["finished"]
    gates = gate_summary_for_run(tmp_path / "run", tmp_path / "tmp")
    t = next(g for g in gates if g["name"] == "T")
    assert t["rules"][0]["hist"]["samples"]["s1"]["n"] > 1000
    m = regate(tmp_path / "run", tmp_path / "v2", [{"gate": "T", "channel": "FL1-H", "threshold": 700}])
    assert m["finished"] and m["parent"] == "run" and not m["errors"], m
    a = pd.read_csv(tmp_path / "run" / "summary.csv").set_index("subject")["pct_t_of_live"]
    b = pd.read_csv(tmp_path / "v2" / "summary.csv").set_index("subject")["pct_t_of_live"]
    assert (b < 0.7 * a).all()        # a cut through the middle of the T population (CD3 ~ 700) drops T cells
    rep = (tmp_path / "v2" / "report.md").read_text()
    assert "New version" in rep and "700" in rep
    txt = revise_instructions(tmp_path / "run", "use a higher CD3 cut")
    assert "use a higher CD3 cut" in txt and "Gate T inside live" in txt


def test_web_gates_regate_revise_and_figures(flow_dir, tmp_path):
    client = ScriptedClient(_gating(review=False) + _gating(review=False))
    app = create_app(tmp_path / "home", AgentConfig(max_turns=20), client_factory=lambda: client)
    c = TestClient(app)
    jid = c.post("/api/runs/local", json={"paths": [str(flow_dir.path)], "title": "first"}).json()["id"]
    assert _wait(c, jid)["status"] == "finished"
    g = c.get(f"/api/runs/{jid}/gates").json()["gates"]
    assert any(x["name"] == "T" and x["rules"][0]["hist"] for x in g)
    rid = c.post(f"/api/runs/{jid}/regate", json={"changes": [{"gate": "T", "channel": "FL1-H", "threshold": 650}]}).json()["id"]
    st = _wait(c, rid)
    assert st["status"] == "finished" and st["parent"] == jid and st["meta"]["mode"] == "regate"
    assert c.get(f"/api/runs/{jid}").json()["versions"][0]["id"] == rid
    vid = c.post(f"/api/runs/{jid}/revise", json={"request": "gate T cells more strictly"}).json()["id"]
    st2 = _wait(c, vid)
    assert st2["status"] == "finished" and st2["parent"] == jid
    assert "gate T cells more strictly" in client.seen[-1][0]["content"]       # the request reached the agent
    f = c.get(f"/api/runs/{jid}/final-figures").json()
    assert f["panels"] and c.get(f"/runs/{jid}/files/{f['panels'][0]['files']['svg']}").status_code == 200
    f2 = c.put(f"/api/runs/{jid}/final-figures/style", json={"style": {"error": "sem"}}).json()
    assert f2["style"]["error"] == "sem"
    assert c.get(f"/api/runs/{jid}/final-figures/archive").status_code == 200


# ------------------------------------------------------- projects and detection
def _mixed_project(root, flow_src):
    from benchanalyst.synth_elisa import make_plate
    from benchanalyst.synth_if import make_if_images
    from benchanalyst.synth_platereader import make_task as make_plates
    from benchanalyst.synth_qpcr import make_run
    from benchanalyst.synth_westernblot import make_blot
    shutil.copytree(flow_src, root / "flow_blood")
    make_plate(root / "elisa_il6", seed=3)
    make_run(root / "qpcr_lps", seed=1)
    make_plates(root / "viability", seed=1)
    make_blot(root / "wb_pakt", seed=1)
    make_if_images(root / "if_gfp", seed=1, n_images=2)
    (root / "flow_noshet").mkdir()
    shutil.copy(flow_src / "s1.fcs", root / "flow_noshet" / "a.fcs")


def test_detect_every_assay_from_contents(flow_dir, tmp_path):
    from benchanalyst.detect import detect_folder
    _mixed_project(tmp_path, flow_dir.path)
    want = {"flow_blood": "flow", "elisa_il6": "elisa", "qpcr_lps": "qpcr", "viability": "platereader",
            "wb_pakt": "westernblot", "if_gfp": "if", "flow_noshet": "flow"}
    for folder, assay in want.items():
        d = detect_folder(tmp_path / folder)
        assert d["assay"] == assay, (folder, d["assay"], d["evidence"])
        assert d["evidence"] and d["draft_sheet"].startswith(f"# {folder}")
    d = detect_folder(tmp_path / "flow_blood")
    assert d["samples"] == ["s1", "s2", "s3"] and d["panel"]["FL1-H"] == "CD3 FITC" and d["confidence"] == "high"
    nos = detect_folder(tmp_path / "flow_noshet")
    assert any("no experiment sheet" in i for i in nos["issues"]) and "FL1-H: CD3 FITC" in nos["draft_sheet"]


def test_project_scan_override_draft_and_analyze_all(flow_dir, tmp_path):
    root = tmp_path / "study"
    _mixed_project(root, flow_dir.path)
    client = ScriptedClient(_gating(review=False))
    app = create_app(tmp_path / "home", AgentConfig(max_turns=20), client_factory=lambda: client)
    c = TestClient(app)
    p = c.post("/api/projects", json={"path": str(root), "name": "Ifng study", "description": "all assays"}).json()
    assert p["label"] == "Ifng study" and p["n_experiments"] == 7
    assert p["by_assay"] == {"flow": 2, "elisa": 1, "qpcr": 1, "platereader": 1, "westernblot": 1, "if": 1}
    d = c.get(f"/api/projects/{p['id']}").json()
    rows = {e["name"]: e for e in d["experiments"]}
    assert rows["wb_pakt"]["detected"]["confidence"] == "high" and rows["flow_noshet"]["sheet"] is None
    eid = rows["if_gfp"]["id"]
    assert c.put(f"/api/library/experiments/{eid}/assay", json={"assay": "nonsense"}).status_code == 400
    assert c.put(f"/api/library/experiments/{eid}/assay", json={"assay": "ihc"}).json()["override"] == "ihc"
    c.post(f"/api/projects/{p['id']}/scan")                       # a rescan keeps the scientist's correction
    assert c.get(f"/api/library/experiments/{eid}").json()["experiment"]["assays"][0] == "ihc"
    nid = rows["flow_noshet"]["id"]
    assert c.post(f"/api/library/experiments/{nid}/draft-sheet").json()["sheet"] == "experiment.md"
    assert "FL1-H: CD3 FITC" in (root / "flow_noshet" / "experiment.md").read_text()
    assert c.post(f"/api/library/experiments/{nid}/draft-sheet").status_code == 409
    q = c.post(f"/api/projects/{p['id']}/analyze", json={"experiments": [rows["flow_blood"]["id"]]}).json()
    assert q["queued"] == [rows["flow_blood"]["id"]]
    for _ in range(200):
        d = c.get(f"/api/projects/{p['id']}").json()
        lr = next(e for e in d["experiments"] if e["name"] == "flow_blood")["latest"]
        # the activity entry is written just after the status: wait for both
        if lr and lr["status"] == "finished" and any(ev["kind"] == "run_finished" for ev in d["activity"]):
            break
        time.sleep(0.05)
    assert lr and lr["status"] == "finished"
    assert any(ev["kind"] == "run_finished" for ev in d["activity"])
    assert "Flow cytometry" in client.seen[0][0]["content"]       # the identified assay reached the agent


def test_regate_keeps_earlier_review_decisions(flow_dir, tmp_path):
    """A review that renamed T to Tcell and moved the dead cut: a later new version (no model) keeps both, and the
    scientist's new change, written with the current name, applies to the gate made before the rename."""
    from benchanalyst.revise import regate
    resp = {"decision": "adjust", "changes": [{"gate": "dead", "channel": "PI", "threshold": 450}],
            "renames": {"T": "Tcell"}}
    meta = agent.analyze(flow_dir.path, tmp_path / "run", AgentConfig(max_turns=20, interactive=True),
                         client=ScriptedClient(_gating(review=True, t_name="Tcell")), review_handler=lambda r: resp)
    assert meta["finished"], meta
    rv = json.loads((tmp_path / "run" / "reviews.json").read_text())
    assert rv[0]["applied"]["renames"] == {"T": "Tcell"}
    m = regate(tmp_path / "run", tmp_path / "v2", [{"gate": "Tcell", "channel": "FL1-H", "threshold": 700}])
    assert m["finished"] and not m["errors"], m
    ops = json.loads((tmp_path / "v2" / "recipe.json").read_text())["flow"]["ops"]
    by = {o.get("name"): o for o in ops if o["op"] == "gate"}
    assert "Tcell" in by and "T" not in by
    assert by["dead"]["rules"][0]["threshold"] == 450                       # the earlier review's cut is kept
    assert by["Tcell"]["rules"][0]["threshold"] == 700                      # the new change, by the current name
