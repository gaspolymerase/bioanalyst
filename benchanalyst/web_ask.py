"""The composer's questions answered by the model with what the stage shows, and the live view of a running analysis
(ask.py has the routing, prompts and checks; livefeed.py the feed). Registered from web.create_app.

    POST /api/ask/stream          {text, stage, run | setup, context, attachments, force, note} -> server-sent events:
                                  route, status, reasoning (deltas), writing, done | error
    POST /api/ask                 the same, as one JSON reply (the whole reasoning in it)
    POST /api/ask/reset           {run | setup, stage}: forget the conversation on that stage
    GET  /api/runs/{jid}/live     server-sent events: a snapshot of what the running analysis is doing (its turns,
                                  the reasoning so far, the current step, the scientist's messages, the agent's
                                  replies), then each new event, then end. ?once=1 sends the snapshot only.
    POST /api/runs/{jid}/stop     stop a running analysis before its next step

It works before any analysis exists (a start sheet's staged files: setup) and while one runs: the context is read
from the run's folder and the server's memory, never from the lab knowledge base, which only holds finished runs.
"""

import asyncio
import collections
import json
import re
import threading
import time
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from . import ask as ask_mod
from . import streaming
from .artifacts import Artifact

ROUTE_TIMEOUT_S = 25
ANSWER_TIMEOUT_S = 300
MEMORY_TURNS = 6


class AskBody(BaseModel):
    text: str
    stage: str = ""
    run: str | None = None
    setup: str | None = None          # a start sheet's token: files chosen, no analysis yet
    experiment: str | None = None     # a library experiment (a folder), with or without analyses
    context: dict = {}              # what is selected: step, op, label, selection, file
    attachments: list = []            # [{name, kind, size, excerpt}]
    force: str | None = None          # "question": answer it without routing (a change the stage could not read)
    note: str | None = None           # why it was forced, for the model


class ResetBody(BaseModel):
    run: str | None = None
    setup: str | None = None
    experiment: str | None = None
    stage: str = ""


def scope_key(body):
    if body.setup:
        return f"setup:{body.setup}"
    if body.experiment:
        return f"exp:{body.experiment}"
    return body.run


class _NoStore:
    """No stored values (no analysis yet)."""
    items: dict = {}

    def get(self, aid):
        return None

    def numbers(self):
        return []


class ReadStore:
    """A run's stored values read from artifacts.json without writing anything (the agent may be writing it)."""

    def __init__(self, out):
        self.items = {}
        p = Path(out) / "artifacts.json"
        for _ in range(3):
            try:
                rows = json.loads(p.read_text()) if p.exists() else []
                break
            except (OSError, json.JSONDecodeError):
                time.sleep(0.05)
        else:
            rows = []
        for d in rows:
            try:
                if d.get("kind") == "number" and d.get("value") is None:
                    d["value"] = float("nan")
                self.items[d["id"]] = Artifact(**d)
            except (TypeError, KeyError):
                continue

    def get(self, aid):
        return self.items.get(aid)

    def numbers(self):
        return [a for a in self.items.values() if a.kind == "number"]


def sse(kind, data):
    return f"event: {kind}\ndata: {json.dumps(data, default=str)}\n\n"


def _read_json(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, json.JSONDecodeError):
        return default


def trajectory_events(out, limit=600):
    tp = Path(out) / "trajectory.jsonl"
    if not tp.exists():
        return []
    evs = []
    for line in tp.read_text(errors="replace").splitlines()[-limit:]:
        try:
            evs.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return evs


def register(app, *, cfg, client, jobs, job_or_404, library, pindex):
    from .web import cited_html, md_to_html, raw_report
    memory: dict[tuple, collections.deque] = {}
    mem_lock = threading.Lock()

    # ------------------------------------------------------------------ the model
    def model_client(timeout):
        cl = client()
        if cl is not None:
            return cl
        if not getattr(cfg, "model", None) or not getattr(cfg, "base_url", None):
            raise RuntimeError("no model is configured")
        from openai import OpenAI

        from .agent import check_local
        if not getattr(cfg, "allow_remote", False):
            check_local(cfg.base_url)
        return OpenAI(base_url=cfg.base_url, api_key=cfg.api_key, timeout=timeout, max_retries=0)

    def model_route(text, stage, flags):
        from .agent import NO_THINK
        cl = model_client(ROUTE_TIMEOUT_S)
        extra = {"extra_body": NO_THINK} if getattr(cfg, "provider", "local") == "local" else {}
        r = cl.chat.completions.create(model=cfg.model, messages=ask_mod.route_messages(text, stage, flags),
                                       temperature=0, max_tokens=300, **extra)
        return r.choices[0].message.content or ""

    # ------------------------------------------------------------------ what the stage shows
    def run_flags(jid, stage):
        j = job_or_404(jid)
        out = j.out_dir
        review = (j.review_request or {}).get("kind") if j.review_request else None
        live = j.status in ("running", "queued")
        f = {"run": True, "live": live, "checkpoint": review,
             "asking": ({"question": j.question.get("question"), "options": j.question.get("options") or []}
                        if j.question and live else None),
             "steerable": bool(jid in jobs and j.steerable and j.status == "running" and not j.review_request
                               and not j.question),
             "finished": (out / "report.md").exists() and not live,
             "bench": (not live) and (out / "trajectory.jsonl").exists() and (out / "meta.json").exists()}
        if stage in ("label", "labeling"):
            sheet_of = getattr(app.state, "sheet_of", None)
            try:
                f["labels"] = sheet_of(jid)["mode"] if sheet_of else None
            except Exception:  # noqa: BLE001 - no labels to read: none offered
                f["labels"] = None
        return f

    def files_text(data):
        if data is None or not Path(data).is_dir():
            return ""
        from .stages import raw_files
        try:
            files = raw_files(Path(data), exclude=library.nested(Path(data)), limit=120)
        except Exception:  # noqa: BLE001 - an unreadable folder: no file list
            return ""
        lines = []
        for f in files:
            bits = [f.get("kind") or "", f.get("assay") or ""]
            for k in ("events", "cells", "shape", "format"):
                if f.get(k) not in (None, "", []):
                    bits.append(f"{k} {f[k]}")
            if f.get("channels"):
                ch = f["channels"]
                bits.append("channels " + (", ".join(map(str, ch[:12])) if isinstance(ch, list) else str(ch)))
            if f.get("issue"):
                bits.append(f"issue: {f['issue']}")
            lines.append(f"- {f['name']}: " + ", ".join(b for b in bits if b) + (f" ({f['why']})" if f.get("why") else ""))
        return "\n".join(lines)

    def file_info_text(jid, rel):
        info_of = getattr(app.state, "rawdata_info", None)
        if not info_of or not rel:
            return ""
        try:
            info = info_of(jid, rel)
        except Exception:  # noqa: BLE001 - not a data file of this run: nothing more
            return ""
        info = {k: v for k, v in (info or {}).items() if k not in ("grid", "html")}
        for k, v in list(info.items()):           # compact: the first rows, the first items of long lists
            if isinstance(v, list):
                info[k] = v[:8] if k == "rows" else v[:16]
            elif isinstance(v, str) and len(v) > 600:
                info[k] = v[:600] + "…"
        return json.dumps(info, default=str)

    def labels_text(jid):
        sheet_of = getattr(app.state, "sheet_of", None)
        if not sheet_of:
            return ""
        try:
            d = sheet_of(jid)
        except Exception:  # noqa: BLE001 - no labels yet
            return ""
        sh = d["sheet"]
        cols = sh["fields"] + [f for f in d.get("role_fields", []) if any(sh["rows"][s].get(f) not in ("", "none", None,
                                                                                             "biological")
                                                                         for s in sh["samples"])]
        rows = [f"- {s}: " + ", ".join(f"{c}={sh['rows'][s].get(c, '') or 'not set'}" for c in cols)
                for s in sh["samples"]]
        mode = {"checkpoint": "proposed by the agent, waiting for the scientist to confirm them",
                "edit": "saved; editable", "live": "the agent is working; read-only until it finishes",
                "old": "an older version, read-only", "none": "not saved yet"}.get(d.get("mode"), d.get("mode"))
        groups = d.get("groups") or {}
        return (f"Labels: {mode}. Columns: {', '.join(cols) or 'none yet'}"
                + (f"; groups compared by {sh['group_field']}" if sh.get("group_field") else "") + ".\n"
                + ("Group sizes (controls and technical replicates left out): "
                   + ", ".join(f"{k} {v}" for k, v in groups.items()) + ".\n" if groups else "")
                + f"Statistics chosen from the labels: {d.get('statistics', {}).get('sentence', '')}\n"
                + "\n".join(rows))

    def steps_text(out, live):
        evs = trajectory_events(out)
        pending, steps, msgs = {}, [], []
        for e in evs:
            ev = e.get("event")
            if ev == "assistant":
                pending[e["turn"]] = [(c["function"]["name"], c["function"]["arguments"])
                                      for c in (e.get("tool_calls") or [])]
                if (e.get("content") or "").strip():
                    msgs.append(f"- agent (turn {e['turn']}): {ask_mod.clip(e['content'], 400)}")
            elif ev == "steer":
                msgs.append(f"- scientist (turn {e['turn']}): {ask_mod.clip(e.get('text'), 400)}")
            elif ev == "tool":
                from .livefeed import step_label
                pend = pending.get(e["turn"]) or []
                i = next((k for k, (nm, _) in enumerate(pend) if nm == e["name"]), None)
                args = pend.pop(i)[1] if i is not None else "{}"
                try:
                    a = json.loads(args or "{}")
                except json.JSONDecodeError:
                    a = {}
                label = step_label(e["name"], a)
                res = re.sub(r"\s+", " ", str(e.get("result") or ""))
                steps.append(f"- turn {e['turn']}: {label} ({e['name']}){' [error]' if e.get('is_error') else ''}: "
                             f"{ask_mod.clip(res, 220 if live else 160)}")
        return "\n".join(steps[-40:]), "\n".join(msgs[-10:])

    def findings_text(out):
        fs = _read_json(Path(out) / "findings.json", []) or []
        lines = [f"- {f.get('severity')}: {f.get('message')}" + (f" (handled: {f['acknowledged']})"
                                                                 if f.get("acknowledged") else "")
                 for f in fs if f.get("severity") in ("block", "warn", "info")]
        return "\n".join(lines[:30])

    def bench_step_text(out, step_id):
        from . import bench
        try:
            doc = bench.steps(out)
        except Exception:  # noqa: BLE001 - no recorded steps to read
            return ""
        st = next((s for s in doc["steps"] if s["id"] == step_id), None)
        if st is None:
            return ""
        lines = [f"{st['name']}: {st.get('summary') or ''}"]
        for p in st.get("params") or []:
            v = p.get("value") if p.get("values") is None else p.get("values")
            rng = f", range {p['min']} to {p['max']}" if p.get("min") is not None and p.get("max") is not None else ""
            lines.append(f"- parameter {p['name']}: {v if v is not None else 'default ' + str(p.get('default'))}"
                         f"{(' ' + p['unit']) if p.get('unit') else ''}{rng}"
                         + (f"; {p['does']}" if p.get("does") else ""))
        for k in st.get("key_numbers") or []:
            if k.get("before") is not None:
                lines.append(f"- key number {k['label']}: {ask_mod.fmt_value(k['before'], k.get('unit', ''))}")
            elif k.get("rows"):
                vals = ", ".join(f"{r.get('entity')} {ask_mod.fmt_value(r.get('before'), k.get('unit', ''))}"
                                 for r in k["rows"][:12] if r.get("before") is not None)
                if vals:
                    lines.append(f"- key number {k['label']}: {vals}")
        for f in st.get("findings") or []:
            lines.append(f"- finding: {f.get('message')}")
        return "\n".join(lines)

    def attachments_text(atts):
        out = []
        for a in atts or []:
            if not isinstance(a, dict):
                continue
            out.append(f"- {a.get('name')} ({a.get('kind') or 'file'})"
                       + (f": {ask_mod.clip(a.get('excerpt'), 1500)}" if a.get("excerpt") else ""))
        return "\n".join(out)

    def where_text(stage, sel):
        bits = [f"Stage: {ask_mod.STAGES.get(stage, stage or 'analysis')}"]
        if sel.get("label"):
            bits.append(f"selected: {sel['label']}")
        if sel.get("file"):
            bits.append(f"file: {sel['file']}")
        if sel.get("selection"):
            s = sel["selection"]
            bits.append("selected samples: " + (", ".join(map(str, s[:20])) if isinstance(s, list) else str(s)))
        return "; ".join(bits)

    def run_context(jid, stage, body, flags):
        from .projects import run_assay
        j = job_or_404(jid)
        out = j.out_dir
        sel = body.context or {}
        meta = _read_json(out / "meta.json", {}) or {}
        rec = _read_json(out / "job.json", {}) or {}
        data = meta.get("data_dir") or rec.get("data_dir") or (str(j.data_dir) if j.data_dir else None)
        sheet = (out / "sheet.md").read_text(errors="replace") if (out / "sheet.md").exists() else ""
        if not sheet and data and Path(data).is_dir():
            for p in sorted(Path(data).iterdir()):
                if p.suffix in (".md", ".txt", ".yaml", ".yml") and p.is_file():
                    sheet = p.read_text(errors="replace")
                    break
        try:
            assay = run_assay(out)
        except Exception:  # noqa: BLE001
            assay = None
        store = ReadStore(out)
        raw = raw_report(out) if (out / "report.md").exists() else None
        cited = [m.group(1).strip() for m in ask_mod.report_mod.CITE_RE.finditer(raw or "")]
        steps, msgs = steps_text(out, flags.get("live"))
        status = [f"Status: {j.status}" + (f" ({j.error})" if j.error else "")]
        if flags.get("checkpoint"):
            status.append(f"Waiting for the scientist at the {flags['checkpoint'].replace('_', ' ')} checkpoint.")
        if j.question:
            status.append(f"The agent asked: {j.question.get('question')}")
        if jid in jobs and getattr(jobs[jid], "live", None) is not None:
            cur = jobs[jid].live.snapshot().get("current")
            if cur:
                status.append(f"Now: {'thinking' if cur.get('phase') == 'thinking' else cur.get('step') or cur.get('phase')}"
                              f" (turn {cur.get('turn')}).")
        if jid in jobs and jobs[jid].inbox:
            status.append("Messages not yet read by the agent: " + "; ".join(jobs[jid].inbox))
        methods = (out / "METHODS.md").read_text(errors="replace") if (out / "METHODS.md").exists() else ""
        secs = [ask_mod.section("Where", where_text(stage, sel), 600),
                ask_mod.section("Analysis", "\n".join(status) + (f"\nDetected assay: {assay}" if assay else ""), 1500),
                ask_mod.section("Experiment sheet", sheet, 6000)]
        if stage in ("label", "labeling", "raw") or not raw:
            secs.append(ask_mod.section("Labels", labels_text(jid), 5000))
        if stage == "raw" and sel.get("file"):
            secs.append(ask_mod.section(f"Selected file {sel['file']}", file_info_text(jid, sel["file"]), 2500))
        if stage == "analysis" and sel.get("step") and flags.get("bench"):
            secs.append(ask_mod.section("Selected step", bench_step_text(out, sel["step"]), 3500))
        secs += [ask_mod.section("Stored values", ask_mod.values_text(store, body.text, cited), 9000),
                 ask_mod.section("Findings (data-quality checks)", findings_text(out), 2500),
                 ask_mod.section("Report (as written, with citations)", raw or "", 5000),
                 ask_mod.section("Steps so far" if flags.get("live") else "Steps", steps, 5000),
                 ask_mod.section("Messages during the analysis", msgs, 2000),
                 ask_mod.section("Methods", methods, 2000),
                 ask_mod.section("Files", files_text(data), 3500)]
        if stage not in ("label", "labeling", "raw") and raw:
            secs.append(ask_mod.section("Labels", labels_text(jid), 3000))
        secs.append(ask_mod.section("Attached files", attachments_text(body.attachments), 3000))
        return ask_mod.context_text(secs), store

    def setup_context(tok, body):
        det_of = getattr(app.state, "setup_detection", None)
        staged = getattr(app.state, "setup_staged", {}) or {}
        if det_of is None or tok not in staged:
            raise HTTPException(404, "these files are no longer staged: choose them again")
        info = det_of(tok)
        s = staged[tok]
        groups = info.get("groups") or {}
        g = "; ".join(f"{x.get('name')}: {', '.join(map(str, x.get('samples') or []))}" for x in groups.get("groups", []))
        det = (f"Detected assay: {info.get('label') or info.get('assay') or 'not recognised'}"
               + (f" (confidence {info['confidence']})" if info.get("confidence") else "")
               + (f"\nEvidence: {'; '.join(map(str, info.get('evidence') or []))}" if info.get("evidence") else "")
               + (f"\nGroups guessed from the files: {g}" if g else "")
               + (f"\nIssues: {'; '.join(map(str, info.get('issues') or []))}" if info.get("issues") else "")
               + (f"\nQuestions the app suggests: {'; '.join(info.get('suggestions') or [])}"
                  if info.get("suggestions") else ""))
        secs = [ask_mod.section("Where", "The start sheet: files chosen, no analysis started yet.", 300),
                ask_mod.section("What was detected", det, 3000),
                ask_mod.section("Experiment sheet", s.get("sheet_text") or "", 6000),
                ask_mod.section("Files", files_text(s.get("dir")), 6000),
                ask_mod.section("Attached files", attachments_text(body.attachments), 3000)]
        return ask_mod.context_text(secs), _NoStore()

    def experiment_context(eid, body):
        exp_of = getattr(app.state, "experiment_of", None)
        if exp_of is None:
            raise HTTPException(404, "no such experiment")
        x = exp_of(eid)
        e = x["experiment"]
        d = e.get("detected") or {}
        det = (f"Folder: {e.get('name')} ({e.get('relpath') or e.get('path')})\n"
               f"Assay: {e.get('assay_override') or d.get('assay') or 'not identified'}"
               + (" (confirmed by the scientist)" if e.get("assay_override") else
                  f" ({d.get('confidence') or 'unknown'} confidence)" if d.get("assay") else "")
               + (f"\nEvidence: {'; '.join(map(str, d.get('evidence') or []))}" if d.get("evidence") else "")
               + (f"\nIssues: {'; '.join(map(str, d.get('issues') or []))}" if d.get("issues") else "")
               + ("" if x.get("online") else "\nThe folder is not reachable now (the share is not mounted)."))
        runs = "\n".join(f"- {r.get('title')}: {r.get('status')}" for r in (x.get("runs") or [])[:20])
        notes = "\n".join(f"- {ev.get('text')}" for ev in (x.get("log") or []) if ev.get("kind") == "note")
        secs = [ask_mod.section("Where", "The experiment page (overview of one experiment folder).", 300),
                ask_mod.section("The experiment", det, 3000),
                ask_mod.section("Experiment sheet", x.get("sheet") or "(no sheet yet)", 6000),
                ask_mod.section("Files", files_text(e.get("path")) if x.get("online") else "", 6000),
                ask_mod.section("Analyses of this experiment", runs or "(none yet)", 2000),
                ask_mod.section("Notes", notes, 2000),
                ask_mod.section("Attached files", attachments_text(body.attachments), 3000)]
        return ask_mod.context_text(secs), _NoStore()

    def change_reader(jid, stage, flags):
        if not jid:
            return None
        if stage in ("label", "labeling") and getattr(app.state, "sheet_of", None):
            from . import labeling as lab
            try:
                sheet = app.state.sheet_of(jid)["sheet"]
            except Exception:  # noqa: BLE001
                return None
            return lambda s: bool(lab.propose_rules(sheet, s)["changes"])
        if stage == "analysis" and flags.get("bench"):
            from . import bench, bench_suggest
            try:
                doc = bench.steps(job_or_404(jid).out_dir)
            except Exception:  # noqa: BLE001
                return None
            return lambda s: bool(bench_suggest.rules(doc, s)) and not ask_mod.is_question(s)
        return None

    # ------------------------------------------------------------------ the pipeline
    def pipeline(body, stopped=lambda: False):
        text = (body.text or "").strip()[:4000]
        if not text:
            raise HTTPException(400, "write a message")
        stage = "label" if body.stage == "labeling" else (body.stage or "")
        if body.setup:
            if body.setup not in (getattr(app.state, "setup_staged", {}) or {}):
                raise HTTPException(404, "these files are no longer staged: choose them again")
            key, flags = f"setup:{body.setup}", {"setup": True}
            stage = stage or "start"
        elif body.experiment:
            if getattr(app.state, "experiment_of", None) is None:
                raise HTTPException(404, "no such experiment")
            app.state.experiment_of(body.experiment)           # 404 when there is none
            key, flags = f"exp:{body.experiment}", {"experiment": True}
            stage = "overview"
        elif body.run:
            key, flags = body.run, run_flags(body.run, stage)
        else:
            raise HTTPException(400, "say which analysis (run) or which staged files (setup)")
        t0 = time.monotonic()
        yield {"type": "status", "text": "Reading your message"}
        route, route_err = None, None
        if body.force == "question":
            route = {"kind": "question", "question": text, "change": "", "command": None, "via": "forced"}
        else:
            try:
                route = ask_mod.parse_route(model_route(text, stage, flags), text)
            except Exception as e:  # noqa: BLE001 - no model answering: the rules route it
                route_err = e
            if route is None:
                route = ask_mod.route_rules(text, stage, flags, change_reader(body.run, stage, flags))
        if route["kind"] == "answer" and not flags.get("asking"):     # nothing is asked: it is a question
            route = {"kind": "question", "question": text, "change": "", "command": None, "via": route["via"]}
        yield {"type": "route", **route}
        if route["kind"] in ("change", "command", "answer"):
            yield {"type": "done", "route": route, "answer_html": None, "suggestion": None,
                   "secs": round(time.monotonic() - t0, 1)}
            return
        question = route["question"] or text
        if route_err is not None:
            words = ask_mod.friendly_error(route_err)
            if words.startswith(("The model could not be reached", "The model took too long", "No model is set up",
                                 "The model server refused")) or "RemoteEndpointRefused" in {
                    c.__name__ for c in type(route_err).__mro__}:
                yield {"type": "error", "message": words, "detail": type(route_err).__name__, "route": route}
                return
        yield {"type": "status", "text": "Reading what this stage shows"}
        if body.setup:
            context, store = setup_context(body.setup, body)
        elif body.experiment:
            context, store = experiment_context(body.experiment, body)
        else:
            context, store = run_context(body.run, stage, body, flags)
        allowed = set(ask_mod.suggest_kinds(stage, flags))
        with mem_lock:
            hist = list(memory.get((key, stage), ()))
        msgs = ask_mod.answer_messages(question, context, stage, flags, hist, note=body.note)
        allowed_text = "\n".join([context, text, *(h["q"] + "\n" + h["a"] for h in hist)])
        reasoning_t0 = None
        thought = 0.0
        raw = ""
        try:
            cl = model_client(ANSWER_TIMEOUT_S)
            for attempt in range(2):
                parts, writing = [], False
                t1 = time.monotonic()
                for kind, val in streaming.events(cl, model=cfg.model, messages=msgs, temperature=0,
                                                  max_tokens=8000):
                    if stopped():
                        return
                    if kind == "reasoning":
                        reasoning_t0 = reasoning_t0 or time.monotonic()
                        yield {"type": "reasoning", "delta": val, "attempt": attempt}
                    elif kind == "content":
                        parts.append(val)
                        if not writing:
                            writing = True
                            if reasoning_t0:
                                thought += time.monotonic() - t1
                            yield {"type": "writing"}
                if not writing and reasoning_t0:
                    thought += time.monotonic() - t1
                raw = ask_mod.strip_think("".join(parts))
                body_raw, sug = ask_mod.split_suggestion(raw, allowed)
                chk = ask_mod.check_numbers(body_raw, store, allowed_text)
                if not (chk["missing"] or chk["unsupported"]) or attempt == 1:
                    break
                yield {"type": "status", "text": "Checking every number against the stored values"}
                msgs = msgs + [{"role": "assistant", "content": raw},
                               {"role": "user", "content": ask_mod.retry_note(chk)}]
        except Exception as e:  # noqa: BLE001 - said in plain words
            yield {"type": "error", "message": ask_mod.friendly_error(e), "detail": type(e).__name__, "route": route}
            return
        removed = 0
        if chk["missing"] or chk["unsupported"]:
            body_raw, removed = ask_mod.scrub(body_raw, chk)
        if not body_raw.strip():
            body_raw = "The model gave no answer to that. Try asking it another way."
        rendered, _ = ask_mod.report_mod.render(body_raw, store)
        html_ = cited_html(body_raw, rendered, store) or md_to_html(rendered)
        if removed:
            html_ = html_.replace(ask_mod.UNVERIFIED, '<span class="ask-unv" title="The model wrote a number here '
                                  'that is not a stored value and is not in what it was given, so it was left out">'
                                  'not verified</span>')
            rendered = rendered.replace(ask_mod.UNVERIFIED, "[not verified]")
        with mem_lock:
            memory.setdefault((key, stage), collections.deque(maxlen=MEMORY_TURNS)).append(
                {"q": question, "a": body_raw.replace(ask_mod.UNVERIFIED, "[left out]")})
        yield {"type": "done", "route": route, "answer_html": html_, "answer_text": rendered, "suggestion": sug,
               "removed": removed, "citations": sorted(set(chk["cited"]) - set(chk["missing"])),
               "thought_s": round(thought, 1), "secs": round(time.monotonic() - t0, 1), "model": cfg.model,
               "run": body.run}

    @app.post("/api/ask/stream")
    def ask_stream(body: AskBody):
        gen = pipeline(body)
        first = next(gen)          # a bad request fails here, as a status code rather than inside the stream

        def events():
            yield sse(first["type"], first)
            try:
                for ev in gen:
                    yield sse(ev["type"], ev)
            except HTTPException as e:
                yield sse("error", {"type": "error", "message": str(e.detail)})
            except Exception as e:  # noqa: BLE001 - never a broken stream without a word
                yield sse("error", {"type": "error", "message": ask_mod.friendly_error(e),
                                    "detail": type(e).__name__})
        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.post("/api/ask")
    def ask_once(body: AskBody):
        reasoning, last, route, statuses = [], None, None, []
        for ev in pipeline(body):
            if ev["type"] == "reasoning":
                reasoning.append(ev["delta"])
            elif ev["type"] == "route":
                route = {k: v for k, v in ev.items() if k != "type"}
            elif ev["type"] == "status":
                statuses.append(ev["text"])
            elif ev["type"] in ("done", "error"):
                last = ev
        return {**(last or {}), "route": (last or {}).get("route") or route, "reasoning": "".join(reasoning),
                "statuses": statuses}

    @app.post("/api/ask/reset")
    def ask_reset(body: ResetBody):
        key = scope_key(body)
        stage = "label" if body.stage == "labeling" else ("overview" if body.experiment else body.stage)
        with mem_lock:
            gone = memory.pop((key, stage), None)
        return {"forgot": len(gone or ())}

    # ------------------------------------------------------------------ the live view of a running analysis
    def snapshot_from_trajectory(out):
        from .livefeed import step_label
        turns = {}
        for e in trajectory_events(out):
            ev = e.get("event")
            if ev == "assistant":
                turns[e["turn"]] = {"turn": e["turn"], "t0": e.get("t"), "secs": None,
                                    "reasoning": (e.get("reasoning") or "")[-12000:],
                                    "reply": (e.get("content") or "").strip()[:4000], "steps": []}
            elif ev == "tool" and e.get("turn") in turns:
                turns[e["turn"]]["steps"].append({"name": e["name"], "label": step_label(e["name"]),
                                                  "error": bool(e.get("is_error"))})
        msgs = [{"turn": e.get("turn"), "text": e.get("text"), "t": e.get("t")} for e in trajectory_events(out)
                if e.get("event") == "steer"]
        return {"seq": 0, "turns": [turns[k] for k in sorted(turns)][-16:], "current": None, "messages": msgs,
                "ended": "not running", "now": round(time.time(), 2)}

    @app.get("/api/runs/{jid}/live")
    async def run_live(jid: str, request: Request, once: bool = False):
        j = job_or_404(jid)
        feed = getattr(jobs.get(jid), "live", None) if jid in jobs else None

        async def gen():
            from .livefeed import coalesce
            if feed is None:
                yield sse("snapshot", {**snapshot_from_trajectory(j.out_dir), "status": j.status})
                yield sse("end", {"reason": j.status})
                return
            snap = feed.snapshot()
            yield sse("snapshot", {**snap, "status": j.status})
            if once:
                return
            seq, idle, quiet_since = snap["seq"], 0, None
            while True:
                if await request.is_disconnected():
                    return
                evs = feed.since(seq)
                if evs is None:
                    snap = feed.snapshot()
                    seq = snap["seq"]
                    yield sse("snapshot", {**snap, "status": j.status})
                elif evs:
                    for e in coalesce(evs):
                        yield sse("event", e)
                    seq, idle, quiet_since = evs[-1]["seq"], 0, None
                elif feed.ended:
                    yield sse("end", {"reason": feed.ended})
                    return
                else:
                    idle += 1
                    if j.status not in ("running", "queued"):
                        quiet_since = quiet_since or time.monotonic()
                        if time.monotonic() - quiet_since > 2:
                            yield sse("end", {"reason": j.status})
                            return
                    if idle % 80 == 0:
                        yield ": still here\n\n"
                await asyncio.sleep(0.15)
        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.post("/api/runs/{jid}/stop")
    def run_stop(jid: str):
        """Stop the agent before its next step (a question or checkpoint it waits at is let go first). What it did
        so far is kept; nothing is deleted."""
        j = job_or_404(jid)
        if jid not in jobs or j.status not in ("running", "queued") or not j.steerable:
            raise HTTPException(409, "the agent is not working on this analysis now")
        j.stop_flag = "stopped"
        if j.question is not None:
            j.answer = None
            j.event.set()
        if j.review_request is not None:
            j.review_response = None
            j.review_event.set()
        return {"stopping": True}
