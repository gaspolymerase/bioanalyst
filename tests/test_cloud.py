"""Files a cloud drive keeps online only (benchanalyst/cloud.py): found before an analysis reads them."""
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from benchanalyst import cloud
from benchanalyst.agent import AgentConfig
from benchanalyst.web import create_app


def test_the_marks_each_system_uses(tmp_path):
    f = tmp_path / "a.tif"
    f.write_bytes(b"x")
    assert not cloud.is_online_only(f, marks=True)
    mac = SimpleNamespace(st_flags=cloud.SF_DATALESS)
    win = SimpleNamespace(st_file_attributes=cloud.WIN_RECALL_ON_DATA_ACCESS)
    assert cloud.is_online_only(f, mac) and cloud.is_online_only(f, win)
    assert not cloud.is_online_only(f, SimpleNamespace(st_flags=0, st_file_attributes=0x20))   # ARCHIVE: a plain file
    assert cloud.is_online_only(tmp_path / ".b.tif.icloud")                                     # old iCloud placeholder
    assert cloud.shown_name(tmp_path / ".b.tif.icloud").name == "b.tif"


def test_a_folder_says_which_files_are_not_here(tmp_path, monkeypatch):
    d = tmp_path / "exp"
    (d / "plate").mkdir(parents=True)
    for n in ("a.fcs", "b.fcs", "plate/c.fcs"):
        (d / n).write_bytes(b"x")
    (d / "plate" / ".d.fcs.icloud").write_bytes(b"")
    real = os.lstat

    def lstat(p):
        st = real(p)
        if Path(p).name in ("b.fcs", "c.fcs"):
            return SimpleNamespace(st_flags=cloud.SF_DATALESS)
        return st
    monkeypatch.setattr(cloud.os, "lstat", lstat)
    monkeypatch.setattr(cloud, "MARKS", True)
    found, n = cloud.online_only([d])
    assert n == 3 and sorted(f.name for f in found) == ["b.fcs", "c.fcs", "d.fcs"]
    msg = cloud.message(found, n)
    assert msg.startswith("These 3 files are only in the cloud") and "Download Now" in msg
    with pytest.raises(ValueError, match="only in the cloud"):
        cloud.refuse_if_online_only([d / "plate"])
    cloud.refuse_if_online_only([d / "a.fcs"])          # a file that is here: nothing to say


def test_the_start_sheet_and_an_analysis_refuse_them(tmp_path):
    d = tmp_path / "exp"
    d.mkdir()
    (d / "a.fcs").write_bytes(b"x")
    (d / ".b.fcs.icloud").write_bytes(b"")
    c = TestClient(create_app(tmp_path / "home", AgentConfig()))
    r = c.post("/api/setup/stage", json={"paths": [str(d)], "sheet": "# T cells"})
    assert r.status_code == 409 and "b.fcs" in r.json()["detail"]
    for sheet in ("", "# T cells"):                     # analysed in place (start_job), or linked first
        r = c.post("/api/runs/local", json={"paths": [str(d)], "sheet": sheet})
        assert r.status_code == 409 and "only in the cloud" in r.json()["detail"]
    assert not list((tmp_path / "home" / "runs").glob("*")) if (tmp_path / "home" / "runs").exists() else True
