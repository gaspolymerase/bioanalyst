"""Dropped files put where they belong (organize.py, web_organize.py): the plan, the copy, Undo, and never over a file."""

from pathlib import Path

import pytest

from benchanalyst import organize
from benchanalyst.library import Library


def _write(p, data=b"x"):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


@pytest.fixture
def lab(tmp_path):
    """A project folder with two dated experiments, as a lab names them, and somewhere outside it to drop from."""
    root = tmp_path / "LabShare"
    _write(root / "2026-11-18_spleen flow" / "s1.fcs", b"FCS3.1 spleen s1")
    _write(root / "2026-11-20_pAKT blot" / "blot.tif", b"II*\x00 blot")
    home = tmp_path / "home"
    lib = Library(home)
    lib.add_root(str(root), label="Lab share")
    lib.scan()
    return {"root": root, "home": home, "lib": lib, "out": tmp_path / "Desktop"}


def test_the_project_naming_is_learnt(lab):
    conv = organize.learn_convention(lab["lib"], lab["lib"].data["roots"][0]["id"])
    assert conv["date_format"] == "%Y-%m-%d" and conv["sep"] == "_"
    assert organize.folder_name(conv, organize.date(2026, 12, 1), "lung qPCR") == "2026-12-01_lung qPCR"


def test_a_loose_file_goes_to_the_experiment_of_its_day(lab):
    f = _write(lab["out"] / "spleen 2026-11-18 s2.fcs", b"FCS3.1 spleen s2")
    p = organize.plan([str(f)], lab["lib"], lab["home"])
    assert p["in_place"] is None and len(p["groups"]) == 1
    g = p["groups"][0]
    assert g["match"]["kind"] == "experiment" and Path(g["dest"]).name == "2026-11-18_spleen flow"
    assert Path(p["files"][0]["dst"]) == lab["root"] / "2026-11-18_spleen flow" / f.name
    assert not Path(p["files"][0]["dst"]).exists()          # a plan writes nothing


def test_a_dropped_folder_becomes_a_new_experiment_named_as_the_lab_does(lab):
    d = lab["out"] / "20261201 lung qPCR"
    _write(d / "plate1.csv", b"Well,Ct\nA1,22.1\n")
    _write(d / "sub" / "plate2.csv", b"Well,Ct\nA1,23.4\n")
    p = organize.plan([str(d)], lab["lib"], lab["home"])
    g = p["groups"][0]
    assert g["match"]["kind"] == "new" and Path(g["dest"]).name == "2026-12-01_lung qPCR"
    dsts = sorted(Path(r["dst"]).relative_to(g["dest"]).as_posix() for r in p["files"])
    assert dsts == ["plate1.csv", "sub/plate2.csv"]       # the folder's own layout is kept inside it


def test_copy_then_undo_leaves_everything_as_it_was(lab):
    d = lab["out"] / "2026-12-02 tumour growth"
    a = _write(d / "calipers.csv", b"mouse,day,mm3\nm1,0,10\n")
    p = organize.plan([str(d)], lab["lib"], lab["home"])
    r = organize.apply(p["id"], lab["home"], lab["lib"])
    dest = Path(p["groups"][0]["dest"])
    assert r["ok"] and (dest / "calipers.csv").read_bytes() == a.read_bytes() and a.exists()   # copied, original kept
    with pytest.raises(ValueError):
        organize.apply(p["id"], lab["home"], lab["lib"])                                       # once only
    u = organize.undo(p["id"], lab["home"], lab["lib"])
    assert u["ok"] and not (dest / "calipers.csv").exists() and not dest.exists() and a.exists()


def test_move_then_undo_moves_back(lab):
    a = _write(lab["out"] / "2026-11-20 pAKT blot 2.tif", b"II*\x00 second blot")
    p = organize.plan([str(a)], lab["lib"], lab["home"])
    assert Path(p["groups"][0]["dest"]).name == "2026-11-20_pAKT blot"      # matched by its day and "pAKT"
    organize.apply(p["id"], lab["home"], lab["lib"], mode="move")
    moved = Path(p["files"][0]["dst"])
    assert moved.exists() and not a.exists()
    organize.undo(p["id"], lab["home"], lab["lib"])
    assert a.read_bytes() == b"II*\x00 second blot" and not moved.exists()


def test_nothing_is_overwritten(lab):
    taken = lab["root"] / "2026-11-18_spleen flow" / "s1.fcs"
    same = _write(lab["out"] / "a" / "2026-11-18 spleen" / "s1.fcs", taken.read_bytes())       # the very same file
    other = _write(lab["out"] / "b" / "2026-11-18 spleen" / "s1.fcs", b"FCS3.1 another s1")   # another, same name
    p1 = organize.plan([str(same)], lab["lib"], lab["home"])
    assert p1["files"][0]["status"] == "same"
    p2 = organize.plan([str(other)], lab["lib"], lab["home"])
    assert p2["files"][0]["status"] == "renamed" and Path(p2["files"][0]["dst"]).name == "s1 (2).fcs"
    organize.apply(p2["id"], lab["home"], lab["lib"])
    assert taken.read_bytes() == b"FCS3.1 spleen s1"


def test_an_experiment_folder_is_analysed_where_it_is(lab):
    p = organize.plan([str(lab["root"] / "2026-11-18_spleen flow")], lab["lib"], lab["home"])
    assert p["in_place"] and p["in_place"]["name"]


def test_dropped_on_an_experiment_they_go_into_it(lab):
    eid = next(e["id"] for e in lab["lib"].data["experiments"].values() if "pAKT" in e["path"])
    f = _write(lab["out"] / "loading control.tif", b"II*\x00 gapdh")
    p = organize.plan([str(f)], lab["lib"], lab["home"], experiment=eid)
    assert Path(p["groups"][0]["dest"]).name == "2026-11-20_pAKT blot"


def test_the_api(lab):
    from fastapi.testclient import TestClient

    from benchanalyst.agent import AgentConfig
    from benchanalyst.web import create_app
    from conftest import ScriptedClient
    app = create_app(lab["home"], AgentConfig(), client_factory=lambda: ScriptedClient([]))
    c = TestClient(app)
    f = _write(lab["out"] / "2026-11-18 spleen s3.fcs", b"FCS3.1 spleen s3")
    p = c.post("/api/organize/plan", json={"paths": [str(f)]}).json()
    assert p["groups"][0]["match"]["kind"] == "experiment"
    r = c.post(f"/api/organize/{p['id']}/apply", json={"mode": "copy"}).json()
    assert r["ok"] and r["experiment_ids"]
    assert c.post(f"/api/organize/{p['id']}/undo").json()["ok"]
    assert c.get("/api/organize/../../etc").status_code == 404
    assert c.post("/api/organize/plan", json={"paths": "nope"}).status_code == 400


def test_an_unmounted_share_is_never_filled_on_the_local_disk(lab):
    f = _write(lab["out"] / "spleen 2026-11-18 s3.fcs", b"FCS3.1 spleen s3")
    p = organize.plan([str(f)], lab["lib"], lab["home"])
    gone = lab["root"].with_name("LabShare-unmounted")
    lab["root"].rename(gone)                                   # the share went away between the plan and the copy
    with pytest.raises(ValueError, match="not reachable"):
        organize.apply(p["id"], lab["home"], lab["lib"])
    assert not lab["root"].exists() and f.exists()
