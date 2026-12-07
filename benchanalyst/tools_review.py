"""Review checkpoints: the agent stops and shows the scientist what it did, and the scientist approves,
changes or rejects it. The harness, not the model, applies the changes, so what the scientist decided
is exactly what the analysis uses.

- review_gates (flow): every gate with its rules, the threshold per sample, % of parent, the density at
  the cut, and a figure per rule (each sample's density with its cut). The scientist can approve,
  move thresholds (one value or one per sample), rename populations, or reject the gating with a
  comment. Changes are applied by rewriting the recorded operations and replaying them into a fresh
  session, so populations gated inside a changed one are recomputed too.
- review_labels (scRNA-seq): every cluster with its label, size, top markers and confidence. The
  scientist can rename labels (giving two clusters the same name merges them) and the annotation is
  redone with that mapping.

These tools exist only when someone is there to answer (tools.INTERACTIVE_TOOLS); batch runs and the
evaluation never see them. Every request and decision is kept in ws.reviews (saved to reviews.json)
and sent to the experiment log.
"""

import copy
import json
import time

import numpy as np

from .artifacts import clean_id_part
from .assays.flow import ROOT, FlowSession, merge_polygon
from .tools import INTERACTIVE_TOOLS, ToolError, tool

DECISIONS = ("approve", "adjust", "reject")
NO_REVIEWER = ("Nobody answered the review. Continue with your choices and say in the report that they were "
               "not reviewed.")


def note_applied(ws, changes, renames=None):
    """Keep what a review changed (in the change shapes revise.regate understands) with that review, so a later
    new version made without the model applies the scientist's earlier decisions again."""
    if ws.reviews:
        ws.reviews[-1]["applied"] = {"changes": changes or [], "renames": renames or {}}
        (ws.out_dir / "reviews.json").write_text(json.dumps(ws.reviews, indent=1, default=str))


def _ask(ws, request):
    """Send one review request to the person and record it. Returns their response dict (or None)."""
    request = {"id": f"r{len(ws.reviews) + 1}", "t": round(time.time(), 1), **request}
    response = ws.review_handler(request) if ws.review_handler else None
    if response is not None:
        if not isinstance(response, dict) or response.get("decision") not in DECISIONS:
            raise ToolError(f"review answer must be a dict with decision in {DECISIONS}")
    ws.reviews.append({"request": request, "response": response})
    (ws.out_dir / "reviews.json").write_text(json.dumps(ws.reviews, indent=1, default=str))
    if ws.event_log:
        ws.event_log("review", kind_=request["kind"], title=request.get("title"),
                     decision=(response or {}).get("decision", "no answer"),
                     comment=(response or {}).get("comment"),
                     changes=(response or {}).get("changes"), renames=(response or {}).get("renames"),
                     labels=(response or {}).get("labels"))
    return request, response


# ------------------------------------------------------------------- flow gates
def _gate_figure(ws, fs: FlowSession, gate, rule):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    g = fs.gates[gate]
    idx = fs.channel_index(rule["channel"])
    fig, ax = plt.subplots(figsize=(5.2, 2.6))
    for s in fs.samples:
        if gate not in fs.pops[s] or g["parent"] not in fs.pops[s]:
            continue
        v = fs._values(s, idx, g["parent"])
        if len(v) < 2:
            continue
        lo, hi = np.percentile(v, [0.5, 99.5])
        if hi <= lo:
            continue
        h, edges = np.histogram(v, bins=120, range=(lo, hi), density=True)
        line, = ax.plot((edges[:-1] + edges[1:]) / 2, h, lw=1, label=s)
        th = g["thresholds"].get(s, {}).get(rule["channel"])
        if th is not None:
            ax.axvline(th, color=line.get_color(), ls="--", lw=1)
    ax.set_title(f"{gate}: {rule['channel']} {rule['op']} cut, inside {'all events' if g['parent'] == ROOT else g['parent']}", fontsize=9)
    ax.set_yticks([])
    ax.tick_params(labelsize=7)
    if len(fs.samples) <= 8:
        ax.legend(fontsize=6, frameon=False)
    fid = f"review/gates/{clean_id_part(gate)}/{clean_id_part(rule['channel'])}"
    ws.store.figure(fid, fig, f"{gate} cut on {rule['channel']} per sample", {"tool": "review_gates"})
    plt.close(fig)
    return ws.store.get(fid).path


def _rule_hist(fs, gate, g, rule, bins=120):
    """Per sample: the gated channel's histogram inside the parent (on the gating scale), so the app can draw the
    density, let the scientist drag the cut, and recompute % of parent as it moves."""
    idx = fs.channel_index(rule["channel"])
    vals = {s: fs._values(s, idx, g["parent"]) for s in fs.samples
            if gate in fs.pops[s] and g["parent"] in fs.pops[s]}
    allv = np.concatenate([v for v in vals.values() if len(v)]) if vals else np.array([])
    if len(allv) < 2:
        return None
    lo, hi = (float(x) for x in np.percentile(allv, [0.2, 99.8]))
    if hi <= lo:
        return None
    edges = np.linspace(lo, hi, bins + 1)
    out = {"lo": round(lo, 4), "hi": round(hi, 4), "bins": bins, "samples": {}}
    for s, v in vals.items():
        c, _ = np.histogram(v, bins=edges)
        out["samples"][s] = {"counts": c.tolist(), "below": int((v < lo).sum()), "above": int((v > hi).sum()),
                             "n": int(len(v))}
    return out


SCATTER_MAX = 3000          # parent events per sample in a 2-D gate's review payload
SCATTER_TOTAL = 24000       # ... and about this many over all samples (but never fewer than 1000 per sample)


def _sig3(a):
    return [float(f"{v:.3g}") for v in np.asarray(a, float)]


def _gate_figure_2d(ws, fs: FlowSession, gate):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    g = fs.gates[gate]
    ix, iy = fs.channel_index(g["x"]), fs.channel_index(g["y"])
    samples = [s for s in fs.samples if gate in fs.pops[s] and g["parent"] in fs.pops[s]][:8]
    k = max(len(samples), 1)
    fig, axes = plt.subplots(1, k, figsize=(2.6 * k, 2.6), squeeze=False)
    for ax, s in zip(axes[0], samples):
        vx, vy = fs._values(s, ix, g["parent"]), fs._values(s, iy, g["parent"])
        if len(vx) > 1:
            ax.hexbin(vx, vy, gridsize=50, bins="log", mincnt=1, cmap="Greys")
        poly = np.asarray(g["polygons"].get(s) or [], float)
        if len(poly):
            ax.plot(np.r_[poly[:, 0], poly[:1, 0]], np.r_[poly[:, 1], poly[:1, 1]], color="#D55E00", lw=1.2)
        ax.set_title(s, fontsize=8)
        ax.set_xlabel(g["x"], fontsize=7)
        ax.set_ylabel(g["y"], fontsize=7)
        ax.tick_params(labelsize=6)
    fig.suptitle(f"{gate}: {g['shape']} on {g['x']} vs {g['y']}, inside "
                 f"{'all events' if g['parent'] == ROOT else g['parent']}", fontsize=9)
    fig.tight_layout()
    fid = f"review/gates/{clean_id_part(gate)}/2d"
    ws.store.figure(fid, fig, f"{gate} 2-D gate per sample", {"tool": "review_gates"})
    plt.close(fig)
    return ws.store.get(fid).path


def _scatter_payload(fs, gate, g, seed=0):
    """Per sample: a random subsample of the parent's events (x, y on the gating scale, 3 significant digits) and
    the current polygon, plus shared x/y ranges, so the app can draw a scatter plot, let the scientist drag the
    polygon's vertices, and estimate % of parent from the subsample as it moves."""
    ix, iy = fs.channel_index(g["x"]), fs.channel_index(g["y"])
    samples = [s for s in fs.samples if gate in fs.pops[s] and g["parent"] in fs.pops[s]]
    if not samples:
        return None
    k_max = int(min(SCATTER_MAX, max(1000, SCATTER_TOTAL // len(samples))))
    rng = np.random.default_rng(seed)
    vals = {s: (fs._values(s, ix, g["parent"]), fs._values(s, iy, g["parent"])) for s in samples}
    allx = np.concatenate([v[0] for v in vals.values()])
    ally = np.concatenate([v[1] for v in vals.values()])
    if len(allx) == 0:
        return None
    xr = [float(np.percentile(allx, 0.2)), float(np.percentile(allx, 99.8))]
    yr = [float(np.percentile(ally, 0.2)), float(np.percentile(ally, 99.8))]
    polys = [p for s in samples for p in (g["polygons"].get(s) or [])]
    if polys:
        P = np.asarray(polys, float)
        xr = [min(xr[0], P[:, 0].min()), max(xr[1], P[:, 0].max())]
        yr = [min(yr[0], P[:, 1].min()), max(yr[1], P[:, 1].max())]
    out = {"x": g["x"], "y": g["y"], "x_label": fs.channel_labels()[ix], "y_label": fs.channel_labels()[iy],
           "x_scale": fs.transforms.get(g["x"], {"kind": "linear"}),
           "y_scale": fs.transforms.get(g["y"], {"kind": "linear"}),
           "x_range": _sig3(xr), "y_range": _sig3(yr), "max_points": k_max, "samples": {}}
    for s in samples:
        vx, vy = vals[s]
        n = len(vx)
        inside = fs.pops[s][gate][fs.pops[s][g["parent"]]]
        idx = np.sort(rng.choice(n, k_max, replace=False)) if n > k_max else np.arange(n)
        out["samples"][s] = {"x": _sig3(vx[idx]), "y": _sig3(vy[idx]), "inside": [int(b) for b in inside[idx]],
                             "n_parent": int(n), "n_shown": int(len(idx)), "n_inside": int(inside.sum()),
                             "polygon": g["polygons"].get(s)}
    return out


def gate_summary(ws, fs: FlowSession):
    gates = []
    for name, g in fs.gates.items():
        per = {}
        for s in fs.samples:
            if name not in fs.pops[s]:
                continue
            n = int(fs.pops[s][name].sum())
            npar = int(fs.pops[s][g["parent"]].sum())
            per[s] = {"events": n, "pct_of_parent": round(100 * n / npar, 2) if npar else None,
                      "thresholds": g["thresholds"].get(s, {}), "density_at_cut": g["cut_density"].get(s, {})}
            if g.get("kind") == "2d":
                per[s]["polygon"] = g["polygons"].get(s)
        if g.get("kind") == "2d":
            gates.append({"name": name, "parent": g["parent"], "kind": "2d", "x": g["x"], "y": g["y"],
                          "shape": g["shape"], "rules": [], "samples": per,
                          "scatter": _scatter_payload(fs, name, g),
                          "figures": [_gate_figure_2d(ws, fs, name)]})
            continue
        rules = [{"channel": r["channel"], "op": r["op"], "hist": _rule_hist(fs, name, g, r)} for r in g["rules"]]
        gates.append({"name": name, "parent": g["parent"], "rules": rules, "samples": per,
                      "figures": [_gate_figure(ws, fs, name, r) for r in g["rules"]] if g["rules"] else []})
    return gates


_POP_FIELDS = ("name", "parent")
_POP_LIST_FIELDS = ("include", "exclude", "populations")


def rewrite_ops(ops, changes=(), renames=None, resolve=None):
    """The recorded flow operations with thresholds changed and populations renamed.

    changes: [{"gate": name, "channel": label, "threshold": number | {sample: number}}] for threshold gates, and
             [{"gate": name, "polygon": [[x, y], ...] | {sample: [[x, y], ...]}}] for 2-D gates: the polygon
             replaces the gate's shape; a per-sample map changes only the samples it names ("*" = all others)
    renames: {old: new}
    resolve: channel name -> channel index (FlowSession.channel_index), so "CD3" as the model typed
    it and "FL1-H" as the review shows it match.
    """
    ops = copy.deepcopy(ops)
    renames = {k: v for k, v in (renames or {}).items() if k and v and k != v}
    done = set()
    for c in changes or ():
        if c.get("polygon") is not None:
            _apply_polygon(ops, c)
            done.add(c.get("gate"))
            continue
        gate, ch, th =c.get("gate"), c.get("channel"), c.get("threshold")
        if gate is None or th is None:
            raise ToolError(f"a threshold change needs gate and threshold: {c}")
        hit = False
        for op in reversed(ops):          # the last definition of the gate is the one in force
            if op.get("op") != "gate" or op.get("name") != gate:
                continue
            for r in op["rules"]:
                if ch is None or _same_channel(r.get("channel"), ch, resolve):
                    r["threshold"] = th
                    hit = True
            break
        if not hit:
            raise ToolError(f"no gate {gate!r} with a rule on {ch!r}")
        done.add(gate)
    for new in renames.values():
        if any(op.get("name") == new for op in ops if op.get("op") in ("gate", "combine", "metric")):
            raise ToolError(f"a population or metric is already named {new!r}")
    for op in ops:
        for f in _POP_FIELDS:
            if op.get(f) in renames and not (f == "name" and op.get("op") == "metric"):
                op[f] = renames[op[f]]
        for f in _POP_LIST_FIELDS:
            if isinstance(op.get(f), list):
                op[f] = [renames.get(x, x) for x in op[f]]
        if op.get("op") == "metric":
            for f in ("numerator", "denominator"):
                if isinstance(op.get(f), str):
                    op[f] = renames.get(op[f], op[f])
                elif isinstance(op.get(f), list):
                    op[f] = [renames.get(x, x) for x in op[f]]
    return ops


def _apply_polygon(ops, c):
    """Put a scientist's polygon into the last recorded gate_2d of that name (in place)."""
    gate = c.get("gate")
    for op in reversed(ops):
        if op.get("op") == "gate_2d" and op.get("name") == gate:
            op["polygon"] = merge_polygon(op, c["polygon"])
            op.pop("rectangle", None)
            op.pop("ellipse", None)
            return
    raise ToolError(f"no 2-D gate {gate!r} to change the polygon of")


def change_text(c):
    """One review change as text, for notes."""
    if c.get("polygon") is not None:
        p = c["polygon"]
        if isinstance(p, dict):
            return f"{c.get('gate')}: new polygon for {', '.join(sorted(p))}"
        return f"{c.get('gate')}: new polygon ({len(p)} vertices)"
    return f"{c.get('gate')} on {c.get('channel') or 'its rule'} -> {c.get('threshold')}"


def _same_channel(a, b, resolve=None):
    if resolve is not None:
        try:
            return resolve(a) == resolve(b)
        except Exception:  # noqa: BLE001 - fall back to comparing the names
            pass

    def n(x):
        return "".join(ch for ch in str(x).lower() if ch.isalnum())
    a, b = n(a), n(b)
    return a == b or a.startswith(b) or b.startswith(a)


def replay_flow(ws, ops):
    """A fresh FlowSession from the same files with `ops` applied (replaces ws.flow)."""
    old = ws.flow
    fs = FlowSession(ws.store)
    fs.load([s.path for s in old.samples.values()])
    for op in ops:
        kw = {k: v for k, v in op.items() if k != "op"}
        if "samples" in kw:
            kw["samples"] = [s for s in kw["samples"] or [] if s in fs.samples] or None
        getattr(fs, op["op"])(**kw)
    ws.flow = fs
    return fs


@tool("Show the scientist your gates for review (flow): every gate's rules, thresholds per sample, % of "
      "parent and a density plot with the cut (2-D gates: a scatter plot with the polygon). They may approve, "
      "move thresholds or polygon vertices, rename populations or reject. Call it after gating and before writing outputs or the report. The harness applies their "
      "changes and recomputes the populations inside changed ones; then rewrite any output that depends "
      "on them. Their decision is final: do not undo it.",
      {"note": {"type": "string", "description": "what you want them to check, in one or two sentences"}})
def review_gates(ws, note=""):
    fs = ws.flow
    if fs is None or not fs.gates:
        raise ToolError("no gates to review yet")
    request = {"kind": "gates", "title": "Check the gating", "note": note, "gates": gate_summary(ws, fs),
               "help": "Approve, or change a threshold (one number, or one per sample), move a 2-D gate's "
                       "polygon, rename a population, or reject with a comment."}
    request, response = _ask(ws, request)
    if response is None:
        return {"decision": None, "instruction": NO_REVIEWER}
    out = {"decision": response["decision"], "comment": response.get("comment")}
    changes, renames = response.get("changes") or [], response.get("renames") or {}
    if response["decision"] == "adjust" and (changes or renames):
        fs = replay_flow(ws, rewrite_ops(fs.ops, changes, renames, resolve=fs.channel_index))
        note_applied(ws, changes, renames)
        out["applied"] = {"threshold_changes": [c for c in changes if c.get("polygon") is None],
                          "polygon_changes": [c for c in changes if c.get("polygon") is not None],
                          "renamed": renames}
        affected = {c["gate"] for c in changes} | set(renames.values())
        out["now"] = [g for g in gate_summary(ws, fs) if g["name"] in affected or g["parent"] in affected]
        for g in out["now"]:
            g.pop("figures", None)
            g.pop("scatter", None)          # the event subsample is for the browser, not the model
        out["instruction"] = ("The scientist's changes are applied and every population inside a changed one "
                              "is recomputed. Use the new values; rewrite outputs and metrics that depend on "
                              "them; mention the review in the report.")
    elif response["decision"] == "reject":
        out["instruction"] = ("The scientist rejected the gating. Read their comment, redo the gates it is about "
                              "(flow_remove then flow_gate), and call review_gates again.")
    else:
        out["instruction"] = "Approved as it is. Continue; mention in the report that the gates were reviewed."
    return out


# ---------------------------------------------------------------- scRNA labels
@tool("Show the scientist the cluster labels for review (scRNA-seq): each cluster's label, size, top "
      "markers and confidence. They may approve, rename labels (the same name for two clusters merges "
      "them) or reject with a comment. Call it after scrna_annotate and before composition, DE or "
      "outputs. The harness re-annotates with their labels.",
      {"note": {"type": "string"}})
def review_labels(ws, note=""):
    sess = ws.assays.get("scrna")
    if sess is None or not getattr(sess, "annotation", None):
        raise ToolError("annotate the clusters first (scrna_annotate)")
    ann = sess.annotation
    clusters = [{k: (v if not isinstance(v, (np.floating, np.integer)) else v.item()) for k, v in r.items()}
                for r in ann["clusters"]]
    request = {"kind": "labels", "title": "Check the cell-type labels", "note": note, "clusters": clusters,
               "help": "Approve, or type a new label for any cluster (the same label for two clusters merges "
                       "them), or reject with a comment."}
    request, response = _ask(ws, request)
    if response is None:
        return {"decision": None, "instruction": NO_REVIEWER}
    out = {"decision": response["decision"], "comment": response.get("comment")}
    labels = {str(k): str(v).strip() for k, v in (response.get("labels") or {}).items() if str(v).strip()}
    if response["decision"] == "adjust" and labels:
        mapping = {str(r["cluster"]): str(r["label"]) for r in ann["clusters"]}
        unknown = set(labels) - set(mapping)
        if unknown:
            raise ToolError(f"no clusters {sorted(unknown)}")
        mapping.update(labels)
        res = sess.annotate(mapping=mapping, groupby=ann.get("groupby") or "leiden")
        out["applied"] = labels
        out["cell_types"] = res.get("cell_types")
        out["instruction"] = ("Labels applied as the scientist gave them. Use them from here on (composition, DE, "
                              "tables); mention the review in the report.")
    elif response["decision"] == "reject":
        out["instruction"] = "Rejected: read the comment, re-cluster or re-annotate, and call review_labels again."
    else:
        out["instruction"] = "Approved. Continue."
    return out


INTERACTIVE_TOOLS.update({"review_gates", "review_labels"})
