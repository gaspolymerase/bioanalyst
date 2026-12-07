"""Folders in the sidebar: the Inbox and each project hold folders (one level of subfolders), kept in the project index
only, so run folders never move; they survive a restart, take experiments' analyses as well as loose ones, and
deleting one moves its analyses to its parent. An analysis's files in four groups, and the export zip in those folders.
The interface's nesting, counts and needs-input roll-up run under node (tests/js/folders.test.mjs)."""

import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from benchanalyst.agent import AgentConfig
from benchanalyst.library import Library
from benchanalyst.outputs import GROUPS, group_of, zip_name
from benchanalyst.projects import ProjectIndex
from benchanalyst.web import create_app
from test_projects_tree import _digest, _run

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def lab(tmp_path):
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
    _run(home, "r2", "loose two", started=2)
    _run(home, "r3", "exp run", experiment=eid, started=3)
    return home, lib, root["id"], eid


def _where(t, key):
    for g in [{"id": None, "analyses": t["inbox"]}, *t["projects"]]:
        for a in g["analyses"]:
            if a["key"] == key:
                return g["id"], a["folder"]
    raise KeyError(key)


def test_folders_persist_take_any_analysis_and_never_move_run_folders(lab):
    home, lib, pid, eid = lab
    before = _digest(home)
    idx = ProjectIndex(home, lib)
    papers = idx.add_folder("For the paper", None)
    sub = idx.add_folder("Figure 2", parent=papers["id"])
    share = idx.add_folder("Round 1", pid)
    assert sub["project_id"] is None and sub["parent"] == papers["id"]
    idx.move("run:r1", None, papers["id"])
    idx.move("run:r2", None, sub["id"])
    idx.move(f"exp:{eid}", None, share["id"])             # an experiment's analysis, into its project's folder
    t = ProjectIndex(home, lib).tree()                     # a restart reads the same index
    assert {f["name"] for f in t["inbox_folders"]} == {"For the paper", "Figure 2"}
    assert [f["name"] for f in t["projects"][0]["folders"]] == ["Round 1"]
    assert _where(t, "run:r1") == (None, papers["id"]) and _where(t, "run:r2") == (None, sub["id"])
    assert _where(t, f"exp:{eid}") == (pid, share["id"])
    # into a folder of another group: the analysis goes to that group too
    idx.move("run:r1", None, share["id"])
    assert _where(idx.tree(), "run:r1") == (pid, share["id"])
    # to a group's top level: out of the folder
    idx.move("run:r1", None)
    assert _where(idx.tree(), "run:r1") == (None, None)
    assert _digest(home) == before                         # no run folder was touched


def test_one_level_of_subfolders_and_renames(lab):
    home, lib, pid, _ = lab
    idx = ProjectIndex(home, lib)
    top = idx.add_folder("  ", pid)
    assert top["name"] == "New folder"
    sub = idx.add_folder("Sub", parent=top["id"])
    with pytest.raises(ValueError):
        idx.add_folder("Too deep", parent=sub["id"])
    with pytest.raises(KeyError):
        idx.add_folder("Nowhere", "no-such-project")
    assert idx.rename_folder(top["id"], "Kept")["name"] == "Kept"
    assert idx.rename_folder(top["id"], "   ")["name"] == "Kept"      # an empty name keeps the old one


def test_deleting_a_folder_moves_its_analyses_to_its_parent(lab):
    home, lib, pid, eid = lab
    idx = ProjectIndex(home, lib)
    top = idx.add_folder("Top", None)
    sub = idx.add_folder("Sub", parent=top["id"])
    idx.move("run:r1", None, top["id"])
    idx.move("run:r2", None, sub["id"])
    # a subfolder goes: its analysis moves to the folder above
    assert idx.delete_folder(sub["id"]) == {"moved": 1, "to": top["id"]}
    assert _where(idx.tree(), "run:r2") == (None, top["id"])
    # a top-level folder goes: its analyses move to the group's top level, its subfolders up a level
    sub2 = idx.add_folder("Sub 2", parent=top["id"])
    idx.move(f"exp:{eid}", None, sub2["id"])
    assert idx.delete_folder(top["id"]) == {"moved": 2, "to": None}
    t = idx.tree()
    assert _where(t, "run:r1") == (None, None) and _where(t, "run:r2") == (None, None)
    assert [f["name"] for f in t["inbox_folders"]] == ["Sub 2"] and t["inbox_folders"][0]["parent"] is None
    assert _where(t, f"exp:{eid}") == (None, sub2["id"])
    keys = {a["key"] for a in t["inbox"]} | {a["key"] for p in t["projects"] for a in p["analyses"]}
    assert keys == {"run:r1", "run:r2", f"exp:{eid}"}       # no analysis was deleted


def test_folder_api_and_the_tree_payload(lab):
    home, lib, pid, eid = lab
    c = TestClient(create_app(home, AgentConfig()))
    before = _digest(home)
    f = c.post("/api/tree/folders", json={"name": "Lung", "project_id": None}).json()["folder"]
    s = c.post("/api/tree/folders", json={"name": "Round 2", "parent": f["id"]}).json()["folder"]
    assert c.post("/api/tree/folders", json={"name": "x", "parent": s["id"]}).status_code == 400
    assert c.post("/api/tree/folders", json={"name": "x", "project_id": "nope"}).status_code == 404
    assert c.put("/api/tree/move", json={"key": "run:r1", "folder_id": s["id"]}).json()["ok"]
    assert c.put("/api/tree/move", json={"key": "run:r1", "folder_id": "nope"}).status_code == 404
    renamed = c.put(f"/api/tree/folders/{f['id']}", json={"name": "Lung samples"}).json()["folder"]
    assert renamed["name"] == "Lung samples"
    t = c.get("/api/tree").json()
    assert {x["id"] for x in t["inbox_folders"]} == {f["id"], s["id"]}
    row = next(a for a in t["inbox"] if a["key"] == "run:r1")
    assert row["folder"] == s["id"] and row["status"] == "finished"
    assert c.delete(f"/api/tree/folders/{s['id']}").json() == {"moved": 1, "to": f["id"]}
    assert next(a for a in c.get("/api/tree").json()["inbox"] if a["key"] == "run:r1")["folder"] == f["id"]
    assert c.delete("/api/tree/folders/nope").status_code == 404
    # a restart keeps them
    t2 = TestClient(create_app(home, AgentConfig())).get("/api/tree").json()
    assert [x["name"] for x in t2["inbox_folders"]] == ["Lung samples"]
    assert _digest(home) == before


def test_output_groups_and_the_zip_folders():
    assert GROUPS == ("Tables", "Figures", "Report and methods", "Data and environment")
    assert group_of("summary.csv") == "Tables" and group_of("de_results.TSV") == "Tables"
    assert group_of("final_figures/fig1.svg") == "Figures" and group_of("movies/m.mp4") == "Figures"
    assert group_of("METHODS.md") == "Report and methods" and group_of("report.html") == "Report and methods"
    for f in ("reproduce.py", "recipe.json", "trajectory.jsonl", "uv.lock", ".csv", "noext"):
        assert group_of(f) == "Data and environment", f
    assert zip_name("r1", "final_figures/fig1.png") == "r1/Figures/final_figures/fig1.png"


def test_folders_and_file_groups_under_node():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    out = subprocess.run([node, "--test", str(ROOT / "tests" / "js" / "folders.test.mjs")],
                         capture_output=True, text=True, timeout=120, cwd=ROOT)
    assert out.returncode == 0, out.stdout[-4000:] + out.stderr[-2000:]
