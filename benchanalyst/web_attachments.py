"""Files attached to a message in the composer (DESIGN-SYSTEM-2 "Composer and attachments"). Registered from web.py.

    POST   /api/runs/{id}/attachments        multipart, one file in "file": stored under the run's attachments/ with a
                                             safe name, returns {id, name, size, kind, path, text_chars, excerpt}
    POST   /api/runs/{id}/attachments/from-path   {path}: the same for a file on this computer (dropped on the desktop
                                             window, which knows the path), copied instead of uploaded
    GET    /api/runs/{id}/attachments        {"attachments": [...]} in the order they were added
    DELETE /api/runs/{id}/attachments/{aid}  removes one (the file, its extracted text, its record)

kind, from the file type: data (instrument files), paper (PDF, DOCX, Markdown, text), figure (images), table
(CSV, TSV, Excel), other. The text of papers and notes is extracted where it is cheap (pypdf for the first pages of
a PDF, the document XML of a DOCX, Markdown and text as they are) into attachments/<id>.txt; the record carries its
length and the first characters, which the composer's default flow sends with the message as context.

Names keep only letters, digits, '.', '_' and '-', never a folder part or a leading dot, so nothing lands outside
attachments/; each file is stored as <id>-<name> and never overwrites another. A file over MAX_BYTES is refused (413)
and nothing of it is kept.
"""

import json
import re
import shutil
import threading
import time
import uuid
import zipfile
from pathlib import Path

from fastapi import File, HTTPException, UploadFile

MAX_BYTES = 200 * 1024 * 1024          # one attachment; the composer checks the same limit before uploading
MAX_TEXT = 200_000                     # characters of extracted text kept per file
EXCERPT = 1500                         # characters of it in the record
PDF_PAGES = 40
DIR = "attachments"
INDEX = "index.json"
AID = re.compile(r"^[0-9a-f]{10}$")
_UNSAFE = re.compile(r"[^A-Za-z0-9_.\-]")
_lock = threading.Lock()

KINDS = {
    "paper": {".pdf", ".docx", ".md", ".markdown", ".txt", ".rtf", ".doc"},
    "figure": {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"},
    "table": {".csv", ".tsv", ".xlsx", ".xls", ".xlsm"},
    "data": {".fcs", ".tif", ".tiff", ".czi", ".nd2", ".lif", ".lsm", ".oib", ".ome", ".h5ad", ".h5", ".loom", ".mtx",
             ".gz", ".rdml", ".eds", ".sf", ".svs", ".ndpi", ".mzml", ".raw", ".wsp", ".zip"},
}


def safe_name(filename):
    """The file's own name with only safe characters: no folders (either slash), no leading dots, at most 120."""
    base = (filename or "").replace("\\", "/").split("/")[-1]
    base = _UNSAFE.sub("_", base).lstrip(".")
    if len(base) > 120:
        stem, dot, ext = base.rpartition(".")
        base = (stem[:110] + dot + ext[:9]) if dot and len(ext) <= 9 else base[:120]
    return base or "file"


def kind_of(name):
    n = name.lower()
    suffix = Path(n).suffix
    if n.endswith((".ome.tif", ".ome.tiff", ".mtx.gz")):
        return "data"
    for kind, suffixes in KINDS.items():
        if suffix in suffixes:
            return kind
    return "other"


def extract_text(path):
    """The readable text of a paper or a note, or None (images, data and tables are not read)."""
    s = path.suffix.lower()
    try:
        if s in (".md", ".markdown", ".txt"):
            with open(path, encoding="utf-8", errors="replace") as f:
                return f.read(MAX_TEXT)
        if s == ".pdf":
            from pypdf import PdfReader
            reader = PdfReader(str(path))
            out = []
            for page in reader.pages[:PDF_PAGES]:
                out.append(page.extract_text() or "")
                if sum(map(len, out)) > MAX_TEXT:
                    break
            return "\n\n".join(out)[:MAX_TEXT]
        if s == ".docx":
            with zipfile.ZipFile(path) as z:
                info = z.getinfo("word/document.xml")
                if info.file_size > 50 * 1024 * 1024:       # not a document anyone wrote by hand
                    return None
                xml = z.read(info).decode("utf-8", errors="replace")
            xml = re.sub(r"</w:p>", "\n", xml)
            xml = re.sub(r"<w:tab/>", "\t", xml)
            text = re.sub(r"<[^>]+>", "", xml)
            from html import unescape
            return unescape(text)[:MAX_TEXT]
    except Exception:  # noqa: BLE001 - an unreadable paper is still attached, just without its text
        return None
    return None


def _read_index(d):
    try:
        return json.loads((d / INDEX).read_text())
    except (OSError, ValueError):
        return []


def _write_index(d, items):
    tmp = d / f".{INDEX}.tmp"
    tmp.write_text(json.dumps(items, indent=1))
    tmp.replace(d / INDEX)


def listing(run_dir):
    return _read_index(Path(run_dir) / DIR)


def _record(d, aid, name, dest, size):
    """Index one stored attachment, with the text of a paper when it is cheap to read."""
    kind = kind_of(name)
    text = extract_text(dest) if kind == "paper" else None
    rec = {"id": aid, "name": name, "size": size, "kind": kind, "path": f"{DIR}/{dest.name}", "added": time.time(),
           "text_chars": len(text) if text else 0, "excerpt": " ".join(text.split())[:EXCERPT] if text else ""}
    if text:
        (d / f"{aid}.txt").write_text(text)
    with _lock:
        items = _read_index(d)
        items.append(rec)
        _write_index(d, items)
    return rec


def register(app, *, job_or_404):
    @app.post("/api/runs/{jid}/attachments")
    async def add_attachment(jid: str, file: UploadFile = File(...)):
        j = job_or_404(jid)
        d = Path(j.out_dir) / DIR
        d.mkdir(parents=True, exist_ok=True)
        name = safe_name(file.filename)
        aid = uuid.uuid4().hex[:10]
        dest = d / f"{aid}-{name}"
        size = 0
        try:
            with open(dest, "xb") as out:
                while True:
                    chunk = await file.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise HTTPException(413, f"{name} is larger than {MAX_BYTES // (1024 * 1024)} MB; "
                                                 "attach a smaller file, or add it to the data folder instead")
                    out.write(chunk)
        except BaseException:
            dest.unlink(missing_ok=True)
            raise
        return _record(d, aid, name, dest, size)

    @app.post("/api/runs/{jid}/attachments/from-path")
    def add_attachment_from_path(jid: str, body: dict):
        """A file dropped on the desktop window: the app knows its path on this computer, so it is copied here
        instead of being uploaded through the page."""
        j = job_or_404(jid)
        src = Path(str(body.get("path") or "")).expanduser()
        if not src.is_absolute() or not src.is_file():
            raise HTTPException(400, "not a file on this computer")
        size = src.stat().st_size
        if size > MAX_BYTES:
            raise HTTPException(413, f"{src.name} is larger than {MAX_BYTES // (1024 * 1024)} MB; "
                                     "attach a smaller file, or add it to the data folder instead")
        d = Path(j.out_dir) / DIR
        d.mkdir(parents=True, exist_ok=True)
        name = safe_name(src.name)
        aid = uuid.uuid4().hex[:10]
        dest = d / f"{aid}-{name}"
        with open(src, "rb") as inp, open(dest, "xb") as out:
            shutil.copyfileobj(inp, out, 1024 * 1024)
        return _record(d, aid, name, dest, size)

    @app.get("/api/runs/{jid}/attachments")
    def list_attachments(jid: str):
        j = job_or_404(jid)
        return {"attachments": listing(j.out_dir)}

    @app.delete("/api/runs/{jid}/attachments/{aid}")
    def remove_attachment(jid: str, aid: str):
        j = job_or_404(jid)
        if not AID.match(aid):
            raise HTTPException(404, "no such attachment")
        d = Path(j.out_dir) / DIR
        with _lock:
            items = _read_index(d)
            rec = next((r for r in items if r.get("id") == aid), None)
            if rec is None:
                raise HTTPException(404, "no such attachment")
            (d / Path(rec["path"]).name).unlink(missing_ok=True)
            (d / f"{aid}.txt").unlink(missing_ok=True)
            _write_index(d, [r for r in items if r.get("id") != aid])
        return {"ok": True}
