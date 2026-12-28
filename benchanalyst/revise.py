"""New versions of a finished analysis, keeping the old one.

- regate (flow, no model): the scientist moves thresholds on the finished analysis. The agent's own recorded tool
  calls are run again in order on the same files, with the changed thresholds put into the flow_gate calls (and changed
  polygons, {"gate", "polygon"}, into the flow_gate_2d calls), so every
  population, metric, output file and cited number is recomputed; the report keeps the agent's text (its citations
  now show the new values) under a note that says what changed.
- revise (any assay, with the agent): the scientist says what to change in words; a new agent run gets the previous
  analysis's steps and report and the request, and redoes the analysis with the change.

    gate_summary_for_run(run_dir) -> the gates of a finished flow run, with histograms, for the drag editor
    regate(src_run, out_dir, changes, event_log=None) -> meta
    revise_instructions(src_run, request) -> extra system-prompt text for the agent
"""

import copy
import json
import time
from pathlib import Path

# defined before the imports below: tools imports the assay tool modules, which register here while this module
# may still be importing
SKIP_ON_REPLAY = {"review_gates", "review_labels", "ask_user", "finish", "verify", "propose_plan"}

# Assays other than flow register how a scientist's change edits their recorded tool calls, so a new version can be
# made without the model ("Adjust" on a finished analysis). A hook gets (ws, tool name, args, changes) and returns
# (new args, set of change keys it applied) or None when the call is not its own. Each change is a dict with a
# "kind" (e.g. "plate_wells", "qpcr_exclude"); flow changes (thresholds, polygons) have no kind. Review tools of
# those assays add their own names to SKIP_ON_REPLAY.
CHANGE_HOOKS: list = []
CHANGE_TEXT: dict = {}        # kind -> callable(change) -> one line for the version note
# callables(ws, changes) -> Markdown appended to the report of a new version, after its steps ran (added_steps.py: the
# results of steps added with an add_calls change, cited)
ADDED_SECTIONS: list = []

from . import methods as methods_mod  # noqa: E402
from . import tools as T  # noqa: E402


def _calls(run_dir):
    """The run's successful tool calls, in order: [(name, args)]."""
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
            args = (pending.get(e["name"]) or [None]).pop(0) if pending.get(e["name"]) else None
            if args is not None and "args" in e:      # the arguments it ran with, when the scientist set them
                args = e["args"]                      # (a "decide" card, whodecides.py)
            if not e["is_error"] and args is not None:
                try:
                    out.append((e["name"], json.loads(args or "{}")))
                except json.JSONDecodeError:
                    pass
    return out


def _raw_report(run_dir):
    from .web import raw_report
    return raw_report(run_dir)


def gate_summary_for_run(run_dir, tmp_dir):
    """Rebuild a finished run's flow gates on its files and summarize them (with histograms) for the editor."""
    from .tools_review import gate_summary
    meta = json.loads((Path(run_dir) / "meta.json").read_text())
    rec = json.loads((Path(run_dir) / "recipe.json").read_text())
    ops = (rec.get("flow") or {}).get("ops")
    if not ops:
        raise ValueError("this analysis has no flow gates")
    ws = T.Workspace(meta["data_dir"], tmp_dir)
    T.execute(ws, "flow_load", {})
    from .tools_review import replay_flow
    replay_flow(ws, ops)
    gates = gate_summary(ws, ws.flow)
    for g in gates:
        g.pop("figures", None)
    return gates


SHAPES = ("polygon", "rectangle", "ellipse")


def apply_shape_change(args, c):
    """flow_gate_2d arguments after one shape change {gate, polygon | rectangle | ellipse}: one shape for every sample
    keeps its kind (a rectangle stays a rectangle); {sample: shape} for some samples merges with the others' shapes,
    as polygons (assays.flow.merge_polygon)."""
    from .assays.flow import _is_shape, merge_polygon, normalize_shape, shape_polygon
    kind = next((k for k in SHAPES if c.get(k) is not None), None)
    if kind is None:
        return args
    v = c[kind]
    args = copy.deepcopy(args)
    if args.pop("density", None) is not None and isinstance(v, dict) and not _is_shape(kind, v) and "*" not in v:
        # a density gate redrawn for some samples only: the other samples have no drawn shape to merge with, so the
        # change must give one shape for every sample (or the gate is re-run as a density gate)
        raise ValueError("this gate is a density gate: redraw it with one shape for all samples")
    if kind != "polygon" and (not isinstance(v, dict) or _is_shape(kind, v)):
        for k in SHAPES:
            args.pop(k, None)
        args[kind] = v
        return args
    if kind != "polygon":
        v = {smp: shape_polygon(kind, normalize_shape(kind, x)) for smp, x in v.items()}
    args["polygon"] = merge_polygon(args, v)
    args.pop("rectangle", None)
    args.pop("ellipse", None)
    return args


def _apply_polygon_changes(args, changes):
    """flow_gate_2d arguments with the scientist's shape for this gate (the last change for it wins)."""
    mine = [c for c in changes if c.get("gate") == args.get("name") and any(c.get(k) is not None for k in SHAPES)]
    if not mine:
        return args
    for c in mine:
        args = apply_shape_change(args, c)
    return args


# gates the scientist drew (the gate workbench, gatebench in adjust.js): {"kind": "add_gate", "target": name,
# "tool": "flow_gate" | "flow_gate_2d", "args": {...}, "metric": true}. A finished analysis gets the gate right after
# the call that made its parent, before the first metric, test or table, so what follows can use it; "metric" adds
# its % of parent (flow_metric pct_<name>).
ADD_GATE = "add_gate"
_AFTER_GATES = {"flow_metric", "compare_groups", "flow_cluster", "finish", "verify"}
_SETUP = {"flow_load", "flow_declare_panel", "flow_compensate", "flow_set_transform"}


def gate_anchor(calls, parent):
    """The index of the recorded call a new gate inside `parent` goes before (len(calls): after them all)."""
    made = -1
    for i, (name, args) in enumerate(calls):
        if parent == "root" and name in _SETUP:
            made = i
        elif name in ("flow_gate", "flow_gate_2d", "flow_combine") and (args or {}).get("name") == parent:
            made = i
    for j in range(made + 1, len(calls)):
        if calls[j][0] in _AFTER_GATES or calls[j][0].startswith("write_"):
            return j
    return len(calls)


def added_gate_calls(c):
    """The calls an add_gate change runs: the gate, then its % of parent."""
    a = dict(c.get("args") or {})
    out = [(c.get("tool") or "flow_gate_2d", a)]
    if c.get("metric", True) and a.get("name") and a.get("parent"):
        out.append(("flow_metric", {"name": f"pct_{a['name']}", "numerator": a["name"], "denominator": a["parent"]}))
    return out


def _apply_changes(ws, args, changes):
    """flow_gate arguments with the scientist's thresholds for this gate's rules."""
    mine = [c for c in changes if c.get("gate") == args.get("name") and c.get("polygon") is None
            and "threshold" in c]
    if not mine:
        return args
    args = copy.deepcopy(args)
    for r in args.get("rules", []):
        for c in mine:
            try:
                same = c.get("channel") is None or ws.flow.channel_index(r["channel"]) == ws.flow.channel_index(c["channel"])
            except Exception:  # noqa: BLE001
                same = False
            if same and c.get("op") not in (None, r.get("op")):
                same = False                 # a range gate: the change names which of the two cuts it moves
            if same:
                th = c["threshold"]
                if isinstance(th, dict) and args.get("samples"):
                    th = {s: v for s, v in th.items() if s in args["samples"]}
                r["threshold"] = th
    return args


def _change_key(c):
    """The key a hook reports for a change it applied: the change's own "key", else kind:target."""
    return c.get("key") or f"{c['kind']}:{c.get('target') or c.get('plate') or c.get('blot') or ''}"


def change_line(c):
    if c.get("kind") == "labels":
        return "sample labels changed in Labeling"
    if c.get("kind") == "add_calls":
        return "added: " + "; ".join(x.get("title") or x["tool"] for x in c.get("calls") or [])
    if c.get("kind") == ADD_GATE:
        a = c.get("args") or {}
        return f"gate {a.get('name')} drawn by the scientist inside {a.get('parent')}"
    if c.get("kind") in CHANGE_TEXT:
        return CHANGE_TEXT[c["kind"]](c)
    if c.get("kind"):
        return f"{c['kind']}: " + ", ".join(f"{k}={v}" for k, v in c.items() if k != "kind")
    from .tools_review import change_text
    return change_text(c)


def rename_citations(text, renames):
    """The report's [[...]] citations with renamed ID parts (a cell type the scientist renamed): {old: new}."""
    if not renames:
        return text
    import re
    return re.sub(r"\[\[([^\]]+)\]\]",
                  lambda m: "[[" + "/".join(renames.get(x, x) for x in m.group(1).split("/")) + "]]", text)


def _replay(src_run, out_dir, changes, skip=(), on_call=None, resume=None):
    """Run a finished analysis's recorded tool calls again (no model) with the earlier review decisions and the
    given changes. skip: tools left out as well (a dry run leaves out the ones that only describe). Returns (ws,
    errors, applied keys).

    The bench's dry runs (bench.py) resume from a saved state instead of starting over: on_call(i, ws, state) is
    called before the i-th recorded call (state() gives the loop's own state), and resume(ws, out_dir) -> (i, ws,
    state) replaces the fresh workspace with one saved before call i (its files already copied into out_dir)."""
    src = Path(src_run)
    meta0 = json.loads((src / "meta.json").read_text())
    t0 = time.time()
    ws = T.Workspace(meta0["data_dir"], out_dir)
    ws.settings = dict(meta0.get("settings") or {})
    ws.sheet_text = (src / "sheet.md").read_text() if (src / "sheet.md").exists() else ""
    (Path(out_dir) / "sheet.md").write_text(ws.sheet_text)
    errors, applied = [], set()
    # the calls as run (with the changes in their arguments) are written to the new version's trajectory.jsonl, so a
    # version made without the model can itself be changed again the same way
    tlog, step = Path(out_dir) / "trajectory.jsonl", [0]
    # who decided each recorded call (whodecides.py) goes with it into the new version: the source's, or the
    # scientist's for a call this version's changes touch; "src" is the recorded call it replays
    from . import whodecides as wd
    src_actors = wd.actors(src) if wd.has_actors(src) else None
    cur = {"src": None, "actor": None}

    def run(name, args):
        ws.current_actor = cur["actor"]          # who decided this call, for tools that ask (custom_step.author_of)
        try:
            text, err = T.execute(ws, name, args)
        finally:
            ws.current_actor = None
        step[0] += 1
        who = {"src": cur["src"]} if cur["src"] is not None else {}
        if cur["actor"]:
            who["actor"] = cur["actor"]
        if record_actors and cur["src"] is not None and not err:     # recipe.json's actors (tools.save_state)
            ws.actors.append({"tool": name, "actor": cur["actor"] or "ai", "args": args})
        with open(tlog, "a") as f:
            f.write(json.dumps({"event": "assistant", "turn": step[0], "content": "", "replay": True, "tool_calls": [
                {"id": f"r{step[0]}", "type": "function",
                 "function": {"name": name, "arguments": json.dumps(args, default=str)}}]}) + "\n")
            f.write(json.dumps({"event": "tool", "turn": step[0], "name": name, "is_error": err, "result": text[:4000],
                                "replay": True, **who}) + "\n")
        return text, err
    ws.replay_log = run
    # the scientist's earlier review decisions are applied again (review tools are not re-run): their changes come
    # first, so the new ones win where both touch the same thing; flow renames are applied where the review was
    reviews = json.loads((src / "reviews.json").read_text()) if (src / "reviews.json").exists() else []
    def _applied(r):
        a = r.get("applied")
        if isinstance(a, list):                    # a review tool that stores its change list directly
            return [c for c in a if isinstance(c, dict) and c.get("kind")]
        return (a or {}).get("changes") or []
    prior = [c for r in reviews for c in _applied(r)]
    flow_renames = [(r.get("applied") or {}).get("renames") or {} for r in reviews if r["request"].get("kind") == "gates"]
    pending = {}                                   # renames not yet reached in the replay: new name -> old name
    for rn in flow_renames:
        pending.update({b: a for a, b in rn.items()})
    every = prior + list(changes)
    new_keys = {_change_key(c) for c in changes if c.get("kind") and c.get("kind") not in ("labels", "add_calls")}
    new_gates = {c.get("gate") for c in changes if not c.get("kind") and c.get("gate")}
    record_actors = src_actors is not None or bool(new_keys or new_gates)
    # the checkpoints (tools_checkpoints.py): the confirmed labels and plan are applied again, and a Labeling edit
    # ({"kind": "labels", "samples": {...}, "statistics": {...}}) replaces the labels and the test
    from .tools_checkpoints import apply_plan, conditions_from_labels
    plan = json.loads((src / "plan.json").read_text()) if (src / "plan.json").exists() else None
    lab_change = next((c for c in reversed(list(changes)) if c.get("kind") == "labels"), None)
    src_labels = json.loads((src / "labels.json").read_text()).get("samples") if (src / "labels.json").exists() else None
    labels = (lab_change or {}).get("samples") or src_labels
    if lab_change is not None:
        plan = dict(plan or {})
        if (lab_change.get("statistics") or {}).get("design") is not None or "statistics" in lab_change:
            plan["statistics"] = lab_change.get("statistics") or {}
        (Path(out_dir) / "labels.json").write_text(json.dumps({"samples": labels, "confirmed": True,
                                                              "t": round(time.time(), 1)}, indent=1))
    elif src_labels is not None:
        (Path(out_dir) / "labels.json").write_text((src / "labels.json").read_text())
    if plan is not None:
        (Path(out_dir) / "plan.json").write_text(json.dumps(plan, indent=1, default=str))
    labels_done = False
    compared = False
    n_gate_reviews = 0
    # hooks see where they are: the source run, its successful calls and the position of the call being replayed
    calls = _calls(src)
    ws.replay_src, ws.replay_calls = src, calls
    adds = [c for c in changes if c.get("kind") == ADD_GATE]
    add_at = {}
    for c in adds:
        add_at.setdefault(gate_anchor(calls, (c.get("args") or {}).get("parent") or "root"), []).append(c)

    def run_added(at):
        for c in add_at.get(at, []):
            ok = True
            for tool, a in added_gate_calls(c):
                cur["actor"] = "scientist"
                text, err = run(tool, a)
                cur["actor"] = None
                if err:
                    errors.append(f"{tool} ({(c.get('args') or {}).get('name')}): {text[:200]}")
                    ok = False
                    break
            if ok:
                applied.add(_change_key(c))
    start = 0
    if resume is not None:
        start, ws, st = resume(ws, out_dir)
        ws.replay_log = run
        ws.replay_src, ws.replay_calls = src, calls
        labels_done, compared, n_gate_reviews = st["labels_done"], st["compared"], st["n_gate_reviews"]
        pending, applied, errors, step[0] = dict(st["pending"]), set(st["applied"]), list(st["errors"]), st["step"]
    for i, (name, args) in enumerate(calls):
        if i < start:
            continue
        if on_call is not None:
            on_call(i, ws, lambda: {"labels_done": labels_done, "compared": compared, "n_gate_reviews": n_gate_reviews,
                                    "pending": dict(pending), "applied": set(applied), "errors": list(errors),
                                    "step": step[0]})
        ws.replay_index = i
        run_added(i)
        if name == "propose_labels" or (name == "record_conditions" and lab_change is not None):
            if not labels_done and labels:
                run("record_conditions", {"conditions": conditions_from_labels(labels)})
                labels_done = True
            if lab_change is not None and name == "record_conditions":
                applied.add(_change_key(lab_change))
            continue
        if plan is not None:
            try:
                args, _ = apply_plan(plan, name, args)
            except T.ToolError:
                continue
        if name == "compare_groups":
            compared = True
            if lab_change is not None and not (plan or {}).get("statistics", {}).get("design"):
                continue                                 # the new labels leave nothing to compare
        if name == "review_gates":
            rn = flow_renames[n_gate_reviews] if n_gate_reviews < len(flow_renames) else {}
            n_gate_reviews += 1
            if rn and ws.flow is not None:
                from .tools_review import replay_flow, rewrite_ops
                replay_flow(ws, rewrite_ops(ws.flow.ops, [], rn, resolve=ws.flow.channel_index))
                for b in rn.values():
                    pending.pop(b, None)
            continue
        if name in SKIP_ON_REPLAY or name in skip:
            continue
        touched = False
        if name == "flow_gate" and ws.flow is not None:
            # before a rename is reached, the scientist's current names map back to the names the calls use
            here = [({**c, "gate": pending.get(c["gate"], c["gate"])} if c.get("gate") else c) for c in every]
            new = _apply_changes(ws, args, here)
            if new is not args:
                applied.add(next((c["gate"] for c in changes if pending.get(c.get("gate"), c.get("gate")) == args.get("name")), args.get("name")))
            if new is not args:
                applied.add(args.get("name"))
                touched = any(pending.get(g, g) == args.get("name") for g in new_gates)
            args = new
        elif name == "flow_gate_2d" and ws.flow is not None:
            here = [({**c, "gate": pending.get(c["gate"], c["gate"])} if c.get("gate") else c) for c in every]
            new = _apply_polygon_changes(args, here)
            if new is not args:
                applied.add(args.get("name"))
                touched = any(pending.get(g, g) == args.get("name") for g in new_gates)
            args = new
        else:
            for hook in CHANGE_HOOKS:
                got = hook(ws, name, args, [c for c in every if c.get("kind")])
                if got is not None:
                    args, keys = got
                    applied |= set(keys)
                    touched = bool(set(keys) & new_keys)
                    break
            if args is None:            # a hook left this call out (it acts on what the change removed)
                continue
        cur["src"] = i
        cur["actor"] = "scientist" if touched else (src_actors[i]["actor"] if src_actors and i < len(src_actors)
                                                    else None)
        text, err = run(name, args)
        cur["src"] = cur["actor"] = None
        if err and name == "acknowledge" and "no finding" in text:
            continue        # the change removed the finding the agent acknowledged (an excluded outlier, say)
        if err:
            errors.append(f"{name}: {text[:200]}")
    run_added(len(calls))
    if lab_change is not None:
        if not labels_done and labels:
            run("record_conditions", {"conditions": conditions_from_labels(labels)})
        applied.add(_change_key(lab_change))
        design = ((plan or {}).get("statistics") or {}).get("design")
        if design and not compared:                      # a test the first analysis could not run: run it now
            for vid in lab_change.get("value_ids") or []:
                text, err = run("compare_groups", {"name": vid.split("/")[-2] if vid.count("/") >= 2 else "result",
                                                             "value_id": vid, "group_field": "group", "design": design,
                                                             **({"subject_field": "subject"} if design == "paired" else {})})
                if err:
                    errors.append(f"compare_groups: {text[:200]}")
    for c in changes:                                    # Analysis steps added after the recorded ones (§4.5)
        if c.get("kind") == "add_calls":
            for call in c.get("calls") or []:
                cur["actor"] = "scientist"              # asked for by the scientist (the bench's added steps)
                text, err = run(call["tool"], call.get("args") or {})
                cur["actor"] = None
                if err:
                    errors.append(f"{call['tool']}: {text[:200]}")
            applied.add(_change_key(c))
    return ws, errors, applied


def regate(src_run, out_dir, changes, event_log=None, allow_env_change=False):
    """A new version of src_run without the model. The environment is checked first (environment.guard): a backend the
    analysis used that is missing here is refused, and a result-affecting difference needs allow_env_change (the
    scientist's confirmation) unless it was confirmed before; both raise environment.EnvironmentChanged."""
    from . import environment as env_mod
    src = Path(src_run)
    env_check = env_mod.guard(src, allow=allow_env_change)
    t0 = time.time()
    ws, errors, applied = _replay(src_run, out_dir, changes)
    missing = {c["gate"] for c in changes if not c.get("kind")} - applied
    missing |= {_change_key(c) for c in changes if c.get("kind")} - applied
    if missing:
        errors.append(f"no recorded gate named {sorted(missing)} to change")
    ws.replay_log("verify", {})
    raw = rename_citations(_raw_report(src) or "The original analysis has no report.",
                           getattr(ws, "replay_id_renames", None))
    for add in ADDED_SECTIONS:
        try:
            raw += add(ws, changes) or ""
        except Exception as e:  # noqa: BLE001 - the version stands without the added section
            errors.append(f"added section: {type(e).__name__}: {e}")
    note = ("> **New version (changed by the scientist, no model):** "
            + "; ".join(change_line(c) for c in changes)
            + f". The agent's analysis of `{src.name}` was run again with these cuts; every cited number below is "
            "recomputed, the wording is the original's.\n>\n> " + env_mod.note_line(env_check) + "\n\n")
    res, err = None, True
    for _ in range(3):                 # finish refuses twice at most; the third time it lists what does not check
        res, err = ws.replay_log("finish", {"report": raw})
        if not err:
            break
    rep = Path(out_dir) / "report.md"
    rep.write_text(note + (rep.read_text() if rep.exists() else raw))
    meta = {"reason": "finished" if not err else f"finish failed: {res[:200]}", "finished": not err, "mode": "regate",
            "parent": src.name, "changes": changes, "model": None, "wall_s": round(time.time() - t0, 1),
            "outputs": ws.outputs, "data_dir": str(ws.data_dir), "errors": errors, "settings": ws.settings,
            "report": ws.finished_report}
    meta["environment"] = env_mod.write_run_record(ws, replay=env_mod.replay_block(src.name, env_check["recorded"],
                                                                                  env_check))
    (Path(out_dir) / "meta.json").write_text(json.dumps(meta, indent=1, default=str))
    if ws.finished_report is not None:
        methods_mod.write_methods(out_dir)
    if event_log:
        event_log("workflow_applied", name=f"new version of {src.name}", mode="regate (gates changed)",
                  errors=errors or None)
    return meta


# tools that only describe (summaries and figures for the model): they change no population, metric or test, so a dry
# run leaves them out
PREVIEW_SKIP = {"flow_channel_summary", "flow_scatter_summary", "flow_tree", "list_artifacts", "list_files", "read_file"}


def preview(src_run, tmp_dir, changes, on_call=None, resume=None):
    """A dry run of regate (the threshold-adjusting layout's live effect): the same replay with the same changes into
    tmp_dir, without the describing tools, verify, finish, report or a version. Returns (ws, errors); ws.store
    holds every number the new version would have. on_call / resume: see _replay (the bench's partial results)."""
    ws, errors, applied = _replay(src_run, tmp_dir, changes, skip=PREVIEW_SKIP, on_call=on_call, resume=resume)
    missing = {c["gate"] for c in changes if not c.get("kind")} - applied
    missing |= {_change_key(c) for c in changes if c.get("kind")} - applied
    if missing:
        errors.append(f"no recorded gate named {sorted(missing)} to change")
    return ws, errors


def revise_instructions(src_run, request):
    src = Path(src_run)
    steps = methods_mod.steps(src)
    raw = _raw_report(src) or ""
    return ("\n\nThis analysis is a NEW VERSION of an earlier one (" + src.name + "). The scientist read it and asks:\n"
            f"\"{request.strip()}\"\n\nDo the analysis again on the same files with that change. Keep everything the "
            "request does not touch the same as before (same steps, thresholds and settings unless they must change), "
            "and say in the report what changed and why. The earlier analysis did:\n"
            + "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1))
            + "\n\nIts report began:\n" + raw[:3000] + "\n")


# ------------------------------------------------------------------ "Adjust" on a finished analysis, any assay
REVIEW_TOOLS = (("review_gates", lambda ws: ws.flow is not None and bool(ws.flow.gates)),
                ("review_plate", lambda ws: "platereader" in ws.assays),
                ("review_qpcr", lambda ws: "qpcr" in ws.assays),
                ("review_cells", lambda ws: "ihc" in ws.assays),
                ("review_blot", lambda ws: "westernblot" in ws.assays),
                # multiplex immunoassays (tools_multiplex.py)
                ("review_multiplex", lambda ws: bool(getattr(ws.assays.get("multiplex"), "results", None))))


def review_data_for_run(run_dir, tmp_dir):
    """The review cards of a finished analysis, as the agent's review tools would send them: its recorded steps are
    run again into tmp_dir (no model, earlier review decisions kept) and each assay's review tool is called with a
    stand-in reviewer that keeps the request. File paths in the requests are relative to tmp_dir."""
    from . import tools_review  # noqa: F401 - registers the review tools
    ws, errors, _ = _replay(run_dir, tmp_dir, [])
    got = []
    ws.review_handler = lambda request: (got.append(request), None)[1]
    for name, present in REVIEW_TOOLS:
        try:
            if not present(ws):
                continue
        except Exception:  # noqa: BLE001
            continue
        text, err = T.execute(ws, name, {})
        if err and not got:
            errors.append(f"{name}: {text[:200]}")
    for r in got:
        r.pop("t", None)
    return {"reviews": got, "errors": errors}


def changes_from_review(kind, response):
    """A review answer given on a finished analysis, as change dicts for regate."""
    if kind == "gates":
        return list(response.get("changes") or [])
    if kind == "plate":
        from .tools_platereader import review_to_changes
        return review_to_changes(response)
    if kind == "qpcr":
        from .tools_qpcr import review_changes
        return review_changes(response)
    if kind == "cells":
        from .tools_ihc_review import response_to_changes
        return response_to_changes(response)
    if kind == "blot":
        from .assays import westernblot as wbm
        return wbm.changes_from_response(response)
    if kind == "scrna":
        from .scrnaboard import changes_from_response
        return changes_from_response(response)
    if kind == "omics":                              # bulk RNA-seq / proteomics design review
        from .tools_omics_review import review_changes
        return review_changes(response)
    if kind == "gel":                                    # DNA gels (tools_gel.py): corrected calls, excluded lanes
        from .assays import gel as gel_mod
        return gel_mod.changes_from_response(response)
    if kind == "survival":                                         # survival / tumour growth
        from .tools_survival import review_changes
        return review_changes(response)
    if kind == "multiplex":                         # multiplex immunoassays (tools_multiplex.py)
        from .tools_multiplex import review_changes as mx_changes
        return mx_changes(response)
    if kind == "calcium":                                           # calcium imaging
        from .tools_calcium import response_to_changes as calcium_changes
        return calcium_changes(response)
    raise ValueError(f"no adjustments for review kind {kind!r}")


# Assay tool modules that register with this module (survival, calcium, gels, ...) skip it when they are imported while
# this module is mid-import (revise -> tools -> tools_survival); register them now that it is complete. Idempotent.
def _late_registrations():
    import sys
    for name, m in list(sys.modules.items()):
        if name.startswith("benchanalyst.tools_") and hasattr(m, "_register_with_revise"):
            m._register_with_revise()


_late_registrations()
