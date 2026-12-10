"""Routes of custom analysis steps (custom_step.py), registered from web.py's create_app in a few lines.

    GET    /api/runs/{jid}/custom-steps             the run's custom steps: name, purpose, code, sha256, inputs,
                                                    outputs (stored IDs with values), tables and figures, review,
                                                    sandbox layers and package versions, and every attempt
    GET    /api/custom-steps/approvals              custom code approved on this machine for replay, by sha256
    POST   /api/custom-steps/approvals              {sha256, code, name, workflow?, experiment?}: approve that code
    DELETE /api/custom-steps/approvals/{sha}        withdraw an approval
    GET    /api/workflows/{slug}/custom-steps       a workflow's custom steps, each with its approval on this machine
    GET    /api/custom-steps/sandbox                which sandbox layers this machine has (sandbox-exec or not)
    GET    /api/runs/{jid}/custom-steps/inputs      what a step can read: data files, files the run wrote, stored
                                                    tables ([{value, label}])
    POST   /api/runs/{jid}/custom-steps/try         {name, code, inputs}: run the scientist's code once in the
                                                    sandbox, store nothing ({inputs, dry_run, sha256})
An edited step becomes a new version through POST /api/runs/{jid}/regate with {"kind": "custom_code", ...}
(tools_custom.custom_code_hook); in an analysis built by hand the step itself changes (manual.py).
"""

import json
import re
from pathlib import Path

from fastapi import HTTPException
from pydantic import BaseModel

from . import custom_step as cs
from . import workflows as wf_mod
from .artifacts import ArtifactStore

SHA = re.compile(r"^[0-9a-f]{64}$")
APPROVAL_NEEDED = "Custom code needs approval on this machine"


class TryBody(BaseModel):
    name: str = "my_step"
    code: str = ""
    inputs: list[str] = []


def run_workspace(run_dir):
    """A workspace over a finished analysis's folder, for reading its inputs (data files, its CSVs, its stored
    tables); an analysis built by hand gives its live session's workspace."""
    from . import manual
    from . import tools as T
    run = Path(run_dir)
    if manual.is_manual(run):
        return manual.get(run).ws
    meta = _read(run / "meta.json", {}) or {}
    if not meta.get("data_dir"):
        raise HTTPException(409, "this analysis has no data folder recorded")
    ws = T.Workspace(meta["data_dir"], run)
    ws.store = ArtifactStore.load(run) if (run / "artifacts.json").exists() else ws.store
    ws.settings = dict(meta.get("settings") or {})
    ws.outputs = sorted(p.name for p in run.glob("*.csv"))
    return ws


class ApproveBody(BaseModel):
    sha256: str
    code: str
    name: str = ""
    workflow: str | None = None
    experiment: str | None = None


def _read(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, json.JSONDecodeError):
        return default


def run_steps(run_dir):
    """The custom steps of a finished (or running) analysis, for the Analysis stage's code view."""
    run = Path(run_dir)
    rec = _read(run / "recipe.json", {}) or {}
    store = ArtifactStore.load(run) if (run / "artifacts.json").exists() else None
    out = []
    recorded = {s.get("name"): s for s in rec.get("custom_steps") or []}
    names = list(recorded)
    if (run / "custom").is_dir():
        names += sorted(p.name for p in (run / "custom").iterdir() if p.is_dir() and p.name not in recorded)
    for name in names:
        s = recorded.get(name) or {}
        attempts = []
        for f in sorted((run / "custom" / name).glob("*/step.json")) if (run / "custom" / name).is_dir() else []:
            a = _read(f, {}) or {}
            attempts.append({"attempt": f.parent.name, "ok": a.get("ok"), "sha256": a.get("sha256"),
                             "error": (a.get("error") or {}).get("message") if isinstance(a.get("error"), dict) else None,
                             "folder": str(f.parent.relative_to(run))})
        last = _read(sorted((run / "custom" / name).glob("*/step.json"))[-1], {}) \
            if (run / "custom" / name).is_dir() and list((run / "custom" / name).glob("*/step.json")) else {}
        values, tables, figures, texts = [], [], [], []
        prov = {}
        for aid in s.get("outputs") or []:
            a = store.get(aid) if store else None
            if a is None:
                continue
            prov = prov or a.provenance
            if a.kind == "number":
                v = a.value if a.value == a.value else None
                values.append({"id": aid, "value": v, "unit": a.unit})
            elif a.kind == "text":
                texts.append({"id": aid, "value": a.value})
            elif a.kind == "table":
                tables.append({"id": aid, "path": a.path})
            elif a.kind == "figure":
                figures.append({"id": aid, "path": a.path})
        c = s.get("custom") or {}
        out.append({"name": name, "stored": bool(s), "purpose": s.get("purpose") or last.get("purpose"),
                    "code": c.get("code") or last.get("code"), "sha256": c.get("sha256") or last.get("sha256"),
                    "inputs": s.get("inputs") or last.get("inputs") or [], "reviewed": s.get("reviewed"),
                    "values": values, "tables": tables, "figures": figures, "texts": texts,
                    "packages": s.get("packages") or prov.get("packages") or last.get("packages"),
                    "sandbox": prov.get("sandbox") or last.get("layers"), "wall_s": s.get("wall_s"),
                    "attempts": attempts})
    return out


def register(app, *, home, job_or_404, workflows, shared_workflow_dirs, library):
    approvals = cs.Approvals(home)

    @app.get("/api/runs/{jid}/custom-steps")
    def custom_steps_of_run(jid: str):
        j = job_or_404(jid)
        return {"steps": run_steps(j.out_dir)}

    @app.get("/api/runs/{jid}/custom-steps/inputs")
    def custom_step_inputs(jid: str):
        j = job_or_404(jid)
        return {"inputs": cs.input_choices(run_workspace(j.out_dir))}

    @app.post("/api/runs/{jid}/custom-steps/try")
    def custom_step_try(jid: str, body: TryBody):
        j = job_or_404(jid)
        try:
            return cs.try_code(run_workspace(j.out_dir), body.name, body.code, body.inputs)
        except cs.CustomStepError as err:
            raise HTTPException(400, str(err)) from None

    @app.get("/api/custom-steps/sandbox")
    def sandbox_layers():
        st = cs.sandbox_exec_status()
        return {"sandbox_exec": st["available"], "note": st["note"], "packages": cs.package_versions(),
                "timeout_s_default": cs.DEFAULT_TIMEOUT_S}

    @app.get("/api/custom-steps/approvals")
    def list_approvals():
        return {"approvals": approvals.list()}

    @app.post("/api/custom-steps/approvals")
    def approve(body: ApproveBody):
        if not SHA.match(body.sha256):
            raise HTTPException(400, "sha256 must be 64 hex characters")
        try:
            got = approvals.approve(body.sha256, name=body.name, workflow=body.workflow, code=body.code)
        except cs.CustomStepError as err:
            raise HTTPException(400, str(err)) from None
        if body.experiment:
            try:
                library.log(body.experiment).add("custom_approved", name=body.name, sha256=body.sha256,
                                                 workflow=body.workflow)
            except KeyError:
                pass
        return {"ok": True, "approval": got}

    @app.delete("/api/custom-steps/approvals/{sha}")
    def revoke(sha: str):
        if not SHA.match(sha):
            raise HTTPException(400, "sha256 must be 64 hex characters")
        return {"ok": True, "revoked": approvals.revoke(sha)}

    @app.get("/api/workflows/{slug}/custom-steps")
    def workflow_custom_steps(slug: str):
        try:
            wf = workflows.get(slug, shared_workflow_dirs())
        except wf_mod.WorkflowError as err:
            raise HTTPException(404, str(err)) from None
        listed = approvals.list()
        steps = cs.workflow_steps({"recipe": wf_mod.effective_recipe(wf)})
        return {"workflow": wf.get("name"), "steps": [
            {"name": s.get("name"), "purpose": s.get("purpose"), "code": s["custom"].get("code"),
             "sha256": s["custom"].get("sha256"), "inputs": [i.get("name") for i in s.get("inputs") or []],
             "approved": s["custom"].get("sha256") in listed, "approval": listed.get(s["custom"].get("sha256"))}
            for s in steps]}

    return {"approvals": approvals}
