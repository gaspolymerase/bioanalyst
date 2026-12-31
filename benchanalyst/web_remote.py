"""What the desktop app needs when the analysis server runs on another machine (a lab server, an HPC login node) and
the app reaches it through an SSH tunnel (desktop/src-tauri/src/remote.rs). The server cannot read the scientist's
computer, so files go to it over HTTP (and come back the way a browser gets them: /api/runs/{id}/archive, /runs/…):

    POST /api/uploads                   -> {id, path}: a new folder under <home>/uploads on the server
    PUT  /api/uploads/{id}?rel=a/b.csv  the request body is the file; it is written at <folder>/a/b.csv

A file the server can already read (on a share mounted on both machines) is not uploaded: the app translates its
path instead. Each write needs the app's token (web.py's guard), like every other change.
"""

import re
import uuid
from pathlib import Path, PurePosixPath

from fastapi import HTTPException, Request

UPLOAD_ID = re.compile(r"^[0-9a-f]{12}$")


def safe_rel(rel):
    """A relative path inside an upload folder, or ValueError: no absolute paths, no "..", no hidden parts."""
    rel = (rel or "").replace("\\", "/")
    if rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
        raise ValueError(f"not a file name inside the upload: {rel!r}")
    parts = PurePosixPath(rel.rstrip("/")).parts
    if not parts or any(p in ("", ".", "..") or p.startswith(".") for p in parts) or "\x00" in rel:
        raise ValueError(f"not a file name inside the upload: {rel!r}")
    return Path(*parts)


def register(app, *, home):
    uploads = Path(home) / "uploads"

    @app.post("/api/uploads")
    def new_upload():
        uid = uuid.uuid4().hex[:12]
        d = uploads / uid
        d.mkdir(parents=True)
        return {"id": uid, "path": str(d)}

    @app.put("/api/uploads/{uid}")
    async def put_upload(uid: str, rel: str, request: Request):
        if not UPLOAD_ID.match(uid) or not (uploads / uid).is_dir():
            raise HTTPException(404, "no such upload")
        try:
            dest = uploads / uid / safe_rel(rel)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(f".{dest.name}.part")
        n = 0
        with open(tmp, "wb") as out:          # streamed: a large file is never held in memory
            async for chunk in request.stream():
                out.write(chunk)
                n += len(chunk)
        tmp.replace(dest)
        return {"path": str(dest), "size": n}
