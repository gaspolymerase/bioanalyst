import io
import json
import shutil
import time
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from benchanalyst.agent import AgentConfig
from benchanalyst.web import create_app, md_to_html
from conftest import ScriptedClient
from test_agent import _steps


def test_markdown_escapes_html():
    out = md_to_html("**ok** <script>alert(1)</script>\n\n| a | b |\n| - | - |\n| 1 | 2 |")
    assert "<script>" not in out and "<strong>ok</strong>" in out and "<table>" in out
    code = md_to_html("reported as `<LLOQ` or `<script>`\n\n```\na < b && c\n```")
    assert "<code>&lt;LLOQ</code>" in code and "<script>" not in code and "a &lt; b &amp;&amp; c" in code


def test_upload_run_question_report_chat(flow_dir, tmp_path):
    report = "T cells: [[flow/metric/pct_t_of_live/s1]]."
    steps = _steps(report)
    steps.insert(1, [("ask_user", {"question": "Is s1 the control?"})])
    client = ScriptedClient(steps)
    app = create_app(tmp_path / "home", AgentConfig(max_turns=20), client_factory=lambda: client)
    c = TestClient(app)
    files = [("files", (p.name, p.read_bytes())) for p in sorted(flow_dir.path.glob("*.fcs"))]
    sheet = (flow_dir.path / "task.md").read_text()
    jid = c.post("/api/runs", files=files, data={"sheet": sheet, "title": "test run"}).json()["id"]
    for _ in range(100):
        st = c.get(f"/api/runs/{jid}").json()
        if st["question"]:
            assert c.post(f"/api/runs/{jid}/answer", json={"answer": "yes, s1 is the control"}).json()["ok"]
        if st["status"] in ("finished", "stopped", "error"):
            break
        time.sleep(0.1)
    assert st["status"] == "finished", st
    assert "yes, s1 is the control" in st["report_html"] and "summary.csv" in st["outputs"]
    fig = st["figures"][0]
    assert c.get(f"/runs/{jid}/files/{fig}").status_code == 200
    assert c.get(f"/runs/{jid}/files/../../lab.db").status_code == 404
    runs = c.get("/api/runs").json()
    assert runs["experiments"] and runs["jobs"][0]["status"] == "finished"
    exp = st["meta"]["kb_experiment"]
    client.steps += [[("kb_search", {"entity": "CD3", "experiment": exp})],
                     [("answer", {"text": f"[[kb:{exp}/flow/metric/pct_t_of_live/s1]] of live cells were T cells."})]]
    out = c.post("/api/chat", json={"question": "T cells in s1?", "run": jid}).json()
    assert out["finished"] and "%" in out["answer_html"]


# ------------------------------------------------------------- desktop app API
TASK_SHEET = """# Duplicate check

Three FCS files (s1, s2, s3) of blood. Panel: FL1-H CD3 FITC (T cells), FL2-H CD19 PE
(B cells), FL3-H PI (dead cells). Report the percentage of live cells that are T cells for each
sample in `summary.csv` with columns `subject,pct_t_of_live`.
"""


def _wait(c, jid):
    for _ in range(200):
        st = c.get(f"/api/runs/{jid}").json()
        if st["status"] in ("finished", "stopped", "error"):
            return st
        time.sleep(0.05)
    return st


def test_local_run_findings_cited_report_artifacts_archive(flow_dir, tmp_path):
    d = tmp_path / "dup"
    shutil.copytree(flow_dir.path, d)
    shutil.copy(d / "s1.fcs", d / "s2.fcs")
    (d / "task.md").unlink()   # the sheet comes from the form
    steps = _steps("T cells: [[flow/metric/pct_t_of_live/s1]].")
    steps[0] = [("read_file", {"name": "experiment.md"})]
    steps.append([("exclude_samples", {"samples": ["s1", "s2"], "reason": "s1 and s2 are the same file"}),
                  ("acknowledge", {"key": "flow.duplicate_file:s1,s2", "handling": "both excluded"})])
    steps.append([("write_metrics_csv", {"filename": "summary.csv", "columns": {"pct_t_of_live": "pct_t_of_live"}})])
    steps.append([("finish", {"report": "T cells in s3: [[flow/metric/pct_t_of_live/s3]] of live cells."})])
    client = ScriptedClient(steps)
    home = tmp_path / "home"
    c = TestClient(create_app(home, AgentConfig(max_turns=25), client_factory=lambda: client))
    # a refused endpoint is refused before anything starts; missing paths too
    r = c.post("/api/runs/local", json={"paths": [str(d)], "sheet": "x", "base_url": "http://127.0.0.1:30000/v1"})
    assert r.status_code == 400 and "30000" in r.json()["detail"]
    assert c.post("/api/runs/local", json={"paths": [str(tmp_path / "nope")]}).status_code == 400
    r = c.post("/api/runs/local", json={"paths": [str(d)], "sheet": TASK_SHEET, "title": "dup check",
                                        "model": "other-model"}).json()
    jid = r["id"]
    staged = Path(r["data_dir"])
    assert staged != d and (staged / "experiment.md").exists() and (staged / "s1.fcs").exists()
    assert not (d / "experiment.md").exists()     # the scientist's folder is not written to
    st = _wait(c, jid)
    assert st["status"] == "finished", st
    assert st["model"] == "other-model"
    # findings, refused samples, live steps with their arguments and the model's notes
    f = {x["key"]: x for x in st["findings"]}
    assert f["flow.duplicate_file:s1,s2"]["acknowledged"] == "both excluded"
    assert set(st["excluded"]) == {"s1", "s2"}
    assert any(s["tool"] == "flow_gate" and "PI" in s["args"] for s in st["steps"])
    assert any("look at the files" in m["text"] for m in st["messages"])
    # the report with clickable citations: the value shown is the stored one
    cited = st["report_cited_html"]
    assert 'data-cite="flow/metric/pct_t_of_live/s3"' in cited and "Data-quality findings" in cited
    a = c.get(f"/api/runs/{jid}/artifacts/flow/metric/pct_t_of_live/s3").json()
    assert a["kind"] == "number" and a["provenance"] and a["display"] in cited
    assert c.get(f"/api/runs/{jid}/artifacts/flow/nope").status_code == 404
    # the run folder keeps its title and status (the desktop app watches it)
    job = json.loads((home / "runs" / jid / "job.json").read_text())
    assert job["title"] == "dup check" and job["status"] == "finished"
    row = next(x for x in c.get("/api/runs").json()["runs"] if x["id"] == jid)
    assert row["title"] == "dup check" and row["status"] == "finished" and row["n_findings"] >= 1
    # the run folder as a zip
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/runs/{jid}/archive").content))
    # the zip groups the files as the file lists do; reproduce.py stays beside the recipe it replays
    names = z.namelist()
    assert f"{jid}/Data and environment/reproduce.py" in names and f"{jid}/Data and environment/recipe.json" in names
    assert f"{jid}/Report and methods/report.md" in names and f"{jid}/Tables/summary.csv" in names
    # a new server over the same home (app restart) still shows the run, with its title
    c2 = TestClient(create_app(home, AgentConfig(), client_factory=lambda: client))
    st2 = c2.get(f"/api/runs/{jid}").json()
    assert st2["title"] == "dup check" and st2["status"] == "finished" and st2["report_cited_html"]
    # lab chat answers with clickable [[kb:...]] citations, and the result behind one
    exp = st["meta"]["kb_experiment"]
    cite = f"kb:{exp}/flow/metric/pct_t_of_live/s3"
    client.steps += [[("kb_search", {"entity": "CD3", "experiment": exp})],
                     [("answer", {"text": f"[[{cite}]] of live cells were T cells in s3."})]]
    out = c.post("/api/chat", json={"question": "T cells in s3?"}).json()
    assert out["finished"] and f'data-cite="{cite}"' in out["answer_cited_html"]
    res = c.get("/api/kb/result", params={"cite": cite}).json()
    assert res["run_id"] == jid and res["sample"] == "s3"
    assert c.get("/api/kb/result", params={"cite": "kb:nope/x"}).status_code == 404


def test_token_host_cors_and_app_page(tmp_path):
    ui = tmp_path / "ui"
    ui.mkdir()
    (ui / "index.html").write_text("<!doctype html><title>app</title>")
    app = create_app(tmp_path / "home", AgentConfig(), token="secret", allowed_hosts={"127.0.0.1", "localhost"},
                     cors_origins=["tauri://localhost"], ui_dir=ui)
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    assert c.get("/api/health").json()["ok"]
    assert c.post("/api/runs/local", json={"paths": []}).status_code == 403
    assert c.post("/api/runs/local", json={"paths": []}, headers={"X-BenchAnalyst-Token": "secret"}).status_code == 400
    assert c.get("/api/health", headers={"host": "evil.example:8765"}).status_code == 421
    pre = c.options("/api/runs/local", headers={"Origin": "tauri://localhost", "Access-Control-Request-Method": "POST",
                                                "Access-Control-Request-Headers": "content-type,x-benchanalyst-token"})
    assert pre.status_code == 200 and pre.headers["access-control-allow-origin"] == "tauri://localhost"
    other = c.options("/api/runs/local", headers={"Origin": "https://evil.example",
                                                  "Access-Control-Request-Method": "POST"})
    assert other.headers.get("access-control-allow-origin") != "https://evil.example"
    page = c.get("/app/")
    assert page.status_code == 200 and "default-src 'self'" in page.headers["content-security-policy"]
    # checked again on every load (a 304 while unchanged), so an updated app never runs its old scripts
    assert page.headers["cache-control"] == "no-cache" and page.headers.get("etag")
    assert c.get("/app/", headers={"If-None-Match": page.headers["etag"]}).status_code == 304
    root = c.get("/", follow_redirects=False)   # the old one-page interface is gone: / opens the app
    assert root.status_code in (302, 307) and root.headers["location"] == "/app/"


def test_the_ai_windows_shared_drawing_is_served_beside_the_app(tmp_path):
    """The AI window draws with BioManager's shared modules (biofamily-ai, vendor/biomanager), served at /app/ai/
    under the app's CSP; the app's index.html loads them before its own modules."""
    from benchanalyst import shared_ai
    if not shared_ai.available():
        pytest.skip("the vendor/biomanager submodule is not checked out")
    c = TestClient(create_app(tmp_path / "home", AgentConfig()))
    for name in ("ai-text.js", "ai-attach.js", "ai-proposal.js"):
        r = c.get(f"/app/ai/{name}")
        assert r.status_code == 200 and "javascript" in r.headers["content-type"], name
        assert "default-src 'self'" in r.headers["content-security-policy"]
        assert f'<script src="ai/{name}"></script>' in c.get("/app/").text
    assert c.get("/app/ai/../../web.py").status_code == 404


def test_check_endpoint_and_config(tmp_path):
    client = ScriptedClient([])
    client.critic_reply = "OK"     # a call without tools gets this reply
    c = TestClient(create_app(tmp_path / "home", AgentConfig(), client_factory=lambda: client))
    ok = c.get("/api/check-endpoint", params={"base_url": "http://127.0.0.1:31800/v1", "model": "m"}).json()
    assert ok["ok"] and ok["reply"] == "OK" and not ok["refused"]
    for bad in ("http://127.0.0.1:30000/v1", "http://8.8.8.8/v1"):
        r = c.get("/api/check-endpoint", params={"base_url": bad}).json()
        assert r["refused"] and not r["ok"]
    assert c.put("/api/config", json={"base_url": "http://127.0.0.1:30000/v1"}).status_code == 400
    cfg = c.put("/api/config", json={"base_url": "http://127.0.0.1:11434/v1", "model": "qwen"}).json()
    assert cfg["base_url"] == "http://127.0.0.1:11434/v1" and c.get("/api/config").json()["model"] == "qwen"


def test_cited_html_falls_back_when_report_differs():
    from benchanalyst.web import cited_html

    class Store:
        def get(self, aid):
            return None
    assert cited_html("a [[x]]", "something else", Store()) is None
    out = cited_html("a [[x]] b", "a [[x: NOT FOUND]] b\n\n## Tail", Store())
    assert 'class="cite missing"' in out and "<h2>Tail</h2>" in out
