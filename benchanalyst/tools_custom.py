"""The custom_step tool (custom_step.py does the work): a sandboxed Python step for data no built-in tool covers.

Offered only when the lab's setting agent.custom_steps allows it (agent.py leaves it out when it is off)."""

from . import custom_step as cs
from . import verifier
from .tools import tool


@tool("Custom analysis step, a FALLBACK: only for a computation no built-in tool covers (always prefer the assay "
      "tools). Write the BODY of a Python function (no def line). It can read its inputs (inputs[name] is a Path; "
      "read_table(name) gives a DataFrame from CSV/TSV/Excel) and use numpy (np), pandas (pd), scipy (scipy, stats), "
      "statsmodels, scikit-learn, scikit-image and matplotlib (plt). Put every output in the dict `results`: "
      "results['basal'] = 12.3 (a number), results['basal'] = {'A01': 12.3, 'A02': 11.8} (one number per sample or "
      "well: stored as custom/<name>/basal/A01, so compare_groups can use value_id custom/<name>/basal/{sample}), "
      "results['per_well'] = a DataFrame (a table), results['traces'] = a matplotlib figure, or a short text; "
      "units['basal'] = 'pmol/min' sets a unit. No network, no other programs, no files outside its own folder; it "
      "is stopped after the lab's time limit. Returns the stored IDs and values: cite them as [[custom/<name>/<key>]]. "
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

# extra packages for custom steps, with the scientist's approval (extensions.py)
from . import tools_packages  # noqa: E402,F401
