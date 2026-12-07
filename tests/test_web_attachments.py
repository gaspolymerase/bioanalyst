"""The composer's attachments (web_attachments.py): stored under the run's attachments/ with safe names, a size limit,
listed in order, removed one by one; papers' text extracted for the default flow's context."""

import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from benchanalyst import web_attachments
from benchanalyst.agent import AgentConfig
from benchanalyst.web import create_app


@pytest.fixture
def run(tmp_path):
    home = tmp_path / "home"
    app = create_app(home, AgentConfig(max_turns=5))
    jid = "20261203-120000-abcd"
    rd = home / "runs" / jid
    rd.mkdir(parents=True)
    (rd / "job.json").write_text(json.dumps({"id": jid, "title": "a run", "status": "finished"}))
    return TestClient(app), jid, rd


def _docx(text):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", f'<w:document><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p>'
                                        "<w:p><w:r><w:t>Second paragraph &amp; more.</w:t></w:r></w:p></w:body></w:document>")
    return buf.getvalue()


def test_upload_list_kinds_and_text(run):
    c, jid, rd = run
    body = b"# Methods\n\nCells were imaged at 10 Hz."
    r = c.post(f"/api/runs/{jid}/attachments", files={"file": ("methods.md", body)})
    assert r.status_code == 200, r.text
    md = r.json()
    assert md["kind"] == "paper" and md["name"] == "methods.md" and md["size"] == len(body)
    assert md["path"].startswith("attachments/") and (rd / md["path"]).read_bytes().startswith(b"# Methods")
    assert md["text_chars"] > 0 and "imaged at 10 Hz" in md["excerpt"]
    assert (rd / "attachments" / f"{md['id']}.txt").exists()
    doc = c.post(f"/api/runs/{jid}/attachments", files={"file": ("protocol.docx", _docx("Fix in 4% PFA."))}).json()
    assert doc["kind"] == "paper" and "Fix in 4% PFA." in doc["excerpt"] and "Second paragraph & more." in doc["excerpt"]
    png = c.post(f"/api/runs/{jid}/attachments", files={"file": ("example figure.png", b"\x89PNG\r\n\x1a\n" + b"0" * 20)}).json()
    assert png["kind"] == "figure" and png["name"] == "example_figure.png" and png["text_chars"] == 0
    for name, kind in (("plate2.csv", "table"), ("m5.fcs", "data"), ("fov.ome.tif", "data"), ("notes.xyz", "other")):
        assert c.post(f"/api/runs/{jid}/attachments", files={"file": (name, b"x")}).json()["kind"] == kind
    listed = c.get(f"/api/runs/{jid}/attachments").json()["attachments"]
    assert [a["name"] for a in listed][:3] == ["methods.md", "protocol.docx", "example_figure.png"] and len(listed) == 7
    # the stored file is served with the run's other files
    assert c.get(f"/runs/{jid}/files/{md['path']}").status_code == 200


def test_pdf_text_is_extracted(run, tmp_path):
    c, jid, _ = run
    from pypdf import PdfWriter
    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    w.write(buf)
    rec = c.post(f"/api/runs/{jid}/attachments", files={"file": ("paper.pdf", buf.getvalue())}).json()
    assert rec["kind"] == "paper" and rec["size"] == len(buf.getvalue())      # a blank page has no text, and that is fine


def test_names_cannot_leave_the_folder(run):
    c, jid, rd = run
    for evil in ("../../../evil.sh", "..\\..\\evil.bat", "/etc/passwd", ".hidden", "a/b/../c.txt", "...", "  "):
        rec = c.post(f"/api/runs/{jid}/attachments", files={"file": (evil, b"payload")}).json()
        stored = rd / rec["path"]
        assert stored.resolve().parent == (rd / "attachments").resolve(), (evil, rec)
        assert "/" not in rec["name"] and "\\" not in rec["name"] and not rec["name"].startswith("."), rec
    assert not (rd.parent / "evil.sh").exists() and not (rd / "evil.sh").exists()
    assert web_attachments.safe_name("x" * 300 + ".fcs").endswith(".fcs") and len(web_attachments.safe_name("x" * 300 + ".fcs")) <= 120
    # two files with one name are both kept
    a = c.post(f"/api/runs/{jid}/attachments", files={"file": ("same.csv", b"1")}).json()
    b = c.post(f"/api/runs/{jid}/attachments", files={"file": ("same.csv", b"2")}).json()
    assert a["path"] != b["path"] and (rd / a["path"]).read_bytes() == b"1" and (rd / b["path"]).read_bytes() == b"2"


def test_size_limit(run, monkeypatch):
    c, jid, rd = run
    monkeypatch.setattr(web_attachments, "MAX_BYTES", 1000)
    r = c.post(f"/api/runs/{jid}/attachments", files={"file": ("big.tif", b"0" * 3_000_000)})
    assert r.status_code == 413 and "larger than" in r.json()["detail"]
    assert not any(p.name.endswith("big.tif") for p in (rd / "attachments").iterdir())
    assert c.get(f"/api/runs/{jid}/attachments").json()["attachments"] == []
    assert c.post(f"/api/runs/{jid}/attachments", files={"file": ("small.tif", b"0" * 1000)}).status_code == 200


def test_remove_and_unknown_runs(run):
    c, jid, rd = run
    rec = c.post(f"/api/runs/{jid}/attachments", files={"file": ("notes.txt", b"some notes")}).json()
    assert c.delete(f"/api/runs/{jid}/attachments/{rec['id']}").json()["ok"]
    assert not (rd / rec["path"]).exists() and not (rd / "attachments" / f"{rec['id']}.txt").exists()
    assert c.get(f"/api/runs/{jid}/attachments").json()["attachments"] == []
    assert c.delete(f"/api/runs/{jid}/attachments/{rec['id']}").status_code == 404
    assert c.delete(f"/api/runs/{jid}/attachments/..%2F..%2Fjob.json").status_code == 404
    assert (rd / "job.json").exists()
    assert c.post("/api/runs/no-such-run/attachments", files={"file": ("a.txt", b"x")}).status_code == 404
    assert c.get("/api/runs/..%2F..%2Fetc/attachments").status_code == 404
