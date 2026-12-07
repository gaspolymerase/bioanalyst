"""Versions and history of one analysis (REDESIGN §4.4).

Every change request makes a version: a snapshot of the labels, the pipeline (the recipe), the figure spec and a
pointer to the run folder that holds its results. Undo moves the "current" pointer back to the parent version;
nothing is ever deleted, and run folders are never written here (a version points to a run, it does not copy it).

Where it lives:
    experiment analyses:  <experiment folder>/BenchAnalyst/versions/
    Inbox analyses:       <home>/analyses/<id of the chain's first run>/
Inside:
    current.json             {"current": n}
    history.jsonl            one line per turn: {id, t, words, kind, stage, summary, version, changes, answer}
    versions/<n>/version.json {n, parent, created, run, kind, summary, words, changes: [{stage, label}], stale}
    versions/<n>/labels.json  {sample: {group, replicate, control, units, pair}}
    versions/<n>/pipeline.json {steps, statistics, plan}
    versions/<n>/figure.json  {style, panels} (panels name stored result keys only: figspec.py)
    versions/<n>/panels/      chat panels drawn for this version (SVG, PNG)

Runs of the analysis that no version points to yet (runs made by the agent, regate, Adjust, an older app) get a
version each when the analysis is read (sync), oldest first, with the run's own parent as parent.
"""

import json
import threading
import time
import uuid
from pathlib import Path

_LOCK = threading.RLock()


def _read(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, json.JSONDecodeError):
        return default


def _write(p, obj):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.tmp")
    tmp.write_text(json.dumps(obj, indent=1, default=str))
    tmp.replace(p)


def labels_from_run(run_dir):
    """The labels a run used: the agent's labels.json (Labeling checkpoint), else its recorded conditions mapped to
    the Labeling columns (the first field that splits the samples into groups is the group)."""
    run_dir = Path(run_dir)
    rec = _read(run_dir / "recipe.json", {}) or {}
    measured = measured_samples(run_dir, rec)
    got = _read(run_dir / "labels.json")
    if isinstance(got, dict) and got.get("samples"):
        return _own(got["samples"], measured)
    cond = _own(rec.get("conditions") or {}, measured)
    fields = {}
    for c in cond.values():
        for k, v in (c or {}).items():
            if k not in ("subject", "sample", "animal", "donor", "pair"):
                fields.setdefault(k, set()).add(str(v))
    gfield = next((k for k, v in fields.items() if 1 < len(v) < max(2, len(cond))), None) or next(iter(fields), None)
    out = {}
    for s, c in cond.items():
        c = c or {}
        out[s] = {"group": str(c.get(gfield, "")) if gfield else "", "replicate": "biological", "control": "none",
                  "units": "", "pair": str(c.get("pair") or ""),
                  **({"fields": {k: str(v) for k, v in c.items()}} if c else {})}
    # samples the analysis measured but recorded no conditions for: unlabeled rows to fill in
    units = ""
    for s in sorted(measured - set(out)):
        out[s] = {"group": "", "replicate": "biological", "control": "none", "units": units, "pair": ""}
    return dict(sorted(out.items()))


def measured_samples(run_dir, rec=None):
    """The samples a run measured: its flow operations' samples, else the samples of its reported results (empty
    when it stored none yet)."""
    run_dir = Path(run_dir)
    rec = rec if rec is not None else (_read(run_dir / "recipe.json", {}) or {})
    samples = set()
    for o in ((rec.get("flow") or {}).get("ops") or []):
        samples |= set(o.get("samples") or [])
    if not samples and (run_dir / "artifacts.json").exists():
        try:
            from .figspec import catalog
            for c in catalog(run_dir):
                if c.get("reported"):
                    samples |= set(c["samples"])
        except Exception:  # noqa: BLE001 - an older run: its table is filled in by hand
            pass
        if samples:
            # samples the run reported without a number (an ELISA sample below the lowest standard, "<LLOQ") are
            # measured too: the tables it wrote list them, and their labels must not drop off the Labeling board
            samples |= _table_samples(run_dir)
    return samples


def _table_samples(run_dir):
    """The values of the `sample` column in the tables a run wrote (its outputs), censored rows included."""
    import csv
    meta = _read(Path(run_dir) / "meta.json", {}) or {}
    out = set()
    for name in meta.get("outputs") or []:
        p = Path(run_dir) / name
        if p.suffix.lower() != ".csv" or not p.is_file():
            continue
        try:
            with p.open(newline="") as fh:
                rows = csv.DictReader(fh)
                key = next((f for f in (rows.fieldnames or []) if f.strip().lower() == "sample"), None)
                if key:
                    out |= {r[key].strip() for r in rows if (r.get(key) or "").strip()}
        except (OSError, UnicodeDecodeError, csv.Error):
            continue
    return out


def _own(rows, measured):
    """Only this analysis's samples: rows for samples it did not measure (conditions copied from a sheet that
    describes other experiments too, a sample the model named but no file holds) are left out. When none of the
    names match what was measured (a run that stored no per-sample results yet, other naming), all are kept."""
    if not measured or not rows or not (set(rows) & measured):
        return rows
    return {s: v for s, v in rows.items() if s in measured}


def pipeline_from_run(run_dir):
    from . import methods as methods_mod
    run_dir = Path(run_dir)
    plan = _read(run_dir / "plan.json")
    try:
        steps = methods_mod.steps(run_dir) if (run_dir / "recipe.json").exists() else []
    except Exception:  # noqa: BLE001 - a recipe from an older version
        steps = []
    return {"steps": steps, "plan": plan, "statistics": (plan or {}).get("statistics")}


def figure_from_run(run_dir):
    st = _read(Path(run_dir) / "final_figures" / "style.json")
    return {"style": st or {}, "panels": []}


class Versions:
    def __init__(self, home, library):
        self.home = Path(home)
        self.library = library

    # -------------------------------------------------------------- where an analysis keeps its versions
    def dir_for(self, analysis):
        if analysis.get("experiment"):
            try:
                return self.library.ba_dir(analysis["experiment"]) / "versions"
            except KeyError:
                pass
        root = analysis["key"].split(":", 1)[1]
        return self.home / "analyses" / root

    def _vdir(self, d, n):
        return Path(d) / "versions" / str(n)

    def _all(self, d):
        out = []
        vd = Path(d) / "versions"
        if vd.is_dir():
            for p in vd.iterdir():
                v = _read(p / "version.json")
                if isinstance(v, dict) and "n" in v:
                    out.append(v)
        return sorted(out, key=lambda v: v["n"])

    def current(self, d):
        return (_read(Path(d) / "current.json", {}) or {}).get("current")

    def _set_current(self, d, n):
        _write(Path(d) / "current.json", {"current": n, "t": round(time.time(), 2)})

    # -------------------------------------------------------------- reading
    def sync(self, analysis, run_dir_of, skip=()):
        """Give every run of the analysis a version (oldest first). A run newer than the current version becomes
        current, unless the scientist stopped the edit that made it (stopped.json). run_dir_of(run id) -> the run
        folder; skip: runs an edit in progress will give a version itself. Returns the analysis folder."""
        d = self.dir_for(analysis)
        stopped = set(_read(Path(d) / "stopped.json", []) or [])
        with _LOCK:
            have = self._all(d)
            by_run = {}
            for v in have:
                if v.get("kind") in ("run", "rerun") and v.get("run"):
                    by_run.setdefault(v["run"], v["n"])
            runs = list(reversed(analysis.get("runs") or []))          # oldest first
            made = None
            for rid in runs:
                if rid in by_run or rid in skip:
                    continue
                rd = Path(run_dir_of(rid))
                job = _read(rd / "job.json", {}) or {}
                meta = _read(rd / "meta.json", {}) or {}
                parent_run = job.get("parent")
                parent = None
                if parent_run and parent_run in by_run:
                    # the newest version on that run (a labels or figure change made on it is the real parent)
                    parent = max((v["n"] for v in self._all(d) if v.get("run") == parent_run), default=by_run[parent_run])
                elif made is not None or have:
                    parent = made or (have[-1]["n"] if have else None)
                summary = (job.get("title") or rid) if not parent_run else (
                    "New version without the model: " + "; ".join(_change_words(meta.get("changes") or []))
                    if meta.get("mode") == "regate" else f"New version: {job.get('title') or rid}")
                v = self._new(d, run=rid, kind="run", parent=parent, summary=summary,
                              labels=labels_from_run(rd), pipeline=pipeline_from_run(rd), figure=figure_from_run(rd),
                              created=job.get("started") or rd.stat().st_mtime if rd.exists() else time.time(),
                              changes=[{"stage": "analysis", "label": "Analysis · new run"}] if parent_run else [])
                by_run[rid] = v["n"]
                if rid not in stopped:
                    made = v["n"]
            if made is not None:
                cur = self.current(d)
                curv = next((v for v in self._all(d) if v["n"] == cur), None)
                # the newest run wins unless the scientist moved the pointer to a version after it
                if curv is None or (curv.get("created") or 0) <= (self._get(d, made).get("created") or 0):
                    self._set_current(d, made)
            elif self.current(d) is None and have:
                self._set_current(d, have[-1]["n"])
        return d

    def _get(self, d, n):
        return _read(self._vdir(d, n) / "version.json") or {}

    def get(self, d, n):
        v = self._get(d, n)
        if not v:
            raise KeyError(n)
        vd = self._vdir(d, n)
        return {**v, "labels": _read(vd / "labels.json", {}), "pipeline": _read(vd / "pipeline.json", {}),
                "figure": _read(vd / "figure.json", {"style": {}, "panels": []})}

    def listing(self, d):
        cur = self.current(d)
        vs = self._all(d)
        return {"current": cur, "versions": [{**v, "is_current": v["n"] == cur} for v in vs],
                "can_undo": bool(cur and next((v for v in vs if v["n"] == cur), {}).get("parent"))}

    # -------------------------------------------------------------- writing
    def _new(self, d, *, run, kind, parent, summary, labels, pipeline, figure, changes=(), words=None,
             created=None, stale=None):
        with _LOCK:
            n = max([v["n"] for v in self._all(d)] + [0]) + 1
            vd = self._vdir(d, n)
            vd.mkdir(parents=True, exist_ok=True)
            v = {"n": n, "parent": parent, "created": created or round(time.time(), 2), "run": run, "kind": kind,
                 "summary": summary, "words": words, "changes": list(changes), "stale": stale or []}
            _write(vd / "labels.json", labels or {})
            _write(vd / "pipeline.json", pipeline or {})
            _write(vd / "figure.json", figure or {"style": {}, "panels": []})
            _write(vd / "version.json", v)
            return v

    def new_version(self, d, *, kind, summary, changes, words=None, run=None, labels=None, pipeline=None,
                    figure=None, stale=None, parent=None):
        """A version on top of the current one: what is not given is carried over from it. It becomes current."""
        with _LOCK:
            cur = self.current(d) if parent is None else parent
            base = self.get(d, cur) if cur else {"labels": {}, "pipeline": {}, "figure": {"style": {}, "panels": []},
                                                 "run": run, "stale": []}
            v = self._new(d, run=run or base.get("run"), kind=kind, parent=cur, summary=summary, words=words,
                          labels=labels if labels is not None else base["labels"],
                          pipeline=pipeline if pipeline is not None else base["pipeline"],
                          figure=figure if figure is not None else base["figure"], changes=changes,
                          stale=stale if stale is not None else ([] if run and run != base.get("run")
                                                                 else base.get("stale") or []))
            self._set_current(d, v["n"])
            return v

    def undo(self, d):
        """Move the current pointer to the current version's parent. Returns the new current version number."""
        with _LOCK:
            cur = self.current(d)
            v = self._get(d, cur) if cur else {}
            if not v.get("parent"):
                raise ValueError("nothing to undo: this is the first version")
            self._set_current(d, v["parent"])
            return v["parent"]

    def restore(self, d, n):
        with _LOCK:
            if not self._get(d, n):
                raise KeyError(n)
            self._set_current(d, n)
            return n

    def version_dir(self, d, n):
        return self._vdir(d, n)

    def set_figure(self, d, n, figure):
        """The figure spec of version n, once its chat panels are drawn (their files and legends)."""
        _write(self._vdir(d, n) / "figure.json", figure)

    def mark_stopped(self, d, run_id):
        """A run whose edit the scientist stopped: it gets a version, but never becomes current by itself."""
        got = set(_read(Path(d) / "stopped.json", []) or [])
        got.add(run_id)
        _write(Path(d) / "stopped.json", sorted(got))

    # -------------------------------------------------------------- history of turns
    def add_turn(self, d, **rec):
        rec = {"id": rec.pop("id", None) or uuid.uuid4().hex[:10], "t": round(time.time(), 2), **rec}
        Path(d).mkdir(parents=True, exist_ok=True)
        with _LOCK, open(Path(d) / "history.jsonl", "a") as f:
            f.write(json.dumps(rec, default=str) + "\n")
        return rec

    def update_turn(self, d, turn_id, **fields):
        """Rewrite one turn of history.jsonl (the file only grows otherwise; a turn's result arrives later)."""
        p = Path(d) / "history.jsonl"
        with _LOCK:
            rows = self.history(d)
            for r in rows:
                if r["id"] == turn_id:
                    r.update(fields)
            tmp = p.with_name(".history.jsonl.tmp")
            tmp.write_text("".join(json.dumps(r, default=str) + "\n" for r in rows))
            tmp.replace(p)

    def history(self, d):
        p = Path(d) / "history.jsonl"
        if not p.exists():
            return []
        out = []
        for line in p.read_text().splitlines():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out


def _change_words(changes):
    out = []
    for c in changes:
        if c.get("kind"):
            out.append(c["kind"].replace("_", " "))
        elif c.get("polygon") is not None:
            out.append(f"{c.get('gate')}: new polygon")
        elif "threshold" in c:
            th = c["threshold"]
            out.append(f"{c.get('gate')} {c.get('channel') or ''} cut {th if not isinstance(th, dict) else 'per sample'}")
    return out or ["changed by you"]
