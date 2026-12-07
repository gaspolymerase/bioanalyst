"""The analysis environment card (desktop/ui/envcard.js): every package with its version, the key analysis packages
first, and the approved extension packages. A minimal source for the card, read from environment.py and
importlib.metadata; the card uses GET /api/environment (web_environment.py) instead whenever that lists the packages.

    GET /api/environment/packages             this computer now: {python, benchanalyst, lock_hash, packages: [{name,
                                              version, key}], extensions: [], n_packages}
    GET /api/runs/{id}/environment/packages   the run's own record (environment.json) in the same shape, and how it
                                              differs from now: {recorded, ..., same, differs: {python, benchanalyst,
                                              lock, changed: [{name, then, now}], added, removed}, check}

Registered from web.py only when nothing else serves these paths.
"""

import platform

from . import __version__
from . import environment as env_mod

# the packages that compute an analysis's numbers, in the order the card lists them
KEY_PACKAGES = ("scanpy", "anndata", "numpy", "pandas", "scipy", "scikit-learn", "statsmodels", "matplotlib", "leidenalg",
                "igraph", "celltypist", "scikit-image", "flowio", "tifffile", "pillow", "openpyxl", "umap-learn", "numba",
                "pynndescent", "networkx", "h5py", "cellpose", "stardist", "torch")
_KEY = {env_mod._norm(n): i for i, n in enumerate(KEY_PACKAGES)}


def package_list(installed):
    """[{name, version, key}]: the key analysis packages first (in KEY_PACKAGES order), then the rest by name."""
    rows = [{"name": n, "version": v, "key": env_mod._norm(n) in _KEY} for n, v in (installed or {}).items()
            if env_mod._norm(n) not in env_mod.IGNORED]
    return sorted(rows, key=lambda r: (not r["key"], _KEY.get(env_mod._norm(r["name"]), 0), r["name"].lower()))


def _code(b):
    if isinstance(b, dict):
        return b.get("version") or __version__, (b.get("commit") or "")[:12] or None
    return (str(b) if b else None), None


def card(rec):
    """A fingerprint or a run's environment.json in the card's shape."""
    py = rec.get("python")
    version, commit = _code(rec.get("benchanalyst"))
    inst = rec.get("installed") or {}
    return {"python": py.get("version") if isinstance(py, dict) else py, "benchanalyst": version, "commit": commit,
            "lock_hash": (rec.get("lock") or {}).get("sha256") or rec.get("lock_sha256"),
            "matches_lock": rec.get("matches_lock"), "packages": package_list(inst), "n_packages": len(inst),
            "extensions": list(rec.get("extensions") or []), "recorded_at": rec.get("recorded")}


def now():
    fp = env_mod.fingerprint()
    out = card(fp)
    out["python"] = out["python"] or platform.python_version()
    return out


def differs(then, current):
    """What changed between a run's record and now: Python, BenchAnalyst, the lock and every package's version."""
    a = {env_mod._norm(p["name"]): p for p in then["packages"]}
    b = {env_mod._norm(p["name"]): p for p in current["packages"]}
    changed = [{"name": a[k]["name"], "then": a[k]["version"], "now": b[k]["version"], "key": a[k]["key"]}
               for k in sorted(a.keys() & b.keys()) if a[k]["version"] != b[k]["version"]]
    changed.sort(key=lambda r: (not r["key"], r["name"].lower()))
    out = {"python": [then["python"], current["python"]] if then["python"] != current["python"] else None,
           "benchanalyst": ([then["benchanalyst"], current["benchanalyst"]]
                            if then["benchanalyst"] != current["benchanalyst"] else None),
           "lock": ([then["lock_hash"], current["lock_hash"]]
                    if then["lock_hash"] and current["lock_hash"] and then["lock_hash"] != current["lock_hash"] else None),
           "changed": changed,
           "added": sorted((b[k]["name"] for k in b.keys() - a.keys()), key=str.lower),
           "removed": sorted((a[k]["name"] for k in a.keys() - b.keys()), key=str.lower)}
    return out


def register(app, *, home, job_or_404):
    have = {getattr(r, "path", None) for r in app.routes}

    if "/api/environment/packages" not in have:
        @app.get("/api/environment/packages")
        def environment_packages():
            return now()

    if "/api/runs/{jid}/environment/packages" not in have:
        @app.get("/api/runs/{jid}/environment/packages")
        def run_environment_packages(jid: str):
            j = job_or_404(jid)
            rec = env_mod.load(j.out_dir)
            current = now()
            if not rec:
                return {"recorded": False, "now": current}
            then = card(rec)
            d = differs(then, current)
            same = not (d["python"] or d["benchanalyst"] or d["lock"] or d["changed"] or d["added"] or d["removed"])
            chk = env_mod.replay_check(j.out_dir, home=home)
            return {"recorded": True, **then, "same": same, "differs": d,
                    "check": {"level": chk.get("level"), "message": chk.get("message")}}
