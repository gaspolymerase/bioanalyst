"""Heavy steps on the lab's cluster: a pure computation runs as a Slurm job on a compute node, and its result comes back
into the running analysis.

The analysis server runs each analysis in a thread whose tools work on an in-memory workspace, so a tool cannot be sent
away whole. What goes is a pure computation: a module-level function and picklable arguments (scRNA-seq processing,
Cellpose and StarDist segmentation). The server runs on the cluster's login node, so its Python (sys.executable) and
the run folder are on the filesystem the compute nodes share. The call is pickled into a job folder inside the run,
<run>/.compute/<n>-<label>/ (mode 0700), with a batch script that runs `python -m benchanalyst.compute <folder>`; the
script is submitted with sbatch, and the analysis waits, polling squeue and sacct, until the result or the error is
back. The scientist sees the job's state in the live view; stopping the analysis cancels the job (scancel). Where each
step ran is kept in <run>/compute.json, which the methods text and environment.json mention.

The same function runs here when the cluster is not used, so the numbers do not depend on where a step ran (beyond
what another machine's CPU and libraries change). Without the setting compute.slurm, or without sbatch here, nothing
in this module runs and every step computes where it always did.

    slurm_available(settings) -> bool
    offloader(ws) -> Offload | None               what a tool hands its assay; None: compute here
    Offload(ws)(fn, *args, label=, title=, resources=None, **kwargs) -> fn(*args, **kwargs), computed on a node
    run(fn, *args, label, ws=None, resources=None, **kwargs)   the same in one call
    load_record(run_dir) -> [step]                compute.json; summary(run_dir) / methods_sentence(run_dir)
    python -m benchanalyst.compute <folder>       the job's side
"""

import importlib
import json
import os
import pickle
import platform
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

RECORD = "compute.json"
JOBS_DIR = ".compute"
CALL, RESULT, SCRIPT, LOG = "call.pkl", "result.pkl", "job.sh", "job.log"

# how often the queue is asked: every few seconds at first, then less often for long jobs (the controller is shared)
POLL_FIRST = 3.0
POLL_MAX = 30.0
POLL_GROW = 1.5
# a job that left the queue but whose result file is not there yet: a network filesystem can show it late
RESULT_GRACE = 60.0
# neither squeue nor sacct knows the job (accounting off and the job already purged) and there is no result
UNKNOWN_GRACE = 180.0
LOG_TAIL = 25

DONE_STATES = {"COMPLETED", "FAILED", "TIMEOUT", "OUT_OF_MEMORY", "CANCELLED", "NODE_FAIL", "PREEMPTED", "BOOT_FAIL",
               "DEADLINE", "REVOKED"}
HINTS = {
    "TIMEOUT": "It reached its time limit: give jobs more time (Settings > Analysis > Cluster (Slurm) > Time limit).",
    "OUT_OF_MEMORY": "It ran out of memory: give jobs more memory (Settings > Analysis > Cluster (Slurm) > Memory).",
    "CANCELLED": "It was cancelled outside BioAnalyst (scancel, or the cluster's administrators).",
    "NODE_FAIL": "Its compute node failed; run the step again.",
    "PREEMPTED": "A job with higher priority took its node; run the step again.",
    "BOOT_FAIL": "Its compute node did not start; run the step again.",
    "DEADLINE": "It could not start before its deadline.",
    "FAILED": "Its log (below) says why; if it was killed for memory, give jobs more memory in Settings.",
}

_LOCK = threading.Lock()


class ComputeError(ValueError):
    """A step sent to the cluster did not come back: the agent reads it as the tool's error."""


# ------------------------------------------------------------------ settings
def setting(settings, key):
    """A compute.* setting in force: the value pinned in settings, else its default."""
    from .settings import BY_KEY
    v = (settings or {}).get(key)
    return BY_KEY[key].default if v is None else v


def slurm_available(settings):
    """The lab turned the cluster on (compute.slurm) and sbatch is here (the server runs on a login node)."""
    return bool(setting(settings, "compute.slurm")) and shutil.which("sbatch") is not None


def resources_from(settings, extra=None):
    """What one job asks Slurm for: the lab's settings, with a step's own needs (extra) over them."""
    r = {"partition": setting(settings, "compute.partition"), "account": setting(settings, "compute.account"),
         "time": setting(settings, "compute.time_limit"), "mem": setting(settings, "compute.memory"),
         "cpus": int(setting(settings, "compute.cpus")), "gpus": int(setting(settings, "compute.gpus"))}
    r.update({k: v for k, v in (extra or {}).items() if v is not None})
    return r


def offloader(ws):
    """The cluster for this analysis's heavy steps, or None to compute them here (the setting is off, or sbatch is not
    here: then the scientist is told once, and the steps compute here as they always did)."""
    settings = getattr(ws, "settings", None) or {}
    if not setting(settings, "compute.slurm"):
        return None
    if shutil.which("sbatch") is None:
        if not getattr(ws, "_compute_warned", False):
            ws._compute_warned = True
            _tell(ws, "Running heavy steps on the cluster is on in Settings, but Slurm (sbatch) is not available "
                      "where this analysis runs, so they are computed here.")
        return None
    return Offload(ws)


# ------------------------------------------------------------------ the server's side
class Offload:
    """Runs one analysis's pure computations on the cluster. ws gives the run folder (the job folders go inside it),
    the settings, the live view, the event log and the stop request; root and settings serve without a workspace."""

    def __init__(self, ws=None, settings=None, root=None):
        self.ws = ws
        self.settings = settings if settings is not None else (getattr(ws, "settings", None) or {})
        self.root = Path(root if root is not None else ws.out_dir).resolve()
        self.last = None          # the last job's entry in compute.json

    def setting(self, key):
        return setting(self.settings, key)

    def resources(self, extra=None):
        return resources_from(self.settings, extra)

    def where(self):
        """Where the last step ran, in words: 'Slurm job 123 on node c01 (partition gpu)'."""
        j = self.last or {}
        if not j:
            return None
        return (f"Slurm job {j.get('job_id')}" + (f" on node {j['node']}" if j.get("node") else "")
                + (f" (partition {j['partition']})" if j.get("partition") else ""))

    def __call__(self, fn, *args, label, title=None, resources=None, **kwargs):
        title = title or label
        res = self.resources(resources)
        folder = _job_folder(self.root, label)
        try:
            _write_call(folder, fn, args, kwargs)
            (folder / SCRIPT).write_text(batch_script(folder, label, res))
            entry = {"step": label, "title": title, "function": f"{fn.__module__}.{fn.__qualname__}",
                     "folder": str(folder.relative_to(self.root)), "resources": res, "ok": False}
            submitted = _now()
            job = submit(folder)
            entry.update(job_id=job, submitted=submitted, partition=res.get("partition"), account=res.get("account"))
            self.last = entry
            _tell(self.ws, f"{title}: sent to the cluster as Slurm job {job}.")
            _log(self.ws, step=title, job=job, state="SUBMITTED", partition=res.get("partition"))
            finished = False
            try:
                state, out = self._wait(job, folder, title, entry)
                finished = True
            finally:
                if not finished:          # stopped, or the server is going down: the job must not run on unwatched
                    scancel(job)
            return self._finish(job, folder, title, entry, state, out)
        finally:
            for name in (CALL, RESULT):   # the pickles can be large (a whole dataset); the script and log stay
                try:
                    (folder / name).unlink()
                except OSError:
                    pass

    def _stopped(self):
        stop = getattr(self.ws, "stop_requested", None) if self.ws is not None else None
        try:
            return bool(stop()) if stop is not None else False
        except Exception:  # noqa: BLE001 - a broken stop hook never ends a job
            return False

    def _wait(self, job, folder, title, entry):
        """Poll until the job is done. Returns (Slurm state or None, the unpickled result or None)."""
        delay, seen, last, done_since, unknown_since = POLL_FIRST, None, None, None, None
        while True:
            if self._stopped():
                scancel(job)
                entry.update(state="CANCELLED", ended=_now(), error="the analysis was stopped")
                self._record(entry)
                _tell(self.ws, f"{title}: the analysis was stopped, so Slurm job {job} was cancelled.")
                _log(self.ws, step=title, job=job, state="CANCELLED", reason="analysis stopped")
                raise ComputeError(f"The analysis was stopped while {title} ran on the cluster; Slurm job {job} was "
                                   "cancelled.")
            if (folder / RESULT).exists():
                return seen, _read_result(folder)
            q = squeue(job)
            if not q or q.get("state") in DONE_STATES:
                q = sacct(job) or q
            now = time.monotonic()
            st = (q or {}).get("state")
            if st in DONE_STATES:
                unknown_since = None
                done_since = done_since or now
                # a job that ended normally wrote its result just before: give the file time to show on a network
                # filesystem; one killed by Slurm (time, memory, cancel) wrote none
                grace = RESULT_GRACE if st in ("COMPLETED", "FAILED") else 3 * POLL_FIRST
                if now - done_since > grace:
                    return st, None
            elif st:
                done_since = unknown_since = None
                seen = st
                if (st, q.get("node")) != last:
                    last = (st, q.get("node"))
                    if st in ("PENDING", "RUNNING"):
                        self._announce(job, title, q, entry)
            elif q is not None:
                # neither squeue nor sacct knows the job: purged from the queue, with accounting off (when squeue does
                # not answer at all, the controller is busy or down: keep waiting; stopping still cancels)
                unknown_since = unknown_since or now
                if now - unknown_since > UNKNOWN_GRACE:
                    return None, None
            _sleep(delay, self._stopped)
            delay = min(delay * POLL_GROW, POLL_MAX)

    def _announce(self, job, title, q, entry):
        if q["state"] == "PENDING":
            why = q.get("reason")
            msg = f"{title}: queued on the cluster (Slurm job {job}, PENDING" + (
                f", {why}" if why and why not in ("None", "(null)") else "") + ")."
        else:
            entry["node"] = q.get("node") or entry.get("node")
            msg = f"{title}: running on node {q.get('node') or '?'} (Slurm job {job})."
            _log(self.ws, step=title, job=job, state="RUNNING", node=q.get("node"))
        _tell(self.ws, msg)

    def _finish(self, job, folder, title, entry, state, out):
        acct = sacct(job)
        if out is not None and acct is not None and acct.get("state") not in DONE_STATES:
            # the result is back and the job is exiting: the accounting catches up within a few seconds
            end = time.monotonic() + min(RESULT_GRACE, 10.0)
            while time.monotonic() < end and acct.get("state") not in DONE_STATES and not self._stopped():
                _sleep(min(POLL_FIRST, 1.0), self._stopped)
                acct = sacct(job) or acct
        acct = acct or {}
        if out is not None:
            if acct.get("state") not in DONE_STATES:
                acct["state"] = "COMPLETED" if out.get("ok") else "FAILED"   # what the worker's exit code makes it
        state = acct.get("state") or state or ("COMPLETED" if out is not None and out.get("ok") else None)
        w = (out or {}).get("worker") or {}
        entry.update(state=state or "UNKNOWN", exit_code=acct.get("exit_code"),
                     node=acct.get("node") or entry.get("node") or w.get("host"),
                     partition=acct.get("partition") or entry.get("partition"),
                     started=acct.get("start") or (out or {}).get("started"),
                     ended=acct.get("end") or (out or {}).get("ended") or _now(),
                     elapsed=acct.get("elapsed") or _elapsed((out or {}).get("started"), (out or {}).get("ended")),
                     worker=w or None, ok=bool(out is not None and out.get("ok")))
        if entry.get("submitted") and acct.get("submit"):
            entry["submitted"] = acct["submit"]
        if out is not None and out.get("ok"):
            self._record(entry)
            self.last = entry
            _tell(self.ws, f"{title}: back from the cluster (Slurm job {job} on {entry.get('node') or '?'}"
                           + (f", {entry['elapsed']}" if entry.get("elapsed") else "") + ").")
            _log(self.ws, step=title, job=job, state="COMPLETED", node=entry.get("node"), elapsed=entry.get("elapsed"))
            return out["value"]
        # it failed: the step's own error when Python raised one there, else what Slurm says, with the log's end
        err = (out or {}).get("error") or {}
        at = ", ".join(x for x in (f"node {entry['node']}" if entry.get("node") else "",
                                   f"partition {entry['partition']}" if entry.get("partition") else "") if x)
        where = f"Slurm job {job}" + (f" ({at})" if at else "")
        tail = log_tail(folder)
        if err:
            entry["error"] = f"{err.get('type')}: {err.get('message')}"
        else:
            entry["error"] = state or "no result"
        self._record(entry)
        _tell(self.ws, f"{title}: Slurm job {job} ended {state or 'without a result'}.")
        _log(self.ws, step=title, job=job, state=state or "UNKNOWN", node=entry.get("node"), error=entry["error"])
        exc = _remote_exception(out)
        if isinstance(exc, ValueError):
            # the assay's own error (bad parameters for these data): the same message it gives when run here
            try:
                exc.add_note(f"(raised on the cluster: {where})")
            except AttributeError:
                pass
            raise exc
        if err:
            msg = f"{title} failed on the cluster, in {where}: {err.get('type')}: {err.get('message')}"
        elif state in HINTS:
            msg = f"{title} did not finish on the cluster: {where} ended {state}. {HINTS[state]}"
        elif state == "COMPLETED":
            msg = (f"{title} ended on the cluster ({where}) but its result did not come back to {folder}: is the run "
                   "folder on a filesystem the compute nodes share?")
        else:
            msg = (f"{title} left the cluster's queue without a result ({where}; Slurm keeps no record of how it "
                   "ended). Check the log below and the cluster's state.")
        if tail:
            msg += f"\nLast lines of the job's log ({folder / LOG}):\n{tail}"
        raise ComputeError(msg)

    def _record(self, entry):
        add_record(self.root, entry)


def run(fn, *args, label, ws=None, resources=None, title=None, root=None, settings=None, **kwargs):
    """fn(*args, **kwargs) computed as a Slurm job, in one call. ws (or root and settings without a workspace) gives
    the run folder and the settings."""
    if ws is None and root is None:
        raise ComputeError("run() needs the workspace (ws) or a run folder (root) for the job's files")
    return Offload(ws, settings=settings, root=root)(fn, *args, label=label, title=title, resources=resources, **kwargs)


def probe():
    """Where a job runs and with which Python: a check that the cluster answers (run(probe, label="probe"))."""
    return _worker_info()


# ------------------------------------------------------------------ the job folder and the batch script
def _safe_label(label):
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", str(label)).strip("-.")[:40] or "step"


def _job_folder(root, label):
    base = Path(root) / JOBS_DIR
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(base, 0o700)
    with _LOCK:
        n = 1 + max([int(m.group(1)) for p in base.iterdir() if (m := re.match(r"(\d+)-", p.name))], default=0)
        while True:
            folder = base / f"{n}-{_safe_label(label)}"
            try:
                folder.mkdir(mode=0o700)
                break
            except FileExistsError:
                n += 1
    os.chmod(folder, 0o700)
    return folder


def _write_call(folder, fn, args, kwargs):
    mod, qual = getattr(fn, "__module__", None), getattr(fn, "__qualname__", "")
    if not mod or mod == "__main__" or "<" in qual or _resolve(mod, qual) is not fn:
        raise ComputeError(f"{qual or fn!r} cannot run on the cluster: only a module-level function of an importable "
                           "module can (the job imports it by name)")
    fd = os.open(folder / CALL, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        pickle.dump({"module": mod, "qualname": qual, "args": tuple(args), "kwargs": dict(kwargs),
                     "executable": sys.executable}, fh, protocol=5)


def batch_script(folder, label, res):
    """The batch script: #SBATCH lines from the settings (all relative to the job folder, which sbatch is run from, so
    a run folder with spaces in its path needs no quoting there), then this Python on the job's folder."""
    lines = ["#!/bin/bash", f"#SBATCH --job-name=ba-{_safe_label(label)}", f"#SBATCH --output={LOG}",
             "#SBATCH --nodes=1", "#SBATCH --ntasks=1", f"#SBATCH --cpus-per-task={int(res.get('cpus') or 1)}"]
    for opt, key in (("--mem", "mem"), ("--time", "time"), ("--partition", "partition"), ("--account", "account")):
        v = res.get(key)
        if v not in (None, ""):
            v = str(v)
            if not re.fullmatch(r"[A-Za-z0-9_.,:-]+", v):
                raise ComputeError(f"{key} {v!r} cannot go into a Slurm batch script")
            lines.append(f"#SBATCH {opt}={v}")
    if int(res.get("gpus") or 0) > 0:
        lines.append(f"#SBATCH --gres=gpu:{int(res['gpus'])}")
    lines += ["", "# written by BioAnalyst (benchanalyst/compute.py): one step of an analysis, computed here",
              f"exec {shlex.quote(sys.executable)} -m benchanalyst.compute {shlex.quote(str(folder))}", ""]
    return "\n".join(lines)


# ------------------------------------------------------------------ talking to Slurm
def _cmd(args, cwd=None, timeout=60):
    try:
        r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r


def submit(folder):
    """sbatch the job folder's script (from the folder, so the log lands there). Returns the job id."""
    r = _cmd(["sbatch", "--parsable", SCRIPT], cwd=folder)
    if r is None:
        raise ComputeError("sbatch did not answer; is Slurm reachable from where the analysis runs?")
    if r.returncode != 0:
        raise ComputeError(f"Slurm refused the job (sbatch: {(r.stderr or r.stdout).strip()[:500]}). Check the "
                           "partition, account, time limit and memory in Settings > Analysis > Cluster (Slurm).")
    out = [x for x in (r.stdout or "").splitlines() if x.strip()]
    job = out[-1].strip().split(";")[0] if out else ""
    if not re.fullmatch(r"\d+(_\d+)?", job):
        raise ComputeError(f"sbatch gave no job id ({r.stdout.strip()[:200]!r})")
    return job


def _state(s):
    return (s or "").strip().split(" ")[0].rstrip("+").upper() or None


def squeue(job):
    """{state, node, reason} while the controller knows the job; {} when it does not (any more); None when squeue did
    not answer."""
    r = _cmd(["squeue", "-h", "-j", str(job), "-o", "%T|%N|%r"], timeout=30)
    if r is None:
        return None
    if r.returncode != 0:
        return {} if "invalid job id" in (r.stderr or "").lower() else None
    for line in (r.stdout or "").splitlines():
        if line.strip():
            state, node, reason = (line.split("|") + ["", ""])[:3]
            return {"state": _state(state), "node": node.strip() or None, "reason": reason.strip() or None}
    return {}


def sacct(job):
    """The accounting record of the job (state, exit code, node, times), or None (no accounting, or not yet there)."""
    r = _cmd(["sacct", "-n", "-P", "-X", "-j", str(job), "-o",
              "JobID,State,ExitCode,NodeList,Submit,Start,End,Elapsed,Partition"], timeout=30)
    if r is None or r.returncode != 0:
        return None
    for line in (r.stdout or "").splitlines():
        f = line.split("|")
        if len(f) >= 9 and f[0].strip() == str(job):
            val = [None if x.strip() in ("", "Unknown", "None", "None assigned") else x.strip() for x in f]
            return {"state": _state(val[1]), "exit_code": val[2], "node": val[3], "submit": val[4], "start": val[5],
                    "end": val[6], "elapsed": val[7], "partition": val[8]}
    return None


def scancel(job):
    _cmd(["scancel", str(job)], timeout=30)


def log_tail(folder, n=LOG_TAIL):
    try:
        lines = (Path(folder) / LOG).read_text(errors="replace").splitlines()
    except OSError:
        return ""
    return "\n".join(lines[-n:])


def _read_result(folder):
    try:
        with open(Path(folder) / RESULT, "rb") as fh:
            return pickle.load(fh)
    except Exception as e:  # noqa: BLE001 - a result that cannot be read is the step's failure, said plainly
        return {"ok": False, "error": {"type": type(e).__name__, "message": f"the job's result could not be read ({e})",
                                       "traceback": ""}}


def _remote_exception(out):
    blob = ((out or {}).get("error") or {}).get("pickled")
    if not blob:
        return None
    try:
        return pickle.loads(blob)
    except Exception:  # noqa: BLE001 - an exception class that is not importable here: the text says what happened
        return None


def _sleep(secs, stopped):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if stopped():
            return
        time.sleep(min(0.25, max(0.0, end - time.monotonic())))


# ------------------------------------------------------------------ telling the scientist and the record
def _tell(ws, text):
    """A short status line in the app's live view (ws.live); batch runs have none."""
    live = getattr(ws, "live", None) if ws is not None else None
    if live is None:
        return
    try:
        cur = getattr(live, "current", None)
        live("note", turn=cur.get("turn") if isinstance(cur, dict) else None, text=text)
    except Exception:  # noqa: BLE001 - the live view never stops an analysis
        pass


def _log(ws, **fields):
    """The experiment log (explog.py) when the run has one: submitted, running, and how the job ended."""
    log = getattr(ws, "event_log", None) if ws is not None else None
    if not log:
        return
    try:
        log("compute", **fields)
    except Exception:  # noqa: BLE001 - the log never stops an analysis
        pass


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _elapsed(a, b):
    try:
        t = int(time.mktime(time.strptime(b, "%Y-%m-%dT%H:%M:%S")) - time.mktime(time.strptime(a, "%Y-%m-%dT%H:%M:%S")))
    except (TypeError, ValueError):
        return None
    return f"{t // 3600:02d}:{t % 3600 // 60:02d}:{t % 60:02d}"


def add_record(run_dir, entry):
    """Add one step to <run>/compute.json (written whole, atomically)."""
    p = Path(run_dir) / RECORD
    with _LOCK:
        steps = load_record(run_dir)
        steps.append(json.loads(json.dumps(entry, default=str)))
        tmp = p.with_name(f".{RECORD}.tmp")
        tmp.write_text(json.dumps({"format": 1, "steps": steps}, indent=1))
        os.replace(tmp, p)


def load_record(run_dir):
    """The steps of a run that went to the cluster ([] when none did)."""
    try:
        rec = json.loads((Path(run_dir) / RECORD).read_text())
    except (OSError, json.JSONDecodeError):
        return []
    steps = rec.get("steps") if isinstance(rec, dict) else None
    return list(steps) if isinstance(steps, list) else []


def summary(run_dir):
    """For environment.json: the steps that were computed on the cluster, and where."""
    keep = ("step", "title", "job_id", "partition", "account", "node", "state", "submitted", "started", "ended",
            "elapsed", "resources", "ok")
    steps = [{k: s.get(k) for k in keep if s.get(k) is not None} | (
        {"python": (s.get("worker") or {}).get("python"), "same_python": (s.get("worker") or {}).get("same_python")}
        if s.get("worker") else {}) for s in load_record(run_dir)]
    return {"scheduler": "slurm", "steps": steps} if steps else None


def methods_sentence(run_dir):
    """One sentence for the methods text, only when a step of the run was computed on the cluster."""
    ok = [s for s in load_record(run_dir) if s.get("ok")]
    if not ok:
        return ""
    names = list(dict.fromkeys(s.get("title") or s.get("step") for s in ok))
    nodes = sorted({s["node"] for s in ok if s.get("node")})
    parts = sorted({s["partition"] for s in ok if s.get("partition")})
    where = "; ".join(x for x in (("node " if len(nodes) == 1 else "nodes ") + ", ".join(nodes) if nodes else "",
                                  "partition " + ", ".join(parts) if parts else "") if x)
    same = all((s.get("worker") or {}).get("same_python") for s in ok)
    return (f" The {_join(names)} step{'s' if len(names) > 1 else ''} ran as Slurm batch "
            f"job{'s' if len(ok) > 1 else ''} {_join([str(s.get('job_id')) for s in ok])} on the laboratory's "
            "computing cluster" + (f" ({where})" if where else "")
            + (", with the same Python environment as the rest of the analysis" if same else "")
            + "; where and how each ran is recorded in compute.json.")


def _join(xs):
    xs = list(xs)
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]


# ------------------------------------------------------------------ the job's side
def _resolve(module, qualname):
    obj = importlib.import_module(module)
    for part in qualname.split("."):
        obj = getattr(obj, part)
    return obj


def _worker_info():
    try:
        from . import __version__ as ver
    except Exception:  # noqa: BLE001
        ver = None
    return {"host": platform.node(), "python": platform.python_version(), "executable": sys.executable,
            "benchanalyst": ver, "job_id": os.environ.get("SLURM_JOB_ID"),
            "cpus": os.environ.get("SLURM_CPUS_PER_TASK"), "gpus": os.environ.get("CUDA_VISIBLE_DEVICES")}


def _write_result(folder, out):
    tmp = Path(folder) / f".{RESULT}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        pickle.dump(out, fh, protocol=5)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, Path(folder) / RESULT)     # atomic: the server never reads half a result


def work(folder):
    """Run the pickled call in folder and write its result, or its exception (type, message, traceback), atomically.
    Returns the exit code (1 when the step raised, so Slurm marks the job FAILED)."""
    folder = Path(folder)
    started = _now()
    info = _worker_info()
    try:
        with open(folder / CALL, "rb") as fh:
            call = pickle.load(fh)
        info["same_python"] = call.get("executable") in (None, sys.executable)
        fn = _resolve(call["module"], call["qualname"])
        out = {"ok": True, "value": fn(*call["args"], **call["kwargs"])}
    except Exception as e:  # noqa: BLE001 - every failure goes back to the analysis, which reports it
        out = {"ok": False, "error": _error(e)}
        traceback.print_exc()
    out.update(started=started, ended=_now(), worker=info)
    try:
        _write_result(folder, out)
    except Exception as e:  # noqa: BLE001 - e.g. a result that cannot be pickled
        traceback.print_exc()
        _write_result(folder, {"ok": False, "error": _error(e), "started": started, "ended": _now(), "worker": info})
        return 1
    return 0 if out["ok"] else 1


def _error(e):
    err = {"type": f"{type(e).__module__}.{type(e).__qualname__}", "message": str(e)[:4000],
           "traceback": traceback.format_exc()[-8000:]}
    try:
        err["pickled"] = pickle.dumps(e, protocol=5)
        pickle.loads(err["pickled"])
    except Exception:  # noqa: BLE001 - an exception that does not survive pickling goes back as its text
        err.pop("pickled", None)
    return err


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: python -m benchanalyst.compute <job folder>", file=sys.stderr)
        return 2
    return work(argv[0])


if __name__ == "__main__":
    sys.exit(main())
