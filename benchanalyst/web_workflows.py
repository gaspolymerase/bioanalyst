"""The routes of saved workflows and their editor (workflows.py), registered from web.py's create_app in a few lines.

    GET    /api/workflows                       the lab's workflows and those shared in library folders
    GET    /api/workflows/{slug}                one workflow for the editor: with each step's tie to the replay
                                                (step_info), the parameters' and pinned settings' kinds and ranges, and
                                                its history (which entries can be restored)
    POST   /api/workflows                       {run, name, description, share_root}: saved from a finished analysis
    PUT    /api/workflows/{slug}                {changes}: an editor save (name, description, question, steps,
                                                parameters, settings, sheet columns and template), checked on the
                                                server; a new history entry with the file from before
    POST   /api/workflows/{slug}/preview        {changes}: the same checks, nothing saved -> {ok, errors, what}
    POST   /api/workflows/{slug}/restore        {id}: put the workflow back as it was before that history entry
    POST   /api/workflows/{slug}/duplicate      {name?}: a copy with a history of its own
    POST   /api/workflows/{slug}/share          {root}: moved into a library folder, where the lab shares it
    DELETE /api/workflows/{slug}                removed (a copy is kept in <home>/workflows/.versions)
    GET    /api/workflows/{slug}/figure-sources finished analyses of the same assay, each with its figure page
    PUT    /api/workflows/{slug}/figure-page    {run}: the figure page replaced from that analysis
    DELETE /api/workflows/{slug}/figure-page    the figure page removed (new analyses start from the default page)
"""

import json
import re
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import custom_step as custom_mod
from . import settings as sett
from . import workflows as wf_mod

RUN_ID = re.compile(r"^[A-Za-z0-9_\-][A-Za-z0-9_.\-]*$")


class SaveBody(BaseModel):
    run: str
    name: str
    description: str = ""
    share_root: str | None = None   # a library root: save in its BenchAnalyst/workflows folder


class EditBody(BaseModel):
    changes: dict = {}


class RestoreBody(BaseModel):
    id: str


class DuplicateBody(BaseModel):
    name: str | None = None


class ShareBody(BaseModel):
    root: str


class PageBody(BaseModel):
    run: str


def setting_info(key):
    """A setting's kind, choices and range, for the editor's controls (validated again on the server)."""
    s = sett.BY_KEY.get(key)
    if s is None:
        return {"type": "text", "label": key}
    return {"key": key, "label": s.label, "help": s.help, "type": s.type, "choices": list(s.choices),
            "choice_labels": sett.choice_labels(s) if s.type == "choice" else {}, "min": s.min, "max": s.max,
            "unit": s.unit, "default": s.default, "auto": key == "ihc.positive_threshold"}


def _read(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, json.JSONDecodeError):
        return default


def register(app, *, home, workflows, shared_workflow_dirs, library, job_or_404, final_figures,
             inherit_figure_edits):
    home = Path(home)
    approvals = custom_mod.Approvals(home)

    def versions_dir():
        return workflows.dir / ".versions"

    def view(wf, path=None):
        """A workflow as the editor shows it."""
        p = Path(path) if path else workflows.path(wf["slug"], shared_workflow_dirs())
        shared = p.parent != workflows.dir
        hist = []
        for u in reversed(wf.get("updates") or []):
            b = str(u.get("backup") or "")
            hist.append({**u, "words": wf_mod.update_words(u),
                         "restorable": bool(b) and "/" not in b and (versions_dir() / b).is_file()})
        info = {}
        for prm in wf.get("parameters") or []:
            info[prm["key"]] = setting_info(prm["key"]) if prm.get("kind") == "setting" else \
                {"type": "threshold", "label": prm.get("label"), "min": wf_mod.THRESHOLD_RANGE[0],
                 "max": wf_mod.THRESHOLD_RANGE[1], "help": prm.get("help") or ""}
        custom = custom_mod.workflow_steps({"recipe": wf_mod.effective_recipe(wf)})
        return {**wf, "shared": shared, "path": str(p), "step_info": wf_mod.step_info(wf), "param_info": info,
                "settings_info": {k: setting_info(k) for k in (wf.get("settings") or {})}, "history": hist,
                "replay": ("flow" in (wf.get("assays") or []) or bool(custom)) and not wf.get("steps_pending"),
                # custom steps (custom_step.py): replaying them needs their code approved on this machine
                "custom_steps": [{"name": s.get("name"), "sha256": s["custom"].get("sha256"),
                                  "approved": approvals.approved(s["custom"].get("sha256"))} for s in custom],
                "limits": {"name": wf_mod.MAX_NAME, "description": wf_mod.MAX_DESC, "step": wf_mod.MAX_STEP,
                           "question": wf_mod.MAX_QUESTION, "column": wf_mod.MAX_COLUMN,
                           "columns": wf_mod.MAX_COLUMNS, "template": wf_mod.MAX_TEMPLATE}}

    def get_or_404(slug):
        try:
            p = workflows.path(slug, shared_workflow_dirs())
            return wf_mod.upgrade(json.loads(p.read_text())), p
        except wf_mod.WorkflowError as err:
            raise HTTPException(404, str(err)) from None

    def root_folder(root_id):
        r = next((r for r in library.roots() if r["id"] == root_id), None)
        if r is None or not r["online"]:
            raise HTTPException(400, "that library folder is not available")
        return Path(r["path"]) / "BenchAnalyst" / "workflows", r.get("label") or Path(r["path"]).name

    def refused(err):
        return JSONResponse({"detail": str(err), "errors": err.errors}, status_code=400)

    @app.get("/api/workflows")
    def list_workflows():
        return {"workflows": workflows.list(shared_workflow_dirs())}

    @app.get("/api/workflows/{slug}")
    def get_workflow(slug: str):
        wf, p = get_or_404(slug)
        return view(wf, p)

    @app.post("/api/workflows")
    def save_workflow(body: SaveBody):
        j = job_or_404(body.run)
        folder = root_folder(body.share_root)[0] if body.share_root else None
        try:
            wf = workflows.save_from_run(j.out_dir, body.name.strip(), body.description, folder=folder,
                                         experiment=j.experiment)
        except wf_mod.WorkflowError as err:
            raise HTTPException(400, str(err)) from None
        if j.experiment:
            library.log(j.experiment).add("workflow_saved", name=wf["name"], run=j.id)
        return wf

    @app.put("/api/workflows/{slug}")
    def edit_workflow(slug: str, body: EditBody):
        get_or_404(slug)
        try:
            wf, backup, what = workflows.edit(slug, body.changes, shared_workflow_dirs())
        except wf_mod.EditRefused as err:
            return refused(err)
        except wf_mod.WorkflowError as err:
            raise HTTPException(400, str(err)) from None
        entry = (wf.get("updates") or [None])[-1] if what else None
        return {"workflow": view(wf), "what": what, "entry": entry}

    @app.post("/api/workflows/{slug}/preview")
    def preview_workflow(slug: str, body: EditBody):
        """The editor's checks without saving: a step the replay needs is refused here, as it would be on save."""
        wf, _ = get_or_404(slug)
        others = [w["name"] for w in workflows.list(shared_workflow_dirs()) if w["slug"] != slug]
        try:
            new, what = wf_mod.apply_edit(wf, body.changes, others)
        except wf_mod.EditRefused as err:
            return {"ok": False, "errors": err.errors, "what": []}
        return {"ok": True, "errors": [], "what": what, "step_info": wf_mod.step_info(new),
                "parameters": new.get("parameters")}

    @app.post("/api/workflows/{slug}/restore")
    def restore_workflow(slug: str, body: RestoreBody):
        get_or_404(slug)
        try:
            wf, entry = workflows.restore_update(slug, body.id, shared_workflow_dirs())
        except wf_mod.WorkflowError as err:
            raise HTTPException(400, str(err)) from None
        return {"workflow": view(wf), "entry": entry}

    @app.post("/api/workflows/{slug}/duplicate")
    def duplicate_workflow(slug: str, body: DuplicateBody):
        get_or_404(slug)
        try:
            wf = workflows.duplicate(slug, body.name, shared_workflow_dirs())
        except wf_mod.WorkflowError as err:
            raise HTTPException(400, str(err)) from None
        return {"workflow": view(wf)}

    @app.post("/api/workflows/{slug}/share")
    def share_workflow(slug: str, body: ShareBody):
        get_or_404(slug)
        folder, label = root_folder(body.root)
        try:
            wf, dest = workflows.share(slug, folder, label=label, extra_dirs=shared_workflow_dirs())
        except wf_mod.WorkflowError as err:
            raise HTTPException(400, str(err)) from None
        return {"workflow": view(wf, dest), "path": str(dest)}

    @app.delete("/api/workflows/{slug}")
    def delete_workflow(slug: str):
        backup = workflows.delete(slug, shared_workflow_dirs())
        return {"ok": True, "deleted": backup is not None}

    def run_assays(out):
        return wf_mod._assays(_read(Path(out) / "recipe.json", {}) or {})

    @app.get("/api/workflows/{slug}/figure-sources")
    def figure_sources(slug: str):
        """Finished analyses of the workflow's assay, newest first, each with the figure page it would give (None:
        its figures were not edited, so its page is the default one)."""
        wf, _ = get_or_404(slug)
        want = set(wf.get("assays") or [])
        rows = []
        runs = sorted((p for p in (home / "runs").iterdir() if p.is_dir() and RUN_ID.match(p.name)),
                      key=lambda p: p.name, reverse=True) if (home / "runs").is_dir() else []
        for run in runs:
            if not (run / "report.md").exists() or not (run / "recipe.json").exists():
                continue
            assays = run_assays(run)
            if want and not (want & set(assays)):
                continue
            try:
                page = wf_mod.figure_page(run)
            except Exception:  # noqa: BLE001 - an analysis whose figure edits cannot be read: not offered
                continue
            job = _read(run / "job.json", {}) or {}
            rows.append({"run": run.name, "title": job.get("title") or run.name, "started": job.get("started"),
                         "assays": assays, "summary": (page or {}).get("summary"), "has_page": bool(page),
                         "current": run.name == (wf.get("source") or {}).get("run")})
            if len(rows) >= 40:
                break
        return {"assays": sorted(want), "runs": rows}

    @app.put("/api/workflows/{slug}/figure-page")
    def replace_figure_page(slug: str, body: PageBody):
        wf, _ = get_or_404(slug)
        j = job_or_404(body.run)
        if not (j.out_dir / "report.md").exists():
            raise HTTPException(409, "that analysis has not finished")
        assays = run_assays(j.out_dir)
        if wf.get("assays") and not set(wf["assays"]) & set(assays):
            raise HTTPException(400, f"that analysis is {', '.join(assays) or 'another assay'}; this workflow is "
                                     f"{', '.join(wf['assays'])}: choose an analysis of the same assay")
        try:
            inherit_figure_edits(body.run)          # a new version starts from its parent's figure page
            final_figures(body.run)                 # the panels' kinds and titles for the page
        except HTTPException:
            pass
        page = wf_mod.figure_page(j.out_dir)
        if not page:
            raise HTTPException(400, "that analysis's figures were not edited: its page is the default one (use "
                                     "Remove figure page for that)")
        try:
            new, _ = workflows.set_figure_page(slug, page, body.run, shared_workflow_dirs(), source_title=j.title)
        except wf_mod.WorkflowError as err:
            raise HTTPException(400, str(err)) from None
        return {"workflow": view(new)}

    @app.delete("/api/workflows/{slug}/figure-page")
    def remove_figure_page(slug: str):
        get_or_404(slug)
        try:
            new, _ = workflows.set_figure_page(slug, None, None, shared_workflow_dirs())
        except wf_mod.WorkflowError as err:
            raise HTTPException(400, str(err)) from None
        return {"workflow": view(new)}

    return {"view": view}
