"""The two checkpoints of an interactive analysis (REDESIGN §3.2, §3.3): the agent works in three phases.

(a) intake: load the files, detect the assay, read the sheet, pre-fill the sample labels and call propose_labels.
    The scientist confirms (or edits) the labels: nothing is computed on unconfirmed labels.
(b) plan:   the agent may look at summaries (densities, scatter summaries, plate QC), but stores no results; it
    proposes the steps it will run, with their key parameters, through propose_plan, and the statistical test is
    chosen from the confirmed labels (stats.choose_design). The scientist confirms the plan, edits a parameter in
    place, adds, removes or reorders steps, or overrides the test.
(c) compute: the agent runs the confirmed plan. The harness, not the model, applies what the scientist decided:
    the confirmed labels are recorded as the conditions, each call that matches a plan step gets the confirmed
    parameters, and compare_groups uses the confirmed test.

The phases exist only in interactive web runs started with checkpoints on (AgentConfig.checkpoints). Batch runs,
the CLI and the frozen evaluation keep the single loop and never see these tools. The checkpoint itself goes through
the same review handler as the review cards (kinds "labels_sheet" and "plan"); labels.json and plan.json in the run
folder keep what was confirmed, and a new version made without the model (revise.regate) applies them again.
"""

import json
import re
import time

from . import stats as stats_mod
from .tools import INTERACTIVE_TOOLS, ToolError, tool

CHECKPOINT_TOOLS = {"propose_labels", "propose_plan"}
INTAKE_OK = re.compile(r"^(list_files|read_file|ask_user|record_conditions|propose_labels|flow_declare_panel|"
                       r"[a-z]+_load|[a-z]+_load_kinetic|list_artifacts)$")
PLAN_OK = re.compile(r"^(propose_plan|flow_tree|flow_set_transform|flow_compensate|[a-z_]+_summary|[a-z]+_qc|"
                     r"stats_advice)$")
REPLICATES = ("biological", "technical")
LABEL_FIELDS = ("group", "replicate", "control", "units", "pair")

CHECKPOINT_NOTE = """

This analysis has two checkpoints with the scientist; follow these phases in order.
1. Intake: load the files and read the sheet. Then call propose_labels with every sample and its group or condition,
   replicate type (biological or technical), control role (none, unstained, FMO, isotype, blank, standard), units and
   pair (the subject, when the same subject is in two groups), pre-filled from the sheet. Wait for the confirmed labels;
   nothing else can run before them. Do not call record_conditions yourself afterwards: the harness records them.
2. Plan: you may look at summaries (flow_channel_summary, flow_scatter_summary, *_qc, *_summary) but store no results.
   Then call propose_plan with the steps you will run, in order: for each step the tool, its arguments (thresholds
   as numbers where you chose them), a short title in the scientist's words and the key parameter (e.g. "CD4 > 2.8").
   Include compare_groups when groups are labeled. Wait for the confirmed plan.
3. Compute: run the confirmed plan in order, with the confirmed parameters (the harness applies them), then write
   the outputs, verify, acknowledge findings and finish.
"""


class CheckpointState:
    def __init__(self):
        self.phase = "intake"
        self.labels = None            # confirmed {sample: {group, replicate, control, units, pair}}
        self.plan = None              # confirmed {"steps": [...], "statistics": {...}}

    def gate(self, name):
        """None if the tool may run now, else the refusal the model reads."""
        if name in CHECKPOINT_TOOLS and name == "propose_labels" and self.phase != "intake":
            return "error: the labels are already confirmed; continue with the plan (propose_plan)."
        if self.phase == "intake" and not INTAKE_OK.match(name):
            return ("error: Labeling checkpoint first. Load the files and read the sheet, then call propose_labels "
                    "with every sample's group, replicate type, control role and units; the scientist confirms them "
                    "before anything is computed.")
        if self.phase == "plan" and not (PLAN_OK.match(name) or INTAKE_OK.match(name)) or \
                (self.phase == "plan" and name == "record_conditions"):
            return ("error: Plan checkpoint first. You may look at summaries now, but store no results: call "
                    "propose_plan with the steps you will run and their key parameters; the scientist confirms the "
                    "plan before compute runs.")
        return None


# ------------------------------------------------------------------ labels -> conditions
def conditions_from_labels(labels):
    """The conditions record_conditions gets for confirmed labels: the group (biological, non-control samples
    only, so controls and technical replicates are never compared), the pair as subject, and the control role."""
    out = {}
    for s, lb in (labels or {}).items():
        lb = lb or {}
        c = {k: str(v) for k, v in (lb.get("fields") or {}).items() if v not in (None, "")}
        control = lb.get("control") or "none"
        if lb.get("group") and control == "none" and (lb.get("replicate") or "biological") == "biological":
            c["group"] = str(lb["group"])
        elif control != "none":
            c["control"] = control
        if lb.get("pair"):
            c["subject"] = str(lb["pair"])
        if lb.get("units"):
            c["units"] = str(lb["units"])
        if c:
            out[str(s)] = c
    return out


def clean_labels(samples):
    out = {}
    for s, lb in (samples or {}).items():
        if not isinstance(lb, dict):
            raise ToolError(f"labels for {s} must be an object")
        control = str(lb.get("control") or "none")
        if control.lower() == "fmo":
            control = "FMO"
        elif control.lower() in stats_mod.CONTROL_ROLES:
            control = control.lower()
        rep = str(lb.get("replicate") or "biological").lower()
        out[str(s)] = {"group": str(lb.get("group") or "").strip(),
                       "replicate": rep if rep in REPLICATES else "biological",
                       "control": control if control in stats_mod.CONTROL_ROLES else "none",
                       "units": str(lb.get("units") or "").strip(), "pair": str(lb.get("pair") or "").strip(),
                       **({"fields": lb["fields"]} if isinstance(lb.get("fields"), dict) else {})}
    return out


def _detected_assay(ws):
    if ws.flow is not None:
        return "flow"
    if ws.plates:
        return "elisa"
    return next(iter(ws.assays), None)


@tool("Labeling checkpoint (interactive analyses): propose every sample's labels, pre-filled from the experiment "
      "sheet, and wait for the scientist to confirm them. samples: {name: {group, replicate (biological|technical), "
      "control (none|unstained|FMO|isotype|blank|standard), units, pair}}. Returns the confirmed labels and the "
      "statistical test they call for.",
      {"samples": {"type": "object", "additionalProperties": {"type": "object"}},
       "note": {"type": "string", "description": "one sentence for the scientist: what is uncertain"}},
      ["samples"])
def propose_labels(ws, samples, note=None):
    cp = ws.checkpoint
    if cp is None:
        raise ToolError("this analysis has no checkpoints")
    from .tools_study import known_samples
    proposed = clean_labels(samples)
    known = known_samples(ws)
    # only this analysis's samples: a name the loaded data does not have (copied from a sheet that also describes
    # other experiments) is not offered to the scientist
    not_loaded = sorted(s for s in proposed if known and s not in known)
    proposed = {s: v for s, v in proposed.items() if s not in not_loaded}
    for s in sorted(known - set(proposed)):
        proposed[s] = {"group": "", "replicate": "biological", "control": "none", "units": "", "pair": ""}
    request = {"kind": "labels_sheet", "title": "Confirm the sample labels", "samples": proposed,
               "assay": _detected_assay(ws), "note": note or "",
               "help": "Check each sample's group, replicate type and control role. Nothing is computed until you "
                       "confirm.", "choice": stats_mod.choose_design(proposed)}
    from .tools_review import _ask
    request, response = _ask(ws, request)
    if response is not None and response["decision"] == "reject":
        return {"confirmed": False, "comment": response.get("comment") or "",
                "instruction": "The scientist sent the labels back: fix them as the comment says and call "
                               "propose_labels again."}
    final = clean_labels((response or {}).get("labels") or proposed) if response else proposed
    if known:
        final = {s: v for s, v in final.items() if s in known}
    cp.labels = final
    cp.phase = "plan"
    conds = conditions_from_labels(final)
    if conds:
        from .tools_study import record_conditions
        record_conditions(ws, conds)
    choice = stats_mod.choose_design(final)
    (ws.out_dir / "labels.json").write_text(json.dumps(
        {"samples": final, "confirmed": response is not None, "t": round(time.time(), 1), "statistics": choice},
        indent=1))
    return {"confirmed": True, "reviewed": response is not None, "labels": final, "conditions_recorded": conds,
            "statistics": choice, **({"not_in_the_data": not_loaded} if not_loaded else {}),
            "instruction": "Labels are final. Look at summaries if you need to (store no results), then call "
                           "propose_plan with the steps and their key parameters."
                           + ("" if response else " Nobody answered: say in the report that the labels were not "
                                                  "reviewed.")}


def _clean_steps(steps):
    out = []
    for i, st in enumerate(steps or []):
        if not isinstance(st, dict) or not st.get("tool"):
            raise ToolError("each step is {tool, args, title, param}")
        out.append({"id": st.get("id") or f"s{i + 1}", "tool": str(st["tool"]), "args": st.get("args") or {},
                    "title": str(st.get("title") or st["tool"].replace("_", " ")), "param": str(st.get("param") or "")})
    return out


@tool("Plan checkpoint (interactive analyses): propose the steps you will run, in order, and wait for the scientist "
      "to confirm them. steps: [{tool, args, title, param}] (param: the key parameter in words, e.g. 'CD4 > 2.8'). "
      "Returns the confirmed steps (the scientist may change parameters, add, remove or reorder steps) and the "
      "statistical test to use.",
      {"steps": {"type": "array", "items": {"type": "object"}},
       "note": {"type": "string", "description": "one sentence for the scientist: what to check"}},
      ["steps"])
def propose_plan(ws, steps, note=None):
    cp = ws.checkpoint
    if cp is None:
        raise ToolError("this analysis has no checkpoints")
    if cp.phase == "intake":
        raise ToolError("confirm the labels first (propose_labels)")
    proposed = _clean_steps(steps)
    choice = stats_mod.choose_design(cp.labels or {})
    request = {"kind": "plan", "title": "Confirm the analysis plan", "steps": proposed, "statistics": choice,
               "note": note or "", "assay": _detected_assay(ws),
               "help": "Edit a key parameter in place, or turn on Advanced to add, remove or reorder steps. Compute "
                       "runs when you confirm."}
    from .tools_review import _ask
    request, response = _ask(ws, request)
    if response is not None and response["decision"] == "reject":
        return {"confirmed": False, "comment": response.get("comment") or "",
                "instruction": "The scientist sent the plan back: change it as the comment says and call "
                               "propose_plan again."}
    final = _clean_steps((response or {}).get("steps")) if (response or {}).get("steps") else proposed
    design = ((response or {}).get("statistics") or {}).get("design")
    stats = stats_mod.choose_design(cp.labels or {}, override=design)
    removed = [p for p in proposed if p["id"] not in {f["id"] for f in final}]
    cp.plan = {"steps": final, "statistics": stats, "removed": removed}
    cp.phase = "compute"
    (ws.out_dir / "plan.json").write_text(json.dumps({**cp.plan, "proposed": proposed, "confirmed": response is not None,
                                                     "t": round(time.time(), 1)}, indent=1, default=str))
    return {"confirmed": True, "reviewed": response is not None, "steps": final, "statistics": stats,
            "removed_steps": [r["title"] for r in removed],
            "instruction": "Run these steps in this order with these parameters (the harness applies them), use "
                           f"design={stats['design']!r} in compare_groups" if stats.get("design") else
                           "Run these steps in this order with these parameters (the harness applies them); no "
                           "groups are labeled, so do not call compare_groups."}


INTERACTIVE_TOOLS.update(CHECKPOINT_TOOLS)


# ------------------------------------------------------------------ the confirmed plan, applied by the harness
# what tells two calls of one tool apart: a step naming one of these applies only to the call naming the same (two
# write-table steps, cell_labels.csv and proportions.csv, are different steps: matching on the tool alone made the
# first one rewrite every later table call)
_IDENTITY = ("filename", "what", "blot", "stack", "movie", "gel", "image", "target")


def _match(step, name, args):
    if step["tool"] != name:
        return False
    sa = step.get("args") or {}
    if "name" in sa or "name" in args:
        return sa.get("name") == args.get("name")
    if "plate" in sa or "plate" in args:
        return sa.get("plate") == args.get("plate")
    for k in _IDENTITY:
        if k in sa and k in args and str(sa[k]).strip().lower() != str(args[k]).strip().lower():
            return False
    return True


def apply_plan(plan, name, args):
    """(args, note or None): a call's arguments with the confirmed plan's parameters for the matching step, and the
    confirmed test for compare_groups. A call of a step the scientist removed is refused (ToolError)."""
    if not plan:
        return args, None
    for r in plan.get("removed") or []:
        if _match(r, name, args) and (r.get("args") or {}).get("name"):
            raise ToolError(f"the scientist removed the step '{r['title']}' from the plan; do not run it")
    step = next((s for s in plan.get("steps") or [] if _match(s, name, args)), None)
    note = None
    if step is not None and step.get("args"):
        new = {**args, **step["args"]}
        if new != args:
            note = f"the confirmed plan was applied ({step['title']}: {step.get('param') or 'parameters'})"
        args = new
    design = (plan.get("statistics") or {}).get("design")
    if name == "compare_groups" and design:
        if args.get("design") != design:
            note = f"the confirmed test was applied ({stats_mod.DESIGN_TESTS[design]})"
        args = {**args, "design": design, "group_field": "group",
                **({"subject_field": "subject"} if design in stats_mod.PAIRED_DESIGNS else {})}
    return args, note
