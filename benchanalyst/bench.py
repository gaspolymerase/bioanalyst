"""The analysis bench (the Analysis stage): a finished analysis's steps in bench words, dry runs of a changed step, and
the changes that make a new version.

Steps come from the run's own recorded tool calls (trajectory.jsonl, as revise replays them), named and described by
the step registry (step_meta.py). A dry run is revise.preview: the recorded calls run again, without the model, into a
scratch folder outside the run, with the changed parameters put into that step's calls by a change hook registered
with revise ("bench_args"). Apply is revise.regate with exactly the same changes, so a preview and the version it
makes give the same numbers.

Partial results are kept so a dry run is quick: the finished result of each change (dragging back and forth asks for
the same values again), and the replay's state just before a step (the workspace, deep-copied, and its files), so the
next change of that step starts there instead of loading and recomputing every step before it. A workspace that
cannot be copied (an open movie file, say) just replays from the start.

    steps(run_dir) -> {"steps": [...], "assay": ..., "flow": bool}
    changes_for(run_dir, step_id, params) -> [change dicts] for revise.preview / revise.regate
    check_params(step, params) -> (clean params, [problems])
    preview(run_dir, step_id, params=None, changes=None, job=None) -> before / after of the step and what follows
"""

import atexit
import copy
import hashlib
import json
import math
import re
import shutil
import tempfile
import threading
import time
from collections import OrderedDict
from pathlib import Path
from types import SimpleNamespace

from . import revise
from . import step_meta as sm
from .artifacts import ArtifactStore, clean_id_part

KIND = "bench_args"
PREVIEW_CACHE_MAX = 24          # finished dry runs kept (their scratch folders too)
SNAPSHOT_MAX = 6                # replay states kept (each holds a copy of a workspace in memory)
SNAPSHOT_MIN_S = 0.4            # a step whose earlier steps take less than this replays from the start
_LOCK = threading.RLock()
_RUN_LOCKS: dict[str, threading.Lock] = {}
_PREVIEWS: "OrderedDict[tuple, dict]" = OrderedDict()
_SNAPS: "OrderedDict[tuple, SimpleNamespace]" = OrderedDict()
_STEPS: dict[tuple, dict] = {}
_SCRATCH = [None]


class BenchError(ValueError):
    """The bench cannot do this; the message says why in the scientist's words."""


# ------------------------------------------------------------------ scratch folders (never inside the run)
def scratch_root() -> Path:
    if _SCRATCH[0] is None or not _SCRATCH[0].exists():
        _SCRATCH[0] = Path(tempfile.mkdtemp(prefix="ba-bench-"))
        atexit.register(shutil.rmtree, _SCRATCH[0], True)
    return _SCRATCH[0]


def scratch_file(rel) -> Path | None:
    """A file in a dry run's scratch folder, by its path under the scratch root (None outside it)."""
    root = scratch_root().resolve()
    p = (root / rel).resolve()
    return p if root in p.parents and p.is_file() else None


def _run_lock(run_dir):
    with _LOCK:
        return _RUN_LOCKS.setdefault(str(Path(run_dir).resolve()), threading.Lock())


def _stamp(run_dir):
    run_dir = Path(run_dir)
    out = []
    for n in ("trajectory.jsonl", "artifacts.json", "reviews.json", "labels.json", "plan.json", "final_figures/panels.json",
              "decide.json"):
        p = run_dir / n
        out.append(p.stat().st_mtime_ns if p.exists() else 0)
    return tuple(out)


# ------------------------------------------------------------------ the change hook (registered with revise)
def bench_hook(ws, name, args, changes):
    """revise.CHANGE_HOOKS entry, first in the list: the bench's changed parameters ({"kind": "bench_args", "calls":
    {call index: {param: value}}}) put into the recorded call at that index. The other hooks (earlier review decisions)
    are applied first, so the scientist's new values win where both touch the same argument."""
    i = getattr(ws, "replay_index", None)
    mine = [c for c in changes if c.get("kind") == KIND and str(i) in (c.get("calls") or {})
            and (c.get("tools") or {}).get(str(i)) in (None, name)]
    if not mine:
        return None
    new, keys = args, set()
    for h in revise.CHANGE_HOOKS:
        if h is bench_hook:
            continue
        got = h(ws, name, new, changes)
        if got is not None:
            new, k = got
            keys |= set(k)
            break
    if new is None:                                  # an earlier decision left this call out
        return None, keys
    new = dict(new)
    for c in mine:
        for k, v in (c["calls"][str(i)] or {}).items():
            if v is None:
                new.pop(k, None)                     # back to the tool's default
            else:
                new[k] = v
        keys.add(revise._change_key(c))
    return new, keys


def change_text(c):
    return c.get("text") or "parameters changed: " + "; ".join(
        ", ".join(f"{k} = {v}" for k, v in (p or {}).items()) for p in (c.get("calls") or {}).values())


def _register_with_revise():
    if bench_hook not in revise.CHANGE_HOOKS:
        revise.CHANGE_HOOKS.insert(0, bench_hook)
    revise.CHANGE_TEXT[KIND] = change_text
    return True


_register_with_revise()


# ------------------------------------------------------------------ steps
def _read(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, json.JSONDecodeError, ValueError):
        return default


def _prior_changes(run_dir):
    reviews = _read(Path(run_dir) / "reviews.json", []) or []
    out = []
    for r in reviews:
        a = r.get("applied")
        if isinstance(a, list):
            out += [c for c in a if isinstance(c, dict) and c.get("kind")]
        else:
            out += [c for c in (a or {}).get("changes") or [] if c.get("kind")]
    return out


def _effective(run_dir, calls):
    """Each call's arguments with the earlier review decisions in them (what the replay runs), as far as the hooks
    can say without the data; the recorded arguments where a hook needs the workspace."""
    prior = _prior_changes(run_dir)
    if not prior:
        return [a for _, a in calls]
    stub = SimpleNamespace(assays={}, flow=None, replay_index=0, replay_calls=calls, replay_src=Path(run_dir))
    out = []
    for i, (name, args) in enumerate(calls):
        stub.replay_index = i
        got = args
        for h in revise.CHANGE_HOOKS:
            if h is bench_hook:
                continue
            try:
                r = h(stub, name, args, prior)
            except Exception:  # noqa: BLE001 - the hook needs the data: show the recorded arguments
                r = None
            if r is not None:
                got = r[0] if r[0] is not None else args
                break
        out.append(got)
    return out


def _panel_detector(rec):
    panel = {}
    for o in ((rec.get("flow") or {}).get("ops") or []):
        if o.get("op") == "declare_panel":
            panel.update(o.get("panel") or {})

    def det(ch):
        if ch in panel:
            return ch
        for d, stain in panel.items():
            if str(stain).split()[0].lower() == str(ch).lower() or str(stain).lower() == str(ch).lower():
                return d
        return ch
    return det, panel


def _ran_words(m, argsets):
    n = len(argsets)
    times = {2: "twice", 3: "three times"}.get(n, f"{n} times")
    keys = sorted({k for a in argsets for k in a} - {"images", "files", "filename", "columns"})
    differ = [k for k in keys if len({json.dumps(a.get(k), sort_keys=True, default=str) for a in argsets}) > 1]
    if not differ:
        return f"ran {times} with the same settings"
    if len(differ) == 1:
        k = differ[0]
        vals = [a.get(k) for a in argsets]
        p = m.param(k)
        if k == "group_by":
            words = [f"per {v or 'sample'}" for v in vals]
        else:
            words = [sm.fmt(v) or "default" for v in vals]
            if p is not None and p.type not in ("text", "list"):
                words = [f"{p.name.lower()} {w}" for w in words]
        return f"ran {times}: " + ", then ".join(words)
    names = [(m.param(k).name.lower() if m.param(k) else k.replace("_", " ")) for k in differ[:3]]
    return f"ran {times} with different {', '.join(names)}"


def _value_of(p, args):
    if p.key in args:
        return args[p.key]
    return None if p.default is sm.MISSING else p.default


def _param_rows(m, argsets):
    rows = []
    for p in m.params:
        vals = [_value_of(p, a) for a in argsets]
        same = len({json.dumps(v, sort_keys=True, default=str) for v in vals}) <= 1
        d = p.public()
        d["value"] = vals[0] if same else None
        d["values"] = None if same else vals
        d["is_default"] = same and (p.key not in argsets[0]) and p.default is not sm.MISSING
        d["adjustable"] = bool(p.adjustable and same and p.type in ("number", "integer", "choice", "boolean", "text"))
        if p.type == "text" and p.adjustable and not p.choices:
            d["adjustable"] = False
        rows.append(d)
    return rows


def _flow_gate_params(run_dir, args, store, det):
    """A flow gate's cuts as parameters: one per rule, the stored threshold per sample when it was 'auto'."""
    rows = []
    name = args.get("name")
    for r in args.get("rules") or []:
        ch = r.get("channel")
        th = r.get("threshold", "auto")
        per = {}
        for aid, a in store.items():
            mt = re.match(rf"^flow/([^/]+)/gate/{re.escape(clean_id_part(name))}/{re.escape(clean_id_part(det(ch)))}$", aid)
            if mt and a.kind == "number":
                per[mt.group(1)] = a.value
        typed_raw = str(r.get("units") or "").strip().lower() in ("raw", "stored", "linear")
        if isinstance(th, (int, float)) and not typed_raw:     # a raw-unit cut is shown on the gating scale
            val = float(th)
        elif per and len({round(v, 6) for v in per.values()}) == 1:
            val = next(iter(per.values()))
        else:
            val = None
        rows.append({"key": f"cut:{ch}", "name": f"Cut on {ch}", "unit": "", "type": "number", "min": None,
                     "max": None, "choices": [], "default": None, "step": None, "value": val,
                     "values": per if val is None and per else None, "is_default": False, "adjustable": True,
                     "op": r.get("op", ">"), "channel": ch, "detector": det(ch), "auto": th == "auto",
                     "does": f"Events {'above' if r.get('op', '>') == '>' else 'below'} this {ch} value are "
                             f"{name}; drag the line on the plot or type it."})
    return rows


def _figures_for(m, argsets, items, run_dir):
    seen, out = set(), []
    for a in argsets:
        for pat in m.figures:
            pp = sm.expand(pat, sm.call_args(a))
            if pp is None:
                continue
            for aid, art in sm.matching(items, pp):
                if art.kind == "figure" and art.path and aid not in seen:
                    seen.add(aid)
                    out.append({"id": aid, "label": art.label or aid, "path": art.path, "tab": sm.tab_for(aid)})
    return out


def _panel_patterns(m, argsets):
    """The step's panel ID patterns with its calls' arguments in them (a population's volcano, a test's contrast);
    a pattern naming an argument the calls lack is dropped. In pattern order, without repeats."""
    out = []
    for pat in m.panels:
        for a in argsets or [{}]:
            if pat.startswith("value:"):          # a results panel by the stored value it draws (compare_groups)
                key = pat[len("value:"):].strip("{}")
                pp = f"value:{a[key]}" if isinstance((a or {}).get(key), str) else None
            else:
                pp = sm.expand(pat, sm.call_args(a)) if "{" in pat else pat
            if pp is not None and pp not in out:
                out.append(pp)
    return out


def _panels_for(m, run_dir, argsets=None):
    if not m.panels:
        return []
    meta = _read(Path(run_dir) / "final_figures" / "panels.json", {}) or {}
    import fnmatch
    out, seen = [], set()
    pats = _panel_patterns(m, argsets)
    for pat in pats:                      # the registry's order: the step's own result first
        for p in meta.get("panels") or []:
            pid = str(p.get("id", ""))
            if pat.startswith("value:"):
                if pid in seen or p.get("value_id") != pat[len("value:"):]:
                    continue
            elif pid in seen or not fnmatch.fnmatchcase(pid.lower(), pat.lower()):
                continue
            f = (p.get("files") or {}).get("png") or (p.get("files") or {}).get("svg")
            if f:
                seen.add(pid)
                out.append({"id": pid, "label": p.get("title") or pid, "path": f, "panel": True,
                            "tab": "By group" if pat.startswith("value:") else sm.tab_for(pid),
                            "legend": p.get("legend") or ""})
    return out


def figures_of(m, argsets, items, run_dir):
    """The figures the Result pane shows for a step, in order (step_meta's combine)."""
    figs = _figures_for(m, argsets, items, run_dir)
    if not m.combine:
        return figs or _panels_for(m, run_dir, argsets)
    pans = _panels_for(m, run_dir, argsets)
    return pans + figs if m.combine == "panels" else figs + pans


_FINDING_PREFIX = {"platereader": ("plate",), "westernblot": ("wb",), "bulkrna": ("bulkrna",),
                   "proteomics": ("proteomics",), "survival": ("survival", "tumour"), "multiplex": ("multiplex",)}


def _attach_findings(out, findings):
    """Each warning goes to the step that raises it (step_meta.FINDINGS), else to its assay's first step."""
    import fnmatch
    for st in out:
        st["findings"] = []
    for f in findings:
        code = f.get("code") or ""
        if f.get("severity") == "info" or not code:
            continue
        item = {"code": code, "severity": f.get("severity"), "message": f.get("message"),
                "acknowledged": f.get("acknowledged")}
        st = next((s for s in out if any(fnmatch.fnmatch(code, p) for p in sm.FINDINGS.get(s["op"], ()))), None)
        if st is None:
            pre = code.split(".")[0]
            st = next((s for s in out if s["kind"] in ("load", "analysis", "stats")
                       and pre in _FINDING_PREFIX.get(s["assay"], (s["assay"],))), None)
        if st is not None:
            st["findings"].append(item)
    for st in out:
        if any(f["severity"] in ("warn", "block") and not f.get("acknowledged") for f in st["findings"]):
            st["status"] = "attn"
        elif st["findings"]:
            st["status"] = "noted"


def _attach_actors(run_dir, out, n_calls):
    """Who decided each step (whodecides.actors: you, the AI, or the AI's suggestion you confirmed), its kind of
    decision, and who decides it from now on (the step's own mode: a manual analysis's step, else decide.json).
    Returns whether the analysis is being built by hand."""
    from . import whodecides as wd
    try:
        acts = wd.actors(run_dir)
    except Exception:  # noqa: BLE001 - a step list without its marks rather than none
        acts = []
    if len(acts) != n_calls:
        acts = [{"actor": "ai", "from_suggestion": False}] * n_calls
    modes = (wd.run_doc(run_dir).get("steps") or {})
    mdoc = _read(Path(run_dir) / "manual.json") or {}
    msteps = mdoc.get("steps") or []
    for st in out:
        idx = [i for i in st["indices"] if i < len(acts)]
        who = [acts[i]["actor"] for i in idx]
        st["actor"] = who[0] if who and all(w == who[0] for w in who) else ("mixed" if who else "ai")
        st["from_suggestion"] = any(acts[i]["from_suggestion"] for i in idx)
        st["decision"] = wd.OP_KIND.get(st["op"])
        ms = msteps[idx[0]] if msteps and idx and idx[0] < len(msteps) else None
        if ms is not None:
            st["manual_id"] = ms["id"]
            st["manual_ids"] = [msteps[i]["id"] for i in idx if i < len(msteps)]
            st["mode"] = ms.get("mode")
        else:
            st["mode"] = modes.get(wd.step_key(st["op"], st["args"]))
    return bool(mdoc)


def _calls_with_results(run_dir):
    """revise._calls with each call's result (parsed JSON when it is whole), aligned with it."""
    tp = Path(run_dir) / "trajectory.jsonl"
    pending, out = {}, []
    for line in tp.read_text().splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e["event"] == "assistant":
            pending = {}
            for c in e.get("tool_calls") or []:
                pending.setdefault(c["function"]["name"], []).append(c["function"]["arguments"])
        elif e["event"] == "tool":
            args = pending[e["name"]].pop(0) if pending.get(e["name"]) else None
            if args is not None and "args" in e:          # the arguments it ran with (whodecides.py)
                args = e["args"]
            if not e["is_error"] and args is not None:
                try:
                    a = json.loads(args or "{}")
                except json.JSONDecodeError:
                    continue
                try:
                    res = json.loads(e.get("result") or "")
                except (json.JSONDecodeError, TypeError):
                    res = None
                out.append((e["name"], a, res))
    return out


def _merged_args(argsets):
    """One argument dict for a step that ran several times: values that differ become the list of them."""
    if len(argsets) == 1:
        return argsets[0]
    out = {}
    for k in dict.fromkeys(k for a in argsets for k in a):
        vals = [a.get(k) for a in argsets]
        if len({json.dumps(v, sort_keys=True, default=str) for v in vals}) == 1:
            out[k] = vals[0]
        elif all(isinstance(v, (str, int, float)) or v is None for v in vals):
            out[k] = [v for v in dict.fromkeys(vals) if v is not None]
        else:
            out[k] = vals[-1]
    return out


def steps(run_dir):
    """The bench's steps for a finished run: plain names, a summary of what each did, parameters with ranges, figures,
    key numbers. Repeated calls of one step are shown once with how they differed."""
    run_dir = Path(run_dir)
    if not (run_dir / "trajectory.jsonl").exists():
        raise BenchError("this analysis has no recorded steps")
    key = (str(run_dir.resolve()), _stamp(run_dir))
    with _LOCK:
        if key in _STEPS:
            return copy.deepcopy(_STEPS[key])
    calls = revise._calls(run_dir)
    withres = _calls_with_results(run_dir)
    results = [r for _, _, r in withres] if len(withres) == len(calls) else [None] * len(calls)
    eff = _effective(run_dir, calls)
    items = ArtifactStore.load(run_dir).items if (run_dir / "artifacts.json").exists() else {}
    rec = _read(run_dir / "recipe.json", {}) or {}
    det, panel = _panel_detector(rec)
    findings = _read(run_dir / "findings.json", []) or []
    groups: "OrderedDict[str, dict]" = OrderedDict()
    outputs = []
    for i, (name, _) in enumerate(calls):
        m = sm.meta_for(name)
        args = eff[i] or {}
        if m.kind == "hidden" or name in revise.SKIP_ON_REPLAY:
            continue
        if m.kind == "output":
            outputs.append((i, name, args))
            continue
        label = sm.plain_name(m, args)
        gkey = name if m.merge == "once" else f"{name}|{label}"
        g = groups.setdefault(gkey, {"op": name, "meta": m, "indices": [], "argsets": [], "label": label,
                                     "results": []})
        g["indices"].append(i)
        g["argsets"].append(args)
        g["results"].append(results[i])
    out = []
    assays = []
    for g in groups.values():
        m, argsets, idx = g["meta"], g["argsets"], g["indices"]
        defaults = {p.key: p.default for p in m.params if p.default is not sm.MISSING and p.default is not None}
        summary = sm.fill(m.summary, items, sm.call_args({**defaults, **_merged_args(argsets)}), g["results"][-1])
        st = {"id": f"s{idx[0]}", "op": g["op"], "name": g["label"], "summary": summary, "kind": m.kind,
              "assay": m.assay, "indices": idx, "ran": len(idx), "ran_words": _ran_words(m, argsets) if len(idx) > 1 else "",
              "fallback": m.fallback, "args": argsets[0], "status": "ok"}
        if g["op"] == "flow_gate":
            st["params"] = _flow_gate_params(run_dir, argsets[0], items, det)
            st["population"] = argsets[0].get("name")
            st["parent"] = argsets[0].get("parent")
        elif g["op"] == "flow_gate_2d":
            st["params"] = [{"key": "polygon", "name": "Gate shape", "type": "polygon", "unit": "", "min": None,
                             "max": None, "choices": [], "default": None, "step": None, "adjustable": True,
                             "value": argsets[0].get("polygon") or argsets[0].get("rectangle") or argsets[0].get("ellipse"),
                             "values": None, "is_default": False,
                             "does": "The gate's corners on the plot: drag them, or type them."}]
            st["population"] = argsets[0].get("name")
            st["parent"] = argsets[0].get("parent")
            st["axes"] = [argsets[0].get("x"), argsets[0].get("y")]
        else:
            st["params"] = _param_rows(m, argsets)
            if g["op"] in ("flow_combine", "flow_metric"):
                st["population"] = argsets[0].get("name") if g["op"] == "flow_combine" else argsets[0].get("numerator")
        st["adjustable"] = any(p.get("adjustable") for p in st["params"])
        st["figures"] = figures_of(m, argsets, items, run_dir)
        st["key_numbers"] = _key_rows(m, argsets, items, None)
        if m.assay and m.assay not in assays and m.kind not in ("setup",):
            assays.append(m.assay)
        out.append(st)
    if outputs:
        names = list(dict.fromkeys(a.get("filename") for _, _, a in outputs if a.get("filename")))
        out.append({"id": f"s{outputs[0][0]}", "op": "output", "name": "Write the tables" if len(outputs) > 1 else
                    "Write the table", "summary": ", ".join(names), "kind": "output", "assay": "",
                    "indices": [i for i, _, _ in outputs], "ran": len(outputs), "ran_words": "", "fallback": False,
                    "args": {}, "params": [], "adjustable": False, "figures": [], "key_numbers": [], "findings": [],
                    "status": "ok", "files": names})
    _attach_findings(out, findings)
    manual = _attach_actors(run_dir, out, len(calls))
    for n, st in enumerate(out, 1):
        st["n"] = n
    flow = any(s["op"] in ("flow_gate", "flow_gate_2d") for s in out)
    doc = {"steps": out, "assay": assays[0] if assays else None, "flow": flow, "n_calls": len(calls),
           "manual": manual}
    with _LOCK:
        _STEPS[key] = copy.deepcopy(doc)
    return doc


def step_of(doc, step_id):
    st = next((s for s in doc["steps"] if s["id"] == step_id), None)
    if st is None:
        raise BenchError(f"no step {step_id!r} in this analysis")
    return st


# ------------------------------------------------------------------ key numbers
def _wild_name(pattern, aid):
    """The parts of an ID the pattern's wildcards matched (the sample, the movie...), for a row label."""
    pp, ip = pattern.split("/"), aid.split("/")
    if "**" in pp:
        return aid
    return " ".join(x for p, x in zip(pp, ip) if p == "*") or aid.split("/")[-1]


def _agg(vals, how):
    vals = [v for v in vals if v is not None and isinstance(v, (int, float)) and math.isfinite(v)]
    if not vals:
        return None
    return {"sum": sum, "mean": lambda v: sum(v) / len(v), "min": min, "max": max,
            "count": len}.get(how, lambda v: None)(vals)


def _num(a):
    if a is None:
        return None
    if a.kind == "number":
        v = a.value
        return float(v) if isinstance(v, (int, float)) and math.isfinite(float(v)) else None
    return a.value if a.kind == "text" else None


def _key_rows(m, argsets, before, after):
    """The step's key numbers: [{label, unit, agg, before, after, rows: [{name, before, after}]}]. after None: the
    current values only."""
    out = []
    for k in m.key:
        pats = []
        for a in argsets:
            p = sm.expand(k.pattern, sm.call_args(a))
            if p and p not in pats:
                pats.append(p)
        ids = []
        for p in pats:
            ids += [aid for aid, _ in sm.matching(before, p)]
            if after is not None:
                ids += [aid for aid, _ in sm.matching(after, p)]
        ids = list(dict.fromkeys(ids))
        if not ids:
            continue
        pat_of = {aid: next((p for p in pats if sm._rx(p).match(aid)), pats[0]) for aid in ids}
        rows = [{"id": aid, "name": _wild_name(pat_of[aid], aid), "before": _num(before.get(aid)),
                 "after": _num(after.get(aid)) if after is not None else None} for aid in sorted(ids)]
        unit = k.unit or next((x.unit for x in (before.get(i) for i in ids) if x is not None and x.unit), "")
        row = {"label": k.label, "unit": unit, "agg": k.agg, "rows": rows[:60], "more": max(0, len(rows) - 60)}
        if k.agg != "each":
            row["before"] = _agg([r["before"] for r in rows], k.agg)
            row["after"] = _agg([r["after"] for r in rows], k.agg) if after is not None else None
        out.append(row)
    return out


# ------------------------------------------------------------------ parameters -> changes
def _coerce(p, v):
    """A value for a parameter row, or raise BenchError with the reason (shared with suggestions)."""
    typ = p.get("type")
    choices = p.get("choices") or []
    if v is None:
        return None
    if typ in ("number", "integer", "threshold"):
        if isinstance(v, str) and v.strip() in choices:
            return v.strip()
        if isinstance(v, bool):
            raise BenchError(f"{p['name']} takes a number")
        try:
            f = float(v)
        except (TypeError, ValueError):
            raise BenchError(f"{p['name']} takes a number{' or ' + ', '.join(choices) if choices else ''}") from None
        if not math.isfinite(f):
            raise BenchError(f"{p['name']} takes a finite number")
        lo, hi = p.get("min"), p.get("max")
        if lo is not None and f < lo or hi is not None and f > hi:
            unit = f" {p.get('unit')}" if p.get("unit") else ""
            raise BenchError(f"{p['name']} must be between {sm.fmt(lo)} and {sm.fmt(hi)}{unit} (asked {sm.fmt(f)})")
        if typ == "integer":
            if abs(f - round(f)) > 1e-9:
                raise BenchError(f"{p['name']} takes a whole number")
            return int(round(f))
        return f
    if typ == "choice":
        if v not in choices and str(v) not in [str(c) for c in choices]:
            raise BenchError(f"{p['name']} must be one of {', '.join(map(str, choices))}")
        return next(c for c in choices if str(c) == str(v))
    if typ == "boolean":
        if isinstance(v, bool):
            return v
        if str(v).lower() in ("true", "yes", "on", "1"):
            return True
        if str(v).lower() in ("false", "no", "off", "0"):
            return False
        raise BenchError(f"{p['name']} is yes or no")
    if typ == "text":
        if choices and str(v) not in [str(c) for c in choices]:
            raise BenchError(f"{p['name']} must be one of {', '.join(map(str, choices))}")
        return str(v)
    raise BenchError(f"{p['name']} cannot be changed here")


def check_params(step, params):
    """The parameters asked for a step, checked against the registry: (clean {key: value}, [problems]). Unknown keys,
    parameters the bench cannot change and values out of range are problems; the rest is kept."""
    clean, problems = {}, []
    rows = {p["key"]: p for p in step.get("params") or []}
    for k, v in (params or {}).items():
        p = rows.get(k)
        if p is None:
            problems.append({"param": k, "value": v, "reason": f"{step['name']} has no parameter {k!r}"})
            continue
        if not p.get("adjustable"):
            problems.append({"param": k, "value": v, "reason": f"{p['name']} cannot be changed with a dry run"})
            continue
        if p.get("type") == "polygon":
            if not (isinstance(v, (list, dict)) and v):
                problems.append({"param": k, "value": v, "reason": "a gate shape is a list of [x, y] corners"})
                continue
            clean[k] = v
            continue
        try:
            clean[k] = _coerce(p, v)
        except BenchError as e:
            problems.append({"param": k, "value": v, "reason": str(e)})
    return clean, problems


def _differs(p, v):
    cur = p.get("value")
    if p.get("values") is not None:
        return True
    if isinstance(cur, (int, float)) and isinstance(v, (int, float)) and not isinstance(v, bool):
        return abs(float(cur) - float(v)) > 1e-12
    return json.dumps(cur, sort_keys=True, default=str) != json.dumps(v, sort_keys=True, default=str)


def changes_for(run_dir, step_id, params, doc=None):
    """The changes that put these parameter values into the step: a bench_args change for its recorded calls, or, for
    a flow gate, the threshold / polygon changes regate already understands. Values equal to the current ones are left
    out; raises BenchError when nothing changes or a value is refused."""
    doc = doc or steps(run_dir)
    st = step_of(doc, step_id)
    clean, problems = check_params(st, params)
    if problems:
        raise BenchError("; ".join(p["reason"] for p in problems))
    rows = {p["key"]: p for p in st["params"]}
    clean = {k: v for k, v in clean.items() if _differs(rows[k], v)}
    if not clean:
        raise BenchError("nothing changed")
    if st["op"] == "flow_gate":
        return [{"gate": st["population"], "channel": rows[k]["channel"], "threshold": v} for k, v in clean.items()]
    if st["op"] == "flow_gate_2d":
        return [{"gate": st["population"], "polygon": clean["polygon"]}]
    words = ", ".join(f"{rows[k]['name'].lower()} {sm.fmt(rows[k].get('value')) or 'default'} → "
                      f"{sm.fmt(v)}{(' ' + rows[k]['unit']) if rows[k].get('unit') else ''}" for k, v in clean.items())
    return [{"kind": KIND, "key": f"{KIND}:{step_id}", "step": step_id, "op": st["op"],
             "calls": {str(i): dict(clean) for i in st["indices"]}, "tools": {str(i): st["op"] for i in st["indices"]},
             "text": f"{st['name']}: {words}"}]


def _first_index(changes, doc):
    """The first recorded call the changes touch (earlier calls replay as they were), or None when not known."""
    firsts = []
    for c in changes:
        if c.get("kind") == KIND:
            firsts += [int(i) for i in (c.get("calls") or {})]
        elif c.get("gate"):
            st = next((s for s in doc["steps"] if s.get("population") == c["gate"]
                       and s["op"] in ("flow_gate", "flow_gate_2d")), None)
            if st is None:
                return None
            firsts.append(st["indices"][0])
        else:
            return None
    return min(firsts) if firsts else None


# ------------------------------------------------------------------ partial results (replay state before a step)
def _rehome(ws, out_dir):
    out_dir = Path(out_dir).resolve()
    ws.out_dir = out_dir
    ws.store.run_dir = out_dir
    ws.store.dir = out_dir / "artifacts"
    ws.store._index = out_dir / "artifacts.json"
    from . import environment as env_mod
    try:
        with env_mod._LOCK:
            env_mod._RUNS[str(out_dir)] = {}
            env_mod._WS[str(out_dir)] = ws
    except Exception:  # noqa: BLE001 - the environment record is not needed for a dry run
        pass
    return ws


def _copy_ws(ws):
    keep = {}
    for k in ("replay_log", "critic", "ask_handler", "review_handler", "inbox", "event_log", "replay_src", "replay_calls"):
        if hasattr(ws, k):
            keep[k] = getattr(ws, k)
            setattr(ws, k, None)
    try:
        return copy.deepcopy(ws)
    finally:
        for k, v in keep.items():
            setattr(ws, k, v)


def _take_snapshot(key, i, ws, state, elapsed):
    if elapsed < SNAPSHOT_MIN_S:
        return
    try:
        twin = _copy_ws(ws)
    except Exception:  # noqa: BLE001 - some sessions cannot be copied (open files): no partial result here
        return
    folder = scratch_root() / f"snap-{hashlib.sha1(repr(key).encode()).hexdigest()[:12]}"
    shutil.rmtree(folder, ignore_errors=True)
    shutil.copytree(ws.out_dir, folder)
    with _LOCK:
        _SNAPS[key] = SimpleNamespace(index=i, ws=twin, state=state, folder=folder, saved_s=elapsed)
        _SNAPS.move_to_end(key)
        while len(_SNAPS) > SNAPSHOT_MAX:
            _, old = _SNAPS.popitem(last=False)
            shutil.rmtree(old.folder, ignore_errors=True)


def _best_snapshot(run_key, first):
    with _LOCK:
        best = None
        for (rk, i), s in _SNAPS.items():
            if rk == run_key and i <= first and (best is None or i > best[0]):
                best = (i, s)
        if best:
            _SNAPS.move_to_end((run_key, best[0]))
        return best[1] if best else None


def _resumer(snap):
    def resume(_fresh, out_dir):
        out_dir = Path(out_dir)
        shutil.rmtree(out_dir, ignore_errors=True)
        shutil.copytree(snap.folder, out_dir)
        ws = _rehome(_copy_ws(snap.ws), out_dir)
        return snap.index, ws, {**snap.state, "pending": dict(snap.state["pending"]),
                                "applied": set(snap.state["applied"]), "errors": list(snap.state["errors"])}
    return resume


# ------------------------------------------------------------------ the dry run
def _report_rows(run_dir, before, after, limit=10):
    from .web import raw_report
    raw = ""
    try:
        raw = raw_report(run_dir) or ""
    except Exception:  # noqa: BLE001
        pass
    cited = list(dict.fromkeys(re.findall(r"\[\[([^\]]+)\]\]", raw)))
    rows = []
    for k in cited:
        a, b = before.get(k), after.get(k)
        if a is None and b is None:
            continue
        va, vb = _num(a), _num(b)
        if a is not None and a.kind not in ("number", "text"):
            continue
        rows.append({"id": k, "label": (a or b).label or k, "unit": (a or b).unit, "before": va, "after": vb,
                     "changed": va != vb})
    tests = []
    for k in sorted(set(before) | set(after)):
        mt = re.match(r"^stats/([^/]+)/p$", k)
        if mt:
            va, vb = _num(before.get(k)), _num(after.get(k))
            test = after.get(f"stats/{mt.group(1)}/test") or before.get(f"stats/{mt.group(1)}/test")
            tests.append({"id": k, "name": mt.group(1).replace("_", " "), "test": test.value if test else "",
                          "before": va, "after": vb, "changed": va != vb})
    changed = sum(1 for k in set(before) | set(after)
                  if (before.get(k) is not None and after.get(k) is not None and before[k].kind == "number"
                      and _num(before[k]) != _num(after[k])))
    rows.sort(key=lambda r: not r["changed"])
    return rows[:limit], tests, changed


def _findings_diff(run_dir, ws):
    old = {f["key"]: f for f in (_read(Path(run_dir) / "findings.json", []) or [])}
    new = {f["key"]: f for f in ws.findings.to_list()}
    pick = lambda f: {"key": f["key"], "code": f.get("code"), "severity": f.get("severity"), "message": f.get("message")}  # noqa: E731
    return {"new": [pick(f) for k, f in new.items() if k not in old and f.get("severity") != "info"],
            "gone": [pick(f) for k, f in old.items() if k not in new and f.get("severity") != "info"]}


def _job_progress(job, i, n, op):
    if job is not None:
        job["progress"] = {"done": i, "total": n, "step": sm.plain_name(sm.meta_for(op), {}) if op else ""}


def preview(run_dir, step_id, params=None, changes=None, job=None):
    """A dry run of the analysis with this step's parameters changed (or with given regate changes, e.g. a dragged
    flow gate): nothing is saved to the run. Returns the step's figures and key numbers before and after, the report's
    cited numbers and every test before and after, the findings that appear or go, and how long it took."""
    run_dir = Path(run_dir)
    doc = steps(run_dir)
    st = step_of(doc, step_id)
    if changes is None:
        changes = changes_for(run_dir, step_id, params or {}, doc)
    if not changes:
        raise BenchError("nothing changed")
    stamp = _stamp(run_dir)
    run_key = (str(run_dir.resolve()), stamp)
    ckey = (run_key, json.dumps(changes, sort_keys=True, default=str))
    with _LOCK:
        if ckey in _PREVIEWS:
            _PREVIEWS.move_to_end(ckey)
            out = copy.deepcopy(_PREVIEWS[ckey][0])
            out["cached"] = True
            return out
    first = _first_index(changes, doc)
    only_args = all(c.get("kind") == KIND for c in changes)
    t0 = time.time()
    with _run_lock(run_dir):
        h = hashlib.sha1(repr(ckey).encode()).hexdigest()[:16]
        tmp = scratch_root() / clean_id_part(run_dir.name) / h
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.parent.mkdir(parents=True, exist_ok=True)
        snap = _best_snapshot(run_key, first) if (first is not None and only_args) else None
        n = doc["n_calls"]

        def on_call(i, ws, state):
            _job_progress(job, i, n, ws.replay_calls[i][0] if i < len(ws.replay_calls) else "")
            if first is not None and only_args and i == first and (run_key, i) not in _SNAPS:
                _take_snapshot((run_key, i), i, ws, state(), time.time() - t0)
        ws, errors = revise.preview(run_dir, tmp, changes, on_call=on_call,
                                    resume=_resumer(snap) if snap is not None else None)
        _job_progress(job, n, n, "")
    before = (ArtifactStore.load(run_dir).items if (run_dir / "artifacts.json").exists() else {})
    after = ws.store.items
    m = sm.meta_for(st["op"]) if st["op"] != "output" else None
    argsets = [st["args"]]
    figs = []
    if m is not None:
        rel = tmp.relative_to(scratch_root())
        b = {f["id"]: f for f in _figures_for(m, argsets, before, run_dir)}
        a = {f["id"]: f for f in _figures_for(m, argsets, after, tmp)}
        for fid in list(dict.fromkeys(list(b) + list(a))):
            figs.append({"id": fid, "label": (b.get(fid) or a.get(fid))["label"],
                         "before": b[fid]["path"] if fid in b else None,
                         "after": f"{rel}/{a[fid]['path']}" if fid in a else None})
    cited, tests, n_changed = _report_rows(run_dir, before, after)
    out = {"step": step_id, "op": st["op"], "name": st["name"], "changes": changes, "figures": figs,
           "key_numbers": _key_rows(m, argsets, before, after) if m is not None else [],
           "cited": cited, "tests": tests, "changed": n_changed, "findings": _findings_diff(run_dir, ws),
           "errors": errors, "elapsed_s": round(time.time() - t0, 2), "resumed_at": snap.index if snap else None,
           "resumed_step": next((s["name"] for s in doc["steps"] if snap and snap.index in s["indices"]), None),
           "cached": False}
    if st["op"] in ("flow_gate", "flow_gate_2d", "flow_combine", "flow_metric"):
        out["populations"] = _flow_pops(before, after)
    with _LOCK:
        _PREVIEWS[ckey] = (copy.deepcopy(out), tmp)
        _PREVIEWS.move_to_end(ckey)
        while len(_PREVIEWS) > PREVIEW_CACHE_MAX:
            _, (_old, folder) = _PREVIEWS.popitem(last=False)
            shutil.rmtree(folder, ignore_errors=True)
    return out


def _flow_pops(before, after):
    pops = {}
    for k in set(before) | set(after):
        mt = re.match(r"^flow/([^/]+)/([^/]+)/pct_of_parent$", k)
        if mt and mt.group(1) != "metric":
            pops.setdefault(mt.group(2), {})[mt.group(1)] = {"before": _num(before.get(k)), "after": _num(after.get(k))}
    return pops


# ------------------------------------------------------------------ dry runs in the background, with progress
_JOBS: "OrderedDict[str, dict]" = OrderedDict()


def start_preview(run_dir, step_id, params=None, changes=None, wait_s=2.0):
    """preview() in a thread: the result when it is ready within wait_s (or cached), else {"pending": id, "progress"}
    to poll with poll_preview."""
    pid = hashlib.sha1(f"{run_dir}|{step_id}|{json.dumps(params, sort_keys=True, default=str)}|"
                       f"{json.dumps(changes, sort_keys=True, default=str)}|{time.time()}".encode()).hexdigest()[:12]
    job = {"id": pid, "progress": {"done": 0, "total": 0, "step": ""}, "result": None, "error": None, "done": False}

    def work():
        try:
            job["result"] = preview(run_dir, step_id, params=params, changes=changes, job=job)
        except Exception as e:  # noqa: BLE001 - the scientist reads the reason
            job["error"] = str(e) if isinstance(e, BenchError) else f"{type(e).__name__}: {e}"
        job["done"] = True
    with _LOCK:
        _JOBS[pid] = job
        while len(_JOBS) > 32:
            _JOBS.popitem(last=False)
    th = threading.Thread(target=work, daemon=True)
    th.start()
    th.join(wait_s)
    return poll_preview(pid)


def poll_preview(pid):
    job = _JOBS.get(pid)
    if job is None:
        raise BenchError("this dry run is no longer kept; change the value again")
    if not job["done"]:
        return {"pending": pid, "progress": job["progress"]}
    if job["error"]:
        raise BenchError(job["error"])
    return job["result"]


def forget(run_dir=None):
    """Drop the kept partial results (all, or one run's): tests and a run whose files changed."""
    with _LOCK:
        for k in list(_SNAPS):
            if run_dir is None or k[0][0] == str(Path(run_dir).resolve()):
                shutil.rmtree(_SNAPS.pop(k).folder, ignore_errors=True)
        for k in list(_PREVIEWS):
            if run_dir is None or k[0][0] == str(Path(run_dir).resolve()):
                shutil.rmtree(_PREVIEWS.pop(k)[1], ignore_errors=True)
        for k in list(_STEPS):
            if run_dir is None or k[0] == str(Path(run_dir).resolve()):
                _STEPS.pop(k)
