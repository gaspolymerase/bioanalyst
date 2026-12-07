"""Routes for public data and paper reproduction (connectors/, reproduce.py).

    GET  /api/public/databases                      the databases, and whether public access is on
    PUT  /api/public/settings {enabled}              switch every connector off (or on) for this computer
    GET  /api/public/search?q=&db=a,b&n=             papers and datasets, the databases searched in parallel
    GET  /api/public/record?db=&acc=                 one record with its files
    POST /api/public/fetch {db, accession, files}    a background download into <home>/public-data (a library root)
    POST /api/reproduce/dossier {id}                 a background read of a paper (DOI, PMID, PMCID or URL)
    POST /api/reproduce/start {task|id, db, accession, files, params, mode}   fetch, write the experiment, start the run
    GET  /api/tasks/{id}                             progress and result of the background work above
    GET  /api/runs/{jid}/reproduction                the comparison with the paper (made on first ask); for an
                                                     ordinary analysis {"reproduction": false, "error": ...}
"""

import json
import threading
import time
import uuid
from pathlib import Path

from . import connectors as C
from . import reproduce as R

TASKS: dict = {}
_LOCK = threading.Lock()


def _task(kind, fn):
    tid = uuid.uuid4().hex[:12]
    t = {"id": tid, "kind": kind, "status": "running", "progress": None, "result": None, "error": None,
         "started": time.time()}
    with _LOCK:
        TASKS[tid] = t
        for old in sorted(TASKS.values(), key=lambda x: x["started"])[:-60]:
            TASKS.pop(old["id"], None)

    def progress(p):
        t["progress"] = p

    def work():
        try:
            t["result"] = fn(progress)
            t["status"] = "done"
        except (C.http.NetError, R.ReproduceError, KeyError, ValueError, FileNotFoundError) as e:
            t["status"], t["error"] = "error", str(e)[:600]
        except Exception as e:  # noqa: BLE001 - the page shows what went wrong
            t["status"], t["error"] = "error", f"{type(e).__name__}: {e}"[:600]
        t["finished"] = time.time()
    threading.Thread(target=work, daemon=True).start()
    return t


def register(app, *, home, library, start_job, job_or_404, cfg):
    from fastapi import HTTPException, Query
    from pydantic import BaseModel

    home = Path(home)
    C.http.set_home(home)
    root = home / "public-data"

    def ensure_root():
        root.mkdir(parents=True, exist_ok=True)
        try:
            library.add_root(str(root), label="Public data")
        except ValueError:
            pass                               # already there, or inside a folder the library has
        return root

    def config():
        try:
            return json.loads((home / "config.json").read_text())
        except (OSError, json.JSONDecodeError):
            return {}

    class EnabledBody(BaseModel):
        enabled: bool

    class FetchBody(BaseModel):
        db: str
        accession: str
        files: list[str] | None = None
        max_gb: float | None = None

    class DossierBody(BaseModel):
        id: str

    class StartBody(BaseModel):
        task: str | None = None
        id: str | None = None
        db: str
        accession: str
        files: list[str] | None = None
        params: dict | None = None
        mode: str = "pipeline"             # "pipeline" (no model) or "agent"
        max_gb: float | None = None

    @app.get("/api/public/databases")
    def public_databases():
        return {"enabled": C.http.enabled(), "databases": C.databases(),
                "sends": "Only the search words and accession numbers you type (or a paper names) are sent; no lab file ever is"}

    @app.put("/api/public/settings")
    def public_settings(body: EnabledBody):
        c = config()
        c.setdefault("public_data", {})["enabled"] = bool(body.enabled)
        home.mkdir(parents=True, exist_ok=True)
        (home / "config.json").write_text(json.dumps(c, indent=1))
        return {"enabled": C.http.enabled()}

    def guard(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except C.http.NetError as e:
            raise HTTPException(502, str(e)) from None
        except KeyError as e:
            raise HTTPException(404, str(e)) from None

    @app.get("/api/public/search")
    def public_search(q: str = Query(..., min_length=2, max_length=300), db: str | None = None, n: int = Query(8, le=30)):
        if not C.http.enabled():
            raise HTTPException(409, "public databases are switched off on this computer")
        return {"q": q, "results": C.search(q, [d for d in (db or "").split(",") if d] or None, n)}

    @app.get("/api/public/record")
    def public_record(db: str, acc: str):
        rec = guard(C.get, db, acc)
        rec["files"] = guard(C.files, db, acc)[:500]
        return rec

    @app.get("/api/public/resolve")
    def public_resolve(text: str = Query(..., max_length=4000)):
        return {"found": [{"db": d, "accession": a} for d, a in C.resolve(text)]}

    @app.post("/api/public/fetch")
    def public_fetch(body: FetchBody):
        ensure_root()
        lim = int(body.max_gb * 1024 ** 3) if body.max_gb else C.DEFAULT_MAX_BYTES

        def fn(progress):
            got = C.fetch(body.db, body.accession, root, names=body.files, max_bytes=lim, progress=progress)
            library.scan()
            exp = library.experiment_for_path(got["folder"]) if hasattr(library, "experiment_for_path") else None
            return {**got, "experiment": (exp or {}).get("id") if isinstance(exp, dict) else exp}
        return _task("fetch", fn)

    @app.post("/api/reproduce/dossier")
    def reproduce_dossier(body: DossierBody):
        if not C.http.enabled():
            raise HTTPException(409, "public databases are switched off on this computer")
        return _task("dossier", lambda progress: R.dossier(body.id))

    @app.get("/api/tasks/{tid}")
    def task_status(tid: str):
        t = TASKS.get(tid)
        if t is None:
            raise HTTPException(404, "no such task (the app was restarted?)")
        return t

    @app.post("/api/reproduce/start")
    def reproduce_start(body: StartBody):
        dos = None
        if body.task:
            t = TASKS.get(body.task)
            if not t or t["status"] != "done":
                raise HTTPException(409, "read the paper first (its dossier is not ready)")
            dos = t["result"]
        if body.mode not in ("pipeline", "agent"):
            raise HTTPException(400, "mode is pipeline or agent")
        ensure_root()
        lim = int(body.max_gb * 1024 ** 3) if body.max_gb else C.DEFAULT_MAX_BYTES

        def fn(progress):
            d = dos or R.dossier(body.id)
            prep = R.prepare(d, body.db, body.accession, root, files=body.files, params=body.params, max_bytes=lim,
                             progress=progress)
            library.scan()
            spec = prep["spec"]
            title = f"Reproduction: {(spec['paper'].get('title') or '')[:70]}"
            if body.mode == "pipeline":
                job = start_job(Path(prep["folder"]), title, mode="paper")
            else:
                job = start_job(Path(prep["folder"]), title, settings=R.settings_from_spec(spec),
                                extra_instructions=R.agent_instructions(spec))
            return {"run": job.id, "folder": prep["folder"], "mode": body.mode}
        return _task("reproduce", fn)

    @app.get("/api/runs/{jid}/reproduction")
    def run_reproduction(jid: str, refresh: bool = False):
        j = job_or_404(jid)
        out = j.out_dir
        res = out / R.RESULT
        if res.exists() and not refresh:
            return json.loads(res.read_text())
        meta = out / "meta.json"
        if not meta.exists():
            raise HTTPException(409, "the run has not finished")
        data = Path(json.loads(meta.read_text()).get("data_dir") or "")
        if not (data / R.SPEC).exists():
            # an ordinary analysis: a plain answer, not an error (Results asks this of every finished run, and a 404
            # showed in the browser console each time)
            return {"reproduction": False, "error": "this analysis is not a reproduction of a paper"}
        try:
            return R.compare(out, data)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(409, f"the comparison could not be made: {type(e).__name__}: {e}") from None
