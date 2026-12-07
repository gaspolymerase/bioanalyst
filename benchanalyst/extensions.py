"""Extra Python packages for custom steps, added only with the scientist's approval, into an extensions environment
BenchAnalyst manages with uv: never the app's own environment (project/.venv is never changed).

    <home>/environments/extensions/<set sha256>/site/          the packages (uv pip install --target, exact pins)
    <home>/environments/extensions/<set sha256>/extensions.json the set: each distribution installed (the approved
                                                               packages and what they need) with its version and the
                                                               sha256 of its RECORD, and the approved packages with
                                                               their licence, PyPI page, reason and approval

A set is the sorted name==version pins the scientist approved plus the Python version; its sha256 names the folder, so
the same approved set always means the same folder, and a replay (revise, reproduce.py) rebuilds it from the pins when
it is missing. Only custom steps put site/ on their path, after the app's own packages (custom_runner.py); the
built-in tools never import from it.

Rules (tools_packages.py enforces them): PyPI only, as a plain name and one exact version (no URLs, paths, extras,
markers or ranges); never in batch or evaluation runs, nor in Auto mode; never without the scientist's approval (a
review card with the name, version, reason, PyPI page and licence).

    set_home(home) / home_dir()
    check_request(name, version) -> (normalized name, version)  or raises ExtensionError
    pypi_info(name, version) -> {"url", "summary", "license", "requires_python", "files": [{filename, sha256}]}
    set_sha(pins) -> the set's sha256 (pins: [{"name", "version"}])
    ensure(pins, home=None, installer=None) -> {"dir", "site", "sha", "dists": [{name, version, sha256}], "modules"}
    approve(ws, entry) -> the run's set after adding one approved package (installs it)
    for_workspace(ws) -> {"paths", "modules", "pins"} for run_in_sandbox, or None
    from_recipe(recipe) -> the pins a run's custom steps used
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

NAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,98}[A-Za-z0-9])?$")
VERSION_RE = re.compile(r"^\d+(?:\.\d+){0,4}(?:(?:a|b|rc)\d+)?(?:\.post\d+)?(?:\.dev\d+)?$")
PYPI = "https://pypi.org/pypi/{name}/{version}/json"
PAGE = "https://pypi.org/project/{name}/{version}/"
INSTALL_TIMEOUT_S = 300
_HOME = [None]


class ExtensionError(ValueError):
    """The package cannot be added this way; the message says why in plain words."""


def set_home(home):
    _HOME[0] = Path(home).expanduser() if home else None


def home_dir(home=None):
    h = Path(home).expanduser() if home else _HOME[0]
    return h


def norm(name):
    return re.sub(r"[-_.]+", "-", str(name)).lower()


def check_request(name, version):
    """A PyPI name and one exact version, or ExtensionError: no URLs, paths, extras, markers or version ranges."""
    n, v = str(name or "").strip(), str(version or "").strip()
    if v.startswith("=="):
        v = v[2:].strip()
    if not n or any(c in n for c in "/\\:@[];<>=!~ ") or not NAME_RE.match(n):
        raise ExtensionError(f"{name!r} is not a package name on PyPI (a plain name: no URLs, paths, extras or "
                             "version specifiers)")
    if not v or not VERSION_RE.match(v):
        raise ExtensionError(f"give one exact version of {n} (e.g. 1.2.3), not {version!r}: the version is pinned "
                             "so the analysis can be replayed")
    return norm(n), v


def pypi_info(name, version, fetch=None, timeout=6):
    """What PyPI says about this release (summary, licence, Python requirement, files with sha256), or the fields
    empty with "error" when PyPI cannot be reached. fetch(url) -> bytes replaces the network (tests)."""
    url = PYPI.format(name=name, version=version)
    out = {"url": PAGE.format(name=name, version=version), "summary": None, "license": None,
           "requires_python": None, "files": [], "error": None}
    try:
        raw = fetch(url) if fetch is not None else urllib.request.urlopen(url, timeout=timeout).read()  # noqa: S310
        d = json.loads(raw)
    except Exception as e:  # noqa: BLE001 - offline, or no such release: the card says so
        out["error"] = f"PyPI could not be read ({type(e).__name__}): the licence and summary are unknown"
        return out
    info = d.get("info") or {}
    lic = info.get("license_expression") or info.get("license") or ""
    if not lic or len(lic) > 120:
        lic = next((c.split("::")[-1].strip() for c in info.get("classifiers") or [] if c.startswith("License ::")),
                   lic[:120] if lic else None)
    out.update(summary=(info.get("summary") or "")[:300] or None, license=lic or None,
               requires_python=info.get("requires_python") or None,
               files=[{"filename": f.get("filename"), "sha256": (f.get("digests") or {}).get("sha256")}
                      for f in (d.get("urls") or [])][:12])
    if info.get("yanked"):
        out["error"] = "this release was yanked from PyPI"
    return out


def set_sha(pins):
    key = json.dumps({"python": ".".join(map(str, sys.version_info[:2])),
                      "pins": sorted(f"{norm(p['name'])}=={p['version']}" for p in pins)})
    return hashlib.sha256(key.encode()).hexdigest()


def _root(home=None):
    h = home_dir(home)
    if h is None:
        raise ExtensionError("no BenchAnalyst home to keep extra packages in (they never go into the app's own "
                             "environment)")
    return h / "environments" / "extensions"


def _uv():
    return shutil.which("uv") or str(Path(sys.executable).parent / "uv")


def uv_install(pins, target, offline=None):
    """uv pip install --target <target> name==version ... for this Python (never into its environment)."""
    offline = os.environ.get("BENCHANALYST_UV_OFFLINE") == "1" if offline is None else offline
    cmd = [_uv(), "pip", "install", "--target", str(target), "--python", sys.executable, "--no-config", "--quiet"]
    if offline:
        cmd.append("--offline")
    cmd += [f"{p['name']}=={p['version']}" for p in pins]
    env = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT", "PYTHONPATH")}
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=INSTALL_TIMEOUT_S, env=env)
    if r.returncode != 0:
        raise ExtensionError("uv could not install " + ", ".join(f"{p['name']}=={p['version']}" for p in pins) + ": "
                             + (r.stderr or r.stdout).strip()[-600:])


def _dists(site):
    """[{name, version, sha256 of its RECORD, modules}] of what a --target folder holds."""
    out = []
    for di in sorted(Path(site).glob("*.dist-info")):
        meta = (di / "METADATA").read_text(errors="replace") if (di / "METADATA").exists() else ""
        name = re.search(r"^Name:\s*(.+)$", meta, re.M)
        ver = re.search(r"^Version:\s*(.+)$", meta, re.M)
        rec = (di / "RECORD").read_bytes() if (di / "RECORD").exists() else b""
        mods = []
        top = di / "top_level.txt"
        if top.exists():
            mods = [x.strip() for x in top.read_text().splitlines() if x.strip()]
        else:
            for line in rec.decode(errors="replace").splitlines():
                first = line.split(",")[0].split("/")[0]
                if first and not first.endswith((".dist-info", ".data")) and not first.startswith("__"):
                    m = first[:-3] if first.endswith(".py") else first
                    if m and m not in mods and re.match(r"^[A-Za-z_]\w*$", m):
                        mods.append(m)
        out.append({"name": norm(name.group(1).strip()) if name else di.name.split("-")[0],
                    "version": ver.group(1).strip() if ver else "", "sha256": hashlib.sha256(rec).hexdigest(),
                    "modules": mods})
    return out


def ensure(pins, home=None, installer=None, approved=None):
    """The extensions folder of this approved set, installed from the exact pins when it is not there yet. installer
    (pins, target) replaces uv (tests). Returns {"dir", "site", "sha", "dists", "modules", "pins"}."""
    pins = [{"name": norm(p["name"]), "version": str(p["version"])} for p in pins]
    sha = set_sha(pins)
    d = _root(home) / sha
    rec = d / "extensions.json"
    if not rec.exists():
        d.parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix=f".{sha[:12]}-", dir=d.parent))
        try:
            (installer or uv_install)(pins, tmp / "site")
            dists = _dists(tmp / "site")
            got = {x["name"]: x["version"] for x in dists}
            for p in pins:
                if got.get(p["name"]) != p["version"]:
                    raise ExtensionError(f"{p['name']} {p['version']} was not installed (got {got.get(p['name'])})")
            (tmp / "extensions.json").write_text(json.dumps({
                "format": 1, "sha256": sha, "python": sys.version.split()[0], "pins": pins, "dists": dists,
                "approved": approved or [], "installed": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "command": "uv pip install --target <dir>/site " + " ".join(f"{p['name']}=={p['version']}" for p in pins)},
                indent=1))
            if d.exists():                     # built meanwhile by another analysis with the same set
                shutil.rmtree(tmp, ignore_errors=True)
            else:
                tmp.replace(d)
        except Exception:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
    doc = json.loads(rec.read_text())
    mods = sorted({m for x in doc["dists"] for m in x.get("modules") or []})
    return {"dir": str(d), "site": str(d / "site"), "sha": sha, "dists": doc["dists"], "modules": mods, "pins": pins}


# ------------------------------------------------------------------ the run's approved set
def approved(ws):
    return list(getattr(ws, "extensions", None) or [])


def approve(ws, entry, installer=None):
    """Add one approved package to the run's set and install the set. entry: {"name", "version", "license", "url",
    "reason", "sha256"?}. Returns ensure()'s result."""
    cur = [e for e in approved(ws) if norm(e["name"]) != norm(entry["name"])] + [entry]
    got = ensure([{"name": e["name"], "version": e["version"]} for e in cur], home=getattr(ws, "extensions_home", None),
                 installer=installer, approved=cur)
    ws.extensions = cur
    ws.extensions_env = got
    return got


def for_workspace(ws):
    """What run_in_sandbox needs for the run's approved packages, or None when there are none."""
    env = getattr(ws, "extensions_env", None)
    if not env:
        return None
    return {"paths": [env["site"]], "modules": env["modules"],
            "pins": [{"name": d["name"], "version": d["version"], "sha256": d["sha256"]} for d in env["dists"]],
            "sha": env["sha"]}


def from_recipe(recipe):
    """The approved packages a run's custom steps used: [{"name", "version", ...}] (newest set)."""
    pins = []
    for s in (recipe or {}).get("custom_steps") or []:
        for e in (s.get("extensions") or {}).get("approved") or []:
            if not any(norm(p["name"]) == norm(e["name"]) for p in pins):
                pins.append(e)
    return pins


def record_of(ws):
    """The environment record's "extensions" entry (environment.json): the set's sha, its folder and every
    distribution with version and hash, and the approved packages with licence and reason."""
    env = getattr(ws, "extensions_env", None)
    if not env:
        return None
    return {"set_sha256": env["sha"], "dir": env["dir"], "approved": approved(ws),
            "dists": [{"name": d["name"], "version": d["version"], "sha256": d["sha256"]} for d in env["dists"]],
            "command": "uv pip install --target <dir>/site " + " ".join(f"{p['name']}=={p['version']}"
                                                                      for p in env["pins"])}
