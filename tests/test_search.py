"""⌘K search (benchanalyst/web_search.py): names, samples, sheets; word starts in sheets; the cache."""
import os
import time

from benchanalyst.web_search import RunIndex, search

TREE = {"projects": [{"id": "p1", "name": "Lab share", "analyses": [
            {"key": "exp:e1", "name": "2026-11-18 spleen", "experiment": "e1", "latest": "20261118-120000-aaaa",
             "runs": ["20261118-120000-aaaa"], "assay": "flow", "status": "finished"}]}],
        "inbox": [{"key": "run:20261120-120000-bbbb", "name": "Ifng KO cohort 1", "experiment": None,
                   "latest": "20261120-120000-bbbb", "runs": ["20261120-120000-bbbb"], "assay": "flow", "status": "finished"}]}
EXPS = [{"id": "e1", "name": "2026-11-18 spleen", "relpath": "2026-11-18 spleen"},
        {"id": "e2", "name": "2026-11-21 GFP imaging", "relpath": "imaging/2026-11-21 GFP imaging"}]


def _home(tmp_path):
    runs = tmp_path / "runs"
    a, b, stray = runs / "20261118-120000-aaaa", runs / "20261120-120000-bbbb", runs / "20261121-120000-cccc"
    for d in (a, b, stray):
        d.mkdir(parents=True)
    (a / "summary.csv").write_text("subject,pct\nm1,20\nm2,30\n")
    (a / "sheet.md").write_text("# Spleen\nLadder SM1331 and BAM15 controls.\n")
    (b / "summary.csv").write_text("subject,pct\nk1,55\n")
    (b / "sheet.md").write_text("# Ifng KO\nBlood from mice m1 to m4, CD4 panel.\n")
    (stray / "summary.csv").write_text("subject\nm1\n")        # in no analysis: not offered
    return RunIndex(runs)


def test_kinds_and_links(tmp_path):
    idx = _home(tmp_path)
    got = search("spleen", TREE, EXPS, idx)
    assert [r["type"] for r in got] == ["analysis"]          # its sheet is the same run: not listed twice
    assert got[0]["href"] == "#/run/20261118-120000-aaaa" and "Lab share" in got[0]["sublabel"]
    assert [r["href"] for r in search("lab", TREE, EXPS, idx) if r["type"] == "project"] == ["#/project/p1"]
    exps = search("gfp", TREE, EXPS, idx)
    assert [(r["type"], r["href"]) for r in exps] == [("experiment", "#/exp/e2")]   # one the tree does not show


def test_samples_and_sheets_by_word_start(tmp_path):
    idx = _home(tmp_path)
    got = search("m1", TREE, EXPS, idx)
    assert [(r["type"], r["href"]) for r in got] == [("sample", "#/run/20261118-120000-aaaa"), ("sheet", "#/run/20261120-120000-bbbb")]
    assert "m1 to m4" in got[1]["sublabel"]                   # SM1331 and BAM15 do not count as "m1"
    assert search("cd4 blood", TREE, EXPS, idx)[0]["label"] == "Ifng KO cohort 1"   # every word, any order
    assert search("   ", TREE, EXPS, idx) == []


def test_files_are_read_again_only_when_changed(tmp_path):
    idx = _home(tmp_path)
    assert search("k2", TREE, EXPS, idx) == []
    summ = tmp_path / "runs" / "20261120-120000-bbbb" / "summary.csv"
    summ.write_text("subject,pct\nk1,55\nk2,60\n")
    t = time.time() + 5
    os.utime(summ, (t, t))
    assert [r["label"] for r in search("k2", TREE, EXPS, idx)] == ["k2"]


def test_endpoint(tmp_path):
    from fastapi.testclient import TestClient

    from benchanalyst.agent import AgentConfig
    from benchanalyst.web import create_app
    c = TestClient(create_app(tmp_path, AgentConfig()))
    assert c.get("/api/search", params={"q": ""}).json() == {"ok": True, "results": []}
    assert c.get("/api/search", params={"q": "anything"}).json()["ok"] is True
    assert c.get("/api/search", params={"q": "x" * 300}).status_code == 422
