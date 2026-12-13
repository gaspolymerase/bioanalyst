"""API routes of analyses built by hand (manual.py) and of who decides (whodecides.py).

Starting
    POST /api/setup/{token}/manual             {title, sheet} -> {id}: "New analysis, I'll do it myself" on the staged files
    POST /api/manual/start                     {data_dir | paths, title, sheet} -> {id} (files already on this machine)
    POST /api/manual/from-run                  {run, upto_step} -> {id}: an analysis (an AI run) made manual from a
                                               step on, as a new version
    POST /api/runs/{jid}/take-over             an AI run in progress: stop it and continue it by hand -> {id}
The steps
    GET  /api/manual/palette?run=              every step, grouped by assay and stage, in bench words
    GET  /api/manual/{jid}                     the session: steps with who decided them, undo, open findings, outputs
    GET  /api/manual/{jid}/form?op=&step=      a step's form (registry parameters, choices filled from the data)
    POST /api/manual/{jid}/look                {op, args} -> data hints for the form (a cut's valleys, its histogram)
    POST /api/manual/{jid}/steps               {op, args, actor, mode, at, reason, from_suggestion} -> run and record it
    PUT  /api/manual/{jid}/steps/{sid}         {args | params, mode} -> change it, re-run from the files
    DELETE /api/manual/{jid}/steps/{sid}       ?cascade=1 -> take it out (with the steps that need it)
    POST /api/manual/{jid}/move                {step, by}; /reorder {order}; /undo; /redo
    POST /api/manual/{jid}/gate-changes        {changes} (the gate editor's: thresholds, polygons) -> step edits
    POST /api/manual/{jid}/acknowledge         {key, handling}
    POST /api/manual/{jid}/finish              {force} -> the report and methods, with no model
The AI
    POST /api/manual/{jid}/suggest             {text} -> the next step, with its values and a reason
    POST /api/manual/{jid}/continue            {note} -> the AI continues from here (its steps marked as the AI's)
    POST /api/manual/{jid}/take-over           stop the AI at its next step
Who decides
    GET  /api/whodecides, PUT /api/whodecides  {lab, assays} the lab's choices per kind and per assay
    POST /api/runs/{jid}/step-mode             {step, mode} who decides one step from now on
"""

import dataclasses
import json
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from fastapi import HTTPException
from pydantic import BaseModel

from . import manual
from . import whodecides as wd

SAFE_NAME = re.compile(r"[^A-Za-z0-9_.\-]")


class StartBody(BaseModel):
    data_dir: str | None = None
    paths: list[str] = []
    title: str = ""
    sheet: str = ""
    decide: dict | str | None = None


class SetupManualBody(BaseModel):
    title: str = ""
    sheet: str = ""


class FromRunBody(BaseModel):
    run: str
    upto_step: str | None = None
    title: str = ""


class StepBody(BaseModel):
    op: str
    args: dict = {}
    actor: str = "scientist"
    mode: str | None = None
    at: str | None = None
    reason: str = ""
    from_suggestion: bool = False


class EditBody(BaseModel):
    args: dict | None = None
    params: dict | None = None
    mode: str | None = None
    actor: str = "scientist"


class LookBody(BaseModel):
    op: str
    args: dict = {}


class MoveBody(BaseModel):
    step: str
    by: int


class OrderBody(BaseModel):
    order: list[str]


class GateBody(BaseModel):
    changes: list[dict]


class AckBody(BaseModel):
    key: str
    handling: str


class FinishBody(BaseModel):
    force: bool = False


class SuggestBody(BaseModel):
    text: str = ""
    op: str | None = None          # the scientist chose the step: only its values are suggested
    args: dict = {}


class ContinueBody(BaseModel):
    note: str = ""
    base_url: str | None = None
    model: str | None = None


class DecideBody(BaseModel):
    lab: dict = {}
    assays: dict = {}


class StepModeBody(BaseModel):
    step: str
    mode: str | None = None


ACTORS = ("scientist", "ai", "ai_confirmed")


def register(app, *, home, cfg, client, jobs, job_or_404, run_dir, job_cfg, new_version_target, p2, library,
             lab_settings, exp_settings, kb):
    from .web import Job
    home = Path(home)

    def guard(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except manual.ManualError as e:
            raise HTTPException(409, str(e)) from None
        except wd.DecideError as e:
            raise HTTPException(400, str(e)) from None

    def new_run(title, data_dir, parent=None, out_base=None):
        """out_base: an experiment's BenchAnalyst/runs folder (the run is linked from <home>/runs, as start_job does)."""
        jid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        out = home / "runs" / jid
        if out_base is not None:
            real = Path(out_base) / jid
            real.mkdir(parents=True)
            try:
                out.symlink_to(real, target_is_directory=True)
                out = real
            except OSError:          # no symlinks here (some network disks): keep the run in home
                real.rmdir()
        out.mkdir(parents=True, exist_ok=out_base is not None)
        job = Job(jid, Path(data_dir), out, title, persist=True)
        job.parent = parent
        job.set(status="open")
        jobs[jid] = job
        return jid, out, job

    def attach(s, jid, job=None):
        s.labels_fn = lambda: p2.labels_for_run(jid)[0]
        j = jobs.get(jid)
        if j is None and job is not None:
            j = job
            j.parent = j.parent or s.doc.get("parent")
        elif j is None:
            # an analysis opened again after the server restarted: its job.json keeps the experiment it belongs to,
            # the version it came from and when it started (a fresh record put it in the Inbox, 2026-12-12)
            try:
                rec = json.loads((s.dir / "job.json").read_text())
            except (OSError, json.JSONDecodeError):
                rec = {}
            j = Job(jid, s.data_dir, s.dir, rec.get("title") or s.doc.get("title") or jid)   # writes nothing yet
            j.parent = s.doc.get("parent") or rec.get("parent")
            j.experiment = rec.get("experiment")
            j.started = rec.get("started") or j.started
            j.base_url, j.model = rec.get("base_url"), rec.get("model")
            if j.experiment:
                try:
                    j.log = library.log(j.experiment).run_logger(jid)
                except Exception:  # noqa: BLE001 - the experiment is gone or its share is not mounted: no log
                    j.log = None
            j.persist = True
        if j is not jobs.get(jid):
            j.status = "finished" if (s.dir / "report.md").exists() else "open"
            jobs[jid] = j
        if j.data_dir is None:
            j.data_dir = s.data_dir
        s.job = j
        sync_meta(s)
        return s

    def session(jid):
        j = job_or_404(jid)
        if not manual.is_manual(j.out_dir):
            raise HTTPException(409, "this analysis was not built by hand")
        s = guard(manual.get, j.out_dir)
        return attach(s, jid)

    def sync_meta(s):
        """The run's header reads the Job's meta: keep it the manual analysis's meta.json (who decided, the model)."""
        try:
            s.job.meta = json.loads((s.dir / "meta.json").read_text())
        except (OSError, json.JSONDecodeError, AttributeError):
            pass

    def out_state(s, **extra):
        sync_meta(s)
        st = s.state()
        st.update(extra)
        return st

    def settings_for(s):
        return {**lab_settings(), **(s.doc.get("settings") or {})}

    def start_session(jid, out, job, data_dir, title, decide=None, steps=None, parent=None, labels=None):
        s = guard(manual.Session.create, out, data_dir, title=title, settings=lab_settings(),
                  decide=wd.clean_analysis(decide) if decide else {}, steps=steps, parent=parent, labels=labels)
        attach(s, jid, job)
        return s

    # ------------------------------------------------------------ starting
    @app.post("/api/setup/{token}/manual")
    def setup_manual(token: str, body: SetupManualBody):
        """"New analysis, I'll do it myself": the staged files open in the bench with no step yet."""
        staged = getattr(app.state, "setup_staged", {}) or {}
        st = staged.get(token)
        if st is None:
            raise HTTPException(404, "these files are no longer staged: choose them again")
        d = Path(st["dir"])
        if body.sheet.strip() and st.get("own"):
            (d / "experiment.md").write_text(body.sheet)
        if not any(p.suffix in (".md", ".txt", ".yaml", ".yml") for p in d.iterdir() if p.is_file()) and st.get("own"):
            det = st.get("det") or {}
            (d / "experiment.md").write_text(det.get("draft_sheet") or f"# {body.title or 'analysis'}\n")
        title = body.title.strip() or (Path(st["paths"][0]).name if st.get("paths") and len(st["paths"]) == 1
                                       else (d.name if not st.get("own") else "analysis"))
        jid, out, job = new_run(title, d)
        start_session(jid, out, job, d, title)
        staged.pop(token, None)
        return {"id": jid, "manual": True}

    @app.post("/api/manual/start")
    def manual_start(body: StartBody):
        if body.data_dir:
            data = Path(body.data_dir).expanduser()
            if not data.is_absolute() or not data.is_dir():
                raise HTTPException(400, f"not a folder: {data}")
        elif body.paths:
            paths = [Path(p).expanduser() for p in body.paths]
            for p in paths:
                if not p.is_absolute() or not p.exists():
                    raise HTTPException(400, f"not found: {p}")
            if len(paths) == 1 and paths[0].is_dir():
                data = paths[0]
            else:
                data = home / "uploads" / uuid.uuid4().hex[:12]
                data.mkdir(parents=True)
                for p in paths:
                    if p.is_dir():
                        shutil.copytree(p, data / SAFE_NAME.sub("_", p.name), dirs_exist_ok=True)
                    else:
                        shutil.copy2(p, data / SAFE_NAME.sub("_", p.name))
        else:
            raise HTTPException(400, "choose files or a folder")
        if body.sheet.strip():
            if (data / "experiment.md").exists() and data.parent != home / "uploads":
                raise HTTPException(409, "this folder has its own sheet")
            (data / "experiment.md").write_text(body.sheet)
        title = body.title.strip() or data.name
        jid, out, job = new_run(title, data)
        try:
            decide = wd.clean_analysis(body.decide)
        except wd.DecideError as e:
            raise HTTPException(400, str(e)) from None
        start_session(jid, out, job, data, title, decide=decide)
        return {"id": jid, "manual": True}

    def manual_for_experiment(eid, title=""):
        """"By hand" on the experiment page (POST /api/library/experiments/{eid}/runs with mode manual): the bench
        opens on the experiment's own files, the analysis kept in its BenchAnalyst/runs folder and its log."""
        from . import __version__
        try:
            e = library.get(eid)
        except KeyError:
            raise HTTPException(404, "no such experiment (scan the library?)") from None
        if not Path(e["path"]).is_dir():
            raise HTTPException(409, "the experiment folder is not reachable (is the share mounted?)")
        data = library.run_data_dir(eid)
        title = (title or "").strip() or e["name"]
        jid, out, job = new_run(title, data, out_base=library.ba_dir(eid) / "runs")
        job.experiment = eid
        job.log = library.log(eid).run_logger(jid)
        job.save()
        job.log("run_started", title=title, model=None, version=__version__, mode="manual")
        start_session(jid, out, job, data, title)
        return {"id": jid, "manual": True}
    app.state.manual_for_experiment = manual_for_experiment

    def bench_upto(run, step_id):
        if not step_id:
            return None
        from . import bench
        try:
            doc = bench.steps(run)
            st = bench.step_of(doc, step_id)
        except bench.BenchError as e:
            raise HTTPException(409, str(e)) from None
        return st["indices"][-1]

    @app.post("/api/manual/from-run")
    def manual_from_run(body: FromRunBody):
        """Continue an analysis by hand from one of its steps (all of them when none is named): a new version whose
        steps are the analysis's, each keeping who decided it."""
        j = job_or_404(body.run)
        src = j.out_dir
        if not (src / "trajectory.jsonl").exists():
            raise HTTPException(409, "this analysis has no recorded steps")
        upto = bench_upto(src, body.upto_step)
        meta0 = json.loads((src / "meta.json").read_text()) if (src / "meta.json").exists() else {}
        data = meta0.get("data_dir") or str(j.data_dir or "")
        title = body.title.strip() or j.title
        # a version of an experiment's analysis stays with the experiment, as the AI's new versions do (it went to
        # the Inbox, 2026-12-12)
        exp, target = new_version_target(j)
        jid, out, job = new_run(title, data, parent=body.run, out_base=target)
        if exp:
            job.experiment = exp
            try:
                job.log = library.log(exp).run_logger(jid)
            except Exception:  # noqa: BLE001 - the experiment's share is not mounted: no log entry
                job.log = None
            job.save()
        try:
            s, n = manual.from_run(src, out, upto=upto, title=title)
        except manual.ManualError as e:
            shutil.rmtree(out, ignore_errors=True)
            jobs.pop(jid, None)
            raise HTTPException(409, str(e)) from None
        attach(s, jid, job)
        return {"id": jid, "manual": True, "steps": len(s.steps), "of": n}

    @app.post("/api/runs/{jid}/take-over")
    def take_over_run(jid: str):
        """An AI run in progress: stop it at its next step (a question or review it waits at is released), then open
        what it did as a manual analysis, a new version."""
        j = jobs.get(jid)
        if j is None:
            raise HTTPException(409, "this analysis is not running here")
        if manual.is_manual(j.out_dir):
            s = session(jid)
            guard(s.take_over)
            j.set(status="finished" if (s.dir / "report.md").exists() else "open")
            return {"id": jid, "manual": True}
        j.stop_flag = True
        if j.review_request is not None:
            j.review_response = None
            j.review_event.set()
        if j.question is not None:
            j.answer = None
            j.event.set()
        t0 = time.time()
        while j.status in ("queued", "running") and time.time() - t0 < 90:
            time.sleep(0.1)
        if j.status in ("queued", "running"):
            raise HTTPException(409, "the AI did not stop in time; try again")
        return manual_from_run(FromRunBody(run=jid, title=j.title))

    # ------------------------------------------------------------ the steps
    @app.get("/api/manual/palette")
    def manual_palette(run: str | None = None, assay: str | None = None):
        a = assay
        if run:
            try:
                a = a or session(run).doc.get("assay")
            except HTTPException:
                pass
        return {"groups": manual.palette(a), "assay": a}

    @app.get("/api/manual/{jid}")
    def manual_state(jid: str, check: bool = False):
        """check: run the verifier first (Finish shows its findings to handle)."""
        s = session(jid)
        if check:
            s.verify()
        return out_state(s)

    @app.get("/api/manual/{jid}/form")
    def manual_form(jid: str, op: str, step: str | None = None):
        s = session(jid)
        with s.lock:
            args = None
            if step:
                args = s.steps[guard(s._index, step)]["args"]
            return guard(manual.form_for, s.ws, op, args, s.labels(), s.sheet())

    @app.post("/api/manual/{jid}/look")
    def manual_look(jid: str, body: LookBody):
        s = session(jid)
        with s.lock:
            return manual.look(s.ws, body.op, body.args)

    @app.post("/api/manual/{jid}/steps")
    def manual_add(jid: str, body: StepBody):
        s = session(jid)
        if body.actor not in ACTORS:
            raise HTTPException(400, f"actor is one of {', '.join(ACTORS)}")
        st = guard(s.add, body.op, body.args, actor=body.actor, mode=body.mode, at=body.at, reason=body.reason,
                   from_suggestion=body.from_suggestion)
        s.job.set(status="open")
        return out_state(s, step=st)

    @app.put("/api/manual/{jid}/steps/{sid}")
    def manual_edit(jid: str, sid: str, body: EditBody):
        s = session(jid)
        if body.args is None and body.params is None and body.mode is not None:
            st = guard(s.set_mode, sid, body.mode)
        else:
            st = guard(s.edit, sid, args=body.args, params=body.params, actor=body.actor, mode=body.mode)
        s.job.set(status="open")
        return out_state(s, step=st)

    @app.delete("/api/manual/{jid}/steps/{sid}")
    def manual_remove(jid: str, sid: str, cascade: bool = False):
        s = session(jid)
        gone = guard(s.remove, sid, cascade=cascade)
        s.job.set(status="open")
        return out_state(s, removed=gone)

    @app.post("/api/manual/{jid}/move")
    def manual_move(jid: str, body: MoveBody):
        s = session(jid)
        guard(s.move, body.step, body.by)
        s.job.set(status="open")
        return out_state(s)

    @app.post("/api/manual/{jid}/reorder")
    def manual_reorder(jid: str, body: OrderBody):
        s = session(jid)
        guard(s.reorder, body.order)
        s.job.set(status="open")
        return out_state(s)

    @app.post("/api/manual/{jid}/undo")
    def manual_undo(jid: str):
        s = session(jid)
        label = guard(s.undo)
        s.job.set(status="open")
        return out_state(s, undone=label)

    @app.post("/api/manual/{jid}/redo")
    def manual_redo(jid: str):
        s = session(jid)
        label = guard(s.redo)
        s.job.set(status="open")
        return out_state(s, redone=label)

    @app.post("/api/manual/{jid}/gate-changes")
    def manual_gate_changes(jid: str, body: GateBody):
        """The gate editor's changes as edits of the gate steps (a dragged cut or corner, a moved rectangle or ellipse,
        "this sample only" merged with the other samples' shapes), and gates drawn in the workbench as new steps
        ({"kind": "add_gate", ...}: before the first metric, test or table, with their % of parent). The analysis is
        re-run from the files, nothing else changes."""
        from . import revise
        s = session(jid)
        done = []
        for c in body.changes:
            if c.get("kind") == revise.ADD_GATE:
                a = dict(c.get("args") or {})
                if not a.get("name") or not a.get("parent"):
                    raise HTTPException(400, "a new gate needs a name and a parent")
                j = revise.gate_anchor([(st["tool"], st["args"]) for st in s.steps], a["parent"])
                at = s.steps[j]["id"] if j < len(s.steps) else None
                for tool, args in revise.added_gate_calls(c):
                    guard(s.add, tool, args, actor="scientist", at=at)
                done.append(a["name"])
                continue
            gate = c.get("gate")
            k = next((i for i, st in enumerate(s.steps) if st["tool"] in ("flow_gate", "flow_gate_2d")
                      and st["args"].get("name") == gate), None)
            if k is None:
                raise HTTPException(409, f"no gate step makes {gate!r}")
            st = s.steps[k]
            if any(c.get(key) is not None for key in revise.SHAPES):
                if st["tool"] != "flow_gate_2d":
                    raise HTTPException(409, f"{gate} is not a 2-D gate")
                guard(s.edit, st["id"], args=revise.apply_shape_change(st["args"], c))
            else:
                new = revise._apply_changes(s.ws, st["args"], [c])
                if new is st["args"]:
                    raise HTTPException(409, f"{gate} has no cut on {c.get('channel')}")
                guard(s.edit, st["id"], args=new)
            done.append(gate)
        s.job.set(status="open")
        return out_state(s, changed=done)

    @app.post("/api/manual/{jid}/acknowledge")
    def manual_ack(jid: str, body: AckBody):
        s = session(jid)
        guard(s.acknowledge, body.key, body.handling)
        return out_state(s)

    @app.post("/api/manual/{jid}/finish")
    def manual_finish(jid: str, body: FinishBody):
        """The report from the stored results and the methods (who decided each step), with no model."""
        s = session(jid)
        got = guard(s.finish, force=body.force)
        s.job.set(status="finished")
        try:
            from . import environment as env_mod
            env_mod.attach_home(s.dir, home)
        except Exception:  # noqa: BLE001
            pass
        try:
            m = json.loads((s.dir / "meta.json").read_text())
            m["kb_experiment"] = kb.ingest_run(s.dir)
            (s.dir / "meta.json").write_text(json.dumps(m, indent=1, default=str))
        except Exception:  # noqa: BLE001 - filing in the knowledge base is not part of finishing
            pass
        return out_state(s, finish=got)

    # ------------------------------------------------------------ the AI
    def ask_model(prompt):
        cl = client()
        if cl is None:
            if not getattr(cfg, "model", None) or not getattr(cfg, "base_url", None):
                raise RuntimeError("no model is configured")
            from openai import OpenAI

            from .agent import check_local
            if not getattr(cfg, "allow_remote", False):
                check_local(cfg.base_url)
            cl = OpenAI(base_url=cfg.base_url, api_key=cfg.api_key, timeout=60, max_retries=0)
        r = cl.chat.completions.create(model=cfg.model, messages=[{"role": "user", "content": prompt}],
                                       max_tokens=900, temperature=0)
        return r.choices[0].message.content or ""

    @app.post("/api/manual/{jid}/suggest")
    def manual_suggest(jid: str, body: SuggestBody):
        """The next step the AI proposes, with its values (checked against the registry and the data) and why."""
        s = session(jid)
        scripted = getattr(app.state, "bench_assistant", "model") == "rules"
        out = guard(s.suggest, None if scripted else ask_model, body.text, body.op, body.args)
        if scripted and not out.get("note"):
            out["note"] = "No model in this demo: suggested from the steps' own rules."
        return out

    def run_cfg_for(s, base_url=None, model=None):
        c = job_cfg(base_url, model)
        merged = settings_for(s)
        c = dataclasses.replace(c, settings=merged, interactive=True, checkpoints=False)
        if "agent.max_turns" in merged:
            c.max_turns = int(merged["agent.max_turns"])
        if "agent.temperature" in merged:
            c.temperature = float(merged["agent.temperature"])
        c.decide = wd.resolve(wd.load(home), merged, s.doc.get("decide") or {})
        return c

    @app.post("/api/manual/{jid}/continue")
    def manual_continue(jid: str, body: ContinueBody):
        """The AI continues from the current steps: they are given (it asks before changing one), its own steps come
        back marked as the AI's, and the scientist can take over at any step."""
        s = session(jid)
        job = s.job
        c = run_cfg_for(s, body.base_url, body.model)
        ask = job.ask if settings_for(s).get("agent.ask_questions", True) else None

        def done(sess):
            sync_meta(sess)
            job.set(status="finished" if (sess.dir / "report.md").exists() else "open",
                    error=sess.ai_error)
        job.steerable = False
        job.set(status="running", error=None)
        try:
            guard(s.continue_with_ai, client(), c, review_handler=job.review, ask_handler=ask, event_log=job.log,
                  note=body.note, on_done=done)
        except HTTPException:
            job.set(status="open")
            raise
        return out_state(s)

    @app.post("/api/manual/{jid}/take-over")
    def manual_take_over(jid: str):
        s = session(jid)
        job = s.job
        if job.review_request is not None:
            job.review_response = None
            job.review_event.set()
        if job.question is not None:
            job.answer = None
            job.event.set()
        guard(s.take_over)
        job.set(status="finished" if (s.dir / "report.md").exists() else "open")
        return out_state(s)

    # ------------------------------------------------------------ who decides
    @app.get("/api/whodecides")
    def whodecides_get():
        return wd.table(wd.load(home), lab_settings())

    @app.put("/api/whodecides")
    def whodecides_put(body: DecideBody):
        guard(wd.save, home, {"lab": body.lab, "assays": body.assays})
        return wd.table(wd.load(home), lab_settings())

    @app.post("/api/runs/{jid}/step-mode")
    def step_mode(jid: str, body: StepModeBody):
        """Who decides one step from now on: in a manual analysis the step's own mode; in any other the analysis's
        decide.json (an AI that continues or revises it follows it)."""
        j = job_or_404(jid)
        from . import bench
        try:
            doc = bench.steps(j.out_dir)
            st = bench.step_of(doc, body.step)
        except bench.BenchError as e:
            raise HTTPException(409, str(e)) from None
        if manual.is_manual(j.out_dir) and st.get("manual_id"):
            s = session(jid)
            for mid in st.get("manual_ids") or [st["manual_id"]]:
                guard(s.set_mode, mid, body.mode)
        else:
            guard(wd.set_step_mode, j.out_dir, st["op"], st["args"], body.mode)
        bench.forget(j.out_dir)
        return {"step": body.step, "mode": body.mode or None,
                "label": wd.MODE_LABEL.get(body.mode or "", "the analysis's choice")}

    return {"session": session}
