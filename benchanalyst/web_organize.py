"""Putting dropped files where they belong (organize.py), for the drop layer (desktop/ui/organize.js).

    POST /api/organize/plan          {paths, project?: a project folder's root id, experiment?: an experiment id}
                                     -> the plan: in place, or where each file would go; nothing is copied yet
    GET  /api/organize/{id}          the plan again
    POST /api/organize/{id}/apply    {mode: "copy" | "move", skip: [file index], dest: {group key: folder}}
                                     -> {ops, ok, experiments}: each file copied and checked, or why not
    POST /api/organize/{id}/undo     -> {ops, ok}: the copies removed, moved files moved back

The paths are this computer's (the desktop app hands over what was dropped, with the full path); a browser cannot
give paths, so there the drop starts an upload instead and nothing is organised.
"""

from fastapi import HTTPException

from . import organize


def register(app, *, home, library):
    def _err(e):
        if isinstance(e, KeyError):
            return HTTPException(404, "no such plan")
        return HTTPException(400, str(e))

    @app.post("/api/organize/plan")
    def organize_plan(body: dict):
        paths = body.get("paths") or []
        if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
            raise HTTPException(400, "paths: a list of file or folder paths")
        try:
            return organize.plan(paths, library, home, project=body.get("project"), experiment=body.get("experiment"))
        except (ValueError, KeyError, OSError) as e:
            raise _err(e) from e

    @app.get("/api/organize/{plan_id}")
    def organize_get(plan_id: str):
        try:
            return organize.load(home, plan_id)
        except KeyError as e:
            raise _err(e) from e

    @app.post("/api/organize/{plan_id}/apply")
    def organize_apply(plan_id: str, body: dict | None = None):
        body = body or {}
        try:
            return organize.apply(plan_id, home, library, mode=body.get("mode", "copy"), skip=body.get("skip") or [],
                                  dest=body.get("dest") or {})
        except (ValueError, KeyError, OSError) as e:
            raise _err(e) from e

    @app.post("/api/organize/{plan_id}/undo")
    def organize_undo(plan_id: str):
        try:
            return organize.undo(plan_id, home, library)
        except (ValueError, KeyError, OSError) as e:
            raise _err(e) from e
