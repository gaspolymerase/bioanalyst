"""Workflows: a finished analysis saved so the lab can run it again on new data.

A workflow keeps what the analysis did (its recorded operations, as steps and as a recipe), the
settings that were pinned, the experiment-sheet text as a template, and the parameters a person may
want to change before applying it (flow thresholds, scRNA filters and clustering, IHC settings).

Two ways to apply one:
- guided (every assay): an agent run on the new data that follows the workflow's steps as the lab's
  standard procedure, with the workflow's settings pinned and the same review checkpoints, so the
  thresholds can move where the new data needs it and the scientist confirms them.
- replay (flow): no model at all. The workflow's gates are applied to the new files, each threshold
  either as a fixed value (by default the median of the original per-sample values) or "auto"
  (the deepest density valley in each new sample). The usual checks (file QC, panel, verifier) still
  run, and the result is a normal run folder: population table, metrics, report, methods, recipe.

Workflows live in <home>/workflows/<slug>.json (the lab's) or, to share them with a team, in a
library root's BenchAnalyst/workflows/ folder.

A workflow (version 2) also keeps the figure page of the run it came from, as style-level edits (figure_page():
format, layout template or panel arrangement, palette, "Show data as" and details per panel, colours by group name,
the lab style used; never text edits, which name one run's own texts), and the sample columns of its experiment
sheet. When a run applied from a workflow finishes, its figures start from that page (apply_figure_page(), through
figedits' rules): a panel the new run lacks is skipped and said. Updating a workflow from a newer run keeps a copy
of the file before (<home>/workflows/.versions/) so the change can be undone. Version 1 files still load (upgrade()).

The workflow page is an editor (edit(): name, description, the default question, the steps' order and text and which
are left out, parameter defaults, pinned settings, sheet columns and template). Every save, update and restore is an
entry in the workflow's history with the file from before, so any of them can be put back (restore_update()). Each
step remembers the recipe operation it came from (step_refs); a step left out leaves its operation out of a replay
too (skip_ops), which is refused when the remaining gates need it (replay_problems()). A setup saved from the start
sheet (save_setup()) has no steps yet ("steps_pending"): the first analysis run with it fills them (update_from_run).
The new fields (question, step_refs, skip_ops, steps_pending) are optional, so version 2 files keep loading as they are.

    figure_page(run_dir) -> page | None        describe_page(page) -> "Layout flow B · Compact format · Tol muted"
    page_edits(page, meta, edits) -> (edits, notes)        apply_figure_page(run_dir, workflow) -> record
    apply_edit(wf, changes, other_names) -> (workflow, [what changed])          step_info(wf) -> per-step replay ties
    Workflows: list / get / save_from_run / save_setup / update_from_run / add_sheet_columns / edit / set_figure_page /
               restore_update / restore / duplicate / share / delete
"""

import getpass
import json
import math
import re
import statistics as st
import time
import uuid
from pathlib import Path

from . import methods as methods_mod

WF_VERSION = 2
MAX_UPDATES = 50
STEP_OPS = ("declare_panel", "set_transform", "gate", "compensate", "gate_2d", "combine", "metric")
PENDING_STEPS = "Steps come from the first analysis run with it"
SLUG = re.compile(r"[^a-z0-9]+")
SCRNA_KEYS = {"filter": ("min_genes", "max_genes", "max_pct_mito", "remove_doublets"),
              "process": ("n_hvg", "n_pcs", "resolution", "n_neighbors", "batch_key")}
WB_KEYS = {"detect_lanes": ("n_lanes", "width_frac"), "quantify": ("background", "radius_px", "max_saturated_pct")}
IHC_KEYS = {"load": ("pixel_size_um",), "segment": ("method", "nucleus_diameter_um"), "positive_cells": ("threshold",)}
SETTING_FOR = {("filter", "min_genes"): "scrna.min_genes", ("filter", "max_genes"): "scrna.max_genes",
               ("filter", "max_pct_mito"): "scrna.max_pct_mito", ("filter", "remove_doublets"): "scrna.remove_doublets",
               ("process", "n_hvg"): "scrna.n_hvg", ("process", "n_pcs"): "scrna.n_pcs",
               ("process", "resolution"): "scrna.resolution", ("process", "n_neighbors"): "scrna.n_neighbors",
               ("process", "batch_key"): "scrna.batch_key", ("load", "pixel_size_um"): "ihc.pixel_size_um",
               ("segment", "method"): "ihc.segment_method", ("segment", "nucleus_diameter_um"): "ihc.nucleus_diameter_um",
               ("positive_cells", "threshold"): "ihc.positive_threshold",
               ("detect_lanes", "n_lanes"): "wb.n_lanes", ("detect_lanes", "width_frac"): "wb.lane_width_frac",
               ("quantify", "background"): "wb.background", ("quantify", "radius_px"): "wb.rolling_ball_radius_px",
               ("quantify", "max_saturated_pct"): "wb.max_saturated_pct"}


class WorkflowError(ValueError):
    pass


class EditRefused(WorkflowError):
    """An editor save that cannot be made: errors = [{field, message, index?, key?}], one per refused change."""

    def __init__(self, errors):
        self.errors = errors
        super().__init__("; ".join(e["message"] for e in errors))


def _who():
    try:
        return getpass.getuser() or "scientist"
    except Exception:  # noqa: BLE001 - no login name (a service account): still recorded
        return "scientist"


def _entry(parts, what=(), **extra):
    """One entry of a workflow's history (its updates)."""
    return {"id": uuid.uuid4().hex[:8], "t": round(time.time(), 1), "who": _who(), "parts": list(parts),
            "what": [w for w in what if w], **{k: v for k, v in extra.items() if v is not None}}


def slugify(name):
    s = SLUG.sub("-", name.lower()).strip("-")
    if not s:
        raise WorkflowError("give the workflow a name")
    return s[:60]


def _strip_files(rec):
    """The recipe without file and image lists (they belong to the original data)."""
    rec = json.loads(json.dumps(rec, default=str))
    for assay in (rec.get("assays") or {}).values():
        for o in assay.get("ops", []):
            for k in ("files", "images", "conditions", "excluded", "samples"):
                o.pop(k, None)
    for o in (rec.get("flow") or {}).get("ops", []):
        o.pop("samples", None)
    rec.pop("excluded", None)
    rec.pop("conditions", None)
    return rec


def parameters(rec):
    """The adjustable parameters of a recipe, with their values in the original analysis."""
    out = []
    gates = {}
    for o in (rec.get("flow") or {}).get("ops", []):
        if o["op"] == "gate":
            gates[o["name"]] = o
        elif o["op"] == "remove":
            gates.pop(o["name"], None)
    for name, o in gates.items():
        for r in o["rules"]:
            th = r.get("threshold", "auto")
            if isinstance(th, dict):
                vals = [v for v in th.values() if isinstance(v, (int, float))]
                val = round(st.median(vals), 4) if vals else "auto"
            else:
                val = th
            out.append({"key": f"gate:{name}:{r['channel']}", "assay": "flow", "label": f"{name}: {r['channel']} {r.get('op', '>')}",
                        "value": val, "kind": "threshold", "help": "a fixed value, or 'auto' to re-find the "
                        "density valley in each new sample"})
    for assay, keys in (("scrna", SCRNA_KEYS), ("ihc", IHC_KEYS), ("westernblot", WB_KEYS)):
        ops = ((rec.get("assays") or {}).get(assay) or {}).get("ops", [])
        for opname, args in keys.items():
            o = next((x for x in reversed(ops) if x["op"] == opname), None)
            if o is None:
                continue
            for a in args:
                if o.get(a) is not None and SETTING_FOR.get((opname, a)):
                    v = o[a]
                    if a == "threshold" and isinstance(v, str):
                        continue           # 'auto' thresholds are the default already
                    out.append({"key": SETTING_FOR[(opname, a)], "assay": assay, "label": f"{opname} {a}",
                                "value": v, "kind": "setting"})
    return out


def _assays(rec):
    return (["flow"] if rec.get("flow") else []) + (["elisa"] if rec.get("plates") else []) \
        + sorted((rec.get("assays") or {}).keys()) + (["custom"] if rec.get("custom_steps") else [])


def _columns(rec):
    """The sample columns (condition fields) the run recorded, for the sheet template."""
    out = []
    for row in (rec.get("conditions") or {}).values():
        for k in (row or {}):
            if k not in out and k != "subject":
                out.append(k)
    return out


def step_refs(rec):
    """For each step methods.steps() writes from this recipe (in the same order), the recipe operation it comes from:
    {"flow": i, "op", "name"?} for a flow operation (replay applies it), {"plate": name}, {"assay": a, "i": j, "op"}."""
    out = []
    for i, o in enumerate((rec.get("flow") or {}).get("ops", [])):
        if o.get("op") in STEP_OPS:
            out.append({"flow": i, "op": o["op"], **({"name": o["name"]} if o.get("name") else {})})
    for name in (rec.get("plates") or {}):
        out.append({"plate": name})
    for assay, rr in (rec.get("assays") or {}).items():
        for j, o in enumerate(rr.get("ops", [])):
            out.append({"assay": assay, "i": j, "op": o.get("op")})
    for j, s in enumerate(rec.get("custom_steps") or []):
        # a custom step: {"custom_step": j, "op", "name", "custom": {"code", "sha256"}}; the code travels with the
        # step so an importer can show and flag it (custom_step.py)
        c = s.get("custom") or {}
        out.append({"custom_step": j, "op": "custom_step", "name": s.get("name"),
                    "custom": {"code": c.get("code"), "sha256": c.get("sha256")}})
    return out


def _same_ref(a, b):
    return bool(a) and bool(b) and all(a.get(k) == b.get(k) for k in ("flow", "plate", "assay", "i", "custom_step"))


def _skipped(ref, skip):
    return any(_same_ref(ref, s) for s in skip or [])


def effective_recipe(wf):
    """The workflow's recipe without the operations of the steps left out (skip_ops)."""
    rec = json.loads(json.dumps(wf.get("recipe") or {}, default=str))
    skip = wf.get("skip_ops") or []
    if not skip:
        return rec
    if rec.get("flow"):
        rec["flow"]["ops"] = [o for i, o in enumerate(rec["flow"].get("ops", [])) if not _skipped({"flow": i}, skip)]
    if rec.get("plates"):
        rec["plates"] = {k: v for k, v in rec["plates"].items() if not _skipped({"plate": k}, skip)}
    for assay, rr in (rec.get("assays") or {}).items():
        rr["ops"] = [o for j, o in enumerate(rr.get("ops", [])) if not _skipped({"assay": assay, "i": j}, skip)]
    if rec.get("custom_steps"):
        rec["custom_steps"] = [s for j, s in enumerate(rec["custom_steps"]) if not _skipped({"custom_step": j}, skip)]
    return rec


def upgrade(wf):
    """A workflow file of any version in the current shape: version 1 files have no figure page and no sheet columns;
    files from before the editor have no question, no step ties and no steps left out. The version field keeps what the
    file says (it becomes 2 when the file is saved again)."""
    wf = dict(wf or {})
    wf.setdefault("version", 1)
    wf.setdefault("figure_page", None)
    wf.setdefault("sheet_columns", [])
    wf.setdefault("updated", wf.get("created"))
    wf.setdefault("updates", [])
    wf.setdefault("question", None)
    wf.setdefault("steps", [])
    wf.setdefault("parameters", [])
    wf.setdefault("skip_ops", [])
    wf.setdefault("steps_pending", False)
    refs = wf.get("step_refs")
    if not isinstance(refs, list) or len(refs) != len(wf["steps"]):
        got = step_refs(wf.get("recipe") or {})
        wf["step_refs"] = got if len(got) == len(wf["steps"]) else [None] * len(wf["steps"])
    return wf


# ------------------------------------------------------------------ replaying without a step
def _as_list(x):
    return [] if x is None else ([x] if isinstance(x, str) else list(x))


def _needs(o):
    """The populations a flow operation needs defined before it."""
    op = o.get("op")
    if op in ("gate", "gate_2d", "cluster"):
        return [o.get("parent") or "root"]
    if op == "combine":
        return _as_list(o.get("include")) + _as_list(o.get("exclude"))
    if op == "metric":
        return _as_list(o.get("numerator")) + _as_list(o.get("denominator"))
    return []


def _channels(o):
    op = o.get("op")
    if op == "gate":
        return [r.get("channel") for r in o.get("rules") or []]
    if op == "gate_2d":
        return [o.get("x"), o.get("y")]
    if op == "cluster":
        return list(o.get("channels") or [])
    return []


def op_words(o):
    """A flow operation in a few words, for the editor's messages."""
    op = o.get("op")
    if op == "gate":
        return f"Gate {o.get('name')}"
    if op == "gate_2d":
        return f"2-D gate {o.get('name')}"
    if op == "combine":
        return f"Define {o.get('name')}"
    if op == "metric":
        return f"Metric {o.get('name')}"
    if op == "declare_panel":
        return "Declare the panel"
    if op == "set_transform":
        return f"Transform {o.get('channel')}"
    if op == "compensate":
        return "Compensate spillover"
    return op or "a step"


def replay_problems(ops):
    """Populations used before they are defined in these flow operations: [{"op": index, "message"}]."""
    out = []
    defined = {"root"}
    for i, o in enumerate(ops):
        for need in _needs(o):
            if need not in defined:
                out.append({"op": i, "message": f"“{op_words(o)}” uses {need}"})
        op = o.get("op")
        if op in ("gate", "gate_2d", "combine"):
            defined.add(o.get("name"))
        elif op == "remove":
            defined.discard(o.get("name"))
        elif op == "cluster":
            pre = o.get("prefix") or f"{o.get('parent')}.c"
            defined |= {f"{pre}{j}" for j in range(int(o.get("k") or 0))}
    return out


def _detector(name, panel):
    """The detector a channel name points to through the panel (CD3 -> FL1-H), else the name itself."""
    key = str(name or "").strip().lower()
    for det, stain in (panel or {}).items():
        s = str(stain).lower()
        if key == det.lower() or key == s or (key and key in s.split()):
            return det.lower()
    return key


def removal_problems(recipe, skip, remove):
    """Why a replay would break if the flow operations `remove` (indices) were left out as well as those in `skip`: a
    population used before it is defined, gates that name channels by their stains without the panel that maps them,
    gates on a channel whose transform is gone, gates without the compensation they were set on. A list of sentences,
    empty when the replay still works without them."""
    ops = (recipe.get("flow") or {}).get("ops", [])
    if not ops:
        return []
    before = [o for i, o in enumerate(ops) if not _skipped({"flow": i}, skip)]
    after = [o for i, o in enumerate(ops) if i not in set(remove) and not _skipped({"flow": i}, skip)]
    old = {p["message"] for p in replay_problems(before)}
    why = [p["message"] for p in replay_problems(after) if p["message"] not in old]
    panel_all = next((o.get("panel") or {} for o in ops if o.get("op") == "declare_panel"), {})
    has_panel = any(o.get("op") == "declare_panel" for o in after)
    gates = [o for o in after if o.get("op") in ("gate", "gate_2d", "cluster")]
    for i in remove:
        o = ops[i]
        op = o.get("op")
        if op == "declare_panel" and not has_panel:
            keys = {k.lower() for k in (o.get("panel") or {})}
            by_stain = sorted({str(c) for g in gates for c in _channels(g) if c and str(c).lower() not in keys})
            if by_stain:
                why.append(f"the gates name channels by their stains ({', '.join(by_stain[:4])}), which the panel "
                           "maps to detectors")
        elif op == "set_transform":
            det = _detector(o.get("channel"), panel_all)
            still = any(x.get("op") == "set_transform" and _detector(x.get("channel"), panel_all) == det for x in after)
            users = [str(g.get("name") or g.get("prefix") or g.get("op")) for g in gates
                     if any(_detector(c, panel_all) == det for c in _channels(g))]
            if users and not still:
                why.append(f"the thresholds of {', '.join(users[:4])} are on {o.get('channel')}'s transformed scale")
        elif op == "compensate" and gates and not any(x.get("op") == "compensate" for x in after):
            why.append("the gates were set on compensated values")
    return list(dict.fromkeys(why))


def step_info(wf):
    """For each step: is it tied to a replayed (flow) operation, and can it be left out now (and if not, why)."""
    out = []
    rec = wf.get("recipe") or {}
    ops = (rec.get("flow") or {}).get("ops", [])
    for ref in wf.get("step_refs") or [None] * len(wf.get("steps") or []):
        if ref and ref.get("flow") is not None and ref["flow"] < len(ops):
            why = removal_problems(rec, wf.get("skip_ops"), [ref["flow"]])
            out.append({"replay": True, "op": ref.get("op"), "removable": not why,
                        "why": ("Replay needs it: " + "; ".join(why) + ".") if why else ""})
        elif ref and ref.get("custom_step") is not None:     # replayed with its recorded code, once approved here
            out.append({"replay": True, "op": "custom_step", "removable": True, "why": "", "custom": True})
        else:
            out.append({"replay": False, "op": (ref or {}).get("op"), "removable": True, "why": ""})
    return out


def _write(path, wf):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(wf, indent=1, default=str))
    tmp.replace(path)


class Workflows:
    def __init__(self, home):
        self.dir = Path(home).expanduser() / "workflows"

    def _dirs(self, extra_dirs=()):
        return [self.dir, *[Path(d) for d in extra_dirs]]

    def list(self, extra_dirs=()):
        out = []
        for d in self._dirs(extra_dirs):
            if not d.is_dir():
                continue
            for p in sorted(d.glob("*.json")):
                try:
                    w = upgrade(json.loads(p.read_text()))
                except (json.JSONDecodeError, OSError):
                    continue
                page = w.get("figure_page") or None
                last = (w.get("updates") or [None])[-1]
                out.append({k: w.get(k) for k in ("name", "slug", "description", "assays", "created", "source",
                                                  "updated", "version", "question", "steps_pending")}
                           | {"path": str(p), "shared": d != self.dir, "n_parameters": len(w.get("parameters", [])),
                              "n_steps": len(w.get("steps") or []), "figure_page": (page or {}).get("summary"),
                              "last_update": update_words(last) if last else None})
        return out

    def path(self, slug, extra_dirs=()):
        for d in self._dirs(extra_dirs):
            p = d / f"{slug}.json"
            if p.exists():
                return p
        raise WorkflowError(f"no workflow {slug!r}")

    def get(self, slug, extra_dirs=()):
        return upgrade(json.loads(self.path(slug, extra_dirs).read_text()))

    def _taken(self, slug, extra_dirs=()):
        return any((d / f"{slug}.json").exists() for d in self._dirs(extra_dirs))

    def save_from_run(self, run_dir, name, description="", folder=None, experiment=None, figure=True):
        run = Path(run_dir)
        rec = methods_mod._read(run, "recipe.json")
        meta = methods_mod._read(run, "meta.json", {}) or {}
        if not rec:
            raise WorkflowError("this run has no recorded steps (recipe.json)")
        assays = _assays(rec)
        if not assays:
            raise WorkflowError("this run recorded no analysis steps to reuse")
        slug = slugify(name)
        sheet = (run / "sheet.md").read_text() if (run / "sheet.md").exists() else ""
        now = time.time()
        steps, refs = methods_mod.steps(run), step_refs(rec)
        wf = {"version": WF_VERSION, "name": name, "slug": slug, "description": description, "created": now,
              "updated": now, "source": {"run": run.name, "run_dir": str(run.resolve()), "experiment": experiment,
                                         "model": meta.get("model")},
              "assays": assays, "steps": steps, "step_refs": refs if len(refs) == len(steps) else [None] * len(steps),
              "skip_ops": [], "recipe": _strip_files(rec), "settings": meta.get("settings") or {},
              "parameters": parameters(rec), "sheet_template": sheet, "sheet_columns": _columns(rec),
              "figure_page": figure_page(run) if figure else None, "question": None, "steps_pending": False,
              "updates": []}
        from . import environment as env_mod     # the run's environment (replays check against it) and its backends
        envr = env_mod.workflow_environment(run)
        if envr:
            wf["environment"] = envr
            wf["backends"] = env_mod.workflow_pins(env_mod.load(run))
        d = Path(folder) if folder else self.dir
        _write(d / f"{slug}.json", wf)
        return wf

    def save_setup(self, name, *, assay=None, question=None, sheet_template="", sheet_columns=(), settings=None,
                   description="", figure_page=None, based_on=None, data=None, folder=None, extra_dirs=()):
        """A workflow saved from the start sheet without running anything: the assay, the question, the sheet template
        and its sample columns, and (when chosen) the lab's settings pinned. It has no steps yet ("steps_pending"):
        the first analysis run with it fills them, when the scientist says so (update_from_run)."""
        from .settings import clean
        name = _clean_name(name)
        slug = slugify(name)
        if self._taken(slug, extra_dirs):
            raise WorkflowError(f"a workflow called “{name}” exists: choose another name")
        cols = _clean_columns(sheet_columns)
        text = str(sheet_template or "")[:MAX_TEMPLATE]
        if cols:
            text = sheet_with_columns(text, cols)
        q = _clean_question(question)
        now = time.time()
        wf = {"version": WF_VERSION, "name": name, "slug": slug, "description": str(description or "")[:MAX_DESC],
              "created": now, "updated": now, "source": {"setup": True, "data": data, "based_on": based_on},
              "assays": [assay] if assay else [], "steps": [], "step_refs": [], "skip_ops": [], "steps_pending": True,
              "recipe": {}, "settings": clean(settings or {}), "parameters": [], "sheet_template": text,
              "sheet_columns": cols, "figure_page": figure_page, "question": q,
              "updates": [_entry(["setup"], ["Saved from the start sheet" + (f" with the question “{q}”" if q else "")
                                             + f"; {PENDING_STEPS[0].lower() + PENDING_STEPS[1:]}"])]}
        d = Path(folder) if folder else self.dir
        _write(d / f"{slug}.json", wf)
        return wf

    def _backup(self, path):
        """A copy of a workflow file before it changes (<home>/workflows/.versions/), so the change can be undone."""
        d = self.dir / ".versions"
        d.mkdir(parents=True, exist_ok=True)
        b = d / f"{Path(path).stem}-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}.json"
        b.write_text(Path(path).read_text())
        return b

    def _commit(self, p, old, new, entry):
        """Write a changed workflow, keeping the file from before and an entry in its history. -> (workflow, backup)."""
        backup = self._backup(p)
        entry["backup"] = backup.name
        new = dict(new, version=WF_VERSION, updated=time.time())
        new["updates"] = [*(old.get("updates") or []), entry][-MAX_UPDATES:]
        _write(p, new)
        return new, backup

    def update_from_run(self, slug, run_dir, parts=("steps", "figure_page"), extra_dirs=()):
        """A saved workflow brought up to date from a finished run, keeping its name, description, question and sheet:
        "steps" takes the run's recorded steps, recipe, pinned settings and parameters (the gates and thresholds as the
        run used them); "figure_page" its figure page. Returns (workflow, backup path)."""
        p = self.path(slug, extra_dirs)
        old = upgrade(json.loads(p.read_text()))
        run = Path(run_dir)
        new = dict(old)
        if "steps" in parts:
            rec = methods_mod._read(run, "recipe.json")
            if not rec or not _assays(rec):
                raise WorkflowError("this run has no recorded steps (recipe.json)")
            meta = methods_mod._read(run, "meta.json", {}) or {}
            steps, refs = methods_mod.steps(run), step_refs(rec)
            new.update(assays=_assays(rec), steps=steps, recipe=_strip_files(rec),
                       step_refs=refs if len(refs) == len(steps) else [None] * len(steps), skip_ops=[],
                       steps_pending=False, settings=meta.get("settings") or old.get("settings") or {},
                       parameters=parameters(rec))
            for c in _columns(rec):
                if c not in new["sheet_columns"]:
                    new["sheet_columns"] = [*new["sheet_columns"], c]
        if "figure_page" in parts:
            new["figure_page"] = figure_page(run)
        words = {"steps": "steps and gates", "figure_page": "figure page"}
        what = " and ".join(words.get(x, x) for x in parts) + f" from the analysis {run.name}"
        filled = old.get("steps_pending") and "steps" in parts
        what = ("Steps filled: " + what) if filled else what[:1].upper() + what[1:]
        return self._commit(p, old, new, _entry(parts, [what], run=run.name))

    def add_sheet_columns(self, slug, add=(), renamed=None, extra_dirs=()):
        """Sample columns added to (or renamed in) a workflow's sheet template. Returns (workflow, backup path)."""
        p = self.path(slug, extra_dirs)
        old = upgrade(json.loads(p.read_text()))
        cols = [str(c) for c in old.get("sheet_columns") or []]
        for a, b in (renamed or {}).items():
            cols = [b if c == a else c for c in cols]
            if b not in cols:
                cols.append(b)
        for c in add:
            if str(c) not in cols:
                cols.append(str(c))
        new = dict(old, sheet_columns=cols, sheet_template=sheet_with_columns(old.get("sheet_template") or "", cols))
        what = [f"Sheet column “{c}” added" for c in add] + [f"Sheet column “{a}” renamed “{b}”"
                                                              for a, b in (renamed or {}).items()]
        return self._commit(p, old, new, _entry(["sheet_columns"], what, add=list(add), renamed=renamed or {}))

    def edit(self, slug, changes, extra_dirs=()):
        """An editor save (apply_edit): the workflow changed, the file from before kept, the change in its history.
        Returns (workflow, backup path, [what changed]); nothing is written when nothing changed."""
        p = self.path(slug, extra_dirs)
        old = upgrade(json.loads(p.read_text()))
        others = [w["name"] for w in self.list(extra_dirs) if w["slug"] != slug]
        new, what = apply_edit(old, changes, others)
        if not what:
            return old, None, []
        wf, backup = self._commit(p, old, new, _entry(["edit"], what))
        return wf, backup, what

    def set_figure_page(self, slug, page, source_run=None, extra_dirs=(), source_title=None):
        """The figure page replaced (from another analysis) or removed (page None). -> (workflow, backup)."""
        p = self.path(slug, extra_dirs)
        old = upgrade(json.loads(p.read_text()))
        if page is None and not old.get("figure_page"):
            raise WorkflowError("this workflow has no figure page to remove")
        src = f"“{source_title}”" if source_title else f"the analysis {source_run}"
        what = (f"Figure page replaced from {src}: {page.get('summary') or 'the default page'}"
                if page else "Figure page removed: new analyses start from the default page")
        return self._commit(p, old, dict(old, figure_page=page),
                            _entry(["figure_page"], [what], run=source_run if page else None))

    def restore_update(self, slug, entry_id, extra_dirs=()):
        """Put a workflow back as it was before one entry of its history (that change and every later one undone). The
        restore is itself an entry, with the file from before it, so it can be undone the same way."""
        p = self.path(slug, extra_dirs)
        cur = upgrade(json.loads(p.read_text()))
        e = next((u for u in cur.get("updates") or [] if u.get("id") == entry_id), None)
        if e is None:
            raise WorkflowError("no such change in this workflow's history")
        name = str(e.get("backup") or "")
        b = self.dir / ".versions" / name
        if not name or "/" in name or "\\" in name or name.startswith(".") or not b.is_file():
            raise WorkflowError("there is no copy from before this change to restore")
        now = self._backup(p)
        self.restore(p, b)                      # the copy from before put back
        old = upgrade(json.loads(p.read_text()))
        entry = _entry(["restore"], [restore_words(e)], restored=entry_id, backup=now.name)
        new = dict(old, version=WF_VERSION, updated=time.time(), slug=cur["slug"],
                   updates=[*(cur.get("updates") or []), entry][-MAX_UPDATES:])
        _write(p, new)
        return new, entry

    def restore(self, path, backup=None):
        """Undo a change: the copy from before put back, or (no copy: the workflow was new) the file removed."""
        path = Path(path)
        if backup and Path(backup).exists():
            path.write_text(Path(backup).read_text())
            return "restored"
        if path.exists():
            path.unlink()
            return "removed"
        return "gone"

    def duplicate(self, slug, name=None, extra_dirs=()):
        """A copy of a workflow under a new name, in this lab's folder, with a history of its own."""
        src = self.get(slug, extra_dirs)
        base = _clean_name(name or f"{src['name']} (copy)")
        names = {str(w["name"]).lower() for w in self.list(extra_dirs)}
        nm, n = base, 2
        while self._taken(slugify(nm), extra_dirs) or nm.lower() in names:
            if name:
                raise WorkflowError(f"a workflow called “{nm}” exists: choose another name")
            nm, n = f"{base} {n}", n + 1
        now = time.time()
        wf = dict(src, name=nm, slug=slugify(nm), created=now, updated=now, version=WF_VERSION,
                  source={**(src.get("source") or {}), "duplicated_from": src["slug"]},
                  updates=[_entry(["duplicate"], [f"Duplicated from “{src['name']}”"])])
        _write(self.dir / f"{wf['slug']}.json", wf)
        return wf

    def share(self, slug, folder, label=None, extra_dirs=()):
        """Move a workflow of this computer into a library folder (its BenchAnalyst/workflows), where the lab shares it.
        The file from before is kept in <home>/workflows/.versions. -> (workflow, new path)."""
        p = self.dir / f"{slug}.json"
        if not p.exists():
            if self._taken(slug, extra_dirs):
                raise WorkflowError("this workflow is already shared in a library folder")
            raise WorkflowError(f"no workflow {slug!r}")
        dest = Path(folder) / f"{slug}.json"
        if dest.exists():
            raise WorkflowError("a workflow with this name is already shared there")
        old = upgrade(json.loads(p.read_text()))
        backup = self._backup(p)
        new = dict(old, version=WF_VERSION, updated=time.time(),
                   updates=[*(old.get("updates") or []),
                            _entry(["share"], [f"Shared in {label or folder}"], backup=backup.name)][-MAX_UPDATES:])
        _write(dest, new)
        p.unlink()
        return new, dest

    def delete(self, slug, extra_dirs=()):
        """Remove a workflow (a copy is kept in <home>/workflows/.versions). Returns that copy, or None."""
        try:
            p = self.path(slug, extra_dirs)
        except WorkflowError:
            return None
        backup = self._backup(p)
        p.unlink()
        return backup


COLUMNS_LINE = re.compile(r"^Sample columns[^:\n]*:.*$", re.M)


def sheet_with_columns(text, cols):
    """The sheet template with its "Sample columns" line saying these columns (added at the end when it has none); no
    columns: the line is taken out."""
    if not cols:
        out = re.sub(r"\n{3,}", "\n\n", COLUMNS_LINE.sub("", text or "")).rstrip()
        return out + "\n" if out else ""
    line = "Sample columns (one value per sample, in Labeling): " + ", ".join(cols) + "."
    if COLUMNS_LINE.search(text or ""):
        return COLUMNS_LINE.sub(lambda m: line, text, count=1)
    return ((text.rstrip() + "\n\n") if (text or "").strip() else "") + line + "\n"


def update_words(u):
    """One line for an entry of a workflow's history."""
    if not u:
        return ""
    if u.get("what"):
        return "; ".join(u["what"]) if isinstance(u["what"], list) else str(u["what"])
    words = {"steps": "steps and gates", "figure_page": "figure page", "sheet_columns": "sheet columns"}
    s = " and ".join(words.get(x, x) for x in u.get("parts") or []) or "changed"
    if u.get("add"):
        s += ": " + ", ".join(f"“{c}” added" for c in u["add"])
    if u.get("run"):
        s += f" from the analysis {u['run']}"
    return s[:1].upper() + s[1:]


def restore_words(e):
    """The history line of a restore: "Restored to before: Renamed “A” → “B” (and 3 more changes)", or, for the undoing
    of a restore, "Undid the restore made at 14:02"."""
    if (e.get("parts") or []) == ["restore"]:
        return f"Undid the restore made at {time.strftime('%H:%M', time.localtime(e.get('t') or 0))}"
    what = e.get("what") if isinstance(e.get("what"), list) and e.get("what") else [update_words(e)]
    first = what[0] if len(what[0]) <= 90 else what[0][:89].rstrip() + "…"
    more = len(what) - 1
    return f"Restored to before: {first}" + (f" (and {more} more change{'s' if more > 1 else ''})" if more else "")


def param_words(p):
    """A parameter as the editor and its history name it: "Gate T, CD3 > threshold", or the setting's label."""
    from . import settings as sett
    if p.get("kind") == "threshold":
        parts = str(p.get("key") or "").split(":", 2)
        op = str(p.get("label") or "").rsplit(" ", 1)[-1] if str(p.get("label") or "").endswith(("<", ">")) else ">"
        if len(parts) == 3:
            return f"Gate {parts[1]}, {parts[2]} {op} threshold"
    s = sett.BY_KEY.get(p.get("key"))
    return s.label if s else str(p.get("label") or p.get("key"))


# ------------------------------------------------------------------ the editor
MAX_NAME, MAX_DESC, MAX_STEP, MAX_TEMPLATE, MAX_COLUMNS, MAX_COLUMN, MAX_QUESTION = 80, 500, 400, 20000, 30, 40, 300
THRESHOLD_RANGE = (-1e6, 1e7)
BAD_COLUMN = re.compile(r"[,;\n\r\t]")


def _clean_name(name):
    n = re.sub(r"\s+", " ", str(name or "")).strip()
    if not n:
        raise WorkflowError("give the workflow a name")
    if len(n) > MAX_NAME:
        raise WorkflowError(f"a name of at most {MAX_NAME} characters")
    slugify(n)
    return n


def _clean_question(q):
    from .start_sheet import clean_question
    return clean_question(q) or None


def _clean_columns(cols):
    out = []
    for c in cols or []:
        c = re.sub(r"\s+", " ", BAD_COLUMN.sub(" ", str(c))).strip()[:MAX_COLUMN].strip()
        if c and c.lower() not in {x.lower() for x in out}:
            out.append(c)
    return out[:MAX_COLUMNS]


def parameter_value(p, value):
    """A parameter's new default, checked against its kind: a flow threshold is a number within the instrument's range,
    or "auto"; a setting is checked against the settings schema (its type, choices and range)."""
    from . import settings as sett
    if p.get("kind") == "threshold":
        if isinstance(value, str) and value.strip().lower() == "auto":
            return "auto"
        if isinstance(value, bool):
            raise WorkflowError(f"{param_words(p)}: a number, or auto")
        try:
            v = float(value)
        except (TypeError, ValueError):
            raise WorkflowError(f"{param_words(p)}: a number, or auto") from None
        lo, hi = THRESHOLD_RANGE
        if not math.isfinite(v) or not lo <= v <= hi:
            raise WorkflowError(f"{param_words(p)}: {value} is outside {lo:g} to {hi:g}")
        return v
    try:
        v = sett.coerce(p["key"], value)
    except sett.SettingError as e:
        raise WorkflowError(str(e)) from None
    if v is None:
        raise WorkflowError(f"{param_words(p)}: give a value")
    return v


def _words(v):
    if isinstance(v, bool):
        return "on" if v else "off"
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


def apply_edit(wf, changes, other_names=()):
    """The workflow after an editor save, and what changed (sentences for its history). Every change is checked and all
    refused ones are raised together (EditRefused); nothing is applied then. changes (each optional):
        name, description, question
        steps            [{"from": index in the current steps, "text": ...}, ...]: the steps in their new order; a
                         step not listed is left out, refused when a replay without the model needs its operation
        parameters       {key: new default}           settings      {key: value, or None to unpin}
        sheet_columns    [{"name": ..., "from": old name or None}, ...]          sheet_template   the text"""
    from . import settings as sett
    old = upgrade(wf)
    new = json.loads(json.dumps(old, default=str))
    errors, what = [], []
    ch = changes or {}

    def refuse(field, message, **k):
        errors.append({"field": field, "message": message, **k})

    if ch.get("name") is not None and str(ch["name"]).strip() != old.get("name"):
        try:
            name = _clean_name(ch["name"])
            if name.lower() in {str(n).lower() for n in other_names}:
                raise WorkflowError(f"a workflow called “{name}” exists: choose another name")
            new["name"] = name
            what.append(f"Renamed “{old.get('name')}” → “{name}”")
        except WorkflowError as e:
            refuse("name", str(e))
    if ch.get("description") is not None:
        d = re.sub(r"[ \t]+", " ", str(ch["description"])).strip()
        if len(d) > MAX_DESC:
            refuse("description", f"a description of at most {MAX_DESC} characters")
        elif d != (old.get("description") or ""):
            new["description"] = d
            what.append("Description changed" if d else "Description removed")
    if "question" in ch:
        raw = re.sub(r"\s+", " ", str(ch["question"] or "")).strip()
        q = _clean_question(raw)
        if len(raw) > MAX_QUESTION:
            refuse("question", f"a question of at most {MAX_QUESTION} characters")
        elif q != old.get("question"):
            new["question"] = q
            what.append(f"Default question: “{q}”" if q else "Default question removed")
    if ch.get("steps") is not None:
        _edit_steps(old, new, ch["steps"], refuse, what)
    if ch.get("parameters"):
        by = {p["key"]: p for p in new.get("parameters") or []}
        for key, value in ch["parameters"].items():
            p = by.get(key)
            if p is None:
                refuse("parameters", f"no parameter {key!r} in this workflow", key=key)
                continue
            try:
                v = parameter_value(p, value)
            except WorkflowError as e:
                refuse("parameters", str(e), key=key)
                continue
            if v != p.get("value"):
                what.append(f"{param_words(p)}: {_words(p.get('value'))} → {_words(v)}")
                p["value"] = v
    if ch.get("settings"):
        pins = dict(new.get("settings") or {})
        for key, value in ch["settings"].items():
            s = sett.BY_KEY.get(key)
            if s is None:
                refuse("settings", f"unknown setting {key!r}", key=key)
                continue
            try:
                v = sett.coerce(key, value)
            except sett.SettingError as e:
                refuse("settings", str(e), key=key)
                continue
            if v is None and key in pins:
                pins.pop(key)
                what.append(f"{s.label}: no longer pinned")
            elif v is not None and pins.get(key) != v:
                what.append(f"{s.label}: {sett.value_words(key, pins.get(key))} → {sett.value_words(key, v)}")
                pins[key] = v
        new["settings"] = pins
    cols_changed = False
    if ch.get("sheet_columns") is not None:
        cols_changed = _edit_columns(old, new, ch["sheet_columns"], refuse, what)
    if ch.get("sheet_template") is not None:
        t = str(ch["sheet_template"]).replace("\r\n", "\n")
        if len(t) > MAX_TEMPLATE:
            refuse("sheet_template", f"a template of at most {MAX_TEMPLATE} characters")
        elif t.strip() != (old.get("sheet_template") or "").strip():
            new["sheet_template"] = t
            what.append("Sheet template text edited")
    if cols_changed:
        new["sheet_template"] = sheet_with_columns(new.get("sheet_template") or "", new["sheet_columns"])
    if errors:
        raise EditRefused(errors)
    return new, what


def _edit_steps(old, new, items, refuse, what):
    """Steps moved, reworded or left out (apply_edit)."""
    steps = list(old.get("steps") or [])
    refs = list(old.get("step_refs") or [None] * len(steps))
    if not steps:
        if items:
            refuse("steps", "this workflow has no steps yet: they come from the first analysis run with it")
        return
    order, texts, n_err = [], [], 0
    for k, it in enumerate(items):
        it = it if isinstance(it, dict) else {}
        try:
            i = int(it.get("from"))
        except (TypeError, ValueError):
            i = -1
        if not 0 <= i < len(steps) or i in order:
            refuse("steps", "a step can only be moved, reworded or left out here", index=k)
            n_err += 1
            continue
        text = re.sub(r"\s+", " ", str(steps[i] if it.get("text") is None else it["text"])).strip()
        if not text:
            refuse("steps", f"step {k + 1} needs its text (leave the step out instead)", index=i)
            n_err += 1
        elif len(text) > MAX_STEP:
            refuse("steps", f"step {k + 1}: at most {MAX_STEP} characters", index=i)
            n_err += 1
        order.append(i)
        texts.append(text)
    if n_err:
        return
    if not order:
        refuse("steps", "a workflow keeps at least one step")
        return
    removed = [i for i in range(len(steps)) if i not in order]
    flow_out = [refs[i]["flow"] for i in removed if refs[i] and refs[i].get("flow") is not None]
    if flow_out:
        rec, skip0 = old.get("recipe") or {}, old.get("skip_ops")
        together = removal_problems(rec, skip0, flow_out)
        if together:
            # the steps the replay needs: putting one back clears some of the problems
            flagged = False
            for i in removed:
                fi = (refs[i] or {}).get("flow")
                if fi is None:
                    continue
                without = set(removal_problems(rec, skip0, [x for x in flow_out if x != fi]))
                need = [w for w in together if w not in without]
                if need:
                    flagged = True
                    refuse("steps", f"“{steps[i]}” is kept: a replay without the model needs it ({'; '.join(need)})",
                           index=i)
            if not flagged:
                refuse("steps", "these steps are kept: a replay without the model needs them (" + "; ".join(together)
                       + ")", index=removed[0])
            return
    kept = [i for i in range(len(steps)) if i in order]
    new["steps"] = texts
    new["step_refs"] = [refs[i] for i in order]
    skip = list(old.get("skip_ops") or [])
    for i in removed:
        if refs[i] and not _skipped(refs[i], skip):
            skip.append({k: refs[i][k] for k in ("flow", "plate", "assay", "i") if k in refs[i]})
        what.append(f"Step left out: “{steps[i]}”")
    new["skip_ops"] = skip
    if any(refs[i] for i in removed):
        _refresh_parameters(old, new)
    if order != kept:
        what.append("Steps reordered (" + ", ".join(str(kept.index(i) + 1) for i in order) + ")")
    for pos, (i, t) in enumerate(zip(order, texts), 1):
        if t != steps[i]:
            what.append(f"Step {pos} reworded: “{t}”")


def _refresh_parameters(old, new):
    """The parameters of the recipe without the steps left out, keeping the defaults already edited. A setting
    parameter stays (it is a setting of the run, pinned for the guided run, not a step of its own)."""
    keep = {p["key"]: p.get("value") for p in old.get("parameters") or []}
    fresh = []
    for p in parameters(effective_recipe(new)):
        if p["key"] in keep:
            p["value"] = keep[p["key"]]
        fresh.append(p)
    have = {p["key"] for p in fresh}
    fresh += [p for p in old.get("parameters") or [] if p.get("kind") == "setting" and p["key"] not in have]
    new["parameters"] = fresh


def _edit_columns(old, new, items, refuse, what):
    """Sample columns added, renamed or removed (apply_edit). Returns whether they changed."""
    cur = [str(c) for c in old.get("sheet_columns") or []]
    out, seen, n_err = [], set(), 0
    for k, it in enumerate(items):
        it = it if isinstance(it, dict) else {"name": it, "from": it if str(it) in cur else None}
        name = re.sub(r"\s+", " ", str(it.get("name") or "")).strip()
        src = it.get("from")
        if not name:
            refuse("sheet_columns", f"column {k + 1} needs a name (remove it instead)", index=k)
        elif len(name) > MAX_COLUMN or BAD_COLUMN.search(name):
            refuse("sheet_columns", f"“{name[:MAX_COLUMN]}”: a column name of at most {MAX_COLUMN} characters, without "
                                    "commas or semicolons", index=k)
        elif name.lower() in seen:
            refuse("sheet_columns", f"the column “{name}” is there twice", index=k)
        elif src is not None and str(src) not in cur:
            refuse("sheet_columns", f"no column “{src}” to rename", index=k)
        else:
            seen.add(name.lower())
            out.append((name, None if src is None else str(src)))
            continue
        n_err += 1
    if len(out) > MAX_COLUMNS:
        refuse("sheet_columns", f"at most {MAX_COLUMNS} sample columns")
        n_err += 1
    names = [n for n, _ in out]
    if n_err or names == cur:
        return False
    kept = {s for _, s in out if s is not None}
    for n, s in out:
        if s is None:
            what.append(f"Sheet column “{n}” added")
        elif n != s:
            what.append(f"Sheet column “{s}” renamed “{n}”")
    for c in cur:
        if c not in kept:
            what.append(f"Sheet column “{c}” removed")
    if [s for _, s in out if s is not None] != [c for c in cur if c in kept]:
        what.append("Sheet columns reordered")
    new["sheet_columns"] = names
    return True


# ------------------------------------------------------------------ the figure page
def _panels_meta(run):
    return methods_mod._read(Path(run) / "final_figures", "panels.json", {}) or {}


def _kind(p):
    return (p.get("meta") or {}).get("kind") or p.get("kind")


def figure_page(run_dir):
    """The figure page of a run as style-level edits another run can start from, or None (nothing was edited). Text
    edits, annotations and own panel letters name this run's texts: they are left out (and listed in left_out)."""
    from . import figedits as FE
    run = Path(run_dir)
    ed = FE.load(run)
    if FE.is_empty(ed):
        return None
    index = {p["id"]: {"kind": _kind(p), "title": p.get("title") or p["id"]}
             for p in _panels_meta(run).get("panels") or []}
    page = {"v": 1, "preset": ed["preset"], "palette": ed["palette"], "continuous": ed["continuous"],
            "text_size": ed["text_size"], "colors": dict(ed["colors"] or {}),
            "letters": {"size": ed["letters"]["size"]} if (ed["letters"] or {}).get("size") else {},
            "layout_template": ed["layout_template"], "arrangement": None, "show_as": dict(ed["show_as"] or {}),
            "details": json.loads(json.dumps(ed["details"] or {})), "hidden": list(ed["hidden"] or []),
            "shown_extra": list(ed["shown_extra"] or []), "lab_style": ed.get("lab_style"), "left_out": []}
    L = ed["layout"] or {}
    if L.get("panels"):
        page["arrangement"] = {"journal": L.get("journal") or "double",
                               **({"width_mm": L["width_mm"]} if L.get("width_mm") else {}),
                               "panels": [{k: c[k] for k in ("id", "x_mm", "y_mm", "w_mm", "row") if k in c}
                                          for c in L["panels"]]}
    used = (set(page["show_as"]) | set(page["details"]) | set(page["hidden"]) | set(page["shown_extra"])
            | {c["id"] for c in (page["arrangement"] or {}).get("panels", [])}) - {"*"}
    page["panels"] = {pid: index.get(pid, {"kind": None, "title": pid}) for pid in sorted(used)}
    n_text = sum(len(v) for v in (ed["text"] or {}).values())
    n_ann = sum(len(v) for v in (ed["annotations"] or {}).values())
    if n_text:
        page["left_out"].append(f"{n_text} text edit{'s' if n_text > 1 else ''} (they name this analysis's own texts)")
    if n_ann:
        page["left_out"].append(f"{n_ann} annotation{'s' if n_ann > 1 else ''} (written for this analysis's data)")
    if (ed["letters"] or {}).get("text"):
        page["left_out"].append("panel letters typed by hand")
    page["summary"] = describe_page(page)
    return page


def describe_page(page):
    """One line for the workflow page: 'Layout flow B · Compact format · Tol muted · box + dots'."""
    from . import figlayouts as FL
    from . import figstyle as FS
    if not page:
        return ""
    parts = []
    t = page.get("layout_template")
    if t:
        L = FL.BY_ID.get(t)
        parts.append(f"Layout {L['board']} {L['letter']}" if L else f"Layout {t}")
    elif (page.get("arrangement") or {}).get("panels"):
        n = len(page["arrangement"]["panels"])
        parts.append(f"{n} panel{'s' if n > 1 else ''} arranged")
    if page.get("preset"):
        parts.append(f"{FS.preset(page['preset'])['name']} format")
    if page.get("palette") in FS.PALETTES:
        parts.append(FS.PALETTES[page["palette"]]["name"])
    forms = [v for v in (page.get("show_as") or {}).values() if v in FS.FORMS]
    if forms:
        top = max(sorted(set(forms)), key=forms.count)
        parts.append(FS.FORMS[top]["label"].lower() + (" and others" if len(set(forms)) > 1 else ""))
    err = ((page.get("details") or {}).get("*") or {}).get("error")
    if err:
        parts.append({"sd": "SD", "sem": "SEM", "ci95": "95% CI"}.get(err, err) + " error bars")
    if page.get("colors"):
        parts.append(f"{len(page['colors'])} group colour{'s' if len(page['colors']) > 1 else ''}")
    if page.get("lab_style"):
        parts.append(f"style “{page['lab_style'].get('name')}”")
    return " · ".join(parts) or "the default page"


def page_edits(page, meta, current=None):
    """(edit set, notes) that start a run's figures from a workflow's figure page. Per-panel entries go to the panel
    with the same id, else to the one panel of the same kind that has no entry of its own; a panel this run lacks is
    skipped and said in the notes. The page holds no text or data edits, so data marks are never touched."""
    from . import figedits as FE
    from . import figlayouts as FL
    ed = FE.normalize(current)
    by = {p["id"]: p for p in meta.get("panels") or []}
    info = page.get("panels") or {}
    notes, skipped = [], []

    def title(pid):
        return (info.get(pid) or {}).get("title") or pid

    def skip(pid):
        if pid not in skipped:
            skipped.append(pid)
            notes.append(f"Panel “{title(pid)}” is not in this analysis: skipped")

    for k in ("preset", "palette", "continuous", "text_size"):
        if page.get(k) is not None:
            ed[k] = page[k]
    if page.get("colors"):
        ed["colors"] = {**(ed["colors"] or {}), **page["colors"]}
    if (page.get("letters") or {}).get("size"):
        ed["letters"] = {**(ed["letters"] or {}), "size": page["letters"]["size"]}
    if page.get("lab_style"):
        ed["lab_style"] = page["lab_style"]
    tpl = page.get("layout_template")
    if tpl:
        try:
            ed = FL.apply(meta, tpl, ed, ed.get("preset") or meta.get("preset"))
            for m in (ed.get("layout") or {}).get("missing") or []:
                notes.append(f"Layout slot “{m.get('label')}” not filled here: {m.get('text')}")
        except ValueError as e:
            notes.append(f"Layout not used: {e}")
            tpl = None
    if not tpl:
        A = page.get("arrangement") or {}
        cells = []
        for c in A.get("panels") or []:
            if c["id"] in by:
                cells.append(dict(c))
            else:
                skip(c["id"])
        if cells:
            ed["layout"] = {"journal": A.get("journal") or "double", "panels": cells,
                            **({"width_mm": A["width_mm"]} if A.get("width_mm") else {})}
        ed["hidden"] = [p for p in page.get("hidden") or [] if p in by]
        ed["shown_extra"] = [p for p in page.get("shown_extra") or [] if p in by]
    own = set(page.get("show_as") or {}) | set(page.get("details") or {})
    for field, word in (("show_as", "“Show data as”"), ("details", "Details")):
        src = page.get(field) or {}
        out = dict(ed.get(field) or {})
        if "*" in src:
            out["*"] = src["*"]
        for pid, v in src.items():
            if pid == "*":
                continue
            q = pid if pid in by else None
            if q is None:
                k = (info.get(pid) or {}).get("kind")
                cands = [x for x, p in by.items() if k and _kind(p) == k and x not in own and x not in out]
                q = cands[0] if len(cands) == 1 else None
                if q is not None:
                    notes.append(f"{word} of “{title(pid)}” used for “{by[q].get('title') or q}” (the same kind of panel)")
            if q is None:
                skip(pid)
                continue
            out[q] = v
        ed[field] = out
    return ed, notes


def apply_figure_page(run_dir, wf):
    """A finished run's figures started from its workflow's page: a new figure-edit version after figedits' rules
    (undo goes back to the drawing without it). Writes final_figures/workflow_page.json (the figure check shows its
    notes). Never raises: a failure is returned in the record."""
    page = (wf or {}).get("figure_page")
    if not page:
        return None
    from . import figedits as FE
    from . import figspec
    from . import figures as F
    run = Path(run_dir)
    rec = {"workflow": wf.get("name"), "slug": wf.get("slug"), "summary": page.get("summary"), "notes": [],
           "left_out": page.get("left_out") or [], "t": round(time.time(), 1)}
    try:
        meta = F.build(run)
        ed, notes = page_edits(page, meta, FE.load(run))
        clean, warn = FE.validate(ed, {p["id"]: p for p in meta["panels"]}, series=figspec.sample_colors(run)["order"],
                                  style=meta["style"])
        rec["notes"] = notes + [w for w in warn if w not in notes]
        summary = f"Figure page from the workflow “{wf.get('name')}”"
        skipped = [re.sub(r"^Panel (“.*”) is not in this analysis: skipped$", r"\1", n) for n in notes
                   if n.endswith("skipped")]
        if skipped:
            summary += f"; skipped {', '.join(skipped)} (not in this analysis)"
        rec["version"] = FE.save(run, clean, summary)["n"]
        F.build(run)
    except Exception as e:  # noqa: BLE001 - the run itself is finished; its figures keep the default page
        rec["error"] = f"{type(e).__name__}: {e}"
    out = run / "final_figures" / "workflow_page.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rec, indent=1, default=str))
    return rec


# ------------------------------------------------------------------ applying
def guided(wf, overrides=None, question=None):
    """(settings to pin, extra system-prompt text) for an agent run that follows the workflow: its steps in their
    (edited) order and words, without the steps left out; its parameter defaults (edited in the workflow page, or
    overridden for this run); and its default question (or this run's), as the agent's focus the way the start sheet's
    question is. A workflow with no steps yet (saved from the start sheet) asks the agent to plan from the sheet."""
    from .settings import clean
    from .start_sheet import focus_note
    wf = upgrade(wf)
    overrides = overrides or {}
    settings = dict(wf.get("settings") or {})
    from .environment import SETTING_OF          # the backends the workflow pins arrive as their settings
    for backend, want in (wf.get("backends") or {}).items():
        if backend in SETTING_OF and want:
            settings.setdefault(SETTING_OF[backend], want)
    lines = []
    for p in wf.get("parameters", []):
        v = overrides.get(p["key"], p["value"])
        if p["kind"] == "setting":
            settings[p["key"]] = v
        else:
            lines.append(f"- {p['label']}: start from {v}")
    steps = wf.get("steps") or []
    text = (f"\n\nThis analysis follows the lab's saved workflow \"{wf['name']}\""
            + (f" ({wf['description']})" if wf.get("description") else "") + ". ")
    if steps:
        text += ("Do the same analysis on this data, in this order, unless the data shows a step does not fit (then "
                 "say why):\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1)))
    else:
        text += ("The workflow has no steps yet (they come from the first analysis run with it): plan the analysis "
                 "from the experiment sheet as usual, with steps simple enough to repeat on the next data set.")
    if lines:
        text += ("\nThresholds from the workflow (check each in this data's densities; move it if the valley "
                 "is elsewhere and say so):\n" + "\n".join(lines))
    text += "\n"
    from .custom_step import guided_text           # custom steps: their code is the starting point
    text += guided_text({"recipe": effective_recipe(wf)})
    q = question if question else wf.get("question")
    if q:
        text += focus_note(q)
    return clean(settings), text


def flow_ops(wf, overrides=None):
    """The workflow's flow operations with each threshold set for new data (fixed value or 'auto'), without the
    operations of the steps left out in the workflow page."""
    overrides = overrides or {}
    params = {p["key"]: overrides.get(p["key"], p["value"]) for p in wf.get("parameters", []) if p["kind"] == "threshold"}
    ops = json.loads(json.dumps((effective_recipe(wf).get("flow") or {}).get("ops", [])))
    if not ops:
        raise WorkflowError("this workflow has no flow steps to replay")
    for o in ops:
        if o["op"] == "gate":
            for r in o["rules"]:
                key = f"gate:{o['name']}:{r['channel']}"
                if key in params:
                    v = params[key]
                    r["threshold"] = "auto" if str(v).lower() == "auto" else float(v)
                elif isinstance(r.get("threshold"), dict):
                    r["threshold"] = "auto"
        elif o["op"] == "gate_2d":
            # a shape drawn per sample names the old samples: new files get the "*" shape, else the first one
            for k in ("polygon", "rectangle", "ellipse"):
                v = o.get(k)
                if isinstance(v, dict) and not ({"center", "axes"} & set(v)):
                    o[k] = v.get("*", next(iter(v.values())))
    return ops


def replay_flow(wf, data_dir, out_dir, overrides=None, event_log=None, custom_approvals=None, allow_env_change=False):
    """Apply a flow workflow to new FCS files without the model. Returns the run's meta dict. A workflow with custom
    steps replays them after the gates, only when every one's code is approved on this machine (custom_approvals:
    custom_step.Approvals). The environment is checked against the analysis the workflow was saved from first
    (environment.guard_workflow; a result-affecting difference needs allow_env_change)."""
    import pandas as pd

    from . import custom_step as custom_mod
    from . import environment as env_mod
    from . import report as report_mod
    from . import tools as T
    from . import verifier
    custom = custom_mod.workflow_steps({"recipe": effective_recipe(wf)})
    if custom and (custom_approvals is None or custom_mod.unapproved({"recipe": effective_recipe(wf)}, custom_approvals)):
        raise WorkflowError("this workflow's custom code is not approved on this machine")
    env_check = env_mod.guard_workflow(wf, allow=allow_env_change)
    t0 = time.time()
    ws = T.Workspace(data_dir, out_dir)
    ws.sheet_text = wf.get("sheet_template", "")
    T.execute(ws, "flow_load", {})
    if ws.flow is None:
        raise WorkflowError("no FCS files could be read in this folder")
    fs = ws.flow
    errors = []
    for o in flow_ops(wf, overrides):
        kw = {k: v for k, v in o.items() if k != "op"}
        try:
            getattr(fs, o["op"])(**kw)
        except Exception as e:  # noqa: BLE001 - reported in the run, the rest still runs
            errors.append(f"{o['op']} {o.get('name', '')}: {e}")
    ws.findings.extend(fs.panel_check())
    if custom:
        errors += custom_mod.replay_into(ws, custom, {s["custom"]["sha256"] for s in custom})
    verifier.verify(ws)
    pops = fs.population_table()
    pops.to_csv(ws.out_dir / "populations.csv", index=False)
    ws.outputs.append("populations.csv")
    rows = []
    for name in fs.metrics:
        for s in fs.samples:
            a = ws.store.get(f"flow/metric/{name}/{s}")
            if a is not None:
                rows.append({"sample": s, "metric": name, "value": round(a.value, 3)})
    if rows:
        pd.DataFrame(rows).pivot(index="sample", columns="metric", values="value").reset_index()\
            .to_csv(ws.out_dir / "metrics.csv", index=False)
        ws.outputs.append("metrics.csv")
    ws.save_state()
    lines = [f"# {wf['name']}: applied without the model", "",
             f"The saved workflow \"{wf['name']}\" was applied to {len(fs.samples)} file(s): "
             + ", ".join(fs.samples) + ". Thresholds: "
             + "; ".join(f"{p['label']} {(overrides or {}).get(p['key'], p['value'])}"
                         for p in wf.get("parameters", []) if p["kind"] == "threshold") + ".", ""]
    if rows:
        lines += ["## Results", "", "| sample | " + " | ".join(fs.metrics) + " |",
                  "|" + " --- |" * (len(fs.metrics) + 1)]
        for s in fs.samples:
            vals = []
            for m in fs.metrics:
                a = ws.store.get(f"flow/metric/{m}/{s}")
                vals.append(f"{a.value:.2f}%" if a is not None and a.value == a.value else "-")
            lines.append(f"| {s} | " + " | ".join(vals) + " |")
        lines.append("")
    if errors:
        lines += ["## Steps that could not be applied", ""] + [f"- {e}" for e in errors] + [""]
    lines.append(report_mod.findings_section(ws))
    if custom:
        lines.append(custom_mod.report_section(ws, [a for a in ws.store.items if custom_mod.is_custom(a)]))
    (ws.out_dir / "report.md").write_text("\n".join(lines))
    T.export_reproduction(ws)
    findings = [f.to_dict() for f in ws.findings.items]
    (ws.out_dir / "findings.json").write_text(json.dumps(findings, indent=1, default=str))
    meta = {"reason": "finished" if not errors else "finished with errors", "finished": True, "mode": "replay",
            "workflow": wf["slug"], "model": None, "wall_s": round(time.time() - t0, 1), "outputs": ws.outputs,
            "data_dir": str(ws.data_dir), "errors": errors, "settings": wf.get("settings") or {},
            "overrides": overrides or {}}
    meta["environment"] = env_mod.write_run_record(ws, replay=env_mod.replay_block(
        f"workflow {wf.get('slug')}", env_check["recorded"], env_check))
    (ws.out_dir / "meta.json").write_text(json.dumps(meta, indent=1, default=str))
    methods_mod.write_methods(ws.out_dir)
    if event_log:
        event_log("workflow_applied", name=wf["name"], mode="replay", errors=errors or None)
    return meta
