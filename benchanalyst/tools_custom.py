"""The custom_step tool (custom_step.py does the work): a sandboxed Python step for data no built-in tool covers.

Offered only when the lab's setting agent.custom_steps allows it (agent.py leaves it out when it is off)."""

from . import custom_step as cs
from . import verifier
from .tools import tool


@tool("Custom analysis step, a FALLBACK: only for a computation no built-in tool covers (always prefer the assay "
      "tools). Write the BODY of a Python function (no def line). It can read its inputs (inputs[name] is a Path; "
      "read_table(name) gives a DataFrame from CSV/TSV/Excel) and use numpy (np), pandas (pd), scipy (scipy, stats), "
      "statsmodels, scikit-learn, scikit-image and matplotlib (plt). Put every output in the dict `results`: "
      "results['basal'] = float(basal) (a number), results['basal'] = dict(zip(df['well'], df['basal'])) (one "
      "number per sample or well: stored as custom/<name>/basal/A01, so compare_groups can use value_id custom/<name>/basal/{sample}), "
      "results['per_well'] = a DataFrame (a table), results['traces'] = a matplotlib figure, or a short text; "
      "units['basal'] = 'pmol/min' sets a unit. Every result must be computed from the inputs: numbers typed into "
      "the code that reach results are flagged (custom.hardcoded_values), and the step is run once more on inputs "
      "with perturbed values to check that its numbers depend on the data. No network, no other programs, no files "
      "outside its own folder; it is stopped after the lab's time limit. Returns the stored IDs and values: cite them as [[custom/<name>/<key>]]. "
      "In interactive analyses the scientist reviews the code and a dry run before anything is stored; they may "
      "send it back with words (change the code and call again with the same name) or reject it.",
      {"name": {"type": "string", "description": "short id for the step, e.g. mito_stress"},
       "purpose": {"type": "string", "description": "what it computes and why no built-in tool covers it"},
       "code": {"type": "string", "description": "the body of a Python function that fills results"},
       "inputs": {"type": "array", "items": {"type": "string"},
                  "description": "data files by name, or stored tables as table:<artifact id>"}},
      ["name", "purpose", "code"])
def custom_step(ws, name, purpose, code, inputs=None):
    return cs.run_step(ws, name, purpose, code, inputs or [])


verifier.VERIFY_HOOKS.append(cs.verify_hook)


# ------------------------------------------------------------------ the scientist edits a custom step's code
# A finished analysis is never changed in place: "Edit the code" in a custom step's code view makes a new version
# (POST /api/runs/{jid}/regate) with the change {"kind": "custom_code", "target": <step name>, "code": ...,
# "inputs"?: [...], "purpose"?: ...}. The replay runs the step with that code, recorded as edited by the scientist.
KIND = "custom_code"


def custom_code_hook(ws, name, args, changes):
    if name != "custom_step":
        return None
    try:
        step = cs.clean_name(args.get("name"))
    except cs.CustomStepError:
        return None
    mine = [c for c in changes if c.get("kind") == KIND and c.get("target") == step]
    if not mine:
        return None
    c = mine[-1]
    new = {**args, "code": str(c.get("code") or "")}
    if c.get("inputs") is not None:
        new["inputs"] = [str(x) for x in c["inputs"]]
    if str(c.get("purpose") or "").strip():
        new["purpose"] = str(c["purpose"]).strip()
    ws.custom_authors = {**(getattr(ws, "custom_authors", None) or {}), step: "edited"}
    from . import revise
    return new, {revise._change_key(c)}


def _register():
    from . import revise
    if custom_code_hook not in revise.CHANGE_HOOKS:
        revise.CHANGE_HOOKS.append(custom_code_hook)
    revise.CHANGE_TEXT[KIND] = lambda c: f"custom step {c.get('target')}: code edited by the scientist"


_register()

# extra packages for custom steps, with the scientist's approval (extensions.py)
from . import tools_packages  # noqa: E402,F401
