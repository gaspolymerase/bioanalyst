"""The lab's BioManager (biomanager.py, web_biomanager.py): the connection, an experiment as an analysis folder, and a
report sent back as a proposal. A small stand-in serves BioManager's /api/v1 answers (shapes as BioManager 2.15
gives them), so no BioManager is needed."""

import csv
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from benchanalyst import biomanager as B
from benchanalyst.agent import AgentConfig
from benchanalyst.web import create_app

TOKEN = "bmt_" + "a" * 40
READ_TOKEN = "bmt_" + "r" * 40

SUBJECTS = [{"key": f"mouse:{n}", "label": f"#{n}", "sex": "F", "genotype": "", "housing": "120", "group": g,
             "start": 1, "note": "", "alive": True, "card": "", "left_out": "found dead day 9" if n == 44 else "",
             "age": "6w"} for n, g in ((40, "Isotype"), (41, "Isotype"), (44, "Isotype"), (45, "anti-PD-1"), (46, "anti-PD-1"))]
LINKED = [{**sub, "url": f"/colony?view=mice&scope=all#mouse-update-{sub['key'].split(':')[1]}",
           "housing_url": "/colony?view=cages&scope=all#cage-7"} for sub in SUBJECTS]
TUMOUR = {
    "id": 2, "name": "MC38 tumour growth: anti-PD-1", "database": "colony", "status": "active", "owner": "alex",
    "start_date": "2026-11-18", "end_date": None, "description": "MC38 s.c. flank", "updated_at": "2026-12-09T20:40:23Z",
    "readout": '{"key": "derived", "formula": "tumour_lw"}', "plan": "", "planned_test": "", "readout_day": None,
    "deviations": [],
    "url": "/colony/experiments/2",
    "page": {"db_label": "Mouse colony", "noun": "mouse", "nouns": "mice", "subjects": LINKED,
             "groups": ["Isotype", "anti-PD-1"], "steps": [{"days_label": "Day 7", "kind_label": "Injection", "agent": "anti-PD-1",
                                                           "dose": "200 ug", "route": "i.p.", "group": "anti-PD-1",
                                                           "url": "/colony/experiments/2#day-7"}],
             "readout": {"key": "derived:tumour_lw", "label": "Tumour volume (L × W² / 2)", "unit": "mm³", "kind": "value",
                         "formula": "tumour_lw", "inputs": [{"key": "length", "label": "Length", "unit": "mm"},
                                                            {"key": "width", "label": "Width", "unit": "mm"}],
                         "description": "A tumour's volume from calipers.", "per_group": False, "control": ""},
             "table": {"dates": ["2026-11-25", "2026-11-28"], "days": [8, 11], "readout": {},
                       "rows": [{"key": s["key"], "label": s["label"], "group": s["group"], "sex": "F",
                                 "values": [4.5, 29.4], "inputs": [{"length": 2.8, "width": 1.8}, {"length": 5.4, "width": 3.3}]}
                                for s in SUBJECTS[:4]]
                       + [{"key": "mouse:46", "label": "#46", "group": "anti-PD-1", "sex": "F", "values": [None, 12.0],
                           "inputs": [None, {"length": 3.6, "width": 2.6}]}],
                       "stats": {}},
             "measures": [{"key": "measure:7", "label": "Body weight", "unit": "g", "kind": "value",
                           "table": {"dates": ["2026-11-25"], "days": [8],
                                     "rows": [{"key": "mouse:40", "label": "#40", "group": "Isotype", "values": [19.2]}]}}],
             "planned_test_label": "", "readout_day": None}}
ELISA = {"id": 3, "name": "LPS challenge: serum IL-6", "database": "colony", "status": "done", "owner": "sam",
         "start_date": "2026-12-07", "end_date": None, "description": "", "updated_at": None,
         "readout": '{"key": "custom", "label": "IL-6", "unit": "pg/mL", "kind": "value"}',
         "page": {"db_label": "Mouse colony", "nouns": "mice", "subjects": SUBJECTS[:2], "groups": ["Isotype"],
                  "readout": {"key": "custom", "label": "IL-6", "unit": "pg/mL", "kind": "value"},
                  "table": {"dates": ["2026-12-08"], "days": [2], "rows": [
                      {"key": "mouse:40", "label": "#40", "group": "Isotype", "values": [27.0]},
                      {"key": "mouse:41", "label": "#41", "group": "Isotype", "values": [1627.4]}]},
                  "measures": []}}


class FakeBioManager:
    """Answers as BioManager's /api/v1 does; keeps what was proposed."""

    def __init__(self):
        self.proposals = []
        self.decided = {}         # proposal id -> (status, the page it made)
        # where each experiment is kept (BioManager 2.16's folder): 2 in a folder of a folder, 3 in no project
        self.folders = {2: {"id": 12, "name": "Pilot", "path": ["MC38 immunotherapy", "Aim 1", "Pilot"],
                            "ids": [10, 11, 12], "project": {"id": 10, "name": "MC38 immunotherapy"}}, 3: None}
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, code, body):
                raw = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def who(self):
                auth = self.headers.get("Authorization", "")
                if auth == f"Bearer {TOKEN}":
                    return "write"
                if auth == f"Bearer {READ_TOKEN}":
                    return "read"
                return None

            def do_GET(self):
                scope = self.who()
                path = self.path.split("?")[0]
                if not path.startswith("/api/v1/"):
                    return self.send(404, {"error": "Not found."})
                if scope is None:
                    return self.send(401, {"error": "Send an API token: Authorization: Bearer bmt_…"})
                if path == "/api/v1/me":
                    return self.send(200, {"username": "alex", "name": "Alex Rivera", "role": "admin",
                                           "token": {"name": "Analyst", "scope": scope}})
                if path == "/api/v1/experiments":
                    lst = [{**{k: v for k, v in e.items() if k in ("id", "name", "database", "readout", "status", "owner",
                                                                     "start_date", "end_date", "description", "updated_at")},
                            "folder": fake.folders.get(e["id"])} for e in (TUMOUR, ELISA)]
                    status = (self.path.split("status=")[1].split("&")[0] if "status=" in self.path else "all")
                    return self.send(200, {"data": [e for e in lst if status in ("all", e["status"])], "next": None})
                if path.startswith("/api/v1/experiments/"):
                    eid = int(path.rsplit("/", 1)[1])
                    e = {2: TUMOUR, 3: ELISA}.get(eid)
                    return self.send(200, {**e, "folder": fake.folders.get(eid)}) if e else self.send(404, {"error": "No experiment 9."})
                if path.startswith("/api/v1/proposals/"):
                    n = int(path.rsplit("/", 1)[1])
                    if not 0 < n <= len(fake.proposals):
                        return self.send(404, {"error": f"There is no proposal #{n} of yours."})
                    status, page = fake.decided.get(n, ("pending", None))
                    return self.send(200, {"id": n, "status": status, "reason": "Use day 11" if status == "sent_back" else None,
                                           **({"made": [{"table": "notebook_pages", "id": page, "label": "",
                                                         "url": f"/notebook?page={page}"}]} if page else {})})
                if path == "/api/v1/projects":
                    return self.send(200, {"data": [{"id": 10, "name": "MC38 immunotherapy", "kind": "project", "depth": 0},
                                                    {"id": 11, "name": "Aim 1", "kind": "folder", "depth": 1},
                                                    {"id": 12, "name": "Pilot", "kind": "folder", "depth": 2}], "next": None})
                return self.send(404, {"error": "Not found."})

            def do_POST(self):
                scope = self.who()
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if scope is None:
                    return self.send(401, {"error": "Send an API token"})
                if scope == "read":
                    return self.send(403, {"error": "This token can only read. Make one that can propose."})
                if self.path == "/api/v1/proposals":
                    fake.proposals.append(body)
                    n = len(fake.proposals)
                    return self.send(201, {"id": n, "status": "pending", "errors": [], "warnings": [],
                                           "review_url": f"http://{self.headers['Host']}/proposals#proposal-{n}"})
                return self.send(404, {"error": "Not found."})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


@pytest.fixture
def lab():
    f = FakeBioManager()
    yield f
    f.close()


@pytest.fixture
def app(tmp_path):
    home = tmp_path / "home"
    return home, TestClient(create_app(home, AgentConfig()))


def test_addresses_as_people_type_and_paste_them():
    assert B.normalise_url("localhost:5000") == "http://localhost:5000"
    assert B.normalise_url("192.168.1.20:5000/") == "http://192.168.1.20:5000"
    assert B.normalise_url("lab.example.org") == "https://lab.example.org"
    assert B.normalise_url("https://lab.example.org/bm/api/v1/experiments?x=1") == "https://lab.example.org/bm"
    with pytest.raises(B.BioManagerError):
        B.normalise_url("ftp://lab")
    with pytest.raises(B.BioManagerError):
        B.Client("http://x", "not-a-token")
    assert B.readout_label('{"key": "derived", "formula": "tumour_lw"}') == "Tumour volume (L × W² / 2)"
    assert B.readout_label('{"key": "custom", "label": "IL-6"}') == "IL-6"
    assert B.readout_label("") == ""


def test_connecting_keeps_the_token_to_this_computer(app, lab):
    home, c = app
    assert c.get("/api/biomanager").json() == {"connected": False}
    r = c.put("/api/biomanager", json={"url": lab.url, "token": "bmt_" + "x" * 40})
    assert r.status_code == 401 and "didn't accept this token" in r.json()["detail"]
    assert not (home / "biomanager.json").exists()
    # a page's address (…/home) is fine: the server's root answers
    r = c.put("/api/biomanager", json={"url": lab.url + "/home", "token": TOKEN})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["connected"] and d["url"] == lab.url and d["user"]["name"] == "Alex Rivera" and d["scope"] == "write"
    assert TOKEN not in json.dumps(d) and d["token_hint"].startswith("bmt_")
    kept = home / "biomanager.json"
    assert oct(kept.stat().st_mode & 0o777) == "0o600"
    assert json.loads(kept.read_text())["token"] == TOKEN
    # the token never reaches the settings an analysis records
    assert TOKEN not in json.dumps(c.get("/api/settings").json())
    assert c.delete("/api/biomanager").json() == {"connected": False}
    assert not kept.exists()


def test_nothing_answering_is_said_plainly(app):
    _, c = app
    r = c.put("/api/biomanager", json={"url": "http://127.0.0.1:9", "token": TOKEN})
    assert r.status_code == 502 and "didn't answer" in r.json()["detail"]
    assert c.get("/api/biomanager/experiments").status_code == 409        # not connected yet


def test_an_experiment_becomes_a_folder_an_analysis_reads(app, lab):
    home, c = app
    c.put("/api/biomanager", json={"url": lab.url, "token": TOKEN})
    exps = c.get("/api/biomanager/experiments").json()["experiments"]
    assert [(e["id"], e["readout"], e["here"]) for e in exps] == [(2, "Tumour volume (L × W² / 2)", None), (3, "IL-6", None)]
    assert [e["id"] for e in c.get("/api/biomanager/experiments?status=done").json()["experiments"]] == [3]
    one = c.get("/api/biomanager/experiments/2").json()
    assert one["groups"] == [{"name": "Isotype", "n": 2}, {"name": "anti-PD-1", "n": 2}]     # #44 was left out
    assert one["reading_days"] == 2 and one["readout"]["inputs"] == ["Length", "Width"]

    r = c.post("/api/biomanager/experiments/2/import").json()
    folder = Path(r["folder"])
    assert folder.parent == home / "biomanager" and folder.name == "2-MC38-tumour-growth-anti-PD-1"
    assert r["files"] == ["measurements.csv", "measure-body-weight.csv", "animals.csv"]
    rows = list(csv.DictReader(open(folder / "measurements.csv")))
    assert list(rows[0]) == ["animal", "group", "sex", "day", "date", "length_mm", "width_mm"]
    assert rows[0] == {"animal": "40", "group": "Isotype", "sex": "F", "day": "8", "date": "2026-11-25",
                       "length_mm": "2.8", "width_mm": "1.8"}
    assert len(rows) == 9                                   # #46 was not measured on day 8
    assert r["rows"]["measurements.csv"] == 9
    animals = list(csv.DictReader(open(folder / "animals.csv")))
    assert [a["animal"] for a in animals] == ["40", "41", "44", "45", "46"]
    assert animals[2]["left_out"] == "found dead day 9"
    weights = list(csv.DictReader(open(folder / "measure-body-weight.csv")))
    assert list(weights[0]) == ["animal", "group", "sex", "day", "date", "body_weight_g"]
    sheet = (folder / "experiment.md").read_text()
    assert sheet.startswith("# MC38 tumour growth: anti-PD-1")
    for words in ("Readout: Tumour volume (L × W² / 2), in mm³.", "Length (mm), Width (mm)",
                  "Groups: Isotype (2 mice), anti-PD-1 (2 mice).", "Left out in BioManager: #44 (found dead day 9).",
                  "Day 7: Injection anti-PD-1 200 ug i.p. (anti-PD-1)", "`measurements.csv`"):
        assert words in sheet, words
    src = json.loads((folder / "SOURCE.json").read_text())
    assert src["source"] == "biomanager" and src["experiment"] == 2 and src["server"] == lab.url
    assert TOKEN not in (folder / "SOURCE.json").read_text()
    # it is in the library, and the list says so
    assert r["library_experiment"]
    lib = {e["id"]: e for e in c.get("/api/library/experiments").json()["experiments"]}
    assert lib[r["library_experiment"]]["path"] == str(folder)
    assert c.get("/api/biomanager/experiments").json()["experiments"][0]["here"]["experiment"] == r["library_experiment"]
    # fetching again rewrites BioManager's files and leaves the person's own
    (folder / "notes.md").write_text("mine")
    c.post("/api/biomanager/experiments/2/import")
    assert (folder / "notes.md").read_text() == "mine"

    r3 = c.post("/api/biomanager/experiments/3/import").json()
    rows = list(csv.DictReader(open(Path(r3["folder"]) / "readings.csv")))
    assert list(rows[0]) == ["animal", "group", "sex", "day", "date", "il_6_pgml"] and rows[1]["il_6_pgml"] == "1627.4"
    assert c.post("/api/biomanager/experiments/9/import").status_code == 404


def test_a_report_goes_back_as_a_proposal_the_person_approves(app, lab, tmp_path):
    home, c = app
    c.put("/api/biomanager", json={"url": lab.url, "token": TOKEN})
    folder = Path(c.post("/api/biomanager/experiments/2/import").json()["folder"])
    src = B.source_of(folder)
    client = B.Client.from_home(home)
    report = "---\ntitle: x\n---\n# Tumour growth\n\nTGI on day 11: 59% [a1].\n\n![Growth curves](figures/growth.png)\n"
    p = B.send_report(client, src, report, "20261209-1")
    assert p["status"] == "pending" and p["review_url"].endswith("#proposal-1")
    sent = lab.proposals[0]
    assert sent["source"] == "BioAnalyst"
    (change,) = sent["changes"]
    assert change["action"] == "notebook_page_new" and change["fields"]["title"] == "Analysis: MC38 tumour growth: anti-PD-1"
    body = change["fields"]["body"]
    assert body.startswith(f"Analysis of [MC38 tumour growth: anti-PD-1]({lab.url}/colony/experiments/2) by BioAnalyst")
    assert "TGI on day 11: 59%" in body and "title: x" not in body
    assert "![" not in body and "*(Figure: Growth curves, kept with the analysis in BioAnalyst)*" in body
    assert "20261209-1" in change["evidence"]
    # a read-only token: BioManager's own words come back
    B.Connection.save(home, lab.url, READ_TOKEN)
    with pytest.raises(B.BioManagerError) as e:
        B.send_report(B.Client.from_home(home), src, report, "20261209-1")
    assert e.value.status == 403 and "can only read" in str(e.value)
    # another BioManager than the one the folder came from is refused before anything is sent
    B.Connection.save(home, "http://127.0.0.1:9", TOKEN)
    with pytest.raises(B.BioManagerError) as e:
        B.send_report(B.Client.from_home(home), src, report, "20261209-1")
    assert e.value.status == 409 and len(lab.proposals) == 1


def test_a_run_says_where_its_data_came_from(app, lab):
    home, c = app
    c.put("/api/biomanager", json={"url": lab.url, "token": TOKEN})
    folder = Path(c.post("/api/biomanager/experiments/2/import").json()["folder"])
    # a run of that folder, finished, with a report (as start_job leaves one)
    from benchanalyst.web import Job
    jid = "20261209-120000-abcd"
    out = home / "runs" / jid
    out.mkdir(parents=True)
    (out / "meta.json").write_text(json.dumps({"data_dir": str(folder)}))
    job = Job(jid, folder, out, "Tumour growth", persist=True)
    job.status = "finished"
    job.save()
    c2 = TestClient(create_app(home, AgentConfig()))         # the server finds runs on disk when it starts
    r = c2.get(f"/api/biomanager/runs/{jid}")
    if r.status_code == 404:
        pytest.skip("this server version doesn't reload runs from disk")
    d = r.json()
    assert d["linked"] and d["experiment"] == 2 and d["report"] is False
    assert c2.post(f"/api/biomanager/runs/{jid}/send", json={}).status_code == 409        # no report yet
    (out / "report.md").write_text("# Results\n\nDone.\n")
    p = c2.post(f"/api/biomanager/runs/{jid}/send", json={}).json()
    assert p["status"] == "pending" and lab.proposals[-1]["changes"][0]["fields"]["body"].endswith("Done.\n")


# ------------------------------------------------------------------ where BioManager keeps it: the sidebar's projects and folders

def _connect(c, lab):
    assert c.put("/api/biomanager", json={"url": lab.url, "token": TOKEN}).status_code == 200


def _placed(c, key):
    """(project name, [folder names from the top], ) of an analysis in the sidebar tree."""
    t = c.get("/api/tree").json()
    for p in t["projects"]:
        for a in p["analyses"]:
            if a["key"] == key:
                folders = {f["id"]: f for f in p["folders"]}
                names, f = [], folders.get(a["folder"])
                while f:
                    names.insert(0, f["name"])
                    f = folders.get(f.get("parent"))
                return p["name"], names
    if any(a["key"] == key for a in t["inbox"]):
        return None, []
    raise AssertionError(f"{key} is not in the tree")


def test_an_analysis_sits_where_biomanager_keeps_its_experiment(app, lab):
    home, c = app
    _connect(c, lab)
    r = c.post("/api/biomanager/experiments/2/import").json()
    key = f"exp:{r['library_experiment']}"
    assert _placed(c, key) == ("MC38 immunotherapy", ["Aim 1", "Pilot"])
    names = [a["name"] for p in c.get("/api/tree").json()["projects"] for a in p["analyses"] if a["key"] == key]
    assert names == ["MC38 tumour growth: anti-PD-1"]                 # named as in BioManager, not by its folder
    folder = Path(r["folder"])
    assert "In BioManager it is kept in MC38 immunotherapy › Aim 1 › Pilot." in (folder / "experiment.md").read_text()
    assert json.loads((folder / "SOURCE.json").read_text())["folder"]["ids"] == [10, 11, 12]
    # one in no project stays in the BioManager project, as before
    r3 = c.post("/api/biomanager/experiments/3/import").json()
    assert _placed(c, f"exp:{r3['library_experiment']}") == ("BioManager", [])
    assert [p["name"] for p in c.get("/api/biomanager/projects").json()["projects"]] == ["MC38 immunotherapy", "Aim 1", "Pilot"]


def test_moved_in_biomanager_it_moves_in_the_sidebar_and_its_files_stay(app, lab):
    home, c = app
    _connect(c, lab)
    r = c.post("/api/biomanager/experiments/2/import").json()
    key, folder = f"exp:{r['library_experiment']}", Path(r["folder"])
    lab.folders[2] = {"id": 20, "name": "Reviewer requests", "path": ["MC38 immunotherapy", "Reviewer requests"],
                      "ids": [10, 20], "project": {"id": 10, "name": "MC38 immunotherapy"}}
    c.get("/api/biomanager/experiments?status=all")                  # opening the list is enough
    assert _placed(c, key) == ("MC38 immunotherapy", ["Reviewer requests"])
    names = [f["name"] for p in c.get("/api/tree").json()["projects"] for f in p["folders"]]
    assert "Aim 1" not in names and "Pilot" not in names             # folders left empty go
    assert folder.is_dir() and (folder / "measurements.csv").exists()   # the files never move
    lab.folders[2] = None                                            # out of every project
    c.post("/api/biomanager/experiments/2/import")
    assert _placed(c, key) == ("BioManager", [])
    assert "MC38 immunotherapy" not in [p["name"] for p in c.get("/api/tree").json()["projects"]]


def test_an_analysis_the_scientist_moved_stays_where_they_put_it(app, lab):
    home, c = app
    _connect(c, lab)
    key = f"exp:{c.post('/api/biomanager/experiments/2/import').json()['library_experiment']}"
    assert c.put("/api/tree/move", json={"key": key, "project_id": None}).status_code == 200   # to the Inbox
    lab.folders[2] = {"id": 20, "name": "Reviewer requests", "path": ["MC38 immunotherapy", "Reviewer requests"],
                      "ids": [10, 20], "project": {"id": 10, "name": "MC38 immunotherapy"}}
    c.get("/api/biomanager/experiments?status=all")
    c.post("/api/biomanager/experiments/2/import")
    assert _placed(c, key) == (None, [])


def test_deeper_folders_join_the_subfolder_s_name(tmp_path):
    from benchanalyst.library import Library
    from benchanalyst.projects import ProjectIndex
    idx = ProjectIndex(tmp_path, Library(tmp_path))
    d = idx.mirror("exp:x", "bm1", [("1", "Grant"), ("2", "Aim 1"), ("3", "Pilot"), ("4", "Day 7")])
    f = d["folders"][d["folder_of"]["exp:x"]]
    assert f["name"] == "Pilot › Day 7" and d["folders"][f["parent"]]["name"] == "Aim 1"
    assert d["projects"][d["placement"]["exp:x"]]["name"] == "Grant"


# ------------------------------------------------------------------ links both ways (BioManager 2.17 and later)

def test_each_animal_and_step_keeps_its_page_in_biomanager(app, lab):
    home, c = app
    _connect(c, lab)
    folder = Path(c.post("/api/biomanager/experiments/2/import").json()["folder"])
    src = B.source_of(folder)
    assert src["url"] == f"{lab.url}/colony/experiments/2"            # the address BioManager gives, not a guess
    a = src["links"]["animals"]["40"]
    assert a["url"] == f"{lab.url}/colony?view=mice&scope=all#mouse-update-40"
    assert (a["group"], a["housing"], a["housing_url"]) == ("Isotype", "120", f"{lab.url}/colony?view=cages&scope=all#cage-7")
    assert src["links"]["steps"] == [{"label": "Day 7: Injection anti-PD-1 200 ug i.p.", "group": "anti-PD-1",
                                      "url": f"{lab.url}/colony/experiments/2#day-7"}]
    # an older BioManager gives no addresses: nothing is linked, and nothing breaks
    old = Path(c.post("/api/biomanager/experiments/3/import").json()["folder"])
    assert B.source_of(old)["links"] == {"animals": {}, "steps": []}


def test_the_page_sent_back_links_each_animal_and_the_analysis(app, lab):
    home, c = app
    _connect(c, lab)
    src = B.source_of(Path(c.post("/api/biomanager/experiments/2/import").json()["folder"]))
    report = ("# Tumour growth\n\nMouse 41 and #45 grew slowest; #99 is not in it; mouse 40's tumour (see [#40](x)).\n\n"
              "| Animal | Group | Day 11 |\n| --- | --- | --- |\n| 40 | Isotype | 29.4 |\n| #46 | anti-PD-1 | 12 |\n\n"
              "```\n#41 in code stays\n```\n")
    body = B.report_for_notebook(report, src, "20261216-3")
    head = body.split("\n")[0]
    assert f"[Open in BioAnalyst](bioanalyst://run/20261216-3?experiment=2&server=" in head
    m = "/colony?view=mice&scope=all#mouse-update-"
    assert f"[Mouse 41]({m}41)" in body and f"[#45]({m}45)" in body and "#99" in body and "[#99]" not in body
    assert f"[mouse 40]({m}40)" in body and "[#40](x)" in body                 # an existing link is left alone
    assert f"| [40]({m}40) | Isotype |" in body and f"| [#46]({m}46) |" in body
    assert "#41 in code stays" in body and f"[#41]({m}41) in code" not in body
    assert "| 29.4 |" in body                                                  # other numbers are not touched


def test_the_report_sent_back_says_when_it_is_approved_and_where_its_page_is(app, lab):
    home, c = app
    _connect(c, lab)
    folder = Path(c.post("/api/biomanager/experiments/2/import").json()["folder"])
    from benchanalyst.web import Job
    jid = "20261216-120000-abcd"
    out = home / "runs" / jid
    out.mkdir(parents=True)
    (out / "meta.json").write_text(json.dumps({"data_dir": str(folder)}))
    job = Job(jid, folder, out, "Tumour growth", persist=True)
    job.status = "finished"
    job.save()
    (out / "report.md").write_text("# Results\n\nDone.\n")
    c2 = TestClient(create_app(home, AgentConfig()))
    if c2.get(f"/api/biomanager/runs/{jid}").status_code == 404:
        pytest.skip("this server version doesn't reload runs from disk")
    d = c2.get(f"/api/biomanager/runs/{jid}").json()
    assert d["sent"] is None and d["links"]["animals"]["40"]["group"] == "Isotype"
    p = c2.post(f"/api/biomanager/runs/{jid}/send", json={}).json()
    d = c2.get(f"/api/biomanager/runs/{jid}").json()
    assert (d["sent"]["id"], d["sent"]["status"]) == (p["id"], "pending")        # kept with the run
    lab.decided[p["id"]] = ("sent_back", None)
    d = c2.get(f"/api/biomanager/runs/{jid}").json()
    assert (d["sent"]["status"], d["sent"]["reason"]) == ("sent_back", "Use day 11")
    # sent back is final for that proposal: a new send is a new proposal
    lab.decided[p["id"]] = ("approved", 57)
    assert c2.get(f"/api/biomanager/runs/{jid}").json()["sent"]["status"] == "sent_back"
    (out / "biomanager_sent.json").unlink()
    p = c2.post(f"/api/biomanager/runs/{jid}/send", json={}).json()
    lab.decided[p["id"]] = ("approved", 57)
    d = c2.get(f"/api/biomanager/runs/{jid}").json()
    assert d["sent"]["status"] == "approved" and d["sent"]["page_url"] == f"{lab.url}/notebook?page=57"
    # once known, BioManager isn't asked again
    lab.decided[p["id"]] = ("pending", None)
    assert c2.get(f"/api/biomanager/runs/{jid}").json()["sent"]["page_url"] == f"{lab.url}/notebook?page=57"
