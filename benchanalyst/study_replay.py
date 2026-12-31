"""Model-free replay of the study tools (record_conditions, compare_groups, multiplex_compare_groups, ratio_test), so
their statistics audit as `verified`.

Each successful call of a recorded tool is kept in the recipe (recipe.json "study"): the tool, every argument it was
called with (after the scientist's pinned settings, defaults filled in), and the sample conditions and exclusions at
that moment. reproduce.py replays them after the assays: the same tool function runs on the replayed store's values,
with the same groups, design and order, and stores its results under the same IDs, so the audit can compare them.

The arguments are recorded and passed back generically: an option added to compare_groups later replays without a
change here.

    @recorded                                   under @tool, on the tools to record
    calls(ws) -> list                           the calls so far (tools.Workspace.save_state puts them in the recipe)
    replay(calls, data_dir, store, recipe_assays=None, sheet_text="") -> [{tool, name, ok, error}]
"""

import copy
import functools
import inspect
from pathlib import Path
from types import SimpleNamespace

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
        d = getattr(ws, "__dict__", {})
        if d.get("_study_depth"):          # called by another recorded tool (multiplex_compare_groups calls
            return fn(ws, *a, **kw)        # compare_groups per analyte): the outer call is the one replayed
        try:
            bound = sig.bind(ws, *a, **kw)
            bound.apply_defaults()
            args = {k: v for k, v in bound.arguments.items() if k != "ws"}
            before = {"conditions": copy.deepcopy(dict(getattr(ws, "conditions", {}) or {})),
                      "excluded": dict(getattr(ws, "excluded", {}) or {})}
            reads = _reads(ws, args)
            if reads is not None:
                before["reads"] = reads
            stats_plan = ((getattr(getattr(ws, "checkpoint", None), "plan", None) or {}).get("statistics"))
            if stats_plan:                 # the test the scientist confirmed at the Plan checkpoint (it wins)
                before["plan_statistics"] = copy.deepcopy(stats_plan)
        except TypeError:
            args = None                    # fn raises the same TypeError, with the message execute() expects
        d["_study_depth"] = 1
        try:
            out = fn(ws, *a, **kw)
        finally:
            d.pop("_study_depth", None)
        if args is not None:
            try:
                calls(ws).append({"tool": fn.__name__, "args": _jsonable_args(args), **before})
            except Exception:  # noqa: BLE001 - recording must never fail the tool call; the audit says `traced`
                pass
        return out
    return wrap


class _ReplayedSessions(dict):
    """ws.assays for a replay: an assay's session (multiplex_compare_groups reads the multiplex session's results) is
    rebuilt on first use from the recipe, by the assay's own replay into a scratch store, so the replayed store gets
    each result once."""

    def __init__(self, recipe_assays, data_dir):
        super().__init__()
        self._recipe, self._data = recipe_assays or {}, data_dir

    def _build(self, key):
        if key in ("flow", "ihc") or key not in self._recipe:      # replayed from file lists, not a folder
            return None
        import importlib
        import tempfile

        from .artifacts import ArtifactStore
        try:
            mod = importlib.import_module(f"benchanalyst.assays.{key}")
            sess = mod.replay(self._recipe[key], self._data, ArtifactStore(tempfile.mkdtemp(prefix="ba-replay-")))
        except Exception:  # noqa: BLE001 - the tool then fails as it would without the assay; its results stay traced
            return None
        self[key] = sess
        return sess

    def get(self, key, default=None):
        if dict.__contains__(self, key):
            return dict.__getitem__(self, key)
        s = self._build(key)
        return default if s is None else s

    def __missing__(self, key):
        s = self._build(key)
        if s is None:
            raise KeyError(key)
        return s


class ReplayWorkspace:
    """What the study tools read from a workspace, on a replayed store. Attributes the tools may look for and that a
    replay has no use for (handlers, the agent's settings) read as None."""

    def __init__(self, data_dir, store, recipe_assays=None):
        from .findings import FindingLog
        self.data_dir = Path(data_dir).resolve() if data_dir else None
        self.store = store
        self.out_dir = Path(store.run_dir)
        self.findings = FindingLog()
        self.conditions, self.excluded = {}, {}
        self.flow, self.plates, self.plate_inputs = None, {}, {}
        self.assays = _ReplayedSessions(recipe_assays, self.data_dir)
        self.outputs, self.settings, self.ablate, self.questions = [], {}, set(), []
        self.sheet_text = ""
        self.ask_handler = None

    def data_path(self, name) -> Path:
        p = (self.data_dir / name).resolve()
        if self.data_dir not in p.parents and p != self.data_dir:
            raise ValueError(f"{name} is outside the data directory")
        if not p.exists():
            raise ValueError(f"no file {name}")
        return p

    def __getattr__(self, name):
        if name.startswith("__") or name.startswith("_study"):
            raise AttributeError(name)
        return None


def replay(recipe_calls, data_dir, store, recipe_assays=None, sheet_text=""):
    """Re-run the recorded study calls on the replayed store (recipe_assays: the recipe's "assays", for tools that
    read an assay's session; sheet_text: the run's sheet.md, for counts the sheet writes). Returns one result per
    call."""
    from . import tools as T          # noqa: F401  (registers every tool)
    ws = ReplayWorkspace(data_dir, store, recipe_assays)
    ws.sheet_text = sheet_text or ""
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
        ws.checkpoint = (SimpleNamespace(plan={"statistics": c["plan_statistics"]}) if c.get("plan_statistics")
                         else None)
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


def replay_session_adjustments(run_dir, store):
    """The Holm and BH p-values across a session's tests (stats_audit stores them as stats/session/<name>/p_holm and
    p_bh), recomputed from the replayed p-values of the same family, so they audit as `verified` too. A family whose
    p-values the replay did not all recompute is left out, and so are runs recorded before the provenance named each
    value's own test (p_id). Returns the IDs stored."""
    from . import stats as stats_mod
    from .artifacts import ArtifactStore
    try:
        rec = ArtifactStore.load(run_dir)
    except Exception:  # noqa: BLE001 - nothing recorded: nothing to recompute
        return []
    done = []
    for aid, a in rec.items.items():
        prov = a.provenance or {}
        fam, pid = prov.get("family"), prov.get("p_id")
        method = {"Holm": "holm", "Benjamini-Hochberg": "bh"}.get(prov.get("method"))
        if not aid.startswith("stats/session/") or a.kind != "number" or not method or not fam or pid not in fam:
            continue
        ps = [store.get(x) for x in fam]
        if any(p is None or p.kind != "number" for p in ps):
            continue
        adj = stats_mod.p_adjust([p.value for p in ps], method)
        store.number(aid, adj[fam.index(pid)], a.unit, a.label, prov)
        done.append(aid)
    return done
