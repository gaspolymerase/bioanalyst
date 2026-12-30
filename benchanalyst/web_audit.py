"""The run audit in the app (desktop/ui/audit.js): PASS / REVIEW / FAIL on the run page and the Results page, with the
failed and review items, the numbers the AI chose and the signs found in the input data (audit.py).

    GET  /api/runs/{id}/audit[?wait=true]   the latest audit of the run: {state: done | running | not_finished | error,
                                            verdict, fails, reviews, notes, chosen_numbers, forensics, totals, replay,
                                            seal, at}; starts an audit (no replay) when there is none or the run changed
                                            since; wait=true audits before answering
    POST /api/runs/{id}/audit               body {replay: bool}: audit again now, with the model-free replay if asked
                                            (in the background unless wait is true)

After a run finishes, web.py calls app.state.audit_start(run_dir) to audit it in the background (no replay). The audit
writes audit.json and AUDIT.md into the run folder, like `bioanalyst audit`.
"""

import json
import math
import threading
import time
from pathlib import Path

from fastapi import HTTPException
from pydantic import BaseModel

# a cached audit is current while none of these changed after it
WATCHED = ("report.md", "artifacts.json", "ledger.jsonl", "writes.jsonl", "anchor.json", "inputs.json", "findings.json")
MAX_CHOSEN = 60


class AuditBody(BaseModel):
    replay: bool = False
    wait: bool = False


def _clean(o):
    """JSON-safe: non-finite numbers become None."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o


def _read(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError, ValueError):
        return None


def is_current(run) -> bool:
    a = run / "audit.json"
    if not a.exists():
        return False
    t = a.stat().st_mtime
    return all(not (run / n).exists() or (run / n).stat().st_mtime <= t for n in WATCHED)


def view(res, run=None) -> dict:
    """The audit as the app shows it."""
    reasons = res.get("reasons") or []
    rep = res.get("replay") or {}
    anchor = res.get("anchor") or {}
    chosen = res.get("chosen_numbers") or []
    at = (run / "audit.json").stat().st_mtime if run is not None and (run / "audit.json").exists() else None
    return _clean({
        "state": "done", "verdict": res.get("verdict"), "at": at,
        "fails": [r for r in reasons if r.get("level") == "FAIL"],
        "reviews": [r for r in reasons if r.get("level") == "REVIEW"],
        "notes": [r for r in reasons if r.get("level") == "note"],
        "chosen_numbers": chosen[:MAX_CHOSEN], "chosen_total": len(chosen),
        "forensics": [{k: f.get(k) for k in ("code", "severity", "message", "samples", "acknowledged")}
                      for f in res.get("forensics") or []],
        "totals": (res.get("trace") or {}).get("totals") or {},
        "replay": ({"ran": True, "ok": bool(rep.get("ok")), "artifacts": rep.get("artifacts"),
                    "error": rep.get("error")} if rep else {"ran": False}),
        "seal": {"present": anchor.get("present"), "signature_ok": anchor.get("signature_ok"),
                 "exports": anchor.get("exports") or []},
    })


def register(app, *, job_or_404, jobs=None):
    running = {}            # run folder -> {"replay": bool, "started": t}
    errors = {}             # run folder -> text of the last failure
    lock = threading.Lock()
    one_at_a_time = threading.Semaphore(1)       # audits read every input file: one at a time

    def finished(run):
        return (run / "report.md").exists() and (run / "artifacts.json").exists()

    def run_audit(run, replay):
        from . import audit as audit_mod
        try:
            with one_at_a_time:
                audit_mod.audit(run, replay=replay)
            errors.pop(str(run), None)
        except Exception as e:  # noqa: BLE001 - shown on the page, never breaks the app
            errors[str(run)] = f"{type(e).__name__}: {e}"
        finally:
            with lock:
                running.pop(str(run), None)

    def start(run, replay=False, wait=False):
        """Audit a run folder (in the background unless wait). False when one is already running for it."""
        run = Path(run)
        with lock:
            if str(run) in running:
                return False
            running[str(run)] = {"replay": bool(replay), "started": time.time()}
        if wait:
            run_audit(run, replay)
        else:
            threading.Thread(target=run_audit, args=(run, replay), daemon=True).start()
        return True

    def after_finish(run):
        run = Path(run)
        if finished(run):
            start(run)

    app.state.audit_start = after_finish

    def answer(jid, run):
        busy = running.get(str(run))
        res = _read(run / "audit.json") if (run / "audit.json").exists() else None
        out = view(res, run) if isinstance(res, dict) and res.get("verdict") else {"state": "none"}
        out["current"] = is_current(run)
        if busy:
            out.update(state="running", running_replay=busy["replay"],
                       previous=out.get("verdict"))
        elif str(run) in errors:
            out.update(state="error", error=errors[str(run)])
        out["id"] = jid
        return out

    @app.get("/api/runs/{jid}/audit")
    def get_audit(jid: str, wait: bool = False):
        j = job_or_404(jid)
        run = Path(j.out_dir)
        live = jobs is not None and jid in jobs and getattr(jobs[jid], "status", None) in ("queued", "running")
        if live or not finished(run):
            return {"id": jid, "state": "not_finished"}
        if not is_current(run) and str(run) not in running and str(run) not in errors:
            start(run, replay=False, wait=wait)
        return answer(jid, run)

    @app.post("/api/runs/{jid}/audit")
    def post_audit(jid: str, body: AuditBody | None = None):
        body = body or AuditBody()
        j = job_or_404(jid)
        run = Path(j.out_dir)
        if not finished(run):
            raise HTTPException(409, "the analysis has not finished: there is nothing to audit yet")
        errors.pop(str(run), None)
        start(run, replay=body.replay, wait=body.wait)
        return answer(jid, run)

    return after_finish
