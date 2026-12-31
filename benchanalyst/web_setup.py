"""Endpoints of the Labeling sheet with its assistant (redesign 3C) and of the start sheet (4A), registered from web.py.

Labeling sheet (an analysis's samples by condition fields; labeling.py):
    GET  /api/runs/{jid}/sheet                 the sheet, which cells are still the model's suggestions, the edits log
    POST /api/runs/{jid}/sheet/preview         {ops} -> the sheet after them and the cell changes; nothing is saved
    POST /api/runs/{jid}/sheet/apply           {ops, words} -> a new version of the analysis with the labels (later
                                               stages need a re-run), recorded with who and when
    POST /api/runs/{jid}/sheet/propose         {text, ops} -> the assistant's proposed cell changes; nothing changes
                                               until they are applied

Start sheet (after files are chosen for a new analysis; start_sheet.py):
    POST /api/setup/upload                     multipart files (+ sheet) -> staged, with what was detected
    POST /api/setup/stage                      {paths, sheet} -> the same for files and folders on this machine
    GET  /api/setup/{token}                    what was detected, groups, suggested questions, saved workflows (each
                                               with its question and figure page, for the chips)
    POST /api/setup/{token}/start              {question | workflow, title, sheet, ...} -> {id}: the run, with the
                                               question (or the workflow's default question) as the agent's focus
    POST /api/setup/{token}/save-workflow      {name, question, workflow, pin_settings, sheet} -> the setup saved as a
                                               workflow without running anything: assay, question, sheet template and
                                               its sample columns, the lab's settings when chosen; its steps come from
                                               the first analysis run with it
"""

import getpass
import json
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from fastapi import File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from . import cloud
from . import labeling as lab
from . import start_sheet as ss

SAFE_NAME = re.compile(r"[^A-Za-z0-9_.\-]")
SHEET_SUFFIXES = (".md", ".txt", ".yaml", ".yml")
_LOG_LOCK = threading.Lock()


def _who():
    try:
        return getpass.getuser() or "scientist"
    except Exception:  # noqa: BLE001 - no login name (a service account): still recorded
        return "scientist"


def _read(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, json.JSONDecodeError):
        return default


def _write(p, obj):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.tmp")
    tmp.write_text(json.dumps(obj, indent=1, default=str))
    tmp.replace(p)


def write_focus(out_dir, question=None, workflow=None):
    """The run's focus.json: the question it answers first and the workflow it follows (the run's header shows them;
    a workflow without steps yet is marked, so the finished run offers to fill them; the first run of an imported
    workflow carries its steps for the review banner, workflow_pkg.first_run_banner)."""
    from .workflow_pkg import first_run_banner
    wf = workflow or {}
    _write(Path(out_dir) / "focus.json", {"question": question or None, "workflow": wf.get("name"),
                                          "workflow_slug": wf.get("slug"),
                                          "steps_pending": bool(wf.get("steps_pending")) or None,
                                          "imported": first_run_banner(wf) if wf else None,
                                          "t": round(time.time(), 2)})


def focus_of(run_dir, run_dir_of):
    """The start sheet's question of a run, or of the run it is a new version of (its chain of parents)."""
    d, seen = Path(run_dir), set()
    while d is not None and str(d) not in seen and len(seen) < 50:
        seen.add(str(d))
        got = _read(d / "focus.json")
        if got:
            return got
        parent = (_read(d / "job.json", {}) or {}).get("parent")
        try:
            d = Path(run_dir_of(parent)) if parent else None
        except Exception:  # noqa: BLE001 - a parent id that is not a run here
            d = None
    return None


class OpsBody(BaseModel):
    ops: list = []
    words: str | None = None


class ProposeBody(BaseModel):
    text: str
    ops: list = []


class StageBody(BaseModel):
    paths: list[str]
    sheet: str = ""


class StartBody(BaseModel):
    title: str = ""
    sheet: str = ""
    question: str | None = None
    workflow: str | None = None
    base_url: str | None = None
    model: str | None = None
    checkpoints: bool = True
    decide: dict | str | None = None   # who decides, for this analysis (whodecides.py): a mode, or {kind: mode}
    mode: str | None = None            # "auto": Auto mode (explore.py: the AI decides everything, no review stops, then
    explore_turns: int | None = None   # it explores within this budget); "assisted" or None: as before; analyses by
    explore_minutes: float | None = None   # hand start at /api/setup/{token}/manual


class SetupBody(BaseModel):
    name: str
    question: str | None = None
    workflow: str | None = None       # the chosen workflow: its question and figure page carry over (not its steps)
    pin_settings: bool = False         # the lab's current settings for this assay, pinned in the workflow
    sheet: str = ""                    # the sheet typed on the New analysis page, if any
    description: str = ""


# ------------------------------------------------------------------ Labeling sheet
def labeling_routes(app, *, cfg, client, p2, pindex, job_or_404):
    """p2: the analysis page's helpers (web._phase2_routes): vers, labels_for_run, current_version."""
    from . import stats as stats_mod
    from .agent import check_local
    from .labelplate import plate_for, wells_of
    from .projects import run_assay
    from .tools_checkpoints import clean_labels
    vers = p2.vers

    def state(jid):
        """(sheet, context): the run's labels as a sheet, with where they come from and whether they can be saved."""
        j = job_or_404(jid)
        review = j.review_request if (j.review_request or {}).get("kind") == "labels_sheet" else None
        a = pindex.analysis_of_run(jid)
        d, cur = p2.current_version(a) if a is not None else (None, None)
        meta, agent_made, source = None, False, "recorded"
        if review:
            labels, source, agent_made = review["samples"], "proposed", True
        else:
            labels, v = p2.labels_for_run(jid)
            on_run = v or (cur if cur and cur.get("run") == jid else None)
            if on_run is not None and d is not None:
                meta = _read(vers.version_dir(d, on_run["n"]) / "sheet.json")
            confirmed = (_read(j.out_dir / "labels.json", {}) or {}).get("confirmed")
            if v is not None:
                source = "version"
                agent_made = v.get("kind") in ("run", "rerun") and not confirmed
            else:
                source = "confirmed" if confirmed else "recorded"
                agent_made = not confirmed
        data = (_read(j.out_dir / "meta.json", {}) or {}).get("data_dir") or \
            (_read(j.out_dir / "job.json", {}) or {}).get("data_dir")
        plate = plate_for(data, run_assay(j.out_dir))        # ELISA, plate readers, qPCR, multiplex (labelplate.py)
        if not labels and plate:
            # a plate run that labeled nothing yet: its samples are the plate map's sample wells
            names = []
            for w in plate["wells"].values():
                if w.get("role") in ("sample", "") and w.get("name") and w["name"] not in names:
                    names.append(w["name"])
            labels = {n: {"group": "", "replicate": "biological", "control": "none", "units": "", "pair": ""}
                      for n in names}
        sheet = lab.from_labels(labels, meta)
        if meta is None and agent_made:
            sheet["suggested"] = lab.suggested_all(sheet)
        live = j.status in ("running", "queued")
        mode = "checkpoint" if review else ("live" if live else ("edit" if cur is not None else "none"))
        if mode == "edit" and cur.get("run") != jid:
            mode = "old"
        ctx = {"jid": jid, "job": j, "analysis": a, "dir": d, "current": cur, "source": source, "mode": mode,
               "plate": plate, "review": review}
        return sheet, ctx

    def out(sheet, ctx, **extra):
        labels = lab.to_labels(sheet)
        cur = ctx["current"]
        d = ctx["dir"]
        log = []
        if d is not None and (Path(d) / "labeling.jsonl").exists():
            for line in (Path(d) / "labeling.jsonl").read_text().splitlines()[-30:]:
                try:
                    log.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return {"sheet": sheet, "labels": labels, "statistics": stats_mod.choose_design(labels),
                "groups": lab.groups(sheet), "values": {f: lab.values(sheet, f)
                                                         for f in sheet["fields"] + list(lab.ROLE_FIELDS)},
                "board": {f: lab.board_order(sheet, f) for f in sheet["fields"]},     # the board's columns, in order
                "role_fields": list(lab.ROLE_FIELDS), "role_labels": lab.ROLE_LABELS,
                "controls": list(stats_mod.CONTROL_ROLES), "source": ctx["source"], "mode": ctx["mode"],
                "waiting": ctx["mode"] == "checkpoint", "plate": ctx["plate"],
                "version": (cur or {}).get("n"), "current_run": (cur or {}).get("run"),
                "stale": (cur or {}).get("stale") or [] if cur and cur.get("run") == ctx["jid"] else [],
                "key": (ctx["analysis"] or {}).get("key"), "edits": list(reversed(log)), "who": _who(),
                "assistant": {"mode": getattr(app.state, "labeling_assistant", "model"), "model": cfg.model,
                              "provider": cfg.provider},
                "note": (ctx["review"] or {}).get("note") or "", **extra}

    def run_ops(sheet, ops, ctx):
        try:
            return lab.apply_ops(sheet, ops, wells=wells_of(ctx["plate"]))     # painted wells: the plate's samples
        except lab.SheetError as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/runs/{jid}/sheet")
    def sheet_get(jid: str):
        sheet, ctx = state(jid)
        return out(sheet, ctx)
    app.state.sheet_of = sheet_get           # the composer's answers read the labels too (web_ask.py)

    @app.post("/api/runs/{jid}/sheet/preview")
    def sheet_preview(jid: str, body: OpsBody):
        sheet, ctx = state(jid)
        new, changes, field_ops = run_ops(sheet, body.ops, ctx)
        return out(new, ctx, changes=changes, field_ops=field_ops, base=sheet["rows"])

    @app.post("/api/runs/{jid}/sheet/apply")
    def sheet_apply(jid: str, body: OpsBody):
        """The sheet's edits as a new version of the analysis: the labels change (Analysis, Results and Figures need
        a re-run, which records them as the conditions), the cells edited stop being suggestions, and the edit is
        logged with who made it, when and how (the sheet, or the assistant with or without the model)."""
        sheet, ctx = state(jid)
        if ctx["mode"] == "checkpoint":
            raise HTTPException(409, "the agent is waiting for these labels: confirm them instead")
        if ctx["mode"] == "live":
            raise HTTPException(409, "the agent is working; labels can be changed when it finishes")
        if ctx["mode"] == "old":
            raise HTTPException(409, f"this is not the current version: open version {ctx['current']['n']} to change "
                                     "its labels")
        if ctx["mode"] != "edit":
            raise HTTPException(409, "this analysis has no version to change yet")
        new, changes, field_ops = run_ops(sheet, body.ops, ctx)
        if not changes and not field_ops:
            return out(sheet, ctx, changes=[], field_ops=[], applied=None)
        try:
            labels = clean_labels(lab.to_labels(new))
        except Exception as err:  # noqa: BLE001 - clean_labels raises ToolError
            raise HTTPException(400, str(err)) from None
        relabel = bool(changes) or any(f["op"] in ("rename_field", "group_field") for f in field_ops)
        summary = _summary(changes, field_ops)
        vias = sorted({c.get("via", "sheet") for c in changes} | {f.get("via", "sheet") for f in field_ops})
        d = ctx["dir"]
        newv = vers.new_version(d, kind="labels", summary=summary,
                                changes=[{"stage": "label", "label": "Labeling · samples"}],
                                words=(body.words or None), labels=labels,
                                stale=["analysis", "results", "figures"] if relabel else None)
        who, t = _who(), round(time.time(), 2)
        _write(vers.version_dir(d, newv["n"]) / "sheet.json",
               {"fields": new["fields"], "group_field": new.get("group_field"), "suggested": new.get("suggested") or {},
                "levels": new.get("levels") or {}, "who": who, "t": t})
        rec = {"t": t, "who": who, "version": newv["n"], "run": jid, "summary": summary, "changes": changes,
               "field_ops": field_ops, "words": body.words or None, "via": vias}
        with _LOG_LOCK, open(Path(d) / "labeling.jsonl", "a") as f:
            f.write(json.dumps(rec, default=str) + "\n")
        vers.add_turn(d, kind="change", words=body.words or None, stage="label",
                      summary=summary + (" Analysis, Results and Figures need a re-run." if relabel else ""),
                      changes=newv["changes"], version=newv["n"])
        sheet2, ctx2 = state(jid)
        return out(sheet2, ctx2, changes=changes, field_ops=field_ops, applied=newv["n"])

    def ask_model(sheet, text):
        cl = client()
        if cl is None:
            if not cfg.allow_remote:
                check_local(cfg.base_url)
            from openai import OpenAI
            cl = OpenAI(base_url=cfg.base_url, api_key=cfg.api_key, timeout=90, max_retries=0)
        r = cl.chat.completions.create(model=cfg.model, messages=lab.model_messages(sheet, text), max_tokens=2000,
                                       temperature=0)
        return r.choices[0].message.content or ""

    @app.post("/api/runs/{jid}/sheet/propose")
    def sheet_propose(jid: str, body: ProposeBody):
        """A correction in words -> the cell changes it means, checked against the sheet (only its samples and
        columns, values the columns take; anything else is refused). The configured model reads it; without one
        (the demo, or no answer) simple patterns are read instead, and the reply says which."""
        text = (body.text or "").strip()[:2000]
        if not text:
            raise HTTPException(400, "write a correction")
        sheet, ctx = state(jid)
        if body.ops:
            sheet = run_ops(sheet, body.ops, ctx)[0]
        base = {"text": text, "model": cfg.model}
        note = None
        if getattr(app.state, "labeling_assistant", "model") != "rules":
            try:
                content = ask_model(sheet, text)
            except Exception as e:  # noqa: BLE001 - no model answering: the rules below
                note = f"The model did not answer ({type(e).__name__}); read with simple rules instead."
            else:
                try:
                    p = lab.parse_model_reply(sheet, content)
                    return {**base, **p, "via": "model", "refused": False}
                except lab.ReplyFormatError as e:
                    note = f"The model's reply could not be used ({e}); read with simple rules instead."
                except lab.SheetError as e:
                    return {**base, "via": "model", "refused": True, "reason": str(e), "changes": [],
                            "message": f"Not changed: {e}."}
        else:
            note = "No model in this demo: read with simple rules."
        try:
            p = lab.propose_rules(sheet, text)
        except lab.SheetError as e:
            return {**base, "via": "rules", "refused": True, "reason": str(e), "changes": [], "note": note,
                    "message": f"Not changed: {e}."}
        return {**base, **p, "via": "rules", "refused": False, "note": note}


def _summary(changes, field_ops):
    parts = []
    by = {}
    for c in changes:
        by.setdefault((c["field"], c["new"]), []).append(c["sample"])
    for (f, new), samples in by.items():
        who = ", ".join(samples[:6]) + (f" and {len(samples) - 6} more" if len(samples) > 6 else "")
        parts.append(f"{lab.ROLE_LABELS.get(f, f)} = {new or 'empty'} for {who}")
    for f in field_ops:
        if f["op"] == "add_field":
            parts.append(f"added the column {f['field']}")
        elif f["op"] == "rename_field":
            parts.append(f"renamed {f['field']} to {f['to']}")
        elif f["op"] == "group_field":
            parts.append(f"groups compared by {f['field'] or 'nothing'}")
        elif f["op"] == "accept":
            parts.append(f"accepted {f['cells']} suggested label{'s' if f['cells'] != 1 else ''}")
        elif f["op"] == "add_value":
            parts.append(f"added the group {f['value']} to {f['field']}")
        elif f["op"] == "rename_value":
            parts.append(f"renamed the group {f['value']} to {f['to']} ({f['field']})")
        elif f["op"] == "remove_value":
            parts.append(f"removed the group {f['value']} ({f['field']})")
    vias = {c.get("via") for c in changes}
    how = " (assistant)" if any(str(v).startswith("assistant") for v in vias) else ""
    return ("Labeling" + how + ": " + "; ".join(parts) + ".") if parts else "Labeling: no change."


# ------------------------------------------------------------------ start sheet
def start_routes(app, *, home, cfg, start_job, job_cfg, workflows, shared_workflow_dirs):
    from .detect import detect_folder
    staged: dict[str, dict] = {}
    app.state.setup_staged = staged        # "I'll do it myself" starts a manual analysis from them (web_manual.py)
    home = Path(home)

    def has_sheet(d):
        return any(p.suffix in SHEET_SUFFIXES for p in Path(d).iterdir() if p.is_file())

    def new_dir():
        tok = uuid.uuid4().hex[:12]
        d = home / "uploads" / tok
        d.mkdir(parents=True)
        return tok, d

    def detection(tok):
        s = staged.get(tok)
        if s is None:
            raise HTTPException(404, "these files are no longer staged: choose them again")
        d = Path(s["dir"])
        det = detect_folder(d)
        sheet_text = s.get("sheet") or ""
        if not sheet_text and det.get("sheet"):
            try:
                sheet_text = (d / det["sheet"]).read_text(errors="replace")
            except OSError:
                sheet_text = ""
        groups = ss.guess_groups(det, d, sheet_text)
        sugg = ss.suggestions(det, groups, sheet_text)
        wfs = workflows.list(shared_workflow_dirs())
        a = det.get("assay")
        fam = ss.family(a)
        for w in wfs:
            w["matches"] = bool(fam and fam in (w.get("assays") or []))
        wfs.sort(key=lambda w: (not w["matches"], (w.get("name") or "").lower()))
        s["det"], s["groups"], s["sheet_text"] = det, groups, sheet_text
        return {"token": tok, "folder": str(d), "in_place": not s["own"], "assay": a, "label": det.get("label"),
                "confidence": det.get("confidence"), "evidence": det.get("evidence") or [],
                "n_files": len(det.get("files") or []), "samples": det.get("samples") or [],
                "groups": groups, "line": ss.files_line(det, groups), "suggestions": sugg,
                "workflows": [{k: w.get(k) for k in ("slug", "name", "description", "assays", "matches", "shared",
                                                     "question", "figure_page", "n_steps", "steps_pending")}
                              for w in wfs],
                "sheet": det.get("sheet"), "has_sheet": has_sheet(d) or bool(s.get("sheet")),
                "sheet_columns": ss.setup_columns(det, d, groups, sheet_text),
                "issues": det.get("issues") or []}

    app.state.setup_detection = detection    # the composer answers on the start sheet too (web_ask.py)

    @app.post("/api/setup/upload")
    async def setup_upload(files: list[UploadFile] = File(...), sheet: str = Form("")):
        tok, d = new_dir()
        for f in files:
            name = SAFE_NAME.sub("_", Path(f.filename or "file").name)
            with open(d / name, "wb") as out:
                shutil.copyfileobj(f.file, out)
        if sheet.strip():
            (d / "experiment.md").write_text(sheet)
        staged[tok] = {"dir": str(d), "own": True, "sheet": sheet, "t": time.time()}
        return detection(tok)

    @app.post("/api/setup/stage")
    def setup_stage(body: StageBody):
        """Files or folders on this machine (the desktop app's dialog). One folder with its own sheet and none typed:
        analyzed in place. Otherwise hard links (copies across disks) in a staging folder of this app, which can hold
        the typed sheet, or a draft from the files when there is none."""
        from .datafiles import _link_or_copy, stage_own_files
        paths = [Path(p).expanduser() for p in body.paths]
        if not paths:
            raise HTTPException(400, "choose files or a folder")
        for p in paths:
            if not p.is_absolute() or not p.exists():
                raise HTTPException(400, f"not found: {p}")
        try:                        # linking or copying a file a cloud drive keeps online would download it first
            cloud.refuse_if_online_only(paths)
        except ValueError as e:
            raise HTTPException(409, str(e)) from None
        if len(paths) == 1 and paths[0].is_dir() and not body.sheet.strip() and has_sheet(paths[0]):
            tok = uuid.uuid4().hex[:12]
            staged[tok] = {"dir": str(paths[0].resolve()), "own": False, "sheet": "", "t": time.time()}
            return detection(tok)
        tok, d = new_dir()
        for p in paths:
            p = p.resolve()
            if p.is_dir():
                stage_own_files(p, d if len(paths) == 1 else d / SAFE_NAME.sub("_", p.name))
            else:
                _link_or_copy(p, d / SAFE_NAME.sub("_", p.name))
        if body.sheet.strip():
            (d / "experiment.md").write_text(body.sheet)
        staged[tok] = {"dir": str(d), "own": True, "sheet": body.sheet, "t": time.time(),
                       "paths": [str(p) for p in paths]}
        return detection(tok)

    @app.get("/api/setup/{token}")
    def setup_get(token: str):
        return detection(token)

    @app.post("/api/setup/{token}/start")
    def setup_start(token: str, body: StartBody):
        """Start the analysis: with a saved workflow (the agent follows it, as when applied from an experiment), or
        with the chosen question as the agent's focus (it answers it first; the report's headline addresses it), or
        neither (analyse everything)."""
        s = staged.get(token)
        if s is None:
            raise HTTPException(404, "these files are no longer staged: choose them again")
        d = Path(s["dir"])
        q = ss.clean_question(body.question)
        if body.workflow and q:
            raise HTTPException(400, "choose a question or a saved workflow, not both")
        wf = None
        if body.workflow:
            from . import workflows as wf_mod
            try:
                wf = workflows.get(body.workflow, shared_workflow_dirs())
            except wf_mod.WorkflowError as err:
                raise HTTPException(404, str(err)) from None
        if body.sheet.strip() and body.sheet != s.get("sheet"):
            if not s["own"]:
                raise HTTPException(409, "this folder is analyzed in place: choose it again to add a sheet")
            (d / "experiment.md").write_text(body.sheet)
            s["sheet"] = body.sheet
        if not has_sheet(d):
            if not s["own"]:
                raise HTTPException(400, "add an experiment sheet (text) or upload one")
            det = s.get("det") or detect_folder(d)
            draft = (wf or {}).get("sheet_template") or det.get("draft_sheet") or f"# {body.title or 'analysis'}\n"
            if q:
                draft += f"\nQuestion: {q}\n"
            (d / "experiment.md").write_text(draft)
        title = body.title.strip() or (Path(s["paths"][0]).name if s.get("paths") and len(s["paths"]) == 1
                                       else (d.name if not s["own"] else "analysis"))
        run_cfg = job_cfg(body.base_url or None, body.model or None)
        from . import whodecides as wd
        try:
            decide = wd.clean_analysis(body.decide)
        except wd.DecideError as err:
            raise HTTPException(400, str(err)) from None
        if body.mode not in (None, "", "auto", "assisted"):
            raise HTTPException(400, "mode must be auto or assisted; an analysis by hand starts at "
                                     f"/api/setup/{token}/manual")
        auto = {"turns": body.explore_turns, "minutes": body.explore_minutes} if body.mode == "auto" else None
        if wf is not None:
            # the workflow's own default question is the focus (workflows.guided puts it in the instructions)
            q = (wf.get("question") or "") if not q else q
            job = start_job(d, title, run_cfg, workflow=wf, mode="guided", checkpoints=body.checkpoints, decide=decide,
                            auto=auto)
        else:
            job = start_job(d, title, run_cfg, extra_instructions=ss.focus_note(q), checkpoints=body.checkpoints,
                            decide=decide, auto=auto)
        write_focus(job.out_dir, question=q, workflow=wf)
        staged.pop(token, None)
        return {"id": job.id, "question": q or None, "workflow": (wf or {}).get("name"),
                "mode": "auto" if auto is not None else "assisted"}

    @app.post("/api/setup/{token}/save-workflow")
    def setup_save_workflow(token: str, body: SetupBody):
        """This setup saved as a workflow, without running anything: the assay that was detected, the question, the
        sheet template (the sheet typed or found with the files, else the draft from the files) with the sample
        columns of a sample sheet or of the groups found, and the lab's settings for this assay when chosen. A chosen
        workflow lends its question (when none is chosen) and its figure page, not its steps: the steps come from the
        first analysis run with the new workflow, offered when that analysis finishes. The files stay staged, so the
        analysis can still be started."""
        from . import settings as sett
        from . import workflows as wf_mod
        s = staged.get(token)
        if s is None:
            raise HTTPException(404, "these files are no longer staged: choose them again")
        d = Path(s["dir"])
        det = s.get("det") or detect_folder(d)
        base = None
        if body.workflow:
            try:
                base = workflows.get(body.workflow, shared_workflow_dirs())
            except wf_mod.WorkflowError as err:
                raise HTTPException(404, str(err)) from None
        typed = body.sheet.strip() or (s.get("sheet") or "").strip()
        text = typed or s.get("sheet_text") or ""
        if not text and det.get("sheet"):
            try:
                text = (d / det["sheet"]).read_text(errors="replace")
            except OSError:
                text = ""
        text = text or det.get("draft_sheet") or ""
        groups = s.get("groups") if "groups" in s else ss.guess_groups(det, d, text)
        assay = ss.family(det.get("assay"))
        q = ss.clean_question(body.question) or (base or {}).get("question") or None
        pins = ss.setup_settings(sett.load(home / "settings.json"), assay) if body.pin_settings else {}
        try:
            wf = workflows.save_setup(body.name, assay=assay, question=q, sheet_template=text,
                                      sheet_columns=ss.setup_columns(det, d, groups, text), settings=pins,
                                      description=body.description,
                                      figure_page=(base or {}).get("figure_page"),
                                      based_on={"slug": base["slug"], "name": base["name"]} if base else None,
                                      data=Path(s["paths"][0]).name if s.get("paths") and len(s["paths"]) == 1
                                      else (None if s["own"] else d.name), extra_dirs=shared_workflow_dirs())
        except (wf_mod.WorkflowError, sett.SettingError) as err:
            raise HTTPException(400, str(err)) from None
        return {"workflow": wf}
