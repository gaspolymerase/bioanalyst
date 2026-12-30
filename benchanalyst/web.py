"""The local web UI and the API the desktop app uses: upload, watch the analysis, read the report, chat.

    bioanalyst web [--home ~/.bioanalyst] [--port 8765]

Binds to 127.0.0.1 only. Uploads, runs and the lab knowledge base live under
--home. Each analysis runs in a background thread; when the agent calls
ask_user, the question shows on the run page and the agent waits (up to
ASK_TIMEOUT_S) for an answer before falling back to stating an assumption.

Each run started here keeps a small `job.json` in its folder (title, status,
the open question), so the desktop app can follow runs by watching the runs
directory instead of polling, and titles survive a restart.

The desktop app (desktop/) serves its own copy of the interface and calls this
API from another origin; it passes the allowed origins (`cors_origins`) and a
per-launch token that every state-changing /api request must carry
(`X-BenchAnalyst-Token`). The browser page at / needs neither.
"""

import dataclasses
import html
import json
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
import zipfile
from pathlib import Path

import markdown
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask

from . import __version__
from . import agent as agent_mod
from . import report as report_mod
from .artifacts import ArtifactStore, fmt_number
from .chat import LabChat
from . import methods as methods_mod
from . import providers as prov_mod
from . import settings as sett
from . import workflow_pkg as wf_pkg
from . import workflows as wf_mod
from .kb import KB, KBStoreView
from .library import Library
from .web_setup import focus_of as _focus_of, write_focus as _write_focus

ASK_TIMEOUT_S = 15 * 60
SAFE_NAME = re.compile(r"[^A-Za-z0-9_.\-]")
RUN_ID = re.compile(r"^[A-Za-z0-9_.\-]+$")
SHEET_SUFFIXES = (".md", ".txt", ".yaml", ".yml")
TOKEN_HEADER = "x-benchanalyst-token"
UI_DIR = Path(__file__).resolve().parents[1] / "desktop" / "ui"
# the desktop interface, when served by this server (browser testing): only its own files
APP_CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
           "connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; "
           "frame-ancestors 'none'; form-action 'none'")


_CODE = re.compile(r"(<code[^>]*>)(.*?)(</code>)", re.S)
_DOUBLE = re.compile(r"&amp;(lt|gt|amp);")


def md_to_html(text):
    """Render Markdown with any raw HTML escaped first (reports are model-written).
    Markdown escapes code spans and blocks again, so `<LLOQ` would show as &lt;LLOQ there;
    undo that second escape inside <code> (the text stays escaped once)."""
    out = markdown.markdown(html.escape(text, quote=False), extensions=["tables", "fenced_code"])
    return _CODE.sub(lambda m: m.group(1) + _DOUBLE.sub(r"&\1;", m.group(2)) + m.group(3), out)


# citation placeholders: private-use characters survive escaping and Markdown untouched
_PH = re.compile("(\\d+)")


def _display(a, aid):
    """How report.render prints a citation (kept identical, so the prefix check below holds)."""
    if a is None:
        return f"[[{aid}: NOT FOUND]]"
    mark = report_mod.CUSTOM_MARK if report_mod.is_custom(aid) else ""
    if a.kind == "number":
        return fmt_number(a.value, a.unit) + mark
    if a.kind == "text":
        return str(a.value) + mark
    return (a.label or aid) + mark


def cited_html(raw, full_text, store):
    """HTML of `full_text` (the rendered report or chat answer) with each citation of `raw` (the
    text the model wrote, with [[ids]]) as a clickable element carrying its ID.

    full_text is render(raw) plus whatever the harness appended (findings section, reviewer notes).
    Returns None when full_text does not start with render(raw), i.e. raw is not its source."""
    rendered, _ = report_mod.render(raw, store)
    if not full_text.startswith(rendered):
        return None
    cites = []

    def mark(m):
        cites.append(m.group(1).strip())
        return f"{len(cites) - 1}"
    body = md_to_html(report_mod.CITE_RE.sub(mark, raw) + full_text[len(rendered):])

    def unmark(m):
        aid = cites[int(m.group(1))]
        a = store.get(aid)
        cls = ("cite custom" if report_mod.is_custom(aid) else "cite") if a is not None else "cite missing"
        return (f'<button type="button" class="{cls}" data-cite="{html.escape(aid)}" title="{html.escape(aid)}">'
                f"{html.escape(_display(a, aid), quote=False)}</button>")
    return _PH.sub(unmark, body)


def raw_report(run_dir):
    """The report as the model wrote it (with [[artifact_id]] citations): the argument of the last
    finish call the harness accepted, read back from trajectory.jsonl."""
    tp = Path(run_dir) / "trajectory.jsonl"
    if not tp.exists():
        return None
    pending, raw = [], None
    for line in tp.read_text().splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("event") == "assistant":
            pending = [c["function"]["arguments"] for c in (e.get("tool_calls") or [])
                       if c.get("function", {}).get("name") == "finish"]
        elif e.get("event") == "tool" and e.get("name") == "finish":
            args = pending.pop(0) if pending else None
            if args is not None and not e.get("is_error"):
                try:
                    raw = json.loads(args).get("report")
                except (json.JSONDecodeError, AttributeError):
                    pass
    return raw


def _finite(o):
    """o with every NaN or infinite float replaced by None, so a response always encodes (JSON has no NaN): one bad
    value in a stored review must not stop an analysis from opening (2026-12-06, the demo kit's qPCR run)"""
    if isinstance(o, float):
        return o if o == o and o not in (float("inf"), float("-inf")) else None
    if isinstance(o, dict):
        return {k: _finite(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_finite(v) for v in o]
    return o


def _read_json(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, json.JSONDecodeError):
        return default


def _needs(question, review):
    """What a live run waits for, for the status lights and alerts (desktop/ui/status.js): an ask_user question, or a
    review card (a checkpoint, a decide card, a custom step's review). None when it waits for nothing."""
    if review is not None:
        return {"kind": review.get("kind") or "review", "id": review.get("id"),
                "title": str(review.get("title") or "Check the analysis")[:160]}
    if question is not None:
        return {"kind": "question", "id": None, "title": str(question.get("question") or "")[:160]}
    return None


def _sheet_title(run):
    p = run / "sheet.md"
    if p.exists():
        for line in p.read_text(errors="replace").splitlines()[:40]:
            if line.startswith("#"):
                return line.lstrip("# ").strip() or None
    return None


def _link_or_copy(src, dst):
    """Hard-link a data file into a staging folder (no extra disk for large .h5ad/.fcs), copying
    only when the two are on different file systems. The data file is never modified."""
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)
    return dst


class Job:
    def __init__(self, jid, data_dir, out_dir, title, persist=False):
        self.id, self.data_dir, self.out_dir, self.title = jid, data_dir, out_dir, title
        self.status = "queued"
        self.meta = None
        self.error = None
        self.question = None          # {"question", "options"} while the agent waits
        self.answer = None
        self.event = threading.Event()
        self.started = time.time()
        self.base_url = self.model = None
        self.persist = persist        # write job.json (runs started by this server)
        self.review_request = None    # a review checkpoint (tools_review.py) while the agent waits
        self.review_response = None
        self.review_event = threading.Event()
        self.experiment = None        # library experiment id, when the run belongs to one
        self.parent = None            # the run this one is a new version of
        self.log = None               # callable(kind, **fields): the experiment log
        self.inbox: list[str] = []    # messages the scientist sent while the agent works, not yet delivered
        self.inbox_lock = threading.Lock()
        self.steerable = False        # an agent run (not a replay or regate) that reads the inbox
        self.live = None              # what the agent is doing now (livefeed.LiveFeed), for the thinking strip
        self.save()

    def take_messages(self):
        with self.inbox_lock:
            got, self.inbox = self.inbox, []
        return got

    def save(self):
        if not self.persist:
            return
        self.out_dir.mkdir(parents=True, exist_ok=True)
        rec = {"id": self.id, "title": self.title, "status": self.status, "error": self.error,
               "question": self.question, "started": self.started, "updated": time.time(),
               "data_dir": str(self.data_dir), "base_url": self.base_url, "model": self.model,
               "review": self.review_request, "experiment": self.experiment, "parent": self.parent}
        tmp = self.out_dir / ".job.json.tmp"
        tmp.write_text(json.dumps(rec, indent=1))
        tmp.replace(self.out_dir / "job.json")

    def set(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)
        self.save()

    def ask(self, question, options=None):
        self.answer = None
        self.event.clear()
        self.set(question={"question": question, "options": options or []})
        if self.log:
            self.log("question", question=question, options=options)
        got = self.event.wait(ASK_TIMEOUT_S)
        self.set(question=None)
        if self.log:
            self.log("answer", answer=self.answer if got else None)
        return self.answer if got else None

    def review(self, request):
        """A review checkpoint: wait for the scientist's decision (or None after ASK_TIMEOUT_S)."""
        self.review_response = None
        self.review_event.clear()
        self.set(review_request=request)
        got = self.review_event.wait(ASK_TIMEOUT_S)
        self.set(review_request=None)
        return self.review_response if got else None


class AskBody(BaseModel):
    answer: str


class RegateBody(BaseModel):
    changes: list[dict]
    title: str = ""
    allow_env_change: bool = False    # the scientist confirmed replaying despite result-affecting differences


class ReviseBody(BaseModel):
    request: str
    title: str = ""
    base_url: str | None = None
    model: str | None = None


class ProjectBody(BaseModel):
    path: str
    name: str | None = None
    description: str = ""


class ProjectEditBody(BaseModel):
    name: str | None = None
    description: str | None = None


class AssayBody(BaseModel):
    assay: str | None = None


class AnalyzeAllBody(BaseModel):
    experiments: list[str] = []      # empty: every experiment with a sheet and no finished analysis
    base_url: str | None = None
    model: str | None = None
    mode: str | None = None          # "auto": Auto mode (explore.py); else the assisted run it always was
    explore_turns: int | None = None
    explore_minutes: float | None = None


class StyleBody(BaseModel):
    style: dict = {}


class FigEditsBody(BaseModel):
    edits: dict = {}                  # the whole edit set (figedits.py); the server checks it and saves it as a version
    summary: str = ""                 # what changed, in words ("Y-axis label of panel B")


class MoveBody(BaseModel):
    key: str                          # "exp:<experiment id>" or "run:<first run id>"
    project_id: str | None = None     # None: the Inbox
    folder_id: str | None = None      # a folder of the sidebar (its project wins); None: the group's top level


class FolderBody(BaseModel):
    name: str = ""
    project_id: str | None = None     # None: the Inbox
    parent: str | None = None         # a top-level folder: the new one is its subfolder


class OrderBody(BaseModel):
    ids: list[str]


class RenameBody(BaseModel):
    name: str


class AdjustBody(BaseModel):
    responses: list[dict]             # [{"kind": "plate"|"qpcr"|"cells"|"blot"|"gates", ...the review answer}]
    title: str = ""
    allow_env_change: bool = False    # the scientist confirmed replaying despite result-affecting differences


class MessageBody(BaseModel):
    text: str


class CompositeBody(BaseModel):
    panels: list[str] = []            # panel ids in order; empty: the panels shown
    cols: int | None = None
    journal: str | None = None        # single, onehalf, double


class ProjectFigureBody(BaseModel):
    name: str = "figure"
    title: str = ""
    items: list[dict]                 # [{"run": run id, "panel": panel id}] in order
    cols: int = 2
    journal: str = "double"
    font_size: float = 8


class ReviewBody(BaseModel):
    """A review decision. Each assay's review adds its own fields (exclude_wells, thresholds, lanes...), passed on
    to the review tool as they are."""
    model_config = {"extra": "allow"}
    decision: str
    changes: list[dict] = []
    renames: dict = {}
    labels: dict = {}
    comment: str = ""


class RootBody(BaseModel):
    path: str
    label: str | None = None


class ScanBody(BaseModel):
    root: str | None = None


class NoteBody(BaseModel):
    text: str


class SheetBody(BaseModel):
    text: str


class SettingsBody(BaseModel):
    values: dict = {}


class ExperimentRunBody(BaseModel):
    title: str = ""
    workflow: str | None = None
    mode: str = "guided"           # guided (agent) or replay (flow, no model); who runs it: auto | assisted | manual
    overrides: dict = {}
    settings: dict = {}
    base_url: str | None = None
    model: str | None = None
    checkpoints: bool = False      # the Labeling and Plan checkpoints (the app sets this; the API default keeps the loop)
    allow_env_change: bool = False  # replay: the scientist confirmed result-affecting environment differences


class ChatBody(BaseModel):
    question: str
    run: str | None = None


class LocalRunBody(BaseModel):
    paths: list[str]
    sheet: str = ""
    title: str = ""
    base_url: str | None = None
    model: str | None = None
    checkpoints: bool = False
    mode: str | None = None          # "auto": Auto mode (explore.py); else the assisted run it always was
    explore_turns: int | None = None
    explore_minutes: float | None = None


class ConfigBody(BaseModel):
    base_url: str | None = None
    model: str | None = None
    provider: str | None = None    # local | claude | codex
    claude_model: str | None = None   # the chat box's model picker (Claude Code)
    effort: str | None = None      # the chat box's effort picker: low | medium | high | xhigh | max, or "auto"
    web_search: bool | None = None   # the chat box's globe: Claude Code may look things up online


class TurnBody(BaseModel):
    text: str
    stage: str = ""
    mode: str = "auto"             # auto | question | change


class ConfirmBody(BaseModel):
    accept: bool = True


class RestoreBody(BaseModel):
    n: int


class LabelsBody(BaseModel):
    labels: dict
    rerun: bool = False
    statistics: dict | None = None


class StatisticsBody(BaseModel):
    design: str | None = None


class PlanEditBody(BaseModel):
    steps: list[dict]
    request: str = ""


class _WebChat(LabChat):
    """LabChat that also keeps the last accepted answer as written (with [[kb:...]] citations), so
    the interface can make each citation clickable. The checking itself is LabChat's."""
    last_raw = None

    def _check(self, text, attempts):
        ok, out = super()._check(text, attempts)
        if ok:
            self.last_raw = text
        return ok, out


def create_app(home, cfg: agent_mod.AgentConfig | None = None, client_factory=None, *,
               cors_origins=(), token=None, allowed_hosts=None, ui_dir=None, edit_step_delay=0.0):
    """cors_origins: origins allowed to call the API (the desktop app's webview).
    token: when set, POST/PUT/DELETE under /api must carry it in X-BenchAnalyst-Token.
    allowed_hosts: when set, requests whose Host is not one of these are refused (DNS rebinding).
    ui_dir: the desktop interface, served at /app/ (default: desktop/ui next to the package).
    edit_step_delay: seconds each step of a live edit waits (0; the demo server slows edits down to be watched)."""
    home = Path(home).expanduser()
    (home / "uploads").mkdir(parents=True, exist_ok=True)
    (home / "runs").mkdir(parents=True, exist_ok=True)
    kb = KB(home / "lab.db")
    from . import extensions as ext_mod             # extra packages for custom steps live under <home>/environments/
    ext_mod.set_home(home)
    library = Library(home)
    workflows = wf_mod.Workflows(home)
    from . import custom_step as custom_mod          # custom analysis steps: code approved here for replay
    custom_approvals = custom_mod.Approvals(home)
    cfg = cfg or agent_mod.AgentConfig()
    model_file = Path(home) / "model.json"       # the chat box's picks (provider, Claude model, effort), kept across starts
    try:
        saved = json.loads(model_file.read_text()) if model_file.exists() else {}
        if saved.get("provider") in ("local", "claude", "codex"):
            cfg.provider = saved["provider"]
        if saved.get("claude_model") in [m[0] for m in prov_mod.CLAUDE_MODELS]:
            cfg.claude_model = saved["claude_model"]
        if saved.get("effort") in [e[0] for e in prov_mod.EFFORTS]:
            cfg.effort = saved["effort"]
        cfg.web_search = bool(saved.get("web_search", True))   # in the app on unless turned off
    except (OSError, ValueError):
        pass

    def save_model_choice():
        try:
            model_file.write_text(json.dumps({"provider": cfg.provider, "claude_model": cfg.claude_model,
                                              "effort": cfg.effort, "web_search": cfg.web_search}))
        except OSError:
            pass

    def lab_settings():
        return sett.load(home / "settings.json")

    def exp_settings(eid):
        try:
            return sett.load(library.ba_dir(eid) / "settings.json")
        except KeyError:
            return {}

    def shared_workflow_dirs():
        return [Path(r["path"]) / "BenchAnalyst" / "workflows" for r in library.roots() if r["online"]]
    jobs: dict[str, Job] = {}
    chats: dict[str, LabChat] = {}
    lock = threading.Lock()
    app = FastAPI(title="BioAnalyst")
    ui = Path(ui_dir) if ui_dir else UI_DIR
    hosts = {h.lower() for h in allowed_hosts} if allowed_hosts else None

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if hosts is not None:
            host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]").lower()
            if host not in hosts:
                return JSONResponse({"detail": "unexpected Host header"}, status_code=421)
        path = request.url.path
        if token and path.startswith("/api/") and request.method in ("POST", "PUT", "PATCH", "DELETE") \
                and request.headers.get(TOKEN_HEADER) != token:
            return JSONResponse({"detail": "missing or wrong app token"}, status_code=403)
        resp = await call_next(request)
        if path.startswith("/app"):
            resp.headers["Content-Security-Policy"] = APP_CSP
            # the interface's files are checked again on every load (their ETag makes that a 304): without it a
            # browser keeps an updated BioAnalyst's old scripts by heuristic freshness (seen 2026-12-12)
            resp.headers.setdefault("Cache-Control", "no-cache")
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp

    if cors_origins:
        from fastapi.middleware.cors import CORSMiddleware
        app.add_middleware(CORSMiddleware, allow_origins=list(cors_origins),
                           allow_methods=["GET", "POST", "PUT", "DELETE"],
                           allow_headers=["content-type", TOKEN_HEADER])

    def client():
        if client_factory:
            return client_factory()
        if cfg.provider in ("claude", "codex"):
            from .providers import client_for
            return client_for(cfg, timeout_s=600)
        return None

    def job_cfg(base_url=None, model=None):
        """The config for one run: the server's, with this run's model endpoint if one was given. The provider
        (local model, Claude Code or Codex) is the one chosen in the model picker."""
        c = dataclasses.replace(cfg)
        if base_url:
            try:
                agent_mod.check_local(base_url)
            except agent_mod.RemoteEndpointRefused as e:
                raise HTTPException(400, str(e)) from None
            c.base_url = base_url
        if model:
            c.model = model
        return c

    def start_job(data_dir, title, run_cfg=None, *, out_dir=None, experiment=None, settings=None,
                  workflow=None, mode="agent", overrides=None, parent=None, extra_instructions="", regate=None,
                  checkpoints=False, allow_env_change=False, decide=None, auto=None):
        """Start an analysis in a background thread. Runs started from the library write into the
        experiment's BenchAnalyst/runs/<id>/ folder (out_dir) and are linked from <home>/runs/<id>, so
        the run list and every run endpoint work the same for both. A replay (regate, workflow replay) checks the
        environment first and raises environment.EnvironmentChanged (409, web_environment.py) before anything starts
        when it differs in a way that changes results and allow_env_change is not set, or cannot be replayed here."""
        from . import environment as env_mod
        if mode == "regate":
            env_mod.guard(regate[0], allow=allow_env_change)
        elif mode == "replay" and workflow is not None:
            env_mod.guard_workflow(workflow, allow=allow_env_change)
        run_cfg = dataclasses.replace(run_cfg or cfg)
        jid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        link = home / "runs" / jid
        if out_dir is not None:
            out_dir = Path(out_dir) / jid
            out_dir.mkdir(parents=True, exist_ok=True)
            try:
                link.symlink_to(out_dir, target_is_directory=True)
            except OSError:
                out_dir = link       # no symlinks here (some network disks): keep the run in home
        job = Job(jid, Path(data_dir), out_dir or link, title)
        job.base_url, job.model, job.persist = run_cfg.base_url, run_cfg.model, True
        job.experiment = experiment
        job.parent = parent
        merged = sett.merge(lab_settings(), exp_settings(experiment) if experiment else {}, settings or {})
        if auto is not None:      # Auto mode (explore.py): every decision the AI's, no review stops, then it explores
            from . import explore
            merged, decide, checkpoints = explore.auto_settings(merged), "auto", False
            auto = explore.budget(merged, auto.get("turns"), auto.get("minutes"))
        extra = extra_instructions or ""
        if workflow is not None and mode == "guided":
            wf_settings, extra = wf_mod.guided(workflow, overrides)
            merged = sett.merge(wf_settings, merged)
        run_cfg.settings = merged
        run_cfg.interactive = True
        run_cfg.checkpoints = bool(checkpoints) and mode not in ("replay", "regate", "paper")
        if "agent.max_turns" in merged:
            run_cfg.max_turns = int(merged["agent.max_turns"])
        if "agent.temperature" in merged:
            run_cfg.temperature = float(merged["agent.temperature"])
        if mode not in ("replay", "regate", "paper"):
            # who decides (whodecides.py): the lab's choices and this analysis's; carried only when something was
            # chosen there, so a run with neither is the AI run it always was
            from . import whodecides as wd
            over = wd.clean_analysis(decide)
            resolved = wd.resolve(wd.load(home), merged, over)
            # a new version the AI redoes (revise) follows who decides each step of the analysis it revises
            steps_mode = (wd.run_doc(run_dir(parent)).get("steps") or {}) if parent and RUN_ID.match(str(parent)) else {}
            if wd.chosen(resolved) or steps_mode:
                run_cfg.decide = resolved
                run_cfg.decide_steps = steps_mode or None
            if over or steps_mode:
                wd.write_run_doc(job.out_dir, {**({"analysis": over} if over else {}),
                                               **({"steps": steps_mode} if steps_mode else {}), "t": round(time.time(), 1)})
        if experiment:
            job.log = library.log(experiment).run_logger(jid)
        job.save()
        imported = workflow is not None and wf_pkg.review_pending(workflow)
        if workflow is not None and (mode == "guided" or imported):   # the header shows the workflow and its question
            _write_focus(job.out_dir, question=workflow.get("question") if mode == "guided" else None, workflow=workflow)
        if imported:                            # an imported workflow's first run shows its steps (workflow_pkg.py)
            wf_pkg.note_first_run(workflows, workflow, jid, shared_workflow_dirs())
        if mode not in ("replay", "regate", "paper"):
            from .livefeed import LiveFeed      # the thinking strip follows the agent (web_ask.py)
            job.live = LiveFeed()
        jobs[jid] = job
        if job.log:
            job.log("run_started", title=title, model=None if mode in ("replay", "regate", "paper") else run_cfg.model,
                    version=__version__, workflow=workflow["name"] if workflow else None,
                    mode=mode if workflow else None, settings=merged or None)

        def work():
            job.set(status="running")
            try:
                # the environment was checked above (start_job): a confirmed difference is allowed here
                if mode == "replay" and "flow" not in (workflow.get("assays") or []):   # custom steps only
                    job.meta = custom_mod.replay_workflow(workflow, job.data_dir, job.out_dir, custom_approvals,
                                                          event_log=job.log, allow_env_change=allow_env_change)
                elif mode == "replay":
                    job.meta = wf_mod.replay_flow(workflow, job.data_dir, job.out_dir, overrides, event_log=job.log,
                                                  custom_approvals=custom_approvals, allow_env_change=allow_env_change)
                elif mode == "regate":
                    from . import revise as rev
                    job.meta = rev.regate(regate[0], job.out_dir, regate[1], event_log=job.log,
                                          allow_env_change=allow_env_change)
                elif mode == "paper":               # a paper's analysis with its parameters, no model (reproduce.py)
                    from . import reproduce as repro
                    job.meta = repro.run_pipeline(job.data_dir, job.out_dir, run_cfg, event_log=job.log)
                    if job.meta.get("finished"):
                        methods_mod.write_methods(job.out_dir)
                else:
                    ask = job.ask if merged.get("agent.ask_questions", True) and auto is None else None
                    job.steerable = True
                    from . import explore
                    cl = client()
                    job.meta = agent_mod.analyze(job.data_dir, job.out_dir, run_cfg, cl, ask_handler=ask,
                                                 kb=kb, review_handler=job.review if auto is None else None,
                                                 event_log=job.log, extra_instructions=extra, inbox=job.take_messages,
                                                 stop=lambda: getattr(job, "stop_flag", False), live=job.live,
                                                 after_run=explore.after_run(auto, run_cfg, cl, job.log) if auto
                                                 is not None else None)
                    job.steerable = False
                    if job.meta.get("finished"):
                        methods_mod.write_methods(job.out_dir)
                if workflow is not None and job.meta.get("finished") and workflow.get("figure_page"):
                    got = wf_mod.apply_figure_page(job.out_dir, workflow)     # its figures start from the page
                    if job.log and got:
                        job.log("workflow_figure_page", name=workflow["name"], notes=got.get("notes") or None,
                                error=got.get("error"))
                env_mod.attach_home(job.out_dir, home)    # one copy of its uv.lock under <home>/environments/
                job.set(status="finished" if job.meta.get("finished") else "stopped")
                if job.status == "finished" and getattr(app.state, "audit_start", None):
                    app.state.audit_start(job.out_dir)     # the run audit in the background (web_audit.py)
            except Exception as e:  # noqa: BLE001
                job.set(status="error", error=f"{type(e).__name__}: {e}")
            if job.log:
                m = job.meta or {}
                rec = _read_json(job.out_dir / "recipe.json", {}) or {}
                findings = _read_json(job.out_dir / "findings.json", []) or []
                job.log("run_finished" if job.status == "finished" else "run_stopped",
                        reason=m.get("reason") or job.error, outputs=m.get("outputs"),
                        excluded=list((rec.get("excluded") or {}).keys()) or None,
                        open_findings=sum(1 for f in findings if f.get("severity") in ("warn", "block")
                                          and not f.get("acknowledged")))
        threading.Thread(target=work, daemon=True).start()
        return job

    @app.get("/", response_class=HTMLResponse)
    def index():
        return PAGE

    @app.get("/api/health")
    def health():
        return {"ok": True, "app": "benchanalyst", "version": __version__, "home": str(home), "pid": os.getpid(),
                "running": sum(j.status in ("queued", "running") for j in jobs.values())}

    @app.get("/api/config")
    def get_config():
        return {"base_url": cfg.base_url, "model": cfg.model, "home": str(home), "provider": cfg.provider,
                "claude_model": prov_mod.claude_model_of(cfg), "effort": cfg.effort, "web_search": cfg.web_search,
                "max_turns": cfg.max_turns, "context_tokens": cfg.context_tokens,
                "reserved_ports": sorted(agent_mod.RESERVED_PORTS)}

    @app.put("/api/config")
    def put_config(body: ConfigBody):
        """Change the default model endpoint for new runs and chats (checked like any endpoint), and the chat box's
        picks: the provider, Claude Code's model and its effort ("auto": the model's default)."""
        picked = False
        if body.claude_model is not None:
            if body.claude_model not in [m[0] for m in prov_mod.CLAUDE_MODELS]:
                raise HTTPException(400, f"claude_model is one of {[m[0] for m in prov_mod.CLAUDE_MODELS]}")
            with lock:
                if body.claude_model != cfg.claude_model:
                    cfg.claude_model = body.claude_model
                    chats.clear()
            picked = True
        if body.effort is not None:
            eff = None if body.effort in ("", "auto") else body.effort
            if eff is not None and eff not in [e[0] for e in prov_mod.EFFORTS]:
                raise HTTPException(400, f"effort is auto or one of {[e[0] for e in prov_mod.EFFORTS]}")
            with lock:
                if eff != cfg.effort:
                    cfg.effort = eff
                    chats.clear()
            picked = True
        if body.web_search is not None:
            with lock:
                if bool(body.web_search) != cfg.web_search:
                    cfg.web_search = bool(body.web_search)
                    chats.clear()
            picked = True
        if body.provider is not None:
            if body.provider not in ("local", "claude", "codex"):
                raise HTTPException(400, "provider must be local, claude or codex")
            with lock:
                if body.provider != cfg.provider:
                    cfg.provider = body.provider
                    chats.clear()
            picked = True
        if picked:
            save_model_choice()
            pc = getattr(app.state, "provider_cache", None)
            if pc is not None:
                pc["v"] = None                     # the picker shows the new picks at once
            if body.base_url is None and body.model is None:
                return get_config()
        new = job_cfg(body.base_url, body.model)
        with lock:
            if (new.base_url, new.model) != (cfg.base_url, cfg.model):
                cfg.base_url, cfg.model = new.base_url, new.model
                chats.clear()   # chats hold a client for the old endpoint
        return get_config()

    @app.get("/api/check-endpoint")
    def check_endpoint(base_url: str | None = None, model: str | None = None):
        """Does the model endpoint answer? Same check as `benchanalyst check-endpoint`."""
        url, name = base_url or cfg.base_url, model or cfg.model
        out = {"base_url": url, "model": name, "ok": False, "refused": False, "reply": None,
               "error": None, "latency_s": None, "models": None}
        try:
            agent_mod.check_local(url)
        except agent_mod.RemoteEndpointRefused as e:
            return {**out, "refused": True, "error": str(e)}
        t0 = time.monotonic()
        try:
            if client_factory:
                cl = client_factory()
            else:
                from openai import OpenAI
                cl = OpenAI(base_url=url, api_key=cfg.api_key, timeout=60, max_retries=0)
            r = cl.chat.completions.create(model=name, messages=[{"role": "user", "content": "Say OK."}],
                                           max_tokens=2000)
            out.update(ok=True, reply=r.choices[0].message.content)
        except Exception as e:  # noqa: BLE001 - reported to the settings panel
            out["error"] = f"{type(e).__name__}: {e}"
        out["latency_s"] = round(time.monotonic() - t0, 2)
        try:
            out["models"] = [m.id for m in cl.models.list().data][:50]
        except Exception:  # noqa: BLE001 - optional (not every server lists models)
            pass
        return out

    def require_sheet(d):
        if not any(p.suffix in SHEET_SUFFIXES for p in d.iterdir() if p.is_file()):
            raise HTTPException(400, "add an experiment sheet (text) or upload one")

    def auto_of(mode, turns=None, minutes=None):
        """The Auto mode budget for a start request's mode (None: an assisted run)."""
        if mode in (None, "", "assisted", "agent"):
            return None
        if mode != "auto":
            raise HTTPException(400, "mode must be auto or assisted (manual analyses start from the start sheet)")
        return {"turns": turns, "minutes": minutes}

    @app.post("/api/runs")
    async def new_run(files: list[UploadFile] = File(...), sheet: str = Form(""), title: str = Form(""),
                      base_url: str = Form(""), model: str = Form(""), checkpoints: bool = Form(False),
                      mode: str = Form("")):
        run_cfg = job_cfg(base_url or None, model or None)
        up = home / "uploads" / uuid.uuid4().hex[:12]
        up.mkdir(parents=True)
        for f in files:
            name = SAFE_NAME.sub("_", Path(f.filename or "file").name)
            with open(up / name, "wb") as out:
                shutil.copyfileobj(f.file, out)
        if sheet.strip():
            (up / "experiment.md").write_text(sheet)
        require_sheet(up)
        job = start_job(up, title or "analysis", run_cfg, checkpoints=checkpoints, auto=auto_of(mode or None))
        return {"id": job.id}

    @app.post("/api/runs/local")
    def new_local_run(body: LocalRunBody):
        """Start a run on files or folders already on this machine (the desktop app's file dialog).
        One folder and no sheet: analyzed in place. Otherwise the files are hard-linked into a
        staging folder (copied across file systems), with the sheet as experiment.md."""
        run_cfg = job_cfg(body.base_url, body.model)
        paths = [Path(p).expanduser() for p in body.paths]
        if not paths:
            raise HTTPException(400, "choose files or a folder")
        for p in paths:
            if not p.is_absolute() or not p.exists():
                raise HTTPException(400, f"not found: {p}")
        if len(paths) == 1 and paths[0].is_dir() and not body.sheet.strip():
            data = paths[0].resolve()
        else:
            data = home / "uploads" / uuid.uuid4().hex[:12]
            data.mkdir(parents=True)
            for p in paths:
                p = p.resolve()
                if p.is_dir():
                    dst = data if len(paths) == 1 else data / SAFE_NAME.sub("_", p.name)
                    shutil.copytree(p, dst, copy_function=_link_or_copy, dirs_exist_ok=True,
                                    ignore=shutil.ignore_patterns(".*"))
                else:
                    _link_or_copy(p, data / SAFE_NAME.sub("_", p.name))
            if body.sheet.strip():
                (data / "experiment.md").write_text(body.sheet)
        require_sheet(data)
        default_title = paths[0].name if len(paths) == 1 else "analysis"
        job = start_job(data, body.title or default_title, run_cfg, checkpoints=body.checkpoints,
                        auto=auto_of(body.mode, body.explore_turns, body.explore_minutes))
        return {"id": job.id, "data_dir": str(data), "mode": "auto" if body.mode == "auto" else "assisted"}

    def run_summary(run):
        """One row of the run list, from the files in the run folder (cheap: no artifacts read)."""
        jid = run.name
        live = jobs.get(jid)
        rec = _read_json(run / "job.json", {}) or {}
        meta = _read_json(run / "meta.json") if (run / "meta.json").exists() else None
        if live is not None:
            status, err = live.status, live.error
            needs = _needs(live.question, live.review_request)
        else:
            status, err, needs = rec.get("status"), rec.get("error"), None
            if status in (None, "queued", "running"):
                # not running in this server: finished, or stopped (perhaps the server restarted mid-run)
                status = "finished" if (run / "report.md").exists() else "stopped"
            if (run / "manual.json").exists():        # built by hand (manual.py): open until it is finished
                status = "finished" if (run / "report.md").exists() else "open"
        reason = str((meta or {}).get("reason") or "")
        if not err and status == "stopped" and reason.startswith("error"):
            err = reason.partition(":")[2].strip() or reason      # the model server failed: the agent stopped, said why
        findings = _read_json(run / "findings.json", []) or []
        open_n = sum(1 for f in findings if f.get("severity") in ("warn", "block") and not f.get("acknowledged"))
        return {"id": jid, "title": rec.get("title") or _sheet_title(run) or jid, "status": status, "error": err,
                "started": rec.get("started") or run.stat().st_mtime, "updated": run.stat().st_mtime,
                # a review card waits for the scientist as much as a question does (the status lights show both)
                "waiting_for_answer": needs is not None, "needs": needs,
                "changed": rec.get("updated") or run.stat().st_mtime, "n_findings": len(findings),
                "open_findings": open_n, "n_blocking": sum(1 for f in findings if f.get("severity") == "block" and not f.get("acknowledged")),
                "kb_experiment": (meta or {}).get("kb_experiment"), "model": (meta or {}).get("model") or rec.get("model")}

    @app.get("/api/runs")
    def list_runs():
        live = [{"id": j.id, "title": j.title, "status": j.status, "started": j.started,
                 "waiting_for_answer": j.question is not None or j.review_request is not None} for j in jobs.values()]
        runs = [run_summary(p) for p in (home / "runs").iterdir() if p.is_dir() and RUN_ID.match(p.name)]
        return {"jobs": sorted(live, key=lambda j: -j["started"]), "experiments": kb.experiments(),
                "runs": sorted(runs, key=lambda r: -r["started"])}

    def run_dir(jid):
        if not RUN_ID.match(jid) or jid in (".", ".."):
            raise HTTPException(404, "no such run")
        return home / "runs" / jid

    def job_or_404(jid):
        j = jobs.get(jid)
        if j is None:
            run = run_dir(jid)
            if not run.exists():
                raise HTTPException(404, "no such run")
            rec = _read_json(run / "job.json", {}) or {}
            j = Job(jid, None, run, rec.get("title") or _sheet_title(run) or jid)
            j.status = "finished" if (run / "report.md").exists() else "stopped"
            if (run / "manual.json").exists() and j.status == "stopped":     # built by hand (manual.py)
                j.status = "open"
            if rec.get("status") == "error":
                j.status, j.error = "error", rec.get("error")
            if (run / "meta.json").exists():
                j.meta = json.loads((run / "meta.json").read_text())
        return j

    @app.get("/api/runs/{jid}")
    def run_status(jid: str):
        return _finite(_run_status(jid))

    def _run_status(jid: str):
        j = job_or_404(jid)
        out = j.out_dir
        steps, messages = [], []
        tp = out / "trajectory.jsonl"
        if tp.exists():
            args_by_turn = {}
            for line in tp.read_text().splitlines()[-400:]:
                try:
                    e = json.loads(line)
                except json.JSONDecodeError:   # a line being written
                    continue
                if e["event"] == "assistant":
                    args_by_turn[e["turn"]] = [(c["function"]["name"], c["function"]["arguments"])
                                               for c in (e.get("tool_calls") or [])]
                    if (e.get("content") or "").strip():
                        messages.append({"turn": e["turn"], "text": e["content"].strip()[:2000], "t": e.get("t")})
                elif e["event"] == "steer":
                    messages.append({"turn": e["turn"], "text": e["text"][:2000], "t": e.get("t"), "from": "scientist"})
                elif e["event"] == "tool":
                    pend = args_by_turn.get(e["turn"]) or []
                    i = next((k for k, (nm, _) in enumerate(pend) if nm == e["name"]), None)
                    args = pend.pop(i)[1] if i is not None else ""
                    steps.append({"turn": e["turn"], "tool": e["name"], "error": e["is_error"],
                                  "result": e["result"][:400], "args": (args or "")[:600], "t": e.get("t")})
        rep = out / "report.md"
        figs = [str(p.relative_to(out)) for p in sorted((out / "artifacts").glob("*.png"))] \
            if (out / "artifacts").exists() else []
        outs = [p.name for p in out.glob("*.csv")]
        report_text = rep.read_text() if rep.exists() else None
        cited = None
        if report_text is not None:
            raw = raw_report(out)
            if raw is not None:
                cited = cited_html(raw, report_text, ArtifactStore.load(out))
        recipe = _read_json(out / "recipe.json", {}) or {}
        files = sorted(str(p.relative_to(out)) for p in out.iterdir() if p.is_file() and not p.name.startswith("."))\
            if out.exists() else []
        return {"id": jid, "title": j.title, "status": j.status, "error": j.error, "question": j.question,
                "steps": steps, "meta": j.meta, "figures": figs, "outputs": outs,
                "report_html": md_to_html(report_text) if report_text is not None else None,
                # additions for the desktop app
                "report_cited_html": cited, "messages": messages[-100:],
                "steerable": bool(jid in jobs and jobs[jid].steerable and j.status == "running"),
                "pending_messages": list(j.inbox) if jid in jobs else [],
                "findings": _read_json(out / "findings.json", []) or [],
                "excluded": recipe.get("excluded") or {}, "conditions": recipe.get("conditions") or {},
                "critic": _read_json(out / "critic.json"), "files": files,
                "sheet": (out / "sheet.md").read_text() if (out / "sheet.md").exists() else None,
                "started": j.started if jid in jobs else ((_read_json(out / "job.json", {}) or {}).get("started")),
                "model": (j.meta or {}).get("model") or j.model,
                "base_url": j.base_url or (_read_json(out / "job.json", {}) or {}).get("base_url"),
                "kb_experiment": (j.meta or {}).get("kb_experiment"),
                "path": str(out.resolve()),
                # interactive analysis, library and methods
                "review": j.review_request, "reviews": _read_json(out / "reviews.json", []) or [],
                "experiment": _run_experiment(out, j.experiment or (_read_json(out / "job.json", {}) or {}).get("experiment")),
                "methods_ready": (out / "METHODS.md").exists() or (out / "recipe.json").exists(),
                "parent": j.parent or (_read_json(out / "job.json", {}) or {}).get("parent"),
                "versions": versions_of(jid),
                "focus": _focus_of(out, run_dir)}          # the start sheet's question (web_setup.py)

    @app.get("/api/runs/{jid}/artifacts/{aid:path}")
    def artifact(jid: str, aid: str):
        """One stored value with its provenance (a clicked [[artifact_id]] citation)."""
        out = job_or_404(jid).out_dir
        a = ArtifactStore.load(out).get(aid)
        if a is None:
            raise HTTPException(404, f"no artifact {aid!r} in this run")
        d = dataclasses.asdict(a)
        if isinstance(d["value"], float) and d["value"] != d["value"]:
            d["value"] = None
        d["display"] = _display(a, aid)
        return d

    @app.get("/api/runs/{jid}/archive")
    def archive(jid: str):
        """The run folder as a zip (report, CSVs, artifacts, reproduce.py, recipe, trajectory), its files in the
        groups of the file lists (outputs.py: Tables, Figures, Report and methods, Data and environment)."""
        from .outputs import zip_name
        out = job_or_404(jid).out_dir
        fd, tmp = tempfile.mkstemp(suffix=".zip")
        os.close(fd)
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(out.rglob("*")):
                if p.is_file() and not p.name.startswith("."):
                    z.write(p, zip_name(jid, p.relative_to(out).as_posix()))
        return FileResponse(tmp, media_type="application/zip", filename=f"benchanalyst-{jid}.zip",
                            background=BackgroundTask(os.unlink, tmp))

    @app.post("/api/runs/{jid}/answer")
    def answer(jid: str, body: AskBody):
        j = jobs.get(jid)
        if j is None or j.question is None:
            raise HTTPException(409, "the run is not waiting for an answer")
        j.answer = body.answer
        j.event.set()
        return {"ok": True}

    @app.post("/api/runs/{jid}/review")
    def review(jid: str, body: ReviewBody):
        """The scientist's decision on a review checkpoint (gates, labels)."""
        j = jobs.get(jid)
        if j is None or j.review_request is None:
            raise HTTPException(409, "the run is not waiting for a review")
        if body.decision not in ("approve", "adjust", "reject"):
            raise HTTPException(400, "decision must be approve, adjust or reject")
        j.review_response = body.model_dump()
        j.review_event.set()
        return {"ok": True}

    @app.get("/api/runs/{jid}/methods")
    def run_methods(jid: str, refresh: bool = False):
        """The methods section for this run (written from its recorded steps; no model involved)."""
        out = job_or_404(jid).out_dir
        p = out / "METHODS.md"
        if refresh or not p.exists():
            if not (out / "recipe.json").exists():
                raise HTTPException(409, "this run has no recorded steps yet")
            methods_mod.write_methods(out)
            j = jobs.get(jid)
            if j is not None and j.log:
                j.log("methods", file="METHODS.md")
        text = p.read_text()
        return {"markdown": text, "html": md_to_html(text)}

    def versions_of(jid):
        """Runs that are new versions of jid (their job.json names it as parent)."""
        out = []
        for p in (home / "runs").iterdir():
            rec = _read_json(p / "job.json", {}) or {}
            if rec.get("parent") == jid:
                out.append({"id": p.name, "title": rec.get("title"), "started": rec.get("started")})
        return sorted(out, key=lambda r: r["started"] or 0)

    def _run_experiment(out, exp):
        """The library experiment of the run in out. A run made on another computer and copied here with its data
        folder (the demo kit) names an experiment id from that computer's library: the experiment is then found from
        the run's folder (<experiment>/BenchAnalyst/runs/<run>) or its data folder, or None."""
        if exp:
            try:
                library.get(exp)
                return exp
            except KeyError:
                pass
        run = Path(out).resolve()
        meta = _read_json(run / "meta.json", {}) or {}
        for cand in (run.parent.parent.parent, meta.get("data_dir")):
            e = library.experiment_for_path(cand) if cand else None
            if e:
                return e["id"]
        return None

    def _new_version_target(j):
        """Where a new version of run j goes: its experiment's runs folder, or home."""
        exp = _run_experiment(j.out_dir, j.experiment or (_read_json(j.out_dir / "job.json", {}) or {}).get("experiment"))
        j.experiment = exp
        return exp, (library.ba_dir(exp) / "runs" if exp else None)

    @app.get("/api/runs/{jid}/gates")
    def run_gates(jid: str):
        """A finished flow run's gates with per-sample histograms, for adjusting them on the plots."""
        from . import revise as rev
        j = job_or_404(jid)
        tmp = Path(tempfile.mkdtemp(prefix="ba-gates-"))
        try:
            return {"gates": rev.gate_summary_for_run(j.out_dir, tmp)}
        except (ValueError, FileNotFoundError, KeyError) as e:
            raise HTTPException(409, f"cannot rebuild the gates of this run: {e}") from None
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    @app.post("/api/runs/{jid}/regate")
    def regate_run(jid: str, body: RegateBody):
        """A new version of a finished flow analysis with the scientist's thresholds (no model)."""
        j = job_or_404(jid)
        if not (j.out_dir / "trajectory.jsonl").exists() or not (j.out_dir / "meta.json").exists():
            raise HTTPException(409, "this run has no recorded steps to re-run")
        if not body.changes:
            raise HTTPException(400, "no threshold changes")
        data = Path(json.loads((j.out_dir / "meta.json").read_text())["data_dir"])
        exp, target = _new_version_target(j)
        job = start_job(data, body.title or f"{j.title} (gates changed)", out_dir=target, experiment=exp,
                        mode="regate", parent=jid, regate=(j.out_dir, body.changes),
                        allow_env_change=body.allow_env_change)
        return {"id": job.id}

    @app.post("/api/runs/{jid}/revise")
    def revise_run(jid: str, body: ReviseBody):
        """A new version of a finished analysis, redone by the agent with the scientist's requested change."""
        from . import revise as rev
        j = job_or_404(jid)
        if not body.request.strip():
            raise HTTPException(400, "say what to change")
        if not (j.out_dir / "meta.json").exists():
            raise HTTPException(409, "this run has not finished")
        meta0 = json.loads((j.out_dir / "meta.json").read_text())
        exp, target = _new_version_target(j)
        job = start_job(Path(meta0["data_dir"]), body.title or f"{j.title} (revised)", job_cfg(body.base_url, body.model),
                        out_dir=target, experiment=exp, settings=meta0.get("settings") or {}, parent=jid,
                        extra_instructions=rev.revise_instructions(j.out_dir, body.request))
        return {"id": job.id}

    def inherit_figure_edits(jid):
        """A new version of an analysis starts from its parent's Figures edits (same element ids and series)."""
        from . import figedits
        j = job_or_404(jid)
        parent = (_read_json(j.out_dir / "job.json", {}) or {}).get("parent")
        if not parent or not RUN_ID.match(str(parent)):
            return False
        try:
            pdir = job_or_404(parent).out_dir
        except HTTPException:
            return False
        return figedits.inherit(j.out_dir, pdir, parent)

    @app.get("/api/runs/{jid}/final-figures")
    def final_figures(jid: str, rebuild: bool = False):
        """Publication panels with legends, drawn from the run's stored results (figures.py)."""
        from . import figedits
        from . import figures as fig_mod
        out = job_or_404(jid).out_dir
        p = out / fig_mod.OUT / "panels.json"
        arts = out / "artifacts.json"
        inherited = arts.exists() and inherit_figure_edits(jid)
        # redraw when the stored results changed since the panels were drawn (e.g. drawn while the run was going),
        # or the Figures editor's edits did
        meta = _read_json(p, None) if p.exists() else None
        stale = p.exists() and arts.exists() and (arts.stat().st_mtime > p.stat().st_mtime or meta is None
                                                  or meta.get("edits_stamp", 0) != figedits.stamp(out)
                                                  or meta.get("makers", 1) != fig_mod.MAKERS)
        if rebuild or stale or inherited or not p.exists():
            if not arts.exists():
                raise HTTPException(409, "this run has no stored results yet")
            return fig_mod.build(out)
        return meta

    # ------------------------------------------------------------ the Figures editor (REDESIGN §3.5, Phase 3)
    def editor_check(m, page, series, ed):
        """The figure check the editor shows live: text sizes at print size, colour-blind contrast, the page width,
        overlaps, text past a panel's edge, edits that no longer match, points and error bars."""
        from . import figedits
        from . import figures as fig_mod
        out = []
        smallest = None
        for c in page["cells"]:
            sizes = fig_mod.svg_font_sizes((Path(c["dir"]) / f"{c['id']}.svg").read_text())
            if sizes and (smallest is None or min(sizes) < smallest[0]):
                smallest = (min(sizes), c["letter"])
        lsize = page["letter_size"]
        if smallest is None or (smallest[0] >= fig_mod.MIN_PT - 0.05 and lsize >= fig_mod.MIN_PT):
            out.append({"ok": True, "text": f"All text at least {fig_mod.MIN_PT:g} pt at print size"
                        + (f" (smallest {smallest[0]:g} pt)" if smallest else "")})
        else:
            out.append({"ok": False, "text": f"Panel {smallest[1]}: text prints at {smallest[0]:g} pt, under "
                        f"{fig_mod.MIN_PT:g} pt"})
        pc = figedits.palette_check({s["name"]: s["color"] for s in series})
        out.append({"ok": pc["ok"], "text": "Colour-blind safe; each series keeps one colour in every panel"
                    if pc["ok"] else pc["text"], "key": "colors"})
        W = page["width_mm"]
        out.append({"ok": all(c["x_mm"] + c["w_mm"] <= W + 0.01 for c in page["cells"]),
                    "text": f"Page {W:g} mm wide ({page['journal_name']}); every panel at its own size"})
        lead = page["lead_mm"]
        boxes = [(c["letter"], c["x_mm"], c["y_mm"], c["x_mm"] + c["w_mm"], c["y_mm"] + lead + c["h_mm"])
                 for c in page["cells"]]
        lap = next(((a[0], b[0]) for i, a in enumerate(boxes) for b in boxes[i + 1:]
                    if min(a[3], b[3]) - max(a[1], b[1]) > 0.5 and min(a[4], b[4]) - max(a[2], b[2]) > 0.5), None)
        out.append({"ok": lap is None, "text": "No panels overlap" if lap is None else
                    f"Panels {lap[0]} and {lap[1]} overlap", "key": "layout"})
        by = {p["id"]: p for p in m["panels"]}
        for c in page["cells"]:
            cm = _read_json(Path(c["dir"]) / "panels.json", {}) or {}
            cp = next((p for p in cm.get("panels") or [] if p["id"] == c["id"]), {})
            over = cp.get("overflow_pt") or {}
            if over:
                out.append({"ok": False, "text": f"Panel {c['letter']}: text runs {max(over.values()):g} pt past the "
                            f"{'/'.join(over)} edge at {c['w_mm']:g} mm wide (widen it or shorten the text)"})
            lost = (by.get(c["id"]) or {}).get("orphan_edits") or []
            if lost:
                out.append({"ok": False, "text": f"Panel {c['letter']}: {len(lost)} edit{'s' if len(lost) > 1 else ''} "
                            "no longer match anything drawn (kept, not applied)"})
        st = m["style"]
        out.append({"ok": bool(st.get("show_points", True)), "text": "Every data point shown"
                    if st.get("show_points", True) else "Individual points are hidden"})
        out.append({"ok": True, "text": f"Error bars named in each legend ({fig_mod.ERROR_NAMES[st['error']]})"})
        out.append({"ok": True, "text": "Bars, points and curves drawn only from the stored results (edits change "
                    "presentation, never the plotted numbers)"})
        return out

    def editor_state(jid, warnings=()):
        from . import figedits, figspec
        from . import figures as fig_mod
        out = job_or_404(jid).out_dir
        m = final_figures(jid)
        page = fig_mod.editor_page(out, m)
        ed = figedits.load(out)
        cols = figspec.sample_colors(out)
        base = fig_mod.PALETTES.get(m["style"].get("palette"), fig_mod.PALETTES["colorblind"])
        series = [{"name": g, "color": cols["series"][g], "default": base[i % len(base)], "edited": g in ed["colors"]}
                  for i, g in enumerate(cols["order"])]
        check = editor_check(m, page, series, ed)
        for c in page["cells"]:
            c["svg"] = f"/runs/{jid}/files/{c['rel']}/{c['id']}.svg"
            c.pop("dir", None)
        panels = [{k: p.get(k) for k in ("id", "kind", "title", "letter", "legend", "files", "elements", "data_sig",
                                         "overflow_pt", "orphan_edits")} for p in m["panels"]]
        from . import web_figures
        return web_figures.extend_state({"run": jid, "style": m["style"], "panels": panels, "shown": m["shown"], "edits": ed,
                "history": figedits.history(out), "page": page, "series": series, "series_by": cols["by"],
                "palette": base, "okabe_ito": figedits.OKABE_ITO, "palettes": m["palettes"],
                "group_fields": m["group_fields"], "groups": m["groups"], "group_field": m["group_field"],
                "check": check, "warnings": list(warnings), "journals": figedits.JOURNAL_WIDTHS,
                "min_pt": fig_mod.MIN_PT, "max_pt": figedits.MAX_PT, "why_locked": figedits.WHY_LOCKED,
                "stamp": figedits.stamp(out)}, out, m, ed,
                styles=app.state.lab_styles() if hasattr(app.state, "lab_styles") else None)

    @app.get("/api/runs/{jid}/figure-editor")
    def figure_editor(jid: str):
        """Everything the Figures editor shows: the panels with their element ids, the page, the edit set and its
        versions, the series colours and the figure check."""
        return editor_state(jid)

    @app.put("/api/runs/{jid}/figure-edits")
    def figure_edits_save(jid: str, body: FigEditsBody):
        """Save an edit set as a new version (after the figure rules), redraw the panels with it."""
        from . import figedits, figspec
        from . import figures as fig_mod
        out = job_or_404(jid).out_dir
        m = final_figures(jid)
        cols = figspec.sample_colors(out)
        try:
            clean, warnings = figedits.validate(body.edits, {p["id"]: p for p in m["panels"]}, series=cols["order"],
                                                style=m["style"])
        except figedits.Refused as e:
            raise HTTPException(400, str(e)) from None
        if clean["colors"]:
            base = fig_mod.FS.palette_colors(clean.get("palette") or m["style"].get("palette"))
            eff = {g: clean["colors"].get(g, base[i % len(base)]) for i, g in enumerate(cols["order"])}
            pc = figedits.palette_check(eff)
            if not pc["ok"]:
                warnings.append(pc["text"])
        figedits.save(out, clean, body.summary or "Edited in the Figures editor")
        fig_mod.build(out)
        return editor_state(jid, warnings)

    @app.post("/api/runs/{jid}/figure-edits/undo")
    def figure_edits_undo(jid: str):
        from . import figedits
        from . import figures as fig_mod
        out = job_or_404(jid).out_dir
        try:
            figedits.undo(out)
        except figedits.Refused as e:
            raise HTTPException(409, str(e)) from None
        fig_mod.build(out)
        return editor_state(jid)

    @app.post("/api/runs/{jid}/figure-edits/redo")
    def figure_edits_redo(jid: str):
        from . import figedits
        from . import figures as fig_mod
        out = job_or_404(jid).out_dir
        try:
            figedits.redo(out)
        except figedits.Refused as e:
            raise HTTPException(409, str(e)) from None
        fig_mod.build(out)
        return editor_state(jid)

    @app.post("/api/runs/{jid}/figure-editor/export")
    def figure_editor_export(jid: str):
        """The page as it is in the editor: final_figures/figure.svg, .pdf, .png (300 dpi) and the legend."""
        from . import figures as fig_mod
        out = job_or_404(jid).out_dir
        m = final_figures(jid)
        try:
            r = fig_mod.export_page(out, m)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        r["urls"] = {k: f"/runs/{jid}/files/{fig_mod.OUT}/{v}" for k, v in r["files"].items()}
        return r

    from . import web_figures                   # presets, layouts, match an example figure, lab styles
    web_figures.register(app, job_or_404=job_or_404, final_figures=final_figures, editor_state=editor_state, home=home,
                         shared_style_dirs=lambda: [Path(r["path"]) / "BenchAnalyst" / "figure_styles"
                                                    for r in library.roots() if r["online"]],
                         share_roots=lambda: [r for r in library.roots() if r["online"]])

    @app.put("/api/runs/{jid}/final-figures/style")
    def final_figures_style(jid: str, body: StyleBody):
        from . import figures as fig_mod
        out = job_or_404(jid).out_dir
        try:
            return fig_mod.build(out, body.style)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    # ------------------------------------------------------------ the sidebar tree (projects, analyses, Inbox)
    from .projects import ProjectIndex
    pindex = ProjectIndex(home, library)

    @app.get("/api/tree")
    def tree():
        """Projects (the lab's folders) with their analyses, and the Inbox (analyses in no project); each group's own
        folders, and each analysis's folder (None at the group's top level)."""
        t = pindex.tree()
        status = {r["id"]: r for r in list_runs()["runs"]}

        def row(a):
            lr = status.get(a["latest"]) if a["latest"] else None
            # the status lights (desktop/ui/status.js): what the run waits for, when it last changed, its error
            lr_ = lr or {}
            return {**a, "status": statusOf(lr) if lr else None, "open_findings": lr_.get("open_findings", 0),
                    "n_versions": len(a["runs"]), "needs": lr_.get("needs"), "changed": lr_.get("changed"),
                    "error": str(lr_.get("error") or "")[:300] or None}
        return {"projects": [{**p, "analyses": [row(a) for a in p["analyses"]]} for p in t["projects"]],
                "inbox": [row(a) for a in t["inbox"]], "inbox_folders": t["inbox_folders"]}

    def statusOf(r):
        return "waiting" if r.get("waiting_for_answer") else (r.get("status") or "stopped")

    @app.put("/api/tree/move")
    def tree_move(body: MoveBody):
        try:
            pindex.move(body.key, body.project_id, body.folder_id)
        except KeyError as e:
            raise HTTPException(404, f"no such analysis, project or folder: {e}") from None
        return {"ok": True}

    # folders of the sidebar: names in the project index, never directories (run folders are provenance)
    @app.post("/api/tree/folders")
    def tree_folder_add(body: FolderBody):
        try:
            return {"folder": pindex.add_folder(body.name, body.project_id, body.parent)}
        except KeyError as e:
            raise HTTPException(404, f"no such project or folder: {e}") from None
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @app.put("/api/tree/folders/{fid}")
    def tree_folder_rename(fid: str, body: RenameBody):
        try:
            return {"folder": pindex.rename_folder(fid, body.name)}
        except KeyError:
            raise HTTPException(404, "no such folder") from None

    @app.delete("/api/tree/folders/{fid}")
    def tree_folder_delete(fid: str):
        """The folder goes; its analyses move to its parent (never deleted), its subfolders up a level."""
        try:
            return pindex.delete_folder(fid)
        except KeyError:
            raise HTTPException(404, "no such folder") from None

    @app.put("/api/tree/order")
    def tree_order(body: OrderBody):
        pindex.reorder(body.ids)
        return {"ok": True}

    @app.put("/api/tree/projects/{pid}")
    def tree_rename(pid: str, body: RenameBody):
        try:
            pindex.rename(pid, body.name)
        except KeyError:
            raise HTTPException(404, "no such project") from None
        return {"ok": True}

    @app.get("/api/runs/{jid}/inputs")
    def run_inputs(jid: str):
        """The raw data the analysis read: its data folder's own files (never BenchAnalyst's folder of earlier
        analyses, nor other experiments nested in it) with what each one looks like (detect.py)."""
        from .stages import raw_files
        j = job_or_404(jid)
        meta = _read_json(j.out_dir / "meta.json", {}) or {}
        rec = _read_json(j.out_dir / "job.json", {}) or {}
        raw = meta.get("data_dir") or rec.get("data_dir") or (str(j.data_dir) if j.data_dir else "")
        d = Path(raw) if raw else None          # Path("") would be the server's working folder
        if d is None or not d.is_dir():
            return {"folder": raw or None, "online": False, "files": []}
        return {"folder": str(d), "online": True, "files": raw_files(d, exclude=library.nested(d))}

    @app.get("/api/runs/{jid}/plan")
    def run_plan(jid: str):
        """The analysis as plain steps (from the recorded operations), for the Analysis stage."""
        j = job_or_404(jid)
        if not (j.out_dir / "recipe.json").exists():
            return {"steps": []}
        return {"steps": methods_mod.steps(j.out_dir)}

    @app.get("/api/runs/{jid}/analysis")
    def run_analysis(jid: str):
        """The analysis a run belongs to: its project, name and versions (newest first)."""
        job_or_404(jid)
        a = pindex.analysis_of_run(jid)
        if a is None:
            return {"key": f"run:{jid}", "name": None, "project": None, "runs": [jid]}
        t = pindex.load()
        pid = t["placement"][a["key"]] if a["key"] in t["placement"] else a["root"]
        p = t["projects"].get(pid) if pid else None
        return {**a, "project": {"id": p["id"], "name": p["name"]} if p else None}

    @app.get("/api/runs/{jid}/adjust")
    def adjust_data(jid: str):
        """The review cards of a finished analysis (any assay), rebuilt on its files without the model, for
        "Adjust": the same cards the agent shows during a run. File paths are under /runs/<id>/files/.adjust/."""
        from . import revise as rev
        j = job_or_404(jid)
        if not (j.out_dir / "meta.json").exists() or not (j.out_dir / "trajectory.jsonl").exists():
            raise HTTPException(409, "this run has not finished")
        tmp = j.out_dir / ".adjust"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir()
        try:
            got = rev.review_data_for_run(j.out_dir, tmp)
        except (ValueError, KeyError, FileNotFoundError) as e:
            raise HTTPException(409, str(e)) from None
        if not got["reviews"]:
            raise HTTPException(409, "nothing in this analysis can be adjusted without the model (use Revise)")
        got["files_prefix"] = ".adjust/"
        return got

    @app.post("/api/runs/{jid}/adjust")
    def adjust_run(jid: str, body: AdjustBody):
        """A new version of a finished analysis with the scientist's review answers, without the model."""
        from . import revise as rev
        j = job_or_404(jid)
        if not (j.out_dir / "meta.json").exists():
            raise HTTPException(409, "this run has not finished")
        changes = []
        try:
            for r in body.responses:
                changes += rev.changes_from_review(r.get("kind"), {k: v for k, v in r.items() if k != "kind"})
        except Exception as e:  # noqa: BLE001 - a bad answer is the scientist's to fix
            raise HTTPException(400, f"{type(e).__name__}: {e}") from None
        if not changes:
            raise HTTPException(400, "nothing changed")
        meta0 = json.loads((j.out_dir / "meta.json").read_text())
        exp, target = _new_version_target(j)
        job = start_job(Path(meta0["data_dir"]), body.title or f"{j.title} (adjusted)", out_dir=target,
                        experiment=exp, settings=meta0.get("settings") or {}, parent=jid, mode="regate",
                        regate=(j.out_dir, changes), allow_env_change=body.allow_env_change)
        return {"id": job.id, "changes": changes}

    @app.post("/api/runs/{jid}/message")
    def send_message(jid: str, body: MessageBody):
        """A message to the agent while it works ("use 2 SD for outliers", "the control is s4"): it reaches the agent
        before its next step and is kept in the report."""
        j = job_or_404(jid)
        text = body.text.strip()
        if not text:
            raise HTTPException(400, "write a message")
        if jid not in jobs or not j.steerable or j.status != "running":
            raise HTTPException(409, "the agent is not working on this analysis now (use Revise for a finished one)")
        with j.inbox_lock:
            j.inbox.append(text[:4000])
        return {"pending": len(j.inbox)}

    @app.post("/api/runs/{jid}/final-figures/composite")
    def final_figures_composite(jid: str, body: CompositeBody):
        """The analysis's panels as one lettered multi-panel figure (final_figures/figure.svg, .pdf, .png)."""
        from . import figures as fig_mod
        out = job_or_404(jid).out_dir
        if not (out / "artifacts.json").exists():
            raise HTTPException(409, "this run has no stored results yet")
        try:
            r = fig_mod.compose_run(out, body.panels or None, body.cols, body.journal)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        r["urls"] = {k: f"/runs/{jid}/files/{fig_mod.OUT}/{v}" for k, v in r["files"].items()}
        return r

    @app.get("/api/runs/{jid}/final-figures/archive")
    def final_figures_archive(jid: str):
        from . import figures as fig_mod
        out = job_or_404(jid).out_dir
        d = out / fig_mod.OUT
        if not (d / "panels.json").exists():
            fig_mod.build(out)
        fd, tmp = tempfile.mkstemp(suffix=".zip")
        os.close(fd)
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(d.iterdir()):
                if f.is_file() and not f.name.startswith("."):
                    z.write(f, f"figures-{jid}/{f.name}")
        return FileResponse(tmp, media_type="application/zip", filename=f"benchanalyst-figures-{jid}.zip",
                            background=BackgroundTask(os.unlink, tmp))

    @app.get("/runs/{jid}/files/{path:path}")
    def run_file(jid: str, path: str):
        base = run_dir(jid).resolve()
        p = (base / path).resolve()
        if base not in p.parents or not p.is_file():
            raise HTTPException(404)
        return FileResponse(p)

    @app.get("/api/kb/result")
    def kb_result(cite: str):
        """One knowledge-base result (a clicked [[kb:...]] citation), with its experiment."""
        r = kb.get(cite)
        if r is None:
            raise HTTPException(404, f"no result {cite!r}")
        e = kb.db.execute("SELECT id, title, run_dir, assays FROM experiments WHERE id=?", (r["exp_id"],)).fetchone()
        r["experiment"] = dict(e) if e else None
        r["run_id"] = Path(e["run_dir"]).name if e else None
        return r

    @app.post("/api/chat")
    def chat(body: ChatBody):
        key = body.run or "_lab"
        with lock:
            if key not in chats:
                scope = None
                if body.run:
                    meta = job_or_404(body.run).meta or {}
                    scope = meta.get("kb_experiment")
                    if not scope:
                        raise HTTPException(409, "this run is not in the knowledge base yet")
                chats[key] = _WebChat(kb, cfg, client(), start_analysis=lambda d, note: {
                    "started": start_job(Path(d).expanduser(), note or Path(d).name).id}, scope_exp=scope)
            ch = chats[key]
        try:
            res = _chat_out(ch.ask(body.question))
        except Exception as e:  # noqa: BLE001
            return JSONResponse({"error": f"{type(e).__name__}: {e}"}, status_code=502)
        res["answer_cited_html"] = None
        if res.get("finished") and ch.last_raw is not None:
            res["answer_cited_html"] = cited_html(ch.last_raw, res["answer"], KBStoreView(kb, ch.seen.values()))
        return res

    @app.get("/api/conflicts")
    def conflicts():
        return kb.conflicts()

    # ------------------------------------------------------------ library
    def exp_or_404(eid):
        try:
            return library.get(eid)
        except KeyError:
            raise HTTPException(404, "no such experiment (scan the library?)") from None

    @app.get("/api/library")
    def library_index():
        roots = library.roots()
        from .library import suggestions
        return {"roots": roots, "suggestions": [] if roots else suggestions()}

    @app.post("/api/library/roots")
    def add_root(body: RootBody):
        try:
            r = library.add_root(body.path, body.label)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        library.scan(r["id"])
        return {"root": r, "roots": library.roots()}

    @app.delete("/api/library/roots/{rid}")
    def remove_root(rid: str):
        library.remove_root(rid)
        return {"roots": library.roots()}

    @app.post("/api/library/scan")
    def scan(body: ScanBody):
        return library.scan(body.root)

    @app.get("/api/library/experiments")
    def experiments(root: str | None = None, assay: str | None = None, q: str | None = None):
        return {"experiments": library.experiments(root, assay, q)}

    @app.get("/api/library/experiments/{eid}")
    def experiment(eid: str):
        e = exp_or_404(eid)
        online = Path(e["path"]).is_dir()
        runs = []
        for rid in library.runs(eid):
            link = home / "runs" / rid
            rd = link if link.exists() else library.ba_dir(eid) / "runs" / rid
            if rd.is_dir():
                runs.append(run_summary(rd) if link.exists() else {"id": rid, "title": rid, "status": "elsewhere"})
        sheet = None
        if online and e.get("sheet") and (Path(e["path"]) / e["sheet"]).exists():
            sheet = (Path(e["path"]) / e["sheet"]).read_text(errors="replace")
        return {"experiment": e, "online": online, "files": library.files(eid) if online else [],
                "runs": runs, "log": library.log(eid).events()[-300:] if online else [],
                "sheet": sheet, "settings": sett.effective(sett.merge(lab_settings(), exp_settings(eid))),
                "experiment_settings": exp_settings(eid), "ba_dir": str(library.ba_dir(eid)) if online else None}
    app.state.experiment_of = experiment      # the composer answers on the experiment page too (web_ask.py)

    @app.post("/api/library/experiments/{eid}/notes")
    def add_note(eid: str, body: NoteBody):
        exp_or_404(eid)
        if not body.text.strip():
            raise HTTPException(400, "empty note")
        return library.log(eid).add("note", text=body.text.strip())

    @app.put("/api/library/experiments/{eid}/sheet")
    def put_sheet(eid: str, body: SheetBody):
        """Write the experiment sheet into the experiment folder (experiment.md, or the sheet it has)."""
        e = exp_or_404(eid)
        name = e.get("sheet") or "experiment.md"
        p = Path(e["path"]) / name
        try:
            p.write_text(body.text)
        except OSError as err:
            raise HTTPException(400, f"cannot write {p}: {err}") from None
        e["sheet"] = name
        library.save()
        library.log(eid).add("sheet", file=name)
        return {"ok": True, "sheet": name}

    @app.put("/api/library/experiments/{eid}/settings")
    def put_exp_settings(eid: str, body: SettingsBody):
        exp_or_404(eid)
        try:
            vals = sett.save(library.ba_dir(eid) / "settings.json", body.values)
        except sett.SettingError as err:
            raise HTTPException(400, str(err)) from None
        library.log(eid).add("settings", values=vals or None)
        return {"values": vals, "settings": sett.effective(sett.merge(lab_settings(), vals))}

    @app.post("/api/library/experiments/{eid}/runs")
    def experiment_run(eid: str, body: ExperimentRunBody):
        """Analyze an experiment where it is: results go to its BenchAnalyst folder. Optionally follow
        a saved workflow (guided: the agent follows it; replay: flow without the model)."""
        e = exp_or_404(eid)
        data = Path(e["path"])
        if not data.is_dir():
            raise HTTPException(409, "the experiment folder is not reachable (is the share mounted?)")
        wf = None
        if body.workflow:
            try:
                wf = workflows.get(body.workflow, shared_workflow_dirs())
            except wf_mod.WorkflowError as err:
                raise HTTPException(404, str(err)) from None
        # who runs it (the experiment page's switch): auto (the AI decides everything, no checkpoints or questions),
        # assisted (the AI stops at the checkpoints) or manual (the bench opens on the files, web_manual.py)
        if body.mode == "manual":
            return app.state.manual_for_experiment(eid, body.title)
        exp_auto = None
        if body.mode in ("auto", "assisted"):
            body.checkpoints = body.mode == "assisted"
            if body.mode == "auto":
                # Auto (explore.py): the AI decides everything, no stops, then it explores within its budget
                body.settings = {"agent.ask_questions": False, **body.settings}
                exp_auto = auto_of("auto")
            body.mode = "guided"
        if body.mode not in ("guided", "replay"):
            raise HTTPException(400, "mode must be auto, assisted, manual, guided or replay")
        custom = custom_mod.workflow_steps({"recipe": wf_mod.effective_recipe(wf)}) if wf else []
        if body.mode == "replay" and (wf is None or ("flow" not in wf.get("assays", []) and not custom)):
            raise HTTPException(400, "replay needs a flow workflow or one with custom steps")
        if body.mode == "replay" and wf.get("steps_pending"):
            raise HTTPException(400, "this workflow has no steps yet: run it guided once, then keep that analysis's "
                                     "steps")
        if body.mode == "replay" and custom_mod.unapproved({"recipe": wf_mod.effective_recipe(wf)}, custom_approvals):
            from .web_custom import APPROVAL_NEEDED     # the app shows the code and asks (POST approvals), then retries
            todo = custom_mod.unapproved({"recipe": wf_mod.effective_recipe(wf)}, custom_approvals)
            return JSONResponse({"detail": f"{APPROVAL_NEEDED}: {', '.join(s['name'] for s in todo)}",
                                 "needs_approval": todo}, status_code=409)
        if wf is None or body.mode == "guided":
            if not e.get("sheet") and not (wf and wf.get("sheet_template")):
                raise HTTPException(400, "add an experiment sheet first (what was done, samples, what to report)")
            if not e.get("sheet") and wf and wf.get("sheet_template"):
                (data / "experiment.md").write_text(wf["sheet_template"])
                e["sheet"] = "experiment.md"
                library.save()
        try:
            run_settings = sett.clean(body.settings)
        except sett.SettingError as err:
            raise HTTPException(400, str(err)) from None
        data = library.run_data_dir(eid)       # its own files only, when other experiments are nested in it
        job = start_job(data, body.title or e["name"], job_cfg(body.base_url, body.model),
                        out_dir=library.ba_dir(eid) / "runs", experiment=eid, settings=run_settings,
                        workflow=wf, mode=body.mode if wf else "agent", overrides=body.overrides,
                        extra_instructions=assay_hint(e), checkpoints=body.checkpoints,
                        allow_env_change=body.allow_env_change, auto=exp_auto)
        return {"id": job.id, "out_dir": str(job.out_dir)}

    @app.get("/api/library/experiments/{eid}/log")
    def experiment_log(eid: str):
        exp_or_404(eid)
        lg = library.log(eid)
        return {"events": lg.events(), "markdown": lg.md.read_text() if lg.md.exists() else ""}

    # ------------------------------------------------------------ projects
    # A project is a folder the scientist gives BenchAnalyst (a library root): it is scanned, every experiment folder
    # in it is identified from its contents (detect.py), and its analyses are run and followed from one page.
    def assay_hint(e):
        from .detect import ASSAY_LABEL
        a = e.get("assay_override") or (e.get("detected") or {}).get("assay")
        if not a:
            return ""
        if a == "other":                       # the scientist said none of the assays fits (the assay picker)
            return ("\n\nThe scientist says this experiment is none of the assays BioAnalyst has tools for: plan "
                    "from the sheet, and use a custom step where no tool fits.\n")
        how = "confirmed by the scientist" if e.get("assay_override") else \
            f"identified from the files, {(e.get('detected') or {}).get('confidence')} confidence"
        return f"\n\nThis experiment is {ASSAY_LABEL.get(a, a)} ({how}). Use the tools for that assay.\n"

    def latest_run(eid):
        for rid in library.runs(eid):
            link = home / "runs" / rid
            if link.exists():
                return run_summary(link)
        return None

    def project_summary(r):
        exps = library.experiments(r["id"])
        by, analyzed, attention, running = {}, 0, 0, 0
        for e in exps:
            a = (e.get("assays") or ["unknown"])[0]
            by[a] = by.get(a, 0) + 1
            lr = latest_run(e["id"])
            if lr:
                analyzed += lr["status"] == "finished"
                running += lr["status"] in ("running", "queued")
                attention += bool(lr.get("waiting_for_answer") or lr.get("n_blocking"))
        return {**r, "n_experiments": len(exps), "by_assay": by, "analyzed": analyzed, "running": running,
                "attention": attention, "queued": len(queues.get(r["id"], []))}

    queues: dict[str, list] = {}

    queue_auto: dict = {}             # project -> the Auto mode budget its queued analyses run with (None: assisted)

    def run_queue(rid, cfg_one):
        """Start the queued experiments of a project one at a time (each waits for the one before, including the
        time it waits for the scientist's reviews)."""
        while queues.get(rid):
            eid = queues[rid].pop(0)
            try:
                e = library.get(eid)
            except KeyError:
                continue
            data = Path(e["path"])
            if not data.is_dir() or not e.get("sheet"):
                continue
            job = start_job(library.run_data_dir(eid), e["name"], cfg_one, out_dir=library.ba_dir(eid) / "runs",
                            experiment=eid,
                            extra_instructions=assay_hint(e), auto=queue_auto.get(rid))
            while job.status in ("queued", "running"):
                time.sleep(2)

    @app.get("/api/projects")
    def projects():
        from .library import suggestions
        roots = library.roots()
        return {"projects": [project_summary(r) for r in roots], "suggestions": [] if roots else suggestions()}

    @app.post("/api/projects")
    def new_project(body: ProjectBody):
        try:
            r = library.add_root(body.path, body.name)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        if body.description:
            library.update_root(r["id"], description=body.description)
        library.scan(r["id"])
        return project_summary(next(x for x in library.roots() if x["id"] == r["id"]))

    @app.put("/api/projects/{rid}")
    def edit_project(rid: str, body: ProjectEditBody):
        try:
            library.update_root(rid, body.name, body.description)
        except KeyError:
            raise HTTPException(404, "no such project") from None
        return {"ok": True}

    @app.post("/api/projects/{rid}/scan")
    def scan_project(rid: str):
        return library.scan(rid)

    @app.get("/api/projects/{rid}")
    def project(rid: str):
        r = next((x for x in library.roots() if x["id"] == rid), None)
        if r is None:
            raise HTTPException(404, "no such project")
        rows = []
        events = []
        for e in library.experiments(rid):
            lr = latest_run(e["id"])
            d = e.get("detected") or {}
            rows.append({"id": e["id"], "name": e["name"], "relpath": e["relpath"], "missing": e.get("missing"),
                         "assay": (e.get("assays") or [None])[0], "override": e.get("assay_override"),
                         "detected": {k: d.get(k) for k in ("assay", "label", "confidence", "evidence", "issues",
                                                            "n_samples")},
                         "sheet": e.get("sheet"), "n_data_files": e.get("n_data_files"), "modified": e.get("modified"),
                         "n_runs": e.get("n_runs"), "latest": lr, "queued": e["id"] in queues.get(rid, [])})
            if e.get("ba_dir") and r["online"]:
                for ev in library.log(e["id"]).events()[-30:]:
                    events.append({**ev, "experiment": e["name"], "experiment_id": e["id"]})
        events.sort(key=lambda ev: -ev["t"])
        return {"project": project_summary(r), "experiments": rows, "activity": events[:80]}

    @app.post("/api/projects/{rid}/analyze")
    def analyze_project(rid: str, body: AnalyzeAllBody):
        """Queue analyses for a project's experiments (by default the ones with a sheet and no finished analysis)."""
        if not any(x["id"] == rid for x in library.roots()):
            raise HTTPException(404, "no such project")
        todo = body.experiments
        if not todo:
            todo = [e["id"] for e in library.experiments(rid)
                    if e.get("sheet") and not e.get("missing") and not ((latest_run(e["id"]) or {}).get("status") == "finished")]
        skipped = [eid for eid in todo if not library.get(eid).get("sheet")]
        todo = [eid for eid in todo if eid not in skipped and eid not in queues.get(rid, [])]
        start = not queues.get(rid)
        queues.setdefault(rid, []).extend(todo)
        queue_auto[rid] = auto_of(body.mode, body.explore_turns, body.explore_minutes)
        if start and todo:
            threading.Thread(target=run_queue, args=(rid, job_cfg(body.base_url, body.model)), daemon=True).start()
        return {"queued": todo, "skipped_no_sheet": skipped}

    def project_fig_dir(r):
        """Project figures go next to the data (<project>/BenchAnalyst/figures) when the folder is writable."""
        d = Path(r["path"]) / "BenchAnalyst" / "figures"
        try:
            d.mkdir(parents=True, exist_ok=True)
            return d
        except OSError:
            d = home / "projects" / r["id"] / "figures"
            d.mkdir(parents=True, exist_ok=True)
            return d

    @app.post("/api/projects/{rid}/figure")
    def project_figure(rid: str, body: ProjectFigureBody):
        """A figure across the project's analyses: chosen panels of several runs, lettered, with one legend."""
        from . import figures as fig_mod
        r = next((x for x in library.roots() if x["id"] == rid), None)
        if r is None:
            raise HTTPException(404, "no such project")
        if not body.items:
            raise HTTPException(400, "choose at least one panel")
        name = re.sub(r"[^A-Za-z0-9_.-]+", "_", body.name).strip("._") or "figure"
        width = fig_mod.JOURNAL_WIDTHS.get(body.journal) or 174
        cols = max(1, min(int(body.cols), 4))
        fdir = project_fig_dir(r)
        drawn, items = {}, []
        for it in body.items:
            j = job_or_404(str(it.get("run", "")))
            pj = j.out_dir / fig_mod.OUT / "panels.json"
            meta = json.loads(pj.read_text()) if pj.exists() else fig_mod.build(j.out_dir)
            p = next((x for x in meta["panels"] if x["id"] == it.get("panel")), None)
            if p is None:
                raise HTTPException(400, f"run {j.id} has no panel {it.get('panel')!r}")
            if j.id not in drawn:                # each analysis's panels redrawn at the column width, its own style
                drawn[j.id] = fdir / ".panels" / name / j.id
                fig_mod.draw_for_composite(j.out_dir, drawn[j.id], width, cols)
            items.append({"dir": j.out_dir, "files_dir": drawn[j.id], "id": p["id"], "title": p["title"],
                          "legend": p["legend"], "source": j.title})
        try:
            res = fig_mod.compose(items, fdir, name, cols, width, body.font_size, body.title or None)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        res["urls"] = {k: f"/api/projects/{rid}/figure-files/{v}" for k, v in res["files"].items()}
        return res

    @app.get("/api/projects/{rid}/figures")
    def project_figures(rid: str):
        r = next((x for x in library.roots() if x["id"] == rid), None)
        if r is None:
            raise HTTPException(404, "no such project")
        d = project_fig_dir(r)
        return {"figures": sorted(p.stem for p in d.glob("*.svg")), "dir": str(d)}

    @app.get("/api/projects/{rid}/figure-files/{fname}")
    def project_figure_file(rid: str, fname: str):
        r = next((x for x in library.roots() if x["id"] == rid), None)
        if r is None or "/" in fname or fname.startswith("."):
            raise HTTPException(404)
        p = project_fig_dir(r) / fname
        if not p.is_file():
            raise HTTPException(404)
        return FileResponse(p)

    @app.put("/api/library/experiments/{eid}/assay")
    def set_assay(eid: str, body: AssayBody):
        exp_or_404(eid)
        try:
            e = library.set_assay(eid, body.assay)
        except ValueError as err:
            raise HTTPException(400, str(err)) from None
        library.log(eid).add("settings", values={"assay": body.assay or "as detected"})
        return {"assays": e["assays"], "override": e.get("assay_override")}

    @app.post("/api/library/experiments/{eid}/draft-sheet")
    def use_draft_sheet(eid: str):
        """Write the detected draft as experiment.md (only when the folder has no sheet yet)."""
        e = exp_or_404(eid)
        if e.get("sheet"):
            raise HTTPException(409, f"the experiment already has a sheet ({e['sheet']})")
        draft = (e.get("detected") or {}).get("draft_sheet")
        if not draft:
            raise HTTPException(409, "no draft for this experiment (scan the project again)")
        return put_sheet(eid, SheetBody(text=draft))

    # ----------------------------------------------------------- settings
    @app.get("/api/settings")
    def get_settings(experiment: str | None = None):
        vals = sett.merge(lab_settings(), exp_settings(experiment) if experiment else {})
        return {"settings": sett.effective(vals), "lab": lab_settings()}

    @app.put("/api/settings")
    def put_settings(body: SettingsBody):
        try:
            vals = sett.save(home / "settings.json", body.values)
        except sett.SettingError as err:
            raise HTTPException(400, str(err)) from None
        return {"lab": vals, "settings": sett.effective(vals)}

    # ---------------------------------------------------------- workflows and their editor (web_workflows.py)
    from . import web_workflows
    web_workflows.register(app, home=home, workflows=workflows, shared_workflow_dirs=shared_workflow_dirs,
                           library=library, job_or_404=job_or_404, final_figures=final_figures,
                           inherit_figure_edits=inherit_figure_edits)
    from . import web_gallery                  # workflow packages (.bawf) and the community gallery
    web_gallery.register(app, home=home, workflows=workflows, shared_workflow_dirs=shared_workflow_dirs)

    from . import flowboard                    # the flow working board and its dry run (flowboard.py)
    flowboard.register(app, job_or_404=job_or_404)
    from . import web_notebook                 # the notebook: an analysis as code cells (notebook.js, kernel.py)
    web_notebook.register(app, job_or_404=job_or_404)
    from . import web_qpcr                     # the qPCR well table (qpcrtable.js)
    web_qpcr.register(app, job_or_404=job_or_404)
    from . import web_custom                   # custom analysis steps: code view, approvals for replay
    web_custom.register(app, home=home, job_or_404=job_or_404, workflows=workflows,
                        shared_workflow_dirs=shared_workflow_dirs, library=library)
    from . import scrnaboard                   # the scRNA working board and its previews (scrnaboard.py)
    scrnaboard.register(app, job_or_404=job_or_404)
    from . import web_public                   # public databases and paper reproduction (connectors/, reproduce.py)
    web_public.register(app, home=home, library=library, start_job=start_job, job_or_404=job_or_404, cfg=cfg)
    from . import web_biomanager               # the lab's BioManager: its experiments in, results back as proposals
    web_biomanager.register(app, home=home, library=library, job_or_404=job_or_404)

    p2 = _phase2_routes(app, home=home, cfg=cfg, jobs=jobs, library=library, pindex=pindex, run_dir=run_dir,
                        job_or_404=job_or_404, start_job=start_job, job_cfg=job_cfg, chat=chat,
                        new_version_target=_new_version_target, final_figures=final_figures,
                        check_endpoint=check_endpoint, inherit_figure_edits=inherit_figure_edits,
                        edit_step_delay=edit_step_delay)
    # the Labeling sheet with its assistant, and the start sheet of a new analysis (redesign 3C, 4A)
    from . import web_setup
    web_setup.labeling_routes(app, cfg=cfg, client=client, p2=p2, pindex=pindex, job_or_404=job_or_404)
    web_setup.start_routes(app, home=home, cfg=cfg, start_job=start_job, job_cfg=job_cfg, workflows=workflows,
                           shared_workflow_dirs=shared_workflow_dirs)
    from .web_redesign import register as redesign_routes      # finding cards (Results) and the Settings layout
    redesign_routes(app, job_or_404=job_or_404, final_figures=final_figures, client=client, cfg=cfg)
    from . import web_environment               # the environment record: Settings › About, a run's record, confirm
    web_environment.register(app, home=home, job_or_404=job_or_404)
    from . import web_attachments, web_preview  # the composer's attachments; the Raw data stage's file previews
    web_attachments.register(app, job_or_404=job_or_404)
    web_preview.register(app, job_or_404=job_or_404, library=library)
    from . import web_envcard, web_experiment   # the experiment page's overview and previews; the environment card
    web_experiment.register(app, library=library)
    web_envcard.register(app, home=home, job_or_404=job_or_404)
    from . import web_bench                     # the analysis bench: steps, dry runs, suggestions (bench.py)
    web_bench.register(app, cfg=cfg, client=client, job_or_404=job_or_404, start_job=start_job,
                       new_version_target=_new_version_target, final_figures=final_figures)
    from . import web_viewer3d                  # the 3-D viewer, the + / - marks and the movies (viewer3d.py, marks.py)
    web_viewer3d.register(app, job_or_404=job_or_404, start_job=start_job, new_version_target=_new_version_target,
                          library=library)
    from . import web_manual                    # analyses built by hand, who decides, hand-over (manual.py)
    web_manual.register(app, home=home, cfg=cfg, client=client, jobs=jobs, job_or_404=job_or_404, run_dir=run_dir,
                        job_cfg=job_cfg, new_version_target=_new_version_target, p2=p2, library=library,
                        lab_settings=lab_settings, exp_settings=exp_settings, kb=kb)
    from . import web_ask                       # the composer's questions on every stage, the live thinking strip
    web_ask.register(app, cfg=cfg, client=client, jobs=jobs, job_or_404=job_or_404, library=library, pindex=pindex)
    from . import web_keep                      # "Use this next time?", kept choices, the composer's "always ..."
    web_keep.register(app, home=home, cfg=cfg, client=client, job_or_404=job_or_404, jobs=jobs, workflows=workflows,
                      shared_workflow_dirs=shared_workflow_dirs, library=library, pindex=pindex,
                      final_figures=final_figures, inherit_figure_edits=inherit_figure_edits)
    from . import web_audit                     # the run audit: PASS / REVIEW / FAIL on the run and Results pages
    web_audit.register(app, job_or_404=job_or_404, jobs=jobs)

    if ui.is_dir():
        from fastapi.staticfiles import StaticFiles
        app.mount("/app", StaticFiles(directory=ui, html=True), name="app")

    return app


def _phase2_routes(app, *, home, cfg, jobs, library, pindex, run_dir, job_or_404, start_job, job_cfg, chat,
                   new_version_target, final_figures, check_endpoint, edit_step_delay, inherit_figure_edits):
    """The stages, versions, composer and model picker of the redesigned analysis page (REDESIGN §3-4)."""
    from . import edits as edits_mod
    from . import figedits, figspec
    from . import figures as fig_mod
    from . import stages as stages_mod
    from . import stats as stats_mod
    from . import versions as versions_mod
    from .projects import run_assay
    from .tools_checkpoints import clean_labels

    vers = versions_mod.Versions(home, library)
    pending_runs: set = set()          # runs an edit in progress will give a version itself
    delay = float(edit_step_delay or 0)

    def analysis_or_404(key):
        a = next((x for x in pindex.analyses() if x["key"] == key), None)
        if a is None:
            raise HTTPException(404, "no such analysis")
        return a

    def adir(a):
        return vers.sync(a, lambda r: home / "runs" / r, skip=pending_runs)

    def current_version(a):
        d = adir(a)
        n = vers.current(d)
        return d, (vers.get(d, n) if n else None)

    # ------------------------------------------------------------ run-level stage content
    def labels_for_run(jid):
        """The labels shown for a run: its analysis's current version's when that version is on this run (a Labeling
        edit not yet re-run), else what the run itself used."""
        a = pindex.analysis_of_run(jid)
        if a is not None:
            d, v = current_version(a)
            if v and v.get("run") == jid and v.get("labels"):
                return v["labels"], v
        return versions_mod.labels_from_run(run_dir(jid)), None

    @app.get("/api/runs/{jid}/results")
    def run_results(jid: str):
        """Results stage: the key finding, per-sample cards in the figure colours, statistics, callouts."""
        j = job_or_404(jid)
        if (j.out_dir / "artifacts.json").exists():
            inherit_figure_edits(jid)                # the cards keep the colours the figures were given
        labels, v = labels_for_run(jid)
        style = ((v or {}).get("figure") or {}).get("style") or None
        out = stages_mod.results_summary(j.out_dir, labels, style)
        out["stale"] = (v or {}).get("stale") or []
        return out

    @app.get("/api/runs/{jid}/step-cards")
    def run_step_cards(jid: str):
        j = job_or_404(jid)
        plan = versions_mod._read(j.out_dir / "plan.json")
        labels, _ = labels_for_run(jid)
        return {"steps": stages_mod.step_cards(j.out_dir), "plan": plan,
                "statistics": stats_mod.choose_design(labels, override=((plan or {}).get("statistics") or {}).get(
                    "design") if (plan or {}).get("statistics", {}).get("overridden") else None),
                "designs": stats_mod.DESIGN_TESTS}

    @app.get("/api/runs/{jid}/preview")
    def run_preview(jid: str):
        """Raw data stage: a preview that fits the assay (plate map, Ct table; flow uses the file list)."""
        j = job_or_404(jid)
        meta = versions_mod._read(j.out_dir / "meta.json", {}) or {}
        rec = versions_mod._read(j.out_dir / "job.json", {}) or {}
        data = meta.get("data_dir") or rec.get("data_dir") or (str(j.data_dir) if j.data_dir else None)
        assay = run_assay(j.out_dir)
        if assay is None and data and Path(data).is_dir():
            from .detect import sniff
            for f in sorted(Path(data).iterdir()):
                s = sniff(f) if f.is_file() else None
                if s and s.get("assay"):
                    assay = s["assay"]
                    break
        return {"assay": assay, **stages_mod.preview(data, assay)}

    @app.get("/api/runs/{jid}/labels")
    def run_labels(jid: str):
        """Labeling stage: the sample table (agent pre-fill, or the confirmed labels) and the test it calls for."""
        j = job_or_404(jid)
        review = j.review_request if (j.review_request or {}).get("kind") == "labels_sheet" else None
        if review:
            labels, src = review["samples"], "proposed"
        else:
            labels, v = labels_for_run(jid)
            src = "version" if v else ("confirmed" if (j.out_dir / "labels.json").exists() else "recorded")
        meta = versions_mod._read(j.out_dir / "meta.json", {}) or {}
        data = meta.get("data_dir") or (versions_mod._read(j.out_dir / "job.json", {}) or {}).get("data_dir")
        plate = stages_mod.plate_map(data) if data and Path(data).is_dir() and run_assay(j.out_dir) in (
            "elisa", "platereader", None) else None
        return {"labels": labels, "source": src, "statistics": stats_mod.choose_design(labels),
                "controls": list(stats_mod.CONTROL_ROLES), "plate": plate, "waiting": bool(review)}

    # ------------------------------------------------------------ versions and history (§4.4)
    @app.get("/api/analyses/{key}/versions")
    def analysis_versions(key: str):
        a = analysis_or_404(key)
        d = adir(a)
        out = vers.listing(d)
        cur = next((v for v in out["versions"] if v["is_current"]), None)
        return {**out, "key": key, "name": a["name"], "run": (cur or {}).get("run"), "folder": str(d)}

    @app.get("/api/analyses/{key}/versions/{n}")
    def analysis_version(key: str, n: int):
        d = adir(analysis_or_404(key))
        try:
            return vers.get(d, n)
        except KeyError:
            raise HTTPException(404, "no such version") from None

    @app.post("/api/analyses/{key}/undo")
    def analysis_undo(key: str):
        a = analysis_or_404(key)
        d = adir(a)
        cur = vers.current(d)
        try:
            n = vers.undo(d)
        except ValueError as e:
            raise HTTPException(409, str(e)) from None
        v = vers.get(d, n)
        vers.add_turn(d, kind="undo", words=None, summary=f"Undid version {cur}: back to version {n}.",
                      version=n, changes=[])
        return {"current": n, "run": v["run"]}

    @app.post("/api/analyses/{key}/restore")
    def analysis_restore(key: str, body: RestoreBody):
        a = analysis_or_404(key)
        d = adir(a)
        try:
            vers.restore(d, body.n)
        except KeyError:
            raise HTTPException(404, "no such version") from None
        v = vers.get(d, body.n)
        vers.add_turn(d, kind="restore", words=None, summary=f"Restored version {body.n}.", version=body.n, changes=[])
        return {"current": body.n, "run": v["run"]}

    @app.get("/api/analyses/{key}/history")
    def analysis_history(key: str):
        a = analysis_or_404(key)
        d = adir(a)
        return {"turns": vers.history(d), "current": vers.current(d), "versions": vers.listing(d)["versions"]}

    @app.get("/api/analyses/{key}/files/{n}/{path:path}")
    def analysis_file(key: str, n: int, path: str):
        d = adir(analysis_or_404(key))
        base = vers.version_dir(d, n).resolve()
        p = (base / path).resolve()
        if base not in p.parents or not p.is_file():
            raise HTTPException(404)
        return FileResponse(p)

    def render_version(key, d, n):
        """Draw a version's figures: the run's panels in the version's style (when it has one) and its chat panels."""
        v = vers.get(d, n)
        rd = run_dir(v["run"])
        spec = v.get("figure") or {"style": {}, "panels": []}
        vd = vers.version_dir(d, n)
        if spec.get("style") and (rd / "artifacts.json").exists():
            fig_mod.build(rd, spec["style"], draw_to=vd / "figures")
        panels = []
        for p in spec.get("panels") or []:
            p = {k: x for k, x in p.items() if k in figspec.PANEL_FIELDS}
            res = figspec.render_panel(p, rd, vd / "panels", style=spec.get("style") or None)
            panels.append({**p, "files": res["files"], "legend": res["legend"]})
        vers.set_figure(d, n, {**spec, "panels": panels, "drawn": True, "edits_stamp": figedits.stamp(rd)})
        return panels

    @app.get("/api/analyses/{key}/figure")
    def analysis_figure(key: str, n: int | None = None):
        """The figure panel (§2.4) for a version: the main results panel and the panels made from chat."""
        a = analysis_or_404(key)
        d = adir(a)
        n = n or vers.current(d)
        if not n:
            raise HTTPException(409, "no version yet")
        v = vers.get(d, n)
        spec = v.get("figure") or {}
        edited = spec.get("drawn") and spec.get("edits_stamp", 0) != figedits.stamp(run_dir(v["run"]))
        if (spec.get("panels") or spec.get("style")) and (not spec.get("drawn") or edited):
            render_version(key, d, n)
            v = vers.get(d, n)
            spec = v.get("figure") or {}
        rd = run_dir(v["run"])
        base_v = f"/api/analyses/{key}/files/{n}/"
        primary, letters = None, []
        if (rd / "artifacts.json").exists():
            if spec.get("style") and (vers.version_dir(d, n) / "figures" / "panels.json").exists():
                m = json.loads((vers.version_dir(d, n) / "figures" / "panels.json").read_text())
                url = lambda f: base_v + "figures/" + f.split("/")[-1]  # noqa: E731
            else:
                try:
                    m = final_figures(v["run"])
                except HTTPException:
                    m = None
                url = lambda f: f"/runs/{v['run']}/files/{f}"  # noqa: E731
            if m:
                by = {p["id"]: p for p in m["panels"]}
                letters = [by[i]["letter"].lower() for i in m["shown"]]
                p = next((by[i] for i in m["shown"] if by[i]["kind"] == "results"), None) or \
                    (by[m["shown"][0]] if m["shown"] else None)
                if p:
                    primary = {"letter": p["letter"].lower(), "title": p["title"], "legend": p["legend"],
                               "url": url(p["files"]["svg"])}
        chat_panels = [{"id": p["id"], "letter": p.get("letter"), "title": p.get("title"), "chart": p.get("chart"),
                        "legend": p.get("legend"), "url": base_v + "panels/" + p["files"]["svg"]}
                       for p in spec.get("panels") or [] if p.get("files")]
        return {"version": n, "run": v["run"], "parent": v.get("parent"), "primary": primary, "panels": chat_panels,
                "letters": letters, "style": spec.get("style") or {}, "check": figure_check(rd, spec, primary)}

    def figure_check(rd, spec, primary):
        st = {**fig_mod.load_style(rd), **(spec.get("style") or {})}
        try:                                         # the colours in use, with the Figures editor's changes
            pc = figedits.palette_check(figspec.sample_colors(rd, spec.get("style") or None)["series"])
        except Exception:  # noqa: BLE001 - an older run without series: judge the palette by name
            pc = {"ok": st.get("palette") == "colorblind", "text": "Palette is not the colour-blind safe default"}
        out = [{"ok": pc["ok"], "text": "Colour-blind safe colours" if pc["ok"] else pc["text"]},
               {"ok": bool(st.get("show_points", True)), "text": "Every data point shown" if st.get("show_points", True)
                else "Individual points are hidden"}]
        rec = versions_mod._read(rd / "recipe.json", {}) or {}
        if not any(len(set((c or {}).values())) for c in (rec.get("conditions") or {}).values()):
            out.append({"ok": False, "text": "n = 1 per sample: no error bars possible"})
        if any(p.get("chart") == "pie" for p in spec.get("panels") or []):
            out.append({"ok": False, "text": "A pie chart is harder to compare than a stacked bar (a suggestion)"})
        return out

    # ------------------------------------------------------------ the composer and live edits (§4.1, §4.3)
    def answer_question(e, d, v):
        e.kind = "question"
        e.begin(["Look up the stored results", "Write the answer"])
        e.step(0, delay=delay)
        meta = job_or_404(v["run"]).meta or {}
        if not meta.get("kb_experiment"):
            text = ("Questions about an analysis are answered from its stored results once it is filed in the lab "
                    "knowledge base, which happens when it finishes.")
            html_ = f"<p>{html.escape(text)}</p>"
        else:
            res = chat(ChatBody(question=e.words, run=v["run"]))
            if isinstance(res, JSONResponse):
                raise RuntimeError(json.loads(res.body).get("error") or "no answer")
            html_ = res.get("answer_cited_html") or res.get("answer_html") or ""
            text = res.get("answer") or ""
        e.step(1, delay=delay)
        first = re.split(r"(?<=[.!?])\s", re.sub(r"\[\[[^\]]+\]\]", "…", text).strip(), maxsplit=1)[0][:240]
        e.result = {"answer_html": html_, "summary": first, "version": None}
        return {"kind": "question", "summary": first, "answer_html": html_, "changes": []}

    def wait_job(jid, e):
        return edits_mod.wait_for(lambda: jobs[jid].status in ("finished", "stopped", "error") and jobs[jid],
                                  timeout=900, stop=e.stop)

    def regate_job(e, d, v, changes, title_note):
        j = job_or_404(v["run"])
        meta0 = json.loads((j.out_dir / "meta.json").read_text())
        exp, target = new_version_target(j)
        job = start_job(Path(meta0["data_dir"]), f"{j.title.split(' (')[0]} ({title_note})", out_dir=target,
                        experiment=exp, settings=meta0.get("settings") or {}, parent=v["run"], mode="regate",
                        regate=(j.out_dir, changes))
        pending_runs.add(job.id)
        try:
            got = wait_job(job.id, e)
        except edits_mod.Stopped:
            vers.mark_stopped(d, job.id)
            pending_runs.discard(job.id)
            raise
        if got.status != "finished":
            pending_runs.discard(job.id)
            raise RuntimeError(got.error or (got.meta or {}).get("reason") or "the new version did not finish")
        return job

    def finish_rerun(d, v, job, e, plan, labels=None, figure=None):
        rd = run_dir(job.id)
        newv = vers.new_version(d, kind="rerun", run=job.id, summary=plan["summary"], changes=plan.get("chips") or [],
                                words=e.words, labels=labels if labels is not None else versions_mod.labels_from_run(rd),
                                pipeline=versions_mod.pipeline_from_run(rd),
                                figure={**(figure or v.get("figure") or {}), "drawn": False}, stale=[])
        pending_runs.discard(job.id)
        return newv

    def run_edit(e):
        a = analysis_or_404(e.key)
        d, v = current_version(a)
        if v is None:
            raise RuntimeError("this analysis has no version to change yet")
        turn = vers.add_turn(d, words=e.words, stage=e.stage, kind="working", version_before=v["n"], edit=e.id)
        e.turn_id = turn["id"]
        try:
            out = _run_edit(e, a, d, v)
        except edits_mod.Stopped:
            vers.update_turn(d, turn["id"], kind="stopped", summary="Stopped · nothing changed", changes=[])
            raise
        except Exception as ex:  # noqa: BLE001
            vers.update_turn(d, turn["id"], kind="error", summary=f"Could not do this: {ex}", changes=[])
            raise
        vers.update_turn(d, turn["id"], **out)

    def _run_edit(e, a, d, v):
        rd = run_dir(v["run"])
        if e.mode == "labels_rerun":
            return labels_rerun(e, d, v)
        if e.mode == "revise":
            plan = {"kind": "revise", "request": e.payload, "summary": "Started a new version with the agent for the "
                    "changed steps.", "chips": [{"stage": "analysis", "label": "Analysis · steps changed (agent)"}],
                    "steps": ["Start a new version with the agent"], "target": {"stage": "analysis"}}
            e.kind, e.target = "revise", plan["target"]
            e.begin(plan["steps"])
            return do_revise(e, d, v, plan)
        kind = e.mode if e.mode in ("question", "change") else edits_mod.classify(e.words)
        if kind == "question":
            return answer_question(e, d, v)
        if not (rd / "artifacts.json").exists() or job_or_404(v["run"]).status in ("running", "queued"):
            raise RuntimeError("this analysis is still running: tell the agent while it works instead")
        store = ArtifactStore.load(rd)
        rec = versions_mod._read(rd / "recipe.json", {}) or {}
        try:
            fm = final_figures(v["run"])
            shown = [p["letter"].lower() for p in fm["panels"] if p["id"] in fm["shown"]]
        except HTTPException:
            shown = []
        ctx = {"run_dir": rd, "catalog": figspec.catalog(rd), "recipe": rec, "store": store,
               "excluded": set(rec.get("excluded") or {}), "figure": v.get("figure") or {}, "shown_letters": shown}
        plan = edits_mod.interpret(e.words, ctx)
        e.kind, e.target = plan["kind"], plan.get("target")
        e.begin(plan["steps"])
        handler = {"figure_style": do_style, "figure_panel": do_panel, "panel_chart": do_panel_chart,
                   "threshold": do_threshold, "propose_step": do_propose, "revise": do_revise}[plan["kind"]]
        newv = handler(e, d, v, plan)
        if isinstance(newv, dict) and newv.get("kind") in ("change", "proposal_declined"):
            return newv
        e.result = {"version": newv["n"] if newv else None, "run": (newv or v)["run"], "summary": plan["summary"],
                    "chips": plan.get("chips") or [], "suggest": plan.get("suggest"), "target": plan.get("target")}
        return {"kind": "change", "summary": plan["summary"], "changes": plan.get("chips") or [],
                "version": newv["n"] if newv else None, "suggest": plan.get("suggest"), "target": plan.get("target"),
                "run": (newv or v)["run"]}

    def do_style(e, d, v, plan):
        e.step(0, delay=delay)
        spec = dict(v.get("figure") or {})
        spec["style"] = {**(spec.get("style") or {}), **plan["style"]}
        spec["drawn"] = False
        e.step(1, delay=delay)
        newv = vers.new_version(d, kind="figure", summary=plan["summary"], changes=plan["chips"], words=e.words,
                                figure=spec)
        render_version(e.key, d, newv["n"])
        e.step(2, delay=delay)
        e.step(3, delay=delay)
        return newv

    def do_panel(e, d, v, plan, base=None):
        e.step(0, delay=delay)
        spec = dict(v.get("figure") or {})
        panel = dict(plan["panel"])
        panel["from_turn"] = e.turn_id
        e.step(1, delay=delay * 2)
        newv = vers.new_version(d, kind="figure", summary=plan["summary"], changes=plan["chips"], words=e.words,
                                figure={**spec, "panels": [*(spec.get("panels") or []), panel], "drawn": False},
                                **({"run": base} if base else {}))
        render_version(e.key, d, newv["n"])
        e.step(2, delay=delay)
        e.step(3, delay=delay)
        return newv

    def do_panel_chart(e, d, v, plan):
        e.step(0, delay=delay)
        spec = dict(v.get("figure") or {})
        panels = [({**p, "chart": plan["chart"]} if p["id"] == plan["panel"] else p) for p in spec.get("panels") or []]
        e.step(1, delay=delay * 2)
        newv = vers.new_version(d, kind="figure", summary=plan["summary"], changes=plan["chips"], words=e.words,
                                figure={**spec, "panels": panels, "drawn": False})
        render_version(e.key, d, newv["n"])
        e.step(2, delay=delay)
        e.step(3, delay=delay)
        return newv

    def do_threshold(e, d, v, plan):
        e.step(0, delay=delay)
        job = regate_job(e, d, v, plan["changes"], "cut changed")
        e.step(1, delay=delay)
        e.step(2, delay=delay)
        return finish_rerun(d, v, job, e, plan)

    def do_propose(e, d, v, plan):
        for i in range(len(plan["steps"])):
            e.step(i, delay=delay)
        e.proposal = plan["proposal"]
        e.status = "waiting"
        vers.update_turn(d, e.turn_id, kind="proposal", summary=plan["summary"], changes=plan["chips"],
                         proposal=plan["proposal"])
        e.confirm.wait(timeout=ASK_TIMEOUT_S)
        if e.stop.is_set():
            raise edits_mod.Stopped()
        e.status = "running"
        if not e.confirmed:
            e.done()
            e.result = {"summary": "Proposal declined · nothing changed", "version": None}
            return {"kind": "proposal_declined", "summary": "Proposal declined · nothing changed", "changes": []}
        letter = plan["panel"]["letter"]
        e.begin(["Add the step and run the analysis again", "Read stored results", f"Drawing panel {letter} in Figures",
                 "Write the legend", "Run the figure check"])
        e.target = {"stage": "figures", "panel": letter}
        e.step(0, delay=delay)
        if not plan["proposal"].get("calls"):
            return do_revise(e, d, v, {**plan, "request": f"{plan['proposal']['detail']} Then: {e.words}"})
        job = regate_job(e, d, v, [{"kind": "add_calls", "key": "add_calls:chat", "calls": plan["proposal"]["calls"]}],
                         "step added")
        e.step(1, delay=delay)
        figspec.validate({"panels": [plan["panel"]]}, ArtifactStore.load(run_dir(job.id)))
        plan = {**plan, "summary": f"Added the step ({plan['proposal']['title']}) and panel {letter} from the "
                                   "stored results. Colours match the other panels.",
                "chips": [{"stage": "analysis", "label": f"+ Analysis · {plan['proposal']['title']}"},
                          {"stage": "figures", "label": f"+ Figures · panel {letter}", "new": True}],
                "target": {"stage": "figures", "panel": letter},
                "suggest": edits_mod.suggestion(plan["panel"]["chart"], 3, letter)}
        e.step(2, delay=delay)
        spec = dict(v.get("figure") or {})
        panel = {**plan["panel"], "from_turn": e.turn_id}
        # one version for the whole change: the new run (with the added step) and the new panel drawn from it
        newv = finish_rerun(d, v, job, e, plan, figure={**spec, "panels": [*(spec.get("panels") or []), panel]})
        render_version(e.key, d, newv["n"])
        e.step(3, delay=delay)
        e.step(4, delay=delay)
        e.result = {"version": newv["n"], "run": job.id, "summary": plan["summary"], "chips": plan["chips"],
                    "suggest": plan["suggest"], "target": plan["target"]}
        return {"kind": "change", "summary": plan["summary"], "changes": plan["chips"], "version": newv["n"],
                "suggest": plan["suggest"], "target": plan["target"], "run": job.id}

    def do_revise(e, d, v, plan):
        from . import revise as rev
        j = job_or_404(v["run"])
        if not (j.out_dir / "meta.json").exists():
            raise RuntimeError("this analysis has not finished")
        e.step(0, delay=delay)
        meta0 = json.loads((j.out_dir / "meta.json").read_text())
        exp, target = new_version_target(j)
        job = start_job(Path(meta0["data_dir"]), f"{j.title.split(' (')[0]} (revised)", job_cfg(), out_dir=target,
                        experiment=exp, settings=meta0.get("settings") or {}, parent=v["run"],
                        extra_instructions=rev.revise_instructions(j.out_dir, plan.get("request") or e.words))
        newv = vers.new_version(d, kind="rerun", run=job.id, summary=plan["summary"], changes=plan.get("chips") or [],
                                words=e.words, labels=v.get("labels"), figure={**(v.get("figure") or {}), "drawn": False},
                                stale=[])
        return newv

    def labels_rerun(e, d, v):
        labels = e.payload["labels"]
        choice = e.payload["statistics"]
        e.kind, e.target = "labels", {"stage": "results"}
        e.begin(["Record the new labels", "Re-run the recorded steps" + (f" with the {choice['test']}" if choice.get(
            "design") else ""), "Recompute every result", "Write the new version"])
        e.step(0, delay=delay)
        rd = run_dir(v["run"])
        cat = [c for c in figspec.catalog(rd) if c.get("reported")]
        change = {"kind": "labels", "key": "labels", "samples": labels, "statistics": choice,
                  "value_ids": [cat[0]["key"]] if cat else []}
        e.step(1, delay=delay)
        what = (f"labels changed, {choice['test']}" if choice.get("design") else "labels changed")
        plan = {"summary": f"New version without the model: {what}; every result recomputed.",
                "chips": [{"stage": "label", "label": "Labeling · samples"},
                          {"stage": "results", "label": "Results · statistics" if choice.get("design") else "Results · recomputed"}]}
        job = regate_job(e, d, v, [change], "labels changed")
        e.step(2, delay=delay)
        newv = finish_rerun(d, v, job, e, plan, labels=labels)
        e.step(3, delay=delay)
        e.result = {"version": newv["n"], "run": job.id, "summary": plan["summary"], "chips": plan["chips"],
                    "target": {"stage": "results"}}
        return {"kind": "change", "summary": plan["summary"], "changes": plan["chips"], "version": newv["n"],
                "run": job.id, "target": {"stage": "results"}}

    engine = edits_mod.EditEngine(run_edit)

    def submit(key, words, stage, mode="auto", payload=None):
        e, pos = engine.submit(key, words, stage, mode) if payload is None else _submit_payload(key, words, stage, mode,
                                                                                                payload)
        return {"edit": e.id, "queued": pos}

    def _submit_payload(key, words, stage, mode, payload):
        # the payload must be on the edit before its thread starts
        e = edits_mod.Edit(key, words, stage, mode)
        e.payload = payload
        with engine.lock:
            busy = key in engine.current
            engine.queues[key].append(e)
            pos = len(engine.queues[key]) if busy else 0
            if not busy:
                engine._start_next(key)
        return e, pos

    @app.post("/api/analyses/{key}/turns")
    def analysis_turn(key: str, body: TurnBody):
        """A message from the composer: a question (answered; nothing changes) or a change request (a new version).
        While an edit runs, it waits in the queue."""
        analysis_or_404(key)
        if not body.text.strip():
            raise HTTPException(400, "write a message")
        if body.mode not in ("auto", "question", "change"):
            raise HTTPException(400, "mode must be auto, question or change")
        propose = getattr(app.state, "keep_propose", None)        # "always use Pfaffl": a proposal, nothing changes
        kp = propose(body.text.strip()[:4000]) if propose and body.mode == "auto" else None
        if kp:
            return {"keep": kp, "edit": None, "queued": 0}
        return submit(key, body.text.strip()[:4000], body.stage, body.mode)

    @app.get("/api/analyses/{key}/edit")
    def analysis_edit(key: str):
        return engine.status(key)

    @app.post("/api/analyses/{key}/edit/stop")
    def analysis_edit_stop(key: str):
        if not engine.stop(key):
            raise HTTPException(409, "nothing is running")
        return {"ok": True}

    @app.post("/api/analyses/{key}/edit/confirm")
    def analysis_edit_confirm(key: str, body: ConfirmBody):
        try:
            engine.answer_proposal(key, body.accept)
        except LookupError as e:
            raise HTTPException(409, str(e)) from None
        return {"ok": True}

    @app.put("/api/analyses/{key}/labels")
    def analysis_labels(key: str, body: LabelsBody):
        """Labeling edit on a finished analysis: a new version with the labels (later stages need a re-run), or with
        rerun, a new version without the model that records them and runs the chosen test."""
        a = analysis_or_404(key)
        d, v = current_version(a)
        if v is None:
            raise HTTPException(409, "no version yet")
        try:
            labels = clean_labels(body.labels)
        except Exception as err:  # noqa: BLE001
            raise HTTPException(400, str(err)) from None
        choice = stats_mod.choose_design(labels, override=(body.statistics or {}).get("design"))
        if body.rerun:
            return {**submit(key, "Re-run with the new labels" + (f" ({choice['test']})" if choice.get("design") else ""),
                             "label", "labels_rerun", {"labels": labels, "statistics": choice}), "statistics": choice}
        newv = vers.new_version(d, kind="labels", summary="Changed the sample labels in Labeling.",
                                changes=[{"stage": "label", "label": "Labeling · samples"}], labels=labels,
                                stale=["analysis", "results", "figures"])
        vers.add_turn(d, kind="change", words=None, stage="label", summary="Changed the sample labels in Labeling; "
                      "Analysis, Results and Figures need a re-run.", changes=newv["changes"], version=newv["n"])
        return {"version": newv["n"], "statistics": choice}

    @app.post("/api/analyses/{key}/statistics")
    def analysis_statistics(key: str, body: StatisticsBody):
        """Override the test chosen from the labels: a new version without the model that runs it."""
        a = analysis_or_404(key)
        d, v = current_version(a)
        if v is None:
            raise HTTPException(409, "no version yet")
        if body.design is not None and body.design not in stats_mod.DESIGN_TESTS:
            raise HTTPException(400, f"design must be one of {sorted(stats_mod.DESIGN_TESTS)}")
        labels = v.get("labels") or versions_mod.labels_from_run(run_dir(v["run"]))
        choice = stats_mod.choose_design(labels, override=body.design)
        if not choice.get("design"):
            raise HTTPException(409, choice["sentence"])
        return {**submit(key, f"Use the {choice['test']}", "analysis", "labels_rerun",
                         {"labels": labels, "statistics": choice}), "statistics": choice}

    @app.post("/api/analyses/{key}/plan")
    def analysis_plan(key: str, body: PlanEditBody):
        """Advanced mode on a finished analysis: steps added, removed or reordered are redone by the agent."""
        analysis_or_404(key)
        lines = "\n".join(f"{i}. {s.get('title') or s.get('tool')}: {s.get('param') or ''}"
                          for i, s in enumerate(body.steps, 1))
        req = (body.request or "Redo the analysis with exactly these steps, in this order:") + "\n" + lines
        return submit(key, "Change the steps", "analysis", "revise", req)

    # ------------------------------------------------------------ the model picker (§4.2)
    cache = app.state.provider_cache = {"t": 0, "v": None}

    @app.get("/api/providers")
    def providers(check: bool = False, fresh: bool = False):
        """Local model, Claude Code and Codex with their status; the chosen one. Never an API key."""
        if fresh or check or cache["v"] is None or time.time() - cache["t"] > 30:
            cache["v"] = prov_mod.detect(cfg, (lambda u, m: check_endpoint(u, m)) if check else None)
            cache["t"] = time.time()
        return {"providers": cache["v"], "current": cfg.provider}

    @app.post("/api/providers/{pid}/sign-in")
    def provider_sign_in(pid: str):
        try:
            prov_mod.sign_in(pid)
        except (ValueError, FileNotFoundError) as e:
            raise HTTPException(400, str(e)) from None
        cache["v"] = None
        return {"ok": True, "note": "The sign-in page opens in your browser; come back here when it says you are "
                                    "signed in."}

    # what the Labeling sheet (web_setup.py) builds on
    from types import SimpleNamespace
    return SimpleNamespace(vers=vers, labels_for_run=labels_for_run, current_version=current_version)


def _chat_out(res):
    return {**res, "answer_html": md_to_html(res.get("answer", ""))}


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>BioAnalyst</title>
<style>
:root { --bg:#fafaf7; --fg:#1d1f21; --muted:#6b6f76; --line:#e3e2dc; --card:#fff; --accent:#2f5d8a; --warn:#9a5b00; --bad:#a32020; }
@media (prefers-color-scheme: dark) { :root { --bg:#16181b; --fg:#e6e6e3; --muted:#9aa0a6; --line:#2c2f34; --card:#1e2125; --accent:#7fb0e0; --warn:#e0a84a; --bad:#ef7b7b; } }
* { box-sizing:border-box } body { margin:0; background:var(--bg); color:var(--fg); font:15px/1.5 system-ui, sans-serif }
header { padding:14px 20px; border-bottom:1px solid var(--line); display:flex; gap:12px; align-items:baseline }
header b { font-size:18px } header span { color:var(--muted); font-size:13px }
main { display:grid; grid-template-columns: 300px 1fr; gap:16px; padding:16px; max-width:1400px; margin:auto }
@media (max-width: 860px) { main { grid-template-columns: 1fr } }
.card { background:var(--card); border:1px solid var(--line); border-radius:8px; padding:14px; margin-bottom:14px }
h2 { font-size:14px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); margin:0 0 10px }
textarea, input[type=text] { width:100%; font:inherit; padding:8px; border:1px solid var(--line); border-radius:6px; background:var(--bg); color:var(--fg) }
button { font:inherit; padding:7px 12px; border-radius:6px; border:1px solid var(--accent); background:var(--accent); color:#fff; cursor:pointer }
.runs a { display:block; padding:6px 8px; border-radius:6px; color:var(--fg); text-decoration:none } .runs a:hover, .runs a.on { background:var(--bg) }
.st { font-size:12px; color:var(--muted) } .err { color:var(--bad) } .warn { color:var(--warn) }
#report table { border-collapse:collapse } #report td, #report th { border:1px solid var(--line); padding:4px 8px }
#steps { font:12px/1.4 ui-monospace, monospace; max-height:260px; overflow:auto; white-space:pre-wrap }
.figs img { max-width:100%; border:1px solid var(--line); border-radius:6px; margin:6px 0 }
.q { border:1px solid var(--warn); }
.msg { margin:8px 0 } .msg .who { font-size:12px; color:var(--muted) }
</style></head><body>
<header><b>BioAnalyst</b><span>local analysis &middot; nothing leaves this machine</span></header>
<main>
<div>
  <div class="card"><h2>New analysis</h2>
    <form id="new"><input type="text" name="title" placeholder="title"><br><br>
    <input type="file" name="files" multiple required><br><br>
    <textarea name="sheet" rows="6" placeholder="Experiment sheet: samples, conditions, panel or plate map, what you want reported"></textarea><br><br>
    <button>Analyze</button></form></div>
  <div class="card runs"><h2>Analyses</h2><div id="runs"></div></div>
  <div class="card"><h2>Conflicts across experiments</h2><div id="conf" class="st">none found</div></div>
</div>
<div>
  <div class="card" id="runcard" hidden>
    <h2 id="runtitle"></h2><div id="runstatus" class="st"></div>
    <div id="question" class="card q" hidden><b id="qtext"></b><br><br><input type="text" id="qans"><br><br><button id="qbtn">Answer</button></div>
    <details><summary class="st">steps</summary><div id="steps"></div></details>
    <div id="report"></div><div class="figs" id="figs"></div><div id="outs" class="st"></div>
  </div>
  <div class="card"><h2 id="chattitle">Ask about the lab's results</h2>
    <div id="chatlog"></div>
    <form id="chat"><textarea name="q" rows="2" placeholder="e.g. Have we measured Mac1+ cells in knockouts before?"></textarea><br><br><button>Ask</button></form></div>
</div></main>
<script>
let cur = null, timer = null;
const $ = s => document.querySelector(s);
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
async function j(u, o) { const r = await fetch(u, o); const d = await r.json(); if (!r.ok) throw new Error(d.detail || d.error || r.status); return d; }
async function loadRuns() {
  const d = await j('/api/runs'); const ids = new Set();
  let h = d.jobs.map(x => { ids.add(x.id); return `<a href="#${x.id}" class="${x.id===cur?'on':''}">${esc(x.title)}<div class="st">${x.status}${x.waiting_for_answer?' &middot; <span class=warn>waiting for you</span>':''}</div></a>`; }).join('');
  h += d.experiments.filter(e => !ids.has(e.run_dir.split('/').pop())).map(e => `<a href="#${esc(e.run_dir.split('/').pop())}">${esc(e.title)}<div class="st">${esc(e.assays)} &middot; ${e.n_results} results</div></a>`).join('');
  $('#runs').innerHTML = h || '<div class="st">none yet</div>';
  const c = await j('/api/conflicts');
  $('#conf').innerHTML = c.length ? c.map(x => `<div class="warn">${esc(x.message)}</div>`).join('') : 'none found';
}
async function show(id) {
  cur = id; const d = await j('/api/runs/' + id);
  $('#runcard').hidden = false; $('#runtitle').textContent = d.title;
  $('#chattitle').textContent = 'Ask about this analysis';
  const m = d.meta || {};
  $('#runstatus').innerHTML = esc(d.status) + (m.wall_s ? ` &middot; ${m.wall_s} s, ${m.turns} turns` : '') + (d.error ? ` <span class=err>${esc(d.error)}</span>` : '');
  $('#question').hidden = !d.question; if (d.question) $('#qtext').textContent = d.question.question;
  $('#steps').textContent = d.steps.map(s => `${s.turn} ${s.tool}${s.error?' (error)':''}: ${s.result}`).join('\\n');
  $('#report').innerHTML = d.report_html || '<p class="st">The report appears here when the analysis finishes.</p>';
  $('#figs').innerHTML = d.figures.map(f => `<img loading="lazy" src="/runs/${id}/files/${f}">`).join('');
  $('#outs').innerHTML = d.outputs.map(o => `<a href="/runs/${id}/files/${o}">${esc(o)}</a>`).join(' &middot; ');
  clearTimeout(timer); if (d.status === 'running' || d.status === 'queued') timer = setTimeout(() => show(id), 3000);
  loadRuns();
}
$('#new').onsubmit = async e => { e.preventDefault(); const d = await j('/api/runs', {method:'POST', body:new FormData(e.target)}); location.hash = d.id; };
$('#qbtn').onclick = async () => { await j(`/api/runs/${cur}/answer`, {method:'POST', headers:{'content-type':'application/json'}, body:JSON.stringify({answer:$('#qans').value})}); $('#qans').value=''; show(cur); };
$('#chat').onsubmit = async e => {
  e.preventDefault(); const q = e.target.q.value.trim(); if (!q) return; e.target.q.value = '';
  $('#chatlog').insertAdjacentHTML('beforeend', `<div class="msg"><div class="who">you</div>${esc(q)}</div>`);
  try { const d = await j('/api/chat', {method:'POST', headers:{'content-type':'application/json'}, body:JSON.stringify({question:q, run: cur && location.hash ? cur : null})});
    $('#chatlog').insertAdjacentHTML('beforeend', `<div class="msg"><div class="who">BioAnalyst</div>${d.answer_html}</div>`);
  } catch (err) { $('#chatlog').insertAdjacentHTML('beforeend', `<div class="msg err">${esc(err.message)}</div>`); }
};
window.onhashchange = () => location.hash.length > 1 ? show(location.hash.slice(1)) : null;
loadRuns(); if (location.hash.length > 1) show(location.hash.slice(1));
</script></body></html>
"""
