"""Routes for the lab's BioManager (biomanager.py): the connection, its experiments, and results sent back.

    GET    /api/biomanager                           the connection (address, who, the token's first characters)
    PUT    /api/biomanager {url, token}              check the token with BioManager, then keep it (0600)
    DELETE /api/biomanager                           forget the address and token
    GET    /api/biomanager/experiments?status=       the lab's experiments the person may see, each with the
                                                     analysis folder made from it here, if any
    GET    /api/biomanager/experiments/{id}          one experiment's facts (groups, readout, reading days)
    POST   /api/biomanager/experiments/{id}/import   write it into <home>/biomanager/<id>-<name>/ (a library root)
                                                     and answer the library experiment to open
    GET    /api/biomanager/projects                  the lab's projects and folders in BioManager
    GET    /api/biomanager/runs/{jid}                whether a run's data came from BioManager, and from which; the
                                                     links to its animals and steps there; the report sent back and
                                                     what became of it (asked again while it waits)
    POST   /api/biomanager/runs/{jid}/send {title}   propose the run's report as a notebook page in BioManager

An experiment brought in from BioManager is analysed where BioManager keeps it: the sidebar puts its analysis in a
project named as BioManager's project, in folders named as BioManager's (projects.ProjectIndex.mirror). Its files
stay in <home>/biomanager/<id>-<name>/ whatever folder it is in, so moving it in BioManager never moves a run's data;
fetching it again, or opening this page's list, moves only its place in the sidebar.
"""

import hashlib
import html
import json
from pathlib import Path

from . import biomanager as B
from . import biomanager_oauth as OA
from .projects import ProjectIndex


PAGE_HEADERS = {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'", "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer"}      # the address held the code: no referrer, nothing kept


def _page(title, text):
    """The tab the sign-in ends in: one sentence, no script."""
    t, x = html.escape(title), html.escape(text)
    return (f"<!DOCTYPE html><html lang=en><meta charset=utf-8><title>{t}</title><style>body{{font:15px/1.5 "
            f"-apple-system,system-ui,sans-serif;max-width:32em;margin:18vh auto;padding:0 20px;color:#1d1d1f}}"
            f"h1{{font-size:22px}}</style><h1>{t}</h1><p>{x}</p></html>")


def register(app, *, home, library, job_or_404):
    from fastapi import HTTPException, Request
    from fastapi.responses import HTMLResponse
    from pydantic import BaseModel

    home = Path(home)
    root = home / "biomanager"
    pindex = ProjectIndex(home, library)

    def group_of(server):
        """One lab's BioManager, in the sidebar index's ids."""
        return "bm" + hashlib.sha1(B.normalise_url(server or "").encode()).hexdigest()[:8]

    def tree_path(folder):
        """[(id, name), ...] from an experiment's project down to its folder in BioManager."""
        if not folder:
            return []
        names = [str(n) for n in folder.get("path") or []]
        ids = [str(i) for i in folder.get("ids") or []] or names
        return list(zip(ids, names))

    class ConnectBody(BaseModel):
        url: str
        token: str

    class SendBody(BaseModel):
        title: str | None = None

    def fail(e):
        status = e.status if 400 <= (e.status or 0) < 500 else 502
        raise HTTPException(status, str(e)) from None

    def client():
        try:
            return B.Client.from_home(home)
        except B.BioManagerError as e:
            fail(e)

    def ensure_root():
        root.mkdir(parents=True, exist_ok=True)
        try:
            return library.add_root(str(root), label="BioManager")
        except ValueError:
            return next((r for r in library.roots() if Path(r["path"]) == root.resolve()), None)

    def made_here():
        """{BioManager experiment id: library experiment id} for the folders already made from this server."""
        out = {}
        conn = B.Connection.load(home)
        if not conn or not root.is_dir():
            return out
        for d in root.iterdir():
            src = B.source_of(d)
            if src and B.normalise_url(src.get("server") or "") == B.normalise_url(conn["url"]):
                e = library.experiment_for_path(d)
                out[int(src["experiment"])] = {"experiment": (e or {}).get("id"), "fetched_at": src.get("fetched_at"),
                                               "folder": str(d)}
        return out

    @app.get("/api/biomanager")
    def biomanager_connection():
        return B.Connection.public(B.Connection.load(home))

    @app.put("/api/biomanager")
    def biomanager_connect(body: ConnectBody):
        try:
            c = B.Client(body.url, body.token)
            me = c.connect()
        except B.BioManagerError as e:
            fail(e)
        return B.Connection.public(B.Connection.save(home, c.url, c.token, me))

    # signing in at BioManager instead of pasting a token (biomanager_oauth.py)
    class SignInBody(BaseModel):
        url: str

    @app.post("/api/biomanager/oauth/start")
    def biomanager_signin(body: SignInBody, request: Request):
        # back to this server as the browser reaches it (127.0.0.1 and its port, or the desktop app's tunnel)
        back = f"{request.url.scheme}://{request.url.netloc}/api/biomanager/oauth/callback"
        try:
            return OA.start(body.url, back)
        except B.BioManagerError as e:
            fail(e)

    @app.get("/api/biomanager/oauth/callback", response_class=HTMLResponse)
    def biomanager_signed_in(state: str = "", code: str = "", iss: str = "", error: str = "",
                             error_description: str = ""):
        try:
            d = OA.finish(home, state, code or None, iss or None, error or None, error_description or None)
        except B.BioManagerError as e:
            return HTMLResponse(_page("BioAnalyst did not connect", str(e)), status_code=400, headers=PAGE_HEADERS)
        who = (d.get("user") or {}).get("name") or (d.get("user") or {}).get("username") or "you"
        return HTMLResponse(_page("BioAnalyst is connected", f"Connected to BioManager as {who}. You can close this tab "
                                  "and go back to BioAnalyst."), headers=PAGE_HEADERS)

    @app.delete("/api/biomanager")
    def biomanager_forget():
        B.Connection.forget(home)
        return {"connected": False}

    @app.get("/api/biomanager/experiments")
    def biomanager_experiments(status: str = "all"):
        if status not in ("all", "planned", "active", "paused", "done", "cancelled"):
            raise HTTPException(400, "status is all, planned, active, paused, done or cancelled")
        c = client()
        try:
            exps = c.experiments(status)
        except B.BioManagerError as e:
            fail(e)
        here = made_here()
        placed = []
        for e in exps:
            e["here"] = here.get(int(e["id"]))
            if e["here"] and e["here"].get("experiment") and "folder" in e:
                placed.append((f"exp:{e['here']['experiment']}", tree_path(e.get("folder"))))
        if placed:
            pindex.mirror_many(placed, group_of(c.url))     # a move in BioManager shows in the sidebar
        return {"server": c.url, "experiments": exps}

    @app.get("/api/biomanager/projects")
    def biomanager_projects():
        c = client()
        try:
            return {"server": c.url, "projects": c.projects()}
        except B.BioManagerError as e:
            fail(e)

    @app.get("/api/biomanager/experiments/{eid}")
    def biomanager_experiment(eid: int):
        c = client()
        try:
            e = c.experiment(eid)
        except B.BioManagerError as e:
            fail(e)
        return {**B.summary(e), "here": made_here().get(eid)}

    @app.post("/api/biomanager/experiments/{eid}/import")
    def biomanager_import(eid: int):
        c = client()
        r = ensure_root()
        try:
            got = B.import_experiment(c, eid, root)
        except B.BioManagerError as e:
            fail(e)
        library.scan(r["id"] if r else None)
        e = library.experiment_for_path(got["folder"])
        if e:
            pindex.mirror(f"exp:{e['id']}", group_of(c.url), tree_path(got["experiment"].get("folder")))
        return {**got, "library_experiment": (e or {}).get("id")}

    def source_for(jid):
        j = job_or_404(jid)
        meta = j.out_dir / "meta.json"
        data_dir = None
        if meta.exists():
            try:
                data_dir = json.loads(meta.read_text()).get("data_dir")
            except (OSError, json.JSONDecodeError):
                data_dir = None
        data_dir = data_dir or getattr(j, "data_dir", None)
        src = B.source_of(data_dir)
        if src is None and data_dir:
            # an analysis of a library experiment reads a staged copy of its files: look one level up too
            for p in Path(data_dir).parents[:4]:
                src = B.source_of(p)
                if src:
                    break
        return j, src

    @app.get("/api/biomanager/runs/{jid}")
    def biomanager_run(jid: str):
        j, src = source_for(jid)
        if not src:
            return {"linked": False}
        sent = B.Sent.load(j.out_dir)
        if sent:
            try:
                sent = B.refresh_sent(B.Client.from_home(home), j.out_dir)
            except B.BioManagerError:
                pass                                    # not connected: what was known last
        return {"linked": True, "experiment": src.get("experiment"), "name": src.get("name"), "url": src.get("url"),
                "server": src.get("server"), "report": (j.out_dir / "report.md").exists(), "sent": sent,
                "links": src.get("links") or {"animals": {}, "steps": []}}

    @app.post("/api/biomanager/runs/{jid}/send")
    def biomanager_send(jid: str, body: SendBody):
        j, src = source_for(jid)
        if not src:
            raise HTTPException(409, "This analysis didn't come from a BioManager experiment.")
        report = j.out_dir / "report.md"
        if not report.exists():
            raise HTTPException(409, "The analysis has no report yet: send it once it has finished.")
        c = client()
        try:
            got = B.send_report(c, src, report.read_text(), jid, title=body.title)
        except B.BioManagerError as e:
            fail(e)
        if got.get("id") and got.get("status") != "invalid":
            B.Sent.save(j.out_dir, got, server=c.url)
        return got
