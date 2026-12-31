"""The experiment log: an append-only record kept with each experiment, like a lab notebook page that
writes itself. Every step that matters for how a result came about goes in: data registered, notes the
scientist adds, analyses started and finished (model, version, outputs), questions and answers, review
decisions, settings changes, workflows saved or applied, methods written.

    <experiment>/BenchAnalyst/log.jsonl   one JSON object per event (the record)
    <experiment>/BenchAnalyst/LOG.md      the same, readable, rewritten after each event

Events are only appended, never edited; a correction is a new event.
"""

import json
import threading
import time
from pathlib import Path

_LOCK = threading.Lock()

TITLES = {
    "registered": "Experiment registered",
    "note": "Note",
    "run_started": "Analysis started",
    "run_finished": "Analysis finished",
    "run_stopped": "Analysis stopped",
    "question": "Question from the agent",
    "answer": "Answer",
    "message": "Instruction to the agent",
    "review": "Review",
    "settings": "Settings changed",
    "workflow_saved": "Saved as workflow",
    "workflow_applied": "Workflow applied",
    "methods": "Methods written",
    "sheet": "Experiment sheet changed",
    "custom_step": "Custom step",
    "custom_approved": "Custom code approved for replay",
    "compute": "Cluster job",
}


class ExperimentLog:
    def __init__(self, folder, experiment_name=""):
        self.dir = Path(folder)
        self.path = self.dir / "log.jsonl"
        self.md = self.dir / "LOG.md"
        self.name = experiment_name

    def add(self, kind, user=None, **fields):
        rec = {"t": round(time.time(), 1), "time": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": kind}
        if user:
            rec["user"] = user
        rec.update({k: v for k, v in fields.items() if v not in (None, "", [], {})})
        with _LOCK:
            self.dir.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a") as f:
                f.write(json.dumps(rec, default=str) + "\n")
            self.md.write_text(render(self.events(), self.name))
        return rec

    def events(self):
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text().splitlines():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out

    def run_logger(self, run_id):
        """A callable(kind, **fields) for one analysis, tagging each event with the run."""
        def log(kind, **fields):
            return self.add(kind, run=run_id, **fields)
        return log


def _line(e):
    k = e["kind"]
    run = f" (run {e['run']})" if e.get("run") else ""
    if k == "note":
        return e.get("text", "")
    if k == "registered":
        return f"Folder `{e.get('path')}`; {e.get('summary', '')}"
    if k == "run_started":
        return (f"{e.get('title', 'analysis')}{run}: model {e.get('model')}, BioAnalyst {e.get('version')}"
                + (f", workflow {e['workflow']}" if e.get("workflow") else "")
                + (f", settings {e['settings']}" if e.get("settings") else ""))
    if k in ("run_finished", "run_stopped"):
        bits = [f"{e.get('reason', '')}"]
        if e.get("outputs"):
            bits.append("outputs " + ", ".join(e["outputs"]))
        if e.get("excluded"):
            bits.append("excluded " + ", ".join(e["excluded"]))
        if e.get("open_findings") is not None:
            bits.append(f"{e['open_findings']} open findings")
        return run.strip(" ()") + ": " + "; ".join(b for b in bits if b)
    if k == "question":
        return f"{e.get('question')}{run}"
    if k == "message":
        return f"\"{e.get('text')}\"{run}"
    if k == "answer":
        return f"{e.get('answer') or 'no answer (the agent states its assumption)'}{run}"
    if k == "review":
        s = f"{e.get('title') or e.get('kind_')}: **{e.get('decision')}**{run}"
        if e.get("changes"):
            from .tools_review import change_text
            s += "; gates " + "; ".join(change_text(c)
                                             for c in e["changes"])
        if e.get("renames"):
            s += "; renamed " + ", ".join(f"{a} -> {b}" for a, b in e["renames"].items())
        if e.get("labels"):
            s += "; labels " + ", ".join(f"{a} -> {b}" for a, b in e["labels"].items())
        if e.get("comment"):
            s += f"; \"{e['comment']}\""
        return s
    if k == "settings":
        return ", ".join(f"{a} = {b}" for a, b in (e.get("values") or {}).items()) or "cleared"
    if k in ("workflow_saved", "workflow_applied", "methods", "sheet"):
        return " ".join(str(e.get(x)) for x in ("name", "mode", "file", "run") if e.get(x))
    if k in ("custom_step", "custom_approved"):           # custom_step.py: the code is named by its sha256
        return (f"{e.get('name')} (code sha256 {str(e.get('sha256') or '')[:12]}): "
                + (f"{e.get('decision')}" if k == "custom_step" else f"workflow {e.get('workflow') or '-'}")
                + (f", {e['reviewed']}" if e.get("reviewed") else "")
                + (f"; \"{e['comment']}\"" if e.get("comment") else "") + run)
    if k == "compute":                                    # a step run as a Slurm job (compute.py)
        return (f"{e.get('step')}: Slurm job {e.get('job')} {str(e.get('state') or '').lower()}"
                + (f" on {e['node']}" if e.get("node") else "")
                + (f", partition {e['partition']}" if e.get("partition") else "")
                + (f", {e['elapsed']}" if e.get("elapsed") else "") + (f" ({e['error']})" if e.get("error") else "")
                + (f" ({e['reason']})" if e.get("reason") else "") + run)
    return json.dumps({a: b for a, b in e.items() if a not in ("t", "time", "kind")}, default=str)


def render(events, name=""):
    lines = [f"# Experiment log{': ' + name if name else ''}", "",
             "Written by BioAnalyst as the work happens; entries are only added, never changed.", ""]
    day = None
    for e in events:
        d, hm = e["time"][:10], e["time"][11:16]
        if d != day:
            lines += ["", f"## {d}", ""]
            day = d
        who = f" ({e['user']})" if e.get("user") else ""
        lines.append(f"- **{hm}** {TITLES.get(e['kind'], e['kind'])}{who}: {_line(e)}")
    return "\n".join(lines) + "\n"
