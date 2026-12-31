"""The workspace and the tools the agent can call.

The agent has no code execution. It reads the experiment sheet, calls assay
tools that compute and store numbers, and writes outputs from stored
results. Each tool returns JSON the model reads; numbers in it come with the
artifact IDs the report must cite.
"""

import json
import math
import re
import shutil
from pathlib import Path

import numpy as np
import pandas as pd

from . import report as report_mod
from . import verifier
from .artifacts import ArtifactStore, clean_id_part
from .assays import elisa as elisa_mod
from .assays.flow import ROOT, FlowError, FlowSession
from .findings import FindingLog

TEXT_SUFFIXES = {".md", ".txt", ".csv", ".tsv", ".yaml", ".yml", ".json"}
MAX_READ_CHARS = 6000
MAX_RESULT_CHARS = 12000


class ToolError(ValueError):
    pass


class Workspace:
    def __init__(self, data_dir, out_dir):
        self.data_dir = Path(data_dir).resolve()
        self.out_dir = Path(out_dir).resolve()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.store = ArtifactStore(self.out_dir)
        self.findings = FindingLog()
        self.flow: FlowSession | None = None
        self.plates: dict[str, elisa_mod.ElisaPlate] = {}
        self.plate_inputs: dict[str, dict] = {}
        # other assay sessions (scrna, ihc, ...), keyed by assay name. A session may
        # define recipe() -> dict (saved to recipe.json) and verify(ws) -> [Finding].
        self.assays: dict[str, object] = {}
        self.conditions: dict[str, dict] = {}     # sample -> {genotype, treatment, timepoint, subject, ...}
        self.questions: list[dict] = []           # ask_user questions and their answers
        self.ask_handler = None                   # callable(question) -> answer or None (batch mode)
        self.excluded: dict[str, str] = {}
        self.metric_results: dict[str, dict] = {}
        self.assignment_info = None
        self.outputs: list[str] = []
        self.sheet_text = ""
        self.finished_report = None
        self.finish_attempts = 0
        self.seen_numbers: set[str] = set()   # every number token shown to the model in a tool result
        self.critic = None            # callable(ws, report) -> [issues], set by the agent
        self.critic_issues = None     # issues from the one critic round
        self.ablate: set[str] = set()  # evaluation ablations (ABLATIONS), set by the agent config
        self.settings: dict = {}      # settings the user pinned (settings.py), enforced in execute()
        self.review_handler = None    # callable(request dict) -> response dict, or None (batch mode)
        self.inbox = None             # callable() -> [str]: messages the scientist sent while the agent works
        self.steering: list[dict] = []  # those messages, with the turn they reached the agent
        self.reviews: list[dict] = [] # review checkpoints and the user's decisions (tools_review.py)
        self.event_log = None         # callable(kind, **fields): the experiment log (explog.py), or None
        self.checkpoint = None        # tools_checkpoints.CheckpointState in interactive runs with checkpoints
        self.reruns: dict[str, dict] = {}   # finding key -> its suggested re-run (_track_reruns), v1.6
        self.rerun_refused: set[str] = set()   # keys whose acknowledgment was refused once for the re-run
        self.custom_steps: list[dict] = []   # custom analysis steps stored so far (custom_step.py), for the recipe
        self.custom_state = None             # their per-analysis review state (custom_step.CustomState)
        # who decided each step (whodecides.py), for the recipe: only analyses built or decided by hand fill it (a
        # manual step, a hand-over, a decide card); batch and AI runs leave it empty and their recipe as it was
        self.actors: list[dict] = []
        # the environment this run started in (environment.py); written to environment.json with meta.json
        from . import environment as env_mod
        self.environment = env_mod.register_workspace(self)

    # paths
    def data_path(self, name) -> Path:
        p = (self.data_dir / name).resolve()
        if self.data_dir not in p.parents and p != self.data_dir:
            raise ToolError(f"{name} is outside the data directory")
        if not p.exists():
            raise ToolError(f"no file {name}; files are {self.file_names()}")
        return p

    def out_path(self, name) -> Path:
        name = Path(name).name
        if not name or name.startswith("."):
            raise ToolError("give a plain file name")
        return self.out_dir / name

    def file_names(self):
        # the folder's own data files: never BenchAnalyst's own folder (earlier analyses' outputs) or hidden folders
        from .datafiles import data_files
        return [str(p.relative_to(self.data_dir)) for p in data_files(self.data_dir)]

    def save_state(self):
        (self.out_dir / "findings.json").write_text(json.dumps(self.findings.to_list(), indent=1, default=str))
        rec = {"flow": self.flow.recipe() if self.flow is not None else None,
               "plates": self.plate_inputs, "excluded": self.excluded,
               "assays": {k: v.recipe() for k, v in self.assays.items() if hasattr(v, "recipe")},
               "conditions": self.conditions}
        if self.custom_steps:              # custom steps with their code (custom_step.recipe_entry); replayed last
            rec["custom_steps"] = self.custom_steps
        if self.__dict__.get("study_calls"):   # study tool calls (compare_groups, ...), replayed (study_replay.py)
            rec["study"] = self.study_calls
        if getattr(self, "actors", None):  # who decided each step (whodecides.py); absent for batch and AI runs
            from .whodecides import recipe_actors
            rec["actors"] = recipe_actors(self.actors)
        (self.out_dir / "recipe.json").write_text(json.dumps(rec, indent=1, default=str))


# ---------------------------------------------------------------- registry
TOOLS = {}


def tool(description, properties=None, required=()):
    def wrap(fn):
        TOOLS[fn.__name__] = {
            "fn": fn,
            "schema": {"type": "function", "function": {
                "name": fn.__name__, "description": description,
                "parameters": {"type": "object", "properties": properties or {},
                               "required": list(required)}}},
        }
        return fn
    return wrap


def _decode_json_args(name, args):
    """A list or object argument that arrived as its JSON text (some tool-call parsers pass values of parameters
    without a declared type as strings) is read back; anything else is left as it is."""
    props = ((TOOLS.get(name) or {}).get("schema", {}).get("function", {}).get("parameters", {}) or {}).get("properties", {})
    out = dict(args)
    for k, v in args.items():
        if not isinstance(v, str) or k not in props:
            continue
        typ = props[k].get("type")
        types = set(typ) if isinstance(typ, list) else {typ}
        if (types & {"array", "object"} or typ is None) and v.strip()[:1] in "[{":
            try:
                parsed = json.loads(v)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, (list, dict)):
                out[k] = parsed
    return out


ABLATIONS = {"no_verifier", "no_citation_check", "fixed_defaults"}
ABLATION_HIDDEN_TOOLS = {"no_verifier": {"verify", "acknowledge"}}


# tools offered only when a person is there to answer (the desktop app / web UI), never in batch runs
INTERACTIVE_TOOLS: set[str] = set()
# steps the scientist runs from the app (marks painted by hand, a movie's settings; tools_marks.py): recorded and
# replayed like any call, never offered to the model
SCIENTIST_TOOLS: set[str] = set()


def schemas(ablate=(), interactive=False, checkpoints=False):
    hidden = set().union(*[ABLATION_HIDDEN_TOOLS.get(a, set()) for a in ablate]) if ablate else set()
    hidden |= SCIENTIST_TOOLS
    if not interactive:
        hidden |= INTERACTIVE_TOOLS
    if not checkpoints:
        from .tools_checkpoints import CHECKPOINT_TOOLS
        hidden |= CHECKPOINT_TOOLS
    return [t["schema"] for n, t in TOOLS.items() if n not in hidden]


WRAPUP_TOOLS = {"verify", "acknowledge", "finish", "exclude_samples", "list_artifacts"}


def _rerun_text(r):
    return f"re-run {r['tool']} with {json.dumps(r['rerun_args'])} (the finding's suggested fix: {r['tool']}(" + \
        ", ".join(f"{k}={json.dumps(v)}" for k, v in r["suggested"].items()) + "))"


def _track_reruns(ws, name, args, before):
    """Findings that carry a concrete fix (evidence["rerun_args"], e.g. ihc.nuclei_not_cells: {"objects": "auto"}) are an
    action, not just something to acknowledge (v1.6). Remember which call raised each one, so the fix can be named as a
    full call; a later successful call of that tool with those arguments resolves it (acknowledged by the harness).
    Returns the action text for this call's result, or None."""
    done = []
    for key, r in ws.reruns.items():
        if not r["done"] and r["tool"] == name and all(args.get(k) == v for k, v in r["rerun_args"].items()):
            r["done"] = True
            ws.findings.acknowledged.setdefault(key, f"resolved: {name} was re-run with {json.dumps(r['rerun_args'])} "
                                                     "as the finding suggested; the re-run's values are reported")
            done.append(key)
    actions = []
    for f in ws.findings.items:
        key, ra = ws.findings.key(f), (f.evidence or {}).get("rerun_args")
        if not isinstance(ra, dict) or not ra or before.get(key) == f.message:
            continue
        tool_name = (f.evidence or {}).get("rerun_tool") or name
        if tool_name in WRAPUP_TOOLS or tool_name not in TOOLS:
            continue                                   # raised at verify: the call to repeat is not known
        same = tool_name == name
        # a re-run that removes data (cells, ROIs, samples) on a heuristic flag is only suggested: acknowledging the
        # finding with the reason the flagged items are kept stays allowed at once (evidence["rerun_removes_data"])
        optional = bool((f.evidence or {}).get("rerun_removes_data"))
        ws.reruns[key] = {"tool": tool_name, "args": dict(args) if same else {}, "rerun_args": dict(ra),
                          "suggested": {**(args if same else {}), **ra}, "done": False, "optional": optional}
        if ws.findings.acknowledged.get(key, "").startswith("resolved:"):
            ws.findings.acknowledged.pop(key)          # raised again by the re-run itself: open again
        actions.append(f"{key}: suggested, after checking the flagged items: {_rerun_text(ws.reruns[key])}. It "
                       "removes data on a heuristic flag, so if the flagged items are real, keep them and acknowledge "
                       "the finding with the reason." if optional else
                       f"{key}: {_rerun_text(ws.reruns[key])}. Do this instead of acknowledging the finding.")
    if done:
        actions.append("resolved by this call: " + ", ".join(done))
    return " ".join(actions) or None


def execute(ws: Workspace, name, args):
    """Run a tool. Returns (result text, is_error). Settings the user pinned (settings.py) replace
    the model's arguments, and the result says so."""
    if name not in TOOLS:
        return f"error: no tool {name!r}; tools are {sorted(TOOLS)}", True
    from .settings import apply_pins
    cp = getattr(ws, "checkpoint", None)
    plan_note = None
    if cp is not None:                       # the checkpoints of an interactive analysis (tools_checkpoints.py)
        refusal = cp.gate(name)
        if refusal:
            return refusal, True
        if cp.phase == "compute":
            from .tools_checkpoints import apply_plan
            try:
                args, plan_note = apply_plan(cp.plan, name, args or {})
            except ToolError as e:
                return f"error: {e}", True
    args = _decode_json_args(name, args or {})
    args, pin_notes = apply_pins(name, args or {}, getattr(ws, "settings", None))
    if plan_note:
        pin_notes = [plan_note, *pin_notes]
    before = {ws.findings.key(f): f.message for f in ws.findings.items}
    from . import trace as trace_mod      # the write log and the ledger's tool names (trace.py)
    trace_call = trace_mod.begin_call(ws, name)
    from .tablecols import CONTEXT as _columns_context
    _columns_token = _columns_context.set(ws)    # the writers' typed-constant checks read the sheet (tablecols.py)
    try:
        out = TOOLS[name]["fn"](ws, **args)
        if pin_notes:
            note = "user settings applied: " + "; ".join(pin_notes)
            out = {**out, "user_settings": note} if isinstance(out, dict) else f"{out}\n({note})"
        is_error = False
        action = _track_reruns(ws, name, args, before)
        if action and isinstance(out, dict):     # first, so a long result cut at the limit keeps it
            out = {"harness_action": action, **out}
    except TypeError as e:
        out, is_error = f"error: bad arguments for {name}: {e}", True
        if "unexpected keyword argument" in str(e):
            # name the arguments the tool takes, so the model stops guessing others (a real run tried 25 names)
            import inspect
            params = [p for p in inspect.signature(TOOLS[name]["fn"]).parameters if p != "ws"]
            out += (f". {name} takes only: {', '.join(params)}. Leave out any other argument; "
                    "see the tool's description for what each one means.")
    except (ToolError, FlowError, elisa_mod.ElisaError, KeyError, ValueError) as e:
        out, is_error = f"error: {e}", True
    except Exception as e:  # noqa: BLE001 - a bug inside a tool fails that call, not the whole analysis
        import traceback
        where = traceback.extract_tb(e.__traceback__)[-1]
        out = (f"error: {name} failed inside the tool ({type(e).__name__}: {e}, at {Path(where.filename).name}:"
               f"{where.lineno}). This is a problem in the tool, not your call necessarily; try other arguments "
               "or another way, and mention it in the report if it blocks a result.")
        is_error = True
    finally:
        _columns_context.reset(_columns_token)
    trace_mod.end_call(ws, trace_call, name, args, is_error)
    ws.save_state()
    text = out if isinstance(out, str) else json.dumps(_clean(out), default=str)
    if not is_error:
        ws.seen_numbers |= report_mod.numbers_in(text)
        from .stats_audit import note_tests       # the session's test log (stats_audit.py)
        note_tests(ws, name)
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + f"... [truncated {len(text) - MAX_RESULT_CHARS} chars]"
    return text, is_error


def _clean(o):
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        f = float(o)
        return None if not math.isfinite(f) else round(f, 4)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


# ------------------------------------------------------------------- files
@tool("List the files in the data directory.")
def list_files(ws):
    return {"files": ws.file_names()}


def _written_output(ws, name):
    """An output text file this analysis wrote (read_file on it used to fail: models check their tables that way,
    0.3-1.9 failed calls per run in the round-1 runs), or None."""
    p = ws.out_dir / Path(str(name)).name
    if not p.is_file() or p.name in HARNESS_FILES:
        return None
    return p if p.name in ws.outputs or p.suffix.lower() in (".csv", ".tsv") else None


HARNESS_FILES = {"trajectory.jsonl", "meta.json", "artifacts.json", "findings.json", "recipe.json", "sheet.md",
                 "critic.json", "report.md", "reproduce.py", "environment.json", "environment_confirmed.json"}
HARNESS_FILES |= {"inputs.json", "ledger.jsonl", "writes.jsonl", "trace.json", "report_source.md", "audit.json",
                  "AUDIT.md"}   # the data trace and the audit (trace.py, audit.py)


@tool("Read a text file from the data directory (experiment sheet, task, plate map, CSV; an Excel workbook is shown as CSV), "
      "or an output file this analysis wrote (e.g. summary.csv, to check it). Long files are cut off.",
      {"name": {"type": "string"}}, ["name"])
def read_file(ws, name):
    try:
        p = ws.data_path(name)
    except ToolError:
        out = _written_output(ws, name)
        if out is None:
            raise
        t = out.read_text(errors="replace")
        head = f"[output file {out.name}, written by this analysis]\n"
        return head + t[:MAX_READ_CHARS] + (f"\n[... {len(t) - MAX_READ_CHARS} more chars]" if len(t) > MAX_READ_CHARS else "")
    from .tabular import is_excel, rows
    if is_excel(p):
        import csv as _csv
        import io
        buf = io.StringIO()
        _csv.writer(buf, lineterminator="\n").writerows(rows(p, limit=2000))
        t = f"[Excel workbook {name}, shown as CSV; sheets in order, an empty row between sheets]\n" + buf.getvalue()
        return t[:MAX_READ_CHARS] + (f"\n[... {len(t) - MAX_READ_CHARS} more chars]" if len(t) > MAX_READ_CHARS else "")
    if p.suffix.lower() not in TEXT_SUFFIXES:
        raise ToolError(f"{name} is not a text file; use the assay tools for it")
    t = p.read_text(errors="replace")
    if p.suffix.lower() in (".md", ".txt", ".yaml", ".yml"):
        ws.sheet_text += "\n" + t
    return t[:MAX_READ_CHARS] + (f"\n[... {len(t) - MAX_READ_CHARS} more chars]" if len(t) > MAX_READ_CHARS else "")


# -------------------------------------------------------------------- flow
@tool("Load FCS files (all of them if none are named). Returns events and channels per file and "
      "data-quality findings about the files (duplicates, channels with no signal, saturation).",
      {"files": {"type": "array", "items": {"type": "string"}}})
def flow_load(ws, files=None):
    names = files or [f for f in ws.file_names() if f.lower().endswith(".fcs")]
    if not names:
        raise ToolError("no FCS files in the data directory")
    ws.flow = FlowSession(ws.store)
    desc = ws.flow.load([ws.data_path(n) for n in names])
    found = ws.flow.file_qc() + verifier.intake_check(ws)
    ws.findings.extend(found)
    return {"samples": desc, "findings": [f.to_dict() | {"key": ws.findings.key(f)} for f in found]}


def _flow(ws) -> FlowSession:
    if ws.flow is None:
        raise ToolError("call flow_load first")
    return ws.flow


@tool("Record the panel from the experiment sheet: which stain is on each detector, e.g. "
      "{\"FL1-H\": \"CD45.1 FITC\"}. Compares it with the stain names stored in each file.",
      {"panel": {"type": "object", "additionalProperties": {"type": "string"}}}, ["panel"])
def flow_declare_panel(ws, panel):
    found = _flow(ws).declare_panel(panel)
    ws.findings.extend(found)
    return {"panel": _flow(ws).panel, "channels": _flow(ws).channel_labels(),
            "findings": [f.to_dict() | {"key": ws.findings.key(f)} for f in found]}


@tool("Describe one channel inside a population, per sample: quantiles, density peaks, valleys "
      "between peaks (depth near 0 = clean split, near 1 = no split) and where the density falls "
      "off to the right of the main peak. Use it before choosing every threshold.",
      {"channel": {"type": "string", "description": "detector or stain name"},
       "parent": {"type": "string", "description": "population, default root (all events)"},
       "samples": {"type": "array", "items": {"type": "string"}}}, ["channel"])
def flow_channel_summary(ws, channel, parent=ROOT, samples=None):
    return _flow(ws).channel_summary(channel, parent, samples)


@tool("Create a population inside a parent by ANDed threshold rules. Each rule: "
      "{\"channel\": ..., \"op\": \">\" or \"<\", \"threshold\": number | \"auto\" | {sample: number} | "
      "\"control\", \"range\": [lo, hi] (optional, where to search for the auto valley)}. 'auto' uses the deepest "
      "density valley in each sample; tubes without one are skipped and reported (if_no_valley). 'control' takes "
      "one cut-off from a control tube (FMO, unstained, isotype) and applies it to every sample: add \"control\": "
      "sample name (a unique part is enough) and \"k\": 3 (mean + k SD) or \"percentile\": 99.5, optionally "
      "\"control_parent\" (default the gate's parent); mean and SD are taken on the stored scale (\"stat_scale\": "
      "\"gating\" for the transformed values) and the cut-off is stored on both scales "
      "(flow/gate/<name>/<channel>/control_cut and .../control_cut_raw: cite _raw for 'the cut-off on the stored "
      "scale'). A typed number taken from the sheet in stored (linear) units on a transformed channel: add "
      "\"units\": \"raw\" and it is converted with the channel's transform; type sheet cut-offs in the sheet's "
      "units. Applies to every sample where the parent exists unless "
      "samples is given. Use one name per population across samples: for sample-specific cuts pass a {sample: "
      "number} threshold map, do not create per-sample names like donor_05. Returns counts, % of parent, the "
      "thresholds used (and thresholds_raw on the stored scale for a transformed channel), the control cut-off, "
      "and the density at each cut (high = cutting through a population).",
      {"name": {"type": "string"}, "parent": {"type": "string"},
       "rules": {"type": "array", "items": {"type": "object"}},
       "samples": {"type": "array", "items": {"type": "string"}},
       "if_no_valley": {"type": "string", "enum": ["skip", "error"],
                        "description": "'auto' with no valley in a tube: skip that tube (default) or create no gate"}},
      ["name", "parent", "rules"])
def flow_gate(ws, name, parent, rules, samples=None, if_no_valley="skip"):
    if "fixed_defaults" in ws.ablate:
        # ablation: the model chooses the gating hierarchy but not the cut points
        rules = [{**r, "threshold": "auto"} for r in rules]
    return _flow(ws).gate(name, parent, rules, samples, if_no_valley=if_no_valley or "skip")


@tool("Split a population into k Gaussian-mixture clusters on the given channels, to look at structure "
      "the thresholds miss. Returns each cluster's size and channel medians; name them before use "
      "(with flow_combine).",
      {"parent": {"type": "string"}, "channels": {"type": "array", "items": {"type": "string"}},
       "k": {"type": "integer"}, "prefix": {"type": "string"}}, ["parent", "channels", "k"])
def flow_cluster(ws, parent, channels, k, prefix=None):
    return _flow(ws).cluster(parent, channels, int(k), prefix)


@tool("Define a population as the union of `include` minus the union of `exclude`, e.g. live = root "
      "minus dead, or host = host_mac1pos + host_mac1neg.",
      {"name": {"type": "string"}, "include": {"type": "array", "items": {"type": "string"}},
       "exclude": {"type": "array", "items": {"type": "string"}}}, ["name", "include"])
def flow_combine(ws, name, include, exclude=None):
    return _flow(ws).combine(name, include, exclude)


@tool("Delete a population and everything gated inside it (then redo it with flow_gate).",
      {"name": {"type": "string"}}, ["name"])
def flow_remove(ws, name):
    fs = _flow(ws)
    if name not in fs.gates:
        raise ToolError(f"no population {name!r}; populations: {list(fs.gates)}")
    order, stack = [], [name]
    while stack:                      # descendants first, deepest last in `order`
        p = stack.pop()
        order.append(p)
        stack += [c for c, g in fs.gates.items() if g["parent"] == p]
    for p in reversed(order):
        fs.remove(p)
    return {"removed": list(reversed(order))}


@tool("Show the gating hierarchy and a table of event counts per population and sample.")
def flow_tree(ws):
    fs = _flow(ws)
    df = fs.population_table()
    return {"tree": fs.tree(), "populations": df.to_dict("records")[:200]}


@tool("Use asinh or log10 display scale for a channel (for data stored on a linear 18-bit scale). "
      "Thresholds on that channel are then on the transformed scale.",
      {"channel": {"type": "string"}, "kind": {"type": "string", "enum": ["none", "asinh", "log10"]},
       "cofactor": {"type": "number"}}, ["channel", "kind"])
def flow_set_transform(ws, channel, kind, cofactor=150.0):
    return _flow(ws).set_transform(channel, kind, cofactor)


@tool("Compensate spillover between fluorescence channels (scatter is untouched). Call it right after "
      "flow_load/flow_declare_panel and BEFORE flow_set_transform and any gate, whenever the files carry a "
      "spillover matrix (flow_load's samples list it under spillover) or the experiment sheet gives one. "
      "matrix: \"file\" (each file's own $SPILLOVER/SPILL/$COMP keyword, the usual choice) or "
      "{\"channels\": [detectors], \"values\": [[row per dye: fraction seen in each detector]]} with 1 on the "
      "diagonal. Do not call it if the sheet says the data were already compensated. The matrix is stored as "
      "flow/compensation/<sample>.",
      {"matrix": {"description": "\"file\" or {\"channels\": [...], \"values\": [[...], ...]}"},
       "samples": {"type": "array", "items": {"type": "string"}}})
def flow_compensate(ws, matrix="file", samples=None):
    fs = _flow(ws)
    rep = fs.compensate(matrix, samples)
    found = fs.compensation_findings()
    ws.findings.extend(found)
    rep["findings"] = [f.to_dict() | {"key": ws.findings.key(f)} for f in found]
    return rep


@tool("Describe two channels together inside a population, per sample, to place a 2-D gate: a coarse grid of "
      "% of events (x and y bin edges given) and the density peaks with their centre and half-maximum extent, "
      "on the channels' current scale. Use it before flow_gate_2d (e.g. FSC-A vs SSC-A for lymphocytes, or two "
      "markers whose populations overlap on each channel alone).",
      {"x": {"type": "string"}, "y": {"type": "string"},
       "parent": {"type": "string", "description": "population, default root"},
       "samples": {"type": "array", "items": {"type": "string"}},
       "grid": {"type": "integer", "description": "bins per axis, 4-16 (default 8)"}}, ["x", "y"])
def flow_scatter_summary(ws, x, y, parent=ROOT, samples=None, grid=8):
    return _flow(ws).scatter_summary(x, y, parent, samples, int(grid))


def _json_arg(v, what):
    """Models sometimes send a list or object as its JSON text; read it back."""
    if isinstance(v, str):
        try:
            return json.loads(v)
        except json.JSONDecodeError:
            raise ToolError(f"{what} must be a list of [x, y] points (or a {{sample: shape}} map), not text: {v[:80]!r}") from None
    return v


@tool("Create a population inside a parent as the events inside a 2-D shape on channels x (horizontal) and "
      "y (vertical), on their current (transformed) scale. Give exactly one shape: polygon [[x, y], ...] "
      "(3+ vertices), rectangle [[x0, y0], [x1, y1]], or ellipse {\"center\": [x, y], \"axes\": [half-width, "
      "half-height], \"angle\": degrees}. For sample-specific shapes pass {sample: shape} (\"*\" for the "
      "samples not listed); keep one population name across samples. Or density: keep the densest fraction of "
      "each sample's events (FlowCal density2d, e.g. 0.97 on SSC-H/SSC-W or FSC-A/FSC-H for singlets), no "
      "coordinates needed: the default for singlet gates the sheet gives no coordinates for (a drawn singlet "
      "gate is compared with it and flow.scatter_gate_differs is raised when the kept share differs by more than "
      "10 points). For the cells (debris) gate on FSC-A vs SSC-A use density {\"fraction\": 0.99, \"valley\": "
      "true}: events below the FSC valley between debris and cells are dropped first (a drawn cells gate is checked "
      "against that valley: flow.cells_gate_adds_debris). Use it when populations separate only in two dimensions "
      "(scatter gates, diagonal "
      "populations); otherwise flow_gate. Returns counts, % of parent, the vertices used and the medians inside.",
      {"name": {"type": "string"}, "parent": {"type": "string"},
       "x": {"type": "string"}, "y": {"type": "string"},
       "polygon": {"type": ["array", "object"], "description": "[[x, y], ...] or {sample: [[x, y], ...]}"},
       "rectangle": {"type": ["array", "object"], "description": "[[x0, y0], [x1, y1]] or {sample: ...}"},
       "ellipse": {"type": "object", "description": "{\"center\": [x, y], \"axes\": [a, b], \"angle\": deg} or {sample: ...}"},
       "density": {"type": ["number", "object"],
                   "description": "fraction of events to keep, e.g. 0.97, or {\"fraction\", \"bins\" (1024), "
                                  "\"sigma\" (10 bins), \"scale\": logicle|linear|current, \"valley\": true "
                                  "(cells gate: drop events below the FSC debris valley first)}"},
       "samples": {"type": "array", "items": {"type": "string"}}}, ["name", "parent", "x", "y"])
def flow_gate_2d(ws, name, parent, x, y, polygon=None, rectangle=None, ellipse=None, samples=None, density=None):
    polygon, rectangle, ellipse = (_json_arg(polygon, "polygon"), _json_arg(rectangle, "rectangle"),
                                   _json_arg(ellipse, "ellipse"))
    if isinstance(density, str):
        try:
            density = json.loads(density)
        except json.JSONDecodeError:
            raise ToolError(f"density must be a fraction such as 0.97 or an object, not {density[:40]!r}") from None
    fs = _flow(ws)
    rep = fs.gate_2d(name, parent, x, y, polygon=polygon, rectangle=rectangle, ellipse=ellipse, samples=samples,
                     density=density)
    found = [f for f in fs.compensation_findings() if f.code == "flow.uncompensated_gating"]
    if found:
        ws.findings.extend(found)
        rep["findings"] = [f.to_dict() | {"key": ws.findings.key(f)} for f in found]
    return rep


def _flow_compensation_check(ws):
    """Verifier hook: spillover findings (uncompensated gating, differing matrices, no matrix for overlapping dyes)."""
    return ws.flow.compensation_findings() if ws.flow is not None and ws.flow.samples else []


verifier.VERIFY_HOOKS.append(_flow_compensation_check)


@tool("Compute a percentage per sample: events in `numerator` as % of events in `denominator`. "
      "Stored as flow/metric/<name>/<sample>; cite these IDs in the report.",
      {"name": {"type": "string"}, "numerator": {"type": "string"}, "denominator": {"type": "string"}},
      ["name", "numerator", "denominator"])
def flow_metric(ws, name, numerator, denominator):
    r = _flow(ws).metric(name, numerator, denominator)
    ws.metric_results[name] = r
    return r


@tool("Write the final per-event labels to a CSV (columns subject,event_index,population): each "
      "event gets the first listed population that contains it; list mutually exclusive leaf "
      "populations, including dead/debris.",
      {"filename": {"type": "string"}, "populations": {"type": "array", "items": {"type": "string"}},
       "unassigned": {"type": "string"}}, ["filename", "populations"])
def flow_write_assignments(ws, filename, populations, unassigned="ungated"):
    df, info = _flow(ws).assignments(populations, unassigned)
    p = ws.out_path(filename)
    df.to_csv(p, index=False)
    ws.outputs.append(p.name)
    ws.assignment_info = info
    return {"wrote": p.name, "rows": len(df), **info}


@tool("Write a per-sample table of computed metrics to a CSV. columns maps each output column to a "
      "metric name from flow_metric (or a list of names, the first computed for each sample). Excluded "
      "samples get empty values and a note.",
      {"filename": {"type": "string"},
       "columns": {"type": "object"},
       "sample_column": {"type": "string"}}, ["filename", "columns"])
def write_metrics_csv(ws, filename, columns, sample_column="subject"):
    rows = []
    # accept metric artifact IDs ('flow/metric/<name>' or '.../<name>/{sample}') for names
    def names(m):
        ms = m if isinstance(m, list) else [m]
        return [re.sub(r"^flow/metric/([^/]+).*$", r"\1", str(x)) for x in ms]
    columns = {c: names(m) for c, m in columns.items()
               if c != sample_column and str(m) not in (sample_column, "subject", "sample")}
    unknown = [x for ms in columns.values() for x in ms if x not in ws.metric_results]
    if unknown:
        raise ToolError(f"unknown metrics {unknown}; computed: {list(ws.metric_results)}")
    samples = list(_flow(ws).samples)
    for s in samples:
        row = {sample_column: s}
        gated = True
        for col, ms in columns.items():
            # first listed metric computed for this sample (per-sample metrics can share a column)
            v = next((ws.metric_results[m]["samples"][s].get("value") for m in ms
                      if s in ws.metric_results[m]["samples"]), None)
            gated &= any(s in ws.metric_results[m]["samples"] for m in ms)
            row[col] = None if s in ws.excluded else v
        if ws.excluded or not gated:
            row["note"] = ("excluded: " + ws.excluded[s]) if s in ws.excluded else ("" if gated else "not gated")
        rows.append(row)
    p = ws.out_path(filename)
    pd.DataFrame(rows).to_csv(p, index=False)
    ws.outputs.append(p.name)
    return {"wrote": p.name, "rows": rows}


# what a column holds, judged from its name (colkinds.py; the names stay importable from here)
from .colkinds import DESIGN_COL as _DESIGN_COL, ID_COL as _ID_COL, RESULT_COL as _RESULT_COL  # noqa: E402,F401


def _typed_label(ws, col, v):
    """A typed number that is an identifier, not a result (colkinds.typed_label): a small whole number in an
    identifier column, or a number the sheet names in a design column. Measurement columns never qualify."""
    from .colkinds import typed_label
    return typed_label(getattr(ws, "sheet_text", "") or "", col, v)


@tool("Write a CSV of stored values when no assay table fits what the sheet asks: rows is a list of rows, each "
      "{column: value}, where a value is a stored artifact ID in [[...]] (e.g. \"[[qpcr/MT7/group/treatment/p]]\"; "
      "list_artifacts shows them), which is replaced by the stored value, or plain text for labels "
      "(e.g. \"treatment vs control\"). Typed numbers are kept only as labels: whole numbers in identifier columns "
      "(lane, replicate, index, well, figure, ...) and doses/times the sheet names; any other typed number is refused, "
      "since every result in the file must be a stored one. Prefer the assay's own write tool (qpcr_write_table, "
      "plate_write_table, ...) when it has the table. columns (optional) reshapes the written columns as the assay "
      "writers do: rename {\"out\": \"col\"}, \"col|round:N\", rescale |mul:X / |div:X / |add:X / |neg, relabel "
      "|map:a=b;c=d.",
      {"filename": {"type": "string"},
       "rows": {"type": "array", "items": {"type": "object"}},
       "columns": {"type": ["array", "object"],
                   "description": "the rows' columns in order, {out: col} renames and transforms, e.g. "
                                  "[\"group\", {\"pct\": \"fraction|mul:100|round:1\"}]"}}, ["filename", "rows"])
def write_values_csv(ws, filename, rows, columns=None):
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
        raise ToolError("rows is a list of {column: value} objects")
    out, missing, typed = [], [], []
    placed = []                                   # (row, column, kind, detail) for integrity_checks
    for ri, r in enumerate(rows):
        row = {}
        for col, v in r.items():
            if _typed_label(ws, col, v):          # a lane number, replicate, index or a dose the sheet names: a label
                row[col] = v if isinstance(v, (int, float)) else str(v).strip()
                placed.append((ri, col, "typed", row[col]))
                continue
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                typed.append(f"{col}={v}")
                continue
            s = str(v).strip()
            m = re.fullmatch(r"\[\[([^\]]+)\]\]", s) or (re.fullmatch(r"[A-Za-z0-9_.+\-]+(?:/[A-Za-z0-9_.+\-]+)+", s)
                                                         and ws.store.get(s) is not None and re.match(r"(.*)", s))
            if m:
                aid = m.group(1).strip()
                a = ws.store.get(aid)
                if a is None or a.kind not in ("number", "text"):
                    missing.append(aid)
                    continue
                row[col] = a.value
                placed.append((ri, col, "cited" if a.kind == "number" else "text", aid if a.kind == "number"
                               else a.value))
            else:
                if re.fullmatch(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?%?", s):
                    typed.append(f"{col}={s}")
                    continue
                row[col] = s
                placed.append((ri, col, "text", s))
        out.append(row)
    if typed:
        raise ToolError(f"numbers must come from stored results, not be typed: {typed[:6]}; cite them as [[artifact_id]]")
    if missing:
        raise ToolError(f"no stored number or text for {sorted(set(missing))[:8]}; list_artifacts shows the IDs")
    from .integrity_checks import values_rows_problems    # typed values among results, copied samples
    bad = values_rows_problems(ws, placed)
    if bad:
        raise ToolError("not written: " + " ".join(bad))
    df = pd.DataFrame(out)
    if columns:
        from .tablecols import ColumnError, select_columns
        if isinstance(columns, str) and columns.strip().startswith(("{", "[")):
            columns = json.loads(columns)
        try:
            df = select_columns(df, list(df.columns), [columns] if isinstance(columns, dict) else columns,
                                what="the rows")
        except ColumnError as e:
            raise ToolError(str(e)) from None
        out = df.astype(object).where(df.notna(), None).to_dict("records")
    p = ws.out_path(filename)
    df.to_csv(p, index=False)
    ws.outputs.append(p.name)
    return {"wrote": p.name, "rows": len(out), "preview": out[:5]}



@tool("Write a stored table (a custom step's table, or any table a step stored; list_artifacts shows them) as the file "
      "the sheet asks for, with only the columns given (all when columns is empty). Its values are the stored ones: "
      "use it when no assay write tool has the table.",
      {"filename": {"type": "string"}, "table": {"type": "string", "description": "the stored table's ID"},
       "columns": {"type": "array", "items": {"type": "string"},
                   "description": "the table's columns to keep, in order (all when empty)"}}, ["filename", "table"])
def write_stored_table(ws, filename, table, columns=None):
    aid = str(table).strip().strip("[]").strip()
    a = ws.store.get(aid)
    if a is None or a.kind != "table" or not a.path:
        tables = sorted(i for i, x in ws.store.items.items() if x.kind == "table")
        raise ToolError(f"no stored table {aid!r}; the stored tables are {tables[:12] or 'none yet'}")
    df = pd.read_csv(Path(ws.store.run_dir) / a.path)
    if columns:
        missing = [c for c in columns if c not in df.columns]
        if missing:
            raise ToolError(f"the table {aid} has no column {missing}; its columns are {list(df.columns)}")
        df = df[list(columns)]
    p = ws.out_path(filename)
    df.to_csv(p, index=False)
    ws.outputs.append(p.name)
    custom = aid.startswith("custom/")
    return {"wrote": p.name, "from": aid, "rows": int(len(df)), "columns": list(df.columns),
            **({"note": "the values come from a custom step and are not validated"} if custom else {})}

# ------------------------------------------------------------------- ELISA
@tool("Analyze one ELISA plate: fit a 4PL standard curve, find the quantifiable range from "
      "standard recovery, back-calculate each sample (times its dilution) and flag samples outside "
      "the range (reported as <LLOQ/>ULOQ, never extrapolated).",
      {"plate_file": {"type": "string"}, "layout_file": {"type": "string"},
       "standards_file": {"type": "string", "description": "CSV with label,conc"},
       "standards": {"type": "object", "description": "or {label: concentration}"},
       "dilution": {"type": "number", "description": "dilution factor applied to every sample"},
       "dilutions": {"type": "object", "description": "per-sample factors {sample: factor}, override dilution"},
       "units": {"type": "string"}, "name": {"type": "string"},
       "analyte": {"type": "string", "description": "what the plate measures, e.g. IL-6"}},
      ["plate_file", "layout_file"])
def elisa_analyze(ws, plate_file, layout_file, standards_file=None, standards=None, dilution=1,
                  dilutions=None, units="pg/mL", name=None, analyte=None):
    od = elisa_mod.read_grid_or_long(ws.data_path(plate_file))
    layout = elisa_mod.read_grid_or_long(ws.data_path(layout_file), "label")
    if standards_file:
        stds = elisa_mod.read_standards(ws.data_path(standards_file))
    elif standards:
        stds = standards
    else:
        raise ToolError("give standards_file or standards")
    dil = {lab: float(dilution) for lab in set(layout.values())}
    dil.update({str(k): float(v) for k, v in (dilutions or {}).items()})
    name = clean_id_part(name or Path(plate_file).stem)
    plate = elisa_mod.ElisaPlate(ws.store, name, od, layout, stds, dil, units)
    res = plate.analyze()
    ws.plates[name] = plate
    ws.plate_inputs[name] = {"plate_file": plate_file, "layout_file": layout_file,
                             "standards": stds, "dilution": dil, "units": units, "analyte": analyte}
    ws.findings.extend(plate.findings)
    res["findings"] = [f.to_dict() | {"key": ws.findings.key(f)} for f in plate.findings]
    return res


ELISA_ALIASES = {"concentration": "conc", "label": "sample", "name": "sample", "flag": "status"}
# names a sheet often uses for the standards table's fields
ELISA_STD_ALIASES = {"conc": "conc_nominal", "nominal": "conc_nominal", "nominal_conc": "conc_nominal",
                     "concentration": "conc_nominal", "expected": "conc_nominal", "standard": "label",
                     "level": "label", "sample": "label", "name": "label", "back_calculated": "back_calc",
                     "backcalc": "back_calc", "recovery": "recovery_pct", "cv": "cv_pct", "sd": "od_sd",
                     "od": "od_mean", "mean_od": "od_mean", "flag": "status"}
ELISA_STD_FIELDS = ["label", "conc_nominal", "od_mean", "od_sd", "cv_pct", "back_calc", "recovery_pct",
                    "in_quant_range", "status"]


@tool("Write a plate's results to a CSV. what='samples' (default): one row per sample, columns sample,conc,status. "
      "what='standards': one row per standard level, fields label, conc_nominal, od_mean (blank-subtracted), od_sd, "
      "cv_pct, back_calc (the curve's back-calculated concentration), recovery_pct (100 x back_calc / nominal; both "
      "empty for the zero standard), in_quant_range, status ('ok', 'zero standard' or why it is out of spec). "
      "columns gives the sheet's columns in order (any case), {\"sheet name\": \"field\"} to rename, "
      "\"conc|round:N\" to round, |mul:X / |div:X to change units, |map:a=b;c=d to relabel, {\"col\": \"const:X\"} "
      "for a constant.",
      {"filename": {"type": "string"}, "plate": {"type": "string"},
       "what": {"type": "string", "enum": ["samples", "standards"]},
       "columns": {"type": ["array", "object"], "description": "[\"sample\", {\"IL6_pg_ml\": \"conc\"}]"}},
      ["filename", "plate"])
def write_elisa_csv(ws, filename, plate, columns=None, what="samples"):
    if plate not in ws.plates:
        raise ToolError(f"no analyzed plate {plate!r}; plates: {list(ws.plates)}")
    from .tablecols import ColumnError, select_columns
    spec = [columns] if isinstance(columns, dict) else columns
    if what == "standards":
        try:
            table = ws.plates[plate].standards_table()
        except elisa_mod.ElisaError as e:
            raise ToolError(str(e)) from None
        fields, aliases, label = ELISA_STD_FIELDS, ELISA_STD_ALIASES, "the ELISA standards"
    elif what in (None, "", "samples"):
        rows = [{"sample": r["sample"], "conc": r.get("conc"),
                 "status": "excluded" if r["sample"] in ws.excluded else r["status"]}
                for r in ws.plates[plate].result["samples"]]
        table = pd.DataFrame(rows, columns=["sample", "conc", "status"])
        fields, aliases, label = ["sample", "conc", "status"], ELISA_ALIASES, "the ELISA results"
    else:
        raise ToolError("what is 'samples' or 'standards'")
    try:
        df = select_columns(table, fields, spec, aliases=aliases, what=label)
    except ColumnError as e:
        raise ToolError(str(e)) from None
    p = ws.out_path(filename)
    df.to_csv(p, index=False)
    ws.outputs.append(p.name)
    out = {"wrote": p.name, "rows": len(df), "columns": list(df.columns)}
    if what == "standards":
        out["rows_preview"] = df.astype(object).where(df.notna(), None).to_dict("records")
        out["source"] = f"elisa/{clean_id_part(plate)}/standards"
    return out


# ------------------------------------------------------------ verification
@tool("Run the verifier over the whole analysis. Returns every finding and which ones still need "
      "acknowledging before finish.")
def verify(ws):
    verifier.verify(ws)
    return {"findings": ws.findings.to_list(), **verifier.readiness(ws)}


def _resolve_key(ws, k):
    """The finding key a model meant: exact, without its trailing ':' (findings about no sample end in ':'; models drop
    it), the samples in another order, or a bare code when only one finding has it. None if it names no finding."""
    keys = [ws.findings.key(f) for f in ws.findings.items]
    k = str(k or "").strip().strip("`")
    if k in keys:
        return k
    if k + ":" in keys:
        return k + ":"
    code, _, samples = k.partition(":")
    want = {s.strip() for s in samples.split(",") if s.strip()}
    same = [x for x in keys if x.split(":", 1)[0] == code]
    hit = [x for x in same if {s for s in x.split(":", 1)[1].split(",") if s} == want] if want else []
    if len(hit) == 1:
        return hit[0]
    return same[0] if not want and len(same) == 1 else None


def _apply_acks(ws, todo):
    """Record [{key, handling}, ...] (keys resolved as _resolve_key); refuses the whole list if one is bad."""
    todo = [t for t in todo if isinstance(t, dict)]
    resolved = [(_resolve_key(ws, t.get("key")), t) for t in todo]
    bad = [t.get("key") for k, t in resolved if k is None]
    if bad:
        raise ToolError(f"no finding {bad}; keys: {[ws.findings.key(f) for f in ws.findings.items]}")
    for k, t in resolved:
        if not t.get("handling"):
            raise ToolError(f"no handling given for {k}")
    # a finding that carries a concrete fix is acted on, not acknowledged: the first acknowledgment of one whose
    # re-run has not been made is refused (once per finding, as a rejected finish is), the others are recorded
    refused = [k for k, _ in resolved if k in ws.reruns and not ws.reruns[k]["done"] and k not in ws.rerun_refused
               and not ws.reruns[k].get("optional")]
    for k, t in resolved:
        if k not in refused:
            ws.findings.acknowledged[k] = t["handling"]
    if refused:
        ws.rerun_refused |= set(refused)
        ok = [k for k, _ in resolved if k not in refused]
        raise ToolError("not acknowledged: " + "; ".join(f"{k} has a concrete fix: {_rerun_text(ws.reruns[k])}"
                                                         for k in refused)
                        + ". Make that call instead of acknowledging (the harness then marks the finding resolved), "
                        "and use its values. Acknowledge it only if the current call is right for this data, saying "
                        "why (call acknowledge again with that reason)."
                        + (f" Recorded: {', '.join(ok)}." if ok else ""))
    return [k for k, _ in resolved]


@tool("State how the report handles findings (keys from verify), e.g. 'subject_06 excluded as a "
      "duplicate of subject_05' or 'reported with a caveat: ...'. Give one key + handling, or a list "
      "items=[{key, handling}, ...] to acknowledge several in one call. Finding keys are not artifact "
      "IDs: do not cite them in the report.",
      {"key": {"type": "string"}, "handling": {"type": "string"},
       "items": {"type": "array", "items": {"type": "object"}}})
def acknowledge(ws, key=None, handling=None, items=None):
    todo = list(items or []) + ([{"key": key, "handling": handling}] if key else [])
    if not todo:
        raise ToolError("give key and handling, or items")
    done = _apply_acks(ws, todo)
    return {"acknowledged": done, "remaining": verifier.readiness(ws)["open_findings"]}


@tool("Exclude samples from the reported results, with the reason (refusing to report numbers the "
      "data cannot support).",
      {"samples": {"type": "array", "items": {"type": "string"}}, "reason": {"type": "string"}},
      ["samples", "reason"])
def exclude_samples(ws, samples, reason):
    for s in samples:
        ws.excluded[s] = reason
    return {"excluded": ws.excluded}


@tool("List stored artifacts (numbers, tables, figures) whose ID starts with a prefix, with values.",
      {"prefix": {"type": "string"}})
def list_artifacts(ws, prefix=""):
    items = ws.store.search(prefix)
    return [{"id": a.id, "kind": a.kind, "value": a.value, "unit": a.unit} for a in items[:150]]


REVIEW_FOR = (  # (review tool, the review kind it records, the setting that turns it off, does the analysis use it?)
    ("review_gates", "gates", "flow.review_gates", lambda ws: ws.flow is not None and bool(ws.flow.gates)),
    ("review_labels", "labels", "scrna.review_labels",
     lambda ws: "scrna" in ws.assays and getattr(ws.assays["scrna"], "annotation", None) is not None),
    ("review_qpcr", "qpcr", "qpcr.review", lambda ws: "qpcr" in ws.assays),
    ("review_plate", "plate", "platereader.review", lambda ws: "platereader" in ws.assays),
    ("review_cells", "cells", "ihc.review_cells", lambda ws: "ihc" in ws.assays),
    ("review_blot", "blot", "wb.review", lambda ws: "westernblot" in ws.assays),
    # multiplex immunoassays (tools_multiplex.py)
    ("review_multiplex", "multiplex", "multiplex.review",
     lambda ws: "multiplex" in ws.assays and bool(getattr(ws.assays["multiplex"], "results", None))),
)


def missing_reviews(ws):
    """The review checkpoints an interactive analysis has not offered yet (only when someone can answer)."""
    if ws.review_handler is None or not getattr(ws, "interactive", False):
        return []
    done = {r["request"].get("kind") for r in ws.reviews}
    out = []
    for name, kind, key, used in REVIEW_FOR:
        try:
            on = used(ws)
        except Exception:  # noqa: BLE001
            on = False
        if on and kind not in done and (ws.settings or {}).get(key, True) and name in TOOLS:
            out.append(name)
    return out


OUTPUT_REFUSALS = 4   # finish refusals for missing/misnamed outputs, apart from the findings and citation checks


def _output_fix_hint(problems):
    """A concrete way to fix misnamed columns: the columns= mapping for the write-table tool."""
    parts = []
    for p in problems:
        sug = p.get("suggested_columns") or {}
        if sug:
            mapping = {c: sug.get(c, c) for c in p.get("wanted_columns") or sug}
            parts.append(f"{p['file']}: the values seem to be there under other names; rewrite it with the same "
                         f"*_write_table call and columns={json.dumps(mapping)} (output column: table column), so it "
                         "has exactly the sheet's columns. ")
    return "".join(parts)


MENTION_REFUSALS = 1  # finish refusals for data-quality findings the report's own text does not mention


def _first_sentence(text, n=160):
    s = re.split(r"(?<=[.!?])\s", str(text or ""), maxsplit=1)[0]
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + " ..."


def _refresh_final_tables(ws):
    """Tables that tools store only on request (flow_tree's population counts) are stored again from the final
    state, as reproduce.py does at its end: a table stored before the last gate change would otherwise differ from
    the replay and audit as a mismatch."""
    fs = getattr(ws, "flow", None)
    if fs is not None and fs.samples and fs.gates and "flow/populations" in ws.store.items:
        fs.population_table()


@tool("Finish with the written report (Markdown). Every number must be a citation [[artifact_id]] "
      "(it is replaced by the stored value); hand-written numbers that match no stored value are "
      "rejected. The report must name each data-quality problem found (duplicate files, dead channels, "
      "mismatched labels, ...) and how it was handled; the findings list is appended automatically. Open "
      "findings must be acknowledged: with acknowledge first, or here with acknowledge=[{key, handling}, ...]. "
      "If something must still be fixed, every problem is listed in one reply.",
      {"report": {"type": "string"},
       "acknowledge": {"type": "array", "items": {"type": "object"},
                       "description": "optional: [{\"key\": finding key, \"handling\": how the report handles it}]"}},
      ["report"])
def finish(ws, report, acknowledge=None):
    _refresh_final_tables(ws)
    todo = missing_reviews(ws)
    if todo and not getattr(ws, "_review_reminded", False):
        ws._review_reminded = True             # asked once (not counted as a finish attempt): a second finish goes ahead
        raise ToolError("a scientist is following this analysis: call " + ", ".join(todo) + " so they can check it "
                        "before the report, then finish again (with the values the review returns).")
    checked = "no_verifier" not in ws.ablate
    if checked:
        verifier.verify(ws)                  # first, so acknowledge= can name findings only verify raises
    if acknowledge:                          # a bad key refuses the call without using up a finish attempt
        _apply_acks(ws, acknowledge if isinstance(acknowledge, list) else [acknowledge])
    ws.finish_attempts += 1
    problems = []
    from .outputs_check import check as check_outputs
    out_problems = check_outputs(ws.sheet_text, ws.out_dir, ws.data_dir) if checked else []
    # the output check has its own budget (v1.3): in v1.2 it shared finish_attempts with the findings and citation
    # checks, so a table with the wrong column names was accepted at the third finish (held-out SEA-AD runs)
    ws.output_refusals = getattr(ws, "output_refusals", 0)
    fixable = all(p.get("problem") == "not written" or p.get("suggested_columns") for p in out_problems)
    budget = OUTPUT_REFUSALS if fixable else 2          # no rename to propose: v1.2's two refusals, then accept
    if out_problems and ws.output_refusals < budget:
        ws.output_refusals += 1
        problems.append("the experiment sheet asks for outputs that are missing or have other columns: "
                        + json.dumps(out_problems) + ". " + _output_fix_hint(out_problems)
                        + "Write them exactly as the sheet says (file name and column names; one row per what the "
                        "sheet describes), then call finish again.")
    ws.output_problems_at_finish = out_problems
    ready = verifier.readiness(ws) if checked else {"ready": True, "open_findings": []}
    if not ready["ready"] and ws.finish_attempts <= 2:
        problems.append("open findings must be acknowledged first: " + json.dumps(ready["open_findings"])
                        + ". Acknowledge them with acknowledge(items=[...]) or in the finish call itself: "
                        "finish(report=..., acknowledge=[{\"key\": \"<key>\", \"handling\": \"<how the report handles "
                        "it>\"}, ...]).")
    chk = report_mod.check(report, ws.store, ws.sheet_text, ws.seen_numbers)
    if (chk["missing"] or chk["unsupported"]) and ws.finish_attempts <= 2 and "no_citation_check" not in ws.ablate:
        problems.append("report rejected by the citation checker: " + json.dumps(
            {"citations_not_found": chk["missing"], "numbers_without_a_stored_value": chk["unsupported"]})
            + ". Cite stored values as [[artifact_id]] (list_artifacts shows them) or remove the numbers.")
    from .stats_audit import finish_check as stats_check     # the report's statistics language (refuses once)
    stats_problem, stats_notes = stats_check(ws, report)
    if stats_problem:
        problems.append(stats_problem)
    from .findings import is_data_quality, mentioned
    unmentioned = [f for f in ws.findings.items if checked and is_data_quality(f) and not mentioned(f, report)]
    ws.mention_refusals = getattr(ws, "mention_refusals", 0)
    if unmentioned and ws.mention_refusals < MENTION_REFUSALS:
        ws.mention_refusals += 1
        lines = []
        for f in unmentioned:
            k = ws.findings.key(f)
            how = ws.findings.acknowledged.get(k) or "<how it was handled>"
            lines.append(f"- {k}: {', '.join(map(str, f.samples)) or 'all files'}: {_first_sentence(f.message)} "
                         f"Handling: {how}")
        problems.append("the report does not mention these data problems found in the files; add a sentence for "
                        "each (which sample, what is wrong, how it was handled) to the report's data-quality "
                        "section:\n" + "\n".join(lines))
    from . import trace as trace_mod     # every number in the output files traced to a stored result (trace.py)
    trace_res, trace_problem = trace_mod.finish_check(ws)
    ws.trace_refusals = getattr(ws, "trace_refusals", 0)
    if trace_problem and ws.trace_refusals < trace_mod.FINISH_REFUSALS and "no_citation_check" not in ws.ablate:
        ws.trace_refusals += 1
        problems.append(trace_problem)
    if problems:
        if len(problems) == 1:
            raise ToolError(problems[0])
        raise ToolError(f"the report is not accepted yet; fix all {len(problems)} of these, then call finish once "
                        "more:\n" + "\n".join(f"({i}) {p}" for i, p in enumerate(problems, 1)))
    ws.data_quality_not_in_report = [ws.findings.key(f) for f in unmentioned]
    if ws.critic is not None and ws.critic_issues is None:
        try:
            ws.critic_issues = ws.critic(ws, report)
        except Exception as e:  # noqa: BLE001 - a failed critic call must not lose the report
            ws.critic_issues = [{"severity": "warn", "claim": "", "problem": f"critic unavailable: {e}"}]
        (ws.out_dir / "critic.json").write_text(json.dumps(ws.critic_issues, indent=1))
        blocking = [i for i in ws.critic_issues if i["severity"] == "block"]
        if blocking:
            raise ToolError("a reviewer found statements the data does not support; revise the report "
                            "(or explain why the statement holds) and call finish again: "
                            + json.dumps(blocking))
    rendered, missing = report_mod.render(report, ws.store)
    flagged = chk["unsupported"]
    body = rendered + "\n\n" + report_mod.findings_section(ws)
    if ws.critic_issues:
        body += "\n## Reviewer notes\n\n" + "\n".join(
            f"- ({i['severity']}) {i['problem']}" + (f" (on: \"{i['claim']}\")" if i["claim"] else "")
            for i in ws.critic_issues) + "\n"
    if ws.questions:
        body += "\n## Questions asked during the analysis\n\n" + "\n".join(
            f"- {q['question']} -> {q['answer'] or 'no answer; the report states its assumption'}"
            for q in ws.questions) + "\n"
    if ws.steering:
        body += "\n## Instructions from the scientist during the analysis\n\n" + "\n".join(
            f"- (before step {s['turn']}) {s['text']}" for s in ws.steering) + "\n"
    if ws.reviews:
        lines = []
        for r in ws.reviews:
            req, resp = r["request"], r["response"] or {}
            what = resp.get("decision") or "no answer"
            extra = []
            if resp.get("changes"):
                from .tools_review import change_text
                extra.append("gates changed: " + "; ".join(change_text(c) for c in resp["changes"]))
            if resp.get("renames"):
                extra.append("renamed: " + ", ".join(f"{a} -> {b}" for a, b in resp["renames"].items()))
            if resp.get("labels"):
                extra.append("labels: " + ", ".join(f"cluster {a} -> {b}" for a, b in resp["labels"].items()))
            if resp.get("thresholds"):
                extra.append("thresholds: " + ", ".join(f"{a} -> {b}" for a, b in resp["thresholds"].items()))
            if resp.get("exclude_images"):
                extra.append("excluded images: " + ", ".join(map(str, resp["exclude_images"])))
            if resp.get("flatfield") is not None:
                extra.append("flat-field correction " + ("on" if resp["flatfield"] else "off"))
            if resp.get("comment"):
                extra.append(f"comment: {resp['comment']}")
            lines.append(f"- {req.get('title', req['kind'])}: **{what}**" + (" (" + "; ".join(extra) + ")" if extra else ""))
        body += "\n## Reviewed by the scientist\n\n" + "\n".join(lines) + "\n"
    if chk.get("custom"):                    # cited values of custom steps: listed, tagged, not validated
        from .custom_step import report_section
        body += "\n" + report_section(ws, chk["custom"])
    body += stats_notes
    if flagged:
        body += ("\n## Unverified numbers\n\nThe citation checker could not match these numbers to "
                 "any computed result: " + ", ".join(f"`{u['text']}`" for u in flagged) + "\n")
    body += report_mod.tool_output_note(chk)     # numbers matched only to tool output: real, but not citations
    from .integrity_checks import sheet_numbers_note   # the sheet's published/pilot values stated as if results
    body += sheet_numbers_note(report, ws)
    body += "\n" + trace_mod.provenance_section(ws, trace_res)
    (ws.out_dir / trace_mod.REPORT_SOURCE).write_text(report)     # the report with its [[citations]], for the audit
    (ws.out_dir / "report.md").write_text(body)
    ws.finished_report = {"citations": len(chk["cited"]), "hand_written_matched": len(chk["matched"]),
                          "from_tool_output": len(chk["from_tool_output"]),
                          "critic_issues": len(ws.critic_issues or []),
                          "unverified_numbers": len(flagged), "missing_citations": missing,
                          "open_findings_at_finish": len(ready["open_findings"]),
                          "output_problems_at_finish": getattr(ws, "output_problems_at_finish", []) or [],
                          "data_quality_not_in_report": getattr(ws, "data_quality_not_in_report", []) or [],
                          **({"custom_cited": len(chk["custom"])} if chk.get("custom") else {})}
    ws.finished_report["trace"] = trace_res.get("totals", {})
    export_reproduction(ws)
    return {"finished": True, **ws.finished_report}


def export_reproduction(ws):
    """Write reproduce.py: replays the recorded steps on the same files without the model."""
    ws.save_state()
    ws.store.save()          # artifacts.json even when nothing was stored (e.g. a rejected custom step), for the KB
    script = f'''"""Reproduce this BioAnalyst run without the model.

    python reproduce.py [DATA_DIR] [OUT_DIR] [--skip-custom] [--allow-env-change]

The environment is compared with the one the analysis ran in (environment.json) first: a backend it used that is
missing here stops the replay (exit 4, with the install command); a package its tools used at another version, another
clustering backend or another CellTypist model stops it unless --allow-env-change is given (exit 3).
"""
import json, sys
from pathlib import Path
from benchanalyst import environment as env
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays.flow import replay
from benchanalyst.assays import elisa

here = Path(__file__).parent
args = [a for a in sys.argv[1:] if not a.startswith("--")]
data = Path(args[0]) if len(args) > 0 else Path({str(ws.data_dir)!r})
out = Path(args[1]) if len(args) > 1 else here / "reproduced"
check = env.replay_check(here)
print(env.check_text(check) if check["items"] else "Environment: the same as when the analysis ran.")
if check["level"] == "refuse":
    sys.exit(4)
if check["level"] == "warn":
    if "--allow-env-change" not in sys.argv:
        print("Not replayed: the differences above can change the results. Re-run with --allow-env-change to replay "
              "anyway (both environments are recorded with the replay).")
        sys.exit(3)
    check["confirmed"] = True
recipe = json.loads((here / "recipe.json").read_text())
store = ArtifactStore(out)
if recipe.get("flow"):
    fcs = sorted(data.glob("*.fcs"))
    if fcs:
        fs = replay(recipe["flow"], fcs, store)
        fs.population_table()
for name, p in recipe.get("plates", {{}}).items():
    od = elisa.read_grid_or_long(data / p["plate_file"])
    layout = elisa.read_grid_or_long(data / p["layout_file"], "label")
    elisa.ElisaPlate(store, name, od, layout, p["standards"], p["dilution"], p["units"]).analyze()
assays = recipe.get("assays") or {{}}
if assays.get("scrna"):
    from benchanalyst.assays import scrna
    scrna.replay(assays["scrna"], data, store)
projections = []
if assays.get("ihc3d"):
    from benchanalyst.assays import ihc3d
    projections = ihc3d.replay(assays["ihc3d"], data, store).projection_paths()
if assays.get("ihc"):
    from benchanalyst.assays import ihc
    ihc.replay(assays["ihc"], ihc.find_images(data) + projections, store)
if assays.get("qpcr"):
    from benchanalyst.assays import qpcr
    qpcr.replay(assays["qpcr"], data, store)
if assays.get("platereader"):
    from benchanalyst.assays import platereader
    platereader.replay(assays["platereader"], data, store)
if assays.get("westernblot"):
    from benchanalyst.assays import westernblot
    westernblot.replay(assays["westernblot"], data, store)
if assays.get("bulkrna"):
    from benchanalyst.assays import bulkrna
    bulkrna.replay(assays["bulkrna"], data, store)
if assays.get("proteomics"):
    from benchanalyst.assays import proteomics
    proteomics.replay(assays["proteomics"], data, store)
if assays.get("multiplex"):
    from benchanalyst.assays import multiplex
    multiplex.replay(assays["multiplex"], data, store)
if assays.get("gel"):  # DNA gels
    from benchanalyst.assays import gel
    gel.replay(assays["gel"], data, store)
# survival / tumour growth (begin)
if assays.get("survival"):
    from benchanalyst.assays import survival
    survival.replay(assays["survival"], data, store)
# survival / tumour growth (end)
if recipe.get("custom_steps") and "--skip-custom" not in sys.argv:
    # custom steps (code written during the analysis, not validated): re-run in the sandbox with the recorded code,
    # which must match its recorded sha256; extra packages the scientist approved for them (EXTENSIONS) are rebuilt
    # from their exact pins in BioAnalyst's extensions environment, never in this Python's own
    EXTENSIONS = {_extensions_text(ws)}
    if EXTENSIONS:
        print("extra packages (approved for custom steps):", ", ".join(f"{{e['name']}}=={{e['version']}}" for e in EXTENSIONS))
    from benchanalyst.custom_step import replay_steps
    for r in replay_steps(recipe["custom_steps"], data, store):
        print("custom step", r["name"], "replayed" if r["ok"] else "NOT replayed: " + str(r["error"]))
# --- calcium imaging (assays/calcium.py) ---
if assays.get("calcium"):
    from benchanalyst.assays import calcium
    calcium.replay(assays["calcium"], data, store)
# --- end calcium imaging ---
if recipe.get("study"):
    # group statistics (record_conditions, compare_groups, ratio_test, ...) re-run on the replayed values
    from benchanalyst.study_replay import replay as replay_study
    sheet = (here / "sheet.md").read_text() if (here / "sheet.md").exists() else ""
    for r in replay_study(recipe["study"], data, store, assays, sheet):
        if not r["ok"]:
            print("study step", r["tool"], r["name"] or "", "NOT replayed:", r["error"])
# multiplicity-adjusted p-values across the session's tests, from the replayed p-values
from benchanalyst.study_replay import replay_session_adjustments
replay_session_adjustments(here, store)
env.write_run_record(out, replay=env.replay_block(here, check["recorded"], check), recipe_from=here)
print("artifacts written to", out)
'''
    (ws.out_dir / "reproduce.py").write_text(script)


def _extensions_text(ws):
    """The approved extra packages of the run's custom steps, as a Python literal for reproduce.py."""
    try:
        from .extensions import from_recipe
        pins = [{"name": e["name"], "version": e["version"]} for e in from_recipe({"custom_steps": ws.custom_steps})]
    except Exception:  # noqa: BLE001 - reproduce.py still replays; the steps carry their pins
        pins = []
    return repr(pins)


def copy_inputs(src, dst):
    """Copy the user's files into a run directory (the agent never writes into the originals)."""
    dst = Path(dst)
    dst.mkdir(parents=True, exist_ok=True)
    for p in Path(src).iterdir():
        if p.is_file():
            shutil.copy(p, dst / p.name)


# Tool modules that register themselves with @tool when imported.
from . import tools_study  # noqa: E402,F401
from . import tools_statsguide  # noqa: E402,F401  (stats_advice: the statistics guide)
from . import tools_ratio  # noqa: E402,F401  (ratio_test: counts against expected ratios)
from . import tools_ihc  # noqa: E402,F401
from . import tools_scrna  # noqa: E402,F401
from . import tools_review  # noqa: E402,F401
from . import tools_qpcr  # noqa: E402,F401
from . import tools_platereader  # noqa: E402,F401
from . import tools_westernblot  # noqa: E402,F401
from . import tools_checkpoints  # noqa: E402,F401
from . import tools_ihc3d  # noqa: E402,F401
# bulk RNA-seq and proteomics (shared DE core: assays/omics_de.py)
from . import tools_bulkrna  # noqa: E402,F401
from . import tools_proteomics  # noqa: E402,F401
from . import tools_omics_review  # noqa: E402,F401
from . import tools_multiplex  # noqa: E402,F401
from . import tools_gel  # noqa: E402,F401  (DNA gels: gel_ tools, review_gel)
from . import tools_survival  # noqa: E402,F401  (survival / tumour growth)
from . import tools_custom  # noqa: E402,F401
from . import trace  # noqa: E402,F401  (data trace: inputs.json check at verify, trace.py)
from . import forensics  # noqa: E402,F401  (checks on the uploaded data itself, at preflight and verify)
from . import integrity_checks  # noqa: E402,F401  (fabrication routes found by eval/redteam: exclusions, claims)
from . import tools_calcium  # noqa: E402,F401  (calcium imaging)
