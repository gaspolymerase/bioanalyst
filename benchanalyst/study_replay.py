"""Model-free replay of the study tools (record_conditions, compare_groups), so group statistics audit as `verified`.

Each successful call of a recorded tool is kept in the recipe (recipe.json "study"): the tool, every argument it was
called with (after the scientist's pinned settings, defaults filled in), and the sample conditions and exclusions at
that moment. reproduce.py replays them after the assays: the same tool function runs on the replayed store's values,
with the same groups, design and order, and stores its results under the same IDs, so the audit can compare them.

The arguments are recorded and passed back generically: an option added to compare_groups later replays without a
change here.

    @recorded                                   under @tool, on the tools to record
    calls(ws) -> list                           the calls so far (tools.Workspace.save_state puts them in the recipe)
    replay(calls, data_dir, store) -> [{tool, name, ok, error}]
"""

import copy
import functools
import inspect
from pathlib import Path

RECIPE_KEY = "study"


def calls(ws) -> list:
    return ws.__dict__.setdefault("study_calls", [])


def _jsonable_args(args):
    from .trace import jsonable
    return jsonable(args)


def _reads(ws, args):
    """The stored per-sample values a call can read (value_id with {sample}), as they are when it runs."""
    vid = args.get("value_id")
    if not (isinstance(vid, str) and "{sample}" in vid):
        return None
    from .artifacts import clean_id_part
    out = {}
    for s in (getattr(ws, "conditions", {}) or {}):
        a = ws.store.get(vid.replace("{sample}", clean_id_part(s)))
        if a is not None and a.kind == "number":
            out[str(s)] = a.id
    return out


def recorded(fn):
    """Record each successful call of a tool (fn(ws, **args)) in the workspace's study calls."""
    sig = inspect.signature(fn)

    @functools.wraps(fn)
    def wrap(ws, *a, **kw):
        try:
            bound = sig.bind(ws, *a, **kw)
            bound.apply_defaults()
            args = {k: v for k, v in bound.arguments.items() if k != "ws"}
            before = {"conditions": copy.deepcopy(dict(getattr(ws, "conditions", {}) or {})),
                      "excluded": dict(getattr(ws, "excluded", {}) or {})}
            reads = _reads(ws, args)
            if reads is not None:
                before["reads"] = reads
        except TypeError:
            args = None                    # fn raises the same TypeError, with the message execute() expects
        out = fn(ws, *a, **kw)
        if args is not None:
            try:
                calls(ws).append({"tool": fn.__name__, "args": _jsonable_args(args), **before})
            except Exception:  # noqa: BLE001 - recording must never fail the tool call; the audit says `traced`
                pass
        return out
    return wrap


class ReplayWorkspace:
    """What the study tools read from a workspace, on a replayed store. Attributes the tools may look for and that a
    replay has no use for (handlers, the agent's settings) read as None."""

    def __init__(self, data_dir, store):
        from .findings import FindingLog
        self.data_dir = Path(data_dir).resolve() if data_dir else None
        self.store = store
        self.out_dir = Path(store.run_dir)
        self.findings = FindingLog()
        self.conditions, self.excluded = {}, {}
        self.flow, self.plates, self.plate_inputs, self.assays = None, {}, {}, {}
        self.outputs, self.settings, self.ablate, self.questions = [], {}, set(), []
        self.sheet_text = ""
        self.ask_handler = None

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return None


def replay(recipe_calls, data_dir, store):
    """Re-run the recorded study calls on the replayed store. Returns one result per call."""
    from . import tools as T          # noqa: F401  (registers every tool)
    ws = ReplayWorkspace(data_dir, store)
    out = []
    for c in recipe_calls or []:
        name = c.get("tool")
        ent = T.TOOLS.get(name)
        args = dict(c.get("args") or {})
        r = {"tool": name, "name": args.get("name"), "ok": False, "error": None}
        if ent is None:
            r["error"] = f"no tool {name} in this version"
            out.append(r)
            continue
        ws.conditions = copy.deepcopy(c.get("conditions") or {})
        ws.excluded = dict(c.get("excluded") or {})
        reads = c.get("reads")
        if reads is not None:
            # the same samples as when the test ran: a value the replay did not recompute leaves the call out (its
            # results stay `traced`); a sample stored only later is left out of the test, as it was then
            missing = sorted(aid for aid in reads.values() if store.get(aid) is None)
            if missing:
                r["error"] = f"values not recomputed by the replay: {', '.join(missing[:5])}"
                out.append(r)
                continue
            now = _reads(ws, args) or {}
            for s in set(now) - set(reads):
                ws.excluded.setdefault(s, "not stored when the test ran")
        try:
            ent["fn"](ws, **args)
            r["ok"] = True
        except Exception as e:  # noqa: BLE001 - one call that does not replay leaves its results `traced`
            r["error"] = f"{type(e).__name__}: {e}"
        out.append(r)
    return out
