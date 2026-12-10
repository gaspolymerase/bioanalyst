"""Routes of the qPCR well table (desktop/ui/qpcrtable.js): the plate as read, every well editable (sample, target,
task, quantity, Ct, left out), the reference genes, calibrator, method and efficiencies, with the results computed
again as the scientist edits. Registered from web.py's create_app.

    GET  /api/runs/{jid}/qpcr/table              the wells, the edits recorded so far, the settings, the results
    POST /api/runs/{jid}/qpcr/table/preview      {changes}: the same with the changes, as a dry run (nothing saved)
    POST /api/manual/{jid}/qpcr-changes          {changes}: an analysis built by hand: its qpcr_load and
                                                 qpcr_relative_expression steps change and it runs again
A finished AI analysis takes the same changes through POST /api/runs/{jid}/regate (a new version). The changes are
tools_qpcr's kinds: qpcr_wells (the table's edits), qpcr_reference_genes, qpcr_calibrator, qpcr_method,
qpcr_efficiencies.
"""

import math
import tempfile
from pathlib import Path

from fastapi import HTTPException
from pydantic import BaseModel

from . import revise


class ChangesBody(BaseModel):
    changes: list[dict] = []


def _clean(v):
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    if hasattr(v, "item"):
        return _clean(v.item())
    return v


def _records(df, cols=None):
    if df is None:
        return []
    cols = [c for c in (cols or list(df.columns)) if c in df.columns]
    return [{c: _clean(r[c]) for c in cols} for r in df.to_dict("records")]


def table_payload(ws, errors=()):
    """What the well table shows of a qPCR session (a replay of the analysis, with or without changes)."""
    s = (getattr(ws, "assays", None) or {}).get("qpcr")
    if s is None or getattr(s, "wells", None) is None:
        raise HTTPException(409, "this analysis has no qPCR wells")
    load = next((op for op in s.ops if op.get("op") == "load"), {}) or {}
    expr = next((op for op in reversed(s.ops) if op.get("op") == "relative_expression"), None)
    out = {"wells": _records(s.wells, ["well", "plate", "sample", "target", "task", "ct", "detected", "quantity",
                                       "excluded", "fluor"]),
           "overrides": load.get("overrides") or {}, "exclude_wells": load.get("exclude_wells") or {},
           "targets": sorted({str(t) for t in s.wells["target"]}),
           "samples": sorted({str(x) for x in s.wells["sample"] if str(x)}),
           "expression": None, "results": [], "groups": [], "replicates": [],
           "conditions": {str(k): v for k, v in (getattr(ws, "conditions", None) or {}).items()},
           "findings": [{"code": f.code, "severity": f.severity, "message": f.message} for f in s.findings][:40],
           "errors": list(errors)}
    if expr is not None:
        out["expression"] = {k: expr.get(k) for k in ("reference_genes", "control_group", "control_samples", "method",
                                                     "efficiencies", "groups")}
    try:
        out["replicates"] = _records(s.table("replicates"), ["sample", "target", "ct_mean", "ct_sd", "n_wells",
                                                             "n_detected"])
    except Exception:  # noqa: BLE001 - no replicates yet
        pass
    if getattr(s, "expr", None) is not None:
        out["results"] = _records(s.table("fold_changes"), ["sample", "group", "target", "ct_target", "ct_reference",
                                                            "dct", "ddct", "fold_change", "log2_fold_change",
                                                            "status"])
        try:
            out["groups"] = _records(s.table("groups"))
        except Exception:  # noqa: BLE001 - no groups recorded
            pass
    return out


def register(app, *, job_or_404):
    def replay(jid, changes):
        j = job_or_404(jid)
        if not (Path(j.out_dir) / "trajectory.jsonl").exists():
            raise HTTPException(409, "this analysis has no recorded steps yet")
        with tempfile.TemporaryDirectory(prefix="ba-qpcr-") as tmp:
            ws, errors = revise.preview(j.out_dir, Path(tmp) / "v", changes)
            s = (getattr(ws, "assays", None) or {}).get("qpcr")
            if errors and (s is None or getattr(s, "wells", None) is None):
                raise HTTPException(400, "; ".join(e.replace("qpcr_load: error: ", "") for e in errors))
            return table_payload(ws, errors)

    @app.get("/api/runs/{jid}/qpcr/table")
    def qpcr_table(jid: str):
        return replay(jid, [])

    @app.post("/api/runs/{jid}/qpcr/table/preview")
    def qpcr_table_preview(jid: str, body: ChangesBody):
        return replay(jid, body.changes)

    @app.post("/api/manual/{jid}/qpcr-changes")
    def manual_qpcr_changes(jid: str, body: ChangesBody):
        from . import manual
        from . import tools_qpcr as tq
        j = job_or_404(jid)
        try:
            s = manual.get(j.out_dir)
        except manual.ManualError as e:
            raise HTTPException(409, str(e)) from None
        done = set()
        try:
            for st in list(s.steps):
                if st["tool"] == "qpcr_load":
                    new, keys = tq.apply_to_load_args(st["args"], body.changes)
                elif st["tool"] == "qpcr_relative_expression":
                    new, keys = tq.apply_to_expression_args(st["args"], body.changes)
                else:
                    continue
                if keys and new != st["args"]:
                    s.edit(st["id"], args=new)
                done |= keys
        except (manual.ManualError, ValueError) as e:
            raise HTTPException(400, str(e)) from None
        missing = {revise._change_key(c) for c in body.changes} - done
        if missing:
            raise HTTPException(409, f"no qPCR step takes {sorted(missing)}")
        j.set(status="open")
        return {"ok": True, "changed": sorted(done)}
