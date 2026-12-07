"""The flow working board: a finished flow analysis's gating as data the app draws, the dry run behind the
threshold-adjusting layout, and the board's plots as paper figure panels.

How the board is drawn (and why). The app draws every board plot itself on a canvas, from a downsampled event array
per sample that it fetches once: the stored (compensated) values of every channel, at most EVENTS_MAX events per
sample, each with its populations as a bit mask. Switching the plot type (dot, pseudocolor, contour, density,
zebra, histogram), the scale, the overlay sample or backgating, and dragging a gate, then redraw within a frame and
never wait for the server. Every number the board shows as a result comes from the server: % of parent, % of total
and counts are the analysis's stored numbers, and the threshold-adjusting layout's numbers come from a dry run of
the regate (preview: the recorded steps run again into a temporary folder with the scientist's change, as
revise.regate runs them, without writing a version). Paper figure panels are drawn here with matplotlib from the
full stored events (render_plot, render_strategy), with the same gates and the stored % labels.

    board(run_dir) -> samples, channels, populations with their gates, stored stats, metrics, tests
    events(run_dir, sample, channels=None) -> {cols, bits}: one sample's events, downsampled
    preview(run_dir, changes) -> before and after of every population %, metric and test (no version)
    render_plot(run_dir, spec, out_dir, style, pid) / render_strategy(...) -> figures.py panel
    add_panel(run_dir, spec) -> stores a board plot as a final-figures panel (final_figures/board_panels.json)
    figure_panels(rd, style, out_dir) -> the board panels, drawn for figures.build
    register(app, job_or_404=...) -> the /api/runs/{jid}/board routes
"""

import copy
import json
import math
import re
import shutil
import tempfile
import threading
import time
from collections import OrderedDict
from pathlib import Path

import numpy as np

from .artifacts import ArtifactStore, clean_id_part
from .assays.flow import ROOT, replay, shape_polygon

EVENTS_MAX = 5000            # events per sample sent to the app (a random, fixed subsample when a file has more)
CACHE_MAX = 6                # rebuilt flow sessions kept in memory (runs)
PREVIEW_CACHE_MAX = 48       # dry-run results kept (the same cut asked twice while dragging back and forth)
PLOT_TYPES = ("dot", "pseudocolor", "contour", "density", "zebra", "histogram")
SCALES = ("gating", "linear", "asinh", "logicle")
BOARD_FILE = "board_panels.json"
PANEL_KINDS = ("flow_plot", "flow_strategy")
# Okabe-Ito ordered from cool to warm: the density colour ramp of pseudocolor and density plots
RAMP = ["#0072B2", "#56B4E9", "#009E73", "#F0E442", "#E69F00", "#D55E00"]
INK = "#1D1D1F"
HILITE = "#D55E00"           # backgated events
OVERLAY = "#E69F00"          # the overlaid sample


class BoardError(ValueError):
    """The board cannot be built for this run; the message says why."""


def _read(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, json.JSONDecodeError):
        return default


def _sig(v, d=4):
    v = float(v)
    return float(f"{v:.{d}g}") if math.isfinite(v) else None


def _fcs_files(data_dir):
    """The FCS files flow_load reads (every .fcs under the data folder, as tools.flow_load lists them)."""
    d = Path(data_dir)
    if not d.is_dir():
        raise BoardError(f"the data folder is not reachable: {d}")
    return sorted(p for p in d.rglob("*") if p.is_file() and not p.name.startswith(".")
                  and p.suffix.lower() == ".fcs")


def is_scatter(pnn):
    return any(k in str(pnn).upper() for k in ("FSC", "SSC", "TIME"))


# ------------------------------------------------------------------ the rebuilt session, cached per run
class Board:
    """A finished run's flow session rebuilt from its recorded operations on its files (as figures.flow_gating_panel
    and revise.gate_summary_for_run rebuild it), with the run's stored numbers beside it."""

    def __init__(self, run_dir):
        self.dir = Path(run_dir)
        self.meta = _read(self.dir / "meta.json", {}) or {}
        self.job = _read(self.dir / "job.json", {}) or {}
        self.recipe = _read(self.dir / "recipe.json", {}) or {}
        self.ops = (self.recipe.get("flow") or {}).get("ops") or []
        if not any(o.get("op") in ("gate", "gate_2d", "combine", "cluster") for o in self.ops):
            raise BoardError("this analysis has no flow gates")
        data = self.meta.get("data_dir") or self.job.get("data_dir")
        if not data:
            raise BoardError("this analysis does not say where its files are")
        tmp = Path(tempfile.mkdtemp(prefix="ba-board-"))
        try:
            self.fs = replay({"ops": self.ops}, _fcs_files(data), ArtifactStore(tmp))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self.store = ArtifactStore.load(self.dir) if (self.dir / "artifacts.json").exists() else None
        self.excluded = dict(self.recipe.get("excluded") or {})
        self.clean = {clean_id_part(s): s for s in self.fs.samples}
        self._logicle = {}

    # -- channels and scales --------------------------------------------------
    def label(self, pnn):
        """A channel as people call it: its stain from the panel (or the file), else the detector."""
        fs = self.fs
        first = next(iter(fs.samples.values()))
        st = fs.panel.get(pnn) or (first.pns[first.pnn.index(pnn)] if pnn in first.pnn else "")
        return st or pnn

    def short(self, pnn):
        lab = self.label(pnn)
        return lab.split()[0] if lab and not is_scatter(pnn) else lab

    def gating(self, pnn):
        t = self.fs.transforms.get(pnn)
        return dict(t) if t else {"kind": "linear"}

    def top(self, pnn):
        i = self.fs.channel_index(pnn)
        return float(max(max(np.max(s.events[:, i]) for s in self.fs.samples.values()), 1.0))

    def scale(self, pnn, name="gating"):
        """The display scale of a channel: its gating scale, or linear, asinh (the stored cofactor, else 150) or
        logicle (flowutils; scatter channels stay linear)."""
        g = self.gating(pnn)
        if name in (None, "", "gating"):
            return g
        if name == "linear" or is_scatter(pnn):
            return {"kind": "linear"}
        if name == "asinh":
            return {"kind": "asinh", "cofactor": float(g.get("cofactor") or 150.0) if g["kind"] == "asinh" else 150.0}
        if name == "logicle":
            return {"kind": "logicle", **self.logicle_params(pnn)}
        raise BoardError(f"scale must be one of {SCALES}")

    def logicle_params(self, pnn):
        if pnn not in self._logicle:
            t = self.top(pnn)
            # W (linear width, decades) shrinks for data that is never negative and spans few decades
            m = 4.5
            w = 0.5 if t > 10000 else 0.25
            self._logicle[pnn] = {"t": round(t, 3), "m": m, "w": w, "a": 0.0}
        return self._logicle[pnn]

    def logicle_knots(self, pnn, n=401):
        """Raw values at evenly spaced logicle display values, for the app to interpolate (it has no logicle)."""
        from flowutils import transforms
        p = self.logicle_params(pnn)
        y = np.linspace(-0.08, 1.04, n)
        x = transforms.logicle_inverse(y.reshape(-1, 1).copy(), [0], t=p["t"], m=p["m"], w=p["w"], a=p["a"])[:, 0]
        return {"x": [_sig(v, 6) for v in x], "y": [round(float(v), 5) for v in y]}

    # -- populations -----------------------------------------------------------
    def children(self):
        kids = {}
        for n, g in self.fs.gates.items():
            kids.setdefault(g["parent"], []).append(n)
        return kids

    def path(self, pop):
        out = []
        while pop and pop != ROOT:
            out.append(pop)
            pop = self.fs.gates[pop]["parent"] if pop in self.fs.gates else None
        return list(reversed(out))

    def _gate_channels(self, name):
        g = self.fs.gates.get(name) or {}
        out = [r["channel"] for r in g.get("rules") or []]
        if g.get("kind") == "2d":
            out += [g["x"], g["y"]]
        if "combine" in g:
            for e in g["combine"]["exclude"]:
                out += self._gate_channels(e) if e in self.fs.gates else []
        return out

    def partner(self, pnn, pop=None):
        """The y channel shown with a one-channel gate: side scatter when there is one, else a channel the gates
        next to it or inside it use, else the next channel in the file that no gate above it used."""
        chans = [c for c in self.fs.channels if "TIME" not in c.upper()]
        if not is_scatter(pnn):
            ssc = [c for c in chans if "SSC" in c.upper()]
            if ssc:
                return next((c for c in ssc if c.upper().endswith("-A")), ssc[0])
        if pop in self.fs.gates:
            parent = self.fs.gates[pop]["parent"]
            near = [c for c in self.children().get(parent, []) if c != pop]
            stack, inside = list(self.children().get(pop, [])), []
            while stack:
                c = stack.pop(0)
                inside.append(c)
                stack += self.children().get(c, [])
            for n in near + inside:
                for c in self._gate_channels(n):
                    if c != pnn and c in chans:
                        return c
            above = {c for a in self.path(parent) for c in self._gate_channels(a)}
        else:
            above = set()
        i = chans.index(pnn) if pnn in chans else -1
        order = chans[i + 1:] + chans[:max(i, 0)]
        return next((c for c in order if c != pnn and c not in above), next((c for c in order if c != pnn), pnn))

    def describe(self, name):
        """How a population is gated and drawn: {kind, rules|polygon, x, y, like, inverse, words}."""
        if name == ROOT:
            return {"name": ROOT, "parent": None, "kind": "root", "words": "all events"}
        g = self.fs.gates[name]
        d = {"name": name, "parent": g["parent"]}
        if g.get("kind") == "2d":
            d.update({"kind": "2d", "x": g["x"], "y": g["y"], "shape": g["shape"],
                      "polygons": {s: v for s, v in g.get("polygons", {}).items()},
                      "words": f"{self.short(g['x'])} × {self.short(g['y'])}"})
            return d
        if g.get("rules"):
            rules = [{"channel": r["channel"], "op": r["op"]} for r in g["rules"]]
            x = rules[0]["channel"]
            y = rules[1]["channel"] if len(rules) > 1 and rules[1]["channel"] != x else self.partner(x, name)
            th = {s: {ch: v for ch, v in t.items()} for s, t in g.get("thresholds", {}).items()}
            words = " ".join(f"{self.short(r['channel'])}{'⁺' if r['op'] == '>' else '⁻'}" for r in rules)
            d.update({"kind": "threshold", "rules": rules, "thresholds": th, "x": x, "y": y, "words": words,
                      "cut_density": g.get("cut_density", {})})
            return d
        if "combine" in g:
            inc, exc = g["combine"]["include"], g["combine"]["exclude"]
            d.update({"kind": "combine", "include": inc, "exclude": exc,
                      "words": "+".join(inc).replace(ROOT, "all") + (" − " + "+".join(exc) if exc else "")})
            like = exc[0] if len(exc) == 1 and exc[0] in self.fs.gates else None
            if like:
                lg = self.describe(like)
                if lg["kind"] in ("threshold", "2d"):
                    d.update({"like": like, "inverse": True, "x": lg["x"], "y": lg["y"]})
            return d
        d.update({"kind": "cluster", "words": "cluster", **({"cluster": g["cluster"]} if "cluster" in g else {})})
        return d

    # -- stored numbers ----------------------------------------------------------
    def stored(self, aid):
        a = self.store.get(aid) if self.store is not None else None
        return float(a.value) if a is not None and a.kind == "number" and a.value is not None else None

    def pop_stats(self, pop, s):
        """count, % of parent, % of total of a population in a sample: the stored numbers, else from the events."""
        fs, smp = self.fs, self.fs.samples[s]
        if pop == ROOT:
            return {"count": smp.n, "pct_parent": 100.0, "pct_total": 100.0, "stored": False}
        if pop not in fs.pops[s]:
            return None
        base = f"flow/{clean_id_part(s)}/{clean_id_part(pop)}"
        n, pp, pt = self.stored(base + "/count"), self.stored(base + "/pct_of_parent"), self.stored(base + "/pct_of_total")
        stored = n is not None and pp is not None
        if not stored:
            m = fs.pops[s][pop]
            par = fs.pops[s][fs.gates[pop]["parent"]]
            n = int(m.sum())
            pp = 100 * n / max(int(par.sum()), 1)
            pt = 100 * n / smp.n
        return {"count": int(round(n)), "pct_parent": pp, "pct_total": pt if pt is not None else 100 * n / smp.n,
                "stored": stored}


_LOCK = threading.Lock()
_CACHE: "OrderedDict[tuple, Board]" = OrderedDict()
_PREVIEWS: "OrderedDict[tuple, dict]" = OrderedDict()


def _stamp(run_dir):
    run_dir = Path(run_dir)
    return tuple(round((run_dir / f).stat().st_mtime, 3) if (run_dir / f).exists() else 0
                 for f in ("recipe.json", "artifacts.json"))


def session(run_dir) -> Board:
    key = (str(Path(run_dir).resolve()), _stamp(run_dir))
    with _LOCK:
        b = _CACHE.get(key)
        if b is not None:
            _CACHE.move_to_end(key)
            return b
    b = Board(run_dir)
    with _LOCK:
        _CACHE[key] = b
        while len(_CACHE) > CACHE_MAX:
            _CACHE.popitem(last=False)
    return b


# ------------------------------------------------------------------ the board payload
def _colors(run_dir, samples):
    try:
        from .figspec import sample_colors
        c = sample_colors(run_dir)
        return c["colors"], c.get("groups") or {}, c.get("series") or {}, c.get("order") or []
    except Exception:  # noqa: BLE001 - colours are not worth failing the board
        from .figures import PALETTES
        pal = PALETTES["colorblind"]
        return {s: pal[i % len(pal)] for i, s in enumerate(samples)}, {}, {}, []


def board(run_dir):
    b = session(run_dir)
    fs = b.fs
    samples = list(fs.samples)
    colors, groups, series, order = _colors(run_dir, samples)
    pops = [ROOT, *fs.gates]
    desc = {p: b.describe(p) for p in pops}
    kids = b.children()
    depth = {ROOT: 0}
    for p in pops[1:]:
        depth[p] = len(b.path(p))
    stats, mfi = {}, {}
    fl = [c for c in fs.channels if "TIME" not in c.upper()]
    for p in pops:
        stats[p], mfi[p] = {}, {}
        for s in samples:
            st = b.pop_stats(p, s)
            if st is None:
                continue
            stats[p][s] = {k: (round(v, 3) if isinstance(v, float) else v) for k, v in st.items()}
            m = fs.pops[s][p]
            if m.any():
                mfi[p][s] = {c: _sig(np.median(fs.samples[s].events[m, fs.channel_index(c)])) for c in fl}
    metrics = []
    for o in b.ops:
        if o.get("op") == "metric":
            vals = {s: b.stored(f"flow/metric/{clean_id_part(o['name'])}/{clean_id_part(s)}") for s in samples}
            metrics.append({"name": o["name"], "numerator": o["numerator"], "denominator": o["denominator"],
                            "values": {s: v for s, v in vals.items() if v is not None}})
    chans = []
    for c in fs.channels:
        sc = b.gating(c)
        ch = {"pnn": c, "label": b.label(c), "short": b.short(c), "scatter": is_scatter(c), "gating": sc,
              "top": b.top(c), "time": "TIME" in c.upper()}
        if not is_scatter(c):
            try:
                ch["logicle"] = {**b.logicle_params(c), **b.logicle_knots(c)}
            except Exception:  # noqa: BLE001 - without flowutils the app offers asinh instead
                pass
        chans.append(ch)
    return {
        "run": b.dir.name, "title": b.job.get("title"),
        "samples": [{"name": s, "events": fs.samples[s].n, "color": colors.get(s), "group": groups.get(s),
                     "excluded": b.excluded.get(s), "compensated": s in fs.compensation} for s in samples],
        "groups": [{"name": g, "color": series.get(g)} for g in order] if groups else [],
        "channels": chans,
        "populations": [{**desc[p], "depth": depth[p], "children": kids.get(p, []),
                         "label": "All events" if p == ROOT else p} for p in pops],
        "stats": stats, "mfi": mfi, "metrics": metrics, "tests": tests_of(b),
        "events_max": EVENTS_MAX,
        "figure_panels": [{"id": p["id"], "kind": p["kind"], "title": p.get("title")} for p in load_panels(b.dir)],
    }


def tests_of(b, store=None):
    """The analysis's group comparisons (compare_groups): name, test, p, group means and n."""
    store = store or b.store
    if store is None:
        return []
    out = {}
    for aid, a in store.items.items():
        m = re.match(r"^stats/([^/]+)/(p|test|mean/([^/]+)|n/([^/]+))$", aid)
        if not m:
            continue
        t = out.setdefault(m.group(1), {"name": m.group(1), "means": {}, "n": {}, "p": None, "test": None})
        if m.group(2) == "p":
            t["p"] = float(a.value) if a.value is not None else None
            t["value_id"] = (a.provenance or {}).get("value_id")
            t["group_field"] = (a.provenance or {}).get("group_field")
        elif m.group(2) == "test":
            t["test"] = a.value
            t["value_id"] = t.get("value_id") or (a.provenance or {}).get("value_id")
        elif m.group(3):
            t["means"][m.group(3)] = float(a.value) if a.value is not None else None
        elif m.group(4):
            t["n"][m.group(4)] = int(a.value) if a.value is not None else None
    return list(out.values())


def events(run_dir, sample, channels=None, max_n=EVENTS_MAX, seed=0):
    """One sample's events for the app: stored (compensated) values, a fixed random subsample when the file has more
    than max_n, and each event's populations as bits (bit i = populations[i] of the board payload)."""
    b = session(run_dir)
    fs = b.fs
    if sample not in fs.samples:
        raise BoardError(f"no sample {sample!r}; samples are {list(fs.samples)}")
    smp = fs.samples[sample]
    n = smp.n
    k = int(min(max(int(max_n), 100), 50000))
    idx = np.sort(np.random.default_rng(seed).choice(n, k, replace=False)) if n > k else np.arange(n)
    chans = [c for c in (channels or fs.channels) if c in fs.channels] or list(fs.channels)
    cols = {c: [_sig(v) for v in smp.events[idx, fs.channel_index(c)]] for c in chans}
    pops = [ROOT, *fs.gates][:52]                  # JavaScript integers are exact to 2^53
    bits = np.zeros(len(idx), dtype=np.int64)
    for i, p in enumerate(pops):
        m = fs.pops[sample].get(p)
        if m is not None:
            bits |= (m[idx].astype(np.int64) << i)
    return {"sample": sample, "n_total": int(n), "n_shown": int(len(idx)), "channels": chans, "cols": cols,
            "populations": pops, "bits": bits.tolist()}


# ------------------------------------------------------------------ the dry run (threshold-adjusting layout)
def _numbers(store, clean, names=()):
    """{populations: {pop: {sample: {pct, count}}}, metrics: {name: {sample: v}}} from an artifact store. clean: the
    samples by their artifact-ID form; names: population names (IDs carry them through clean_id_part)."""
    pops, metrics = {}, {}
    by_id = {clean_id_part(n): n for n in names}
    for aid, a in store.items.items():
        if a.kind != "number":
            continue
        m = re.match(r"^flow/([^/]+)/([^/]+)/(pct_of_parent|count|pct_of_total)$", aid)
        if m and m.group(1) in clean and m.group(1) != "metric":
            pop = by_id.get(m.group(2), m.group(2))
            pops.setdefault(pop, {}).setdefault(clean[m.group(1)], {})[m.group(3)] = a.value
            continue
        m = re.match(r"^flow/metric/([^/]+)/([^/]+)$", aid)
        if m and m.group(2) in clean:
            metrics.setdefault(m.group(1), {})[clean[m.group(2)]] = a.value
    return pops, metrics


def _clean_val(v):
    return None if v is None or (isinstance(v, float) and not math.isfinite(v)) else float(f"{float(v):.10g}")


def preview(run_dir, changes):
    """What a regate with these changes would give, without making a version: the recorded steps are run again into
    a temporary folder (revise.preview, the same replay regate does). Returns every population's % of parent, every
    metric and every test before (the stored numbers) and after."""
    from . import revise
    run_dir = Path(run_dir)
    if not changes:
        raise BoardError("no change to preview")
    key = (str(run_dir.resolve()), _stamp(run_dir), json.dumps(changes, sort_keys=True, default=str))
    with _LOCK:
        if key in _PREVIEWS:
            _PREVIEWS.move_to_end(key)
            return copy.deepcopy(_PREVIEWS[key])
    b = session(run_dir)
    t0 = time.time()
    tmp = Path(tempfile.mkdtemp(prefix="ba-preview-"))
    try:
        ws, errors = revise.preview(run_dir, tmp, changes)
        after_pops, after_metrics = _numbers(ws.store, b.clean, b.fs.gates)
        after_tests = tests_of(b, ws.store)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    before_pops, before_metrics = _numbers(b.store, b.clean, b.fs.gates) if b.store is not None else ({}, {})
    before_tests = {t["name"]: t for t in tests_of(b)}
    pops = {}
    for p in sorted(set(before_pops) | set(after_pops)):
        pops[p] = {}
        for s in b.fs.samples:
            bv, av = (before_pops.get(p) or {}).get(s) or {}, (after_pops.get(p) or {}).get(s) or {}
            if bv or av:
                pops[p][s] = {"before": _clean_val(bv.get("pct_of_parent")), "after": _clean_val(av.get("pct_of_parent")),
                              "count_before": _clean_val(bv.get("count")), "count_after": _clean_val(av.get("count")),
                              "total_before": _clean_val(bv.get("pct_of_total")),
                              "total_after": _clean_val(av.get("pct_of_total"))}
    metrics = {}
    for name in sorted(set(before_metrics) | set(after_metrics)):
        metrics[name] = {s: {"before": _clean_val((before_metrics.get(name) or {}).get(s)),
                             "after": _clean_val((after_metrics.get(name) or {}).get(s))}
                         for s in b.fs.samples if s in (before_metrics.get(name) or {}) or s in (after_metrics.get(name) or {})}
    tests = []
    for t in after_tests:
        bt = before_tests.get(t["name"], {})
        tests.append({"name": t["name"], "test": t.get("test"), "value_id": t.get("value_id"),
                      "before": _clean_val(bt.get("p")), "after": _clean_val(t.get("p")),
                      "means_before": bt.get("means") or {}, "means_after": t.get("means") or {}, "n": t.get("n") or {}})
    for name, bt in before_tests.items():
        if not any(t["name"] == name for t in tests):
            tests.append({"name": name, "test": bt.get("test"), "before": _clean_val(bt.get("p")), "after": None,
                          "means_before": bt.get("means") or {}, "means_after": {}, "n": bt.get("n") or {}})
    out = {"populations": pops, "metrics": metrics, "tests": tests, "errors": errors,
           "excluded": dict(b.excluded), "elapsed_s": round(time.time() - t0, 3), "changes": changes}
    with _LOCK:
        _PREVIEWS[key] = copy.deepcopy(out)
        while len(_PREVIEWS) > PREVIEW_CACHE_MAX:
            _PREVIEWS.popitem(last=False)
    return out


def preview_review(run_dir, responses, limit=14):
    """The dry run for "Adjust…" on any assay (plate cut-offs, positivity thresholds, ...): the review answers become
    change dicts as revise.changes_from_review makes them, the recorded steps run again into a temporary folder, and
    the numbers the report cites (then every test's p) are returned before and after."""
    from . import revise
    run_dir = Path(run_dir)
    changes = []
    for r in responses or []:
        changes += revise.changes_from_review(r.get("kind"), {k: v for k, v in r.items() if k != "kind"})
    if not changes:
        raise BoardError("nothing changed")
    t0 = time.time()
    before = ArtifactStore.load(run_dir)
    tmp = Path(tempfile.mkdtemp(prefix="ba-preview-"))
    try:
        ws, errors = revise.preview(run_dir, tmp, changes)
        after = {aid: a for aid, a in ws.store.items.items() if a.kind in ("number", "text")}
        ren = getattr(ws, "replay_id_renames", None) or {}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    raw = ""
    try:
        from .web import raw_report
        raw = raw_report(run_dir) or ""
    except Exception:  # noqa: BLE001 - without the report, the tests and changed numbers are listed
        pass
    cited = list(dict.fromkeys(re.findall(r"\[\[([^\]]+)\]\]", raw)))
    keys = cited + sorted(k for k in after if re.match(r"^stats/[^/]+/p$", k) and k not in cited)
    rows, changed = [], 0
    for k in set(before.items) | set(after):
        a, b = before.items.get(k), after.get(k)
        if a is not None and b is not None and a.kind == "number" and a.value != b.value:
            changed += 1
    for k in keys:
        a, b = before.items.get(k), after.get("/".join(ren.get(x, x) for x in k.split("/")) if ren else k)
        if a is None and b is None:
            continue
        va, vb = (x.value if x is not None else None for x in (a, b))
        rows.append({"id": k, "label": (a or b).label, "unit": (a or b).unit,
                     "before": _clean_val(va) if isinstance(va, float) else va,
                     "after": _clean_val(vb) if isinstance(vb, float) else vb, "changed": va != vb})
    rows.sort(key=lambda r: not r["changed"])
    return {"rows": rows[:limit], "more": max(0, len(rows) - limit), "changed": changed, "changes": changes,
            "errors": errors, "elapsed_s": round(time.time() - t0, 3)}


# ------------------------------------------------------------------ scales and geometry (shared with the app)
def forward(sc, x):
    """Raw (stored) values on a display scale."""
    x = np.asarray(x, float)
    k = sc.get("kind", "linear")
    if k == "asinh":
        return np.arcsinh(x / float(sc.get("cofactor") or 150.0))
    if k == "log10":
        return np.log10(np.clip(x, 1, None))
    if k == "logicle":
        from flowutils import transforms
        return transforms.logicle(x.reshape(-1, 1).copy(), [0], t=sc["t"], m=sc["m"], w=sc["w"], a=sc["a"])[:, 0]
    return x


def inverse(sc, y):
    """Values on a scale back to raw (stored) values."""
    y = np.asarray(y, float)
    k = sc.get("kind", "linear")
    if k == "asinh":
        return float(sc.get("cofactor") or 150.0) * np.sinh(y)
    if k == "log10":
        return np.power(10.0, y)
    if k == "logicle":
        from flowutils import transforms
        return transforms.logicle_inverse(y.reshape(-1, 1).copy(), [0], t=sc["t"], m=sc["m"], w=sc["w"], a=sc["a"])[:, 0]
    return y


def _same(a, b):
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def gate_to_display(b, pnn, values, sc):
    """Gating-scale values of a channel (cuts, vertices) on a display scale."""
    g = b.gating(pnn)
    if _same(g, sc):
        return np.asarray(values, float)
    return forward(sc, inverse(g, values))


def densify(poly, k=16):
    """A polygon's outline with k points per edge (straight on the gating scale, curved on another)."""
    p = np.asarray(poly, float)
    out = []
    for i in range(len(p)):
        a, c = p[i], p[(i + 1) % len(p)]
        for t in np.linspace(0, 1, k, endpoint=False):
            out.append(a + t * (c - a))
    return np.asarray(out)


def region(b, pop, sample, x, y, sx, sy):
    """A population's gate on these axes (display scale): {"kind": "rect", "x0", "x1", "y0", "y1" (None = open),
    "lines": [...]}, {"kind": "poly", "points"} or None when the gate is not on these axes. inverse: drawn outside."""
    d = b.describe(pop)
    inv = False
    if d["kind"] == "combine" and d.get("like"):
        d, inv = b.describe(d["like"]), True
    if d["kind"] == "2d":
        poly = d["polygons"].get(sample)
        if not poly:
            return None
        P = np.asarray(poly, float)
        if d["x"] == x and d["y"] == y:
            gx, gy = P[:, 0], P[:, 1]
        elif d["x"] == y and d["y"] == x:
            gx, gy = P[:, 1], P[:, 0]
        else:
            return None
        Q = densify(np.column_stack([gx, gy])) if not (_same(b.gating(x), sx) and _same(b.gating(y), sy)) else \
            np.column_stack([gx, gy])
        px = gate_to_display(b, x, Q[:, 0], sx)
        py = gate_to_display(b, y, Q[:, 1], sy)
        return {"kind": "poly", "points": np.column_stack([px, py]).tolist(), "inverse": inv}
    if d["kind"] == "threshold":
        th = d["thresholds"].get(sample) or {}
        r = {"kind": "rect", "x0": None, "x1": None, "y0": None, "y1": None, "lines": [], "inverse": inv}
        hit = False
        for ru in d["rules"]:
            c, v = ru["channel"], th.get(ru["channel"])
            if v is None:
                continue
            for axis, ch, sc in (("x", x, sx), ("y", y, sy)):
                if c == ch:
                    dv = float(gate_to_display(b, c, [v], sc)[0])
                    if ru["op"] == ">":
                        r[axis + "0"] = dv
                    else:
                        r[axis + "1"] = dv
                    r["lines"].append({"axis": axis, "at": dv, "channel": c})
                    hit = True
                    break
        return r if hit else None
    return None


def axis_range(vals, extra=()):
    v = np.asarray(vals, float)
    v = v[np.isfinite(v)]
    if not len(v):
        return [0.0, 1.0]
    lo, hi = np.percentile(v, [0.2, 99.8])
    ex = [e for e in extra if e is not None and np.isfinite(e)]
    if ex:
        lo, hi = min(lo, min(ex)), max(hi, max(ex))
    if hi <= lo:
        hi = lo + 1
    pad = 0.04 * (hi - lo)
    return [float(lo - pad), float(hi + pad)]


def density_grid(x, y, xr, yr, bins=96, smooth=1.6):
    from scipy import ndimage
    h, _, _ = np.histogram2d(x, y, bins=bins, range=[xr, yr])
    return ndimage.gaussian_filter(h, smooth)


def prob_levels(D, fracs=(0.95, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2, 0.1)):
    """Equal-probability contour levels: the density above which a fraction of the events lies (outermost first)."""
    flat = np.sort(D.ravel())[::-1]
    cum = np.cumsum(flat) / max(flat.sum(), 1e-12)
    out = []
    for f in fracs:
        i = min(int(np.searchsorted(cum, f)), len(flat) - 1)
        out.append(float(flat[i]))
    return sorted(set(v for v in out if v > 0))


# ------------------------------------------------------------------ paper figure panels (matplotlib)
def _ramp():
    from matplotlib.colors import LinearSegmentedColormap
    return LinearSegmentedColormap.from_list("ba_ramp", RAMP)


def _pct_text(name, pct):
    return f"{name} {pct:.1f}%" if pct is not None else name


def _plot_spec(b, spec):
    """A plot spec with its defaults filled in from the population's gate."""
    s = dict(spec or {})
    pop = s.get("population") or next(iter(b.fs.gates))
    if pop not in b.fs.gates:
        raise BoardError(f"no population {pop!r}")
    s["population"] = pop
    d = b.describe(pop)
    s["type"] = s.get("type") or "pseudocolor"
    if s["type"] not in PLOT_TYPES:
        raise BoardError(f"plot type must be one of {PLOT_TYPES}")
    s["x"] = s.get("x") or d.get("x") or b.fs.channels[0]
    s["y"] = s.get("y") or d.get("y") or b.partner(s["x"])
    for k in ("x", "y"):
        s[k] = b.fs.channels[b.fs.channel_index(s[k])]
    samples = [x for x in b.fs.samples if x not in b.excluded] or list(b.fs.samples)
    s["sample"] = s.get("sample") or samples[0]
    if s["sample"] not in b.fs.samples:
        raise BoardError(f"no sample {s['sample']!r}")
    s["scale"] = s.get("scale") or "gating"
    if s["scale"] not in SCALES:
        raise BoardError(f"scale must be one of {SCALES}")
    return s


def draw_plot(ax, b, spec, style, small=False):
    """One board plot on a matplotlib axes: the population's parent events on x/y (or a histogram of x), the gates
    of the parent's children drawn on these axes with their stored % of parent, the selected one emphasised.
    Returns the labels written (population, text) for the legend."""
    s = _plot_spec(b, spec)
    fs, pop, smp = b.fs, s["population"], s["sample"]
    parent = fs.gates[pop]["parent"]
    ix, iy = fs.channel_index(s["x"]), fs.channel_index(s["y"])
    sx, sy = b.scale(s["x"], s["scale"]), b.scale(s["y"], s["scale"])
    mask = fs.pops[smp][parent]
    ev = fs.samples[smp].events
    X = forward(sx, ev[mask, ix])
    Y = forward(sy, ev[mask, iy])
    fsz = max(6.0, float(style.get("font_size") or 8) - (1 if small else 0))
    siblings = [c for c in b.children().get(parent, []) if smp in fs.pops and c in fs.pops[smp]]
    regs = {c: region(b, c, smp, s["x"], s["y"], sx, sy) for c in siblings}
    extra_x = [v for r in regs.values() if r for v in ([r.get("x0"), r.get("x1")] if r["kind"] == "rect" else
                                                       [p[0] for p in r["points"]])]
    extra_y = [v for r in regs.values() if r for v in ([r.get("y0"), r.get("y1")] if r["kind"] == "rect" else
                                                       [p[1] for p in r["points"]])]
    xr = axis_range(X, extra_x)
    labels = []
    if s["type"] == "histogram":
        lines = _draw_hist(ax, b, s, parent, ix, sx, xr)
        for c in siblings:
            r = regs.get(c)
            if not r or r["kind"] != "rect":
                continue
            st = b.pop_stats(c, smp) or {}
            on = c == pop
            xs = [ln for ln in r["lines"] if ln["axis"] == "x"]
            if not xs:
                continue
            for ln in xs:
                ax.axvline(ln["at"], color=INK, lw=1.1 if on else 0.6, ls="-" if on else "--", gid=f"gate-{c}")
            lo = r["x0"] if r["x0"] is not None else xr[0]
            hi = r["x1"] if r["x1"] is not None else xr[1]
            if r.get("inverse"):                 # the outside of the excluded gate
                lo, hi = (xr[0], r["x0"]) if r["x0"] is not None else (r["x1"], xr[1])
            if on:
                ax.axvspan(lo, hi, color=RAMP[0], alpha=0.07, lw=0)
            lx, ha = _label_x(lo, hi, xr, r["x0"] is None, r["x1"] is None)
            ax.text(lx, 0.97, _pct_text(c, st.get("pct_parent")), transform=ax.get_xaxis_transform(),
                    ha=ha, va="top", fontsize=fsz, color="white" if on else INK, fontweight="bold" if on else None,
                    bbox={"boxstyle": "round,pad=0.25", "fc": INK if on else "white", "ec": INK, "lw": 0.5})
            labels.append((c, st.get("pct_parent")))
        ax.set_xlim(*xr)
        _set_ticks(ax, "x", sx, xr)
        ax.set_xlabel(_axis_label(b, s["x"], sx), fontsize=fsz)
        ax.set_ylabel("% of max", fontsize=fsz)
        if len(lines) > 1 and not small:
            ax.legend(fontsize=fsz - 1, loc="upper left", frameon=False)
        return labels
    yr = axis_range(Y, extra_y)
    _draw_events(ax, "light" if s.get("highlight") else s["type"], X, Y, xr, yr, small)
    if s.get("overlay") and s["overlay"] in fs.samples and s["overlay"] != smp:
        om = fs.pops[s["overlay"]].get(parent)
        if om is not None:
            oe = fs.samples[s["overlay"]].events
            ax.scatter(forward(sx, oe[om, ix]), forward(sy, oe[om, iy]), s=0.6, color=OVERLAY, alpha=0.35, lw=0,
                       rasterized=True, label=s["overlay"])
    if s.get("highlight") and s["highlight"] in fs.pops[smp]:
        hm = fs.pops[smp][s["highlight"]] & mask
        ax.scatter(forward(sx, ev[hm, ix]), forward(sy, ev[hm, iy]), s=0.8, color=HILITE, alpha=0.7, lw=0,
                   rasterized=True, label=f"{s['highlight']} (backgated)")
    from matplotlib.patches import Polygon, Rectangle
    for c in siblings:
        r = regs.get(c)
        if not r:
            continue
        on = c == pop
        st = b.pop_stats(c, smp) or {}
        lw = 1.2 if on else 0.6
        ha = "center"
        if r["kind"] == "poly":
            P = np.asarray(r["points"], float)
            ax.add_patch(Polygon(P, closed=True, fill=False, ec=INK, lw=lw, ls="-" if on else "--", gid=f"gate-{c}"))
            lx, ly = float(np.mean(P[:, 0])), float(np.max(P[:, 1]))
        else:
            x0 = r["x0"] if r["x0"] is not None else xr[0]
            x1 = r["x1"] if r["x1"] is not None else xr[1]
            y0 = r["y0"] if r["y0"] is not None else yr[0]
            y1 = r["y1"] if r["y1"] is not None else yr[1]
            open_l, open_r = r["x0"] is None, r["x1"] is None
            if r.get("inverse"):
                for ln in r["lines"]:
                    (ax.axvline if ln["axis"] == "x" else ax.axhline)(ln["at"], color=INK, lw=lw, gid=f"gate-{c}")
                # the outside of the excluded gate: label it on the other side of the cut
                if r["x0"] is not None:
                    x0, x1, open_l, open_r = xr[0], r["x0"], True, False
                elif r["x1"] is not None:
                    x0, x1, open_l, open_r = r["x1"], xr[1], False, True
            else:
                ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, fill=False, ec=INK, lw=lw, ls="-" if on else "--",
                                       gid=f"gate-{c}"))
            lx, ha = _label_x(x0, x1, xr, open_l, open_r)
            ly = y1
        ly = min(ly, yr[1] - 0.02 * (yr[1] - yr[0]))
        ax.text(lx, ly, _pct_text(c, st.get("pct_parent")), ha=ha, va="top", fontsize=fsz,
                color="white" if on else INK, fontweight="bold" if on else None, clip_on=True,
                bbox={"boxstyle": "round,pad=0.25", "fc": INK if on else "white", "ec": INK, "lw": 0.5})
        labels.append((c, st.get("pct_parent")))
    ax.set_xlim(*xr)
    ax.set_ylim(*yr)
    _set_ticks(ax, "x", sx, xr)
    _set_ticks(ax, "y", sy, yr)
    ax.set_xlabel(_axis_label(b, s["x"], sx), fontsize=fsz)
    ax.set_ylabel(_axis_label(b, s["y"], sy), fontsize=fsz)
    return labels


def decade_ticks(sc, rng):
    """Tick positions (display scale) and labels for an axis: raw decades (0, 10², 10³, ...) on asinh, log and
    logicle scales, thousands as 'k' on a wide linear scale, plain numbers otherwise."""
    lo, hi = rng
    k = sc.get("kind", "linear")
    if k in ("asinh", "logicle", "log10"):
        # zero first, then the positive decades, then the negative ones: a tick is kept when it is clear of the others
        raws = [0.0] + [10.0 ** e for e in range(1, 8)] + [-(10.0 ** e) for e in range(1, 8)]
        keep = []
        for r in raws:
            if k == "log10" and r <= 0:
                continue
            v = float(forward(sc, [r])[0])
            if lo <= v <= hi and all(abs(v - u) > 0.09 * (hi - lo) for u, _ in keep):
                e = int(round(math.log10(abs(r)))) if r else 0
                keep.append((v, "0" if r == 0 else rf"${'-' if r < 0 else ''}10^{{{e}}}$"))
        return sorted(keep)
    step = 10 ** math.floor(math.log10(max(hi - lo, 1e-12) / 4))
    for m in (1, 2, 2.5, 5, 10):
        if (hi - lo) / (step * m) <= 5:
            step *= m
            break
    vals = np.arange(math.ceil(lo / step) * step, hi + step * 1e-9, step)
    big = max(abs(lo), abs(hi)) >= 10000
    return [(float(v), f"{v / 1000:g}k" if big and v else f"{v:g}") for v in vals]


def _set_ticks(ax, which, sc, rng):
    t = decade_ticks(sc, rng)
    if not t:
        return
    (ax.set_xticks if which == "x" else ax.set_yticks)([v for v, _ in t], [s for _, s in t])


def _axis_label(b, pnn, sc):
    k = sc.get("kind", "linear")
    name = {"asinh": "asinh", "log10": "log", "logicle": "logicle", "linear": "linear"}.get(k, k)
    return f"{b.label(pnn)} ({name})"


def _draw_events(ax, kind, X, Y, xr, yr, small=False):
    if not len(X):
        return
    ms = 0.5 if small else 0.9
    if kind in ("dot", "light"):
        ax.scatter(X, Y, s=ms, color="#48484A" if kind == "dot" else "#B8B8BD", lw=0, alpha=0.6, rasterized=True)
        return
    D = density_grid(X, Y, xr, yr, bins=96 if len(X) > 20000 else 64, smooth=1.6 if len(X) > 20000 else 1.8)
    if kind == "pseudocolor":
        bx = np.clip(((X - xr[0]) / (xr[1] - xr[0]) * D.shape[0]).astype(int), 0, D.shape[0] - 1)
        by = np.clip(((Y - yr[0]) / (yr[1] - yr[0]) * D.shape[1]).astype(int), 0, D.shape[1] - 1)
        z = D[bx, by]
        o = np.argsort(z)
        ax.scatter(X[o], Y[o], c=z[o], cmap=_ramp(), s=ms, lw=0, rasterized=True)
        return
    xe = np.linspace(xr[0], xr[1], D.shape[0] + 1)
    ye = np.linspace(yr[0], yr[1], D.shape[1] + 1)
    xc, yc = (xe[:-1] + xe[1:]) / 2, (ye[:-1] + ye[1:]) / 2
    if kind == "density":
        Z = np.ma.masked_less_equal(D.T, D.max() * 0.002)
        ax.pcolormesh(xe, ye, np.log1p(Z / max(D.max(), 1e-12) * 1000), cmap=_ramp(), shading="flat", rasterized=True)
        return
    lev = prob_levels(D)
    if len(lev) < 2:
        ax.scatter(X, Y, s=ms, color="#48484A", lw=0, rasterized=True)
        return
    if kind == "zebra":
        fills = ["#D2D2D7" if i % 2 else "#8E8E93" for i in range(len(lev))]
        ax.contourf(xc, yc, D.T, levels=lev + [D.max() * 1.01], colors=fills, alpha=0.55)
    ax.contour(xc, yc, D.T, levels=lev, colors=INK, linewidths=0.45)
    # outliers: events outside the outermost (95%) contour, as dots
    bx = np.clip(((X - xr[0]) / (xr[1] - xr[0]) * D.shape[0]).astype(int), 0, D.shape[0] - 1)
    by = np.clip(((Y - yr[0]) / (yr[1] - yr[0]) * D.shape[1]).astype(int), 0, D.shape[1] - 1)
    out = D[bx, by] < lev[0]
    ax.scatter(X[out], Y[out], s=ms, color="#48484A", lw=0, rasterized=True)


def _draw_hist(ax, b, s, parent, ix, sx, xr, bins=128):
    """Modal histograms (each curve scaled to its own maximum = 100%) of the parent on x: the sample and the
    overlay sample, or every sample (overlay "all"), or each group pooled (overlay "groups")."""
    fs = b.fs
    colors, groups, series, _ = _colors(b.dir, list(fs.samples))
    ov = s.get("overlay")
    if ov == "all":
        sets = [(x, [x], colors.get(x)) for x in fs.samples if x not in b.excluded]
    elif ov == "groups" and groups:
        names = sorted({groups[x] for x in fs.samples if x in groups and x not in b.excluded})
        sets = [(g, [x for x in fs.samples if groups.get(x) == g and x not in b.excluded], series.get(g)) for g in names]
    else:
        sets = [(s["sample"], [s["sample"]], INK)]
        if ov and ov in fs.samples and ov != s["sample"]:
            sets.append((ov, [ov], OVERLAY))
    edges = np.linspace(xr[0], xr[1], bins + 1)
    out = []
    for name, members, col in sets:
        v = np.concatenate([forward(sx, fs.samples[m].events[fs.pops[m][parent], ix]) for m in members
                            if parent in fs.pops[m]] or [np.zeros(0)])
        if not len(v):
            continue
        h, _ = np.histogram(v, bins=edges)
        from scipy import ndimage
        h = ndimage.gaussian_filter1d(h.astype(float), 1.2)
        h = 100 * h / max(h.max(), 1e-12)
        ln, = ax.plot((edges[:-1] + edges[1:]) / 2, h, color=col or INK, lw=0.9, label=name)
        out.append(ln)
    ax.set_ylim(0, 112)
    return out


def _label_x(lo, hi, xr, open_l, open_r):
    """Where a gate's label goes along x: inside its inner edge when the gate runs to the plot's edge, so the label
    stays on the plot; centred otherwise."""
    pad = 0.02 * (xr[1] - xr[0])
    if open_r and not open_l:
        return xr[1] - pad, "right"
    if open_l and not open_r:
        return xr[0] + pad, "left"
    return (lo + hi) / 2, "center"


def _legend_words(b, s, labels):
    smp = s["sample"]
    parent = b.fs.gates[s["population"]]["parent"]
    words = {"dot": "dot plot", "pseudocolor": "pseudocolour dot plot (colour = local event density)",
             "contour": "equal-probability contour plot (10% steps, outliers as dots)",
             "density": "density plot (2-D histogram, log colour scale)",
             "zebra": "zebra plot (equal-probability contours with alternating shading)",
             "histogram": "modal histogram (each curve scaled to its maximum)"}[s["type"]]
    sx = b.scale(s["x"], s["scale"])
    what = f"{b.label(s['x'])}" if s["type"] == "histogram" else f"{b.label(s['x'])} against {b.label(s['y'])}"
    txt = (f"{what} in {'all events' if parent == ROOT else parent}, sample {smp}: {words}, "
           f"{sx.get('kind', 'linear')} scale.")
    if labels:
        txt += " Gates with their stored % of parent: " + "; ".join(_pct_text(n, p) for n, p in labels) + "."
    if s.get("overlay") and s["overlay"] not in ("all", "groups"):
        txt += f" {s['overlay']} overlaid (orange)."
    if s.get("highlight"):
        txt += f" {s['highlight']} events backgated (red)."
    return txt


def render_plot(run_dir, spec, out_dir, style=None, pid="flowboard_plot", save=None):
    """One board plot as a final-figures panel (SVG, PDF, PNG) with its legend."""
    from . import figures as fig_mod
    b = session(run_dir)
    st = {**fig_mod.DEFAULT_STYLE, **(style or {})}
    st = fig_mod.resolve_preset(st, st.get("preset") or fig_mod.FS.default_preset(run_dir))   # preset text size
    s = _plot_spec(b, spec)
    with fig_mod._BUILD_LOCK:                    # pyplot and figures.py's element tables are shared
        plt = fig_mod._plt(st)
        w = min(fig_mod._width_in(st), 3.4)
        fig, ax = plt.subplots(figsize=(w, w * (0.72 if s["type"] == "histogram" else 0.9)), layout="constrained")
        labels = draw_plot(ax, b, s, st)
        title = spec.get("title") or (f"{s['population']} gate, {s['sample']}" if not s.get("highlight")
                                      else f"{s['highlight']} backgated, {s['sample']}")
        ax.set_title(title, loc="left", fontsize=fig_mod._pt(st))
        files = (save or fig_mod._save)(plt, fig, Path(out_dir), pid)
    return {"id": pid, "kind": "flow_plot", "title": title, "legend": _legend_words(b, s, labels), "files": files,
            "labels": [{"population": n, "pct": p} for n, p in labels]}


def strategy_tiles(b, sample, pop):
    """The gating strategy for a population: one tile per gate along the path from all events (its parent's
    events on the gate's axes)."""
    tiles = []
    for p in b.path(pop):
        d = b.describe(p)
        if d.get("x") is None:
            continue
        tiles.append({"population": p, "x": d["x"], "y": d["y"]})
    return tiles


def render_strategy(run_dir, spec, out_dir, style=None, pid="flowboard_strategy", save=None):
    """The gating strategy as one row of small plots with an arrow between them, each gate drawn with its % of
    parent (the paper's gating-strategy panel)."""
    from . import figures as fig_mod
    b = session(run_dir)
    st = {**fig_mod.DEFAULT_STYLE, **(style or {})}
    st = fig_mod.resolve_preset(st, st.get("preset") or fig_mod.FS.default_preset(run_dir))   # preset text size
    pop = spec.get("population") or next(iter(b.fs.gates))
    samples = [x for x in b.fs.samples if x not in b.excluded] or list(b.fs.samples)
    smp = spec.get("sample") or samples[0]
    tiles = strategy_tiles(b, smp, pop)
    if not tiles:
        raise BoardError(f"{pop} has no gate to draw")
    with fig_mod._BUILD_LOCK:
        plt = fig_mod._plt(st)
        # the row fits the double-column width at most; each plot is about square
        w = min(max(fig_mod._width_in(st), 1.7 * len(tiles)), 174 / 25.4)
        fig, axes = plt.subplots(1, len(tiles), figsize=(w, w / len(tiles) + 0.25), squeeze=False,
                                 layout="constrained")
        fig.get_layout_engine().set(wspace=0.12)
        labels = []
        for k, (ax, t) in enumerate(zip(axes[0], tiles)):
            sub = {"population": t["population"], "sample": smp, "x": t["x"], "y": t["y"],
                   "type": spec.get("type") if spec.get("type") in ("dot", "pseudocolor", "contour", "zebra", "density")
                   else "pseudocolor", "scale": spec.get("scale") or "gating"}
            got = draw_plot(ax, b, sub, st, small=True)
            labels += [x for x in got if x[0] == t["population"]]
            ax.tick_params(labelsize=fig_mod.MIN_PT)
            par = b.fs.gates[t["population"]]["parent"]
            ax.set_title(f"{k + 1}. in {'all events' if par == ROOT else par}", fontsize=fig_mod.MIN_PT + 0.5)
        from matplotlib.patches import ConnectionPatch
        for a1, a2 in zip(axes[0][:-1], axes[0][1:]):    # an arrow from each plot to the next, above the plots
            fig.add_artist(ConnectionPatch((1.0, 1.07), (0.0, 1.07), coordsA=a1.transAxes, coordsB=a2.transAxes,
                                           arrowstyle="-|>", color=INK, lw=0.8, mutation_scale=7))
        title = spec.get("title") or f"Gating strategy for {pop}, {smp}"
        fig.suptitle(title, x=0.01, ha="left", fontsize=fig_mod._pt(st))
        files = (save or fig_mod._save)(plt, fig, Path(out_dir), pid)
    legend = (f"Gating strategy, sample {smp}: " + " → ".join(
        f"{n} ({p:.1f}% of {b.fs.gates[n]['parent'] if b.fs.gates[n]['parent'] != ROOT else 'all events'})"
        if p is not None else n for n, p in labels) + ". Each plot shows the parent population's events "
        "(pseudocolour = local density) with the gate and its stored % of parent.")
    return {"id": pid, "kind": "flow_strategy", "title": title, "legend": legend, "files": files,
            "labels": [{"population": n, "pct": p} for n, p in labels]}


# ------------------------------------------------------------------ board plots in the final figures
def load_panels(run_dir):
    return list((_read(Path(run_dir) / "final_figures" / BOARD_FILE, {}) or {}).get("panels") or [])


def _save_panels(run_dir, panels, inherited=None):
    d = Path(run_dir) / "final_figures"
    d.mkdir(parents=True, exist_ok=True)
    rec = {"panels": panels, **({"inherited_from": inherited} if inherited else {})}
    tmp = d / f".{BOARD_FILE}.tmp"
    tmp.write_text(json.dumps(rec, indent=1))
    tmp.replace(d / BOARD_FILE)


def _inherit(run_dir):
    """A new version (regate, Adjust, a re-run) starts with its parent's board panels: once, from the parent run's
    folder next to it (new versions are written beside their parent)."""
    run_dir = Path(run_dir)
    if (run_dir / "final_figures" / BOARD_FILE).exists():
        return
    parent = (_read(run_dir / "job.json", {}) or {}).get("parent")
    if not parent or "/" in str(parent):
        return
    got = load_panels(run_dir.parent / str(parent))
    if got:
        _save_panels(run_dir, got, inherited=parent)


def add_panel(run_dir, spec):
    """Keep a board plot (or the gating strategy row) as a final-figures panel. The spec names the population, the
    sample, channels, plot type and scale, never a number (figspec.validate_flow_panel); the panel is drawn from the
    stored events and gates whenever the final figures are built."""
    from . import figspec
    b = session(run_dir)
    clean = figspec.validate_flow_panel(spec, b.store, populations=set(b.fs.gates), samples=set(b.fs.samples))
    if clean["kind"] == "flow_plot":
        _plot_spec(b, clean)                     # refuses unknown channels, types and scales now, not at build time
    _inherit(run_dir)
    panels = load_panels(run_dir)
    n = max([int(m.group(1)) for p in panels for m in [re.match(r"^flowboard_(\d+)$", p["id"])] if m] + [0]) + 1
    clean["id"] = f"flowboard_{n}"
    panels.append(clean)
    _save_panels(run_dir, panels)
    return clean


def remove_panel(run_dir, pid):
    panels = load_panels(run_dir)
    keep = [p for p in panels if p["id"] != pid]
    if len(keep) == len(panels):
        raise BoardError(f"no board panel {pid!r}")
    _save_panels(run_dir, keep)


def figure_panels(rd, style, out_dir):
    """The board panels of a run, drawn for figures.build (kind "method": they show how the cells were gated)."""
    try:
        _inherit(rd.dir)
        specs = load_panels(rd.dir)
    except Exception:  # noqa: BLE001 - a figure must not fail the run view
        return []
    out = []
    for spec in specs:
        try:
            fn = render_strategy if spec.get("kind") == "flow_strategy" else render_plot
            p = fn(rd.dir, spec, out_dir, style, pid=spec["id"])
        except Exception:  # noqa: BLE001 - a panel whose population no longer exists is left out, not an error
            continue
        p["kind"] = "method"
        p["board"] = spec.get("kind")
        out.append(p)
    return out


# ------------------------------------------------------------------ routes
def register(app, *, job_or_404):
    """The board's routes, beside the run routes of web.py."""
    from fastapi import HTTPException, Query
    from fastapi.responses import Response
    from pydantic import BaseModel

    class PreviewBody(BaseModel):
        changes: list[dict]

    class PanelBody(BaseModel):
        spec: dict

    def out_of(jid):
        return job_or_404(jid).out_dir

    def guard(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except BoardError as e:
            raise HTTPException(409, str(e)) from None
        except (FileNotFoundError, KeyError, ValueError) as e:
            raise HTTPException(409, f"{type(e).__name__}: {e}") from None

    @app.get("/api/runs/{jid}/board")
    def board_route(jid: str):
        """The flow working board of a finished analysis: samples, channels, the gating tree with every gate per
        sample, the stored % of parent / % of total / counts, medians, metrics and tests."""
        return guard(board, out_of(jid))

    @app.get("/api/runs/{jid}/board/events")
    def board_events(jid: str, sample: str, channels: str | None = None, max_n: int = Query(EVENTS_MAX, le=50000)):
        """One sample's events (downsampled, stored scale) with each event's populations as bits."""
        chans = [c for c in (channels or "").split(",") if c] or None
        return guard(events, out_of(jid), sample, chans, max_n)

    @app.post("/api/runs/{jid}/board/preview")
    def board_preview(jid: str, body: PreviewBody):
        """A dry run of the regate these changes would make (no version, nothing written to the run)."""
        out = out_of(jid)
        if not (out / "trajectory.jsonl").exists() or not (out / "meta.json").exists():
            raise HTTPException(409, "this run has no recorded steps to re-run")
        return guard(preview, out, body.changes)

    class ReviewPreviewBody(BaseModel):
        responses: list[dict]

    @app.post("/api/runs/{jid}/adjust/preview")
    def adjust_preview(jid: str, body: ReviewPreviewBody):
        """The live effect of "Adjust…" answers on any assay, from a dry run (no version, nothing written to the run)."""
        out = out_of(jid)
        if not (out / "trajectory.jsonl").exists() or not (out / "meta.json").exists():
            raise HTTPException(409, "this run has no recorded steps to re-run")
        try:
            return preview_review(out, body.responses)
        except BoardError as e:
            raise HTTPException(409, str(e)) from None
        except Exception as e:  # noqa: BLE001 - a half-made answer is the scientist's to finish
            raise HTTPException(400, f"{type(e).__name__}: {e}") from None

    @app.get("/api/runs/{jid}/board/plot.svg")
    def board_plot(jid: str, spec: str):
        """A board plot drawn server-side (the final-figure drawing), for a figure preview."""
        try:
            sp = json.loads(spec)
        except json.JSONDecodeError:
            raise HTTPException(400, "spec must be JSON") from None
        tmp = Path(tempfile.mkdtemp(prefix="ba-plot-"))
        try:
            fn = render_strategy if sp.get("kind") == "flow_strategy" else render_plot
            r = guard(fn, out_of(jid), sp, tmp, None, "plot")
            svg = (tmp / "plot.svg").read_text()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return Response(svg, media_type="image/svg+xml", headers={"X-Legend": re.sub(r"[^\x20-\x7e]", "", r["legend"])[:900]})

    @app.post("/api/runs/{jid}/board/figure")
    def board_add_figure(jid: str, body: PanelBody):
        """Add the board's current plot (or the gating strategy row) to the analysis's final figures."""
        from . import figures as fig_mod
        out = out_of(jid)
        if not (out / "artifacts.json").exists():
            raise HTTPException(409, "this run has no stored results yet")
        p = guard(add_panel, out, body.spec)
        m = fig_mod.build(out)
        got = next((x for x in m["panels"] if x["id"] == p["id"]), None)
        if got is None:
            remove_panel(out, p["id"])
            raise HTTPException(409, "the panel could not be drawn")
        return {"id": p["id"], "letter": got.get("letter"), "title": got.get("title"), "legend": got.get("legend"),
                "svg": f"/runs/{jid}/files/{got['files']['svg']}", "panels": len(m["shown"])}

    @app.delete("/api/runs/{jid}/board/figure/{pid}")
    def board_remove_figure(jid: str, pid: str):
        from . import figures as fig_mod
        out = out_of(jid)
        guard(remove_panel, out, pid)
        fig_mod.build(out)
        return {"ok": True}
