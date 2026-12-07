"""Review checkpoint for the image module (IHC brightfield and IF): the scientist checks the positive-cell thresholds.

review_cells pauses after marker calling (ihc_positive_cells / ihc_positive_combinations), like review_gates for flow.
Per marker the request carries the per-cell values as a log-scale histogram per sample, the thresholds (per image
and per sample), % positive per sample and two or three overlay PNGs (nucleus outlines cyan, positive cells red),
so the browser can draw the histogram, let the scientist drag the threshold and show the cells it calls. The
scientist may move thresholds (one number, or one per sample), exclude images, switch the flat-field correction on
or off, or reject with a comment. The harness applies the answer: the recorded operations are rewritten and
replayed into a fresh session, so every count, % and density downstream is recomputed.

The same changes on a finished analysis ("Adjust", revise.regate, no model) are dicts with a kind:

    {"kind": "cells_threshold", "target": "<marker>", "threshold": 0.12 | {"<sample>": 0.12, ...}}
    {"kind": "cells_exclude",   "target": "<image>", "images": ["<image>", ...], "reason": "..."}
    {"kind": "cells_flatfield", "target": "flatfield", "flatfield": true | false}

They are applied by CHANGE_HOOKS on the recorded ihc_load / ihc_flatfield / ihc_positive_cells /
ihc_positive_combinations calls. review_cells is in INTERACTIVE_TOOLS (only offered when someone can answer) and in
revise.SKIP_ON_REPLAY.
"""

from . import revise
from .assays import ihc as ihc_mod
from .tools import INTERACTIVE_TOOLS, ToolError, tool
from .tools_review import NO_REVIEWER, _ask

KINDS = ("cells_threshold", "cells_exclude", "cells_flatfield")


def _sess(ws):
    s = ws.assays.get("ihc")
    if s is None:
        raise ToolError("call ihc_load first")
    return s


def response_to_changes(response):
    """A review_cells answer as regate change dicts (the same edits on a finished analysis)."""
    out = []
    for m, v in ((response or {}).get("thresholds") or {}).items():
        out.append({"kind": "cells_threshold", "target": str(m), "threshold": v})
    ex = [str(x) for x in (response or {}).get("exclude_images") or []]
    if ex:
        out.append({"kind": "cells_exclude", "target": ",".join(ex), "images": ex,
                    "reason": (response or {}).get("comment") or "excluded at review"})
    if (response or {}).get("flatfield") is not None:
        out.append({"kind": "cells_flatfield", "target": "flatfield", "flatfield": bool(response["flatfield"])})
    return out


def replay_ihc(ws, s, ops):
    """A fresh IhcSession from the same files with `ops` applied (replaces ws.assays['ihc']); its findings are
    pushed to the workspace."""
    paths = [p for img in s.images.values() for p in img.paths]
    new = ihc_mod.replay({"ops": ops}, paths, ws.store)
    new.figures = s.figures
    ws.assays["ihc"] = new
    ws.findings.extend(new.findings)
    return new


def _now(entries):
    return [{"marker": e["marker"], "population": e["population"], "thresholds": e["thresholds"]["per_sample"],
             "pct_positive": e["pct_positive"], "cells": e["cells"]} for e in entries]


def _flat_state(s):
    return {"mode": s.flatfield_mode, "applied": any(bool(i.flat) for i in s.images.values()),
            "batches": [{k: b.get(k) for k in ("batch", "images", "applied", "why",
                                                "illumination_range_pct_before_median",
                                                "illumination_range_pct_after_median")}
                        for b in s.flatfield_res.values()]}


@tool("Show the scientist the positive-cell thresholds for review (IHC brightfield DAB or IF markers): per marker "
      "the per-cell intensity histogram per sample (log scale), the thresholds, % positive per sample and example "
      "images with the positive cells outlined. They may approve, move thresholds (one value, or one per sample), "
      "exclude images, switch flat-field correction on or off, or reject. Call it after ihc_positive_cells / "
      "ihc_positive_combinations and before ihc_summarize, outputs or the report. The harness applies their changes "
      "and recomputes every count; then rewrite outputs that depend on them. Their decision is final.",
      {"note": {"type": "string", "description": "what you want them to check, in one or two sentences"}})
def review_cells(ws, note=""):
    s = _sess(ws)
    entries = s.review_markers(excluded=ws.excluded)
    if not entries:
        raise ToolError("no marker calls to review yet (ihc_positive_cells or ihc_positive_combinations)")
    request = {"kind": "cells", "title": "Check the positive-cell thresholds", "note": note, "markers": entries,
               "images": [{"image": n, "sample": i.sample, "excluded": s.is_excluded(n, ws.excluded) or ""}
                          for n, i in s.images.items()],
               "flatfield": _flat_state(s),
               "help": "Approve, or move a marker's threshold (one number for all images, or one per sample), "
                       "exclude images, turn the flat-field correction on or off, or reject with a comment."}
    request, response = _ask(ws, request)
    if response is None:
        return {"decision": None, "instruction": NO_REVIEWER}
    out = {"decision": response["decision"], "comment": response.get("comment")}
    if response["decision"] == "reject":
        out["instruction"] = ("The scientist rejected the marker calls. Read their comment, redo the steps it is about "
                              "(segmentation, thresholds), and call review_cells again.")
        return out
    thresholds = response.get("thresholds") or {}
    exclude = [str(x) for x in response.get("exclude_images") or []]
    flat = response.get("flatfield")
    if response["decision"] != "adjust" or not (thresholds or exclude or flat is not None):
        out["instruction"] = "Approved as it is. Continue; mention in the report that the thresholds were reviewed."
        return out
    ops, applied = s.ops, {}
    for m, v in thresholds.items():
        try:
            ops, hit = ihc_mod.set_marker_threshold(ops, m, v, s._norm_marker)
        except (TypeError, ValueError) as e:
            raise ToolError(f"threshold for {m!r} must be a number or {{sample: number}}: {e}") from None
        if not hit:
            raise ToolError(f"no marker call for {m!r}; markers are {[e['marker'] for e in entries]}")
        applied.setdefault("thresholds", {})[m] = v
    was_on = _flat_state(s)["applied"]
    if flat is not None and bool(flat) != was_on:
        ops = ihc_mod.set_flatfield(ops, bool(flat))
        applied["flatfield"] = bool(flat)
    for n in exclude:
        if n not in s.images:
            raise ToolError(f"no image {n!r}; images are {list(s.images)[:20]}")
        ws.excluded[n] = f"excluded at review: {response.get('comment') or 'by the scientist'}"
    if exclude:
        applied["excluded_images"] = exclude
    if ops is not s.ops:
        s = replay_ihc(ws, s, ops)
    out["applied"] = applied
    from .tools_review import note_applied
    note_applied(ws, response_to_changes({"thresholds": applied.get("thresholds") or {},
                                          "exclude_images": applied.get("excluded_images") or [],
                                          **({"flatfield": applied["flatfield"]} if "flatfield" in applied else {}),
                                          "comment": response.get("comment")}))
    out["now"] = _now(s.review_markers(examples=0, excluded=ws.excluded))
    if "flatfield" in applied:
        out["flatfield"] = _flat_state(s)
    out["instruction"] = ("The scientist's changes are applied and every marker call, count and % is recomputed. Use "
                          "the new values; re-run ihc_summarize and rewrite outputs that depend on them; mention the "
                          "review in the report.")
    return out


# ------------------------------------------------------------- revise.regate (no model)
def _norm(ws):
    s = ws.assays.get("ihc")
    return s._norm_marker if s is not None else None


def change_hook(ws, name, args, changes):
    mine = [c for c in changes if c.get("kind") in KINDS]
    if not mine or name not in ("ihc_load", "ihc_flatfield", "ihc_positive_cells", "ihc_positive_combinations"):
        return None
    new, keys = args, set()
    for c in mine:
        k = revise._change_key(c)
        if c["kind"] == "cells_exclude" and name == "ihc_load":
            for n in c.get("images") or [x for x in str(c.get("target") or "").split(",") if x]:
                ws.excluded[str(n)] = c.get("reason") or "excluded at review"
            keys.add(k)
        elif c["kind"] == "cells_flatfield" and name in ("ihc_load", "ihc_flatfield"):
            new = {**new, ("flatfield" if name == "ihc_load" else "apply"): "on" if c.get("flatfield") else "off"}
            keys.add(k)
        elif c["kind"] == "cells_threshold" and name in ("ihc_positive_cells", "ihc_positive_combinations"):
            r = ihc_mod.threshold_args(name, new, c.get("marker") or c.get("target"), c["threshold"], _norm(ws))
            if r is not None:
                new = r
                keys.add(k)
    return (new, keys) if keys else None


def _txt_threshold(c):
    th = c.get("threshold")
    v = ", ".join(f"{k}: {x}" for k, x in th.items()) if isinstance(th, dict) else th
    return f"{c.get('marker') or c.get('target')} positive threshold -> {v}"


revise.CHANGE_HOOKS.append(change_hook)
revise.CHANGE_TEXT.update({
    "cells_threshold": _txt_threshold,
    "cells_exclude": lambda c: "excluded image(s) " + ", ".join(c.get("images") or [str(c.get("target"))]),
    "cells_flatfield": lambda c: "flat-field correction " + ("on" if c.get("flatfield") else "off"),
})
revise.SKIP_ON_REPLAY.add("review_cells")
INTERACTIVE_TOOLS.add("review_cells")
