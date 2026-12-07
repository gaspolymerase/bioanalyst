"""The project tree: folders as projects, analyses (experiments or loose run chains), the Inbox, moves that touch
only the index, and a migration that never rewrites existing analyses."""

import hashlib
import json

from fastapi.testclient import TestClient

from benchanalyst.agent import AgentConfig
from benchanalyst.library import Library
from benchanalyst.projects import ProjectIndex
from benchanalyst.web import create_app


def _run(home, rid, title, parent=None, experiment=None, started=0):
    d = home / "runs" / rid
    d.mkdir(parents=True)
    (d / "job.json").write_text(json.dumps({"id": rid, "title": title, "parent": parent, "experiment": experiment,
                                            "started": started, "status": "finished"}))
    (d / "report.md").write_text("done")
    (d / "recipe.json").write_text(json.dumps({"flow": {"ops": [{"op": "gate"}]}}))
    return d


def _digest(home):
    h = hashlib.sha256()
    for p in sorted((home / "runs").rglob("*")):
        if p.is_file():
            h.update(p.name.encode() + p.read_bytes() + str(p.stat().st_mtime_ns).encode())
    return h.hexdigest()


def test_tree_inbox_chains_and_folder_projects(tmp_path):
    home = tmp_path / "home"
    folder = tmp_path / "share" / "exp1"
    folder.mkdir(parents=True)
    (folder / "experiment.md").write_text("# T cells\n")
    (folder / "a.fcs").write_bytes(b"FCS3.0")
    lib = Library(home)
    root = lib.add_root(str(tmp_path / "share"), "Lab share")
    lib.scan()
    eid = lib.experiments()[0]["id"]
    _run(home, "r1", "loose one", started=1)
    _run(home, "r2", "loose one (adjusted)", parent="r1", started=2)
    _run(home, "r3", "exp run", experiment=eid, started=3)
    before = _digest(home)
    idx = ProjectIndex(home, lib)
    t = idx.tree()
    assert [p["name"] for p in t["projects"]] == ["Lab share"] and t["projects"][0]["id"] == root["id"]
    exp = t["projects"][0]["analyses"][0]
    assert exp["key"] == f"exp:{eid}" and exp["latest"] == "r3" and exp["assay"] == "flow"
    assert [a["key"] for a in t["inbox"]] == ["run:r1"] and t["inbox"][0]["runs"] == ["r2", "r1"]
    assert t["inbox"][0]["latest"] == "r2"
    # moving changes the index only
    idx.move("run:r1", root["id"])
    t = idx.tree()
    assert not t["inbox"] and {a["key"] for a in t["projects"][0]["analyses"]} == {f"exp:{eid}", "run:r1"}
    idx.move(f"exp:{eid}", None)
    assert [a["key"] for a in idx.tree()["inbox"]] == [f"exp:{eid}"]
    assert _digest(home) == before                       # no run folder was touched
    assert idx.analysis_of_run("r1")["key"] == "run:r1"


def test_tree_api_move_order_rename(tmp_path):
    home = tmp_path / "home"
    (tmp_path / "a" / "e").mkdir(parents=True)
    (tmp_path / "b" / "e").mkdir(parents=True)
    for d in ("a", "b"):
        (tmp_path / d / "e" / "experiment.md").write_text("# x\n")
    _run(home, "r1", "loose", started=1)
    c = TestClient(create_app(home, AgentConfig(max_turns=3), client_factory=lambda: None))
    pa = c.post("/api/projects", json={"path": str(tmp_path / "a"), "name": "A"}).json()["id"]
    pb = c.post("/api/projects", json={"path": str(tmp_path / "b"), "name": "B"}).json()["id"]
    t = c.get("/api/tree").json()
    assert [p["name"] for p in t["projects"]] == ["A", "B"] and t["inbox"][0]["key"] == "run:r1"
    assert t["inbox"][0]["status"] == "finished"
    assert c.put("/api/tree/move", json={"key": "run:r1", "project_id": pb}).status_code == 200
    assert c.put("/api/tree/move", json={"key": "run:nope", "project_id": pb}).status_code == 404
    c.put("/api/tree/order", json={"ids": [pb, pa]})
    c.put(f"/api/tree/projects/{pb}", json={"name": "Bee"})
    t = c.get("/api/tree").json()
    assert [p["name"] for p in t["projects"]] == ["Bee", "A"] and not t["inbox"]
    assert c.get("/api/runs/r1/analysis").json()["project"]["name"] == "Bee"
