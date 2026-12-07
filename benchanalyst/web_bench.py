"""API routes of the analysis bench (the Analysis stage: Steps | Result | Adjust).

    GET  /api/runs/{jid}/bench                    the steps in bench words (bench.steps)
    POST /api/runs/{jid}/bench/preview            {step, params | changes} -> a dry run (nothing saved), or
                                                  {pending, progress} for a long one
    GET  /api/runs/{jid}/bench/preview/{pid}      its progress, then its result
    POST /api/runs/{jid}/bench/apply              {step, params | changes, allow_env_change} -> a new version (regate)
    POST /api/runs/{jid}/bench/suggest            {text, step} -> checked suggestions, the first one previewed; steps to
                                                  add (planned from the data) and figures to show when no parameter
                                                  answers the words
    POST /api/runs/{jid}/bench/add-steps          {steps, allow_env_change} -> a new version with the steps added
                                                  (regate add_calls, no model)
    GET  /api/runs/{jid}/bench/files/{path}       a figure a dry run drew (scratch folder, outside the run)

Registered from web.create_app with register(app, ...). Only apply writes anything, and it writes a new version the
way "Adjust" does (start_job in mode "regate", after the environment check).
"""

import json
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import bench
from . import bench_suggest


class PreviewBody(BaseModel):
    step: str
    params: dict | None = None
    changes: list[dict] | None = None
    wait_s: float = 2.0


class ApplyBody(BaseModel):
    step: str
    params: dict | None = None
    changes: list[dict] | None = None
    allow_env_change: bool = False
    title: str | None = None


class SuggestBody(BaseModel):
    text: str
    step: str | None = None
    preview: bool = True


class AddStepsBody(BaseModel):
    steps: list[dict]                 # [{"tool", "args", "why"?}] as a suggestion gives them
    allow_env_change: bool = False
    title: str | None = None


def register(app, *, cfg, client, job_or_404, start_job, new_version_target, final_figures=None):
    """client() -> an OpenAI-compatible client or None; start_job / new_version_target as for "Adjust" (web.py)."""

    def finished_out(jid):
        j = job_or_404(jid)
        if not (j.out_dir / "trajectory.jsonl").exists() or not (j.out_dir / "meta.json").exists():
            raise HTTPException(409, "this analysis has not finished, so it has no recorded steps to adjust")
        return j

    def guard(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except bench.BenchError as e:
            raise HTTPException(409, str(e)) from None
        except (FileNotFoundError, KeyError, ValueError) as e:
            raise HTTPException(409, f"{type(e).__name__}: {e}") from None

    @app.get("/api/runs/{jid}/bench")
    def bench_steps(jid: str):
        """The analysis's steps: plain names, what each did, parameters with ranges, figures, key numbers."""
        j = finished_out(jid)
        doc = guard(bench.steps, j.out_dir)
        # steps whose result is a final-figure panel (scRNA, survival, omics): the panels are drawn when missing or
        # drawn by an older version (final_figures redraws only then), so the steps can show them
        if final_figures is not None and any(bench.sm.meta_for(s["op"]).panels for s in doc["steps"]
                                             if s["op"] != "output"):
            pj = j.out_dir / "final_figures" / "panels.json"
            before = pj.stat().st_mtime_ns if pj.exists() else None
            try:
                final_figures(jid)
            except Exception:  # noqa: BLE001 - the steps show their numbers without the panels
                pass
            if (pj.stat().st_mtime_ns if pj.exists() else None) != before:
                bench.forget(j.out_dir)
                doc = guard(bench.steps, j.out_dir)
        doc["run"] = jid
        doc["model"] = getattr(cfg, "model", None)
        doc["assistant"] = getattr(app.state, "bench_assistant", "model")
        return doc

    @app.post("/api/runs/{jid}/bench/preview")
    def bench_preview(jid: str, body: PreviewBody):
        """A dry run with the step's parameters changed: the step's figures and key numbers before and after, the
        report's numbers and the tests. Nothing is written to the run."""
        j = finished_out(jid)
        return guard(bench.start_preview, j.out_dir, body.step, params=body.params, changes=body.changes,
                     wait_s=max(0.0, min(body.wait_s, 20.0)))

    @app.get("/api/runs/{jid}/bench/preview/{pid}")
    def bench_preview_poll(jid: str, pid: str):
        finished_out(jid)
        return guard(bench.poll_preview, pid)

    @app.post("/api/runs/{jid}/bench/apply")
    def bench_apply(jid: str, body: ApplyBody):
        """A new version with the step's parameters changed, made from the recorded steps without the model (as
        "Adjust" makes one): the environment is checked first; nothing else is changed."""
        j = finished_out(jid)
        doc = guard(bench.steps, j.out_dir)
        st = guard(bench.step_of, doc, body.step)
        changes = body.changes or guard(bench.changes_for, j.out_dir, body.step, body.params or {}, doc)
        meta0 = json.loads((j.out_dir / "meta.json").read_text())
        exp, target = new_version_target(j)
        job = start_job(Path(meta0["data_dir"]), body.title or f"{j.title}", out_dir=target, experiment=exp,
                        settings=meta0.get("settings") or {}, parent=jid, mode="regate",
                        regate=(j.out_dir, changes), allow_env_change=body.allow_env_change)
        return {"id": job.id, "changes": changes, "step": st["id"], "name": st["name"]}

    def ask_model(prompt):
        cl = client()
        local = cl is None and getattr(cfg, "provider", "local") == "local"
        if cl is None:
            if not getattr(cfg, "model", None) or not getattr(cfg, "base_url", None):
                raise RuntimeError("no model is configured")
            from openai import OpenAI

            from .agent import check_local
            if not getattr(cfg, "allow_remote", False):
                check_local(cfg.base_url)
            cl = OpenAI(base_url=cfg.base_url, api_key=cfg.api_key, timeout=60, max_retries=0)
        kw = {}
        if local:
            from .agent import NO_THINK            # a local reasoning model (Qwen): the JSON, not a long think
            kw["extra_body"] = NO_THINK
        r = cl.chat.completions.create(model=cfg.model, messages=[{"role": "user", "content": prompt}],
                                       max_tokens=1800, temperature=0, **kw)
        msg = r.choices[0].message
        content = msg.content or ""
        if not content.strip():                   # the answer left in the reasoning (thinking that ran out of room)
            content = getattr(msg, "reasoning_content", None) or getattr(msg, "reasoning", None) or ""
        return content

    @app.post("/api/runs/{jid}/bench/suggest")
    def bench_suggestion(jid: str, body: SuggestBody):
        """The scientist's words -> which step and parameters to change and why (checked against the steps' ranges),
        with the first suggestion already dry-run."""
        j = finished_out(jid)
        text = (body.text or "").strip()[:2000]
        if not text:
            raise HTTPException(400, "say what looks wrong, or what you want")
        scripted = getattr(app.state, "bench_assistant", "model") == "rules"
        out = guard(bench_suggest.suggest, j.out_dir, text, body.step, None if scripted else ask_model)
        if scripted:
            out["note"] = "No model in this demo: suggested from the steps' own rules."
        if body.preview and out["suggestions"]:
            s = out["suggestions"][0]
            try:
                out["preview"] = bench.start_preview(j.out_dir, s["step"], params=s["changes"], wait_s=6.0)
            except bench.BenchError as e:
                out["preview_error"] = str(e)
        return out

    @app.post("/api/runs/{jid}/bench/add-steps")
    def bench_add_steps(jid: str, body: AddStepsBody):
        """A new version with steps added after the recorded ones (a suggestion's steps), made without the model: the
        steps are checked again against the registry and the data (added_steps.validate), the recorded steps run
        again, then these, and the report gains a section with their results, cited."""
        from . import added_steps
        j = finished_out(jid)
        doc = guard(bench.steps, j.out_dir)
        calls, dropped = added_steps.validate(body.steps, j.out_dir, doc)
        if not calls:
            raise HTTPException(409, "none of these steps can be added: " + "; ".join(d["reason"] for d in dropped[:4])
                                if dropped else "give the steps to add")
        changes = [{"kind": "add_calls", "key": f"add_calls:{len(calls)}",
                    "calls": [{"tool": c["tool"], "args": c["args"], "title": c["title"]} for c in calls]}]
        meta0 = json.loads((j.out_dir / "meta.json").read_text())
        exp, target = new_version_target(j)
        job = start_job(Path(meta0["data_dir"]), body.title or f"{j.title}", out_dir=target, experiment=exp,
                        settings=meta0.get("settings") or {}, parent=jid, mode="regate",
                        regate=(j.out_dir, changes), allow_env_change=body.allow_env_change)
        return {"id": job.id, "changes": changes, "added": calls, "dropped": dropped}

    @app.get("/api/runs/{jid}/bench/files/{path:path}")
    def bench_file(jid: str, path: str):
        job_or_404(jid)
        p = bench.scratch_file(path)
        if p is None:
            raise HTTPException(404)
        return FileResponse(p)
