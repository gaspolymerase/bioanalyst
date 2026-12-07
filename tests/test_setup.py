"""Stage scoping (Raw data and Labeling show only the analysis's own files and samples), the Labeling sheet with its
assistant, and the start sheet with the focus question (redesign items 3C and 4A)."""

import json
import shutil
import time

import numpy as np
from fastapi.testclient import TestClient

from benchanalyst import tools as T
from benchanalyst.agent import AgentConfig
from benchanalyst.datafiles import data_files
from benchanalyst.web import create_app
from conftest import ScriptedClient, synth_sample, write_fcs
from test_agent import _steps

REPORT = ("T cells were [[flow/metric/pct_t_of_live/s1]], [[flow/metric/pct_t_of_live/s2]] and "
          "[[flow/metric/pct_t_of_live/s3]] of live cells.")


def _wait(c, jid, t=60):
    t0 = time.time()
    while time.time() - t0 < t:
        st = c.get(f"/api/runs/{jid}").json()
        if st["status"] in ("finished", "stopped", "error"):
            return st
        time.sleep(0.05)
    return st


# ------------------------------------------------------------------ 1. stage scoping
def test_data_files_leave_out_earlier_analyses_and_hidden_folders(tmp_path):
    from benchanalyst.assays.westernblot import find_images
    from benchanalyst.synth_westernblot import make_blot
    d = tmp_path / "blot"
    make_blot(d, seed=1)
    old = d / "BenchAnalyst" / "runs" / "20261101-000000-aaaa"
    (old / "artifacts").mkdir(parents=True)
    shutil.copy(sorted(d.glob("*.tif"))[0], old / "artifacts" / "wb__fig__lanes.png")    # an earlier run's figure
    (d / ".adjust").mkdir()
    (d / ".adjust" / "x.png").write_bytes(b"x")
    (d / "day2").mkdir()
    shutil.copy(sorted(d.glob("*.tif"))[0], d / "day2" / "extra.tif")
    ws = T.Workspace(d, tmp_path / "out")
    names = ws.file_names()
    assert not any(n.startswith(("BenchAnalyst", ".adjust")) for n in names), names
    assert "day2/extra.tif" in names                                    # a plain subfolder is still the folder's data
    imgs = [p.relative_to(d).as_posix() for p in find_images(d)]
    assert not any("BenchAnalyst" in n or ".adjust" in n for n in imgs) and "day2/extra.tif" in imgs
    assert "day2/extra.tif" not in [p.relative_to(d).as_posix() for p in data_files(d, exclude=[d / "day2"])]


def _share(flow_dir, tmp_path):
    """A lab share: experiment A (s1-s3) with another experiment B nested in it and a stray FCS in A's BenchAnalyst
    folder (where earlier analyses keep their files)."""
    share = tmp_path / "share"
    a = share / "A"
    shutil.copytree(flow_dir.path, a)
    (a / "B").mkdir()
    x, _ = synth_sample(np.random.default_rng(9), frac_t=0.4)
    write_fcs(a / "B" / "b1.fcs", x)
    (a / "BenchAnalyst" / "old").mkdir(parents=True)
    write_fcs(a / "BenchAnalyst" / "old" / "zz.fcs", x)
    return share, a


def test_raw_and_labeling_show_only_this_analysis(flow_dir, tmp_path):
    share, a = _share(flow_dir, tmp_path)
    steps = _steps(REPORT)
    # the sheet names a sample of another experiment: its conditions are recorded, but it is not this analysis's
    steps.insert(3, [("record_conditions", {"conditions": {"s1": {"genotype": "WT"}, "s2": {"genotype": "KO"},
                                                           "s3": {"genotype": "KO"}, "x9": {"genotype": "WT"}}})])
    client = ScriptedClient(steps)
    c = TestClient(create_app(tmp_path / "home", AgentConfig(max_turns=30), client_factory=lambda: client))
    c.post("/api/library/roots", json={"path": str(share)})
    exps = {e["name"]: e["id"] for e in c.get("/api/library/experiments").json()["experiments"]}
    assert {"A", "B"} <= set(exps)
    jid = c.post(f"/api/library/experiments/{exps['A']}/runs", json={"title": "A"}).json()["id"]
    st = _wait(c, jid)
    assert st["status"] == "finished", (st["meta"], [x for x in st["steps"] if x["error"]])
    rec = json.loads((tmp_path / "home" / "runs" / jid / "recipe.json").read_text())
    loaded = set()
    for o in rec["flow"]["ops"]:
        loaded |= set(o.get("samples") or [])
    assert loaded == {"s1", "s2", "s3"}                     # never B's b1 or the stray zz
    files = [f["name"] for f in c.get(f"/api/runs/{jid}/inputs").json()["files"]]
    assert files == ["s1.fcs", "s2.fcs", "s3.fcs", "task.md"], files
    labels = c.get(f"/api/runs/{jid}/labels").json()["labels"]
    assert set(labels) == {"s1", "s2", "s3"}, labels        # x9 is not a sample of this analysis
    assert labels["s2"]["group"] == "KO"


def test_raw_stage_of_an_older_run_leaves_out_nested_experiments(flow_dir, tmp_path):
    share, a = _share(flow_dir, tmp_path)
    home = tmp_path / "home"
    c = TestClient(create_app(home, AgentConfig()))
    c.post("/api/library/roots", json={"path": str(share)})
    rid = "20261101-000000-abcd"                            # analyzed in place before the fix
    (home / "runs" / rid).mkdir(parents=True)
    (home / "runs" / rid / "job.json").write_text(json.dumps({"id": rid, "title": "old", "data_dir": str(a)}))
    got = c.get(f"/api/runs/{rid}/inputs").json()
    assert [f["name"] for f in got["files"]] == ["s1.fcs", "s2.fcs", "s3.fcs", "task.md"]
    rid2 = "20261101-000000-abce"                           # a run with no data folder recorded
    (home / "runs" / rid2).mkdir(parents=True)
    (home / "runs" / rid2 / "job.json").write_text(json.dumps({"id": rid2, "title": "x"}))
    got = c.get(f"/api/runs/{rid2}/inputs").json()
    assert got["files"] == [] and not got["online"]          # not the server's working folder


# ------------------------------------------------------------------ 2. the Labeling sheet and its assistant
def _wait_edit(c, key, t=60):
    t0 = time.time()
    while time.time() - t0 < t:
        s = c.get(f"/api/analyses/{key}/edit").json()
        if s["current"] is None and s["last"] is not None and not s["queue"]:
            return s["last"]
        time.sleep(0.05)
    raise AssertionError(f"edit did not finish: {s}")


def _labeled_run(flow_dir, tmp_path):
    steps = _steps(REPORT)
    steps.insert(3, [("record_conditions", {"conditions": {"s1": {"genotype": "WT"}, "s2": {"genotype": "KO"},
                                                           "s3": {"genotype": "KO"}}})])
    client = ScriptedClient(steps)
    app = create_app(tmp_path / "home", AgentConfig(max_turns=30), client_factory=lambda: client)
    c = TestClient(app)
    jid = c.post("/api/runs/local", json={"paths": [str(flow_dir.path)], "title": "Blood T cells"}).json()["id"]
    st = _wait(c, jid)
    assert st["status"] == "finished", (st["meta"], [x for x in st["steps"] if x["error"]])
    key = c.get(f"/api/runs/{jid}/analysis").json()["key"]
    return app, c, jid, key, client


def test_sheet_bulk_set_fill_down_validation_and_rerun(flow_dir, tmp_path):
    app, c, jid, key, _ = _labeled_run(flow_dir, tmp_path)
    got = c.get(f"/api/runs/{jid}/sheet").json()
    sh = got["sheet"]
    assert sh["samples"] == ["s1", "s2", "s3"] and sh["fields"] == ["genotype"] and sh["group_field"] == "genotype"
    assert set(sh["suggested"]) == {"s1", "s2", "s3"}            # the agent wrote them: suggested until accepted
    assert got["mode"] == "edit" and got["statistics"]["groups"] == ["KO", "WT"]
    # preview: a new column, a bulk set and one cell; nothing is saved
    ops = [{"op": "add_field", "field": "treatment"},
           {"op": "set", "field": "treatment", "samples": ["s1", "s2"], "value": "vehicle"},
           {"op": "cell", "sample": "s3", "field": "treatment", "value": "anti-CD3"}]
    pv = c.post(f"/api/runs/{jid}/sheet/preview", json={"ops": ops}).json()
    assert [(x["sample"], x["new"]) for x in pv["changes"]] == [("s1", "vehicle"), ("s2", "vehicle"),
                                                                 ("s3", "anti-CD3")]
    assert c.get(f"/api/runs/{jid}/sheet").json()["sheet"]["fields"] == ["genotype"]
    v0 = c.get(f"/api/analyses/{key}/versions").json()["current"]
    # apply: bulk set and fill down (s2's KO copied down onto s3 and s1, in the order selected)
    r = c.post(f"/api/runs/{jid}/sheet/apply", json={"ops": ops + [
        {"op": "fill_down", "field": "genotype", "samples": ["s2", "s3", "s1"]}]}).json()
    assert r["applied"] == v0 + 1
    assert ("s1", "genotype", "WT", "KO") in {(x["sample"], x["field"], x["old"], x["new"]) for x in r["changes"]}
    assert not any(x["sample"] == "s3" and x["field"] == "genotype" for x in r["changes"])   # already KO
    v = c.get(f"/api/analyses/{key}/versions/{r['applied']}").json()
    assert v["kind"] == "labels" and v["stale"] == ["analysis", "results", "figures"]
    assert v["labels"]["s1"]["group"] == "KO" and v["labels"]["s3"]["fields"]["treatment"] == "anti-CD3"
    sh = r["sheet"]
    assert sh["fields"] == ["genotype", "treatment"] and sh["rows"]["s1"]["genotype"] == "KO"
    assert sh["suggested"] == {"s2": ["genotype"]}               # edited cells are the scientist's now
    log = r["edits"][0]
    assert log["version"] == r["applied"] and log["who"] and log["t"] and log["via"] == ["sheet"]
    hist = c.get(f"/api/analyses/{key}/history").json()
    assert any(t.get("stage") == "label" and t.get("version") == r["applied"] for t in hist["turns"])
    # accept the remaining suggestion: recorded, no relabel
    r2 = c.post(f"/api/runs/{jid}/sheet/apply", json={"ops": [{"op": "accept"}]}).json()
    assert r2["sheet"]["suggested"] == {} and r2["field_ops"][0]["op"] == "accept"
    # validation: only this sheet's samples and columns, values the columns take
    for bad in ([{"op": "set", "field": "genotype", "samples": ["s9"], "value": "WT"}],
                [{"op": "set", "field": "strain", "samples": ["s1"], "value": "B6"}],
                [{"op": "cell", "sample": "s1", "field": "control", "value": "maybe"}],
                [{"op": "add_field", "field": "Genotype"}],
                [{"op": "add_field", "field": "group"}],
                [{"op": "rename_field", "field": "control", "to": "role2"}],
                [{"op": "cell", "sample": "s1", "field": "genotype", "value": "x\ny"}],
                [{"op": "explode"}]):
        resp = c.post(f"/api/runs/{jid}/sheet/apply", json={"ops": bad})
        assert resp.status_code == 400, (bad, resp.json())
    # rename a column and compare by another one
    r3 = c.post(f"/api/runs/{jid}/sheet/preview", json={"ops": [
        {"op": "rename_field", "field": "treatment", "to": "drug"}, {"op": "group_field", "field": "drug"}]}).json()
    assert r3["sheet"]["group_field"] == "drug" and r3["labels"]["s3"]["group"] == "anti-CD3"
    # the analysis re-runs with the sheet's labels: they are recorded as its conditions
    labels = c.get(f"/api/analyses/{key}/versions/{r2['applied']}").json()["labels"]
    c.put(f"/api/analyses/{key}/labels", json={"labels": labels, "rerun": True})
    assert _wait_edit(c, key)["status"] == "done"
    new = c.get(f"/api/analyses/{key}/versions").json()["run"]
    rec = json.loads((tmp_path / "home" / "runs" / new / "recipe.json").read_text())
    assert rec["conditions"]["s1"]["genotype"] == "KO" and rec["conditions"]["s3"]["treatment"] == "anti-CD3"
    assert rec["conditions"]["s1"]["group"] == "KO"


def test_assistant_proposals_are_checked_and_fall_back_to_rules(flow_dir, tmp_path):
    app, c, jid, key, client = _labeled_run(flow_dir, tmp_path)
    url = f"/api/runs/{jid}/sheet/propose"
    # the model's reply is not a list of changes ('{"issues": []}' from the scripted critic): simple rules read it
    p = c.post(url, json={"text": "s1 is KO too, the file names are misleading"}).json()
    assert p["via"] == "rules" and not p["refused"] and "rules" in p["note"]
    assert p["changes"] == [{"sample": "s1", "field": "genotype", "old": "WT", "new": "KO"}]
    assert "KO 3" in p["message"]
    assert c.get(f"/api/runs/{jid}/sheet").json()["sheet"]["rows"]["s1"]["genotype"] == "WT"   # nothing changed yet
    for text, want in (("set genotype of s2 and s3 to wt", [("s2", "WT"), ("s3", "WT")]),
                       ("s1-s3 are KO", [("s1", "KO")]),
                       ("mark s2 as blank", [("s2", "blank")]),
                       ("change s3's genotype to WT", [("s3", "WT")])):
        p = c.post(url, json={"text": text}).json()
        assert not p["refused"] and [(x["sample"], x["new"]) for x in p["changes"]] == want, (text, p)
    for text in ("s9 is KO", "set strain of s1 to B6", "hello there"):
        p = c.post(url, json={"text": text}).json()
        assert p["refused"] and not p["changes"], (text, p)
    assert "s9" in c.post(url, json={"text": "s9 is KO"}).json()["reason"]
    # against pending edits: the proposal starts from them
    p = c.post(url, json={"text": "s1 is WT", "ops": [{"op": "cell", "sample": "s1", "field": "genotype",
                                                       "value": "KO"}]}).json()
    assert p["changes"] == [{"sample": "s1", "field": "genotype", "old": "KO", "new": "WT"}]
    # the model: its proposal is used, with the sheet's spelling; a sample or column it invents is refused
    client.critic_reply = ('```json\n{"changes": [{"sample": "s2", "field": "Genotype", "new": "wt"}], '
                           '"message": "ok"}\n```')
    p = c.post(url, json={"text": "s2 is wild type"}).json()
    assert p["via"] == "model" and p["changes"] == [{"sample": "s2", "field": "genotype", "old": "KO", "new": "WT"}]
    client.critic_reply = '{"changes": [{"sample": "s7", "field": "genotype", "new": "WT"}]}'
    p = c.post(url, json={"text": "s7 is WT"}).json()
    assert p["via"] == "model" and p["refused"] and "s7" in p["reason"]
    client.critic_reply = '{"changes": [{"sample": "s1", "field": "strain", "new": "B6"}]}'
    assert c.post(url, json={"text": "s1 is B6"}).json()["refused"]
    # the demo server has no model: rules, and the reply says so
    app.state.labeling_assistant = "rules"
    p = c.post(url, json={"text": "s1 is KO"}).json()
    assert p["via"] == "rules" and "No model" in p["note"]
    # accepting applies the proposal as the assistant's edit, with the words
    ops = [{"op": "cell", "sample": x["sample"], "field": x["field"], "value": x["new"], "via": "assistant:rules"}
           for x in p["changes"]]
    r = c.post(f"/api/runs/{jid}/sheet/apply", json={"ops": ops, "words": "s1 is KO"}).json()
    assert r["applied"] and r["edits"][0]["via"] == ["assistant:rules"] and r["edits"][0]["words"] == "s1 is KO"
    assert "assistant" in c.get(f"/api/analyses/{key}/versions/{r['applied']}").json()["summary"]


def test_checkpoint_sheet_cannot_be_applied_and_marks_suggestions(flow_dir, tmp_path):
    from test_phase2 import _checkpoint_steps
    client = ScriptedClient(_checkpoint_steps(REPORT))
    c = TestClient(create_app(tmp_path / "home", AgentConfig(max_turns=30), client_factory=lambda: client))
    jid = c.post("/api/runs/local", json={"paths": [str(flow_dir.path)], "title": "cp",
                                          "checkpoints": True}).json()["id"]
    t0 = time.time()
    while time.time() - t0 < 30 and not (c.get(f"/api/runs/{jid}").json().get("review") or {}).get("kind"):
        time.sleep(0.05)
    got = c.get(f"/api/runs/{jid}/sheet").json()
    assert got["mode"] == "checkpoint" and got["waiting"] and set(got["sheet"]["suggested"]) == {"s1", "s2", "s3"}
    assert got["sheet"]["fields"] == ["group"] and got["sheet"]["group_field"] == "group"
    pv = c.post(f"/api/runs/{jid}/sheet/preview", json={"ops": [
        {"op": "set", "field": "group", "samples": ["s1"], "value": "KO"}]}).json()
    assert pv["labels"]["s1"]["group"] == "KO"                  # what Confirm sends to the agent
    assert c.post(f"/api/runs/{jid}/sheet/apply", json={"ops": []}).status_code == 409
    c.post(f"/api/runs/{jid}/review", json={"decision": "reject", "comment": "stop"})


# ------------------------------------------------------------------ 3. the start sheet and the focus question
def test_groups_and_questions_from_names_and_sheets():
    from benchanalyst import start_sheet as ss
    det = {"assay": "flow", "label": "Flow cytometry", "samples": ["WT_1", "WT_2", "KO_1", "KO_2"],
           "panel": {"FL1-H": "CD3 FITC", "FL3-H": "PI"},
           "files": [{"name": f"{s}.fcs", "assay": "flow"} for s in ("WT_1", "WT_2", "KO_1", "KO_2")]}
    g = ss.guess_groups(det, ".", "")
    assert g["source"] == "the file names" and [x["name"] for x in g["groups"]] == ["WT", "KO"]
    q = ss.suggestions(det, g)
    assert q[0] == "Do T-cell percentages differ between WT and KO?" and 3 <= len(q) <= 4
    assert q[-1].startswith("Just")
    assert ss.files_line(det, g) == "4 FCS files · Flow cytometry · 2 groups found in the file names"
    det2 = {"assay": "flow", "samples": ["w1", "w2", "w3", "k1", "k2", "k3"], "panel": {}}
    sheet = "Lungs from 6 mice, one FCS file each: w1, w2, w3 wild type; k1, k2, k3 Ifng knockout. Panel: ..."
    g2 = ss.guess_groups(det2, ".", sheet)
    assert g2["source"] == "the experiment sheet"
    assert [(x["name"], x["samples"]) for x in g2["groups"]] == [("wild type", ["w1", "w2", "w3"]),
                                                                ("Ifng knockout", ["k1", "k2", "k3"])]
    for assay in ("elisa", "qpcr", "platereader", "westernblot", "if", "ihc", "scrna", None):
        got = ss.suggestions({"assay": assay, "samples": ["a"]}, None)
        assert 3 <= len(got) <= 4, assay
    assert ss.focus_note("") == "" and "headline" in ss.focus_note("Do T cells differ?")


def test_start_questions_read_right_on_real_data_names():
    """Wording found on the public demo folders: plurals, an ELISA with no analyte named, plate-reader questions by
    what the plate measures, sizing gels, and channel / plate-row tokens of image names taken for groups."""
    from benchanalyst import start_sheet as ss
    flow = {"assay": "flow", "samples": ["s05", "s06"], "panel": {"FL1": "CD45.1 FITC", "FL2": "Ly65/Mac1 PE"}}
    q = ss.suggestions(flow, None)
    assert q[0] == "What share of live cells is donor (CD45.1⁺) in each sample?"
    assert q[1] == "How do myeloid percentages compare across samples?"
    assert ss.suggestions({"assay": "flow", "samples": ["a"], "panel": {"FL1": "CD3"}}, None)[0] == \
        "What share of live cells are T-cells in each sample?"
    q = ss.suggestions({"assay": "elisa", "samples": ["P1"]}, None)
    assert "their the" not in q[0] and q[0].endswith("what are their concentrations?")
    assert "IL-6 concentration" in ss.suggestions({"assay": "elisa", "samples": ["P1"]}, None, "IL-6 ELISA")[0]

    def plate(names, labels=(), sheet=""):
        return ss.suggestions({"assay": "platereader", "samples": list(labels),
                               "files": [{"name": n, "assay": "plate"} for n in names]}, None, sheet)[0]
    assert "protein concentration" in plate(["bca_lys_plate.csv", "bca_lys_map.csv"])
    assert "firefly / renilla" in plate(["luc_figure_1a_rep_1_reads.csv"])
    assert "doubling time" in plate(["plate.csv"], sheet="E. coli growth curve, OD600 every 10 min")
    assert plate(["gdsc_2956_reads.csv"]) == "What is each compound's IC50?"
    gel = {"assay": "gel", "samples": ["gel_0"]}
    assert ss.suggestions(gel, None, "1 Kb Plus ladder in lanes 1 and 14")[0].startswith("What size is each band")
    assert ss.suggestions(gel, None, "WT allele 300 bp, KO allele 450 bp")[0].startswith("Which genotype")
    if_names = [f"Channel{c}-{i:02d}-{r}-{i:02d}" for c in (1, 2) for r in "AB" for i in (1, 2, 3)]
    assert ss.guess_groups({"assay": "if", "samples": if_names}, ".", "") is None
    assert ss.guess_groups({"assay": "if", "samples": ["w1_A01", "w1_A02", "w2_A01", "w2_A02"]}, ".", "") is None
    assert [x["name"] for x in ss._from_names(["A1", "A2", "B1", "B2"])["groups"]] == ["A", "B"]


def test_start_question_reaches_the_agent_and_the_run_header(flow_dir, tmp_path):
    client = ScriptedClient(_steps(REPORT))
    c = TestClient(create_app(tmp_path / "home", AgentConfig(max_turns=30), client_factory=lambda: client))
    det = c.post("/api/setup/stage", json={"paths": [str(flow_dir.path)]}).json()
    assert det["assay"] == "flow" and det["in_place"] and det["samples"] == ["s1", "s2", "s3"]
    assert 3 <= len(det["suggestions"]) <= 4 and "T-cell" in det["suggestions"][0]
    assert det["line"].startswith("3 FCS files · Flow cytometry")
    q = det["suggestions"][0]
    r = c.post(f"/api/setup/{det['token']}/start", json={"question": q, "checkpoints": False}).json()
    st = _wait(c, r["id"])
    assert st["status"] == "finished" and st["focus"]["question"] == q
    system = client.seen[0][0]["content"]
    assert q in system and "headline" in system and "Answer it first" in system
    assert c.get(f"/api/setup/{det['token']}").status_code == 404           # the staging is used up
    # a new version made without the model keeps the question in its header
    key = c.get(f"/api/runs/{r['id']}/analysis").json()["key"]
    c.post(f"/api/analyses/{key}/turns", json={"text": "Set the T cut to 600", "stage": "analysis"})
    assert _wait_edit(c, key)["status"] == "done"
    new = c.get(f"/api/analyses/{key}/versions").json()["run"]
    assert new != r["id"] and c.get(f"/api/runs/{new}").json()["focus"]["question"] == q


def test_start_from_uploaded_files_without_a_sheet_and_with_a_workflow(flow_dir, tmp_path):
    client = ScriptedClient(_steps(REPORT))
    c = TestClient(create_app(tmp_path / "home", AgentConfig(max_turns=30), client_factory=lambda: client))
    files = [("files", (p.name, p.read_bytes(), "application/octet-stream"))
             for p in sorted(flow_dir.path.glob("*.fcs"))]
    det = c.post("/api/setup/upload", files=files, data={"sheet": ""}).json()
    assert det["assay"] == "flow" and not det["in_place"] and not det["has_sheet"]
    r = c.post(f"/api/setup/{det['token']}/start", json={"question": "Which sample has the most T cells?",
                                                         "title": "uploaded", "checkpoints": False}).json()
    st = _wait(c, r["id"])
    assert "Question: Which sample has the most T cells?" in (st["sheet"] or "")      # the draft sheet carries it
    assert "Which sample has the most T cells?" in client.seen[0][0]["content"]
    # a saved workflow starts that workflow (guided), never together with a question
    wf = c.post("/api/workflows", json={"run": r["id"], "name": "Blood T cells"}).json()
    det = c.post("/api/setup/stage", json={"paths": [str(flow_dir.path)]}).json()
    assert any(w["slug"] == wf["slug"] and w["matches"] for w in det["workflows"])
    bad = c.post(f"/api/setup/{det['token']}/start", json={"question": "x?", "workflow": wf["slug"]})
    assert bad.status_code == 400
    client2 = ScriptedClient(_steps(REPORT))
    c2 = TestClient(create_app(tmp_path / "home", AgentConfig(max_turns=30), client_factory=lambda: client2))
    det2 = c2.post("/api/setup/stage", json={"paths": [str(flow_dir.path)]}).json()
    r2 = c2.post(f"/api/setup/{det2['token']}/start", json={"workflow": wf["slug"], "checkpoints": False}).json()
    assert r2["workflow"] == "Blood T cells"
    st2 = _wait(c2, r2["id"])
    assert st2["focus"]["workflow"] == "Blood T cells" and "Blood T cells" in client2.seen[0][0]["content"]


def test_samples_reported_below_range_keep_their_labels(tmp_path, monkeypatch):
    """An ELISA sample below the lowest standard (<LLOQ, no number stored) is still a sample of the run: its label
    must not drop off the Labeling board (found on the real ELISA demo: P1-P5 vanished)."""
    from benchanalyst import figspec, versions
    run = tmp_path / "run"
    run.mkdir()
    (run / "artifacts.json").write_text("{}")
    (run / "meta.json").write_text(json.dumps({"outputs": ["concentrations.csv"]}))
    (run / "concentrations.csv").write_text("sample,conc,status\nP1,,<LLOQ\nP2,500,ok\nP3,600,ok\nControl,9000,ok\n")
    lab = {s: {"group": "sample", "replicate": "technical", "control": "none", "units": "pg/mL", "pair": ""}
           for s in ("P1", "P2", "P3", "Control", "Other")}
    (run / "labels.json").write_text(json.dumps({"samples": lab, "confirmed": True}))
    monkeypatch.setattr(figspec, "catalog", lambda rd: [{"reported": True, "samples": ["P2", "P3", "Control"]}])
    got = versions.labels_from_run(run)
    assert set(got) == {"P1", "P2", "P3", "Control"}           # P1 kept; a sample no table or result names is not
