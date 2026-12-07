"""The routes of “Use this next time?” (keep.py) and the composer's "always ..." proposals (edits.setting_proposal).
Registered from web.py's create_app in a few lines.

    POST /api/keep/offer               {change, run}: the card's options for an accepted change
    POST /api/keep/default             {key, value, run, source, apply_here}: a lab default (logged); for a figure
                                       setting, apply_here also applies it to this analysis's figures (an edit version)
    POST /api/keep/here                {run, key, value}: a figure setting for this analysis only (an edit version)
    POST /api/keep/workflow            {run, mode: new | update | sheet, slug, name, parts, add, renamed}: a workflow
                                       saved or updated from this analysis (logged; undo restores the file before)
    POST /api/keep/propose             {text}: the composer's "always use Pfaffl" as a proposal, or a refusal
    GET  /api/keep/log                 the kept choices, newest first
    POST /api/keep/log/{id}/undo       put back what a kept choice replaced
"""

import json
import time
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel

from . import edits as edits_mod
from . import keep
from . import settings as sett
from . import workflows as wf_mod


class OfferBody(BaseModel):
    change: dict
    run: str | None = None


class DefaultBody(BaseModel):
    key: str
    value: Any = None
    run: str | None = None
    source: str = ""
    apply_here: bool = False


class HereBody(BaseModel):
    run: str
    key: str
    value: Any = None


class WorkflowBody(BaseModel):
    run: str
    mode: str = "new"                 # new | update | sheet
    slug: str | None = None
    name: str | None = None
    description: str = ""
    parts: list[str] = ["steps", "figure_page"]
    add: list[str] = []
    renamed: dict = {}
    share_root: str | None = None
    source: str = ""


class ProposeBody(BaseModel):
    text: str


def figure_edit_for(ed, key, value):
    """The figure edit set with one figure lab setting applied to this analysis (every panel)."""
    ed = json.loads(json.dumps(ed))
    if key == "figures.palette":
        ed["palette"], ed["colors"] = value, {}
    elif key == "figures.journal":
        ed["preset"] = value
        ed["text_size"] = None                      # the new format's default text size
    elif key == "figures.show_as":
        ed["show_as"] = {"*": value} if value else {}
    elif key in ("figures.error", "figures.show_ns"):
        k = key.split(".", 1)[1]
        det = dict(ed.get("details") or {})
        star = {**(det.get("*") or {}), k: value}
        if k == "show_ns" and value:
            star["p_format"] = "stars"              # "ns" is drawn with stars only
        det["*"] = star
        for pid in list(det):
            if pid != "*":
                det[pid] = {a: b for a, b in det[pid].items() if a != k}
        ed["details"] = {p: d for p, d in det.items() if d}
    else:
        raise ValueError(f"{key} is not a figure setting")
    return ed


def register(app, *, home, cfg, client, job_or_404, jobs, workflows, shared_workflow_dirs, library, pindex,
             final_figures, inherit_figure_edits):
    home = Path(home)

    def lab():
        return sett.load(home / "settings.json")

    def analysis_of(run):
        if not run:
            return None, None
        try:
            a = pindex.analysis_of_run(run)
        except Exception:  # noqa: BLE001 - the index may be rebuilding: the run id is enough
            a = None
        return (a or {}).get("key") or f"run:{run}", (a or {}).get("name") or (job_or_404(run).title if run else None)

    def run_assays(run):
        if not run:
            return []
        rec = wf_mod.methods_mod._read(job_or_404(run).out_dir, "recipe.json", {}) or {}
        return wf_mod._assays(rec)

    def apply_to_figures(run, key, value, summary):
        from . import figedits as FE
        from . import figspec
        from . import figures as F
        out = job_or_404(run).out_dir
        m = final_figures(run)
        ed = figure_edit_for(FE.load(out), key, value)
        try:
            clean, _ = FE.validate(ed, {p["id"]: p for p in m["panels"]}, series=figspec.sample_colors(out)["order"],
                                   style=m["style"])
        except FE.Refused as e:
            raise HTTPException(400, str(e)) from None
        n = FE.save(out, clean, summary)["n"]
        F.build(out)
        return n

    @app.post("/api/keep/offer")
    def keep_offer(body: OfferBody):
        try:
            return keep.offer(body.change, lab(), workflows.list(shared_workflow_dirs()), run_assays(body.run))
        except (ValueError, sett.SettingError) as e:
            raise HTTPException(400, str(e)) from None

    @app.post("/api/keep/default")
    def keep_default(body: DefaultBody):
        akey, aname = analysis_of(body.run)
        try:
            e = keep.set_lab_default(home, body.key, body.value, source=body.source, run=body.run, analysis=akey,
                                     analysis_name=aname)
        except sett.SettingError as err:
            raise HTTPException(400, str(err)) from None
        here = None
        if body.apply_here and body.run and body.key.startswith("figures."):
            here = apply_to_figures(body.run, body.key, e["new"], f"{e['label']}: {e['new_words']} (the lab default)")
        vals = lab()
        return {"entry": e, "applied_here": here, "lab": vals, "settings": sett.effective(vals)}

    @app.post("/api/keep/here")
    def keep_here(body: HereBody):
        if not body.key.startswith("figures.") or body.key not in sett.BY_KEY:
            raise HTTPException(400, "only a figure setting applies to one analysis here")
        try:
            v = sett.coerce(body.key, body.value)
        except sett.SettingError as err:
            raise HTTPException(400, str(err)) from None
        n = apply_to_figures(body.run, body.key, v, f"{sett.BY_KEY[body.key].label}: {sett.value_words(body.key, v)}")
        return {"version": n}

    def wait_finished(run, timeout=120):
        t0 = time.time()
        while time.time() - t0 < timeout:
            j = jobs.get(run)
            if j is None or j.status not in ("queued", "running"):
                break
            time.sleep(0.3)
        out = job_or_404(run).out_dir
        if not (out / "meta.json").exists():
            raise HTTPException(409, "this analysis has not finished yet")
        return out

    @app.post("/api/keep/workflow")
    def keep_workflow(body: WorkflowBody):
        j = job_or_404(body.run)
        out = wait_finished(body.run)
        try:
            inherit_figure_edits(body.run)          # a new version starts from its parent's figure page
            final_figures(body.run)                 # the panels' kinds and titles for the page
        except HTTPException:
            pass
        dirs = shared_workflow_dirs()
        akey, aname = analysis_of(body.run)
        parts = [p for p in body.parts if p in ("steps", "figure_page")]
        try:
            if body.mode == "new":
                name = (body.name or j.title or "").strip()
                slug = wf_mod.slugify(name)
                try:
                    workflows.path(slug, dirs)
                    raise HTTPException(409, f"a workflow called “{name}” exists: update it, or choose another name")
                except wf_mod.WorkflowError:
                    pass
                folder = None
                if body.share_root:
                    r = next((r for r in library.roots() if r["id"] == body.share_root), None)
                    if r is None or not r["online"]:
                        raise HTTPException(400, "that library folder is not available")
                    folder = Path(r["path"]) / "BenchAnalyst" / "workflows"
                wf = workflows.save_from_run(out, name, body.description, folder=folder, experiment=j.experiment,
                                             figure="figure_page" in parts)
                if body.add or body.renamed:
                    wf, _ = workflows.add_sheet_columns(wf["slug"], body.add, body.renamed, dirs)
                kind, backup = "workflow_new", None
                what = f"Workflow “{wf['name']}” saved from this analysis"
            elif body.mode == "update":
                if not body.slug:
                    raise HTTPException(400, "which workflow?")
                wf, backup = workflows.update_from_run(body.slug, out, parts or ["steps"], dirs)
                kind = "workflow_update"
                what = f"Workflow “{wf['name']}” updated: " + " and ".join(
                    {"steps": "steps and gates", "figure_page": "figure page"}[p] for p in (parts or ["steps"]))
            elif body.mode == "sheet":
                if not body.slug:
                    raise HTTPException(400, "which workflow?")
                wf, backup = workflows.add_sheet_columns(body.slug, body.add, body.renamed, dirs)
                kind = "workflow_sheet"
                cols = list(body.add) + [f"{a} → {b}" for a, b in body.renamed.items()]
                what = f"Workflow “{wf['name']}”: sheet column{'s' if len(cols) > 1 else ''} {', '.join(cols)}"
            else:
                raise HTTPException(400, "mode must be new, update or sheet")
        except wf_mod.WorkflowError as err:
            raise HTTPException(400, str(err)) from None
        page = wf.get("figure_page") or {}
        if page.get("summary") and "figure_page" in parts:
            what += f" (figure page: {page['summary']})"
        entry = keep.log_workflow(home, kind, wf, workflows.path(wf["slug"], dirs), backup, source=body.source,
                                  run=body.run, analysis=akey, analysis_name=aname, what=what)
        if j.experiment:
            library.log(j.experiment).add("workflow_saved", name=wf["name"], run=j.id)
        return {"workflow": wf, "entry": entry}

    def ask_model(prompt):
        if getattr(app.state, "labeling_assistant", None) == "rules" or getattr(app.state, "keep_assistant", None) == "rules":
            return ""                                # no model here (the demo server): the schema's words only
        cl = client()
        if cl is None:
            if not cfg.model or not cfg.base_url:
                return ""
            from openai import OpenAI

            from .agent import check_local
            if not cfg.allow_remote:
                check_local(cfg.base_url)
            cl = OpenAI(base_url=cfg.base_url, api_key=cfg.api_key, timeout=30, max_retries=0)
        r = cl.chat.completions.create(model=cfg.model, messages=[{"role": "user", "content": prompt}], max_tokens=200,
                                       temperature=0)
        return r.choices[0].message.content or ""

    def propose(text):
        """{"proposal": ...} | {"refused": ...} for a message that asks for a lab default; None otherwise."""
        try:
            p = edits_mod.setting_proposal(text, lab(), ask_model)
        except edits_mod.KeepRefused as e:
            return {"refused": str(e), "text": text, "here_text": edits_mod._strip_intent(text).strip()}
        if p is None:
            return None
        return {"proposal": {**p, "here_text": edits_mod._strip_intent(text).strip()}}

    app.state.keep_propose = propose

    @app.post("/api/keep/propose")
    def keep_propose(body: ProposeBody):
        return propose(body.text) or {"proposal": None}

    @app.get("/api/keep/log")
    def keep_log():
        return {"entries": list(reversed(keep.KeptLog(home).entries()))}

    @app.post("/api/keep/log/{eid}/undo")
    def keep_undo(eid: str):
        try:
            e = keep.undo(home, eid, workflows)
        except KeyError:
            raise HTTPException(404, "no such kept choice") from None
        except ValueError as err:
            raise HTTPException(409, str(err)) from None
        vals = lab()
        return {"entry": e, "lab": vals, "settings": sett.effective(vals)}

    return {"propose": propose}
