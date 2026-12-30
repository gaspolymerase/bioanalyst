"""Who decides: for each kind of decision an analysis makes, the scientist ("I decide"), the AI with the scientist's
confirmation ("AI suggests, I confirm") or the AI alone ("AI decides").

Kinds of decision: gates and thresholds, QC and exclusions, segmentation, curve models and fits, reference choices
(genes, controls), naming (scRNA cell types) and statistics. Each tool the agent can call that makes one of these
decisions is listed in OP_KIND; every other tool (loading files, describing a channel, writing a table) is not a
decision and always runs as called.

Where the mode comes from, the first that says wins:
  1. the step itself (the bench's small control on a step: decide.json "steps", or the manual session's step),
  2. the analysis (the start sheet: decide.json "analysis", {"*": mode} or {kind: mode}),
  3. the lab, for this assay (Settings: whodecides.json "assays"),
  4. the lab, for this kind (whodecides.json "lab"),
  5. the "Confirm ... with me" switch that covers it (settings.py; on = AI suggests, I confirm; off = AI decides): the
     review checkpoints are the assisted mode of their decisions,
  6. AI decides.

In an AI run the Decider (agent.py calls it instead of tools.execute when the run has one) applies the modes:
  - "I decide": the call is held and the scientist sets the decision through the review machinery (a "decide" card
    with the step's form, filled from the data); the step runs with the scientist's values, recorded as theirs.
  - "AI suggests, I confirm": a decision with a review checkpoint of its own (flow gates, qPCR, plates, ...) keeps that
    checkpoint; any other is shown as a confirm card with the AI's values (Confirm, change, or send back).
  - "AI decides": the call runs as the AI made it.
Batch runs, the CLI and the evaluation have no Decider and no decide map: they are unchanged.

Every recorded step has an actor: "scientist" (you), "ai" (AI), "ai_confirmed" (AI suggested, you confirmed); a step
the scientist changed from an AI suggestion is "scientist" with from_suggestion. actors(run_dir) gives them aligned
with revise._calls (explicit actors from the trajectory, then the review decisions), and decisions_text writes the
methods sentences ("The scientist set the CD3 cut for T at 2.5.").

    KINDS, MODES, ASSAYS, OP_KIND
    load(home) / save(home, doc) -> the lab's who-decides document
    resolve(doc, settings, analysis=None) -> {assay: {kind: {"mode", "source"}}}
    mode_for(decide, op, args, assay=None) -> (mode, kind) for a call
    legacy_settings(decide) -> the "Confirm ... with me" switches that follow from it (for the agent's review tools)
    Decider(ws, decide, ...) -> callable(name, args) -> (result text, is_error); .take() -> fields for the trajectory
    actors(run_dir) -> [{"actor", "from_suggestion"}] aligned with revise._calls(run_dir)
    decision_phrase(op, args) -> "the CD3 cut for T at 2.5"
    decisions_text(run_dir) -> the methods paragraph, or "" when the run records no actors
"""

import json
import re
import threading
import time
from pathlib import Path

KINDS = (
    ("gates", "Gates and thresholds",
     "Where populations, positive cells, ROIs or events are cut: flow gates, marker and event thresholds."),
    ("qc", "QC and exclusions", "Which samples, wells, lanes, cells or genes are left out, and the quality cut-offs."),
    ("segmentation", "Segmentation", "Finding the objects: nuclei, cells, ROIs, lanes and bands."),
    ("curves", "Curve models and fits", "Standard curves and dose-response fits: model, weighting, plateaus, ladders."),
    ("reference", "Reference choices", "Reference genes, control groups, loading controls and calibrators."),
    ("naming", "Naming", "What clusters are called: single-cell cell types."),
    ("statistics", "Statistics", "Which test compares the groups, with which design."),
)
KIND_LABEL = {k: lab for k, lab, _ in KINDS}
KIND_HELP = {k: h for k, _, h in KINDS}
MODES = (("manual", "I decide"), ("assisted", "AI suggests, I confirm"), ("auto", "AI decides"))
MODE_LABEL = dict(MODES)
ACTORS = {"scientist": "you", "ai": "AI", "ai_confirmed": "AI suggested, you confirmed"}

# assays and the kinds of decision their analyses make
ASSAYS = (
    ("flow", "Flow cytometry", ("gates", "qc", "statistics")),
    ("elisa", "ELISA", ("curves", "qc", "statistics")),
    ("platereader", "Plate reader", ("curves", "qc", "reference", "statistics")),
    ("qpcr", "qPCR", ("qc", "reference", "curves", "statistics")),
    ("westernblot", "Western blot", ("segmentation", "qc", "reference", "statistics")),
    ("gel", "DNA gels", ("segmentation", "qc", "curves")),
    ("ihc", "Images", ("segmentation", "gates", "qc", "curves", "statistics")),
    ("ihc3d", "3-D images", ("segmentation", "gates", "qc", "statistics")),
    ("calcium", "Calcium imaging", ("segmentation", "gates", "qc", "statistics")),
    ("scrna", "Single-cell RNA-seq", ("qc", "naming", "statistics")),
    ("bulkrna", "Bulk RNA-seq", ("qc", "statistics")),
    ("proteomics", "Proteomics", ("qc", "statistics")),
    ("multiplex", "Multiplex immunoassays", ("curves", "qc", "statistics")),
    ("survival", "Survival and tumour growth", ("qc", "statistics")),
)
ASSAY_LABEL = {a: lab for a, lab, _ in ASSAYS}
ASSAY_KINDS = {a: ks for a, _, ks in ASSAYS}

OP_KIND = {}
for _kind, _ops in {
    "gates": ("flow_gate", "flow_gate_2d", "ihc_positive_cells", "ihc_positive_combinations", "ihc_stained_area",
              "ihc_count_objects", "ihc3d_positive", "ihc3d_count_spots", "calcium_events"),
    "qc": ("exclude_samples", "plate_qc", "ihc_qc", "ihc3d_qc", "scrna_filter", "bulk_filter", "bulk_qc",
           "prot_filter", "prot_impute", "qpcr_melt_curves", "calcium_traces"),
    "segmentation": ("ihc_segment", "ihc3d_segment", "calcium_detect_rois", "wb_detect_lanes", "wb_detect_bands",
                     "gel_detect_lanes", "gel_detect_bands"),
    "curves": ("elisa_analyze", "plate_dose_response", "plate_protein_quant", "plate_kinetic", "qpcr_standard_curve",
               "qpcr_absolute_quantification", "multiplex_analyze", "gel_ladder", "ihc_dose_response"),
    "reference": ("qpcr_relative_expression", "qpcr_reference_stability", "plate_reporter", "wb_normalize",
                  "wb_total_protein"),
    "naming": ("scrna_annotate",),
    "statistics": ("compare_groups", "scrna_pseudobulk_de", "scrna_composition", "bulk_de", "prot_de",
                   "multiplex_compare_groups", "survival_km", "survival_cox", "tumour_tgi", "tumour_mixed_model",
                   "tumour_time_to_threshold", "survival_rmst", "ratio_test"),
}.items():
    for _op in _ops:
        OP_KIND[_op] = _kind
del _kind, _ops, _op

# the "Confirm ... with me" switches (settings.py) and the decisions their review checkpoints cover
LEGACY = {
    "flow.review_gates": ("flow", ("gates",)),
    "scrna.review_labels": ("scrna", ("naming",)),
    "qpcr.review": ("qpcr", ("qc", "reference", "curves")),
    "platereader.review": ("platereader", ("qc", "curves")),
    "ihc.review_cells": ("ihc", ("gates", "qc")),
    "wb.review": ("westernblot", ("segmentation", "qc")),
    "gel.review": ("gel", ("segmentation", "qc")),
    "multiplex.review": ("multiplex", ("curves", "qc")),
    "calcium.review": ("calcium", ("segmentation", "qc")),
    "bulkrna.review": ("bulkrna", ("qc", "statistics")),
    "proteomics.review": ("proteomics", ("qc", "statistics")),
    "survival.review": ("survival", ("qc",)),
}
REVIEWED = {(a, k) for a, ks in LEGACY.values() for k in ks}

_PREFIX_ASSAY = {"plate": "platereader", "wb": "westernblot", "bulk": "bulkrna", "prot": "proteomics",
                 "tumour": "survival", "study": None, "custom": None}
_LOCK = threading.Lock()


class DecideError(ValueError):
    pass


def assay_of(op, default=None):
    """The assay a tool belongs to (step_meta's assay, in this module's names); default for the shared study steps."""
    from . import step_meta as sm
    a = sm.meta_for(op).assay if op else ""
    a = _PREFIX_ASSAY.get(a, a)
    return a or default


# ------------------------------------------------------------------ the lab's document
def _path(home):
    return Path(home) / "whodecides.json"


def _check_mode(m, where):
    if m not in MODE_LABEL:
        raise DecideError(f"{where}: choose one of {', '.join(MODE_LABEL)}")
    return m


def clean(doc):
    """A checked copy of {"lab": {kind: mode}, "assays": {assay: {kind: mode}}}; empty values are dropped."""
    doc = doc or {}
    out = {"lab": {}, "assays": {}}
    for k, m in (doc.get("lab") or {}).items():
        if m in (None, ""):
            continue
        if k not in KIND_LABEL:
            raise DecideError(f"unknown kind of decision {k!r}")
        out["lab"][k] = _check_mode(m, KIND_LABEL[k])
    for a, kinds in (doc.get("assays") or {}).items():
        if a not in ASSAY_LABEL:
            raise DecideError(f"unknown assay {a!r}")
        for k, m in (kinds or {}).items():
            if m in (None, ""):
                continue
            if k not in KIND_LABEL:
                raise DecideError(f"unknown kind of decision {k!r}")
            out["assays"].setdefault(a, {})[k] = _check_mode(m, f"{ASSAY_LABEL[a]}, {KIND_LABEL[k]}")
    return out


def clean_analysis(over):
    """A per-analysis choice: None, a mode for everything ({"*": mode}) or {kind: mode}."""
    if not over:
        return {}
    if isinstance(over, str):
        over = {"*": over}
    out = {}
    for k, m in over.items():
        if m in (None, ""):
            continue
        if k != "*" and k not in KIND_LABEL:
            raise DecideError(f"unknown kind of decision {k!r}")
        out[k] = _check_mode(m, "this analysis" if k == "*" else KIND_LABEL[k])
    return out


def load(home):
    p = _path(home)
    try:
        return clean(json.loads(p.read_text()))
    except (OSError, json.JSONDecodeError, DecideError):
        return {"lab": {}, "assays": {}}


def save(home, doc):
    doc = clean(doc)
    p = _path(home)
    p.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        tmp = p.with_name(".whodecides.json.tmp")
        tmp.write_text(json.dumps(doc, indent=1, sort_keys=True))
        tmp.replace(p)
    return doc


# ------------------------------------------------------------------ resolving a mode
def _legacy_mode(assay, kind, settings):
    for key, (a, kinds) in LEGACY.items():
        if a == assay and kind in kinds:
            from . import settings as sett
            dflt = sett.BY_KEY[key].default if key in sett.BY_KEY else True
            on = (settings or {}).get(key, dflt if dflt is not None else True)
            return ("assisted" if on else "auto"), key
    return None, None


def one(doc, assay, kind, settings=None, analysis=None):
    """{"mode", "source"} for one assay and kind (source: analysis, assay, lab, setting:<key>, default)."""
    analysis = analysis or {}
    if kind in analysis:
        return {"mode": analysis[kind], "source": "analysis"}
    if "*" in analysis:
        return {"mode": analysis["*"], "source": "analysis"}
    doc = doc or {}
    m = ((doc.get("assays") or {}).get(assay) or {}).get(kind)
    if m:
        return {"mode": m, "source": "assay"}
    m = (doc.get("lab") or {}).get(kind)
    if m:
        return {"mode": m, "source": "lab"}
    m, key = _legacy_mode(assay, kind, settings)
    if m:
        return {"mode": m, "source": f"setting:{key}"}
    return {"mode": "auto", "source": "default"}


def resolve(doc, settings=None, analysis=None):
    """Every assay's kinds with their mode in force and where it comes from."""
    analysis = clean_analysis(analysis)
    return {a: {k: one(doc, a, k, settings, analysis) for k in ks} for a, ks in ASSAY_KINDS.items()}


def chosen(decide):
    """True when anything in the map was chosen in Who decides (the analysis, the lab), not only taken from the review
    switches or the default: only then does a run carry the map."""
    return any(v["source"] in ("analysis", "assay", "lab") for kinds in (decide or {}).values() for v in kinds.values())


def explicit(decide):
    """True when the map asks for anything an AI run does not do already (a manual decision, or an assisted one with
    no review checkpoint of its own): only then does a run need a Decider."""
    for a, kinds in (decide or {}).items():
        for k, v in kinds.items():
            if v["mode"] == "manual" or (v["mode"] == "assisted" and (a, k) not in REVIEWED):
                return True
    return False


def mode_for(decide, op, args=None, assay=None, steps=None):
    """(mode, kind) for a call: its step's own mode first (steps: {"op|name": mode}), else its kind's for its assay;
    ("auto", None) for a call that is not a decision."""
    kind = OP_KIND.get(op)
    if kind is None:
        return "auto", None
    key = step_key(op, args)
    if steps and key in steps:
        return steps[key], kind
    a = assay_of(op, assay) or assay
    got = ((decide or {}).get(a) or {}).get(kind)
    if got is None:                          # a kind this assay does not list: the lab's default for the kind
        got = next((v.get(kind) for v in (decide or {}).values() if kind in v), None)
    return (got or {}).get("mode", "auto"), kind


def step_key(op, args):
    """A step's identity across replays and versions: the tool and the population, plate or name it makes."""
    args = args or {}
    for k in ("name", "plate", "blot", "gel"):
        if args.get(k):
            return f"{op}|{args[k]}"
    return op


def legacy_settings(decide):
    """The review switches that follow from the decide map, where an explicit choice covers them: a review checkpoint
    is the assisted mode of its decisions, so it is on when one of them is assisted, off when they are all decided by
    the scientist (the Decider asks per step) or by the AI. Switches no explicit choice covers are left as set."""
    out = {}
    for key, (a, kinds) in LEGACY.items():
        got = [((decide or {}).get(a) or {}).get(k) for k in kinds]
        got = [g for g in got if g]
        if not got or all(g["source"].startswith("setting:") or g["source"] == "default" for g in got):
            continue
        out[key] = any(g["mode"] == "assisted" for g in got)
    return out


def table(doc, settings=None):
    """For the Settings page: kinds and modes with their labels, the lab's choices, and each assay's kinds in force."""
    eff = resolve(doc, settings)
    return {"kinds": [{"key": k, "label": lab, "help": h} for k, lab, h in KINDS],
            "modes": [{"key": k, "label": lab} for k, lab in MODES],
            "assays": [{"key": a, "label": lab, "kinds": list(ks)} for a, lab, ks in ASSAYS],
            "lab": dict((doc or {}).get("lab") or {}), "assay_values": dict((doc or {}).get("assays") or {}),
            "effective": eff, "legacy": {k: {"assay": a, "kinds": list(ks)} for k, (a, ks) in LEGACY.items()}}


def source_words(src):
    if src == "analysis":
        return "set for this analysis"
    if src == "assay":
        return "the lab's choice for this assay"
    if src == "lab":
        return "the lab's choice for this kind"
    if src and src.startswith("setting:"):
        from . import settings as sett
        s = sett.BY_KEY.get(src.split(":", 1)[1])
        return f"from “{s.label}”" if s else "from a review switch"
    return "the default"


# ------------------------------------------------------------------ the run's own record (decide.json)
def run_doc(run_dir):
    try:
        return json.loads((Path(run_dir) / "decide.json").read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def write_run_doc(run_dir, doc):
    p = Path(run_dir) / "decide.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(".decide.json.tmp")
    tmp.write_text(json.dumps(doc, indent=1, default=str))
    tmp.replace(p)
    return doc


def set_step_mode(run_dir, op, args, mode):
    """The bench's control on one step: who decides it from now on (None: back to its kind's mode)."""
    if mode not in (None, "") and mode not in MODE_LABEL:
        raise DecideError(f"choose one of {', '.join(MODE_LABEL)}")
    doc = run_doc(run_dir)
    steps = dict(doc.get("steps") or {})
    key = step_key(op, args)
    if mode in (None, ""):
        steps.pop(key, None)
    else:
        steps[key] = mode
    doc["steps"] = steps
    return write_run_doc(run_dir, doc)


# ------------------------------------------------------------------ the form a decision is made with
def request_for(ws, op, args, mode, kind, reason=""):
    """The review request of a held decision: the step in words, its form (filled from the data, the AI's values in
    it when it suggests, its structure only when the scientist decides), and the data hints."""
    from . import manual
    from . import step_meta as sm
    m = sm.meta_for(op)
    form = manual.form_for(ws, op, args, blank_decisions=(mode == "manual"))
    title = sm.plain_name(m, args)
    try:
        lk = manual.look(ws, op, args)              # the data the decision is made on (a cut's histogram, valleys)
    except Exception:  # noqa: BLE001 - the form works without it
        lk = None
    return {"kind": "decide", "mode": mode, "decision_kind": kind, "kind_label": KIND_LABEL.get(kind, kind),
            "op": op, "title": title, "form": form, "proposed": args if mode == "assisted" else None, "look": lk,
            "structure": manual.structure_of(op, args), "note": (reason or "")[:600],
            "help": ("You decide this step: set its values and run it. The AI waits." if mode == "manual" else
                     "The AI suggests these values: confirm them, change them, or send the step back.")}


class Decider:
    """Applies the decide map to an AI run's calls (agent.py calls it in place of tools.execute). Records who decided
    each call and, when the scientist changed it, the arguments it ran with (.take(), for the trajectory)."""

    def __init__(self, ws, decide, steps=None, assay=None, given=None):
        self.ws, self.decide, self.steps, self.assay = ws, decide or {}, dict(steps or {}), assay
        self.given = given or {}          # {step key: (step number, words)} the scientist did: kept unless asked
        self._last = {}
        self.reason = ""

    def take(self):
        got, self._last = self._last, {}
        return got

    def _run(self, name, args, actor=None, ran_args=None, extra=None):
        from . import tools as T
        text, err = T.execute(self.ws, name, args)
        if not err:
            rec = {}
            if actor and actor != "ai":
                rec["actor"] = actor
            if ran_args is not None:
                rec["args"] = json.dumps(ran_args, default=str)
            rec.update(extra or {})
            self._last = rec
            self.ws.actors.append({"tool": name, "actor": actor or "ai", "args": args,
                                   **({"from_suggestion": True} if (extra or {}).get("from_suggestion") else {})})
        return text, err

    def __call__(self, name, args):
        from . import tools as T
        g = self.given.get(step_key(name, args))
        if g is not None and name not in ("acknowledge",):
            n, words, gargs = g
            same = json.dumps(args, sort_keys=True, default=str) == json.dumps(gargs, sort_keys=True, default=str)
            if not same or re.search(r"_load(_kinetic)?$", name):
                return (f"error: the scientist did this step (step {n}: {words}); it is given. Keep it as it is: do "
                        "not redo or change it. If a finding contradicts it, call ask_user with the change you "
                        "propose and why."), True
        here = self.assay or _ws_assay(self.ws)
        mode, kind = mode_for(self.decide, name, args, here, self.steps)
        a = assay_of(name, here) or here
        if mode == "auto" or kind is None or (mode == "assisted" and (a, kind) in REVIEWED and
                                              step_key(name, args) not in self.steps):
            return self._run(name, args)
        if self.ws.review_handler is None:
            if mode == "manual":
                return ("error: the scientist decides this step (" + KIND_LABEL[kind].lower() + ") and nobody is "
                        "there to set it; leave it out and say so in the report."), True
            return self._run(name, args)
        from .tools_review import _ask
        request = request_for(self.ws, name, args, mode, kind, self.reason)
        try:
            request, response = _ask(self.ws, request)
        except T.ToolError as e:
            return f"error: {e}", True
        if response is None:
            if mode == "manual":
                return ("error: the scientist decides this step and did not answer; do not run it yourself. Leave it "
                        "out and say in the report that it was not decided."), True
            return self._run(name, args)
        decision = response.get("decision")
        if decision == "reject":
            why = response.get("comment") or "no reason given"
            return (f"error: the scientist sent this step back: {why}. Change it as they say, or ask_user."), True
        new = response.get("args")
        if decision == "approve" or not isinstance(new, dict):
            if mode == "manual":
                return "error: the scientist decides this step: their values are needed (decision adjust with args)", True
            return self._run(name, args, actor="ai_confirmed")
        from . import manual
        try:
            new = manual.check_args(self.ws, name, new)
        except manual.ManualError as e:
            return f"error: the scientist's values for this step do not fit: {e}", True
        same = json.dumps(new, sort_keys=True, default=str) == json.dumps(args, sort_keys=True, default=str)
        if mode == "assisted" and same:
            return self._run(name, args, actor="ai_confirmed")
        text, err = self._run(name, new, actor="scientist", ran_args=new,
                              extra={"from_suggestion": True} if mode == "assisted" else None)
        if not err:
            note = ("the scientist set this step's values themselves (they decide " + KIND_LABEL[kind].lower()
                    + "): use the values in this result")
            text = text + f"\n(note: {note})" if not text.lstrip().startswith("{") else \
                json.dumps({"scientist_decided": note, **json.loads(text)}) if _is_obj(text) else text
        return text, err


def _ws_assay(ws):
    """The assay a workspace is analysing (for the shared steps: exclusions, group comparisons)."""
    if getattr(ws, "flow", None) is not None:
        return "flow"
    if getattr(ws, "plates", None):
        return "elisa"
    for a in (getattr(ws, "assays", None) or {}):
        return a
    return None


def _is_obj(text):
    try:
        return isinstance(json.loads(text), dict)
    except (json.JSONDecodeError, TypeError):
        return False


# ------------------------------------------------------------------ who did each recorded step
def _events(run_dir):
    tp = Path(run_dir) / "trajectory.jsonl"
    if not tp.exists():
        return []
    out = []
    for line in tp.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def explicit_actors(run_dir):
    """[(tool, args, actor or None, from_suggestion)] for the run's successful calls, in revise._calls order."""
    pending, out = {}, []
    for e in _events(run_dir):
        if e.get("event") == "assistant":
            pending = {}
            for c in e.get("tool_calls") or []:
                pending.setdefault(c["function"]["name"], []).append((c["function"]["arguments"], e.get("actor")))
        elif e.get("event") == "tool":
            got = pending[e["name"]].pop(0) if pending.get(e["name"]) else None
            if got is None or e.get("is_error"):
                continue
            args_text, a_actor = got
            if "args" in e:
                args_text = e["args"]
            try:
                args = json.loads(args_text or "{}")
            except (json.JSONDecodeError, TypeError):
                continue
            out.append((e["name"], args, e.get("actor") or a_actor, bool(e.get("from_suggestion"))))
    return out


def _review_upgrades(run_dir, calls):
    """Actors the review checkpoints imply: an approved review confirms the AI's decisions it covers; a changed one
    makes the decisions it changed the scientist's."""
    run_dir = Path(run_dir)
    try:
        reviews = json.loads((run_dir / "reviews.json").read_text())
    except (OSError, json.JSONDecodeError):
        reviews = []
    if not reviews:
        return {}
    kind_ops = {"gates": ("flow_gate", "flow_gate_2d"), "plate": ("plate_dose_response", "plate_protein_quant",
                                                                  "plate_qc", "plate_reporter", "plate_kinetic"),
                "qpcr": ("qpcr_load", "qpcr_relative_expression", "qpcr_standard_curve", "qpcr_melt_curves"),
                "cells": ("ihc_positive_cells", "ihc_positive_combinations", "ihc_qc"),
                "blot": ("wb_detect_lanes", "wb_detect_bands", "wb_quantify", "wb_normalize"),
                "labels": ("scrna_annotate",), "gel": ("gel_detect_lanes", "gel_detect_bands", "gel_genotype"),
                "multiplex": ("multiplex_analyze",), "calcium": ("calcium_detect_rois", "calcium_events"),
                "survival": ("survival_load",), "omics": ("bulk_de", "prot_de")}
    up = {}
    for r in reviews:
        req, resp = r.get("request") or {}, r.get("response") or None
        kind = req.get("kind")
        if resp is None or kind not in kind_ops:
            continue
        changed = {c.get("gate") for c in resp.get("changes") or [] if isinstance(c, dict)}
        for i, (name, args, actor, _) in enumerate(calls):
            if name not in kind_ops[kind] or actor not in (None, "ai"):
                continue
            if resp.get("decision") == "approve":
                up.setdefault(i, "ai_confirmed")
            elif resp.get("decision") == "adjust":
                if kind == "gates":
                    up[i] = "scientist" if args.get("name") in changed else up.get(i, "ai_confirmed")
                else:
                    up[i] = "scientist"
    return up


def actors(run_dir):
    """[{"actor", "from_suggestion"}] for each successful recorded call (revise._calls order). A call with no actor of
    its own was made by the AI (or is a replay of one); the review decisions then confirm or change it."""
    calls = explicit_actors(run_dir)
    up = _review_upgrades(run_dir, calls)
    out = []
    for i, (name, args, actor, fs) in enumerate(calls):
        out.append({"actor": actor or up.get(i) or "ai", "from_suggestion": fs})
    return out


def has_actors(run_dir):
    """The run records who decided (a manual step, a hand-over, a decide card or a version that changed a step)."""
    if (Path(run_dir) / "manual.json").exists() or (Path(run_dir) / "decide.json").exists():
        return True
    return any(a is not None for _, _, a, _ in explicit_actors(run_dir))


# ------------------------------------------------------------------ the methods sentences
def _thr_words(th):
    from . import step_meta as sm
    if th in (None, "auto"):
        return "at the deepest density valley"
    if th == "auto_batch":
        return "at one automatic threshold for the batch"
    if isinstance(th, dict):
        return "per sample (" + ", ".join(f"{k} {sm.fmt(v)}" for k, v in list(th.items())[:6]) + ")"
    return f"at {sm.fmt(th)}"


def _chan_words(ch):
    s = str(ch or "")
    return s.split()[0] if " " in s else s


def decision_phrase(op, args):
    """What a step decided, as the object of "set" / "chose" ("the CD3 cut for T at 2.5")."""
    from . import step_meta as sm
    args = args or {}
    if op == "flow_gate":
        rules = args.get("rules") or []
        parts = [f"the {_chan_words(r.get('channel'))} cut {_thr_words(r.get('threshold', 'auto'))}" for r in rules]
        cut = " and ".join(parts) if parts else "the cut"
        name = args.get("name")
        return cut.replace(" cut ", f" cut for {name} ", 1) if name and parts else cut
    if op == "flow_gate_2d":
        return f"the {args.get('name')} gate shape on {args.get('x')} against {args.get('y')}"
    if op == "compare_groups":
        from . import stats as stats_mod
        d = args.get("design")
        test = stats_mod.DESIGN_TESTS.get(d, "test chosen from the design")
        return f"the {test} for {str(args.get('name') or 'the comparison').replace('_', ' ')}"
    if op == "exclude_samples":
        return f"to leave out {', '.join(map(str, args.get('samples') or []))}" + \
            (f" ({args['reason']})" if args.get("reason") else "")
    if op == "qpcr_relative_expression":
        bits = []
        if args.get("reference_genes"):
            rg = args["reference_genes"]
            bits.append("reference gene" + ("s " if isinstance(rg, list) and len(rg) > 1 else " ")
                        + (", ".join(rg) if isinstance(rg, list) else str(rg)))
        if args.get("control_group"):
            bits.append(f"the control group {args['control_group']}")
        if args.get("method"):
            bits.append(f"the {args['method']} method")
        return " and ".join(bits) or "the relative quantification"
    if op == "elisa_analyze":
        return "the standard curve (4PL)" + (f" with a sample dilution of {sm.fmt(args['dilution'])}"
                                             if args.get("dilution") not in (None, 1) else "")
    if op == "scrna_annotate":
        mp = args.get("mapping") or {}
        return "the cell-type names" + (" (" + ", ".join(f"cluster {k}: {v}" for k, v in list(mp.items())[:5]) + ")"
                                        if mp else (" suggested from the markers" if args.get("accept_suggested") else ""))
    m = sm.meta_for(op)
    keys = [p for p in m.params if p.adjustable and p.key in args and p.type in ("number", "integer", "choice",
                                                                                   "boolean", "text")]
    name = sm.plain_name(m, args)
    words = ", ".join(f"{p.name.lower()} {sm.fmt(args[p.key])}{(' ' + p.unit) if p.unit else ''}" for p in keys[:4])
    return f"{name[0].lower() + name[1:]}" + (f" ({words})" if words else "")


def sentence(actor, op, args, from_suggestion=False):
    what = decision_phrase(op, args)
    if actor == "scientist":
        return f"The scientist set {what}" + (", changing the AI's suggestion." if from_suggestion else ".")
    if actor == "ai_confirmed":
        return f"The AI suggested {what} and the scientist confirmed it."
    return f"The AI chose {what}."


def decisions(run_dir):
    """[{"n", "tool", "actor", "from_suggestion", "kind", "sentence"}] for the decisions the run recorded."""
    calls = explicit_actors(run_dir)
    acts = actors(run_dir)
    out = []
    for i, ((name, args, _, _), a) in enumerate(zip(calls, acts)):
        if name not in OP_KIND:
            continue
        out.append({"n": i, "tool": name, "actor": a["actor"], "from_suggestion": a["from_suggestion"],
                    "kind": OP_KIND[name], "sentence": sentence(a["actor"], name, args, a["from_suggestion"])})
    return out


def decisions_text(run_dir):
    """The methods paragraph naming who decided each step; "" for a run that records no actors (an AI run made
    before, a batch run), so their methods are unchanged."""
    if not has_actors(run_dir):
        return ""
    got = decisions(run_dir)
    if not got:
        return ""
    counts = {k: sum(1 for d in got if d["actor"] == k) for k in ACTORS}
    n = len(got)
    was = lambda k: "was" if counts[k] == 1 else "were"  # noqa: E731
    head = []
    if counts["scientist"]:
        head.append(f"the scientist made {counts['scientist']} of the {n} analysis decision{'s' if n != 1 else ''} "
                    "by hand")
    if counts["ai_confirmed"]:
        head.append(f"{counts['ai_confirmed']} {was('ai_confirmed')} suggested by the AI and confirmed by the scientist")
    if counts["ai"]:
        head.append(f"{counts['ai']} {was('ai')} made by the AI")
    lead = ("; ".join(head) + ". ") if head else ""
    return (lead[:1].upper() + lead[1:]) + " ".join(d["sentence"] for d in got)


def summary(run_dir):
    """{"scientist": n, "ai": n, "ai_confirmed": n} over the run's decisions (the environment record's short form)."""
    got = decisions(run_dir)
    return {k: sum(1 for d in got if d["actor"] == k) for k in ACTORS}


def recipe_actors(ws_actors):
    """The workspace's actor list as recipe.json keeps it: tool, who, and the decision in words."""
    out = []
    for a in ws_actors or []:
        rec = {"tool": a.get("tool"), "actor": a.get("actor") or "ai"}
        if a.get("tool") in OP_KIND:
            rec["kind"] = OP_KIND[a["tool"]]
            rec["decision"] = decision_phrase(a["tool"], a.get("args") or {})
        if a.get("from_suggestion"):
            rec["from_suggestion"] = True
        if a.get("step"):
            rec["step"] = a["step"]
        out.append(rec)
    return out


def now():
    return round(time.time(), 2)


def strip_placeholders(text):
    return re.sub(r"\s{2,}", " ", re.sub(r"\{[^}]+\}", "", text)).strip()
