"""The environment an analysis ran in: recorded with every run, checked before every replay.

uv manages the app's environment: project/uv.lock (committed) pins every package, and `uv sync --frozen --all-extras`
rebuilds it exactly. A run records which environment it ran in, so its numbers, its methods text and any later replay
can be tied to it:

    <run>/environment.json   the fingerprint (below), the backends the run's tools chose (record_backend), the versions
                             of the packages its tools used, the command that rebuilds the environment, and (only
                             when a step ran as a Slurm job on the lab's cluster, compute.py) where each such step ran
    <run>/meta.json          "environment": the short form (lock sha, installed-set sha, matches_lock, backends)
    <home>/environments/<lock sha256>/   one copy of each distinct uv.lock (with its pyproject.toml), so a run can be
                             rebuilt later; the lock is ~700 KB, so it is not copied into every run folder

The fingerprint: Python version and implementation, platform and machine; the BenchAnalyst git commit (else its
version); the sha256 of the uv.lock in use (next to the package, else the editable install's project, else "no
lock"); whether the installed distributions match the lock's packages for this platform (and the mismatches); a sha256
over the sorted installed name==version list; the optional backends present (Leiden or the Louvain fallback, Cellpose,
StarDist, torch and its build, CellTypist and its models). It reads importlib.metadata and the lock with tomllib (no uv
subprocess), and the slow parts are cached until the site-packages folders or the lock change.

Replays (reproduce.py, Adjust/regate, flow and custom-step workflow replays) compare the current environment with the
run's (compare / replay_check / guard). Result-affecting differences need a confirmation (the UI's dialog,
reproduce.py --allow-env-change): a package the run's tools used at another version, another clustering backend, a
missing CellTypist model or another model version. A backend the run used that is missing now (Leiden, Cellpose,
StarDist) is refused with the install command: replaying would fall back to another method silently. Anything else
that differs is information.

    fingerprint(refresh=False) -> dict              this process's environment
    short(rec) -> dict                              the short form meta.json and workflows keep
    record_backend(target, name, detail)            a tool chose a backend or loaded a model (target: a Workspace, an
                                                    ArtifactStore, a session with .store, or a run folder)
    write_run_record(target, replay=None) -> short  <run>/environment.json at the end of a run
    load(run_dir) -> dict | None                    the run's record (None for runs made before records existed)
    store_lock(home, rec) / attach_home(run_dir, home)   the per-hash lock store and the run's rebuild command
    compare(recorded, current, run_dir=None) -> check    replay_check(run_dir) / guard(run_dir, allow) / guard_workflow
    pinned_backends(settings) / pin_problems(pins) / handle_pins(ws)   no silent fallback in new runs either
    status(home) -> the Settings › About › Environment panel
    used_packages(recipe, backends_used) -> [package]
"""

import datetime as dt
import functools
import hashlib
import importlib.metadata as md
import importlib.util
import json
import os
import platform
import re
import shlex
import subprocess
import sys
import threading
import time
import tomllib
import weakref
from pathlib import Path

from . import __version__

FORMAT = 1
RECORD = "environment.json"
CONFIRMED = "environment_confirmed.json"
PKG_DIR = Path(__file__).resolve().parent
# the project's own dependencies that compute or read data (openai, the model client, computes nothing reported)
CORE_PACKAGES = ("numpy", "scipy", "pandas", "scikit-learn", "statsmodels", "matplotlib", "flowio", "openpyxl", "pypdf",
                 "pyyaml", "markdown")
# packages beside methods.PACKAGES whose versions change an assay's numbers (scanpy's neighbour graph uses numba and
# pynndescent; the Louvain fallback is networkx)
EXTRA_PACKAGES = {"scrna": ("numba", "pynndescent", "umap-learn", "networkx", "h5py", "llvmlite")}
# the packages a backend brings (added to the used packages when a run chose it)
BACKEND_PACKAGES = {"leiden": ("igraph", "leidenalg"), "louvain": ("networkx",), "cellpose": ("cellpose", "torch"),
                    "stardist": ("stardist", "csbdeep", "tensorflow"), "celltypist": ("celltypist",)}
# never "not in the lock": installers' own tools
IGNORED = {"pip", "setuptools", "wheel", "uv", "distribute"}
# extras each assay needs beyond the core (pyproject [project.optional-dependencies])
ASSAY_EXTRAS = {"scrna": ("scrna",), "ihc": ("ihc",), "ihc3d": ("ihc",), "westernblot": ("ihc",), "gel": ("ihc",),
                "calcium": ("ihc",)}
LEIDEN_DETAIL = "leiden (igraph)"                                      # the strings scrna._cluster reports
LOUVAIN_DETAIL = "louvain (networkx; igraph/leidenalg not installed)"
# settings that pin a backend (settings.py) -> backend name
PIN_SETTINGS = {"scrna.clustering": "scrna.clustering", "ihc.segment_method": "ihc.segmentation"}
SETTING_OF = {v: k for k, v in PIN_SETTINGS.items()}
STOP_ANSWER = "Stop the analysis"

_LOCK = threading.RLock()
_RUNS: dict[str, dict] = {}                      # run folder -> {backend key: detail}, until write_run_record
_WS = weakref.WeakValueDictionary()              # run folder -> its Workspace (for the info finding)
_CACHE: dict = {}


class EnvironmentChanged(RuntimeError):
    """A replay whose environment differs in a way that changes results (check["level"] == "warn", confirmable) or
    that cannot be replayed here at all ("refuse")."""

    def __init__(self, check):
        self.check = check
        super().__init__(check.get("message") or "the environment changed")


def _norm(name):
    return re.sub(r"[-_.]+", "-", str(name)).lower()


def _sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def _now():
    return dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds")


# ------------------------------------------------------------------ what is installed
def _site_signature():
    """Changes when a distribution is added, removed or upgraded (the dist-info folders change)."""
    sig = []
    for p in sys.path:
        try:
            st = os.stat(p or ".")
        except OSError:
            continue
        sig.append((p, st.st_mtime_ns))
    return tuple(sig)


def installed():
    """{normalized name: version} of the distributions importlib.metadata sees (first on sys.path wins, as imports do)."""
    sig = _site_signature()
    got = _CACHE.get("installed")
    if got and got[0] == sig:
        return dict(got[1])
    out = {}
    for d in md.distributions():
        try:
            name = d.metadata["Name"]
        except Exception:  # noqa: BLE001 - a broken dist-info is skipped, not fatal
            continue
        if name:
            out.setdefault(_norm(name), d.version)
    _CACHE["installed"] = (sig, out)
    return dict(out)


def installed_sha256(inst):
    return _sha_bytes("\n".join(f"{n}=={v}" for n, v in sorted(inst.items())).encode())


def _spec(name):
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


# ------------------------------------------------------------------ the lock in use
def find_lock():
    """The uv.lock in use: BENCHANALYST_LOCK, next to the package (the project folder), or the editable install's
    project folder. None when there is none (an install from a wheel)."""
    env = os.environ.get("BENCHANALYST_LOCK")
    if env:
        p = Path(env).expanduser()
        return p if p.is_file() else None
    cand = [PKG_DIR.parent / "uv.lock"]
    try:
        du = md.distribution("benchanalyst").read_text("direct_url.json")
        url = (json.loads(du) if du else {}).get("url", "")
        if url.startswith("file://"):
            cand.append(Path(url[7:]) / "uv.lock")
    except (md.PackageNotFoundError, json.JSONDecodeError, OSError):
        pass
    return next((c for c in cand if c.is_file()), None)


def _marker_ok(marker, memo={}):  # noqa: B006 - a per-process memo of marker results
    if not marker:
        return True
    if marker not in memo:
        try:
            from packaging.markers import Marker
            memo[marker] = bool(Marker(marker).evaluate())
        except Exception:  # noqa: BLE001 - packaging missing or a marker it cannot read: count the dependency
            memo[marker] = True
    return memo[marker]


@functools.lru_cache(maxsize=8)
def _parse_lock(path, mtime_ns, size):
    raw = Path(path).read_bytes()
    lock = tomllib.loads(raw.decode())
    by_name = {}
    for p in lock.get("package", []):
        by_name.setdefault(_norm(p["name"]), []).append(p)
    src = lambda p: p.get("source") or {}  # noqa: E731
    root = next((p for ps in by_name.values() for p in ps if src(p).get("editable") == "." or src(p).get("virtual") == "."),
                None) or (by_name.get("benchanalyst") or [None])[0]

    def pick(dep):
        cands = by_name.get(_norm(dep["name"])) or []
        if dep.get("version"):
            cands = [c for c in cands if c.get("version") == dep["version"]] or cands
        if len(cands) > 1:
            cands = [c for c in cands if any(_marker_ok(m) for m in c.get("resolution-markers") or [""])] or cands
        return cands[0] if cands else None

    expected, seen = {}, {}
    if root is not None:
        extras = set(root.get("optional-dependencies") or {})
        todo = [(root, extras)]
        while todo:
            p, ex = todo.pop()
            key = (_norm(p["name"]), p.get("version"))
            first = key not in seen
            new = set(ex) - seen.get(key, set())
            if not first and not new:
                continue
            seen.setdefault(key, set()).update(ex)
            expected[key[0]] = p.get("version")
            deps = list(p.get("dependencies") or []) if first else []
            for e in new:
                deps += (p.get("optional-dependencies") or {}).get(e) or []
            if first and p is root:
                for ds in (p.get("dev-dependencies") or {}).values():
                    deps += ds
            for d in deps:
                if not _marker_ok(d.get("marker")):
                    continue
                q = pick(d)
                if q is not None:
                    todo.append((q, set(d.get("extra") or [])))
    root_extras = {e: sorted({_norm(d["name"]) for d in ds if _marker_ok(d.get("marker"))})
                   for e, ds in ((root or {}).get("optional-dependencies") or {}).items()}
    return {"sha256": _sha_bytes(raw), "packages": {n: ps[0].get("version") for n, ps in by_name.items()},
            "expected": expected, "root": _norm(root["name"]) if root else None, "extras": root_extras}


def lock_info(path=None):
    p = Path(path) if path else find_lock()
    if p is None or not p.is_file():
        return None
    st = p.stat()
    info = dict(_parse_lock(str(p.resolve()), st.st_mtime_ns, st.st_size))
    info["path"] = str(p.resolve())
    py = p.with_name("pyproject.toml")
    info["pyproject"] = str(py) if py.is_file() else None
    info["pyproject_sha256"] = _sha_bytes(py.read_bytes()) if py.is_file() else None
    return info


def _same_version(a, b):
    if a == b:
        return True
    try:
        from packaging.version import Version
        return Version(str(a)) == Version(str(b))
    except Exception:  # noqa: BLE001
        return False


def lock_match(lock, inst):
    """(matches, mismatches): the installed distributions against the lock's packages for this platform (all extras,
    as `uv sync --frozen --all-extras` installs them)."""
    if lock is None:
        return None, {}
    exp = lock["expected"]
    version = [{"name": n, "locked": v, "installed": inst[n]} for n, v in sorted(exp.items())
               if n in inst and v is not None and not _same_version(v, inst[n])]
    missing = [{"name": n, "locked": v} for n, v in sorted(exp.items()) if n not in inst]
    extra = [{"name": n, "installed": v, "in_lock": n in lock["packages"]} for n, v in sorted(inst.items())
             if n not in exp and n not in IGNORED]
    mism = {k: v for k, v in (("version", version), ("missing", missing), ("not_in_lock", extra)) if v}
    return not mism, mism


def extras_present(lock, inst):
    if lock is None:
        return {}
    return {e: all(n in inst for n in names) for e, names in sorted(lock["extras"].items())}


# ------------------------------------------------------------------ BenchAnalyst's own code
def _gitdir(start):
    for d in (start, *start.parents):
        g = d / ".git"
        if g.is_dir():
            return g
        if g.is_file():
            t = g.read_text().strip()
            if t.startswith("gitdir:"):
                return (d / t[7:].strip()).resolve()
    return None


def build_stamp(start=PKG_DIR):
    """BUILD_COMMIT.json beside the package: the commit an installed copy was built from (the desktop installer,
    desktop/package.sh, writes it; a git checkout has none). {} when there is none."""
    try:
        d = json.loads((Path(start).parent / "BUILD_COMMIT.json").read_text())
        return d if isinstance(d, dict) and d.get("commit") else {}
    except (OSError, ValueError):
        return {}


def git_commit(start=PKG_DIR):
    """(commit, ref) of the checkout the package runs from, read from .git without a subprocess; outside git, the
    installer's build stamp (None, None without one)."""
    g = _gitdir(Path(start))
    if g is None:
        st = build_stamp(start)
        return st.get("commit"), st.get("ref")
    try:
        head = (g / "HEAD").read_text().strip()
        if not head.startswith("ref:"):
            return head, None
        ref = head[4:].strip()
        common = g
        if (g / "commondir").is_file():
            common = (g / (g / "commondir").read_text().strip()).resolve()
        for base in (g, common):
            f = base / ref
            if f.is_file():
                return f.read_text().strip(), ref
        packed = common / "packed-refs"
        if packed.is_file():
            for line in packed.read_text().splitlines():
                if line.endswith(" " + ref):
                    return line.split()[0], ref
    except OSError:
        pass
    return None, None


def _dirty(start=PKG_DIR, ttl=30.0):
    """Whether the package folder has uncommitted changes (git status, cached for ttl seconds); None if unknown."""
    got = _CACHE.get("dirty")
    if got and time.monotonic() - got[0] < ttl:
        return got[1]
    val = None
    try:
        r = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no", "--", "."], cwd=start,
                           capture_output=True, text=True, timeout=3)
        if r.returncode == 0:
            val = bool(r.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        val = None
    _CACHE["dirty"] = (time.monotonic(), val)
    return val


# ------------------------------------------------------------------ optional backends
def celltypist_dirs(home=None):
    """Where CellTypist models are looked for: BENCHANALYST_CELLTYPIST_MODELS, <home>/models/celltypist, and
    CellTypist's own folder ($CELLTYPIST_FOLDER or ~/.celltypist, then data/models)."""
    out = []
    if os.environ.get("BENCHANALYST_CELLTYPIST_MODELS"):
        out.append(Path(os.environ["BENCHANALYST_CELLTYPIST_MODELS"]).expanduser())
    if home:
        out.append(Path(home).expanduser() / "models" / "celltypist")
    base = os.environ.get("CELLTYPIST_FOLDER") or str(Path.home() / ".celltypist")
    out.append(Path(base).expanduser() / "data" / "models")
    return out


def celltypist_models(home=None):
    """{model file name: {version, date, source, url, bytes, folder}} for every model found (first folder wins)."""
    out = {}
    for d in celltypist_dirs(home):
        if not d.is_dir():
            continue
        index = {}
        try:
            for m in json.loads((d / "models.json").read_text()).get("models") or []:
                if isinstance(m, dict) and m.get("filename"):
                    index[m["filename"]] = m
        except (OSError, json.JSONDecodeError, AttributeError):
            pass
        for p in sorted(d.glob("*.pkl")):
            if p.name in out:
                continue
            m = index.get(p.name) or {}
            out[p.name] = {"version": m.get("version"), "date": m.get("date"), "source": m.get("source"),
                           "url": m.get("url"), "bytes": p.stat().st_size, "folder": str(d)}
    return out


def _torch(inst):
    v = inst.get("torch")
    if not v:
        return None
    build = ("cuda" if "+cu" in v or any(n.startswith("nvidia-") for n in inst) else "rocm" if "+rocm" in v
             else "cpu" if "+cpu" in v else "mps" if sys.platform == "darwin" and platform.machine() == "arm64"
             else "default")
    gpu = None
    t = sys.modules.get("torch")                    # never imported just for this (seconds); asked if already loaded
    if t is not None:
        try:
            gpu = bool(t.cuda.is_available()) or bool(getattr(t.backends, "mps", None) and t.backends.mps.is_available())
        except Exception:  # noqa: BLE001
            gpu = None
    return {"version": v, "build": build, "gpu": gpu}


def clustering_here(inst=None):
    """The clustering scrna.process uses on this computer (scrna._cluster: Leiden with igraph, else Louvain)."""
    inst = inst if inst is not None else installed()
    if _spec("igraph"):
        return {"value": "leiden", "detail": LEIDEN_DETAIL, "igraph": inst.get("igraph"),
                "leidenalg": inst.get("leidenalg")}
    return {"value": "louvain", "detail": LOUVAIN_DETAIL, "networkx": inst.get("networkx")}


def backends_present(inst=None, home=None):
    inst = inst if inst is not None else installed()
    models = celltypist_models(home)
    return {"scrna.clustering": clustering_here(inst),
            "ihc.cellpose": {"available": _spec("cellpose"), "version": inst.get("cellpose")},
            "ihc.stardist": {"available": _spec("stardist"), "version": inst.get("stardist")},
            "torch": _torch(inst),
            "celltypist": {"available": "celltypist" in inst, "version": inst.get("celltypist"),
                           "models": {k: v.get("version") for k, v in models.items()},
                           "folders": [str(d) for d in celltypist_dirs(home)]}}


# ------------------------------------------------------------------ the fingerprint
def fingerprint(refresh=False, home=None):
    """This process's environment. The installed set and the lock are cached until they change (refresh: recompute)."""
    if refresh:
        _CACHE.pop("installed", None)
        _CACHE.pop("dirty", None)
        _parse_lock.cache_clear()
    inst = installed()
    lock = lock_info()
    matches, mism = lock_match(lock, inst)
    commit, ref = git_commit()
    return {"format": FORMAT, "recorded": _now(),
            "python": {"version": platform.python_version(), "implementation": platform.python_implementation(),
                       "executable": sys.executable, "prefix": sys.prefix},
            "platform": {"system": platform.system(), "release": platform.release(), "machine": platform.machine(),
                         "platform": platform.platform()},
            "benchanalyst": {"version": __version__, "commit": commit, "ref": ref,
                             "dirty": (_dirty() if _gitdir(PKG_DIR) else build_stamp().get("dirty")) if commit else None,
                             "path": str(PKG_DIR)},
            "lock": ({"sha256": lock["sha256"], "path": lock["path"], "pyproject": lock["pyproject"],
                      "pyproject_sha256": lock["pyproject_sha256"]} if lock else
                     {"sha256": None, "path": None, "note": "no lock"}),
            "matches_lock": matches, "lock_mismatches": mism,
            "installed_sha256": installed_sha256(inst), "installed": dict(sorted(inst.items())),
            "extras": extras_present(lock, inst), "backends": backends_present(inst, home)}


def short(rec):
    """The short form: what meta.json and a saved workflow keep."""
    if not rec:
        return None
    bu = rec.get("backends_used") or {}
    return {"lock_sha256": (rec.get("lock") or {}).get("sha256", rec.get("lock_sha256")),
            "installed_sha256": rec.get("installed_sha256"), "matches_lock": rec.get("matches_lock"),
            "backends": {k: _value(v) for k, v in bu.items()},
            "python": (rec.get("python") or {}).get("version") if isinstance(rec.get("python"), dict) else rec.get("python"),
            "benchanalyst": _code_id(rec)}


def _code_id(rec):
    b = rec.get("benchanalyst")
    if isinstance(b, dict):
        return (b.get("commit") or "")[:12] or b.get("version")
    return b


def _value(d):
    if isinstance(d, dict):
        return d.get("value") or d.get("model") or d.get("method") or d.get("detail")
    return d


# ------------------------------------------------------------------ backends the run's tools chose
def _out_dir(target):
    if target is None:
        return None
    if isinstance(target, (str, Path)):
        return Path(target).resolve()
    for attr in ("out_dir", "run_dir"):
        v = getattr(target, attr, None)
        if v is not None:
            return Path(v).resolve()
    store = getattr(target, "store", None)
    v = getattr(store, "run_dir", None) if store is not None else None
    return Path(v).resolve() if v is not None else None


def register_workspace(ws):
    """A new run starts in ws.out_dir: its backends start empty and its fingerprint is taken now."""
    key = str(Path(ws.out_dir).resolve())
    with _LOCK:
        _RUNS[key] = {}
        try:
            _WS[key] = ws
        except TypeError:
            pass
    try:
        return fingerprint()
    except Exception as e:  # noqa: BLE001 - the record is information; never stop an analysis for it
        return {"format": FORMAT, "error": f"{type(e).__name__}: {e}"}


@functools.lru_cache(maxsize=64)
def _file_sha(path, mtime_ns, size):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _normalize(name, detail):
    d = dict(detail) if isinstance(detail, dict) else {"detail": str(detail)}
    if name == "scrna.clustering":
        txt = str(d.get("detail") or d.get("value") or "")
        d.setdefault("value", txt.split(" ")[0].lower() if txt else None)
        inst = installed()
        for p in BACKEND_PACKAGES.get(d["value"], ()):
            d.setdefault(p, inst.get(p))
    elif name in ("ihc.segmentation", "calcium.segmentation"):
        d.setdefault("value", str(d.get("method") or d.get("detail") or "").lower() or None)
        inst = installed()
        for p in BACKEND_PACKAGES.get(d["value"], ()):
            if inst.get(p):
                d.setdefault(p, inst.get(p))
    if d.get("path") and not d.get("sha256"):
        try:
            st = os.stat(d["path"])
            d["sha256"] = _file_sha(str(d["path"]), st.st_mtime_ns, st.st_size)
            d.setdefault("bytes", st.st_size)
        except OSError:
            pass
    return d


def record_backend(target, name, detail):
    """Record that a tool chose a backend or loaded a model, so it lands in the run's environment.json. target is the
    Workspace, the ArtifactStore, an assay session (with .store) or the run folder. name is a stable key:
    "scrna.clustering" (detail: the method text scrna._cluster returns), "ihc.segmentation" ({"method": "cellpose"}),
    "calcium.segmentation" ({"method": "cellpose", "model_name", "path"}; the weights' sha256 is added),
    "celltypist.model" ({"model": file name, "version", "source", "path"}; the file's sha256 is added). A run without a
    pin uses what is present: an info finding names the backend. Returns the stored detail."""
    try:
        d = _normalize(name, detail)
    except Exception:  # noqa: BLE001 - recording never fails a tool
        return None
    out = _out_dir(target)
    key = f"{name}:{d['model']}" if d.get("model") else name
    if out is not None:
        with _LOCK:
            runs = _RUNS.setdefault(str(out), {})
            new = runs.get(key) != d
            runs[key] = d
        ws = target if hasattr(target, "findings") else (_WS.get(str(out)) if out is not None else None)
        if ws is not None and new:
            try:
                _backend_finding(ws, name, d)
            except Exception:  # noqa: BLE001
                pass
    return d


def _backend_finding(ws, name, d):
    from .findings import Finding
    v = d.get("value")
    if name == "scrna.clustering":
        if v == "leiden":
            msg = (f"Clusters were found with Leiden (igraph {d.get('igraph') or '?'}), recorded with the analysis "
                   "(environment.json); a replay where Leiden is missing is refused rather than clustering differently.")
        else:
            msg = (f"Clusters were found with Louvain (networkx {d.get('networkx') or '?'}) because igraph/leidenalg are "
                   "not installed here; Leiden gives other clusters. Recorded with the analysis; for the locked method "
                   f"install the leiden extra ({sync_command(extras=['leiden'], inexact=True)}).")
    elif name == "ihc.segmentation":
        pkg = d.get(v) or ""
        msg = f"Nuclei were segmented with {v} {pkg}".strip() + " (recorded with the analysis, environment.json)."
    elif name == "calcium.segmentation":
        msg = (f"Cells (ROIs) were found with Cellpose-SAM (cellpose {d.get('cellpose') or '?'}, model "
               f"{d.get('model_name') or '?'}" + (f", sha256 {d['sha256'][:12]}…" if d.get("sha256") else "")
               + ("; GPU" if d.get("gpu") else "; CPU") + "), recorded with the analysis (environment.json); a replay "
               "where cellpose is missing is refused rather than finding other cells.")
    elif name == "celltypist.model":
        msg = (f"CellTypist model {d.get('model')} (version {d.get('version') or 'not stated'}"
               + (f", sha256 {d['sha256'][:12]}…" if d.get("sha256") else "") + ") was used; recorded with the analysis.")
    else:
        msg = f"Backend {name}: {v or d.get('detail')} (recorded with the analysis)."
    code = "env." + re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    ws.findings.add(Finding(code, "info", msg, [d["model"]] if d.get("model") else [], {"backend": name, **{
        k: x for k, x in d.items() if isinstance(x, (str, int, float, bool)) or x is None}}))


def backends_from_artifacts(run_dir):
    """Backends of a run made before records existed, from its stored provenance (scrna_process keeps its clustering
    method; ihc segmentation keeps its method)."""
    out = {}
    try:
        arts = json.loads((Path(run_dir) / "artifacts.json").read_text())
    except (OSError, json.JSONDecodeError):
        return out
    for a in (arts.values() if isinstance(arts, dict) else arts):
        prov = (a or {}).get("provenance") or {}
        if prov.get("tool") == "scrna_process" and prov.get("method") and "scrna.clustering" not in out:
            out["scrna.clustering"] = _normalize("scrna.clustering", prov["method"])
        m = str(prov.get("method") or "").lower()
        if m in ("cellpose", "stardist") and "ihc.segmentation" not in out and "/nuclei/" in str((a or {}).get("id")):
            out["ihc.segmentation"] = {"value": m, "method": m}
    return out


# ------------------------------------------------------------------ the run's record
def used_packages(recipe, backends_used=None):
    """The packages whose versions a run's numbers depend on: the core packages, methods.PACKAGES for each assay it
    recorded, EXTRA_PACKAGES, the packages of the backends it chose, and the custom-step sandbox's packages."""
    from . import methods as methods_mod
    rec = recipe or {}
    assays = set()
    if rec.get("flow"):
        assays.add("flow")
    if rec.get("plates"):
        assays.add("elisa")
    assays |= {k for k, v in (rec.get("assays") or {}).items() if v}
    pk = list(CORE_PACKAGES)
    for a in sorted(assays):
        pk += methods_mod.PACKAGES.get(a, [])
        pk += EXTRA_PACKAGES.get(a, ())
    if rec.get("custom_steps"):
        from .custom_step import ALLOWED_PACKAGES
        pk += list(ALLOWED_PACKAGES.values())
    for d in (backends_used or {}).values():
        v = _value(d) if not (isinstance(d, dict) and d.get("model")) else "celltypist"
        pk += BACKEND_PACKAGES.get(str(v), ())
    seen, out = set(), []
    for p in pk:
        n = _norm(p)
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


def load(run_dir):
    try:
        rec = json.loads((Path(run_dir) / RECORD).read_text())
        return rec if isinstance(rec, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _read_json(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, json.JSONDecodeError):
        return default


def write_run_record(target, *, replay=None, home=None, recipe_from=None):
    """Write <run>/environment.json for a run ending now: the fingerprint taken when it started (ws.environment, else
    now), the backends its tools recorded, the versions of the packages its tools used (from the run's recipe.json, or
    recipe_from's for reproduce.py), the rebuild command, and for a replay both environments (replay_block). Returns the
    short form for meta.json. Never raises."""
    try:
        out = _out_dir(target)
        if out is None:
            return None
        fp = getattr(target, "environment", None) or fingerprint()
        rec = dict(fp)
        old = load(out) or {}
        with _LOCK:
            bu = {**(old.get("backends_used") or {}), **_RUNS.pop(str(out), {})}
        if not bu:
            bu = backends_from_artifacts(out)
        rec["backends_used"] = bu
        recipe = _read_json(Path(recipe_from or out) / "recipe.json", {}) or {}
        inst = rec.get("installed") or {}
        rec["tool_packages"] = {p: inst.get(p) for p in used_packages(recipe, bu)}
        rec["rebuild"] = rebuild_info(rec, home)
        if replay is not None:
            rec["replay"] = replay
        elif old.get("replay"):
            rec["replay"] = old["replay"]
        from . import extensions as X       # extra packages the scientist approved for custom steps (extensions.py)
        ext = X.record_of(target) if hasattr(target, "store") else None
        if ext is None and X.from_recipe(recipe):
            last = next(s["extensions"] for s in reversed(recipe.get("custom_steps") or []) if s.get("extensions"))
            ext = {"set_sha256": last.get("sha256"), "approved": X.from_recipe(recipe), "dists": last.get("dists") or []}
        if ext is None and old.get("extensions"):
            ext = old["extensions"]
        if ext:
            rec["extensions"] = ext
        from . import compute               # steps computed as Slurm jobs on the lab's cluster: where each ran
        comp = compute.summary(out)
        if comp:
            rec["compute"] = comp
        if recipe.get("actors"):            # who decided the steps (whodecides.py): analyses that record it
            rec["decisions"] = {k: sum(1 for a in recipe["actors"] if a.get("actor") == k and a.get("kind"))
                                for k in ("scientist", "ai", "ai_confirmed")}
            rec["steps_by"] = {k: sum(1 for a in recipe["actors"] if a.get("actor") == k)
                               for k in ("scientist", "ai", "ai_confirmed")}
        (out / RECORD).write_text(json.dumps(rec, indent=1, default=str))
        return short(rec)
    except Exception:  # noqa: BLE001 - the record is information; never fail a run for it
        return None


# ------------------------------------------------------------------ rebuilding: the lock store and the command
def project_dir(rec=None):
    p = ((rec or {}).get("lock") or {}).get("path") if rec else None
    if p:
        return Path(p).parent
    lk = find_lock()
    return lk.parent if lk else None


def sync_command(extras=None, inexact=False, env_dir=None, project=None):
    """The uv sync command for this environment: all extras (the setup), or only the named extras with --inexact (a
    plain `uv sync --extra x` removes every package the other extras installed)."""
    proj = Path(project) if project else project_dir()
    env_dir = Path(env_dir or sys.prefix)
    parts = []
    if proj is None or env_dir.resolve() != (proj / ".venv").resolve():
        parts.append(f"UV_PROJECT_ENVIRONMENT={shlex.quote(str(env_dir))}")
    parts += ["uv", "sync", "--frozen"]
    if inexact:
        parts.append("--inexact")
    parts += ["--all-extras"] if extras is None else [f"--extra {e}" for e in extras]
    if proj is not None:
        parts += ["--project", shlex.quote(str(proj))]
    return " ".join(parts)


def outside_lock_command(pkg):
    """How to add a backend the lock does not have (Cellpose, StarDist) to this environment."""
    return f"uv pip install --python {shlex.quote(sys.executable)} {pkg}"


def lock_store_dir(home, sha):
    return Path(home).expanduser() / "environments" / sha


def store_lock(home, rec=None):
    """Keep one copy of the record's uv.lock (and pyproject.toml) under <home>/environments/<lock sha256>/. Returns the
    folder, or None when the lock is gone or changed since the record was made."""
    rec = rec or fingerprint()
    lk = rec.get("lock") or {}
    sha, path = lk.get("sha256"), lk.get("path")
    if not sha or not home:
        return None
    d = lock_store_dir(home, sha)
    if (d / "uv.lock").is_file():
        return d
    try:
        raw = Path(path).read_bytes()
    except (OSError, TypeError):
        return None
    if _sha_bytes(raw) != sha:
        return None
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / ".uv.lock.tmp"
    tmp.write_bytes(raw)
    py = Path(path).with_name("pyproject.toml")
    if py.is_file():
        (d / "pyproject.toml").write_bytes(py.read_bytes())
    tmp.replace(d / "uv.lock")
    return d


def rebuild_info(rec, home=None):
    """How to rebuild the run's environment: the uv command on the stored lock (or the project folder it came from)
    and the BenchAnalyst commit to check out."""
    sha = (rec.get("lock") or {}).get("sha256")
    store = lock_store_dir(home, sha) if (home and sha and (lock_store_dir(home, sha) / "uv.lock").is_file()) else None
    proj = store or project_dir(rec)
    commit = (rec.get("benchanalyst") or {}).get("commit")
    cmd = (f"UV_PROJECT_ENVIRONMENT=<dir> uv sync --frozen --all-extras --project {shlex.quote(str(proj))}"
           if proj and sha else None)
    return {"lock_sha256": sha, "lock_store": str(store) if store else None, "project": str(proj) if proj else None,
            "command": cmd, "commit": commit, "checkout": f"git checkout {commit}" if commit else None,
            "run": "cd <checkout>/project && <dir>/bin/python <run folder>/reproduce.py DATA_DIR OUT_DIR"}


def attach_home(run_dir, home):
    """After a run in the app: keep its lock under <home>/environments/ and point its rebuild command there."""
    rec = load(run_dir)
    if not rec or not home:
        return None
    try:
        if store_lock(home, rec) is None:
            return rec.get("rebuild")
        rec["rebuild"] = rebuild_info(rec, home)
        (Path(run_dir) / RECORD).write_text(json.dumps(rec, indent=1, default=str))
        return rec["rebuild"]
    except OSError:
        return rec.get("rebuild")


# ------------------------------------------------------------------ comparing environments
def _item(level, kind, what, recorded, current, message, **extra):
    return {"level": level, "kind": kind, "what": what, "recorded": recorded, "current": current, "message": message,
            **extra}


def _model_now(name, home=None):
    m = celltypist_models(home).get(name)
    if m is None:
        return None
    p = Path(m["folder"]) / name
    try:
        st = p.stat()
        m = {**m, "sha256": _file_sha(str(p), st.st_mtime_ns, st.st_size), "path": str(p)}
    except OSError:
        pass
    return m


def _custom_step_items(recipe, inst_now):
    """Custom steps keep the versions of their sandbox's packages (custom_step.package_versions): for an analysis or a
    workflow without an environment record, those are compared instead."""
    out, seen = [], set()
    for s in (recipe or {}).get("custom_steps") or []:
        for dist, v in ((s or {}).get("packages") or {}).items():
            n = _norm(dist)
            if dist == "python" or v is None or n in seen:
                continue
            seen.add(n)
            cv = inst_now.get(n)
            if not _same_version(v, cv):
                out.append(_item("warn", "package", n, v, cv, f"{n} was {v} when custom step {s.get('name')} ran; it is "
                                 f"{cv or 'not installed'} now."))
    return out


def compare(recorded, current=None, run_dir=None, home=None, recipe=None):
    """The differences between a run's environment (its record, or a workflow's summary) and this one:
    {level: same | info | warn | refuse | unknown, items: [...], message, recorded, current}. warn = result-affecting
    (needs confirmation); refuse = cannot replay here without falling back silently (install the command given).
    Without a record, the custom steps' own package versions (the run's recipe, or recipe) are still compared."""
    cur = current or fingerprint()
    items = []
    rec = recorded or {}
    inst_now = cur.get("installed") or {}
    if not recorded:
        items.append(_item("info", "no_record", "Environment", None, short(cur),
                           "This analysis was made before BioAnalyst recorded its environment: package versions cannot "
                           "be compared."))
        rcp = recipe if recipe is not None else (_read_json(Path(run_dir) / "recipe.json", {}) if run_dir else {})
        items += _custom_step_items(rcp, inst_now)
    # packages the run's tools used
    used = rec.get("tool_packages") or rec.get("packages") or {}
    if recorded and not used and run_dir is not None:
        used = {p: (rec.get("installed") or {}).get(p)
                for p in used_packages(_read_json(Path(run_dir) / "recipe.json", {}) or {}, rec.get("backends_used"))}
    for p, rv in sorted(used.items()):
        cv = inst_now.get(_norm(p))
        if rv is None:
            if cv is not None:
                items.append(_item("info", "package", p, None, cv, f"{p} {cv} is installed now; the analysis ran "
                                   "without it."))
            continue
        if cv is None:
            items.append(_item("warn", "package", p, rv, None, f"{p} {rv} was used; it is not installed now."))
        elif not _same_version(rv, cv):
            items.append(_item("warn", "package", p, rv, cv, f"{p} was {rv} when the analysis ran; it is {cv} now."))
    # BenchAnalyst itself
    rb, cb = rec.get("benchanalyst"), cur.get("benchanalyst") or {}
    if isinstance(rb, dict):
        if rb.get("version") and rb["version"] != cb.get("version"):
            items.append(_item("warn", "package", "benchanalyst", rb["version"], cb.get("version"),
                               f"BioAnalyst was {rb['version']}; it is {cb.get('version')} now."))
        if rb.get("commit") and cb.get("commit") and rb["commit"] != cb["commit"]:
            items.append(_item("info", "commit", "BioAnalyst commit", rb["commit"][:12], cb["commit"][:12],
                               f"BioAnalyst's code is at commit {cb['commit'][:12]}; the analysis ran at "
                               f"{rb['commit'][:12]} (check it out to replay with the same code)."))
    elif rb and rb != _code_id(cur):
        items.append(_item("info", "commit", "BenchAnalyst", rb, _code_id(cur), f"BioAnalyst was {rb}; it is "
                           f"{_code_id(cur)} now."))
    # backends
    bu = rec.get("backends_used") or rec.get("backends") or {}
    if not bu and run_dir is not None:
        bu = backends_from_artifacts(run_dir)
    here = cur.get("backends") or backends_present()
    for key, d in sorted(bu.items()):
        name = key.split(":")[0]
        v = _value(d)
        if name == "scrna.clustering":
            v = str(v or "").split(" ")[0].lower()
            now = (here.get("scrna.clustering") or {}).get("value")
            if v == "leiden" and now != "leiden":
                items.append(_item("refuse", "backend", "Clustering", "Leiden", "Louvain (fallback)",
                                   "The analysis clustered with Leiden; Leiden (igraph, leidenalg) is not installed here, "
                                   "so a replay would cluster with Louvain and give other clusters.",
                                   install=sync_command(extras=["leiden"], inexact=True)))
            elif v and now and v != now:
                items.append(_item("warn", "backend", "Clustering", v.capitalize(), now.capitalize(),
                                   f"The analysis clustered with {v.capitalize()}; this computer clusters with "
                                   f"{now.capitalize()}, which gives other clusters."))
        elif name == "ihc.segmentation":
            v = str(v or "").lower()
            if v in ("cellpose", "stardist") and not (here.get(f"ihc.{v}") or {}).get("available"):
                items.append(_item("refuse", "backend", "Nucleus segmentation", v, None,
                                   f"The analysis segmented nuclei with {v}; {v} is not installed here, so the replay "
                                   f"cannot segment the same way ({v} is not part of the locked environment: installing "
                                   "it makes the installed set differ from uv.lock).",
                                   install=outside_lock_command(v)))
        elif name == "calcium.segmentation":
            v = str(v or "").lower()
            if v == "cellpose" and not (here.get("ihc.cellpose") or {}).get("available"):
                items.append(_item("refuse", "backend", "Cell (ROI) detection", "cellpose", None,
                                   "The analysis found cells with Cellpose-SAM; cellpose is not installed here, so the "
                                   "replay cannot find the same cells (cellpose is not part of the locked environment: "
                                   "installing it makes the installed set differ from uv.lock).",
                                   install=outside_lock_command("cellpose")))
            elif v == "cellpose" and isinstance(d, dict) and d.get("sha256"):
                from .assays.calcium import cellpose_model_dir
                mp = cellpose_model_dir() / str(d.get("model_name") or "cpsam_v2")
                try:
                    st = os.stat(mp)
                    now_sha = _file_sha(str(mp), st.st_mtime_ns, st.st_size)
                except OSError:
                    now_sha = None
                if now_sha and now_sha != d["sha256"]:
                    items.append(_item("warn", "model", f"Cellpose model {d.get('model_name')}", d["sha256"][:12],
                                       now_sha[:12], "The Cellpose model on this computer is not the file the "
                                       "analysis used, so the cells found may differ."))
        elif name == "celltypist.model":
            model = d.get("model") if isinstance(d, dict) else v
            now = _model_now(model, home) if model else None
            if now is None:
                items.append(_item("warn", "model", f"CellTypist model {model}", (d or {}).get("version")
                                   if isinstance(d, dict) else None, None,
                                   f"The CellTypist model {model} the analysis used is not on this computer."))
            elif isinstance(d, dict) and ((d.get("sha256") and now.get("sha256") and d["sha256"] != now["sha256"])
                                          or (d.get("version") and now.get("version")
                                              and d["version"] != now["version"])):
                items.append(_item("warn", "model", f"CellTypist model {model}",
                                   d.get("version") or (d.get("sha256") or "")[:12],
                                   now.get("version") or (now.get("sha256") or "")[:12],
                                   f"The CellTypist model {model} here is another version than the one the analysis "
                                   "used."))
    # everything else: information
    if recorded:
        rl = (rec.get("lock") or {}).get("sha256") if isinstance(rec.get("lock"), dict) else rec.get("lock_sha256")
        cl = (cur.get("lock") or {}).get("sha256")
        if rl != cl:
            items.append(_item("info", "lock", "uv.lock", (rl or "no lock")[:12], (cl or "no lock")[:12],
                               "The uv.lock differs from the one the analysis ran with."))
        if rec.get("installed_sha256") and rec["installed_sha256"] != cur.get("installed_sha256"):
            ri, flagged = rec.get("installed") or {}, {i["what"] for i in items}
            others = sorted(n for n in set(ri) | set(inst_now)
                            if ri.get(n) != inst_now.get(n) and n not in flagged) if ri else []
            msg = ("Other installed packages differ: " + ", ".join(
                f"{n} {ri.get(n) or '-'} → {inst_now.get(n) or '-'}" for n in others[:12])
                + (f" and {len(others) - 12} more" if len(others) > 12 else "") + "." if others
                else "The installed set differs.")
            items.append(_item("info", "installed", "Installed packages", rec["installed_sha256"][:12],
                               (cur.get("installed_sha256") or "")[:12], msg))
        rp = (rec.get("python") or {}).get("version") if isinstance(rec.get("python"), dict) else rec.get("python")
        cp = (cur.get("python") or {}).get("version")
        if rp and cp and rp != cp:
            items.append(_item("info", "python", "Python", rp, cp, f"Python was {rp}; it is {cp} now."))
        rpl, cpl = rec.get("platform") or {}, cur.get("platform") or {}
        if isinstance(rpl, dict) and rpl.get("system") and (rpl.get("system"), rpl.get("machine")) != (
                cpl.get("system"), cpl.get("machine")):
            items.append(_item("info", "platform", "Platform", f"{rpl.get('system')} {rpl.get('machine')}",
                               f"{cpl.get('system')} {cpl.get('machine')}", "Another operating system or processor."))
        if cur.get("matches_lock") is False:
            items.append(_item("info", "lock_match", "Installed set", "matched" if rec.get("matches_lock") else
                               str(rec.get("matches_lock")), "does not match the lock",
                               "The installed packages here do not match the lock.", install=sync_command()))
    levels = [i["level"] for i in items]
    level = ("refuse" if "refuse" in levels else "warn" if "warn" in levels else
             "unknown" if not recorded else "info" if items else "same")
    return {"level": level, "items": items, "message": _message(level, items),
            "recorded": short(rec) if recorded else None, "current": short(cur),
            "installed_sha256": cur.get("installed_sha256"), "lock_sha256": (cur.get("lock") or {}).get("sha256")}


def _message(level, items):
    if level == "refuse":
        r = [i for i in items if i["level"] == "refuse"]
        return ("Cannot replay here: " + " ".join(i["message"] for i in r) + " "
                + " ".join(f"Install it with: {i['install']}" for i in r if i.get("install")))
    if level == "warn":
        w = [i for i in items if i["level"] == "warn"]
        return ("The environment changed since this analysis ran, in ways that can change its results: "
                + " ".join(i["message"] for i in w) + " Confirm to replay anyway; the new version records both "
                "environments.")
    if level == "unknown":
        return items[0]["message"] if items else ""
    if level == "info":
        return "The environment differs, but not in a package or backend the analysis used."
    return "Same environment as when the analysis ran."


def replay_check(run_dir, current=None, home=None):
    return compare(load(run_dir), current, run_dir=run_dir, home=home)


def confirmed(run_dir, check):
    """Did the scientist confirm replaying this run in this exact environment (same installed set and lock)?"""
    got = _read_json(Path(run_dir) / CONFIRMED, []) or []
    return any(isinstance(c, dict) and c.get("installed_sha256") == check.get("installed_sha256")
               and c.get("lock_sha256") == check.get("lock_sha256") for c in got)


def confirm(run_dir, check, who=None):
    """Record the scientist's confirmation (<run>/environment_confirmed.json, appended): later replays of this run in
    this environment do not ask again."""
    p = Path(run_dir) / CONFIRMED
    got = _read_json(p, []) or []
    got.append({"t": _now(), "who": who, "installed_sha256": check.get("installed_sha256"),
                "lock_sha256": check.get("lock_sha256"),
                "differences": [i["message"] for i in check.get("items") or [] if i["level"] == "warn"]})
    p.write_text(json.dumps(got, indent=1))
    return got[-1]


def guard(run_dir, allow=False, current=None):
    """The check before replaying a run: raises EnvironmentChanged on a refusal (never overridable: the missing backend
    must be installed) or on a result-affecting difference that was neither allowed nor confirmed before. Returns the
    check (with "confirmed")."""
    chk = replay_check(run_dir, current)
    if chk["level"] == "refuse":
        raise EnvironmentChanged(chk)
    if chk["level"] == "warn":
        if not (allow or confirmed(run_dir, chk)):
            raise EnvironmentChanged(chk)
        if allow and not confirmed(run_dir, chk):
            try:
                confirm(run_dir, chk)
            except OSError:
                pass
        chk["confirmed"] = True
    return chk


def guard_workflow(wf, allow=False, current=None):
    """The check before replaying a saved workflow on new data, against the environment of the analysis it was saved
    from (wf["environment"]); for workflows saved before records existed, only their custom steps' own package versions
    are compared."""
    rec = (wf or {}).get("environment")
    chk = compare(rec, current, recipe=(wf or {}).get("recipe") or {})
    if chk["level"] == "refuse" or (chk["level"] == "warn" and not allow):
        raise EnvironmentChanged(chk)
    chk["confirmed"] = chk["level"] == "warn"
    return chk


def replay_block(source, recorded_short, check):
    """What a replay's own record keeps about the environment it replayed (both environments, and the check)."""
    return {"source": str(source), "source_environment": recorded_short, "level": check.get("level"),
            "confirmed": bool(check.get("confirmed")),
            "differences": [{k: i.get(k) for k in ("level", "what", "recorded", "current", "message")}
                            for i in check.get("items") or []]}


def note_line(check):
    """One line for a new version's note: both environments and what differs."""
    rec, cur = check.get("recorded") or {}, check.get("current") or {}

    def env_words(s):
        if not s:
            return "not recorded"
        return (f"uv.lock {(s.get('lock_sha256') or 'none')[:12]}, installed set {(s.get('installed_sha256') or '')[:12]}"
                + (f", BioAnalyst {s.get('benchanalyst')}" if s.get("benchanalyst") else ""))
    head = f"Environment: the original ran with {env_words(rec)}; this version ran with {env_words(cur)}"
    warn = [i["message"] for i in check.get("items") or [] if i["level"] == "warn"]
    if check.get("level") == "same":
        return head + " (the same)."
    if warn:
        return head + ". Result-affecting differences" + (" (confirmed by the scientist)" if check.get("confirmed")
                                                          else "") + ": " + " ".join(warn)
    return head + "."


# ------------------------------------------------------------------ pinned backends in new runs
def pinned_backends(settings):
    """{backend: wanted} for the settings that pin a backend (a workflow's backends arrive as these settings)."""
    out = {}
    for key, backend in PIN_SETTINGS.items():
        v = (settings or {}).get(key)
        if v and not (backend == "ihc.segmentation" and v == "skimage"):
            out[backend] = str(v).lower()
    return out


def pin_problems(pins, current=None):
    """The pins this computer cannot honour: [{backend, setting, wanted, have, message, install}]."""
    here = (current or {}).get("backends") or backends_present()
    out = []
    for backend, want in pins.items():
        if backend == "scrna.clustering":
            have = (here.get("scrna.clustering") or {}).get("value")
            if want == have:
                continue
            if want == "leiden":
                out.append({"backend": backend, "setting": SETTING_OF[backend], "wanted": "leiden", "have": have,
                            "message": "Leiden clustering is pinned, but igraph/leidenalg are not installed here: "
                                       "clustering would fall back to Louvain and give other clusters.",
                            "install": sync_command(extras=["leiden"], inexact=True),
                            "fallback": "Louvain (networkx)"})
            else:
                out.append({"backend": backend, "setting": SETTING_OF[backend], "wanted": want, "have": have,
                            "message": f"{want.capitalize()} clustering is pinned, but this computer clusters with "
                                       f"{str(have).capitalize()} (BioAnalyst uses Leiden whenever igraph is "
                                       "installed): open the analysis where it ran, or remove the pin.",
                            "install": None, "fallback": str(have).capitalize()})
        elif backend == "ihc.segmentation":
            if not (here.get(f"ihc.{want}") or {}).get("available"):
                out.append({"backend": backend, "setting": SETTING_OF[backend], "wanted": want, "have": None,
                            "message": f"Nucleus segmentation with {want} is pinned, but {want} is not installed here "
                                       "(it is not part of the locked environment).",
                            "install": outside_lock_command(want),
                            "fallback": "skimage (watershed)"})
    return out


def handle_pins(ws, interactive=False):
    """Before an analysis starts: a pinned backend that is missing asks the scientist in an interactive run (stop, or
    continue with the fallback for this analysis, recorded) and stops a batch run. Returns the reason to stop, or None."""
    problems = pin_problems(pinned_backends(getattr(ws, "settings", None)))
    for p in problems:
        how = f" Install it with: {p['install']}" if p.get("install") else ""
        go_on = f"Continue with {p['fallback']} for this analysis"
        ans = None
        if interactive and getattr(ws, "ask_handler", None):
            q = p["message"] + how + " Stop, or continue with the fallback for this analysis (recorded with it)?"
            ans = ws.ask_handler(q, [STOP_ANSWER, go_on])
            ws.questions.append({"question": q, "options": [STOP_ANSWER, go_on], "answer": ans})
        if ans and str(ans).strip().lower().startswith("continue"):
            ws.settings = {k: v for k, v in (ws.settings or {}).items() if k != p["setting"]}
            record_backend(ws, p["backend"] + ".override", {"value": p["fallback"], "pinned": p["wanted"],
                                                             "detail": "the scientist continued without the pin"})
            continue
        return f"pinned backend missing: {p['message']}{how}"
    return None


def workflow_pins(rec):
    """The backends a workflow saved from this run pins: Leiden (the locked environment's clustering) and a model-based
    segmentation; the Louvain fallback is never pinned."""
    out = {}
    for key, d in ((rec or {}).get("backends_used") or {}).items():
        v = str(_value(d) or "").split(" ")[0].lower()
        if key == "scrna.clustering" and v == "leiden":
            out[key] = "leiden"
        elif key == "ihc.segmentation" and v in ("cellpose", "stardist"):
            out[key] = v
    return out


def workflow_environment(run_dir):
    """What a workflow saved from a run keeps of its environment (compare() reads it)."""
    rec = load(run_dir)
    if not rec:
        return None
    b, pl = rec.get("benchanalyst") or {}, rec.get("platform") or {}
    return {**short(rec), "backends": rec.get("backends_used") or {}, "packages": rec.get("tool_packages") or {},
            "python": (rec.get("python") or {}).get("version"),
            "platform": {"system": pl.get("system"), "machine": pl.get("machine")},       # no paths, no host details
            "benchanalyst": {"version": b.get("version"), "commit": b.get("commit")}}


def required_extras(assays, backends=None):
    """The pyproject extras a workflow needs on top of the core: its assays' and its backends'."""
    out = []
    for a in assays or []:
        out += [e for e in ASSAY_EXTRAS.get(a, ()) if e not in out]
    for key, d in (backends or {}).items():
        v = str(_value(d) or "").split(" ")[0].lower()
        e = "leiden" if (key.startswith("scrna.clustering") and v == "leiden") else (
            "celltypist" if key.startswith("celltypist") else None)
        if e and e not in out:
            out.append(e)
    return out


# ------------------------------------------------------------------ the Settings › About › Environment panel
def status(home=None):
    fp = fingerprint(refresh=True, home=home)
    proj = project_dir(fp)
    models = celltypist_models(home)
    return {"python": fp["python"], "platform": fp["platform"], "benchanalyst": fp["benchanalyst"], "lock": fp["lock"],
            "matches_lock": fp["matches_lock"], "lock_mismatches": fp["lock_mismatches"],
            "installed_sha256": fp["installed_sha256"], "n_installed": len(fp["installed"]), "extras": fp["extras"],
            "backends": fp["backends"],
            "celltypist_models": [{"name": k, **v} for k, v in models.items()],
            "sync_command": sync_command(), "lock_check": f"uv lock --check --project {shlex.quote(str(proj))}"
            if proj else None, "env_dir": sys.prefix, "project": str(proj) if proj else None,
            "stored_locks": sorted(p.name for p in (Path(home).expanduser() / "environments").glob("*")
                                   if (p / "uv.lock").is_file()) if home else []}


def text(fp):
    """The fingerprint as lines for the terminal (benchanalyst env)."""
    b = fp["benchanalyst"]
    lines = [f"Python        {fp['python']['version']} ({fp['python']['implementation']}) at {fp['python']['prefix']}",
             f"Platform      {fp['platform']['system']} {fp['platform']['release']} {fp['platform']['machine']}",
             f"BioAnalyst  {b['version']}" + (f", commit {b['commit'][:12]}" if b.get("commit") else "")
             + (" (uncommitted changes)" if b.get("dirty") else ""),
             f"uv.lock       {fp['lock'].get('sha256') or 'no lock'}" + (f"  {fp['lock']['path']}" if fp["lock"].get("path")
                                                                       else ""),
             f"Matches lock  {fp['matches_lock']}",
             f"Installed     {len(fp['installed'])} distributions, sha256 {fp['installed_sha256']}",
             "Extras        " + ", ".join(f"{k} {'yes' if v else 'no'}" for k, v in fp["extras"].items())]
    for kind, rows in (fp.get("lock_mismatches") or {}).items():
        for r in rows[:20]:
            lines.append(f"  {kind:<12}{r['name']} locked {r.get('locked', '-')} installed {r.get('installed', '-')}")
    be = fp["backends"]
    cl = be["scrna.clustering"]
    lines.append(f"Clustering    {cl['detail']}")
    for m in ("cellpose", "stardist"):
        x = be[f"ihc.{m}"]
        lines.append(f"{m.capitalize():<14}{x['version'] if x['available'] else 'not installed'}")
    t = be.get("torch")
    lines.append(f"torch         {t['version'] + ' (' + t['build'] + ')' if t else 'not installed'}")
    ct = be["celltypist"]
    lines.append(f"CellTypist    {ct['version'] or 'not installed'}; {len(ct['models'])} model(s) found")
    if fp["matches_lock"] is False:
        lines.append(f"To match the lock: {sync_command()}")
    return "\n".join(lines)


def check_text(chk):
    lines = [f"Replay check: {chk['level']}", chk["message"]]
    for i in chk["items"]:
        lines.append(f"  [{i['level']}] {i['what']}: {i['recorded']} -> {i['current']}  {i['message']}"
                     + (f"  Install: {i['install']}" if i.get("install") else ""))
    return "\n".join(lines)
