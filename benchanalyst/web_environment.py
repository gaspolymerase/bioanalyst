"""The routes of the environment record (environment.py). Registered from web.py's create_app in a few lines.

    GET  /api/environment                    this computer's environment for Settings › About › Environment: Python,
                                             BenchAnalyst, the lock and whether the installed set matches it (with the
                                             mismatches), extras, backends, CellTypist models, the uv sync command;
                                             and in the app's fields: python_version, benchanalyst_version, commit,
                                             lock_sha256, key_packages, packages, extensions (the extra packages
                                             approved for custom steps, extensions.py, with their versions)
    GET  /api/runs/{id}/environment          the run's record (environment.json), the replay check against this
                                             computer, and the rebuild command; the same app fields from the record
    POST /api/runs/{id}/environment/confirm  the scientist confirms replaying this run here despite result-affecting
                                             differences (kept in the run folder; refusals cannot be confirmed)

A replay started with result-affecting differences (Adjust, regate, a workflow replay) answers 409 with
{"detail": message, "environment": check, "can_confirm": bool}; the app shows the differences and retries with
allow_env_change after the scientist confirms.
"""

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from . import environment as env_mod


# the packages the environment panel names first (the rest of the lock follows in "packages")
KEY_PACKAGES = ("scanpy", "anndata", "numpy", "pandas", "scipy", "scikit-learn", "statsmodels", "matplotlib",
                "leidenalg", "igraph", "celltypist", "umap-learn", "numba", "pynndescent", "scikit-image", "flowkit",
                "flowio", "openpyxl", "h5py")


def summary(rec, extensions=()):
    """The environment in the fields the app shows (this computer's fingerprint, or a run's environment.json): Python,
    BenchAnalyst version and commit, key packages with versions and every installed one, the uv lock's sha256, and
    the extra packages approved for custom steps (extensions.py), each with its version."""
    inst = (rec or {}).get("installed") or {}
    b = (rec or {}).get("benchanalyst") or {}
    ext = []
    for e in extensions or []:
        if not e:
            continue
        ext.append({"set_sha256": e.get("set_sha256") or e.get("sha256"), "dir": e.get("dir"),
                    "approved": [{k: a.get(k) for k in ("name", "version", "license", "url", "reason") if k in a}
                                 for a in e.get("approved") or []],
                    "packages": [{"name": d.get("name"), "version": d.get("version"), "sha256": d.get("sha256")}
                                 for d in e.get("dists") or []],
                    "installed": e.get("installed")})
    return {"python_version": ((rec or {}).get("python") or {}).get("version"),
            "benchanalyst_version": b.get("version"), "commit": b.get("commit"), "dirty": b.get("dirty"),
            "lock_sha256": ((rec or {}).get("lock") or {}).get("sha256"),
            "key_packages": [{"name": p, "version": inst.get(p)} for p in KEY_PACKAGES if inst.get(p)],
            "packages": dict(sorted(inst.items())), "extensions": ext}


def extension_sets(home):
    """Every extensions set BenchAnalyst keeps under <home>/environments/extensions/ (extensions.json of each)."""
    import json
    from pathlib import Path
    out = []
    d = Path(home).expanduser() / "environments" / "extensions" if home else None
    for f in sorted(d.glob("*/extensions.json")) if d and d.exists() else []:
        try:
            doc = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        out.append({"set_sha256": doc.get("sha256"), "dir": str(f.parent), "approved": doc.get("approved") or [],
                    "dists": doc.get("dists") or [], "installed": doc.get("installed")})
    return out


def changed_response(err):
    chk = err.check
    return JSONResponse({"detail": chk.get("message") or str(err), "environment": chk,
                         "can_confirm": chk.get("level") == "warn"}, status_code=409)


def register(app, *, home, job_or_404):
    @app.exception_handler(env_mod.EnvironmentChanged)
    async def _changed(request: Request, err: env_mod.EnvironmentChanged):
        return changed_response(err)

    @app.get("/api/environment")
    def environment_status():
        out = env_mod.status(home)
        fp = env_mod.fingerprint(home=home)
        return {**out, **summary(fp, extensions=extension_sets(home))}

    @app.get("/api/runs/{jid}/environment")
    def run_environment(jid: str):
        j = job_or_404(jid)
        rec = env_mod.load(j.out_dir)
        chk = env_mod.replay_check(j.out_dir, home=home)
        rebuild = (rec or {}).get("rebuild")
        return {**(summary(rec, extensions=[(rec or {}).get("extensions")] if (rec or {}).get("extensions") else [])
                   if rec else {}),
                "recorded": bool(rec), "record": env_mod.short(rec) if rec else None,
                "python": (rec or {}).get("python"), "platform": (rec or {}).get("platform"),
                "benchanalyst": (rec or {}).get("benchanalyst"), "lock": (rec or {}).get("lock"),
                "matches_lock": (rec or {}).get("matches_lock"), "backends_used": (rec or {}).get("backends_used"),
                "tool_packages": (rec or {}).get("tool_packages"), "replay": (rec or {}).get("replay"),
                "rebuild": rebuild, "check": chk, "confirmed": env_mod.confirmed(j.out_dir, chk)}

    @app.post("/api/runs/{jid}/environment/confirm")
    def confirm_environment(jid: str):
        j = job_or_404(jid)
        chk = env_mod.replay_check(j.out_dir, home=home)
        if chk["level"] == "refuse":
            raise HTTPException(409, chk["message"])
        return {"confirmed": env_mod.confirm(j.out_dir, chk), "check": chk}
